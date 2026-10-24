"""The step's checklist: what is already right, what still needs the user, each with its fix."""

from __future__ import annotations

from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from ....analysis.steps import Item, Mark
from ..widgets import clear_layout

_GLYPH = {Mark.OK: "✓", Mark.WARN: "!", Mark.INFO: "i"}
_TOKEN = {Mark.OK: "ACCENT_SUCCESS", Mark.WARN: "ACCENT_WARNING", Mark.INFO: "FG_SECONDARY"}
DOT = 16


class ChecklistView(QWidget):
    fix_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(8)
        self._grid.setVerticalSpacing(5)
        self._shown: list[Item] = []

    def set_items(self, items: list[Item]) -> None:
        if items == self._shown:
            return
        self._shown = list(items)
        clear_layout(self._grid)
        for r, item in enumerate(items):
            dot = QLabel(_GLYPH[item.mark])
            dot.setFixedSize(DOT, DOT)
            dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            token = _TOKEN[item.mark]
            theme_manager.apply_style(
                dot,
                f"color: {{{token}}}; border: 1px solid {{{token}}}; border-radius: {DOT // 2}px; "
                "font-size: 10px; font-weight: 700;",
            )
            fix = (
                f' &nbsp;<a href="{item.fix}" style="text-decoration:none; color:{Colors.ACCENT_PRIMARY}"><b>{item.fix_label}</b></a>'
                if item.fix and item.fix_label
                else ""
            )
            text = QLabel(f"{item.text}{fix}")
            text.setWordWrap(True)
            text.setTextFormat(Qt.TextFormat.RichText)
            text.linkActivated.connect(self.fix_requested)
            theme_manager.apply_style(text, "color: {FG_PRIMARY};")
            self._grid.addWidget(dot, r, 0, Qt.AlignmentFlag.AlignTop)
            self._grid.addWidget(text, r, 1)
        self._grid.setColumnStretch(1, 1)
