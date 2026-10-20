"""Painted glass surfaces, cached frosted backdrops and original line icons."""
from pathlib import Path
from functools import lru_cache
from PySide6.QtCore import Qt, QPoint, QPointF, QRectF, QSize
from PySide6.QtGui import (QColor, QPainter, QPainterPath, QPen, QBrush, QImage,
    QPixmap, QIcon, QLinearGradient, QRadialGradient, QPalette)
from PySide6.QtWidgets import QWidget, QFrame, QToolTip, QMessageBox
from PySide6.QtSvg import QSvgRenderer


ASSETS = Path(__file__).with_name("assets")


STYLE = """
QWidget { font-family: 'Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI'; font-size: 13px; color: #23334d; background: transparent; }
QMainWindow { background: #e6effa; }
QDialog, QMessageBox { background: #f1f6fd; color: #243b61; }
QMessageBox QLabel { color: #243b61; background: transparent; }
QLabel#title { color: #172a49; font-size: 27px; font-weight: 700; }
QLabel#section { color: #213758; font-size: 14px; font-weight: 700; }
QLabel#muted { color: #60718e; font-size: 12px; }
QLabel#badge { color: #267c6a; background: rgba(220, 250, 240, 185); border: 1px solid rgba(255,255,255,210); padding: 6px 13px; border-radius: 14px; font-size: 12px; }
QLabel#step { color: #4773d7; background: rgba(221,235,255,210); border: 1px solid rgba(255,255,255,200); border-radius: 11px; font-weight: 700; }
QPushButton { color: #314d73; background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(255,255,255,215),stop:0.5 rgba(255,255,255,125),stop:1 rgba(231,239,255,150)); border: 1px solid rgba(255,255,255,230); border-radius: 13px; padding: 8px 12px; }
QPushButton:hover { color: #2860c6; background: rgba(247,251,255,235); border-color: rgba(127,166,235,155); }
QPushButton:pressed { background: rgba(207,225,253,200); border-color: rgba(102,150,231,190); }
QPushButton:focus { border-color: #84adf0; }
QPushButton:disabled { color: #8697b2; background: rgba(235,240,250,125); border-color: rgba(255,255,255,145); }
QPushButton#primary { color: white; font-weight: 700; border: 1px solid rgba(121,174,255,210); border-radius: 17px; padding: 11px 24px; background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #629eff,stop:0.45 #347dec,stop:1 #5068df); }
QPushButton#primary:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #72adff,stop:1 #3972e3); }
QPushButton#primary:pressed { background: #386ad0; }
QPushButton#primary:disabled { color: rgba(255,255,255,220); background: rgba(125,158,219,140); border-color: rgba(255,255,255,160); }
QPushButton#link { border: none; background: transparent; color: #4d77be; padding: 3px 5px; }
QPushButton#danger { color: #b4657e; }
QPushButton#danger:hover { background: rgba(255,233,243,215); border-color: rgba(235,174,193,155); }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox { color: #243b61; background: rgba(255,255,255,158); border: 1px solid rgba(162,185,222,100); border-top-color: rgba(255,255,255,245); border-radius: 11px; padding: 7px; selection-background-color: #648dea; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #89afee; background: rgba(255,255,255,218); }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: #8d9bb4; background: rgba(246,249,255,95); }
QComboBox { min-height: 23px; padding-right: 24px; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox QAbstractItemView { color: #243b61; background: #f4f8ff; border: 1px solid #d5e2f6; border-radius: 10px; selection-background-color: #e2edff; selection-color: #2d5cad; padding: 5px; outline: none; }
QListWidget { color: #334a6b; background: rgba(248,251,255,106); border: 1px solid rgba(255,255,255,205); border-radius: 13px; outline: none; }
QListWidget::item { padding: 8px; margin: 2px; border-radius: 9px; }
QListWidget::item:selected { color: #2c5eb4; background: rgba(212,228,254,175); border: 1px solid rgba(255,255,255,235); }
QListWidget::item:hover { background: rgba(229,240,255,155); }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; border-radius: 5px; border: 1px solid #b8ccea; background: rgba(255,255,255,190); }
QCheckBox::indicator:checked { background: #6595ea; border-color: #467acc; }
QSlider::groove:horizontal { height: 6px; background: rgba(140,164,205,90); border: 1px solid rgba(255,255,255,170); border-radius: 3px; }
QSlider::sub-page:horizontal { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #71b3f2,stop:1 #6986e5); border-radius: 3px; }
QSlider::handle:horizontal { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #ffffff,stop:1 #e8f1ff); border: 1px solid #a2bee7; width: 17px; margin: -7px 0; border-radius: 9px; }
QSlider::handle:horizontal:hover { border-color: #729ee6; background: white; }
QProgressBar { background: rgba(149,176,218,75); border: none; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: #6e91e7; border-radius: 3px; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 7px; border: none; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgba(100,130,182,100); border-radius: 3px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: rgba(100,130,182,160); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 7px; border: none; margin: 0 4px; }
QScrollBar::handle:horizontal { background: rgba(100,130,182,100); border-radius: 3px; min-width: 32px; }
QScrollBar::handle:horizontal:hover { background: rgba(100,130,182,160); }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QSplitter::handle { background: transparent; width: 12px; }
QToolTip { color: #2b4164; background: #f1f7ff; border: 1px solid #c5d6ee; padding: 8px; }
"""
STYLE += '\nQComboBox::down-arrow { image: url("' + (ASSETS / "chevron-down.svg").as_posix() + '"); width: 12px; height: 12px; }'
STYLE += '\nQCheckBox::indicator:checked { image: url("' + (ASSETS / "check.svg").as_posix() + '"); }'

