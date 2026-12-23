"""Pack out's pass, the request window and Log progress on a request, offscreen (release 5.300; the design workspace's
``docs/mods/meeting-emails-plan.md``, RQ4 to RQ11 and PO1 to PO6): step 7's ask listing the follow-ups, nothing ticked
(release 5.310, decision 1493); the pass's card moving through a request's states, each scrolled into view, with no People field focused;
the request window's task line, files, line, state and sources; Open in Outlook attaching the files ticked, keeping a
T-mail of kind ``new`` on the follow-up task and opening Log progress on it; Enter there sending it only as RQ8 (a) says;
and Draft the request… on New T-mail's arrow. Outlook is faked: nothing is opened or sent. Made-up words only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
import types  # noqa: E402
from dataclasses import replace  # noqa: E402
from datetime import timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
import test_meeting_email_ui as eu  # noqa: E402
import test_meeting_guide_ui as gu  # noqa: E402
from test_meeting_guide_ui import NOW, button, kind, opened, settle, texts  # noqa: E402

from docrepo import conversations, mail_words, meeting_email, outlook, request_pass  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import Recipient  # noqa: E402
from docrepo.ui import meeting_guide, t_mails  # noqa: E402
from docrepo.ui import meeting_email as email_ui  # noqa: E402
from docrepo.ui import request_pass as request_ui  # noqa: E402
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


def in_view(guide, b) -> bool:
    vp = guide.scroll.viewport()
    return b.mapTo(vp, QPoint(0, 0)).y() >= 0 and b.mapTo(vp, QPoint(0, b.height())).y() <= vp.height()


def requests_asked(w) -> meeting_guide.GuideWindow:
    """The guide on step 7, asked for the two follow-ups with an owner: A1's (Tom) and A9's (Priya)."""
    eu.kept_and_settled(w)
    guide = opened(w)
    guide.ask_form.tick_only([follow(w, "A1").task, follow(w, "A9").task])
    button(guide, "Ask").click()
    settle()
    return guide


# ---- the ask (PO1) ----
def test_ticking_one_follow_up_asks_for_that_request_and_no_summary(w):
    """Release 5.310 (decision 1493), the owner's fault: they ticked one follow-up and got the meeting's summary and every
    follow-up with an owner drafted too, since each started ticked."""
    eu.kept_and_settled(w)
    guide = opened(w)
    a1 = follow(w, "A1")
    guide.ask_form.ticks[a1.task].setChecked(True)
    button(guide, "Ask").click()
    settle()
    asked = meeting_email.load_ask(w.conn, w.meeting)
    assert asked.parts == [] and asked.ticked == [a1.task] and asked.rounds[0].tasks == [a1.task]
    text = (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).read_text(encoding="utf-8")
    assert "No summary email is asked for: write none, and draft none in the chat." in text and f"{a1.task}-email.json" in text
    assert follow(w, "A9").task not in text
    assert guide.said.text().startswith("Asked for 1 request:")
    assert guide.progress.current.title == "meeting-email drafts request 1 of 1"


def test_nothing_starts_ticked_and_ask_waits_until_something_is(w):
    """Release 5.310 (decision 1493): the follow-ups first, then the summary with its form folded away until it's ticked;
    Ask disabled, saying why, and Enter doing nothing, until something is."""
    eu.kept_and_settled(w)
    guide = opened(w)
    form = guide.ask_form
    hint = next(x for x in guide.findChildren(QLabel) if x.text() == request_ui.TICK_FIRST)
    assert form.tasks() == [] and not form.summary.isChecked() and form.form.isHidden()
    assert not button(guide, "Ask").isEnabled() and not hint.isHidden()
    first = next(iter(form.ticks.values()))
    assert first.mapTo(form, QPoint(0, 0)).y() < form.summary.mapTo(form, QPoint(0, 0)).y()
    assert guide.focusWidget() is first.box  # Space ticks it
    QTest.keyClick(guide, Qt.Key.Key_Return)
    assert meeting_email.load_ask(w.conn, w.meeting) is None
    QTest.keyClick(first.box, Qt.Key.Key_Space)
    assert first.isChecked() and button(guide, "Ask").isEnabled() and hint.isHidden()
    first.setChecked(False)
    form.summary.setChecked(True)
    settle()
    assert button(guide, "Ask").isEnabled() and not form.form.isHidden() and form.parts()[0].to == ["P002", "P003", "P005"]
    form.summary.setChecked(False)
    assert not button(guide, "Ask").isEnabled() and not hint.isHidden() and form.form.isHidden()


def test_with_no_follow_ups_the_form_is_the_summarys_and_on(w, monkeypatch):
    eu.kept_and_settled(w)
    monkeypatch.setattr(request_pass, "follow_ups", lambda model, data, me: [])
    guide = opened(w)
    form = guide.ask_form
    assert form.ticks == {} and form.summary.isHidden() and not form.form.isHidden() and form.parts()
    assert button(guide, "Ask").isEnabled() and guide.default_button.text() == "Ask"


def test_asking_again_starts_as_asked_before_but_for_whats_done(w):
    """Release 5.310 (decision 1493): what was asked is ticked again; a request already opened or set aside isn't, as
    it'd be drafted a second time."""
    guide = requests_asked(w)
    a1, a9 = follow(w, "A1"), follow(w, "A9")
    guide.change_ask()
    settle()
    assert guide.ask_form.tasks() == [a1.task, a9.task] and not guide.ask_form.summary.isChecked()
    assert button(guide, "Ask").isEnabled()
    guide.draw()  # drawn again: as it held
    assert guide.ask_form.tasks() == [a1.task, a9.task]
    guide.cancel_ask()
    asked = meeting_email.load_ask(w.conn, w.meeting)
    request_pass.set_aside(w.conn, w.meeting, a1.task, asked.rounds[0].digest, "", NOW)
    guide.reread()
    guide.change_ask()
    settle()
    assert guide.ask_form.tasks() == [a9.task]


