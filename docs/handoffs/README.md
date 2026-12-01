# Clinic Close implementation handoffs

Send each agent its numbered brief and [data contracts](CONTRACTS.md). The [requirements](../../REQUIREMENTS.md), [assumptions](../../ASSUMPTIONS.md), [architecture](../ARCHITECTURE.md), and [mockup review](../MOCKUP-REVIEW.md) supply the case context.

1. Start with [00 Integration](00-INTEGRATION.md). The first checkpoint is importable contracts, shared fixtures, and a working test command.
2. Once that checkpoint passes, distribute [01 Intake](01-INTAKE.md), [02 Bank](02-BANK.md), [03 Spend](03-SPEND.md), [04 Workspace](04-WORKSPACE.md), and [05 Exports](05-EXPORTS.md). Each agent works against fixtures in its own folders.
3. Have the integration owner run the September CLI close and the second-month scenario, including recovery.
4. Distribute [06 Desktop](06-DESKTOP.md) after the CLI gate. Package only after verifying the desktop workflow.

## Workflow

```mermaid
flowchart LR
    Input[Monthly source files] --> Intake[Intake and validation]
    Intake --> Bank[Bank reconciliation]
    Intake --> Spend[Invoice and contract review]
    Bank -->|Payment evidence, when available| Spend
    Intake --> Close[Close coordinator]
    Bank --> Close
    Spend --> Close
    CLI[CLI] --> Close
    Desktop[Qt desktop with shared UI kit] --> Close
    Close -.- Note[Runs intake and checks<br/>Loads saved decisions<br/>Requests exports]
    Close -->|Evidence, decisions, and revisions| DB[(SQLite workspace)]
    DB -->|Open payables, approved contract versions,<br/>open exceptions, saved decisions| Close
    DB --> Backup[Verified backup]
    Close -->|One immutable revision| Export[Close workbook and one-page PDF]
```

Implementation folders are under `src/caddie_interview/` and test folders under `tests/`. The numbered briefs assign exclusive write paths. Source documents and other agents' folders are read-only. Route changes to a shared contract, fixture, or dependency through Integration. Each agent returns changed paths, test output, and any unresolved limitation. Workflow tests run with `uv run pytest tests/<area>`. The prototype should run locally without network access after setup.
