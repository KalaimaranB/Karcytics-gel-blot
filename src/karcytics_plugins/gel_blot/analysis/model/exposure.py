"""The exposure time an imager wrote into a file, when it wrote one.

Imagers don't agree on where: some put "Exposure: 30 s" in the TIFF
description, some in their own text tags, PNG exports in a text chunk.
This looks for an exposure in all the text a file carries and reads the
number with its unit. Nothing found is normal; the user can type it.
"""

from __future__ import annotations

import re
from pathlib import Path

import tifffile
from PIL import Image

_EXPOSURE = re.compile(
    r"exposure[ _-]?(?:time)?[^0-9a-z]{0,6}([0-9]+(?:\.[0-9]+)?)\s*(ms|msec|s|sec|seconds?|min)?",
    re.IGNORECASE,
)
_TO_SECONDS = {"ms": 1e-3, "msec": 1e-3, "min": 60.0}


def exposure_in(text: str) -> float | None:
    """The first exposure time in `text`, in seconds (a bare number is taken as seconds)."""
    match = _EXPOSURE.search(text)
    if match is None:
        return None
    unit = (match.group(2) or "s").lower()
    return float(match.group(1)) * _TO_SECONDS.get(unit, 1.0)


def _texts(path: Path) -> list[str]:
    if path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages.first
            return [str(tag.value) for tag in page.tags if isinstance(tag.value, str)]
    with Image.open(path) as image:
        return [str(v) for v in image.info.values() if isinstance(v, str)]


def exposure_seconds(path: str | Path) -> float | None:
    """The exposure `path` records, in seconds, or None."""
    try:
        texts = _texts(Path(path))
    except (OSError, ValueError):
        return None
    for text in texts:
        found = exposure_in(text)
        if found is not None:
            return found
    return None
