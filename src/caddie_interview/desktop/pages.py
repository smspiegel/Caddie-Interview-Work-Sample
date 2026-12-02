"""Documents and export views for a saved revision."""

from collections import Counter
from math import ceil
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..contracts import DRAFT
from .review import Record, RecordList, claim_cells, coverage_text, review_counts
from .ui_kit import (
    GAP, SPACE, Details, FileLabel, badge, button, heading, label, rule, scrolled, set_cell_badge,
)


class FilenameLabel(QLabel):
    def __init__(self, name):
        super().__init__(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def filename_layout(self, width):
        display_name = self.text().replace("_", "_\u200b").replace(".", "\u200b.")
        layout = QTextLayout(display_name, self.font())
        options = QTextOption()
        options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(options)
        height = 0.0
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(width, 1))
            line.setPosition(QPointF(0, height))
            height += line.height()
        layout.endLayout()
        return layout, ceil(height)

    def heightForWidth(self, width):
        return self.filename_layout(width)[1]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        self.filename_layout(self.width())[0].draw(painter, QPointF(0, 0))


class DocumentsPage(QWidget):
    def __init__(self):
        super().__init__(objectName="exportDetails")
        layout = QVBoxLayout(self)
        # Reserve a gutter for the native overlay scrollbar.
        layout.setContentsMargins(0, 0, GAP, 0)
        layout.setSpacing(GAP)

        self.summary = QWidget(objectName="documentsIntro")
        text = QVBoxLayout(self.summary)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(SPACE)
        self.title = heading()
        self.caption = label(muted=True)
        text.addWidget(self.title)
        text.addWidget(self.caption)

        self.files = QWidget(objectName="sourceFiles")
        files_layout = QVBoxLayout(self.files)
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(SPACE)
        files_layout.addWidget(rule())
        self.files_heading = heading()
        files_layout.addWidget(self.files_heading)
        self.file_columns = QGridLayout()
        self.file_columns.setHorizontalSpacing(GAP * 2)
        self.file_columns.setVerticalSpacing(SPACE)
        self.file_columns.setColumnStretch(0, 1)
        self.file_columns.setColumnStretch(1, 1)
        files_layout.addLayout(self.file_columns)
        self.no_files = label("No source files in this close.", muted=True)
        files_layout.addWidget(self.no_files)
        layout.addWidget(self.files)
        layout.addStretch()
        self.incomplete_statement = False

    def set_state(self, folder, snapshot, checked):
        if folder:
            self.title.setText("Source folder selected")
            self.caption.setText(str(folder))
        elif snapshot:
            if snapshot.state != DRAFT:
                self.title.setText("Finalized close on file")
            else:
                self.title.setText("Checks complete. Draft saved." if checked else "Draft on file")
            self.caption.setText("Start in Bank. Statement coverage is incomplete."
                                 if self.incomplete_statement else "Start in Bank to check the statements on file.")
        else:
            self.title.setText("Start with the source folder")
            self.caption.setText("Choose the folder with this period’s bank statements, ledger, invoices, and contracts.")
        self.files.setVisible(snapshot is not None and folder is None)

    def load_snapshot(self, snapshot):
        accounts = {item.account_code: item for item in snapshot.reconciliation.coverage}
        self.incomplete_statement = any(
            coverage_text(accounts.get(statement.account_code), statement)[1].startswith("Missing")
            for statement in snapshot.reconciliation.statements
        ) or any(item.declared_row_count is not None and item.observed_row_count < item.declared_row_count
                 for item in accounts.values())

        while self.file_columns.count():
            row = self.file_columns.takeAt(0).widget()
            row.hide()
            row.deleteLater()
        self.files_heading.setText(f"Source files ({len(snapshot.intake_refs)})")
        self.no_files.setVisible(not snapshot.intake_refs)
        names = Counter(Path(ref.locator).name for ref in snapshot.intake_refs)
        for i, ref in enumerate(snapshot.intake_refs):
            basename = Path(ref.locator).name
            name = FilenameLabel(basename if names[basename] == 1 else ref.locator)
            item = FileLabel(name, ref.locator)
            item.setToolTip(ref.locator)
            item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.file_columns.addWidget(item, i // 2, i % 2)


class ExportPage(QWidget):
    def __init__(self, snapshot, coordinator, inspect, open_exceptions):
        super().__init__()
        self.is_draft = snapshot.state == DRAFT
        self.revision = snapshot.revision_id
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        canvas = QWidget(objectName="exportDetails")
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, canvas)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(GAP)

        self.preview = QWidget()
        preview_layout = QVBoxLayout(self.preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(SPACE)
        preview_layout.addWidget(heading("Report preview"))
        figures = snapshot.report_figures
        report = RecordList(
            "Report figures", ("Figure", "CAD", "Evidence"),
            [(f.label, *claim_cells(f)) for f in figures],
            [Record(f.id, f.label, f.refs, f.reason or f.status.capitalize()) for f in figures],
            coordinator, snapshot, inspect, (1,), empty="This revision has no report figures.", inline=False,
        )
        for index, figure in enumerate(figures):
            if figure.status == "unverified":
                set_cell_badge(report.grid.item(index, 2), "warning")
        self.report = report
        preview_layout.addWidget(report, 1)
        self.columns.addWidget(self.preview, 6)
        self.divider = rule(vertical=True)
        self.columns.addWidget(self.divider)

        self.review = QWidget()
        review_layout = QVBoxLayout(self.review)
        review_layout.setContentsMargins(0, 0, SPACE, 0)
        review_layout.setSpacing(SPACE)
        self.save_heading = heading("Ready to save")
        review_layout.addWidget(self.save_heading)
        review_layout.addWidget(label("Draft workbook and PDF" if snapshot.state == DRAFT else "Final workbook and PDF",
                                      strong=True))
        review_layout.addWidget(label("Both files use the same reviewed close.", muted=True))
        self.revision_details = Details(f"Reviewed revision\n{self.revision}")
        review_layout.addWidget(self.revision_details)
        review_layout.addWidget(rule())
        review_layout.addWidget(heading("Export files"))
        self.destination = label("Choose one folder when you export.", muted=True)
        self.workbook = label("Close workbook (.xlsx)")
        self.pdf = label("Vendor spend report (.pdf)")
        review_layout.addWidget(self.destination)
        self.folder = None
        self.open_folder = button("Open output folder", self.reveal_folder, icon_name="folder-open")
        self.open_folder.hide()
        review_layout.addWidget(FileLabel(self.workbook, "close.xlsx"))
        review_layout.addWidget(FileLabel(self.pdf, "report.pdf"))
        review_layout.addWidget(self.open_folder, alignment=Qt.AlignmentFlag.AlignRight)
        review_layout.addWidget(rule())
        review_layout.addWidget(heading("Evidence and sign-off"))
        outstanding, acknowledged = review_counts(snapshot)
        summary = badge(f"{outstanding} outstanding" if outstanding else "No outstanding exceptions",
                        "warning" if outstanding else "")
        review_layout.addWidget(summary, alignment=Qt.AlignmentFlag.AlignLeft)
        if acknowledged:
            review_layout.addWidget(badge(f"{acknowledged} acknowledged"), alignment=Qt.AlignmentFlag.AlignLeft)
        if snapshot.state == DRAFT and snapshot.exceptions:
            message = "You can save a draft now. Finalization requires acknowledgment and will disclose every evidence exception."
        elif snapshot.state == DRAFT:
            message = "Save a draft now or finalize the close to lock its figures."
        elif snapshot.exceptions:
            message = "The finalized close discloses the evidence exceptions."
        else:
            message = "The final figures are locked."
        self.signoff_prompt = message
        self.signoff_guidance = label(message, muted=True)
        review_layout.addWidget(self.signoff_guidance)
        if snapshot.exceptions:
            review_layout.addWidget(button("Review findings", open_exceptions, icon_name="file-search"),
                                    alignment=Qt.AlignmentFlag.AlignRight)
        review_layout.addStretch()
        self.columns.addWidget(self.review, 4)
        outer.addWidget(scrolled(canvas))

    def set_compact(self, compact):
        direction = QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
        if self.columns.direction() == direction:
            return
        self.columns.setDirection(direction)
        self.divider.setVisible(not compact)
        self.columns.removeWidget(self.review)
        self.columns.insertWidget(0 if compact else 2, self.review, 4)
        if compact and hasattr(self.report, "grid"):
            grid = self.report.grid
            sample_height = sum(grid.rowHeight(row) for row in range(min(4, grid.rowCount())))
            grid.setMinimumHeight(grid.horizontalHeader().sizeHint().height() + sample_height)
        elif hasattr(self.report, "grid"):
            self.report.grid.setMinimumHeight(0)

    def show_destination(self, destination: Path):
        self.save_heading.setText("Ready to save")
        self.signoff_guidance.setText(self.signoff_prompt)
        self.destination.setText(str(destination))
        self.destination.setToolTip(str(destination))
        self.revision_details.set_detail(f"Reviewed revision\n{self.revision}")
        self.workbook.setText("Close workbook (.xlsx)")
        self.pdf.setText("Vendor spend report (.pdf)")
        self.open_folder.hide()

    def show_exports(self, result):
        self.save_heading.setText("Files saved")
        if self.is_draft:
            self.signoff_guidance.setText("The draft is saved. Finalize when review and acknowledgments are complete.")
        self.folder = Path(result.workbook).parent
        self.destination.setText(str(self.folder))
        self.destination.setToolTip(str(self.folder))
        self.revision_details.set_detail(f"Reviewed revision\n{self.revision}\n\nOutput folder\n{self.folder}")
        self.workbook.setText(Path(result.workbook).name)
        self.pdf.setText(Path(result.pdf).name)
        self.workbook.setToolTip(str(result.workbook))
        self.pdf.setToolTip(str(result.pdf))
        self.open_folder.show()

    def reveal_folder(self):
        if self.folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))
