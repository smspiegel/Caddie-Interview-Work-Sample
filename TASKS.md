# Tasks

## Ready

- Validate the GL reporting period and parse opening balances by account.
- Check statement page numbers, item counts, and totals before reconciling an account.
- Match bank activity to GL cash entries and report exceptions on both sides.
- Ingest invoices, check contract terms, and prepare the vendor spend report.
- Add missing-evidence flags and support attaching later evidence to the existing item. Use QF Plumbing as the first example. See [REQ-01](REQUIREMENTS.md).
- Compare local OCR on the payroll scan and invoice photos. Check row alignment, amounts, run time, and bundle size.
- Define and verify contract carry-forward and report revision behavior across two months. See [REQ-06](REQUIREMENTS.md).
- Test each workflow independently, then test the handoffs through PDF and workbook export.
- Test workspace recovery from the last verified backup before packaging.
- Walk through the demo with the original September files, including missing and obscured evidence. Verify that corrections, attachments, and acknowledgments are recorded against the original items.

## In progress

## Blocked

- Finalize the September operating account reconciliation once page 3 or a complete replacement statement is available.

## Done

- Review both screen mockup passes and record what to keep, disclose on demand, or defer. See [mockup review](docs/MOCKUP-REVIEW.md).
- Test opening balance extraction against the September GL and verify both amounts against the bank statements.
- Compare September card settlements and branch deposits with the supplied operating statement and document the findings in [Architecture](docs/ARCHITECTURE.md).
- Scan the September packet for missing evidence. Found the missing QF Plumbing invoice, obscured totals on Clearwater invoice CDL-06120, and Brightline's absent Schedule A. Flag the MedWaste rate change for review because the packet contains no signed amendment.
- Cross-check Brightline's September rate and equipment description against its agreement, invoice, tracking workbook, and GL.

## Follow-up if needed

- Ask Dana for Brightline's Schedule A or any signed amendments if a charge or equipment change depends on them, or if the review expands to the full equipment inventory.
