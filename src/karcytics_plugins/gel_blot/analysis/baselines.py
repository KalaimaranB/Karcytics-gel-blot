"""Baselines under a 1-D signal: the smooth curve its hills sit on.

Asymmetric least squares (Eilers & Boelens, 2005) fits a curve that is as
smooth as `stiffness` asks and stays under the signal: points above the
curve (hills) barely pull on it, points below pull fully. Unlike a
rolling minimum or a morphological opening, it follows a slope, so hills
on a steep trend are kept whole.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy import sparse
from scipy.sparse.linalg import spsolve

#: How much a point above the curve pulls on it (a point below pulls 1 − this).
ASYMMETRY = 0.01
_ROUNDS = 10


def als_baseline(
    values: NDArray[np.float64], stiffness: float, asymmetry: float = ASYMMETRY
) -> NDArray[np.float64]:
    """The asymmetric-least-squares baseline of `values`.

    `stiffness` is the smoothness penalty λ; about (the width of the widest
    hill to keep)⁴ leaves hills that wide untouched.
    """
    n = len(values)
    if n < 3:  # noqa: PLR2004 - a second difference needs three points
        return np.asarray(values, dtype=np.float64).copy()
    second = sparse.diags([1.0, -2.0, 1.0], [0, -1, -2], shape=(n, n - 2))
    penalty = stiffness * second.dot(second.T)
    weights = np.ones(n)
    curve = np.asarray(values, dtype=np.float64)
    for _ in range(_ROUNDS):
        curve = spsolve((sparse.spdiags(weights, 0, n, n) + penalty).tocsc(), weights * values)
        weights = np.where(values > curve, asymmetry, 1.0 - asymmetry)
    return np.asarray(curve, dtype=np.float64)
