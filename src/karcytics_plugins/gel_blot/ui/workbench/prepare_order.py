"""PrepareOrder: each image is prepared from start to finish, then the next one.

A Ponceau photo is prepared exactly as the blot is. The blot goes through
every Prepare step first (check it, straighten it, crop it); Continue on
the last of them brings the photo back to the first, and only when every
image is ready does it go on to Line up. This remembers which images are
ready and which one the bench shows (``Selection.subject``).
"""

from __future__ import annotations

from ...analysis.session import BlotSession
from ...analysis.steps import Step, StepId
from .bench.selection import Selection
from .bench.subject_bar import to_prepare

#: The steps that work on one image at a time, in order: the blot, or a photo prepared the same way.
PREPARE_STEPS = (StepId.IMAGE, StepId.STRAIGHTEN, StepId.CROP)


def last_prepare(steps: list[Step]) -> StepId:
    """The last of `steps` (an assay's) that works on one image at a time."""
    return [s.id for s in steps if s.id in PREPARE_STEPS][-1]


class PrepareOrder:
    def __init__(self, session: BlotSession, selection: Selection) -> None:
        self.session, self.selection = session, selection
        self._ready: set[str] = set()  # paths of the images prepared from start to finish

    def reset(self) -> None:
        """A new blot: nothing is prepared, and the bench shows the blot."""
        self._ready = set()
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

    def waiting(self) -> list[int]:
        """The images not prepared yet, the blot first, leaving out the one shown."""
        m = self.session.membrane
        return [
            i
            for i in to_prepare(self.session)
            if i != self.shown and m.images[i].path not in self._ready
        ]

    def finish(self) -> bool:
        """The shown image is ready (Continue on the last Prepare step). True if another image
        is now shown, to prepare from the first step; False when all are ready.
        """
        m, index = self.session.membrane, self.shown
        if 0 <= index < len(m.images):
            self._ready.add(m.images[index].path)
        waiting = self.waiting()
        self.show(waiting[0] if waiting else m.active)
        return bool(waiting)

    def start(self, index: int) -> StepId:
        """Prepare image `index` (from Line up): show it, at the first Prepare step."""
        self.show(index)
        return PREPARE_STEPS[0]

    def name(self) -> str:
        """What the shown image is called, when it isn't the blot ("" for the blot)."""
        m, index = self.session.membrane, self.shown
        if index == m.active:
            return ""
        return self.session.assay.image_in_text(m.images[index].role)

    def next_words(self, step: StepId, last: StepId) -> str:
        """The Continue button's words on `step` when another image comes next: on `last`, the
        assay's last Prepare step, with an image still waiting ("" otherwise).
        """
        if step != last:
            return ""
        m, waiting = self.session.membrane, self.waiting()
        role = m.images[waiting[0]].role if waiting else None
        return f"Now the {self.session.assay.image_in_text(role)}" if role is not None else ""
