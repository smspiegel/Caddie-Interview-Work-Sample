"""Values shared by the month-end workflows."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Generic, Literal, TypeVar

T = TypeVar("T")
# Current activity, completed documents, total documents. A zero total means an uncounted stage.
Progress = Callable[[str, int, int], None]
Verification = Literal["verified", "unverified"]
CloseState = Literal["Draft", "Finalized", "Finalized with evidence exceptions"]
DRAFT: CloseState = "Draft"
FINALIZED: CloseState = "Finalized"
FINALIZED_WITH_EXCEPTIONS: CloseState = "Finalized with evidence exceptions"


@dataclass(frozen=True)
class Scope:
    clinic_id: str
    period: str

    def __post_init__(self) -> None:
        if not self.clinic_id.strip():
            raise ValueError("Clinic ID is required")
        if len(self.period) != 7:
            raise ValueError("Period must use YYYY-MM")
        date.fromisoformat(f"{self.period}-01")


@dataclass(frozen=True)
class SourceRef:
    source_id: str
    locator: str


@dataclass(frozen=True)
class Source:
    id: str
    relative_path: str
    role: str
    content: bytes


@dataclass(frozen=True)
class Claim(Generic[T]):
    id: str
    value: T | None
    status: Verification
    refs: tuple[SourceRef, ...] = ()
    reason: str | None = None


@dataclass(frozen=True)
class ExceptionItem:
    id: str
    subject_id: str
    code: str
    message: str
    refs: tuple[SourceRef, ...] = ()


@dataclass(frozen=True)
class Decision:
    subject_id: str
    action: str
    reviewer: str
    timestamp: datetime
    reason: str
    refs: tuple[SourceRef, ...] = ()


@dataclass(frozen=True)
class GLLine:
    id: str
    posting_date: date
    journal_id: str
    source_code: str
    account_code: str
    account_name: str
    counterparty: str | None
    memo: str | None
    debit_cents: int
    credit_cents: int
    source: SourceRef


@dataclass(frozen=True)
class GLOpening:
    account_code: str
    date: date
    balance: Claim[int]


@dataclass(frozen=True)
class BankLine:
    id: str
    date: date
    description: str
    movement_cents: int
    running_balance_cents: int | None
    source: SourceRef


@dataclass(frozen=True)
class Statement:
    account_code: str
    period_start: date
    period_end: date
    observed_pages: tuple[int, ...]
    declared_page_count: int | None
    declared_transaction_count: int | None
    opening_balance: Claim[int]
    closing_balance: Claim[int]
    summary_deposits_cents: int | None
    summary_withdrawals_cents: int | None
    source: SourceRef
    rows: tuple[BankLine, ...]


@dataclass(frozen=True)
class InvoiceLine:
    description: str
    quantity: Decimal | None
    unit_price: Decimal | None
    amount_cents: int | None
    source: SourceRef


@dataclass(frozen=True)
class Invoice:
    id: str
    vendor: str
    invoice_number: str
    invoice_date: date
    due_date: date | None
    lines: tuple[InvoiceLine, ...]
    subtotal: Claim[int]
    hst: Claim[int]
    other_tax: Claim[int]
    gross_total: Claim[int]
    hst_rate: Claim[Decimal] | None = None


@dataclass(frozen=True)
class ContractVersion:
    agreement_id: str
    version_id: str
    vendor: str
    clinic_id: str
    effective_date: date
    end_date: date | None
    rate_cents: int
    approval_status: str
    source: SourceRef
    predecessor_version_id: str | None = None


@dataclass(frozen=True)
class Payable:
    id: str
    vendor: str
    invoice_number: str
    invoice_date: date
    due_date: date | None
    outstanding_cents: int
    source: SourceRef


@dataclass(frozen=True)
class BankMatch:
    bank_row_id: str
    gl_row_ids: tuple[str, ...]
    movement_cents: int
    status: Verification
    reason: str | None
    refs: tuple[SourceRef, ...] = ()


@dataclass(frozen=True)
class Coverage:
    account_code: str
    observed_row_count: int
    declared_row_count: int | None
    missing_pages: tuple[int, ...] = ()
    unseen_deposits_cents: int | None = None
    unseen_withdrawals_cents: int | None = None
    unseen_net_cents: int | None = None


@dataclass(frozen=True)
class Allocation:
    payment_id: str
    payable_id: str
    date: date
    amount_cents: int
    status: Verification
    refs: tuple[SourceRef, ...] = ()
    basis: Literal["GL-only", "bank-confirmed"] = "GL-only"


@dataclass(frozen=True)
class RegisterRow:
    id: str
    vendor: str
    invoice_number: str | None
    invoice_id: str | None
    posting_date: date | None
    invoice_date: date | None
    category: str
    printed_subtotal: Claim[int] | None = None
    printed_hst: Claim[int] | None = None
    printed_other_tax: Claim[int] | None = None
    printed_gross: Claim[int] | None = None
    calculated_subtotal: Claim[int] | None = None
    calculated_gross: Claim[int] | None = None
    booked_subtotal: Claim[int] | None = None
    booked_hst: Claim[int] | None = None
    booked_gross: Claim[int] | None = None
    paid: Claim[int] | None = None
    allocations: tuple[Allocation, ...] = ()
    refs: tuple[SourceRef, ...] = ()
    gl_row_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContractComparison:
    vendor: str
    version_id: str
    rate_cents: int
    invoice_id: str | None
    invoiced_subtotal: Claim[int]
    variance: Claim[int]
    refs: tuple[SourceRef, ...] = ()


@dataclass(frozen=True)
class ReportFigure:
    id: str
    label: str
    value: int | None
    status: Verification
    claim_ids: tuple[str, ...]
    refs: tuple[SourceRef, ...]
    reason: str | None = None


@dataclass(frozen=True)
class IntakeResult:
    scope: Scope
    sources: tuple[Source, ...] = ()
    gl_lines: tuple[GLLine, ...] = ()
    gl_openings: tuple[GLOpening, ...] = ()
    statements: tuple[Statement, ...] = ()
    invoices: tuple[Invoice, ...] = ()
    contracts: tuple[ContractVersion, ...] = ()
    opening_payables: tuple[Payable, ...] = ()
    exceptions: tuple[ExceptionItem, ...] = ()


@dataclass(frozen=True)
class BankResult:
    coverage: tuple[Coverage, ...] = ()
    matches: tuple[BankMatch, ...] = ()
    claims: tuple[Claim[int], ...] = ()
    exceptions: tuple[ExceptionItem, ...] = ()
    statements: tuple[Statement, ...] = ()
    gl_openings: tuple[GLOpening, ...] = ()
    gl_lines: tuple[GLLine, ...] = ()


@dataclass(frozen=True)
class CarryForward:
    contracts: tuple[ContractVersion, ...] = ()
    open_payables: tuple[Payable, ...] = ()
    unresolved_items: tuple[ExceptionItem, ...] = ()
    decisions: tuple[Decision, ...] = ()
    prior_revision_id: str | None = None


@dataclass(frozen=True)
class SpendResult:
    register: tuple[RegisterRow, ...] = ()
    contract_comparisons: tuple[ContractComparison, ...] = ()
    opening_payables: tuple[Payable, ...] = ()
    ending_payables: tuple[Payable, ...] = ()
    report_figures: tuple[ReportFigure, ...] = ()
    exceptions: tuple[ExceptionItem, ...] = ()


@dataclass(frozen=True)
class CloseSnapshot:
    scope: Scope
    revision_id: str
    state: CloseState = DRAFT
    intake_refs: tuple[SourceRef, ...] = ()
    reconciliation: BankResult = BankResult()
    register: tuple[RegisterRow, ...] = ()
    contract_comparisons: tuple[ContractComparison, ...] = ()
    opening_payables: tuple[Payable, ...] = ()
    ending_payables: tuple[Payable, ...] = ()
    report_figures: tuple[ReportFigure, ...] = ()
    exceptions: tuple[ExceptionItem, ...] = ()
    decisions: tuple[Decision, ...] = ()
    contracts: tuple[ContractVersion, ...] = ()
    parent_revision_id: str | None = None
    invoices: tuple[Invoice, ...] | None = None


@dataclass(frozen=True)
class ExportPaths:
    workbook: Path
    pdf: Path
    revision_id: str
