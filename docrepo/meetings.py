"""Today's meetings from the Outlook calendar (release 5.127; the design workspace's ``docs/mods/cold-eyes-plan.md``, section 5,
decisions 488 to 495). No Qt here: the windows draw what this works out.

- **What's read** (488): ``Appointment``, today's appointments in the default calendar with only their subject, start,
  end, location, whether all day, busy status, meeting status, sensitivity and whether recurring. ``outlook.todays_appointments``
  reads them, never starting Outlook, and writes nothing to the calendar itself; a meeting request DocRepo opens
  (``outlook.new_invite``, release 5.252) reaches it only when the owner sends or saves it in Outlook.
- **Which show** (489, 490; ``day_view``): timed ones in order, Free ones in grey, all-day ones in one line, cancelled ones
  left out (the read leaves them out), a private one with its time and "Private appointment" only. Past ones fold into
  "2 earlier", and the next one is marked with the minutes until it starts.
- **Links** (491): a subject's key (``subject_key``: case, RE:, FW:, Updated: and the like set aside) linked once to a task or
  a person, in ``meeting_links`` (schema 26), so a weekly meeting is linked once. ``suggest`` offers the meeting task whose
  title has the subject's words, for the owner to confirm once with Link. A meeting invite opened from a task links its
  subject, the task's title, to that task, unless the key is already linked to another (release 5.252, decision 1150;
  ``ui/compose.py``).
- **When it's read** (493; ``TodayCalendar``): when Today is drawn and the list is 5 minutes old, and on F5. A read that
  fails keeps the last list, and its problem is said once.
- **A meeting's name by its day** (release 5.216, decisions 935 to 937; ``name_with_day``, ``name_without_day``): "2026-12-01
  Weekly sync", as saved files are named, and the day taken off again where a line says it beside the name.
- **A meeting's name picked from Outlook** (release 5.272, decisions 1336 to 1341; ``UpcomingCalendar``, ``week_rows``,
  ``chosen``, ``narrow``, ``pick_name``, ``pick_target``): today's and the next 6 days' appointments, read in one go, listed
  by day in the capture window under the meeting's name box (``ui/meeting_pick.py``); a pick names the meeting by its day
  and subject, and with no task picked brings what its link brings, as Today's row does.
- **Outlook's events in the agenda box** (release 5.231, the design workspace's ``docs/mods/calendar-agendas-plan.md``,
  decisions 980 to 1001; ``calendar_typed``, ``event_rows``, ``event_words``, ``narrow_events``, ``NewMeeting``): the same
  week's read, listed by day in the agenda box's calendar scope (``ui/calendar_scope.py``). A linked event's pick is its
  task or person; an event not linked is a meeting task made at Save (``save._event_meeting``), named by its day, or a new
  regular meeting for one that repeats.
- **Another date** (release 5.328, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``, decisions 1614 and
  1615; ``DayCalendars``, ``typed_day``, and ``first`` in ``week_rows`` and ``event_rows``): both lists can show one other day,
  picked in the calendar or typed whole ("14 jan"), read alone and only when it's picked; a past one for a meeting's name.
"""
from __future__ import annotations

import logging
import math
import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import ClassVar

from docrepo.dates import long_date, short, to_date
from docrepo.db import RECURRENCES, transaction
from docrepo.items import task_matches
from docrepo.model import Model, Task, is_person

log = logging.getLogger(__name__)

#: Outlook's BusyStatus (OlBusyStatus): Free shows in grey; Tentative says so.
FREE, TENTATIVE, BUSY = 0, 1, 2
#: How old the list may get while Today or the side panel is showing before it's read again (decision 493).
STALE_AFTER = timedelta(minutes=5)

#: What Outlook and mail programs put before a subject, set aside in its key (decision 491): replies and forwards, in English
#: and the common European forms, an update or cancellation of an invitation, and a reply to one.
_PREFIX_WORDS = ("re", "fw", "fwd", "aw", "wg", "sv", "vs", "tr", "rv", "antw", "updated", "update", "canceled", "cancelled",
                 "accepted", "declined", "tentative", "tentatively accepted", "new time proposed", "copy", "invitation",
                 "updated invitation", "reminder")
