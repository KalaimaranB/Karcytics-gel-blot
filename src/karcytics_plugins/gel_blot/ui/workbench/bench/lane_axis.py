"""LaneAxis: where an image column or row appears in any widget aligned with the canvas.

The plan header and results strip sit above and below the canvas and
follow its columns; the ruler, target column and lane trace sit beside it
and follow its rows. They all ask the axis, which reads the canvas's
current zoom and pan, and repaint when it says ``changed``. The axis also
carries the shared pointer, so each of them marks the spot being pointed at.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QPointF, Signal
from PySide6.QtWidgets import QGraphicsView, QWidget

from .selection import Pointer


class LaneAxis(QObject):
    changed = Signal()

    def __init__(
        self, view: QGraphicsView, pointer: Pointer, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._view = view
        self.pointer = pointer  # where the user points, shown by every aligned view

    def x_in(self, widget: QWidget, image_x: float) -> float:
        """The x, in `widget`'s coordinates, of image column `image_x`."""
        return float(self._to(widget, image_x, 0.0).x())

    def y_in(self, widget: QWidget, image_y: float) -> float:
        """The y, in `widget`'s coordinates, of image row `image_y`."""
        return float(self._to(widget, 0.0, image_y).y())

    def image_x_at(self, widget: QWidget, x: float) -> float:
        """The image column shown at `widget`'s x."""
        return float(self._view.mapToScene(self._from(widget, QPoint(int(x), 0))).x())

    def image_y_at(self, widget: QWidget, y: float) -> float:
        """The image row shown at `widget`'s y."""
        return float(self._view.mapToScene(self._from(widget, QPoint(0, int(y)))).y())

    def _to(self, widget: QWidget, x: float, y: float) -> QPoint:
        viewport = self._view.viewport()
        in_viewport = self._view.mapFromScene(QPointF(x, y))
        return widget.mapFromGlobal(viewport.mapToGlobal(in_viewport))

    def _from(self, widget: QWidget, point: QPoint) -> QPoint:
        return self._view.viewport().mapFromGlobal(widget.mapToGlobal(point))
