"""The page's tasks as a list (release 5.246, the notes tasks plan's release D, decision 1093; 1089 for its Due).

Tasks, beside This page and All notes over the notes, shows every tile on a page as a row, made and to make: the
tiles you type (release 5.245, decision 1083), a line each, so no new markup:

- a **made tile** is a task line, ``[Book the crane](task:T000231)`` or, under a tile, ``  - [Check the guard](task:…)``
  (``notes_page.task_line``, ``TASK_ITEM``): its row is the task's, read from the model (``made_row``);
- a **tile to make** is a tile whose task isn't made yet, kept as ``- **task, Book the crane``
  (``notes_page.tile_line``): its row is its name alone (``tile_row``). A page reads no other operators (decision 657),
  so a line that starts with an ``@`` person is words there, not a tile.

In the capture window the same list is the item cards' task section: every task item is a row (``item_row``), a line
that starts with ``@`` too, as Save reads items. Who and Today there rewrite the item's line, as the few characters that
change (``who_edits``, ``today_edits``, each a list of ``Edit`` on the item's words; ``in_block`` puts them where the
line's block holds them).

The rows are edited in place, a spreadsheet's way. A made row's edits go to its task through ``edits``; a page's row to
make has only its name, so Who, Due and Today make its task first (``docrepo.ui.page_tasks``). Copy as table
(``table_text``) is the rows as tab-separated text for Excel. This module has no Qt; ``docrepo.ui.page_tasks`` draws it.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from docrepo import items, task_tile
from docrepo.due_words import shown_iso
from docrepo.model import TODAY, Model
from docrepo.notes_page import TILE_OP

#: The columns, in order: the state circle, the name, Who (the assignees), Due, State and Today.
COLUMNS = ("circle", "name", "who", "due", "state", "today")
#: Each column's head.
HEADS = {"circle": "", "name": "Task", "who": "Who", "due": "Due", "state": "State", "today": "Today"}
#: A row to make's State: it isn't a task yet.
NOT_MADE = "Not made yet"
#: The states in the order State sorts them, a row to make last.
STATE_ORDER = ("Not started", "In progress", "Parked", "Closed", task_tile.COLLECTION_STATE, "")
#: Copy as table's head row, for Excel.
TABLE_HEAD = ("Task", "Who", "Due", "State", "Today")
#: One change to a line: the characters from ``start`` to ``end`` become ``text``.
Edit = tuple[int, int, str]

_PEOPLE_SPLIT = re.compile(r"\s*(?:,|;|&|\band\b)\s*", re.I)
_TRAIL = re.compile(r"[ \t]+\Z")


@dataclass(frozen=True)
class Row:
    """One tile on the page as a row. ``key``: the row's place, its block's number on a page or its item's key in the
    capture window. ``made``: a task line (``task_id`` its task), else a tile to make. ``who``: the assignees' names,
    ``lead`` the leads'. ``due``: "2026-12-11" or "". ``state``: the task's, "" for a tile to make. ``order``: its place on
    the page. ``level``: its list level, 0 at the page's left. ``off``: a capture window's item that Save skips."""

    key: str
    made: bool
    task_id: str
    name: str
    level: int = 0
    who: str = ""
    lead: str = ""
    due: str = ""
    state: str = ""
    today: bool = False
    order: int = 0
    closed: bool = False
    tile: task_tile.Tile | None = None
    off: bool = False
    problem: str = ""
    #: A tile to make's line: its number in the capture window's text (for Show its line), and what it says of itself
    #: there (where it goes, its lead, its hours), for the name's tooltip.
    line: int = -1
    facts: str = ""
    #: A tile to make's ``**due,`` item, whose card the capture window unticks when the row's Due is typed instead.
    due_key: str = ""
    #: A tile to make that Save makes a project (``**project,``): its name has the project's mark, as a made one's tile has.
    project: bool = False

    @property
    def state_words(self) -> str:
        return self.state if self.made else NOT_MADE

    def due_shown(self, today: date) -> str:
        return shown_iso(self.due, today)


# ---- made tiles ----
def made_row(m: Model, task_id: str, today: date, *, key: str, order: int = 0, level: int = 0,
             marks_: task_tile.Marks | None = None) -> Row | None:
    """A task line's row, from the model: None for a task that's gone or discarded, which the page draws as its words."""
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        return None
    marks_ = marks_ if marks_ is not None else task_tile.marks(m, today)
    tile = task_tile.tile(m, task_id, today, marks_)
    return Row(key, True, task_id, t.title, level, ", ".join(m.person_name(p) for p in t.assignees),
               ", ".join(m.person_name(p) for p in t.leads), t.due or "", tile.state, task_id in marks_.today, order, tile.closed, tile)


# ---- tiles to make ----
def tile_row(name: str, *, key: str, order: int = 0, level: int = 0) -> Row:
    """A page's tile to make (release 5.245's): its name, at its depth. Nothing else is set until its task is made."""
    return Row(key, False, "", " ".join(name.split()), level, order=order)


def _params_on(r: items.Reading, it: items.Item) -> list[items.Item]:
    return [x for x in r.items if x.kind == "param" and x.op and any(w.kind == "item" and w.ref == it.key for w in x.where)]


def item_row(it: items.Item, r: items.Reading, *, key: str | None = None, order: int = 0, level: int = 0, facts: str = "") -> Row:
    """A task item's row (a tile to make): its title, its assignees, its Due and whether it goes on Today. Its Due is a
    ``**due,`` sentence on its line that's ticked, else the item's own (a date in its words, or a card's change)."""
    params = _params_on(r, it)
    due_param = next((x for x in params if x.op.task_field == "due" and x.on and not x.problem and x.value and x.value.changes.get("due")), None)
    due = str(due_param.value.changes["due"]) if due_param is not None else it.due or ""
    on_today = any(x.op.task_field == "agenda" and x.on and x.value is not None and TODAY in x.value.changes.get("agenda", ()) for x in params)
    names = lambda xs: ", ".join(x.name + (" (new)" if x.is_new else "") for x in xs)  # noqa: E731
    return Row(it.key if key is None else key, False, "", it.title, level, names(it.assignees), names(it.leads), due, "", on_today, order,
               False, None, not it.on, it.problem, it.line, facts, due_param.key if due_param is not None else "", it.project)


# ---- an item's line, rewritten ----
def apply(text: str, edits: Iterable[Edit]) -> str:
    """A line's words with its edits made, the last first so the others keep their places."""
    for start, end, new in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        text = text[:start] + new + text[end:]
    return text


def words_edit(old: str, new: str) -> list[Edit]:
    """``old`` made ``new`` as one change: the characters between what they start and end with alike, so the rest keep
    their bold and the like. Nothing when they're the same."""
    if old == new:
        return []
    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    end = 0
    while end < min(len(old), len(new)) - start and old[-1 - end] == new[-1 - end]:
        end += 1
    return [(start, len(old) - end, new[start:len(new) - end])]


def in_block(block_text: str, item_text: str, edits: Sequence[Edit], tile: bool = False) -> list[Edit] | None:
    """Edits on an item's words (``items.Line.text``: after any list marker) as edits on its line in the box, whose words
    may start with the marker typed (``- ``) or, for a tile to make (release 5.245), lack the ``**task, `` it's read with.
    One change, so the words around it keep their look. None when the line isn't the item's words as read (it changed
    meanwhile), or when the change would take a tile's ``**task,`` away."""
    new = apply(item_text, edits)
    if tile:
        if not (item_text.startswith(TILE_OP) and new.startswith(TILE_OP)):
            return None
        item_text, new = item_text[len(TILE_OP):], new[len(TILE_OP):]
    lead = len(block_text) - len(item_text)
    if lead < 0 or block_text[lead:] != item_text:
        return None
    return [(lead + s, lead + e, words) for s, e, words in words_edit(item_text, new)]


def _gone(text: str, start: int, end: int) -> Edit:
    """A span taken out with the space before it (or after it, at the line's start)."""
    if start > 0 and text[start - 1] == " ":
        return (start - 1, end, "")
    if end < len(text) and text[end] == " ":
        return (start, end + 1, "")
    return (start, end, "")


def _end_edit(text: str, add: str) -> Edit:
    """``add`` at the line's end, after any spaces there."""
    end = len(_TRAIL.sub("", text))
    return (end, len(text), " " + add if end else add)


def _today_token(x: items.Token) -> bool:
    """``**today``, or ``**agenda, today.``: a sentence naming Today alone."""
    if x.kind != "param" or not x.op or x.op.task_field != "agenda" or x.problem:
        return False
    return x.op.alone or x.sentence.strip().strip(".").strip().lower() == "today"


def today_edits(text: str, names: items.Names, on: bool) -> list[Edit]:
    """A tile to make put on Today with ``**today`` at its end, or taken off: each ``**today`` (and ``**agenda, today.``) goes."""
    toks = items.scan(text, names)
    found = [x for x in toks if _today_token(x)]
    if on:
        return [] if found else [_end_edit(text, "**today")]
    return [_gone(text, x.start, x.until or x.end) for x in found]


def _leading(text: str, toks: Sequence[items.Token]) -> list[items.Token]:
    """The kind and people operators the line starts with, before its words."""
    out, at = [], 0
    for x in toks:
        if x.inside or x.kind == "param" or text[at:x.start].strip(" ,;&"):
            break
        if x.kind in ("type", "person"):
            out.append(x)
            at = x.end
        else:
            break
    return out


def who_edits(text: str, names: items.Names, people: Sequence[str]) -> list[Edit]:
    """A tile to make's assignees made ``people`` (their names as the people list has them): its own assignees' ``@`` go (one
    at its start with its name; one in its words leaves its name as a word), and each of ``people`` is written as ``@Name``
    after its kind, at its start. With no one, ``@__`` stays and ``**task,`` goes at the start if nothing else makes it a
    task. Its lead (``@L.``) stays."""
    toks = items.scan(text, names)
    lead_in = _leading(text, toks)
    out: list[Edit] = []
    for x in toks:
        if x.kind != "person" or x.inside or x.lead:
            continue
        if x.none and not people:
            continue
        if x in lead_in or x.none:
            out.append(_gone(text, x.start, x.end))
        else:  # in the words: the name stays, without its @
            out.append((x.start, x.end, x.typed))
    kind = next((x for x in lead_in if x.kind == "type"), None)
    at = kind.end if kind is not None else 0
    written = " ".join("@" + p for p in people)
    if people:
        out.append((at, at, (" " if at else "") + written + ("" if at else " ")))
    elif kind is None and not any(x.kind == "person" and (x.lead or x.none) and not x.inside for x in toks):
        out.append((0, 0, "**task, "))
    return _merge_start(out)


def _merge_start(edits: list[Edit]) -> list[Edit]:
    """Edits that touch the same place made one, so ``apply`` keeps them in order: an insert at 0 and a span taken from 0."""
    by: dict[int, list[Edit]] = {}
    for e in edits:
        by.setdefault(e[0], []).append(e)
    out = []
    for start, group in by.items():
        if len(group) == 1:
            out.append(group[0])
            continue
        end = max(e[1] for e in group)
        out.append((start, end, "".join(e[2] for e in sorted(group, key=lambda e: e[1]))))
    return out


# ---- people typed in Who ----
def people_of(words: str, names: items.Names) -> tuple[list[tuple[str, str]], list[str]]:
    """The people a Who cell's words name, comma-separated, each by a name or an alias on the people list (any case), as
    (ID, name); and the words that name no one there."""
    found: list[tuple[str, str]] = []
    unknown: list[str] = []
    by_name = {n.lower(): pid for n, pid in names.person_names}
    for part in _PEOPLE_SPLIT.split(words.strip()):
        part = part.strip().lstrip("@").strip()
        if not part:
            continue
        pid = by_name.get(part.lower())
        if pid is None:
            unknown.append(part)
        elif all(pid != f[0] for f in found):
            found.append((pid, names.person_name(pid)))
    return found, unknown


# ---- the order, and Copy as table ----
def sort_key(row: Row, column: str):
    """What a column sorts its rows by: a row with nothing in it last, whichever way."""
    if column in ("circle", "state"):
        return (STATE_ORDER.index(row.state) if row.state in STATE_ORDER else len(STATE_ORDER), row.order)
    if column == "name":
        return (row.name.casefold(), row.order)
    if column == "who":
        return (not row.who, row.who.casefold(), row.order)
    if column == "due":
        return (not row.due, row.due, row.order)
    if column == "today":
        return (not row.today, row.order)
    return (row.order,)


def sort_rows(rows: Sequence[Row], column: str | None = None, descending: bool = False) -> list[Row]:
    """The rows in the page's order (``column`` None), or by a column, the empty ones last either way."""
    if column is None:
        return sorted(rows, key=lambda r: r.order)
    full = [r for r in rows if not _empty(r, column)]
    empty = [r for r in rows if _empty(r, column)]
    return sorted(full, key=lambda r: sort_key(r, column), reverse=descending) + sorted(empty, key=lambda r: r.order)


def _empty(row: Row, column: str) -> bool:
    return (column == "who" and not row.who) or (column == "due" and not row.due) or (column in ("circle", "state") and not row.made)


def _cell(text: str) -> str:
    return " ".join(text.replace("\t", " ").split())


def table_text(rows: Iterable[Row]) -> str:
    """Copy as table: a head row, then a row per task, a column per field, tab-separated, for Excel. Its Due is the day as
    "2026-12-11", which Excel reads as a date; Today is "Yes" or blank."""
    lines = ["\t".join(TABLE_HEAD)]
    for r in rows:
        lines.append("\t".join((_cell(r.name), _cell(r.who or r.lead), r.due, r.state_words, "Yes" if r.today else "")))
    return "\n".join(lines) + "\n"
