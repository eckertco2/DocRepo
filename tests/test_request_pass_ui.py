"""The email window on a draft from a meeting's task, and Log progress on it, offscreen (release 5.300; the design workspace's
``docs/mods/meeting-emails-plan.md``, RQ4 to RQ8 and PO4 to PO6): its task line, files, line, state and sources; Open in
Outlook attaching the files ticked, keeping a T-mail of kind ``new`` on the task and opening Log progress on it; Enter there
sending it only as RQ8 (a) says, from the hotkey too. Asked for from the meeting workspace's cards since release 5.315, whose
own tests are ``test_meeting_execute_ui.py``'s. Outlook is faked: nothing is opened or sent. Made-up words only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
import types  # noqa: E402
from dataclasses import replace  # noqa: E402
from datetime import timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
import test_meeting_email_ui as eu  # noqa: E402
import test_meeting_guide_ui as gu  # noqa: E402
from test_meeting_guide_ui import NOW, settle, texts  # noqa: E402

from docrepo import conversations, mail_words, meeting_email, meeting_runs, outlook, request_pass  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import Recipient  # noqa: E402
from docrepo.ui import meeting_workspace  # noqa: E402
from docrepo.ui import meeting_email as email_ui  # noqa: E402
from docrepo.ui.log_progress import LogProgress  # noqa: E402

qapp, w = gu.qapp, gu.w
GUID = bytes(range(16))
REQUEST = (Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief" / "request-good.json").read_text(encoding="utf-8")


def follow(w, row: str) -> request_pass.FollowUp:
    data = meeting_email.settled_file(w.conn, w.root, w.meeting)[1]
    return next(f for f in request_pass.follow_ups(w.model(), data, None) if row in f.rows)


def drop_request(w, task: str, asked: str, change=None) -> Path:
    data = json.loads(REQUEST.replace("T000123", w.meeting).replace("T000460", task))
    data["asked"] = asked
    if change is not None:
        change(data["emails"][0])
    path = request_pass.request_path(w.folder, task)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    then = (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).stat().st_mtime + 1
    os.utime(path, (then, then))
    return path


class Item:
    """The new email Outlook opened, as far as Log progress's send goes."""


def copy_of(to=(), cc=(), bcc=()):
    """An email's copy as the .msg reader gives it: its recipients, resolved to addresses."""
    rs = [Recipient(a.split("@")[0], kind, a, "smtp") for kind, xs in (("to", to), ("cc", cc), ("bcc", bcc)) for a in xs]
    return types.SimpleNamespace(recipients=rs, to="; ".join(to), in_reply_to="", refs="", message_id="")


@pytest.fixture
def fake_outlook(monkeypatch):
    """Outlook faked: each new email opened (its full paths attached kept, a conversation index of its own), and the
    email read back (``held``: as asked when None; ``gone`` when Outlook no longer has it)."""
    fake = types.SimpleNamespace(calls=[], held=None, gone=False, reads=0)

    def ask(now, to, subject, words, what="Ask for an update", cc=(), attach=(), html="", page=None):
        fake.calls.append(dict(to=list(to), cc=list(cc), subject=subject, words=words, what=what, html=html,
                               attach=[Path(p).name for p in attach], paths=[str(p) for p in attach]))
        index = conversations.new_index(now, bytes([len(fake.calls)] * 16))
        return outlook.AskOpened(outlook.Opened(index, "saved"), bool(to), "editor", bool(cc),
                                 tuple(Path(p).name for p in attach), (), Item(), formatted=bool(html))

    def read_draft(item, scratch):
        fake.reads += 1
        if fake.gone:
            return None
        return fake.held if fake.held is not None else copy_of(fake.calls[-1]["to"], fake.calls[-1]["cc"])

    monkeypatch.setattr(outlook, "ask_t_mail", ask)
    monkeypatch.setattr(outlook, "read_draft", read_draft)
    return fake


def requests_asked(w) -> meeting_workspace.MeetingWorkspace:
    """The workspace on Execute, two cards asked for: A1's (Tom) and A9's (Priya)."""
    eu.kept_and_settled(w)
    ws = meeting_workspace.open_workspace(w.browse, w.meeting, meeting_workspace.EXECUTE)
    for row in ("A1", "A9"):
        ws.execute_view.bring(follow(w, row).task)
    ws.execute_view.draft()
    settle()
    return ws


