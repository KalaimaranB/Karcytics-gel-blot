"""The "Use the new workbench (preview)" switch, shown in both panels' Preferences."""

from __future__ import annotations

from typing import Any

from karcytics_sdk.plugin import BioCaptionLabel, HeaderLabel
from karcytics_sdk.plugin.io import PluginConfig
from PySide6.QtWidgets import QCheckBox, QVBoxLayout, QWidget

PREVIEW_KEY = "workbench_preview"


def workbench_enabled() -> bool:
    return bool(PluginConfig("gel_blot").get(PREVIEW_KEY, False))


def set_workbench_enabled(on: bool) -> None:
    config = PluginConfig("gel_blot")
    config.set(PREVIEW_KEY, bool(on))
    config.save()


class WorkbenchPreferencesPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(HeaderLabel("Workbench"))
        self.checkbox = QCheckBox("Use the new workbench (preview)")
        self.checkbox.setChecked(workbench_enabled())
        self.checkbox.toggled.connect(set_workbench_enabled)
        layout.addWidget(self.checkbox)
        caption = BioCaptionLabel(
            "The new workbench shows lanes, bands and results together on the blot, step by step. "
            "It replaces the wizard once it can do everything the wizard does. "
            "Takes effect the next time Gel & Blot opens."
        )
        caption.setWordWrap(True)
        layout.addWidget(caption)
        layout.addStretch()


def add_page(dialog: Any) -> None:
    """Add the Workbench page to a Preferences dialog."""
    dialog.add_page("Workbench", WorkbenchPreferencesPage(dialog))