_PREFIX = re.compile(r"^\s*(?:\[[^\]]{0,40}\]\s*|(?:" + "|".join(re.escape(w) for w in sorted(_PREFIX_WORDS, key=len, reverse=True))
                     + r")\s*:\s*)", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+")
#: Small words left out when a subject's words are matched with a meeting task's title.
FILLER = frozenset({"a", "an", "and", "the", "of", "for", "with", "to", "on", "in", "at", "re"})


@dataclass(frozen=True)
class Appointment:
    """One appointment of today's, as read (decision 488). Times are local wall-clock times, to the minute. A private one's
    subject and location aren't read, so they're empty."""

    subject: str
    start: datetime
    end: datetime
    location: str = ""
    all_day: bool = False
    busy: int = BUSY
    private: bool = False
    recurring: bool = False

    @property
    def free(self) -> bool:
        return self.busy == FREE

    @property
    def title(self) -> str:
        """What a row says: the subject, or "Private appointment" (decision 489)."""
        return "Private appointment" if self.private else (self.subject or "(no subject)")

    @property
    def key(self) -> str:
        """Its subject's key, how its link is found; "" for a private one, which is never linked."""
        return "" if self.private else subject_key(self.subject)


def subject_key(subject: str) -> str:
    """A subject's key (decision 491): without RE:, FW:, Updated: and the like (and a tag in brackets) at its start, as many
    as there are, its spaces made single, in lower case. "RE: Updated: Business  Team meeting" is "business team meeting"."""
    text = subject or ""
    while (m := _PREFIX.match(text)) and m.end():
        text = text[m.end():]
    return " ".join(text.casefold().split())


def words_of(text: str) -> frozenset[str]:
    """A text's words, in lower case, without the small ones (``FILLER``)."""
    return frozenset(_WORD.findall(text.casefold())) - FILLER


# ---- links (schema 26) ----
@dataclass(frozen=True)
class Link:
    """A meeting link: the subject's key, the subject as it was when linked, and the task or the person it's linked to."""

    key: str
    subject: str
    task: str | None
    person: str | None
    linked: str

    @property
    def target(self) -> str:
        return self.task or self.person or ""


def links(conn: sqlite3.Connection) -> dict[str, Link]:
    """Every meeting link, by its key, in the order they were made."""
    rows = conn.execute("SELECT key, subject, task, person, linked FROM meeting_links ORDER BY linked, key").fetchall()
    return {r["key"]: Link(r["key"], r["subject"], r["task"], r["person"], r["linked"]) for r in rows}


class LinkError(ValueError):
    """A link that can't be made as asked."""


def set_link(conn: sqlite3.Connection, subject: str, target: str, at: datetime) -> Link:
    """Link a subject to a task or a person, in place of any link its key had. Raises LinkError when the subject has no key
    or the target isn't there."""
    key = subject_key(subject)
    if not key:
        raise LinkError("This appointment has no subject to remember a link by.")
    table = "people" if is_person(target) else "tasks"
    found = conn.execute("SELECT 1 FROM people WHERE id = ?" if table == "people" else "SELECT 1 FROM tasks WHERE id = ?", (target,)).fetchone()
    if found is None:
        raise LinkError(f"There's no {'person' if table == 'people' else 'task'} {target}.")
    task, person = (None, target) if table == "people" else (target, None)
    stamp = at.strftime("%Y-%m-%d %H:%M:%S")
    with transaction(conn):
        conn.execute("INSERT INTO meeting_links (key, subject, task, person, linked) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET subject = excluded.subject, task = excluded.task, person = excluded.person, "
                     "linked = excluded.linked", (key, " ".join(subject.split()), task, person, stamp))
    log.info("meeting link made to %s", target)  # the subject is the calendar's words, so only the target's ID is logged
    return Link(key, " ".join(subject.split()), task, person, stamp)


def remove_link(conn: sqlite3.Connection, key: str) -> Link | None:
    """Forget a link (Settings' Remove). Returns it as it was, for Undo, or None when there was none."""
    old = links(conn).get(key)
    if old is None:
        return None
    with transaction(conn):
        conn.execute("DELETE FROM meeting_links WHERE key = ?", (key,))
    log.info("meeting link to %s removed", old.target)
    return old


def put_back(conn: sqlite3.Connection, link: Link | None, key: str) -> str:
    """Undo a link or a Remove: the key's link as it was before (``link``), or none. Returns the key."""
    with transaction(conn):
        conn.execute("DELETE FROM meeting_links WHERE key = ?", (key,))
        if link is not None:
            conn.execute("INSERT INTO meeting_links (key, subject, task, person, linked) VALUES (?, ?, ?, ?, ?)",
                         (link.key, link.subject, link.task, link.person, link.linked))
    return key


def live_target(model: Model, link: Link | None) -> str | None:
    """The link's task or person while it's still there to open: a discarded task's link counts as none (it stays in
    Settings' list until it's removed or linked again)."""
    if link is None:
        return None
    if link.person:
        return link.person if link.person in model.people else None
    t = model.tasks.get(link.task or "")
    return t.id if t is not None and not t.discarded else None


#: What ``link_subject`` did, or found: no words to link by, already the target's, linked now, or left with another's.
NO_WORDS, ALREADY, LINKED, KEPT = "no words", "already", "linked", "kept"


@dataclass(frozen=True)
class Linking:
    """How a subject stands to an item or a person: one of the four above, and for ``KEPT`` whose link it stays."""

    how: str
    other: str = ""


def linking(model: Model, held: dict[str, Link], subject: str, target: str, over_closed: bool = False) -> Linking:
    """What linking ``subject`` to ``target`` would do (decision 1150, and since release 5.345 decision 1777): nothing without
    words to link by; nothing when it's linked there already; and a link to another task or person still there is kept. A
    discarded task's link doesn't count, nor, with ``over_closed``, a closed one's."""
    key = subject_key(subject)
    if not key:
        return Linking(NO_WORDS)
    other = live_target(model, held.get(key))
    if other == target:
        return Linking(ALREADY)
    if other is not None and over_closed and other in model.tasks and model.tasks[other].state == "Closed":
        other = None
    return Linking(KEPT, other) if other is not None else Linking(LINKED)


def link_subject(conn: sqlite3.Connection, model: Model, subject: str, target: str, at: datetime, over_closed: bool = False) -> Linking:
    """Link a meeting's subject to an item or a person unless it's another's (``linking``): a meeting invite's from the
    Execution wheel (``ui.compose``, decision 1150) and a meeting Log progress logs (``progress``, decision 1777). Raises
    LinkError or sqlite3.Error when the link can't be kept."""
    found = linking(model, links(conn), subject, target, over_closed)
    if found.how == LINKED:
        set_link(conn, subject, target, at)
    return found


def target_name(model: Model, target: str) -> str:
    """A link's task's title or person's name, as Settings and the rows name it."""
    if is_person(target):
        p = model.people.get(target)
        return p.name if p else target
    t = model.tasks.get(target)
    return t.title if t else target


# ---- a meeting's name by its day (release 5.216, decisions 935 to 937) ----
def name_with_day(day: date, name: str) -> str:
    """A meeting named by its day (decision 935): the day in ISO form, a space, then the name, "2026-12-01 Weekly sync", as
    saved files are named, so a regular meeting's occurrences sort by date under it and in any list sorted by title."""
    return f"{day:%Y-%m-%d} {name.strip()}"


def name_without_day(title: str, day: str | date | None) -> str:
    """A meeting's title without its day, when that's the day said beside it (decisions 936 and 937): a leading
    "2026-12-01 " (``name_with_day``'s form) or a trailing " 1 Dec" (release 5.8's, "Business team meeting 1 Dec"). A title
    whose day is another, a title that is only the day, and a title with no day come back whole."""
    if not day:
        return title
    d = to_date(day)
    lead = f"{d:%Y-%m-%d} "
    if title.startswith(lead) and title[len(lead):].strip():
        return title[len(lead):].strip()
    end = " " + short(d, d)
    if title.endswith(end) and title[: -len(end)].strip():
        return title[: -len(end)]
    return title


# ---- the suggestion ----
def occurrence(model: Model, t: Task) -> bool:
    """A regular meeting's occurrence (made by Meeting notes, "2026-10-08 Business team meeting"; "Business team meeting 8 Oct"
    before release 5.216): never suggested or offered first."""
    return any(model.task(p).meeting and model.task(p).recurrence for p in model.parents_of(t.id) if p in model.tasks)


def meeting_tasks(model: Model) -> list[Task]:
    """The open meeting tasks a link is offered to, without regular meetings' occurrences, in title order."""
    return sorted((t for t in model.open_meetings() if not occurrence(model, t)), key=lambda t: t.title.casefold())


def suggest(model: Model, subject: str, recurring: bool = False) -> str | None:
    """The meeting task whose title has the subject's words (decision 491): every word of its title is in the subject, small
    words aside, in any order and case. The one with exactly the same words comes first, then the one with the most, then
    a regular meeting for a recurring appointment (or a one-off for a single one). None when nothing matches, or two match
    as well as each other, as DocRepo doesn't guess."""
    want = words_of(subject_key(subject))
    if not want:
        return None
    scored: list[tuple[tuple[bool, int, bool], str]] = []
    for t in meeting_tasks(model):
        have = words_of(t.title)
        if have and have <= want:
            scored.append(((have == want, len(have), bool(t.recurrence) == recurring), t.id))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0], reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


