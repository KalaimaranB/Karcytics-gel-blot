"""Shared pytest fixtures for the gel_blot plugin test suite.

Unlike flow-cytometry's conftest.py, this does not replace karcytics_sdk
with a hand-maintained MagicMock shim. The real karcytics_sdk (resolved via
the `[tool.uv.sources]` sibling-repo editable install — see pyproject.toml)
imports and instantiates cleanly under `QT_QPA_PLATFORM=offscreen` with no
Hub process required, so tests exercise the actual SDK contract instead of
a mock that can silently drift out of sync with it.
"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    # On Windows the offscreen plugin reads fonts from QT_QPA_FONTDIR, not from the system, and
    # PySide6 ships none: text was measured with no font at all and came out far too wide.
    os.environ.setdefault(
        "QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    )

_repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_repo_root, "src"))

from collections.abc import Callable  # noqa: E402 - after the sys.path setup above
from pathlib import Path  # noqa: E402 - after the sys.path setup above

import numpy as np  # noqa: E402 - after the sys.path setup above
import pytest  # noqa: E402 - after the sys.path setup above

PRIVATE_DATA = Path(_repo_root) / "tests" / "data" / "private"


@pytest.fixture
def real_image() -> Callable[[str], Path]:
    """Return the path of one of the user's own images, or skip the test.

    The images live in ``tests/data/private/``, which is gitignored because
    the repo is public, so CI and other clones never have them.
    """

    def _get(name: str) -> Path:
        path = PRIVATE_DATA / name
        if not path.is_file():
            pytest.skip(f"real image {name} is not in tests/data/private/")
        return path

    return _get


PUBLIC_DATA = Path(_repo_root) / "tests" / "data" / "public"


@pytest.fixture
def public_image() -> Callable[[str], Path]:
    """Return the path of a public test image (see its manifest), or skip the test.

    Real imager exports, openly licensed, fetched by
    ``scripts/fetch_public_images.py``; not kept in the repository.
    """

    def _get(name: str) -> Path:
        path = PUBLIC_DATA / name
        if not path.is_file():
            pytest.skip(f"public image {name} not fetched (scripts/fetch_public_images.py)")
        return path

    return _get


@pytest.fixture
def blank_image() -> np.ndarray:
    """A flat, featureless grayscale image — useful for shape/plumbing tests."""
    return np.full((200, 400), 0.9, dtype=np.float64)


@pytest.fixture
def synthetic_blot_image() -> np.ndarray:
    """A grayscale image with 4 vertical lanes, each containing one dark band.

    Background is bright (~0.9); lanes are darker columns; each lane has one
    darker horizontal band roughly in its middle third — mimics a real western
    blot closely enough to exercise lane/band detection without needing a
    real fixture image on disk.
    """
    height, width = 300, 400
    image = np.full((height, width), 0.9, dtype=np.float64)

    lane_width = width // 4
    for lane_idx in range(4):
        x0 = lane_idx * lane_width + lane_width // 4
        x1 = (lane_idx + 1) * lane_width - lane_width // 4
        band_y = 100 + lane_idx * 20
        image[band_y - 8 : band_y + 8, x0:x1] = 0.2

    return image
