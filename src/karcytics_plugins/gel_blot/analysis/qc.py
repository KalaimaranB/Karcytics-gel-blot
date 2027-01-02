"""Quality checks: problems with a membrane, each in plain words, with a fix where one exists.

A check reads a :class:`QCContext` and returns :class:`Issue`s. Each issue
names the stage it belongs to (the stage rail shows the worst one) and,
when the session has a command that solves it, that command's ``fix`` id.
Add a check by writing a function and appending it to ``CHECKS``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum
from functools import cached_property

import numpy as np

from .exposure_advice import Advice
from .model.image import BlotImage, ImageRole
from .model.membrane import Membrane
from .model.placement import LOOSE_FIT_PX, PlaceMethod, doubts
from .model.plan import LaneKind
from .pipeline import Stage
from .quantify import BandTable, LaneTotals

#: Below this signal-to-noise a "band" may be noise.
LOW_SNR = 3.0


class Severity(IntEnum):
    INFO = 1
    WARNING = 2
    ERROR = 3


@dataclass(frozen=True)
class Issue:
    stage: Stage
    severity: Severity
    message: str
    lane: int | None = None
    target: str = ""
    fix: str = ""  # a BlotSession.apply_fix id, or "" when the user has to decide


def _no_specks() -> int:
    return 0


def _no_advice() -> tuple[Advice, ...]:
    return ()


@dataclass
class QCContext:
    """What the checks read. The slow inputs (specks, exposure advice) are worked out only
    when a check first asks for them, so a checklist that doesn't need them never waits.
    """

    membrane: Membrane
    image: BlotImage | None
    bands: BandTable | None
    normalizer_id: str
    totals: LaneTotals | None = None
    integrator_id: str = "window"
    count_specks: Callable[[], int] = field(default=_no_specks, repr=False)
    find_advice: Callable[[], tuple[Advice, ...]] = field(default=_no_advice, repr=False)

    @cached_property
    def specks(self) -> int:
        """Dust and stray spots found inside lanes, not yet excluded."""
        return self.count_specks()

    @cached_property
    def exposure_advice(self) -> tuple[Advice, ...]:
        return self.find_advice()


Check = Callable[[QCContext], list[Issue]]


def _lane(i: int) -> str:
    return f"Lane {i + 1}"


def no_image(ctx: QCContext) -> list[Issue]:
    if ctx.membrane.image is None:
        return [Issue(Stage.IMAGES, Severity.ERROR, "Open a blot image to start.")]
    return []


def eight_bit(ctx: QCContext) -> list[Issue]:
    if ctx.image is not None and ctx.image.bit_depth == 8:
        return [
            Issue(
                Stage.IMAGES,
                Severity.WARNING,
                "This is an 8-bit image. If the imager exported it with display contrast, intensities "
                "are no longer proportional to protein. Export the raw 16-bit file if you can.",
            )
        ]
    return []


def no_lanes(ctx: QCContext) -> list[Issue]:
    if ctx.membrane.image is not None and not ctx.membrane.lanes.lanes:
        return [Issue(Stage.LANES, Severity.ERROR, "No lanes were found.", fix="find_lanes")]
    return []


def lane_count_mismatch(ctx: QCContext) -> list[Issue]:
    planned, found = len(ctx.membrane.plan), len(ctx.membrane.lanes)
    if planned and found and planned != found:
        return [
            Issue(
                Stage.LANES,
                Severity.WARNING,
                f"The loading plan has {planned} lanes but {found} were found.",
                fix="find_lanes",
            )
        ]
    return []


def no_ladder(ctx: QCContext) -> list[Issue]:
    plan = ctx.membrane.plan
    if len(plan) and not plan.indices(LaneKind.LADDER):
        return [
            Issue(
                Stage.LANES,
                Severity.INFO,
                "No lane is marked as the ladder, so band sizes can't be given in kDa.",
            )
        ]
    return []


def unnamed_samples(ctx: QCContext) -> list[Issue]:
    plan = ctx.membrane.plan
    unnamed = [i for i in plan.indices(LaneKind.SAMPLE) if not plan.spec(i).name]
    if len(plan) and unnamed:
        lanes = ", ".join(str(i + 1) for i in unnamed)
        return [Issue(Stage.LANES, Severity.INFO, f"Sample lanes without a name: {lanes}.")]
    return []


def no_bands(ctx: QCContext) -> list[Issue]:
    if ctx.membrane.lanes.lanes and not ctx.membrane.bands:
        return [Issue(Stage.BANDS, Severity.WARNING, "No bands were found.", fix="find_bands")]
    return []


def saturated_bands(ctx: QCContext) -> list[Issue]:
    if ctx.bands is None or ctx.bands.frame.empty:
        return []
    clipped = ctx.bands.frame[ctx.bands.frame["saturated"]]
    return [
        Issue(
            Stage.BANDS,
            Severity.WARNING,
            f"{_lane(int(r.lane))}: {r.target} is saturated, so its value is only a lower bound (≥). "
            "Use a shorter exposure for this target.",
            lane=int(r.lane),
            target=str(r.target),
        )
        for r in clipped.itertuples(index=False)
    ]


def faint_bands(ctx: QCContext) -> list[Issue]:
    if ctx.bands is None or ctx.bands.frame.empty:
        return []
    faint = ctx.bands.frame[ctx.bands.frame["snr"] < LOW_SNR]
    return [
        Issue(
            Stage.BANDS,
            Severity.INFO,
            f"{_lane(int(r.lane))}: the band at y = {int(r.position)} is only {r.snr:.1f}× the noise. "
            "It may not be a band.",
            lane=int(r.lane),
            target=str(r.target),
        )
        for r in faint.itertuples(index=False)
    ]


def specks_in_lanes(ctx: QCContext) -> list[Issue]:
    if not ctx.specks:
        return []
    what = (
        "A speck of dust (or a stray spot)"
        if ctx.specks == 1
        else f"{ctx.specks} specks of dust or stray spots"
    )
    return [
        Issue(
            Stage.IMAGES,
            Severity.WARNING,
            f"{what} inside the lanes would be counted as signal. Excluding fills each from its "
            "sides, so it adds nothing.",
            fix="exclude_specks",
        )
    ]


def exposures(ctx: QCContext) -> list[Issue]:
    """A target saturated where it is measured, or clearer on a longer exposure that doesn't clip."""
    issues = []
    images = ctx.membrane.images
    for advice in ctx.exposure_advice:
        if not advice.needed:
            continue
        best = images[advice.best]
        seconds = f"{best.exposure_s:g} s" if best.exposure_s else best.title
        if advice.saturated_now:
            text = (
                f"{advice.target} is saturated on this exposure; the {seconds} exposure isn't. "
                "Measure it there."
            )
        else:
            text = f"{advice.target} is clearer on the longer {seconds} exposure, which doesn't saturate it."
        issues.append(
            Issue(
                Stage.BANDS,
                Severity.WARNING if advice.saturated_now else Severity.INFO,
                text,
                target=advice.target,
                fix=f"measure_on:{advice.target}:{advice.best}",
            )
        )
    return issues


