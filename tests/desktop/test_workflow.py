from dataclasses import replace
from datetime import date
from pathlib import Path
from time import monotonic, sleep

import pytest

from caddie_interview.contracts import (
    FINALIZED_WITH_EXCEPTIONS,
    ExceptionItem,
    ExportPaths,
    RegisterRow,
    SourceRef,
)
from tests.fixtures import SCOPE, invoice, revision, source


EVIDENCE = source()
ISSUE = ExceptionItem("issue:1", "invoice:1", "invoice-total-obscured",
                      "Printed invoice total is obscured", (SourceRef(EVIDENCE.id, "page 1"),))


class FixtureCoordinator:
    def __init__(self):
        self.snapshot = revision(exceptions=(ISSUE,))
        self.workspace = self
        self.notes = {}
        self.calls = []
        self.note_error = False

    def latest(self, scope):
        return self.snapshot

    def run(self, folder, scope, *, progress=None):
        self.calls.append(("run", folder, scope))
        return self.snapshot

    def review(self, scope):
        return self.snapshot

    def finalize(self, scope, reviewer, acknowledged_ids):
        self.calls.append(("finalize", scope, reviewer, acknowledged_ids))
        self.snapshot = replace(self.snapshot, revision_id="locked", state=FINALIZED_WITH_EXCEPTIONS)
        return self.snapshot

    def export(self, scope, revision_id, destination):
        self.calls.append(("export", scope, revision_id, destination))
        return ExportPaths(destination / "close.xlsx", destination / "close.pdf", revision_id)

    def record_decision(self, scope, decision):
        self.calls.append(("decision", scope, decision))
        self.snapshot = replace(self.snapshot, revision_id="reviewed",
                                decisions=self.snapshot.decisions + (decision,))
        return self.snapshot

    def attach_evidence(self, scope, item_id, file, *, progress=None):
        self.calls.append(("attach", scope, item_id, file))
        self.snapshot = replace(self.snapshot, revision_id="updated", exceptions=())
        return self.snapshot

    def draft_note(self, scope, item_id):
        return self.notes.get((scope, item_id), "")

    def save_draft_note(self, scope, item_id, note):
        if self.note_error:
            raise OSError("Disk full")
        self.notes[scope, item_id] = note


@pytest.fixture(scope="session")
def qt():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication(["desktop-tests", "-platform", "offscreen"])


def wait_until(check):
    from PySide6.QtWidgets import QApplication

    deadline = monotonic() + 5
    while not check() and monotonic() < deadline:
        QApplication.processEvents()
        sleep(0.01)
    assert check()


