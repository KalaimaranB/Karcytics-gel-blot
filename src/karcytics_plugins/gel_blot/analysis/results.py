"""Band table → results: normalised values and fold changes, one row per lane × target."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .model.membrane import Normalization
from .model.plan import LaneKind, LoadingPlan
from .quantify import BandTable, LaneTotals
from .stages.normalize import LoadingInputs, Normalizer

#: Lanes that never get a result: they hold no sample.
_NO_RESULT = (LaneKind.LADDER, LaneKind.BLANK)


@dataclass
class ResultTable:
    """Per lane × target: area, loading measure, normalised value, fold change and flags.

    ``fold_change`` compares each lane with the control lane *for the same
    target*. ``saturated`` is set when the band or its loading control
    clipped: the value is then a bound, shown with ≥ or ≤.
    """

    frame: pd.DataFrame

    @classmethod
    def build(
        cls,
        bands: BandTable,
        plan: LoadingPlan,
        normalization: Normalization,
        normalizer: Normalizer,
        params: dict[str, Any],
        totals: LaneTotals | None = None,
    ) -> ResultTable:
        """`totals` are the whole-lane totals of a total-protein image, when there is one."""
        frame = bands.frame
        if frame.empty:
            return cls(pd.DataFrame(columns=_columns(plan)))
        per = (
            frame.groupby(["lane", "target"], sort=True)
            .agg(area=("area", "sum"), saturated=("saturated", "any"), named=("named", "first"))
            .reset_index()
        )
        target = normalization.loading_target if normalizer.needs_target else ""
        lane_totals = totals.values if totals else {}
        samples = tuple(i for i in sorted(lane_totals) if plan.spec(i).kind not in _NO_RESULT)
        inputs = LoadingInputs(frame, target, lane_totals, samples)
        factors = normalizer.factors(inputs, params)
        if normalizer.needs_target:
            loading_clipped = set(
                frame[(frame["target"] == target) & frame["saturated"]]["lane"].tolist()
            )
        else:
            loading_clipped = set(totals.clipped) if totals else set()
        # Until a loading measure is there, values are reported as measured.
        uses_loading = normalizer.id != "none" and (
            bool(target) if normalizer.needs_target else bool(factors)
        )
        records = []
        for row in per.itertuples(index=False):
            lane = int(row.lane)
            spec = plan.spec(lane)
            if spec.kind in _NO_RESULT:
                continue
            loading = factors.get(lane, np.nan) if uses_loading else 1.0
            normalized = row.area / loading if loading and not np.isnan(loading) else np.nan
            flags = []
            if row.saturated:
                flags.append("saturated")
            if lane in loading_clipped:
                flags.append("loading control saturated")
            if uses_loading and np.isnan(loading):
                flags.append("no loading control")
            records.append(
                {
                    "lane": lane,
                    "lane_name": plan.lane_name(lane),
                    "kind": spec.kind.value,
                    "replicate": spec.replicate,
                    **{f: spec.factor(f) for f in plan.factor_names},
                    "target": row.target,
                    "named": bool(row.named),
                    "area": float(row.area),
                    "loading": float(loading),
                    "normalized": float(normalized),
                    "saturated": bool(row.saturated or lane in loading_clipped),
                    "flags": "; ".join(flags),
                }
            )
        out = pd.DataFrame(records, columns=[c for c in _columns(plan) if c != "fold_change"])
        out["fold_change"] = _fold_change(out, normalization.control_lane)
        if normalization.control_lane is not None and not out.empty:
            missing = out["fold_change"].isna() & out["normalized"].notna()
            out.loc[missing, "flags"] = [
                "; ".join(f for f in (flags, "no measurable band in the control lane") if f)
                for flags in out.loc[missing, "flags"]
            ]
        return cls(out[_columns(plan)])


def _columns(plan: LoadingPlan) -> list[str]:
    return [
        "lane", "lane_name", "kind", "replicate", *plan.factor_names, "target", "named",
        "area", "loading", "normalized", "fold_change", "saturated", "flags",
    ]  # fmt: skip


def _fold_change(results: pd.DataFrame, control_lane: int | None) -> pd.Series:
    if control_lane is None or results.empty:
        return pd.Series(np.nan, index=results.index, dtype=float)
    control = results[results["lane"] == control_lane].set_index("target")["normalized"]
    reference = results["target"].map(control)
    return (results["normalized"] / reference).where(reference > 0)