def touching_bands(ctx: QCContext) -> list[Issue]:
    """Bands whose windows meet: a window sum gives each some of the other's signal. One issue."""
    if ctx.bands is None or ctx.bands.frame.empty or ctx.integrator_id == "peak_fit":
        return []
    rows = (
        ctx.bands.frame[~ctx.bands.frame["manual"]]
        if "manual" in ctx.bands.frame
        else ctx.bands.frame
    )
    pairs = 0
    for _, lane in rows.sort_values("top").groupby("lane"):
        tops, bottoms = lane["top"].to_numpy(), lane["bottom"].to_numpy()
        pairs += int(np.sum(bottoms[:-1] >= tops[1:]))
    if not pairs:
        return []
    what = "Two bands touch" if pairs == 1 else f"{pairs} pairs of bands touch"
    return [
        Issue(
            Stage.BANDS,
            Severity.INFO,
            f"{what}, so a window sum gives each some of its neighbour's signal. Fitting peaks "
            "measures each band on its own (best for close pairs such as ERK1/2).",
            fix="fit_peaks",
        )
    ]


def normalization_choices(ctx: QCContext) -> list[Issue]:
    if not ctx.membrane.bands:
        return []
    norm = ctx.membrane.normalization
    issues = []
    if ctx.normalizer_id == "loading_target" and not norm.loading_target:
        issues.append(
            Issue(
                Stage.NORMALIZE, Severity.INFO, "Choose the loading-control target to normalise by."
            )
        )
    elif ctx.normalizer_id == "loading_target" and norm.loading_target and ctx.bands is not None:
        lanes_with = set(
            ctx.bands.frame[ctx.bands.frame["target"] == norm.loading_target]["lane"].tolist()
        )
        samples = ctx.membrane.plan.indices(LaneKind.SAMPLE) or range(len(ctx.membrane.lanes))
        missing = [i for i in samples if i not in lanes_with]
        if missing:
            lanes = ", ".join(str(i + 1) for i in missing)
            issues.append(
                Issue(
                    Stage.NORMALIZE,
                    Severity.WARNING,
                    f"No {norm.loading_target} band in lane {lanes}.",
                )
            )
    if norm.control_lane is None:
        issues.append(
            Issue(Stage.NORMALIZE, Severity.INFO, "Choose a control lane to get fold changes.")
        )
    return issues


