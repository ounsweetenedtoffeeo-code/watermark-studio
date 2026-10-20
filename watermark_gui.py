"""Chinese desktop GUI for the local PPT/PDF watermark tool."""
from __future__ import annotations

import os
import copy
import uuid
import queue
import sys
import subprocess
import tempfile
import threading
import traceback
from collections import deque
from pathlib import Path

# Run local batch jobs without importing Qt or loading the user interface.
if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--privacy-task":
    import json
    from privacy_engine import execute
    try:
        request = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        result = execute(request["operation"], request["paths"], request.get("options", {}))
    except Exception as error:
        result = [{"ok": False, "error": str(error)}]
    Path(sys.argv[3]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(0 if all(item.get("ok") for item in result) else 1)

# Handle the PowerPoint helper before starting Qt or importing GUI libraries.
if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--powerpoint":
    from watermark_engine import powerpoint_export
    try:
        powerpoint_export(sys.argv[2], sys.argv[3])
    except Exception as error:
        Path(sys.argv[3] + ".error.txt").write_text(str(error), encoding="utf-8")
        if sys.stderr is not None:
            print(str(error), file=sys.stderr)
        sys.exit(1)
    sys.exit(0)

from PySide6.QtCore import QThread, Signal, Qt, QTimer, QUrl, QEvent, QSize
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QPixmap, QGuiApplication, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox,
    QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter,
    QStackedWidget, QVBoxLayout, QWidget)

from watermark_engine import (Cancelled, DocumentInfo, PasswordRequired,
    WatermarkSettings, check_cancel, export_pdf, export_image, font_choices, prepare_document,
    render_preview, same_path, unused_destination, WatermarkLayer, WatermarkStyle, render_background,
    document_page_sizes, default_layer)
from watermark_canvas import WatermarkCanvas
from paged_preview import PagedPreview
from style_store import StyleStore
from number_controls import IntSpinBox, DoubleSpinBox
from glass_theme import GlassRoot, GlassCard, STYLE, app_icon, line_icon, decorate_button, apply_theme, message_box
from edit_history import EditHistory, EditState
from loading_widgets import BusySpinner
from export_naming import output_name, numbered_name


class Executor(QThread):
    completed = Signal(int, object)
    progress = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs = queue.Queue()
        self.serial = 0

    def submit(self, function, cancel: threading.Event) -> int:
        self.serial += 1
        self.jobs.put((self.serial, function, cancel))
        return self.serial

    def stop(self):
        self.jobs.put(None)

    def run(self):
        while True:
            job = self.jobs.get()
            if job is None:
                break
            identifier, function, cancel = job
            try:
                check_cancel(cancel)
                value = function()
                result = {"value": value}
            except Exception as error:
                result = {"error": error, "trace": traceback.format_exc()}
            self.completed.emit(identifier, result)


class DropArea(GlassCard):
    files = Signal(list)

    def __init__(self):
        super().__init__(radius=19, tint=82)
        self.setAcceptDrops(True)
        self.setMinimumHeight(138)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 18)
        layout.setSpacing(7)
        symbol = QLabel()
        self.symbol = symbol
        symbol.setPixmap(line_icon("upload", "#668ee0").pixmap(QSize(29, 29)))
        symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("拖入文件，开始添加水印")
        self.title = title
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setObjectName("section")
        subtitle = QLabel("PPT · PDF · PNG · JPG · 更多图片")
        self.subtitle = subtitle
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setObjectName("muted")
        subtitle.setWordWrap(True)
        choose = QPushButton("选择文件")
        self.choose = choose
        choose.setFixedWidth(135)
        decorate_button(choose, "folder")
        choose.clicked.connect(self.choose_files)
        layout.addWidget(symbol)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(choose, alignment=Qt.AlignmentFlag.AlignHCenter)

    def set_compact(self, enabled):
        self.symbol.setVisible(not enabled)
        self.subtitle.setVisible(not enabled)
        self.title.setText("拖入更多文件，或点击选择" if enabled else "拖入文件，开始添加水印")
        self.setMinimumHeight(80 if enabled else 138)
        self.layout().setContentsMargins(12, 10 if enabled else 16, 12, 13 if enabled else 18)

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "导入 PPT、PDF 或图片", "",
            "所有支持的文件 (*.ppt *.pptx *.pdf *.png *.jpg *.jpeg *.jfif *.webp *.bmp *.gif *.tif *.tiff *.ico *.avif *.jp2 *.tga);;"
            "图片 (*.png *.jpg *.jpeg *.jfif *.webp *.bmp *.gif *.tif *.tiff *.ico *.avif *.jp2 *.tga);;"
            "PPT / PDF (*.ppt *.pptx *.pdf);;所有文件 (*)")
        if paths:
            self.files.emit(paths)

    def highlight(self, enabled):
        self.tint = 160 if enabled else 82
        self.update()

    def dragEnterEvent(self, event):
        if self.isEnabled() and event.mimeData().hasUrls():
            if any(url.isLocalFile() for url in event.mimeData().urls()):
                event.acceptProposedAction()
                self.highlight(True)

    def dragLeaveEvent(self, event):
        self.highlight(False)
        event.accept()

    def dropEvent(self, event):
        self.highlight(False)
        if self.isEnabled():
            paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            self.files.emit(paths)
            event.acceptProposedAction()