# ---- Log progress on a request (RQ6, RQ8 (a)) ----
@pytest.fixture
def progress_window(w, monkeypatch):
    said: list = []
    app = types.SimpleNamespace(ctx=w.ctx, progress_logged=lambda done, text, trouble: said.append((text, trouble)))
    lp = LogProgress(app)
    lp.calls = []
    monkeypatch.setattr(outlook, "send_draft", lambda draft: lp.calls.append(("send", draft.subject)), raising=False)
    monkeypatch.setattr(outlook, "show_draft", lambda draft: lp.calls.append(("show", draft.subject)) or True, raising=False)
    monkeypatch.setattr(outlook, "allow_outlook", lambda step: None)
    yield lp
    lp.picker.hide()
    lp.hide()
    lp.deleteLater()
    QApplication.processEvents()


def opened_request(w, fake_outlook) -> request_pass.LogRequest:
    ws = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest)
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    got: list = []
    w.ctx.log_request = got.append
    win.open_button.click()
    settle()
    return got[0]


def test_enter_sends_the_request_docrepo_opened_and_it_counts_as_logged(w, fake_outlook, progress_window):
    lr = opened_request(w, fake_outlook)
    lp = progress_window
    lp.open_for(lr.draft, lr.task, state=lr.state, request=lr)
    assert lp.task == lr.task and lp.line.text() == lr.line and lp.line.selectedText() == lr.line
    assert lp.state_key == "Waiting" and lp.people == ["P003"]
    assert lp.sends() and lp.enter.text() == "Send and log"
    tom = Model(w.conn).people["P003"].email
    assert lp.email_line.text().endswith(f"To {tom.split('@')[0]} · a draft in its own window</span>")  # as Outlook holds it
    reads = fake_outlook.reads
    lp.submit()
    settle()
    assert lp.calls == [("send", lr.subject)] and fake_outlook.reads == reads + 1  # read again just before the send
    assert lr.used
    m = Model(w.conn)
    assert next(t for t in m.t_mails if t.id == lr.t_mail).kind == "progress"  # taken over: the card reads it as sent
    b = meeting_runs.read(w.conn, w.root, w.settings, m, w.meeting)
    assert b.standing(lr.task).state == meeting_runs.SENT and meeting_runs.step_words(b) == "1 of 2 done"


def test_enter_never_sends_a_request_outlook_holds_otherwise(w, fake_outlook, progress_window):
    """After a separate review of 5.300 (RQ8 (a)): what Outlook holds decides, never DocRepo's own value. To, Cc and Bcc
    as People's addresses exactly (case aside), To filled by Outlook, everyone with an address; read again at Enter."""
    lr = opened_request(w, fake_outlook)
    lp = progress_window
    m = Model(w.conn)
    tom, priya = m.people["P003"].email, m.people["P002"].email

    def sends_with(copy, request=lr) -> bool:
        request.draft.copy = copy
        lp.open_for(request.draft, request.task, state=request.state, request=request)
        return lp.sends()

    assert sends_with(copy_of([tom])) and sends_with(copy_of([tom.upper()]))
    assert not sends_with(copy_of(["someone.else@example.com"]))
    assert lp.enter.text() == "Log" and lp.after.text().endswith(request_pass.CHANGED_WORDS)
    assert "someone.else" in lp.email_line.text()  # the window shows who it goes to now
    assert not sends_with(copy_of([tom], cc=[priya])) and not sends_with(copy_of([tom], bcc=[priya]))
    assert not sends_with(copy_of([tom, priya])) and not sends_with(copy_of([]))
    assert not sends_with(None) and lp.after.text().endswith(request_pass.UNREAD_WORDS)
    unfilled = replace(lr, to_filled=False)
    assert not sends_with(copy_of([tom]), unfilled) and lp.after.text().endswith(request_pass.UNFILLED_WORDS)
    assert not sends_with(copy_of([tom]), replace(lr, complete=False))
    lp.open_for(replace(lr.draft), lr.task, state=lr.state, request=lr)  # another email than the one it names
    assert not lp.sends()
    # Changed in Outlook between the window's read and Enter: logged, brought to the front, never sent.
    assert sends_with(copy_of([tom]))
    fake_outlook.held = copy_of([tom, "someone.else@example.com"])
    said: list = []
    lp.app.progress_logged = lambda done, text, trouble: said.append((text, trouble))
    lp.submit()
    settle()
    assert lp.calls == [("show", lr.subject)]
    [(text, trouble)] = said
    assert trouble and request_pass.CHANGED_WORDS in text
    # Read again at Enter: Outlook not read says so, and as filled is no reason at all (after the recheck of 5.300).
    fake_outlook.gone = True
    assert lp._not_as_written(lr, lr.draft) == request_pass.UNREAD_WORDS
    fake_outlook.gone, fake_outlook.held = False, copy_of([tom])
    assert lp._not_as_written(lr, lr.draft) == ""


