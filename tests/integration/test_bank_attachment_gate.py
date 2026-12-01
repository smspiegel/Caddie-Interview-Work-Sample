"""Verify bank attachments with parsed PDFs and persisted revisions."""

from calendar import monthrange
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from shutil import copy2
import sys
from types import ModuleType

import pytest
from reportlab.pdfgen.canvas import Canvas

from caddie_interview.contracts import BankResult, SpendResult
from caddie_interview.coordinator import Coordinator
from tests.fixtures import SCOPE

PACKET = Path(__file__).resolve().parents[2] / "September_2026_Lakeshore"
OPERATING = Path("bank_statements") / "Kestrel_Operating_100-4471-882_Sep2026.pdf"


def _statement_pdf(directory, *, pages=(1, 2, 3, 4), month=9, account="100-4471-882"):
    directory.mkdir()
    path = directory / OPERATING.name
    pdf = Canvas(str(path), pagesize=(612, 792), invariant=1)
    month_name, date_prefix = ("September", "Sep") if month == 9 else ("August", "Aug")
    last_day = monthrange(2026, month)[1]
    for page in pages:
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(40, 750, "Kestrel Commercial Bank")
        pdf.drawRightString(572, 750, "Business Account Statement")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(40, 705, "Harbourline Veterinary Group Inc.")
        pdf.drawString(324, 705, f"Operating account {account}")
        pdf.drawString(324, 689, f"Statement period: {month_name} 1 to {month_name} {last_day}, 2026")
        pdf.drawString(324, 673, f"Page {page} of 4")
        if page == 1:
            pdf.drawString(40, 645, "Opening balance")
            pdf.drawRightString(572, 645, "$1,000.00")
        pdf.drawString(44, 620, "Date")
        pdf.drawString(114, 620, "Description")
        for x, heading in ((414, "Withdrawals"), (492, "Deposits"), (572, "Balance")):
            pdf.drawRightString(x, 620, heading)
        pdf.drawString(44, 600, f"{date_prefix} {page:02}")
        pdf.drawString(114, 600, "BRANCH DEPOSIT")
        pdf.drawRightString(492, 600, "100.00")
        pdf.drawRightString(572, 600, f"{1_000 + 100 * page:,.2f}")
        if page == 4:
            pdf.drawString(40, 562, "Closing balance")
            pdf.drawRightString(572, 562, "$1,400.00")
            pdf.drawString(40, 540, "Total withdrawals: $0.00")
            pdf.drawString(230, 540, "Total deposits: $400.00")
            pdf.drawString(420, 540, "Number of items: 4")
        pdf.showPage()
    pdf.save()
    return path


def test_parsed_bank_attachments_preserve_finalized_close(tmp_path, monkeypatch):
    required = ("intake", "workspace")
    missing = [name for name in required if find_spec(f"caddie_interview.{name}") is None]
    if missing:
        pytest.skip(f"Parsed bank attachment gate needs workflow modules: {', '.join(missing)}")

    from caddie_interview.workspace import Workspace

    # This gate can run before Bank and Spend land. It always uses real Intake and Workspace.
    for name, entry, result in (("bank", "reconcile", BankResult()), ("spend", "review", SpendResult())):
        module_name = f"caddie_interview.{name}"
        if find_spec(module_name) is None:
            module = ModuleType(module_name)
            setattr(module, entry, lambda *args, result=result: result)
            monkeypatch.setitem(sys.modules, module_name, module)

    packet = tmp_path / "original"
    (packet / "bank_statements").mkdir(parents=True)
    for relative in (OPERATING, Path("GL_Export_Sep2026.xlsx"), Path("Tracking_Workbook_Lakeshore.xlsx")):
        copy2(PACKET / relative, packet / relative)
    database = tmp_path / "close.sqlite"
    workspace = Workspace(database)
    coordinator = Coordinator(workspace)
    draft = coordinator.run(packet, SCOPE)
    original_statement = next(item for item in draft.reconciliation.statements if item.account_code == "1000")
    assert original_statement.observed_pages == (1, 2, 4)
    saved = coordinator.finalize(SCOPE, "Dana", tuple(issue.id for issue in draft.exceptions))
    original_sources = {file.relative_path: file for file in workspace.sources(SCOPE, saved.revision_id)}
    original_source = original_sources[OPERATING.as_posix()]
    assert original_source.content == (PACKET / OPERATING).read_bytes()

    for attachment in (
        _statement_pdf(tmp_path / "page-3-only", pages=(3,)),
        _statement_pdf(tmp_path / "wrong-month", month=8),
        _statement_pdf(tmp_path / "wrong-printed-account", account="100-4471-883"),
    ):
        with pytest.raises(ValueError, match="complete bank statement"):
            coordinator.attach_evidence(SCOPE, "1000", attachment)
        reopened = Workspace(database)
        assert reopened.latest(SCOPE) == saved, attachment.parent.name
        assert {file.relative_path: file for file in reopened.sources(SCOPE, saved.revision_id)} == original_sources

    complete = _statement_pdf(tmp_path / "complete")
    updated = coordinator.attach_evidence(SCOPE, "1000", complete)
    reopened = Workspace(database)
    assert reopened.latest(SCOPE) == updated
    assert updated.state == "Draft"
    assert updated.revision_id != saved.revision_id
    assert updated.parent_revision_id == saved.revision_id
    replacement = next(item for item in updated.reconciliation.statements if item.account_code == "1000")
    assert replacement.observed_pages == (1, 2, 3, 4)
    assert replacement.source.source_id == sha256(complete.read_bytes()).hexdigest()
    active_sources = {file.relative_path: file for file in reopened.sources(SCOPE, updated.revision_id)}
    assert active_sources == original_sources | {OPERATING.as_posix(): active_sources[OPERATING.as_posix()]}
    assert active_sources[OPERATING.as_posix()].content == complete.read_bytes()
    assert reopened.revision(SCOPE, saved.revision_id) == saved
    assert {file.relative_path: file for file in reopened.sources(SCOPE, saved.revision_id)} == original_sources
