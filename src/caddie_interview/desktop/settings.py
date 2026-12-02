"""Workspace backup and restore controls."""

from datetime import datetime
from pathlib import Path
from sqlite3 import OperationalError

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from .jobs import LocalJob
from .ui_kit import (
    GAP, SPACE, Details, badge, busy_indicator, button, confirm, dialog_layout, feedback_tone, heading, label, rule, set_badge, status,
    status_label,
)


class WorkspaceSettings(QDialog):
    def __init__(self, coordinator, backup=None, parent=None):
        super().__init__(parent)
        self.coordinator, self.backup = coordinator, backup
        self.job = self.failed_job = None
        layout = dialog_layout(self, "Workspace settings", "Protect this workspace or restore a backup into a separate file.")
        path = getattr(coordinator.workspace, "path", None)
        if path:
            layout.addWidget(heading("Current workspace"))
            layout.addWidget(label(str(path), muted=True))
            layout.addWidget(rule())
        layout.addWidget(heading("Backup and restore"))
        self.backup_detail = label(strong=True)
        self.backup_time = label(muted=True)
        self.backup_state = badge()
        layout.addWidget(self.backup_detail)
        layout.addWidget(self.backup_time)
        layout.addWidget(self.backup_state, alignment=Qt.AlignmentFlag.AlignLeft)
        self.show_backup()

        self.backup_button = button("Back up workspace…", self.create_backup, primary=True)
        self.restore_button = button("Restore as new workspace…", self.restore, role="yellow")
        actions = QHBoxLayout()
        actions.setSpacing(SPACE)
        actions.addStretch()
        actions.addWidget(self.restore_button)
        actions.addWidget(self.backup_button)
        layout.addLayout(actions)
        self.feedback_box = QWidget()
        feedback_box = QVBoxLayout(self.feedback_box)
        feedback_box.setContentsMargins(0, 0, 0, 0)
        feedback_box.setSpacing(SPACE)
        feedback = QHBoxLayout()
        self.feedback = status_label()
        self.retry = button("Retry", self.retry_job, primary=True, role="red")
        self.retry.hide()
        feedback.addWidget(self.feedback, 1)
        feedback.addWidget(self.retry)
        feedback_box.addLayout(feedback)
        self.progress = busy_indicator()
        feedback_box.addWidget(self.progress)
        self.details = Details()
        feedback_box.addWidget(self.details)
        self.feedback_box.hide()
        layout.addWidget(self.feedback_box)
        self.restored_path = label(muted=True)
        self.restored_path.hide()
        layout.addWidget(self.restored_path)
        layout.addWidget(rule())
        self.close_button = button("Close", self.accept)
        layout.addWidget(self.close_button, alignment=Qt.AlignmentFlag.AlignRight)
        width = min(620, parent.width() - 2 * GAP) if parent else 620
        self.resize(width, layout.totalHeightForWidth(width))

    def show_backup(self):
        if self.backup:
            path, timestamp = self.backup
            self.backup_detail.setText(str(path))
            self.backup_time.setText(f"Last verified backup: {timestamp:%Y-%m-%d %H:%M %Z}")
            set_badge(self.backup_state, "Verified", "saved")
        else:
            self.backup_detail.setText("No backup verified in this session.")
            self.backup_time.clear()
            set_badge(self.backup_state, "")
        self.backup_time.setVisible(bool(self.backup))

    def create_backup(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save verified backup",
                                              str(self.backup[0]) if self.backup else "")
        if not name:
            return
        path = Path(name)

        def verified(_):
            self.backup = (path, datetime.now().astimezone())
            self.show_backup()
            status(self.feedback, "Backup verified.", "saved")

        self.start_job("Back up workspace", lambda: self.coordinator.backup(path), verified)

    def restore(self):
        backup, _ = QFileDialog.getOpenFileName(self, "Choose workspace backup",
                                               str(self.backup[0]) if self.backup else "")
        if not backup:
            return
        destination, _ = QFileDialog.getSaveFileName(self, "Restore to a new workspace file")
        if not destination or not confirm(
            self, "Restore as new workspace",
            "Restore a separate workspace from this backup? Edits after the backup will be absent from the restored copy.",
            "Restore workspace",
        ):
            return

        def restored(_):
            status(self.feedback, "Workspace restored and verified.", "saved")
            self.restored_path.setText(destination)
            self.restored_path.show()

        self.start_job("Restore workspace", lambda: self.coordinator.restore(Path(backup), Path(destination)), restored)

    def start_job(self, message, operation, on_success):
        self.failed_job = None
        self.retry.hide()
        self.details.set_detail("")
        self.restored_path.hide()
        self.job = LocalJob(message, operation, on_success, self)
        for control in (self.backup_button, self.restore_button, self.close_button):
            control.setEnabled(False)
        self.feedback_box.show()
        self.progress.show()
        status(self.feedback, f"{message} in progress…", "working")
        feedback_tone(self.feedback_box, "working")
        self.job.finished.connect(self.finish_job)
        self.job.start()

    @Slot()
    def finish_job(self):
        job, self.job = self.job, None
        self.progress.hide()
        for control in (self.backup_button, self.restore_button, self.close_button):
            control.setEnabled(True)
        if job.error is None:
            job.on_success(job.result)
            self.close_button.setFocus()
        else:
            status(self.feedback, f"{job.message} failed. Check the selected files or destination.", "error")
            feedback_tone(self.feedback_box, "error")
            self.details.set_detail(str(job.error))
            if isinstance(job.error, (OSError, OperationalError)):
                self.failed_job = (job.message, job.operation, job.on_success)
                self.retry.show()
                self.retry.setFocus()
        job.wait()
        job.setParent(None)

    def retry_job(self):
        if self.failed_job:
            self.start_job(*self.failed_job)

    def done(self, result):
        if not self.job:
            super().done(result)