def test_log_progress_on_the_card_never_reuses_a_stale_request(w, fake_outlook, progress_window):
    """After a separate review of 5.300: the pass's Log progress… offers the request opened only while it's still to log;
    logged, sent, or gone from Outlook, it's dropped and Log progress opens on the task with no email."""
    from docrepo.ui import request_pass as rp_ui

    lr = opened_request(w, fake_outlook)
    asked, logged = [], []
    w.ctx.log_request, w.ctx.log_progress = asked.append, lambda **kw: logged.append(kw)

    def card_click() -> None:
        r = meeting_runs.read(w.conn, w.root, w.settings, Model(w.conn), w.meeting).standing(lr.task).request
        rp_ui.log_it(w.browse, r)

    w.browse.last_request = lr
    card_click()
    assert asked == [lr] and logged == []
    fake_outlook.gone = True  # deleted in Outlook: gone
    card_click()
    assert asked == [lr] and len(logged) == 1 and w.browse.last_request is None
    fake_outlook.gone = False
    w.browse.last_request = lr
    with w.conn:  # sent from Outlook and captured: no longer a draft
        w.conn.execute("UPDATE t_mails SET capture = 'C000001' WHERE id = ?", (lr.t_mail,))
    card_click()
    assert asked == [lr] and len(logged) == 2 and w.browse.last_request is None
    with w.conn:
        w.conn.execute("UPDATE t_mails SET capture = NULL WHERE id = ?", (lr.t_mail,))
    w.browse.last_request, lr.used = lr, True  # logged already
    card_click()
    assert asked == [lr] and len(logged) == 3 and w.browse.last_request is None


def test_a_request_is_known_from_the_hotkey_however_old_or_asked_again_and_a_reply_sends_as_ever(w, fake_outlook,
                                                                                                 progress_window):
    """After a separate review of 5.300: every request opened is kept for good, so the hotkey knows one, opened twice (Do
    again…) or 15 days on, and never sends one whose recipients it can't read; a reply in its conversation sends as any
    reply does."""
    lr = opened_request(w, fake_outlook)
    lp = progress_window
    a1 = follow(w, "A1")
    ws = meeting_workspace.workspace_of(w.browse)
    ws.execute_view.change(a1.task, again=True)  # Draft again…
    w.ctx.now = lambda: NOW + timedelta(minutes=5)
    ws.execute_view.draft()
    drop_request(w, a1.task, ws.execute_view.card(a1.task).run["digest"])
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    got: list = []
    w.ctx.log_request = got.append
    win.open_button.click()
    settle()
    [lr2] = got
    assert lr2.draft.index != lr.draft.index

    def hotkey(index: str, subject: str = lr.subject):
        return types.SimpleNamespace(item=object(), inline=False, subject=subject, index=index, entry_id="", store_id="",
                                     copy=None)

    w.ctx.now = lambda: NOW + timedelta(days=15)
    for index in (lr.draft.index, lr2.draft.index):  # the first draft still known after the second; 15 days on
        lp.open_for(hotkey(index))
        assert lp.request is not None and lp.request.found and not lp.sends() and lp.enter.text() == "Log"
        assert lp.after.text().endswith(request_pass.UNREAD_WORDS)
    lp.open_for(hotkey(lr.draft.index + "0A0B0C0D0E", f"RE: {lr.subject}"))  # Tom's reply, answered
    assert lp.request is None and not lp.no_send and lp.sends() and lp.enter.text() == "Send and log"
    lp.ctx.settings.progress_sends = False
    lp.open_for(lr2.draft, lr2.task, state=lr2.state, request=lr2)
    assert not lp.sends()
    lp.ctx.settings.progress_sends = True


