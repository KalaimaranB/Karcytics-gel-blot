"""Normalisers: a factor per lane that corrects for how much was loaded."""

from __future__ import annotations

from typing import Any, Protocol

import pandas as pd
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param

from .registry import Method, Registry


class Normalizer(Method, Protocol):
    def factors(
        self, bands: pd.DataFrame, loading_target: str, params: dict[str, Any]
    ) -> dict[int, float]:
        """Each lane's loading measure (results are divided by it), from the band table."""
        ...


NORMALIZERS: Registry[Normalizer] = Registry("normalize")


class LoadingTarget:
    id = "loading_target"
    label = "Loading control"
    summary = (
        "Divides each lane's target by its loading control (β-actin, GAPDH, …) in the same lane."
    )
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return []

    def factors(
        self, bands: pd.DataFrame, loading_target: str, params: dict[str, Any]
    ) -> dict[int, float]:
        if not loading_target or bands.empty:
            return {}
        rows = bands[bands["target"] == loading_target]
        return {int(lane): float(area) for lane, area in rows.groupby("lane")["area"].sum().items()}

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("Each target was normalised to the loading control in the same lane")


class NoNormalization:
    id = "none"
    label = "None"
    summary = "Reports band signal as measured."
    citations: tuple[str, ...] = ()

    def parameters(self) -> list[Param]:
        return []

    def factors(
        self, bands: pd.DataFrame, loading_target: str, params: dict[str, Any]
    ) -> dict[int, float]:
        return {}

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("Band signals were not normalised")


NORMALIZERS.register(LoadingTarget())
NORMALIZERS.register(NoNormalization())
