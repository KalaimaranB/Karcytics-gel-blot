"""The image as the user sees it, shared by the canvas, the panes, the thumbnails and the figure."""

from __future__ import annotations

import numpy as np
from karcytics_sdk.plugin import array_to_pixmap
from PySide6.QtCore import Qt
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


def other_image(session: BlotSession, index: int) -> np.ndarray | None:
    """Image `index` of the membrane in its own frame, grey 0–1, as the imager wrote it."""
    m = session.membrane
    measured = session.derive.measured_at(m, index)
    if measured is None or not 0 <= index < len(m.images):
        return None
    display = m.images[index].display
    return display_image(measured.signal, measured.dark_bands, display.low, display.high)


def fitted_pixmap(array: np.ndarray, width: int, height: int) -> QPixmap:
    """`array` (grey 0–1) as a pixmap fitted inside `width` × `height`."""
    return pixmap(array).scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
