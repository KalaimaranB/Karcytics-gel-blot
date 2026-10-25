"""How far a blot is tilted: the turn that makes its bands horizontal.

Bands are horizontal edges. Turned to the right angle, each band's edges
line up in one row, so the edge image summed along rows is as spiky as it
gets (largest variance). Two things keep that honest:

* Only a central disc is scored. A disc looks the same at every angle, so
  no corner of the image (or of the empty space a turn adds) moves in or
  out of the sum as the angle changes; the old detector's score drifted
  with that and read a 2° tilt as −7.75°.
* The edge strength is capped at its 99th percentile, so dust specks and
  the membrane's edge don't outvote the bands.

A coarse sweep (0.25°) is refined to 0.05°.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter, sobel
from skimage.transform import resize, rotate

_LONGEST_SIDE = 300  # px: the image is shrunk to this for the sweep (tilt doesn't need detail)
_COARSE, _FINE = 0.25, 0.05
_CAP_PERCENTILE = 99


def _edges(signal: NDArray[np.float64]) -> NDArray[np.float64]:
    h, w = signal.shape
    scale = min(1.0, _LONGEST_SIDE / max(h, w))
    small = (
        resize(
            signal,
            (max(1, int(h * scale)), max(1, int(w * scale))),
            anti_aliasing=True,
            preserve_range=True,
        )
        if scale < 1.0
        else signal
    )
    edges = np.abs(sobel(gaussian_filter(np.nan_to_num(small), 1.0), axis=0))
    edges = np.minimum(edges, np.percentile(edges, _CAP_PERCENTILE))
    h, w = edges.shape
    yy, xx = np.mgrid[:h, :w]
    radius = min(h, w) / 2
    disc = (yy - (h - 1) / 2) ** 2 + (xx - (w - 1) / 2) ** 2 <= radius**2
    return np.where(disc, edges, 0.0)


def _score(edges: NDArray[np.float64], angle: float) -> float:
    turned = rotate(edges, angle, resize=False, order=1, preserve_range=True)
    return float(np.var(turned.sum(axis=1)))


def detect_tilt(signal: NDArray[np.float64], search: float = 15.0) -> float:
    """The turn (degrees, anticlockwise, as ``Orientation.angle``) that levels the bands of `signal`."""
    edges = _edges(signal)
    if not edges.any():
        return 0.0
    coarse = np.arange(-search, search + 1e-9, _COARSE)
    best = max(coarse, key=lambda a: _score(edges, float(a)))
    fine = np.arange(best - _COARSE, best + _COARSE + 1e-9, _FINE)
    return round(float(max(fine, key=lambda a: _score(edges, float(a)))), 2)
