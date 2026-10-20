"""Object-level watermark editing over a rendered, unchanged PDF page."""
from __future__ import annotations
import io
from PIL import Image
from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QPixmap, QTransform, QPainter, QPen, QColor, QBrush
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QGraphicsItem
from watermark_engine import WatermarkStyle, layer_assets
from effect_layers import EFFECT_MODES, glass_background, glass_asset, png_bytes


class WatermarkItem(QGraphicsPixmapItem):
    def __init__(self, uid, pixmap, width, height, canvas, kind='text'):
        super().__init__(pixmap)
        self.uid, self.canvas = uid, canvas
        self.kind = kind
        self.logical_width, self.logical_height = width, height
        self.setOffset(-pixmap.width() / 2, -pixmap.height() / 2)
        self.setTransform(QTransform.fromScale(width / pixmap.width(), height / pixmap.height()))
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
            QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        if kind == 'moire':
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
            self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self.setToolTip('全图摩尔纹：从水印对象列表选中后调整参数；画布点击可选中其他水印')
        self.setShapeMode(QGraphicsPixmapItem.ShapeMode.BoundingRectShape)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and not self.canvas.rebuilding:
            inset_x, inset_y = min(1, self.logical_width / 2), min(1, self.logical_height / 2)
            x = min(self.canvas.page_width + self.logical_width / 2 - inset_x,
                    max(-self.logical_width / 2 + inset_x, value.x()))
            y = min(self.canvas.page_height + self.logical_height / 2 - inset_y,
                    max(-self.logical_height / 2 + inset_y, value.y()))
            return QPointF(x, y)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and not self.canvas.rebuilding:
            self.canvas.moved.emit(self.uid, value.x() / self.canvas.page_width,
                                   value.y() / self.canvas.page_height)
            if self.kind == 'glass':
                self.canvas.update_glass_item(self)
        return super().itemChange(change, value)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.canvas.drag_started.emit(self.uid)
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.canvas.copy_drag.emit(self.uid)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.canvas.drag_finished.emit(self.uid)

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        if self.isSelected():
            pen = QPen(QColor("#3563d6"), 1.6, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())


class RepeatedItem(QGraphicsPixmapItem):
    def __init__(self, pixmap, uid, canvas):
        super().__init__(pixmap)
        self.uid, self.canvas = uid, canvas
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setShapeMode(QGraphicsPixmapItem.ShapeMode.BoundingRectShape)
        self.setToolTip("点击选择此平铺水印；拖动蓝框中的主水印调整排列")

    def mousePressEvent(self, event):
        self.canvas.selected.emit(self.uid)
        event.accept()


