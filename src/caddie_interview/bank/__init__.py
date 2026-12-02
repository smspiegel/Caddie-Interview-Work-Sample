"""Bank reconciliation for the month-end close.

Matches visible statement lines to GL cash rows, reports coverage against the
declared statement, and separates ordinary unmatched items from claims that
cannot be verified because of missing statement coverage.
"""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date

from ..contracts import (
    BankLine,
    BankMatch,
    Claim,
    Coverage,
    ExceptionItem,
    GLLine,
    IntakeResult,
    SourceRef,
    Statement,
)

# Cash-moving GL source codes that represent money in/out of a bank account.
CASH_SOURCE_CODES = ("DEP", "PMT", "PAY", "TRF")

_PAGE_RE = re.compile(r"page\s+(\d+)", re.IGNORECASE)

# Transaction-type keywords that describe the shape of a line, not the party or
# the specific transaction. An unrelated row may share these with a statement
# description without being the same transaction, so they are not evidence.
_GENERIC_TOKENS = {
    "DEPOSIT", "WITHDRAWAL", "PAYMENT", "SETTLEMENT", "EFT", "ACH", "CARD",
    "FEES", "FEE", "INTEREST", "ACCOUNT", "BANK", "SERVICE", "FUNDING",
    "FUND", "COMPANY", "NOTE", "NOTES", "PAY", "OVERDRAFT", "CHARGE",
    "CREDIT", "DEBIT", "TRANSACTION",
}


def reconcile(data: IntakeResult, prior_items: tuple[ExceptionItem, ...] = ()):
    statements = data.statements
    gl_cash = [
        line
        for line in data.gl_lines
        if line.source_code in CASH_SOURCE_CODES
        and line.account_code in {s.account_code for s in statements}
    ]
    used_gl_ids: set[str] = set()
    ambiguous_gl_ids: set[str] = set()
    matches: list[BankMatch] = []
    exceptions: list[ExceptionItem] = []
    claims: list[Claim] = []
    coverage: list[Coverage] = []

    for statement in statements:
        # ---- checks -----------------------------------------------------
        _check_dates(statement, data.scope, exceptions)
        _check_balances(statement, exceptions)

        # ---- coverage ----------------------------------------------------
        visible_deposits = sum(r.movement_cents for r in statement.rows if r.movement_cents > 0)
        visible_withdrawals = sum(-r.movement_cents for r in statement.rows if r.movement_cents < 0)
        missing_pages = _missing_pages(statement)
        summary_deposits = statement.summary_deposits_cents
        summary_withdrawals = statement.summary_withdrawals_cents
        unseen_deposits = (
            summary_deposits - visible_deposits if summary_deposits is not None else None
        )
        unseen_withdrawals = (
            summary_withdrawals - visible_withdrawals if summary_withdrawals is not None else None
        )
        unseen_net = None
        if unseen_deposits is not None and unseen_withdrawals is not None:
            unseen_net = unseen_deposits - unseen_withdrawals
        coverage.append(
            Coverage(
                account_code=statement.account_code,
                observed_row_count=len(statement.rows),
                declared_row_count=statement.declared_transaction_count,
                missing_pages=missing_pages,
                unseen_deposits_cents=unseen_deposits,
                unseen_withdrawals_cents=unseen_withdrawals,
                unseen_net_cents=unseen_net,
            )
        )

        # ---- matches -----------------------------------------------------
        gap_dates = _gap_date_range(statement)
        for line in statement.rows:
            match = _match_line(line, statement, gl_cash, used_gl_ids, ambiguous_gl_ids)
            if match is None:
                # No candidate GL entry: ordinary unmatched line.
                exceptions.append(_exception(
                    line.id, "unmatched_bank_line",
                    f"Bank line {line.id} has no matching GL entry",
                    line.source,
                ))
                continue
            matches.append(match)
            if match.status == "verified":
                used_gl_ids.update(match.gl_row_ids)
            elif match.status == "unverified":
                # Ambiguous candidates left for review: no rows are consumed.
                exceptions.append(_exception(
                    line.id, "ambiguous_match",
                    f"Bank line {line.id} matches multiple GL candidates",
                    line.source,
                ))

        # ---- GL rows that did not clear ----------------------------------
        for line in gl_cash:
            if line.account_code != statement.account_code:
                continue
            if line.id in used_gl_ids or line.id in ambiguous_gl_ids:
                continue
            in_gap = (
                gap_dates is not None
                and gap_dates[0] < line.posting_date < gap_dates[1]
            )
            if in_gap:
                # Missing statement coverage: cannot be verified individually.
                claims.append(Claim(
                    f"claim:{line.id}", line.debit_cents or line.credit_cents,
                    "unverified", (line.source,),
                    "Cannot verify from supplied statement",
                ))
                exceptions.append(_exception(
                    line.id, "unverifiable_coverage",
                    f"GL entry {line.id} cannot be verified from supplied statement",
                    line.source,
                ))
            else:
                exceptions.append(_exception(
                    line.id, "unmatched_gl_row",
                    f"GL entry {line.id} has no matching bank line",
                    line.source,
                ))

        # ---- aggregate unseen totals as claims ----------------------------
        if unseen_deposits is not None or unseen_withdrawals is not None:
            ref = statement.source
            if unseen_deposits is not None:
                claims.append(Claim(
                    f"claim:unseen-deposits:{statement.account_code}",
                    unseen_deposits, "unverified", (ref,),
                    "Unseen deposits within missing statement coverage",
                ))
            if unseen_withdrawals is not None:
                claims.append(Claim(
                    f"claim:unseen-withdrawals:{statement.account_code}",
                    unseen_withdrawals, "unverified", (ref,),
                    "Unseen withdrawals within missing statement coverage",
                ))

    # ---- carry forward unresolved items ----------------------------------
    exceptions = list(prior_items) + exceptions

    from ..contracts import BankResult

    return BankResult(
        coverage=tuple(coverage),
        matches=tuple(matches),
        claims=tuple(claims),
        exceptions=tuple(exceptions),
        statements=data.statements,
        gl_openings=data.gl_openings,
        gl_lines=data.gl_lines,
    )


