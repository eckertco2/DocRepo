"""Release 5.325, Enter in Log progress sends the draft in front, offscreen (the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1583 and 1591 to 1593): each kind of draft, who it goes to edited
between the window showing it and Enter, unread, or nobody; the switch off, Outlook refusing, Enter twice, Log, then next…;
what's said, and the troubleshooting report's codes. Outlook is faked: nothing is opened or sent. Made-up people only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut, QTextDocumentFragment  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
import test_log_progress_ui as lpu  # noqa: E402
from test_log_progress_ui import MIKE, NOW, RIGGING  # noqa: E402

from docrepo import conversations, diagnose, outlook, recipients, request_pass  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import EmailItem, Recipient  # noqa: E402
from docrepo.ui import log_progress  # noqa: E402
from docrepo.ui.wheels import Wheels  # noqa: E402

qapp, window = lpu.qapp, lpu.window
GUID = bytes(range(16))
HOLD_SECONDS = log_progress.HOLD_SECONDS
TO_MIKE = ("Mike Ortiz", "to", "mike.ortiz@example.com")
TO_PRIYA = ("Priya Shah", "to", "priya.shah@example.com")
BCC_SAM = ("Sam Lee", "bcc", "sam.lee@example.com")
CC_SAM = ("Sam Lee", "cc", "sam.lee@example.com")


def copy_of(*rows, unread: int = 0, to: str | None = None) -> EmailItem:
    email = EmailItem(subject="Crane quote", sender="", sent="", to="; ".join(r[0] for r in rows if r[1] == "to") if to is None else to, body="")
    email.recipients = [Recipient(n, k, a, "smtp") for n, k, a in rows]
    email.recipients_unread = unread
    return email


class Item:
    """The draft as Outlook holds it: its subject and index, read again at Enter."""

    def __init__(self, subject: str, index: str = "", entry_id: str = "D1") -> None:
        self.Subject, self.ConversationIndex, self.EntryID = subject, index, entry_id
        self.Parent = types.SimpleNamespace(StoreID="S1")


@pytest.fixture
def out(window, monkeypatch):
    """What Outlook holds at Enter (``holds``: a copy, or None when it can't be read), and every step in order."""
    fake = types.SimpleNamespace(holds=copy_of(TO_MIKE), steps=window.outlook_calls)
    monkeypatch.setattr(outlook, "read_draft", lambda item, scratch: fake.steps.append(("read",)) or fake.holds)
    monkeypatch.setattr(outlook, "allow_outlook", lambda step: None)
    monkeypatch.setattr(log_progress, "HOLD_SECONDS", HOLD_SECONDS)  # the window fixture's 0 is for the other files
    window.now = [0.0]
    window.clock = lambda: window.now[0]
    diagnose.PROGRESS_TRIES.clear()
    yield fake
    diagnose.PROGRESS_TRIES.clear()


def open_on(window, copy, inline: bool = False, subject: str = "Crane quote", index: str = "", **kw) -> None:
    window.open_for(outlook.FrontDraft(Item(subject, index), inline, subject, index, "D1", "S1", copy), task=RIGGING, **kw)
    window.line.setText("Asked Mike for the quote")
    window.now[0] += 2  # long enough to have been seen


def shown(window) -> str:
    return QTextDocumentFragment.fromHtml(window.to_line.text()).toPlainText().replace("\u200b", "").replace("\u00a0", " ").replace("  ", " ")


def did(out) -> list[str]:
    return [s[0] for s in out.steps]


def logs(window) -> int:
    return window.ctx.conn.execute("SELECT count(*) FROM captures").fetchone()[0]


def docrepos(window, kind: str) -> tuple[str, dict]:
    """An email DocRepo opened, as each opener keeps it: (its index, what ``open_for`` takes besides)."""
    conn = window.ctx.conn
    index = conversations.new_index(NOW, GUID)
    if kind == "progress report on no task":  # nothing but its subject
        request_pass.remember_mail(conn, "", "", None, "", "", "", "Crane quote")
        return "", {}
    if kind == "opened before 5.325":  # an ask kept only as its T-mail
        conversations.record_t_mail(conn, RIGGING, "ask", "2026-10-08 14:00:00", index)
        return index, {}
    t = conversations.record_t_mail(conn, RIGGING, {"ask": "ask", "report": "report"}.get(kind, "new"), "2026-10-08 14:00:00", index)
    who = {"to": [MIKE], "cc": []} if kind == "request" else {}
    request_pass.remember_mail(conn, "T000012" if kind == "request" else "", RIGGING, t, index, "D1", "S1", "Crane quote", **who)
    return index, {}


KINDS = ["request", "meeting summary", "ask", "report", "agent action", "progress report on no task", "opened before 5.325"]


# ---- what Enter sends (1583) ----
@pytest.mark.parametrize("inline", [False, True])
def test_the_owners_draft_is_read_again_logged_then_sent(window, out, inline):
    open_on(window, copy_of(TO_MIKE), inline)
    assert shown(window) == "To Mike Ortiz" and window.enter.text() == "Send and log" and not window.docrepos
    before = logs(window)
    window.submit()
    assert did(out) == ["read", "send"] and logs(window) == before + 1
    assert window.said[-1][0].startswith("Sent, and logged on Rigging plan") and not window.said[-1][1]


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_docrepo_opens_is_sent_too(window, out, kind):
    index, kw = docrepos(window, kind)
    out.holds = copy_of(TO_PRIYA, CC_SAM)  # whoever it goes to, People or not, as the window shows
    open_on(window, copy_of(TO_PRIYA, CC_SAM), index=index, **kw)
    assert window.docrepos and window.sends() and shown(window) == "To Priya Shah\nCc Sam Lee"
    window.submit()
    assert did(out) == ["read", "send"] and window.said[-1][0].startswith("Sent, and logged")
    assert diagnose.PROGRESS_TRIES[-1].whose == "DocRepo's"


@pytest.mark.parametrize("kind", KINDS)
def test_one_docrepo_opened_is_never_sent_unread(window, out, kind):
    """Unread as it opened, or by Enter: logged, and it comes to the front."""
    index, kw = docrepos(window, kind)
    open_on(window, None, index=index, **kw)
    assert not window.sends() and window.enter.text() == "Log" and "couldn't read who it goes to" in shown(window)
    window.hide()
    open_on(window, copy_of(TO_MIKE), index=index, **kw)
    assert window.sends()
    out.holds = copy_of(TO_MIKE, unread=1)
    window.submit()
    assert did(out) == ["read", "show"]
    text, trouble = window.said[-1]
    assert trouble and "it couldn't read who it goes to" in text and "Sent" not in text


def test_a_new_t_mail_and_a_reply_all_are_the_owners_own(window, out):
    conn = window.ctx.conn
    for n, kind in enumerate(("new", "reply")):
        index = conversations.new_index(NOW, bytes([n + 1] * 16))
        conversations.record_t_mail(conn, RIGGING, kind, "2026-10-08 14:00:00", index)
        open_on(window, None, index=index)
        assert not window.docrepos and window.sends()


# ---- who it goes to is shown (1591) ----
def test_every_name_is_shown_wrapped_and_escaped(window, out):
    rows = [(f"Person Number {n}", "to", f"person{n}@example.com") for n in range(60)]
    open_on(window, copy_of(*rows, ("<b>Odd</b> & Co", "cc", "odd@example.com"), ("", "bcc", "x" * 90 + "@example.com")))
    text = shown(window)
    assert all(f"Person Number {n}" in text for n in range(60)) and "others" not in text
    assert "Cc <b>Odd</b> & Co" in text and "Bcc " + "x" * 90 + "@example.com" in text
    assert window.to_box.isVisibleTo(window) and window.to_line.wordWrap()
    QApplication.processEvents()
    assert window.to_box.verticalScrollBar().maximum() > 0 and window.to_box.horizontalScrollBar().maximum() == 0
    assert "To 60, Cc 1, Bcc 1: scroll to see everyone" in window.email_line.text()
    assert window.to_line.minimumSizeHint().width() <= window.to_box.viewport().width()


def test_a_short_list_needs_no_scrolling(window, out):
    open_on(window, copy_of(TO_MIKE, CC_SAM, BCC_SAM))
    QApplication.processEvents()
    assert window.to_box.verticalScrollBar().maximum() == 0 and window.to_box.height() >= window.to_line.heightForWidth(window.to_box.viewport().width())
    window.open_for(None, task=RIGGING)
    assert not window.to_box.isVisibleTo(window) and shown(window) == ""


# ---- what was shown is what's sent (1592) ----
@pytest.mark.parametrize("held", [
    copy_of(TO_PRIYA), copy_of(TO_MIKE, TO_PRIYA), copy_of(TO_MIKE, CC_SAM), copy_of(TO_MIKE, BCC_SAM),
    copy_of(("Mike Ortiz", "to", "mike.ortiz@example.net")), copy_of(("Mike Ortiz", "bcc", "mike.ortiz@example.com"))])
@pytest.mark.parametrize("own", [True, False])
def test_changed_since_it_was_shown_logs_and_sends_nothing(window, out, held, own):
    index = "" if own else docrepos(window, "request")[0]
    open_on(window, copy_of(TO_MIKE), index=index)
    before, first = logs(window), shown(window)
    out.holds = held
    window.submit()
    assert did(out) == ["read"] and logs(window) == before and window.said == [] and window.isVisible()
    assert window.problems["to"].text() == "Who it goes to has changed: check it and press Enter again."
    assert shown(window) != first and window.line.text() == "Asked Mike for the quote"
    window.now[0] += 2
    window.submit()  # Enter again: the owner has seen them
    assert did(out) == ["read", "read", "send"] and logs(window) == before + 1


def test_removed_from_cc_or_bcc_counts_as_changed_too(window, out):
    open_on(window, copy_of(TO_MIKE, CC_SAM, BCC_SAM))
    out.holds = copy_of(TO_MIKE, CC_SAM)
    window.submit()
    assert did(out) == ["read"] and shown(window) == "Since you looked: taken off Bcc Sam Lee\nTo Mike Ortiz\nCc Sam Lee"


def test_one_added_far_down_a_long_list_is_said_at_the_top(window, out):
    rows = [(f"Person Number {n}", "to", f"person{n}@example.com") for n in range(60)]
    open_on(window, copy_of(*rows))
    out.holds = copy_of(*rows, BCC_SAM)
    window.submit()
    assert did(out) == ["read"] and shown(window).startswith("Since you looked: added Bcc Sam Lee")
    assert window.to_box.verticalScrollBar().value() == 0


def test_waiting_on_follows_to_while_the_owner_hasnt_touched_it(window, out):
    m = Model(window.ctx.conn)
    priya = next(p for p in m.people.values() if p.id not in (MIKE, "P001") and p.email)
    open_on(window, copy_of(TO_MIKE))
    assert window.people == [MIKE]
    out.holds = copy_of((priya.name, "to", priya.email))
    window.submit()
    assert window.people == [priya.id]


@pytest.mark.parametrize("own", [True, False])
def test_nobody_in_to_cc_or_bcc_stops_it(window, out, own):
    index = "" if own else docrepos(window, "agent action")[0]
    open_on(window, copy_of(), index=index)
    assert "nobody yet" in shown(window) and "Nobody is in To, Cc or Bcc" in window.after.text()
    out.holds = copy_of()
    before = logs(window)
    window.submit()
    assert did(out) == ["read"] and logs(window) == before
    assert window.problems["to"].text() == recipients.NOBODY_WORDS and window.isVisible()


def test_the_owners_own_draft_unread_sends_as_before_and_says_so(window, out):
    open_on(window, None)
    assert window.sends() and "couldn't read who it goes to" in shown(window) and "couldn't read who it goes to" in window.after.text()
    out.holds = None
    window.submit()
    assert did(out) == ["read", "send"]


def test_the_owners_own_draft_partly_read_says_how_many_werent(window, out):
    open_on(window, copy_of(TO_MIKE, unread=2))
    assert "Mike Ortiz" in shown(window) and "2 more DocRepo couldn't read" in shown(window)
    out.holds = copy_of(TO_MIKE, unread=2)
    window.submit()
    assert did(out) == ["read", "send"]


def test_read_as_it_opened_and_not_at_enter_stops_once(window, out):
    """What was shown can't be checked any more: said, and the next Enter sends the owner's own draft."""
    open_on(window, copy_of(TO_MIKE))
    out.holds = None
    window.submit()
    assert did(out) == ["read"] and window.problems["to"].text() == recipients.UNREAD_NOW_WORDS
    window.now[0] += 2
    window.submit()
    assert did(out) == ["read", "read", "send"]


def test_read_only_at_enter_is_shown_first(window, out):
    open_on(window, None)
    out.holds = copy_of(TO_MIKE, BCC_SAM)
    window.submit()
    assert did(out) == ["read"] and shown(window) == "To Mike Ortiz\nBcc Sam Lee"
    assert window.problems["to"].text() == recipients.READ_NOW_WORDS


# ---- Enter twice, held down, and Log, then next… ----
def press(window, repeat: bool = False) -> None:
    window.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r", repeat))


def test_a_second_press_at_once_never_agrees_to_names_just_drawn(window, out):
    open_on(window, copy_of(TO_MIKE))
    out.holds = copy_of(TO_MIKE, BCC_SAM)
    press(window)
    assert did(out) == ["read"]
    for _ in range(6):  # pressed over and over
        window.now[0] += 0.5
        press(window)
    assert "send" not in did(out)
    window.now[0] += 1
    press(window)
    assert did(out)[-1] == "send" and did(out).count("send") == 1


def test_enter_twice_sends_and_logs_once(window, out):
    open_on(window, copy_of(TO_MIKE))
    before = logs(window)
    window.submit()
    window.submit()
    window.now[0] += 5
    window.submit()
    assert did(out) == ["read", "send"] and logs(window) == before + 1 and len(window.said) == 1


def test_a_press_while_outlook_is_asked_does_nothing(window, out, monkeypatch):
    open_on(window, copy_of(TO_MIKE))
    monkeypatch.setattr(outlook, "read_draft", lambda item, scratch: window.submit() or out.steps.append(("read",)) or out.holds)
    window.submit()
    assert did(out) == ["read", "send"]


def test_log_then_next_stops_the_same_way_then_sends_and_opens_the_next_step(window, out):
    open_on(window, copy_of(TO_MIKE))
    out.holds = copy_of(TO_PRIYA)
    window.log_then_next()
    assert did(out) == ["read"] and not window.next_step
    window.now[0] += 2
    window.log_then_next()
    assert did(out) == ["read", "read", "send"] and window.next_step and not window.to_box.isVisibleTo(window)
    window.line.setText("Book the crane")
    window.submit()  # the next step is made: nothing of Outlook's
    assert did(out) == ["read", "read", "send"]


def test_a_save_that_fails_sends_nothing_and_the_next_enter_reads_again(window, out, monkeypatch):
    from docrepo import progress

    index, _ = docrepos(window, "ask")
    open_on(window, copy_of(TO_MIKE), index=index)
    window.line.setText("")
    window.submit()
    assert did(out) == ["read"] and "Say in a line" in window.problems["content"].text()
    window.line.setText("Asked Mike for the quote")
    out.holds, real = None, progress.log_progress

    def busy(*args, **kw):
        raise progress.sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(progress, "log_progress", busy)
    window.submit()
    assert did(out) == ["read", "read"] and window.enter.text() == "Log"  # unread now: the button says so
    monkeypatch.setattr(progress, "log_progress", real)
    window.submit()
    assert did(out) == ["read", "read", "show"]


# ---- what Enter did is said, and kept in codes (1593) ----
def test_the_switch_off_logs_and_says_why(window, out):
    window.ctx.settings.progress_sends = False
    try:
        open_on(window, copy_of(TO_MIKE))
        assert window.enter.text() == "Log" and shown(window) == "To Mike Ortiz"
        window.submit()
    finally:
        window.ctx.settings.progress_sends = True
    assert did(out) == ["show"]
    assert window.said[-1][0].endswith("DocRepo didn't send it: Log progress sends is off in Settings. Press Send in Outlook.")
    assert diagnose.PROGRESS_TRIES[-1].came[-1].endswith("logged only: sending is off")


def test_outlook_refusing_says_its_reason_and_the_report_only_its_code(window, out, monkeypatch):
    class ComError(Exception):
        hresult = -2147467260  # 0x80004004

    def refuse(draft):
        try:
            raise ComError(-2147467260, "Mike Ortiz said no")
        except ComError as e:
            raise outlook.OutlookError("Outlook didn't send it (Mike Ortiz said no).", "sending", "Mike Ortiz said no") from e

    monkeypatch.setattr(outlook, "send_draft", refuse)
    open_on(window, copy_of(TO_MIKE))
    window.submit()
    text, trouble = window.said[-1]
    assert trouble and did(out) == ["read", "show"] and text.endswith("Outlook didn't send it (Mike Ortiz said no): press Send in Outlook.")
    lines = "\n".join(diagnose.progress_lines(True))
    assert "refused at sending, 0x80004004" in lines
    for words in ("Mike", "Crane", "example.com", "Rigging", "Asked"):
        assert words not in lines


def test_the_report_tells_each_attempt_apart(window, out):
    open_on(window, copy_of(TO_MIKE), inline=True)
    out.holds = copy_of(TO_MIKE, BCC_SAM)
    window.submit()
    window.now[0] += 2
    window.submit()
    t = diagnose.PROGRESS_TRIES[-1]
    assert (t.draft, t.whose, t.recipients) == ("reading pane", "yours", "read")
    assert [c.split(" ", 1)[1] for c in t.came] == ["stopped: who it goes to changed", "logged and sent"]
    assert "None since DocRepo started" not in "\n".join(diagnose.progress_lines(True))
    assert "command line" in diagnose.progress_lines(False)[-1]


@pytest.mark.parametrize("found, words, code", [
    ("nothing", "DocRepo saw no draft in front in Outlook, so nothing was sent.", "none in front"),
    ("closed", "Outlook wasn't open, so nothing was sent.", "Outlook not open"),
    ("refused", "so nothing was sent.", "not seen: ")])
def test_the_hotkey_with_no_draft_seen_says_nothing_was_sent(window, out, monkeypatch, found, words, code):
    def front_draft(scratch):
        if found == "refused":
            raise outlook.OutlookError("Outlook is busy")
        return None

    monkeypatch.setattr(outlook, "front_draft", front_draft)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: found != "closed")
    monkeypatch.setattr(outlook, "front_invite", lambda: None)  # nor a meeting (release 5.345)
    wheels = types.SimpleNamespace(ctx=window.ctx, _log_progress=window, snapshot=None, app=window.app, _screen_for=lambda hwnd: None)
    Wheels.log_progress(wheels, RIGGING)
    window.line.setText("Asked Mike for the quote")
    window.submit()
    assert "Logged on Rigging plan" in window.said[-1][0] and window.said[-1][0].endswith(words)
    assert diagnose.PROGRESS_TRIES[-1].draft.startswith(code) and "send" not in did(out)


