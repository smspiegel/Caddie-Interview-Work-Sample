from datetime import UTC, date, datetime
from importlib import import_module
from types import ModuleType
import sys

import pytest

from caddie_interview.contracts import (
    BankResult,
    CarryForward,
    Claim,
    Coverage,
    Decision,
    ExceptionItem,
    ExportPaths,
    IntakeResult,
    RegisterRow,
    ReportFigure,
    Scope,
    SourceRef,
    SpendResult,
)
from tests.fixtures import SCOPE, contract_version, prior_payable, source, statement


class FixtureWorkspace:
    def __init__(self):
        self.revisions = {}

    def latest(self, scope):
        return next(reversed(self.revisions.get(scope, {}).values()), (None, ()))[0]

    def revision(self, scope, revision_id):
        return self.revisions.get(scope, {}).get(revision_id, (None, ()))[0]

    def sources(self, scope, revision_id):
        return self.revisions[scope][revision_id][1]

    def carry_forward(self, scope):
        for previous in sorted(self.revisions, key=lambda previous: previous.period, reverse=True):
            if previous.clinic_id != scope.clinic_id or previous.period >= scope.period:
                continue
            for snapshot, _ in reversed(self.revisions[previous].values()):
                if snapshot.state.startswith("Finalized"):
                    return CarryForward(
                        snapshot.contracts, snapshot.ending_payables, snapshot.exceptions,
                        snapshot.decisions, snapshot.revision_id,
                    )
        return CarryForward()

    def save(self, snapshot, sources):
        revisions = self.revisions.setdefault(snapshot.scope, {})
        assert snapshot.revision_id not in revisions
        revisions[snapshot.revision_id] = (snapshot, sources)


@pytest.fixture
def workflow_modules(monkeypatch):
    def install(name, **entries):
        module = ModuleType(f"caddie_interview.{name}")
        vars(module).update(entries)
        monkeypatch.setitem(sys.modules, module.__name__, module)

    def load(folder, scope, *, progress=None):
        files = []
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                relative_path = path.relative_to(folder).as_posix()
                role = {
                    "invoices": "invoice", "contracts": "contract", "bank_statements": "statement",
                }.get(relative_path.split("/")[0], "tracking")
                files.append(source(relative_path, role, path.read_bytes()))
        tracker = next(file for file in files if file.role == "tracking")
        agreements = tuple(
            contract_version(version_id=file.content.decode(), source=SourceRef(file.id, "page 1"))
            for file in files if file.role == "contract"
        )
        statements = []
        for file in files:
            if file.role == "statement" and file.content != b"unreadable":
                account, start, end, pages, count = file.content.decode().split("|")
                statements.append(statement(
                    account_code=account,
                    period_start=date.fromisoformat(start),
                    period_end=date.fromisoformat(end),
                    observed_pages=tuple(map(int, pages.split(","))),
                    declared_page_count=int(count) if count else None,
                    source=SourceRef(file.id, "statement"),
                ))
        return IntakeResult(
            scope, tuple(files), contracts=agreements, statements=tuple(statements),
            opening_payables=(prior_payable(source=SourceRef(tracker.id, "Open payables!A2")),),
        )

    def reconcile(data, prior_items):
        coverage = []
        exceptions = []
        for item in data.statements:
            missing = tuple(page for page in range(1, (item.declared_page_count or 0) + 1)
                            if page not in item.observed_pages)
            coverage.append(Coverage(item.account_code, 0, None, missing))
            if missing:
                exceptions.append(ExceptionItem(
                    "missing-bank-page", "operating-evidence", "missing-page", "Statement is incomplete",
                    (SourceRef(item.source.source_id, "page 1, summary"),),
                ))
        return BankResult(coverage=tuple(coverage), exceptions=tuple(exceptions))

    def review(data, bank, carry):
        invoice = next((file for file in data.sources if file.role == "invoice"), None)
        tracker = next(file for file in data.sources if file.role == "tracking")
        ledger_ref = SourceRef(tracker.id, "GL!A12")
        item_id = "booked:12" if invoice is None else "extracted:12"
        refs = (ledger_ref,) if invoice is None else (ledger_ref, SourceRef(invoice.id, "page 1"))
        unknown = invoice is None or invoice.content == b"obscured"
        gross = Claim("gross", None if unknown else 14_407,
                      "unverified" if unknown else "verified", refs,
                      "Invoice total is unavailable" if unknown else None)
        exception = ExceptionItem("missing-gross", item_id, "invoice-total", "Invoice total unavailable", refs)
        row = RegisterRow(
            item_id, "Example", "INV-12" if invoice else None, invoice.id if invoice else None,
            None, None, "Repairs", printed_gross=gross, refs=refs, gl_row_ids=("gl:12",),
        )
        openings = carry.open_payables + data.opening_payables
        return SpendResult(
            register=(row,),
            opening_payables=openings,
            ending_payables=() if tracker.content == b"paid" else openings,
            report_figures=(ReportFigure("gross", "Gross", gross.value, gross.status, (gross.id,), refs),),
            exceptions=(exception,) if unknown else (),
        )

    def export(snapshot, destination):
        destination.mkdir(parents=True, exist_ok=True)
        workbook, pdf = destination / "close.xlsx", destination / "close.pdf"
        for path in (workbook, pdf):
            path.write_text(f"{snapshot.revision_id}: {snapshot.report_figures[0].value}")
        return ExportPaths(workbook, pdf, snapshot.revision_id)

    workspace = FixtureWorkspace()
    install("intake", load=load)
    install("bank", reconcile=reconcile)
    install("spend", review=review)
    install("exports", export=export)
    install("workspace", Workspace=lambda path: workspace)
    return workspace