def unplaced_images(ctx: QCContext) -> list[Issue]:
    m = ctx.membrane
    issues = []
    for i in m.others():
        entry = m.images[i]
        if entry.placement is None:
            issues.append(
                Issue(
                    Stage.IMAGES,
                    Severity.WARNING,
                    f"{entry.title} isn't lined up with the blot yet, so it isn't used.",
                )
            )
        elif (
            entry.placement.method == PlaceMethod.LANDMARKS
            and entry.placement.residual > LOOSE_FIT_PX
        ):
            issues.append(
                Issue(
                    Stage.IMAGES,
                    Severity.WARNING,
                    f"{entry.title} lines up only to within {entry.placement.residual:.1f} px. "
                    "Check the landmark pairs.",
                )
            )
        elif entry.placement.pairs and ctx.image is not None:
            worries = doubts(entry.placement, ctx.image.shape)
            issues += [
                Issue(
                    Stage.IMAGES,
                    Severity.INFO if w.startswith("Two pairs") else Severity.WARNING,
                    w,
                )
                for w in worries
            ]
    return issues


def total_protein(ctx: QCContext) -> list[Issue]:
    m = ctx.membrane
    if ctx.normalizer_id != "total_protein":
        if m.placed(ImageRole.TOTAL_PROTEIN) and not m.normalization.loading_target:
            return [
                Issue(
                    Stage.NORMALIZE,
                    Severity.INFO,
                    "A total-protein image is lined up: you can normalise to it.",
                    fix="total_protein",
                )
            ]
        return []
    if ctx.totals is None:
        return [
            Issue(
                Stage.NORMALIZE,
                Severity.WARNING,
                "Normalising to total protein needs a total-protein image lined up with the blot.",
            )
        ]
    issues = []
    outside = [i for i, v in ctx.totals.values.items() if math.isnan(v)]
    if outside:
        lanes = ", ".join(str(i + 1) for i in outside)
        issues.append(
            Issue(
                Stage.NORMALIZE,
                Severity.WARNING,
                f"Lane {lanes} is outside the total-protein image, so it can't be normalised.",
            )
        )
    if ctx.totals.clipped:
        lanes = ", ".join(str(i + 1) for i in sorted(ctx.totals.clipped))
        issues.append(
            Issue(
                Stage.NORMALIZE,
                Severity.WARNING,
                f"The total-protein stain is saturated in lane {lanes}, so its total is too low. "
                "Use a shorter exposure of the stain.",
            )
        )
    return issues


CHECKS: list[Check] = [
    no_image,
    eight_bit,
    no_lanes,
    lane_count_mismatch,
    no_ladder,
    unnamed_samples,
    no_bands,
    saturated_bands,
    faint_bands,
    specks_in_lanes,
    exposures,
    touching_bands,
    normalization_choices,
    unplaced_images,
    total_protein,
]


def run_checks(ctx: QCContext) -> list[Issue]:
    return [issue for check in CHECKS for issue in check(ctx)]
