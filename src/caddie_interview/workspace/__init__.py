"""Local workspace persistence, backup, and restore.

One SQLite database per workspace. Source bytes are deduplicated by content
hash; each revision keeps an exact packet of sources plus the serialized
immutable snapshot and an audit record written in the same transaction.
"""

import json
import os
import sqlite3
from dataclasses import fields, is_dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Union, get_args, get_origin

from ..contracts import CarryForward, CloseSnapshot, Source

SNAPSHOT_SCHEMA_VERSION = "1"
SCHEMA_VERSION = "2"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    content BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revisions (
    clinic_id TEXT NOT NULL,
    period TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    state TEXT NOT NULL,
    parent_revision_id TEXT,
    snapshot_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (clinic_id, period, revision_id)
);
CREATE TABLE IF NOT EXISTS revision_sources (
    clinic_id TEXT NOT NULL,
    period TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES sources(id),
    relative_path TEXT NOT NULL,
    role TEXT NOT NULL,
    PRIMARY KEY (clinic_id, period, revision_id, source_id, relative_path)
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clinic_id TEXT NOT NULL,
    period TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    action TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    reason TEXT NOT NULL,
    refs_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

_REQUIRED_TABLES = {
    "metadata", "sources", "revisions", "revision_sources", "audit_log",
}


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name)) for f in fields(value)}
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def _from_dataclass(cls, data):
    kwargs = {}
    for field in fields(cls):
        if field.name not in data:
            raise ValueError(f"Missing field {field.name} in {cls.__name__}")
        kwargs[field.name] = _from_json(field.type, data[field.name])
    return cls(**kwargs)


def _from_json(target, value):
    if value is None:
        return None
    origin = get_origin(target)
    if origin is None:
        if target is date:
            return date.fromisoformat(value)
        if target is datetime:
            return datetime.fromisoformat(value)
        if target is Decimal:
            return Decimal(value)
        if is_dataclass(target):
            return _from_dataclass(target, value)
        if target is str:
            return value
        if target is int:
            return int(value)
        if target is bool:
            return bool(value)
        return value
    if origin is Union:
        for member in get_args(target):
            if member is type(None):
                continue
            try:
                return _from_json(member, value)
            except Exception:
                continue
        return value
    if origin is tuple:
        args = get_args(target)
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_from_json(args[0], item) for item in value)
        return tuple(_from_json(arg, item) for arg, item in zip(args, value))
    if origin is list:
        args = get_args(target)
        return [_from_json(args[0], item) for item in value]
    if is_dataclass(origin):
        return _from_dataclass(origin, value)
    return value


def _serialize_snapshot(snapshot):
    payload = {"schema_version": SNAPSHOT_SCHEMA_VERSION, "snapshot": _jsonable(snapshot)}
    return json.dumps(payload)


def _deserialize_snapshot(text):
    payload = json.loads(text)
    if payload.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise ValueError("Unsupported snapshot schema version")
    snapshot = payload["snapshot"]
    snapshot.setdefault("invoices", None)
    return _from_dataclass(CloseSnapshot, snapshot)


def _cleanup_temp(path):
    if path is None:
        return
    try:
        path.unlink()
    except OSError:
        pass


def _verify_backup(path):
    conn = sqlite3.connect(path)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchall()
        if integrity != [("ok",)]:
            raise ValueError("Backup failed integrity check")
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError("Backup failed foreign key check")
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        missing = _REQUIRED_TABLES - tables
        if missing:
            raise ValueError(f"Backup schema is missing tables: {sorted(missing)}")
        version = conn.execute(
            "SELECT value FROM metadata WHERE key='schema_version'"
        ).fetchone()
        if version is None or version[0] != SCHEMA_VERSION:
            raise ValueError("Backup schema version mismatch")
    finally:
        conn.close()


