"""Qt Widgets entry point for an offline month-end close."""

from pathlib import Path
from sqlite3 import Error as SQLiteError, OperationalError

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QBoxLayout,
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..contracts import DRAFT
from .jobs import LocalJob
from .pages import DocumentsPage, ExportPage
from .review import (
    DEMO_REVIEWER, FinalizeDialog, RecordDialog, ReviewSection, acknowledged_ids, choose_evidence, review_counts, review_tabs,
)
from .settings import WorkspaceSettings
from .ui_kit import (
    GAP, INSET, SPACE, TIGHT, Details, WorkflowStep, apply_theme, busy_indicator, button, confirm, feedback_tone,
    heading, icon, label, refresh_style, rule, scrolled, status, status_label,
)


REVIEW_PATH = (
    ("Bank reconciliation", "Check statement coverage and compare extracted transactions with the source.",
     "Review invoices", "Back to documents"),
    ("Invoices", "Check missing or unreadable invoices and compare source amounts with the ledger.",
     "Review contracts", "Back to bank"),
    ("Contracts", "Compare billed amounts with approved rates and check the evidence for changes.",
     "Review findings", "Back to invoices"),
    ("Review findings", "Open each finding that needs attention. Attach evidence or record an acknowledgment.",
     "Continue to export", "Back to contracts"),
)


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
        self.opened_stops = set()
        self.skipped_records = set()
        self.setWindowTitle("Clinic Close")
        self.resize(1280, 800)
        apply_theme(self)

        base = QWidget()
        self.setCentralWidget(base)
        self.shell = QBoxLayout(QBoxLayout.Direction.LeftToRight, base)
        shell = self.shell
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar = QWidget(objectName="sidebar")
        self.sidebar = sidebar
        self.rail_width = max(210, self.fontMetrics().horizontalAdvance("Review exceptions") + 100)
        side = QVBoxLayout(sidebar)
        self.side = side
        side.setContentsMargins(GAP, INSET, GAP, GAP)
        side.setSpacing(SPACE)
        self.brand = heading("Clinic Close")
        side.addWidget(self.brand)
        self.brand_rule = rule()
        side.addWidget(self.brand_rule)
        self.nav_group = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.nav_group.setSpacing(0)
        side.addLayout(self.nav_group)
        self.documents_nav = WorkflowStep("Documents", lambda: self.show_step(0))
        review_stops = tuple(WorkflowStep(name, lambda _checked=False, index=index: self.open_review_section(index))
                             for index, name in enumerate(("Bank", "Invoices", "Contracts", "Findings")))
        self.export_nav = WorkflowStep("Export", lambda: self.show_step(2))
        self.navigation = (self.documents_nav, *review_stops, self.export_nav)
        for stop in self.navigation:
            self.nav_group.addWidget(stop, 1)
        side.addStretch()
        shell.addWidget(sidebar)

        canvas = QWidget(objectName="canvas")
        main = QVBoxLayout(canvas)
        self.main = main
        main.setContentsMargins(INSET, GAP, INSET, GAP)
        main.setSpacing(GAP)
        self.breadcrumb = label(muted=True)
        top = QHBoxLayout()
        top.addWidget(self.breadcrumb, 1)
        self.settings = button("Workspace settings…", self.open_settings)
        top.addWidget(self.settings)
        person = QHBoxLayout()
        person.setSpacing(SPACE)
        avatar = label()
        avatar.setObjectName("profileAvatar")
        avatar.setFixedSize(28, 28)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setPixmap(icon("user-round").pixmap(16, 16))
        person.addWidget(avatar)
        person.addWidget(label(DEMO_REVIEWER, strong=True))
        top.addSpacing(SPACE)
        top.addLayout(person)
        main.addLayout(top)
        stage = QWidget(objectName="stageHeader")
        # Its children reflow after the shell crosses the compact breakpoint.
        stage.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stage_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, stage)
        self.stage_layout.setContentsMargins(0, 0, 0, 0)
        self.stage_layout.setSpacing(SPACE)
        stage_copy = QVBoxLayout()
        stage_copy.setSpacing(SPACE)
        self.heading = heading(role="title")
        stage_copy.addWidget(self.heading)
        self.step_guidance = label(muted=True)
        stage_copy.addWidget(self.step_guidance)
        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.documents = DocumentsPage()
        stage_copy.addWidget(self.documents.summary)
        self.stage_layout.addLayout(stage_copy, 1)
        main.addWidget(stage)
        self.pages.addWidget(scrolled(self.documents))
        self.pages.addWidget(QWidget())
        self.pages.addWidget(QWidget())
        self.feedback = QWidget()
        self.feedback.setMaximumWidth(580)
        feedback = QVBoxLayout(self.feedback)
        feedback.setContentsMargins(0, 0, 0, 0)
        feedback.setSpacing(TIGHT)
        feedback_row = QHBoxLayout()
        self.status = status_label()
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.retry = button("Retry", self.retry_failed_action, primary=True, role="red")
        self.retry.setObjectName("retryFailedAction")
        self.retry.hide()
        feedback_row.addWidget(self.status, 1)
        feedback_row.addWidget(self.retry)
        feedback.addLayout(feedback_row)
        self.progress = busy_indicator()
        feedback.addWidget(self.progress)
        self.feedback_details = Details()
        feedback.addWidget(self.feedback_details)
        self.feedback.hide()
        main.addWidget(self.feedback)
        main.addWidget(self.pages, 1)
        self.action_bar = QWidget()
        actions = QHBoxLayout(self.action_bar)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(SPACE)
        actions.addStretch()
        self.previous = button("", self.go_back, icon_name="arrow-left")
        self.choose_again = button("Choose another folder…", self.choose_folder)
        self.finalize_action = button("Finalize close…", self.finalize, role="green")
        self.primary = button("", self.advance, primary=True)
        for action in (self.previous, self.choose_again, self.finalize_action, self.primary):
            actions.addWidget(action)
        self.stage_layout.addWidget(self.action_bar, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        shell.addWidget(canvas, 1)

        self.compact = None
        self.reflow()
        self.show_step(0)
        try:
            self.snapshot = coordinator.workspace.latest(scope)
        except (ValueError, OSError, SQLiteError) as error:
            self.show_feedback("The saved close could not be opened.", "error", detail=str(error))
        else:
            if self.snapshot:
                self.show_snapshot(self.snapshot, step=0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "compact"):
            self.reflow()
            self.reflow_stage()

    def reflow(self):
        compact = self.width() < max(975, self.fontMetrics().horizontalAdvance("M") * 72)
        if compact == self.compact:
            return
        self.compact = compact
        self.shell.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        self.nav_group.setDirection(QBoxLayout.Direction.LeftToRight if compact else QBoxLayout.Direction.TopToBottom)
        for stop in self.navigation:
            stop.set_compact(compact)
        self.side.setContentsMargins(GAP, SPACE if compact else INSET, GAP, SPACE if compact else GAP)
        self.sidebar.setMinimumWidth(0 if compact else self.rail_width)
        self.sidebar.setMaximumWidth(16777215 if compact else self.rail_width)
        self.sidebar.setProperty("compact", compact)
        self.sidebar.style().unpolish(self.sidebar)
        self.sidebar.style().polish(self.sidebar)
        for item in (self.brand, self.brand_rule):
            item.setVisible(not compact)
        self.settings.setText("Workspace…" if compact else "Workspace settings…")
        margin = GAP if compact else INSET
        self.main.setContentsMargins(margin, SPACE if compact else GAP, margin, GAP)
        self.reflow_stage()
        if hasattr(self, "export_page"):
            self.export_page.set_compact(compact)

    def reflow_stage(self):
        em = self.fontMetrics().horizontalAdvance("M")
        room = self.width() - 2 * GAP
        stack = self.compact and (
            self.pages.currentIndex() == 0 or room < self.action_bar.sizeHint().width() + em * 22
        )
        self.stage_layout.setDirection(QBoxLayout.Direction.TopToBottom if stack
                                       else QBoxLayout.Direction.LeftToRight)

    def show_step(self, index):
        if index != self.pages.currentIndex() and not self.job:
            self.show_feedback("")
        self.pages.setCurrentIndex(index)
        self.update_controls()
        if not self.job:
            self.primary.setFocus()

    def update_controls(self):
        index = self.pages.currentIndex()
        snapshot = self.snapshot
        names = ("Documents", "Review", "Review and export")
        self.breadcrumb.setText(f"{self.scope.clinic_id}  /  {self.scope.period}  /  {names[index]}")
        title = names[index]
        stop_index = 0
        guidance = ""
        back = ""
        export_saved = index == 2 and self.export_result is not None
        if index == 0:
            if self.folder:
                action = "Run checks"
                guidance = "Run checks to find gaps in the selected source files."
            elif snapshot:
                action = "Review bank"
            else:
                action = "Choose folder…"
        elif index == 1:
            section = self.pages.currentWidget().currentIndex()
            title, guidance, action, back = REVIEW_PATH[section]
            stop_index = section + 1
            if section == ReviewSection.FINDINGS:
                outstanding, acknowledged = review_counts(snapshot)
                if outstanding:
                    acknowledged_findings = acknowledged_ids(snapshot)
                    skipped = sum(issue.id in self.skipped_records and issue.id not in acknowledged_findings
                                  for issue in snapshot.exceptions)
                    open_count = f"{outstanding} open" + (f", including {skipped} skipped" if skipped else "")
                    reviewed_count = f" {acknowledged} acknowledged." if acknowledged else ""
                    guidance = f"{open_count}.{reviewed_count} {guidance}"
                else:
                    guidance = f"{acknowledged} acknowledged. The export will disclose evidence gaps." if acknowledged else (
                        "No open findings. Continue to check the report preview."
                    )
        else:
            stop_index = len(self.navigation) - 1
            back = "Back to findings"
            guidance = "Check the report preview, then save the workbook and PDF."
            action = "Export draft…" if snapshot.state == DRAFT else "Export finalized close…"
            if export_saved:
                action = "Draft exported" if snapshot.state == DRAFT else "Final files exported"
                guidance = "The workbook and PDF are saved. Open the output folder to view them."
            if self.failed_job:
                action = "Choose another destination…"
        self.documents.set_state(self.folder, snapshot, self.checked_packet_here)
        self.documents.summary.setVisible(index == 0)
        self.heading.setText(title)
        self.step_guidance.setText(guidance)
        self.step_guidance.setVisible(bool(guidance))
        self.previous.setText(back)
        self.previous.setVisible(bool(back))
        self.primary.setText(action)
        self.primary.setVisible(not self.failed_job or index != 0)
        primary = not self.failed_job and (index != 1 or not self.pages.currentWidget().currentWidget().has_primary_action())
        role = "green" if (snapshot or self.folder) and not self.failed_job else "blue"
        if primary != self.primary.property("primary") or role != self.primary.property("actionRole"):
            self.primary.setProperty("actionRole", role)
            self.primary.setProperty("primary", primary)
            refresh_style(self.primary)
        available = self.job is None
        self.opened_stops.add(stop_index)
        for position, stop in enumerate(self.navigation):
            opened = position in self.opened_stops
            before = opened and position - 1 in self.opened_stops if position else None
            after = opened and position + 1 in self.opened_stops if position < len(self.navigation) - 1 else None
            stop.show_status(position == stop_index, opened, before, after)
            stop.setEnabled(available and (position == 0 or snapshot is not None)
                            and (stop is not self.export_nav or index != 0 or opened))
        self.settings.setEnabled(available)
        self.pages.setEnabled(available)
        self.primary.setEnabled(available and not export_saved)
        self.previous.setEnabled(available)
        self.choose_again.setVisible(index == 0 and (self.folder is not None or snapshot is not None))
        self.choose_again.setEnabled(available)
        self.finalize_action.setVisible(index == 2 and snapshot.state == DRAFT)
        self.finalize_action.setEnabled(available)
        self.feedback.setVisible(bool(self.status.text()))
        self.reflow_stage()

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
                                   lambda progress: self.coordinator.run(folder, self.scope, progress=progress),
                                   self.checked_packet, reports_progress=True)
                elif self.snapshot and self.checked_packet_here:
                    self.open_review_section(ReviewSection.BANK)
                elif self.snapshot:
                    self.start_job("Open saved close", lambda: self.coordinator.review(self.scope),
                                   self.open_bank_from_saved)
                else:
                    self.choose_folder()
            case 1:
                section = self.pages.currentWidget().currentIndex()
                if section == ReviewSection.FINDINGS:
                    self.show_step(2)
                else:
                    self.open_review_section(section + 1)
            case 2:
                self.export()

    def go_back(self):
        if self.pages.currentIndex() == 2:
            self.open_review_section(ReviewSection.FINDINGS)
        elif self.pages.currentIndex() == 1:
            section = self.pages.currentWidget().currentIndex()
            if section == ReviewSection.BANK:
                self.show_step(0)
            else:
                self.open_review_section(section - 1)

    def checked_packet(self, snapshot):
        self.folder = None
        self.checked_packet_here = True
        self.show_snapshot(snapshot, step=0)

    def open_bank_from_saved(self, snapshot):
        self.show_snapshot(snapshot, step=0)
        self.open_review_section(ReviewSection.BANK)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the source folder", str(self.folder or ""))
        if folder:
            self.folder = Path(folder)
            self.show_step(0)
            self.show_feedback("")

    def show_snapshot(self, snapshot, step=1):
        previous_id = self.snapshot.revision_id if self.snapshot else None
        if previous_id != snapshot.revision_id:
            self.export_location = self.export_result = None
        self.snapshot = snapshot
        self.documents.load_snapshot(snapshot)
        review = review_tabs(snapshot, self.coordinator, self.inspect, self.attach,
                             self.skipped_records, self.mark_skipped)
        review.currentChanged.connect(self.update_controls)
        for index in range(review.count()):
            review.widget(index).inspector_changed.connect(self.update_controls)
        self.export_page = ExportPage(snapshot, self.coordinator,
                                      lambda record: self.inspect(record, reviewable=False),
                                      lambda: self.open_review_section(ReviewSection.FINDINGS))
        self.export_page.set_compact(self.compact)
        if self.export_location:
            self.export_page.show_destination(self.export_location)
        if self.export_result:
            self.export_page.show_exports(self.export_result)
        preview = self.export_page
        previous = self.pages.widget(1)
        if hasattr(previous, "currentIndex"):
            review.setCurrentIndex(previous.currentIndex())
            old_page = previous.currentWidget()
            new_page = review.currentWidget()
            new_page.compact_record = old_page.compact_record
            new_page.select_record(old_page.selection_key())
        for index, page in enumerate((review, preview), start=1):
            old = self.pages.widget(index)
            self.pages.removeWidget(old)
            old.deleteLater()
            self.pages.insertWidget(index, page)
        self.show_step(step)
        self.show_feedback("")

    def open_review_section(self, index, key=None):
        self.pages.widget(1).setCurrentIndex(index)
        self.show_step(1)
        if key is not None:
            self.pages.currentWidget().currentWidget().select_record(key, reveal=True)

    def mark_skipped(self, key):
        self.skipped_records.add(key)
        tabs = self.pages.widget(1)
        for position in range(tabs.count()):
            page = tabs.widget(position)
            for index, record in enumerate(page.records):
                if record.key == key:
                    page.refresh_status(index)
        self.update_controls()

    def inspect(self, record, *, reviewable=True):
        snapshot = self.snapshot
        dialog = RecordDialog(self.coordinator, snapshot, record.key, record.title, record.refs,
                              self, detail=record.detail, attachment=record.attachment,
                              attachment_target=record.attachment_target,
                              reviewable=reviewable, facts=record.facts, issues=record.issues, details=record.details,
                              mark_skipped=self.mark_skipped if reviewable else None)
        if dialog.exec() and dialog.operation:
            operation, *args = dialog.operation
            if operation == "attach_evidence":
                self.apply_evidence(snapshot, *args)
            else:
                text = "Acknowledgment saved." if args[0].action == "acknowledge" else "Review saved."
                self.start_job("Save record update",
                               lambda: self.mutate(snapshot, operation, *args),
                               lambda result: self.show_review_saved(result, text))

    def attach(self, record):
        snapshot = self.snapshot
        if file := choose_evidence(self, snapshot):
            self.apply_evidence(snapshot, record.attachment_target or record.key, file)

    def apply_evidence(self, snapshot, target, file):
        self.start_job("Apply supporting evidence",
                       lambda progress: self.mutate(snapshot, "attach_evidence", target, file, progress=progress),
                       lambda result: self.show_review_saved(result, "Evidence applied. Checks rerun."),
                       reports_progress=True)

    def save_acknowledgement(self, snapshot, decision):
        self.start_job("Save acknowledgment",
                       lambda: self.mutate(snapshot, "record_decision", decision),
                       lambda result: self.show_review_saved(result, "Acknowledgment saved."))

    def show_review_saved(self, snapshot, text, step=1):
        self.show_snapshot(snapshot, step=step)
        self.show_feedback(text, "saved")

    def mutate(self, snapshot, method, *args, **kwargs):
        if self.coordinator.review(snapshot.scope).revision_id != snapshot.revision_id:
            raise ValueError("The saved close changed. Resume it from Documents before applying this action.")
        return getattr(self.coordinator, method)(snapshot.scope, *args, **kwargs)

    def finalize(self):
        snapshot = self.snapshot
        dialog = FinalizeDialog(snapshot, self)
        if dialog.exec():
            reviewer = dialog.reviewer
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

    def start_job(self, message, operation, on_success, reports_progress=False):
        job = LocalJob(message, operation, on_success, self, reports_progress=reports_progress)
        self.job = job
        self.show_feedback(f"{message} in progress…", "working")
        job.progress.connect(self.show_job_progress)
        job.finished.connect(self.job_finished)
        job.start()

    @Slot(str, int, int)
    def show_job_progress(self, message, completed, total):
        if self.sender() is not self.job:
            return
        self.progress.setRange(0, total)
        if total:
            self.progress.setValue(completed)
        text = f"{completed} of {total} documents checked · {message}" if total else message
        # Progress updates can arrive quickly. Reserve announcements for job start, result, and errors.
        self.status.show_activity(text)
        self.progress.setAccessibleName(text)

    @Slot()
    def job_finished(self):
        job = self.job
        self.job = None
        self.update_controls()
        if job.error is not None:
            can_retry = isinstance(job.error, (OSError, OperationalError))
            retry = (job.message, job.operation, job.on_success, job.reports_progress) if can_retry else None
            guidance = "Try again or choose another source folder." if job.message == "Run checks" else (
                "Try again or choose another export folder." if job.message == "Export workbook and PDF" else
                "Try again when the workspace and source files are available."
            )
            self.show_feedback(f"{job.message} failed. {guidance if retry else 'See Details for the reason.'}",
                               "error", retry=retry, detail=str(job.error))
        else:
            job.on_success(job.result)
        if self.pages.currentIndex() == 2 and self.export_result is not None:
            self.export_page.open_folder.setFocus()
        else:
            (self.retry if self.failed_job else self.primary).setFocus()
        job.deleteLater()

    def show_feedback(self, text, tone="", *, retry=None, detail=""):
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName(text if tone == "working" else "Working")
        self.progress.setVisible(tone == "working")
        self.failed_job = retry
        self.feedback.setVisible(bool(text))
        self.retry.setVisible(retry is not None)
        self.feedback_details.set_detail(detail)
        feedback_tone(self.feedback, tone)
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
