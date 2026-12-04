"""The user's edits, grouped by what they edit: images, lanes, bands and targets.

Each command builds the next membrane, re-runs the detections that depend
on it and hands it to the session as one undo step. A command that would
change nothing returns False and records nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from .derive import Derivations
from .membrane_photo import find_corners
from .model.bands import Band, Target
from .model.exposure import exposure_seconds
from .model.geometry import LaneGeometry, Rect
from .model.image import (
    DisplayRange,
    ImageEntry,
    ImageRole,
    Orientation,
    auto_orientation,
    follow_crop,
)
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
    """Orientation, channel, crop, contrast and excluded regions of one image of the membrane.

    By default the measured image; ``MembraneImages.prepare(index)`` gives
    the same commands for another image, so a Ponceau photo is turned,
    straightened and cropped exactly as the blot is.
    """

    def __init__(
        self,
        editor: Editor,
        index: int | None = None,
        after: Callable[[Membrane, int], Membrane] | None = None,
    ) -> None:
        self._editor = editor
        self._index = index
        self._after = after

    @property
    def index(self) -> int:
        """Which image these commands edit."""
        return self._editor.membrane.active if self._index is None else self._index

    @property
    def measured(self) -> bool:
        """Whether this is the measured image (whose changes find lanes and bands again)."""
        return self.index == self._editor.membrane.active

    def _entry(self) -> ImageEntry | None:
        m, i = self._editor.membrane, self.index
        return m.images[i] if 0 <= i < len(m.images) else None

    def _edit(self, label: str, entry: ImageEntry, redetect: bool = True) -> bool:
        m = self._editor.membrane.with_entry(self.index, entry)
        if redetect and self.measured:
            m = self._editor.derive.after_change(m, Stage.IMAGES)
        if redetect and self._after is not None:
            m = self._after(m, self.index)
        return self._editor.commit(label, m)

    def _orient(self, label: str, orientation: Orientation) -> bool:
        """Turn the image; its crop and exclusions turn with it, so they frame the same membrane."""
        entry = self._entry()
        if entry is None:
            return False
        image = self._editor.derive.image_at(self._editor.membrane, self.index)
        before = entry.orientation
        if image is not None and before != orientation:
            shape = image.shape

            def moved(rect: Rect) -> Rect:
                return follow_crop(rect, before, orientation, shape)

            entry = replace(
                entry,
                crop=moved(entry.crop) if entry.crop else None,
                exclusions=tuple(moved(r) for r in entry.exclusions),
            )
        return self._edit(label, replace(entry, orientation=orientation))

    def _orientation(self) -> Orientation:
        entry = self._entry()
        return entry.orientation if entry else Orientation()

    def set_orientation(self, orientation: Orientation) -> bool:
        return self._orient("Change orientation", orientation)

    def turn(self, quarter_turns: int, level: bool = False) -> bool:
        """Turn by quarter turns (anticlockwise); with `level`, find the fine tilt again too
        (a photo on its side shows no tilt until it is turned upright).
        """
        entry = self._entry()
        if entry is None:
            return False
        o = entry.orientation
        turned = replace(o, quarter_turns=(o.quarter_turns + quarter_turns) % 4, angle=0.0)
        image = self._editor.derive.image_at(self._editor.membrane, self.index)
        if level and image is not None:
            turned = auto_orientation(image, replace(entry, orientation=turned))
        elif not level:
            turned = replace(turned, angle=o.angle)
        return self._orient("Rotate 90°", turned)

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
        """Find the tilt (and which way the bands run) from the image itself."""
        entry = self._entry()
        image = self._editor.derive.image_at(self._editor.membrane, self.index)
        if entry is None or image is None:
            return False
        level = replace(entry, orientation=replace(entry.orientation, angle=0.0))
        return self._orient("Auto-straighten", auto_orientation(image, level))

    def set_corners(self, corners: tuple[tuple[float, float], ...] | None) -> bool:
        """Square the photo up to the membrane's corners (raw pixels, TL TR BR BL), or stop.

        The squared-up image is a new frame, so its crop, exclusions and fine
        angle start again; a photo is lined up again from scratch.
        """
        entry = self._entry()
        if entry is None or entry.corners == corners:
            return False
        fresh = replace(
            entry,
            corners=corners,
            crop=None,
            exclusions=(),
            orientation=replace(entry.orientation, angle=0.0),
            placement=None if not self.measured else entry.placement,
        )
        return self._edit("Square up the membrane" if corners else "Undo squaring up", fresh)

    def find_corners(self) -> bool:
        """Find the membrane's corners in the photo and square it up; False when none stand out."""
        image = self._editor.derive.raw_image_at(self._editor.membrane, self.index)
        if image is None:
            return False
        grey = image.raw.mean(axis=2) if image.is_colour else image.raw
        found = find_corners(grey.astype(float))
        return found is not None and self.set_corners(found)

    def set_flatten(self, on: bool) -> bool:
        """Divide out the photo's uneven lighting (or stop)."""
        entry = self._entry()
        if entry is None or entry.flatten == on:
            return False
        return self._edit(
            "Even out the lighting" if on else "Keep the lighting", replace(entry, flatten=on)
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
        """Leave `rect` (a speck, a bubble) out: its pixels are filled from either side of it."""
        entry = self._entry()
        return entry is not None and self._edit(
            "Exclude region", replace(entry, exclusions=(*entry.exclusions, rect))
        )

    def exclude_all(self, rects: list[Rect], label: str = "Exclude specks") -> bool:
        """Leave every rectangle in `rects` out, as one step."""
        entry = self._entry()
        if entry is None or not rects:
            return False
        return self._edit(label, replace(entry, exclusions=(*entry.exclusions, *rects)))

    def clear_exclusions(self) -> bool:
        entry = self._entry()
        return (
            entry is not None
            and bool(entry.exclusions)
            and self._edit("Clear exclusions", replace(entry, exclusions=()))
        )


def blot_region(m: Membrane, shape: tuple[int, ...]) -> Box:
    """The part of the blot another image is lined up on (x, y, w, h): the blot's crop, the
    membrane as the user framed it, or the whole image when it isn't cropped.
    """
    crop = m.image.crop if m.image is not None else None
    c = crop.clipped(shape) if crop is not None else Rect.full(shape)
    return (float(c.x), float(c.y), float(c.width), float(c.height))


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

    # ── Preparing another image, as the blot is prepared ─────────────────

    def prepare(self, index: int | None) -> ImageCommands:
        """Turn, straighten, crop, contrast and colour commands for image `index` (None: the
        measured image, whichever it is). The blot's changes find lanes and bands again; any
        frame change lines the other images up again from their crops (see ``refit``).
        """
        return ImageCommands(self._editor, index, self.refit)

    def refit(self, m: Membrane, index: int) -> Membrane:
        """`m` with image `index` lined up again after its frame changed.

        An image cropped to the same part of the membrane as the blot is
        lined up from the two crops (and snapped onto the lanes); one that
        isn't cropped yet waits. A change to the measured image refits every
        other image that was lined up this way. Same-framing images follow
        the blot by themselves. Points matched by hand were clicked in the
        old frame, so an uncropped image's are dropped.
        """
        if index == m.active:
            for other in m.others():
                placement = m.images[other].placement
                if placement is not None and placement.method == PlaceMethod.OUTLINE:
                    m = self._fitted(m, other)
            return m
        entry = m.images[index]
        if entry.placement is not None and entry.placement.method == PlaceMethod.FRAMING:
            return m
        if entry.crop is None:
            return m.with_entry(index, replace(entry, placement=None))
        return self._fitted(m, index)

    def _fitted(self, m: Membrane, index: int) -> Membrane:
        """`m` with image `index` lined up from its crop onto the blot's region, then snapped."""
        reference = self._editor.derive.measured(m)
        entry = m.images[index]
        if reference is None or entry.crop is None:
            return m
        crop = entry.crop
        box = (float(crop.x), float(crop.y), float(crop.width), float(crop.height))
        target = blot_region(m, reference.signal.shape)
        placement = outlined(box, target)
        m = m.with_entry(index, replace(entry, placement=placement))
        snapped = self._snapped(m, index, target)
        return m.with_entry(index, replace(entry, placement=snapped or placement))

    def line_up(self, index: int) -> bool:
        """Line image `index` up again from its crop (after nudges or points)."""
        m = self._editor.membrane
        if index == m.active or not 0 <= index < len(m.images) or m.images[index].crop is None:
            return False
        return self._editor.commit("Line up from the crops", self._fitted(m, index))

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
        """Use `lanes`, every one as wide as the others (lanes are compared, so each is
        measured over the same width).
        """
        m = self._editor.membrane
        lanes = lanes.uniform()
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
        """Drag one lane's edge: that lane's other edge stays, and every lane takes its width."""
        return self.set(self._editor.membrane.lanes.resized(index, side, x), "Lane width")

    def set_width(self, width: int) -> bool:
        """Make every lane `width` columns wide, about its centre."""
        return self.set(self._editor.membrane.lanes.with_width(width), "Lane width")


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
