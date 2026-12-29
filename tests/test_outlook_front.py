"""Release 5.198 (the design workspace's ``docs/mods/fixes-2026-11-20-plan.md``, decisions 875 to 877 and 879), without
Qt: Outlook let take the foreground before each window it shows and brought forward by DocRepo after it, onto the monitor
the pointer is on (a window on another monitor moved there, its size kept, a maximised one kept maximised; Outlook's main
window and Log progress's draft never moved); a step Windows refuses kept for the troubleshooting report, never raised; a
file Windows opens let come forward; and the try-out, which sends nothing without its yes. A made-up desktop
(``FakeDesktop``) stands in for Windows in every test (``foreground.FRONT``), so nothing here touches this computer's
desktop, and a fake Outlook for Outlook. Every name and address here is made up."""
from __future__ import annotations

import os
from collections import deque
from datetime import datetime
from types import SimpleNamespace

import pytest

from docrepo import conversations, foreground, opener, outlook
from docrepo.appbar import Box
from docrepo.foreground import SW_MAXIMIZE, SW_RESTORE
from docrepo.save import EmailItem

NOW = datetime(2026, 11, 20, 15, 30)
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
LEFT, RIGHT = Box(0, 0, 1920, 1040), Box(1920, 0, 3840, 1040)  # two monitors' work areas
OUTLOOK_PID, MAIN, INSPECTOR = 4242, 1001, 2002


class FakeDesktop:
    """Windows' desktop, made up: each window's work area, rectangle and state, the pointer's monitor and the window in
    front; every call that changes something kept in ``calls``, which the fake Outlook shares, so their order shows."""

    def __init__(self, calls: list) -> None:
        self.calls = calls
        self.windows: dict[int, dict] = {}
        self.captions: dict[str, int] = {}
        self.cursor = RIGHT
        self.front = 0
        self.allows = self.sets = self.attaches = True

    def add(self, hwnd: int, area: Box, rect: Box, minimised: bool = False, maximised: bool = False) -> None:
        self.windows[hwnd] = {"area": area, "rect": rect, "min": minimised, "max": maximised}

    def find(self, window_class: str, caption: str | None) -> int:
        assert window_class == outlook.OUTLOOK_WINDOW_CLASS
        return MAIN if caption is None else self.captions.get(caption, 0)

    def process_of(self, hwnd: int) -> int:
        return OUTLOOK_PID if hwnd else 0

    def allow(self, pid: int) -> bool:
        self.calls.append(("allow", pid))
        return self.allows

    def last_error(self) -> int:
        return 5

    def foreground_window(self) -> int:
        return self.front

    def is_minimised(self, hwnd: int) -> bool:
        return self.windows[hwnd]["min"]

    def is_maximised(self, hwnd: int) -> bool:
        return self.windows[hwnd]["max"]

    def show(self, hwnd: int, how: int) -> None:
        self.calls.append(("show", hwnd, how))
        w = self.windows[hwnd]
        if how == SW_RESTORE:
            if w["min"]:
                w["min"] = False  # back as it was, maximised or not
            else:
                w["max"] = False
        elif how == SW_MAXIMIZE:
            w["max"] = True  # on the monitor it's on

    def rect(self, hwnd: int) -> Box:
        return self.windows[hwnd]["rect"]

    def move(self, hwnd: int, box: Box) -> bool:
        self.calls.append(("move", hwnd, box))
        w = self.windows[hwnd]
        w["rect"], w["area"] = box, RIGHT if box.left >= RIGHT.left else LEFT
        return True

    def work_area_of(self, hwnd: int) -> Box | None:
        return self.windows[hwnd]["area"]

    def cursor_work_area(self) -> Box | None:
        return self.cursor

    def bring_to_top(self, hwnd: int) -> None:
        self.calls.append(("top", hwnd))

    def set_foreground(self, hwnd: int) -> bool:
        self.calls.append(("set", hwnd))
        if self.sets:
            self.front = hwnd
        return self.sets

    def attach_and_set(self, hwnd: int) -> bool:
        self.calls.append(("attach", hwnd))
        if self.attaches:
            self.front = hwnd
        return self.attaches


class Ole:
    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd

    def QueryInterface(self, iid):  # noqa: N802 - COM's names
        return SimpleNamespace(GetWindow=lambda: self.hwnd)


