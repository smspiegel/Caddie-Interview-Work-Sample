"""Qt Widgets entry point for an offline month-end close."""

from pathlib import Path
from sqlite3 import Error as SQLiteError, OperationalError

from PySide6.QtCore import QThread, Qt, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..contracts import DRAFT
from .pages import DocumentsPage, ExportPage
from .review import FinalizeDialog, RecordDialog, choose_evidence, review_counts, review_tabs
from .settings import WorkspaceSettings
from .ui_kit import apply_theme, button, confirm, heading, label, rule, status, status_label


class LocalJob(QThread):
    def __init__(self, message, operation, on_success, parent):
        super().__init__(parent)
        self.message = message
        self.operation = operation
        self.on_success = on_success
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation()
        except Exception as error:
            self.error = error


class CloseWindow(QMainWindow):
    def __init__(self, coordinator, scope):
        super().__init__()
        self.coordinator, self.scope = coordinator, scope
        self.snapshot = None
        self.folder = None
        self.checked_packet_here = False
        self.export_location = None
        self.export_result = None
        self.job = None
        self.failed_job = None
        self.backup = None
        self.setWindowTitle("Clinic Close")
        self.resize(1280, 800)
        apply_theme(self)

        base = QWidget()
        self.setCentralWidget(base)
        shell = QHBoxLayout(base)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar = QWidget(objectName="sidebar")
        sidebar.setMaximumWidth(max(190, self.fontMetrics().horizontalAdvance("Workspace settings…") + 54))
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 24, 16, 16)
        side.setSpacing(8)
        side.addWidget(label("Clinic Close", strong=True))
        side.addSpacing(8)
        side.addWidget(rule())
        side.addSpacing(8)
        self.documents_nav = button("Documents", lambda: self.show_step(0))
        self.review_nav = button("Review exceptions", lambda: self.show_step(1))
        self.export_nav = button("Review and export", lambda: self.show_step(2))
        self.navigation = (self.documents_nav, self.review_nav, self.export_nav)
        for navigation in self.navigation:
            navigation.setCheckable(True)
            navigation.setProperty("nav", True)
            side.addWidget(navigation)
        side.addStretch()
        side.addWidget(rule())
        self.sidebar_status = label(muted=True)
        side.addWidget(self.sidebar_status)
        self.settings = button("Workspace settings…", self.open_settings)
        side.addWidget(self.settings)
        shell.addWidget(sidebar)

        canvas = QWidget(objectName="canvas")
        main = QVBoxLayout(canvas)
        main.setContentsMargins(28, 24, 28, 20)
        main.setSpacing(12)
        self.breadcrumb = label(muted=True)
        main.addWidget(self.breadcrumb)
        self.heading = heading(role="title")
        main.addWidget(self.heading)
        main.addWidget(rule())
        self.pages = QStackedWidget()
        self.documents = DocumentsPage()
        self.pages.addWidget(self.documents)
        self.pages.addWidget(QWidget())
        self.pages.addWidget(QWidget())
        main.addWidget(self.pages, 1)
        self.feedback = QWidget()
        self.feedback.setMaximumWidth(580)
        feedback = QHBoxLayout(self.feedback)
        feedback.setContentsMargins(0, 0, 0, 0)
        self.status = status_label()
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.retry = button("Retry", self.retry_failed_action, primary=True)
        self.retry.setObjectName("retryFailedAction")
        self.retry.hide()
        feedback.addWidget(self.status, 1)
        feedback.addWidget(self.retry)
        self.feedback.hide()
        main.addWidget(rule())
        self.footer = QHBoxLayout()
        self.footer.addStretch()
        self.action_bar = QWidget()
        actions = QHBoxLayout(self.action_bar)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addStretch()
        self.choose_again = button("Choose another folder…", self.choose_folder)
        self.finalize_action = button("Finalize close…", self.finalize)
        self.primary = button("", self.advance, primary=True)
        for action in (self.choose_again, self.finalize_action, self.primary):
            actions.addWidget(action)
        main.addLayout(self.footer)
        shell.addWidget(canvas, 1)

        self.show_step(0)
        try:
            self.snapshot = coordinator.workspace.latest(scope)
        except (ValueError, OSError, SQLiteError) as error:
            self.show_feedback(f"The saved close could not be opened. {error}", "error")
        else:
            if self.snapshot:
                self.show_snapshot(self.snapshot, step=0)

    def show_step(self, index):
        if index != self.pages.currentIndex() and not self.job:
            self.show_feedback("")
        self.pages.setCurrentIndex(index)
        for position, navigation in enumerate(self.navigation):
            navigation.setChecked(position == index)
        self.update_controls()
        if not self.job:
            self.primary.setFocus()

    def update_controls(self):
        index = self.pages.currentIndex()
        snapshot = self.snapshot
        names = ("Documents", "Review exceptions", "Review and export")
        self.breadcrumb.setText(f"{self.scope.clinic_id}  /  {self.scope.period}  /  {names[index]}")
        saved_title = "Resume close" if snapshot and not self.checked_packet_here and not self.folder else names[0]
        review_titles = ("Review exceptions", "Bank reconciliation", "Invoices", "Contracts")
        review_title = review_titles[self.pages.widget(1).currentIndex()] if index == 1 else names[1]
        self.heading.setText((saved_title, review_title, names[2])[index])
        if self.folder:
            action = "Run checks"
        elif snapshot:
            action = "Review exceptions" if self.checked_packet_here else "Resume close"
        else:
            action = "Choose folder…"
        self.documents.set_state(self.folder, snapshot, self.checked_packet_here)
        if index == 1:
            action = "Continue to export"
        elif index == 2:
            action = "Export draft…" if snapshot.state == DRAFT else "Export finalized close…"
            if self.failed_job:
                action = "Choose another destination…"
        self.primary.setText(action)
        self.primary.setVisible(not self.failed_job or index != 0)
        primary = not self.failed_job and (index != 1 or not self.pages.currentWidget().currentWidget().has_primary_action())
        if primary != self.primary.property("primary"):
            self.primary.setProperty("primary", primary)
            self.primary.style().unpolish(self.primary)
            self.primary.style().polish(self.primary)
        available = self.job is None
        self.documents_nav.setEnabled(available)
        self.review_nav.setEnabled(available and snapshot is not None)
        self.export_nav.setEnabled(available and snapshot is not None and index != 0)
        self.settings.setEnabled(available)
        self.pages.setEnabled(available)
        self.primary.setEnabled(available)
        self.choose_again.setVisible(index == 0 and (self.folder is not None or snapshot is not None))
        self.choose_again.setEnabled(available)
        self.finalize_action.setVisible(index == 2 and snapshot.state == DRAFT)
        self.finalize_action.setEnabled(available)
        layout = self.documents.toolbar if index == 0 else self.footer
        if layout.indexOf(self.action_bar) == -1:
            layout.addWidget(self.action_bar)
        self.action_bar.show()
        feedback_layout = self.documents.feedback if index == 0 else self.footer
        if feedback_layout.indexOf(self.feedback) == -1:
            feedback_layout.insertWidget(0, self.feedback, 1)
        self.feedback.setVisible(bool(self.status.text()))
        if snapshot:
            outstanding, acknowledged = review_counts(snapshot)
            self.sidebar_status.setText(f"{snapshot.state}\n{outstanding} outstanding\n{acknowledged} acknowledged"
                                        if outstanding or acknowledged else f"{snapshot.state}\nNo evidence exceptions")
        else:
            self.sidebar_status.setText("No saved close")

    def advance(self):
        match self.pages.currentIndex():
            case 0:
                if self.folder is not None:
                    if self.snapshot and self.snapshot.state != DRAFT and not confirm(
                        self, "Run checks for a new draft",
                        "Run checks and open a new draft from this finalized close?", "Run checks",
                    ):
                        return
                    folder = self.folder
                    self.start_job("Run checks",
                                   lambda: self.coordinator.run(folder, self.scope),
                                   self.checked_packet)
                elif self.snapshot:
                    self.start_job("Open saved close", lambda: self.coordinator.review(self.scope),
                                   self.show_snapshot)
                else:
                    self.choose_folder()
            case 1:
                self.show_step(2)
            case 2:
                self.export()

    def checked_packet(self, snapshot):
        self.folder = None
        self.checked_packet_here = True
        self.show_snapshot(snapshot, step=0)
        self.show_feedback("Checks finished. Revision saved.", "saved")

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the source folder", str(self.folder or ""))
        if folder:
            self.folder = Path(folder)
            self.show_step(0)
            self.show_feedback("Source folder selected.")

    def show_snapshot(self, snapshot, step=1):
        previous_id = self.snapshot.revision_id if self.snapshot else None
        if previous_id != snapshot.revision_id:
            self.export_location = self.export_result = None
        self.snapshot = snapshot
        self.documents.load_snapshot(snapshot)
        review = review_tabs(snapshot, self.coordinator, self.inspect, self.attach)
        review.currentChanged.connect(self.update_controls)
        for index in range(review.count()):
            review.widget(index).inspector_changed.connect(self.update_controls)
        self.export_page = ExportPage(snapshot, self.coordinator,
                                      lambda record: self.inspect(record, reviewable=False),
                                      lambda: self.open_review_section(0))
        if self.export_location:
            self.export_page.show_destination(self.export_location)
        if self.export_result:
            self.export_page.show_exports(self.export_result)
        preview = self.export_page
        previous = self.pages.widget(1)
        if hasattr(previous, "currentIndex"):
            review.setCurrentIndex(previous.currentIndex())
            review.currentWidget().select_record(previous.currentWidget().selection_key())
        for index, page in enumerate((review, preview), start=1):
            old = self.pages.widget(index)
            self.pages.removeWidget(old)
            old.deleteLater()
            self.pages.insertWidget(index, page)
        self.show_step(step)
        self.show_feedback("")

    def open_review_section(self, index):
        self.show_step(1)
        self.pages.currentWidget().setCurrentIndex(index)

    def inspect(self, record, *, reviewable=True):
        snapshot = self.snapshot
        dialog = RecordDialog(self.coordinator, snapshot, record.key, record.title, record.refs,
                              self, detail=record.review_text(), attachment=record.attachment,
                              attachment_target=record.attachment_target,
                              reviewable=reviewable)
        if dialog.exec() and dialog.operation:
            operation, *args = dialog.operation
            text = "Evidence applied. Checks rerun." if operation == "attach_evidence" else (
                "Acknowledgment saved." if args[0].action == "acknowledge" else "Review saved."
            )
            self.start_job("Save record update",
                           lambda: self.mutate(snapshot, operation, *args),
                           lambda result: self.show_review_saved(result, text))

    def attach(self, record):
        snapshot = self.snapshot
        if file := choose_evidence(self, snapshot):
            self.start_job("Apply supporting evidence",
                           lambda: self.mutate(snapshot, "attach_evidence", record.attachment_target or record.key, file),
                           lambda result: self.show_review_saved(result, "Evidence applied. Checks rerun."))

    def show_review_saved(self, snapshot, text, step=1):
        self.show_snapshot(snapshot, step=step)
        self.show_feedback(text, "saved")

    def mutate(self, snapshot, method, *args):
        if self.coordinator.review(snapshot.scope).revision_id != snapshot.revision_id:
            raise ValueError("The saved close changed. Resume it from Documents before applying this action.")
        return getattr(self.coordinator, method)(snapshot.scope, *args)

    def finalize(self):
        snapshot = self.snapshot
        dialog = FinalizeDialog(snapshot, self)
        if dialog.exec():
            reviewer = dialog.reviewer.text().strip()
            ids = tuple(issue.id for issue in snapshot.exceptions)
            self.start_job("Finalize reviewed revision",
                           lambda: self.mutate(snapshot, "finalize", reviewer, ids),
                           lambda result: self.show_review_saved(result, f"{result.state}. Revision saved.", step=2))

    def export(self):
        snapshot = self.snapshot
        destination = QFileDialog.getExistingDirectory(self, "Choose destination for workbook and PDF",
                                                       str(self.export_location or ""))
        if destination:
            self.export_location = Path(destination)
            self.export_result = None
            self.export_page.show_destination(self.export_location)

            def complete(result):
                if result.revision_id != snapshot.revision_id:
                    self.show_feedback("Export returned a different revision. Review the output before using it.", "error")
                    return
                self.export_result = result
                self.export_page.show_exports(result)
                self.show_feedback(f"{snapshot.state} export saved.", "saved")

            self.start_job("Export workbook and PDF",
                           lambda: self.coordinator.export(snapshot.scope, snapshot.revision_id,
                                                           Path(destination)),
                           complete)

    def start_job(self, message, operation, on_success):
        job = LocalJob(message, operation, on_success, self)
        self.job = job
        self.show_feedback(f"{message} in progress…")
        self.update_controls()
        job.finished.connect(self.job_finished)
        job.start()

    @Slot()
    def job_finished(self):
        job = self.job
        self.job = None
        self.update_controls()
        if job.error is not None:
            can_retry = isinstance(job.error, (OSError, OperationalError))
            retry = (job.message, job.operation, job.on_success) if can_retry else None
            self.show_feedback(f"{job.message} failed. {job.error}", "error", retry=retry)
        else:
            job.on_success(job.result)
        (self.retry if self.failed_job else self.primary).setFocus()
        job.deleteLater()

    def show_feedback(self, text, tone="", *, retry=None):
        self.failed_job = retry
        self.feedback.setVisible(bool(text))
        self.retry.setVisible(retry is not None)
        status(self.status, text, tone)
        self.update_controls()

    def retry_failed_action(self):
        if self.failed_job:
            self.start_job(*self.failed_job)

    def open_settings(self):
        dialog = WorkspaceSettings(self.coordinator, self.backup, self)
        dialog.exec()
        self.backup = dialog.backup

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)
