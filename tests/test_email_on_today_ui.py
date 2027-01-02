"""Release 5.334, offscreen: an email dropped on a task on Today, in the side panel and in the Today view (the design
workspace's ``docs/mods/log-progress-outlook-plan.md``, decisions 1636 to 1639). One that has been sent opens Log progress,
which only logs; everything else opens an Update as before. Stand-ins for the drop and for Outlook; made-up emails."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, conversations, current, db, edits, hotkey, msg, outlook, progress, prompts, request_pass, waits  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.save import CaptureDraft, email_rows, save_capture  # noqa: E402
from docrepo.ui import log_progress, today_panel  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.drop_target import DropRead, Dropped  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE  # noqa: E402
from msg_builder import FakeAttachment, FakeEmail, FakeRecipient, build  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
RIGGING, SEALS, MIKE = "T000012", "T000008", "P004"
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
SENT, RECEIVED = msg.FLAG_FROM_ME | 0x01, 0x01


def email(**change) -> bytes:
    given = {"subject": "Crane quote", "to": "Mike Ortiz", "flags": SENT, "message_class": "IPM.Note", "message_id": "<c1@example.com>",
             "conversation_index": bytes.fromhex(conversations.new_index(NOW, GUID)),
             "recipients": [FakeRecipient("Mike Ortiz", 1, "mike.ortiz@example.com")]}
    return build(FakeEmail(**{**given, **change}))


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def app(qapp, data_root, fs, monkeypatch):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, settings, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    a = CaptureApp(qapp, ctx)
    a.told = []
    logged = a.progress_logged
    monkeypatch.setattr(a, "progress_logged", lambda done, said, trouble: (a.told.append((said, trouble)), logged(done, said, trouble)))
    a.asked = []  # everything of Outlook's a dropped email must never reach
    for name in ("send_draft", "show_draft", "front_draft"):
        monkeypatch.setattr(outlook, name, lambda *args, name=name, **k: a.asked.append(name))
    for task in (RIGGING, SEALS):
        edits.add_to_today(conn, data_root, fs, task, "", NOW)
    yield a
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    lp = a.wheels._log_progress
    for w in (a.wheels.window, a.window, a.browse, *([lp, lp.picker] if lp is not None else [])):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


# ---- the two surfaces ----
class _Pointer:
    at = QPoint(0, 0)

    @classmethod
    def pos(cls):
        return cls.at


def on_panel(app, monkeypatch, *items, task=RIGGING, problems=(), rows=None) -> None:
    """The items dropped on the task's row in the Today side panel, on the cover DocRepo's own drop target puts up."""
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    panel.refresh()
    monkeypatch.setattr(today_panel, "QCursor", _Pointer)
    panel.drag_in()
    QApplication.processEvents()
    row = next(r for r in (rows or (lambda p: p.rows))(panel) if r.task_id == task)
    assert row in panel.drop_targets()
    panel.scroll.ensureWidgetVisible(row)
    QApplication.processEvents()
    _Pointer.at = row.mapToGlobal(row.rect().center())
    assert panel.cover_allows()
    panel.drop_cover.uncover()
    panel.cover_dropped(DropRead(items=[x if isinstance(x, Dropped) else Dropped("Crane quote.msg", x, email=True) for x in items],
                                 outlook=True, problems=list(problems)))
    QApplication.processEvents()


def on_view(app, monkeypatch, *items, task=RIGGING, alone=True, error=None) -> None:
    """The same drop on the task's row in the Today view, which reads what's selected in Outlook."""
    reads = []

    def selected(scratch=None):
        reads.append(scratch)
        if error is not None:
            raise error
        return outlook.Selected([msg.read(x) for x in items], alone and len(items) == 1)

    monkeypatch.setattr(outlook, "selected", selected)
    app.show_browse("today")
    app.browse.refresh()
    tree = app.browse.tree
    row = next(i for i in tree.items() if i.data(0, KEY_ROLE) == ("task", task))
    mime = QMimeData()
    for f in ("RenPrivateMessages", "FileGroupDescriptorW"):
        mime.setData(f'application/x-qt-windows-mime;value="{f}"', b"")
    at = tree.visualItemRect(row).center()
    copy, buttons, keys = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    view = tree.viewport()
    for event in (QDragEnterEvent(at, copy, mime, buttons, keys), QDragMoveEvent(at, copy, mime, buttons, keys),
                  QDropEvent(QPointF(at), copy, mime, buttons, keys)):
        QApplication.sendEvent(view, event)
    assert reads == []  # never while the drag is on
    for _ in range(3):
        QApplication.processEvents()
    assert len(reads) == 1 and reads[0].name == "outlook-email.msg"  # and once


SURFACES = pytest.mark.parametrize("drop", [on_panel, on_view], ids=["panel", "view"])


def window(app):
    return app.wheels._log_progress


def opened(app) -> bool:
    return window(app) is not None and window(app).isVisible()


def is_an_update(app, task=RIGGING) -> None:
    assert not opened(app) and app.window.isVisible() and app.window.task == task and app.window.asked == "update"


# ---- what opens (decisions 1636, 1637 and 1639) ----
@SURFACES
def test_the_owners_email_opens_log_progress_waiting_on_who_it_went_to(app, monkeypatch, drop):
    drop(app, monkeypatch, email())
    w = window(app)
    assert opened(app) and not app.window.isVisible()
    assert w.task == RIGGING and w.people == [MIKE] and w.state_key == progress.WAITING and w.line.text() == ""
    assert "Crane quote" in w.email_line.text() and "Sent by you · dropped here" in w.email_line.text()
    assert w.enter.text() == "Log" and not w.sends() and w.after.text() == "Nothing is sent: the line and the email are kept on the task."


@SURFACES
def test_one_received_opens_in_progress_with_nobody_waited_on(app, monkeypatch, drop):
    drop(app, monkeypatch, email(sender="Mike Ortiz", flags=RECEIVED, to="Owner Example", recipients=None))
    w = window(app)
    assert opened(app) and w.task == RIGGING and w.people == [] and w.state_key == progress.IN_PROGRESS
    assert "From Mike Ortiz · dropped here" in w.email_line.text() and w.enter.text() == "Log"


@SURFACES
@pytest.mark.parametrize("change", [
    {"flags": msg.FLAG_UNSENT | msg.FLAG_FROM_ME, "submitted": False}, {"flags": msg.FLAG_UNSENT}, {"flags": 0, "submitted": False},
    {"flags": None}, {"message_class": "IPM.Schedule.Meeting.Request"}, {"message_class": "IPM.Schedule.Meeting.Resp.Pos"},
    {"message_class": "IPM.Schedule.Meeting.Canceled"}, {"message_class": "IPM.Appointment"}, {"message_class": None}],
    ids=["draft", "flagged unsent, with a time", "no time, not flagged", "no flags", "invite", "answer", "cancellation", "appointment", "no class"])
def test_what_isnt_a_sent_email_files_as_before(app, monkeypatch, drop, change):
    drop(app, monkeypatch, email(**change))
    if drop is on_panel and change.get("message_class") in ("IPM.Schedule.Meeting.Request", "IPM.Appointment"):
        w = window(app)  # a meeting, since release 5.345 (decision 1766); the Today view's drop brings no .msg to read (1769)
        assert opened(app) and w.meeting.subject == "Crane quote" and w.people == [] and not w.sends() and not app.window.isVisible()
        return
    is_an_update(app)
    assert [e.row.email.subject for e in app.window.files if e.row.email] == ["Crane quote"]


@SURFACES
def test_two_emails_file_as_before(app, monkeypatch, drop):
    drop(app, monkeypatch, email(), email(subject="Lift points", message_id="<c9@example.com>"))
    is_an_update(app)
    assert [e.row.email.subject for e in app.window.files if e.row.email] == ["Crane quote", "Lift points"]


def test_an_attachment_a_damaged_email_and_half_a_drop_file_as_before(app, monkeypatch):
    on_panel(app, monkeypatch, Dropped("Lift plan.txt", b"Lift plan, made up"))
    is_an_update(app)
    on_panel(app, monkeypatch, b"not a msg at all")
    is_an_update(app)
    on_panel(app, monkeypatch, email(), problems=["Lift plan.txt: Outlook didn't hand it over"])
    is_an_update(app)


def test_an_email_selected_with_a_meeting_files_as_before(app, monkeypatch):
    on_view(app, monkeypatch, email(), alone=False)
    is_an_update(app)


def test_outlook_refusing_is_said_in_the_capture_window(app, monkeypatch):
    on_view(app, monkeypatch, error=outlook.OutlookError("No email is selected in Outlook."))
    is_an_update(app)
    assert "No email is selected in Outlook." == app.window.error.text()


def test_the_selection_is_alone_only_when_its_one_email(monkeypatch):
    mail, meeting = types.SimpleNamespace(Class=outlook.OL_MAIL), types.SimpleNamespace(Class=53)

    def pick(*items):
        chosen = types.SimpleNamespace(Count=len(items), Item=lambda n: items[n - 1])
        monkeypatch.setattr(outlook, "connect", lambda: (types.SimpleNamespace(ActiveExplorer=lambda: types.SimpleNamespace(Selection=chosen)), ""))
        monkeypatch.setattr(outlook, "email_from_item", lambda item: msg.read(email()))
        return outlook.selected()

    assert pick(mail).alone and not pick(mail, meeting).alone and not pick(mail, mail).alone
    monkeypatch.setattr(outlook, "_conversation_mails", lambda selection: [mail])
    got = pick()  # a conversation's header: its newest email is read, but it's the conversation that was dropped
    assert len(got.emails) == 1 and not got.alone


def test_a_row_under_now_takes_one_too(app, monkeypatch):
    current.put(app.ctx.conn, SEALS)
    on_panel(app, monkeypatch, email(), task=SEALS, rows=lambda p: p.now_rows)
    assert opened(app) and window(app).task == SEALS


def test_a_due_row_takes_one_too(app, monkeypatch):
    task, conn = "T000009", app.ctx.conn
    conn.execute("UPDATE tasks SET due = '2026-10-01', reminder = NULL, state = 'In progress' WHERE id = ?", (task,))
    conn.commit()
    app.ctx.keep_state(today_panel.DUE_OPEN_KEY, "1")
    on_panel(app, monkeypatch, email(), task=task, rows=lambda p: [r for r in p.extras if isinstance(r, today_panel._DueRow)])
    assert opened(app) and window(app).task == task


# ---- Enter and Esc (decisions 1636, 1638 and 1639) ----
@SURFACES
def test_enter_logs_and_never_sends_with_a_draft_in_front(app, monkeypatch, drop):
    app.ctx.settings.progress_sends = True
    monkeypatch.setattr(log_progress, "HOLD_SECONDS", 0)
    drop(app, monkeypatch, email())
    w = window(app)
    w.line.setText("Asked Mike for the crane quote")
    w.submit()
    m = Model(app.ctx.conn)
    assert app.asked == [] and not w.isVisible()
    assert app.told == [("Logged on Rigging plan: waiting on Mike, follow up Tue 13 Oct. The email is kept with it.", False)]
    t = next(x for x in m.t_mails if x.id == waits.current(m, RIGGING).t_mail)
    c = m.captures[t.capture]
    assert t.kind == progress.KIND and c.has("update") and [e.subject for e in c.emails] == ["Crane quote"]
    assert w.attached is None and not w.dropped and not w.own


def test_its_attachments_are_kept_with_it(app, monkeypatch):
    on_panel(app, monkeypatch, email(flags=RECEIVED, attachments=[FakeAttachment("Lift plan.txt", b"Lift plan, made up")]))
    window(app).line.setText("Mike sent the lift plan")
    window(app).submit()
    m = Model(app.ctx.conn)
    assert any(d.name == "Lift plan.txt" for d in m.documents.values())


def test_esc_keeps_nothing(app, monkeypatch):
    conn = app.ctx.conn
    before = (len(Model(conn).captures), len(Model(conn).t_mails))
    on_panel(app, monkeypatch, email())
    window(app).line.setText("Asked Mike")
    window(app).hide()  # Esc's
    m = Model(conn)
    assert (len(m.captures), len(m.t_mails)) == before and app.asked == []


def test_on_the_task_already_it_says_so_and_keeps_the_line(app, monkeypatch):
    ctx = app.ctx
    save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(task=RIGGING, types={"note"}, files=email_rows(msg.read(email()))), NOW)
    on_panel(app, monkeypatch, email())
    w = window(app)
    assert "already on this task: only the line is kept" in w.email_line.text() and "only the line is kept" in w.after.text()
    w.line.setText("Asked Mike for the crane quote")
    w.submit()
    assert app.told[-1][0].endswith("The email was on the task already.")
    m = Model(ctx.conn)
    assert sum(any(e.subject == "Crane quote" for e in c.emails) for c in m.captures.values()) == 1


def test_captured_elsewhere_is_said_and_follows_the_task_picked(app, monkeypatch):
    ctx = app.ctx
    save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(task=SEALS, types={"note"}, files=email_rows(msg.read(email()))), NOW)
    on_panel(app, monkeypatch, email())
    w = window(app)
    assert "is already captured on" in w.email_line.text() and "kept on the update" in w.email_line.text()
    w._task_picked(SEALS)
    assert w.on_task and "already on this task" in w.email_line.text()


@pytest.mark.parametrize("marks", [True, False])
def test_the_category_a_dropped_email_gets(app, monkeypatch, marks):
    app.ctx.settings.outlook_categories = marks
    filed = []
    monkeypatch.setattr(outlook, "selected_places", lambda: [("E7", "S7", "Crane quote", "")])
    monkeypatch.setattr(outlook, "mark_filed", lambda pairs, m, colour: filed.extend((e.entry_id, t) for e, t in pairs) or (len(pairs), []))
    on_panel(app, monkeypatch, email(flags=RECEIVED))
    window(app).line.setText("Mike sent the quote")
    window(app).submit()
    assert filed == ([("E7", RIGGING)] if marks else [])
    assert ("Marked 1 email in Outlook with its task's name." in app.told[-1][0]) is marks


def test_the_cross_takes_the_email_off(app, monkeypatch):
    on_panel(app, monkeypatch, email())
    w = window(app)
    w.detach()
    w.line.setText("Rang Mike")
    w.submit()
    m = Model(app.ctx.conn)
    assert waits.current(m, RIGGING).t_mail is None and not any(e.subject == "Crane quote" for c in m.captures.values() for e in c.emails)


# ---- a window already open (decision 1639) ----
def test_words_typed_arent_written_over(app, monkeypatch):
    app.ctx.log_progress(SEALS)
    w = window(app)
    w.line.setText("Half a line")
    on_panel(app, monkeypatch, email())
    assert w.task == SEALS and w.line.text() == "Half a line" and w.attached is None and w.isVisible()
    assert w.problems["to"].text() == "This isn’t logged yet. Press Enter to log it, or Esc, then drop “Crane quote” again."
    assert not app.window.isVisible()
    w.hide()
    on_panel(app, monkeypatch, email())
    assert w.task == RIGGING and w.attached is not None and w.line.text() == "" and w.problems["to"].text() == ""


def on_a_draft(app, monkeypatch, request: bool = False):
    """The window open on an email being written, the owner's own or a request DocRepo opened, its clock still at 1000."""
    app.ctx.settings.progress_sends = True
    copy = msg.read(email(subject="Unrelated draft", flags=msg.FLAG_UNSENT, submitted=False, message_id="<z@example.com>", conversation_index=None))
    draft = outlook.FrontDraft(types.SimpleNamespace(), False, "Unrelated draft", "", "D1", "S1", copy)
    monkeypatch.setattr(outlook, "read_draft", lambda item, scratch: copy)
    monkeypatch.setattr(outlook, "look_again", lambda d: None)
    if request:
        found = request_pass.LogRequest(draft, SEALS, "Asked for the seal sizes", progress.WAITING, None, [MIKE], "Unrelated draft")
        monkeypatch.setattr(request_pass, "found_request", lambda *a: found)
    app.ctx.log_progress(SEALS)
    w = window(app)
    now = [1000.0]
    w.clock = lambda: now[0]
    w.open_for(draft, SEALS)
    now[0] += 60
    assert w.sends()
    return w, now


