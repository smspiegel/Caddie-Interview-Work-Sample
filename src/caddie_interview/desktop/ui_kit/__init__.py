"""Shared Qt Widgets for the close."""

from functools import cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

STYLE = """
QWidget { color: #242722; }
QMainWindow, QDialog, QWidget#canvas { background: #f8f6ee; }
QWidget#sidebar { background: #ebe9df; border-right: 1px solid #d1cfc3; }
QWidget#sidebar[compact="true"] { border-right: none; border-bottom: 1px solid #d1cfc3; }
QWidget[paper="true"] { background: #fffdf8; }
QFrame#rule { background: #cdcbbf; border: none; }
QScrollArea { border: none; background: transparent; }
QWidget#inspectorBody { background: #fffdf8; }
QWidget#exportDetails { background: #f8f6ee; }
QLabel#sourcePreview { border: 1px solid #d6d3c7; }
QLabel[muted="true"] { color: #57564e; }
QLabel[tone="error"] { color: #862c24; }
QLabel[tone="saved"] { color: #2f583e; }
QLabel[tone="warning"] { color: #704914; }
QLabel[tone="working"] { color: #464e46; }
QPushButton, QLineEdit, QPlainTextEdit, QTableWidget, QListWidget {
    background: #fffdf8; border: 2px solid transparent;
    border-radius: 3px; selection-background-color: #dce2d7; selection-color: #242722;
}
QPushButton, QLineEdit, QPlainTextEdit, QListWidget { border-color: #cbc8bc; }
QPushButton { padding: 7px 14px; }
QPushButton[quiet="true"] { background: transparent; border-color: transparent; padding-left: 6px; padding-right: 6px; }
QPushButton[quiet="true"]:hover { background: #efede4; }
QPushButton:hover { background: #efede4; }
QPushButton:pressed { background: #dfdfd2; }
QPushButton:checked { background: #dfdfd2; border-color: #a8a69a; }
QPushButton[nav="true"] { text-align: left; background: transparent; border-color: transparent; }
QPushButton[nav="true"]:hover { background: #e6e3d8; }
QPushButton[nav="true"]:checked { background: #dce2d7; border-color: transparent; color: #242722; }
QPushButton[nav="true"]:disabled { color: #605e55; background: transparent; border-color: transparent; }
QPushButton[primary="true"] { background: #252522; color: #fffdf8; border-color: #252522; }
QPushButton[primary="true"]:hover { background: #393934; }
QPushButton[primary="true"]:pressed { background: #505049; }
QPushButton:disabled, QPushButton[primary="true"]:disabled {
    background: transparent; color: #605e55; border-color: #d2cfc3;
}
QLineEdit, QPlainTextEdit { padding: 5px; }
QHeaderView::section {
    background: #f8f6ee; color: #242722; font-weight: 600; border: 0;
    border-bottom: 1px solid #cdcbbf; padding: 7px 8px;
}
QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid #e1ded3; }
QTabWidget::pane { border: 0; border-top: 1px solid #cdcbbf; }
QTabWidget::tab-bar { alignment: left; }
QTabBar::tab { background: #f8f6ee; padding: 8px 14px; border: 2px solid transparent; }
QTabBar::tab:hover { background: #ebe9df; }
QTabBar::tab:selected { border-bottom-color: #242722; }
QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus,
QTableWidget:focus, QTabBar::tab:focus, QCheckBox:focus { border: 2px solid #285e82; }
QCheckBox { border: 2px solid transparent; }
"""


TYPE_SCALE = {"title": 1.6, "section": 1.25}
DEMO_FAMILY = "Hedvig Letters Sans"
SPACE, GAP, INSET = 8, 16, 24
TONE_INK = {"warning": "#704914", "error": "#862c24", "saved": "#2f583e", "working": "#464e46"}


@cache
def hedvig_available():
    if DEMO_FAMILY in QFontDatabase.families():
        return True
    asset = Path(__file__).with_name("fonts") / "HedvigLettersSans-Regular.ttf"
    if not asset.is_file():
        return False
    font_id = QFontDatabase.addApplicationFont(str(asset))
    return font_id >= 0 and DEMO_FAMILY in QFontDatabase.applicationFontFamilies(font_id)


def base_font():
    font = QFont(QApplication.font())
    if hedvig_available():
        font.setFamily(DEMO_FAMILY)
        font.setStyleName("")
    return font


def apply_theme(window):
    font = base_font()
    window.setFont(font)
    family_rule = f'QWidget {{ font-family: "{DEMO_FAMILY}"; }}' if hedvig_available() else ""
    window.setStyleSheet(STYLE + family_rule)


def label(text="", *, muted=False, strong=False):
    return configure_label(QLabel(text), muted=muted, strong=strong)


def configure_label(widget, *, muted=False, strong=False):
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setProperty("muted", muted)
    if strong:
        font = base_font()
        font.setWeight(QFont.Weight.DemiBold)
        widget.setFont(font)
    return widget


def heading(text="", *, role="section"):
    widget = label(text)
    widget.setProperty("typeRole", role)
    font = base_font()
    font.setWeight(QFont.Weight.DemiBold)
    font.setPointSizeF(font.pointSizeF() * TYPE_SCALE[role])
    widget.setFont(font)
    return widget


def rule(*, vertical=False):
    line = QFrame(objectName="rule")
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


def scrolled(widget):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


