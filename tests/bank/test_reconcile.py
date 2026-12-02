"""Bank reconciliation tests.

These tests reproduce the September operating-statement scenario against fixtures,
because the Intake module (which parses the real PDFs) is owned by another agent.
They pin the reconcile behavior the brief requires:

- Pawsure's September 4 split deposit of $4,180.00 matching two GL entries
  ($2,100.00 and $2,080.00) as a one-to-many match.
- Coverage of 53 of 73 operating transactions with missing page 3.
- Aggregate unseen deposits of $53,067.94 and withdrawals of $50,677.29.
- An ambiguous equal-amount match left for review.
- Absent bank evidence returning an empty evidence collection.
"""

from datetime import date
from hashlib import sha256

from caddie_interview.bank import reconcile
from caddie_interview.contracts import (
    BankLine,
    Claim,
    ExceptionItem,
    GLLine,
    GLOpening,
    IntakeResult,
    Scope,
    Source,
    SourceRef,
    Statement,
)

SCOPE = Scope("lakeshore", "2026-09")


def _source(path, content=b"fixture", role="statement"):
    return Source(sha256(content).hexdigest(), path, role, content)


def _statement_source(path="bank_statements/operating.pdf", content=b"statement fixture"):
    return _source(path, content, "statement")


def _gl_source(path="GL_Export_Sep2026.xlsx", content=b"ledger fixture"):
    return _source(path, content, "gl")


def _bank_line(row_id, row_date, description, movement_cents, page=1, ref=None):
    src = _statement_source()
    ref = ref or SourceRef(src.id, f"page {page}, line 1")
    return BankLine(row_id, row_date, description, movement_cents, None, ref)


def _gl_cash_line(
    row_id,
    row_date,
    journal_id,
    source_code,
    counterparty,
    memo,
    debit_cents,
    credit_cents,
    account_code="1000",
    account_name="Operating bank account",
):
    src = _gl_source()
    return GLLine(
        row_id,
        row_date,
        journal_id,
        source_code,
        account_code,
        account_name,
        counterparty,
        memo,
        debit_cents,
        credit_cents,
        SourceRef(src.id, "General ledger!A5"),
    )


def _statement(
    account_code,
    rows,
    observed_pages=(1, 2, 4),
    declared_page_count=4,
    declared_transaction_count=73,
    summary_deposits=None,
    summary_withdrawals=None,
    opening_balance=6_184_217,
    closing_balance=None,
    period_start=date(2026, 9, 1),
    period_end=date(2026, 9, 30),
    opening_verified=True,
    closing_verified=False,
):
    src = _statement_source()
    ref = SourceRef(src.id, "page 1")
    return Statement(
        account_code,
        period_start,
        period_end,
        observed_pages,
        declared_page_count,
        declared_transaction_count,
        Claim("opening", opening_balance, "verified" if opening_verified else "unverified", (ref,)),
        Claim("closing", closing_balance, "verified" if closing_verified else "unverified", (ref,)),
        summary_deposits,
        summary_withdrawals,
        ref,
        tuple(rows),
    )


def _intake(statements, gl_lines, openings=(), scope=SCOPE):
    return IntakeResult(
        scope=scope,
        gl_lines=tuple(gl_lines),
        gl_openings=tuple(openings),
        statements=tuple(statements),
    )


def _unseen_target():
    # September aggregate corroboration figures.
    return 5_306_794, 5_067_729  # deposits, withdrawals


def test_coverage_reports_observed_declared_and_unseen_totals():
    rows = []
    for i in range(53):
        # Deterministic mix of deposits and withdrawals.
        if i % 2 == 0:
            rows.append(_bank_line(f"row:{i}", date(2026, 9, 2 + (i % 28)), "DEPOSIT", 100_000, page=1))
        else:
            rows.append(_bank_line(f"row:{i}", date(2026, 9, 2 + (i % 28)), "WITHDRAWAL", -50_000, page=1))

    visible_deposits = sum(r.movement_cents for r in rows if r.movement_cents > 0)
    visible_withdrawals = sum(-r.movement_cents for r in rows if r.movement_cents < 0)
    unseen_deposits, unseen_withdrawals = _unseen_target()
    statement = _statement(
        "1000",
        rows,
        summary_deposits=visible_deposits + unseen_deposits,
        summary_withdrawals=visible_withdrawals + unseen_withdrawals,
    )
    result = reconcile(_intake((statement,), []), ())

    assert len(result.coverage) == 1
    coverage = result.coverage[0]
    assert coverage.account_code == "1000"
    assert coverage.observed_row_count == 53
    assert coverage.declared_row_count == 73
    assert coverage.missing_pages == (3,)
    assert coverage.unseen_deposits_cents == unseen_deposits
    assert coverage.unseen_withdrawals_cents == unseen_withdrawals
    assert coverage.unseen_net_cents == unseen_deposits - unseen_withdrawals