def coordinator_for(workspace):
    try:
        module = import_module("caddie_interview.coordinator")
    except ModuleNotFoundError as error:
        pytest.fail(f"Coordinator is unavailable: {error}")
    return module.Coordinator(workspace)


def packet_at(tmp_path, folder, content=b"opening"):
    packet = tmp_path / folder
    packet.mkdir()
    (packet / "tracking.xlsx").write_bytes(content)
    return packet


def test_first_run_uses_opening_payables_and_next_period_uses_one_finalized_carry(workflow_modules, tmp_path):
    workspace = workflow_modules
    coordinator = coordinator_for(workspace)
    september = coordinator.run(packet_at(tmp_path, "september"), SCOPE)
    assert [payable.outstanding_cents for payable in september.opening_payables] == [1_440]
    september = coordinator.finalize(SCOPE, "Dana", ("missing-gross",))
    september_export = coordinator.export(SCOPE, september.revision_id, tmp_path / "reports")
    original = tuple(path.read_bytes() for path in (september_export.workbook, september_export.pdf))
    assert september_export.workbook.parent.name == date.today().isoformat()

    october = Scope("lakeshore", "2026-10")
    other_clinic = Scope("other", "2026-10")
    october_packet = packet_at(tmp_path, "october", b"paid")
    second = coordinator.run(october_packet, october)
    assert second.opening_payables == september.ending_payables
    assert coordinator.run(october_packet, other_clinic).opening_payables[0].source != september.ending_payables[0].source
    old_review = coordinator.review(october)
    updated_invoice = tmp_path / "repair.pdf"
    updated_invoice.write_bytes(b"visible")
    updated = coordinator.attach_evidence(october, old_review.register[0].id, updated_invoice)
    assert updated.register[0].id == old_review.register[0].id
    assert updated.register[0].printed_gross.value == 14_407
    october_close = coordinator.finalize(october, "Dana", ())
    october_export = coordinator.export(october, october_close.revision_id, tmp_path / "reports")
    assert october_export.revision_id == october_close.revision_id
    assert october_export.workbook.parent.name == f"{september_export.workbook.parent.name} (2)"
    assert tuple(path.read_bytes() for path in (september_export.workbook, september_export.pdf)) == original

    november = coordinator.run(october_packet, Scope("lakeshore", "2026-11"))
    assert november.opening_payables == ()