# ---- the day's view (decisions 489 and 490) ----
@dataclass(frozen=True)
class Meeting:
    """A timed appointment as Today shows it: ``when`` is "past" (ended), "now" (under way), "next" (the next one to start, not
    a Free one) or "later"; its live link's task or person (``target``), or the suggested meeting task; and how many open
    items are on the agenda it's linked to."""

    appointment: Appointment
    when: str
    target: str | None = None
    suggestion: str | None = None
    agenda: int = 0
    minutes: int = 0  # until it starts, for the next one

    @property
    def linked(self) -> bool:
        return self.target is not None


@dataclass(frozen=True)
class DayMeetings:
    """Today's meetings: the all-day ones (one line), the past ones (folded as "2 earlier"), and the rest in order."""

    day: date
    all_day: tuple[Appointment, ...] = ()
    earlier: tuple[Meeting, ...] = ()
    rest: tuple[Meeting, ...] = ()

    @property
    def lead(self) -> Meeting | None:
        """The side panel's first line (decision 490): the meeting under way (the latest to start, not a Free one), else
        the next one; None when none is left today."""
        now = [x for x in self.rest if x.when == "now" and not x.appointment.free]
        if now:
            return now[-1]
        return next((x for x in self.rest if x.when == "next"), None)

    @property
    def count(self) -> int:
        return len(self.earlier) + len(self.rest)


def _ordered(appointments: Sequence[Appointment]) -> list[Appointment]:
    return sorted(appointments, key=lambda a: (a.start, a.end, a.title.casefold()))


def minutes_until(start: datetime, now: datetime) -> int:
    """Whole minutes until ``start``, rounded up, so 10:40:30 to 11:00 is 20."""
    return max(0, math.ceil((start - now).total_seconds() / 60))


def until_text(minutes: int) -> str:
    """"in 20 min", "in 1 h", "in 2 h 5 min"."""
    if minutes < 60:
        return f"in {max(1, minutes)} min"
    hours, rest = divmod(minutes, 60)
    return f"in {hours} h" + (f" {rest} min" if rest else "")


def time_text(a: Appointment, day: date) -> str:
    """"09:00–10:00"; "until 01:00" for one that started before today; "from 23:00" for one that ends after it."""
    if a.start.date() < day:
        return f"until {a.end:%H:%M}"
    if a.end.date() > day and a.end != datetime.combine(day + timedelta(days=1), time()):
        return f"from {a.start:%H:%M}"
    return f"{a.start:%H:%M}–{a.end:%H:%M}"


def mark_text(meeting: Meeting) -> str:
    """The mark after its subject: "now" while it's under way, "in 20 min" for the next one, else ""."""
    if meeting.appointment.free:
        return ""
    return "now" if meeting.when == "now" else until_text(meeting.minutes) if meeting.when == "next" else ""


def all_day_line(day: DayMeetings) -> str:
    """"All day: Spring outage · Plant tour"; a private one is "Private appointment"."""
    return "All day: " + " · ".join(a.title for a in day.all_day) if day.all_day else ""


