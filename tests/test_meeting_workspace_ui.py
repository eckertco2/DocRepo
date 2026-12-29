"""The meeting workspace, offscreen (release 5.314; the design workspace's ``docs/mods/meeting-workspace-build-plan.md``,
section 6, decisions 1509 to 1522): Process with Copilot's Settle… opening it, and a file that can't be used; Screen by keys, its
More, words and person; Group's drops, keys and menus, each to the same end, its fields, Under and notes; its three columns at
1440, 960 and 700 px; closed and opened mid-way; the tasks made, taken back, and refused; and what a change costs. Then, as
the Settle proposals window's tests had them, the From the meeting block's turns and the transcript view. The made-up debrief
only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from dataclasses import replace  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel  # noqa: E402

from docrepo import meeting_file, meeting_groups, meeting_steps, notes_page, tagged, tasks, tree_files, usage_count  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo import meeting_prepare as mp  # noqa: E402
from docrepo.meeting_groups import NEW, OUT  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import confirm, meeting_guide, meeting_workspace, motion, workspace_screen  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.meeting_workspace import EXECUTE, GROUP, SCREEN  # noqa: E402
from docrepo.ui.meeting_workspace_parts import LIST, STRIP, WIDE  # noqa: E402
from docrepo.ui.task_box import TaskBox  # noqa: E402
from test_meeting_steps import AT, MEETING, NORMALIZE, PROPOSALS, RECORD, WHEN, World, debrief  # noqa: E402

NOW = datetime(2026, 12, 15, 10, 0)
K = Qt.Key
CTRL, SHIFT, NONE = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def w(qapp, sample_root, tmp_path):
    conn, root, fs = sample_root
    folder = tmp_path / "Copilot"
    folder.mkdir()
    world = World(conn, root, fs, folder)
    tagged.add_label(conn, "V-110", AT, "Isolation valve", aliases=["V110"])
    world.meeting = debrief(world)
    world.ctx = AppContext(conn, root, fs, world.settings, notify=lambda t, m: None, now=lambda: NOW)
    world.capture = CaptureWindow(world.ctx)
    world.browse = BrowseWindow(world.ctx, world.capture)
    world.browse.show_browse()
    yield world
    for win in (meeting_workspace.workspace_of(world.browse), getattr(world.browse, "transcript_view", None),
                meeting_guide.guide_of(world.browse)):
        if win is not None:
            win.close()
            win.deleteLater()
    world.browse.meetings_timer.stop()
    world.capture._draft_timer.stop()
    world.capture.hide()
    world.capture.deleteLater()
    world.browse.hide()
    world.browse.deleteLater()


def kept(w, proposals: str = PROPOSALS) -> None:
    """The debrief confirmed and its record kept, meeting-reconcile's proposals in Copilot's folder (the record written
    after the confirmation, as meeting-reconcile writes it, so Process with Copilot counts it)."""
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("record.md", RECORD)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error
    w.drop("proposals.json", proposals)


def progress(w) -> mg.Progress:
    return mg.progress(w.conn, w.root, w.settings, w.model(), w.meeting, NOW.date())


def opened(w, width: int = 1440) -> meeting_workspace.MeetingWorkspace:
    win = meeting_workspace.open_workspace(w.browse, w.meeting)
    assert win.isVisible() and win.empty is None
    win.resize(width, 860)
    QApplication.processEvents()
    return win


def changed(**items) -> str:
    """The debrief's proposals with some items' fields changed: ``A1={"note": ...}``."""
    data = json.loads(PROPOSALS)
    for x in data["items"]:
        x.update(items.get(x["id"], {}))
    return json.dumps(data)


def texts(widget) -> str:
    QApplication.processEvents()
    return " | ".join(x.text() for x in widget.findChildren(QLabel) if x.isVisibleTo(widget) and x.text())


def key(win, k, mods=NONE) -> None:
    QTest.keyClick(win, k, mods)
    QApplication.processEvents()


def settled_files(w) -> list:
    return sorted((w.root / tree_files.IMPORTS).glob("*proposals settled*.json"))


def rows_of(win) -> list[list[str]]:
    return [list(b.rows) for b in win.groups.ws.blocks]


def drop(win, rows: list[str], onto: str) -> None:
    """A real drag's events, but for the pointer: the drag begun on the first row's card, let go over a block, the new task's
    place, the list or Screen's head."""
    gv, lv = win.group_view, win.list_view
    card = next((f.cards[rows[0]] for f in gv.board.frames if rows[0] in f.cards), None) or lv.cards[rows[0]]
    win.picked = list(rows)

    def run(drag) -> None:
        if onto == OUT:
            target = lv if lv.isVisible() else win.columns[SCREEN].head
            at = QPointF(5, 5)
        else:
            target = gv.board
            at = QPointF((gv.board.new if onto == NEW else gv.frame(onto)).geometry().center())
        action = Qt.DropAction.MoveAction
        enter = QDragEnterEvent(at.toPoint(), action, drag.mimeData(), Qt.MouseButton.LeftButton, NONE)
        QApplication.sendEvent(target, enter)
        if enter.isAccepted():
            QApplication.sendEvent(target, QDropEvent(at, action, drag.mimeData(), Qt.MouseButton.LeftButton, NONE))

    win.run_drag = run
    win.drag_cards(card, QPoint(4, 4))
    QApplication.processEvents()


