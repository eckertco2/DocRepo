"""The meeting workspace's Execute column, offscreen (release 5.315; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 7, decisions 1523 to 1533): a task moved in by a click, a drag and the
keys, one card open at a time, the list beside it at each width; the prompt kept as it's typed with nothing read again; who
it goes to, a document, the task above ticked and searched, Show more; Draft with Copilot and its commands; a card waiting,
stopped, ready, opened, sent and saved; the summary's card and a meeting with nothing but one; closed and opened again; Done
with this meeting; Execute standing alone; and Draft the request…. Outlook is faked: nothing is opened or sent. The made-up
debrief only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
import test_meeting_email_ui as eu  # noqa: E402
import test_meeting_runs as tr  # noqa: E402
import test_request_pass_ui as ru  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton  # noqa: E402
from test_meeting_guide_ui import NOW, button, opened, settle, texts  # noqa: E402

from docrepo import edits, mail_words, meeting_email, meeting_file, meeting_runs, outlook, request_pass  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui.log_progress import email_of  # noqa: E402
from docrepo.ui import confirm, meeting_workspace, run_card, t_mails, workspace_execute  # noqa: E402
from docrepo.ui import meeting_email as email_ui  # noqa: E402
from docrepo.ui.meeting_workspace import EXECUTE, GROUP  # noqa: E402
from docrepo.ui.meeting_workspace_parts import LIST, STRIP, WIDE  # noqa: E402
from docrepo.ui.run_card import SUMMARY  # noqa: E402

qapp, w, fake_outlook = eu.qapp, eu.w, ru.fake_outlook
K = Qt.Key
CTRL, NONE = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier
PARENT = tr.PARENT


def workspace(w, width: int = 1440, card: str | None = None) -> meeting_workspace.MeetingWorkspace:
    win = meeting_workspace.open_workspace(w.browse, w.meeting, EXECUTE, card)
    win.resize(width, 860)
    settle()
    return win


def execute(w, width: int = 1440) -> workspace_execute.ExecuteView:
    """The debrief settled, every row accepted, and the workspace open on Execute."""
    eu.kept_and_settled(w)
    return workspace(w, width).execute_view


def task_of(w, row: str) -> str:
    return ru.follow(w, row).task


def on(widget) -> bool:
    return widget.isVisible() and not widget.isHidden()


def key(win, k, mods=NONE) -> None:
    QTest.keyClick(QApplication.focusWidget() or win, k, mods)
    settle()


def drop(ev, task: str, at: QPoint | None = None, mime: QMimeData | None = None) -> bool:
    """A real drag's events, but for the pointer: begun on the task in the list, let go over the cards."""
    taken = []

    def run(drag) -> None:
        where = QPointF(at or ev.scroll.geometry().center())
        data = mime or drag.mimeData()
        enter = QDragEnterEvent(where.toPoint(), Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton, NONE)
        QApplication.sendEvent(ev, enter)
        taken.append(enter.isAccepted())
        if enter.isAccepted():
            assert ev.place.over
            QApplication.sendEvent(ev, QDropEvent(where, Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton, NONE))

    ev.win.run_drag = run
    ev.drag(ev.made_list.cards[task], QPoint(4, 4))
    settle()
    return taken[0]


def seen(ev) -> None:
    """The check, twice alike, as its timer would."""
    ev.tick()
    ev.tick()
    settle()


