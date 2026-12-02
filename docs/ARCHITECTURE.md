# Month-end workflow

This is the proposed design for a single-user desktop app. Dana opens or creates a workspace, selects a clinic and month, imports files, reviews exceptions, and exports the results. The program runs locally and opens the same workspace next month. See the [requirements](../REQUIREMENTS.md) and [screen prompts](SCREEN-MOCKUPS.md).

## Data flow

| Workflow | Reads | Passes forward |
| --- | --- | --- |
| Import and extraction | Monthly GL, statements, invoices, contracts and amendments, and opening payables for the first run | Original files, extracted fields with source locations, and input checks |
| GL validation | Extracted ledger, prior finalized book balances when available | Book opening balances, cash entries by account, invoice and payment postings, and validation issues |
| Bank reconciliation | Statement activity, validated GL cash entries, and prior reconciliation items | Matches, account completeness and balance checks, and exceptions on both sides |
| Invoice and contract review | Validated invoice fields, GL postings, open payables, bank payment matches, and effective contract terms | Invoice log, payment links, contract variances, and review exceptions |
| Review and export | Draft outputs, exceptions, evidence, and recorded decisions | A saved report revision and the deliverables listed under [Exports](#exports) |

Bank reconciliation and invoice validation can start once their inputs are ready. Bank matches provide evidence for payment dates and amounts. Invoice validation establishes what was billed. A missing bank page limits transaction verification. Invoice and contract review continue, and the report discloses affected figures.

## Desktop review path

The desktop shows a connected path through Documents, Bank, Invoices, Contracts, Findings, and Export. It runs down the sidebar on wide windows and across the top on compact windows. The active stop is highlighted and the line tracks sections opened in the current session. Each section names what to check and where the next action goes. Back actions and the path allow revisiting evidence. Acknowledgment changes finding status through a recorded decision. Skip marks the record in the current desktop session and leaves its findings open for finalization. Findings summarize open items and acknowledgments before export. Draft export can retain open findings. Finalization uses the acknowledgment and disclosure already required by the coordinator.

Documents shows the check result, a short statement coverage cue when relevant, and the source file list. The file total counts inventory entries. Finding counts belong to review and retain their own meaning.

## Desktop progress

Intake reports the current document and the number of documents already checked in that pass. The count covers supported documents selected for parsing, including inputs that produce an exception. When checks reapply saved attachments, the coordinator reports preparation and starts a separate intake pass. Reconciliation, spend review, and workspace saving report their current stage. The desktop receives worker updates through Qt signals. The callback is optional for callers such as the CLI. The desktop cycles a trailing dot indicator while a worker is active.

## Local workspace and audit history

Use one SQLite database per workspace, shared across months and scoped by clinic and period. For the pilot, store original PDFs, images, and workbooks in the database alongside the extracted records. This makes a workspace backup a single consistent copy. A database plus an evidence folder would also work, but both would have to be backed up and restored together.

- Give each business record a stable ID. Link each extracted field or imported row to its source file and page, cell, or row. Keep the original extracted value alongside any reviewed value and keep money in integer cents where possible.
- Deduplicate stored file bytes by content hash. Keep the file's role and links to the relevant clinic, period, and item. A repeat import must preserve existing records and reviewer decisions. A replacement file gets a new evidence record, with a link to what it replaces.
- Save each approved edit, evidence attachment, or review decision and its audit entry in one database transaction. Record who made the change, when, why, and the evidence used. For example, attach QF Plumbing's later invoice to the existing item and record the review that closes its exception.
- Recompute affected draft results after new evidence or a correction arrives. Link a decision to the evidence version it reviewed so a changed source can prompt another review. Freeze finalized outputs with their source versions, review decisions, open exceptions, and exported artifacts. Reopening a finalized period creates a new revision.

Workflows pass record IDs and results through the local database. A new month reuses approved contract versions and carries forward open payables and outstanding reconciliation items from the prior saved close, with links to their origin. Unreviewed prior-period items stay visible as exceptions. On the first run, the prior-payables workbook provides the opening list. Draft notes and in-progress corrections are saved locally. Applying a correction, recording a review decision, and finalizing a report each require an explicit action.

Each revision has an active packet for reprocessing. Carried references resolve source bytes by content hash across the workspace, so an agreement can remain traceable through later closes without being imported again.

The desktop previews a bounded range of saved Excel evidence around a cited cell. Checked revisions preserve extracted invoice items for comparison with the ledger postings linked to that invoice. The UI shows source references for both evidence sets. Saving a copy writes the original bytes. The demo profile supplies Dana as the reviewer when the operator acknowledges a finding and enters a reason.

For the pilot, assume one operator uses a workspace at a time. A recorded reviewer name supports the audit trail. Verifying identities independently would be a separate design choice.

## Backup and recovery

Keep the live workspace outside the app bundle. Maintain one automatic, last-known-good backup in a separate folder, preferably on a different physical drive.

1. After a successful import batch, coalesced review saves, or finalization, create a snapshot using SQLite's backup API. Provide **Back up now** for an immediate checkpoint. Draft autosaves and backup copies have separate timestamps.
2. Write to a temporary file at the backup destination. Check SQLite integrity, foreign keys, and workspace metadata before replacing the previous backup. Keep the existing backup if any step fails. Show the last verified timestamp and any failure so Dana can retry.
3. If opening the primary fails an integrity check, offer to restore into a new workspace file. Preserve the damaged file. Verify the restored file and show the backup timestamp before Dana resumes. Changes made after the snapshot may need to be re-entered. A same-disk backup covers a corrupt database file. A separate drive also helps if the primary drive fails.

Test recovery with a corrupt workspace, an interrupted backup, and an unavailable backup destination. See the [SQLite backup API](https://www.sqlite.org/backup.html) and [SQLite integrity checks](https://sqlite.org/pragma.html#pragma_integrity_check).

## Exports

| Deliverable | Contents |
| --- | --- |
| One-page vendor spend report, PDF | Contract rates, invoiced and paid amounts, variances, non-contract spending by category, source references, and report status |
| Close workbook, XLSX | Account reconciliation detail, invoice register, contract comparisons, exceptions, and source references |
| Evidence ZIP, optional | Source documents referenced by the selected report revision and an index for tracing its figures |

Save exports under the operator’s local calendar date inside the folder Dana chooses. Same-day repeats use a numbered suffix to preserve earlier files. Draft exports show the period, revision, and open exceptions. Dana can acknowledge the disclosed gaps and finalize both files as **Finalized with evidence exceptions**. Finalization locks the reviewed revision. The app can re-save that revision's exports without recalculating them from a newer contract or ledger. A client export and a restorable workspace backup serve different purposes.

## Contract versions

Keep a stable vendor and agreement record. Save each signed agreement or amendment as evidence for a version with effective dates and an approval record. Select the approved terms for the applicable invoice or service period. A late amendment can update an eligible draft and future runs. Signed-off reports retain the contract version and evidence they used. If an amendment warrants changing a finalized report, issue a revision and preserve both reports.

## Extraction and packaging

Read XLSX cells and PDF text directly when available. For scans or photos, render or straighten the page when useful, run local OCR, and check the extracted values against document totals and source evidence. Start by testing Tesseract on the scanned payroll statement and invoice photos. See the [conditional OCR benchmark](../TASKS.md#follow-up-if-needed) for Docling with Granite-Docling v2 500M. Covered values go to review.

Test each workflow independently on the source packet before packaging. Then test the handoffs through export and restore a backup. Package for the operator's target OS after those checks. Verify the desktop bundle, including its OCR engine and language data, on a clean machine with networking disabled.

Build the September close end to end from the original inputs before building the full desktop interface. Test a second period with a carried payable and changed input. Then expose the working flow as **Choose folder → Run checks → Review exceptions → Export**. Keep evidence attachment, decision history, and backup and restore in the underlying workflow. Dedicated history and sign-off screens can wait.

References for the trial include [Tesseract preprocessing](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html), [Docling's model catalog](https://docling-project.github.io/docling/usage/model_catalog/), and [PyInstaller packaging](https://pyinstaller.org/en/latest/operating-mode.html).

## Opening balances

Validate the period and expected account numbers when reading the [GL opening balance note](../ASSUMPTIONS.md). Flag a missing or ambiguous value. Keep book and statement openings separate. Where available, check the book opening against the prior finalized book close and the bank opening against the prior statement close. Use the prior reconciliation to explain differences carried into the month.

## Practice-system sales and cash receipts

The [September GL](../September_2026_Lakeshore/GL_Export_Sep2026.xlsx) excludes individual sales, but it records posted cash receipts. For example, JE-4107 debits operating account 1000 and credits card settlements clearing account 1100 for $9,298.58. The operating statement has the same September 1 deposit. That ties the payout to the books. Verifying the sales, refunds, or fees behind the payout would require the settlement detail.

### September evidence

All 14 merchant settlements and all five branch deposits visible in the [operating statement](../September_2026_Lakeshore/bank_statements/Kestrel_Operating_100-4471-882_Sep2026.pdf) match September GL cash entries by type, date, and amount. Six additional card settlements and four branch deposits are booked in the GL from September 17 to 24. The PDF shows pages 1, 2, and 4 and contains 53 transaction rows against the stated 73. The missing page prevents confirming those entries and completing the operating account reconciliation.

### Live run

1. Check the statement period and page numbering. Compare extracted rows and amounts with statement totals. If a page is missing, verify matches supported by the visible lines and show the statement coverage. Label a plausible GL entry in the coverage gap **Cannot verify from supplied statement**. Compare summary totals and balances across the gap as aggregate evidence. For September the 20 unseen lines represent $53,067.94 of deposits and $50,677.29 of withdrawals, a net increase of $2,390.65. These figures corroborate the size of the gap. Individual transactions need bank detail.
2. Match deposits to posted GL cash entries. With a complete statement, flag bank deposits missing from the GL for review. [Dana's email](../September_2026_Lakeshore/Email_from_Dana_Oct1.pdf) says she books bank-only items after reconciliation. Use the prior reconciliation and transaction details to investigate GL entries that have yet to clear.
3. Request a processor settlement report for an unexplained card payout. Use practice-system sales or tender detail if the task is to verify the underlying receipts. Ask for a complete statement first when statement coverage is the gap.

Open an evidence exception that survives export and month rollover. Attach a later page or equivalent bank transaction export to the same exception, rerun the affected matches, and preserve the earlier report revision. Dana can acknowledge the gap and finalize the close. Each material claim keeps its value, evidence references where available, and verification status. Acknowledgment records review and leaves unresolved claims unverified. Later evidence can update those claims in a new revision.

## September reporting rules

- Compare September pre-HST invoice amounts to signed terms in effect for the billing period. MedWaste is $25 over the $385 supported rate. Dana confirmed there is no signed amendment. PawPrint is $170 under the $1,620 amended rate. Lakeshore rent matches the amended $6,200 rate.
- Keep bank-confirmed payments, GL-only payments, and invoice allocations distinguishable. Clearwater CDL-06120 shows $2,884.87 booked in JE-4128 and $2,384.87 paid in JE-4208 and on the September 29 bank line. Keep the $500 difference open for review and the printed total marked **Obscured**. Applying the printed 13% HST to the visible subtotal and rounding half up gives $2,384.87. This corroborates the payment without verifying the covered total.
- Show QF Plumbing's $1,275 booked expense and $1,440.75 payment as an exception with invoice pending. Exclude it from invoiced spend and invoice count. Exclude August invoices from September invoiced spend and include their confirmed September payments where the report calls for cash paid in September.
