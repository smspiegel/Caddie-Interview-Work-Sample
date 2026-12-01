# 02 Bank reconciliation

**Owned paths:** `src/caddie_interview/bank/` and `tests/bank/`. Implement `reconcile(data, prior_items) -> BankResult` with [the shared records](CONTRACTS.md). Treat the extracted data as read-only.

**Skills:** Follow the [shared implementation skills](CONTRACTS.md#implementation-skills). Start with the split-deposit, ambiguous-match, and missing-page tests. Use `superpowers:systematic-debugging` if statement totals and visible lines disagree unexpectedly.

- Check statement dates, observed versus declared pages and counts, and balance arithmetic by account. Retain both statement and book balances.
- Match visible lines to GL cash rows using amount and independent evidence such as a reference, payer, or other supported identifier. Accept an evidenced one-to-many match and leave ambiguous candidates for review. A GL row may be consumed by only one confirmed match.
- Distinguish ordinary unmatched rows from claims that cannot be verified within the missing statement coverage. Compute unseen totals for corroboration and keep those aggregate claims separate from individual clearance.
- Return usable results for one account if the other is missing or incomplete. Expose confirmed payment evidence to Spend and return an empty evidence collection when necessary.

**Check:** `uv run pytest tests/bank`. Verify Pawsure's September 4 split of $2,100 and $2,080, coverage of 53 of 73 operating transactions, and aggregate unseen deposits of $53,067.94 and withdrawals of $50,677.29. Cover an ambiguous equal-amount match and absent bank evidence.
