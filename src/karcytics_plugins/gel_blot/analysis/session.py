"""BlotSession: the one owner of a membrane, its undo history and everything derived from it.

Views never change the membrane themselves; they call a command
(``session.lanes.split(x)``, ``session.bands.add(lane, y)``,
``session.set_choice(...)``). Each command is one undo step, and re-runs
the automatic detections that depend on what it changed, following the
stage order: an image change finds lanes and bands again, a lane edit
finds bands again, and the user's own bands are kept. Every number is
derived from the membrane on demand (see ``derive``), so undo, redo and
loading need no bookkeeping.

No Qt here: the panel listens with ``add_listener``. The slow work can run
in a worker thread: ``Opening.prepare`` reads a file and finds its lanes and
bands for ``open_image`` to show, and with ``specks.in_background`` the dust
in the lanes is looked for through ``specks.job()`` rather than inside the
quality checks.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from karcytics_sdk.plugin.citations import MethodStep
from karcytics_sdk.plugin.history import UndoHistory

from .. import citations  # noqa: F401  (registers the citations the stages name)
from . import assays
from .assays import Assay
from .commands import BandCommands, LaneCommands, MembraneImages
from .derive import REGISTRIES, Derivations, ImageLoader, SpeckJob, method_of
from .exposure_advice import advise
from .model.exposure import exposure_seconds
from .model.geometry import Rect
from .model.image import BlotImage, ImageEntry, ImageRole, Measured, detect_dark_bands
from .model.membrane import Membrane, Normalization, StageChoice
from .model.placement import framing
from .model.plan import LaneKind, LoadingPlan
from .pipeline import FAMILY_STAGE, Stage
from .qc import Issue, QCContext, run_checks
from .quantify import BandTable, LaneTotals, LaneTrace
from .results import ResultTable

Listener = Callable[[set[Stage]], None]


@dataclass(frozen=True)
class Opening:
    """A blot read from a file, with its lanes and bands found, not yet shown.

    Made without touching any session, so it is safe in a worker thread while
    the session goes on showing the blot that is open; ``open_image`` shows it.
    """

    membrane: Membrane
    derive: Derivations

    @classmethod
    def prepare(
        cls,
        loader: ImageLoader,
        path: str | Path,
        plan: LoadingPlan | None = None,
        choices: dict[str, tuple[str, dict[str, Any]]] | None = None,
        assay: Assay | None = None,
    ) -> Opening:
        """Read `path` with `loader` and find its lanes and bands (see ``open_image``)."""
        path = str(path)
        derive = Derivations(loader)
        entry = ImageEntry(path=path, exposure_s=exposure_seconds(path))
        image = derive.image(Membrane(images=(entry,)))
        assert image is not None  # the membrane has an image
        entries = channel_entries(image, entry) if image.separate_channels else [entry]
        for i, e in enumerate(entries):
            dark = detect_dark_bands(image, e)
            entries[i] = replace(e, orientation=replace(e.orientation, dark_bands=dark))
        start = Membrane(images=tuple(entries), plan=plan or LoadingPlan())
        choices = dict(choices or {})
        if assay is not None:
            start = replace(start, assay=assay.id)
            choices["normalize"] = (assay.loading.value, {})
        for family, (method, params) in choices.items():
            if family in REGISTRIES:
                registry = REGISTRIES[family]
                start = start.with_choice(
                    family, StageChoice.of(registry.get(method).id, registry.params(method, params))
                )
        return cls(derive.after_change(start, Stage.IMAGES), derive)


class Specks:
    """Dust and stray spots inside the lanes of the measured image, not yet excluded (4.8).

    Headless, they are looked for when first asked for. The workbench sets
    `in_background`: the quality checks then see only the specks already
    found, and it runs `job()` in a worker thread and hands the result to
    `keep`, so a full-size scan never stalls the window.
    """

    def __init__(self, session: BlotSession, forget_checks: Callable[[], None]) -> None:
        self._session, self._forget_checks = session, forget_checks
        self.in_background = False

    def found(self) -> list[Rect]:
        """The specks, looked for now if they aren't known yet."""
        return self._session.derive.specks(self._session.membrane)

    def counted(self, m: Membrane, derive: Derivations) -> int:
        """How many there are in `m`; with `in_background`, of those already found."""
        found = derive.known_specks(m) if self.in_background else derive.specks(m)
        return len(found or ())

    def job(self) -> SpeckJob | None:
        """What looking for them still needs (None once they are known)."""
        return self._session.derive.speck_job(self._session.membrane)

    def keep(self, job: SpeckJob, found: list[Rect]) -> None:
        """Remember what `job` found; the quality checks see it from now on."""
        self._session.derive.keep_specks(job, found)
        self._forget_checks()


