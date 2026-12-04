"""The vocabulary (release 5.244, stage C of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decision 1024). No Qt.

``Config\\vocabulary.md`` in the data root is the owner's table of terms, acronyms and names of things, and what
transcripts have heard them as: a Markdown table of five columns, Term, Kind, Also written, Heard as and First seen (the
meeting a term was first confirmed in). A person's name goes in their aliases in People and an equipment tag in the tag
list, not here; the pack's ``vocabulary.md`` joins all three into one table for the meeting agents (``join``).

DocRepo makes the file when it isn't there (``ensure``), reads it (``read``) and, from the stages that confirm spellings,
adds to it (``add``). Until then the owner edits it by hand, so ``read`` takes a hand-edited table as it comes: columns
found by name in any order, outer pipes optional, short rows, an escaped ``\\|``, columns of the owner's own kept. ``add``
rewrites the table alone and keeps every other line of the file as it was; a row it couldn't read (one with no term)
stays in the table, its cells under their columns.

The file is the owner's words: the log says counts only, never a term.
"""
from __future__ import annotations

import codecs
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: Where the vocabulary is in the data root.
VOCABULARY_FILE = Path("Config") / "vocabulary.md"
#: Its path as the owner sees it, for messages.
SHOWN = "\\".join(VOCABULARY_FILE.parts)
#: Its five columns (decision 1024), in the order DocRepo writes them.
COLUMNS = ("Term", "Kind", "Also written", "Heard as", "First seen")
#: The kind a row with none is.
DEFAULT_KIND = "term"
#: Where a joined row's words came from, when it's this file.
FROM_FILE = "vocabulary file"

#: Each column's name folded (``_column``), as a header cell is matched against it.
_KEYS = dict(zip(("term", "kind", "alsowritten", "heardas", "firstseen"), COLUMNS))
#: A ``|`` that splits cells: one not escaped as ``\\|``.
_PIPE = re.compile(r"(?<!\\)\|")

SEED = f"""# Vocabulary

Terms, acronyms and names of things, and what meeting transcripts have heard them as. DocRepo reads this table into \
every meeting's pack, and will add to it when a spelling is confirmed. You may edit it: a row a term, and several values \
in a cell split by semicolons. A person's name goes in their aliases in People, and an equipment tag in the tag list, not \
here.

| {' | '.join(COLUMNS)} |
|{'---|' * len(COLUMNS)}
"""


class VocabularyError(ValueError):
    """The vocabulary can't be added to: its file is there but can't be read, so it isn't rewritten."""


@dataclass
class Entry:
    """One row of the vocabulary. ``first_seen`` is a meeting's ID, or blank for a row the owner typed; ``extra`` holds
    the cells under columns the owner added, by the column's name."""

    term: str
    kind: str = DEFAULT_KIND
    also_written: list[str] = field(default_factory=list)
    heard_as: list[str] = field(default_factory=list)
    first_seen: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    #: The row's Kind cell was blank, so it reads as ``term`` and ``add`` may fill it.
    kind_blank: bool = field(default=False, repr=False, compare=False)


@dataclass
class Vocabulary:
    """What ``read`` found: the rows, whether the file is there and had a table, the line numbers of rows that couldn't
    be read (a row with no term), and the owner's own columns, in their order."""

    entries: list[Entry] = field(default_factory=list)
    found: bool = False
    table: bool = False
    problems: list[int] = field(default_factory=list)
    extra_columns: list[str] = field(default_factory=list)


@dataclass
class Row:
    """One row of the pack's ``vocabulary.md``: a person, a tag or a term, how else it's written, what transcripts have
    heard it as, what it is, and where those came from (``People``, ``tag list``, ``vocabulary file``)."""

    term: str
    kind: str
    also_written: list[str] = field(default_factory=list)
    heard_as: list[str] = field(default_factory=list)
    what: str = ""
    sources: list[str] = field(default_factory=list)


