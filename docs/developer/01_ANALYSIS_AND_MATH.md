# Gel & Blot: analysis and mathematics

How the engine turns pixels into the numbers in Results, as the code does it today. Every
section names the module it describes. **The code is the source of truth**: if this page and
the code disagree, the code wins and this page is the bug. Fix it in the same change.

Everything here lives in `src/karcytics_plugins/gel_blot/analysis/` and has no Qt in it.
Formulas are written in plain text because the docs site doesn't render LaTeX.

## The pipeline at a glance

| Step | What happens | Where |
| :--- | :--- | :--- |
| Signal | Raw pixels become one number per pixel that grows with the amount of stain | `model/signal.py`, `model/image.py` |
| Prepare | Straighten, crop, exclude dust, line up other images of the membrane | `tilt.py`, `model/image.py`, `model/placement.py`, `membrane_photo.py` |
| Lanes | Find each lane's left and right edge | `lane_finding.py`, `stages/lanes.py` |
| Profiles | Each lane becomes a 1-D signal, top to bottom | `profile.py` |
| Background | A baseline is estimated under each profile and subtracted | `stages/background.py`, `baselines.py` |
| Bands | Peaks in the corrected profiles, shared across lanes as rows | `stages/bands.py`, `peak_fit.py`, `derive.py` |
| Amounts | Each band's window is summed (or a Gaussian fitted) | `stages/integrate.py`, `quantify.py` |
| Normalise | Each band is divided by its lane's loading | `stages/normalize.py`, `quantify.py` |
| Results | Normalised values and fold change against the control lane | `results.py` |
| Groups | Mean, spread and ratio per group of lanes | `groups.py` |
| Checks | Quality issues, with a fix where there is one | `qc.py`, `artifacts.py`, `exposure_advice.py` |

Each method family (lanes, background, bands, integration, normalisation) is a registry in
`stages/`. The first method registered is the default. Each method states its parameters, a
one-line summary, its citations and the sentence it adds to the exported Methods text.

Derived results are cached per input in `derive.py` (`Derivations`, bounded by
`CACHE_SIZES`). An edit changes the `Membrane`, and only the results that depend on what
changed are computed again.

## 1. From pixels to signal

`model/signal.py` and `measure()` in `model/image.py`.

Every measurement works on **signal**: float64 in [0, 1], 0 for empty membrane and higher
where there is more protein. Display contrast (brightness, gamma, the histogram handles) never
enters it, so changing how an image looks never changes a number.

1. **Full scale.** For integer images, the detector's ceiling. A 16-bit file whose brightest
   pixel is below 2^10, 2^12 or 2^14 is read as a 10-, 12- or 14-bit detector, so a 12-bit
   camera saved as 16 bits isn't read against 65535. For float images: 1.0 if everything is in
   [0, 1], otherwise the brightest pixel, just above it.
2. **Grey.** `grey = raw / full_scale`, clipped to [0, 1]. A colour image uses its most
   contrasted channel, judged by the 0.5 to 99.5 percentile spread. If all channels carry the
   same picture (within 2% of full scale), it uses ITU-R BT.709 luminance
   (0.2125 R + 0.7154 G + 0.0721 B). Separate detector channels (LI-COR 700/800 and the like)
   are separate images, not colours.
3. **Direction.** Most of a blot is empty membrane, so the median pixel is background. If the
   median grey is at least 0.5, bands are dark on light (film, most chemiluminescence exports)
   and `signal = 1 − grey`. Otherwise bands are light on dark (fluorescence) and
   `signal = grey`. The user can override this.
4. **Saturation.** A pixel is saturated when it sits at the strong end of the range:
   `grey ≤ 0` for dark bands, `grey ≥ 1` for light ones. The mask follows the image through
   every turn and crop.

Signal is a share of the detector's range. Band amounts therefore compare within one image,
and across images only when they were taken with the same exposure and settings.

## 2. Preparing the image

### Straighten (`tilt.py`)

The image is shrunk to 300 px on its longest side and reduced to its edges, inside a central
disc so the corners a turn adds don't count, with strong edges capped at the 99th percentile so
one band can't dominate. Each candidate angle turns the edge image and is scored by the
variance of its row sums: level bands put their edges into few rows. The sweep
runs in 0.25° steps and is refined to 0.05°. The automatic result is ignored when it is under
1° or lands on the ±15° edge of the sweep. Turns resample the image; quarter turns and mirrors
don't.