def test_attach_lists_every_file_offered_and_only_those_ticked_reach_outlook(w, fake_outlook, tmp_path, monkeypatch):
    """The pictures of 5.300 (RQ4): Attach lists every file offered, meeting-email's picks first and ticked, the rest
    unticked, each with its size; and Outlook gets the paths of those ticked and offered only, never one named and not
    offered."""
    files = []
    for doc, name, size in (("D000901", "Seal history.xlsx", 2048), ("D000902", "Pump drawing.pdf", 4096)):
        p = tmp_path / name
        p.write_bytes(b"x" * size)
        files.append(request_pass.Offered(doc, name, "xlsx" if name.endswith("xlsx") else "pdf", size, str(p)))
    monkeypatch.setattr(request_pass, "files_for", lambda model, root, ids: list(files))
    ws = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest,
                 lambda e: e.update(attach=["D000902", "D999999"]))
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    assert list(win.ticks) == ["D000902", "D000901"]  # the pick first
    assert [b.isChecked() for b in win.ticks.values()] == [True, False]
    assert win.ticks["D000901"].text() == "Seal history.xlsx · 2 KB" and email_ui.NO_FILES not in texts(win)
    win.open_button.click()
    settle()
    [call] = fake_outlook.calls
    assert call["paths"] == [files[1].path]  # D000901 unticked and D999999 never offered: neither reached Outlook
    assert all(p in {f.path for f in files} for c in fake_outlook.calls for p in c["paths"])


def test_attach_says_so_when_no_file_is_offered(w, fake_outlook, monkeypatch):
    monkeypatch.setattr(request_pass, "files_for", lambda model, root, ids: [])
    ws = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest)
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    assert win.ticks == {} and email_ui.NO_FILES in texts(win)
    win.close()


def test_the_summary_then_a_request_in_the_same_window_shows_only_the_requests_rows(w):
    """The pictures of 5.300: the summary's rows hidden as they go, never painting under the request's."""
    ws = eu.summary_asked(w, "A1")
    asked = meeting_email.load_ask(w.conn, w.meeting)
    eu.draft(w, asked.digest)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, asked.rounds[0].digest)
    win = email_ui.open_email(w.browse, w.meeting, ws)
    settle()
    assert win.task is None and win.words is not None
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    assert win.task == a1.task
    assert [x for x in win.findChildren(email_ui.WordsView) if x.isVisibleTo(win)] == [win.words]
    shown = [x.text() for x in win.findChildren(QLabel) if x.isVisibleTo(win)]
    assert not any(x.startswith("Edits are kept while this draft is the same") for x in shown)  # the summary's foot
    assert [shown.count(x) for x in ("To", "Cc", "Subject", "Attach")] == [1, 1, 1, 1]
    win.close()


@pytest.mark.parametrize("change", [
    lambda e: e["progress"].update(state=["Waiting on a reply"]),
    lambda e: e["progress"].update(line={"x": 1}),
    lambda e: e.update(attach={"D000005": True}),
])
def test_a_request_with_odd_field_types_is_drawn_as_one_that_cant_be_used(w, change):
    """After a separate review of 5.300: whatever type meeting-email wrote, a stop code, and the card still drawn."""
    ws = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest, change)
    ws.cards_changed()
    ws.execute_view.toggle(a1.task)
    settle()
    s = ws.execute_view.standing(a1.task)
    assert s.state == meeting_runs.STOPPED and meeting_email.BAD_FIELD in " ".join(texts(ws))
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    assert win.isVisible() and not win.open_button.isEnabled()
    win.close()


# ---- a request edited in Outlook, then the hotkey (release 5.311, decision 1501) ----
def front(lr, copy, index=None, entry_id="", store_id="", subject=None):
    """The request's email in front in Outlook, as the hotkey reads it."""
    return outlook.FrontDraft(Item(), False, subject or lr.subject, lr.draft.index if index is None else index, entry_id,
                              store_id, copy)


def test_the_hotkey_sends_a_request_edited_in_outlook_to_whom_it_was_opened_to(w, fake_outlook, progress_window):
    """The owner's words: "if I edit a request in Outlook, yes, enter in log progress still should send it"."""
    lr = opened_request(w, fake_outlook)
    lp = progress_window
    m = Model(w.conn)
    lp.open_for(front(lr, copy_of([m.people["P003"].email]), subject="Another subject, typed in Outlook"))
    assert lp.request.found and not lp.no_send and lp.task == lr.task
    assert lp.line.text() == lr.line and lp.line.selectedText() == lr.line and lp.state_key == "Waiting" and lp.people == ["P003"]
    assert lp.sends() and lp.enter.text() == "Send and log"
    reads = fake_outlook.reads
    lp.submit()
    settle()
    assert lp.calls == [("send", "Another subject, typed in Outlook")] and fake_outlook.reads == reads + 1
    m = Model(w.conn)
    assert next(t for t in m.t_mails if t.id == lr.t_mail).kind == "progress"  # one email, one T-mail
    # Logged since, so its line isn't offered twice; the email is still known.
    lp.open_for(front(lr, copy_of([m.people["P003"].email])))
    assert lp.request.found and lp.line.text() == ""