POPUP_STYLE = """
QToolTip { color: #2b4164; background: #f1f7ff; border: 1px solid #c5d6ee; padding: 8px; }
QMessageBox { background: #f1f6fd; color: #243b61; }
QMessageBox QLabel { color: #243b61; background: transparent; }
"""


def apply_theme(application):
    """Apply the light palette to top-level popups as well as the main window."""
    if application.property('watermarkGlassTheme'):
        return
    if hasattr(application.styleHints(), 'setColorScheme'):
        application.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette(application.palette())
    colors = {'Window': '#f1f6fd', 'WindowText': '#243b61', 'Base': '#f8fbff',
              'AlternateBase': '#eaf2fc', 'Text': '#243b61', 'Button': '#f1f6fd',
              'ButtonText': '#314d73', 'ToolTipBase': '#f1f7ff', 'ToolTipText': '#243b61',
              'Highlight': '#648dea', 'HighlightedText': '#ffffff'}
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        for role, color in colors.items():
            palette.setColor(group, getattr(QPalette.ColorRole, role), QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor('#8d9bb4'))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor('#8697b2'))
    application.setPalette(palette)
    # Top-level tooltips need application scope. Keep the full glass widget
    # stylesheet on the main window so building the UI stays inexpensive.
    application.setStyleSheet(POPUP_STYLE)
    QToolTip.setPalette(palette)
    application.setProperty('watermarkGlassTheme', True)


def message_box(parent, title, message, warning=False):
    box = QMessageBox(parent)
    box.setOption(QMessageBox.Option.DontUseNativeDialog, True)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Information)
    box.setText(title)
    box.setInformativeText(message)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    return box.exec()


class GlassRoot(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.backdrop = QImage()
        self.frosted = QImage()

    def ensure_backdrop(self):
        if self.backdrop.size() == self.size():
            return
        width, height = max(1, self.width()), max(1, self.height())
        self.backdrop = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(self.backdrop)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QLinearGradient(0, 0, width, height)
        base.setColorAt(0, QColor("#e1edf9"))
        base.setColorAt(.47, QColor("#e8eefc"))
        base.setColorAt(1, QColor("#dceef3"))
        painter.fillRect(self.backdrop.rect(), base)
        for cx, cy, radius, color in [(0.08, .58, .64, "#9ac9fb"),
                                     (.89, .17, .49, "#9ee0e8"),
                                     (.41, .12, .45, "#c1b1ef"),
                                     (.83, .83, .45, "#bcacdf"),
                                     (.14, 1.05, .36, "#f1cbd9")]:
            center = QPointF(width * cx, height * cy)
            gradient = QRadialGradient(center, width * radius)
            gradient.setColorAt(0, QColor(color))
            transparent = QColor(color); transparent.setAlpha(0)
            gradient.setColorAt(1, transparent)
            painter.fillRect(self.backdrop.rect(), gradient)
        # A flowing ribbon gives the glass something tangible to refract.
        ribbon = QPainterPath()
        ribbon.moveTo(-width * .18, height * 1.04)
        ribbon.cubicTo(width * .08, height * .02, width * .42, height * 1.12, width * 1.1, height * .2)
        ribbon.cubicTo(width * .58, height * 1.12, width * .3, height * .2, -width * .18, height * 1.25)
        ribbon.closeSubpath()
        sweep = QLinearGradient(0, height, width, 0)
        sweep.setColorAt(0, QColor(111, 169, 234, 80))
        sweep.setColorAt(.5, QColor(172, 180, 241, 44))
        sweep.setColorAt(1, QColor(255, 255, 255, 95))
        painter.fillPath(ribbon, sweep)
        painter.setPen(QPen(QColor(255, 255, 255, 72), 1.2))
        painter.drawPath(ribbon)
        painter.end()
        self.frosted = self.backdrop.scaled(max(1, width // 26), max(1, height // 26),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation).scaled(
                width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

    def paintEvent(self, event):
        self.ensure_backdrop()
        painter = QPainter(self)
        painter.drawImage(0, 0, self.backdrop)


class GlassCard(QFrame):
    def __init__(self, radius=23, tint=100):
        super().__init__()
        self.radius, self.tint = radius, tint
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(5, 4, -5, -7)
        path = QPainterPath(); path.addRoundedRect(rect, self.radius, self.radius)
        # Soft depth is painted inside the widget's bounds, with no overlay widget
        # or graphics effect that could intercept a mouse click.
        for spread in range(5, 0, -1):
            shadow = rect.adjusted(-spread * .6, 1, spread * .6, spread)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(63, 83, 128, 3 + (5 - spread) * 2))
            painter.drawRoundedRect(shadow, self.radius + spread, self.radius + spread)
        painter.save(); painter.setClipPath(path)
        root = self.window().centralWidget() if hasattr(self.window(), "centralWidget") else None
        if isinstance(root, GlassRoot):
            root.ensure_backdrop()
            origin = self.mapTo(root, QPoint(0, 0))
            painter.drawImage(QRectF(self.rect()), root.frosted,
                QRectF(origin.x(), origin.y(), self.width(), self.height()))
        glaze = QLinearGradient(0, 0, self.width() * .35, self.height())
        glaze.setColorAt(0, QColor(255, 255, 255, min(235, self.tint + 58)))
        glaze.setColorAt(.4, QColor(249, 252, 255, self.tint))
        glaze.setColorAt(1, QColor(233, 242, 255, max(0, self.tint - 28)))
        painter.fillPath(path, glaze)
        painter.restore()
        rim = QLinearGradient(0, 0, self.width(), self.height())
        rim.setColorAt(0, QColor(255, 255, 255, 250))
        rim.setColorAt(.5, QColor(255, 255, 255, 185))
        rim.setColorAt(1, QColor(154, 180, 224, 90))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(rim), 1.3)); painter.drawPath(path)
        inner = QPainterPath(); inner.addRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), self.radius - 1, self.radius - 1)
        painter.setPen(QPen(QColor(255, 255, 255, 75), .8)); painter.drawPath(inner)


