"""Phone photos of a membrane: find its four corners, square it up, even out the light.

A photo of a Ponceau-stained membrane on the bench is taken at a slant (the
membrane is a trapezium, not a rectangle), lit unevenly, and shows the bench
around it. ``find_corners`` finds the membrane's corners; ``rectify`` warps
the quadrilateral they make onto an upright rectangle (a projective
transform), and ``flatten_lighting`` divides out the lighting with the SDK's
``illumination`` fit, so the bare membrane reads the same everywhere.
"""

from __future__ import annotations

import math

import numpy as np
from karcytics_sdk.contrib.illumination import illumination
from numpy.typing import NDArray
from scipy import ndimage
from skimage.filters import gaussian, threshold_otsu
from skimage.morphology import convex_hull_image
from skimage.transform import ProjectiveTransform, resize, warp

#: Corners, each (x, y) in the photo's raw pixels: top-left, top-right, bottom-right, bottom-left.
Corners = tuple[tuple[float, float], ...]

_WORK_PX = 400  # corners are looked for on a copy this many pixels on its longer side
_MIN_SHARE, _MAX_SHARE = 0.08, 0.97  # the membrane covers this share of the photo
_TEXTURE_REACH = 4.0  # working pixels the roughness filter blurs a sheet's edge inwards
_CENTRE_WEIGHT = 0.5  # how much a sheet off the middle of the photo counts against it
_SIZE_WEIGHT = 0.2  # …and how much a bigger sheet counts for it
_NESTED = 0.9  # a smaller region this much inside a larger one makes the larger one its surround
_MAX_EDGES = 2  # a sheet may run off two edges of the photo (a corner), a bench runs off more
_MIN_SOLIDITY = 0.85  # its area over its four corners' quadrilateral (a membrane is a convex sheet)


