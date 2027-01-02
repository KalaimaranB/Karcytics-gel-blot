"""Controls for the Lanes and Bands steps: lanes, samples, bands, proteins, sizes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial

from karcytics_sdk.plugin import (
    BioCaptionLabel,
    BioComboBox,
    BioSpinBox,
    BioTableWidget,
    show_toast,
)
from karcytics_sdk.plugin.dialogs import get_save_path, get_text, show_error
from karcytics_sdk.plugin.timing import Debouncer
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHeaderView,
    QSlider,
    QTableWidgetItem,
    QWidget,
)

from ....analysis.model.bands import Target, TargetRole
from ....analysis.model.geometry import MIN_LANE_WIDTH
from ....analysis.model.plan import LoadingPlan
from ....analysis.session import BlotSession
from ..widgets import ComingCard, button, row, small_button
from .controls import SETTLE_MS, StepControls, section

# ── Lanes ────────────────────────────────────────────────────────────────


class LaneControls(StepControls):
    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            section("How many lanes?", "Set this and the lanes are found again to match.")
        )
        self.count = BioSpinBox()
        self.count.setRange(1, 60)
        self._apply = Debouncer(lambda: session.lanes.find_count(self.count.value()))
        self.count.valueChanged.connect(
            lambda _v: None if self.syncing else self._apply.trigger(SETTLE_MS)
        )
        self.box.addWidget(
            row(
                self.count,
                button("Find lanes again", "Find the lanes from scratch", session.lanes.find),
            )
        )
        self.box.addWidget(
            section(
                "Lane width",
                "Every lane is the same width, so each band is measured over as many columns as "
                "the same band in the next lane. Make it as wide as the widest band, but not into "
                "the next lane. Dragging any lane's edge on the blot sets it too.",
            )
        )
        self.lane_width = BioSpinBox()
        self.lane_width.setRange(MIN_LANE_WIDTH, 2000)
        self.lane_width.setSuffix(" px")
        self.lane_width.setAccessibleName("Lane width")
        self._apply_width = Debouncer(lambda: session.lanes.set_width(self.lane_width.value()))
        self.lane_width.valueChanged.connect(
            lambda _v: None if self.syncing else self._apply_width.trigger(SETTLE_MS)
        )
        self.box.addWidget(row(self.lane_width))

    def sync(self) -> None:
        self.syncing = True
        try:
            lanes = self.session.membrane.lanes
            self.count.setValue(len(lanes))
            self.lane_width.setValue(lanes.width or MIN_LANE_WIDTH)
        finally:
            self.syncing = False


class SampleControls(StepControls):
    """Fill the loading plan fast: paste, import, export, factors."""

    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            section(
                "Fill in fast",
                "Copy the plan from a spreadsheet, one row per lane or one column per lane, with "
                "a header (Name, Kind, your factors, Replicate), and paste it.",
            )
        )
        self.box.addWidget(
            row(
                button(
                    "Paste from spreadsheet",
                    "Paste a plan copied from Excel or Sheets",
                    self._paste,
                ),
            )
        )
        self.box.addWidget(
            row(
                button("Import CSV…", "Read a plan from a CSV file", self._import),
                button("Export CSV…", "Save this plan as a CSV file", self._export),
            )
        )
        self.box.addWidget(
            section(
                "Factors",
                "What differs between lanes: a treatment, time, dose or genotype. Compare makes "
                "a group from each combination of levels.",
            )
        )
        self.factors = BioCaptionLabel("")
        self.factors.setWordWrap(True)
        self.box.addWidget(self.factors)
        self.box.addWidget(
            row(
                button("+ Factor…", "Add a row such as Treatment or Genotype", self._add_factor),
                button(
                    "Fill…", "Fill a factor with a repeating pattern such as − + − +", self._fill
                ),
            )
        )

    def sync(self) -> None:
        names = self.session.membrane.plan.factor_names
        self.factors.setText(", ".join(names) if names else "None yet.")

    def _paste(self) -> None:
        text = QApplication.clipboard().text()
        plan = LoadingPlan.from_text(text) if text.strip() else LoadingPlan()
        if not len(plan):
            show_toast("The clipboard holds no table to paste.", window=self.window())
            return
        self.session.set_plan(plan, "Paste loading plan")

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
        self.session.set_plan(plan, "Import loading plan")

    def _export(self) -> None:
        path = get_save_path(self, "Export loading plan", "loading_plan.csv", "CSV files (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(self.session.membrane.lane_plan().to_csv())

    def _add_factor(self) -> None:
        name = get_text(self, "Add a factor", "Factor (e.g. Treatment, Genotype, Time):")
        if name and name.strip():
            self.session.set_plan(
                self.session.membrane.lane_plan().with_factor(name.strip()), "Add factor"
            )

    def _fill(self) -> None:
        factor = get_text(
            self,
            "Fill a factor",
            "Factor:",
            (self.session.membrane.lane_plan().factor_names or ("Treatment",))[-1],
        )
        if not factor:
            return
        levels = get_text(self, "Fill a factor", "Levels, in order, separated by commas:", "−, +")
        if not levels:
            return
        block = get_text(self, "Fill a factor", "Lanes in a row with the same level:", "1")
        size = int(block) if block and block.strip().isdigit() else 1
        values = tuple(v.strip() for v in levels.split(",") if v.strip())
        self.session.set_plan(
            self.session.membrane.lane_plan().filled(factor.strip(), values, size), "Fill factor"
        )


# ── Bands ────────────────────────────────────────────────────────────────


class BandControls(StepControls):
    """Sensitivity (the band finder's signal-to-noise threshold) and finding again."""

    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            section(
                "Sensitivity",
                "How far a band must rise above the background noise (its signal-to-noise). "
                "Lower finds fainter bands, and more noise.",
            )
        )
        self.snr = QSlider(Qt.Orientation.Horizontal)
        self.snr.setRange(1, 20)
        self.snr.setAccessibleName("Minimum signal-to-noise")
        self.value = BioCaptionLabel("")
        self._apply = Debouncer(self._set_sensitivity)
        self.snr.valueChanged.connect(self._moved)
        self.box.addWidget(row(self.snr, self.value, stretch=False))
        self.box.addWidget(
            row(button("Find bands again", "Find every band from scratch", session.bands.find))
        )

    def _moved(self, value: int) -> None:
        self.value.setText(f"{value}× noise")
        if not self.syncing:
            self._apply.trigger(SETTLE_MS)

    def _set_sensitivity(self) -> None:
        method, params = self.session.method("bands")
        self.session.set_choice("bands", method.id, {**params, "min_snr": float(self.snr.value())})

    def sync(self) -> None:
        _, params = self.session.method("bands")
        self.syncing = True
        try:
            self.snr.setValue(round(float(params.get("min_snr", 3.0))))
            self.value.setText(f"{self.snr.value()}× noise")
        finally:
            self.syncing = False


