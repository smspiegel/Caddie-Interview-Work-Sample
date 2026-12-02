"""Workspace persistence, carry-forward, backup, and restore."""

import json
import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from caddie_interview.contracts import (
    Allocation,
    BankLine,
    BankMatch,
    BankResult,
    Claim,
    CloseSnapshot,
    ContractComparison,
    ContractVersion,
    Coverage,
    Decision,
    ExceptionItem,
    GLLine,
    GLOpening,
    Payable,
    RegisterRow,
    ReportFigure,
    Scope,
    Source,
    SourceRef,
    Statement,
)
from caddie_interview.workspace import Workspace

SCOPE = Scope("lakeshore", "2026-09")
NEXT = Scope("lakeshore", "2026-10")
OTHER_CLINIC = Scope("other", "2026-10")


def source_bytes(relative_path="invoices/example.pdf", role="invoice", content=b"fixture bytes"):
    return Source(sha256(content).hexdigest(), relative_path, role, content)


def decision(subject="reg:1", reason="Looks good", timestamp=None):
    return Decision(
        subject,
        "acknowledge",
        "Dana",
        timestamp or datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        reason,
        (SourceRef("source-1", "page 1"),),
    )


def bank_result():
    ref = SourceRef("source-1", "page 1")
    bank_line = BankLine("bank:1", date(2026, 9, 4), "Deposit", 1_235, None, ref)
    statement = Statement(
        "1000", date(2026, 9, 1), date(2026, 9, 30), (1, 2, 4), 4, 73,
        Claim("opening", 6_184_217, "verified", (ref,)),
        Claim("closing", None, "unverified", (ref,), "Closing unavailable"),
        None, None, ref, (bank_line,),
    )
    return BankResult(
        coverage=(Coverage("1000", 53, 73, (3,), 5_306_794, 5_067_729, 239_065),),
        matches=(BankMatch("bank:1", ("gl:1",), 1_235, "verified", None, (ref,)),),
        claims=(Claim("claim:1", 1_235, "verified", (ref,)),),
        exceptions=(ExceptionItem("exc:1", "operating-evidence", "missing-page", "Incomplete", (ref,)),),
        statements=(statement,),
        gl_openings=(GLOpening("1000", date(2026, 9, 1), Claim("opening", 6_184_217, "verified", (ref,))),),
        gl_lines=(GLLine("gl:1", date(2026, 9, 4), "JE-1", "AP", "6100", "Supplies", "Example", "INV-1", 1_235, 0, ref),),
    )


def register_row():
    ref = SourceRef("source-1", "page 1")
    return RegisterRow(
        "reg:1", "Example", "INV-1", "inv:1", date(2026, 9, 4), date(2026, 9, 4), "Repairs",
        printed_subtotal=Claim("subtotal", 1_235, "verified", (ref,)),
        printed_hst=Claim("hst", 161, "verified", (ref,)),
        printed_other_tax=None,
        printed_gross=Claim("gross", None, "unverified", (ref,), "Obscured"),
        calculated_subtotal=Claim("calc", 1_200, "verified", (ref,)),
        calculated_gross=None,
        booked_subtotal=Claim("booked", 1_235, "verified", (ref,)),
        booked_hst=Claim("booked-hst", 161, "verified", (ref,)),
        booked_gross=Claim("booked-gross", 1_396, "verified", (ref,)),
        paid=Claim("paid", 1_000, "verified", (ref,)),
        allocations=(Allocation("pay:1", "payable:1", date(2026, 9, 5), 1_000, "verified", (ref,), "bank-confirmed"),),
        refs=(ref,), gl_row_ids=("gl:1",),
    )


def payable(source=None, outstanding_cents=1_440):
    source = source or source_bytes("tracking.xlsx", "tracking", b"tracking bytes")
    return Payable("payable:1", "Example", "INV-0", date(2026, 8, 30), None, outstanding_cents,
                   SourceRef(source.id, "Open payables!A2"))