def test_the_hotkey_never_sends_a_request_whose_recipients_changed_or_cant_be_read(w, fake_outlook, progress_window):
    lr = opened_request(w, fake_outlook)
    lp = progress_window
    m = Model(w.conn)
    tom, priya = m.people["P003"].email, m.people["P002"].email
    unread = copy_of([tom])
    unread.recipients_unread = 1
    for copy, why in ((copy_of([priya]), request_pass.CHANGED_WORDS), (copy_of([tom, priya]), request_pass.CHANGED_WORDS),
                      (copy_of([tom], cc=[priya]), request_pass.CHANGED_WORDS), (copy_of([tom], bcc=[priya]), request_pass.CHANGED_WORDS),
                      (copy_of([]), request_pass.CHANGED_WORDS), (None, request_pass.UNREAD_WORDS), (unread, request_pass.UNREAD_WORDS)):
        lp.open_for(front(lr, copy))
        assert not lp.sends() and lp.enter.text() == "Log" and lp.after.text().endswith(why)
    lp.open_for(front(lr, copy_of([tom])))  # changed between the window's read and Enter
    assert lp.sends()
    fake_outlook.held = copy_of([tom], bcc=[priya])
    lp.submit()
    settle()
    assert lp.calls == [("show", lr.subject)]


def test_the_hotkey_goes_by_people_as_they_are_now(w, fake_outlook, progress_window):
    from docrepo import people

    lr = opened_request(w, fake_outlook)
    lp = progress_window
    tom = Model(w.conn).people["P003"].email
    people.update_person(w.conn, "P003", email="tom.new@example.com")
    lp.open_for(front(lr, copy_of([tom])))
    assert not lp.sends()  # the address it was opened to isn't Tom's in People now
    lp.open_for(front(lr, copy_of(["tom.new@example.com"])))
    assert lp.sends()
    people.update_person(w.conn, "P003", email=None)
    lp.open_for(front(lr, copy_of([tom])))
    assert not lp.sends() and lp.after.text().endswith(request_pass.NO_ADDRESS_WORDS)


def test_a_request_opened_before_the_release_or_known_only_by_its_subject_is_logged_never_sent(w, fake_outlook, progress_window):
    from docrepo.db import set_state

    lr = opened_request(w, fake_outlook)
    lp = progress_window
    tom = Model(w.conn).people["P003"].email
    kept = request_pass.request_mails(w.conn)
    old = [{k: v for k, v in x.items() if k not in ("to", "cc")} for x in kept]
    by_subject = [{**x, "index": "", "entry_id": "", "store_id": ""} for x in kept]
    unlike = [*kept, {**kept[0], "to": ["P002"]}]  # two kept as this email that don't agree: which is it?
    broken = [{**kept[0], "to": "P003"}]
    for mails in (old, by_subject, unlike, broken):
        set_state(w.conn, request_pass.MAILS_KEY, json.dumps(mails))
        lp.open_for(front(lr, copy_of([tom])))
        assert lp.no_send and lp.request is None and not lp.sends() and lp.enter.text() == "Log"
        assert lp.after.text() == "A request DocRepo opened: logged here, it comes to the front for you to send."
    lp.line.setText("Asked again")
    lp.submit()
    settle()
    assert lp.calls == [("show", lr.subject)]


def test_the_hotkey_sends_nothing_with_settings_send_off(w, fake_outlook, progress_window):
    lr = opened_request(w, fake_outlook)
    lp = progress_window
    lp.ctx.settings.progress_sends = False
    try:
        lp.open_for(front(lr, copy_of([Model(w.conn).people["P003"].email])))
        assert not lp.sends()
    finally:
        lp.ctx.settings.progress_sends = True


def test_a_formatted_request_reaches_outlook_formatted(w, fake_outlook):
    ws = requests_asked(w)
    a1 = follow(w, "A1")
    words = json.loads((eu.EMAIL_GOOD.with_name("request-formatted.json")).read_text(encoding="utf-8"))["emails"][0]["words"]
    path = drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest, lambda e: e.update(words=words))
    then = path.stat().st_mtime
    path.write_text(path.read_text(encoding="utf-8").replace("email-1", "email-2"), encoding="utf-8")
    os.utime(path, (then, then))
    ws.cards_changed()
    win = email_ui.open_email(w.browse, w.meeting, ws, task=a1.task)
    settle()
    assert "**" not in win.words.toPlainText()
    w.ctx.log_request = lambda r: None
    win.open_button.click()
    settle()
    assert fake_outlook.calls[0]["html"] == mail_words.outlook_html(words)
    assert fake_outlook.calls[0]["words"] == mail_words.plain(words)
