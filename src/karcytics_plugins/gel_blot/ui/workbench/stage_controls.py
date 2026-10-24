"""Each stage's own controls, under its instruction: the parts a method box can't express.

Images: turn, mirror, straighten, invert, contrast, crop and exclude tools.
Lanes: the loading-plan tools (paste, import, export, factors).
Normalize: the loading control, the control lane, the results table and exports.
Every control calls a session command; nothing here edits the membrane.
"""

from __future__ import annotations

from collections.abc import Callable

from karcytics_sdk.plugin import (
    BioCaptionLabel,
    BioComboBox,
    BioDoubleSpinBox,
    BioSectionLabel,
    BioTableWidget,
    BioToggleButton,
    SecondaryButton,
    repopulate_combo,
    show_toast,
)
from karcytics_sdk.plugin.dialogs import get_save_path, get_text, show_error
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QSlider,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...analysis.model.image import DisplayRange
from ...analysis.model.membrane import Normalization
from ...analysis.model.plan import LoadingPlan
from ...analysis.session import BlotSession
from .bench.blot_canvas import Tool

_SLIDER_STEPS = 1000


def _row(*widgets: QWidget) -> QWidget:
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return holder


def _button(text: str, tip: str, run: Callable[[], object]) -> SecondaryButton:
    button = SecondaryButton(text)
    button.setToolTip(tip)
    button.clicked.connect(lambda: run())
    return button


