"""The panes beside the blot: whatever helps with the step that is open.

Each pane reads the session (and the shared selection) in ``refresh`` and
draws it; none of them edits anything except the sample table, which
hands its edits back as a new loading plan, and the membrane's image list
(``membrane_views``).
"""

from __future__ import annotations

import math

import numpy as np
from karcytics_sdk.plugin import BioCaptionLabel, BioComboBox, BioTableWidget
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHeaderView, QLabel, QTableWidgetItem, QVBoxLayout, QWidget

from ....analysis.model.plan import LaneKind
from ....analysis.session import BlotSession
from ..display import pixmap, shown_image
from ..widgets import ComingCard, Facts, PaneHeader, Placeholder, fit_rows, make_table, table_cell
from .lane_axis import LaneAxis
from .selection import Selection
from .side_views import LaneTraceView

HISTOGRAM_BINS = 64
LOUPE_HALF_ROWS = 14  # rows above and below the band row the loupe shows
LOUPE_STRETCH = 3  # the loupe's vertical magnification
ACROSS_PAD = 10  # columns shown either side of the lane in the across-lane profile


class Pane(QWidget):
    """A pane beside the blot. Subclasses fill ``body`` and draw in ``refresh``."""

    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(parent)
        self.session = session
        self.selection = selection
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(12, 0, 6, 0)
        self.body.setSpacing(6)

    def refresh(self) -> None:
        raise NotImplementedError


class _Painted(QWidget):
    """A small chart drawn with the theme's colours; subclasses paint in ``draw``."""

    def __init__(self, height: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(height)
        theme_manager.connect(self.update)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(Colors.BORDER)))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        self.draw(painter, QRectF(self.rect()).adjusted(8, 8, -8, -8))
        painter.end()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        raise NotImplementedError


# ── Check image ──────────────────────────────────────────────────────────


class HistogramView(_Painted):
    """How many pixels have each signal, on a log scale; the saturated end in red."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(160, parent)
        self._counts = np.zeros(HISTOGRAM_BINS)
        self._saturated = 0

    def set_counts(self, counts: np.ndarray, saturated: int) -> None:
        self._counts, self._saturated = counts, saturated
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        logs = np.log10(self._counts + 1)
        top = float(logs.max()) or 1.0
        plot = area.adjusted(0, 0, 0, -16)
        width = plot.width() / len(logs)
        for i, value in enumerate(logs):
            height = plot.height() * float(value) / top
            last = i == len(logs) - 1
            color = QColor(
                Colors.ACCENT_DANGER if last and self._saturated else Colors.ACCENT_PRIMARY
            )
            color.setAlpha(200)
            painter.fillRect(
                QRectF(plot.left() + i * width, plot.bottom() - height, max(width - 1, 1), height),
                color,
            )
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        painter.drawText(
            area, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, "background"
        )
        painter.drawText(
            area, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, "strongest signal →"
        )


class ImagePane(Pane):
    """The membrane's images (`images`, a list above), then the measured image's histogram and facts."""

    def __init__(
        self,
        session: BlotSession,
        selection: Selection,
        images: QWidget | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(session, selection, parent)
        self.images = images
        if images is not None:
            self.body.addWidget(images)
        self.body.addWidget(PaneHeader("Signal histogram", "every pixel · log scale"))
        self.histogram = HistogramView()
        self.body.addWidget(self.histogram)
        self.facts = Facts()
        self.body.addWidget(self.facts)
        self.body.addWidget(
            BioCaptionLabel(
                "A tall red bar at the right means bands are burnt out: their true signal is "
                "higher than the file can hold. Use a shorter exposure if you can."
            )
        )
        self.body.addStretch()

    def refresh(self) -> None:
        image, measured, entry = (
            self.session.blot_image(),
            self.session.measured(),
            self.session.membrane.image,
        )
        if image is None or measured is None or entry is None:
            return
        counts, _ = np.histogram(measured.signal, bins=HISTOGRAM_BINS, range=(0.0, 1.0))
        saturated = int(measured.saturated.sum())
        self.histogram.set_counts(counts.astype(float), saturated)
        h, w = image.shape
        kind = "colour" if image.is_colour else "greyscale"
        channels = ", ".join(image.channel_names) if image.channel_names else "one"
        self.facts.set_facts(
            [
                ("File", entry.title),
                ("Format", f"{image.bit_depth}-bit {kind}"),
                ("Size", f"{w} × {h} px"),
                ("Channels", channels),
                (
                    "Saturated",
                    f"{saturated} pixels ({100 * saturated / measured.saturated.size:.2f}%)",
                ),
                ("Bands", "dark on light" if measured.dark_bands else "light on dark"),
            ]
        )


# ── Straighten ───────────────────────────────────────────────────────────


def busiest_row(signal: np.ndarray) -> int:
    """The image row with the most signal across the blot (a band row), ignoring the edges."""
    means = signal.mean(axis=1)
    margin = max(1, len(means) // 20)
    return margin + int(np.argmax(means[margin:-margin])) if len(means) > 2 * margin else 0


class LoupeView(_Painted):
    """One band row of the image, stretched vertically, with a level line through it."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(2 * LOUPE_HALF_ROWS * LOUPE_STRETCH + 16, parent)
        self._image: np.ndarray | None = None

    def set_rows(self, image: np.ndarray | None) -> None:
        self._image = image
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        if self._image is None:
            return
        painter.drawPixmap(area, pixmap(self._image), QRectF(pixmap(self._image).rect()))
        painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1.5))
        middle = area.center().y()
        painter.drawLine(QPointF(area.left(), middle), QPointF(area.right(), middle))


