"""Exercise the real workflow owners together when their modules are installed."""

from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from subprocess import run

from openpyxl import load_workbook
import pytest

from caddie_interview.coordinator import Coordinator
from tests.fixtures import SCOPE

PACKET = Path(__file__).resolve().parents[2] / "September_2026_Lakeshore"
WORKFLOWS = ("intake", "bank", "spend", "workspace", "exports")


def packet_hashes():
    return {
        str(path.relative_to(PACKET)): sha256(path.read_bytes()).hexdigest()
        for path in PACKET.rglob("*") if path.is_file()
    }


def test_september_finalized_exports_and_backup_recovery(tmp_path):
    missing = [name for name in WORKFLOWS if find_spec(f"caddie_interview.{name}") is None]
    if missing:
        pytest.skip(f"September gate needs workflow modules: {', '.join(missing)}")

    from caddie_interview.workspace import Workspace

    original = packet_hashes()
    workspace = Workspace(tmp_path / "close.sqlite")
    coordinator = Coordinator(workspace)
    try:
        draft = coordinator.run(PACKET, SCOPE)
        operating = next(account for account in draft.reconciliation.coverage if account.account_code == "1000")
        assert (operating.observed_row_count, operating.declared_row_count, operating.missing_pages) == (53, 73, (3,))
        closed = coordinator.finalize(SCOPE, "Dana", tuple(issue.id for issue in draft.exceptions))
        assert closed.state == "Finalized with evidence exceptions"

        artifacts = coordinator.export(SCOPE, closed.revision_id, tmp_path / "reports")
        assert artifacts.revision_id == closed.revision_id
        workbook = load_workbook(artifacts.workbook, read_only=True, data_only=True)
        try:
            assert any(closed.revision_id in str(cell) for sheet in workbook
                       for row in sheet.values for cell in row)
            clearwater = next(row for row in workbook["Open payables"].values if row[1] == "CDL-06120")
            assert clearwater[3] == 500
            log_rows = workbook["Invoice log"].iter_rows(min_row=6, values_only=True)
            headers = next(log_rows)
            invoices = {}
            for row in log_rows:
                invoice = dict(zip(headers, row, strict=True))
                invoices[invoice["Invoice no."]] = invoice
            invoice = invoices["CDL-06120"]
            assert invoice["Printed gross"] == "unknown"
            assert invoice["Calculated gross"] == 2384.87
            assert invoice["Booked gross"] == 2884.87
            assert invoice["Paid (incl HST)"] == 2384.87
            assert invoices["AAH-04970"]["Printed HST"] == 124.21
            review = next(
                row for row in workbook["Exceptions and evidence"].values
                if row[1] == "invoice:CDL-06120" and row[2] == "payment-vs-booked"
            )
            assert "$500.00 booked residual under review" in review[3]
        finally:
            workbook.close()
        pdf_text = run(["pdftotext", str(artifacts.pdf), "-"], check=True, capture_output=True, text=True).stdout
        assert pdf_text.count("\f") == 1
        assert closed.revision_id in pdf_text

        backup = tmp_path / "backup.sqlite"
        restored_path = tmp_path / "restored.sqlite"
        coordinator.backup(backup)
        coordinator.restore(backup, restored_path)
        restored = Workspace(restored_path)
        recovered = restored.revision(SCOPE, closed.revision_id)
        assert recovered == closed
        sources = workspace.sources(SCOPE, closed.revision_id)
        assert sources
        key = lambda source: (source.relative_path, source.role, source.id)
        assert sorted(restored.sources(SCOPE, closed.revision_id), key=key) == sorted(sources, key=key)
    finally:
        assert packet_hashes() == original
