"""Find files' Files tab as the work window's Files table (release 5.279, the design workspace's
``docs/mods/file-navigation-plan.md``, release E, decision 1360), driven offscreen over the sample data with the made-up
files of ``files_example``: the table on the Files tab, one line a file, the other tabs keeping their lists; the kind
chips in place of Type, and View hidden; Group and Sort kept and shared with the work window; the outline's branch, Date
and From narrowing it; typing (Found, the best match chosen, Enter opening it through a fake starter, the second tier's
finds arriving below with the row chosen kept, a version found shown open, clearing bringing the groups back); P pinning
on Find files' task; the preview following the row, a row with no record too; ``show_type("link")`` and the task page's
Links opening it on Links; Overview's Show all opening the table; the table's menu and its drags. Nothing is started and no
window is shown on the desktop: the starters are fakes."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt, QThreadPool, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import finder, pins  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.file_list import FileRow  # noqa: E402
from docrepo.ui import file_drag, task_view_files, work_files, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import HEAD_ROLE, LINE_ROLE  # noqa: E402
from files_example import make_files  # noqa: E402
from workspace_example import AT  # noqa: E402

#: The project's files by type: the reference field's link needs Settings' address, which these have none of.
HEADS = ["Excel 2", "PDF 1", "Links 3"]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root, monkeypatch):
    conn, root, fs = sample_root
    files = make_files(conn, root, fs)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    browse = BrowseWindow(ctx, None)
    browse.confirm = lambda title, text: True
    started: list[str] = []
    revealed: list[Path] = []
    monkeypatch.setattr(work_files, "STARTER", started.append)
    monkeypatch.setattr(work_files, "EXISTS", lambda _path: True)
    browse.link_starter = started.append
    browse.reveal = lambda path: revealed.append(path) or True
    browse.started, browse.revealed = started, revealed
    browse.menus = []
    browse.run_menu = lambda menu, at: browse.menus.append([a.text() for a in menu.actions() if a.text()])
    browse.show_browse()
    yield browse, files
    for win in list(browse.work_windows.values()):
        win.close()
    for view in list(browse.task_views.values()):
        view.close()
    browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def find_files(browse, task_id: str, file_type: str | None = None):
    browse.open_task_view(task_id, file_type)
    view = browse.task_views[task_id]
    view.starter, view.exists = browse.started.append, lambda _path: True  # Find files' own, which the table opens through
    view.resize(1400, 820)
    settle()
    return view


def files_tab(browse, task_id: str):
    view = find_files(browse, task_id)
    view.set_kind("file")
    settle()
    return view


def heads(view) -> list[str]:
    t = view.files.tree
    return [f"{i.data(0, HEAD_ROLE).name} {i.data(0, HEAD_ROLE).count}" for i in t.items() if i.data(0, HEAD_ROLE) is not None]


def names(view) -> list[str]:
    t = view.files.tree
    return [i.data(0, LINE_ROLE).title for i in t.items() if i.data(0, HEAD_ROLE) is None and i.parent() is not None
            and i.parent().data(0, HEAD_ROLE) is not None]


def item_of(view, name: str):
    t = view.files.tree
    return next(i for i in t.items() if i.data(0, LINE_ROLE) is not None and i.data(0, LINE_ROLE).title == name)


def choose(view, name: str):
    item = item_of(view, name)
    view.files.tree.setCurrentItem(item)
    view.show_preview()
    return item


def chosen(view) -> str:
    row = view.chosen_row()
    return row.name if row else ""


def type_in(view, text: str) -> None:
    view.box.clear()
    view._typed("")
    QTest.keyClicks(view.box, text)


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier, text: str = "") -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods, text))


def finish(qapp) -> None:
    QThreadPool.globalInstance().waitForDone(5000)
    settle()


def shown_rows(view) -> list[str]:
    """The files the table shows, in order, a version shown under its row too."""
    t = view.files.tree
    return [t.row_of(i).name for i in t.items() if t.row_of(i) is not None and work_files.shown(i)]


def buttons(view) -> list[str]:
    return [b.text() for b in view.preview_buttons if not b.isHidden()]


def chips(view) -> list[str]:
    return [c.text() for c in view.files.chips.chips.values()]


def empty_words(view) -> str:
    """The table's own line when nothing's left under its chips, or ""."""
    e = view.files.tree._empty
    return e.words.text() if e is not None and not e.isHidden() else ""


# ---- the table on the Files tab, the lists on the others (decision 1360) ----
def test_the_files_tab_shows_the_table_one_line_a_file(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    assert view.stack.currentWidget() is view.files and view.list.rows == []
    t = view.files.tree
    assert not t.isHeaderHidden() and heads(view) == HEADS
    assert names(view)[:3] == ["Tie-in list rev C.xlsx", "Weld map.xlsx", "Pump curve rev B.pdf"]  # Excel, then PDF, newest first
    assert sorted(names(view)[3:]) == ["Crane vendor's booking page", "Drawings", "Piping channel"]  # Links, one line each
    assert item_of(view, "Tie-in list rev C.xlsx").data(0, LINE_ROLE).muted == ("2 older",)  # versions folded, not counted
    assert view.kinds.tabText(1) == "Files  6" and view.count.text() == "6 files"
    assert view.files.filter.isHidden()  # Find files' own search box drives it
    assert chosen(view) == "Tie-in list rev C.xlsx" and "Tie-in list rev C.xlsx" in view.preview_page.toPlainText()
    # the other tabs keep their lists
    view.set_kind("note")
    assert view.stack.currentWidget() is view.list and view.list.rows
    view.set_kind("all")
    assert view.stack.currentWidget() is view.list and view.list.rows[-1].label == "Show all 6 files"


def test_pinned_first_then_by_type(setup):
    browse, f = setup
    pins.set_pinned(browse.conn, f.work.project, f.pump, True)
    view = files_tab(browse, f.work.project)
    assert heads(view) == ["Pinned 1", "Excel 2", "Links 3"] and names(view)[0] == "Pump curve rev B.pdf"


# ---- the chips in place of Type; Group and Sort in place of View ----
def test_the_kind_chips_narrow_it_and_type_and_view_are_hidden(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    assert view.type_button.isHidden() and view.view_button.isHidden()
    assert not view.date_button.isHidden() and not view.from_button.isHidden()
    assert [c.text() for c in view.files.chips.chips.values()] == ["All", "Excel 2", "PDF 1", "Links 3"]
    view.files.chips.chips["PDF"].click()
    settle()
    assert heads(view) == ["PDF 1"] and chosen(view) == "Pump curve rev B.pdf"
    view.set_kind("email")
    assert not view.type_button.isHidden() and not view.view_button.isHidden()
    view.set_kind("file")
    assert heads(view) == ["PDF 1"]  # the chip stays picked
    # a typed type: is still a filter chip, and narrows the table to the files its records keep
    view.files.chips.chips[""].click()
    type_in(view, "type:excel ")
    assert view.filters.types == {"sheet"} and view.box.text() == ""
    chips = [view.chip_row.itemAt(i).widget().text() for i in range(view.chip_row.count()) if view.chip_row.itemAt(i).widget()]
    assert chips[0].startswith("Type: Excel")
    # by each file's record: the link to rev C is a link there, so it's not an Excel file to type:excel
    assert names(view) == ["Weld map.xlsx"] and view.kinds.tabText(1) == "Files  1"


def test_group_and_sort_are_kept_and_shared_with_the_work_window(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    assert not view.files.group_button.isHidden() and view.files.group_button.text() == "Group: Type"
    model = browse.ctx.model()
    view.files.set_group("none")
    assert heads(view) == ["All files 6"] and work_files.read_view(browse.conn) == ("none", "newest")
    view.files.tree._keep_columns()  # the columns kept, as a drag of a column's edge keeps them
    assert browse.ctx.model() is model  # kept in app_state alone (keep_state), so the shared Model isn't read again
    # picked in Find files, read by a work window
    win = work_window.open_work_window(browse, f.work.crane)
    settle()
    page = win.workspace.files
    assert (page.group, page.sort) == ("none", "newest")
    # picked in the work window, read by Find files when it draws
    page.set_sort("name")
    view.refresh(keep=True)
    assert view.files.sort == "name" and view.files.sort_button.text() == "Name"
    assert names(view) == sorted(names(view), key=str.casefold)


def test_a_kind_chip_stays_with_the_table_while_searching(setup):
    """A chip picked, then a search: the table and its chips stay, counting what's found, so the chip can be unpicked;
    its own line says what's hidden. Esc's second step and Ctrl+Backspace clear the chip."""
    browse, f = setup
    view = files_tab(browse, f.work.project)
    view.files.chips.chips["Links"].click()
    settle()
    type_in(view, "pump")
    assert view.stack.currentWidget() is view.files and view.kinds.tabText(1) == "Files  1"
    assert chips(view) == ["All", "PDF 1", "Links 0"] and view.files.chips.chips["Links"].isChecked()
    assert heads(view) == [] and empty_words(view) == "None of the 1 found is under Links. All shows them."
    view.files.chips.chips[""].click()
    settle()
    assert heads(view) == ["Found 1"] and chosen(view) == "Pump curve rev B.pdf"
    # nothing found at all: the table's own line, under its chips
    type_in(view, "zzqx")
    view.wait_for_second()
    assert view.stack.currentWidget() is view.files and chips(view) == ["All"] and heads(view) == []
    assert empty_words(view) == "No file here has those words. Esc clears them; Esc again, the filters and the chip."
    # Esc clears the words, then the filters, the scope, the tab and the chip
    type_in(view, "")
    view.files.chips.chips["Links"].click()
    type_in(view, "pump")
    QTest.keyClick(view.box, Qt.Key.Key_Escape)
    assert view.query == "" and heads(view) == ["Links 3"]
    QTest.keyClick(view.box, Qt.Key.Key_Escape)
    assert view.kind == "all" and view.files.kind == ""
    QTest.keyClick(view, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert view.kind == "file" and heads(view) == HEADS
    # Ctrl+Backspace too
    view.files.chips.chips["PDF"].click()
    settle()
    view.clear_filters()
    assert view.files.kind == "" and heads(view) == HEADS


def test_a_files_link_clears_what_hides_it_then_chooses_it(setup):
    """A ``pick:file:`` link (the header's, an email preview's): a Date, From or typed filter that leaves the file out is
    cleared, and a kind chip that hides it, and the file is chosen, a folded version under its row too."""
    browse, f = setup
    view = files_tab(browse, f.work.project)
    view.filters.sources = {"Email attachment"}  # From: the weld map alone
    view.refresh()
    assert names(view) == ["Weld map.xlsx"]
    view.on_link(QUrl(f"pick:file:{f.pump}"))
    assert chosen(view) == "Pump curve rev B.pdf" and not view.filters.count()
    view.files.chips.chips["Links"].click()
    settle()
    view.on_link(QUrl(f"pick:file:{f.pump}"))
    assert chosen(view) == "Pump curve rev B.pdf" and view.files.kind == "" and heads(view) == HEADS
    view.on_link(QUrl(f"pick:file:{f.rev_b_doc}"))
    assert chosen(view) == "Tie-in list rev B.xlsx" and item_of(view, "Tie-in list rev C.xlsx").isExpanded()


# ---- the outline's branch, Date and From ----
def test_the_outline_date_and_from_narrow_it(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    view._outline_picked(view._outline_item(f.work.crane))
    settle()
    assert view.kind == "file" and view.stack.currentWidget() is view.files
    assert sorted(names(view)) == sorted(["Tie-in list rev C.xlsx", "Weld map.xlsx", "Pump curve rev B.pdf", "Crane vendor's booking page"])
    assert view.count.text() == "4 files in Crane for the fan lift"
    # ↳ marks a row on a task under Find files' task, the branch's top's own too
    assert {r.arrow for r in view.files.rows} == {"↳"}
    view.filters.since = date(2026, 10, 3)  # Date: Tie-in list rev C came on 5 Oct; a link with no record has no date
    view.refresh()
    assert names(view) == ["Tie-in list rev C.xlsx"]
    view.filters.since = None
    view.filters.sources = {"Email attachment"}  # From
    view.refresh()
    assert names(view) == ["Weld map.xlsx"]


def test_pins_in_a_subtasks_branch_are_find_files_tasks(setup):
    """In a subtask's branch the fold and the pins are Find files' task's: a version pinned on it stands as its own row,
    and P unpins it; one pinned only on the subtask folds."""
    browse, f = setup
    view = files_tab(browse, f.work.project)
    head = next(r for r in view.files.rows if r.name == "Tie-in list rev C.xlsx")
    rev_a = next(o for o in head.older if o.name == "Tie-in list rev A.xlsx")
    pins.set_pinned(browse.conn, f.work.project, rev_a.document, True)
    view.files_changed()
    view._outline_picked(view._outline_item(f.work.crane))
    settle()
    assert heads(view)[0] == "Pinned 1" and names(view)[0] == "Tie-in list rev A.xlsx"
    rev_c = next(r for r in view.files.rows if r.name == "Tie-in list rev C.xlsx")
    assert [o.name for o in rev_c.older] == ["Tie-in list rev B.xlsx"]
    choose(view, "Tie-in list rev A.xlsx")
    assert buttons(view)[-1] == "Unpin"
    view.act("pin")
    assert pins.pins_of(browse.conn, f.work.project) == [] and view.foot.text() == "Unpinned Tie-in list rev A.xlsx."
    assert "Pinned 1" not in heads(view)
    # pinned on the subtask alone, it's not Find files' pin: it folds under its newest
    pins.set_pinned(browse.conn, f.work.crane, rev_a.document, True)
    view.files_changed()
    assert "Pinned 1" not in heads(view) and "Tie-in list rev A.xlsx" not in [r.name for r in view.files.rows]
    rev_c = next(r for r in view.files.rows if r.name == "Tie-in list rev C.xlsx")
    assert [o.name for o in rev_c.older] == ["Tie-in list rev B.xlsx", "Tie-in list rev A.xlsx"]


def _row(key: str, task: str, name: str, older=()) -> FileRow:
    return FileRow(f"doc:{key}", task, key, "Linked file", "pdf", "PDF", name, older=list(older))


def test_the_branch_keeps_its_own_rows_and_versions_above_it_dont_hide_them():
    """``branch``: a row on a task above the branch goes; a file of the branch folded under a newer version above it stands
    in its place, with the branch's older versions; a version above isn't kept under a file of the branch; Find files'
    task's pins come first, whatever the branch, and the rows are folded again by them; ↳ marks a row under Find files'
    task."""
    rev_a = _row("D2", "T2", "Plan rev A.pdf")
    rev_b = _row("D3", "T1", "Plan rev B.pdf", [rev_a])  # the newest, on the task above the branch
    sketch = _row("D4", "T2", "Sketch.pdf", [_row("D5", "T1", "Sketch (old).pdf")])
    other = _row("D6", "T1", "Other.pdf")
    out = task_view_files.branch([rev_b, sketch, other], {"T2", "T3"}, ["D4"], "T0")
    assert [r.name for r in out] == ["Plan rev A.pdf", "Sketch.pdf"]
    assert [r.older for r in out] == [[], []] and [r.pin for r in out] == [-1, 0] and [r.arrow for r in out] == ["↳", "↳"]
    assert sketch.older and sketch.pin == -1  # the rows gathered are left as they were (the work window's are the same kind)
    assert task_view_files.branch([rev_b, sketch, other], set(), [], "T0") == []
    # pinned on Find files' task, a version stands as its own row; pinned on the branch's top only, it folds
    plan_c = _row("D7", "T2", "Plan rev C.pdf", [_row("D8", "T2", "Plan rev B.pdf"), _row("D9", "T3", "Plan rev A.pdf")])
    plan_c.pin = 0  # as file_list.rows pinned it on the branch's top
    out = task_view_files.branch([plan_c], {"T2", "T3"}, ["D9"], "T2")
    assert [(r.name, r.pin, r.arrow) for r in out] == [("Plan rev C.pdf", -1, ""), ("Plan rev A.pdf", 0, "↳")]
    assert [o.name for o in out[0].older] == ["Plan rev B.pdf"]
    out = task_view_files.branch([plan_c], {"T2", "T3"}, [], "T2")
    assert [r.name for r in out] == ["Plan rev C.pdf"] and [o.name for o in out[0].older] == ["Plan rev B.pdf", "Plan rev A.pdf"]


# ---- typing (decision 1360) ----
def test_typing_lists_whats_found_best_first_and_enter_opens_it(setup, qapp):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    type_in(view, "pump")
    assert heads(view) == ["Found 1"] and chosen(view) == "Pump curve rev B.pdf"
    assert view.files.group_button.isHidden() and view.files.sort_button.isHidden()
    assert "Pump curve rev B.pdf" in view.preview_page.toPlainText()
    QTest.keyClick(view.box, Qt.Key.Key_Return)
    finish(qapp)
    assert browse.started == ["\\\\fileserver\\eng\\Pump curve rev B.pdf"]
    assert "Opened Pump curve rev B.pdf" in view.foot.text()
    used = [tuple(r) for r in browse.conn.execute("SELECT document, task, action FROM document_uses ORDER BY id DESC LIMIT 1")]
    assert used == [(f.pump, f.work.project, "open")]  # kept on Find files' task
    # a link with no record, found by its words, below what the search found
    type_in(view, "booking")
    assert names(view) == ["Crane vendor's booking page"] and buttons(view) == ["Open link", "Copy link"]
    QTest.keyClick(view.box, Qt.Key.Key_Return)
    assert browse.started[-1] == "https://crane.example.com/booking"
    # clearing the box brings Group and Sort back
    type_in(view, "")
    assert heads(view) == HEADS and not view.files.group_button.isHidden()


def test_up_and_down_in_the_box_move_in_the_table(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    type_in(view, "rev")
    rows = shown_rows(view)
    assert len(rows) > 2 and chosen(view) == rows[0]
    QTest.keyClick(view.box, Qt.Key.Key_Down)
    QTest.keyClick(view.box, Qt.Key.Key_Down)
    assert chosen(view) == rows[2]
    QTest.keyClick(view.box, Qt.Key.Key_Up)
    assert chosen(view) == rows[1]
    QTest.keyClick(view.box, Qt.Key.Key_PageUp)
    assert chosen(view) == rows[0]


def test_the_second_tiers_finds_arrive_below_keeping_the_row_chosen(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    type_in(view, "rev")
    QTest.keyClick(view.box, Qt.Key.Key_Down)
    before, picked = names(view), chosen(view)
    assert picked != shown_rows(view)[0] and "Weld map.xlsx" not in before
    weld = view.by_key[("file", f.weld)]
    view._token += 1
    view._second_done(view._token, (view.query, [finder.Hit(weld, 1.0, in_text=True, second=True)]))
    assert names(view) == [*before, "Weld map.xlsx"] and chosen(view) == picked
    assert heads(view) == [f"Found {len(before) + 1}"] and view.kinds.tabText(1) == f"Files  {len(before) + 1}"


def test_a_row_with_no_record_chosen_keeps_its_place_when_the_second_tier_arrives(setup):
    """The second tier's finds arrive below the rows with no record, so one chosen doesn't move on screen."""
    browse, f = setup
    view = files_tab(browse, f.work.project)
    type_in(view, "crane")
    rows = shown_rows(view)
    assert len(rows) > 1 and rows[-1] == "Crane vendor's booking page" and "Weld map.xlsx" not in rows
    item = choose(view, "Crane vendor's booking page")
    y = view.files.tree.visualItemRect(item).top()
    weld = view.by_key[("file", f.weld)]
    view._token += 1
    view._second_done(view._token, (view.query, [finder.Hit(weld, 1.0, in_text=True, second=True)]))
    settle()
    assert shown_rows(view) == [*rows, "Weld map.xlsx"] and chosen(view) == "Crane vendor's booking page"
    assert view.files.tree.visualItemRect(item_of(view, "Crane vendor's booking page")).top() == y


def test_a_version_found_shows_its_row_open(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    assert not item_of(view, "Tie-in list rev C.xlsx").isExpanded()
    type_in(view, "rev a")
    head = item_of(view, "Tie-in list rev C.xlsx")
    assert head.isExpanded() and [head.child(i).data(0, LINE_ROLE).title for i in range(head.childCount())] == [
        "Tie-in list rev B.xlsx", "Tie-in list rev A.xlsx"]
    found = view.files.tree.topLevelItem(0)
    view.files.tree._clicked(found, 0)  # Found's head never folds
    assert found.isExpanded()


# ---- P, the preview, the menu and the drag ----
def test_p_pins_on_find_files_task(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    choose(view, "Pump curve rev B.pdf")
    assert buttons(view)[-1] == "Pin"
    key(view.files.tree, Qt.Key.Key_P, text="p")
    assert pins.pins_of(browse.conn, f.work.project) == [f.pump]
    assert view.foot.text().endswith("it's first on the Files tab and Overview.")  # Find files has no At hand
    assert heads(view)[0] == "Pinned 1" and chosen(view) == "Pump curve rev B.pdf" and buttons(view)[-1] == "Unpin"
    view.act("pin")  # Alt+P from the box, or the preview's button
    assert pins.pins_of(browse.conn, f.work.project) == []


def test_the_preview_follows_the_row_a_row_with_no_record_too(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    choose(view, "Weld map.xlsx")
    text = view.preview_page.toPlainText()
    assert "Weld map.xlsx" in text and "Rig the east cell first" in text
    choose(view, "Crane vendor's booking page")
    text = view.preview_page.toPlainText().replace("\u200b", "")
    assert "Crane vendor's booking page" in text and "crane.example.com/booking" in text and "Crane for the fan lift" in text
    assert buttons(view) == ["Open link", "Copy link"]
    view.act("copylink")
    assert QGuiApplication.clipboard().text() == "https://crane.example.com/booking"
    # Space isn't bound here: no file card in Find files
    key(view.files.tree, Qt.Key.Key_Space, text=" ")
    assert "card" not in view.foot.text()
    # typing in the table goes to the box
    key(view.files.tree, Qt.Key.Key_W, text="w")
    assert view.box.text() == "w" and view.query == "w"


def test_a_file_the_table_finds_missing_is_find_files_missing(setup, qapp):
    """The table opens and shows a file of Find files' records through Find files: one not at its path is marked missing,
    so the preview warns, ``is:missing`` lists it and it doesn't drag."""
    browse, f = setup
    view = files_tab(browse, f.work.project)
    view.exists = lambda _path: False
    choose(view, "Pump curve rev B.pdf")
    view.act("open")
    finish(qapp)
    assert "isn't at" in view.foot.text() and f.pump in view.missing and browse.started == []
    choose(view, "Pump curve rev B.pdf")
    assert "Not found at its path" in view.preview_page.toPlainText()
    assert view.files.drag_mime(view.chosen_row()) is None
    type_in(view, "is:missing ")
    assert view.filters.missing and names(view) == ["Pump curve rev B.pdf"]
    # found again: it opens, and it's no longer missing
    view.exists = lambda _path: True
    choose(view, "Pump curve rev B.pdf")
    view.act("open")
    finish(qapp)
    assert f.pump not in view.missing and browse.started == ["\\\\fileserver\\eng\\Pump curve rev B.pdf"]
    # Show in File Explorer, with the file gone, marks it too
    browse.reveal = lambda path: False
    view.clear_filters()
    choose(view, "Weld map.xlsx")
    view.act("show")
    assert f.weld in view.missing and "isn't at" in view.foot.text()


