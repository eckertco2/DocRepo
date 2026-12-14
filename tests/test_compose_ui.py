"""A new email and a meeting invite from the Execution wheel (release 5.252, the design workspace's group-c-2026-12-03 plan,
decisions 1146 to 1153), offscreen: the picker with Now's tasks first, the current task current so Enter takes it, its No
task row and Esc opening nothing; a T-mail for a task and a plain email for none; an invite with the task's title, its
subject linked to the task unless another task still there holds it; Outlook closed; the browse tool's palette, the wheel's
SW and NW, both palettes and the two hotkeys. Outlook is a fake throughout: ``outlook.plain_email``, ``outlook.new_invite``
and ``t_mails.new_t_mail`` record what they were asked, and ``outlook.connect`` stands for a running Outlook."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import current, hotkey, meetings, outlook, selection  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import compose, t_mails  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_list import Words  # noqa: E402
from docrepo.ui.task_picker import recent_tasks  # noqa: E402
from docrepo.ui.wheel_commands import REGISTRY  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR, VERIFICATION, RIGGING = "T000001", "T000002", "T000012"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def outlook_fake(monkeypatch):
    """What Outlook was asked to open, in order: ("email",), ("invite", subject) or ("t-mail", task)."""
    asked: list[tuple] = []
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: object())
    monkeypatch.setattr(outlook, "plain_email", lambda: asked.append(("email",)))
    monkeypatch.setattr(outlook, "new_invite", lambda subject: asked.append(("invite", subject)))

    def t_mail(browse, task_id, say=None):
        asked.append(("t-mail", task_id))
        say(f"Opened a new T-mail from {browse.model().tasks[task_id].title} in Outlook.", False)

    monkeypatch.setattr(t_mails, "new_t_mail", t_mail)
    return asked


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    settings = Settings(me="P001")
    settings.save(fs, root)
    c = AppContext(conn, root, fs, settings, now=lambda: NOW)
    c.notices = []
    c.notify = lambda title, text: c.notices.append((title, text))
    return c


@pytest.fixture
def host(ctx):
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    given_back: list[bool] = []
    app = types.SimpleNamespace(ctx=ctx, browse=browse, wheels=types.SimpleNamespace(give_back=lambda: given_back.append(True)))
    h = compose.ComposePick(app)
    h.given_back = given_back
    yield h
    QApplication.processEvents()
    for widget in (h.picker, h, browse, capture):
        widget.hide()
    for widget in (h, browse, capture):
        widget.deleteLater()
    QApplication.processEvents()


def open_it(h: compose.ComposePick, kind: str):
    h.open_it(kind, QApplication.primaryScreen())
    return h.picker


def key(picker, k: Qt.Key) -> None:
    """A key in the picker's box. After Enter or Esc, the events waiting, so the host's ``_hidden`` runs, as it does just
    after the picker closes. Not before: offscreen, the host's activation arrives late and would close the picker, where
    Windows activates it at once."""
    QApplication.sendEvent(picker.search, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))
    if k in (Qt.Key.Key_Return, Qt.Key.Key_Escape):
        QApplication.processEvents()


def labels(picker) -> list[str]:
    return [o.label for o in picker.rows()]


def title(ctx, task_id: str) -> str:
    return ctx.model().tasks[task_id].title


def down_to(picker, label: str) -> None:
    for _ in range(len(picker.rows())):
        if picker.list.current().label == label:
            return
        key(picker, Qt.Key.Key_Down)
    assert picker.list.current().label == label


# ---- the pick (decision 1147) ----
def under(picker, heading: str) -> list[str]:
    """The tasks listed under a heading, up to the next heading or the No task row; none when it isn't there."""
    rows = picker.rows()
    at = next((i for i, o in enumerate(rows) if isinstance(o, Words) and o.label == heading), None)
    out: list[str] = []
    for o in rows[at + 1:] if at is not None else []:
        if isinstance(o, Words) or not o.ref:
            break
        out.append(o.ref)
    return out


def test_now_comes_first_the_current_task_current_and_enter_takes_it(host, ctx, outlook_fake):
    recent = recent_tasks(ctx.model())
    first = recent[0]  # one Recent would list too
    current.put(ctx.conn, first, 0)
    current.put(ctx.conn, VERIFICATION if first != VERIFICATION else REACTOR, None)
    second = current.listed(ctx.conn, ctx.model())[1]
    p = open_it(host, compose.EMAIL)
    rows = p.rows()
    assert isinstance(rows[0], Words) and rows[0].label == "Now"
    assert under(p, "Now") == [first, second]  # in the owner's order
    assert p.list.current().ref == first  # the current task, so Enter takes it
    assert under(p, "Recent") == [x for x in recent if x not in (first, second)]  # not listed twice
    assert "No task" in labels(p) and p.note.text() == compose.HINT[compose.EMAIL]
    key(p, Qt.Key.Key_Return)
    assert outlook_fake == [("t-mail", first)]
    assert not p.isVisible() and not host.isVisible() and host.given_back == []  # Outlook's window has the keyboard
    assert ctx.notices == [("New T-mail", f"Opened a new T-mail from {title(ctx, first)} in Outlook.")]