def day_view(appointments: Sequence[Appointment], model: Model, known: dict[str, Link], now: datetime) -> DayMeetings:
    """Today's meetings as Today shows them (decisions 489 to 491), at ``now``."""
    day = now.date()
    all_day = tuple(a for a in _ordered(appointments) if a.all_day)
    earlier: list[Meeting] = []
    rest: list[Meeting] = []
    next_found = False
    for a in _ordered([a for a in appointments if not a.all_day]):
        link = known.get(a.key) if a.key else None
        target = live_target(model, link)
        suggestion = None if target or not a.key else suggest(model, a.subject, a.recurring)
        agenda = len(model.open_items_for(target)) if target else 0
        if a.end <= now:
            earlier.append(Meeting(a, "past", target, suggestion, agenda))
        elif a.start <= now:
            rest.append(Meeting(a, "now", target, suggestion, agenda))
        elif not next_found and not a.free:
            next_found = True
            rest.append(Meeting(a, "next", target, suggestion, agenda, minutes_until(a.start, now)))
        else:
            rest.append(Meeting(a, "later", target, suggestion, agenda))
    return DayMeetings(day, all_day, tuple(earlier), tuple(rest))


def agenda_words(model: Model, meeting: Meeting) -> str:
    """How many items are on the linked agenda (decision 490): "3 on its agenda", "nothing on its agenda"; a person's is
    named: "1 on Tom Becker's agenda"."""
    if not meeting.target:
        return ""
    whose = f"{target_name(model, meeting.target)}'s agenda" if is_person(meeting.target) else "its agenda"
    return f"{meeting.agenda} on {whose}" if meeting.agenda else f"nothing on {whose}"


def context_words(model: Model, meeting: Meeting) -> str:
    """A row's quiet words: its place; the task it's linked to when that's named otherwise; how many are on the agenda; or
    the suggested meeting task, with a question mark, for Link to confirm."""
    a = meeting.appointment
    if a.private:
        return ""
    parts = [a.location]
    if meeting.target and not is_person(meeting.target) and not same_words(model, meeting.target, a.subject):
        parts.append(target_name(model, meeting.target))
    parts.append(agenda_words(model, meeting))
    if meeting.suggestion:
        parts.append("Link to its meeting task?" if same_words(model, meeting.suggestion, a.subject)
                     else f"Link to {target_name(model, meeting.suggestion)}?")
    return " · ".join(p for p in parts if p)


def same_words(model: Model, target: str, subject: str) -> bool:
    """Whether a task's title has just the subject's words, so naming it again would only repeat the subject."""
    return words_of(target_name(model, target)) == words_of(subject_key(subject))


# ---- reading, at most every 5 minutes (decision 493) ----
#: What a failed read's kind says in the status line, once, and the quiet line under Meetings.
PROBLEM_WORDS = {
    "closed": "Outlook isn't open",
    "busy": "Outlook is busy (a dialog may be open in it)",
    "refused": "Outlook refused to give DocRepo the calendar",
    "failed": "Outlook couldn't give DocRepo the calendar",
}


def read_today(day: date) -> list[Appointment]:
    """Today's appointments from Outlook (``outlook.todays_appointments``, looked up when called, so the tests can stand in
    for it). Raises ``outlook.CalendarProblem``."""
    from docrepo import outlook

    return outlook.todays_appointments(day)


@dataclass
class TodayCalendar:
    """The day's appointments, read from Outlook when asked and the last try is 5 minutes old, or another day's, or on F5
    (``forget``). A read that fails keeps the list it had for the day (decision 493), and its problem is said once
    (``tell``). ``read`` reads a day's appointments; by default Outlook's."""

    #: What the log calls this list (a class's own words, not a field).
    WHAT: ClassVar[str] = "today's meetings"

    read: Callable[[date], list[Appointment]] = read_today
    appointments: tuple[Appointment, ...] = ()
    day: date | None = None
    read_at: datetime | None = None  # when the list was read
    tried_at: datetime | None = None  # when it was last tried
    kind: str = ""  # the last try's problem: "closed", "busy", "refused", "failed", or "" when it worked
    detail: str = ""  # what Outlook said, for the troubleshooting report's words
    _told: str = field(default="", repr=False)

    def asked(self, now: datetime) -> date:
        """The day it reads (from): today."""
        return now.date()

    def due(self, now: datetime) -> bool:
        return self.tried_at is None or self.day != self.asked(now) or not (timedelta(0) <= now - self.tried_at < STALE_AFTER)

    def forget(self) -> None:
        """F5: the next ``get`` reads again."""
        self.tried_at = None

    def get(self, now: datetime, force: bool = False) -> TodayCalendar:
        """Read again when it's due (or ``force``), then return itself."""
        if not (force or self.due(now)):
            return self
        day = self.asked(now)
        if self.day != day:
            self.appointments, self.read_at, self.day = (), None, day
        self.tried_at = now
        try:
            found = self.read(day)
        except Exception as e:  # noqa: BLE001 - Outlook's own errors, and any surprise, keep the list and say why
            self.kind = getattr(e, "kind", "failed")
            self.detail = getattr(e, "detail", "") or type(e).__name__
            if self.kind == "failed" and not hasattr(e, "kind"):
                log.warning("%s: the read failed: %s", self.WHAT, type(e).__name__)
            return self
        self.appointments, self.read_at, self.kind, self.detail, self._told = tuple(found), now, "", "", ""
        return self

    def tell(self) -> str:
        """The last try's problem in words for the status line, the first time it's seen; "" otherwise, and for Outlook not
        being open, which the quiet line says (decision 493)."""
        if not self.kind or self.kind == "closed" or self._told == self.kind:
            return ""
        self._told = self.kind
        kept = f"so the list is the one read at {self.read_at:%H:%M}" if self.read_at else "so there are no meetings to show"
        more = " Settings → Troubleshooting report has the details." if self.kind != "busy" else ""
        return f"Today's meetings: {PROBLEM_WORDS[self.kind]}, {kept}.{more}"

    def quiet_line(self, shown: int) -> str:
        """The quiet line under Meetings: why there are none, or how old the list is when a read failed; "" when all's well
        and there's something to show. ``shown``: how many appointments the group lists."""
        if self.kind:
            why = PROBLEM_WORDS[self.kind]
            if self.read_at:
                return f"{why} now; this is the list read at {self.read_at:%H:%M}."
            return f"{why}, so there are no meetings here. They show once it's open." if self.kind == "closed" else f"{why}, so there are no meetings here."
        return "" if shown else "No meetings on your calendar today."