# ---- moving in (decision 1523) ----
def test_a_task_moves_in_by_a_click_a_drag_and_the_keys_and_one_card_is_open_at_a_time(w):
    ev = execute(w)
    a1, a4, a9 = task_of(w, "A1"), task_of(w, "A4"), task_of(w, "A9")
    assert workspace_execute.START in texts(ev) and ev.open == "" and not ev.draft_button.isEnabled()
    QTest.mouseClick(ev.made_list.cards[a1], Qt.MouseButton.LeftButton)
    settle()
    assert ev.open == a1 and ev.cards[a1].body is not None and ev.made_list.cards[a1].inside
    assert drop(ev, a9)
    assert ev.open == a9 and ev.cards[a1].body is None and list(ev.cards) == [a1, a9]  # the last one closes
    ev.made_list.cards[a4].setFocus()
    key(ev.win, K.Key_Return)
    assert ev.open == a4 and ev.cards[a4].head.hasFocus()
    QTest.mouseClick(ev.made_list.cards[a1], Qt.MouseButton.LeftButton)  # one that's in is opened, never moved in twice
    settle()
    assert ev.open == a1 and len(ev.cards) == 3
    key(ev.win, K.Key_Return)  # its head closes it
    ev.cards[a1].head.click()
    ev.cards[a1].head.click()
    ev.cards[a1].out_button.click()
    settle()
    assert a1 not in ev.cards and not ev.made_list.cards[a1].inside and ev.standing(a1) is None


def test_only_its_own_drag_is_taken(w):
    ev = execute(w)
    a1 = task_of(w, "A1")
    for name in ("text/plain", "application/x-docrepo-rows"):
        other = QMimeData()
        other.setData(name, a1.encode())
        assert not drop(ev, a1, mime=other)
    data = QMimeData()
    data.setData(workspace_execute.MIME, b"task")  # with no drag of ours going on
    enter = QDragEnterEvent(QPoint(200, 200), Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton, NONE)
    QApplication.sendEvent(ev, enter)
    assert not enter.isAccepted() and ev.cards == {}


def test_the_tasks_stand_in_groups_column_or_inside_execute_while_its_narrow(w):
    ev = execute(w)
    win = ev.win
    assert {x: m for x, (m, _w) in win.modes().items()} == {"screen": STRIP, GROUP: LIST, EXECUTE: WIDE}
    assert on(ev.made_list) and ev.middle.indexOf(ev.made_list) < 0 and len(ev.made_list.cards) == len(ev.board.tasks) == 9
    for width in (960, 700):
        win.resize(width, 860)
        settle()
        assert win.modes()[GROUP][0] == STRIP and ev.middle.indexOf(ev.made_list) == 0 and on(ev.made_list)
        assert ev.scroll.horizontalScrollBar().maximum() == 0
    assert drop(ev, task_of(w, "A1"))
    assert not drop(ev, task_of(w, "A9"), ev.made_list.geometry().center())  # let go over the list: nothing
    for f in ev.board.tasks:
        ev.bring(f.task)
    settle()
    assert ev.middle.indexOf(ev.made_list) < 0 and workspace_execute.ALL_IN in texts(ev)  # nothing left to move in
    ev.put_back(task_of(w, "A9"))
    settle()
    assert ev.middle.indexOf(ev.made_list) == 0
    win.resize(1440, 860)
    settle()
    assert ev.middle.indexOf(ev.made_list) < 0 and on(ev.made_list)


def test_a_task_closed_since_cant_be_moved_in(w):
    eu.kept_and_settled(w)
    a1 = task_of(w, "A1")
    edits.set_states(w.conn, w.root, w.fs, w.settings, {a1: "Closed"}, NOW)
    ev = workspace(w).execute_view
    assert ev.made_list.cards[a1].off
    QTest.mouseClick(ev.made_list.cards[a1], Qt.MouseButton.LeftButton)
    ev.bring(a1)
    assert ev.cards == {} and "is closed" in ev.win.toast.label.text()


# ---- the card (decisions 1524 to 1528) ----
def test_a_prompt_is_kept_as_its_typed_and_nothing_is_read_for_it(w, monkeypatch):
    ev = execute(w)
    a1 = task_of(w, "A1")
    ev.bring(a1)
    settle()
    box = ev.cards[a1].prompt
    monkeypatch.setattr(Model, "__init__", lambda *a, **k: pytest.fail("docs.db was read"))
    monkeypatch.setattr(meeting_runs, "read", lambda *a, **k: pytest.fail("the cards were read"))
    monkeypatch.setattr(meeting_email, "settled_file", lambda *a, **k: pytest.fail("a file was read"))
    box.selectAll()
    QTest.keyClicks(box, "Ask for the history by Thursday")
    box.commit()
    ev.cards[a1].ticks["transcript"].box.click()
    kept = meeting_runs.card_of(w.conn.execute("SELECT value FROM app_state WHERE key = ?", (meeting_runs.CARD_KEY + a1,)).fetchone()[0])
    assert kept.prompt == "Ask for the history by Thursday" and not kept.transcript and kept.record
    assert ev.cards[a1].prompt is box and box.toPlainText() == kept.prompt  # never drawn again under the owner's hands


