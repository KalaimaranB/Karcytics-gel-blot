"""The step bar: the four stages as cards, each with your blot as it looks at that stage.

A card shows a live thumbnail, the stage's one-line status ("1 row to
name", "2.6× · normalised") and its steps; a ticked step is done, a "!"
step needs you, and the open step is filled in. Undo, redo, open, save and
the shortcuts card sit at the right.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ...analysis.assays import Assay
from ...analysis.model.membrane import Membrane
from ...analysis.steps import GROUPS, STEPS, StepId, steps_in
from .display import pixmap
from .progress import StepState
from .widgets import StyledButton

THUMB_W, THUMB_H = 64, 44
_THUMB_MAX_ROWS = 160  # rows kept when shrinking the image for a thumbnail


def thumbnail(
    shown: np.ndarray | None,
    m: Membrane,
    group: int,
    bars: dict[int, float] | None = None,
    size: tuple[int, int] = (THUMB_W, THUMB_H),
) -> QPixmap:
    """`shown` at `size`, drawn as it looks after stage `group`."""
    out = QPixmap(size[0] * 2, size[1] * 2)  # drawn at twice the size for sharp high-DPI screens
    out.fill(QColor(Colors.BG_MEDIUM))
    out.setDevicePixelRatio(2.0)
    if shown is None:
        return out
    out.setDevicePixelRatio(1.0)
    crop = m.image.crop if m.image is not None and group > 0 else None
    if crop is not None:
        c = crop.clipped(shown.shape)
        x0, y0 = c.x, c.y
        shown = shown[c.y : c.bottom, c.x : c.right]
    else:
        x0 = y0 = 0
    step = max(1, shown.shape[0] // _THUMB_MAX_ROWS)
    small = np.ascontiguousarray(shown[::step, ::step])
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    h, w = shown.shape
    scale = min(out.width() / w, out.height() / h)
    target = QRectF(
        (out.width() - w * scale) / 2, (out.height() - h * scale) / 2, w * scale, h * scale
    )
    painter.drawPixmap(target, pixmap(small), QRectF(pixmap(small).rect()))

    def x(col: float) -> float:
        return target.left() + (col - x0) * scale

    def y(r: float) -> float:
        return target.top() + (r - y0) * scale

    lanes = m.lanes
    if group >= 1:
        painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1.5))
        for lane in lanes.lanes:
            painter.drawRect(
                QRectF(
                    x(lane.left),
                    y(lanes.top),
                    lane.width * scale,
                    (lanes.bottom - lanes.top) * scale,
                )
            )
    if group >= 2:
        painter.setPen(QPen(QColor(Colors.ACCENT_SUCCESS), 1.5))
        for band in m.bands:
            if band.lane < len(lanes):
                lane = lanes.lanes[band.lane]
                painter.drawRect(
                    QRectF(
                        x(lane.left),
                        y(band.top),
                        lane.width * scale,
                        (band.bottom - band.top) * scale,
                    )
                )
    if group == 3 and bars:
        veil = QColor(Colors.BG_DARKEST)
        veil.setAlpha(150)
        painter.fillRect(out.rect(), veil)
        top = max(bars.values()) or 1.0
        for i, value in bars.items():
            if i < len(lanes) and np.isfinite(value):
                lane = lanes.lanes[i]
                height = (out.height() - 8) * 0.8 * value / top
                painter.fillRect(
                    QRectF(x(lane.left) + lane.width * scale * 0.2, out.height() - 4 - height, lane.width * scale * 0.6, height),
                    QColor(Colors.ACCENT_PRIMARY),
                )  # fmt: skip
    painter.end()
    out.setDevicePixelRatio(2.0)
    return out


class GroupCard(QFrame):
    step_clicked = Signal(int)

    def __init__(self, group: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.group = group
        self.setObjectName("GelBlotGroup")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._current = False
        self.thumb = QLabel()
        self.thumb.setFixedSize(THUMB_W, THUMB_H)
        self.number = QLabel(str(group + 1))
        self.number.setFixedSize(18, 18)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name = QLabel(GROUPS[group])
        self.status = QLabel("")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.buttons: dict[StepId, StyledButton] = {}
        self._skips: frozenset[StepId] | None = None
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.number)
        top.addWidget(self.name)
        top.addStretch()
        top.addWidget(self.status)
        self.subs = QGridLayout()
        self.subs.setHorizontalSpacing(2)
        self.subs.setVerticalSpacing(0)
        self.subs.setColumnStretch(2, 1)
        for step in steps_in(group):
            b = StyledButton(step.name)
            b.setToolTip(step.title)
            b.clicked.connect(lambda _=False, s=step.index: self.step_clicked.emit(s))
            self.buttons[step.id] = b
        self.show_steps(frozenset())
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addLayout(top)
        text.addLayout(self.subs)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 5, 8, 5)
        layout.setSpacing(9)
        layout.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(text, 1)

    def show_steps(self, skips: frozenset[StepId]) -> None:
        """Lay out the stage's steps two to a row, leaving out those the assay `skips`."""
        if skips == self._skips:
            return
        self._skips = skips
        for b in self.buttons.values():
            self.subs.removeWidget(b)
        shown = [step_id for step_id in self.buttons if step_id not in skips]
        for step_id, b in self.buttons.items():
            b.setVisible(step_id in shown)
        for i, step_id in enumerate(shown):
            self.subs.addWidget(self.buttons[step_id], i // 2, i % 2, Qt.AlignmentFlag.AlignLeft)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.step_clicked.emit(
                -1 - self.group
            )  # a card click: go to the stage's first open step
        super().mouseReleaseEvent(event)

    def show_state(
        self, current: StepId, states: dict[StepId, str], status: tuple[str, bool], thumb: QPixmap
    ) -> None:
        self._current = any(s.id == current for s in steps_in(self.group))
        done = all(states.get(s.id) == StepState.DONE for s in steps_in(self.group))
        self.number.setText("✓" if done else str(self.group + 1))
        self.status.setText(status[0])
        self.thumb.setPixmap(thumb)
        border = "{ACCENT_PRIMARY}" if self._current else "transparent"
        background = "{BG_MEDIUM}" if self._current else "transparent"
        theme_manager.apply_style(
            self,
            f"QFrame#GelBlotGroup {{ border: 1px solid {border}; border-radius: 10px; "
            f"background: {background}; }} QFrame#GelBlotGroup:hover {{ background: {{BG_MEDIUM}}; }}",
        )
        badge = (
            "{ACCENT_SUCCESS}" if done else "{ACCENT_PRIMARY}" if self._current else "{BG_LIGHT}"
        )
        ink = "{BG_DARKEST}" if done or self._current else "{FG_SECONDARY}"
        theme_manager.apply_style(
            self.number,
            f"background: {badge}; color: {ink}; border-radius: 9px; font-size: 10px; font-weight: 700;",
        )
        theme_manager.apply_style(
            self.name, "color: {FG_PRIMARY}; font-weight: 600; background: transparent;"
        )
        theme_manager.apply_style(
            self.status,
            ("color: {ACCENT_WARNING};" if status[1] else "color: {FG_SECONDARY};")
            + " font-size: 11px; background: transparent;",
        )
        for step_id, b in self.buttons.items():
            state = states.get(step_id, StepState.TODO)
            mark = "✓ " if state == StepState.DONE else "! " if state == StepState.WARN else ""
            step = next(s for s in STEPS if s.id == step_id)
            b.setText(f"{mark}{step.name}")
            if step_id == current:
                style = "background: {ACCENT_PRIMARY}; color: {BG_DARKEST}; font-weight: 600;"
            elif state == StepState.WARN:
                style = "background: transparent; color: {ACCENT_WARNING};"
            elif state == StepState.DONE:
                style = "background: transparent; color: {ACCENT_SUCCESS};"
            else:
                style = "background: transparent; color: {FG_SECONDARY};"
            b.set_look(
                f"QPushButton {{ {style} border: none; border-radius: 5px; padding: 1px 6px; font-size: 11px; }}",
            )