class Preview(QLabel):
    def __init__(self):
        super().__init__("导入文件后，在这里预览水印效果\n\n调整参数会自动更新预览")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(200, 200)
        self.setStyleSheet("background: #e9edf4; border-radius: 9px; color: #8994a8;")
        self.original = QPixmap()

    def show_png(self, data):
        self.original.loadFromData(data, "PNG")
        self.fit()

    def clear_preview(self):
        self.original = QPixmap()
        self.clear()
        self.setText("导入文件后，在这里预览水印效果\n\n调整参数会自动更新预览")

    def fit(self):
        if not self.original.isNull():
            self.setPixmap(self.original.scaled(max(1, self.width() - 30), max(1, self.height() - 30),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


def card(compact=False) -> tuple[QFrame, QVBoxLayout]:
    frame = GlassCard()
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 14, 18, 15) if compact else layout.setContentsMargins(22, 19, 22, 20)
    layout.setSpacing(6 if compact else 9)
    return frame, layout


def spin(minimum, maximum, value, suffix=""):
    widget = IntSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


def decimal_spin(minimum, maximum, value, suffix=''):
    widget = DoubleSpinBox()
    widget.setRange(minimum, maximum)
    widget.setDecimals(1)
    widget.setSingleStep(.5)
    widget.setValue(value)
    widget.setSuffix(suffix)
    widget.setKeyboardTracking(False)
    return widget


class MainWindow(QMainWindow):
    def __init__(self, styles_directory=None):
        super().__init__()
        self.setWindowTitle("PPT / PDF / 图片水印工具")
        self.setWindowIcon(app_icon())
        self.resize(1360, 1000)
        self.setMinimumSize(1000, 680)
        self.setAcceptDrops(True)
        self.cache = tempfile.TemporaryDirectory(prefix="ppt_pdf_watermark_")
        self.store = StyleStore(styles_directory)
        self.watermark_style = self.store.current()
        self.selected_uid = self.watermark_style.layers[0].uid if self.watermark_style.layers else None
        self.properties_uid = None
        self.syncing = False
        self.busy = False
        self.closing = False
        self.pending = deque()
        self.current_page = 0
        self.last_folder = ""
        self.operation_cancel = threading.Event()
        self.preview_cancel = threading.Event()
        self.preview_version = 0
        self.preview_source = None
        self.page_sizes_pending = False
        self.background_pending = set()
        self.privacy_panel = None
        self.alt_pressed = False
        self.ctrl_pressed = False
        self.wheel_remainder = 0
        self.history = EditHistory()
        self.drag_before = None
        self.privacy_busy = False
        self.executor = Executor(self)
        self.callbacks = {}
        self.executor.completed.connect(self.job_complete)
        self.executor.progress.connect(self.set_status)
        self.executor.finished.connect(self.worker_stopped)
        self.executor.start()
        self.edit_timer = QTimer(self)
        self.edit_timer.setSingleShot(True)
        self.edit_timer.setInterval(90)
        self.edit_timer.timeout.connect(self.refresh_canvas)
        apply_theme(QApplication.instance())
        self.build_ui()
        self.setStyleSheet(STYLE)
        QApplication.instance().installEventFilter(self)
        self.refresh_styles()
        self.refresh_layers()
        self.refresh_canvas()
        if self.store.load_error:
            self.set_status(self.store.load_error)

    def build_ui(self):
        root = GlassRoot()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(18, 12, 18, 14)
        main.setSpacing(10)
        banner = GlassCard(radius=24, tint=78)
        header = QHBoxLayout(banner)
        header.setContentsMargins(24, 16, 24, 19)
        header.setSpacing(14)
        brand_icon = QLabel()
        brand_icon.setPixmap(app_icon().pixmap(QSize(52, 52)))
        brand_icon.setFixedSize(56, 56)
        header.addWidget(brand_icon)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("水印工具")
        self.title_label = title
        title.setObjectName("title")
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(title)
        self.header_spinner = BusySpinner(size=24)
        self.header_spinner.setToolTip('正在处理或加载页面…')
        title_row.addWidget(self.header_spinner)
        title_row.addStretch()
        description = QLabel("PPT · PDF · 图片    /    拖动编辑 · 命名样式")
        description.setObjectName("muted")
        description.setWordWrap(True)
        titles.addLayout(title_row)
        titles.addWidget(description)
        header.addLayout(titles)
        header.addStretch()
        local_badge = QLabel("本地处理")
        local_badge.setObjectName("badge")
        local_badge.setFixedHeight(30)
        self.styles = QComboBox()
        self.styles.setMinimumWidth(170)
        self.styles.setToolTip("选择一个样式；该样式也会成为下次启动的默认样式")
        self.styles.currentTextChanged.connect(self.select_style)
        save = QPushButton("保存样式…")
        decorate_button(save, "save")
        save.clicked.connect(self.save_style)
        self.style_label = QLabel("样式")
        self.style_save = save
        header.addWidget(self.style_label)
        header.addWidget(self.styles)
        header.addWidget(save)
        header.addSpacing(10)
        self.usage_button = QPushButton("使用说明")
        self.conversion_button = QPushButton("转换列表")
        decorate_button(self.usage_button, "book")
        decorate_button(self.conversion_button, "convert")
        self.usage_button.clicked.connect(lambda: self.show_guide("user_guide"))
        self.conversion_button.clicked.connect(lambda: self.show_guide("conversion_matrix"))
        header.addWidget(self.usage_button)
        header.addWidget(self.conversion_button)
        header.addWidget(local_badge)
        main.addWidget(banner)
        tabs = QHBoxLayout()
        self.editor_tab = QPushButton("可视水印")
        self.privacy_tab = QPushButton("来源信息 · 隐形水印")
        decorate_button(self.editor_tab, "layers")
        decorate_button(self.privacy_tab, "preview")
        self.editor_tab.setObjectName("primary")
        self.editor_tab.clicked.connect(lambda: self.switch_workspace(0))
        self.privacy_tab.clicked.connect(lambda: self.switch_workspace(1))
        tabs.addWidget(self.editor_tab); tabs.addWidget(self.privacy_tab); tabs.addStretch()
        main.addLayout(tabs)
        self.workspace_stack = QStackedWidget()
        editor = QWidget()
        self.workspace_stack.addWidget(editor)
        self.workspace_stack.addWidget(QWidget())
        main.addWidget(self.workspace_stack, 1)
        main = QVBoxLayout(editor)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(8)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(412)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 2, 0)
        left_layout.setSpacing(6)
        source, layout = card(compact=True)
        section = QLabel("文件")
        section.setObjectName("section")
        source_heading = QHBoxLayout()
        source_icon = QLabel(); source_icon.setPixmap(line_icon("folder").pixmap(QSize(19,19)))
        source_heading.addWidget(source_icon); source_heading.addWidget(section); source_heading.addStretch()
        accepted = QLabel("支持批量拖入"); accepted.setObjectName("muted")
        source_heading.addWidget(accepted)
        layout.addLayout(source_heading)
        self.drop_area = DropArea()
        self.drop_area.files.connect(self.import_files)
        layout.addWidget(self.drop_area)
        self.files = QListWidget()
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files.setFixedHeight(78)
        self.files.currentRowChanged.connect(self.file_changed)
        layout.addWidget(self.files)
        row = QHBoxLayout()
        self.file_count = QLabel("尚未导入文件")
        self.file_count.setObjectName("muted")
        self.remove_button = QPushButton("移除文件")
        self.remove_button.setObjectName("link")
        self.remove_button.clicked.connect(self.remove_file)
        row.addWidget(self.file_count)
        row.addStretch()
        row.addWidget(self.remove_button)
        layout.addLayout(row)
        self.open_source_button = QPushButton("打开文件所在文件夹")
        decorate_button(self.open_source_button, "folder")
        self.open_source_button.setEnabled(False)
        self.open_source_button.setToolTip("打开当前选中文件的文件夹，并在资源管理器中选中原文件")
        self.open_source_button.clicked.connect(self.open_source_folder)
        layout.addWidget(self.open_source_button)
        note = QLabel("PPT 自动转 PDF，需要 PowerPoint 或 LibreOffice。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        left_layout.addWidget(source)

        self.layer_card, layout = card(compact=True)
        heading = QHBoxLayout()
        section = QLabel("水印对象")
        section.setObjectName("section")
        layer_icon = QLabel(); layer_icon.setPixmap(line_icon("layers").pixmap(QSize(19,19)))
        heading.addWidget(layer_icon); heading.addWidget(section)
        heading.addStretch()
        text_button = QPushButton("文字")
        image_button = QPushButton("图片")
        decorate_button(text_button, "text")
        decorate_button(image_button, "image")
        text_button.clicked.connect(self.add_text)
        image_button.clicked.connect(self.add_image)
        heading.addWidget(text_button)
        heading.addWidget(image_button)
        layout.addLayout(heading)
        effects = QHBoxLayout()
        self.glass_button = QPushButton('玻璃长条')
        self.moire_button = QPushButton('摩尔纹')
        decorate_button(self.glass_button, 'glass')
        decorate_button(self.moire_button, 'moire')
        self.glass_button.setToolTip('添加模糊下方画面的磨砂玻璃长条，可设置长度、圆角和模糊度')
        self.moire_button.setToolTip('添加覆盖整页的摩尔纹，可调节疏密、干涉角度和强度')
        self.glass_button.clicked.connect(self.add_glass)
        self.moire_button.clicked.connect(self.add_moire)
        effects.addWidget(self.glass_button)
        effects.addWidget(self.moire_button)
        layout.addLayout(effects)
        self.layer_list = QListWidget()
        self.layer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.layer_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.layer_list.setWordWrap(False)
        self.layer_list.setFixedHeight(100)
        self.layer_list.currentRowChanged.connect(self.layer_row_changed)
        layout.addWidget(self.layer_list)
        actions = QHBoxLayout()
        self.layer_count = QLabel()
        self.layer_count.setObjectName("muted")
        self.copy_button = QPushButton("复制")
        decorate_button(self.copy_button, "copy")
        self.copy_button.clicked.connect(self.duplicate_layer)
        self.delete_button = QPushButton("删除选中")
        self.delete_button.clicked.connect(self.delete_layer)
        self.clear_button = QPushButton("全部清除")
        self.clear_button.setObjectName("danger")
        self.clear_button.clicked.connect(self.clear_layers)
        self.clear_button.setToolTip("清除全部水印对象，包括玻璃长条、摩尔纹、平铺副本和页码专用水印")
        actions.addWidget(self.layer_count)
        actions.addStretch()
        actions.addWidget(self.copy_button)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.clear_button)
        layout.addLayout(actions)
        left_layout.addWidget(self.layer_card)

        self.properties_card, layout = card(compact=True)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.property_title = QLabel("水印属性")
        self.property_title.setObjectName("section")
        property_heading = QHBoxLayout()
        property_icon = QLabel(); property_icon.setPixmap(line_icon("sliders").pixmap(QSize(19,19)))
        property_heading.addWidget(property_icon); property_heading.addWidget(self.property_title); property_heading.addStretch()
        self.reset_button = QPushButton('重置参数')
        decorate_button(self.reset_button, 'reset')
        self.reset_button.setToolTip('重置当前水印的参数；保留文字内容、图片素材和其他水印')
        self.reset_button.clicked.connect(self.reset_parameters)
        property_heading.addWidget(self.reset_button)
        layout.addLayout(property_heading)
        self.specific = QStackedWidget()
        text_page = QWidget()
        text_layout = QVBoxLayout(text_page)
        text_layout.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setFixedHeight(53)
        self.text.setPlaceholderText("水印文字，支持中文和换行")
        text_layout.addWidget(self.text)
        font_row = QHBoxLayout()
        self.font = QComboBox()
        for label, path in font_choices():
            self.font.addItem(label, path)
        font_button = QPushButton("选择字体")
        font_button.clicked.connect(self.choose_font)
        font_row.addWidget(self.font, 1)
        font_row.addWidget(font_button)
        text_layout.addLayout(font_row)
        sizes = QHBoxLayout()
        sizes.addWidget(QLabel("字号"))
        self.font_size = spin(8, 200, 38, " pt")
        self.color_button = QPushButton("颜色")
        self.color_button.clicked.connect(self.choose_color)
        sizes.addWidget(self.font_size, 1)
        sizes.addWidget(self.color_button, 1)
        text_layout.addLayout(sizes)
        image_page = QWidget()
        image_layout = QVBoxLayout(image_page)
        image_layout.setContentsMargins(0, 0, 0, 0)
        self.image_path = QLineEdit()
        self.image_path.setPlaceholderText("水印图片路径")
        self.image_path.setAcceptDrops(False)
        choose_image = QPushButton("更换图片…")
        choose_image.clicked.connect(self.choose_image)
        image_row = QHBoxLayout()
        image_row.addWidget(self.image_path, 1)
        image_row.addWidget(choose_image)
        image_layout.addLayout(image_row)
        self.image_width = spin(1, 100, 25, "% 页面宽度")
        image_layout.addWidget(self.image_width)
        tint_row = QHBoxLayout()
        self.tint_image = QCheckBox("单色着色")
        self.tint_image.setToolTip("将透明 PNG 的非透明区域改为指定颜色，保留透明区域")
        self.image_color = QPushButton("着色颜色")
        self.image_color.clicked.connect(self.choose_color)
        tint_row.addWidget(self.tint_image)
        tint_row.addWidget(self.image_color, 1)
        image_layout.addLayout(tint_row)
        hint = QLabel("透明 PNG 会保留原有透明区域。")
        hint.setObjectName("muted")
        image_layout.addWidget(hint)
        self.specific.addWidget(text_page)
        self.specific.addWidget(image_page)
        glass_page = QWidget()
        glass_layout = QVBoxLayout(glass_page)
        glass_layout.setContentsMargins(0, 0, 0, 0)
        glass_form = QFormLayout()
        self.glass_length = decimal_spin(1, 200, 60, '% 页面宽度')
        self.glass_height = decimal_spin(1, 60, 10, '% 页面高度')
        self.glass_radius = decimal_spin(0, 200, 16, ' pt')
        self.glass_blur = decimal_spin(0, 50, 12, ' pt')
        self.glass_color = QPushButton('玻璃色调')
        self.glass_color.clicked.connect(self.choose_color)
        for label, control in (('长度', self.glass_length), ('高度', self.glass_height),
                               ('圆角', self.glass_radius), ('模糊度', self.glass_blur),
                               ('色调', self.glass_color)):
            glass_form.addRow(label, control)
        glass_layout.addLayout(glass_form)
        glass_note = QLabel('模糊长条下方的画面；可拖动、旋转、复制，也可叠加文字水印。')
        glass_note.setWordWrap(True)
        glass_note.setObjectName('muted')
        glass_layout.addWidget(glass_note)
        self.specific.addWidget(glass_page)
        moire_page = QWidget()
        moire_layout = QVBoxLayout(moire_page)
        moire_layout.setContentsMargins(0, 0, 0, 0)
        moire_form = QFormLayout()
        self.moire_pattern = QComboBox()
        for label, value in (('同心圆干涉', 'rings'), ('晶格干涉', 'lattice'), ('直线干涉', 'lines')):
            self.moire_pattern.addItem(label, value)
        self.moire_spread = spin(0, 100, 35, '% 短边')
        self.moire_frequency = spin(4, 320, 56, ' 周期')
        self.moire_angle = decimal_spin(.2, 45, 5, '°')
        self.moire_difference = decimal_spin(0, 30, 3, '%')
        self.moire_line_width = spin(1, 50, 14, '% 间距')
        self.moire_phase = spin(0, 100, 50, '%')
        self.moire_color = QPushButton('纹理颜色')
        self.moire_color.clicked.connect(self.choose_color)
        self.moire_frequency.setToolTip('沿页面短边的条纹周期数；数值越大，摩尔纹越密')
        self.moire_angle.setToolTip('两组纹理的相对角度；同心圆模式使用轻微椭圆变形来形成曲线干涉')
        self.moire_spread.setToolTip('两组同心圆圆心的间距；用于同心圆干涉样式')
        self.moire_difference.setToolTip('两组条纹的间距差，改变摩尔纹的疏密节奏')
        self.moire_phase.setToolTip('第二组条纹的错位程度')
        for label, control in (('纹理样式', self.moire_pattern), ('圆心距离', self.moire_spread),
                               ('纹理密度', self.moire_frequency), ('干涉夹角', self.moire_angle),
                               ('间距差', self.moire_difference), ('线宽', self.moire_line_width),
                               ('错位', self.moire_phase), ('颜色', self.moire_color)):
            moire_form.addRow(label, control)
        moire_layout.addLayout(moire_form)
        moire_note = QLabel('始终铺满整页。在对象列表选中后调整；旋转会更新整张图的纹理。')
        moire_note.setWordWrap(True)
        moire_note.setObjectName('muted')
        moire_layout.addWidget(moire_note)
        self.specific.addWidget(moire_page)
        for page_layout in (text_layout, image_layout, glass_layout, moire_layout):
            page_layout.setSpacing(6)
            page_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        for page_form in (glass_form, moire_form):
            page_form.setVerticalSpacing(6)
            page_form.setHorizontalSpacing(10)
        self.specific.currentChanged.connect(self.update_property_height)
        self.update_property_height()
        layout.addWidget(self.specific)
        form = QFormLayout()
        form.setVerticalSpacing(6)
        opacity_row = QHBoxLayout()
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(1, 100)
        self.opacity_value = QLabel("25%")
        self.opacity_value.setFixedWidth(42)
        opacity_row.addWidget(self.opacity, 1)
        opacity_row.addWidget(self.opacity_value)
        form.addRow("不透明度", opacity_row)
        self.angle = spin(-180, 180, -30, "°")
        rotate_left = QPushButton("-15°")
        rotate_right = QPushButton("+15°")
        rotate_left.setToolTip("向左旋转 15°")
        rotate_right.setToolTip("向右旋转 15°")
        rotate_left.clicked.connect(lambda: self.rotate_selected(-15))
        rotate_right.clicked.connect(lambda: self.rotate_selected(15))
        rotation = QHBoxLayout()
        rotation.addWidget(self.angle, 1)
        rotation.addWidget(rotate_left)
        rotation.addWidget(rotate_right)
        form.addRow("旋转", rotation)
        self.x_position, self.y_position = DoubleSpinBox(), DoubleSpinBox()
        for position in (self.x_position, self.y_position):
            position.setRange(-100, 200)
            position.setDecimals(1)
            position.setSuffix("%")
        coordinates = QHBoxLayout()
        coordinates.addWidget(self.x_position, 1)
        coordinates.addWidget(self.y_position, 1)
        self.x_position.setToolTip("水印中心的水平位置，页面宽度百分比；可移到边缘外，超出部分会裁切")
        self.y_position.setToolTip("水印中心的垂直位置，页面高度百分比；可移到边缘外，超出部分会裁切")
        form.addRow("位置 X / Y", coordinates)
        self.arrangement = QComboBox()
        self.arrangement.addItem("自由摆放（单个）", "none")
        self.arrangement.addItem("规则平铺", "grid")
        self.arrangement.addItem("交错平铺", "stagger")
        self.arrangement.addItem("斜错排列", "diagonal")
        form.addRow("排列", self.arrangement)
        density_row = QHBoxLayout()
        self.density = QSlider(Qt.Orientation.Horizontal)
        self.density.setRange(1, 10)
        self.density_input = spin(1, 10, 5)
        self.density_input.setFixedWidth(82)
        self.density_input.setKeyboardTracking(False)
        self.density_input.setToolTip("直接输入 1–10，按 Enter 确认；数值越大水印越密")
        density_row.addWidget(self.density, 1)
        density_row.addWidget(self.density_input)
        form.addRow("密度", density_row)
        self.scope = QComboBox()
        self.scope.addItem("每一页", "all")
        self.scope.addItem("仅当前页", "current")
        self.scope.addItem("指定页", "page")
        self.scope.setToolTip("选择指定页后可手动输入页码；批量文件中相同页码使用相同设置")
        self.scope_page = spin(1, 100000, 1, " 页")
        self.scope_page.setKeyboardTracking(False)
        self.scope_page.setMinimumWidth(90)
        self.scope_page.setToolTip("输入要应用水印的页码，按 Enter 确认")
        scope_row = QHBoxLayout()
        scope_row.addWidget(self.scope, 1)
        scope_row.addWidget(self.scope_page)
        form.addRow("应用范围", scope_row)
        layout.addLayout(form)
        left_layout.addWidget(self.properties_card)
        left_layout.addStretch()
        scroll.setWidget(left)
        splitter.addWidget(scroll)

        preview_card, preview_layout = card()
        caption = QHBoxLayout()
        section = QLabel("画布预览")
        section.setObjectName("section")
        self.preview_state = QLabel("可先设计样式，再导入文件")
        self.preview_state.setObjectName("muted")
        preview_icon = QLabel(); preview_icon.setPixmap(line_icon("preview").pixmap(QSize(19,19)))
        caption.addWidget(preview_icon); caption.addWidget(section)
        caption.addStretch()
        caption.addWidget(self.preview_state)
        preview_layout.addLayout(caption)
        self.preview = PagedPreview()
        self.preview.canvas_created.connect(self.configure_canvas)
        self.preview.load_requested.connect(self.request_background)
        self.preview.page_changed.connect(self.preview_page_changed)
        self.preview.zoom_changed.connect(lambda value: self.zoom_label.setText(f'{value*100:.0f}%'))
        view_tools = QHBoxLayout()
        self.undo_button = QPushButton('撤销')
        self.redo_button = QPushButton('重做')
        decorate_button(self.undo_button, 'undo')
        decorate_button(self.redo_button, 'redo')
        self.undo_button.clicked.connect(self.undo_edit)
        self.redo_button.clicked.connect(self.redo_edit)
        for button in (self.undo_button, self.redo_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            view_tools.addWidget(button)
        view_tools.addStretch()
        self.zoom_label = QLabel('100%')
        self.zoom_label.setFixedWidth(48)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.fit_button = QPushButton('适合宽度')
        self.fit_button.setToolTip('将右侧预览恢复为 100%，适合画布宽度')
        self.fit_button.clicked.connect(self.preview.fit_width)
        view_tools.addWidget(self.zoom_label)
        view_tools.addWidget(self.fit_button)
        preview_layout.addLayout(view_tools)
        preview_layout.addWidget(self.preview, 1)
        instructions = QLabel("Ctrl+Z 撤销 · Ctrl+Y 重做 · Ctrl+滚轮缩放 · Alt+滚轮旋转 · Ctrl 拖动复制 · Delete 删除")
        instructions.setObjectName("muted")
        instructions.setWordWrap(True)
        preview_layout.addWidget(instructions)
        navigation = QHBoxLayout()
        self.document_label = QLabel("空白画布")
        self.document_label.setObjectName("muted")
        navigation.addWidget(self.document_label, 1)
        self.previous = QPushButton("上一页")
        decorate_button(self.previous, "left")
        self.previous.clicked.connect(lambda: self.page_number.setValue(self.current_page))
        self.page_number = spin(1, 1, 1)
        self.page_number.setFixedWidth(88)
        self.page_number.setKeyboardTracking(False)
        self.page_number.valueChanged.connect(self.page_selected)
        self.total_pages = QLabel("/ 0 页")
        self.next = QPushButton("下一页")
        decorate_button(self.next, "right")
        self.next.clicked.connect(lambda: self.page_number.setValue(self.current_page + 2))
        for widget in (self.previous, self.page_number, self.total_pages, self.next):
            navigation.addWidget(widget)
        preview_layout.addLayout(navigation)
        splitter.addWidget(preview_card)
        splitter.setSizes([422, 900])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        main.addWidget(splitter, 1)
        self.output_settings = GlassCard(radius=20, tint=96)
        output_row = QHBoxLayout(self.output_settings)
        output_row.setContentsMargins(20, 12, 20, 15)
        output_row.setSpacing(10)
        self.output_format = QComboBox()
        self.output_format.addItem("PDF 文档", "pdf")
        self.output_format.addItem("PNG 图片", "png")
        self.output_format.addItem("JPG 图片", "jpg")
        self.output_format.addItem("WebP 图片", "webp")
        self.output_format.setMinimumWidth(118)
        self.output_format.setToolTip("图片保留原像素尺寸；PDF / PPT 导出图片为 150 DPI，每页一张")
        self.output_format.currentIndexChanged.connect(self.refresh_export_button)
        self.output_name = QLineEdit()
        self.output_name.setMinimumWidth(140)
        self.output_name.setPlaceholderText("留空使用原文件名")
        self.output_name.setToolTip("自定义导出文件名，扩展名按导出格式补齐；批量加编号，多页图片加页码，同名文件自动避让")
        self.output_folder = QLineEdit()
        self.output_folder.setMinimumWidth(140)
        self.output_folder.setPlaceholderText("指定导出文件夹；留空时导出会弹出保存窗口")
        self.output_folder.setToolTip("可直接输入路径；不存在的文件夹会在导出时创建")
        browse_output = QPushButton("选择文件夹…")
        decorate_button(browse_output, "folder")
        browse_output.clicked.connect(self.choose_output_folder)
        output_row.addWidget(QLabel("导出格式"))
        output_row.addWidget(self.output_format)
        output_row.addSpacing(10)
        output_row.addWidget(QLabel("文件名"))
        output_row.addWidget(self.output_name, 1)
        output_row.addWidget(QLabel("导出路径"))
        output_row.addWidget(self.output_folder, 2)
        output_row.addWidget(browse_output)
        main.addWidget(self.output_settings)
        footer = QHBoxLayout()
        statuses = QVBoxLayout()
        self.status = QLabel("就绪 · 所有文件均在本机处理")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        statuses.addWidget(self.status)
        statuses.addWidget(self.progress)
        footer.addLayout(statuses, 1)
        self.open_folder_button = QPushButton("打开输出文件夹")
        decorate_button(self.open_folder_button, "folder")
        self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_folder)))
        self.cancel_button = QPushButton("取消")
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel_operation)
        self.export_button = QPushButton("导出 PDF")
        self.export_button.setObjectName("primary")
        decorate_button(self.export_button, "export", "#ffffff")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_documents)
        for widget in (self.open_folder_button, self.cancel_button, self.export_button):
            footer.addWidget(widget)
        main.addLayout(footer)
        self.text.textChanged.connect(self.control_changed)
        self.image_path.textChanged.connect(self.control_changed)
        self.font.currentIndexChanged.connect(self.control_changed)
        for control in (self.font_size, self.image_width, self.opacity, self.angle,
                        self.x_position, self.y_position, self.density,
                        self.glass_length, self.glass_height, self.glass_radius, self.glass_blur,
                        self.moire_frequency, self.moire_angle, self.moire_difference,
                        self.moire_line_width, self.moire_phase):
            control.valueChanged.connect(self.control_changed)
        self.arrangement.currentIndexChanged.connect(self.control_changed)
        self.moire_pattern.currentIndexChanged.connect(self.control_changed)
        self.moire_spread.valueChanged.connect(self.control_changed)
        self.scope.currentIndexChanged.connect(self.control_changed)
        self.tint_image.toggled.connect(self.control_changed)
        self.density_input.valueChanged.connect(self.control_changed)
        self.scope_page.valueChanged.connect(self.control_changed)
        self.preview.set_pages([(960.0, 540.0)], blank=True)
        self.refresh_navigation()

    @property
    def canvas(self):
        return self.preview.canvas_for(min(self.current_page, len(self.preview.frames) - 1))

    def switch_workspace(self, index):
        self.alt_pressed = False
        self.ctrl_pressed = False
        self.wheel_remainder = 0
        if index == 1 and self.privacy_panel is None:
            from privacy_panel import PrivacyPanel
            self.privacy_panel = PrivacyPanel(self)
            self.privacy_panel.busy_changed.connect(self.set_privacy_busy)
            placeholder = self.workspace_stack.widget(1)
            self.workspace_stack.removeWidget(placeholder)
            placeholder.deleteLater()
            self.workspace_stack.addWidget(self.privacy_panel)
        self.workspace_stack.setCurrentIndex(index)
        self.editor_tab.setObjectName("primary" if index == 0 else "")
        self.privacy_tab.setObjectName("primary" if index == 1 else "")
        for button in (self.editor_tab, self.privacy_tab):
            button.style().unpolish(button); button.style().polish(button)
        for control in (self.styles, self.style_label, self.style_save):
            control.setVisible(index == 0)

    def show_guide(self, name):
        from help_dialog import GuideDialog
        dialog = GuideDialog(name, self)
        dialog.exec()

    def configure_canvas(self, canvas):
        canvas.activated.connect(self.activate_canvas)
        canvas.selected.connect(self.select_layer)
        canvas.moved.connect(self.layer_moved)
        canvas.copy_drag.connect(self.copy_for_drag)
        canvas.drag_started.connect(self.begin_drag)
        canvas.drag_finished.connect(self.end_drag)
        canvas.delete_requested.connect(self.delete_layer)
        canvas.duplicate_requested.connect(self.duplicate_layer)
        canvas.rotate_requested.connect(self.rotate_selected)
        canvas.problem.connect(self.canvas_problem)
        canvas.refresh(self.watermark_style, self.selected_uid)

    def activate_canvas(self, index):
        self.current_page = index
        self.preview.current_index = index
        self.refresh_navigation()
        layer = self.selected_layer()
        if layer and layer.page_index is None:
            self.scope_page.blockSignals(True)
            self.scope_page.setValue(index + 1)
            self.scope_page.blockSignals(False)

    def preview_page_changed(self, index):
        self.activate_canvas(index)

    def selected_layer(self):
        return next((layer for layer in self.watermark_style.layers if layer.uid == self.selected_uid), None)

    def refresh_styles(self):
        self.styles.blockSignals(True)
        self.styles.clear()
        self.styles.addItems(list(self.store.styles))
        self.styles.setCurrentText(self.watermark_style.name)
        self.styles.blockSignals(False)

    def select_style(self, name):
        if not name or self.busy:
            return
        try:
            self.watermark_style = self.store.select(name)
            self.selected_uid = self.watermark_style.layers[0].uid if self.watermark_style.layers else None
            self.history.clear()
            self.drag_before = None
            self.refresh_layers()
            self.refresh_canvas()
            self.set_status(f"已加载“{name}”，下次启动默认使用此样式。")
        except Exception as error:
            self.show_error("加载样式失败", error)

    def save_style(self):
        if self.busy:
            return
        name, ok = QInputDialog.getText(self, "保存水印样式", "给当前水印排列起一个名称：",
            text=self.watermark_style.name if self.watermark_style.name != "默认样式" else "")
        if not ok:
            return
        try:
            previous_assets = {layer.uid: layer.image_path for layer in self.watermark_style.layers if layer.mode == 'image'}
            self.watermark_style = self.store.save(name, self.watermark_style)
            self.history.remap_assets({previous_assets[layer.uid]: layer.image_path for layer in self.watermark_style.layers
                                      if layer.mode == 'image' and layer.uid in previous_assets})
            self.history.stop_merging()
            self.refresh_styles()
            self.refresh_layers()
            self.refresh_canvas()
            self.set_status(f"样式“{name.strip()}”已保存，下次启动会自动加载。")
        except Exception as error:
            self.show_error("保存样式失败", error)

    def refresh_layers(self):
        self.syncing = True
        self.layer_list.clear()
        for index, layer in enumerate(self.watermark_style.layers):
            names = {'text': '文字', 'image': '图片', 'glass': '玻璃长条', 'moire': '摩尔纹'}
            label = (layer.text.replace("\n", " ")[:20] if layer.mode == 'text' else
                     Path(layer.image_path).name if layer.mode == 'image' else
                     f'{layer.glass_length:g}% · 模糊 {layer.glass_blur:g}' if layer.mode == 'glass' else
                     f'全图 · {layer.moire_frequency} 周期')
            scope = f" · 第 {layer.page_index + 1} 页" if layer.page_index is not None else ""
            item = QListWidgetItem(f"{index + 1}. {names.get(layer.mode, layer.mode)} · {label}{scope}")
            item.setData(Qt.ItemDataRole.UserRole, layer.uid)
            self.layer_list.addItem(item)
            if layer.uid == self.selected_uid:
                self.layer_list.setCurrentItem(item)
        self.layer_count.setText(f"{len(self.watermark_style.layers)} 个对象")
        row_height = max((self.layer_list.sizeHintForRow(i) for i in range(min(2, self.layer_list.count()))), default=40)
        self.layer_list.setFixedHeight(max(100, row_height * 2 + 8))
        self.syncing = False
        self.load_properties()

    def layer_row_changed(self, row):
        if not self.syncing:
            item = self.layer_list.item(row)
            self.select_layer(item.data(Qt.ItemDataRole.UserRole) if item else None)

    def select_layer(self, uid):
        self.selected_uid = uid
        layer = self.selected_layer()
        if layer and layer.page_index is not None:
            info = self.current_info()
            if info and layer.page_index < info.pages and layer.page_index != self.current_page:
                self.page_number.setValue(layer.page_index + 1)
        self.syncing = True
        self.layer_list.setCurrentRow(next((i for i in range(self.layer_list.count())
            if self.layer_list.item(i).data(Qt.ItemDataRole.UserRole) == uid), -1))
        self.syncing = False
        for canvas in self.preview.canvases:
            canvas.choose(uid)
        self.load_properties()

    def update_property_height(self, *_):
        page = self.specific.currentWidget()
        if page is not None:
            page_layout = page.layout()
            height = page_layout.sizeHint().height()
            if page_layout.hasHeightForWidth():
                height = max(height, page_layout.heightForWidth(self.specific.width()))
            self.specific.setFixedHeight(max(1, height))

    def load_properties(self):
        layer = self.selected_layer()
        self.properties_card.setEnabled(layer is not None and not self.busy)
        self.reset_button.setEnabled(layer is not None and not self.busy)
        self.copy_button.setEnabled(layer is not None and not self.busy)
        self.delete_button.setEnabled(layer is not None and not self.busy)
        self.clear_button.setEnabled(bool(self.watermark_style.layers) and not self.busy)
        if layer is None:
            self.properties_uid = None
            return
        self.syncing = True
        self.specific.setCurrentIndex({'text': 0, 'image': 1, 'glass': 2, 'moire': 3}.get(layer.mode, 0))
        # A preview refresh must not replace an unchanged QTextDocument: doing
        # so resets its cursor, selection, scroll position and IME preedit.
        if self.text.toPlainText() != layer.text:
            cursor = self.text.textCursor()
            position, anchor = cursor.position(), cursor.anchor()
            same_object = self.properties_uid == layer.uid
            self.text.setPlainText(layer.text)
            cursor = self.text.textCursor()
            maximum = self.text.document().characterCount() - 1
            if same_object:
                cursor.setPosition(min(anchor, maximum))
                cursor.setPosition(min(position, maximum), QTextCursor.MoveMode.KeepAnchor)
            else:
                cursor.movePosition(QTextCursor.MoveOperation.End)
            self.text.setTextCursor(cursor)
        self.properties_uid = layer.uid
        choices = font_choices()
        path = layer.font_path or (choices[0][1] if choices else "")
        index = self.font.findData(path)
        if index < 0 and path:
            self.font.addItem(Path(path).stem, path)
            index = self.font.count() - 1
        self.font.setCurrentIndex(index)
        self.font_size.setValue(layer.font_size)
        color = QColor(layer.color)
        contrast = "#23324a" if color.lightnessF() > .68 else "white"
        self.color_button.setStyleSheet(f"background: {layer.color}; color: {contrast}; border: 0;")
        self.image_color.setStyleSheet(f"background: {layer.color}; color: {contrast}; border: 0;")
        self.glass_color.setStyleSheet(f"background: {layer.color}; color: {contrast}; border: 0;")
        self.moire_color.setStyleSheet(f"background: {layer.color}; color: {contrast}; border: 0;")
        self.moire_pattern.setCurrentIndex(self.moire_pattern.findData(layer.moire_pattern))
        self.moire_spread.setEnabled(layer.moire_pattern == 'rings')
        for name in ('glass_length', 'glass_height', 'glass_radius', 'glass_blur', 'moire_spread', 'moire_frequency',
                     'moire_angle', 'moire_difference', 'moire_line_width', 'moire_phase'):
            getattr(self, name).setValue(getattr(layer, name))
        self.tint_image.setChecked(layer.tint_image)
        self.image_color.setEnabled(layer.tint_image)
        self.image_path.setText(layer.image_path)
        self.image_width.setValue(layer.image_width)
        self.opacity.setValue(layer.opacity)
        self.opacity_value.setText(f"{layer.opacity}%")
        self.angle.setValue(layer.angle)
        self.x_position.setValue(layer.x * 100)
        self.y_position.setValue(layer.y * 100)
        self.arrangement.setCurrentIndex(self.arrangement.findData(layer.repeat))
        self.arrangement.setEnabled(layer.mode != 'moire')
        self.x_position.setEnabled(layer.mode != 'moire')
        self.y_position.setEnabled(layer.mode != 'moire')
        self.density.setValue(layer.density)
        self.density.setEnabled(layer.repeat != "none" and layer.mode != 'moire')
        self.density_input.setValue(layer.density)
        self.density_input.setEnabled(layer.repeat != "none" and layer.mode != 'moire')
        self.scope.setCurrentIndex(0 if layer.page_index is None else 2)
        info = self.current_info()
        self.scope_page.setRange(1, max(info.pages if info else 100000, (layer.page_index or 0) + 1))
        self.scope_page.setValue(layer.page_index + 1 if layer.page_index is not None else self.current_page + 1)
        self.scope_page.setEnabled(layer.page_index is not None)
        self.scope_page.setVisible(layer.page_index is not None)
        self.update_property_height()
        self.syncing = False

    def control_changed(self, *_):
        layer = self.selected_layer()
        if self.syncing or not layer or self.busy:
            return
        before = self.edit_state()
        layer.text = self.text.toPlainText()
        layer.font_path = self.font.currentData() or ""
        layer.font_size = self.font_size.value()
        layer.image_path = self.image_path.text().strip()
        layer.image_width = self.image_width.value()
        layer.tint_image = self.tint_image.isChecked()
        layer.moire_pattern = self.moire_pattern.currentData()
        self.moire_spread.setEnabled(layer.moire_pattern == 'rings')
        for name in ('glass_length', 'glass_height', 'glass_radius', 'glass_blur', 'moire_spread', 'moire_frequency',
                     'moire_angle', 'moire_difference', 'moire_line_width', 'moire_phase'):
            setattr(layer, name, getattr(self, name).value())
        self.image_color.setEnabled(layer.tint_image)
        layer.opacity = self.opacity.value()
        layer.angle = self.angle.value()
        layer.x, layer.y = self.x_position.value() / 100, self.y_position.value() / 100
        layer.repeat = self.arrangement.currentData()
        if self.sender() is self.arrangement and layer.repeat == "diagonal" and layer.angle == 0:
            layer.angle = -30
            self.angle.blockSignals(True)
            self.angle.setValue(layer.angle)
            self.angle.blockSignals(False)
        if self.sender() is self.density_input:
            self.density.blockSignals(True)
            self.density.setValue(self.density_input.value())
            self.density.blockSignals(False)
        layer.density = self.density.value()
        if self.scope.currentData() == "all":
            layer.page_index = None
        elif self.scope.currentData() == "current" and self.sender() is self.scope:
            layer.page_index = self.current_page
            self.scope_page.blockSignals(True)
            self.scope_page.setValue(self.current_page + 1)
            self.scope_page.blockSignals(False)
        else:
            layer.page_index = self.scope_page.value() - 1
        if self.sender() is self.scope_page and self.scope.currentData() == "current":
            self.scope.blockSignals(True)
            self.scope.setCurrentIndex(self.scope.findData("page"))
            self.scope.blockSignals(False)
        self.opacity_value.setText(f"{layer.opacity}%")
        self.density_input.blockSignals(True)
        self.density_input.setValue(layer.density)
        self.density_input.blockSignals(False)
        self.density_input.setEnabled(layer.repeat != "none" and layer.mode != 'moire')
        self.density.setEnabled(layer.repeat != "none" and layer.mode != 'moire')
        self.scope_page.setEnabled(layer.page_index is not None)
        self.scope_page.setVisible(layer.page_index is not None)
        self.record_edit(before, '修改属性', ('property', layer.uid, id(self.sender())))
        self.edit_timer.start()

    def refresh_canvas(self):
        self.edit_timer.stop()
        for canvas in self.preview.canvases:
            canvas.refresh(self.watermark_style, self.selected_uid)
        self.refresh_layers()
        self.update_history_buttons()

    def edit_state(self, selected_uid=None):
        return EditState(copy.deepcopy(self.watermark_style.layers), self.selected_uid if selected_uid is None else selected_uid)

    def record_edit(self, before, label, merge_key=None):
        self.history.record(before, self.edit_state(), label, merge_key)
        self.update_history_buttons()

    def update_history_buttons(self):
        self.undo_button.setEnabled(not self.busy and not self.closing and bool(self.history.past))
        self.redo_button.setEnabled(not self.busy and not self.closing and bool(self.history.future))
        self.undo_button.setToolTip('Ctrl+Z · ' + ('撤销' + self.history.past[-1].label if self.history.past else '没有可撤销的水印编辑'))
        self.redo_button.setToolTip('Ctrl+Y · ' + ('重做' + self.history.future[-1].label if self.history.future else '没有可重做的水印编辑'))

    def begin_drag(self, uid):
        if not self.busy:
            self.history.stop_merging()
            self.drag_before = self.edit_state(uid)

    def end_drag(self, uid):
        if self.drag_before is not None:
            before, self.drag_before = self.drag_before, None
            self.record_edit(before, '复制并移动' if len(before.layers) != len(self.watermark_style.layers) else '移动水印')
        self.refresh_canvas()

    def flush_numeric_edit(self):
        widget = QApplication.focusWidget()
        if isinstance(widget, QLineEdit) and isinstance(widget.parentWidget(), (QSpinBox, QDoubleSpinBox)):
            widget.parentWidget().interpretText()

    def apply_history(self, redo=False):
        if self.busy or self.closing or self.workspace_stack.currentIndex() != 0:
            return
        self.flush_numeric_edit()
        if self.drag_before is not None:
            grabber = self.canvas.scene().mouseGrabberItem()
            if grabber is not None:
                grabber.ungrabMouse()
            self.end_drag(self.selected_uid)
        result = self.history.redo() if redo else self.history.undo()
        if result is None:
            return
        state, label = result
        self.edit_timer.stop()
        self.watermark_style.layers = state.layers
        self.selected_uid = state.selected_uid
        if not any(layer.uid == self.selected_uid for layer in state.layers):
            self.selected_uid = state.layers[0].uid if state.layers else None
        self.refresh_canvas()
        self.select_layer(self.selected_uid)
        self.set_status(('已重做：' if redo else '已撤销：') + label)

    def undo_edit(self):
        self.apply_history(False)

    def redo_edit(self):
        self.apply_history(True)

    def reset_parameters(self):
        layer = self.selected_layer()
        if layer is None or self.busy:
            return
        before = self.edit_state()
        defaults = default_layer(layer.mode)
        for name, value in vars(defaults).items():
            if name not in ('uid', 'mode', 'text', 'image_path'):
                setattr(layer, name, value)
        self.record_edit(before, '重置参数')
        self.refresh_canvas()
        self.set_status('已重置当前水印参数，文字内容和图片素材已保留。')

    def canvas_problem(self, message):
        if message:
            self.set_status(message)

    def add_text(self):
        if self.busy:
            return
        before = self.edit_state()
        choices = font_choices()
        layer = WatermarkLayer(font_path=choices[0][1] if choices else "", angle=0,
                               text="新的文字水印", x=.5, y=.5)
        self.watermark_style.layers.append(layer)
        self.selected_uid = layer.uid
        self.record_edit(before, '添加文字水印')
        self.refresh_canvas()

    def add_glass(self):
        if self.busy:
            return
        before = self.edit_state()
        layer = default_layer('glass')
        self.watermark_style.layers.append(layer)
        self.selected_uid = layer.uid
        self.record_edit(before, '添加玻璃水印')
        self.refresh_canvas()

    def add_moire(self):
        if self.busy:
            return
        before = self.edit_state()
        layer = default_layer('moire')
        self.watermark_style.layers.append(layer)
        self.selected_uid = layer.uid
        self.record_edit(before, '添加摩尔纹')
        self.refresh_canvas()

    def image_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择水印图片", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif *.ico *.avif);;所有文件 (*)")
        return path

    def add_image(self):
        if self.busy:
            return
        path = self.image_dialog()
        if path:
            before = self.edit_state()
            layer = WatermarkLayer(mode="image", image_path=path, angle=0, opacity=35)
            self.watermark_style.layers.append(layer)
            self.selected_uid = layer.uid
            self.record_edit(before, '添加图片水印')
            self.refresh_canvas()

    def choose_image(self):
        path = self.image_dialog()
        if path:
            self.image_path.setText(path)

    def choose_font(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择字体", "", "字体 (*.ttf *.ttc *.otf)")
        if path:
            self.font.addItem(Path(path).stem, path)
            self.font.setCurrentIndex(self.font.count() - 1)

    def choose_color(self):
        layer = self.selected_layer()
        if not layer:
            return
        color = QColorDialog.getColor(QColor(layer.color), self, "选择当前水印的颜色")
        if color.isValid():
            before = self.edit_state()
            layer.color = color.name()
            self.record_edit(before, '修改颜色')
            self.refresh_canvas()

    def duplicate_layer(self):
        layer = self.selected_layer()
        if layer and not self.busy:
            before = self.edit_state()
            duplicate = copy.deepcopy(layer)
            duplicate.uid = uuid.uuid4().hex
            duplicate.x, duplicate.y = min(.9, layer.x + .035), min(.9, layer.y + .035)
            self.watermark_style.layers.append(duplicate)
            self.selected_uid = duplicate.uid
            self.record_edit(before, '复制水印')
            self.refresh_canvas()

    def copy_for_drag(self, uid):
        layer = next((layer for layer in self.watermark_style.layers if layer.uid == uid), None)
        if not layer or self.busy:
            return
        before = self.edit_state(uid)
        duplicate = copy.deepcopy(layer)
        duplicate.uid = uuid.uuid4().hex
        self.watermark_style.layers.append(duplicate)
        self.canvas.split_drag_item(uid, duplicate.uid)
        self.selected_uid = duplicate.uid
        if self.drag_before is None:
            self.record_edit(before, '复制水印')
        self.refresh_layers()

    def delete_layer(self):
        if self.busy or self.selected_uid is None:
            return
        layers = self.watermark_style.layers
        index = next((i for i, layer in enumerate(layers) if layer.uid == self.selected_uid), None)
        if index is not None:
            before = self.edit_state()
            layers.pop(index)
            self.selected_uid = layers[min(index, len(layers) - 1)].uid if layers else None
            self.record_edit(before, '删除水印')
            self.refresh_canvas()

    def layer_moved(self, uid, x, y):
        layer = next((layer for layer in self.watermark_style.layers if layer.uid == uid), None)
        if layer:
            layer.x, layer.y = x, y
            if uid == self.selected_uid:
                self.syncing = True
                self.x_position.setValue(x * 100)
                self.y_position.setValue(y * 100)
                self.syncing = False

    def clear_layers(self):
        if self.busy:
            return
        before = self.edit_state()
        self.watermark_style.layers.clear()
        self.selected_uid = None
        self.record_edit(before, '清除全部水印')
        self.refresh_canvas()
        self.set_status("已清除全部水印；可重新添加水印或直接导出 PDF。")

    def rotate_selected(self, amount):
        layer = self.selected_layer()
        if layer and not self.busy:
            before = self.edit_state()
            # Rotate the model directly: every repetition and visible page shares it.
            layer.angle = (layer.angle + amount + 180) % 360 - 180
            self.angle.blockSignals(True)
            self.angle.setValue(layer.angle)
            self.angle.blockSignals(False)
            self.record_edit(before, '旋转水印', ('rotate', layer.uid))
            self.edit_timer.start()

    def eventFilter(self, watched, event):
        if hasattr(self, 'specific') and watched is self.specific and event.type() == QEvent.Type.Resize and \
                event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self.update_property_height)
        if hasattr(self, "workspace_stack") and self.workspace_stack.currentIndex() == 1:
            return super().eventFilter(watched, event)
        belongs = isinstance(watched, QWidget) and (watched is self or self.isAncestorOf(watched))
        if belongs and event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if event.key() == Qt.Key.Key_Control and not event.isAutoRepeat():
                self.ctrl_pressed = event.type() == QEvent.Type.KeyPress
            if event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
                self.alt_pressed = event.type() == QEvent.Type.KeyPress
                self.wheel_remainder = 0
            if event.type() == QEvent.Type.KeyPress and watched.window() is self and \
                    event.modifiers() & Qt.KeyboardModifier.ControlModifier and not self.busy and not self.closing:
                # Keep ordinary text undo for paths/search fields outside watermark properties.
                if watched is not self.output_folder:
                    if event.key() == Qt.Key.Key_Z:
                        self.undo_edit(); event.accept(); return True
                    if event.key() == Qt.Key.Key_Y:
                        self.redo_edit(); event.accept(); return True
        if watched is self and event.type() == QEvent.Type.WindowDeactivate:
            self.alt_pressed = False
            self.ctrl_pressed = False
            self.wheel_remainder = 0
        if belongs and not self.closing and not self.busy and event.type() == QEvent.Type.Wheel:
            alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier) or self.alt_pressed or \
                bool(QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.AltModifier)
            if alt:
                target = watched
                while target is not None and not isinstance(target, WatermarkCanvas):
                    target = target.parentWidget()
                if target is not None:
                    self.activate_canvas(target.page_index)
                    point = target.viewport().mapFromGlobal(event.globalPosition().toPoint())
                    item = target.itemAt(point)
                    if getattr(item, 'kind', '') == 'moire':
                        selected = self.selected_layer()
                        if selected is not None:
                            item = None if selected.mode == 'moire' else next(
                                (candidate for candidate in target.items(point)
                                 if hasattr(candidate, 'uid') and getattr(candidate, 'kind', '') != 'moire'), None)
                    elif self.selected_layer() is not None and self.selected_layer().mode == 'moire':
                        item = None
                    if hasattr(item, "uid"):
                        self.select_layer(item.uid)
                if self.selected_layer() is None:
                    self.set_status("请先点击一个水印，再按住 Alt 滚动滚轮旋转。")
                else:
                    # Qt's Windows backend maps Alt+vertical wheel to the X axis.
                    delta = event.angleDelta().y() or event.angleDelta().x()
                    if delta:
                        self.wheel_remainder += delta
                        steps = int(self.wheel_remainder / 120)
                        self.wheel_remainder -= steps * 120
                        if steps:
                            self.rotate_selected(steps * 5)
                    else:
                        pixels = event.pixelDelta().y() or event.pixelDelta().x()
                        if pixels:
                            self.rotate_selected(5 if pixels > 0 else -5)
                event.accept()
                return True
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier) or self.ctrl_pressed or \
                bool(QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
            if ctrl and (watched is self.preview or self.preview.isAncestorOf(watched)):
                delta = event.angleDelta().y() or event.angleDelta().x() or event.pixelDelta().y() or event.pixelDelta().x()
                self.preview.zoom_by(delta, event.globalPosition())
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def current_info(self):
        item = self.files.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def submit(self, function, callback, cancel):
        identifier = self.executor.submit(function, cancel)
        self.callbacks[identifier] = callback

    def job_complete(self, identifier, result):
        callback = self.callbacks.pop(identifier, None)
        if callback and not self.closing:
            callback(result)

    def set_status(self, message):
        self.status.setText(message)

    def refresh_export_button(self, *_):
        if hasattr(self, "export_button"):
            kind = self.output_format.currentData().upper()
            self.export_button.setText(("批量导出 " if self.files.count() > 1 else "导出 ") + kind)

    def choose_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择导出文件夹",
            self.output_folder.text().strip() or self.last_folder)
        if folder:
            self.output_folder.setText(folder)

    def open_source_folder(self):
        info = self.current_info()
        if not info:
            return
        source = Path(info.source).resolve()
        if not source.is_file():
            self.show_error("原文件不存在", ValueError("文件可能已移动，请重新导入。"))
            return
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer.exe", f"/select,{source}"], creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(source.parent)))
        except OSError as error:
            self.show_error("打开文件夹失败", error)

    def set_busy(self, enabled):
        self.busy = enabled
        self.drop_area.setEnabled(not enabled)
        self.remove_button.setEnabled(not enabled)
        self.output_settings.setEnabled(not enabled)
        self.layer_card.setEnabled(not enabled)
        self.styles.setEnabled(not enabled)
        self.preview.setEnabled(not enabled)
        self.properties_card.setEnabled(not enabled and self.selected_layer() is not None)
        self.export_button.setEnabled(not enabled and self.files.count() > 0)
        self.cancel_button.setVisible(enabled)
        self.cancel_button.setEnabled(True)
        self.progress.setVisible(enabled)
        if enabled:
            self.edit_timer.stop()
            self.preview_cancel.set()
            self.preview_version += 1
            self.background_pending.clear()
            self.page_sizes_pending = False
        self.refresh_navigation()
        self.update_history_buttons()
        self.update_activity_indicator()

    def set_privacy_busy(self, enabled):
        self.privacy_busy = enabled
        self.update_activity_indicator()

    def update_activity_indicator(self):
        self.header_spinner.set_running(not self.closing and
            (self.busy or self.page_sizes_pending or bool(self.background_pending) or self.privacy_busy))

    def import_files(self, paths):
        if self.busy or self.closing:
            return
        existing = [self.files.item(i).data(Qt.ItemDataRole.UserRole).source for i in range(self.files.count())]
        accepted = []
        for path in paths:
            if not any(same_path(path, other) for other in existing + accepted):
                accepted.append(str(Path(path).resolve()))
        if not accepted:
            self.set_status("文件已在列表中。")
            return
        self.pending.extend((path, "") for path in accepted)
        self.operation_cancel = threading.Event()
        self.set_busy(True)
        self.preview.set_loading(True, '正在导入文件…')
        self.begin_import()

    def begin_import(self):
        if self.operation_cancel.is_set():
            self.pending.clear()
        if not self.pending:
            self.drop_area.set_compact(self.files.count() > 0)
            self.set_busy(False)
            self.set_status(f"已导入 {self.files.count()} 个文件 · 点击画布中的水印即可编辑")
            self.update_background()
            if self.current_info() is None:
                self.preview.set_loading(False)
            return
        path, password = self.pending.popleft()
        cancel = self.operation_cancel
        self.set_status("正在识别文件：" + Path(path).name)
        self.submit(lambda: prepare_document(path, self.cache.name, password, cancel, self.executor.progress.emit),
                    lambda result: self.import_complete(path, result), cancel)

    def import_complete(self, path, result):
        error = result.get("error")
        if isinstance(error, PasswordRequired):
            password, ok = QInputDialog.getText(self, "PDF 密码", f"请输入 {Path(path).name} 的密码：", QLineEdit.EchoMode.Password)
            if ok:
                self.pending.appendleft((path, password))
        elif error and not isinstance(error, Cancelled):
            self.show_error("导入失败：" + Path(path).name, error)
        elif not error:
            info = result["value"]
            item = QListWidgetItem(f"{Path(info.source).name}  ·  {info.kind} / {info.pages} 页")
            item.setToolTip(info.source)
            item.setData(Qt.ItemDataRole.UserRole, info)
            self.files.addItem(item)
            self.files.setCurrentItem(item)
            self.file_count.setText(f"{self.files.count()} 个文件")
            self.refresh_export_button()
        self.begin_import()

    def file_changed(self, _):
        self.current_page = 0
        self.preview_cancel.set()
        self.preview_version += 1
        self.preview_source = None
        self.page_sizes_pending = False
        self.background_pending.clear()
        self.preview.set_pages([(960.0, 540.0)], blank=True)
        self.refresh_canvas()
        info = self.current_info()
        self.preview.set_loading(info is not None, '正在加载页面…')
        self.update_activity_indicator()
        self.document_label.setText(Path(info.source).name if info else "空白画布")
        self.document_label.setToolTip(info.source if info else "")
        self.refresh_navigation()
        if not self.busy:
            self.update_background()

    def remove_file(self):
        if not self.busy and self.files.currentRow() >= 0:
            self.files.takeItem(self.files.currentRow())
        self.file_count.setText(f"{self.files.count()} 个文件")
        self.drop_area.set_compact(self.files.count() > 0)
        self.export_button.setEnabled(self.files.count() > 0)
        self.refresh_export_button()

    def refresh_navigation(self):
        info = self.current_info()
        count = info.pages if info else 0
        self.open_source_button.setEnabled(info is not None and not self.busy)
        self.page_number.blockSignals(True)
        self.page_number.setRange(1, max(1, count))
        self.page_number.setValue(self.current_page + 1)
        self.page_number.blockSignals(False)
        self.total_pages.setText(f"/ {count} 页")
        self.page_number.setEnabled(count > 0 and not self.busy)
        self.previous.setEnabled(self.current_page > 0 and not self.busy)
        self.next.setEnabled(self.current_page + 1 < count and not self.busy)

    def page_selected(self, number):
        self.current_page = number - 1
        self.refresh_navigation()
        self.preview.scroll_to(self.current_page)

    def request_background(self, page):
        info = self.current_info()
        if not info or self.busy or self.closing or self.page_sizes_pending or self.preview_source != info.pdf:
            return
        if page in self.background_pending or not 0 <= page < info.pages:
            return
        self.background_pending.add(page)
        self.update_activity_indicator()
        version, cancel = self.preview_version, self.preview_cancel
        self.submit(lambda: render_background(info, page, cancel),
                    lambda result: self.background_complete(version, page, result), cancel)

    def update_background(self):
        info = self.current_info()
        if not info or self.busy or self.closing:
            return
        self.preview_cancel.set()
        self.preview_version += 1
        version = self.preview_version
        self.background_pending.clear()
        self.preview_state.setText("正在加载页面…")
        cancel = threading.Event()
        self.preview_cancel = cancel
        self.preview_source = info.pdf
        self.page_sizes_pending = True
        self.preview.set_loading(True)
        self.update_activity_indicator()
        self.submit(lambda: document_page_sizes(info, cancel),
                    lambda result: self.page_sizes_complete(version, result), cancel)

    def page_sizes_complete(self, version, result):
        if version != self.preview_version:
            return
        self.page_sizes_pending = False
        self.update_activity_indicator()
        error = result.get("error")
        if error:
            self.preview.set_error(str(error))
            if not isinstance(error, Cancelled):
                self.show_error("页面加载失败", error)
            return
        page = self.current_page
        self.preview.set_pages(result["value"])
        self.preview.set_loading(False)
        self.preview.scroll_to(page)
        self.load_properties()

    def background_complete(self, version, page, result):
        if version != self.preview_version:
            return
        self.background_pending.discard(page)
        self.update_activity_indicator()
        error = result.get("error")
        if error:
            self.preview.set_error(str(error), page)
            if not isinstance(error, Cancelled):
                self.show_error("页面加载失败", error)
        else:
            if page >= len(self.preview.frames):
                return
            canvas = self.preview.frames[page].canvas
            if canvas is None:
                return
            canvas.set_document(result["value"], page)
            canvas.refresh(self.watermark_style, self.selected_uid)
            self.preview.update_loading()
            self.preview_state.setText("所见即所得 · 本地处理")

    def export_documents(self):
        if self.busy or not self.files.count():
            return
        self.refresh_canvas()
        infos = [self.files.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.files.count())]
        settings = copy.deepcopy(self.watermark_style)
        suffix = "_水印" if settings.layers else "_转换"
        kind = self.output_format.currentData()
        extension = "." + kind
        try:
            custom_name = output_name(self.output_name.text())
        except ValueError as error:
            self.show_error("文件名无效", error)
            self.output_name.setFocus()
            return
        # One PDF per input; image output splits all document pages / image frames.
        plans = [(info, None if kind == "pdf" else page, index)
                 for index, info in enumerate(infos, 1)
                 for page in (range(1) if kind == "pdf" else range(info.pages))]
        folder = self.output_folder.text().strip()
        if folder:
            try:
                folder = str(Path(folder).expanduser().resolve())
                Path(folder).mkdir(parents=True, exist_ok=True)
            except OSError as error:
                self.show_error("导出路径无效", error)
                return
        elif len(plans) > 1:
            folder = QFileDialog.getExistingDirectory(self, "选择导出文件夹", self.last_folder or str(Path(infos[0].source).parent))
            if not folder:
                return
        if folder:
            reserved = set()
            outputs = []
            for info, page, index in plans:
                stem = numbered_name(custom_name, index, len(infos)) or Path(info.source).stem + suffix
                if page is not None and info.pages > 1:
                    stem += f"_第{page + 1:03d}页"
                outputs.append(unused_destination(folder, stem, reserved, extension))
        else:
            initial = unused_destination(self.last_folder or str(Path(infos[0].source).parent),
                                         custom_name or Path(infos[0].source).stem + suffix, extension=extension)
            file_filter = f"{kind.upper()} 文件 (*{extension})"
            if kind == "jpg":
                file_filter = "JPG 图片 (*.jpg *.jpeg)"
            target, _ = QFileDialog.getSaveFileName(self, "导出 " + kind.upper(), initial, file_filter)
            if not target:
                return
            valid = (".jpg", ".jpeg") if kind == "jpg" else (extension,)
            if Path(target).suffix.lower() not in valid:
                target += extension
            outputs = [target]
        originals = [path for info in infos for path in (info.source, info.pdf, *info.image_pages)]
        if any(same_path(output, original) for output in outputs for original in originals):
            self.show_error("文件名无效", ValueError("不能覆盖已导入的原文件，请选择新的输出文件名。"))
            return
        self.last_folder = str(Path(outputs[0]).parent)
        self.operation_cancel = threading.Event()
        cancel = self.operation_cancel
        self.set_busy(True)
        self.set_status("正在导出全部页面…")
        def export_batch():
            successes, failures = [], []
            cancelled = False
            for (info, page, _), output in zip(plans, outputs):
                try:
                    check_cancel(cancel)
                    if page is None:
                        successes.append(export_pdf(info, output, settings, cancel, self.executor.progress.emit))
                    else:
                        successes.append(export_image(info, page, output, settings, cancel, self.executor.progress.emit))
                except Cancelled:
                    cancelled = True
                    break
                except Exception as error:
                    failures.append((Path(info.source).name, str(error)))
            return {"successes": successes, "failures": failures, "cancelled": cancelled}
        self.submit(export_batch, self.export_complete, cancel)

    def export_complete(self, result):
        self.set_busy(False)
        self.update_background()
        error = result.get("error")
        if error:
            if isinstance(error, Cancelled):
                self.set_status("已取消导出。")
            else:
                self.show_error("导出失败", error)
            return
        summary = result["value"]
        successes, failures = summary["successes"], summary["failures"]
        self.open_folder_button.setEnabled(bool(successes))
        if summary["cancelled"]:
            self.set_status(f"已取消 · 已完成 {len(successes)} 个文件并保留")
        elif failures:
            self.set_status(f"成功 {len(successes)} 个，失败 {len(failures)} 个")
            self.show_error("部分文件导出失败", RuntimeError("\n\n".join(f"{name}\n{reason}" for name, reason in failures)))
        else:
            self.set_status(f"导出成功 · {len(successes)} 个文件 · {self.last_folder}")
            message_box(self, "导出完成", f"已导出 {len(successes)} 个文件。\n输出文件夹：\n{self.last_folder}")

    def cancel_operation(self):
        self.operation_cancel.set()
        self.pending.clear()
        self.cancel_button.setEnabled(False)
        self.set_status("正在取消… 等待当前处理结束。")

    def show_error(self, title, error):
        message_box(self, title, str(error)[:1200], warning=True)

    def dragEnterEvent(self, event):
        if not self.busy and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.busy:
            paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            if self.workspace_stack.currentIndex() == 1:
                self.privacy_panel.add_paths(paths)
            else:
                self.import_files(paths)
            event.acceptProposedAction()

    def closeEvent(self, event):
        if self.privacy_panel and self.privacy_panel.busy:
            event.ignore()
            self.privacy_panel.cancel_work()
            if not getattr(self, "privacy_closing", False):
                self.privacy_closing = True
                self.privacy_panel.worker.finished.connect(lambda: QTimer.singleShot(0, self.close))
                self.centralWidget().setEnabled(False)
            return
        if self.executor.isRunning():
            event.ignore()
            if not self.closing:
                self.closing = True
                self.update_activity_indicator()
                self.edit_timer.stop()
                self.preview_cancel.set()
                self.operation_cancel.set()
                self.pending.clear()
                self.centralWidget().setEnabled(False)
                self.set_status("正在关闭… 等待当前处理结束。")
                self.executor.stop()
        else:
            QApplication.instance().removeEventFilter(self)
            self.cache.cleanup()
            event.accept()

    def showEvent(self, event):
        super().showEvent(event)
        if os.name == "nt":
            try:
                import ctypes
                # Keep native move/resize/minimize controls and tint Windows' caption.
                dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
                dwm.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
                for attribute, value in ((35, 0x00F7ECE6), (36, 0x004A331E), (34, 0x00EFE6DD)):
                    color = ctypes.c_ulong(value)
                    dwm(int(self.winId()), attribute, ctypes.byref(color), ctypes.sizeof(color))
            except (OSError, AttributeError):
                pass

    def worker_stopped(self):
        if self.closing:
            self.close()


