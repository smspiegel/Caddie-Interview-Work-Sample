"""Shared Qt Widgets for the close."""

from functools import cache
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QFont, QFontDatabase, QPainter, QPen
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
)

STYLE = """
QWidget { color: #242722; }
QMainWindow, QDialog, QWidget#canvas { background: #f8f6ee; }
QWidget#sidebar { background: #ebe9df; border-right: 1px solid #d1cfc3; }
QFrame#rule { background: #cdcbbf; border: none; }
QScrollArea { border: none; background: transparent; }
QWidget#inspectorBody { background: #fffdf8; }
QWidget#exportDetails { background: #f8f6ee; }
QLabel#sourcePreview { border: 1px solid #d6d3c7; }
QLabel[muted="true"] { color: #57564e; }
QLabel[tone="error"] { color: #862c24; }
QLabel[tone="saved"] { color: #2f583e; }
QLabel[tone="warning"] { color: #704914; }
QPushButton, QLineEdit, QPlainTextEdit, QTableWidget, QListWidget {
    background: #fffdf8; border: 2px solid transparent;
    border-radius: 3px; selection-background-color: #dce2d7; selection-color: #242722;
}
QPushButton, QLineEdit, QPlainTextEdit, QListWidget { border-color: #cbc8bc; }
QPushButton { padding: 7px 14px; }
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
QTabBar::tab { background: #f8f6ee; padding: 8px 14px; border: 2px solid transparent; }
QTabBar::tab:hover { background: #ebe9df; }
QTabBar::tab:selected { border-bottom-color: #242722; }
QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus,
QTableWidget:focus, QTabBar::tab:focus, QCheckBox:focus { border: 2px solid #285e82; }
QCheckBox { border: 2px solid transparent; }
"""


TYPE_SCALE = {"title": 1.6, "section": 1.25}
DEMO_FAMILY = "Hedvig Letters Sans"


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
        if not self.text() or tone not in {"warning", "error", "saved"}:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self.palette().color(self.foregroundRole()))
        pen.setWidthF(1.35)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        text_height = self.heightForWidth(self.width())
        top = max(0, (self.height() - text_height) / 2) if text_height >= 0 else 0
        painter.translate(1, top + max(0, (self.fontMetrics().height() - 12) / 2))
        if tone == "warning":
            painter.drawPolygon([QPointF(6, 1), QPointF(12, 12), QPointF(0, 12)])
            painter.drawLine(QPointF(6, 4.5), QPointF(6, 7.3))
            painter.drawPoint(QPointF(6, 9.5))
        elif tone == "error":
            painter.drawEllipse(QPointF(6, 6), 5.5, 5.5)
            painter.drawLine(QPointF(4, 4), QPointF(8, 8))
            painter.drawLine(QPointF(4, 8), QPointF(8, 4))
        else:
            painter.drawPolyline([QPointF(1, 6), QPointF(4.5, 9.5), QPointF(11.5, 2)])


def status_label():
    return configure_label(StatusLabel())


def status(widget, text, tone=""):
    changed = text != widget.text()
    widget.setText(text)
    widget.setProperty("tone", tone)
    if isinstance(widget, StatusLabel):
        widget.setContentsMargins(20 if text and tone in {"warning", "error", "saved"} else 0, 0, 0, 0)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    if text and changed and widget.isVisible():
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))


def button(text, slot=None, *, primary=False):
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.setAutoDefault(False)
    if slot:
        widget.clicked.connect(slot)
    return widget


def table(name, headings, rows, amounts=()):
    widget = QTableWidget(len(rows), len(headings))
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
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(message)
    cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
    accept = dialog.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    dialog.setDefaultButton(cancel)
    dialog.setEscapeButton(cancel)
    dialog.exec()
    return dialog.clickedButton() == accept
