"""The start page: drop a blot on the empty membrane, try the sample, or pick up a recent image.

Under the drop zone, the four stages are pictured on the sample blot, each
with its steps, so a first-timer sees the whole path before starting.
Pictures are drawn after the page shows, so opening Gel & Blot stays quick.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
from karcytics_sdk.plugin import (
    BioScrollArea,
    ModuleCard,
    PrimaryButton,
    SecondaryButton,
)
from karcytics_sdk.plugin.io import PluginConfig
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...analysis.model.image import BlotImage
from ...analysis.model.plan import LoadingPlan
from ...analysis.session import BlotSession
from ...analysis.steps import GROUPS, steps_in
from ...analysis.synthetic import sample_plan_rows, write_sample
from .display import pixmap, shown_image
from .journey import thumbnail
from .widgets import caption

RECENT_KEY = "recent_images"
RECENT_LIMIT = 8
RECENT_SHOWN = 4
_THUMB_ROWS = 120
_MAX_WIDTH = 1560
_STAGE_PICTURE = (520, 340)  # drawn this big, shown scaled to the room there is
_STAGE_HEIGHTS = (130, 520)  # a stage picture's least and most height on screen

#: One line per stage under its picture.
STAGE_LINES = (
    "Check the file, level the bands, crop to the membrane, line up a stain.",
    "Frame each lane and say what is in it.",
    "Subtract the background, box the bands, name the proteins.",
    "Normalise, compare the groups, lay out the figure, export.",
)

#: What a finished blot gives, for the start page (each is an Export option).
OUTPUTS = (
    ("Excel workbook", "results, groups, bands, lanes, the methods and every QC check"),
    ("Tidy CSV", "one row per lane and protein, ready for R, Python or Prism"),
    ("Methods and references", "a paragraph for your paper, with BibTeX"),
    ("A record of the raw data", "each image's checksum, how it was turned, cropped and lined up"),
)

TIPS = (
    ("Export the raw image", "A 16-bit TIFF straight from the imager. Screenshots and JPEGs squash the bright end."),
    ("Use the shortest exposure that shows every band", "Burnt-out bands can't be measured; Gel & Blot shows them in red."),
    ("Load a ladder and a loading control", "The ladder gives sizes; the loading control corrects for how much went in each lane."),
)  # fmt: skip


def remember_recent(path: str) -> None:
    """Put `path` at the top of the recent images (kept per user)."""
    config = PluginConfig("gel_blot")
    recent = [p for p in (config.get(RECENT_KEY, []) or []) if p != path]
    config.set(RECENT_KEY, [path, *recent][:RECENT_LIMIT])
    config.save()


def recent_images() -> list[str]:
    return [p for p in (PluginConfig("gel_blot").get(RECENT_KEY, []) or []) if Path(p).is_file()]


def image_preview(path: str) -> QPixmap | None:
    """A small grey preview of an image file, or None if it can't be read."""
    try:
        image = BlotImage.from_file(path)
    except (OSError, ValueError):
        return None
    grey = image.grey()
    step = max(1, grey.shape[0] // _THUMB_ROWS)
    return pixmap(np.ascontiguousarray(grey[::step, ::step]))


class StagePicture(QWidget):
    """A stage pictured on the sample blot, scaled to fit the room it has."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(_STAGE_HEIGHTS[0])
        self.setMaximumHeight(_STAGE_HEIGHTS[1])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.picture: QPixmap | None = None
        theme_manager.connect(self.update)

    def set_picture(self, picture: QPixmap) -> None:
        self.picture = picture
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(Colors.BG_MEDIUM))
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)
        if self.picture is not None:
            scaled = self.picture.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x, y = (self.width() - scaled.width()) / 2, (self.height() - scaled.height()) / 2
            painter.drawPixmap(
                QRectF(x, y, scaled.width(), scaled.height()),
                self.picture,
                QRectF(self.picture.rect()),
            )
        painter.end()


class MembraneDrop(QWidget):
    """An empty membrane with dashed lanes and an arrow: drop the image here."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(170, 132)
        theme_manager.connect(self.update)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(Colors.BG_MEDIUM))
        accent = QColor(Colors.ACCENT_PRIMARY)
        accent.setAlpha(140)
        painter.setPen(QPen(accent, 1.5, Qt.PenStyle.DashLine))
        lanes, gap = 6, 25
        for i in range(lanes):
            painter.drawRect(QRectF(11 + i * gap, 10, 19, self.height() - 20))
        font = QFont(painter.font())
        font.setPixelSize(40)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(Colors.ACCENT_PRIMARY))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "↓")
        painter.end()


