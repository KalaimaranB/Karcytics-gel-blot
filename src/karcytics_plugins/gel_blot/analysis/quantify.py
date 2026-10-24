"""Membrane → band table: every band's signal, measured the same way for every caller.

Exports, the results strip, figures and statistics all read the
:class:`BandTable` (one row per band) or the results built from it, so
there is one place where a number is computed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray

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


def trace_lanes(
    measured: Measured, lanes: LaneGeometry, background: Background, params: dict[str, Any]
) -> list[LaneTrace]:
    traces = []
    for lane in lanes.lanes:
        profile = lane_profile(measured.signal, lane, lanes.top, lanes.bottom)
        traces.append(
            LaneTrace(
                top=lanes.top,
                profile=profile,
                baseline=background.estimate(profile, params),
                strip=strip(measured.signal, lane, lanes.top, lanes.bottom),
                saturated=strip(measured.saturated, lane, lanes.top, lanes.bottom).any(axis=1),
            )
        )
    return traces


BAND_COLUMNS = [
    "lane", "target", "named", "position", "top", "bottom",
    "area", "height", "width", "snr", "saturated", "manual",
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
    ) -> BandTable:
        """The table for `bands`; ladder marks are measured but never grouped into unnamed rows."""
        valid = [b for b in bands if 0 <= b.lane < len(traces)]
        rows = band_rows([b for b in valid if b.lane not in ladder_lanes], targets)
        records = []
        for band in sorted(valid, key=lambda b: (b.lane, b.position)):
            trace = traces[band.lane]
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
                    "area": integrator.integrate(corrected, top, bottom, params),
                    "height": height,
                    "width": float(np.sum(window >= height / 2)) if height > 0 else 0.0,
                    "snr": height / noise_level(corrected),
                    "saturated": bool(trace.saturated[max(0, top) : max(0, bottom)].any()),
                    "manual": band.manual,
                }
            )
        return cls(pd.DataFrame(records, columns=BAND_COLUMNS), rows)
