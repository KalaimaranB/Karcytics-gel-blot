"""Groups of lanes made from the loading plan's factors, and each group's summary.

A group is every sample lane with the same factor levels ("LPS +"). Its
summary is descriptive: n, mean, SD, SEM, the 95 % confidence interval of
the mean and the CV, plus the ratio of its mean to the reference group's.

Fold changes are ratios, so they are averaged on a log scale: the mean is
the geometric mean, and SD, SEM and the interval are worked out on the
logs and turned back (a spread of "×1.3" rather than "± 0.3"). The
arithmetic mean of ratios is biased upwards (0.5 and 2 average to 1.25).
Every other value is averaged as it is.

``bounds`` counts the lanes whose value is only a bound (a saturated band
or loading control), which makes the group's mean a bound too. ``n``
counts lanes on one blot: it describes this blot, not independent
experiments. Statistical tests between groups come later, with replicate
blots.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from .model.plan import LaneKind, LoadingPlan

SUMMARY_COLUMNS = [
    "group", "n", "bounds", "average", "mean", "sd", "sem", "ci_low", "ci_high", "cv",
    "sd_low", "sd_high", "sem_low", "sem_high", "ratio",
]  # fmt: skip
#: Values that are ratios, averaged on a log scale.
RATIO_METRICS = frozenset({"fold_change"})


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


def summarise(values: list[float], log: bool = False) -> dict[str, Any]:
    """n, mean, SD, SEM, the 95 % CI of the mean and CV% of `values` (NaN where undefined),
    and the range each spread spans around the mean (``sd_low`` … ``sem_high``).

    With `log`, the values are ratios: the mean is their geometric mean and the
    rest is worked out on their logs (``sd`` and ``sem`` are then factors, and
    ``cv`` the geometric CV). A ratio of zero or below has no log, so such
    values are averaged as they are (``average`` says which).
    """
    data = np.asarray([v for v in values if math.isfinite(v)], dtype=float)
    n = len(data)
    geometric = log and n > 0 and bool((data > 0).all())
    x = np.log(data) if geometric else data
    centre = float(x.mean()) if n else math.nan
    sd = float(x.std(ddof=1)) if n > 1 else math.nan
    sem = sd / math.sqrt(n) if n > 1 else math.nan
    half = float(stats.t.ppf(0.975, n - 1)) * sem if n > 1 else math.nan
    back: Callable[[float], float] = math.exp if geometric else float
    mean = back(centre)
    if geometric:
        cv = 100 * math.sqrt(math.expm1(sd * sd)) if n > 1 else math.nan
        spread = {"sd": back(sd) if n > 1 else math.nan, "sem": back(sem) if n > 1 else math.nan}
    else:
        cv = 100 * sd / mean if n > 1 and mean else math.nan
        spread = {"sd": sd, "sem": sem}
    return {
        "n": n,
        "average": "geometric" if geometric else "arithmetic",
        "mean": mean,
        **spread,
        "ci_low": back(centre - half),
        "ci_high": back(centre + half),
        "cv": cv,
        "sd_low": back(centre - sd),
        "sd_high": back(centre + sd),
        "sem_low": back(centre - sem),
        "sem_high": back(centre + sem),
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


def group_bounds(results: pd.DataFrame, plan: LoadingPlan, target: str) -> dict[str, int]:
    """How many of each group's lanes have a value that is only a bound (saturated)."""
    rows = results[results["target"] == target] if not results.empty else results
    bounded = {int(r.lane) for r in rows.itertuples() if bool(r.saturated)}
    return {label: len(bounded & set(lanes)) for label, lanes in group_labels(plan).items()}


def group_summary(
    results: pd.DataFrame, plan: LoadingPlan, target: str, metric: str, reference: str = ""
) -> pd.DataFrame:
    """One row per group; ``ratio`` is the group's mean over `reference`'s (the first group by default)."""
    values = group_values(results, plan, target, metric)
    bounds = group_bounds(results, plan, target)
    log = metric in RATIO_METRICS
    records = [
        {"group": label, "bounds": bounds.get(label, 0), **summarise(v, log)}
        for label, v in values.items()
    ]
    frame = pd.DataFrame(records, columns=SUMMARY_COLUMNS[:-1])
    if frame.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    ref = reference if reference in values else frame["group"].iloc[0]
    base = float(frame.loc[frame["group"] == ref, "mean"].iloc[0])
    frame["ratio"] = frame["mean"] / base if base else math.nan
    return frame
