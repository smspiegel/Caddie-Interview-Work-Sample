from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from caddie_interview.desktop.__main__ import LaunchDialog
from tests.desktop.test_workflow import qt


def test_launcher_selects_new_or_existing_workspace(qt, tmp_path, monkeypatch):
    dialog = LaunchDialog()
    assert not dialog.open_close.isEnabled()

    workspace = tmp_path / "close.sqlite"
    workspace.touch()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(workspace), ""))
    dialog.new_workspace()
    assert dialog.path is None
    assert not dialog.open_close.isEnabled()

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(workspace), ""))
    dialog.choose_workspace()
    assert dialog.path == workspace
    assert dialog.open_close.isEnabled()

    another = tmp_path / "another"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(another), ""))
    dialog.new_workspace()
    assert dialog.path == Path(f"{another}.sqlite")
    assert not dialog.path.exists()

    dialog.clinic.clear()
    assert not dialog.open_close.isEnabled()


def test_frozen_launcher_prefers_bundled_pdf_and_ocr_tools(tmp_path, monkeypatch):
    import os
    import sys

    from caddie_interview.desktop.__main__ import configure_bundled_tools

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MacOS" / "Clinic Close"))
    monkeypatch.setenv("PATH", "system-tools")
    monkeypatch.setenv("TESSDATA_PREFIX", "system-language-data")
    tools = configure_bundled_tools()
    runtime = tmp_path / "Resources" if sys.platform == "darwin" else tmp_path
    assert tools == runtime / "ocr"
    assert os.environ["PATH"].split(os.pathsep)[0] == str(tools)
    assert os.environ["TESSDATA_PREFIX"] == str(tools / "tessdata")


def test_launcher_month_buttons_cross_year_boundary(qt):
    from PySide6.QtCore import QDate

    dialog = LaunchDialog()
    dialog.period.setDate(QDate(2026, 12, 31))
    dialog.next_month.click()
    assert dialog.period.date() == QDate(2027, 1, 1)
    dialog.previous_month.click()
    assert dialog.period.date() == QDate(2026, 12, 1)
