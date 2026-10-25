"""The Line up step's controls: the way that fits the other image, one numbered step at a time.

* Framed like the blot (taken on the imager without moving the membrane):
  it lined itself up; Blend to check, nudge if needed.
* A photo: (1) turn it until its lanes run like the blot's, (2) drag a box
  on it around the same lanes the blot's dashed box marks, (3) check the
  overlay. Each step ticks when done and the next one opens.
* Matching points, for experts, one click away.
"""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import BioToggleButton
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from ....analysis.session import BlotSession
from ..line_up import LineUp, Mode
from ..widgets import button, caption, row
from ..widgets import small_button as small
from .controls import StepControls, section
from .photo_prep import PhotoPrep

_OPACITY_STEPS = 100


class NumberedStep(QWidget):
    """One step of three: a number (a tick once done), a title, what to do, and its controls.

    A done step folds to its title, with Change to open it again.
    """

    reopen_requested = Signal(int)

    def __init__(self, number: int, title: str, text: str, *controls: QWidget) -> None:
        super().__init__()
        self.number = number
        self.change = small(
            "Change", "Open this step again", lambda: self.reopen_requested.emit(number)
        )
        self.badge = QLabel(str(number))
        self.badge.setFixedSize(22, 22)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel(title)
        self.title.setWordWrap(True)
        self.text = caption(text)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        top.addWidget(self.badge)
        top.addWidget(self.title, 1)
        top.addWidget(self.change)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(30, 0, 0, 0)
        body.setSpacing(6)
        body.addWidget(self.text)
        for widget in controls:
            body.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.body)
        self.show_state(open_=number == 1, done=False)

    def show_state(self, open_: bool, done: bool) -> None:
        """Open (its controls shown and active), done (ticked) or still to come (greyed)."""
        self.badge.setText("✓" if done else str(self.number))
        badge = "{ACCENT_SUCCESS}" if done else "{ACCENT_PRIMARY}" if open_ else "{BG_LIGHT}"
        ink = "{BG_DARKEST}" if done or open_ else "{FG_SECONDARY}"
        theme_manager.apply_style(
            self.badge,
            f"background: {badge}; color: {ink}; border-radius: 11px; font-weight: 700; font-size: 11px;",
        )
        theme_manager.apply_style(
            self.title,
            ("color: {FG_PRIMARY};" if open_ or done else "color: {FG_SECONDARY};")
            + " font-weight: 600;",
        )
        self.body.setVisible(open_)
        self.change.setVisible(done and not open_)


class PlaceControls(StepControls):
    """Line another image up, the way that fits it, step by step."""

    def __init__(
        self,
        session: BlotSession,
        line_up: LineUp,
        preview: Callable[[float], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(session, parent)
        self.line_up = line_up
        self._preview = preview
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.box.addWidget(self.status)
        self.framing = self._build_framing()
        self.box.addWidget(self.framing)
        self.outline = self._build_outline()
        self.box.addWidget(self.outline)
        self.points = self._build_points()
        self.box.addWidget(self.points)
        self.mode_switch = BioToggleButton("")
        self.mode_switch.toggled.connect(self._switch)
        self.box.addWidget(self.mode_switch)
        self._reopened: int | None = None  # a done step the user opened again
        self._last_step, self._last_box = 0, None
        for numbered in (self.turn_step, self.box_step, self.check_step):
            numbered.reopen_requested.connect(self._reopen)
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
        blend = BioToggleButton("Show it over the blot")
        blend.setToolTip("Lay the other image over the blot in colour, to check it lines up.")
        blend.toggled.connect(lambda on: None if self.syncing else self.line_up.set_blend(on))
        opacity = QSlider(Qt.Orientation.Horizontal)
        opacity.setRange(0, _OPACITY_STEPS)
        opacity.setAccessibleName("How strongly the photo shows over the blot")
        opacity.setToolTip("How strongly the photo shows over the blot")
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

    def _build_outline(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.prep = PhotoPrep(self.session, self.line_up, self._preview)
        self.prep.cropping_changed.connect(self.line_up.set_cropping)
        self.turn_step = NumberedStep(
            1,
            "Prepare the photo",
            "As you did the blot: turn it until its lanes run up and down with the ladder on "
            "the same side, level it, and crop it to the membrane.",
            self.prep,
            button(
                "The photo is ready →",
                "The photo's lanes now run like the blot's",
                self._ready,
            ),
        )
        self.box_step = NumberedStep(
            2,
            "Box the same lanes on the photo",
            "On the blot, the dashed box marks its lanes. On the photo, drag a box around the "
            "same lanes: from the first lane's left edge to the last one's right edge, top to "
            "bottom. It snaps onto the lanes by itself.",
        )
        self.blend, self.opacity = self._overlay()
        self.check_step = NumberedStep(
            3,
            "Check it",
            "The photo is drawn over the blot in colour. Its lanes and ladder should sit on the "
            "blot's. If they're a little off, snap again, nudge, or draw the box again.",
            self.blend,
            self.opacity,
            row(
                button(
                    "Snap to the lanes",
                    "Fit the photo onto the blot's lanes again",
                    self.line_up.snap,
                ),
            ),  # fmt: skip
            self._nudges(),
        )
        for step in (self.turn_step, self.box_step, self.check_step):
            layout.addWidget(step)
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

    def _reopen(self, number: int) -> None:
        self._reopened = number
        self.sync()

    def _ready(self) -> None:
        """The photo is ready: close step 1 (it may have been opened again) and go on."""
        self._reopened = None
        self.line_up.confirm_turn()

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
            self.line_up.set_mode(Mode.POINTS if on else Mode.OUTLINE)
        self.sync()

    # ── Showing ──────────────────────────────────────────────────────────

    def _way(self) -> str:
        """How the chosen image is being lined up: "framing", "outline" or "points"."""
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
            self.outline.setVisible(way == "outline")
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
                else ("Back to the box" if way == "points" else "Match points instead (expert)")
            )
            step = line_up.outline_step
            if step != self._last_step or line_up.outlined_box() != self._last_box:
                self._reopened = None  # moved on: the step the user opened again is done
            self._last_step, self._last_box = step, line_up.outlined_box()
            shown = self._reopened or step
            for numbered in (self.turn_step, self.box_step, self.check_step):
                numbered.show_state(open_=numbered.number == shown, done=numbered.number < step)
            self.waiting.setText(line_up.waiting_for if has_other else "")
            self.prep.sync()
            self.prep.crop.setChecked(line_up.cropping)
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
