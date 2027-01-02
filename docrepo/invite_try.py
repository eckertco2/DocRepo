"""``python -m docrepo invite-try [CHECK ...]``: ten checks of what classic Outlook does with a meeting invite (release 5.332;
the design workspace's ``docs/mods/log-progress-outlook-plan.md``, decision 1633). No Qt.

Run by hand on the corporate computer, a check or several at a time, before Log progress is built to send an invite: nobody
here can see how Outlook copies, sends, updates or hands over one. Nothing in the app reaches it (``tests/test_hard_rules.py``).

**What it may do, and no more** (the hard rules' Meeting invites):

- it makes invites of its own, made up, their subject ``SUBJECT`` and the run's time, never one of the owner's;
- it reads each by the copy Log progress reads a draft by (``outlook.copy_whole``);
- it **sends one only to the owner alone, at a typed yes for that one send** (``_send``): the subject must still be its own, and
  the copy must have been read whole and show the owner's address and no other. ``outlook.send_draft`` reads it once more;
- it finds what it sent again on the calendar, in the Inbox and in Sent Items by that made-up subject only;
- it **never saves one itself**: what isn't sent is closed without saving. What it sent is the owner's to delete.

**The report** has codes, counts, seconds and yes or no: never a name, a subject, an address or a time of day. An error is its
code (``outlook.error_codes``), a message class only one of ``CLASSES``.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from docrepo import front_watch, msg, outlook, recipients
from docrepo.safe_fs import INVITE_COPY

log = logging.getLogger(__name__)

SUBJECT = "DocRepo invite-try"
#: Its own scratch file, in the data root: the running app has another. Emptied at the end of every run.
SCRATCH = Path(*INVITE_COPY)
#: Made-up people of check 2's invite, which is never sent.
OPTIONAL, ROOM = "optional.person@example.com", "room.one@example.com"
OL_RECURS_WEEKLY = 1
#: The message classes a report may name; any other could name a company's own form.
CLASSES = ("IPM.Note", "IPM.Appointment", "IPM.Schedule.Meeting.Request", "IPM.Schedule.Meeting.Canceled", "IPM.Schedule.Meeting.Resp.Pos",
           "IPM.Schedule.Meeting.Resp.Neg", "IPM.Schedule.Meeting.Resp.Tent", "IPM.Schedule.Meeting.Notification.Forward",
           "IPM.OLE.CLASS.{00061055-0000-0000-C000-000000000046}")
TEAMS = re.compile(r"teams\.(?:microsoft|live)\.com/(?:l/meetup-join|meet)", re.IGNORECASE)
#: How long it looks for what it sent, for a box typed in, and at the front window.
FOUND_SECONDS, TYPING_SECONDS, FRONT_SECONDS = 60.0, 20.0, 40.0
#: The most of one folder's items it looks at, all with its made-up subject.
MOST = 20
COLUMN_BREAK = "\x0e"
DROPS = ("an email you were sent", "a meeting from your calendar", "a meeting request from your Inbox")


@dataclass
class Tools:
    """What the command gives the checks: the owner's answers, waits that keep Windows' messages moving, the scratch file, and
    the parts only a desktop has. The tests give fakes."""

    ask: Callable[[str], str]
    tell: Callable[[str], None]
    wait: Callable[[float], None]
    scratch: Path
    clear: Callable[[], object] = lambda: None  # empties the scratch file
    me: str = ""
    front: front_watch.Calls | None = None
    docrepo_running: Callable[[], bool] = lambda: False
    drop: Callable[[str], Any] = lambda words: None  # a ``drop_target.DropRead``, or None when its window was closed
    clock: Callable[[], float] = perf_counter
    now: Callable[[], datetime] = datetime.now


class _Stop(Exception):
    """A check that can't go on, in words of the command's own."""


def _yes(value: object) -> str:
    return "yes" if value else "no"


def _code(error: BaseException) -> str:
    return f"failed: {outlook.error_codes(error)}"


def _field(item: object, *names: str) -> object:
    """A field by its path, or ``None`` when Outlook refuses it."""
    try:
        for name in names:
            item = getattr(item, name)
        return item
    except Exception as e:  # noqa: BLE001 - COM raises its own errors
        log.info("Outlook: invite-try couldn't read %s (%s)", ".".join(names), outlook.error_codes(e))
        return None


def _number(item: object, *names: str) -> str:
    value = _field(item, *names)
    return str(int(value)) if isinstance(value, int) else "not read"


def class_words(name: object) -> str:
    """A message class, when it's one of Outlook's own."""
    if not isinstance(name, str) or not name:
        return "none"
    return next((c for c in CLASSES if c.lower() == name.lower()), "another class")


def kinds_words(held: recipients.Held) -> str:
    """How many of each kind a copy has: a room comes back as the third, which an email calls Bcc."""
    if not held.read:
        return "not read"
    n = {k: sum(r.kind == k for r in held.rows) for k in ("to", "cc", "bcc")}
    other = len(held.rows) - sum(n.values())
    return (f"{n['to']} as To, {n['cc']} as Cc, {n['bcc']} as Bcc" + (f", {other} of another kind" if other else "")
            + (f", {held.unread} not read" if held.unread else ""))


def alone(held: recipients.Held, me: str) -> bool:
    """Whether the copy was read whole and goes to the owner's address and no other."""
    mine = me.strip().lower()
    return bool(mine) and held.whole and bool(held.rows) and all(r.address.strip().lower() == mine for r in held.rows)


