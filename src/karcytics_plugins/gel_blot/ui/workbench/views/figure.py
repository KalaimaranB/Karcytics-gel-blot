"""Figure: a live preview of the planned journal figure (export arrives in Phase 8).

Panel A is a strip per named protein, cut from the blot lane by lane, with
the factor levels above the lanes and the size or row at the left. Panel B
is the first protein's group means. The page is white, as it will print.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ....analysis.export import metric_of
from ....analysis.groups import group_summary, group_values
from ....analysis.model.plan import LaneKind
from ....analysis.session import BlotSession
from ..display import pixmap, shown_image
from ..widgets import Card, PaneHeader, Placeholder
from .options import ViewChoices

# A printed figure is black on white whatever the app theme, so these colours are fixed.
PAPER = QColor("#ffffff")  # karcytics: allow KS240 - print colour, not a theme colour
INK = QColor("#1b1f24")  # karcytics: allow KS240 - print colour, not a theme colour
GREY = QColor("#6b7280")  # karcytics: allow KS240 - print colour, not a theme colour
BARS = (  # karcytics: allow KS240 - print colours (Okabe–Ito), not theme colours
    QColor("#c7ccd3"),  # karcytics: allow KS240 - print colour
    QColor("#3b6fd8"),  # karcytics: allow KS240 - print colour
    QColor("#e69f00"),  # karcytics: allow KS240 - print colour
    QColor("#009e73"),  # karcytics: allow KS240 - print colour
)
STRIP_PAD = 6  # rows above and below a protein's row in its strip
_ASPECT = 1.3  # page width ÷ height


class FigurePreview(QWidget):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.choices = choices

    def _lanes(self) -> list[int]:
        plan, count = self.session.membrane.plan, len(self.session.membrane.lanes)
        hidden = (
            set()
            if self.choices.figure.ladder
            else set(plan.indices(LaneKind.LADDER, LaneKind.BLANK))
        )
        return [i for i in range(count) if i not in hidden]

    def paintEvent(self, event) -> None:
        shown = shown_image(self.session)
        m = self.session.membrane
        targets = [t for t in m.targets if t.named and t.name not in self.choices.figure.hidden]
        if shown is None:
            return
        width = min(self.width() - 20, (self.height() - 20) * _ASPECT)
        page = QRectF(
            (self.width() - width) / 2,
            (self.height() - width / _ASPECT) / 2,
            width,
            width / _ASPECT,
        )
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(page, PAPER)
        unit = page.width() / 60
        font = QFont(painter.font())
        font.setPixelSize(max(9, round(unit * 1.15)))
        painter.setFont(font)
        lanes = self._lanes()
        left, strip_w = page.left() + page.width() * 0.17, page.width() * 0.6
        lane_w = strip_w / max(len(lanes), 1)
        y = page.top() + unit * 2.5
        self._label(painter, "A", page.left() + unit, y, bold=True)
        y += unit * 1.5
        for factor in m.plan.factor_names:
            painter.setPen(QPen(INK))
            painter.drawText(
                QRectF(page.left(), y, left - page.left() - unit, unit * 1.6),
                Qt.AlignmentFlag.AlignRight,
                factor,
            )
            for k, lane in enumerate(lanes):
                painter.drawText(
                    QRectF(left + k * lane_w, y, lane_w, unit * 1.6), Qt.AlignmentFlag.AlignCenter,
                    m.plan.spec(lane).factor(factor),
                )  # fmt: skip
            y += unit * 1.6
        strip_h = unit * 2.6
        for target in targets:
            self._strip(
                painter, shown, target, lanes, QRectF(left, y + unit * 0.4, strip_w, strip_h)
            )
            size = f"{target.expected_kda:g} kDa –" if target.expected_kda else ""
            painter.setPen(QPen(GREY))
            painter.drawText(
                QRectF(page.left(), y, left - page.left() - unit * 0.5, strip_h + unit),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                size,
            )
            painter.setPen(QPen(INK))
            painter.drawText(
                QRectF(left + strip_w + unit, y, page.width() * 0.2, strip_h + unit),
                Qt.AlignmentFlag.AlignVCenter,
                target.name,
            )
            y += strip_h + unit
        if targets:
            self._chart(
                painter,
                targets[0].name,
                QRectF(
                    left + unit * 2,
                    y + unit * 3,
                    strip_w * 0.6,
                    min(page.bottom() - y - unit * 7, page.height() * 0.42),
                ),
                unit,
            )
        painter.setPen(QPen(GREY))
        painter.drawText(
            QRectF(
                page.left() + unit, page.bottom() - unit * 2, page.width() - 2 * unit, unit * 1.6
            ),
            Qt.AlignmentFlag.AlignLeft,
            "B: mean of each group; whiskers 95% CI; dots are lanes.",
        )
        painter.end()

    def _label(self, painter: QPainter, text: str, x: float, y: float, bold: bool = False) -> None:
        font = QFont(painter.font())
        font.setBold(bold)
        painter.save()
        painter.setFont(font)
        painter.setPen(QPen(INK))
        painter.drawText(QPointF(x, y), text)
        painter.restore()

    def _strip(
        self, painter: QPainter, shown: np.ndarray, target, lanes: list[int], area: QRectF
    ) -> None:
        geometry = self.session.membrane.lanes
        top = max(0, target.top - STRIP_PAD)
        bottom = min(shown.shape[0], target.bottom + STRIP_PAD)
        lane_w = area.width() / max(len(lanes), 1)
        for k, lane in enumerate(lanes):
            box = geometry.lanes[lane]
            part = np.ascontiguousarray(shown[top:bottom, box.left : box.right])
            if part.size:
                image = pixmap(part)
                painter.drawPixmap(
                    QRectF(area.left() + k * lane_w + 1, area.top(), lane_w - 2, area.height()),
                    image,
                    QRectF(image.rect()),
                )
        painter.setPen(QPen(INK, 1))
        painter.drawRect(area)

    def _chart(self, painter: QPainter, target: str, area: QRectF, unit: float) -> None:
        results = self.session.results().frame
        metric = metric_of(results)
        summary = group_summary(results, self.session.membrane.plan, target, metric)
        values = group_values(results, self.session.membrane.plan, target, metric)
        if summary.empty or area.height() < unit * 4:
            return
        self._label(painter, "B", area.left() - unit * 3.5, area.top() - unit, bold=True)
        highs = [v for vals in values.values() for v in vals if math.isfinite(v)]
        highs += [float(v) for v in summary["ci_high"] if math.isfinite(v)]
        top = max(highs, default=1.0) * 1.15 or 1.0

        def y(value: float) -> float:
            return area.bottom() - area.height() * max(value, 0.0) / top

        painter.setPen(QPen(INK, 1))
        painter.drawLine(QPointF(area.left(), area.top()), QPointF(area.left(), area.bottom()))
        painter.drawLine(QPointF(area.left(), area.bottom()), QPointF(area.right(), area.bottom()))
        slot = area.width() / len(summary)
        for k, (_, row) in enumerate(summary.iterrows()):
            centre = area.left() + slot * (k + 0.5)
            if math.isfinite(row["mean"]):
                painter.fillRect(
                    QRectF(
                        centre - slot * 0.25,
                        y(row["mean"]),
                        slot * 0.5,
                        area.bottom() - y(row["mean"]),
                    ),
                    BARS[k % len(BARS)],
                )
            if math.isfinite(row["ci_low"]) and math.isfinite(row["ci_high"]):
                painter.setPen(QPen(INK, 1))
                painter.drawLine(
                    QPointF(centre, y(row["ci_low"])), QPointF(centre, y(row["ci_high"]))
                )
            dots = [v for v in values.get(row["group"], []) if math.isfinite(v)]
            painter.setBrush(PAPER)
            painter.setPen(QPen(INK, 1))
            for j, v in enumerate(dots):
                offset = (j - (len(dots) - 1) / 2) * unit * 0.8
                painter.drawEllipse(QPointF(centre + offset, y(v)), unit * 0.3, unit * 0.3)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(INK))
            painter.drawText(
                QRectF(centre - slot / 2, area.bottom() + 2, slot, unit * 1.6),
                Qt.AlignmentFlag.AlignCenter,
                str(row["group"]),
            )


class FigureView(QWidget):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.preview = FigurePreview(session, choices)
        self.empty = Placeholder(
            "No proteins to show", "Name at least one protein row in Name proteins."
        )
        card = Card()
        card.layout_.addWidget(PaneHeader("Figure preview", "the layout export will use (Phase 8)"))
        card.layout_.addWidget(self.preview, 1)
        card.layout_.addWidget(self.empty, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(card)
        choices.changed.connect(self.refresh)

    def refresh(self) -> None:
        named = any(t.named for t in self.session.membrane.targets)
        self.preview.setVisible(named)
        self.empty.setVisible(not named)
        self.preview.update()
