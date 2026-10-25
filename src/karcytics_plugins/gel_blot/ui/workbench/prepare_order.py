"""PrepareOrder: Check image, Straighten and Crop, done for each image in turn.

A Ponceau photo is prepared exactly as the blot is. Each of the three
steps is confirmed once per image, the blot first: Continue moves to the
next image still to confirm in the same step, and only then to the next
step. This remembers which (step, image) pairs are confirmed and which
image the bench shows (``Selection.subject``).
"""

from __future__ import annotations

from ...analysis.session import BlotSession
from ...analysis.steps import StepId
from .bench.selection import Selection
from .bench.subject_bar import to_prepare

#: The steps that work on one image at a time: the blot, or a photo prepared the same way.
PREPARE_STEPS = (StepId.IMAGE, StepId.STRAIGHTEN, StepId.CROP)


class PrepareOrder:
    def __init__(self, session: BlotSession, selection: Selection) -> None:
        self.session, self.selection = session, selection
        self._done: set[tuple[StepId, str]] = set()  # (step, image path) confirmed

    def reset(self) -> None:
        """A new blot: nothing is prepared, and the bench shows the blot."""
        self._done = set()
        self.selection.prepare(None)

    @property
    def subject(self) -> int | None:
        """The image the Prepare steps work on (None: the blot)."""
        return self.selection.subject

    @property
    def shown(self) -> int:
        """The index of that image (the blot's when none is chosen or it is gone)."""
        m, chosen = self.session.membrane, self.selection.subject
        return chosen if chosen is not None and 0 <= chosen < len(m.images) else m.active

    def show(self, index: int) -> None:
        """Prepare image `index` from now on."""
        self.selection.prepare(None if index == self.session.membrane.active else index)

    def left(self, step: StepId) -> list[int]:
        """The images still to confirm in `step`, the blot first."""
        m = self.session.membrane
        return [i for i in to_prepare(self.session) if (step, m.images[i].path) not in self._done]

    def confirm(self, step: StepId) -> bool:
        """Confirm `step` for the shown image; True if another image is now shown for it."""
        m, index = self.session.membrane, self.shown
        if 0 <= index < len(m.images):
            self._done.add((step, m.images[index].path))
        left = self.left(step)
        if left:
            self.show(left[0])
        return bool(left)

    def enter(self, step: StepId) -> None:
        """Going on to `step`: show the first image still to confirm there (else the blot)."""
        left = self.left(step)
        self.show(left[0] if left else self.session.membrane.active)

    def first_open(self, index: int) -> StepId:
        """The first Prepare step image `index` still needs, now shown."""
        path = self.session.membrane.images[index].path
        self.show(index)
        return next((s for s in PREPARE_STEPS if (s, path) not in self._done), StepId.CROP)

    def name(self) -> str:
        """What the shown image is called, when it isn't the blot ("" for the blot)."""
        m, index = self.session.membrane, self.shown
        if index == m.active:
            return ""
        return self.session.assay.image_in_text(m.images[index].role)

    def next_words(self, step: StepId) -> str:
        """The Continue button's words when another image comes next in `step` ("" if none)."""
        m = self.session.membrane
        later = [i for i in self.left(step) if i != self.shown]
        return (
            f"Now the {self.session.assay.image_in_text(m.images[later[0]].role)}" if later else ""
        )