class HeightsView(_Painted):
    """The busiest band row's height in each lane: a flat line means the blot is level."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(110, parent)
        self._offsets: list[float] = []

    def set_offsets(self, offsets: list[float]) -> None:
        self._offsets = offsets
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        middle = area.center().y()
        pen = QPen(QColor(Colors.ACCENT_PRIMARY), 1, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawLine(QPointF(area.left(), middle), QPointF(area.right(), middle))
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        if len(self._offsets) < 2:
            painter.drawText(
                area, Qt.AlignmentFlag.AlignCenter, "Bands are found after straightening"
            )
            return
        spread = max(self._offsets) - min(self._offsets)
        scale = (area.height() / 2 - 10) / max(abs(v) for v in self._offsets) if spread else 0.0
        color = QColor(Colors.ACCENT_SUCCESS if spread <= 3 else Colors.ACCENT_WARNING)
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        step = area.width() / (len(self._offsets) - 1)
        for i, value in enumerate(self._offsets):
            painter.drawEllipse(QPointF(area.left() + i * step, middle + value * scale), 4, 4)
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
        text = "level" if spread <= 3 else f"{spread:.0f} px between the highest and lowest band"
        painter.drawText(area, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, text)


class StraightenPane(Pane):
    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.header = PaneHeader("Zoom on one band row", "the bands should sit on the line")
        self.body.addWidget(self.header)
        self.loupe = LoupeView()
        self.body.addWidget(self.loupe)
        self.body.addWidget(
            BioCaptionLabel(
                f"The row is stretched {LOUPE_STRETCH}× in height, so a slope is easy to see."
            )
        )
        self.body.addSpacing(8)
        self.body.addWidget(PaneHeader("Band height, lane by lane", "flat means level"))
        self.heights = HeightsView()
        self.body.addWidget(self.heights)
        self.body.addStretch()

    def refresh(self) -> None:
        shown, measured = shown_image(self.session), self.session.measured()
        if shown is None or measured is None:
            return
        row = busiest_row(measured.signal)
        top, bottom = max(0, row - LOUPE_HALF_ROWS), row + LOUPE_HALF_ROWS
        self.loupe.set_rows(np.ascontiguousarray(shown[top:bottom]))
        self.header.set_note(f"rows {top}–{bottom} · the bands should sit on the line")
        rows = self.session.band_table().rows
        busiest = max(
            rows, key=lambda r: sum(r.holds(b) for b in self.session.membrane.bands), default=None
        )
        if busiest is None:
            self.heights.set_offsets([])
            return
        positions = [
            b.position
            for lane in range(len(self.session.membrane.lanes))
            for b in self.session.membrane.lane_bands(lane)
            if busiest.holds(b)
        ]
        median = float(np.median(positions)) if positions else 0.0
        self.heights.set_offsets([p - median for p in positions])


# ── Crop ─────────────────────────────────────────────────────────────────


class CropPane(Pane):
    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.body.addWidget(PaneHeader("What you keep", "lanes are searched for inside the frame"))
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(160)
        self.body.addWidget(self.preview)
        self.facts = Facts()
        self.body.addWidget(self.facts)
        self.body.addStretch()

    def refresh(self) -> None:
        shown, entry = shown_image(self.session), self.session.membrane.image
        if shown is None or entry is None:
            return
        h, w = shown.shape
        crop = entry.crop.clipped(shown.shape) if entry.crop else None
        part = shown[crop.y : crop.bottom, crop.x : crop.right] if crop else shown
        kept = part.shape[0] * part.shape[1]
        image = pixmap(np.ascontiguousarray(part))
        width = max(self.width() - 24, 120)
        self.preview.setPixmap(
            image.scaled(width, max(self.height() // 2, 160), Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
        )  # fmt: skip
        self.facts.set_facts(
            [
                ("Kept", f"{part.shape[1]} × {part.shape[0]} px"),
                ("Trimmed", f"{100 * (1 - kept / (h * w)):.0f}% of the image"),
                ("Excluded", f"{len(entry.exclusions)} region(s)" if entry.exclusions else "none"),
            ]
        )


# ── Find lanes ───────────────────────────────────────────────────────────


class AcrossView(_Painted):
    """The selected lane's signal from left to right, with its frame's edges dashed."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(130, parent)
        self._values = np.zeros(0)
        self._edges: tuple[float, float] = (0.0, 0.0)

    def set_profile(self, values: np.ndarray, edges: tuple[float, float]) -> None:
        self._values, self._edges = values, edges
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        values = self._values
        if len(values) < 2:
            painter.setPen(QPen(QColor(Colors.FG_SECONDARY)))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "Click a lane to check its edges")
            return
        low, high = float(values.min()), float(values.max())
        span = high - low or 1.0

        def x(i: float) -> float:
            return area.left() + area.width() * i / (len(values) - 1)

        path = QPainterPath(QPointF(x(0), area.bottom()))
        for i, v in enumerate(values):
            path.lineTo(QPointF(x(i), area.bottom() - area.height() * (float(v) - low) / span))
        path.lineTo(QPointF(x(len(values) - 1), area.bottom()))
        fill = QColor(Colors.ACCENT_PRIMARY)
        fill.setAlpha(50)
        painter.fillPath(path, fill)
        painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1.5))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(Colors.ACCENT_WARNING), 1.2, Qt.PenStyle.DashLine))
        for edge in self._edges:
            painter.drawLine(QPointF(x(edge), area.top()), QPointF(x(edge), area.bottom()))


