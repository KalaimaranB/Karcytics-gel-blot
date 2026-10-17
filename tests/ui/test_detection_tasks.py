"""Lane detection runs in the background and reports back via the SDK's submit_task."""

from __future__ import annotations

import pytest
import tifffile

from karcytics_plugins.western_blot.ui.steps.wb_lanes import WBLanesStep
from karcytics_plugins.western_blot.ui.western_blot_panel import WesternBlotPanel

pytestmark = pytest.mark.ui


@pytest.fixture
def wizard(qtbot, tmp_path, synthetic_blot_image):
    panel = WesternBlotPanel()
    qtbot.addWidget(panel)
    with qtbot.waitSignals([panel.panel_ready, panel.data_ready], timeout=2000):
        panel.begin_async_init()
    panel._on_start_analysis(include_ponceau=False)
    blot = tmp_path / "blot.tif"
    tifffile.imwrite(blot, (synthetic_blot_image * 65535).astype("uint16"))
    panel._wizard.analyzer.load_image(blot)
    panel._wizard.analyzer.preprocess()
    return panel._wizard


def test_lane_detection_updates_the_step_on_completion(wizard, qtbot):
    step = next(s for s in wizard._steps if isinstance(s, WBLanesStep))

    with qtbot.waitSignal(wizard.lanes_detected, timeout=10_000) as blocker:
        step.run_detection(wizard)

    lanes = blocker.args[0]
    assert len(lanes) >= 1
    assert wizard.analyzer.state.lanes == lanes
    assert step.lbl_status.text() == f"✅  Detected {len(lanes)} lanes"
    assert step.btn_detect.isEnabled()


def test_lane_detection_failure_is_shown_on_the_step(wizard, qtbot, monkeypatch):
    step = next(s for s in wizard._steps if isinstance(s, WBLanesStep))

    def boom(**_kwargs):
        raise RuntimeError("no lanes in this image")

    monkeypatch.setattr(wizard.analyzer, "detect_lanes", boom)
    step.run_detection(wizard)

    qtbot.waitUntil(lambda: step.lbl_status.text().startswith("❌"), timeout=10_000)
    assert "no lanes in this image" in step.lbl_status.text()
    assert step.btn_detect.isEnabled()
