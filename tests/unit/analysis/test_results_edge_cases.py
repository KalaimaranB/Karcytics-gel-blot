"""Edge cases that changed results: row names, stain lanes part off the image, specks at the
image's edge, and how groups are averaged.
"""

import math

import numpy as np
import pandas as pd
import pytest

from karcytics_plugins.gel_blot.analysis.groups import group_summary, summarise
from karcytics_plugins.gel_blot.analysis.model.bands import is_loading_control
from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, LaneGeometry, Rect
from karcytics_plugins.gel_blot.analysis.model.image import Measured, without_exclusions
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.quantify import whole_lanes

pytestmark = pytest.mark.unit


# ── Which names are loading controls ─────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    ["GAPDH", "β-actin", "beta actin", "Actin", "alpha-Tubulin", "Vinculin", "Histone H3",
     "total H3", "Lamin B1", "GAPDH (37 kDa)"],
)  # fmt: skip
def test_a_housekeeping_protein_is_a_loading_control(name):
    assert is_loading_control(name)


@pytest.mark.parametrize(
    "name",
    ["Histone H3K27ac", "H3K4me3", "p-Actin", "Tubulin acetyl-K40", "pS473-AKT", "p-ERK1/2",
     "Actinin", "Histone", "AKT", ""],
)  # fmt: skip
def test_a_modified_or_other_protein_is_not(name):
    assert not is_loading_control(name)


# ── Total-protein lanes part off the stain image ─────────────────────────


def test_a_lane_part_off_the_stain_is_compared_over_the_same_rows():
    width, gap, rows = 20, 5, 100
    lanes = tuple(Lane(gap + i * (width + gap), gap + i * (width + gap) + width) for i in range(4))
    signal = np.full((rows, gap + 4 * (width + gap)), 0.05)  # bare membrane
    for lane in lanes:  # equal loading, stronger at the top of every lane
        signal[:, lane.left : lane.right] = 0.05 + np.linspace(0.8, 0.2, rows)[:, None]
    signal[:8, lanes[0].left : lanes[0].right] = np.nan  # 8 % of lane 1 is off the image
    measured = Measured(signal, np.zeros(signal.shape, dtype=bool), False)
    totals = whole_lanes(measured, LaneGeometry(lanes, 0, rows), image=1)
    values = [totals.values[i] for i in range(4)]
    assert np.allclose(values, values[1], rtol=1e-9)  # it read ~13 % low before


def test_a_lane_mostly_off_the_stain_has_no_total():
    lanes = (Lane(5, 25), Lane(30, 50))
    signal = np.full((100, 55), 0.5)
    signal[:30, 5:25] = np.nan
    totals = whole_lanes(
        Measured(signal, np.zeros((100, 55), bool), False), LaneGeometry(lanes, 0, 100), 1
    )
    assert math.isnan(totals.values[0]) and math.isfinite(totals.values[1])


# ── Specks at the image's edge ───────────────────────────────────────────


def _slope():
    return np.tile(np.linspace(0.2, 0.4, 20), (10, 1))


@pytest.mark.parametrize(("rect", "side"), [(Rect(0, 4, 3, 2), 3), (Rect(17, 4, 3, 2), 16)])
def test_a_speck_at_the_edge_is_filled_from_the_side_that_is_there(rect, side):
    signal = _slope()
    signal[rect.y : rect.bottom, rect.x : rect.right] = 1.0
    filled = without_exclusions(Measured(signal, signal >= 1.0, True), (rect,))
    patch = filled.signal[rect.y : rect.bottom, rect.x : rect.right]
    assert np.allclose(patch, _slope()[rect.y, side])  # not the speck's own 1.0
    assert not filled.saturated.any()


def test_a_band_across_the_whole_width_is_filled_with_the_membrane():
    signal = _slope()
    signal[4:6, :] = 1.0
    filled = without_exclusions(Measured(signal, signal >= 1.0, True), (Rect(0, 4, 20, 2),))
    assert np.allclose(filled.signal[4:6], np.median(np.delete(_slope(), [4, 5], axis=0)))


# ── How groups are averaged ──────────────────────────────────────────────


def test_fold_changes_are_averaged_on_a_log_scale():
    s = summarise([0.5, 2.0], log=True)
    assert s["average"] == "geometric" and math.isclose(s["mean"], 1.0)  # not 1.25
    assert math.isclose(s["ci_low"] * s["ci_high"], 1.0)  # symmetric on the logs
    assert s["sd_low"] < 1.0 < s["sd_high"] and math.isclose(s["sd_low"] * s["sd_high"], 1.0)
    assert math.isclose(s["sd"], 2.0 ** math.sqrt(2))  # a factor: ×2.67


def test_other_values_are_averaged_as_they_are():
    s = summarise([0.5, 2.0])
    assert s["average"] == "arithmetic" and s["mean"] == 1.25
    assert math.isclose(s["sd_high"] - s["mean"], s["sd"])


def test_a_ratio_of_zero_has_no_log_so_it_is_averaged_as_it_is():
    s = summarise([0.0, 2.0], log=True)
    assert s["average"] == "arithmetic" and s["mean"] == 1.0


def test_a_group_holding_a_saturated_lane_is_counted_as_bounded():
    plan = LoadingPlan.from_rows(
        [["Name", "Kind", "LPS"], ["a", "sample", "−"], ["b", "sample", "−"],
         ["c", "sample", "+"], ["d", "sample", "+"]]
    )  # fmt: skip
    results = pd.DataFrame(
        {
            "lane": [0, 1, 2, 3],
            "target": ["p-AKT"] * 4,
            "fold_change": [1.0, 1.0, 2.0, 8.0],
            "saturated": [False, False, False, True],
        }
    )
    summary = group_summary(results, plan, "p-AKT", "fold_change").set_index("group")
    assert summary.loc["LPS −", "bounds"] == 0 and summary.loc["LPS +", "bounds"] == 1
    assert math.isclose(summary.loc["LPS +", "mean"], 4.0)  # geometric: √(2 × 8)
    assert math.isclose(summary.loc["LPS +", "ratio"], 4.0)