@dataclass
class _Try:
    app: Any
    tools: Tools
    stamp: str
    lines: list[str] = field(default_factory=list)
    open: list[Any] = field(default_factory=list)  # made and not sent: closed without saving as the check ends
    sent: str = ""  # check 5's subject, once it's sent
    any_sent: bool = False  # or may have been: said before the send, so a Ctrl+C in it is told too

    def say(self, words: str) -> None:
        self.lines.append(f"- {words}")

    # ---- its own invites ----
    def subject(self, n: int) -> str:
        return f"{SUBJECT} {self.stamp} {n}"

    def invite(self, n: int, show: bool = True, required: str | None = None, series: bool = False) -> Any:
        """A new made-up invite, in memory: its status, subject and people, no reminder; shown unless told not to."""
        item = self.app.CreateItem(outlook.OL_APPOINTMENT_ITEM)
        self.open.append(item)
        item.MeetingStatus = outlook.OL_MEETING
        item.Subject = self.subject(n)
        item.ReminderSet = False
        people = self.tools.me if required is None else required
        if people:
            item.RequiredAttendees = people
        if series:
            pattern = item.GetRecurrencePattern()
            pattern.RecurrenceType = OL_RECURS_WEEKLY
            pattern.Occurrences = 3
        if show:
            if people:
                self.resolve(item)
            outlook.allow_outlook("invite-try")
            item.Display()
            self.tools.wait(1)
        return item

    def resolve(self, item: Any) -> None:
        """Its names matched to addresses, as leaving the box does: until then a copy may hold a name with no address."""
        try:
            self.say(f"Outlook matched everyone on it to an address: {_yes(item.Recipients.ResolveAll())}")
        except Exception as e:  # noqa: BLE001 - said, and the check goes on: the copy shows what came of it
            self.say(f"Matching everyone on it to an address: {_code(e)}")

    def copy(self, item: Any) -> Any:
        return outlook.copy_whole(self.app, item, self.tools.scratch)

    def held(self, item: Any, what: str = "The copy") -> recipients.Held:
        """Who a copy of it goes to, said in counts."""
        try:
            held = recipients.of(self.copy(item))
        except Exception as e:  # noqa: BLE001 - COM or the .msg reader: what the check is for
            self.say(f"{what}: {_code(e)}")
            return recipients.UNREAD
        self.say(f"{what}: read; {kinds_words(held)}")
        return held

    def drop_open(self) -> None:
        for item in self.open:
            outlook._close_unsaved(item)
        self.open.clear()

    # ---- the one send ----
    def send(self, item: Any, subject: str) -> bool:
        """Sent to the owner alone, at their typed yes; whether it went. ``send_draft`` reads who it goes to once more, on the
        item itself, just before."""
        if _field(item, "Subject") != subject:
            self.say("Not sent: its subject isn't the made-up one any more")
            return False
        try:
            copy = self.copy(item)
        except Exception as e:  # noqa: BLE001
            self.say(f"Not sent: its copy couldn't be read ({outlook.error_codes(e)})")
            return False
        held = recipients.of(copy)
        self.say(f"Before sending, the copy: {kinds_words(held)}; yours alone: {_yes(alone(held, self.tools.me))}")
        if not alone(held, self.tools.me):
            self.say("Not sent: the copy doesn't show your address alone")
            return False
        # The address is said on the screen only, never in the report: a wrong one in People is seen before the yes.
        if self.tools.ask(f"This made-up invite goes to {self.tools.me} and nobody else. Is that your own address? Don't click or type in "
                          "the invite: answer here. Type yes to send it: ").strip().lower() != "yes":
            self.say("Not sent: you didn't type yes")
            return False
        if _field(item, "Subject") != subject:
            self.say("Not sent: its subject isn't the made-up one any more")
            return False
        windows = _field(self.app, "Inspectors", "Count")
        began = self.tools.clock()
        before, self.any_sent = self.any_sent, True
        try:
            outlook.send_draft(outlook.FrontDraft(item, False, subject, "", "", "", copy, shown=held, scratch=self.tools.scratch),
                               kind=outlook.OL_APPOINTMENT)
        except outlook.OutlookError as e:
            self.say(f"Sending it: {_code(e)}{' (who it goes to changed, or was not read)' if isinstance(e, outlook.NotChecked) else ''}")
            self.any_sent = before
            return False
        self.open = [x for x in self.open if x is not item]
        self.say(f"Sending it: worked, in {self.tools.clock() - began:.1f} s")
        self.tools.wait(1)
        after = _field(self.app, "Inspectors", "Count")
        closed = isinstance(windows, int) and isinstance(after, int) and after < windows
        self.say(f"Its window closed by itself: {_yes(closed)}")
        prompt = self.tools.ask("Did Outlook show any message or question as it was sent? y or n: ").strip().lower().startswith("y")
        self.say(f"Outlook showed a message: {_yes(prompt)}")
        return True

    # ---- what it sent, found again by its made-up subject ----
    def mine(self, folder: int, subject: str, each: bool = False) -> list[Any]:
        """The items in a default folder with exactly this made-up subject; ``each`` gives a series' own meetings."""
        items = self.app.Session.GetDefaultFolder(folder).Items
        if each:
            items.Sort("[Start]")
            items.IncludeRecurrences = True
        found = items.Restrict(f"[Subject] = '{subject}'")
        out, item = [], found.GetFirst()
        while item is not None and len(out) < MOST:
            out.append(item)
            item = found.GetNext()
        return out

    def count(self, folder: int, subject: str) -> str:
        try:
            return str(len(self.mine(folder, subject)))
        except Exception as e:  # noqa: BLE001
            return _code(e)

    def arrives(self, folder: int, name: str, subject: str, more_than: int = 0) -> Any | None:
        """Wait for one more of them there, at most ``FOUND_SECONDS``; the newest, or None."""
        began = self.tools.clock()
        while True:
            try:
                found = self.mine(folder, subject)
            except Exception as e:  # noqa: BLE001
                self.say(f"{name}: {_code(e)}")
                return None
            if len(found) > more_than:
                self.say(f"{name}: there, after {self.tools.clock() - began:.0f} s; {len(found)} with its subject; "
                         f"{class_words(_field(found[-1], 'MessageClass'))}")
                return found[-1]
            if self.tools.clock() - began >= FOUND_SECONDS:
                self.say(f"{name}: not there after {FOUND_SECONDS:.0f} s")
                return None
            self.tools.wait(2)

    def kind_of_copy(self, item: Any, what: str) -> None:
        """A copy's message class and flags, as a drag of it would be read."""
        try:
            outlook.save_whole(self.app, item, self.tools.scratch)
            self.say(f"{what}: {marks_words(msg.marks(self.tools.scratch.read_bytes()))}")
        except Exception as e:  # noqa: BLE001
            self.say(f"{what}: {_code(e)}")

    def has_link(self, item: Any) -> str:
        """Whether a Teams join link is in it, read from its copy; the link itself is never kept."""
        try:
            copy = self.copy(item)
        except Exception as e:  # noqa: BLE001
            return _code(e)
        return _yes(TEAMS.search(f"{copy.body}\n{copy.html}"))


