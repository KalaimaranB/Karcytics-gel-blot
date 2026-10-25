"""Synthetic blots with a known amount in every band, and the bundled sample blot.

Accuracy tests need ground truth, which real images can't give, and a
first-time user needs a blot to explore before trusting their own data:
both come from here. A blot is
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
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import tifffile
from numpy.typing import NDArray
from PIL import Image
from skimage.transform import AffineTransform, warp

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


@dataclass
class _LaneRows:
    """Signal down each lane (fraction of full scale at gain 1) and each band's truth."""

    rows: NDArray[np.float64]
    band_y: dict[BandKey, float]
    true_area: dict[BandKey, float]
    band_rows: dict[BandKey, NDArray[np.float64]]


def _lane_rows(spec: BlotSpec, ys: NDArray[np.float64], full: int) -> _LaneRows:
    bands = list(spec.bands)
    if spec.ladder_lane is not None:
        bands += [
            Band(spec.ladder_lane, f"ladder_{mw:g}", mw, spec.ladder_amount, 1.8)
            for mw in spec.ladder_kda
        ]
    out = _LaneRows(np.zeros((spec.n_lanes, len(ys))), {}, {}, {})
    for band in bands:
        key = (band.lane, band.target)
        if key in out.band_y:
            raise ValueError(f"two bands share lane {band.lane} and target {band.target!r}")
        y = mw_to_y(spec, band.mw_kda) + smile_offset(spec, band.lane)
        rows = band.amount * np.exp(-((ys - y) ** 2) / (2 * band.sigma_px**2))
        out.rows[band.lane] += rows
        out.band_y[key] = y
        out.band_rows[key] = rows
        out.true_area[key] = (
            band.amount * spec.exposure_gain * full * band.sigma_px * math.sqrt(2 * math.pi)
        )
    for lane, level in enumerate(spec.smear):
        if level:
            y0 = mw_to_y(spec, spec.mw_range_kda[0]) + smile_offset(spec, lane)
            y1 = mw_to_y(spec, spec.mw_range_kda[1]) + smile_offset(spec, lane)
            ramp_up = 1 / (1 + np.exp(-(ys - y0) / 3.0))
            ramp_down = 1 / (1 + np.exp((ys - y1) / 3.0))
            out.rows[lane] += level * ramp_up * ramp_down
    return out


def _dust(
    spec: BlotSpec, rng: np.random.Generator, ys: NDArray[np.float64], xs: NDArray[np.float64]
) -> NDArray[np.bool_]:
    mask = np.zeros((len(ys), len(xs)), dtype=bool)
    for _ in range(spec.speckles):
        cy, cx, r = rng.integers(0, len(ys)), rng.integers(0, len(xs)), rng.integers(1, 4)
        mask |= (ys[:, None] - cy) ** 2 + (xs[None, :] - cx) ** 2 <= r**2
    return mask


