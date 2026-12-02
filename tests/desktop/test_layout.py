"""Drive a different month through the desktop with data from shared builders."""

from dataclasses import replace
from datetime import UTC, date, datetime
from io import BytesIO

import pytest
from PySide6.QtWidgets import QComboBox, QFileDialog, QLabel, QLineEdit, QPushButton, QTableWidget
from reportlab.pdfgen.canvas import Canvas

from caddie_interview.contracts import (
    BankResult, Claim, ContractComparison, Coverage, Decision, ExceptionItem, RegisterRow, ReportFigure,
    Scope, SourceRef,
)
from tests.desktop.test_workflow import FixtureCoordinator, qt, wait_until
from tests.fixtures import contract_version, revision, source, statement


OCTOBER = Scope("lakeshore", "2026-10")


def fixture_pdf(title, *lines):
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=(370, 470))
    canvas.setFont("Helvetica-Bold", 17)
    canvas.drawString(24, 432, title)
    canvas.setFont("Helvetica", 12)
    for index, line in enumerate(lines):
        canvas.drawString(24, 392 - 24 * index, line)
    canvas.save()
    return buffer.getvalue()


def october_close():
    bank = source("bank_statements/oct-operating.pdf", "statement",
                  fixture_pdf("Operating statement", "Account 2400 | October 2026", "Page 1 of 3"))
    inv = source("invoices/oct-harbor.pdf", "invoice",
                 fixture_pdf("Harbor Sterilization", "Invoice HS-17", "Printed total covered"))
    juniper = source("invoices/oct-juniper.pdf", "invoice",
                     fixture_pdf("Juniper Supply", "Invoice JS-18", "Total $95.00 CAD"))
    agreement = source("contracts/oct-birch.pdf", "contract",
                       fixture_pdf("Birch Linen Service", "Signed agreement", "Approved rate $220.00 CAD"))
    bank_ref = SourceRef(bank.id, "page 1")
    image_ref = SourceRef(inv.id, "page 1, totals area")
    juniper_ref = SourceRef(juniper.id, "page 1, total")
    agreement_ref = SourceRef(agreement.id, "page 1, approved rate")
    unresolved = ExceptionItem("oct:scan", "bill:17", "invoice-total-obscured",
                               "Printed total is covered", (image_ref,))
    acknowledged = ExceptionItem("oct:bank", "2400", "statement_incomplete",
                                 "Statement page 2 is missing", (bank_ref,))
    amount = Claim("calc", 17050, "verified", (image_ref,))
    row = RegisterRow(
        "bill:17", "Harbor Sterilization", "HS-17", "invoice:17", None, date(2026, 10, 10),
        "Supplies", printed_gross=Claim("gross", None, "unverified", (image_ref,),
                                        "Printed total is covered"),
        calculated_subtotal=amount, paid=Claim("paid", 17050, "unverified", (bank_ref,)),
        refs=(image_ref, bank_ref),
    )
    clean_amount = Claim("juniper-gross", 9500, "verified", (juniper_ref,))
    clean = RegisterRow("bill:18", "Juniper Supply", "JS-18", "invoice:18", None, date(2026, 10, 11),
                        "Supplies", printed_gross=clean_amount, paid=clean_amount, refs=(juniper_ref,))
    stmt = statement(account_code="2400", period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
                     observed_pages=(1, 3), declared_page_count=3, declared_transaction_count=12,
                     source=bank_ref)
    version = contract_version(vendor="Birch Linen Service", rate_cents=22000, source=agreement_ref)
    comparison = ContractComparison(
        version.vendor, version.version_id, version.rate_cents, "invoice:birch",
        Claim("birch-invoiced", 22000, "verified", (agreement_ref,)),
        Claim("birch-variance", 0, "verified", (agreement_ref,)), (agreement_ref,),
    )
    sources = (bank, inv, juniper, agreement)
    snapshot = revision(
        scope=OCTOBER, revision_id="october-reviewed-17", opening_payables=(),
        intake_refs=tuple(SourceRef(file.id, file.relative_path) for file in sources),
        reconciliation=BankResult(coverage=(Coverage("2400", 8, 12, (2,)),), statements=(stmt,)),
        register=(row, clean), exceptions=(unresolved, acknowledged),
        contract_comparisons=(comparison,), contracts=(version,),
        decisions=(Decision(acknowledged.id, "acknowledge", "Dana", datetime(2026, 11, 1, tzinfo=UTC),
                            "Awaiting a complete statement", (bank_ref,)),),
        report_figures=(ReportFigure("invoiced", "October invoiced spend", 17050, "verified", (), (image_ref,)),),
    )
    return snapshot, sources


