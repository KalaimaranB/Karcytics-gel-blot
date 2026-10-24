"""The synthetic blot's truth must match its own pixels, or no accuracy test can be trusted."""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.synthetic import (
    Band,
    BlotSpec,
    make_blot,
    mw_to_y,
    smile_offset,
)

pytestmark = pytest.mark.unit


def _column_signal(blot, lane):
    """Background-free counts down the centre column of `lane` (bright-band convention)."""
    x = int(round(blot.lane_centres[lane]))
    column = blot.image[:, x].astype(np.float64)
    if blot.spec.dark_bands:
        column = blot.full_scale - column
    background = blot.full_scale * blot.spec.background
    return column - background


def test_true_area_matches_the_rendered_column():
    blot = make_blot(BlotSpec(n_lanes=2, bands=(Band(0, "A", 50, 0.4), Band(1, "A", 50, 0.2))))
    for lane in (0, 1):
        assert _column_signal(blot, lane).sum() == pytest.approx(
            blot.true_area[(lane, "A")], rel=0.01
        )


def test_ratio_is_the_ratio_of_amounts():
    blot = make_blot(BlotSpec(n_lanes=2, bands=(Band(0, "A", 50, 0.6), Band(1, "A", 50, 0.2))))
    assert blot.ratio((0, "A"), (1, "A")) == pytest.approx(3.0)


def test_exposure_gain_scales_signal_and_saturates_strong_bands():
    spec = BlotSpec(
        n_lanes=2, bands=(Band(0, "A", 50, 0.5), Band(1, "A", 50, 0.9)), exposure_gain=1.5
    )
    blot = make_blot(spec)
    assert blot.saturated == frozenset({(1, "A")})
    x = int(round(blot.lane_centres[1]))
    assert blot.image[:, x].min() == 0  # clipped at full scale, shown black


def test_unsaturated_blot_reports_no_saturation():
    blot = make_blot(BlotSpec(n_lanes=1, bands=(Band(0, "A", 50, 0.5),)))
    assert blot.saturated == frozenset()


@pytest.mark.parametrize(
    ("bits", "dtype", "full"), [(8, np.uint8, 255), (12, np.uint16, 4095), (16, np.uint16, 65535)]
)
def test_bit_depth_sets_dtype_and_full_scale(bits, dtype, full):
    blot = make_blot(BlotSpec(n_lanes=1, bands=(Band(0, "A", 50, 0.5),), bit_depth=bits))
    assert blot.image.dtype == dtype
    assert blot.full_scale == full
    assert blot.image.max() <= full


def test_light_bands_convention_inverts_the_image():
    bands = (Band(0, "A", 50, 0.5),)
    dark = make_blot(BlotSpec(n_lanes=1, bands=bands))
    light = make_blot(BlotSpec(n_lanes=1, bands=bands, dark_bands=False))
    np.testing.assert_array_equal(dark.image.astype(int), dark.full_scale - light.image.astype(int))


def test_heavier_proteins_run_higher_and_outer_lanes_run_ahead_when_smiling():
    spec = BlotSpec(n_lanes=5, smile_px=6.0)
    assert mw_to_y(spec, 150) < mw_to_y(spec, 50)
    assert smile_offset(spec, 0) == pytest.approx(-6.0)
    assert smile_offset(spec, 2) == pytest.approx(0.0)
    assert smile_offset(spec, 4) == pytest.approx(-6.0)


def test_lane_total_includes_the_smear_between_bands():
    bands = (Band(0, "A", 50, 0.3), Band(1, "A", 50, 0.3))
    blot = make_blot(BlotSpec(n_lanes=2, bands=bands, smear=(0.0, 0.1)))
    assert blot.lane_total[1] > blot.lane_total[0]
    assert _column_signal(blot, 1).sum() == pytest.approx(blot.lane_total[1], rel=0.01)


def test_ladder_bands_are_added_to_the_ladder_lane():
    blot = make_blot(BlotSpec(n_lanes=3, ladder_lane=0))
    assert sum(1 for lane, _ in blot.band_y if lane == 0) == len(blot.spec.ladder_kda)


def test_speckles_are_marked_and_drawn_as_full_signal():
    blot = make_blot(BlotSpec(n_lanes=2, speckles=5, seed=3))
    assert blot.speckle_mask.any()
    assert np.all(blot.image[blot.speckle_mask] == 0)


def test_duplicate_band_keys_are_rejected():
    with pytest.raises(ValueError, match="share lane"):
        make_blot(BlotSpec(n_lanes=1, bands=(Band(0, "A", 50, 0.2), Band(0, "A", 40, 0.2))))
