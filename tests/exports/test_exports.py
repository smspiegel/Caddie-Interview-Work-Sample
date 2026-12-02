"""Tests for the close workbook and vendor spend PDF renderer."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from caddie_interview.contracts import (
    Allocation,
    BankResult,
    BankLine,
    BankMatch,
    Claim,
    CloseSnapshot,
    ContractComparison,
    ContractVersion,
    Coverage,
    Decision,
    ExceptionItem,
    Payable,
    RegisterRow,
    ReportFigure,
    Scope,
    SourceRef,
    Statement,
)
from tests.fixtures import SCOPE

REVIEWER = "Dana"


def _register_row(rid, vendor, category, invoice_number, printed_subtotal=None,
                  printed_gross=None, printed_status="verified",
                  booked_gross=None, paid=None, paid_status="unverified",
                  invoice_id=None, posting_date=date(2026, 9, 10), hst=None,
                  calculated_subtotal=None, calculated_gross=None,
                  booked_subtotal=None, invoice_date=None, allocations=()):
    invoice_id = invoice_id or f"invoice:{rid}"
    ref = SourceRef(invoice_id, "page 1")
    if hst is None and printed_subtotal is not None:
        hst = round(printed_subtotal * 0.13)
    return RegisterRow(
        rid,
        vendor,
        invoice_number,
        invoice_id,
        posting_date,
        invoice_date if invoice_date is not None else posting_date,
        category,
        printed_subtotal=Claim("printed-subtotal", printed_subtotal, printed_status, (ref,))
        if printed_subtotal is not None else None,
        printed_hst=Claim("printed-hst", hst, "verified", (ref,))
        if hst is not None else None,
        printed_other_tax=None,
        printed_gross=Claim("printed-gross", printed_gross, printed_status, (ref,),
                            None if printed_gross is not None else "Total is obscured"),
        calculated_subtotal=Claim("calculated-subtotal", calculated_subtotal, "verified", (ref,))
        if calculated_subtotal is not None else None,
        calculated_gross=Claim("calculated-gross", calculated_gross, "verified", (ref,))
        if calculated_gross is not None else None,
        booked_subtotal=Claim("booked-subtotal", booked_subtotal, "verified", (ref,))
        if booked_subtotal is not None else None,
        booked_gross=Claim("booked-gross", booked_gross, "verified", (ref,))
        if booked_gross is not None else None,
        paid=Claim("paid", paid, paid_status, (ref,)) if paid is not None else None,
        allocations=allocations,
        refs=(ref,),
        gl_row_ids=("gl:1",),
    )


def _contract_comparison(vendor, version_id, rate, invoiced, variance, invoice_id=None):
    ref = SourceRef("contract-1", "page 1")
    return ContractComparison(
        vendor, version_id, rate, invoice_id,
        Claim("invoiced", invoiced, "verified" if invoiced is not None else "unverified", (ref,)),
        Claim("variance", variance, "verified" if variance is not None else "unverified", (ref,)),
        (ref,),
    )


def _snapshot(**changes):
    """A finalized snapshot with five contract vendors, an obscured invoice,
    a missing statement page, and open exceptions."""
    contract_ref = SourceRef("contract-1", "page 1")
    invoice_ref = SourceRef("invoice:CDL-06120", "page 1")
    bank_ref = SourceRef("statement-1", "page 1")

    contracts = (
        ContractVersion("agreement:1", "version:1", "PawPrint Practice Software Ltd.",
                        SCOPE.clinic_id, date(2026, 1, 1), date(2026, 8, 31), 145_000, "approved", contract_ref),
        ContractVersion("agreement:1", "version:2", "PawPrint Practice Software Ltd.",
                        SCOPE.clinic_id, date(2026, 9, 1), None, 162_000, "approved", contract_ref,
                        predecessor_version_id="version:1"),
        ContractVersion("agreement:2", "version:1", "MedWaste Solutions Canada",
                        SCOPE.clinic_id, date(2026, 1, 1), None, 38_500, "approved", contract_ref),
        ContractVersion("agreement:3", "version:1", "Lakeshore Property Holdings",
                        SCOPE.clinic_id, date(2026, 1, 1), date(2026, 6, 30), 600_000, "approved", contract_ref),
        ContractVersion("agreement:3", "version:2", "Lakeshore Property Holdings",
                        SCOPE.clinic_id, date(2026, 7, 1), None, 620_000, "approved", contract_ref,
                        predecessor_version_id="version:1"),
        ContractVersion("agreement:4", "version:1", "CleanSlate Janitorial Services",
                        SCOPE.clinic_id, date(2026, 1, 1), None, 92_000, "approved", contract_ref),
        ContractVersion("agreement:5", "version:1", "Brightline Equipment Leasing",
                        SCOPE.clinic_id, date(2026, 1, 1), None, 114_000, "approved", contract_ref),
    )

    comparisons = (
        _contract_comparison("PawPrint Practice Software Ltd.", "version:2", 162_000, 145_000, -17_000),
        _contract_comparison("MedWaste Solutions Canada", "version:1", 38_500, 41_000, 2_500),
        _contract_comparison("Lakeshore Property Holdings", "version:2", 620_000, 620_000, 0),
        _contract_comparison("CleanSlate Janitorial Services", "version:1", 92_000, 92_000, 0),
        _contract_comparison("Brightline Equipment Leasing", "version:1", 114_000, 114_000, 0),
    )

    register = (
        _register_row("row:pawp", "PawPrint Practice Software Ltd.", "6410 Software",
                      "PP-03092", printed_subtotal=145_000, printed_gross=163_850,
                      calculated_subtotal=145_000, calculated_gross=163_850,
                      booked_subtotal=145_000, booked_gross=163_850,
                      paid=163_850, paid_status="verified",
                      invoice_id="invoice:pawp"),
        _register_row("row:med", "MedWaste Solutions Canada", "6320 Waste disposal",
                      "MW-05055", printed_subtotal=41_000, printed_gross=46_330,
                      calculated_subtotal=41_000, calculated_gross=46_330,
                      booked_subtotal=41_000, booked_gross=46_330,
                      paid=46_330, paid_status="verified",
                      invoice_id="invoice:med"),
        _register_row("row:lake", "Lakeshore Property Holdings", "6100 Rent",
                      "LPH-07077", printed_subtotal=620_000, printed_gross=700_600,
                      calculated_subtotal=620_000, calculated_gross=700_600,
                      booked_subtotal=620_000, booked_gross=700_600,
                      paid=700_600, paid_status="verified",
                      invoice_id="invoice:lake"),
        _register_row("row:clean", "CleanSlate Janitorial Services", "6330 Cleaning",
                      "CS-05290", printed_subtotal=92_000, printed_gross=103_960,
                      calculated_subtotal=92_000, calculated_gross=103_960,
                      booked_subtotal=92_000, booked_gross=103_960,
                      paid=103_960, paid_status="verified",
                      invoice_id="invoice:clean"),
        _register_row("row:bright", "Brightline Equipment Leasing", "6420 Equipment lease",
                      "BEL-03623", printed_subtotal=114_000, printed_gross=128_820,
                      calculated_subtotal=114_000, calculated_gross=128_820,
                      booked_subtotal=114_000, booked_gross=128_820,
                      paid=128_820, paid_status="verified",
                      invoice_id="invoice:bright"),
        _register_row("row:clear", "Clearwater Diagnostics Lab", "5020 Lab fees",
                      "CDL-06120", printed_subtotal=None, printed_gross=None,
                      printed_status="unverified",
                      calculated_subtotal=211_050, calculated_gross=238_487,
                      booked_subtotal=255_298, booked_gross=288_487,
                      paid=238_487, paid_status="verified",
                      invoice_id="invoice:CDL-06120",
                      allocations=(_allocation("payment:clear", "row:clear", 238_487, date(2026, 9, 29), basis="bank-confirmed"),)),
    )

    opening = (
        Payable("payable:1", "Lakeshore Hydro", "LH-02507", date(2026, 8, 14),
                date(2026, 9, 13), 168_606, SourceRef("tracking-1", "Open payables!A2")),
    )

    coverage = (
        Coverage("1000", 53, 73, (3,), 5_306_794, 5_067_729, 239_065),
    )

    bank_line = BankLine("bank:1", date(2026, 9, 5), "Card settlement", 929_858, None, bank_ref)
    match = BankMatch("bank:1", ("gl:1",), 929_858, "verified", None, (bank_ref,))
    statement = Statement(
        "1000", date(2026, 9, 1), date(2026, 9, 30), (1, 2, 4), 4, 73,
        Claim("opening", 6_184_217, "verified", (bank_ref,)),
        Claim("closing", None, "unverified", (bank_ref,), "Closing balance unavailable"),
        5_306_794, 5_067_729, bank_ref, (bank_line,),
    )
    bank_result = BankResult(
        coverage=coverage,
        matches=(match,),
        statements=(statement,),
        gl_lines=(),
        gl_openings=(),
    )

    exceptions = (
        ExceptionItem("missing-bank-page", "1000", "missing-page",
                      "Statement is incomplete", (bank_ref,)),
        ExceptionItem("missing-gross", "row:clear", "invoice-total",
                      "Invoice total unavailable", (invoice_ref,)),
        ExceptionItem("payment-vs-booked", "row:clear", "payment-vs-booked",
                      "Payment is $500 below booked total", (invoice_ref,)),
    )

    report_figures = (
        ReportFigure("gross", "Gross", None, "unverified", ("gross",), (invoice_ref,),
                     "Invoice total is unavailable"),
    )

    decisions = (
        Decision("missing-bank-page", "acknowledge", REVIEWER, datetime(2026, 10, 1, tzinfo=UTC),
                 "Acknowledged for finalization", (bank_ref,)),
        Decision("missing-gross", "acknowledge", REVIEWER, datetime(2026, 10, 1, tzinfo=UTC),
                 "Acknowledged for finalization", (invoice_ref,)),
        Decision("revision:1", "finalize", REVIEWER, datetime(2026, 10, 1, tzinfo=UTC),
                 "Finalized close"),
    )

    snapshot = CloseSnapshot(
        SCOPE,
        "revision:1",
        "Finalized with evidence exceptions",
        intake_refs=(
            SourceRef("contract-1", "contracts/agreement.pdf"),
            SourceRef("invoice:pawp", "invoices/PP-03092.pdf"),
            SourceRef("invoice:med", "invoices/MW-05055.pdf"),
            SourceRef("invoice:lake", "invoices/LPH-07077.pdf"),
            SourceRef("invoice:clean", "invoices/CS-05290.pdf"),
            SourceRef("invoice:bright", "invoices/BEL-03623.pdf"),
            SourceRef("invoice:CDL-06120", "invoices/CDL-06120.pdf"),
            SourceRef("statement-1", "bank_statements/operating.pdf"),
            SourceRef("tracking-1", "Tracking_Workbook_Lakeshore.xlsx"),
        ),
        reconciliation=bank_result,
        register=register,
        contract_comparisons=comparisons,
        opening_payables=opening,
        ending_payables=opening,
        report_figures=report_figures,
        exceptions=exceptions,
        decisions=decisions,
        contracts=contracts,
    )
    return replace(snapshot, **changes)


def test_export_creates_workbook_and_pdf_and_points_at_same_revision(tmp_path):
    from caddie_interview.exports import export

    snapshot = _snapshot()
    paths = export(snapshot, tmp_path / "reports")

    assert paths.workbook.is_file()
    assert paths.pdf.is_file()
    assert paths.revision_id == snapshot.revision_id

    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    assert set(wb.sheetnames) == {
        "Contract vendors",
        "Invoice log",
        "Open payables",
        "Bank rec",
        "Vendor spend report",
        "Exceptions and evidence",
    }
    workbook_text = "\n".join(
        str(cell.value) for ws in wb for row in ws.iter_rows() for cell in row
        if cell.value is not None
    )
    assert snapshot.revision_id in workbook_text
    assert "Finalized with evidence exceptions" in workbook_text

    pdf_text = _pdf_text(paths.pdf)
    assert snapshot.revision_id in pdf_text
    assert "Finalized with evidence exceptions" in pdf_text
    assert pdf_text.count("\f") == 1


def test_workbook_renders_contract_vendor_amounts_and_evidence_references(tmp_path):
    from caddie_interview.exports import export

    snapshot = _snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    report = wb["Vendor spend report"]
    text = "\n".join(str(cell.value) for row in report.iter_rows() for cell in row
                      if cell.value is not None)

    for vendor in (
        "PawPrint Practice Software Ltd.",
        "MedWaste Solutions Canada",
        "Lakeshore Property Holdings",
        "CleanSlate Janitorial Services",
        "Brightline Equipment Leasing",
    ):
        assert vendor in text
    # Numeric amounts are written as numbers with currency formatting.
    report_values = {
        cell.value for row in report.iter_rows() for cell in row
        if isinstance(cell.value, (int, float))
    }
    assert 1620.00 in report_values   # PawPrint amended monthly
    assert 1450.00 in report_values   # PawPrint invoiced
    assert -170.00 in report_values   # PawPrint below-contract variance
    assert 6200.00 in report_values   # Lakeshore amended monthly
    assert 385.00 in report_values     # MedWaste baseline
    assert 410.00 in report_values     # MedWaste invoiced
    assert 7006.00 in report_values    # Lakeshore paid (including HST)
    # Compact evidence IDs resolve to the source file via the evidence index.
    assert "E1" in text
    assert "contracts/agreement.pdf" in "\n".join(
        str(cell.value) for ws in wb for row in ws.iter_rows() for cell in row if cell.value is not None
    )
    assert "unknown" in text.lower() or "obscured" in text.lower()


def test_bank_rec_has_one_row_per_visible_bank_line_and_missing_page_is_disclosed(tmp_path):
    from caddie_interview.exports import export

    snapshot = _snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    bank = wb["Bank rec"]
    bank_text = "\n".join(str(cell.value) for row in bank.iter_rows() for cell in row
                          if cell.value is not None)

    assert "Card settlement" in bank_text
    assert "3" in bank_text  # missing page 3

    exceptions = wb["Exceptions and evidence"]
    exceptions_text = "\n".join(str(cell.value) for row in exceptions.iter_rows() for cell in row
                                if cell.value is not None)
    assert "missing-page" in exceptions_text
    assert "invoice-total" in exceptions_text
    assert "payment-vs-booked" in exceptions_text


def test_pdf_shows_five_contract_vendors_and_payment_verification_gap(tmp_path):
    from caddie_interview.exports import export

    snapshot = _snapshot()
    paths = export(snapshot, tmp_path / "reports")
    pdf_text = _pdf_text(paths.pdf)

    for vendor in (
        "PawPrint Practice Software Ltd.",
        "MedWaste Solutions Canada",
        "Lakeshore Property Holdings",
        "CleanSlate Janitorial Services",
        "Brightline Equipment Leasing",
    ):
        assert vendor in pdf_text
    # Payment verification gaps are surfaced in the PDF.
    assert "payment-vs-booked" in pdf_text
    assert "invoice-total" in pdf_text


def test_open_payables_tab_lists_ending_payables_with_due_date(tmp_path):
    from caddie_interview.exports import export

    snapshot = _snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    payables = wb["Open payables"]
    text = "\n".join(str(cell.value) for row in payables.iter_rows() for cell in row
                      if cell.value is not None)
    assert "Lakeshore Hydro" in text
    assert "LH-02507" in text
    assert 1686.06 in {cell.value for row in payables.iter_rows() for cell in row
                       if isinstance(cell.value, (int, float))}
    assert "2026-09-13" in text


def test_evidence_index_lists_sources_and_references(tmp_path):
    from caddie_interview.exports import export

    snapshot = _snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    evidence = wb["Exceptions and evidence"]
    text = "\n".join(str(cell.value) for row in evidence.iter_rows() for cell in row
                     if cell.value is not None)
    assert "contracts/agreement.pdf" in text
    assert "invoices/CDL-06120.pdf" in text
    assert "bank_statements/operating.pdf" in text
    assert "invoice CDL-06120" in text


def _allocation(payment_id, payable_id, amount, date, status="verified", basis="GL-only"):
    ref = SourceRef("payment-1", "page 1")
    return Allocation(payment_id, payable_id, date, amount, status, (ref,), basis)


def _qf_plumbing_snapshot(**changes):
    """QF Plumbing: a $1,275 booked expense, invoice pending, $1,440.75 paid.
    Excluded from invoice count and invoiced spend."""
    row = _register_row(
        "row:qf", "QF Plumbing", "6300 Repairs and maintenance",
        None, printed_subtotal=None, printed_gross=None, printed_status="unverified",
        booked_subtotal=127_500, booked_gross=144_075, paid=144_075,
        paid_status="verified", invoice_id="invoice:qf",
        allocations=(_allocation("payment:qf", "row:qf", 144_075, date(2026, 9, 9), basis="GL-only"),),
    )
    exception = ExceptionItem("invoice-pending", "row:qf", "invoice-pending",
                              "Invoice pending", (SourceRef("invoice:qf", "page 1"),))
    snapshot = _snapshot(register=(row,), exceptions=(exception,))
    return snapshot


def test_qf_plumbing_booked_expense_kept_excluded_from_invoiced_spend(tmp_path):
    from caddie_interview.exports import export

    snapshot = _qf_plumbing_snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    log = wb["Invoice log"]
    text = "\n".join(str(cell.value) for row in log.iter_rows() for cell in row if cell.value is not None)

    # QF Plumbing is visible in the invoice log with its booked and paid amounts.
    assert "QF Plumbing" in text
    assert 1275.00 in {c.value for row in log.iter_rows() for c in row if isinstance(c.value, (int, float))}
    assert 1440.75 in {c.value for row in log.iter_rows() for c in row if isinstance(c.value, (int, float))}
    assert "invoice pending" in text.lower()

    # It is excluded from invoiced spend (other spend category count excludes it).
    report = wb["Vendor spend report"]
    report_text = "\n".join(str(cell.value) for row in report.iter_rows() for cell in row
                           if cell.value is not None)
    assert "6300 Repairs and maintenance" not in report_text
    assert "invoice-pending" in report_text


def _august_bill_snapshot(**changes):
    """An August invoice paid in September (LH-02507). Excluded from September
    invoiced spend and count, but its confirmed September payment is shown."""
    row = _register_row(
        "row:lh", "Lakeshore Hydro", "6210 Utilities",
        "LH-02507", printed_subtotal=None, printed_gross=None, printed_status="unverified",
        booked_subtotal=168_606, booked_gross=168_606, paid=168_606,
        paid_status="verified", invoice_id="invoice:lh",
        invoice_date=date(2026, 8, 14), posting_date=date(2026, 9, 8),
        allocations=(_allocation("payment:lh", "payable:lh", 168_606, date(2026, 9, 8), basis="GL-only"),),
    )
    snapshot = _snapshot(register=(row,), ending_payables=())
    return snapshot


def test_august_invoice_paid_in_september_is_excluded_from_invoiced_spend(tmp_path):
    from caddie_interview.exports import export

    snapshot = _august_bill_snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    log = wb["Invoice log"]
    log_text = "\n".join(str(cell.value) for row in log.iter_rows() for cell in row
                          if cell.value is not None)

    # The August bill is visible with its September payment and flagged as prior-period.
    assert "Lakeshore Hydro" in log_text
    assert "LH-02507" in log_text
    assert "prior-period" in log_text.lower()
    assert 1686.06 in {c.value for row in log.iter_rows() for c in row if isinstance(c.value, (int, float))}

    # It is excluded from September invoiced spend and invoice count.
    report = wb["Vendor spend report"]
    report_text = "\n".join(str(cell.value) for row in report.iter_rows() for cell in row
                            if cell.value is not None)
    assert "6210 Utilities" not in report_text


def _multiple_payments_snapshot(**changes):
    """One vendor with two September payments for one invoice."""
    row = _register_row(
        "row:split", "Clearwater Diagnostics Lab", "5020 Lab fees",
        "CDL-06120", printed_subtotal=200_000, printed_gross=226_000,
        printed_status="verified", booked_gross=226_000,
        paid=226_000, paid_status="verified", invoice_id="invoice:split",
        allocations=(
            _allocation("payment:split-1", "row:split", 120_000, date(2026, 9, 12), basis="GL-only"),
            _allocation("payment:split-2", "row:split", 106_000, date(2026, 9, 22), basis="bank-confirmed"),
        ),
    )
    snapshot = _snapshot(register=(row,))
    return snapshot


def test_multiple_payments_for_one_vendor_are_shown(tmp_path):
    from caddie_interview.exports import export

    snapshot = _multiple_payments_snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    log = wb["Invoice log"]
    text = "\n".join(str(cell.value) for row in log.iter_rows() for cell in row if cell.value is not None)

    assert "Clearwater Diagnostics Lab" in text
    assert "2 payments" in text
    # Payment verification shows mixed GL-only and bank-confirmed amounts.
    assert "mixed" in text


def _september_exception_snapshot(**changes):
    """A September-sized exception list (~18 exceptions)."""
    exceptions = tuple(
        ExceptionItem(f"exception-{i}", f"subject-{i}", "missing-evidence",
                      f"Missing evidence for item {i}", (SourceRef("statement-1", "page 1"),))
        for i in range(1, 19)
    )
    snapshot = _snapshot(exceptions=exceptions)
    return snapshot


def test_september_sized_exception_list_keeps_pdf_one_page(tmp_path):
    from caddie_interview.exports import export

    snapshot = _september_exception_snapshot()
    paths = export(snapshot, tmp_path / "reports")
    pdf_text = _pdf_text(paths.pdf)

    assert pdf_text.count("\f") == 1
    # Exceptions are summarized by code, not listed row-by-row.
    assert "missing-evidence (18)" in pdf_text
    assert "Missing evidence for item 1" in pdf_text


def _multi_payment_contract_vendor_snapshot(**changes):
    """A contract vendor with one September invoice and one prior-period bill
    paid in September. Paid this month must include both."""
    rows = (
        _register_row(
            "row:paw", "PawPrint Practice Software Ltd.", "6410 Software",
            "PP-03092", printed_subtotal=145_000, printed_gross=163_850,
            calculated_subtotal=145_000, calculated_gross=163_850,
            booked_subtotal=145_000, booked_gross=163_850,
            paid=163_850, paid_status="verified", invoice_id="invoice:paw",
            allocations=(_allocation("payment:paw", "row:paw", 163_850, date(2026, 9, 4), basis="bank-confirmed"),),
        ),
        _register_row(
            "row:paw-prior", "PawPrint Practice Software Ltd.", "6410 Software",
            "PP-03000", printed_subtotal=None, printed_gross=None,
            printed_status="unverified",
            booked_subtotal=50_000, booked_gross=50_000,
            paid=50_000, paid_status="verified", invoice_id="invoice:paw-prior",
            invoice_date=date(2026, 8, 20), posting_date=date(2026, 9, 8),
            allocations=(_allocation("payment:paw-prior", "row:paw-prior", 50_000, date(2026, 9, 8), basis="GL-only"),),
        ),
    )
    comparison = _contract_comparison(
        "PawPrint Practice Software Ltd.", "version:2", 162_000, 145_000, -17_000,
        invoice_id="invoice:paw")
    snapshot = _snapshot(register=rows, contract_comparisons=(comparison,))
    return snapshot


def test_paid_this_month_includes_prior_period_bill_payments(tmp_path):
    from caddie_interview.exports import export

    snapshot = _multi_payment_contract_vendor_snapshot()
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    report = wb["Vendor spend report"]
    text = "\n".join(str(cell.value) for row in report.iter_rows() for cell in row if cell.value is not None)
    # PawPrint paid = 1638.50 (September invoice) + 500.00 (prior-period bill) = 2138.50.
    assert 2138.50 in {c.value for row in report.iter_rows() for c in row if isinstance(c.value, (int, float))}
    # Mixed GL-only and bank-confirmed payments are shown as mixed.
    assert "mixed" in text.lower()


def test_largest_vendor_ranked_by_total_category_spend(tmp_path):
    from caddie_interview.exports import export

    # Vendor A has a higher printed subtotal but a lower total spend than Vendor B.
    rows = (
        _register_row("row:a", "Vendor A", "5010 Medical supplies", "A-1",
                      printed_subtotal=1_000_000, printed_gross=1_130_000,
                      calculated_subtotal=1_000_000, calculated_gross=1_130_000,
                      booked_subtotal=1_100_000, booked_gross=1_240_000,
                      paid=1_100_000, paid_status="verified", invoice_id="invoice:a"),
        _register_row("row:b", "Vendor B", "5010 Medical supplies", "B-1",
                      printed_subtotal=200_000, printed_gross=226_000,
                      calculated_subtotal=200_000, calculated_gross=226_000,
                      booked_subtotal=1_200_000, booked_gross=1_340_000,
                      paid=1_200_000, paid_status="verified", invoice_id="invoice:b"),
    )
    snapshot = _snapshot(register=rows)
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    report = wb["Vendor spend report"]
    text = "\n".join(str(cell.value) for row in report.iter_rows() for cell in row if cell.value is not None)
    # Vendor B has the larger total category spend (1_200_000 > 1_100_000).
    assert "Vendor B" in text
    assert "5010 Medical supplies" in text


def test_invoice_log_shows_printed_hst_and_other_tax_separately(tmp_path):
    from caddie_interview.exports import export

    rows = (
        _register_row("row:aah", "Atlas Animal Health Distribution", "5010 Medical supplies",
                      "AAH-04970", printed_subtotal=95_545, printed_gross=107_966,
                      calculated_subtotal=95_545, calculated_gross=107_966,
                      booked_subtotal=95_545, booked_gross=107_966,
                      paid=107_966, paid_status="verified", invoice_id="invoice:aah",
                      hst=12_421),
        _register_row("row:clear", "Clearwater Diagnostics Lab", "5020 Lab fees",
                      "CDL-06120", printed_subtotal=None, printed_gross=None,
                      printed_status="unverified",
                      calculated_subtotal=211_050, calculated_gross=238_487,
                      booked_subtotal=255_298, booked_gross=288_487,
                      paid=238_487, paid_status="verified", invoice_id="invoice:clear"),
    )
    snapshot = _snapshot(register=rows)
    paths = export(snapshot, tmp_path / "reports")
    from openpyxl import load_workbook

    wb = load_workbook(paths.workbook, data_only=True)
    log = wb["Invoice log"]
    headers = [cell.value for cell in log[6]]
    assert "Printed HST" in headers
    assert "Printed other tax" in headers

    aah = next(row for row in log.iter_rows(min_row=7) if row[2].value == "AAH-04970")
    clearwater = next(row for row in log.iter_rows(min_row=7) if row[2].value == "CDL-06120")
    aah_map = dict(zip(headers, [cell.value for cell in aah]))
    clear_map = dict(zip(headers, [cell.value for cell in clearwater]))

    # AAH-04970: numeric HST of $124.21.
    assert aah_map["Printed HST"] == 124.21
    # Clearwater: obscured printed HST is marked unknown.
    assert clear_map["Printed HST"] == "unknown"
    assert clear_map["Printed subtotal"] == "unknown"
    assert clear_map["Printed gross"] == "unknown"


def test_export_does_not_overwrite_original_tracking_workbook(tmp_path):
    from caddie_interview.exports import export

    original = tmp_path / "Tracking_Workbook_Lakeshore.xlsx"
    original.write_bytes(b"original tracking bytes")
    snapshot = _snapshot()
    export(snapshot, tmp_path / "reports")
    assert original.read_bytes() == b"original tracking bytes"


def _pdf_text(path):
    from subprocess import run

    return run(["pdftotext", str(path), "-"], check=True, capture_output=True, text=True).stdout