def texts(parent):
    return "\n".join(label.text() for label in parent.findChildren(QLabel) if label.isVisible())


def test_second_month_documents_show_files_and_check_result(qt, tmp_path, monkeypatch):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot = None
    window = CloseWindow(coordinator, OCTOBER)
    window.show()
    assert window.primary.text() == "Choose folder…"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    window.primary.click()
    coordinator.snapshot, _ = october_close()
    window.primary.click()
    wait_until(lambda: window.job is None)
    assert window.pages.currentIndex() == 0
    entries = texts(window.documents.files)
    assert "oct-operating.pdf" in entries and "oct-harbor.pdf" in entries
    assert "Source files (4)" in entries
    assert "Missing page 2" not in entries and "8 of 12" not in entries
    assert window.documents.title.text() == "Checks complete. Draft saved."
    assert "outstanding" not in texts(window.sidebar)
    assert window.primary.text() == "Review bank"
    window.close()


def test_second_month_selected_record_and_clean_section(qt):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.resize(1300, 800)
    window.show()
    assert window.primary.text() == "Review bank"
    window.primary.click()
    wait_until(lambda: window.job is None)
    tabs = window.pages.currentWidget()
    tabs.setCurrentIndex(1)
    page = tabs.currentWidget()
    grid = page.findChild(QTableWidget)
    grid.setCurrentCell(0, 0)
    qt.processEvents()
    current = texts(page)
    assert "Harbor Sterilization" in current
    assert "oct-harbor.pdf" in page.findChild(QComboBox).currentText()
    assert "Unavailable" in current and "$170.50" in current and "Unverified" in current
    assert window.primary.property("primary") is False
    page.flagged.click()
    assert page.flagged.isChecked() and grid.isRowHidden(1)
    page.flagged.click()
    assert not page.flagged.isChecked() and not grid.isRowHidden(1)
    grid.setCurrentCell(1, 0)
    qt.processEvents()
    assert "Juniper Supply" in texts(page)
    assert "No exceptions for this record" in texts(page)
    assert window.primary.property("primary") is True
    window.resize(760, 720)
    qt.processEvents()
    opener = page.findChild(QPushButton, "openRecord")
    assert opener.isVisible() and opener.isEnabled()
    assert "Juniper Supply" not in texts(page)
    window.activateWindow()
    grid.setFocus()
    wait_until(grid.hasFocus)
    QTest.keyClick(grid, Qt.Key.Key_Return)
    qt.processEvents()
    assert "Juniper Supply" in texts(page)
    assert "$95.00" in texts(page) and "Verified" in texts(page)
    back = next(button for button in page.findChildren(QPushButton)
                if button.isVisible() and button.text() == "Back to records")
    wait_until(lambda: window.focusWidget() is back)
    QTest.keyClick(back, Qt.Key.Key_Space)
    wait_until(lambda: grid.isVisible() and window.focusWidget() is grid)
    window.close()


