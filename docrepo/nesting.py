"""One way to nest (release 5.260, the design workspace's ``docs/mods/notes-tasks-plan.md``, release F: decisions 1094 to
1098), with no Qt: which of a notes page's headings count, and what the aids built on them read.

**The convention (1095).** A page has topics, not dates: level 1 is the owner's topic headings, the same few across a
project, picked from the heading list; level 2 a subtopic, where needed; bullets go two deep under them; tasks are tiles,
never headings; a meeting's page has the meeting's topics as its headings and its tasks as tiles under them.

- **Level 3 is retired**: a level 3 heading already on a page is drawn as bold words leading its line, and the page keeps
  its ``###``. Folding, the outline and a topic's reach count levels 1 and 2 (``counted``).
- **A day heading is a day line (1096)**: on the page that shows only the notes it's drawn as a quiet line with its date,
  and it's no level at all; with Show what DocRepo added on it's a heading, as before. Display only: the page keeps
  ``# Tue 10 Nov 2026``.
- **Alt+Shift+1 and 2** fold the page to that level, **Alt+Shift+0** unfolds it all (1094, ``folded_at``).
- **The sticky line** says the day and the topic the caret or the view's top is in (1097, ``where``, ``trail``).
- **Zoom** shows one topic's section alone (1098, ``section_length``); the sticky line is the way back.

Nothing here reads or writes a file.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date

#: The levels a heading can count at (1095): a topic and a subtopic.
LEVELS = (1, 2)
#: Between the parts of the sticky line's path ("Line 2 coating trial › Vendor quotes", decision 1097).
SEPARATOR = " › "
#: Between the page's title and the day it's at ("Line 2 coating trial · Thu 3 Dec", the mock's board 6).
DAY_SEPARATOR = " · "
#: Alt+Shift and these digits (1094): the level the page folds to, 0 for none folded.
FOLD_LEVELS = (0, 1, 2)


def counted(level: int, day: bool = False, day_lines: bool = False) -> int:
    """The level a line counts at for folding, the outline and a topic's reach: 1 or 2 for a heading at that level, 0 for
    anything else. A retired level 3 (or deeper) is bold words (1095); a day heading is 0 where it's drawn as a day line
    (``day_lines``: the page shows only the notes, 1096), else the level it has, as before."""
    if level not in LEVELS:
        return 0
    return 0 if day and day_lines else level


def folded_at(level: int, target: int) -> bool:
    """Whether a heading counted at ``level`` is folded when the page is folded to ``target`` (1094): Alt+Shift+1 shows the
    topics alone, every one folded; Alt+Shift+2 the topics open and their subtopics folded; Alt+Shift+0 every one open."""
    return bool(target) and level >= target


def where(above: Iterable[tuple[int, str, date | None]], days: bool = True) -> tuple[date | None, list[str]]:
    """The day and the topic path a line is at (1097), from ``above``: each line's (counted level, words, the date of a day
    line or None), from the line itself upward. The path is the nearest heading, then the nearest above it at a lower
    level, up to a level 1, topic first; the day is the nearest day line above the line, which doesn't end a topic (1096),
    looked for while ``days`` (a page that draws day lines). A line under no heading has no path."""
    path: list[tuple[int, str]] = []
    day: date | None = None
    for level, words, on in above:
        if days and on is not None and day is None:
            day = on
        if level and (not path or level < path[-1][0]):
            path.append((level, " ".join(words.split()) or "(an empty heading)"))
        if (day is not None or not days) and path and path[-1][0] == 1:
            break
    return day, [words for _level, words in reversed(path)]


def section_length(level: int, below: Iterable[int]) -> int:
    """How many lines a heading at ``level`` reaches: from ``below``, each following line's counted level, up to the next
    heading at its level or above (the end of what a fold hides, and of what a zoom shows)."""
    n = 0
    for lv in below:
        if lv and lv <= level:
            break
        n += 1
    return n


def short_day(day: date, today: date) -> str:
    """A day line's date as the sticky line says it: "Thu 3 Dec", with its year when it isn't this year's."""
    words = f"{day:%a} {day.day} {day:%b}"
    return words if day.year == today.year else f"{words} {day.year}"


def trail(title: str, path: Sequence[str], day: date | None = None, today: date | None = None) -> str:
    """The sticky line's words (1097): the page's title, the day it's at, then the topic path, "Line 2 coating trial ·
    Thu 3 Dec › Vendor quotes"."""
    head = " ".join(title.split())
    if day is not None:
        head += DAY_SEPARATOR + short_day(day, today or day)
    return SEPARATOR.join([head, *path])
