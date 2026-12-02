"""Spend review tests.

These tests reproduce the September evidence against fixtures, because the
Intake module (which parses the real files) is owned by another agent. They
pin the review behavior the brief requires:

- Clearwater CDL-06120 keeps its printed totals obscured while booked stays
  $2,884.87 and paid stays $2,384.87, with the $500 difference open for review.
- Contract comparisons keep MedWaste +$25, PawPrint -$170, and Lakeshore rent
  $0 variance before HST, with the signed amendment applied where it exists.
- A prior-period payable is allocated its September payment and excluded from
  current invoiced spend.
- A run with no bank evidence keeps payments GL-only.
"""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from decimal import Decimal

import pytest

from caddie_interview.contracts import (
    BankLine,
    BankMatch,
    BankResult,
    Claim,
    ContractVersion,
    CarryForward,
    Invoice,
    InvoiceLine,
    IntakeResult,
    GLLine,
    Payable,
    Scope,
    Source,
    SourceRef,
)
from caddie_interview.spend import review

SCOPE = Scope("lakeshore", "2026-09")


def _source(relative_path="invoices/example.pdf", role="invoice", content=b"fixture"):
    return Source(sha256(content).hexdigest(), relative_path, role, content)


def _gl_source():
    return _source("GL_Export_Sep2026.xlsx", "gl", b"ledger fixture")


def _ref(source, locator="page 1"):
    return SourceRef(source.id, locator)


def _gl_line(line_id, journal_id, source_code, account_code, account_name,
             counterparty, memo, debit_cents, credit_cents,
             posting_date=date(2026, 9, 8)):
    src = _gl_source()
    return GLLine(
        line_id,
        posting_date,
        journal_id,
        source_code,
        account_code,
        account_name,
        counterparty,
        memo,
        debit_cents,
        credit_cents,
        _ref(src, "General ledger!A12"),
    )


def _ap_journal(journal_id, account_code, account_name, counterparty, memo,
                subtotal_cents, hst_cents, posting_date=date(2026, 9, 8)):
    """Three AP lines for one invoice: expense debit, HST debit, AP credit."""
    lines = []
    for index, (code, name, debit, credit) in enumerate((
        (account_code, account_name, subtotal_cents, 0),
        ("1300", "HST recoverable", hst_cents, 0),
        ("2000", "Accounts payable", 0, subtotal_cents + hst_cents),
    )):
        lines.append(_gl_line(
            f"{journal_id}:{index}", journal_id, "AP", code, name,
            counterparty, memo, debit, credit, posting_date,
        ))
    return lines


def _pmt_journal(journal_id, counterparty, memo, amount_cents,
                 posting_date=date(2026, 9, 29)):
    """Two PMT lines for one payment: AP debit, bank credit."""
    lines = []
    for index, (code, name, debit, credit) in enumerate((
        ("2000", "Accounts payable", amount_cents, 0),
        ("1000", "Operating bank account", 0, amount_cents),
    )):
        lines.append(_gl_line(
            f"{journal_id}:{index}", journal_id, "PMT", code, name,
            counterparty, memo, debit, credit, posting_date,
        ))
    return lines


def _clearwater_invoice():
    src = _source("invoices/IMG_2387.jpg", "invoice", b"clearwater fixture")
    ref = _ref(src, "image, totals area")
    line_amounts = (40_000, 50_000, 70_000, 51_050)
    lines = tuple(
        InvoiceLine(f"Line {index}", Decimal("1"), Decimal("1.00"), amount, ref)
        for index, amount in enumerate(line_amounts)
    )
    return Invoice(
        "invoice:CDL-06120",
        "Clearwater Diagnostics Lab",
        "CDL-06120",
        date(2026, 9, 8),
        None,
        lines,
        Claim("subtotal", None, "unverified", (ref,), "Printed subtotal is obscured"),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", None, "unverified", (ref,), "Other tax not readable"),
        Claim("gross", None, "unverified", (ref,), "Invoice totals are obscured"),
    )