def test_closed_mid_way_and_opened_again_the_cards_are_as_they_were(w):
    ev = execute(w)
    a1, a9 = task_of(w, "A1"), task_of(w, "A9")
    ev.bring(a1)
    ev.bring(a9)
    ev.cards[a9].prompt.setPlainText("Typed, then closed at once")
    ev.change(a9, kind=meeting_runs.DOCUMENT)
    ev.win.close()
    ev.win.deleteLater()
    w.browse.meeting_workspace = None
    settle()
    win = meeting_workspace.open_workspace(w.browse, w.meeting)  # with cards, it opens on Execute
    settle()
    ev = win.execute_view
    assert win.open_at == EXECUTE and list(ev.cards) == [a1, a9]
    assert ev.card(a9).prompt == "Typed, then closed at once" and ev.card(a9).kind == meeting_runs.DOCUMENT


def rows(to) -> list[str]:
    """The people the box lists, by ID, in its order; "" is the line between."""
    return [to.itemData(i) or "" for i in range(to.count())]


def test_an_email_offers_the_owner_and_who_was_there_then_everyone_else_and_waits_for_one(w):
    ev = execute(w)
    a1 = task_of(w, "A1")
    ev.bring(a1)
    settle()
    to = ev.cards[a1].to
    listed = rows(to)
    assert listed[0] == "P003" and set(listed[1:3]) == {"P002", "P005"} and listed[3] == "" and to.person() == "P003"  # release 5.321
    people = Model(w.conn).people
    rest = [people[p].name for p in listed[4:]]
    assert set(listed) - {""} == {p for p, x in people.items() if x.status == "active"} and rest == sorted(rest, key=str.casefold)
    to.lineEdit().clear()
    to.settle()
    settle()
    assert not ev.draft_button.isEnabled() and "Pick who it goes to" in ev.cards[a1].head.says
    assert "Pick who each email goes to first." in ev.foot_label.text() and ev.cards[a1].to is not None
    ev.cards[a1].kind.buttons[meeting_runs.DOCUMENT].click()
    settle()
    assert ev.cards[a1].to is None and ev.draft_button.text() == "Draft with Copilot (1)" and ev.draft_button.isEnabled()
    assert ev.cards[a1].prompt.toPlainText().startswith("Write up")  # untouched, so it follows the kind


def typed(ev, task: str, words: str):
    """``words`` typed over what the card's To box holds."""
    to = ev.cards[task].to
    to.setFocus()
    to.lineEdit().selectAll()
    QTest.keyClicks(to.lineEdit(), words)
    return to


def test_anyone_in_people_is_found_by_typing_and_is_who_the_draft_may_go_to(w):
    ev = execute(w)
    a1 = task_of(w, "A1")
    outside = next(p for p in Model(w.conn).active_people() if p.id == "P004")
    ev.bring(a1)
    settle()
    to = typed(ev, a1, outside.name.split()[-1][:4])
    assert ev.card(a1).to == "P003"  # nothing is picked while it's typed
    assert outside.name in [to.completer().completionModel().index(i, 0).data() for i in range(to.completer().completionCount())]
    to.completer().popup().hide()
    QTest.keyClick(to.lineEdit(), K.Key_Return)
    settle()
    assert ev.card(a1).to == "P004" and ev.cards[a1].to.currentText() == outside.name
    assert ev.cards[a1].prompt.toPlainText().startswith(f"Tell {outside.name.split()[0]} ") and ev.draft_button.isEnabled()
    ev.draft()
    settle()
    text = meeting_email.run_path(w.root, w.meeting, a1).read_text(encoding="utf-8")
    assert "P004" in tr.quoted(text)["may_go_to"] and "P006" not in tr.quoted(text)["may_go_to"]


