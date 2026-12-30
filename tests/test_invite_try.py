"""Release 5.332, ``python -m docrepo invite-try`` (the design workspace's ``docs/mods/log-progress-outlook-plan.md``, decision
1633), for the corporate computer only: here Outlook, Word and Windows are fakes, and nothing is opened or sent. Each check, a
refusal at each step, no send without a typed yes or with anyone but the owner on it, nothing saved, and never a name, a
subject or an address in the report. Made-up people only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types
from datetime import datetime

import pytest

import msg_builder
from docrepo import cli, invite_try, msg, outlook
from docrepo.save import EmailItem, Recipient

ME = "owner@example.com"
NOW = datetime(2026, 12, 29, 14, 10)
PRIVATE = (ME, "example.com", "Sam", invite_try.OPTIONAL, "1229-141000", "14:10")


class ComError(Exception):
    pass


def refuse(*_a, **_k):
    raise ComError(-2147467260, "Sam Lee said no")  # 0x80004004


class Invite:
    Class = 26

    def __init__(self, world, kind: int) -> None:
        self.world, self.kind = world, kind
        self.EntryID, self.Saved, self.Start, self.Duration = "", False, 1, 30
        self.RequiredAttendees = self.OptionalAttendees = self.Resources = ""
        self.MeetingStatus = self.RecurrenceState = 0
        self.IsRecurring = False
        self.MessageClass = "IPM.Appointment"
        self.shown = self.closed = self.resolved = False
        self.GetInspector = types.SimpleNamespace(Class=35, WordEditor=world.doc)

    @property
    def Recipients(self):  # noqa: N802
        rows = rows_of(self)
        return types.SimpleNamespace(Count=len(rows), ResolveAll=self.resolve, Item=lambda n: types.SimpleNamespace(Type={"to": 1, "cc": 2, "bcc": 3}[rows[n - 1].kind]))

    def resolve(self) -> bool:
        if self.world.refuses == "ResolveAll":
            refuse()
        assert not self.shown  # before the window opens
        self.resolved = True
        return True

    def GetRecurrencePattern(self):  # noqa: N802
        self.IsRecurring, self.RecurrenceState = True, 1
        return types.SimpleNamespace()

    def Display(self) -> None:  # noqa: N802
        if self.world.refuses == "Display":
            refuse()
        self.shown = True
        self.world.windows += 1

    def Close(self, how) -> None:  # noqa: N802
        assert how == outlook.OL_DISCARD
        self.closed = True

    def Save(self) -> None:  # noqa: N802
        raise AssertionError("an invite was saved")

    def Send(self) -> None:  # noqa: N802
        if self.world.refuses == "Send":
            refuse()
        self.world.sent.append((self.Subject, [r.address for r in rows_of(self)]))
        self.world.windows -= 1
        if self.world.stop_in_send:
            raise KeyboardInterrupt
        for folder, name in ((9, "IPM.Appointment"), (5, "IPM.Schedule.Meeting.Request"), (6, "IPM.Schedule.Meeting.Request")):
            if folder in self.world.arrives and not (folder == 9 and self.kind == 9):
                got = Invite(self.world, folder)
                got.Subject, got.MessageClass, got.RequiredAttendees, got.Start = self.Subject, name, self.RequiredAttendees, self.Start
                got.EntryID, got.MeetingStatus = "E1", 1
                got.IsRecurring, got.resolved = self.IsRecurring, True
                self.world.folders[folder].append(got)


def rows_of(item) -> list[Recipient]:
    """Who's on it: a name has no address until Outlook has matched it."""
    out = [Recipient("Sam Lee", kind, a if item.resolved else "", "smtp" if item.resolved else "") for kind, a in (("to", item.RequiredAttendees), ("cc", item.OptionalAttendees), ("bcc", item.Resources)) if a]
    return out + [Recipient("Sam Lee", "to", a, "smtp") for a in item.world.added]


