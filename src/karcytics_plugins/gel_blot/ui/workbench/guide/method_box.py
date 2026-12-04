"""A method family's box: the method, its settings with help, what it's based on, and defaults."""

from __future__ import annotations

from typing import Any

from karcytics_sdk.plugin import (
    BioCaptionLabel,
    BioComboBox,
    BioSectionLabel,
    CitationLabel,
    ParamsForm,
    SecondaryButton,
)
from karcytics_sdk.plugin.io import PluginConfig
from karcytics_sdk.plugin.timing import Debouncer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ....analysis.derive import REGISTRIES
from ....analysis.session import BlotSession

#: Edits to a setting are applied this long after the last keystroke.
APPLY_DELAY_MS = 350

FAMILY_TITLES = {
    "lanes": "Lane finder",
    "background": "Background",
    "bands": "Band finder",
    "integrate": "Integration",
    "normalize": "Normalisation",
}


def defaults_store() -> PluginConfig:
    return PluginConfig("gel_blot")


def my_defaults() -> dict[str, dict[str, Any]]:
    """The user's saved method and settings per family ({family: {"method", "params"}})."""
    return dict(defaults_store().get("my_defaults", {}) or {})


class MethodBox(QFrame):
    """One method family: pick the method, set its parameters, see what it is based on."""

    def __init__(self, session: BlotSession, family: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session = session
        self._family = family
        self._registry = REGISTRIES[family]
        self._syncing = False
        self._apply = Debouncer(self._apply_now)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.addWidget(BioSectionLabel(FAMILY_TITLES[family]))
        self.combo = BioComboBox()
        for method in self._registry.methods():
            self.combo.addItem(method.label, method.id)
        self.combo.setVisible(len(self._registry.methods()) > 1)
        self.combo.currentIndexChanged.connect(self._on_method_changed)
        layout.addWidget(self.combo)
        self.summary = BioCaptionLabel("")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.form = ParamsForm()
        self.form.changed.connect(
            lambda: None if self._syncing else self._apply.trigger(APPLY_DELAY_MS)
        )
        layout.addWidget(self.form)
        self._citation_slot = QVBoxLayout()
        layout.addLayout(self._citation_slot)
        buttons = QHBoxLayout()
        self.btn_reset = SecondaryButton("Reset")
        self.btn_reset.setToolTip("Put this method's settings back to their defaults.")
        self.btn_reset.clicked.connect(self.form.reset_to_defaults)
        self.btn_save = SecondaryButton("Save as my defaults")
        self.btn_save.setToolTip("Use this method and these settings for every new blot.")
        self.btn_save.clicked.connect(self._save_defaults)
        buttons.addWidget(self.btn_reset)
        buttons.addWidget(self.btn_save)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.sync()

    def sync(self) -> None:
        """Show the session's current method and settings."""
        method, params = self._session.method(self._family)
        self._syncing = True
        try:
            self.combo.setCurrentIndex(max(0, self.combo.findData(method.id)))
            self._show_method(method)
            self.form.set_display_values(params)
        finally:
            self._syncing = False

    def _show_method(self, method: Any) -> None:
        self.summary.setText(method.summary)
        self.form.set_params(method.parameters())
        while self._citation_slot.count():
            item = self._citation_slot.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        if method.citations:
            self._citation_slot.addWidget(CitationLabel(method.label, method.citations))
        has_params = bool(method.parameters())
        self.btn_reset.setVisible(has_params)
        # Nothing to remember when there is neither a choice of method nor a setting.
        self.btn_save.setVisible(has_params or len(self._registry.methods()) > 1)

    def _on_method_changed(self) -> None:
        if self._syncing:
            return
        method = self._registry.get(self.combo.currentData())
        self._show_method(method)
        self._apply_now()

    def _apply_now(self) -> None:
        self._session.set_choice(self._family, self.combo.currentData(), self.form.values())

    def _save_defaults(self) -> None:
        store = defaults_store()
        saved = my_defaults()
        saved[self._family] = {"method": self.combo.currentData(), "params": self.form.values()}
        store.set("my_defaults", saved)
        store.save()