def _clearwater_bank_match(gl_lines):
    bank_src = _source("bank_statements/operating.pdf", "statement", b"statement fixture")
    ref = _ref(bank_src, "page 4, line 12")
    bank_line = BankLine("bank:clear", date(2026, 9, 29), "EFT PAYMENT CLEARWATER DIAGNOSTICS L",
                         -238_487, None, ref)
    match = BankMatch(
        bank_line.id, (gl_lines[-1].id,), -238_487, "verified", None,
        (ref, gl_lines[-1].source),
    )
    return BankResult(matches=(match,), statements=()), bank_line


def _clearwater_intake():
    invoice = _clearwater_invoice()
    ap = _ap_journal("JE-4128", "5020", "Lab fees", "Clearwater Diagnostics Lab",
                     "Invoice CDL-06120", 255_298, 33_189)
    pmt = _pmt_journal("JE-4208", "Clearwater Diagnostics Lab",
                       "EFT, invoice CDL-06120", 238_487)
    return IntakeResult(
        scope=SCOPE,
        sources=(),
        gl_lines=tuple(ap + pmt),
        invoices=(invoice,),
    ), ap, pmt


def test_clearwater_obscured_total_kept_open_with_booked_and_paid():
    data, ap, pmt = _clearwater_intake()
    bank, bank_line = _clearwater_bank_match(pmt)

    result = review(data, bank, CarryForward())

    row = next((item for item in result.register if item.invoice_number == "CDL-06120"), None)
    assert row is not None
    assert row.printed_gross is None or row.printed_gross.status == "unverified"
    assert row.booked_gross.value == 288_487
    assert row.booked_subtotal.value == 255_298
    assert row.booked_hst.value == 33_189
    assert row.paid.value == 238_487
    assert row.paid.status == "verified"
    # Visible lines recalculate to $2,110.50 before tax.
    assert row.calculated_subtotal.value == 211_050
    # Printed and calculated and booked stay separate claims.
    assert row.calculated_gross is not None
    assert row.calculated_gross.value != row.booked_gross.value

    # The obscured total is flagged.
    obscured = [item for item in result.exceptions if item.code == "invoice-total-obscured"]
    assert obscured
    assert obscured[0].subject_id == row.id

    # The $500 booked-vs-paid difference is flagged for review.
    gap = [item for item in result.exceptions if item.code == "payment-vs-booked"]
    assert gap
    assert gap[0].subject_id == row.id


def test_clearwater_payment_is_bank_confirmed_basis():
    data, ap, pmt = _clearwater_intake()
    bank, bank_line = _clearwater_bank_match(pmt)

    result = review(data, bank, CarryForward())

    row = next((item for item in result.register if item.invoice_number == "CDL-06120"), None)
    assert row.allocations
    assert any(allocation.basis == "bank-confirmed" for allocation in row.allocations)


