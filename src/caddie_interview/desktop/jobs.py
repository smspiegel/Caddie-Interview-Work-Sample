"""Run local coordinator operations outside the Qt event loop."""

from PySide6.QtCore import QThread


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
