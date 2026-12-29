"""Filed by themselves (release 5.331, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``, decision 1628),
offscreen: the line at the Unfiled view's top and in Settings, its links, and the list its count opens, with Open and Undo.
Every email, name and ID here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from docrepo import follow  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import filed_itself  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_follow import mail  # noqa: E402
from unfiled_emails import G1, RIGGING, capture, make  # noqa: E402

NOW = datetime(2026, 10, 8, 7, 45)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def world(qapp, sample_root):
    """The crane reply filed by a sweep, and one the intake filed as it pulled it."""
    conn, root, fs = sample_root
    made = make(sample_root)
    ctx = AppContext(conn, root, fs, Settings(me="P001", email_intake=True, intake_pulls="known"), notify=lambda t, m: None, now=lambda: NOW)
    (f,) = follow.followers(Model(conn), conn)
    follow.file_one(conn, root, fs, f, NOW)
    pulled = capture(sample_root, mail("RE: Crane booking", G1, "<c9@example.com>", datetime(2026, 10, 7, 11, 0), replies=2), task=RIGGING)
    conn.execute("INSERT INTO intake_emails (entry_id, folder, capture, filed, at) VALUES ('E9', 'Inbox', ?, ?, '2026-10-07 11:10:00')", (pulled, RIGGING))
    window = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, window)
    browse.show_browse("unfiled")
    yield SimpleNamespace(conn=conn, ctx=ctx, browse=browse, made=made, pulled=pulled)
    browse.meetings_timer.stop()
    window._draft_timer.stop()
    window.hide()
    window.deleteLater()
    browse.hide()
    browse.deleteLater()


def the_line(browse) -> QLabel | None:
    QApplication.processEvents()  # a label put in a window that's showing is shown with the next events
    return next((x for x in browse.head.findChildren(QLabel, "filedLine") if not x.isHidden()), None)


def test_the_line_at_unfiled_s_top_opens_the_list_and_undo_puts_one_back(world):
    b = world.browse
    line = the_line(b)
    assert line.text() == ('Filed by themselves: 1 today, <a href="filed">2 in the last 7 days</a>. Left in Outlook: none. Last looked: not yet.')
    seen: list = []

    def act(d) -> bool:
        rows = [[d.lines.topLevelItem(i).text(c) for c in range(4)] for i in range(d.lines.topLevelItemCount())]
        seen.append(rows)
        assert d.undo_button.isEnabled()  # the sweep's, the newest, is picked
        d.lines.setCurrentItem(d.lines.topLevelItem(1))
        assert not d.undo_button.isEnabled() and "as it was pulled" in d.undo_button.toolTip()
        d.lines.setCurrentItem(d.lines.topLevelItem(0))
        d.undo_button.click()
        assert d.summary.text().startswith("Undid 1") and d.lines.topLevelItemCount() == 1 and not d.undo_button.isEnabled()
        return False

    b.run_dialog = act
    line.linkActivated.emit("filed")
    title = Model(world.conn).tasks[RIGGING].title
    assert seen == [[["RE: Crane booking", title, "07:45", "From Unfiled, since"], ["RE: Crane booking", title, seen[0][1][2], "As it was pulled"]]]
    assert Model(world.conn).captures[world.made.crane].filed_to is None
    assert "0 today" in the_line(b).text() and b.tree.select_key(("capture", world.made.crane)) is not False  # drawn again, back in Unfiled


def test_enter_opens_its_capture_from_unfiled_and_from_settings(world):
    b = world.browse

    def act(d) -> bool:
        d.lines.setCurrentItem(d.lines.topLevelItem(1))
        d.show()
        QTest.keyClick(d.lines, Qt.Key.Key_Return)
        d.hide()
        return True

    b.run_dialog = act
    the_line(b).linkActivated.emit("filed")
    assert b.sel == ("capture", world.pulled)
    b.show_browse("settings")
    b.settings_view.intake_status.linkActivated.emit("filed")
    assert b.view == "unfiled" and b.sel == ("capture", world.pulled) and not b.detail.isHidden()


def test_an_undo_from_settings_keeps_what_s_being_changed_there(world):
    b = world.browse
    b.show_browse("settings")
    b.settings_view.intake_days.setValue(33)
    b.run_dialog = lambda d: d.undo_button.click() or False
    b.settings_view.intake_status.linkActivated.emit("filed")
    assert b.settings_view.intake_days.value() == 33 and "Filed by themselves: 0 today" in b.settings_view.intake_status.text()


def test_with_the_intake_off_the_line_says_so_and_links_to_the_switch(world):
    b = world.browse
    world.ctx.settings.email_intake = False
    b.render_all()
    line = the_line(b)
    assert line.text() == filed_itself.OFF and "Turn it on in Settings" in line.text()
    line.linkActivated.emit("setting")
    assert b.view == "settings" and "Filed by themselves" not in b.settings_view.intake_status.text()


def test_the_weekly_review_s_unfiled_step_goes_without_the_line(world):
    world.browse.set_view("review")
    assert the_line(world.browse) is None


def test_a_line_that_cant_be_made_never_stops_the_view(world, monkeypatch):
    monkeypatch.setattr(filed_itself.intake, "by_itself_words", lambda *a: 1 / 0)
    assert "couldn't be read" in filed_itself.line(world.ctx)


def test_the_line_has_the_tool_row_s_whole_width(world):
    """``FlowLayout``'s ``flowFill``: as wide as the row, and as high as its words take there."""
    b = world.browse
    b.resize(1100, 760)
    line = the_line(b)
    for _ in range(5):
        QApplication.processEvents()
    m = b.head.tools_layout.contentsMargins()
    assert line.width() == b.head.tools.width() - m.left() - m.right() and line.height() >= line.heightForWidth(line.width())
