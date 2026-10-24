"""Views above and below the canvas that follow its lanes: the loading plan and the results strip."""

from __future__ import annotations

import math

import pandas as pd
from karcytics_sdk.plugin import BioLineEdit, BioMenu
from karcytics_sdk.plugin.theme_fallback import Colors
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ....analysis.model.geometry import LaneGeometry
from ....analysis.model.plan import LaneKind, LaneSpec, LoadingPlan
from .aligned import AlignedView
from .lane_axis import LaneAxis

ROW_HEIGHT = 20


def _highlight() -> QColor:
    """The tint over whatever the pointer is on."""
    color = QColor(Colors.ACCENT_PRIMARY)
    color.setAlpha(45)
    return color


LABEL_WIDTH = 64  # the width of the ruler below, so the row labels sit over it


class PlanHeader(AlignedView):
    """The loading plan, one column per lane: name, kind, each factor, replicate. Click a cell to edit it."""

    follows = "x"
    pointer_start = LABEL_WIDTH

    plan_edited = Signal(object)  # LoadingPlan
    factor_menu_requested = Signal(str)  # a factor row's label was clicked

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(axis, parent)
        self._plan = LoadingPlan()
        self._lanes = LaneGeometry()
        self._editor: BioLineEdit | None = None
        self.setMouseTracking(True)
        self._resize()

    def set_plan(self, plan: LoadingPlan, lanes: LaneGeometry) -> None:
        self._plan, self._lanes = plan, lanes
        self._resize()
        self.update()

    def _rows(self) -> list[str]:
        return ["Name", "Kind", *self._plan.factor_names, "Replicate"]

    def _resize(self) -> None:
        self.setFixedHeight(ROW_HEIGHT * len(self._rows()) + 4)

    def _cell(self, lane: int, row: int) -> QRectF:
        geometry = self._lanes.lanes[lane]
        left, right = self.axis.x_in(self, geometry.left), self.axis.x_in(self, geometry.right)
        return QRectF(left + 1, 2 + row * ROW_HEIGHT, right - left - 2, ROW_HEIGHT - 2)

    def _value(self, spec: LaneSpec, row: str) -> str:
        return spec.cell(row)

    def paint(self, painter: QPainter) -> None:
        rows = self._rows()
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        for r, title in enumerate(rows):
            painter.drawText(
                QRectF(2, 2 + r * ROW_HEIGHT, LABEL_WIDTH - 4, ROW_HEIGHT),
                Qt.AlignmentFlag.AlignVCenter,
                title,
            )
        pointed = self._pointed_lane()
        for lane in range(len(self._lanes)):
            spec = self._plan.spec(lane)
            for r, row in enumerate(rows):
                rect = self._cell(lane, r)
                if rect.right() < LABEL_WIDTH:
                    continue
                kind_colour = {
                    LaneKind.LADDER: Colors.ACCENT_WARNING,
                    LaneKind.BLANK: Colors.FG_DISABLED,
                }
                fill = QColor(
                    kind_colour.get(spec.kind, Colors.BG_MEDIUM)
                    if row == "Kind"
                    else Colors.BG_MEDIUM
                )
                fill.setAlpha(110 if row == "Kind" else 255)
                painter.fillRect(rect, fill)
                if lane == pointed:
                    painter.fillRect(rect, _highlight())
                value = self._value(spec, row)
                placeholder = not value and row == "Name"
                painter.setPen(
                    QPen(QColor(Colors.FG_DISABLED if placeholder else Colors.FG_PRIMARY))
                )
                text = f"Lane {lane + 1}" if placeholder else value
                painter.drawText(
                    rect,
                    Qt.AlignmentFlag.AlignCenter,
                    painter.fontMetrics().elidedText(
                        text, Qt.TextElideMode.ElideRight, int(rect.width())
                    ),
                )

    def _pointed_lane(self) -> int | None:
        x = self.axis.pointer.x
        return None if x is None else self._lanes.lane_at(x)

    def _hit(self, point: QPointF) -> tuple[int, int] | None:
        for lane in range(len(self._lanes)):
            for r in range(len(self._rows())):
                if self._cell(lane, r).contains(point):
                    return lane, r
        return None

    def mouseMoveEvent(self, event) -> None:
        self.point_at(event)
        hit = self._hit(event.position())
        self.setCursor(Qt.CursorShape.IBeamCursor if hit else Qt.CursorShape.ArrowCursor)
        self.setToolTip(
            "Click to edit. Paste a whole plan from a spreadsheet in the Lanes step." if hit else ""
        )

    def mousePressEvent(self, event) -> None:
        point = event.position()
        if point.x() < LABEL_WIDTH:
            index = int((point.y() - 2) // ROW_HEIGHT)
            rows = self._rows()
            if 0 <= index < len(rows) and rows[index] in self._plan.factor_names:
                self.factor_menu_requested.emit(rows[index])
            return
        hit = self._hit(point)
        if hit is None:
            return
        lane, r = hit
        row = self._rows()[r]
        if row == "Kind":
            self._choose_kind(lane, event.globalPosition().toPoint())
        else:
            self._edit_text(lane, row, self._cell(lane, r))

    def _write(self, lane: int, row: str, value: str) -> None:
        plan = self._plan.covering(len(self._lanes))
        self.plan_edited.emit(plan.with_spec(lane, plan.spec(lane).with_cell(row, value)))

    def _choose_kind(self, lane: int, where) -> None:
        menu = BioMenu(self)
        for kind in LaneKind:
            action = menu.addAction(kind.label)
            action.triggered.connect(lambda _=False, k=kind: self._set_kind(lane, k))
        menu.exec(where)

    def _set_kind(self, lane: int, kind: LaneKind) -> None:
        self.plan_edited.emit(self._plan.covering(len(self._lanes)).with_kind(lane, kind))

    def _edit_text(self, lane: int, row: str, rect: QRectF) -> None:
        if self._editor is not None:
            self._editor.deleteLater()
        editor = BioLineEdit(self._value(self._plan.spec(lane), row), self)
        editor.setGeometry(rect.toRect().adjusted(-2, -2, 2, 2))
        editor.selectAll()
        editor.show()
        editor.setFocus()

        def finish() -> None:
            if self._editor is editor:
                self._editor = None
                text = editor.text().strip()
                editor.deleteLater()
                if text != self._value(self._plan.spec(lane), row):
                    self._write(lane, row, text)

        editor.editingFinished.connect(finish)
        self._editor = editor


class ResultsStrip(AlignedView):
    """One bar per lane for the selected target, under its lane. Saturated values are hatched and marked ≥."""

    follows = "x"
    pointer_start = LABEL_WIDTH

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(axis, parent)
        self.setFixedHeight(96)
        self._lanes = LaneGeometry()
        self._rows = pd.DataFrame()
        self._metric = ""

    def set_results(self, lanes: LaneGeometry, rows: pd.DataFrame, metric: str) -> None:
        """`rows`: results for one target; `metric`: the column shown."""
        self._lanes, self._rows, self._metric = lanes, rows, metric
        self.update()

    def paint(self, painter: QPainter) -> None:
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        title = {
            "fold_change": "Fold\nchange",
            "normalized": "Normal-\nised",
            "area": "Signal",
        }.get(self._metric, "")
        painter.drawText(QRectF(2, 4, LABEL_WIDTH - 4, 40), Qt.AlignmentFlag.AlignLeft, title)
        if self._rows.empty or not self._metric:
            painter.drawText(
                self.rect().adjusted(LABEL_WIDTH, 0, 0, 0),
                Qt.AlignmentFlag.AlignCenter,
                "Results appear here once bands are found",
            )
            return
        values = {
            int(r.lane): (float(getattr(r, self._metric)), bool(r.saturated))
            for r in self._rows.itertuples()
        }
        finite = [v for v, _ in values.values() if math.isfinite(v)]
        top = max(finite, default=0.0) or 1.0
        base = self.height() - 18
        for lane, (value, saturated) in values.items():
            if lane >= len(self._lanes) or not math.isfinite(value):
                continue
            geometry = self._lanes.lanes[lane]
            left, right = self.axis.x_in(self, geometry.left), self.axis.x_in(self, geometry.right)
            if right < LABEL_WIDTH:
                continue
            bar_width = (right - left) * 0.6
            height = (base - 6) * value / top
            bar = QRectF((left + right - bar_width) / 2, base - height, bar_width, height)
            colour = QColor(Colors.ACCENT_PRIMARY)
            if self.axis.pointer.x is not None and self._lanes.lane_at(self.axis.pointer.x) == lane:
                painter.fillRect(QRectF(left, 2, right - left, base), _highlight())
            painter.fillRect(bar, colour)
            if saturated:
                painter.fillRect(bar, QBrush(QColor(Colors.BG_DARKEST), Qt.BrushStyle.BDiagPattern))
            painter.setPen(QPen(QColor(Colors.FG_PRIMARY)))
            label = f"{'≥' if saturated else ''}{value:.2f}"
            painter.drawText(
                QRectF(left, base + 2, right - left, 14), Qt.AlignmentFlag.AlignCenter, label
            )


class ColumnProfile(AlignedView):
    """Signal summed down each column, under its column: lanes are hills, the gaps are dips."""

    follows = "x"
    pointer_start = LABEL_WIDTH

    def __init__(self, axis: LaneAxis, parent: QWidget | None = None) -> None:
        super().__init__(axis, parent)
        self.setFixedHeight(72)
        self._values: list[float] = []
        self._lanes = LaneGeometry()

    def set_profile(self, values: list[float], lanes: LaneGeometry) -> None:
        self._values, self._lanes = values, lanes
        self.update()

    def paint(self, painter: QPainter) -> None:
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        if not self._values:
            return
        low, high = min(self._values), max(self._values)
        span = high - low or 1.0
        for value, y in (
            (high, 8.0),
            (low, self.height() - 6.0),
        ):  # the signal scale, top and bottom
            painter.drawText(
                QRectF(2, y - 7, LABEL_WIDTH - 6, 14), Qt.AlignmentFlag.AlignRight, f"{value:.2f}"
            )
        self._column_readout(painter, low, span)
        base, room = self.height() - 6, self.height() - 14
        step = max(1, len(self._values) // max(self.width(), 1))
        points = [
            QPointF(self.axis.x_in(self, x), base - room * (self._values[x] - low) / span)
            for x in range(0, len(self._values), step)
        ]
        points = [p for p in points if p.x() >= LABEL_WIDTH]
        painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1.3))
        painter.drawPolyline(points)
        painter.setPen(QPen(QColor(Colors.ACCENT_WARNING), 1, Qt.PenStyle.DashLine))
        for lane in self._lanes.lanes:
            for x in (lane.left, lane.right):
                sx = self.axis.x_in(self, x)
                if sx >= LABEL_WIDTH:
                    painter.drawLine(QPointF(sx, 4), QPointF(sx, base))

    def _column_readout(self, painter: QPainter, low: float, span: float) -> None:
        """The value under the pointer, beside its line."""
        x = self.axis.pointer.x
        if x is None or not 0 <= int(x) < len(self._values):
            return
        at = self.axis.x_in(self, x)
        if at < LABEL_WIDTH:
            return
        painter.save()
        painter.setPen(QPen(QColor(Colors.FG_PRIMARY)))
        painter.drawText(QPointF(at + 4, 12), f"x {x:.0f} · {self._values[int(x)]:.3f}")
        painter.restore()
