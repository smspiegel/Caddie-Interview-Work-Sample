"""Shared Qt Widgets for the close."""

from functools import cache
from itertools import islice
from pathlib import Path
from string import Template

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAccessible, QAccessibleAnnouncementEvent, QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette,
    QPen, QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QListView,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

# Cool workpaper palette. Color identifies state; the label identifies meaning.
CANVAS, SURFACE, INK = "#F4F6FA", "#FCFDFF", "#182230"
MUTED, BORDER, DIVIDER = "#526176", "#7E8DA3", "#D9E0EB"
ACCENT, FOCUS = "#23467D", "#2856A0"
SELECTION, QUIET_HOVER = "#DFEAFC", "#ECF1F8"
CONTROL_RADIUS, PANEL_RADIUS, PILL_RADIUS = 8, 12, 16
TYPE_SCALE = {"title": 1.6, "section": 1.25}
DEMO_FAMILY = "Hedvig Letters Sans"
TIGHT, SPACE, GAP, INSET = 4, 8, 16, 24
TONE_INK = {"warning": "#735018", "error": "#A12836", "saved": "#246045", "working": "#344A68"}
STATUS_ICONS = {"acknowledged": "user-round", "skipped": "skip-forward"}
TONE_FILL = {"acknowledged": "#DFEAFC", "skipped": "#DFEAFC", "warning": "#FFF2D7", "error": "#FDEBED", "saved": "#E9F5EE", "working": "#E8EFFB"}

# Strong fill, supporting tint, and text on the strong fill.
ACTION_COLORS = {
    "blue": ("#23467D", "#DCE8F9", SURFACE),
    "green": ("#216047", "#D9EBE0", SURFACE),
    "yellow": ("#EAC46B", "#F7E7C0", "#382809"),
    "red": ("#972C3D", "#F3DCE3", SURFACE),
}


def action_styles():
    rules = []
    for role, (fill, tint, text) in ACTION_COLORS.items():
        base = f'QPushButton[actionRole="{role}"]'
        for selector, color, foreground in (
            (base, tint, INK),
            (f'{base}[primary="true"]', fill, text),
            (f'{base}[chip="true"]:checked', "#BCD3F3", ACCENT),
        ):
            for state, depth in (("", 100), (":hover", 103), (":pressed", 110)):
                top = QColor(color).darker(depth).name()
                bottom = QColor(top).darker(102 if state == ":pressed" else 107).name()
                rules.append(
                    f'{selector}{state}:enabled {{ color: {foreground}; '
                    f'background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bottom}); }}'
                )
    return "\n".join(rules)


