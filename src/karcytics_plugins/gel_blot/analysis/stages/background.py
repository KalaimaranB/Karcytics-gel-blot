"""Background under a lane profile, subtracted before bands are found and integrated."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray
from scipy.ndimage import grey_opening, uniform_filter1d

from ..baselines import als_baseline
from ..peak_analysis import rolling_ball_baseline
from .registry import Method, Registry

#: The membrane's signal just outside a lane, per row (NaN where there is no room beside it).
Beside = NDArray[np.float64] | None


class Background(Method, Protocol):
    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        """The background level at every row of `profile`; `beside` is the membrane next to the
        lane, row by row, for methods that read it.
        """
        ...


BACKGROUNDS: Registry[Background] = Registry("background")


def auto_radius(length: int) -> int:
    """The window used when the radius is Auto: 40 % of the lane's height, 15–300 px."""
    return int(np.clip(length * 0.40, 15, 300))


def _radius_param(help_extra: str = "") -> Param:
    return Param(
        "radius",
        "Window radius",
        "int",
        0,
        0,
        300,
        unit="px",
        special_value_text="Auto",
        help="Half the window the background is taken from. Larger than the widest band. "
        "Auto uses 40 % of the lane height." + help_extra,
    )


class RollingBall:
    """A morphological opening of the profile: the highest curve a flat window rolled under
    it can reach (Sternberg's rolling ball, in one dimension with a flat ball).

    Unlike a rolling minimum it follows a straight slope exactly, so a background that
    rises down the lane is taken off whole, not left under every band.
    """

    id = "rolling_ball"
    label = "Rolling ball"
    summary = "Rolls a window under the profile; follows slopes and slow changes, never cuts into bands narrower than it."
    citations: tuple[str, ...] = ("sternberg1983",)

    def parameters(self) -> list[Param]:
        return [_radius_param()]

    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        radius = int(params.get("radius", 0)) or auto_radius(len(profile))
        opened = grey_opening(profile, size=2 * radius + 1, mode="nearest")
        # Noise makes the opening follow the lows of the noise; a short smooth evens that out
        # without reaching into the bands (it is far narrower than the window).
        return np.minimum(
            uniform_filter1d(opened, size=max(3, radius // 4), mode="nearest"), profile.max()
        )

    def describe(self, params: dict[str, Any]) -> MethodStep:
        radius = int(params.get("radius", 0))
        return MethodStep(
            "Lane background was estimated with a rolling ball (a morphological opening of the "
            "profile)",
            self.citations,
            {"radius": f"{radius} px" if radius else "40 % of lane height"},
        )


class AsymmetricLeastSquares:
    """A smooth curve fitted under the profile: bands barely pull on it, background pulls fully."""

    id = "als"
    label = "Smooth curve (ALS)"
    summary = (
        "Fits a smooth curve under the profile; follows curved backgrounds that a window can't."
    )
    citations: tuple[str, ...] = ("eilers2005",)

    def parameters(self) -> list[Param]:
        return [
            Param(
                "stiffness",
                "Widest band kept whole",
                "int",
                0,
                0,
                400,
                unit="px",
                special_value_text="Auto",
                help="The curve bends only over lengths longer than this, so bands up to this "
                "wide stay above it. Auto uses 25 % of the lane height.",
            ),
            Param(
                "asymmetry",
                "Pull of the bands",
                "float",
                0.01,
                0.0001,
                0.2,
                0.005,
                advanced=True,
                help="How much the signal above the curve pulls it up. Smaller keeps the curve "
                "lower under the bands.",
            ),
        ]

    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        width = int(params.get("stiffness", 0)) or max(10, int(len(profile) * 0.25))
        return als_baseline(profile, float(width) ** 4, float(params.get("asymmetry", 0.01)))

    def describe(self, params: dict[str, Any]) -> MethodStep:
        width = int(params.get("stiffness", 0))
        return MethodStep(
            "Lane background was estimated by asymmetric least squares smoothing",
            self.citations,
            {"smoothness": f"{width} px" if width else "25 % of lane height"},
        )


class RollingMinimum:
    id = "rolling_minimum"
    label = "Rolling minimum"
    summary = "The lowest signal within a window around each row, smoothed. Follows slow background changes."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return [
            Param(
                "radius",
                "Window radius",
                "int",
                0,
                0,
                300,
                unit="px",
                special_value_text="Auto",
                help="Half the window the background is taken from. Larger than the widest band. "
                "Auto uses 40 % of the lane height.",
            )
        ]

    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        radius = int(params.get("radius", 0)) or auto_radius(len(profile))
        return rolling_ball_baseline(profile, radius=radius, mode="floor")

    def describe(self, params: dict[str, Any]) -> MethodStep:
        radius = int(params.get("radius", 0))
        return MethodStep(
            "Lane background was estimated as a smoothed rolling minimum of the profile",
            parameters={"radius": f"{radius} px" if radius else "40 % of lane height"},
        )


class LaneEdges:
    """The bare membrane beside the lane, row by row: what the lane would read with no protein."""

    id = "lane_edges"
    label = "Lane edges"
    summary = (
        "Reads the bare membrane just left and right of the lane on every row. Follows any "
        "background, however it changes down the lane, as long as there is membrane between lanes."
    )
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return [
            Param(
                "smooth",
                "Smooth over",
                "int",
                15,
                1,
                101,
                unit="rows",
                help="The membrane beside the lane is averaged over this many rows against noise.",
            )
        ]

    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        if beside is None or not np.isfinite(beside).any():
            return RollingBall().estimate(profile, {"radius": 0})  # no room beside the lane
        rows = np.arange(len(profile))
        known = np.isfinite(beside)
        filled = np.interp(rows, rows[known], beside[known])
        level = uniform_filter1d(filled, size=max(1, int(params.get("smooth", 15))), mode="nearest")
        return np.minimum(level, profile.max())

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Lane background was read from the membrane just outside each lane, row by row "
            "(a rolling ball where lanes touch)",
            parameters={"smoothing": f"{params.get('smooth', 15)} rows"},
        )


class Linear:
    """A straight line from the quietest rows at the top of the lane to those at the bottom."""

    id = "linear"
    label = "Straight line"
    summary = "A straight line from the lane's emptiest rows near the top to those near the bottom."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return [
            Param(
                "ends",
                "Ends",
                "float",
                10.0,
                2,
                40,
                unit="%",
                help="The share of the lane at each end the line's two points are taken from (their lowest).",
            )
        ]

    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        n = len(profile)
        span = max(1, int(n * float(params.get("ends", 10.0)) / 100))
        smooth = uniform_filter1d(profile, size=5, mode="nearest")
        top = int(np.argmin(smooth[:span]))
        bottom = n - span + int(np.argmin(smooth[n - span :]))
        if bottom <= top:
            return np.full(n, float(np.min(smooth)))
        slope = (smooth[bottom] - smooth[top]) / (bottom - top)
        line = smooth[top] + slope * (np.arange(n) - top)
        return np.minimum(line, profile.max())

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Lane background was a straight line between the lowest points near each end of the lane",
            parameters={"ends": f"{params.get('ends', 10.0)} %"},
        )


class NoBackground:
    id = "none"
    label = "None"
    summary = "Integrates all signal above zero. Only for images whose background is already zero."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return []

    def estimate(
        self, profile: NDArray[np.float64], params: dict[str, Any], beside: Beside = None
    ) -> NDArray[np.float64]:
        return np.zeros_like(profile)

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("No background was subtracted")


BACKGROUNDS.register(RollingBall())  # the default: it follows a sloped background
BACKGROUNDS.register(AsymmetricLeastSquares())
BACKGROUNDS.register(LaneEdges())
BACKGROUNDS.register(Linear())
BACKGROUNDS.register(RollingMinimum())
BACKGROUNDS.register(NoBackground())
