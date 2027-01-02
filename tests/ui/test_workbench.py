"""The workbench driven like a user would: open, walk the steps, edit, undo, save, export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from karcytics_sdk.plugin.io import PluginConfig
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontInfo
from PySide6.QtWidgets import QPushButton, QWidget

from karcytics_plugins.gel_blot import get_panel_class
from karcytics_plugins.gel_blot.analysis import assays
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
from karcytics_plugins.gel_blot.ui.workbench.panel import WorkbenchPanel
from karcytics_plugins.gel_blot.ui.workbench.progress import StepState

pytestmark = pytest.mark.ui


@pytest.fixture(autouse=True)
def private_config(tmp_path, monkeypatch):
    """Keep preferences (recent images, defaults) out of the real home folder."""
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


def opened(qtbot, panel: WorkbenchPanel) -> WorkbenchPanel:
    """Wait for the image being opened in the background to show (and what follows it)."""
    qtbot.waitUntil(lambda: not panel.opener.busy, timeout=30_000)
    assert panel.session.membrane.image is not None
    return panel


@pytest.fixture
def sample(qtbot, panel):
    panel.start.btn_sample.click()
    return opened(qtbot, panel)


@pytest.fixture
def stain_free(qtbot, panel):
    """The sample as a stain-free western: its total-protein image lines itself up."""
    panel.opener.open_sample(assays.WESTERN_STAIN_FREE.id)
    return opened(qtbot, panel)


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


def test_opening_an_image_remembers_it(qtbot, panel, tmp_path):
    path = make_blot(sample_spec()).write_tiff(tmp_path / "mine.tif")
    panel.opener.open_image(str(path))
    opened(qtbot, panel)
    assert str(path) in (PluginConfig("gel_blot").get("recent_images") or [])


def test_continue_prepares_the_blot_then_the_photo_then_lines_up(sample):
    sample.guide.next.click()
    assert sample.step.id == StepId.STRAIGHTEN and sample.bench.selection.subject is None
    assert sample.progress.states(sample.step)[StepId.IMAGE] == StepState.DONE
    sample.guide.next.click()
    assert sample.step.id == StepId.CROP
    assert "Now the Ponceau stain photo" in sample.guide.next.text()
    sample.guide.next.click()  # the blot is ready: the photo, from the first step
    assert sample.step.id == StepId.IMAGE and sample.bench.selection.subject == 1
    assert sample.guide.title.text() == "Check the Ponceau stain photo"
    for _ in range(3):
        sample.guide.next.click()
    assert sample.step.id == StepId.PLACE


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


def test_a_sample_cell_opens_for_typing_after_a_click(sample, qtbot):
    """Clicking a cell selects its lane; that must not rebuild the table under the editor."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractItemView

    sample.go_to(StepId.SAMPLES)
    table = sample.bench.samples.table
    spot = table.visualItemRect(table.item(0, 0)).center()
    qtbot.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    qtbot.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    assert table.state() == QAbstractItemView.State.EditingState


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


def _photo_box(sample) -> Rect:
    """Where the whole sample blot lies on the photo (the photo isn't straightened)."""
    h, w = sample.session.measured().signal.shape
    corners = np.array([[0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]]) @ ponceau_photo_matrix().T
    (x0, y0), (x1, y1) = corners.min(0), corners.max(0)
    return Rect(int(x0), int(y0), int(x1 - x0), int(y1 - y0))


def test_a_photo_cropped_like_the_blot_lines_itself_up(sample):
    sample.go_to(StepId.PLACE)
    controls = sample.controls[StepId.PLACE]
    assert controls.crops.isVisibleTo(controls) and controls.uncropped.isVisibleTo(controls)
    sample.bench.selection.prepare(1)
    sample.go_to(StepId.CROP)
    assert sample.presenter.prepared == 1 and sample.bench.subject.isVisibleTo(sample.bench)
    sample.bench.canvas.rect_drawn.emit(Tool.CROP, _photo_box(sample))  # on the photo, shown
    entry = sample.session.membrane.images[1]
    assert entry.crop == _photo_box(sample) and entry.placement is not None
    assert sample.session.membrane.image.crop is None  # the blot's frame is untouched
    sample.go_to(StepId.PLACE)
    assert controls.check.isVisibleTo(controls) and sample.line_up.blend
    assert sample.bench.canvas.layer("blend").childItems()  # the two-colour overlay
    assert sample.progress.status(0)[0].endswith("Ponceau ✓")
    # The linked cursor: pointing at the photo points at the same spot on the blot.
    sample.bench.place.canvas.hovered.emit(*(ponceau_photo_matrix() @ (200, 150, 1.0)))
    pointer = sample.bench.selection.pointer
    assert pointer.x == pytest.approx(200, abs=15) and pointer.y == pytest.approx(150, abs=15)