STYLE = Template("""
QWidget { color: $ink; }
QMainWindow, QDialog, QWidget#canvas, QWidget#exportDetails { background: $canvas; }
QWidget#sidebar { background: $surface; border-right: 1px solid $divider; }
QWidget#sidebar[compact="true"] { border-right: none; border-bottom: 1px solid $divider; }
QWidget[paper="true"], QWidget#inspectorBody { background: $surface; border-radius: ${panel_radius}px; }
QWidget[feedbackTone="error"] { background: $error_fill; border-radius: ${control_radius}px; }
QFrame#rule { background: $divider; border: none; }
QAbstractScrollArea { border: none; }
QScrollArea, QWidget[scrollContent="true"] { background: $canvas; }
QLabel#profileAvatar { background: $selection; border-radius: 14px; }
QLabel[muted="true"] { color: $muted; }
QLabel[tone="error"] { color: $ink; }
QLabel[tone="saved"] { color: $ink; }
QLabel[tone="warning"] { color: $ink; }
QLabel[tone="working"] { color: $working; }
QLabel[badge="true"] { color: $muted; }
QLabel[badge="true"][tone="acknowledged"], QLabel[badge="true"][tone="skipped"] { color: $accent; }
QLabel[badge="true"][tone="warning"], QLabel[badge="true"][tone="saved"],
QLabel[badge="true"][tone="error"], QLabel[badge="true"][tone="working"] { color: $ink; }
QPushButton, QLineEdit, QDateEdit, QComboBox {
    background: $surface; border: 2px solid transparent;
    border-radius: ${control_radius}px; selection-background-color: $selection; selection-color: $ink;
}
QPlainTextEdit, QTableWidget, QListWidget {
    background: $surface; selection-background-color: $selection; selection-color: $ink;
}
QPushButton { border-color: transparent; padding: 7px 14px; min-height: 22px; }
QPushButton[chip="true"] { border-radius: ${pill_radius}px; padding: 4px 12px; }
$buttons
QPushButton[actionRole="disclosure"] {
    text-align: left; padding: 5px 10px; color: $muted;
    background: $quiet_hover; border-color: transparent;
}
QPushButton[actionRole="disclosure"]:hover { background: $selection; color: $ink; }
QPushButton[actionRole="disclosure"]:pressed { background: #D4E2F4; }
QPushButton[actionRole="disclosure"]:checked { background: $selection; color: $accent; }
QPushButton[actionRole="disclosure"][inline="true"] { background: transparent; padding: 3px 6px; }
QPushButton[actionRole="disclosure"][inline="true"]:hover,
QPushButton[actionRole="disclosure"][inline="true"]:checked { background: $quiet_hover; }
QPushButton[actionRole="disclosure"][inline="true"]:pressed { background: $selection; }
QPushButton[workflowStep="true"] {
    text-align: left; padding-left: 34px; background: transparent;
}
QPushButton[workflowStep="true"][compact="true"] {
    text-align: center; padding: 24px 3px 4px;
}
QPushButton[workflowStep="true"]:hover { background: $quiet_hover; }
QPushButton[workflowStep="true"]:checked { background: $selection; color: $accent; }
QPushButton:disabled { background: $quiet_hover; color: $muted; }
QPushButton[workflowStep="true"]:disabled { background: transparent; color: $muted; }
QPushButton:focus { text-decoration: underline; }
QProgressBar { background: $quiet_hover; border: 1px solid $border; border-radius: 3px; min-height: 6px; max-height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 2px; }
QLineEdit, QDateEdit, QPlainTextEdit, QComboBox { padding: 5px 8px; }
QLineEdit { placeholder-text-color: $muted; }
QDateEdit QLineEdit { background: transparent; border: none; padding: 0; }
QComboBox::drop-down { width: 24px; border: 0; }
QComboBox::down-arrow { image: none; }
QComboBox:hover { background: $quiet_hover; }
QComboBox QAbstractItemView {
    background: $surface; color: $ink;
    selection-background-color: $selection; selection-color: $ink; padding: 4px;
}
QComboBox QAbstractItemView::item { padding: 5px 7px; }
QHeaderView::section {
    background: $canvas; color: $ink; font-weight: 600; border: 0;
    border-bottom: 1px solid $divider; padding: 7px 8px;
}
QTableWidget#workbookEvidence QTableCornerButton::section { background: $canvas; border: none; }
QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid $divider; }
QTabWidget::pane { border: 0; border-top: 1px solid $divider; }
QTabWidget::tab-bar { alignment: left; }
QTabBar::tab { background: transparent; padding: 6px 14px; border: 2px solid transparent; border-radius: ${control_radius}px; }
QTabBar::tab:hover { background: $quiet_hover; }
QTabBar::tab:selected { background: $selection; color: $accent; }
QLineEdit:focus, QDateEdit:focus, QComboBox:focus, QTabBar::tab:focus, QCheckBox:focus { border: 2px solid $focus; }
QDateEdit QLineEdit:focus { border: none; }
QPlainTextEdit:focus { background: $quiet_hover; }
QTableWidget:focus, QListWidget:focus { selection-background-color: #BCD3F3; }
QCheckBox { border: 2px solid transparent; }
""").substitute(
    buttons=action_styles(), canvas=CANVAS, surface=SURFACE, ink=INK, muted=MUTED, border=BORDER, divider=DIVIDER,
    accent=ACCENT, focus=FOCUS,
    selection=SELECTION, quiet_hover=QUIET_HOVER, control_radius=CONTROL_RADIUS,
    panel_radius=PANEL_RADIUS, pill_radius=PILL_RADIUS,
    **TONE_INK, **{f"{tone}_fill": fill for tone, fill in TONE_FILL.items()},
)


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
    palette = window.palette()
    roles = QPalette.ColorRole
    for role, color in (
        (roles.Window, CANVAS), (roles.Base, SURFACE), (roles.AlternateBase, CANVAS),
        (roles.WindowText, INK), (roles.Text, INK), (roles.Button, SURFACE), (roles.ButtonText, INK),
        (roles.PlaceholderText, MUTED), (roles.Highlight, SELECTION), (roles.HighlightedText, INK),
    ):
        palette.setColor(role, QColor(color))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(MUTED))
    window.setPalette(palette)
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
    widget.setProperty("scrollContent", True)
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


