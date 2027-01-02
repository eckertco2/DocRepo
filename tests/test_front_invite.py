"""Release 5.345, the meeting in front in Outlook that Log progress opens on (the design workspace's docs/mods/log-invite-plan.md,
decisions 1761, 1762, 1764 and 1779), with a made-up Outlook whose meeting refuses, loudly, everything DocRepo may never ask of
one. Every meeting and name here is made up."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from docrepo import outlook
from docrepo.meeting_log import Meeting

#: Never asked of a meeting: its people, its text, and anything that saves, sends, answers or changes it.
NEVER = ("Save", "SaveAs", "Copy", "Send", "Recipients", "Body", "HTMLBody", "RTFBody", "RequiredAttendees", "OptionalAttendees",
         "Resources", "Organizer", "Respond", "Delete", "Display", "Move", "ForwardAsVcal", "PropertyAccessor", "SenderName",
         "SenderEmailAddress", "To", "CC", "EntryID", "Close")
READ = {"Subject", "Start", "End", "AllDayEvent", "Location", "MeetingStatus", "Class", "MessageClass", "GetAssociatedAppointment"}
START, END = datetime(2026, 10, 15, 10, 0), datetime(2026, 10, 15, 11, 0)
SHOWN = Meeting("Lift plan review", START, END, False, "Control room")


class Broken(BaseException):
    pass


class Guarded:
    """An item that gives its fields, keeps what was asked, and stops the test at anything but a field in ``READ``, or any writing:
    Outlook's appointment has no ``Sent``, and the rest was never approved."""

    def __init__(self, **fields) -> None:
        object.__setattr__(self, "fields", fields)
        object.__setattr__(self, "asked", [])

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in NEVER or name not in READ:
            raise Broken(name)
        self.asked.append(name)
        if name not in self.fields:
            raise AttributeError(name)
        value = self.fields[name]
        if isinstance(value, Exception):
            raise value
        return value

    def __setattr__(self, name, value):
        raise Broken(f"wrote {name}")


def appointment(status: int = 1, **more) -> Guarded:
    return Guarded(**{"Class": 26, "MeetingStatus": status, "Subject": "Lift plan review", "Start": START, "End": END,
                      "AllDayEvent": False, "Location": "Control room", **more})


def request(inside, kind: str = "IPM.Schedule.Meeting.Request", **more) -> Guarded:
    def associated(add):
        assert add is False, "True adds it to the calendar"
        return inside

    return Guarded(**{"Class": 53, "MessageClass": kind, "Subject": "Lift plan review", "GetAssociatedAppointment": associated, **more})


class Window:
    """An item's own window; closed, it refuses."""

    Class = 35

    def __init__(self, item) -> None:
        self.item, self.closed, self.activated = item, False, 0

    @property
    def CurrentItem(self):  # noqa: N802 - Outlook's name
        if self.closed:
            raise RuntimeError("the window is gone")
        return self.item

    def Activate(self):  # noqa: N802
        self.activated += 1


@pytest.fixture
def front(monkeypatch):
    """Put an item in front, in its own window."""
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)

    def put(item, window=None):
        w = window or Window(item)
        app = SimpleNamespace(ActiveWindow=lambda: w, ActiveExplorer=lambda: pytest.fail("a list or the reading pane was looked at"))
        monkeypatch.setattr(outlook, "connect", lambda quiet=False: (app, "running"))
        return w

    return put


# ---- an invite being written (decision 1761) ----
def test_an_invite_being_written_is_found_with_its_own_fields_only(front):
    item = appointment()
    window = front(item)
    got = outlook.front_invite()
    assert got.meeting == SHOWN and got.item is item and got.window is window and not got.received
    assert set(item.asked) <= READ


def test_a_cancelled_or_uninvited_one_says_why(front):
    front(appointment(0))
    with pytest.raises(outlook.NotToLog, match="nobody invited"):
        outlook.front_invite()
    for status in (5, 7):
        front(appointment(status))
        with pytest.raises(outlook.NotToLog, match="cancelled"):
            outlook.front_invite()


def test_an_email_and_a_contact_arent(front):
    for item in (Guarded(Class=43, Subject="Crane booking"), Guarded(Class=40)):
        front(item)
        assert outlook.front_invite() is None


def test_the_reading_pane_and_a_list_are_never_looked_at(front):
    front(None, SimpleNamespace(Class=34))
    assert outlook.front_invite() is None


