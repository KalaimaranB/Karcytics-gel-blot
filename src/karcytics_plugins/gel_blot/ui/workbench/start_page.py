"""The start page: open a blot, try the sample, or pick up a recent image."""

from __future__ import annotations

from pathlib import Path

from karcytics_sdk.plugin import (
    BioCaptionLabel,
    BioListWidget,
    BioSectionLabel,
    HeaderLabel,
    PrimaryButton,
    SecondaryButton,
    SubtitleLabel,
)
from karcytics_sdk.plugin.io import PluginConfig
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidgetItem, QVBoxLayout, QWidget

RECENT_KEY = "recent_images"
RECENT_LIMIT = 8


def remember_recent(path: str) -> None:
    """Put `path` at the top of the recent images (kept per user)."""
    config = PluginConfig("gel_blot")
    recent = [p for p in (config.get(RECENT_KEY, []) or []) if p != path]
    config.set(RECENT_KEY, [path, *recent][:RECENT_LIMIT])
    config.save()


def recent_images() -> list[str]:
    return [p for p in (PluginConfig("gel_blot").get(RECENT_KEY, []) or []) if Path(p).is_file()]


class StartPage(QWidget):
    open_requested = Signal()
    sample_requested = Signal()
    path_chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QHBoxLayout(self)
        column = QVBoxLayout()
        column.setSpacing(12)
        outer.addStretch()
        outer.addLayout(column, 2)
        outer.addStretch()
        column.addStretch()
        column.addWidget(HeaderLabel("Gel & Blot"))
        column.addWidget(
            SubtitleLabel(
                "Measure bands on western blots, gels and stained membranes, lane by lane."
            )
        )
        buttons = QHBoxLayout()
        self.btn_open = PrimaryButton("Open a blot image…")
        self.btn_open.clicked.connect(self.open_requested)
        self.btn_sample = SecondaryButton("Try the sample blot")
        self.btn_sample.setToolTip(
            "A made-up blot with a ladder, a target and GAPDH, ± treatment in triplicate."
        )
        self.btn_sample.clicked.connect(self.sample_requested)
        buttons.addWidget(self.btn_open)
        buttons.addWidget(self.btn_sample)
        buttons.addStretch()
        column.addLayout(buttons)
        column.addWidget(
            BioCaptionLabel(
                "You can also drop an image anywhere on this page. Lanes and bands are found for you; "
                "you then check and correct them, step by step along the top."
            )
        )
        column.addWidget(BioSectionLabel("Recent images"))
        self.recent = BioListWidget()
        self.recent.setMaximumHeight(200)
        self.recent.itemActivated.connect(
            lambda item: self.path_chosen.emit(item.data(Qt.ItemDataRole.UserRole))
        )
        column.addWidget(self.recent)
        column.addStretch()
        self.setAcceptDrops(True)
        self.refresh()

    def refresh(self) -> None:
        self.recent.clear()
        for path in recent_images():
            item = QListWidgetItem(Path(path).name)
            item.setToolTip(path)
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.recent.addItem(item)
        if not self.recent.count():
            self.recent.addItem(QListWidgetItem("Images you open will be listed here."))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.path_chosen.emit(paths[0])
