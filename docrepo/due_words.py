"""A tile's Due typed in words (release 5.246, the notes tasks plan's decision 1089, the date rule's decision).

"fri", "15 dec", "next week" or "end of month" are read as Quick edit reads its box: Parse and populate
(``parse.parse_capture``) as a new task's words, its Due first, then the first date the words hold at all, so a word
Parse and populate reads as another date ("today", "from Mon") still gives the day typed. ``read_due`` says what it read
as the task page writes a day, "Fri 11 Dec", or that it can't read the words.

It's the one reader of a tile's Due: the Tasks list's Due cell (release 5.246) and, from release B, the tile's Due bubble
(``docrepo.ui.due_edit.DueEdit`` draws it). It retires the capture window's item card Due field (``ItemCard.due``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from docrepo.dates import long_date
from docrepo.parse import find_dates, parse_capture

#: What the cell says when the words hold no date.
CANT_READ = "Can't read that as a date: try fri, 15 dec or next week"
#: "mon", "wed", "sat" and "sun" typed small and alone: a note's words leave them be ("the pump sat"), a date's box doesn't.
_SMALL_DAY = re.compile(r"((?:on|by|this|next) )?(mon|wed|sat|sun)", re.IGNORECASE)


@dataclass(frozen=True)
class DueWords:
    """What a Due's words come to: the day (None for no words or words with no date), the day as the task page writes it
    ("Fri 11 Dec", with the year when it isn't this year's), and why it isn't a day ("" when it is, or when there are no
    words, which take the Due off)."""

    day: date | None
    shown: str
    problem: str

    @property
    def iso(self) -> str:
        """The day as docs.db keeps it, "2026-12-11", or "" for none."""
        return self.day.isoformat() if self.day else ""

    @property
    def ok(self) -> bool:
        """Words that are a day, or no words at all."""
        return not self.problem


def read_due(words: str, today: date) -> DueWords:
    """Read a Due typed in words, as Quick edit reads them. Blank words are no Due."""
    said = " ".join(words.split())
    if not said:
        return DueWords(None, "", "")
    small = _SMALL_DAY.fullmatch(said)
    if small:  # release 5.339
        said = (small[1] or "") + small[2].title()
    r = parse_capture(said, "new_task", today, [], [])
    day = r.due
    if day is None:  # "today", or a day it read as another date ("from Mon", "deadline Fri"): the day typed is the Due
        hits = find_dates(said, today)
        day = hits[0].date if hits else None
    if day is None:
        return DueWords(None, "", CANT_READ)
    return DueWords(day, long_date(day, today), "")


def shown_iso(iso: str, today: date) -> str:
    """A Due kept as "2026-12-11", written as the cell shows it: "Fri 11 Dec"."""
    try:
        return long_date(date.fromisoformat(iso), today) if iso else ""
    except ValueError:
        return iso
