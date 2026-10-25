"""BlotCanvas: the blot with its lanes, bands, saturation and selection drawn over it.

Built on the SDK's ``ImageView`` (zoom, pan, fit, empty state, file drop,
layers). It turns mouse gestures into intentions (``edge_moved``,
``band_requested``, ``window_drawn``, ``rect_drawn``,
``context_requested``) and never edits anything itself; the panel passes
them to the session. ``view_changed`` fires after any zoom, pan or resize,
so views aligned with the canvas can follow it.
"""

from __future__ import annotations

from enum import Enum

import numpy as np
from karcytics_sdk.plugin import ImageView
from karcytics_sdk.plugin.theme_fallback import Colors
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
)

from ....analysis.model.bands import Band
from ....analysis.model.geometry import LaneGeometry, Rect

#: How close (screen px) the pointer must be to a lane edge to grab it.
EDGE_GRAB_PX = 5
#: Dashed guides drawn across the image while straightening.
LEVEL_GUIDES = 11


class Tool(Enum):
    """What a plain left-drag does."""

    SELECT = "select"
    CROP = "crop"
    EXCLUDE = "exclude"
    POINT = "point"  # a click marks a landmark


def _pen(color: str, width: float = 1.5, style: Qt.PenStyle = Qt.PenStyle.SolidLine) -> QPen:
    pen = QPen(QColor(color), width, style)
    pen.setCosmetic(True)  # the same thickness at every zoom
    return pen


