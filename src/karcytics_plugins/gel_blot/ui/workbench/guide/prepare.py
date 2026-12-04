"""Controls for the Prepare steps: check the image, straighten it, crop it, line up the others.

Check image, Straighten and Crop work on one image at a time, the blot or
a Ponceau photo (``Selection.subject``), so a photo is prepared exactly as
the blot is: ``PreparedControls.image`` is the chosen image's commands.
"""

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

from ....analysis.image_commands import ImageCommands
from ....analysis.model.image import DisplayRange, ImageEntry
from ....analysis.session import BlotSession
from ..bench.blot_canvas import Tool
from ..widgets import button, caption, row
from .controls import SETTLE_MS, StepControls, section
from .range_slider import RangeSlider

_ANGLE_STEPS = 20  # slider steps per degree
_ANGLE_RANGE = 15.0

#: Which image the Prepare steps work on: its index, or None for the blot.
Subject = Callable[[], "int | None"]

# ── Prepare ──────────────────────────────────────────────────────────────


class PreparedControls(StepControls):
    """Controls that act on the image being prepared (the blot, or a photo of the membrane)."""

    def __init__(self, session: BlotSession, subject: Subject, parent: QWidget | None = None):
        super().__init__(session, parent)
        self._subject = subject

    @property
    def index(self) -> int:
        chosen = self._subject()
        m = self.session.membrane
        return chosen if chosen is not None and 0 <= chosen < len(m.images) else m.active

    @property
    def image(self) -> ImageCommands:
        return self.session.other_images.prepare(self.index)

    def entry(self) -> ImageEntry | None:
        m, i = self.session.membrane, self.index
        return m.images[i] if 0 <= i < len(m.images) else None


class ImageStepControls(PreparedControls):
    def __init__(
        self,
        session: BlotSession,
        subject: Subject,
        mark_corners: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(session, subject, parent)
        self._mark_corners = mark_corners
        self.box.addWidget(
            section(
                "Channel",
                "For colour or multichannel files: which channel holds the signal. A Ponceau "
                "photo reads best in green, where the red stain is darkest.",
            )
        )
        self.channel = BioComboBox()
        self.channel.currentIndexChanged.connect(self._set_channel)
        self.box.addWidget(self.channel)
        self._build_photo_section(mark_corners is not None)
        self.box.addWidget(
            section(
                "Display",
                "Drag the black and white points to see faint bands. Only changes how the image "
                "looks on screen; never a number.",
            )
        )
        self.display = RangeSlider("Black and white points")
        self._apply_display = Debouncer(self._display_now)
        self.display.range_changed.connect(
            lambda _lo, _hi: None if self.syncing else self._apply_display.trigger(SETTLE_MS)
        )
        self.box.addWidget(self.display)
        self.box.addWidget(
            row(button("Reset display", "Show the full range again", self._reset_display))
        )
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
                None if self.syncing else self.image.set_dark_bands(self.polarity.currentData())
            )
        )
        self.box.addWidget(self.polarity)

    def _build_photo_section(self, can_mark: bool) -> None:
        """Square a phone photo up to its membrane's corners and even out its light (4.2)."""
        self.box.addWidget(
            section(
                "Photo of the membrane",
                "For a phone photo: square the membrane up to its four corners (a photo taken at "
                "a slant shows it as a trapezium) and even out the light, so every lane is read "
                "against the same membrane. Crop, angle and line-up start again afterwards.",
            )
        )
        self.square = button(
            "Find the corners", "Find the membrane's corners and square it up", self._find_corners
        )
        self.unsquare = button(
            "Undo squaring", "Use the photo as it was taken", lambda: self.image.set_corners(None)
        )
        self.mark = button(
            "Mark the corners",
            "Click the membrane's four corners on the photo as taken",
            lambda: self._mark_corners(True) if self._mark_corners else None,
        )
        self.mark.setVisible(can_mark)
        self.box.addWidget(row(self.square, self.mark, self.unsquare))
        self.flatten = BioToggleButton("Even out the lighting")
        self.flatten.setToolTip(
            "Divides out a smooth lighting surface fitted to the bare membrane (brighter on one "
            "side, darker in a corner)."
        )
        self.flatten.toggled.connect(
            lambda on: None if self.syncing else self.image.set_flatten(on)
        )
        self.box.addWidget(row(self.flatten))
        self.photo_status = caption()
        self.photo_status.setWordWrap(True)
        self.box.addWidget(self.photo_status)

    def _find_corners(self) -> None:
        if not self.image.find_corners():
            self.photo_status.setText(
                "No membrane stands out from the background here: the photo is used as it is."
            )

    def _set_channel(self) -> None:
        if not self.syncing and self.channel.currentData() is not None:
            self.image.set_channel(str(self.channel.currentData()))

    def _display_now(self) -> None:
        self.image.set_display(DisplayRange(self.display.low, self.display.high))

    def _reset_display(self) -> None:
        self.display.set_range(0.0, 1.0)
        self.image.set_display(DisplayRange(0.0, 1.0))

    def sync(self) -> None:
        m, index = self.session.membrane, self.index
        entry = self.entry()
        image = self.session.derive.image_at(m, index)
        measured = self.session.derive.measured_at(m, index)
        if entry is None or image is None or measured is None:
            return
        self.syncing = True
        try:
            names = [("Automatic", "auto")] + [
                (n, str(i)) for i, n in enumerate(image.channel_names)
            ]
            repopulate_combo(self.channel, names, restore_data=entry.channel or "auto")
            self.channel.setEnabled(len(names) > 2)
            self.display.set_range(entry.display.low, entry.display.high)
            self.polarity.setCurrentIndex(0 if measured.dark_bands else 1)
            self.unsquare.setEnabled(entry.corners is not None)
            self.flatten.setChecked(entry.flatten)
            if entry.corners is not None:
                h, w = image.shape
                self.photo_status.setText(f"Squared up to the membrane's corners: {w} × {h} px.")
            elif not self.photo_status.text().startswith("No membrane"):
                self.photo_status.setText("")
        finally:
            self.syncing = False