class Items:
    def __init__(self, world, folder: int) -> None:
        self.world, self.folder, self.sorted, self.IncludeRecurrences = world, folder, False, False

    def Sort(self, by) -> None:  # noqa: N802
        self.sorted = True

    def Restrict(self, words: str):  # noqa: N802
        if self.world.refuses == "Restrict":
            refuse()
        assert words.startswith("[Subject] = 'DocRepo invite-try 1229-141000 ")  # only ever its own
        subject = words.split("'")[1]
        found = iter([x for x in self.world.folders[self.folder] if x.Subject == subject])
        return types.SimpleNamespace(GetFirst=lambda: next(found, None), GetNext=lambda: next(found, None))


class Doc:
    """Word, the email's editor: enough to count its tables, breaks and paragraphs."""

    def __init__(self) -> None:
        self.text, self.tables = "\r", 0
        self.Range = lambda a, b: types.SimpleNamespace(InsertBefore=self.insert)

    def insert(self, words: str) -> None:
        self.text = words + self.text

    @property
    def Tables(self):  # noqa: N802
        return types.SimpleNamespace(Count=self.tables, Add=lambda where, r, c: setattr(self, "tables", self.tables + 1))

    @property
    def Content(self):  # noqa: N802
        return types.SimpleNamespace(Text=self.text)

    @property
    def Paragraphs(self):  # noqa: N802
        return types.SimpleNamespace(Count=self.text.count("\r"))


class World:
    def __init__(self, tmp_path) -> None:
        self.made, self.sent, self.windows, self.added, self.refuses = [], [], 1, [], ""
        self.folders = {5: [], 6: [], 9: []}
        self.arrives = {5, 6, 9}
        self.doc, self.link, self.copies = Doc(), "", 0
        self.answers: list[str] = []
        self.asked: list[str] = []
        self.told: list[str] = []
        self.time = 0.0
        self.stop_in_send = False
        self.cleared = 0
        self.on_wait = lambda seconds: None
        self.on_ask = lambda words: None
        self.scratch = tmp_path / "scratch.msg"
        self.app = types.SimpleNamespace(
            Version="16.0.1", CreateItem=self.create, Session=types.SimpleNamespace(
                GetDefaultFolder=lambda n: types.SimpleNamespace(Items=Items(self, n))))

    @property
    def Count(self) -> int:  # noqa: N802
        return self.windows

    def create(self, kind: int):
        if self.refuses == "CreateItem":
            refuse()
        item = Invite(self, kind)
        self.made.append(item)
        return item

    def copy(self, app, item, scratch) -> EmailItem:
        self.copies += 1
        if self.refuses == "copy":
            refuse()
        email = EmailItem(subject=item.Subject, sender="Sam Lee", sent="", to="Sam Lee", body=self.link)
        email.recipients = rows_of(item)
        return email

    def save(self, app, item, scratch, steps=None) -> None:
        scratch.write_bytes(msg_builder.build(msg_builder.FakeEmail(flags=0x21, message_class=item.MessageClass)))

    def ask(self, words: str) -> str:
        self.asked.append(words)
        self.on_ask(words)
        return self.answers.pop(0) if self.answers else ""

    def clear(self) -> None:
        self.cleared += 1

    def wait(self, seconds: float) -> None:
        self.time += seconds
        self.on_wait(seconds)


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path)
    w.app.Inspectors = w
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (w.app, "GetActiveObject"))
    monkeypatch.setattr(outlook, "copy_whole", w.copy)
    monkeypatch.setattr(outlook, "save_whole", w.save)
    return w


def run(w, *checks, **kw) -> str:
    text = invite_try.run(checks, invite_try.Tools(**{
        "ask": w.ask, "tell": w.told.append, "wait": w.wait, "scratch": w.scratch, "clear": w.clear, "me": ME, "clock": lambda: w.time, "now": lambda: NOW, **kw}))
    assert w.cleared == 1
    w.cleared = 0
    for words in PRIVATE:
        assert words not in text, words
    assert all(x.closed for x in w.made if x.Subject not in [s for s, _ in w.sent])  # what isn't sent is closed, unsaved
    return text


