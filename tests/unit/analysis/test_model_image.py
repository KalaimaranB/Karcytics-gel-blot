"""Pixels to signal: native dtype kept, contrast never measured, saturation found at the right end."""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.model.image import (
    BlotImage,
    ImageEntry,
    Orientation,
    auto_orientation,
    measure,
)
from karcytics_plugins.gel_blot.analysis.model.signal import pick_channel, to_grey
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

pytestmark = pytest.mark.unit


def _blot(**kw):
    spec = BlotSpec(n_lanes=3, bands=(Band(0, "t", 50, 0.4), Band(1, "t", 50, 1.4)), **kw)
    return make_blot(spec)


def test_a_file_is_read_in_its_native_dtype(tmp_path):
    blot = _blot()
    image = BlotImage.from_file(blot.write_tiff(tmp_path / "b.tif"))
    assert image.raw.dtype == np.uint16 and image.bit_depth == 16
    np.testing.assert_array_equal(image.raw, blot.image)


def test_dark_bands_become_positive_signal_and_clipped_pixels_are_found(tmp_path):
    blot = _blot()
    image = BlotImage(blot.image, tmp_path / "b.tif")
    measured = measure(image, ImageEntry(path="b.tif"))
    assert measured.dark_bands
    y = round(blot.band_y[(0, "t")])
    x = round(blot.lane_centres[0])
    assert measured.signal[y, x] > measured.signal[5, x]
    assert measured.saturated[round(blot.band_y[(1, "t")]), round(blot.lane_centres[1])]
    assert not measured.saturated[y, x]


def test_light_bands_on_dark_are_detected_too(tmp_path):
    blot = _blot(dark_bands=False)
    measured = measure(BlotImage(blot.image, tmp_path / "b.tif"), ImageEntry(path="b.tif"))
    assert not measured.dark_bands
    y, x = round(blot.band_y[(0, "t")]), round(blot.lane_centres[0])
    assert measured.signal[y, x] > measured.signal[5, x]


def test_orientation_turns_and_mirrors():
    a = np.arange(6).reshape(2, 3)
    assert Orientation(quarter_turns=1).apply(a).shape == (3, 2)
    np.testing.assert_array_equal(Orientation(flip_horizontal=True).apply(a), a[:, ::-1])


def test_auto_orientation_finds_a_tilt(tmp_path):
    blot = _blot()
    tilted = Orientation(angle=3.0).apply(blot.image.astype(float), fill=65535.0).astype(np.uint16)
    found = auto_orientation(BlotImage(tilted, tmp_path / "b.tif"), ImageEntry(path="b.tif"))
    assert found.dark_bands is True
    assert found.angle == pytest.approx(-3.0, abs=0.75)


def test_a_grey_picture_stored_as_rgb_uses_luminance():
    grey = np.full((4, 4), 100, np.uint8)
    assert pick_channel(np.stack([grey] * 3, axis=-1), 255.0) is None


def test_a_red_stain_is_read_from_its_most_contrasted_channel():
    rgb = np.full((10, 10, 3), 250, np.uint8)
    rgb[3:6, :, 1] = 60  # Ponceau-pink: dark in green, bright in red
    rgb[3:6, :, 2] = 150
    assert pick_channel(rgb, 255.0) == 1
    assert to_grey(rgb, 255.0)[4, 4] == pytest.approx(60 / 255)


def test_entry_round_trip():
    entry = ImageEntry(
        path="a.tif", exposure_s=2.0, orientation=Orientation(1, True, False, 1.5, True)
    )
    assert ImageEntry.from_dict(entry.to_dict()) == entry


def test_an_excluded_speck_is_filled_in_from_its_sides():
    from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
    from karcytics_plugins.gel_blot.analysis.model.image import Measured, without_exclusions

    signal = np.tile(np.linspace(0.2, 0.4, 20), (10, 1))  # a gentle slope left to right
    signal[4:6, 8:11] = 1.0  # a speck, burnt out
    saturated = signal >= 1.0
    filled = without_exclusions(Measured(signal, saturated, True), (Rect(8, 4, 3, 2),))
    clean = np.tile(np.linspace(0.2, 0.4, 20), (10, 1))
    assert np.allclose(filled.signal, clean, atol=1e-9)
    assert not filled.saturated.any()
    assert signal[4, 9] == 1.0  # the original is left as it was


def test_a_crop_follows_its_image_when_it_is_turned():
    from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
    from karcytics_plugins.gel_blot.analysis.model.image import Orientation, follow_crop

    raw = np.zeros((60, 90))
    raw[20:30, 40:50] = 1.0  # a membrane, cropped exactly
    before = Orientation()
    for after in (Orientation(1), Orientation(0, True), Orientation(0, False, False, 6.0)):
        crop = follow_crop(Rect(40, 20, 10, 10), before, after, raw.shape)
        turned = after.apply(raw)
        inside = turned[crop.y : crop.bottom, crop.x : crop.right]
        assert inside.sum() >= 0.85 * turned.sum()  # the crop still frames it
