"""Lane-edge and straight-line backgrounds (5.1)."""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, LaneGeometry
from karcytics_plugins.gel_blot.analysis.quantify import beside_lane
from karcytics_plugins.gel_blot.analysis.stages.background import BACKGROUNDS


def test_beside_a_lane_reads_only_the_membrane_between_lanes():
    signal = np.zeros((10, 100))
    signal[:, 20:40] = 5.0  # lane 0
    signal[:, 50:70] = 9.0  # lane 1, close on its right
    lanes = LaneGeometry((Lane(20, 40), Lane(50, 70)), 0, 10)
    assert np.all(beside_lane(signal, lanes, 0) == 0.0)  # never the neighbour's 9s
    touching = LaneGeometry((Lane(0, 50), Lane(50, 100)), 0, 10)
    assert np.isnan(beside_lane(signal, touching, 0)).all()  # no room beside it


def test_lane_edges_follow_a_curved_membrane_and_fall_back_without_room():
    rows = np.arange(200, dtype=float)
    membrane = 0.1 + 0.05 * np.sin(rows / 30)  # not a straight line, not slow enough for a window
    band = 0.4 * np.exp(-0.5 * ((rows - 100) / 3) ** 2)
    method = BACKGROUNDS.get("lane_edges")
    params = BACKGROUNDS.params("lane_edges", {"smooth": 1})
    baseline = method.estimate(membrane + band, params, membrane)
    assert baseline == pytest.approx(membrane, abs=1e-9)
    fallback = method.estimate(membrane + band, params, None)
    assert fallback.shape == rows.shape and fallback[100] < 0.3  # a rolling ball, under the band


def test_the_straight_line_joins_the_quiet_ends():
    rows = np.arange(300, dtype=float)
    slope = 0.1 + 0.001 * rows
    band = 0.5 * np.exp(-0.5 * ((rows - 150) / 4) ** 2)
    baseline = BACKGROUNDS.get("linear").estimate(slope + band, BACKGROUNDS.params("linear"))
    assert baseline == pytest.approx(slope, abs=0.01)
