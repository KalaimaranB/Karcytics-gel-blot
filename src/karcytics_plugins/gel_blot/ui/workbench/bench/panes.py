"""The panes beside the blot: whatever helps with the step that is open.

Each pane reads the session (and the shared selection) in ``refresh`` and
draws it; none of them edits anything except the sample table, which
hands its edits back as a new loading plan, and the membrane's image list
(``membrane_views``).
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
from karcytics_sdk.plugin import BioCaptionLabel, BioComboBox, BioTableWidget
from karcytics_sdk.plugin.theme_fallback import Colors
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QLabel, QTableWidgetItem, QVBoxLayout, QWidget

from ....analysis.model.plan import LaneKind
from ....analysis.session import BlotSession
from ..display import display_image, pixmap, shown_image
from ..widgets import ComingCard, Facts, PaneHeader, Placeholder, fit_rows, make_table, table_cell
from .charts import DownLaneView, HistogramView, LoadingView, LoupeView
from .lane_axis import LaneAxis
from .selection import Selection
from .side_views import LaneTraceView

HISTOGRAM_BINS = 64
HISTOGRAM_HEIGHT = 190
LOUPE_HALF_ROWS = 14  # rows above and below the band row the loupe shows
LOUPE_STRETCH = 3  # the loupe's vertical magnification


class Pane(QWidget):
    """A pane beside the blot. Subclasses fill ``body``, draw in ``refresh`` and mark the pointer
    in ``show_pointer``; ``link_rows`` makes a table's rows point at their lanes on the blot.
    """

    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(parent)
        self.session = session
        self.selection = selection
        self.pointer = selection.pointer
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(12, 0, 6, 0)
        self.body.setSpacing(6)
        self._row_lanes: dict[BioTableWidget, Callable[[int], int | None]] = {}

    def refresh(self) -> None:
        raise NotImplementedError

    def show_pointer(self) -> None:
        """Mark where the shared pointer is (most panes have nothing to mark)."""

    def prepared(self) -> int:
        """The image Check image, Straighten and Crop work on (the blot unless another is chosen)."""
        m, chosen = self.session.membrane, self.selection.subject
        return chosen if chosen is not None and 0 <= chosen < len(m.images) else m.active

    def prepared_display(self) -> np.ndarray | None:
        """The prepared image as the user sees it (grey 0–1, its own contrast)."""
        m, index = self.session.membrane, self.prepared()
        measured = self.session.derive.measured_at(m, index)
        if measured is None:
            return None
        d = m.images[index].display
        return display_image(measured.signal, measured.dark_bands, d.low, d.high)

    def pointed_lane(self) -> int | None:
        x = self.pointer.x
        return None if x is None else self.session.membrane.lanes.lane_at(x)

    def link_rows(self, table: BioTableWidget, lane_of: Callable[[int], int | None]) -> None:
        """Pointing at a row of `table` points at its lane (`lane_of(row)`) on the blot."""
        self._row_lanes[table] = lane_of
        table.setMouseTracking(True)
        table.cellEntered.connect(lambda r, _c, t=table: self._point_row(t, r))
        table.viewport().installEventFilter(self)

    def _point_row(self, table: BioTableWidget, row: int) -> None:
        lane = self._row_lanes[table](row)
        lanes = self.session.membrane.lanes.lanes
        if lane is not None and 0 <= lane < len(lanes):
            self.pointer.point(lanes[lane].centre, None)

    def mark_rows(self, table: BioTableWidget) -> None:
        """Tint the row of `table` whose lane the pointer is on."""
        lane_of, pointed = self._row_lanes[table], self.pointed_lane()
        tint = QColor(Colors.ACCENT_PRIMARY)
        tint.setAlpha(45)
        for r in range(table.rowCount()):
            on = pointed is not None and lane_of(r) == pointed
            for c in range(table.columnCount()):
                item = table.item(r, c)
                if item is not None:
                    item.setBackground(tint if on else QColor(0, 0, 0, 0))

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Leave:
            self.pointer.clear()
        return False


# ── Check image ──────────────────────────────────────────────────────────


class ImagePane(Pane):
    """The membrane's images (`images`, a list above), then the shown image's histogram and facts.

    The histogram is the exposure check: it counts the pixels inside the
    frame once the image is cropped (the bench around the membrane would
    only add noise), and the red bar at the right is the burnt-out ones.
    """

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
        self.histogram_header = PaneHeader("Exposure", "")
        self.body.addWidget(self.histogram_header)
        self.histogram = HistogramView(HISTOGRAM_BINS)
        self.histogram.setFixedHeight(HISTOGRAM_HEIGHT)
        self.histogram.setToolTip(
            "How many pixels have each signal. Most should sit low (the membrane), with a tail "
            "to the right (the bands). A red bar at the far right means bands are burnt out: "
            "their true signal is higher than the file can hold, so they can't be measured. "
            "Use a shorter exposure if you can."
        )
        self.body.addWidget(self.histogram)
        self.facts = BioCaptionLabel("")
        self.facts.setWordWrap(True)
        self.body.addWidget(self.facts)
        self.body.addStretch()

    def refresh(self) -> None:
        m, index = self.session.membrane, self.prepared()
        image = self.session.derive.image_at(m, index)
        measured = self.session.derive.measured_at(m, index)
        if image is None or measured is None:
            return
        entry = m.images[index]
        inside = (
            measured.inside if measured.inside is not None else np.ones_like(measured.saturated)
        )
        crop = entry.crop.clipped(measured.signal.shape) if entry.crop else None
        if crop is not None:
            framed = np.zeros_like(inside)
            framed[crop.y : crop.bottom, crop.x : crop.right] = True
            inside = inside & framed
        values = measured.signal[inside]
        counts, _ = np.histogram(values, bins=HISTOGRAM_BINS, range=(0.0, 1.0))
        saturated = int((measured.saturated & inside).sum())
        self.histogram.set_counts(counts.astype(float), saturated)
        where = "inside the frame" if crop is not None else "whole image"
        share = 100 * saturated / max(int(inside.sum()), 1)
        burnt = f"{saturated} px burnt out ({share:.2f}%)" if saturated else "nothing burnt out"
        self.histogram_header.set_note(f"{where} · {burnt} · log scale")
        h, w = image.shape
        kind = "colour" if image.is_colour else "greyscale"
        channels = f" · {', '.join(image.channel_names)}" if image.channel_names else ""
        self.facts.setText(f"{entry.title} · {image.bit_depth}-bit {kind} · {w} × {h} px{channels}")

    def show_pointer(self) -> None:
        m, index = self.session.membrane, self.prepared()
        measured, x, y = self.session.derive.measured_at(m, index), self.pointer.x, self.pointer.y
        value = None
        if measured is not None and x is not None and y is not None:
            h, w = measured.signal.shape
            if 0 <= int(y) < h and 0 <= int(x) < w:
                value = float(measured.signal[int(y), int(x)])
        self.histogram.set_marker(value)


# ── Straighten ───────────────────────────────────────────────────────────


def busiest_row(signal: np.ndarray) -> int:
    """The image row with the most signal across the blot (a band row), ignoring the edges."""
    means = signal.mean(axis=1)
    margin = max(1, len(means) // 20)
    return margin + int(np.argmax(means[margin:-margin])) if len(means) > 2 * margin else 0


class StraightenPane(Pane):
    """A band row magnified: tilted bands climb or fall across it; level ones sit on the line."""

    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.header = PaneHeader("Zoom on one band row", "the bands should sit on the line")
        self.body.addWidget(self.header)
        self.loupe = LoupeView(2 * LOUPE_HALF_ROWS * LOUPE_STRETCH + 16)
        self.body.addWidget(self.loupe)
        self.body.addWidget(
            BioCaptionLabel(
                f"The busiest band row, stretched {LOUPE_STRETCH}× in height so a slope is easy "
                "to see. Level, each band is as high at its left end as at its right."
            )
        )
        self.facts = Facts()
        self.body.addWidget(self.facts)
        self.body.addStretch()

    def refresh(self) -> None:
        m, index = self.session.membrane, self.prepared()
        shown, measured = self.prepared_display(), self.session.derive.measured_at(m, index)
        if shown is None or measured is None:
            return
        row = busiest_row(measured.signal)
        top, bottom = max(0, row - LOUPE_HALF_ROWS), row + LOUPE_HALF_ROWS
        self.loupe.set_rows(np.ascontiguousarray(shown[top:bottom]))
        self.header.set_note(f"rows {top}–{bottom} · the bands should sit on the line")
        o = m.images[index].orientation
        self.facts.set_facts(
            [
                ("Turned", f"{o.angle:+.2f}°"),
                ("Quarter turns", str(o.quarter_turns)),
                ("Mirrored", "yes" if o.flip_horizontal or o.flip_vertical else "no"),
            ]
        )


# ── Crop ─────────────────────────────────────────────────────────────────


class CropPane(Pane):
    """What the frame keeps; for a photo, the blot's frame beside it to match."""

    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.header = PaneHeader("What you keep", "lanes are searched for inside the frame")
        self.body.addWidget(self.header)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(140)
        self.body.addWidget(self.preview)
        self.blot_header = PaneHeader("The blot's frame", "frame the same part of the membrane")
        self.body.addWidget(self.blot_header)
        self.blot = QLabel()
        self.blot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.blot.setMinimumHeight(140)
        self.body.addWidget(self.blot)
        self.facts = Facts()
        self.body.addWidget(self.facts)
        self.body.addStretch()

    def _show(self, label: QLabel, shown: np.ndarray, crop) -> tuple[int, int]:
        part = shown[crop.y : crop.bottom, crop.x : crop.right] if crop else shown
        width = max(self.width() - 24, 120)
        label.setPixmap(
            pixmap(np.ascontiguousarray(part)).scaled(
                width, max(self.height() // 3, 140), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        )  # fmt: skip
        return part.shape[0], part.shape[1]

    def refresh(self) -> None:
        m, index = self.session.membrane, self.prepared()
        shown = self.prepared_display()
        if shown is None:
            return
        entry = m.images[index]
        crop = entry.crop.clipped(shown.shape) if entry.crop else None
        kept_h, kept_w = self._show(self.preview, shown, crop)
        photo = index != m.active
        self.header.set_note(
            "the part lined up on the blot's frame" if photo else "lanes are searched for inside it"
        )
        blot, blot_entry = shown_image(self.session), m.image
        self.blot_header.setVisible(photo)
        self.blot.setVisible(photo)
        if photo and blot is not None and blot_entry is not None:
            blot_crop = blot_entry.crop.clipped(blot.shape) if blot_entry.crop else None
            self._show(self.blot, blot, blot_crop)
        h, w = shown.shape
        self.facts.set_facts(
            [
                ("Kept", f"{kept_w} × {kept_h} px"),
                ("Trimmed", f"{100 * (1 - kept_w * kept_h / (h * w)):.0f}% of the image"),
                (
                    "Excluded",
                    f"{len(entry.exclusions)} speck(s), filled in from their sides"
                    if entry.exclusions
                    else "none",
                ),
            ]
        )


# ── Find lanes ───────────────────────────────────────────────────────────


class LanesPane(Pane):
    def __init__(self, session: BlotSession, selection: Selection, parent: QWidget | None = None):
        super().__init__(session, selection, parent)
        self.body.addWidget(
            PaneHeader("Lanes found", "all one width · drag an edge on the blot to change it")
        )
        self.table = make_table(["Lane", "Left", "Right", "Centre"])
        self.table.cellClicked.connect(lambda r, _c: self.selection.select(r, None))
        self.link_rows(self.table, lambda r: r)
        self.body.addWidget(self.table)
        self.down_header = PaneHeader("Down the lane", "")
        self.body.addSpacing(6)
        self.body.addWidget(self.down_header)
        self.down = DownLaneView()
        self.down.pointed.connect(
            lambda y: self.pointer.point(None, y) if y is not None else self.pointer.clear()
        )
        self.body.addWidget(self.down, 1)
        self.body.addWidget(
            BioCaptionLabel(
                "The lane's signal from top to bottom: each band is a peak (the bands found are "
                "dashed). A lane that holds its bands shows clean peaks; one cut too narrow or "
                "spilling into the next lane shows them low or doubled. Click another lane to "
                "check it."
            )
        )

    def refresh(self) -> None:
        m = self.session.membrane
        lanes = m.lanes.lanes
        self.table.setRowCount(len(lanes))
        for r, lane in enumerate(lanes):
            for c, text in enumerate(
                (m.plan.lane_name(r), str(lane.left), str(lane.right), f"{lane.centre:.0f}")
            ):
                self.table.setItem(r, c, table_cell(text, number=c > 0))
        fit_rows(self.table)
        selected = (
            self.selection.lane if self.selection.lane is not None else (1 if len(lanes) > 1 else 0)
        )
        measured = self.session.measured()
        if measured is None or not lanes or selected >= len(lanes):
            self.down.set_profile(np.zeros(0), 0, [])
            return
        self.table.selectRow(selected)
        lane, top, bottom = lanes[selected], m.lanes.top, m.lanes.bottom
        values = measured.signal[top:bottom, lane.left : lane.right].mean(axis=1)
        bands = [float(b.position) for b in m.lane_bands(selected)]
        self.down.set_profile(values, top, bands)
        self.down_header.title.setText(f"Down {m.plan.lane_name(selected)}")
        self.down_header.set_note(f"{lane.width} px wide · top to bottom")
        self.show_pointer()

    def show_pointer(self) -> None:
        self.down.set_marker(self.pointer.y)
        self.mark_rows(self.table)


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
        self.link_rows(self.table, lambda r: r)
        self.body.addWidget(self.table, 1)
        self._columns: list[str] = []
        self._filling = False
        self._shown: object = None

    def refresh(self) -> None:
        """Fill the table, only when the plan changed: rebuilding it on every click (a lane
        selected) would throw away the cell being edited.
        """
        plan = self.session.membrane.lane_plan()
        if plan == self._shown:
            return
        self._shown = plan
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

    def show_pointer(self) -> None:
        self._filling = True  # tinting rows isn't an edit
        try:
            self.mark_rows(self.table)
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
        if self.selection.lane is not None:
            return self.selection.lane
        # nothing clicked yet: the first sample lane, not an empty pane
        marks = set(m.plan.indices(LaneKind.LADDER))
        samples = [i for i in range(len(m.lanes)) if i not in marks]
        return samples[0] if samples else (0 if len(m.lanes) else None)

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
        what = (
            "ladder marks"
            if self._ladder
            else "background dashed · band areas shaded · click a lane for another"
        )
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
        self.link_rows(self.table, lambda r: self._lanes[r] if r < len(self._lanes) else None)
        self.body.addWidget(self.table)
        self.loading_header = PaneHeader("Loading per lane", "what each lane is divided by")
        self.body.addSpacing(6)
        self.body.addWidget(self.loading_header)
        self.loading = LoadingView()
        self.body.addWidget(self.loading, 1)
        self.placeholder = Placeholder(
            "Nothing to normalise yet",
            "Name a protein row in Name proteins, then choose its loading control.",
        )
        self.body.addWidget(self.placeholder, 1)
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
        self.loading_header.setVisible(not rows.empty)
        self.loading.setVisible(not rows.empty)
        self.loading.set_bars(self._loading_bars(rows), "lane")
        self.show_pointer()

    def _loading_bars(self, rows) -> list[tuple[str, float, bool]]:
        """Each lane's loading measure ÷ the average (nothing while results are raw)."""
        loads = [float(r.loading) for r in rows.itertuples()]
        finite = [v for v in loads if math.isfinite(v)]
        mean = sum(finite) / len(finite) if finite else 0.0
        if not self.session.loading_label() or mean <= 0:
            return []
        clipped = "loading control saturated"
        return [
            (str(r.lane_name), float(r.loading) / mean, clipped in str(r.flags))
            for r in rows.itertuples()
        ]

    def show_pointer(self) -> None:
        self.mark_rows(self.table)
        pointed = self.pointed_lane()
        self.loading.highlight = self._lanes.index(pointed) if pointed in self._lanes else None
        self.loading.update()