_ROLES = (("Target", TargetRole.TARGET), ("Loading control", TargetRole.LOADING),
          ("Total protein", TargetRole.TOTAL_PROTEIN))  # fmt: skip


class ProteinControls(StepControls):
    """The rows of bands: name each, and say what it's for."""

    def __init__(
        self,
        session: BlotSession,
        name_row: Callable[[Target], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(session, parent)
        self._name_row = name_row
        self.box.addWidget(
            section(
                "Rows found",
                "Bands at the same height in at least two lanes form a row. Click a row's name to "
                "name it; the role says how Normalise uses it. × forgets a name (its bands stay).",
            )
        )
        self.table = BioTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Name", "Role", ""])
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(BioTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellClicked.connect(self._clicked)
        self.box.addWidget(self.table)
        self._rows: list[Target] = []

    def sync(self) -> None:
        self._rows = self.session.band_table().rows
        self.syncing = True
        try:
            self.table.setRowCount(len(self._rows))
            for r, target in enumerate(self._rows):
                y = round((target.top + target.bottom) / 2)
                self.table.setItem(
                    r, 0, QTableWidgetItem(target.name if target.named else f"Name… (y {y})")
                )
                if target.named:
                    combo = BioComboBox()
                    for label, role in _ROLES:
                        combo.addItem(label, role)
                    combo.setCurrentIndex(max(0, combo.findData(target.role)))
                    combo.currentIndexChanged.connect(
                        lambda _i, c=combo, t=target: self._set_role(t, c.currentData())
                    )
                    self.table.setCellWidget(r, 1, combo)
                    forget = small_button(
                        "×",
                        "Forget this name and role; the row's bands stay.",
                        partial(self.session.bands.remove_target, target.name),
                    )
                    forget.setAccessibleName(f"Forget the name {target.name}")
                    self.table.setCellWidget(r, 2, forget)
                else:
                    self.table.removeCellWidget(r, 1)
                    self.table.removeCellWidget(r, 2)
                    self.table.setItem(r, 1, QTableWidgetItem("—"))
                    self.table.setItem(r, 2, QTableWidgetItem(""))
            height = self.table.horizontalHeader().height() + 4
            self.table.setFixedHeight(
                height + sum(self.table.rowHeight(r) for r in range(len(self._rows)))
            )
        finally:
            self.syncing = False

    def _clicked(self, row_index: int, column: int) -> None:
        if column == 0 and row_index < len(self._rows):
            self._name_row(self._rows[row_index])

    def _set_role(self, target: Target, role: TargetRole) -> None:
        if not self.syncing and role != target.role:
            self.session.bands.name_target(replace(target, role=role))


class SizesControls(StepControls):
    def __init__(self, session: BlotSession, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            ComingCard(
                "Phase 6",
                "Ladder presets (Kaleidoscope, PageRuler, your own) and the fit that gives every "
                "band a size in kDa. Until then sizes show as rows, and this step can be skipped.",
            )
        )
