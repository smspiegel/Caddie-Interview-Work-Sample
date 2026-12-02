# Tasks

## Ready

- Implement [06 Desktop](docs/handoffs/06-DESKTOP.md). The integration gate has passed.
- Validate the GL reporting period and parse opening balances by account.
- Fix Intake's GL opening-balance date for months other than September. The raw November smoke test preserved the amounts but saved September 1 dates.
- Check statement page numbers, item counts, and totals before reconciling an account.
- Add partial-statement reconciliation with aggregate corroboration and persistent evidence follow-up. Verify that Dana can finalize with disclosed exceptions and revise the report after new evidence arrives. See [REQ-05 and REQ-09](REQUIREMENTS.md).
- Match bank activity to GL cash entries and report exceptions on both sides.
- Ingest invoices, check contract terms, and prepare the vendor spend report.
- Add missing-evidence flags and support attaching later evidence to the existing item. Use QF Plumbing as the first example. See [REQ-01](REQUIREMENTS.md).
- Compare local OCR on the payroll scan and invoice photos. Check row alignment, amounts, run time, and bundle size.
- Define and verify contract carry-forward and report revision behavior across two months. See [REQ-06](REQUIREMENTS.md).
- Test each workflow independently, then test the handoffs through PDF and workbook export.
- Test workspace recovery from the last verified backup before packaging.
- Walk through the demo with the original September files, including missing and obscured evidence. Verify that corrections, attachments, and acknowledgments are recorded against the original items.
- Implement the [separate-tax claim convention](docs/handoffs/CONTRACTS.md#separate-tax-evidence) in Intake and Spend. Cover supported zero, readable charges, and unknown charges.
- Implement production draft-note persistence in Workspace and Coordinator. Verify that notes can be reopened and that save failures are visible.
- Implement evidence-backed manual corrections with an explicit apply action and an audit record. Keep finalized revisions accessible.
- Implement explicit contract rate approvals tied to the signed amendment, effective date, and approving reviewer.

## In progress

## Blocked

## Done

- Build and smoke-test the Windows 11 x64 and Linux x86-64 archives and publish the standalone downloads.
- Fix the launcher's close-month field contrast and month navigation.

- Compare the finalized September QA workbook with the independent manual close. Record the spend basis, bank extraction and matching differences, and payment evidence assumptions in [ASSUMPTIONS.md](ASSUMPTIONS.md).

- Build the Apple Silicon standalone archive and smoke-test the September packet through export.

- Confirm successful desktop exports and disable the completed action for the saved revision.
- Complete an independent September close from the source documents. See [manual findings](MANUAL_FINDINGS.md) and the [working workbook copy](outputs/manual-september/Tracking_Workbook_Lakeshore_Manual.xlsx).

- Improve desktop evidence review, findings, finalization, and dated export folders. See [REQ-15](REQUIREMENTS.md).
- Show Documents check status and the full source list in two columns. See [REQ-14](REQUIREMENTS.md).
- Guide the desktop through source checks, ordered review sections, and export. See [REQ-13](REQUIREMENTS.md).
- Fit desktop evidence panels, review tables, and disclosures to their content across laptop, compact, and maximized layouts.
- Preview cited Excel cells and record reason-only acknowledgments under the demo profile. See [REQ-12](REQUIREMENTS.md).
- Show live document counts and check stages in the desktop. See [REQ-11](REQUIREMENTS.md).
- Smoke-test the Desktop launcher with a raw November Lakeshore packet through Run checks, review, and draft export.
- Rerun both close gates and the full suite after Intake and Spend adopt the printed HST rate claim. Verify Atlas AAH-04970 and Clearwater CDL-06120 in the September workbook.
- Add the optional printed HST rate claim to the [shared invoice contract](docs/handoffs/CONTRACTS.md), with HST cents kept separately.
- Verify the September workbook, one-page PDF, and backup recovery, and check October's payable carry-forward, payment allocation, and revised evidence before releasing Desktop.
- Resolve carried contract evidence by source ID across three periods while preserving each revision's active packet. See the [Workspace contract](docs/handoffs/CONTRACTS.md#public-entry-points).
- Review both screen mockup passes and record what to keep, disclose on demand, or defer. See [mockup review](docs/MOCKUP-REVIEW.md).
- Test opening balance extraction against the September GL and verify both amounts against the bank statements.
- Compare September card settlements and branch deposits with the supplied operating statement and document the findings in [Architecture](docs/ARCHITECTURE.md).
- Scan the September packet for missing evidence. Found the missing QF Plumbing invoice, obscured totals on Clearwater invoice CDL-06120, and Brightline's absent Schedule A. Flag the MedWaste rate change for review because the packet contains no signed amendment.
- Cross-check Brightline's September rate and equipment description against its agreement, invoice, tracking workbook, and GL.

## Follow-up if needed

- Benchmark Docling with Granite-Docling v2 500M if Poppler and Tesseract repeatedly misassign rows or fields, or if the extraction failure remains ambiguous after inspecting the page. Compare exact field and row accuracy, runtime, and offline bundle size on the same examples. Keep missing or covered source content in evidence review.
- Revisit unverified September operating transactions when page 3, a complete statement, or equivalent bank detail is available. Issue a new revision if the evidence changes a finalized claim.
- Revisit the missing QF Plumbing invoice and unobscured Clearwater CDL-06120 copy when Dana can provide them.
- Ask Dana for Brightline's Schedule A or any signed amendments if a charge or equipment change depends on them, or if the review expands to the full equipment inventory.
