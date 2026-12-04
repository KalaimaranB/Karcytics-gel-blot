"""Finding lanes from the column profile: lane-sized hills, spaced like a comb.

1. **Column profile.** Each row's own background (a low percentile) is
   taken off, then every column is averaged down the blot. Lanes are hills.
2. **Top-hat.** A stiff baseline takes off uneven lighting across the
   membrane (which otherwise reads as a lane); then the profile minus its
   morphological opening keeps hills up to about a lane pitch wide.
3. **Pitch.** The comb's spacing is the first peak of the profile's
   autocorrelation where the shifted profile matches itself (positive), so
   faint lanes are found from where the strong ones are, and a dip inside
   each lane's top (a peak at half the pitch, but negative) is no pitch.
4. **Lanes.** With a count, the most prominent hills at least half a pitch
   apart. Without one, the clearly strong hills, then any comb positions
   between and beside them whose hill stands above the noise.
5. **Edges.** Where the top-hat falls to a share of its peak (25% by
   default), never past the valley between two lanes: the measured lane is
   the lane, not the space between lanes.
"""

from __future__ import annotations

import warnings

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter1d, grey_opening
from scipy.signal import find_peaks
from scipy.stats import spearmanr

from .baselines import als_baseline

#: Each row's background: this percentile of the row.
ROW_BACKGROUND_PERCENTILE = 10
_SMOOTH_PX = 2.0
_MIN_PITCH_PX = 12
_ALIKE = 0.0  # at the pitch, the profile must look like itself shifted (a positive correlation)
_TREND_SHARE = 8  # a trend spans more than this share of the width (as a smoothing σ)
_WINDOW_PER_PITCH = 1.3  # the opening's width, in pitches: wider than a lane, narrower than two
_STRONG_REFERENCE = 90  # hill strength is measured against this percentile of the hills
_STRONG = 0.25  # without a count, hills this share of the strongest are lanes for certain
_ABOVE_NOISE = 4.0  # a comb position is a lane when its hill is this many noise levels high
_SNAP = 0.3  # a comb position looks this share of a pitch either way for its hill
_APART = 0.6  # two lanes' centres are at least this share of a pitch apart
_VALLEY = 0.5  # two hills are one lane when the valley between them stays above this share
_MUCH_WIDER = 2.5  # an autocorrelation pitch this many hill spacings wide is the imbalance's
_MIN_CYCLES = 3  # fewer repeats across the width than this is an imbalance, not lanes
_HARMONIC_SHARE = 0.5  # the lanes' repeat has at least this share of the strongest repeat's power
_GAP_PITCHES = 1.5  # with a count, a gap this many pitches wide holds an empty lane
_NARROW = 0.4  # without a count, a lane narrower than this share of the typical lane is a speck
EDGE_SHARE = 0.25


def column_profile(signal: NDArray[np.float64]) -> tuple[NDArray[np.float64], float]:
    """Signal above each row's background, averaged down each column (smoothed), and its noise."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # rows or columns wholly outside are NaN
        background = np.nanpercentile(signal, ROW_BACKGROUND_PERCENTILE, axis=1, keepdims=True)
        raw = np.nanmean(np.clip(signal - background, 0.0, None), axis=0)
    raw = np.nan_to_num(raw)
    noise = 1.4826 * float(np.median(np.abs(np.diff(raw)))) / np.sqrt(2.0)
    # Smoothing over ~2σ√π columns lowers the noise by about that factor's square root.
    return gaussian_filter1d(raw, _SMOOTH_PX), noise / np.sqrt(2 * np.sqrt(np.pi) * _SMOOTH_PX)


def lane_pitch(profile: NDArray[np.float64]) -> int | None:
    """The distance between lane centres: the first clear peak of the profile's autocorrelation."""
    # Slow trends (uneven lighting, a darker side) swamp the comb: take them off first.
    centred = profile - gaussian_filter1d(profile, max(len(profile) / _TREND_SHARE, 1.0))
    centred = centred - centred.mean()
    auto = np.correlate(centred, centred, "full")[len(centred) - 1 :]
    if auto[0] <= 0:
        return None
    auto = auto / auto[0]
    # Lanes repeat, so at the pitch the profile matches itself shifted: a positive correlation.
    # A dip inside each lane's top makes a peak at about half the pitch, but there the shifted
    # profile runs against itself (negative): skip those. A tight crop holds few lanes, so look
    # up to 80% of the width.
    search = auto[_MIN_PITCH_PX : max(int(len(auto) * 0.8), _MIN_PITCH_PX + 3)]
    peaks, _ = find_peaks(search, prominence=0.05)
    alike = [int(p) for p in peaks if search[p] > _ALIKE]
    from_auto = alike[0] + _MIN_PITCH_PX if alike else None
    spacing = _comb_period(centred)
    if spacing is not None and (from_auto is None or from_auto > _MUCH_WIDER * spacing):
        # Many narrow lanes with a bright half and a faint half: the broad imbalance pulls the
        # whole autocorrelation below zero, so its first clear peak is far too wide. The comb's
        # own repeat in the spectrum says the pitch.
        return spacing
    return from_auto