class ImageControls(QWidget):
    """Orientation, contrast and the drag tools of the Images stage."""

    def __init__(
        self, session: BlotSession, set_tool: Callable[[Tool], None], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._set_tool = set_tool
        self._syncing = False
        images = session.images
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(BioSectionLabel("Orientation"))
        layout.addWidget(
            _row(
                _button("⟲ 90°", "Turn anticlockwise", lambda: images.turn(1)),
                _button("⟳ 90°", "Turn clockwise", lambda: images.turn(3)),
                _button("⇋", "Mirror left to right", lambda: images.flip(True)),
                _button("⇵", "Mirror top to bottom", lambda: images.flip(False)),
            )
        )
        self.angle = BioDoubleSpinBox()
        self.angle.setRange(-45, 45)
        self.angle.setSingleStep(0.25)
        self.angle.setDecimals(2)
        self.angle.setSuffix("°")
        self.angle.setToolTip("Turn the image a little so the bands run level.")
        self.angle.editingFinished.connect(lambda: images.straighten(self.angle.value()))
        layout.addWidget(
            _row(
                BioCaptionLabel("Straighten"),
                self.angle,
                _button("Auto", "Find the tilt automatically", images.auto_orient),
            )
        )
        self.dark = BioToggleButton("Bands are dark")
        self.dark.setToolTip(
            "Which way the signal runs. Usually detected correctly; switch it if bands read as background."
        )
        self.dark.toggled.connect(lambda on: None if self._syncing else images.set_dark_bands(on))
        layout.addWidget(self.dark)

        layout.addWidget(BioSectionLabel("Contrast (display only)"))
        self.low, self.high = QSlider(Qt.Orientation.Horizontal), QSlider(Qt.Orientation.Horizontal)
        for slider, value in ((self.low, 0), (self.high, _SLIDER_STEPS)):
            slider.setRange(0, _SLIDER_STEPS)
            slider.setValue(value)
            slider.sliderReleased.connect(self._apply_contrast)
        grid = QGridLayout()
        grid.addWidget(BioCaptionLabel("Black at"), 0, 0)
        grid.addWidget(self.low, 0, 1)
        grid.addWidget(BioCaptionLabel("White at"), 1, 0)
        grid.addWidget(self.high, 1, 1)
        holder = QWidget()
        holder.setLayout(grid)
        layout.addWidget(holder)
        layout.addWidget(
            BioCaptionLabel("Contrast only changes how the image looks, never a number.")
        )

        layout.addWidget(BioSectionLabel("Regions"))
        self.crop = BioToggleButton("Draw crop")
        self.crop.setToolTip("Drag a box around the part of the membrane to measure.")
        self.exclude = BioToggleButton("Exclude a region")
        self.exclude.setToolTip("Drag a box over dust, a bubble or a blotch to keep it out.")
        self.crop.toggled.connect(lambda on: self._tool_toggled(Tool.CROP, on))
        self.exclude.toggled.connect(lambda on: self._tool_toggled(Tool.EXCLUDE, on))
        layout.addWidget(_row(self.crop, self.exclude))
        layout.addWidget(
            _row(
                _button("Clear crop", "Measure the whole image again", lambda: images.crop(None)),
                _button(
                    "Clear exclusions", "Remove every excluded region", images.clear_exclusions
                ),
            )
        )

    def _tool_toggled(self, tool: Tool, on: bool) -> None:
        other = self.exclude if tool == Tool.CROP else self.crop
        if on:
            other.setChecked(False)
        self._set_tool(tool if on else Tool.SELECT)

    def release_tools(self) -> None:
        self.crop.setChecked(False)
        self.exclude.setChecked(False)

    def _apply_contrast(self) -> None:
        low, high = self.low.value() / _SLIDER_STEPS, self.high.value() / _SLIDER_STEPS
        if high <= low:
            high = min(1.0, low + 0.01)
        self._session.images.set_display(DisplayRange(low, high))

    def sync(self) -> None:
        entry = self._session.membrane.image
        if entry is None:
            return
        self._syncing = True
        try:
            self.angle.setValue(entry.orientation.angle)
            self.dark.setChecked(bool(entry.orientation.dark_bands))
            self.low.setValue(round(entry.display.low * _SLIDER_STEPS))
            self.high.setValue(round(entry.display.high * _SLIDER_STEPS))
        finally:
            self._syncing = False


class PlanControls(QWidget):
    """Loading-plan tools: paste from a spreadsheet, CSV in and out, factor rows."""

    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session = session
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(BioSectionLabel("Loading plan"))
        layout.addWidget(
            BioCaptionLabel(
                "Name the lanes in the rows above the blot (click a cell). Or copy the plan from a "
                "spreadsheet, one row per lane or one column per lane, and paste it here."
            )
        )
        layout.addWidget(
            _row(
                _button("Paste plan", "Paste a plan copied from a spreadsheet", self._paste),
                _button("Import CSV…", "Read a plan from a CSV file", self._import),
            )
        )
        layout.addWidget(_row(_button("Export CSV…", "Save this plan as a CSV file", self._export)))
        layout.addWidget(
            _row(
                _button("+ Factor…", "Add a row such as Treatment or Genotype", self._add_factor),
                _button(
                    "Fill…", "Fill a factor with a repeating pattern such as − + − +", self._fill
                ),
            )
        )

    @property
    def _plan(self) -> LoadingPlan:
        return self._session.membrane.plan

    def _paste(self) -> None:
        text = QApplication.clipboard().text()
        plan = LoadingPlan.from_text(text) if text.strip() else LoadingPlan()
        if not len(plan):
            show_toast("The clipboard holds no table to paste.", window=self.window())
            return
        self._session.set_plan(plan, "Paste loading plan")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import loading plan", "", "CSV files (*.csv *.tsv *.txt)"
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig") as handle:
                plan = LoadingPlan.from_text(handle.read())
        except (OSError, UnicodeDecodeError) as exc:
            show_error(self, "Import failed", f"Could not read {path}:\n{exc}")
            return
        self._session.set_plan(plan, "Import loading plan")

    def _export(self) -> None:
        path = get_save_path(self, "Export loading plan", "loading_plan.csv", "CSV files (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(self._plan.to_csv())

    def _add_factor(self) -> None:
        name = get_text(self, "Add a factor", "Factor (e.g. Treatment, Genotype, Time):")
        if name and name.strip():
            plan = self._plan.resized(max(len(self._plan), len(self._session.membrane.lanes)))
            self._session.set_plan(plan.with_factor(name.strip()), "Add factor")

    def _fill(self) -> None:
        factor = get_text(
            self, "Fill a factor", "Factor:", (self._plan.factor_names or ("Treatment",))[-1]
        )
        if not factor:
            return
        levels = get_text(self, "Fill a factor", "Levels, in order, separated by commas:", "−, +")
        if not levels:
            return
        block = get_text(self, "Fill a factor", "Lanes in a row with the same level:", "1")
        size = int(block) if block and block.strip().isdigit() else 1
        plan = self._plan.resized(max(len(self._plan), len(self._session.membrane.lanes)))
        values = tuple(v.strip() for v in levels.split(",") if v.strip())
        self._session.set_plan(plan.filled(factor.strip(), values, size), "Fill factor")


class NormalizeControls(QWidget):
    """The loading control, the control lane, the results table and its exports."""

    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session = session
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.loading = BioComboBox()
        self.loading.setToolTip(
            "The housekeeping protein (β-actin, GAPDH, …) each lane is divided by."
        )
        self.control = BioComboBox()
        self.control.setToolTip("Fold changes compare each lane with this one, target by target.")
        for combo in (self.loading, self.control):
            combo.currentIndexChanged.connect(self._apply)
        grid = QGridLayout()
        grid.addWidget(BioCaptionLabel("Loading control"), 0, 0)
        grid.addWidget(self.loading, 0, 1)
        grid.addWidget(BioCaptionLabel("Control lane"), 1, 0)
        grid.addWidget(self.control, 1, 1)
        holder = QWidget()
        holder.setLayout(grid)
        layout.addWidget(holder)
        layout.addWidget(BioSectionLabel("Results"))
        self.table = BioTableWidget()
        self.table.setMinimumHeight(220)
        self.table.setEditTriggers(BioTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)
        layout.addWidget(
            _row(
                _button("Export CSV…", "Save the results table", lambda: self._export("csv")),
                _button(
                    "Export Excel…", "Save the results table as .xlsx", lambda: self._export("xlsx")
                ),
            )
        )

    def _apply(self) -> None:
        if self._syncing:
            return
        control = self.control.currentData()
        self._session.set_normalization(
            Normalization(
                loading_target=self.loading.currentData() or "",
                control_lane=control if control is not None and control >= 0 else None,
            )
        )

    def sync(self) -> None:
        m = self._session.membrane
        self._syncing = True
        try:
            items = [("None (report signal as measured)", "")] + [
                (t.name, t.name) for t in m.targets
            ]
            repopulate_combo(self.loading, items, restore_data=m.normalization.loading_target)
            lanes = [("None", -1)] + [(m.plan.lane_name(i), i) for i in range(len(m.lanes))]
            current = m.normalization.control_lane
            repopulate_combo(self.control, lanes, restore_data=-1 if current is None else current)
        finally:
            self._syncing = False
        self._fill_table()

    def _fill_table(self) -> None:
        frame = self._session.results().frame
        first = ["lane", "lane_name", "target", "fold_change", "normalized", "area", "loading"]
        shown = first + [c for c in frame.columns if c not in (*first, "named", "kind")]
        self.table.setColumnCount(len(shown))
        self.table.setHorizontalHeaderLabels([c.replace("_", " ").capitalize() for c in shown])
        self.table.setRowCount(len(frame))
        for r, row in enumerate(frame[shown].itertuples(index=False)):
            for c, value in enumerate(row):
                text = f"{value:.4g}" if isinstance(value, float) else str(value)
                if shown[c] == "lane":
                    text = str(int(value) + 1)
                self.table.setItem(r, c, QTableWidgetItem(text))

    def _export(self, kind: str) -> None:
        frame = self._session.results().frame.drop(columns=["named"], errors="ignore")
        frame = frame.assign(lane=frame["lane"] + 1) if not frame.empty else frame
        path = get_save_path(
            self,
            "Export results",
            f"results.{kind}",
            "Excel (*.xlsx)" if kind == "xlsx" else "CSV (*.csv)",
        )
        if not path:
            return
        try:
            if kind == "xlsx":
                frame.to_excel(path, index=False, sheet_name="Results")
            else:
                frame.to_csv(path, index=False)
        except OSError as exc:
            show_error(self, "Export failed", f"Could not write {path}:\n{exc}")
            return
        show_toast(f"Saved {path}", window=self.window())
