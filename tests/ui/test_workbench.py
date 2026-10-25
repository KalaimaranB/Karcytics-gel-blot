"""The workbench driven like a user would: open, walk the steps, edit, undo, save, export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from karcytics_sdk.plugin.io import PluginConfig

from karcytics_plugins.gel_blot import get_panel_class
from karcytics_plugins.gel_blot.analysis import assays
from karcytics_plugins.gel_blot.analysis.commands import blot_region
from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.steps import BY_ID, STEPS, StepId
from karcytics_plugins.gel_blot.analysis.synthetic import (
    make_blot,
    mw_to_y,
    ponceau_photo_matrix,
    sample_spec,
)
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
def stain_free(panel):
    """The sample as a stain-free western: its total-protein image lines itself up."""
    panel.opener.open_sample(assays.WESTERN_STAIN_FREE.id)
    return panel


@pytest.fixture
def named(stain_free):
    session = stain_free.session
    session.bands.name_target(Target("p-AKT", *_window(60), 60))
    session.bands.name_target(Target("GAPDH", *_window(37), 37, TargetRole.LOADING))
    return stain_free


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
    panel.opener.open_image(str(path))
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


def test_the_sample_is_a_ponceau_western_with_a_photo_to_line_up(sample):
    m = sample.session.membrane
    assert sample.session.assay is assays.WESTERN_PONCEAU
    assert [e.role for e in m.images] == [ImageRole.SIGNAL, ImageRole.TOTAL_PROTEIN]
    assert m.images[1].placement is None
    assert sample.session.method("normalize")[0].id == "total_protein"
    assert sample.bench.image_list.rows.count() == 2
    assert sample.progress.status(0) == ("Ponceau to line up", True)


def test_the_stain_free_sample_lines_itself_up(stain_free):
    m = stain_free.session.membrane
    assert m.images[1].placement is not None
    assert "Ponceau" not in stain_free.guide.sentence.text()
    assert stain_free.progress.status(0)[0].endswith("Total-protein ✓")


def test_a_photo_is_lined_up_by_turning_then_boxing_the_same_lanes(sample):
    sample.go_to(StepId.PLACE)
    controls, line_up = sample.controls[StepId.PLACE], sample.line_up
    assert controls.outline.isVisibleTo(controls) and not controls.points.isVisibleTo(controls)
    assert line_up.outline_step == 1 and sample.bench.canvas.tool == Tool.SELECT
    assert sample.bench.place.canvas.tool == Tool.CROP
    line_up.confirm_turn()
    assert line_up.outline_step == 2
    # Box the lanes the blot's dashed box marks, where they lie on the photo.
    x, y, w, h = blot_region(sample.session.membrane, sample.session.measured().signal.shape)
    lanes = np.array([[x, y, 1], [x + w, y, 1], [x + w, y + h, 1], [x, y + h, 1]])
    corners = lanes @ ponceau_photo_matrix().T
    (x0, y0), (x1, y1) = corners.min(0), corners.max(0)
    sample.bench.place.canvas.rect_drawn.emit(
        Tool.CROP, Rect(int(x0), int(y0), int(x1 - x0), int(y1 - y0))
    )
    placement = sample.session.membrane.images[1].placement
    assert placement is not None and placement.box is not None
    assert line_up.outline_step == 3 and line_up.blend
    assert sample.progress.status(0)[0].endswith("Ponceau ✓")
    # The linked cursor: pointing at the photo points at the same spot on the blot.
    sample.bench.place.canvas.hovered.emit(*(ponceau_photo_matrix() @ (200, 150, 1.0)))
    pointer = sample.bench.selection.pointer
    assert pointer.x == pytest.approx(200, abs=15) and pointer.y == pytest.approx(150, abs=15)


def test_turning_the_photo_starts_the_line_up_again(sample):
    sample.go_to(StepId.PLACE)
    sample.line_up.outline((50, 50, 300, 250))
    sample.line_up.turn(1)
    entry = sample.session.membrane.images[1]
    assert entry.placement is None and entry.orientation.quarter_turns == 1
    assert sample.line_up.outline_step == 1


def test_clicking_pairs_on_the_blot_and_the_photo_lines_the_photo_up(sample):
    sample.go_to(StepId.PLACE)
    controls = sample.controls[StepId.PLACE]
    controls.mode_switch.click()
    assert controls.points.isVisibleTo(controls) and not controls.framing.isVisibleTo(controls)
    canvas, other = sample.bench.canvas, sample.bench.place.canvas
    assert canvas.tool == Tool.POINT
    to_photo = ponceau_photo_matrix()
    for x, y in ((25, 25), (400, 330), (400, 30)):
        canvas.point_clicked.emit(x, y)
        assert "same point on the Ponceau stain photo" in controls.waiting.text()
        other.point_clicked.emit(*(to_photo @ (x, y, 1.0)))
    placement = sample.session.membrane.images[1].placement
    assert placement is not None and len(placement.pairs) == 3
    assert placement.residual < 0.1 and not placement.mirrored
    assert placement.scale == pytest.approx(1 / 0.8, rel=1e-3)
    assert sample.bench.place.pairs.rowCount() == 3
    assert sample.progress.status(0)[0].endswith("Ponceau ✓")
    controls.blend.click()
    assert sample.line_up.blend


def test_a_not_lined_up_image_has_a_line_up_button(sample):
    sample.bench.image_list.line_up_requested.emit(1)
    assert sample.step.id == StepId.PLACE and sample.line_up.index == 1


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
    sample.opener.open_image(str(make_blot(sample_spec()).write_tiff(tmp_path / "next.tif")))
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


# ── Assays ───────────────────────────────────────────────────────────────


def test_picking_an_assay_shows_its_images_to_bring(panel):
    panel.start.picker.cards[assays.WESTERN_PONCEAU.id].clicked.emit(assays.WESTERN_PONCEAU.id)
    setup = panel.start.setup
    assert panel.start.pages.currentWidget() is setup
    assert [c.slot.name for c in setup.slots] == ["Blot", "Ponceau stain photo"]
    assert not setup.btn_start.isEnabled()
    assert "Line up" in setup.legend_lines[0][1].text()


def test_a_coming_assay_cannot_be_picked(panel):
    card = panel.start.picker.cards["dot_blot"]
    assert not card.available


def test_starting_opens_the_blot_and_adds_the_stain(panel, tmp_path):
    blot = make_blot(sample_spec()).write_tiff(tmp_path / "blot.tif")
    stain = make_blot(sample_spec()).write_tiff(tmp_path / "stain.tif")
    panel.start.choose_assay(assays.WESTERN_STAIN_FREE.id)
    panel.start.setup.set_path(0, str(blot))
    panel.start.setup.set_path(1, str(stain))
    panel.start.setup.btn_start.click()
    m = panel.session.membrane
    assert m.assay == assays.WESTERN_STAIN_FREE.id
    assert [e.role for e in m.images] == [ImageRole.SIGNAL, ImageRole.TOTAL_PROTEIN]
    assert PluginConfig("gel_blot").get("last_assay") == assays.WESTERN_STAIN_FREE.id


def test_a_single_image_assay_has_no_line_up_step(panel):
    panel.opener.open_sample(assays.WESTERN_HOUSEKEEPING.id)
    assert StepId.PLACE not in [s.id for s in panel.steps]
    assert not panel.bar.cards[0].buttons[StepId.PLACE].isVisibleTo(panel.bar)
    panel.go_to(StepId.CROP)
    assert panel.guide.next.text().startswith("Cropped · Find lanes")
    panel.continue_()
    assert panel.step.id == StepId.LANES
    assert f"OF {len(STEPS) - 1}" in panel.guide.kicker.text()
    assert panel.session.method("normalize")[0].id == "loading_target"


def test_switching_the_assay_changes_the_normalisation_and_the_words(sample):
    sample.set_assay(assays.WESTERN_HOUSEKEEPING)
    assert sample.session.method("normalize")[0].id == "loading_target"
    sample.go_to(StepId.PROTEINS)
    assert "housekeeping" in sample.guide.sentence.text()
    sample.session.undo()
    assert sample.session.assay is assays.WESTERN_PONCEAU


def test_the_guide_shows_the_assay_tip(sample):
    sample.go_to(StepId.PLACE)
    assert sample.guide.tip.isVisibleTo(sample.guide) and "ladder" in sample.guide.tip.text()
    sample.go_to(StepId.LANES)
    assert not sample.guide.tip.isVisibleTo(sample.guide)


def test_starting_another_blot_offers_the_way_back(sample):
    sample.bar.tools["＋"].click()
    assert sample.pages.currentWidget() is sample.start
    assert sample.start.picker.btn_resume.isVisibleTo(sample.start)
    sample.start.picker.btn_resume.click()
    assert sample.pages.currentIndex() == 1


def test_the_photo_is_prepared_like_the_blot_before_boxing(sample):
    sample.go_to(StepId.PLACE)
    prep, line_up, entry = sample.controls[StepId.PLACE].prep, sample.line_up, None
    prep.crop.click()  # crop to the membrane: the next drag on the photo frames it
    assert line_up.cropping
    sample.bench.place.canvas.rect_drawn.emit(Tool.CROP, Rect(60, 40, 440, 380))
    entry = sample.session.membrane.images[1]
    assert entry.crop == Rect(60, 40, 440, 380) and entry.placement is None
    assert not line_up.cropping
    prep.channel.setCurrentIndex(prep.channel.findData("1"))
    assert sample.session.membrane.images[1].channel == "1"
    sample.session.other_images.straighten(1, 2.0)
    assert sample.session.membrane.images[1].orientation.angle == 2.0


def test_straightening_an_outlined_photo_fits_the_same_box_again(sample):
    sample.go_to(StepId.PLACE)
    sample.line_up.outline((80, 60, 360, 300))
    before = sample.session.membrane.images[1].placement
    sample.session.other_images.straighten(1, 1.5)
    after = sample.session.membrane.images[1].placement
    assert after is not None and after.box == before.box and after.matrix != before.matrix