# ---- a meeting's name picked from Outlook (release 5.272, the design workspace's docs/mods/meeting-pick-plan.md, decisions
# 1336 to 1341) ----
#: How many days the list reads, today first (decision 1336, the owner's words: "7 days to read from outlook in one go").
WEEK_DAYS = 7


def read_week(start: date) -> list[Appointment]:
    """The appointments of ``start`` (today) and the 6 days after it, from Outlook in one read
    (``outlook.upcoming_appointments``, looked up when called, so the tests can stand in for it). Raises
    ``outlook.CalendarProblem``."""
    from docrepo import outlook

    return outlook.upcoming_appointments(start, WEEK_DAYS)


@dataclass
class UpcomingCalendar(TodayCalendar):
    """The week's appointments (decision 1340): today's and the next 6 days', read as ``TodayCalendar`` reads today's (when
    asked and the last try is 5 minutes old, or another day's, or after F5's ``forget``), kept on the context as
    ``ctx.upcoming`` for the capture window's list of meetings to name one by. A read that fails keeps the last list, and
    the list says why in its own line (``line``), never in the status line."""

    WHAT: ClassVar[str] = "the week's meetings"

    read: Callable[[date], list[Appointment]] = read_week

    def where(self, today: date) -> str:
        """The days it has, as the lists' empty line says them."""
        return f"today or the next {WEEK_DAYS - 1} days"

    def line(self, shown: int) -> str:
        """The list's own line (decision 1338): why there's nothing to pick, or how old the list is when the last read
        failed; "" when all's well and there's something to show. ``shown``: how many meetings it lists, before typing."""
        if self.kind:
            why = PROBLEM_WORDS[self.kind]
            if self.read_at:
                return f"{why} now; this is the list read at {self.read_at:%H:%M}"
            return f"{why}, so there are no meetings to pick: type the name"
        return "" if shown else f"No meetings in Outlook {self.where(self.tried_at.date() if self.tried_at else date.min)}"


# ---- another date, one day read alone (release 5.328, decisions 1614 and 1615) ----
#: How many of the days picked are kept, the last ones picked.
DAYS_KEPT = 5


def read_day(day: date) -> list[Appointment]:
    """One day's appointments from Outlook, any day (``outlook.day_appointments``, looked up when called, so the tests can stand
    in for it). Raises ``outlook.CalendarProblem``."""
    from docrepo import outlook

    return outlook.day_appointments(day)


@dataclass
class DayCalendar(UpcomingCalendar):
    """One day the owner picked, ``which``, read and kept as the week is: again when it's picked and its last try is 5
    minutes old, or after F5; a read that fails keeps its last list and says the same words."""

    WHAT: ClassVar[str] = "a picked day's meetings"

    read: Callable[[date], list[Appointment]] = read_day
    which: date = date.min

    def asked(self, now: datetime) -> date:
        return self.which

    def where(self, today: date) -> str:
        return f"on {long_date(self.which, today)}"


@dataclass
class DayCalendars:
    """The days picked with **Another date…**, kept on the context as ``ctx.days``: the last ``DAYS_KEPT``, each its own
    ``DayCalendar``. Nothing is read until a day is picked."""

    read: Callable[[date], list[Appointment]] = read_day
    kept: dict[date, DayCalendar] = field(default_factory=dict)

    def get(self, day: date, now: datetime) -> DayCalendar:
        """``day``'s calendar, read when it's due; the day picked longest ago is let go."""
        cal = self.kept.pop(day, None) or DayCalendar(read=self.read, which=day)
        self.kept[day] = cal
        while len(self.kept) > DAYS_KEPT:
            del self.kept[next(iter(self.kept))]
        cal.get(now)
        return cal

    def forget(self) -> None:
        """F5: each day is read again the next time it's picked, its last list kept in case that read fails."""
        for cal in self.kept.values():
            cal.forget()


@dataclass(frozen=True)
class PickRow:
    """A row of the list (decision 1338): a day's head, which can't be picked (``appointment`` None, ``head`` its words), or
    a meeting: its time ("09:00–10:00", "All day") and the name of the task or person its subject is linked to, or "".
    The agenda box's events (release 5.231, ``event_rows``) say more there (``event_words``) and keep the live link's task
    or person as ``target``."""

    day: date
    head: str = ""
    appointment: Appointment | None = None
    time: str = ""
    linked: str = ""
    target: str | None = None


def listed_day(a: Appointment, first: date) -> date:
    """The day a meeting is listed under: its own, or the list's ``first`` (today, or the day picked) for one that began
    before it (an event over several days is listed once, on its first day in the list)."""
    return max(a.start.date(), first)


def day_head(day: date, today: date) -> str:
    """A day's head: "Today", "Tomorrow", then ``dates.long_date``'s "Fri 18 Dec"."""
    n = (day - today).days
    return "Today" if n == 0 else "Tomorrow" if n == 1 else long_date(day, today)


