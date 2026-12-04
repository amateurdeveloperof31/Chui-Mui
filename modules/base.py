"""The contract every Chui-Mui module follows.

A module is one area of the app (Chat, Files, Notes, ...). It declares how
it appears in navigation and builds its page. Later batches let modules
also contribute agent tools through ``tools()``.

To add a module: subclass ``ChuiModule``, set the class attributes,
implement ``create_page``, and list it in ``modules/registry.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QWidget

from app.core.context import CoreContext
from ui.shell.events import AppEvents
from ui.shell.navigator import Navigator


@dataclass(frozen=True)
class ModuleContext:
    core: CoreContext
    navigator: Navigator
    events: AppEvents
    # Every registered module, in navigation order (for overviews like Home).
    modules: tuple["ChuiModule", ...] = ()


class ChuiModule:
    id: str = ""
    label: str = ""
    icon: str = "dots"
    order: int = 100

    # "ready" modules work today; "planned" ones show a Coming Soon page.
    status: str = "ready"
    summary: str = ""

    def create_page(self, ctx: ModuleContext) -> QWidget:
        raise NotImplementedError

    def tools(self) -> list:
        """Agent tools this module offers (wired up in a later batch)."""
        return []

    @property
    def is_ready(self) -> bool:
        return self.status == "ready"


class ModulePage(QWidget):
    """Optional base for module pages that react to navigation params."""

    # A page with a raised title bar along its top says how tall it is; the
    # sidebar then joins its own surface to the bar (see DockedPanel).
    joint_height = 0

    def activate(self, params: dict) -> None:
        """Called every time the shell shows this page."""
