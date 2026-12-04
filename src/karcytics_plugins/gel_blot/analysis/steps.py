"""The fourteen steps the workbench walks through, and what each one asks the user to check.

The steps are grouped into four stages (Prepare, Lanes, Bands, Results) and
each belongs to one pipeline ``Stage``. ``checklist(session, step)`` says,
in plain words, what is already right and what still needs the user; the
items reuse the QC checks so a problem is worded the same everywhere.
No Qt here: the guide panel and the step bar only display this.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from . import qc
from .groups import group_labels
from .model.bands import TargetRole
from .model.image import ImageRole
from .model.plan import LaneKind
from .pipeline import Stage
from .qc import Issue, Severity

if TYPE_CHECKING:
    from .session import BlotSession

GROUPS = ("Prepare", "Lanes", "Bands", "Results")


class StepId(StrEnum):
    IMAGE = "image"
    STRAIGHTEN = "straighten"
    CROP = "crop"
    PLACE = "place"
    LANES = "lanes"
    SAMPLES = "samples"
    BACKGROUND = "background"
    BANDS = "bands"
    PROTEINS = "proteins"
    SIZES = "sizes"
    NORMALISE = "normalise"
    COMPARE = "compare"
    FIGURE = "figure"
    EXPORT = "export"


@dataclass(frozen=True)
class Step:
    id: StepId
    group: int  # index into GROUPS
    name: str  # short, for the step bar
    title: str  # the guide's heading
    sentence: str  # what to do, in one sentence
    stage: Stage
    hint: str  # the status line while the step is open
    coming: str = ""  # the overhaul phase that fills it in, when it isn't there yet

    @property
    def index(self) -> int:
        return STEPS.index(self)


STEPS: tuple[Step, ...] = (
    Step(StepId.IMAGE, 0, "Check image", "Check the image",
         "Make sure this is the file to measure: the raw export, with no bands burnt out.",
         Stage.IMAGES, "Scroll to zoom · the histogram shows whether anything is burnt out"),
    Step(StepId.STRAIGHTEN, 0, "Straighten", "Straighten the blot",
         "Turn the image until the bands run along the dashed guides, with the wells at the top.",
         Stage.IMAGES, "Drag the slider, type an angle, or use ↑ ↓ in the box"),
    Step(StepId.CROP, 0, "Crop", "Crop to the membrane",
         "Drag a frame around the membrane. Only what's inside is searched for lanes.",
         Stage.IMAGES, "Drag on the image to draw the frame · Shift + drag over dust to exclude it"),
    Step(StepId.PLACE, 0, "Line up", "Line up the other images",
         "A stain or ladder photo is used only once it sits exactly on the blot. Same-framed images "
         "line up by themselves; a photo lines up from its crop: check the overlay.",
         Stage.IMAGES, "The overlay: dark where both agree, green or magenta where they don't"),
    Step(StepId.LANES, 1, "Find lanes", "Check the lanes",
         "Each lane should sit inside one blue frame. Drag an edge to fix it; right-click to split or merge.",
         Stage.LANES, "Drag a lane edge · right-click to split, merge or add a gap · click a lane to select it"),
    Step(StepId.SAMPLES, 1, "Name samples", "Name the samples",
         "Say what's in each lane: its name, its kind, each treatment and which replicate it is.",
         Stage.LANES, "Click a cell above a lane or in the table to edit it · paste a plan from Excel"),
    Step(StepId.BACKGROUND, 2, "Background", "Check the background",
         "The dashed line in the lane profile is what's subtracted. It should hug the baseline "
         "between bands, never cut through one.",
         Stage.BANDS, "Click a lane to see its profile and background"),
    Step(StepId.BANDS, 2, "Find bands", "Check the bands",
         "Every band should have a box. Double-click to add one, right-click to delete it, "
         "Shift + drag to set the exact rows.",
         Stage.BANDS, "Double-click to add a band · Shift + drag for an exact window · right-click to delete"),
    Step(StepId.PROTEINS, 2, "Name proteins", "Name the proteins",
         "Bands at the same height across lanes form a row. Name each row beside the blot and say "
         "what it's for.",
         Stage.BANDS, "Click a dashed row beside the blot to name it"),
    Step(StepId.SIZES, 2, "Sizes", "Read the sizes",
         "The ladder lane gives every band a size in kDa.",
         Stage.BANDS, "This step is optional for now", coming="Phase 6"),
    Step(StepId.NORMALISE, 3, "Normalise", "Normalise",
         "Divide each protein by a loading control or the total protein in the same lane, then "
         "compare each lane with a control lane.",
         Stage.NORMALIZE, "Click a lane to see its numbers"),
    Step(StepId.COMPARE, 3, "Compare", "Compare the groups",
         "Each group's mean, spread and fold change, from the factors you gave the lanes.",
         Stage.COMPARE, "Pick a protein at the top · Ctrl + C copies a table"),
    Step(StepId.FIGURE, 3, "Figure", "Make the figure",
         "Cropped strips for each protein with the treatment grid, laid out for a journal.",
         Stage.COMPARE, "A preview of the planned figure", coming="Phase 8"),
    Step(StepId.EXPORT, 3, "Export", "Export",
         "Pick what you need, or a preset. Every file carries the methods and the settings used.",
         Stage.COMPARE, "Presets pick a set in one click"),
)  # fmt: skip

BY_ID = {s.id: s for s in STEPS}


def steps_in(group: int) -> list[Step]:
    return [s for s in STEPS if s.group == group]


class Mark(StrEnum):
    """How a checklist item is shown: ticked, needs the user, or for information."""

    OK = "ok"
    WARN = "warn"
    INFO = "info"


@dataclass(frozen=True)
class Item:
    mark: Mark
    text: str
    fix: str = ""  # a BlotSession.apply_fix id
    fix_label: str = ""


#: What a fix link says, for fixes that read better than "Fix".
_FIX_LABELS = {
    "exclude_specks": "Exclude them",
    "fit_peaks": "Fit peaks",
    "measure_on": "Measure it there",
}


def _issue(issue: Issue) -> Item:
    mark = Mark.INFO if issue.severity == Severity.INFO else Mark.WARN
    label = _FIX_LABELS.get(issue.fix.partition(":")[0], "Fix") if issue.fix else ""
    return Item(mark, issue.message, issue.fix, label)


def _issues(session: BlotSession, *checks: qc.Check) -> list[Item]:
    ctx = session.qc_context()
    return [_issue(i) for check in checks for i in check(ctx)]


# ── One function per step ────────────────────────────────────────────────


def _image(s: BlotSession) -> list[Item]:
    image, measured = s.blot_image(), s.measured()
    if image is None or measured is None:
        return [Item(Mark.WARN, "Open a blot image to start.")]
    items = []
    if image.bit_depth > 8:
        items.append(Item(Mark.OK, f"{image.bit_depth}-bit image"))
    items += _issues(s, qc.eight_bit)
    clipped = int(measured.saturated.sum())
    frame = s.band_table().frame
    in_bands = int(frame["saturated"].sum()) if not frame.empty else 0
    if not clipped:
        items.append(Item(Mark.OK, "No saturated pixels"))
    elif in_bands:
        items.append(
            Item(
                Mark.WARN,
                f"{in_bands} band{'s are' if in_bands > 1 else ' is'} saturated (red on the blot)",
            )
        )
    else:
        items.append(
            Item(Mark.INFO, f"{clipped} saturated pixels, none in a band (dust or specks)")
        )
    polarity = "dark on a light membrane" if measured.dark_bands else "light on a dark membrane"
    items.append(Item(Mark.INFO, f"Bands are {polarity} (detected)"))
    return items


def _straighten(s: BlotSession) -> list[Item]:
    entry = s.membrane.image
    if entry is None:
        return []
    angle = entry.orientation.angle
    turned = (
        Item(Mark.OK, f"Turned {angle:+.2f}°")
        if angle
        else Item(Mark.INFO, "Not turned. Use Auto if the bands slope.", "auto_orient", "Auto")
    )
    return [turned, Item(Mark.INFO, "Wells should be at the top: if not, Turn (above the image)")]


def _crop(s: BlotSession) -> list[Item]:
    entry = s.membrane.image
    if entry is None:
        return []
    items = [
        Item(Mark.OK, f"Cropped to {entry.crop.width} × {entry.crop.height} px")
        if entry.crop
        else Item(Mark.INFO, "The whole image is searched for lanes")
    ]
    count = len(entry.exclusions)
    items.append(
        Item(Mark.OK, f"{count} region{'s' if count != 1 else ''} excluded")
        if count
        else Item(Mark.INFO, "Nothing excluded")
    )
    return items + _issues(s, qc.specks_in_lanes)


def _place(s: BlotSession) -> list[Item]:
    m = s.membrane
    others = m.others()
    if not others:
        return [
            Item(
                Mark.INFO,
                "Only one image. Add a total-protein stain or a ladder photo in Check image to "
                "use it here. You can skip this step.",
            )
        ]
    items = []
    for i in others:
        entry = m.images[i]
        name = s.assay.image_name(entry.role)
        placement = entry.placement
        if placement is None:
            items.append(Item(Mark.WARN, f"{name} isn't lined up yet, so it isn't used"))
        elif placement.pairs:
            items.append(
                Item(
                    Mark.OK,
                    f"{name}: {len(placement.pairs)} matching pairs"
                    + (f", within {placement.residual:.1f} px" if len(placement.pairs) > 2 else "")
                    + (", mirrored" if placement.mirrored else ""),
                )
            )
        elif placement.box is not None:
            items.append(Item(Mark.OK, f"{name}: lined up from its crop"))
        else:
            dx, dy = placement.shift
            moved = f", moved {dx:+.1f}, {dy:+.1f} px" if abs(dx) + abs(dy) >= 0.1 else ""
            items.append(Item(Mark.OK, f"{name}: same framing{moved}"))
    return items + [i for i in _issues(s, qc.unplaced_images) if "isn't lined up" not in i.text]


def _lanes(s: BlotSession) -> list[Item]:
    count = len(s.membrane.lanes)
    items = [Item(Mark.OK, f"{count} lanes found")] if count else []
    return items + _issues(s, qc.no_lanes, qc.lane_count_mismatch)


def _samples(s: BlotSession) -> list[Item]:
    plan = s.membrane.plan
    unnamed = _issues(s, qc.unnamed_samples)
    if unnamed:
        items = unnamed
    elif len(plan):
        items = [Item(Mark.OK, "Every sample lane is named")]
    else:
        items = [Item(Mark.WARN, "No lane is named yet")]
    items += _issues(s, qc.no_ladder)
    if plan.factor_names:
        items.append(Item(Mark.OK, "Factors: " + ", ".join(plan.factor_names)))
    else:
        items.append(Item(Mark.INFO, "No factors yet. Add one (e.g. Treatment) to compare groups."))
    return items


def _background(s: BlotSession) -> list[Item]:
    method, _ = s.method("background")
    return [Item(Mark.OK, f"Background: {method.label.lower()}")]


def _bands(s: BlotSession) -> list[Item]:
    m = s.membrane
    items = []
    if m.bands:
        lanes = len({b.lane for b in m.bands})
        items.append(Item(Mark.OK, f"{len(m.bands)} bands in {lanes} lanes"))
    return items + _issues(
        s,
        qc.no_bands,
        qc.saturated_bands,
        qc.faint_bands,
        qc.specks_in_lanes,
        qc.exposures,
        qc.touching_bands,
    )


_ROLE_WORDS = {
    TargetRole.TARGET: "target",
    TargetRole.LOADING: "loading control",
    TargetRole.TOTAL_PROTEIN: "total protein",
}


def _proteins(s: BlotSession) -> list[Item]:
    rows = s.band_table().rows
    named = [r for r in rows if r.named]
    unnamed = [r for r in rows if not r.named]
    items = [Item(Mark.OK, f"{r.name} named ({_ROLE_WORDS[r.role]})") for r in named]
    if unnamed:
        count = len(unnamed)
        items.append(Item(Mark.WARN, f"{count} row{'s' if count > 1 else ''} still unnamed"))
    if not rows:
        items.append(Item(Mark.WARN, "No rows of bands yet", "find_bands", "Find bands"))
    return items


def _sizes(s: BlotSession) -> list[Item]:
    ladders = s.membrane.plan.indices(LaneKind.LADDER)
    ladder = (
        Item(Mark.OK, "Ladder in lane " + ", ".join(str(i + 1) for i in ladders))
        if ladders
        else Item(Mark.INFO, "No lane is marked as the ladder")
    )
    return [ladder, Item(Mark.INFO, "Sizes in kDa arrive in Phase 6. You can skip this step.")]


def _normalise(s: BlotSession) -> list[Item]:
    norm = s.membrane.normalization
    items = []
    label = s.loading_label()
    if label:
        items.append(Item(Mark.OK, f"Normalised to {label}"))
    elif s.membrane.placed(ImageRole.TOTAL_PROTEIN):
        items.append(
            Item(Mark.WARN, "Choose what to normalise by", "total_protein", "Use total protein")
        )
    else:
        loading = [t.name for t in s.membrane.targets if t.role == TargetRole.LOADING]
        fix = f"loading:{loading[0]}" if loading else ""
        items.append(
            Item(Mark.WARN, "Choose a loading control", fix, f"Use {loading[0]}" if loading else "")
        )
    items += [i for i in _issues(s, qc.total_protein) if i.mark == Mark.WARN]
    if norm.control_lane is not None:
        items.append(Item(Mark.OK, f"Compared with {s.membrane.plan.lane_name(norm.control_lane)}"))
    samples = s.membrane.plan.indices(LaneKind.SAMPLE)
    if norm.control_lane is None:
        fix = f"control:{samples[0]}" if samples else ""
        name = s.membrane.plan.lane_name(samples[0]) if samples else ""
        items.append(Item(Mark.WARN, "Choose a control lane", fix, f"Use {name}" if name else ""))
    clipped = s.results().frame
    if not clipped.empty and clipped["saturated"].any():
        items.append(Item(Mark.WARN, "Some values are saturated: they show as ≥"))
    return items


def _compare(s: BlotSession) -> list[Item]:
    plan = s.membrane.plan
    items = []
    if not s.loading_label():
        items.append(Item(Mark.WARN, "Raw values: normalise first for fair comparisons"))
    groups = group_labels(plan)
    sizes = sorted({len(v) for v in groups.values()}) if groups else []
    if len(groups) >= 2:
        n = f"n = {sizes[0]}" if len(sizes) == 1 else f"n = {sizes[0]}–{sizes[-1]}"
        items.append(Item(Mark.OK, f"{len(groups)} groups, {n}"))
    else:
        items.append(
            Item(Mark.WARN, "Give the lanes a factor (Name samples) to make groups to compare")
        )
    items.append(Item(Mark.INFO, "Statistical tests arrive in Phase 7"))
    return items


def _figure(s: BlotSession) -> list[Item]:
    named = [t for t in s.membrane.targets if t.named]
    return [
        Item(Mark.OK, f"{len(named)} proteins to show")
        if named
        else Item(Mark.WARN, "Name a protein first"),
        Item(Mark.INFO, "Figure export arrives in Phase 8"),
    ]


def _export(s: BlotSession) -> list[Item]:
    open_issues = [i for i in s.issues() if i.severity >= Severity.WARNING]
    count = len(open_issues)
    return [
        Item(Mark.OK, "Methods text and citations included"),
        Item(Mark.OK, "The image's checksum is recorded"),
        Item(Mark.WARN, f"{count} open issue{'s' if count > 1 else ''} will be listed")
        if count
        else Item(Mark.OK, "No open issues"),
    ]


_CHECKLISTS: dict[StepId, Callable[[BlotSession], list[Item]]] = {
    StepId.IMAGE: _image,
    StepId.STRAIGHTEN: _straighten,
    StepId.CROP: _crop,
    StepId.PLACE: _place,
    StepId.LANES: _lanes,
    StepId.SAMPLES: _samples,
    StepId.BACKGROUND: _background,
    StepId.BANDS: _bands,
    StepId.PROTEINS: _proteins,
    StepId.SIZES: _sizes,
    StepId.NORMALISE: _normalise,
    StepId.COMPARE: _compare,
    StepId.FIGURE: _figure,
    StepId.EXPORT: _export,
}


def checklist(session: BlotSession, step: StepId, image: int | None = None) -> list[Item]:
    """What is right and what still needs the user at `step`.

    `image` is the other image Check image, Straighten or Crop shows, when
    it isn't the blot (a Ponceau photo is prepared the same way).
    """
    m = session.membrane
    if m.image is None:
        return [Item(Mark.WARN, "Open a blot image to start.")]
    other = image is not None and image != m.active and 0 <= image < len(m.images)
    if other and step in _PHOTO_CHECKLISTS:
        assert image is not None
        return _PHOTO_CHECKLISTS[step](session, image)
    return _CHECKLISTS[step](session)


# ── Another image, prepared as the blot is ───────────────────────────────


def _photo_image(s: BlotSession, i: int) -> list[Item]:
    m = s.membrane
    image, measured = s.derive.image_at(m, i), s.derive.measured_at(m, i)
    if image is None or measured is None:
        return [Item(Mark.WARN, "The image can't be read.")]
    name = s.assay.image_name(m.images[i].role)
    items = [
        Item(
            Mark.INFO,
            f"The {name.lower()} only says how much protein each lane holds, so a phone photo "
            "or an 8-bit file is fine.",
        )
    ]
    if image.is_colour:
        channel = m.images[i].channel
        named = image.channel_names[int(channel)] if channel.isdigit() else "the clearest"
        items.append(Item(Mark.OK, f"Read in {named.lower()} (Channel, to change it)"))
    clipped = 100 * float(measured.saturated.mean())
    items.append(
        Item(Mark.OK, "No pixels burnt out")
        if clipped == 0
        else Item(Mark.INFO, f"{clipped:.2f}% of pixels burnt out")
    )
    return items


def _photo_straighten(s: BlotSession, i: int) -> list[Item]:
    o = s.membrane.images[i].orientation
    turned = (
        Item(Mark.OK, f"Levelled {o.angle:+.2f}°")
        if o.angle
        else Item(Mark.INFO, "Not levelled. Use Auto-straighten if the bands slope.")
    )
    return [
        Item(
            Mark.INFO,
            "Lanes up and down, the ladder on the same side as on the blot: if not, Turn (above "
            "the image)",
        ),
        turned,
    ]


def _photo_crop(s: BlotSession, i: int) -> list[Item]:
    entry = s.membrane.images[i]
    if entry.crop is None:
        return [
            Item(
                Mark.WARN,
                "Not cropped yet: frame the same part of the membrane as the blot's frame",
            )
        ]
    items = [Item(Mark.OK, f"Cropped to {entry.crop.width} × {entry.crop.height} px")]
    if entry.placement is not None:
        items.append(Item(Mark.OK, "Lined up on the blot from the two frames: check it in Line up"))
    return items


_PHOTO_CHECKLISTS: dict[StepId, Callable[[BlotSession, int], list[Item]]] = {
    StepId.IMAGE: _photo_image,
    StepId.STRAIGHTEN: _photo_straighten,
    StepId.CROP: _photo_crop,
}


def needs_attention(items: list[Item]) -> bool:
    return any(i.mark == Mark.WARN for i in items)