class Window:
    """An Inspector or Explorer: its handle through IOleWindow (``ole``), its caption, and Activate."""

    def __init__(self, calls: list, hwnd: int, ole: bool = True, caption: str = "Untitled - Message (HTML)") -> None:
        self.calls = calls
        self._oleobj_ = Ole(hwnd) if ole else None
        self.Caption = caption  # noqa: N815
        self.WordEditor = SimpleNamespace(Range=lambda a, b: SimpleNamespace(InsertBefore=lambda text: calls.append(("words",))))  # noqa: N815

    def Activate(self):  # noqa: N802
        self.calls.append(("activate",))


class Item:
    """A fake email: Display and Save are kept in the shared calls; its window is its Inspector."""

    def __init__(self, calls: list, window: Window, index: str = "") -> None:
        self.calls, self.window = calls, window
        self.ConversationIndex = index  # noqa: N815
        self.Subject, self.EntryID = "", "E1"  # noqa: N815
        self.Parent = SimpleNamespace(StoreID="S1")  # noqa: N815
        self.closed: list[int] = []

    @property
    def GetInspector(self):  # noqa: N802
        return self.window

    @property
    def To(self):  # noqa: N802
        raise AssertionError("DocRepo never reads To")

    @To.setter
    def To(self, value):  # noqa: N802
        self.calls.append(("to",))

    def Display(self):  # noqa: N802
        self.calls.append(("display",))

    def Save(self):  # noqa: N802
        self.calls.append(("save",))

    def Close(self, how):  # noqa: N802
        self.closed.append(how)

    def ReplyAll(self):  # noqa: N802
        return Item(self.calls, self.window, self.ConversationIndex + "8000000001")


@pytest.fixture
def world(monkeypatch):
    """The made-up desktop as the seam (every test here sets it), a fake Outlook, and a fresh list of problems."""
    calls: list = []
    desk = FakeDesktop(calls)
    monkeypatch.setattr(foreground, "FRONT", desk)
    monkeypatch.setattr(outlook, "PROBLEMS", deque(maxlen=20))
    index = conversations.new_index(NOW, GUID)
    item = Item(calls, Window(calls, INSPECTOR), index)
    app = SimpleNamespace(CreateItem=lambda kind: item, Session=SimpleNamespace(GetItemFromID=lambda *ids: item))
    monkeypatch.setattr(outlook, "connect", lambda: (app, "GetActiveObject"))
    desk.add(MAIN, LEFT, Box(0, 0, 1920, 1040), maximised=True)
    desk.add(INSPECTOR, LEFT, Box(100, 50, 1100, 850))
    return SimpleNamespace(calls=calls, desk=desk, item=item, app=app)


def problems() -> list[str]:
    return [f"{p.step}: {p.detail}" for p in outlook.PROBLEMS]


# ================= the guard: nothing without Windows' own desktop =================
def test_offscreen_and_without_qt_nothing_reaches_windows(monkeypatch):
    monkeypatch.setattr(foreground, "FRONT", None)
    assert foreground.desktop() is None and not foreground._on_windows()  # the fast run, and the Qt tests offscreen
    calls: list = []
    item = Item(calls, Window(calls, INSPECTOR), conversations.new_index(NOW, GUID))
    monkeypatch.setattr(outlook, "connect", lambda: (SimpleNamespace(CreateItem=lambda kind: item), "GetActiveObject"))
    outlook.new_t_mail(NOW)
    assert calls == [("display",)]  # no grant, no handle, nothing brought forward


def test_the_seam_takes_every_call(world):
    assert foreground.desktop() is world.desk


# ================= New T-mail, Ask for an update, Reply all, Open in Outlook (decisions 875 and 876) =================
def _forward(calls: list) -> int:
    """Where DocRepo's own bring-forward starts in the calls: its first move, top or set."""
    return next(n for n, c in enumerate(calls) if c[0] in ("move", "top", "set", "show"))


def test_new_t_mail_lets_outlook_forward_before_display_and_brings_it_forward_after(world):
    opened = outlook.new_t_mail(NOW)
    assert opened.how == "made"
    calls = world.calls
    assert calls.index(("allow", OUTLOOK_PID)) < calls.index(("display",)) < _forward(calls)
    assert world.desk.front == INSPECTOR and problems() == []


