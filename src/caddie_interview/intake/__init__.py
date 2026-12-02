"""Intake and validation: parse a month packet into shared records.

Classifies the GL workbook, tracking workbook, bank statements, invoices and
contracts, preserving source bytes and locations. OCR and text extraction are
handled at this edge so downstream workflows consume only parsed records.

Scans and photos are straightened (rotated by the detected angle) before OCR;
the straightened result is used only when it extracts at least as much text as
the original, so a poor scan is never made worse by resampling.
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import openpyxl
from PIL import Image

from ..contracts import (
    BankLine,
    Claim,
    ContractVersion,
    ExceptionItem,
    GLLine,
    GLOpening,
    Invoice,
    InvoiceLine,
    IntakeResult,
    Payable,
    Progress,
    Scope,
    Source,
    SourceRef,
    Statement,
)

__all__ = ["load"]

# Clinic-specific expected account numbers for Lakeshore (Kestrel bank). A label
# such as "Operating" or a filename is never enough to establish identity.
EXPECTED_ACCOUNTS = {
    "lakeshore": {
        "100-4471-882": "1000",
        "100-4471-890": "1010",
    }
}

DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y")

MONTH_NUMBERS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def load(folder: Path, scope: Scope, *, progress: Progress | None = None) -> IntakeResult:
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"Packet folder does not exist: {folder}")

    if progress:
        progress("Reading source files", 0, 0)

    sources: list[Source] = []
    exceptions: list[ExceptionItem] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        if path.name == ".DS_Store":
            continue
        relative = path.relative_to(folder).as_posix()
        content = path.read_bytes()
        role = _role_for(path, folder)
        sources.append(Source(sha256(content).hexdigest(), relative, role, content))

    gl_workbook = next((source for source in sources if source.role == "gl"), None)
    tracking_workbook = next((source for source in sources if source.role == "tracking"), None)

    bank_files = [s for s in sources if s.role == "statement"]
    invoice_files = [s for s in sources if s.role == "invoice"]
    contract_files = [s for s in sources if s.role == "contract"]
    total = len(bank_files) + len(invoice_files) + len(contract_files) + bool(gl_workbook) + bool(tracking_workbook)
    completed = 0

    def checking(files, activity):
        nonlocal completed
        for source in files:
            if progress:
                progress(f"{activity} {Path(source.relative_path).name}", completed, total)
            yield source
            completed += 1

    gl_lines: list[GLLine] = []
    gl_openings: list[GLOpening] = []
    for workbook in checking((gl_workbook,) if gl_workbook else (), "Reading ledger"):
        try:
            gl_lines, gl_openings = _parse_gl(workbook)
        except Exception as error:  # noqa: BLE001 - a bad file must not erase others
            exceptions.append(ExceptionItem(
                "gl-unreadable", workbook.id, "gl-unreadable",
                f"GL workbook could not be parsed: {error}",
                (SourceRef(workbook.id, "GL_Export_Sep2026.xlsx"),),
            ))

    opening_payables: list[Payable] = []
    for workbook in checking((tracking_workbook,) if tracking_workbook else (), "Reading tracker"):
        try:
            opening_payables = _parse_opening_payables(workbook)
        except Exception as error:  # noqa: BLE001
            exceptions.append(ExceptionItem(
                "payables-unreadable", workbook.id, "payables-unreadable",
                f"Open payables sheet could not be parsed: {error}",
                (SourceRef(workbook.id, "Open payables Aug 31"),),
            ))

    statements: list[Statement] = []
    for source in checking(bank_files, "Extracting bank statement"):
        statement, issue = _parse_statement(source, scope)
        if issue is not None:
            exceptions.append(issue)
        if statement is not None:
            statements.append(statement)

    invoices: list[Invoice] = []
    for source in checking(invoice_files, "Extracting invoice"):
        invoice, issue = _parse_invoice(source, scope)
        if issue is not None:
            exceptions.append(issue)
        if invoice is not None:
            invoices.append(invoice)

    # Corroborate extracted invoices against Dana's partial invoice register.
    if tracking_workbook is not None:
        try:
            log = _parse_invoice_log(tracking_workbook)
        except Exception:  # noqa: BLE001
            log = {}
        for invoice in invoices:
            entry = log.get(invoice.invoice_number)
            if entry is None:
                continue
            log_subtotal, log_total = entry
            if invoice.subtotal.value is not None and log_subtotal is not None and invoice.subtotal.value != log_subtotal:
                exceptions.append(ExceptionItem(
                    f"invoice-subtotal-mismatch:{invoice.invoice_number}", invoice.id,
                    "invoice-subtotal-mismatch",
                    f"Extracted subtotal {invoice.subtotal.value} cents disagrees with the invoice log ({log_subtotal} cents)",
                    (SourceRef(tracking_workbook.id, "Invoice log"),),
                ))
            if invoice.gross_total.value is not None and log_total is not None and invoice.gross_total.value != log_total:
                exceptions.append(ExceptionItem(
                    f"invoice-total-mismatch:{invoice.invoice_number}", invoice.id,
                    "invoice-total-mismatch",
                    f"Extracted gross total {invoice.gross_total.value} cents disagrees with the invoice log ({log_total} cents)",
                    (SourceRef(tracking_workbook.id, "Invoice log"),),
                ))

    contracts: list[ContractVersion] = []
    for source in checking(contract_files, "Reading contract"):
        try:
            contracts.extend(_parse_contract(source, scope))
        except Exception as error:  # noqa: BLE001
            exceptions.append(ExceptionItem(
                f"contract-unreadable:{source.id[:8]}", source.id, "contract-unreadable",
                f"Contract could not be parsed: {error}",
                (SourceRef(source.id, "page 1"),),
            ))

    if progress:
        progress("Document checks finished", completed, total)

    return IntakeResult(
        scope=scope,
        sources=tuple(sources),
        gl_lines=tuple(gl_lines),
        gl_openings=tuple(gl_openings),
        statements=tuple(statements),
        invoices=tuple(invoices),
        contracts=tuple(contracts),
        opening_payables=tuple(opening_payables),
        exceptions=tuple(exceptions),
    )


# ---------------------------------------------------------------------------
# classification


def _role_for(path: Path, folder: Path) -> str:
    relative = path.relative_to(folder).as_posix()
    parts = Path(relative).parts
    top = parts[0] if parts else ""
    suffix = path.suffix.lower()
    if top in ("bank_statements", "invoices", "contracts"):
        return {"bank_statements": "statement", "invoices": "invoice", "contracts": "contract"}[top]
    if suffix == ".xlsx":
        try:
            wb = openpyxl.load_workbook(path, read_only=True)
            sheet_names = set(wb.sheetnames)
            wb.close()
            if "General ledger" in sheet_names:
                return "gl"
        except Exception:  # noqa: BLE001
            pass
        return "tracking"
    return "other"


# ---------------------------------------------------------------------------
# money and date helpers


def _money_to_cents(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).replace("$", "").replace(",", "").replace(" ", "").strip()
    if not text:
        return None
    try:
        amount = Decimal(text)
    except Exception:  # noqa: BLE001
        return None
    return int((amount * 100).quantize(Decimal("1")))


def _parse_money_text(value: str | None) -> int | None:
    if value is None:
        return None
    match = re.search(r"([\d,]+\.\d{2})", value)
    if not match:
        return None
    return _money_to_cents(match.group(1))


def _parse_date_loose(text: str | None) -> date | None:
    if not text:
        return None
    text = text.strip()
    for fmt in DATE_FORMATS:
        try:
            return date.strptime(text, fmt)
        except ValueError:
            continue
    match = re.search(
        r"(?:(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})|(\d{4})-(\d{2})-(\d{2}))",
        text,
    )
    if not match:
        return None
    if match.group(1):
        month = MONTH_NUMBERS[match.group(1).lower()[:3]]
        return date(int(match.group(3)), month, int(match.group(2)))
    return date(int(match.group(4)), int(match.group(5)), int(match.group(6)))


# ---------------------------------------------------------------------------
# GL


def _parse_gl(source: Source) -> tuple[list[GLLine], list[GLOpening]]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "gl.xlsx"
        path.write_bytes(source.content)
        wb = openpyxl.load_workbook(path, data_only=True)
        try:
            gl_ws = wb["General ledger"]
            rows = list(gl_ws.iter_rows(values_only=True))
            openings = _parse_opening_note(rows[3][0] if len(rows) > 3 else None, source)
            header = next((index for index, row in enumerate(rows)
                           if row and str(row[0]).strip().lower() == "date"), None)
            lines: list[GLLine] = []
            if header is not None:
                for index in range(header + 1, len(rows)):
                    row = rows[index]
                    if not row or not any(value is not None for value in row):
                        continue
                    first = row[0]
                    if first is None:
                        continue
                    if isinstance(first, datetime):
                        posting = first.date()
                    else:
                        posting = _parse_date_loose(str(first))
                    if posting is None:
                        continue
                    entry, source_code, account, account_name, payee, memo = row[1], row[2], row[3], row[4], row[5], row[6]
                    debit = _money_to_cents(row[7]) if len(row) > 7 else None
                    credit = _money_to_cents(row[8]) if len(row) > 8 else None
                    if debit is None and credit is None:
                        continue
                    lines.append(GLLine(
                        id=f"gl:{index + 1}",
                        posting_date=posting,
                        journal_id=str(entry),
                        source_code=str(source_code or ""),
                        account_code=str(account or ""),
                        account_name=str(account_name or ""),
                        counterparty=str(payee) if payee is not None else None,
                        memo=str(memo) if memo is not None else None,
                        debit_cents=debit or 0,
                        credit_cents=credit or 0,
                        source=SourceRef(source.id, f"General ledger!A{index + 1}"),
                    ))
            return lines, openings
        finally:
            wb.close()


def _parse_opening_note(note: Any, source: Source) -> list[GLOpening]:
    if not note:
        return []
    text = str(note)
    matches = re.findall(r"account\s+(\d{3,4})\s+([^\d;]+?)\s+([\d,]+\.\d{2})", text)
    openings: list[GLOpening] = []
    for account_code, account_name, amount in matches:
        cents = _money_to_cents(amount)
        if cents is None:
            continue
        openings.append(GLOpening(
            account_code=account_code,
            date=date(2026, 9, 1),
            balance=Claim(
                id=f"opening:{account_code}",
                value=cents,
                status="verified",
                refs=(SourceRef(source.id, "General ledger!A4"),),
            ),
        ))
    return openings


# ---------------------------------------------------------------------------
# tracking workbook opening payables


def _parse_opening_payables(source: Source) -> list[Payable]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "tracking.xlsx"
        path.write_bytes(source.content)
        wb = openpyxl.load_workbook(path, data_only=True)
        try:
            sheet_name = next((name for name in wb.sheetnames if "Open payables" in name), None)
            if sheet_name is None:
                return []
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            payables: list[Payable] = []
            for index in range(1, len(rows)):
                row = rows[index]
                if not row:
                    continue
                vendor = row[0]
                invoice_number = row[1]
                if not vendor or not invoice_number:
                    continue
                if isinstance(vendor, str) and vendor.strip().lower().startswith("from"):
                    continue
                invoice_date = _parse_date_loose(str(row[2])) if row[2] is not None else None
                due = _parse_date_loose(str(row[4])) if len(row) > 4 and row[4] is not None else None
                outstanding = _money_to_cents(row[3]) if len(row) > 3 else None
                if invoice_date is None or outstanding is None:
                    continue
                payables.append(Payable(
                    id=f"payable:{str(invoice_number).strip()}",
                    vendor=str(vendor).strip(),
                    invoice_number=str(invoice_number).strip(),
                    invoice_date=invoice_date,
                    due_date=due,
                    outstanding_cents=outstanding,
                    source=SourceRef(source.id, f"{sheet_name}!A{index + 1}"),
                ))
            return payables
        finally:
            wb.close()


def _parse_invoice_log(source: Source) -> dict:
    """Return invoice_number -> (subtotal_cents, total_cents) from Dana's partial register."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "tracking.xlsx"
        path.write_bytes(source.content)
        wb = openpyxl.load_workbook(path, data_only=True)
        try:
            sheet_name = next((name for name in wb.sheetnames if "Invoice log" in name), None)
            if sheet_name is None:
                return {}
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            log: dict[str, tuple[int | None, int | None]] = {}
            for row in rows[1:]:
                if not row or not row[2]:
                    continue
                number = str(row[2]).strip()
                subtotal = _money_to_cents(row[4]) if len(row) > 4 else None
                total = _money_to_cents(row[7]) if len(row) > 7 else None
                log[number] = (subtotal, total)
            return log
        finally:
            wb.close()


