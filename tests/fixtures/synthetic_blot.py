"""Synthetic blots with a known amount in every band.

Accuracy tests need ground truth, which real images can't give. A blot is
described by a :class:`BlotSpec` (lanes, bands with molecular weights and
amounts, and how the imager behaves) and :func:`make_blot` renders it the
way a detector would: signal on a background, scaled by the exposure,
clipped at the detector's full scale, with optional noise, dust, a
background slope and a smiling gel. It returns the image together with
the truth: each band's integrated signal before clipping, which bands
clipped, and each lane's total signal.

Units: ``amount`` is a band's peak height as a fraction of full scale at
exposure gain 1, so ``amount * gain > 1`` saturates. True areas are in
detector counts summed down one column at the lane centre, so ratios
between them are what a correct densitometry pipeline must recover.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tifffile
from numpy.typing import NDArray

#: A common prestained protein ladder's marker weights (kDa), heaviest first.
DEFAULT_LADDER_KDA: tuple[float, ...] = (250, 150, 100, 75, 50, 37, 25, 20, 15, 10)

BandKey = tuple[int, str]  # (lane, target)


@dataclass(frozen=True)
class Band:
    """One band: which lane, what it is, where it runs and how much there is."""

    lane: int
    target: str
    mw_kda: float
    amount: float
    sigma_px: float = 2.5


@dataclass(frozen=True)
class BlotSpec:
    """Everything that decides how a synthetic blot looks."""

    n_lanes: int
    bands: tuple[Band, ...] = ()
    lane_pitch_px: int = 56
    lane_width_px: int = 40
    margin_px: int = 20
    height_px: int = 360
    top_px: int = 20
    bottom_px: int = 20
    mw_range_kda: tuple[float, float] = (250.0, 10.0)
    ladder_lane: int | None = None
    ladder_kda: tuple[float, ...] = DEFAULT_LADDER_KDA
    ladder_amount: float = 0.3
    smear: tuple[
        float, ...
    ] = ()  # per lane: an even protein smear along the lane (fraction of full scale)
    exposure_gain: float = 1.0
    bit_depth: int = 16  # 8, 12 (stored as uint16) or 16
    background: float = 0.05  # fraction of full scale
    background_slope: float = 0.0  # extra background from top to bottom (fraction of full scale)
    smile_px: float = 0.0  # how far the outermost lanes run ahead of the centre
    noise: float = 0.0  # standard deviation, fraction of full scale
    speckles: int = 0  # dust specks
    dark_bands: bool = True  # chemiluminescence/film convention: dark bands on a light background
    seed: int = 0


@dataclass
class SyntheticBlot:
    """A rendered blot and the truth behind it."""

    spec: BlotSpec
    image: NDArray[np.integer]
    full_scale: int
    lane_centres: list[float]
    band_y: dict[BandKey, float]
    true_area: dict[BandKey, float]
    saturated: frozenset[BandKey]
    lane_total: dict[int, float]
    speckle_mask: NDArray[np.bool_] = field(repr=False)

    def ratio(self, a: BandKey, b: BandKey) -> float:
        """The true ratio of two bands' signals (what fold change should recover)."""
        return self.true_area[a] / self.true_area[b]

    def write_tiff(self, path: Path) -> Path:
        """Save the image losslessly at its native bit depth."""
        tifffile.imwrite(path, self.image)
        return path


def mw_to_y(spec: BlotSpec, mw_kda: float) -> float:
    """Row of a straight lane where a protein of `mw_kda` runs (log-linear migration)."""
    hi, lo = spec.mw_range_kda
    usable = spec.height_px - spec.top_px - spec.bottom_px
    frac = (math.log10(hi) - math.log10(mw_kda)) / (math.log10(hi) - math.log10(lo))
    return spec.top_px + frac * usable


def smile_offset(spec: BlotSpec, lane: int) -> float:
    """Vertical offset of `lane` in a smiling gel: outer lanes run ahead (smaller y)."""
    if spec.n_lanes < 2:  # noqa: PLR2004 - a single lane can't smile
        return 0.0
    centre = (spec.n_lanes - 1) / 2
    return -spec.smile_px * ((lane - centre) / centre) ** 2