def test_a_window_on_another_monitor_comes_onto_the_pointers_keeping_its_size(world):
    outlook.new_t_mail(NOW)
    moved = [c for c in world.calls if c[0] == "move"]
    assert moved == [("move", INSPECTOR, Box(2020, 50, 3020, 850))]  # as far from the top left, the same size
    assert world.desk.windows[INSPECTOR]["area"] == RIGHT


def test_a_window_on_the_pointers_monitor_isnt_moved(world):
    world.desk.cursor = LEFT
    outlook.new_t_mail(NOW)
    assert not [c for c in world.calls if c[0] == "move"] and world.desk.front == INSPECTOR


def test_a_maximised_window_is_maximised_on_the_pointers_monitor(world):
    world.desk.add(INSPECTOR, LEFT, Box(200, 100, 1400, 900), maximised=True)
    outlook.new_t_mail(NOW)
    steps = [c for c in world.calls if c[0] in ("show", "move")]
    assert steps == [("show", INSPECTOR, SW_RESTORE), ("move", INSPECTOR, Box(2120, 100, 3320, 900)), ("show", INSPECTOR, SW_MAXIMIZE)]
    assert world.desk.windows[INSPECTOR]["max"] and world.desk.windows[INSPECTOR]["area"] == RIGHT


def test_a_minimised_window_is_restored_and_one_too_big_shrinks_to_fit(world):
    world.desk.add(INSPECTOR, LEFT, Box(0, 0, 2400, 1200), minimised=True)
    outlook.new_t_mail(NOW)
    assert ("show", INSPECTOR, SW_RESTORE) in world.calls
    assert [c for c in world.calls if c[0] == "move"] == [("move", INSPECTOR, Box(1920, 0, 3840, 1040))]


def test_ask_for_update_is_brought_forward_after_the_words_and_its_events_stay_as_they_were(world):
    world.item.ConversationIndex = ""  # Outlook gives none at first, so it's saved for one
    asked = outlook.ask_t_mail(NOW, ["mike.ortiz@example.com"], "Rigging plan: where does it stand?", "Hi Mike,")
    assert asked.words == "editor"
    calls = world.calls
    item_steps = [c[0] for c in calls if c[0] in ("to", "display", "words", "save")]
    assert item_steps == ["to", "display", "words", "save"]  # as test_ask_update pins: the foreground isn't the email's
    assert calls.index(("allow", OUTLOOK_PID)) < calls.index(("display",))
    assert calls.index(("save",)) < _forward(calls)  # the owner lands in the finished email


def test_reply_all_and_open_in_outlook_come_forward_too(world, tmp_path):
    outlook.reply_all("E1", "S1", None)
    calls = list(world.calls)
    assert calls.index(("allow", OUTLOOK_PID)) < calls.index(("display",)) < _forward(calls)
    world.calls.clear()
    world.desk.front = 0
    world.desk.add(INSPECTOR, LEFT, Box(100, 50, 1100, 850))
    assert outlook.show_email("E1", "S1")
    assert world.calls.index(("allow", OUTLOOK_PID)) < world.calls.index(("display",)) < _forward(world.calls)
    assert world.desk.front == INSPECTOR and world.desk.windows[INSPECTOR]["area"] == RIGHT


def test_a_window_already_in_front_is_left_alone(world):
    world.desk.front = INSPECTOR
    world.desk.cursor = LEFT
    outlook.new_t_mail(NOW)
    assert not [c for c in world.calls if c[0] in ("top", "set", "attach", "move")]


def test_the_caption_finds_a_window_ioleowindow_wont_give(world):
    world.item.window = Window(world.calls, 0, ole=False, caption="Untitled - Message (HTML)")
    world.desk.captions["Untitled - Message (HTML)"] = INSPECTOR
    assert foreground.window_of(world.item.window, outlook.OUTLOOK_WINDOW_CLASS, world.desk) == (INSPECTOR, "caption")
    outlook.new_t_mail(NOW)
    assert world.desk.front == INSPECTOR


def test_a_missing_handle_is_kept_as_a_problem_not_raised(world):
    world.item.window = Window(world.calls, 0, ole=False, caption="")
    opened = outlook.new_t_mail(NOW)  # the email is open all the same
    assert opened.how == "made" and ("display",) in world.calls
    assert any("bringing Outlook's window to the front (New T-mail)" in p and "no handle" in p for p in problems())


