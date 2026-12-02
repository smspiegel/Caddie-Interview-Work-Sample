"""Coordinate the local close and preserve the inputs behind each revision."""

from calendar import monthrange
from collections import Counter
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime
from hashlib import sha256
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from uuid import uuid4

from .contracts import (
    DRAFT,
    FINALIZED,
    FINALIZED_WITH_EXCEPTIONS,
    CloseSnapshot,
    CloseState,
    Decision,
    ExportPaths,
    IntakeResult,
    Progress,
    RegisterRow,
    Scope,
    Source,
    SourceRef,
    Statement,
)

if TYPE_CHECKING:
    from .workspace import Workspace


class Coordinator:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def run(self, folder: Path, scope: Scope, *, progress: Progress | None = None) -> CloseSnapshot:
        from .intake import load

        if not folder.is_dir():
            raise ValueError(f"Packet folder does not exist: {folder}")
        previous = self.workspace.latest(scope)
        data = load(folder, scope, progress=progress)
        if previous and any(decision.action == "attach_evidence" for decision in previous.decisions):
            saved = self.workspace.sources(scope, previous.revision_id)
            by_path = {source.relative_path: source for source in data.sources}
            saved_by_ref = {(source.id, source.relative_path): source for source in saved}
            for decision in previous.decisions:
                if decision.action != "attach_evidence":
                    continue
                attached, *replaced = decision.refs
                for reference in replaced:
                    by_path.pop(reference.locator, None)
                source = saved_by_ref.get((attached.source_id, attached.locator))
                if source is not None:
                    by_path[source.relative_path] = source
            data = _reload(tuple(by_path.values()), scope, progress)
        return self._check(data, previous, previous.decisions if previous else (), progress)

    def review(self, scope: Scope) -> CloseSnapshot:
        snapshot = self.workspace.latest(scope)
        if snapshot is None:
            raise ValueError(f"No close for {scope.clinic_id} in {scope.period}")
        return snapshot

    def attach_evidence(
        self, scope: Scope, item_id: str, file: Path, *, progress: Progress | None = None,
    ) -> CloseSnapshot:
        snapshot = self.review(scope)
        sources = self.workspace.sources(scope, snapshot.revision_id)
        subject, folder, relevant = _evidence_target(snapshot, sources, item_id)
        if folder == "bank_statements" and len(relevant) > 1:
            raise ValueError("Bank statement replacement must identify a single existing source")
        content = file.read_bytes()
        digest = sha256(content).hexdigest()
        path = Path(folder) / file.name
        replaced = relevant[0] if len(relevant) == 1 and folder != "contracts" else None
        if replaced:
            path = Path(replaced.relative_path).with_suffix(file.suffix)
        active = {source.relative_path: source for source in sources}
        if replaced:
            active.pop(replaced.relative_path)
        if existing := active.get(path.as_posix()):
            if digest != existing.id:
                raise ValueError(f"Evidence path is already used: {path}")
        ref = SourceRef(digest, path.as_posix())
        refs = (ref,)
        if replaced:
            refs += (SourceRef(replaced.id, replaced.relative_path),)
        decision = Decision(subject, "attach_evidence", "Local operator", datetime.now(UTC),
                            f"Attached {file.name}", refs)
        role = replaced.role if replaced else {
            "bank_statements": "statement", "contracts": "contract", "invoices": "invoice",
        }[folder]
        active[path.as_posix()] = Source(digest, path.as_posix(), role, content)
        data = _reload(tuple(active.values()), scope, progress)
        if folder == "bank_statements":
            _require_complete_statement(data, snapshot.reconciliation.statements, subject, digest)
        return self._check(data, snapshot, snapshot.decisions + (decision,), progress)

    def record_decision(self, scope: Scope, decision: Decision) -> CloseSnapshot:
        snapshot = self.review(scope)
        if not (decision.reviewer.strip() and decision.reason.strip() and decision.action.strip()):
            raise ValueError("Decision requires a reviewer, action, and reason")
        if decision.timestamp.utcoffset() is None:
            raise ValueError("Decision timestamp must include a time zone")
        if decision.action == "attach_evidence":
            raise ValueError("Use attach_evidence to save a source file")
        if decision.action == "acknowledge":
            if decision.subject_id not in {item.id for item in snapshot.exceptions}:
                raise ValueError(f"Unknown open exception: {decision.subject_id}")
        elif not decision.refs:
            raise ValueError("Review decisions require supporting evidence")
        return self._save_update(snapshot, DRAFT, snapshot.decisions + (decision,))

    def finalize(
        self, scope: Scope, reviewer: str, acknowledged_ids: tuple[str, ...],
    ) -> CloseSnapshot:
        snapshot = self.review(scope)
        if not reviewer.strip():
            raise ValueError("Reviewer is required")
        disclosed = {item.id: item for item in snapshot.exceptions}
        missing = disclosed.keys() - set(acknowledged_ids)
        unknown = set(acknowledged_ids) - disclosed.keys()
        if unknown:
            raise ValueError(f"Unknown open exceptions: {', '.join(sorted(unknown))}")
        if missing:
            raise ValueError(f"Acknowledge open exceptions: {', '.join(sorted(missing))}")
        if snapshot.state != DRAFT:
            return snapshot

        timestamp = datetime.now(UTC)
        decisions = tuple(
            Decision(item.id, "acknowledge", reviewer, timestamp,
                     "Acknowledged for finalization", item.refs)
            for item in disclosed.values()
        )
        revision_id = uuid4().hex
        finalization = Decision(revision_id, "finalize", reviewer, timestamp, "Finalized close")
        state = FINALIZED_WITH_EXCEPTIONS if disclosed else FINALIZED
        return self._save_update(snapshot, state, snapshot.decisions + decisions + (finalization,), revision_id)

    def export(self, scope: Scope, revision_id: str, destination: Path) -> ExportPaths:
        from .exports import export

        snapshot = self.workspace.revision(scope, revision_id)
        if snapshot is None:
            raise ValueError(f"Unknown revision: {revision_id}")
        export_day = date.today().isoformat()
        for number in count(1):
            folder = destination / (export_day if number == 1 else f"{export_day} ({number})")
            try:
                folder.mkdir(parents=True)
            except FileExistsError:
                continue
            break

        try:
            return export(snapshot, folder)
        except Exception:
            # The renderer only writes these two files to the folder we reserved.
            with suppress(OSError):
                (folder / "close.xlsx").unlink(missing_ok=True)
                (folder / "close.pdf").unlink(missing_ok=True)
                folder.rmdir()
            raise

    def backup(self, destination: Path) -> None:
        self.workspace.backup(destination)

    @staticmethod
    def restore(backup: Path, destination: Path) -> None:
        from .workspace import Workspace

        Workspace.restore(backup, destination)

    def _save_update(
        self,
        previous: CloseSnapshot,
        state: CloseState,
        decisions: tuple[Decision, ...],
        revision_id: str | None = None,
    ) -> CloseSnapshot:
        snapshot = replace(previous, revision_id=revision_id or uuid4().hex, state=state,
                           decisions=decisions, parent_revision_id=previous.revision_id)
        sources = self.workspace.sources(previous.scope, previous.revision_id)
        self.workspace.save(snapshot, sources)
        return snapshot

    def _check(
        self, data: IntakeResult, previous: CloseSnapshot | None, decisions: tuple[Decision, ...],
        progress: Progress | None = None,
    ) -> CloseSnapshot:
        from .bank import reconcile
        from .spend import review

        carry = self.workspace.carry_forward(data.scope)
        if carry.prior_revision_id is not None:
            data = replace(data, opening_payables=())
        carry = replace(carry, decisions=tuple(dict.fromkeys(carry.decisions + decisions)))
        if progress:
            progress("Reconciling bank transactions with the ledger", 0, 0)
        bank = reconcile(data, carry.unresolved_items)
        if progress:
            progress("Checking invoices, payments, and contract rates", 0, 0)
        spend = review(data, bank, carry)
        stable_ids = _stable_register_ids(previous.register if previous else (), spend.register)
        issues = data.exceptions + bank.exceptions + spend.exceptions
        previous_issues = previous.exceptions if previous else ()
        old_issue_keys = Counter((item.subject_id, item.code) for item in previous_issues)
        old_issues = {
            (item.subject_id, item.code): item.id
            for item in previous_issues
            if old_issue_keys[item.subject_id, item.code] == 1
        }
        new_issue_keys = Counter((stable_ids.get(item.subject_id, item.subject_id), item.code) for item in issues)
        exceptions = {}
        for item in issues:
            subject = stable_ids.get(item.subject_id, item.subject_id)
            key = subject, item.code
            issue_id = old_issues.get(key, item.id) if new_issue_keys[key] == 1 else item.id
            exceptions[issue_id] = replace(item, id=issue_id, subject_id=subject)

        # Retain the source records and their current business associations separately.
        register = tuple(
            replace(row, id=stable_ids[row.id], allocations=tuple(
                replace(allocation, payable_id=stable_ids.get(allocation.payable_id, allocation.payable_id))
                for allocation in row.allocations
            ))
            for row in spend.register
        )
        contracts = {version.version_id: version for version in carry.contracts + data.contracts}
        snapshot = CloseSnapshot(
            scope=data.scope,
            revision_id=uuid4().hex,
            parent_revision_id=previous.revision_id if previous else None,
            intake_refs=tuple(SourceRef(source.id, source.relative_path) for source in data.sources),
            reconciliation=replace(bank, statements=data.statements, gl_lines=data.gl_lines,
                                   gl_openings=data.gl_openings),
            register=register,
            contract_comparisons=spend.contract_comparisons,
            opening_payables=spend.opening_payables,
            ending_payables=tuple(
                replace(payable, id=stable_ids.get(payable.id, payable.id)) for payable in spend.ending_payables
            ),
            report_figures=spend.report_figures,
            exceptions=tuple(exceptions.values()),
            decisions=decisions,
            contracts=tuple(contracts.values()),
            invoices=data.invoices,
        )
        if progress:
            progress("Saving the checked draft to the workspace", 0, 0)
        self.workspace.save(snapshot, data.sources)
        return snapshot


