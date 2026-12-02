from datetime import date

from caddie_interview import intake
from caddie_interview.contracts import Claim, IntakeResult, Scope, SourceRef
from caddie_interview.coordinator import Coordinator
from caddie_interview.workspace import Workspace
from tests.fixtures import SCOPE, gl_line, invoice, source


def _issued_invoice(number, issued_on, subtotal, hst):
    document = source(f"invoices/{number}.pdf", content=number.encode())
    refs = (SourceRef(document.id, "page 1"),)
    return document, invoice(
        id=f"invoice:{number}", invoice_number=number, invoice_date=issued_on, lines=(),
        subtotal=Claim(f"{number}:subtotal", subtotal, "verified", refs),
        hst=Claim(f"{number}:hst", hst, "verified", refs),
        other_tax=Claim(f"{number}:other-tax", 0, "verified", refs),
        gross_total=Claim(f"{number}:gross", subtotal + hst, "verified", refs),
    )


def _journal(ledger, journal_id, kind, posted_on, memo, entries):
    return tuple(
        gl_line(
            id=f"{journal_id}:{index}", journal_id=journal_id, source_code=kind,
            posting_date=posted_on, memo=memo, account_code=code, account_name=name,
            debit_cents=debit, credit_cents=credit,
            source=SourceRef(ledger.id, f"General ledger!A{index + 7}"),
        )
        for index, (code, name, debit, credit) in enumerate(entries)
    )


def test_unpaid_invoice_carries_forward_and_october_payment_only_reduces_payable(tmp_path, monkeypatch):
    september_pdf, september_invoice = _issued_invoice("INV-100", date(2026, 9, 28), 10_000, 1_300)
    september_gl = source("GL_Export_Sep2026.xlsx", "gl", b"September ledger")
    september_booking = _journal(
        september_gl, "JE-1", "AP", september_invoice.invoice_date, "Invoice INV-100",
        (("6100", "Supplies", 10_000, 0), ("1300", "HST recoverable", 1_300, 0),
         ("2000", "Accounts payable", 0, 11_300)),
    )
    october = Scope(SCOPE.clinic_id, "2026-10")
    october_pdf, october_invoice = _issued_invoice("INV-200", date(2026, 10, 12), 5_600, 728)
    october_gl = source("GL_Export_Oct2026.xlsx", "gl", b"October ledger")
    payment_date = date(2026, 10, 6)
    october_payment = _journal(
        october_gl, "JE-2", "PMT", payment_date, "EFT, invoice INV-100",
        (("2000", "Accounts payable", 4_000, 0), ("1000", "Operating bank account", 0, 4_000)),
    )
    packets = {
        SCOPE: IntakeResult(
            SCOPE, (september_pdf, september_gl), gl_lines=september_booking, invoices=(september_invoice,),
        ),
        october: IntakeResult(
            october, (october_pdf, october_gl), gl_lines=october_payment, invoices=(october_invoice,),
        ),
    }
    monkeypatch.setattr(intake, "load", lambda folder, scope, **kwargs: packets[scope])
    database = tmp_path / "close.sqlite"
    coordinator = Coordinator(Workspace(database))

    september_draft = coordinator.run(tmp_path, SCOPE)
    september = coordinator.finalize(SCOPE, "Dana", tuple(item.id for item in september_draft.exceptions))
    assert [(item.invoice_number, item.outstanding_cents) for item in september.ending_payables] == [
        ("INV-100", 11_300),
    ]

    workspace = Workspace(database)
    october_draft = Coordinator(workspace).run(tmp_path, october)
    assert october_draft.opening_payables == september.ending_payables
    payable = october_draft.opening_payables[0]
    remaining = next(item for item in october_draft.ending_payables if item.id == payable.id)
    assert remaining.outstanding_cents == 7_300
    carried_row = next(row for row in october_draft.register if row.id == payable.id)
    assert carried_row.paid.value == 4_000
    assert [(item.payable_id, item.date, item.amount_cents) for item in carried_row.allocations] == [
        (payable.id, payment_date, 4_000),
    ]
    invoiced = next(figure for figure in october_draft.report_figures if figure.id == "invoiced")
    assert invoiced.value == 5_600
    assert invoiced.claim_ids == (october_invoice.subtotal.id,)
    assert workspace.revision(SCOPE, september.revision_id) == september
