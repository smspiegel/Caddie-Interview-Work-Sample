"""Small shared builders. Pass keyword overrides for each scenario."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from hashlib import sha256

from caddie_interview.contracts import (
    Claim,
    CloseSnapshot,
    ContractVersion,
    GLLine,
    Invoice,
    InvoiceLine,
    Payable,
    Scope,
    Source,
    SourceRef,
    Statement,
)

SCOPE = Scope("lakeshore", "2026-09")


def source(relative_path="invoices/example.pdf", role="invoice", content=b"invoice fixture"):
    return Source(sha256(content).hexdigest(), relative_path, role, content)


def gl_line(**changes):
    ledger = source("ledger.xlsx", "gl", b"ledger fixture")
    return replace(GLLine(
        "gl:1", date(2026, 9, 4), "JE-1", "AP", "6100", "Supplies", "Example",
        "INV-1", 1_235, 0, SourceRef(ledger.id, "General ledger!A5"),
    ), **changes)


def statement(**changes):
    bank = source("bank_statements/operating.pdf", "statement", b"statement fixture")
    ref = SourceRef(bank.id, "page 1")
    return replace(Statement(
        "1000", date(2026, 9, 1), date(2026, 9, 30), (1, 2, 4), 4, 73,
        Claim("opening", 6_184_217, "verified", (ref,)),
        Claim("closing", None, "unverified", (ref,), "Closing balance unavailable"),
        None, None, ref, (),
    ), **changes)


def invoice(**changes):
    ref = SourceRef(source().id, "page 1")
    return replace(Invoice(
        "invoice:1", "Example", "INV-1", date(2026, 9, 4), None,
        (InvoiceLine("Supplies", Decimal("1"), Decimal("12.345"), 1_235, ref),),
        Claim("subtotal", 1_235, "verified", (ref,)),
        Claim("hst", 161, "verified", (ref,)),
        Claim("other-tax", None, "unverified", (ref,), "Other tax is not visible"),
        Claim("gross", None, "unverified", (ref,), "Gross total is obscured"),
    ), **changes)


def contract_version(**changes):
    agreement = source("contracts/agreement.pdf", "contract", b"agreement fixture")
    return replace(ContractVersion(
        "agreement:1", "version:1", "Example", SCOPE.clinic_id,
        date(2026, 1, 1), None, 38_500, "approved", SourceRef(agreement.id, "page 1"),
    ), **changes)


def prior_payable(**changes):
    tracker = source("tracking.xlsx", "tracking", b"tracking fixture")
    return replace(Payable(
        "payable:1", "Example", "INV-0", date(2026, 8, 30), None, 1_440,
        SourceRef(tracker.id, "Open payables!A2"),
    ), **changes)


def revision(**changes):
    return replace(CloseSnapshot(
        SCOPE, "revision:1", opening_payables=(prior_payable(),),
    ), **changes)