def test_taking_the_summary_off_what_was_asked_stops_waiting_for_it(w):
    """Release 5.310 (decision 1493): the summary asked, then taken off with Change what's asked… and one follow-up ticked:
    the pass is on that request alone, not on a summary nobody will write."""
    eu.kept_and_settled(w)
    guide = opened(w)
    guide.ask_form.summary.setChecked(True)
    button(guide, "Ask").click()
    settle()
    button(guide, "Change what's asked…").click()
    settle()
    assert guide.ask_form.summary.isChecked() and guide.ask_form.tasks() == []
    guide.ask_form.summary.setChecked(False)
    guide.ask_form.tick_only([follow(w, "A1").task])
    guide.draw()  # a redraw in between forgets nothing
    button(guide, "Ask").click()
    settle()
    asked = meeting_email.load_ask(w.conn, w.meeting)
    assert asked.parts == [] and asked.ticked == [follow(w, "A1").task]
    assert guide.progress.current.title == "meeting-email drafts request 1 of 1"


def test_the_ask_lists_the_follow_ups_with_yours_and_the_ones_with_no_owner_said(w):
    eu.kept_and_settled(w)
    w.ctx.settings.me = "P003"  # Tom: A1 is yours to do
    guide = opened(w)
    form = guide.ask_form
    assert kind(guide) == mg.PACK_OUT and mg.ASK_LEAD_REQUESTS in texts(guide)
    assert len(form.ticks) == 9
    a1, a9 = follow(w, "A1"), follow(w, "A9")
    assert "yours to do" in form.ticks[a1.task].text() and "no owner" in next(
        b.text() for t, b in form.ticks.items() if t not in (a1.task, a9.task))
    # Never a People field on draw.
    assert guide.default_button.text() == "Ask" and guide.focusWidget() is not form.to.edit and not form.to.list.isVisible()
    assert form.note.isHidden()
    form.tick_only(list(form.ticks)[:7])
    settle()
    assert not form.note.isHidden() and request_pass.MAX_ROUND == 6  # six a run, the rest after
    w.ctx.settings.me = "P001"


