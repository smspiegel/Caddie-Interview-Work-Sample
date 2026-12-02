from dataclasses import replace

from PySide6.QtWidgets import QLabel, QPushButton, QTableWidget

from caddie_interview.contracts import BankResult, IntakeResult, RegisterRow, SourceRef
from caddie_interview.coordinator import Coordinator
from caddie_interview.workspace import Workspace
from tests.desktop.test_workflow import qt  # noqa: F401
from tests.fixtures import SCOPE, gl_line, invoice, revision, source


def test_checked_draft_retains_extracted_invoice_lines(tmp_path):
    original = invoice()
    workspace = Workspace(tmp_path / "close.sqlite")
    snapshot = Coordinator(workspace)._check(IntakeResult(SCOPE, invoices=(original,)), None, ())

    reopened = workspace.latest(SCOPE)
    assert reopened.revision_id == snapshot.revision_id
    assert reopened.invoices == (original,)


def test_comparison_shows_invoice_items_and_only_linked_postings(qt, monkeypatch):
    from caddie_interview.desktop.invoice_evidence import InvoiceEvidence
    from caddie_interview.desktop import review

    invoice_doc = source()
    ledger_doc = source("ledger.xlsx", "gl", b"ledger fixture")
    original = invoice()
    posting = gl_line()
    row = RegisterRow("purchase:1", original.vendor, original.invoice_number, original.id,
                      posting.posting_date, original.invoice_date, "Supplies", gl_row_ids=(posting.id,))
    snapshot = revision(register=(row,), invoices=(original,),
                        reconciliation=BankResult(gl_lines=(posting, replace(posting, id="unrelated"))),
                        intake_refs=(SourceRef(invoice_doc.id, invoice_doc.relative_path),
                                     SourceRef(ledger_doc.id, ledger_doc.relative_path)))
    opened = []
    monkeypatch.setattr(review, "evidence_bytes", lambda workspace, ref: b"stored evidence")
    monkeypatch.setattr(review, "show_evidence_dialog", lambda parent, content, ref, path: opened.append((ref, path)))

    dialog = InvoiceEvidence(Coordinator(object()), snapshot, row)
    items = dialog.findChild(QTableWidget, "invoiceEvidenceLines")
    ledger = dialog.findChild(QTableWidget, "invoiceEvidenceLedger")
    assert [items.item(0, i).text() for i in range(items.columnCount())] == [
        "Supplies", "1", "$12.345", "$12.35",
    ]
    assert ledger.rowCount() == 1
    assert "JE-1" in [ledger.item(0, i).text() for i in range(ledger.columnCount())]
    assert any("invoice as a whole" in notice.text() for notice in dialog.findChildren(QLabel))

    for name in ("Open invoice source", "Open ledger source"):
        next(button for button in dialog.findChildren(QPushButton) if button.text() == name).click()
    assert opened == [(original.lines[0].source, invoice_doc.relative_path), (posting.source, ledger_doc.relative_path)]
    dialog.close()


def test_legacy_revisions_open_before_invoice_items_were_saved(tmp_path):
    import json
    import sqlite3

    database = tmp_path / "close.sqlite"
    workspace = Workspace(database)
    original = revision()
    workspace.save(original, ())
    with sqlite3.connect(database) as connection:
        text, = connection.execute("SELECT snapshot_json FROM revisions").fetchone()
        payload = json.loads(text)
        del payload["snapshot"]["invoices"]
        connection.execute("UPDATE revisions SET snapshot_json = ?", (json.dumps(payload),))

    assert workspace.latest(SCOPE) == original
