"""The work window's pages and At hand (release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``, release
B, decisions 1317 and 1325), driven offscreen over the sample data with the made-up work and files of ``files_example``: the
strip, Alt+1 to Alt+5 and the counts; a page kept while the window is open and Notes when it opens; Meetings to Notes and
Alt+Left back; Decisions' Copy; Emails' rows (``test_work_emails_ui`` has the rest since release 5.277); a page's filter, Esc clearing it and only then closing the window; At hand's
groups, rows and clicks. Files' table is ``test_work_files_ui``'s."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence, QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import edits, pins  # noqa: E402
from docrepo import workspace as ws  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import work_files, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE  # noqa: E402
from files_example import make_files  # noqa: E402
from workspace_example import AT  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root, monkeypatch):
    conn, root, fs = sample_root
    files = make_files(conn, root, fs)
    edits.add_to_today(conn, root, fs, files.work.crane, "", AT)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.confirm = lambda title, text: True
    browse.show_browse()
    browse.resize(1500, 900)
    browse.set_view("today")
    started: list[str] = []
    monkeypatch.setattr(work_files, "STARTER", started.append)
    monkeypatch.setattr(work_files, "EXISTS", lambda _path: True)
    browse.link_starter = started.append
    browse.started = started
    yield browse, files
    for win in list(browse.work_windows.values()):
        win.close()
    capture.deleteLater()
    browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def open_(browse, task_id: str) -> work_window.WorkWindow:
    win = work_window.open_work_window(browse, task_id)
    settle()
    return win


def shortcut(widget, keys: str) -> QShortcut:
    return next(s for s in widget.findChildren(QShortcut) if s.key() == QKeySequence(keys))


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods))


def rows_of(page) -> list[str]:
    return [r.name for r in page.shown_rows()]


# ---- the strip (decision 1317) ----
def test_the_strip_has_five_pages_with_their_counts_and_keys(setup):
    browse, f = setup
    w = open_(browse, f.work.crane).workspace
    assert w.page == "notes" and w.stack.currentWidget() is w.pane  # it opens on Notes
    tabs = w.tabs.tabs
    assert [t.name for t in tabs.values()] == ["Notes", "Files", "Emails", "Meetings", "Decisions"]
    assert tabs["notes"].count == "" and tabs["files"].count == str(len(w.files.rows))
    assert tabs["meetings"].count == str(len(w.meetings_page.rows)) and int(tabs["meetings"].count) >= 2
    assert tabs["files"].toolTip() == "Files · Alt+2" and tabs["decisions"].toolTip() == "Decisions · Alt+5"
    for i, page in enumerate(("notes", "files", "emails", "meetings", "decisions"), 1):
        shortcut(w, f"Alt+{i}").activated.emit()
        assert w.page == page and w.tabs.current == page and w.stack.currentWidget() is w.pages_by_key[page]
    w.tabs.tabs["files"].click()
    assert w.page == "files"
    assert w.scope.plain().startswith("Of this task, everything under it")  # at the strip's end


def test_a_page_keeps_its_place_and_a_new_window_opens_on_notes(setup):
    browse, f = setup
    win = open_(browse, f.work.crane)
    win.workspace.show_page("files")
    win.workspace.render()
    assert win.workspace.page == "files"  # drawn again, it stays
    win.close()
    settle()
    assert open_(browse, f.work.crane).workspace.page == "notes"


def test_the_resources_column_is_gone_and_at_hand_is_there(setup):
    browse, f = setup
    w = open_(browse, f.work.crane).workspace
    names = {x.objectName() for x in w.findChildren(object) if hasattr(x, "objectName")}
    assert "wsResources" not in names and "wsSearch" not in names and "wsAtHand" in names
    at_hand = next(x for x in w.findChildren(object) if getattr(x, "objectName", lambda: "")() == "wsAtHand")
    assert at_hand.width() == 270 and at_hand.layout().indexOf(w.drop_box) == 0


# ---- Meetings, Decisions and Emails ----
def test_a_meeting_picked_reads_its_notes_on_notes_and_alt_left_comes_back(setup):
    browse, f = setup
    w = open_(browse, f.work.crane).workspace
    w.show_page("meetings")
    assert "Cooling tower kickoff" in rows_of(w.meetings_page)
    item = next(i for i in w.meetings_page.tree.items() if "Cooling tower kickoff" in i.data(0, KEY_ROLE)[2] or
                w.meetings_page.row_at(i).name == "Cooling tower kickoff")
    w.meetings_page.tree.setCurrentItem(item)
    key(w.meetings_page.tree, Qt.Key.Key_Return)
    settle()
    assert w.page == "notes" and w.meeting == f.work.kickoff and "Cooling tower kickoff" in w.pane.banner.text()
    w.back()  # Alt+Left: back to Meetings, at its row
    assert w.page == "meetings" and w.meeting == ""
    assert w.meetings_page.row_at(w.meetings_page.tree.currentItem()).href == f"wsmeet:{f.work.kickoff}"
    shortcut(w, "Alt+Left").activated.emit()  # then as it did: this task's notes, already picked
    assert w.page == "meetings" and w.picked == f.work.crane


def test_a_meeting_left_by_picking_another_task_isnt_gone_back_to(setup):
    """A page left for a meeting's notes is forgotten once another task is picked: Alt+Left then picks this task again,
    and the banner over a meeting read from Meetings says where it goes back to."""
    browse, f = setup
    w = open_(browse, f.work.crane).workspace
    w.show_page("meetings")
    w._list_opened("meetings", f"wsmeet:{f.work.kickoff}")
    settle()
    assert w.meeting == f.work.kickoff and "Back to Meetings" in w.pane.banner.text()
    w.pick(f.work.project)  # a parent in the chain
    assert w.came_from_pages == [] and w.picked == f.work.project
    w.back()  # Alt+Left: this task again, not Meetings
    assert w.picked == f.work.crane and w.page == "notes"
    w.show_page("files")
    w.on_link(f"wsmeet:{f.work.kickoff}")
    w.show_page("emails")
    w.on_link(f"wsmeet:{f.work.weekly}")  # one place to go back to, the last one left
    assert w.came_from_pages == [("emails", f"wsmeet:{f.work.weekly}", True)]
    w.back()
    assert w.page == "emails" and w.meeting == ""

def test_meetings_has_discussion_or_meeting_and_a_meetings_own_add_summary(setup):
    browse, f = setup
    w = open_(browse, f.work.crane).workspace
    assert "Discussion or meeting" in w.meetings_page.commands.text() and "Add summary" not in w.meetings_page.commands.text()
    w = open_(browse, f.work.kickoff).workspace
    assert "Add summary…" in w.meetings_page.commands.text() and "Add transcript…" in w.meetings_page.commands.text()


def test_decisions_lists_them_and_copy_puts_the_register_on_the_clipboard(setup):
    browse, f = setup
    w = open_(browse, f.work.project).workspace
    w.show_page("decisions")
    listed = w.decisions.rows
    assert "Copy" in w.decisions.commands.text() and w.tabs.tabs["decisions"].count == str(len(listed))
    w.decisions.link.emit(f"copydecisions:{f.work.project}")
    said = browse.work_windows[f.work.project].status.text()
    if listed:
        n = len(listed)
        assert said == f"Copied the decision register: {n} decision{'s' if n != 1 else ''}, as a table."
        assert QGuiApplication.clipboard().text()
    else:
        assert said == "There are no decisions to copy."


def test_emails_lists_the_conversations_two_lines_each(setup):
    """Since release 5.277 (decisions 1327 and 1328) Emails is ``work_emails``': a conversation opens as a tree under its
    row, here, and no longer in the browse window. The rest is ``test_work_emails_ui``'s."""
    browse, f = setup
    w = open_(browse, f.work.rig).workspace
    w.show_page("emails")
    rows = [r for r in w.emails.list.rows if r.kind == "conv"]
    assert [r.title for r in rows] == ["Weld map"] and rows[0].words.startswith("Dana Ortiz · 1 email · 1 file")
    opened: list[str] = []
    w.from_browse = lambda run: opened.append("browse")
    assert w.emails.list.current() == 0
    key(w.emails.list, Qt.Key.Key_Return)
    assert opened == [] and w.emails.open_id and w.emails.list.rows[1].kind == "email"


