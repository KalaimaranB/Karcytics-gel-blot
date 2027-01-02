"""Everything computed from a membrane, cached by exactly the inputs it depends on.

A membrane holds decisions; ``Derivations`` turns one into pixels, lane
traces and automatic detections. Caches are keyed by the parts of the
membrane each result depends on, so undo, redo and loading never need
bookkeeping: an old membrane simply finds its old results again, for as
long as it is among the most recent ones each cache keeps.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, replace
from typing import Any, Generic, TypeVar

import numpy as np
from numpy.typing import NDArray

from .artifacts import find_specks
from .model.bands import Band
from .model.geometry import LaneGeometry, Rect
from .model.image import BlotImage, ImageEntry, ImageRole, Measured, measure, without_exclusions
from .model.membrane import Membrane
from .model.placement import PlaceMethod, warp_onto
from .model.plan import LaneKind
from .pipeline import Stage
from .quantify import LaneTotals, LaneTrace, trace_lanes, whole_lanes
from .stages import BACKGROUNDS, BAND_FINDERS, INTEGRATORS, LANE_FINDERS, NORMALIZERS, Registry
from .stages.bands import band_rows, split_at_valleys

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


def _oriented_key(entry: ImageEntry) -> tuple[Any, ...]:
    """Everything about an image entry that changes its turned pixels (a cache key)."""
    return (entry.path, entry.corners, entry.flatten, entry.channel, entry.orientation)


def _source_key(entry: ImageEntry) -> tuple[Any, ...]:
    """Everything about an image entry that changes its measured pixels (a cache key)."""
    return (*_oriented_key(entry), entry.exclusions)


V = TypeVar("V")


class Recent(Generic[V]):
    """The `size` most recently used results, by key: a dict that forgets the oldest.

    A full-size image is tens of megabytes, and every edit to an image makes
    a new one, so a cache that kept everything would grow with every edit.
    """

    def __init__(self, size: int) -> None:
        self.size = size
        self._items: OrderedDict[Hashable, V] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key: Hashable) -> bool:
        return key in self._items

    def get(self, key: Hashable) -> V | None:
        if key not in self._items:
            return None
        self._items.move_to_end(key)
        return self._items[key]

    def put(self, key: Hashable, value: V) -> V:
        self._items[key] = value
        self._items.move_to_end(key)
        while len(self._items) > self.size:
            self._items.popitem(last=False)
        return value

    def get_or_make(self, key: Hashable, make: Callable[[], V]) -> V:
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        return self.put(key, make())

    def clear(self) -> None:
        self._items.clear()


#: How many results each cache keeps: enough for every image of a membrane (a multichannel file
#: plus its stain and ladder photo) and a few undo steps back, never one per edit.
CACHE_SIZES = {
    "images": 8,  # files as read
    "prepared": 4,  # photos squared up or flattened
    "oriented": 8,  # turned signal, before excluded regions are filled
    "measured": 6,  # signal with excluded regions filled
    "placed": 8,  # other images resampled onto the measured one
    "traces": 16,
    "totals": 16,
    "specks": 16,
}


def _speck_key(entry: ImageEntry, lanes: LaneGeometry) -> tuple[Any, ...]:
    return (*_source_key(entry), lanes)


@dataclass(frozen=True)
class SpeckJob:
    """What finding the specks in a membrane's lanes needs, for running it in a worker thread.

    The signal is the measured image's own array (never changed in place), so
    the job reads nothing that the session may change meanwhile.
    """

    key: tuple[Any, ...]
    signal: NDArray[np.float64]
    lanes: LaneGeometry

    def run(self) -> list[Rect]:
        return find_specks(self.signal, self.lanes)


class Derivations:
    def __init__(self, loader: ImageLoader) -> None:
        self._loader = loader
        sizes = CACHE_SIZES
        self._images: Recent[BlotImage] = Recent(sizes["images"])
        self._prepared: Recent[BlotImage] = Recent(sizes["prepared"])
        self._oriented: Recent[Measured] = Recent(sizes["oriented"])
        self._measured: Recent[Measured] = Recent(sizes["measured"])
        self._traces: Recent[list[LaneTrace]] = Recent(sizes["traces"])
        self._placed: Recent[Measured] = Recent(sizes["placed"])
        self._totals: Recent[LaneTotals] = Recent(sizes["totals"])
        self._specks: Recent[list[Rect]] = Recent(sizes["specks"])

    def _caches(self) -> dict[str, Recent[Any]]:
        return {
            "images": self._images,
            "prepared": self._prepared,
            "oriented": self._oriented,
            "measured": self._measured,
            "traces": self._traces,
            "placed": self._placed,
            "totals": self._totals,
            "specks": self._specks,
        }

    def clear(self) -> None:
        for cache in self._caches().values():
            cache.clear()

    def cache_sizes(self) -> dict[str, int]:
        """How many results each cache holds now."""
        return {name: len(cache) for name, cache in self._caches().items()}

    def image(self, m: Membrane) -> BlotImage | None:
        """The measured image's pixels."""
        return self.image_at(m, m.active)

    def image_at(self, m: Membrane, index: int) -> BlotImage | None:
        """Image `index` as every stage sees it: squared up and flattened when it asks for it."""
        raw = self.raw_image_at(m, index)
        if raw is None:
            return None
        entry = m.images[index]
        if not entry.prepared:
            return raw
        key = (entry.path, entry.corners, entry.flatten)
        return self._prepared.get_or_make(key, lambda: raw.prepared(entry))

    def raw_image_at(self, m: Membrane, index: int) -> BlotImage | None:
        """Image `index`'s file pixels, untouched (where its corners are marked)."""
        if not 0 <= index < len(m.images):
            return None
        path = m.images[index].path
        return self._images.get_or_make(path, lambda: self._loader(path))

    def measured(self, m: Membrane) -> Measured | None:
        """The measured image's signal: the membrane's frame."""
        return self.measured_at(m, m.active)

    def entry_as_measured(self, m: Membrane, index: int) -> ImageEntry:
        """Image `index` as it is measured: same-framed images follow the measured image's turn."""
        entry, reference = m.images[index], m.image
        placement = entry.placement
        if (
            index != m.active
            and placement
            and placement.method == PlaceMethod.FRAMING
            and reference
        ):
            turned = replace(reference.orientation, dark_bands=entry.orientation.dark_bands)
            return replace(entry, orientation=turned)
        return entry

    def measured_at(self, m: Membrane, index: int) -> Measured | None:
        """Image `index`'s signal in its own (oriented) frame.

        The turned signal is kept apart from the excluded regions filled into
        it, so excluding another speck fills it in without turning the image again.
        """
        image = self.image_at(m, index)
        if image is None:
            return None
        entry = self.entry_as_measured(m, index)
        oriented = self._oriented.get_or_make(_oriented_key(entry), lambda: measure(image, entry))
        if not entry.exclusions:
            return oriented
        return self._measured.get_or_make(
            _source_key(entry), lambda: without_exclusions(oriented, entry.exclusions)
        )

    def placed(self, m: Membrane, index: int) -> Measured | None:
        """Image `index` resampled onto the membrane (NaN where it doesn't cover it)."""
        reference, own = self.measured(m), self.measured_at(m, index)
        placement = m.images[index].placement if 0 <= index < len(m.images) else None
        if reference is None or own is None or placement is None:
            return None
        if index == m.active:
            return reference
        entry = self.entry_as_measured(m, index)
        shape = (int(reference.signal.shape[0]), int(reference.signal.shape[1]))
        key = (*_source_key(entry), placement, shape)
        return self._placed.get_or_make(
            key,
            lambda: Measured(
                signal=warp_onto(own.signal, placement, shape),
                saturated=np.nan_to_num(warp_onto(own.saturated, placement, shape, order=0)) > 0.5,
                dark_bands=own.dark_bands,
            ),
        )

    def lane_totals(self, m: Membrane) -> LaneTotals | None:
        """Whole-lane totals on the first lined-up total-protein image, if there is one."""
        indices = m.placed(ImageRole.TOTAL_PROTEIN)
        if not indices or not m.lanes.lanes:
            return None
        index = indices[0]
        entry = self.entry_as_measured(m, index)
        key = (*_source_key(entry), entry.placement, m.lanes)
        known = self._totals.get(key)
        if known is not None:
            return known
        placed = self.placed(m, index)
        if placed is None:
            return None
        return self._totals.put(key, whole_lanes(placed, m.lanes, index))

    def traces_on(self, m: Membrane, key: str) -> list[LaneTrace]:
        """The lanes traced on another image of the membrane (``ImageEntry.key``), lined up onto
        the measured image; the measured image's own traces for its key or an unknown one.
        """
        index = next((i for i, e in enumerate(m.images) if e.key == key), m.active)
        if index == m.active:
            return self.traces(m)
        placed = self.placed(m, index)
        if placed is None or not m.lanes.lanes:
            return []
        background, params = method_of(m, "background")
        entry = self.entry_as_measured(m, index)
        cache = (
            *_source_key(entry),
            entry.placement,
            m.lanes,
            background.id,
            tuple(sorted(params.items())),
        )

        def trace() -> list[LaneTrace]:
            filled = replace(placed, signal=np.nan_to_num(placed.signal))
            return trace_lanes(filled, m.lanes, background, params)

        return self._traces.get_or_make(cache, trace)

    def traces(self, m: Membrane) -> list[LaneTrace]:
        measured, entry = self.measured(m), m.image
        if measured is None or entry is None:
            return []
        background, params = method_of(m, "background")
        key = (
            *_source_key(entry),
            m.lanes,
            background.id,
            tuple(sorted(params.items())),
        )
        return self._traces.get_or_make(
            key, lambda: trace_lanes(measured, m.lanes, background, params)
        )

    # ── Specks ───────────────────────────────────────────────────────────

    def known_specks(self, m: Membrane) -> list[Rect] | None:
        """The specks already found in `m`'s lanes, or None when they haven't been looked for."""
        if m.image is None:
            return []
        return self._specks.get(_speck_key(m.image, m.lanes))

    def speck_job(self, m: Membrane) -> SpeckJob | None:
        """What finding `m`'s specks needs, or None when they are known already (or there is
        no image). Run it anywhere, then hand the result to `keep_specks`.
        """
        if m.image is None or self.known_specks(m) is not None:
            return None
        measured = self.measured(m)
        if measured is None:
            return None
        return SpeckJob(_speck_key(m.image, m.lanes), measured.signal, m.lanes)

    def keep_specks(self, job: SpeckJob, found: list[Rect]) -> list[Rect]:
        """Remember the specks `job` found."""
        return self._specks.put(job.key, list(found))

    def specks(self, m: Membrane) -> list[Rect]:
        """Dust and stray spots inside `m`'s lanes, not yet excluded; found now if not known.

        Found once per image and lanes: editing bands, the plan or the
        normalisation finds the ones already found.
        """
        known = self.known_specks(m)
        if known is not None:
            return known
        job = self.speck_job(m)
        return self.keep_specks(job, job.run()) if job is not None else []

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
        found = finder.find(measured.signal_inside(), roi, count, params)
        return replace(m, lanes=found.uniform())  # compared lane by lane: one width for all

    def with_bands_found(self, m: Membrane) -> Membrane:
        """`m` with automatic bands found again; the user's own bands are kept.

        The same protein runs across the lanes, so the sample lanes' bands
        are found as rows across them (``band_rows``): every sample lane has
        a band in each row, integrated over the same rows, at its own peak
        in that window. A ladder's marks are its own, found lane by lane, as
        is every lane when there is only one sample lane.
        """
        kept = tuple(b for b in m.bands if b.manual and b.lane < len(m.lanes))
        finder, params = method_of(m, "bands")
        traces = self.traces(m)
        ladders = set(m.lane_plan().indices(LaneKind.LADDER))
        samples = [i for i in range(len(traces)) if i not in ladders]
        alone = [i for i in range(len(traces)) if i in ladders or len(samples) < 2]
        found = [
            Band(lane, traces[lane].top + p.position, traces[lane].top + p.top,
                 traces[lane].top + p.bottom)
            for lane in alone
            for p in split_at_valleys(
                traces[lane].corrected,
                finder.find(traces[lane].corrected, traces[lane].strip, params),
                params,
                traces[lane].saturated,
            )
        ]  # fmt: skip
        if len(samples) >= 2:  # noqa: PLR2004 - a row needs two lanes
            rows = band_rows(
                [traces[i].corrected for i in samples], [traces[i].strip for i in samples],
                finder, params, [traces[i].saturated for i in samples],
            )  # fmt: skip
            for lane in samples:
                trace = traces[lane]
                for row in rows:
                    window = trace.corrected[row.top : row.bottom]
                    peak = row.top + int(np.argmax(window)) if window.size else row.position
                    found.append(
                        Band(lane, trace.top + peak, trace.top + row.top, trace.top + row.bottom)
                    )
        return replace(m, bands=(*kept, *found))

    def after_change(self, m: Membrane, stage: Stage) -> Membrane:
        """Re-run the detections that follow a change at `stage`."""
        if stage == Stage.IMAGES:
            m = self.with_lanes_found(m)
        if stage in (Stage.IMAGES, Stage.LANES):
            m = self.with_bands_found(m)
        return m