def test_contract_comparisons_use_signed_baseline_and_amendment():
    contract_src = _source("contracts/agreement.pdf", "contract", b"agreement fixture")
    ref = _ref(contract_src, "page 1")

    def version(version_id, vendor, rate, effective, predecessor=None, end=None):
        return ContractVersion(
            "agreement:test", version_id, vendor, SCOPE.clinic_id,
            effective, end, rate, "approved", ref, predecessor,
        )

    contracts = (
        version("medwaste-v1", "MedWaste Solutions Canada", 38_500, date(2024, 6, 1)),
        version("pawprint-v1", "PawPrint Practice Software Ltd.", 145_000, date(2025, 1, 1)),
        version("pawprint-v2", "PawPrint Practice Software Ltd.", 162_000, date(2026, 9, 1),
                predecessor="pawprint-v1"),
        version("lakeshore-v1", "Lakeshore Property Holdings", 600_000, date(2023, 7, 1)),
        version("lakeshore-v2", "Lakeshore Property Holdings", 620_000, date(2026, 7, 1),
                predecessor="lakeshore-v1"),
    )

    def invoice(number, vendor, subtotal, posting=date(2026, 9, 1)):
        return Invoice(
            f"invoice:{number}", vendor, number, posting, None,
            (),
            Claim("subtotal", subtotal, "verified", (ref,)),
            Claim("hst", None, "unverified", (ref,)),
            Claim("other-tax", None, "unverified", (ref,)),
            Claim("gross", subtotal + round(subtotal * 0.13), "verified", (ref,)),
        )

    data = IntakeResult(
        scope=SCOPE,
        gl_lines=(),
        invoices=(
            invoice("MW-05055", "MedWaste Solutions Canada", 41_000),
            invoice("PP-03092", "PawPrint Practice Software Ltd.", 145_000),
            invoice("LPH-07077", "Lakeshore Property Holdings", 620_000),
        ),
        contracts=contracts,
    )

    result = review(data, BankResult(), CarryForward())

    by_vendor = {comparison.vendor: comparison for comparison in result.contract_comparisons}

    medwaste = by_vendor["MedWaste Solutions Canada"]
    assert medwaste.version_id == "medwaste-v1"
    assert medwaste.rate_cents == 38_500
    assert medwaste.variance.value == 2_500
    assert medwaste.invoiced_subtotal.value == 41_000

    pawprint = by_vendor["PawPrint Practice Software Ltd."]
    assert pawprint.version_id == "pawprint-v2"
    assert pawprint.rate_cents == 162_000
    assert pawprint.variance.value == -17_000

    lakeshore = by_vendor["Lakeshore Property Holdings"]
    assert lakeshore.version_id == "lakeshore-v2"
    assert lakeshore.rate_cents == 620_000
    assert lakeshore.variance.value == 0

    # The unsupported MedWaste increase is kept open for review.
    medwaste_exceptions = [item for item in result.exceptions if item.code == "rate-change-unapproved"]
    assert any(item.subject_id == "medwaste-v1" for item in medwaste_exceptions)


def test_prior_payable_is_allocated_and_excluded_from_invoiced_spend():
    tracker_src = _source("Tracking_Workbook_Lakeshore.xlsx", "tracking", b"tracking fixture")
    payable_ref = _ref(tracker_src, "Open payables!A2")

    payable = Payable(
        "payable:lh-02507", "Lakeshore Hydro", "LH-02507",
        date(2026, 8, 14), date(2026, 9, 13), 168_606, payable_ref,
    )
    pmt = _pmt_journal("JE-4132", "Lakeshore Hydro", "EFT, invoice LH-02507", 168_606,
                       posting_date=date(2026, 9, 8))
    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(pmt),
        opening_payables=(payable,),
    )

    result = review(data, BankResult(), CarryForward())

    # The August bill keeps its August invoice date but is excluded from the
    # current invoiced figure; its September payment is still tracked.
    paid_row = next((row for row in result.register if row.invoice_number == "LH-02507"), None)
    assert paid_row is not None
    assert paid_row.invoice_date.month == 8
    assert paid_row.paid.value == 168_606
    assert paid_row.allocations
    assert paid_row.allocations[0].payable_id == "payable:lh-02507"
    assert paid_row.allocations[0].amount_cents == 168_606
    assert result.ending_payables == ()

    invoiced = next(figure for figure in result.report_figures if figure.id == "invoiced")
    assert invoiced.value == 0


def test_prior_payable_keeps_unpaid_balance_in_ending_payables():
    tracker_src = _source("Tracking_Workbook_Lakeshore.xlsx", "tracking", b"tracking fixture")
    payable_ref = _ref(tracker_src, "Open payables!A2")

    payable = Payable(
        "payable:lh-02507", "Lakeshore Hydro", "LH-02507",
        date(2026, 8, 14), date(2026, 9, 13), 168_606, payable_ref,
    )
    pmt = _pmt_journal("JE-4132", "Lakeshore Hydro", "EFT, invoice LH-02507", 100_000,
                       posting_date=date(2026, 9, 8))
    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(pmt),
        opening_payables=(payable,),
    )

    result = review(data, BankResult(), CarryForward())

    assert len(result.ending_payables) == 1
    assert result.ending_payables[0].outstanding_cents == 68_606