class WatermarkCanvas(QGraphicsView):
    activated = Signal(int)
    scroll_requested = Signal(int)
    selected = Signal(object)
    moved = Signal(str, float, float)
    copy_drag = Signal(str)
    drag_started = Signal(str)
    drag_finished = Signal(str)
    delete_requested = Signal()
    duplicate_requested = Signal()
    rotate_requested = Signal(int)
    problem = Signal(str)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setStyleSheet("background: transparent; border: none; border-radius: 12px;")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumSize(300, 250)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.page_width, self.page_height = 960.0, 540.0
        self.page_index = 0
        self.rebuilding = False
        self.items_by_uid = {}
        self.overlays = []
        self.page_image = Image.new('RGBA', (960, 540), 'white')
        self.glass_context = {}
        self.current_style = None
        self.has_background = False
        self.load_error = ''
        self.page_clip = self.scene().addRect(QRectF(0, 0, 960, 540),
            QPen(Qt.PenStyle.NoPen), QBrush(Qt.BrushStyle.NoBrush))
        self.page_clip.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape, True)
        self.page_clip.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.scene().selectionChanged.connect(self.selection_changed)
        self.background = self.scene().addRect(QRectF(0, 0, 960, 540), QPen(Qt.PenStyle.NoPen), QColor("white"))
        self.background.setZValue(-10000)
        self.scene().setSceneRect(0, 0, 960, 540)

    def set_document(self, data=None, page_index=0):
        self.rebuilding = True
        self.scene().removeItem(self.background)
        if data and data.get("png"):
            self.has_background = True
            self.load_error = ''
            self.page_width, self.page_height = data["width"], data["height"]
            pixmap = QPixmap()
            pixmap.loadFromData(data["png"], "PNG")
            self.background = self.scene().addPixmap(pixmap)
            self.background.setTransform(QTransform.fromScale(self.page_width / pixmap.width(), self.page_height / pixmap.height()))
            with Image.open(io.BytesIO(data['png'])) as source:
                page_image = source.convert('RGBA')
        else:
            self.has_background = False
            self.load_error = ''
            self.page_width = data["width"] if data else 960.0
            self.page_height = data["height"] if data else 540.0
            self.background = self.scene().addRect(QRectF(0, 0, self.page_width, self.page_height), QPen(Qt.PenStyle.NoPen), QColor("white"))
            scale = min(1, 1450 / self.page_width, 1100 / self.page_height)
            page_image = Image.new('RGBA', (max(1, round(self.page_width * scale)),
                                           max(1, round(self.page_height * scale))), 'white')
        self.page_image.close()
        self.page_image = page_image
        self.background.setZValue(-10000)
        self.page_index = page_index
        self.page_clip.setRect(0, 0, self.page_width, self.page_height)
        self.scene().setSceneRect(0, 0, self.page_width, self.page_height)
        self.rebuilding = False
        self.fit_page()

    def refresh(self, style: WatermarkStyle, selected_uid: str | None):
        self.rebuilding = True
        for item in self.overlays:
            item.setParentItem(None)
            self.scene().removeItem(item)
        self.overlays.clear()
        self.items_by_uid.clear()
        for layer, background in self.glass_context.values():
            background.close()
        self.glass_context.clear()
        self.current_style = style
        working = self.page_image.copy()
        errors = []
        for index, layer in enumerate(style.layers):
            if layer.page_index is not None and layer.page_index != self.page_index:
                continue
            try:
                anchor_x, anchor_y = layer.x * self.page_width, layer.y * self.page_height
                glass_base = None
                if layer.mode == 'glass':
                    glass_base = glass_background(layer, working, self.page_width)
                    self.glass_context[layer.uid] = (layer, glass_base)
                cached_id, cached_pixmap = None, None
                for cx, cy, width, height, mark in layer_assets(layer, working, self.page_width,
                        self.page_height, include_anchor=True, glass_base=glass_base):
                    try:
                        if layer.mode not in EFFECT_MODES and cached_id == id(mark):
                            pixmap = cached_pixmap
                        else:
                            pixmap = QPixmap()
                            pixmap.loadFromData(png_bytes(mark), 'PNG')
                            cached_id, cached_pixmap = id(mark), pixmap
                        primary = layer.mode == 'moire' or (abs(cx-anchor_x) < .01 and abs(cy-anchor_y) < .01)
                        if primary:
                            item = WatermarkItem(layer.uid, pixmap, width, height, self, layer.mode)
                            self.items_by_uid[layer.uid] = item
                        else:
                            item = RepeatedItem(pixmap, layer.uid, self)
                            item.setOffset(-pixmap.width() / 2, -pixmap.height() / 2)
                            item.setTransform(QTransform.fromScale(width / pixmap.width(), height / pixmap.height()))
                        self.scene().addItem(item)
                        item.setParentItem(self.page_clip)
                        item.setPos(cx, cy)
                        item.setZValue(index * 10 + int(primary))
                        if primary:
                            item.setSelected(layer.uid == selected_uid)
                        self.overlays.append(item)
                        working.alpha_composite(mark, (round(cx * working.width / self.page_width - mark.width / 2),
                                                       round(cy * working.height / self.page_height - mark.height / 2)))
                    finally:
                        if layer.mode in EFFECT_MODES:
                            mark.close()
            except Exception as error:
                errors.append(str(error))
        working.close()
        self.rebuilding = False
        self.problem.emit("；".join(errors))

    def split_drag_item(self, old_uid: str, new_uid: str):
        """Leave the original in place while dragging the newly identified copy."""
        dragged = self.items_by_uid[old_uid]
        self.rebuilding = True
        fixed = WatermarkItem(old_uid, dragged.pixmap(), dragged.logical_width, dragged.logical_height, self, dragged.kind)
        self.scene().addItem(fixed)
        fixed.setParentItem(self.page_clip)
        fixed.setPos(dragged.pos())
        fixed.setZValue(dragged.zValue())
        self.overlays.append(fixed)
        dragged.uid = new_uid
        dragged.setZValue(len(self.overlays) * 10 + 1)
        self.items_by_uid[old_uid] = fixed
        self.items_by_uid[new_uid] = dragged
        if dragged.kind == 'glass' and old_uid in self.glass_context:
            old_layer, background = self.glass_context[old_uid]
            new_layer = next(layer for layer in self.current_style.layers if layer.uid == new_uid)
            self.glass_context[new_uid] = (new_layer, background.copy())
        self.scene().clearSelection()
        dragged.setSelected(True)
        self.rebuilding = False

    def update_glass_item(self, item):
        context = self.glass_context.get(item.uid)
        if context is None:
            return
        layer, background = context
        with glass_asset(layer, background, self.page_width, self.page_height, item.pos().x(), item.pos().y()) as asset:
            pixmap = QPixmap()
            pixmap.loadFromData(png_bytes(asset), 'PNG')
        item.setPixmap(pixmap)
        item.setOffset(-pixmap.width() / 2, -pixmap.height() / 2)
        item.setTransform(QTransform.fromScale(item.logical_width / pixmap.width(), item.logical_height / pixmap.height()))

    def choose(self, uid):
        self.rebuilding = True
        self.scene().clearSelection()
        item = self.items_by_uid.get(uid)
        if item:
            item.setSelected(True)
        self.rebuilding = False

    def selection_changed(self):
        if not self.rebuilding:
            items = self.scene().selectedItems()
            self.selected.emit(items[0].uid if items and isinstance(items[0], WatermarkItem) else None)

    def fit_page(self):
        self.fitInView(self.scene().sceneRect().adjusted(-12, -12, 12, 12), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_page()

    def mousePressEvent(self, event):
        self.activated.emit(self.page_index)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_requested.emit()
            event.accept()
        elif event.key() == Qt.Key.Key_D and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.duplicate_requested.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x() or event.pixelDelta().y() or event.pixelDelta().x()
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            if delta:
                self.rotate_requested.emit(5 if delta > 0 else -5)
            event.accept()
        else:
            if delta:
                self.scroll_requested.emit(delta)
                event.accept()
            else:
                event.ignore()