@dataclass
class _Layout:
    """Where the table is in the file, so ``add`` can rewrite it alone."""

    lines: list[str]
    start: int | None = None
    end: int = 0
    newline: str = "\n"
    bom: bool = False
    #: Rows that couldn't be read: how many rows came before each, and its cells in the order DocRepo writes the columns.
    kept: list[tuple[int, list[str]]] = field(default_factory=list)


#: A vocabulary row or a pack's row: what ``_find`` and the merges work on.
_R = TypeVar("_R", Entry, Row)


# ---- folding ----
def _key(text: str) -> str:
    """A term or value as it's matched: case aside, spaces collapsed."""
    return " ".join(text.split()).casefold()


def _column(name: str) -> str:
    """A header cell as it's matched to a column: case aside, spaces, hyphens and underscores taken out."""
    return re.sub(r"[\s_-]+", "", name).casefold()


def _cells(line: str) -> list[str]:
    """A table line's cells: outer pipes optional, split at each ``|`` not escaped, stripped, ``\\|`` read back as ``|``."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in _PIPE.split(s)]


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(c and not c.strip("-:") for c in cells)


def _values(cell: str) -> list[str]:
    """A cell of several values, split at ``;``, each stripped, blanks and folded duplicates dropped, the first spelling
    kept. A comma stays inside its value."""
    out: list[str] = []
    seen: set[str] = set()
    for v in cell.split(";"):
        v = " ".join(v.split())
        if v and _key(v) not in seen:
            seen.add(_key(v))
            out.append(v)
    return out


# ---- reading ----
def _load(path: Path) -> tuple[str, bool] | None:
    """The file's text, with its line endings as they are, and whether it had a BOM; None when it can't be read."""
    try:
        data = path.read_bytes()
        return data.decode("utf-8-sig"), data.startswith(codecs.BOM_UTF8)
    except (OSError, UnicodeDecodeError):
        return None


def _parse(text: str, bom: bool = False) -> tuple[Vocabulary, _Layout]:
    v = Vocabulary(found=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    layout = _Layout(text.replace("\r\n", "\n").split("\n"), newline=newline, bom=bom)
    lines = layout.lines
    start = next((i for i, line in enumerate(lines) if "|" in line and "term" in {_column(c) for c in _cells(line)}), None)
    if start is None:
        return v, layout
    v.table, layout.start = True, start
    where: dict[str, int] = {}
    extras: list[tuple[int, str]] = []
    for i, name in enumerate(_cells(lines[start])):
        key = _column(name)
        if key in _KEYS and key not in where:
            where[key] = i
        else:
            extras.append((i, name))
    v.extra_columns = [name for _, name in extras]
    by_term: dict[str, Entry] = {}
    end = start + 1
    while end < len(lines) and "|" in lines[end]:
        line, number = lines[end], end + 1  # the file's lines are counted from 1
        end += 1
        cells = _cells(line)
        if _is_separator(cells):
            continue
        term = " ".join(_at(cells, where.get("term")).split())
        if not term:  # kept, its cells under their columns, so ``add`` loses none of the owner's words
            v.problems.append(number)
            layout.kept.append((len(v.entries), [*(_at(cells, where.get(k)) for k in _KEYS), *(_at(cells, i) for i, _ in extras)]))
            continue
        kind = _at(cells, where.get("kind"))
        entry = Entry(term, kind or DEFAULT_KIND, _values(_at(cells, where.get("alsowritten"))),
                      _values(_at(cells, where.get("heardas"))), _at(cells, where.get("firstseen")),
                      {name: _at(cells, i) for i, name in extras}, kind_blank=not kind)
        same = by_term.get(_key(term))
        if same is None:
            by_term[_key(term)] = entry
            v.entries.append(entry)
        else:  # two rows of one term: merged into the first, its own words kept
            _merge(same, entry, join_extra=True)
    layout.end = end
    return v, layout


def _at(cells: list[str], i: int | None) -> str:
    """A row's cell under a column, blank when the column isn't there or the row is short."""
    return cells[i] if i is not None and i < len(cells) else ""


def read(data_root: Path) -> Vocabulary:
    """The vocabulary as the file has it. A missing or unreadable file is an empty ``Vocabulary`` with ``found`` False:
    this never raises. Read as UTF-8 (a BOM, as Notepad writes, is fine) with either line ending."""
    loaded = _load(data_root / VOCABULARY_FILE)
    if loaded is None:
        return Vocabulary()
    v, _ = _parse(*loaded)
    log.info("vocabulary: %d rows read, %d can't be read", len(v.entries), len(v.problems))
    return v


def ensure(fs: SafeFS, data_root: Path) -> bool:
    """Write ``SEED`` when the file isn't there, and say whether it did. A file that's there, readable or not, is never
    touched."""
    path = data_root / VOCABULARY_FILE
    if path.exists():
        return False
    fs.write_text(path, SEED)
    log.info("vocabulary: made %s", SHOWN)
    return True


# ---- merging ----
def _find(rows: list[_R], term: str) -> _R | None:
    """The row a term joins: the first whose term matches it, else the first whose Also written has it, else None."""
    key = _key(term)
    return (next((r for r in rows if _key(r.term) == key), None)
            or next((r for r in rows if any(_key(a) == key for a in r.also_written)), None))


def _merge_values(row: Entry | Row, also_written: Iterable[str], heard_as: Iterable[str]) -> bool:
    """Add the Also written and Heard as values the row hasn't got, folded, in order, after its own. A Heard as value
    that's the row's term or one of its Also written is dropped: it isn't a mis-hearing. Says whether anything was
    added."""
    changed = False
    have = {_key(row.term), *(_key(a) for a in row.also_written)}
    for a in also_written:
        if _key(a) and _key(a) not in have:
            row.also_written.append(a)
            have.add(_key(a))
            changed = True
    heard = {_key(h) for h in row.heard_as}
    for h in heard_as:
        if _key(h) and _key(h) not in have and _key(h) not in heard:
            row.heard_as.append(h)
            heard.add(_key(h))
            changed = True
    return changed


def _merge(row: Entry, new: Entry, join_extra: bool = False) -> bool:
    """Merge an entry into the row it joins (``add``'s rule, and ``read``'s for two rows of one term): the values it
    hasn't got, a blank Kind or First seen filled, a set one kept, the term never changed. The owner's own columns: a
    blank cell filled, and with ``join_extra`` two different ones joined by ``; ``, so no word is lost. Says whether the
    row changed."""
    changed = _merge_values(row, new.also_written, new.heard_as)
    if row.kind_blank and not new.kind_blank and new.kind.strip():
        changed = changed or _key(new.kind) != _key(row.kind)
        row.kind, row.kind_blank = new.kind.strip(), False
    if not row.first_seen.strip() and new.first_seen.strip():
        row.first_seen = new.first_seen.strip()
        changed = True
    for name, value in new.extra.items():
        mine = row.extra.get(name, "")
        if value.strip() and not mine.strip():
            row.extra[name] = value
            changed = True
        elif join_extra and value.strip() and _key(value) != _key(mine):
            row.extra[name] = f"{mine}; {value}"
            changed = True
    return changed


def _clean(entry: Entry) -> Entry:
    """A new entry as a row: stripped, its values without blanks or folded duplicates, a Heard as that's its term or an
    Also written dropped."""
    term = " ".join(entry.term.split())
    if not term:
        raise ValueError("A vocabulary entry needs a term.")
    kind = entry.kind.strip()
    out = Entry(term, kind or DEFAULT_KIND, first_seen=entry.first_seen.strip(), extra=dict(entry.extra),
                kind_blank=entry.kind_blank or not kind)
    _merge_values(out, _values(";".join(entry.also_written)), _values(";".join(entry.heard_as)))
    return out


# ---- writing ----
def _cell(text: str) -> str:
    """Text for a table's cell: one line, a ``|`` escaped (as the pack's cells are)."""
    return " ".join(str(text).split()).replace("|", "\\|")


def _line(cells: Iterable[str]) -> str:
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def table_lines(v: Vocabulary, kept: list[tuple[int, list[str]]] | None = None) -> list[str]:
    """The table as DocRepo writes it: the five columns, then the owner's own, a row a line, values joined by ``; ``.
    A row that couldn't be read is kept, its cells under their columns, where it was among the others."""
    head = [*COLUMNS, *v.extra_columns]
    out = [_line(head), "|" + "---|" * len(head)]
    kept = kept or []
    k = 0
    for i, e in enumerate(v.entries):
        while k < len(kept) and kept[k][0] <= i:
            out.append(_line(kept[k][1]))
            k += 1
        out.append(_line([e.term, "" if e.kind_blank else e.kind, "; ".join(e.also_written), "; ".join(e.heard_as),
                          e.first_seen, *(e.extra.get(c, "") for c in v.extra_columns)]))
    out += [_line(cells) for _, cells in kept[k:]]
    return out


