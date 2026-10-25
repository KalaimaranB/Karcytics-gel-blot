"""Blot images: the raw pixels, never modified, and how to read signal from them.

An image file is read once into a :class:`BlotImage` (native dtype, colour
kept for the signal conversion). What the user decides about it lives in
an :class:`ImageEntry`: its role, its :class:`Orientation`, crop and
display range. ``measure`` turns the two into the signal and saturation
mask every stage works on; rotation resamples there, once, and the
session caches the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np
from karcytics_sdk.contrib.imaging import read_image
from numpy.typing import NDArray
from skimage.transform import rotate

from ..tilt import detect_tilt
from . import signal
from .geometry import Rect
from .placement import Placement


class ImageRole(StrEnum):
    """What an image of the membrane is for."""

    SIGNAL = "signal"  # the target's detection (chemiluminescence, fluorescence, film)
    TOTAL_PROTEIN = "total_protein"  # Ponceau, Coomassie, stain-free (Phase 4)
    MARKER = "marker"  # a colour photo of the prestained ladder (Phase 4)

    @property
    def label(self) -> str:
        return {"signal": "Signal", "total_protein": "Total protein", "marker": "Ladder photo"}[
            self.value
        ]


@dataclass(frozen=True)
class Orientation:
    """How the raw image is turned to put lanes vertical and the wells at the top.

    Applied in this order: quarter turns (anticlockwise), mirror left–right,
    mirror top–bottom, then a fine rotation of ``angle`` degrees
    (anticlockwise). ``dark_bands`` says which way signal runs; None until
    it has been detected.
    """

    quarter_turns: int = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False
    angle: float = 0.0
    dark_bands: bool | None = None

    def apply(self, array: NDArray, fill: float = 0.0, order: int = 1) -> NDArray:
        """`array` turned by this orientation; new corners take `fill`."""
        out = np.rot90(array, self.quarter_turns % 4)
        if self.flip_horizontal:
            out = out[:, ::-1]
        if self.flip_vertical:
            out = out[::-1]
        if abs(self.angle) >= 0.01:
            out = rotate(
                out.astype(np.float64),
                self.angle,
                resize=True,
                mode="constant",
                cval=fill,
                order=order,
                preserve_range=True,
            )
        return np.ascontiguousarray(out)

    def to_dict(self) -> dict[str, Any]:
        return {
            "quarter_turns": self.quarter_turns,
            "flip_horizontal": self.flip_horizontal,
            "flip_vertical": self.flip_vertical,
            "angle": self.angle,
            "dark_bands": self.dark_bands,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Orientation:
        return cls(
            int(data.get("quarter_turns", 0)),
            bool(data.get("flip_horizontal", False)),
            bool(data.get("flip_vertical", False)),
            float(data.get("angle", 0.0)),
            data.get("dark_bands"),
        )


@dataclass(frozen=True)
class DisplayRange:
    """The signal values shown as black and white. Display only: never measured."""

    low: float = 0.0
    high: float = 1.0


@dataclass(frozen=True)
class ImageEntry:
    """One image of the membrane and everything the user decided about it."""

    path: str
    name: str = ""
    role: ImageRole = ImageRole.SIGNAL
    exposure_s: float | None = None
    channel: str = signal.AUTO
    orientation: Orientation = Orientation()
    crop: Rect | None = None
    display: DisplayRange = DisplayRange()
    exclusions: tuple[Rect, ...] = ()
    placement: Placement | None = None  # where it sits on the measured image (None: not yet)

    @property
    def title(self) -> str:
        return self.name or Path(self.path).name

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "name": self.name,
            "role": self.role.value,
            "exposure_s": self.exposure_s,
            "channel": self.channel,
            "orientation": self.orientation.to_dict(),
            "crop": self.crop.to_dict() if self.crop else None,
            "display": [self.display.low, self.display.high],
            "exclusions": [r.to_dict() for r in self.exclusions],
            "placement": self.placement.to_dict() if self.placement else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageEntry:
        low, high = data.get("display", [0.0, 1.0])
        return cls(
            path=str(data["path"]),
            name=str(data.get("name", "")),
            role=ImageRole(data.get("role", "signal")),
            exposure_s=data.get("exposure_s"),
            channel=str(data.get("channel", signal.AUTO)),
            orientation=Orientation.from_dict(data.get("orientation", {})),
            crop=Rect.from_dict(data["crop"]) if data.get("crop") else None,
            display=DisplayRange(float(low), float(high)),
            exclusions=tuple(Rect.from_dict(r) for r in data.get("exclusions", [])),
            placement=Placement.from_dict(data["placement"]) if data.get("placement") else None,
        )


@dataclass
class BlotImage:
    """An image file's pixels: (rows, columns) or (rows, columns, colour), native dtype."""

    raw: NDArray
    path: Path
    channel_names: list[str] = field(default_factory=list)

    @classmethod
    def from_file(cls, path: str | Path) -> BlotImage:
        data = read_image(path)
        names = list(data.channel_names)
        planes = [
            data.plane(c=c) for c in range(data.sizes["C"]) if not names or names[c] != "Alpha"
        ]
        names = [n for n in names if n != "Alpha"]
        raw = planes[0] if len(planes) == 1 else np.stack(planes, axis=-1)
        return cls(raw=raw, path=Path(path), channel_names=names)

    @property
    def full_scale(self) -> float:
        return signal.detector_max(self.raw)

    @property
    def bit_depth(self) -> int:
        """The detector's bit depth (12 for a 12-bit camera saved as 16 bits, when it shows)."""
        if not np.issubdtype(self.raw.dtype, np.integer):
            return 32
        return int(round(np.log2(self.full_scale + 1)))

    @property
    def is_colour(self) -> bool:
        return self.raw.ndim == 3

    @property
    def shape(self) -> tuple[int, int]:
        return int(self.raw.shape[0]), int(self.raw.shape[1])

    def grey(self, channel: str | int = signal.AUTO) -> NDArray[np.float64]:
        return signal.to_grey(self.raw, self.full_scale, channel)


