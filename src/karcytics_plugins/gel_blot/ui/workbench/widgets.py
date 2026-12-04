"""Small themed pieces the workbench's panes share: cards, pane headers, facts, placeholders."""

from __future__ import annotations

import re
from collections.abc import Callable

from karcytics_sdk.plugin import BioCaptionLabel, BioTableWidget, SecondaryButton
from karcytics_sdk.plugin.theme_fallback import Colors, theme_manager
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


def themed(template: str) -> str:
    """`template` with every ``{TOKEN}`` replaced by the current theme's colour."""
    return re.sub(r"\{([A-Z_]+)\}", lambda m: str(getattr(Colors, m.group(1))), template)


def caption(text: str = "") -> QLabel:
    """Quiet secondary text that is safe inside any card (its background stays transparent).

    The SDK's caption label paints the background of whatever frame style it
    sits in, which shows as a dark box inside a card.
    """
    label = QLabel(text)
    label.setWordWrap(True)
    theme_manager.apply_style(
        label, "color: {FG_SECONDARY}; font-size: 11px; background: transparent;"
    )
    return label


class StyledButton(SecondaryButton):
    """A secondary button with its own look, kept when the theme changes.

    The SDK button re-applies its standard style on every theme change, which
    would undo a style set from outside (padding then hides a small button's
    label), so the look is applied from the button's own theme hook.
    """

    _look = ""

    def set_look(self, template: str) -> None:
        """Use `template` (a QSS template with ``{TOKEN}`` colours) from now on."""
        self._look = template
        self._apply_theme_styles()

    def _apply_theme_styles(self) -> None:
        if not self._look:
            super()._apply_theme_styles()
            return
        self.setStyleSheet(themed(self._look))


def clear_layout(layout) -> None:
    """Remove every widget from `layout` now (not at the next event-loop turn)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget() if item is not None else None
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()


def make_table(headers: list[str], stretch: bool = True) -> BioTableWidget:
    """A read-only table with `headers`, whole rows selected, no row numbers."""
    table = BioTableWidget()
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    header = table.horizontalHeader()
    if stretch:
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    else:
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
    table.setEditTriggers(BioTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(BioTableWidget.SelectionBehavior.SelectRows)
    return table


def table_cell(text: str, number: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if number:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


def fit_rows(table: BioTableWidget, most: int = 320) -> None:
    """Size `table` to its rows, so the space under it goes to whatever comes next."""
    height = table.horizontalHeader().height() + 4
    height += sum(table.rowHeight(r) for r in range(table.rowCount()))
    table.setFixedHeight(min(height, most))


def fill_table(table: BioTableWidget, rows: list[list[str]], most: int = 320) -> None:
    """Put `rows` in `table` (numbers right-aligned after the first column) and fit it."""
    table.setRowCount(len(rows))
    for r, values in enumerate(rows):
        for c, text in enumerate(values):
            table.setItem(r, c, table_cell(text, number=c > 0))
    fit_rows(table, most)


def button(text: str, tip: str, run: Callable[[], object]) -> SecondaryButton:
    widget = SecondaryButton(text)
    widget.setToolTip(tip)
    widget.clicked.connect(lambda: run())
    return widget


def small_button(text: str, tip: str, run: Callable[[], object]) -> StyledButton:
    """A compact button (an arrow, "Change") that doesn't widen a narrow panel."""
    widget = StyledButton(text)
    widget.setToolTip(tip)
    widget.set_look(
        "QPushButton { padding: 2px 8px; font-size: 12px; color: {FG_PRIMARY}; "
        "background: {BG_MEDIUM}; border: 1px solid {BORDER}; border-radius: 6px; } "
        "QPushButton:hover { border-color: {ACCENT_PRIMARY}; }"
    )
    widget.clicked.connect(lambda: run())
    return widget


