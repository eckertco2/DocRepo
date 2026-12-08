"""Release 5.252 (the design workspace's ``docs/mods/group-c-2026-12-03-plan.md``, decisions 1148, 1149 and 1151), without
Qt: Outlook's side of a new email and a meeting invite from the Execution wheel. ``plain_email`` makes a new email and shows
it, writing, saving and keeping nothing; ``new_invite`` makes an appointment, writes only its meeting status and subject,
shows it, and never saves, sends or reads it back; both let Outlook come forward before ``Display`` and bring it forward
after, and close it unsaved when ``Display`` fails; neither starts Outlook. A fake Outlook and a made-up desktop stand in
(``test_outlook_front``'s), so nothing here touches this computer's. The picker, the link and what's said are
``test_compose_ui.py``'s. Every subject here is made up."""
from __future__ import annotations

import ast
from collections import deque
from pathlib import Path

import pytest

from docrepo import foreground, outlook
from test_outlook_front import INSPECTOR, LEFT, MAIN, OUTLOOK_PID, FakeDesktop, Window

ROOT = Path(__file__).resolve().parent.parent / "docrepo"


class Invite:
    """A new appointment as Outlook makes one, made up. Only ``MeetingStatus`` and ``Subject`` may be written, and nothing of
    it may be read but ``GetInspector`` (decision 1149): any other write or read is kept in ``refused`` and fails, so one a
    ``try`` swallowed still shows."""

    WRITABLE = frozenset({"MeetingStatus", "Subject"})
    OWN = frozenset({"calls", "written", "refused", "closed", "window", "display_fails", "WRITABLE", "OWN", "Display", "Close",
                     "GetInspector"})

    def __init__(self, calls: list, window: Window | None = None, display_fails: bool = False) -> None:
        for name, value in (("calls", calls), ("written", {}), ("refused", []), ("closed", []), ("window", window),
                            ("display_fails", display_fails)):
            object.__setattr__(self, name, value)

    def __setattr__(self, name: str, value) -> None:
        if name not in Invite.WRITABLE:
            self.refused.append(("write", name))
            raise AssertionError(f"DocRepo wrote {name}")
        self.written[name] = value
        self.calls.append(("field", name))

    def __getattribute__(self, name: str):
        if not name.startswith("__") and name not in Invite.OWN:
            object.__getattribute__(self, "refused").append(("read", name))
            raise AssertionError(f"DocRepo read {name}")
        return object.__getattribute__(self, name)

    def Display(self):  # noqa: N802 - COM's names
        self.calls.append(("display",))
        if self.display_fails:
            raise RuntimeError("Outlook said no")

    def Close(self, how):  # noqa: N802
        self.closed.append(how)

    @property
    def GetInspector(self):  # noqa: N802
        return self.window


class Mail:
    """A new email, made up: shown, never saved or sent, nothing on it written or read (decision 1148)."""

    def __init__(self, calls: list, window: Window | None = None, display_fails: bool = False) -> None:
        self.calls, self.window, self.display_fails, self.closed = calls, window, display_fails, []

    def Display(self):  # noqa: N802
        self.calls.append(("display",))
        if self.display_fails:
            raise RuntimeError("Outlook said no")

    def Close(self, how):  # noqa: N802
        self.closed.append(how)

    def Save(self):  # noqa: N802
        raise AssertionError("a plain email is never saved")

    @property
    def GetInspector(self):  # noqa: N802
        return self.window


class App:
    """Outlook's Application: what CreateItem was asked for, and the item it gives."""

    def __init__(self, item) -> None:
        self.item, self.made = item, []

    def CreateItem(self, kind):  # noqa: N802
        self.made.append(kind)
        return self.item


@pytest.fixture
def world(monkeypatch):
    """No desktop (as offscreen and in the fast run), a fresh list of problems, and Outlook as ``use`` sets it."""
    monkeypatch.setattr(foreground, "FRONT", None)
    monkeypatch.setattr(outlook, "PROBLEMS", deque(maxlen=20))
    holder: dict = {}

    def use(item, app: App | None = None) -> App:
        holder["app"] = app or App(item)
        monkeypatch.setattr(outlook, "connect", lambda quiet=False: (holder["app"], "GetActiveObject"))
        return holder["app"]

    return use


# ================= the invite (decision 1149) =================
def test_the_invite_is_a_meeting_request_with_the_task_s_title_and_nothing_else(world):
    calls: list = []
    item = Invite(calls)
    app = world(item)
    outlook.new_invite("Pump 3 seal leak")
    assert app.made == [outlook.OL_APPOINTMENT_ITEM] == [1]
    assert item.written == {"MeetingStatus": outlook.OL_MEETING, "Subject": "Pump 3 seal leak"} and outlook.OL_MEETING == 1
    assert calls == [("field", "MeetingStatus"), ("field", "Subject"), ("display",)]  # written in memory before it's shown
    assert item.refused == [] and item.closed == [] and list(outlook.PROBLEMS) == []