@dataclass
class Measured:
    """What the stages read: signal (bands positive, 0–1) and which pixels clipped."""

    signal: NDArray[np.float64]
    saturated: NDArray[np.bool_]
    dark_bands: bool
    inside: NDArray[np.bool_] | None = None  # pixels from the image (a turn adds empty corners)

    def signal_inside(self) -> NDArray[np.float64]:
        """The signal with the corners a turn added set to NaN, for finders that must ignore them."""
        return self.signal if self.inside is None else np.where(self.inside, self.signal, np.nan)


def measure(image: BlotImage, entry: ImageEntry) -> Measured:
    """The oriented signal and saturation mask of `image` as `entry` describes it."""
    grey = image.grey(_channel(entry.channel))
    dark = entry.orientation.dark_bands
    if dark is None:
        dark = signal.bands_are_dark(grey)
    sig = signal.to_signal(grey, dark)
    # A saturated pixel sits at the end of the range where signal is strongest.
    clipped = grey <= 0.0 if dark else grey >= 1.0
    sig = entry.orientation.apply(sig, fill=0.0)
    mask = entry.orientation.apply(clipped.astype(np.float64), fill=0.0, order=0) > 0.5
    inside = entry.orientation.apply(np.ones(grey.shape), fill=0.0, order=0) > 0.5
    return Measured(signal=np.clip(sig, 0.0, 1.0), saturated=mask, dark_bands=dark, inside=inside)


def without_exclusions(measured: Measured, rects: tuple[Rect, ...]) -> Measured:
    """`measured` with each excluded rectangle filled in from its sides, row by row.

    A speck or bubble is replaced by a straight line between the pixels just
    left and right of it on each row, so a speck on a band is filled with
    band and one on the membrane with membrane, and nothing in it is
    counted. Its pixels no longer count as saturated either.
    """
    if not rects:
        return measured
    sig, sat = measured.signal.copy(), measured.saturated.copy()
    h, w = sig.shape
    for rect in rects:
        r = rect.clipped((h, w))
        if r.width <= 0 or r.height <= 0:
            continue
        left, right = max(r.x - 1, 0), min(r.right, w - 1)
        rows = slice(r.y, r.bottom)
        a, b = sig[rows, left], sig[rows, right]
        t = (np.arange(r.x, r.right) - left) / max(right - left, 1)
        sig[rows, r.x : r.right] = a[:, None] + (b - a)[:, None] * t[None, :]
        sat[rows, r.x : r.right] = False
    return replace(measured, signal=sig, saturated=sat)


#: Largest tilt looked for when straightening automatically, in degrees.
_TILT_RANGE = 15.0
#: Smaller automatic tilts are ignored, in degrees.
_MIN_TILT = 1.0


def auto_orientation(image: BlotImage, entry: ImageEntry) -> Orientation:
    """`entry`'s orientation with the band polarity and tilt detected."""
    grey = image.grey(_channel(entry.channel))
    dark = signal.bands_are_dark(grey)
    turned = Orientation(
        entry.orientation.quarter_turns,
        entry.orientation.flip_horizontal,
        entry.orientation.flip_vertical,
    ).apply(grey, fill=1.0 if dark else 0.0)
    angle = detect_tilt(turned, search=_TILT_RANGE)
    if abs(angle) >= _TILT_RANGE - 0.5 or abs(angle) < _MIN_TILT:
        # The search's edge is where it lands when nothing is tilted (no clear
        # peak), and a fraction of a degree is within its error (a smiling gel
        # reads as one): leave the image straight; the user can still turn it.
        angle = 0.0
    return Orientation(
        entry.orientation.quarter_turns,
        entry.orientation.flip_horizontal,
        entry.orientation.flip_vertical,
        angle,
        dark,
    )


def _channel(choice: str) -> str | int:
    return int(choice) if choice.isdigit() else choice