def test_second_month_export_counts_acknowledged_gaps_and_uses_one_destination(qt, tmp_path, monkeypatch):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.show()
    window.primary.click()
    wait_until(lambda: window.job is None)
    window.export_nav.click()
    review = window.pages.currentWidget()
    summary = texts(review)
    assert "Export files" in summary
    assert "1 open" in summary and "1 acknowledged" in summary
    assert "draft" in summary and "disclose" in summary
    assert "october-reviewed-17" not in summary
    assert all(button.text() != "Details" for button in review.findChildren(QPushButton))
    opened = next(widget for widget in review.findChildren(QLabel) if widget.text() == "1 open")
    acknowledged = next(widget for widget in review.findChildren(QLabel) if widget.text() == "1 acknowledged")
    assert opened.y() == acknowledged.y()
    assert acknowledged.property("tone") == "acknowledged"
    destinations = []

    def pick(*args):
        destinations.append(args)
        return str(tmp_path)

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", pick)
    window.primary.click()
    wait_until(lambda: window.job is None)
    output = texts(review)
    assert "Files saved" in output and "Export files" not in output
    assert len(destinations) == 1
    assert str(tmp_path) in output and "close.xlsx" in output and "close.pdf" in output
    assert coordinator.calls[-1] == ("export", OCTOBER, "october-reviewed-17", tmp_path)
    window.close()


def test_checks_failure_keeps_folder_and_can_retry(qt, tmp_path, monkeypatch):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot = None
    run = coordinator.run
    attempts = []

    def flaky(folder, scope, *, progress=None):
        attempts.append(folder)
        if len(attempts) == 1:
            raise OSError("The source folder was temporarily unavailable.")
        return run(folder, scope)

    coordinator.run = flaky
    window = CloseWindow(coordinator, OCTOBER)
    window.show()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    window.primary.click()
    window.primary.click()
    wait_until(lambda: window.job is None)
    assert "Run checks failed" in window.status.text()
    assert "temporarily unavailable" not in window.status.text()
    window.feedback_details.toggle.click()
    assert "temporarily unavailable" in texts(window.feedback_details)
    window.feedback_details.toggle.click()
    assert str(tmp_path) in texts(window.documents.summary)
    assert window.primary.text() == "Run checks" and window.primary.isEnabled()
    coordinator.snapshot, _ = october_close()
    retry = window.findChild(QPushButton, "retryFailedAction")
    assert retry.isVisible() and retry.parentWidget() is window.status.parentWidget()
    assert not window.primary.isVisible()
    assert window.status.width() >= window.status.fontMetrics().horizontalAdvance("Run checks failed.")
    retry.click()
    wait_until(lambda: window.job is None)
    assert window.primary.text() == "Review bank"
    assert window.documents.title.text() == "Checks complete. Draft saved."
    assert not retry.isVisible()
    assert attempts == [tmp_path, tmp_path]
    window.close()


@pytest.mark.parametrize("point_size", [12, 17])
def test_typography_roles_match_across_desktop_pages(qt, point_size):
    from PySide6.QtGui import QFont

    from caddie_interview.desktop import CloseWindow

    original = qt.font()
    font = QFont(original)
    font.setPointSize(point_size)
    qt.setFont(font)
    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.resize(1760, 850)
    window.show()
    try:
        title_size = window.heading.font().pointSizeF()
        assert window.heading.property("typeRole") == "title"
        assert title_size > point_size
        assert window.documents.title.property("typeRole") == "section"
        section_size = window.documents.title.font().pointSizeF()
        assert point_size < section_size < title_size
        window.primary.click()
        wait_until(lambda: window.job is None)
        tabs = window.pages.widget(1)
        tabs.setCurrentIndex(1)
        grid = tabs.currentWidget().findChild(QTableWidget)
        grid.setCurrentCell(0, 0)
        qt.processEvents()
        inspector = tabs.currentWidget()
        claim_state = next(x for x in tabs.currentWidget().findChildren(QLabel)
                           if x.isVisible() and x.text() == "Unverified")
        assert claim_state.font().pointSizeF() == point_size
        record_headings = [x for x in inspector.findChildren(QLabel)
                           if x.isVisible() and x.property("typeRole") == "section"]
        assert len(record_headings) >= 3
        assert {x.font().pointSizeF() for x in record_headings} == {section_size}
        window.export_nav.click()
        qt.processEvents()
        sections = [x for x in window.export_page.findChildren(QLabel)
                    if x.isVisible() and x.property("typeRole") == "section"]
        assert len(sections) >= 3
        assert {x.font().pointSizeF() for x in sections} == {section_size}
        assert window.heading.font().pointSizeF() == title_size
        controls = (*window.navigation, window.primary, tabs.tabBar(), grid.horizontalHeader(), claim_state,
                    inspector.findChild(QComboBox), inspector.findChild(QLineEdit))
        assert {x.font().pointSizeF() for x in controls} == {point_size}
        assert {x.font().family() for x in (*controls, *sections, window.heading)} == {window.font().family()}
    finally:
        window.close()
        qt.setFont(original)


