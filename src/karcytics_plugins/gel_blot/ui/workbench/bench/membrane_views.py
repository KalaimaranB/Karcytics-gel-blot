"""The membrane's images: the list on Check image, and the Line up pane.

The list shows every image of the membrane (the measured one first) with
a thumbnail, what it is in this assay ("Blot", "Ponceau stain photo"),
exposure, saturation and whether it is lined up, and edits them through
``session.other_images``. An image the assay asks for but that isn't there
yet shows as an empty row with its own Add button. The Line up pane shows
the other image beside the blot for clicking landmarks, and how well the
placement fits.
"""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import BioCaptionLabel, BioComboBox, BioDoubleSpinBox, repopulate_combo
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from ....analysis.assays import ImageSlot
from ....analysis.model.geometry import Rect
from ....analysis.model.image import ImageEntry, ImageRole
from ....analysis.model.placement import PlaceMethod
from ....analysis.session import BlotSession
from ..display import fitted_pixmap, other_image, shown_image
from ..line_up import LineUp, Mode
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
        fit = f" · ±{p.residual:.1f} px" if len(p.pairs) > 2 else ""
        return f"lined up · {len(p.pairs)} pairs{fit}"
    if p.box is not None:
        return "lined up · outlined on the photo"
    return "lined up · same framing"


