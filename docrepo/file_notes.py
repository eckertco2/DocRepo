"""Notes linked to files (release 5.324; the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1598
to 1603). No Qt, and nothing here writes a file or keeps anything: a link is in the notes' own words
(``<a href="document:D000012">…</a>``, ``docrepo.markup``), and what it covers is worked out from them each time.

- **What a link covers** (1600, ``cover``) follows the outline: one in a heading, everything to the next heading of its
  level or a higher one; one in a bullet, the bullets under it; one on any other line, that line. A capture's block ends a
  heading's reach, as it ends a topic's (``docrepo.topics``), so a heading in one capture never takes in the next one's
  notes. Links deeper in add to those above them. A caption, a day's heading and an empty line are nobody's notes.
- **Notes about this file** (1601, ``notes_about``): the notes a document's links cover on every live task's page, from one
  index kept with the Model (``Model.memo``), which reads only the pages that hold a link to a file.
- **A file replaced** (1603, ``version_words``): the document is the same one, so its notes stay its notes; those written
  before the day a version was replaced say which version they were written on.
- **The list ``[[`` opens** (1598, ``choices``): this capture's files, this task's, its project's, then, once something is
  typed, every file; each once, in its first group.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from typing import TYPE_CHECKING

from docrepo import markup, notes_page
from docrepo.dates import short
from docrepo.links import document_lines, own_words

if TYPE_CHECKING:
    from docrepo.model import Document, Model

#: What opens the list (decision 1598).
OPENER = "[["
#: The list's groups, in their order.
CAPTURE_FILES, TASK_FILES, PROJECT_FILES, ALL_FILES = ("This capture's files", "This task's files", "This project's files", "All files")
#: How many rows a group shows, and All files, which a word or two more narrows.
GROUP_ROWS, ALL_ROWS = 12, 20
#: The most that's read after ``[[`` as a search: further on, it's a sentence that happens to follow two brackets.
LONGEST = 60
_CAPTION_DAY = re.compile(r"^((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} \w{3} \d{4})")
_WORD_BREAK = re.compile(r"[^\w]+")


# ---- what a link covers (decision 1600) ----
@dataclass(frozen=True)
class Row:
    """A line as ``cover`` reads it, from a kept page or from an editor: ``kind`` "heading" (``level`` 1 to 3), "item" (a
    list item, ``level`` from 0), "line", "blank" or "end" (a caption or a lead line, which ends a heading's reach); and the
    files its words link to (their targets)."""

    kind: str
    level: int = 0
    files: tuple[str, ...] = ()


@dataclass(frozen=True)
class Span:
    """The lines one link covers: from ``start``, its own, to before ``end``. ``target`` is the file, as the link has it."""

    target: str
    start: int
    end: int
    heading: bool = False


def cover(rows: Sequence[Row]) -> list[Span]:
    """Each link's lines (decision 1600), in the order the links come."""
    out: list[Span] = []
    for i, r in enumerate(rows):
        if not r.files:
            continue
        end = i + 1
        if r.kind == "heading":
            while end < len(rows) and rows[end].kind != "end" and not (rows[end].kind == "heading" and rows[end].level <= r.level):
                end += 1
        elif r.kind == "item":
            while end < len(rows) and rows[end].kind == "item" and rows[end].level > r.level:
                end += 1
        while end > i + 1 and rows[end - 1].kind == "blank":
            end -= 1
        out += [Span(f, i, end, r.kind == "heading") for f in r.files]
    return out


def _row(x: notes_page.Line) -> Row:
    if x.kind == "heading":
        return Row("heading", x.level, tuple(markup.file_links(f"# {x.marked}")) if x.marked else ())
    if x.kind in ("caption", "lead"):
        return Row("end")
    if x.kind == "text":
        if not x.text.strip():
            return Row("blank")
        m = markup.LIST_LINE.match(x.text)
        files = tuple(markup.file_links(x.text))
        return Row("item", len(m.group(1)) // 2, files) if m else Row("line", 0, files)
    if x.kind == "row":
        return Row("line", 0, tuple(dict.fromkeys(f for c in notes_page.cells_of(x.text) for f in markup.file_links(c))))
    if x.level > 0:  # a picture, an attachment, a change line or a task's tile, in a list
        return Row("item", x.level - 1)
    return Row("line")


@lru_cache(maxsize=1024)
def page_spans(page: str) -> tuple[Span, ...]:
    """What each link to a file on a kept page covers, by line number."""
    return tuple(cover([_row(x) for x in notes_page.lines_of(page)])) if markup.has_file_links(page) else ()


# ---- notes about a file (decision 1601) ----
@dataclass(frozen=True)
class FileNote:
    """One link's notes about a file: the task whose page they're on, the day they were written under (None when the page
    has none above them) with the time of their capture when it's known, the link's own words, the lines it covers as
    words, and which of the page's links to this file it is, for its place (``nth``)."""

    task: str
    day: date | None
    at: str
    words: str
    lines: tuple[str, ...]
    nth: int = 0


@dataclass(frozen=True)
class DayNotes:
    """A day's notes about a file on one task."""

    day: date | None
    task: str
    notes: tuple[FileNote, ...] = field(default=())


def words_of(x: notes_page.Line) -> str:
    """A page's line as its words, with its list marker; "" for one that's nobody's notes."""
    if x.kind in ("caption", "lead", "pointer") or (x.kind == "heading" and notes_page.day_of(x.text)):
        return ""
    if x.kind == "heading":
        return x.text
    if x.kind == "row":
        return "" if notes_page.is_separator(x.text) else " | ".join(markup.to_plain(c) for c in notes_page.cells_of(x.text))
    if x.kind == "text":
        return markup.to_plain(x.text).rstrip()
    if x.kind in ("change", "set"):
        return ("  " * (x.level - 1) + "- " if x.level else "") + (x.text or x.did)
    return ("  " * (x.level - 1) + "- " if x.level else "") + x.text


@lru_cache(maxsize=1024)
def _page_notes(page: str) -> tuple[tuple[str, date | None, str, str, tuple[str, ...], int], ...]:
    """A kept page's notes about files: (document, day, the caption's capture, the link line's words, the lines, nth)."""
    spans = page_spans(page)
    if not spans:
        return ()
    lines = notes_page.lines_of(page)
    when: list[tuple[date | None, str]] = []
    day: date | None = None
    capture = ""
    for x in lines:
        if x.kind == "heading" and (d := notes_page.day_of(x.text)) is not None:
            day, capture = d, ""
        elif x.kind == "caption":
            m = _CAPTION_DAY.match(x.text)
            day, capture = (notes_page.day_of(m.group(1)) if m else None) or day, x.ref
        when.append((day, capture))
    out: list[tuple[str, date | None, str, str, tuple[str, ...], int]] = []
    seen: dict[str, int] = {}
    reach: dict[str, int] = {}
    for s in spans:
        doc = markup.document_of(s.target)
        if not doc:
            continue
        nth = seen[doc] = seen.get(doc, -1) + 1
        if s.end <= reach.get(doc, 0):  # inside what another link to the same file covers: those notes are listed already
            continue
        reach[doc] = s.end
        said = tuple(w for x in lines[s.start:s.end] if (w := words_of(x)).strip())
        out.append((doc, *when[s.start], said[0].strip() if said else "", said, nth))
    return tuple(out)


def by_document(m: Model) -> dict[str, list[FileNote]]:
    """Every document's notes, from the live tasks' pages, kept with the Model. A page with no link to a file costs a look
    for one; one that has any is read once for its words, however many Models read it."""
    def build() -> dict[str, list[FileNote]]:
        out: dict[str, list[FileNote]] = {}
        for task, page in m.pages.items():
            if not markup.has_file_links(page) or task not in m.tasks or m.tasks[task].discarded:
                continue
            for doc, day, capture, words, lines, nth in _page_notes(page):
                c = m.captures.get(capture)
                out.setdefault(doc, []).append(FileNote(task, day, c.saved if c is not None and c.saved[:10] == str(day) else "",
                                                        words, lines, nth))
        return out

    return m.memo("file_notes.by_document", build)


def notes_about(m: Model, document_id: str) -> list[DayNotes]:
    """The notes about a file (decision 1601), by day and task, the newest first; within a day and task, as the page has
    them."""
    groups: dict[tuple[date | None, str], list[FileNote]] = {}
    for n in by_document(m).get(document_id, ()):
        groups.setdefault((n.day, n.task), []).append(n)
    keys = sorted(groups, key=lambda k: (k[0] or date.min, max(n.at for n in groups[k])), reverse=True)
    return [DayNotes(day, task, tuple(groups[day, task])) for day, task in keys]


#: How many of the notes about a file its card and its preview name, and how much of each: its page has them all.
NEWEST, NEWEST_CUT = 3, 70


def newest(m: Model, document_id: str, today: date) -> tuple[list[tuple[str, int, str]], int]:
    """The newest notes about a file, for its card and its preview: (the task, which of its page's links to the file, the
    day and the note's first words), and how many more there are."""
    found = [(g, n) for g in notes_about(m, document_id) for n in g.notes]
    out = []
    for g, n in found[:NEWEST]:
        said = " ".join(n.words.split())
        said = said if len(said) <= NEWEST_CUT else said[:NEWEST_CUT - 1].rstrip() + "…"
        was = " (an older version)" if version_words(m, document_id, n) else ""
        out.append((g.task, n.nth, (f"{short(g.day, today)}: " if g.day else "") + said + was))
    return out, len(found) - len(out)


def linked_in(page: str) -> set[str]:
    """The documents a kept page links to, for the cards written with its task's pages."""
    return {doc for s in page_spans(page) if (doc := markup.document_of(s.target))}


def linked_from(models: Iterable[Model | None], task_ids: Iterable[str]) -> set[str]:
    """The documents these tasks' pages link to in any of these Models (before a change and after it): those whose cards
    may say something else now."""
    ids = list(dict.fromkeys(task_ids))
    return {doc for m in models if m is not None for t in ids if markup.has_file_links(page := m.pages.get(t) or "")
            for doc in linked_in(page)}


# ---- the version a note was written on (decision 1603) ----
def replacements(m: Model, document_id: str) -> list[tuple[str, str]]:
    """When each of a document's versions was replaced, oldest first: (the time of the save that replaced it, or its day
    alone when that isn't known; the replaced version's name)."""
    def build() -> dict[str, list[tuple[str, str]]]:
        out: dict[str, list[tuple[str, str]]] = {}
        by_doc: dict[str, list] = {}
        for f in m.copies:
            by_doc.setdefault(f.document, []).append(f)
        for doc, copies in by_doc.items():
            for f in copies:
                if not f.old or not f.replaced:
                    continue
                saves = (m.captures[g.from_capture].saved for g in copies
                         if g.id > f.id and g.task == f.task and g.from_capture in m.captures)
                at = min((s for s in saves if s[:10] == f.replaced[:10]), default=f.replaced[:10])
                out.setdefault(doc, []).append((at, f.name))
            if doc in out:
                out[doc].sort()
        return out

    return m.memo("file_notes.replacements", build).get(document_id, [])


def version_words(m: Model, document_id: str, n: FileNote) -> str:
    """"written on 2026-11-03 Rigging plan.docx, replaced since" for a note older than the version there now, else "". A
    note whose time isn't known counts from its day: written the day a version was replaced, it's taken as the new one's."""
    if n.day is None:
        return ""
    for at, name in replacements(m, document_id):
        if (n.at < at) if n.at and len(at) > 10 else (n.day.isoformat() < at[:10]):
            return f"written on {name}, replaced since"
    return ""


# ---- a link's file (decisions 1599 and 1603) ----
@dataclass(frozen=True)
class FileFacts:
    """What an editor or a page says of a link's file: its name, the words a new link gets, and whether it's there to open
    (not one DocRepo hasn't, nor one that only discarded captures brought)."""

    name: str
    words: str
    live: bool = True


def link_words(name: str, description: str | None) -> str:
    """A new link's words (decision 1599): the file's description, or its name when it has none of the owner's. On one
    line, and never ``**``, which in a capture would start an instruction: a file's name can come from someone else."""
    said = own_words(description, name) or name
    return " ".join(said.replace("**", "").split()) or name


def facts(m: Model, document_id: str) -> FileFacts | None:
    """A document's facts for a link to it, or None when DocRepo has no such document."""
    d = m.documents.get(document_id)
    if d is None:
        return None
    name = document_lines(d)[0]
    return FileFacts(name, link_words(name, d.description), not m.only_in_discarded(document_id))


# ---- the list (decision 1598) ----
@dataclass(frozen=True)
class Held:
    """A file the capture window holds: its key there (``markup.held_link``), its name and what's typed as its description."""

    key: str
    name: str
    description: str = ""
    #: The document it is already, when DocRepo knows it: that one isn't listed again under the task's files.
    document: str = ""


@dataclass(frozen=True)
class Choice:
    """One row of the list: the link's target, the file's name and description, and the words its link gets."""

    target: str
    name: str
    description: str
    words: str


@dataclass(frozen=True)
class Group:
    """A group of the list, under its title."""

    title: str
    choices: tuple[Choice, ...]


def typing(before: str) -> str | None:
    """What's typed after the last ``[[`` in the words before the caret, or None when no list is asked for: none there, the
    brackets closed again, or a sentence's length after them."""
    at = before.rfind(OPENER)
    if at < 0:
        return None
    typed = before[at + len(OPENER):]
    return None if "]" in typed or len(typed) > LONGEST or typed.startswith("  ") else typed


def _matches(hay: tuple[str, ...], typed: Sequence[str]) -> bool:
    return all(any(w.startswith(t) for w in hay) for t in typed)


def _hay(*texts: str) -> tuple[str, ...]:
    return tuple(w for w in _WORD_BREAK.split(" ".join(texts).casefold()) if w)


def _all(m: Model) -> dict[str, tuple[Choice, tuple[str, ...]]]:
    """Every file there is to link to, with the words it's found by, the newest first, kept with the Model."""
    def build() -> dict[str, tuple[Choice, tuple[str, ...]]]:
        out: dict[str, tuple[Choice, tuple[str, ...]]] = {}
        for d in reversed(list(m.documents.values())):
            if not m.only_in_discarded(d.id):
                out[d.id] = _choice(d)
        return out

    return m.memo("file_notes.all", build)


def _choice(d: Document) -> tuple[Choice, tuple[str, ...]]:
    name, second = document_lines(d)
    said = own_words(second, name)
    return Choice(markup.file_link(d.id), name, said, link_words(name, d.description)), _hay(name, said, d.name, d.id)


def _files_of(m: Model, tasks: Iterable[str]) -> list[str]:
    """The documents on these tasks, the newest first."""
    found = {f.document for t in tasks for f in m.files_of(t) if f.kind != "Old version"}
    return sorted(found, reverse=True)


def project_files(m: Model, task_id: str) -> list[str]:
    """The documents of a task's project and its work, kept with the Model: the list asks again at every key."""
    home = m.home_of(task_id)
    if home is None:
        return []
    return m.memo(f"file_notes.project:{home}", lambda: _files_of(m, m.work_of(home)))


def choices(m: Model, tasks: Sequence[str], typed: str = "", held: Sequence[Held] = ()) -> list[Group]:
    """The list's groups for what's typed (decision 1598), those with nothing left out. ``tasks``: the capture's, or the
    page's one; ``held``: the files the capture window holds, before they're saved."""
    words = _hay(typed)
    files = _all(m)
    out: list[Group] = []
    seen: set[str] = {h.document for h in held if h.document}

    def add(title: str, ids: Iterable[str], most: int) -> None:
        rows: list[Choice] = []
        for doc in ids:
            if doc in seen or doc not in files:
                continue
            choice, hay = files[doc]
            if _matches(hay, words):
                seen.add(doc)
                rows.append(choice)
                if len(rows) >= most:
                    break
        if rows:
            out.append(Group(title, tuple(rows)))

    mine = tuple(Choice(markup.held_link(h.key), h.name, own_words(h.description, h.name), link_words(h.name, h.description))
                 for h in held if _matches(_hay(h.name, h.description), words))
    if mine:
        out.append(Group(CAPTURE_FILES, mine))
    live = [t for t in tasks if t in m.tasks]
    add(TASK_FILES, (d for t in live for d in m.memo(f"file_notes.task:{t}", lambda t=t: _files_of(m, [t]))), GROUP_ROWS)
    add(PROJECT_FILES, (d for t in live for d in project_files(m, t)), GROUP_ROWS)
    if words:
        add(ALL_FILES, files, ALL_ROWS)
    return out


#: What an editor asks of its window for a link's file: its target to its facts, or None when it isn't known.
FactsOf = Callable[[str], "FileFacts | None"]
