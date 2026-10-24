"""The user's edits, grouped by what they edit: images, lanes, bands and targets.

Each command builds the next membrane, re-runs the detections that depend
on it and hands it to the session as one undo step. A command that would
change nothing returns False and records nothing.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Protocol

from .derive import Derivations
from .model.bands import Band, Target
from .model.geometry import LaneGeometry, Rect
from .model.image import DisplayRange, ImageEntry, Orientation, auto_orientation
from .model.membrane import Membrane
from .pipeline import Stage
from .stages.bands import snap_peak, window_around


class Editor(Protocol):
    """What commands need from the session."""

    @property
    def membrane(self) -> Membrane: ...

    @property
    def derive(self) -> Derivations: ...

    def commit(self, label: str, membrane: Membrane) -> bool: ...


class ImageCommands:
    """Orientation, channel, crop, contrast and excluded regions of the measured image."""

    def __init__(self, editor: Editor) -> None:
        self._editor = editor

    def _entry(self) -> ImageEntry | None:
        return self._editor.membrane.image

    def _edit(self, label: str, entry: ImageEntry, redetect: bool = True) -> bool:
        m = self._editor.membrane.with_image(entry)
        return self._editor.commit(
            label, self._editor.derive.after_change(m, Stage.IMAGES) if redetect else m
        )

    def _orient(self, label: str, orientation: Orientation) -> bool:
        entry = self._entry()
        return entry is not None and self._edit(label, replace(entry, orientation=orientation))

    def _orientation(self) -> Orientation:
        entry = self._entry()
        return entry.orientation if entry else Orientation()

    def set_orientation(self, orientation: Orientation) -> bool:
        return self._orient("Change orientation", orientation)

    def turn(self, quarter_turns: int) -> bool:
        o = self._orientation()
        return self._orient(
            "Rotate 90°", replace(o, quarter_turns=(o.quarter_turns + quarter_turns) % 4)
        )

    def flip(self, horizontal: bool) -> bool:
        o = self._orientation()
        if horizontal:
            return self._orient("Mirror", replace(o, flip_horizontal=not o.flip_horizontal))
        return self._orient("Mirror", replace(o, flip_vertical=not o.flip_vertical))

    def straighten(self, degrees: float) -> bool:
        return self._orient("Straighten", replace(self._orientation(), angle=float(degrees)))

    def set_dark_bands(self, dark: bool) -> bool:
        return self._orient("Invert", replace(self._orientation(), dark_bands=dark))

    def auto_orient(self) -> bool:
        entry, image = self._entry(), self._editor.derive.image(self._editor.membrane)
        return (
            entry is not None
            and image is not None
            and self._orient("Auto orientation", auto_orientation(image, entry))
        )

    def set_channel(self, channel: str) -> bool:
        entry = self._entry()
        return entry is not None and self._edit("Change channel", replace(entry, channel=channel))

    def crop(self, rect: Rect | None) -> bool:
        entry = self._entry()
        return entry is not None and self._edit("Crop", replace(entry, crop=rect))

    def set_display(self, display: DisplayRange) -> bool:
        """Change how the image looks. Never changes a measurement."""
        entry = self._entry()
        return entry is not None and self._edit(
            "Contrast", replace(entry, display=display), redetect=False
        )

    def exclude(self, rect: Rect) -> bool:
        entry = self._entry()
        if entry is None:
            return False
        return self._edit(
            "Exclude region", replace(entry, exclusions=(*entry.exclusions, rect)), redetect=False
        )

    def clear_exclusions(self) -> bool:
        entry = self._entry()
        return entry is not None and self._edit(
            "Clear exclusions", replace(entry, exclusions=()), redetect=False
        )


class LaneCommands:
    """Finding and editing lanes. Bands are found again after each edit."""

    def __init__(self, editor: Editor) -> None:
        self._editor = editor

    def find(self) -> bool:
        derive = self._editor.derive
        return self._editor.commit(
            "Find lanes", derive.with_bands_found(derive.with_lanes_found(self._editor.membrane))
        )

    def find_count(self, count: int) -> bool:
        """Find exactly `count` lanes; the loading plan grows or shrinks to match."""
        m = self._editor.membrane
        if count < 1 or (count == len(m.lanes) and count == len(m.plan)):
            return False
        derive = self._editor.derive
        m = replace(m, plan=m.plan.resized(count))
        return self._editor.commit(
            f"Find {count} lanes", derive.with_bands_found(derive.with_lanes_found(m))
        )

    def set(self, lanes: LaneGeometry, label: str = "Edit lanes") -> bool:
        m = self._editor.membrane
        if lanes == m.lanes:
            return False
        # The user's bands follow their lane by where it is, not by its number.
        moved = []
        for band in m.bands:
            if band.manual and band.lane < len(m.lanes):
                lane = lanes.lane_at(m.lanes.lanes[band.lane].centre)
                if lane is not None:
                    moved.append(replace(band, lane=lane))
        m = replace(m, lanes=lanes, bands=tuple(moved))
        return self._editor.commit(label, self._editor.derive.after_change(m, Stage.LANES))

    def split(self, x: int) -> bool:
        return self.set(self._editor.membrane.lanes.split(x), "Split lane")

    def merge(self, index: int) -> bool:
        return self.set(self._editor.membrane.lanes.merge(index), "Merge lanes")

    def gap(self, x: int, width: int = 20) -> bool:
        return self.set(self._editor.membrane.lanes.gap(x, width), "Add gap")

    def remove(self, index: int) -> bool:
        return self.set(self._editor.membrane.lanes.remove(index), "Remove lane")

    def move_edge(self, index: int, side: str, x: int) -> bool:
        return self.set(self._editor.membrane.lanes.move_edge(index, side, x), "Move lane edge")


class BandCommands:
    """Finding, adding and deleting bands, and naming rows of them as targets."""

    def __init__(self, editor: Editor) -> None:
        self._editor = editor

    def find(self) -> bool:
        return self._editor.commit(
            "Find bands", self._editor.derive.with_bands_found(self._editor.membrane)
        )

    def _add(self, band: Band) -> bool:
        m = self._editor.membrane
        return self._editor.commit("Add band", replace(m, bands=(*m.bands, band)))

    def add(self, lane: int, y: int, snap: bool = True) -> bool:
        """Add a band where the user clicked, snapped to the nearest peak unless `snap` is off."""
        traces = self._editor.derive.traces(self._editor.membrane)
        if not 0 <= lane < len(traces):
            return False
        trace = traces[lane]
        corrected = trace.corrected
        row = min(max(0, y - trace.top), len(corrected) - 1)
        peak = snap_peak(corrected, row) if snap else row
        top, bottom = window_around(corrected, peak)
        return self._add(
            Band(lane, trace.top + peak, trace.top + top, trace.top + bottom, manual=True)
        )

    def add_window(self, lane: int, top: int, bottom: int) -> bool:
        """Add a band integrated exactly over rows [top, bottom) (a Shift+drag)."""
        traces = self._editor.derive.traces(self._editor.membrane)
        if not 0 <= lane < len(traces):
            return False
        trace = traces[lane]
        lo, hi = max(0, top - trace.top), min(len(trace.profile), bottom - trace.top)
        if hi <= lo:
            return False
        peak = lo + int(trace.corrected[lo:hi].argmax())
        return self._add(Band(lane, trace.top + peak, trace.top + lo, trace.top + hi, manual=True))

    def remove(self, lane: int, y: int, tolerance: int = 10) -> bool:
        m = self._editor.membrane
        candidates = [b for b in m.bands if b.lane == lane and abs(b.position - y) <= tolerance]
        if not candidates:
            return False
        nearest = min(candidates, key=lambda b: abs(b.position - y))
        return self._editor.commit(
            "Delete band", replace(m, bands=tuple(b for b in m.bands if b is not nearest))
        )

    def name_target(self, target: Target, previous_name: str = "") -> bool:
        """Add `target`, or replace the target called `previous_name` (or `target.name`)."""
        m = self._editor.membrane
        old = previous_name or target.name
        targets = tuple(t for t in m.targets if t.name != old)
        m = replace(m, targets=tuple(sorted((*targets, target), key=lambda t: t.top)))
        if m.normalization.loading_target == old and old != target.name:
            m = replace(m, normalization=replace(m.normalization, loading_target=target.name))
        return self._editor.commit("Name target", m)

    def remove_target(self, name: str) -> bool:
        m = self._editor.membrane
        return self._editor.commit(
            "Remove target", replace(m, targets=tuple(t for t in m.targets if t.name != name))
        )
