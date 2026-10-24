"""Integrators: how much signal a band holds."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray

from .registry import Method, Registry


class Integrator(Method, Protocol):
    def integrate(
        self, corrected: NDArray[np.float64], top: int, bottom: int, params: dict[str, Any]
    ) -> float:
        """The band's signal over rows [top, bottom) of the corrected profile."""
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

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("Band signal was summed over each band's window above the background")


INTEGRATORS.register(WindowSum())
