"""Small painted activity indicators with no external animation assets."""
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class BusySpinner(QWidget):
    def __init__(self, parent=None, size=24):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.running = False
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.setInterval(24)
        self.timer.timeout.connect(self.advance)

    def set_running(self, running):
        self.running = bool(running)
        if self.running and self.isVisible():
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def advance(self):
        self.angle = (self.angle + 8) % 360
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.running:
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.running:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        stroke = max(2, self.width()/10)
        rect = QRectF(stroke, stroke, self.width()-2*stroke, self.height()-2*stroke)
        painter.setPen(QPen(QColor(80, 127, 221, 45), stroke))
        painter.drawEllipse(rect)
        pen = QPen(QColor('#4a79d5'), stroke)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, -self.angle*16, -255*16)


class LoadingOverlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(14)
        self.spinner = BusySpinner(self, 42)
        self.message = QLabel('正在加载页面…')
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setStyleSheet('color: #5675a7; font-size: 14px; background: transparent;')
        layout.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.message)
        self.hide()

    def display(self, visible, message='正在加载页面…', spinning=True):
        self.message.setText(message)
        self.spinner.set_running(visible and spinning)
        self.setVisible(visible)
        if visible:
            self.setGeometry(self.parentWidget().rect())
            self.raise_()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(242, 247, 255, 232))
        painter.drawRoundedRect(QRectF(self.rect()), 14, 14)
