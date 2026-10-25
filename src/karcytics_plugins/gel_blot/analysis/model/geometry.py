"""Where things are on the measured image: rectangles, lanes and the lane layout.

Coordinates are pixels of the *measured* image (the raw image after its
orientation), x to the right and y down. Lanes are vertical strips; they
need not touch, so a gap between two lanes is simply space no lane covers.
Every editing operation returns a new geometry and leaves an impossible
edit (a lane narrower than ``min_width``) as a no-op.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Protocol

#: The narrowest lane an edit may leave behind, in pixels.
MIN_LANE_WIDTH = 10


@dataclass(frozen=True)
class Rect:
    """An axis-aligned rectangle; ``right`` and ``bottom`` are exclusive."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    def clipped(self, shape: tuple[int, ...]) -> Rect:
        """This rectangle limited to an image of `shape` (rows, columns, …)."""
        h, w = shape[:2]
        x0, y0 = max(0, self.x), max(0, self.y)
        x1, y1 = min(w, self.right), min(h, self.bottom)
        return Rect(x0, y0, max(0, x1 - x0), max(0, y1 - y0))

    @classmethod
    def full(cls, shape: tuple[int, ...]) -> Rect:
        return cls(0, 0, shape[1], shape[0])

    def to_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Rect:
        return cls(int(data["x"]), int(data["y"]), int(data["width"]), int(data["height"]))


@dataclass(frozen=True)
class Lane:
    """One lane: the columns from ``left`` (inclusive) to ``right`` (exclusive)."""

    left: int
    right: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def centre(self) -> float:
        return (self.left + self.right) / 2


class Geometry(Protocol):
    """Numbered regions on the measured image (lanes now, dot-blot grids later)."""

    def __len__(self) -> int: ...

    def region(self, index: int) -> Rect: ...


