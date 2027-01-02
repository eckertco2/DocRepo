"""A meeting that Log progress logs (release 5.345, the design workspace's ``docs/mods/log-invite-plan.md``), with no Qt and
no Outlook: what DocRepo knows of it (``Meeting``: its subject, time and place, never its people or its text), the line it
opens as (decision 1774), and the days its item can come back on Today (1770).

It comes from an invite being written or a received meeting in front in Outlook (``outlook.front_invite``), or from the .msg
of one dropped on a Today item (``docrepo.msg_meeting``). A wait on it is ``docrepo.waits``' (1755).
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from docrepo.dates import long_date
from docrepo.later import _days
from docrepo.waits import meeting_line, when_words

#: The days before the meeting that are offered, after the day itself (decision 1770), and Other…'s most.
T_DAYS = (1, 2, 3, 7)
MOST_DAYS = 365
#: The key of the meeting's own day; a T-day's is its number of days, "2".
THE_DAY = "day"


@dataclass(frozen=True)
class Meeting:
    """A meeting's subject, time and place (decisions 1761 and 1767). Times are local wall-clock times, to the minute;
    None for one that couldn't be read."""

    subject: str = ""
    start: datetime | None = None
    end: datetime | None = None
    all_day: bool = False
    place: str = ""

    @property
    def day(self) -> date | None:
        return self.start.date() if self.start is not None else None

    @property
    def at(self) -> str:
        """Its day and time as a wait keeps them (``waits.meeting_at``): "2027-01-14 10:00", or the day alone for an all-day
        one; "" when its time isn't known."""
        if self.start is None:
            return ""
        return self.start.strftime("%Y-%m-%d" if self.all_day else "%Y-%m-%d %H:%M")

    def is_over(self, now: datetime) -> bool:
        """Whether it has been: an all-day one once its day has passed, another once it has ended (or, with no end read, begun)."""
        if self.start is None:
            return False
        if self.all_day:
            return self.start.date() < now.date()
        return (self.end if self.end is not None and self.end > self.start else self.start) <= now

    def can_wait(self, now: datetime) -> bool:
        """Whether an item can wait on it (decision 1772): its time is known and it isn't over. One under way since
        yesterday can't: its day, the follow-up, has gone."""
        return self.start is not None and self.start.date() >= now.date() and not self.is_over(now)

    def same_time(self, other: Meeting) -> bool:
        """Whether it's still the meeting the window showed, for Enter (decision 1764): its subject and time."""
        return (self.subject, self.at, self.end if not self.all_day else None) == (
            other.subject, other.at, other.end if not other.all_day else None)

    def when(self, today: date) -> str:
        """"Thu 14 Jan 10:00 to 11:00", "Thu 14 Jan, all day", or "" when it isn't known."""
        if self.start is None:
            return ""
        if self.all_day:
            return f"{long_date(self.start.date(), today)}, all day"
        words = when_words(self.at, today)
        if self.end is None or self.end <= self.start:
            return words
        same = self.end.date() == self.start.date()
        return f"{words} to {self.end:%H:%M}" if same else f"{words} to {long_date(self.end.date(), today)} {self.end:%H:%M}"

    def words(self) -> str:
        """The subject for a capture's text or a task's title: its words may be someone else's, so any ``@``, ``#`` or ``**``
        in them is made inert, as a sorter's words are."""
        from docrepo.sort_apply import _inert

        return _inert(self.subject)

    def line(self, today: date) -> str:
        """The update's line as the window opens on it (decision 1774): "Meeting: Lift plan review, Thu 14 Jan 10:00"."""
        return meeting_line(self.words(), self.at, today)


@dataclass(frozen=True)
class Choice:
    """A day the item can come back on Today: ``key`` is ``THE_DAY`` or a T-day's number, ``label`` the chip's words."""

    key: str
    label: str
    day: date


def workday_before(day: date, workdays: Collection[int]) -> date:
    """``day``, or the last workday before it when it's a day off."""
    days = _days(workdays)
    while day.weekday() not in days:
        day -= timedelta(days=1)
    return day


def t_day(meeting_day: date, n: int, today: date, workdays: Collection[int]) -> date | None:
    """``n`` calendar days before the meeting, a day off moved to the workday before it; None when that's today or gone."""
    if not 1 <= n <= MOST_DAYS:
        return None
    day = workday_before(meeting_day - timedelta(days=n), workdays)
    return day if day > today else None


def choices(meeting: Meeting, today: date, workdays: Collection[int]) -> list[Choice]:
    """What the Today row offers (decision 1770): the meeting's day, never moved, then T-1, T-2, T-3 and T-7, each with its
    date. One that's today or gone isn't offered (nor the day itself, when the meeting is today); two on one date show once."""
    day = meeting.day
    if day is None or day <= today:
        return []
    out = [Choice(THE_DAY, f"On the day, {long_date(day, today)}", day)]
    for n in T_DAYS:
        on = t_day(day, n, today, workdays)
        if on is not None and all(c.day != on for c in out):
            out.append(Choice(str(n), f"T-{n}, {long_date(on, today)}", on))
    return out


def read_days(text: str) -> int | None:
    """Other…'s box: a whole number of days before the meeting, 1 to 365 ("5" or "T-5"); None for anything else."""
    words = text.strip().upper().removeprefix("T-").strip()
    if not (words.isascii() and words.isdigit() and len(words) <= 3):
        return None
    n = int(words)
    return n if 1 <= n <= MOST_DAYS else None
