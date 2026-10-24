"""The guide panel: where you are, what to check, the step's controls, and the way on.

Top to bottom, every step has the same shape:

1. "Prepare · step 2 of 14", the step's title and one sentence;
2. the checklist, which ticks itself and offers a fix where one exists;
3. the step's main controls;
4. *Fine-tune*: the method boxes (help, citation, reset, save as my defaults);
5. Back and a Continue button that says where it goes.
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioScrollArea, BioToggleButton, PrimaryButton, SecondaryButton
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ....analysis.session import BlotSession
from ....analysis.steps import GROUPS, STEPS, Item, Step, StepId
from .checklist import ChecklistView
from .controls import StepControls
from .method_box import MethodBox

#: Method families whose box is a step's main control rather than under Fine-tune.
MAIN_FAMILIES = {StepId.BACKGROUND: ("background",)}
#: Method families tucked under each step's Fine-tune.
FINE_FAMILIES = {
    StepId.LANES: ("lanes",),
    StepId.BANDS: ("bands", "integrate"),
    StepId.NORMALISE: ("normalize",),
}

#: The Continue button's words: what you confirm, then where it goes.
NEXT = {
    StepId.IMAGE: "Looks right · Straighten",
    StepId.STRAIGHTEN: "Level · Crop",
    StepId.CROP: "Cropped · Line up",
    StepId.PLACE: "Lined up · Find lanes",
    StepId.LANES: "Lanes right · Name samples",
    StepId.SAMPLES: "Named · Background",
    StepId.BACKGROUND: "Looks right · Find bands",
    StepId.BANDS: "Bands right · Name proteins",
    StepId.PROTEINS: "Named · Sizes",
    StepId.SIZES: "Skip for now · Normalise",
    StepId.NORMALISE: "Normalised · Compare",
    StepId.COMPARE: "Done · Figure",
    StepId.FIGURE: "Looks good · Export",
}


class StepPage(QWidget):
    """One step's controls and method boxes, scrolled as one."""

    def __init__(
        self,
        session: BlotSession,
        step: Step,
        controls: StepControls | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.controls = controls
        if controls is not None:
            layout.addWidget(controls)
        self.boxes = [MethodBox(session, f) for f in MAIN_FAMILIES.get(step.id, ())]
        for box in self.boxes:
            layout.addWidget(box)
        fine = [MethodBox(session, f) for f in FINE_FAMILIES.get(step.id, ())]
        self.fine = BioToggleButton("Fine-tune ▸")
        self.fine.setToolTip("The method behind this step and every one of its settings.")
        self.fine.setVisible(bool(fine))
        self.fine_body = QWidget()
        fine_layout = QVBoxLayout(self.fine_body)
        fine_layout.setContentsMargins(0, 0, 0, 0)
        for box in fine:
            fine_layout.addWidget(box)
        self.fine_body.setVisible(False)
        self.fine.toggled.connect(self._toggle_fine)
        layout.addWidget(self.fine, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.fine_body)
        self.boxes += fine
        layout.addStretch()

    def _toggle_fine(self, on: bool) -> None:
        self.fine_body.setVisible(on)
        self.fine.setText("Fine-tune ▾" if on else "Fine-tune ▸")

    def sync(self) -> None:
        if self.controls is not None:
            self.controls.sync()
        for box in self.boxes:
            box.sync()


class GuidePanel(QWidget):
    back_requested = Signal()
    next_requested = Signal()
    fix_requested = Signal(str)

    def __init__(
        self,
        session: BlotSession,
        controls: dict[StepId, StepControls],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("GelBlotGuide")
        self.setMinimumWidth(290)
        self.setMaximumWidth(360)
        self.kicker = QLabel("")
        self.title = QLabel("")
        self.title.setWordWrap(True)
        self.sentence = QLabel("")
        self.sentence.setWordWrap(True)
        self.checklist = ChecklistView()
        self.checklist.fix_requested.connect(self.fix_requested)

        self.pages: dict[StepId, StepPage] = {}
        # Only the open step's page is shown, so the panel is as tall as that page, not the tallest.
        self.stack = QWidget()
        stack_layout = QVBoxLayout(self.stack)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        for step in STEPS:
            page = StepPage(session, step, controls.get(step.id))
            self.pages[step.id] = page
            page.hide()
            stack_layout.addWidget(page)

        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(16, 14, 16, 10)
        column.setSpacing(10)
        column.addWidget(self.kicker)
        column.addWidget(self.title)
        column.addWidget(self.sentence)
        column.addWidget(self.checklist)
        column.addSpacing(4)
        column.addWidget(self.stack)
        column.addStretch()
        scroll = BioScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)

        self.back = SecondaryButton("←")
        self.back.setToolTip("Back to the previous step")
        self.back.clicked.connect(self.back_requested)
        self.next = PrimaryButton("")
        self.next.setToolTip("Continue (Ctrl+Enter)")
        self.next.clicked.connect(self.next_requested)
        footer = QHBoxLayout()
        footer.setContentsMargins(16, 10, 16, 12)
        footer.addWidget(self.back)
        footer.addWidget(self.next, 1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll, 1)
        outer.addLayout(footer)
        theme_manager.apply_style(
            self, "QWidget#GelBlotGuide { background: {BG_DARK}; border-left: 1px solid {BORDER}; }"
        )
        theme_manager.apply_style(
            self.kicker,
            "color: {ACCENT_PRIMARY}; font-size: 10px; font-weight: 700; letter-spacing: 1px;",
        )
        theme_manager.apply_style(
            self.title, "color: {FG_PRIMARY}; font-size: 17px; font-weight: 600;"
        )
        theme_manager.apply_style(self.sentence, "color: {FG_SECONDARY};")

    def show_step(self, step: Step, next_text: str = "") -> None:
        self.kicker.setText(f"{GROUPS[step.group].upper()} · STEP {step.index + 1} OF {len(STEPS)}")
        self.title.setText(step.title)
        self.sentence.setText(step.sentence)
        for step_id, page in self.pages.items():
            page.setVisible(step_id == step.id)
        self.back.setEnabled(step.index > 0)
        self.next.setText(f"{next_text or NEXT.get(step.id, 'Continue')} →")
        self.pages[step.id].sync()

    def show_checklist(self, items: list[Item]) -> None:
        self.checklist.set_items(items)

    def sync(self, step: Step) -> None:
        self.pages[step.id].sync()