class Workspace:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size > 0:
            self._migrate_if_needed()
            self._verify_existing_workspace()
        else:
            self._initialize()

    def _verify_existing_workspace(self):
        conn = sqlite3.connect(self.path)
        try:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            missing = _REQUIRED_TABLES - tables
            if missing:
                raise ValueError(f"Not a workspace database: missing tables {sorted(missing)}")
            version = conn.execute(
                "SELECT value FROM metadata WHERE key='schema_version'"
            ).fetchone()
            if version is None or version[0] != SCHEMA_VERSION:
                raise ValueError("Not a workspace database: schema version mismatch")
        finally:
            conn.close()

    def _migrate_if_needed(self):
        conn = sqlite3.connect(self.path)
        try:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "metadata" not in tables:
                raise ValueError("Not a workspace database: missing metadata table")
            version = conn.execute(
                "SELECT value FROM metadata WHERE key='schema_version'"
            ).fetchone()
            if version is None:
                raise ValueError("Not a workspace database: missing schema version")
            if version[0] == SCHEMA_VERSION:
                return
            if version[0] == "1":
                self._migrate_v1_to_v2(conn)
                return
            raise ValueError(f"Unsupported schema version: {version[0]}")
        finally:
            conn.close()

    def _migrate_v1_to_v2(self, conn):
        with conn:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(revision_sources)").fetchall()
            }
            if "role" not in columns:
                conn.execute("ALTER TABLE revision_sources ADD COLUMN role TEXT NOT NULL DEFAULT ''")
            if "source_paths" in tables:
                conn.execute(
                    "UPDATE revision_sources SET role = ("
                    "SELECT sp.role FROM source_paths sp "
                    "WHERE sp.source_id = revision_sources.source_id "
                    "AND sp.relative_path = revision_sources.relative_path) "
                    "WHERE role = '' AND EXISTS ("
                    "SELECT 1 FROM source_paths sp "
                    "WHERE sp.source_id = revision_sources.source_id "
                    "AND sp.relative_path = revision_sources.relative_path)"
                )
                conn.execute("DROP TABLE source_paths")
            unbackfilled = conn.execute(
                "SELECT COUNT(*) FROM revision_sources WHERE role = ''"
            ).fetchone()[0]
            if unbackfilled:
                raise ValueError(
                    f"Cannot migrate workspace: {unbackfilled} revision source(s) have no role"
                )
            conn.execute(
                "UPDATE metadata SET value=? WHERE key='schema_version'",
                (SCHEMA_VERSION,),
            )

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _initialize(self):
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO metadata (key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )

    def latest(self, scope):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT snapshot_json FROM revisions "
                "WHERE clinic_id=? AND period=? ORDER BY rowid DESC LIMIT 1",
                (scope.clinic_id, scope.period),
            ).fetchone()
        return _deserialize_snapshot(row[0]) if row else None

    def revision(self, scope, revision_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT snapshot_json FROM revisions "
                "WHERE clinic_id=? AND period=? AND revision_id=?",
                (scope.clinic_id, scope.period, revision_id),
            ).fetchone()
        return _deserialize_snapshot(row[0]) if row else None

    def sources(self, scope, revision_id):
        with self._connect() as conn:
            revision_exists = conn.execute(
                "SELECT 1 FROM revisions WHERE clinic_id=? AND period=? AND revision_id=?",
                (scope.clinic_id, scope.period, revision_id),
            ).fetchone()
            if revision_exists is None:
                raise ValueError(f"Unknown revision: {revision_id}")
            rows = conn.execute(
                "SELECT s.id, rs.relative_path, rs.role, s.content "
                "FROM revision_sources rs "
                "JOIN sources s ON s.id = rs.source_id "
                "WHERE rs.clinic_id=? AND rs.period=? AND rs.revision_id=? "
                "ORDER BY rs.relative_path",
                (scope.clinic_id, scope.period, revision_id),
            ).fetchall()
        return tuple(Source(row[0], row[1], row[2], row[3]) for row in rows)

    def source_bytes(self, source_id: str) -> bytes | None:
        """Return stored evidence bytes by content hash across all revisions."""
        with self._connect() as conn:
            row = conn.execute("SELECT content FROM sources WHERE id=?", (source_id,)).fetchone()
        return row[0] if row is not None else None

    def carry_forward(self, scope):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT snapshot_json FROM revisions "
                "WHERE clinic_id=? AND period<? AND state LIKE 'Finalized%' "
                "ORDER BY period DESC, rowid DESC LIMIT 1",
                (scope.clinic_id, scope.period),
            ).fetchone()
        if row is None:
            return CarryForward()
        snapshot = _deserialize_snapshot(row[0])
        return CarryForward(
            contracts=tuple(v for v in snapshot.contracts if v.approval_status == "approved"),
            open_payables=snapshot.ending_payables,
            unresolved_items=snapshot.exceptions,
            decisions=snapshot.decisions,
            prior_revision_id=snapshot.revision_id,
        )

    def save(self, snapshot, sources):
        scope = snapshot.scope
        seen_paths = {}
        for source in sources:
            expected = sha256(source.content).hexdigest()
            if source.id != expected:
                raise ValueError(
                    f"Source hash mismatch for {source.relative_path}: "
                    f"id {source.id} does not match sha256 of content"
                )
            identity = (source.id, source.role)
            prior = seen_paths.get(source.relative_path)
            if prior is not None and prior != identity:
                raise ValueError(f"Conflicting sources at one packet path: {source.relative_path}")
            seen_paths[source.relative_path] = identity
        created_at = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM revisions WHERE clinic_id=? AND period=? AND revision_id=?",
                (scope.clinic_id, scope.period, snapshot.revision_id),
            ).fetchone()
            if existing is not None:
                raise ValueError(f"Revision already exists: {snapshot.revision_id}")
            for source in sources:
                conn.execute(
                    "INSERT OR IGNORE INTO sources (id, content, created_at) VALUES (?, ?, ?)",
                    (source.id, source.content, created_at),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO revision_sources "
                    "(clinic_id, period, revision_id, source_id, relative_path, role) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (scope.clinic_id, scope.period, snapshot.revision_id, source.id,
                     source.relative_path, source.role),
                )
            conn.execute(
                "INSERT INTO revisions "
                "(clinic_id, period, revision_id, state, parent_revision_id, snapshot_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (scope.clinic_id, scope.period, snapshot.revision_id, snapshot.state,
                 snapshot.parent_revision_id, _serialize_snapshot(snapshot), created_at),
            )
            parent_decisions = self._parent_decisions(conn, snapshot)
            for decision in snapshot.decisions:
                if decision in parent_decisions:
                    continue
                conn.execute(
                    "INSERT INTO audit_log "
                    "(clinic_id, period, revision_id, subject_id, action, reviewer, "
                    "timestamp, reason, refs_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (scope.clinic_id, scope.period, snapshot.revision_id, decision.subject_id,
                     decision.action, decision.reviewer, decision.timestamp.isoformat(),
                     decision.reason, json.dumps([_jsonable(ref) for ref in decision.refs]),
                     created_at),
                )

    def _parent_decisions(self, conn, snapshot):
        if not snapshot.parent_revision_id:
            return set()
        row = conn.execute(
            "SELECT snapshot_json FROM revisions "
            "WHERE clinic_id=? AND period=? AND revision_id=?",
            (snapshot.scope.clinic_id, snapshot.scope.period, snapshot.parent_revision_id),
        ).fetchone()
        if row is None:
            return set()
        parent = _deserialize_snapshot(row[0])
        return set(parent.decisions)

    def backup(self, destination):
        destination = Path(destination)
        if destination.resolve() == self.path.resolve():
            raise ValueError("Backup destination must not be the live workspace file")
        parent = destination.parent
        if not parent.is_dir():
            raise OSError(f"Backup destination directory does not exist: {parent}")
        temp_path = None
        try:
            with NamedTemporaryFile(
                prefix=f".{destination.name}.", suffix=".tmp", dir=parent, delete=False
            ) as temp:
                temp_path = Path(temp.name)
            with sqlite3.connect(self.path) as source:
                with sqlite3.connect(temp_path) as dest:
                    source.backup(dest)
            _verify_backup(temp_path)
            temp_path.replace(destination)
        except Exception:
            _cleanup_temp(temp_path)
            raise

    @staticmethod
    def restore(backup, destination):
        backup = Path(backup)
        destination = Path(destination)
        if destination.exists():
            raise ValueError(f"Destination already exists: {destination}")
        _verify_backup(backup)
        parent = destination.parent
        if not parent.is_dir():
            raise OSError(f"Restore destination directory does not exist: {parent}")
        temp_path = None
        try:
            with NamedTemporaryFile(
                prefix=f".{destination.name}.", suffix=".tmp", dir=parent, delete=False
            ) as temp:
                temp_path = Path(temp.name)
            with sqlite3.connect(backup) as source:
                with sqlite3.connect(temp_path) as dest:
                    source.backup(dest)
            _verify_backup(temp_path)
        except Exception:
            _cleanup_temp(temp_path)
            raise
        try:
            os.link(temp_path, destination)
        except FileExistsError as error:
            _cleanup_temp(temp_path)
            raise ValueError(f"Destination already exists: {destination}") from error
        except Exception:
            _cleanup_temp(temp_path)
            raise
        _cleanup_temp(temp_path)
