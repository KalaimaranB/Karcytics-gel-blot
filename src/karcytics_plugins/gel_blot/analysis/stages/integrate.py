"""Integrators: how much signal a band holds."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray

from .. import peak_fit
from .registry import Method, Registry

#: A band in one lane for ``integrate_lane``: (peak, top, bottom) rows of the corrected profile.
Window = tuple[int, int, int]


class Integrator(Method, Protocol):
    def integrate(
        self, corrected: NDArray[np.float64], top: int, bottom: int, params: dict[str, Any]
    ) -> float:
        """The band's signal over rows [top, bottom) of the corrected profile."""
        ...

    def integrate_lane(
        self, corrected: NDArray[np.float64], windows: list[Window], params: dict[str, Any]
    ) -> list[float]:
        """Every band of one lane at once (an integrator may need the neighbours)."""
        ...


INTEGRATORS: Registry[Integrator] = Registry("integrate")


class WindowSum:
    id = "window"
    label = "Sum over the window"
    summary = "Adds up the background-corrected signal over the band's window."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return []

    def integrate(
        self, corrected: NDArray[np.float64], top: int, bottom: int, params: dict[str, Any]
    ) -> float:
        return float(np.sum(np.maximum(corrected[max(0, top) : bottom], 0.0)))

    def integrate_lane(
        self, corrected: NDArray[np.float64], windows: list[Window], params: dict[str, Any]
    ) -> list[float]:
        return [self.integrate(corrected, top, bottom, params) for _, top, bottom in windows]

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("Band signal was summed over each band's window above the background")


class PeakFit:
    id = "peak_fit"
    label = "Fit peaks"
    summary = (
        "Fits one Gaussian peak per band, touching bands together, and gives each band its own "
        "peak's area. For close pairs (doublets) that a window cut between them would share out wrongly."
    )
    citations: tuple[str, ...] = ("scipy2020",)

    def parameters(self) -> list[Param]:
        return []

    def integrate(
        self, corrected: NDArray[np.float64], top: int, bottom: int, params: dict[str, Any]
    ) -> float:
        window = corrected[max(0, top) : bottom]
        peak = max(0, top) + int(np.argmax(window)) if window.size else top
        return self.integrate_lane(corrected, [(peak, top, bottom)], params)[0]

    def integrate_lane(
        self, corrected: NDArray[np.float64], windows: list[Window], params: dict[str, Any]
    ) -> list[float]:
        return peak_fit.fit_areas(corrected, windows) if windows else []

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Band signal was the area of a Gaussian peak fitted to each band by least squares "
            "(scipy.optimize.least_squares), touching bands fitted together",
            self.citations,
        )


INTEGRATORS.register(WindowSum())
INTEGRATORS.register(PeakFit())
