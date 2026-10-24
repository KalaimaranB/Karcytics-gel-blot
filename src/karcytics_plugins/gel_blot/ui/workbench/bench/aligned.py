"""The base of every view aligned with the canvas: follows the axis, paints with the theme."""

from __future__ import annotations

from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from .lane_axis import LaneAxis


class AlignedView(QWidget):
    """Repaints whenever the canvas zooms or pans; subclasses paint in ``paint``."""

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.axis = axis
        axis.changed.connect(self.update)
        theme_manager.connect(self.update)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(Colors.BG_DARK))
        font = QFont(painter.font())
        font.setPointSizeF(max(8.0, font.pointSizeF() - 1))
        painter.setFont(font)
        self.paint(painter)
        painter.end()

    def paint(self, painter: QPainter) -> None:
        raise NotImplementedError