def main():
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WatermarkStudio.Glass.Desktop")
    application = QApplication(sys.argv)
    application.setApplicationName("PPT / PDF / 图片水印工具")
    application.setWindowIcon(app_icon())
    register_ui_font()
    application.setFont(QFont("Microsoft YaHei UI", 10))
    window = MainWindow()
    window.show()
    arguments = list(sys.argv[1:])
    workspace = "editor"
    screenshot = None
    for flag in ("--workspace", "--screenshot"):
        if flag in arguments:
            index = arguments.index(flag)
            if index + 1 < len(arguments):
                value = arguments.pop(index + 1)
                arguments.pop(index)
                if flag == "--workspace": workspace = value
                else: screenshot = value
    if workspace == "privacy": window.switch_workspace(1)
    if "--smoke-ui" in arguments:
        arguments.remove("--smoke-ui")
        QTimer.singleShot(1200, window.close)
    if screenshot:
        QTimer.singleShot(900, lambda: window.grab().save(screenshot))
        QTimer.singleShot(1100, window.close)
    paths = [argument for argument in arguments if Path(argument).is_file()]
    if paths:
        QTimer.singleShot(0, lambda: window.privacy_panel.add_paths(paths)
            if workspace == "privacy" else window.import_files(paths))
    sys.exit(application.exec())


def register_ui_font():
    # Explicit registration also works with headless Qt and Windows font fallback.
    options = font_choices()
    if options:
        QFontDatabase.addApplicationFont(options[0][1])


if __name__ == "__main__":
    main()
