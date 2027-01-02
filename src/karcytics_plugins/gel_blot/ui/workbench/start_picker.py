"""The first start page: "What are you measuring?", a card per assay, with recent blots beside.

Picking a card opens that assay's images page; an assay still to come
shows its phase and can't be picked. The sample blot and the blots opened
before sit on the right, so a returning user is one click from work.
"""

from __future__ import annotations

from pathlib import Path

from karcytics_sdk.plugin import ModuleCard, PrimaryButton, SecondaryButton
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...analysis import assays
from ...analysis.assays import Assay
from .start_parts import ImageCard, heading, tip_card
from .widgets import themed

_COLUMNS = 3
_SIDE_WIDTH = 320  # the sample and recent cards need this to read well

TIPS = (
    ("Export the raw image", "A 16-bit TIFF straight from the imager. Screenshots and JPEGs squash the bright end."),
    ("Use the shortest exposure that shows every band", "Burnt-out bands can't be measured; Gel & Blot shows them in red."),
    ("Load a ladder and a loading control", "The ladder gives sizes; the loading control corrects for how much went in each lane."),
)  # fmt: skip


def _rgba(token: str, alpha: float) -> str:
    """The theme colour `token` ("ACCENT_PRIMARY") at `alpha`, for a stylesheet."""
    c = QColor(themed("{" + token + "}"))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def images_line(assay: Assay) -> str:
    """The images an assay takes, in a few words ("Blot + Ponceau stain photo")."""
    return " + ".join(s.name for s in assay.slots)


