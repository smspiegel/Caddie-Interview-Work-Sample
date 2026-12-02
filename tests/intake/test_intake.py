"""Intake parsing tests for the Lakeshore September packet."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from caddie_interview.contracts import Scope

PACKET = Path(__file__).resolve().parents[2] / "September_2026_Lakeshore"
SCOPE = Scope("lakeshore", "2026-09")


def _result():
    from caddie_interview.intake import load

    return load(PACKET, SCOPE)


def test_operating_statement_parses_visible_pages_rows_and_declared_count():
    result = _result()
    operating = next(item for item in result.statements if item.account_code == "1000")
    assert operating.period_start == date(2026, 9, 1)
    assert operating.period_end == date(2026, 9, 30)
    assert operating.observed_pages == (1, 2, 4)
    assert operating.declared_page_count == 4
    assert len(operating.rows) == 53
    assert operating.declared_transaction_count == 73
    assert operating.opening_balance.value == 6_184_217
    assert operating.closing_balance.value == 4_716_595
    assert operating.summary_deposits_cents == 18_145_159
    assert operating.summary_withdrawals_cents == 19_612_781
    assert operating.source.locator == "bank_statements/Kestrel_Operating_100-4471-882_Sep2026.pdf"


def test_scanned_payroll_statement_parses_from_scan():
    result = _result()
    payroll = next(item for item in result.statements if item.account_code == "1010")
    assert payroll.period_start == date(2026, 9, 1)
    assert payroll.period_end == date(2026, 9, 30)
    assert payroll.observed_pages == (1,)
    assert len(payroll.rows) == 5
    assert payroll.declared_transaction_count == 5
    assert payroll.closing_balance.value == 2_442_546
    assert payroll.opening_balance.value == 2_195_000


def test_opening_balances_and_gl_rows_are_parsed_from_the_ledger():
    result = _result()
    openings = {item.account_code: item for item in result.gl_openings}
    assert openings["1000"].balance.value == 6_184_217
    assert openings["1000"].date == date(2026, 9, 1)
    assert openings["1010"].balance.value == 2_195_000

    ledger = next(source for source in result.sources if source.role == "gl")
    assert ledger.relative_path == "GL_Export_Sep2026.xlsx"
    assert result.gl_lines
    qf = [line for line in result.gl_lines if line.counterparty == "QF Plumbing" and line.debit_cents == 127_500]
    assert qf, "QF Plumbing GL record should be available without an invoice"
    assert qf[0].source.source_id == ledger.id


def test_august_open_payables_are_loaded_as_first_run_input():
    result = _result()
    assert len(result.opening_payables) == 9
    lakeshore_hydro = next(payable for payable in result.opening_payables if payable.invoice_number == "LH-02507")
    assert lakeshore_hydro.vendor == "Lakeshore Hydro"
    assert lakeshore_hydro.invoice_date == date(2026, 8, 14)
    assert lakeshore_hydro.due_date == date(2026, 9, 13)
    assert lakeshore_hydro.outstanding_cents == 168_606
    assert all(payable.source.source_id for payable in result.opening_payables)


def test_clearwater_cdl_06120_keeps_lines_with_obscured_totals():
    result = _result()
    invoice = next(item for item in result.invoices if item.invoice_number == "CDL-06120")
    assert invoice.vendor == "Clearwater Diagnostics Lab"
    assert invoice.invoice_date == date(2026, 9, 8)
    assert len(invoice.lines) == 4
    assert sum(line.amount_cents for line in invoice.lines) == 211_050
    assert invoice.subtotal.status == "unverified"
    assert invoice.gross_total.status == "unverified"
    assert invoice.gross_total.value is None
    assert invoice.gross_total.reason

    # The printed rate is visible even though the tax amount is obscured.
    assert invoice.hst_rate is not None
    assert invoice.hst_rate.value == Decimal("13")
    assert invoice.hst_rate.status == "verified"
    assert invoice.hst_rate.refs
    assert invoice.hst.value is None
    assert invoice.hst.status == "unverified"
    assert invoice.hst.reason

    # The tax area cannot be read: the other-tax state stays unverified.
    assert invoice.other_tax.value is None
    assert invoice.other_tax.status == "unverified"
    assert "cannot be read" in invoice.other_tax.reason


def test_contracts_parse_signed_agreement_and_amendment_as_distinct_versions():
    result = _result()
    by_agreement = {}
    for version in result.contracts:
        by_agreement.setdefault(version.agreement_id, []).append(version)

    brightline = by_agreement["agreement:brightline-equipment-leasing"]
    assert len(brightline) == 1
    assert brightline[0].rate_cents == 114_000
    assert brightline[0].approval_status == "approved"

    lakeshore = by_agreement["agreement:lakeshore-property-holdings"]
    assert len(lakeshore) == 2
    amendment = next(item for item in lakeshore if item.rate_cents == 620_000)
    assert amendment.effective_date == date(2026, 7, 1)
    assert amendment.predecessor_version_id == next(item for item in lakeshore if item.rate_cents == 600_000).version_id

    pawprint = by_agreement["agreement:pawprint-practice-software-ltd"]
    assert len(pawprint) == 2
    amendment = next(item for item in pawprint if item.rate_cents == 162_000)
    assert amendment.effective_date == date(2026, 9, 1)

    medwaste = by_agreement["agreement:medwaste-solutions-canada"]
    assert len(medwaste) == 1
    assert medwaste[0].rate_cents == 38_500


def test_operating_label_with_unexpected_account_number_is_not_mapped(tmp_path):
    from caddie_interview.contracts import Scope
    from caddie_interview.intake import load

    packet = tmp_path / "packet"
    (packet / "bank_statements").mkdir(parents=True)
    _write_operating_fixture(packet / "bank_statements" / "Operating_wrong.pdf", "100-4471-999")
    result = load(packet, Scope("lakeshore", "2026-09"))

    statement = result.statements[0]
    assert statement.account_code != "1000"
    assert any("account" in item.message.lower() for item in result.exceptions)


def _write_operating_fixture(path, account_number):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    page = canvas.Canvas(str(path), pagesize=letter)
    page.drawString(72, 720, "Kestrel Commercial Bank")
    page.drawString(72, 700, "Harbourline Veterinary Group Inc.")
    page.drawString(72, 680, f"Operating account {account_number}")
    page.drawString(72, 660, "Statement period: September 1 to September 30, 2026")
    page.drawString(72, 640, "Page 1 of 1")
    page.drawString(72, 620, "Opening balance $10,000.00")
    page.drawString(72, 600, "Date    Description      Withdrawals   Deposits   Balance")
    page.drawString(72, 580, "Sep 01  EFT PAYMENT X     1,000.00          9,000.00")
    page.drawString(72, 560, "Closing balance $9,000.00")
    page.drawString(72, 540, "Total withdrawals: $1,000.00    Total deposits: $0.00    Number of items: 1")
    page.save()


def _write_rotated_invoice_fixture(path, angle):
    """Render a known invoice, rotate it, and save as a PNG."""
    import subprocess
    import tempfile
    from PIL import Image
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    with tempfile.TemporaryDirectory() as directory:
        pdf = Path(directory) / "invoice.pdf"
        page = canvas.Canvas(str(pdf), pagesize=letter)
        page.drawString(72, 700, "Test Vendor Co")
        page.drawString(72, 680, "Invoice number: TEST-12345")
        page.drawString(72, 660, "Invoice date: September 5, 2026")
        page.drawString(72, 620, "Description Qty Unit price Amount")
        page.drawString(72, 600, "Consulting, hour 2 100.00 200.00")
        page.drawString(72, 580, "Subtotal 200.00")
        page.drawString(72, 560, "HST 13% 26.00")
        page.drawString(72, 540, "Total due $226.00")
        page.save()

        prefix = Path(directory) / "page"
        subprocess.run(["pdftoppm", "-png", "-r", "200", str(pdf), str(prefix)], check=True)

        with Image.open(Path(directory) / "page-1.png") as source:
            rotated = source.rotate(angle, resample=Image.BILINEAR, fillcolor="white", expand=True)
        rotated.save(path)


def test_rotated_invoice_fixture_preserves_fields_and_amounts(tmp_path):
    from caddie_interview.intake import _detect_rotation, _ocr_image_file

    fixture = tmp_path / "rotated.png"
    _write_rotated_invoice_fixture(fixture, 3.0)

    # Sanity check: the fixture is genuinely rotated, so the deskewing path runs.
    assert abs(_detect_rotation(fixture)) > 1.0

    # Whichever result the deskewing selects (the text-count score is a
    # heuristic), it must preserve the invoice number, line amounts and totals.
    text = _ocr_image_file(fixture)

    assert "TEST-12345" in text
    assert "200.00" in text
    assert "26.00" in text
    assert "226.00" in text


def test_supported_absence_of_separate_tax():
    result = _result()
    invoice = next(item for item in result.invoices if item.invoice_number == "CS-05290")
    assert invoice.other_tax.value == 0
    assert invoice.other_tax.status == "verified"


def test_hst_rate_absent_when_no_rate_is_readable():
    result = _result()
    invoice = next(item for item in result.invoices if item.invoice_number == "HIB-07689")
    assert invoice.hst_rate is None
    assert invoice.hst.value == 0


def test_aa_h_04970_regression_subtotal_hst_gross():
    """Regression: IMG_2999 (AAH-04970) is a rotated scan where the
    unstraightened OCR misreads the amounts. The straightened candidate must be
    preferred when its parsed fields and arithmetic agree."""
    result = _result()
    invoice = next(item for item in result.invoices if item.invoice_number == "AAH-04970")
    assert invoice.subtotal.value == 95_545
    assert invoice.subtotal.status == "verified"
    assert invoice.hst.value == 12_421
    assert invoice.hst.status == "verified"
    assert invoice.gross_total.value == 107_966
    assert invoice.gross_total.status == "verified"
    assert sum(line.amount_cents for line in invoice.lines) == 95_545
    assert invoice.hst_rate is not None
    assert invoice.hst_rate.value == Decimal("13")


def _write_mismatched_tax_fixture(path):
    """Render a readable invoice whose printed HST does not reconcile."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    page = canvas.Canvas(str(path), pagesize=letter)
    page.drawString(72, 700, "Test Vendor Co")
    page.drawString(72, 680, "Invoice number: TEST-RECON")
    page.drawString(72, 660, "Invoice date: September 5, 2026")
    page.drawString(72, 620, "Description Qty Unit price Amount")
    page.drawString(72, 600, "Consulting, hour 2 100.00 200.00")
    page.drawString(72, 580, "Subtotal 200.00")
    page.drawString(72, 560, "HST 13% 50.00")
    page.drawString(72, 540, "Total due $240.00")
    page.save()