# ---- Process with Copilot's review step (call H1; the meeting's bar's until release 5.297) ----
def test_the_guides_review_offers_settle_once_the_record_is_kept_and_opens_the_workspace(w):
    mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, NOW)
    w.drop("proposals.json", PROPOSALS)
    w.drop("normalize.json", NORMALIZE)
    assert progress(w).current.kind == mg.SPEAKERS  # the proposals wait for the speaker map and the record
    kept(w)
    guide = meeting_guide.open_guide(w.browse, w.meeting)
    assert guide.progress.current.kind == mg.REVIEW and guide.default_button.text() == "Settle…"
    assert guide.default_button.isEnabled()
    shown = texts(guide)
    assert "14 proposals: 9 follow-ups, 2 decisions, 1 question, 2 spellings." in shown
    assert "Follow-ups your notes back start approved." in shown
    QTest.keyClick(guide, K.Key_Return)  # Enter: the current step's first button
    win = meeting_workspace.workspace_of(w.browse)
    assert win is not None and win.isVisible() and win.open_at == SCREEN


def test_a_refused_file_says_why_and_the_workspace_shows_its_empty_state(w):
    kept(w)
    (w.folder / f"{w.meeting}-proposals.json").write_text(PROPOSALS.replace(MEETING, "T000999"), encoding="utf-8")
    guide = meeting_guide.open_guide(w.browse, w.meeting)
    assert guide.progress.current.kind == mg.REVIEW and not guide.default_button.isEnabled()
    assert "wrong-meeting" in texts(guide) and f"/meeting-reconcile {w.meeting}" in texts(guide)
    win = meeting_workspace.open_workspace(w.browse, w.meeting)
    assert win.empty is not None
    shown = texts(win)
    assert "The proposals can't be used" in shown and "wrong-meeting" in shown
    assert f"/meeting-reconcile {w.meeting}" in shown
    win.copy_button.click()
    assert QApplication.clipboard().text() == win.pack_path() and win.pack_path().endswith(w.meeting)
    key(win, K.Key_Escape)
    assert not win.isVisible()


# ---- Screen (1510 to 1514) ----
def test_enter_goes_through_the_whole_list_approving_and_down_leaves_a_row_as_it_is(w):
    kept(w)
    win = opened(w)
    sv, g = win.screen_view, win.groups
    assert sv.order() == [*(f"A{i}" for i in range(1, 10)), "D1", "D2", "Q1", "V1", "V2"]
    assert sv.current == "A1" and g.approved("A1") and not g.approved("A9") and not g.approved("D2")
    assert sv.counts.text() == "8 approved, 1 left out. Also approved: 3 of 5 from this meeting"
    for x in sv.order():  # Enter approves what isn't and goes on; Down goes past what is
        assert sv.current == x
        key(win, K.Key_Down if g.approved(x) else K.Key_Return)
    assert sv.current == "V2" and all(g.approved(x) for x in sv.order())
    assert sv.counts.text() == "9 approved, 0 left out. Also approved: 5 of 5 from this meeting"
    key(win, K.Key_Return)  # on one approved: taken back, and stays
    assert sv.current == "V2" and not g.approved("V2")
    key(win, K.Key_Space)  # Space: as Enter, without moving
    assert g.approved("V2") and sv.current == "V2"
    key(win, K.Key_Home)
    key(win, K.Key_Space)
    assert sv.current == "A1" and not g.approved("A1")
    key(win, K.Key_Up)
    assert sv.current == "A1"


def test_a_row_says_what_was_said_and_what_the_notes_say_and_no_owner_or_due(w):
    kept(w, changed(A1={"note": "Tom: work order history for the pump, by Thursday"}, A5={"source": "conflict"}))
    win = opened(w)
    a1, a4, a9 = (win.screen_view.rows[x].state for x in ("A1", "A4", "A9"))
    assert a1.note == "Tom: work order history for the pump, by Thursday" and a4.note == "" and a9.note is None
    assert [t[0] for t in a1.turns] == ["T010", "T011"] and all(who and said for _t, who, said in a1.turns)
    assert win.screen_view.rows["A5"].state.chips == (workspace_screen.CONFLICT,)
    shown = repr([r.state for x, r in win.screen_view.rows.items() if x[0] == "A"])
    assert "2026-12-17" not in shown and "T040" not in shown
    q, v = win.screen_view.rows["Q1"].state, win.screen_view.rows["V2"].state
    assert q.lines == ("For Mike Ortiz, on their agenda",) and v.lines and "vocabulary.md" in v.lines[0]
    assert "as confirmed" in win.turn_tip("T030") and "T030" in win.turn_tip("T030")


def test_more_opens_a_long_row_and_less_shuts_it(w):
    kept(w, changed(A1={"cites": ["T007", "T010", "T011", "T015", "T021", "T030", "N"]}))
    win = opened(w, 960)
    row = win.screen_view.rows["A1"]
    was = row.height()
    assert row.can_open()
    below = win.screen_view.rows["A2"].y()
    key(win, K.Key_Right)
    assert row.opened and row.height() > was and win.screen_view.rows["A2"].y() == below + row.height() - was
    key(win, K.Key_Left)
    assert not row.opened and row.height() == was