class BlotSession:
    def __init__(self, loader: ImageLoader = BlotImage.from_file) -> None:
        self.loader = loader
        self._membrane = Membrane()
        self._derive = Derivations(loader)
        self.history: UndoHistory[Membrane] = UndoHistory()
        self.history.reset(self._membrane)
        self._listeners: list[Listener] = []
        self._memos: dict[str, tuple[Membrane, Any]] = {}

        def forget_checks() -> None:
            for name in ("qc", "issues"):
                self._memos.pop(name, None)

        self.specks = Specks(self, forget_checks)
        self.other_images = MembraneImages(self)
        self.images = self.other_images.prepare(None)  # the blot's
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
        source: str | Path | Opening,
        plan: LoadingPlan | None = None,
        choices: dict[str, tuple[str, dict[str, Any]]] | None = None,
        assay: Assay | None = None,
    ) -> None:
        """Start a new membrane from the file `source`: find lanes and bands. Clears undo.

        Only which way its bands run is read here; the tilt is found when
        Straighten opens, so Check image shows the image as the imager saved it.

        `plan` is the loading plan to start with; `choices` the user's
        preferred method and parameters per family (their saved defaults);
        `assay` what is measured, which also picks the normalisation (none:
        guessed from the images, normalised the default way).

        `source` may instead be an `Opening` prepared in a worker thread
        (``Opening.prepare``), which has done all of that already.
        """
        opening = (
            source
            if isinstance(source, Opening)
            else Opening.prepare(self.loader, source, plan, choices, assay)
        )
        self._derive = opening.derive
        self._memos.clear()
        self.history.reset(opening.membrane, clean=False)
        self._show(opening.membrane)

    def load(self, membrane: Membrane) -> None:
        """Show a saved membrane as it was. Clears undo and marks it saved."""
        self._derive.clear()
        self.history.reset(membrane)
        self._show(membrane)

    # ── Whole-membrane commands ──────────────────────────────────────────

    def set_plan(self, plan: LoadingPlan, label: str = "Edit loading plan") -> bool:
        """Use `plan`; a lane that became (or stopped being) a ladder has its bands found again,
        since sample lanes share band rows and a ladder's marks are its own.
        """
        before = self._membrane
        m = replace(before, plan=plan)
        if m.lane_plan().indices(LaneKind.LADDER) != before.lane_plan().indices(LaneKind.LADDER):
            m = self._derive.with_bands_found(m)
        return self.commit(label, m)

    def set_assay(self, assay: Assay) -> bool:
        """Measure the membrane as `assay`, normalised its way."""
        m = replace(self._membrane, assay=assay.id)
        if self.method("normalize")[0].id != assay.loading.value:
            m = m.with_choice("normalize", StageChoice.of(assay.loading.value))
        return self.commit(f"Measure as {assay.name}", m)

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

    def normalise_by(self, method: str, target: str = "") -> bool:
        """Normalise with `method`: ``loading_target`` (the row `target` in each lane, a
        loading control) or ``total_protein`` (the lined-up total-protein image's whole lanes).
        """
        m = self._membrane
        choice = m.choice("normalize")
        if choice is None or choice.method != method:
            m = m.with_choice("normalize", StageChoice.of(method))
        if target:
            m = replace(m, normalization=replace(m.normalization, loading_target=target))
        return self.commit("Change normalisation", m)

    def apply_fix(self, fix: str) -> bool:
        """Run the command an issue or checklist item offers as its fix.

        A fix is a command id, or ``loading:<target>`` / ``control:<lane>``
        to choose the loading control or the control lane.
        """
        kind, _, value = fix.partition(":")
        norm = self._membrane.normalization
        if kind == "loading" and value:
            return self.normalise_by("loading_target", value)
        if kind == "control" and value.isdigit():
            return self.set_normalization(replace(norm, control_lane=int(value)))
        if kind == "measure_on":
            name, _, index = value.rpartition(":")
            return index.isdigit() and self.bands.measure_on(name, int(index))
        fixes: dict[str, Callable[[], bool]] = {
            "find_lanes": self.lanes.find,
            "find_bands": self.bands.find,
            "auto_orient": self.images.auto_orient,
            "total_protein": lambda: self.normalise_by("total_protein"),
            "fit_peaks": lambda: self.set_choice("integrate", "peak_fit"),
            "exclude_specks": lambda: self.images.exclude_all(self.specks.found()),
        }
        return fixes[fix]() if fix in fixes else False

    # ── Reading ──────────────────────────────────────────────────────────

    @property
    def assay(self) -> Assay:
        return assays.assay_of(self._membrane)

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
            on = {t.on: self._derive.traces_on(m, t.on) for t in m.targets if t.on}
            return BandTable.build(
                m.bands, m.targets, self.traces(), integrator, params, ladders, traces_on=on
            )

        return cast(BandTable, self._memo("bands", build))

    def lane_totals(self) -> LaneTotals | None:
        """Whole-lane totals on the lined-up total-protein image, if there is one."""
        return self._derive.lane_totals(self._membrane)

    def results(self) -> ResultTable:
        def build() -> ResultTable:
            normalizer, params = self.method("normalize")
            m = self._membrane
            totals = self.lane_totals() if normalizer.id == "total_protein" else None
            return ResultTable.build(
                self.band_table(), m.plan, m.normalization, normalizer, params, totals
            )

        return cast(ResultTable, self._memo("results", build))

    def loading_label(self) -> str:
        """What results are normalised by, in words ("" while they are raw)."""
        normalizer, _ = self.method("normalize")
        if normalizer.id == "total_protein":
            totals = self.lane_totals()
            if totals is None:
                return ""
            return f"total protein ({self._membrane.images[totals.image].title})"
        if normalizer.needs_target:
            return self._membrane.normalization.loading_target
        return ""

    def qc_context(self) -> QCContext:
        """What the quality checks read, made once per membrane; its specks and exposure
        advice are worked out only when a check asks for them.
        """

        def build() -> QCContext:
            m, derive = self._membrane, self._derive
            if m.image is None:
                return QCContext(
                    m, None, None, self.method("normalize")[0].id,
                    integrator_id=self.method("integrate")[0].id,
                )  # fmt: skip

            return QCContext(
                membrane=m,
                image=self.blot_image(),
                bands=self.band_table(),
                normalizer_id=self.method("normalize")[0].id,
                totals=self.lane_totals(),
                integrator_id=self.method("integrate")[0].id,
                count_specks=lambda: self.specks.counted(m, derive),
                find_advice=lambda: tuple(advise(m, derive)),
            )

        return cast(QCContext, self._memo("qc", build))

    def issues(self) -> list[Issue]:
        return cast(list[Issue], self._memo("issues", lambda: run_checks(self.qc_context())))


def channel_entries(image: BlotImage, entry: ImageEntry) -> list[ImageEntry]:
    """One entry per detector channel of a multichannel file (4.6): the first is measured, the
    others are images of the same membrane, lined up already (same pixels, same framing).
    """
    stem = Path(entry.path).stem
    count = int(image.raw.shape[2])
    out = []
    for c in range(count):
        named = replace(entry, channel=str(c), name=f"{stem} · {image.channel_label(c)}")
        out.append(named if c == 0 else replace(named, role=ImageRole.SIGNAL, placement=framing()))
    return out


def specks(session: BlotSession) -> list[Rect]:
    """Dust and stray spots inside the lanes of the measured image, not yet excluded."""
    return session.specks.found()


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
