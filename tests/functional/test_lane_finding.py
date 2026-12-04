"""The lane-profile finder and the tilt detector, against synthetic blots with known lanes."""

import numpy as np
import pytest
from skimage.transform import rotate

from karcytics_plugins.gel_blot.analysis.lane_finding import find_lanes
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import (
    Band,
    BlotSpec,
    make_blot,
    sample_plan_rows,
    sample_spec,
    write_sample,
)
from karcytics_plugins.gel_blot.analysis.tilt import detect_tilt

pytestmark = pytest.mark.functional


def _one_band(amounts, **spec):
    bands = tuple(Band(lane, "A", 50, a, 3.0) for lane, a in enumerate(amounts))
    return BlotSpec(n_lanes=len(amounts), bands=bands, **spec)


CASES = {
    "sample": sample_spec(),
    "narrow lanes": _one_band((0.2, 0.4, 0.6, 0.8), lane_width_px=30),
    "faint lanes": _one_band((0.02, 0.4, 0.03, 0.4, 0.02), noise=0.003),
    "background slope": _one_band((0.3,) * 6, background_slope=0.4),
    "protein smear": _one_band((0.3,) * 4, smear=(0.1,) * 4),
}


def _signal(blot, lighting: float = 0.0):
    """Bands positive; `lighting` adds a ramp across the width (a darker left side).

    0.05 of full scale is what the user's chemi image shows, about 8× a lane's own column signal.
    """
    signal = 1.0 - blot.image / blot.full_scale
    ramp = np.linspace(lighting, 0.0, signal.shape[1])
    return np.clip(signal + ramp[None, :], 0.0, 1.0)


def _assert_on_the_lanes(found, blot):
    width = blot.spec.lane_width_px
    assert len(found) == blot.spec.n_lanes
    for (left, right), centre in zip(found, blot.lane_centres, strict=True):
        assert (left + right) / 2 == pytest.approx(centre, abs=4)
        assert 0.8 * width <= right - left <= 1.5 * width


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("counted", [False, True], ids=["auto", "counted"])
def test_lanes_are_found_where_they_are(name, counted):
    blot = make_blot(CASES[name])
    found = find_lanes(_signal(blot), blot.spec.n_lanes if counted else None)
    _assert_on_the_lanes(found, blot)


def test_uneven_lighting_across_the_membrane_is_not_a_lane():
    blot = make_blot(CASES["background slope"])
    _assert_on_the_lanes(find_lanes(_signal(blot, lighting=0.05)), blot)


def test_corners_outside_the_image_are_ignored():
    blot = make_blot(sample_spec())
    signal = _signal(blot)
    signal[:, :10] = np.nan  # as a turn leaves them
    _assert_on_the_lanes(find_lanes(signal, 7), blot)


@pytest.mark.parametrize("tilt", [0.0, 2.0, -3.5, 6.0])
def test_the_tilt_is_found_to_a_fifth_of_a_degree(tilt):
    signal = _signal(make_blot(sample_spec()))
    turned = rotate(signal, -tilt, resize=True, mode="constant", cval=float(np.median(signal)))
    assert detect_tilt(turned) == pytest.approx(tilt, abs=0.2)


def test_the_session_measures_lanes_no_wider_than_the_lanes_on_the_gel(tmp_path):
    """The new engine's answer to §2.5.7 (the legacy engine's xfail stays until it goes at 3.10)."""
    session = BlotSession()
    session.open_image(write_sample(tmp_path), plan=LoadingPlan.from_rows(sample_plan_rows()))
    lanes = session.membrane.lanes.lanes
    assert len(lanes) == 7
    assert all(lane.width <= 1.5 * sample_spec().lane_width_px for lane in lanes)


@pytest.mark.parametrize("counted", [False, True], ids=["auto", "counted"])
def test_many_narrow_lanes_with_a_bright_half_and_a_dark_blob(counted):
    """An EMSA-like gel (seen on a real Typhoon scan): 16 narrow lanes, the left half far
    brighter than the right, and a dark blob beside them. The broad imbalance pulls the
    autocorrelation below zero and the blob outweighs every lane; neither may hide the lanes.
    """
    amounts = (0.6,) * 8 + (0.12,) * 8
    spec = _one_band(amounts, lane_pitch_px=34, lane_width_px=22, margin_px=60, noise=0.002)
    blot = make_blot(spec)
    signal = _signal(blot)
    ys, xs = np.mgrid[0 : signal.shape[0], 0 : signal.shape[1]]
    blob = ((xs - 25) ** 2 / 15**2 + (ys - 200) ** 2 / 25**2) <= 1  # a dark smear left of the lanes
    signal[blob] = 1.0
    found = find_lanes(signal, 16 if counted else None)
    centres = [(left + right) / 2 for left, right in found]
    hits = [min(abs(c - t) for c in centres) <= 5 for t in blot.lane_centres]
    assert sum(hits) >= 15  # every lane, or all but one
