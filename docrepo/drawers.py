"""A made tile's drawers (release 5.259, the design workspace's ``docs/mods/notes-tasks-plan.md``, release C: decision 1092,
with T9 and 1101), with no Qt: what each one shows.

A made tile on a notes page has two marks at its line's right end, **Notes** and **Updates**, and a click on one, or
Alt+Down, opens its **drawer** under the line (``docrepo.ui.tile_drawer``):

- **Notes** is the tile's task's own page, drawn as the page draws it (quiet while Show what DocRepo added is off, release
  5.201's decisions 890 to 896: no days, captions or DocRepo's update blocks; since release 5.266, release K, no files
  saved to the task, only a file placed among a capture's words, a file dropped on the page and a picture), its first
  ``NOTES_LINES`` lines (``note_lines``). A project's Meetings heading (release 5.266) opens a meeting's page in one too;
- **Updates** is its History's updates (release 5.203, decisions 901 and 921: the owner's own words), the newest
  ``UPDATES`` (``updates``), and how many there are in all, the count its mark shows.

A drawer is read-only and never part of the page: nothing here writes anything.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from docrepo import markup, notes_page
from docrepo.dates import long_date, to_date
from docrepo.stories import Event, history

#: How many of the page's lines the Notes drawer shows (decision 1092); "Open its page" has the rest.
NOTES_LINES = 12
#: How many updates the Updates drawer shows, the newest first (decision 1092); "All updates" has the rest.
UPDATES = 3


@dataclass(frozen=True)
class NoteLine:
    """One line of a Notes drawer. ``kind``: "heading" (``level`` 1 to 3), "day" (a day's heading, with Show what DocRepo
    added on), "text" (its words, with ``marker``, "•", "1." or a check box's "☐" or "☑", and ``level``, a list item's
    depth from 1), "task" (a task line: its task's title and ``state``), "files" (a file, its name), "picture",
    "row" (a table's row, its cells) or "quiet" (a caption, a pointer, a lead or set line: what DocRepo wrote)."""

    kind: str
    words: str
    level: int = 0
    marker: str = ""
    state: str = ""


@dataclass(frozen=True)
class Said:
    """One update in an Updates drawer: the day it was written (ISO), its words, and its state chip's words when the same
    update changed the state ("Closed", "Work started")."""

    day: str
    words: str
    state: str = ""

    def day_words(self, today: date) -> str:
        """"Wed 9 Dec", with the year when it isn't this year's."""
        return long_date(to_date(self.day), today)


@dataclass(frozen=True)
class Drawers:
    """A made tile's two drawers: its page's first lines (``more`` when it has others), and its newest updates with how
    many updates its History has in all (``count``, its mark's number)."""

    notes: tuple[NoteLine, ...] = ()
    more: bool = False
    updates: tuple[Said, ...] = ()
    count: int = 0


def _text_line(text: str) -> NoteLine | None:
    """A text line's words, its list marker and depth taken off; None for an empty line (only spacing, in a drawer)."""
    placed = markup.placed_of(text)
    if placed is not None:  # a picture or a file among the words (release 5.255)
        return NoteLine("picture" if placed.kind == "picture" else "files", placed.name)
    plain = markup.to_plain(text)
    m = markup.LIST_LINE.match(plain)
    level, marker = 0, ""
    if m:
        level = len(m.group(1)) // 2 + 1
        marker = f"{m.group(3)}." if m.group(3) else "•"
        plain = plain[m.end():]
    check = markup.CHECK.match(plain)
    if check:
        marker = "☑" if check.group(1) in "xX" else "☐"
        plain = plain[check.end():]
    plain = plain.strip()
    return NoteLine("text", plain, level, marker) if plain else None


def file_name(text: str) -> str:
    """A file line's file's name: its words after "File: ", up to its description (", the vendor's datasheet")."""
    words = text.removeprefix("File: ")
    m = re.search(r"\.[A-Za-z0-9]{1,5}(?=, )", words)
    return words[:m.end()] if m else words.partition(", ")[0]


def _row(text: str) -> NoteLine | None:
    """A table's row as its cells' words; None for its rule (``|---|``) or an empty row."""
    cells = [c.strip() for c in text.strip().strip("|").split("|")]
    if all(not c.strip("-: ") for c in cells):
        return None
    words = " · ".join(w for w in (markup.to_plain(c).strip() for c in cells) if w)
    return NoteLine("row", words) if words else None


def note_lines(body: str, quiet: bool, own=None, titles=None, most: int = NOTES_LINES, placed=None) -> tuple[tuple[NoteLine, ...], bool]:
    """A page's first ``most`` lines as a Notes drawer shows them, and whether it has more. ``quiet``: the page as the
    owner reads it with Show what DocRepo added off (release 5.201): no day headings, captions, set or lead lines, an
    update-only capture's block as DocRepo added it left out (``own(capture_id, lines_after)``: how many of the lines after
    a caption are it, ``quiet_notes.Added.own``), and since release 5.266 no file saved to the task: a file line only when
    ``placed(document_id)`` says its capture placed it among words of its own (``quiet_notes.placed``), a file dropped on
    the page and a picture each a line of its own, with no "Files:" line for a run of them. ``titles(task_id)``: a task
    line's task's title and state, or None for one that's gone. Empty lines are spacing, and aren't counted."""
    lines = notes_page.lines_of(body)
    out: list[NoteLine] = []
    i, n = 0, len(lines)

    def add(x: NoteLine | None) -> bool:
        if x is not None:
            out.append(x)
        return len(out) > most

    while i < n:
        x = lines[i]
        k = x.kind
        if k == "heading" and notes_page.day_of(x.text) is not None:
            if not quiet and add(NoteLine("day", x.text)):
                break
        elif k == "heading":
            if add(NoteLine("heading", markup.to_plain(x.text).strip(), x.level)):
                break
        elif k == "caption":
            if quiet:
                i += 1 + (own(x.ref, lines[i + 1:]) if own is not None and x.ref else 0)
                continue
            if add(NoteLine("quiet", x.text)):
                break
        elif k in ("set", "lead"):
            if not quiet and add(NoteLine("quiet", f"{x.text} {x.did}".strip() if x.did else x.text)):
                break
        elif k == "pointer":
            if add(NoteLine("quiet", x.text)):
                break
        elif k == "change":
            words = x.text if quiet or not x.did else f"{x.text} · {x.did}"
            if add(NoteLine("text", words, x.level, "•" if x.level else "")):
                break
        elif k == "task":
            found = titles(x.ref) if titles is not None and x.ref else None
            title, state = found if found else (x.text, "")
            if add(NoteLine("task", title, x.level, state=state)):
                break
        elif k == "file" and quiet:
            if placed is not None and x.ref and placed(x.ref) and add(NoteLine("files", file_name(x.text))):
                break  # a file placed among the words (release 5.255); any other saved file isn't drawn (5.266)
        elif k == "attachment" and quiet:
            if add(NoteLine("files", x.text.removeprefix("File: "))):
                break  # a file dropped on the page: its line, its description the list item under it
        elif k in ("file", "attachment"):
            if add(NoteLine("quiet", x.text)):
                break
        elif k == "picture":
            if add(NoteLine("picture", x.text)):
                break
        elif k == "row":
            if add(_row(x.text)):
                break
        elif add(_text_line(x.text)):
            break
        i += 1
    return tuple(out[:most]), len(out) > most


def updates(events: Sequence[Event], most: int = UPDATES) -> tuple[tuple[Said, ...], int]:
    """A task's History's updates (``stories.history``: the owner's own words, release 5.203), the newest ``most`` first,
    and how many there are: the number its History's fold says ("3 updates", decision 921). How the task began isn't an
    update, so it's neither shown nor counted."""
    said = [e for e in history(list(events)) if e.kind == "update"]
    out = []
    for e in reversed(said[-most:] if most else []):
        words = e.main or " ".join(e.facts) or ("" if e.state_words else "Updated, with no field changes.")
        out.append(Said(e.at[:10], " ".join(words.split()), e.state_words))
    return tuple(out), len(said)


def facts(body: str, events: Sequence[Event], quiet: bool, own=None, titles=None, placed=None) -> Drawers:
    """Both drawers of a made tile, from its task's page (``body``, as docs.db keeps it) and its story (``events``,
    ``Stories.story``); ``placed`` as ``note_lines`` takes it."""
    lines, more = note_lines(body, quiet, own, titles, placed=placed)
    said, count = updates(events)
    return Drawers(lines, more, said, count)
