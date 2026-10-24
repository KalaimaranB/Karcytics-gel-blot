"""Lane finders: where the lanes are on the measured signal."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray

from ..lane_detection import create_equal_lanes, detect_lanes_projection
from ..model.geometry import Lane, LaneGeometry, Rect
from .registry import Method, Registry

_COUNT = Param(
    "count",
    "Number of lanes",
    "int",
    0,
    0,
    60,
    special_value_text="Auto",
    help="How many lanes the gel has. Auto counts them; the loading plan's lane count is used when it has one.",
)


class LaneFinder(Method, Protocol):
    def find(
        self, signal: NDArray[np.float64], roi: Rect, count: int | None, params: dict[str, Any]
    ) -> LaneGeometry:
        """Lanes inside `roi`; `count` lanes when given (from the plan or the user)."""
        ...


LANE_FINDERS: Registry[LaneFinder] = Registry("lanes")


def _within(found: list, roi: Rect) -> LaneGeometry:
    lanes = tuple(Lane(roi.x + lane.x_start, roi.x + lane.x_end) for lane in found)
    return LaneGeometry(lanes, roi.y, roi.bottom)


class ProjectionLanes:
    id = "projection"
    label = "Band projection"
    summary = "Finds lanes where the darkest band cores pile up when the image is projected onto its width."
    citations: tuple[str, ...] = ("otsu1979",)

    def parameters(self) -> list[Param]:
        return [_COUNT]

    def find(
        self, signal: NDArray[np.float64], roi: Rect, count: int | None, params: dict[str, Any]
    ) -> LaneGeometry:
        view = signal[roi.y : roi.bottom, roi.x : roi.right]
        # The original finder reads dark bands on a light membrane.
        return _within(detect_lanes_projection(1.0 - view, num_lanes=count or None), roi)

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Lanes were located from the column projection of band cores thresholded with Otsu's method",
            self.citations,
        )


class EqualLanes:
    id = "equal"
    label = "Evenly spaced"
    summary = "Divides the region into equal lanes. Use when the gel has a known, regular comb."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return [
            Param("count", "Number of lanes", "int", 10, 1, 60, help="How many lanes the gel has."),
            Param(
                "margin",
                "Side margin",
                "float",
                2.0,
                0,
                25,
                unit="%",
                help="Space left at each side.",
            ),
        ]

    def find(
        self, signal: NDArray[np.float64], roi: Rect, count: int | None, params: dict[str, Any]
    ) -> LaneGeometry:
        n = count or int(params.get("count", 10))
        found = create_equal_lanes(
            (roi.height, roi.width), n, float(params.get("margin", 2.0)) / 100
        )
        return _within(found, roi)

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Lanes were set at equal spacing", parameters={"lanes": params.get("count")}
        )


LANE_FINDERS.register(ProjectionLanes())
LANE_FINDERS.register(EqualLanes())