@pytest.mark.parametrize("request_", [False, True], ids=["the owner's draft", "a request"])
def test_a_drop_over_a_draft_never_makes_enter_send_it_unawares(app, monkeypatch, request_):
    """The window has an email Enter would send: the drop brings it forward saying so, and Enter waits, as when it opens."""
    w, now = on_a_draft(app, monkeypatch, request_)
    w.line.setText("Half a line")
    on_panel(app, monkeypatch, email())
    assert w.problems["to"].text() == ("The email “Unrelated draft” isn’t sent or logged yet. Enter sends and logs it; Esc leaves it. "
                                "Then drop “Crane quote” again.")
    assert w.enter.text() == "Send and log" and w.line.text() == "Half a line" and w.task == SEALS and not w.dropped
    w.submit()  # an Enter meant for whatever was in front
    assert w.isVisible() and app.asked == [] and app.told == []
    now[0] += log_progress.HOLD_SECONDS + 0.1
    w.submit()  # read, and meant
    assert app.asked[0] == "send_draft"


def test_over_a_draft_that_isnt_sent_from_here_it_says_only_log(app, monkeypatch):
    w, _now = on_a_draft(app, monkeypatch)
    app.ctx.settings.progress_sends = False
    w.line.setText("Half a line")
    on_panel(app, monkeypatch, email())
    assert w.problems["to"].text().startswith("This isn’t logged yet. Press Enter to log it")


