"""Where another image of the membrane sits on the measured one.

Lanes and bands are drawn on the measured image (after its orientation),
so that is the membrane's frame. Any other image (a Ponceau stain, a
photo of the prestained ladder, a second exposure) gets a
:class:`Placement`: the transform from its own oriented pixels to that
frame. Three ways to find it:

* **Same framing** (the imager took both without moving the membrane):
  the other image follows the measured image's orientation, plus any small
  sideways shift the lanes show (and any nudge the user adds).
* **Outline**: the photo turned to match (quarter turns and flips are its
  orientation), then a box drawn on it around the area the blot shows: the
  box is stretched onto the blot's crop. The lanes then snap it into place
  sideways (``snap_to_lanes``): a blot and its stain share only the lanes.
* **Landmarks**: the same points clicked in both images (ladder bands, a
  cut corner). Two pairs give a similarity (turn, scale, shift); three or
  more also tell whether the image is mirrored, and can allow a stretch.
* Nothing yet: the image is listed but not used until it is placed.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter1d
from skimage.transform import AffineTransform, SimilarityTransform, warp

#: (x, y) in the other image, then (x, y) on the membrane.
Pair = tuple[float, float, float, float]
#: (x, y, width, height) in pixels.
Box = tuple[float, float, float, float]

#: A landmark fit this far off (RMS, membrane pixels) is worth a second look.
LOOSE_FIT_PX = 3.0
#: Same framing: the largest shift looked for, as a share of the image size.
MOST_SHIFT = 0.05
_MIN_SEARCH_PX = 10
#: From this many landmark pairs a mirrored image can be told apart (and a stretch fitted).
_PAIRS_TO_SEE_A_MIRROR = 3


class PlaceMethod(StrEnum):
    FRAMING = "framing"  # same framing as the measured image, plus a shift
    OUTLINE = "outline"  # a box on the other image around the area the blot shows
    LANDMARKS = "landmarks"

    @property
    def label(self) -> str:
        return {
            "framing": "same framing",
            "outline": "outlined on the photo",
            "landmarks": "matching points",
        }[self.value]


@dataclass(frozen=True)
class Placement:
    """A 2 × 3 affine map from the other image's oriented pixels to the membrane's."""

    matrix: tuple[float, float, float, float, float, float] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    method: PlaceMethod = PlaceMethod.FRAMING
    pairs: tuple[Pair, ...] = ()
    stretch: bool = False  # landmarks: an affine fit instead of a similarity
    box: Box | None = None  # outline: the box drawn on the other image (its oriented pixels)

    @property
    def array(self) -> NDArray[np.float64]:
        return np.vstack([np.array(self.matrix).reshape(2, 3), [0.0, 0.0, 1.0]])

    @property
    def mirrored(self) -> bool:
        return bool(np.linalg.det(self.array[:2, :2]) < 0)

    @property
    def scale(self) -> float:
        return float(np.sqrt(abs(np.linalg.det(self.array[:2, :2]))))

    @property
    def rotation(self) -> float:
        """The turn after any mirroring, in degrees clockwise as the image is seen (y runs down)."""
        a = self.array
        sign = -1.0 if self.mirrored else 1.0
        return float(np.degrees(np.arctan2(sign * a[1, 0], sign * a[0, 0])))

    @property
    def shift(self) -> tuple[float, float]:
        return self.matrix[2], self.matrix[5]

    def map(self, points: NDArray[np.float64]) -> NDArray[np.float64]:
        """Image (x, y) points, one per row, on the membrane."""
        pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
        return pts @ self.array[:2, :2].T + self.array[:2, 2]

    def unmap(self, points: NDArray[np.float64]) -> NDArray[np.float64]:
        """Membrane (x, y) points, one per row, in the other image."""
        pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
        inverse = np.linalg.inv(self.array)
        return pts @ inverse[:2, :2].T + inverse[:2, 2]

    def errors(self) -> list[float]:
        """How far each landmark pair lands from where it was clicked, in membrane pixels."""
        if not self.pairs:
            return []
        pairs = np.array(self.pairs)
        return [float(e) for e in np.hypot(*(self.map(pairs[:, :2]) - pairs[:, 2:]).T)]

    @property
    def residual(self) -> float:
        """RMS landmark error in membrane pixels (0 without landmarks)."""
        errors = self.errors()
        return float(np.sqrt(np.mean(np.square(errors)))) if errors else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "matrix": list(self.matrix),
            "method": self.method.value,
            "pairs": [list(p) for p in self.pairs],
            "stretch": self.stretch,
            "box": list(self.box) if self.box else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Placement:
        m = [float(v) for v in data.get("matrix", cls().matrix)]
        return cls(
            matrix=(m[0], m[1], m[2], m[3], m[4], m[5]),
            method=PlaceMethod(data.get("method", "framing")),
            pairs=tuple(
                (float(p[0]), float(p[1]), float(p[2]), float(p[3])) for p in data.get("pairs", [])
            ),
            stretch=bool(data.get("stretch", False)),
            box=_box(data.get("box")),
        )


def _box(values: Any) -> Box | None:
    if not values:
        return None
    x, y, w, h = (float(v) for v in values)
    return (x, y, w, h)


def _placement(params: NDArray[np.float64], **fields: Any) -> Placement:
    p = params[:2].ravel()
    return Placement(matrix=(p[0], p[1], p[2], p[3], p[4], p[5]), **fields)


def framing(shift: tuple[float, float] = (0.0, 0.0)) -> Placement:
    """Same framing as the measured image, moved by `shift` (x, y) pixels."""
    return Placement(matrix=(1.0, 0.0, shift[0], 0.0, 1.0, shift[1]))


def nudged(placement: Placement, dx: float, dy: float) -> Placement:
    """`placement` moved by (`dx`, `dy`) membrane pixels."""
    m = list(placement.matrix)
    m[2] += dx
    m[5] += dy
    return replace(placement, matrix=(m[0], m[1], m[2], m[3], m[4], m[5]))


#: Landmarks closer than this share of the blot's shorter side can't fix the turn well.
CLOSE_SHARE = 0.25
#: A fit this far from a quarter turn usually means a pair joins two different spots
#: (a photo can lie at any quarter turn, but rarely much in between).
MOST_TURN_DEG = 20.0


def doubts(placement: Placement, blot_shape: tuple[int, ...]) -> list[str]:
    """Why a landmark placement may be wrong even though it fits its pairs, in plain words.

    Two pairs always fit exactly, so a fit alone proves nothing: points
    clicked close together, or a pair joining two different spots (which
    shows as a large turn), still fit.
    """
    if not placement.pairs:
        return []
    found = []
    blot = np.array(placement.pairs)[:, 2:]
    spread = float(np.max(np.hypot(*(blot[:, None, :] - blot[None, :, :]).transpose(2, 0, 1))))
    if spread < CLOSE_SHARE * min(blot_shape[:2]):
        found.append(
            "The points on the blot are close together, so a small slip turns the whole photo. "
            "Pick points far apart, like opposite corners."
        )
    off_quarter = abs((placement.rotation + 45.0) % 90.0 - 45.0)
    if off_quarter > MOST_TURN_DEG:
        found.append(
            f"The photo comes out turned {placement.rotation:+.0f}°, which usually means a pair "
            "joins two different spots. Check each pair, or undo the last one."
        )
    if len(placement.pairs) == 2:  # noqa: PLR2004 - two pairs are the least a fit takes
        found.append("Two pairs always fit exactly; a third pair shows whether they really match.")
    return found


def pairs_needed(stretch: bool) -> int:
    """How many landmark pairs a fit needs: two, or three to allow a stretch."""
    return _PAIRS_TO_SEE_A_MIRROR if stretch else 2


def fit_landmarks(pairs: tuple[Pair, ...], stretch: bool = False) -> Placement | None:
    """The placement that best maps each pair's image point onto its membrane point.

    Needs two pairs (three for a stretch). With three or more, a mirrored
    fit is tried too and the closer one kept.
    """
    if len(pairs) < pairs_needed(stretch):
        return None
    arr = np.array(pairs, dtype=np.float64)
    src, dst = arr[:, :2], arr[:, 2:]
    kind = AffineTransform if stretch else SimilarityTransform
    fits = []
    can_tell_mirror = len(pairs) >= _PAIRS_TO_SEE_A_MIRROR and not stretch
    for mirror in (False, True) if can_tell_mirror else (False,):
        flip = np.diag([-1.0, 1.0, 1.0]) if mirror else np.eye(3)
        fitted = kind.from_estimate((src * ([-1, 1] if mirror else [1, 1])), dst)
        if not fitted:
            continue
        fits.append(
            _placement(
                fitted.params @ flip, method=PlaceMethod.LANDMARKS, pairs=pairs, stretch=stretch
            )
        )
    return min(fits, key=lambda p: p.residual) if fits else None


def find_shift(
    reference: NDArray[np.float64], moving: NDArray[np.float64], most: float = MOST_SHIFT
) -> Placement:
    """The sideways shift that lays `moving`'s lanes over `reference`'s (same framing).

    The two images need not show the same bands (a blot and its stain share
    only the lanes), so only the lanes are compared: the column profiles,
    cross-correlated over shifts up to `most` of the width (same framing
    never moves far). Up and down can't be read from different bands; the
    user nudges that if it is needed.
    """
    width = max(reference.shape[1], moving.shape[1])

    def profile(a: NDArray[np.float64]) -> NDArray[np.float64]:
        out = np.zeros(2 * width)  # padded, so the correlation doesn't wrap round
        columns = np.nanmean(a, axis=0)
        columns = np.where(np.isfinite(columns), columns, 0.0)
        out[: len(columns)] = (columns - columns.mean()) / (columns.std() or 1.0)
        return out

    spectrum = np.fft.fft(profile(reference)) * np.conj(np.fft.fft(profile(moving)))
    cross: NDArray[np.float64] = np.fft.fftshift(np.fft.ifft(spectrum).real)
    reach = max(_MIN_SEARCH_PX, int(width * most))
    window = cross[width - reach : width + reach + 1]
    peak = int(np.argmax(window))
    dx = float(peak - reach)
    if 0 < peak < len(window) - 1:
        dx += _vertex(window[peak - 1 : peak + 2])
    return framing((dx, 0.0))


def _vertex(three: NDArray[np.float64]) -> float:
    """Where a parabola through three neighbouring values peaks, relative to the middle one."""
    left, middle, right = three
    bend = left - 2 * middle + right
    return float(0.5 * (left - right) / bend) if bend else 0.0


def warp_onto(
    array: NDArray, placement: Placement, shape: tuple[int, int], order: int = 1
) -> NDArray[np.float64]:
    """`array` (the other image, oriented) resampled into the membrane's frame of `shape`."""
    inverse = AffineTransform(matrix=np.linalg.inv(placement.array))
    return warp(
        array.astype(np.float64),
        inverse,
        output_shape=shape,
        order=order,
        mode="constant",
        cval=np.nan,
        preserve_range=True,
    )