def row(*widgets: QWidget, stretch: bool = True) -> QWidget:
    """`widgets` side by side, left-aligned."""
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for widget in widgets:
        layout.addWidget(widget)
    if stretch:
        layout.addStretch()
    return holder


def grid(*widgets: QWidget, columns: int = 2) -> QWidget:
    """`widgets` in rows of `columns`, sharing the width (so a narrow panel never clips them)."""
    holder = QWidget()
    layout = QGridLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for i, widget in enumerate(widgets):
        layout.addWidget(widget, i // columns, i % columns)
    for c in range(columns):
        layout.setColumnStretch(c, 1)
    return holder


class Card(QFrame):
    """A rounded panel; `layout` holds its content."""

    def __init__(self, parent: QWidget | None = None, margins: int = 12) -> None:
        super().__init__(parent)
        self.setObjectName("GelBlotCard")
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(margins, margins - 2, margins, margins - 2)
        self.layout_.setSpacing(8)
        theme_manager.apply_style(
            self,
            "QFrame#GelBlotCard { background: {BG_DARK}; border: 1px solid {BORDER}; "
            "border-radius: 12px; }",
        )


class PaneHeader(QWidget):
    """A pane's bold title and a quieter line saying what it shows."""

    def __init__(self, title: str, note: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(1)
        self.title = QLabel(title)
        self.note = QLabel(note)
        self.note.setWordWrap(True)
        layout.addWidget(self.title)
        layout.addWidget(self.note)
        self.note.setVisible(bool(note))
        theme_manager.apply_style(self.title, "color: {FG_PRIMARY}; font-weight: 600;")
        theme_manager.apply_style(self.note, "color: {FG_SECONDARY}; font-size: 11px;")

    def set_note(self, note: str) -> None:
        self.note.setText(note)
        self.note.setVisible(bool(note))


class Facts(QWidget):
    """Label–value pairs in two columns, the values in a fixed-width font."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 4, 0, 0)
        self._grid.setHorizontalSpacing(14)
        self._grid.setVerticalSpacing(4)

    def set_facts(self, facts: list[tuple[str, str]]) -> None:
        clear_layout(self._grid)
        for r, (label, value) in enumerate(facts):
            name, shown = QLabel(label), QLabel(value)
            shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            shown.setWordWrap(True)
            theme_manager.apply_style(name, "color: {FG_SECONDARY};")
            theme_manager.apply_style(shown, "color: {FG_PRIMARY}; font-family: monospace;")
            self._grid.addWidget(name, r, 0, Qt.AlignmentFlag.AlignTop)
            self._grid.addWidget(shown, r, 1)
        self._grid.setColumnStretch(1, 1)


class Placeholder(QFrame):
    """What will appear here, and how to make it appear, in a dashed frame."""

    def __init__(self, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GelBlotPlaceholder")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.addStretch()
        self.title = QLabel(title)
        self.text = BioCaptionLabel(text)
        for label in (self.title, self.text):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addStretch()
        theme_manager.apply_style(
            self,
            "QFrame#GelBlotPlaceholder { border: 1px dashed {BORDER}; border-radius: 12px; "
            "background: transparent; }",
        )
        theme_manager.apply_style(self.title, "color: {FG_PRIMARY}; font-weight: 600;")

    def set_text(self, title: str, text: str) -> None:
        self.title.setText(title)
        self.text.setText(text)


class ComingCard(QFrame):
    """A note that a step or option arrives in a later phase, and what to do until then."""

    def __init__(self, phase: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GelBlotComing")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        title = QLabel(f"Coming in {phase}")
        body = QLabel(text)
        body.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(body)
        theme_manager.apply_style(
            self,
            "QFrame#GelBlotComing { border: 1px solid {ACCENT_PRIMARY}; border-radius: 10px; "
            "background: {BG_MEDIUM}; }",
        )
        theme_manager.apply_style(title, "color: {FG_PRIMARY}; font-weight: 600;")
        theme_manager.apply_style(body, "color: {FG_SECONDARY};")