def app_icon():
    return QIcon(str(ASSETS / "watermark.ico"))


@lru_cache(maxsize=64)
def line_icon(name, color="#4d709f"):
    paths = {
        "book": '<path d="M12 5v16M12 5C9 2 5 2 2 3v16c4-1 7-1 10 2 3-3 6-3 10-2V3c-4-1-7-1-10 2Z"/><path d="M5 7h4m-4 4h4m6-4h4m-4 4h4"/>',
        "convert": '<path d="M4 7h16m-4-4 4 4-4 4M20 17H4m4-4-4 4 4 4"/>',
        "upload": '<path d="M12 15V3m-4 4 4-4 4 4M5 14v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/>',
        "folder": '<path d="M3 8V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v1M3 8h17a1 1 0 0 1 1 1l-2 11H4L2 10a2 2 0 0 1 1-2Z"/>',
        "save": '<path d="M5 3h12l4 4v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M7 3v6h9V3M7 21v-8h10v8"/>',
        "text": '<path d="M4 5h16M12 5v15M8 20h8M4 5v3m16-3v3"/>',
        "image": '<rect x="3" y="3" width="18" height="18" rx="4"/><circle cx="8" cy="8" r="1.4"/><path d="m3 17 5-5 4 4 4-6 5 7"/>',
        "copy": '<rect x="8" y="8" width="13" height="13" rx="3"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
        "trash": '<path d="M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>',
        "left": '<path d="m14 5-7 7 7 7"/>',
        "right": '<path d="m10 5 7 7-7 7"/>',
        "export": '<path d="M12 15V3m-4 4 4-4 4 4M4 14v6h16v-6"/>',
        "check": '<path d="m5 12 4 4L19 6"/>',
        "sliders": '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="white"/><circle cx="15" cy="17" r="3" fill="white"/>',
        "preview": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
        "layers": '<path d="m12 3 10 5-10 5L2 8l10-5Zm-10 9 10 5 10-5M2 16l10 5 10-5"/>',
        "glass": '<rect x="2" y="6" width="20" height="12" rx="5"/><path d="m6 10 3-2m-2 7 8-7m0 7 3-2"/>',
        "reset": '<path d="M4 10a8 8 0 1 1 1 8M4 4v6h6"/>',
        "undo": '<path d="M3 10h11a7 7 0 0 1 0 14M8 5l-5 5 5 5" transform="translate(0,-2)"/>',
        "redo": '<path d="M21 10H10a7 7 0 0 0 0 14M16 5l5 5-5 5" transform="translate(0,-2)"/>',
        "moire": '<path d="M2 4c6 0 10 16 20 16M2 8c8 0 10 12 20 12M2 12c8 0 10 8 20 8M2 16c8 0 12 4 20 4M2 20c6 0 10-16 20-16M2 16c8 0 10-12 20-12M2 12c8 0 10-8 20-8"/>',
    }
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{paths[name]}</g></svg>'
    renderer = QSvgRenderer(svg.encode())
    pixmap = QPixmap(48, 48); pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap);renderer.render(painter);painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def decorate_button(button, name, color="#4d709f"):
    button.setIcon(line_icon(name, color))
    button.setIconSize(QSize(17, 17))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