def test_a_refused_grant_and_a_refused_foreground_are_kept_not_raised(world):
    world.desk.allows = world.desk.sets = world.desk.attaches = False
    outlook.new_t_mail(NOW)
    said = problems()
    assert any("letting Outlook come to the front (New T-mail)" in p and "error 5" in p for p in said)
    assert any("Windows kept another window in front" in p for p in said)
    assert [c[0] for c in world.calls if c[0] in ("set", "attach")] == ["set", "attach"]  # 771's fallback only after a refusal


def test_without_outlooks_window_there_is_nothing_to_let_forward(world, monkeypatch):
    monkeypatch.setattr(world.desk, "process_of", lambda hwnd: 0)
    outlook.new_t_mail(NOW)
    assert not [c for c in world.calls if c[0] == "allow"] and any("no process" in p for p in problems())


# ================= Log progress's draft: brought forward, never moved (decision 876) =================
def test_the_draft_brought_back_is_never_moved(world):
    draft = outlook.FrontDraft(world.item, False, "RE: Crane quote", "", "E1", "S1", None)
    assert outlook.show_draft(draft)
    assert ("activate",) in world.calls and world.desk.front == INSPECTOR
    assert not [c for c in world.calls if c[0] == "move"] and world.calls.index(("allow", OUTLOOK_PID)) < world.calls.index(("activate",))


def test_outlooks_main_window_comes_forward_for_an_inline_reply_and_isnt_moved(world):
    explorer = Window(world.calls, MAIN, caption="Inbox - Outlook")
    world.app.ActiveExplorer = lambda: explorer
    draft = outlook.FrontDraft(world.item, True, "RE: Crane quote", "", "E1", "S1", None)
    assert outlook.show_draft(draft)
    assert world.desk.front == MAIN and world.desk.windows[MAIN]["max"]
    assert not [c for c in world.calls if c[0] in ("move", "show")]


# ================= the fitting itself =================
def test_fit_keeps_its_place_and_size_and_stays_inside():
    assert foreground.fit(Box(100, 50, 1100, 850), LEFT, RIGHT) == Box(2020, 50, 3020, 850)
    assert foreground.fit(Box(1500, 700, 2100, 1100), LEFT, RIGHT) == Box(3240, 640, 3840, 1040)  # kept inside
    assert foreground.fit(Box(0, 0, 800, 600), None, RIGHT) == Box(2480, 220, 3280, 820)  # centred when its own isn't known


def test_target_none_never_moves(world):
    brought = foreground.bring_forward(INSPECTOR, world.desk, None)
    assert brought == foreground.Brought(True, "set") and not [c for c in world.calls if c[0] == "move"]


@pytest.mark.skipif(os.name != "nt", reason="the window you were in is Windows'")
def test_the_wheels_monitor_comes_from_the_moved_helper(monkeypatch):
    """``selection.monitor_of`` keeps its rule (no monitor for the desktop or the taskbar); Windows' calls are
    ``foreground.monitor_of``'s now. Made-up answers: nothing is asked of this computer's desktop."""
    from docrepo import selection

    monkeypatch.setattr(selection, "_monitor_box", lambda hwnd: Box(1920, 0, 3840, 1080))
    monkeypatch.setattr(selection, "_class_name", lambda hwnd: "rctrl_renwnd32")
    assert selection.monitor_of(77) == (1920, 0) and selection.monitor_of(0) is None
    monkeypatch.setattr(selection, "_class_name", lambda hwnd: "Shell_TrayWnd")
    assert selection.monitor_of(77) is None


# ================= files Windows opens (decision 877) =================
def test_a_file_windows_opens_is_let_come_forward_first(world, tmp_path):
    started: list = []
    path = tmp_path / "Crane quote.msg"
    assert opener.start(str(path), lambda p: world.calls.append(("start", p)), exists=lambda p: True) is None
    assert world.calls == [("allow", foreground.ASFW_ANY), ("start", str(path))]
    world.desk.allows = False
    assert opener.start(str(path), started.append, exists=lambda p: True) is None  # a refusal is only logged
    assert started == [str(path)]


