"""SubjectBar: which image Check image, Crop and Straighten work on, above the image.

A Ponceau photo is prepared exactly as the blot is, one image at a time;
this row of buttons ("Blot · MICB.png", "Ponceau stain photo · …") says
which one is shown and switches between them. It shows only when the
membrane has another image to prepare.
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioCaptionLabel, BioToggleButton
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QWidget

from ....analysis.model.placement import PlaceMethod
from ....analysis.session import BlotSession
from ..widgets import clear_layout
from .selection import Selection


def to_prepare(session: BlotSession) -> list[int]:
    """The images prepared one by one: the blot, then each one not framed like it."""
    m = session.membrane
    others = [
        i
        for i in m.others()
        if m.images[i].placement is None or m.images[i].placement.method != PlaceMethod.FRAMING
    ]
    return [m.active, *others] if m.image is not None else []


class SubjectBar(QWidget):
    def __init__(
        self, session: BlotSession, selection: Selection, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session, self.selection = session, selection
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(12, 6, 12, 6)
        self.row.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._shown: tuple = ()

    def refresh(self) -> None:
        m, assay = self.session.membrane, self.session.assay
        images = to_prepare(self.session)
        chosen = self.selection.subject if self.selection.subject in images else m.active
        key = (tuple(m.images[i].path for i in images), assay.id, chosen)
        self.setVisible(len(images) > 1)
        if key == self._shown:
            return
        self._shown = key
        clear_layout(self.row)
        for button in self.group.buttons():
            self.group.removeButton(button)
        self.row.addWidget(BioCaptionLabel("Preparing:"))
        for index in images:
            entry = m.images[index]
            kind = assay.slots[0].name if index == m.active else assay.image_name(entry.role)
            button = BioToggleButton(f"{kind} · {entry.title}")
            button.setToolTip(f"Show the {kind.lower()} here, to check, crop and straighten it")
            button.setChecked(index == chosen)
            button.clicked.connect(
                lambda _on=False, i=index: self.selection.prepare(None if i == m.active else i)
            )
            self.group.addButton(button)
            self.row.addWidget(button)
        self.row.addStretch()
