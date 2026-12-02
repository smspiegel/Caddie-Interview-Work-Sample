"""Documents and export views for a saved revision."""

from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QHeaderView, QVBoxLayout, QWidget

from ..contracts import DRAFT
from .review import Record, RecordList, claim_cells, coverage_text, review_counts
from .ui_kit import (
    GAP, SPACE, TONE_INK, Details, Disclosure, badge, button, heading, label, rule, scrolled, set_badge,
    set_cell_badge, status, status_label, table,
)


class DocumentsPage(QWidget):
    def __init__(self, open_bank):
        super().__init__(objectName="exportDetails")
        self.open_bank = open_bank
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(GAP)

        self.summary = QWidget(objectName="documentsIntro")
        text = QVBoxLayout(self.summary)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(SPACE)
        self.title = heading()
        self.caption = label(muted=True)
        text.addWidget(self.title)
        text.addWidget(self.caption)
        self.counts = QWidget()
        counts = QHBoxLayout(self.counts)
        counts.setContentsMargins(0, 0, 0, 0)
        counts.setSpacing(SPACE)
        self.outstanding = badge()
        self.acknowledged = badge()
        counts.addWidget(self.outstanding)
        counts.addWidget(self.acknowledged)
        counts.addStretch()
        text.addWidget(self.counts)
        self.details = Details()
        text.addWidget(self.details)

        self.files = QWidget()
        self.files_layout = QVBoxLayout(self.files)
        self.files_layout.setContentsMargins(0, 0, 0, 0)
        self.files_layout.setSpacing(GAP)
        self.follow_up = QWidget()
        self.follow_up_layout = QVBoxLayout(self.follow_up)
        self.follow_up_layout.setContentsMargins(0, 0, 0, 0)
        self.follow_up_layout.setSpacing(SPACE)
        self.files_layout.addWidget(self.follow_up)
        self.files_layout.addWidget(rule())
        self.inventory = Disclosure("File inventory")
        self.files_layout.addWidget(self.inventory, 1)
        self.grid = None
        layout.addWidget(self.files, 1)
        self.blank = QWidget()
        layout.addWidget(self.blank, 1)

    def set_state(self, folder, snapshot, checked):
        if folder:
            self.title.setText("Source folder selected")
            self.caption.setText(str(folder))
        elif snapshot:
            self.title.setText("Checks complete" if checked else "Saved close")
            self.caption.setText("Review the evidence gaps before finalizing. You can save a draft at any time."
                                 if checked else "Pick up the close and review the evidence on file.")
        else:
            self.title.setText("Start with the source folder")
            self.caption.setText("Choose the folder with this period’s bank statements, ledger, invoices, and contracts.")
        self.details.setVisible(bool(snapshot) and folder is None)
        self.counts.setVisible(bool(snapshot) and folder is None)
        has_files = snapshot is not None and folder is None
        self.files.setVisible(has_files)
        self.blank.setVisible(not has_files)

    def load_snapshot(self, snapshot):
        self.details.set_detail(f"Revision\n{snapshot.revision_id}")
        outstanding, acknowledged = review_counts(snapshot)
        set_badge(self.outstanding, f"{outstanding} outstanding" if outstanding else "No outstanding exceptions",
                  "warning" if outstanding else "")
        set_badge(self.acknowledged, f"{acknowledged} acknowledged" if acknowledged else "")
        for index in range(self.follow_up_layout.count() - 1, -1, -1):
            item = self.follow_up_layout.takeAt(index)
            item.widget().deleteLater()

        linked = Counter(ref.source_id for issue in snapshot.exceptions for ref in set(issue.refs))
        accounts = {item.account_code: item for item in snapshot.reconciliation.coverage}
        coverage = {}
        for statement in snapshot.reconciliation.statements:
            info = coverage_text(accounts.get(statement.account_code), statement)
            coverage[statement.source.source_id] = info
            account = accounts.get(statement.account_code)
            if info[1].startswith("Missing") or (
                account and account.declared_row_count is not None
                and account.observed_row_count < account.declared_row_count
            ):
                item = QWidget()
                item_layout = QVBoxLayout(item)
                item_layout.setContentsMargins(0, 0, 0, 0)
                item_layout.setSpacing(4)
                item_layout.addWidget(label(f"Bank account {statement.account_code}", strong=True))
                gap = status_label()
                status(gap, info[1] if info[1].startswith("Missing") else "Statement transactions are incomplete", "warning")
                item_layout.addWidget(gap)
                item_layout.addWidget(label(info[0], muted=True))
                item_layout.addWidget(button("Review statement",
                                             lambda _checked=False, code=statement.account_code: self.open_bank(code),
                                             quiet=True, glyph="review"), alignment=Qt.AlignmentFlag.AlignLeft)
                self.follow_up_layout.addWidget(item)
        self.follow_up.setVisible(bool(self.follow_up_layout.count()))

        if self.grid is not None:
            self.inventory.body.removeWidget(self.grid)
            self.grid.deleteLater()

        count = len(snapshot.intake_refs)
        self.inventory.toggle.setText(f"File inventory ({count})")
        rows = []
        names = Counter(Path(ref.locator).name for ref in snapshot.intake_refs)
        for ref in snapshot.intake_refs:
            counts, pages = coverage.get(ref.source_id, ("", ""))
            evidence = "\n".join(part for part in (pages, counts) if part)
            if not evidence and linked[ref.source_id]:
                evidence = "Referenced by an exception"
            name = Path(ref.locator).name
            rows.append((name if names[name] == 1 else ref.locator, evidence or "Source on file"))
        self.grid = table("Source files from the reviewed revision", ("File", "Evidence"), rows)
        for row, ref in enumerate(snapshot.intake_refs):
            self.grid.item(row, 0).setToolTip(ref.locator)
            if coverage.get(ref.source_id, ("", ""))[1].startswith("Missing"):
                self.grid.item(row, 1).setForeground(QColor(TONE_INK["warning"]))
        self.grid.setObjectName("packetFiles")
        self.grid.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.inventory.body.addWidget(self.grid, 1)
        self.inventory.set_expanded(False)


