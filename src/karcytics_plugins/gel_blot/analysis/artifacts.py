"""Specks and blotches inside lanes: dust, bubbles and stray spots that aren't protein.

A band runs across its lane; a speck of dust is small in both directions.
Each pixel is compared with a running median along its row (a lane wide)
and one down its column: a band stands above the column's median but not
the row's, a smooth lane or smear above neither, a speck above both. What
rises far above both (a robust multiple of the image noise), stays small
and compact is a speck. ``find_specks`` returns padded rectangles ready to be
excluded (``ImageCommands.exclude``), which fills them in from their sides.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from .model.geometry import LaneGeometry, Rect

#: A speck rises this many robust SDs of the image noise above its row's running median.
MIN_RISE = 8.0
#: …and at least this share of the signal around it (a band's bright middle is a gentler bump).
MIN_CONTRAST = 0.5
#: Fewer pixels than this is noise (a lone hot pixel), not dust.
MIN_PIXELS = 4
#: Wider than this share of the lane, it runs across the lane like a band: not a speck.
MAX_WIDTH = 0.45
#: Taller than this many rows, it is a smear or a streak, for the user to judge: not a speck.
MAX_HEIGHT = 25
_DOWN_ROWS = 31  # the running median down a column spans this many rows (several band widths)
_MAX_ASPECT = 3  # a speck is round-ish; a longer streak is left to the user
_PAD = 2  # pixels around a speck that are excluded with it (its blurred rim)


def _noise(signal: NDArray[np.float64]) -> float:
    """Pixel noise: the MAD of the difference between neighbouring columns (as σ of one pixel)."""
    diff = np.diff(signal, axis=1)
    diff = diff[np.isfinite(diff)]
    if diff.size == 0:
        return 0.0
    return float(np.median(np.abs(diff - np.median(diff)))) * 1.4826 / np.sqrt(2)


def find_specks(signal: NDArray[np.float64], lanes: LaneGeometry) -> list[Rect]:
    """Rectangles around the specks inside `lanes` (signal: bands positive), top to bottom."""
    if not lanes.lanes:
        return []
    h, w = signal.shape
    noise = max(_noise(signal[lanes.top : lanes.bottom]), 1e-4)
    rects: list[Rect] = []
    for lane in lanes.lanes:
        left, right = max(0, lane.left), min(w, lane.right)
        width = right - left
        if width < 4:  # noqa: PLR2004 - too narrow to tell a speck from a band
            continue
        strip = np.nan_to_num(signal[lanes.top : lanes.bottom, left:right])
        across = ndimage.median_filter(strip, size=(1, max(3, width | 1)), mode="nearest")
        down = ndimage.median_filter(strip, size=(_DOWN_ROWS, 1), mode="nearest")
        around = np.maximum(across, down)
        rise = strip - around
        candidates = (rise > MIN_RISE * noise) & (rise > MIN_CONTRAST * around)
        labels, count = ndimage.label(candidates)
        sizes = np.bincount(labels.ravel(), minlength=count + 1)
        for index, box in enumerate(ndimage.find_objects(labels)[:count], start=1):
            if box is None or sizes[index] < MIN_PIXELS:
                continue
            rows, cols = box
            tall, wide = rows.stop - rows.start, cols.stop - cols.start
            if (
                wide > MAX_WIDTH * width
                or tall > MAX_HEIGHT
                or max(tall, wide) > _MAX_ASPECT * min(tall, wide)
            ):
                continue
            x = left + cols.start - _PAD
            y = lanes.top + rows.start - _PAD
            rects.append(Rect(x, y, wide + 2 * _PAD, tall + 2 * _PAD).clipped((h, w)))
    return sorted(rects, key=lambda r: (r.y, r.x))