def test_1_a_new_invite_is_read_and_closed_never_saved(world):
    text = run(world, 1)
    assert "Its class: 26; its window's: 35; its status: 1" in text and "Its EntryID is empty: yes" in text
    assert "The copy: read; 1 as To, 0 as Cc, 0 as Bcc" in text and "after it's closed: 0" in text
    assert world.sent == [] and world.asked == [] and "yours to delete" not in text


def test_2_the_kinds_of_an_optional_person_and_a_room(world):
    text = run(world, 2)
    assert "1 as To, 1 as Cc, 1 as Bcc" in text and "Outlook's own kinds, in order: 1, 2, 3" in text
    assert world.sent == [] and not world.made[0].shown


def test_3_what_is_typed_is_read_before_the_box_is_left(world):
    def typed(seconds):
        if seconds == invite_try.TYPING_SECONDS and len(world.told) == 2:
            world.made[0].RequiredAttendees = "sam.lee@example.com"
        elif seconds == invite_try.TYPING_SECONDS:
            world.made[0].Start = 2

    world.on_wait = typed
    text = run(world, 3)
    assert "Required, the cursor still in it: Outlook has 1 people; its start changed: no" in text
    assert "Start time, the cursor still in it: Outlook has 1 people; its start changed: yes" in text
    assert "Both boxes left, the copy: read; 1 as To" in text and world.sent == []


def test_5_sent_to_the_owner_at_a_typed_yes(world):
    world.answers = ["yes", "n"]
    text = run(world, 5)
    assert world.sent == [("DocRepo invite-try 1229-141000 5", [ME])]
    assert "yours alone: yes" in text and "Sending it: worked" in text and "Its window closed by itself: yes" in text
    assert "On the calendar: there" in text and "IPM.Schedule.Meeting.Request; flags 0x21; from you: yes" in text
    assert "yours to delete" in text


@pytest.mark.parametrize("answer", ["", "y", "no", "yes please"])
def test_no_send_without_the_word_yes(world, answer):
    world.answers = [answer]
    assert "Not sent: you didn't type yes" in run(world, 5) and world.sent == []


def test_the_address_is_on_the_screen_before_the_yes_and_never_in_the_report(world):
    world.answers = ["no"]
    text = run(world, 5)
    [asked] = world.asked
    assert ME in asked and "Don't click or type in the invite" in asked and ME not in text


@pytest.mark.parametrize("sends", [4, 5, 6, 7])
def test_none_that_sends_runs_with_the_one_typed_in(world, sends, capsys):
    with pytest.raises(ValueError, match="You type in check 3's invite"):
        invite_try.run([3, sends], None)
    assert world.made == [] and cli.main(["invite-try", "3", str(sends)]) == 1
    assert "can't run with one that sends (4, 5, 6 and 7)" in capsys.readouterr().err
    assert invite_try.refusal([1, 2, 3, 8, 9, 10]) == "" and invite_try.refusal([4, 5, 6, 7]) == ""


def test_names_are_matched_to_addresses_first(world):
    """Without it the copy has a name with no address, and nothing would ever be sent."""
    world.answers = ["yes", "n"]
    assert "Outlook matched everyone on it to an address: yes" in run(world, 5) and len(world.sent) == 1
    world.refuses, world.answers = "ResolveAll", ["yes"]
    text = run(world, 5)
    assert "Matching everyone on it to an address: failed: 0x80004004" in text and "yours alone: no" in text and len(world.sent) == 1


def test_ctrl_c_gives_the_report_so_far_and_closes_what_is_open(world):
    def stop(words):
        raise KeyboardInterrupt

    world.on_ask = stop
    text = run(world, 1, 5, 9)
    assert "## 1." in text and "## 5." in text and "## 9." not in text and "Stopped here by you" in text
    assert world.sent == [] and "yours to delete" not in text and all(x.closed for x in world.made)


