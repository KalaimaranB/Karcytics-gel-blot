"""The stage panel: what to do now, the one main action, the settings, and what needs attention.

Every stage page has the same shape, top to bottom:

1. one plain sentence saying what to check or do;
2. the stage's main action;
3. its own controls (rotate, the plan tools, the normalisation choices …);
4. a box per method family: the method, its basic settings, *Advanced*,
   "Powered by" with the paper, reset and "save as my defaults";
5. the stage's issues, each with a *Fix* button where one exists.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from karcytics_sdk.plugin import (
    BioCaptionLabel,
    BioComboBox,
    BioScrollArea,
    BioSectionLabel,
    CitationLabel,
    ParamsForm,
    PrimaryButton,
    SecondaryButton,
)
from karcytics_sdk.plugin.io import PluginConfig
from karcytics_sdk.plugin.theme_fallback import theme_manager
from karcytics_sdk.plugin.timing import Debouncer
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from ...analysis.derive import REGISTRIES
from ...analysis.pipeline import FAMILY_STAGE, Stage
from ...analysis.qc import Issue, Severity
from ...analysis.session import BlotSession

#: Edits to a setting are applied this long after the last keystroke.
APPLY_DELAY_MS = 350

FAMILY_TITLES = {
    "lanes": "Lane finder",
    "background": "Background",
    "bands": "Band finder",
    "integrate": "Integration",
    "normalize": "Normalisation",
}

_SEVERITY_TOKEN = {Severity.ERROR: "ACCENT_DANGER", Severity.WARNING: "ACCENT_WARNING"}
_SEVERITY_GLYPH = {Severity.INFO: "ⓘ", Severity.WARNING: "!", Severity.ERROR: "✕"}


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
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()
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


class IssuesList(QWidget):
    """The stage's problems in plain words, each with its fix when there is one."""

    def __init__(self, on_fix: Callable[[str], object], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_fix = on_fix
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 6, 0, 0)

    def show_issues(self, issues: list[Issue]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()
        if not issues:
            return
        self._layout.addWidget(BioSectionLabel("Check"))
        for issue in issues:
            row = QHBoxLayout()
            text = QLabel(f"{_SEVERITY_GLYPH[issue.severity]}  {issue.message}")
            text.setWordWrap(True)
            token = _SEVERITY_TOKEN.get(issue.severity, "FG_SECONDARY")
            theme_manager.apply_style(text, "color: {" + token + "};")
            row.addWidget(text, 1)
            if issue.fix:
                button = SecondaryButton("Fix")
                button.clicked.connect(lambda _=False, fix=issue.fix: self._on_fix(fix))
                row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
            holder = QWidget()
            holder.setLayout(row)
            self._layout.addWidget(holder)


class StagePage(QWidget):
    """One stage: instruction, main action, its own controls, its method boxes, its issues."""

    def __init__(
        self,
        session: BlotSession,
        stage: Stage,
        instruction: str,
        action: tuple[str, Callable[[], object]] | None,
        extras: QWidget | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self.stage = stage
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        self.instruction = QLabel(instruction)
        self.instruction.setWordWrap(True)
        layout.addWidget(self.instruction)
        if action is not None:
            label, run = action
            self.action = PrimaryButton(label)
            self.action.clicked.connect(lambda: run())
            layout.addWidget(self.action)
        self.extras = extras
        if extras is not None:
            layout.addWidget(extras)
        self.boxes = [MethodBox(session, f) for f, s in FAMILY_STAGE.items() if s == stage]
        for box in self.boxes:
            layout.addWidget(box)
        self.issues = IssuesList(session.apply_fix)
        layout.addWidget(self.issues)
        layout.addStretch()
        theme_manager.apply_style(self.instruction, "color: {FG_PRIMARY}; font-size: 13px;")

    def sync(self) -> None:
        # The stage's own controls show session state too.
        sync_extras = getattr(self.extras, "sync", None)
        if callable(sync_extras):
            sync_extras()
        for box in self.boxes:
            box.sync()
        self.issues.show_issues([i for i in self._session.issues() if i.stage == self.stage])


class StagePanel(QStackedWidget):
    """A scrollable page per stage; the stage rail picks which one shows."""

    def __init__(self, pages: list[StagePage], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pages = pages
        for page in pages:
            scroll = BioScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.addWidget(scroll)
        self.setMinimumWidth(300)

    def show_stage(self, index: int) -> None:
        self.setCurrentIndex(index)
        self.pages[index].sync()

    def sync(self) -> None:
        self.pages[self.currentIndex()].sync()
