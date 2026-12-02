"""Launch with python -m caddie_interview.desktop WORKSPACE --clinic ID --period YYYY-MM."""

import argparse
from pathlib import Path
from sqlite3 import Error as SQLiteError

from PySide6.QtWidgets import QApplication, QMessageBox

from ..contracts import Scope
from ..coordinator import Coordinator
from ..workspace import Workspace
from . import CloseWindow
from .ui_kit import apply_theme


def main():
    parser = argparse.ArgumentParser(description="Open the local clinic close.")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--clinic", required=True)
    parser.add_argument("--period", required=True)
    args = parser.parse_args()
    try:
        scope = Scope(args.clinic, args.period)
    except ValueError as error:
        parser.error(str(error))

    app = QApplication([])
    app.setApplicationName("Clinic Close")
    try:
        coordinator = Coordinator(Workspace(args.workspace))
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