@pytest.mark.parametrize("request_", [False, True], ids=["the owner's draft", "a request"])
def test_what_docrepo_filled_in_isnt_the_owners(app, monkeypatch, request_):
    """A draft's To in Waiting on, its state, and a request's own line: nothing of the owner's, so the drop takes the window."""
    w, _now = on_a_draft(app, monkeypatch, request_)
    assert w.people == [MIKE] and w.state_key == progress.WAITING and bool(w.line.text()) is request_
    on_panel(app, monkeypatch, email())
    assert w.task == RIGGING and w.dropped and w.draft is None and not w.sends() and w.enter.text() == "Log"


def test_waiting_on_that_followed_the_emails_to_isnt_the_owners(app, monkeypatch):
    """Enter found To changed and put the new name in Waiting on: DocRepo's doing, not the owner's."""
    w, now = on_a_draft(app, monkeypatch)
    w._shows(log_progress.recipients.of(msg.read(email(to="Priya Shah", recipients=[FakeRecipient("Priya Shah", 1, "priya.shah@example.com")]))))
    assert w.people and w.people != [MIKE]
    on_panel(app, monkeypatch, email())
    assert w.task == RIGGING and w.dropped


def _person(w):
    w.who.setText("Priya Shah")
    w.add_person()


def _day(w):
    w.back.buttons["other"].click()
    w.back.other.setText("in 3 weeks")
    w.back.other.textEdited.emit("in 3 weeks")


