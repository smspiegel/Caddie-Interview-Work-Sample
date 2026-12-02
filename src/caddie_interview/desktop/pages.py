"""Documents and export views for a saved revision."""

from collections import Counter
from pathlib import Path

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QVBoxLayout, QWidget

from ..contracts import DRAFT
from .review import Record, RecordList, claim_cells, coverage_text, review_counts
from .ui_kit import button, heading, label, rule, scrolled, status, status_label, table


class DocumentsPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.toolbar = QHBoxLayout()
        text = QVBoxLayout()
        text.setSpacing(5)
        self.title = heading()
        self.caption = label(muted=True)
        text.addWidget(self.title)
        text.addWidget(self.caption)
        self.toolbar.addLayout(text, 1)
        layout.addLayout(self.toolbar)
        self.feedback = QHBoxLayout()
        self.feedback.addStretch()
        layout.addLayout(self.feedback)

        self.files = QWidget()
        self.files_layout = QVBoxLayout(self.files)
        self.files_layout.setContentsMargins(0, 0, 0, 0)
        self.files_layout.setSpacing(8)
        self.files_layout.addWidget(rule())
        self.files_layout.addWidget(heading("Source files"))
        self.file_status = status_label()
        self.files_layout.addWidget(self.file_status)
        self.grid = None
        layout.addWidget(self.files, 1)
        self.blank = QWidget()
        layout.addWidget(self.blank, 1)

    def set_state(self, folder, snapshot, checked):
        if folder:
            self.title.setText("Source folder selected")
            self.caption.setText(str(folder))
        elif snapshot:
            self.title.setText("Checks finished" if checked else "Saved close")
            self.caption.setText(f"{snapshot.state} · Revision {snapshot.revision_id}")
        else:
            self.title.setText("Add source documents")
            self.caption.setText("Choose the folder that contains this period’s source documents.")
        has_files = snapshot is not None and folder is None
        self.files.setVisible(has_files)
        self.blank.setVisible(not has_files)

    def load_snapshot(self, snapshot):
        if self.grid is not None:
            self.files_layout.removeWidget(self.grid)
            self.grid.deleteLater()

        outstanding, acknowledged = review_counts(snapshot)
        count = len(snapshot.intake_refs)
        message = f"{count} source file{'s' if count != 1 else ''} found"
        if outstanding or acknowledged:
            message += f" · {outstanding} outstanding · {acknowledged} acknowledged"
        else:
            message += " · No evidence exceptions reported"
        status(self.file_status, message, "warning" if outstanding else "")

        linked = Counter(ref.source_id for issue in snapshot.exceptions for ref in set(issue.refs))
        accounts = {item.account_code: item for item in snapshot.reconciliation.coverage}
        coverage = {
            statement.source.source_id: coverage_text(accounts.get(statement.account_code), statement)
            for statement in snapshot.reconciliation.statements
        }
        rows = []
        names = Counter(Path(ref.locator).name for ref in snapshot.intake_refs)
        for ref in snapshot.intake_refs:
            counts, pages = coverage.get(ref.source_id, ("", ""))
            evidence = " · ".join(part for part in (counts, pages) if part)
            if not evidence and linked[ref.source_id]:
                evidence = "Referenced by an exception"
            name = Path(ref.locator).name
            rows.append((name if names[name] == 1 else ref.locator, evidence or "Source on file"))
        self.grid = table("Source files from the reviewed revision", ("File", "Evidence"), rows)
        for row, ref in enumerate(snapshot.intake_refs):
            self.grid.item(row, 0).setToolTip(ref.locator)
            if coverage.get(ref.source_id, ("", ""))[1].startswith("Missing"):
                self.grid.item(row, 1).setForeground(QColor("#704914"))
        self.grid.setObjectName("packetFiles")
        self.grid.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.files_layout.addWidget(self.grid, 1)


class ExportPage(QWidget):
    def __init__(self, snapshot, coordinator, inspect, open_exceptions):
        super().__init__()
        self.revision = snapshot.revision_id
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        preview = QWidget()
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(heading("Report preview"))
        figures = snapshot.report_figures
        preview_layout.addWidget(RecordList(
            "Report figures", ("Figure", "CAD", "Evidence"),
            [(f.label, *claim_cells(f)) for f in figures],
            [Record(f.id, f.label, f.refs, f.reason or f.status.capitalize()) for f in figures],
            coordinator, snapshot, inspect, (1,), empty="This revision has no report figures.", inline=False,
        ), 1)
        layout.addWidget(preview, 6)
        layout.addWidget(rule(vertical=True))

        review = QWidget(objectName="exportDetails")
        review_layout = QVBoxLayout(review)
        review_layout.setContentsMargins(0, 0, 4, 0)
        review_layout.setSpacing(10)
        review.setMinimumWidth(240)
        review_layout.addWidget(heading("Evidence and sign-off"))
        review_layout.addWidget(label(f"Reviewed revision\n{self.revision}", muted=True))
        outstanding, acknowledged = review_counts(snapshot)
        summary = status_label()
        status(summary, f"{outstanding} outstanding · {acknowledged} acknowledged"
               if outstanding or acknowledged else "No evidence exceptions",
               "warning" if outstanding else "")
        review_layout.addWidget(summary)
        if snapshot.state == DRAFT and snapshot.exceptions:
            message = "You can export a draft now. Finalization requires acknowledgment and will disclose every evidence exception."
        elif snapshot.state == DRAFT:
            message = "You can export a draft or finalize this close for export."
        elif snapshot.exceptions:
            message = "This finalized close discloses its evidence exceptions. Both files will use the locked revision."
        else:
            message = "Both files will use the locked revision."
        review_layout.addWidget(label(message, muted=True))
        if snapshot.exceptions:
            review_layout.addWidget(button("Open exceptions", open_exceptions))
        review_layout.addSpacing(4)
        review_layout.addWidget(rule())
        review_layout.addWidget(heading("Export files"))
        self.destination = label("Destination will be chosen at export.", muted=True)
        self.workbook = label("Close workbook (.xlsx)")
        self.pdf = label("Vendor spend report (.pdf)")
        for item in (self.destination, self.workbook, self.pdf):
            review_layout.addWidget(item)
        review_layout.addStretch()
        layout.addWidget(scrolled(review), 4)

    def show_destination(self, destination: Path):
        self.destination.setText(f"One destination for both files\n{destination}")
        self.destination.setToolTip(str(destination))
        self.workbook.setText("Close workbook (.xlsx)")
        self.pdf.setText("Vendor spend report (.pdf)")

    def show_exports(self, result):
        for widget, title, path in ((self.workbook, "Workbook", result.workbook),
                                    (self.pdf, "Vendor spend report", result.pdf)):
            widget.setText(f"{title} · {Path(path).name}")
            widget.setToolTip(str(path))