def test_offline_demo_resolves_real_hedvig_glyphs_and_keeps_native_fallback(qt, monkeypatch):
    from PySide6.QtGui import QFontInfo, QRawFont

    from caddie_interview.desktop import CloseWindow
    from caddie_interview.desktop import ui_kit

    window = CloseWindow(FixtureCoordinator(), OCTOBER)
    window.ensurePolished()
    for item in (window.heading, window.primary, window.breadcrumb):
        assert QFontInfo(item.font()).family() == "Hedvig Letters Sans"
        assert QRawFont.fromFont(item.font()).familyName() == "Hedvig Letters Sans"
    window.close()
    monkeypatch.setattr(ui_kit, "hedvig_available", lambda: False)
    assert ui_kit.base_font().family() == qt.font().family()


def test_invoice_discrepancy_offers_payment_review_and_shows_calculated_gross(qt):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    snapshot, _ = october_close()
    invoice = snapshot.register[0]
    calculated = Claim("oct-calculated-gross", 19267, "unverified", invoice.refs,
                       "Calculated from available invoice evidence")
    reason = "Payment differs from the booked total"
    coordinator.snapshot = replace(
        snapshot, register=(replace(invoice, calculated_gross=calculated), *snapshot.register[1:]),
        exceptions=(ExceptionItem("pay-gap", invoice.id, "payment-vs-booked", reason, invoice.refs),),
    )
    window = CloseWindow(coordinator, OCTOBER)
    window.resize(1280, 800)
    window.show()
    window.primary.click()
    wait_until(lambda: window.job is None)
    tabs = window.pages.currentWidget()
    tabs.setCurrentIndex(1)
    page = tabs.currentWidget()
    page.findChild(QTableWidget).setCurrentCell(0, 0)
    qt.processEvents()
    content = texts(page)
    assert "Calculated gross" in content and "$192.67" in content
    state = next(label for label in page.findChildren(QLabel)
                 if label.accessibleName() == "Calculated gross evidence status")
    assert state.text() == "Unverified"
    actions = [button.text() for button in page.findChildren(QPushButton) if button.isVisible()]
    assert "Review payment…" in actions
    assert "Attach invoice…" not in actions
    window.close()


def test_complete_statement_with_reconciliation_gap_offers_review(qt):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    snapshot, _ = october_close()
    bank = snapshot.reconciliation
    statement = replace(bank.statements[0], observed_pages=(1, 2, 3))
    coverage = replace(bank.coverage[0], observed_row_count=12, missing_pages=())
    issue = ExceptionItem("bank-variance", statement.source.source_id, "balance_arithmetic",
                          "Opening and closing balances do not reconcile.", (statement.source,))
    coordinator.snapshot = replace(snapshot, reconciliation=replace(bank, coverage=(coverage,), statements=(statement,)),
                                   exceptions=(issue,), decisions=())
    window = CloseWindow(coordinator, OCTOBER)
    window.resize(1280, 800)
    window.show()
    window.primary.click()
    wait_until(lambda: window.job is None)
    tabs = window.pages.currentWidget()
    tabs.setCurrentIndex(0)
    page = tabs.currentWidget()
    page.findChild(QTableWidget).setCurrentCell(0, 0)
    qt.processEvents()
    actions = [button.text() for button in page.findChildren(QPushButton) if button.isVisible()]
    assert issue.message in texts(page)
    assert "Review reconciliation…" in actions
    assert "Attach complete statement…" not in actions
    window.close()