@dataclass(frozen=True)
class LaneGeometry:
    """Straight lanes, left to right, all spanning rows ``top`` to ``bottom``."""

    lanes: tuple[Lane, ...] = ()
    top: int = 0
    bottom: int = 0

    def __len__(self) -> int:
        return len(self.lanes)

    def region(self, index: int) -> Rect:
        lane = self.lanes[index]
        return Rect(lane.left, self.top, lane.width, self.bottom - self.top)

    def lane_at(self, x: float) -> int | None:
        """The lane covering column `x`, or None over a gap or the margin."""
        for i, lane in enumerate(self.lanes):
            if lane.left <= x < lane.right:
                return i
        return None

    @property
    def width(self) -> int:
        """The lanes' common width (their median, should they differ)."""
        widths = sorted(lane.width for lane in self.lanes)
        return widths[len(widths) // 2] if widths else 0

    def with_width(self, width: int, right: int | None = None) -> LaneGeometry:
        """Every lane `width` columns wide, centred where it was.

        Lanes are compared lane by lane, so each is measured over the same
        width (the band boxes are as wide as each other). The width never
        lets two lanes overlap, and lanes stay inside 0 … `right`.
        """
        if not self.lanes:
            return self
        centres = [lane.centre for lane in self.lanes]
        pitch = min((b - a for a, b in zip(centres, centres[1:], strict=False)), default=width)
        width = max(MIN_LANE_WIDTH, min(int(width), int(pitch)))
        lanes = []
        for centre in centres:
            left = int(round(centre - width / 2))
            left = max(0, left if right is None else min(left, right - width))
            lanes.append(Lane(left, left + width))
        return replace(self, lanes=tuple(lanes))

    def resized(self, index: int, side: str, x: int) -> LaneGeometry:
        """Lane `index`'s ``"left"`` or ``"right"`` edge dragged to `x`, its other edge kept;
        every other lane takes its new width, about its own centre.
        """
        if not 0 <= index < len(self.lanes) or side not in ("left", "right"):
            return self
        lane = self.lanes[index]
        width = abs((lane.right if side == "left" else lane.left) - x)
        if width < MIN_LANE_WIDTH:
            return self
        moved = Lane(x, lane.right) if side == "left" else Lane(lane.left, x)
        lanes = list(self.lanes)
        lanes[index] = moved
        return replace(self, lanes=tuple(lanes)).with_width(width)

    def uniform(self) -> LaneGeometry:
        """Every lane as wide as the median lane."""
        return self.with_width(self.width)

    # ── Edits ────────────────────────────────────────────────────────────

    def _with(self, lanes: list[Lane]) -> LaneGeometry:
        return replace(self, lanes=tuple(sorted(lanes, key=lambda lane: lane.left)))

    def split(self, x: int, min_width: int = MIN_LANE_WIDTH) -> LaneGeometry:
        """Split the lane under `x` into two lanes that meet at `x`."""
        i = self.lane_at(x)
        if i is None:
            return self
        lane = self.lanes[i]
        if x - lane.left < min_width or lane.right - x < min_width:
            return self
        lanes = list(self.lanes)
        lanes[i : i + 1] = [Lane(lane.left, x), Lane(x, lane.right)]
        return self._with(lanes)

    def merge(self, index: int) -> LaneGeometry:
        """Merge lane `index` with the lane to its right."""
        if not 0 <= index < len(self.lanes) - 1:
            return self
        left, right = self.lanes[index], self.lanes[index + 1]
        lanes = list(self.lanes)
        lanes[index : index + 2] = [Lane(left.left, right.right)]
        return self._with(lanes)

    def gap(self, x: int, width: int = 20, min_width: int = MIN_LANE_WIDTH) -> LaneGeometry:
        """Cut a `width`-pixel gap centred on `x` out of the lane under it."""
        i = self.lane_at(x)
        if i is None or width < 2:
            return self
        lane = self.lanes[i]
        gap_left, gap_right = x - width // 2, x - width // 2 + width
        if gap_left - lane.left < min_width or lane.right - gap_right < min_width:
            return self
        lanes = list(self.lanes)
        lanes[i : i + 1] = [Lane(lane.left, gap_left), Lane(gap_right, lane.right)]
        return self._with(lanes)

    def remove(self, index: int) -> LaneGeometry:
        if not 0 <= index < len(self.lanes):
            return self
        return self._with([lane for i, lane in enumerate(self.lanes) if i != index])

    def move_edge(
        self, index: int, side: str, x: int, min_width: int = MIN_LANE_WIDTH
    ) -> LaneGeometry:
        """Move lane `index`'s ``"left"`` or ``"right"`` edge to `x`, never past a neighbour.

        Edges two lanes share move together, so dragging a boundary between
        touching lanes resizes both.
        """
        if not 0 <= index < len(self.lanes) or side not in ("left", "right"):
            return self
        lanes = list(self.lanes)
        lane = lanes[index]
        if side == "left":
            neighbour = lanes[index - 1] if index > 0 else None
            shared = neighbour is not None and neighbour.right == lane.left
            low = (
                neighbour.left + min_width
                if shared and neighbour
                else (neighbour.right if neighbour else 0)
            )
            x = max(low, min(x, lane.right - min_width))
            lanes[index] = Lane(x, lane.right)
            if shared and neighbour:
                lanes[index - 1] = Lane(neighbour.left, x)
        else:
            neighbour = lanes[index + 1] if index + 1 < len(lanes) else None
            shared = neighbour is not None and neighbour.left == lane.right
            high = (
                neighbour.right - min_width
                if shared and neighbour
                else (neighbour.left if neighbour else x)
            )
            x = min(high, max(x, lane.left + min_width))
            lanes[index] = Lane(lane.left, x)
            if shared and neighbour:
                lanes[index + 1] = Lane(x, neighbour.right)
        return self._with(lanes)

    # ── Persistence ──────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        return {
            "lanes": [[lane.left, lane.right] for lane in self.lanes],
            "top": self.top,
            "bottom": self.bottom,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LaneGeometry:
        lanes = tuple(Lane(int(a), int(b)) for a, b in data.get("lanes", []))
        return cls(lanes, int(data.get("top", 0)), int(data.get("bottom", 0)))