# ---------------------------------------------------------------------------
# bank statements


def _parse_statement(source: Source, scope: Scope) -> tuple[Statement | None, ExceptionItem | None]:
    text = _pdf_text(source.content)
    if not text.strip():
        text = _ocr_pdf(source.content)
    if not text.strip():
        return None, ExceptionItem(
            f"statement-unreadable:{source.id[:8]}", source.id, "statement-unreadable",
            "Bank statement could not be read",
            (SourceRef(source.id, "page 1"),),
        )

    printed_number = None
    account_match = re.search(r"account\s+([\d-]{8,})", text)
    if account_match:
        printed_number = account_match.group(1)

    observed_pages = tuple(sorted({int(page) for page in re.findall(r"Page\s+(\d+)\s+of", text)}))
    declared_page_match = re.search(r"Page\s+\d+\s+of\s+(\d+)", text)
    declared_pages = int(declared_page_match.group(1)) if declared_page_match else None

    opening_match = re.search(r"Opening balance\s+\$?([\d,]+\.\d{2})", text)
    closing_match = re.search(r"Closing balance\s+\$?([\d,]+\.\d{2})", text)
    withdrawals_match = re.search(r"Total withdrawals:\s*\$?([\d,]+\.\d{2})", text)
    deposits_match = re.search(r"Total deposits:\s*\$?([\d,]+\.\d{2})", text)
    items_match = re.search(r"Number of items:\s*(\d+)", text)

    period_start = None
    period_end = None
    period_match = re.search(r"Statement period:\s*(.+?)\s+to\s+(.+?)\s*$", text, re.MULTILINE)
    if period_match:
        period_start = _parse_date_loose(period_match.group(1))
        period_end = _parse_date_loose(period_match.group(2))

    opening = _parse_money_text(opening_match.group(1)) if opening_match else None
    closing = _parse_money_text(closing_match.group(1)) if closing_match else None
    summary_withdrawals = _parse_money_text(withdrawals_match.group(1)) if withdrawals_match else None
    summary_deposits = _parse_money_text(deposits_match.group(1)) if deposits_match else None
    declared_items = int(items_match.group(1)) if items_match else None

    rows: list[BankLine] = []
    current_page = 1
    running = opening
    lines = text.splitlines()
    for line_number, line in enumerate(lines, start=1):
        page_match = re.search(r"Page\s+(\d+)\s+of", line)
        if page_match:
            current_page = int(page_match.group(1))
        parsed = _parse_statement_row(line, source, current_page, running, scope)
        if parsed is not None:
            rows.append(parsed[0])
            running = parsed[1]

    if printed_number is None:
        return None, ExceptionItem(
            f"statement-unreadable:{source.id[:8]}", source.id, "statement-unreadable",
            "Bank statement has no readable account number",
            (SourceRef(source.id, "page 1"),),
        )

    mapped = EXPECTED_ACCOUNTS.get(scope.clinic_id, {}).get(printed_number)
    issue = None
    account_code = mapped or printed_number
    if mapped is None:
        issue = ExceptionItem(
            f"statement-unmapped:{source.id[:8]}", printed_number, "statement-unmapped",
            f"Printed account number {printed_number} does not match the expected account for clinic {scope.clinic_id}; statement left unmapped",
            (SourceRef(source.id, "page 1"),),
        )

    statement = Statement(
        account_code=account_code,
        period_start=period_start or _scope_period_start(scope),
        period_end=period_end or _scope_period_end(scope),
        observed_pages=observed_pages,
        declared_page_count=declared_pages,
        declared_transaction_count=declared_items,
        opening_balance=Claim(f"opening:{source.id[:8]}", opening, "verified" if opening is not None else "unverified",
                             (SourceRef(source.id, "page 1, opening"),), None if opening is not None else "Opening balance not read"),
        closing_balance=Claim(f"closing:{source.id[:8]}", closing, "verified" if closing is not None else "unverified",
                              (SourceRef(source.id, "page 1, closing"),), None if closing is not None else "Closing balance not read"),
        summary_deposits_cents=summary_deposits,
        summary_withdrawals_cents=summary_withdrawals,
        source=SourceRef(source.id, source.relative_path),
        rows=tuple(rows),
    )
    return statement, issue