def test_without_the_desktop_a_file_still_opens(monkeypatch, tmp_path):
    monkeypatch.setattr(foreground, "FRONT", None)
    started: list = []
    assert opener.start(str(tmp_path / "Lift plan.pdf"), started.append, exists=lambda p: True) is None
    assert started == [str(tmp_path / "Lift plan.pdf")]


# ================= outlook-try (decision 879) =================
@pytest.fixture
def tried(world, monkeypatch):
    """The try-out's world: the blank draft on the left monitor, the pointer on the right; a reply in the reading pane."""
    world.desk.add(INSPECTOR, LEFT, Box(100, 50, 1100, 850))
    sent: list = []
    monkeypatch.setattr(outlook, "send_draft", lambda draft, wait=None, say=None: sent.append(draft.subject) or (say and say("sent")))
    monkeypatch.setattr(outlook, "show_draft", lambda draft: True)
    world.sent = sent
    world.asked = []

    def reply(to: str = "Me <me@example.com>"):
        copy = EmailItem(subject="RE: Crane quote", sender="", sent="", to=to, body="")
        return outlook.FrontDraft(object(), True, "RE: Crane quote", "", "D2", "S1", copy)

    world.reply = reply
    return world


def _try(world, answer: str = "yes", clicked: bool = True) -> str:
    def click(run):
        if clicked:
            run()
        return clicked

    def ask(question: str) -> str:
        world.asked.append(question)
        return answer

    return outlook.try_out(world.desk, click, ask, lambda s: None, me="me@example.com")


def test_the_try_out_measures_the_blank_draft_and_closes_it_unsaved(tried, monkeypatch):
    monkeypatch.setattr(outlook, "front_draft", lambda scratch: None)
    text = _try(tried)
    assert "by itself: behind, on another monitor" in text
    assert "DocRepo brought it forward: set, moved onto the pointer’s monitor" in text
    assert "after: in front, on the pointer’s monitor" in text and "its window found by IOleWindow" in text
    assert tried.item.closed == [outlook.OL_DISCARD] and ("save",) not in tried.calls  # never saved
    assert "no reply is open in Outlook's reading pane: nothing sent" in text and tried.sent == [] and tried.asked == []


def test_the_try_out_sends_a_reply_to_yourself_only_on_yes(tried, monkeypatch):
    monkeypatch.setattr(outlook, "front_draft", lambda scratch: tried.reply())
    text = _try(tried, answer="no")
    assert tried.sent == [] and "not sent: the answer wasn't yes" in text
    assert "to you alone" in tried.asked[0] and "RE: Crane quote" in tried.asked[0]  # the question shows the subject
    text = _try(tried, answer="yes")
    assert tried.sent == ["RE: Crane quote"] and "yes, on the command line" in text and ": sent" in text
    assert "Crane quote" not in text and "@" not in text  # the report names no subject and no address


def test_the_try_out_never_sends_a_reply_to_someone_else(tried, monkeypatch):
    monkeypatch.setattr(outlook, "front_draft", lambda scratch: tried.reply("Mike Ortiz <mike.ortiz@example.com>; Me <me@example.com>"))
    text = _try(tried, answer="yes")
    assert tried.sent == [] and tried.asked == [] and "isn't you alone" in text


def test_the_try_out_says_so_when_its_window_is_closed_unclicked(tried, monkeypatch):
    monkeypatch.setattr(outlook, "front_draft", lambda scratch: None)
    text = _try(tried, clicked=False)
    assert "not tried" in text and ("display",) not in tried.calls


def test_the_try_out_never_sends_a_reply_with_someone_else_in_cc_or_bcc(tried, monkeypatch):
    """Release 5.325: only To was looked at, while the hard rules say never to anyone but the owner."""
    from docrepo.save import Recipient

    draft = tried.reply()
    draft.copy.recipients = [Recipient("Me", "to", "me@example.com", "smtp"), Recipient("Tom", "bcc", "tom@example.com", "smtp")]
    monkeypatch.setattr(outlook, "front_draft", lambda scratch: draft)
    assert "someone else is in its Cc or Bcc: not sent" in _try(tried) and tried.sent == [] and tried.asked == []
    draft.copy.recipients[1] = Recipient("Me", "cc", "ME@example.com", "smtp")
    _try(tried)
    assert tried.sent == ["RE: Crane quote"]