def test_with_nothing_on_now_recent_comes_first(host, ctx, outlook_fake):
    p = open_it(host, compose.INVITE)
    assert "Now" not in labels(p) and labels(p)[0] == "Recent"
    assert p.note.text() == compose.HINT[compose.INVITE]
    p.close()
    QApplication.processEvents()


def test_closed_tasks_and_collections_are_left_out(host, ctx, outlook_fake):
    name, other = title(ctx, RIGGING), title(ctx, VERIFICATION)
    ctx.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-08 10:00:00' WHERE id = ?", (RIGGING,))
    ctx.conn.execute("UPDATE tasks SET collection = 1 WHERE id = ?", (VERIFICATION,))
    p = open_it(host, compose.EMAIL)
    for words, task_id in ((name, RIGGING), (other, VERIFICATION)):
        p.search.setText(words)
        assert task_id not in [o.ref for o in p.rows()], words
    p.search.setText("")
    assert VERIFICATION not in [o.ref for o in p.rows()]
    p.close()
    QApplication.processEvents()


def test_no_task_opens_a_plain_email_and_a_plain_invite(host, ctx, outlook_fake):
    before = dict(meetings.links(ctx.conn))
    p = open_it(host, compose.EMAIL)
    down_to(p, "No task")
    assert p.list.current().sub == "A plain email"
    key(p, Qt.Key.Key_Return)
    assert outlook_fake == [("email",)] and host.given_back == []
    assert ctx.notices[-1][0] == "New email" and "isn't a T-mail" in ctx.notices[-1][1]
    p = open_it(host, compose.INVITE)
    down_to(p, "No task")
    assert p.list.current().sub == "A plain invite"
    key(p, Qt.Key.Key_Return)
    assert outlook_fake[-1] == ("invite", "")  # an empty subject
    assert dict(meetings.links(ctx.conn)) == before  # and no link
    assert ctx.notices[-1][0] == "Meeting invite"


def test_esc_opens_nothing_and_gives_the_keyboard_back(host, ctx, outlook_fake):
    p = open_it(host, compose.INVITE)
    key(p, Qt.Key.Key_Escape)
    assert not p.isVisible() and not host.isVisible()
    assert outlook_fake == [] and host.given_back == [True] and ctx.notices == []


def test_outlook_closed_says_so_and_opens_nothing(host, ctx, outlook_fake, monkeypatch):
    def closed(quiet=False):
        raise outlook.OutlookError("Outlook isn't running.", "finding Outlook")

    monkeypatch.setattr(outlook, "connect", closed)
    current.put(ctx.conn, REACTOR, 0)
    for kind in (compose.EMAIL, compose.INVITE):
        p = open_it(host, kind)
        key(p, Qt.Key.Key_Return)
    assert outlook_fake == [] and host.given_back == [True, True]  # the keyboard back to where you were
    assert [text for _, text in ctx.notices] == [compose.CLOSED, compose.CLOSED]
    assert "Open classic Outlook first" in compose.CLOSED
    assert meetings.links(ctx.conn) == {} or meetings.subject_key(title(ctx, REACTOR)) not in meetings.links(ctx.conn)


def test_a_t_mail_outlook_refused_gives_the_keyboard_back(host, ctx, outlook_fake, monkeypatch):
    monkeypatch.setattr(t_mails, "new_t_mail", lambda browse, task_id, say=None: say("New T-mail: Outlook said no.", True))
    current.put(ctx.conn, REACTOR, 0)
    key(open_it(host, compose.EMAIL), Qt.Key.Key_Return)
    assert host.given_back == [True] and ctx.notices == [("New T-mail", "New T-mail: Outlook said no.")]


# ---- the invite and its link (decisions 1149 and 1150) ----
def test_an_invite_for_a_task_has_its_title_and_links_it(host, ctx, outlook_fake):
    current.put(ctx.conn, REACTOR, 0)
    key(open_it(host, compose.INVITE), Qt.Key.Key_Return)
    name = title(ctx, REACTOR)
    assert outlook_fake == [("invite", name)]
    link = meetings.links(ctx.conn)[meetings.subject_key(name)]
    assert (link.task, link.subject) == (REACTOR, name)
    assert ctx.notices == [("Meeting invite", f"Opened a meeting invite for {name} in Outlook. Once it's sent, it shows on "
                                              f"Today as {name}'s meeting.")]


def test_a_subject_linked_to_another_task_still_there_is_left_and_said(host, ctx, outlook_fake):
    name, other = title(ctx, REACTOR), title(ctx, VERIFICATION)
    meetings.set_link(ctx.conn, name, VERIFICATION, NOW)
    current.put(ctx.conn, REACTOR, 0)
    key(open_it(host, compose.INVITE), Qt.Key.Key_Return)
    assert outlook_fake == [("invite", name)]
    assert meetings.links(ctx.conn)[meetings.subject_key(name)].task == VERIFICATION  # left as it is
    assert f"is already linked to {other}" in ctx.notices[-1][1]


