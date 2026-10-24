"""The workbench driven like a user would: open, walk the steps, edit, undo, save, export."""

from __future__ import annotations

from pathlib import Path

import pytest
from karcytics_sdk.plugin.io import PluginConfig

from karcytics_plugins.gel_blot import get_panel_class
from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.steps import BY_ID, STEPS, StepId
from karcytics_plugins.gel_blot.analysis.synthetic import make_blot, mw_to_y, sample_spec
from karcytics_plugins.gel_blot.ui.workbench.bench.blot_canvas import Tool
from karcytics_plugins.gel_blot.ui.workbench.guide.method_box import my_defaults
from karcytics_plugins.gel_blot.ui.workbench.legacy import WizardPanel
from karcytics_plugins.gel_blot.ui.workbench.panel import WorkbenchPanel
from karcytics_plugins.gel_blot.ui.workbench.preferences import set_workbench_enabled
from karcytics_plugins.gel_blot.ui.workbench.progress import StepState

pytestmark = pytest.mark.ui


@pytest.fixture(autouse=True)
def private_config(tmp_path, monkeypatch):
    """Keep preferences (recent images, defaults, the preview switch) out of the real home folder."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    PluginConfig._instances.pop("gel_blot", None)
    yield
    PluginConfig._instances.pop("gel_blot", None)


@pytest.fixture
def panel(qtbot):
    p = WorkbenchPanel()
    qtbot.addWidget(p)
    p.resize(1440, 900)
    p.show()
    with qtbot.waitSignals([p.panel_ready, p.data_ready], timeout=2000):
        p.begin_async_init()
    return p


@pytest.fixture
def sample(panel):
    panel.start.btn_sample.click()
    return panel


@pytest.fixture
def named(sample):
    session = sample.session
    session.bands.name_target(Target("p-AKT", *_window(60), 60))
    session.bands.name_target(Target("GAPDH", *_window(37), 37, TargetRole.LOADING))
    return sample


def _window(kda: float) -> tuple[int, int]:
    y = round(mw_to_y(sample_spec(), kda))
    return y - 8, y + 8


def test_the_panel_starts_on_the_start_page(panel):
    assert panel.pages.currentWidget() is panel.start
    assert len(panel.start.legend_pictures) == 4


def test_the_sample_opens_on_the_first_step_with_lanes_and_bands(sample):
    m = sample.session.membrane
    assert sample.pages.currentIndex() == 1 and sample.step.id == StepId.IMAGE
    assert len(m.lanes) == 7 and m.plan.lane_name(0) == "Ladder"
    assert m.bands


def test_opening_an_image_remembers_it(panel, tmp_path):
    path = make_blot(sample_spec()).write_tiff(tmp_path / "mine.tif")
    panel.open_image(str(path))
    assert str(path) in (PluginConfig("gel_blot").get("recent_images") or [])


def test_continue_confirms_the_step_and_moves_on(sample):
    sample.guide.next.click()
    assert sample.step.id == StepId.STRAIGHTEN
    assert sample.progress.states(sample.step)[StepId.IMAGE] == StepState.DONE


def test_a_stage_card_opens_its_first_unfinished_step(sample):
    sample.bar.cards[2].step_clicked.emit(-3)
    assert sample.step.id == StepId.BACKGROUND


def test_dragging_the_straighten_slider_turns_the_image(sample, qtbot):
    sample.go_to(StepId.STRAIGHTEN)
    controls = sample.controls[StepId.STRAIGHTEN]
    controls.slider.setValue(round(2.5 * 20))
    assert controls.angle.value() == 2.5
    qtbot.waitUntil(lambda: sample.session.membrane.image.orientation.angle == 2.5, timeout=3000)


def test_the_angle_box_arrows_turn_the_image(sample, qtbot):
    sample.go_to(StepId.STRAIGHTEN)
    controls = sample.controls[StepId.STRAIGHTEN]
    controls.angle.stepUp()
    qtbot.waitUntil(lambda: sample.session.membrane.image.orientation.angle == 0.25, timeout=3000)


def test_the_crop_step_draws_a_frame_and_later_steps_look_at_it(sample):
    sample.go_to(StepId.CROP)
    canvas = sample.bench.canvas
    assert canvas.tool == Tool.CROP
    canvas.rect_drawn.emit(Tool.CROP, Rect(10, 10, 300, 300))
    assert sample.session.membrane.image.crop == Rect(10, 10, 300, 300)
    sample.go_to(StepId.LANES)
    assert canvas.tool == Tool.SELECT and canvas._focus is not None


def test_lane_edges_are_editable_only_while_finding_lanes(sample):
    sample.go_to(StepId.LANES)
    assert sample.bench.canvas._edges_editable
    sample.go_to(StepId.BANDS)
    assert not sample.bench.canvas._edges_editable


def test_the_lane_count_finds_that_many_lanes(sample, qtbot):
    sample.go_to(StepId.LANES)
    sample.controls[StepId.LANES].count.setValue(6)
    qtbot.waitUntil(lambda: len(sample.session.membrane.lanes) == 6, timeout=3000)


def test_canvas_gestures_become_undoable_commands(sample):
    session, canvas = sample.session, sample.bench.canvas
    lane = session.membrane.lanes.lanes[3]
    before = session.membrane
    canvas.edge_moved.emit(3, "right", lane.right - 6)
    assert session.membrane.lanes.lanes[3].right == lane.right - 6
    canvas.band_requested.emit(2, 300.0)
    assert any(b.manual for b in session.membrane.bands)
    assert sample.undo() and sample.undo()
    assert session.membrane == before


def test_editing_a_sample_in_the_table_changes_the_plan(sample):
    sample.go_to(StepId.SAMPLES)
    table = sample.bench.samples.table
    table.item(1, 0).setText("Vehicle 1")
    assert sample.session.membrane.plan.lane_name(1) == "Vehicle 1"


def test_editing_the_plan_header_changes_the_plan(sample):
    plan = sample.session.membrane.plan
    edited = plan.with_spec(1, plan.spec(1).with_factor("LPS", "−"))
    sample.bench.header.plan_edited.emit(edited)
    assert sample.session.membrane.plan == edited


def test_checklist_fixes_normalise_and_fill_the_strip(named):
    named.go_to(StepId.NORMALISE)
    for fix in ("loading:GAPDH", "control:1"):
        named.guide.fix_requested.emit(fix)
    assert named.session.membrane.normalization.loading_target == "GAPDH"
    assert named.bench.strip._metric == "fold_change"
    assert named.bench.panes[StepId.NORMALISE].table.rowCount() == 6


def test_the_sample_comes_with_a_lined_up_stain(sample):
    m = sample.session.membrane
    assert [e.role for e in m.images] == [ImageRole.SIGNAL, ImageRole.TOTAL_PROTEIN]
    assert m.images[1].placement is not None
    assert sample.bench.image_list.rows.count() == 2


def test_clicking_pairs_on_both_images_lines_the_stain_up(sample):
    sample.go_to(StepId.PLACE)
    sample.line_up.clear()
    assert sample.session.membrane.images[1].placement is None
    canvas, other = sample.bench.canvas, sample.bench.place.canvas
    assert canvas.tool == Tool.POINT
    for x, y in ((60, 60), (380, 300), (200, 150)):
        canvas.point_clicked.emit(x, y)
        other.point_clicked.emit(x + 2, y)
    placement = sample.session.membrane.images[1].placement
    assert placement is not None and len(placement.pairs) == 3
    assert placement.shift == pytest.approx((-2, 0), abs=0.01)
    assert sample.bench.place.pairs.rowCount() == 3
    sample.controls[StepId.PLACE].blend.click()
    assert sample.line_up.blend


def test_normalise_offers_the_stain(named):
    named.go_to(StepId.NORMALISE)
    combo = named.controls[StepId.NORMALISE].loading
    combo.setCurrentIndex(combo.findData("total_protein"))
    assert named.session.loading_label() == "total protein (sample_ponceau.tif)"
    combo.setCurrentIndex(combo.findData("GAPDH"))
    assert named.session.method("normalize")[0].id == "loading_target"


def test_pointing_at_the_blot_marks_the_same_spot_everywhere(sample):
    sample.go_to(StepId.LANES)
    pointer = sample.bench.selection.pointer
    lane = sample.session.membrane.lanes.lanes[2]
    sample.bench.canvas.hovered.emit(lane.centre, 210.0)
    assert (pointer.x, pointer.y) == (lane.centre, 210.0)
    assert sample.bench.panes[StepId.LANES].across.marker == lane.centre
    assert (
        "signal" in sample.hint.text()
        and sample.session.membrane.plan.lane_name(2) in sample.hint.text()
    )
    sample.bench.canvas.pointer_left.emit()
    assert pointer.x is None and pointer.y is None


def test_pointing_at_a_table_row_points_at_its_lane(sample):
    sample.go_to(StepId.LANES)
    pane = sample.bench.panes[StepId.LANES]
    pane.table.cellEntered.emit(3, 0)
    assert sample.bench.selection.pointer.x == sample.session.membrane.lanes.lanes[3].centre
    assert pane.pointed_lane() == 3


def test_the_toolbar_keeps_its_look_when_the_theme_changes(panel):
    for b in panel.bar.tools.values():
        b._apply_theme_styles()  # what the SDK button does on every theme change
        assert "padding: 0px" in b.styleSheet()


def test_compare_shows_the_two_groups(named):
    named.session.apply_fix("loading:GAPDH")
    named.go_to(StepId.COMPARE)
    assert named.compare.groups.rowCount() == 2
    assert "×" in named.compare.answer.text()


def test_a_fine_tune_setting_is_applied_after_typing_stops(sample, qtbot):
    sample.go_to(StepId.BANDS)
    box = next(b for b in sample.guide.pages[StepId.BANDS].boxes if b._family == "bands")
    box.form.widget("min_snr").setValue(15.0)
    qtbot.waitUntil(lambda: sample.session.method("bands")[1]["min_snr"] == 15.0, timeout=3000)


def test_saved_defaults_apply_to_the_next_blot(sample, tmp_path):
    box = next(b for b in sample.guide.pages[StepId.BANDS].boxes if b._family == "bands")
    box.form.set_display_values({"min_snr": 7.0})
    box.btn_save.click()
    assert my_defaults()["bands"]["params"]["min_snr"] == 7.0
    sample.open_image(str(make_blot(sample_spec()).write_tiff(tmp_path / "next.tif")))
    assert sample.session.method("bands")[1]["min_snr"] == 7.0


def test_exporting_writes_the_chosen_files(named, tmp_path):
    named.choices.export.folder = str(tmp_path / "out")
    named.go_to(StepId.EXPORT)
    named.export_view._preset("Analyse elsewhere")
    named.continue_()
    written = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert written == [
        "sample_blot_methods.txt", "sample_blot_profiles.csv",
        "sample_blot_references.bib", "sample_blot_results.csv",
    ]  # fmt: skip


def test_state_and_progress_round_trip_through_a_workflow_payload(sample, qtbot):
    sample.session.bands.name_target(Target("p-AKT", *_window(60)))
    sample.continue_()
    payload = sample.export_state()
    other = WorkbenchPanel()
    qtbot.addWidget(other)
    other.load_workflow(payload, filename="wf.json", metadata={"name": "x"})
    assert other.session.membrane == sample.session.membrane
    assert other.session.history.is_clean
    assert other.progress.done == {StepId.IMAGE}
    assert other.step.id == StepId.STRAIGHTEN  # where the user left off


def test_a_workflow_whose_image_moved_is_refused(sample, qtbot, monkeypatch):
    payload = sample.export_state()
    payload["membrane"]["images"][0]["path"] = "/nowhere/blot.tif"
    warnings = []
    monkeypatch.setattr(
        "karcytics_plugins.gel_blot.ui.workbench.panel.show_warning", lambda *a: warnings.append(a)
    )
    other = WorkbenchPanel()
    qtbot.addWidget(other)
    other.load_workflow(payload)
    assert warnings and other.session.membrane.image is None


def test_every_step_paints(named):
    named.bench.selection.select(2, None)
    named._toggle_shortcuts()
    for step in STEPS:
        named.go_to(step.id)
        assert not named.grab().isNull(), step.id
    assert named.step is BY_ID[StepId.EXPORT]


def test_the_preference_picks_the_panel():
    assert get_panel_class() is WizardPanel
    set_workbench_enabled(True)
    assert get_panel_class() is WorkbenchPanel
