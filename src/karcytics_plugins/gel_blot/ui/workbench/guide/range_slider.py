"""RangeSlider: one track with two handles, a black point and a white point.

Two plain sliders read as two unrelated controls (and one parked at 0
looks like a checkbox); one track with the kept range filled in between
its handles reads as what it is. Drag either handle, or click the track to
move the nearer one; the arrow keys move the one last touched.
"""

from __future__ import annotations

from karcytics_sdk.plugin.theme_fallback import Colors
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

_HANDLE = 7.0  # handle radius, px
_GAP = 0.01  # the handles never meet
_KEY_STEP = 0.01


class RangeSlider(QWidget):
    range_changed = Signal(float, float)  # low, high (0–1), while dragging too

    def __init__(self, name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.low, self.high = 0.0, 1.0
        self._held: str | None = None
        self._last = "high"
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(int(2 * _HANDLE + 8))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_range(self, low: float, high: float) -> None:
        """Show `low`–`high` without saying so (for showing the session's state)."""
        self.low, self.high = max(0.0, min(low, 1.0)), max(0.0, min(high, 1.0))
        self.update()

    # ── Geometry ─────────────────────────────────────────────────────────

    def _track(self) -> QRectF:
        return QRectF(_HANDLE + 1, self.height() / 2 - 2, self.width() - 2 * _HANDLE - 2, 4)

    def _x(self, value: float) -> float:
        track = self._track()
        return track.left() + value * track.width()

    def _value(self, x: float) -> float:
        track = self._track()
        return max(0.0, min(1.0, (x - track.left()) / max(track.width(), 1.0)))

    # ── Painting ─────────────────────────────────────────────────────────

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = self._track()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(Colors.BG_LIGHT))
        painter.drawRoundedRect(track, 2, 2)
        kept = QRectF(
            QPointF(self._x(self.low), track.top()), QPointF(self._x(self.high), track.bottom())
        )
        painter.setBrush(QColor(Colors.ACCENT_PRIMARY))
        painter.drawRect(kept)
        for value, fill in ((self.low, Qt.GlobalColor.black), (self.high, Qt.GlobalColor.white)):
            painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 2))
            painter.setBrush(QColor(fill))
            painter.drawEllipse(QPointF(self._x(value), self.height() / 2), _HANDLE, _HANDLE)

    # ── Dragging and keys ────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        x = event.position().x()
        nearer_low = abs(x - self._x(self.low)) <= abs(x - self._x(self.high))
        self._held = self._last = "low" if nearer_low else "high"
        self._move(self._value(x))

    def mouseMoveEvent(self, event) -> None:
        if self._held is not None:
            self._move(self._value(event.position().x()))

    def mouseReleaseEvent(self, event) -> None:
        self._held = None

    def keyPressEvent(self, event) -> None:
        steps = {Qt.Key.Key_Left: -_KEY_STEP, Qt.Key.Key_Right: _KEY_STEP}
        step = steps.get(Qt.Key(event.key()))
        if step is None:
            super().keyPressEvent(event)
            return
        self._held = self._last
        self._move((self.low if self._last == "low" else self.high) + step)
        self._held = None

    def _move(self, value: float) -> None:
        if self._held == "low":
            self.low = min(value, self.high - _GAP)
        else:
            self.high = max(value, self.low + _GAP)
        self.update()
        self.range_changed.emit(self.low, self.high)
