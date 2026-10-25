"""Controls for the Prepare steps: check the image, straighten it, crop it, line up the others."""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import (
    BioComboBox,
    BioDoubleSpinBox,
    BioToggleButton,
    repopulate_combo,
)
from karcytics_sdk.plugin.theme_fallback import theme_manager
from karcytics_sdk.plugin.timing import Debouncer
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QLabel, QSlider, QVBoxLayout, QWidget

from ....analysis.model.image import DisplayRange
from ....analysis.session import BlotSession
from ..bench.blot_canvas import Tool
from ..line_up import LineUp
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


class PlaceControls(StepControls):
    """Line another image up, the way that fits it: framed like the blot, or by matching points.

    An image with the blot's shape was taken without moving the membrane:
    it lines itself up and only needs checking (Blend) and perhaps a nudge.
    Any other image (a phone photo of the Ponceau) is lined up by clicking
    the same points in both, pair by pair. The other way stays one click away.
    """

    def __init__(
        self, session: BlotSession, line_up: LineUp, parent: QWidget | None = None
    ) -> None:
        super().__init__(session, parent)
        self.line_up = line_up
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.box.addWidget(self.status)

        self.framing = QWidget()
        framing = QVBoxLayout(self.framing)
        framing.setContentsMargins(0, 0, 0, 0)
        framing.addWidget(
            section(
                "Framed like the blot",
                "Taken on the imager without moving the membrane, so it sits where the blot is. "
                "The lanes give the sideways shift; nudge the rest by a pixel if Blend shows it off.",
            )
        )
        framing.addWidget(
            button("Line up as framed", "Line it up as framed like the blot", self._framing)
        )
        framing.addWidget(
            row(
                button("←", "Nudge left one pixel", lambda: self._nudge(-1, 0)),
                button("→", "Nudge right one pixel", lambda: self._nudge(1, 0)),
                button("↑", "Nudge up one pixel", lambda: self._nudge(0, -1)),
                button("↓", "Nudge down one pixel", lambda: self._nudge(0, 1)),
            )
        )
        self.box.addWidget(self.framing)

        self.points = QWidget()
        points = QVBoxLayout(self.points)
        points.setContentsMargins(0, 0, 0, 0)
        points.addWidget(
            section(
                "Click matching points",
                "Click a point on the blot, then the same point on the other image: a membrane "
                "corner, a cut notch, a ladder band. Points far apart fit best. Two pairs line it "
                "up; three or more also catch a flipped image and show how well it fits.",
            )
        )
        self.waiting = QLabel("")
        self.waiting.setWordWrap(True)
        theme_manager.apply_style(
            self.waiting,
            "color: {ACCENT_PRIMARY}; font-weight: 600; background: {BG_MEDIUM}; "
            "border-radius: 6px; padding: 6px 8px;",
        )
        points.addWidget(self.waiting)
        self.stretch = QCheckBox("Allow a stretch (3+ pairs)")
        self.stretch.setToolTip(
            "For a membrane that shrank or swelled more one way than the other."
        )
        self.stretch.toggled.connect(lambda on: None if self.syncing else line_up.set_stretch(on))
        points.addWidget(self.stretch)
        points.addWidget(
            row(
                button("Undo last pair", "Take back the last point or pair", line_up.undo_pair),
                button(
                    "Clear", "Forget every pair; the image is no longer lined up", line_up.clear
                ),
            )
        )
        self.box.addWidget(self.points)

        self.blend = BioToggleButton("Blend on the blot")
        self.blend.setToolTip("Lay the other image over the blot in colour, to check it lines up.")
        self.blend.toggled.connect(lambda on: None if self.syncing else line_up.set_blend(on))
        self.box.addWidget(self.blend)
        self.other_way = BioToggleButton("")
        self.other_way.setToolTip("Line it up the other way")
        self.other_way.toggled.connect(lambda _on: self.sync())
        self.box.addWidget(self.other_way)
        line_up.changed.connect(self.sync)

    def _framing(self) -> None:
        if self.line_up.index >= 0:
            self.session.other_images.line_up_framing(self.line_up.index)

    def _nudge(self, dx: float, dy: float) -> None:
        if self.line_up.index >= 0:
            self.session.other_images.nudge(self.line_up.index, dx, dy)

    def sync(self) -> None:
        self.syncing = True
        try:
            line_up = self.line_up
            has_other = line_up.index >= 0
            self.setEnabled(has_other)
            placement = line_up.placement()
            alike = line_up.framed_alike()
            by_points = (not alike) != self.other_way.isChecked()
            self.framing.setVisible(has_other and not by_points)
            self.points.setVisible(has_other and by_points)
            self.other_way.setText(
                "Framed like the blot after all?"
                if by_points
                else "Framed differently? Click points"
            )
            self.other_way.setVisible(has_other)
            self.waiting.setText(line_up.waiting_for if has_other else "")
            self.stretch.setChecked(line_up.stretch)
            self.blend.setChecked(line_up.blend)
            name = line_up.image_name()
            name = name[:1].upper() + name[1:]
            if not has_other:
                text, tone = "No other image to line up. Add one in Check image.", "FG_SECONDARY"
            elif placement is None:
                text, tone = f"{name}: not lined up yet, so it isn't used.", "ACCENT_WARNING"
            elif placement.pairs:
                fit = f", within ±{placement.residual:.1f} px" if len(placement.pairs) > 2 else ""
                text = f"✓ {name}: lined up from {len(placement.pairs)} pairs{fit}."
                tone = "ACCENT_SUCCESS"
            else:
                text, tone = f"✓ {name}: lined up (same framing).", "ACCENT_SUCCESS"
            self.status.setText(text)
            theme_manager.apply_style(self.status, f"color: {{{tone}}}; font-weight: 600;")
        finally:
            self.syncing = False
