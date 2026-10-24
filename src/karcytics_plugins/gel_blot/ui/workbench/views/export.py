"""Export: pick what to write (or a preset), and see the workbook before it's written."""

from __future__ import annotations

import pandas as pd
from karcytics_sdk.plugin import BioCaptionLabel, BioTableWidget, BioToggleButton, SecondaryButton
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ....analysis import export
from ....analysis.session import BlotSession
from ..widgets import Card, PaneHeader
from .options import ViewChoices, toggled

PREVIEW_ROWS = 50


class ExportCard(QFrame):
    """One export: tick it to include it. Ones that arrive later are shown, greyed."""

    toggled = Signal(object, bool)  # ExportKind, on

    def __init__(self, option: export.ExportOption, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.option = option
        self.setObjectName("GelBlotExport")
        self.check = QCheckBox(option.title)
        self.check.setEnabled(not option.coming)
        self.check.toggled.connect(lambda on: self.toggled.emit(option.kind, on))
        text = BioCaptionLabel(option.description)
        text.setWordWrap(True)
        formats = QLabel(
            "  ".join(option.formats) + (f"   ·   {option.coming}" if option.coming else "")
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)
        layout.addWidget(self.check)
        layout.addWidget(text)
        layout.addWidget(formats)
        theme_manager.apply_style(
            formats, "color: {ACCENT_PRIMARY}; font-size: 11px; font-weight: 600;"
        )
        self.setEnabled(not option.coming)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.check.isEnabled():
            self.check.toggle()
        super().mouseReleaseEvent(event)

    def show_state(self, on: bool) -> None:
        self.check.blockSignals(True)
        self.check.setChecked(on)
        self.check.blockSignals(False)
        border = "{ACCENT_PRIMARY}" if on else "{BORDER}"
        background = "{BG_MEDIUM}" if on else "{BG_DARK}"
        theme_manager.apply_style(
            self,
            f"QFrame#GelBlotExport {{ border: 1px solid {border}; border-radius: 12px; background: {background}; }}",
        )


class ExportView(QWidget):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.choices = choices
        presets = Card()
        line = QHBoxLayout()
        line.addWidget(QLabel("<b>Presets</b>"))
        for name in export.PRESETS:
            b = SecondaryButton(name)
            b.setToolTip(
                ", ".join(o.title for o in export.OPTIONS if o.kind in export.PRESETS[name])
            )
            b.clicked.connect(lambda _=False, n=name: self._preset(n))
            line.addWidget(b)
        line.addStretch()
        self.count = QLabel("")
        line.addWidget(self.count)
        presets.layout_.addLayout(line)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards: list[ExportCard] = []
        for i, option in enumerate(export.OPTIONS):
            card = ExportCard(option)
            card.toggled.connect(self._include)
            grid.addWidget(card, i // 3, i % 3)
            self.cards.append(card)

        preview = Card()
        head = QHBoxLayout()
        head.addWidget(PaneHeader("Preview · Excel workbook", ""))
        self.sheet_buttons: dict[str, BioToggleButton] = {}
        for name in ("Results", "Groups", "Bands", "Lanes", "Methods", "QC"):
            sheet = BioToggleButton(name)
            sheet.clicked.connect(lambda _=False, n=name: self._show_sheet(n))
            self.sheet_buttons[name] = sheet
            head.addWidget(sheet)
        head.addStretch()
        preview.layout_.addLayout(head)
        self.table = BioTableWidget()
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(BioTableWidget.EditTrigger.NoEditTriggers)
        preview.layout_.addWidget(self.table, 1)
        self._sheet = "Results"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(presets)
        layout.addLayout(grid)
        layout.addWidget(preview, 1)
        choices.changed.connect(self._show_choices)

    def _preset(self, name: str) -> None:
        self.choices.export.kinds = set(export.PRESETS[name]) & export.AVAILABLE
        self.choices.changed.emit()

    def _include(self, kind: export.ExportKind, on: bool) -> None:
        toggled(self.choices.export.kinds, kind, on)
        self.choices.changed.emit()

    def _show_choices(self) -> None:
        kinds = self.choices.export.ready
        for card in self.cards:
            card.show_state(card.option.kind in kinds)
        self.count.setText(f"{len(kinds)} selected")

    def _show_sheet(self, name: str) -> None:
        self._sheet = name
        for sheet, b in self.sheet_buttons.items():
            b.setChecked(sheet == name)
        frame = export.workbook(self.session).get(name, pd.DataFrame())
        shown = frame.head(PREVIEW_ROWS)
        self.table.clear()
        self.table.setColumnCount(len(shown.columns))
        self.table.setHorizontalHeaderLabels([str(c) for c in shown.columns])
        self.table.setRowCount(len(shown))
        for r, values in enumerate(shown.itertuples(index=False)):
            for c, value in enumerate(values):
                text = f"{value:.4g}" if isinstance(value, float) else str(value)
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()

    def refresh(self) -> None:
        self._show_choices()
        self._show_sheet(self._sheet)