def test_documents_points_to_bank_without_showing_evidence_details(qt):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.show()
    try:
        documents = window.documents
        assert "Start in Bank. Statement coverage is incomplete." in texts(documents.summary)
        assert "october-reviewed-17" not in texts(documents)
        assert "oct-operating.pdf" in texts(documents)
        window.primary.click()
        wait_until(lambda: window.job is None)
        tabs = window.pages.currentWidget()
        assert tabs.tabText(tabs.currentIndex()) == "Bank"
    finally:
        window.close()


def test_large_text_compact_invoice_switch_keeps_the_record_action_visible(qt, request):
    from PySide6.QtGui import QFont

    from caddie_interview.desktop import CloseWindow

    original = qt.font()
    request.addfinalizer(lambda: qt.setFont(original))
    font = QFont(original)
    font.setPointSize(17)
    qt.setFont(font)
    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.resize(760, 760)
    window.show()
    try:
        window.primary.click()
        wait_until(lambda: window.job is None)
        tabs = window.pages.currentWidget()
        tabs.setCurrentIndex(1)
        page = tabs.currentWidget()
        page.grid.setCurrentCell(0, 0)
        page.opener.click()
        qt.processEvents()
        inspector = page.inspector
        assert inspector.amounts_chip.isVisible() and inspector.amounts_chip.isChecked()
        assert inspector.facts_pane.isVisible() and not inspector.evidence_pane.isVisible()
        assert inspector.record_action.isVisible()
        inspector.document_chip.click()
        assert inspector.evidence_pane.isVisible() and not inspector.facts_pane.isVisible()
        assert inspector.record_action.isVisible()
        assert "Harbor Sterilization" in texts(inspector)
    finally:
        window.close()


def test_workpaper_palette_meets_text_contrast():
    from caddie_interview.desktop.ui_kit import (
        ACCENT, BORDER, CANVAS, FOCUS, INK, MUTED, QUIET_HOVER, SELECTION, SURFACE, TONE_FILL, TONE_INK,
    )

    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))

    def contrast(foreground, background):
        low, high = sorted((luminance(foreground), luminance(background)))
        return (high + 0.05) / (low + 0.05)

    pairs = [
        (INK, CANVAS), (INK, SURFACE), (MUTED, CANVAS), (MUTED, SURFACE), (MUTED, QUIET_HOVER),
        (ACCENT, SELECTION), (SURFACE, ACCENT),
    ]
    pairs.extend((ink, TONE_FILL[tone]) for tone, ink in TONE_INK.items())
    pairs.extend((ink, CANVAS) for ink in TONE_INK.values())
    assert all(contrast(*colors) >= 4.5 for colors in pairs)
    assert contrast(FOCUS, SURFACE) >= 3 and contrast(FOCUS, SELECTION) >= 3
    assert contrast(BORDER, SURFACE) >= 3 and contrast(BORDER, CANVAS) >= 3


def test_invoice_gap_skip_then_acknowledge_preserves_unverified_claim(qt):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QLineEdit

    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.show()
    window.primary.click()
    wait_until(lambda: window.job is None)
    tabs = window.pages.currentWidget()
    tabs.setCurrentIndex(1)
    page = tabs.currentWidget()
    page.select_record("bill:17")
    qt.processEvents()
    skip = next(b for b in page.inspector.findChildren(QPushButton) if b.text() == "Skip for now")
    skip.click()
    assert page.grid.item(0, 2).text() == "Skipped"
    assert coordinator.calls == []
    page.select_record("bill:17")
    qt.processEvents()
    acknowledge = next(b for b in page.inspector.findChildren(QPushButton) if b.text() == "Acknowledge gap…")

    def fill():
        dialog = qt.activeModalWidget()
        fields = dialog.findChildren(QLineEdit)
        assert len(fields) == 1
        fields[0].setText("Clearer copy requested")
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "Acknowledge gap").click()

    QTimer.singleShot(0, fill)
    acknowledge.click()
    wait_until(lambda: window.job is None)
    decision = coordinator.calls[-1][2]
    assert decision.subject_id == "oct:scan" and decision.action == "acknowledge"
    assert decision.reviewer == "Dana"
    assert decision.reason == "Clearer copy requested"
    assert coordinator.snapshot.register[0].printed_gross.status == "unverified"
    page = window.pages.currentWidget().currentWidget()
    assert page.grid.item(0, 2).text() == "Acknowledged"
    printed_status = next(label for label in page.inspector.findChildren(QLabel)
                          if label.accessibleName() == "Printed total evidence status")
    assert printed_status.text() == "Unverified"
    window.close()


