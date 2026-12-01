# 05 Close workbook and vendor spend PDF

**Owned paths:** `src/caddie_interview/exports/` and `tests/exports/`. Implement `export(snapshot, destination) -> ExportPaths` using [the shared contracts](CONTRACTS.md). Both files render the supplied revision.

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Use `pdf:pdf` and `spreadsheets:Spreadsheets` to inspect the generated fixtures. The application exporters use ReportLab and openpyxl as specified by Integration.

- Generate one completed XLSX with **Contract vendors**, **Invoice log**, **Open payables**, **Bank rec**, **Vendor spend report**, and **Exceptions and evidence**. Preserve Dana's column meanings. Keep one row per visible bank line and put unsupported GL clearance claims in the exceptions detail.
- Render Marcus's one-page PDF from the same Vendor spend report figures. Show the five contract vendors, other spend by category, and exceptions. Use amounts before HST except the paid column, show payment verification gaps where relevant, and trace each figure to its sources. Keep an evidence index in the workbook.
- Display the exact revision and status in both files. Show **Finalized with evidence exceptions** for an acknowledged finalized snapshot. Preserve the original tracking workbook. Avoid creating a competing tracker or calculating new totals within a renderer.

**Check:** `uv run pytest tests/exports`. Reopen the XLSX and check tabs, numeric amounts, and evidence references. Check that the PDF has one page and both files point to the same revision. Include a fixture with a missing statement page and an obscured invoice.