def test_no_bank_evidence_keeps_payments_gl_only():
    invoice = Invoice(
        "invoice:CDL-06128", "Clearwater Diagnostics Lab", "CDL-06128",
        date(2026, 9, 10), None,
        (InvoiceLine("Lab work", Decimal("1"), Decimal("21.755"), 217_550, _ref(_source())),),
        Claim("subtotal", 217_550, "verified", (_ref(_source()),)),
        Claim("hst", 28_282, "verified", (_ref(_source()),)),
        Claim("other-tax", None, "unverified", (_ref(_source()),)),
        Claim("gross", 245_832, "verified", (_ref(_source()),)),
    )
    ap = _ap_journal("JE-4140", "5020", "Lab fees", "Clearwater Diagnostics Lab",
                     "Invoice CDL-06128", 217_550, 28_282, posting_date=date(2026, 9, 10))
    pmt = _pmt_journal("JE-4177", "Clearwater Diagnostics Lab",
                       "EFT, invoice CDL-06128", 245_832, posting_date=date(2026, 9, 18))
    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap + pmt),
        invoices=(invoice,),
    )

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "CDL-06128")
    assert row.paid.value == 245_832
    assert row.paid.status == "verified"
    assert row.allocations
    assert all(allocation.basis == "GL-only" for allocation in row.allocations)


def test_booked_expense_without_invoice_is_kept_as_exception_not_invoiced():
    ap = _ap_journal("JE-4136", "6300", "Repairs and maintenance", "QF Plumbing",
                     "Emergency drain repair, treatment room 2 (invoice to follow)",
                     127_500, 16_575, posting_date=date(2026, 9, 9))
    pmt = _pmt_journal("JE-4137", "QF Plumbing", "EFT, emergency repair", 144_075,
                       posting_date=date(2026, 9, 9))
    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap + pmt),
        invoices=(),
    )

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.vendor == "QF Plumbing")
    assert row.invoice_number is None
    assert row.booked_gross.value == 144_075
    assert row.paid.value == 144_075

    invoiced = next(figure for figure in result.report_figures if figure.id == "invoiced")
    assert invoiced.value == 0

    invoice_pending = [item for item in result.exceptions if item.code == "invoice-pending"]
    assert invoice_pending
    assert invoice_pending[0].subject_id == row.id


def _harbour_insurance_fixture():
    """Harbour Insurance Brokers: HST-exempt, other tax $176.80."""
    src = _source("invoices/HIB-07689.pdf", "invoice", b"harbour fixture")
    ref = _ref(src, "page 1, lines")
    invoice = Invoice(
        "invoice:HIB-07689",
        "Harbour Insurance Brokers",
        "HIB-07689",
        date(2026, 9, 2),
        None,
        (InvoiceLine("Commercial property and liability", Decimal("1"), Decimal("2210.00"), 221_000, ref),),
        Claim("subtotal", 221_000, "verified", (ref,)),
        Claim("hst", 0, "verified", (ref,)),
        Claim("other-tax", 17_680, "verified", (ref,)),
        Claim("gross", 238_680, "verified", (ref,)),
    )
    ap = [_gl_line("JE-4110:0", "JE-4110", "AP", "6600", "Insurance",
                   "Harbour Insurance Brokers", "Invoice HIB-07689", 238_680, 0,
                   posting_date=date(2026, 9, 2)),
          _gl_line("JE-4110:1", "JE-4110", "AP", "2000", "Accounts payable",
                   "Harbour Insurance Brokers", "Invoice HIB-07689", 0, 238_680,
                   posting_date=date(2026, 9, 2))]
    return IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap),
        invoices=(invoice,),
    ), invoice


def test_harbour_insurance_uses_exempt_tax_evidence_for_calculated_gross():
    data, invoice = _harbour_insurance_fixture()

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "HIB-07689")
    # HST-exempt: 0 HST + the verified $176.80 other tax.
    assert row.calculated_gross.value == 238_680
    assert row.calculated_gross.status == "verified"


