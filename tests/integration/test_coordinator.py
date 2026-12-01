from datetime import UTC, datetime
from importlib import import_module
from types import ModuleType
import sys

import pytest

from caddie_interview.contracts import (
    BankResult,
    CarryForward,
    Claim,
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
from tests.fixtures import SCOPE, contract_version, prior_payable, source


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

    def load(folder, scope):
        files = []
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                relative_path = path.relative_to(folder).as_posix()
                role = {"invoices": "invoice", "contracts": "contract"}.get(relative_path.split("/")[0], "tracking")
                files.append(source(relative_path, role, path.read_bytes()))
        tracker = next(file for file in files if file.role == "tracking")
        agreements = tuple(
            contract_version(version_id=file.content.decode(), source=SourceRef(file.id, "page 1"))
            for file in files if file.role == "contract"
        )
        return IntakeResult(
            scope, tuple(files), contracts=agreements,
            opening_payables=(prior_payable(source=SourceRef(tracker.id, "Open payables!A2")),),
        )

    def reconcile(data, prior_items):
        return BankResult()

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
