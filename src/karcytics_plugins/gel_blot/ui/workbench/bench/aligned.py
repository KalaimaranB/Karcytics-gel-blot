"""The base of every view aligned with the canvas: follows the axis, paints with the theme."""

from __future__ import annotations

from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .lane_axis import LaneAxis


class AlignedView(QWidget):
    """Repaints whenever the canvas zooms or pans or the pointer moves; subclasses paint in ``paint``.

    ``follows`` says which of the pointer's coordinates the view shares with
    the canvas ("x" for views above and below it, "y" for views beside it):
    the view marks that coordinate, and pointing at the view moves it.
    """

    follows = ""
    pointer_start = 0.0  # the pointer's line starts here (after a row-label column)

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.axis = axis
        axis.changed.connect(self.update)
        axis.pointer.moved.connect(self.update)
        theme_manager.connect(self.update)
        self.setMouseTracking(True)

    def pointer_at(self) -> float | None:
        """Where the pointer is along this view's shared axis, in widget pixels."""
        pointer = self.axis.pointer
        if self.follows == "x" and pointer.x is not None:
            return self.axis.x_in(self, pointer.x)
        if self.follows == "y" and pointer.y is not None:
            return self.axis.y_in(self, pointer.y)
        return None

    def draw_pointer(self, painter: QPainter, start: float = 0.0) -> None:
        """A thin line across the view where the pointer is (from `start` on)."""
        at = self.pointer_at()
        if at is None:
            return
        color = QColor(Colors.FG_PRIMARY)
        color.setAlpha(140)
        painter.save()
        painter.setPen(QPen(color, 1))
        if self.follows == "x" and at >= start:
            painter.drawLine(QPointF(at, 0), QPointF(at, self.height()))
        elif self.follows == "y" and at >= start:
            painter.drawLine(QPointF(start, at), QPointF(self.width(), at))
        painter.restore()

    def point_at(self, event) -> None:
        """Move the shared pointer to where the mouse is over this view."""
        pos = event.position()
        if self.follows == "x":
            self.axis.pointer.point(self.axis.image_x_at(self, pos.x()), None)
        elif self.follows == "y":
            self.axis.pointer.point(None, self.axis.image_y_at(self, pos.y()))

    def mouseMoveEvent(self, event) -> None:
        self.point_at(event)

    def leaveEvent(self, event) -> None:
        self.axis.pointer.clear()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(Colors.BG_DARK))
        font = QFont(painter.font())
        font.setPointSizeF(max(8.0, font.pointSizeF() - 1))
        painter.setFont(font)
        self.paint(painter)
        self.draw_pointer(painter, self.pointer_start)
        painter.end()

    def paint(self, painter: QPainter) -> None:
        raise NotImplementedError
