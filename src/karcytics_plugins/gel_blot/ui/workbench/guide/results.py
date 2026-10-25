"""Controls for the Results steps: normalise, compare, figure, export."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from karcytics_sdk.plugin import (
    BioComboBox,
    BioLineEdit,
    BioToggleButton,
    repopulate_combo,
    show_toast,
)
from karcytics_sdk.plugin.dialogs import get_directory
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QVBoxLayout,
    QWidget,
)

from ....analysis import export
from ....analysis.groups import group_labels
from ....analysis.model.image import ImageRole
from ....analysis.session import BlotSession
from ..views.options import ERROR_BARS, ViewChoices, toggled
from ..widgets import ComingCard, button, clear_layout, row
from .controls import StepControls, section

# ── Results ──────────────────────────────────────────────────────────────

_TOTAL_PROTEIN = "total_protein"  # the loading choice that means the stain image's whole lanes


class NormaliseControls(StepControls):
    def __init__(
        self,
        session: BlotSession,
        show_stain: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(session, parent)
        self.box.addWidget(
            section(
                "Normalise by",
                "Each lane's protein is divided by this one in the same lane, to correct for how "
                "much was loaded. Total protein (a stain image) is the most robust choice.",
            )
        )
        self.loading = BioComboBox()
        self.loading.setAccessibleName("Normalise by")
        self.loading.currentIndexChanged.connect(self._set_loading)
        self.box.addWidget(self.loading)
        self.stain = BioToggleButton("Show the stain")
        self.stain.setChecked(True)
        self.stain.setToolTip(
            "On: the lined-up Ponceau with the lane frames: each lane's whole signal on it is "
            "what that lane is divided by. Off: the blot."
        )
        self.stain.toggled.connect(lambda on: self._show_stain(on, show_stain))
        self.box.addWidget(self.stain)
        self.box.addWidget(
            section("Compare with", "Fold change = each lane ÷ this lane, protein by protein.")
        )
        self.control = BioComboBox()
        self.control.setAccessibleName("Control lane")
        self.control.currentIndexChanged.connect(self._set_control)
        self.box.addWidget(self.control)

    def _set_loading(self) -> None:
        if self.syncing:
            return
        choice = self.loading.currentData() or ""
        if choice == _TOTAL_PROTEIN:
            self.session.normalise_by("total_protein")
        else:
            self.session.normalise_by("loading_target", choice)

    def _show_stain(self, on: bool, show: Callable[[bool], None] | None) -> None:
        if show is not None:
            show(on)

    def _set_control(self) -> None:
        if self.syncing:
            return
        control = self.control.currentData()
        lane = control if control is not None and control >= 0 else None
        norm = self.session.membrane.normalization
        self.session.set_normalization(replace(norm, control_lane=lane))

    def sync(self) -> None:
        m = self.session.membrane
        self.syncing = True
        try:
            items = [("Nothing (raw signal)", "")]
            stains = m.placed(ImageRole.TOTAL_PROTEIN)
            if stains:
                items.append((f"Total protein · {m.images[stains[0]].title}", _TOTAL_PROTEIN))
            items += [(t.name, t.name) for t in m.targets]
            total = self.session.method("normalize")[0].id == _TOTAL_PROTEIN
            current = _TOTAL_PROTEIN if total else m.normalization.loading_target
            repopulate_combo(self.loading, items, restore_data=current)
            self.stain.setVisible(total and bool(stains))
            lanes = [("No control lane", -1)] + [
                (m.plan.lane_name(i), i) for i in range(len(m.lanes))
            ]
            control = m.normalization.control_lane
            repopulate_combo(self.control, lanes, restore_data=-1 if control is None else control)
        finally:
            self.syncing = False


class CompareControls(StepControls):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(session, parent)
        self.choices = choices
        self.box.addWidget(
            ComingCard(
                "Phase 7",
                "Pick a question, get a recommended test with exact p-values, effect sizes and "
                "assumption checks. Today: each group's mean, spread and ratio.",
            )
        )
        self.box.addWidget(
            section("Ratio against", "Each group's mean is divided by this group's mean.")
        )
        self.reference = BioComboBox()
        self.reference.currentIndexChanged.connect(self._changed)
        self.box.addWidget(self.reference)
        self.box.addWidget(
            section(
                "Error bars",
                "SD shows the spread of the lanes; SEM and the 95% CI show how sure the mean is.",
            )
        )
        self.error = BioComboBox()
        for name in ERROR_BARS:
            self.error.addItem(name, name)
        self.error.currentIndexChanged.connect(self._changed)
        self.box.addWidget(self.error)
        self.dots = QCheckBox("Show each lane as a dot")
        self.dots.toggled.connect(self._changed)
        self.box.addWidget(self.dots)

    def _changed(self) -> None:
        if self.syncing:
            return
        c = self.choices.compare
        c.reference = self.reference.currentData() or ""
        c.error = self.error.currentData() or c.error
        c.dots = self.dots.isChecked()
        self.choices.changed.emit()

    def sync(self) -> None:
        c = self.choices.compare
        self.syncing = True
        try:
            groups = list(group_labels(self.session.membrane.plan))
            repopulate_combo(self.reference, [(g, g) for g in groups], restore_data=c.reference)
            self.error.setCurrentIndex(max(0, self.error.findData(c.error)))
            self.dots.setChecked(c.dots)
        finally:
            self.syncing = False


class FigureControls(StepControls):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(session, parent)
        self.choices = choices
        self.box.addWidget(
            ComingCard(
                "Phase 8",
                "Export at journal sizes (TIFF, PNG, SVG, PDF) with the uncropped supplement. "
                "This is a live preview of the layout.",
            )
        )
        self.box.addWidget(section("Proteins"))
        self._list = QVBoxLayout()
        holder = QWidget()
        holder.setLayout(self._list)
        self.box.addWidget(holder)
        self.ladder = QCheckBox("Show the ladder lane")
        self.ladder.toggled.connect(self._ladder)
        self.box.addWidget(self.ladder)

    def _ladder(self, on: bool) -> None:
        if not self.syncing:
            self.choices.figure.ladder = on
            self.choices.changed.emit()

    def _show_protein(self, name: str, on: bool) -> None:
        toggled(self.choices.figure.hidden, name, not on)
        self.choices.changed.emit()

    def sync(self) -> None:
        clear_layout(self._list)
        self.syncing = True
        try:
            for target in (t for t in self.session.membrane.targets if t.named):
                box = QCheckBox(target.name)
                box.setChecked(target.name not in self.choices.figure.hidden)
                box.toggled.connect(lambda on, n=target.name: self._show_protein(n, on))
                self._list.addWidget(box)
            self.ladder.setChecked(self.choices.figure.ladder)
        finally:
            self.syncing = False


class ExportControls(StepControls):
    def __init__(
        self, session: BlotSession, choices: ViewChoices, parent: QWidget | None = None
    ) -> None:
        super().__init__(session, parent)
        self.choices = choices
        self.box.addWidget(
            section("Save to", "Files are written here; the workflow goes to the open project.")
        )
        self.folder = BioLineEdit()
        self.folder.editingFinished.connect(self._changed)
        self.box.addWidget(self.folder)
        self.box.addWidget(row(button("Choose…", "Pick the folder", self._choose)))
        self.box.addWidget(
            section(
                "File names start with",
                "Each file adds what it holds: _results.xlsx, _methods.txt …",
            )
        )
        self.stem = BioLineEdit()
        self.stem.editingFinished.connect(self._changed)
        self.box.addWidget(self.stem)
        self.box.addWidget(section("Quick copy"))
        self.box.addWidget(
            row(
                button(
                    "Copy table", "Copy the results to paste into a spreadsheet", self._copy_table
                ),
                button("Copy methods", "Copy the methods paragraph", self._copy_methods),
            )
        )

    def _changed(self) -> None:
        if not self.syncing:
            self.choices.export.folder = self.folder.text().strip()
            self.choices.export.stem = self.stem.text().strip()
            self.choices.changed.emit()

    def _choose(self) -> None:
        folder = get_directory(self, "Save the exports in")
        if folder:
            self.folder.setText(folder)
            self._changed()

    def _copy_table(self) -> None:
        QApplication.clipboard().setText(
            export.results_frame(self.session).to_csv(sep="\t", index=False)
        )
        show_toast("Results copied.", window=self.window())

    def _copy_methods(self) -> None:
        QApplication.clipboard().setText(export.methods(self.session))
        show_toast("Methods copied.", window=self.window())

    def sync(self) -> None:
        entry = self.session.membrane.image
        if entry is None:
            return
        c = self.choices.export
        self.syncing = True
        try:
            self.folder.setText(c.default_folder(entry.path))
            self.stem.setText(c.stem or entry.title.rsplit(".", 1)[0])
        finally:
            self.syncing = False
