"""Launch Clinic Close from a desktop shortcut or the command line."""

import argparse
import os
from pathlib import Path
from sqlite3 import Error as SQLiteError
from subprocess import PIPE, SubprocessError, run
import sys
from tempfile import TemporaryDirectory
from zipfile import is_zipfile

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QDateEdit, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox

from ..contracts import Scope
from ..coordinator import Coordinator
from ..workspace import Workspace
from . import CloseWindow
from .ui_kit import SPACE, apply_theme, button, dialog_layout, label


def configure_bundled_tools():
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle is None:
        return None
    runtime = Path(sys.executable).parent.parent / "Resources" if sys.platform == "darwin" else Path(bundle)
    tools = runtime / "ocr"
    os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")
    os.environ["TESSDATA_PREFIX"] = str(tools / "tessdata")
    if sys.platform.startswith("linux"):
        previous = os.environ.get("LD_LIBRARY_PATH")
        os.environ["LD_LIBRARY_PATH"] = f"{tools}{os.pathsep}{previous}" if previous else str(tools)
    return tools


def smoke_test(tools):
    for name, option in (("pdftotext", "-v"), ("pdftoppm", "-v"), ("tesseract", "--list-langs")):
        binary = name + (".exe" if os.name == "nt" else "")
        program = str(tools / binary) if tools is not None else binary
        result = run([program, option], stdout=PIPE, stderr=PIPE, check=True, timeout=20)
        if name == "tesseract" and b"eng" not in result.stdout.splitlines():
            raise RuntimeError("Tesseract could not find the English language data.")


def smoke_packet(packet):
    with TemporaryDirectory(prefix="clinic-close-smoke-") as directory:
        root = Path(directory)
        coordinator = Coordinator(Workspace(root / "close.sqlite"))
        scope = Scope("lakeshore", "2026-09")
        snapshot = coordinator.run(packet, scope)
        if not snapshot.invoices or not any(statement.rows for statement in snapshot.reconciliation.statements):
            raise RuntimeError("The September smoke packet did not produce invoices and statement transactions.")
        result = coordinator.export(scope, snapshot.revision_id, root / "reports")
        with result.pdf.open("rb") as pdf:
            if pdf.read(5) != b"%PDF-" or not is_zipfile(result.workbook):
                raise RuntimeError("The smoke run did not produce a readable PDF and workbook.")


class LaunchDialog(QDialog):
    def __init__(self):
        super().__init__()
        layout = dialog_layout(self, "Open a clinic close")
        self.path = None
        self.clinic = QLineEdit("lakeshore")
        self.period = QDateEdit(QDate.currentDate())
        self.period.setDisplayFormat("yyyy-MM")
        self.period.setAccessibleName("Close month")
        self.period.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.previous_month = button("", lambda: self.move_month(-1), icon_name="chevron-left")
        self.next_month = button("", lambda: self.move_month(1), icon_name="chevron-right")
        for control, name in ((self.previous_month, "Previous month"), (self.next_month, "Next month")):
            control.setAccessibleName(name)
            control.setToolTip(name)
        month_row = QHBoxLayout()
        month_row.setSpacing(SPACE)
        month_row.addWidget(self.period)
        month_row.addWidget(self.previous_month)
        month_row.addWidget(self.next_month)
        month_row.addStretch()
        form = QFormLayout()
        form.addRow("Clinic ID", self.clinic)
        form.addRow("Close month", month_row)
        layout.addLayout(form)

        layout.addWidget(label("Workspace", strong=True))
        self.location = label("Choose an existing workspace or create a new one.", muted=True)
        layout.addWidget(self.location)
        choices = QHBoxLayout()
        choices.addWidget(button("Choose workspace…", self.choose_workspace, icon_name="folder-open"))
        choices.addWidget(button("New workspace…", self.new_workspace))
        choices.addStretch()
        layout.addLayout(choices)

        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject))
        self.open_close = button("Open close", self.accept, primary=True, role="green")
        actions.addWidget(self.open_close)
        layout.addLayout(actions)
        self.clinic.textChanged.connect(self.update_action)
        self.update_action()
        self.resize(540, self.sizeHint().height())

    def move_month(self, offset):
        date = self.period.date()
        self.period.setDate(QDate(date.year(), date.month(), 1).addMonths(offset))

    def update_action(self):
        self.open_close.setEnabled(self.path is not None and bool(self.clinic.text().strip()))

    def set_path(self, filename):
        if filename:
            self.path = Path(filename)
            self.location.setText(filename)
            self.update_action()

    def choose_workspace(self):
        name, _ = QFileDialog.getOpenFileName(self, "Choose a workspace", "", "SQLite workspace (*.sqlite *.db)")
        self.set_path(name)

    def new_workspace(self):
        name, _ = QFileDialog.getSaveFileName(
            self, "Create a workspace", "clinic-close.sqlite", "SQLite workspace (*.sqlite)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            return
        path = Path(name)
        if not path.suffix:
            path = path.with_suffix(".sqlite")
        if path.exists():
            self.path = None
            self.update_action()
            self.location.setText("A workspace already exists there. Choose it as an existing workspace or use another name.")
            return
        self.set_path(str(path))


def main():
    parser = argparse.ArgumentParser(description="Open the local clinic close.")
    parser.add_argument("workspace", type=Path, nargs="?")
    parser.add_argument("--clinic")
    parser.add_argument("--period")
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--smoke-packet", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.smoke_packet is not None and not args.smoke_test:
        parser.error("--smoke-packet requires --smoke-test")
    workspace = args.workspace
    if workspace is not None or args.clinic is not None or args.period is not None:
        if workspace is None or args.clinic is None or args.period is None:
            parser.error("workspace, --clinic, and --period must be provided together")
        try:
            scope = Scope(args.clinic, args.period)
        except ValueError as error:
            parser.error(str(error))

    tools = configure_bundled_tools()
    app = QApplication([])
    app.setApplicationName("Clinic Close")
    if args.smoke_test:
        try:
            smoke_test(tools)
            if args.smoke_packet is not None:
                smoke_packet(args.smoke_packet)
        except (OSError, SubprocessError, RuntimeError, ValueError, SQLiteError) as error:
            if sys.stderr is not None:
                print(error, file=sys.stderr)
            return 1
        return 0
    if workspace is None:
        launch = LaunchDialog()
        if not launch.exec():
            return 0
        workspace = launch.path
        scope = Scope(launch.clinic.text().strip(), launch.period.date().toString("yyyy-MM"))

    try:
        coordinator = Coordinator(Workspace(workspace))
    except (ValueError, OSError, SQLiteError) as error:
        dialog = QMessageBox()
        apply_theme(dialog)
        dialog.setWindowTitle("Workspace could not be opened")
        dialog.setText("Check that the workspace file is available and try again.")
        dialog.setDetailedText(str(error))
        dialog.exec()
        return 1
    window = CloseWindow(coordinator, scope)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