def _comb_period(centred: NDArray[np.float64]) -> int | None:
    """The pitch from the profile's spectrum: the lowest strong repeat above the slow imbalance.

    A comb of lanes is a peak in the power spectrum at (width / pitch)
    cycles, often with a harmonic at twice that (a dip in each lane's top
    makes two hills per lane). The lowest frequency with at least
    ``_HARMONIC_SHARE`` of the strongest peak's power is the lanes' repeat;
    fewer than ``_MIN_CYCLES`` cycles across the width is the imbalance, not lanes.
    """
    n = len(centred)
    power = np.abs(np.fft.rfft(centred * np.hanning(n))) ** 2
    top = min(len(power) - 1, n // _MIN_PITCH_PX)
    if top <= _MIN_CYCLES:
        return None
    band = power[_MIN_CYCLES : top + 1]
    peaks, _ = find_peaks(band)
    if not len(peaks):
        return None
    strongest = float(band[peaks].max())
    first = next(int(p) for p in peaks if band[p] >= _HARMONIC_SHARE * strongest)
    k = first + _MIN_CYCLES
    # the peak's true position between bins (parabolic), for a pitch to the column
    lo, mid, hi = power[k - 1], power[k], power[k + 1] if k + 1 < len(power) else power[k]
    shift = 0.5 * (lo - hi) / (lo - 2 * mid + hi) if (lo - 2 * mid + hi) != 0 else 0.0
    period = int(round(n / (k + shift)))
    # Two hills per lane make the second harmonic the strongest: the lanes repeat at twice that
    # when the profile, its slow trend off, matches itself better shifted by 2p than by p.
    if 2 * period < n // 2 and _alike_at(centred, 2 * period) > _alike_at(centred, period):
        return 2 * period
    return period


def _alike_at(profile: NDArray[np.float64], shift: int) -> float:
    """How alike `profile` is to itself shifted by `shift`, trends broader than 2×shift off.

    A rank correlation (Spearman), so one big blob or edge can't outweigh every lane.
    """
    detail = profile - gaussian_filter1d(profile, 2.0 * shift)
    a, b = detail[:-shift], detail[shift:]
    if a.std() == 0 or b.std() == 0:
        return 0.0
    return float(spearmanr(a, b).statistic)


def top_hat(profile: NDArray[np.float64], window: int) -> NDArray[np.float64]:
    """Hills up to about `window` wide, with the slow trend under them taken off.

    A stiff baseline (asymmetric least squares, nearly a straight line under
    the whole profile) takes off any lighting slope first; the opening alone
    would eat hills sitting on a slope steeper than they are tall.
    """
    flat = profile - als_baseline(profile, (len(profile) / 2) ** 4)
    return flat - grey_opening(flat, size=max(window, 5), mode="nearest")


def _middle(hills: NDArray[np.float64], at: int) -> int:
    """The middle of the hill whose top is at `at`, between its half-height points.

    A lane's top is flat, so its highest column can sit anywhere across it;
    the middle is where the lane is.
    """
    half = hills[at] / 2
    left = right = at
    while left > 0 and hills[left - 1] > half:
        left -= 1
    while right < len(hills) - 1 and hills[right + 1] > half:
        right += 1
    return (left + right) // 2


def _comb_fill(
    hills: NDArray[np.float64], centres: list[int], pitch: int, floor: float
) -> list[int]:
    """`centres` plus the comb positions between and beside them that hold a hill above `floor`."""
    width = len(hills)
    reach = max(2, int(pitch * _SNAP))

    def snapped(guess: float) -> int | None:
        """The hill near `guess`: a true local top above `floor`, not the flank of a neighbour."""
        lo, hi = max(0, int(guess) - reach), min(width, int(guess) + reach + 1)
        if hi - lo < 3:  # noqa: PLR2004 - too close to the edge to hold a hill
            return None
        at = lo + int(np.argmax(hills[lo:hi]))
        inside = lo < at < hi - 1 and 0 < at < width - 1
        return _middle(hills, at) if inside and hills[at] > floor else None

    found = sorted(centres)
    filled = list(found)
    for a, b in zip(found, found[1:], strict=False):
        missing = round((b - a) / pitch) - 1
        for k in range(1, missing + 1):
            at = snapped(a + k * (b - a) / (missing + 1))
            if at is not None:
                filled.append(at)
    for step in (-pitch, pitch):  # outwards from the outermost lanes
        at = min(filled) if step < 0 else max(filled)
        while True:
            nxt = snapped(at + step)
            if nxt is None or abs(nxt - at) < pitch / 2:
                break
            filled.append(nxt)
            at = nxt
    return sorted(set(filled))


def _filled(
    hills: NDArray[np.float64], strong: list[int], pitch: int, floor: float
) -> tuple[list[int], int]:
    """The comb fill, with the pitch halved or thirded when every gap holds the extra lanes.

    Faint lanes barely show in the autocorrelation, which then reads the
    strong lanes' spacing (two or three pitches); the lanes between them
    give the true one away.
    """
    for parts in (3, 2):
        sub = pitch // parts
        if sub < _MIN_PITCH_PX or len(strong) < 2:  # noqa: PLR2004 - a gap needs two lanes
            continue
        expected = sum(round((b - a) / sub) - 1 for a, b in zip(strong, strong[1:], strict=False))
        filled = _comb_fill(hills, strong, sub, floor)
        between = [c for c in filled if strong[0] < c < strong[-1] and c not in strong]
        if expected and len(between) == expected:
            return filled, sub
    return _comb_fill(hills, strong, pitch, floor), pitch


def _distinct(hills: NDArray[np.float64], centres: list[int]) -> list[int]:
    """`centres` with any two whose valley stays high merged (a dip inside one lane isn't two lanes).

    Between two real lanes the signal falls most of the way to background;
    the lower hill of a pair whose valley stays above `_VALLEY` of it goes.
    """
    kept = sorted(centres)
    merged = True
    while merged and len(kept) > 1:
        merged = False
        for a, b in zip(kept, kept[1:], strict=False):
            valley = float(hills[a : b + 1].min())
            lower = min(hills[a], hills[b])
            if valley > _VALLEY * lower:
                kept.remove(a if hills[a] < hills[b] else b)
                merged = True
                break
    return kept


def _edges(hills: NDArray[np.float64], centres: list[int], share: float) -> list[tuple[int, int]]:
    lanes = []
    for i, c in enumerate(centres):
        floor = share * hills[c]
        lo = centres[i - 1] + int(np.argmin(hills[centres[i - 1] : c])) if i else 0
        hi = (
            c + int(np.argmin(hills[c : centres[i + 1]]))
            if i + 1 < len(centres)
            else len(hills) - 1
        )
        left = c
        while left > lo and hills[left - 1] > floor:
            left -= 1
        right = c
        while right < hi and hills[right + 1] > floor:
            right += 1
        lanes.append((left, right + 1))
    return lanes


def find_lanes(
    signal: NDArray[np.float64], count: int | None = None, edge_share: float = EDGE_SHARE
) -> list[tuple[int, int]]:
    """Lanes as (left, right) columns of `signal` (bands positive, NaN outside the image).

    `count` lanes when given.
    """
    if signal.size == 0 or signal.shape[1] < 3 or not np.isfinite(signal).any():  # noqa: PLR2004 - nothing to search
        return []
    profile, noise = column_profile(signal)
    width = len(profile)
    pitch = lane_pitch(profile) or width // (count or 2)
    if count:  # `count` lanes can't be further apart than the width allows
        pitch = min(pitch, width // count)
    pitch = max(_MIN_PITCH_PX, pitch)
    hills = top_hat(profile, int(_WINDOW_PER_PITCH * pitch))
    peaks, props = find_peaks(hills, distance=max(3, int(_APART * pitch)), prominence=0)
    if not len(peaks):
        return []
    prominence = props["prominences"]
    peaks = np.array([_middle(hills, int(p)) for p in peaks])
    # Against a high percentile of the hills, not the tallest: one dark blob or smear would
    # otherwise be the only "strong" hill and every lane would be measured against it.
    reference = (
        float(np.percentile(prominence, _STRONG_REFERENCE))
        if len(prominence) > 2
        else prominence.max()
    )  # noqa: PLR2004 - a percentile of two hills is the tallest
    strong = [int(p) for p, v in zip(peaks, prominence, strict=True) if v >= _STRONG * reference]
    centres, pitch = _filled(hills, strong, pitch, _ABOVE_NOISE * noise)
    centres = _distinct(hills, centres)
    if count:
        by_prominence = [int(p) for p in peaks[np.argsort(prominence)[::-1]]]
        centres = _distinct(hills, _to_count(hills, centres, by_prominence, count, pitch))
        centres = _completed(centres, count, pitch, width)
        return _edges(hills, centres, edge_share)
    lanes = _edges(hills, centres, edge_share)
    typical = float(np.median([r - left for left, r in lanes])) if lanes else 0.0
    return [(left, r) for left, r in lanes if r - left >= _NARROW * typical]


def _completed(centres: list[int], count: int, pitch: int, width: int) -> list[int]:
    """`centres` topped up to `count` at the lane pitch, for lanes with nothing in them.

    An empty lane makes no hill, so the plan's count can't be reached from
    hills alone. Gaps of 1.5 pitches or more get a lane a pitch from their
    neighbour first; then lanes are added outwards, on the side with more
    room, while there is half a pitch to spare.
    """
    out = sorted(centres)
    if not out or pitch <= 0:
        return out
    while len(out) < count:
        gaps = [(b - a, i) for i, (a, b) in enumerate(zip(out, out[1:], strict=False))]
        widest, at = max(gaps, default=(0, -1))
        if widest >= _GAP_PITCHES * pitch:
            out.insert(at + 1, out[at] + pitch)
            continue
        left_room, right_room = out[0], width - 1 - out[-1]
        if max(left_room, right_room) < pitch / 2:
            break
        if left_room >= right_room:
            out.insert(0, max(0, out[0] - pitch))
        else:
            out.append(min(width - 1, out[-1] + pitch))
    return out


def _to_count(
    hills: NDArray[np.float64], centres: list[int], by_prominence: list[int], count: int, pitch: int
) -> list[int]:
    """`centres` trimmed to the `count` highest hills, or topped up with the next most prominent."""
    if len(centres) > count:
        return sorted(sorted(centres, key=lambda c: hills[c], reverse=True)[:count])
    chosen = list(centres)
    for peak in by_prominence:
        if len(chosen) >= count:
            break
        if all(abs(peak - c) >= _APART * pitch for c in chosen):
            chosen.append(peak)
    return sorted(chosen)
