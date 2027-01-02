"""Compare: each group's mean, spread and ratio for one protein, as a sentence, a chart and tables.

Groups come from the loading plan's factors (Name samples). The numbers
are descriptive; the statistical tests, with the recommendation and the
assumption checks, arrive with the SDK statistics in Phase 7.
"""

from __future__ import annotations

import math

import pandas as pd
from karcytics_sdk.plugin import BioToggleButton
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ....analysis.export import metric_of
from ....analysis.groups import group_labels, group_summary, group_values
from ....analysis.session import BlotSession
from ..widgets import Card, PaneHeader, Placeholder, fill_table, make_table
from .options import ViewChoices

METRIC_WORDS = {"fold_change": "fold change", "normalized": "normalised signal", "area": "signal"}


class GroupChart(QWidget):
    """A bar per group (its mean), whiskers for the chosen spread, and a dot per lane."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(220)
        self._summary = pd.DataFrame()
        self._values: dict[str, list[float]] = {}
        self._error = "95% CI"
        self._dots = True
        self._unit = ""
        theme_manager.connect(self.update)

    def show_groups(
        self,
        summary: pd.DataFrame,
        values: dict[str, list[float]],
        error: str,
        dots: bool,
        unit: str,
    ) -> None:
        self._summary, self._values, self._error, self._dots, self._unit = (
            summary,
            values,
            error,
            dots,
            unit,
        )
        self.update()

    def _whisker(self, row) -> tuple[float, float]:
        """The range the chosen spread spans (worked out on the logs for a geometric mean)."""
        if self._error == "SD":
            return row["sd_low"], row["sd_high"]
        if self._error == "SEM":
            return row["sem_low"], row["sem_high"]
        return row["ci_low"], row["ci_high"]

    def paintEvent(self, event) -> None:
        if self._summary.empty:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(52, 16, -12, -34)
        highs = [v for vals in self._values.values() for v in vals if math.isfinite(v)]
        highs += [
            self._whisker(r)[1]
            for _, r in self._summary.iterrows()
            if math.isfinite(self._whisker(r)[1])
        ]
        top = max(highs, default=1.0) * 1.15 or 1.0

        def y(value: float) -> float:
            return area.bottom() - area.height() * max(value, 0.0) / top

        painter.setPen(QPen(QColor(Colors.BORDER)))
        ticks = 5
        for i in range(ticks + 1):
            value = top * i / ticks
            painter.drawLine(QPointF(area.left(), y(value)), QPointF(area.right(), y(value)))
            painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
            painter.drawText(
                QRectF(0, y(value) - 8, area.left() - 6, 16),
                Qt.AlignmentFlag.AlignRight,
                f"{value:.3g}",
            )
            painter.setPen(QPen(QColor(Colors.BORDER)))
        painter.save()
        painter.translate(12, area.center().y())
        painter.rotate(-90)
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        painter.drawText(
            QRectF(-area.height() / 2, -10, area.height(), 16),
            Qt.AlignmentFlag.AlignCenter,
            self._unit,
        )
        painter.restore()
        groups = list(self._summary.iterrows())
        slot = area.width() / len(groups)
        palette = (
            Colors.CHART_COLORS
            if isinstance(Colors.CHART_COLORS, list)
            else [Colors.ACCENT_PRIMARY]
        )
        for k, (_, row) in enumerate(groups):
            centre = area.left() + slot * (k + 0.5)
            width = min(90.0, slot * 0.5)
            colour = QColor(palette[k % len(palette)])
            colour.setAlpha(190)
            if math.isfinite(row["mean"]):
                painter.fillRect(
                    QRectF(
                        centre - width / 2, y(row["mean"]), width, area.bottom() - y(row["mean"])
                    ),
                    colour,
                )
            low, high = self._whisker(row)
            if math.isfinite(low) and math.isfinite(high):
                painter.setPen(QPen(QColor(Colors.FG_PRIMARY), 1.5))
                painter.drawLine(QPointF(centre, y(low)), QPointF(centre, y(high)))
                for v in (low, high):
                    painter.drawLine(QPointF(centre - 9, y(v)), QPointF(centre + 9, y(v)))
            if self._dots:
                values = [v for v in self._values.get(row["group"], []) if math.isfinite(v)]
                painter.setPen(QPen(QColor(Colors.FG_PRIMARY), 1.2))
                painter.setBrush(QColor(Colors.BG_DARK))
                for j, v in enumerate(values):
                    offset = (j - (len(values) - 1) / 2) * 12
                    painter.drawEllipse(QPointF(centre + offset, y(v)), 4.5, 4.5)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(Colors.FG_PRIMARY)))
            painter.drawText(
                QRectF(centre - slot / 2, area.bottom() + 6, slot, 18),
                Qt.AlignmentFlag.AlignCenter,
                str(row["group"]),
            )
        painter.end()


def _fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}g}" if math.isfinite(value) else "—"


class CompareView(QWidget):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.choices = choices
        choices.changed.connect(self.refresh)

        self.tabs = QHBoxLayout()
        self.tabs.setSpacing(4)
        self.answer = QLabel("")
        self.answer.setWordWrap(True)
        self.answer.setTextFormat(Qt.TextFormat.RichText)
        theme_manager.apply_style(self.answer, "color: {FG_PRIMARY}; font-size: 14px;")
        head = Card()
        line = QHBoxLayout()
        line.addLayout(self.tabs)
        line.addSpacing(10)
        line.addWidget(self.answer, 1)
        head.layout_.addLayout(line)

        self.chart_header = PaneHeader("", "")
        self.chart = GroupChart()
        chart_card = Card()
        chart_card.layout_.addWidget(self.chart_header)
        chart_card.layout_.addWidget(self.chart, 1)

        self.groups = make_table(
            ["Group", "n", "Mean", "SD", "SEM", "95% CI", "CV%", "Ratio"], stretch=False
        )
        groups_card = Card()
        groups_card.layout_.addWidget(PaneHeader("Groups", "select and Ctrl + C to copy"))
        groups_card.layout_.addWidget(self.groups)
        self.lanes = make_table(["Lane", "Group", "Value"], stretch=False)
        lanes_card = Card()
        lanes_card.layout_.addWidget(PaneHeader("Lanes", "every value that went into the groups"))
        lanes_card.layout_.addWidget(self.lanes)
        self.verdicts = QLabel("")
        self.verdicts.setWordWrap(True)
        self.verdicts.setTextFormat(Qt.TextFormat.RichText)
        theme_manager.apply_style(self.verdicts, "color: {FG_SECONDARY};")
        trust = Card()
        trust.layout_.addWidget(PaneHeader("Before you trust it"))
        trust.layout_.addWidget(self.verdicts)
        right = QVBoxLayout()
        right.setSpacing(10)
        for card in (groups_card, lanes_card, trust):
            right.addWidget(card)
        right.addStretch()

        body = QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(chart_card, 1)
        body.addLayout(right, 1)
        self.empty = Placeholder(
            "Nothing to compare yet",
            "Compare needs a named protein (Name proteins) and lanes in at least two groups: give "
            "the lanes a factor such as Treatment in Name samples.",
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(head)
        layout.addLayout(body, 1)
        layout.addWidget(self.empty, 1)
        self._tab_buttons: list[BioToggleButton] = []
        self._body = [chart_card, groups_card, lanes_card, trust]

    def _targets(self) -> list[str]:
        return [t.name for t in self.session.membrane.targets if t.named]

    def _show_tabs(self, targets: list[str], current: str) -> None:
        if [b.text() for b in self._tab_buttons] != targets:
            for b in self._tab_buttons:
                b.deleteLater()
            self._tab_buttons = []
            for name in targets:
                b = BioToggleButton(name)
                b.clicked.connect(lambda _=False, n=name: self._pick(n))
                self.tabs.addWidget(b)
                self._tab_buttons.append(b)
        for b in self._tab_buttons:
            b.setChecked(b.text() == current)

    def _pick(self, target: str) -> None:
        self.choices.compare.target = target
        self.choices.changed.emit()

    def refresh(self) -> None:
        m = self.session.membrane
        targets = self._targets()
        c = self.choices.compare
        target = c.target if c.target in targets else (targets[0] if targets else "")
        self._show_tabs(targets, target)
        results = self.session.results().frame
        metric = metric_of(results)
        summary = (
            group_summary(results, m.plan, target, metric, c.reference)
            if target
            else pd.DataFrame()
        )
        ok = len(summary) >= 2
        self.empty.setVisible(not ok)
        for card in self._body:
            card.setVisible(ok)
        if not ok:
            self.answer.setText("")
            return
        values = group_values(results, m.plan, target, metric)
        unit = METRIC_WORDS[metric]
        geometric = bool((summary["average"] == "geometric").all())
        mean_words = "geometric mean" if geometric else "mean"
        self.chart_header.title.setText(f"{target} · {unit}")
        self.chart_header.set_note(f"bars: {mean_words} · whiskers: {c.error} · dots: lanes")
        self.chart.show_groups(summary, values, c.error, c.dots, unit)
        reference = (
            summary.iloc[0] if not c.reference else summary[summary["group"] == c.reference].iloc[0]
        )
        others = summary[summary["group"] != reference["group"]]
        phrases = [
            f"<b>{r['group']}</b> is <b>{_fmt(r['ratio'], 2)}×</b> {reference['group']}"
            for _, r in others.iterrows()
        ]
        bounded = bool((summary["bounds"] > 0).any())
        self.answer.setText(
            f"{target}: "
            + "; ".join(phrases)
            + f" ({mean_words}s of {unit}, n = "
            + "/".join(str(int(n)) for n in summary["n"])
            + " lanes on this blot)."
            + (" * includes saturated lanes, so that mean is a bound." if bounded else "")
        )

        def spread(value: float) -> str:  # a factor for a geometric mean: ×1.3, not ± 0.3
            return f"×{_fmt(value)}" if geometric and math.isfinite(value) else _fmt(value)

        fill_table(
            self.groups,
            [
                [str(r["group"]), str(int(r["n"])),
                 _fmt(r["mean"]) + ("*" if r["bounds"] else ""), spread(r["sd"]), spread(r["sem"]),
                 f"{_fmt(r['ci_low'])} – {_fmt(r['ci_high'])}", _fmt(r["cv"], 2), _fmt(r["ratio"])]
                for _, r in summary.iterrows()
            ],
        )  # fmt: skip
        rows = results[results["target"] == target]
        group_of = {lane: g for g, lanes in group_labels(m.plan).items() for lane in lanes}
        lane_rows = [
            [str(r.lane_name), group_of[int(r.lane)],
             f"{'≥' if r.saturated else ''}{_fmt(float(getattr(r, metric)))}"]
            for r in rows.itertuples()
            if int(r.lane) in group_of
        ]  # fmt: skip
        fill_table(self.lanes, lane_rows)
        self.verdicts.setText(self._verdicts(summary, rows))

    def _verdicts(self, summary: pd.DataFrame, rows: pd.DataFrame) -> str:
        lines = []
        tick, bang = "<span style='color:%s'>✓</span>", "<span style='color:%s'>!</span>"
        ok, warn = tick % Colors.ACCENT_SUCCESS, bang % Colors.ACCENT_WARNING
        loading = self.session.loading_label()
        if loading:
            lines.append(f"{ok} Normalised to {loading} in each lane.")
        else:
            lines.append(
                f"{warn} Not normalised: differences in loading show up as differences here."
            )
        smallest = int(summary["n"].min())
        if smallest < 3:
            lines.append(
                f"{warn} A group has only {smallest} lane(s). Three or more give a usable spread."
            )
        else:
            lines.append(f"{ok} At least {smallest} lanes in every group.")
        if not rows.empty and rows["saturated"].any():
            lines.append(f"{warn} Some bands are saturated: those values are lower bounds (≥).")
        else:
            lines.append(f"{ok} No saturated bands.")
        lines.append(
            f"{warn} All lanes are on one blot: they show this blot's spread, not the experiment's. "
            "Replicate blots arrive with Experiment mode (Phase 7)."
        )
        return "<br>".join(lines)
