"""What the user's commands need from the session: its membrane, its derivations, an undo step."""

from __future__ import annotations

from typing import Protocol

from .derive import Derivations
from .model.membrane import Membrane


class Editor(Protocol):
    """What commands need from the session."""

    @property
    def membrane(self) -> Membrane: ...

    @property
    def derive(self) -> Derivations: ...

    def commit(self, label: str, membrane: Membrane) -> bool: ...
