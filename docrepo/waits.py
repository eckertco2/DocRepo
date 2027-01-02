"""Waits (release 5.139, the design workspace's ``docs/mods/email-progress-plan.md``, decisions 580, 581, 588 and 593).

**Waiting** is a mark on a task, not a state (decision 580): the owner sent or asked something and waits for an answer
from one or more people, since a day, until the wait ends. A task has at most one open wait; the task stays In progress.

- **What starts one:** Log progress with someone in Waiting on (``docrepo.progress``), and Ask for an update, whose
  "asked Mon" this replaces (decision 593).
- **What ends it** (decision 581): a reply (``replied_by``: an email captured on the task in the wait's email
  conversation, other than the owner's own sent copy, or any email captured on the task from a person waited on, by their
  address or name in People); **Got it**; a newer wait on the task; or the task closed or discarded, which ``current``
  treats as ended. The follow-up day doesn't end it: from that day it's late.
- **The follow-up** (decision 588) is the task's Reminder, so decision 415's rule brings the task back on Today (decision
  396: no new date kind). An earlier reminder of the task's own stays and comes first, and when it's used the follow-up
  takes its place (``after_reminder``); a later one is kept with the wait and comes back once the follow-up has come, or
  when the wait ends first. A wait that ends before its follow-up day takes away the reminder it set.
- **On a meeting** (release 5.345, the design workspace's ``docs/mods/log-invite-plan.md``, decisions 1755 to 1759): a wait
  is on people or on one meeting, never both. Its follow-up is the meeting's day, and it may have an earlier day too
  (``remind``, such as two days before), whose reminder comes first; once that's used, the meeting's day is next. Which
  reminder a wait set is asked in one place, ``reminder_is_the_waits``. No email ends it: Got it, a newer log or closing the task.

How it reads (``words``): "waiting on Dana since Thu · follow up Tue" on the status card, "waiting on Dana · Thu" on a
row, "no reply from Dana since Thu" once the follow-up day has come; one on a meeting reads "waiting on the meeting, Thu 14
Jan", "the meeting is today, 10:00" and then "the meeting was Thu 14 Jan". This module is what the task tile reads.
"""
from __future__ import annotations

import logging
import sqlite3
import weakref
from collections.abc import Collection
from datetime import date, datetime

from docrepo import conversations
from docrepo import current as now_list
from docrepo.dates import WEEKDAYS, long_date, short, to_date
from docrepo.db import get_state, transaction
from docrepo.later import CHOICES, later_day, workdays_after
from docrepo.model import Capture, Model, Wait

log = logging.getLogger(__name__)

#: How a wait ended (``waits.ended_by``).
REPLY, GOT_IT, LOGGED_AGAIN = "reply", "got it", "logged again"
#: The status log's field for a wait's start and end, and the ``via`` of Got it.
FIELD = "Waiting"
GOT_IT_VIA = "Got it"

__all__ = ["Wait", "current", "open_waits", "start", "end", "reminder_for", "after_reminder", "replied_by", "ended_by_captures",
           "words", "tip", "row_text", "who", "reminder_is_the_waits", "is_its_reminder", "GOT_IT_TIP", "GOT_IT_MEETING_TIP", "got_it_tip", "when_words",
           "today_words"]

_OPEN: "weakref.WeakKeyDictionary[Model, dict[str, Wait]]" = weakref.WeakKeyDictionary()


