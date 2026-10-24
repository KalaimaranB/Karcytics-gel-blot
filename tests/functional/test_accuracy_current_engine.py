"""How accurate today's engine is, measured against synthetic blots with known amounts.

The passing tests lock in what already works. Each strict ``xfail`` is a
quantification bug from the overhaul plan (§2.5): it must fail today, and
the plan's Phase 5 fix must make it pass, at which point ``strict=True``
turns the stale marker into a failure so it can't be forgotten.
"""

import pytest

from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot
from tests.fixtures.engine import ponceau_factors, quantify, row_for

pytestmark = pytest.mark.functional

AMOUNTS = (0.2, 0.4, 0.6, 0.8)


def _dose_series(**spec):
    """Four lanes with one target at 1×, 2×, 3× and 4× the first lane's amount."""
    bands = tuple(Band(lane, "A", 50, amount, 3.0) for lane, amount in enumerate(AMOUNTS))
    return make_blot(BlotSpec(n_lanes=4, bands=bands, **spec))


def _folds(blot, results, target="A"):
    control = row_for(results, blot, (0, target))["raw_intensity"]
    return [
        row_for(results, blot, (lane, target))["raw_intensity"] / control
        for lane in range(blot.spec.n_lanes)
    ]


def _true_folds(blot, target="A"):
    return [blot.ratio((lane, target), (0, target)) for lane in range(blot.spec.n_lanes)]


# ── What works today ─────────────────────────────────────────────────────────


def test_fold_changes_on_a_clean_blot_are_within_three_percent(tmp_path):
    blot = _dose_series()
    _, results = quantify(blot, tmp_path)
    assert _folds(blot, results) == pytest.approx(_true_folds(blot), rel=0.03)


def test_a_doublet_twelve_pixels_apart_is_resolved(tmp_path):
    bands = (Band(0, "p44", 46, 0.6, 2.5), Band(0, "p42", 42, 0.18, 2.5))
    blot = make_blot(BlotSpec(n_lanes=1, bands=bands, height_px=900))
    _, results = quantify(blot, tmp_path)
    ratio = (
        row_for(results, blot, (0, "p42"))["raw_intensity"]
        / row_for(results, blot, (0, "p44"))["raw_intensity"]
    )
    assert ratio == pytest.approx(blot.ratio((0, "p42"), (0, "p44")), rel=0.05)


# ── Known bugs (overhaul plan §2.5), fixed in Phase 5 ────────────────────────


@pytest.mark.xfail(strict=True, reason="§2.5.1: display contrast is applied to the measured pixels")
def test_display_contrast_does_not_change_fold_changes(tmp_path):
    blot = _dose_series()
    _, results = quantify(blot, tmp_path, contrast_alpha=1.6, contrast_beta=-0.3)
    assert _folds(blot, results) == pytest.approx(_true_folds(blot), rel=0.03)


@pytest.mark.xfail(
    strict=True, reason="§2.5.2: raw counts are rescaled on load, so saturation is never reported"
)
def test_saturated_bands_are_flagged(tmp_path):
    bands = (Band(0, "A", 50, 0.3, 3.0), Band(1, "A", 50, 0.9, 3.0), Band(2, "A", 50, 1.5, 3.0))
    blot = make_blot(BlotSpec(n_lanes=3, bands=bands))
    assert blot.saturated == {(2, "A")}
    _, results = quantify(blot, tmp_path)
    assert "saturated" in results.columns
    assert [bool(row_for(results, blot, (lane, "A"))["saturated"]) for lane in range(3)] == [
        False,
        False,
        True,
    ]


@pytest.mark.xfail(
    strict=True,
    reason="§2.5.3: the 'rolling ball' is an erosion, which sits below a sloped background",
)
def test_a_sloped_background_does_not_distort_fold_changes(tmp_path):
    blot = _dose_series(background_slope=0.4)
    _, results = quantify(blot, tmp_path)
    assert _folds(blot, results) == pytest.approx(_true_folds(blot), rel=0.05)


@pytest.mark.xfail(
    strict=True, reason="§2.5.4: Ponceau 'total lane' sums detected bands, not the whole lane"
)
def test_total_lane_loading_factor_counts_the_whole_lane(tmp_path):
    bands = tuple(
        Band(lane, f"b{k}", mw, 0.25, 2.5)
        for lane in range(2)
        for k, mw in enumerate((150, 75, 37, 20))
    )
    blot = make_blot(BlotSpec(n_lanes=2, bands=bands, smear=(0.0, 0.02)))
    factors = ponceau_factors(blot, tmp_path, mode="total")
    assert factors[1] / factors[0] == pytest.approx(
        blot.lane_total[1] / blot.lane_total[0], rel=0.05
    )


@pytest.mark.xfail(
    strict=True, reason="§2.5.5: 'control = 1' divides every band by the control lane's first band"
)
def test_each_target_is_one_in_the_control_lane(tmp_path):
    target = [Band(lane, "T", 50, amount, 3.0) for lane, amount in enumerate((0.2, 0.4, 0.6))]
    loading = [Band(lane, "L", 120, 0.5, 3.0) for lane in range(3)]
    blot = make_blot(BlotSpec(n_lanes=3, bands=tuple(target + loading)))
    _, results = quantify(blot, tmp_path)
    assert row_for(results, blot, (0, "T"))["normalized"] == pytest.approx(1.0, rel=0.01)
    assert row_for(results, blot, (0, "L"))["normalized"] == pytest.approx(1.0, rel=0.01)


@pytest.mark.xfail(
    strict=True, reason="§2.5.6: bands closer than the minimum peak distance merge into one"
)
def test_a_close_doublet_is_reported_as_two_bands(tmp_path):
    bands = (Band(0, "p44", 44, 0.6, 3.0), Band(0, "p42", 42, 0.18, 3.0))
    blot = make_blot(BlotSpec(n_lanes=1, bands=bands, height_px=600))
    _, results = quantify(blot, tmp_path)
    ratio = (
        row_for(results, blot, (0, "p42"))["raw_intensity"]
        / row_for(results, blot, (0, "p44"))["raw_intensity"]
    )
    assert ratio == pytest.approx(blot.ratio((0, "p42"), (0, "p44")), rel=0.10)


@pytest.mark.xfail(
    strict=True,
    reason="§2.5.7: lane boundaries sit midway between lanes, so gaps and margins are measured",
)
def test_lanes_are_no_wider_than_the_lanes_on_the_gel(tmp_path):
    bands = tuple(Band(lane, "A", 50, 0.5, 3.0) for lane in range(4))
    blot = make_blot(BlotSpec(n_lanes=4, bands=bands, lane_width_px=30))
    analyzer, _ = quantify(blot, tmp_path)
    assert all(lane.width <= 1.5 * blot.spec.lane_width_px for lane in analyzer.state.lanes)
