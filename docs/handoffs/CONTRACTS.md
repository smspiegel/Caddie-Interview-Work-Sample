# Shared workflow contracts

Integration owns `src/caddie_interview/contracts.py`. Use frozen Python dataclasses and tuples at module interfaces. Use I/O at the intake, workspace, and export edges. The CLI and Qt call the coordinator. Keep persistence details out of the workflow modules.

## Implementation skills

Use `superpowers:test-driven-development` to write a failing behavior test before implementing it. Use `ponytail` to choose the smallest complete change and `karpathy-guidelines` to stay within the assigned files and define verifiable outcomes. Open these skills when available in your environment. Otherwise follow the same test-first, small-scope workflow and run the check in your brief.

## Common values

| Value | Type and meaning |
| --- | --- |
| `Scope` | `clinic_id: str`, `period: str` in `YYYY-MM` format. Use `datetime.date` for transaction, invoice, and effective dates. |
| Record identity | `str`. Source row IDs must be stable for identical source bytes and locator. Business item IDs persist when evidence changes. Maintain the source record and business item relationship explicitly. |
| Money | Integer CAD cents. Positive bank movements are deposits and negative movements are withdrawals. GL debits and credits are separate nonnegative integers. Use `Decimal` for quantities and fractional unit prices and convert at the cent boundary. |
| `SourceRef` | `source_id: str`, `locator: str` such as `General ledger!A4`, `page 2, line 16`, or `image, totals area`. |
| `Source` | `id: str` (SHA-256 of file bytes), `relative_path: str`, `role: str`, `content: bytes`. Preserve role and path associations even when bytes deduplicate. |
| `Claim[T]` | `id: str`, `value: T \| None`, `status: verified \| unverified`, `refs: tuple[SourceRef, ...]`, `reason: str \| None`. Use `None` for unknown values. Use zero only when supported. Record a reason and any available evidence when unverified. |
| `ExceptionItem` | `id: str`, `subject_id: str`, `code: str`, `message: str`, `refs: tuple[SourceRef, ...]`. Keep follow-up available across periods. |
| `Decision` | `subject_id: str`, `action: str`, `reviewer: str`, timezone-aware `timestamp`, `reason: str`, and `refs: tuple[SourceRef, ...]`. Acknowledgment records review. Verification changes require supporting evidence. |

## Typed records

Read the field lists as dataclass attributes. Collections are tuples. Money fields named below are in CAD cents unless stated otherwise.

- **`GLLine`** has row ID, posting date, journal ID, source code, account code and name, optional counterparty and memo, debit, credit, and source. **`GLOpening`** has account code, date, and an opening balance claim.
- **`Statement`** has account code, period start and end, observed page numbers, optional declared page and transaction counts, opening and closing balance claims, optional summary deposits and withdrawals, source, and bank rows. **`BankLine`** has ID, date, description, signed movement, optional running balance, and source. Only create rows for visible, extracted transactions.
- **`Invoice`** has source record ID, vendor, invoice number, invoice date, optional due date, line items, and separate printed subtotal, HST, other tax, and gross total claims in cents. The optional `hst_rate: Claim[Decimal] | None = None` records printed HST in percentage points with a source reference. For printed 13%, record `Decimal("13")`. The `hst` claim continues to hold the tax amount in cents. **`InvoiceLine`** has description, optional decimal quantity and unit price, optional cents amount, and source. Retain available line data when a totals field is obscured. Flag documents without enough identifiers to create an invoice.
- **`ContractVersion`** has agreement ID, version ID, vendor, clinic scope, effective date, optional end date, rate in cents before HST, approval status, and source. Link an amendment to its predecessor and retain historical versions.
- **`Payable`** has stable business ID, vendor, invoice number and date, optional due date, outstanding gross cents, and source. Provide the opening list as an input and the ending list as a result.
- **`BankMatch`** has bank row ID, one or more GL row IDs, signed cents, verification status, reason, and evidence refs. **`Coverage`** has account, observed and declared row counts, missing pages, and optional unseen deposit, withdrawal, and net amounts derived from statement summaries. These amounts are aggregate claims.
- **`Allocation`** has payment record ID, invoice or payable ID, date, allocated cents, verification status, and evidence refs. Allocations preserve their GL-only or bank-confirmed basis.
- **`RegisterRow`** has business item ID, vendor, optional invoice number, optional invoice ID, optional posting and invoice dates, category, printed and calculated amounts, booked GL amounts, and payment claims and allocations. Keep each basis separate.
- **`ContractComparison`** has vendor, selected contract version ID, effective rate, optional invoice ID, invoiced subtotal claim, before-HST variance claim, and sources.
- **`CloseSnapshot`** has scope, revision ID, state, intake references, reconciliation detail, register, contract comparisons, opening and ending payables, report figures, exceptions, and decisions. Each report figure carries claim IDs and evidence references. `Finalized with evidence exceptions` locks the export revision and retains its open exceptions.

