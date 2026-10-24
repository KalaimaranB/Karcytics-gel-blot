"""BenchPresenter: keeps the bench showing the session, and turns bench gestures into commands.

The bench widgets only draw and report gestures; the session only knows
membranes. This is the one place that connects the two: it redraws what a
change touched, keeps the selection valid, and maps a gesture (drag an
edge, double-click a lane, right-click) to the session command it means.
"""

from __future__ import annotations

import math

import numpy as np
from karcytics_sdk.plugin.components import BioMenu
from karcytics_sdk.plugin.dialogs import get_double, get_text
from PySide6.QtCore import QObject, QPoint, Signal

from ...analysis.model.bands import Band, Target, TargetRole
from ...analysis.model.geometry import Rect
from ...analysis.pipeline import Stage
from ...analysis.session import BlotSession
from .bench.bench import Bench
from .bench.blot_canvas import Tool

#: A click this close (rows) to a band selects it.
BAND_PICK_PX = 6


def display_image(signal: np.ndarray, dark_bands: bool, low: float, high: float) -> np.ndarray:
    """What the user sees: the image as the imager wrote it, stretched between `low` and `high`."""
    shown = 1.0 - signal if dark_bands else signal
    return np.clip((shown - low) / max(high - low, 1e-6), 0.0, 1.0)