def week_rows(appointments: Sequence[Appointment], model: Model, known: dict[str, Link], now: datetime,
              days: int = WEEK_DAYS, start: date | None = None) -> list[PickRow]:
    """The list's rows (decision 1338): the ``days`` days from today, each day that has a meeting under its head, its
    all-day ones first ("All day"), then the rest in start order, today's ended ones too (notes are often written after).
    Private ones are left out (their subject isn't read, so there's no name to give); Free ones are listed, for the list to
    draw in grey. Each says what its subject is linked to (``live_target``, then ``linked_words``). ``start``: another first
    day than today, past ones too (release 5.328: one picked day's list, with ``days`` 1)."""
    today = now.date()
    start = start or today
    first, last = datetime.combine(start, time()), start + timedelta(days=days - 1)
    by_day: dict[date, list[Appointment]] = {}
    for a in appointments:
        if a.private or a.end <= first or listed_day(a, start) > last:
            continue
        by_day.setdefault(listed_day(a, start), []).append(a)
    rows: list[PickRow] = []
    for day in sorted(by_day):
        rows.append(PickRow(day, day_head(day, today)))
        for a in sorted(by_day[day], key=lambda a: (not a.all_day, a.start, a.end, a.title.casefold())):
            target = live_target(model, known.get(a.key) if a.key else None)
            rows.append(PickRow(day, appointment=a, time="All day" if a.all_day else time_text(a, day),
                                linked=linked_words(model, target, a.subject)))
    return rows


def linked_words(model: Model, target: str | None, subject: str) -> str:
    """What a row in the list says it's linked to: the task's or the person's name, or "its meeting task" for a meeting
    task with just the subject's words, which naming would only repeat (as Today's rows leave it out, and Link says it);
    nothing when it isn't linked."""
    if not target:
        return ""
    task = model.tasks.get(target)
    if task is not None and task.meeting and same_words(model, target, subject):
        return "its meeting task"
    return target_name(model, target)


def chosen(rows: Sequence[PickRow], now: datetime) -> int:
    """The row the list opens on (decision 1338), by its place in ``rows``: the meeting under way (the latest to start, not
    a Free one); else whichever is nearer to now, the last to end or the next to start (the next when they're as near), Free
    and all-day ones aside; else the first meeting; -1 when there's none."""
    timed = [(i, r.appointment) for i, r in enumerate(rows)
             if r.appointment is not None and not r.appointment.all_day and not r.appointment.free]
    under = [(i, a) for i, a in timed if a.start <= now < a.end]
    if under:
        return max(under, key=lambda x: (x[1].start, x[0]))[0]
    ended = max(((i, a) for i, a in timed if a.end <= now), key=lambda x: (x[1].end, x[0]), default=None)
    later = min(((i, a) for i, a in timed if a.start > now), key=lambda x: (x[1].start, x[0]), default=None)
    if ended and later:
        return ended[0] if now - ended[1].end < later[1].start - now else later[0]
    if ended or later:
        return (ended or later)[0]
    return next((i for i, r in enumerate(rows) if r.appointment is not None), -1)


_WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def day_word(word: str, today: date) -> date | None:
    """The day a word typed in the list names (decision 1338): "today", "tomorrow", or a weekday by its name or its first
    three letters or more ("thu", "thurs"), the next one, today included. None for any other word."""
    w = word.casefold()
    if w == "today":
        return today
    if w == "tomorrow":
        return today + timedelta(days=1)
    if len(w) >= 3:
        for n, name in enumerate(_WEEKDAY_NAMES):
            if name.startswith(w):
                return today + timedelta(days=(n - today.weekday()) % 7)
    return None


#: A date typed whole in a list of Outlook's meetings (release 5.328, decision 1614): "14 jan", "thu 14 january 2027",
#: "jan 14", "14th jan", "2027-01-14". The month by its first three letters or more.
_DAY_MONTH = re.compile(r"(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month>[a-z]{3,9})\.?(?:,?\s+(?P<year>\d{4}))?")
_MONTH_DAY = re.compile(r"(?P<month>[a-z]{3,9})\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(?P<year>\d{4}))?")
_ISO_DAY = re.compile(r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})")
_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
                "december")


def _real_day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def typed_day(typed: str, today: date, past: bool = False) -> date | None:
    """The day typed whole, and nothing else but a weekday before it: "14 jan", "jan 14", "thu 14 jan", "14 january 2027",
    "2027-01-14". With no year it's the next one, today included; with ``past`` (a meeting's name, for notes written
    late) the nearest, so "2 oct" on 8 October is last week's. None for anything else, and for a day that doesn't exist,
    or, without ``past``, one that's past."""
    words = typed.casefold().replace(",", " ").split()
    if len(words) > 1 and len(words[0]) >= 3 and any(n.startswith(words[0]) for n in _WEEKDAY_NAMES):
        words = words[1:]
    text = " ".join(words)
    m = _ISO_DAY.fullmatch(text) or _DAY_MONTH.fullmatch(text) or _MONTH_DAY.fullmatch(text)
    if m is None:
        return None
    named = m["month"]
    month = int(named) if named.isdigit() else next((n for n, name in enumerate(_MONTH_NAMES, 1) if name.startswith(named)
                                                      or (named == "sept" and n == 9)), 0)
    if m["year"]:
        day = _real_day(int(m["year"]), month, int(m["day"]))
        return day if day is not None and (past or day >= today) else None
    near = [d for y in range(today.year - 8, today.year + 9) if (d := _real_day(y, month, int(m["day"]))) is not None]
    if not past:
        near = [d for d in near if d >= today]
    return min(near, key=lambda d: (abs((d - today).days), d < today), default=None)


