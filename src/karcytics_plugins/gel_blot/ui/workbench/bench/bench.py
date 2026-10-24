"""The bench: the canvas in the middle and every aligned view around it, in one grid.

┌───────┬─────────────────┬──────────┬────────────┐
│       │ plan header     │          │            │
├───────┼─────────────────┼──────────┼────────────┤
│ ruler │ blot canvas     │ targets  │ lane trace │
├───────┼─────────────────┼──────────┼────────────┤
│       │ results strip   │          │ readout    │
└───────┴─────────────────┴──────────┴────────────┘
"""

from __future__ import annotations

from karcytics_sdk.plugin import BioCaptionLabel
from karcytics_sdk.plugin.theme_fallback import theme_manager
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from .blot_canvas import BlotCanvas
from .column_views import PlanHeader, ResultsStrip
from .lane_axis import LaneAxis
from .selection import Selection
from .side_views import LaneTraceView, SizeRuler, TargetColumn

GESTURES = (
    ("Click", "Select a lane or band"),
    ("Drag a dashed line", "Move a lane edge (Lanes step)"),
    ("Double-click in a lane", "Add a band there"),
    ("Shift + drag in a lane", "Integrate exactly the rows you drag over"),
    ("Right-click", "Split, merge or gap lanes; delete a band"),
    ("Wheel / Ctrl + drag", "Zoom / pan; every aligned view follows"),
    ("Ctrl+Z / Ctrl+Shift+Z", "Undo / redo"),
    ("?", "Show or hide this list"),
)


class ShortcutsOverlay(QLabel):
    """The gesture list, shown over the canvas with "?"."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        rows = "".join(f"<tr><td><b>{g}</b>&nbsp;&nbsp;</td><td>{a}</td></tr>" for g, a in GESTURES)
        self.setText(f"<table cellpadding='3'>{rows}</table>")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
        theme_manager.apply_style(
            self,
            "background: {BG_DARKEST}; color: {FG_PRIMARY}; border: 1px solid {BORDER}; "
            "border-radius: 8px; padding: 12px;",
        )

    def toggle(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect().adjusted(40, 40, -40, -40))
        self.setVisible(not self.isVisible())
        self.raise_()


class Bench(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.selection = Selection(self)
        self.canvas = BlotCanvas()
        self.axis = LaneAxis(self.canvas, self)
        self.canvas.view_changed.connect(self.axis.changed)
        self.header = PlanHeader(self.axis)
        self.ruler = SizeRuler(self.axis)
        self.targets = TargetColumn(self.axis)
        self.trace = LaneTraceView(self.axis)
        self.strip = ResultsStrip(self.axis)
        self.readout = BioCaptionLabel("")
        self.readout.setWordWrap(True)
        self.readout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.shortcuts = ShortcutsOverlay(self.canvas)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        grid.addWidget(self.header, 0, 0, 1, 2)
        grid.addWidget(self.ruler, 1, 0)
        grid.addWidget(self.canvas, 1, 1)
        grid.addWidget(self.targets, 1, 2)
        grid.addWidget(self.trace, 1, 3)
        grid.addWidget(self.strip, 2, 0, 1, 2)
        grid.addWidget(self.readout, 2, 2, 1, 2)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(1, 1)
