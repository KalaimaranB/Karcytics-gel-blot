"""Controls for the Prepare steps: check the image, straighten it, crop it, line up the others."""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import (
    BioComboBox,
    BioDoubleSpinBox,
    BioToggleButton,
    repopulate_combo,
)
from karcytics_sdk.plugin.timing import Debouncer
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSlider, QWidget

from ....analysis.model.image import DisplayRange
from ....analysis.session import BlotSession
from ..bench.blot_canvas import Tool
from ..widgets import button, row
from .controls import SETTLE_MS, StepControls, section

_ANGLE_STEPS = 20  # slider steps per degree
_ANGLE_RANGE = 15.0
_SLIDER_STEPS = 1000

# ── Prepare ──────────────────────────────────────────────────────────────


class ImageStepControls(StepControls):
    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            section("Channel", "For colour or multichannel files: which channel holds the signal.")
        )
        self.channel = BioComboBox()
        self.channel.currentIndexChanged.connect(self._set_channel)
        self.box.addWidget(self.channel)
        self.box.addWidget(
            section(
                "Display", "Only changes how the image looks on screen. Never changes a number."
            )
        )
        self.low, self.high = QSlider(Qt.Orientation.Horizontal), QSlider(Qt.Orientation.Horizontal)
        self._apply_display = Debouncer(self._display_now)
        for slider, name in ((self.low, "Black point"), (self.high, "White point")):
            slider.setRange(0, _SLIDER_STEPS)
            slider.setAccessibleName(name)
            slider.setToolTip(name)
            slider.valueChanged.connect(
                lambda _v: None if self.syncing else self._apply_display.trigger(SETTLE_MS)
            )
            self.box.addWidget(slider)
        self.box.addWidget(
            section(
                "Bands are",
                "Detected automatically. Switch it if the bands were read as background.",
            )
        )
        self.polarity = BioComboBox()
        self.polarity.addItem("Dark on a light membrane", True)
        self.polarity.addItem("Light on a dark membrane", False)
        self.polarity.currentIndexChanged.connect(
            lambda _i: (
                None if self.syncing else session.images.set_dark_bands(self.polarity.currentData())
            )
        )
        self.box.addWidget(self.polarity)

    def _set_channel(self) -> None:
        if not self.syncing and self.channel.currentData() is not None:
            self.session.images.set_channel(str(self.channel.currentData()))

    def _display_now(self) -> None:
        low, high = self.low.value() / _SLIDER_STEPS, self.high.value() / _SLIDER_STEPS
        self.session.images.set_display(DisplayRange(low, max(high, low + 0.01)))

    def sync(self) -> None:
        entry, image, measured = (
            self.session.membrane.image,
            self.session.blot_image(),
            self.session.measured(),
        )
        if entry is None or image is None or measured is None:
            return
        self.syncing = True
        try:
            names = [("Automatic", "auto")] + [
                (n, str(i)) for i, n in enumerate(image.channel_names)
            ]
            repopulate_combo(self.channel, names, restore_data=entry.channel)
            self.channel.setEnabled(len(names) > 2)
            self.low.setValue(round(entry.display.low * _SLIDER_STEPS))
            self.high.setValue(round(entry.display.high * _SLIDER_STEPS))
            self.polarity.setCurrentIndex(0 if measured.dark_bands else 1)
        finally:
            self.syncing = False


class StraightenControls(StepControls):
    """The angle as a slider and a number box; both turn the image as they move."""

    def __init__(
        self, session: BlotSession, preview: Callable[[float], None], parent: QWidget | None = None
    ) -> None:
        super().__init__(session, parent)
        self._preview = preview
        self._apply = Debouncer(self._apply_now)
        self.box.addWidget(
            section(
                "Turn",
                "Drag until the bands sit on the dashed guides, or type an angle. The arrow keys "
                "nudge it by a quarter of a degree. Auto finds the tilt from the bands.",
            )
        )
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(-_ANGLE_RANGE * _ANGLE_STEPS), int(_ANGLE_RANGE * _ANGLE_STEPS))
        self.slider.setAccessibleName("Straighten angle")
        self.angle = BioDoubleSpinBox()
        self.angle.setRange(-45.0, 45.0)
        self.angle.setDecimals(2)
        self.angle.setSingleStep(0.25)
        self.angle.setSuffix("°")
        self.angle.setKeyboardTracking(True)
        self.slider.valueChanged.connect(self._slider_moved)
        self.angle.valueChanged.connect(self._angle_changed)
        self.box.addWidget(row(self.slider, self.angle, stretch=False))
        images = session.images
        self.box.addWidget(
            button("Auto-straighten", "Find the tilt from the bands", images.auto_orient)
        )
        self.box.addWidget(
            row(
                button("⟲ 90°", "Turn a quarter anticlockwise", lambda: images.turn(1)),
                button("⟳ 90°", "Turn a quarter clockwise", lambda: images.turn(3)),
            )
        )
        self.box.addWidget(
            row(
                button("Flip ↔", "Mirror left to right", lambda: images.flip(True)),
                button("Flip ↕", "Mirror top to bottom", lambda: images.flip(False)),
            )
        )

    def _slider_moved(self, value: int) -> None:
        if self.syncing:
            return
        self.syncing = True
        try:
            self.angle.setValue(value / _ANGLE_STEPS)
        finally:
            self.syncing = False
        self._moved()

    def _angle_changed(self, value: float) -> None:
        if self.syncing:
            return
        self.syncing = True
        try:
            self.slider.setValue(round(value * _ANGLE_STEPS))
        finally:
            self.syncing = False
        self._moved()

    def _moved(self) -> None:
        self._preview(self.angle.value())
        self._apply.trigger(SETTLE_MS)

    def _apply_now(self) -> None:
        self.session.images.straighten(round(self.angle.value(), 2))

    def sync(self) -> None:
        entry = self.session.membrane.image
        if entry is None:
            return
        self.syncing = True
        try:
            self.angle.setValue(entry.orientation.angle)
            self.slider.setValue(round(entry.orientation.angle * _ANGLE_STEPS))
        finally:
            self.syncing = False


class CropControls(StepControls):
    tool_changed = Signal(object)  # Tool

    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            section("Frame", "Drag on the image to draw the frame around the membrane.")
        )
        self.draw = BioToggleButton("Draw the frame")
        self.exclude = BioToggleButton("Exclude a speck")
        self.exclude.setToolTip(
            "Drag over dust, a bubble or a blotch to leave it out of every measurement."
        )
        self.draw.toggled.connect(lambda on: self._tool(Tool.CROP, on))
        self.exclude.toggled.connect(lambda on: self._tool(Tool.EXCLUDE, on))
        self.box.addWidget(row(self.draw, self.exclude))
        self.box.addWidget(
            row(
                button(
                    "Whole image",
                    "Search the whole image for lanes",
                    lambda: session.images.crop(None),
                ),
                button(
                    "Clear exclusions", "Measure every pixel again", session.images.clear_exclusions
                ),
            )
        )

    def _tool(self, tool: Tool, on: bool) -> None:
        if self.syncing:
            return
        other = self.exclude if tool == Tool.CROP else self.draw
        self.syncing = True
        try:
            if on:
                other.setChecked(False)
        finally:
            self.syncing = False
        self.tool_changed.emit(tool if on else Tool.SELECT)

    def set_tool(self, tool: Tool) -> None:
        self.syncing = True
        try:
            self.draw.setChecked(tool == Tool.CROP)
            self.exclude.setChecked(tool == Tool.EXCLUDE)
        finally:
            self.syncing = False