class StraightenControls(PreparedControls):
    """The angle as a slider and a number box; both turn the image as they move."""

    def __init__(
        self,
        session: BlotSession,
        subject: Subject,
        preview: Callable[[float], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(session, subject, parent)
        self._preview = preview
        self._apply = Debouncer(self._straighten_now)
        self.box.addWidget(
            section(
                "Turn",
                "Turned automatically when this step opened. Check the bands sit on the dashed "
                "guides; if not, drag, or type an angle (the arrow keys nudge it by a quarter "
                "of a degree). Auto finds the tilt from the bands again.",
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
        self.box.addWidget(
            button(
                "Auto-straighten", "Find the tilt from the bands", lambda: self.image.auto_orient()
            )
        )
        self.box.addWidget(
            section(
                "Quarter turns and mirror",
                "A photo taken on the bench is often a quarter turn off: turn it until its lanes "
                "run up and down with the ladder on the same side as on the blot.",
            )
        )
        self.box.addWidget(
            row(
                button(
                    "⟲ 90°", "Turn a quarter anticlockwise", lambda: self.image.turn(1, level=True)
                ),
                button("⟳ 90°", "Turn a quarter clockwise", lambda: self.image.turn(3, level=True)),
            )
        )
        self.box.addWidget(
            row(
                button("Flip ↔", "Mirror left to right", lambda: self.image.flip(True)),
                button("Flip ↕", "Mirror top to bottom", lambda: self.image.flip(False)),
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

    def _straighten_now(self) -> None:
        self.image.straighten(round(self.angle.value(), 2))

    def sync(self) -> None:
        entry = self.entry()
        if entry is None:
            return
        self.syncing = True
        try:
            self.angle.setValue(entry.orientation.angle)
            self.slider.setValue(round(entry.orientation.angle * _ANGLE_STEPS))
        finally:
            self.syncing = False


class CropControls(PreparedControls):
    tool_changed = Signal(object)  # Tool

    def __init__(self, session: BlotSession, subject: Subject, parent: QWidget | None = None):
        super().__init__(session, subject, parent)
        self.box.addWidget(
            section(
                "Frame",
                "Drag on the image to draw the frame around the membrane. Lanes are looked for "
                "inside it. Crop a Ponceau photo to the same part of the membrane as the blot: "
                "the two frames are what lines it up.",
            )
        )
        self.same = caption("")
        self.same.setVisible(False)
        self.box.addWidget(self.same)
        self.draw = BioToggleButton("Draw the frame")
        self.exclude = BioToggleButton("Exclude a speck")
        self.exclude.setToolTip(
            "Drag over dust, a bubble or a blotch: its pixels are filled in from either side, "
            "so it adds nothing to a band or a lane."
        )
        self.draw.toggled.connect(lambda on: self._tool(Tool.CROP, on))
        self.exclude.toggled.connect(lambda on: self._tool(Tool.EXCLUDE, on))
        self.box.addWidget(row(self.draw, self.exclude))
        self.box.addWidget(
            row(
                button("Whole image", "Use the whole image", lambda: self.image.crop(None)),
                button(
                    "Clear exclusions",
                    "Measure every pixel again",
                    lambda: self.image.clear_exclusions(),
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

    def sync(self) -> None:
        photo = self.index != self.session.membrane.active
        self.same.setVisible(photo)
        if photo:
            self.same.setText(
                "The blot's frame is shown beside the photo: frame the same part of the membrane "
                "here, edge to edge."
            )

    def set_tool(self, tool: Tool) -> None:
        self.syncing = True
        try:
            self.draw.setChecked(tool == Tool.CROP)
            self.exclude.setChecked(tool == Tool.EXCLUDE)
        finally:
            self.syncing = False