def narrow(rows: Sequence[PickRow], typed: str, today: date, also: Iterable[date] = ()) -> list[PickRow]:
    """The rows for the words typed since the list opened (decision 1338): a day word keeps that day's meetings (two keep
    either day's); the other words match the subject's words in any order, from the start of a word, as the ``#`` list
    matches names (``items.task_matches``). The meetings stay in their order, each day under its head, and a day with none
    left has no head. Nothing typed keeps every row. ``also``: days a phrase named, kept as a day word's are (the agenda
    box's "next week", release 5.231). A date typed whole ("9 oct", release 5.328) keeps its day's when it has any here."""
    words = typed.split()
    also = set(also)
    if not also and (whole := typed_day(typed, today, past=True)) is not None and any(r.day == whole for r in rows):
        return [r for r in rows if r.day == whole]
    if not words and not also:
        return list(rows)
    days = {d for w in words if (d := day_word(w, today)) is not None} | also
    rest = " ".join(w for w in words if day_word(w, today) is None)
    keep: set[str] | None = None
    if rest:
        subjects = {r.appointment.title for r in rows if r.appointment is not None}
        keep = set(task_matches(rest, [(s, s) for s in subjects], lambda _: ()))
    heads = {r.day: r for r in rows if r.appointment is None}
    out: list[PickRow] = []
    for r in rows:
        a = r.appointment
        if a is None or (days and r.day not in days) or (keep is not None and a.title not in keep):
            continue
        if (not out or out[-1].day != r.day) and r.day in heads:
            out.append(heads[r.day])
        out.append(r)
    return out


def pick_name(model: Model, task_id: str | None, a: Appointment) -> str:
    """The meeting's name a pick gives (decision 1339): its day and its subject, "2026-12-16 Weekly sync", as Today's row
    names it (decision 935); for a regular meeting (``task_id``, picked at the top or brought by the link) that meeting's
    time, its own title by the picked meeting's day, "2026-12-18 Business team meeting"; a one-off meeting's own title."""
    from docrepo.save import meeting_case  # save reads this module

    case = meeting_case(model, task_id)
    if case == "regular":
        return name_with_day(a.start.date(), model.task(task_id).title)
    if case == "oneoff":
        return model.task(task_id).title
    return name_with_day(a.start.date(), " ".join(a.subject.split()) or a.title)


@dataclass(frozen=True)
class PickTarget:
    """What a pick brings when no task is picked (decision 1339): the task to pick, and the agenda a new meeting's notes
    work through (``agenda_from``)."""

    task: str | None = None
    agenda_from: str | None = None


def pick_target(model: Model, known: dict[str, Link], a: Appointment) -> PickTarget:
    """What the meeting's live link brings, as its Today row does (``today_meetings.open_notes``, decisions 934 and 984): a
    linked meeting task is picked; a linked ordinary task is picked and its agenda shown, the new meeting going under it; a
    person's link brings their agenda, the meeting top-level until a task is picked. A discarded task's link, and none,
    bring nothing."""
    target = live_target(model, known.get(a.key) if a.key else None)
    if target is None:
        return PickTarget()
    if is_person(target):
        return PickTarget(agenda_from=target)
    return PickTarget(task=target, agenda_from=None if model.task(target).meeting else target)


# ---- Outlook's events in the agenda box (release 5.231, the design workspace's docs/mods/calendar-agendas-plan.md,
# decisions 980 to 1001) ----
#: The words that switch a box to Outlook's events when they start it, with a space after (decision 997): "cal outage".
CALENDAR_WORDS = ("calendar", "cal")
#: What a chip for an event not linked yet holds as its value, until Save makes its meeting (decision 1001).
EVENT = "event:"


def calendar_typed(text: str) -> str | None:
    """What's typed after "cal " or "calendar " at the start of a box (decision 997), in any case: "cal thu outage" gives
    "thu outage". None when the box doesn't start so, so "cal" alone, or "Calibration", is still the usual search."""
    low = text.casefold()
    for word in CALENDAR_WORDS:
        if low.startswith(word + " "):
            return text[len(word) + 1:]
    return None


def start_text(a: Appointment, day: date) -> str:
    """An event's time in the agenda box's list (decision 998): its start, "14:00"; "All day"; "until 11:00" for one that
    began before the day it's listed under."""
    if a.all_day:
        return "All day"
    return f"until {a.end:%H:%M}" if a.start.date() < day else f"{a.start:%H:%M}"


def event_words(model: Model, target: str | None, subject: str) -> str:
    """What an event's row says under its subject (decision 998): what it's linked to and how many items wait there,
    "Pump 3 outage meeting · 2 on its agenda", "Dana Reyes · 1 on the agenda", "its meeting task · nothing on its agenda";
    "Not linked" for one that isn't."""
    if not target:
        return "Not linked"
    n = len(model.open_items_for(target))
    whose = "the agenda" if is_person(target) else "its agenda"
    return f"{linked_words(model, target, subject)} · {f'{n} on {whose}' if n else f'nothing on {whose}'}"


def event_rows(appointments: Sequence[Appointment], model: Model, known: dict[str, Link], now: datetime,
               days: int = WEEK_DAYS, start: date | None = None) -> list[PickRow]:
    """The agenda box's events (decision 998), as the meeting's name list has them (``week_rows``: by day under heads, all-day
    ones first, then in start order), but with today's ended ones left out (one under way stays), and private ones and one
    with no subject (nothing to name or link it by) left out. Each says what it's linked to (``event_words``) and keeps its
    live link's task or person as ``target``. ``start``: another first day than today, for one picked day's (release 5.328,
    decision 1615)."""
    today = now.date()
    start = start or today
    first, last = datetime.combine(start, time()), start + timedelta(days=days - 1)
    by_day: dict[date, list[Appointment]] = {}
    for a in appointments:
        if a.private or not a.key or a.end <= max(now, first) or listed_day(a, start) > last:
            continue
        by_day.setdefault(listed_day(a, start), []).append(a)
    rows: list[PickRow] = []
    for day in sorted(by_day):
        rows.append(PickRow(day, day_head(day, today)))
        for a in sorted(by_day[day], key=lambda a: (not a.all_day, a.start, a.end, a.title.casefold())):
            target = live_target(model, known.get(a.key))
            rows.append(PickRow(day, appointment=a, time=start_text(a, day), linked=event_words(model, target, a.subject),
                                target=target))
    return rows


