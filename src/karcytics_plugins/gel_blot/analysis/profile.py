"""Lane profiles: signal summarised across the middle of a lane, top to bottom."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import uniform_filter1d

from .model.geometry import Lane

#: The share of a lane's width (centred) summarised into its profile. Edges are
#: left out because lane borders are rarely exact.
SAMPLE_FRACTION = 0.5


def strip(
    image: NDArray, lane: Lane, top: int, bottom: int, fraction: float = SAMPLE_FRACTION
) -> NDArray:
    """The centred columns of `lane` used for its profile."""
    centre = (lane.left + lane.right) // 2
    half = max(1, int(lane.width * fraction / 2))
    return image[top:bottom, max(lane.left, centre - half) : min(lane.right, centre + half)]


def lane_profile(
    signal: NDArray[np.float64], lane: Lane, top: int, bottom: int
) -> NDArray[np.float64]:
    """The median across the lane's centre, lightly smoothed (3 rows) against pixel noise."""
    return uniform_filter1d(np.median(strip(signal, lane, top, bottom), axis=1), size=3)
