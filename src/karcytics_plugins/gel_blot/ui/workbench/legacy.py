"""The wizard panel, plus the Preferences page that turns the workbench preview on.

Kept apart from ``gel_blot_panel.py`` so the wizard's own file is left as
it is until the parity gate (3.10) deletes it.
"""

from __future__ import annotations

from typing import Any

from ..gel_blot_panel import GelBlotPanel
from . import preferences


class WizardPanel(GelBlotPanel):
    def populate_preferences(self, dialog: Any) -> None:
        super().populate_preferences(dialog)
        preferences.add_page(dialog)