class StatusLabel(QLabel):
    def __init__(self):
        super().__init__()
        self.activity = ""
        self.dots = 0
        self.activity_timer = QTimer(self, interval=450)
        self.activity_timer.timeout.connect(self.tick_activity)

    def show_activity(self, text):
        self.activity = text.rstrip(".…")
        if not self.activity_timer.isActive():
            self.dots = 1
            self.activity_timer.start()
        self.setText(self.activity + "." * self.dots)

    def tick_activity(self):
        self.dots = self.dots % 3 + 1
        self.setText(self.activity + "." * self.dots)

    def paintEvent(self, event):
        super().paintEvent(event)
        tone = self.property("tone")
        if not self.text() or tone not in TONE_INK or tone == "warning":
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


@cache
def icon(name, color=MUTED):
    asset = Path(__file__).with_name("icons") / f"{name}.svg"
    svg = asset.read_bytes().replace(b"currentColor", color.encode("ascii"))
    image = QPixmap(32, 32)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg).render(painter, QRectF(0, 0, 16, 16))
    painter.end()
    return QIcon(image)


FILE_ICONS = {
    ".pdf": "file-text",
    **dict.fromkeys((".bmp", ".gif", ".heic", ".jpeg", ".jpg", ".png", ".svg", ".tif", ".tiff", ".webp"), "file-image"),
    **dict.fromkeys((".csv", ".ods", ".tsv", ".xls", ".xlsb", ".xlsm", ".xlsx"), "sheet"),
    **dict.fromkeys((".md", ".markdown", ".html", ".json", ".xml"), "file-code"),
    **dict.fromkeys((".doc", ".docx", ".log", ".odt", ".rtf", ".txt"), "file-type"),
    **dict.fromkeys((".eml", ".mbox", ".msg"), "mail"),
    **dict.fromkeys((".7z", ".gz", ".tar", ".zip"), "file-archive"),
}


def file_icon(path):
    return icon(FILE_ICONS.get(Path(path).suffix.lower(), "file"))


class FileLabel(QWidget):
    def __init__(self, text_widget, path=""):
        super().__init__()
        self.mark = QLabel()
        self.mark.setFixedSize(16, 18)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE)
        layout.addWidget(self.mark, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addWidget(text_widget, 1)
        self.set_path(path)

    def set_path(self, path):
        self.mark.setPixmap(file_icon(path).pixmap(16, 16))


def status_label():
    widget = configure_label(StatusLabel())
    widget.hide()
    return widget


def status(widget, text, tone=""):
    changed = text != widget.text()
    widget.setProperty("tone", tone)
    if isinstance(widget, StatusLabel) and tone == "working":
        widget.show_activity(text)
    else:
        if isinstance(widget, StatusLabel):
            widget.activity_timer.stop()
        widget.setText(text)
    if isinstance(widget, StatusLabel):
        widget.setVisible(bool(text))
        widget.setContentsMargins(22 if text and tone in TONE_INK and tone != "warning" else 0, 0, 0, 0)
    refresh_style(widget)
    if text and changed and widget.isVisible():
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))