def test_ctrl_c_after_a_send_or_in_it_still_says_what_is_left_to_delete(world):
    def stop(words):
        if "Did Outlook show" in words:
            raise KeyboardInterrupt

    world.on_ask, world.answers = stop, ["yes"]
    text = run(world, 5, 6)
    assert len(world.sent) == 1 and "yours to delete" in text and "## 6." not in text
    world.stop_in_send, world.answers = True, ["yes"]
    text = run(world, 5)
    assert "Stopped here by you" in text and "yours to delete" in text


def test_outlooks_own_words_stay_off_the_console(world, capsys):
    """A refusal is logged with what Outlook said, which can name someone; ``invite-try`` has no log, so Python would print it."""
    import logging

    heard = []

    class Heard(logging.Handler):
        def emit(self, record) -> None:
            heard.append(record.getMessage())

    root, handler = logging.getLogger(), Heard()
    root.addHandler(handler)
    try:
        world.refuses, world.answers = "Send", ["yes"]
        run(world, 5)
        assert heard == []
        outlook.record_problem("a made-up step", ComError(1, "Sam Lee said no"))
        assert len(heard) == 1  # the log is itself again
    finally:
        root.removeHandler(handler)
    out = capsys.readouterr()
    assert "Sam" not in out.out + out.err


def test_its_scratch_file_is_its_own_and_emptied_whatever_happens(world, tmp_path, monkeypatch):
    from docrepo.safe_fs import SafeFS, WriteRefused

    fs = SafeFS([tmp_path])
    other, mine = tmp_path / outlook.COPY_FILE, tmp_path / invite_try.SCRATCH
    assert mine != other
    fs.makedirs(mine.parent)
    fs.empty_invite_copy(mine)
    assert not mine.exists()  # nothing made when there's none
    other.write_bytes(b"the app's")
    world.scratch = mine

    def tools(**kw):
        return invite_try.Tools(**{"ask": world.ask, "tell": world.told.append, "wait": world.wait, "scratch": mine, "me": ME,
                                   "clear": lambda: fs.empty_invite_copy(mine), "clock": lambda: world.time, "now": lambda: NOW, **kw})

    world.answers = ["yes", "n"]
    invite_try.run([5], tools())
    assert world.sent and mine.read_bytes() == b""
    mine.write_bytes(b"left")

    def broken(checks, t):
        raise KeyboardInterrupt

    monkeypatch.setattr(invite_try, "_run", broken)
    with pytest.raises(KeyboardInterrupt):
        invite_try.run([1], tools())
    assert mine.read_bytes() == b"" and other.read_bytes() == b"the app's"
    with pytest.raises(WriteRefused):
        fs.empty_invite_copy(other)
    monkeypatch.setattr(invite_try, "_run", lambda checks, t: "text\n")
    assert "couldn't be emptied (PermissionError)" in invite_try.run([1], tools(clear=lambda: (_ for _ in ()).throw(PermissionError("x"))))


def test_checks_4_6_and_7_can_be_taken_out(world, monkeypatch):
    monkeypatch.setattr(invite_try, "CHECKS", {n: c for n, c in invite_try.CHECKS.items() if n not in (4, 6, 7)})
    said = invite_try.listed()
    assert "alone, each only once you type yes: 5." in said and "run another first" not in said and "Teams" not in said
    assert invite_try.refusal([4]) == "The checks are 1, 2, 3, 5, 8, 9 and 10."
    world.answers = ["yes", "n"]
    assert "Sending it: worked" in run(world, 5, 1)


def test_no_send_to_anyone_else(world):
    world.answers = ["yes"]
    world.added = ["sam.lee@example.com"]
    assert "Not sent: the copy doesn't show your address alone" in run(world, 5) and world.sent == [] and world.asked == []


def test_no_send_when_someone_is_added_after_the_yes(world):
    """``send_draft`` reads it once more, on the item itself."""
    world.answers = ["yes"]
    world.on_ask = lambda words: world.added.append("sam.lee@example.com")
    text = run(world, 5)
    assert world.sent == [] and "who it goes to changed, or was not read" in text


