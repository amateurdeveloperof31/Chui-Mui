"""The list of modules the shell shows, in navigation order."""

from __future__ import annotations

from modules.base import ChuiModule
from modules.apps.module import AppsModule
from modules.chat.module import ChatModule
from modules.home.module import HomeModule
from modules.planned.module import planned_modules
from modules.settings.module import SettingsModule


class ModuleRegistry:
    def __init__(self, modules: list[ChuiModule]) -> None:
        ids = [module.id for module in modules]
        duplicates = {i for i in ids if ids.count(i) > 1}

        if duplicates:
            raise ValueError(f"Duplicate module ids: {sorted(duplicates)}")

        self._modules = sorted(modules, key=lambda module: module.order)

    def __iter__(self):
        return iter(self._modules)

    def __len__(self) -> int:
        return len(self._modules)

    def get(self, module_id: str) -> ChuiModule | None:
        return next((m for m in self._modules if m.id == module_id), None)

    def ids(self) -> list[str]:
        return [module.id for module in self._modules]


def default_registry() -> ModuleRegistry:
    return ModuleRegistry(
        [
            HomeModule(),
            ChatModule(),
            AppsModule(),
            *planned_modules(),
            SettingsModule(),
        ]
    )