### Crop and exclusions (`model/image.py`, `without_exclusions`)

Only what is inside the crop is searched for lanes. An excluded rectangle (dust, or a speck
the user accepted) is filled from the columns beside it, row by row:

- with columns on both sides: a straight line between the column to its left and the column
  to its right
- against one edge: that side's column, repeated
- across the whole width: the median of the rows outside it

The filled pixels are not saturated.

### Other images of the membrane (`model/placement.py`, `derive.py`)

A total-protein stain or a ladder photo is measured only once it sits on the blot. Placement
is one of: the same framing (same size, no change), an outline (the membrane's corners), or
landmarks. With two landmark pairs it is a similarity (shift, turn, scale); with three or more
it also detects a mirrored image. The other image's signal and saturation mask are warped onto
the blot's grid; pixels with no source are NaN.

### Photos of a membrane (`membrane_photo.py`)

A phone photo is squared up: its four corners are found, a projective transform rectifies
it, and the SDK's `illumination` flattens uneven lighting. That corrected image is then
treated like any other.

## 3. Lanes (`lane_finding.py`, `stages/lanes.py`)

**Profile lanes** (the default):

1. Each row's background, its 10th percentile, is subtracted, so a sloping or uneven
   membrane doesn't look like a lane.
2. The rows are averaged into a column profile across the width and lightly smoothed.
3. A top-hat removes what isn't a lane. An asymmetric least-squares trend takes out slow
   drift; then a grey opening 1.3 lane pitches wide (wider than a lane, narrower than two)
   takes out the rest.
4. The lane pitch comes from the profile's autocorrelation: the first repeat with positive
   correlation, at least 12 px. A repeat that spans fewer than 3 cycles across the width is an
   imbalance, not lanes.
5. A comb at that pitch is snapped to the hills, each position looking up to 0.3 of a pitch
   either way. A position counts as a lane when its hill stands 4 noise levels high or, with no
   lane count given, reaches 25% of the strongest hills.
6. Each lane's edges are where its hill falls to 25% of its peak (`EDGE_SHARE`).

With a lane count from the plan, a gap 1.5 pitches wide holds an empty lane. Without one, a
lane narrower than 0.4 of the typical lane is a speck and is dropped. `found.uniform()` can
give every lane the same width.

**Projection lanes** threshold the column profile (Otsu). **Equal lanes** split the crop into
equal strips. Both exist for blots where the default struggles.

## 4. Lane profiles (`profile.py`)

A lane's profile is, for each row, the **median** of the centred 50% of its width
(`SAMPLE_FRACTION`), then smoothed over 3 rows. The median ignores specks and the outer edges,
because lane borders are rarely exact. Because it is a median per row, a lane's profile, and
every amount computed from it, doesn't depend on how wide the lane is drawn.

## 5. Background (`stages/background.py`, `baselines.py`)

A baseline `b` is estimated under each profile `p`; bands are measured on the corrected
profile `c = p − b`. Six methods:

| Method | How | Defaults | Reference |
| :--- | :--- | :--- | :--- |
| **Rolling ball** (default) | Grey opening of `p` with a flat window of `2r + 1` rows, then a running mean over `max(3, r // 4)` rows, capped at the profile's maximum. Follows a straight slope exactly. | `r` = 40% of the lane's height, clipped to 15–300 px | Sternberg 1983 |
| **Asymmetric least squares** | Whittaker smoother that weights points above the fit by `a` and below it by `1 − a`, refitted for 10 rounds. Bends with a curved background. | smoothness `λ = w⁴`, `w` = 25% of the height (at least 10 px); `a` = 0.01 | Eilers 2005 |
| **Lane edges** | The membrane just outside the lane: up to 8 columns each side, 2 px clear of the edge, median per row, gaps interpolated, smoothed over 15 rows. Falls back to rolling ball where there's no room. | | |
| **Linear** | A straight line between the lowest points of the top and bottom 10% of the profile, after a 5-row smooth. | | |
| **Rolling minimum** | A running minimum, then a running mean. The old engine's "rolling ball", kept so older analyses can be reproduced. | | |
| **None** | `b = 0` | | |

The rolling ball here is a true morphological opening (erosion then dilation), not a running
minimum: a running minimum alone sits below the background everywhere, by up to the
background's slope times `r`.

## 6. Finding bands (`stages/bands.py`, `peak_fit.py`, `derive.py`)

### Noise

The noise of a corrected profile is the robust standard deviation of what a 31-row running
mean leaves:

    residual = c − running_mean(c, 31)
    noise    = 1.4826 × median(|residual − median(residual)|)

### Peaks (`PeakBands`)

Peaks come from `scipy.signal.find_peaks` on `c`, with:

- height and prominence both at least `noise × min_snr`, with floors of 0.02 (height) and
  0.005 (prominence)
- at least `min_distance` rows apart
- width between `min_width` and `max_width`

| Parameter | Default |
| :--- | :--- |
| `min_snr` | 3 |
| `min_distance` | 10 px |
| `min_width` / `max_width` | 3 / 80 px |
| `edge_margin` | 5% of the lane at each end |
| `doublets` | on |

A peak must also run across the lane, not sit in one column: its band-likeness score on the
strip (`_band_likeness_score`, still in `peak_analysis.py`) must reach `max(0.002, 0.8 × noise)`.

### A band's window

A band's rows run from two half-widths above its top to two half-widths below it. The top is
every row within 99% of the peak's height, which is the flat top of a saturated band. The
half-width is the narrower side's, measured at half the peak's rise, so a smear or a weak
neighbour on one side doesn't double the window. For a clean Gaussian band this is about ±1
full width at half maximum about its centre: ±2.35 σ, 98% of the band.

### Neighbours (`split_at_valleys`)

Two neighbouring peaks whose dip stays above 70% of the smaller one are a shoulder of a single
band. This is Rayleigh's criterion, which puts a just-resolved dip at about 74%. The two become
one band over both windows. Other neighbours are cut at the lowest row between them, so no row
counts in two bands.

### Doublets (`peak_fit.resolve`)

With `doublets` on, each band is fitted with one Gaussian and with two. It is split when the
two-peak fit is better by the Bayesian information criterion (Schwarz 1978):

    BIC = RSS / noise² + k × ln(n)

The split happens only when all of these hold:

- the BIC gain is more than 10
- the smaller peak has at least 10% of the larger one's area
- the peaks are at least 1.5 σ apart
- their widths differ by no more than a factor of 2.5

A band with any saturated row is never split, because a flat top fits two peaks well.

### Rows across lanes (`derive.py`, `band_rows`)

Bands are found on the **mean** of the sample lanes' corrected profiles, not lane by lane. A
band in any lane makes a row, and every lane is measured over the same rows. A strip made of
each row's strongest lane checks that the peak runs across a lane. Each lane then gets a band
in every row, its peak at that lane's own maximum inside the row's window. Ladders, and blots
with a single sample lane, are handled lane by lane. Bands the user added or edited (manual
bands) are kept as they are.

Bands at the same height across lanes, within 12 px (`ROW_TOLERANCE_PX`), form a **row**
(`Target`) that the user names. A row named like a loading control (actin, GAPDH, tubulin,
vinculin, histone H3, lamin B1) becomes the loading control the first time it is named, unless
the name marks a modified form (p-, phospho-, acetyl-, a residue such as S473 or K27).

## 7. Band amounts (`stages/integrate.py`, `quantify.py`)

**Window sum** (the default): the positive part of the corrected profile, summed over the
band's window.

    area = Σ max(c[y], 0),   y from top to bottom

**Peak fit**: a Gaussian per band, with bands that touch fitted together by least squares
(`scipy.optimize.least_squares`), each band getting its own peak's area:

    area = h × σ × √(2π)

Use peak fit for close pairs, where a window cut between them would share the signal out
wrongly. The checks warn when windows touch under window sum.

The area's unit is signal × rows. A band is **saturated** when any pixel of its lane strip in
its rows is saturated; its amount is then a lower bound, shown as ≥.

## 8. Normalisation (`stages/normalize.py`, `quantify.py`)

Each band's area is divided by a per-lane **loading factor**. Three methods:

- **Loading target** (the default): the loading control's area in the same lane
  (Taylor 2013).
- **Total protein**: the lane's total on a total-protein stain (Ponceau S, Coomassie,
  stain-free) lined up with the blot, divided by the mean total of the sample lanes
  (Pillai-Kastoori 2020). Dividing by the mean keeps the values in band units.