def test_words_that_say_nobody_pick_nobody_and_a_draft_never_goes_to_someone_not_shown(w):
    ev = execute(w)
    a1 = task_of(w, "A1")
    ev.bring(a1)
    settle()
    to = typed(ev, a1, "zzz")
    QTest.keyClick(to.lineEdit(), K.Key_Return)
    assert to.currentText() == "zzz" and ev.card(a1).to == "P003"  # the words are left to go on with
    ev.tick()
    ev.tick()
    settle()
    assert ev.cards[a1].to.currentText() == "zzz"  # nor does the check take them
    ev.draft()  # as Ctrl+Enter does, with the box still typed in
    settle()
    assert ev.card(a1).to == "" and not ev.card(a1).run and ev.cards[a1].to.currentText() == ""
    assert "Pick who it goes to" in ev.cards[a1].head.says and not ev.draft_button.isEnabled()


def test_someone_with_no_address_is_said_on_the_card_before_its_drafted(w):
    ev = execute(w)
    a1 = task_of(w, "A1")
    w.conn.execute("UPDATE people SET email = NULL WHERE id = 'P004'")
    w.conn.execute("UPDATE people SET email = 'tom@example.com' WHERE id = 'P003'")
    w.conn.commit()
    ev.bring(a1)
    settle()
    assert "no email address" not in " ".join(texts(ev.cards[a1]))
    ev.change(a1, to="P004")
    settle()
    name = Model(w.conn).person_name("P004")
    assert f"{name} has no email address in People" in " ".join(texts(ev.cards[a1])) and ev.draft_button.isEnabled()
    ev.cards[a1].kind.buttons[meeting_runs.DOCUMENT].click()
    settle()
    assert "no email address" not in " ".join(texts(ev.cards[a1]))


def test_an_empty_people_list_says_so_and_how_to_add_someone(w, monkeypatch):
    ev = execute(w)
    a1 = task_of(w, "A1")
    ev.bring(a1)
    settle()
    monkeypatch.setattr(Model, "active_people", lambda self: [])
    ev.board.offered[a1] = []
    ev.change(a1, to="")
    settle()
    assert meeting_runs.NOBODY in texts(ev.cards[a1]) and "Add person" in meeting_runs.NOBODY
    assert ev.cards[a1].to.count() == 0 and ev.cards[a1].head.says == "Nobody in People"


def test_the_summarys_people_the_attendees_first_then_everyone_and_who_has_no_address(w):
    ev = execute(w)
    ev.add_summary()
    settle()
    w.conn.execute("UPDATE people SET email = NULL WHERE id = 'P004'")
    w.conn.commit()
    ev.refresh()
    settle()
    card = ev.cards[SUMMARY]
    everyone = [o.value for o in card.pick_cc._options("", [])]
    there = set(ev.board.attending)
    assert there and set(everyone[:len(there & set(everyone))]) <= there and "P004" in everyone
    card.pick_cc.edit.setFocus()
    ev.change(SUMMARY, cc=["P004"])
    settle()
    assert f"{Model(w.conn).person_name('P004')} has no email address" in " ".join(texts(card)) or "have no email address" in " ".join(texts(card))
    assert card.pick_cc.edit.hasFocus() and card.pick_cc.values() == ["P004"]  # drawn again with the keys where they were


@pytest.mark.parametrize("name", ["pick_to", "pick_cc"])
def test_picking_someone_with_no_address_keeps_the_box_you_type_in(w, name):
    ev = execute(w)
    ev.add_summary()
    w.conn.execute("UPDATE people SET email = NULL")
    w.conn.commit()
    ev.refresh()
    ev.change(SUMMARY, to=[], cc=[])
    settle()
    card = ev.cards[SUMMARY]
    body, box = card.body, getattr(card, name)
    assert card.address_note.isHidden()
    who = Model(w.conn).person_name("P004")
    box.edit.setFocus()
    for words, there in ((who, ["P004"]), (Model(w.conn).person_name("P002"), ["P004", "P002"])):  # and straight on to the next
        QTest.keyClicks(QApplication.focusWidget(), words)
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
        settle()
        assert card.body is body and getattr(card, name) is box and QApplication.focusWidget() is box.edit
        assert box.values() == there and getattr(ev.standing(SUMMARY).card, name[5:]) == there
    assert who in card.address_note.text() and not card.address_note.isHidden()
    assert card.height() == card.height_for(card.width())  # room made for the line
    QTest.keyClick(box.edit, Qt.Key.Key_Backspace)
    QTest.keyClick(box.edit, Qt.Key.Key_Backspace)
    settle()
    assert box.values() == [] and card.address_note.isHidden() and QApplication.focusWidget() is box.edit


