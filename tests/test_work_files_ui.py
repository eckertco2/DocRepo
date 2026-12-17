"""The work window's Files page (release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``, release B,
decisions 1318 to 1321, 1323 and 1326), driven offscreen over the sample data with the made-up files of ``files_example``:
the table's columns, a header click sorting and the header menu's columns kept; the kind chips, and Group and Sort kept;
the groups folding; versions folded and unfolded, by click and by keys; Enter opening through a fake starter and keeping a
use; Ctrl+Enter, Ctrl+Shift+C and P; the right-click menu; a drag's data; the card on Space; the filter and Esc; with no
files, its empty state. Nothing is started and no window is shown on the desktop: the starters are fakes."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt, QThreadPool  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, edits, file_list, opener, pins  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import file_drag, work_files, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import HEAD_ROLE, HTML_ROLE, LINE_ROLE  # noqa: E402
from docrepo.save import CaptureDraft, NewTaskFields, save_capture  # noqa: E402
from files_example import make_files  # noqa: E402
from notes_example import SETTINGS  # noqa: E402
from workspace_example import AT  # noqa: E402

#: Files' groups on Crane for the fan lift, by type: the reference field's link needs Settings' address, which these have none of.
HEADS = ["Excel 2", "PDF 1", "Links 3"]  # a folder is among the links (decision 1323)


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
    revealed: list[Path] = []
    monkeypatch.setattr(work_files, "STARTER", started.append)
    monkeypatch.setattr(work_files, "EXISTS", lambda _path: True)
    browse.link_starter = started.append
    browse.reveal = lambda path: revealed.append(path) or True
    browse.started, browse.revealed = started, revealed
    yield browse, files
    for win in list(browse.work_windows.values()):
        win.close()
    capture.deleteLater()
    browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def files_page(browse, task_id: str, width: int = 1500):
    win = work_window.open_work_window(browse, task_id)
    win.resize(width, 900)
    settle()
    win.workspace.show_page("files")
    settle()
    return win.workspace.files


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods))


def heads(page) -> list[str]:
    return [f"{i.data(0, HEAD_ROLE).name} {i.data(0, HEAD_ROLE).count}" for i in page.tree.items() if i.data(0, HEAD_ROLE) is not None]


def item_of(page, name: str):
    return next(i for i in page.tree.items() if i.data(0, LINE_ROLE) is not None and i.data(0, LINE_ROLE).title == name)


def choose(page, name: str):
    item = item_of(page, name)
    page.tree.setCurrentItem(item)
    return item


def cell(page, item, column: str) -> str:
    return item.data(page.tree.column_of(column), HTML_ROLE) or ""


def said(browse, task_id: str) -> str:
    return browse.work_windows[task_id].status.text()


# ---- the table (decision 1318) ----
def test_each_file_on_one_line_grouped_by_type_with_its_columns(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    t = page.tree
    assert not t.isHeaderHidden()
    shown = [t.headerItem().text(i) for i in range(t.columnCount()) if not t.isColumnHidden(i)]
    assert shown == ["Name", "Description", "Last opened", "Added ↓"]  # Subtask and From are off; sorted by Added
    assert heads(page) == HEADS
    rev_c = item_of(page, "Tie-in list rev C.xlsx")
    line = rev_c.data(0, LINE_ROLE)
    assert line.ring and line.icon_tip == file_list.RING_TIP and line.muted == ("2 older",)  # a link to a file (1323)
    assert "contractor marks up" in cell(page, rev_c, "Description") and cell(page, rev_c, "Added") == "5 Oct"
    weld = item_of(page, "Weld map.xlsx").data(0, LINE_ROLE)
    assert weld.hint == "↳" and weld.hint_tip == "On Rig the east cell first, under the task picked"
    assert item_of(page, "Drawings").data(0, LINE_ROLE).hint == "↑"


def test_a_header_click_sorts_and_the_menu_follows_kept_for_every_window(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    page.tree.header().sectionClicked.emit(0)  # Name
    assert page.sort == "name" and page.sort_button.text() == "Name" and page.tree.headerItem().text(0) == "Name ↓"
    page.tree.header().sectionClicked.emit(1)  # Description doesn't sort
    assert page.sort == "name"
    page.set_group("month")
    assert page.group_button.text() == "Group: Month"
    assert work_files.read_view(browse.conn) == ("month", "name")
    other = files_page(browse, f.work.rig)
    assert (other.group, other.sort) == ("month", "name")


def test_the_header_menu_turns_subtask_and_from_on_kept(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    menu = page.tree.header_menu()
    assert [a.text() for a in menu.actions()] == ["Subtask", "From"] and not any(a.isChecked() for a in menu.actions())
    page.tree.toggle_column("From")
    t = page.tree
    assert not t.isColumnHidden(t.column_of("From")) and t.isColumnHidden(t.column_of("Subtask"))
    assert work_files.read_columns(browse.conn)[0] == {"From"}
    weld = item_of(page, "Weld map.xlsx")
    assert "an email from Dana Ortiz" in cell(page, weld, "From")
    browse.work_windows[f.work.crane].close()
    settle()
    again = files_page(browse, f.work.crane)
    assert not again.tree.isColumnHidden(again.tree.column_of("From"))


# ---- A's grey controls (decision 1319) ----
def test_the_kind_chips_pick_one_kind_and_all_clears_it(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    assert [c.text() for c in page.chips.chips.values()] == ["All", "Excel 2", "PDF 1", "Links 3"]
    page.chips.chips["PDF"].click()
    assert page.kind == "PDF" and heads(page) == ["PDF 1"]
    page.chips.chips[""].click()
    assert page.kind == "" and len(heads(page)) == 3


def test_a_kind_picked_from_mores_menu_shows_on_more(qapp):
    chips = work_files.KindChips()
    chips.resize(170, 30)
    chips.show_kinds([("Excel", 2), ("PDF", 1), ("Links", 3)], "")
    hidden = [a for a in chips.more.menu().actions()]
    assert chips.more.isVisibleTo(chips) and hidden
    picked = hidden[-1].text().rsplit(" ", 1)[0]
    hidden[-1].trigger()
    settle()
    assert chips.kind == picked and chips.more.text() == picked and chips.more.isChecked()
    chips.deleteLater()

# ---- groups and versions (decisions 1320 and 1321) ----
def test_a_head_folds_while_the_window_is_open(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    head = next(i for i in page.tree.items() if i.data(0, HEAD_ROLE) is not None and i.data(0, HEAD_ROLE).name == "Excel")
    page.tree.itemClicked.emit(head, 0)
    assert not head.isExpanded() and page.folded == {"type:Excel"}
    page.owner.render()
    head = next(i for i in page.tree.items() if i.data(0, HEAD_ROLE) is not None and i.data(0, HEAD_ROLE).name == "Excel")
    assert not head.isExpanded()


def test_versions_unfold_by_click_and_by_keys(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    t = page.tree
    item = choose(page, "Tie-in list rev C.xlsx")
    assert item.childCount() == 2 and not item.isExpanded()
    assert [item.child(i).data(0, LINE_ROLE).title for i in range(2)] == ["Tie-in list rev B.xlsx", "Tie-in list rev A.xlsx"]
    assert all(item.child(i).data(0, LINE_ROLE).dim for i in range(2))
    key(t, Qt.Key.Key_Right)
    assert item.isExpanded()
    t.setCurrentItem(item)
    key(t, Qt.Key.Key_Left)
    assert not item.isExpanded()
    # a click on "2 older"
    t.scrollToItem(item)
    settle()
    rect = t.visualItemRect(item)
    spot = next(QPoint(x, rect.center().y()) for x in range(rect.left(), rect.right()) if t.older_spot(item, QPoint(x, rect.center().y())))
    QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    assert item.isExpanded() and f"doc:{f.rev_c}" in page.unfolded


# ---- keys (decision 1318) ----
def test_enter_opens_a_saved_file_and_keeps_a_use(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    choose(page, "Tie-in list rev C.xlsx").setExpanded(True)
    choose(page, "Tie-in list rev B.xlsx")  # the saved one, folded under the link to rev C
    key(page.tree, Qt.Key.Key_Return)
    assert browse.started[-1].endswith(os.path.join("Files", "2026-10-01 Tie-in list rev B.xlsx"))
    assert f.rev_b_doc in pins.last_uses(browse.conn) and said(browse, f.work.crane) == "Opened Tie-in list rev B.xlsx."


def test_enter_opens_a_linked_file_off_the_window_and_a_link_in_the_browser(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    choose(page, "Pump curve rev B.pdf")
    key(page.tree, Qt.Key.Key_Return)
    QThreadPool.globalInstance().waitForDone(5000)
    settle()
    assert browse.started[-1] == "\\\\fileserver\\eng\\Pump curve rev B.pdf"
    assert f.pump in pins.last_uses(browse.conn)
    assert page._jobs == []  # the job let go once it's done
    choose(page, "Tie-in list rev C.xlsx")
    key(page.tree, Qt.Key.Key_Return)
    assert browse.started[-1].startswith("https://example.sharepoint.com/") and f.rev_c in pins.last_uses(browse.conn)
    page.owner.render()
    assert cell(page, item_of(page, "Tie-in list rev C.xlsx"), "Last opened") == "today"  # Last opened fills


def test_ctrl_enter_shows_ctrl_shift_c_copies_and_p_pins(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    choose(page, "Pump curve rev B.pdf")
    key(page.tree, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert str(browse.revealed[-1]).endswith("Pump curve rev B.pdf")
    key(page.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert QGuiApplication.clipboard().text() == opener.copy_text(["\\\\fileserver\\eng\\Pump curve rev B.pdf"])
    choose(page, "Tie-in list rev C.xlsx")
    key(page.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert QGuiApplication.clipboard().text().startswith("https://example.sharepoint.com/")
    choose(page, "Pump curve rev B.pdf")
    key(page.tree, Qt.Key.Key_P)
    assert pins.pins_of(browse.conn, f.work.crane) == [f.pump]
    assert heads(page)[0] == "Pinned 1"
    choose(page, "Pump curve rev B.pdf")
    key(page.tree, Qt.Key.Key_P)
    assert pins.pins_of(browse.conn, f.work.crane) == [] and heads(page)[0] != "Pinned 1"


def test_the_right_click_menu_has_its_lines(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    menu = page.tree.row_menu(item_of(page, "Pump curve rev B.pdf"))
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == ["Open", "Show in File Explorer", "Copy path", "Pin",
                                                                       "Remove from this task…"]
    menu = page.tree.row_menu(item_of(page, "Tie-in list rev C.xlsx"))
    assert [a.text() for a in menu.actions() if not a.isSeparator()][:4] == ["Open", "Copy link", "Pin", "Rename…"]
    menu = page.tree.row_menu(item_of(page, "Crane vendor's booking page"))
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == ["Open", "Copy link"]  # a link typed in notes


def test_a_drag_carries_the_file_as_a_copy_marked_as_the_windows(setup, monkeypatch):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    mime = page.drag_mime(page.tree.row_of(item_of(page, "Pump curve rev B.pdf")))
    assert mime.urls()[0].toLocalFile().endswith("Pump curve rev B.pdf")
    assert file_drag.came_from(mime) == f"workspace:{f.work.crane}"
    link = page.drag_mime(page.tree.row_of(item_of(page, "Tie-in list rev C.xlsx")))
    assert link is not None and "example.sharepoint.com" in (link.text() or link.urls()[0].toString())


# ---- the card (decision 1326) ----
def test_space_shows_the_card_and_again_takes_it_away_and_a_rest_shows_it(setup, monkeypatch):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    choose(page, "Tie-in list rev C.xlsx")
    cards = page.cards
    key(page.tree, Qt.Key.Key_Space)
    assert cards.showing() and cards.key == f"doc:{f.rev_c}"
    assert cards.card.title.text() == "Tie-in list rev C.xlsx" and "contractor marks up" in cards.card.words.text()
    assert ("Is", "a link to an Excel file on SharePoint", "") in cards.card.lines
    key(page.tree, Qt.Key.Key_Space)
    assert not cards.showing()
    monkeypatch.setattr(cards, "_may_arm", lambda: True)  # offscreen, the window may not count as active
    cards.row(page.tree, item_of(page, "Pump curve rev B.pdf"))  # the pointer resting on a row arms it
    assert cards.timer.isActive() and cards.key == f"doc:{f.pump}" and not cards.showing()
    cards.timer.timeout.emit()  # Windows' hover time passes
    assert cards.showing() and cards.card.title.text() == "Pump curve rev B.pdf"
    cards.left(page.tree)
    assert not cards.showing()


def test_space_through_the_window_first_still_takes_the_card_away(setup, monkeypatch):
    """Qt hands a key to the window before the table that has the keyboard: the card isn't hidden on the window's turn and
    shown again on the table's, so Space takes it away."""
    browse, f = setup
    page = files_page(browse, f.work.crane)
    choose(page, "Tie-in list rev C.xlsx")
    cards = page.cards
    key(page.tree, Qt.Key.Key_Space)
    assert cards.showing()
    monkeypatch.setattr(page.tree, "hasFocus", lambda: True)  # offscreen, the window may not count as active
    space = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    cards.eventFilter(page.window().windowHandle() or page.window(), space)  # the window's turn
    assert cards.showing()
    key(page.tree, Qt.Key.Key_Space)  # the table's turn
    assert not cards.showing()