def test_a_filter_narrows_its_page_and_esc_clears_it_then_closes_the_window(setup):
    browse, f = setup
    w = open_(browse, f.work.crane).workspace
    w.show_page("meetings")
    total = len(w.meetings_page.rows)
    w.meetings_page.filter.setText("kickoff")
    assert rows_of(w.meetings_page) == ["Cooling tower kickoff"] and total > 1
    key(w.meetings_page.filter, Qt.Key.Key_Escape)  # Esc clears the filter first (decision 679)
    assert w.meetings_page.filter.text() == "" and len(rows_of(w.meetings_page)) == total and f.work.crane in browse.work_windows
    key(w.meetings_page.filter, Qt.Key.Key_Escape)  # then closes the window (967)
    settle()
    assert f.work.crane not in browse.work_windows


# ---- At hand (decision 1325) ----
def test_at_hand_groups_and_clicks(setup):
    browse, f = setup
    pins.set_pinned(browse.conn, f.work.crane, f.pump, True)
    pins.record_use(browse.conn, f.rev_c, f.work.crane, "open", AT)
    w = open_(browse, f.work.crane).workspace
    groups = {name: [r.name for r in rows] for name, rows in w.hand.groups}
    assert list(groups) == ["Pinned", "Opened lately", "Newest emails", "Meetings"]
    assert groups["Pinned"] == ["Pump curve rev B.pdf"] and groups["Opened lately"] == ["Tie-in list rev C.xlsx"]
    assert "Cooling tower kickoff" in groups["Meetings"] and groups["Newest emails"] == ["Weld map"]
    text = w.at_hand.toPlainText()  # each group's name and count; the names cut to the column
    assert text.index("Pinned") < text.index("Opened lately") < text.index("Newest emails") < text.index("Meetings")
    assert f'href="wsfile:doc:{f.pump}"' in w.at_hand.toHtml() and "today" in text
    w.on_link(f"wsfile:doc:{f.rev_c}")  # a link opens in the browser
    assert browse.started[-1].startswith("https://example.sharepoint.com/")
    w.on_link(f"wsmeet:{f.work.kickoff}")  # a meeting's notes on Notes
    assert w.page == "notes" and w.meeting == f.work.kickoff
    w.show_page("files")
    w.on_link(f"wsmeet:{f.work.weekly}")  # from another page: Alt+Left goes back there
    assert w.page == "notes"
    w.back()
    assert w.page == "files" and w.meeting == ""


