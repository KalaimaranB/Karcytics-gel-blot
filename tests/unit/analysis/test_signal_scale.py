"""The detector's full scale, read from the data when a narrow camera is saved as 16 bits."""

import numpy as np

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
