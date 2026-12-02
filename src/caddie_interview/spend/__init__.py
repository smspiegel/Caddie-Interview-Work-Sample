"""Invoice and contract review for the month-end close.

Recomputes printed, calculated, booked, and paid amounts as separate claims,
selects the applicable approved contract version for the billing period, and
tracks opening and ending payables. Bank-confirmed and GL-only payments stay
distinguishable. Missing or obscured evidence is kept as an exception instead
of being invented.
"""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from ..contracts import (
    Allocation,
    BankResult,
    Claim,
    ContractComparison,
    ContractVersion,
    CarryForward,
    ExceptionItem,
    Invoice,
    IntakeResult,
    Payable,
    RegisterRow,
    ReportFigure,
    SourceRef,
    SpendResult,
)

_HST_RATE = Decimal("0.13")
_INVOICE_NUMBER_RE = re.compile(r"invoice\s+([A-Za-z]{2,}-[0-9]+)", re.IGNORECASE)
_ALL_INVOICE_NUMBER_RE = re.compile(r"\b([A-Za-z]{2,}-[0-9]+)\b")


def _normalize_vendor(name):
    if not name:
        return ""
    return " ".join(name.strip().rstrip(".").casefold().split())


def _normalize_number(number):
    if not number:
        return ""
    return number.strip().upper()


def review(data: IntakeResult, bank: BankResult, carry: CarryForward) -> SpendResult:
    contracts = {version.version_id: version for version in (*carry.contracts, *data.contracts)}
    bank_confirmed = _bank_confirmed_refs(bank)

    ap_journals = _group_by_journal(data.gl_lines, "AP")
    pmt_journals = _group_by_journal(data.gl_lines, "PMT")

    invoices_by_number = {_normalize_number(invoice.invoice_number): invoice for invoice in data.invoices}
    ap_by_number = _classify_ap_journals(ap_journals, invoices_by_number)

    rows: list[RegisterRow] = []
    invoice_rows: dict[str, RegisterRow] = {}
    for invoice in data.invoices:
        number = _normalize_number(invoice.invoice_number)
        row = _invoice_row(invoice, ap_by_number.get(number))
        rows.append(row)
        invoice_rows[number] = row

    for journal_id, lines in ap_journals.items():
        number = _normalize_number(_memo_invoice_number(lines[0].memo))
        if number and number in ap_by_number:
            continue
        rows.append(_expense_row(journal_id, lines))

    openings = carry.open_payables + data.opening_payables
    payable_rows: list[RegisterRow] = []
    for payable in openings:
        row = _payable_row(payable)
        rows.append(row)
        payable_rows.append(row)

    allocations_by_index, allocation_exceptions = _allocate_payments(
        pmt_journals, rows, invoice_rows, payable_rows, bank_confirmed,
    )

    final_rows: list[RegisterRow] = []
    for index, row in enumerate(rows):
        allocations = tuple(allocations_by_index.get(index, ()))
        if allocations:
            paid_total = sum(allocation.amount_cents for allocation in allocations)
            status = "verified" if all(allocation.status == "verified" for allocation in allocations) else "unverified"
            paid = Claim(
                f"{row.id}:paid", paid_total, status,
                _unique_refs(ref for allocation in allocations for ref in allocation.refs),
            )
            row = replace(row, paid=paid, allocations=allocations)
        final_rows.append(row)

    ending_payables = _ending_payables(openings, allocations_by_index, final_rows, data.scope, data.invoices)

    comparisons, comparison_exceptions = _contract_comparisons(
        contracts, final_rows, data.scope,
    )

    figures = _report_figures(final_rows, data.scope, comparisons)

    exceptions = list(comparison_exceptions)
    exceptions.extend(allocation_exceptions)
    exceptions.extend(_row_exceptions(final_rows))

    return SpendResult(
        register=tuple(final_rows),
        contract_comparisons=tuple(comparisons),
        opening_payables=openings,
        ending_payables=tuple(ending_payables),
        report_figures=tuple(figures),
        exceptions=tuple(exceptions),
    )