def next_week(today: date) -> list[date]:
    """"next week": next Monday to Sunday (decision 998)."""
    monday = today + timedelta(days=7 - today.weekday())
    return [monday + timedelta(days=n) for n in range(7)]


def narrow_events(rows: Sequence[PickRow], typed: str, today: date) -> list[PickRow]:
    """The events for what's typed in the calendar scope (decision 998): as ``narrow`` narrows the meeting's name list (the
    subject's words, a day word: "today", "tomorrow", a weekday or its first three letters), and "next week" too, next
    Monday to Sunday. With anything typed, a series shows once, at its next occurrence, so a daily meeting doesn't fill
    the list; with nothing typed every occurrence shows on its day (it's the calendar)."""
    words = typed.split()
    rest: list[str] = []
    also: list[date] = []
    i = 0
    while i < len(words):
        if words[i].casefold() == "next" and i + 1 < len(words) and words[i + 1].casefold() == "week":
            also += next_week(today)
            i += 2
            continue
        rest.append(words[i])
        i += 1
    out = narrow(rows, " ".join(rest), today, also)
    return once_a_series(out) if words else out


def once_a_series(rows: Sequence[PickRow]) -> list[PickRow]:
    """Each recurring series once, at its first row (its next occurrence: the rows are in time order), and a day's head only
    over the rows left under it."""
    seen: set[str] = set()
    kept: list[PickRow] = []
    for r in rows:
        a = r.appointment
        if a is not None and a.recurring:
            if a.key in seen:
                continue
            seen.add(a.key)
        kept.append(r)
    return [r for n, r in enumerate(kept)
            if r.appointment is not None or (n + 1 < len(kept) and kept[n + 1].appointment is not None and kept[n + 1].day == r.day)]


def reaches_past(typed: str) -> bool:
    """Whether what's typed names days past the ones read, so the list's empty line can say why nothing's there: "next
    week", whose Sunday is always 7 days or more from today, past today and the next 6 days."""
    return "next week" in " ".join(typed.casefold().split())


def repeat_guess(appointments: Sequence[Appointment], a: Appointment) -> str:
    """The Recurrence a new regular meeting is preset to (decision 1001), from the gap between the series' first two
    occurrences read: one working day (a day, or Friday to Monday) Daily, 7 days Weekly, 14 Bi-weekly, else Weekly, as it
    is with one occurrence read."""
    starts = sorted({x.start.date() for x in appointments if x.recurring and x.key == a.key})
    if len(starts) < 2:
        return "Weekly"
    gap = (starts[1] - starts[0]).days
    if gap == 1 or (gap == 3 and starts[0].weekday() == 4):
        return "Daily"
    return "Bi-weekly" if gap == 14 else "Weekly"


def next_day_of(appointments: Sequence[Appointment], a: Appointment, now: datetime) -> date:
    """The day a series next meets, from ``now`` (its occurrence under way, or the next): a new regular meeting's Start
    (decision 1001)."""
    days = sorted(listed_day(x, now.date()) for x in appointments if x.key == a.key and x.end > now)
    return days[0] if days else listed_day(a, now.date())


@dataclass(frozen=True)
class NewMeeting:
    """An event not linked yet, put on an agenda from the calendar scope (decision 1001): the meeting task Save makes for it.
    A one-off's title is its day and subject, "2026-12-03 Spring outage review", its Start that day; a regular one's title is
    the subject, with its Recurrence and Start the day it next meets. Its subject is linked to it at Save."""

    day: date
    subject: str
    recurrence: str | None = None

    @property
    def value(self) -> str:
        """The chip's value: ``EVENT``, the day, the recurrence (empty for a one-off) and the subject, which DocRepo keeps
        only in the window and its draft; Save stores the meeting task's ID in its place."""
        return f"{EVENT}{self.day.isoformat()}:{self.recurrence or ''}:{self.subject}"

    @property
    def title(self) -> str:
        return self.subject if self.recurrence else name_with_day(self.day, self.subject)


def new_meeting(a: Appointment, appointments: Sequence[Appointment] = (), now: datetime | None = None,
                recurrence: str | None = None) -> NewMeeting:
    """The meeting an event not linked makes: a one-off on its own day; with ``recurrence``, a regular one from the day it
    next meets."""
    subject = " ".join(a.subject.split())
    if recurrence and now is not None:
        return NewMeeting(next_day_of(appointments or [a], a, now), subject, recurrence)
    return NewMeeting(a.start.date(), subject, recurrence)


def new_meeting_of(value: str) -> NewMeeting | None:
    """A chip's value back as the meeting it makes; None for any other value (a task's or a person's ID, Today) or one that
    isn't well formed."""
    if not value.startswith(EVENT):
        return None
    try:
        day, recurrence, subject = value[len(EVENT):].split(":", 2)
        d = date.fromisoformat(day)
    except ValueError:
        return None
    if (recurrence and recurrence not in RECURRENCES) or not subject.strip():
        return None
    return NewMeeting(d, " ".join(subject.split()), recurrence or None)


def target_label(model: Model, value: str) -> str:
    """An agenda chip's name: a new meeting's title, else ``Model.target_name``."""
    new = new_meeting_of(value)
    return new.title if new is not None else model.target_name(value)