def _reload(sources: tuple[Source, ...], scope: Scope, progress: Progress | None) -> IntakeResult:
    from .intake import load

    if progress:
        progress("Preparing the packet with attached evidence", 0, 0)
    # Intake owns parsing, so give it a temporary packet with the same relative paths.
    with TemporaryDirectory(prefix="clinic-close-") as directory:
        folder = Path(directory)
        for source in sources:
            relative = Path(source.relative_path)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"Invalid packet path: {relative}")
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.content)
        return load(folder, scope, progress=progress)


def _evidence_target(
    snapshot: CloseSnapshot, sources: tuple[Source, ...], item_id: str,
) -> tuple[str, str, tuple[Source, ...]]:
    issues = tuple(item for item in snapshot.exceptions if item_id in (item.id, item.subject_id))
    subject = next((item.subject_id for item in issues if item.id == item_id), item_id)
    refs = tuple(ref for item in issues for ref in item.refs)
    row = next((row for row in snapshot.register if row.id == subject), None)
    statements = snapshot.reconciliation.statements
    statement = next((item for item in statements if item.account_code == subject), None)
    if statement is None:
        statement_ids = {ref.source_id for ref in refs}
        referenced = [item for item in statements if item.source.source_id in statement_ids]
        if len(referenced) == 1:
            statement = referenced[0]
    agreement = next((version for version in snapshot.contracts
                      if subject in (version.agreement_id, version.version_id)), None)
    folders = {"bank_statements", "contracts", "invoices"}
    refs += row.refs if row else ()
    refs += (statement.source,) if statement else ()
    source_ids = {ref.source_id for ref in refs}
    relevant = tuple(source for source in sources if source.id in source_ids
                     and Path(source.relative_path).parts[0] in folders)
    if agreement:
        subject, folder = agreement.agreement_id, "contracts"
    elif row:
        folder = "invoices"
    elif statement:
        subject, folder = statement.account_code, "bank_statements"
        relevant = tuple(source for source in relevant if source.id == statement.source.source_id)
    elif any(coverage.account_code == subject for coverage in snapshot.reconciliation.coverage):
        folder = "bank_statements"
    else:
        candidates = {Path(source.relative_path).parts[0] for source in relevant}
        if len(candidates) != 1:
            raise ValueError(f"Cannot identify the evidence type for item: {item_id}")
        folder = candidates.pop()
    return subject, folder, tuple(source for source in relevant
                                  if Path(source.relative_path).parts[0] == folder)