# -----------------------------------------------------------------------------
# Bank-confirmed evidence
# -----------------------------------------------------------------------------

def _bank_confirmed_refs(bank: BankResult) -> dict[str, SourceRef]:
    """Map each bank-confirmed GL row to the bank statement reference."""
    refs: dict[str, SourceRef] = {}
    for match in bank.matches:
        if match.status != "verified":
            continue
        bank_ref = match.refs[0] if match.refs else None
        if bank_ref is None:
            continue
        for gl_id in match.gl_row_ids:
            refs[gl_id] = bank_ref
    return refs


# -----------------------------------------------------------------------------
# Journal grouping and classification
# -----------------------------------------------------------------------------

def _group_by_journal(lines, source_code):
    grouped: dict[str, list] = {}
    for line in lines:
        if line.source_code != source_code:
            continue
        grouped.setdefault(line.journal_id, []).append(line)
    return grouped


def _memo_invoice_number(memo):
    if not memo:
        return None
    match = _INVOICE_NUMBER_RE.search(memo)
    return match.group(1).upper() if match else None


def _extract_invoice_numbers(memo):
    if not memo:
        return []
    return [match.upper() for match in _ALL_INVOICE_NUMBER_RE.findall(memo)]


def _classify_ap_journals(ap_journals, invoices_by_number):
    ap_by_number = {}
    for lines in ap_journals.values():
        number = _normalize_number(_memo_invoice_number(lines[0].memo))
        if number and number in invoices_by_number:
            ap_by_number[number] = lines
    return ap_by_number


def _expense_account(lines):
    for line in lines:
        if line.account_code not in {"1300", "2000"} and line.debit_cents > 0:
            return line
    return None


def _booked(lines):
    subtotal = 0
    hst = 0
    gross = 0
    expense = _expense_account(lines)
    if expense is not None:
        subtotal += expense.debit_cents
    for line in lines:
        if line.account_code == "1300":
            hst += line.debit_cents
        elif line.account_code == "2000":
            gross += line.credit_cents
    if gross == 0:
        gross = subtotal + hst
    return subtotal, hst, gross


def _category(lines):
    expense = _expense_account(lines)
    if expense is None:
        return "Unknown"
    return f"{expense.account_code} {expense.account_name}".strip()


def _pmt_amount(lines):
    return sum(line.debit_cents for line in lines if line.account_code == "2000")


def _unique_refs(refs):
    seen = set()
    out = []
    for ref in refs:
        if ref is None:
            continue
        key = (ref.source_id, ref.locator)
        if key in seen:
            continue
        seen.add(key)
        out.append(ref)
    return tuple(out)


def _best_subtotal(row):
    for claim in (row.printed_subtotal, row.calculated_subtotal, row.booked_subtotal):
        if claim is not None and claim.value is not None:
            return claim
    return None


# -----------------------------------------------------------------------------
# Register row builders
# -----------------------------------------------------------------------------



