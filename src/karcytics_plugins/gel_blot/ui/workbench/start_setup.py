"""The second start page: the chosen assay's images, one numbered slot each, and the way ahead.

Each slot says what to bring ("A photo or scan of the same membrane after
Ponceau S…") and takes a drop or a file. The first is the image that is
measured; the others can be added now or later. Under the slots, the four
stages are pictured on the sample blot with this assay's own steps.
"""

from __future__ import annotations

from pathlib import Path

from karcytics_sdk.plugin import ModuleCard, PrimaryButton, SecondaryButton
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...analysis.assays import Assay, ImageSlot, Loading
from ...analysis.steps import GROUPS, StepId, steps_in
from .start_parts import MembraneDrop, StagePicture, heading, image_preview, tip_card
from .widgets import caption, clear_layout

_PICTURE = (220, 120)

#: What a finished blot gives (each is an Export option).
OUTPUTS = (
    ("Excel workbook", "results, groups, bands, lanes, the methods and every QC check"),
    ("Tidy CSV", "one row per lane and protein, ready for R, Python or Prism"),
    ("Methods and references", "a paragraph for your paper, with BibTeX"),
    ("A record of the raw data", "each image's checksum, how it was turned, cropped and lined up"),
)


def stage_line(assay: Assay, group: int) -> str:
    """What stage `group` does for `assay`, in one line."""
    stain = assay.stain
    if group == 0:
        measured = assay.slots[0].in_text
        place = (
            f", line up the {stain.in_text}" if stain and StepId.PLACE not in assay.skips else ""
        )
        return f"Check the {measured}, level the bands, crop to the membrane{place}."
    if group == 1:
        return "Frame each lane and say what is in it."
    if group == 2:
        if assay.loading == Loading.HOUSEKEEPING:
            return "Subtract the background, box the bands, name the target and the housekeeping protein."
        return "Subtract the background, box the bands, name the proteins."
    if assay.loading == Loading.TOTAL_PROTEIN and stain is not None:
        return f"Divide by the {stain.in_text}, compare the groups, lay out the figure, export."
    if assay.loading == Loading.HOUSEKEEPING:
        return "Divide by the housekeeping band, compare the groups, lay out the figure, export."
    return "Compare each lane with the control, then the groups; lay out the figure, export."


def step_names(assay: Assay, group: int) -> str:
    return "  ·  ".join(s.name for s in steps_in(group) if s.id not in assay.skips)