def marks_words(m: msg.Marks) -> str:
    flags = "none" if m.flags is None else f"0x{m.flags:X}"
    return (f"{class_words(m.message_class)}; flags {flags}; from you: {'not said' if m.from_me is None else _yes(m.from_me)}; "
            f"a time sent: {_yes(m.submitted)}; a time received: {_yes(m.delivered)}")


# ---- the checks ----
def _new(t: _Try) -> None:
    subject = t.subject(1)
    t.say(f"On the calendar with its subject before: {t.count(outlook.OL_FOLDER_CALENDAR, subject)}")
    item = t.invite(1)
    t.say(f"Its class: {_number(item, 'Class')}; its window's: {_number(item, 'GetInspector', 'Class')}; its status: {_number(item, 'MeetingStatus')}")
    if t.tools.front is not None:
        t.say(f"DocRepo takes its window for Outlook's: {_yes(t.tools.front.outlook_in_front())}")
    t.say(f"Its EntryID is empty: {_yes(not _field(item, 'EntryID'))}; Outlook says it's saved: {_yes(_field(item, 'Saved'))}")
    t.held(item)
    t.say(f"After the copy, its EntryID is empty: {_yes(not _field(item, 'EntryID'))}")
    t.drop_open()
    t.tools.wait(1)
    t.say(f"On the calendar with its subject after it's closed: {t.count(outlook.OL_FOLDER_CALENDAR, subject)}")


