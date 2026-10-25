"""Preparing the other image as the blot is prepared: turn, straighten, crop, contrast, colour.

The first step of lining a photo up. A phone photo of a Ponceau stain is
usually turned, a little tilted, and mostly bench: turning it to match,
levelling it and cropping to the membrane make the lanes easy to box.
None of it changes a measurement: the crop only frames the view, and the
contrast only changes how the photo looks.
"""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import BioComboBox, BioDoubleSpinBox, BioToggleButton, repopulate_combo
from karcytics_sdk.plugin.timing import Debouncer
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSlider, QVBoxLayout, QWidget

from ....analysis.model.image import DisplayRange
from ....analysis.session import BlotSession
from ..line_up import LineUp
from ..widgets import button, caption, row
from .controls import SETTLE_MS

_ANGLE_STEPS = 20  # slider steps per degree
_ANGLE_RANGE = 15.0
_CONTRAST_STEPS = 1000
#: The colours a photo can be read in (a colour photo's channels, by index).
CHANNELS = (("Automatic", "auto"), ("Red", "0"), ("Green", "1"), ("Blue", "2"))


class PhotoPrep(QWidget):
    """Turn, straighten, crop, contrast and colour of the image being lined up."""

    cropping_changed = Signal(bool)  # dragging on the photo now draws its crop

    def __init__(
        self,
        session: BlotSession,
        line_up: LineUp,
        preview: Callable[[float], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session, self.line_up, self._preview = session, line_up, preview
        self.syncing = False
        self._turn = Debouncer(self._turn_now)
        self._contrast = Debouncer(self._contrast_now)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        layout.addWidget(caption("Turn"))
        layout.addWidget(
            row(
                button("⟲ 90°", "Turn the photo a quarter anticlockwise", lambda: line_up.turn(1)),
                button("⟳ 90°", "Turn the photo a quarter clockwise", lambda: line_up.turn(-1)),
            )
        )
        layout.addWidget(
            row(button("⇋ Mirror", "Mirror the photo left to right", lambda: line_up.turn(0, True)))
        )

        layout.addWidget(caption("Straighten: until its lanes run straight up and down"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(-_ANGLE_RANGE * _ANGLE_STEPS), int(_ANGLE_RANGE * _ANGLE_STEPS))
        self.slider.setAccessibleName("Straighten the photo")
        self.angle = BioDoubleSpinBox()
        self.angle.setRange(-_ANGLE_RANGE, _ANGLE_RANGE)
        self.angle.setDecimals(2)
        self.angle.setSingleStep(0.25)
        self.angle.setSuffix("°")
        self.slider.valueChanged.connect(lambda v: self._angle_moved(v / _ANGLE_STEPS))
        self.angle.valueChanged.connect(self._angle_moved)
        self.slider.setMinimumWidth(60)
        self.angle.setMaximumWidth(90)
        layout.addWidget(self.slider)
        layout.addWidget(
            row(self.angle, button("Auto", "Find the tilt from the photo's bands", self._auto))
        )

        layout.addWidget(caption("Crop: frame the membrane, so the photo shows it large"))
        self.crop = BioToggleButton("Drag a frame on the photo")
        self.crop.setToolTip("Drag on the photo around the membrane; the view zooms to it")
        self.crop.toggled.connect(
            lambda on: None if self.syncing else self.cropping_changed.emit(on)
        )
        layout.addWidget(row(self.crop))
        layout.addWidget(row(button("Whole photo", "Show the whole photo again", self._uncrop)))

        layout.addWidget(caption("Contrast: only how it looks, never a number"))
        self.low, self.high = QSlider(Qt.Orientation.Horizontal), QSlider(Qt.Orientation.Horizontal)
        for slider, name in ((self.low, "Photo black point"), (self.high, "Photo white point")):
            slider.setRange(0, _CONTRAST_STEPS)
            slider.setAccessibleName(name)
            slider.setToolTip(name)
            slider.valueChanged.connect(
                lambda _v: None if self.syncing else self._contrast.trigger(SETTLE_MS)
            )
            layout.addWidget(slider)

        self.colour_label = caption("Colour: the one the stain shows in (green for Ponceau)")
        layout.addWidget(self.colour_label)
        self.channel = BioComboBox()
        self.channel.setAccessibleName("Photo colour channel")
        repopulate_combo(self.channel, list(CHANNELS))
        self.channel.currentIndexChanged.connect(self._read_in_channel)
        layout.addWidget(self.channel)

    # ── Acting ───────────────────────────────────────────────────────────

    def _index(self) -> int:
        return self.line_up.index

    def _entry_angle(self) -> float:
        m, i = self.session.membrane, self._index()
        return m.images[i].orientation.angle if 0 <= i < len(m.images) else 0.0

    def _angle_moved(self, degrees: float) -> None:
        if self.syncing:
            return
        self.syncing = True
        try:  # keep the slider and the box together
            self.slider.setValue(round(degrees * _ANGLE_STEPS))
            self.angle.setValue(degrees)
        finally:
            self.syncing = False
        self._preview(degrees - self._entry_angle())
        self._turn.trigger(SETTLE_MS)

    def _turn_now(self) -> None:
        if self._index() >= 0:
            self.session.other_images.straighten(self._index(), self.angle.value())

    def _auto(self) -> None:
        if self._index() >= 0:
            self.session.other_images.auto_straighten(self._index())

    def _uncrop(self) -> None:
        if self._index() >= 0:
            self.session.other_images.crop(self._index(), None)
        self.crop.setChecked(False)

    def _contrast_now(self) -> None:
        low, high = self.low.value() / _CONTRAST_STEPS, self.high.value() / _CONTRAST_STEPS
        if self._index() >= 0:
            self.session.other_images.set_display(
                self._index(), DisplayRange(low, max(high, low + 0.01))
            )

    def _read_in_channel(self) -> None:
        if not self.syncing and self._index() >= 0 and self.channel.currentData() is not None:
            self.session.other_images.set_channel(self._index(), str(self.channel.currentData()))

    def cropped(self) -> None:
        """A crop was drawn: stop cropping (the next drag on the photo is the lanes box)."""
        self.crop.setChecked(False)

    # ── Showing ──────────────────────────────────────────────────────────

    def sync(self) -> None:
        m, i = self.session.membrane, self._index()
        if not 0 <= i < len(m.images):
            return
        entry = m.images[i]
        image = self.session.derive.image_at(m, i)
        self.syncing = True
        try:
            self.angle.setValue(entry.orientation.angle)
            self.slider.setValue(round(entry.orientation.angle * _ANGLE_STEPS))
            self.low.setValue(round(entry.display.low * _CONTRAST_STEPS))
            self.high.setValue(round(entry.display.high * _CONTRAST_STEPS))
            colour = image is not None and image.is_colour
            self.channel.setVisible(colour)
            self.colour_label.setVisible(colour)
            at = self.channel.findData(entry.channel)
            self.channel.setCurrentIndex(max(at, 0))
        finally:
            self.syncing = False
