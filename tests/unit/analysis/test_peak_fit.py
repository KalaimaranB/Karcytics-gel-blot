"""peak_fit: a close pair told from one band, and each band's own peak area."""

import math

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis import peak_fit
from karcytics_plugins.gel_blot.analysis.stages.bands import Peak, noise_level, split_doublets

ROWS = np.arange(200, dtype=np.float64)


def _gauss(centre, sigma, height):
    return height * np.exp(-0.5 * ((ROWS - centre) / sigma) ** 2)


def _noisy(profile, seed=0, sd=0.003):
    return profile + np.random.default_rng(seed).normal(0, sd, profile.shape)


def test_a_fit_recovers_one_gaussian():
    peaks, rss = peak_fit.fit(_gauss(100, 4, 0.5), [peak_fit.Gaussian(98, 3, 0.4)], 70, 130)
    (g,) = peaks
    assert (g.centre, g.sigma, g.height) == pytest.approx((100, 4, 0.5), rel=1e-3)
    assert g.area == pytest.approx(0.5 * 4 * math.sqrt(2 * math.pi), rel=1e-3)
    assert rss < 1e-9


def test_a_shoulder_pair_is_split_where_the_peaks_cross():
    profile = _noisy(_gauss(100, 3, 0.6) + _gauss(108, 3, 0.18))
    pair = peak_fit.resolve(profile, 92, 110, noise_level(profile))
    assert pair is not None
    (pa, ta, ba), (pb, tb, bb) = pair
    assert abs(pa - 100) <= 1 and abs(pb - 108) <= 1
    assert ba == tb and 100 < ba <= 108
    assert bb >= 115  # the lower band's tail is in its window


@pytest.mark.parametrize(
    ("second", "why"),
    [
        (None, "one band"),
        ((103, 3, 0.3), "too close to tell apart"),
        ((108, 3, 0.03), "too faint"),
    ],
)
def test_one_band_stays_one(second, why):
    profile = _gauss(100, 3, 0.6) + (_gauss(*second) if second else 0)
    assert peak_fit.resolve(_noisy(profile), 90, 112, 0.003) is None, why


def test_fitted_areas_give_each_band_its_own_peak():
    profile = _noisy(_gauss(100, 3, 0.6) + _gauss(108, 3, 0.18) + _gauss(160, 4, 0.3))
    areas = peak_fit.fit_areas(profile, [(100, 90, 104), (108, 104, 118), (160, 145, 175)])
    root = math.sqrt(2 * math.pi)
    assert areas == pytest.approx([0.6 * 3 * root, 0.18 * 3 * root, 0.3 * 4 * root], rel=0.05)


def test_split_doublets_keeps_out_of_its_neighbours_rows():
    profile = _noisy(_gauss(60, 3, 0.4) + _gauss(100, 3, 0.6) + _gauss(108, 3, 0.18))
    peaks = [Peak(60, 50, 72), Peak(100, 92, 110)]
    out = split_doublets(profile, peaks)
    assert [p.position for p in out][:1] == [60] and len(out) == 3
    assert all(a.bottom <= b.top for a, b in zip(out, out[1:], strict=False))


def test_touching_bands_offer_fitting_peaks_once(tmp_path):
    from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
    from karcytics_plugins.gel_blot.analysis.session import BlotSession
    from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

    blot = make_blot(
        BlotSpec(
            n_lanes=1,
            bands=(Band(0, "a", 44, 0.6, 3.0), Band(0, "b", 42, 0.18, 3.0)),
            height_px=600,
        )
    )
    session = BlotSession()
    session.open_image(
        blot.write_tiff(tmp_path / "b.tif"), plan=LoadingPlan.from_rows([["Name"], ["S1"]])
    )
    touching = [i for i in session.issues() if i.fix == "fit_peaks"]
    assert len(touching) == 1
    assert session.apply_fix("fit_peaks")
    assert session.method("integrate")[0].id == "peak_fit"
    assert not [i for i in session.issues() if i.fix == "fit_peaks"]


def test_a_saturated_band_is_never_split():
    profile = _noisy(np.minimum(_gauss(100, 5, 1.0), 0.6))  # a clipped band: flat top
    peaks = [Peak(100, 85, 116)]
    clipped = profile > 0.59
    assert split_doublets(profile, peaks, clipped) == peaks