def refresh_style(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def feedback_tone(widget, tone):
    if widget.property("feedbackTone") != tone:
        widget.setProperty("feedbackTone", tone)
        margin = (12, 8, 12, 8) if tone == "error" else (0, 0, 0, 0)
        widget.layout().setContentsMargins(*margin)
        refresh_style(widget)


class BadgeLabel(QLabel):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tone = self.property("tone")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TONE_FILL.get(tone, QUIET_HOVER)))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), self.height() / 2, self.height() / 2)
        if icon_name := STATUS_ICONS.get(tone):
            icon(icon_name, ACCENT).paint(painter, 9, (self.height() - 14) // 2, 14, 14)
        painter.end()
        super().paintEvent(event)


def badge(text="", tone=""):
    widget = configure_label(BadgeLabel())
    widget.setWordWrap(False)
    widget.setContentsMargins(10, 3, 10, 3)
    widget.setProperty("badge", True)
    set_badge(widget, text, tone)
    return widget


def set_badge(widget, text, tone=""):
    widget.setContentsMargins(28 if tone in STATUS_ICONS else 10, 3, 10, 3)
    widget.setText(text)
    widget.setProperty("tone", tone)
    widget.setVisible(bool(text))
    refresh_style(widget)


def button(text, slot=None, *, primary=False, role="blue", icon_name=None):
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.setProperty("actionRole", role)
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    if icon_name:
        widget.setIcon(icon(icon_name, SURFACE if primary and role in {"blue", "green", "red"} else MUTED))
        widget.setIconSize(QSize(16, 16))
    widget.setAutoDefault(False)
    if slot:
        widget.clicked.connect(slot)
    return widget


class WorkflowStep(QPushButton):
    def __init__(self, text, action):
        super().__init__(text)
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty("workflowStep", True)
        self.compact = False
        self.visited = False
        self.links = (None, None)
        self.clicked.connect(action)

    def set_compact(self, compact):
        self.compact = compact
        self.setProperty("compact", compact)
        refresh_style(self)
        self.updateGeometry()
        self.update()

    def show_status(self, current, visited, before, after):
        self.setChecked(current)
        self.visited = visited
        self.links = before, after
        description = "Current step" if current else "Opened this session" if visited else "Upcoming step"
        self.setAccessibleDescription(description)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.compact:
            center = QPointF(self.width() / 2, 14)
            ends = QPointF(0, center.y()), QPointF(self.width(), center.y())
        else:
            center = QPointF(17, self.height() / 2)
            ends = QPointF(center.x(), 0), QPointF(center.x(), self.height())
        for link, end in zip(self.links, ends, strict=True):
            if link is not None:
                painter.setPen(QPen(QColor(ACCENT if link else DIVIDER), 2))
                painter.drawLine(center, end)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#AFCBEF"))
            painter.drawEllipse(center, 9, 9)
        painter.setPen(QPen(QColor(ACCENT if self.visited else BORDER), 1.5))
        painter.setBrush(QColor(ACCENT if self.visited else SURFACE))
        painter.drawEllipse(center, 5, 5)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(SURFACE))
            painter.drawEllipse(center, 2, 2)


def busy_indicator():
    widget = QProgressBar()
    widget.setRange(0, 0)
    widget.setTextVisible(False)
    widget.setAccessibleName("Working")
    widget.hide()
    return widget


def chip(text):
    widget = button(text)
    widget.setCheckable(True)
    widget.setProperty("chip", True)
    return widget


class SourcePicker(QComboBox):
    def __init__(self):
        super().__init__()
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")
        self.setView(QListView(self))
        self.setMaxVisibleItems(8)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.translate(self.width() - 23, (self.height() - 16) / 2)
        icon("chevron-down").paint(painter, 0, 0, 16, 16)


class Disclosure(QWidget):
    def __init__(self, title="Details", *, inline=False, fill=False):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TIGHT)
        if not fill:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.toggle = button(title, role="disclosure", icon_name="chevron-right")
        self.toggle.setProperty("inline", inline)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.set_expanded)
        layout.addWidget(self.toggle, alignment=Qt.AlignmentFlag.AlignLeft if inline else Qt.AlignmentFlag(0))
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(GAP, TIGHT, GAP, TIGHT)
        self.body.setSpacing(SPACE)
        layout.addWidget(self.content, int(fill))
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.content.hide()

    def set_expanded(self, expanded):
        self.content.setVisible(expanded)
        self.toggle.setIcon(icon("chevron-down" if expanded else "chevron-right"))
        if self.toggle.isChecked() != expanded:
            self.toggle.setChecked(expanded)