class LanesPane(Pane):
    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.body.addWidget(PaneHeader("Lanes found", "edges in pixels · drag them on the blot"))
        self.table = make_table(["Lane", "Left", "Right", "Width"])
        self.table.cellClicked.connect(lambda r, _c: self.selection.select(r, None))
        self.body.addWidget(self.table)
        self.across_header = PaneHeader("Across the lane", "")
        self.body.addSpacing(6)
        self.body.addWidget(self.across_header)
        self.across = AcrossView()
        self.body.addWidget(self.across)
        self.body.addWidget(
            BioCaptionLabel(
                "The dashed edges should sit where the signal falls back to the background, "
                "not inside the band. Click another lane to check it."
            )
        )
        self.body.addStretch()

    def refresh(self) -> None:
        m = self.session.membrane
        lanes = m.lanes.lanes
        self.table.setRowCount(len(lanes))
        for r, lane in enumerate(lanes):
            for c, text in enumerate(
                (m.plan.lane_name(r), str(lane.left), str(lane.right), str(lane.width))
            ):
                self.table.setItem(r, c, table_cell(text, number=c > 0))
        fit_rows(self.table)
        selected = (
            self.selection.lane if self.selection.lane is not None else (1 if len(lanes) > 1 else 0)
        )
        measured = self.session.measured()
        if measured is None or not lanes or selected >= len(lanes):
            self.across.set_profile(np.zeros(0), (0, 0))
            return
        self.table.selectRow(selected)
        lane = lanes[selected]
        left, right = (
            max(0, lane.left - ACROSS_PAD),
            min(measured.signal.shape[1], lane.right + ACROSS_PAD),
        )
        values = measured.signal[m.lanes.top : m.lanes.bottom, left:right].mean(axis=0)
        self.across.set_profile(values, (lane.left - left, lane.right - left))
        self.across_header.title.setText(f"Across {m.plan.lane_name(selected)}")
        self.across_header.set_note("signal from left to right · the frame's edges are dashed")


# ── Name samples ─────────────────────────────────────────────────────────


