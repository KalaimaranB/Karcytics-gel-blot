"""Which exposure to measure each target on: the longest one that doesn't saturate it.

A chemiluminescent blot is often imaged several times. A strong target
saturates the long exposures, where a faint one (or the loading control) is
only clear; so each target is best read on the longest exposure whose bands
for it don't clip, and a target can be measured on a different exposure from
the loading control. ``advise`` looks at every signal image of the membrane
that is lined up and has an exposure time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .model.bands import Target
from .model.image import ImageRole
from .model.plan import LaneKind

if TYPE_CHECKING:
    from .session import BlotSession


@dataclass(frozen=True)
class Advice:
    target: str
    current: int  # the image it is measured on now
    best: int  # the image to measure it on
    saturated_now: bool  # its bands clip where it is measured now

    @property
    def needed(self) -> bool:
        return self.best != self.current


def _exposures(session: BlotSession) -> list[int]:
    """Signal images that are lined up and have an exposure time, shortest first."""
    m = session.membrane
    usable = [
        i
        for i, e in enumerate(m.images)
        if e.role == ImageRole.SIGNAL
        and e.exposure_s
        and (i == m.active or e.placement is not None)
    ]
    return sorted(usable, key=lambda i: m.images[i].exposure_s or 0.0)


def _clips(session: BlotSession, target: Target, index: int) -> bool:
    """Whether any sample band of `target` has saturated pixels on image `index`."""
    m = session.membrane
    traces = session.derive.traces_on(m, m.images[index].key)
    skip = set(m.plan.indices(LaneKind.LADDER))
    for band in m.bands:
        if band.lane in skip or band.lane >= len(traces) or not target.holds(band):
            continue
        trace = traces[band.lane]
        if trace.saturated[max(0, band.top - trace.top) : max(0, band.bottom - trace.top)].any():
            return True
    return False


def advise(session: BlotSession) -> list[Advice]:
    """For each named target, the exposure to measure it on (only with two or more exposures)."""
    m = session.membrane
    exposures = _exposures(session)
    if len(exposures) < 2:  # noqa: PLR2004 - nothing to choose between
        return []
    keys = {m.images[i].key: i for i in exposures}
    out = []
    for target in m.targets:
        current = keys.get(target.on, m.active) if target.on else m.active
        clipped = {i: _clips(session, target, i) for i in exposures}
        clear = [i for i in exposures if not clipped[i]]
        best = clear[-1] if clear else exposures[0]
        out.append(Advice(target.name, current, best, clipped.get(current, False)))
    return out