class Details(Disclosure):
    def __init__(self, text="", *, inline=False):
        super().__init__(inline=inline)
        self.value = label(muted=True)
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.value)
        self.set_detail(text)

    def set_detail(self, text):
        self.value.setText(text)
        self.set_expanded(False)
        self.setVisible(bool(text))


def dialog_layout(dialog, title, description="", *, file_path=None):
    apply_theme(dialog)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(INSET, INSET, INSET, INSET)
    layout.setSpacing(GAP)
    title_widget = heading(title)
    layout.addWidget(FileLabel(title_widget, file_path) if file_path else title_widget)
    if description:
        layout.addWidget(label(description, muted=True))
    layout.addWidget(rule())
    return layout


class WorkpaperTable(QTableWidget):
    def fit_rows(self):
        header = self.horizontalHeader()
        header_height = max(header.height(), header.sizeHint().height())
        rows_height = self.verticalHeader().length()
        horizontal = self.horizontalScrollBar()
        scrollbar = horizontal.sizeHint().height() if horizontal.isVisible() else 0
        full_height = header_height + rows_height + scrollbar + 2
        visible_rows = (self.rowHeight(row) for row in range(self.rowCount()) if not self.isRowHidden(row))
        minimum = header_height + sum(islice(visible_rows, 4)) + scrollbar + 2
        self.setMinimumHeight(full_height if self.property("showAllRows") else min(full_height, minimum))
        self.setMaximumHeight(full_height)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentRow() >= 0:
            self.cellActivated.emit(self.currentRow(), self.currentColumn())
            event.accept()
        else:
            super().keyPressEvent(event)


BADGE_ROLE = Qt.ItemDataRole.UserRole + 1


def set_cell_badge(item, tone):
    item.setData(BADGE_ROLE, tone)


class TableBadgeDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        tone = index.data(BADGE_ROLE)
        return hint + QSize(36 if tone in STATUS_ICONS else 18, 2) if tone is not None else hint

    def paint(self, painter, option, index):
        tone = index.data(BADGE_ROLE)
        if tone is None:
            super().paint(painter, option, index)
            return
        base = QStyleOptionViewItem(option)
        self.initStyleOption(base, index)
        text, base.text = base.text, ""
        base.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, base, painter, base.widget)
        height = base.fontMetrics.height() + 4
        icon_name = STATUS_ICONS.get(tone)
        icon_width = 18 if icon_name else 0
        width = min(max(1, base.rect.width() - 12), base.fontMetrics.horizontalAdvance(text) + 18 + icon_width)
        pill = QRectF(base.rect.left() + 8, base.rect.center().y() - height / 2, width, height)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TONE_FILL.get(tone, QUIET_HOVER)))
        painter.drawRoundedRect(pill, height / 2, height / 2)
        painter.setFont(base.font)
        painter.setPen(QColor(ACCENT if icon_name else INK))
        if icon_name:
            icon(icon_name, ACCENT).paint(painter, int(pill.left() + 8), int(pill.center().y() - 7), 14, 14)
        text_rect = pill.adjusted(icon_width, 0, 0, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter,
                         base.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight, max(1, width - 12 - icon_width)))
        painter.restore()


def table(name, headings, rows, amounts=(), *, fit=False):
    widget = WorkpaperTable(len(rows), len(headings))
    widget.setItemDelegate(TableBadgeDelegate(widget))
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
    if fit:
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        widget.verticalHeader().geometriesChanged.connect(widget.fit_rows)
        widget.horizontalScrollBar().rangeChanged.connect(lambda *_: widget.fit_rows())
        reflow.timeout.connect(widget.fit_rows)
        widget.fit_rows()
    header.sectionResized.connect(lambda *_: reflow.start())
    return widget


def confirm(parent, title, message, action):
    dialog = QMessageBox(parent)
    apply_theme(dialog)
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(message)
    cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
    cancel.setProperty("actionRole", "blue")
    accept = button(action, primary=True, role="yellow")
    dialog.addButton(accept, QMessageBox.ButtonRole.AcceptRole)
    dialog.setDefaultButton(cancel)
    dialog.setEscapeButton(cancel)
    dialog.exec()
    return dialog.clickedButton() == accept
