"""Release 5.139, the Log progress window, offscreen (the design workspace's ``docs/mods/email-progress-plan.md``, decisions
580 to 598): opening on a draft (a reply its conversation names, a new email, an inline reply) or on none, the fields,
Enter keeping it all and then sending (590 A; an inline reply too since release 5.198, decision 878), a refused send or
a reply that won't pop out coming back to the front, Esc keeping nothing, and the status card's Got it. A fake Outlook
draft stands in for Outlook. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import conversations, outlook, sent_watch, waits  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import EmailItem  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui import log_progress  # noqa: E402
from docrepo.ui.log_progress import LogProgress  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)  # a Thursday
RIGGING, MIKE = "T000012", "P004"
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
SEND_DRAFT = outlook.send_draft  # the real one, before a test's fake stands in for it (release 5.237)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, sample_root, monkeypatch):
    conn, root, fs = sample_root
    settings = Settings(me="P001")
    settings.save(fs, root)
    ctx = AppContext(conn, root, fs, settings, now=lambda: NOW)
    said: list[tuple[str, bool]] = []
    app = types.SimpleNamespace(ctx=ctx, progress_logged=lambda done, text, trouble: said.append((text, trouble)))
    w = LogProgress(app)
    w.said = said
    w.outlook_calls = []
    monkeypatch.setattr(outlook, "send_draft", lambda draft: w.outlook_calls.append(("send", draft.subject)), raising=False)
    monkeypatch.setattr(log_progress, "HOLD_SECONDS", 0)  # Enter at once, with nobody at the keys (release 5.325)
    monkeypatch.setattr(outlook, "read_draft", lambda item, scratch: getattr(item, "copy", None))  # as Outlook holds it at Enter
    monkeypatch.setattr(outlook, "show_draft", lambda draft: w.outlook_calls.append(("show", draft.subject)) or True, raising=False)
    yield w
    QApplication.processEvents()
    w.picker.hide()
    w.hide()
    w.deleteLater()
    QApplication.processEvents()


def draft(subject: str = "RE: Crane quote", index: str = "", inline: bool = False, to: str = "Mike Ortiz <mike.ortiz@example.com>"):
    copy = EmailItem(subject=subject, sender="", sent="", to=to, body="", conversation_index=index)
    return types.SimpleNamespace(item=types.SimpleNamespace(copy=copy), inline=inline, subject=subject, index=index, entry_id="D1", store_id="S1", copy=copy)


def test_a_reply_in_a_known_conversation_fills_the_task_and_mike(window):
    conn = window.ctx.conn
    index = conversations.new_index(NOW, GUID)
    conversations.record_t_mail(conn, RIGGING, "new", "2026-10-07 09:00:00", index)  # the conversation is Rigging plan's
    window.open_for(draft(index=index + "8000000001"))
    assert window.task == RIGGING and window.task_how == "from conversation"
    assert window.people == [MIKE] and window.choice == "3d" and window.enter.text() == "Send and log"
    assert window.today_note.text() == "On Today Tue 13 Oct if Mike hasn't replied: the follow-up."  # Back on Today (5.166)
    assert window.isVisible() and not window.picker.isVisible()


def test_enter_keeps_it_all_then_sends(window):
    conn = window.ctx.conn
    window.open_for(draft(subject="Crane quote"), task=RIGGING)
    window.line.setText("Asked Mike for the crane vendor's quote")
    window.submit()
    m = Model(conn)
    w = waits.current(m, RIGGING)
    assert w is not None and w.on == (MIKE,) and m.task(RIGGING).current_status == "Asked Mike for the crane vendor's quote"
    assert next(x for x in m.t_mails if x.id == w.t_mail).kind == "progress"
    assert window.outlook_calls == [("send", "Crane quote")] and not window.isVisible()
    assert window.said == [("Sent, and logged on Rigging plan: waiting on Mike, follow up Tue 13 Oct.", False)]


def test_an_inline_reply_is_logged_then_sent(window):
    """Release 5.198, decision 878: a reply in the reading pane is sent too, popped out first (``outlook.send_draft``)."""
    window.open_for(draft(inline=True), task=RIGGING)
    assert window.enter.text() == "Send and log" and "pops out of the reading pane" in window.after.text()
    assert "A reply in the reading pane" in window.email_line.text()
    window.line.setText("Replied to Mike in the reading pane")
    window.submit()
    assert window.outlook_calls == [("send", "RE: Crane quote")]
    assert window.said[-1][0].startswith("Sent, and logged on Rigging plan")


def test_an_inline_reply_that_wont_pop_out_comes_back_to_send(window, monkeypatch):
    def refuse(draft):
        raise outlook.OutlookError("Outlook didn't pop the reply out of the reading pane in time.")

    monkeypatch.setattr(outlook, "send_draft", refuse, raising=False)
    window.open_for(draft(inline=True), task=RIGGING)
    window.line.setText("Replied to Mike in the reading pane")
    window.submit()
    assert window.outlook_calls == [("show", "RE: Crane quote")] and window.said[-1][1]
    assert window.said[-1][0].endswith("press Send in Outlook.")


def test_outlook_is_let_come_forward_while_the_window_is_still_in_front(window, monkeypatch):
    """Release 5.198, decision 875: the grant comes before the window hides, while DocRepo still holds the foreground."""
    granted: list[bool] = []
    monkeypatch.setattr(outlook, "allow_outlook", lambda step: granted.append(window.isVisible()))
    window.open_for(draft(), task=RIGGING)
    window.line.setText("Asked Mike for the crane vendor's quote")
    window.submit()
    assert granted == [True] and not window.isVisible() and window.outlook_calls == [("send", "RE: Crane quote")]
    window.open_for(None, task=RIGGING)  # no email: nothing of Outlook's to let forward
    window.line.setText("Called the crane vendor")
    window.submit()
    assert granted == [True]


def test_with_progress_sends_off_an_inline_reply_only_logs(window):
    window.ctx.settings.progress_sends = False
    window.open_for(draft(inline=True), task=RIGGING)
    assert window.enter.text() == "Log" and window.after.text() == (
        "Log progress sends is off in Settings: logged here, the email comes to the front. Press Send there.")


def test_a_refused_send_comes_back_to_the_front(window, monkeypatch):
    def refuse(draft):
        raise outlook.OutlookError("operation aborted")

    monkeypatch.setattr(outlook, "send_draft", refuse, raising=False)
    window.open_for(draft(), task=RIGGING)
    window.line.setText("Asked Mike again")
    window.submit()
    assert window.outlook_calls == [("show", "RE: Crane quote")] and window.said[-1][1]
    assert waits.current(Model(window.ctx.conn), RIGGING) is not None  # the log is kept either way


def test_with_progress_sends_off_enter_only_logs(window):
    window.ctx.settings.progress_sends = False
    window.open_for(draft(), task=RIGGING)
    assert window.enter.text() == "Log"


def test_a_call_with_nobody_waited_on(window):
    window.open_for(None, task=RIGGING)
    assert "No email in front" in window.email_line.text() and window.people == [] and window.choice == "none"
    assert window.today_note.text() == "Not on Today: nothing brings it back by itself." and window.enter.text() == "Log"
    window.who.setText("Mike")
    window.add_person()
    assert window.people == [MIKE] and window.choice == "3d"
    window.drop_person(MIKE)
    assert window.choice == "none"
    window.line.setText("Called the crane vendor")
    window.submit()
    assert window.outlook_calls == [] and waits.current(Model(window.ctx.conn), RIGGING) is None
    assert window.said[-1] == ("Logged on Rigging plan.", False)


def test_no_task_opens_the_list_and_no_line_says_so(window):
    window.open_for(draft(subject="Unknown thread"))
    assert window.task is None and window.picker.isVisible()
    window._task_picked(RIGGING)
    window.submit()
    assert "Say in a line" in window.problems["content"].text() and window.said == []


def test_escape_keeps_nothing(window):
    window.open_for(draft(), task=RIGGING)
    window.line.setText("Not this time")
    window.hide()
    m = Model(window.ctx.conn)
    assert m.waits == [] and m.task(RIGGING).current_status != "Not this time"


# ---- release 5.177 (the current task plan's decision 830): it starts on the task you're working on ----
def test_with_no_conversation_it_starts_on_the_current_task(window):
    from docrepo import current

    current.start(window.ctx.conn, "T000016")
    window.open_for(None)
    assert window.task == "T000016" and window.task_how == "current task"
    window.open_for(draft(subject="Unknown thread"))  # an email nothing knows: still the current task
    assert window.task == "T000016"


def test_an_emails_conversation_wins_over_the_current_task(window):
    from docrepo import current

    conn = window.ctx.conn
    current.start(conn, "T000016")
    index = conversations.new_index(NOW, GUID)
    conversations.record_t_mail(conn, RIGGING, "new", "2026-10-07 09:00:00", index)
    window.open_for(draft(index=index + "8000000001"))
    assert window.task == RIGGING and window.task_how == "from conversation"


# ---- release 5.237 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions 1043, 1046 and 1047) ----
def test_the_watch_listens_before_the_send_and_looks_after_it(window, monkeypatch):
    """Decision 1043: Outlook's ItemSend for Log progress's own send is heard, since the watch listens first."""
    order: list[str] = []
    window.ctx.t_mail_sending = lambda: order.append("listen")
    window.ctx.t_mail_opened = lambda: order.append("watch")
    monkeypatch.setattr(outlook, "send_draft", lambda draft: order.append("send"), raising=False)
    window.open_for(draft(index=conversations.new_index(NOW, GUID) + "8000000001"), task=RIGGING)
    window.line.setText("Replied to Mike about the crane")
    window.submit()
    assert order == ["listen", "send", "watch"]
    order.clear()
    window.ctx.settings.progress_sends = False  # the owner sends it: nothing of DocRepo's sends, so nothing listens first
    window.open_for(draft(), task=RIGGING)
    window.line.setText("Asked Mike again")
    window.submit()
    assert order == ["watch"]


# ---- release 5.296 (the design workspace's docs/mods/meeting-emails-plan.md, RQ7: one email, one T-mail) ----
@pytest.mark.parametrize("by_draft", [False, True])
def test_a_t_mail_docrepo_opened_is_taken_over_not_kept_twice(window, by_draft):
    """A New T-mail, tagged by its index or (5.141) kept by its draft, then Log progress from the hotkey on its own draft:
    still one T-mail, the one DocRepo opened, now of kind progress, its draft kept and marked as sent by DocRepo."""
    conn = window.ctx.conn
    index = "" if by_draft else conversations.new_index(NOW, GUID)
    opened = conversations.record_t_mail(conn, RIGGING, "new", "2026-10-08 14:00:00", index, untagged=by_draft)
    if by_draft:
        sent_watch.keep_draft(conn, opened, "D1", "S1")
    window.open_for(draft(subject="Crane quote", index=index), task=RIGGING)
    window.line.setText("Sent Mike the crane quote")
    window.submit()
    assert [(t.id, t.kind) for t in Model(conn).t_mails] == [(opened, "progress")]
    assert sent_watch.drafts(conn)[opened].how == sent_watch.BY_DOCREPO and window.outlook_calls == [("send", "Crane quote")]


def test_a_draft_known_only_by_its_t_mail_starts_on_that_t_mails_task(window):
    """The review of 5.296: a New T-mail Outlook wouldn't let DocRepo tag has no conversation to go by, so the hotkey
    started on the current task, another, and both T-mails claimed the draft. Now its T-mail's task comes first, then
    the current task; Enter takes that T-mail over, still one."""
    from docrepo import current

    conn = window.ctx.conn
    current.start(conn, "T000016")
    opened = conversations.record_t_mail(conn, RIGGING, "new", "2026-10-08 14:00:00", "", untagged=True)
    sent_watch.keep_draft(conn, opened, "D1", "S1")
    window.open_for(draft(subject="Crane quote"))
    assert window.task == RIGGING and window.task_how == "from its T-mail"
    window.line.setText("Sent Mike the crane quote")
    window.submit()
    assert [(t.id, t.task, t.kind) for t in Model(conn).t_mails] == [(opened, RIGGING, "progress")]


def test_a_com_error_popping_out_brings_the_draft_back(window, monkeypatch):
    """Decision 1047: a plain COM error in the pop-out comes back as OutlookError, so the draft is shown for the owner to
    send, its mark taken off, and Enter says so."""
    conn = window.ctx.conn

    def broken(draft, wait=None, say=None):
        raise RuntimeError("The object invoked has disconnected from its clients.")

    monkeypatch.setattr(outlook, "send_draft", SEND_DRAFT)
    monkeypatch.setattr(outlook, "pop_out", broken)
    window.open_for(draft(inline=True), task=RIGGING)
    window.line.setText("Replied to Mike in the reading pane")
    window.submit()
    assert window.outlook_calls == [("show", "RE: Crane quote")] and window.said[-1][1]
    assert "Outlook didn't send it (" in window.said[-1][0] and window.said[-1][0].endswith("press Send in Outlook.")
    assert [d.how for d in sent_watch.drafts(conn).values()] == [""]  # the mark taken off: watched as before


def test_settings_log_progress_category_switch_loads_and_saves(window):
    """Decision 1046: Settings' Outlook card has the switch, on to start; turned off, it's saved."""
    import json

    from docrepo.ui.settings_view import SettingsView

    ctx = window.ctx
    view = SettingsView(ctx, lambda text: None, lambda title, text: True)
    view.load()
    box = view.progress_category
    assert box.text() == "Log progress marks the email it sends with the task's name" and box.isChecked()
    assert box.toolTip() == "Its copy in Sent Items gets the task's name as a category, once DocRepo has captured it"
    box.setChecked(False)
    assert view.save() == ["progress_category"] and ctx.settings.progress_category is False
    assert json.loads((ctx.data_root / "Config" / "settings.json").read_text(encoding="utf-8"))["progress_category"] is False
    view.load()
    assert not view.progress_category.isChecked()
    view.deleteLater()


def test_settings_replies_switch_loads_and_saves_under_log_progresss_category(window):
    """Release 5.251 (the design workspace's docs/mods/group-c-2026-12-03-plan.md, decision 1143): Settings' Outlook card has
    the replies' switch, under Log progress's category, on to start; turned off, it's saved and the app is told. The hard
    rules name it by its words (decision 1144)."""
    import json
    from pathlib import Path

    from docrepo.ui.settings_view import SettingsView

    ctx = window.ctx
    told: list[list[str]] = []
    ctx.settings_changed = told.append
    view = SettingsView(ctx, lambda text: None, lambda title, text: True)
    view.load()
    box = view.reply_category
    words = "Replies to an email Log progress sent get its task's name too, as they arrive in the Inbox"
    assert box.text() == words and box.isChecked()
    assert box.toolTip().startswith("While DocRepo and Outlook are both open, DocRepo looks at each new email in the Inbox (only its "
                                    "conversation and when it came)") and box.toolTip().endswith("up to a week back.")
    grid = box.parentWidget().layout()
    row = grid.getItemPosition(grid.indexOf(box))[0]
    assert grid.itemAtPosition(row - 2, 1).widget() is view.progress_category  # the row under Log progress's category
    box.setChecked(False)
    assert view.save() == ["reply_category"] and ctx.settings.reply_category is False and told == [["reply_category"]]
    assert json.loads((ctx.data_root / "Config" / "settings.json").read_text(encoding="utf-8"))["reply_category"] is False
    view.load()
    assert not view.reply_category.isChecked()
    rules = (Path(__file__).resolve().parents[1] / ".github" / "copilot-instructions.md").read_text(encoding="utf-8")
    assert f"\"{words}\"" in rules
    view.deleteLater()
