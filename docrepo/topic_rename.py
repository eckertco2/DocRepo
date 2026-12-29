"""Rename topic… (release 5.260; the design workspace's ``docs/mods/notes-topics-plan.md``, decision 718 and its pitfall
P12, built with ``docs/mods/notes-tasks-plan.md``'s decision 1099): how drift already typed is merged, "Vendors" into
"Vendor".

On a topic's row in All notes By topic, every heading of that topic on the pages All notes reads (the task and every live
task under it, its meetings' pages too; with Include inner projects off, its work: ``topics.band_tasks``) is listed. A
heading is the topic's when its path, the topic headings in force over it by decision 708's reach, is the topic's, case and
spacing aside (``topics.sections``), so "Schedule" under "Vendor" isn't "Schedule" under "Outage" (P4). The owner sees each,
ticked, with the words it'll have, and the ticked ones are renamed: only their words change, each at its level, and each
page keeps the rest. A level 1 topic renamed takes the topics under it along, so they merge with the other's.

The pages are saved together as the owner's edits are (``edits._save_pages``: docs.db and each day's version in one
transaction, then search, the documents' descriptions and each Task.md), as Tidy the notes saves them; nothing is deleted,
and capture.md keeps the words as typed. Undo puts each page back while it's still as the rename left it
(``edits.undo_tidy_notes``). A heading changed since it was listed is left as it is.

Nothing here touches Qt; ``docrepo.ui.rename_topic`` is its preview.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from docrepo import edits, markup, notes_page, topics
from docrepo.model import Model
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: What the command is called, on a topic's row in All notes' outline.
NAME = "Rename topic…"


@dataclass(frozen=True)
class Found:
    """A heading of the topic: the page it's on (a task's ID), its line's place on the page (from 0), its level, its words
    as typed, its path as typed, and the day it's dated by (None when the page says none)."""

    page: str
    line: int
    level: int
    words: str
    path: tuple[str, ...]
    day: date | None


def key_of(path: Sequence[str]) -> tuple[str, ...]:
    """A path as a topic is matched by: each heading's words, case and spacing aside (decision 708)."""
    return tuple(topics.same(w) for w in path)


def topic_at(g: topics.Grouped, anchor: str) -> tuple[topics.Topic, int] | None:
    """The topic a By topic outline's anchor names ("topic:<band's task>:<n>", ``topics.topic_anchor``), with its level
    as the outline draws it; None when there's no such topic now."""
    kind, _, rest = anchor.partition(":")
    band_id, _, n = rest.rpartition(":")
    if kind != "topic" or not n.isdigit():
        return None
    band = next((b for b in g.bands if b.task == band_id), None)
    ordered = band.ordered() if band is not None else []
    return ordered[int(n)] if int(n) < len(ordered) else None


def scope(m: Model, task_id: str, stop_at_projects: bool = False) -> list[str]:
    """The pages a rename reads: those All notes reads for the task, in tree order (``topics.band_tasks``)."""
    return topics.band_tasks(m, task_id, stop_at_projects)[0]


def headings(m: Model, pages: Sequence[str], key: Sequence[str]) -> list[Found]:
    """Every heading of the topic ``key`` (a path as matched) on these pages, page by page in their order, each page's in
    its order."""
    want = tuple(key)
    out: list[Found] = []
    for page_id in pages:
        page = m.pages.get(page_id, "")
        if not page:
            continue
        lines = [i for i, x in enumerate(notes_page.lines_of(page)) if x.kind == "heading"]
        for h in topics.sections(page, page_id):
            if key_of(h.path) == want and 0 <= h.n < len(lines):
                out.append(Found(page_id, lines[h.n], h.level, h.words, h.path, h.day))
    return out


def problem(words: str) -> str:
    """Why a topic can't be given these words, or "": none at all, or a day's, which would read as a day heading."""
    if not words.split():
        return "Type the topic's new words."
    if notes_page.day_of(words):
        return "A topic can't be named as a day: it would read as a day heading."
    return ""


def _heading(words: str, level: int, files: Sequence[str]) -> str:
    """A renamed heading's line. The files it linked to (release 5.324) stay linked, as they say what the notes under it are
    about: the first by its new words, any other by one of the last of them."""
    kept = markup.escape_inline(words)  # read back as these very words
    if not files:
        return markup.heading_line(kept, level)
    each = kept.split()
    last = each[max(1, len(each) - len(files) + 1):]
    pieces = [(" ".join(each[:len(each) - len(last)]), files[0])]
    for word, target in zip(last, files[1:]):
        pieces += [(" ", ""), (word, target)]
    return f"{'#' * level} {markup.heading_marked(pieces)}"


def renamed(page: str, found: Sequence[Found], words: str) -> tuple[str, int]:
    """A page with these headings given ``words``, each at its own level; a line that's no longer that heading (the page
    changed since) is left. The page, and how many headings changed."""
    lines = page.split("\n")
    n = 0
    for f in found:
        if not 0 <= f.line < len(lines):
            continue
        x = notes_page.read_line(lines[f.line])
        if x.kind != "heading" or x.level != f.level or topics.heading_words(x.text) != f.words:
            continue
        new = _heading(words, f.level, markup.file_links(lines[f.line]))
        if new != lines[f.line]:
            lines[f.line] = new
            n += 1
    return "\n".join(lines), n


def rename(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, chosen: Sequence[Found], words: str, at: datetime
           ) -> tuple[edits.Outcome, list[tuple[str, str, str]]]:
    """Rename the chosen headings to ``words`` (decision 718): each page saved as the owner's edit, all together. Returns
    what it said, and each page before and after, for Undo (``edits.undo_tidy_notes``)."""
    why = problem(words)
    if why:
        raise edits.EditError(why)
    words = " ".join(words.split())
    m = Model(conn)
    by_page: dict[str, list[Found]] = {}
    for f in chosen:
        by_page.setdefault(f.page, []).append(f)
    bodies: dict[str, str] = {}
    undo: list[tuple[str, str, str]] = []
    n = 0
    for page_id, found in by_page.items():
        if page_id not in m.tasks:
            continue
        before = m.pages.get(page_id, "")
        after, done = renamed(before, found, words)
        if done:
            bodies[page_id] = after
            undo.append((page_id, before, after))
            n += done
    out = edits.Outcome("")
    if bodies:
        edits._save_pages(conn, data_root, fs, bodies, at, out)  # the owner's edits of several pages at once, as Tidy's
    pages = len(bodies)
    if n:
        where = f"{m.task(next(iter(bodies))).title}'s notes" if pages == 1 else f"{pages} pages"
        out.message = f"Renamed {n} heading{'s' if n != 1 else ''} on {where} to {words}."
    else:
        out.message = "Nothing changed: those headings have those words already, or changed since."
    log.info("renamed %d topic headings on %d notes pages", n, pages)
    return out, undo
