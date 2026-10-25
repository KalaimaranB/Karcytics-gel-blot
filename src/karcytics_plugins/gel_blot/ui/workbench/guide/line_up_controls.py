"""The Line up step's controls: the way that fits the other image.

* Framed like the blot (taken on the imager without moving the membrane):
  it lined itself up; check the overlay, nudge if needed.
* A photo, prepared as the blot was (Check image, Straighten, Crop):
  cropped to the same part of the membrane, it lined itself up from the
  two crops, so this step only checks it: the two-colour overlay, a snap
  onto the lanes, a nudge. Not cropped yet, it says so and goes there.
* Matching points, for experts, one click away.
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioComboBox, BioToggleButton
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QLabel, QSlider, QVBoxLayout, QWidget

from ....analysis.session import BlotSession
from ..line_up import LineUp, Mode
from ..widgets import button, caption, row
from ..widgets import small_button as small
from .controls import StepControls, section

_OPACITY_STEPS = 100
#: What the two-colour overlay's colours mean.
LEGEND = (
    "<b>Dark</b>: a band in both, lined up · <b>green</b>: only on the blot · "
    "<b>magenta</b>: only on the photo. Lined up, the lane edges and the ladder show no "
    "coloured fringe."
)


class PlaceControls(StepControls):
    """Line another image up, the way that fits it."""

    prepare_requested = Signal(int)  # an image to crop (and straighten) first

    def __init__(
        self, session: BlotSession, line_up: LineUp, parent: QWidget | None = None
    ) -> None:
        super().__init__(session, parent)
        self.line_up = line_up
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.box.addWidget(self.status)
        self.framing = self._build_framing()
        self.box.addWidget(self.framing)
        self.crops = self._build_crops()
        self.box.addWidget(self.crops)
        self.points = self._build_points()
        self.box.addWidget(self.points)
        self.mode_switch = BioToggleButton("")
        self.mode_switch.toggled.connect(self._switch)
        self.box.addWidget(self.mode_switch)
        line_up.changed.connect(self.sync)

    # ── Building ─────────────────────────────────────────────────────────

    def _nudges(self) -> QWidget:
        moves = (
            ("←", "left", -1, 0),
            ("→", "right", 1, 0),
            ("↑", "up", 0, -1),
            ("↓", "down", 0, 1),
        )
        return row(*(self._arrow(text, way, dx, dy) for text, way, dx, dy in moves))

    def _arrow(self, text: str, way: str, dx: int, dy: int) -> QWidget:
        return small(text, f"Nudge {way} one pixel", lambda: self._nudge(dx, dy))

    def _overlay(self) -> tuple[BioToggleButton, QSlider]:
        blend = BioToggleButton("Show the overlay")
        blend.setToolTip("Draw the blot and the other image together, to check they line up.")
        blend.toggled.connect(lambda on: None if self.syncing else self.line_up.set_blend(on))
        opacity = QSlider(Qt.Orientation.Horizontal)
        opacity.setRange(0, _OPACITY_STEPS)
        opacity.setAccessibleName("Overlay strength: 0 shows the blot alone")
        opacity.setToolTip("Overlay strength: slide left to see the blot alone")
        opacity.valueChanged.connect(
            lambda v: None if self.syncing else self.line_up.set_opacity(v / _OPACITY_STEPS)
        )
        return blend, opacity

    def _build_framing(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(
            section(
                "Framed like the blot",
                "Taken on the imager without moving the membrane, so it sits where the blot is. "
                "The lanes give the sideways shift; nudge the rest by a pixel if the overlay "
                "shows it off.",
            )
        )
        layout.addWidget(
            button("Line up as framed", "Line it up as framed like the blot", self._framing)
        )
        layout.addWidget(self._nudges())
        self.framing_blend, self.framing_opacity = self._overlay()
        layout.addWidget(self.framing_blend)
        layout.addWidget(self.framing_opacity)
        return holder

    def _build_crops(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.uncropped = QWidget()
        first = QVBoxLayout(self.uncropped)
        first.setContentsMargins(0, 0, 0, 0)
        self.uncropped_text = caption("")
        first.addWidget(self.uncropped_text)
        first.addWidget(
            button(
                "Prepare the photo →",
                "Check, straighten and crop the photo, as you did the blot",
                lambda: self.prepare_requested.emit(self.line_up.index),
            )
        )
        layout.addWidget(self.uncropped)
        self.check = QWidget()
        check = QVBoxLayout(self.check)
        check.setContentsMargins(0, 0, 0, 0)
        check.setSpacing(6)
        check.addWidget(
            section(
                "Check the overlay",
                "The blot and the photo are drawn together, each in its own colour and contrast. "
                "Look at the lane edges and the ladder: they show in both.",
            )
        )
        legend = caption(LEGEND)
        legend.setTextFormat(Qt.TextFormat.RichText)
        check.addWidget(legend)
        self.blend, self.opacity = self._overlay()
        self.colours = BioComboBox()
        self.colours.setAccessibleName("How the overlay is drawn")
        self.colours.addItem("Two colours: blot green, photo magenta", True)
        self.colours.addItem("The photo alone, over the blot", False)
        self.colours.currentIndexChanged.connect(
            lambda _i: (
                None if self.syncing else self.line_up.set_colours(self.colours.currentData())
            )
        )
        check.addWidget(self.blend)
        check.addWidget(self.colours)
        check.addWidget(caption("Overlay strength (left: the blot alone)"))
        check.addWidget(self.opacity)
        check.addWidget(section("If it's a little off"))
        check.addWidget(
            row(
                button("Snap to the lanes", "Fit the photo onto the blot's lanes again",
                       self.line_up.snap),
            )
        )  # fmt: skip
        check.addWidget(
            row(
                button(
                    "From the crops again",
                    "Line it up from the two crops again, forgetting nudges",
                    self.line_up.from_crops,
                ),
            )
        )
        check.addWidget(self._nudges())
        check.addWidget(
            caption("Still off? Change the photo's crop (Prepare › Crop) so it frames the same "
                    "part of the membrane as the blot's.")
        )  # fmt: skip
        layout.addWidget(self.check)
        return holder

    def _build_points(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(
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
        layout.addWidget(self.waiting)
        self.stretch = QCheckBox("Allow a stretch (3+ pairs)")
        self.stretch.setToolTip(
            "For a membrane that shrank or swelled more one way than the other."
        )
        self.stretch.toggled.connect(
            lambda on: None if self.syncing else self.line_up.set_stretch(on)
        )
        layout.addWidget(self.stretch)
        layout.addWidget(
            row(
                button(
                    "Undo last pair", "Take back the last point or pair", self.line_up.undo_pair
                ),
                button(
                    "Clear",
                    "Forget every pair; the image is no longer lined up",
                    self.line_up.clear,
                ),
            )  # fmt: skip
        )
        self.points_blend, self.points_opacity = self._overlay()
        layout.addWidget(self.points_blend)
        layout.addWidget(self.points_opacity)
        return holder

    # ── Acting ───────────────────────────────────────────────────────────

    def _framing(self) -> None:
        if self.line_up.index >= 0:
            self.session.other_images.line_up_framing(self.line_up.index)

    def _nudge(self, dx: float, dy: float) -> None:
        if self.line_up.index >= 0:
            self.session.other_images.nudge(self.line_up.index, dx, dy)

    def _switch(self, on: bool) -> None:
        """The way other than the one this image suggests (by hand for a same-framed image)."""
        if self.syncing:
            return
        if not self.line_up.framed_alike():
            self.line_up.set_mode(Mode.POINTS if on else Mode.CROPS)
        self.sync()

    # ── Showing ──────────────────────────────────────────────────────────

    def _way(self) -> str:
        """How the chosen image is being lined up: "framing", "crops" or "points"."""
        line_up = self.line_up
        if line_up.framed_alike() and not self.mode_switch.isChecked():
            return "framing"
        return line_up.mode.value

    def sync(self) -> None:
        self.syncing = True
        try:
            line_up = self.line_up
            has_other = line_up.index >= 0
            self.setEnabled(has_other)
            way = self._way() if has_other else ""
            self.framing.setVisible(way == "framing")
            self.crops.setVisible(way == "crops")
            self.points.setVisible(way == "points")
            alike = line_up.framed_alike()
            if not alike:
                self.mode_switch.setChecked(line_up.mode == Mode.POINTS)
            self.mode_switch.setVisible(has_other)
            self.mode_switch.setText(
                (
                    "Back to framed like the blot"
                    if way != "framing"
                    else "Line it up by hand instead"
                )
                if alike
                else (
                    "Back to lining up from the crops"
                    if way == "points"
                    else "Match points instead (expert)"
                )
            )
            placed = line_up.placement() is not None
            self.uncropped.setVisible(not placed)
            self.check.setVisible(placed)
            name = line_up.image_name()
            self.uncropped_text.setText(
                f"Prepare the {name} as you did the blot: check it, straighten it, then crop it "
                "to the same part of the membrane as the blot's frame. The two frames line it up "
                "by themselves."
            )
            self.colours.setCurrentIndex(0 if line_up.colours else 1)
            self.waiting.setText(line_up.waiting_for if has_other else "")
            self.stretch.setChecked(line_up.stretch)
            opacity = round(line_up.opacity * _OPACITY_STEPS)
            for blend, slider in (
                (self.blend, self.opacity),
                (self.framing_blend, self.framing_opacity),
                (self.points_blend, self.points_opacity),
            ):
                blend.setChecked(line_up.blend)
                slider.setValue(opacity)
                slider.setVisible(line_up.blend)
            self._show_status()
        finally:
            self.syncing = False

    def _show_status(self) -> None:
        line_up = self.line_up
        placement = line_up.placement()
        name = line_up.image_name()
        name = name[:1].upper() + name[1:]
        if line_up.index < 0:
            text, tone = "No other image to line up. Add one in Check image.", "FG_SECONDARY"
        elif placement is None:
            text, tone = f"{name}: not lined up yet, so it isn't used.", "ACCENT_WARNING"
        elif placement.pairs:
            fit = f", within ±{placement.residual:.1f} px" if len(placement.pairs) > 2 else ""
            text = f"✓ {name}: lined up from {len(placement.pairs)} pairs{fit}."
            tone = "ACCENT_SUCCESS"
        else:
            text = f"✓ {name}: lined up ({placement.method.label})."
            tone = "ACCENT_SUCCESS"
        self.status.setText(text)
        theme_manager.apply_style(self.status, f"color: {{{tone}}}; font-weight: 600;")