# ---- the pass (PO3, RQ10) ----
def test_the_pass_moves_through_a_request_each_state_in_view_and_open_in_outlook_opens_log_progress(w, fake_outlook):
    guide = requests_asked(w)
    a1 = follow(w, "A1")
    asked = meeting_email.load_ask(w.conn, w.meeting)
    assert asked.parts == [] and asked.rounds[0].tasks == [a1.task, follow(w, "A9").task]
    assert guide.progress.current.title == "meeting-email drafts request 1 of 2"
    assert "0 of 2 sent" in texts(guide) and guide.command_label.text() == f"/meeting-email {w.meeting}"
    assert f"Waiting for {a1.task}-email.json in Copilot's folder…" in texts(guide)
    assert in_view(guide, button(guide, "Copy"))
    drop_request(w, a1.task, asked.rounds[0].digest)
    guide.tick()
    guide.tick()
    settle()
    assert guide.progress.current.title == "Request 1 of 2 is ready"  # the same step's next state: its card in view
    read = button(guide, "Read the request")
    assert guide.default_button is read and in_view(guide, read)
    read.click()
    settle()
    win = email_ui.email_of(w.browse)
    assert win is not None and win.isVisible() and win.task == a1.task
    assert win.title.text().startswith(f"Request · {a1.task} ") and "Tom Becker" in win.title.text()
    shown = texts(win)
    assert "Attach" in shown and "Log progress" in shown and "Sources, never sent" in shown
    assert "· T010\n· T011\n· The record's follow-ups" in shown
    assert win.line.text().startswith("Asked Tom for the pump's work order history")
    assert win.state.currentData() == request_pass.ASKS
    assert win.focusWidget() is not win.to.edit  # never a People field
    got: list[request_pass.LogRequest] = []
    w.ctx.log_request = got.append
    win.line.setText("Asked Tom for the pump's history")
    win.open_button.click()
    settle()
    [call] = fake_outlook.calls
    assert call["what"] == request_pass.WHAT and call["to"] == [Model(w.conn).people["P003"].email] and call["attach"] == []
    assert not win.isVisible()
    m = Model(w.conn)
    t = m.t_mails[-1]
    assert (t.task, t.kind) == (a1.task, "new")
    [lr] = got
    assert (lr.task, lr.line, lr.state, lr.t_mail, lr.to) == (a1.task, "Asked Tom for the pump's history", "Waiting", t.id, ["P003"])
    assert lr.to_line.startswith("Tom Becker <") and isinstance(lr.draft.item, Item)
    assert guide.progress.current.title == "Request 1 of 2: log it"
    log = button(guide, "Log progress…")
    assert guide.default_button is log and in_view(guide, log)
    assert any(x.startswith(f"Opened the request on {a1.task} in Outlook.") for x in texts(guide))
    assert w.browse.last_request is lr
    # Log progress… on the card finds the request again (after an Esc there): the same LogRequest.
    again: list = []
    w.ctx.log_request = again.append
    log.click()
    assert again == [lr]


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
    guide = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest)
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
    settle()
    got: list = []
    w.ctx.log_request = got.append
    win.open_button.click()
    settle()
    return got[0]