def _attached(w):
    w.attached = msg.read(email(subject="Seal sizes", message_id="<seals@example.com>"))


CHOICES = {"a person": _person, "a state": lambda w: w.pick_state(progress.PARKED), "a day in Other…": _day,
           "a Back day": lambda w: w.back.buttons["1w"].click(),
           "another task": lambda w: w._task_picked("T000009"), "an email attached": _attached}


@pytest.mark.parametrize("choose", CHOICES.values(), ids=CHOICES.keys())
def test_choices_made_arent_written_over_either(app, monkeypatch, choose):
    app.ctx.log_progress(SEALS)
    w = window(app)
    choose(w)
    before = (w.task, list(w.people), w.state_key, w.choice, w.back.other.text(), w.attached)
    on_panel(app, monkeypatch, email())
    assert (w.task, list(w.people), w.state_key, w.choice, w.back.other.text(), w.attached) == before and not w.dropped
    assert w.problems["to"].text().startswith("This isn’t logged yet.")


def test_a_person_taken_off_waiting_on_isnt_put_back(app, monkeypatch):
    on_panel(app, monkeypatch, email())
    w = window(app)
    w.drop_person(MIKE)
    on_panel(app, monkeypatch, email(subject="Second", message_id="<s@example.com>"), task=SEALS)
    assert w.task == RIGGING and w.people == [] and w.attached.subject == "Crane quote"


