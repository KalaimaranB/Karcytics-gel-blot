"""The workbench panel driven like a user would: open, check each stage, edit, undo, save."""

from __future__ import annotations

from pathlib import Path

import pytest
from karcytics_sdk.plugin import StageStatus
from karcytics_sdk.plugin.io import PluginConfig

from karcytics_plugins.gel_blot import get_panel_class
from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.membrane import Normalization
from karcytics_plugins.gel_blot.analysis.pipeline import Stage
from karcytics_plugins.gel_blot.analysis.synthetic import make_blot, mw_to_y, sample_spec
from karcytics_plugins.gel_blot.ui.workbench.bench.blot_canvas import Tool
from karcytics_plugins.gel_blot.ui.workbench.legacy import WizardPanel
from karcytics_plugins.gel_blot.ui.workbench.panel import STAGES, WorkbenchPanel
from karcytics_plugins.gel_blot.ui.workbench.preferences import set_workbench_enabled
from karcytics_plugins.gel_blot.ui.workbench.stage_panel import my_defaults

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
    p.resize(1400, 900)
    p.show()
    with qtbot.waitSignals([p.panel_ready, p.data_ready], timeout=2000):
        p.begin_async_init()
    return p


@pytest.fixture
def sample(panel):
    panel.start.btn_sample.click()
    return panel


def _window(kda: float) -> tuple[int, int]:
    y = round(mw_to_y(sample_spec(), kda))
    return y - 8, y + 8


def test_the_panel_starts_on_the_start_page(panel):
    assert panel.pages.currentWidget() is panel.start


def test_the_sample_opens_with_its_plan_lanes_and_bands(sample):
    m = sample.session.membrane
    assert sample.pages.currentIndex() == 1
    assert len(m.lanes) == 7 and m.plan.lane_name(0) == "Ladder"
    assert m.bands
    assert sample.rail.status(STAGES.index(Stage.LANES)) is StageStatus.OK


def test_opening_an_image_remembers_it(panel, tmp_path):
    path = make_blot(sample_spec()).write_tiff(tmp_path / "mine.tif")
    panel.open_image(str(path))
    assert str(path) in (PluginConfig("gel_blot").get("recent_images") or [])


def test_lane_edges_are_editable_only_in_the_lanes_stage(sample):
    sample.rail.buttons[STAGES.index(Stage.LANES)].click()
    assert sample.bench.canvas._edges_editable
    sample.rail.buttons[STAGES.index(Stage.BANDS)].click()
    assert not sample.bench.canvas._edges_editable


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


def test_a_drawn_crop_is_applied_and_the_tool_released(sample):
    images = sample.stage_panel.pages[0]
    sample.image_controls.crop.setChecked(True)
    assert sample.bench.canvas._tool == Tool.CROP
    from karcytics_plugins.gel_blot.analysis.model.geometry import Rect

    sample.bench.canvas.rect_drawn.emit(Tool.CROP, Rect(10, 10, 300, 300))
    assert sample.session.membrane.image.crop == Rect(10, 10, 300, 300)
    assert not sample.image_controls.crop.isChecked()
    assert images.stage is Stage.IMAGES


def test_editing_the_plan_header_changes_the_plan(sample):
    plan = sample.session.membrane.plan
    edited = plan.with_spec(1, plan.spec(1).with_factor("LPS", "−"))
    sample.bench.header.plan_edited.emit(edited)
    assert sample.session.membrane.plan == edited


def test_normalising_fills_the_strip_and_the_table(sample, qtbot):
    session = sample.session
    session.bands.name_target(Target("p-AKT", *_window(60), 60))
    session.bands.name_target(Target("GAPDH", *_window(37), 37, TargetRole.LOADING))
    session.set_normalization(Normalization("GAPDH", control_lane=1))
    sample.rail.buttons[STAGES.index(Stage.NORMALIZE)].click()
    assert sample.normalize_controls.table.rowCount() == 12
    assert sample.bench.strip._metric == "fold_change"
    sample.bench.selection.select_target("p-AKT")
    assert len(sample.bench.strip._rows) == 6


def test_a_setting_change_is_applied_after_typing_stops(sample, qtbot):
    sample.rail.buttons[STAGES.index(Stage.BANDS)].click()
    page = sample.stage_panel.pages[STAGES.index(Stage.BANDS)]
    box = next(b for b in page.boxes if b._family == "bands")
    box.form.widget("min_snr").setValue(15.0)
    qtbot.waitUntil(lambda: sample.session.method("bands")[1]["min_snr"] == 15.0, timeout=3000)


def test_saved_defaults_apply_to_the_next_blot(sample, tmp_path):
    page = sample.stage_panel.pages[STAGES.index(Stage.BANDS)]
    box = next(b for b in page.boxes if b._family == "bands")
    box.form.set_display_values({"min_snr": 7.0})
    box.btn_save.click()
    assert my_defaults()["bands"]["params"]["min_snr"] == 7.0
    sample.open_image(str(make_blot(sample_spec()).write_tiff(tmp_path / "next.tif")))
    assert sample.session.method("bands")[1]["min_snr"] == 7.0


def test_state_round_trips_through_a_workflow_payload(sample, qtbot):
    sample.session.bands.name_target(Target("p-AKT", *_window(60)))
    payload = sample.export_state()
    other = WorkbenchPanel()
    qtbot.addWidget(other)
    other.load_workflow(payload, filename="wf.json", metadata={"name": "x"})
    assert other.session.membrane == sample.session.membrane
    assert other.session.history.is_clean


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


def test_every_view_paints(sample):
    sample.bench.selection.select(2, None)
    sample.bench.shortcuts.toggle()
    for stage in STAGES:
        sample.rail.buttons[STAGES.index(stage)].click()
        assert not sample.grab().isNull()


def test_the_preference_picks_the_panel():
    assert get_panel_class() is WizardPanel
    set_workbench_enabled(True)
    assert get_panel_class() is WorkbenchPanel
