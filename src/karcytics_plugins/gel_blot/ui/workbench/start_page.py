"""The start page: pick what you're measuring, then bring its images.

Two pages in one scroll area: the picker ("What are you measuring?", with
the sample and recent blots) and the chosen assay's images page (a slot per
image, then the stages ahead). A file dropped on the picker starts the
assay used last with that file as its first image. Pictures are drawn
after the page shows, so opening Gel & Blot stays quick.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from karcytics_sdk.plugin import BioScrollArea
from karcytics_sdk.plugin.dialogs import get_image_path
from karcytics_sdk.plugin.io import PluginConfig
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ...analysis import assays
from ...analysis.model.plan import LoadingPlan
from ...analysis.session import BlotSession
from ...analysis.synthetic import sample_plan_rows, write_sample
from .display import shown_image
from .journey import thumbnail
from .start_parts import (
    RECENT_ASSAYS_KEY,
    image_preview,
    last_assay,
    recent_images,
    remember_recent,
)
from .start_picker import PickerPage
from .start_setup import SetupPage

__all__ = ["StartPage", "remember_recent"]

RECENT_SHOWN = 4
_MAX_WIDTH = 1560
_STAGE_PICTURE = (520, 340)  # drawn this big, shown scaled to the room there is


class StartPage(QWidget):
    start_requested = Signal(str, object)  # assay id, [path per slot or None]
    sample_requested = Signal(str)  # assay id
    path_chosen = Signal(str)  # a recent image, opened as it was measured last
    resume_requested = Signal()  # back to the blot that is open

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._drawn = False
        self.picker = PickerPage()
        self.setup = SetupPage()
        self.pages = QStackedWidget()
        self.pages.addWidget(self.picker)
        self.pages.addWidget(self.setup)
        self.btn_sample = self.picker.btn_sample
        self.legend_pictures = self.setup.legend_pictures
        self.picker.assay_chosen.connect(self.choose_assay)
        self.picker.sample_requested.connect(lambda: self.sample_requested.emit(assays.DEFAULT.id))
        self.picker.recent_chosen.connect(self.path_chosen)
        self.picker.resume_requested.connect(self.resume_requested)
        self.setup.back_requested.connect(self.show_picker)
        self.setup.choose_requested.connect(self._choose)
        self.setup.start_requested.connect(self.start_requested)
        self.setup.sample_requested.connect(self.sample_requested)

        self.pages.setMaximumWidth(_MAX_WIDTH)
        self.pages.setMinimumHeight(560)
        holder = QWidget()
        centred = QHBoxLayout(holder)  # the page takes the width up to its cap, then centres
        centred.setContentsMargins(0, 0, 0, 0)
        centred.addStretch(0)
        centred.addWidget(self.pages, 1)
        centred.addStretch(0)
        scroll = BioScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.choose_assay(last_assay() or assays.DEFAULT.id)
        self.show_picker()
        self.refresh()

    # ── The two pages ────────────────────────────────────────────────────

    def show_picker(self) -> None:
        self.pages.setCurrentWidget(self.picker)

    def choose_assay(self, assay_id: str) -> None:
        """Open `assay_id`'s images page, with no image chosen yet."""
        self.setup.set_assay(assays.get(assay_id))
        self.pages.setCurrentWidget(self.setup)

    def _choose(self, index: int) -> None:
        assay = self.setup.assay
        if assay is None or not 0 <= index < len(assay.slots):
            return
        path = get_image_path(self, f"Choose the {assay.slots[index].in_text}")
        if path:
            self.setup.set_path(index, path)

    # ── Recent images and pictures ───────────────────────────────────────

    def refresh(self) -> None:
        measured_as = dict(PluginConfig("gel_blot").get(RECENT_ASSAYS_KEY, {}) or {})
        self.picker.show_recent(recent_images()[:RECENT_SHOWN], measured_as)
        self.picker.mark_last(last_assay())
        self._drawn = False
        if self.isVisible():
            QTimer.singleShot(0, self._draw_pictures)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._drawn:
            QTimer.singleShot(0, self._draw_pictures)

    def _draw_pictures(self) -> None:
        """The stages on the sample blot, and each recent image's preview."""
        if self._drawn:
            return
        self._drawn = True
        session = BlotSession()
        session.open_image(
            write_sample(Path(tempfile.gettempdir()) / "karcytics_gel_blot"),
            LoadingPlan.from_rows(sample_plan_rows()),
        )
        shown = shown_image(session)
        bars = {lane: 1.0 + (lane % 2) for lane in range(1, 7)}
        for g, picture in enumerate(self.legend_pictures):
            picture.set_picture(thumbnail(shown, session.membrane, g, bars, _STAGE_PICTURE))
        self.picker.sample_card.set_picture(thumbnail(shown, session.membrane, 0))
        for card in self.picker.recent_cards:
            card.set_picture(image_preview(card.toolTip()))

    # ── Dropping a file on the picker ────────────────────────────────────

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        if self.pages.currentWidget() is self.picker:
            self.choose_assay(last_assay() or assays.DEFAULT.id)
        self.setup.set_path(0, paths[0])