def test_enter_sends_the_request_the_pass_opened_and_it_counts_as_logged(w, fake_outlook, progress_window):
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
    assert next(t for t in m.t_mails if t.id == lr.t_mail).kind == "progress"  # taken over: the pass reads it as logged
    ps = request_pass.read(w.conn, w.root, w.settings, m, w.meeting)
    assert ps.requests[0].state == request_pass.LOGGED and ps.head() == "1 of 2 sent"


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
        r = request_pass.read(w.conn, w.root, w.settings, Model(w.conn), w.meeting).requests[0]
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
    again = meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], NOW, [a1.task])  # Do again…
    drop_request(w, a1.task, again.rounds[0].digest)
    guide = meeting_guide.guide_of(w.browse)
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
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
    guide = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest,
                 lambda e: e.update(attach=["D000902", "D999999"]))
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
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
    guide = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest)
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
    settle()
    assert win.ticks == {} and email_ui.NO_FILES in texts(win)
    win.close()


def test_the_summary_then_a_request_in_the_same_window_shows_only_the_requests_rows(w):
    """The pictures of 5.300: the summary's rows hidden as they go, never painting under the request's."""
    eu.kept_and_settled(w)
    guide = opened(w)
    guide.ask_form.summary.setChecked(True)
    guide.ask_form.tick_only([follow(w, "A1").task])
    button(guide, "Ask").click()  # the summary and one request
    settle()
    asked = meeting_email.load_ask(w.conn, w.meeting)
    eu.draft(w, asked.digest)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, asked.rounds[0].digest)
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    assert win.task is None and win.words is not None
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
    settle()
    assert win.task == a1.task
    assert [x for x in win.findChildren(email_ui.WordsView) if x.isVisibleTo(win)] == [win.words]
    shown = [x.text() for x in win.findChildren(QLabel) if x.isVisibleTo(win)]
    assert not any(x.startswith("Edits are kept while this draft is the same") for x in shown)  # the summary's foot
    assert [shown.count(x) for x in ("To", "Cc", "Subject", "Attach")] == [1, 1, 1, 1]
    win.close()


def test_the_ask_fits_the_guide_with_nine_follow_ups_and_long_titles(w):
    """The pictures of 5.300: each follow-up's words wrap beside its tick, so long titles never widen the card past the
    guide. Offscreen fonts are wider than Windows', so 5.297's step rows and 5.299's form need more than the guide's 480 px
    here: the guide is widened past them, and the titles, each wider than that on one line, must still wrap inside it."""
    eu.kept_and_settled(w)
    long = "Ask the vendor about the seal kit's elastomer grade, the flush line's spares and the gland packing on order " * 3
    with w.conn:
        for f in request_pass.follow_ups_of(w.conn, w.root, w.model(), w.meeting, None):
            w.conn.execute("UPDATE tasks SET title = ? WHERE id = ?", (f"{f.task} {long}", f.task))
    guide = opened(w)
    form = guide.ask_form
    settle()
    assert len(form.ticks) == 9
    for tick in form.ticks.values():  # however long its words, a tick asks for a small part of the guide's width
        assert tick.minimumSizeHint().width() <= meeting_guide.WIDTH // 2
    assert form.minimumSizeHint().width() <= form.form.minimumSizeHint().width()  # the follow-ups add no width
    guide.setFixedWidth(1300)
    settle()
    vp = guide.scroll.viewport()
    assert guide.scroll.widget().width() <= vp.width() and guide.scroll.horizontalScrollBar().maximum() == 0
    for tick in form.ticks.values():
        assert tick.mapTo(vp, QPoint(tick.width(), 0)).x() <= vp.width()
        lines = tick.label.height() // tick.label.fontMetrics().lineSpacing()
        assert lines >= 2 and tick.label.height() <= tick.label.heightForWidth(tick.label.width()) + 2  # wrapped, no more
    a9 = form.ticks[follow(w, "A9").task]
    assert not a9.isChecked()
    a9.label.mousePressEvent(None)  # its words toggle it
    assert a9.isChecked()


