"""Membrane → band table: every band's signal, measured the same way for every caller.

Exports, the results strip, figures and statistics all read the
:class:`BandTable` (one row per band) or the results built from it, so
there is one place where a number is computed.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from scipy.ndimage import uniform_filter, uniform_filter1d

from .model.bands import Band, Target, band_rows, target_of
from .model.geometry import LaneGeometry
from .model.image import Measured
from .profile import lane_profile, strip
from .stages.background import Background
from .stages.bands import noise_level
from .stages.integrate import Integrator


@dataclass
class LaneTrace:
    """One lane's profile (rows ``top`` to ``bottom`` of the image), background and what is left."""

    top: int
    profile: NDArray[np.float64]
    baseline: NDArray[np.float64]
    strip: NDArray[np.float64]
    saturated: NDArray[np.bool_]  # per row: does any sampled pixel clip?

    @property
    def corrected(self) -> NDArray[np.float64]:
        return np.maximum(self.profile - self.baseline, 0.0)


#: Columns between the lane and the membrane read beside it (the lane's blurred edge).
_BESIDE_MARGIN = 2
#: At most this many columns are read on each side of a lane.
_BESIDE_WIDTH = 8


def beside_lane(
    signal: NDArray[np.float64], lanes: LaneGeometry, index: int
) -> NDArray[np.float64]:
    """The bare membrane just left and right of lane `index`, row by row (NaN with no room).

    Never reaches into a neighbouring lane: only the columns between this
    lane's edge (plus a small margin) and the neighbour's are read.
    """
    w = signal.shape[1]
    lane = lanes.lanes[index]
    left_limit = lanes.lanes[index - 1].right if index > 0 else 0
    right_limit = lanes.lanes[index + 1].left if index + 1 < len(lanes.lanes) else w
    left = range(
        max(left_limit, lane.left - _BESIDE_MARGIN - _BESIDE_WIDTH),
        max(0, lane.left - _BESIDE_MARGIN),
    )
    right = range(
        min(w, lane.right + _BESIDE_MARGIN),
        min(right_limit, lane.right + _BESIDE_MARGIN + _BESIDE_WIDTH),
    )
    columns = [*left, *right]
    if not columns:
        return np.full(lanes.bottom - lanes.top, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # rows with no finite pixel stay NaN
        return np.nanmedian(signal[lanes.top : lanes.bottom, columns], axis=1)


def trace_lanes(
    measured: Measured, lanes: LaneGeometry, background: Background, params: dict[str, Any]
) -> list[LaneTrace]:
    traces = []
    for i, lane in enumerate(lanes.lanes):
        profile = lane_profile(measured.signal, lane, lanes.top, lanes.bottom)
        traces.append(
            LaneTrace(
                top=lanes.top,
                profile=profile,
                baseline=background.estimate(
                    profile, params, beside_lane(measured.signal, lanes, i)
                ),
                strip=strip(measured.signal, lane, lanes.top, lanes.bottom),
                saturated=strip(measured.saturated, lane, lanes.top, lanes.bottom).any(axis=1),
            )
        )
    return traces


BAND_COLUMNS = [
    "lane", "target", "named", "position", "top", "bottom",
    "area", "height", "width", "snr", "saturated", "manual", "image",
]  # fmt: skip


@dataclass
class BandTable:
    """One row per band (lane × target), in the columns of ``BAND_COLUMNS``."""

    frame: pd.DataFrame
    rows: list[Target]

    @classmethod
    def build(
        cls,
        bands: tuple[Band, ...],
        targets: tuple[Target, ...],
        traces: list[LaneTrace],
        integrator: Integrator,
        params: dict[str, Any],
        ladder_lanes: frozenset[int] = frozenset(),
        traces_on: dict[str, list[LaneTrace]] | None = None,
    ) -> BandTable:
        """The table for `bands`; ladder marks are measured but never grouped into unnamed rows.

        A target measured on another image (``Target.on``) reads its bands
        from that image's traces in `traces_on` (keyed by ``ImageEntry.key``).
        """
        valid = [b for b in bands if 0 <= b.lane < len(traces)]
        rows = band_rows([b for b in valid if b.lane not in ladder_lanes], targets)
        ordered = sorted(valid, key=lambda b: (b.lane, b.position))
        others = traces_on or {}

        def source(band: Band) -> str:
            target = target_of(band, rows)
            on = target.on if target is not None else ""
            return on if on in others and band.lane < len(others[on]) else ""

        sources = [source(b) for b in ordered]

        def trace_of(index: int) -> LaneTrace:
            on = sources[index]
            return others[on][ordered[index].lane] if on else traces[ordered[index].lane]

        areas: dict[int, float] = {}
        for lane, on in {(b.lane, sources[i]) for i, b in enumerate(ordered)}:
            in_lane = [i for i, b in enumerate(ordered) if b.lane == lane and sources[i] == on]
            trace = trace_of(in_lane[0])
            windows = [
                (
                    ordered[i].position - trace.top,
                    ordered[i].top - trace.top,
                    ordered[i].bottom - trace.top,
                )
                for i in in_lane
            ]
            for i, area in zip(
                in_lane, integrator.integrate_lane(trace.corrected, windows, params), strict=True
            ):
                areas[i] = area
        records = []
        for index, band in enumerate(ordered):
            trace = trace_of(index)
            corrected = trace.corrected
            top, bottom, peak = (
                band.top - trace.top,
                band.bottom - trace.top,
                band.position - trace.top,
            )
            window = corrected[max(0, top) : max(0, bottom)]
            height = float(corrected[peak]) if 0 <= peak < len(corrected) else 0.0
            target = target_of(band, rows)
            records.append(
                {
                    "lane": band.lane,
                    "target": target.name if target else "",
                    "named": bool(target and target.named),
                    "position": band.position,
                    "top": band.top,
                    "bottom": band.bottom,
                    "area": areas[index],
                    "height": height,
                    "width": float(np.sum(window >= height / 2)) if height > 0 else 0.0,
                    "snr": height / noise_level(corrected),
                    "saturated": bool(trace.saturated[max(0, top) : max(0, bottom)].any()),
                    "manual": band.manual,
                    "image": sources[index],
                }
            )
        return cls(pd.DataFrame(records, columns=BAND_COLUMNS), rows)


#: Fewer columns than this between lanes, and each row's background is its faintest pixels instead.
_MIN_GAP_COLUMNS = 6
_FALLBACK_PERCENTILE = 5
_NOISE_PX = 5  # the square smoothed over before the percentile
#: Rows the background is smoothed over (it changes slowly down a membrane).
_BACKGROUND_ROWS = 15
#: A lane with more of its rows than this outside the other image can't be totalled.
_MOST_OUTSIDE = 0.1


@dataclass
class LaneTotals:
    """Each lane's whole-lane signal on another image of the membrane (a total-protein stain)."""

    image: int  # which image of the membrane
    values: dict[
        int, float
    ]  # lane → summed signal above the membrane background (nan: off the image)
    clipped: frozenset[int]  # lanes with saturated pixels
    background: NDArray[np.float64]  # per row, lanes.top to lanes.bottom


def membrane_background(rows: NDArray[np.float64], lanes: LaneGeometry) -> NDArray[np.float64]:
    """The bare membrane's signal in each row: the space between lanes, or the row's faintest pixels.

    Per row, because a stain's background often drifts down the membrane.
    """
    left, right = lanes.lanes[0].left, lanes.lanes[-1].right
    between = np.zeros(rows.shape[1], dtype=bool)
    between[left:right] = True
    for lane in lanes.lanes:
        between[lane.left : lane.right] = False
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # rows wholly off the image are NaN
        if between.sum() >= _MIN_GAP_COLUMNS:
            per_row = np.nanmedian(rows[:, between], axis=1)
        else:
            # Smoothed first: a low percentile of noisy pixels sits below the true background.
            span = rows[:, left:right]
            off = np.isnan(span)  # off the other image; the filter can't take NaN
            smooth = uniform_filter(
                np.where(off, np.nanmedian(span), span), _NOISE_PX, mode="nearest"
            )
            per_row = np.nanpercentile(np.where(off, np.nan, smooth), _FALLBACK_PERCENTILE, axis=1)
    per_row = np.where(np.isfinite(per_row), per_row, np.nanmedian(per_row))
    return uniform_filter1d(per_row, size=_BACKGROUND_ROWS, mode="nearest")


def whole_lanes(measured: Measured, lanes: LaneGeometry, image: int) -> LaneTotals:
    """Sum each lane above the membrane's own background, over the rows every lane covers.

    A stain like Ponceau colours every protein, so the whole lane, not its
    bands, is the measure of how much was loaded. A lane mostly off the image
    has no total. The others are summed over the same rows, the ones all of
    them cover, because a lane missing its top rows would otherwise read low
    and every value normalised to it high.
    """
    signal = measured.signal
    rows = signal[lanes.top : lanes.bottom]
    background = membrane_background(rows, lanes)
    columns = [strip(signal, lane, lanes.top, lanes.bottom) for lane in lanes.lanes]
    outside = [np.isnan(c).all(axis=1) for c in columns]
    kept = [i for i, off in enumerate(outside) if off.mean() <= _MOST_OUTSIDE]
    covered = ~np.logical_or.reduce([outside[i] for i in kept]) if kept else None
    values: dict[int, float] = {i: float("nan") for i in range(len(lanes.lanes))}
    clipped = set()
    for i in kept:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # a row part off the image
            profile = np.nanmedian(columns[i][covered], axis=1)
        values[i] = float(np.maximum(profile - background[covered], 0.0).sum())
        if strip(measured.saturated, lanes.lanes[i], lanes.top, lanes.bottom).any():
            clipped.add(i)
    return LaneTotals(image, values, frozenset(clipped), background)
