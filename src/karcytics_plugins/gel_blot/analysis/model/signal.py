"""From pixels to signal: one number per pixel that grows with the amount of stain.

Every measurement works on *signal*: float64 in [0, 1], 0 for an empty
membrane and higher where there is more protein, whatever the imager wrote
(dark bands on a light background for film and most chemiluminescence
exports, light bands on dark for fluorescence). Display contrast never
enters it, so changing how an image looks never changes a number.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

#: How a colour image becomes grey: "auto" picks the most contrasted channel
#: (or luminance when all channels carry the same picture), "luminance"
#: mixes them, a number picks that channel.
AUTO = "auto"
LUMINANCE = "luminance"

_LUMINANCE_WEIGHTS = np.array([0.2125, 0.7154, 0.0721])  # ITU-R BT.709, as skimage.rgb2gray
_SAME_PICTURE = 0.02  # channels within 2 % of full scale of each other are one grey picture


def detector_max(raw: NDArray) -> float:
    """The value a saturated pixel holds: the dtype's maximum, or 1.0 for float images."""
    if np.issubdtype(raw.dtype, np.integer):
        return float(np.iinfo(raw.dtype).max)
    return 1.0


def pick_channel(raw: NDArray, full_scale: float) -> int | None:
    """The channel with the most contrast in a colour image; None for grey or grey-as-RGB."""
    if raw.ndim != 3:
        return None
    channels = raw[..., :3].astype(np.float64) / full_scale
    if float(np.max(np.abs(channels - channels.mean(axis=2, keepdims=True)))) < _SAME_PICTURE:
        return None
    spread = [
        float(np.percentile(c, 99.5) - np.percentile(c, 0.5)) for c in np.moveaxis(channels, 2, 0)
    ]
    return int(np.argmax(spread))


def to_grey(raw: NDArray, full_scale: float, channel: str | int = AUTO) -> NDArray[np.float64]:
    """`raw` as float64 grey in [0, 1] (0 = black, 1 = full scale)."""
    image = raw.astype(np.float64) / full_scale
    if image.ndim == 2:
        return np.clip(image, 0.0, 1.0)
    if channel == AUTO:
        picked = pick_channel(raw, full_scale)
        channel = LUMINANCE if picked is None else picked
    grey = image[..., :3] @ _LUMINANCE_WEIGHTS if channel == LUMINANCE else image[..., int(channel)]
    return np.clip(grey, 0.0, 1.0)


def bands_are_dark(grey: NDArray[np.float64]) -> bool:
    """Whether bands are darker than the membrane (film, most chemiluminescence exports).

    Most of a blot is empty membrane, so the median pixel is background: a
    light background means dark bands.
    """
    return float(np.median(grey)) >= 0.5


def to_signal(grey: NDArray[np.float64], dark_bands: bool) -> NDArray[np.float64]:
    """Grey → signal: inverted for dark bands, as is for light bands."""
    return 1.0 - grey if dark_bands else grey.copy()
