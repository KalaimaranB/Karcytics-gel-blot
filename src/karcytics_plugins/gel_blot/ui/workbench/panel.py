"""WorkbenchPanel: the Gel & Blot workbench's PluginBase. It builds the views and wires them up.

Everything the user decides lives in a ``BlotSession``; the bench draws
it (through ``BenchPresenter``) and the stage panel edits it. This class
only owns the plugin's lifecycle: the start page, the stage rail, undo,
saving, loading and autosave.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from karcytics_sdk.plugin import (
    BioCaptionLabel,
    BioSplitter,
    PluginBase,
    PluginState,
    SecondaryButton,
    StageRail,
    StageStatus,
)
from karcytics_sdk.plugin.dialogs import (
    SaveWorkflowDialog,
    get_image_path,
    show_error,
    show_warning,
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ...analysis.model.plan import LoadingPlan
from ...analysis.pipeline import Stage
from ...analysis.qc import Severity
from ...analysis.session import BlotSession
from ...analysis.state import GelBlotState
from ...analysis.synthetic import sample_plan_rows, write_sample
from . import preferences
from .bench.bench import Bench
from .bench.blot_canvas import Tool
from .bench_presenter import BenchPresenter
from .stage_controls import ImageControls, NormalizeControls, PlanControls
from .stage_panel import StagePage, StagePanel, my_defaults
from .start_page import StartPage, remember_recent

STAGES = list(Stage)
_STATUS = {Severity.ERROR: StageStatus.ERROR, Severity.WARNING: StageStatus.WARNING}


class WorkbenchPanel(PluginBase):
    panel_ready = Signal()
    data_ready = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("gel_blot", parent)
        self.session = BlotSession()
        self._filename: str | None = None
        self._metadata: dict[str, Any] = {}
        self.bind_undo_history(self.session.history, self.session.restore)

        self.start = StartPage()
        self.bench = Bench()
        self.presenter = BenchPresenter(self.session, self.bench, self)
        self.image_controls = ImageControls(self.session, self.bench.canvas.set_tool)
        self.normalize_controls = NormalizeControls(self.session)
        self.stage_panel = StagePanel(self._build_pages())
        self.rail = StageRail([s.label for s in STAGES])
        self.hint = BioCaptionLabel("")

        self._layout()
        self._connect()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setup_workflow_autosave(
            has_saved_once=lambda: bool(self._filename),
            save=self._autosave,
            has_unsaved_changes=lambda: not self.session.history.is_clean,
        )
        self._go_to(Stage.IMAGES)

    # ── Building ─────────────────────────────────────────────────────────

    def _build_pages(self) -> list[StagePage]:
        s = self.session
        return [
            StagePage(s, Stage.IMAGES, "Check the blot is upright: lanes run top to bottom, wells at the top. "
                      "Crop to the membrane and exclude any dust.", ("Next: lanes →", lambda: self._go_to(Stage.LANES)),
                      self.image_controls),
            StagePage(s, Stage.LANES, "Check that each lane sits between two dashed lines. Name the lanes above the blot.",
                      ("Find lanes again", s.lanes.find), PlanControls(s)),
            StagePage(s, Stage.BANDS, "Check each band has a box around it. Click a row on the right of the blot to "
                      "name its protein.", ("Find bands again", s.bands.find), None),
            StagePage(s, Stage.NORMALIZE, "Choose the loading control and the lane to compare against.",
                      None, self.normalize_controls),
            StagePage(s, Stage.COMPARE, "Comparing several blots, with statistics, is coming next. "
                      "Export the results table from the Normalize step for now.", None, None),
        ]  # fmt: skip

    def _layout(self) -> None:
        top = QHBoxLayout()
        top.addWidget(self.rail, 1)
        for text, tip, run in (
            ("Open…", "Open another blot image", self._choose_image),
            ("Save", "Save this workflow in the project", self._save),
            ("?", "Show the mouse and keyboard shortcuts", self.bench.shortcuts.toggle),
        ):
            button = SecondaryButton(text)
            button.setToolTip(tip)
            button.clicked.connect(run)
            top.addWidget(button)
        work = BioSplitter(Qt.Orientation.Horizontal)
        work.addWidget(self.bench)
        work.addWidget(self.stage_panel)
        work.setStretchFactor(0, 1)
        work.setSizes([900, 340])
        workspace = QWidget()
        column = QVBoxLayout(workspace)
        column.setContentsMargins(6, 6, 6, 6)
        column.addLayout(top)
        column.addWidget(work, 1)
        column.addWidget(self.hint)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.start)
        self.pages.addWidget(workspace)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pages)

    def _connect(self) -> None:
        self.session.add_listener(self._on_changed)
        self.rail.stage_clicked.connect(lambda i: self._go_to(STAGES[i]))
        self.start.open_requested.connect(self._choose_image)
        self.start.sample_requested.connect(self._open_sample)
        self.start.path_chosen.connect(self.open_image)
        self.bench.canvas.files_dropped.connect(lambda paths: self.open_image(paths[0]))
        self.bench.canvas.load_requested.connect(self._choose_image)
        self.presenter.hint.connect(self.hint.setText)
        self.presenter.rect_tool_used.connect(self.image_controls.release_tools)

    # ── Opening ──────────────────────────────────────────────────────────

    def _choose_image(self) -> None:
        path = get_image_path(self, "Open a blot image")
        if path:
            self.open_image(path)

    def open_image(self, path: str, plan: LoadingPlan | None = None) -> None:
        defaults = {f: (d.get("method", ""), d.get("params", {})) for f, d in my_defaults().items()}
        try:
            self.session.open_image(path, plan, defaults)
        except (OSError, ValueError) as exc:
            show_error(self, "Could not open the image", f"{Path(path).name}:\n{exc}")
            return
        self._filename, self._metadata = None, {}
        if plan is None:
            remember_recent(path)
        self._go_to(Stage.IMAGES)

    def _open_sample(self) -> None:
        folder = Path(tempfile.gettempdir()) / "karcytics_gel_blot"
        self.open_image(str(write_sample(folder)), LoadingPlan.from_rows(sample_plan_rows()))
        self.show_toast("This is a made-up blot. Try naming the two band rows, then Normalize.")

    # ── Reacting to the session ──────────────────────────────────────────

    def _on_changed(self, changed: set[Stage]) -> None:
        has_image = self.session.membrane.image is not None
        self.pages.setCurrentIndex(1 if has_image else 0)
        if not has_image:
            self.start.refresh()
            return
        self.presenter.refresh(changed)
        self.stage_panel.sync()
        for i, stage in enumerate(STAGES):
            worst, messages, done = self.session.stage_state(stage)
            status = _STATUS.get(worst) if worst else None
            self.rail.set_status(
                i, status or (StageStatus.OK if done else StageStatus.NONE), messages
            )

    def _go_to(self, stage: Stage) -> None:
        index = STAGES.index(stage)
        self.rail.set_current(index)
        self.stage_panel.show_stage(index)
        self.presenter.set_stage(stage)
        if stage != Stage.IMAGES:
            self.image_controls.release_tools()
            self.bench.canvas.set_tool(Tool.SELECT)

    def keyPressEvent(self, event) -> None:
        keys = {
            Qt.Key.Key_Left: lambda: self.presenter.step_lane(-1),
            Qt.Key.Key_Right: lambda: self.presenter.step_lane(1),
            Qt.Key.Key_Up: lambda: self.presenter.step_band(-1),
            Qt.Key.Key_Down: lambda: self.presenter.step_band(1),
            Qt.Key.Key_Delete: self.presenter.delete_selected_band,
            Qt.Key.Key_Backspace: self.presenter.delete_selected_band,
            Qt.Key.Key_Question: self.bench.shortcuts.toggle,
        }
        action = keys.get(Qt.Key(event.key()))
        if action is None:
            super().keyPressEvent(event)
            return
        action()
        event.accept()

    # ── PluginBase: state, workflows, lifecycle ──────────────────────────

    def get_state(self) -> GelBlotState:
        return GelBlotState.of(self.session.membrane)

    def set_state(self, state: PluginState) -> None:
        assert isinstance(state, GelBlotState)
        self.session.load(state.to_membrane())

    def export_state(self) -> dict:
        return self.get_state().to_dict()

    def load_workflow(
        self, payload: dict, filename: str | None = None, metadata: dict | None = None
    ) -> None:
        try:
            membrane = GelBlotState.from_dict(payload).to_membrane()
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
        self.session.load(membrane)
        self._filename, self._metadata = filename, dict(metadata or {})
        self._go_to(Stage.IMAGES)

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

    def populate_preferences(self, dialog: Any) -> None:
        super().populate_preferences(dialog)
        preferences.add_page(dialog)

    def begin_async_init(self) -> None:
        QTimer.singleShot(0, self.panel_ready.emit)
        QTimer.singleShot(0, self.data_ready.emit)

    def cleanup(self) -> None:
        self.bench.canvas.cleanup()
        super().cleanup()
