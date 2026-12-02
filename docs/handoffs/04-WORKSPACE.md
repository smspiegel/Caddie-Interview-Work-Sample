# 04 Workspace, evidence, and recovery

**Owned paths:** `src/caddie_interview/workspace/` and `tests/workspace/`. Implement the [Workspace interface](CONTRACTS.md) with standard-library SQLite. This module owns application writes to SQLite.

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Use `superpowers:verification-before-completion` to verify restore and failed-backup behavior against real temporary database files.

- Persist source bytes with content hashes and preserve their associations with source names, business items, and period revisions. Store decision and evidence history and freeze finalized snapshots. Keep changes and their audit records in the same transaction.
- Load prior open payables, approved contract versions, unresolved items, and decisions by clinic and period. Carry source links forward. Reject writes that would overwrite an existing finalized revision.
- Implement `sources(scope, revision_id) -> tuple[Source, ...]` for the exact packet used by that revision. Use `source_bytes(source_id: str) -> bytes | None` to read historical evidence cited by carried payables and contract terms. Return `CarryForward.prior_revision_id` for the selected finalized close even when its ending payables are empty. Use `None` when no prior finalized close exists.
- Maintain one verified backup using SQLite's backup API. Write to a temporary file at the destination, verify integrity, foreign keys, and schema, then replace the old backup. Preserve it on failure. Restore into a new verified workspace and preserve the damaged primary.

**Check:** `uv run pytest tests/workspace`. Verify round trips for typed snapshots, original bytes, and decisions. Restore a verified backup, simulate a failed replacement, and confirm the previous copy and original finalized revision remain available.
