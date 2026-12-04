"""What the selected model can do (text, vision, thinking, tools) and how
it is loaded. Ported from Vaartaa; used by attachments (Batch 6) and the
model settings (Batch 9)."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from threading import RLock

from app.core.errors import ModelNotConfiguredError, OllamaError
from app.services.ollama_client import OllamaClient

log = logging.getLogger("chui.capabilities")


@dataclass(frozen=True)
class ModelCapabilitySnapshot:
    model: str
    ollama_endpoint: str
    ollama_version: str
    capabilities: tuple[str, ...]
    family: str | None
    parameter_size: str | None
    quantization_level: str | None

    runtime_loaded: bool = False
    runtime_model_size_bytes: int | None = None
    runtime_vram_bytes: int | None = None
    runtime_gpu_residency_percent: float | None = None
    runtime_system_memory_percent: float | None = None
    runtime_context_length: int | None = None

    @property
    def supports_text(self) -> bool:
        return "completion" in self.capabilities

    @property
    def supports_vision(self) -> bool:
        return "vision" in self.capabilities

    @property
    def supports_thinking(self) -> bool:
        return "thinking" in self.capabilities

    @property
    def supports_tools(self) -> bool:
        return "tools" in self.capabilities

    def to_dict(self) -> dict:
        data = asdict(self)
        data["capabilities"] = list(self.capabilities)
        data.update(
            supports_text=self.supports_text,
            supports_vision=self.supports_vision,
            supports_thinking=self.supports_thinking,
            supports_tools=self.supports_tools,
        )
        return data


class ModelCapabilitiesService:
    def __init__(self, ollama: OllamaClient) -> None:
        self._ollama = ollama
        self._lock = RLock()
        self._cache: dict[str, ModelCapabilitySnapshot] = {}

    def get_active_model_snapshot(self, force_refresh: bool = False) -> ModelCapabilitySnapshot:
        return self.get_model_snapshot(self._ollama.model, force_refresh=force_refresh)

    def get_model_snapshot(self, model_name: str, force_refresh: bool = False) -> ModelCapabilitySnapshot:
        target = str(model_name).strip()

        if not target:
            raise ModelNotConfiguredError("A model name is required to inspect its capabilities.")

        with self._lock:
            cached = self._cache.get(target)

        if cached is not None and not force_refresh:
            return cached

        version = self._ollama.get_version()
        details = self._ollama.get_model_details(target)

        try:
            running = self._ollama.get_running_models()
        except OllamaError as error:
            log.warning("Could not read runtime allocation: %s", error)
            running = []

        snapshot = self._build(target, version, details, self._find_running(target, running))

        with self._lock:
            self._cache[target] = snapshot

        return snapshot

    def invalidate(self, model_name: str | None = None) -> None:
        with self._lock:
            if model_name is None:
                self._cache.clear()
            else:
                self._cache.pop(str(model_name).strip(), None)

    # ---------------------------------------------------------- building

    def _build(self, model_name, version, details, runtime) -> ModelCapabilitySnapshot:
        raw = details.get("capabilities", [])
        raw = raw if isinstance(raw, list) else []

        capabilities = tuple(
            dict.fromkeys(c.strip().casefold() for c in raw if isinstance(c, str) and c.strip())
        )

        info = details.get("details", {})
        info = info if isinstance(info, dict) else {}

        size = self._optional_int(runtime.get("size") if runtime else None)
        vram = self._optional_int(runtime.get("size_vram") if runtime else None)

        gpu_percent = system_percent = None
        if size and vram is not None:
            gpu_percent = round(min(100.0, max(0.0, vram / size * 100)), 1)
            system_percent = round(max(0.0, 100.0 - gpu_percent), 1)

        return ModelCapabilitySnapshot(
            model=model_name,
            ollama_endpoint=self._ollama.base_url,
            ollama_version=version,
            capabilities=capabilities,
            family=self._optional_text(info.get("family")),
            parameter_size=self._optional_text(info.get("parameter_size")),
            quantization_level=self._optional_text(info.get("quantization_level")),
            runtime_loaded=runtime is not None,
            runtime_model_size_bytes=size,
            runtime_vram_bytes=vram,
            runtime_gpu_residency_percent=gpu_percent,
            runtime_system_memory_percent=system_percent,
            runtime_context_length=self._optional_int(runtime.get("context_length") if runtime else None),
        )

    @staticmethod
    def _find_running(target: str, running: list[dict]) -> dict | None:
        wanted = target.strip().casefold()
        wanted_aliases = {wanted, wanted[:-7] if wanted.endswith(":latest") else f"{wanted}:latest"}

        for model in running:
            names = {str(model.get("name", "")).strip().casefold(), str(model.get("model", "")).strip().casefold()}
            if wanted_aliases & names:
                return model

        return None

    @staticmethod
    def _optional_text(value) -> str | None:
        return value.strip() or None if isinstance(value, str) else None

    @staticmethod
    def _optional_int(value) -> int | None:
        try:
            number = int(value)
            return number if number >= 0 else None
        except (TypeError, ValueError):
            return None