class BenchPresenter(QObject):
    hint = Signal(str)  # a line for the status bar
    rect_tool_used = Signal()  # a crop or exclusion was drawn; the tool can be released

    def __init__(self, session: BlotSession, bench: Bench, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._session = session
        self._bench = bench
        self._shown_path = ""
        self._stage = Stage.IMAGES
        canvas = bench.canvas
        canvas.lane_clicked.connect(self._on_lane_clicked)
        canvas.band_requested.connect(lambda lane, y: session.bands.add(lane, round(y)))
        canvas.window_drawn.connect(
            lambda lane, top, bottom: session.bands.add_window(lane, round(top), round(bottom))
        )
        canvas.edge_moved.connect(
            lambda lane, side, x: session.lanes.move_edge(lane, side, round(x))
        )
        canvas.rect_drawn.connect(self._on_rect)
        canvas.context_requested.connect(self._on_context)
        canvas.hovered.connect(self._on_hover)
        bench.header.plan_edited.connect(lambda plan: session.set_plan(plan))
        bench.header.factor_menu_requested.connect(self._on_factor_menu)
        bench.targets.target_clicked.connect(lambda t: bench.selection.select_target(t.name))
        bench.targets.name_requested.connect(self._name_target)
        bench.selection.changed.connect(self._show_selection)

    # ── Stage ────────────────────────────────────────────────────────────

    def set_stage(self, stage: Stage) -> None:
        self._stage = stage
        self._bench.canvas.set_edges_editable(stage == Stage.LANES)
        hints = {
            Stage.IMAGES: "Turn or straighten the image so lanes run down and bands run across.",
            Stage.LANES: "Drag a dashed line to move a lane edge. Right-click to split, merge or add a gap.",
            Stage.BANDS: "Double-click to add a band, Shift+drag for an exact window, right-click to delete.",
            Stage.NORMALIZE: "Pick the loading control and the control lane. Results update as you go.",
            Stage.COMPARE: "Comparing blots and statistics are coming next. For now, export the results.",
        }
        self.hint.emit(hints[stage])

    # ── Redrawing ────────────────────────────────────────────────────────

    def refresh(self, changed: set[Stage]) -> None:
        session, bench = self._session, self._bench
        m = session.membrane
        if m.image is None:
            return
        if Stage.IMAGES in changed or self._shown_path != m.image.path:
            measured = session.measured()
            if measured is not None:
                same = self._shown_path == m.image.path
                shown = display_image(
                    measured.signal, measured.dark_bands, m.image.display.low, m.image.display.high
                )
                bench.canvas.show_image(shown, measured.saturated, keep_view=same)
                bench.ruler.set_image_height(int(measured.signal.shape[0]))
                self._shown_path = m.image.path
        bench.canvas.show_regions(m.image.crop, m.image.exclusions)
        self._keep_selection_valid()
        self._show_selection()

    def _keep_selection_valid(self) -> None:
        m, selection = self._session.membrane, self._bench.selection
        if selection.lane is not None and selection.lane >= len(m.lanes):
            selection.lane = None
        if selection.band is not None and selection.band not in m.bands:
            selection.band = None
        names = [t.name for t in m.targets]
        if selection.target not in names:
            selection.target = names[0] if names else ""

    def _show_selection(self) -> None:
        session, bench = self._session, self._bench
        m, selection = session.membrane, bench.selection
        bench.canvas.show_lanes(m.lanes, selection.lane)
        bench.canvas.show_bands(m.bands, m.lanes, selection.band)
        bench.header.set_plan(m.plan, m.lanes)
        table = session.band_table()
        rows = table.rows
        named = [r.name for r in rows if r.named]
        target = selection.target or (named[0] if named else rows[0].name if rows else "")
        bench.targets.set_rows(rows, target)
        traces = session.traces()
        lane = selection.lane
        if lane is not None and lane < len(traces):
            bench.trace.set_trace(traces[lane], m.lane_bands(lane), m.plan.lane_name(lane))
        else:
            bench.trace.set_trace(None, [], "")
        results = session.results().frame
        metric = self._metric(results)
        bench.strip.set_results(
            m.lanes, results[results["target"] == target] if not results.empty else results, metric
        )
        bench.readout.setText(self._readout(results, lane, target))

    def _metric(self, results) -> str:
        if results.empty:
            return ""
        if results["fold_change"].notna().any():
            return "fold_change"
        return "normalized" if self._session.membrane.normalization.loading_target else "area"

    def _readout(self, results, lane: int | None, target: str) -> str:
        if lane is None or results.empty:
            return "Click a lane to see its numbers."
        rows = results[(results["lane"] == lane) & (results["target"] == target)]
        name = self._session.membrane.plan.lane_name(lane)
        if rows.empty:
            return f"{name}: no {target or 'band'} here."
        row = rows.iloc[0]
        lines = [f"<b>{name}</b> · {target}", f"Signal {row['area']:.4g}"]
        if math.isfinite(row["loading"]) and row["loading"] != 1.0:
            lines.append(f"Normalised {row['normalized']:.4g}")
        if math.isfinite(row["fold_change"]):
            lines.append(f"Fold change {'≥' if row['saturated'] else ''}{row['fold_change']:.3g}")
        if row["flags"]:
            lines.append(f"⚠ {row['flags']}")
        return "<br>".join(lines)

    # ── Gestures ─────────────────────────────────────────────────────────

    def _on_lane_clicked(self, lane: int, y: float) -> None:
        if lane < 0:
            self._bench.selection.select(None, None)
            return
        band = self._band_near(lane, y)
        target = None
        if band is not None:
            row = next((t for t in self._session.band_table().rows if t.holds(band)), None)
            target = row.name if row else None
        self._bench.selection.select(lane, band, target)

    def _band_near(self, lane: int, y: float) -> Band | None:
        bands = [
            b
            for b in self._session.membrane.lane_bands(lane)
            if b.top - BAND_PICK_PX <= y <= b.bottom + BAND_PICK_PX
        ]
        return min(bands, key=lambda b: abs(b.position - y), default=None)

    def step_lane(self, step: int) -> None:
        count = len(self._session.membrane.lanes)
        if count:
            current = self._bench.selection.lane
            lane = 0 if current is None else max(0, min(count - 1, current + step))
            self._bench.selection.select(lane, None)

    def step_band(self, step: int) -> None:
        selection = self._bench.selection
        if selection.lane is None:
            return
        bands = self._session.membrane.lane_bands(selection.lane)
        if bands:
            index = bands.index(selection.band) + step if selection.band in bands else 0
            selection.select(selection.lane, bands[max(0, min(len(bands) - 1, index))])

    def delete_selected_band(self) -> None:
        band = self._bench.selection.band
        if band is not None:
            self._session.bands.remove(band.lane, band.position, tolerance=0)

    def _on_rect(self, tool: Tool, rect: Rect) -> None:
        if tool == Tool.CROP:
            self._session.images.crop(rect)
        elif tool == Tool.EXCLUDE:
            self._session.images.exclude(rect)
        self.rect_tool_used.emit()

    def _on_hover(self, x: float, y: float) -> None:
        lane = self._session.membrane.lanes.lane_at(x)
        where = f"x {x:.0f}, y {y:.0f}"
        self.hint.emit(
            f"{where} · {self._session.membrane.plan.lane_name(lane)}"
            if lane is not None
            else where
        )

    def _on_context(self, x: float, y: float, where: QPoint) -> None:
        session = self._session
        lanes = session.membrane.lanes
        lane = lanes.lane_at(x)
        menu = BioMenu(self._bench)
        if lane is not None:
            band = self._band_near(lane, y)
            if band is not None:
                menu.addAction(
                    "Delete this band",
                    lambda: session.bands.remove(band.lane, band.position, tolerance=0),
                )
                menu.addSeparator()
            menu.addAction("Split the lane here", lambda: session.lanes.split(round(x)))
            menu.addAction("Add a gap here", lambda: session.lanes.gap(round(x)))
            if lane + 1 < len(lanes):
                menu.addAction(
                    "Merge with the lane on the right", lambda: session.lanes.merge(lane)
                )
            menu.addAction("Remove this lane", lambda: session.lanes.remove(lane))
        menu.addAction("Find lanes again", session.lanes.find)
        menu.exec(where)

    def _on_factor_menu(self, factor: str) -> None:
        session = self._session
        menu = BioMenu(self._bench)
        menu.addAction(
            f"Remove “{factor}”",
            lambda: session.set_plan(session.membrane.plan.without_factor(factor), "Remove factor"),
        )
        menu.exec(self._bench.header.mapToGlobal(QPoint(0, 0)))

    def _name_target(self, row: Target) -> None:
        name = get_text(
            self._bench,
            "Name this target",
            "Protein (e.g. p-ERK1/2, GAPDH):",
            row.name if row.named else "",
        )
        if not name or not name.strip():
            return
        kda = get_double(
            self._bench,
            "Name this target",
            "Expected size in kDa (0 if unknown):",
            row.expected_kda or 0.0,
            0.0,
            1000.0,
            1,
        )
        loading = any(
            word in name.lower()
            for word in ("actin", "gapdh", "tubulin", "vinculin", "histone", "loading")
        )
        target = Target(
            name.strip(),
            row.top,
            row.bottom,
            kda or None,
            TargetRole.LOADING if loading else row.role,
        )
        self._session.bands.name_target(target, row.name if row.named else "")
        self._bench.selection.select_target(target.name)