def test_statement_finding_title_and_unavailable_coverage():
    from caddie_interview.desktop.review import coverage_text, finding_text

    snapshot, _ = october_close()
    finding = ExceptionItem("coverage", "2400", "statement_incomplete", "Missing page 2", ())
    assert finding_text(snapshot, finding) == "Bank statement incomplete"
    assert coverage_text(None, None)[1] == "Page count unavailable"


def test_workflow_buttons_have_semantic_roles(qt):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot = None
    window = CloseWindow(coordinator, OCTOBER)
    try:
        assert window.primary.property("actionRole") == "blue"
        assert window.retry.property("actionRole") == "red"
    finally:
        window.close()


def test_documents_uses_equal_columns_and_wraps_long_filenames(qt):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    snapshot, _ = october_close()
    long_name = "bank_statement_for_account_2400_from_october_with_a_very_long_original_filename.pdf"
    refs = (SourceRef("long-file", long_name), *snapshot.intake_refs)
    coordinator.snapshot = replace(snapshot, intake_refs=refs)
    window = CloseWindow(coordinator, OCTOBER)
    window.resize(760, 760)
    window.show()
    try:
        qt.processEvents()
        columns = window.documents.file_columns
        first = columns.itemAtPosition(0, 0).widget()
        second = columns.itemAtPosition(0, 1).widget()
        assert abs(first.width() - second.width()) <= 1
        filename = next(item for item in first.findChildren(QLabel) if item.text() == long_name)
        layout, height = filename.filename_layout(filename.width())
        assert layout.lineCount() > 1
        assert filename.height() >= height
        assert filename.width() <= first.width()
        last = layout.lineAt(layout.lineCount() - 1)
        assert layout.text()[:last.textStart() + last.textLength()].replace("\u200b", "") == long_name
    finally:
        window.close()


def test_statement_extraction_checks_saved_rows_against_source(qt, tmp_path):
    from caddie_interview.contracts import BankLine
    from caddie_interview.coordinator import Coordinator
    from caddie_interview.desktop.review import StatementExtraction
    from caddie_interview.workspace import Workspace

    snapshot, sources = october_close()
    captured = snapshot.reconciliation.statements[0]
    line = BankLine("oct:row", date(2026, 10, 4), "Clinic deposit", 418000, None,
                    SourceRef(captured.source.source_id, "page 1, line 4"))
    workspace = Workspace(tmp_path / "close.sqlite")
    workspace.save(snapshot, sources)
    dialog = StatementExtraction(Coordinator(workspace), replace(captured, rows=(line,)), "oct-operating.pdf")
    grid = dialog.findChild(QTableWidget, "statementTransactions")
    assert grid.rowCount() == 1
    assert [grid.item(0, col).text() for col in range(grid.columnCount())] == [
        "2026-10-04", "Clinic deposit", "$4,180.00", "Unavailable", "Page 1",
    ]
    assert grid.item(0, 4).toolTip() == "page 1, line 4"
    from PySide6.QtPdfWidgets import QPdfView
    assert dialog.findChild(QPdfView).document().pageCount() == 1