def stamp_of(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def open_waits(m: Model) -> dict[str, Wait]:
    """Each task's open wait, on a task that's open and not discarded. Worked out once per model."""
    cached = _OPEN.get(m)
    if cached is not None:
        return cached
    out: dict[str, Wait] = {}
    for w in m.waits:
        t = m.tasks.get(w.task)
        if w.ended or t is None or t.discarded or t.state == "Closed":
            continue
        out[w.task] = w  # the newest wins; starting one ends the one before anyway
    _OPEN[m] = out
    return out


def current(m: Model, task_id: str) -> Wait | None:
    """The task's open wait, or None."""
    return open_waits(m).get(task_id)


# ---- the follow-up and the reminder (decision 588) ----
#: The follow-up's choices: since release 5.166 (decision 757) Later's (``later.CHOICES``: Tomorrow, 3 days, 1 week,
#: 2 weeks, 1 month), Log progress's Back on Today row taking the place of its own Follow up row.
FOLLOW_UPS: tuple[tuple[str, str], ...] = CHOICES
DEFAULT_FOLLOW_UP = "3d"
#: The last choice made with a wait, remembered between runs.
LAST_KEY = "progress_follow_up"


def follow_up_day(choice: str, today: date, workdays: Collection[int]) -> date | None:
    """The day a choice brings the task back, as Later's (``later.later_day``); "2d", 5.139's 2 days, still read as two
    workdays on, for a choice remembered before release 5.166. None for anything else ("none")."""
    if choice in dict(FOLLOW_UPS):
        return later_day(choice, today, workdays)
    if choice == "2d":
        return workdays_after(today, 2, workdays)
    return None


def last_follow_up(conn: sqlite3.Connection) -> str:
    """The last Follow up chosen, other than None; 3 days at first."""
    value = get_state(conn, LAST_KEY)
    return value if value in dict(FOLLOW_UPS) and value != "none" else DEFAULT_FOLLOW_UP


def is_its_reminder(w: Wait | None, reminder: str | None) -> bool:
    """Whether this Reminder is one the wait set (release 5.345, decision 1756): its follow-up day, or the earlier day a wait
    on a meeting was given. The one place that's asked; ``edits._PICKED`` asks docs.db the same."""
    return w is not None and bool(reminder) and reminder in (w.follow_up, w.remind)


def reminder_is_the_waits(m: Model, task_id: str) -> bool:
    """Whether the task's Reminder is one its open wait set, rather than the task's own."""
    return is_its_reminder(current(m, task_id), m.task(task_id).reminder)


def _own_reminder(m: Model, task_id: str) -> str | None:
    """The task's own reminder, apart from one its open wait set: the one that wait keeps, when the task's reminder is
    the wait's."""
    w = current(m, task_id)
    return w.reminder_before if w is not None and reminder_is_the_waits(m, task_id) else m.task(task_id).reminder


def reminder_for(m: Model, task_id: str, follow_up: date | None) -> str | None:
    """The Reminder a task should have when a wait with this follow-up starts: the follow-up day, unless the task's own
    reminder comes first, which then stays. For a wait on a meeting, the day is the one picked for its reminder."""
    own = _own_reminder(m, task_id)
    day = follow_up.isoformat() if follow_up else None
    if day is None or (own and own <= day):
        return own
    return day


def after_reminder(m: Model, task_id: str, today: date, following: str | None) -> str | None:
    """The Reminder a task should have once today's has put it on Today, given what it would have with no wait
    (``following``: none, or a repeat's next time). An open wait's follow-up still to come takes the place of an earlier
    reminder of the task's own; once the follow-up has come, the task's own later reminder the wait kept comes back. A
    wait on a meeting has its earlier day first, then the meeting's (release 5.345, decision 1757); a reminder of the task's
    own kept from between the two comes between them."""
    w = current(m, task_id)
    if w is None or not w.follow_up:
        return following
    day = today.isoformat()
    ahead = [d for d in (following, w.remind, w.follow_up, w.reminder_before) if d and d > day]
    return min(ahead) if ahead else following


# ---- starting and ending ----
def _log(conn: sqlite3.Connection, task: str, at: str, before: str | None, after: str | None, via: str) -> None:
    conn.execute("INSERT INTO status_log (task, at, field, from_value, to_value, via) VALUES (?, ?, ?, ?, ?, ?)",
                 (task, at, FIELD, before, after, via))


#: What a wait on a meeting is on, wherever a person's name would be (release 5.345, decision 1759).
THE_MEETING = "the meeting"
#: How Log progress's own line for a meeting starts (decision 1774).
MEETING_LINE = "Meeting"
#: Got it's tooltips, on the status card and Today's rows: an answer came, or the meeting is done with.
GOT_IT_TIP = "The answer came: stop waiting, and take away the follow-up"
GOT_IT_MEETING_TIP = "Done with the meeting: stop waiting, and take away its reminder"


def meeting_line(subject: str, meeting_at: str, today: date) -> str:
    """The line Log progress opens on for a meeting (decision 1774): "Meeting: Lift plan review, Thu 14 Jan 10:00", "Meeting, Thu
    14 Jan 10:00" with no subject. ``subject`` is made inert already; ``meeting_at`` is "" when its time isn't known."""
    when = when_words(meeting_at, today) if meeting_at else ""
    if subject:
        return f"{MEETING_LINE}: {subject}" + (f", {when}" if when else "")
    return f"{MEETING_LINE}, {when}" if when else MEETING_LINE


def typed_line(w: Wait) -> str:
    """The owner's own words for a wait on a meeting, or "" when its line is the very one DocRepo wrote (release 5.345), which only
    says the meeting again."""
    from docrepo.sort_apply import _inert

    written = meeting_line(_inert(w.meeting or ""), w.meeting_at or "", to_date(w.since[:10]))
    return "" if w.line == written else w.line.strip().rstrip(".")


def got_it_tip(w: Wait) -> str:
    return GOT_IT_MEETING_TIP if w.on_meeting else GOT_IT_TIP


def _names(m: Model, people: tuple[str, ...] | list[str]) -> str:
    return ", ".join(m.person_name(p) for p in people)


def on_words(m: Model, w: Wait) -> str:
    """Who or what a wait is on, as the status log has it."""
    return THE_MEETING if w.on_meeting else _names(m, w.on)


def start(conn: sqlite3.Connection, m: Model, task_id: str, *, at: str, line: str, on: list[str], follow_up: date | None, via: str,
          t_mail: int | None = None, capture: str | None = None, meeting: str | None = None, meeting_at: str | None = None,
          remind: date | None = None) -> int:
    """Start a wait on a task, ending the one it has (``logged again``), with the status log's line. ``m`` is the model as
    it was before the task's Reminder was set for it (``reminder_for``), so the wait keeps the task's own later reminder.
    Returns its ID.

    One on a meeting (release 5.345, decision 1755) has ``meeting_at`` and the meeting's subject, nobody in ``on`` and the
    meeting's day as its follow-up; ``remind`` is an earlier day picked for its reminder."""
    if meeting_at and (on or follow_up is None or meeting_at[:10] != follow_up.isoformat()):
        raise ValueError("A wait is on people or on a meeting, whose day is its follow-up.")
    if remind is not None and (not meeting_at or follow_up is None or remind >= follow_up):
        remind = None  # the meeting's own day, or a wait on people: its follow-up is its one reminder
    old = current(m, task_id)
    own = _own_reminder(m, task_id)
    if old is not None and conn.execute("SELECT 1 FROM waits WHERE id = ? AND ended IS NULL", (old.id,)).fetchone():
        # not one the email kept with this log has just ended as a reply (release 5.334): it's logged once
        end(conn, m, old, at, LOGGED_AGAIN, via)
    day = follow_up.isoformat() if follow_up else None
    first = remind.isoformat() if remind else day  # the first reminder it sets
    kept = own if first and own and own > first else None
    with transaction(conn):
        cur = conn.execute("INSERT INTO waits (task, since, line, t_mail, capture, follow_up, reminder_before, meeting, meeting_at, remind) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (task_id, at, line, t_mail, capture, day, kept, (meeting or "") if meeting_at else None, meeting_at,
                            remind.isoformat() if remind else None))
        conn.executemany("INSERT OR IGNORE INTO wait_people (wait, person) VALUES (?, ?)", [(cur.lastrowid, p) for p in dict.fromkeys(on)])
        _log(conn, task_id, at, None, THE_MEETING if meeting_at else _names(m, on), via)
        now_list.put_down(conn, task_id)  # waiting on someone, whoever started it (release 5.327, decision 1610)
    log.info("wait %s started on %s, on %d people, follow-up %s", cur.lastrowid, task_id, len(on), day or "none")
    return int(cur.lastrowid)


