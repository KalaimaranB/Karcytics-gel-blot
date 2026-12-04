"""Band finders: where the bands are in a lane's background-corrected profile."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.params import Param
from numpy.typing import NDArray
from scipy.ndimage import uniform_filter1d

from .. import peak_fit
from ..peak_analysis import _band_likeness_score, detect_peaks
from .registry import Method, Registry


@dataclass(frozen=True)
class Peak:
    """A band found in one lane: peak row and integration window [top, bottom), in lane rows."""

    position: int
    top: int
    bottom: int
    #: Rows a close partner is looked for in (wider than the window: a weak partner on one
    #: side is left out of the window, as a smear is); None: the window.
    reach: tuple[int, int] | None = field(default=None, compare=False)

    @property
    def search(self) -> tuple[int, int]:
        return self.reach if self.reach is not None else (self.top, self.bottom)


class BandFinder(Method, Protocol):
    def find(
        self, corrected: NDArray[np.float64], strip: NDArray[np.float64], params: dict[str, Any]
    ) -> list[Peak]:
        """Bands in `corrected` (signal above background, top to bottom).

        `strip` is the lane's centre columns of signal, for checks that a
        peak really is a band running across the lane.
        """
        ...


BAND_FINDERS: Registry[BandFinder] = Registry("bands")


def noise_level(corrected: NDArray[np.float64]) -> float:
    """Pixel noise of a corrected profile: the MAD of what a 31-row smooth leaves (as σ)."""
    residual = corrected - uniform_filter1d(corrected, size=31)
    return max(float(np.median(np.abs(residual - np.median(residual)))) * 1.4826, 1e-6)


class PeakBands:
    id = "peaks"
    label = "Peaks"
    summary = (
        "Finds peaks that stand clear of the noise, have a band's width and run across the lane."
    )
    citations: tuple[str, ...] = ("scipy2020", "schwarz1978")

    def parameters(self) -> list[Param]:
        return [
            Param(
                "min_snr",
                "Signal-to-noise at least",
                "float",
                3.0,
                1,
                20,
                0.5,
                help="How far above the noise a band's peak must rise. Lower finds fainter bands, and more noise.",
            ),
            Param(
                "min_distance",
                "Bands at least",
                "int",
                10,
                3,
                100,
                unit="px",
                help="The closest two bands may be. Bands closer than this count as one.",
            ),
            Param(
                "doublets",
                "Split close pairs",
                "bool",
                True,
                help=(
                    "Two proteins a few kDa apart (ERK1/2, a phospho-shifted form) can look like one band "
                    "with a shoulder. Fits one and two peaks and splits the band only when two fit far "
                    "better (Schwarz's information criterion)."
                ),
            ),
            Param(
                "max_width",
                "Widest band",
                "int",
                80,
                5,
                500,
                unit="px",
                advanced=True,
                help="Wider peaks are smears or background, not bands.",
            ),
            Param(
                "min_width",
                "Narrowest band",
                "int",
                3,
                1,
                50,
                unit="px",
                advanced=True,
                help="Narrower peaks are specks of dust or noise.",
            ),
            Param(
                "edge_margin",
                "Ignore top and bottom",
                "float",
                5.0,
                0,
                25,
                unit="%",
                advanced=True,
                help="Peaks this close to the ends of the lane are left out (edge and crop artefacts).",
            ),
        ]

    def find(
        self, corrected: NDArray[np.float64], strip: NDArray[np.float64], params: dict[str, Any]
    ) -> list[Peak]:
        n = len(corrected)
        noise = noise_level(corrected)
        rise = noise * float(params["min_snr"])
        peaks, props = detect_peaks(
            corrected,
            min_peak_height=max(0.02, rise),
            min_peak_distance=int(params["min_distance"]),
            # how far it rises above what's around it: a bump on a smear rises little
            min_prominence=max(0.005, rise),
            max_peak_width=float(params["max_width"]),
            min_peak_width=float(params["min_width"]),
        )
        margin = int(n * max(0.0, float(params["edge_margin"])) / 100)
        found = []
        for i, peak in enumerate(peaks):
            if not margin <= peak <= n - 1 - margin:
                continue
            if _band_likeness_score(strip, int(peak)) < max(0.002, noise * 0.8):
                continue
            left, right = float(props["left_ips"][i]), float(props["right_ips"][i])
            top, bottom = _window(corrected, int(peak), left, right)
            centre, width = (left + right) / 2, right - left
            reach = (
                max(0, int(np.floor(centre - width))),
                min(n, int(np.ceil(centre + width)) + 1),
            )
            found.append(Peak(int(peak), top, bottom, reach))
        return found

    def describe(self, params: dict[str, Any]) -> MethodStep:
        doublets = bool(params.get("doublets", True))
        text = "Bands were detected as peaks of the background-corrected lane profile (scipy.signal.find_peaks)"
        if doublets:
            text += (
                "; a band was split into a close pair when two Gaussian peaks fitted it better than one "
                f"by more than {peak_fit.MIN_BIC_GAIN:g} in the Bayesian information criterion"
            )
        return MethodStep(
            text,
            self.citations if doublets else ("scipy2020",),
            {
                "minimum signal-to-noise": params["min_snr"],
                "minimum separation": f"{params['min_distance']} px",
            },
        )


BAND_FINDERS.register(PeakBands())

_PLATEAU = 0.99  # rows this close to the peak's height are its flat top (a saturated band)


def _window(
    corrected: NDArray[np.float64], peak: int, left: float, right: float
) -> tuple[int, int]:
    """A band's rows: two half-widths (at half its rise) beyond its top on each side.

    The half-width is the narrower side's: a smear or a weak neighbour
    lifts one side above half height and would double the window there.
    For a clean, symmetric band it is the same as ±1 full width at half
    maximum about its centre (about ±2.35 σ of a Gaussian, 98% of it).
    """
    n, height = len(corrected), float(corrected[peak])
    lo = hi = peak
    while lo > 0 and corrected[lo - 1] >= _PLATEAU * height:
        lo -= 1
    while hi < n - 1 and corrected[hi + 1] >= _PLATEAU * height:
        hi += 1
    half = max(1.0, min(lo - left, right - hi))
    return max(0, int(np.floor(lo - 2 * half))), min(n, int(np.ceil(hi + 2 * half)) + 1)


def band_rows(
    corrected: list[NDArray[np.float64]],
    strips: list[NDArray[np.float64]],
    finder: BandFinder,
    params: dict[str, Any],
    clipped: list[NDArray[np.bool_]] | None = None,
) -> list[Peak]:
    """Band rows shared by several lanes: the rows where the same protein runs across them.

    The lanes' corrected profiles (same rows, top to bottom) are averaged
    and the bands found on that, so a band in any lane makes a row and every
    lane is measured over the same rows; a strip of each row's strongest
    lane checks the peak runs across a lane. Each Peak's ``position`` is the
    row's peak in the average.
    """
    n = min(len(c) for c in corrected)
    mean = np.mean([c[:n] for c in corrected], axis=0)
    width = min(s.shape[1] for s in strips)
    strongest = np.max(np.stack([s[:n, :width] for s in strips]), axis=0)
    any_clipped = np.any([c[:n] for c in clipped], axis=0) if clipped else None
    return split_at_valleys(mean, finder.find(mean, strongest, params), params, any_clipped)


# A dip between two peaks that stays above this share of the smaller one is a shoulder of one
# band, not two bands (Rayleigh's two-peak criterion puts the resolved dip at about 74%).
_RESOLVED_DIP = 0.7


def split_at_valleys(
    corrected: NDArray[np.float64],
    peaks: list[Peak],
    params: dict[str, Any] | None = None,
    clipped: NDArray[np.bool_] | None = None,
) -> list[Peak]:
    """`peaks` with no row counted in two bands.

    Neighbours whose dip is shallow (a shoulder) become one band over both
    windows, at the higher peak; the rest are cut at the lowest row between
    them. With ``params["doublets"]`` on, a band that two peaks clearly fit
    better than one is then split in two (``peak_fit.resolve``), unless any
    of its rows clip (`clipped`): a saturated band's flat top looks like two.
    """
    merged: list[Peak] = []
    for peak in sorted(peaks, key=lambda p: p.position):
        if merged and _shoulder(corrected, merged[-1], peak):
            upper = merged[-1]
            higher = max(upper, peak, key=lambda p: corrected[p.position])
            (ua, ub), (pa, pb) = upper.search, peak.search
            merged[-1] = Peak(
                higher.position,
                min(upper.top, peak.top),
                max(upper.bottom, peak.bottom),
                (min(ua, pa), max(ub, pb)),
            )
        else:
            merged.append(peak)
    out = list(merged)
    for i in range(len(out) - 1):
        upper, lower = out[i], out[i + 1]
        if upper.bottom <= lower.top or lower.position <= upper.position:
            continue
        between = corrected[upper.position : lower.position + 1]
        cut = upper.position + int(np.argmin(between)) if between.size else lower.top
        out[i] = Peak(upper.position, upper.top, max(cut, upper.position + 1), upper.reach)
        out[i + 1] = Peak(lower.position, max(cut, upper.position + 1), lower.bottom, lower.reach)
    if params is not None and params.get("doublets", False):
        out = split_doublets(corrected, out, clipped)
    return out


def split_doublets(
    corrected: NDArray[np.float64], peaks: list[Peak], clipped: NDArray[np.bool_] | None = None
) -> list[Peak]:
    """`peaks` with every clear close pair (``peak_fit.resolve``) split in two.

    A band with clipped rows is never split (its flat top fits two peaks).
    A split band's windows stay inside its neighbours' (none of their rows
    are taken).
    """
    noise = noise_level(corrected)
    out: list[Peak] = []
    ordered = sorted(peaks, key=lambda p: p.position)
    for i, peak in enumerate(ordered):
        if clipped is not None and clipped[max(0, peak.top) : peak.bottom].any():
            out.append(peak)
            continue
        floor = max(out[-1].bottom if out else 0, 0)
        ceiling = ordered[i + 1].top if i + 1 < len(ordered) else len(corrected)
        lo, hi = peak.search
        lo, hi = max(min(lo, peak.top), floor), min(max(hi, peak.bottom), ceiling)
        pair = peak_fit.resolve(corrected, lo, hi, noise)
        if pair is None:
            out.append(peak)
            continue
        (pa, ta, ba), (pb, tb, bb) = pair
        out.append(Peak(pa, max(ta, floor), ba))
        out.append(Peak(pb, tb, min(bb, ceiling)))
    return out


def _shoulder(corrected: NDArray[np.float64], upper: Peak, lower: Peak) -> bool:
    """Whether `lower` is only a shoulder of `upper`: their windows touch and the dip between
    them stays above `_RESOLVED_DIP` of the smaller peak.
    """
    if upper.bottom < lower.top or lower.position <= upper.position:
        return False
    dip = float(np.min(corrected[upper.position : lower.position + 1]))
    smaller = min(float(corrected[upper.position]), float(corrected[lower.position]))
    return smaller > 0 and dip > _RESOLVED_DIP * smaller


def snap_peak(corrected: NDArray[np.float64], row: int, search: int = 18) -> int:
    """The highest row of `corrected` within `search` rows of `row` (a click snapped to its band)."""
    lo, hi = max(0, row - search), min(len(corrected), row + search + 1)
    return lo + int(np.argmax(corrected[lo:hi])) if hi > lo else row


def window_around(corrected: NDArray[np.float64], peak: int, reach: int = 35) -> tuple[int, int]:
    """An integration window for a peak: from the lowest row above it to the lowest row below it."""
    lo, hi = max(0, peak - reach), min(len(corrected), peak + reach + 1)
    top = lo + int(np.argmin(corrected[lo : peak + 1]))
    bottom = peak + int(np.argmin(corrected[peak:hi])) + 1
    return top, max(bottom, top + 1)
