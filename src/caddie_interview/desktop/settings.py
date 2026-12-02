"""Workspace backup and restore controls."""

from datetime import datetime
from pathlib import Path
from sqlite3 import Error as SQLiteError

from PySide6.QtWidgets import QDialog, QFileDialog, QVBoxLayout

from .ui_kit import apply_theme, button, confirm, heading, label, status


class WorkspaceSettings(QDialog):
    def __init__(self, coordinator, backup=None, parent=None):
        super().__init__(parent)
        apply_theme(self)
        self.coordinator, self.backup = coordinator, backup
        self.setWindowTitle("Workspace settings")
        layout = QVBoxLayout(self)
        layout.addWidget(heading("Backup and restore"))
        path = getattr(coordinator.workspace, "path", None)
        if path:
            layout.addWidget(label(f"Workspace\n{path}"))
        self.backup_detail = label()
        layout.addWidget(self.backup_detail)
        self.show_backup()
        layout.addWidget(button("Back up workspace…", self.create_backup, primary=True))
        layout.addWidget(button("Restore as new workspace…", self.restore))
        self.feedback = label()
        layout.addWidget(self.feedback)
        layout.addWidget(button("Close", self.accept))
        self.resize(460, 260)

    def show_backup(self):
        if self.backup:
            path, timestamp = self.backup
            self.backup_detail.setText(f"Last verified backup\n{path}\n{timestamp:%Y-%m-%d %H:%M %Z}")
        else:
            self.backup_detail.setText("No backup verified in this session.")

    def create_backup(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save verified backup",
                                              str(self.backup[0]) if self.backup else "")
        if not name:
            return
        try:
            self.coordinator.backup(Path(name))
        except (ValueError, OSError, SQLiteError) as error:
            status(self.feedback, f"Backup failed. {error}", "error")
        else:
            self.backup = (Path(name), datetime.now().astimezone())
            self.show_backup()
            status(self.feedback, "")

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
        try:
            self.coordinator.restore(Path(backup), Path(destination))
        except (ValueError, OSError, SQLiteError) as error:
            status(self.feedback, f"Restore failed. {error}", "error")
        else:
            status(self.feedback, f"Verified workspace restored to {destination}", "saved")