def end(conn: sqlite3.Connection, m: Model, w: Wait, at: str, by: str, via: str) -> str | None:
    """End a wait (decision 581), with the status log's line. Returns the Reminder the task should have now when the wait
    set the one it has: the task's own later one it kept, or "" for none; None leaves the reminder as it is."""
    with transaction(conn):
        conn.execute("UPDATE waits SET ended = ?, ended_by = ? WHERE id = ? AND ended IS NULL", (at, by, w.id))
        _log(conn, w.task, at, on_words(m, w), None, via)
    log.info("wait %s on %s ended: %s", w.id, w.task, by)
    t = m.tasks.get(w.task)
    if by == LOGGED_AGAIN or t is None or not is_its_reminder(w, t.reminder):
        return None
    back = w.reminder_before if w.reminder_before and w.reminder_before > at[:10] else None
    return back or ""


# ---- what a reply is (decision 581) ----
def _from(sender: str, addresses: set[str], names: set[str]) -> bool:
    s = sender.casefold()
    return any(a in s for a in addresses) or s.split("<")[0].strip().strip('"') in names


def replied_by(m: Model, w: Wait, c: Capture) -> bool:
    """Whether a capture on the wait's task answers it: an email in the wait's email conversation, sent since the wait
    started, that isn't the owner's own sent copy (whose whole conversation index is the T-mail's); or an email from a
    person waited on, by their address or whole name in People. Never for a wait on a meeting (release 5.345, decision 1758)."""
    if w.on_meeting:
        return False
    tm = next((x for x in m.t_mails if x.id == w.t_mail), None) if w.t_mail else None
    own_index = conversations.clean_hex(tm.conversation_index) if tm else ""
    key = tm.conversation if tm else ""
    addresses = {m.people[p].email.casefold() for p in w.on if p in m.people and m.people[p].email}  # type: ignore[union-attr]
    names = {m.person_name(p).casefold() for p in w.on}
    for e in c.emails:
        index = conversations.clean_hex(e.conversation_index)
        recent = not e.sent or e.sent[:10] >= w.since[:10]
        if key and recent and conversations.key(index) == key and index != own_index:
            return True
        if e.sender and _from(e.sender, addresses, names):
            return True
    return False


