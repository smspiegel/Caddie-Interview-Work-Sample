from dataclasses import FrozenInstanceError
from datetime import date
from decimal import Decimal
from importlib import import_module

import pytest

from caddie_interview.contracts import Claim
from tests.fixtures import invoice


def test_invoice_keeps_printed_hst_rate_separate_from_amount():
    existing = invoice()
    rate = Claim("printed-hst-rate", Decimal("13"), "verified", existing.hst.refs)
    with_rate = invoice(hst_rate=rate)

    assert existing.hst_rate is None
    assert with_rate.hst_rate == rate
    assert with_rate.hst.value == 161


def test_shared_records_preserve_typed_evidence_and_unknown_totals():
    try:
        contracts = import_module("caddie_interview.contracts")
    except ModuleNotFoundError as error:
        pytest.fail(f"Shared records are unavailable: {error}")

    from tests.fixtures import (
        contract_version,
        gl_line,
        invoice,
        prior_payable,
        revision,
        statement,
    )

    snapshot = revision()
    invoice_record = invoice()
    assert snapshot.scope == contracts.Scope("lakeshore", "2026-09")
    assert snapshot.opening_payables == (prior_payable(),)
    assert gl_line().posting_date == date(2026, 9, 4)
    assert statement().observed_pages == (1, 2, 4)
    assert invoice_record.lines[0].unit_price == Decimal("12.345")
    assert invoice_record.gross_total.value is None
    assert invoice_record.gross_total.status == "unverified"
    assert contract_version().rate_cents == 38_500
    with pytest.raises(FrozenInstanceError):
        snapshot.revision_id = "another-revision"


@pytest.mark.parametrize("period", ["2026-9", "2026-13", "2026-00"])
def test_scope_rejects_noncanonical_periods(period):
    try:
        contracts = import_module("caddie_interview.contracts")
    except ModuleNotFoundError as error:
        pytest.fail(f"Shared records are unavailable: {error}")
    with pytest.raises(ValueError):
        contracts.Scope("lakeshore", period)