def test_line_up_sends_an_uncropped_photo_to_be_prepared(sample):
    sample.go_to(StepId.PLACE)
    sample.controls[StepId.PLACE].prepare_requested.emit(1)
    assert sample.step.id == StepId.IMAGE and sample.presenter.prepared == 1
    assert sample.guide.title.text() == "Check the Ponceau stain photo"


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
    assert sample.line_up.blend  # the overlay shows once it is lined up
    controls.points_blend.click()
    assert not sample.line_up.blend


def test_show_puts_another_image_on_the_bench(sample):
    sample.bench.image_list.show_requested.emit(1)
    assert sample.presenter.prepared == 1
    controls = sample.controls[StepId.IMAGE]
    controls.channel.setCurrentIndex(controls.channel.findData("0"))
    assert sample.session.membrane.images[1].channel == "0"  # the photo's, not the blot's
    assert sample.session.membrane.image.channel != "0"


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
    assert sample.bench.panes[StepId.LANES].down.marker == 210.0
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


def test_saved_defaults_apply_to_the_next_blot(qtbot, sample, tmp_path):
    box = next(b for b in sample.guide.pages[StepId.BANDS].boxes if b._family == "bands")
    box.form.set_display_values({"min_snr": 7.0})
    box.btn_save.click()
    assert my_defaults()["bands"]["params"]["min_snr"] == 7.0
    sample.opener.open_image(str(make_blot(sample_spec()).write_tiff(tmp_path / "next.tif")))
    opened(qtbot, sample)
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


def test_the_workbench_is_the_panel():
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


def test_starting_opens_the_blot_and_adds_the_stain(qtbot, panel, tmp_path):
    blot = make_blot(sample_spec()).write_tiff(tmp_path / "blot.tif")
    stain = make_blot(sample_spec()).write_tiff(tmp_path / "stain.tif")
    panel.start.choose_assay(assays.WESTERN_STAIN_FREE.id)
    panel.start.setup.set_path(0, str(blot))
    panel.start.setup.set_path(1, str(stain))
    panel.start.setup.btn_start.click()
    m = opened(qtbot, panel).session.membrane
    assert m.assay == assays.WESTERN_STAIN_FREE.id
    assert [e.role for e in m.images] == [ImageRole.SIGNAL, ImageRole.TOTAL_PROTEIN]
    assert PluginConfig("gel_blot").get("last_assay") == assays.WESTERN_STAIN_FREE.id


def test_a_single_image_assay_has_no_line_up_step(qtbot, panel):
    panel.opener.open_sample(assays.WESTERN_HOUSEKEEPING.id)
    opened(qtbot, panel)
    assert StepId.PLACE not in [s.id for s in panel.steps]
    assert not panel.bar.cards[0].buttons[StepId.PLACE].isVisibleTo(panel.bar)
    panel.go_to(StepId.CROP)
    assert panel.guide.next.text().endswith("· Find lanes →")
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


def test_straightening_a_cropped_photo_lines_it_up_again(sample):
    sample.session.other_images.prepare(1).crop(_photo_box(sample))
    before = sample.session.membrane.images[1].placement
    sample.session.other_images.prepare(1).straighten(1.5)
    after = sample.session.membrane.images[1].placement
    assert before is not None and after is not None and after.matrix != before.matrix


def test_straighten_turns_each_image_when_it_first_shows_it(sample):
    assert sample.session.membrane.images[1].orientation.angle == 0.0
    sample.bench.selection.prepare(1)
    sample.go_to(StepId.STRAIGHTEN)
    assert abs(sample.session.membrane.images[1].orientation.angle) > 2  # the photo's 4° tilt


def test_normalise_shows_the_stain_the_lanes_are_divided_by(sample):
    sample.session.other_images.prepare(1).crop(_photo_box(sample))
    sample.session.normalise_by("total_protein")
    sample.go_to(StepId.NORMALISE)
    assert sample.presenter.stain_shown() == 1
    controls = sample.controls[StepId.NORMALISE]
    assert controls.stain.isVisibleTo(controls)
    controls.stain.click()  # back to the blot
    assert sample.presenter.stain_shown() is None


