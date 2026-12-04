"""SubjectBar: above the image on Check image, Straighten and Crop.

On the left, which image is being prepared: a Ponceau photo is prepared
exactly as the blot is, one image at a time, and these buttons ("Blot ·
MICB.png", "Ponceau stain photo · …") switch between them (only when the
membrane has another image to prepare). On the right, quarter turns and
mirroring of the shown image, where you see that it's sideways.
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioCaptionLabel, BioToggleButton
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QWidget

from ....analysis.image_commands import ImageCommands
from ....analysis.model.placement import PlaceMethod
from ....analysis.session import BlotSession
from ..widgets import clear_layout, small_button
from .selection import Selection


def to_prepare(session: BlotSession) -> list[int]:
    """The images prepared one by one: the blot, then each one not framed like it."""
    m = session.membrane
    others = [
        i
        for i in m.others()
        if (placement := m.images[i].placement) is None or placement.method != PlaceMethod.FRAMING
    ]
    return [m.active, *others] if m.image is not None else []


class SubjectBar(QWidget):
    def __init__(
        self, session: BlotSession, selection: Selection, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session, self.selection = session, selection
        bar = QHBoxLayout(self)
        bar.setContentsMargins(12, 6, 12, 6)
        bar.setSpacing(6)
        self.row = QHBoxLayout()
        self.row.setSpacing(6)
        bar.addLayout(self.row)
        bar.addStretch()
        bar.addWidget(BioCaptionLabel("Turn"))
        for text, tip, run in (
            ("↺ 90°", "Turn a quarter anticlockwise", lambda: self._image().turn(1, level=True)),
            ("↻ 90°", "Turn a quarter clockwise", lambda: self._image().turn(3, level=True)),
            ("⇆", "Mirror left to right", lambda: self._image().flip(True)),
            ("⇅", "Mirror top to bottom", lambda: self._image().flip(False)),
        ):
            turn = small_button(text, tip, run)
            turn.setAccessibleName(tip)
            bar.addWidget(turn)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._shown: tuple = ()

    def _chosen(self) -> int:
        m, chosen = self.session.membrane, self.selection.subject
        return chosen if chosen is not None and 0 <= chosen < len(m.images) else m.active

    def _image(self) -> ImageCommands:
        return self.session.other_images.prepare(self._chosen())

    def refresh(self) -> None:
        m, assay = self.session.membrane, self.session.assay
        images = to_prepare(self.session)
        chosen = self.selection.subject if self.selection.subject in images else m.active
        key = (tuple(m.images[i].path for i in images), assay.id, chosen)
        if key == self._shown:
            return
        self._shown = key
        clear_layout(self.row)
        for button in self.group.buttons():
            self.group.removeButton(button)
        if len(images) < 2:  # noqa: PLR2004 - only the blot: nothing to switch between
            return
        self.row.addWidget(BioCaptionLabel("Preparing:"))
        for index in images:
            entry = m.images[index]
            kind = assay.slots[0].name if index == m.active else assay.image_name(entry.role)
            button = BioToggleButton(f"{kind} · {entry.title}")
            button.setToolTip(f"Show the {kind.lower()} here, to check, straighten and crop it")
            button.setChecked(index == chosen)
            button.clicked.connect(
                lambda _on=False, i=index: self.selection.prepare(None if i == m.active else i)
            )
            self.group.addButton(button)
            self.row.addWidget(button)