def test_clearwater_is_carried_as_unpaid_ending_payable():
    data, ap, pmt = _clearwater_intake()
    bank, bank_line = _clearwater_bank_match(pmt)

    result = review(data, bank, CarryForward())

    payable = next((item for item in result.ending_payables if item.invoice_number == "CDL-06120"), None)
    assert payable is not None
    assert payable.vendor == "Clearwater Diagnostics Lab"
    assert payable.invoice_date == date(2026, 9, 8)
    # $2,884.87 booked less $2,384.87 paid = $500.00 unresolved.
    assert payable.outstanding_cents == 50_000


def test_bank_confirmed_allocation_cites_bank_statement_reference():
    data, ap, pmt = _clearwater_intake()
    bank, bank_line = _clearwater_bank_match(pmt)

    result = review(data, bank, CarryForward())

    row = next((item for item in result.register if item.invoice_number == "CDL-06120"), None)
    assert row.allocations
    allocation = row.allocations[0]
    assert allocation.basis == "bank-confirmed"
    bank_ref = next((ref for ref in allocation.refs if ref.locator == "page 4, line 12"), None)
    assert bank_ref is not None


def test_split_payment_keeps_the_split_unverified():
    src = _source("invoices/split.pdf", "invoice", b"split fixture")
    ref = _ref(src, "page 1")

    def invoice(number, vendor, subtotal):
        return Invoice(
            f"invoice:{number}", vendor, number, date(2026, 9, 4), None,
            (InvoiceLine("Work", Decimal("1"), Decimal("1.00"), subtotal, ref),),
            Claim("subtotal", subtotal, "verified", (ref,)),
            Claim("hst", None, "unverified", (ref,)),
            Claim("other-tax", None, "unverified", (ref,)),
            Claim("gross", subtotal, "verified", (ref,)),
        )

    a = invoice("AAH-1001", "Atlas Animal Health Distribution", 100_000)
    b = invoice("AAH-1002", "Atlas Animal Health Distribution", 150_000)

    ap_a = _ap_journal("JE-A", "5010", "Medical supplies", "Atlas Animal Health Distribution",
                       "Invoice AAH-1001", 100_000, 0)
    ap_b = _ap_journal("JE-B", "5010", "Medical supplies", "Atlas Animal Health Distribution",
                       "Invoice AAH-1002", 150_000, 0)
    pmt = _pmt_journal("JE-SPLIT", "Atlas Animal Health Distribution",
                       "EFT, invoices AAH-1001 and AAH-1002", 250_000)

    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap_a + ap_b + pmt),
        invoices=(a, b),
    )

    result = review(data, BankResult(), CarryForward())

    row_a = next(item for item in result.register if item.invoice_number == "AAH-1001")
    row_b = next(item for item in result.register if item.invoice_number == "AAH-1002")

    # A split payment without per-invoice amounts stays unverified.
    assert row_a.allocations
    assert all(allocation.status == "unverified" for allocation in row_a.allocations)
    assert all(allocation.status == "unverified" for allocation in row_b.allocations)
    assert row_a.paid.status == "unverified"
    assert row_b.paid.status == "unverified"
    # The split is still recorded, not guessed as verified.
    assert row_a.paid.value == 100_000
    assert row_b.paid.value == 150_000