def contract(approval_status="approved", version_id="version:1", source=None):
    source = source or source_bytes("contracts/agreement.pdf", "contract", b"agreement bytes")
    return ContractVersion(
        "agreement:1", version_id, "Example", SCOPE.clinic_id,
        date(2026, 1, 1), None, 38_500, approval_status,
        SourceRef(source.id, "page 1"),
    )


def exception():
    ref = SourceRef("source-1", "page 1")
    return ExceptionItem("exc:1", "operating-evidence", "missing-page", "Incomplete", (ref,))


def snapshot(**changes):
    ref = SourceRef("source-1", "page 1")
    base = CloseSnapshot(
        scope=SCOPE,
        revision_id="rev:1",
        state="Draft",
        intake_refs=(ref,),
        reconciliation=bank_result(),
        register=(register_row(),),
        contract_comparisons=(ContractComparison(
            "Example", "version:1", 38_500, "inv:1",
            Claim("invoiced", 38_500, "verified", (ref,)),
            Claim("variance", 0, "verified", (ref,)), (ref,),
        ),),
        opening_payables=(payable(),),
        ending_payables=(payable(),),
        report_figures=(ReportFigure("gross", "Gross", 1_235, "verified", ("gross",), (ref,)),),
        exceptions=(exception(),),
        decisions=(decision(),),
        contracts=(contract(),),
        parent_revision_id="parent:0",
    )
    return replace(base, **changes)


def make_workspace(tmp_path, name="workspace.db"):
    return Workspace(tmp_path / name)


def test_snapshot_round_trip_with_original_bytes_and_decisions(tmp_path):
    workspace = make_workspace(tmp_path)
    content = b"original invoice bytes"
    src = source_bytes("invoices/example.pdf", "invoice", content)
    snap = snapshot(revision_id="rev:1")

    workspace.save(snap, (src,))

    reloaded = workspace.revision(SCOPE, "rev:1")
    assert reloaded == snap
    assert reloaded.decisions == snap.decisions
    assert workspace.sources(SCOPE, "rev:1") == (src,)


def test_sources_return_exact_packet_per_revision(tmp_path):
    workspace = make_workspace(tmp_path)
    packet_a = (source_bytes("contracts/b.pdf", "contract", b"b"), source_bytes("invoices/a.pdf", "invoice", b"a"))
    packet_b = (source_bytes("invoices/a.pdf", "invoice", b"a"),)

    workspace.save(snapshot(revision_id="rev:a"), packet_a)
    workspace.save(snapshot(revision_id="rev:b"), packet_b)

    assert set(workspace.sources(SCOPE, "rev:a")) == set(packet_a)
    assert set(workspace.sources(SCOPE, "rev:b")) == set(packet_b)


