"""ImageCanvas on the SDK ImageView: blot tools keep working, viewing comes from the base."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGraphicsView

from karcytics_plugins.western_blot.ui.image_canvas import ImageCanvas

pytestmark = pytest.mark.ui


@pytest.fixture
def canvas(qtbot, blank_image):
    c = ImageCanvas()
    qtbot.addWidget(c)
    c.resize(800, 400)
    c.set_image(blank_image)
    return c


def test_set_image_shows_the_blot_and_signals(qtbot, blank_image):
    canvas = ImageCanvas()
    qtbot.addWidget(canvas)

    with qtbot.waitSignal(canvas.image_loaded):
        canvas.set_image(blank_image)

    assert canvas.image_rect.width() == blank_image.shape[1]


def test_new_image_drops_the_crop_preview(canvas, blank_image):
    canvas.show_crop_preview(QRectF(10, 10, 50, 50))

    canvas.set_image(blank_image)

    assert canvas.get_current_crop_preview_bounds() is None


def test_crop_drag_emits_the_rectangle_clipped_to_the_image(canvas, qtbot):
    canvas.set_crop_mode(True)
    vp = canvas.viewport()
    a, b = canvas.mapFromScene(20, 20), canvas.mapFromScene(380, 500)

    with qtbot.waitSignal(canvas.crop_requested) as blocker:
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(vp, b)
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=b)

    rect = blocker.args[0]
    assert rect.bottom() <= canvas.image_rect.bottom()
    assert rect.width() > 300


def test_peak_pick_snaps_unless_ctrl_is_held(canvas, qtbot):
    canvas.set_peak_picking_enabled(True)
    pos = canvas.mapFromScene(100, 50)

    with qtbot.waitSignal(canvas.peak_pick_requested) as plain:
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    with qtbot.waitSignal(canvas.peak_pick_requested) as ctrl:
        QTest.mouseClick(
            canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos
        )

    assert plain.args[2] is True
    assert ctrl.args[2] is False
    assert canvas.dragMode() == QGraphicsView.DragMode.NoDrag


def test_ctrl_drag_pans_when_no_tool_claims_it(canvas):
    vp = canvas.viewport()

    QTest.mousePress(
        vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(200, 200)
    )
    assert canvas.dragMode() == QGraphicsView.DragMode.ScrollHandDrag
    QTest.mouseRelease(
        vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(220, 200)
    )

    assert canvas.dragMode() == QGraphicsView.DragMode.NoDrag


def test_zoom_limits_come_from_the_base(canvas):
    assert canvas.zoom_by(4.0)
    assert not canvas.zoom_by(100.0)
    canvas.fit_to_view()
    assert canvas.zoom == pytest.approx(1.0)