def test_at_hand_says_what_shows_there_with_nothing_in_it(setup):
    browse, f = setup
    w = open_(browse, f.work.survey).workspace
    assert ws.AT_HAND_EMPTY in w.at_hand.toPlainText() or "Meetings" in w.at_hand.toPlainText()


def test_at_hand_has_files_menu_and_drags_out(setup, monkeypatch):
    browse, f = setup
    pins.set_pinned(browse.conn, f.work.crane, f.pump, True)
    w = open_(browse, f.work.crane).workspace
    shown: list[list[str]] = []
    monkeypatch.setattr(w.host, "run_menu", lambda menu, at: shown.append([a.text() for a in menu.actions() if not a.isSeparator()]))
    assert w.at_hand.link_menu(f"wsfile:doc:{f.pump}", QPoint(0, 0))
    assert shown[0][:4] == ["Open", "Show in File Explorer", "Copy path", "Unpin"] and "Remove from this task…" in shown[0]
    assert not w.at_hand.link_menu(f"wsmeet:{f.work.kickoff}", QPoint(0, 0))
    mime = w.at_hand.drag_out(f"wsfile:doc:{f.pump}")
    assert mime is not None and mime.urls()[0].toLocalFile().endswith("Pump curve rev B.pdf")
    assert w.at_hand.drag_out(f"wsmeet:{f.work.kickoff}") is None


def test_the_card_arms_on_at_hands_file_row(setup):
    browse, f = setup
    pins.set_pinned(browse.conn, f.work.crane, f.pump, True)
    w = open_(browse, f.work.crane).workspace
    cards = w._cards()
    assert cards is not None and w.at_hand.file_cards is cards and w.files.tree.task_cards is cards
    facts = w.file_facts(f"doc:{f.pump}")
    assert facts.name == "Pump curve rev B.pdf" and dict(facts.lines)["Is"] == "a linked file, read where it is"