class ExportPage(QWidget):
    def __init__(self, snapshot, coordinator, inspect, open_exceptions):
        super().__init__()
        self.is_draft = snapshot.state == DRAFT
        self.revision = snapshot.revision_id
        self.requested_destination = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        canvas = QWidget(objectName="exportDetails")
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, canvas)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(GAP)

        self.preview = QWidget()
        preview_layout = QVBoxLayout(self.preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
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
        self.output_location = label("Saved in the reviewed revision’s subfolder.", muted=True)
        self.output_location.hide()
        self.workbook = label("Close workbook (.xlsx)")
        self.pdf = label("Vendor spend report (.pdf)")
        for item in (self.destination, self.output_location):
            review_layout.addWidget(item)
        self.folder = None
        self.open_folder = button("Open output folder", self.reveal_folder, quiet=True, glyph="folder")
        self.open_folder.hide()
        review_layout.addWidget(self.open_folder, alignment=Qt.AlignmentFlag.AlignLeft)
        review_layout.addWidget(self.workbook)
        review_layout.addWidget(self.pdf)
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
            review_layout.addWidget(button("Review exceptions", open_exceptions, quiet=True, glyph="review"),
                                    alignment=Qt.AlignmentFlag.AlignLeft)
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
        self.preview.setMinimumHeight(320 if compact else 0)

    def show_destination(self, destination: Path):
        self.save_heading.setText("Ready to save")
        self.signoff_guidance.setText(self.signoff_prompt)
        self.requested_destination = destination
        self.destination.setText(str(destination))
        self.destination.setToolTip(str(destination))
        self.output_location.hide()
        self.revision_details.set_detail(f"Reviewed revision\n{self.revision}")
        self.workbook.setText("Close workbook (.xlsx)")
        self.pdf.setText("Vendor spend report (.pdf)")
        self.open_folder.hide()

    def show_exports(self, result):
        self.save_heading.setText("Files saved")
        if self.is_draft:
            self.signoff_guidance.setText("The draft is saved. Finalize when review and acknowledgments are complete.")
        self.folder = Path(result.workbook).parent
        visible_location = self.requested_destination or self.folder
        self.destination.setText(str(visible_location))
        self.destination.setToolTip(str(visible_location))
        self.output_location.setVisible(self.folder != visible_location)
        self.revision_details.set_detail(f"Reviewed revision\n{self.revision}\n\nOutput folder\n{self.folder}")
        self.workbook.setText(Path(result.workbook).name)
        self.pdf.setText(Path(result.pdf).name)
        self.workbook.setToolTip(str(result.workbook))
        self.pdf.setToolTip(str(result.pdf))
        self.open_folder.show()

    def reveal_folder(self):
        if self.folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))
