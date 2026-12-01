# Month-end close screen prompts

For every mockup, paste **Visible accessibility**, **Shared layout**, and one numbered screen prompt into ChatGPT. Repeat both shared sections even when generating another screen in the same chat. Use the same visual reference to keep the shell consistent.

## Visible accessibility

Show one example of keyboard focus as a clearly visible outline. Use readable, high-contrast text for labels, instructions, and table values. Pair each status color or icon with a word such as Incomplete or Needs review. Give inputs persistent labels and put error text next to the affected row or field. Make buttons large enough to select comfortably. Where file drop is offered, include a labeled file picker. Render these cues on this screen.

## Shared layout

Design a 1440 × 900 desktop application for Dana, a clinic controller closing the month. Use an off-white canvas, dark navy text, a restrained blue accent, thin dividers, generous row spacing, and a legible sans-serif with tabular numerals. Use clear text and light borders for most controls and one filled primary action. Use a single task heading and show detail only when relevant. Keep wide accounting tables readable and right-align amounts.

Use the same left navigation on every period screen: Documents, Bank, Invoices, Contracts, Review & export. In the header show `Lakeshore › September 2026 › [current section]`. Show the selected step and its status with text, such as Needs attention or Incomplete. Completed steps stay available. If a later action depends on something missing, explain the dependency next to that action. Keep workspace and backup controls under a separate Workspace menu.

Use progressive disclosure. Keep the current decision, its evidence, and its next action visible. Put source snapshots, history, and secondary actions behind labeled controls that open on request. Keep preferences and backup management in Workspace settings. Show each issue once per screen near the action that addresses it. Convey save or import progress in persistent text near the work. At narrower widths, stack the detail pane below the selected record. Use a still frame with no decorative graphics, charts, or animation.

## 1. Open or resume a month

Show a quiet start screen with a single list of recent periods. The September 2026 Lakeshore row says In progress and shows when it was last saved. Give it a prominent Resume September button. A New month action opens two labeled fields, Clinic and Closing month. Include an Open workspace link. Remember the last opened workspace and section. Use Create month to commit a new period.

## 2. Documents and intake

Show a checklist with rows for General ledger, Operating statement, Payroll statement, Vendor invoices, and Contracts. Each row shows the file name or count and intake status. Display `Operating statement · Page 3 missing` and `53 of 73 transactions visible` inline with Replace statement. Put carry-forward contracts and opening payables under a collapsed Prior month section. Show document type or account assignment controls when Dana needs to confirm them. Use Run checks as the primary action. Save each successful import immediately and show its status. Keep an inline retry action for failed files.

## 3. Bank reconciliation

Show Operating and Payroll as account tabs. Show 53 of 73 statement transactions available and flag affected claims as unverified. Keep the missing-page notice immediately above the operating table. Show statement and GL opening and closing balances with any unexplained difference. Below, use rows for Date, Bank description, Amount, GL reference, and Status. Select a row to show the bank line and candidate GL postings beside each other. Use Pawsure's $4,180 deposit and its $2,100 and $2,080 GL entries as the split-match example. Dana can select postings, enter a reason, and click Confirm match. Source amounts remain read-only. Draft notes autosave and confirmed matches save with the decision. Provide Add corrected statement next to the page warning.

## 4. Invoice review

Show a searchable register with Vendor, Invoice, Invoice date, Total, Payment, and Evidence. Select Clearwater CDL-06120 to open a split view. Show the invoice image on the left with a zoom control and an accessible extracted text view. Show extracted fields, the calculated line total, and the GL amount on the right with explicit labels. Highlight `Printed totals covered` in text. Dana can propose a correction, attach a clearer copy, or leave the item open with a reason. Show the missing QF Plumbing invoice elsewhere in the same queue with an Attach invoice action. Notes and unsubmitted corrections autosave as drafts. Apply correction and Record review are explicit actions.

## 5. Contracts and rate changes

Show a short vendor table with Current approved rate, Proposed rate, Effective date, and Review status. Select MedWaste to open a detail panel showing `$385 approved` and `$410 proposed`, with links to the agreement and Dana's email. Show `Signed amendment missing`. Dana can attach evidence, enter a proposed rate and effective date, and record a review reason. Keep older versions in a collapsed History section that shows effective dates and which report used them. Autosave proposed fields as drafts. Use an explicit Record decision action and preserve the approved baseline while the change is pending.

## 6. Review and export

Show the one-page vendor spend report preview beside a short checklist covering Bank, Invoices, Contracts, and Source references. Open items link directly to their records. Show the operating statement gap as `53 of 73 transactions available` and disclose which figures rely on unverified claims. Offer Save draft files while review is underway. Present a native folder chooser for the vendor spend PDF and the close workbook, plus an optional evidence ZIP. Show the report revision beside its saved files. Use a Finalize with evidence exceptions action that asks the reviewer to acknowledge the listed gaps. Show the finalized revision and its evidence coverage together. Keep open claims available for follow-up.

## 7. Backup and restore

Design a quiet Workspace settings screen. Show the current workspace location, backup location, last verified backup time, and plain-language status. Provide Change backup location, Back up now, and Restore from backup. Show a second frame for a damaged workspace. Explain that the selected backup will open as a new workspace, display the backup timestamp, and state that later work may need to be re-entered. Make Restore as new workspace the primary confirmation. Keep the damaged file available and show the reason inline if verification fails.

## Save and accessibility checks

- Show `Saving`, `Saved locally`, and `Could not save · Retry` in the same place. Announce meaningful changes to assistive technology. Keep failed inputs visible and distinguish every draft from a committed decision.
- Keep primary actions in a consistent location. Restore focus after closing a detail panel or dialog, and place focus on the heading when changing sections. Use table headers and named row actions. Make report and record status readable without color.
- Use [WCAG 2.2 AA](https://www.w3.org/WAI/WCAG22/quickref/) as a design target. Test focus, keyboard-only operation, screen-reader labels and status, contrast, text scaling, and error recovery on the chosen desktop toolkit. Assess the exported PDF and XLSX separately for selectable text, reading order, labels, and meaningful table headers.

## Demo review

Start from the original September files with their missing and obscured evidence. Preserve the source files. Record a correction, evidence attachment, or acknowledgment as a separate action on the affected item. Keep the exception visible until its status changes.

For each mockup, check what Dana needs to see immediately, what duplicates another element, what competes with the main action, and what belongs behind an expandable control or in Workspace settings. Check whether the location, next action, and status are clear at a glance.