def _split_batch_fixture(payment_cents, bill_a=100_000, bill_b=150_000):
    src = _source("invoices/split.pdf", "invoice", b"split fixture")
    ref = _ref(src, "page 1")

    def invoice(number, subtotal):
        return Invoice(
            f"invoice:{number}", "Atlas Animal Health Distribution", number, date(2026, 9, 4), None,
            (InvoiceLine("Work", Decimal("1"), Decimal("1.00"), subtotal, ref),),
            Claim("subtotal", subtotal, "verified", (ref,)),
            Claim("hst", None, "unverified", (ref,)),
            Claim("other-tax", None, "unverified", (ref,)),
            Claim("gross", subtotal, "verified", (ref,)),
        )

    a = invoice("AAH-1001", bill_a)
    b = invoice("AAH-1002", bill_b)

    ap_a = _ap_journal("JE-A", "5010", "Medical supplies", "Atlas Animal Health Distribution",
                       "Invoice AAH-1001", bill_a, 0)
    ap_b = _ap_journal("JE-B", "5010", "Medical supplies", "Atlas Animal Health Distribution",
                       "Invoice AAH-1002", bill_b, 0)
    pmt = _pmt_journal("JE-SPLIT", "Atlas Animal Health Distribution",
                       "EFT, invoices AAH-1001 and AAH-1002", payment_cents)

    return IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap_a + ap_b + pmt),
        invoices=(a, b),
    )


def test_partial_batch_does_not_reduce_individual_payable_balances():
    # Payment covers only part of the two bills' supported outstanding.
    data = _split_batch_fixture(150_000, bill_a=100_000, bill_b=150_000)

    result = review(data, BankResult(), CarryForward())

    payable_a = next((item for item in result.ending_payables if item.invoice_number == "AAH-1001"), None)
    payable_b = next((item for item in result.ending_payables if item.invoice_number == "AAH-1002"), None)
    assert payable_a is not None
    assert payable_b is not None
    # The estimated split is not treated as payment against either bill.
    assert payable_a.outstanding_cents == 100_000
    assert payable_b.outstanding_cents == 150_000


def test_batch_exact_cover_clears_the_named_bills():
    # Payment exactly covers the two bills' supported outstanding.
    data = _split_batch_fixture(250_000, bill_a=100_000, bill_b=150_000)

    result = review(data, BankResult(), CarryForward())

    assert not [item for item in result.ending_payables
                if item.invoice_number in ("AAH-1001", "AAH-1002")]


def test_calculated_gross_is_unverified_without_invoice_specific_tax_evidence():
    data, ap, pmt = _clearwater_intake()

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "CDL-06120")
    # The 13% fallback is an estimate; it is not verified without tax evidence.
    assert row.calculated_gross.value == 238_487
    assert row.calculated_gross.status == "unverified"


def test_payment_naming_two_invoices_with_one_resolution_stays_open():
    src = _source("invoices/mixed.pdf", "invoice", b"mixed fixture")
    ref = _ref(src, "page 1")

    def invoice(number, subtotal):
        return Invoice(
            f"invoice:{number}", "Atlas Animal Health Distribution", number, date(2026, 9, 4), None,
            (InvoiceLine("Work", Decimal("1"), Decimal("1.00"), subtotal, ref),),
            Claim("subtotal", subtotal, "verified", (ref,)),
            Claim("hst", None, "unverified", (ref,)),
            Claim("other-tax", None, "unverified", (ref,)),
            Claim("gross", subtotal, "verified", (ref,)),
        )

    known = invoice("AAH-1001", 100_000)
    ap = _ap_journal("JE-A", "5010", "Medical supplies", "Atlas Animal Health Distribution",
                     "Invoice AAH-1001", 100_000, 0)
    pmt = _pmt_journal("JE-MIX", "Atlas Animal Health Distribution",
                       "EFT, invoices AAH-1001 and AAH-9999", 250_000)

    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap + pmt),
        invoices=(known,),
    )

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "AAH-1001")
    # The full payment is not applied to the one known invoice.
    assert row.allocations == ()
    assert row.paid is None
    # The known invoice stays open rather than being paid by the unknown half.
    payable = next((item for item in result.ending_payables if item.invoice_number == "AAH-1001"), None)
    assert payable is not None
    assert payable.outstanding_cents == 100_000
    # The unresolved allocation is kept open for review.
    exception = next((item for item in result.exceptions if item.code == "batch-unsupported"), None)
    assert exception is not None
    assert exception.subject_id == row.id


