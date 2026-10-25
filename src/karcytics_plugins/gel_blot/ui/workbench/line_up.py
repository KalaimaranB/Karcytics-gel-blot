"""LineUp: which other image is being lined up, and how.

A photo framed unlike the blot (``CROPS``) is prepared as the blot is, in
Check image, Straighten and Crop; cropped to the same part of the
membrane, it lines itself up from the two crops and snaps onto the lanes.
Line up is then only a check: the two-colour overlay, a snap, a nudge.

``POINTS`` is the expert's way: a pair is a click on the blot and a click
on the same spot in the other image, in either order. From the second pair
on, every new pair lines the image up again (``session.other_images.place``);
the pairs stay here while there are too few to place it, and come back from
the placement when an image is chosen again.
"""

from __future__ import annotations

from enum import StrEnum

import numpy as np
from PySide6.QtCore import QObject, Signal

from ...analysis.model.placement import Pair, Placement, PlaceMethod, pairs_needed
from ...analysis.session import BlotSession

Point = tuple[float, float]
#: How strongly the overlay is drawn over the blot, at first.
OPACITY = 1.0


class Mode(StrEnum):
    CROPS = "crops"  # from the two crops, then checked
    POINTS = "points"  # matching points, pair by pair


class LineUp(QObject):
    changed = Signal()

    def __init__(self, session: BlotSession, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.index = -1  # which image of the membrane; -1: none to line up
        self.pairs: list[Pair] = []
        self.on_blot: Point | None = None  # half a pair, waiting for its partner
        self.on_image: Point | None = None
        self.stretch = False
        self.blend = True  # the overlay shows as soon as the image is lined up
        self.mode = Mode.CROPS
        self.opacity = OPACITY
        self.colours = True  # the overlay in two colours (False: the other image alone)

    # ── Which image ──────────────────────────────────────────────────────

    def others(self) -> list[int]:
        return self.session.membrane.others()

    def choose(self, index: int) -> None:
        """Line up image `index` (its saved landmark pairs come back)."""
        others = self.others()
        self.index = index if index in others else (others[0] if others else -1)
        placement = self.placement()
        self.pairs = list(placement.pairs) if placement else []
        self.stretch = bool(placement and placement.stretch and placement.pairs)
        self.on_blot = self.on_image = None
        self.mode = Mode.POINTS if placement and placement.pairs else Mode.CROPS
        self.changed.emit()

    def sync(self) -> None:
        """Keep the chosen image valid after the membrane changed (one removed, one added)."""
        if self.index not in self.others():
            self.choose(-1)
            return
        placement = self.placement()
        if placement is not None and placement.method == PlaceMethod.LANDMARKS:
            self.pairs = list(placement.pairs)
        self.changed.emit()

    def placement(self) -> Placement | None:
        m = self.session.membrane
        return m.images[self.index].placement if 0 <= self.index < len(m.images) else None

    # ── From the crops: check, snap ──────────────────────────────────────

    def set_mode(self, mode: Mode) -> None:
        self.mode = mode
        self.changed.emit()

    def cropped(self) -> bool:
        """Whether the chosen image is cropped (so it can line itself up from its crop)."""
        m = self.session.membrane
        return 0 <= self.index < len(m.images) and m.images[self.index].crop is not None

    def from_crops(self) -> None:
        """Line the image up from the two crops again (after nudges or matching points)."""
        if self.index >= 0:
            self.pairs, self.on_blot, self.on_image = [], None, None
            self.session.other_images.line_up(self.index)
            self.blend = True
        self.changed.emit()

    def snap(self) -> None:
        if self.index >= 0:
            self.session.other_images.snap(self.index)
        self.changed.emit()

    def set_opacity(self, opacity: float) -> None:
        self.opacity = opacity
        self.changed.emit()

    def set_colours(self, colours: bool) -> None:
        self.colours = colours
        self.changed.emit()

    def to_blot(self, x: float, y: float) -> Point | None:
        """A point of the other image on the blot, once it is lined up."""
        placement = self.placement()
        if placement is None:
            return None
        bx, by = placement.map(np.array([[x, y]]))[0]
        return float(bx), float(by)

    def to_image(self, x: float, y: float) -> Point | None:
        """A point of the blot on the other image, once it is lined up."""
        placement = self.placement()
        if placement is None:
            return None
        ix, iy = placement.unmap(np.array([[x, y]]))[0]
        return float(ix), float(iy)

    # ── Clicks ───────────────────────────────────────────────────────────

    def click_blot(self, x: float, y: float) -> None:
        self.on_blot = (x, y)
        self._pair_up()

    def click_image(self, x: float, y: float) -> None:
        self.on_image = (x, y)
        self._pair_up()

    def image_name(self) -> str:
        """What the chosen image is called in this assay, mid-sentence ("Ponceau stain photo")."""
        m = self.session.membrane
        if not 0 <= self.index < len(m.images):
            return "other image"
        return self.session.assay.image_in_text(m.images[self.index].role)

    def framed_alike(self) -> bool:
        """Whether the chosen image has the blot's shape (taken without moving the membrane)."""
        m, derive = self.session.membrane, self.session.derive
        if not 0 <= self.index < len(m.images):
            return False
        own, blot = derive.image_at(m, self.index), derive.image(m)
        return own is not None and blot is not None and own.shape == blot.shape

    @property
    def waiting_for(self) -> str:
        """What to do next, in words."""
        if self.mode == Mode.CROPS:
            if self.placement() is None:
                return f"Crop the {self.image_name()} to the same part of the membrane as the blot"
            return "Check the overlay: dark where both agree; green or magenta edges show it's off"
        pair = len(self.pairs) + 1
        if self.on_blot and not self.on_image:
            return f"Pair {pair}: now click the same point on the {self.image_name()} (right)"
        if self.on_image and not self.on_blot:
            return f"Pair {pair}: now click the same point on the blot (left)"
        needed = pairs_needed(self.stretch) - len(self.pairs)
        if needed > 0:
            more = f"{needed} more pair{'s' if needed > 1 else ''} to go"
            return f"Pair {pair}: click a point on the blot (left) you can find in both · {more}"
        return f"Lined up. Pair {pair} would check the fit; Blend on the blot to look"

    def _pair_up(self) -> None:
        if self.on_blot is not None and self.on_image is not None:
            self.pairs.append((*self.on_image, *self.on_blot))
            self.on_blot = self.on_image = None
            self._place()
        self.changed.emit()

    def undo_pair(self) -> None:
        if self.on_blot or self.on_image:
            self.on_blot = self.on_image = None
        elif self.pairs:
            self.pairs.pop()
            self._place()
        self.changed.emit()

    def clear(self) -> None:
        self.pairs, self.on_blot, self.on_image = [], None, None
        if self.index >= 0:
            self.session.other_images.clear_placement(self.index)
        self.changed.emit()

    def set_stretch(self, stretch: bool) -> None:
        self.stretch = stretch
        self._place()
        self.changed.emit()

    def set_blend(self, blend: bool) -> None:
        self.blend = blend
        self.changed.emit()

    def _place(self) -> None:
        if self.index < 0:
            return
        if len(self.pairs) >= pairs_needed(self.stretch):
            self.session.other_images.place(self.index, tuple(self.pairs), self.stretch)
        else:
            placement = self.placement()
            if placement is not None and placement.method == PlaceMethod.LANDMARKS:
                self.session.other_images.clear_placement(self.index)

    # ── What the canvases show ───────────────────────────────────────────

    def blot_points(self) -> list[Point]:
        return [(p[2], p[3]) for p in self.pairs] + ([self.on_blot] if self.on_blot else [])

    def image_points(self) -> list[Point]:
        return [(p[0], p[1]) for p in self.pairs] + ([self.on_image] if self.on_image else [])