def _require_complete_statement(
    data: IntakeResult, previous: tuple[Statement, ...], account: str, attachment_id: str,
) -> None:
    start = date.fromisoformat(f"{data.scope.period}-01")
    end = start.replace(day=monthrange(start.year, start.month)[1])
    candidates = [
        item for item in data.statements
        if item.source.source_id == attachment_id and item.account_code == account
        and (item.period_start, item.period_end) == (start, end)
    ]
    if len(candidates) == 1:
        replacement = candidates[0]
        originals = [item for item in previous if item.account_code == account]
        known_count = max(item.declared_page_count or 0 for item in (replacement, *originals))
        previous_pages = {page for item in originals for page in item.observed_pages}
        pages = tuple(sorted(replacement.observed_pages))
        if (known_count and len(pages) == known_count
                and all(page == expected for expected, page in enumerate(pages, start=1))
                and previous_pages.issubset(pages)):
            return
    raise ValueError(
        f"Attach a complete bank statement for account {account} and period {data.scope.period}, including all pages"
    )


def _stable_register_ids(
    earlier: tuple[RegisterRow, ...], current: tuple[RegisterRow, ...],
) -> dict[str, str]:
    current_ids = {row.id for row in current}
    earlier_ids = {row.id for row in earlier}
    candidates = {}
    for row in current:
        if row.id in earlier_ids:
            continue
        matches = [
            old.id for old in earlier if old.id not in current_ids and (
                set(row.gl_row_ids).intersection(old.gl_row_ids)
                or (row.invoice_number and old.invoice_number
                    and row.vendor.casefold() == old.vendor.casefold()
                    and row.invoice_number.casefold() == old.invoice_number.casefold())
            )
        ]
        if len(matches) == 1:
            candidates[row.id] = matches[0]
    uses = Counter(candidates.values())
    return {row.id: candidates[row.id] if uses[candidates.get(row.id)] == 1 else row.id for row in current}