def test_draft_export_uses_reviewed_revision_even_after_latest_changes(qt, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    window = CloseWindow(coordinator, SCOPE)
    window.show()

    def pick_destination(*args):
        coordinator.snapshot = replace(coordinator.snapshot, revision_id="newer")
        return str(tmp_path)

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", pick_destination)
    window.primary.click()  # Resume
    wait_until(lambda: window.primary.text() == "Review invoices")
    window.export_nav.click()
    window.primary.click()  # Export draft
    wait_until(lambda: "export saved" in window.status.text())
    assert coordinator.calls == [("export", SCOPE, "revision:1", tmp_path)]
    assert "Draft" in window.status.text()
    assert window.primary.text() == "Draft exported"
    assert not window.primary.isEnabled()
    assert window.export_page.open_folder.isVisible() and window.export_page.open_folder.isEnabled()
    window.previous.click()
    assert window.primary.isEnabled()
    window.export_nav.click()
    assert window.primary.text() == "Draft exported"
    assert not window.primary.isEnabled()
    window.close()


def test_finalize_requires_explicit_disclosure_and_exports_locked_revision(qt, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QCheckBox, QFileDialog, QPushButton

    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    window = CloseWindow(coordinator, SCOPE)
    window.show()
    window.primary.click()
    wait_until(lambda: window.primary.text() == "Review invoices")
    window.export_nav.click()

    observed = []

    def enter_reviewer():
        dialog = qt.activeModalWidget()
        checks = dialog.findChildren(QCheckBox)
        action = dialog.findChild(QPushButton, "confirmAction")
        observed.append((action.isEnabled(), checks[0].accessibleName(), coordinator.calls.copy()))
        checks[0].click()
        action.click()

    QTimer.singleShot(0, enter_reviewer)
    window.finalize_action.click()
    assert observed == [(False, "Acknowledge Printed invoice totals are obscured.", [])]
    wait_until(lambda: window.primary.text() == "Export finalized close…")
    assert coordinator.calls == [("finalize", SCOPE, "Dana", (ISSUE.id,))]
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    window.primary.click()
    wait_until(lambda: "export saved" in window.status.text())
    assert coordinator.calls[-1] == ("export", SCOPE, "locked", tmp_path)
    window.close()


def test_keyboard_folder_flow_and_scaled_text(qt, tmp_path, monkeypatch, request):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog

    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot = None
    old_font = qt.font()
    request.addfinalizer(lambda: qt.setFont(old_font))
    font = QFont(old_font)
    font.setPointSize(20)
    qt.setFont(font)
    window = CloseWindow(coordinator, SCOPE)
    window.show()
    window.activateWindow()
    window.primary.setFocus()
    wait_until(window.primary.hasFocus)
    focused = window.primary.grab().toImage()
    window.primary.clearFocus()
    unfocused = window.primary.grab().toImage()
    assert focused != unfocused
    assert focused.pixelColor(focused.width() // 2, 0) == unfocused.pixelColor(unfocused.width() // 2, 0)
    window.primary.setFocus()
    assert window.primary.font().pointSize() == 20
    assert window.primary.sizeHint().height() >= window.primary.fontMetrics().height()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    QTest.keyClick(window.primary, Qt.Key.Key_Space)
    assert window.primary.text() == "Run checks"
    coordinator.snapshot = revision(exceptions=(ISSUE,))
    QTest.keyClick(window.primary, Qt.Key.Key_Space)
    wait_until(lambda: window.primary.text() == "Review bank")
    QTest.keyClick(window.primary, Qt.Key.Key_Space)
    wait_until(lambda: window.primary.text() == "Review invoices")
    assert coordinator.calls == [("run", tmp_path, SCOPE)]
    window.close()


def test_notes_retry_without_changing_revision(qt):
    from caddie_interview.desktop.review import RecordDialog

    coordinator = FixtureCoordinator()
    window = RecordDialog(coordinator, coordinator.snapshot, ISSUE.id, ISSUE.message, ISSUE.refs)
    window.show()
    coordinator.note_error = True
    window.note.setPlainText("Request an unobscured scan")
    wait_until(lambda: window.note_status.property("tone") == "error")
    assert "Disk full" not in window.note_status.text()
    assert "Disk full" in window.note_details.value.text()
    assert not window.note_details.value.isVisible()
    assert window.note.toPlainText() == "Request an unobscured scan"
    coordinator.note_error = False
    window.retry_note.click()
    assert window.note_status.text() == "Draft note saved locally."
    window.close()
    reopened = RecordDialog(coordinator, coordinator.snapshot, ISSUE.id, ISSUE.message, ISSUE.refs)
    assert reopened.note.toPlainText() == "Request an unobscured scan"
    assert coordinator.snapshot.revision_id == "revision:1"
    assert coordinator.calls == []


def test_attachment_cancel_preserves_record_and_confirmation_applies_it(qt, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton, QTableWidget

    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    invoice_record = invoice()
    row = RegisterRow(ISSUE.subject_id, "Clearwater", "CDL-06120", invoice_record.id,
                      None, invoice_record.invoice_date, "Supplies", refs=ISSUE.refs)
    coordinator.snapshot = replace(coordinator.snapshot, register=(row,))
    file = tmp_path / "replacement.pdf"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(file), ""))
    window = CloseWindow(coordinator, SCOPE)
    window.show()
    window.primary.click()
    wait_until(lambda: window.primary.text() == "Review invoices")
    window.pages.currentWidget().setCurrentIndex(3)

    def attach():
        dialog = qt.activeModalWidget()
        action = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Attach invoice…")

        def cancel():
            confirmation = qt.activeModalWidget()
            confirmation.button(QMessageBox.StandardButton.Cancel).click()

        QTimer.singleShot(0, cancel)
        action.click()
        assert coordinator.calls == []

        def apply():
            confirmation = qt.activeModalWidget()
            next(b for b in confirmation.buttons() if b.text() == "Apply evidence").click()

        QTimer.singleShot(0, apply)
        action.click()

    grid = window.pages.currentWidget().currentWidget().findChild(QTableWidget)
    grid.setCurrentCell(0, 0)
    window.activateWindow()
    grid.setFocus()
    wait_until(grid.hasFocus)
    QTest.keyClick(grid, Qt.Key.Key_Tab)
    opener = qt.focusWidget()
    assert opener.text() == "Open finding"
    QTimer.singleShot(0, attach)
    QTest.keyClick(opener, Qt.Key.Key_Space)
    wait_until(lambda: window.snapshot.revision_id == "updated")
    assert coordinator.calls == [("attach", SCOPE, ISSUE.id, file)]
    window.close()


def test_real_coordinator_desktop_export_writes_both_from_the_saved_revision(qt, tmp_path, monkeypatch):
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtWidgets import QFileDialog
    from openpyxl import load_workbook

    from caddie_interview.coordinator import Coordinator
    from caddie_interview.desktop import CloseWindow
    from caddie_interview.workspace import Workspace

    workspace = Workspace(tmp_path / "workspace.sqlite")
    snapshot = revision(revision_id="desktop-fixture-r1", exceptions=(ISSUE,))
    workspace.save(snapshot, ())
    window = CloseWindow(Coordinator(workspace), SCOPE)
    window.show()
    window.primary.click()
    wait_until(lambda: window.primary.text() == "Review invoices")
    window.export_nav.click()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    window.primary.click()
    wait_until(lambda: window.job is None)
    assert "Draft export" in window.status.text(), window.status.text()
    artifacts = tmp_path / date.today().isoformat()
    workbook_path, = artifacts.glob("*.xlsx")
    pdf_path, = artifacts.glob("*.pdf")
    workbook = load_workbook(workbook_path, read_only=True)
    try:
        assert any(snapshot.revision_id in str(cell) for sheet in workbook
                   for row in sheet.values for cell in row)
    finally:
        workbook.close()
    pdf = QPdfDocument(window)
    assert pdf.load(str(pdf_path)) == QPdfDocument.Error.None_
    assert snapshot.revision_id in pdf.getAllText(0).text()
    assert workspace.latest(SCOPE) == snapshot
    window.close()


def test_can_open_stored_pdf_evidence_without_exporting_a_copy(qt, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtPdfWidgets import QPdfView
    from PySide6.QtWidgets import QPushButton
    from reportlab.pdfgen.canvas import Canvas

    from caddie_interview.coordinator import Coordinator
    from caddie_interview.desktop.review import RecordDialog
    from caddie_interview.workspace import Workspace

    pdf = tmp_path / "invoice.pdf"
    canvas = Canvas(str(pdf))
    canvas.drawString(50, 770, "Original invoice")
    canvas.save()
    stored = source(content=pdf.read_bytes())
    reference = SourceRef(stored.id, "page 1")
    snapshot = revision(intake_refs=(SourceRef(stored.id, stored.relative_path),))
    workspace = Workspace(tmp_path / "workspace.sqlite")
    workspace.save(snapshot, (stored,))
    pdf.unlink()

    dialog = RecordDialog(Coordinator(workspace), snapshot, "item:1", "Invoice", (reference,))
    dialog.show()
    view = next(button for button in dialog.findChildren(QPushButton)
                if button.text() == "Preview evidence")
    observed = []

    def inspect_pdf():
        preview = qt.activeModalWidget()
        observed.append(preview.findChild(QPdfView).document().pageCount())
        preview.accept()

    QTimer.singleShot(0, inspect_pdf)
    view.click()
    assert observed == [1]
    dialog.close()


def test_workspace_settings_only_restores_after_confirmation(qt, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from caddie_interview.coordinator import Coordinator
    from caddie_interview.desktop.settings import WorkspaceSettings
    from caddie_interview.workspace import Workspace

    live = tmp_path / "live.sqlite"
    backup = tmp_path / "backup.sqlite"
    restored = tmp_path / "restored.sqlite"
    workspace = Workspace(live)
    snapshot = revision()
    workspace.save(snapshot, ())
    dialog = WorkspaceSettings(Coordinator(workspace))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(backup), ""))
    dialog.create_backup()
    wait_until(lambda: dialog.job is None)
    assert str(backup) in dialog.backup_detail.text()
    assert "Last verified backup" in dialog.backup_time.text()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(backup), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(restored), ""))
    dialog.show()

    def cancel():
        modal = qt.activeModalWidget()
        modal.button(QMessageBox.StandardButton.Cancel).click()

    QTimer.singleShot(0, cancel)
    dialog.restore()
    assert not restored.exists()

    def accept():
        modal = qt.activeModalWidget()
        next(button for button in modal.buttons() if button.text() == "Restore workspace").click()

    QTimer.singleShot(0, accept)
    dialog.restore()
    wait_until(lambda: dialog.job is None)
    assert Workspace(restored).latest(SCOPE) == workspace.latest(SCOPE) == snapshot
    dialog.close()