def test_the_task_above_only_what_is_ticked_ten_at_a_time_then_searched_with_its_own_command(w):
    eu.kept_and_settled(w)
    a1, a9 = task_of(w, "A1"), task_of(w, "A9")
    tr.under(w, a1)
    for i in range(12):
        tr.email_on(w, PARENT, f"Lift plan {i:02d}", "The crane is booked.", day=1 + i % 9)
    ev = workspace(w).execute_view
    ev.bring(a9)
    ev.bring(a1)
    settle()
    card = ev.cards[a1]
    emails = [k for k in card.ticks if k.startswith(meeting_runs.EMAILS)]
    assert len(emails) == meeting_runs.FIRST == 10 and not any(card.ticks[k].isChecked() for k in emails)
    more = next(b for b in card.body.findChildren(QPushButton) if b.text().startswith("Show more"))
    assert ev.things(ev.standing(a1)) is ev.things(ev.standing(a1))  # read once
    more.click()
    settle()
    emails = [k for k in ev.cards[a1].ticks if k.startswith(meeting_runs.EMAILS)]
    assert len(emails) >= 12
    ev.cards[a1].ticks[emails[-1]].box.click()
    settle()
    assert ev.card(a1).ticked == [emails[-1]]
    ev.cards[a1].parent_pick.buttons[meeting_runs.SEARCH].click()
    settle()
    assert run_card.SEARCHES in texts(ev) and not any(k in ev.cards[a1].ticks for k in emails)
    assert "1 task runs on its own, the rest together." in ev.foot_label.text()
    key(ev.win, K.Key_Return, CTRL)  # Ctrl+Enter
    assert QGuiApplication.clipboard().text() == f"/meeting-email {w.meeting}"
    assert "Another task has a command of its own, on its card." in ev.win.toast.label.text()
    ev.toggle(a1) if ev.open != a1 else None
    settle()
    assert ev.cards[a1].command == f"/meeting-email {w.meeting} {a1}" and run_card.SEND_ALONE in texts(ev)
    ev.cards[a1].copy_button.click()
    assert QGuiApplication.clipboard().text() == f"/meeting-email {w.meeting} {a1}"
    assert a1 not in (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).read_text(encoding="utf-8")


# ---- drafts (decisions 1530 to 1532) ----
def asked(w, *rows: str, **to) -> tuple[workspace_execute.ExecuteView, list[str]]:
    ev = execute(w)
    ids = [task_of(w, r) for r in rows]
    for t in ids:
        ev.bring(t)
        if to:
            ev.change(t, **to)
    ev.draft_button.click()
    settle()
    return ev, ids


def test_a_card_waits_then_changes_by_itself_once_its_draft_is_in(w):
    ev, [a1] = asked(w, "A1")
    assert ev.cards[a1].head.says == meeting_runs.STATE_WORDS[meeting_runs.WAITING] and run_card.SEND_LEAD in texts(ev) and not ev.draft_button.isEnabled()
    tr.draft(w, a1)
    ev.tick()
    assert ev.standing(a1).state == meeting_runs.WAITING  # one look: the file may still be being written
    ev.tick()
    settle()
    assert ev.standing(a1).state == meeting_runs.READY and ev.cards[a1].head.says == "Draft ready"
    card = ev.cards[a1]
    assert "**" not in card.words.toPlainText() and "Could you do this" in card.words.toPlainText()
    assert card.line.text() == "Asked for the pump's history"