def make_blot(spec: BlotSpec) -> SyntheticBlot:
    """Render `spec` as a detector would and return the image with its truth."""
    if spec.bit_depth not in {8, 12, 16}:
        raise ValueError(f"bit_depth must be 8, 12 or 16, not {spec.bit_depth}")
    full = 2**spec.bit_depth - 1
    width = 2 * spec.margin_px + spec.n_lanes * spec.lane_pitch_px
    height = spec.height_px
    ys = np.arange(height, dtype=np.float64)
    xs = np.arange(width, dtype=np.float64)

    bands = list(spec.bands)
    if spec.ladder_lane is not None:
        bands += [
            Band(spec.ladder_lane, f"ladder_{mw:g}", mw, spec.ladder_amount, 1.8)
            for mw in spec.ladder_kda
        ]

    centres = [spec.margin_px + (i + 0.5) * spec.lane_pitch_px for i in range(spec.n_lanes)]
    lane_rows = np.zeros(
        (spec.n_lanes, height)
    )  # signal down each lane, fraction of full scale at gain 1
    band_y: dict[BandKey, float] = {}
    true_area: dict[BandKey, float] = {}
    band_rows: dict[BandKey, NDArray[np.float64]] = {}
    for band in bands:
        key = (band.lane, band.target)
        if key in band_y:
            raise ValueError(f"two bands share lane {band.lane} and target {band.target!r}")
        y = mw_to_y(spec, band.mw_kda) + smile_offset(spec, band.lane)
        rows = band.amount * np.exp(-((ys - y) ** 2) / (2 * band.sigma_px**2))
        lane_rows[band.lane] += rows
        band_y[key] = y
        band_rows[key] = rows
        true_area[key] = (
            band.amount * spec.exposure_gain * full * band.sigma_px * math.sqrt(2 * math.pi)
        )

    for lane, level in enumerate(spec.smear):
        if level:
            y0 = mw_to_y(spec, spec.mw_range_kda[0]) + smile_offset(spec, lane)
            y1 = mw_to_y(spec, spec.mw_range_kda[1]) + smile_offset(spec, lane)
            ramp_up = 1 / (1 + np.exp(-(ys - y0) / 3.0))
            ramp_down = 1 / (1 + np.exp((ys - y1) / 3.0))
            lane_rows[lane] += level * ramp_up * ramp_down

    across = np.stack(
        [1 / (1 + np.exp((np.abs(xs - c) - spec.lane_width_px / 2) / 1.0)) for c in centres]
    )
    signal = spec.exposure_gain * full * (lane_rows.T @ across)  # (height, width) in counts
    background = full * (spec.background + spec.background_slope * ys / max(height - 1, 1))
    counts = signal + background[:, None]

    rng = np.random.default_rng(spec.seed)
    if spec.noise:
        counts = counts + rng.normal(0.0, spec.noise * full, counts.shape)

    # A band is saturated when the noiseless counts at its lane's centre reach
    # full scale anywhere the band itself contributes (above 5% of its peak).
    centre_counts = spec.exposure_gain * full * lane_rows + background  # (lanes, height)
    saturated = frozenset(
        key
        for key, rows in band_rows.items()
        if np.any(centre_counts[key[0]][rows > 0.05 * rows.max()] >= full)
    )
    lane_total = {
        lane: float(spec.exposure_gain * full * lane_rows[lane].sum())
        for lane in range(spec.n_lanes)
    }

    counts = np.rint(np.clip(counts, 0, full))  # a detector reports whole counts
    speckle_mask = np.zeros((height, width), dtype=bool)
    for _ in range(spec.speckles):
        cy, cx, r = rng.integers(0, height), rng.integers(0, width), rng.integers(1, 4)
        speckle_mask |= (ys[:, None] - cy) ** 2 + (xs[None, :] - cx) ** 2 <= r**2
    counts[speckle_mask] = full  # dust reads as the strongest possible signal

    shown = full - counts if spec.dark_bands else counts
    dtype = np.uint8 if spec.bit_depth == 8 else np.uint16  # noqa: PLR2004 - the 8-bit case
    image = shown.astype(dtype)

    return SyntheticBlot(
        spec=spec,
        image=image,
        full_scale=full,
        lane_centres=centres,
        band_y=band_y,
        true_area=true_area,
        saturated=saturated,
        lane_total=lane_total,
        speckle_mask=speckle_mask,
    )