def test_workbook_evidence_opens_at_cited_row_and_cell(qt, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QPushButton, QTableWidget
    from openpyxl import Workbook

    from caddie_interview.coordinator import Coordinator
    from caddie_interview.desktop.review import RecordDialog
    from caddie_interview.workspace import Workspace

    workbook = Workbook()
    sheet = workbook.create_sheet("General ledger")
    sheet["A188"] = "Bank transfer"
    sheet["D188"] = 4180
    file = tmp_path / "ledger.xlsx"
    workbook.save(file)
    stored = source("ledger.xlsx", "gl", file.read_bytes())
    file.unlink()
    ref = SourceRef(stored.id, "'General ledger'!$D$188")
    finding = replace(ISSUE, refs=(ref,))
    snapshot = revision(intake_refs=(SourceRef(stored.id, stored.relative_path),), exceptions=(finding,))
    workspace = Workspace(tmp_path / "workspace.sqlite")
    workspace.save(snapshot, (stored,))
    dialog = RecordDialog(Coordinator(workspace), snapshot, finding.id, "Bank transfer", (ref,))
    dialog.show()
    actions = {b.text(): b for b in dialog.findChildren(QPushButton)}
    assert "Record review…" not in actions
    assert "Save evidence copy…" in actions
    observed = []

    def inspect():
        preview = qt.activeModalWidget()
        grid = preview.findChild(QTableWidget, "workbookEvidence")
        cell = grid.currentItem()
        assert grid.viewport().rect().contains(grid.visualItemRect(cell).center())
        observed.extend((grid.verticalHeaderItem(cell.row()).text(),
                         grid.horizontalHeaderItem(cell.column()).text(), cell.text(),
                         grid.item(cell.row(), 0).text(), grid.editTriggers()))
        preview.accept()

    def inspect_after_layout():
        QTimer.singleShot(0, inspect)

    QTimer.singleShot(0, inspect_after_layout)
    actions["Preview evidence"].click()
    assert observed == ["188", "D", "4180", "Bank transfer", QTableWidget.EditTrigger.NoEditTriggers]
    dialog.close()