def test_the_cards_switch_turns_it_off(setup):
    browse, f = setup
    browse.ctx.settings.task_cards = False
    page = files_page(browse, f.work.crane)
    choose(page, "Pump curve rev B.pdf")
    key(page.tree, Qt.Key.Key_Space)
    assert not page.cards.showing() and "cards are off" in said(browse, f.work.crane)


# ---- the filter, and none ----
def test_the_filter_narrows_and_esc_clears_it_then_closes_the_window(setup):
    browse, f = setup
    page = files_page(browse, f.work.crane)
    page.filter.setText("weld")
    assert heads(page) == ["Excel 1"] and item_of(page, "Weld map.xlsx")
    key(page.filter, Qt.Key.Key_Escape)
    assert page.filter.text() == "" and f.work.crane in browse.work_windows
    key(page.filter, Qt.Key.Key_Escape)
    settle()
    assert f.work.crane not in browse.work_windows


def test_with_no_files_it_says_how_to_add_one_and_nothing_found_says_so(setup):
    browse, f = setup
    alone = save_capture(browse.conn, browse.ctx.data_root, browse.ctx.fs, SETTINGS,
                         CaptureDraft(content="Order gaskets", types={"new_task"}, new_task=NewTaskFields(title="Order gaskets")),
                         AT).created_task
    page = files_page(browse, alone)
    assert page.rows == [] and page.tree._empty is not None and page.tree._empty.isVisible()
    assert work_files.EMPTY in page.tree._empty.words.text()
    assert page.owner.tabs.tabs["files"].count == "0"
    page = files_page(browse, f.work.crane)
    page.filter.setText("no such words")
    assert heads(page) == [] and work_files.NOTHING_FOUND in page.tree._empty.words.text()


def test_the_columns_and_view_survive_bad_state(setup):
    browse, f = setup
    db.set_state(browse.conn, work_files.VIEW_KEY, "not json")
    db.set_state(browse.conn, work_files.COLUMNS_KEY, '{"on": ["Nope", "From"], "widths": {"Description": 5, "Added": 90}}')
    assert work_files.read_view(browse.conn) == ("type", "newest")
    on, widths = work_files.read_columns(browse.conn)
    assert on == {"From"} and widths["Description"] == work_files.WIDTHS["Description"] and widths["Added"] == 90  # under 40 px: not kept
