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
import tifffile
from karcytics_sdk.contrib.imaging import read_image
from numpy.typing import NDArray
from skimage.transform import rotate

from ..membrane_photo import flatten_lighting, rectify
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

    @property
    def resamples(self) -> bool:
        """Whether a fine angle resamples the pixels (and adds empty corners); quarter turns and
        mirrors only move them.
        """
        return abs(self.angle) >= 0.01

    def apply(self, array: NDArray, fill: float = 0.0, order: int = 1) -> NDArray:
        """`array` turned by this orientation; new corners take `fill`."""
        out = np.rot90(array, self.quarter_turns % 4)
        if self.flip_horizontal:
            out = out[:, ::-1]
        if self.flip_vertical:
            out = out[::-1]
        if self.resamples:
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


def _turned_shape(o: Orientation, shape: tuple[int, int]) -> tuple[int, int]:
    """(height, width) after `o`'s quarter turns and mirrors (before its fine angle)."""
    h, w = shape
    return (w, h) if o.quarter_turns % 2 else (h, w)


def _rotated_shape(angle: float, shape: tuple[int, int]) -> tuple[int, int]:
    """(height, width) of an image of `shape` rotated by `angle` with ``resize=True`` (skimage)."""
    if abs(angle) < 0.01:
        return shape
    h, w = shape
    c, s = abs(np.cos(np.radians(angle))), abs(np.sin(np.radians(angle)))
    return int(np.around(c * (h - 1) + s * (w - 1) + 1)), int(
        np.around(c * (w - 1) + s * (h - 1) + 1)
    )


def to_oriented(o: Orientation, shape: tuple[int, int], x: float, y: float) -> tuple[float, float]:
    """Where raw pixel (`x`, `y`) of an image of `shape` (h, w) lands after ``o.apply``."""
    h, w = shape
    for _ in range(o.quarter_turns % 4):  # np.rot90: anticlockwise
        x, y, h, w = y, w - 1 - x, w, h
    if o.flip_horizontal:
        x = w - 1 - x
    if o.flip_vertical:
        y = h - 1 - y
    if o.resamples:
        rh, rw = _rotated_shape(o.angle, (h, w))
        a = np.radians(o.angle)
        dx, dy = x - (w - 1) / 2, y - (h - 1) / 2
        x = np.cos(a) * dx + np.sin(a) * dy + (rw - 1) / 2
        y = -np.sin(a) * dx + np.cos(a) * dy + (rh - 1) / 2
    return float(x), float(y)


def from_oriented(
    o: Orientation, shape: tuple[int, int], x: float, y: float
) -> tuple[float, float]:
    """The raw pixel of an image of `shape` (h, w) that ``o.apply`` puts at (`x`, `y`)."""
    h, w = _turned_shape(o, shape)
    if o.resamples:
        rh, rw = _rotated_shape(o.angle, (h, w))
        a = np.radians(o.angle)
        dx, dy = x - (rw - 1) / 2, y - (rh - 1) / 2
        x = np.cos(a) * dx - np.sin(a) * dy + (w - 1) / 2
        y = np.sin(a) * dx + np.cos(a) * dy + (h - 1) / 2
    if o.flip_vertical:
        y = h - 1 - y
    if o.flip_horizontal:
        x = w - 1 - x
    for _ in range(o.quarter_turns % 4):  # undo one anticlockwise quarter turn
        x, y, h, w = h - 1 - y, x, w, h
    return float(x), float(y)


def follow_crop(
    crop: Rect, before: Orientation, after: Orientation, shape: tuple[int, int]
) -> Rect:
    """`crop` (drawn on the image turned `before`) moved to frame the same membrane once it is
    turned `after`: its centre follows the turn and it keeps its size (width and height swap
    with an odd quarter turn). `shape` is the raw image's (h, w).
    """
    cx, cy = crop.x + crop.width / 2, crop.y + crop.height / 2
    nx, ny = to_oriented(after, shape, *from_oriented(before, shape, cx, cy))
    w, h = crop.width, crop.height
    if (after.quarter_turns - before.quarter_turns) % 2:
        w, h = h, w
    return Rect(int(round(nx - w / 2)), int(round(ny - h / 2)), w, h)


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
    # A photo's membrane corners in raw pixels (TL, TR, BR, BL): squared up before anything else.
    corners: tuple[tuple[float, float], ...] | None = None
    flatten: bool = False  # divide out uneven lighting (a phone photo), before orientation

    @property
    def key(self) -> str:
        """Which image of the membrane this is: its file and channel (a file can hold several)."""
        return f"{self.path}#{self.channel}"

    @property
    def prepared(self) -> bool:
        """Whether the raw pixels are squared up or flattened before orientation."""
        return self.corners is not None or self.flatten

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
            "corners": [list(c) for c in self.corners] if self.corners else None,
            "flatten": self.flatten,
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
            corners=tuple((float(x), float(y)) for x, y in data["corners"])
            if data.get("corners")
            else None,
            flatten=bool(data.get("flatten", False)),
        )


_MD_SQUARE_ROOT, _MD_LINEAR = 2, 128  # MD-GEL MDFileTag: how the pixels are stored
_MD_STORED_MAX = 65535.0