def _scope_period_start(scope: Scope) -> date:
    return date.fromisoformat(f"{scope.period}-01")


def _scope_period_end(scope: Scope) -> date:
    from calendar import monthrange

    start = _scope_period_start(scope)
    return start.replace(day=monthrange(start.year, start.month)[1])


def _parse_statement_row(line: str, source: Source, page: int, running: int | None, scope: Scope):
    match = re.match(r"^\s*((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{2})\s+(.+?)\s+(\d[\d,]*\.\d{2})\s+(\d[\d,]*\.\d{2})\s*$", line)
    if not match:
        return None
    date_text, description, amount_text, balance_text = match.groups()
    amount = _parse_money_text(amount_text)
    balance = _parse_money_text(balance_text)
    if amount is None or balance is None:
        return None
    month_name, day_text = date_text.split()
    day = int(day_text)
    start = _scope_period_start(scope)
    line_date = start.replace(day=day)
    movement = amount
    if running is not None:
        delta = balance - running
        if delta != 0:
            movement = delta
    return BankLine(
        id=f"bank:{source.id[:8]}:{line_date.isoformat()}:{description.strip().upper()}:{amount}",
        date=line_date,
        description=description.strip(),
        movement_cents=movement,
        running_balance_cents=balance,
        source=SourceRef(source.id, f"page {page}, line {date_text}"),
    ), balance


