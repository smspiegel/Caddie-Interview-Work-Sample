"""Render a close revision into a workbook and a one-page PDF.

Both artifacts render the same snapshot. The renderer reports the figures and
claims carried by the snapshot and never invents totals or a competing tracker.
The PDF summarises exceptions; row-level detail lives in the workbook.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ..contracts import Claim, CloseSnapshot, SourceRef

__all__ = ["export"]


def export(snapshot: CloseSnapshot, destination: Path):
    from ..contracts import ExportPaths

    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    workbook = destination / "close.xlsx"
    pdf = destination / "close.pdf"
    _write_workbook(snapshot, workbook)
    _write_pdf(snapshot, pdf)
    return ExportPaths(workbook, pdf, snapshot.revision_id)


# ---------------------------------------------------------------------------
# Money, dates, and claims
# ---------------------------------------------------------------------------

def _money_format():
    return '"$"#,##0.00'


def _fmt_cents(value: int | None) -> str:
    if value is None:
        return "unknown"
    sign = "-" if value < 0 else ""
    dollars = abs(value) // 100
    cents = abs(value) % 100
    return f"{sign}${dollars:,}.{cents:02d}"


def _money_value(value: int | None) -> float | None:
    if value is None:
        return None
    return round(value / 100, 2)


def _claim_text(claim: Claim | None) -> str:
    if claim is None or claim.value is None:
        return "unknown"
    return _fmt_cents(claim.value)


def _claim_value(claim: Claim | None) -> float | None:
    if claim is None or claim.value is None:
        return None
    return _money_value(claim.value)


def _fmt_date(value) -> str:
    if value is None:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _period_start(scope):
    return date.fromisoformat(f"{scope.period}-01")


def _in_period(value, scope) -> bool:
    if not isinstance(value, date):
        return False
    start = _period_start(scope)
    return value.year == start.year and value.month == start.month


def _is_prior_period(row, scope) -> bool:
    return isinstance(row.invoice_date, date) and not _in_period(row.invoice_date, scope)


def _is_current_period_invoice(row, scope) -> bool:
    if not row.invoice_number:
        return False
    if not isinstance(row.invoice_date, date):
        return False
    return _in_period(row.invoice_date, scope)


# ---------------------------------------------------------------------------
# Evidence references — short IDs that resolve to a source file and locator
# ---------------------------------------------------------------------------

def _evidence_ids(snapshot) -> dict:
    return {ref.source_id: f"E{index}" for index, ref in enumerate(snapshot.intake_refs, start=1)}


def _evidence_id(snapshot, ref) -> str:
    ids = _evidence_ids(snapshot)
    if ref.source_id in ids:
        return ids[ref.source_id]
    return ref.locator or ref.source_id


def _source_label(snapshot, ref) -> str:
    for intake in snapshot.intake_refs:
        if intake.source_id == ref.source_id:
            return intake.locator
    return ref.locator


def _evidence_refs_text(snapshot, refs) -> str:
    parts = []
    seen = set()
    for ref in refs:
        evidence_id = _evidence_id(snapshot, ref)
        if evidence_id in seen:
            continue
        seen.add(evidence_id)
        parts.append(evidence_id)
    return "; ".join(parts)


def _evidence_index(snapshot) -> list:
    """One row per intake source: ID, source file, role, referenced-by."""
    ids = _evidence_ids(snapshot)
    referenced_by = _evidence_references(snapshot)
    rows = []
    for ref in snapshot.intake_refs:
        eid = ids[ref.source_id]
        rows.append({
            "id": eid,
            "path": ref.locator,
            "role": _role_for_path(ref.locator),
            "referenced_by": _truncate_referenced_by(referenced_by.get(ref.source_id, "")),
        })
    return rows


def _truncate_referenced_by(text, max_len=160):
    if len(text) <= max_len:
        return text
    return text[:max_len] + " …" 


def _evidence_references(snapshot):
    referenced = {}
    for item in snapshot.exceptions:
        for ref in item.refs:
            referenced.setdefault(ref.source_id, []).append(
                f"exception {item.id} ({_locator_for(snapshot, ref)})")
    for figure in snapshot.report_figures:
        for ref in figure.refs:
            referenced.setdefault(ref.source_id, []).append(
                f"figure {figure.id} ({_locator_for(snapshot, ref)})")
    for register in snapshot.register:
        for ref in register.refs:
            referenced.setdefault(ref.source_id, []).append(
                f"invoice {register.invoice_number or register.id} ({_locator_for(snapshot, ref)})")
    for comparison in snapshot.contract_comparisons:
        for ref in comparison.refs:
            referenced.setdefault(ref.source_id, []).append(
                f"contract {comparison.version_id} ({_locator_for(snapshot, ref)})")
    return {key: "; ".join(sorted(set(values))) for key, values in referenced.items()}


def _locator_for(snapshot, ref) -> str:
    return ref.locator or ""


def _role_for_path(path):
    parts = Path(path).parts
    if not parts:
        return ""
    top = parts[0]
    if top in ("invoices", "contracts", "bank_statements"):
        return {"invoices": "invoice", "contracts": "contract", "bank_statements": "statement"}[top]
    name = parts[-1].lower()
    if "email" in name:
        return "email"
    if "readme" in name or name.endswith(".txt"):
        return "readme"
    if "tracking" in name:
        return "tracking"
    if "gl_export" in name or "general ledger" in name:
        return "gl"
    if name.endswith(".xlsx"):
        return "tracking"
    return "document"


# ---------------------------------------------------------------------------
# Spend and payment rows
# ---------------------------------------------------------------------------

def _category_figures(snapshot) -> dict:
    figures = {}
    for figure in snapshot.report_figures:
        if figure.id.startswith("category:"):
            figures[figure.id[len("category:"):]] = figure
    return figures


def _headline_figure(snapshot, figure_id):
    for figure in snapshot.report_figures:
        if figure.id == figure_id:
            return figure
    return None


def _contract_vendor_rows(snapshot):
    contracts = {version.version_id: version for version in snapshot.contracts}
    rows = []
    for comparison in snapshot.contract_comparisons:
        version = contracts.get(comparison.version_id)
        monthly = comparison.rate_cents if comparison.rate_cents is not None else (
            version.rate_cents if version else None)
        paid = _paid_for_vendor(snapshot, comparison.vendor)
        rows.append({
            "vendor": comparison.vendor,
            "monthly": monthly,
            "invoiced": comparison.invoiced_subtotal,
            "variance": comparison.variance,
            "paid": paid,
            "paid_basis": _payment_basis_for_vendor(snapshot, comparison.vendor),
            "source": _evidence_refs_text(snapshot, comparison.refs),
            "note": _contract_note(comparison, version),
        })
    return rows


def _normalize_vendor(vendor) -> str:
    return (vendor or "").strip().rstrip(".").casefold()


def _paid_for_vendor(snapshot, vendor):
    """All September payments for the vendor, including prior-period bills."""
    total = 0
    has_any = False
    target = _normalize_vendor(vendor)
    for row in snapshot.register:
        if _normalize_vendor(row.vendor) != target:
            continue
        if row.paid is None or row.paid.value is None:
            continue
        total += row.paid.value
        has_any = True
    return total if has_any else None


def _payment_basis_for_vendor(snapshot, vendor) -> str:
    bases = set()
    target = _normalize_vendor(vendor)
    for row in snapshot.register:
        if _normalize_vendor(row.vendor) != target:
            continue
        for allocation in row.allocations:
            bases.add(allocation.basis)
    if "bank-confirmed" in bases and "GL-only" in bases:
        return "mixed"
    if "bank-confirmed" in bases:
        return "bank-confirmed"
    if "GL-only" in bases:
        return "GL-only"
    if bases:
        return "unverified"
    return "no-basis"


def _contract_note(comparison, version) -> str:
    notes = []
    if comparison.variance is not None and comparison.variance.status == "verified":
        if comparison.variance.value and comparison.variance.value > 0:
            notes.append("Above contract")
        elif comparison.variance.value and comparison.variance.value < 0:
            notes.append("Below contract")
    if version is not None and version.approval_status != "approved":
        notes.append(f"approval: {version.approval_status}")
    return "; ".join(notes)


def _register_contract_vendor_ids(snapshot):
    return {comparison.vendor for comparison in snapshot.contract_comparisons}


def _invoice_log_rows(snapshot):
    rows = []
    for register in snapshot.register:
        rows.append({
            "id": register.id,
            "vendor": register.vendor,
            "invoice_number": register.invoice_number,
            "invoice_id": register.invoice_id,
            "invoice_date": register.invoice_date,
            "posting_date": register.posting_date,
            "category": register.category,
            "is_prior_period": _is_prior_period(register, snapshot.scope),
            "is_current_period": _is_current_period_invoice(register, snapshot.scope),
            "printed_subtotal": register.printed_subtotal,
            "printed_hst": register.printed_hst,
            "printed_other_tax": register.printed_other_tax,
            "printed_gross": register.printed_gross,
            "calculated_subtotal": register.calculated_subtotal,
            "calculated_gross": register.calculated_gross,
            "booked_subtotal": register.booked_subtotal,
            "booked_hst": register.booked_hst,
            "booked_gross": register.booked_gross,
            "paid": register.paid,
            "allocations": register.allocations,
            "payment_verification": _payment_verification(register),
            "source": _evidence_refs_text(snapshot, register.refs),
            "notes": _invoice_notes(register, snapshot.scope),
        })
    return rows


def _payment_verification(row) -> str:
    if row.paid is None or row.paid.value is None:
        return "unverified — no payment evidence"
    status = row.paid.status
    if not row.allocations:
        return f"{status} — no allocation evidence"
    bases = {allocation.basis for allocation in row.allocations}
    if "bank-confirmed" in bases and "GL-only" in bases:
        basis = "mixed"
    elif "bank-confirmed" in bases:
        basis = "bank-confirmed"
    elif "GL-only" in bases:
        basis = "GL-only"
    else:
        basis = "unverified"
    count = len(row.allocations)
    suffix = f" ({count} payments)" if count > 1 else ""
    return f"{status} — {basis}{suffix}"


def _invoice_notes(row, scope) -> str:
    notes = []
    if _is_prior_period(row, scope):
        notes.append("Prior-period — excluded from invoiced spend")
    elif not row.invoice_number:
        notes.append("Booked — invoice pending")
    if row.printed_gross is not None and row.printed_gross.value is None:
        notes.append("Obscured")
    return "; ".join(notes)


def _other_spend_rows(snapshot):
    """Current-period, non-contract register rows grouped by category.

    The invoiced figure comes from the shared report figures when present.
    """
    contract_vendors = {_normalize_vendor(v) for v in _register_contract_vendor_ids(snapshot)}
    category_figures = _category_figures(snapshot)
    categories = {}
    for row in snapshot.register:
        if _normalize_vendor(row.vendor) in contract_vendors:
            continue
        if not _is_current_period_invoice(row, snapshot.scope):
            continue
        categories.setdefault(row.category, []).append(row)

    result = []
    for category, rows in categories.items():
        figure = category_figures.get(category)
        invoiced = figure.value if figure is not None else None
        largest = _largest_vendor(rows)
        refs = tuple(ref for row in rows for ref in row.refs)
        result.append({
            "category": category,
            "invoiced": invoiced,
            "invoiced_status": figure.status if figure is not None else "unverified",
            "count": len(rows),
            "largest_vendor": largest,
            "source": _evidence_refs_text(snapshot, refs),
            "note": "" if invoiced is not None else "unknown",
        })
    return result


def _largest_vendor(rows):
    """Rank vendors by total category spend (best available subtotal)."""
    spend = {}
    for row in rows:
        value = None
        if row.booked_subtotal is not None and row.booked_subtotal.value is not None:
            value = row.booked_subtotal.value
        elif row.calculated_subtotal is not None and row.calculated_subtotal.value is not None:
            value = row.calculated_subtotal.value
        elif row.printed_subtotal is not None and row.printed_subtotal.value is not None:
            value = row.printed_subtotal.value
        if value is not None:
            spend[row.vendor] = spend.get(row.vendor, 0) + value
    if not spend:
        return None
    return max(spend, key=spend.get)


def _payment_gaps(snapshot):
    gaps = []
    for row in snapshot.register:
        if row.paid is not None and row.paid.value is not None and row.paid.status != "verified":
            gaps.append(f"{row.vendor} ({row.invoice_number or row.id}): paid amount is unverified")
        elif row.paid is None and (row.booked_gross is not None and row.booked_gross.value is not None
                                   or row.booked_subtotal is not None and row.booked_subtotal.value is not None):
            gaps.append(f"{row.vendor} ({row.invoice_number or row.id}): no payment evidence")
    return gaps


def _exception_summary(snapshot):
    groups = {}
    for item in snapshot.exceptions:
        groups.setdefault(item.code, []).append(item)
    summary = []
    for code, items in groups.items():
        first = items[0]
        summary.append({
            "code": code,
            "count": len(items),
            "message": first.message,
            "source": _evidence_refs_text(snapshot, first.refs),
        })
    return summary


# ---------------------------------------------------------------------------
# Workbook
# ---------------------------------------------------------------------------

def _write_workbook(snapshot, path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)

    header_fill = PatternFill("solid", fgColor="1F2937")
    header_font = Font(bold=True, color="FFFFFF", name="Helvetica", size=9)
    title_font = Font(bold=True, size=14, name="Helvetica", color="111827")
    subtitle_font = Font(size=9, name="Helvetica", color="4B5563")
    body_font = Font(size=9, name="Helvetica", color="111827")
    thin = Side(style="thin", color="D1D5DB")
    border = Border(bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="center")
    center = Alignment(horizontal="center", vertical="center")
    money_format = _money_format()

    def title_block(ws, title, subtitle, columns):
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
        ws["A1"] = title
        ws["A1"].font = title_font
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=columns)
        ws["A2"] = subtitle
        ws["A2"].font = subtitle_font

    def header_row(ws, row, headers, start=1):
        for offset, header in enumerate(headers):
            cell = ws.cell(row=row, column=start + offset, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center
            cell.border = border

    def body_cell(ws, row, col, value, money=False):
        if money and value is None:
            value = "unknown"
        cell = ws.cell(row=row, column=col, value=value)
        cell.font = body_font
        cell.alignment = wrap
        cell.border = border
        if money and isinstance(value, (int, float)):
            cell.number_format = money_format
        return cell

    def body_row(ws, row, values, start=1, money_cols=()):
        for offset, value in enumerate(values):
            body_cell(ws, row, start + offset, value,
                      money=(start + offset) in money_cols)

    def autosize(ws, col_widths):
        for col_idx, width in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = width

    def status_block(ws, start_row, values, columns):
        for idx, (label, value) in enumerate(values):
            ws.merge_cells(start_row=start_row + idx * 2, start_column=1, end_row=start_row + idx * 2, end_column=columns)
            ws.cell(start_row + idx * 2, 1, f"{label}:  {value}").font = Font(bold=True, size=9, name="Helvetica", color="111827")

    def header_block(ws, row, title, columns):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=columns)
        cell = ws.cell(row, 1, title)
        cell.font = Font(bold=True, size=10, name="Helvetica", color="111827")
        cell.fill = PatternFill("solid", fgColor="F3F4F6")

    # ----- Contract vendors -----
    ws = wb.create_sheet("Contract vendors")
    title_block(ws, "Contract vendors", f"{snapshot.scope.clinic_id} / {snapshot.scope.period}", 8)
    status_block(ws, 3, [("Revision", snapshot.revision_id), ("Status", snapshot.state)], 8)
    header_row(ws, 6, [
        "Vendor", "What it covers", "Contract start", "Monthly amount per contract (before HST)",
        "Amendment on file?", "Amended amount", "Effective", "GL account",
    ])
    row = 7
    contracts_by_vendor = {}
    for version in snapshot.contracts:
        contracts_by_vendor.setdefault(version.vendor, []).append(version)
    for comparison in snapshot.contract_comparisons:
        version = contracts_by_vendor.get(comparison.vendor)
        amendment_on_file = bool(version) and any(v.predecessor_version_id for v in version)
        latest = max(version, key=lambda v: v.effective_date) if version else None
        earliest = min(version, key=lambda v: v.effective_date) if version else None
        body_row(ws, row, [
            comparison.vendor,
            "",
            _fmt_date(earliest.effective_date) if earliest else "",
            _money_value(comparison.rate_cents),
            "Y" if amendment_on_file else "N",
            _money_value(latest.rate_cents) if latest and amendment_on_file else None,
            _fmt_date(latest.effective_date) if latest and amendment_on_file else "",
            "",
        ], money_cols=(4, 6))
        row += 1
    autosize(ws, [38, 30, 16, 32, 18, 20, 16, 18])

    # ----- Invoice log -----
    ws = wb.create_sheet("Invoice log")
    title_block(ws, "Invoice log", f"{snapshot.scope.clinic_id} / {snapshot.scope.period}", 17)
    status_block(ws, 3, [("Revision", snapshot.revision_id), ("Status", snapshot.state)], 17)
    header_row(ws, 6, [
        "Invoice date", "Vendor", "Invoice no.", "GL account", "Contract vendor?",
        "Printed subtotal", "Printed HST", "Printed other tax", "Printed gross",
        "Calculated subtotal", "Calculated gross",
        "Booked subtotal", "Booked gross", "Paid (incl HST)", "Payment verification",
        "Source", "Notes",
    ])
    contract_vendors = {_normalize_vendor(v) for v in _register_contract_vendor_ids(snapshot)}
    row = 7
    for register in _invoice_log_rows(snapshot):
        body_row(ws, row, [
            _fmt_date(register["invoice_date"]),
            register["vendor"],
            register["invoice_number"] or "",
            register["category"],
            "Y" if _normalize_vendor(register["vendor"]) in contract_vendors else "N",
            _claim_value(register["printed_subtotal"]),
            _claim_value(register["printed_hst"]),
            _claim_value(register["printed_other_tax"]),
            _claim_value(register["printed_gross"]),
            _claim_value(register["calculated_subtotal"]),
            _claim_value(register["calculated_gross"]),
            _claim_value(register["booked_subtotal"]),
            _claim_value(register["booked_gross"]),
            _claim_value(register["paid"]),
            register["payment_verification"],
            register["source"],
            register["notes"],
        ], money_cols=(6, 7, 8, 9, 10, 11, 12, 13, 14))
        row += 1
    autosize(ws, [16, 34, 16, 22, 16, 17, 17, 17, 17, 17, 17, 17, 17, 17, 30, 18, 34])

    # ----- Open payables -----
    ws = wb.create_sheet("Open payables")
    title_block(ws, "Open payables", f"{snapshot.scope.clinic_id} / {snapshot.scope.period}", 6)
    status_block(ws, 3, [("Revision", snapshot.revision_id), ("Status", snapshot.state)], 6)
    header_row(ws, 6, ["Vendor", "Invoice no.", "Invoice date", "Total (including HST)", "Due", "Notes"])
    row = 7
    for payable in snapshot.ending_payables:
        body_row(ws, row, [
            payable.vendor,
            payable.invoice_number,
            _fmt_date(payable.invoice_date),
            _money_value(payable.outstanding_cents),
            _fmt_date(payable.due_date),
            "",
        ], money_cols=(4,))
        row += 1
    autosize(ws, [34, 16, 16, 24, 16, 40])

    # ----- Bank rec -----
    ws = wb.create_sheet("Bank rec")
    title_block(ws, "Bank rec", f"{snapshot.scope.clinic_id} / {snapshot.scope.period}", 9)
    status_block(ws, 3, [("Revision", snapshot.revision_id), ("Status", snapshot.state)], 9)
    header_row(ws, 6, [
        "Account", "Bank date", "Bank description", "Withdrawal", "Deposit",
        "GL entry", "GL amount", "Status (Matched / Exception)", "Reason",
    ])
    row = 7
    matches_by_bank = {m.bank_row_id: m for m in snapshot.reconciliation.matches}
    for statement in snapshot.reconciliation.statements:
        for line in statement.rows:
            match = matches_by_bank.get(line.id)
            is_deposit = line.movement_cents >= 0
            body_row(ws, row, [
                statement.account_code,
                _fmt_date(line.date),
                line.description,
                _money_value(-line.movement_cents) if not is_deposit else None,
                _money_value(line.movement_cents) if is_deposit else None,
                ", ".join(match.gl_row_ids) if match else "",
                _money_value(match.movement_cents) if match else None,
                match.status if match else "Exception",
                match.reason if match and match.reason else (
                    "No GL match" if not match else ""),
            ], money_cols=(4, 5, 7))
            row += 1
    row += 1
    header_block(ws, row, "Statement coverage", 9)
    row += 1
    for coverage in snapshot.reconciliation.coverage:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=9)
        missing = f"missing pages: {', '.join(str(p) for p in coverage.missing_pages)}" if coverage.missing_pages else "no missing pages"
        cell = ws.cell(row, 1,
                       f"{coverage.account_code}: {coverage.observed_row_count} of "
                       f"{coverage.declared_row_count or '?'} transactions visible ({missing})")
        cell.font = body_font
        cell.border = border
        cell.alignment = wrap
        row += 1
    autosize(ws, [12, 16, 36, 18, 18, 22, 18, 28, 40])

    # ----- Vendor spend report -----
    ws = wb.create_sheet("Vendor spend report")
    title_block(ws, "Vendor spend report", f"{snapshot.scope.clinic_id} / {snapshot.scope.period}", 7)
    status_block(ws, 3, [("Revision", snapshot.revision_id), ("Status", snapshot.state)], 7)

    invoiced_figure = _headline_figure(snapshot, "invoiced")
    paid_figure = _headline_figure(snapshot, "paid")
    row = 6
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
    cell = ws.cell(row, 1, "Summary")
    cell.font = Font(bold=True, size=10, name="Helvetica", color="111827")
    cell.fill = PatternFill("solid", fgColor="F3F4F6")
    row += 1
    body_row(ws, row, [
        "Invoiced this month (before HST)",
        _money_value(invoiced_figure.value) if invoiced_figure else None,
        "Paid this month (including HST)",
        _money_value(paid_figure.value) if paid_figure else None,
        "", "", "",
    ], money_cols=(2, 4))

    row += 2
    header_block(ws, row, "Contract vendors", 7)
    row += 1
    header_row(ws, row, [
        "Contract vendor", "Monthly amount per contract", "Invoiced this month",
        "Above / (below) contract", "Paid this month (incl HST)", "Source", "Note",
    ])
    row += 1
    for entry in _contract_vendor_rows(snapshot):
        paid_note = entry["note"]
        if entry["paid_basis"] == "mixed":
            paid_note = (paid_note + " · " if paid_note else "") + "Paid: mixed GL-only and bank-confirmed"
        body_row(ws, row, [
            entry["vendor"],
            _money_value(entry["monthly"]),
            _claim_value(entry["invoiced"]),
            _claim_value(entry["variance"]),
            _money_value(entry["paid"]),
            entry["source"],
            paid_note,
        ], money_cols=(2, 3, 4, 5))
        row += 1

    row += 1
    header_block(ws, row, "Other spend by category", 7)
    row += 1
    header_row(ws, row, ["Category", "Invoiced this month", "Number of invoices", "Largest vendor", "Source", "Note"])
    row += 1
    for entry in _other_spend_rows(snapshot):
        body_row(ws, row, [
            entry["category"],
            _money_value(entry["invoiced"]),
            entry["count"],
            entry["largest_vendor"] or "unknown",
            entry["source"],
            entry["note"],
        ], money_cols=(2,))
        row += 1

    row += 1
    header_block(ws, row, "Exceptions", 7)
    row += 1
    for item in snapshot.exceptions:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
        cell = ws.cell(row, 1, f"{item.code}: {item.message}  ({_evidence_refs_text(snapshot, item.refs)})")
        cell.font = body_font
        cell.border = border
        cell.alignment = wrap
        row += 1

    autosize(ws, [38, 26, 22, 26, 30, 40, 28])

    # ----- Exceptions and evidence -----
    ws = wb.create_sheet("Exceptions and evidence")
    title_block(ws, "Exceptions and evidence", f"{snapshot.scope.clinic_id} / {snapshot.scope.period}", 5)
    status_block(ws, 3, [("Revision", snapshot.revision_id), ("Status", snapshot.state)], 5)

    header_block(ws, 6, "Exceptions", 5)
    header_row(ws, 7, ["ID", "Subject", "Code", "Message", "Source"])
    row = 8
    for item in snapshot.exceptions:
        body_row(ws, row, [item.id, item.subject_id, item.code, item.message,
                          _evidence_refs_text(snapshot, item.refs)])
        row += 1

    row += 1
    header_block(ws, row, "Evidence index", 5)
    row += 1
    header_row(ws, row, ["ID", "Source file", "Role", "Referenced by", ""])
    row += 1
    for entry in _evidence_index(snapshot):
        body_row(ws, row, [
            entry["id"],
            entry["path"],
            entry["role"],
            entry["referenced_by"],
            "",
        ])
        row += 1
    autosize(ws, [12, 36, 18, 56, 8])

    wb.save(path)


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def _write_pdf(snapshot, path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        HRFlowable,
        Paragraph,
        SimpleDocTemplate,
        Table,
        TableStyle,
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(path), pagesize=LETTER,
        leftMargin=0.42 * inch, rightMargin=0.42 * inch,
        topMargin=0.32 * inch, bottomMargin=0.32 * inch,
        title=f"Vendor spend report — {snapshot.scope.period}",
        author="Caddie Interview",
    )

    styles = {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=14, leading=17,
                                textColor=colors.HexColor("#111827"), spaceAfter=1),
        "subtitle": ParagraphStyle("subtitle", fontName="Helvetica", fontSize=7.5, leading=9.5,
                                    textColor=colors.HexColor("#4B5563"), spaceAfter=4),
        "section": ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=9, leading=11,
                                   textColor=colors.HexColor("#111827"), spaceBefore=5, spaceAfter=2.5),
        "body": ParagraphStyle("body", fontName="Helvetica", fontSize=6.5, leading=8,
                               textColor=colors.HexColor("#1F2937")),
        "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=6, leading=7.5,
                               textColor=colors.HexColor("#1F2937")),
        "header_cell": ParagraphStyle("header_cell", fontName="Helvetica-Bold", fontSize=6, leading=7.5,
                                       textColor=colors.white),
        "note": ParagraphStyle("note", fontName="Helvetica-Oblique", fontSize=6, leading=7.5,
                               textColor=colors.HexColor("#4B5563")),
    }

    story = []
    story.append(Paragraph("Vendor spend report", styles["title"]))
    story.append(Paragraph(
        f"{snapshot.scope.clinic_id} / {snapshot.scope.period} &nbsp;·&nbsp; "
        f"Revision {snapshot.revision_id} &nbsp;·&nbsp; {snapshot.state}",
        styles["subtitle"]))
    story.append(HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#D1D5DB")))

    # Summary figures from the shared report figures
    invoiced_figure = _headline_figure(snapshot, "invoiced")
    paid_figure = _headline_figure(snapshot, "paid")
    summary_parts = []
    if invoiced_figure is not None:
        summary_parts.append(f"Invoiced (before HST): <b>{_fmt_cents(invoiced_figure.value)}</b>")
    if paid_figure is not None:
        summary_parts.append(f"Paid (incl HST): <b>{_fmt_cents(paid_figure.value)}</b>")
    if summary_parts:
        story.append(Paragraph("&nbsp;&nbsp;·&nbsp;&nbsp;".join(summary_parts), styles["note"]))

    # Contract vendors
    story.append(Paragraph("Contract vendors", styles["section"]))
    rows = [[Paragraph("Vendor", styles["header_cell"]),
             Paragraph("Monthly (before HST)", styles["header_cell"]),
             Paragraph("Invoiced (before HST)", styles["header_cell"]),
             Paragraph("Above/(below)", styles["header_cell"]),
             Paragraph("Paid (incl HST)", styles["header_cell"]),
             Paragraph("Source", styles["header_cell"])]]
    for entry in _contract_vendor_rows(snapshot):
        paid_text = _fmt_cents(entry["paid"]) if entry["paid"] is not None else "unknown"
        if entry["paid_basis"] == "mixed":
            paid_text += " · mixed"
        rows.append([
            Paragraph(entry["vendor"], styles["cell"]),
            Paragraph(_fmt_cents(entry["monthly"]), styles["cell"]),
            Paragraph(_claim_text(entry["invoiced"]), styles["cell"]),
            Paragraph(_claim_text(entry["variance"]), styles["cell"]),
            Paragraph(paid_text, styles["cell"]),
            Paragraph(entry["source"], styles["cell"]),
        ])
    story.append(_table(rows, [1.55 * inch, 0.82 * inch, 0.82 * inch, 0.78 * inch, 0.82 * inch, 1.08 * inch], styles))

    # Other spend by category
    story.append(Paragraph("Other spend by category", styles["section"]))
    rows = [[Paragraph("Category", styles["header_cell"]),
             Paragraph("Invoiced (before HST)", styles["header_cell"]),
             Paragraph("# inv", styles["header_cell"]),
             Paragraph("Largest vendor", styles["header_cell"]),
             Paragraph("Source", styles["header_cell"])]]
    for entry in _other_spend_rows(snapshot):
        rows.append([
            Paragraph(entry["category"], styles["cell"]),
            Paragraph(_fmt_cents(entry["invoiced"]), styles["cell"]),
            Paragraph(str(entry["count"]), styles["cell"]),
            Paragraph(_truncate(entry["largest_vendor"] or "unknown", 30), styles["cell"]),
            Paragraph(entry["source"], styles["cell"]),
        ])
    if len(rows) > 1:
        story.append(_table(rows, [1.25 * inch, 1.15 * inch, 0.5 * inch, 1.35 * inch, 1.05 * inch], styles))

    # Exceptions — summarized by code (row-level detail lives in the workbook)
    summary = _exception_summary(snapshot)
    if summary:
        story.append(Paragraph("Exceptions", styles["section"]))
        for item in summary:
            story.append(Paragraph(
                f"<b>{item['code']}</b> ({item['count']}) — {_truncate(item['message'], 60)}  "
                f"<font color='#6B7280' size='5.5'>({_truncate(item['source'], 40)})</font>",
                styles["body"]))

    # Payment verification gaps
    gaps = _payment_gaps(snapshot)
    if gaps:
        story.append(Paragraph("Payment verification gaps", styles["section"]))
        for gap in gaps[:8]:
            story.append(Paragraph(_truncate(gap, 110), styles["body"]))
        if len(gaps) > 8:
            story.append(Paragraph(f"… and {len(gaps) - 8} more in the workbook", styles["note"]))

    doc.build(story)


def _truncate(text, max_len):
    if len(text) <= max_len:
        return text
    return text[:max_len - 1] + "…"


def _table(rows, col_widths, styles):
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import Table, TableStyle

    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F9FAFB")]),
    ]))
    return table