def _rooms(t: _Try) -> None:
    item = t.invite(2, show=False)
    item.OptionalAttendees = OPTIONAL
    item.Resources = ROOM
    t.resolve(item)
    t.say(f"Asked for: 1 required, 1 optional, 1 room; Outlook has {_number(item, 'Recipients', 'Count')}")
    t.held(item)
    types = []
    for n in range(1, int(_field(item, "Recipients", "Count") or 0) + 1):
        try:
            types.append(str(int(item.Recipients.Item(n).Type)))
        except Exception as e:  # noqa: BLE001
            types.append(outlook.error_codes(e))
    t.say(f"Outlook's own kinds, in order: {', '.join(types) or 'none'}")


def _typed(t: _Try) -> None:
    item = t.invite(3, required="")
    start = _field(item, "Start")

    def read(when: str) -> None:
        t.say(f"{when}: Outlook has {_number(item, 'Recipients', 'Count')} people; its start changed: {_yes(_field(item, 'Start') != start)}")
        t.held(item, f"{when}, the copy")

    for box, name in (("Required", "a colleague's name"), ("Start time", "another time")):
        t.tools.tell(f"In the invite that opened, type {name} in {box} and leave the cursor there. Press nothing else, and don't click "
                     f"here, for {TYPING_SECONDS:.0f} seconds. Don't press Send.")
        t.tools.wait(TYPING_SECONDS)
        read(f"{box}, the cursor still in it")
    t.tools.ask("Now click in the invite's body, then press Enter here: ")
    read("Both boxes left")


def _again(t: _Try) -> None:
    def said(item: Any, what: str) -> None:
        t.say(f"{what}: class {_number(item, 'Class')}, status {_number(item, 'MeetingStatus')}, recurrence state {_number(item, 'RecurrenceState')}, "
              f"recurring: {_yes(_field(item, 'IsRecurring'))}, a start: {_yes(_field(item, 'Start') is not None)}")

    subject = t.subject(4)
    series = t.invite(4, series=True)
    said(series, "A new series, not sent")
    start = _field(series, "Start")
    if t.send(series, subject):
        if t.arrives(outlook.OL_FOLDER_CALENDAR, "The series on the calendar", subject) is not None:
            try:
                each = t.mine(outlook.OL_FOLDER_CALENDAR, subject, each=True)
            except Exception as e:  # noqa: BLE001
                t.say(f"The series' own meetings: {_code(e)}")
                each = []
            t.say(f"The series' own meetings found: {len(each)}")
            if each:
                said(each[0], "The first of them")
                t.say(f"It starts when the series was set to: {_yes(_field(each[0], 'Start') == start)}")
    if not t.sent:
        t.say("A sent meeting opened again: not done, as check 5's wasn't sent")
        return
    found = t.mine(outlook.OL_FOLDER_CALENDAR, t.sent)
    if not found:
        t.say("A sent meeting opened again: check 5's isn't on the calendar")
        return
    said(found[0], "Check 5's, from the calendar")
    t.held(found[0], "Its copy")


