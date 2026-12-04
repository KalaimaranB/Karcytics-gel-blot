"""BenchPresenter: keeps the bench showing the session, and turns bench gestures into commands.

The bench widgets only draw and report gestures; the session only knows
membranes. This is the one place that connects the two: it redraws what a
change touched, keeps the selection valid, and maps a gesture (drag an
edge, double-click a lane, right-click) to the session command it means.
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioMenu
from karcytics_sdk.plugin.dialogs import get_double, get_text
from PySide6.QtCore import QObject, QPoint, Signal

from ...analysis.groups import group_summary
from ...analysis.model.bands import Band, Target, TargetRole
from ...analysis.model.geometry import Rect
from ...analysis.model.image import ImageRole
from ...analysis.model.plan import LaneKind
from ...analysis.pipeline import Stage
from ...analysis.session import BlotSession
from ...analysis.steps import BY_ID, Step, StepId
from .bench.bench import Bench
from .bench.blot_canvas import Tool
from .corner_marking import CornerMarker
from .display import display_image, overlay, stretched
from .line_up import LineUp, Mode
from .prepare_order import PREPARE_STEPS

#: A click this close (rows) to a band selects it.
BAND_PICK_PX = 6


class BenchPresenter(QObject):
    hint = Signal(str)  # a line for the status bar
    rect_tool_used = Signal()  # a crop or exclusion was drawn; the tool can be released

    def __init__(
        self, session: BlotSession, bench: Bench, line_up: LineUp, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._bench = bench
        self._line_up = line_up
        self._shown: tuple = ()
        self.levelled: set[str] = set()  # images straightened automatically (a new blot clears it)
        self.show_stain = True  # Normalise shows the total-protein stain the lanes are divided by
        self._step: Step = BY_ID[StepId.IMAGE]

        def corners_changed(marking: bool) -> None:  # marking corners started or ended: redraw
            self._shown = ()
            self._show_image()
            self.hint.emit(
                "Click the membrane's four corners, in any order." if marking else self._step.hint
            )

        self.corners = CornerMarker(session, bench, lambda: self.prepared, corners_changed)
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
        canvas.hovered.connect(lambda x, y: bench.selection.pointer.point(x, y))
        canvas.pointer_left.connect(bench.selection.pointer.clear)
        bench.selection.pointer.moved.connect(self._on_pointer)

        def point(x: float, y: float) -> None:  # marking corners takes the click first
            if not self.corners.click(x, y):
                line_up.click_blot(x, y)

        canvas.point_clicked.connect(point)
        line_up.changed.connect(self._show_line_up)
        bench.header.plan_edited.connect(lambda plan: session.set_plan(plan))
        bench.header.factor_menu_requested.connect(self._on_factor_menu)
        bench.targets.target_clicked.connect(lambda t: bench.selection.select_target(t.name))
        bench.targets.name_requested.connect(self.name_target)
        bench.samples.plan_edited.connect(lambda plan: session.set_plan(plan))
        bench.selection.changed.connect(self._show_selection)
        bench.selection.subject_changed.connect(self._subject_changed)

    # ── Step ─────────────────────────────────────────────────────────────

    def set_step(self, step: Step) -> None:
        self.corners.cancel()
        self._step = step
        self._bench.show_step(step)
        tools = {StepId.CROP: Tool.CROP, StepId.PLACE: self._line_up_tool()}
        self._bench.canvas.set_tool(tools.get(step.id, Tool.SELECT))
        if step.id != StepId.PLACE:
            self._bench.canvas.show_target(None)
        if step.id == StepId.PLACE and self._line_up.index not in self._session.membrane.others():
            self._line_up.choose(-1)
        if step.id == StepId.STRAIGHTEN:
            self.level_once()
        self._show_image()
        self._fit_to_crop()
        self.hint.emit(step.hint)
        self._show_selection()

    @property
    def prepared(self) -> int:
        """The image the canvas shows: the one being prepared in Prepare, else the blot."""
        m, chosen = self._session.membrane, self._bench.selection.subject
        if self._step.id in PREPARE_STEPS and chosen is not None and 0 <= chosen < len(m.images):
            return chosen
        return m.active

    def level_once(self) -> None:
        """Straighten the prepared image automatically the first time Straighten shows it."""
        m = self._session.membrane
        index = self.prepared
        if not 0 <= index < len(m.images):
            return
        entry = m.images[index]
        if entry.path in self.levelled:
            return
        self.levelled.add(entry.path)
        if entry.orientation.angle == 0.0:
            self._session.other_images.prepare(index).auto_orient()

    def _subject_changed(self) -> None:
        if self._step.id == StepId.STRAIGHTEN:
            self.level_once()
        self._show_image()
        self._show_selection()

    def _fit_to_crop(self) -> None:
        """Once the image is cropped, later steps look at the crop, not the whole image."""
        m, index = self._session.membrane, self.prepared
        entry = m.images[index] if 0 <= index < len(m.images) else None
        later = self._step.index > BY_ID[StepId.CROP].index
        self._bench.canvas.set_focus(entry.crop if entry is not None and later else None)

    def preview_angle(self, degrees: float) -> None:
        """Turn the shown image to `degrees` at once, before the straighten is applied."""
        m, index = self._session.membrane, self.prepared
        if 0 <= index < len(m.images):
            self._bench.canvas.preview_rotation(degrees - m.images[index].orientation.angle)

    # ── Redrawing ────────────────────────────────────────────────────────

    def refresh(self, changed: set[Stage]) -> None:
        if self._session.membrane.image is None:
            return
        self._show_image()
        self._fit_to_crop()
        self._keep_selection_valid()
        self._show_selection()

    def set_show_stain(self, on: bool) -> None:
        """In Normalise, show the lined-up total-protein stain (`on`) or the blot."""
        self.show_stain = on
        self._show_image()

    def stain_shown(self) -> int | None:
        """The total-protein image Normalise shows in place of the blot, if any: the lanes are
        divided by their whole lanes on it, so that is what to look at.
        """
        session = self._session
        if self._step.id != StepId.NORMALISE or not self.show_stain:
            return None
        if session.method("normalize")[0].id != "total_protein":
            return None
        placed = session.membrane.placed(ImageRole.TOTAL_PROTEIN)
        return placed[0] if placed else None

    def _show_stain(self, index: int) -> bool:
        """Draw image `index` lined up on the blot, with the lane frames and no band boxes."""
        session, bench = self._session, self._bench
        m = session.membrane
        placed = session.derive.placed(m, index)
        if placed is None:
            return False
        key = ("stain", index, m.images[index].placement, m.images[index].orientation)
        if key != self._shown:
            shown = 1.0 - stretched(placed.signal)
            bench.canvas.show_image(shown, placed.saturated, keep_view=True)
            self._shown = key
        bench.canvas.set_marks_visible(True, False)
        bench.canvas.show_regions(None, ())
        return True

    def _show_image(self) -> None:
        """Draw the prepared image (the blot outside Prepare), if it changed, and its frame."""
        session, bench = self._session, self._bench
        stain = self.stain_shown()
        if stain is not None and self._show_stain(stain):
            return
        if self._step.id == StepId.NORMALISE:
            bench.canvas.set_marks_visible(True, True)
        m, index = session.membrane, self.prepared
        if not 0 <= index < len(m.images):
            return
        entry = m.images[index]
        if self.corners.active:
            self._shown = self.corners.show(index, self._shown)
            return
        key = (
            index, entry.path, entry.channel, entry.corners, entry.flatten,
            entry.orientation, entry.display, entry.exclusions,
        )  # fmt: skip
        if key != self._shown:
            measured = session.derive.measured_at(m, index)
            if measured is None:
                return
            same = bool(self._shown) and self._shown[:2] == key[:2]
            shown = display_image(
                measured.signal, measured.dark_bands, entry.display.low, entry.display.high
            )
            bench.canvas.show_image(shown, measured.saturated, keep_view=same)
            bench.ruler.set_image_height(int(measured.signal.shape[0]))
            self._shown = key
        bench.canvas.show_regions(entry.crop, entry.exclusions)

    def _keep_selection_valid(self) -> None:
        m, selection = self._session.membrane, self._bench.selection
        if selection.lane is not None and selection.lane >= len(m.lanes):
            selection.lane = None
        if selection.lane is None and self._step.index >= BY_ID[StepId.LANES].index:
            samples = [i for i in range(len(m.lanes)) if m.plan.spec(i).kind.value == "sample"]
            selection.lane = samples[0] if samples else (0 if len(m.lanes) else None)
        if selection.band is not None and selection.band not in m.bands:
            selection.band = None
        names = [t.name for t in m.targets]
        if selection.target not in names:
            selection.target = names[0] if names else ""

    def _show_selection(self) -> None:
        session, bench = self._session, self._bench
        m, selection = session.membrane, bench.selection
        bench.canvas.show_lanes(m.lanes, selection.lane)
        bench.canvas.show_bands(
            m.bands, m.lanes, selection.band, frozenset(m.plan.indices(LaneKind.LADDER))
        )
        bench.header.set_plan(m.plan, m.lanes)
        table = session.band_table()
        rows = table.rows
        named = [r.name for r in rows if r.named]
        target = selection.target or (named[0] if named else rows[0].name if rows else "")
        bench.targets.set_rows(rows, target)
        if selection.target != target:
            selection.target = target
        pane = bench.pane
        if pane is not None:
            pane.refresh()
        if self._step.id in PREPARE_STEPS:
            bench.subject.refresh()
        if self._step.id == StepId.IMAGE:
            bench.image_list.refresh(self.prepared)
        elif self._step.id == StepId.PLACE:
            self._show_line_up()
        if self._step.id == StepId.LANES:
            self._show_columns()
        elif self._step.id == StepId.NORMALISE:
            results = session.results().frame
            metric = self._metric(results)
            bench.strip.set_results(
                m.lanes,
                results[results["target"] == target] if not results.empty else results,
                metric,
            )
            bench.strip_note.setText(self._summary(results, target, metric))

    def _show_columns(self) -> None:
        measured, m = self._session.measured(), self._session.membrane
        if measured is None:
            return
        rows = measured.signal[m.lanes.top : m.lanes.bottom] if m.lanes.bottom else measured.signal
        self._bench.columns.set_profile([float(v) for v in rows.mean(axis=0)], m.lanes)
        self._bench.strip_note.setText(
            "<b>Column profile</b><br>Signal averaged down each column. Lanes are the hills; "
            "their edges (dashed) should sit in the dips between them."
        )

    def _summary(self, results, target: str, metric: str) -> str:
        """One sentence about the strip: how the groups compare, or what is still missing."""
        m = self._session.membrane
        if results.empty or not target:
            return "<b>No results yet</b><br>Name a protein row, then choose its loading control."
        loading = self._session.loading_label()
        if not loading:
            return (
                "<b>Not normalised yet</b><br>These are raw areas. Choose a loading control to "
                "correct for how much was loaded in each lane."
            )
        summary = group_summary(results, m.plan, target, metric)
        if len(summary) < 2:
            return f"<b>{target} ÷ {loading}</b><br>Add a factor in Name samples to compare groups."
        first, last = summary.iloc[0], summary.iloc[-1]
        return (
            f"<b>{last['group']}: {last['ratio']:.2g}× {first['group']}</b><br>"
            f"{target} ÷ {loading}, mean of {int(last['n'])} lanes vs. "
            f"{int(first['n'])}. Compare has the full table."
        )

    def _line_up_tool(self) -> Tool:
        """Clicks on the blot mark points only when lining up by matching points."""
        return Tool.POINT if self._line_up.mode == Mode.POINTS else Tool.SELECT

    def _show_line_up(self) -> None:
        """The landmarks on the blot, the other image's pane, and the two-colour overlay."""
        if self._step.id != StepId.PLACE:
            return
        line_up, canvas = self._line_up, self._bench.canvas
        canvas.set_tool(self._line_up_tool())
        canvas.show_target(None)
        points = line_up.mode == Mode.POINTS and line_up.index >= 0
        waiting = line_up.on_blot is not None and line_up.on_image is None
        canvas.show_points(line_up.blot_points() if points else [], pending=waiting)
        canvas.set_blend_opacity(line_up.opacity)
        session = self._session
        placed = (
            session.derive.placed(session.membrane, line_up.index)
            if line_up.blend and line_up.index >= 0
            else None
        )
        measured = session.measured()
        canvas.show_overlay(
            overlay(measured.signal, placed.signal, line_up.colours)
            if placed is not None and measured is not None
            else None
        )
        self._bench.place.refresh()
        self.hint.emit(line_up.waiting_for if line_up.index >= 0 else self._step.hint)

    def _metric(self, results) -> str:
        if results.empty:
            return ""
        if results["fold_change"].notna().any():
            return "fold_change"
        return "normalized" if self._session.loading_label() else "area"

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
        image = self._session.other_images.prepare(self.prepared)
        if tool == Tool.CROP:
            image.crop(rect)
        elif tool == Tool.EXCLUDE:
            image.exclude(rect)
        self.rect_tool_used.emit()

    def _on_pointer(self) -> None:
        """Show the pointed spot on the blot and the pane, and say what is there."""
        pointer, bench = self._bench.selection.pointer, self._bench
        m = self._session.membrane
        x, y = pointer.x, pointer.y
        lanes = m.lanes
        lane = lanes.lane_at(x) if x is not None else None
        lanes_on = self._step.index >= BY_ID[StepId.LANES].index
        box = None
        if lane is not None and lanes_on:
            geometry = lanes.lanes[lane]
            box = Rect(geometry.left, lanes.top, geometry.width, lanes.bottom - lanes.top)
        bench.canvas.show_pointer(x, y, box)
        pane = bench.pane
        if pane is not None:
            pane.show_pointer()
        self.hint.emit(
            self._where(x, y, lane) if x is not None or y is not None else self._step.hint
        )

    def _where(self, x: float | None, y: float | None, lane: int | None) -> str:
        """The status line for the pointed spot: position, lane and signal there."""
        parts = []
        if x is not None:
            parts.append(f"x {x:.0f}")
        if y is not None:
            parts.append(f"y {y:.0f}")
        if lane is not None:
            parts.append(self._session.membrane.plan.lane_name(lane))
        measured = self._session.measured()
        if measured is not None and x is not None and y is not None:
            h, w = measured.signal.shape
            if 0 <= int(y) < h and 0 <= int(x) < w:
                value = measured.signal[int(y), int(x)]
                clipped = " (saturated)" if measured.saturated[int(y), int(x)] else ""
                parts.append(f"signal {value:.3f}{clipped}")
        return "  ·  ".join(parts)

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

    def name_target(self, row: Target) -> None:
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
