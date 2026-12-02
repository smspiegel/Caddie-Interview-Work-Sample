"""Present saved evidence and collect explicit review actions."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum
from pathlib import Path
from sqlite3 import Error as SQLiteError
from typing import Callable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QCheckBox,
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..contracts import DRAFT, Claim, Decision, ExceptionItem, SourceRef, Statement
from .ui_kit import (
    GAP, INSET, SPACE, TIGHT, Details, Disclosure, FileLabel, SourcePicker, badge, button, chip, confirm,
    dialog_layout, file_icon, heading, label, rule, scrolled, set_cell_badge, status, status_label, table,
)
from .workbook import workbook_evidence


DEMO_REVIEWER = "Dana"

INVOICE_SOURCE_GAPS = {
    "invoice-pending", "invoice-total-obscured", "invoice-unreadable", "invoice-unidentified", "ocr-unreliable",
}
PAYMENT_ISSUES = {"payment-vs-booked", "batch-unsupported"}
STATEMENT_INCOMPLETE = "statement_incomplete"
STATEMENT_INCOMPLETE_TITLE = "Bank statement incomplete"
STATEMENT_SOURCE_GAPS = {STATEMENT_INCOMPLETE, "statement-unreadable", "invalid_period", "period_mismatch"}
INVOICE_NOTICES = {
    "invoice-total-obscured": "Printed invoice totals are obscured.",
    "invoice-pending": "The invoice is missing.",
    "ocr-unreliable": "Invoice amounts could not be read reliably.",
}


def money(cents):
    if cents is None:
        return "Unavailable"
    dollars, remainder = divmod(abs(cents), 100)
    sign = "−" if cents < 0 else ""
    return f"{sign}${dollars:,}.{remainder:02}"


def claim_cells(claim):
    if claim is None or claim.value is None:
        return "Unavailable", "Unavailable"
    return money(claim.value), claim.status.capitalize()


def acknowledged_ids(snapshot):
    return {decision.subject_id for decision in snapshot.decisions if decision.action == "acknowledge"}


def review_counts(snapshot):
    ids = acknowledged_ids(snapshot)
    acknowledged = sum(issue.id in ids for issue in snapshot.exceptions)
    return len(snapshot.exceptions) - acknowledged, acknowledged


def finding_text(snapshot, issue):
    if issue.code == STATEMENT_INCOMPLETE:
        return STATEMENT_INCOMPLETE_TITLE
    for statement in snapshot.reconciliation.statements:
        for line in statement.rows:
            if line.id == issue.subject_id and issue.code == "unmatched_bank_line":
                return f"{line.date:%b} {line.date.day} {line.description.lower()} has no matching ledger entry."
    for line in snapshot.reconciliation.gl_lines:
        if line.id == issue.subject_id and issue.code in {"unmatched_gl_row", "unverifiable_coverage"}:
            subject = line.counterparty or line.account_name
            ending = "has no matching bank transaction" if issue.code == "unmatched_gl_row" else "cannot be verified from the supplied statement"
            return f"{line.posting_date:%b} {line.posting_date.day} {subject} {ending}."
    return INVOICE_NOTICES.get(issue.code, issue.message)


def coverage_text(coverage, statement):
    if coverage is None and statement is None:
        return "Transaction count unavailable", "Page count unavailable"
    observed = coverage.observed_row_count if coverage else len(statement.rows)
    declared = coverage.declared_row_count if coverage else statement.declared_transaction_count
    transactions = f"{observed} of {declared} transactions visible" if declared is not None else (
        f"{observed} transactions visible. Total count unavailable."
    )
    missing = coverage.missing_pages if coverage else ()
    if not coverage and statement.declared_page_count is not None:
        missing = sorted(set(range(1, statement.declared_page_count + 1)) - set(statement.observed_pages))
    if missing:
        noun = "page" if len(missing) == 1 else "pages"
        pages = f"Missing {noun} {', '.join(map(str, missing))}"
    elif statement and statement.declared_page_count is not None:
        pages = f"{len(statement.observed_pages)} of {statement.declared_page_count} pages visible"
    else:
        pages = "Page count unavailable"
    return transactions, pages


@dataclass(frozen=True)
class Record:
    key: str
    title: str
    refs: tuple[SourceRef, ...]
    detail: str = ""
    attachment: str = ""
    facts: tuple[tuple[str, Claim[int] | None], ...] = ()
    issues: tuple[str, ...] = ()
    review_action: str = ""
    attachment_target: str | None = None
    findings: tuple[ExceptionItem, ...] = ()
    details: str = ""
    statement: Statement | None = None


class ReviewSection(IntEnum):
    BANK = 0
    INVOICES = 1
    CONTRACTS = 2
    FINDINGS = 3


def review_tabs(snapshot, coordinator, inspect, attach):
    tabs = QTabWidget()
    invoice_names = {
        row.id: f"{row.vendor} · {row.invoice_number}" if row.invoice_number else row.vendor
        for row in snapshot.register
    }
    invoice_rows = {key: row for row in snapshot.register for key in (row.id, row.invoice_id)
                    if key is not None}
    can_attach = callable(getattr(coordinator, "attach_evidence", None))
    contract_names = {key: v.vendor for v in snapshot.contracts for key in (v.agreement_id, v.version_id)}
    statements = {s.account_code: s for s in snapshot.reconciliation.statements}
    coverages = {c.account_code: c for c in snapshot.reconciliation.coverage}
    statement_accounts = {s.source.source_id: s.account_code for s in snapshot.reconciliation.statements}
    account_codes = {c.account_code for c in snapshot.reconciliation.coverage}
    known_subjects = invoice_names.keys() | contract_names.keys() | statement_accounts.keys() | account_codes
    acknowledged = acknowledged_ids(snapshot)
    issues = sorted(snapshot.exceptions, key=lambda issue: (issue.id in acknowledged,
                                                             issue.subject_id not in known_subjects))

    def add(name, columns, rows, records, amounts=(), *, empty=None, inline=True):
        if inline:
            ordered = sorted(zip(rows, records, strict=True), key=lambda pair: not pair[1].issues)
            rows = [row for row, record in ordered]
            records = [record for row, record in ordered]
        tabs.addTab(RecordList(name, columns, rows, records, coordinator, snapshot, inspect, amounts,
                               empty=empty, inline=inline, attach=attach), name)

    def related(*keys):
        return tuple(issue for issue in issues if issue.subject_id in keys)

    def exception_record(issue):
        row = invoice_rows.get(issue.subject_id)
        name = invoice_names[row.id] if row else contract_names.get(issue.subject_id)
        attachment = ""
        if can_attach:
            if issue.code in INVOICE_SOURCE_GAPS and (row or issue.code in {"invoice-unidentified", "invoice-unreadable"}):
                attachment = "Attach invoice…"
            elif issue.subject_id in contract_names or issue.code == "contract-unreadable":
                attachment = "Attach contract evidence…"
            elif issue.code in STATEMENT_SOURCE_GAPS and issue.subject_id in account_codes | statement_accounts.keys():
                attachment = "Attach complete statement…"
        friendly_title = {STATEMENT_INCOMPLETE, "unmatched_bank_line", "unmatched_gl_row", "unverifiable_coverage"}
        title = finding_text(snapshot, issue) if issue.code in friendly_title else issue.message
        details = ""
        if issue.code == STATEMENT_INCOMPLETE:
            code = statement_accounts.get(issue.subject_id, issue.subject_id)
            counts, pages = coverage_text(coverages.get(code), statements.get(code))
            details = f"{pages}\n{counts}"
        return Record(issue.id, f"{name}\n{title}" if name else title, issue.refs,
                      attachment=attachment, attachment_target=row.id if row and row.id != issue.subject_id else None,
                      findings=(issue,), details=details)

    rows, records = [], []
    for code in dict.fromkeys((*coverages, *statements)):
        coverage, statement = coverages.get(code), statements.get(code)
        counts, pages = coverage_text(coverage, statement)
        facts = (("Opening balance", statement.opening_balance), ("Closing balance", statement.closing_balance)
                 ) if statement else ()
        account_issues = related(code, statement.source.source_id if statement else None)
        incomplete = pages.startswith("Missing") or bool(
            coverage and coverage.declared_row_count is not None
            and coverage.observed_row_count < coverage.declared_row_count
        )
        gaps = tuple(finding_text(snapshot, issue) for issue in account_issues)
        if incomplete and STATEMENT_INCOMPLETE_TITLE not in gaps:
            gaps = (STATEMENT_INCOMPLETE_TITLE, *gaps)
        rows.append((code, "Acknowledged" if account_issues and all(i.id in acknowledged for i in account_issues)
                     else "Needs review" if gaps else "On file"))
        can_replace = can_attach and (incomplete or any(i.code in STATEMENT_SOURCE_GAPS for i in account_issues))
        records.append(Record(code, f"Bank account {code}", (statement.source,) if statement else (),
                              attachment="Attach complete statement…" if can_replace else "",
                              facts=facts, issues=gaps, review_action="Review reconciliation…" if gaps and not can_replace else "",
                              findings=account_issues, details=f"{pages}\n{counts}", statement=statement))
    add("Bank", ("Account", "Review status"), rows, records,
        empty="No bank statement coverage is available for this revision.")

    rows, records = [], []
    for row in snapshot.register:
        title = invoice_names[row.id]
        invoice_issues = related(row.id, row.invoice_id)
        source_gaps = tuple(issue for issue in invoice_issues if issue.code in INVOICE_SOURCE_GAPS)
        gaps = tuple(INVOICE_NOTICES.get(issue.code, issue.message)
                     for issue in (*source_gaps, *(i for i in invoice_issues if i not in source_gaps)))
        review_action = ""
        if invoice_issues and not source_gaps:
            review_action = "Review payment…" if any(i.code in PAYMENT_ISSUES for i in invoice_issues) else "Review discrepancy…"
        rows.append((title, "Acknowledged" if invoice_issues and all(i.id in acknowledged for i in invoice_issues)
                     else "Needs review" if gaps else claim_cells(row.printed_gross)[1]))
        facts = (
            ("Printed total", row.printed_gross), ("Printed subtotal", row.printed_subtotal),
            ("Calculated subtotal", row.calculated_subtotal),
            *((("Calculated gross", row.calculated_gross),) if row.calculated_gross is not None else ()),
            ("Booked GL subtotal", row.booked_subtotal),
            ("Booked GL total", row.booked_gross), ("Paid", row.paid),
        )
        refs = row.refs + tuple(ref for _, claim in facts if claim for ref in claim.refs)
        records.append(Record(row.id, title, refs, attachment="Attach invoice…" if can_attach and source_gaps else "",
                              facts=facts, issues=gaps, review_action=review_action, findings=invoice_issues))
    add("Invoices", ("Vendor and invoice", "Review status"), rows, records,
        empty="No invoice records were reported for this revision.")

    versions = {v.version_id: v for v in snapshot.contracts}
    rows, records = [], []
    for comparison in snapshot.contract_comparisons:
        version = versions.get(comparison.version_id)
        keys = (comparison.version_id, version.agreement_id if version else None)
        contract_issues = related(*keys)
        gaps = tuple(issue.message for issue in contract_issues)
        rows.append((comparison.vendor, money(comparison.rate_cents),
                     "Acknowledged" if contract_issues and all(i.id in acknowledged for i in contract_issues)
                     else "Needs review" if gaps else claim_cells(comparison.variance)[1]))
        detail = f"Approved rate before HST  {money(comparison.rate_cents)}"
        if version:
            detail += f"\nEffective {version.effective_date:%Y-%m-%d}"
        facts = (
            ("Invoiced subtotal", comparison.invoiced_subtotal),
            ("Variance before HST", comparison.variance),
        )
        refs = comparison.refs + tuple(v.source for v in versions.values()
                                       if version and v.agreement_id == version.agreement_id)
        records.append(Record(comparison.version_id, comparison.vendor, refs, detail,
                              "Attach contract evidence…" if can_attach and gaps else "", facts, gaps,
                              findings=contract_issues))
    add("Contracts", ("Vendor", "Approved rate", "Review status"), rows, records, (1,),
        empty="No contract comparisons were reported for this revision.")
    exception_records = [exception_record(issue) for issue in issues]
    add("Exceptions", ("Exception", "Review status"),
        [(r.title, "Acknowledged" if i.id in acknowledged else "Outstanding")
         for i, r in zip(issues, exception_records, strict=True)],
        exception_records, empty="No evidence exceptions. Continue to export.", inline=False)

    tabs.setTabText(ReviewSection.FINDINGS, "Findings")
    tabs.tabBar().hide()
    return tabs


def evidence_order(snapshot, refs):
    paths = {ref.source_id: ref.locator for ref in snapshot.intake_refs}
    image_types = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
    ordered = sorted(dict.fromkeys(refs), key=lambda ref: (
        Path(paths.get(ref.source_id, "")).suffix.lower() not in image_types,
        Path(paths.get(ref.source_id, "")).suffix.lower() != ".pdf",
    ))
    return paths, tuple(ordered)


def evidence_title(path, locator):
    name = Path(path).name
    return name if locator in {path, name} else f"{name} · {locator}"


class RecordList(QWidget):
    inspector_changed = Signal()

    def __init__(self, name, columns, rows, records, coordinator, snapshot, inspect, amounts=(), *,
                 empty=None, inline=True, attach=None):
        super().__init__()
        self.records, self.inspect = records, inspect
        self.snapshot, self.coordinator = snapshot, coordinator
        self.inline, self.attach = inline, attach
        self.selected = -1
        self.compact_record = False
        self.split = QHBoxLayout(self)
        self.split.setContentsMargins(0, SPACE, 0, 0)
        self.split.setSpacing(GAP)
        self.list_view = QWidget()
        if name == "Contracts":
            self.list_view.setMinimumWidth(382)
        listing = QVBoxLayout(self.list_view)
        listing.setContentsMargins(0, 0, 0, 0)
        listing.setSpacing(SPACE)
        self.split.addWidget(self.list_view, 3)
        self.inspector = None
        if not rows:
            listing.addWidget(label(empty or f"No {name.lower()} to review.", muted=True))
            listing.addStretch()
            return

        self.grid = table(name, columns, rows, amounts, fit=True)
        self.grid.setMinimumWidth(210)
        if name == "Bank":
            self.grid.setMinimumHeight(min(160, self.grid.maximumHeight()))
        self.attention = tuple(bool(record.issues) or row[-1] == "Outstanding"
                               for row, record in zip(rows, records, strict=True))
        for index, row in enumerate(rows):
            if self.attention[index]:
                set_cell_badge(self.grid.item(index, len(row) - 1), "warning")
            elif row[-1] == "Acknowledged":
                set_cell_badge(self.grid.item(index, len(row) - 1), "")
        self.opener = button("Open selected record", self.open_current)
        self.opener.setObjectName("openRecord")
        self.opener.setEnabled(False)
        self.grid.itemSelectionChanged.connect(self.selection_changed)
        self.grid.cellActivated.connect(lambda *_: self.open_current())
        if inline or name == "Exceptions":
            self.search = QLineEdit()
            self.search.setPlaceholderText(f"Search {name.lower()}")
            self.search.setAccessibleName(f"Search {name.lower()}")
            self.search.setClearButtonEnabled(True)
            heading_row = QHBoxLayout()
            heading_row.setSpacing(SPACE)
            heading_row.addWidget(heading({"Bank": "Accounts", "Invoices": "Invoice register",
                                           "Exceptions": "Evidence exceptions",
                                           "Contracts": "Rate register"}.get(name, name)))
            heading_row.addStretch()
            self.flagged = chip("Needs review")
            heading_row.addWidget(self.flagged)
            listing.addLayout(heading_row)
            self.filter_note = label(muted=True)
            self.filter_note.hide()
            listing.addWidget(self.search)
            listing.addWidget(self.filter_note)
            self.search.textChanged.connect(self.filter_rows)
            self.flagged.toggled.connect(self.filter_rows)
        listing.addWidget(self.grid, 1)
        listing.addWidget(self.opener, alignment=Qt.AlignmentFlag.AlignRight)
        listing.addStretch()
        self.refresh_inspector()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "grid"):
            self.refresh_inspector()

    def selection_changed(self):
        self.selected = self.grid.currentRow() if self.grid.selectedItems() else -1
        self.opener.setEnabled(self.selected >= 0)
        self.refresh_inspector()

    def open_current(self):
        if self.selected < 0:
            return
        if self.inline and not self.wide():
            self.compact_record = True
            self.refresh_inspector()
            back = self.inspector.back
            QTimer.singleShot(0, back, back.setFocus)
        else:
            self.review_current()

    def review_current(self):
        if self.selected >= 0:
            self.inspect(self.records[self.selected])

    def back_to_records(self):
        self.compact_record = False
        self.refresh_inspector()
        QTimer.singleShot(0, self.grid, self.grid.setFocus)

    def skip_current(self):
        if self.compact_record:
            self.back_to_records()
        else:
            self.grid.clearSelection()
            self.grid.setFocus()

    def has_primary_action(self):
        if self.inspector is None or self.selected < 0:
            return False
        record = self.records[self.selected]
        return bool(record.attachment or record.review_action)

    def selection_key(self):
        return self.records[self.selected].key if self.selected >= 0 else None

    def select_record(self, key, *, reveal=False):
        if key is not None:
            for index, record in enumerate(self.records):
                if record.key == key:
                    self.grid.setCurrentCell(index, 0)
                    if reveal and self.inline and not self.wide():
                        self.open_current()
                    return

    def filter_rows(self, *_):
        query = self.search.text().strip().casefold()
        found = 0
        for index, record in enumerate(self.records):
            matches = query in record.title.casefold() and (not self.flagged.isChecked() or self.attention[index])
            self.grid.setRowHidden(index, not matches)
            found += matches
        if self.selected >= 0 and self.grid.isRowHidden(self.selected):
            self.grid.clearSelection()
        self.filter_note.setText("No records match. Clear the search or filter to see more.")
        self.filter_note.setVisible(not found)
        self.grid.setVisible(bool(found))
        self.grid.fit_rows()

    def wide(self):
        return self.inline and self.width() >= max(895, self.fontMetrics().horizontalAdvance("M") * 67)

    def refresh_inspector(self):
        wide = self.wide()
        if wide:
            self.compact_record = False
        detail = self.compact_record and self.selected >= 0
        target = (self.selected, detail) if wide or detail else None
        self.list_view.setVisible(not detail)
        self.opener.setVisible(not wide and not detail)
        if self.inspector is not None and self.inspector_key == target:
            return
        if self.inspector is not None:
            self.split.removeWidget(self.inspector)
            self.inspector.hide()
            self.inspector.deleteLater()
            self.inspector = None
        if target is not None:
            if self.selected < 0:
                self.inspector = QWidget(self)
                box = QVBoxLayout(self.inspector)
                box.setContentsMargins(INSET, GAP, INSET, GAP)
                box.addWidget(heading("Record details"))
                box.addWidget(label("Select a row to see its amounts and supporting evidence.", muted=True))
                box.addStretch()
            else:
                record = self.records[self.selected]
                self.inspector = RecordInspector(self.coordinator, self.snapshot, record,
                                                 self.review_current, self.attach,
                                                 back=self.back_to_records if detail else None,
                                                 skip=self.skip_current, parent=self)
            self.inspector_key = target
            self.split.addWidget(self.inspector, 7)
        self.inspector_changed.emit()


class EvidenceImage(QLabel):
    def __init__(self):
        super().__init__(objectName="sourcePreview")
        self.original = QPixmap()
        self.setAccessibleName("Source preview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(160)

    def show_image(self, pixmap):
        self.original = pixmap
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        if not self.original.isNull():
            self.setPixmap(self.original.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))


def pdf_document(parent, content):
    document = QPdfDocument(parent)
    data = QBuffer(document)
    data.setData(QByteArray(content))
    data.open(QIODevice.OpenModeFlag.ReadOnly)
    document.load(data)
    if document.status() != QPdfDocument.Status.Ready:
        raise ValueError("The stored PDF could not be opened.")
    return document


def evidence_bytes(workspace, ref):
    content = workspace.source_bytes(ref.source_id)
    if content is None:
        raise ValueError("The source file is unavailable in this workspace.")
    return content


def amounts_panel(values, *, titled=True):
    facts_pane = QWidget(objectName="amountsPanel")
    facts_pane.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    facts_pane.setMaximumWidth(max(420, facts_pane.fontMetrics().horizontalAdvance("M") * 29))
    facts = QVBoxLayout(facts_pane)
    facts.setContentsMargins(0, 0, 0, 0)
    facts.setSpacing(SPACE)
    if titled:
        facts.addWidget(heading("Amounts and verification"))
    rows = QGridLayout()
    rows.setHorizontalSpacing(SPACE)
    rows.setVerticalSpacing(SPACE)
    rows.setColumnStretch(0, 1)
    index = 0
    for name, claim in values:
        value, verification = claim_cells(claim)
        if claim is not None and claim.value is None:
            verification = claim.status.capitalize()
        caption = label(name)
        amount = label(value)
        amount.setWordWrap(False)
        amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        rows.addWidget(caption, index, 0)
        rows.addWidget(amount, index, 1)
        if verification != value:
            state = badge(verification, "" if verification == "Verified" else "warning")
            state.setAccessibleName(f"{name} evidence status")
            rows.addWidget(state, index, 2, alignment=Qt.AlignmentFlag.AlignLeft)
        index += 1
        if claim is not None and claim.reason:
            caption.setToolTip(claim.reason)
            if claim.value is None:
                rows.addWidget(label(claim.reason, muted=True), index, 0, 1, 3)
                index += 1
    facts.addLayout(rows)
    return facts_pane


class RecordInspector(QWidget):
    def __init__(self, coordinator, snapshot, record, review: Callable, attach, *, back=None, skip=None, parent=None):
        super().__init__(parent)
        self.coordinator = coordinator
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE)
        self.compact_record = back is not None
        self.has_facts = bool(record.facts)
        self.has_document = bool(record.refs)
        self.source_available = False
        self.source_button = None
        header = QWidget(objectName="inspectorBody")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(GAP, GAP, GAP, GAP)
        header_layout.setSpacing(SPACE)
        title_row = QHBoxLayout()
        title_row.setSpacing(SPACE)
        title_row.addWidget(heading(record.title), 1)
        if back:
            self.back = button("Back to records", back, icon_name="arrow-left")
            title_row.addWidget(self.back, alignment=Qt.AlignmentFlag.AlignTop)
        header_layout.addLayout(title_row)
        layout.addWidget(header)
        first_issue = next(iter(record.issues), "")
        coverage_without_finding = first_issue == STATEMENT_INCOMPLETE_TITLE and not any(
            item.code == STATEMENT_INCOMPLETE for item in record.findings
        )
        if coverage_without_finding or not record.findings:
            notice = status_label()
            status(notice, first_issue or "No exceptions for this record", "warning" if first_issue else "")
            header_layout.addWidget(notice)
        self.context = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.context.setSpacing(SPACE)
        self.record_action = None
        if record.attachment and attach:
            self.record_action = button(record.attachment, lambda: attach(record), primary=True, role="yellow",
                                        icon_name="paperclip")
        elif record.review_action:
            self.record_action = button(record.review_action, review, primary=True)
        self.context.addStretch()
        if self.record_action and (record.statement or not record.findings):
            self.context.addWidget(self.record_action, alignment=Qt.AlignmentFlag.AlignRight)
        if (record.issues or record.findings) and skip:
            self.context.addWidget(button("Skip for now", skip), alignment=Qt.AlignmentFlag.AlignRight)
        acknowledged = acknowledged_ids(snapshot)
        if record.detail:
            header_layout.addWidget(label(record.detail, muted=True))

        self.segment = QWidget()
        switch = QHBoxLayout(self.segment)
        switch.setContentsMargins(0, 0, 0, 0)
        self.amounts_chip, self.document_chip = chip("Amounts"), chip("Document")
        group = QButtonGroup(self.segment)
        for choice in (self.amounts_chip, self.document_chip):
            group.addButton(choice)
            switch.addWidget(choice)
            choice.clicked.connect(self.update_comparison)
        self.amounts_chip.setChecked(True)
        switch.addStretch()
        self.segment.hide()

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(GAP, SPACE, GAP, SPACE)
        root.setSpacing(GAP)
        layout.addWidget(scrolled(body), 1)
        action_placed = bool(record.statement and self.record_action)
        self.finding_rows = []
        for finding in record.findings:
            finding_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
            finding_row.setSpacing(SPACE)
            finding_row.addWidget(label(finding_text(snapshot, finding)), 1)
            finding_actions = QHBoxLayout()
            finding_actions.setSpacing(SPACE)
            finding_actions.addStretch()
            finding_row.addLayout(finding_actions)
            self.finding_rows.append((finding_row, finding_actions))
            if self.record_action and not action_placed and (not record.attachment
                    or finding.code in INVOICE_SOURCE_GAPS
                    or len(record.findings) == 1):
                finding_actions.addWidget(self.record_action)
                action_placed = True
            if finding.id in acknowledged:
                finding_actions.addWidget(badge("Acknowledged"))
            elif snapshot.state == DRAFT:
                finding_actions.addWidget(button("Acknowledge gap…",
                    lambda _checked=False, item=finding: self.acknowledge(snapshot, item), role="yellow"))
            (header_layout if record.statement else root).addLayout(finding_row)
        if self.record_action and record.findings and not action_placed:
            root.addWidget(self.record_action, alignment=Qt.AlignmentFlag.AlignRight)
        if record.findings and not record.statement:
            root.addWidget(rule())
        if record.details:
            header_layout.addWidget(Details(record.details, inline=True))
        header_layout.addWidget(self.segment)
        if self.context.count() > 1:
            header_layout.addLayout(self.context)
        content = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        content.setSpacing(GAP)
        self.comparison = content
        self.evidence_pane = QWidget()
        evidence = QVBoxLayout(self.evidence_pane)
        evidence.setContentsMargins(0, 0, 0, 0)
        evidence.setSpacing(SPACE)
        if record.refs:
            evidence.addWidget(heading("Supporting evidence"))
            self.paths, self.refs = evidence_order(snapshot, record.refs)
            if len(self.refs) > 1:
                sources = SourcePicker()
                sources.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                sources.setMinimumContentsLength(10)
                sources.setAccessibleName("Choose supporting evidence")
                for ref in self.refs:
                    path = self.paths.get(ref.source_id, "Stored evidence")
                    sources.addItem(file_icon(path), evidence_title(path, ref.locator))
                    sources.setItemData(sources.count() - 1, ref.locator, Qt.ItemDataRole.ToolTipRole)
                sources.currentIndexChanged.connect(self.show_source)
                evidence.addWidget(sources)
            self.source_name = label(muted=True)
            self.source_caption = FileLabel(self.source_name)
            self.source_caption.setVisible(len(self.refs) == 1)
            self.thumbnail = EvidenceImage()
            self.evidence_status = status_label()
            self.evidence_details = Details()
            if not record.statement:
                self.source_button = button("Open source…", self.open_source, icon_name="external-link")
                self.source_button.setParent(self)
            evidence.addWidget(self.source_caption)
            evidence.addWidget(self.thumbnail)
            evidence.addWidget(self.evidence_status)
            evidence.addWidget(self.evidence_details)
            self.show_source(0)
        else:
            evidence.addWidget(label("No source references for this record.", muted=True))

        self.facts_pane = amounts_panel(record.facts)
        content.addWidget(self.evidence_pane, 6, Qt.AlignmentFlag.AlignTop)
        content.addWidget(self.facts_pane, 5, Qt.AlignmentFlag.AlignTop)
        self.facts_pane.setVisible(self.has_facts)
        root.addLayout(content)
        root.addStretch()
        actions = QHBoxLayout()
        actions.setContentsMargins(GAP, 0, GAP, 0)
        actions.setSpacing(SPACE)
        if record.statement:
            path = self.paths.get(record.statement.source.source_id, record.statement.source.locator)
            actions.addWidget(button("Check extraction…",
                                     lambda: StatementExtraction(coordinator, record.statement, path, self).exec(),
                                     icon_name="file-search"))
        elif self.source_button is not None:
            actions.addWidget(self.source_button)
        actions.addStretch()
        if not record.review_action:
            actions.addWidget(button("Open record details…", review))
        layout.addLayout(actions)

    def acknowledge(self, snapshot, finding):
        decision = acknowledgement_dialog(self, finding, snapshot)
        if decision:
            self.window().save_acknowledgement(snapshot, decision)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        em = self.fontMetrics().horizontalAdvance("M")
        self.context.setDirection(QBoxLayout.Direction.TopToBottom if self.width() < em * 36
                                  else QBoxLayout.Direction.LeftToRight)
        for row, actions in self.finding_rows:
            needed = actions.minimumSize().width() + em * 24 + 2 * GAP
            row.setDirection(QBoxLayout.Direction.TopToBottom if self.width() < needed
                             else QBoxLayout.Direction.LeftToRight)
        self.update_comparison()

    def update_comparison(self, *_):
        em = self.fontMetrics().horizontalAdvance("M")
        switch = self.has_facts and self.has_document and (self.compact_record or self.width() < max(585, em * 43))
        self.segment.setVisible(switch)
        show_document = not switch or self.document_chip.isChecked()
        self.evidence_pane.setVisible(show_document)
        self.facts_pane.setVisible(self.has_facts and (not switch or self.amounts_chip.isChecked()))
        alignment = Qt.AlignmentFlag.AlignTop
        if switch or not show_document:
            alignment |= Qt.AlignmentFlag.AlignLeft
        self.comparison.setAlignment(self.facts_pane, alignment)
        if hasattr(self, "thumbnail"):
            self.thumbnail.setFixedHeight(max(160, min(420, self.height() // 2)))
        if self.source_button is not None:
            self.source_button.setVisible(self.source_available and show_document)

    def show_source(self, index):
        ref = self.refs[index]
        path = self.paths.get(ref.source_id, "Stored evidence")
        self.current_source = ref, path
        self.source_name.setText(evidence_title(path, ref.locator))
        self.source_name.setToolTip(path)
        self.source_caption.set_path(path)
        self.thumbnail.hide()
        if self.source_button is not None:
            self.source_button.hide()
        self.source_available = False
        status(self.evidence_status, "")
        self.evidence_details.set_detail("")
        try:
            workspace = self.coordinator.workspace
            if not hasattr(workspace, "source_bytes"):
                raise ValueError("Source preview is unavailable.")
            content = evidence_bytes(workspace, ref)
            if content.startswith(b"%PDF-"):
                document = pdf_document(self, content)
                size = document.pagePointSize(0).toSize().scaled(QSize(700, 900), Qt.AspectRatioMode.KeepAspectRatio)
                pixmap = QPixmap.fromImage(document.render(0, size))
                document.deleteLater()
            else:
                pixmap = QPixmap()
                pixmap.loadFromData(content)
            if pixmap.isNull():
                raise ValueError("Open record details to save a copy of this source.")
            self.thumbnail.show_image(pixmap)
            self.thumbnail.show()
            self.source_available = True
            if self.source_button is not None:
                self.source_button.show()
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, "Preview unavailable. Open record details to view the source references.")
            self.evidence_details.set_detail(str(error))

    def open_source(self):
        ref, path = self.current_source
        try:
            content = evidence_bytes(self.coordinator.workspace, ref)
            show_evidence_dialog(self, content, ref, path)
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, "Could not open the source.", "error")
            self.evidence_details.set_detail(str(error))


def source_pdf(parent, content):
    view = QPdfView(parent)
    view.setAccessibleName("Evidence PDF")
    view.setDocument(pdf_document(view, content))
    view.setPageMode(QPdfView.PageMode.MultiPage)
    view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
    return view


class StatementExtraction(QDialog):
    def __init__(self, coordinator, statement, path, parent=None):
        super().__init__(parent)
        layout = dialog_layout(self, f"Statement extraction · {statement.account_code}",
                               "Compare extracted transactions with the original statement.")
        tabs = QTabWidget()
        extract = QWidget()
        body = QVBoxLayout(extract)
        body.setContentsMargins(0, SPACE, 0, 0)
        body.setSpacing(SPACE)
        body.addWidget(label(f"{statement.period_start:%Y-%m-%d} to {statement.period_end:%Y-%m-%d}", muted=True))
        body.addWidget(label(
            f"Statement totals · Deposits {money(statement.summary_deposits_cents)} · "
            f"Withdrawals {money(statement.summary_withdrawals_cents)}",
            muted=True,
        ))
        rows = [(line.date.isoformat(), line.description, money(line.movement_cents),
                 money(line.running_balance_cents), line.source.locator) for line in statement.rows]
        if rows:
            grid = table("Extracted statement transactions",
                         ("Date", "Description", "Movement", "Running balance", "Source"), rows, (2, 3))
            grid.setObjectName("statementTransactions")
            header = grid.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            body.addWidget(grid, 1)
        else:
            body.addWidget(label("No transactions were extracted. Check the source PDF.", muted=True))
            body.addStretch()
        tabs.addTab(extract, f"Extracted transactions ({len(rows)})")

        try:
            view = source_pdf(tabs, evidence_bytes(coordinator.workspace, statement.source))
        except (AttributeError, OSError, ValueError, SQLiteError):
            view = label("The original PDF is unavailable in this workspace.", muted=True)
        view.setToolTip(str(path))
        tabs.addTab(view, "Source PDF")
        layout.addWidget(tabs, 1)
        layout.addWidget(button("Close", self.accept), alignment=Qt.AlignmentFlag.AlignRight)
        self.resize(min(parent.window().width() - 24, 1040) if parent else 900, 640)


def show_evidence_dialog(parent, content, ref, path):
    preview = QDialog(parent)
    spreadsheet = Path(path).suffix.lower() in {".xlsx", ".xlsm"}
    try:
        layout = dialog_layout(preview, Path(path).name, ref.locator, file_path=path)
        if spreadsheet:
            view, caption = workbook_evidence(content, ref.locator)
            layout.addWidget(label(caption, muted=True))
        elif content.startswith(b"%PDF-"):
            view = source_pdf(preview, content)
        else:
            image = QPixmap()
            if not image.loadFromData(content):
                raise ValueError("Save an evidence copy to open this file in another app.")
            view = QScrollArea()
            view.setAccessibleName("Evidence image")
            image_label = label()
            image_label.setPixmap(image)
            view.setWidget(image_label)
        layout.addWidget(view, 1)
        layout.addWidget(button("Close", preview.accept), alignment=Qt.AlignmentFlag.AlignRight)
        preview.resize(1050 if spreadsheet else 760, 640)
        if spreadsheet and (cell := view.currentItem()) is not None:
            QTimer.singleShot(0, view, lambda: view.scrollToItem(cell, QTableWidget.ScrollHint.PositionAtCenter))
        preview.exec()
    finally:
        preview.deleteLater()


def choose_evidence(parent, snapshot):
    path, _ = QFileDialog.getOpenFileName(parent, "Choose supporting evidence")
    if not path:
        return None
    file = Path(path)
    message = f"Apply {file.name} and rerun checks for this record?"
    if snapshot.state != DRAFT:
        message += "\n\nThis opens a new draft from the finalized close."
    return file if confirm(parent, "Apply new evidence", message, "Apply evidence") else None


def acknowledgement_dialog(parent, finding, snapshot):
    dialog = QDialog(parent)
    layout = dialog_layout(dialog, "Acknowledge gap", finding_text(snapshot, finding))
    form = QFormLayout()
    reason = QLineEdit()
    form.addRow("&Reason", reason)
    layout.addLayout(form)
    controls = QDialogButtonBox()
    controls.addButton(button("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
    apply = button("Acknowledge gap", dialog.accept, primary=True, role="yellow")
    apply.setEnabled(False)
    controls.addButton(apply, QDialogButtonBox.ButtonRole.AcceptRole)
    controls.rejected.connect(dialog.reject)
    layout.addWidget(controls)

    reason.textChanged.connect(lambda text: apply.setEnabled(bool(text.strip())))
    reason.setFocus()
    if dialog.exec():
        return Decision(finding.id, "acknowledge", DEMO_REVIEWER, datetime.now(UTC),
                        reason.text().strip(), finding.refs)
    return None


class FinalizeDialog(QDialog):
    def __init__(self, snapshot, parent):
        super().__init__(parent)
        layout = dialog_layout(self, "Finalize close", "Finalizing locks the figures for export.")
        layout.addWidget(Details(f"Reviewed revision\n{snapshot.revision_id}"))
        self.reviewer = QLineEdit()
        form = QFormLayout()
        form.addRow("&Reviewer", self.reviewer)
        layout.addLayout(form)
        self.checks = []
        if snapshot.exceptions:
            layout.addWidget(label("Acknowledge any remaining gaps. The finalized close will disclose every exception."))
            disclosures = QWidget()
            items = QVBoxLayout(disclosures)
            items.setContentsMargins(SPACE, SPACE, SPACE, SPACE)
            items.setSpacing(GAP)
            acknowledged = acknowledged_ids(snapshot)
            for issue in snapshot.exceptions:
                row = QHBoxLayout()
                check = QCheckBox()
                check.setAccessibleName(f"Acknowledge {finding_text(snapshot, issue)}")
                check.setChecked(issue.id in acknowledged)
                check.toggled.connect(self.update_action)
                row.addWidget(check, alignment=Qt.AlignmentFlag.AlignTop)
                description = label(finding_text(snapshot, issue))
                description.setBuddy(check)
                entry = QVBoxLayout()
                entry.setSpacing(TIGHT)
                entry.addWidget(description)
                if finding_text(snapshot, issue) != issue.message:
                    entry.addWidget(Details(f"Finding ID\n{issue.id}\n\n{issue.message}", inline=True))
                if issue.id in acknowledged:
                    entry.addWidget(label("Already acknowledged", muted=True))
                row.addLayout(entry, 1)
                items.addLayout(row)
                self.checks.append(check)
            items.addStretch()
            scroll = scrolled(disclosures)
            scroll.setMaximumHeight(max(60, items.totalHeightForWidth(600)))
            layout.addWidget(scroll, 1)
        controls = QDialogButtonBox()
        controls.addButton(button("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        self.action = button("Finalize with exceptions" if self.checks else "Finalize close",
                             self.accept, primary=True, role="yellow" if self.checks else "green")
        self.action.setObjectName("confirmAction")
        controls.addButton(self.action, QDialogButtonBox.ButtonRole.AcceptRole)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        self.reviewer.textChanged.connect(self.update_action)
        self.update_action()
        self.resize(680, min(560, max(240, layout.sizeHint().height())))
        self.reviewer.setFocus()

    def update_action(self):
        self.action.setEnabled(bool(self.reviewer.text().strip())
                               and all(check.isChecked() for check in self.checks))


class RecordDialog(QDialog):
    def __init__(self, coordinator, snapshot, key, title, refs, parent=None, *,
                 detail="", attachment="", attachment_target=None, reviewable=True, facts=(), issues=(), details=""):
        super().__init__(parent)
        self.coordinator, self.snapshot, self.key = coordinator, snapshot, key
        self.attachment_target = attachment_target or key
        self.operation = None
        self.refs = tuple(dict.fromkeys(refs))
        self.saved_note = ""
        outer = dialog_layout(self, title, "" if reviewable else "Report evidence")
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body_layout = layout
        self.body_scroll = scrolled(body)
        self.body_scroll.setMinimumHeight(56)
        outer.addWidget(self.body_scroll, 1)
        if issues:
            notice = status_label()
            status(notice, issues[0], "warning")
            layout.addWidget(notice)
            if len(issues) > 1:
                follow_up = Disclosure("Other findings")
                for issue in issues[1:]:
                    follow_up.body.addWidget(label(issue))
                layout.addWidget(follow_up)
        if detail:
            layout.addWidget(label(detail, muted=True))
        if details:
            layout.addWidget(Details(details, inline=True))
        if facts:
            amounts = Disclosure("Amounts and verification", inline=True)
            amounts.body.addWidget(amounts_panel(facts, titled=False), alignment=Qt.AlignmentFlag.AlignTop)
            layout.addWidget(amounts)
        if self.refs:
            paths = {ref.source_id: ref.locator for ref in snapshot.intake_refs}
            layout.addWidget(rule())
            layout.addWidget(label("Supporting evidence", strong=True))
            evidence = None
            if len(self.refs) == 1:
                ref = self.refs[0]
                path = paths.get(ref.source_id, ref.source_id)
                source = label(evidence_title(path, ref.locator))
                source.setToolTip(path)
                layout.addWidget(FileLabel(source, path))
            else:
                evidence = QListWidget()
                evidence.setAccessibleName("Evidence references")
                for ref in self.refs:
                    path = paths.get(ref.source_id, ref.source_id)
                    item = QListWidgetItem(file_icon(path), evidence_title(path, ref.locator))
                    item.setToolTip(f"{path}\n{ref.locator}" if path != ref.locator else path)
                    evidence.addItem(item)
                evidence.setTextElideMode(Qt.TextElideMode.ElideMiddle)
                evidence.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                evidence.setFixedHeight(min(evidence.count(), 4) * evidence.sizeHintForRow(0) + TIGHT)
                evidence.setCurrentRow(0)
                layout.addWidget(evidence)

            def selected_ref():
                return self.refs[evidence.currentRow() if evidence is not None else 0]

            self.evidence_status = status_label()
            evidence_actions = QHBoxLayout()
            evidence_actions.setSpacing(SPACE)
            open_evidence = button("Preview evidence", lambda: self.open_evidence(selected_ref(), paths),
                                   icon_name="file-search")
            save_copy = button("Save evidence copy…", lambda: self.save_evidence(selected_ref(), paths),
                               icon_name="download")
            evidence_actions.addStretch()
            evidence_actions.addWidget(save_copy)
            evidence_actions.addWidget(open_evidence)

            if evidence is not None:
                def select_reference(row):
                    open_evidence.setEnabled(row >= 0)
                    save_copy.setEnabled(row >= 0)

                evidence.currentRowChanged.connect(select_reference)
                evidence.itemDoubleClicked.connect(lambda _: open_evidence.click())
            layout.addLayout(evidence_actions)
            layout.addWidget(self.evidence_status)
            self.evidence_error = Details()
            layout.addWidget(self.evidence_error)
        if reviewable:
            history = [d for d in snapshot.decisions if d.subject_id == key]
            if history:
                history_box = Disclosure("Review history")
                entries = QListWidget()
                entries.setAccessibleName("Recorded decisions")
                for decision in history:
                    entries.addItem(f"{decision.reviewer}\n{decision.action}\n{decision.reason}\n"
                                    f"{decision.timestamp:%Y-%m-%d %H:%M %Z}")
                history_box.body.addWidget(entries)
                layout.addWidget(history_box)
            self.add_notes(layout)
        controls = QHBoxLayout()
        controls.setSpacing(SPACE)
        actions = []
        if reviewable and snapshot.state == DRAFT:
            finding = next((issue for issue in snapshot.exceptions if issue.id == key), None)
            if finding and finding.id not in acknowledged_ids(snapshot):
                actions.append(button("Acknowledge gap…", lambda: self.acknowledge_finding(finding),
                                      primary=not attachment, role="yellow"))
            if self.refs and finding is None:
                actions.append(button("Record review…",
                                      lambda: self.decide("review", "Record review")))
            if self.refs and attachment:
                actions.append(button("Request correction…",
                                      lambda: self.decide("request_correction", "Request correction"), role="yellow"))
        exit_text = "Skip for now" if any(issue.id == key for issue in snapshot.exceptions) else "Close"
        controls.addWidget(button(exit_text, self.reject))
        controls.addStretch()
        for action in actions:
            controls.addWidget(action)
        if reviewable and attachment:
            controls.addWidget(button(attachment, self.attach, primary=True, role="yellow", icon_name="paperclip"))
        outer.addLayout(controls)
        width = min(760, parent.width() - 24) if parent else 760
        self.resize(width, self.height())
        self.fit_content()
        for section in body.findChildren(Disclosure):
            section.toggle.toggled.connect(self.fit_content)

    def fit_content(self):
        width = self.width() - 2 * INSET
        body_height = self.body_layout.totalHeightForWidth(width)
        if body_height < 0:
            body_height = self.body_layout.sizeHint().height()
        chrome_height = self.layout().minimumSize().height() - self.body_scroll.minimumHeight()
        self.resize(self.width(), min(max(220, chrome_height + body_height),
                                      self.screen().availableGeometry().height() - 64))

    def acknowledge_finding(self, finding):
        decision = acknowledgement_dialog(self, finding, self.snapshot)
        if decision:
            self.operation = ("record_decision", decision)
            self.accept()

    def add_notes(self, layout):
        load = getattr(self.coordinator, "draft_note", None)
        save = getattr(self.coordinator, "save_draft_note", None)
        if load is None or save is None:
            return
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("Draft note")
        self.note.setFixedHeight(max(72, self.note.fontMetrics().height() * 4))
        self.note_status = status_label()
        self.note_details = Details()
        self.retry_note = button("Retry note save", self.save_note, primary=True, role="red")
        self.retry_note.hide()
        self.timer = QTimer(self, singleShot=True, interval=350)
        self.timer.timeout.connect(self.save_note)
        try:
            self.saved_note = load(self.snapshot.scope, self.key)
        except (OSError, ValueError, SQLiteError) as error:
            self.note.setReadOnly(True)
            status(self.note_status, "Draft note could not be opened.", "error")
            self.note_details.set_detail(str(error))
        else:
            self.note.setPlainText(self.saved_note)
            self.note.textChanged.connect(self.note_edited)
            if self.saved_note:
                status(self.note_status, "Draft note saved locally.", "saved")
        layout.addWidget(label("Draft note"))
        layout.addWidget(self.note)
        feedback = QHBoxLayout()
        feedback.addWidget(self.note_status, 1)
        feedback.addWidget(self.retry_note)
        layout.addLayout(feedback)
        layout.addWidget(self.note_details)

    def note_edited(self):
        self.note_details.set_detail("")
        self.retry_note.hide()
        status(self.note_status, "Saving draft note…", "working")
        self.timer.start()

    def save_note(self):
        note = self.note.toPlainText()
        try:
            self.coordinator.save_draft_note(self.snapshot.scope, self.key, note)
        except (OSError, ValueError, SQLiteError) as error:
            status(self.note_status, "Draft note could not be saved. Your text is still here.", "error")
            self.note_details.set_detail(str(error))
            self.retry_note.show()
            return
        self.saved_note = note
        status(self.note_status, "Draft note saved locally.", "saved")
        self.note_details.set_detail("")
        self.retry_note.hide()

    def done(self, result):
        if hasattr(self, "note") and self.note.toPlainText() != self.saved_note:
            self.timer.stop()
            self.save_note()
            if self.note.toPlainText() != self.saved_note:
                if not confirm(self, "Unsaved draft note", "Leave and discard the unsaved text?",
                               "Discard note"):
                    self.note.setFocus()
                    return
        super().done(result)

    def open_evidence(self, ref, paths):
        try:
            content = evidence_bytes(self.coordinator.workspace, ref)
            show_evidence_dialog(self, content, ref, paths.get(ref.source_id, "Stored evidence"))
            status(self.evidence_status, "")
            self.evidence_error.set_detail("")
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, "Could not open this source.", "error")
            self.evidence_error.set_detail(str(error))

    def save_evidence(self, ref, paths):
        try:
            content = evidence_bytes(self.coordinator.workspace, ref)
            name = Path(paths.get(ref.source_id, ref.source_id)).name
            destination, _ = QFileDialog.getSaveFileName(self, "Save evidence copy", name)
            if destination:
                Path(destination).write_bytes(content)
                status(self.evidence_status, f"Evidence copy saved to {destination}", "saved")
                self.evidence_error.set_detail("")
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, "Evidence copy could not be saved.", "error")
            self.evidence_error.set_detail(str(error))

    def attach(self):
        if file := choose_evidence(self, self.snapshot):
            self.operation = ("attach_evidence", self.attachment_target, file)
            self.accept()

    def decide(self, action, title):
        dialog = QDialog(self)
        layout = dialog_layout(dialog, title, "Add your name and the reason for this decision.")
        form = QFormLayout()
        reviewer = QLineEdit()
        reason = QLineEdit()
        form.addRow("&Reviewer", reviewer)
        form.addRow("Rea&son", reason)
        layout.addLayout(form)
        controls = QDialogButtonBox()
        controls.addButton(button("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        apply = button(title, dialog.accept, primary=True,
                       role="yellow" if action == "request_correction" else "blue")
        controls.addButton(apply, QDialogButtonBox.ButtonRole.AcceptRole)
        controls.rejected.connect(dialog.reject)
        layout.addWidget(controls)

        def validate():
            apply.setEnabled(bool(reviewer.text().strip() and reason.text().strip()))

        reviewer.textChanged.connect(validate)
        reason.textChanged.connect(validate)
        validate()
        if dialog.exec():
            decision = Decision(self.key, action, reviewer.text().strip(), datetime.now(UTC),
                                reason.text().strip(), self.refs)
            self.operation = ("record_decision", decision)
            self.accept()