def _to_me(t: _Try) -> None:
    subject = t.subject(5)
    if not t.send(t.invite(5), subject):
        return
    t.sent = subject
    t.arrives(outlook.OL_FOLDER_CALENDAR, "On the calendar", subject)
    sent = t.arrives(outlook.OL_FOLDER_SENT_MAIL, "In Sent Items", subject)
    if sent is not None:
        t.kind_of_copy(sent, "The Sent Items copy")
    came = t.arrives(outlook.OL_FOLDER_INBOX, "In the Inbox", subject)
    if came is not None:
        t.kind_of_copy(came, "The Inbox copy")


def _teams(t: _Try) -> None:
    subject = t.subject(6)
    item = t.invite(6)
    if t.tools.ask("In the invite that opened, turn Teams Meeting on, and change or type nothing else in it. Press Enter here once it's on, or type "
                   "no if there's no such button: ").strip().lower() in ("n", "no"):
        t.say("There is no Teams button")
        return
    t.say(f"A join link in it before it's sent: {t.has_link(item)}")
    if not t.send(item, subject):
        return
    for folder, name in ((outlook.OL_FOLDER_SENT_MAIL, "In Sent Items"), (outlook.OL_FOLDER_INBOX, "In the Inbox"), (outlook.OL_FOLDER_CALENDAR, "On the calendar")):
        found = t.arrives(folder, name, subject)
        if found is not None:
            t.say(f"{name}, a join link in it: {t.has_link(found)}")


def _update(t: _Try) -> None:
    if not t.sent:
        raise _Stop("not done, as check 5's wasn't sent")
    found = t.mine(outlook.OL_FOLDER_CALENDAR, t.sent)
    if not found:
        raise _Stop("not done, as check 5's isn't on the calendar")
    item = found[0]
    t.open.append(item)
    before = {n: len(t.mine(n, t.sent)) for n in (outlook.OL_FOLDER_SENT_MAIL, outlook.OL_FOLDER_INBOX)}
    outlook.allow_outlook("invite-try")
    item.Display()
    t.tools.wait(1)
    item.Duration = int(item.Duration) + 15
    if not t.send(item, t.sent):
        return
    t.arrives(outlook.OL_FOLDER_SENT_MAIL, "The update in Sent Items", t.sent, before[outlook.OL_FOLDER_SENT_MAIL])
    t.arrives(outlook.OL_FOLDER_INBOX, "The update in the Inbox", t.sent, before[outlook.OL_FOLDER_INBOX])
    t.say(f"On the calendar with its subject: {t.count(outlook.OL_FOLDER_CALENDAR, t.sent)}")


def _keys(t: _Try) -> None:
    running = t.tools.docrepo_running()
    t.say(f"DocRepo was running: {_yes(running)}")
    if running:
        raise _Stop("not done: quit DocRepo from its tray icon first, as it takes the keys, then run this check again")
    item = t.app.CreateItem(outlook.OL_MAIL_ITEM)
    t.open.append(item)
    item.Subject = t.subject(8)
    outlook.allow_outlook("invite-try")
    item.Display()
    t.tools.wait(1)
    doc = item.GetInspector.WordEditor
    doc.Range(0, 0).InsertBefore("Made-up words.\r")
    doc.Tables.Add(doc.Range(0, 0), 2, 2)

    def now() -> tuple[int, int, int]:
        return int(doc.Tables.Count), str(doc.Content.Text or "").count(COLUMN_BREAK), int(doc.Paragraphs.Count)

    for where in ("in the words below the table", "inside the table's second row"):
        was = now()
        t.tools.ask(f"In the email that opened, to nobody, click {where} and press Ctrl+Shift+Enter once. Then press Enter here: ")
        gone = _field(item, "Subject") is None
        if gone:
            raise _Stop(f"{where}: the email closed")
        tables, breaks, paragraphs = (b - a for a, b in zip(was, now(), strict=True))
        t.say(f"{where[0].upper()}{where[1:]}: tables {tables:+d}, column breaks {breaks:+d}, paragraphs {paragraphs:+d}")


