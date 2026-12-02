"""Read-only comparison of one invoice's extracted items and linked ledger postings."""

from sqlite3 import Error as SQLiteError

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QStyle, QVBoxLayout, QWidget

from .ui_kit import GAP, SPACE, button, dialog_layout, heading, label, scrolled, status, status_label, table


class InvoiceEvidence(QDialog):
    def __init__(self, coordinator, snapshot, row, parent=None):
        super().__init__(parent)
        from .review import money

        self.workspace = coordinator.workspace
        self.paths = {ref.source_id: ref.locator for ref in snapshot.intake_refs}
        self.feedback = status_label()
        outer = dialog_layout(self, row.vendor, f"Invoice {row.invoice_number}" if row.invoice_number else "")
        self.setWindowTitle("Invoice and ledger")
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, SPACE, 0)
        layout.setSpacing(SPACE)
        outer.addWidget(scrolled(content), 1)

        original = next((item for item in snapshot.invoices or () if item.id == row.invoice_id), None)
        if original and original.lines:
            items = [(line.description,
                      format(line.quantity, "f") if line.quantity is not None else "Unavailable",
                      f"${line.unit_price:,f}" if line.unit_price is not None else "Unavailable",
                      money(line.amount_cents)) for line in original.lines]
            self.add_sources(layout, "invoiceEvidenceLines", "Extracted invoice items",
                             ("Item", "Qty", "Unit price", "Amount"), items,
                             (1, 2, 3), [line.source for line in original.lines], "Open invoice source")
        else:
            layout.addWidget(heading("Extracted invoice items"))
            if row.invoice_id is None:
                explanation = "The close has no source invoice for this record."
            elif snapshot.invoices is None:
                explanation = "This saved revision has no extracted items. Run checks to capture them in a new draft."
            else:
                explanation = "No legible invoice items were extracted."
            layout.addWidget(label(explanation, muted=True))

        layout.addSpacing(SPACE)
        linked_ids = set(row.gl_row_ids)
        postings = [line for line in snapshot.reconciliation.gl_lines if line.id in linked_ids]
        if postings:
            explanation = ("Ledger postings apply to the invoice as a whole." if row.invoice_id else
                           "These postings cover the booked purchase.")
            entries = [(f"{line.account_code} {line.account_name}", line.posting_date.isoformat(), line.journal_id,
                        money(line.debit_cents), money(line.credit_cents)) for line in postings]
            self.add_sources(layout, "invoiceEvidenceLedger", "Linked ledger postings",
                             ("Account", "Date", "Journal", "Debit", "Credit"), entries,
                             (3, 4), [line.source for line in postings], "Open ledger source", explanation)
        else:
            layout.addWidget(heading("Linked ledger postings"))
            layout.addWidget(label("The close has no ledger postings linked to this record.", muted=True))

        layout.addStretch()
        outer.addWidget(self.feedback)
        outer.addWidget(button("Close", self.accept), alignment=Qt.AlignmentFlag.AlignRight)
        self.resize(min(940, self.screen().availableGeometry().width() - 2 * GAP),
                    min(680, self.screen().availableGeometry().height() - 80))

    def add_sources(self, layout, name, title, headers, rows, amounts, refs, action, explanation=""):
        grid = table(title, headers, rows, amounts)
        grid.setObjectName(name)
        grid.setCurrentCell(0, 0)
        for i, ref in enumerate(refs):
            for column in range(grid.columnCount()):
                grid.item(i, column).setToolTip(ref.locator)
        controls = QHBoxLayout()
        controls.setSpacing(SPACE)
        controls.addWidget(heading(title), 1)
        preview = button(action, lambda: self.open_evidence(refs[grid.currentRow()]), icon_name="file-search")
        preview.setToolTip(refs[0].locator)
        controls.addWidget(preview)

        def select_source(index, *_):
            preview.setEnabled(index >= 0)
            preview.setToolTip(refs[index].locator if index >= 0 else "")

        grid.currentCellChanged.connect(select_source)
        grid.cellActivated.connect(lambda *_: preview.click())
        layout.addLayout(controls)
        if explanation:
            layout.addWidget(label(explanation, muted=True))
        layout.addWidget(grid)

        def fit_rows():
            height = grid.horizontalHeader().sizeHint().height()
            height += sum(grid.rowHeight(index) for index in range(min(6, grid.rowCount())))
            if grid.horizontalScrollBar().maximum():
                height += grid.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
            grid.setFixedHeight(height + 2)

        fit = QTimer(grid, singleShot=True)
        fit.timeout.connect(fit_rows)
        grid.horizontalHeader().geometriesChanged.connect(lambda: fit.start())
        grid.verticalHeader().sectionResized.connect(lambda *_: fit.start())
        grid.horizontalScrollBar().rangeChanged.connect(lambda *_: fit.start())
        grid.verticalScrollBar().rangeChanged.connect(lambda *_: fit.start())
        fit.start()

    def open_evidence(self, ref):
        from .review import evidence_bytes, show_evidence_dialog

        path = self.paths.get(ref.source_id, "Stored evidence")
        try:
            show_evidence_dialog(self, evidence_bytes(self.workspace, ref), ref, path)
            status(self.feedback, "")
        except (OSError, ValueError, SQLiteError) as error:
            status(self.feedback, str(error), "error")


def show_invoice_evidence(parent, coordinator, snapshot, register_row):
    dialog = InvoiceEvidence(coordinator, snapshot, register_row, parent)
    dialog.exec()
    dialog.deleteLater()