class AssayCard(ModuleCard):
    """One assay: its icon, name, a sentence, the images it takes and what it gives."""

    clicked = Signal(str)
    _built = False  # True once the labels exist (ModuleCard styles itself before that)

    def __init__(self, assay: Assay, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.assay = assay
        self.available = not assay.coming
        self._last = False
        self.setObjectName("GelBlotAssay")
        self.setMinimumHeight(150 if self.available else 104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if self.available:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(f"Start: {assay.name}")
        else:
            self.setToolTip("Not available yet")
        self.icon = QLabel(assay.icon)
        self.icon.setFixedSize(40, 40)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name = QLabel(assay.name)
        self.name.setWordWrap(True)
        self.chip = QLabel("Coming soon" if assay.coming else "Last used")
        self.chip.setVisible(not self.available)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self.icon)
        top.addWidget(self.name, 1)
        top.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignTop)
        self.description = QLabel(assay.description)
        self.description.setWordWrap(True)
        self.description.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.takes = QLabel(f"🖼  {images_line(assay)}" if self.available else "")
        self.gives = QLabel(f"→  {assay.outputs}" if assay.outputs else "")
        for label in (self.takes, self.gives):
            label.setWordWrap(True)
            label.setVisible(bool(label.text()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(self.description, 1)
        layout.addWidget(self.takes)
        layout.addWidget(self.gives)
        self._built = True
        self.apply_theme()

    def set_last_used(self, last: bool) -> None:
        self._last = last and self.available
        self.chip.setVisible(self._last or not self.available)
        self.apply_theme()

    def _apply_theme_styles(self) -> None:  # ModuleCard calls this when the theme changes
        self.apply_theme()

    def apply_theme(self) -> None:
        if not self._built:  # ModuleCard styles itself before the labels exist
            return
        border = "{ACCENT_PRIMARY}" if self._last else "{BORDER}"
        hover = (
            "QFrame#GelBlotAssay:hover { background: {BG_MEDIUM}; border: 1px solid {ACCENT_PRIMARY}; }"
            if self.available
            else ""
        )
        self.setStyleSheet(
            themed(
                "QFrame#GelBlotAssay { background: {BG_DARK}; border: 1px solid "
                + border
                + "; border-radius: 12px; } "
                + hover
            )
        )
        plain = "background: transparent; border: none;"
        ink = "{FG_PRIMARY}" if self.available else "{FG_SECONDARY}"
        tint = _rgba("ACCENT_PRIMARY", 0.12 if self.available else 0.05)
        self.icon.setStyleSheet(f"background: {tint}; border-radius: 10px; font-size: 20px;")
        self.name.setStyleSheet(
            themed(plain + " color: " + ink + "; font-size: 15px; font-weight: 600;")
        )
        self.description.setStyleSheet(themed(plain + " color: {FG_SECONDARY}; font-size: 12px;"))
        self.takes.setStyleSheet(themed(plain + " color: {FG_SECONDARY}; font-size: 11px;"))
        self.gives.setStyleSheet(
            themed(plain + " color: {ACCENT_PRIMARY}; font-size: 11px; font-weight: 600;")
        )
        chip = "ACCENT_PRIMARY" if self.available else "FG_SECONDARY"
        self.chip.setStyleSheet(
            themed(
                f"background: {_rgba(chip, 0.14)}; color: {{{chip}}}; border-radius: 8px; "
                "padding: 1px 8px; font-size: 10px; font-weight: 600;"
            )
        )

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.available:
            self.clicked.emit(self.assay.id)
        super().mouseReleaseEvent(event)


class PickerPage(QWidget):
    """Every assay by group, with the sample, the recent blots and the tips beside them."""

    assay_chosen = Signal(str)
    sample_requested = Signal()
    recent_chosen = Signal(str)
    resume_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cards: dict[str, AssayCard] = {}
        self.recent_cards: list[ImageCard] = []
        columns = QHBoxLayout(self)
        columns.setContentsMargins(40, 32, 40, 32)
        columns.setSpacing(32)
        side = QWidget()
        side.setLayout(self._build_side())
        side.setMinimumWidth(_SIDE_WIDTH)
        side.setMaximumWidth(int(_SIDE_WIDTH * 1.3))
        columns.addLayout(self._build_main(), 1)
        columns.addWidget(side)

    def _build_main(self) -> QVBoxLayout:
        eyebrow = QLabel("GEL & BLOT")
        title = QLabel("What are you measuring?")
        lede = QLabel(
            "Pick the kind of blot or gel. It sets which images you bring, how lanes are "
            "normalised, and what each step tells you. You can switch at any time from the bar "
            "at the top."
        )
        lede.setWordWrap(True)
        theme_manager.apply_style(
            eyebrow,
            "color: {ACCENT_PRIMARY}; font-size: 11px; font-weight: 700; letter-spacing: 3px;",
        )
        theme_manager.apply_style(title, "color: {FG_PRIMARY}; font-size: 30px; font-weight: 700;")
        theme_manager.apply_style(lede, "color: {FG_SECONDARY}; font-size: 14px;")
        self.btn_resume = PrimaryButton("")
        self.btn_resume.clicked.connect(self.resume_requested)
        self.btn_resume.hide()
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(eyebrow)
        column.addWidget(title)
        column.addWidget(lede)
        column.addWidget(self.btn_resume, 0, Qt.AlignmentFlag.AlignLeft)
        for group, members in assays.by_group():
            column.addSpacing(10)
            column.addWidget(heading(group))
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(14)
            for i, assay in enumerate(members):
                card = AssayCard(assay)
                card.clicked.connect(self.assay_chosen)
                self.cards[assay.id] = card
                grid.addWidget(card, i // _COLUMNS, i % _COLUMNS)
            for c in range(_COLUMNS):
                grid.setColumnStretch(c, 1)
            column.addLayout(grid)
        column.addStretch()
        return column

    def _build_side(self) -> QVBoxLayout:
        self.recent_heading = heading("Continue where you left off")
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(8)
        self.sample_card = ImageCard(
            "The sample blot",
            "A made-up western with a Ponceau photo: a ladder, control and LPS in triplicate, "
            "p-AKT and GAPDH. Every step works on it.",
            "Open ▸",
        )
        self.sample_card.clicked.connect(self.sample_requested)
        self.btn_sample = SecondaryButton("Try the sample blot")
        self.btn_sample.setToolTip("Open the sample as a western normalised to its Ponceau stain.")
        self.btn_sample.clicked.connect(self.sample_requested)
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(self.recent_heading)
        column.addLayout(self.recent_box)
        column.addSpacing(6)
        column.addWidget(heading("New to Gel & Blot?"))
        column.addWidget(self.sample_card)
        column.addWidget(self.btn_sample, 0, Qt.AlignmentFlag.AlignLeft)
        column.addSpacing(6)
        column.addWidget(heading("For numbers you can trust"))
        column.addWidget(tip_card(TIPS))
        column.addStretch()
        return column

    def show_recent(self, paths: list[str], measured_as: dict[str, str]) -> None:
        """`paths` as cards, each saying what it was measured as."""
        for card in self.recent_cards:
            card.deleteLater()
        self.recent_cards = []
        self.recent_heading.setVisible(bool(paths))
        for path in paths:
            assay = assays.BY_ID.get(measured_as.get(path, ""))
            where = f"in {Path(path).parent.name}"
            card = ImageCard(
                Path(path).name, f"{assay.name} · {where}" if assay else where, "Open ▸"
            )
            card.setToolTip(path)
            card.clicked.connect(lambda p=path: self.recent_chosen.emit(p))
            self.recent_box.addWidget(card)
            self.recent_cards.append(card)

    def set_current(self, title: str | None) -> None:
        """Offer to go back to the blot open now (`title`), or nothing when none is open."""
        self.btn_resume.setText(f"← Back to {title}" if title else "")
        self.btn_resume.setVisible(bool(title))

    def mark_last(self, assay_id: str) -> None:
        for card_id, card in self.cards.items():
            card.set_last_used(card_id == assay_id)
