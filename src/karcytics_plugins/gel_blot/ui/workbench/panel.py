"""WorkbenchPanel: the Gel & Blot workbench's PluginBase. It builds the views and wires them up.

Everything the user decides lives in a ``BlotSession``; the bench draws it
(through ``BenchPresenter``), the guide panel edits it, and the step bar
shows where you are. This class owns the plugin's lifecycle: the start
page, moving between steps, undo, saving, loading, exporting and autosave.

Slow work runs in the SDK's task scheduler, off the GUI thread: opening an
image (see ``Opener``) and looking for dust in the lanes, which the
checklist shows once it is found.

┌ step bar: Prepare | Lanes | Bands | Results · undo redo open save ? ┐
├ the stage (the bench, or Compare / Figure / Export) ─┬ guide ───────┤
└ status line ─────────────────────────────────────────┴──────────────┘
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from karcytics_sdk.plugin import BioCaptionLabel, BioMenu, PluginBase, PluginState
from karcytics_sdk.plugin.dialogs import (
    SaveWorkflowDialog,
    show_error,
    show_warning,
)
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...analysis import assays, export
from ...analysis.assays import Assay
from ...analysis.export import ExportKind
from ...analysis.pipeline import Stage
from ...analysis.session import BlotSession
from ...analysis.state import GelBlotState
from ...analysis.steps import BY_ID, STEPS, Step, StepId, checklist, steps_in
from .bench.bench import GESTURES, Bench
from .bench.blot_canvas import Tool
from .bench_presenter import BenchPresenter
from .display import shown_image
from .guide.controls import StepControls
from .guide.lanes_bands import (
    BandControls,
    LaneControls,
    ProteinControls,
    SampleControls,
    SizesControls,
)
from .guide.line_up_controls import PlaceControls
from .guide.panel import GuidePanel
from .guide.prepare import CropControls, ImageStepControls, StraightenControls
from .guide.results import CompareControls, ExportControls, FigureControls, NormaliseControls
from .journey import StepBar, thumbnail
from .line_up import LineUp
from .opening import Opener
from .prepare_order import PREPARE_STEPS, PrepareOrder, last_prepare
from .progress import Progress, plural
from .speck_finder import SpeckFinder
from .start_page import StartPage
from .views.compare import CompareView
from .views.export import ExportView
from .views.figure import FigureView
from .views.options import ViewChoices


class ShortcutsCard(QFrame):
    """The mouse and keyboard gestures, as a small card under the ? button."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("GelBlotShortcuts")
        rows = "".join(f"<tr><td><b>{g}</b>&nbsp;&nbsp;</td><td>{a}</td></tr>" for g, a in GESTURES)
        label = QLabel(f"<b>Mouse and keyboard</b><table cellpadding='3'>{rows}</table>")
        label.setTextFormat(Qt.TextFormat.RichText)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.addWidget(label)
        theme_manager.apply_style(
            self,
            "QFrame#GelBlotShortcuts { background: {BG_DARK}; border: 1px solid {BORDER}; "
            "border-radius: 12px; } QLabel { color: {FG_PRIMARY}; background: transparent; }",
        )
        self.hide()

    def toggle(self, anchor: QWidget | None = None) -> None:
        if self.isVisible():
            self.hide()
            return
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None and anchor is not None:
            corner = anchor.mapTo(parent, QPoint(anchor.width(), anchor.height() + 6))
            self.move(max(8, corner.x() - self.width()), corner.y())
        self.show()
        self.raise_()


