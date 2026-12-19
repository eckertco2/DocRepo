"""Handover folder… (release 5.295, the design workspace's ``docs/mods/reports-handover-plan.md``, decisions 1447 to 1450),
driven offscreen over the made-up sample data: the form and its two ticks, the item on a task page's More and on a work
window's, the folder made with what was ticked, said on the window it came from with Show in File Explorer, and nothing
made when the form is closed. No window is shown and File Explorer is never started: ``run_dialog`` and
``opener.open_folder`` are replaced. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import opener, progress_report  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import handover as handover_ui  # noqa: E402
from docrepo.ui import work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 16, 5)
REACTOR = "T000001"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def explorer(monkeypatch):
    """Each folder Show in File Explorer would show, File Explorer never started."""
    seen: list = []
    monkeypatch.setattr(opener, "open_folder", lambda folder, launcher=None: seen.append(folder))
    return seen


@pytest.fixture
def browse(qapp, sample_root, explorer):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse()
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def answer(browse, closed: bool = False, copies: bool = False, make: bool = True) -> list:
    """The form answered: its ticks set as given, Make (or closed with Esc); each form seen."""
    seen: list = []

    def run(d) -> bool:
        seen.append(d)
        d.closed.setChecked(closed)
        d.copies.setChecked(copies)
        return make

    browse.run_dialog = run
    return seen


def handovers(browse) -> list:
    folder = browse.ctx.data_root / "Exports" / "Handover"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def page_more(browse):
    return next(browse.actions_layout.itemAt(i).widget() for i in range(browse.actions_layout.count())
                if browse.actions_layout.itemAt(i).widget() is not None
                and browse.actions_layout.itemAt(i).widget().accessibleName() == "More")


def test_the_form_has_two_ticks_off_and_make(qapp):
    d = handover_ui.HandoverDialog(None, "Reactor impeller upgrade")
    try:
        assert d.windowTitle() == "Handover folder"
        assert d.commit_button.text() == "Make"
        assert (d.closed.text(), d.closed.isChecked()) == ("Include closed tasks", False)
        assert (d.copies.text(), d.copies.isChecked()) == ("Include copies of saved files and emails", False)
    finally:
        d.deleteLater()


def test_handover_folder_on_a_task_pages_more_makes_it_and_says_so(browse, explorer):
    browse.set_view("tasks")
    browse.go_task(REACTOR)
    more = page_more(browse)
    assert "Handover folder" in more.toolTip()
    names = [a.text() for a in more.menu().actions()]
    # After Copy prompt, behind the progress report (release 5.294), which merged first.
    assert names.index("Handover folder…") == names.index(progress_report.MENU) + 1 == names.index("Copy prompt") + 2
    seen = answer(browse, closed=True, copies=True)
    next(a for a in more.menu().actions() if a.text() == "Handover folder…").trigger()
    assert len(seen) == 1 and seen[0].parent() is browse
    assert handovers(browse) == ["Reactor impeller upgrade 2026-10-08 1605"]
    folder = browse.ctx.data_root / "Exports" / "Handover" / "Reactor impeller upgrade 2026-10-08 1605"
    assert (folder / "README.md").is_file() and (folder / "Tasks").is_dir()
    assert browse.toast.label.text().startswith("Handover folder made: Reactor impeller upgrade 2026-10-08 1605")
    assert browse.toast.extra.text() == "Show in File Explorer" and not browse.toast.extra.isHidden()
    assert explorer == []
    browse.toast.extra.click()
    assert explorer == [folder]


def test_handover_folder_on_a_work_windows_more_says_it_there(browse, explorer):
    win = work_window.open_work_window(browse, REACTOR)
    settle()
    space = win.workspace
    assert "handover folder" in space._more.parent().toolTip()
    space._fill_more()
    names = [a.text() for a in space._more.actions()]
    # After Edit task…, behind the progress report (release 5.294), which merged first.
    assert names.index("Handover folder…") == names.index(progress_report.MENU) + 1 == names.index("Edit task…\tE") + 2
    seen = answer(browse)
    next(a for a in space._more.actions() if a.text() == "Handover folder…").trigger()
    assert len(seen) == 1 and seen[0].parent() is space.host.top()
    assert handovers(browse) == ["Reactor impeller upgrade 2026-10-08 1605"]
    assert win.toast.label.text().startswith("Handover folder made:")
    assert win.toast.extra.text() == "Show in File Explorer" and not win.toast.extra.isHidden()
    win.toast.extra.click()
    assert explorer == [browse.ctx.data_root / "Exports" / "Handover" / "Reactor impeller upgrade 2026-10-08 1605"]


def test_a_second_one_the_same_minute_gets_2(browse):
    answer(browse)
    handover_ui.for_task(browse, REACTOR)
    handover_ui.for_task(browse, REACTOR)
    assert handovers(browse) == ["Reactor impeller upgrade 2026-10-08 1605", "Reactor impeller upgrade 2026-10-08 1605 (2)"]


def test_closing_the_form_makes_nothing(browse, explorer):
    answer(browse, make=False)
    assert handover_ui.for_task(browse, REACTOR) is None
    assert handovers(browse) == [] and explorer == []


def test_the_toast_counts_the_pages_and_copies():
    from pathlib import Path

    from docrepo.handover import Made

    assert handover_ui.made_words(Made(Path("X 2026-10-08 1605"), ["T1"])) == "Handover folder made: X 2026-10-08 1605, 1 task page."
    made = Made(Path("X"), ["T1", "T2"], files=1, emails=3)
    assert handover_ui.made_words(made) == "Handover folder made: X, 2 task pages, copies of 1 file and 3 emails."
    made = Made(Path("X"), ["T1"], copies=True)
    assert handover_ui.made_words(made) == "Handover folder made: X, 1 task page; no saved files or emails to copy."