def test_f2_edits_the_words_and_escape_puts_them_back(w):
    kept(w)
    win = opened(w)
    key(win, K.Key_F2)
    edit = win.screen_view.rows["A1"].editor
    assert edit.text() == "Pull the pump's work order history" and win.focusWidget() is edit
    edit.setText("Get the pump's history")
    key(edit, K.Key_Return)
    assert win.groups.words("A1") == "Get the pump's history" and win.screen_view.current == "A1" and win.groups.approved("A1")
    key(win, K.Key_F2)
    edit = win.screen_view.rows["A1"].editor
    edit.setText("no")
    key(edit, K.Key_Escape)
    assert win.groups.words("A1") == "Get the pump's history" and win.isVisible()
    edit = win.screen_view.edit("V2")  # a spelling's is its term
    assert edit.text() == "P-204A"
    edit.setText("P-204")
    win.close()  # what's typed is kept as the window closes
    assert opened(w).groups.choice("V2").term == "P-204"


def test_a_question_for_no_one_asks_who_as_its_approved(w):
    kept(w, changed(Q1={"person": "Somebody Else"}))
    win = opened(w)
    sv = win.screen_view
    assert sv.rows["Q1"].state.chips == (workspace_screen.NEEDS_PERSON,) and not win.groups.approved("Q1")
    sv.go_to("Q1")
    key(win, K.Key_Return)
    picker = win.popup
    assert isinstance(picker, workspace_screen.PersonPicker) and picker.isVisible() and not win.groups.approved("Q1")
    picker.search.setText("mike")
    key(picker.search, K.Key_Return)
    assert win.groups.approved("Q1") and win.groups.choice("Q1").person == "P004" and sv.current == "V1"
    assert sv.rows["Q1"].state.lines == ("For Mike Ortiz, on their agenda",)


def test_what_the_check_stopped_is_a_closed_line_without_its_words(w):
    data = json.loads(PROPOSALS)
    data["items"][2]["cites"] = ["T999"]
    kept(w, json.dumps(data))
    win = opened(w)
    assert "A3" not in win.screen_view.rows
    lead, lines = win.stopped_words()
    assert lead == "1 more stopped by the check, so not offered" and "Follow-up A3" in lines[0]
    assert data["items"][2]["text"] not in repr(lines)
    fold = win.screen_view.stopped
    was = fold.height()
    QTest.mouseClick(fold, Qt.MouseButton.LeftButton)
    assert fold.opened and fold.height() > was


def test_the_words_are_drawn_as_text_never_markup(w):
    words = '<u>Click</u> <b>me</b> &amp; "that"'
    kept(w, changed(A1={"text": words, "note": "<i>said</i>"}))
    win = opened(w)
    assert win.screen_view.rows["A1"].state.words == words
    win.open_column(GROUP)
    win.move(["A1"], NEW)
    frame = win.group_view.board.frames[0]
    assert frame.name.text() == words and words in win.groups.view(frame.block()).notes
    assert all(x.textFormat() == Qt.TextFormat.PlainText for x in (win.title_label, win.who_label, win.toast.label))


# ---- Group (1515 to 1519) ----
def test_a_drop_a_key_and_a_menu_give_the_same_result(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)

    def pick(*rows: str) -> None:
        win.picked, win.cursor = list(rows), rows[-1]

    def by_menu(row: str, words: str) -> None:
        menu = win.menu_of(row)
        next(a for a in menu.actions() if a.text().startswith(words)).trigger()

    found = []
    for way in ("drop", "key", "menu"):
        steps = []
        if way == "drop":
            drop(win, ["A1", "A2"], NEW)
            steps.append(rows_of(win))
            drop(win, ["A3"], win.groups.ws.blocks[0].id)
            steps.append(rows_of(win))
            drop(win, ["A2"], NEW)  # from a block to a new one
            steps.append(rows_of(win))
            drop(win, ["A2"], win.groups.ws.blocks[0].id)  # and from block to block
            steps.append(rows_of(win))
            drop(win, ["A1"], OUT)
        elif way == "key":
            for rows, k in ((("A1", "A2"), K.Key_N), (("A3",), K.Key_1), (("A2",), K.Key_N), (("A2",), K.Key_1), (("A1",), K.Key_Backspace)):
                pick(*rows)
                key(win, k)
                steps.append(rows_of(win))
            steps.pop()
        else:
            pick("A1", "A2")
            by_menu("A1", "New task")
            steps.append(rows_of(win))
            by_menu("A3", "Move to 1.")
            steps.append(rows_of(win))
            by_menu("A2", "New task")
            steps.append(rows_of(win))
            by_menu("A2", "Move to 1.")
            steps.append(rows_of(win))
            by_menu("A1", "Remove from")
        steps.append(rows_of(win))
        found.append(steps)
        for _ in range(5):
            key(win, K.Key_Z, CTRL)
        assert rows_of(win) == [] and not win.group_view.undo_button.isEnabled()
    assert found[0] == found[1] == found[2]
    assert found[0] == [[["A1", "A2"]], [["A1", "A2", "A3"]], [["A1", "A3"], ["A2"]], [["A1", "A3", "A2"]], [["A3", "A2"]]]


def test_a_drop_from_outside_or_on_its_own_block_does_nothing(w):
    from PySide6.QtCore import QMimeData

    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A1"], NEW)
    board = win.group_view.board
    mime = QMimeData()
    mime.setData("application/x-docrepo-follow-up", b"A2")
    at = board.new.geometry().center()
    enter = QDragEnterEvent(at, Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, NONE)
    QApplication.sendEvent(board, enter)
    assert not enter.isAccepted()  # no drag of this window's is going on
    drop(win, ["A1"], win.groups.ws.blocks[0].id)
    assert rows_of(win) == [["A1"]] and len(win.groups.history) == 1