def test_pawsure_split_deposit_matches_two_gl_rows():
    src = _statement_source()
    pawsure_line = _bank_line(
        "bank:pawsure", date(2026, 9, 4), "EFT DEPOSIT PAWSURE PET INS", 418_000, page=1,
        ref=SourceRef(src.id, "page 1, line 12"),
    )
    statement = _statement("1000", [pawsure_line], summary_deposits=418_000, summary_withdrawals=0)
    gl_rows = [
        _gl_cash_line("gl:4125", date(2026, 9, 4), "JE-4125", "DEP",
                      "Pawsure Pet Insurance", "Claim 88213, Baxter (Nguyen)", 210_000, 0),
        _gl_cash_line("gl:4126", date(2026, 9, 4), "JE-4126", "DEP",
                      "Pawsure Pet Insurance", "Claim 88301, Luna (Osei)", 208_000, 0),
    ]
    result = reconcile(_intake((statement,), gl_rows), ())

    match = next((m for m in result.matches if m.bank_row_id == "bank:pawsure"), None)
    assert match is not None
    assert match.status == "verified"
    assert set(match.gl_row_ids) == {"gl:4125", "gl:4126"}
    assert match.movement_cents == 418_000


def test_ambiguous_equal_amount_match_is_left_for_review():
    src = _statement_source()
    line = _bank_line("bank:dup", date(2026, 9, 4), "EFT PAYMENT ACME CO", -100_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 5"))
    statement = _statement("1000", [line], summary_deposits=0, summary_withdrawals=100_000)
    gl_rows = [
        _gl_cash_line("gl:a", date(2026, 9, 4), "JE-A", "PMT", "Acme Co", "Invoice 1", 0, 100_000),
        _gl_cash_line("gl:b", date(2026, 9, 4), "JE-B", "PMT", "Acme Co", "Invoice 2", 0, 100_000),
    ]
    result = reconcile(_intake((statement,), gl_rows), ())

    match = next((m for m in result.matches if m.bank_row_id == "bank:dup"), None)
    assert match is not None
    assert match.status == "unverified"
    # The two candidate GL rows must not both be consumed by one confirmed match.
    assert match.gl_row_ids == ()
    # ...and they must not be double-reported as ordinary unmatched GL rows.
    assert not any(e.subject_id == "gl:a" and e.code == "unmatched_gl_row" for e in result.exceptions)
    assert not any(e.subject_id == "gl:b" and e.code == "unmatched_gl_row" for e in result.exceptions)


def test_absent_bank_evidence_returns_empty_matches():
    result = reconcile(_intake((), []), ())
    assert result.matches == ()
    assert result.coverage == ()
    assert result.claims == ()


def test_empty_statement_returns_empty_matches_and_zero_coverage():
    statement = _statement("1000", [], declared_transaction_count=10, summary_deposits=0, summary_withdrawals=0)
    result = reconcile(_intake((statement,), []), ())
    assert result.matches == ()
    assert len(result.coverage) == 1
    assert result.coverage[0].observed_row_count == 0


def test_one_account_missing_other_remains_usable():
    rows = [_bank_line("bank:1", date(2026, 9, 4), "BRANCH DEPOSIT KESTREL", 50_000, page=1)]
    operating = _statement("1000", rows, declared_transaction_count=1,
                            summary_deposits=50_000, summary_withdrawals=0)
    # Payroll statement is missing entirely.
    gl_rows = [
        _gl_cash_line("gl:1", date(2026, 9, 4), "JE-1", "DEP", "Kestrel", "Settlement", 50_000, 0),
    ]
    result = reconcile(_intake((operating,), gl_rows), ())
    assert len(result.coverage) == 1
    assert result.coverage[0].account_code == "1000"
    assert result.matches


def test_unmatched_visible_rows_become_exceptions():
    src = _statement_source()
    line = _bank_line("bank:orphan", date(2026, 9, 4), "EFT DEPOSIT ORPHAN", 75_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 3"))
    statement = _statement("1000", [line], declared_transaction_count=1,
                           summary_deposits=75_000, summary_withdrawals=0)
    result = reconcile(_intake((statement,), []), ())
    assert result.matches == ()
    assert any(item.code == "unmatched_bank_line" for item in result.exceptions)


def test_unverifiable_gap_rows_kept_separate_from_ordinary_unmatched():
    # Statement with missing page 3: a GL row dated in the gap cannot be verified.
    src = _statement_source()
    visible_before = _bank_line("bank:before", date(2026, 9, 2), "BRANCH DEPOSIT", 100_000, page=1,
                                ref=SourceRef(src.id, "page 1, line 2"))
    visible_after = _bank_line("bank:after", date(2026, 9, 26), "BRANCH DEPOSIT", 100_000, page=4,
                               ref=SourceRef(src.id, "page 4, line 1"))
    statement = _statement(
        "1000", [visible_before, visible_after], observed_pages=(1, 4), declared_page_count=4,
        declared_transaction_count=10, summary_deposits=200_000, summary_withdrawals=0,
    )
    gap_gl = _gl_cash_line("gl:gap", date(2026, 9, 20), "JE-GAP", "DEP",
                           "Kestrel", "Card settlement", 500_000, 0)
    ordinary_gl = _gl_cash_line("gl:ord", date(2026, 9, 2), "JE-ORD", "PMT",
                                "Acme", "Invoice 9", 0, 100_000)
    result = reconcile(_intake((statement,), [gap_gl, ordinary_gl]), ())
    gap_exceptions = [i for i in result.exceptions if i.subject_id == "gl:gap"]
    ordinary_exceptions = [i for i in result.exceptions if i.subject_id == "gl:ord"]
    assert any(e.code == "unverifiable_coverage" for e in gap_exceptions)
    assert any(e.code == "unmatched_gl_row" for e in ordinary_exceptions)


def test_prior_items_are_carried_forward():
    prior = ExceptionItem(
        "prior:1", "bank:old", "unmatched_bank_line", "Carried open",
        (SourceRef("old-source", "page 1"),),
    )
    statement = _statement("1000", [], declared_transaction_count=0,
                           summary_deposits=0, summary_withdrawals=0)
    result = reconcile(_intake((statement,), []), (prior,))
    assert any(item.id == "prior:1" for item in result.exceptions)


def test_balance_arithmetic_mismatch_is_flagged():
    # Opening 1,000 + deposits 500 - withdrawals 0 = 1,500, but closing is 1,200.
    src = _statement_source()
    line = _bank_line("bank:1", date(2026, 9, 4), "BRANCH DEPOSIT", 500_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 1"))
    statement = _statement(
        "1000", [line], opening_balance=1_000_000, closing_balance=1_200_000,
        closing_verified=True, summary_deposits=500_000, summary_withdrawals=0,
    )
    result = reconcile(_intake((statement,), []), ())
    assert any(item.code == "balance_arithmetic" for item in result.exceptions)


def test_book_and_statement_balances_are_retained():
    src = _statement_source()
    line = _bank_line("bank:1", date(2026, 9, 4), "BRANCH DEPOSIT", 50_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 1"))
    statement = _statement("1000", [line], opening_balance=61_842_17, closing_balance=61_892_17,
                           closing_verified=True, summary_deposits=50_000, summary_withdrawals=0)
    gl_source = _gl_source()
    openings = [GLOpening("1000", date(2026, 9, 1), Claim("book", 61_842_17, "verified",
                                                        (SourceRef(gl_source.id, "General ledger!A4"),)))]
    result = reconcile(_intake((statement,), [], openings), ())
    assert result.statements == (statement,)
    assert result.gl_openings == tuple(openings)


def test_september_balance_arithmetic_ties():
    # Real September figures: opening 61,842.17 + deposits 181,451.59 - withdrawals
    # 196,127.81 = closing 47,165.95. No balance exception should be raised.
    statement = _statement(
        "1000", [],
        opening_balance=6_184_217, closing_balance=4_716_595,
        closing_verified=True,
        summary_deposits=18_145_159, summary_withdrawals=19_612_781,
    )
    result = reconcile(_intake((statement,), []), ())
    assert not any(item.code == "balance_arithmetic" for item in result.exceptions)


def test_september_scenario_pawsure_split_coverage_and_unseen_totals():
    src = _statement_source()
    pawsure = _bank_line("bank:pawsure", date(2026, 9, 4), "EFT DEPOSIT PAWSURE PET INS",
                         418_000, page=1, ref=SourceRef(src.id, "page 1, line 12"))
    filler = []
    for i in range(26):
        filler.append(_bank_line(f"filler:dep:{i}", date(2026, 9, 5 + (i % 20)), "DEPOSIT",
                                 100_000, page=1))
        filler.append(_bank_line(f"filler:wd:{i}", date(2026, 9, 6 + (i % 20)), "WITHDRAWAL",
                                 -50_000, page=2))
    rows = [pawsure] + filler  # 1 + 52 = 53 visible rows
    visible_deposits = sum(r.movement_cents for r in rows if r.movement_cents > 0)
    visible_withdrawals = sum(-r.movement_cents for r in rows if r.movement_cents < 0)
    unseen_deposits, unseen_withdrawals = 5_306_794, 5_067_729
    statement = _statement(
        "1000", rows, summary_deposits=visible_deposits + unseen_deposits,
        summary_withdrawals=visible_withdrawals + unseen_withdrawals,
    )
    gl_rows = [
        _gl_cash_line("gl:4125", date(2026, 9, 4), "JE-4125", "DEP",
                      "Pawsure Pet Insurance", "Claim 88213, Baxter (Nguyen)", 210_000, 0),
        _gl_cash_line("gl:4126", date(2026, 9, 4), "JE-4126", "DEP",
                      "Pawsure Pet Insurance", "Claim 88301, Luna (Osei)", 208_000, 0),
    ]
    result = reconcile(_intake((statement,), gl_rows), ())

    # Coverage: 53 of 73 with missing page 3 and the aggregate unseen totals.
    coverage = result.coverage[0]
    assert coverage.observed_row_count == 53
    assert coverage.declared_row_count == 73
    assert coverage.missing_pages == (3,)
    assert coverage.unseen_deposits_cents == unseen_deposits
    assert coverage.unseen_withdrawals_cents == unseen_withdrawals

    # Pawsure September 4 split: $4,180.00 matching $2,100.00 + $2,080.00.
    match = next(m for m in result.matches if m.bank_row_id == "bank:pawsure")
    assert match.status == "verified"
    assert set(match.gl_row_ids) == {"gl:4125", "gl:4126"}
    assert match.movement_cents == 418_000  # $4,180.00
    assert 210_000 + 208_000 == 418_000     # $2,100.00 + $2,080.00

    # Aggregate unseen totals in dollars, as reported by the brief.
    assert coverage.unseen_deposits_cents == 5_306_794     # $53,067.94
    assert coverage.unseen_withdrawals_cents == 5_067_729  # $50,677.29


def test_statement_period_mismatch_is_flagged():
    # A statement for August in a September scope is flagged.
    statement = _statement(
        "1000", [],
        period_start=date(2026, 8, 1), period_end=date(2026, 8, 31),
    )
    result = reconcile(_intake((statement,), []), ())
    assert any(item.code == "period_mismatch" for item in result.exceptions)


def test_duplicate_withdrawals_are_not_double_consumed():
    # Two identical withdrawal lines but only one GL row: the row must be
    # consumed by a single confirmed match, never by both lines.
    src = _statement_source()
    line1 = _bank_line("bank:w1", date(2026, 9, 4), "EFT PAYMENT ACME CO", -100_000, page=1,
                       ref=SourceRef(src.id, "page 1, line 3"))
    line2 = _bank_line("bank:w2", date(2026, 9, 4), "EFT PAYMENT ACME CO", -100_000, page=1,
                       ref=SourceRef(src.id, "page 1, line 4"))
    statement = _statement("1000", [line1, line2], declared_transaction_count=2,
                           summary_deposits=0, summary_withdrawals=200_000)
    gl_row = _gl_cash_line("gl:dup", date(2026, 9, 4), "JE-DUP", "PMT", "Acme Co", "Invoice 1", 0, 100_000)
    result = reconcile(_intake((statement,), [gl_row]), ())

    matches = {m.bank_row_id: m for m in result.matches}
    assert matches["bank:w1"].status == "verified"
    assert matches["bank:w1"].gl_row_ids == ("gl:dup",)
    # The duplicate line has no remaining GL row and is reported unmatched.
    assert any(e.code == "unmatched_bank_line" and e.subject_id == "bank:w2" for e in result.exceptions)
    assert all(m.gl_row_ids != ("gl:dup",) for m in result.matches if m.bank_row_id == "bank:w2")


def test_wrong_account_candidate_is_not_a_match():
    src = _statement_source()
    line = _bank_line("bank:op", date(2026, 9, 4), "EFT PAYMENT ACME CO", -100_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 2"))
    statement = _statement("1000", [line], declared_transaction_count=1,
                           summary_deposits=0, summary_withdrawals=100_000)
    # GL row is for the payroll account, not the operating statement account.
    wrong_account = _gl_cash_line("gl:pay", date(2026, 9, 4), "JE-PAY", "PMT", "Acme Co",
                                  "Invoice 1", 0, 100_000, account_code="1010",
                                  account_name="Payroll bank account")
    result = reconcile(_intake((statement,), [wrong_account]), ())
    assert not any(m.bank_row_id == "bank:op" and m.status == "verified" for m in result.matches)
    assert any(e.code == "unmatched_bank_line" and e.subject_id == "bank:op" for e in result.exceptions)


def test_wrong_date_candidate_is_not_a_match():
    src = _statement_source()
    line = _bank_line("bank:op", date(2026, 9, 4), "EFT PAYMENT ACME CO", -100_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 2"))
    statement = _statement("1000", [line], declared_transaction_count=1,
                           summary_deposits=0, summary_withdrawals=100_000)
    # GL row is dated outside the statement period (August).
    wrong_date = _gl_cash_line("gl:aug", date(2026, 8, 15), "JE-AUG", "PMT", "Acme Co",
                               "Invoice 1", 0, 100_000)
    result = reconcile(_intake((statement,), [wrong_date]), ())
    assert not any(m.bank_row_id == "bank:op" and m.status == "verified" for m in result.matches)
    assert any(e.code == "unmatched_bank_line" and e.subject_id == "bank:op" for e in result.exceptions)


def test_unrelated_row_that_makes_split_sum_tie_is_not_accepted():
    src = _statement_source()
    line = _bank_line("bank:split", date(2026, 9, 4), "EFT DEPOSIT PAWSURE PET INS", 418_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 12"))
    statement = _statement("1000", [line], summary_deposits=418_000, summary_withdrawals=0)
    evidenced = _gl_cash_line("gl:ev", date(2026, 9, 4), "JE-EV", "DEP",
                              "Pawsure Pet Insurance", "Claim 88213, Baxter (Nguyen)", 210_000, 0)
    # Unrelated row that sums to the same total but carries no evidence.
    unrelated = _gl_cash_line("gl:unrel", date(2026, 9, 4), "JE-UNREL", "DEP",
                              "Unrelated Vendor", "Unrelated note", 208_000, 0)
    result = reconcile(_intake((statement,), [evidenced, unrelated]), ())
    match = next((m for m in result.matches if m.bank_row_id == "bank:split"), None)
    # Every member of the split must carry evidence; the unrelated row disqualifies it.
    assert match is None or match.status != "verified"


def test_september_payroll_funding_and_disbursement_patterns():
    # TRF funding the payroll account and PAY disbursing it (September payroll).
    src = _statement_source()
    funding = _bank_line("bank:fund", date(2026, 9, 10), "TRANSFER TO 100-4471-890",
                         3_840_000, page=1, ref=SourceRef(src.id, "page 1, line 1"))
    disbursement = _bank_line("bank:disb", date(2026, 9, 11), "NET PAY BY DIRECT DEPOSIT",
                              -2_655_701, page=1, ref=SourceRef(src.id, "page 1, line 2"))
    statement = _statement("1010", [funding, disbursement], observed_pages=(1,), declared_page_count=1,
                           declared_transaction_count=2, summary_deposits=3_840_000,
                           summary_withdrawals=2_655_701)
    funding_gl = _gl_cash_line("gl:fund", date(2026, 9, 10), "JE-4145", "TRF",
                               "Transfer to payroll account", "Payroll funding", 3_840_000, 0,
                               account_code="1010", account_name="Payroll bank account")
    disb_gl = _gl_cash_line("gl:disb", date(2026, 9, 11), "JE-4151", "PAY",
                            "Payroll service", "Net pay by direct deposit", 0, 2_655_701,
                            account_code="1010", account_name="Payroll bank account")
    result = reconcile(_intake((statement,), [funding_gl, disb_gl]), ())

    matches = {m.bank_row_id: m for m in result.matches}
    assert matches["bank:fund"].status == "verified"
    assert matches["bank:fund"].gl_row_ids == ("gl:fund",)
    assert matches["bank:disb"].status == "verified"
    assert matches["bank:disb"].gl_row_ids == ("gl:disb",)


def test_unmatched_gl_rows_are_classified_once_across_statements():
    # Two statements (operating + payroll). An operating GL row must be classified
    # exactly once, for its own statement, and not re-classified by the payroll pass.
    src = _statement_source()
    operating = _statement("1000", [_bank_line("bank:op", date(2026, 9, 4), "BRANCH DEPOSIT", 50_000, page=1,
                                                          ref=SourceRef(src.id, "page 1, line 1"))],
                           observed_pages=(1,), declared_page_count=1,
                           declared_transaction_count=1, summary_deposits=50_000, summary_withdrawals=0)
    payroll = _statement("1010", [], observed_pages=(1,), declared_page_count=1,
                         declared_transaction_count=0, summary_deposits=0, summary_withdrawals=0)
    op_gl = _gl_cash_line("gl:op", date(2026, 9, 4), "JE-OP", "DEP", "Kestrel", "Settlement", 50_000, 0)
    result = reconcile(_intake((operating, payroll), [op_gl]), ())
    op_exceptions = [e for e in result.exceptions if e.subject_id == "gl:op" and e.code == "unmatched_gl_row"]
    assert len(op_exceptions) == 1


def test_wrong_day_candidate_is_not_a_match():
    # Same month but a different day: a supported date relationship is required.
    src = _statement_source()
    line = _bank_line("bank:sep4", date(2026, 9, 4), "EFT PAYMENT ACME CO", -100_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 2"))
    statement = _statement("1000", [line], declared_transaction_count=1,
                           summary_deposits=0, summary_withdrawals=100_000)
    wrong_day = _gl_cash_line("gl:sep5", date(2026, 9, 5), "JE-SEP5", "PMT", "Acme Co",
                              "Invoice 1", 0, 100_000)
    result = reconcile(_intake((statement,), [wrong_day]), ())
    assert not any(m.bank_row_id == "bank:sep4" and m.status == "verified" for m in result.matches)
    assert any(e.code == "unmatched_bank_line" and e.subject_id == "bank:sep4" for e in result.exceptions)


def test_unrelated_row_sharing_only_generic_word_is_rejected():
    # An unrelated row whose only shared token is the generic word DEPOSIT
    # must not be accepted as a split member.
    src = _statement_source()
    line = _bank_line("bank:split", date(2026, 9, 4), "EFT DEPOSIT PAWSURE PET INS", 418_000, page=1,
                      ref=SourceRef(src.id, "page 1, line 12"))
    statement = _statement("1000", [line], summary_deposits=418_000, summary_withdrawals=0)
    evidenced = _gl_cash_line("gl:ev", date(2026, 9, 4), "JE-EV", "DEP",
                              "Pawsure Pet Insurance", "Claim 88213, Baxter (Nguyen)", 210_000, 0)
    # Only a generic word (DEPOSIT) is shared; no party or transaction reference.
    generic = _gl_cash_line("gl:generic", date(2026, 9, 4), "JE-GEN", "DEP",
                            "Deposit", "Deposit", 208_000, 0)
    result = reconcile(_intake((statement,), [evidenced, generic]), ())
    match = next((m for m in result.matches if m.bank_row_id == "bank:split"), None)
    assert match is None or match.status != "verified"
