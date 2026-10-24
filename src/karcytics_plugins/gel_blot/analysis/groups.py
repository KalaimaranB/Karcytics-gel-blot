"""Groups of lanes made from the loading plan's factors, and each group's summary.

A group is every sample lane with the same factor levels ("LPS +"). Its
summary is descriptive: n, mean, SD, SEM, the 95 % confidence interval of
the mean and the CV, plus the ratio of its mean to the reference group's.
Statistical tests between groups arrive with the SDK statistics (Phase 7).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

from .model.plan import LaneKind, LoadingPlan

SUMMARY_COLUMNS = ["group", "n", "mean", "sd", "sem", "ci_low", "ci_high", "cv", "ratio"]


def group_of(plan: LoadingPlan, lane: int) -> str:
    """The group a lane belongs to: its factor levels, e.g. "LPS + · Time 30 min"."""
    spec = plan.spec(lane)
    parts = [f"{f} {spec.factor(f)}".strip() for f in plan.factor_names if spec.factor(f)]
    return " · ".join(parts)


def group_labels(plan: LoadingPlan) -> dict[str, list[int]]:
    """Each group's sample lanes, in the order the groups first appear on the blot."""
    groups: dict[str, list[int]] = {}
    for lane in plan.indices(LaneKind.SAMPLE):
        label = group_of(plan, lane)
        if label:
            groups.setdefault(label, []).append(lane)
    return groups


def summarise(values: list[float]) -> dict[str, float]:
    """n, mean, SD, SEM, the 95 % CI of the mean and CV% of `values` (NaN where undefined)."""
    data = np.asarray([v for v in values if math.isfinite(v)], dtype=float)
    n = len(data)
    mean = float(data.mean()) if n else math.nan
    sd = float(data.std(ddof=1)) if n > 1 else math.nan
    sem = sd / math.sqrt(n) if n > 1 else math.nan
    half = float(stats.t.ppf(0.975, n - 1)) * sem if n > 1 else math.nan
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "sem": sem,
        "ci_low": mean - half,
        "ci_high": mean + half,
        "cv": 100 * sd / mean if n > 1 and mean else math.nan,
    }


def group_values(
    results: pd.DataFrame, plan: LoadingPlan, target: str, metric: str
) -> dict[str, list[float]]:
    """`metric` of `target` in each group's lanes."""
    rows = results[results["target"] == target] if not results.empty else results
    by_lane = {int(r.lane): float(getattr(r, metric)) for r in rows.itertuples()}
    return {
        label: [by_lane[lane] for lane in lanes if lane in by_lane]
        for label, lanes in group_labels(plan).items()
    }


def group_summary(
    results: pd.DataFrame, plan: LoadingPlan, target: str, metric: str, reference: str = ""
) -> pd.DataFrame:
    """One row per group; ``ratio`` is the group's mean over `reference`'s (the first group by default)."""
    values = group_values(results, plan, target, metric)
    records = [{"group": label, **summarise(v)} for label, v in values.items()]
    frame = pd.DataFrame(records, columns=SUMMARY_COLUMNS[:-1])
    if frame.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    ref = reference if reference in values else frame["group"].iloc[0]
    base = float(frame.loc[frame["group"] == ref, "mean"].iloc[0])
    frame["ratio"] = frame["mean"] / base if base else math.nan
    return frame
