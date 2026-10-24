"""What the user chose for the Compare, Figure and Export views, shared by each view and its guide.

The guide's controls write here and emit ``changed``; the view reads it.
None of it is part of the membrane: it changes how results are shown and
written, never a number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ....analysis.export import AVAILABLE, ExportKind

ERROR_BARS = ("SD", "SEM", "95% CI")


def toggled(members: set, item: object, on: bool) -> None:
    """Add `item` to `members` when `on`, otherwise take it out."""
    if on:
        members.add(item)
    else:
        members.discard(item)


@dataclass
class CompareChoices:
    target: str = ""
    reference: str = ""  # a group label; "" for the first group
    error: str = "95% CI"
    dots: bool = True


@dataclass
class FigureChoices:
    hidden: set[str] = field(default_factory=set)  # proteins left out
    ladder: bool = False  # show the ladder lane


@dataclass
class ExportChoices:
    kinds: set[ExportKind] = field(
        default_factory=lambda: {ExportKind.WORKBOOK, ExportKind.METHODS, ExportKind.WORKFLOW}
    )
    folder: str = ""
    stem: str = ""

    @property
    def ready(self) -> set[ExportKind]:
        """The chosen exports that can be made today."""
        return self.kinds & AVAILABLE

    def default_folder(self, image_path: str) -> str:
        return self.folder or str(Path(image_path).parent / "exports")


class ViewChoices(QObject):
    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.compare = CompareChoices()
        self.figure = FigureChoices()
        self.export = ExportChoices()
