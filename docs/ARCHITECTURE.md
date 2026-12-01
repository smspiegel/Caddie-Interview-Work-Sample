# Month-end workflow

| Workflow | Inputs | Output |
| --- | --- | --- |
| GL validation | Monthly GL export, prior finalized book balances when available | Book opening balances and posted cash entries by account, with input issues flagged |
| Bank reconciliation | Bank statements, GL cash entries, prior reconciliation when needed | Matches, exceptions, and an account-level reconciliation status |
| Invoice and contract review | Invoices, GL, prior open payables, vendor contracts and amendments | Invoice log, payment links, and contract variances |
| Vendor spend report | Reviewed invoice and contract data, bank payment matches, report template | One-page report with source references and exceptions |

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
