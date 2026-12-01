# 06 Desktop workflow and shared design

**Owned paths:** `src/caddie_interview/desktop/` and `tests/desktop/`. Start after the two-month CLI gate. Use PySide6 Qt Widgets and the [coordinator interface](CONTRACTS.md) for **Choose folder → Run checks → Review exceptions → Export**. Keep calculations and persistence behind that interface.

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Use `design-taste:design-taste` for the shared UI kit and `charles-ux-animation` for disclosure, focus, save feedback, and error recovery.

- Show the clinic, period, current step, one main action, and meaningful text status. Open record-specific evidence, rate changes, and review controls where they become relevant. Put backup controls in Workspace settings. Use the [reviewed mockup patterns](../MOCKUP-REVIEW.md) and preserve the actual source exceptions.
- Put shared styles and recurring controls in `desktop/ui_kit/`. Use the monochrome studio direction: Hedvig Letters Sans with native fallback, vellum surfaces, graphite text, near-black primary controls, thin dividers, and semantic color paired with text. Use native controls, right-aligned amounts, visible focus, and readable labels. Extract shared widgets where screens repeat behavior.
- Persist draft notes and show local save or failure status. Use explicit actions to apply corrections, attach evidence, acknowledge gaps, and finalize. Support draft export and finalization with evidence exceptions. Request one destination for the two files.

**Check:** `uv run pytest tests/desktop`. Exercise the offline workflow with keyboard navigation, visible focus, text scaling, and explicit confirmation for material changes. Verify that the reviewed revision is what gets exported. Package only after this gate.