- **None**: factor 1.

Assays choose their own default: the Ponceau and stain-free Westerns use total protein, and
the housekeeping Western uses a loading target.

### Lane totals on a stain (`whole_lanes`)

A stain colours every protein, so the whole lane, not its bands, measures how much was loaded.

1. **Membrane background, per row**, because a stain's background often drifts down the
   membrane:
   - with at least 6 columns between lanes: the median of those columns
   - otherwise: the 5th percentile of the lanes' span, after a 5 px smooth (a low percentile
     of noisy pixels sits below the true background)
   - then smoothed over 15 rows
2. **Shared rows.** A lane with more than 10% of its rows off the stain image has no total
   (NaN). The other lanes are summed over the rows all of them cover, because a lane missing
   its top rows would otherwise read low, and every value normalised to it high.
3. **Total** = Σ max(median across the lane's centre − background, 0) over the shared rows.

## 9. Results (`results.py`)

Per lane and named row:

    normalized  = area / loading factor
    fold_change = normalized / normalized of the control lane, same row

A fold change is NaN when the reference is missing or not positive. Flags mark a saturated
band and a saturated loading control; either makes the value a bound.

## 10. Groups (`groups.py`)

Lanes with the same factors (from Name samples) form a group. The summary gives n, mean, SD,
SEM, a 95% confidence interval from the t distribution, the CV and the ratio to the reference
group.

- **Fold changes are averaged geometrically**: mean, SD and CI are taken on ln values and
  transformed back. The mean is then a geometric mean, SD and SEM are factors (shown as ×),
  and CV = 100 × √(exp(SD²) − 1). Ratios are symmetric on a log scale: 2 and 0.5 should
  average to 1, not 1.25. If any value is zero or negative, the arithmetic mean is used
  instead.
- **Other metrics** (area, normalised) use the arithmetic mean.
- **bounds** counts the saturated lanes in each group. A group with any is marked \*: its mean
  is a bound, not an estimate.
- **n is lanes on one blot.** These are technical replicates, and the export says so
  (`n_counts`). They show this blot's spread, not the experiment's.

## 11. Quality checks (`qc.py`)

Each check reads a `QCContext` and returns issues for a stage, with a fix command where there
is one. Specks and exposure advice are computed only when a check asks for them. The checks:

- no image; an 8-bit image (often exported with display contrast, so no longer
  proportional to protein)
- no lanes; lane count different from the plan; no ladder; unnamed samples
- no bands; saturated bands; faint bands
- specks inside lanes
- exposures: a target saturated where it is measured, or clearer on a longer exposure that
  doesn't clip
- touching bands (under window sum)
- normalisation choices; total protein problems; other images not yet lined up

### Specks (`artifacts.py`)

A speck is a small bright spot that isn't a band. A pixel is a speck candidate when it rises
above both a running median along its row and a running median down its column (31 rows, a
few band widths). It qualifies when:

- it rises at least 8 robust SDs above those medians
- it is at least half as strong again as the signal around it (a band's middle is a gentler bump)
- it covers at least 4 pixels
- it is narrower than 45% of the lane and at most 25 rows tall
- it is roughly round (aspect ratio at most 3)

Longer streaks are left to the user. An accepted speck is excluded with a 2 px rim and filled
as in section 2.

### Exposure advice (`exposure_advice.py`)

With several exposures of the same blot, the advice is the longest exposure that doesn't
saturate a target where it is measured.

## 12. What the numbers depend on

The same image with the same settings gives the same numbers: there is no randomness, and
every automatic choice (angle, lanes, background radius, bands) is stored in the saved
workflow. The exported Methods text lists every method, its parameters and its citations. The
numbers do depend on those choices, and on the image: a compressed or contrast-adjusted export
changes them, so start from the imager's raw file.
