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
_FLOAT_HEADROOM = 1e-6
_COLOUR_SAMPLES = (3, 4)  # RGB and RGBA: one colour picture, not separate detector channels
_SAME_PICTURE = 0.02  # channels within 2 % of full scale of each other are one grey picture


#: Detectors whose counts are stored in 16 bits but don't fill them (10, 12 and 14 bits).
_NARROW_DETECTORS = (10, 12, 14)


def detector_max(raw: NDArray) -> float:
    """The value a saturated pixel holds: the detector's ceiling, or 1.0 for float images.

    A 12- or 14-bit camera saved as 16 bits never goes above 4095 or 16383,
    so the ceiling is the smallest of 10, 12, 14 and 16 bits that holds the
    brightest pixel. Read against 65535 instead, its light background would
    look almost black and its bands the wrong way round. A real 16-bit image
    is not misread: its background alone sits far above 16383 (dark bands),
    and for light bands a lower ceiling only rescales every value alike.
    """
    if not np.issubdtype(raw.dtype, np.integer):
        # Float exports carry no detector ceiling. In [0, 1] they are already a share of full
        # scale; beyond it (LI-COR's float intensities run to thousands) the brightest pixel
        # sets the scale, just above it, so nothing is called saturated for want of a ceiling.
        finite = raw[np.isfinite(raw)]
        brightest = float(finite.max()) if finite.size else 0.0
        return 1.0 if brightest <= 1.0 else brightest * (1 + _FLOAT_HEADROOM)
    if raw.dtype.itemsize == 2:  # noqa: PLR2004 - 16-bit containers
        brightest = int(raw.max()) if raw.size else 0
        for bits in _NARROW_DETECTORS:
            if brightest < 2**bits:
                return float(2**bits - 1)
    return float(np.iinfo(raw.dtype).max)


_COLOUR_NAMES = frozenset({"Red", "Green", "Blue", "Alpha"})


def separate_channels(names: list[str], samples: int, eight_bit: bool = False) -> bool:
    """Whether a file's channels are separate detector channels (LI-COR 700/800, iBright,
    Azure), each its own image of the membrane, rather than one colour picture.

    Three or four 8-bit samples are a colour picture (a photo, an RGB overlay), whatever the
    file calls them: detector channels are stored at 16 bits or as floats.
    """
    if samples < 2:  # noqa: PLR2004 - one channel is a grey image
        return False
    if eight_bit and samples in _COLOUR_SAMPLES:
        return False
    if names:
        return not set(names) <= _COLOUR_NAMES
    return samples not in _COLOUR_SAMPLES


def pick_channel(raw: NDArray, full_scale: float) -> int | None:
    """The channel with the most contrast in a colour image; None for grey or grey-as-RGB."""
    if raw.ndim != 3:
        return None
    channels = raw.astype(np.float64) / full_scale
    if raw.shape[2] in _COLOUR_SAMPLES:
        channels = channels[..., :3]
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
    if channel == LUMINANCE:
        rgb = image.shape[2] in _COLOUR_SAMPLES
        grey = image[..., :3] @ _LUMINANCE_WEIGHTS if rgb else image.mean(axis=2)
    else:
        grey = image[..., int(channel)]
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
