"""Bands as Gaussian peaks: tell a close pair (a doublet) from one band, and share out its signal.

A band's profile down the lane is close to a Gaussian. Two proteins a few
kDa apart (ERK1/2 at 44 and 42 kDa, a phospho-shifted form) give two
Gaussians that overlap so much the smaller one is only a shoulder: no dip,
so a peak finder sees one band, and a window sum cut anywhere between them
gives each some of the other's signal.

``resolve`` fits one and two Gaussians to a band and keeps two only when
the data clearly ask for it (a much better fit by the Bayesian information
criterion, both peaks of a band's width, the smaller at least a tenth of
the larger, at least 1.5 widths apart). ``fit_areas`` fits one Gaussian per
band to a run of touching bands at once, so each band's area is its own
peak's, wherever the windows were cut.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import least_squares

_ROOT_2PI = math.sqrt(2 * math.pi)
#: The second band must improve the fit by at least this much BIC (10 is "very strong").
MIN_BIC_GAIN = 10.0
#: The smaller band of a pair must be at least this share of the larger one's height.
MIN_MINOR_SHARE = 0.10
#: Two peaks closer than this many (larger) σ can't be told apart from one wide band.
MIN_SEPARATION_SIGMA = 1.5
#: Bands of one blot have similar widths: a pair whose σ differ more than this is a band on a smear.
MAX_SIGMA_RATIO = 2.5
#: The narrowest band σ a fit may take, in rows.
MIN_SIGMA = 0.8
_PAD = 0.5  # windows are widened by this share on each side before fitting
_REACH = 2.5  # a split band's window reaches this many σ beyond its peak


@dataclass(frozen=True)
class Gaussian:
    centre: float
    sigma: float
    height: float

    @property
    def area(self) -> float:
        return self.height * self.sigma * _ROOT_2PI

    def __call__(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        return self.height * np.exp(-0.5 * ((x - self.centre) / self.sigma) ** 2)


def _model(params: NDArray[np.float64], x: NDArray[np.float64]) -> NDArray[np.float64]:
    out = np.zeros_like(x)
    for c, s, h in params.reshape(-1, 3):
        out += h * np.exp(-0.5 * ((x - c) / s) ** 2)
    return out


def fit(
    profile: NDArray[np.float64],
    start: list[Gaussian],
    lo: int = 0,
    hi: int | None = None,
    *,
    centre_slack: float | None = None,
) -> tuple[list[Gaussian], float]:
    """Least-squares fit of len(`start`) Gaussians to rows [lo, hi) of `profile`.

    Returns the fitted peaks (top to bottom) and the residual sum of squares.
    Each centre stays inside the fitted rows, or within `centre_slack` rows
    of its start.
    """
    hi = len(profile) if hi is None else hi
    x = np.arange(lo, hi, dtype=np.float64)
    y = np.asarray(profile[lo:hi], dtype=np.float64)
    top = max(float(y.max()), 1e-9) * 2
    span = max(hi - lo, 2)
    x0, lower, upper = [], [], []
    for g in start:
        c_lo, c_hi = (
            (lo, hi - 1)
            if centre_slack is None
            else (g.centre - centre_slack, g.centre + centre_slack)
        )
        c_lo, c_hi = max(lo, c_lo), min(hi - 1, c_hi)
        if c_hi <= c_lo:
            c_hi = c_lo + 1e-6
        x0 += [
            min(max(g.centre, c_lo), c_hi),
            min(max(g.sigma, MIN_SIGMA), span),
            min(max(g.height, 0), top),
        ]
        lower += [c_lo, MIN_SIGMA, 0.0]
        upper += [c_hi, float(span), top]
    result = least_squares(
        lambda p: _model(p, x) - y, np.array(x0), bounds=(np.array(lower), np.array(upper))
    )
    peaks = [Gaussian(float(c), float(s), float(h)) for c, s, h in result.x.reshape(-1, 3)]
    return sorted(peaks, key=lambda g: g.centre), float(np.sum(result.fun**2))


def _bic(rss: float, n: int, k: int, noise: float) -> float:
    return rss / noise**2 + k * math.log(n)


def _guess(profile: NDArray[np.float64], lo: int, hi: int) -> Gaussian:
    y = profile[lo:hi]
    peak = lo + int(np.argmax(y))
    height = float(profile[peak])
    above = np.count_nonzero(y >= height / 2) if height > 0 else 1
    return Gaussian(float(peak), max(above / 2.355, MIN_SIGMA), height)


def resolve(
    profile: NDArray[np.float64], top: int, bottom: int, noise: float
) -> list[tuple[int, int, int]] | None:
    """Two bands as (peak, top, bottom) if rows [top, bottom) clearly hold a close pair, else None.

    The pair's windows meet where the two fitted peaks are equally high, so
    each row goes to the band that contributes more of it.
    """
    pad = max(2, int((bottom - top) * _PAD))
    lo, hi = max(0, top - pad), min(len(profile), bottom + pad)
    n = hi - lo
    if n < 12 or noise <= 0:  # noqa: PLR2004 - too few rows to fit six parameters
        return None
    one, rss1 = fit(profile, [_guess(profile, lo, hi)], lo, hi)
    residual = profile[lo:hi] - one[0](np.arange(lo, hi, dtype=np.float64))
    second = lo + int(np.argmax(np.abs(residual)))
    g = one[0]
    if abs(second - g.centre) < g.sigma:  # the residual sits on the peak: start the pair astride it
        second = int(round(g.centre + (g.sigma if second >= g.centre else -g.sigma)))
    second = min(max(second, lo), hi - 1)
    start = [
        Gaussian(g.centre, g.sigma * 0.8, g.height),
        Gaussian(
            float(second), g.sigma * 0.8, max(abs(float(residual[second - lo])), g.height * 0.2)
        ),
    ]
    two, rss2 = fit(profile, start, lo, hi)
    if _bic(rss1, n, 3, noise) - _bic(rss2, n, 6, noise) < MIN_BIC_GAIN:
        return None
    a, b = two
    big, small = max(a.height, b.height), min(a.height, b.height)
    wide, narrow = max(a.sigma, b.sigma), min(a.sigma, b.sigma)
    if (
        small < MIN_MINOR_SHARE * big
        or wide > MAX_SIGMA_RATIO * narrow
        or b.centre - a.centre < MIN_SEPARATION_SIGMA * wide
        or not (top <= a.centre < bottom and top <= b.centre < bottom)
    ):
        return None
    rows = np.arange(int(math.ceil(a.centre)), int(math.floor(b.centre)) + 1, dtype=np.float64)
    if rows.size == 0:
        return None
    meet = int(rows[np.argmax(b(rows) >= a(rows))]) if np.any(b(rows) >= a(rows)) else int(rows[-1])
    pa = int(round(a.centre))
    pb = int(round(b.centre))
    meet = min(max(meet, pa + 1), pb)
    # each window reaches past its own peak's tail, which the merged window may have cut
    first_top = min(top, max(0, int(math.floor(a.centre - _REACH * a.sigma))))
    last_bottom = max(bottom, min(len(profile), int(math.ceil(b.centre + _REACH * b.sigma)) + 1))
    return [(pa, first_top, meet), (pb, meet, last_bottom)]


def fit_areas(profile: NDArray[np.float64], windows: list[tuple[int, int, int]]) -> list[float]:
    """Each band's area as its own fitted Gaussian; `windows` are (peak, top, bottom) in rows.

    Bands whose windows touch are fitted together (one Gaussian each), so a
    pair split anywhere still gives each band its own whole peak.
    """
    order = sorted(range(len(windows)), key=lambda i: windows[i][1])
    areas = [0.0] * len(windows)
    group: list[int] = []

    def flush() -> None:
        if not group:
            return
        top = min(windows[i][1] for i in group)
        bottom = max(windows[i][2] for i in group)
        pad = max(2, int((bottom - top) * _PAD / max(len(group), 1)))
        lo, hi = max(0, top - pad), min(len(profile), bottom + pad)
        starts = []
        for i in group:
            peak, w_top, w_bottom = windows[i]
            guess = _guess(profile, max(lo, w_top), max(min(hi, w_bottom), max(lo, w_top) + 1))
            starts.append(
                Gaussian(
                    float(peak), guess.sigma, float(profile[min(max(peak, 0), len(profile) - 1)])
                )
            )
        slack = max(2.0, min((windows[i][2] - windows[i][1]) / 2 for i in group))
        peaks, _ = fit(profile, starts, lo, hi, centre_slack=slack)
        for i, g in zip(sorted(group, key=lambda j: windows[j][0]), peaks, strict=True):
            areas[i] = g.area

    previous_bottom = None
    for i in order:
        _, top, bottom = windows[i]
        if previous_bottom is not None and top > previous_bottom:
            flush()
            group = []
        group.append(i)
        previous_bottom = bottom if previous_bottom is None else max(previous_bottom, bottom)
    flush()
    return areas