def _front(t: _Try) -> None:
    calls = t.tools.front
    if calls is None:
        raise _Stop("not done: it needs Windows' own desktop")
    heard: list[tuple[float, bool]] = []
    events = [0]

    def changed() -> None:
        events[0] += 1
        inside = calls.outlook_in_front()
        if not heard or heard[-1][1] != inside:
            heard.append((t.tools.clock(), inside))

    changed()
    events[0] = 0
    handle = calls.hook(changed)
    t.say(f"Windows took the watch: {_yes(handle)}")
    if not handle:
        return
    t.tools.tell(f"For {FRONT_SECONDS:.0f} seconds, go to and fro between Outlook and another program: Outlook's main window, a meeting "
                 "opened in its own window, and a reply started in the reading pane. Stay two seconds on each.")
    seen = [heard[0]]
    began = t.tools.clock()
    try:
        while t.tools.clock() - began < FRONT_SECONDS:
            t.tools.wait(0.1)
            inside = calls.outlook_in_front()
            if inside != seen[-1][1]:
                seen.append((t.tools.clock(), inside))
    finally:
        calls.unhook(handle)
    t.say(f"Changes of the front window heard: {events[0]}")
    t.say(f"To Outlook: {sum(x for _, x in seen[1:])} seen, {sum(x for _, x in heard[1:])} heard; "
          f"away from it: {sum(not x for _, x in seen[1:])} seen, {sum(not x for _, x in heard[1:])} heard")
    # A switch seen by looking and heard only later, or never, is what the second look (``OutlookKey.again``) is for.
    late = sum(not any(abs(at - when) <= 0.5 and got == to for when, got in heard[1:]) for at, to in seen[1:])
    t.say(f"Switches seen but not heard within half a second: {late}")


def _drags(t: _Try) -> None:
    for what in DROPS:
        got = t.tools.drop(f"Drag {what} from Outlook onto this window")
        if got is None:
            t.say(f"{what[0].upper()}{what[1:]}: not dropped")
            continue
        t.say(f"{what[0].upper()}{what[1:]}: {len(got.items)} files; Outlook's own drag: {_yes(got.outlook)}; as {', '.join(got.forms) or 'nothing'}; "
              f"{len(got.problems)} problems")
        t.say(f"Its formats: {', '.join(got.formats) or 'none'}")
        for x in got.items:
            try:
                t.say(f"A file: {marks_words(msg.marks(x.data))}")
            except msg.MsgError:
                t.say("A file: not an Outlook .msg")


@dataclass(frozen=True)
class Check:
    """One of the command's checks. Taking one out is taking its line out of ``CHECKS``, and its function: the list, the
    command's numbers and what's said of sending all read ``CHECKS``."""

    words: str
    run: Callable[[_Try], None]
    me: bool = True  # it makes an invite to the owner, so needs their address
    sends: bool = False
    after: int = 0  # the check whose sent invite it uses, run first
    types: bool = False  # the owner types in its invite, so no check of the same run may send


#: In the order they run: 4 and 7 use the invite 5 sent.
CHECKS: dict[int, Check] = {
    1: Check("a new invite, never saved", _new),
    2: Check("an optional person and a room, not sent", _rooms),
    3: Check("a name and a time typed, with the cursor still in the box", _typed, me=False, types=True),
    5: Check("an invite sent to yourself", _to_me, sends=True),
    4: Check("a series, one meeting of a series, and a sent meeting opened again", _again, sends=True, after=5),
    6: Check("the same with Teams on", _teams, sends=True),
    7: Check("the sent one, made longer and sent again", _update, sends=True, after=5),
    8: Check("Ctrl+Shift+Enter in a draft with DocRepo closed", _keys, me=False),
    9: Check("whether DocRepo hears Outlook come to the front and leave", _front, me=False),
    10: Check("three drags out of Outlook", _drags, me=False),
}


def _numbers(found: Callable[[Check], object]) -> str:
    """The checks ``found`` says yes to, as words: "4, 5 and 7"."""
    ns = [str(n) for n in sorted(CHECKS) if found(CHECKS[n])]
    return " and ".join([", ".join(ns[:-1]), ns[-1]] if len(ns) > 1 else ns)


def listed() -> str:
    """The checks, for the command with none named."""
    said = [f"Checks that send a made-up invite to you alone, each only once you type yes: {_numbers(lambda c: c.sends)}."]
    if any(c.after for c in CHECKS.values()):
        said.append(f"Checks that run another first, as they use the invite it sends: {_numbers(lambda c: c.after)}.")
    said.append(f"Run {_numbers(lambda c: c.types)} apart from those that send, as you type in its invite.")
    return "\n".join(["invite-try's checks. Name the ones to run, such as: python -m docrepo invite-try 1 2", "",
                      *[f"{n:>3}  {CHECKS[n].words}" for n in sorted(CHECKS)], "", *said])