def test_no_window_in_front_or_no_outlook(front, monkeypatch):
    def refused():
        raise RuntimeError("no window")

    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (SimpleNamespace(ActiveWindow=refused), "running"))
    assert outlook.front_invite() is None
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    assert outlook.front_invite() is None


def test_an_all_day_one_and_a_field_refused(front):
    front(appointment(AllDayEvent=True, Start=datetime(2026, 10, 15), End=datetime(2026, 10, 16), Location=RuntimeError("no")))
    got = outlook.front_invite().meeting
    assert got.all_day and got.at == "2026-10-15" and got.place == ""


# ---- Enter (decision 1764) ----
def test_enter_reads_it_again(front):
    item = appointment()
    window = front(item)
    invite = outlook.front_invite()
    assert outlook.invite_now(invite) == (SHOWN, "open")
    item.fields["Start"] = datetime(2026, 10, 16, 14, 0)
    now, how = outlook.invite_now(invite)
    assert how == "open" and now.start.day == 16 and not now.same_time(invite.meeting)
    item.fields["Start"] = RuntimeError("busy")
    assert outlook.invite_now(invite) == (None, "unread")
    window.closed = True
    assert outlook.invite_now(invite) == (None, "gone")


def test_it_comes_back_to_the_front_by_its_window(front, monkeypatch):
    calls = []
    monkeypatch.setattr(outlook, "allow_outlook", lambda step: calls.append("allow"))
    monkeypatch.setattr(outlook, "to_front", lambda window, step, move=True: calls.append(("front", move)))
    window = front(appointment())
    assert outlook.show_invite(outlook.front_invite()) is True
    assert window.activated == 1 and calls == ["allow", ("front", False)]


# ---- a received one (decision 1779) ----
def test_a_received_meeting_opened_from_the_calendar(front):
    item = appointment(3)
    front(item)
    got = outlook.front_invite()
    assert got.received and got.meeting == SHOWN and got.request is None and set(item.asked) <= READ


def test_a_request_opened_from_the_inbox_without_adding_it_to_the_calendar(front):
    inside = appointment(3)
    item = request(inside)
    front(item)
    got = outlook.front_invite()
    assert got.received and got.meeting == SHOWN and got.item is inside and got.request is item
    assert outlook.invite_now(got) == (SHOWN, "open")
    assert set(item.asked) | set(inside.asked) <= READ


def test_a_request_with_no_time_keeps_its_subject(front):
    front(request(None))
    got = outlook.front_invite()
    assert got.received and got.meeting == Meeting("Lift plan review")
    front(request(None, GetAssociatedAppointment=RuntimeError("refused")))
    assert outlook.front_invite().meeting.start is None


@pytest.mark.parametrize("kind", ["IPM.Schedule.Meeting.Resp.Pos", "IPM.Schedule.Meeting.Canceled", ""])
def test_an_answer_and_a_cancellation_arent_a_request(front, kind):
    front(request(pytest.fail, kind))
    assert outlook.front_invite() is None


def test_a_request_since_cancelled_says_so(front):
    front(request(appointment(7)))
    with pytest.raises(outlook.NotToLog, match="cancelled"):
        outlook.front_invite()


# ---- nothing but an email is sent (decision 1762) ----
@pytest.mark.parametrize("kind", [26, 53, None])
def test_the_one_send_refuses_anything_but_an_email(kind):
    item = SimpleNamespace(Class=kind, Send=lambda: pytest.fail("sent"))
    with pytest.raises(outlook.OutlookError, match="only emails"):
        outlook.send_draft(outlook.FrontDraft(item, False, "Lift plan review", "", "", "", None))


def test_one_cancelled_since_says_so_at_enter(front):
    for status, item in ((5, appointment()), (7, appointment(3)), (7, None)):
        inside = item or appointment(3)
        front(inside if item is not None else request(inside))
        invite = outlook.front_invite()
        inside.fields["MeetingStatus"] = status
        assert outlook.invite_now(invite) == (None, "cancelled")


def test_only_invite_try_sends_anything_but_an_email():
    """``send_draft``'s ``kind`` is ``invite_try.py``'s alone."""
    import ast
    from pathlib import Path

    given = set()
    for path in Path(outlook.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "send_draft":
                if len(node.args) > 3 or any(k.arg in ("kind", None) for k in node.keywords) or any(isinstance(a, ast.Starred) for a in node.args):
                    given.add(path.name)
    assert given == {"invite_try.py"}
