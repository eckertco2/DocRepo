"""The meeting email window and Pack out in Process with Copilot, offscreen (release 5.299, stage J of meeting processing;
the design workspace's ``docs/mods/meeting-emails-plan.md``, JE5 to JE7 and PO7): the email as edited being what
``outlook.ask_t_mail`` gets (its words formatted, and Outlook's to edit, since release 5.311), a T-mail of kind ``new`` on the
meeting and no wait; Set aside and Close; edits kept while the file is the same; and the owner's own follow-up. Since release
5.315 the summary is asked for on its card in the meeting workspace (``test_meeting_execute_ui.py``), and step 7 is one line,
with Open the workspace. Outlook is faked: nothing is opened or sent. The made-up debrief and made-up words only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from dataclasses import replace  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402
import test_meeting_guide_ui as gu  # noqa: E402
from test_meeting_guide_ui import NOW, button, close_windows, kind, opened, prepared, settle, texts  # noqa: E402
from test_meeting_steps import NORMALIZE, PROPOSALS, RECORD  # noqa: E402

from docrepo import conversations, mail_words, meeting_email, meeting_file, meeting_runs, meeting_steps, outlook, people  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import meeting_open, meeting_workspace  # noqa: E402
from docrepo.ui import meeting_email as email_ui  # noqa: E402
from docrepo.ui.run_card import SUMMARY  # noqa: E402

qapp, w = gu.qapp, gu.w  # the guide's fixtures: the debrief on the sample root, the browse window, Copilot's folder
GUID = bytes(range(16))
EMAIL_GOOD = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief" / "email-good.json"
EMAIL = EMAIL_GOOD.read_text(encoding="utf-8")


def email_good() -> str:
    return EMAIL


def kept_and_settled(w) -> None:
    """The debrief run to its record kept and its proposals settled, every row not yet decided accepted."""
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("extract.md", "# Extraction\n")
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, NOW).error
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, w.model(), w.meeting)
    choices = {k: replace(c, accepted=True)
               for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, choices, NOW, [], run.known_turns())


def draft(w, asked: str, change=None) -> None:
    """meeting-email's draft, a second after the ask's ``email.md``."""
    data = json.loads(email_good().replace("T000123", w.meeting))
    data["asked"] = asked
    data["emails"][0]["parameters"] = dict(meeting_email.load_ask(w.conn, w.meeting).parts[0].parameters)  # as asked for
    if change is not None:
        change(data)
    path = w.drop("email.json", json.dumps(data, ensure_ascii=False))
    then = (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).stat().st_mtime + 1
    os.utime(path, (then, then))


@pytest.fixture
def fake_outlook(monkeypatch):
    calls: list[dict] = []

    def ask(now, to, subject, words, what="Ask for an update", cc=(), attach=(), html="", page=None):
        calls.append(dict(to=list(to), cc=list(cc), subject=subject, words=words, what=what, html=html, page=page))
        return outlook.AskOpened(outlook.Opened(conversations.new_index(now, GUID), "saved"), bool(to),
                                 "html" if html else "editor", bool(cc), formatted=bool(html))

    monkeypatch.setattr(outlook, "ask_t_mail", ask)
    return calls


def summary_asked(w, *rows: str) -> meeting_workspace.MeetingWorkspace:
    """The workspace on Execute, the summary asked for, and an email from the task each of ``rows`` made."""
    kept_and_settled(w)
    ws = meeting_workspace.open_workspace(w.browse, w.meeting, meeting_workspace.EXECUTE)
    ev = ws.execute_view
    ev.add_summary()
    for f in [f for f in ev.board.tasks if set(f.rows) & set(rows)]:
        ev.bring(f.task)
    ev.draft()
    settle()
    return ws


# ---- step 7 in the guide (release 5.315, decision 1533) ----
def test_step_7_is_one_line_with_open_the_workspace_and_done_with_this_meeting(w):
    kept_and_settled(w)
    guide = opened(w)
    settle()
    assert kind(guide) == mg.PACK_OUT and "Nothing moved in yet" in texts(guide)
    go, vp, bar = button(guide, mg.OPEN_WORKSPACE), guide.scroll.viewport(), guide.scroll.verticalScrollBar()
    assert guide.default_button is go  # Enter opens it
    assert go.mapTo(vp, QPoint(0, 0)).y() >= 0 and go.mapTo(vp, QPoint(0, go.height())).y() <= vp.height()  # scrolled to it
    mid = bar.maximum() // 2
    bar.setValue(mid)
    guide.reread()  # F5: where the owner left it
    settle()
    assert bar.value() == mid
    go.click()
    settle()
    ws = meeting_workspace.workspace_of(w.browse)
    assert ws.isVisible() and ws.open_at == meeting_workspace.EXECUTE
    ws.execute_view.add_summary()
    ws.execute_view.bring(ws.execute_view.board.tasks[0].task)
    ws.execute_view.draft()
    ws.execute_view._tell_guide()  # its short wait, over
    assert "0 of 2 done" in texts(guide) and not guide.progress.finished
    button(guide, mg.DONE_WITH).click()
    settle()
    assert guide.progress.finished and "You're done with this meeting: 0 of 2 done." in " ".join(texts(guide))
    assert ws.execute_view.board.done and ws.execute_view.done_button.isHidden()  # the workspace says so too
    ws.close()
    button(guide, mg.OPEN_WORKSPACE).click()  # still reached once it's done
    settle()
    assert ws.isVisible() and ws.open_at == meeting_workspace.EXECUTE


# ---- the email window (JE5, JE6) ----
def test_the_email_as_edited_is_what_outlook_gets_and_a_new_t_mail_is_kept_on_the_meeting(w, fake_outlook):
    ws = summary_asked(w)  # asked To Priya Shah, Tom Becker and Tyler Nguyen, as the attendees start it
    people.update_person(w.conn, "P005", email=None)  # Tyler Nguyen has no address in People now
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, lambda d: d["emails"][0].update(to=["P002", "P003", "P005"]))
    ws.execute_view.refresh()
    ws.execute_view.open_window(SUMMARY)
    settle()
    win = email_ui.email_of(w.browse)
    assert win is not None and win.isVisible() and win.meeting == w.meeting
    assert win.subject.text() == "Pump trip debrief: what we found and what's next"
    assert win.to.values() == ["P002", "P003", "P005"] and win.cc.values() == []
    assert meeting_email.code_words("no-address") in texts(win)
    assert win.words.isReadOnly()  # since release 5.311 its words are changed in Outlook (decision 1499)
    win.subject.setText("Pump trip debrief: what we agreed")
    waits_before = len(Model(w.conn).waits)
    win.open_button.click()
    settle()
    [call] = fake_outlook
    assert call["subject"] == "Pump trip debrief: what we agreed" and call["words"] == json.loads(EMAIL)["emails"][0]["words"]
    assert call["html"] == ""  # a format 1 draft: plain text, in as it always was
    m = Model(w.conn)
    assert call["what"] == meeting_email.WHAT and call["cc"] == []
    assert call["to"] == [m.people["P002"].email, m.people["P003"].email] and all(call["to"])  # People's addresses only
    assert "Tyler Nguyen has no email address in People, so add them in Outlook." in win.said.text()  # left out, named
    t = m.t_mails[-1]
    assert (t.task, t.kind) == (w.meeting, "new")
    assert len(m.waits) == waits_before  # a summary email asks nothing: no wait
    [kept] = sorted((w.root / "Imports").glob(f"* {w.meeting} email opened.json"))
    data = json.loads(kept.read_text(encoding="utf-8"))
    assert data["changed"] is True and data["as_opened"]["subject"] == "Pump trip debrief: what we agreed"
    assert win.open_button.text() == "Open in Outlook again"
    s = ws.execute_view.standing(SUMMARY)
    assert s.state == meeting_runs.OPENED and ws.execute_view.board.finished  # opened is done, for the summary
    guide = opened(w)
    assert guide.progress.finished and "1 of 1 done." in texts(guide)
    win.close()


def test_set_aside_closes_the_window_and_puts_the_card_back_and_close_keeps_the_edits(w, fake_outlook):
    ws = summary_asked(w)
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest)
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    win.subject.setText("Short and made up")
    win.close()  # Close keeps the edits while the file is the same
    settle()
    again = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    assert again.subject.text() == "Short and made up"
    next(b for b in again.findChildren(QPushButton) if b.text() == "Set aside").click()
    settle()
    assert not again.isVisible() and fake_outlook == []
    assert ws.execute_view.standing(SUMMARY) is None and ws.execute_view.board.finished  # its card put back


def test_a_new_draft_drops_the_edits_on_the_old_one(w):
    ws = summary_asked(w)
    digest = meeting_email.load_ask(w.conn, w.meeting).digest
    draft(w, digest)
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    win.subject.setText("An edit on the first draft")
    win.close()
    draft(w, digest, lambda d: d["emails"][0].update(subject="Pump trip debrief: the second draft"))
    again = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    assert again.subject.text() == "Pump trip debrief: the second draft"
    assert again.words.toPlainText() == json.loads(EMAIL)["emails"][0]["words"]  # as the second draft wrote it
    # The first draw's rows are hidden as they go, never left to paint under the second's (after the pictures of 5.300).
    assert [x for x in again.findChildren(email_ui.WordsView) if x.isVisibleTo(again)] == [again.words]
    again.close()


# ---- after a separate review of 5.299 ----
def test_open_in_outlook_reads_again_first_and_refuses_when_asked_again_since(w, fake_outlook):
    ws = summary_asked(w)
    a = meeting_email.load_ask(w.conn, w.meeting)
    draft(w, a.digest)
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    assert win.open_button.isEnabled()
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting,  # asked again behind the window
                            [replace(a.parts[0], parameters={**a.parts[0].parameters, "abstract": "out"})], NOW)
    asked = meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE
    later = meeting_email.email_path(w.folder, w.meeting).stat().st_mtime + 60  # the new email.md after the draft
    os.utime(asked, (later, later))
    win.open_button.click()
    settle()
    assert fake_outlook == [] and not win.open_button.isEnabled()
    assert "It wasn't opened in Outlook" in texts(win)
    assert "You asked again since this draft was read, so it may not be what you asked for now." in texts(win)
    assert win.reload_button is not None and win.reload_button.text() == "Read the draft again"
    win.reload_button.click()
    settle()
    assert win.stale is None and win.reload_button is None and "There's no draft to read" in texts(win)  # it's older than the ask
    win.close()


def test_the_window_survives_a_draft_it_cant_read(w, monkeypatch):
    ws = summary_asked(w)
    path = w.drop("email.json", "[" * 100_000 + "]" * 100_000)  # nested too deep for Python's JSON reader
    then = (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).stat().st_mtime + 1
    os.utime(path, (then, then))
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    assert "The draft can't be used" in texts(win) and "not-json" in texts(win)
    assert not win.open_button.isEnabled()

    def broken(*args, **kwargs):
        raise RuntimeError("made up")

    monkeypatch.setattr(meeting_email, "pack_out", broken)
    win.check_now()  # coming back: a caution, never an exception in a Qt slot
    settle()
    assert win.said.text() == "The draft couldn't be read again: what's shown is as it was read."
    win.load(w.meeting)
    settle()
    assert "There's no draft to read" in texts(win) and not win.open_button.isEnabled()
    win.close()


def test_an_email_asked_for_before_the_release_with_its_follow_ups_apart_is_still_read(w):
    """An ask of releases 5.299 to 5.314: its card says Read the drafts…, and the window says which email is missing."""
    kept_and_settled(w)
    folder = meeting_email.pack_folder(w.root, w.meeting)
    (folder / meeting_email.ASK_FILE).write_text(meeting_email.agent_pack.DATA_LINE + "\n", encoding="utf-8")
    part = meeting_email.Part("summary", ["P003"], [], {**meeting_email.DEFAULTS, "follow_ups": "apart"})
    ns = (folder / meeting_email.ASK_FILE).stat().st_mtime_ns
    old = meeting_email.Ask(w.meeting, meeting_email.settled_file(w.conn, w.root, w.meeting)[0].name, "2026-12-15 10:00:00", [part],
                            "a1b2c3d4e5f6", [], [], False, ns)
    meeting_email.save_ask(w.conn, old)
    assert [k for k, _ in old.emails()] == ["summary", "follow-ups"]
    draft(w, old.digest, lambda d: (d["emails"][0]["parameters"].update(follow_ups="apart"), d["emails"][0].update(to=["P003"], cc=[])))
    ws = meeting_workspace.open_workspace(w.browse, w.meeting, meeting_workspace.EXECUTE)
    ws.execute_view.toggle(SUMMARY)
    settle()
    assert ws.execute_view.standing(SUMMARY).state == meeting_runs.READY
    line = "The follow-ups email you asked for isn't in the draft."
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    assert line in texts(win) and win.open_button.isEnabled()
    win.close()


# ---- the owner's own follow-up (PO7) ----
def workspace(w) -> meeting_workspace.MeetingWorkspace:
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("extract.md", "# Extraction\n")
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, NOW).error
    win = meeting_workspace.open_workspace(w.browse, w.meeting)
    settle()
    return win


def test_an_added_follow_up_is_settled_and_can_be_written_from(w):
    win = workspace(w)
    added = win.add_follow_up("Order a spare seal kit")
    settle()
    assert added == "O1" and [c.id for c in win.groups.ws.added] == ["O1"] and win.groups.approved("O1")
    win.open_column(meeting_workspace.GROUP)
    win.do_make()
    settle()
    model = Model(w.conn)
    assert any(t.title == "Order a spare seal kit" for t in model.tasks.values())
    win.open_column(meeting_workspace.EXECUTE)
    own = next(f for f in win.execute_view.board.tasks if f.title == "Order a spare seal kit")
    win.execute_view.bring(own.task)
    settle()
    assert win.execute_view.standing(own.task) is not None
    settled = meeting_email.settled_file(w.conn, w.root, w.meeting)
    assert settled is not None
    rows = {r["id"]: r for r in json.loads(settled[0].read_text(encoding="utf-8"))["rows"]}
    assert rows["O1"]["added"] == "owner" and rows["O1"]["item"]["text"] == "Order a spare seal kit"
    close_windows(w.browse)
    QApplication.processEvents()


# ---- the words as they'll look (release 5.311, decisions 1498 to 1500) ----
FORMATTED = EMAIL_GOOD.with_name("email-formatted.json").read_text(encoding="utf-8")
MARKED = json.loads(FORMATTED)["emails"][0]["words"]


def marked(data) -> None:
    data.update(format=meeting_email.FORMAT)
    data["emails"][0]["words"] = MARKED


def shown(w, change=marked) -> email_ui.MeetingEmail:
    ws = summary_asked(w)
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, change)
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    return win


def test_the_words_are_shown_formatted_read_only_with_edit_it_in_outlook_beside_them(w, fake_outlook):
    win = shown(w)
    view = win.words
    assert view.isReadOnly() and not view.openLinks() and not view.openExternalLinks()
    assert "**" not in view.toPlainText() and "seal weeping at the gland" in view.toPlainText()
    cursor = view.document().find("seal weeping at the gland")
    assert cursor.charFormat().fontWeight() > 400 and view.document().find("Replace the V-110").currentList() is not None
    assert view.document().find("Pull the pump").currentList().format().indent() == 2
    assert view.loadResource(2, QUrl("file:///made-up.png")) is None
    win.edit_link.click()  # there's one draft to edit: Outlook's
    settle()
    [call] = fake_outlook
    assert call["html"] == mail_words.outlook_html(MARKED) and call["words"] == mail_words.plain(MARKED) and call["page"] is not None
    assert "formatting" not in win.said.text() and "clipboard" not in win.said.text()
    [kept] = sorted((w.root / "Imports").glob(f"* {w.meeting} email opened.json"))
    data = json.loads(kept.read_text(encoding="utf-8"))
    assert data["changed"] is False and data["as_opened"]["words"] == MARKED
    win.close()


def test_a_drafts_tags_and_addresses_are_only_words_in_the_view(w, fake_outlook):
    words = "Hi,\n\n<b>not bold</b> <img src='file:///made-up.png'>\n\nThanks,"

    def change(data):
        marked(data)
        data["emails"][0]["words"] = words

    win = shown(w, change)
    if win.words is None:  # an address in it: stopped, and none of it shown
        assert "made-up.png" not in " ".join(texts(win))
    else:
        assert win.words.toPlainText() == words
    win.close()
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, lambda d: (marked(d), d["emails"][0].update(words="<b>not bold</b>")))
    win = email_ui.open_email(w.browse, w.meeting)
    settle()
    assert win.words.toPlainText() == "<b>not bold</b>" and meeting_email.code_words("markup") in texts(win)
    win.close()


def test_words_typed_over_this_very_draft_before_the_release_are_shown_and_used_as_plain_text(w, fake_outlook):
    ws = summary_asked(w)
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, marked)
    ws.cards_changed()
    digest = meeting_email.pack_out(w.conn, w.root, w.settings, w.model(), w.meeting).digest
    old = meeting_email.Written(("P002",), (), "My subject", "Typed **by me**\n- as text")
    meeting_email.save_edits(w.conn, w.meeting, digest, {0: old})
    win = email_ui.open_email(w.browse, w.meeting)
    settle()
    assert win.words.toPlainText() == old.words and win.subject.text() == "My subject"
    assert "These are the words you typed over this draft, as plain text." in texts(win)
    win.close()  # and closing keeps them, whatever else changed
    assert meeting_email.load_edits(w.conn, w.meeting, digest)[0] == old
    win = email_ui.open_email(w.browse, w.meeting)
    settle()
    win.open_button.click()
    settle()
    assert (fake_outlook[0]["words"], fake_outlook[0]["html"]) == (old.words, "")
    win.close()
    assert meeting_email.load_edits(w.conn, w.meeting, "another draft") == {}  # a new draft drops them


@pytest.mark.parametrize("taken", ["plain", "nothing"])
def test_formatting_that_didnt_go_in_is_said_and_words_not_taken_are_on_the_clipboard_both_ways(w, monkeypatch, taken):
    put: list = []
    monkeypatch.setattr(meeting_open.clip, "put", lambda html, text: put.append((html, text)))
    monkeypatch.setattr(outlook, "ask_t_mail", lambda now, to, *a, **k: outlook.AskOpened(
        outlook.Opened(conversations.new_index(now, GUID), "saved"), bool(to), "editor" if taken == "plain" else "", False))
    win = shown(w)
    win.open_button.click()
    settle()
    if taken == "plain":
        assert meeting_open.PLAIN_WORDS in win.said.text() and put == []
    else:
        assert meeting_open.PASTE_WORDS in win.said.text() and put == [(mail_words.clip(MARKED), mail_words.plain(MARKED))]
    win.close()