# ---------------------------------------------------------------------------
# helpers


def _check_dates(statement: Statement, scope, exceptions: list[ExceptionItem]) -> None:
    if statement.period_start > statement.period_end:
        exceptions.append(_exception(
            statement.source.source_id, "invalid_period",
            f"Statement period is invalid: {statement.period_start} > {statement.period_end}",
            statement.source,
        ))
    # The statement period should cover the scope month.
    year, month = int(scope.period[:4]), int(scope.period[5:7])
    scope_start = date(year, month, 1)
    scope_end = date(year, month, monthrange(year, month)[1])
    if statement.period_start > scope_start or statement.period_end < scope_end:
        exceptions.append(_exception(
            statement.source.source_id, "period_mismatch",
            f"Statement period {statement.period_start}..{statement.period_end} does not cover scope period {scope.period}",
            statement.source,
        ))
    for line in statement.rows:
        if line.date < statement.period_start or line.date > statement.period_end:
            exceptions.append(_exception(
                line.id, "row_date_outside_period",
                f"Bank line {line.id} is outside the statement period",
                line.source,
            ))


def _check_balances(statement: Statement, exceptions: list[ExceptionItem]) -> None:
    opening = statement.opening_balance
    closing = statement.closing_balance
    if opening.value is None or closing.value is None:
        return
    if opening.status != "verified" or closing.status != "verified":
        return
    deposits = statement.summary_deposits_cents
    withdrawals = statement.summary_withdrawals_cents
    if deposits is None or withdrawals is None:
        return
    expected = opening.value + deposits - withdrawals
    if expected != closing.value:
        exceptions.append(_exception(
            statement.source.source_id, "balance_arithmetic",
            f"Balance arithmetic failed: opening {opening.value} + deposits {deposits} "
            f"- withdrawals {withdrawals} = {expected}, expected closing {closing.value}",
            statement.source,
        ))


def _missing_pages(statement: Statement) -> tuple[int, ...]:
    declared = statement.declared_page_count
    if declared is None:
        return ()
    observed = set(statement.observed_pages)
    return tuple(p for p in range(1, declared + 1) if p not in observed)


def _page_of(line: BankLine) -> int | None:
    match = _PAGE_RE.search(line.source.locator)
    return int(match.group(1)) if match else None