class StatusLabel(QLabel):
    def paintEvent(self, event):
        super().paintEvent(event)
        tone = self.property("tone")
        if not self.text() or tone not in TONE_INK:
            return
        painter = QPainter(self)
        text_height = self.heightForWidth(self.width())
        top = max(0, (self.height() - text_height) / 2) if text_height >= 0 else 0
        painter.translate(0, top + max(0, (self.fontMetrics().height() - 16) / 2))
        draw_icon(painter, tone, TONE_INK[tone])


def draw_icon(painter, name, color):
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.35)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    def stroke(*points):
        painter.drawPolyline([QPointF(*point) for point in points])

    match name:
        case "warning":
            stroke((8, 2), (14, 13), (2, 13), (8, 2))
            stroke((8, 6), (8, 8.5))
            painter.drawPoint(QPointF(8, 10.7))
        case "error" | "working":
            painter.drawEllipse(QRectF(2, 2, 12, 12))
            if name == "error":
                stroke((6, 6), (10, 10))
                stroke((6, 10), (10, 6))
            else:
                stroke((8, 5), (8, 8), (11, 8))
        case "saved":
            stroke((2.5, 8), (6.2, 11.5), (13.5, 4))
        case "folder":
            stroke((2, 13), (2, 4), (6.5, 4), (8, 6), (14, 6), (14, 13), (2, 13))
        case "review":
            painter.drawRoundedRect(QRectF(3, 2, 10, 12), 1, 1)
            stroke((5.5, 6), (10.5, 6))
            stroke((5.5, 9), (10.5, 9))
        case "export":
            stroke((8, 2), (8, 10))
            stroke((5, 7), (8, 10), (11, 7))
            stroke((2, 11), (2, 14), (14, 14), (14, 11))
        case "back":
            stroke((10, 3.5), (5, 8), (10, 12.5))
        case "closed":
            stroke((6, 3.5), (11, 8), (6, 12.5))
        case "open":
            stroke((3.5, 6), (8, 11), (12.5, 6))


@cache
def icon(name, color="#42483e"):
    image = QPixmap(32, 32)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    draw_icon(painter, name, color)
    painter.end()
    return QIcon(image)


def status_label():
    return configure_label(StatusLabel())


def status(widget, text, tone=""):
    changed = text != widget.text()
    widget.setText(text)
    widget.setProperty("tone", tone)
    if isinstance(widget, StatusLabel):
        widget.setContentsMargins(22 if text and tone in TONE_INK else 0, 0, 0, 0)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    if text and changed and widget.isVisible():
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))


def button(text, slot=None, *, primary=False, quiet=False, glyph=None):
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.setProperty("quiet", quiet)
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    if glyph:
        widget.setIcon(icon(glyph))
        widget.setIconSize(QSize(16, 16))
    widget.setAutoDefault(False)
    if slot:
        widget.clicked.connect(slot)
    return widget


class Disclosure(QWidget):
    def __init__(self, title="Details"):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE)
        self.toggle = button(title, quiet=True, glyph="closed")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.set_expanded)
        layout.addWidget(self.toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(SPACE)
        layout.addWidget(self.content, 1)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.content.hide()

    def set_expanded(self, expanded):
        self.content.setVisible(expanded)
        self.toggle.setIcon(icon("open" if expanded else "closed"))
        if self.toggle.isChecked() != expanded:
            self.toggle.setChecked(expanded)


class Details(Disclosure):
    def __init__(self, text=""):
        super().__init__()
        self.value = label(muted=True)
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.value)
        self.set_detail(text)

    def set_detail(self, text):
        self.value.setText(text)
        self.set_expanded(False)
        self.setVisible(bool(text))


def dialog_layout(dialog, title, description=""):
    apply_theme(dialog)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(INSET, INSET, INSET, INSET)
    layout.setSpacing(GAP)
    layout.addWidget(heading(title))
    if description:
        layout.addWidget(label(description, muted=True))
    layout.addWidget(rule())
    return layout


class WorkpaperTable(QTableWidget):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentRow() >= 0:
            self.cellActivated.emit(self.currentRow(), self.currentColumn())
            event.accept()
        else:
            super().keyPressEvent(event)


def table(name, headings, rows, amounts=()):
    widget = WorkpaperTable(len(rows), len(headings))
    widget.setAccessibleName(name)
    widget.setHorizontalHeaderLabels(headings)
    widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    widget.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    widget.setTabKeyNavigation(False)
    widget.setShowGrid(False)
    widget.setWordWrap(True)
    widget.verticalHeader().hide()
    header = widget.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for row_index, row in enumerate(rows):
        for column, text in enumerate(row):
            item = QTableWidgetItem(text)
            if column in amounts:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            widget.setItem(row_index, column, item)
    for column in range(len(headings)):
        side = Qt.AlignmentFlag.AlignRight if column in amounts else Qt.AlignmentFlag.AlignLeft
        widget.horizontalHeaderItem(column).setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
    widget.resizeRowsToContents()
    reflow = QTimer(widget, singleShot=True)
    reflow.timeout.connect(widget.resizeRowsToContents)
    header.sectionResized.connect(lambda *_: reflow.start())
    return widget


def confirm(parent, title, message, action):
    dialog = QMessageBox(parent)
    apply_theme(dialog)
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(message)
    cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
    accept = dialog.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    dialog.setDefaultButton(cancel)
    dialog.setEscapeButton(cancel)
    dialog.exec()
    return dialog.clickedButton() == accept
