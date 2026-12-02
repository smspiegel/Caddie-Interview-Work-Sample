"""Present saved evidence and collect explicit review actions."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Error as SQLiteError
from typing import Callable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..contracts import DRAFT, Claim, Decision, SourceRef
from .ui_kit import apply_theme, button, confirm, heading, label, rule, scrolled, status, status_label, table


INVOICE_SOURCE_GAPS = {
    "invoice-pending", "invoice-total-obscured", "invoice-unreadable", "invoice-unidentified", "ocr-unreliable",
}
PAYMENT_ISSUES = {"payment-vs-booked", "batch-unsupported"}
STATEMENT_SOURCE_GAPS = {"statement_incomplete", "statement-unreadable", "invalid_period", "period_mismatch"}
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


def coverage_text(coverage, statement):
    observed = coverage.observed_row_count if coverage else len(statement.rows)
    declared = coverage.declared_row_count if coverage else statement.declared_transaction_count
    transactions = f"{observed} of {declared} transactions visible" if declared is not None else (
        f"{observed} transactions visible · Total count unavailable"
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

    def review_text(self):
        facts = []
        for name, claim in self.facts:
            value, verification = claim_cells(claim)
            text = f"{value} · {verification}" if value != verification else value
            if claim is not None and claim.reason:
                text += f"\n{claim.reason}"
            facts.append(f"{name}\n{text}")
        return "\n\n".join(part for part in (self.detail, *self.issues, *facts) if part)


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
    statement_accounts = {s.source.source_id: s.account_code for s in snapshot.reconciliation.statements}
    account_codes = {c.account_code for c in snapshot.reconciliation.coverage}
    known_subjects = invoice_names.keys() | contract_names.keys() | statement_accounts.keys() | account_codes
    acknowledged = acknowledged_ids(snapshot)
    issues = sorted(snapshot.exceptions, key=lambda issue: (issue.id in acknowledged,
                                                             issue.subject_id not in known_subjects))

    def add(name, columns, rows, records, amounts=(), *, empty=None, inline=True):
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
        return Record(issue.id, f"{name}\n{issue.message}" if name else issue.message, issue.refs,
                      attachment=attachment, attachment_target=row.id if row and row.id != issue.subject_id else None)

    exception_records = [exception_record(issue) for issue in issues]
    add("Exceptions", ("Exception", "Review status"),
        [(r.title, "Acknowledged" if i.id in acknowledged else "Outstanding")
         for i, r in zip(issues, exception_records, strict=True)],
        exception_records, empty="No evidence exceptions. Continue to review and export.", inline=False)

    statements = {s.account_code: s for s in snapshot.reconciliation.statements}
    coverages = {c.account_code: c for c in snapshot.reconciliation.coverage}
    rows, records = [], []
    for code in dict.fromkeys((*coverages, *statements)):
        coverage, statement = coverages.get(code), statements.get(code)
        counts, pages = coverage_text(coverage, statement)
        rows.append((code, counts))
        facts = (("Opening balance", statement.opening_balance), ("Closing balance", statement.closing_balance)
                 ) if statement else ()
        account_issues = related(code, statement.source.source_id if statement else None)
        incomplete = pages.startswith("Missing") or bool(
            coverage and coverage.declared_row_count is not None
            and coverage.observed_row_count < coverage.declared_row_count
        )
        gaps = tuple(issue.message for issue in account_issues)
        if incomplete:
            coverage_notice = pages if pages.startswith("Missing") else "The statement transaction count is incomplete."
            gaps = (coverage_notice, *(message for message in gaps if message != coverage_notice))
        can_replace = can_attach and (incomplete or any(i.code in STATEMENT_SOURCE_GAPS for i in account_issues))
        summary = counts if pages in gaps else f"{counts}\n{pages}"
        records.append(Record(code, f"Bank account {code}", (statement.source,) if statement else (),
                              summary, "Attach complete statement…" if can_replace else "",
                              facts, gaps, review_action="Review reconciliation…" if gaps and not can_replace else ""))
    add("Bank", ("Account", "Statement transactions"), rows, records,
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
        rows.append((title, "Needs review" if gaps else claim_cells(row.printed_gross)[1]))
        facts = (
            ("Printed total", row.printed_gross), ("Printed subtotal", row.printed_subtotal),
            ("Calculated subtotal", row.calculated_subtotal),
            *((("Calculated gross", row.calculated_gross),) if row.calculated_gross is not None else ()),
            ("Booked GL subtotal", row.booked_subtotal),
            ("Booked GL total", row.booked_gross), ("Paid", row.paid),
        )
        refs = row.refs + tuple(ref for _, claim in facts if claim for ref in claim.refs)
        records.append(Record(row.id, title, refs, attachment="Attach invoice…" if can_attach and source_gaps else "",
                              facts=facts, issues=gaps, review_action=review_action))
    add("Invoices", ("Vendor and invoice", "Review status"), rows, records,
        empty="No invoice records were reported for this revision.")

    versions = {v.version_id: v for v in snapshot.contracts}
    rows, records = [], []
    for comparison in snapshot.contract_comparisons:
        version = versions.get(comparison.version_id)
        keys = (comparison.version_id, version.agreement_id if version else None)
        gaps = tuple(issue.message for issue in related(*keys))
        rows.append((comparison.vendor, money(comparison.rate_cents),
                     "Needs review" if gaps else claim_cells(comparison.variance)[1]))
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
                              "Attach contract evidence…" if can_attach and gaps else "", facts, gaps))
    add("Contracts", ("Vendor", "Approved rate", "Review status"), rows, records, (1,),
        empty="No contract comparisons were reported for this revision.")
    return tabs


def evidence_order(snapshot, refs):
    paths = {ref.source_id: ref.locator for ref in snapshot.intake_refs}
    image_types = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
    ordered = sorted(dict.fromkeys(refs), key=lambda ref: (
        Path(paths.get(ref.source_id, "")).suffix.lower() not in image_types,
        Path(paths.get(ref.source_id, "")).suffix.lower() != ".pdf",
    ))
    return paths, tuple(ordered)


class RecordList(QWidget):
    inspector_changed = Signal()

    def __init__(self, name, columns, rows, records, coordinator, snapshot, inspect, amounts=(), *,
                 empty=None, inline=True, attach=None):
        super().__init__()
        self.records, self.inspect = records, inspect
        self.snapshot, self.coordinator = snapshot, coordinator
        self.inline, self.attach = inline, attach
        self.selected = -1
        self.split = QHBoxLayout(self)
        self.split.setContentsMargins(0, 12, 0, 0)
        self.split.setSpacing(16)
        left = QWidget()
        listing = QVBoxLayout(left)
        listing.setContentsMargins(0, 0, 0, 0)
        self.split.addWidget(left, 4)
        self.inspector = None
        if not rows:
            listing.addWidget(label(empty or f"No {name.lower()} to review.", muted=True))
            listing.addStretch()
            return

        self.grid = table(name, columns, rows, amounts)
        self.grid.setMinimumWidth(210)
        self.opener = button("Open selected record", self.open_current)
        self.opener.setObjectName("openRecord")
        self.opener.setEnabled(False)
        self.grid.itemSelectionChanged.connect(self.selection_changed)
        self.grid.cellActivated.connect(lambda row, _: self.inspect(self.records[row]))
        if inline:
            search = QLineEdit()
            search.setPlaceholderText(f"Search {name.lower()}")
            search.setAccessibleName(f"Search {name.lower()}")
            search.setClearButtonEnabled(True)
            self.filter_note = label(muted=True)
            self.filter_note.hide()
            listing.addWidget(search)
            listing.addWidget(self.filter_note)
            search.textChanged.connect(self.filter_rows)
        listing.addWidget(self.grid, 1)
        listing.addWidget(self.opener, alignment=Qt.AlignmentFlag.AlignLeft)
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
        if self.selected >= 0:
            self.inspect(self.records[self.selected])

    def has_primary_action(self):
        if self.inspector is None or self.selected < 0:
            return False
        record = self.records[self.selected]
        return bool(record.attachment or record.review_action)

    def selection_key(self):
        return self.records[self.selected].key if self.selected >= 0 else None

    def select_record(self, key):
        if key is not None:
            for index, record in enumerate(self.records):
                if record.key == key:
                    self.grid.setCurrentCell(index, 0)
                    return

    def filter_rows(self, query):
        query = query.strip().casefold()
        found = 0
        for index, record in enumerate(self.records):
            matches = query in record.title.casefold()
            self.grid.setRowHidden(index, not matches)
            found += matches
        if self.selected >= 0 and self.grid.isRowHidden(self.selected):
            self.grid.clearSelection()
        self.filter_note.setText("No records match this search. Clear the search to see all records.")
        self.filter_note.setVisible(not found)

    def refresh_inspector(self):
        # Reserve enough width for both columns at the current label size.
        wide = self.inline and self.width() >= max(790, self.fontMetrics().horizontalAdvance("M") * 67)
        target = self.selected if wide else None
        self.opener.setVisible(not wide)
        if self.inspector is not None and self.inspector.property("recordRow") == target:
            return
        if self.inspector is not None:
            self.split.removeWidget(self.inspector)
            self.inspector.hide()
            self.inspector.deleteLater()
            self.inspector = None
        if wide:
            if target < 0:
                self.inspector = QWidget()
                box = QVBoxLayout(self.inspector)
                box.setContentsMargins(16, 12, 16, 12)
                box.addWidget(heading("Record details"))
                box.addWidget(label("Select a row to see its amounts and supporting evidence.", muted=True))
                box.addStretch()
            else:
                record = self.records[target]
                self.inspector = RecordInspector(self.coordinator, self.snapshot, record,
                                                 self.open_current, self.attach)
            self.inspector.setProperty("recordRow", target)
            self.split.addWidget(self.inspector, 6)
        self.inspector_changed.emit()


class EvidenceImage(QLabel):
    def __init__(self):
        super().__init__(objectName="sourcePreview")
        self.original = QPixmap()
        self.setAccessibleName("Source preview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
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


class RecordInspector(QWidget):
    def __init__(self, coordinator, snapshot, record, review: Callable, attach):
        super().__init__()
        self.coordinator = coordinator
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        body = QWidget(objectName="inspectorBody")
        root = QVBoxLayout(body)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)
        layout.addWidget(scrolled(body), 1)
        root.addWidget(heading(record.title))
        notice = status_label()
        status(notice, record.issues[0] if record.issues else "No exceptions for this record",
               "warning" if record.issues else "")
        context = QHBoxLayout()
        context.addWidget(notice, 1)
        if record.attachment and attach:
            context.addWidget(button(record.attachment, lambda: attach(record), primary=True))
        elif record.review_action:
            context.addWidget(button(record.review_action, review, primary=True))
        root.addLayout(context)
        if record.detail:
            root.addWidget(label(record.detail, muted=True))
        root.addWidget(rule())

        content = QHBoxLayout()
        content.setSpacing(14)
        if record.refs:
            evidence = QVBoxLayout()
            evidence.addWidget(heading("Supporting evidence"))
            self.paths, self.refs = evidence_order(snapshot, record.refs)
            if len(self.refs) > 1:
                sources = QComboBox()
                sources.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                sources.setMinimumContentsLength(10)
                sources.setAccessibleName("Choose supporting evidence")
                for ref in self.refs:
                    name = Path(self.paths.get(ref.source_id, "Stored evidence")).name
                    sources.addItem(f"{name} · {ref.locator}")
                sources.currentIndexChanged.connect(self.show_source)
                evidence.addWidget(sources)
            self.source_name = label(muted=True)
            self.source_name.setVisible(len(self.refs) == 1)
            self.thumbnail = EvidenceImage()
            self.evidence_status = status_label()
            self.source_button = button("Open source…", self.open_source)
            evidence.addWidget(self.source_name)
            evidence.addWidget(self.thumbnail, 1)
            evidence.addWidget(self.evidence_status)
            self.show_source(0)
            content.addLayout(evidence, 5)
        else:
            content.addWidget(label("No source references for this record.", muted=True), 5)

        facts = QVBoxLayout()
        facts.setSpacing(5)
        facts.addWidget(heading("Amounts and verification"))
        for name, claim in record.facts:
            value, verification = claim_cells(claim)
            row = QGridLayout()
            row.setVerticalSpacing(1)
            caption = label(name)
            amount = label(value)
            amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(caption, 0, 0)
            row.addWidget(amount, 0, 1)
            if verification != value:
                state = label(muted=verification == "Verified")
                state.setAccessibleName(f"{name} evidence status")
                state.setAlignment(Qt.AlignmentFlag.AlignRight)
                status(state, verification, "" if verification == "Verified" else "warning")
                row.addWidget(state, 1, 0, 1, 2)
            if claim is not None and claim.reason:
                caption.setToolTip(claim.reason)
                if claim.value is None:
                    row.addWidget(label(claim.reason, muted=True), 2, 0, 1, 2)
            facts.addLayout(row)
        facts.addStretch()
        content.addLayout(facts, 5)
        root.addLayout(content, 1)
        actions = QHBoxLayout()
        if record.refs:
            actions.addWidget(self.source_button)
        actions.addStretch()
        if not record.review_action:
            actions.addWidget(button("Open record details…", review))
        layout.addLayout(actions)

    def show_source(self, index):
        ref = self.refs[index]
        path = self.paths.get(ref.source_id, "Stored evidence")
        self.current_source = ref, path
        name = Path(path).name
        self.source_name.setText(name if ref.locator == path else f"{name}\n{ref.locator}")
        self.source_name.setToolTip(path)
        self.thumbnail.hide()
        self.source_button.hide()
        self.evidence_status.clear()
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
            self.source_button.show()
        except (OSError, ValueError, SQLiteError) as error:
            self.evidence_status.setText(str(error))

    def open_source(self):
        ref, path = self.current_source
        try:
            content = evidence_bytes(self.coordinator.workspace, ref)
            show_evidence_dialog(self, content, ref, path)
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, str(error), "error")


def show_evidence_dialog(parent, content, ref, path):
    preview = QDialog(parent)
    preview.setWindowTitle(Path(path).name)
    layout = QVBoxLayout(preview)
    layout.addWidget(label(ref.locator))
    if content.startswith(b"%PDF-"):
        view = QPdfView(preview)
        view.setAccessibleName("Evidence PDF")
        view.setDocument(pdf_document(view, content))
        view.setPageMode(QPdfView.PageMode.MultiPage)
        view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
    else:
        image = QPixmap()
        if not image.loadFromData(content):
            raise ValueError("Preview is available for PDFs and images. Save a copy to open this file locally.")
        view = QScrollArea()
        view.setAccessibleName("Evidence image")
        image_label = label()
        image_label.setPixmap(image)
        view.setWidget(image_label)
    layout.addWidget(view, 1)
    layout.addWidget(button("Close", preview.accept))
    preview.resize(760, 640)
    preview.exec()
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


class FinalizeDialog(QDialog):
    def __init__(self, snapshot, parent):
        super().__init__(parent)
        apply_theme(self)
        self.setWindowTitle("Finalize close")
        layout = QVBoxLayout(self)
        layout.addWidget(label(f"Review revision {snapshot.revision_id} before locking it for export."))
        self.reviewer = QLineEdit()
        form = QFormLayout()
        form.addRow("&Reviewer", self.reviewer)
        layout.addLayout(form)
        self.checks = []
        if snapshot.exceptions:
            layout.addWidget(label("Acknowledge any remaining gaps. The finalized close will disclose every exception."))
            disclosures = QWidget()
            items = QVBoxLayout(disclosures)
            acknowledged = acknowledged_ids(snapshot)
            for issue in snapshot.exceptions:
                row = QHBoxLayout()
                check = QCheckBox()
                check.setAccessibleName(f"Acknowledge {issue.message}")
                check.setChecked(issue.id in acknowledged)
                check.toggled.connect(self.update_action)
                row.addWidget(check, alignment=Qt.AlignmentFlag.AlignTop)
                description = label(f"Already acknowledged · {issue.message}"
                                    if issue.id in acknowledged else issue.message)
                description.setBuddy(check)
                row.addWidget(description, 1)
                items.addLayout(row)
                self.checks.append(check)
            items.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(disclosures)
            layout.addWidget(scroll)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.action = button("Finalize with exceptions" if self.checks else "Finalize close",
                             self.accept, primary=True)
        self.action.setObjectName("confirmAction")
        controls.addButton(self.action, QDialogButtonBox.ButtonRole.AcceptRole)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        self.reviewer.textChanged.connect(self.update_action)
        self.update_action()
        self.resize(680, 440 if self.checks else 150)

    def update_action(self):
        self.action.setEnabled(bool(self.reviewer.text().strip())
                               and all(check.isChecked() for check in self.checks))


class RecordDialog(QDialog):
    def __init__(self, coordinator, snapshot, key, title, refs, parent=None, *,
                 detail="", attachment="", attachment_target=None, reviewable=True):
        super().__init__(parent)
        apply_theme(self)
        self.setWindowTitle("Record review" if reviewable else "Report evidence")
        self.coordinator, self.snapshot, self.key = coordinator, snapshot, key
        self.attachment_target = attachment_target or key
        self.operation = None
        self.refs = tuple(dict.fromkeys(refs))
        self.saved_note = ""
        layout = QVBoxLayout(self)
        layout.addWidget(heading(title))
        if detail:
            details = QPlainTextEdit(detail)
            details.setAccessibleName("Record details")
            details.setReadOnly(True)
            layout.addWidget(details)
        if self.refs:
            paths = {ref.source_id: ref.locator for ref in snapshot.intake_refs}
            evidence = QListWidget()
            evidence.setAccessibleName("Evidence references")
            for ref in self.refs:
                evidence.addItem(f"{paths.get(ref.source_id, ref.source_id)}  ·  {ref.locator}")
            layout.addWidget(evidence)
            self.evidence_status = status_label()
            evidence_actions = QHBoxLayout()
            open_evidence = button("Open selected evidence",
                                   lambda: self.open_evidence(self.refs[evidence.currentRow()], paths))
            save_copy = button("Save evidence copy…",
                               lambda: self.save_evidence(self.refs[evidence.currentRow()], paths))
            for action in (open_evidence, save_copy):
                action.setEnabled(False)
                evidence_actions.addWidget(action)

            def select_reference(row):
                open_evidence.setEnabled(row >= 0)
                save_copy.setEnabled(row >= 0)

            evidence.currentRowChanged.connect(select_reference)
            evidence_actions.addStretch()
            layout.addLayout(evidence_actions)
            layout.addWidget(self.evidence_status)
        if reviewable:
            history = [d for d in snapshot.decisions if d.subject_id == key]
            if history:
                entries = QListWidget()
                entries.setAccessibleName("Recorded decisions")
                for decision in history:
                    entries.addItem(f"{decision.timestamp:%Y-%m-%d %H:%M %Z}  ·  {decision.reviewer}"
                                    f"  ·  {decision.action}  ·  {decision.reason}")
                layout.addWidget(entries)
            self.add_notes(layout)
        controls = QGridLayout()
        actions = []
        if reviewable and snapshot.state == DRAFT:
            if any(issue.id == key for issue in snapshot.exceptions):
                actions.append(button("Acknowledge gap…",
                                      lambda: self.decide("acknowledge", "Acknowledge gap")))
            if self.refs:
                actions.append(button("Record review…",
                                      lambda: self.decide("review", "Record review")))
                if attachment:
                    actions.append(button("Request correction…",
                                          lambda: self.decide("request_correction", "Request correction")))
        for index, action in enumerate(actions):
            controls.addWidget(action, index // 2, index % 2)
        bottom = (len(actions) + 1) // 2
        controls.addWidget(button("Close", self.reject), bottom, 0)
        if reviewable and attachment:
            controls.addWidget(button(attachment, self.attach, primary=True), bottom, 1)
        layout.addLayout(controls)
        self.resize(min(760, parent.width() - 24) if parent else 760, 580)

    def add_notes(self, layout):
        load = getattr(self.coordinator, "draft_note", None)
        save = getattr(self.coordinator, "save_draft_note", None)
        if load is None or save is None:
            layout.addWidget(label("Local draft notes are unavailable in this workspace.", muted=True))
            return
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("Draft note")
        self.note_status = status_label()
        self.retry_note = button("Retry note save", self.save_note)
        self.retry_note.hide()
        self.timer = QTimer(self, singleShot=True, interval=350)
        self.timer.timeout.connect(self.save_note)
        try:
            self.saved_note = load(self.snapshot.scope, self.key)
        except (OSError, ValueError, SQLiteError) as error:
            self.note.setReadOnly(True)
            status(self.note_status, f"Draft note could not be opened. {error}", "error")
        else:
            self.note.setPlainText(self.saved_note)
            self.note.textChanged.connect(self.note_edited)
            if self.saved_note:
                status(self.note_status, "Draft note saved locally.", "saved")
        layout.addWidget(label("Draft note"))
        layout.addWidget(self.note)
        layout.addWidget(self.note_status)
        layout.addWidget(self.retry_note, alignment=Qt.AlignmentFlag.AlignLeft)

    def note_edited(self):
        status(self.note_status, "Saving draft note…")
        self.timer.start()

    def save_note(self):
        note = self.note.toPlainText()
        try:
            self.coordinator.save_draft_note(self.snapshot.scope, self.key, note)
        except (OSError, ValueError, SQLiteError) as error:
            status(self.note_status, f"Draft note could not be saved. {error}", "error")
            self.retry_note.show()
            return
        self.saved_note = note
        status(self.note_status, "Draft note saved locally.", "saved")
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
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, str(error), "error")

    def save_evidence(self, ref, paths):
        try:
            content = evidence_bytes(self.coordinator.workspace, ref)
            name = Path(paths.get(ref.source_id, ref.source_id)).name
            destination, _ = QFileDialog.getSaveFileName(self, "Save evidence copy", name)
            if destination:
                Path(destination).write_bytes(content)
                status(self.evidence_status, f"Evidence copy saved to {destination}", "saved")
        except (OSError, ValueError, SQLiteError) as error:
            status(self.evidence_status, f"Evidence copy could not be saved. {error}", "error")

    def attach(self):
        if file := choose_evidence(self, self.snapshot):
            self.operation = ("attach_evidence", self.attachment_target, file)
            self.accept()

    def decide(self, action, title):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        reviewer = QLineEdit()
        reason = QLineEdit()
        form.addRow("&Reviewer", reviewer)
        form.addRow("Rea&son", reason)
        layout.addLayout(form)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = button(title, dialog.accept, primary=True)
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