def test_a_second_drop_on_an_untouched_window_takes_it(app, monkeypatch):
    on_panel(app, monkeypatch, email())
    on_panel(app, monkeypatch, email(subject="Second", message_id="<s@example.com>"), task=SEALS)
    assert window(app).task == SEALS and window(app).attached.subject == "Second"


def test_alt_e_does_nothing_while_an_email_is_dropped(app, monkeypatch):
    """Attach's button is hidden then, and its key does nothing: another's email would be kept as the owner's own."""
    asked = []
    other = msg.read(email(subject="Pump note", sender="Lee Example", flags=RECEIVED, message_id="<p@example.com>"))
    monkeypatch.setattr(outlook, "selected_emails", lambda scratch=None: asked.append(1) or [other])
    on_panel(app, monkeypatch, email())
    w = window(app)
    w.attach()
    assert asked == [] and w.attached.subject == "Crane quote" and w.dropped and w.own
    w.detach()  # taken off, it's the window it always was
    w.attach()
    assert asked == [1] and w.attached.subject == "Pump note" and not w.own


def test_an_open_window_with_nothing_typed_takes_the_email(app, monkeypatch):
    app.ctx.log_progress(SEALS)
    on_panel(app, monkeypatch, email())
    assert window(app).task == RIGGING and window(app).attached is not None


def test_an_ordinary_opening_after_a_drop_holds_nothing_of_it(app, monkeypatch):
    on_panel(app, monkeypatch, email())
    window(app).hide()
    app.ctx.log_progress(SEALS)
    w = window(app)
    assert w.attached is None and not (w.dropped or w.own or w.on_task) and "No email in front" in w.email_line.text()


# ---- the drops that don't change (decision 1637) ----
def test_the_capture_window_still_attaches_a_sent_email(app):
    app.window.show_capture()
    app.window.take_drop(DropRead(items=[Dropped("Crane quote.msg", email(), email=True)]))
    assert not opened(app) and [e.row.email.subject for e in app.window.files if e.row.email] == ["Crane quote"]