def refusal(checks: Sequence[int]) -> str:
    """Why these can't be run together, or at all; "" when they can."""
    if any(n not in CHECKS for n in checks):
        return f"The checks are {_numbers(lambda c: True)}."
    if any(CHECKS[n].types for n in checks) and any(CHECKS[n].sends for n in checks):
        return (f"You type in check {_numbers(lambda c: c.types)}'s invite, so it can't run with one that sends "
                f"({_numbers(lambda c: c.sends)}). Run it first, by itself or with others that don't, and read its result.")
    return ""


@contextmanager
def _console_quiet() -> Iterator[None]:
    """Outlook's own words for an error can name someone, and with no log set up Python prints a warning on the console:
    while the checks run, DocRepo's log goes nowhere. The report has the codes."""
    ours = logging.getLogger("docrepo")
    nowhere, was = logging.NullHandler(), ours.propagate
    ours.addHandler(nowhere)
    ours.propagate = False
    try:
        yield
    finally:
        ours.propagate = was
        ours.removeHandler(nowhere)


def run(checks: Sequence[int], tools: Tools) -> str:
    """The checks asked for, in ``CHECKS``' order; the report's text, so far when the owner stops it with Ctrl+C. Raises
    ``OutlookError`` when Outlook can't be reached, and ``ValueError`` for checks that can't run together (``refusal``).
    The scratch file is cleared at the end whatever happens."""
    if why := refusal(checks):
        raise ValueError(why)
    with _console_quiet():
        cleared = False
        try:
            text = _run(checks, tools)
            cleared = True
            return text + _cleared(tools)
        finally:
            if not cleared:
                _cleared(tools)


def _cleared(tools: Tools) -> str:
    try:
        tools.clear()
    except OSError as e:
        return f"\nIts scratch file, {SCRATCH}, couldn't be emptied ({type(e).__name__}): delete it by hand.\n"
    return ""


def _run(checks: Sequence[int], tools: Tools) -> str:
    from docrepo import __version__

    asked = set(checks)
    added = sorted({CHECKS[n].after for n in asked if CHECKS[n].after} - asked)
    asked.update(added)
    try:
        app, how = outlook.connect(quiet=True)
    except outlook.OutlookError as e:
        if e.step == "finding Outlook":
            raise outlook.OutlookError("Outlook isn't open. Open classic Outlook, then run invite-try again.", e.step, e.detail) from e
        raise
    version = _field(app, "Version")
    lines = ["# invite-try", "", f"- DocRepo {__version__}",
             f"- Outlook {version if isinstance(version, str) and re.fullmatch(r'[0-9.]+', version) else 'version not given'}, found ({how})",
             "- Codes, counts and yes or no only: no name, subject, address or time of day"]
    if added:
        lines.append(f"- Check {' and '.join(map(str, added))} was added, as another uses the invite it sends")
    t = _Try(app, tools, f"{tools.now():%m%d-%H%M%S}")
    stopped = False
    for n, check in ((n, c) for n, c in CHECKS.items() if n in asked):
        t.lines = []
        try:
            tools.tell(f"Check {n}: {check.words} ...")
            if check.me and not tools.me:
                raise _Stop("not done: DocRepo doesn't know your address. Set Me in Settings, and your email in People")
            check.run(t)
        except _Stop as e:
            t.say(str(e)[0].upper() + str(e)[1:])
        except KeyboardInterrupt:
            t.say("Stopped here by you (Ctrl+C); what was open is closed, and no more checks were run")
            stopped = True
        except Exception as e:  # noqa: BLE001 - COM raises its own errors: one check's failing leaves the rest
            t.say(f"Stopped here, {_code(e)}")
        finally:
            t.drop_open()
        lines += ["", f"## {n}. {check.words[0].upper()}{check.words[1:]}", "", *t.lines]
        if stopped:
            break
    if t.any_sent:
        lines += ["", f"What it sent is yours to delete: each meeting on the calendar, and each item in the Inbox and Sent Items, whose subject "
                      f"starts with \"{SUBJECT}\"."]
    log.info("Outlook: invite-try ran checks %s", ", ".join(str(n) for n in sorted(asked)))
    return "\n".join([*lines, ""])
