"""What every step's controls share: the base class, a section heading with help, timings.

Each stage's controls live in their own module (``prepare``, ``lanes_bands``,
``results``). A control that changes as you drag (the straighten angle,
the contrast, the sensitivity) shows the change at once and applies it
when you pause, so dragging, typing and the arrow keys all work alike.
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioHelpButton, BioSectionLabel
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ....analysis.session import BlotSession
from ..widgets import row

SETTLE_MS = 350


def section(title: str, help_text: str = "") -> QWidget:
    """A small heading over a group of controls, with a help (?) button when there's more to say."""
    widgets: list[QWidget] = [BioSectionLabel(title)]
    if help_text:
        help_button = BioHelpButton()
        help_button.setHelpText(help_text, title)
        widgets.append(help_button)
    return row(*widgets)


class StepControls(QWidget):
    """A step's controls. ``sync`` shows the session's current state in them."""

    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.syncing = False
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(8)

    def sync(self) -> None:
        """Show the session's state (most controls only act, so there is nothing to show)."""