def test_selecting_bank_account_does_not_open_a_source_window(qt, tmp_path):
    from caddie_interview.coordinator import Coordinator
    from caddie_interview.desktop import CloseWindow
    from caddie_interview.workspace import Workspace

    snapshot, sources = october_close()
    workspace = Workspace(tmp_path / "close.sqlite")
    workspace.save(snapshot, sources)
    window = CloseWindow(Coordinator(workspace), OCTOBER)
    window.resize(1220, 790)
    window.show()
    try:
        window.open_review_section(0, "2400")
        qt.processEvents()
        inspector = window.pages.currentWidget().currentWidget().inspector
        assert any(b.text() == "Check extraction…" and b.isVisible()
                   for b in inspector.findChildren(QPushButton))
        assert not any(widget.isVisible() and isinstance(widget, QPushButton)
                       and widget.text() == "Open source…" for widget in qt.topLevelWidgets())
    finally:
        window.close()


def test_record_amounts_disclosure_fits_rows_without_nested_scroll(qt):
    from PySide6.QtWidgets import QScrollArea

    from caddie_interview.desktop.review import RecordDialog
    from caddie_interview.desktop.ui_kit import Disclosure

    coordinator = FixtureCoordinator()
    snapshot, _ = october_close()
    statement = snapshot.reconciliation.statements[0]
    dialog = RecordDialog(coordinator, snapshot, "2400", "Bank account 2400", (statement.source,),
                          facts=(("Opening balance", statement.opening_balance),
                                 ("Closing balance", statement.closing_balance)),
                          details="Missing page 2")
    dialog.show()
    try:
        amounts = next(section for section in dialog.findChildren(Disclosure)
                       if section.toggle.text() == "Amounts and verification")
        amounts.set_expanded(True)
        qt.processEvents()
        assert not amounts.findChildren(QScrollArea)
        panel = amounts.body.itemAt(0).widget()
        assert panel.objectName() != "inspectorBody"
        assert panel.height() == panel.sizeHint().height()
    finally:
        dialog.close()


def test_primary_guides_review_in_order_with_open_findings(qt):
    from caddie_interview.desktop import CloseWindow

    coordinator = FixtureCoordinator()
    coordinator.snapshot, _ = october_close()
    window = CloseWindow(coordinator, OCTOBER)
    window.show()
    try:
        window.primary.click()
        wait_until(lambda: window.job is None)
        tabs = window.pages.currentWidget()
        for position, (section, action) in enumerate((
            ("Bank", "Review invoices"), ("Invoices", "Review contracts"),
            ("Contracts", "Review findings"), ("Findings", "Continue to export"),
        ), start=1):
            assert tabs.tabText(tabs.currentIndex()) == section
            assert window.navigation[position].isChecked()
            assert window.navigation[position].visited
            assert window.navigation[position].links == (True, False)
            assert window.primary.text() == action
            window.primary.click()
        assert window.pages.currentIndex() == 2
        assert window.primary.text() == "Export draft…"
        assert window.export_nav.isChecked()
        assert all(stop.visited for stop in window.navigation)
        window.navigation[1].click()
        assert window.pages.currentWidget().currentIndex() == 0
        assert window.navigation[1].isChecked() and window.export_nav.visited
        assert coordinator.calls == []
    finally:
        window.close()


def test_short_table_fits_visible_rows_after_filtering(qt):
    from caddie_interview.desktop.ui_kit import table

    grid = table("Filtered accounts", ("Account", "Status"),
                 [(str(i), "Needs review") for i in range(6)], fit=True)
    for row in range(4):
        grid.setRowHidden(row, True)
    grid.fit_rows()
    grid.resize(520, 400)
    grid.show()
    try:
        qt.processEvents()
        required = grid.horizontalHeader().height() + grid.rowHeight(4) + grid.rowHeight(5)
        assert grid.minimumHeight() >= required
        assert grid.viewport().height() >= grid.rowHeight(4) + grid.rowHeight(5)
        assert grid.verticalScrollBar().maximum() == 0
    finally:
        grid.close()
