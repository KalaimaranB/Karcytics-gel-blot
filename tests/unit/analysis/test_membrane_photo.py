"""membrane_photo: find a photo's membrane corners, square it up, even out the light (4.2)."""

import numpy as np
import pytest
from skimage.draw import polygon

from karcytics_plugins.gel_blot.analysis import membrane_photo as mp

TRUE = ((60.0, 50.0), (330.0, 70.0), (320.0, 420.0), (75.0, 400.0))  # a slanted sheet


def _photo(seed=0, bench_level=200.0, sheet_level=205.0, light=True):
    rng = np.random.default_rng(seed)
    h, w = 480, 400
    photo = bench_level + rng.normal(0, 9.0, (h, w))  # grainy bench, nearly as bright
    rr, cc = polygon([p[1] for p in TRUE], [p[0] for p in TRUE], (h, w))
    photo[rr, cc] = sheet_level + rng.normal(0, 1.0, rr.size)  # smooth membrane
    if light:
        y, x = np.mgrid[0:h, 0:w]
        photo *= 0.8 + 0.4 * x / w  # brighter on the right
    return np.clip(photo, 0, 255)


def test_the_corners_of_a_slanted_sheet_on_a_grainy_bench_are_found():
    found = mp.find_corners(_photo())
    assert found is not None
    assert np.abs(np.array(found) - np.array(TRUE)).max() < 12


def test_a_photo_with_no_sheet_gives_none():
    rng = np.random.default_rng(1)
    assert mp.find_corners(200 + rng.normal(0, 9.0, (300, 300))) is None


def test_squaring_up_maps_the_corners_to_a_rectangle():
    h, w = mp.rectified_shape(TRUE)
    assert (h, w) == (pytest.approx(351, abs=3), pytest.approx(258, abs=3))
    assert mp.to_rectified(TRUE, *TRUE[0]) == pytest.approx((0, 0), abs=1e-6)
    assert mp.to_rectified(TRUE, *TRUE[2]) == pytest.approx((w - 1, h - 1), abs=1e-6)
    raw = np.zeros((480, 400), np.uint16)
    rr, cc = polygon([p[1] for p in TRUE], [p[0] for p in TRUE], raw.shape)
    raw[rr, cc] = 1000
    square = mp.rectify(raw, TRUE)
    assert square.dtype == np.uint16 and square.shape == (h, w)
    assert (square[3:-3, 3:-3] == 1000).mean() > 0.99  # the sheet fills the rectangle


def test_flattening_evens_out_the_light_in_the_dtype():
    raw = np.clip(_photo(light=True), 0, 255).astype(np.uint8)
    corners = mp.find_corners(raw.astype(float))
    sheet = mp.rectify(raw, corners)
    flat = mp.flatten_lighting(sheet)
    assert flat.dtype == np.uint8
    left, right = flat[:, 20:60].mean(), flat[:, -60:-20].mean()
    assert abs(left - right) < 0.03 * flat.mean()
    assert (
        abs(float(sheet[:, 20:60].mean()) - float(sheet[:, -60:-20].mean())) > 0.15 * sheet.mean()
    )


def test_colour_photos_are_flattened_by_one_surface():
    grey = _photo(light=True)
    rgb = np.stack([grey, grey * 0.9, grey * 0.8], axis=-1).astype(np.uint8)
    flat = mp.flatten_lighting(rgb)
    ratio = flat[..., 1].astype(float).mean() / flat[..., 0].astype(float).mean()
    assert ratio == pytest.approx(0.9, abs=0.02)  # colour balance kept