def _quad_area(q: NDArray[np.float64]) -> float:
    x, y = q[:, 0], q[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _corners_of(mask: NDArray[np.bool_]) -> NDArray[np.float64]:
    """The extreme points of a blob: top-left (min x+y), top-right (max x−y) and so on."""
    ys, xs = np.nonzero(mask)
    s, d = xs + ys, xs - ys
    picks = [np.argmin(s), np.argmax(d), np.argmax(s), np.argmin(d)]
    return np.array([[xs[i], ys[i]] for i in picks], dtype=np.float64)


def _texture(small: NDArray[np.float64]) -> NDArray[np.float64]:
    """Local roughness: how much fine detail each neighbourhood has (a bench's grain, not a sheet)."""
    fine = small - gaussian(small, sigma=1.5)
    return np.log(gaussian(fine**2, sigma=4.0) + 1e-12)


def _touches_edges(blob: NDArray[np.bool_]) -> int:
    return sum(bool(edge.any()) for edge in (blob[0], blob[-1], blob[:, 0], blob[:, -1]))


def _line(points: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """A straight line through `points` (total least squares): a point on it and its direction."""
    mean = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - mean)
    return mean, vt[0]


def _meet(a: tuple[NDArray[np.float64], NDArray[np.float64]], b: tuple[NDArray[np.float64], NDArray[np.float64]]
          ) -> NDArray[np.float64] | None:  # fmt: skip
    (p, d), (q, e) = a, b
    m = np.array([d, -e]).T
    if abs(np.linalg.det(m)) < 1e-9:
        return None
    t, _ = np.linalg.solve(m, q - p)
    return p + t * d


def _refined(
    blob: NDArray[np.bool_], quad: NDArray[np.float64], grow: float
) -> NDArray[np.float64]:
    """`quad`'s corners from straight lines fitted to the sides of the blob's convex hull, each
    side moved `grow` pixels outwards (the texture filter shaves that much off a sheet's edge).
    """
    hull = convex_hull_image(blob)
    edge = hull & ~ndimage.binary_erosion(hull)
    ys, xs = np.nonzero(edge)
    points = np.column_stack([xs, ys]).astype(np.float64)
    centre = quad.mean(axis=0)
    lines = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        direction = (b - a) / max(float(np.hypot(*(b - a))), 1e-9)
        normal = np.array([-direction[1], direction[0]])
        if np.dot(normal, centre - a) > 0:
            normal = -normal  # outwards
        along = (points - a) @ direction
        across = (points - a) @ normal
        length = float(np.hypot(*(b - a)))
        near = (np.abs(across) < 0.08 * length) & (along > 0.15 * length) & (along < 0.85 * length)
        if near.sum() < 5:  # noqa: PLR2004 - too few to fit a line
            return quad
        point, line_dir = _line(points[near])
        lines.append((point + grow * normal, line_dir))
    corners = [_meet(lines[(i - 1) % 4], lines[i]) for i in range(4)]
    if any(c is None for c in corners):
        return quad
    return np.array(corners, dtype=np.float64)


def find_corners(grey: NDArray[np.float64]) -> Corners | None:
    """The membrane's corners in a photo (`grey`, any range), or None when no sheet stands out.

    The photo is split in two three ways: brighter or darker (Otsu's
    threshold), and smoother or rougher (a membrane is smooth, a bench has
    grain). The membrane is the region that covers a fair share of the
    photo, doesn't run off three or more of its edges, fills the
    quadrilateral of its own corners, and sits nearest the middle.
    """
    h, w = grey.shape
    scale = _WORK_PX / max(h, w)
    small = resize(np.nan_to_num(grey.astype(np.float64)), (max(16, round(h * scale)), max(16, round(w * scale))),
                   anti_aliasing=True)  # fmt: skip
    smooth = gaussian(small, sigma=2.0)
    rough = _texture(small)
    candidates = [
        smooth > threshold_otsu(smooth),
        smooth <= threshold_otsu(smooth),
        rough <= threshold_otsu(rough),
    ]
    best: tuple[float, NDArray[np.float64]] | None = None
    found: list[tuple[float, NDArray[np.bool_], NDArray[np.float64], float]] = []
    sh, sw = small.shape
    for candidate in candidates:
        # holes first: stained lanes are rough too, and may cover the middle
        mask = ndimage.binary_fill_holes(ndimage.binary_opening(candidate, iterations=2))
        labels, count = ndimage.label(mask)
        sizes = np.bincount(labels.ravel(), minlength=count + 1)
        for label in range(1, count + 1):
            share = sizes[label] / labels.size
            if not _MIN_SHARE <= share <= _MAX_SHARE:
                continue
            blob = labels == label
            if _touches_edges(blob) > _MAX_EDGES:
                continue
            quad = _corners_of(blob)
            solidity = float(blob.sum()) / max(_quad_area(quad), 1.0)
            if solidity < _MIN_SOLIDITY or solidity > 1.0 / _MIN_SOLIDITY:
                continue
            ys, xs = np.nonzero(blob)
            off_centre = float(np.hypot(ys.mean() / sh - 0.5, xs.mean() / sw - 0.5))
            # a sheet fills its corners' quadrilateral; photos are usually taken around it
            score = 1.0 - abs(1.0 - solidity) - _CENTRE_WEIGHT * off_centre + _SIZE_WEIGHT * share
            grow = _TEXTURE_REACH if candidate is candidates[-1] else 0.0
            found.append((score, blob, quad, grow))
    # A region holding another (the tray around the membrane) is not the sheet: the inner one is.
    inner = [
        f for f in found
        if not any(o[1].sum() < f[1].sum() and (o[1] & f[1]).sum() > _NESTED * o[1].sum() for o in found)
    ]  # fmt: skip
    if inner:
        score, blob, quad, grow = max(inner, key=lambda f: f[0])
        best = (score, _refined(blob, quad, grow))
    if best is None:
        return None
    quad = (best[1] + 0.5) / scale - 0.5
    quad[:, 0] = np.clip(quad[:, 0], 0, w - 1)
    quad[:, 1] = np.clip(quad[:, 1], 0, h - 1)
    return tuple((float(x), float(y)) for x, y in quad)


def rectified_shape(corners: Corners) -> tuple[int, int]:
    """(height, width) of the upright rectangle: the mean lengths of opposite sides."""
    p = np.array(corners, dtype=np.float64)

    def side(a: int, b: int) -> float:
        return float(np.hypot(*(p[a] - p[b])))

    width = (side(0, 1) + side(3, 2)) / 2
    height = (side(0, 3) + side(1, 2)) / 2
    return max(2, int(math.ceil(height))), max(2, int(math.ceil(width)))


def _transform(corners: Corners) -> tuple[ProjectiveTransform, tuple[int, int]]:
    h, w = rectified_shape(corners)
    target = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float64)
    tf = ProjectiveTransform.from_estimate(target, np.array(corners, dtype=np.float64))
    if not tf:
        raise ValueError("the four corners don't make a quadrilateral")
    return tf, (h, w)


def rectify(raw: NDArray, corners: Corners) -> NDArray:
    """`raw` (rows, columns[, colour]) with the corners' quadrilateral warped onto an upright
    rectangle, in `raw`'s dtype.
    """
    tf, shape = _transform(corners)
    out_shape = shape + raw.shape[2:]
    out = warp(
        raw.astype(np.float64),
        tf,
        output_shape=out_shape,
        order=1,
        mode="edge",
        preserve_range=True,
    )
    return _as_dtype(out, raw.dtype)


def to_rectified(corners: Corners, x: float, y: float) -> tuple[float, float]:
    """Where raw pixel (`x`, `y`) lands in the rectified image."""
    tf, _ = _transform(corners)
    ((rx, ry),) = tf.inverse(np.array([[x, y]], dtype=np.float64))
    return float(rx), float(ry)


def flatten_lighting(raw: NDArray) -> NDArray:
    """`raw` with the lighting divided out, every colour by the same surface, in `raw`'s dtype.

    The surface is scaled to its median, so the membrane keeps its overall
    brightness; values that would pass the dtype's ceiling stay at it.
    """
    data = raw.astype(np.float64)
    colour = data.ndim == 3  # noqa: PLR2004 - colour images are 3-D
    grey = data.mean(axis=2) if colour else data
    surface = illumination(grey).astype(np.float64)
    surface /= float(np.median(surface))
    out = data / (surface[..., None] if colour else surface)
    return _as_dtype(out, raw.dtype)


def _as_dtype(values: NDArray[np.float64], dtype: np.dtype) -> NDArray:
    if np.issubdtype(dtype, np.integer):
        info = np.iinfo(dtype)
        return np.clip(np.rint(values), info.min, info.max).astype(dtype)
    return values.astype(dtype)
