"""Assays: what the user is measuring, and the images, steps, loading and help that go with it.

An assay is data over the one workbench. It names the images it asks for
(the measured one first, then a stain or photo used only for loading), how
the lanes are normalised, which steps it doesn't need, and its own words
for the steps where a western on Ponceau differs from one on GAPDH. The
membrane remembers its assay (``Membrane.assay``); a workflow saved before
assays existed gets one from its images (``assay_of``).

No Qt here: the start page, the step bar and the guide only display this.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .model.image import ImageRole
from .model.membrane import Membrane
from .steps import StepId


class Loading(StrEnum):
    """How an assay corrects for how much went in each lane (a ``normalize`` method id)."""

    TOTAL_PROTEIN = "total_protein"
    HOUSEKEEPING = "loading_target"
    NONE = "none"


class Framing(StrEnum):
    """How a second image sits relative to the blot, which decides how it is lined up."""

    SAME = "same"  # taken on the imager without moving the membrane: it lines itself up
    PHOTO = "photo"  # a separate photo or scan: matching points are clicked in both


@dataclass(frozen=True)
class ImageSlot:
    """One image the assay asks for."""

    role: ImageRole
    name: str  # "Ponceau stain photo"
    what: str  # one or two sentences: what to bring
    framing: Framing = Framing.SAME
    optional: bool = False
    called: str = ""  # its name inside a sentence, when that isn't just the name in lower case
    channel: str = ""  # the colour channel that shows it best, for a colour photo ("" to pick)

    @property
    def in_text(self) -> str:
        """The name as it reads mid-sentence ("the Ponceau stain photo", "the total-protein image")."""
        return self.called or self.name.lower()


@dataclass(frozen=True)
class Assay:
    id: str
    name: str
    icon: str
    group: str
    description: str
    slots: tuple[ImageSlot, ...]  # the first is the measured image
    loading: Loading
    skips: frozenset[StepId] = frozenset()
    #: Each step's sentence in this assay's words, where they differ from the general one.
    guide: dict[StepId, str] = field(default_factory=dict)
    #: A tip for this kind of blot, shown under a step's sentence.
    tips: dict[StepId, str] = field(default_factory=dict)
    #: (heading, text) for the start page.
    start_tips: tuple[tuple[str, str], ...] = ()
    outputs: str = ""
    coming: str = ""  # the overhaul phase that brings it (for developers; never shown)

    @property
    def stain(self) -> ImageSlot | None:
        """The image used for loading, when the assay has one."""
        return next((s for s in self.slots[1:] if s.role == ImageRole.TOTAL_PROTEIN), None)

    def sentence(self, step: StepId, general: str) -> str:
        return self.guide.get(step, general)

    def slot_for(self, role: ImageRole) -> ImageSlot | None:
        return next((s for s in self.slots if s.role == role), None)

    def image_name(self, role: ImageRole) -> str:
        """What an image with `role` is called in this assay ("Ponceau stain photo")."""
        slot = self.slot_for(role)
        return slot.name if slot is not None else role.label

    def image_in_text(self, role: ImageRole) -> str:
        """The same, as it reads mid-sentence ("Ponceau stain photo", "total-protein image")."""
        slot = self.slot_for(role)
        return slot.in_text if slot is not None else role.label.lower()


_BLOT = ImageSlot(
    ImageRole.SIGNAL,
    "Blot",
    "The image of your target: chemiluminescence or fluorescence, the raw export from the "
    "imager (a 16-bit TIFF measures best).",
)

_LINE_UP_BY_HAND = (
    "Your Ponceau photo was taken on its own, so it is framed differently from the blot. "
    "Cropped to the same part of the membrane, it lined itself up from the two frames; check "
    "that its lanes and ladder sit on the blot's."
)

WESTERN_PONCEAU = Assay(
    id="western_ponceau",
    name="Western · Ponceau S",
    icon="🟥",
    group="Western blots",
    description="Normalise to total protein: a photo of the membrane stained with Ponceau S "
    "before blocking. The most robust loading control.",
    slots=(
        _BLOT,
        ImageSlot(
            ImageRole.TOTAL_PROTEIN,
            "Ponceau stain photo",
            "A photo or scan of the same membrane after Ponceau S, before blocking. It doesn't "
            "need to be framed like the blot: you'll turn and crop it as you do the blot.",
            Framing.PHOTO,
            optional=True,
            called="Ponceau stain photo",
            # Ponceau S is red because it absorbs green light: the green channel shows it. The
            # channel with the most contrast is often red, where the blue ladder is all it shows.
            channel="1",
        ),
    ),
    loading=Loading.TOTAL_PROTEIN,
    guide={
        StepId.IMAGE: "Check the blot: the image whose bands are measured. The Ponceau photo "
        "is checked next, the same way; it is only used for loading.",
        StepId.CROP: "Drag a frame around the membrane on the blot. Then frame the same part "
        "of the membrane on the Ponceau photo: the two frames line it up.",
        StepId.PLACE: _LINE_UP_BY_HAND,
        StepId.PROTEINS: "Name the target's row (p-ERK, …). There's no housekeeping row to "
        "name: the Ponceau stain is the loading control.",
        StepId.NORMALISE: "Each lane's target is divided by that lane's whole Ponceau signal "
        "(relative to the average sample lane), then compared with a control lane.",
    },
    tips={
        StepId.IMAGE: "Measure the chemi image, not the Ponceau: the stain only says how much "
        "protein is in each lane.",
        StepId.PLACE: "The ladder is the easiest guide: it shows in both images. A coloured "
        "fringe along it shows which way the photo is off.",
        StepId.NORMALISE: "The chart shows each lane's Ponceau total. A lane far from the rest "
        "was loaded unevenly, which is exactly what this corrects.",
    },
    start_tips=(
        ("Photograph the Ponceau before blocking", "Rinse until the background is pale pink, "
         "then a phone photo or a scan is enough. Keep the whole membrane in the picture."),
        ("Mark the membrane", "A cut corner or a pencil dot gives you a point to click in "
         "both images."),
        ("Stay in the linear range", "Ponceau is linear over a wide range; the chemi signal "
         "isn't. Use the shortest exposure that shows every band."),
    ),
    outputs="Target ÷ Ponceau, fold change",
)  # fmt: skip

WESTERN_STAIN_FREE = Assay(
    id="western_stain_free",
    name="Western · stain-free",
    icon="✨",
    group="Western blots",
    description="Total protein imaged on the imager without moving the membrane: stain-free "
    "gels, Revert 700, No-Stain. It lines itself up.",
    slots=(
        _BLOT,
        ImageSlot(
            ImageRole.TOTAL_PROTEIN,
            "Total-protein image",
            "The stain-free or total-protein image from the same imager session, with the "
            "membrane where it was. It lines itself up with the blot.",
            Framing.SAME,
            optional=True,
        ),
    ),
    loading=Loading.TOTAL_PROTEIN,
    guide={
        StepId.PLACE: "The total-protein image was taken without moving the membrane, so it "
        "lined itself up. Blend it on the blot to check; nudge it a pixel if it's off.",
        StepId.PROTEINS: "Name the target's row. There's no housekeeping row to name: the "
        "total-protein image is the loading control.",
        StepId.NORMALISE: "Each lane's target is divided by that lane's total protein "
        "(relative to the average sample lane), then compared with a control lane.",
    },
    tips={
        StepId.IMAGE: "If the imager saved both channels in one file, pick the target's channel "
        "here and add the file again as the total-protein image.",
    },
    start_tips=(
        ("Image total protein first", "Activate and image the stain-free signal before "
         "blocking, then the target, without moving the membrane."),
        ("Same imager, same framing", "Then the two images line up by themselves."),
    ),
    outputs="Target ÷ total protein, fold change",
)  # fmt: skip

WESTERN_HOUSEKEEPING = Assay(
    id="western_housekeeping",
    name="Western · housekeeping protein",
    icon="🎯",
    group="Western blots",
    description="Normalise to a loading-control band on the same blot: GAPDH, β-actin, "
    "α-tubulin, vinculin.",
    slots=(_BLOT,),
    loading=Loading.HOUSEKEEPING,
    skips=frozenset({StepId.PLACE}),
    guide={
        StepId.PROTEINS: "Bands at the same height across lanes form a row. Name each row, and "
        "mark the housekeeping protein (GAPDH, β-actin, …) as the loading control.",
        StepId.NORMALISE: "Each lane's target is divided by the housekeeping band in the same "
        "lane, then compared with a control lane.",
    },
    tips={
        StepId.BANDS: "Housekeeping proteins are abundant and saturate first. A red band "
        "can't be measured: shorten the exposure.",
        StepId.NORMALISE: "Check the housekeeping protein doesn't change with your treatment: "
        "if it does, a total-protein stain is the safer control.",
    },
    start_tips=(
        ("Keep both in range", "The housekeeping band is usually far stronger than the target. "
         "Pick an exposure where neither is burnt out."),
        ("Strip or cut, then re-probe", "If the target and the control are on separate images, "
         "use Western · Ponceau S or stain-free instead."),
    ),
    outputs="Target ÷ housekeeping, fold change",
)  # fmt: skip

PROTEIN_GEL = Assay(
    id="protein_gel",
    name="Protein gel",
    icon="🟦",
    group="Gels",
    description="A Coomassie or silver-stained SDS-PAGE gel: band amounts, purity, sizes "
    "against the ladder. No loading correction.",
    slots=(
        ImageSlot(
            ImageRole.SIGNAL,
            "Gel",
            "A scan or imager picture of the stained gel. A white-light scan works; keep the "
            "background even.",
        ),
    ),
    loading=Loading.NONE,
    skips=frozenset({StepId.PLACE}),
    guide={
        StepId.NORMALISE: "Gels are usually compared as they are: each band is set against the "
        "control lane, with no loading correction.",
    },
    tips={
        StepId.BACKGROUND: "Coomassie backgrounds are uneven: check the dashed line hugs the "
        "baseline between bands.",
    },
    start_tips=(
        ("Destain evenly", "An even background matters more than a dark band."),
        ("Coomassie is linear; silver isn't", "Silver stain saturates early: compare amounts "
         "only between similar bands."),
    ),
    outputs="Band amounts, fold change",
)  # fmt: skip


def _coming(key: str, name: str, icon: str, group: str, description: str, phase: str) -> Assay:
    return Assay(key, name, icon, group, description, (_BLOT,), Loading.NONE, coming=phase)


COMING = (
    _coming("western_multiplex", "Western · fluorescent multiplex", "🌈", "Western blots",
            "Target and loading control in two fluorescence channels of one image.", "Phase 9.2"),
    _coming("nucleic_acid_gel", "DNA / RNA gel", "🧬", "Gels",
            "Sizes in bp or nt, mass-ladder amounts, the 28S:18S ratio.", "Phase 9.3"),
    _coming("dot_blot", "Dot / slot blot", "⠿", "Other",
            "Spots on a grid instead of lanes, with a grid plan.", "Phase 9.4"),
    _coming("emsa", "EMSA", "⇅", "Other",
            "Bound ÷ (bound + free) per lane.", "Phase 9.5"),
    _coming("zymography", "Zymography", "◌", "Other",
            "Clear bands on a dark gel: enzyme activity.", "Phase 9.5"),
)  # fmt: skip

ASSAYS: tuple[Assay, ...] = (WESTERN_PONCEAU, WESTERN_STAIN_FREE, WESTERN_HOUSEKEEPING, PROTEIN_GEL)
BY_ID = {a.id: a for a in (*ASSAYS, *COMING)}
DEFAULT = WESTERN_PONCEAU


def get(assay_id: str) -> Assay:
    """The assay `assay_id`, or the default for an unknown or not-yet-available one."""
    assay = BY_ID.get(assay_id)
    return assay if assay is not None and not assay.coming else DEFAULT


def assay_of(m: Membrane) -> Assay:
    """The membrane's assay, or one guessed from its images for a workflow saved before assays."""
    if m.assay:
        return get(m.assay)
    stains = [e for e in m.images if e.role == ImageRole.TOTAL_PROTEIN]
    if not stains:
        return WESTERN_HOUSEKEEPING
    placement = stains[0].placement
    return WESTERN_PONCEAU if placement is None or placement.pairs else WESTERN_STAIN_FREE


def by_group(assays: tuple[Assay, ...] = (*ASSAYS, *COMING)) -> list[tuple[str, list[Assay]]]:
    groups: dict[str, list[Assay]] = {}
    for a in assays:
        groups.setdefault(a.group, []).append(a)
    return list(groups.items())
