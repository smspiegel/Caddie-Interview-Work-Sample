# 01 Intake and validation

**Owned paths:** `src/caddie_interview/intake/` and `tests/intake/`. Implement `load(folder, scope) -> IntakeResult` using [the shared records](CONTRACTS.md).

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Use `pdf:pdf` for PDF and scan inspection and `spreadsheets:Spreadsheets` to verify the source workbook's sheets and cells. Implement the runtime with the tools specified below.

- Classify the GL XLSX, tracking workbook, bank statements, invoices, and contracts from the supplied folder. Preserve source bytes and locations. Read the ledger's opening balance note and `General ledger` rows with openpyxl. Read the August open-payable sheet as a first-run input. Treat Dana's partial invoice register as corroboration.
- Use Poppler for PDF text and page rendering. Use Tesseract for images and scan-only pages. Verify candidate amounts against printed totals and preserve uncertain extractions with a reason. A failed file should produce an issue without erasing usable records from other files.
- Preserve printed page labels and section references. Read the bank account number from the statement itself and verify it against the expected account for the clinic before assigning a GL account code. For Lakeshore, Kestrel `100-4471-882` maps to operating `1000`, and `100-4471-890` maps to payroll `1010`. A filename or an “Operating” label alone cannot establish account identity. Flag unreadable or unexpected account numbers and leave those statements unmapped.
- Extract declared counts and summaries separately from visible bank rows. Parse signed agreements and effective amendments as distinct versions.
- Preserve invoice line data when the printed total is obscured. Keep QF Plumbing's GL record available with no invented invoice. Keep invoice PDFs and photos as supplied.
- Populate `Invoice.hst_rate` with a source-linked `Claim[Decimal]` for a readable printed HST rate, including when the printed tax amount is obscured. Use percentage points, so 13% is `Decimal("13")`. Keep the tax amount in cents in `Invoice.hst`.
- Use the [separate-tax claim rules](CONTRACTS.md#separate-tax-evidence) for `Invoice.other_tax`. Record verified zero only when readable evidence supports it. Use an unverified unknown when the totals area cannot establish the charge or its amount.

**Check:** `uv run pytest tests/intake`. Verify the operating statement's visible pages are 1, 2, and 4 with 53 rows of 73 declared. Check the scanned payroll statement, the first-month payables, and Clearwater CDL-06120 with obscured printed totals. Parse a fixture labeled “Operating” with a different printed account number and verify it cannot be mapped to `1000`.
