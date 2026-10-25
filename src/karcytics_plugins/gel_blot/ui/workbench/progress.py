"""Where the user is: which steps they confirmed, and what each stage's card says about it.

A step is *done* once the user pressed Continue on it and its checklist
has nothing open; it *needs you* if something is open and the user has
been past it. Confirmed steps are saved with the workflow.
"""

from __future__ import annotations

import numpy as np

from ...analysis.export import metric_of
from ...analysis.groups import group_summary
from ...analysis.session import BlotSession
from ...analysis.steps import STEPS, Step, StepId, checklist, needs_attention


class StepState:
    DONE = "done"
    WARN = "warn"
    TODO = ""


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


class Progress:
    def __init__(self, session: BlotSession) -> None:
        self.session = session
        self.done: set[StepId] = set()

    def restore(self, saved: list[str]) -> None:
        known = {s.value for s in StepId}
        self.done = {StepId(s) for s in saved if s in known}

    def states(self, current: Step) -> dict[StepId, str]:
        states = {}
        for step in STEPS:
            attention = needs_attention(checklist(self.session, step.id))
            seen = step.id in self.done or step.index < current.index
            if attention and seen:
                states[step.id] = StepState.WARN
            elif step.id in self.done and not attention:
                states[step.id] = StepState.DONE
            else:
                states[step.id] = StepState.TODO
        return states

    def first_open(self, current: Step, steps: list[Step] | tuple[Step, ...] = STEPS) -> Step:
        """The first of `steps` that isn't done (the first one if all are)."""
        states = self.states(current)
        return next((s for s in steps if states[s.id] != StepState.DONE), steps[0])

    def bars(self) -> dict[int, float]:
        """The first named protein's value in each lane, for the Results thumbnail."""
        results = self.session.results().frame
        targets = [t.name for t in self.session.membrane.targets if t.named]
        if results.empty or not targets:
            return {}
        metric = metric_of(results)
        rows = results[results["target"] == targets[0]]
        return {int(r.lane): float(getattr(r, metric)) for r in rows.itertuples()}

    def status(self, group: int) -> tuple[str, bool]:
        """A stage's one-line status for its card, and whether it needs the user."""
        m = self.session.membrane
        if group == 0:
            entry = m.image
            if entry is None:
                return "", False
            angle = entry.orientation.angle
            parts = [f"Turned {angle:+.1f}°" if angle else "Level"]
            if entry.crop:
                parts.append("cropped")
            return self._stain_status(" · ".join(parts))
        if group == 1:
            return (plural(len(m.lanes), "lane"), False) if len(m.lanes) else ("No lanes", True)
        if group == 2:
            unnamed = [r for r in self.session.band_table().rows if not r.named]
            if unnamed:
                return f"{plural(len(unnamed), 'row')} to name", True
            return plural(len([t for t in m.targets if t.named]), "protein"), False
        return self._results_status()

    def _stain_status(self, status: str) -> tuple[str, bool]:
        """`status` with the assay's stain image's state (it needs the user until lined up)."""
        m, assay = self.session.membrane, self.session.assay
        stain = assay.stain
        if stain is None or StepId.PLACE in assay.skips:
            return status, False
        word = stain.name.split()[0]
        stains = [m.images[i] for i in m.others() if m.images[i].role == stain.role]
        if not stains:
            return f"{status} · no {word}", False
        if stains[0].placement is None:
            return f"{word} to line up", True
        return f"{status} · {word} ✓", False

    def _results_status(self) -> tuple[str, bool]:
        m = self.session.membrane
        if not self.session.loading_label():
            return "Not normalised", True
        results = self.session.results().frame
        loading = (
            m.normalization.loading_target
            if self.session.method("normalize")[0].needs_target
            else ""
        )
        named = [t.name for t in m.targets if t.named and t.name != loading]
        if named:
            summary = group_summary(results, m.plan, named[0], metric_of(results))
            if len(summary) >= 2 and np.isfinite(summary["ratio"].iloc[-1]):
                return f"{named[0]} {summary['ratio'].iloc[-1]:.2g}×", False
        return "Normalised", False