# ── Outline, then snap to the lanes ──────────────────────────────────────

#: Snapping looks for a sideways stretch and shift up to this share of the outlined width.
SNAP_REACH = 0.08
_SNAP_SCALE_STEP = 0.004
_SNAP_GAIN = 0.02  # snapping is kept only when it matches the lanes this much better
_SNAP_LEAST = 0.3  # and the lanes then match at least this well (a correlation)
_SQUASH = 1.5  # profile values beyond this many spreads count about the same


def outlined(box: Box, target: Box) -> Placement:
    """The placement stretching `box` (on the other image) onto `target` (on the membrane)."""
    bx, by, bw, bh = box
    tx, ty, tw, th = target
    sx, sy = tw / max(bw, 1e-6), th / max(bh, 1e-6)
    return Placement(
        matrix=(sx, 0.0, tx - sx * bx, 0.0, sy, ty - sy * by),
        method=PlaceMethod.OUTLINE,
        stretch=True,
        box=box,
    )


def lane_profile(
    signal: NDArray[np.float64], region: Box, across: bool = False
) -> NDArray[np.float64]:
    """`signal` inside `region` averaged down each column (or, `across`, along each row).

    Each row's (column's) own background is taken off first and slow trends
    after, then the profile is squashed so a strong lane or band (the
    ladder) counts no more than a faint one: what matters is where they are.
    """
    x, y, w, h = (int(round(v)) for v in region)
    part = signal[max(0, y) : y + h, max(0, x) : x + w]
    if across:
        part = part.T
    if part.size == 0 or not np.isfinite(part).any():
        return np.full(max(part.shape[1] if part.ndim == 2 else 1, 1), np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN rows or columns
        part = part - np.nanpercentile(part, 10, axis=1, keepdims=True)
        columns = np.nanmean(part, axis=0)
    known = np.isfinite(columns)
    if known.sum() < 3:  # noqa: PLR2004 - nothing to compare
        return np.full(len(columns), np.nan)
    filled = np.where(known, columns, np.nanmean(columns))
    flat = filled - gaussian_filter1d(filled, max(len(filled) / 8, 1.0))
    centre = float(np.median(flat[known]))
    spread = 1.4826 * float(np.median(np.abs(flat[known] - centre))) or 1.0
    return np.where(known, np.tanh((flat - centre) / (_SQUASH * spread)), np.nan)


def _match(a: NDArray[np.float64], b: NDArray[np.float64]) -> float:
    both = np.isfinite(a) & np.isfinite(b)
    if both.sum() < 3:  # noqa: PLR2004 - a correlation needs a few points
        return -1.0
    return float(np.corrcoef(a[both], b[both])[0, 1])


def _best_stretch(ref: NDArray[np.float64], own: NDArray[np.float64]) -> tuple[float, float, float]:
    """(how well, stretch, shift) that lays `own` best on `ref`, about their middle."""
    before = _match(ref, own)
    known = np.isfinite(own)
    if known.sum() < 3:  # noqa: PLR2004 - nothing to move
        return before, 1.0, 0.0
    size = len(own)
    xs = np.arange(size, dtype=np.float64)
    centre = (size - 1) / 2
    reach = max(2, int(size * SNAP_REACH))
    best = (before, 1.0, 0.0)
    for stretch in np.arange(1 - SNAP_REACH, 1 + SNAP_REACH + 1e-9, _SNAP_SCALE_STEP):
        for move in range(-reach, reach + 1):
            source = centre + (xs - centre - move) / stretch  # where each value comes from
            moved = np.interp(source, xs[known], own[known], left=np.nan, right=np.nan)
            found = _match(ref, moved)
            if found > best[0]:
                best = (found, float(stretch), float(move))
    if best[0] < max(before + _SNAP_GAIN, _SNAP_LEAST):
        return before, 1.0, 0.0
    return best


def _moved(
    placement: Placement, axis: int, start: float, size: int, stretch: float, shift: float
) -> Placement:
    """`placement` stretched about the middle of [start, start + size) along `axis` and shifted."""
    middle = start + (size - 1) / 2
    snap = np.eye(3)
    snap[axis, axis] = stretch
    snap[axis, 2] = (1 - stretch) * middle + shift
    m = (snap @ placement.array)[:2].ravel()
    return replace(placement, matrix=(m[0], m[1], m[2], m[3], m[4], m[5]))


def snap_to_lanes(
    reference: NDArray[np.float64],
    placed: NDArray[np.float64],
    region: Box,
    placement: Placement,
    lanes: tuple[tuple[float, float], ...] = (),
) -> tuple[Placement, float]:
    """`placement` moved so the lanes of `placed` lie on `reference`'s, sideways and up and down.

    `placed` is the other image already laid on the membrane by `placement`;
    `region` (membrane pixels) is the part compared. A blot and its stain
    show different bands but the same lanes, so sideways the column profiles
    are matched. Up and down, the one lane that looks most alike in both
    (the prestained ladder shows on both) is matched along its rows: each of
    `lanes` (left, right) is tried. Each axis moves by up to ``SNAP_REACH``,
    and only when it clearly matches better. Returns the placement and how
    well the lanes match sideways (a correlation).
    """
    x, y, w, h = region
    score, stretch, shift = _best_stretch(
        lane_profile(reference, region), lane_profile(placed, region)
    )
    placement = _moved(placement, 0, x, int(round(w)), stretch, shift)
    rows = [
        _best_stretch(
            lane_profile(reference, (left, y, right - left, h), across=True),
            lane_profile(placed, (left - shift, y, right - left, h), across=True),
        )
        for left, right in lanes
    ]
    if rows:
        _, up_stretch, up_shift = max(rows)
        placement = _moved(placement, 1, y, int(round(h)), up_stretch, up_shift)
    return placement, score
