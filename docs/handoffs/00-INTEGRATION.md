# 00 Integration and CLI

**Owned paths:** package entry points, `contracts.py`, `coordinator.py`, `pyproject.toml`, `uv.lock`, shared test fixtures and integration tests. Workflow code belongs to the owners in the [index](README.md).

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Use `codebase-design` to keep the shared contracts and coordinator interface small. Use `superpowers:verification-before-completion` before releasing the shared fixtures and at the CLI gate.

1. Implement the common types and entry point signatures in [CONTRACTS.md](CONTRACTS.md). Add fixture builders for a GL line, statement, invoice, contract version, prior payable, and revision. Publish one green contract test before other owners start.
2. Use Python 3.14 and uv. Set up openpyxl, ReportLab, and pytest. Make Qt an optional desktop dependency. Document Poppler and Tesseract setup. Keep installed dependencies off the network during use.
3. Orchestrate load, bank, spend, workspace save, and export. Load carry-forward from the previous finalized period in the same clinic. Use the tracking workbook's opening payables on the first run and avoid importing duplicate carried balances.
4. Reuse stable business IDs when attaching evidence. Rerun affected checks and preserve the previous finalized revision. Track acknowledged exception IDs with the reviewer and time. Present unresolved material claims in the output while allowing finalization with disclosed evidence exceptions.
5. Expose `run`, `review`, `attach`, `finalize`, `export`, `backup`, and `restore` as CLI subcommands. Use `--workspace`, `--clinic`, and `--period` for period-scoped commands. Add a README walkthrough once commands work.

**Gate:** Run the September packet without altering it. Generate both artifacts from one finalized revision. With real Intake and Workspace, verify that a page-only attachment and a statement for the wrong account or month leave the saved close intact. Use a complete same-account, same-month PDF fixture to verify that replacement opens a new draft and preserves the original finalized revision and source bytes. Run a second period with an unpaid invoice and changed evidence. Check that backup recovery preserves sources and decisions. Run `uv run pytest tests` before releasing the desktop handoff.
