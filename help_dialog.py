"""Searchable local usage and conversion guides, opened from the header."""
from pathlib import Path
from PySide6.QtCore import Qt,QSize
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QTextBrowser
from glass_theme import GlassRoot,GlassCard,decorate_button,line_icon

class GuideDialog(QDialog):
    def __init__(self,name,parent=None):
        super().__init__(parent)
        title='使用说明' if name=='user_guide' else '转换列表'
        self.setWindowTitle(title);self.resize(1000,750);self.setMinimumSize(650,480)
        self.root=GlassRoot();outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0);outer.addWidget(self.root)
        layout=QVBoxLayout(self.root);layout.setContentsMargins(16,16,16,16);layout.setSpacing(10)
        row=QHBoxLayout();icon=QLabel();icon.setPixmap(line_icon('book' if name=='user_guide' else 'convert').pixmap(QSize(28,28)))
        label=QLabel(title);label.setObjectName('title');row.addWidget(icon);row.addWidget(label);row.addStretch()
        self.search=QLineEdit();self.search.setPlaceholderText('输入功能、按钮或格式名称');self.search.setMaximumWidth(310)
        self.find_button=QPushButton('查找');self.find_button.clicked.connect(self.find_text)
        self.search.returnPressed.connect(self.find_text);row.addWidget(self.search);row.addWidget(self.find_button)
        layout.addLayout(row)
        card=GlassCard(radius=22,tint=170);inside=QVBoxLayout(card);inside.setContentsMargins(16,16,16,16)
        self.browser=QTextBrowser();self.browser.setOpenExternalLinks(False)
        self.browser.setStyleSheet('QTextBrowser { background: rgba(255,255,255,175); border: none; border-radius: 12px; padding: 14px; }')
        path=Path(__file__).parent/'docs'/(name+'.html')
        self.browser.setHtml(path.read_text(encoding='utf-8'))
        inside.addWidget(self.browser);layout.addWidget(card,1)
        row=QHBoxLayout();self.find_status=QLabel('可滚动阅读，或输入关键字查找。');self.find_status.setObjectName('muted')
        row.addWidget(self.find_status,1);close=QPushButton('关闭');close.clicked.connect(self.accept)
        decorate_button(close,'check');row.addWidget(close);layout.addLayout(row)

    def centralWidget(self):return self.root

    def find_text(self):
        text=self.search.text().strip()
        if not text:self.find_status.setText('请输入要查找的关键字。');return
        if not self.browser.find(text):
            cursor=self.browser.textCursor();cursor.movePosition(QTextCursor.MoveOperation.Start)
            self.browser.setTextCursor(cursor)
            if not self.browser.find(text):self.find_status.setText('未找到：'+text);return
        self.find_status.setText('已定位：'+text+' · 再次查找可定位下一个结果。')
