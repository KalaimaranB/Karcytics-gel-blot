"""Commands on one image of the membrane: orientation, channel, corners and light, crop,
contrast and excluded regions.

Each builds the next membrane, re-runs the detections that depend on it and
hands it to the session as one undo step; one that would change nothing
returns False and records nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from .editor import Editor
from .membrane_photo import find_corners
from .model.geometry import Rect
from .model.image import DisplayRange, ImageEntry, Orientation, auto_orientation, follow_crop
from .model.membrane import Membrane
from .pipeline import Stage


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

        The squared-up image is a new frame, so its crop, exclusions, fine
        angle and band direction start again; a photo is lined up again from scratch.
        """
        entry = self._entry()
        if entry is None or entry.corners == corners:
            return False
        fresh = replace(
            entry,
            corners=corners,
            crop=None,
            exclusions=(),
            # which way the bands run is read again from the membrane alone (a tray or bench
            # around it may have decided it wrongly)
            orientation=replace(entry.orientation, angle=0.0, dark_bands=None),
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
