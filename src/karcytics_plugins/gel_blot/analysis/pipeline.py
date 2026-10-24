"""The stages a membrane goes through, in order, and which stage families feed each."""

from __future__ import annotations

from enum import StrEnum


class Stage(StrEnum):
    IMAGES = "images"
    LANES = "lanes"
    BANDS = "bands"
    NORMALIZE = "normalize"
    COMPARE = "compare"

    @property
    def label(self) -> str:
        return self.value.capitalize()

    @property
    def order(self) -> int:
        return list(Stage).index(self)

    def and_after(self) -> set[Stage]:
        """This stage and every stage after it: what an edit here can change."""
        return {s for s in Stage if s.order >= self.order}


#: The stage each method family belongs to (its settings sit in that stage's panel).
FAMILY_STAGE = {
    "lanes": Stage.LANES,
    "background": Stage.BANDS,
    "bands": Stage.BANDS,
    "integrate": Stage.BANDS,
    "normalize": Stage.NORMALIZE,
}
