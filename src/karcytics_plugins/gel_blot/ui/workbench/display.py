"""The image as the user sees it, shared by the canvas, the panes, the thumbnails and the figure."""

from __future__ import annotations

import numpy as np
from karcytics_sdk.plugin import array_to_pixmap
from PySide6.QtGui import QPixmap

from ...analysis.session import BlotSession


def display_image(signal: np.ndarray, dark_bands: bool, low: float, high: float) -> np.ndarray:
    """What the user sees: the image as the imager wrote it, stretched between `low` and `high`."""
    shown = 1.0 - signal if dark_bands else signal
    return np.clip((shown - low) / max(high - low, 1e-6), 0.0, 1.0)


def shown_image(session: BlotSession) -> np.ndarray | None:
    """The session's oriented image, grey 0–1, with its display contrast."""
    measured, entry = session.measured(), session.membrane.image
    if measured is None or entry is None:
        return None
    return display_image(
        measured.signal, measured.dark_bands, entry.display.low, entry.display.high
    )


def pixmap(array: np.ndarray) -> QPixmap:
    return array_to_pixmap(array)
