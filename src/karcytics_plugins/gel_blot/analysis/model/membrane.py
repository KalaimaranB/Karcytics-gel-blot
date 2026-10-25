"""The membrane: everything the user has decided about one blot, as one immutable value.

A :class:`Membrane` is what the session snapshots for undo and saves in the
workflow. It holds decisions only (paths, orientation, lanes, bands, the
loading plan, targets, stage choices); pixels and every number derived
from them are recomputed from it, so a membrane is small and two equal
membranes always give equal results.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from .bands import Band, Target
from .geometry import LaneGeometry
from .image import ImageEntry, ImageRole
from .plan import LoadingPlan


@dataclass(frozen=True)
class StageChoice:
    """Which method a stage family uses, and the parameters the user set for it."""

    method: str
    params: tuple[tuple[str, Any], ...] = ()

    @classmethod
    def of(cls, method: str, params: dict[str, Any] | None = None) -> StageChoice:
        return cls(method, tuple(sorted((params or {}).items())))

    @property
    def values(self) -> dict[str, Any]:
        return dict(self.params)


@dataclass(frozen=True)
class Normalization:
    """How results are normalised: by a loading-control target, relative to a control lane."""

    loading_target: str = ""
    control_lane: int | None = None


@dataclass(frozen=True)
class Membrane:
    """One blot: its images, lanes, bands, plan, targets and stage choices."""

    images: tuple[ImageEntry, ...] = ()
    active: int = 0
    lanes: LaneGeometry = field(default_factory=LaneGeometry)
    bands: tuple[Band, ...] = ()
    plan: LoadingPlan = field(default_factory=LoadingPlan)
    targets: tuple[Target, ...] = ()
    choices: tuple[tuple[str, StageChoice], ...] = ()
    normalization: Normalization = field(default_factory=Normalization)
    assay: str = ""  # what is being measured (``analysis.assays``); "" for a workflow from before

    @property
    def image(self) -> ImageEntry | None:
        """The image being measured."""
        return self.images[self.active] if 0 <= self.active < len(self.images) else None

    def choice(self, family: str) -> StageChoice | None:
        return dict(self.choices).get(family)

    def with_choice(self, family: str, choice: StageChoice) -> Membrane:
        choices = dict(self.choices)
        choices[family] = choice
        return replace(self, choices=tuple(sorted(choices.items())))

    def with_image(self, entry: ImageEntry) -> Membrane:
        """`entry` in place of the active image."""
        images = list(self.images)
        images[self.active] = entry
        return replace(self, images=tuple(images))

    def with_entry(self, index: int, entry: ImageEntry) -> Membrane:
        """`entry` in place of image `index`."""
        images = list(self.images)
        images[index] = entry
        return replace(self, images=tuple(images))

    def others(self) -> list[int]:
        """The indices of every image except the measured one."""
        return [i for i in range(len(self.images)) if i != self.active]

    def placed(self, role: ImageRole) -> list[int]:
        """The other images of `role` that have been lined up with the measured one."""
        return [
            i for i in self.others() if self.images[i].role == role and self.images[i].placement
        ]

    def lane_plan(self) -> LoadingPlan:
        """The loading plan with a row for every lane found (new lanes are blank samples)."""
        return self.plan.covering(len(self.lanes))

    def lane_bands(self, lane: int) -> list[Band]:
        return sorted((b for b in self.bands if b.lane == lane), key=lambda b: b.position)

    # ── Persistence ──────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        return {
            "images": [i.to_dict() for i in self.images],
            "active": self.active,
            "lanes": self.lanes.to_dict(),
            "bands": [b.to_dict() for b in self.bands],
            "plan": self.plan.to_dict(),
            "targets": [t.to_dict() for t in self.targets],
            "choices": {
                family: {"method": c.method, "params": c.values} for family, c in self.choices
            },
            "normalization": {
                "loading_target": self.normalization.loading_target,
                "control_lane": self.normalization.control_lane,
            },
            "assay": self.assay,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Membrane:
        norm = data.get("normalization", {})
        return cls(
            images=tuple(ImageEntry.from_dict(i) for i in data.get("images", [])),
            active=int(data.get("active", 0)),
            lanes=LaneGeometry.from_dict(data.get("lanes", {})),
            bands=tuple(Band.from_dict(b) for b in data.get("bands", [])),
            plan=LoadingPlan.from_dict(data.get("plan", {})),
            targets=tuple(Target.from_dict(t) for t in data.get("targets", [])),
            choices=tuple(
                sorted(
                    (f, StageChoice.of(c["method"], c.get("params", {})))
                    for f, c in data.get("choices", {}).items()
                )
            ),
            normalization=Normalization(
                str(norm.get("loading_target", "")), norm.get("control_lane")
            ),
            assay=str(data.get("assay", "")),
        )