def test_readable_invoice_with_nonreconciling_tax_is_flagged(tmp_path):
    from caddie_interview.contracts import Scope
    from caddie_interview.intake import load

    packet = tmp_path / "packet"
    (packet / "invoices").mkdir(parents=True)
    _write_mismatched_tax_fixture(packet / "invoices" / "mismatch.pdf")
    result = load(packet, Scope("lakeshore", "2026-09"))

    invoice = result.invoices[0]
    # Readable identifiers are preserved.
    assert invoice.vendor == "Test Vendor Co"
    assert invoice.invoice_number == "TEST-RECON"
    assert invoice.invoice_date == date(2026, 9, 5)
    # The subtotal reconciles with the visible lines.
    assert invoice.subtotal.value == 20_000
    assert invoice.subtotal.status == "verified"
    # The tax does not reconcile with subtotal + HST and the printed total.
    assert invoice.hst.value == 5_000
    assert invoice.hst.status == "unverified"
    assert invoice.gross_total.value == 24_000
    assert invoice.gross_total.status == "unverified"
    assert any("amounts-mismatch" in issue.code for issue in result.exceptions)


def test_forced_original_candidate_amounts_are_validated(monkeypatch):
    """When no alternate candidate is available, the chosen result is still
    validated: a readable invoice whose tax does not reconcile is flagged."""
    import caddie_interview.intake as intake

    original_fn = intake._ocr_image_invoice_bytes

    def forced(content):
        # Simulate: no straightened candidate available.
        with __import__("tempfile").TemporaryDirectory() as directory:
            image = Path(directory) / "invoice.img"
            image.write_bytes(content)
            return intake._ocr_psm(image, "3"), None

    monkeypatch.setattr(intake, "_ocr_image_invoice_bytes", forced)

    result = _result()
    invoice = next(item for item in result.invoices if item.invoice_number == "AAH-04970")
    assert invoice.invoice_number == "AAH-04970"
    assert invoice.vendor == "Atlas Animal Health Distribution"
    assert invoice.invoice_date == date(2026, 9, 10)
    assert invoice.hst.status == "unverified"
    assert invoice.gross_total.status == "unverified"
    assert any("amounts-mismatch" in issue.code for issue in result.exceptions)