def test_acknowledgment_leaves_disclosed_claim_and_finalized_revision_intact(workflow_modules, tmp_path):
    workspace = workflow_modules
    coordinator = coordinator_for(workspace)
    packet = packet_at(tmp_path, "september")
    draft = coordinator.run(packet, SCOPE)
    decision = Decision("missing-gross", "acknowledge", "Dana", datetime(2026, 10, 1, tzinfo=UTC),
                        "Requested a readable copy", draft.exceptions[0].refs)
    reviewed = coordinator.record_decision(SCOPE, decision)
    assert reviewed.decisions == (decision,)
    assert reviewed.report_figures[0].status == "unverified"
    with pytest.raises(ValueError, match="missing-gross"):
        coordinator.finalize(SCOPE, "Dana", ())

    finalized = coordinator.finalize(SCOPE, "Dana", ("missing-gross",))
    assert finalized.state == "Finalized with evidence exceptions"
    assert finalized.decisions[-1].subject_id == finalized.revision_id
    assert finalized.exceptions == draft.exceptions
    assert finalized.report_figures[0].value is None
    acknowledgement = next(item for item in reversed(finalized.decisions) if item.subject_id == "missing-gross")
    assert acknowledgement.reviewer == "Dana"
    assert acknowledgement.timestamp.utcoffset() is not None
    assert acknowledgement.refs == draft.exceptions[0].refs

    (packet / "tracking.xlsx").unlink()
    attachment = tmp_path / "replacement.pdf"
    attachment.write_bytes(b"obscured")
    coordinator = coordinator_for(workspace)
    updated = coordinator.attach_evidence(SCOPE, "missing-gross", attachment)
    assert updated.state == "Draft"
    assert updated.parent_revision_id == finalized.revision_id
    assert updated.exceptions[0].subject_id == draft.register[0].id
    assert updated.exceptions[0].id == "missing-gross"
    assert workspace.revision(SCOPE, finalized.revision_id) == finalized
    assert any(item.action == "attach_evidence" and item.subject_id == draft.register[0].id
               for item in updated.decisions)
    assert any(stored.content == b"obscured" for stored in workspace.sources(SCOPE, updated.revision_id))


def test_cli_routes_close_and_reports_unverified_figures(workflow_modules, tmp_path, capsys):
    from caddie_interview import main

    packet = packet_at(tmp_path, "september")
    scope = ["--workspace", str(tmp_path / "workspace.db"), "--clinic", "lakeshore", "--period", "2026-09"]
    assert main(["run", str(packet), *scope]) == 0
    assert "missing-gross" in capsys.readouterr().out
    assert main(["review", *scope]) == 0
    assert "unverified" in capsys.readouterr().out
    assert main(["finalize", *scope, "--reviewer", "Dana", "--acknowledge", "missing-gross"]) == 0
    assert "Finalized with evidence exceptions" in capsys.readouterr().out
    assert main(["export", *scope, str(tmp_path / "reports")]) == 0
    assert "close.pdf" in capsys.readouterr().out


def test_reimport_preserves_attached_invoice_and_uses_replacement(workflow_modules, tmp_path):
    coordinator = coordinator_for(workflow_modules)
    packet = packet_at(tmp_path, "september")
    original = packet / "invoices" / "original.pdf"
    original.parent.mkdir()
    original.write_bytes(b"obscured")
    draft = coordinator.run(packet, SCOPE)
    attachment = tmp_path / "renamed.pdf"
    attachment.write_bytes(b"visible")

    attached = coordinator.attach_evidence(SCOPE, draft.register[0].id, attachment)
    assert attached.report_figures[0].value == 14_407
    rerun = coordinator.run(packet, SCOPE)
    assert rerun.report_figures[0].value == 14_407
    assert rerun.decisions == attached.decisions
    assert original.read_bytes() == b"obscured"


def test_amendment_attaches_to_agreement_and_keeps_the_baseline_source(workflow_modules, tmp_path):
    coordinator = coordinator_for(workflow_modules)
    packet = packet_at(tmp_path, "september")
    agreement = packet / "contracts" / "agreement.pdf"
    agreement.parent.mkdir()
    agreement.write_bytes(b"version:1")
    draft = coordinator.run(packet, SCOPE)

    amendment = tmp_path / "amendment.pdf"
    amendment.write_bytes(b"version:2")
    updated = coordinator.attach_evidence(SCOPE, draft.contracts[0].agreement_id, amendment)
    assert {version.version_id for version in updated.contracts} == {"version:1", "version:2"}
    assert updated.decisions[-1].subject_id == "agreement:1"


