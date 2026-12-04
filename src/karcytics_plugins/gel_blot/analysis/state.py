"""The workbench's saved state.

Nothing in this module performs computation; it is a data container only.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from karcytics_sdk.plugin import PluginState

from .model.membrane import Membrane


@dataclass
class GelBlotState(PluginState):
    """The workbench's saved state: the membrane, as plain JSON.

    The membrane holds decisions only (paths, orientation, lanes, bands,
    plan, targets, methods); pixels and numbers are recomputed on load.
    ``version`` is the format of ``membrane``. There is no loader for the
    old wizard's format (removed in 1.3.0): no workflows in it exist.
    """

    version: int = 1
    membrane: dict = field(default_factory=dict)
    steps_done: list = field(default_factory=list)  # the workbench steps the user confirmed

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GelBlotState:
        return cls(
            version=int(data.get("version", 1)),
            membrane=dict(data.get("membrane", {})),
            steps_done=[str(s) for s in data.get("steps_done", [])],
        )

    @classmethod
    def of(cls, membrane: Membrane, steps_done: Iterable[str] = ()) -> GelBlotState:
        return cls(membrane=membrane.to_dict(), steps_done=sorted(steps_done))

    def to_membrane(self) -> Membrane:
        if self.version != 1:
            raise ValueError(
                f"This workflow was saved by a newer Gel & Blot (format {self.version})."
            )
        return Membrane.from_dict(self.membrane)
