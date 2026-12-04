"""Marking a photo's four membrane corners by hand: four clicks on the photo as it was taken."""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from ...analysis.session import BlotSession
from .bench.bench import Bench
from .bench.blot_canvas import Tool

_CORNERS = 4


def order_corners(points: list[tuple[float, float]]) -> tuple[tuple[float, float], ...]:
    """Four clicked points as top-left, top-right, bottom-right, bottom-left (around their middle)."""
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    around = sorted(points, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))  # clockwise on screen
    start = min(range(_CORNERS), key=lambda i: around[i][0] + around[i][1])  # the top-left
    return tuple(around[(start + k) % _CORNERS] for k in range(_CORNERS))


class CornerMarker:
    """While active, the canvas shows the prepared photo as taken and four clicks square it up.

    `prepared` says which image is being prepared; `changed(marking)` is
    called when marking starts or ends, so the presenter redraws.
    """

    def __init__(
        self,
        session: BlotSession,
        bench: Bench,
        prepared: Callable[[], int],
        changed: Callable[[bool], None],
    ) -> None:
        self._session = session
        self._bench = bench
        self._prepared = prepared
        self._changed = changed
        self._points: list[tuple[float, float]] | None = None

    @property
    def active(self) -> bool:
        return self._points is not None

    def start(self, on: bool = True) -> None:
        self._points = [] if on else None
        self._bench.canvas.set_tool(Tool.POINT if on else Tool.SELECT)
        self._bench.canvas.show_points([], pending=on)
        self._changed(on)

    def cancel(self) -> None:
        if self._points is not None:
            self._points = None
            self._bench.canvas.show_points([])

    def click(self, x: float, y: float) -> bool:
        """Take a click while marking (True), or leave it to the canvas's other users (False)."""
        if self._points is None:
            return False
        self._points.append((x, y))
        self._bench.canvas.show_points(list(self._points), pending=len(self._points) < _CORNERS)
        if len(self._points) == _CORNERS:
            corners = order_corners(self._points)
            self.start(False)
            self._session.other_images.prepare(self._prepared()).set_corners(corners)
        return True

    def show(self, index: int, shown: tuple) -> tuple:
        """Draw image `index` as the file holds it (no corners, turn or crop); the new shown key."""
        m = self._session.membrane
        raw = self._session.derive.raw_image_at(m, index)
        if raw is None or shown == ("as taken", index):
            return shown
        channel = m.images[index].channel
        grey = raw.grey(int(channel) if channel.isdigit() else channel)
        self._bench.canvas.show_image(grey, np.zeros(grey.shape, bool), keep_view=False)
        self._bench.canvas.show_regions(None, ())
        return ("as taken", index)