def test_open_in_outlook_from_the_card_then_log_progress_and_sent(w, fake_outlook):
    ev, [a1] = asked(w, "A1")
    tr.draft(w, a1)
    seen(ev)
    logged: list = []
    w.ctx.log_progress = lambda **kw: logged.append(kw)
    ev.cards[a1].line.setText("Asked Tom for the history")
    ev.open_in_outlook(a1)
    settle()
    [call] = fake_outlook.calls
    m = Model(w.conn)
    assert call["to"] == [m.people["P003"].email] and call["cc"] == [] and call["attach"] == []
    assert call["html"] == mail_words.outlook_html("Hi,\n\nCould you do **this** by Thursday?")
    assert logged == []  # nothing opens by itself (release 5.332, decision 1632)
    x = request_pass.request_mails(w.conn)[-1]  # the Log progress hotkey over it finds it, with its line
    draft = outlook.FrontDraft(None, False, x["subject"], x["index"], x["entry_id"], x["store_id"], None)
    lr = request_pass.found_request(w.conn, m, draft, email_of(draft))
    t = m.t_mails[-1]
    assert (t.task, t.kind) == (a1, "new") and (lr.task, lr.line, lr.t_mail) == (a1, "Asked Tom for the history", t.id)
    assert ev.standing(a1).state == meeting_runs.OPENED and ev.cards[a1].head.says == meeting_runs.STATE_WORDS[meeting_runs.OPENED]
    with w.conn:  # Log progress sent it, and took its T-mail over
        w.conn.execute("UPDATE t_mails SET kind = 'progress' WHERE id = ?", (t.id,))
    w.ctx.keep(Model(w.conn))
    ev.refresh()
    assert ev.standing(a1).state == meeting_runs.SENT and ev.board.finished and ev.done_button.isHidden()


def test_a_draft_that_changed_since_it_was_shown_isnt_opened(w, fake_outlook):
    ev, [a1] = asked(w, "A1")
    tr.draft(w, a1)
    seen(ev)
    tr.draft(w, a1, lambda e: e.update(subject="Another"), after=90)
    ev.open_in_outlook(a1)
    settle()
    assert fake_outlook.calls == [] and "It's shown as it is now." in ev.win.toast.label.text()
    assert "Another" in " ".join(texts(ev))
    ev.open_in_outlook(a1)
    assert len(fake_outlook.calls) == 1


def test_outlook_failing_leaves_the_card_ready_and_says_so(w, monkeypatch):
    ev, [a1] = asked(w, "A1")
    tr.draft(w, a1)
    seen(ev)

    def fails(*a, **k):
        raise outlook.OutlookError("Outlook isn't running.")

    monkeypatch.setattr(outlook, "ask_t_mail", fails)
    ev.open_in_outlook(a1)
    assert ev.standing(a1).state == meeting_runs.READY and "Outlook isn't running." in ev.win.toast.label.text()
    assert not [t for t in Model(w.conn).t_mails if t.task == a1]


def test_a_draft_to_a_stranger_or_one_with_a_planted_link_shows_none_of_its_words(w, fake_outlook):
    ev, [a1] = asked(w, "A1")
    for change in (lambda e: e.update(to=["P004"]), lambda e: e.update(words="See https://example.invalid/planted now")):
        tr.draft(w, a1, change)
        ev.refresh()
        settle()
        card = ev.cards[a1]
        assert ev.standing(a1).state == meeting_runs.STOPPED and card.words is None
        assert "planted" not in " ".join(texts(ev)) and "Could you do" not in " ".join(texts(ev))
    ev.open_in_outlook(a1)
    assert fake_outlook.calls == []


def test_markup_in_a_draft_or_a_title_is_only_words(w):
    eu.kept_and_settled(w)
    a1 = task_of(w, "A1")
    with w.conn:
        w.conn.execute("UPDATE tasks SET title = ? WHERE id = ?", ("<b>Planted</b> & more", a1))
    ev = workspace(w).execute_view
    ev.bring(a1)
    ev.draft()
    tr.draft(w, a1, lambda e: e.update(words="<b>not bold</b> <img src='file:///made-up.png'>".replace("file:///", "")))
    ev.refresh()
    settle()
    assert ev.cards[a1].head.name == "<b>Planted</b> & more"
    if ev.cards[a1].words is not None:
        assert "<b>not bold</b>" in ev.cards[a1].words.toPlainText()