def test_batch_exact_cover_clears_opening_payables_too():
    tracker_src = _source("Tracking_Workbook_Lakeshore.xlsx", "tracking", b"tracking fixture")
    payable_ref = _ref(tracker_src, "Open payables!A2")
    payable = Payable(
        "payable:lh-02507", "Lakeshore Hydro", "LH-02507",
        date(2026, 8, 14), date(2026, 9, 13), 168_606, payable_ref,
    )
    src = _source("invoices/current.pdf", "invoice", b"current fixture")
    ref = _ref(src, "page 1")
    current = Invoice(
        "invoice:AAH-1001", "Atlas Animal Health Distribution", "AAH-1001", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("1.00"), 100_000, ref),),
        Claim("subtotal", 100_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,)),
        Claim("other-tax", None, "unverified", (ref,)),
        Claim("gross", 100_000, "verified", (ref,)),
    )
    ap = _ap_journal("JE-A", "5010", "Medical supplies", "Atlas Animal Health Distribution",
                     "Invoice AAH-1001", 100_000, 0)
    pmt = _pmt_journal("JE-BATCH", "Atlas Animal Health Distribution",
                       "EFT, invoices LH-02507 and AAH-1001", 268_606)

    data = IntakeResult(
        scope=SCOPE,
        gl_lines=tuple(ap + pmt),
        invoices=(current,),
        opening_payables=(payable,),
    )

    result = review(data, BankResult(), CarryForward())

    # The batch exactly covers both named bills; both are cleared.
    assert not [item for item in result.ending_payables if item.invoice_number in ("LH-02507", "AAH-1001")]


def test_clearwater_uses_structured_rate_for_calculated_gross():
    data, ap, pmt = _clearwater_intake()
    invoice = data.invoices[0]
    rate_ref = SourceRef(invoice.lines[0].source.source_id, "page 1, tax")
    invoice = replace(
        invoice,
        hst_rate=Claim("hst-rate:CDL-06120", Decimal("13"), "verified", (rate_ref,)),
    )
    data = replace(data, invoices=(invoice,))
    bank, bank_line = _clearwater_bank_match(pmt)

    result = review(data, bank, CarryForward())

    row = next(item for item in result.register if item.invoice_number == "CDL-06120")
    # Decimal("13") points applied to $2,110.50 gives $2,384.87 after rounding.
    assert row.calculated_gross.value == 238_487
    # The other tax area is unreadable, so the gross is not verified.
    assert row.calculated_gross.status == "unverified"
    assert any(ref.locator == "page 1, tax" for ref in row.calculated_gross.refs)
    # The printed gross stays obscured.
    assert row.printed_gross.value is None
    assert row.printed_gross.status == "unverified"
    # The $500 stays a booked residual under review.
    gap = next((item for item in result.exceptions if item.code == "payment-vs-booked"), None)
    assert gap is not None
    assert "booked residual under review" in gap.message


def test_verified_other_tax_does_not_short_circuit_the_rate_calculation():
    src = _source("invoices/rate-check.pdf", "invoice", b"rate fixture")
    ref = _ref(src, "page 1")
    rate_ref = _ref(src, "page 1, tax")
    invoice = Invoice(
        "invoice:RATE-1", "Example Vendor", "RATE-1", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("100.00"), 10_000, ref),),
        Claim("subtotal", 10_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", 100, "verified", (ref,)),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
        Claim("hst-rate", Decimal("13"), "verified", (rate_ref,)),
    )
    data = IntakeResult(scope=SCOPE, gl_lines=(), invoices=(invoice,))

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "RATE-1")
    # HST calculated from the verified printed rate + verified other tax.
    assert row.calculated_gross.value == 11_400
    assert row.calculated_gross.status == "verified"
    assert any(ref_.locator == "page 1, tax" for ref_ in row.calculated_gross.refs)