def _pdf_text(content: bytes) -> str:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "statement.pdf"
        path.write_bytes(content)
        result = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True)
        return result.stdout.decode("utf-8", errors="replace")


def _ocr_pdf(content: bytes) -> str:
    with tempfile.TemporaryDirectory() as directory:
        pdf_path = Path(directory) / "statement.pdf"
        pdf_path.write_bytes(content)
        prefix = Path(directory) / "page"
        result = subprocess.run(["pdftoppm", "-png", "-r", "200", str(pdf_path), str(prefix)], capture_output=True)
        if result.returncode != 0:
            return ""
        texts: list[str] = []
        for image in sorted(Path(directory).glob("page-*.png")):
            texts.append(_ocr_image_file(image))
        return "\n".join(texts)


def _ocr_image_file(image: Path) -> str:
    """Straighten a scan or photo and OCR it.

    Rotation is measured from word-level positions in the first OCR pass. The
    page is rotated by the detected angle and re-OCR'd; the straightened result
    is used only when it extracts at least as much text as the original, so a
    poor scan is never made worse by resampling.
    """
    original = _ocr_psm(image, "3")
    angle = _detect_rotation(image)
    if abs(angle) < 0.5:
        return original
    try:
        with Image.open(image) as source:
            rotated = source.rotate(angle, resample=Image.BILINEAR, fillcolor="white", expand=True)
        with tempfile.TemporaryDirectory() as directory:
            straightened = Path(directory) / "straightened.png"
            rotated.save(straightened)
            straightened_text = _ocr_psm(straightened, "3")
            if _quality(straightened_text) >= _quality(original):
                return straightened_text
    except Exception:  # noqa: BLE001 - fall back to the unrotated image
        pass
    return original


