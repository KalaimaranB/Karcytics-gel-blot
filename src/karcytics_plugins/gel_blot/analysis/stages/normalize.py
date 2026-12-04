"""Normalisers: a factor per lane that corrects for how much was loaded."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Protocol

import pandas as pd
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param

from .registry import Method, Registry


@dataclass
class LoadingInputs:
    """What a normaliser may read: the band table, the chosen loading control, whole-lane totals."""

    bands: pd.DataFrame
    loading_target: str = ""
    lane_totals: dict[int, float] = field(default_factory=dict)  # from a total-protein image
    sample_lanes: tuple[int, ...] = ()  # the lanes a relative factor is averaged over


class Normalizer(Method, Protocol):
    #: True when the user picks a target row to normalise by (a loading control).
    needs_target: bool

    def factors(self, inputs: LoadingInputs, params: dict[str, Any]) -> dict[int, float]:
        """Each lane's loading measure (results are divided by it)."""
        ...


NORMALIZERS: Registry[Normalizer] = Registry("normalize")


class LoadingTarget:
    id = "loading_target"
    label = "Loading control"
    summary = (
        "Divides each lane's target by its loading control (β-actin, GAPDH, …) in the same lane."
    )
    citations: tuple[str, ...] = ("taylor2013",)
    needs_target = True

    def parameters(self) -> list[Param]:
        return []

    def factors(self, inputs: LoadingInputs, params: dict[str, Any]) -> dict[int, float]:
        if not inputs.loading_target or inputs.bands.empty:
            return {}
        rows = inputs.bands[inputs.bands["target"] == inputs.loading_target]
        return {int(lane): float(area) for lane, area in rows.groupby("lane")["area"].sum().items()}

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Each target was normalised to the loading control in the same lane", self.citations
        )


class TotalProtein:
    id = "total_protein"
    label = "Total protein (whole lane)"
    summary = (
        "Divides each lane's target by all the protein in that lane, read from a total-protein "
        "stain image (Ponceau S, Coomassie, stain-free) lined up with the blot. The factor is "
        "relative to the average sample lane, so values stay in band units."
    )
    citations: tuple[str, ...] = ("pillaikastoori2020", "taylor2013")
    needs_target = False

    def parameters(self) -> list[Param]:
        return []

    def factors(self, inputs: LoadingInputs, params: dict[str, Any]) -> dict[int, float]:
        totals = inputs.lane_totals
        lanes = [lane for lane in inputs.sample_lanes or totals if lane in totals]
        values = [totals[lane] for lane in lanes if math.isfinite(totals[lane])]
        mean = sum(values) / len(values) if values else 0.0
        if mean <= 0:
            return {}
        return {lane: total / mean for lane, total in totals.items()}

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep(
            "Each target was normalised to the total protein in its lane, summed over the whole "
            "lane of the total-protein stain above the membrane background between lanes",
            self.citations,
        )


class NoNormalization:
    id = "none"
    label = "None"
    summary = "Reports band signal as measured."
    citations: tuple[str, ...] = ()
    needs_target = False

    def parameters(self) -> list[Param]:
        return []

    def factors(self, inputs: LoadingInputs, params: dict[str, Any]) -> dict[int, float]:
        return {}

    def describe(self, params: dict[str, Any]) -> MethodStep:
        return MethodStep("Band signals were not normalised")


NORMALIZERS.register(LoadingTarget())
NORMALIZERS.register(TotalProtein())
NORMALIZERS.register(NoNormalization())