def test_the_palettes_group_by_is_the_tables_on_the_files_tab(setup):
    from docrepo.ui.palette import Command

    browse, f = setup
    view = files_tab(browse, f.work.project)
    cmds = {c.name: c for c in view._group_commands(Command)}
    assert list(cmds) == ["Group by type", "Group by subtask", "Group by month", "Group by none"]
    cmds["Group by none"].run()
    assert heads(view) == ["All files 6"] and work_files.read_view(browse.conn)[0] == "none"
    view.set_kind("note")
    assert "Group by date added" in [c.name for c in view._group_commands(Command)]


def test_the_tables_menu_and_drag_are_find_files(setup):
    browse, f = setup
    view = files_tab(browse, f.work.project)
    item = choose(view, "Pump curve rev B.pdf")
    menu = view.files.tree.row_menu(item)
    words = [a.text() for a in menu.actions() if a.text()]
    assert words[:4] == ["Open", "Show in File Explorer", "Copy path", "Pin"]
    assert words[4] == "Remove from Crane for the fan lift…"  # file_menu's lines, reaching the task it's on
    mime = view.files.drag_mime(view.chosen_row())
    assert file_drag.came_from(mime) == f"findfiles:{f.work.project}"  # its own drop zones don't take it back


# ---- the ways in ----
def test_show_type_link_and_the_links_group_open_it_on_links(setup):
    browse, f = setup
    view = find_files(browse, f.work.project, "link")
    assert view.kind == "file" and view.files.kind == "Links" and not view.filters.types
    assert heads(view) == ["Links 3"]
    view.close()
    browse.on_link(QUrl(f"taskviewlinks:{f.work.project}"))
    view = browse.task_views[f.work.project]
    assert view.kind == "file" and heads(view) == ["Links 3"]


def test_overviews_show_all_opens_the_table(setup):
    browse, f = setup
    view = find_files(browse, f.work.project)
    assert view.is_overview()
    i = next(n for n, r in enumerate(view.list.rows) if r.kind == "more")
    assert view.list.rows[i].label == "Show all 6 files"
    view.act("open", i)
    assert view.kind == "file" and view.stack.currentWidget() is view.files and heads(view) == HEADS


def test_closing_find_files_keeps_its_size_and_the_shared_model(setup):
    """Its size and place are app_state only, kept with ``ctx.keep_state`` (release 5.309, decision 1492): closing it
    reads nothing again at the next ``ctx.model()``."""
    from docrepo import db
    from docrepo.ui.task_view import GEOMETRY_KEY

    browse, files = setup
    view = find_files(browse, files.work.crane)
    shared = browse.ctx.model()
    view.close()
    settle()
    assert db.get_state(browse.conn, GEOMETRY_KEY) and browse.ctx.model() is shared