def _gap_date_range(statement: Statement) -> tuple[date, date] | None:
    missing = set(_missing_pages(statement))
    if not missing:
        return None
    pages = [(_page_of(line), line.date) for line in statement.rows]
    pages = [(p, d) for p, d in pages if p is not None]
    if not pages:
        return None
    # Rows before the first missing page and after the last missing page.
    first_missing = min(missing)
    last_missing = max(missing)
    before = [d for p, d in pages if p < first_missing]
    after = [d for p, d in pages if p > last_missing]
    if not before or not after:
        return None
    return (max(before), min(after))


def _exception(subject_id: str, code: str, message: str, ref: SourceRef) -> ExceptionItem:
    return ExceptionItem(
        id=f"{code}:{subject_id}",
        subject_id=subject_id,
        code=code,
        message=message,
        refs=(ref,),
    )


def _evidence_matches(description: str, line: GLLine) -> bool:
    description = description.upper()
    # Independent evidence: a meaningful party or transaction token from the
    # counterparty or memo must appear in the bank description. Generic
    # transaction keywords are not evidence.
    for field in (line.counterparty, line.memo):
        if not field:
            continue
        for token in re.split(r"[^A-Za-z0-9]+", field.upper()):
            if len(token) < 4 or token in _GENERIC_TOKENS:
                continue
            if token in description:
                return True
    return False


def _amount(line: GLLine) -> int:
    # Deposits debit the bank account; withdrawals credit it.
    return line.debit_cents if line.debit_cents else -line.credit_cents


def _match_line(line: BankLine, statement: Statement, gl_cash: list[GLLine],
                used_gl_ids: set[str], ambiguous_gl_ids: set[str] | None = None) -> BankMatch | None:
    movement = line.movement_cents
    # Filter by timing and evidence before testing split sums: a candidate must
    # belong to the same account and sign, be dated the same day as the bank line
    # (a supported date relationship), not already be consumed, and carry a
    # meaningful party or transaction reference.
    candidates = [
        gl for gl in gl_cash
        if gl.account_code == statement.account_code
        and gl.id not in used_gl_ids
        and gl.posting_date == line.date
        and ((movement >= 0 and gl.debit_cents > 0) or (movement < 0 and gl.credit_cents > 0))
        and _evidence_matches(line.description, gl)
    ]
    if not candidates:
        return None

    # Single-row match.
    single = [gl for gl in candidates if abs(_amount(gl)) == abs(movement)]
    if len(single) == 1:
        return BankMatch(line.id, (single[0].id,), movement, "verified",
                         None, (line.source, single[0].source))
    if len(single) > 1:
        if ambiguous_gl_ids is not None:
            ambiguous_gl_ids.update(gl.id for gl in single)
        return BankMatch(line.id, (), movement, "unverified",
                         "Ambiguous equal-amount candidates", (line.source,))

    # One-to-many match: bounded subset search over the evidenced candidates.
    subsets = _subsets_summing(candidates, movement)
    if not subsets:
        return None
    if len(subsets) > 1:
        if ambiguous_gl_ids is not None:
            ambiguous_gl_ids.update(gl.id for subset in subsets for gl in subset)
        return BankMatch(line.id, (), movement, "unverified",
                         "Ambiguous candidate combinations", (line.source,))
    subset = subsets[0]
    return BankMatch(
        line.id, tuple(gl.id for gl in subset), movement, "verified",
        None, (line.source,) + tuple(gl.source for gl in subset),
    )


def _subsets_summing(candidates: list[GLLine], movement: int,
                     max_size: int = 4, max_results: int = 3) -> list[list[GLLine]]:
    """Small bounded subsets of candidates whose amounts sum to movement."""
    target = abs(movement)
    results: list[list[GLLine]] = []

    def search(index, chosen, total):
        if len(results) >= max_results:
            return
        if len(chosen) > max_size:
            return
        if index >= len(candidates):
            if total == target and chosen:
                results.append(list(chosen))
            return
        current = candidates[index]
        # Branch without the current candidate.
        search(index + 1, chosen, total)
        # Branch with the current candidate, bounded by the target.
        new_total = total + abs(_amount(current))
        if new_total <= target:
            search(index + 1, chosen + [current], new_total)

    search(0, [], 0)
    return results