def read_md_gel(path: str | Path) -> NDArray[np.float64]:
    """A Molecular Dynamics / Typhoon ``.gel`` file as linear signal in [0, 1] (float64).

    A ``.gel`` is a TIFF whose MD tags say how counts are stored: as their
    square root (MDFileTag 2, so the count is stored² × scale) or linearly
    (128). The scale cancels out: a pixel's share of full scale is
    (stored / 65535)² or stored / 65535, so a saturated pixel reads 1.
    """
    with tifffile.TiffFile(path) as tif:
        meta = tif.mdgel_metadata
        if meta is None:
            raise ValueError(
                f"{Path(path).name} is not a Molecular Dynamics .gel file (no MD tags)"
            )
        stored = np.asarray(tif.pages[0].asarray(), dtype=np.float64)  # the page as written
    share = stored / _MD_STORED_MAX
    if meta["FileTag"] == _MD_SQUARE_ROOT:
        share = share**2
    elif meta["FileTag"] != _MD_LINEAR:
        share = stored / (float(stored.max()) or 1.0)
    return np.clip(share, 0.0, 1.0)


#: Up to this many pages without a channel axis are read as channels; more is a stack, not a blot.
_MAX_PAGES = 8


@dataclass
class BlotImage:
    """An image file's pixels: (rows, columns) or (rows, columns, colour), native dtype."""

    raw: NDArray
    path: Path
    channel_names: list[str] = field(default_factory=list)

    @classmethod
    def from_file(cls, path: str | Path) -> BlotImage:
        if Path(path).suffix.lower() == ".gel":
            return cls(raw=read_md_gel(path), path=Path(path), channel_names=[])
        data = read_image(path)
        names = list(data.channel_names)
        sizes = data.sizes
        if sizes["C"] == 1 and 1 < sizes["Z"] * sizes["T"] <= _MAX_PAGES:
            # Pages with no channel axis in the metadata: a blot has no z-stack or time
            # series, so each page is a detector channel (a 700/800 export without names).
            planes = [data.plane(z=z, t=t) for t in range(sizes["T"]) for z in range(sizes["Z"])]
            return cls(raw=np.stack(planes, axis=-1), path=Path(path),
                       channel_names=[f"Page {i + 1}" for i in range(len(planes))])  # fmt: skip
        planes = [data.plane(c=c) for c in range(sizes["C"]) if not names or names[c] != "Alpha"]
        names = [n for n in names if n != "Alpha"]
        raw = planes[0] if len(planes) == 1 else np.stack(planes, axis=-1)
        return cls(raw=raw, path=Path(path), channel_names=names)

    def prepared(self, entry: ImageEntry) -> BlotImage:
        """These pixels squared up to `entry`'s membrane corners and flattened, as it asks."""
        raw = self.raw
        if entry.corners is not None:
            raw = rectify(raw, entry.corners)
        if entry.flatten:
            raw = flatten_lighting(raw)
        return BlotImage(raw=raw, path=self.path, channel_names=list(self.channel_names))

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
    def separate_channels(self) -> bool:
        """Whether its channels are separate images (fluorescence), not one colour picture."""
        return self.is_colour and signal.separate_channels(
            self.channel_names, int(self.raw.shape[2]), eight_bit=self.raw.dtype == np.uint8
        )

    def channel_label(self, index: int) -> str:
        names = self.channel_names
        return names[index] if index < len(names) and names[index] else f"Channel {index + 1}"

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
    o = entry.orientation
    sig = o.apply(sig, fill=0.0)
    inside: NDArray[np.bool_] | None = None  # quarter turns and mirrors add no empty corners
    if o.resamples:
        mask = o.apply(clipped.astype(np.float64), fill=0.0, order=0) > 0.5
        inside = o.apply(np.ones(grey.shape), fill=0.0, order=0) > 0.5
    else:
        mask = o.apply(clipped)
    return Measured(signal=np.clip(sig, 0.0, 1.0), saturated=mask, dark_bands=dark, inside=inside)


def detect_dark_bands(image: BlotImage, entry: ImageEntry) -> bool:
    """Whether `image`'s bands are dark on a light membrane, in the channel `entry` reads."""
    return signal.bands_are_dark(image.grey(_channel(entry.channel)))


def without_exclusions(measured: Measured, rects: tuple[Rect, ...]) -> Measured:
    """`measured` with each excluded rectangle filled in from its sides, row by row.

    A speck or bubble is replaced by a straight line between the pixels just
    left and right of it on each row, so a speck on a band is filled with
    band and one on the membrane with membrane, and nothing in it is
    counted. At the image's edge it takes the one side there is. Its pixels
    no longer count as saturated either.
    """
    if not rects:
        return measured
    sig, sat = measured.signal.copy(), measured.saturated.copy()
    h, w = sig.shape
    for rect in rects:
        r = rect.clipped((h, w))
        if r.width <= 0 or r.height <= 0:
            continue
        rows = slice(r.y, r.bottom)
        has_left, has_right = r.x > 0, r.right < w
        if has_left and has_right:
            left, right = r.x - 1, r.right
            a, b = sig[rows, left], sig[rows, right]
            t = (np.arange(r.x, r.right) - left) / (right - left)
            sig[rows, r.x : r.right] = a[:, None] + (b - a)[:, None] * t[None, :]
        elif has_left or has_right:
            side = sig[rows, r.x - 1] if has_left else sig[rows, r.right]
            sig[rows, r.x : r.right] = side[:, None]
        else:  # the whole width: nothing beside it, so the membrane's own level
            outside = np.delete(sig, np.s_[r.y : r.bottom], axis=0)
            sig[rows, :] = float(np.median(outside)) if outside.size else 0.0
        sat[rows, r.x : r.right] = False
    return replace(measured, signal=sig, saturated=sat)


#: Largest tilt looked for when straightening automatically, in degrees.
_TILT_RANGE = 15.0
#: Smaller automatic tilts are ignored, in degrees.
_MIN_TILT = 1.0


def auto_orientation(image: BlotImage, entry: ImageEntry) -> Orientation:
    """`entry`'s orientation with the band polarity and tilt detected."""
    grey = image.grey(_channel(entry.channel))
    dark = signal.bands_are_dark(grey)  # as detect_dark_bands, reusing the grey for the tilt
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