def test_a_subject_linked_to_a_person_is_left_too(host, ctx, outlook_fake):
    name = title(ctx, REACTOR)
    meetings.set_link(ctx.conn, name, "P001", NOW)
    current.put(ctx.conn, REACTOR, 0)
    key(open_it(host, compose.INVITE), Qt.Key.Key_Return)
    assert meetings.links(ctx.conn)[meetings.subject_key(name)].person == "P001"
    assert "is already linked to" in ctx.notices[-1][1]


def test_a_subject_linked_to_a_discarded_task_is_linked_again(host, ctx, outlook_fake):
    name = title(ctx, REACTOR)
    meetings.set_link(ctx.conn, name, RIGGING, NOW)
    ctx.conn.execute("UPDATE tasks SET discarded = '2026-10-08 09:00' WHERE id = ?", (RIGGING,))
    current.put(ctx.conn, REACTOR, 0)
    key(open_it(host, compose.INVITE), Qt.Key.Key_Return)
    assert meetings.links(ctx.conn)[meetings.subject_key(name)].task == REACTOR
    assert ctx.notices[-1][1].endswith(f"shows on Today as {name}'s meeting.")


def test_its_link_is_the_same_link_today_s_meetings_make(host, ctx, outlook_fake):
    # A reply's "RE:" and Outlook's "Updated:" fall away (decision 491), so the sent invite's copies find the same task.
    current.put(ctx.conn, REACTOR, 0)
    key(open_it(host, compose.INVITE), Qt.Key.Key_Return)
    m = ctx.model()
    held = meetings.links(ctx.conn).get(meetings.subject_key("Updated: " + title(ctx, REACTOR)))
    assert meetings.live_target(m, held) == REACTOR


# ---- where they're reached (decisions 1146 and 1152) ----
def test_the_browse_tool_s_palette_has_both_on_the_selected_task(host, ctx, outlook_fake, monkeypatch):
    browse = host.app.browse
    said: list[tuple[str, bool]] = []
    monkeypatch.setattr(browse, "say", lambda text, error=False: said.append((text, error)))
    browse.sel = None
    names = [c.name for c in browse.palette_commands() if c.group == "Task"]
    assert compose.T_MAIL not in names  # no task selected, no Task group
    browse.sel = ("task", REACTOR)
    commands = {c.name: c for c in browse.palette_commands() if c.group == "Task"}
    names = list(commands)
    assert names.index(compose.T_MAIL) == names.index("Discussion or meeting") + 1
    assert names.index("Meeting invite") == names.index(compose.T_MAIL) + 1
    commands[compose.T_MAIL].run()
    commands["Meeting invite"].run()
    assert outlook_fake == [("t-mail", REACTOR), ("invite", title(ctx, REACTOR))]  # no picker: the selected task
    assert len(said) == 2 and not any(error for _, error in said) and ctx.notices == []  # on its status line


def test_the_wheel_s_sw_and_nw_both_palettes_and_the_hotkeys_open_the_picker(qapp, ctx, outlook_fake, monkeypatch):
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(selection, "foreground", lambda: 0)  # never the real desktop's windows
    monkeypatch.setattr(selection, "bring_forward", lambda hwnd: None)
    app = CaptureApp(qapp, ctx)
    try:
        slots = app.wheels.config.wheel("execution").slots
        assert (slots["SW"].label, slots["SW"].icon, slots["SW"].command) == ("New email", "type-mail", "mail.new")
        assert (slots["NW"].label, slots["NW"].icon, slots["NW"].command) == ("Meeting invite", "calendar", "meeting.invite")
        assert slots["SE"].command == "sort.review"  # kept for the agent window until release 5.264 gave it Review the sort
        REGISTRY["mail.new"].run(app, {})
        h = app.wheels._compose
        assert h is not None and h.picker.isVisible() and h.kind == compose.EMAIL
        h.picker.close()
        REGISTRY["meeting.invite"].run(app, {})
        assert app.wheels._compose is h and h.picker.isVisible() and h.kind == compose.INVITE
        h.picker.close()
        for window in (app.browse, app.window):
            names = [c.name for c in window.palette_commands()]
            assert "New email" in names and "Meeting invite" in names, window  # by the wheel's slots
        app.hotkey_actions[hotkey.HOTKEY_IDS["mail_hotkey"]]()
        assert h.picker.isVisible() and h.kind == compose.EMAIL and app.wheels.snapshot is not None
        h.picker.close()
        app.hotkey_actions[hotkey.HOTKEY_IDS["invite_hotkey"]]()
        assert h.picker.isVisible() and h.kind == compose.INVITE
        h.picker.close()
        QApplication.processEvents()
        assert outlook_fake == []
    finally:  # the app's minute timer would go on ticking into later tests
        app.timer.stop()
        for window in (app.wheels.window, app.window, app.browse, app.tray):
            window.hide()
        qapp.removeNativeEventFilter(app.filter)