class SamplesPane(Pane):
    """The loading plan as a table, one row per lane; edits go back as a new plan."""

    plan_edited = Signal(object)  # LoadingPlan

    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.body.addWidget(
            PaneHeader("Samples", "type here or above the lanes · paste a plan from Excel")
        )
        self.table = BioTableWidget()
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellClicked.connect(lambda r, _c: self.selection.select(r, None))
        self.body.addWidget(self.table, 1)
        self._columns: list[str] = []
        self._filling = False

    def refresh(self) -> None:
        plan = self.session.membrane.lane_plan()
        self._columns = ["Name", "Kind", *plan.factor_names, "Replicate"]
        self._filling = True
        try:
            self.table.clear()
            self.table.setColumnCount(len(self._columns))
            self.table.setHorizontalHeaderLabels(self._columns)
            self.table.setRowCount(len(plan))
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            for r in range(len(plan)):
                spec = plan.spec(r)
                for c, column in enumerate(self._columns):
                    if column == "Kind":
                        self.table.setCellWidget(r, c, self._kind_combo(r, spec.kind))
                        continue
                    self.table.setItem(r, c, QTableWidgetItem(spec.cell(column)))
        finally:
            self._filling = False

    def _kind_combo(self, lane: int, kind: LaneKind) -> BioComboBox:
        combo = BioComboBox()
        for k in LaneKind:
            combo.addItem(k.label, k.value)
        combo.setCurrentIndex(max(0, combo.findData(kind.value)))
        combo.currentIndexChanged.connect(
            lambda _i, c=combo, lane=lane: self._edit(lane, "Kind", LaneKind(c.currentData()).label)
        )
        return combo

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if not self._filling:
            self._edit(item.row(), self._columns[item.column()], item.text().strip())

    def _edit(self, lane: int, column: str, value: str) -> None:
        plan = self.session.membrane.lane_plan()
        spec = plan.spec(lane).with_cell(column, value)
        if spec != plan.spec(lane):
            self.plan_edited.emit(plan.with_spec(lane, spec))


# ── Background, bands, proteins, sizes ───────────────────────────────────


class TracePane(Pane):
    """The selected lane's profile down the page, level with the blot's rows."""

    def __init__(
        self, session: BlotSession, selection: Selection, axis: LaneAxis, title: str,
        ladder: bool = False, parent: QWidget | None = None,
    ):  # fmt: skip
        super().__init__(session, selection, parent)
        self._ladder = ladder
        self.header = PaneHeader(title, "")
        self.body.addWidget(self.header)
        self.trace = LaneTraceView(axis)
        self.body.addWidget(self.trace, 1)

    def _lane(self) -> int | None:
        m = self.session.membrane
        if self._ladder:
            ladders = m.plan.indices(LaneKind.LADDER)
            return ladders[0] if ladders else None
        return self.selection.lane

    def refresh(self) -> None:
        m, lane = self.session.membrane, self._lane()
        traces = self.session.traces()
        if lane is None or lane >= len(traces):
            self.trace.set_trace(None, [], "")
            self.header.set_note(
                "mark a lane as the ladder in Name samples" if self._ladder else "click a lane"
            )
            return
        self.trace.set_trace(traces[lane], m.lane_bands(lane), "")
        what = "ladder marks" if self._ladder else "background dashed · band areas shaded"
        self.header.set_note(f"{m.plan.lane_name(lane)} · {what}")


class SizesPane(TracePane):
    def __init__(
        self,
        session: BlotSession,
        selection: Selection,
        axis: LaneAxis,
        parent: QWidget | None = None,
    ):
        super().__init__(session, selection, axis, "Ladder lane", ladder=True, parent=parent)
        self.body.insertWidget(
            0,
            ComingCard(
                "Phase 6",
                "Ladder presets and the fit that gives every band a size in kDa. Until then the "
                "ruler reads in pixels.",
            ),
        )


# ── Normalise ────────────────────────────────────────────────────────────


class NormalisePane(Pane):
    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.header = PaneHeader("Per lane", "")
        self.body.addWidget(self.header)
        self.table = make_table(["Lane", "Signal", "Loading", "Normalised", "Fold"])
        self.table.cellClicked.connect(self._select)
        self.body.addWidget(self.table)
        self.placeholder = Placeholder(
            "Nothing to normalise yet",
            "Name a protein row in Name proteins, then choose its loading control.",
        )
        self.body.addWidget(self.placeholder, 1)
        self.body.addStretch()
        self._lanes: list[int] = []

    def _select(self, row: int, _column: int) -> None:
        if row < len(self._lanes):
            self.selection.select(self._lanes[row], None)

    def refresh(self) -> None:
        results = self.session.results().frame
        target = self.selection.target
        rows = results[results["target"] == target] if not results.empty else results
        self.placeholder.setVisible(rows.empty)
        self.table.setVisible(not rows.empty)
        self.header.set_note(f"{target} · areas after background" if target else "")
        self._lanes = [int(r.lane) for r in rows.itertuples()]
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows.itertuples()):
            bound = "≥" if row.saturated else ""
            values = (
                str(row.lane_name),
                f"{row.area:.4g}",
                f"{row.loading:.4g}" if row.loading != 1.0 else "—",
                f"{row.normalized:.4g}",
                f"{bound}{row.fold_change:.3g}" if math.isfinite(row.fold_change) else "—",
            )
            for c, text in enumerate(values):
                self.table.setItem(r, c, table_cell(text, number=c > 0))
            if int(row.lane) == self.selection.lane:
                self.table.selectRow(r)
        fit_rows(self.table)