# ---- the sent copy is known by the email as it was at Enter (1593) ----
def test_a_subject_typed_since_the_window_opened_is_the_one_kept(window, out):
    from docrepo import sent_watch

    open_on(window, copy_of(TO_MIKE), subject="")
    window.draft.item.Subject = "Crane quote, Friday"
    window.submit()
    [t] = [t for t in Model(window.ctx.conn).t_mails if t.kind == "progress" and t.capture is None]
    kept = sent_watch.drafts(window.ctx.conn)[t.id]
    assert kept.subject == "Crane quote, Friday" and kept.how == sent_watch.BY_DOCREPO


# ---- after a separate review: an Enter carried over, held down, names alike, and the item itself ----
def ctrl_enter(window, repeat: bool = False) -> None:
    """Ctrl+Enter as Qt gives it to the window's shortcut."""
    [s] = [s for s in window.findChildren(QShortcut) if s.key() == QKeySequence("Ctrl+Return")]
    if not repeat or s.autoRepeat():
        s.activated.emit()


def test_an_enter_meant_for_the_window_before_never_sends(window, out):
    """The meeting email window's Ctrl+Enter opens this one: pressed twice, or held, the second came here."""
    window.open_for(outlook.FrontDraft(Item("Crane quote"), False, "Crane quote", "", "D1", "S1", copy_of(TO_MIKE)), task=RIGGING)
    window.line.setText("Asked Mike for the quote")
    before = logs(window)
    for go in (lambda: ctrl_enter(window), lambda: press(window), window.enter.click):
        go()
        window.now[0] += 0.1
    assert did(out) == [] and logs(window) == before and window.isVisible()
    window.now[0] += 1
    ctrl_enter(window)
    assert did(out) == ["read", "send"]


