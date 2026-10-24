"""Background under a lane profile, subtracted before bands are found and integrated."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray

from ..peak_analysis import rolling_ball_baseline
from .registry import Method, Registry


class Background(Method, Protocol):
    def estimate(self, profile: NDArray[np.float64], params: dict[str, Any]) -> NDArray[np.float64]:
        """The background level at every row of `profile`."""
        ...


BACKGROUNDS: Registry[Background] = Registry("background")


def auto_radius(length: int) -> int:
    """The window used when the radius is Auto: 40 % of the lane's height, 15–300 px."""
    return int(np.clip(length * 0.40, 15, 300))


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

    def estimate(self, profile: NDArray[np.float64], params: dict[str, Any]) -> NDArray[np.float64]:
        radius = int(params.get("radius", 0)) or auto_radius(len(profile))
        return rolling_ball_baseline(profile, radius=radius, mode="floor")

    def describe(self, params: dict[str, Any]) -> MethodStep:
        radius = int(params.get("radius", 0))
        return MethodStep(
            "Lane background was estimated as a smoothed rolling minimum of the profile",
            parameters={"radius": f"{radius} px" if radius else "40 % of lane height"},
        )


class NoBackground:
    id = "none"
    label = "None"
    summary = "Integrates all signal above zero. Only for images whose background is already zero."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return []

    def estimate(self, profile: NDArray[np.float64], params: dict[str, Any]) -> NDArray[np.float64]:
        return np.zeros_like(profile)

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("No background was subtracted")


BACKGROUNDS.register(RollingMinimum())
BACKGROUNDS.register(NoBackground())
