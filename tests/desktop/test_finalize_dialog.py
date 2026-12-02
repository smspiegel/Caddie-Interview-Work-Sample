from dataclasses import replace
from datetime import UTC, datetime

from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit

from caddie_interview.contracts import Decision
from caddie_interview.desktop.review import FinalizeDialog
from tests.desktop.test_workflow import ISSUE, qt
from tests.fixtures import revision


def test_finalize_separates_saved_acknowledgments_from_findings_to_confirm(qt):
    prior = replace(ISSUE, id="internal-prior-id", message="Missing contract amendment", code="contract-unreadable")
    current = replace(ISSUE, id="internal-open-id")
    acknowledged = Decision(prior.id, "acknowledge", "Dana", datetime.now(UTC), "Reviewed the gap")
    snapshot = revision(exceptions=(prior, current), decisions=(acknowledged,))
    dialog = FinalizeDialog(snapshot, None)
    try:
        texts = [widget.text() for widget in dialog.findChildren(QLabel)]
        assert "Finalizing as Dana" in texts
        assert "Already acknowledged" in texts
        assert "1 finding to confirm" in texts
        assert not any("internal-" in text or snapshot.revision_id in text for text in texts)
        assert dialog.findChild(QLineEdit) is None
        checks = dialog.findChildren(QCheckBox)
        assert len(checks) == 1 and not dialog.action.isEnabled()
        checks[0].click()
        assert dialog.action.isEnabled()
        assert "All findings confirmed for disclosure" in [w.text() for w in dialog.findChildren(QLabel)]
    finally:
        dialog.close()
