# Month-end workflow

This is the proposed design for a single-user desktop app. Dana opens or creates a workspace, selects a clinic and month, imports files, reviews exceptions, and exports the results. The program runs locally and opens the same workspace next month. See [requirements](../REQUIREMENTS.md) for the behavior the design needs to support.

## Data flow

| Workflow | Reads | Passes forward |
| --- | --- | --- |
| Import and extraction | Monthly GL, statements, invoices, contracts and amendments, and opening payables for the first run | Original files, extracted fields with source locations, and input checks |
| GL validation | Extracted ledger, prior finalized book balances when available | Book opening balances, cash entries by account, invoice and payment postings, and validation issues |
| Bank reconciliation | Statement activity, validated GL cash entries, and prior reconciliation items | Matches, account completeness and balance checks, and exceptions on both sides |
| Invoice and contract review | Validated invoice fields, GL postings, open payables, bank payment matches, and effective contract terms | Invoice log, payment links, contract variances, and review exceptions |
| Review and export | Draft outputs, exceptions, evidence, and recorded decisions | Reconciliation and invoice detail, Marcus's one-page report, and a saved snapshot of the version reviewed |

Bank reconciliation and invoice validation can start once their inputs are ready. Bank matches provide evidence for payment dates and amounts. Invoice validation establishes what was billed. A missing bank page leaves that account incomplete while invoice and contract review can continue. The report identifies any figures that rely on incomplete evidence.

## Local workspace and audit history

Use one SQLite database per workspace, shared across months and scoped by clinic and period. For the pilot, store original PDFs, images, and workbooks in the database alongside the extracted records. This makes a workspace backup a single consistent copy. A database plus an evidence folder would also work, but both would have to be backed up and restored together.

- Give each business record a stable ID. Link each extracted field or imported row to its source file and page, cell, or row. Keep the original extracted value alongside any reviewed value and keep money in integer cents where possible.
- Deduplicate stored file bytes by content hash. Keep the file's role and links to the relevant clinic, period, and item. A repeat import must preserve existing records and reviewer decisions. A replacement file gets a new evidence record, with a link to what it replaces.
- Save each approved edit, evidence attachment, or review decision and its audit entry in one database transaction. Record who made the change, when, why, and the evidence used. For example, attach QF Plumbing's later invoice to the existing item and record the review that closes its exception.
- Recompute affected draft results after new evidence or a correction arrives. Freeze finalized outputs with their source versions, review decisions, open exceptions, and exported artifacts. Reopening a finalized period creates a new revision. Store the workspace outside the application bundle and back it up through an export that takes a consistent database snapshot.

For the pilot, assume one operator uses a workspace at a time. A recorded reviewer name supports the audit trail. Verifying identities independently would be a separate design choice.

## Contract versions

Keep a stable vendor and agreement record. Save each signed agreement or amendment as evidence for a version with effective dates and an approval record. Select the approved terms for the applicable invoice or service period. A late amendment can update an eligible draft and future runs. Signed-off reports retain the contract version and evidence they used. If an amendment warrants changing a finalized report, issue a revision and preserve both reports.

## Extraction and packaging

Read XLSX cells and PDF text directly when available. For scans or photos, render or straighten the page when useful, run local OCR, and check the extracted values against document totals and source evidence. Start by testing Tesseract on the scanned payroll statement and invoice photos. Compare Docling with Granite-Docling v2 only if the simpler approach struggles with table rows or layouts. Judge both on exact amounts and row alignment, package size, and run time. Covered values go to review.

Package the first build for the operator's target OS as a desktop bundle with its OCR engine and language data. Verify the packaged app on a clean machine with networking disabled. Keep the target OS, UI toolkit, and OCR choice open until the sample files establish what is needed.

References for the trial include [Tesseract preprocessing](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html), [Docling's model catalog](https://docling-project.github.io/docling/usage/model_catalog/), and [PyInstaller packaging](https://pyinstaller.org/en/latest/operating-mode.html).

## Opening balances

Validate the period and expected account numbers when reading the [GL opening balance note](../ASSUMPTIONS.md). Flag a missing or ambiguous value. Keep book and statement openings separate. Where available, check the book opening against the prior finalized book close and the bank opening against the prior statement close. Use the prior reconciliation to explain differences carried into the month.

## Practice-system sales and cash receipts

The [September GL](../September_2026_Lakeshore/GL_Export_Sep2026.xlsx) excludes individual sales, but it records posted cash receipts. For example, JE-4107 debits operating account 1000 and credits card settlements clearing account 1100 for $9,298.58. The operating statement has the same September 1 deposit. That ties the payout to the books. Verifying the sales, refunds, or fees behind the payout would require the settlement detail.

### September evidence

All 14 merchant settlements and all five branch deposits visible in the [operating statement](../September_2026_Lakeshore/bank_statements/Kestrel_Operating_100-4471-882_Sep2026.pdf) match September GL cash entries by type, date, and amount. Six additional card settlements and four branch deposits are booked in the GL from September 17 to 24. The PDF shows pages 1, 2, and 4 and contains 53 transaction rows against the stated 73. The missing page prevents confirming those entries and completing the operating account reconciliation.

### Live run

1. Check statement page numbering and compare extracted rows and amounts with the statement totals. If a page is missing, show the matches that can be supported and mark that account's reconciliation incomplete.
2. Match deposits to posted GL cash entries. With a complete statement, flag bank deposits missing from the GL for review. [Dana's email](../September_2026_Lakeshore/Email_from_Dana_Oct1.pdf) says she books bank-only items after reconciliation. Use the prior reconciliation and transaction details to investigate GL entries that have yet to clear.
3. Request a processor settlement report for an unexplained card payout. Use practice-system sales or tender detail if the task is to verify the underlying receipts. Ask for a complete statement first when statement coverage is the gap.
