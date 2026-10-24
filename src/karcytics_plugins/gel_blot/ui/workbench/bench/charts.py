"""The small charts in the panes, drawn with the theme's colours and real axes.

Every chart has labelled ticks on both axes and says what each axis is,
and can mark a value (``set_marker``): where the shared pointer is, so
pointing at the blot shows the same spot on the chart. ``Axes`` does the
layout and the ticks; each chart only maps its data.
"""

from __future__ import annotations

import math

import numpy as np
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..display import pixmap

_LEFT, _BOTTOM, _TOP, _RIGHT = 46, 30, 6, 8  # room for tick labels and axis titles
_TICKS = 4


def nice_ticks(low: float, high: float, count: int = _TICKS) -> list[float]:
    """Round tick values covering [low, high], about `count` of them."""
    span = high - low
    if not math.isfinite(span) or span <= 0:
        return [low]
    raw = span / count
    power = 10 ** math.floor(math.log10(raw))
    step = next((m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw), 10 * power)
    first = math.ceil(low / step) * step
    return [first + i * step for i in range(int((high - first) / step + 1e-9) + 1)]


def _label(value: float) -> str:
    if value == 0:
        return "0"
    if abs(value) >= 1000 or abs(value) < 0.01:  # noqa: PLR2004 - switch to compact notation
        return f"{value:.0e}".replace("e+0", "e").replace("e-0", "e-")
    return f"{value:g}"


def _ink(alpha: int = 255) -> QColor:
    color = QColor(Colors.FG_SECONDARY)
    color.setAlpha(alpha)
    return color


class Axes:
    """A plot area inside `area`, with x and y ranges, ticks and titles."""

    def __init__(
        self,
        area: QRectF,
        x_range: tuple[float, float],
        y_range: tuple[float, float],
        x_title: str = "",
        y_title: str = "",
    ) -> None:
        self.plot = area.adjusted(_LEFT, _TOP, -_RIGHT, -_BOTTOM)
        self.x_range, self.y_range = x_range, y_range
        self.x_title, self.y_title = x_title, y_title

    def x(self, value: float) -> float:
        low, high = self.x_range
        return self.plot.left() + self.plot.width() * (value - low) / ((high - low) or 1.0)

    def y(self, value: float) -> float:
        low, high = self.y_range
        return self.plot.bottom() - self.plot.height() * (value - low) / ((high - low) or 1.0)

    def draw(
        self,
        painter: QPainter,
        x_ticks: list[tuple[float, str]] | None = None,
        y_ticks: list[tuple[float, str]] | None = None,
    ) -> None:
        """Both axes with their ticks (round values unless given) and titles."""
        plot = self.plot
        x_ticks = (
            x_ticks if x_ticks is not None else [(v, _label(v)) for v in nice_ticks(*self.x_range)]
        )
        y_ticks = (
            y_ticks if y_ticks is not None else [(v, _label(v)) for v in nice_ticks(*self.y_range)]
        )
        painter.save()
        font = QFont(painter.font())
        font.setPixelSize(10)
        painter.setFont(font)
        grid = _ink(40)
        for value, text in y_ticks:
            y = self.y(value)
            if plot.top() - 1 <= y <= plot.bottom() + 1:
                painter.setPen(QPen(grid, 1))
                painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
                painter.setPen(QPen(_ink()))
                painter.drawText(
                    QRectF(plot.left() - 34, y - 7, 30, 14),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    text,
                )
        for value, text in x_ticks:
            x = self.x(value)
            if plot.left() - 1 <= x <= plot.right() + 1:
                painter.setPen(QPen(_ink(), 1))
                painter.drawLine(QPointF(x, plot.bottom()), QPointF(x, plot.bottom() + 3))
                painter.drawText(
                    QRectF(x - 30, plot.bottom() + 3, 60, 13), Qt.AlignmentFlag.AlignHCenter, text
                )
        painter.setPen(QPen(_ink(160), 1))
        painter.drawLine(plot.bottomLeft(), plot.bottomRight())
        painter.drawLine(plot.bottomLeft(), plot.topLeft())
        painter.setPen(QPen(_ink()))
        painter.drawText(
            QRectF(plot.left(), plot.bottom() + 15, plot.width(), 13),
            Qt.AlignmentFlag.AlignHCenter,
            self.x_title,
        )
        painter.translate(plot.left() - 40, plot.center().y())
        painter.rotate(-90)
        painter.drawText(
            QRectF(-plot.height() / 2, -6, plot.height(), 13),
            Qt.AlignmentFlag.AlignHCenter,
            self.y_title,
        )
        painter.restore()

    def mark(self, painter: QPainter, value: float | None, text: str = "") -> None:
        """The pointer's line at x `value`, with `text` beside it."""
        if value is None:
            return
        x = self.x(value)
        if not self.plot.left() <= x <= self.plot.right():
            return
        painter.save()
        color = QColor(Colors.FG_PRIMARY)
        color.setAlpha(170)
        painter.setPen(QPen(color, 1))
        painter.drawLine(QPointF(x, self.plot.top()), QPointF(x, self.plot.bottom()))
        if text:
            right = x + 4 + 90 <= self.plot.right()
            box = QRectF(x + 4 if right else x - 94, self.plot.top(), 90, 13)
            painter.drawText(
                box, Qt.AlignmentFlag.AlignLeft if right else Qt.AlignmentFlag.AlignRight, text
            )
        painter.restore()