def test_for_no_task_the_invite_has_no_subject(world):
    calls: list = []
    item = Invite(calls)
    world(item)
    outlook.new_invite("")
    assert item.written == {"MeetingStatus": 1} and calls == [("field", "MeetingStatus"), ("display",)] and item.refused == []


def test_an_invite_outlook_wont_show_is_closed_unsaved_and_said(world):
    item = Invite([], display_fails=True)
    world(item)
    with pytest.raises(outlook.OutlookError, match="didn't open the new meeting invite") as e:
        outlook.new_invite("Rigging plan")
    assert e.value.step == "opening the new meeting" and item.closed == [outlook.OL_DISCARD] and item.refused == []
    assert [p.step for p in outlook.PROBLEMS] == ["opening the new meeting (Display)"]


def test_an_invite_outlook_wont_make_is_said(world):
    class Refusing(App):
        def CreateItem(self, kind):  # noqa: N802
            raise RuntimeError("refused")

    world(None, Refusing(None))
    with pytest.raises(outlook.OutlookError, match="didn't make a new meeting") as e:
        outlook.new_invite("Rigging plan")
    assert e.value.step == "making a new meeting" and [p.step for p in outlook.PROBLEMS] == ["making a new meeting (CreateItem)"]


def test_with_outlook_closed_nothing_is_started(monkeypatch):
    """Never starting Outlook (decision 1149, as every read and T-mail): with no running Outlook and no window of it,
    ``connect`` says it isn't open, and neither Dispatch nor CreateItem is reached."""
    win32 = pytest.importorskip("win32com.client")
    monkeypatch.setattr(outlook, "PROBLEMS", deque(maxlen=20))
    started: list = []

    def no_outlook(name):
        raise RuntimeError("Operation unavailable")

    monkeypatch.setattr(win32, "GetActiveObject", no_outlook)
    monkeypatch.setattr(win32, "Dispatch", lambda name: started.append(name))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    for make in (lambda: outlook.new_invite("Rigging plan"), outlook.plain_email):
        with pytest.raises(outlook.OutlookError, match="Outlook isn't open") as e:
            make()
        assert e.value.step == "finding Outlook"
    assert started == []


# ================= the plain email (decision 1148) =================
def test_a_plain_email_is_shown_and_nothing_else(world):
    calls: list = []
    item = Mail(calls)
    app = world(item)
    outlook.plain_email()
    assert app.made == [outlook.OL_MAIL_ITEM] and calls == [("display",)] and item.closed == []
    assert list(outlook.PROBLEMS) == []


def test_a_plain_email_outlook_wont_show_is_closed_unsaved(world):
    item = Mail([], display_fails=True)
    world(item)
    with pytest.raises(outlook.OutlookError, match="didn't open the new email"):
        outlook.plain_email()
    assert item.closed == [outlook.OL_DISCARD]


# ================= in front (decisions 875 and 876, as every window DocRepo opens in Outlook) =================
@pytest.mark.parametrize("which", ["invite", "email"])
def test_outlook_comes_forward_before_display_and_is_brought_forward_after(monkeypatch, which):
    calls: list = []
    desk = FakeDesktop(calls)
    monkeypatch.setattr(foreground, "FRONT", desk)
    monkeypatch.setattr(outlook, "PROBLEMS", deque(maxlen=20))
    desk.add(MAIN, LEFT, LEFT, maximised=True)
    desk.add(INSPECTOR, LEFT, LEFT)
    window = Window(calls, INSPECTOR)
    item = Invite(calls, window) if which == "invite" else Mail(calls, window)
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (App(item), "GetActiveObject"))
    outlook.new_invite("Rigging plan") if which == "invite" else outlook.plain_email()
    allowed, shown = calls.index(("allow", OUTLOOK_PID)), calls.index(("display",))
    forward = next(n for n, c in enumerate(calls) if c[0] in ("move", "top", "set", "show"))
    assert allowed < shown < forward and desk.front == INSPECTOR and list(outlook.PROBLEMS) == []
    if which == "invite":
        assert item.refused == []


# ================= the code itself =================
def _function(name: str) -> str:
    text = (ROOT / "outlook.py").read_text(encoding="utf-8")
    node = next(f for f in ast.walk(ast.parse(text)) if isinstance(f, ast.FunctionDef) and f.name == name)
    return ast.get_source_segment(text, node) or ""


def test_neither_saves_sends_or_reads_anything_back():
    """Decisions 1148 and 1151, in the source: no Save, Send, PropertyAccessor or field read in either function; and the
    one Send in DocRepo is still Log progress's (``test_ask_update``'s scan)."""
    for name in ("plain_email", "new_invite"):
        body = _function(name)
        assert body, name
        for word in (".Save(", ".Send(", "PropertyAccessor", ".Body", "HTMLBody", ".To", "Recipients", ".Start", ".Location"):
            assert word not in body, (name, word)
    assert "item.Subject = subject" in _function("new_invite") and "Subject" not in _function("plain_email")