class SlotCard(ModuleCard):
    """One image the assay asks for: what to bring, and a drop zone that shows it once chosen."""

    choose_requested = Signal(int)
    path_dropped = Signal(int, str)
    cleared = Signal(int)

    def __init__(self, index: int, slot: ImageSlot, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index, self.slot = index, slot
        self.path: str | None = None
        self.setAcceptDrops(True)
        number = QLabel(str(index + 1))
        number.setFixedSize(22, 22)
        number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme_manager.apply_style(
            number,
            "background: {ACCENT_PRIMARY}; color: {BG_DARKEST}; border-radius: 11px; "
            "font-weight: 700; font-size: 11px;",
        )
        name = QLabel(slot.name)
        theme_manager.apply_style(
            name, "color: {FG_PRIMARY}; font-size: 15px; font-weight: 600; background: transparent;"
        )
        need = (
            "measured" if index == 0 else "optional · now or later" if slot.optional else "needed"
        )
        self.need = QLabel(need)
        theme_manager.apply_style(
            self.need,
            "color: {FG_SECONDARY}; font-size: 10px; font-weight: 600; background: transparent;",
        )
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(number)
        top.addWidget(name, 1)
        top.addWidget(self.need)
        self.drop = MembraneDrop(_PICTURE)
        self.picture = QLabel()
        self.picture.setFixedSize(*_PICTURE)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme_manager.apply_style(self.picture, "background: {BG_MEDIUM}; border-radius: 6px;")
        self.picture.hide()
        self.file = caption("Drop the file here, or choose it")
        self.btn_choose = SecondaryButton("Choose…")
        self.btn_choose.setToolTip(f"Choose the {slot.in_text}")
        self.btn_choose.clicked.connect(lambda: self.choose_requested.emit(self.index))
        self.btn_clear = SecondaryButton("Clear")
        self.btn_clear.clicked.connect(lambda: self.cleared.emit(self.index))
        self.btn_clear.hide()
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_choose)
        buttons.addWidget(self.btn_clear)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(caption(slot.what))
        layout.addWidget(self.drop, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.file)
        layout.addLayout(buttons)
        layout.addStretch()

    def set_path(self, path: str | None) -> None:
        self.path = path
        preview = image_preview(path) if path else None
        self.drop.setVisible(preview is None)
        self.picture.setVisible(preview is not None)
        if preview is not None:
            self.picture.setPixmap(
                preview.scaled(self.picture.size(), Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            )  # fmt: skip
        self.file.setText(Path(path).name if path else "Drop the file here, or choose it")
        self.btn_choose.setText("Change…" if path else "Choose…")
        self.btn_clear.setVisible(bool(path))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.path_dropped.emit(self.index, paths[0])
            event.acceptProposedAction()


class SetupPage(QWidget):
    """The chosen assay: its images to bring, the start button, and what happens next."""

    back_requested = Signal()
    choose_requested = Signal(int)  # the panel asks for a file for slot i
    start_requested = Signal(str, object)  # assay id, [path per slot or None]
    sample_requested = Signal(str)  # assay id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.assay: Assay | None = None
        self.slots: list[SlotCard] = []
        self.legend_pictures: list[StagePicture] = []
        self.legend_lines: list[tuple[QLabel, QLabel]] = []
        columns = QHBoxLayout(self)
        columns.setContentsMargins(40, 24, 40, 32)
        columns.setSpacing(32)
        columns.addLayout(self._build_main(), 7)
        columns.addLayout(self._build_side(), 3)

    def _build_main(self) -> QVBoxLayout:
        self.btn_back = SecondaryButton("← All kinds of blot")
        self.btn_back.clicked.connect(self.back_requested)
        self.eyebrow = QLabel("")
        self.title = QLabel("")
        self.lede = QLabel("")
        self.lede.setWordWrap(True)
        theme_manager.apply_style(
            self.eyebrow,
            "color: {ACCENT_PRIMARY}; font-size: 11px; font-weight: 700; letter-spacing: 3px;",
        )
        theme_manager.apply_style(
            self.title, "color: {FG_PRIMARY}; font-size: 28px; font-weight: 700;"
        )
        theme_manager.apply_style(self.lede, "color: {FG_SECONDARY}; font-size: 14px;")
        self.slot_row = QHBoxLayout()
        self.slot_row.setSpacing(14)
        self.btn_start = PrimaryButton("Start measuring →")
        self.btn_start.clicked.connect(self._start)
        self.btn_sample = SecondaryButton("Use the sample images")
        self.btn_sample.clicked.connect(
            lambda: self.sample_requested.emit(self.assay.id if self.assay else "")
        )
        self.start_note = caption("")
        start = QHBoxLayout()
        start.addWidget(self.btn_start)
        start.addWidget(self.btn_sample)
        start.addWidget(self.start_note, 1)
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(self.btn_back, 0, Qt.AlignmentFlag.AlignLeft)
        column.addSpacing(4)
        column.addWidget(self.eyebrow)
        column.addWidget(self.title)
        column.addWidget(self.lede)
        column.addSpacing(6)
        column.addWidget(heading("Your images"))
        column.addLayout(self.slot_row)
        column.addLayout(start)
        column.addSpacing(14)
        column.addWidget(heading("What happens next"))
        column.addLayout(self._build_legend(), 1)
        return column

    def _build_legend(self) -> QGridLayout:
        legend = QGridLayout()
        legend.setHorizontalSpacing(18)
        legend.setVerticalSpacing(14)
        for g, name in enumerate(GROUPS):
            picture = StagePicture()
            self.legend_pictures.append(picture)
            title = QLabel(f"{g + 1} · {name}")
            theme_manager.apply_style(
                title, "color: {FG_PRIMARY}; font-weight: 600; font-size: 14px;"
            )
            line = QLabel("")
            line.setWordWrap(True)
            theme_manager.apply_style(line, "color: {FG_SECONDARY};")
            steps = caption("")
            self.legend_lines.append((line, steps))
            cell = QVBoxLayout()
            cell.setSpacing(4)
            cell.addWidget(picture, 1)
            cell.addSpacing(4)
            cell.addWidget(title)
            cell.addWidget(line)
            cell.addWidget(steps)
            legend.addLayout(cell, g // 2, g % 2)
        for i in range(2):
            legend.setColumnStretch(i, 1)
            legend.setRowStretch(i, 1)
        return legend

    def _build_side(self) -> QVBoxLayout:
        self.tips_box = QVBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addSpacing(40)
        column.addWidget(heading("Before you start"))
        column.addLayout(self.tips_box)
        column.addSpacing(6)
        column.addWidget(heading("What you take away"))
        column.addWidget(tip_card(OUTPUTS, numbered=False))
        column.addStretch()
        return column

    # ── The assay ────────────────────────────────────────────────────────

    def set_assay(self, assay: Assay) -> None:
        """Show `assay`'s images to bring (all empty) and its stages."""
        self.assay = assay
        self.eyebrow.setText(assay.group.upper())
        self.title.setText(f"{assay.icon}  {assay.name}")
        self.lede.setText(assay.description)
        clear_layout(self.slot_row)
        self.slots = []
        for i, slot in enumerate(assay.slots):
            card = SlotCard(i, slot)
            card.choose_requested.connect(self.choose_requested)
            card.path_dropped.connect(self.set_path)
            card.cleared.connect(lambda i: self.set_path(i, None))
            self.slots.append(card)
            self.slot_row.addWidget(card, 1)
        if len(assay.slots) == 1:
            self.slot_row.addStretch(1)  # one slot stays card-sized
        for g, (line, steps) in enumerate(self.legend_lines):
            line.setText(stage_line(assay, g))
            steps.setText(step_names(assay, g))
        clear_layout(self.tips_box)
        if assay.start_tips:
            self.tips_box.addWidget(tip_card(assay.start_tips))
        self._update_start()

    def set_path(self, index: int, path: str | None) -> None:
        if 0 <= index < len(self.slots):
            self.slots[index].set_path(path)
        self._update_start()

    def paths(self) -> list[str | None]:
        return [card.path for card in self.slots]

    def _update_start(self) -> None:
        ready = bool(self.slots and self.slots[0].path)
        self.btn_start.setEnabled(ready)
        if not ready and self.slots:
            self.start_note.setText(f"Add the {self.slots[0].slot.in_text} to start.")
        elif any(c.path is None for c in self.slots[1:]):
            missing = next(c.slot.in_text for c in self.slots[1:] if c.path is None)
            self.start_note.setText(f"You can add the {missing} later, in Check image.")
        else:
            self.start_note.setText(
                "Lanes and bands are found for you; each step says what to check."
            )

    def _start(self) -> None:
        if self.assay is not None and self.slots and self.slots[0].path:
            self.start_requested.emit(self.assay.id, self.paths())