def test_no_send_of_one_whose_subject_was_changed(world):
    world.on_wait = lambda s: setattr(world.made[0], "Subject", "Sam's review")
    text = run(world, 5)
    assert world.sent == [] and "its subject isn't the made-up one" in text and "review" not in text


def test_no_send_unless_everyone_was_read(world, monkeypatch):
    def partly(app, item, scratch):
        email = world.copy(app, item, scratch)
        email.recipients_unread = 1
        return email

    monkeypatch.setattr(outlook, "copy_whole", partly)
    world.answers = ["yes"]
    assert "yours alone: no" in run(world, 5) and world.sent == []


@pytest.mark.parametrize("step", ["CreateItem", "Display", "copy", "Send", "Restrict"])
def test_a_refusal_at_each_step_is_a_code_and_the_rest_go_on(world, step):
    world.refuses, world.answers = step, ["yes", "n"]
    text = run(world, 1, 5, 9)
    assert "0x80004004" in text and "said no" not in text and "## 9." in text
    assert bool(world.sent) == (step == "Restrict")


def test_4_and_7_send_check_5s_first(world):
    world.answers = ["yes", "n"] * 3
    text = run(world, 7, 4)
    assert "Check 5 was added" in text
    assert [text.index(f"## {n}.") for n in (5, 4, 7)] == sorted(text.index(f"## {n}.") for n in (5, 4, 7))
    assert "A new series, not sent: class 26, status 1, recurrence state 1, recurring: yes" in text
    assert "Check 5's, from the calendar: class 26, status 1" in text
    assert [s.split()[-1] for s, _ in world.sent] == ["5", "4", "5"] and all(to == [ME] for _, to in world.sent)
    assert world.folders[9][0].Duration == 45 and "The update in the Inbox: there" in text


def test_4_and_7_without_a_yes_send_nothing(world):
    text = run(world, 4, 7)
    assert world.sent == [] and "Not done, as check 5's wasn't sent" in text


def test_6_the_teams_link_is_yes_or_no(world):
    world.link = "Join: https://teams.microsoft.com/l/meetup-join/19%3aabc"
    world.answers = ["", "yes", "n"]
    text = run(world, 6)
    assert "A join link in it before it's sent: yes" in text and "In the Inbox, a join link in it: yes" in text and "meetup" not in text
    world.answers = ["no"]
    assert "There is no Teams button" in run(world, 6) and len(world.sent) == 1


def test_8_the_keys_in_a_draft_to_nobody(world):
    def pressed(words):
        if "below the table" in words:
            world.doc.text += "\x0e"
        else:
            world.doc.tables += 1

    world.on_ask = pressed
    text = run(world, 8)
    assert "In the words below the table: tables +0, column breaks +1" in text and "tables +1, column breaks +0" in text
    assert "quit DocRepo" in run(world, 8, docrepo_running=lambda: True) and world.sent == []


class Front:
    def __init__(self, world, deaf: bool = False) -> None:
        self.world, self.deaf, self.inside, self.heard, self.unhooked, self.steps = world, deaf, False, None, 0, 0
        world.on_wait = self.step

    def hook(self, heard) -> int:
        self.heard = heard
        return 3

    def unhook(self, handle) -> None:
        self.unhooked += 1

    def outlook_in_front(self) -> bool:
        return self.inside

    def step(self, seconds) -> None:
        self.steps += 1
        if self.steps % 50 == 0:
            self.inside = not self.inside
            if not self.deaf:
                self.heard()


def test_9_the_switches_seen_and_heard(world):
    front = Front(world)
    text = run(world, 9, front=front)
    seen = text.split("To Outlook: ")[1].split(" seen")[0]
    assert int(seen) >= 3 and f"{seen} seen, {seen} heard" in text and "not heard within half a second: 0" in text and front.unhooked == 1
    assert "0 heard" in run(world, 9, front=Front(world, deaf=True))
    assert "Not done: it needs Windows' own desktop" in run(world, 9)


