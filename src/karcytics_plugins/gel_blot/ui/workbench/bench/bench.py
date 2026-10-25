"""The bench: the blot in the middle and, around it, only what the open step needs.

┌───────┬─────────────────┬──────────┬──────────────────────┐
│       │ plan header     │          │                      │
├───────┼─────────────────┼──────────┼──────────────────────┤
│ ruler │ blot canvas     │ targets  │ the step's pane      │
├───────┼─────────────────┼──────────┴──────────────────────┤
│       │ strip           │ what the strip shows            │
└───────┴─────────────────┴─────────────────────────────────┘

The header shows from Find lanes on, the targets column while bands are
checked and named, and the strip under the lanes for Find lanes (column
profile) and Normalise (results). ``show_step`` sets all of that.
"""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import BioCaptionLabel
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QStackedWidget, QWidget

from ....analysis.session import BlotSession
from ....analysis.steps import BY_ID, Step, StepId
from ..line_up import LineUp
from .blot_canvas import BlotCanvas
from .column_views import ColumnProfile, PlanHeader, ResultsStrip
from .lane_axis import LaneAxis
from .membrane_views import ImageList, PlacePane
from .panes import (
    CropPane,
    ImagePane,
    LanesPane,
    NormalisePane,
    Pane,
    SamplesPane,
    SizesPane,
    StraightenPane,
    TracePane,
)
from .selection import Selection
from .side_views import SizeRuler, TargetColumn
from .subject_bar import SubjectBar

GESTURES = (
    ("Click", "Select a lane or band"),
    ("Drag a lane edge", "Move it (Find lanes)"),
    ("Double-click in a lane", "Add a band there (Find bands)"),
    ("Shift + drag in a lane", "Measure exactly the rows you drag over"),
    ("Right-click", "Split, merge or gap lanes; delete a band"),
    ("Wheel · Ctrl + drag", "Zoom · pan; the views around the blot follow"),
    ("← → · ↑ ↓", "Previous or next lane · band"),
    ("Ctrl + Enter", "Continue to the next step"),
    ("Ctrl + Z · Ctrl + Shift + Z", "Undo · redo"),
    ("?", "Show or hide this card"),
)

_PREPARE_STEPS = {StepId.IMAGE, StepId.STRAIGHTEN, StepId.CROP}
_TARGET_STEPS = {StepId.BANDS, StepId.PROTEINS, StepId.SIZES, StepId.NORMALISE}
_PANE_WIDTH = 330


class Bench(QWidget):
    def __init__(
        self,
        session: BlotSession,
        line_up: LineUp,
        add_image: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.selection = Selection(self)
        self.canvas = BlotCanvas()
        self.axis = LaneAxis(self.canvas, self.selection.pointer, self)
        self.canvas.view_changed.connect(self.axis.changed)
        self.header = PlanHeader(self.axis)
        self.subject = SubjectBar(session, self.selection)
        self.ruler = SizeRuler(self.axis)
        self.targets = TargetColumn(self.axis)
        self.strip = ResultsStrip(self.axis)
        self.columns = ColumnProfile(self.axis)
        self.strip_note = BioCaptionLabel("")
        self.strip_note.setWordWrap(True)
        self.strip_note.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.strip_note.setContentsMargins(12, 0, 6, 0)

        s, sel, axis = session, self.selection, self.axis
        self.samples = SamplesPane(s, sel)
        self.image_list = ImageList(s, add_image)
        self.place = PlacePane(s, sel, line_up)
        self.panes: dict[StepId, Pane] = {
            StepId.IMAGE: ImagePane(s, sel, self.image_list),
            StepId.STRAIGHTEN: StraightenPane(s, sel),
            StepId.CROP: CropPane(s, sel),
            StepId.PLACE: self.place,
            StepId.LANES: LanesPane(s, sel),
            StepId.SAMPLES: self.samples,
            StepId.BACKGROUND: TracePane(s, sel, axis, "Lane profile"),
            StepId.BANDS: TracePane(s, sel, axis, "Lane profile"),
            StepId.PROTEINS: TracePane(s, sel, axis, "Lane profile"),
            StepId.SIZES: SizesPane(s, sel, axis),
            StepId.NORMALISE: NormalisePane(s, sel),
        }
        self.beside = QStackedWidget()
        self.beside.setMinimumWidth(_PANE_WIDTH)
        for pane in self.panes.values():
            self.beside.addWidget(pane)
        self.strips = QStackedWidget()
        self.strips.addWidget(self.columns)
        self.strips.addWidget(self.strip)
        self.step: Step = BY_ID[StepId.IMAGE]

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        grid.addWidget(self.header, 0, 0, 1, 2)
        grid.addWidget(self.subject, 0, 0, 1, 3)
        grid.addWidget(self.ruler, 1, 0)
        grid.addWidget(self.canvas, 1, 1)
        grid.addWidget(self.targets, 1, 2)
        grid.addWidget(self.beside, 0, 3, 2, 1)  # from the top: no gap beside the plan header
        grid.addWidget(self.strips, 2, 0, 1, 2)
        grid.addWidget(self.strip_note, 2, 2, 1, 2)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(3, 2)
        grid.setRowStretch(1, 1)

    @property
    def pane(self) -> Pane | None:
        return self.panes.get(self.step.id)

    def show_step(self, step: Step) -> None:
        """Show the parts of the bench `step` uses, and let the canvas do what it allows."""
        self.step = step
        at = step.index
        lanes_on = at >= BY_ID[StepId.LANES].index
        self.header.setVisible(lanes_on)
        self.subject.setVisible(step.id in _PREPARE_STEPS)
        if step.id in _PREPARE_STEPS:
            self.subject.refresh()
        self.targets.setVisible(step.id in _TARGET_STEPS)
        strip = {StepId.LANES: self.columns, StepId.NORMALISE: self.strip}.get(step.id)
        self.strips.setVisible(strip is not None)
        self.strip_note.setVisible(strip is not None)
        if strip is not None:
            self.strips.setCurrentWidget(strip)
        pane = self.pane
        if pane is not None:
            self.beside.setCurrentWidget(pane)
        self.canvas.set_marks_visible(lanes_on, at >= BY_ID[StepId.BANDS].index)
        self.canvas.set_edges_editable(step.id == StepId.LANES)
        self.canvas.show_level_guides(step.id == StepId.STRAIGHTEN)
        if step.id != StepId.PLACE:
            self.canvas.show_points([])
            self.canvas.show_overlay(None)
