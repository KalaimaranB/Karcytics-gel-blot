"""Views beside the canvas that follow its rows: the size ruler, the target column, the lane trace."""

from __future__ import annotations

import numpy as np
from karcytics_sdk.plugin.theme_fallback import Colors
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ....analysis.model.bands import Band, Target
from ....analysis.quantify import LaneTrace
from .aligned import AlignedView
from .charts import nice_ticks
from .column_views import LABEL_WIDTH
from .lane_axis import LaneAxis

_TICK_STEPS = (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000)
_MIN_TICK_GAP_PX = 28


class SizeRuler(AlignedView):
    """Rows in pixels, down the left of the canvas. Shows kDa once a ladder is calibrated (Phase 6)."""

    follows = "y"

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(axis, parent)
        self.setFixedWidth(LABEL_WIDTH)
        self.setToolTip("Distance down the blot, in pixels. Sizes in kDa need a calibrated ladder.")
        self._height = 0

    def set_image_height(self, height: int) -> None:
        self._height = height
        self.update()

    def paint(self, painter: QPainter) -> None:
        if not self._height:
            return
        per_px = abs(self.axis.y_in(self, 100) - self.axis.y_in(self, 0)) / 100 or 1.0
        step = next((s for s in _TICK_STEPS if s * per_px >= _MIN_TICK_GAP_PX), _TICK_STEPS[-1])
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        painter.drawText(QRectF(0, 0, self.width() - 4, 14), Qt.AlignmentFlag.AlignRight, "px")
        for row in range(0, self._height + 1, step):
            y = self.axis.y_in(self, row)
            if 20 <= y <= self.height():
                painter.drawLine(QPointF(self.width() - 6, y), QPointF(self.width(), y))
                painter.drawText(
                    QRectF(0, y - 7, self.width() - 8, 14), Qt.AlignmentFlag.AlignRight, str(row)
                )
        at, row_y = self.pointer_at(), self.axis.pointer.y
        if at is not None and row_y is not None and at >= 20:
            box = QRectF(2, at - 8, self.width() - 4, 16)
            painter.fillRect(box, QColor(Colors.ACCENT_PRIMARY))
            painter.setPen(QPen(QColor(Colors.BG_DARKEST)))
            painter.drawText(
                box.adjusted(0, 0, -6, 0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{row_y:.0f}",
            )


class TargetColumn(AlignedView):
    """Each row of bands at its height: named targets in bold, unnamed rows ready to be named."""

    follows = "y"

    target_clicked = Signal(object)  # Target
    name_requested = Signal(object)  # Target

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(axis, parent)
        self.setFixedWidth(130)
        self.setMouseTracking(True)
        self._rows: list[Target] = []
        self._selected = ""

    def set_rows(self, rows: list[Target], selected: str) -> None:
        self._rows, self._selected = rows, selected
        self.update()

    def _row_rect(self, row: Target) -> QRectF:
        top, bottom = self.axis.y_in(self, row.top), self.axis.y_in(self, row.bottom)
        middle = (top + bottom) / 2
        return QRectF(4, middle - 9, self.width() - 8, 18)

    def paint(self, painter: QPainter) -> None:
        pointed_y = self.axis.pointer.y
        for row in self._rows:
            rect = self._row_rect(row)
            if pointed_y is not None and row.top <= pointed_y <= row.bottom:
                tint = QColor(Colors.FG_PRIMARY)
                tint.setAlpha(25)
                painter.fillRect(rect, tint)
            if row.name == self._selected:
                fill = QColor(Colors.ACCENT_PRIMARY)
                fill.setAlpha(50)
                painter.fillRect(rect, fill)
            font = QFont(painter.font())
            font.setBold(row.named)
            painter.setFont(font)
            painter.setPen(QPen(QColor(Colors.FG_PRIMARY if row.named else Colors.FG_SECONDARY)))
            text = row.name if row.named else f"Name… (y {round((row.top + row.bottom) / 2)})"
            if row.named and row.expected_kda:
                text += f"  {row.expected_kda:g} kDa"
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    def _row_at(self, y: float) -> Target | None:
        return next((r for r in self._rows if self._row_rect(r).contains(QPointF(8, y))), None)

    def mousePressEvent(self, event) -> None:
        row = self._row_at(event.position().y())
        if row is None:
            return
        if row.named:
            self.target_clicked.emit(row)
        else:
            self.name_requested.emit(row)

    def mouseDoubleClickEvent(self, event) -> None:
        row = self._row_at(event.position().y())
        if row is not None:
            self.name_requested.emit(row)

    def mouseMoveEvent(self, event) -> None:
        self.point_at(event)
        row = self._row_at(event.position().y())
        self.setCursor(Qt.CursorShape.PointingHandCursor if row else Qt.CursorShape.ArrowCursor)
        self.setToolTip(
            ""
            if row is None
            else "Click to select · double-click to rename"
            if row.named
            else "Click to name this target"
        )


class LaneTraceView(AlignedView):
    """The selected lane's profile, its background and band windows, drawn down the page."""

    follows = "y"

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(axis, parent)
        self.setMinimumWidth(150)
        self._trace: LaneTrace | None = None
        self._bands: list[Band] = []
        self._title = ""

    def set_trace(self, trace: LaneTrace | None, bands: list[Band], title: str) -> None:
        self._trace, self._bands, self._title = trace, bands, title
        self.update()

    def paint(self, painter: QPainter) -> None:
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        if self._trace is None:
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "Click a lane\nto see its profile"
            )
            return
        trace = self._trace
        top = max(float(np.max(trace.profile)), 1e-6)
        width = self.width() - 12

        def x(value: float) -> float:
            return 6 + width * value / top

        self._signal_axis(painter, top, x)

        fill = QColor(Colors.ACCENT_SUCCESS)
        fill.setAlpha(60)
        for band in self._bands:
            y0, y1 = self.axis.y_in(self, band.top), self.axis.y_in(self, band.bottom)
            painter.fillRect(QRectF(6, y0, width, y1 - y0), fill)
        for values, color, style in (
            (trace.baseline, Colors.FG_SECONDARY, Qt.PenStyle.DashLine),
            (trace.profile, Colors.ACCENT_PRIMARY, Qt.PenStyle.SolidLine),
        ):
            path = QPainterPath()
            for i, value in enumerate(values):
                point = QPointF(x(float(value)), self.axis.y_in(self, trace.top + i))
                path.lineTo(point) if i else path.moveTo(point)
            painter.setPen(QPen(QColor(color), 1.4, style))
            painter.drawPath(path)
        self._row_readout(painter, trace)

    def _signal_axis(self, painter: QPainter, top: float, x) -> None:
        """Signal ticks along the top, so the profile reads in numbers."""
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        painter.drawLine(QPointF(6, 16), QPointF(self.width() - 6, 16))
        for value in nice_ticks(0.0, top, 3):
            sx = x(value)
            painter.drawLine(QPointF(sx, 13), QPointF(sx, 16))
            painter.drawText(
                QRectF(sx - 20, 0, 40, 12), Qt.AlignmentFlag.AlignHCenter, f"{value:g}"
            )
        painter.drawText(
            QRectF(6, 17, self.width() - 12, 12), Qt.AlignmentFlag.AlignRight, "signal →"
        )

    def _row_readout(self, painter: QPainter, trace: LaneTrace) -> None:
        """The profile and background at the pointed row."""
        y = self.axis.pointer.y
        if y is None or not 0 <= int(y) - trace.top < len(trace.profile):
            return
        i = int(y) - trace.top
        at = self.axis.y_in(self, y)
        painter.setPen(QPen(QColor(Colors.FG_PRIMARY)))
        painter.drawText(
            QRectF(8, at - 15, self.width() - 16, 13),
            Qt.AlignmentFlag.AlignRight,
            f"{trace.profile[i]:.3f} (bg {trace.baseline[i]:.3f})",
        )
