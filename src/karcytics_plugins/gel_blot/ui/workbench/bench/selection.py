"""The current selection, shared by every view: a lane, a band in it, a target row."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ....analysis.model.bands import Band


class Selection(QObject):
    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.lane: int | None = None
        self.band: Band | None = None
        self.target: str = ""

    def select(
        self, lane: int | None = None, band: Band | None = None, target: str | None = None
    ) -> None:
        """Select `lane` (and `band` in it); `target` is kept unless given."""
        self.lane, self.band = lane, band
        if target is not None:
            self.target = target
        self.changed.emit()

    def select_target(self, target: str) -> None:
        self.target = target
        self.changed.emit()

    def clear(self) -> None:
        self.lane, self.band, self.target = None, None, ""
        self.changed.emit()