def test_clicks_pick_one_more_or_a_run(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    cards = win.list_view.cards
    left = Qt.MouseButton.LeftButton
    QTest.mouseClick(cards["A2"], left)
    assert win.picked == ["A2"]
    QTest.mouseClick(cards["A4"], left, SHIFT)
    assert win.picked == ["A2", "A3", "A4"]
    QTest.mouseClick(cards["A3"], left, CTRL)
    assert win.acting() == ["A2", "A4"]
    assert win.group_view.board.new.button.text() == "Make one from the 2 picked"
    QTest.mouseClick(cards["A2"], left)
    assert win.picked == ["A2"]
    QTest.mouseClick(cards["A2"], left)
    assert win.picked == []
    win.picked = ["A2", "A4"]
    win._show_picks()
    win.group_view.board.new.button.click()
    assert rows_of(win) == [["A2", "A4"]] and cards["A2"].state.number == 1 and win.picked == []


def test_a_blocks_fields_change_it_and_undo_takes_them_back(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A4", "A1"], NEW)
    f, g = win.group_view.board.frames[0], win.groups
    assert (f.name.text(), f.owner.said(), f.due.text()) == ("Check stores for packing", "Tom Becker", "Thu 10 Dec")
    f.name.setText("Get the packing")
    key(f.name, K.Key_Return)
    f.due.setText("fri")
    key(f.due, K.Key_Return)
    v = g.view(g.ws.blocks[0])
    assert (v.name, v.due) == ("Get the packing", "2026-12-18") and f.due.text() == "Fri 18 Dec" and win.focusWidget() is win
    f.open_notes(True)
    assert f.notes.toPlainText() == v.notes and v.notes.startswith("- Check stores for packing")
    f.notes.setPlainText("- One line")
    f.commit()
    assert g.view(g.ws.blocks[0]).notes == "- One line"
    win.move(["A6"], g.ws.blocks[0].id)  # after an edit, one put in later joins the notes
    assert g.view(g.ws.blocks[0]).notes.splitlines()[0] == "- One line" and "coupling guard" in f.notes.toPlainText()
    picker = f.pick_owner()
    picker.search.setText("mike")
    key(picker.search, K.Key_Return)
    assert g.view(g.ws.blocks[0]).owner == "P004" and f.owner.said() == "Mike Ortiz"
    picker = f.pick_owner()
    key(picker.search, K.Key_Return)  # its first row: No owner
    assert g.view(g.ws.blocks[0]).owner == "" and f.owner.said() == "No owner"
    for _ in range(6):
        win.undo_move()
    assert f.name.text() == "Check stores for packing" and f.owner.said() == "Tom Becker" and f.due.text() == "Thu 10 Dec"


def test_two_owners_are_said_until_one_is_picked(w):
    kept(w, changed(A2={"owner": "P004"}))
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A1", "A2"], NEW)
    f = win.group_view.board.frames[0]
    assert f.clash.words == "Tom's and Mike's: pick who has it" and f.clash.isVisibleTo(win)
    win.edit_block(f.id, {"owner": "P003"})
    assert not f.clash.isVisibleTo(win) and f.owner.said() == "Tom Becker"


def test_a_due_that_cant_be_read_stops_make_and_goes_back_as_its_field_is_left(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A1"], NEW)
    f = win.group_view.board.frames[0]
    f.due.setFocus()
    f.due.setText("whenever")
    assert win.do_make() is None and "Task 1's Due can't be read" in win.toast.label.text() and settled_files(w) == []
    win.setFocus()
    QApplication.processEvents()
    assert f.due.text() == "Thu 17 Dec" and win.groups.view(win.groups.ws.blocks[0]).due == "2026-12-17"


def under(win, i: int) -> TaskBox:
    return win.group_view.board.frames[i].open_under()


def labels(box: TaskBox) -> list[str]:
    return [o.label for o in box.rows() if hasattr(o, "label")]


def test_under_makes_parents_and_offers_them_to_the_other_blocks(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A3"], NEW)
    win.move(["A4"], NEW)
    box = under(win, 0)
    box.edit.setText("Outage work")
    make = next(o for o in box.rows() if getattr(o, "label", "") == "+ Make “Outage work”")
    assert make.sub == "A new task, made by Make tasks"
    box._choose(make)
    box.edit.setText("January outage")
    assert "made by Make tasks" in next(o for o in box.rows() if getattr(o, "label", "") == "+ Make “January outage”").sub
    box._choose(next(o for o in box.rows() if getattr(o, "label", "") == "+ Make “January outage”"))
    box.edit.setText("")
    box._choose(next(o for o in box.rows() if getattr(o, "label", "") == "No parent"))
    QApplication.processEvents()
    f = win.group_view.board.frames[0]
    assert f.box is None and f.under.said() == "+ January outage › + Outage work"
    assert win.group_view.make_button.text() == "Make 8 tasks and 2 parents"
    box = under(win, 1)  # another block is offered them, and shares the one picked
    box.edit.setText("outage")
    assert {"+ January outage", "+ Outage work"} <= set(labels(box))
    row = next(o for o in box.rows() if getattr(o, "label", "") == "+ Outage work")
    assert row.sub == "New, in another task here"
    box._choose(row)
    QApplication.processEvents()
    assert win.group_view.board.frames[1].under.said() == "+ January outage › + Outage work"
    assert len(win.groups.used()) == 2


def test_a_loop_is_refused_as_its_picked(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A3"], NEW)
    win.move(["A4"], NEW)
    a, b = (x.id for x in win.groups.ws.blocks)
    win.put_under(a, ["Outage work"], meeting_file.TOP)
    top = win.groups.used()[0].id
    win.put_under(b, ["Valves"], top)  # Valves under Outage work
    win.groups_changed()
    valves = next(p.id for p in win.groups.used() if p.name == "Valves")
    before = meeting_groups.dumps(win.groups.ws)
    f = win.group_view.frame(a)
    box = f.open_under()
    assert box.makes == ["Outage work"]
    f._under_picked(valves)  # Outage work under Valves, which is under it
    assert "under itself" in win.toast.label.text() and f.box is box
    assert meeting_groups.dumps(win.groups.ws) == before
    f.close_under(keep=False)


def test_suggest_groups_and_ungroup_all_are_each_one_undo(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    gv = win.group_view
    gv.suggest_button.click()
    QApplication.processEvents()
    assert rows_of(win) and all(b.suggested for b in win.groups.ws.blocks) and gv.board.frames[0].suggested.isVisibleTo(win)
    made = rows_of(win)
    gv.ungroup_button.click()
    assert rows_of(win) == []
    gv.undo_button.click()
    assert rows_of(win) == made
    gv.undo_button.click()
    assert rows_of(win) == []


def test_the_list_brings_back_what_was_left_out_and_takes_one_of_the_owners(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    lv = win.list_view
    assert lv.left_button.text() == "Show the 1 left out" and "A9" not in lv.cards
    lv.left_button.click()
    out = next(x for x in lv.stack.items if isinstance(x, workspace_screen.LeftOut))
    QTest.mouseClick(out, Qt.MouseButton.LeftButton, NONE, out.link().center())
    assert win.groups.approved("A9") and "A9" in lv.cards and not lv.left_button.isVisibleTo(win)
    lv.add_line.setText("Order a spare seal kit")
    key(lv.add_line, K.Key_Return)
    assert win.groups.words("O1") == "Order a spare seal kit" and "O1" in lv.cards and "O1" in win.screen_view.rows
    assert win.group_view.make_button.text() == "Make 10 tasks" and lv.add_line.text() == ""


# ---- the columns (1521) ----
@pytest.mark.parametrize(("width", "beside", "blocks"), [(1440, LIST, 3), (960, STRIP, 2), (700, STRIP, 1)])
def test_three_columns_at_a_width(w, width, beside, blocks):
    kept(w)
    win = opened(w, width)
    cols = [win.columns[x] for x in (SCREEN, GROUP, EXECUTE)]

    def fits() -> None:
        QApplication.processEvents()
        assert cols[0].x() == 0 and cols[1].x() == cols[0].width() and cols[2].geometry().right() == win.width() - 1
        assert all(c.isVisibleTo(win) and c.head.isVisibleTo(win) for c in cols)

    fits()
    assert [c.mode for c in cols] == [WIDE, STRIP, STRIP] and cols[1].width() == 54
    key(win, K.Key_3, CTRL)
    assert win.open_at == SCREEN  # Execute waits for the tasks
    QTest.mouseClick(cols[1].head, Qt.MouseButton.LeftButton)
    fits()
    assert win.open_at == GROUP and [c.mode for c in cols] == [beside, WIDE, STRIP]
    for x in ("A1", "A2", "A3", "A4"):
        win.move([x], NEW)
    QApplication.processEvents()
    board = win.group_view.board
    assert board.columns(board.width()) == blocks
    assert len({f.x() for f in board.frames}) == blocks
    if beside == STRIP:  # the list stands in Group while there's something left to drag
        assert win.list_view.isVisibleTo(win.group_view) and win.columns[SCREEN].width() == 54
        drop(win, ["A2"], OUT)
        assert ["A2"] not in rows_of(win)
        win.move(win.groups.loose(), NEW)
        QApplication.processEvents()
        assert not win.list_view.isVisible()
        drop(win, ["A1"], OUT)  # and Screen's strip takes one back
        assert "A1" in win.groups.loose() and win.list_view.isVisible()
    else:
        assert win.columns[SCREEN].width() == 286 and win.list_view.isVisibleTo(win)
    key(win, K.Key_1, CTRL)
    fits()
    assert win.open_at == SCREEN and win.screen_view.isVisibleTo(win)


def test_the_columns_widen_with_motions_own_setting(w):
    kept(w)
    win = opened(w)
    try:
        motion.set_on(True)
        win.open_column(GROUP)
        going = motion.running(win, "columns")
        assert going is not None and going.duration() == motion.COLUMN_MS < 150
        assert win.columns[SCREEN].width() > win.columns[GROUP].width()
        motion.stop(win, "columns")
        assert win.columns[SCREEN].width() == 286
    finally:
        motion.set_on(False)
    win.open_column(SCREEN)
    assert motion.running(win, "columns") is None and win.columns[GROUP].width() == 54


# ---- kept as it's done (1520) ----
def test_closed_mid_way_it_opens_where_it_was(w):
    kept(w)
    win = opened(w)
    key(win, K.Key_Space)  # A1 left out
    win.screen_view.go_to("D2")
    key(win, K.Key_Return)
    win.open_column(GROUP)
    win.move(["A3", "A4"], NEW)
    win.put_under(win.groups.ws.blocks[0].id, ["Outage work"], meeting_file.TOP)
    win.groups_changed()
    win.group_view.board.frames[0].name.setText("The packing and the gasket")  # typed and not left: kept as it closes
    win.resize(720, 640)
    was = win.geometry()
    win.close()
    win.deleteLater()
    w.browse.meeting_workspace = None  # as after a restart
    win = meeting_workspace.open_workspace(w.browse, w.meeting)
    g = win.groups
    assert win.open_at == GROUP and not g.approved("A1") and g.approved("D2") and rows_of(win) == [["A3", "A4"]]
    assert g.view(g.ws.blocks[0]).name == "The packing and the gasket" and [p.name for p in g.used()] == ["Outage work"]
    assert win.size() == was.size()
    assert meeting_workspace.open_workspace(w.browse, w.meeting) is win  # raised as it is


def test_its_first_size_is_the_screens_less_a_margin(w):
    kept(w)
    win = meeting_workspace.open_workspace(w.browse, w.meeting)
    area = win.screen().availableGeometry()
    assert area.contains(win.geometry()) and win.width() == max(area.width() - 48, win.minimumWidth())


# ---- the tasks made (1520) ----
def test_by_keys_alone_from_the_first_row_to_the_tasks_made(w):
    kept(w)
    win = opened(w, 960)
    for _ in range(8):
        key(win, K.Key_Down)
    key(win, K.Key_Return)  # A9
    key(win, K.Key_Return, CTRL)  # Group them
    assert win.open_at == GROUP and win.focusWidget() is win
    key(win, K.Key_Down)
    key(win, K.Key_Down, SHIFT)
    key(win, K.Key_N)
    assert rows_of(win) == [["A1", "A2"]] and win.cursor == "A3"  # the next in no task, for the keys to go on with
    key(win, K.Key_1)
    key(win, K.Key_N)
    assert rows_of(win) == [["A1", "A2", "A3"], ["A4"]]
    key(win, K.Key_Up)
    key(win, K.Key_F2)
    assert win.focusWidget() is win.group_view.board.frames[1].name
    QTest.keyClicks(win.focusWidget(), "Look in stores")
    key(win.focusWidget(), K.Key_Return)
    assert win.group_view.make_button.text() == "Make 7 tasks"
    key(win, K.Key_Return, CTRL)
    assert win.still() and len(settled_files(w)) == 1
    titles = {t.title for t in Model(w.conn).tasks.values() if not t.discarded}
    assert "Look in stores" in titles and "Check stores for packing" not in titles
    key(win, K.Key_3, CTRL)
    assert win.open_at == EXECUTE


def test_make_tasks_makes_it_all_then_undo_puts_the_groups_back(w, monkeypatch):
    kept(w)
    win = opened(w)
    win.approve("Q1", True)
    win.open_column(GROUP)
    win.move(["A5", "A6"], NEW)
    win.put_under(win.groups.ws.blocks[0].id, ["Outage work"], meeting_file.TOP)
    win.groups_changed()
    assert win.group_view.make_button.text() == "Make 7 tasks and 1 parent"
    win.group_view.make_button.click()
    assert win.still() and len(settled_files(w)) == 1 and meeting_file.is_settled(w.conn, w.root, win.run.digest)
    lead, words, lines = win.made_lines()
    assert lead == "7 tasks made, and 1 parent task." and "1 decision and 1 agenda item" in words
    assert [x.head for x in lines][0] == "Parent" and len(lines) == 8
    m = Model(w.conn)
    made = next(t for t in m.tasks.values() if t.title == "Replace the V-110 packing at the next outage")
    line = next(x for x in lines if x.task == made.id)
    assert line.where == "No owner · under Outage work · 2 follow-ups" and line.head == made.id
    assert progress(w).current.kind == mg.PACK_OUT  # since release 5.299 (PO9) Pack out follows the settle
    win.open_column(SCREEN)  # to read only
    key(win, K.Key_Space)
    assert win.groups.approved("A1") and "Undo them in Group" in win.screen_view.counts.text() and win.screen_view.edit("A1") is None
    win.open_column(EXECUTE)
    assert "Outage work" not in [f.title for f in win.execute_view.board.tasks] and len(win.execute_view.board.tasks) == 7
    win.open_column(GROUP)
    asked = []
    monkeypatch.setattr(confirm, "run", lambda d: asked.append(d) or QDialog.DialogCode.Rejected)
    win.group_view.unmake_button.click()  # asked first since release 5.313, on Keep it
    assert win.still() and asked[0].stay.isDefault() and asked[0].stay.text() == "Keep it"
    assert asked[0].text_label.text() == ("1 parent task, 7 follow-ups, 1 decision and 1 agenda item will be taken back, and the proposals "
                                          "offered again with your choices.")
    monkeypatch.setattr(confirm, "run", lambda d: QDialog.DialogCode.Accepted)
    win.group_view.unmake_button.click()
    assert win.toast.label.text().startswith("Undid the settle: 1 parent task")
    assert not win.still() and win.open_at == GROUP and not meeting_file.is_settled(w.conn, w.root, win.run.digest)
    assert rows_of(win) == [["A5", "A6"]] and [p.name for p in win.groups.used()] == ["Outage work"]
    gone = [t for t in Model(w.conn).tasks.values() if t.title in ("Outage work", made.title)]
    assert gone and all(t.discarded for t in gone)


def test_ctrl_enter_in_a_tasks_notes_makes_the_tasks_with_whats_typed(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A1", "A2"], NEW)
    f = win.group_view.board.frames[0]
    f.open_notes(True)
    f.notes.setFocus()
    f.notes.setPlainText("Both by phone")
    key(f.notes, K.Key_Return, CTRL)
    assert win.still() and "Both by phone" in notes_page.get(w.conn, win.settled.follow_ups[0][0])


def test_undo_is_refused_naming_the_task_worked_on_since(w, monkeypatch):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.do_make()
    assert win.group_view.unmake_button.isEnabled()
    t = win.settled.follow_ups[0][0]
    tasks.update_task(w.conn, w.settings, t, at=NOW, via="test", state="In progress")
    monkeypatch.setattr(confirm, "run", lambda d: pytest.fail("Asked about an Undo that can't be done."))
    assert win.unmake() is None
    title = Model(w.conn).task(t).title
    assert win.toast.label.text() == f"Nothing was taken back, because of work done since. {title} ({t}): its state changed."
    win.refresh()
    assert not win.group_view.unmake_button.isEnabled() and win.group_view.undo_words.text().startswith("Can't be undone: ")
    assert win.still() and not Model(w.conn).task(t).discarded


def test_opened_again_after_the_tasks_are_made_it_shows_them_with_undo(w):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A5", "A6"], NEW)
    win.do_make()
    win.close()
    win = opened(w)
    assert win.still() and win.open_at == GROUP and rows_of(win) == [["A5", "A6"]] and len(win.made_lines()[2]) == 7
    assert win.group_view.unmake_button.isEnabled()
    w.conn.execute("DELETE FROM app_state WHERE key LIKE ?", (meeting_file.UNDO_KEY + "%",))  # as one from before release 5.313
    win = meeting_workspace.open_workspace(w.browse, w.meeting)
    win.load(w.meeting)
    # Release 5.315: with no Undo kept, Execute stands alone on the tasks made.
    assert win.empty is None and win.open_at == EXECUTE and win.alone and len(win.execute_view.board.tasks) == 7


def test_make_tasks_reads_the_file_again_first(w):
    kept(w)
    win = opened(w)
    win.approve("A9", True)
    win.open_column(GROUP)
    w.drop("proposals.json", PROPOSALS.replace("Fix the loose coupling guard", "Fix the coupling guard"))
    assert win.do_make() is None and settled_files(w) == []
    assert "changed since this window read them" in win.toast.label.text()
    assert not win.groups.approved("A9") and win.open_at == SCREEN  # the new file's own starts


def test_a_failure_while_making_leaves_the_groups_and_nothing_made(w, monkeypatch):
    kept(w)
    win = opened(w)
    win.open_column(GROUP)
    win.move(["A5", "A6"], NEW)
    win.put_under(win.groups.ws.blocks[0].id, ["Outage work"], meeting_file.TOP)
    win.groups_changed()
    before = {t.id for t in Model(w.conn).tasks.values()}
    from docrepo import edits

    monkeypatch.setattr(meeting_file, "settle", lambda *a, **k: (_ for _ in ()).throw(edits.EditError("That task is closed.")))
    assert win.do_make() is None and win.toast.label.text() == "That task is closed." and not win.still()
    assert {t.id for t in Model(w.conn).tasks.values()} == before and rows_of(win) == [["A5", "A6"]]


# ---- what a change costs (release 5.308's rule; the build plan's Speed) ----
def test_an_approve_and_a_move_commit_once_read_nothing_whole_and_redraw_what_changed(w, monkeypatch):
    kept(w)
    win = opened(w)
    counts = {"commits": 0, "reads": 0}
    real = Model.__init__
    monkeypatch.setattr(Model, "__init__", lambda m, conn: (counts.__setitem__("reads", counts["reads"] + 1), real(m, conn))[1])
    w.conn.set_trace_callback(lambda sql: counts.__setitem__("commits", counts["commits"] + sql.lstrip().upper().startswith("COMMIT")))
    try:
        painted: list[str] = []
        real_paint = workspace_screen.Row.paintEvent
        monkeypatch.setattr(workspace_screen.Row, "paintEvent", lambda r, e: (painted.append(r.row), real_paint(r, e))[1])
        win.screen_view.go_to("A4")
        QApplication.processEvents()
        painted.clear()
        key(win, K.Key_Space)
        assert counts == {"commits": 1, "reads": 0} and set(painted) <= {"A4"}
        win.open_column(GROUP)
        win.move(["A1", "A2"], NEW)
        win.move(["A3"], NEW)
        frames = list(win.group_view.board.frames)
        cards = dict(win.list_view.cards)
        counts.update(commits=0, reads=0)
        win.move(["A5"], win.groups.ws.blocks[1].id)
        assert counts == {"commits": 1, "reads": 0}
        assert win.group_view.board.frames == frames and win.list_view.cards == cards  # none made again
    finally:
        w.conn.set_trace_callback(None)


def test_making_reads_docs_db_whole_only_a_few_times_with_several_decisions(w, monkeypatch):
    data = json.loads(PROPOSALS)
    d = next(x for x in data["items"] if x["kind"] == "decision")
    data["items"] += [dict(d, id=f"D{n}", text=f"{d['text']} ({n})") for n in range(3, 7)]
    kept(w, json.dumps(data, indent=2))
    win = opened(w)
    for x in win.screen_view.order():
        win.approve(x, True)
    win.open_column(GROUP)
    from docrepo import edits, save

    reads = [0]
    real_init = Model.__init__
    monkeypatch.setattr(Model, "__init__", lambda m, conn: (reads.__setitem__(0, reads[0] + 1), real_init(m, conn))[1])
    writes = []
    for module, name in ((save, "write_pages"), (edits, "write_touched_pages"), (edits, "write_all_pages")):
        real = getattr(module, name)
        monkeypatch.setattr(module, name, lambda *a, _real=real, _name=name, **k: writes.append(_name) or _real(*a, **k))
    win.do_make()
    assert win.still() and len(win.settled.decisions) == 6
    assert reads[0] <= 9 and writes == ["write_touched_pages"]
    assert list(win.settled.pages) == [w.meeting]
    notes = notes_page.get(w.conn, w.meeting)
    assert all(f"({n})" in notes for n in range(3, 7))


# ---- a From the meeting block's turns (decision 1396, calls H4, H5 and H17) ----
def settled(w) -> str:
    """Every proposal settled as it starts, the rest accepted: A1's follow-up task."""
    kept(w)
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, Model(w.conn), w.meeting)
    choices = {k: replace(c, accepted=True)
               for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, choices, WHEN, [], run.known_turns())
    return next(t.id for t in Model(w.conn).tasks.values() if t.title == "Pull the pump's work order history")


def blocks(notes) -> list:
    b, out = notes.document().begin(), []
    while b.isValid():
        out.append(b)
        b = b.next()
    return out


def at(notes, block, words: str) -> QPoint:
    c = QTextCursor(block)
    c.setPosition(block.position() + block.text().index(words) + 1)
    return notes.cursorRect(c).center()


def test_a_turn_on_a_from_the_meeting_blocks_said_in_line_shows_its_words_and_opens_the_transcript(w):
    task = settled(w)
    w.browse.select("task", task)
    QApplication.processEvents()
    notes = w.browse.task_pane.notes
    assert not notes.show_added  # the quiet page
    lead = next(b for b in blocks(notes) if notes.kind(b) == "lead")
    assert notes.from_meeting(lead) == w.meeting and lead.blockNumber() not in notes._hidden  # the block's head shows (H17)
    said = next(b for b in blocks(notes) if b.text().startswith("Said in:"))
    assert said.text() == "Said in: T010 T011 Notes"
    notes.mark_addresses()
    marked = {(s.cursor.selectionStart(), s.cursor.selectionEnd()) for s in notes.extraSelections()}
    start = said.position() + said.text().index("T010")
    assert (start, start + 4) in marked and (said.position() + said.text().index("Notes"), said.position() + len(said.text())) in marked
    point = at(notes, said, "T010")
    assert notes.said_in_at(point) == (w.meeting, "T010")
    assert notes.said_in_at(at(notes, said, "Said")) is None
    tip = notes.turn_tip(w.meeting, "T010")
    assert "T010 · " in tip and "as confirmed" in tip and "Ctrl+click opens the transcript at T010." in tip
    assert notes.turn_tip(w.meeting, "Notes") == "Ctrl+click opens the meeting's notes."
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, CTRL, point)
    view = w.browse.transcript_view
    assert view.isVisible() and view.marked() == "T010"
    assert view.windowTitle() == "Meeting · Transcript · 2026-12-10 Pump trip debrief"
    view.close()
    assert "Said in: T010 T011 Notes" in notes_page.get(w.conn, task)  # the marks are never kept
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, CTRL, at(notes, said, "Notes"))
    QApplication.processEvents()
    assert w.browse.sel == ("task", w.meeting)


def test_a_said_in_line_outside_a_from_the_meeting_block_is_words(w):
    kept(w)
    other = next(t.id for t in Model(w.conn).tasks.values() if not t.discarded and not t.closed and not t.meeting)
    notes_page.put(w.conn, other, f"[Moved from the notes of the debrief](from:{w.meeting}/M20261210-1600)\nSaid in: T005", NOW)
    w.browse.select("task", other)
    QApplication.processEvents()
    notes = w.browse.task_pane.notes
    lead = next(b for b in blocks(notes) if notes.kind(b) == "lead")
    said = next(b for b in blocks(notes) if b.text().startswith("Said in:"))
    assert notes.from_meeting(lead) is None and lead.blockNumber() in notes._hidden  # a move's lead line stays hidden
    assert notes.said_in_at(at(notes, said, "T005")) is None


def test_the_transcript_view_says_when_theres_no_transcript_or_turn(w):
    from docrepo.ui import transcript_view

    task = settled(w)
    assert transcript_view.open_transcript(w.browse, w.meeting, "T999") is None
    assert "no turn T999" in w.browse.status.text()
    assert transcript_view.open_transcript(w.browse, task, "T010") is None
    assert "no transcript" in w.browse.status.text()


def test_what_is_counted_is_what_was_done(w, monkeypatch):
    """Release 5.322: the column it opens on isn't a use of it; keeping an item in Screen and moving one in Group are."""
    monkeypatch.setattr(usage_count, "active", usage_count.Counter(NOW.date))

    def done(run) -> set[str]:
        usage_count.begin("key", "workspace")
        run()
        usage_count.begin("click")
        found = {f for _, _, f, _ in usage_count.active.counts if f.startswith("meeting.")}
        usage_count.active.counts.clear()
        return found

    kept(w)
    wins = []
    assert not done(lambda: wins.append(opened(w))) & {"meeting.screen", "meeting.group", "meeting.execute"}
    win = wins[0]
    assert win.open_at == SCREEN
    assert done(lambda: key(win, K.Key_Return)) == {"meeting.screen"}
    assert done(lambda: win.open_column(GROUP, glide=False)) == {"meeting.group"}
    assert done(lambda: win.open_column(GROUP, glide=False)) == set()
