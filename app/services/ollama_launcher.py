"""Opens Ollama for Chui-Mui. Qt-free.

``check()`` only looks. ``open()`` starts Ollama if it is not already
answering and waits until it does. It never installs anything and never
stops Ollama: it only opens it.

Starting follows how Ollama normally runs on each system:

* Windows: the Ollama tray app (it runs the server), else ``ollama serve``
* macOS:   the Ollama app, else ``ollama serve``
* Linux:   ``ollama serve``

The tray/app route is only used for the default address (port 11434), since
those apps ignore a custom one. A custom port is started with
``ollama serve`` and ``OLLAMA_HOST``.

Chui-Mui can only start an Ollama that lives on this computer.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from app.core.errors import OllamaError
from app.services import ollama_messages as msg

log = logging.getLogger("chui.launcher")

DEFAULT_PORT = 11434
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"}

# Windows process flags: no console window, and not tied to our process.
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


@dataclass(frozen=True)
class OllamaState:
    """kind: running | no_models | model_missing | stopped | not_installed | remote_down | failed"""

    kind: str
    message: str = ""
    version: str = ""
    models: tuple[str, ...] = ()

    @property
    def running(self) -> bool:
        return self.kind in {"running", "no_models", "model_missing"}

    @property
    def healthy(self) -> bool:
        return self.kind == "running"


class OllamaLauncher:
    def __init__(
        self,
        config,
        client,
        *,
        popen=subprocess.Popen,
        which=shutil.which,
        platform: str | None = None,
        environ=None,
        sleep=time.sleep,
        clock=time.monotonic,
    ) -> None:
        self._config = config
        self._client = client
        self._popen = popen
        self._which = which
        self._platform = platform or sys.platform
        self._environ = environ if environ is not None else os.environ
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()

    # ------------------------------------------------------------ address

    def _url(self):
        return urlparse(str(self._config.ollama_base_url))

    def is_local(self) -> bool:
        host = (self._url().hostname or "").lower()
        return host in LOCAL_HOSTS

    def _port(self) -> int:
        try:
            return self._url().port or DEFAULT_PORT
        except ValueError:
            return DEFAULT_PORT

    # ------------------------------------------------------------ finding it

    def find_executable(self) -> Path | None:
        found = self._which("ollama")
        if found:
            return Path(found)
        for candidate in self._known_locations():
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        return None

    def _known_locations(self) -> list[Path]:
        env = self._environ
        if self._platform == "win32":
            places = []
            for var, tail in (
                ("LOCALAPPDATA", r"Programs\Ollama\ollama.exe"),
                ("ProgramFiles", r"Ollama\ollama.exe"),
                ("ProgramFiles(x86)", r"Ollama\ollama.exe"),
            ):
                base = env.get(var)
                if base:
                    places.append(Path(base) / tail)
            return places
        if self._platform == "darwin":
            return [
                Path("/Applications/Ollama.app/Contents/Resources/ollama"),
                Path("/usr/local/bin/ollama"),
                Path("/opt/homebrew/bin/ollama"),
            ]
        return [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama"), Path("/opt/ollama/bin/ollama")]

    # ------------------------------------------------------------ checking

    def check(self) -> OllamaState:
        """Look only. Never starts anything."""
        try:
            version = self._client.get_version()
        except OllamaError:
            return self._not_answering()

        try:
            names = tuple(self._client.list_model_names())
        except OllamaError:
            names = None

        if names is None:
            return OllamaState("running", version=version)

        problem = msg.model_problem(names, getattr(self._config, "ollama_model", ""))
        if problem is None:
            return OllamaState("running", version=version, models=names)
        kind = "no_models" if not names else "model_missing"
        # A missing choice is a warning about the choice, not about Ollama.
        return OllamaState(kind, message=problem, version=version, models=names)

    def _not_answering(self) -> OllamaState:
        if not self.is_local():
            return OllamaState("remote_down", message=msg.REMOTE_DOWN.format(url=self._config.ollama_base_url))
        if self.find_executable() is None:
            return OllamaState("not_installed", message=msg.NOT_INSTALLED)
        return OllamaState("stopped", message="Ollama isn't running.")

    # ------------------------------------------------------------ opening

    def open(self, wait: float = 25.0) -> OllamaState:
        """Make sure Ollama is answering. Safe to call from a worker thread.

        Returns the state afterwards. A second call while one is in progress
        waits for that one instead of starting Ollama twice.
        """
        with self._lock:
            state = self.check()
            if state.running or state.kind in {"not_installed", "remote_down"}:
                return state

            exe = self.find_executable()
            if exe is None:
                return OllamaState("not_installed", message=msg.NOT_INSTALLED)

            try:
                process = self._spawn(exe)
            except OSError as error:
                log.warning("Could not start Ollama", exc_info=True)
                return OllamaState("failed", message=f"Ollama could not be started: {error}")

            deadline = self._clock() + max(1.0, wait)
            while self._clock() < deadline:
                state = self.check()
                if state.running:
                    log.info("Ollama is up (%s)", state.version)
                    return state
                code = process.poll() if process is not None else None
                if code not in (None, 0):
                    return OllamaState("failed", message=f"Ollama stopped right after starting (exit code {code}).")
                self._sleep(0.5)

            return OllamaState(
                "failed",
                message=f"Ollama was started but didn't answer within {wait:g} seconds. Try Open Ollama again.",
            )

    # ------------------------------------------------------------ starting

    def command(self, exe: Path) -> list[str]:
        """The command that starts Ollama here (separate so it can be checked)."""
        default_address = self._port() == DEFAULT_PORT
        if default_address and self._platform == "win32":
            tray = exe.parent / "ollama app.exe"
            if tray.is_file():
                return [str(tray)]
        if default_address and self._platform == "darwin" and Path("/Applications/Ollama.app").is_dir():
            return ["open", "-a", "Ollama"]
        return [str(exe), "serve"]

    def _spawn(self, exe: Path):
        command = self.command(exe)
        env = dict(self._environ)
        if command[-1] == "serve" and not self._port() == DEFAULT_PORT:
            env["OLLAMA_HOST"] = f"{self._url().hostname or '127.0.0.1'}:{self._port()}"

        options: dict = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "env": env,
        }
        if self._platform == "win32":
            options["creationflags"] = CREATE_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            options["close_fds"] = True
        else:
            options["start_new_session"] = True

        log.info("Starting Ollama: %s", " ".join(command))
        return self._popen(command, **options)