class Chart(QWidget):
    """A chart drawn with the theme's colours; subclasses draw in ``draw``.

    It is at least `height` tall and, when `grows`, takes any spare height.
    Pointing at it reports the x value under the mouse (``pointed``).
    """

    pointed = Signal(object)  # the x value under the mouse, or None when it leaves

    def __init__(self, height: int, grows: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if grows:
            self.setMinimumHeight(height)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.marker: float | None = None
        self.axes: Axes | None = None
        theme_manager.connect(self.update)

    def set_marker(self, value: float | None) -> None:
        if value != self.marker:
            self.marker = value
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(Colors.BORDER)))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        self.draw(painter, QRectF(self.rect()).adjusted(6, 6, -6, -4))
        painter.end()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        raise NotImplementedError

    def empty(self, painter: QPainter, area: QRectF, text: str) -> None:
        self.axes = None
        painter.setPen(QPen(_ink()))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)

    def mouseMoveEvent(self, event) -> None:
        axes = self.axes
        if axes is not None and axes.plot.contains(event.position()):
            low, high = axes.x_range
            share = (event.position().x() - axes.plot.left()) / (axes.plot.width() or 1.0)
            self.pointed.emit(low + share * (high - low))
        else:
            self.pointed.emit(None)

    def leaveEvent(self, event) -> None:
        self.pointed.emit(None)
        super().leaveEvent(event)


def _area(path_points: list[QPointF], bottom: float) -> QPainterPath:
    path = QPainterPath(QPointF(path_points[0].x(), bottom))
    for point in path_points:
        path.lineTo(point)
    path.lineTo(QPointF(path_points[-1].x(), bottom))
    return path


def _fill_line(painter: QPainter, points: list[QPointF], bottom: float) -> None:
    fill = QColor(Colors.ACCENT_PRIMARY)
    fill.setAlpha(50)
    path = _area(points, bottom)
    painter.fillPath(path, fill)
    painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1.5))
    painter.drawPolyline(points)


# ── Check image ──────────────────────────────────────────────────────────


