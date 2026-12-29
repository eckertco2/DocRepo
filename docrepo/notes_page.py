"""A task's notes page (release 5.25; the notes page plan in the design workspace, decisions 95 to 120).

Each task has one page, where its notes are read, written and edited. It's kept in docs.db (``task_pages``) as markup,
one line a block, and printed into Task.md. Its lines are DocRepo's markup (``docrepo.markup``: text with its marks, and
list items) and three more kinds:

- a heading: ``# ``, ``## `` or ``### `` and its text, at levels 1 to 3 (decision 118). Any text will do; one that
  reads as a date ("Thu 8 Oct 2026") is a day heading, which new captures can go under (decision 119);
- a caption: a line that's one link to a capture, ``[Thu 8 Oct 2026 · 10:42 am · Note](capture:C000101)``. It starts
  the capture's block and dates it (decisions 109 and 120);
- a file line: a line that's one link to a document, ``[File: Pump spec.docx, the vendor's datasheet](document:D000012)``
  (decision 96).
- since release 5.143 (the notes consolidation plan's decisions 613 and 614): a **pointer line**, one link to where lines
  of the page went, ``[Fill media order · 2 lines moved there](moved:T000023/M20261113091500)``, and on that page their
  **lead line**, ``[Moved from the notes of Cooling tower kickoff · Tue 3 Nov](from:T000021/M20261113091500)``, the two
  paired by the move's key; a meeting's ``#task`` section points to its item's capture, ``(moved:T000022/C000033)``;
- since release 5.150 (the notes syntax plan's decisions 653 and 654): a **change line**, a line of notes whose operators
  did what they say, as its words and then what it did, ``[Rigging plan](change:T000012) · Due Mon 30 Nov · Lead Tom
  Becker`` (a list item when its line was one, ``- [Seals look worn](change:T000010) · Rigging``), and the **set line**
  under a made task's first line on its own page, ``[Set from Pump trial's notes](set:T000010) · Due Fri 23 Oct ·
  Rigging``; ``docrepo.page_lines`` says when a line is one;
- since release 5.27 (decisions 124 to 128): a **picture**, a list item that's one picture of a document,
  ``- ![Picture 2026-10-27 1042.png](document:D000031)``, and an **attachment**, a list item that's one link to a
  document, ``- [File: Pump curve.pdf](document:D000032)``, each with its description as the list item under it; and a
  **table**, Markdown's rows (``| Part | Qty |``, ``|---|---|``), one line of text a cell, a cell's ``|`` escaped.

A line of text that would read as one of them starts with a backslash (``\\#``, ``\\[``, ``\\|``). A link's text
escapes ``]`` and ``\\`` with a backslash.

Captures add their blocks when they're saved or filed (``add_capture``), each at the end of the page, or under the
heading for its day when the task uses day headings, in date order (decisions 97, 113 and 119). Discarding a capture
takes its block off again if it hasn't been edited there (decision 106). The owner's edits come from the browse tool
(``put``). Each change keeps the page as it stood at the end of that day (``task_page_versions``, decision 103).
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache

from docrepo import items, markup, page_lines
from docrepo.config import Settings
from docrepo.dates import long_date, stamp, to_date
from docrepo.db import transaction
from docrepo.model import Capture, Model
from docrepo.text import is_file_line

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DAY = re.compile(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})")
HEADING = re.compile(r"^(#{1,3}) (.*)$")
LINK = re.compile(r"^\[((?:[^\]\\]|\\.)*)\]\((capture|document|task|moved|from):([A-Z]\d+(?:/[A-Z][0-9-]+)?)\)$")
_LINK_KINDS = {"capture": "caption", "document": "file", "task": "task", "moved": "pointer", "from": "lead"}
#: A change line or a set line (release 5.150): its list marker, if it has one, its words as a link to its task, and what
#: it did after them.
CHANGE = re.compile(r"^((?:  )*- )?\[((?:[^\]\\]|\\.)*)\]\((change|set):(T\d+)\)((?: · .*)?)$")
#: Between a change line's words and each thing it did.
DOT = " · "
#: A pointer's or a lead line's ref: the task, then the move's key ("M" and when, or a meeting item's capture).
_PAIR = re.compile(r"^(T\d+)/([A-Z][0-9-]+)$")
#: A picture or an attachment on the page (release 5.27): a list item that's one picture of, or link to, a document.
ITEM = re.compile(r"^((?:  )*)- (!?)\[((?:[^\]\\]|\\.)*)\]\(document:(D\d+)\)$")
#: The kinds of file a page shows as a picture.
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp")
_UNESCAPE = re.compile(r"\\([\]\\])")
#: A line that's only stored # tasks (release 5.32): ``#[Installation](T000008)``, with a colon or a full stop at most.
_OWN_HEADING = re.compile(r"(?:#\[[^\]\n]+\]\(T\d+\)[\s:.]*)+")
_TASK_REF = re.compile(r"\]\((T\d+)\)")
#: A task line under a tile (release 5.245, the design workspace's ``docs/mods/notes-tasks-plan.md``, decision 1085): a
#: task line as a list item, ``  - [Ring Tom Becker](task:T000232)``, a tile's subtask drawn under it. A task line at the
#: page's left, ``[Book the crane](task:T000231)``, is ``LINK``'s, as before.
TASK_ITEM = re.compile(r"^((?:  )*)- \[((?:[^\]\\]|\\.)*)\]\(task:(T\d+)\)$")
#: The operator a tile to make is written with (release 5.245, decision 1083).
TILE_OP = "**task, "
#: A tile to make on a page (release 5.245, decision 1083): an item line, ``- **task, Book the crane``, as the page's
#: markup keeps it, its two stars escaped (``- \*\*task, Book the crane``). Its list level is the tile's depth, plus one.
#: Only as ``tile_line`` writes it, so a page reads back as it was kept: ``**t,``, no space after the comma, or spaces
#: before or after the name, stay words.
TILE = re.compile(r"^((?:  )*)- \\\*\\\*task, (\S(?:.*\S)?)$")


@dataclass(frozen=True)
class Line:
    """One line of a page, read: a "heading", a "caption", a "file" line, a "task" line (one link to a task made from
    the notes, release 5.83), a "pointer" or a "lead" line (release 5.143), a "change" or a "set" line (release 5.150), a
    "picture", an "attachment", a table's "row" or a line of "text"."""

    kind: str
    text: str        # a heading's or a link's text, in words; a text line's markup; a row as it's kept
    level: int = 0   # a heading's level, 1 to 3; a picture's, attachment's or change line's list level, from 1 (0: none)
    ref: str = ""    # a caption's capture, a task or change line's task, or a file line's, picture's or attachment's document
    did: str = ""    # a change or set line's words after its link: what it did, "Due Mon 30 Nov · Lead Tom Becker"
    marked: str = ""  # a heading's words as the page keeps them, when a link to a file is among them (release 5.324)