def test_sources_deduplicated_by_content_hash(tmp_path):
    workspace = make_workspace(tmp_path)
    content = b"shared bytes"
    src_a = source_bytes("invoices/a.pdf", "invoice", content)
    src_b = source_bytes("invoices/b.pdf", "invoice", content)

    workspace.save(snapshot(revision_id="rev:shared"), (src_a, src_b))

    assert set(workspace.sources(SCOPE, "rev:shared")) == {src_a, src_b}
    conn = sqlite3.connect(workspace.path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 1
    finally:
        conn.close()


def test_save_rejects_source_with_mismatched_hash(tmp_path):
    workspace = make_workspace(tmp_path)
    bad = Source("not-a-hash", "invoices/bad.pdf", "invoice", b"bytes")

    with pytest.raises(ValueError, match="hash"):
        workspace.save(snapshot(revision_id="rev:bad"), (bad,))


def test_finalized_revision_cannot_be_overwritten(tmp_path):
    workspace = make_workspace(tmp_path)
    snap = snapshot(revision_id="rev:finalized", state="Finalized")

    workspace.save(snap, (source_bytes(),))

    with pytest.raises(ValueError, match="rev:finalized"):
        workspace.save(snap, (source_bytes(),))
    assert workspace.revision(SCOPE, "rev:finalized") == snap


def test_latest_returns_most_recent_revision(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.save(snapshot(revision_id="rev:1"), (source_bytes(),))
    workspace.save(snapshot(revision_id="rev:2", state="Finalized"), (source_bytes(),))

    assert workspace.latest(SCOPE).revision_id == "rev:2"
    assert workspace.latest(Scope("lakeshore", "2026-10")) is None


def test_carry_forward_loads_latest_finalized_close(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes("tracking.xlsx", "tracking", b"tracking bytes")
    finalized = snapshot(
        revision_id="finalized:1",
        state="Finalized",
        ending_payables=(payable(source=src, outstanding_cents=1_440),),
        contracts=(contract(), contract(approval_status="pending", version_id="version:2")),
        exceptions=(exception(),),
        decisions=(decision(),),
    )

    workspace.save(finalized, (src,))

    carry = workspace.carry_forward(NEXT)
    assert carry.prior_revision_id == "finalized:1"
    assert carry.open_payables == finalized.ending_payables
    assert carry.unresolved_items == finalized.exceptions
    assert carry.decisions == finalized.decisions
    assert [version.version_id for version in carry.contracts] == ["version:1"]


def test_carry_forward_keeps_prior_revision_id_when_payables_empty(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes("tracking.xlsx", "tracking", b"tracking bytes")
    finalized = snapshot(revision_id="finalized:empty", state="Finalized", ending_payables=())

    workspace.save(finalized, (src,))

    carry = workspace.carry_forward(NEXT)
    assert carry.prior_revision_id == "finalized:empty"
    assert carry.open_payables == ()


def test_carry_forward_returns_none_when_no_prior_finalized_close(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.save(snapshot(revision_id="rev:draft", state="Draft"), (source_bytes(),))

    carry = workspace.carry_forward(NEXT)
    assert carry.prior_revision_id is None
    assert carry.open_payables == ()
    assert carry.contracts == ()
    assert carry.unresolved_items == ()
    assert carry.decisions == ()


def test_carry_forward_ignores_same_period_and_other_clinic(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes("tracking.xlsx", "tracking", b"tracking bytes")
    workspace.save(snapshot(scope=NEXT, revision_id="rev:same-period", state="Finalized"), (src,))
    other = snapshot(
        scope=OTHER_CLINIC,
        revision_id="rev:other-clinic",
        state="Finalized",
        ending_payables=(payable(source=src, outstanding_cents=5_000),),
    )
    workspace.save(other, (src,))

    assert workspace.carry_forward(NEXT).prior_revision_id is None
    assert workspace.carry_forward(OTHER_CLINIC).prior_revision_id is None


def test_audit_log_records_new_decisions_in_same_transaction(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes()
    snap = snapshot(revision_id="rev:1")
    workspace.save(snap, (src,))

    conn = sqlite3.connect(workspace.path)
    try:
        rows = conn.execute(
            "SELECT subject_id, action, reviewer, reason FROM audit_log WHERE revision_id='rev:1'"
        ).fetchall()
    finally:
        conn.close()
    assert rows == [("reg:1", "acknowledge", "Dana", "Looks good")]


def test_audit_log_records_only_new_decisions_since_parent(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes()
    snap = snapshot(revision_id="rev:1", decisions=(decision("reg:1"),))
    workspace.save(snap, (src,))
    snap2 = snapshot(
        revision_id="rev:2",
        parent_revision_id="rev:1",
        decisions=(decision("reg:1"), decision("reg:2", "Another look")),
    )
    workspace.save(snap2, (src,))

    conn = sqlite3.connect(workspace.path)
    try:
        rows = conn.execute(
            "SELECT subject_id FROM audit_log WHERE revision_id='rev:2'"
        ).fetchall()
    finally:
        conn.close()
    assert rows == [("reg:2",)]


def test_backup_and_restore_round_trip(tmp_path):
    workspace = make_workspace(tmp_path)
    content = b"original invoice bytes"
    src = source_bytes("invoices/example.pdf", "invoice", content)
    snap = snapshot(revision_id="finalized:1", state="Finalized")
    workspace.save(snap, (src,))

    backup_dest = tmp_path / "backups" / "workspace.db"
    backup_dest.parent.mkdir()
    workspace.backup(backup_dest)

    assert backup_dest.exists()

    restored = tmp_path / "restored.db"
    Workspace.restore(backup_dest, restored)

    restored_workspace = Workspace(restored)
    assert restored_workspace.revision(SCOPE, "finalized:1") == snap
    assert set(restored_workspace.sources(SCOPE, "finalized:1")) == {src}


def test_failed_backup_preserves_previous_copy_and_finalized_revision(tmp_path, monkeypatch):
    workspace = make_workspace(tmp_path)
    snap = snapshot(revision_id="finalized:1", state="Finalized")
    workspace.save(snap, (source_bytes(),))
    backup_dest = tmp_path / "backup.db"
    workspace.backup(backup_dest)
    before = backup_dest.read_bytes()

    def fail_verification(path):
        raise RuntimeError("integrity check failed")

    monkeypatch.setattr("caddie_interview.workspace._verify_backup", fail_verification)
    with pytest.raises(RuntimeError, match="integrity"):
        workspace.backup(backup_dest)

    assert backup_dest.read_bytes() == before
    conn = sqlite3.connect(backup_dest)
    try:
        revision_ids = conn.execute("SELECT revision_id FROM revisions").fetchall()
    finally:
        conn.close()
    assert revision_ids == [("finalized:1",)]


def test_backup_fails_when_destination_parent_missing(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.save(snapshot(revision_id="rev:1"), (source_bytes(),))

    with pytest.raises(OSError, match="destination"):
        workspace.backup(tmp_path / "missing-dir" / "backup.db")


def test_restore_refuses_to_overwrite_existing_destination(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.save(snapshot(revision_id="finalized:1", state="Finalized"), (source_bytes(),))
    backup_dest = tmp_path / "backup.db"
    workspace.backup(backup_dest)
    restored = tmp_path / "restored.db"
    restored.write_bytes(b"existing")

    with pytest.raises(ValueError, match="restored"):
        Workspace.restore(backup_dest, restored)


def test_restore_preserves_damaged_primary(tmp_path):
    workspace = make_workspace(tmp_path)
    snap = snapshot(revision_id="finalized:1", state="Finalized")
    workspace.save(snap, (source_bytes(),))
    backup_dest = tmp_path / "backup.db"
    workspace.backup(backup_dest)

    primary = tmp_path / "workspace.db"
    primary.write_bytes(b"corrupt primary")

    restored = tmp_path / "restored.db"
    Workspace.restore(backup_dest, restored)

    assert primary.read_bytes() == b"corrupt primary"
    restored_workspace = Workspace(restored)
    assert restored_workspace.revision(SCOPE, "finalized:1") == snap


def test_backup_refuses_to_overwrite_live_workspace(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.save(snapshot(revision_id="rev:1"), (source_bytes(),))
    live = workspace.path
    before = live.read_bytes()

    with pytest.raises(ValueError, match="live workspace"):
        workspace.backup(live)

    assert live.read_bytes() == before


def test_failed_restore_can_be_retried(tmp_path, monkeypatch):
    import caddie_interview.workspace as workspace_module

    workspace = make_workspace(tmp_path)
    snap = snapshot(revision_id="finalized:1", state="Finalized")
    workspace.save(snap, (source_bytes(),))
    backup_dest = tmp_path / "backup.db"
    workspace.backup(backup_dest)
    restored = tmp_path / "restored.db"

    real_verify = workspace_module._verify_backup
    calls = {"n": 0}

    def fail_once(path):
        if Path(path) != backup_dest and calls["n"] == 0:
            calls["n"] += 1
            raise RuntimeError("destination verification failed")
        return real_verify(path)

    monkeypatch.setattr("caddie_interview.workspace._verify_backup", fail_once)

    with pytest.raises(RuntimeError, match="destination verification"):
        Workspace.restore(backup_dest, restored)
    assert not restored.exists()

    Workspace.restore(backup_dest, restored)
    assert Workspace(restored).revision(SCOPE, "finalized:1") == snap


def test_save_rejects_conflicting_sources_at_one_path(tmp_path):
    workspace = make_workspace(tmp_path)
    one = source_bytes("invoices/conflict.pdf", "invoice", b"content one")
    two = source_bytes("invoices/conflict.pdf", "invoice", b"content two")

    with pytest.raises(ValueError, match="Conflicting sources"):
        workspace.save(snapshot(revision_id="rev:conflict"), (one, two))

    assert workspace.revision(SCOPE, "rev:conflict") is None


def test_save_rejects_conflicting_roles_at_one_path(tmp_path):
    workspace = make_workspace(tmp_path)
    invoice = source_bytes("invoices/conflict.pdf", "invoice", b"same content")
    contract_source = source_bytes("invoices/conflict.pdf", "contract", b"same content")

    with pytest.raises(ValueError, match="Conflicting sources"):
        workspace.save(snapshot(revision_id="rev:roles"), (invoice, contract_source))


def test_open_unrelated_sqlite_file_does_not_modify_it(tmp_path):
    unrelated = tmp_path / "unrelated.db"
    conn = sqlite3.connect(unrelated)
    try:
        conn.execute("CREATE TABLE something (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO something (name) VALUES ('untouched')")
        conn.commit()
    finally:
        conn.close()
    before = unrelated.read_bytes()

    with pytest.raises(ValueError, match="workspace"):
        Workspace(unrelated)

    assert unrelated.read_bytes() == before


def test_reopening_workspace_does_not_modify_it(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.save(snapshot(revision_id="rev:1"), (source_bytes(),))
    before = workspace.path.read_bytes()

    reopened = Workspace(workspace.path)

    assert reopened.revision(SCOPE, "rev:1") is not None
    assert workspace.path.read_bytes() == before


def test_empty_file_initializes_as_fresh_workspace(tmp_path):
    fresh = tmp_path / "fresh.db"
    fresh.write_bytes(b"")

    workspace = Workspace(fresh)

    assert workspace.revision(SCOPE, "rev:1") is None


def test_carried_payable_reference_resolves_to_original_file(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes("tracking.xlsx", "tracking", b"original tracking bytes")
    finalized = snapshot(
        revision_id="finalized:1",
        state="Finalized",
        ending_payables=(payable(source=src),),
    )
    workspace.save(finalized, (src,))

    carry = workspace.carry_forward(NEXT)
    assert carry.prior_revision_id == "finalized:1"
    carried = carry.open_payables[0]

    prior_sources = workspace.sources(SCOPE, carry.prior_revision_id)
    match = next((s for s in prior_sources if s.id == carried.source.source_id), None)
    assert match is not None
    assert match.relative_path == "tracking.xlsx"
    assert match.role == "tracking"
    assert match.content == b"original tracking bytes"

    current_src = source_bytes("invoices/current.pdf", "invoice", b"current bytes")
    workspace.save(snapshot(scope=NEXT, revision_id="current:1"), (current_src,))
    current_sources = workspace.sources(NEXT, "current:1")
    assert all(s.id != carried.source.source_id for s in current_sources)


def test_carried_contract_resolves_across_three_periods_without_reimport(tmp_path):
    workspace = make_workspace(tmp_path)
    src = source_bytes("contracts/agreement.pdf", "contract", b"agreement bytes")
    finalized = snapshot(
        revision_id="finalized:1",
        state="Finalized",
        contracts=(contract(source=src),),
    )
    workspace.save(finalized, (src,))

    october_src = source_bytes("invoices/october.pdf", "invoice", b"October packet")
    october = snapshot(
        scope=NEXT,
        revision_id="october:1",
        state="Finalized",
        contracts=workspace.carry_forward(NEXT).contracts,
    )
    workspace.save(october, (october_src,))

    november_scope = Scope(SCOPE.clinic_id, "2026-11")
    carry = workspace.carry_forward(november_scope)
    assert carry.prior_revision_id == october.revision_id
    assert carry.contracts == finalized.contracts
    november_src = source_bytes("invoices/november.pdf", "invoice", b"November packet")
    november = snapshot(scope=november_scope, revision_id="november:1", contracts=carry.contracts)
    workspace.save(november, (november_src,))

    reopened = Workspace(workspace.path)
    carried_ref = reopened.revision(november_scope, november.revision_id).contracts[0].source
    assert reopened.source_bytes(carried_ref.source_id) == b"agreement bytes"
    assert reopened.sources(SCOPE, finalized.revision_id) == (src,)
    assert reopened.sources(NEXT, october.revision_id) == (october_src,)
    assert reopened.sources(november_scope, november.revision_id) == (november_src,)


def test_source_bytes_returns_none_for_unknown_id(tmp_path):
    workspace = make_workspace(tmp_path)

    assert workspace.source_bytes("0" * 64) is None


def test_source_roles_preserved_per_revision(tmp_path):
    workspace = make_workspace(tmp_path)
    content = b"same bytes"
    src_invoice = source_bytes("invoices/example.pdf", "invoice", content)
    src_contract = source_bytes("invoices/example.pdf", "contract", content)

    workspace.save(snapshot(revision_id="rev:1"), (src_invoice,))
    workspace.save(snapshot(revision_id="rev:2", parent_revision_id="rev:1"), (src_contract,))

    assert workspace.sources(SCOPE, "rev:1") == (src_invoice,)
    assert workspace.sources(SCOPE, "rev:2") == (src_contract,)
    conn = sqlite3.connect(workspace.path)
    try:
        # Bytes are still deduplicated across revisions.
        assert conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 1
        assert conn.execute(
            "SELECT role FROM revision_sources WHERE revision_id='rev:1'"
        ).fetchone()[0] == "invoice"
        assert conn.execute(
            "SELECT role FROM revision_sources WHERE revision_id='rev:2'"
        ).fetchone()[0] == "contract"
    finally:
        conn.close()


def test_failed_restore_leaves_no_partial_file(tmp_path, monkeypatch):
    import caddie_interview.workspace as workspace_module

    workspace = make_workspace(tmp_path)
    snap = snapshot(revision_id="finalized:1", state="Finalized")
    workspace.save(snap, (source_bytes(),))
    backup_dest = tmp_path / "backup.db"
    workspace.backup(backup_dest)
    restored = tmp_path / "restored.db"

    real_verify = workspace_module._verify_backup

    def fail_staged(path):
        if Path(path) != backup_dest:
            raise RuntimeError("integrity check failed")
        return real_verify(path)

    monkeypatch.setattr("caddie_interview.workspace._verify_backup", fail_staged)

    with pytest.raises(RuntimeError, match="integrity"):
        Workspace.restore(backup_dest, restored)

    assert not restored.exists()
    assert [p for p in tmp_path.iterdir() if p.name.startswith(".restored.db.")] == []


_V1_SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE sources (id TEXT PRIMARY KEY, content BLOB NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE source_paths (source_id TEXT NOT NULL, relative_path TEXT NOT NULL,
    role TEXT NOT NULL, PRIMARY KEY (source_id, relative_path));
CREATE TABLE revisions (clinic_id TEXT NOT NULL, period TEXT NOT NULL,
    revision_id TEXT NOT NULL, state TEXT NOT NULL, parent_revision_id TEXT,
    snapshot_json TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (clinic_id, period, revision_id));
CREATE TABLE revision_sources (clinic_id TEXT NOT NULL, period TEXT NOT NULL,
    revision_id TEXT NOT NULL, source_id TEXT NOT NULL, relative_path TEXT NOT NULL,
    PRIMARY KEY (clinic_id, period, revision_id, source_id, relative_path));
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL,
    period TEXT NOT NULL, revision_id TEXT NOT NULL, subject_id TEXT NOT NULL,
    action TEXT NOT NULL, reviewer TEXT NOT NULL, timestamp TEXT NOT NULL,
    reason TEXT NOT NULL, refs_json TEXT NOT NULL, created_at TEXT NOT NULL);
"""


def _build_v1_workspace(path, src, snap, roles=("invoice",)):
    from caddie_interview.workspace import _jsonable

    payload = json.dumps({"schema_version": "1", "snapshot": _jsonable(snap)})
    conn = sqlite3.connect(path)
    conn.executescript(_V1_SCHEMA)
    conn.execute("INSERT INTO metadata (key, value) VALUES ('schema_version', '1')")
    conn.execute(
        "INSERT INTO sources (id, content, created_at) VALUES (?, ?, ?)",
        (src.id, src.content, "2026-12-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO source_paths (source_id, relative_path, role) VALUES (?, ?, ?)",
        (src.id, src.relative_path, roles[0]),
    )
    conn.execute(
        "INSERT INTO revisions (clinic_id, period, revision_id, state, parent_revision_id, snapshot_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (snap.scope.clinic_id, snap.scope.period, snap.revision_id, snap.state,
         snap.parent_revision_id, payload, "2026-12-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO revision_sources (clinic_id, period, revision_id, source_id, relative_path) "
        "VALUES (?, ?, ?, ?, ?)",
        (snap.scope.clinic_id, snap.scope.period, snap.revision_id, src.id, src.relative_path),
    )
    conn.commit()
    conn.close()


def test_old_schema_migrates_on_open(tmp_path):
    path = tmp_path / "old.db"
    src = source_bytes("invoices/old.pdf", "invoice", b"old content")
    snap = snapshot(revision_id="old:1")
    _build_v1_workspace(path, src, snap)

    workspace = Workspace(path)

    assert workspace.revision(SCOPE, "old:1") == snap
    assert workspace.sources(SCOPE, "old:1") == (src,)
    conn = sqlite3.connect(path)
    try:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "source_paths" not in tables
        version = conn.execute(
            "SELECT value FROM metadata WHERE key='schema_version'").fetchone()
        assert version[0] == "2"
        role = conn.execute(
            "SELECT role FROM revision_sources WHERE revision_id='old:1'").fetchone()
        assert role[0] == "invoice"
    finally:
        conn.close()


def test_old_schema_without_backfillable_role_fails_clearly(tmp_path):
    path = tmp_path / "bad.db"
    src = source_bytes("invoices/old.pdf", "invoice", b"old content")
    snap = snapshot(revision_id="old:1")
    _build_v1_workspace(path, src, snap)

    # Remove the only role source so the backfill has nothing to copy.
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM source_paths")
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="no role"):
        Workspace(path)


def test_unknown_schema_version_fails_clearly(tmp_path):
    workspace = make_workspace(tmp_path, "future.db")
    conn = sqlite3.connect(workspace.path)
    conn.execute("UPDATE metadata SET value='99' WHERE key='schema_version'")
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="Unsupported schema version"):
        Workspace(workspace.path)


def test_failed_publish_cleans_up_staged_file(tmp_path, monkeypatch):
    import caddie_interview.workspace as workspace_module

    workspace = make_workspace(tmp_path)
    snap = snapshot(revision_id="finalized:1", state="Finalized")
    workspace.save(snap, (source_bytes(),))
    backup_dest = tmp_path / "backup.db"
    workspace.backup(backup_dest)
    restored = tmp_path / "restored.db"

    real_link = workspace_module.os.link

    def fail_link(source, target):
        raise PermissionError("link denied")

    monkeypatch.setattr("caddie_interview.workspace.os.link", fail_link)

    with pytest.raises(PermissionError, match="link denied"):
        Workspace.restore(backup_dest, restored)

    assert not restored.exists()
    assert [p for p in tmp_path.iterdir() if p.name.startswith(".restored.db.")] == []
    monkeypatch.setattr("caddie_interview.workspace.os.link", real_link)
