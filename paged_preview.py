"""Continuous editable page previews; only nearby pages retain rendered canvases."""
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import QScrollArea, QWidget, QVBoxLayout, QLabel, QFrame
from watermark_canvas import WatermarkCanvas
from loading_widgets import LoadingOverlay


class PageFrame(QFrame):
    def __init__(self, index, size, parent):
        super().__init__(parent)
        self.index, self.size, self.canvas = index, size, None
        self.setStyleSheet("PageFrame {background: rgba(248,252,255,90); border: 1px solid rgba(255,255,255,170); border-radius: 16px;}")
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(8, 4, 8, 8)
        self.layout.setSpacing(2)
        self.caption = QLabel(f"第 {index + 1} 页")
        self.caption.setStyleSheet("color: #6982a4; font-size: 12px; padding: 4px;")
        self.layout.addWidget(self.caption)
        self.placeholder = QLabel("正在加载页面…")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setStyleSheet("background: white; color: #8994a8;")
        self.layout.addWidget(self.placeholder, 1)


class PagedPreview(QScrollArea):
    canvas_created = Signal(object)
    load_requested = Signal(int)
    page_changed = Signal(int)
    zoom_changed = Signal(float)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMinimumSize(300, 250)
        self.body = QWidget()
        self.layout = QVBoxLayout(self.body)
        self.layout.setContentsMargins(0, 0, 4, 0)
        self.layout.setSpacing(14)
        self.setWidget(self.body)
        self.frames = []
        self.current_index = 0
        self.relayout = False
        self.jumping = False
        self.sizing = False
        self.zoom_factor = 1.0
        self.blank = True
        self.global_loading = False
        self.global_error = ''
        self.loading_message = '正在加载页面…'
        self.loading_overlay = LoadingOverlay(self.viewport())
        self.load_timer = QTimer(self)
        self.load_timer.setSingleShot(True)
        self.load_timer.setInterval(25)
        self.load_timer.timeout.connect(self.update_visible)
        self.verticalScrollBar().valueChanged.connect(self.scrolled)

    @property
    def canvases(self):
        return [frame.canvas for frame in self.frames if frame.canvas is not None]

    def set_pages(self, sizes, blank=False):
        self.load_timer.stop()
        self.relayout = True
        self.blank = blank
        self.global_error = ''
        while self.layout.count():
            widget = self.layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.frames = [PageFrame(i, size, self.body) for i, size in enumerate(sizes)]
        for frame in self.frames:
            self.layout.addWidget(frame, 0, Qt.AlignmentFlag.AlignHCenter)
        if blank and self.frames:
            self.frames[0].caption.setText("空白画布 · 可先设计水印样式")
        self.current_index = 0
        self.size_pages()
        self.verticalScrollBar().setValue(0)
        self.relayout = False
        if self.frames:
            self.canvas_for(0)
        self.load_timer.start()
        self.update_loading()

    def size_pages(self):
        if self.sizing:
            return
        self.sizing = True
        # The current viewport changes when a scrollbar appears. Sizing the
        # content from it creates a scrollbar/resize feedback loop. Reserve a
        # stable margin using the full available viewport instead.
        available = self.maximumViewportSize()
        width = max(100, round(max(280, available.width() - 32) * self.zoom_factor))
        self.body.setFixedWidth(width + 8)
        for frame in self.frames:
            page_width, page_height = frame.size
            frame.setFixedSize(width, max(140, round((width - 16) * page_height / page_width) + 62))
        height = sum(frame.height() for frame in self.frames) + max(0, len(self.frames)-1)*self.layout.spacing()
        self.body.setFixedHeight(max(1, height))
        self.layout.activate()
        self.sizing = False
        self.loading_overlay.setGeometry(self.viewport().rect())

    def canvas_for(self, index):
        frame = self.frames[index]
        if frame.canvas is None:
            canvas = WatermarkCanvas()
            canvas.setMinimumSize(1, 1)
            canvas.set_document({"width": frame.size[0], "height": frame.size[1]}, index)
            frame.layout.removeWidget(frame.placeholder)
            frame.placeholder.hide()
            frame.layout.addWidget(canvas, 1)
            frame.canvas = canvas
            canvas.scroll_requested.connect(self.scroll_by)
            self.canvas_created.emit(canvas)
            self.load_requested.emit(index)
        self.update_loading()
        return frame.canvas

    def visible_indices(self):
        top = self.verticalScrollBar().value()
        bottom = top + self.viewport().height()
        return [frame.index for frame in self.frames
                if frame.y() <= bottom and frame.y() + frame.height() >= top]

    def update_visible(self):
        if not self.frames:
            return
        visible = self.visible_indices() or [self.current_index]
        keep = set(range(max(0, min(visible) - 1), min(len(self.frames), max(visible) + 2)))
        keep.add(self.current_index)
        for index in sorted(keep):
            self.canvas_for(index)
        # Bound PDF raster and watermark pixmap memory as the document is scrolled.
        for frame in self.frames:
            if frame.index not in keep and frame.canvas is not None:
                frame.layout.removeWidget(frame.canvas)
                frame.canvas.hide()
                frame.canvas.deleteLater()
                frame.canvas = None
                frame.placeholder.show()
                frame.layout.addWidget(frame.placeholder, 1)
        self.update_loading()

    def scrolled(self, value):
        if self.relayout or not self.frames:
            return
        if not self.jumping:
            probe = value + min(80, self.viewport().height() // 4)
            index = next((frame.index for frame in self.frames
                          if frame.y() <= probe < frame.y() + frame.height()), self.current_index)
            if index != self.current_index:
                self.current_index = index
                self.page_changed.emit(index)
        self.load_timer.start()
        self.update_loading()

    def scroll_to(self, index):
        if not 0 <= index < len(self.frames):
            return
        self.current_index = index
        self.canvas_for(index)
        self.jumping = True
        self.verticalScrollBar().setValue(self.frames[index].y())
        self.jumping = False
        self.load_timer.start()

    def scroll_by(self, delta):
        bar = self.verticalScrollBar()
        distance = round(delta / 120 * max(60, bar.singleStep() * 3))
        bar.setValue(bar.value() - distance)

    def set_loading(self, enabled, message='正在加载页面…'):
        self.global_loading = bool(enabled)
        self.loading_message = message
        self.global_error = ''
        self.update_loading()

    def set_error(self, message, page=None):
        if page is None:
            self.global_loading = False
            self.global_error = '页面加载失败：' + message
        elif 0 <= page < len(self.frames) and self.frames[page].canvas is not None:
            self.frames[page].canvas.load_error = '页面加载失败：' + message
        self.update_loading()

    def update_loading(self):
        if self.global_error:
            self.loading_overlay.display(True, self.global_error, False)
            return
        if self.global_loading:
            self.loading_overlay.display(True, self.loading_message)
            return
        canvas = self.frames[self.current_index].canvas if self.frames and 0 <= self.current_index < len(self.frames) else None
        if canvas is not None and canvas.load_error:
            self.loading_overlay.display(True, canvas.load_error, False)
        else:
            self.loading_overlay.display(not self.blank and (canvas is None or not canvas.has_background))

    def zoom_by(self, delta, global_position=None):
        if not self.frames or not delta:
            return
        factor = min(4.0, max(.25, self.zoom_factor * 1.15 ** max(-8, min(8, delta / 120))))
        if abs(factor-self.zoom_factor) < .0001:
            return
        point = self.viewport().mapFromGlobal(global_position.toPoint()) if global_position is not None else self.viewport().rect().center()
        content_point = self.body.mapFrom(self.viewport(), point)
        x, y = content_point.x(), content_point.y()
        frame = next((frame for frame in self.frames if frame.y() <= y < frame.y()+frame.height()), self.frames[self.current_index])
        local_x, local_y = (x-frame.x())/frame.width(), (y-frame.y())/frame.height()
        self.relayout = True
        self.zoom_factor = factor
        self.size_pages()
        self.horizontalScrollBar().setValue(round(frame.x()+local_x*frame.width()-point.x()))
        self.verticalScrollBar().setValue(round(frame.y()+local_y*frame.height()-point.y()))
        self.relayout = False
        self.zoom_changed.emit(factor)
        self.load_timer.start()
        self.update_loading()

    def fit_width(self):
        self.relayout = True
        self.zoom_factor = 1.0
        self.size_pages()
        self.horizontalScrollBar().setValue(0)
        if self.frames:
            self.verticalScrollBar().setValue(self.frames[self.current_index].y())
        self.relayout = False
        self.zoom_changed.emit(1.0)
        self.load_timer.start()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and not event.modifiers() & Qt.KeyboardModifier.AltModifier:
            delta = event.angleDelta().y() or event.angleDelta().x() or event.pixelDelta().y()
            self.zoom_by(delta, event.globalPosition())
            event.accept()
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "frames") and not self.sizing:
            self.relayout = True
            self.size_pages()
            self.relayout = False
            self.load_timer.start()