@pytest.mark.parametrize("change", [
    lambda e: e["progress"].update(state=["Waiting on a reply"]),
    lambda e: e["progress"].update(line={"x": 1}),
    lambda e: e.update(attach={"D000005": True}),
])
def test_a_request_with_odd_field_types_is_drawn_as_one_that_cant_be_used(w, change):
    """After a separate review of 5.300: whatever type meeting-email wrote, a stop code, and the guide still drawn."""
    guide = requests_asked(w)
    a1 = follow(w, "A1")
    drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest, change)
    guide.reread()
    settle()
    assert guide.progress.current.title == "Request 1 of 2 can't be used"
    assert meeting_email.BAD_FIELD in texts(guide) and button(guide, "Details…")
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
    settle()
    assert win.isVisible() and not win.open_button.isEnabled()
    win.close()


# ---- Draft the request… (RQ11) ----
def test_draft_the_request_on_new_t_mails_arrow_opens_the_ask_with_only_that_task(w):
    eu.kept_and_settled(w)
    a9 = follow(w, "A9")
    menu = t_mails.latest_menu(w.browse, a9.task, None)
    menu.aboutToShow.emit()
    [action] = [a for a in menu.actions() if a.text() == "Draft the request…"]
    action.trigger()
    settle()
    guide = meeting_guide.guide_of(w.browse)
    assert guide is not None and guide.isVisible() and guide.asking
    form = guide.ask_form
    assert form.tasks() == [a9.task] and not form.summary.isChecked()
    guide.default_button.click()  # Ask
    settle()
    asked = meeting_email.load_ask(w.conn, w.meeting)
    assert asked.parts == [] and asked.rounds[-1].tasks == [a9.task]
    drop_request(w, a9.task, asked.rounds[-1].digest, lambda e: e.update(to=["P002"]))
    menu = t_mails.latest_menu(w.browse, a9.task, None)
    menu.aboutToShow.emit()
    assert any(a.text() == "Read the request draft" for a in menu.actions())
    other = t_mails.latest_menu(w.browse, w.meeting, None)  # the meeting itself isn't a follow-up
    assert not any(a.text() == "Draft the request…" for a in other.actions())


def test_draft_the_next_and_leave_the_rest_show_on_the_last_request_asked(w):
    eu.kept_and_settled(w)
    guide = opened(w)
    form = guide.ask_form
    form.summary.setChecked(False)
    form.tick_only(list(form.ticks)[:8])
    button(guide, "Ask").click()
    settle()
    asked = meeting_email.load_ask(w.conn, w.meeting)
    for t in asked.rounds[0].tasks[:5]:
        request_pass.set_aside(w.conn, w.meeting, t, asked.rounds[0].digest, "", NOW)
    guide.reread()
    settle()
    assert guide.progress.current.title == "meeting-email drafts request 6 of 8"
    assert button(guide, "Draft the next 2") and button(guide, "Leave the rest")
    button(guide, "Leave the rest").click()
    settle()
    assert meeting_email.load_ask(w.conn, w.meeting).left
    request_pass.set_aside(w.conn, w.meeting, asked.rounds[0].tasks[5], asked.rounds[0].digest, "", NOW)
    guide.reread()
    settle()
    assert guide.progress.finished and any("6 set aside" in x for x in texts(guide))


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
    guide = requests_asked(w)
    a1 = follow(w, "A1")
    words = json.loads((eu.EMAIL_GOOD.with_name("request-formatted.json")).read_text(encoding="utf-8"))["emails"][0]["words"]
    path = drop_request(w, a1.task, meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest, lambda e: e.update(words=words))
    then = path.stat().st_mtime
    path.write_text(path.read_text(encoding="utf-8").replace("email-1", "email-2"), encoding="utf-8")
    os.utime(path, (then, then))
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide, task=a1.task)
    settle()
    assert "**" not in win.words.toPlainText()
    w.ctx.log_request = lambda r: None
    win.open_button.click()
    settle()
    assert fake_outlook.calls[0]["html"] == mail_words.outlook_html(words)
    assert fake_outlook.calls[0]["words"] == mail_words.plain(words)
