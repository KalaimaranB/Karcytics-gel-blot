"""BlotSession: the one owner of a membrane, its undo history and everything derived from it.

Views never change the membrane themselves; they call a command
(``session.lanes.split(x)``, ``session.bands.add(lane, y)``,
``session.set_choice(...)``). Each command is one undo step, and re-runs
the automatic detections that depend on what it changed, following the
stage order: an image change finds lanes and bands again, a lane edit
finds bands again, and the user's own bands are kept. Every number is
derived from the membrane on demand (see ``derive``), so undo, redo and
loading need no bookkeeping.

No Qt here: the panel listens with ``add_listener`` and runs slow
commands in a task.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.history import UndoHistory

from .. import citations  # noqa: F401  (registers the citations the stages name)
from .commands import BandCommands, ImageCommands, LaneCommands
from .derive import REGISTRIES, Derivations, ImageLoader, method_of
from .model.image import BlotImage, ImageEntry, Measured, auto_orientation
from .model.membrane import Membrane, Normalization, StageChoice
from .model.plan import LaneKind, LoadingPlan
from .pipeline import FAMILY_STAGE, Stage
from .qc import Issue, QCContext, Severity, run_checks
from .quantify import BandTable, LaneTrace
from .results import ResultTable

Listener = Callable[[set[Stage]], None]


class BlotSession:
    def __init__(self, loader: ImageLoader = BlotImage.from_file) -> None:
        self._membrane = Membrane()
        self._derive = Derivations(loader)
        self.history: UndoHistory[Membrane] = UndoHistory()
        self.history.reset(self._membrane)
        self._listeners: list[Listener] = []
        self._memos: dict[str, tuple[Membrane, Any]] = {}
        self.images = ImageCommands(self)
        self.lanes = LaneCommands(self)
        self.bands = BandCommands(self)

    # ── State, listeners and undo ────────────────────────────────────────

    @property
    def membrane(self) -> Membrane:
        return self._membrane

    @property
    def derive(self) -> Derivations:
        return self._derive

    def add_listener(self, listener: Listener) -> None:
        """Call `listener(changed_stages)` after every change to the membrane."""
        self._listeners.append(listener)

    def _show(self, membrane: Membrane) -> None:
        changed = _changed_stages(self._membrane, membrane)
        self._membrane = membrane
        for listener in list(self._listeners):
            listener(changed)

    def commit(self, label: str, membrane: Membrane) -> bool:
        """Make `membrane` current as the undo step `label`. False if nothing changed."""
        if not self.history.record(label, membrane):
            return False
        self._show(membrane)
        return True

    def undo(self) -> bool:
        snapshot = self.history.undo()
        if snapshot is not None:
            self._show(snapshot)
        return snapshot is not None

    def redo(self) -> bool:
        snapshot = self.history.redo()
        if snapshot is not None:
            self._show(snapshot)
        return snapshot is not None

    def restore(self, snapshot: Membrane) -> None:
        """Show `snapshot` without touching the history (for an undo driven from outside)."""
        self._show(snapshot)

    def open_image(
        self,
        path: str | Path,
        plan: LoadingPlan | None = None,
        choices: dict[str, tuple[str, dict[str, Any]]] | None = None,
    ) -> None:
        """Start a new membrane from `path`: orient it, find lanes and bands. Clears undo.

        `plan` is the loading plan to start with; `choices` the user's
        preferred method and parameters per family (their saved defaults).
        """
        path = str(path)
        self._derive.clear()
        entry = ImageEntry(path=path)
        image = self._derive.image(Membrane(images=(entry,)))
        assert image is not None  # the membrane has an image
        entry = replace(entry, orientation=auto_orientation(image, entry))
        start = Membrane(images=(entry,), plan=plan or LoadingPlan())
        for family, (method, params) in (choices or {}).items():
            if family in REGISTRIES:
                registry = REGISTRIES[family]
                start = start.with_choice(
                    family, StageChoice.of(registry.get(method).id, registry.params(method, params))
                )
        m = self._derive.after_change(start, Stage.IMAGES)
        self.history.reset(m, clean=False)
        self._show(m)

    def load(self, membrane: Membrane) -> None:
        """Show a saved membrane as it was. Clears undo and marks it saved."""
        self._derive.clear()
        self.history.reset(membrane)
        self._show(membrane)

    # ── Whole-membrane commands ──────────────────────────────────────────

    def set_plan(self, plan: LoadingPlan, label: str = "Edit loading plan") -> bool:
        return self.commit(label, replace(self._membrane, plan=plan))

    def set_choice(self, family: str, method: str, params: dict[str, Any] | None = None) -> bool:
        """Use `method` with `params` for `family`, and find again what depends on it."""
        registry = REGISTRIES[family]
        choice = StageChoice.of(registry.get(method).id, registry.params(method, params))
        m = self._membrane.with_choice(family, choice)
        if family == "lanes":
            m = self._derive.after_change(m, Stage.IMAGES)
        elif family in ("background", "bands"):
            m = self._derive.with_bands_found(m)
        return self.commit(f"Change {family} method", m)

    def set_normalization(self, normalization: Normalization) -> bool:
        return self.commit(
            "Change normalisation", replace(self._membrane, normalization=normalization)
        )

    def apply_fix(self, fix: str) -> bool:
        """Run the command an issue or checklist item offers as its fix.

        A fix is a command id, or ``loading:<target>`` / ``control:<lane>``
        to choose the loading control or the control lane.
        """
        kind, _, value = fix.partition(":")
        norm = self._membrane.normalization
        if kind == "loading" and value:
            return self.set_normalization(replace(norm, loading_target=value))
        if kind == "control" and value.isdigit():
            return self.set_normalization(replace(norm, control_lane=int(value)))
        fixes: dict[str, Callable[[], bool]] = {
            "find_lanes": self.lanes.find,
            "find_bands": self.bands.find,
            "auto_orient": self.images.auto_orient,
        }
        return fixes[fix]() if fix in fixes else False

    # ── Reading ──────────────────────────────────────────────────────────

    def method(self, family: str) -> tuple[Any, dict[str, Any]]:
        """The method `family` uses and its parameters (defaults plus the user's)."""
        return method_of(self._membrane, family)

    def methods_steps(self) -> list[MethodStep]:
        """What was done, for the methods paragraph, in pipeline order."""
        return [method.describe(params) for method, params in map(self.method, REGISTRIES)]

    def blot_image(self) -> BlotImage | None:
        return self._derive.image(self._membrane)

    def measured(self) -> Measured | None:
        return self._derive.measured(self._membrane)

    def traces(self) -> list[LaneTrace]:
        return self._derive.traces(self._membrane)

    def _memo(self, name: str, build: Callable[[], Any]) -> Any:
        """`build()`, remembered for as long as the membrane is the same object."""
        cached = self._memos.get(name)
        if cached is not None and cached[0] is self._membrane:
            return cached[1]
        value = build()
        self._memos[name] = (self._membrane, value)
        return value

    def band_table(self) -> BandTable:
        def build() -> BandTable:
            integrator, params = self.method("integrate")
            m = self._membrane
            ladders = frozenset(m.plan.indices(LaneKind.LADDER))
            return BandTable.build(m.bands, m.targets, self.traces(), integrator, params, ladders)

        return cast(BandTable, self._memo("bands", build))

    def results(self) -> ResultTable:
        def build() -> ResultTable:
            normalizer, params = self.method("normalize")
            m = self._membrane
            return ResultTable.build(self.band_table(), m.plan, m.normalization, normalizer, params)

        return cast(ResultTable, self._memo("results", build))

    def qc_context(self) -> QCContext:
        has_image = self._membrane.image is not None
        return QCContext(
            membrane=self._membrane,
            image=self.blot_image() if has_image else None,
            bands=self.band_table() if has_image else None,
            normalizer_id=self.method("normalize")[0].id,
        )

    def issues(self) -> list[Issue]:
        return cast(list[Issue], self._memo("issues", lambda: run_checks(self.qc_context())))

    def stage_state(self, stage: Stage) -> tuple[Severity | None, list[str], bool]:
        """(worst issue, its messages, whether the stage has its output) for the stage rail."""
        issues = [i for i in self.issues() if i.stage == stage]
        worst = max((i.severity for i in issues), default=None)
        m = self._membrane
        done = {
            Stage.IMAGES: m.image is not None,
            Stage.LANES: bool(m.lanes.lanes),
            Stage.BANDS: bool(m.bands),
            Stage.NORMALIZE: bool(m.normalization.loading_target),
            Stage.COMPARE: False,
        }[stage]
        return worst, [i.message for i in issues], done


def _changed_stages(old: Membrane, new: Membrane) -> set[Stage]:
    if old.images != new.images or old.active != new.active:
        return Stage.IMAGES.and_after()
    changed: set[Stage] = set()
    if old.lanes != new.lanes or old.plan != new.plan:
        changed |= Stage.LANES.and_after()
    if old.bands != new.bands or old.targets != new.targets:
        changed |= Stage.BANDS.and_after()
    if old.normalization != new.normalization:
        changed |= Stage.NORMALIZE.and_after()
    for family, _ in set(old.choices) ^ set(new.choices):
        changed |= FAMILY_STAGE[family].and_after()
    return changed