def test_missing_other_tax_keeps_gross_verified_from_rate_only():
    src = _source("invoices/rate-only.pdf", "invoice", b"rate fixture")
    ref = _ref(src, "page 1")
    rate_ref = _ref(src, "page 1, tax")
    invoice = Invoice(
        "invoice:RATE-2", "Example Vendor", "RATE-2", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("100.00"), 10_000, ref),),
        Claim("subtotal", 10_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", 0, "verified", (ref,)),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
        Claim("hst-rate", Decimal("13"), "verified", (rate_ref,)),
    )
    data = IntakeResult(scope=SCOPE, gl_lines=(), invoices=(invoice,))

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "RATE-2")
    # HST from the verified rate; other tax supported absent (0).
    assert row.calculated_gross.value == 11_300
    assert row.calculated_gross.status == "verified"


def test_unverified_rate_keeps_gross_unverified_even_with_verified_other_tax():
    src = _source("invoices/bad-rate.pdf", "invoice", b"rate fixture")
    ref = _ref(src, "page 1")
    invoice = Invoice(
        "invoice:RATE-3", "Example Vendor", "RATE-3", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("100.00"), 10_000, ref),),
        Claim("subtotal", 10_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", 100, "verified", (ref,)),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
        Claim("hst-rate", Decimal("13"), "unverified", (ref,), "Printed rate is not confirmed"),
    )
    data = IntakeResult(scope=SCOPE, gl_lines=(), invoices=(invoice,))

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "RATE-3")
    assert row.calculated_gross.value == 11_400
    assert row.calculated_gross.status == "unverified"


def test_other_tax_present_but_unreadable_keeps_gross_unverified():
    src = _source("invoices/unreadable-other-tax.pdf", "invoice", b"fixture")
    ref = _ref(src, "page 1")
    rate_ref = _ref(src, "page 1, tax")
    invoice = Invoice(
        "invoice:RST-1", "Example Vendor", "RST-1", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("100.00"), 10_000, ref),),
        Claim("subtotal", 10_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", None, "unverified", (ref,), "Ontario RST printed; amount obscured"),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
        Claim("hst-rate", Decimal("13"), "verified", (rate_ref,)),
    )
    data = IntakeResult(scope=SCOPE, gl_lines=(), invoices=(invoice,))

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "RST-1")
    # HST is calculated from the verified rate, but the unreadable other tax
    # keeps the gross unverified.
    assert row.calculated_gross.value == 11_300
    assert row.calculated_gross.status == "unverified"


def test_other_tax_absent_keeps_gross_verified_from_rate():
    src = _source("invoices/absent-other-tax.pdf", "invoice", b"fixture")
    ref = _ref(src, "page 1")
    rate_ref = _ref(src, "page 1, tax")
    invoice = Invoice(
        "invoice:RST-2", "Example Vendor", "RST-2", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("100.00"), 10_000, ref),),
        Claim("subtotal", 10_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", 0, "verified", (ref,)),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
        Claim("hst-rate", Decimal("13"), "verified", (rate_ref,)),
    )
    data = IntakeResult(scope=SCOPE, gl_lines=(), invoices=(invoice,))

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "RST-2")
    assert row.calculated_gross.value == 11_300
    assert row.calculated_gross.status == "verified"


def test_legacy_record_with_unknown_other_tax_stays_unverified():
    src = _source("invoices/legacy.pdf", "invoice", b"legacy fixture")
    ref = _ref(src, "page 1")
    invoice = Invoice(
        "invoice:LEG-1", "Example Vendor", "LEG-1", date(2026, 9, 4), None,
        (InvoiceLine("Work", Decimal("1"), Decimal("100.00"), 10_000, ref),),
        Claim("subtotal", 10_000, "verified", (ref,)),
        Claim("hst", None, "unverified", (ref,), "Printed HST is obscured"),
        Claim("other-tax", None, "unverified", (ref,), "Other tax not readable"),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
    )
    data = IntakeResult(scope=SCOPE, gl_lines=(), invoices=(invoice,))

    result = review(data, BankResult(), CarryForward())

    row = next(item for item in result.register if item.invoice_number == "LEG-1")
    # Legacy record: no structured rate, no readable other tax — the 13%
    # fallback stays unverified.
    assert row.calculated_gross.value == 11_300
    assert row.calculated_gross.status == "unverified"