class StepBar(QWidget):
    step_clicked = Signal(int)  # a step's index; -1 - g for "the first open step of stage g"
    assay_requested = Signal()  # the assay chip was clicked

    def __init__(
        self, tools: list[tuple[str, str, Callable[[], object]]], parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.setObjectName("GelBlotStepBar")
        self.cards = [GroupCard(g) for g in range(len(GROUPS))]
        self.assay = StyledButton("")
        self.assay.setToolTip("What you're measuring: click to switch")
        self.assay.setAccessibleName("What you're measuring")
        self.assay.set_look(
            "QPushButton { text-align: left; padding: 4px 10px; font-size: 12px; font-weight: 600; "
            "color: {FG_PRIMARY}; background: {BG_MEDIUM}; border: 1px solid {BORDER}; "
            "border-radius: 8px; } QPushButton:hover { border-color: {ACCENT_PRIMARY}; }"
        )
        self.assay.setMaximumWidth(200)
        self.assay.clicked.connect(self.assay_requested)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        layout.addWidget(self.assay)
        for card in self.cards:
            card.step_clicked.connect(self.step_clicked)
            layout.addWidget(card, 1)
        divider = QFrame()
        divider.setFixedWidth(1)
        theme_manager.apply_style(divider, "background: {BORDER};")
        layout.addWidget(divider)
        self.tools: dict[str, StyledButton] = {}
        for text, tip, run in tools:
            b = StyledButton(text)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setFixedSize(34, 34)
            b.set_look(
                "QPushButton { padding: 0px; font-size: 15px; color: {FG_PRIMARY}; background: {BG_MEDIUM}; "
                "border: 1px solid {BORDER}; border-radius: 8px; } QPushButton:hover { border-color: {ACCENT_PRIMARY}; }",
            )
            b.clicked.connect(lambda _=False, r=run: r())
            self.tools[text] = b
            layout.addWidget(b)
        theme_manager.apply_style(
            self,
            "QWidget#GelBlotStepBar { background: {BG_DARK}; border-bottom: 1px solid {BORDER}; }",
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def show_assay(self, assay: Assay) -> None:
        """Name `assay` on the chip and show only the steps it walks through."""
        self.assay.setText(f"{assay.icon}  {assay.name.replace(' · ', chr(10))}  ▾")
        self.assay.setToolTip(f"Measuring: {assay.name}. Click to switch.")
        for card in self.cards:
            card.show_steps(assay.skips)