def test_an_image_picked_from_outside_the_project_is_offered_a_copy(
    qtbot, panel, tmp_path, monkeypatch
):
    """Like the other modules: the SDK offers to copy it into the project's assets."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from karcytics_plugins.gel_blot.analysis.synthetic import write_sample

    picked = write_sample(tmp_path / "elsewhere")
    assets = tmp_path / "assets"
    assets.mkdir()
    copied = assets / picked.name
    added = []

    def add_image(path, copy):
        added.append(copy)
        copied.write_bytes(Path(path).read_bytes())
        return "hash"

    project = SimpleNamespace(
        assets_dir=assets, add_image=add_image, get_asset_path=lambda _h: copied
    )
    monkeypatch.setattr(panel, "window", lambda: SimpleNamespace(project_manager=project))
    with patch("karcytics_sdk.plugin.dialogs.ask_yes_no", return_value=True) as asked:
        assert panel.opener.open_image(str(picked))
    asked.assert_called_once()
    opened(qtbot, panel)
    assert added == [True] and panel.session.membrane.image.path == str(copied)


def test_the_canvas_has_no_scroll_bars_to_loop_on(sample):
    """Fitted to the crop, a scroll bar that comes and goes resized and refitted the canvas
    forever (the beach ball at Find lanes); the wheel zooms and Ctrl + drag pans instead.
    """
    from PySide6.QtCore import Qt

    off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    for canvas in (sample.bench.canvas, sample.bench.place.canvas):
        assert canvas.horizontalScrollBarPolicy() == off
        assert canvas.verticalScrollBarPolicy() == off


def test_squaring_up_redraws_the_canvas(sample, qtbot):  # 4.2
    canvas = sample.bench.canvas
    before = canvas.image_rect.size()
    h, w = sample.session.measured().signal.shape
    corners = ((10.0, 10.0), (w - 30.0, 12.0), (w - 20.0, h - 40.0), (12.0, h - 20.0))
    assert sample.session.images.set_corners(corners)
    qtbot.waitUntil(lambda: canvas.image_rect.size() != before, timeout=3000)


def test_marking_four_corners_by_hand_squares_the_photo_up(sample, qtbot):  # 4.2
    from karcytics_plugins.gel_blot.ui.workbench.corner_marking import order_corners

    presenter, canvas = sample.presenter, sample.bench.canvas
    h, w = sample.session.measured().signal.shape
    clicks = [(w - 25.0, 15.0), (20.0, h - 30.0), (15.0, 10.0), (w - 20.0, h - 25.0)]  # any order
    expected = ((15.0, 10.0), (w - 25.0, 15.0), (w - 20.0, h - 25.0), (20.0, h - 30.0))
    assert order_corners(clicks) == expected
    presenter.corners.start(True)
    assert canvas.tool == Tool.POINT and presenter.corners.active
    for x, y in clicks:
        canvas.point_clicked.emit(x, y)
    assert sample.session.membrane.image.corners == expected
    assert not presenter.corners.active and canvas.tool == Tool.SELECT


def _widest(page: QWidget, count: int = 3) -> list[str]:
    """The widest widgets on `page` that hold no other widgets, to say what overflows."""
    leaves = [w for w in page.findChildren(QWidget) if not w.findChildren(QWidget)]
    leaves.sort(key=lambda w: w.minimumSizeHint().width(), reverse=True)
    return [
        f"{type(w).__name__} {(getattr(w, 'text', lambda: '')() or '')[:30]!r} "
        f"{w.minimumSizeHint().width()}px"
        for w in leaves[:count]
    ]


def _font_of(widget: QWidget) -> str:
    """The font `widget` really draws with, and the screen it measures against."""
    info = QFontInfo(widget.font())
    screen = widget.screen()
    dpi = f"{screen.logicalDotsPerInch():g} dpi" if screen else "no screen"
    return f"{info.family()} {info.pixelSize()}px ({widget.font().toString()}), {dpi}"


def test_every_step_fits_the_guide_panel(sample):
    """Nothing in a step's controls is wider than the guide, which never scrolls sideways."""
    room = sample.guide.maximumWidth() - 32  # the guide's side margins
    wide = {
        sid.name: (page.minimumSizeHint().width(), _widest(page))
        for sid, page in sample.guide.pages.items()
        if page.minimumSizeHint().width() > room
    }
    button = sample.guide.findChild(QPushButton)
    assert not wide, f"room {room}px, button font {_font_of(button) if button else '?'}: {wide}"