def _calculated_gross(invoice, subtotal, line_ref):
    """Recalculate the gross from the invoice's own tax evidence.

    Resolves HST and other tax separately. Keeps verified printed amounts,
    calculates missing HST from the verified printed rate where available,
    and verifies the gross only when every required component is supported.
    """
    hst_claim = invoice.hst
    hst_value = hst_claim.value if hst_claim is not None and hst_claim.value is not None else None
    other_claim = invoice.other_tax
    other_tax_value = other_claim.value if other_claim is not None and other_claim.value is not None else None
    hst_verified = hst_claim is not None and hst_claim.value is not None and hst_claim.status == "verified"
    other_tax_verified = other_claim is not None and other_claim.value is not None and other_claim.status == "verified"

    # Resolve the HST component.
    hst = 0
    hst_supported = False
    hst_refs: list = []
    hst_reason = None
    if hst_verified:
        hst = hst_value
        hst_supported = True
        hst_refs = list(hst_claim.refs if hst_claim is not None else ())
    else:
        rate_claim = getattr(invoice, "hst_rate", None)
        if rate_claim is not None and rate_claim.value is not None and rate_claim.status == "verified":
            try:
                rate = rate_claim.value / Decimal(100)
            except InvalidOperation:
                rate = None
            if rate is not None and rate > 0:
                hst = int((Decimal(subtotal) * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
                hst_supported = True
                hst_refs = list(rate_claim.refs)
                hst_reason = "Printed totals are obscured; calculated gross uses the invoice's printed HST rate"
        if not hst_supported:
            # No invoice-specific rate evidence: fall back to the printed 13%.
            hst = int((Decimal(subtotal) * _HST_RATE).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            hst_reason = "Printed tax evidence is obscured; calculated gross uses the printed 13% HST rate"

    # Resolve the other-tax component.
    other_tax = 0
    other_tax_supported = False
    other_tax_refs: list = []
    other_tax_unknown = False
    if other_tax_verified:
        # Readable amount, or a supported absence (verified 0).
        other_tax = other_tax_value
        other_tax_supported = True
        other_tax_refs = list(other_claim.refs if other_claim is not None else ())
    elif other_claim is not None:
        # A charge may be present but its amount is unknown (unreadable or
        # unreconciling), so the gross stays unverified.
        other_tax_unknown = True

    gross = subtotal + hst + other_tax
    refs = _unique_refs((*line_ref, *hst_refs, *other_tax_refs))
    reason = hst_reason
    if other_tax_unknown:
        reason = "; ".join(part for part in (reason, "Other tax may be present but its amount is unknown") if part)
    status = "verified" if (hst_supported and other_tax_supported) else "unverified"
    return Claim(f"{invoice.id}:calculated-gross", gross, status, refs, reason)


def _invoice_row(invoice: Invoice, ap_lines: list | None) -> RegisterRow:
    vendor = invoice.vendor
    if ap_lines and ap_lines[0].counterparty:
        vendor = ap_lines[0].counterparty
    refs = _unique_refs(ref for claim in (
        invoice.subtotal, invoice.hst, invoice.other_tax, invoice.gross_total,
    ) for ref in claim.refs)
    refs = _unique_refs((*refs, *(line.source for line in invoice.lines)))

    line_amounts = []
    for line in invoice.lines:
        amount = line.amount_cents
        if amount is None and line.quantity is not None and line.unit_price is not None:
            amount = int((line.quantity * line.unit_price * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        if amount is not None:
            line_amounts.append(amount)

    calculated_subtotal = None
    calculated_gross = None
    if line_amounts:
        subtotal = sum(line_amounts)
        line_ref = _unique_refs(line.source for line in invoice.lines)[:1] or (SourceRef("unknown", "page 1"),)
        calculated_subtotal = Claim(f"{invoice.id}:calculated-subtotal", subtotal, "verified", line_ref)
        calculated_gross = _calculated_gross(invoice, subtotal, line_ref)

    booked_subtotal = None
    booked_hst = None
    booked_gross = None
    posting_date = None
    gl_refs = ()
    if ap_lines:
        posting_date = ap_lines[0].posting_date
        subtotal, hst, gross = _booked(ap_lines)
        gl_refs = _unique_refs(line.source for line in ap_lines)
        booked_subtotal = Claim(f"{invoice.id}:booked-subtotal", subtotal, "verified", gl_refs)
        booked_hst = Claim(f"{invoice.id}:booked-hst", hst, "verified", gl_refs)
        booked_gross = Claim(f"{invoice.id}:booked-gross", gross, "verified", gl_refs)

    refs = _unique_refs((*refs, *gl_refs))

    return RegisterRow(
        invoice.id,
        vendor,
        invoice.invoice_number,
        invoice.id,
        posting_date,
        invoice.invoice_date,
        _category(ap_lines) if ap_lines else "Unknown",
        printed_subtotal=invoice.subtotal,
        printed_hst=invoice.hst,
        printed_other_tax=invoice.other_tax,
        printed_gross=invoice.gross_total,
        calculated_subtotal=calculated_subtotal,
        calculated_gross=calculated_gross,
        booked_subtotal=booked_subtotal,
        booked_hst=booked_hst,
        booked_gross=booked_gross,
        refs=refs,
        gl_row_ids=tuple(line.id for line in (ap_lines or ())),
    )


def _expense_row(journal_id: str, lines: list) -> RegisterRow:
    row_id = f"booked:{journal_id}"
    subtotal, hst, gross = _booked(lines)
    gl_refs = _unique_refs(line.source for line in lines)
    posting_date = lines[0].posting_date

    return RegisterRow(
        row_id,
        lines[0].counterparty or "Unknown",
        None,
        None,
        posting_date,
        None,
        _category(lines),
        booked_subtotal=Claim(f"{row_id}:booked-subtotal", subtotal, "verified", gl_refs),
        booked_hst=Claim(f"{row_id}:booked-hst", hst, "verified", gl_refs),
        booked_gross=Claim(f"{row_id}:booked-gross", gross, "verified", gl_refs),
        refs=gl_refs,
        gl_row_ids=tuple(line.id for line in lines),
    )


def _payable_row(payable: Payable) -> RegisterRow:
    refs = _unique_refs((payable.source,))
    return RegisterRow(
        payable.id,
        payable.vendor,
        payable.invoice_number,
        None,
        None,
        payable.invoice_date,
        "Unknown",
        printed_gross=Claim(f"{payable.id}:printed-gross", payable.outstanding_cents, "verified", refs),
        refs=refs,
    )


# -----------------------------------------------------------------------------
# Payment allocation
# -----------------------------------------------------------------------------

def _allocate_payments(pmt_journals, rows, invoice_rows, payable_rows, bank_confirmed):
    index_by_id = {id(row): index for index, row in enumerate(rows)}
    allocations_by_index: dict[int, list[Allocation]] = {}

    def targets_for(lines):
        memo = lines[0].memo or ""
        numbers = [_normalize_number(number) for number in _extract_invoice_numbers(memo)]
        targets: list[tuple[int, str]] = []
        for number in numbers:
            row = invoice_rows.get(number)
            if row is not None:
                targets.append((index_by_id[id(row)], row.invoice_id or row.id))
                continue
            payable = next((pay for pay in payable_rows if _normalize_number(pay.invoice_number or "") == number), None)
            if payable is not None:
                targets.append((index_by_id[id(payable)], payable.id))
        if not targets and not numbers:
            counterparty = lines[0].counterparty
            if counterparty:
                for index, row in enumerate(rows):
                    if row.invoice_id is None and row.invoice_number is None and _normalize_vendor(row.vendor) == _normalize_vendor(counterparty):
                        targets.append((index, row.id))
                        break
        return targets, len(numbers)

    def bank_ref_for(lines):
        return next((bank_confirmed[line.id] for line in lines if line.id in bank_confirmed), None)

    def refs_for(lines, bank_ref):
        return _unique_refs(
            ref for line in lines for ref in (line.source, bank_ref) if ref is not None
        )

    def bank_basis(lines, bank_ref):
        return "bank-confirmed" if bank_ref is not None else "GL-only"

    prepared = []
    exceptions: list[ExceptionItem] = []
    for lines in pmt_journals.values():
        amount = _pmt_amount(lines)
        if amount <= 0:
            continue
        targets, named_count = targets_for(lines)
        if named_count > 1 and len(targets) < named_count:
            # The payment names bills we cannot fully resolve: leave it open
            # for review rather than guess a split.
            if targets:
                known_id = targets[0][1]
                exceptions.append(ExceptionItem(
                    f"batch-unsupported:{known_id}",
                    known_id,
                    "batch-unsupported",
                    "Payment names multiple invoices but only one resolves; left open for review",
                    _unique_refs(line.source for line in lines),
                ))
            continue
        if not targets:
            # Reference does not support an invoice or payable match: leave the
            # payment unallocated rather than guess.
            continue
        prepared.append((lines, amount, targets))

    # Single-reference payments are verified; a batch across several bills is
    # an estimate until invoice-level amounts support it.
    verified_paid: dict[str, int] = {}
    split_batches = []
    for lines, amount, targets in prepared:
        if len(targets) == 1:
            index, payable_id = targets[0]
            bank_ref = bank_ref_for(lines)
            allocations_by_index.setdefault(index, []).append(Allocation(
                payment_id=lines[0].id,
                payable_id=payable_id,
                date=lines[0].posting_date,
                amount_cents=amount,
                status="verified",
                refs=refs_for(lines, bank_ref),
                basis=bank_basis(lines, bank_ref),
            ))
            verified_paid[payable_id] = verified_paid.get(payable_id, 0) + amount
        else:
            split_batches.append((lines, amount, targets))

    # Estimated partial-batch shares are recorded but never treated as verified
    # payment. The base is the remaining supported outstanding of each bill.
    for lines, amount, targets in split_batches:
        bases = []
        for index, payable_id in targets:
            row = rows[index]
            gross = _row_gross(row)
            remaining = (gross or 0) - verified_paid.get(payable_id, 0)
            bases.append(max(remaining, 0))
        base_sum = sum(bases)
        bank_ref = bank_ref_for(lines)
        refs = refs_for(lines, bank_ref)
        allocated = 0
        for position, (index, payable_id) in enumerate(targets):
            base = bases[position]
            if base_sum == 0:
                share = amount // len(targets)
                if position == len(targets) - 1:
                    share = amount - allocated
            else:
                share = (amount * base) // base_sum
                if position == len(targets) - 1:
                    share = amount - allocated
            allocated += share
            allocations_by_index.setdefault(index, []).append(Allocation(
                payment_id=lines[0].id,
                payable_id=payable_id,
                date=lines[0].posting_date,
                amount_cents=share,
                status="unverified",
                refs=refs,
                basis=bank_basis(lines, bank_ref),
            ))

    return allocations_by_index, exceptions


def _ending_payables(openings, allocations_by_index, rows, scope, invoices):
    # Verified allocations reduce balances; estimated partial-batch shares do not.
    verified_paid: dict[str, int] = {}
    batches: dict[str, list[Allocation]] = {}
    for allocations in allocations_by_index.values():
        for allocation in allocations:
            if allocation.status == "verified":
                verified_paid[allocation.payable_id] = verified_paid.get(allocation.payable_id, 0) + allocation.amount_cents
            else:
                batches.setdefault(allocation.payment_id, []).append(allocation)

    rows_by_id = {(row.invoice_id or row.id): row for row in rows}

    # A batch can clear the named bills when the payment exactly covers their
    # supported outstanding amounts.
    cleared_ids: set[str] = set()
    for allocations in batches.values():
        named = []
        for allocation in allocations:
            row = rows_by_id.get(allocation.payable_id)
            if row is None:
                continue
            gross = _row_gross(row)
            if gross is None:
                continue
            outstanding = gross - verified_paid.get(allocation.payable_id, 0)
            named.append((row, outstanding))
        if not named:
            continue
        payment_amount = sum(allocation.amount_cents for allocation in allocations)
        supported_sum = sum(outstanding for _, outstanding in named)
        if payment_amount == supported_sum and all(outstanding > 0 for _, outstanding in named):
            for row, _ in named:
                cleared_ids.add(row.invoice_id or row.id)

    ending = []
    for payable in openings:
        if payable.id in cleared_ids:
            continue
        paid = verified_paid.get(payable.id, 0)
        outstanding = payable.outstanding_cents - paid
        if outstanding > 0:
            ending.append(replace(payable, outstanding_cents=outstanding))

    # Carry supported unpaid current invoices into the next close.
    invoices_by_id = {invoice.id: invoice for invoice in invoices}
    for row in rows:
        if row.invoice_id is None:
            continue
        if not _is_current(row, scope):
            continue
        gross = _row_gross(row)
        if gross is None:
            continue
        outstanding = gross - verified_paid.get(row.invoice_id or row.id, 0)
        if outstanding <= 0:
            continue
        if (row.invoice_id or row.id) in cleared_ids:
            continue
        invoice = invoices_by_id.get(row.invoice_id or "")
        ending.append(Payable(
            row.invoice_id or row.id,
            row.vendor,
            row.invoice_number or "",
            row.invoice_date or date.fromisoformat(f"{scope.period}-01"),
            invoice.due_date if invoice is not None else None,
            outstanding,
            _payable_source(row),
        ))
    return ending


def _row_gross(row):
    for claim in (row.booked_gross, row.printed_gross, row.calculated_gross):
        if claim is not None and claim.value is not None:
            return claim.value
    return None


def _payable_source(row):
    return row.refs[0] if row.refs else SourceRef("unknown", "page 1")


# -----------------------------------------------------------------------------
# Contract comparisons
# -----------------------------------------------------------------------------

def _period_bounds(scope):
    start = date.fromisoformat(f"{scope.period}-01")
    last_day = monthrange(start.year, start.month)[1]
    return start, start.replace(day=last_day)


def _is_current(row, scope):
    if row.invoice_date is not None:
        return _is_current_date(row.invoice_date, scope)
    if row.posting_date is not None:
        return _is_current_date(row.posting_date, scope)
    return False


def _is_current_date(value, scope):
    start, end = _period_bounds(scope)
    return start <= value <= end


def _contract_comparisons(contracts, rows, scope):
    by_vendor: dict[str, list[ContractVersion]] = {}
    for version in contracts.values():
        by_vendor.setdefault(version.vendor, []).append(version)

    comparisons = []
    exceptions = []
    start, end = _period_bounds(scope)

    for vendor, versions in by_vendor.items():
        applicable = [
            version for version in versions
            if version.approval_status == "approved"
            and version.effective_date <= start
            and (version.end_date is None or version.end_date >= end)
        ]
        if not applicable:
            continue
        selected = max(applicable, key=lambda version: version.effective_date)

        normalized_vendor = _normalize_vendor(vendor)
        vendor_rows = [row for row in rows
                       if _normalize_vendor(row.vendor) == normalized_vendor and row.invoice_id is not None
                       and _is_current(row, scope)]

        invoiced_value = 0
        invoiced_status = "verified"
        refs = []
        invoice_id = None
        for row in vendor_rows:
            claim = _best_subtotal(row)
            if claim is None or claim.value is None:
                continue
            invoiced_value += claim.value
            refs.extend(claim.refs)
            if invoice_id is None:
                invoice_id = row.invoice_id
            if claim.status != "verified":
                invoiced_status = "unverified"

        refs = _unique_refs(refs)

        if invoiced_value == 0 and not vendor_rows:
            comparisons.append(ContractComparison(
                vendor, selected.version_id, selected.rate_cents, None,
                Claim(f"{vendor}:invoiced", None, "unverified", (selected.source,)),
                Claim(f"{vendor}:variance", None, "unverified", (selected.source,)),
                (selected.source,),
            ))
            continue

        variance = invoiced_value - selected.rate_cents
        comparisons.append(ContractComparison(
            vendor, selected.version_id, selected.rate_cents, invoice_id,
            Claim(f"{vendor}:invoiced", invoiced_value, invoiced_status, refs),
            Claim(f"{vendor}:variance", variance,
                  "verified" if invoiced_status == "verified" else "unverified", refs),
            _unique_refs((selected.source, *refs)),
        ))

        if variance > 0:
            exceptions.append(ExceptionItem(
                f"rate-change-unapproved:{selected.version_id}",
                selected.version_id,
                "rate-change-unapproved",
                f"Invoiced ${invoiced_value / 100:.2f} exceeds the approved ${selected.rate_cents / 100:.2f} baseline by ${variance / 100:.2f}; no signed amendment supports the increase",
                _unique_refs((selected.source, *refs)),
            ))

    return comparisons, exceptions


# -----------------------------------------------------------------------------
# Report figures
# -----------------------------------------------------------------------------

def _report_figures(rows, scope, comparisons):
    figures = []

    invoiced_value = 0
    invoiced_status = "verified"
    invoiced_claim_ids = []
    invoiced_refs = []
    for row in rows:
        if row.invoice_id is None:
            continue
        if not _is_current(row, scope):
            continue
        claim = _best_subtotal(row)
        if claim is None or claim.value is None:
            continue
        invoiced_value += claim.value
        invoiced_claim_ids.append(claim.id)
        invoiced_refs.extend(claim.refs)
        if claim.status != "verified":
            invoiced_status = "unverified"

    figures.append(ReportFigure(
        "invoiced", "Invoiced this month (before HST)", invoiced_value, invoiced_status,
        tuple(invoiced_claim_ids), _unique_refs(invoiced_refs),
    ))

    paid_value = 0
    paid_status = "verified"
    paid_claim_ids = []
    paid_refs = []
    for row in rows:
        if row.paid is None or row.paid.value is None:
            continue
        paid_value += row.paid.value
        paid_claim_ids.append(row.paid.id)
        paid_refs.extend(row.paid.refs)
        if row.paid.status != "verified":
            paid_status = "unverified"

    figures.append(ReportFigure(
        "paid", "Paid this month (including HST)", paid_value, paid_status,
        tuple(paid_claim_ids), _unique_refs(paid_refs),
    ))

    contract_vendors = {comparison.vendor for comparison in comparisons}
    categories: dict[str, list[RegisterRow]] = {}
    for row in rows:
        if row.invoice_id is None:
            continue
        if row.vendor in contract_vendors:
            continue
        if not _is_current(row, scope):
            continue
        categories.setdefault(row.category, []).append(row)

    for category, category_rows in sorted(categories.items()):
        value = 0
        status = "verified"
        claim_ids = []
        refs = []
        for row in category_rows:
            claim = _best_subtotal(row)
            if claim is None or claim.value is None:
                status = "unverified"
                continue
            value += claim.value
            claim_ids.append(claim.id)
            refs.extend(claim.refs)
            if claim.status != "verified":
                status = "unverified"
        figures.append(ReportFigure(
            f"category:{category}", f"{category} invoiced (before HST)", value, status,
            tuple(claim_ids), _unique_refs(refs),
        ))

    return figures


# -----------------------------------------------------------------------------
# Exceptions
# -----------------------------------------------------------------------------

def _row_exceptions(rows):
    exceptions = []
    for row in rows:
        refs = row.refs
        if row.printed_gross is not None and row.printed_gross.value is None:
            exceptions.append(ExceptionItem(
                f"invoice-total-obscured:{row.id}",
                row.id,
                "invoice-total-obscured",
                "Invoice totals are obscured; review the source before relying on the printed amounts",
                refs,
            ))
        if (
            row.booked_gross is not None and row.paid is not None and row.paid.value is not None
            and row.booked_gross.value != row.paid.value
        ):
            difference = row.booked_gross.value - row.paid.value
            exceptions.append(ExceptionItem(
                f"payment-vs-booked:{row.id}",
                row.id,
                "payment-vs-booked",
                f"Booked ${row.booked_gross.value / 100:.2f} vs paid ${row.paid.value / 100:.2f}; ${abs(difference) / 100:.2f} booked residual under review",
                refs,
            ))
        if row.calculated_subtotal is not None:
            reference = None
            if row.printed_subtotal is not None and row.printed_subtotal.value is not None:
                reference = row.printed_subtotal.value
            elif row.booked_subtotal is not None and row.booked_subtotal.value is not None:
                reference = row.booked_subtotal.value
            if reference is not None and row.calculated_subtotal.value != reference:
                exceptions.append(ExceptionItem(
                    f"unexplained-difference:{row.id}",
                    row.id,
                    "unexplained-difference",
                    f"Calculated subtotal ${row.calculated_subtotal.value / 100:.2f} differs from ${reference / 100:.2f}",
                    refs,
                ))
        if row.invoice_id is None and row.invoice_number is None and row.booked_gross is not None:
            exceptions.append(ExceptionItem(
                f"invoice-pending:{row.id}",
                row.id,
                "invoice-pending",
                "Booked expense has no matching invoice; invoice pending",
                refs,
            ))
    return exceptions