class WorkbenchPanel(PluginBase):
    panel_ready = Signal()
    data_ready = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("gel_blot", parent)
        self.session = BlotSession()
        self.choices = ViewChoices(self)
        self.progress = Progress(self.session)
        self.step: Step = BY_ID[StepId.IMAGE]
        self._filename: str | None = None
        self._metadata: dict[str, Any] = {}
        self.bind_undo_history(self.session.history, self.session.restore)

        self.start = StartPage()
        self.line_up = LineUp(self.session, self)
        self.opener = Opener(self.session, self, self._opened)
        self.specks = SpeckFinder(self.session, self._refresh_checks, self.logger)
        self.bench = Bench(self.session, self.line_up, self.opener.choose_other)
        self.presenter = BenchPresenter(self.session, self.bench, self.line_up, self)
        self.order = PrepareOrder(self.session, self.bench.selection)
        self.controls = self._build_controls()
        self.guide = GuidePanel(self.session, self.controls)
        self.compare = CompareView(self.session, self.choices)
        self.figure = FigureView(self.session, self.choices)
        self.export_view = ExportView(self.session, self.choices)
        self.stage = QStackedWidget()
        for widget in (self.bench, self.compare, self.figure, self.export_view):
            self.stage.addWidget(widget)
        self.bar = StepBar(
            [
                ("↶", "Undo (Ctrl+Z)", self.undo),
                ("↷", "Redo (Ctrl+Shift+Z)", self.redo),
                ("＋", "Start another blot: choose what to measure", self._new_blot),
                ("⤓", "Save this workflow in the project", self._save),
                ("?", "Mouse and keyboard shortcuts", self._toggle_shortcuts),
            ]
        )
        self.hint = BioCaptionLabel("")
        self.keys = BioCaptionLabel("Ctrl + Enter: continue  ·  ?: shortcuts")
        self.keys.setWordWrap(False)
        self.shortcuts = ShortcutsCard(self)

        self._layout()
        self._connect()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setup_workflow_autosave(
            has_saved_once=lambda: bool(self._filename),
            save=self._autosave,
            has_unsaved_changes=lambda: not self.session.history.is_clean,
        )
        self.go_to(StepId.IMAGE)

    # ── Building ─────────────────────────────────────────────────────────

    def _build_controls(self) -> dict[StepId, StepControls]:
        s, c = self.session, self.choices
        subject = lambda: self.order.subject  # noqa: E731 - the controls ask it each time
        self.crop_controls = CropControls(s, subject)
        self.place_controls = PlaceControls(s, self.line_up)
        return {
            StepId.IMAGE: ImageStepControls(s, subject, self.presenter.corners.start),
            StepId.STRAIGHTEN: StraightenControls(s, subject, self.presenter.preview_angle),
            StepId.CROP: self.crop_controls,
            StepId.PLACE: self.place_controls,
            StepId.LANES: LaneControls(s),
            StepId.SAMPLES: SampleControls(s),
            StepId.BANDS: BandControls(s),
            StepId.PROTEINS: ProteinControls(s, self.presenter.name_target),
            StepId.SIZES: SizesControls(s),
            StepId.NORMALISE: NormaliseControls(s, self.presenter.set_show_stain),
            StepId.COMPARE: CompareControls(s, c),
            StepId.FIGURE: FigureControls(s, c),
            StepId.EXPORT: ExportControls(s, c),
        }

    def _layout(self) -> None:
        work = QHBoxLayout()
        work.setContentsMargins(0, 0, 0, 0)
        work.setSpacing(0)
        work.addWidget(self.stage, 1)
        work.addWidget(self.guide)
        status = QHBoxLayout()
        status.setContentsMargins(12, 4, 12, 4)
        status.addWidget(self.hint, 1)
        status.addWidget(self.keys)
        workspace = QWidget()
        column = QVBoxLayout(workspace)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.bar)
        column.addLayout(work, 1)
        column.addLayout(status)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.start)
        self.pages.addWidget(workspace)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pages)

    def _connect(self) -> None:
        self.session.add_listener(self._on_changed)
        self.bar.step_clicked.connect(self._on_step_clicked)
        self.guide.back_requested.connect(self.back)
        self.guide.next_requested.connect(self.continue_)
        self.guide.fix_requested.connect(self.session.apply_fix)
        self.start.start_requested.connect(self.opener.start)
        self.start.sample_requested.connect(self.opener.open_sample)
        self.start.path_chosen.connect(self.opener.open_recent)
        self.start.resume_requested.connect(lambda: self.pages.setCurrentIndex(1))
        self.bar.assay_requested.connect(self.set_assay)
        self.bench.image_list.show_requested.connect(self.order.show)
        self.bench.selection.subject_changed.connect(self._refresh_chrome)
        # From Line up: prepare that image, from the first Prepare step.
        self.place_controls.prepare_requested.connect(
            lambda i: self.go_to(self.order.start(i)) if i >= 0 else None
        )
        self.bench.canvas.files_dropped.connect(lambda paths: self.opener.open_image(paths[0]))
        self.bench.canvas.load_requested.connect(self.opener.choose_image)
        self.presenter.hint.connect(self.hint.setText)
        self.crop_controls.tool_changed.connect(self.bench.canvas.set_tool)
        self.presenter.rect_tool_used.connect(
            lambda: self.crop_controls.set_tool(self.bench.canvas.tool)
        )
        self.choices.changed.connect(self._refresh_chrome)

    # ── Moving between steps ─────────────────────────────────────────────

    @property
    def steps(self) -> list[Step]:
        """The steps this assay walks through (a single-image assay has no Line up)."""
        skips = self.session.assay.skips
        return [s for s in STEPS if s.id not in skips]

    def _on_step_clicked(self, index: int) -> None:
        if index >= 0:
            self.go_to(STEPS[index].id)
            return
        group = -1 - index
        if group == self.step.group:
            return
        shown = [s for s in steps_in(group) if s in self.steps]
        self.go_to(self.progress.first_open(self.step, shown).id)

    def go_to(self, step_id: StepId) -> None:
        steps = self.steps
        step = BY_ID[step_id]
        if step not in steps:  # skipped by this assay: the next step it has
            step = next((s for s in steps if s.index > step.index), steps[-1])
        self.step = step
        step_id = step.id
        views: dict[StepId, QWidget] = {
            StepId.COMPARE: self.compare,
            StepId.FIGURE: self.figure,
            StepId.EXPORT: self.export_view,
        }
        view = views.get(step_id)
        self.stage.setCurrentWidget(view if view is not None else self.bench)
        if view is None:
            self.presenter.set_step(self.step)
        else:
            self.hint.setText(self.step.hint)
        if step_id == StepId.CROP:
            self.crop_controls.set_tool(Tool.CROP)
        self.guide.show_step(
            self.step, steps, self.session.assay, self._next_text(), self.order.name()
        )
        self._refresh_chrome()

    def back(self) -> None:
        steps = self.steps
        at = steps.index(self.step) if self.step in steps else 0
        self.go_to(steps[max(0, at - 1)].id)

    def continue_(self) -> None:
        """Confirm the open step and go on; on Export, write the chosen exports.

        Each image is prepared from start to finish, the blot first: Continue
        on the last Prepare step brings the next image back to the first one,
        and goes on to Line up only once every image is ready.
        """
        self.progress.done.add(self.step.id)
        if self.step.id == last_prepare(self.steps) and self.order.finish():
            self.go_to(PREPARE_STEPS[0])
            return
        if self.step.id == StepId.EXPORT:
            self._export()
            self._refresh_chrome()
            return
        steps = self.steps
        at = steps.index(self.step) if self.step in steps else 0
        self.go_to(steps[min(len(steps) - 1, at + 1)].id)

    def _next_text(self) -> str:
        if self.step.id in PREPARE_STEPS:
            return self.order.next_words(self.step.id, last_prepare(self.steps))
        if self.step.id != StepId.EXPORT:
            return ""
        return f"Export {plural(len(self.choices.export.ready), 'item')}"

    # ── Opening ──────────────────────────────────────────────────────────

    def _opened(self) -> None:
        """A new blot is open: forget the last workflow's file and confirmed steps."""
        self._filename, self._metadata = None, {}
        self.progress.done = set()
        self.order.reset()
        self.presenter.levelled.clear()  # straighten the new images when Straighten opens
        self.choices.export.stem = ""
        self.go_to(StepId.IMAGE)

    def _new_blot(self) -> None:
        """Show the start page, with a way back to the blot that is open."""
        entry = self.session.membrane.image
        self.start.picker.set_current(entry.title if entry is not None else None)
        self.start.show_picker()
        self.start.refresh()
        self.pages.setCurrentIndex(0)

    def set_assay(self, assay: Assay | None = None) -> None:
        """Measure the membrane as `assay`; with none, ask from a menu under the bar's chip."""
        assay = assay or self._pick_assay()
        if assay is None:
            return
        if self.session.set_assay(assay):
            self.show_toast(f"Measuring as {assay.name}: {assay.description}")
        self.go_to(self.step.id)

    def _pick_assay(self) -> Assay | None:
        menu = BioMenu(self)
        current = self.session.assay.id
        for group, members in assays.by_group(assays.ASSAYS):
            if menu.actions():
                menu.addSeparator()
            heading = menu.addAction(group.upper())
            heading.setEnabled(False)
            for assay in members:
                action = menu.addAction(f"{assay.icon}  {assay.name}")
                action.setData(assay.id)
                action.setCheckable(True)
                action.setChecked(assay.id == current)
                action.setToolTip(assay.description)
        menu.setToolTipsVisible(True)
        chip = self.bar.assay
        chosen = menu.exec(chip.mapToGlobal(chip.rect().bottomLeft()))
        if chosen is None or not chosen.data() or chosen.data() == current:
            return None
        return assays.get(str(chosen.data()))

    # ── Reacting to the session ──────────────────────────────────────────

    def _on_changed(self, changed: set[Stage]) -> None:
        has_image = self.session.membrane.image is not None
        self.pages.setCurrentIndex(1 if has_image else 0)
        if not has_image:
            self.start.refresh()
            return
        self.line_up.sync()
        self.presenter.refresh(changed)
        self.guide.sync(self.step)
        self._refresh_chrome()
        self.specks.look()

    def _refresh_chrome(self) -> None:
        """The checklist, the step bar and the open Results view, after any change."""
        if self.session.membrane.image is None:
            return
        if self.step.id == StepId.EXPORT:
            self.guide.next.setText(f"{self._next_text()} →")
        elif self.step.id in PREPARE_STEPS:  # the image shown, and what comes next, may differ
            self.guide.show_step(
                self.step, self.steps, self.session.assay, self._next_text(), self.order.name()
            )
        self.bar.show_assay(self.session.assay)
        self._refresh_checks()
        view = self.stage.currentWidget()
        if isinstance(view, CompareView | FigureView | ExportView):
            view.refresh()

    def _refresh_checks(self) -> None:
        """The checklist and the step bar's marks: what reads the quality checks (and only
        that, when specks are found: the step's controls may be mid-edit).
        """
        if self.session.membrane.image is None:
            return
        on = self.order.shown if self.step.id in PREPARE_STEPS else None
        self.guide.show_checklist(checklist(self.session, self.step.id, on))
        states = self.progress.states(self.step)
        shown = shown_image(self.session)
        bars = self.progress.bars()
        for card in self.bar.cards:
            card.show_state(
                self.step.id,
                states,
                self.progress.status(card.group),
                thumbnail(shown, self.session.membrane, card.group, bars),
            )

    # ── Keys ─────────────────────────────────────────────────────────────

    def _toggle_shortcuts(self) -> None:
        self.shortcuts.toggle(self.bar.tools.get("?"))

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.continue_()
            event.accept()
            return
        keys = {
            Qt.Key.Key_Left: lambda: self.presenter.step_lane(-1),
            Qt.Key.Key_Right: lambda: self.presenter.step_lane(1),
            Qt.Key.Key_Up: lambda: self.presenter.step_band(-1),
            Qt.Key.Key_Down: lambda: self.presenter.step_band(1),
            Qt.Key.Key_Delete: self.presenter.delete_selected_band,
            Qt.Key.Key_Backspace: self.presenter.delete_selected_band,
            Qt.Key.Key_Question: self._toggle_shortcuts,
        }
        action = keys.get(Qt.Key(event.key()))
        if action is None:
            super().keyPressEvent(event)
            return
        action()
        event.accept()

    # ── Exporting ────────────────────────────────────────────────────────

    def _export(self) -> None:
        entry = self.session.membrane.image
        if entry is None:
            return
        c = self.choices.export
        kinds = c.ready
        if not kinds:
            self.show_toast("Tick at least one export, or pick a preset.")
            return
        folder = c.default_folder(entry.path)
        stem = c.stem or Path(entry.path).stem
        try:
            files = export.write(self.session, kinds, folder, stem)
        except OSError as exc:
            show_error(self, "Export failed", f"Could not write to {folder}:\n{exc}")
            return
        if ExportKind.WORKFLOW in kinds:
            self._save()
        if files:
            self.show_toast(f"Saved {plural(len(files), 'file')} to {folder}")

    # ── PluginBase: state, workflows, lifecycle ──────────────────────────

    def get_state(self) -> GelBlotState:
        return GelBlotState.of(self.session.membrane, (s.value for s in self.progress.done))

    def set_state(self, state: PluginState) -> None:
        assert isinstance(state, GelBlotState)
        self.progress.restore(state.steps_done)
        self.session.load(state.to_membrane())

    def export_state(self) -> dict:
        return self.get_state().to_dict()

    def load_workflow(
        self, payload: dict, filename: str | None = None, metadata: dict | None = None
    ) -> None:
        try:
            state = GelBlotState.from_dict(payload)
            membrane = state.to_membrane()
        except (KeyError, TypeError, ValueError) as exc:
            show_error(self, "Could not open the workflow", str(exc))
            return
        missing = [e.path for e in membrane.images if not Path(e.path).is_file()]
        if missing:
            show_warning(
                self,
                "Image not found",
                "This workflow's image is no longer at:\n" + "\n".join(missing),
            )
            return
        self.progress.restore(state.steps_done)
        self.session.load(membrane)
        self._filename, self._metadata = filename, dict(metadata or {})
        self.go_to(self.progress.first_open(self.step, self.steps).id)

    def _project_manager(self) -> Any:
        return getattr(self.window(), "project_manager", None)

    def _save(self) -> None:
        pm = self._project_manager()
        if pm is None:
            show_warning(
                self, "No project open", "Open a project in Karcytics to save this workflow."
            )
            return
        if not self._filename:
            dialog = SaveWorkflowDialog(self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            self._metadata = dialog.get_metadata()
        if self._write(pm):
            self.show_toast("Workflow saved.")

    def _write(self, pm: Any, quiet: bool = False) -> bool:
        revision = self.session.history.revision
        try:
            self._filename = pm.save_workflow(
                module_id=self.plugin_id,
                payload=self.export_state(),
                metadata=self._metadata,
                filename=self._filename,
            )
        except Exception as exc:  # the project manager reports any failure as an exception
            self.logger.exception("Saving the workflow failed.")
            if not quiet:
                show_error(self, "Save failed", str(exc))
            return False
        self.session.history.mark_clean(revision)
        return True

    def _autosave(self, done) -> None:
        pm = self._project_manager()
        done(pm is not None and self._write(pm, quiet=True))

    def begin_async_init(self) -> None:
        QTimer.singleShot(0, self.panel_ready.emit)
        QTimer.singleShot(0, self.data_ready.emit)

    def cleanup(self) -> None:
        self.opener.cleanup()
        self.specks.cleanup()
        self.bench.canvas.cleanup()
        super().cleanup()
