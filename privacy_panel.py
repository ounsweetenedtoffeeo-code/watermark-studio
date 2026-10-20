"""On-demand glass workspace for model-free file marks and provenance records."""
from pathlib import Path
import json, threading
from PySide6.QtCore import Qt,QThread,Signal,QUrl,QSize
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QListWidget,
    QPlainTextEdit,QLineEdit,QComboBox,QCheckBox,QFileDialog,QProgressBar,QScrollArea,QSplitter,
    QMessageBox)
from glass_theme import GlassCard,decorate_button,line_icon,message_box
from number_controls import IntSpinBox

class Work(QThread):
    progress=Signal(str)
    result=Signal(list)
    def __init__(self,operation,paths,options,parent=None):
        super().__init__(parent);self.operation=operation;self.paths=paths;self.options=options
        self.cancel=threading.Event()
    def run(self):
        try:
            from privacy_engine import execute
            self.result.emit(execute(self.operation,self.paths,self.options,self.progress.emit,self.cancel))
        except Exception as error:self.result.emit([{'ok':False,'error':str(error)}])

class Files(QListWidget):
    dropped=Signal(list)
    remove_requested=Signal()
    def __init__(self):
        super().__init__();self.setAcceptDrops(True)
    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls():event.acceptProposedAction()
    def dragMoveEvent(self,event):
        if event.mimeData().hasUrls():event.acceptProposedAction()
    def dropEvent(self,event):
        self.dropped.emit([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
        event.acceptProposedAction()

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Delete:
            self.remove_requested.emit();event.accept()
        else:super().keyPressEvent(event)

def card(title,icon):
    widget=GlassCard(radius=23,tint=100);layout=QVBoxLayout(widget)
    layout.setContentsMargins(20,18,20,20);layout.setSpacing(10)
    row=QHBoxLayout();symbol=QLabel();symbol.setPixmap(line_icon(icon).pixmap(QSize(21,21)))
    row.addWidget(symbol);label=QLabel(title);label.setObjectName('section');row.addWidget(label);row.addStretch()
    layout.addLayout(row);return widget,layout

class PrivacyPanel(QWidget):
    busy_changed=Signal(bool)

    def __init__(self,parent=None):
        super().__init__(parent);self.setAcceptDrops(True);self.paths=[];self.results=[];self.worker=None
        self.output_folder='';self.last_output=None
        main=QVBoxLayout(self);main.setContentsMargins(0,0,0,0);main.setSpacing(8)
        split=QSplitter(Qt.Orientation.Horizontal)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setMinimumWidth(395)
        left=QWidget();controls=QVBoxLayout(left);controls.setContentsMargins(0,0,0,0);controls.setSpacing(8)
        file_card,layout=card('文件 · 支持批量拖入','folder')
        note=QLabel('图片 · PDF / Office · EPUB / ODT · 文字 · 音频 · 视频')
        note.setWordWrap(True);note.setObjectName('muted');layout.addWidget(note)
        self.files=Files();self.files.setMinimumHeight(110);self.files.setMaximumHeight(180)
        self.files.dropped.connect(self.add_paths);self.files.currentRowChanged.connect(self.display_result)
        self.files.currentRowChanged.connect(self.update_file_actions)
        self.files.remove_requested.connect(self.remove_file)
        layout.addWidget(self.files)
        row=QHBoxLayout()
        self.choose_button=QPushButton('选择文件');decorate_button(self.choose_button,'folder')
        self.choose_button.clicked.connect(self.choose_files)
        self.remove_button=QPushButton('删除选中');decorate_button(self.remove_button,'trash')
        self.remove_button.setToolTip('移除列表中选中的文件；也可在列表中按 Delete。原文件和输出文件保留。')
        self.remove_button.clicked.connect(self.remove_file)
        self.clear_button=QPushButton('清空列表');decorate_button(self.clear_button,'trash')
        self.clear_button.clicked.connect(self.clear_files)
        self.source_button=QPushButton('所在文件夹');decorate_button(self.source_button,'folder')
        self.source_button.clicked.connect(self.open_source)
        for button in (self.choose_button,self.remove_button,self.clear_button):row.addWidget(button)
        layout.addLayout(row);layout.addWidget(self.source_button);controls.addWidget(file_card)

        task_card,layout=card('添加水印 · 指定类型检测','layers')
        self.operation=QComboBox();self.operation.addItem('添加自定义隐形水印','add')
        self.operation.addItem('检测支持的隐形标记和来源信息','inspect')
        layout.addWidget(self.operation)
        self.payload=QPlainTextEdit('样稿');self.payload.setPlaceholderText('水印文字、署名、编号…')
        self.payload.setMaximumHeight(82);layout.addWidget(self.payload)
        self.password=QLineEdit();self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText('可选密钥 · 写入和读取使用同一密钥');layout.addWidget(self.password)
        self.file_mark=QCheckBox('文件隐形标记（适用全部支持格式）');self.file_mark.setChecked(True)
        self.pixel=QCheckBox('同时添加本工具 DCT 像素水印（单帧位图）')
        layout.addWidget(self.file_mark);layout.addWidget(self.pixel)
        self.strength_row=QWidget();row=QHBoxLayout(self.strength_row);row.setContentsMargins(0,0,0,0)
        row.addWidget(QLabel('像素强度'));self.strength=IntSpinBox();self.strength.setRange(12,48);self.strength.setValue(24)
        row.addWidget(self.strength);row.addWidget(QLabel('建议 24'));layout.addWidget(self.strength_row)
        self.detection_note=QLabel('只能读取：本工具文件标记、本工具 DCT 像素水印；'
            '同时检查 C2PA 结构、来源记录和文字隐形字符线索。\n'
            'DCT 检测需勾选“检测本工具 DCT 像素水印”并填写原密钥。')
        self.detection_note.setWordWrap(True);self.detection_note.setObjectName('muted')
        layout.addWidget(self.detection_note)
        controls.addWidget(task_card)
        controls.addStretch();scroll.setWidget(left);split.addWidget(scroll)

        right,layout=card('检测与处理结果','preview')
        self.summary=QLabel('拖入文件后选择操作，点击开始。');self.summary.setWordWrap(True)
        self.summary.setObjectName('section');layout.addWidget(self.summary)
        self.report=QPlainTextEdit();self.report.setReadOnly(True)
        self.report.setPlaceholderText('这里显示读取到的标记、来源记录和添加后的复检结果。')
        layout.addWidget(self.report,1)
        row=QHBoxLayout();self.open_result=QPushButton('打开结果所在文件夹');decorate_button(self.open_result,'folder')
        self.open_result.clicked.connect(self.open_output);self.open_result.setEnabled(False)
        export=QPushButton('保存检测报告');decorate_button(export,'save');export.clicked.connect(self.save_report)
        self.raw_report=QCheckBox('显示原始依据');self.raw_report.toggled.connect(lambda _: self.display_result(self.files.currentRow()))
        row.addWidget(self.open_result);row.addWidget(export);row.addWidget(self.raw_report)
        layout.addLayout(row);split.addWidget(right)
        split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setSizes([405,850]);main.addWidget(split,1)
        footer,layout=card('输出与进度','export')
        self.output_fields=QWidget();row=QHBoxLayout(self.output_fields);row.setContentsMargins(0,0,0,0)
        self.output_name=QLineEdit();self.output_name.setMinimumWidth(140)
        self.output_name.setPlaceholderText('留空使用原文件名')
        self.output_name.setToolTip('可输入文件名；扩展名自动补齐，批量加编号，同名文件自动避让')
        self.folder=QLineEdit();self.folder.setMinimumWidth(140)
        self.folder.textChanged.connect(lambda value:setattr(self,'output_folder',value.strip()))
        self.folder.setPlaceholderText('默认保存在各原文件旁，也可统一选择输出目录')
        self.folder.setToolTip('可手动输入保存目录；不存在的目录会自动创建')
        browse=QPushButton('选择目录');decorate_button(browse,'folder');browse.clicked.connect(self.choose_folder)
        row.addWidget(QLabel('文件名'));row.addWidget(self.output_name,1)
        row.addWidget(QLabel('输出路径'));row.addWidget(self.folder,2);row.addWidget(browse);layout.addWidget(self.output_fields)
        row=QHBoxLayout();self.status=QLabel('就绪');self.status.setObjectName('muted')
        row.addWidget(self.status,1)
        self.cancel=QPushButton('取消');self.cancel.clicked.connect(self.cancel_work);self.cancel.setEnabled(False)
        self.start=QPushButton('开始检测');self.start.setObjectName('primary');decorate_button(self.start,'export','#ffffff')
        self.start.clicked.connect(self.run_work);row.addWidget(self.cancel);row.addWidget(self.start);layout.addLayout(row)
        self.progress=QProgressBar();self.progress.setRange(0,1);self.progress.setValue(0);self.progress.setTextVisible(False)
        layout.addWidget(self.progress);main.addWidget(footer)
        self.operation.currentIndexChanged.connect(self.sync_controls)
        self.pixel.toggled.connect(self.sync_controls)
        self.sync_controls()
        self.update_file_actions()

    @property
    def busy(self):return bool(self.worker and self.worker.isRunning())

    def sync_controls(self,*args):
        operation=self.operation.currentData();adding=operation=='add'
        self.output_fields.setEnabled(adding and not self.busy)
        self.payload.setVisible(adding);self.file_mark.setVisible(adding)
        self.strength_row.setVisible(adding and self.pixel.isChecked())
        self.detection_note.setVisible(not adding)
        self.pixel.setText('同时添加本工具 DCT 像素水印（单帧位图）' if adding else '检测本工具 DCT 像素水印（单帧位图）')
        self.start.setText({'inspect':'开始检测','add':'添加并复检'}[operation])

    def add_paths(self,paths):
        if self.busy:return
        from privacy_engine import EXTENSIONS
        rejected=[]
        for value in paths:
            path=Path(value)
            if path.is_file() and path.suffix.lower() in EXTENSIONS:
                value=str(path.resolve())
                if value not in self.paths:self.paths.append(value);self.files.addItem(path.name)
            else:rejected.append(path.name)
        if self.paths and self.files.currentRow()<0:self.files.setCurrentRow(0)
        self.update_file_actions()
        self.status.setText(f'{len(self.paths)} 个文件'+(' · 已跳过不支持的文件：'+', '.join(rejected[:3]) if rejected else ''))

    def choose_files(self):
        paths,_=QFileDialog.getOpenFileNames(self,'选择图片、文档、文字或音视频','','所有支持文件 (*.png *.jpg *.jpeg *.webp *.avif *.heic *.heif *.bmp *.gif *.tif *.tiff *.svg *.pdf *.docx *.xlsx *.pptx *.epub *.odt *.txt *.md *.markdown *.html *.htm *.mp4 *.mov *.m4a *.m4v *.wav *.mp3 *.flac)')
        self.add_paths(paths)

    def update_file_actions(self,*args):
        selected=0<=self.files.currentRow()<len(self.paths)
        active=not self.busy
        self.choose_button.setEnabled(active)
        self.remove_button.setEnabled(active and selected)
        self.clear_button.setEnabled(active and bool(self.paths))
        self.source_button.setEnabled(active and selected)

    def remove_file(self):
        if self.busy:return
        index=self.files.currentRow()
        if not 0<=index<len(self.paths):return
        removed=self.paths.pop(index)
        if index<len(self.results):self.results.pop(index)
        self.files.blockSignals(True)
        self.files.takeItem(index)
        self.files.setCurrentRow(min(index,len(self.paths)-1))
        self.files.blockSignals(False)
        self.display_result(self.files.currentRow())
        self.update_file_actions()
        self.status.setText(f'已移除 {Path(removed).name} · 剩余 {len(self.paths)} 个文件')

    def clear_files(self):
        if self.busy:return
        self.paths.clear();self.results.clear();self.files.clear();self.display_result(-1)
        self.update_file_actions();self.status.setText('已清空列表')

    def choose_folder(self):
        folder=QFileDialog.getExistingDirectory(self,'选择统一输出目录',self.output_folder)
        if folder:self.output_folder=folder;self.folder.setText(folder)

    def run_work(self):
        if self.busy:return
        if not self.paths:self.status.setText('请先拖入或选择文件');return
        operation=self.operation.currentData();password=self.password.text()
        if operation=='add':
            from export_naming import output_name
            try:output_name(self.output_name.text())
            except ValueError as error:
                self.status.setText(str(error));self.output_name.setFocus();return
        if operation=='inspect':options={'password':password,'pixel':self.pixel.isChecked()}
        elif operation=='add':options={'folder':self.output_folder,'text':self.payload.toPlainText(),
            'password':password,'file_mark':self.file_mark.isChecked(),'pixel':self.pixel.isChecked(),
            'strength':self.strength.value(),'output_name':self.output_name.text()}
        else:
            self.status.setText('请选择添加或检测');return
        self.results=[];self.files.setEnabled(False);self.operation.setEnabled(False)
        self.start.setEnabled(False);self.cancel.setEnabled(True);self.progress.setRange(0,0)
        self.worker=Work(operation,list(self.paths),options,self)
        self.worker.progress.connect(self.status.setText);self.worker.result.connect(self.finished_results)
        self.worker.finished.connect(self.finished_thread);self.busy_changed.emit(True);self.worker.start()
        self.output_fields.setEnabled(False)
        self.update_file_actions()

    def finished_results(self,results):
        self.results=results
        success=sum(bool(result.get('ok')) for result in results)
        self.status.setText(f'完成：{success} 成功 / {len(results)-success} 未完成')
        self.display_result(max(0,self.files.currentRow()))

    def finished_thread(self):
        self.files.setEnabled(True);self.operation.setEnabled(True);self.start.setEnabled(True)
        self.cancel.setEnabled(False);self.progress.setRange(0,1);self.progress.setValue(1)
        self.update_file_actions()
        self.busy_changed.emit(False)
        self.sync_controls()

    def cancel_work(self):
        if self.worker:self.worker.cancel.set();self.cancel.setEnabled(False);self.status.setText('当前文件完成后停止')

    def display_result(self,index):
        self.last_output=None;self.open_result.setEnabled(False)
        if index<0 or index>=len(self.results):
            self.summary.setText('该文件尚未处理，选择操作后点击开始。' if index>=0 else '拖入文件后选择操作，点击开始。')
            self.report.clear();self.last_output=None;self.open_result.setEnabled(False)
            return
        result=self.results[index]
        if not result.get('ok'):
            self.summary.setText('未完成 · '+Path(result.get('file','')).name)
            self.report.setPlainText(result.get('error','未知错误'));self.open_result.setEnabled(False);return
        self.summary.setText(result.get('conclusion','处理完成'))
        lines=['文件：'+result.get('file',''),'格式：'+result.get('format',''),
            '来源记录声明：'+('、'.join(result.get('sources',[])) or '无法确定'),
            '来源凭证：'+('发现 C2PA · '+result.get('c2pa_validation','') if result.get('has_c2pa') else '已检查部分未发现 C2PA')]
        for mark in result.get('marks',[]):lines.extend(['','文件标记：'+mark.get('text',''),
            '校验：'+mark.get('verification','')])
        if not result.get('marks'):lines.append('本工具文件标记：未读到')
        pixel=result.get('pixel')
        if pixel:lines.extend(['像素标记：'+pixel.get('text',''),'像素校验：'+pixel.get('verification','')])
        elif self.pixel.isChecked():lines.append('本工具 DCT 像素标记：未读到')
        for key in ('pixel_error','mark_error'):
            if result.get(key):lines.append(result[key])
        if result.get('output'):lines.extend(['','输出：'+result['output']])
        if result.get('actions'):lines.extend(['','处理动作：',*map(str,result['actions'])])
        lines.extend(['',*result.get('limits',[])])
        detail=result.get('detail',{})
        if detail.get('findings'):lines.extend(['','检测依据：',*map(str,detail['findings'])])
        if detail.get('unicode',{}).get('suspicious_total'):
            lines.append('发现隐形字符：'+str(detail['unicode']['suspicious_total'])+' 个（不等于 AI 生成）')
        if self.raw_report.isChecked() and detail:lines.extend(['','原始依据：',json.dumps(detail,ensure_ascii=False,indent=2)])
        self.report.setPlainText('\n'.join(lines));self.last_output=result.get('output')
        self.open_result.setEnabled(bool(self.last_output))

    def open_source(self):
        index=self.files.currentRow()
        if 0<=index<len(self.paths):QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.paths[index]).parent)))

    def open_output(self):
        if self.last_output:QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.last_output).parent)))

    def save_report(self):
        if not self.results:self.status.setText('请先运行检测或添加水印');return
        path,_=QFileDialog.getSaveFileName(self,'保存完整报告','','JSON 报告 (*.json)')
        if path:
            try:Path(path).write_text(json.dumps(self.results,ensure_ascii=False,indent=2),encoding='utf-8')
            except OSError as error:message_box(self,'保存失败',str(error),warning=True)

    def dragEnterEvent(self,event):
        if not self.busy and event.mimeData().hasUrls():event.acceptProposedAction()
    def dropEvent(self,event):
        self.add_paths([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]);event.acceptProposedAction()
