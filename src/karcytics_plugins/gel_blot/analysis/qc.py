"""Quality checks: problems with a membrane, each in plain words, with a fix where one exists.

A check reads a :class:`QCContext` and returns :class:`Issue`s. Each issue
names the stage it belongs to (the stage rail shows the worst one) and,
when the session has a command that solves it, that command's ``fix`` id.
Add a check by writing a function and appending it to ``CHECKS``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum

from .model.image import BlotImage
from .model.membrane import Membrane
from .model.plan import LaneKind
from .pipeline import Stage
from .quantify import BandTable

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


@dataclass
class QCContext:
    membrane: Membrane
    image: BlotImage | None
    bands: BandTable | None
    normalizer_id: str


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
    elif norm.loading_target and ctx.bands is not None:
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
    normalization_choices,
]


def run_checks(ctx: QCContext) -> list[Issue]:
    return [issue for check in CHECKS for issue in check(ctx)]