class HistogramView(Chart):
    """How many pixels have each signal, on a log scale; the saturated end in red."""

    def __init__(self, bins: int, parent: QWidget | None = None) -> None:
        super().__init__(170, grows=True, parent=parent)
        self._counts = np.zeros(bins)
        self._saturated = 0

    def set_counts(self, counts: np.ndarray, saturated: int) -> None:
        self._counts, self._saturated = counts, saturated
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        logs = np.log10(self._counts + 1)
        top = math.ceil(float(logs.max()) or 1.0)
        axes = self.axes = Axes(
            area, (0.0, 1.0), (0.0, top), "signal (0 background · 1 full scale)", "pixels"
        )
        axes.draw(
            painter,
            y_ticks=[(p, _label(10.0**p)) for p in range(0, top + 1, max(1, top // _TICKS))],
        )
        width = axes.plot.width() / len(logs)
        for i, value in enumerate(logs):
            last = i == len(logs) - 1
            color = QColor(
                Colors.ACCENT_DANGER if last and self._saturated else Colors.ACCENT_PRIMARY
            )
            color.setAlpha(200)
            y = axes.y(float(value))
            painter.fillRect(
                QRectF(axes.plot.left() + i * width, y, max(width - 1, 1), axes.plot.bottom() - y),
                color,
            )
        if self.marker is not None:
            axes.mark(painter, self.marker, f"here {self.marker:.2f}")


# ── Straighten ───────────────────────────────────────────────────────────


class LoupeView(Chart):
    """One band row of the image, stretched vertically, with a level line through it."""

    def __init__(self, height: int, parent: QWidget | None = None) -> None:
        super().__init__(height, parent=parent)
        self._image: np.ndarray | None = None

    def set_rows(self, image: np.ndarray | None) -> None:
        self._image = image
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        if self._image is None:
            return
        image = pixmap(self._image)
        painter.drawPixmap(area, image, QRectF(image.rect()))
        painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1.5))
        middle = area.center().y()
        painter.drawLine(QPointF(area.left(), middle), QPointF(area.right(), middle))


class HeightsView(Chart):
    """The busiest band row's height in each lane: a flat line means the blot is level."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(150, grows=True, parent=parent)
        self._offsets: list[float] = []

    def set_offsets(self, offsets: list[float]) -> None:
        self._offsets = offsets
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        if len(self._offsets) < 2:  # noqa: PLR2004 - a slope needs two lanes
            self.empty(painter, area, "Bands are found after straightening")
            return
        reach = max(3.0, max(abs(v) for v in self._offsets) * 1.2)
        count = len(self._offsets)
        axes = self.axes = Axes(
            area, (0.5, count + 0.5), (-reach, reach), "lane", "px from the middle"
        )
        axes.draw(painter, x_ticks=[(i + 1, str(i + 1)) for i in range(count)])
        painter.setPen(QPen(QColor(Colors.ACCENT_PRIMARY), 1, Qt.PenStyle.DashLine))
        painter.drawLine(
            QPointF(axes.plot.left(), axes.y(0)), QPointF(axes.plot.right(), axes.y(0))
        )
        spread = max(self._offsets) - min(self._offsets)
        level = spread <= 3  # noqa: PLR2004 - within 3 px reads as level
        painter.setBrush(QColor(Colors.ACCENT_SUCCESS if level else Colors.ACCENT_WARNING))
        painter.setPen(Qt.PenStyle.NoPen)
        for i, value in enumerate(self._offsets):
            painter.drawEllipse(QPointF(axes.x(i + 1), axes.y(value)), 4, 4)
        painter.setPen(QPen(_ink()))
        text = "level" if level else f"{spread:.0f} px between the highest and lowest band"
        painter.drawText(
            axes.plot.adjusted(4, 2, 0, 0),
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
            text,
        )
        axes.mark(painter, self.marker)


# ── Find lanes ───────────────────────────────────────────────────────────


class AcrossView(Chart):
    """The selected lane's signal from left to right (image columns), its frame's edges dashed."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(150, grows=True, parent=parent)
        self._values = np.zeros(0)
        self._start = 0
        self._edges: tuple[float, float] = (0.0, 0.0)

    def set_profile(self, values: np.ndarray, start: int, edges: tuple[float, float]) -> None:
        """`values` from image column `start` on; `edges` in image columns."""
        self._values, self._start, self._edges = values, start, edges
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        values = self._values
        if len(values) < 2:  # noqa: PLR2004 - a line needs two points
            self.empty(painter, area, "Click a lane to check its edges")
            return
        low, high = float(values.min()), float(values.max())
        end = self._start + len(values) - 1
        axes = self.axes = Axes(
            area, (self._start, end), (low, high + (high - low) * 0.08), "x (px)", "signal"
        )
        axes.draw(painter)
        points = [QPointF(axes.x(self._start + i), axes.y(float(v))) for i, v in enumerate(values)]
        _fill_line(painter, points, axes.plot.bottom())
        painter.setPen(QPen(QColor(Colors.ACCENT_WARNING), 1.2, Qt.PenStyle.DashLine))
        for edge in self._edges:
            painter.drawLine(
                QPointF(axes.x(edge), axes.plot.top()), QPointF(axes.x(edge), axes.plot.bottom())
            )
        if self.marker is not None and self._start <= self.marker <= end:
            value = float(values[int(round(self.marker)) - self._start])
            axes.mark(painter, self.marker, f"x {self.marker:.0f} · {value:.3f}")


# ── Normalise ────────────────────────────────────────────────────────────


class LoadingView(Chart):
    """How much each lane was loaded, relative to the average: what results are divided by."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(150, grows=True, parent=parent)
        self._bars: list[tuple[str, float, bool]] = []  # (lane name, × the mean, saturated)
        self._title = ""
        self.highlight: int | None = None  # the bar under the pointer

    def set_bars(self, bars: list[tuple[str, float, bool]], title: str) -> None:
        self._bars, self._title = bars, title
        self.update()

    def draw(self, painter: QPainter, area: QRectF) -> None:
        finite = [v for _, v, _ in self._bars if math.isfinite(v)]
        if not finite:
            self.empty(painter, area, "Choose what to normalise by to see each lane's loading")
            return
        count = len(self._bars)
        top = max(1.25, max(finite) * 1.15)
        axes = self.axes = Axes(area, (0.5, count + 0.5), (0.0, top), self._title, "× the average")
        axes.draw(painter, x_ticks=[(i + 1, name) for i, (name, _, _) in enumerate(self._bars)])
        painter.setPen(QPen(QColor(Colors.FG_SECONDARY), 1, Qt.PenStyle.DashLine))
        painter.drawLine(
            QPointF(axes.plot.left(), axes.y(1)), QPointF(axes.plot.right(), axes.y(1))
        )
        slot = axes.plot.width() / count
        for i, (_, value, saturated) in enumerate(self._bars):
            if not math.isfinite(value):
                continue
            color = QColor(Colors.ACCENT_WARNING if saturated else Colors.ACCENT_PRIMARY)
            color.setAlpha(255 if i == self.highlight else 190)
            centre = axes.x(i + 1)
            painter.fillRect(
                QRectF(
                    centre - slot * 0.3,
                    axes.y(value),
                    slot * 0.6,
                    axes.plot.bottom() - axes.y(value),
                ),
                color,
            )
            painter.setPen(QPen(_ink()))
            painter.drawText(
                QRectF(centre - slot / 2, axes.y(value) - 14, slot, 13),
                Qt.AlignmentFlag.AlignHCenter,
                f"{value:.2f}",
            )