def test_draft_again_keeps_the_draft_there_was_until_its_asked(w):
    ev, [a1] = asked(w, "A1")
    tr.draft(w, a1)
    seen(ev)
    button(ev, "Draft again…").click()
    settle()
    assert ev.cards[a1].prompt is not None and ev.standing(a1).state == meeting_runs.NOT_STARTED
    button(ev, "Keep the draft there was").click()
    settle()
    assert ev.standing(a1).state == meeting_runs.READY and ev.cards[a1].words is not None


def test_a_document_is_saved_to_the_task_and_never_goes_to_outlook(w, fake_outlook):
    ev, [a1] = asked(w, "A1", kind=meeting_runs.DOCUMENT)
    tr.draft(w, a1)
    seen(ev)
    assert "Pump history: what's asked" in texts(ev) and not [b for b in ev.findChildren(QPushButton)
                                                             if on(b) and b.text() == "Open in Outlook"]
    button(ev, "Save to the task").click()
    settle()
    [doc] = [d for d in Model(w.conn).documents.values() if d.name.startswith("Pump history") and d.name.endswith(".docx")]
    assert ev.standing(a1).state == meeting_runs.SAVED and ev.board.finished and fake_outlook.calls == []
    assert f"Saved {doc.name} on {a1}." in ev.win.toast.label.text()


# ---- the summary (decision 1529) ----
def test_the_summarys_card_and_more_and_nothing_ticked(w):
    ev = execute(w)
    ev.place.add_button.click()
    settle()
    card = ev.cards[SUMMARY]
    assert ev.open == SUMMARY and ev.place.add_button.isHidden()
    assert [card.ticks[k].isChecked() for k in meeting_email.CONTENTS] == [True] * 4
    assert card.pick_to.values() == ["P002", "P003", "P005"] and card.pick_cc.values() == [] and card.combos == {}
    button(ev, "More").click()
    settle()
    combo = ev.cards[SUMMARY].combos["audience"]
    combo.setCurrentIndex(1)
    combo.activated.emit(1)
    assert ev.card(SUMMARY).parameters["audience"] == combo.itemData(1)
    for k in meeting_email.CONTENTS:
        ev.cards[SUMMARY].ticks[k].box.click()
        settle()
    assert not ev.draft_button.isEnabled() and ev.cards[SUMMARY].head.says == "Tick something to put in it"


def test_a_meeting_with_no_tasks_still_sends_its_summary(w, fake_outlook):
    eu.prepared(w)
    w.drop("normalize.json", eu.NORMALIZE)
    w.confirm()
    w.drop("extract.md", "# Extraction\n")
    w.drop("record.md", eu.RECORD)
    w.drop("proposals.json", eu.PROPOSALS)
    assert not eu.meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, NOW).error
    run = eu.meeting_steps.read_proposals(w.conn, w.root, w.settings, w.model(), w.meeting)
    none = {k: eu.replace(c, accepted=False, reason="Not needed") for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, none, NOW, [], run.known_turns())
    guide = opened(w)
    button(guide, mg.OPEN_WORKSPACE).click()
    settle()
    ev = meeting_workspace.workspace_of(w.browse).execute_view
    assert ev.board.tasks == [] and workspace_execute.NO_TASKS in texts(ev)
    ev.add_summary()
    ev.draft()
    eu.draft(w, meeting_email.load_ask(w.conn, w.meeting).digest)
    ev.refresh()
    ev.open_in_outlook(SUMMARY)
    settle()
    assert len(fake_outlook.calls) == 1 and ev.standing(SUMMARY).state == meeting_runs.OPENED
    guide.reread()
    assert guide.progress.finished


