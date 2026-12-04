"""The detector's full scale, read from the data when a narrow camera is saved as 16 bits."""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.model.signal import detector_max


def test_a_12_bit_camera_saved_as_16_bits_clips_at_4095():
    raw = np.array([[100, 3000], [4000, 4095]], dtype=np.uint16)
    assert detector_max(raw) == 4095


def test_a_14_bit_camera_saved_as_16_bits_clips_at_16383():
    assert detector_max(np.array([[5000, 12000]], dtype=np.uint16)) == 16383


def test_real_16_bit_data_keeps_the_full_range():
    assert detector_max(np.array([[100, 40000]], dtype=np.uint16)) == 65535


def test_8_bit_and_float_images_are_unchanged():
    assert detector_max(np.array([[3, 7]], dtype=np.uint8)) == 255
    assert detector_max(np.array([[0.2, 0.7]])) == 1.0


def test_float_exports_beyond_one_are_scaled_to_their_brightest_pixel():
    """LI-COR Odyssey TIFFs hold float16 intensities running to the thousands, with no ceiling."""
    from karcytics_plugins.gel_blot.analysis.model import signal

    raw = np.array([[0.0, 270.0], [2150.0, 12.5]], dtype=np.float16)
    full = signal.detector_max(raw)
    assert full == pytest.approx(2150.0, rel=1e-4) and full > 2150.0
    assert (signal.to_grey(raw, full) < 1.0).all()  # nothing saturated for want of a ceiling
    assert signal.detector_max(np.array([[0.0, 0.5]], np.float32)) == 1.0  # already a share


def test_eight_bit_rgb_is_a_colour_picture_whatever_the_channels_are_called():
    from karcytics_plugins.gel_blot.analysis.model import signal

    tiff_names = [
        "blot (Ch 1)",
        "blot (Ch 2)",
        "blot (Ch 3)",
    ]  # what the reader calls RGB TIFF samples
    assert not signal.separate_channels(tiff_names, 3, eight_bit=True)
    assert signal.separate_channels(tiff_names, 3, eight_bit=False)  # 16-bit: detector channels
    assert signal.separate_channels(["700", "800"], 2, eight_bit=True)