def _ocr_psm(image: Path, psm: str) -> str:
    ocr = subprocess.run(["tesseract", str(image), "-", "--psm", psm], capture_output=True)
    return ocr.stdout.decode("utf-8", errors="replace")


def _quality(text: str) -> int:
    """Rough OCR quality: money amounts and non-empty lines found."""
    amounts = len(re.findall(r"[\d,]+\.\d{2}", text))
    lines = sum(1 for line in text.splitlines() if line.strip())
    return amounts * 2 + lines


def _ocr_pdf_invoice(content: bytes) -> tuple[str, str | None]:
    """OCR a scan-only invoice PDF, preferring the candidate whose parsed fields
    and arithmetic agree. Deskewing is a fallback, not the default."""
    with tempfile.TemporaryDirectory() as directory:
        pdf_path = Path(directory) / "statement.pdf"
        pdf_path.write_bytes(content)
        prefix = Path(directory) / "page"
        result = subprocess.run(["pdftoppm", "-png", "-r", "200", str(pdf_path), str(prefix)], capture_output=True)
        if result.returncode != 0:
            return "", None
        texts: list[str] = []
        unreliable: str | None = None
        for image in sorted(Path(directory).glob("page-*.png")):
            text, issue = _ocr_image_invoice(image)
            texts.append(text)
            if issue:
                unreliable = issue
        return "\n".join(texts), unreliable


def _ocr_image_invoice(image: Path) -> tuple[str, str | None]:
    """OCR an invoice photo or scan.

    Returns (text, issue). The straightened candidate is used when its parsed
    fields and arithmetic agree better than the original; otherwise the
    text-count score picks the fallback. When neither candidate supports a
    reliable amount, issue is set so the caller can leave amounts unverified
    and flag the invoice for review.
    """
    original = _ocr_psm(image, "3")
    angle = _detect_rotation(image)
    if abs(angle) < 0.5:
        return original, None
    try:
        with Image.open(image) as source:
            rotated = source.rotate(angle, resample=Image.BILINEAR, fillcolor="white", expand=True)
        with tempfile.TemporaryDirectory() as directory:
            straightened_path = Path(directory) / "straightened.png"
            rotated.save(straightened_path)
            straightened = _ocr_psm(straightened_path, "3")
        candidates = [("original", original), ("straightened", straightened)]
        scored = [(name, text, _invoice_consistency(text)) for name, text in candidates]
        best = max(scored, key=lambda item: (item[2], _quality(item[1])))
        if best[2] > 0:
            return best[1], None
        # Neither candidate supports a reliable amount: fall back to the
        # text-count score and flag the invoice for review.
        return max(scored, key=lambda item: _quality(item[1]))[1], "ocr-unreliable"
    except Exception:  # noqa: BLE001 - fall back to the unrotated image
        return original, None


def _ocr_image_invoice_bytes(content: bytes) -> tuple[str, str | None]:
    with tempfile.TemporaryDirectory() as directory:
        image_path = Path(directory) / "invoice.img"
        image_path.write_bytes(content)
        return _ocr_image_invoice(image_path)


def _invoice_consistency(text: str) -> int:
    """Score a candidate by whether its parsed fields and arithmetic agree."""
    parsed = _extract_invoice_text(text, None)
    if parsed is None:
        return 0
    vendor, number, invoice_date, due_date, lines, subtotal, hst, other_tax, gross, hst_rate, _other_reason = parsed
    if not number or invoice_date is None:
        return 0
    score = 0
    if vendor:
        score += 1
    score += 1  # invoice number is present
    line_sum = sum(line[3] for line in lines if line[3] is not None)
    if subtotal is not None and line_sum and abs(line_sum - subtotal) <= 2:
        score += 3
    if subtotal is not None and gross is not None:
        expected = subtotal + (hst or 0) + (other_tax or 0)
        if abs(expected - gross) <= 2:
            score += 3
    if hst_rate is not None:
        score += 1
    return score


