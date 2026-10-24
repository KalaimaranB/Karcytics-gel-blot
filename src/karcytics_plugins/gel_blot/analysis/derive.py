"""Everything computed from a membrane, cached by exactly the inputs it depends on.

A membrane holds decisions; ``Derivations`` turns one into pixels, lane
traces and automatic detections. Caches are keyed by the parts of the
membrane each result depends on, so undo, redo and loading never need
bookkeeping: an old membrane simply finds its old results again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from .model.bands import Band
from .model.geometry import Rect
from .model.image import BlotImage, Measured, measure
from .model.membrane import Membrane
from .pipeline import Stage
from .quantify import LaneTrace, trace_lanes
from .stages import BACKGROUNDS, BAND_FINDERS, INTEGRATORS, LANE_FINDERS, NORMALIZERS, Registry

#: Every method family, in pipeline order.
REGISTRIES: dict[str, Registry[Any]] = {
    "lanes": LANE_FINDERS,
    "background": BACKGROUNDS,
    "bands": BAND_FINDERS,
    "integrate": INTEGRATORS,
    "normalize": NORMALIZERS,
}

ImageLoader = Callable[[str], BlotImage]


def method_of(m: Membrane, family: str) -> tuple[Any, dict[str, Any]]:
    """The method `m` uses for `family` and its parameters (defaults plus the user's)."""
    choice = m.choice(family)
    registry = REGISTRIES[family]
    method = registry.get(choice.method if choice else None)
    return method, registry.params(method.id, choice.values if choice else None)


class Derivations:
    def __init__(self, loader: ImageLoader) -> None:
        self._loader = loader
        self._images: dict[str, BlotImage] = {}
        self._measured: dict[tuple[Any, ...], Measured] = {}
        self._traces: dict[tuple[Any, ...], list[LaneTrace]] = {}

    def clear(self) -> None:
        self._images.clear()
        self._measured.clear()
        self._traces.clear()

    def image(self, m: Membrane) -> BlotImage | None:
        entry = m.image
        if entry is None:
            return None
        if entry.path not in self._images:
            self._images[entry.path] = self._loader(entry.path)
        return self._images[entry.path]

    def measured(self, m: Membrane) -> Measured | None:
        entry, image = m.image, self.image(m)
        if entry is None or image is None:
            return None
        key = (entry.path, entry.channel, entry.orientation)
        if key not in self._measured:
            self._measured[key] = measure(image, entry)
        return self._measured[key]

    def traces(self, m: Membrane) -> list[LaneTrace]:
        measured, entry = self.measured(m), m.image
        if measured is None or entry is None:
            return []
        background, params = method_of(m, "background")
        key = (
            entry.path,
            entry.channel,
            entry.orientation,
            m.lanes,
            background.id,
            tuple(sorted(params.items())),
        )
        if key not in self._traces:
            self._traces[key] = trace_lanes(measured, m.lanes, background, params)
        return self._traces[key]

    # ── Automatic detection ──────────────────────────────────────────────

    def with_lanes_found(self, m: Membrane) -> Membrane:
        """`m` with lanes found again (as many as the plan has, when it has any)."""
        measured = self.measured(m)
        if measured is None or m.image is None:
            return m
        finder, params = method_of(m, "lanes")
        shape = measured.signal.shape
        roi = (m.image.crop or Rect.full(shape)).clipped(shape)
        count = len(m.plan) or int(params.get("count", 0)) or None
        return replace(m, lanes=finder.find(measured.signal, roi, count, params))

    def with_bands_found(self, m: Membrane) -> Membrane:
        """`m` with automatic bands found again; the user's own bands are kept."""
        kept = tuple(b for b in m.bands if b.manual and b.lane < len(m.lanes))
        finder, params = method_of(m, "bands")
        found = [
            Band(lane, trace.top + peak.position, trace.top + peak.top, trace.top + peak.bottom)
            for lane, trace in enumerate(self.traces(m))
            for peak in finder.find(trace.corrected, trace.strip, params)
        ]
        return replace(m, bands=(*kept, *found))

    def after_change(self, m: Membrane, stage: Stage) -> Membrane:
        """Re-run the detections that follow a change at `stage`."""
        if stage == Stage.IMAGES:
            m = self.with_lanes_found(m)
        if stage in (Stage.IMAGES, Stage.LANES):
            m = self.with_bands_found(m)
        return m