### Separate tax evidence

Use the existing `Invoice.other_tax: Claim[int]` and copy the claim to `RegisterRow.printed_other_tax`. The amount covers taxes separate from HST.

| Invoice evidence | Claim from Intake | Use in Spend |
| --- | --- | --- |
| The readable totals support no separate tax charge, including an explicit zero | `value=0`, `status="verified"`, with a reference to the supporting totals | Include zero in the recalculation and retain its reference. |
| A separate charge has a readable, supported amount | `value=<amount in cents>`, `status="verified"`, with a reference to the charge | Include the verified cents and retain their reference. |
| The amount is unreadable or the presence of a charge is unclear | `value=None`, `status="unverified"`, with available references and a reason | If a partial gross estimate is shown, mark it unverified and disclose that separate tax is unknown. |

Spend uses the claim's value and status. The reason is for review. A missing claim or legacy unverified claim supplies no verified amount. This convention uses the existing snapshot fields and encoding. Saved revisions and their claims remain readable as recorded.

## Public entry points

| Owner | Entry point |
| --- | --- |
| Intake | `load(folder: Path, scope: Scope) -> IntakeResult`. Return source bytes, parsed records, opening payables, and input exceptions. |
| Bank | `reconcile(data: IntakeResult, prior_items: tuple[ExceptionItem, ...]) -> BankResult`. Return coverage, visible matches, unverified claims, and issues. |
| Spend | `review(data: IntakeResult, bank: BankResult, carry: CarryForward) -> SpendResult`. `BankResult` can contain no payment evidence. `CarryForward` includes approved contract versions, open payables, and unresolved items with original IDs. |
| Workspace | `Workspace(path: Path)` exposes `latest(scope)`, `revision(scope, revision_id)`, `sources(scope, revision_id) -> tuple[Source, ...]`, `source_bytes(source_id: str) -> bytes \| None`, `carry_forward(scope)`, `save(snapshot, sources)`, `backup(destination)`, and `restore(backup, destination)`. Save immutable revision data and evidence atomically. `sources` returns the active packet for reprocessing. `source_bytes` resolves evidence by content hash across the workspace and returns `None` for an unknown ID. `CarryForward.prior_revision_id` identifies the last finalized close even when there are zero ending payables. |
| Exports | `export(snapshot: CloseSnapshot, destination: Path) -> ExportPaths`. Return `workbook: Path`, `pdf: Path`, and `revision_id: str`. Render both from the same snapshot. |
| Coordinator | `run(folder, scope)`, `attach_evidence(scope, item_id, file)`, `record_decision(scope, decision)`, `finalize(scope, reviewer, acknowledged_ids)`, and `export(scope, revision_id, destination)`. Return a snapshot for each workflow operation and export paths for export. CLI and Qt share this interface. |

Intake `load` and coordinator `run` and `attach_evidence` accept an optional `progress` callback. It receives the current activity, completed documents, and total documents in the current pass. A zero total identifies a stage with no measurable document count. The callback provides display feedback and does not change the saved revision.

SQLite stores source bytes separately from immutable snapshots. Serialize structured revisions as UTF-8 JSON with `schema_version`, ISO date and timestamp strings, exact integer cents, decimal strings for unit inputs, arrays for tuples, and JSON `null` for unknowns. Persist reports by revision so reopening a finalized close for new evidence can create a new revision without changing the old output.
