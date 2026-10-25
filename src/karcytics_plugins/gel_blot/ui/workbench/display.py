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


def stretched(signal: np.ndarray) -> np.ndarray:
    """`signal` (bands positive, NaN where there is no image) spread over 0–1 by its own range.

    From its median (the membrane, mostly: 0) to its 99.5th percentile (the
    strongest bands: 1), so two images exposed differently (a chemi blot and
    a phone photo) look alike side by side.
    """
    finite = signal[np.isfinite(signal)]
    if finite.size == 0:
        return np.zeros_like(signal)
    low, high = np.percentile(finite, (50.0, 99.5))
    return np.clip((np.nan_to_num(signal, nan=low) - low) / max(high - low, 1e-6), 0.0, 1.0)


def overlay(blot: np.ndarray, other: np.ndarray, colours: bool = True) -> np.ndarray:
    """The blot and another image lined up on it, as one RGB picture (H × W × 3, 0–1).

    In colours, each is given its own contrast and its own ink: a band on
    the blot alone shows green, one on the other image alone magenta, and
    where both have one it is dark. So lanes and ladder that line up read
    as grey and black; any coloured fringe shows which way it is off.
    Without colours, the other image alone, as it would print.
    """
    other_ink = stretched(other)
    if not colours:
        grey = 1.0 - other_ink
        return np.dstack((grey, grey, grey))
    blot_ink = stretched(np.where(np.isfinite(other), blot, np.nan))
    blot_ink = np.where(np.isfinite(other), blot_ink, 0.0)
    return np.dstack((1.0 - blot_ink, 1.0 - other_ink, 1.0 - blot_ink))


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
