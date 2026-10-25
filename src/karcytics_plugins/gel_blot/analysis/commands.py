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
from .model.exposure import exposure_seconds
from .model.geometry import LaneGeometry, Rect
from .model.image import DisplayRange, ImageEntry, ImageRole, Orientation, auto_orientation
from .model.membrane import Membrane
from .model.placement import (
    Box,
    Pair,
    Placement,
    PlaceMethod,
    find_shift,
    fit_landmarks,
    framing,
    nudged,
    outlined,
    snap_to_lanes,
)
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


def blot_region(m: Membrane, shape: tuple[int, ...]) -> Box:
    """The box to find on the other image (x, y, w, h): the lanes, from the first lane's left
    edge to the last one's right, top to bottom of the crop. Without lanes, the crop or the
    whole image.
    """
    lanes = m.lanes
    if lanes.lanes:
        left, right = lanes.lanes[0].left, lanes.lanes[-1].right
        return (float(left), float(lanes.top), float(right - left), float(lanes.bottom - lanes.top))
    crop = m.image.crop if m.image is not None else None
    if crop is not None:
        return (float(crop.x), float(crop.y), float(crop.width), float(crop.height))
    return (0.0, 0.0, float(shape[1]), float(shape[0]))


class MembraneImages:
    """The other images of the membrane: adding them, their role and exposure, lining them up.

    The measured image is the membrane's frame; every other image is used
    only once it has a placement on it (see ``model.placement``).
    """

    def __init__(self, editor: Editor) -> None:
        self._editor = editor

    def _set(self, label: str, index: int, entry: ImageEntry) -> bool:
        m = self._editor.membrane
        if not 0 <= index < len(m.images):
            return False
        return self._editor.commit(label, m.with_entry(index, entry))

    def add(self, path: str, role: ImageRole = ImageRole.TOTAL_PROTEIN, channel: str = "") -> bool:
        """Add the image at `path`; one framed like the measured image is lined up at once.

        `channel` is the colour channel to read in a colour image ("" to pick the clearest).
        """
        m, derive = self._editor.membrane, self._editor.derive
        if m.image is None or any(e.path == path for e in m.images):
            return False
        entry = ImageEntry(path=path, role=role, exposure_s=exposure_seconds(path))
        image = derive.image_at(replace(m, images=(*m.images, entry)), len(m.images))
        if channel and image is not None and image.raw.ndim == 3:  # noqa: PLR2004 - colour
            entry = replace(entry, channel=channel)
        added = replace(m, images=(*m.images, entry))
        index = len(added.images) - 1
        image, reference = derive.image_at(added, index), derive.image(added)
        if image is not None and reference is not None and image.shape == reference.shape:
            added = added.with_entry(index, replace(entry, placement=framing()))
            entry = self._shifted(added, index) or entry
            added = added.with_entry(index, entry)
        elif image is not None:
            # Framed differently: its landmark placement takes care of any turn, so only
            # which way its bands run is read here (a second turn would only get in the way).
            polarity = Orientation(dark_bands=auto_orientation(image, entry).dark_bands)
            added = added.with_entry(index, replace(entry, orientation=polarity))
        return self._editor.commit(f"Add {entry.title}", added)

    def _shifted(self, m: Membrane, index: int) -> ImageEntry | None:
        """Image `index` (same framing) with the shift that lays it over the measured image."""
        derive = self._editor.derive
        reference, own = derive.measured(m), derive.measured_at(m, index)
        if reference is None or own is None:
            return None
        return replace(m.images[index], placement=find_shift(reference.signal, own.signal))

    def remove(self, index: int) -> bool:
        m = self._editor.membrane
        if index == m.active or not 0 <= index < len(m.images):
            return False
        images = tuple(e for i, e in enumerate(m.images) if i != index)
        active = m.active - (1 if index < m.active else 0)
        return self._editor.commit(
            f"Remove {m.images[index].title}", replace(m, images=images, active=active)
        )

    def set_role(self, index: int, role: ImageRole) -> bool:
        m = self._editor.membrane
        return 0 <= index < len(m.images) and self._set(
            "Change image role", index, replace(m.images[index], role=role)
        )

    def set_exposure(self, index: int, seconds: float | None) -> bool:
        m = self._editor.membrane
        return 0 <= index < len(m.images) and self._set(
            "Change exposure", index, replace(m.images[index], exposure_s=seconds)
        )

    def line_up_framing(self, index: int) -> bool:
        """Treat image `index` as framed like the measured image, and find the small shift."""
        m = self._editor.membrane
        if index == m.active or not 0 <= index < len(m.images):
            return False
        m = m.with_entry(index, replace(m.images[index], placement=framing()))
        entry = self._shifted(m, index)
        return entry is not None and self._set("Line up (same framing)", index, entry)

    def place(self, index: int, pairs: tuple[Pair, ...], stretch: bool = False) -> bool:
        """Line image `index` up from landmark pairs; too few pairs leave it unplaced."""
        m = self._editor.membrane
        if index == m.active or not 0 <= index < len(m.images):
            return False
        return self._set(
            "Line up (landmarks)",
            index,
            replace(m.images[index], placement=fit_landmarks(pairs, stretch)),
        )

    def orient(self, index: int, quarter_turns: int = 0, mirror: bool = False) -> bool:
        """Turn image `index` by quarter turns (anticlockwise) or mirror it, to match the blot.

        Any placement it had was in its old frame, so it is lined up again from scratch.
        """
        m = self._editor.membrane
        if index == m.active or not 0 <= index < len(m.images):
            return False
        entry = m.images[index]
        o = entry.orientation
        turned = replace(
            entry,
            orientation=Orientation(
                (o.quarter_turns + quarter_turns) % 4, o.flip_horizontal != mirror, o.flip_vertical
            ),
            placement=None,
        )
        image = self._editor.derive.image_at(m, index)
        if image is not None:  # level its bands, as the blot's are
            turned = replace(turned, orientation=auto_orientation(image, turned))
        return self._set("Turn the photo", index, turned)

    # ── Preparing the other image, as the blot is prepared ───────────────

    def straighten(self, index: int, degrees: float) -> bool:
        """Turn image `index` by a fine angle. An outline is fitted again from the same box;
        matching points were clicked in the old frame, so they are dropped.
        """
        m = self._editor.membrane
        if index == m.active or not 0 <= index < len(m.images):
            return False
        entry = m.images[index]
        turned = replace(entry, orientation=replace(entry.orientation, angle=float(degrees)))
        placement = entry.placement
        if placement is not None and placement.method == PlaceMethod.LANDMARKS:
            turned = replace(turned, placement=None)
        if not self._set("Straighten the photo", index, turned):
            return False
        if placement is not None and placement.box is not None:
            self.outline(index, placement.box)
        return True

    def auto_straighten(self, index: int) -> bool:
        m = self._editor.membrane
        image = self._editor.derive.image_at(m, index)
        if index == m.active or image is None:
            return False
        level = auto_orientation(image, replace(m.images[index], orientation=replace(
            m.images[index].orientation, angle=0.0)))  # fmt: skip
        return self.straighten(index, level.angle)

    def crop(self, index: int, rect: Rect | None) -> bool:
        """Show only `rect` of image `index` (the membrane in a photo); placement is unchanged."""
        m = self._editor.membrane
        return (
            0 <= index < len(m.images)
            and index != m.active
            and self._set("Crop the photo", index, replace(m.images[index], crop=rect))
        )

    def set_display(self, index: int, display: DisplayRange) -> bool:
        """Change how image `index` looks. Never changes a measurement."""
        m = self._editor.membrane
        return (
            0 <= index < len(m.images)
            and index != m.active
            and self._set("Photo contrast", index, replace(m.images[index], display=display))
        )

    def set_channel(self, index: int, channel: str) -> bool:
        """Read image `index` from `channel` (a colour photo's red, green or blue, or auto)."""
        m = self._editor.membrane
        return (
            0 <= index < len(m.images)
            and index != m.active
            and self._set("Photo channel", index, replace(m.images[index], channel=channel))
        )

    def outline(self, index: int, box: Box) -> bool:
        """Line image `index` up from a box drawn on it around the area the blot shows.

        The box is stretched onto the blot's crop (the whole blot when it
        isn't cropped), then snapped sideways onto the lanes.
        """
        m, derive = self._editor.membrane, self._editor.derive
        reference = derive.measured(m)
        if index == m.active or not 0 <= index < len(m.images) or reference is None:
            return False
        target = blot_region(m, reference.signal.shape)
        placement = outlined(box, target)
        snapped = self._snapped(
            m.with_entry(index, replace(m.images[index], placement=placement)), index, target
        )
        entry = replace(m.images[index], placement=snapped or placement)
        return self._set("Line up (outline)", index, entry)

    def snap(self, index: int) -> bool:
        """Snap image `index`'s placement sideways onto the lanes again."""
        m = self._editor.membrane
        if not 0 <= index < len(m.images) or m.images[index].placement is None:
            return False
        entry = m.images[index]
        reference = self._editor.derive.measured(m)
        if reference is None:
            return False
        snapped = self._snapped(m, index, blot_region(m, reference.signal.shape))
        return snapped is not None and self._set(
            "Snap to the lanes", index, replace(entry, placement=snapped)
        )

    def _snapped(self, m: Membrane, index: int, region: Box) -> Placement | None:
        derive = self._editor.derive
        reference, placed = derive.measured(m), derive.placed(m, index)
        placement = m.images[index].placement
        if reference is None or placed is None or placement is None:
            return None
        lanes = tuple((float(lane.left), float(lane.right)) for lane in m.lanes.lanes)
        return snap_to_lanes(reference.signal, placed.signal, region, placement, lanes)[0]

    def nudge(self, index: int, dx: float, dy: float) -> bool:
        """Move image `index`'s placement by (`dx`, `dy`) pixels on the membrane."""
        m = self._editor.membrane
        if not 0 <= index < len(m.images) or m.images[index].placement is None:
            return False
        entry = m.images[index]
        assert entry.placement is not None
        return self._set("Nudge", index, replace(entry, placement=nudged(entry.placement, dx, dy)))

    def clear_placement(self, index: int) -> bool:
        m = self._editor.membrane
        return 0 <= index < len(m.images) and self._set(
            "Clear placement", index, replace(m.images[index], placement=None)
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