@pytest.fixture
def finalized_bank_close(workflow_modules, tmp_path):
    coordinator = coordinator_for(workflow_modules)
    packet = packet_at(tmp_path, "september")
    original = packet / "bank_statements" / "operating.pdf"
    original.parent.mkdir()
    original.write_bytes(b"1000|2026-09-01|2026-09-30|1,2,4|4")
    coordinator.run(packet, SCOPE)
    snapshot = coordinator.finalize(SCOPE, "Dana", ("missing-bank-page", "missing-gross"))
    return coordinator, workflow_modules, packet, snapshot


@pytest.mark.parametrize("content", [
    pytest.param(b"1000|2026-09-01|2026-09-30|3|", id="page-3-alone"),
    pytest.param(b"1000|2026-09-01|2026-09-30|1,2,3|3", id="omits-original-page"),
    pytest.param(b"1010|2026-09-01|2026-09-30|1,2,3,4|4", id="different-account"),
    pytest.param(b"1000|2026-08-01|2026-08-31|1,2,3,4|4", id="different-period"),
    pytest.param(b"unreadable", id="unreadable-attachment"),
])
def test_incomplete_or_unrelated_bank_attachment_preserves_finalized_packet(
    finalized_bank_close, tmp_path, content,
):
    coordinator, workspace, _, finalized = finalized_bank_close
    files = workspace.sources(SCOPE, finalized.revision_id)
    attachment = tmp_path / "bank-evidence.pdf"
    attachment.write_bytes(content)

    with pytest.raises(ValueError, match="complete bank statement"):
        coordinator.attach_evidence(SCOPE, "1000", attachment)

    assert coordinator.review(SCOPE) == finalized
    assert workspace.sources(SCOPE, finalized.revision_id) == files
    assert finalized.reconciliation.statements[0].observed_pages == (1, 2, 4)


def test_complete_bank_replacement_opens_draft_and_preserves_finalized_packet(
    finalized_bank_close, tmp_path,
):
    coordinator, workspace, packet, finalized = finalized_bank_close
    files = workspace.sources(SCOPE, finalized.revision_id)
    attachment = tmp_path / "complete-statement.pdf"
    content = b"1000|2026-09-01|2026-09-30|1,2,3,4|4"
    attachment.write_bytes(content)

    updated = coordinator.attach_evidence(SCOPE, "missing-bank-page", attachment)

    assert updated.state == "Draft"
    assert updated.parent_revision_id == finalized.revision_id
    assert updated.reconciliation.statements[0].observed_pages == (1, 2, 3, 4)
    assert updated.reconciliation.coverage[0].missing_pages == ()
    assert {issue.id for issue in updated.exceptions} == {"missing-gross"}
    assert [file.content for file in workspace.sources(SCOPE, updated.revision_id)
            if file.role == "statement"] == [content]
    assert workspace.revision(SCOPE, finalized.revision_id) == finalized
    assert workspace.sources(SCOPE, finalized.revision_id) == files
    assert coordinator.run(packet, SCOPE).reconciliation.statements == updated.reconciliation.statements


def test_retry_export_reuses_date_after_write_failure(workflow_modules, tmp_path, monkeypatch):
    coordinator = coordinator_for(workflow_modules)
    snapshot = coordinator.run(packet_at(tmp_path, "september"), SCOPE)
    reports = tmp_path / "reports"
    exports = import_module("caddie_interview.exports")
    render = exports.export

    def fail_after_workbook(snapshot, folder):
        (folder / "close.xlsx").write_text("partial")
        raise OSError("PDF unavailable")

    monkeypatch.setattr(exports, "export", fail_after_workbook)
    with pytest.raises(OSError, match="PDF unavailable"):
        coordinator.export(SCOPE, snapshot.revision_id, reports)
    assert list(reports.iterdir()) == []

    monkeypatch.setattr(exports, "export", render)
    result = coordinator.export(SCOPE, snapshot.revision_id, reports)
    assert result.workbook.parent == reports / date.today().isoformat()
    assert result.pdf.parent == result.workbook.parent
