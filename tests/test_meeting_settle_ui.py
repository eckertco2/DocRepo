"""Process with Copilot's Settle… and the Settle proposals window, offscreen (release 5.290, stage H's part 2 of meeting
processing; the design workspace's ``docs/mods/meeting-settle-plan.md``, decisions 1283 to 1296 and 1380 to 1400, calls
H1 to H17; the meeting's bar's Settle and Details until release 5.297): the guide's review step, Settle… and a file that
can't be used; the window's parts and strip; Accept and Reject by keys, Why not?, a question's
person before Accept; F2, Up, Down, Space and Esc; picking by Ctrl+click, Shift+click and Space, a rejected row's box;
Make one task, Split back and Ctrl+Z right after; Settle waiting on every row, reading the file again first, the Settled
panel and its Undo; Close keeping choices and merges; the empty state. The made-up debrief only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from dataclasses import replace  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit  # noqa: E402

from docrepo import meeting_file, meeting_settle, meeting_steps, notes_page, tagged, tasks, tree_files  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo import meeting_prepare as mp  # noqa: E402
from docrepo.meeting_settle import DECISIONS, IN_NOTES, QUESTIONS, SPELLINGS, TO_JUDGE  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import confirm, meeting_guide, meeting_proposals  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_meeting_steps import AT, MEETING, NORMALIZE, PROPOSALS, RECORD, WHEN, World, debrief  # noqa: E402

NOW = datetime(2026, 12, 15, 10, 0)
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
    for win in (meeting_proposals.settle_of(world.browse), getattr(world.browse, "transcript_view", None),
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


def opened(w) -> meeting_proposals.SettleWindow:
    win = meeting_proposals.open_settle(w.browse, w.meeting)  # Process with Copilot's Settle… since release 5.297
    assert win is not None and win.isVisible()
    return win


def texts(widget) -> str:
    QApplication.processEvents()
    return " | ".join(x.text() for x in widget.findChildren(QLabel) if x.isVisibleTo(widget) and x.text())


def key(win, k, mods=NONE) -> None:
    QTest.keyClick(win, k, mods)
    QApplication.processEvents()


def settled_files(w) -> list:
    return sorted((w.root / tree_files.IMPORTS).glob("*proposals settled*.json"))


# ---- Process with Copilot's review step (call H1; the meeting's bar's until release 5.297) ----
def test_the_guides_review_offers_settle_once_the_record_is_kept_and_opens_the_window(w):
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
    assert "Follow-ups your notes back start accepted." in shown
    QTest.keyClick(guide, Qt.Key.Key_Return)  # Enter: the current step's first button
    win = meeting_proposals.settle_of(w.browse)
    assert win is not None and win.isVisible()


def test_a_refused_file_says_why_and_the_window_shows_its_empty_state(w):
    kept(w, PROPOSALS.replace(MEETING, "T000999"))
    (w.folder / f"{w.meeting}-proposals.json").write_text(PROPOSALS.replace(MEETING, "T000999"), encoding="utf-8")
    guide = meeting_guide.open_guide(w.browse, w.meeting)
    assert guide.progress.current.kind == mg.REVIEW and not guide.default_button.isEnabled()
    assert "wrong-meeting" in texts(guide) and f"/meeting-reconcile {w.meeting}" in texts(guide)
    meeting_proposals.open_settle(w.browse, w.meeting)
    win = meeting_proposals.settle_of(w.browse)
    assert win.empty is not None
    shown = texts(win)
    assert "The proposals can't be used" in shown and "wrong-meeting" in shown
    assert f"/meeting-reconcile {w.meeting}" in shown
    win.copy_button.click()
    assert QApplication.clipboard().text() == win.pack_path() and win.pack_path().endswith(w.meeting)
    key(win, Qt.Key.Key_Escape)
    assert not win.isVisible()


# ---- the window ----
def test_the_window_has_its_parts_strip_and_footer_and_waits_for_a_choice_on_every_row(w):
    kept(w)
    win = opened(w)
    assert win.windowTitle() == "Settle proposals · 2026-12-10 Pump trip debrief · DocRepo"
    assert list(win.parts) == [TO_JUDGE, IN_NOTES, DECISIONS, QUESTIONS, SPELLINGS]
    assert [b.text() for b in win.jumps.values() if b.isVisibleTo(win)] == ["Follow-ups 9", "Decisions 2", "Questions 1",
                                                                            "Spellings 2"]
    shown = texts(win)
    assert "Proposals from 2026-12-10 Pump trip debrief" in shown
    assert "From its meeting record, kept today. Nothing is made until you press Settle" in shown
    assert "TO JUDGE · 1" in shown and "→ the decision register, on this meeting" in shown
    assert "→ Mike Ortiz's agenda" in shown and "“V110” is V-110's already" in shown  # the tag list matches it as V-110
    assert "The pump has tripped twice since its seal was changed" in shown  # A1's background, its citations as chips
    assert win.choice("A9").accepted is None and win.choice("A1").accepted is True
    assert win.undecided() == ["A9", "D2", "Q1"] and not win.settle_button.isEnabled()  # the transcript only's start unchosen
    assert win.footer.text() == meeting_settle.footer_words(win.run.report, win.choices, win.merges, (), Model(w.conn).people)
    # a cited turn's hover: its words, from the clean transcript
    assert "as confirmed" in win.turn_tip("T030") and "T030" in win.turn_tip("T030")
    assert 'href="turn:T010"' in win.frames["A1"].findChildren(QLabel, "mcTurns")[0].text()


def test_accept_reject_and_why_not_by_keys(w):
    kept(w)
    win = opened(w)
    key(win, Qt.Key.Key_Down)
    assert win.current_row == "A9" and win.frames["A9"].property("current") is True
    key(win, Qt.Key.Key_A)
    assert win.choice("A9").accepted is True and win.undecided() == ["D2", "Q1"]
    key(win, Qt.Key.Key_Down)
    assert win.current_row == "A1"
    key(win, Qt.Key.Key_R)
    assert win.choice("A1").accepted is False
    why = win.frames["A1"].why
    assert why is not None and why.hasFocus()
    QTest.keyClicks(why, "Pulled already")
    key(why, Qt.Key.Key_Return)
    assert win.choice("A1").reason == "Pulled already"
    assert meeting_file.load_choices(w.conn, win.run.digest)["A1"].reason == "Pulled already"  # kept as it's made
    win.setFocus()
    key(win, Qt.Key.Key_Up)
    assert win.current_row == "A9"
    key(win, Qt.Key.Key_F2)
    assert win.opened == "A9" and isinstance(win.editors["words"], QLineEdit)
    key(win.editors["words"], Qt.Key.Key_A)  # A typed in a text box is a letter, not Accept
    assert win.choice("A9").accepted is True and win.editors["words"].text().endswith("a")
    key(win.editors["words"], Qt.Key.Key_Escape)
    assert win.opened is None and win.choice("A9").text.endswith("a") and win.isVisible()
    key(win, Qt.Key.Key_Escape)
    assert not win.isVisible()


def test_an_opened_follow_up_edits_its_owner_due_under_people_and_background(w):
    kept(w)
    win = opened(w)
    win.open_row("A2")
    owner, due = win.editors["owner"], win.editors["due"]
    owner.setText("Tyler Nguyen")
    due.setText("18 Dec")
    win.editors["background"].setPlainText("Asked of the vendor [T015].")
    win.editors["more"].setPlainText("Two kits\nfrom the vendor")
    win.open_row(None)
    c = win.choice("A2")
    assert (c.owner, c.due, c.background, c.more_info) == ("P005", "2026-12-18", "Asked of the vendor [T015].",
                                                           "Two kits\nfrom the vendor")  # More info keeps its lines
    shown = texts(win.frames["A2"])
    assert "Tyler Nguyen" in shown and "Fri 18 Dec" in shown
    win.open_row("A2")
    assert "Owner was no one yet" in texts(win.frames["A2"])
    win.set_people("A2", ["P004"])
    assert win.choice("A2").people == ["P004"]
    m = Model(w.conn)
    t = next(x for x in m.tasks.values() if not x.discarded and not x.closed and not x.meeting and x.id != w.meeting)
    win.set_under("A2", t.id)
    assert win.choice("A2").task == t.id and f"# {t.title}" == win.editors["under"].text()
    # an edit back to the proposal is no edit
    win.editors["owner"].setText("")
    win.open_row(None)
    assert win.choice("A2").owner is None
    # an edited background citing a turn the meeting hasn't got: warned, and Settle refuses it
    win.open_row("A3")
    win.editors["background"].setPlainText("Torn at [T999].")
    win.open_row(None)
    assert "T999" in win.toast.label.text()


def test_a_field_left_as_it_was_filled_keeps_its_stored_value(w):
    """Opening a row and leaving it changes nothing, field by field (after a separate review: A4's Due, shown as "Thu
    10 Dec" with no year, was read back as next year's; a merged row's the same; an inactive owner said it wasn't in
    People; a spelling's way of writing with a comma came back as two; a merged row's more info lost its lines)."""
    from docrepo import people

    data = json.loads(PROPOSALS)
    next(x for x in data["items"] if x["id"] == "V1")["also_written"] = ["V110", "V 110, the valve"]
    kept(w, json.dumps(data, indent=2))
    people.update_person(w.conn, "P003", status="retired")  # A1's owner
    win = opened(w)
    before = {x: win.choice(x) for x in ("A1", "A4", "V1", "Q1")}
    win.current_row = "A4"
    win.setFocus()
    key(win, Qt.Key.Key_F2)
    assert win.opened == "A4" and win.editors["due"].text() == "Thu 10 Dec"
    key(win.editors["words"], Qt.Key.Key_Escape)
    assert win.opened is None and win.choice("A4") == before["A4"] and win.values("A4")[0].due == "2026-12-10"
    for x in ("A1", "V1", "Q1"):
        win.open_row(x)
        win.open_row(None)
    assert {x: win.choice(x) for x in before} == before and win.toast.label.text() == ""
    assert win.values("V1")[0].also_written == ["V110", "V 110, the valve"]
    # a merged row: its first row's Due, and its rows' more info a line each, kept as they were
    win._edit("A5", more_info="Kit one")
    win._edit("A6", more_info="Kit two")
    for x in ("A4", "A5", "A6"):
        win.set_picked(x, True)
    g = win.make_one()
    assert win.opened == g.id and win.editors["more"].toPlainText() == "Kit one\nKit two"
    win.open_row(None)
    c, r = win.choice(g.id), win.values(g.id)[0]
    assert (c.due, c.more_info, c.text, c.owner) == (None, None, None, None)
    assert (r.due, r.more) == ("2026-12-10", "Kit one\nKit two")
    # a field edited is read: one changed, the rest as they were
    win.open_row(g.id)
    win.editors["more"].setPlainText("Kit one\nKit two\nKit three")
    win.open_row(None)
    c = win.choice(g.id)
    assert (c.due, c.more_info) == (None, "Kit one\nKit two\nKit three")


def test_an_owner_or_due_that_cant_be_read_keeps_the_row_open_and_settle_waits(w):
    kept(w)
    win = opened(w)
    for x in win.undecided():
        win.set_choice(x, True)
    win.open_row("A2")
    win.editors["owner"].setText("Dana Smith")
    win.open_row(None)
    assert win.opened == "A2" and win.choice("A2").owner is None
    assert win.editors["owner"].property("unread") is True
    said = win.editors["owner:said"]
    assert said.isVisibleTo(win) and said.text().startswith("Owner can't be read: “Dana Smith” isn't in People")
    assert "A2's Owner can't be read" in win.toast.label.text()
    assert win.do_settle() is None and settled_files(w) == [] and "nothing is settled yet" in win.toast.label.text()
    # it stays as typed, marked, through a change elsewhere
    win.set_choice("A3", False)
    assert win.opened == "A2" and win.editors["owner"].text() == "Dana Smith"
    assert win.editors["owner"].property("unread") is True and win.editors["owner:said"].isVisibleTo(win)
    # two owners
    win.editors["owner"].setText("Tom Becker, Priya Shah")
    win.open_row(None)
    assert win.opened == "A2" and win.editors["owner:said"].text().startswith("A task has one owner")
    assert win.choice("A2").owner is None
    # put back (no one yet), and a Due that can't be read
    win.editors["owner"].setText("")
    win.editors["due"].setText("someday soonish")
    win.open_row(None)
    assert win.opened == "A2" and win.editors["due:said"].text().startswith("Due: Can't read that as a date")
    assert not win.editors["owner:said"].isVisibleTo(win) and win.editors["due"].property("unread") is True
    win.editors["due"].setText("18 Dec")
    win.open_row(None)
    assert win.opened is None and (win.choice("A2").owner, win.choice("A2").due) == (None, "2026-12-18")
    assert win.do_settle() is not None and len(settled_files(w)) == 1


def test_a_why_not_typed_is_kept_by_settle_and_a_box_from_another_reading_writes_nothing(w, monkeypatch):
    kept(w)
    win = opened(w)
    for x in win.undecided():
        win.set_choice(x, True)
    assert win.set_choice("A1", False)  # what R does (offscreen, the browse window's own R would take the key)
    why = win.frames["A1"].why
    assert win.focusWidget() is why
    QTest.keyClicks(why, "Pulled already")  # no Enter, nothing else clicked: its box never finishes editing
    win.settle_button.click()  # Settle takes no focus
    assert win.settled is not None and "Pulled already" in settled_files(w)[0].read_text(encoding="utf-8")
    monkeypatch.setattr(confirm, "run", lambda d: QDialog.DialogCode.Accepted)
    win.undo_button.click()
    # a late edit from a box made for the file as it was, or one made while the window's being drawn, writes nothing
    old = win.run.digest
    w.drop("proposals.json", PROPOSALS.replace("Fix the loose coupling guard", "Fix the coupling guard"))
    win.load(w.meeting)
    assert win.run.digest != old
    win.set_choice("A2", False)
    win._edit("A2", digest=old, reason="from the old box")
    win._drawing = True
    win._edit("A2", reason="while drawing")
    win._drawing = False
    assert win.choice("A2").reason == ""
    # a reason kept since its box was drawn isn't wiped by the box, untouched, when the window's drawn again
    win._edit("A2", reason="kept since")
    win._draw()
    assert win.choice("A2").reason == "kept since" and win.frames["A2"].why.text() == "kept since"


def test_a_question_needs_a_person_in_people_before_accept(w):
    data = json.loads(PROPOSALS)
    q = next(x for x in data["items"] if x["id"] == "Q1")
    q["person"] = "Dana Smith"
    kept(w, json.dumps(data, indent=2))
    win = opened(w)
    assert win.values("Q1")[0].person not in Model(w.conn).people
    win.set_choice("Q1", False)
    assert not win.set_choice("Q1", True) and win.choice("Q1").accepted is False
    assert win.toast.label.text() == meeting_proposals.NEEDS_PERSON
    picker = win.pick_person("Q1")
    QTest.keyClicks(picker.search, "tyl")
    QTest.keyClick(picker.search, Qt.Key.Key_Return)
    assert win.choice("Q1").person == "P005" and win.set_choice("Q1", True)
    assert "→ Tyler Nguyen's agenda" in texts(win.frames["Q1"])


def test_picking_and_make_one_task_and_split_back(w):
    kept(w)
    win = opened(w)
    assert not win.frames["A1"].box.isVisibleTo(win)  # boxes show once one is picked
    win.row_pressed("A1", CTRL, False)
    assert win.picked == ["A1"] and win.frames["A1"].box.isVisibleTo(win)
    win.row_pressed("A3", SHIFT, False)
    assert win.picked_in_order() == ["A1", "A2", "A3"]
    win.set_choice("A4", False)
    assert not win.frames["A4"].box.isEnabled()
    win.row_pressed("A4", CTRL, False)
    assert "A4" not in win.picked  # a rejected row can't be picked
    assert win.make_button.isVisibleTo(win) and not win.settle_button.isVisibleTo(win)
    assert win.footer.text().startswith("3 follow-ups picked")
    key(win, Qt.Key.Key_Escape)
    assert win.picked == [] and win.isVisible()
    for x in ("A1", "A2", "A3"):
        win.set_picked(x, True)
    key(win, Qt.Key.Key_Return, CTRL)  # Ctrl+Enter makes one task while two or more are picked
    g = win.merges[0]
    assert g.rows == ["A1", "A2", "A3"] and win.opened == g.id and win.just_made == g.id
    words = win.editors["words"]
    assert words.hasFocus() and words.selectedText() == words.text() == "Pull the pump's work order history"
    assert "3 follow-ups in one" in texts(win.frames[g.id])
    key(words, Qt.Key.Key_Z, CTRL)  # Ctrl+Z right after splits it back
    assert win.merges == [] and win.choice("A1").accepted is True
    for x in ("A1", "A2"):
        win.set_picked(x, True)
    g = win.make_one()
    win.set_choice("A6", False)  # another change: Ctrl+Z no longer splits
    assert win.just_made is None
    win.setFocus()  # out of A6's Why not?, so the window has the key
    key(win, Qt.Key.Key_Z, CTRL)
    assert win.merges == [g]
    win.open_row(g.id)
    win.editors["split"].click()
    # another row opened ends it too: Ctrl+Z in its words splits nothing
    for x in ("A1", "A2"):
        win.set_picked(x, True)
    g = win.make_one()
    win.open_row("A7")
    assert win.just_made is None
    key(win.editors["words"], Qt.Key.Key_Z, CTRL)
    assert win.merges == [g]
    win.open_row(g.id)
    win.editors["split"].click()
    assert win.merges == [] and meeting_file.load_merges(w.conn, win.run.digest) == []
    # Space picks the row with focus
    win.current_row = "A5"
    key(win, Qt.Key.Key_Space)
    assert win.picked == ["A5"]


def test_settle_makes_it_all_then_undo(w, monkeypatch):
    kept(w)
    win = opened(w)
    win.set_choice("D2", False)
    for x in win.undecided():
        win.set_choice(x, True)
    for x in ("A5", "A6"):
        win.set_picked(x, True)
    g = win.make_one()
    key(win, Qt.Key.Key_Return, CTRL)
    assert win.settled is not None and win.isVisible() and len(settled_files(w)) == 1
    shown = texts(win)
    assert win.settled_lines[0] in shown and win.undo_button.isVisibleTo(win)
    assert meeting_file.is_settled(w.conn, w.root, win.run.digest)
    made = [t for t in Model(w.conn).tasks.values() if t.title == "Replace the V-110 packing at the next outage"]
    assert len(made) == 1  # A5 and A6 one task
    p = progress(w)
    assert p.current.kind == mg.PACK_OUT and not p.finished  # since release 5.299 (PO9) Pack out follows Settle
    assert win.pack_out_button.isVisibleTo(win) and win.pack_out_button.text() == "Pack out…"
    asked = []
    monkeypatch.setattr(confirm, "run", lambda d: asked.append(d) or QDialog.DialogCode.Rejected)
    win.undo_button.click()  # asked first since release 5.313, on Keep it
    assert win.settled is not None and asked[0].stay.isDefault() and asked[0].stay.text() == "Keep it"
    assert asked[0].text_label.text() == ("8 follow-ups, 1 decision and 1 agenda item will be taken back, and the proposals "
                                          "offered again with your choices.")
    monkeypatch.setattr(confirm, "run", lambda d: QDialog.DialogCode.Accepted)
    win.undo_button.click()
    assert win.toast.label.text().startswith("Undid the settle: 8 follow-ups")
    assert win.settled is None and win.empty is None and not meeting_file.is_settled(w.conn, w.root, win.run.digest)
    assert not [t for t in Model(w.conn).tasks.values() if t.title == "Replace the V-110 packing at the next outage" and not t.discarded]
    assert win.merges and win.merges[0].rows == g.rows  # the choices and merges offered again


def test_the_settled_panels_undo_is_refused_naming_the_task_worked_on_since(w, monkeypatch):
    kept(w)
    win = opened(w)
    for x in win.undecided():
        win.set_choice(x, True)
    win.do_settle()
    assert win.undo_button.text() == "Undo…" and win.undo_button.toolTip() == mg.UNDO_TIP
    t = win.settled[0].follow_ups[0][0]
    tasks.update_task(w.conn, w.settings, t, at=NOW, via="test", state="In progress")
    monkeypatch.setattr(confirm, "run", lambda d: pytest.fail("Asked about an Undo that can't be done."))
    win.undo_button.click()
    title = Model(w.conn).task(t).title
    assert win.toast.label.text() == f"Nothing was taken back, because of work done since. {title} ({t}): its state changed."
    assert win.settled is not None and not Model(w.conn).task(t).discarded


def test_settle_reads_the_file_again_first(w):
    kept(w)
    win = opened(w)
    win.set_choice("A9", True)
    w.drop("proposals.json", PROPOSALS.replace("Fix the loose coupling guard", "Fix the coupling guard"))
    assert win.do_settle() is None and settled_files(w) == []
    assert "changed since this window read them" in win.toast.label.text()
    assert win.choice("A9").accepted is None  # the new file's own choices


def test_close_keeps_choices_and_merges_and_a_settled_file_shows_its_empty_state(w):
    kept(w)
    win = opened(w)
    win.set_choice("A9", False)
    win.set_choice("D2", True)
    win.set_choice("Q1", True)
    for x in ("A7", "A8"):
        win.set_picked(x, True)
    g = win.make_one()
    win.close()
    win = opened(w)
    assert win.choice("A9").accepted is False and [m.rows for m in win.merges] == [g.rows]
    run = win.run
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, win.choices, WHEN, win.merges,
                        run.known_turns())
    win.close()
    win = meeting_proposals.open_settle(w.browse, w.meeting)
    assert win.empty is not None and "These proposals are settled" in texts(win)


# ---- a From the meeting block's turns (decision 1396, calls H4, H5 and H17) ----
def settled(w) -> str:
    """Every proposal settled as it starts, the rest accepted: A1's follow-up task."""
    kept(w)
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, Model(w.conn), w.meeting)
    choices = {k: replace(c, accepted=True if c.accepted is None else c.accepted)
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
    assert view.windowTitle() == "Transcript · 2026-12-10 Pump trip debrief · DocRepo"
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


# ---- one row at a time (release 5.308, the design workspace's docs/mods/speed-plan.md, F1, F2 and F8) ----
class Costs:
    """What the window costs while it's counted: commits, whole reads of docs.db (``Model.__init__``) and rows built."""

    def __init__(self, w, win, monkeypatch) -> None:
        self.commits = self.reads = self.rows = 0
        self.on = False
        real_init, real_row = Model.__init__, win._row

        def init(model, conn):
            self.reads += self.on
            real_init(model, conn)

        def row(row_id):
            self.rows += self.on
            return real_row(row_id)

        def trace(sql):
            self.commits += self.on and sql.lstrip().upper().startswith("COMMIT")

        monkeypatch.setattr(Model, "__init__", init)
        monkeypatch.setattr(win, "_row", row)
        w.conn.set_trace_callback(trace)

    def __call__(self, work) -> tuple[int, int, int]:
        self.commits = self.reads = self.rows = 0
        self.on = True
        try:
            work()
            QApplication.processEvents()
        finally:
            self.on = False
        return self.commits, self.reads, self.rows


def same_as_kept(w, win) -> None:
    """The choices, merges and added rows docs.db keeps are the window's, row for row."""
    digest = win.run.digest
    assert meeting_file.load_choices(w.conn, digest) == win.choices
    assert meeting_file.load_merges(w.conn, digest) == win.merges
    assert meeting_file.load_added(w.conn, digest) == win.added


def test_a_choice_makes_one_commit_reads_nothing_whole_and_builds_one_row(w, monkeypatch):
    kept(w)
    win = opened(w)
    costs = Costs(w, win, monkeypatch)
    try:
        win.current_row = "A9"
        win.setFocus()
        assert costs(lambda: key(win, Qt.Key.Key_A)) == (1, 0, 1)
        assert win.choice("A9").accepted is True and win.frames["A9"].property("current") is True
        # A on a row accepted already does nothing: no commit, no row built
        assert costs(lambda: key(win, Qt.Key.Key_A)) == (0, 0, 0)
        assert win.choice("A9").accepted is True and win.frames["A9"].accept.isChecked()
        # a click on Accept when it's accepted keeps its button checked
        assert costs(lambda: win.frames["A9"].accept.click()) == (0, 0, 0)
        assert win.frames["A9"].accept.isChecked() and not win.frames["A9"].reject.isChecked()
        # Reject: one row, and its Why not? box is the new row's, with the focus
        old = win.frames["A1"]
        assert costs(lambda: win.set_choice("A1", False)) == (1, 0, 1)
        assert win.frames["A1"] is not old and win.frames["A1"].why is not None
        assert win.focusWidget() is win.frames["A1"].why and win.frames["A1"].isVisibleTo(win)
        assert win.frames["A1"].parent() is not None and old.isHidden()
        # opening a row builds it and the row that was open, and nothing else
        assert costs(lambda: win.open_row("A2")) == (0, 0, 1)
        assert win.opened == "A2" and isinstance(win.editors["words"], QLineEdit)
        assert win.editors["words"].isVisibleTo(win)
        assert costs(lambda: win.open_row("A3")) == (0, 0, 2)
        assert win.opened == "A3" and win.editors["words"].isVisibleTo(win)
        assert "A2" in win.frames and win.frames["A2"].isVisibleTo(win)
        same_as_kept(w, win)
    finally:
        w.conn.set_trace_callback(None)


def test_the_choices_kept_are_the_windows_after_every_kind_of_change(w):
    kept(w)
    win = opened(w)
    win.current_row = "A9"
    win.setFocus()
    key(win, Qt.Key.Key_A)  # accept
    same_as_kept(w, win)
    assert win.set_choice("A1", False)  # reject, with a reason
    QTest.keyClicks(win.frames["A1"].why, "Pulled already")
    key(win.frames["A1"].why, Qt.Key.Key_Return)
    assert win.choice("A1").reason == "Pulled already"
    same_as_kept(w, win)
    win.setFocus()
    win.current_row = "A2"  # a row's words
    key(win, Qt.Key.Key_F2)
    QTest.keyClicks(win.editors["words"], " soon")
    key(win.editors["words"], Qt.Key.Key_Escape)
    assert win.choice("A2").text.endswith(" soon")
    same_as_kept(w, win)
    win.set_people("A2", ["P004"])  # people
    same_as_kept(w, win)
    t = next(x for x in Model(w.conn).tasks.values() if not x.discarded and not x.closed and not x.meeting and x.id != w.meeting)
    win.set_under("A3", t.id)  # Under
    assert win.choice("A3").task == t.id
    same_as_kept(w, win)
    for x in ("A5", "A6"):  # make one task, then split it back
        win.set_picked(x, True)
    g = win.make_one()
    same_as_kept(w, win)
    win.split(g.id)
    assert win.merges == []
    same_as_kept(w, win)
    row = win.add_follow_up()  # a follow-up of the owner's
    win.editors["words"].setText("Order spare seals")
    win.open_row(None)
    assert win.added_of(row).text == "Order spare seals"
    same_as_kept(w, win)
    choices, added = dict(win.choices), list(win.added)
    win.close()  # closed and opened again: as they were
    win = opened(w)
    assert win.choices == choices and win.added == added
    same_as_kept(w, win)


def test_settle_reads_docs_db_whole_only_a_few_times_with_several_decisions(w, monkeypatch):
    data = json.loads(PROPOSALS)
    d = next(x for x in data["items"] if x["kind"] == "decision")
    data["items"] += [dict(d, id=f"D{n}", text=f"{d['text']} ({n})") for n in range(3, 7)]
    kept(w, json.dumps(data, indent=2))
    win = opened(w)
    for x in win.undecided():
        win.set_choice(x, True)
    for x in win.order():
        if x.startswith("D"):
            win.set_choice(x, True)
    from docrepo import edits, save

    costs = Costs(w, win, monkeypatch)
    writes = []
    for module, name in ((save, "write_pages"), (edits, "write_touched_pages"), (edits, "write_all_pages")):
        real = getattr(module, name)
        monkeypatch.setattr(module, name, lambda *a, _real=real, _name=name, **k: writes.append(_name) or _real(*a, **k))
    try:
        _, reads, _ = costs(win.do_settle)
    finally:
        w.conn.set_trace_callback(None)
    assert win.settled is not None and len(win.settled[0].decisions) == 6
    # Settle's own eight and the window's one after; each decision's Save read it whole five times and wrote its pages
    assert reads <= 9 and writes == ["write_touched_pages"]
    assert list(win.settled[0].pages) == [w.meeting]
    notes = notes_page.get(w.conn, w.meeting)
    assert all(f"({n})" in notes for n in range(3, 7))
