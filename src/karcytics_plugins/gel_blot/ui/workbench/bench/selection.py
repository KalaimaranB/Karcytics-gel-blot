"""What the user is pointing at and has picked, shared by every view.

``Selection`` is what was clicked: a lane, a band in it, a target row,
and which image the Prepare steps work on (``subject``: the blot, or a
Ponceau photo that is prepared the same way).
``Pointer`` is where the mouse is, in image pixels, wherever it is: on the
blot, over the ruler (a row), the plan header or a profile (a column), or a
table row (a lane's centre). Every view shows the same spot, so the blot,
the charts and the tables point at one place together.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ....analysis.model.bands import Band


class Pointer(QObject):
    """Where the user is pointing, as an image column and row (either may be unknown)."""

    moved = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.x: float | None = None
        self.y: float | None = None

    def point(self, x: float | None, y: float | None) -> None:
        if (x, y) != (self.x, self.y):
            self.x, self.y = x, y
            self.moved.emit()

    def clear(self) -> None:
        self.point(None, None)


class Selection(QObject):
    changed = Signal()
    subject_changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pointer = Pointer(self)
        self.lane: int | None = None
        self.band: Band | None = None
        self.target: str = ""
        self.subject: int | None = None  # the image Check, Straighten and Crop show; None: the blot

    def prepare(self, index: int | None) -> None:
        """Check, straighten and crop image `index` (None: the blot) from now on."""
        if index != self.subject:
            self.subject = index
            self.subject_changed.emit()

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
