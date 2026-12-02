# 03 Invoice and contract review

**Owned paths:** `src/caddie_interview/spend/` and `tests/spend/`. Implement `review(data, bank, carry) -> SpendResult` using [the shared contracts](CONTRACTS.md). Accept an empty bank result.

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Start with fixtures for Clearwater, missing invoice evidence, and prior payable allocation. Use `superpowers:verification-before-completion` to check the reported amounts and statuses against the case evidence.

- Keep printed, calculated, booked, and paid amounts as separate claims. Recalculate visible invoice lines and taxes where possible. Flag unexplained differences and obscured fields. Allocate payments when references support the invoice or payable match. Identify GL-only versus bank-confirmed payment evidence.
- When using `Invoice.hst_rate` to recalculate tax, read the verified claim's value and divide the percentage points by 100. Preserve its source references in the calculation. Keep the printed tax amount in `Invoice.hst` and preserve unknown printed amounts.
- Read `Invoice.other_tax` by [value and verification status](CONTRACTS.md#separate-tax-evidence). Preserve the claim in the register. When the separate tax amount is unknown, any partial gross estimate stays unverified. Use the reason for review text.
- Track opening and ending payables and payments against August bills. Exclude prior-month invoices from current invoiced spend. Keep QF Plumbing as a $1,275 booked expense with invoice pending and $1,440.75 payment. Exclude it from the current invoice count and invoiced spend.
- Select the applicable approved signed contract version for the billing period. Retain the baseline when a rate increase lacks required amendment evidence. Generate category inputs and source-linked contract comparisons. Keep unresolved items available for later evidence.

**Check:** `uv run pytest tests/spend`. Verify Clearwater's total stays obscured, with $2,884.87 booked, $2,384.87 paid, and $500 to investigate. Verify MedWaste +$25, PawPrint −$170, and Lakeshore rent $0 variance before HST. Test a prior payable and a run with no bank evidence.
