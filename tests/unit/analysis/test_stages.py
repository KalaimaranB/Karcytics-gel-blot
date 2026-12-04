"""Stage registries and methods; the default band finder matches the legacy engine exactly."""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, Rect
from karcytics_plugins.gel_blot.analysis.peak_analysis import analyze_lane
from karcytics_plugins.gel_blot.analysis.profile import lane_profile, strip
from karcytics_plugins.gel_blot.analysis.stages import (
    BACKGROUNDS,
    BAND_FINDERS,
    INTEGRATORS,
    LANE_FINDERS,
    NORMALIZERS,
    Registry,
)
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

pytestmark = pytest.mark.unit

ALL = [LANE_FINDERS, BACKGROUNDS, BAND_FINDERS, INTEGRATORS, NORMALIZERS]


@pytest.mark.parametrize("registry", ALL, ids=lambda r: r.family)
def test_every_method_declares_what_the_ui_and_report_need(registry):
    for method in registry.methods():
        assert method.id and method.label and method.summary
        params = registry.params(method.id)
        step = method.describe(params)
        assert step.description


def test_unknown_ids_fall_back_to_the_default():
    assert LANE_FINDERS.get("gone").id == LANE_FINDERS.default.id == "profile"


def test_registering_an_id_twice_is_an_error():
    registry: Registry = Registry("x")
    registry.register(BACKGROUNDS.default)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(BACKGROUNDS.default)


def test_params_keep_only_declared_keys():
    assert BAND_FINDERS.params("peaks", {"min_snr": 5.0, "stray": 1})["min_snr"] == 5.0
    assert "stray" not in BAND_FINDERS.params("peaks", {"stray": 1})


def _blot():
    bands = tuple(
        Band(lane, t, mw, a) for lane in range(4) for t, mw, a in (("a", 75, 0.3), ("b", 37, 0.15))
    )
    return make_blot(BlotSpec(n_lanes=4, bands=bands, noise=0.003, background_slope=0.05))


def test_projection_finds_the_planned_number_of_lanes():
    blot = _blot()
    signal = 1.0 - blot.image / blot.full_scale
    lanes = LANE_FINDERS.get("projection").find(signal, Rect.full(signal.shape), 4, {})
    assert len(lanes) == 4
    for lane, centre in zip(lanes.lanes, blot.lane_centres, strict=True):
        assert lane.left < centre < lane.right


def test_equal_lanes_respect_the_region():
    lanes = LANE_FINDERS.get("equal").find(
        np.zeros((50, 200)), Rect(100, 10, 100, 30), 4, {"margin": 0}
    )
    assert lanes.lanes[0].left == 100 and lanes.lanes[-1].right == 200
    assert (lanes.top, lanes.bottom) == (10, 40)


def test_default_bands_match_the_legacy_analyze_lane():
    """Same profile, background (the rolling minimum) and peaks as the wizard's engine.

    The areas differ by design where a band is lopsided: the window takes the
    narrower side's half-width (a smear on one side no longer widens it), so
    an area is never more than the wizard's and only slightly less.
    """
    blot = _blot()
    grey = blot.image / blot.full_scale
    signal = 1.0 - grey
    h = grey.shape[0]
    params = BAND_FINDERS.params("peaks")
    for centre in blot.lane_centres:
        lane = Lane(int(centre - 28), int(centre + 28))
        _, _, legacy, _ = analyze_lane(
            grey, 0, lane.left, lane.right, 0, h, min_peak_distance=10, min_snr=3.0,
            max_band_width=80, min_band_width=3, edge_margin_percent=5.0, baseline_radius=0,
            force_valleys_as_bands=True, min_peak_height=0.02,
        )  # fmt: skip
        profile = lane_profile(signal, lane, 0, h)
        corrected = np.maximum(
            profile - BACKGROUNDS.get("rolling_minimum").estimate(profile, {"radius": 0}), 0.0
        )
        peaks = BAND_FINDERS.default.find(corrected, strip(signal, lane, 0, h), params)
        assert [p.position for p in peaks] == [b.position for b in legacy]
        areas = [INTEGRATORS.default.integrate(corrected, p.top, p.bottom, {}) for p in peaks]
        wizard = np.array([b.integrated_intensity for b in legacy])
        assert np.all(np.asarray(areas) <= wizard * (1 + 1e-9))
        np.testing.assert_allclose(areas, wizard, rtol=0.05)


def test_overlapping_band_windows_are_cut_at_the_valley():
    from karcytics_plugins.gel_blot.analysis.stages.bands import Peak, split_at_valleys

    rows = np.arange(100.0)
    profile = np.exp(-((rows - 40) ** 2) / 20) + np.exp(-((rows - 52) ** 2) / 20)
    upper, lower = split_at_valleys(profile, [Peak(52, 40, 66), Peak(40, 28, 54)])
    assert upper.bottom == lower.top == 46  # the dip between the two peaks
    assert (upper.top, lower.bottom) == (28, 66)


def test_a_shoulder_joins_the_band_above_it():
    """A second peak whose dip stays near its height is the same band's tail (as on the user's
    blot below the 382 row), so it is one band over both windows at the higher peak.
    """
    from karcytics_plugins.gel_blot.analysis.stages.bands import Peak, split_at_valleys

    rows = np.arange(100.0)
    profile = np.exp(-((rows - 40) ** 2) / 60) + 0.4 * np.exp(-((rows - 54) ** 2) / 20)
    (band,) = split_at_valleys(profile, [Peak(54, 46, 62), Peak(40, 28, 52)])
    assert band == Peak(40, 28, 62)