class BlotCanvas(ImageView):
    view_changed = Signal()
    hovered = Signal(float, float)  # image x, y
    lane_clicked = Signal(int, float)  # lane (−1 outside lanes), image y
    band_requested = Signal(int, float)  # double-click in a lane: add a band near this row
    window_drawn = Signal(int, float, float)  # Shift+drag in a lane: integrate exactly these rows
    rect_drawn = Signal(object, object)  # Tool, Rect
    edge_moved = Signal(int, str, float)  # lane, "left"/"right", new x
    context_requested = Signal(float, float, QPoint)  # image x, y, global position
    point_clicked = Signal(float, float)  # Tool.POINT: image x, y
    pointer_left = Signal()  # the mouse left the blot

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._lanes = LaneGeometry()
        self._tool = Tool.SELECT
        self._edges_editable = False
        self._drag_edge: tuple[int, str] | None = None
        self._drag_start: QPointF | None = None
        self._drag_item: QGraphicsLineItem | QGraphicsRectItem | None = None
        self._overlay_item: QGraphicsPixmapItem | None = None
        self._blend_opacity = 1.0
        self._focus: QRectF | None = None
        # No scroll bars (the wheel zooms, Ctrl + drag pans). Fitted to the crop, the rest of the
        # image lies outside the view, so a scroll bar would appear, narrow the view, refit it,
        # vanish, and so on: a resize loop that froze the app (the beach ball at Find lanes).
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(self.view_changed)
        self.zoom_changed.connect(self.view_changed)
        self.image_loaded.connect(self.view_changed)
        self.set_empty_state(
            "Drop a blot image here",
            button_text="Open image…",
            hint="TIFF, PNG or JPEG. A raw 16-bit export from the imager measures best.",
        )
        self.accept_dropped_files((".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"))

    # ── Modes ────────────────────────────────────────────────────────────

    @property
    def tool(self) -> Tool:
        return self._tool

    def set_tool(self, tool: Tool) -> None:
        self._tool = tool
        self.viewport().setCursor(
            Qt.CursorShape.CrossCursor if tool != Tool.SELECT else Qt.CursorShape.ArrowCursor
        )

    def set_edges_editable(self, editable: bool) -> None:
        self._edges_editable = editable

    def set_marks_visible(self, lanes: bool, bands: bool) -> None:
        """Show or hide the lane frames and band boxes (the early steps hide them)."""
        self.set_layer_visible("lanes", lanes)
        self.set_layer_visible("bands", bands)

    def set_focus(self, rect: Rect | None) -> None:
        """Fit the view to `rect` (the crop) instead of the whole image, from now on."""
        focus = None if rect is None else QRectF(rect.x, rect.y, rect.width, rect.height)
        if focus != self._focus:
            self._focus = focus
            if self.has_image:
                self.fit_to_view()

    def preview_rotation(self, degrees: float) -> None:
        """Turn the shown image by `degrees` (anticlockwise) at once, before the real straighten runs."""
        item = self._image_item
        if item is not None:
            item.setTransformOriginPoint(item.boundingRect().center())
            item.setRotation(-degrees)

    def show_level_guides(self, visible: bool) -> None:
        """Dashed horizontal lines across the image to line the bands up with."""
        self.clear_layer("guides")
        if not visible or not self.has_image:
            return
        self.layer("guides", z=7)
        rect = self.image_rect
        pen = _pen(Colors.ACCENT_PRIMARY, 1.0, Qt.PenStyle.DashLine)
        steps = LEVEL_GUIDES + 1
        for i in range(1, steps):
            y = rect.top() + rect.height() * i / steps
            line = QGraphicsLineItem(rect.left(), y, rect.right(), y)
            line.setPen(pen)
            line.setOpacity(0.55)
            self.add_to_layer("guides", line)

    def show_points(self, points: list[tuple[float, float]], pending: bool = False) -> None:
        """Numbered landmark markers; with `pending`, the last one waits for its partner."""
        self.clear_layer("points")
        self.layer("points", z=8)
        for i, (x, y) in enumerate(points):
            waiting = pending and i == len(points) - 1
            color = Colors.ACCENT_WARNING if waiting else Colors.ACCENT_PRIMARY
            reach = 6 / max(self.transform().m11(), 1e-6)
            ring = QGraphicsEllipseItem(QRectF(x - reach, y - reach, 2 * reach, 2 * reach))
            ring.setPen(_pen(color, 2.0))
            self.add_to_layer("points", ring)
            label = QGraphicsSimpleTextItem(str(i + 1))
            label.setBrush(QBrush(QColor(color)))
            label.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setPos(x + reach, y - 2 * reach)
            self.add_to_layer("points", label)

    def show_pointer(self, x: float | None, y: float | None, lane: Rect | None) -> None:
        """Where the user points, from any view: a crosshair, and the lane under it tinted."""
        self.clear_layer("pointer")
        if not self.has_image or (x is None and y is None):
            return
        self.layer("pointer", z=9)
        rect = self.image_rect
        if lane is not None:
            fill = QColor(Colors.ACCENT_PRIMARY)
            fill.setAlpha(28)
            box = QGraphicsRectItem(QRectF(lane.x, lane.y, lane.width, lane.height))
            box.setPen(QPen(Qt.PenStyle.NoPen))
            box.setBrush(QBrush(fill))
            self.add_to_layer("pointer", box)
        color = QColor(Colors.ACCENT_PRIMARY)  # visible on a light membrane and a dark one
        color.setAlpha(200)
        pen = QPen(color, 1, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        lines = []
        if x is not None:
            lines.append(QGraphicsLineItem(x, rect.top(), x, rect.bottom()))
        if y is not None:
            lines.append(QGraphicsLineItem(rect.left(), y, rect.right(), y))
        for line in lines:
            line.setPen(pen)
            self.add_to_layer("pointer", line)

    def leaveEvent(self, event) -> None:
        self.pointer_left.emit()
        super().leaveEvent(event)

    def show_overlay(self, rgb: np.ndarray | None) -> None:
        """A picture (H × W × 3, 0–1) laid over the blot, to check another image lines up."""
        self.clear_layer("blend")
        if rgb is None:
            return
        h, w = rgb.shape[:2]
        rgba = np.empty((h, w, 4), np.uint8)
        rgba[..., :3] = (np.clip(rgb, 0.0, 1.0) * 255).astype(np.uint8)
        rgba[..., 3] = 255
        image = QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
        item = QGraphicsPixmapItem(QPixmap.fromImage(image))
        item.setOpacity(self._blend_opacity)
        self.add_to_layer("blend", item)
        self.layer("blend", z=2)

    def set_blend_opacity(self, opacity: float) -> None:
        """How strongly the blended image shows (0–1), from now on."""
        self._blend_opacity = opacity

    def show_target(self, box: tuple[float, float, float, float] | None, label: str = "") -> None:
        """A dashed box in the accent colour, with `label` above it (the lanes to find)."""
        self.clear_layer("target")
        if box is None or not self.has_image:
            return
        self.layer("target", z=8)
        x, y, w, h = box
        frame = QGraphicsRectItem(QRectF(x, y, w, h))
        frame.setPen(_pen(Colors.ACCENT_PRIMARY, 2.0, Qt.PenStyle.DashLine))
        self.add_to_layer("target", frame)
        if label:
            text = QGraphicsSimpleTextItem(label)
            text.setBrush(QBrush(QColor(Colors.ACCENT_PRIMARY)))
            text.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations)
            text.setPos(x, y)
            text.moveBy(0, -16 / max(self.transform().m11(), 1e-6))
            self.add_to_layer("target", text)

    # ── Drawing ──────────────────────────────────────────────────────────

    def show_image(self, display: np.ndarray, saturated: np.ndarray, keep_view: bool) -> None:
        """Show `display` (grey, 0–1) with the clipped pixels of `saturated` tinted."""
        self.set_array(display, keep_view=keep_view)
        self.preview_rotation(0.0)
        self._show_saturation(saturated)
        self.view_changed.emit()

    def _show_saturation(self, saturated: np.ndarray) -> None:
        self.clear_layer("saturation")
        if not saturated.any():
            return
        color = QColor(Colors.ACCENT_DANGER)
        rgba = np.zeros((*saturated.shape, 4), np.uint8)
        rgba[saturated] = (color.red(), color.green(), color.blue(), 170)
        h, w = saturated.shape
        image = QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
        self.add_to_layer("saturation", QGraphicsPixmapItem(QPixmap.fromImage(image)))
        self.layer("saturation", z=3)

    def show_lanes(self, lanes: LaneGeometry, selected: int | None) -> None:
        self._lanes = lanes
        self.clear_layer("lanes")
        self.layer("lanes", z=4)
        edge = _pen(Colors.ACCENT_PRIMARY, 1.5, Qt.PenStyle.DashLine)
        for i, lane in enumerate(lanes.lanes):
            if i == selected:
                box = QGraphicsRectItem(
                    QRectF(lane.left, lanes.top, lane.width, lanes.bottom - lanes.top)
                )
                box.setPen(QPen(Qt.PenStyle.NoPen))
                fill = QColor(Colors.ACCENT_PRIMARY)
                fill.setAlpha(40)
                box.setBrush(QBrush(fill))
                self.add_to_layer("lanes", box)
            for x in (lane.left, lane.right):
                line = QGraphicsLineItem(x, lanes.top, x, lanes.bottom)
                line.setPen(edge)
                self.add_to_layer("lanes", line)
            label = QGraphicsSimpleTextItem(str(i + 1))
            label.setBrush(QBrush(QColor(Colors.ACCENT_PRIMARY)))
            label.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setPos(lane.centre - 3, lanes.top + 2)
            self.add_to_layer("lanes", label)

    def show_bands(
        self,
        bands: tuple[Band, ...],
        lanes: LaneGeometry,
        selected: Band | None,
        ladders: frozenset[int] = frozenset(),
    ) -> None:
        """Each band's integration window as a box; a ladder's marks as a line at each peak (they
        give sizes, not amounts, so they sit at their own heights, not in the protein rows).
        """
        self.clear_layer("bands")
        self.layer("bands", z=5)
        for band in bands:
            if not 0 <= band.lane < len(lanes):
                continue
            lane = lanes.lanes[band.lane]
            color = Colors.ACCENT_WARNING if band.manual else Colors.ACCENT_SUCCESS
            pen = _pen(color, 2.5 if band == selected else 1.2)
            if band.lane in ladders:
                mark = QGraphicsLineItem(
                    lane.left + 2, band.position + 0.5, lane.right - 2, band.position + 0.5
                )
                mark.setPen(pen)
                self.add_to_layer("bands", mark)
                continue
            box = QGraphicsRectItem(
                QRectF(lane.left + 2, band.top, lane.width - 4, band.bottom - band.top)
            )
            box.setPen(pen)
            self.add_to_layer("bands", box)

    def show_regions(self, crop: Rect | None, exclusions: tuple[Rect, ...]) -> None:
        """The crop as a bold frame with everything outside it dimmed, and the exclusions hatched."""
        self.clear_layer("regions")
        self.layer("regions", z=6)
        if crop is not None and self.has_image:
            frame = QRectF(crop.x, crop.y, crop.width, crop.height)
            whole = self.image_rect
            shade = QColor(0, 0, 0, 120)
            for part in (
                QRectF(whole.left(), whole.top(), whole.width(), frame.top() - whole.top()),
                QRectF(
                    whole.left(), frame.bottom(), whole.width(), whole.bottom() - frame.bottom()
                ),
                QRectF(whole.left(), frame.top(), frame.left() - whole.left(), frame.height()),
                QRectF(frame.right(), frame.top(), whole.right() - frame.right(), frame.height()),
            ):
                if part.width() > 0 and part.height() > 0:
                    dim = QGraphicsRectItem(part)
                    dim.setPen(QPen(Qt.PenStyle.NoPen))
                    dim.setBrush(QBrush(shade))
                    self.add_to_layer("regions", dim)
            box = QGraphicsRectItem(frame)
            box.setPen(_pen(Colors.ACCENT_PRIMARY, 3.0))
            self.add_to_layer("regions", box)
        for rect in exclusions:
            box = QGraphicsRectItem(QRectF(rect.x, rect.y, rect.width, rect.height))
            box.setPen(_pen(Colors.ACCENT_DANGER, 1.5))
            box.setBrush(QBrush(QColor(Colors.ACCENT_DANGER), Qt.BrushStyle.BDiagPattern))
            self.add_to_layer("regions", box)

    # ── Mouse ────────────────────────────────────────────────────────────

    def _edge_near(self, scene: QPointF) -> tuple[int, str] | None:
        reach = EDGE_GRAB_PX / max(self.transform().m11(), 1e-6)
        for i, lane in enumerate(self._lanes.lanes):
            for side, x in (("left", lane.left), ("right", lane.right)):
                if (
                    abs(scene.x() - x) <= reach
                    and self._lanes.top <= scene.y() <= self._lanes.bottom
                ):
                    return i, side
        return None

    def _is_shift(self, event) -> bool:
        return bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

    def mousePressEvent(self, event) -> None:
        if (
            event.button() != Qt.MouseButton.LeftButton
            or self._is_pan_press(event)
            or not self.has_image
        ):
            super().mousePressEvent(event)
            return
        scene = self.mapToScene(event.position().toPoint())
        edge = self._edge_near(scene) if self._edges_editable else None
        if edge is not None:
            self._drag_edge = edge
            self._drag_item = QGraphicsLineItem(
                scene.x(), self._lanes.top, scene.x(), self._lanes.bottom
            )
            self._drag_item.setPen(_pen(Colors.ACCENT_WARNING, 2))
        elif self._tool == Tool.POINT:
            self.point_clicked.emit(scene.x(), scene.y())
            event.accept()
            return
        elif self._tool != Tool.SELECT or self._is_shift(event):
            self._drag_item = QGraphicsRectItem(QRectF(scene, scene))
            self._drag_item.setPen(_pen(Colors.ACCENT_WARNING, 3.0, Qt.PenStyle.DashLine))
        else:
            lane = self._lanes.lane_at(scene.x())
            self.lane_clicked.emit(-1 if lane is None else lane, scene.y())
            event.accept()
            return
        self._drag_start = scene
        self.scene().addItem(self._drag_item)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        scene = self.mapToScene(event.position().toPoint())
        if self._drag_item is None:
            if self.has_image:
                self.hovered.emit(scene.x(), scene.y())
                near = self._edges_editable and self._edge_near(scene) is not None
                self.viewport().setCursor(
                    Qt.CursorShape.SplitHCursor if near else self._idle_cursor()
                )
            super().mouseMoveEvent(event)
            return
        if isinstance(self._drag_item, QGraphicsLineItem):
            self._drag_item.setLine(scene.x(), self._lanes.top, scene.x(), self._lanes.bottom)
        elif self._drag_start is not None:
            self._drag_item.setRect(QRectF(self._drag_start, scene).normalized())
        event.accept()

    def _idle_cursor(self) -> Qt.CursorShape:
        return (
            Qt.CursorShape.CrossCursor if self._tool != Tool.SELECT else Qt.CursorShape.ArrowCursor
        )

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_item is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        scene = self.mapToScene(event.position().toPoint())
        item, self._drag_item = self._drag_item, None
        self.scene().removeItem(item)
        if self._drag_edge is not None:
            lane, side = self._drag_edge
            self._drag_edge = None
            self.edge_moved.emit(lane, side, scene.x())
        elif self._drag_start is not None:
            rect = QRectF(self._drag_start, scene).normalized()
            if rect.width() >= 2 and rect.height() >= 2:
                self._emit_rect(rect)
        self._drag_start = None
        event.accept()

    def _emit_rect(self, rect: QRectF) -> None:
        if self._tool == Tool.SELECT:  # Shift+drag: a band window in the lane under its centre
            lane = self._lanes.lane_at(rect.center().x())
            if lane is not None:
                self.window_drawn.emit(lane, rect.top(), rect.bottom())
            return
        box = Rect(int(rect.left()), int(rect.top()), int(rect.width()), int(rect.height()))
        self.rect_drawn.emit(self._tool, box)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.has_image:
            scene = self.mapToScene(event.position().toPoint())
            lane = self._lanes.lane_at(scene.x())
            if lane is not None:
                self.band_requested.emit(lane, scene.y())
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self.has_image:
            scene = self.mapToScene(event.pos())
            self.context_requested.emit(scene.x(), scene.y(), event.globalPos())
            event.accept()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.view_changed.emit()

    def fit_to_view(self) -> None:
        super().fit_to_view()
        if self._focus is not None and self.has_image:
            self.fitInView(self._focus.adjusted(-8, -8, 8, 8), Qt.AspectRatioMode.KeepAspectRatio)
        self.view_changed.emit()
