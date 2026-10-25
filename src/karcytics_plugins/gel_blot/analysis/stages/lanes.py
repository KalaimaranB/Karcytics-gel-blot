"""Lane finders: where the lanes are on the measured signal."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray

from ..lane_detection import create_equal_lanes, detect_lanes_projection
from ..lane_finding import EDGE_SHARE, find_lanes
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
        """Lanes inside `roi`; `count` lanes when given (from the plan or the user).

        `signal` is NaN where a turn added empty corners.
        """
        ...


LANE_FINDERS: Registry[LaneFinder] = Registry("lanes")


def _within(found: list, roi: Rect) -> LaneGeometry:
    lanes = tuple(Lane(roi.x + lane.x_start, roi.x + lane.x_end) for lane in found)
    return LaneGeometry(lanes, roi.y, roi.bottom)


class ProfileLanes:
    id = "profile"
    label = "Lane profile"
    summary = (
        "Finds lane-shaped hills in the column profile, spaced like the comb, and puts each "
        "edge where the signal falls back towards the background. Copes with uneven lighting "
        "and faint lanes."
    )
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return [
            _COUNT,
            Param(
                "edge",
                "Lane edge",
                "float",
                EDGE_SHARE * 100,
                5,
                60,
                unit="%",
                help="Where an edge goes: the share of the lane's height above background the "
                "profile has fallen to. Lower gives wider lanes.",
            ),
        ]

    def find(
        self, signal: NDArray[np.float64], roi: Rect, count: int | None, params: dict[str, Any]
    ) -> LaneGeometry:
        view = signal[roi.y : roi.bottom, roi.x : roi.right]
        share = float(params.get("edge", EDGE_SHARE * 100)) / 100
        found = find_lanes(view, count, share)
        lanes = tuple(Lane(roi.x + left, roi.x + right) for left, right in found)
        return LaneGeometry(lanes, roi.y, roi.bottom)

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Lanes were located as peaks of the background-corrected column profile after a "
            "morphological top-hat, spaced by the profile's autocorrelation, with edges where the "
            "profile fell to a set share of each lane's height",
            parameters={"edge": f"{params.get('edge', EDGE_SHARE * 100):g}%"},
        )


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
        view = np.nan_to_num(signal[roi.y : roi.bottom, roi.x : roi.right])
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


LANE_FINDERS.register(ProfileLanes())
LANE_FINDERS.register(ProjectionLanes())
LANE_FINDERS.register(EqualLanes())
