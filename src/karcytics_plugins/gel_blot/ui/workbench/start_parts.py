"""Pieces the start pages share: cards, headings, tip lists, stage pictures, recent images."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from karcytics_sdk.plugin import ModuleCard
from karcytics_sdk.plugin.io import PluginConfig
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...analysis.model.image import BlotImage
from .display import pixmap
from .widgets import caption

RECENT_KEY = "recent_images"
RECENT_ASSAYS_KEY = "recent_assays"  # {path: assay id}: what each recent image was measured as
LAST_ASSAY_KEY = "last_assay"
RECENT_LIMIT = 8
_THUMB_ROWS = 120
_STAGE_HEIGHTS = (130, 520)  # a stage picture's least and most height on screen


def remember_recent(path: str, assay_id: str = "") -> None:
    """Put `path` at the top of the recent images (kept per user), with what it was measured as."""
    config = PluginConfig("gel_blot")
    recent = [p for p in (config.get(RECENT_KEY, []) or []) if p != path]
    kept = [path, *recent][:RECENT_LIMIT]
    config.set(RECENT_KEY, kept)
    if assay_id:
        assays = dict(config.get(RECENT_ASSAYS_KEY, {}) or {})
        assays[path] = assay_id
        config.set(RECENT_ASSAYS_KEY, {p: a for p, a in assays.items() if p in kept})
        config.set(LAST_ASSAY_KEY, assay_id)
    config.save()


def recent_images() -> list[str]:
    return [p for p in (PluginConfig("gel_blot").get(RECENT_KEY, []) or []) if Path(p).is_file()]


def recent_assay(path: str) -> str:
    """What `path` was last measured as ("" when unknown)."""
    return str((PluginConfig("gel_blot").get(RECENT_ASSAYS_KEY, {}) or {}).get(path, ""))


def last_assay() -> str:
    return str(PluginConfig("gel_blot").get(LAST_ASSAY_KEY, "") or "")


def image_preview(path: str) -> QPixmap | None:
    """A small grey preview of an image file, or None if it can't be read."""
    try:
        image = BlotImage.from_file(path)
    except (OSError, ValueError):
        return None
    grey = image.grey()
    step = max(1, grey.shape[0] // _THUMB_ROWS)
    return pixmap(np.ascontiguousarray(grey[::step, ::step]))


def heading(text: str) -> QLabel:
    label = QLabel(text.upper())
    theme_manager.apply_style(
        label, "color: {FG_SECONDARY}; font-size: 10px; font-weight: 700; letter-spacing: 2px;"
    )
    return label


def tip_card(items: tuple[tuple[str, str], ...], numbered: bool = True) -> ModuleCard:
    """`items` (heading, text) in a card, numbered or ticked."""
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


class MembraneDrop(QWidget):
    """An empty membrane with dashed lanes and an arrow: drop the image here."""

    def __init__(self, size: tuple[int, int] = (170, 132), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(*size)
        self.tint = ""  # a colour for the lanes, as the stain would show them ("" for the accent)
        theme_manager.connect(self.update)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(Colors.BG_MEDIUM))
        accent = QColor(self.tint or Colors.ACCENT_PRIMARY)
        accent.setAlpha(140)
        painter.setPen(QPen(accent, 1.5, Qt.PenStyle.DashLine))
        lanes = 6
        gap = (self.width() - 22) / lanes
        for i in range(lanes):
            painter.drawRect(QRectF(11 + i * gap, 10, gap * 0.76, self.height() - 20))
        font = QFont(painter.font())
        font.setPixelSize(max(20, self.height() // 3))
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