# ---- reading and writing lines ----
def read_line(line: str) -> Line:
    m = HEADING.match(line)
    if m:
        text = m.group(2)
        return Line("heading", markup.heading_words(text), len(m.group(1)), marked=text if markup.has_file_links(text) else "")
    m = CHANGE.match(line)
    if m:
        level = len(m.group(1)) // 2 if m.group(1) else 0  # "- " is level 1
        return Line(m.group(3), _UNESCAPE.sub(r"\1", m.group(2)), level, m.group(4), m.group(5)[len(DOT):])
    m = LINK.match(line)
    if m:
        return Line(_LINK_KINDS[m.group(2)], _UNESCAPE.sub(r"\1", m.group(1)), ref=m.group(3))
    m = ITEM.match(line)
    if m:
        return Line("picture" if m.group(2) else "attachment", _UNESCAPE.sub(r"\1", m.group(3)), len(m.group(1)) // 2 + 1, m.group(4))
    m = TASK_ITEM.match(line)
    if m:  # a task line as a list item (release 5.245): a tile's subtask, at its list level
        return Line("task", _UNESCAPE.sub(r"\1", m.group(2)), len(m.group(1)) // 2 + 1, m.group(3))
    if line.startswith("|"):
        return Line("row", line)
    if line.startswith(("\\#", "\\[", "\\|")):
        line = line[1:]
    return Line("text", line)


def lines_of(page: str) -> list[Line]:
    return [read_line(line) for line in page.split("\n")] if page else []


def heading_line(text: str, level: int, marked: str = "") -> str:
    """A heading's line from its words, or from its words as the page keeps them (``Line.marked``), links to files in them."""
    return f"{'#' * max(1, min(level, 3))} {marked or markup.escape_heading_words(text)}"


def _link_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("]", "\\]").replace("\n", " ")


def caption_line(text: str, capture_id: str) -> str:
    return f"[{_link_text(text)}](capture:{capture_id})"


def task_line(text: str, task_id: str, level: int = 0) -> str:
    """A task made from the notes, as one line on the page they came from (release 5.83, the task pane review's R4b). At a
    list ``level`` of 2 or more (release 5.245), a list item at that level: a tile's subtask, drawn under it."""
    head = "  " * (level - 1) + "- " if level > 1 else ""
    return f"{head}[{_link_text(text)}](task:{task_id})"


def tile_line(words: str, depth: int = 0) -> str:
    """A tile to make, as a page keeps it (release 5.245, decision 1083): an item line at list level ``depth`` + 1,
    ``- \\*\\*task, Book the crane``. ``words`` is its name as markup; a tile with no name is an empty line."""
    return "  " * max(0, depth) + "- " + markup.escape_inline(TILE_OP) + words if words.strip() else ""


def tile_of(line: str) -> tuple[int, str] | None:
    """A page line that's a tile to make: its depth (0 at the left) and its name as markup; else None."""
    m = TILE.match(line)
    return (len(m.group(1)) // 2, m.group(2)) if m else None


def tile_depth(level: int) -> int:
    """A task line's tile depth from its list level: 0 at the page's left or at level 1, one more for each level after."""
    return max(0, level - 1)


def tile_level(depth: int) -> int:
    """A made tile's task line's list level from its depth: 0, at the page's left, for a tile at the left (as task lines
    always were), else its depth plus one."""
    return depth + 1 if depth > 0 else 0


def task_line_text(model: Model, task_id: str, today: date) -> str:
    """"Task: Rigging plan · Mike Ortiz · due Wed 14 Oct": the task's title, its first lead or assignee, and its due date."""
    t = model.tasks.get(task_id)
    if t is None:
        return f"Task: {task_id}"
    who = next((model.person_name(p) for p in [*t.leads, *t.assignees]), "")
    parts = [f"Task: {t.title}", *([who] if who else []), *([f"due {long_date(to_date(t.due), today)}"] if t.due else [])]
    return " · ".join(parts)


def task_lines(lines: list[str], made: list[tuple[str, list[str]]], model: Model, today: date) -> list[str]:
    """``lines`` with each task made from them (``made``: the task and its item's own page lines) as one task line in
    the item's place, its parameters kept in the item's capture (R4b): a meeting's page lists its follow-ups, not their
    text. An item whose lines aren't found as written is left as it is."""
    out = list(lines)
    for task_id, item in made:
        item = _trim_end(list(item))
        while item and not item[0].strip():
            item = item[1:]
        n = len(item)
        if not n:
            continue
        # A tile's subtask stays under it (release 5.245, decision 1085): a task line at the item's list level from 2.
        lead = markup.LIST_LINE.match(item[0])
        level = len(lead.group(1)) // 2 + 1 if lead else 0
        for i in range(len(out) - n + 1):
            if out[i:i + n] == item:
                out[i:i + n] = [task_line(task_line_text(model, task_id, today), task_id, level)]
                break
    return out


# ---- a follow-up's own line read as one line (release 5.293, the design workspace's docs/mods/task-lines-plan.md) ----
#: A page line's list lead: its indent, then a list mark as the markup keeps it ("- ", an unformatted capture's "\- ",
#: "1. ", "\* ", "• "), a checklist's box after it. Group 2 is the mark, None for a line with none.
LIST_LEAD = re.compile(r"^([ \t]*)((?:\\?-|\\?\*|•|\d+\\?[.)])[ \t]+(?:\[[ xX]\][ \t]+)?)?")
#: A lead word left at a title's end once the date after it went to Due, "…with Tom and Mike, Target" (decision 1415).
_TITLE_LEAD_WORD = re.compile(r"[\s,;:]+(?:target(?:ed)?|due|by)\Z", re.I)
#: What stands between the people at a line's start and its words: "Priya Shah: book…", "@Tom Becker, book…".
_AFTER_PEOPLE = re.compile(r"[\s,;:]*")
#: A subject's verb after the people at a line's start, as a title leaves it out: "Tom Becker to book the crane".
_SUBJECT_VERB = re.compile(r"(?:to|will|should|needs?\s+to|has\s+to|is\s+going\s+to|must|can)\s+", re.I)
#: An @ and a name at a line's start that the people list doesn't know (decision 1414).
_UNKNOWN_AT = re.compile(r"@(?:L\.)?[^\s@,;:]+")
#: Between a title and the task's people after it, only spaces or a comma; between two of them, "and" or "&" too.
_TITLE_GAP = re.compile(r"[\s,]*")
_PEOPLE_GAP = re.compile(r"[\s,]*(?:(?:and|&)\s+)?", re.I)
_AND = re.compile(r"(?:and|&)\s+", re.I)


def title_words(title: str) -> str:
    """A task's title as a line's words are matched against it (decision 1415): spacing aside, a lead word left at its end
    ("Target", "Targeted", "Due", "By", after a comma or a space) taken off."""
    title = " ".join(title.split())
    return _TITLE_LEAD_WORD.sub("", title) or title


def _words_re(words: str, end: str = r"(?!\w)") -> re.Pattern[str]:
    """``words`` matched with spacing and case aside, ending where a word ends (``end``) when they end in a letter or digit."""
    return re.compile(r"\s+".join(re.escape(w) for w in words.split()) + (end if words[-1:].isalnum() else ""), re.I)


def _people_re(model: Model, task_id: str) -> re.Pattern[str] | None:
    """A task's leads and assignees as a line names them (decision 1414): each one's name or an alias, an ``@`` (or the
    lead's ``@L.``) before it or not, or with an ``@`` the first word of their name, as "@Priya" was typed before
    release 5.150. None for a task with none."""
    t = model.tasks[task_id]
    named: set[str] = set()
    first: set[str] = set()
    for p in dict.fromkeys([*t.leads, *t.assignees]):
        person = model.people.get(p)
        name = " ".join(model.person_name(p).split())
        named.update(x for x in [name, *(" ".join(a.split()) for a in (person.aliases if person else []))] if x)
        if len(name.split()) > 1:
            first.add(name.split()[0])
    if not named:
        return None

    def alternatives(names: set[str]) -> str:
        return "|".join(r"\s+".join(re.escape(w) for w in n.split()) for n in sorted(names, key=len, reverse=True))

    at = r"(?:@L\.|@)"
    # Atomic: the longest name that's there is the one taken, so "Priya Shah's" isn't read as "Priya" and "Shah's".
    return re.compile(rf"(?>{at}?(?:{alternatives(named)})" + (rf"|{at}(?:{alternatives(first)})" if first else "") + r")(?![\w'’])", re.I)


def one_line(model: Model, task_id: str, text: str) -> tuple[str, str, str] | None:
    """A follow-up's own first line, as the line its task's link stands for (release 5.293, the design workspace's
    ``docs/mods/task-lines-plan.md``, decisions 1412 to 1416): (its list lead as typed, the link's words, the rest).

    ``text`` is the line as kept on the follow-up's page (markup). Its list lead (an indent and a list mark) comes off: the
    task's circle stands in its place. The task's people come off its start, any number of them in any order, an ``@``
    before any (``_people_re``), an ``@`` and a name the people list doesn't know too. Then the task's title
    (``title_words``), spacing and case aside: where the line starts with it, the link's words are those words as typed,
    and the task's people straight after them, with only spaces or a comma between, come off too, as release 5.150 leaves
    "Structural survey of the fan deck Priya Shah". The rest is what follows, exactly as typed (markup, its marks kept),
    its full stop or comma too (1413); a name anywhere else in it stays. A line that doesn't start with the title (a task
    renamed since, 1416) gives the title as the link's words and the whole line, the people off, as the rest, a space
    before it. None when the task isn't known or no words are left at all."""
    t = model.tasks.get(task_id)
    words = title_words(t.title) if t is not None else ""
    if not words:
        return None
    lead = LIST_LEAD.match(text).group(0)
    body = markup.text_of(text[len(lead):])  # a line kept from reading as a heading, without its backslash
    plain = markup.plain_line(body)
    people = _people_re(model, task_id)
    title = _words_re(words)
    at, took, hit = 0, False, None
    while True:
        at = _AFTER_PEOPLE.match(plain, at).end() if took else at
        hit = title.match(plain, at)
        if hit is None and took and (verb := _SUBJECT_VERB.match(plain, at)):
            hit = title.match(plain, verb.end())
        if hit is not None:
            break
        who = (people.match(plain, at) if people else None) or _UNKNOWN_AT.match(plain, at)
        if who is None and took and people is not None and (joined := _AND.match(plain, at)):
            who = people.match(plain, joined.end())  # "Priya Shah and Tom Becker send…"
        if who is None:
            break
        at, took = who.end(), True
    if hit is None:  # a task renamed since (1416): its title, then the line's words
        if not plain[at:].strip():
            return None
        return lead, words, " " + markup.tail(body, at)
    end, after = hit.end(), False
    while people is not None:
        who = people.match(plain, (_PEOPLE_GAP if after else _TITLE_GAP).match(plain, end).end())
        if who is None:
            break
        end, after = who.end(), True
    return lead, plain[hit.start():hit.end()], markup.tail(body, end)


def change_line(words: str, task_id: str, did: str, level: int = 0) -> str:
    """A change line (release 5.150, decision 654): a line of notes as its words without the operators, a link to the task
    it changed, and what it did: ``[Rigging plan](change:T000012) · Due Mon 30 Nov · Lead Tom Becker``. ``level``: its
    list level when its line was a list item."""
    head = "  " * (level - 1) + "- " if level > 0 else ""
    return f"{head}[{_link_text(words)}](change:{task_id})" + (f"{DOT}{did}" if did else "")


def set_line(words: str, task_id: str, did: str) -> str:
    """The line under a made task's first line on its own page (decision 653): what the notes' operators set on it,
    ``[Set from Pump trial's notes](set:T000010) · Due Fri 23 Oct · Rigging``, a link to the notes' page."""
    return f"[{_link_text(words)}](set:{task_id})" + (f"{DOT}{did}" if did else "")


def pointer_line(text: str, task_id: str, key: str) -> str:
    """Where lines of the page went (release 5.143, decision 613): "Fill media order · 2 lines moved there", one link to
    the task they're on now and the move's key. A meeting's ``#task`` section points the same way (decision 614), its
    key the item's capture."""
    return f"[{_link_text(text)}](moved:{task_id}/{key})"


def lead_line(text: str, task_id: str, key: str) -> str:
    """The line before lines moved onto a page (decision 613): "Moved from the notes of Cooling tower kickoff · Tue 3
    Nov", one link to the page they came from and the move's key."""
    return f"[{_link_text(text)}](from:{task_id}/{key})"


def pair_of(ref: str) -> tuple[str, str] | None:
    """A pointer's or a lead line's (task, key)."""
    m = _PAIR.match(ref)
    return (m.group(1), m.group(2)) if m else None


def moved_block(page: str, key: str) -> tuple[int, int] | None:
    """The lines a move put on a page: its lead line, and the lines after it to the next day heading, caption, lead line
    or pointer line; as (first, end). None when it isn't there."""
    lines = lines_of(page)
    start = next((i for i, x in enumerate(lines) if x.kind == "lead" and (pair_of(x.ref) or ("", ""))[1] == key), None)
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and not (lines[end].kind in ("caption", "lead", "pointer") or (lines[end].kind == "heading" and day_of(lines[end].text))):
        end += 1
    while end > start + 1 and lines[end - 1].kind == "text" and not lines[end - 1].text.strip():
        end -= 1
    return start, end


def pointer_index(page: str, key: str) -> int | None:
    """Where a page's pointer line with this key is."""
    return next((i for i, x in enumerate(lines_of(page)) if x.kind == "pointer" and (pair_of(x.ref) or ("", ""))[1] == key), None)


def section_pointers(lines: list[str], named: list[tuple[str, str, str, list[str]]], model: Model) -> list[str]:
    """Decision 614 (release 5.143): in a meeting's notes, each note, update or decision a ``#task`` made (``named``: its
    capture, its task, its kind and its own page lines) is one pointer line on the meeting's page in its lines' place,
    with the ``#task`` heading line just above it when that names the same task; its words are on the task's page, under
    its caption. Release 5.8 copied them onto both pages. Lines not found as written are left as they are."""
    out = list(lines)
    for capture_id, task_id, kind, item in named:
        item = _trim_end(list(item))
        while item and not item[0].strip():
            item = item[1:]
        n = len(item)
        if not n:
            continue
        title = model.tasks[task_id].title if task_id in model.tasks else task_id
        for i in range(len(out) - n + 1):
            if out[i:i + n] == item:
                first = i - 1 if i > 0 and _plain_words(out[i - 1]) == _plain_words(f"#{title}") else i
                count = sum(1 for x in item if x.strip())
                words = {"decision": "a decision there", "update": "an update there"}.get(kind) or f"{count} line{'s' if count != 1 else ''} there"
                out[first:i + n] = [pointer_line(f"{title} · {words}", task_id, capture_id)]
                break
    return out


def file_line(text: str, document_id: str) -> str:
    return f"[{_link_text(text)}](document:{document_id})"


def item_line(kind: str, text: str, document_id: str, level: int = 1) -> str:
    """A picture's or an attachment's line (release 5.27)."""
    return f"{'  ' * max(0, level - 1)}- {'!' if kind == 'picture' else ''}[{_link_text(text)}](document:{document_id})"


def text_line(line: str) -> str:
    """A line of markup as a page keeps it: one that would read as a heading, a link, a picture or a table's row starts
    with a backslash."""
    return ("\\" + line if HEADING.match(line) or LINK.match(line) or ITEM.match(line) or CHANGE.match(line) or TASK_ITEM.match(line)
            or line.startswith(("\\#", "\\[", "|", "\\|")) else line)


# ---- tables (release 5.27, decision 128) ----
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_SEPARATOR = re.compile(r"^\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?$")


def is_separator(row: str) -> bool:
    return bool(_SEPARATOR.match(row.strip()))


def cells_of(row: str) -> list[str]:
    """A table row's cells, as markup, a ``\\|`` back to ``|``."""
    inner = row.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip().replace("\\|", "|") for c in _CELL_SPLIT.split(inner)]


def row_line(cells: list[str]) -> str:
    """A table row from its cells' markup, each ``|`` escaped, so the row reads back as the same cells."""
    return "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |"


def separator_line(columns: int) -> str:
    return "|" + "|".join(["---"] * columns) + "|"


def write(lines: list[Line]) -> str:
    out = []
    for x in lines:
        if x.kind == "heading":
            out.append(heading_line(x.text, x.level, x.marked))
        elif x.kind == "caption":
            out.append(caption_line(x.text, x.ref))
        elif x.kind == "task":
            out.append(task_line(x.text, x.ref, x.level))
        elif x.kind == "file":
            out.append(file_line(x.text, x.ref))
        elif x.kind in ("pointer", "lead"):
            out.append(f"[{_link_text(x.text)}]({'moved' if x.kind == 'pointer' else 'from'}:{x.ref})")
        elif x.kind == "change":
            out.append(change_line(x.text, x.ref, x.did, x.level))
        elif x.kind == "set":
            out.append(set_line(x.text, x.ref, x.did))
        elif x.kind in ("picture", "attachment"):
            out.append(item_line(x.kind, x.text, x.ref, x.level))
        elif x.kind == "row":
            out.append(x.text)
        else:
            out.append(text_line(x.text))
    return "\n".join(out)


# ---- days and captions ----
def day_title(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]} {d.year}"


def day_of(text: str) -> date | None:
    """The date a heading's text reads as ("Thu 8 Oct 2026"), if it's a day heading."""
    m = DAY.fullmatch(text.strip())
    if not m:
        return None
    try:
        return date(int(m.group(4)), MONTHS.index(m.group(3)) + 1, int(m.group(2)))
    except ValueError:
        return None


def clock(t: datetime) -> str:
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def caption_label(stories, c: Capture, task_id: str) -> str:
    """What a capture is, on its caption: "Note", "New task", "Update: Due date moved to Fri 23 Oct.", "Email from Tom
    Becker: Re: impeller delivery", "Decision from the notes of Weekly meeting 22 Oct", "Meeting notes"."""
    item = stories.note_item(c, task_id)
    kind, _, did = item.lead.partition(" · ")
    if c.item == "notes":
        return "Meeting notes"
    if c.from_notes:
        what = "New task" if c.item == "task" else kind
        return f"{what} from the notes of {item.from_title}" if item.from_title else what
    if c.created_task == task_id:
        return "New task"
    if kind == "Update":
        did = did.removeprefix("Update: ").replace("New update.", "").strip()
        return f"Update: {did}" if did else "Update"
    if kind.startswith("Email"):
        about = "; ".join(e.description for e in c.emails if e.description)  # round 7's item 93
        label = f"{kind}: {c.title}" if c.title else kind
        return f"{label} – {about}" if about else label
    return kind


def caption_text(c: Capture, label: str) -> str:
    saved = datetime.fromisoformat(c.saved)
    return f"{day_title(saved.date())} · {clock(saved)} · {label}"


# Each is a function of one line's words alone, and the capture window asks again for every line at every key (release 5.307).
_plain = lru_cache(maxsize=8192)(markup.to_plain)
_escaped = lru_cache(maxsize=8192)(markup.escape)
_file_line = lru_cache(maxsize=8192)(is_file_line)


def own_heading(line: str, task_id: str) -> bool:
    """Whether a line of a capture's stored text is a # heading naming only ``task_id``. On that task's own page it says
    nothing, so it's left out (the knowledge base's decision 28, release 5.32); capture.md keeps it."""
    words = _plain(line).strip()
    return bool(_OWN_HEADING.fullmatch(words)) and set(_TASK_REF.findall(words)) == {task_id}


def capture_markup(c: Capture, content: str | None, title: str = "", own: str | None = None,
                   rewrite: Mapping[int, str] | None = None) -> list[str]:
    """A capture's note text as page lines (``note_markup``)."""
    return note_markup(content, c.formatted, title, own, rewrite)


def note_markup(content: str | None, formatted: bool, title: str = "", own: str | None = None,
                rewrite: Mapping[int, str] | None = None) -> list[str]:
    """Note text, as a capture or the capture window keeps it, as page lines: its names as written (``@Tom Becker``),
    its file and link lines left out (they're file lines on the page), and empty lines at its ends dropped. A new task's
    text that's only its title isn't repeated (decision 115). Its headings are the page's headings, at the level they
    were typed (release 5.28, the mods log round 4's decision 132). On ``own``'s page, a # heading naming only that task
    is left out (release 5.32). ``rewrite`` gives a page line for a line of the text by its number, written as it is:
    a change line, or a made task's words without its operators (release 5.150, ``page_lines``). A line with a link to a
    file keeps it (release 5.324): a made task's on the words it was on; a line that would be a change line, which can't
    hold a link, stays as it was typed."""
    if not content:
        return []
    rewrite = rewrite or {}
    raw = content.split("\n")
    unstored = items.unstore(content)
    shown = unstored.split("\n") if formatted else [_escaped(x) for x in unstored.split("\n")]
    kept: list[tuple[str, bool]] = []  # each line, and whether it's a page line already
    for i, line in enumerate(shown):
        if own and i < len(raw) and own_heading(raw[i], own):
            continue
        if i in rewrite and markup.has_file_links(line):
            now = read_line(rewrite[i])
            kept.append((text_line(markup.relink(now.text, line)), True) if now.kind == "text" else (line, False))
        elif i in rewrite:
            kept.append((rewrite[i], True))
        elif not _file_line(_plain(line).strip()):
            kept.append((line, False))
    while kept and not kept[0][1] and not kept[0][0].strip():
        kept.pop(0)
    while kept and not kept[-1][1] and not kept[-1][0].strip():
        kept.pop()
    if title and len(kept) == 1:
        line, done = kept[0]
        words = markup.to_plain(read_line(line).text) if done and read_line(line).kind == "text" else None if done else markup.to_plain(line)
        if words is not None and re.sub(r"\.\Z", "", words.strip()) == title.strip() and not markup.has_file_links(line):
            return []  # with a link to a file (release 5.324) it says more than the title
    return [line if done else markup.heading_kept(line) if markup.heading_of(line) else text_line(markup.text_of(line))
            for line, done in kept]


def _plain_words(line: str) -> str:
    return " ".join(markup.to_plain(line).split()).rstrip(".").casefold()


def captionless(c: Capture, label: str, text: list[str], model: Model) -> bool:
    """Whether a capture's block has no caption (release 5.83, the task pane review's R4): one that was made on the page,
    or one with no words of its own beyond its files, whose caption would only say "File" (or "Note", or "Update"
    with nothing changed), which its day heading and file lines say already. A caption that names an email, a change
    or where an item came from stays."""
    if c.page_made:
        return True
    return not text and bool(c.document_ids) and label in ("File", "Note", "Update")


def has_caption(lines: list[str]) -> bool:
    return any(read_line(x).kind == "caption" for x in lines)


def _same_line(line: str) -> str:
    """A line's words, to find an item's line in its notes: its names as written, without marks, spaces run together."""
    return " ".join(markup.to_plain(items.unstore(line)).split())


def sub_bullet_tree(model: Model, stories, c: Capture, task_id: str, content: str | None) -> tuple[str, bool] | None:
    """Decision 446 (release 5.120): a task made from a sub-bullet in the notes (``c``, the item's capture, on the page of
    ``task_id``, the task it made) has the whole bullet tree its top bullet heads as its notes: the tree as the notes
    have it, and whether that's markup. None for any other capture, or when its first line isn't found as a sub-bullet in
    its notes. The item's capture.md keeps its own lines, so the notes' page still finds them for its task line (R4b)."""
    if not (c.from_notes and c.item == "task" and c.created_task == task_id and content):
        return None
    notes = model.captures.get(c.from_notes)
    first = next((x for x in content.split("\n") if x.strip()), "")
    text = typed_content(notes, stories.content_of(notes.id)) if notes is not None else None
    if not text or items.list_level(first) < 1:
        return None
    lines, key = text.split("\n"), _same_line(first)
    for i, line in enumerate(lines):
        if items.list_level(line) >= 1 and _same_line(line) == key:
            span = items.bullet_tree(lines, i)
            return ("\n".join(lines[span[0]:span[1]]), notes.formatted) if span else None
    return None


def rewrite_of(model: Model, stories, c: Capture, task_id: str, content: str | None) -> page_lines.Rewrite:
    """What release 5.150 writes otherwise in a capture's block on ``task_id``'s page (``page_lines.capture_rewrite``):
    its change lines, or a made task's own line and set line. ``stories.settings`` names the reference fields."""
    settings = getattr(stories, "settings", None) or Settings()
    return page_lines.capture_rewrite(model, c, task_id, content, settings, stories.content_of)


def _in_tree(tree: str, first: str, rw: page_lines.Rewrite) -> dict[int, str]:
    """A made task's own line, rewritten, at its place in the bullet tree its page shows (release 5.120)."""
    if not rw.lines:
        return {}
    line = next(iter(rw.lines.values()))
    key = _same_line(first)
    return next(({i: line} for i, x in enumerate(tree.split("\n")) if _same_line(x) == key), {})


def block(model: Model, stories, c: Capture, task_id: str, content: str | None, rewrite: bool = True,
          made_lines: bool = True, made_from: Mapping[str, Sequence[Capture]] | None = None) -> list[str]:
    """A capture's block on a task's page (decisions 96, 114, 115, 120): its caption, its note text in full, and a file
    line for each of its files. ``content`` is its typed text: an email's own text stays with the email. Since release
    5.83 (the task pane review's R4 and R4b): text that only repeats a file's description isn't written, a block with no
    words of its own beyond its files has no caption, and a task made from the notes is one task line where its
    lines were. Since release 5.120 (decision 446), a task made from a sub-bullet in the capture window's notes has its
    whole bullet tree as its block's text on its own page (``sub_bullet_tree``). Since release 5.150 (decisions 653 and
    654) a line whose operators did what they say is a change line, and a made task's own line loses its operators, with
    a set line under it (``page_lines``); ``rewrite`` False gives the block as it was written before, and ``made_lines``
    False as it was before release 5.83, its items' lines as typed (Tidy the notes reads old pages so). ``made_from``, the
    captures made from each capture's words by its ID (``from_notes``), saves reading every capture for each block
    (release 5.201, ``quiet_notes.Added``); the block is the same with it or without."""
    tree = sub_bullet_tree(model, stories, c, task_id, content)
    rw = rewrite_of(model, stories, c, task_id, content) if rewrite else page_lines.NONE
    if tree:
        first = next((x for x in (content or "").split("\n") if x.strip()), "")
        text = note_markup(tree[0], tree[1], "", task_id, _in_tree(tree[0], first, rw))
    else:
        text = capture_markup(c, content, c.title if c.created_task == task_id else "", task_id, rw.lines)
    docs = [model.documents[d] for d in c.document_ids if d in model.documents]
    descriptions = {_plain_words(d.description) for d in docs if d.description and not made_up(d.description, d.name)}
    words = [w for x in text if not _placed(x) and (w := _plain_words(x))]  # a picture's or a file's line isn't words (5.255)
    if words and all(w in descriptions for w in words):
        text = []
    text += list(rw.after)
    source = model.captures.values() if made_from is None else made_from.get(c.id, ())
    made = [(x.created_task, note_markup(stories.content_of(x.id), x.formatted, "", task_id))
            for x in source if x.from_notes == c.id and x.item == "task" and x.created_task]
    if made and made_lines:
        text = task_lines(text, made, model, stories.today)
    if c.item == "notes":  # a meeting's #task sections point to their tasks' pages (release 5.143, decision 614)
        named = [(x.id, x.task, x.item, note_markup(stories.content_of(x.id), x.formatted, "", task_id))
                 for x in sorted(model.captures.values(), key=lambda x: x.id)
                 if x.from_notes == c.id and x.item in ("note", "update", "decision") and x.task and x.task != task_id and not x.discarded]
        if named:
            text = section_pointers(text, named, model)
    label = caption_label(stories, c, task_id)
    shown, placed, words = in_place(text, c, model)
    if placed and not words:  # only its files, among no words of its own: a run of file lines, as before release 5.255
        shown = [line for line in shown if line.strip()]
    out = [] if captionless(c, label, words, model) else [caption_line(caption_text(c, label), c.id)]
    out += shown
    for d in c.document_ids:
        doc = model.documents.get(d)
        if doc is not None and d not in placed:
            out += document_lines(c, doc)
    return out


def document_lines(c: Capture, doc) -> list[str]:
    """A capture's file on its block: a picture (or a file put on the page) as a list item, its description under it
    (decisions 124 to 126), a description DocRepo made up an empty line, to be written; any other file as a file line,
    its description after its name."""
    if c.page_made or is_picture(c, doc.name):
        kind = "picture" if doc.name.lower().endswith(PICTURES) else "attachment"
        return [item_line(kind, doc.name if kind == "picture" else f"File: {doc.name}", doc.id),
                "  - " + ("" if made_up(doc.description, doc.name) else markup.escape_inline(" ".join((doc.description or "").split())))]
    return [file_line(f"File: {doc.name}" + (f", {doc.description}" if doc.description else ""), doc.id)]


def _placed(line: str) -> markup.Placed | None:
    """A page line of a capture's text that's a picture's or a file's line from the capture window (release 5.255)."""
    if "](document:D" not in line:
        return None
    x = read_line(line)
    return markup.placed_of(x.text) if x.kind == "text" else None


def in_place(text: list[str], c: Capture, model: Model) -> tuple[list[str], set[str], list[str]]:
    """A block's text with each picture and file put among its words in the capture window (release 5.255, the design
    workspace's ``docs/mods/notes-tasks-plan.md``, release G, decision 1108) written where it sits, as its line after
    the text would be (``document_lines``); the documents written so, which aren't written after the text again; and the
    text's lines with words, without them, which decide its caption as before. A text with no such line (every capture
    saved before) is as it was."""
    if not any("](document:D" in line for line in text):
        return text, set(), text
    out: list[str] = []
    words: list[str] = []
    placed: set[str] = set()
    for line in text:
        p = _placed(line)
        doc = model.documents.get(p.document) if p is not None and p.document else None
        if doc is None or doc.id in placed:
            out.append(line)
            if line.strip():
                words.append(line)
            continue
        placed.add(doc.id)
        out += document_lines(c, doc)
    return out, placed, words


def is_picture(c: Capture, name: str) -> bool:
    """A capture's file the page shows as a picture: one of PICTURES, but not an email's (its pictures are mostly
    signatures and logos, so they stay file lines)."""
    return c.source != "outlook_email" and name.lower().endswith(PICTURES)


def made_up(description: str | None, name: str) -> bool:
    """Whether a description is one DocRepo made up (release 5.5's default), not the owner's words."""
    d = (description or "").strip()
    return not d or d == name or any(f" – {how} {kind} – {name}" in d for how in ("Attached", "Pasted")
                                     for kind in ("picture", "document", "link"))


def descriptions(page: str) -> dict[str, str]:
    """The descriptions a page gives its pictures and attachments: the list item under each, as words (release 5.27,
    decision 125). An empty one gives "", for the description DocRepo makes up."""
    lines, out = lines_of(page), {}
    for i, x in enumerate(lines):
        if x.kind in ("picture", "attachment") and x.ref not in out:
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            m = markup.LIST_LINE.match(nxt.text) if nxt is not None and nxt.kind == "text" else None
            if m and len(m.group(1)) // 2 + 1 == x.level + 1:
                out[x.ref] = " ".join(markup.to_plain(nxt.text[m.end():]).split())
            else:
                out[x.ref] = ""
    return out


def document_ids(page: str) -> set[str]:
    """The documents a page shows: its pictures, attachments and file lines."""
    return {x.ref for x in lines_of(page) if x.kind in ("picture", "attachment", "file")}


def typed_content(c: Capture, content: str | None) -> str | None:
    """The capture's own typed text, from its content text: an email's text is the email's, so an email capture has none."""
    return None if c.source == "outlook_email" else content


# ---- placing blocks ----
def _trim_end(raw: list[str]) -> list[str]:
    while raw and not raw[-1].strip():
        raw = raw[:-1]
    return raw


_read_cached = lru_cache(maxsize=16384)(read_line)  # a line's reading is a function of its words alone (Line is frozen)


@dataclass(frozen=True)
class _Parsed:
    """A page's lines and what placing a block asks of them, read once per page's words (release 5.307, decision 1489):
    the capture window asks again at every key typed, and the page doesn't change while the owner types."""

    raw: tuple[str, ...]
    read: tuple[Line, ...]
    days: tuple[tuple[int, date], ...]  # each day heading's line and day
    heads: tuple[int, ...]              # each heading's line


@lru_cache(maxsize=8)
def _parsed(page: str) -> _Parsed:
    raw = tuple(page.split("\n")) if page else ()
    read = tuple(_read_cached(x) for x in raw)
    days = tuple((i, d) for i, x in enumerate(read) if x.kind == "heading" and (d := day_of(x.text)))
    return _Parsed(raw, read, days, tuple(i for i, x in enumerate(read) if x.kind == "heading"))


def add_block(page: str, new: list[str], day: date, day_headings: bool) -> str:
    """The page with a block added: at the end, or, with day headings, at the end of its day's lines, or under a new
    heading for its day put in date order among the day headings (decisions 97, 113 and 119). A day's lines run to the
    next day heading, whatever headings of the owner's or the captures' own come between (release 5.28, decision 132)."""
    if not day_headings:
        return "\n".join(_trim_end(page.split("\n") if page else []) + new)
    parsed = _parsed(page)
    raw, days = list(parsed.raw), parsed.days
    same = next((i for i, d in days if d == day), None)
    if same is not None:
        end = next((i for i, _ in days if i > same), len(raw))
        while end > same + 1 and not raw[end - 1].strip():
            end -= 1
        return "\n".join(raw[:end] + new + raw[end:])
    later = next((i for i, d in days if d > day), None)
    head = [heading_line(day_title(day), 1)]
    if later is None:
        return "\n".join(_trim_end(raw) + head + new)
    return "\n".join(raw[:later] + head + new + raw[later:])


def _same_words(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


@dataclass(frozen=True)
class Landing:
    """Where one of a note's headings went (release 5.94): under the page's last heading, which has its words ("under"),
    or at the page's end under its own heading ("end"), with whether a heading with its words is higher up."""

    words: str
    how: str
    higher_up: bool = False


def place_note(page: str, note: list[str], day: date) -> tuple[str, list[str]]:
    """The page with a note from the capture window on it, which is no capture: ``place_note_where`` without the
    landings. Returns the page and the headings the note went under, in order, for Save's message."""
    out, under, _ = place_note_where(page, note, day)
    return out, under


def place_note_where(page: str, note: list[str], day: date) -> tuple[str, list[str], list[Landing]]:
    """The page with a note from the capture window on it, which is no capture (release 5.69, the notes workspace plan's
    decision 345, with release 5.94's simpler rule, the review of 2026-11-06, F13, taken 2026-11-06). New text goes at
    the end of the page. Each of the note's headings goes under the page's heading with the same words (case and spacing
    aside) only when that heading is the page's last heading; otherwise it goes at the page's end under its own heading,
    at the level it was typed, even when a heading with its words is higher up (the footer says so). The note's lines
    under none of its headings go under the day's heading, at the end of the day's lines, as a capture's block does
    (``add_block``), which is the page's end unless a later day follows. Returns the page, the headings the note went
    under, in order, for Save's message, and where each of its headings went, for the capture window's sentence."""
    loose: list[str] = []
    # Each of the note's headings: its level, its words, its lines, and its words as kept when they link to a file (5.324).
    sections: list[tuple[int, str, list[str], str]] = []
    for x in note:
        line = read_line(x)
        if line.kind == "heading":
            sections.append((line.level, line.text, [], line.marked))
        elif sections:
            sections[-1][2].append(x)
        else:
            loose.append(x)

    def trimmed(lines: list[str]) -> list[str]:
        lines = _trim_end(lines)
        while lines and not lines[0].strip():
            lines = lines[1:]
        return lines

    out, under, landed = page, [], []
    loose = trimmed(loose)
    if loose:
        out = add_block(out, loose, day, True)
        under.append(day_title(day))
    for level, words, lines, marked in sections:
        lines = trimmed(lines)
        parsed = _parsed(out)
        raw, read, heads = list(parsed.raw), parsed.read, parsed.heads
        last = heads[-1] if heads else None
        # A heading that links to a file covers what's under it (release 5.324), so its lines never go under one that doesn't.
        same_files = set(markup.file_links(f"# {marked}")) <= set(markup.file_links(f"# {read[last].marked}")) if last is not None else False
        if last is not None and _same_words(read[last].text, words) and same_files:  # the page's last heading: under it, at the page's end
            end = len(raw)
            while end > last + 1 and not raw[end - 1].strip():
                end -= 1
            out = "\n".join(raw[:end] + lines + raw[end:])
            under.append(read[last].text)
            landed.append(Landing(read[last].text, "under"))
            continue
        higher = any(_same_words(read[i].text, words) for i in heads)
        out = "\n".join(_trim_end(raw) + [heading_line(words, level, marked)] + lines)
        under.append(words)
        landed.append(Landing(words, "end", higher))
    return out, list(dict.fromkeys(under)), landed


def _file_run(lines: list[Line], start: int, refs: set[str]) -> int:
    """The end of a run of file, picture and attachment lines of ``refs`` from ``start``, each with its description
    list item under it."""
    end = start
    while end < len(lines):
        x = lines[end]
        if x.kind in ("file", "picture", "attachment") and x.ref in refs:
            end += 1
            if end < len(lines) and lines[end].kind == "text" and markup.LIST_LINE.match(lines[end].text) and x.kind != "file":
                end += 1  # a picture's or attachment's description
            continue
        break
    return end


def find_block(page: str, capture_id: str, refs: Sequence[str] = ()) -> tuple[int, int] | None:
    """Where a capture's block is: from its caption to the next caption or heading, or, for a capture with no caption
    (release 5.83), its run of file lines for ``refs``, its documents."""
    lines = lines_of(page)
    start = next((i for i, x in enumerate(lines) if x.kind == "caption" and x.ref == capture_id), None)
    if start is None:
        wanted = set(refs)
        start = next((i for i, x in enumerate(lines) if x.kind in ("file", "picture", "attachment") and x.ref in wanted), None)
        return (start, _file_run(lines, start, wanted)) if start is not None else None
    end = start + 1
    while end < len(lines) and lines[end].kind not in ("caption", "heading"):
        end += 1
    return start, end


def remove_block(page: str, capture_id: str, as_added: list[str], force: bool = False, refs: Sequence[str] = ()) -> tuple[str, str]:
    """The page without a capture's block, and what happened: "removed", "edited" (left on the page, as the owner
    changed it there, unless ``force``) or "absent" (decision 106). A day heading left with nothing under it goes too."""
    span = find_block(page, capture_id, refs)
    if span is None:
        return page, "absent"
    raw = page.split("\n")
    start, end = span
    here = _trim_end(raw[start:end])
    if not force and here != _trim_end(list(as_added)):
        return page, "edited"
    out = raw[:start] + raw[end:]
    if start > 0:
        prev = read_line(out[start - 1])
        nxt = read_line(out[start]) if start < len(out) else None
        if prev.kind == "heading" and day_of(prev.text) and (nxt is None or (nxt.kind == "heading" and nxt.level <= prev.level)):
            out = out[:start - 1] + out[start:]
    return "\n".join(out), "removed"


def merge(base: str, ours: str, theirs: str, day_headings: bool) -> str:
    """Two writers (the plan's "Two writers at once"): the owner's unsaved page (``ours``) with what changed in docs.db
    since it was loaded (``base`` to ``theirs``). A capture's block added there is added here, in its place; one taken
    off there (a discard) comes off here too, unless the owner has changed it."""
    known = set(capture_ids(base))
    ours_ids = set(capture_ids(ours))
    out = ours
    raw = theirs.split("\n")
    covered: set[int] = set()
    for cid in capture_ids(theirs):
        start, end = find_block(theirs, cid)
        covered.update(range(start, end))
        if cid in known or cid in ours_ids:
            continue
        when = day_of(read_line(raw[start]).text.split(" · ")[0]) or date.today()
        out = add_block(out, _trim_end(raw[start:end]), when, day_headings)
    # A block with no caption (release 5.83): its file lines, new there, come in under the day they sit under there.
    new_docs = document_ids(theirs) - document_ids(base) - document_ids(ours)
    lines = lines_of(theirs)
    i, day = 0, date.today()
    while i < len(lines):
        x = lines[i]
        if x.kind == "heading" and (d := day_of(x.text)):
            day = d
        if i not in covered and x.kind in ("file", "picture", "attachment") and x.ref in new_docs:
            end = _file_run(lines, i, new_docs)
            out = add_block(out, _trim_end(raw[i:end]), day, day_headings)
            i = end
            continue
        i += 1
    base_raw = base.split("\n")
    for cid in known - set(capture_ids(theirs)):
        span = find_block(base, cid)
        if span:
            out = remove_block(out, cid, base_raw[span[0]:span[1]])[0]
    return out


def lead_captures(page: str) -> set[str]:
    """The captures a page's lead lines name as their key: a From the meeting block's (release 5.289), whose key is its
    follow-up's item capture. A move's key is "M" and a time (``edits.move_key``), never a capture's ID."""
    return {pair[1] for x in lines_of(page) if x.kind == "lead" and (pair := pair_of(x.ref)) and re.fullmatch(r"C\d+", pair[1])}


def on_page(model: Model, task_id: str, page: str, stories=None) -> set[str]:
    """The captures whose blocks are on a task's page: those with a caption there, those made on the page (release
    5.27) whose picture or attachment is there, and, given ``stories`` to read their text, those whose block has no
    caption (release 5.83) and whose file lines are there. Since release 5.289 a follow-up's item capture whose From the
    meeting block is there, the key of its lead line (decision 1394; the design workspace's
    ``docs/mods/meeting-settle-plan.md``, call H3), so its task's captures don't offer to add its block again."""
    docs = document_ids(page)
    captions = set(capture_ids(page)) | lead_captures(page)
    made = set()
    for c in model.notes_of(task_id):
        if c.id in captions or not set(c.document_ids) & docs:
            continue
        if c.page_made:
            made.add(c.id)
        elif stories is not None:
            if not has_caption(block(model, stories, c, task_id, typed_content(c, stories.content_of(c.id)), rewrite=False)):
                made.add(c.id)
        elif set(c.document_ids) <= docs:  # without its text to read (Task.md): every file line there, and no caption
            made.add(c.id)
    return captions | made


def capture_ids(page: str) -> list[str]:
    return [x.ref for x in lines_of(page) if x.kind == "caption"]


def words(page: str) -> str:
    """The page in words, for search: headings, captions and file lines as their text, and markup without its marks.
    Pointer and lead lines (release 5.143) aren't words of the page: they say where its lines went, or came from, so the
    moved words are found once, on their page."""
    out = []
    for x in lines_of(page):
        if x.kind in ("pointer", "lead"):
            continue
        if x.kind == "row":
            if not is_separator(x.text):
                out.append(" ".join(markup.to_plain(c) for c in cells_of(x.text)))
        elif x.kind in ("change", "set"):  # release 5.150: its words and what it did
            out.append(DOT.join(w for w in (x.text, x.did) if w))
        else:
            out.append(markup.to_plain(x.text) if x.kind == "text" else x.text)
    return "\n".join(out)


def _file_words(text: str, name: Callable[[str], str], heading: bool = False) -> str:
    """Some of a page's markup with each link to a file (release 5.324) as its words, then the file's name and its ID, as
    "the vendor's plan (file: Rigging plan.docx, D000012)": what an agent reading the page needs, as the document has a card
    of its own (``file_cards``)."""
    if not markup.has_file_links(text):
        return text
    segments = ([(w, frozenset({markup.LINK + t} if t else ()), None) for w, t in markup.heading_segments(text)] if heading
                else markup._segments_raw(text))
    out: list[tuple[str, frozenset[str], str | None]] = []
    for i, (words, marks, colour) in enumerate(segments):
        target = markup.link_of(marks)
        if not markup.is_file(target):
            out.append((words, marks, colour))
            continue
        out.append((words, frozenset(k for k in marks if not k.startswith(markup.LINK)), colour))
        doc = markup.document_of(target)
        if doc and (i + 1 == len(segments) or markup.link_of(segments[i + 1][1]) != target):
            out.append((f" (file: {', '.join(x for x in (markup.escape_inline(name(doc)), doc) if x)})", frozenset(), None))
    return markup.marks_text(out)


def task_md(page: str, capture_link: Callable[[str], str | None], document_link: Callable[[str], str | None] = lambda _: None,
            task_link: Callable[[str], str | None] = lambda _: None, own: str = "",
            document_name: Callable[[str], str] = lambda _: "") -> list[str]:
    """The page as Task.md prints it, under "## Notes": headings two levels down, captions as links to the capture's
    capture.md, task lines as links to the task's Task.md (``task_link``), pictures as pictures and attachments as
    links to their files (``document_link``), change lines as their words (a link to the task they changed, unless it's
    ``own``, the page's) and what they did in italics, a set line in italics, and the rest as it's kept (its markup, and a
    table's rows, read as Markdown). A link to a file in the words (release 5.324) is its words, then the file it names:
    "the vendor's plan [file: Rigging plan.docx, D000012]" (``document_name``)."""
    out = []
    for x in lines_of(page):
        if x.kind in ("change", "set"):  # release 5.150 (decisions 653 and 654)
            target = task_link(x.ref) if x.ref != own else None
            words = markup.escape_inline(x.text).replace("[", "\\[").replace("]", "\\]")
            linked = f"[{words}]({target})" if target and words else words
            did = markup.escape_inline(x.did)
            if x.kind == "set":
                out.append(f"_{linked}{DOT}{did}_" if did else f"_{linked}_")
                continue
            head = "  " * (x.level - 1) + "- " if x.level > 0 else ""
            out.append(head + DOT.join(w for w in (linked, f"_{did}_" if did else "") if w))
            continue
        if x.kind == "heading":
            out.append(f"{'#' * (x.level + 2)} {_file_words(x.marked, document_name, heading=True) if x.marked else x.text}")
        elif x.kind == "caption":
            target = capture_link(x.ref)
            text = markup.escape_inline(x.text).replace("[", "\\[").replace("]", "\\]")
            out.append(f"_[{text}]({target})_" if target else f"_{text}_")
        elif x.kind == "task":
            target = task_link(x.ref)
            text = markup.escape_inline(x.text).replace("[", "\\[").replace("]", "\\]")
            head = "  " * tile_depth(x.level)  # a tile's subtask under it (release 5.245)
            out.append(f"{head}- [{text}]({target})" if target else f"{head}- {text}")
        elif x.kind in ("pointer", "lead"):  # release 5.143: a link to the page the lines went to, or came from
            pair = pair_of(x.ref)
            target = task_link(pair[0]) if pair else None
            text = markup.escape_inline(x.text).replace("[", "\\[").replace("]", "\\]")
            arrow = "↪ " if x.kind == "pointer" else ""
            out.append((f"{arrow}[{text}]({target})" if target else f"{arrow}{text}") if x.kind == "pointer"
                       else (f"_[{text}]({target})_" if target else f"_{text}_"))
        elif x.kind == "file":
            out.append(f"- {markup.escape_inline(x.text)}")
        elif x.kind in ("picture", "attachment"):
            target, text = document_link(x.ref), x.text.replace("[", "\\[").replace("]", "\\]")
            indent = "  " * (x.level - 1)
            if target:
                out.append(f"{indent}- {'!' if x.kind == 'picture' else ''}[{text}]({target})")
            else:
                out.append(f"{indent}- {text}")
        elif x.kind == "row":
            out.append(row_line([_file_words(c, document_name) for c in cells_of(x.text)])
                       if markup.has_file_links(x.text) else x.text)
        else:
            out.append(text_line(_file_words(x.text, document_name)))
    while out and not out[-1].strip():
        out.pop()
    # Markdown runs lines of text together; each line of the page is its own paragraph or list item.
    spaced: list[str] = []
    for line in out:
        together = (markup.LIST_LINE.match(line) and markup.LIST_LINE.match(spaced[-1] if spaced else "")) or (
            line.startswith("|") and spaced and spaced[-1].startswith("|"))
        if spaced and line and spaced[-1] and not together:
            spaced.append("")
        spaced.append(line)
    # The Checklist summary (release 5.26, decision 121): every checklist line on the page, open ones first.
    items = checklist(page)
    if items:
        done = sum(1 for x in items if x.done)
        summary = [f"**Checklist** · {done} of {len(items)} done", ""]
        summary += [f"- [{'x' if x.done else ' '}] {x.text}" for x in sorted(items, key=lambda x: x.done)]
        spaced = summary + ([""] + spaced if spaced else [])
    return spaced


@dataclass(frozen=True)
class CheckLine:
    """A checklist line on a page (release 5.26): where it is, whether it's ticked, its words as markup, its level, and
    the heading it sits under ("" for none)."""

    index: int
    done: bool
    text: str
    level: int
    heading: str


def checklist(page: str) -> list[CheckLine]:
    """Every checklist line on the page, in page order: what the Checklist summary lists (decision 121)."""
    out, heading = [], ""
    for i, x in enumerate(lines_of(page)):
        if x.kind == "heading":
            heading = x.text
        elif x.kind == "text" and (done := markup.check_of(x.text)) is not None:
            m = markup.LIST_LINE.match(x.text)
            c = markup.CHECK.match(x.text, m.end())
            out.append(CheckLine(i, done, x.text[c.end():], len(m.group(1)) // 2 + 1, heading))
    return out


# ---- docs.db ----
def get(conn: sqlite3.Connection, task_id: str) -> str:
    row = conn.execute("SELECT body FROM task_pages WHERE task = ?", (task_id,)).fetchone()
    return row["body"] if row else ""


def put(conn: sqlite3.Connection, task_id: str, body: str, at: datetime, by_owner: bool = False) -> bool:
    """Keep the page, and the day's version of it (decision 103). Says whether it changed."""
    with transaction(conn):
        if get(conn, task_id) == body and conn.execute("SELECT 1 FROM task_pages WHERE task = ?", (task_id,)).fetchone():
            return False
        conn.execute("INSERT INTO task_pages (task, body, updated) VALUES (?, ?, ?) "
                     "ON CONFLICT(task) DO UPDATE SET body = excluded.body, updated = excluded.updated", (task_id, body, stamp(at)))
        conn.execute("INSERT INTO task_page_versions (task, day, body, by_owner, at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(task, day) DO UPDATE SET body = excluded.body, by_owner = max(by_owner, excluded.by_owner), "
                     "at = CASE WHEN excluded.by_owner THEN excluded.at ELSE at END",
                     (task_id, at.date().isoformat(), body, int(by_owner), stamp(at)))
    return True


def versions(conn: sqlite3.Connection, task_id: str) -> list[tuple[str, bool]]:
    """The days the page was kept as it stood at their end, newest first, and whether the owner edited it that day."""
    return [(r["day"], bool(r["by_owner"])) for r in conn.execute(
        "SELECT day, by_owner FROM task_page_versions WHERE task = ? ORDER BY day DESC", (task_id,))]


def version(conn: sqlite3.Connection, task_id: str, day: str) -> str | None:
    row = conn.execute("SELECT body FROM task_page_versions WHERE task = ? AND day = ?", (task_id, day)).fetchone()
    return row["body"] if row else None


def add_capture(conn: sqlite3.Connection, model: Model, stories, capture_id: str, at: datetime, typed: str | None = None,
                tasks: list[str] | None = None) -> list[str]:
    """Add a capture's block to the page of each task it belongs to (or ``tasks``), unless it's there already. ``typed``
    is its typed text when it's known (at saving); else its content text is read. Returns the tasks whose pages changed."""
    c = model.captures[capture_id]
    if c.discarded:
        return []
    content = typed if typed is not None else typed_content(c, stories.content_of(c.id))
    changed = []
    for task_id in tasks if tasks is not None else model.capture_tasks(c):
        t = model.tasks.get(task_id)
        if t is None or t.discarded:
            continue
        page = get(conn, task_id)
        lines = block(model, stories, c, task_id, content)
        if capture_id in capture_ids(page) or capture_id in lead_captures(page) or \
                (not has_caption(lines) and set(c.document_ids) & document_ids(page)):
            continue  # since release 5.289 a From the meeting block counts as its item capture's (``lead_captures``)
        new = add_block(page, lines, datetime.fromisoformat(c.saved).date(), model.uses_day_headings(task_id))
        if put(conn, task_id, new, at):
            changed.append(task_id)
    return changed


def remove_capture(conn: sqlite3.Connection, model: Model, stories, capture_id: str, at: datetime,
                   force: bool = False) -> dict[str, str]:
    """Take a capture's block off each of its tasks' pages, as it was added (decision 106). Returns what happened on
    each page: "removed", "edited" (left, as the owner changed it there, unless ``force``) or "absent"."""
    c = model.captures[capture_id]
    content = typed_content(c, stories.content_of(c.id))
    out = {}
    for task_id in model.capture_tasks(c):
        if task_id not in model.tasks:
            continue
        page = get(conn, task_id)
        new, what = remove_block(page, capture_id, block(model, stories, c, task_id, content), force, c.document_ids)
        if what == "edited":  # a block written before release 5.150 is as it was added in its old words
            new, what = remove_block(page, capture_id, block(model, stories, c, task_id, content, rewrite=False), force, c.document_ids)
        if what == "removed":
            put(conn, task_id, new, at)
        out[task_id] = what
    return out


def edited_blocks(model: Model, stories, capture_id: str) -> list[str]:
    """The tasks whose page has the capture's block as the owner changed it: discarding asks about those (106)."""
    c = model.captures[capture_id]
    content = typed_content(c, stories.content_of(c.id))
    out = []
    for task_id in model.capture_tasks(c):
        page = model.pages.get(task_id, "")
        if all(remove_block(page, capture_id, block(model, stories, c, task_id, content, rewrite=r), refs=c.document_ids)[1] == "edited"
               for r in (True, False)):  # as added in either words, before release 5.150 or since
            out.append(task_id)
    return out


def build(model: Model, stories, task_id: str) -> str:
    """A task's first page, from its raw text log, oldest first (decision 107)."""
    page = ""
    day_headings = model.uses_day_headings(task_id)
    for c in sorted(model.notes_of(task_id), key=lambda k: k.saved):
        content = typed_content(c, stories.content_of(c.id))
        page = add_block(page, block(model, stories, c, task_id, content), datetime.fromisoformat(c.saved).date(), day_headings)
    return page


#: In app_state once every task's first page is built (decision 107), the first time release 5.25 runs.
BUILT = "notes_pages_built"


def build_all(conn: sqlite3.Connection, model: Model, stories, at: datetime) -> int:
    """Every task without a page gets its first one (decision 107), in one transaction. Returns how many."""
    made = 0
    with transaction(conn):
        for task_id, t in model.tasks.items():
            if t.discarded or task_id in model.pages:
                continue
            page = build(model, stories, task_id)
            conn.execute("INSERT INTO task_pages (task, body, updated) VALUES (?, ?, ?)", (task_id, page, stamp(at)))
            made += 1
        conn.execute("INSERT INTO app_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (BUILT, stamp(at)))
    return made


def needs_build(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM app_state WHERE key = ?", (BUILT,)).fetchone() is None
