"""The membrane's images: the list on Check image, and the Line up pane.

The list shows every image of the membrane (the measured one first) with
a thumbnail, its role, exposure, saturation and whether it is lined up,
and edits them through ``session.other_images``. The Line up pane shows
the other image beside the blot for clicking landmarks, and how well the
placement fits.
"""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import BioCaptionLabel, BioComboBox, BioDoubleSpinBox, repopulate_combo
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from ....analysis.model.image import ImageEntry, ImageRole
from ....analysis.session import BlotSession
from ..display import fitted_pixmap, other_image, shown_image
from ..line_up import LineUp
from ..widgets import (
    Card,
    Facts,
    PaneHeader,
    Placeholder,
    button,
    clear_layout,
    fill_table,
    make_table,
)
from .blot_canvas import BlotCanvas, Tool
from .panes import Pane
from .selection import Selection

THUMB_W, THUMB_H = 64, 48


def placement_words(entry: ImageEntry) -> str:
    """How an image sits on the blot, in a few words."""
    p = entry.placement
    if p is None:
        return "not lined up"
    if p.pairs:
        return f"lined up · {len(p.pairs)} pairs · ±{p.residual:.1f} px"
    return "lined up · same framing"


class ImageRow(Card):
    """One image: thumbnail, name, what it is for, exposure, and a line about it."""

    def __init__(self, session: BlotSession, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent, margins=8)
        self.session, self.index = session, index
        m = session.membrane
        entry = m.images[index]
        measured = index == m.active
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        self.thumb = QLabel()
        self.thumb.setFixedSize(THUMB_W, THUMB_H)
        shown = shown_image(session) if measured else other_image(session, index)
        if shown is not None:
            self.thumb.setPixmap(fitted_pixmap(shown, THUMB_W, THUMB_H))
        grid.addWidget(self.thumb, 0, 0, 3, 1)
        title = QLabel(entry.title)
        theme_manager.apply_style(title, "color: {FG_PRIMARY}; font-weight: 600;")
        grid.addWidget(title, 0, 1, 1, 2)
        self.role = BioComboBox()
        self.role.setAccessibleName("What this image is for")
        repopulate_combo(
            self.role, [(r.label, r.value) for r in ImageRole], restore_data=entry.role.value
        )
        self.role.setEnabled(not measured)
        self.role.currentIndexChanged.connect(self._set_role)
        self.exposure = BioDoubleSpinBox()
        self.exposure.setAccessibleName("Exposure time")
        self.exposure.setRange(0.0, 3600.0)
        self.exposure.setDecimals(2)
        self.exposure.setSuffix(" s")
        self.exposure.setSpecialValueText("exposure?")
        self.exposure.setValue(entry.exposure_s or 0.0)
        self.exposure.editingFinished.connect(self._set_exposure)
        grid.addWidget(self.role, 1, 1)
        grid.addWidget(self.exposure, 1, 2)
        saturated = self._saturated()
        line = "measured · the lanes are drawn on it" if measured else placement_words(entry)
        self.note = BioCaptionLabel(f"{line} · {saturated:.2f}% saturated")
        grid.addWidget(self.note, 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        self.layout_.addLayout(grid)
        if not measured:
            remove = button("Remove", "Take this image off the membrane", self._remove)
            grid.addWidget(remove, 0, 3)

    def _saturated(self) -> float:
        measured = self.session.derive.measured_at(self.session.membrane, self.index)
        return 100 * float(measured.saturated.mean()) if measured is not None else 0.0

    def _set_role(self) -> None:
        self.session.other_images.set_role(self.index, ImageRole(self.role.currentData()))

    def _set_exposure(self) -> None:
        value = self.exposure.value()
        self.session.other_images.set_exposure(self.index, value or None)

    def _remove(self) -> None:
        self.session.other_images.remove(self.index)


class ImageList(QWidget):
    """Every image of the membrane, and the button that adds one."""

    def __init__(
        self, session: BlotSession, add: Callable[[], None], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(
            PaneHeader(
                "Images of this membrane",
                "Add a total-protein stain (Ponceau, Coomassie, stain-free) to normalise to "
                "whole lanes, or a photo of the ladder.",
            )
        )
        self.rows = QVBoxLayout()
        self.rows.setSpacing(6)
        layout.addLayout(self.rows)
        self.add = button("Add a stain or photo…", "Add another image of this membrane", add)
        layout.addWidget(self.add)
        self._shown: tuple = ()

    def refresh(self) -> None:
        m = self.session.membrane
        key = (m.images, m.active)
        if key == self._shown:
            return
        self._shown = key
        clear_layout(self.rows)
        order = [m.active, *m.others()] if m.image is not None else []
        for index in order:
            self.rows.addWidget(ImageRow(self.session, index))


class PlacePane(Pane):
    """The other image beside the blot, its landmarks, and how well it fits."""

    def __init__(
        self,
        session: BlotSession,
        selection: Selection,
        line_up: LineUp,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(session, selection, parent)
        self.line_up = line_up
        self.header = PaneHeader("The other image", "click the same points as on the blot")
        self.body.addWidget(self.header)
        self.picker = BioComboBox()
        self.picker.setAccessibleName("Image to line up")
        self.picker.currentIndexChanged.connect(self._picked)
        self.body.addWidget(self.picker)
        self.canvas = BlotCanvas()
        self.canvas.set_tool(Tool.POINT)
        self.canvas.setMinimumHeight(240)
        self.canvas.point_clicked.connect(line_up.click_image)
        self.body.addWidget(self.canvas, 1)
        self.empty = Placeholder(
            "Only one image",
            "Add a total-protein stain or a ladder photo in Check image, then line it up here.",
        )
        self.body.addWidget(self.empty, 1)
        self.pairs = make_table(["Pair", "Image (x, y)", "Blot (x, y)", "Off by"])
        self.body.addWidget(self.pairs)
        self.facts = Facts()
        self.body.addWidget(self.facts)
        self._shown: tuple = ()

    def _picked(self) -> None:
        index = self.picker.currentData()
        if index is not None and index != self.line_up.index:
            self.line_up.choose(int(index))

    def refresh(self) -> None:
        m, line_up = self.session.membrane, self.line_up
        others = m.others()
        self.canvas.setVisible(bool(others))
        self.empty.setVisible(not others)
        self.picker.setVisible(len(others) > 1)
        self.picker.blockSignals(True)
        titles = [(m.images[i].title, i) for i in others]
        repopulate_combo(self.picker, titles, restore_data=line_up.index)
        self.picker.blockSignals(False)
        index = line_up.index
        if index < 0:
            self.pairs.setVisible(False)
            self.facts.set_facts([])
            return
        entry = m.images[index]
        key = (index, entry.path, entry.channel, entry.orientation)
        measured = self.session.derive.measured_at(m, index)
        if key != self._shown and measured is not None:
            shown = other_image(self.session, index)
            if shown is not None:
                self.canvas.show_image(shown, measured.saturated, keep_view=False)
            self._shown = key
        waiting = line_up.on_image is not None and line_up.on_blot is None
        self.canvas.show_points(line_up.image_points(), pending=waiting)
        self._show_fit(entry)

    def _show_fit(self, entry: ImageEntry) -> None:
        placement = entry.placement
        errors = placement.errors() if placement else []
        rows = [
            [str(i + 1), f"{p[0]:.0f}, {p[1]:.0f}", f"{p[2]:.0f}, {p[3]:.0f}",
             f"{errors[i]:.1f} px" if i < len(errors) else "–"]
            for i, p in enumerate(self.line_up.pairs)
        ]  # fmt: skip
        self.pairs.setVisible(bool(rows))
        fill_table(self.pairs, rows, most=160)
        if placement is None:
            self.facts.set_facts([("Status", "not lined up: not used yet")])
            return
        facts = [("Status", placement_words(entry)), ("Method", placement.method.label)]
        if placement.pairs:
            facts += [
                ("Turn", f"{placement.rotation + 0.0:+.2f}°"),
                ("Scale", f"{placement.scale:.3f}×"),
                ("Mirrored", "yes" if placement.mirrored else "no"),
            ]
        dx, dy = placement.shift
        facts.append(("Shift", f"{dx:+.1f}, {dy:+.1f} px"))
        self.facts.set_facts(facts)