class ImageRow(Card):
    """One image: thumbnail, what it is in this assay, its file, exposure, and a line about it."""

    def __init__(
        self,
        session: BlotSession,
        index: int,
        line_up: Callable[[int], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, margins=8)
        self.session, self.index = session, index
        m = session.membrane
        entry = m.images[index]
        measured = index == m.active
        assay = session.assay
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
        kind = assay.slots[0].name if measured else assay.image_name(entry.role)
        title = QLabel(f"{kind}  ·  <span style='font-weight: 400;'>{entry.title}</span>")
        theme_manager.apply_style(title, "color: {FG_PRIMARY}; font-weight: 600;")
        grid.addWidget(title, 0, 1, 1, 2)
        self.role = BioComboBox()
        self.role.setAccessibleName("What this image is for")
        repopulate_combo(
            self.role, [(r.label, r.value) for r in ImageRole], restore_data=entry.role.value
        )
        self.role.setEnabled(not measured)
        self.role.setVisible(not measured and assay.slot_for(entry.role) is None)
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
        line = (
            "measured: the lanes and bands are read from it"
            if measured
            else f"used for loading only · {placement_words(entry)}"
        )
        self.note = BioCaptionLabel(f"{line} · {saturated:.2f}% saturated")
        self.note.setWordWrap(True)
        grid.addWidget(self.note, 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        self.layout_.addLayout(grid)
        if not measured:
            remove = button("Remove", "Take this image off the membrane", self._remove)
            grid.addWidget(remove, 0, 3)
            if entry.placement is None and line_up is not None:
                go = button("Line up →", "Line this image up with the blot", lambda: line_up(index))
                grid.addWidget(go, 1, 3)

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


class MissingRow(Card):
    """An image the assay asks for that isn't there yet: what it is, and a button to add it."""

    def __init__(
        self, slot: ImageSlot, add: Callable[[ImageRole], None], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent, margins=8)
        title = QLabel(f"{slot.name}  ·  <span style='font-weight: 400;'>not added yet</span>")
        theme_manager.apply_style(title, "color: {ACCENT_WARNING}; font-weight: 600;")
        what = BioCaptionLabel(slot.what)
        what.setWordWrap(True)
        self.add = button(f"Add the {slot.in_text}…", slot.what, lambda: add(slot.role))
        self.layout_.addWidget(title)
        self.layout_.addWidget(what)
        self.layout_.addWidget(self.add)


class ImageList(QWidget):
    """Every image of the membrane, the ones the assay still asks for, and an Add button."""

    line_up_requested = Signal(int)  # an image's index

    def __init__(
        self,
        session: BlotSession,
        add: Callable[..., None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self._add = add
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.header = PaneHeader("Images of this membrane", "")
        layout.addWidget(self.header)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(6)
        layout.addLayout(self.rows)
        self.add = button("Add another image…", "Add another image of this membrane", add)
        layout.addWidget(self.add)
        self._shown: tuple = ()

    def refresh(self) -> None:
        m, assay = self.session.membrane, self.session.assay
        key = (m.images, m.active, assay.id)
        if key == self._shown:
            return
        self._shown = key
        clear_layout(self.rows)
        order = [m.active, *m.others()] if m.image is not None else []
        for index in order:
            self.rows.addWidget(ImageRow(self.session, index, self.line_up_requested.emit))
        roles = {e.role for i, e in enumerate(m.images) if i != m.active}
        missing = [s for s in assay.slots[1:] if s.role not in roles]
        for slot in missing:
            self.rows.addWidget(MissingRow(slot, self._add))
        stain = assay.stain
        self.header.set_note(
            f"The blot is measured; the {stain.in_text} only says how much protein each lane holds."
            if stain is not None
            else "The blot is measured. Add a stain or a ladder photo if you have one.",
        )


class PlacePane(Pane):
    """The other image beside the blot: the box around its lanes (or its landmarks), and the fit.

    Pointing at either image marks the same spot on the other once it is lined up.
    """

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
        self.canvas.set_tool(Tool.CROP)
        self.canvas.setMinimumHeight(240)
        self.canvas.point_clicked.connect(line_up.click_image)
        self.canvas.rect_drawn.connect(self._boxed)
        self.canvas.hovered.connect(self._hovered)
        self.canvas.pointer_left.connect(self.pointer.clear)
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

    def _boxed(self, _tool: object, rect: Rect) -> None:
        """A drag on the photo: its crop while cropping, otherwise the box around the lanes."""
        box = (rect.x, rect.y, rect.width, rect.height)
        if self.line_up.cropping:
            self.line_up.crop(box)
        else:
            self.line_up.outline(box)

    def _hovered(self, x: float, y: float) -> None:
        """Point at the same spot on the blot (once the image is lined up)."""
        spot = self.line_up.to_blot(x, y)
        if spot is not None:
            self.pointer.point(*spot)

    def show_pointer(self) -> None:
        """The blot's pointed spot, on this image."""
        x, y = self.pointer.x, self.pointer.y
        spot = self.line_up.to_image(x, y) if x is not None and y is not None else None
        x, y = spot if spot is not None else (None, None)
        self.canvas.show_pointer(x, y, None)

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
        name = self.session.assay.image_name(entry.role)
        self.header.title.setText(f"{name}  ·  {entry.title}")
        outline = line_up.mode == Mode.OUTLINE
        self.header.set_note(
            "Lined itself up: same framing as the blot"
            if entry.placement is not None and entry.placement.method == PlaceMethod.FRAMING
            else "Drag a box around the same lanes as on the blot"
            if outline
            else "Click the same points as on the blot"
        )
        self.canvas.set_tool(Tool.CROP if outline else Tool.POINT)
        key = (index, entry.path, entry.channel, entry.orientation, entry.display)
        measured = self.session.derive.measured_at(m, index)
        if key != self._shown and measured is not None:
            shown = other_image(self.session, index)
            if shown is not None:
                self.canvas.show_image(shown, measured.saturated, keep_view=False)
            self._shown = key
        waiting = line_up.on_image is not None and line_up.on_blot is None
        self.canvas.show_points([] if outline else line_up.image_points(), pending=waiting)
        box = line_up.outlined_box() if outline else None
        self.canvas.show_target(box, "the same lanes" if box else "")
        self.canvas.show_regions(entry.crop, ())
        self.canvas.set_focus(entry.crop)
        self._show_fit(entry)

    def _show_fit(self, entry: ImageEntry) -> None:
        placement = entry.placement
        errors = placement.errors() if placement else []
        rows = [
            [str(i + 1), f"{p[0]:.0f}, {p[1]:.0f}", f"{p[2]:.0f}, {p[3]:.0f}",
             f"{errors[i]:.1f} px" if i < len(errors) else "–"]
            for i, p in enumerate(self.line_up.pairs)
        ]  # fmt: skip
        self.pairs.setVisible(bool(rows) and self.line_up.mode == Mode.POINTS)
        fill_table(self.pairs, rows, most=160)
        if placement is None:
            self.facts.set_facts([("Status", "not lined up: not used yet")])
            return
        facts = [("Status", placement_words(entry)), ("How", placement.method.label)]
        if placement.pairs:
            facts += [
                ("Turn", f"{placement.rotation + 0.0:+.2f}°"),
                ("Scale", f"{placement.scale:.3f}×"),
                ("Mirrored", "yes" if placement.mirrored else "no"),
            ]
        self.facts.set_facts(facts)