def make_blot(spec: BlotSpec) -> SyntheticBlot:
    """Render `spec` as a detector would and return the image with its truth."""
    if spec.bit_depth not in {8, 12, 16}:
        raise ValueError(f"bit_depth must be 8, 12 or 16, not {spec.bit_depth}")
    full = 2**spec.bit_depth - 1
    ys = np.arange(spec.height_px, dtype=np.float64)
    xs = np.arange(2 * spec.margin_px + spec.n_lanes * spec.lane_pitch_px, dtype=np.float64)
    lanes = _lane_rows(spec, ys, full)

    centres = [spec.margin_px + (i + 0.5) * spec.lane_pitch_px for i in range(spec.n_lanes)]
    across = np.stack(
        [1 / (1 + np.exp((np.abs(xs - c) - spec.lane_width_px / 2) / 1.0)) for c in centres]
    )
    signal = spec.exposure_gain * full * (lanes.rows.T @ across)  # (height, width) in counts
    background = full * (spec.background + spec.background_slope * ys / max(len(ys) - 1, 1))
    counts = signal + background[:, None]
    rng = np.random.default_rng(spec.seed)
    if spec.noise:
        counts = counts + rng.normal(0.0, spec.noise * full, counts.shape)

    # A band is saturated when the noiseless counts at its lane's centre reach
    # full scale anywhere the band itself contributes (above 5% of its peak).
    centre_counts = spec.exposure_gain * full * lanes.rows + background  # (lanes, height)
    saturated = frozenset(
        key
        for key, rows in lanes.band_rows.items()
        if np.any(centre_counts[key[0]][rows > 0.05 * rows.max()] >= full)
    )

    counts = np.rint(np.clip(counts, 0, full))  # a detector reports whole counts
    speckle_mask = _dust(spec, rng, ys, xs)
    counts[speckle_mask] = full  # dust reads as the strongest possible signal
    shown = full - counts if spec.dark_bands else counts
    dtype = np.uint8 if spec.bit_depth == 8 else np.uint16  # noqa: PLR2004 - the 8-bit case

    return SyntheticBlot(
        spec=spec,
        image=shown.astype(dtype),
        full_scale=full,
        lane_centres=centres,
        band_y=lanes.band_y,
        true_area=lanes.true_area,
        saturated=saturated,
        lane_total={
            lane: float(spec.exposure_gain * full * lanes.rows[lane].sum())
            for lane in range(spec.n_lanes)
        },
        speckle_mask=speckle_mask,
    )


#: The sample blot's lanes: the ladder, then control and treated in triplicate.
SAMPLE_LANES = ("Ladder", "Ctrl 1", "LPS 1", "Ctrl 2", "LPS 2", "Ctrl 3", "LPS 3")
_SAMPLE_TARGET = (0.12, 0.31, 0.13, 0.35, 0.11, 0.29)  # p-AKT (60 kDa), lanes 2–7
_SAMPLE_LOADING = (0.35, 0.32, 0.38, 0.35, 0.33, 0.37)  # GAPDH (37 kDa), slightly uneven loading


def sample_spec() -> BlotSpec:
    """A typical chemiluminescence blot: a ladder, ± treatment in triplicate, a target and GAPDH."""
    bands = [Band(lane, "p-AKT", 60, a) for lane, a in enumerate(_SAMPLE_TARGET, start=1)]
    bands += [Band(lane, "GAPDH", 37, a, 2.8) for lane, a in enumerate(_SAMPLE_LOADING, start=1)]
    return BlotSpec(
        n_lanes=len(SAMPLE_LANES),
        bands=tuple(bands),
        ladder_lane=0,
        noise=0.004,
        background_slope=0.04,
        smile_px=2.0,
        speckles=3,
        seed=7,
    )


def sample_plan_rows() -> list[list[str]]:
    """The sample blot's loading plan as a table (a header, then a row per lane)."""
    rows = [["Name", "Kind", "LPS", "Replicate"]]
    for i, name in enumerate(SAMPLE_LANES):
        if i == 0:
            rows.append([name, "ladder", "", ""])
        else:
            rows.append([name, "sample", "+" if name.startswith("LPS") else "−", name[-1]])
    return rows


#: Marker-like bands a total-protein stain shows in every lane (kDa, peak height at 1× loading).
_STAIN_BANDS = ((150, 0.05), (90, 0.08), (55, 0.12), (42, 0.10), (30, 0.07), (18, 0.05))


def total_protein_spec(spec: BlotSpec, loading: tuple[float, ...]) -> BlotSpec:
    """A total-protein stain of the blot `spec`: every lane stained in proportion to `loading`.

    Same lanes and framing, a smear plus a few stronger bands per lane, no
    dust, so each lane's true total (``lane_total``) scales with its loading.
    """
    bands = tuple(
        Band(lane, f"stain_{mw}", mw, height * load, 3.0)
        for lane, load in enumerate(loading)
        for mw, height in _STAIN_BANDS
        if load
    )
    return replace(
        spec,
        bands=bands,
        ladder_lane=None,
        smear=tuple(0.06 * load for load in loading),
        speckles=0,
        seed=spec.seed + 1,
    )