def ended_by_captures(conn: sqlite3.Connection, capture_ids: list[str], at: str, via: str,
                      model: Model | None = None) -> list[tuple[str, str | None]]:
    """After captures land (saved, or filed to a task): each open wait on their tasks that one of them answers ends, as a
    reply. Returns (task, the Reminder it should have now: "" for none, None to leave it) for each wait ended.

    Since release 5.303 (the design workspace's ``docs/mods/speed-plan.md``, decision 1485) docs.db is asked first whether
    any wait is open on a task those captures could belong to, and nothing more is read when none is; ``model`` is the
    caller's Model as docs.db is now, used for the first wait instead of reading every table."""
    if not _may_end(conn, capture_ids):
        return []
    m = model if model is not None else Model(conn)
    out: list[tuple[str, str | None]] = []
    for cid in capture_ids:
        c = m.captures.get(cid)
        if c is None or c.discarded or not c.emails:
            continue
        for task in m.capture_tasks(c):
            w = current(m, task)
            if w is None or max(c.saved, c.filed or "") < w.since or not replied_by(m, w, c):
                continue
            out.append((task, end(conn, m, w, at, REPLY, via)))
            m = Model(conn)
    return out


def _may_end(conn: sqlite3.Connection, capture_ids: list[str]) -> bool:
    """Whether a wait not ended is on any task one of these captures may belong to (the task it made, picked or was filed
    to: ``Model.capture_tasks`` picks among those), one of the captures holding an email. More than ``ended_by_captures``
    ends, never less."""
    ids = [c for c in dict.fromkeys(capture_ids) if c]
    if not ids:
        return False
    marks = ",".join("?" * len(ids))
    return conn.execute(
        f"SELECT 1 FROM waits WHERE (ended IS NULL OR ended = '') AND task IN ("  # noqa: S608 - only placeholders
        f"SELECT created_task FROM captures WHERE id IN ({marks}) UNION SELECT task FROM captures WHERE id IN ({marks}) "
        f"UNION SELECT filed_to FROM captures WHERE id IN ({marks})) "
        f"AND EXISTS (SELECT 1 FROM capture_emails WHERE capture IN ({marks})) LIMIT 1", ids * 4).fetchone() is not None


# ---- the words (decision 580) ----
def _first(m: Model, p: str) -> str:
    name = m.person_name(p)
    return name.split()[0] if name.split() else name