def _render(v: Vocabulary, layout: _Layout) -> str:
    """The file with its table rewritten and every other line as it was; a file with no table gets one at its end, after
    a blank line."""
    table = table_lines(v, layout.kept)
    if layout.start is None:
        lines = layout.lines[:-1] if layout.lines and layout.lines[-1] == "" else list(layout.lines)
        if lines and lines[-1].strip():
            lines.append("")
        lines += [*table, ""]
    else:
        lines = [*layout.lines[:layout.start], *table, *layout.lines[layout.end:]]
    return ("﻿" if layout.bom else "") + layout.newline.join(lines)


def add(fs: SafeFS, data_root: Path, entry: Entry) -> str:
    """Add a term to the vocabulary, or merge it into the row it joins: "added", "merged" or "unchanged". A missing file
    is made first (``ensure``); one that's there but can't be read raises ``VocabularyError`` and isn't touched. Nothing
    new leaves the file, and its time, as they were. Writes through ``fs.write_text`` only."""
    new = _clean(entry)
    ensure(fs, data_root)
    path = data_root / VOCABULARY_FILE
    loaded = _load(path)
    if loaded is None:
        raise VocabularyError(f"{SHOWN} can't be read, so nothing was added to it.")
    v, layout = _parse(*loaded)
    row = _find(v.entries, new.term)
    if row is None:
        v.entries.append(new)
        outcome = "added"
    elif _merge(row, new):
        outcome = "merged"
    else:
        log.info("vocabulary: a term unchanged, %d rows", len(v.entries))
        return "unchanged"
    fs.write_text(path, _render(v, layout))
    log.info("vocabulary: a term %s, %d rows", outcome, len(v.entries))
    return outcome


# ---- the pack's table ----
def join(rows: Iterable[Row], file: Vocabulary | Iterable[Entry]) -> list[Row]:
    """The pack's vocabulary: People's and the tag list's rows, in that order, then the file's entries in theirs. A file
    entry whose term matches an earlier row's term or one of its Also written joins that row: its values merged as
    ``add`` merges them, and ``vocabulary file`` added to the row's sources. Otherwise it's a row of its own, with no
    "what it is". A person and a tag that share a term stay two rows. The rows given aren't changed."""
    out = [Row(r.term, r.kind, list(r.also_written), list(r.heard_as), r.what, list(r.sources)) for r in rows]
    for e in (file.entries if isinstance(file, Vocabulary) else file):
        row = _find(out, e.term)
        if row is None:
            out.append(Row(e.term, e.kind, list(e.also_written), list(e.heard_as), "", [FROM_FILE]))
            continue
        _merge_values(row, e.also_written, e.heard_as)
        if FROM_FILE not in row.sources:
            row.sources.append(FROM_FILE)
    return out
