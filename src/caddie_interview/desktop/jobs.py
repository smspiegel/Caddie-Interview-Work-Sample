"""Run local coordinator operations outside the Qt event loop."""

from PySide6.QtCore import QThread, Signal


class LocalJob(QThread):
    progress = Signal(str, int, int)

    def __init__(self, message, operation, on_success, parent, *, reports_progress=False):
        super().__init__(parent)
        self.message = message
        self.operation = operation
        self.on_success = on_success
        self.reports_progress = reports_progress
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation(self.progress.emit) if self.reports_progress else self.operation()
        except Exception as error:
            self.error = error
