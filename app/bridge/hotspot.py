"""Desktop Hotspot: let this computer host its own Wi-Fi hotspot for the phone.

Uses Windows Mobile Hotspot (through the optional ``winrt`` packages). On any
other system, or when Windows can't offer a hotspot, the service reports that
plainly instead of failing. The Windows part sits behind a small backend so the
rest can be tested anywhere.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import string
from pathlib import Path

from app.core.errors import ChuiError

log = logging.getLogger("chui.bridge")


class HotspotError(ChuiError):
    """The hotspot could not be read, started or stopped."""


class HotspotUnavailable(HotspotError):
    """This computer can't offer a hotspot (not Windows, packages missing, no internet profile)."""


def _value(item) -> int:
    return int(getattr(item, "value", item))


class WinrtBackend:
    """Windows Mobile Hotspot. Every call blocks, so call from a worker thread."""

    def _manager(self):
        try:
            from winrt.windows.networking.connectivity import NetworkInformation
            from winrt.windows.networking.networkoperators import NetworkOperatorTetheringManager
        except ModuleNotFoundError as error:
            raise HotspotUnavailable(
                "Hotspot control needs Windows with the 'winrt' packages "
                "(pip install winrt-Windows.Networking.NetworkOperators winrt-Windows.Networking.Connectivity)."
            ) from error
        profile = NetworkInformation.get_internet_connection_profile()
        if profile is None:
            raise HotspotUnavailable("Windows has no active internet connection for Mobile Hotspot.")
        capability = NetworkOperatorTetheringManager.get_tethering_capability_from_connection_profile(profile)
        if _value(capability) != 0:
            raise HotspotUnavailable(f"Windows Mobile Hotspot is unavailable (capability {_value(capability)}).")
        return NetworkOperatorTetheringManager.create_from_connection_profile(profile)

    @staticmethod
    def _snapshot(manager) -> dict:
        config = manager.get_current_access_point_configuration()
        return {
            "is_on": _value(manager.tethering_operational_state) == 1,
            "ssid": config.ssid,
            "passphrase": config.passphrase,
            "client_count": int(manager.client_count),
        }

    def status(self) -> dict:
        return self._snapshot(self._manager())

    def start(self, ssid: str, passphrase: str) -> dict:
        return asyncio.run(self._start(ssid, passphrase))

    async def _start(self, ssid: str, passphrase: str) -> dict:
        from winrt.windows.networking.networkoperators import NetworkOperatorTetheringAccessPointConfiguration

        manager = self._manager()
        current = self._snapshot(manager)
        if current["is_on"] and current["ssid"] != ssid:
            if current["client_count"] > 0:
                raise HotspotError("Your Mobile Hotspot already has devices connected. Disconnect them first.")
            result = await manager.stop_tethering_async()
            if _value(result.status) != 0:
                raise HotspotError(f"Could not stop the current hotspot: {result.additional_error_message or 'unknown error'}")
            current["is_on"] = False
        if not current["is_on"]:
            configuration = NetworkOperatorTetheringAccessPointConfiguration()
            configuration.ssid = ssid
            configuration.passphrase = passphrase
            await manager.configure_access_point_async(configuration)
            result = await manager.start_tethering_async()
            if _value(result.status) != 0:
                raise HotspotError(f"Could not start the hotspot: {result.additional_error_message or 'unknown error'}")
        return self._snapshot(manager)

    def stop(self) -> dict:
        return asyncio.run(self._stop())

    async def _stop(self) -> dict:
        manager = self._manager()
        result = await manager.stop_tethering_async()
        if _value(result.status) != 0:
            raise HotspotError(f"Could not stop the hotspot: {result.additional_error_message or 'unknown error'}")
        return self._snapshot(manager)


class HotspotService:
    def __init__(self, data_dir: Path, identity, backend=None) -> None:
        self._path = Path(data_dir) / "hotspot_settings.json"
        self._identity = identity
        self._backend = backend or WinrtBackend()

    # The name and password are made once and kept, so the phone only joins once.
    # The phone app looks for networks whose name starts with "Vaartaa-", so the name keeps that prefix.
    SSID_PREFIX = "Vaartaa-"

    def credentials(self) -> dict:
        saved: dict = {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                saved = data
        except (OSError, ValueError):
            pass
        ssid, passphrase = saved.get("ssid"), saved.get("passphrase")
        good_ssid = isinstance(ssid, str) and ssid.startswith(self.SSID_PREFIX)
        good_pass = isinstance(passphrase, str) and len(passphrase) >= 8
        if good_ssid and good_pass:
            return {"ssid": ssid, "passphrase": passphrase}
        alphabet = string.ascii_letters + string.digits
        data = {
            "ssid": ssid if good_ssid else f"{self.SSID_PREFIX}{self._identity.server_id.replace('-', '')[-6:].upper()}",
            "passphrase": passphrase if good_pass else "Cm-" + "".join(secrets.choice(alphabet) for _ in range(20)),
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)
        return data

    def available(self) -> tuple[bool, str]:
        try:
            self._backend.status()
            return True, ""
        except HotspotUnavailable as error:
            return False, str(error)
        except HotspotError as error:
            return False, str(error)

    def status(self) -> dict:
        creds = self.credentials()
        state = self._backend.status()
        mine = state["ssid"] == creds["ssid"]
        return {**state, "is_ours": mine and state["is_on"], "ssid": creds["ssid"], "passphrase": creds["passphrase"]}

    def start(self) -> dict:
        creds = self.credentials()
        state = self._backend.start(creds["ssid"], creds["passphrase"])
        return {**state, "is_ours": state["is_on"], "ssid": creds["ssid"], "passphrase": creds["passphrase"]}

    def stop(self) -> dict:
        creds = self.credentials()
        state = self._backend.status()
        if not state["is_on"] or state["ssid"] != creds["ssid"]:
            return {**state, "is_ours": False, "ssid": creds["ssid"], "passphrase": creds["passphrase"]}
        state = self._backend.stop()
        return {**state, "is_ours": False, "ssid": creds["ssid"], "passphrase": creds["passphrase"]}

    def stop_for_mode_switch(self) -> None:
        """Turn our hotspot off when leaving hotspot mode. If this computer can't do hotspots, there is nothing to stop."""
        try:
            self.stop()
        except HotspotUnavailable as error:
            log.info("Hotspot control unavailable; nothing to stop (%s)", error)