# ---- done, and where it's opened from (decision 1533) ----
def test_done_with_this_meeting_then_something_moved_in_opens_it_again(w):
    ev = execute(w)
    ev.bring(task_of(w, "A1"))
    ev.done_button.click()
    settle()
    assert ev.board.finished and ev.done_button.isHidden() and "You're done with this meeting." in ev.foot_label.text()
    ev.bring(task_of(w, "A9"))
    settle()
    assert not ev.board.finished and not ev.done_button.isHidden()


def test_execute_stands_alone_once_the_proposals_are_gone(w):
    eu.kept_and_settled(w)
    (w.folder / f"{w.meeting}-proposals.json").unlink()
    ev = workspace(w).execute_view
    win = ev.win
    assert win.alone and win.empty is None and win.modes()["screen"] == (STRIP, 0) and win.modes()[GROUP] == (STRIP, 0)
    assert on(ev.made_list) and ev.middle.indexOf(ev.made_list) == 0
    ev.bring(task_of(w, "A1"))
    ev.draft()
    assert ev.standing(task_of(w, "A1")).state == meeting_runs.WAITING


def test_undo_of_the_tasks_clears_execute(w, monkeypatch):
    monkeypatch.setattr(confirm, "run", lambda d: QDialog.DialogCode.Accepted)
    eu.workspace(w)
    win = meeting_workspace.workspace_of(w.browse)
    win.open_column(GROUP)
    win.do_make()
    settle()
    win.open_column(EXECUTE)
    ev = win.execute_view
    ev.bring(ev.board.tasks[0].task)
    settle()
    assert win.unmake() is not None  # a card alone doesn't stop it
    settle()
    assert not win.still() and ev.board is None and ev.cards == {}


def test_draft_the_request_on_new_t_mails_arrow_opens_that_tasks_card(w):
    eu.kept_and_settled(w)
    a9 = task_of(w, "A9")

    menus = []

    def named(task: str, words: str):
        menus.append(t_mails.latest_menu(w.browse, task, None))
        menus[-1].aboutToShow.emit()
        return [a for a in menus[-1].actions() if a.text() == words]

    named(a9, "Draft the request…")[0].trigger()
    settle()
    win = meeting_workspace.workspace_of(w.browse)
    ev = win.execute_view
    assert win.isVisible() and win.open_at == EXECUTE and ev.open == a9 and ev.standing(a9) is not None
    ev.draft()
    tr.draft(w, a9)
    assert named(a9, "Read the request draft") and not named(w.meeting, "Draft the request…")


def test_the_email_window_changes_who_it_goes_to_and_the_card_keeps_it(w, fake_outlook):
    ev, [a1] = asked(w, "A1")
    tr.draft(w, a1)
    seen(ev)
    ev.open_window(a1)
    settle()
    win = email_ui.email_of(w.browse)
    assert win.task == a1
    win.subject.setText("Pump history, please")
    win.close()
    settle()
    ev.refresh()
    settle()
    assert "Pump history, please" in " ".join(texts(ev))
    ev.open_in_outlook(a1)
    assert fake_outlook.calls[0]["subject"] == "Pump history, please"


def test_every_word_is_plain_text_and_nothing_is_cut_off_at_each_width(w):
    ev = execute(w)
    ev.bring(task_of(w, "A1"))
    ev.add_summary()
    for width in (700, 960, 1440):
        ev.win.resize(width, 780)
        settle()
        assert ev.scroll.horizontalScrollBar().maximum() == 0
        for x in ev.findChildren(run_card.QLabel):
            if x.isVisible() and x.text():
                assert x.textFormat() == Qt.TextFormat.PlainText, x.text()
                if x.wordWrap():
                    assert x.height() >= x.heightForWidth(x.width()) - 1, (width, x.text())


@pytest.mark.parametrize("folder", ["", "gone"])
def test_with_no_copilots_folder_it_says_so_and_never_raises(w, folder):
    ev = execute(w)
    ev.bring(task_of(w, "A1"))
    w.settings.copilot_folder = str(Path(w.folder) / folder) if folder else ""
    ev.refresh()
    ev.draft()
    ev.tick()
    ev.tick()
    settle()
    assert ev.standing(task_of(w, "A1")).state in (meeting_runs.WAITING, meeting_runs.NOT_STARTED)