def _write_obscured_other_tax_fixture(path):
    """Render an invoice whose separate-tax line is visible but its amount is missing."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    page = canvas.Canvas(str(path), pagesize=letter)
    page.drawString(72, 700, "Test Vendor Co")
    page.drawString(72, 680, "Invoice number: TEST-RST")
    page.drawString(72, 660, "Invoice date: September 5, 2026")
    page.drawString(72, 620, "Description Qty Unit price Amount")
    page.drawString(72, 600, "Consulting, hour 2 100.00 200.00")
    page.drawString(72, 580, "Subtotal 200.00")
    page.drawString(72, 560, "HST 13% 26.00")
    page.drawString(72, 540, "Ontario RST 8%")
    page.drawString(72, 520, "Total due $240.00")
    page.save()


def test_visible_other_tax_charge_with_unreadable_amount_is_flagged(tmp_path):
    from caddie_interview.contracts import Scope
    from caddie_interview.intake import load

    packet = tmp_path / "packet"
    (packet / "invoices").mkdir(parents=True)
    _write_obscured_other_tax_fixture(packet / "invoices" / "rst.pdf")
    result = load(packet, Scope("lakeshore", "2026-09"))

    invoice = result.invoices[0]
    assert invoice.invoice_number == "TEST-RST"
    assert invoice.other_tax.value is None
    assert invoice.other_tax.status == "unverified"
    assert "obscured" in invoice.other_tax.reason


def test_intake_counts_documents_as_they_are_checked(tmp_path, monkeypatch):
    from caddie_interview import intake

    folder = tmp_path / "invoices"
    folder.mkdir()
    for name in ("first.pdf", "second.pdf"):
        (folder / name).write_bytes(b"fixture")
    (tmp_path / "notes.txt").write_text("Context only")
    events = []

    def parse(source, scope):
        done = 0 if source.relative_path.endswith("first.pdf") else 1
        assert events[-1] == (f"Extracting invoice {Path(source.relative_path).name}", done, 2)
        return None, None

    monkeypatch.setattr(intake, "_parse_invoice", parse)
    intake.load(tmp_path, SCOPE, progress=lambda *event: events.append(event))
    assert events[-1] == ("Document checks finished", 2, 2)