def write_sample(folder: Path) -> Path:
    """Write the sample blot as a 16-bit TIFF in `folder` and return its path."""
    folder.mkdir(parents=True, exist_ok=True)
    return make_blot(sample_spec()).write_tiff(folder / "sample_blot.tif")


def sample_loading() -> tuple[float, ...]:
    """How much went into each sample-blot lane, relative to the average (the ladder: 0)."""
    mean = sum(_SAMPLE_LOADING) / len(_SAMPLE_LOADING)
    return (0.0, *(a / mean for a in _SAMPLE_LOADING))


def write_sample_stain(folder: Path) -> Path:
    """Write the sample blot's Ponceau-style total-protein stain (same framing) and return its path."""
    folder.mkdir(parents=True, exist_ok=True)
    spec = total_protein_spec(sample_spec(), sample_loading())
    return make_blot(spec).write_tiff(folder / "sample_ponceau.tif")


#: The sample Ponceau photo: turned, smaller and off-centre on a grey bench, as a phone takes it.
PHOTO_TURN_DEG = 4.0
PHOTO_SCALE = 0.8
PHOTO_OFFSET = (90.0, 70.0)  # where the blot's top-left corner lands (x, y)
PHOTO_SHAPE = (440, 560)  # (height, width)
_MEMBRANE_RGB = np.array([247.0, 238.0, 238.0])  # a rinsed membrane: nearly white, a little pink
_PONCEAU_RGB = np.array([45.0, 205.0, 165.0])  # what full stain takes off each channel
_BENCH_RGB = (176.0, 178.0, 182.0)
_STAIN_GAIN = 2.5  # how deep the red gets per unit of stain


def ponceau_photo_matrix() -> NDArray[np.float64]:
    """The 2 × 3 affine taking a sample-blot pixel (x, y) to the same spot in the Ponceau photo."""
    turn = math.radians(PHOTO_TURN_DEG)
    c, s = PHOTO_SCALE * math.cos(turn), PHOTO_SCALE * math.sin(turn)
    return np.array([[c, -s, PHOTO_OFFSET[0]], [s, c, PHOTO_OFFSET[1]]])


def write_sample_ponceau_photo(folder: Path) -> Path:
    """Write the sample blot's Ponceau stain as a colour photo, framed unlike the blot.

    Red-pink bands on a pale membrane, lying turned on a grey bench, so it
    has to be lined up by clicking matching points (``ponceau_photo_matrix``
    is the truth to check against). The prestained ladder shows, as it does
    on a real Ponceau: its bands are good points to click.
    """
    folder.mkdir(parents=True, exist_ok=True)
    stain = make_blot(
        replace(
            total_protein_spec(sample_spec(), sample_loading()),
            dark_bands=False,
            noise=0.0,
            ladder_lane=0,
        )
    )
    spec = stain.spec
    amount = np.clip(stain.image / stain.full_scale - spec.background, 0.0, None) * _STAIN_GAIN
    membrane = np.clip(_MEMBRANE_RGB - amount[..., None] * _PONCEAU_RGB, 0.0, 255.0)
    forward = AffineTransform(matrix=np.vstack([ponceau_photo_matrix(), [0.0, 0.0, 1.0]]))
    channels = [
        warp(membrane[..., i], forward.inverse, output_shape=PHOTO_SHAPE, cval=_BENCH_RGB[i],
             preserve_range=True, order=1)
        for i in range(3)
    ]  # fmt: skip
    rng = np.random.default_rng(spec.seed)
    photo = np.stack(channels, axis=-1) + rng.normal(0.0, 1.5, (*PHOTO_SHAPE, 3))
    path = folder / "sample_ponceau_photo.png"
    Image.fromarray(np.rint(np.clip(photo, 0, 255)).astype(np.uint8)).save(path)
    return path
