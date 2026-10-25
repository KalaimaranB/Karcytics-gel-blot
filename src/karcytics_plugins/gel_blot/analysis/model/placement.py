"""Where another image of the membrane sits on the measured one.

Lanes and bands are drawn on the measured image (after its orientation),
so that is the membrane's frame. Any other image (a Ponceau stain, a
photo of the prestained ladder, a second exposure) gets a
:class:`Placement`: the transform from its own oriented pixels to that
frame. Three ways to find it:

* **Same framing** (the imager took both without moving the membrane):
  the other image follows the measured image's orientation, plus any small
  sideways shift the lanes show (and any nudge the user adds).
* **Landmarks**: the same points clicked in both images (ladder bands, a
  cut corner). Two pairs give a similarity (turn, scale, shift); three or
  more also tell whether the image is mirrored, and can allow a stretch.
* Nothing yet: the image is listed but not used until it is placed.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray
from skimage.transform import AffineTransform, SimilarityTransform, warp

#: (x, y) in the other image, then (x, y) on the membrane.
Pair = tuple[float, float, float, float]

#: A landmark fit this far off (RMS, membrane pixels) is worth a second look.
LOOSE_FIT_PX = 3.0
#: Same framing: the largest shift looked for, as a share of the image size.
MOST_SHIFT = 0.05
_MIN_SEARCH_PX = 10
#: From this many landmark pairs a mirrored image can be told apart (and a stretch fitted).
_PAIRS_TO_SEE_A_MIRROR = 3


class PlaceMethod(StrEnum):
    FRAMING = "framing"  # same framing as the measured image, plus a shift
    LANDMARKS = "landmarks"

    @property
    def label(self) -> str:
        return {"framing": "same framing", "landmarks": "landmarks"}[self.value]


@dataclass(frozen=True)
class Placement:
    """A 2 × 3 affine map from the other image's oriented pixels to the membrane's."""

    matrix: tuple[float, float, float, float, float, float] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    method: PlaceMethod = PlaceMethod.FRAMING
    pairs: tuple[Pair, ...] = ()
    stretch: bool = False  # landmarks: an affine fit instead of a similarity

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
        )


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
#: A photo turned more than this against the blot usually means a pair matches two different spots.
MOST_TURN_DEG = 30.0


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
    if abs(placement.rotation) > MOST_TURN_DEG:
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
