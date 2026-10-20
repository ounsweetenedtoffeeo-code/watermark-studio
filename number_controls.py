"""Numeric fields with separate, vector-drawn step buttons and reliable hit areas."""
import weakref
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QLinearGradient
from PySide6.QtWidgets import QSpinBox, QDoubleSpinBox, QAbstractSpinBox, QAbstractButton, QWidget, QApplication


class StepButton(QAbstractButton):
    def __init__(self, direction, parent):
        super().__init__(parent)
        self.direction = direction
        # NoFocus lets Qt focus the parent input on click. Accept focus here,
        # then restore the previous widget before processing the actual press.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.previous_focus = None
        QApplication.instance().focusChanged.connect(self.remember_focus)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRepeat(True)
        self.setAutoRepeatDelay(350)
        self.setAutoRepeatInterval(80)
        self.setToolTip("增加数值" if direction > 0 else "减小数值")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isDown() or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#c3dafa" if self.isDown() else "#e5f0ff"))
            painter.drawRoundedRect(self.rect().adjusted(2, 1, -2, -1), 7, 7)
        pen = QPen(QColor("#5278ae"), 1.65)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        center_x, center_y = self.width() / 2, self.height() / 2
        offset = 2.2 * self.direction
        painter.drawPolyline([QPointF(center_x - 4.2, center_y + offset),
                              QPointF(center_x, center_y - offset),
                              QPointF(center_x + 4.2, center_y + offset)])

    def mousePressEvent(self, event):
        previous = self.previous_focus() if self.previous_focus is not None else None
        if previous is not None:
            try:
                if previous.window() is self.window():
                    previous.setFocus(Qt.FocusReason.OtherFocusReason)
            except RuntimeError:
                pass
        super().mousePressEvent(event)
        event.accept()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)

    def remember_focus(self, previous, current):
        if current is self:
            self.previous_focus = weakref.ref(previous) if previous is not None else None

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


class StepPanel(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.up = StepButton(1, self)
        self.down = StepButton(-1, self)
        self.up.clicked.connect(lambda: self.change_value(owner, 1))
        self.down.clicked.connect(lambda: self.change_value(owner, -1))

    def change_value(self, owner, direction):
        owner.stepBy(direction)
        # QAbstractSpinBox selects the number after stepping even without focus.
        # Keep button clicks from looking like a click into the input behind them.
        if not owner.hasFocus() and not owner.lineEdit().hasFocus():
            owner.lineEdit().deselect()

    def resizeEvent(self, event):
        half = self.height() // 2
        self.up.setGeometry(0, 0, self.width(), half)
        self.down.setGeometry(0, half, self.width(), self.height() - half)
        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        gradient=QLinearGradient(0,0,0,self.height())
        gradient.setColorAt(0,QColor(255,255,255,205))
        gradient.setColorAt(1,QColor(222,235,253,180))
        painter.setBrush(gradient)
        painter.drawRoundedRect(self.rect(), 9, 9)
        painter.setPen(QPen(QColor(170,196,230,90), 1))
        painter.drawLine(0, 3, 0, self.height() - 4)
        painter.drawLine(5, self.height() // 2, self.width() - 5, self.height() // 2)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()


class _StepMixin:
    def install_steps(self):
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setMinimumHeight(36)
        self.lineEdit().setTextMargins(0, 0, 33, 0)
        self.step_panel = StepPanel(self)
        self.layout_steps()

    def layout_steps(self):
        panel = getattr(self, "step_panel", None)
        if panel is not None:
            panel.setGeometry(max(0, self.width() - 31), 1, 30, max(2, self.height() - 2))
            panel.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout_steps()

    def changeEvent(self, event):
        super().changeEvent(event)
        self.layout_steps()


class IntSpinBox(_StepMixin, QSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.install_steps()


class DoubleSpinBox(_StepMixin, QDoubleSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.install_steps()