def test_the_turn_buttons_above_the_image_turn_the_shown_photo(sample):
    sample.bench.image_list.show_requested.emit(1)
    bar = sample.bench.subject
    turn = next(
        b for b in bar.findChildren(QPushButton) if b.toolTip() == "Turn a quarter clockwise"
    )
    assert turn.isVisibleTo(sample)
    turn.click()
    m = sample.session.membrane
    assert m.images[1].orientation.quarter_turns == 3 and m.image.orientation.quarter_turns == 0


def test_clicking_an_image_in_the_list_prepares_it(sample, qtbot):
    from karcytics_plugins.gel_blot.ui.workbench.bench.membrane_views import ImageRow

    rows = sample.bench.image_list.findChildren(ImageRow)
    photo = next(r for r in rows if r.index == 1)
    qtbot.mouseClick(photo, Qt.MouseButton.LeftButton)
    assert sample.presenter.prepared == 1


# ── Slow work off the GUI thread ─────────────────────────────────────────


def test_an_image_opens_in_the_background_one_at_a_time(qtbot, panel, tmp_path):
    path = str(make_blot(sample_spec()).write_tiff(tmp_path / "mine.tif"))
    assert panel.opener.open_image(path, picked=False)
    assert panel.opener.busy and panel.session.membrane.image is None  # the panel goes on
    assert not panel.opener.open_image(path, picked=False)
    opened(qtbot, panel)
    assert panel.pages.currentIndex() == 1 and panel.step.id == StepId.IMAGE


def test_an_image_that_cannot_be_read_says_so(qtbot, panel, tmp_path, monkeypatch):
    errors = []
    monkeypatch.setattr(
        "karcytics_plugins.gel_blot.ui.workbench.opening.show_error",
        lambda _parent, title, text: errors.append((title, text)),
    )
    broken = tmp_path / "broken.tif"
    broken.write_bytes(b"not an image")
    assert panel.opener.open_image(str(broken), picked=False)
    qtbot.waitUntil(lambda: bool(errors), timeout=30_000)
    assert not panel.opener.busy and panel.session.membrane.image is None
    assert errors[0][0] == "Could not open the image" and "broken.tif" in errors[0][1]


def test_dust_is_found_in_the_background_and_added_to_the_checklist(qtbot, panel, tmp_path):
    from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec

    bands = tuple(Band(lane, "A", 50, 0.2 + 0.2 * lane, 3.0) for lane in range(4))
    blot = make_blot(BlotSpec(n_lanes=4, bands=bands, noise=0.004, seed=3, speckles=10))
    panel.opener.open_image(str(blot.write_tiff(tmp_path / "dusty.tif")), picked=False)
    opened(qtbot, panel)
    panel.go_to(StepId.CROP)

    def flagged() -> bool:
        return any(item.fix == "exclude_specks" for item in panel.guide.checklist._shown)

    qtbot.waitUntil(flagged, timeout=30_000)
    assert panel.session.specks.job() is None and not panel.specks.busy


def test_closing_while_opening_drops_the_result(qtbot, panel, tmp_path):
    from PySide6.QtCore import QThreadPool

    path = str(make_blot(sample_spec()).write_tiff(tmp_path / "mine.tif"))
    panel.opener.open_image(path, picked=False)
    panel.opener.cleanup()
    assert QThreadPool.globalInstance().waitForDone(30_000)
    qtbot.wait(50)  # any queued result would be delivered now
    assert panel.session.membrane.image is None


def test_a_named_row_can_be_forgotten_and_its_bands_stay(named):
    named.go_to(StepId.PROTEINS)
    controls = named.controls[StepId.PROTEINS]
    bands = named.session.membrane.bands
    r = next(i for i, t in enumerate(controls._rows) if t.name == "p-AKT")
    controls.table.cellWidget(r, 2).click()
    assert "p-AKT" not in [t.name for t in named.session.membrane.targets]
    assert named.session.membrane.bands == bands


def test_compare_shows_fold_changes_as_geometric_means(named):
    named.session.apply_fix("loading:GAPDH")
    named.session.apply_fix("control:1")
    named.go_to(StepId.COMPARE)
    assert "geometric mean" in named.compare.chart_header.note.text()
    assert "lanes on this blot" in named.compare.answer.text()
    assert named.compare.groups.item(0, 3).text().startswith("×")