def test_10_the_drags_are_named_by_kind_only(world):
    def data(cls: str) -> bytes:
        return msg_builder.build(msg_builder.FakeEmail(subject="Sam's review", flags=1, message_class=cls))

    drops = iter([types.SimpleNamespace(items=[types.SimpleNamespace(name="Sam's review.msg", data=data("IPM.Schedule.Meeting.Request"))], outlook=True,
                                        formats=["FileContents"], forms=["storage"], problems=[]),
                  types.SimpleNamespace(items=[types.SimpleNamespace(name="x", data=data("IPM.Note.ExampleCo.Sam")), types.SimpleNamespace(name="y", data=b"?")],
                                        outlook=True, formats=[], forms=[], problems=["x"]), None])
    text = run(world, 10, drop=lambda words: next(drops))
    assert "A file: IPM.Schedule.Meeting.Request; flags 0x1; from you: no; a time sent: yes; a time received: no" in text
    assert "another class" in text and "ExampleCo" not in text and "review" not in text
    assert "A file: not an Outlook .msg" in text and "A meeting request from your Inbox: not dropped" in text


def test_the_owners_address_is_needed_to_make_one_to_them(world):
    text = run(world, 1, 5, me="")
    assert text.count("DocRepo doesn't know your address") == 2 and world.made == []


def test_outlook_closed_says_so(world, monkeypatch):
    def closed(quiet=False):
        raise outlook.OutlookError("Outlook isn't open.", "finding Outlook")

    monkeypatch.setattr(outlook, "connect", closed)
    with pytest.raises(outlook.OutlookError, match="then run invite-try again"):
        run(world, 1)
    assert world.cleared == 1  # its scratch file emptied all the same


def test_the_command_lists_its_checks_and_needs_a_desktop(capsys, data_root):
    assert cli.main(["invite-try"]) == 0
    said = capsys.readouterr().out
    assert all(f"{n:>3}  " in said for n in range(1, 11)) and "each only once you type yes" in said
    assert cli.main(["invite-try", "11"]) == 1 and "The checks are 1, 2" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["invite-try", "x"])


def test_marks_of_a_message_that_isnt_one():
    with pytest.raises(msg.MsgError):
        msg.marks(b"not a compound file")


def test_the_drop_window_takes_one_drop(monkeypatch):
    """Offscreen its drop target can't be set up, so it's made by hand and dropped on as Outlook would."""
    from PySide6.QtWidgets import QApplication

    from docrepo.ui import invite_drop
    from docrepo.ui.drop_target import DropRead

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(invite_drop.DropOverlay, "__init__", lambda self, parent, dropped, allowed=None: (
        invite_drop.QLabel.__init__(self, parent), setattr(self, "available", False))[0])
    assert invite_drop.one_drop("Drag an email here") is None  # none can be taken: said as not dropped
    monkeypatch.setattr(invite_drop.DropWindow, "show", lambda self: (  # one dropped while it waits
        invite_drop.QWidget.show(self), setattr(self.place, "available", True), invite_drop.QTimer.singleShot(0, lambda: self.dropped(got)))[0])
    got = DropRead(outlook=True)
    real = invite_drop.DropWindow.__init__
    monkeypatch.setattr(invite_drop.DropWindow, "__init__", lambda self, words: (real(self, words), setattr(self.place, "available", True))[0])
    assert invite_drop.one_drop("Drag an email here") is got
    monkeypatch.undo()
    monkeypatch.setattr(invite_drop.DropOverlay, "__init__", lambda self, parent, dropped, allowed=None: (
        invite_drop.QLabel.__init__(self, parent), setattr(self, "available", False))[0])
    window = invite_drop.DropWindow("Drag an email here")
    window.show()
    window.place.uncover()  # a drag that leaves may come back
    assert window.place.isVisible()
    read = DropRead(outlook=True)
    window.dropped(read)
    assert window.got is read and not window.isVisible()
    window.deleteLater()
    app.processEvents()