def who(m: Model, w: Wait, full: bool = False) -> str:
    """"Dana", "Dana and Mike", "Dana and 2 more"; with ``full``, everyone's whole name. "the meeting" for one on a meeting."""
    if w.on_meeting:
        return THE_MEETING
    names = [m.person_name(p) if full else _first(m, p) for p in w.on]
    if not names:
        return "nobody"
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1] if full else f"{names[0]} and {len(names) - 1} more"


def day_words(stamp: str, today: date) -> str:
    """"today", "Mon" within the week, else "4 Nov"."""
    day = to_date(stamp[:10])
    n = (today - day).days
    if n <= 0:
        return "today"
    return WEEKDAYS[day.weekday()] if n < 7 else short(day, today)


def _ahead(day: date, today: date) -> str:
    """A day to come: its weekday within the week, else "24 Nov"."""
    return WEEKDAYS[day.weekday()] if 0 < (day - today).days < 7 else short(day, today)


def when_words(meeting_at: str, today: date) -> str:
    """A meeting's day and time: "Thu 14 Jan 10:00", or "Thu 14 Jan" when it's all day."""
    return " ".join([long_date(to_date(meeting_at[:10]), today), *([meeting_at[11:16]] if meeting_at[11:16] else [])])


def _meeting_words(w: Wait, today: date) -> str:
    """A wait on a meeting by its day (release 5.345, decision 1759), on the status card and a row alike."""
    at = w.meeting_at or ""
    day, clock = to_date(at[:10]), at[11:16]
    if day > today:
        return f"waiting on {THE_MEETING}, {long_date(day, today)}"
    if day == today:
        return f"{THE_MEETING} is today" + (f", {clock}" if clock else "")
    return f"{THE_MEETING} was {long_date(day, today)}"


def words(m: Model, w: Wait, today: date, row: bool = False) -> str:
    """The mark's words: "waiting on Dana since Thu · follow up Tue" (the status card), "waiting on Dana · Thu" (a row),
    "no reply from Dana since Thu" once the follow-up day has come. One on a meeting: ``_meeting_words``."""
    if w.on_meeting:
        return _meeting_words(w, today)
    since = day_words(w.since, today)
    if w.late(today):
        return f"no reply from {who(m, w)} since {since}"
    if row:
        return f"waiting on {who(m, w)} · {since}"
    follow = f" · follow up {_ahead(to_date(w.follow_up), today)}" if w.follow_up else ""
    return f"waiting on {who(m, w)} since {since}{follow}"


def tip(m: Model, w: Wait, today: date) -> str:
    """The longer words, for a tooltip: "Waiting on Dana Ortiz since Thu 12 Nov: asked Dana for the drawings. Follow up
    Tue 17 Nov.". One on a meeting names it: "Waiting on the meeting “Lift plan review”, Thu 14 Jan 10:00. Reminder Tue 12
    Jan."."""
    if w.on_meeting:
        named = f" “{w.meeting}”" if w.meeting else ""
        sooner = f" Reminder {long_date(to_date(w.remind), today)}." if w.remind and w.remind > today.isoformat() else ""
        typed = f" {own}." if (own := typed_line(w)) else ""
        return f"Waiting on {THE_MEETING}{named}, {when_words(w.meeting_at or '', today)}.{typed}{sooner}"
    line = f": {w.line.rstrip('.')}" if w.line else ""
    follow = f" Follow up {long_date(to_date(w.follow_up), today)}." if w.follow_up else " No follow-up set."
    return f"Waiting on {who(m, w, full=True)} since {long_date(to_date(w.since[:10]), today)}{line}.{follow}"


def today_words(m: Model, w: Wait | None, today: date, put: bool = False) -> str:
    """What a row on Today says of the task's wait, or "" while nothing's due: "Follow up: no reply from Dana since Thu"
    from its follow-up day (release 5.139, decision 595), "Follow up: the meeting is today, 10:00". ``put``: a reminder put
    the row there; before a meeting's day it says what the reminder was for (release 5.345, decision 1759)."""
    if w is None:
        return ""
    if w.on_meeting and not w.come(today):
        return words(m, w, today, row=True) if put else ""
    return f"Follow up: {words(m, w, today)}" if w.come(today) else ""


def row_text(m: Model, task_id: str, today: date) -> str:
    """A row's quiet mark, or "" when the task isn't waiting."""
    w = current(m, task_id)
    return words(m, w, today, row=True) if w else ""