def test_a_key_held_down_never_sends_however_late_it_repeats(window, out):
    """The first repeat comes after Windows' delay, up to a second, longer than the hold."""
    open_on(window, copy_of(TO_MIKE))
    for _ in range(20):
        press(window, repeat=True)
        ctrl_enter(window, repeat=True)
        QApplication.sendEvent(window.who, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r", True))
        window.now[0] += 1
    assert did(out) == [] and window.isVisible()
    QApplication.sendEvent(window.cancel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r", True))
    assert window.isVisible()
    assert [s.autoRepeat() for s in window.findChildren(QShortcut)
            if s.key() in (QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter"))] == [False, False]


def test_partly_read_then_not_at_all_stops_once(window, out):
    open_on(window, copy_of(TO_MIKE, unread=1))
    out.holds = None
    before = logs(window)
    window.submit()
    assert did(out) == ["read"] and logs(window) == before and window.problems["to"].text() == recipients.UNREAD_NOW_WORDS
    window.now[0] += 2
    window.submit()
    assert did(out) == ["read", "read", "send"]


def test_names_with_commas_are_told_apart(window, out):
    open_on(window, copy_of(("Becker, Tom", "to", "tom@example.com"), ("Shah, Priya", "to", "priya@example.com")))
    assert shown(window) == "To Becker, Tom; Shah, Priya"


def test_one_with_no_address_is_said_and_docrepos_own_isnt_sent(window, out):
    group = ("Site leads", "to", "")
    open_on(window, copy_of(TO_MIKE, group))
    out.holds = copy_of(TO_MIKE, group)
    assert shown(window) == "To Mike Ortiz; Site leads (no address)" and window.sends()  # the owner's own
    window.hide()
    index = docrepos(window, "agent action")[0]
    open_on(window, copy_of(TO_MIKE, group), index=index)
    assert not window.sends() and "couldn't read an address for everyone" in window.after.text()
    window.submit()
    text, trouble = window.said[-1]
    assert did(out) == ["show"] and trouble and "DocRepo didn't send it: it couldn't read an address for everyone it goes to." in text


def test_what_was_shown_goes_with_the_draft_and_a_late_change_is_said(window, out, monkeypatch):
    """The item about to be sent is compared once more in ``outlook.send_draft``: by then it's logged, and the notice says
    logged, not sent, and why; the send it was heard making is dropped."""
    refused: list[str] = []
    window.ctx.t_mail_refused = refused.append

    def stop(draft):
        assert draft.shown.same(recipients.of(copy_of(TO_MIKE))) and draft.scratch is not None
        raise outlook.NotChecked("DocRepo didn't send it: who it goes to wasn't what the window showed just before sending.",
                                 "checking who it goes to", "changed")

    monkeypatch.setattr(outlook, "send_draft", stop)
    open_on(window, copy_of(TO_MIKE), inline=True)
    before = logs(window)
    window.submit()
    text, trouble = window.said[-1]
    assert did(out) == ["read", "show"] and logs(window) == before + 1 and trouble and refused == ["D1"]
    assert text.startswith("Logged on Rigging plan") and "Outlook didn't" not in text
    assert text.endswith("DocRepo didn't send it: who it goes to wasn't what the window showed just before sending. Check it and press Send in Outlook.")
    assert diagnose.PROGRESS_TRIES[-1].came[-1].endswith("logged, stopped at checking who it goes to: changed")


def test_back_from_dates_and_reminder_enter_waits_as_when_the_window_opened(window, out):
    """A second Enter meant for Edit task's window doesn't send the draft (release 5.334, found in its review)."""
    open_on(window, copy_of(TO_MIKE))
    window.app.edit_task_dates = lambda task: None
    window.open_dates()
    window.submit()
    assert "send" not in did(out) and window.isVisible()
    window.now[0] += HOLD_SECONDS + 0.1
    window.submit()
    assert "send" in did(out)