class ImageCard(ModuleCard):
    """A clickable card: a picture, a title, a line under it and a chip."""

    clicked = Signal()

    def __init__(
        self, title: str, text: str, chip: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.picture = QLabel()
        self.picture.setFixedSize(96, 62)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme_manager.apply_style(self.picture, "background: {BG_MEDIUM}; border-radius: 5px;")
        self.title = QLabel(title)
        self.text = caption(text)
        self.chip = QLabel(chip)
        self.chip.setVisible(bool(chip))
        theme_manager.apply_style(
            self.title, "color: {FG_PRIMARY}; font-weight: 600; background: transparent;"
        )
        theme_manager.apply_style(
            self.chip,
            "color: {ACCENT_PRIMARY}; font-size: 11px; font-weight: 600; background: transparent;",
        )
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self.title)
        words.addWidget(self.text)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 12, 10)
        layout.setSpacing(12)
        layout.addWidget(self.picture)
        layout.addLayout(words, 1)
        layout.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_picture(self, picture: QPixmap | None) -> None:
        if picture is not None:
            self.picture.setPixmap(
                picture.scaled(self.picture.size(), Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            )  # fmt: skip

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def _heading(text: str) -> QLabel:
    label = QLabel(text.upper())
    theme_manager.apply_style(
        label, "color: {FG_SECONDARY}; font-size: 10px; font-weight: 700; letter-spacing: 2px;"
    )
    return label


def _tips(items: tuple[tuple[str, str], ...] = TIPS, numbered: bool = True) -> ModuleCard:
    tips = ModuleCard()
    layout = QVBoxLayout(tips)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(10)
    for i, (head, body) in enumerate(items, start=1):
        mark = f"{i}." if numbered else "✓"
        tip = QLabel(f"<b>{mark} {head}</b><br>{body}")
        tip.setWordWrap(True)
        theme_manager.apply_style(tip, "color: {FG_SECONDARY}; background: transparent;")
        layout.addWidget(tip)
    return tips


class StartPage(QWidget):
    open_requested = Signal()
    sample_requested = Signal()
    path_chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._drawn = False
        self.recent_cards: list[ImageCard] = []
        page = QWidget()
        page.setMaximumWidth(_MAX_WIDTH)
        columns = QHBoxLayout(page)
        columns.setContentsMargins(40, 32, 40, 32)
        columns.setSpacing(32)
        columns.addLayout(self._build_main(), 6)
        columns.addLayout(self._build_side(), 5)
        holder = QWidget()
        centred = QHBoxLayout(holder)  # the page takes the width up to its cap, then centres
        centred.addStretch(0)
        centred.addWidget(page, 1)
        centred.addStretch(0)
        page.setMinimumHeight(560)
        scroll = BioScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.refresh()

    def _build_main(self) -> QVBoxLayout:
        """The welcome, the drop zone and the four stages."""
        eyebrow = QLabel("GEL & BLOT")
        title = QLabel("Measure a blot, lane by lane.")
        title.setWordWrap(True)
        lede = QLabel(
            "Open an image from your imager. Gel & Blot checks it, straightens it, finds the lanes "
            "and bands, and walks you through each one, all the way to group comparisons and exports."
        )
        lede.setWordWrap(True)
        theme_manager.apply_style(
            eyebrow,
            "color: {ACCENT_PRIMARY}; font-size: 11px; font-weight: 700; letter-spacing: 3px;",
        )
        theme_manager.apply_style(title, "color: {FG_PRIMARY}; font-size: 30px; font-weight: 700;")
        theme_manager.apply_style(lede, "color: {FG_SECONDARY}; font-size: 14px;")
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(eyebrow)
        column.addWidget(title)
        column.addWidget(lede)
        column.addSpacing(10)
        column.addWidget(self._build_drop())
        column.addSpacing(14)
        column.addWidget(_heading("What happens next"))
        column.addLayout(self._build_legend(), 1)
        return column

    def _build_drop(self) -> ModuleCard:
        self.btn_open = PrimaryButton("Open image…")
        self.btn_open.clicked.connect(self.open_requested)
        self.btn_sample = SecondaryButton("Try the sample blot")
        self.btn_sample.setToolTip(
            "A made-up western: a ladder, control and LPS in triplicate, p-AKT and GAPDH."
        )
        self.btn_sample.clicked.connect(self.sample_requested)
        drop = ModuleCard()
        drop_title = QLabel("Drop a blot image here")
        theme_manager.apply_style(
            drop_title,
            "color: {FG_PRIMARY}; font-size: 16px; font-weight: 600; background: transparent;",
        )
        drop_text = caption(
            "TIFF, PNG or JPEG. The raw 16-bit export from a ChemiDoc, iBright or Odyssey measures best."
        )
        words = QVBoxLayout()
        words.addWidget(drop_title)
        words.addWidget(drop_text)
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_open)
        buttons.addWidget(self.btn_sample)
        buttons.addStretch()
        words.addLayout(buttons)
        drop_row = QHBoxLayout(drop)
        drop_row.setContentsMargins(20, 18, 20, 18)
        drop_row.setSpacing(20)
        drop_row.addWidget(MembraneDrop())
        drop_row.addLayout(words, 1)
        return drop

    def _build_legend(self) -> QGridLayout:
        """The four stages in a 2 × 2 grid, pictured on the sample blot; the pictures take the spare room."""
        legend = QGridLayout()
        legend.setHorizontalSpacing(18)
        legend.setVerticalSpacing(14)
        self.legend_pictures: list[StagePicture] = []
        for g, name in enumerate(GROUPS):
            picture = StagePicture()
            self.legend_pictures.append(picture)
            heading = QLabel(f"{g + 1} · {name}")
            theme_manager.apply_style(
                heading, "color: {FG_PRIMARY}; font-weight: 600; font-size: 14px;"
            )
            line = QLabel(STAGE_LINES[g])
            line.setWordWrap(True)
            theme_manager.apply_style(line, "color: {FG_SECONDARY};")
            steps = caption("  ·  ".join(s.name for s in steps_in(g)))
            cell = QVBoxLayout()
            cell.setSpacing(4)
            cell.addWidget(picture, 1)
            cell.addSpacing(4)
            cell.addWidget(heading)
            cell.addWidget(line)
            cell.addWidget(steps)
            legend.addLayout(cell, g // 2, g % 2)
        for i in range(2):
            legend.setColumnStretch(i, 1)
            legend.setRowStretch(i, 1)
        return legend

    def _build_side(self) -> QVBoxLayout:
        """Recent blots, the sample and the tips."""
        self.recent_heading = _heading("Continue where you left off")
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(8)
        self.sample_card = ImageCard(
            "The sample blot",
            "A made-up western with its Ponceau stain: a ladder, control and LPS in triplicate, "
            "p-AKT and GAPDH. Every step works on it.",
            "Open ▸",
        )
        self.sample_card.clicked.connect(self.sample_requested)
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(self.recent_heading)
        column.addLayout(self.recent_box)
        column.addSpacing(6)
        column.addWidget(_heading("New to Gel & Blot?"))
        column.addWidget(self.sample_card)
        column.addSpacing(6)
        column.addWidget(_heading("For numbers you can trust"))
        column.addWidget(_tips())
        column.addSpacing(6)
        column.addWidget(_heading("What you take away"))
        column.addWidget(_tips(OUTPUTS, numbered=False))
        column.addStretch()
        return column

    # ── Recent images ────────────────────────────────────────────────────

    def refresh(self) -> None:
        for card in self.recent_cards:
            card.deleteLater()
        self.recent_cards = []
        paths = recent_images()[:RECENT_SHOWN]
        self.recent_heading.setVisible(bool(paths))
        for path in paths:
            card = ImageCard(Path(path).name, f"in {Path(path).parent.name}", "Open ▸")
            card.setToolTip(path)
            card.clicked.connect(lambda p=path: self.path_chosen.emit(p))
            self.recent_box.addWidget(card)
            self.recent_cards.append(card)
        self._drawn = False
        if self.isVisible():
            QTimer.singleShot(0, self._draw_pictures)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._drawn:
            QTimer.singleShot(0, self._draw_pictures)

    def _draw_pictures(self) -> None:
        """The legend's stages on the sample blot, and each recent image's preview."""
        if self._drawn:
            return
        self._drawn = True
        session = BlotSession()
        session.open_image(
            write_sample(Path(tempfile.gettempdir()) / "karcytics_gel_blot"),
            LoadingPlan.from_rows(sample_plan_rows()),
        )
        shown = shown_image(session)
        for g, picture in enumerate(self.legend_pictures):
            bars = {lane: 1.0 + (lane % 2) for lane in range(1, 7)}
            picture.set_picture(thumbnail(shown, session.membrane, g, bars, _STAGE_PICTURE))
        self.sample_card.set_picture(thumbnail(shown, session.membrane, 0))
        for card in self.recent_cards:
            card.set_picture(image_preview(card.toolTip()))

    # ── Dropping a file anywhere ─────────────────────────────────────────

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.path_chosen.emit(paths[0])