def _detect_rotation(image: Path) -> float:
    """Estimate the clockwise rotation angle (degrees) of a page."""
    ocr = subprocess.run(["tesseract", str(image), "-", "--psm", "11", "tsv"], capture_output=True)
    if ocr.returncode != 0:
        return 0.0
    lines: dict[tuple, list] = {}
    for line in ocr.stdout.decode("utf-8", errors="replace").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) != 12 or not parts[11].strip():
            continue
        try:
            conf = float(parts[10])
        except ValueError:
            continue
        if conf <= 50:
            continue
        key = (parts[2], parts[3], parts[4])
        lines.setdefault(key, []).append((int(parts[6]), int(parts[7])))
    slopes: list[float] = []
    for words in lines.values():
        if len(words) < 2:
            continue
        xs = [w[0] for w in words]
        ys = [w[1] for w in words]
        if max(xs) - min(xs) < 50:
            continue
        mean_x = sum(xs) / len(xs)
        mean_y = sum(ys) / len(ys)
        numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
        denominator = sum((x - mean_x) ** 2 for x in xs)
        if denominator == 0:
            continue
        slopes.append(math.degrees(math.atan(numerator / denominator)))
    if not slopes:
        return 0.0
    slopes.sort()
    return slopes[len(slopes) // 2]


# ---------------------------------------------------------------------------
# invoices


def _contradictory_amounts(line_sum: int, subtotal: int | None, hst: int | None,
                          other_tax: int | None, gross: int | None) -> tuple[str, ...]:
    """Return the names of amounts whose printed values disagree with each other."""
    contradictory: list[str] = []
    if subtotal is not None and line_sum and abs(line_sum - subtotal) > 2:
        contradictory.append("subtotal")
    if subtotal is not None and gross is not None:
        expected = subtotal + (hst or 0) + (other_tax or 0)
        if abs(expected - gross) > 2:
            if hst is not None and hst > 0:
                contradictory.append("hst")
            contradictory.append("gross")
    if hst is not None and gross is not None and hst > gross:
        if "hst" not in contradictory:
            contradictory.append("hst")
    if line_sum and gross is not None and line_sum > gross:
        if "gross" not in contradictory:
            contradictory.append("gross")
    return tuple(dict.fromkeys(contradictory))


def _mismatch_message(contradictory: tuple[str, ...], line_sum: int, subtotal: int | None,
                      hst: int | None, other_tax: int | None, gross: int | None) -> str:
    parts: list[str] = []
    if "subtotal" in contradictory:
        parts.append(f"visible lines sum to {line_sum} cents, but the printed subtotal is {subtotal} cents")
    if "hst" in contradictory:
        parts.append("the printed HST does not reconcile with the subtotal and total")
    if "gross" in contradictory:
        parts.append("the printed total does not reconcile with the subtotal and tax")
    return "; ".join(parts) if parts else "Amounts do not reconcile"


def _parse_invoice(source: Source, scope: Scope) -> tuple[Invoice | None, ExceptionItem | None]:
    suffix = Path(source.relative_path).suffix.lower()
    unreliable = None
    if suffix == ".pdf":
        text = _pdf_text(source.content)
        if not text.strip():
            text, unreliable = _ocr_pdf_invoice(source.content)
    else:
        text, unreliable = _ocr_image_invoice_bytes(source.content)
    if not text.strip():
        return None, ExceptionItem(
            f"invoice-unreadable:{source.id[:8]}", source.id, "invoice-unreadable",
            "Invoice could not be read",
            (SourceRef(source.id, "page 1"),),
        )

    parsed = _extract_invoice_text(text, source)
    if parsed is None:
        return None, ExceptionItem(
            f"invoice-unidentified:{source.id[:8]}", source.id, "invoice-unidentified",
            "Invoice has no usable identifiers",
            (SourceRef(source.id, "page 1"),),
        )

    vendor, invoice_number, invoice_date, due_date, lines, subtotal, hst, other_tax, gross, hst_rate, other_tax_reason = parsed
    if not vendor or not invoice_number or invoice_date is None:
        return None, ExceptionItem(
            f"invoice-unidentified:{source.id[:8]}", source.id, "invoice-unidentified",
            "Invoice is missing vendor, number, or date",
            (SourceRef(source.id, "page 1"),),
        )

    refs = (SourceRef(source.id, "page 1"),)
    line_ref = SourceRef(source.id, "page 1, lines")
    invoice_lines = tuple(
        InvoiceLine(description=line_desc, quantity=line_qty, unit_price=line_price,
                    amount_cents=line_amount, source=line_ref)
        for line_desc, line_qty, line_price, line_amount in lines
    )

    line_sum = sum(line.amount_cents for line in invoice_lines if line.amount_cents is not None)
    contradictory = _contradictory_amounts(line_sum, subtotal, hst, other_tax, gross)

    hst_rate_claim = None
    if hst_rate is not None:
        hst_rate_claim = Claim(f"hst-rate:{invoice_number}", hst_rate, "verified",
                              (SourceRef(source.id, "page 1, totals area"),))

    # Identifiers (vendor, number, date) are preserved even when the amounts
    # contradict. Contradictory amounts are left unverified and flagged for review.
    def _claim(kind, value, reason_missing):
        if value is None:
            reason = reason_missing
            status = "unverified"
        elif kind in contradictory or unreliable:
            reason = "Amounts unverified: OCR did not agree"
            status = "unverified"
        else:
            reason = None
            status = "verified"
        return Claim(f"{kind}:{invoice_number}", value, status, refs, reason)

    subtotal_claim = _claim("subtotal", subtotal, "Subtotal not readable")
    if hst is None and hst_rate is not None:
        hst_claim = _claim("hst", hst, f"HST {hst_rate}% printed; amount obscured")
    else:
        hst_claim = _claim("hst", hst, "HST not readable")
    if other_tax_reason and other_tax is None:
        other_tax_claim = _claim("other-tax", other_tax, other_tax_reason)
    else:
        other_tax_claim = _claim("other-tax", other_tax, "Other tax not readable")
    gross_claim = _claim("gross", gross, "Gross total is obscured or not readable")

    verification_issue = None
    if unreliable:
        verification_issue = ExceptionItem(
            f"invoice-unreliable:{invoice_number}", f"invoice:{invoice_number}",
            "ocr-unreliable",
            "Neither OCR candidate supports a reliable amount; amounts left unverified",
            refs,
        )
    elif contradictory:
        verification_issue = ExceptionItem(
            f"invoice-amounts-mismatch:{invoice_number}", f"invoice:{invoice_number}",
            "invoice-amounts-mismatch",
            _mismatch_message(contradictory, line_sum, subtotal, hst, other_tax, gross),
            refs,
        )

    invoice = Invoice(
        id=f"invoice:{invoice_number}",
        vendor=vendor,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        due_date=due_date,
        lines=invoice_lines,
        subtotal=subtotal_claim,
        hst=hst_claim,
        other_tax=other_tax_claim,
        gross_total=gross_claim,
        hst_rate=hst_rate_claim,
    )
    return invoice, verification_issue


def _ocr_image(content: bytes) -> str:
    with tempfile.TemporaryDirectory() as directory:
        image_path = Path(directory) / "invoice.img"
        image_path.write_bytes(content)
        return _ocr_image_file(image_path)


def _extract_invoice_text(text: str, source: Source):
    raw_lines = [line for line in text.splitlines() if line.strip()]

    # Vendor: the first line, with the header text stripped.
    vendor = None
    for line in raw_lines[:2]:
        candidate = line.strip()
        candidate = re.sub(r"(?:Amount due|Your bill|Invoice|INVOICE)\s*(?:\(CAD\))?", "", candidate, flags=re.IGNORECASE).strip()
        candidate = candidate.rstrip(".").strip()
        if candidate:
            vendor = candidate
            break

    number_match = re.search(r"(?:Invoice\s*(?:#|number|no\.?)|Bill\s+number)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-\.]+)", text)
    invoice_number = number_match.group(1) if number_match else None

    date_match = re.search(r"(?:Invoice\s+date|Billing\s+date|^Date\s+)\s*[:]?\s*([^\n]+)", text, re.MULTILINE)
    invoice_date = _parse_date_loose(date_match.group(1)) if date_match else None

    due_match = re.search(r"(?:Due\s+date|Pay\s+by|Terms[^\n]*?due\s+)\s*[:]?\s*([^\n]+?)(?:\n|$)", text)
    due_date = _parse_date_loose(due_match.group(1)) if due_match else None

    # Lines (items). The description may itself contain numbers (e.g. "Chemistry
    # Panel 17"), so the qty is the last integer before the two money columns.
    line_pattern = re.compile(r"^\s*(.*?)\s+(\d+(?:\.\d+)?)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$")
    amount_line_pattern = re.compile(r"^\s*(.*?)\s{2,}(\$?[\d,]+\.\d{2})\s*$")
    lines_data: list[tuple[str, Decimal | None, Decimal | None, int | None]] = []
    for raw_line in raw_lines:
        match = line_pattern.match(raw_line)
        if match:
            description, qty_text, price_text, amount_text = match.groups()
            description = description.strip()
            if not description or len(description) < 4:
                continue
            if re.search(r"(?:Subtotal|HST|GST|Net amount|Balance due|Total|Amount due|Grand|Current charges|Previous balance|Tax|Register|RST)", description):
                continue
            try:
                qty = Decimal(qty_text)
                price = Decimal(price_text.replace(",", ""))
                amount = _money_to_cents(amount_text)
            except Exception:  # noqa: BLE001
                continue
            if amount is None:
                continue
            lines_data.append((description, qty, price, amount))
            continue
        # Two-column lines (e.g. utility bills): description then amount.
        match = amount_line_pattern.match(raw_line)
        if match:
            description, amount_text = match.groups()
            description = description.strip()
            if not description or len(description) < 4:
                continue
            if re.search(r"(?:Subtotal|HST|GST|Net amount|Balance due|Total|Amount due|Grand|Current charges|Previous balance|Tax|Register|Charges this period|RST)", description):
                continue
            amount = _money_to_cents(amount_text)
            if amount is None:
                continue
            lines_data.append((description, None, None, amount))

    # Totals: find the line that carries the label and read its amount.
    subtotal = _total_from_lines(raw_lines, ("Subtotal", "Net amount", "Current charges"))
    hst = _total_from_lines(raw_lines, ("HST", "GST", "Tax (HST"))
    if re.search(r"HST\s+Exempt|HST\s+is\s+exempt", text):
        hst = 0
    gross = _total_from_lines(raw_lines, ("Balance due", "Total due", "Total amount due"))
    other_tax, other_tax_reason = _other_tax_state(raw_lines, subtotal, hst, gross)

    # The printed rate may be visible even when the tax amount is obscured.
    rate_match = re.search(r"HST\s*(?:\()?(\d+(?:\.\d+)?)\s*%", text)
    hst_rate = Decimal(rate_match.group(1)) if rate_match else None

    return (vendor, invoice_number, invoice_date, due_date, lines_data, subtotal, hst,
            other_tax, gross, hst_rate, other_tax_reason)


def _other_tax_state(raw_lines: list[str], subtotal: int | None, hst: int | None,
                     gross: int | None) -> tuple[int | None, str | None]:
    """Classify the separate-tax evidence.

    Returns (amount, reason). A visible separate-tax line with a readable
    amount is verified; a visible line with an unreadable amount is unverified;
    no separate-tax line with a reconciling total is a supported absence;
    anything else preserves uncertainty.
    """
    label_line = next((line for line in raw_lines
                       if re.search(r"(?:Ontario\s+RST|RST|Other\s+tax)", line, re.IGNORECASE)), None)
    if label_line is not None:
        amount_match = re.search(r"([\d,]+\.\d{2})", label_line)
        if amount_match:
            return _money_to_cents(amount_match.group(1)), None
        label = "Ontario RST" if "RST" in label_line.upper() else "Other tax"
        return None, f"{label} printed; amount obscured"

    # No separate-tax line: the supported absence needs a fully readable,
    # reconciling tax area.
    if subtotal is not None and hst is not None and gross is not None:
        if abs(subtotal + hst - gross) <= 2:
            return 0, None
    return None, "Other tax area cannot be read"


def _total_from_lines(raw_lines: list[str], labels: tuple[str, ...]) -> int | None:
    for line in raw_lines:
        if any(label in line for label in labels):
            match = re.search(r"([\d,]+\.\d{2})", line)
            if match:
                return _money_to_cents(match.group(1))
    return None


# ---------------------------------------------------------------------------
# contracts


def _parse_contract(source: Source, scope: Scope) -> list[ContractVersion]:
    text = _pdf_text(source.content)
    if not text.strip():
        text = _ocr_pdf(source.content)
    if not text.strip():
        raise ValueError("Contract has no readable text")

    vendor_line = _contract_vendor(text)
    agreement_id = f"agreement:{_slugify(vendor_line)}"
    versions: list[ContractVersion] = []

    amendment_markers = list(re.finditer(r"(?:AMENDMENT|AMENDING)\s+(?:AGREEMENT\s+)?No\.?\s*(\d+)", text, re.IGNORECASE))
    sections = []
    if amendment_markers:
        sections = [text[: amendment_markers[0].start()]]
        for index, marker in enumerate(amendment_markers):
            end = amendment_markers[index + 1].start() if index + 1 < len(amendment_markers) else len(text)
            sections.append(text[marker.start():end])
    else:
        sections = [text]

    previous_version_id = None
    for index, section in enumerate(sections):
        rate = _contract_rate(section)
        effective = _contract_effective(section)
        if rate is None:
            continue
        version_id = f"version:{_slugify(vendor_line)}:{index + 1}"
        versions.append(ContractVersion(
            agreement_id=agreement_id,
            version_id=version_id,
            vendor=vendor_line,
            clinic_id=scope.clinic_id,
            effective_date=effective or date(2025, 1, 1),
            end_date=None,
            rate_cents=rate,
            approval_status="approved",
            source=SourceRef(source.id, "page 1"),
            predecessor_version_id=previous_version_id,
        ))
        previous_version_id = version_id

    return versions


def _contract_vendor(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        match = re.search(r"Between\s+(.+?)\s*\(the", line)
        if match:
            return match.group(1).strip().rstrip(".")
    for line in lines:
        if re.search(r"(?:AGREEMENT|LEASE|SUBSCRIPTION|SERVICES)", line):
            continue
        return line
    return lines[0] if lines else "Unknown"


def _contract_rate(text: str) -> int | None:
    match = re.search(r"\$([\d,]+(?:\.\d{2})?)\s*per\s*month", text, re.IGNORECASE)
    if match:
        return _money_to_cents(match.group(1))
    return None


def _contract_effective(text: str) -> date | None:
    match = re.search(
        r"(?:Effective\s+date|Commencement\s+date|takes?\s+effect\s+on|effective\s+on|payable\s+from|from)\s*:?\s*((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})",
        text,
        re.IGNORECASE,
    )
    if match:
        return _parse_date_loose(match.group(1))
    return None


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
