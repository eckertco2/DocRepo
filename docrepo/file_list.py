"""The work window's Files, At hand and a file's card (release 5.275, the design workspace's
``docs/mods/file-navigation-plan.md``, release B, decisions 1318 to 1321, 1323, 1325 and 1326): the data, without Qt.

- **The rows** (``rows``): every file of what the work window gathers for the task picked (``workspace.resource_order``:
  the task picked, everything under it, every task above it), each once, as Resources listed them (decision 1318): a saved
  file stands for its original, and a document is listed once. The links come from ``task_links.links_of``, named by
  release A's ``links.document_lines``; the files from ``Pages.files_in``. A link document is one row, wherever it's
  listed.
- **Kinds** (decision 1319): each row's chip, ``KIND_OF`` its type's group in ``KIND_ORDER``. A link to a file (one whose
  address names a file, release A's rule 1) is listed under its file's type, with a ring (decision 1323); every other
  link, a folder, a reference field's link and a link typed in notes are Links.
- **Versions** (decision 1321): rows whose names are versions of one file (``duplicates.version_key``) are one row, the
  newest by the day it came in, then by the later version mark, the rest folded under it (``older``); a saved file's old
  versions fold the same way, and so does a link to a file with the held files of its name.
- **Grouping and sorting** (decision 1320, ``grouped``): the task picked's pinned files first, in their order, then by
  type (the chips' order), subtask (``resource_order``), month or none; newest first, by last opened or by name.
- **At hand** (decision 1325, ``at_hand``): pinned files, the five opened lately, the three newest conversations and the
  three latest meetings.
- **The card** (decision 1326, ``card_facts``): what the row can't say.
- **Find files' search** (release 5.279, file navigation's release E, decision 1360, ``found``): the rows a search's first
  tier found, in its order; then those with no record whose words have every word typed; then the second tier's.

``uses`` is ``pins.last_uses``, read once a render, so Last opened and Opened lately cost no query each.

Since release 5.278 (release D, decision 1333) the task page's Files group lists the same rows, over the page's tasks
(``rows``' ``order``), and its Links group only the links that aren't files (``links_to_a_file``).
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import PurePath
from urllib.parse import quote

from docrepo import workspace as ws
from docrepo.dates import long_date, short, to_date
from docrepo.detail import Pages
from docrepo.duplicates import version_key
from docrepo.file_cards import _email_of, description
from docrepo.file_rows import dated_name
from docrepo.links import APP_MARKS, app_of, link_type
from docrepo.model import Capture, Document, SavedCopy
from docrepo.overview import TYPE_NAMES, file_type, fold
from docrepo.task_links import links_of

#: The kind chips, in their order (decision 1319): All comes before them.
KIND_ORDER = ("Excel", "PDF", "Drawings", "Word", "PowerPoint", "Pictures", "Visio", "Text", "Emails", "Other", "Links")
#: A file's type's chip (``overview.file_type``'s kinds): "sheet" is Excel, "doc" is Word. Visio and Text are read from
#: the extension (``chip_of``), as their files are "drawing" and "doc" types.
KIND_OF = {"sheet": "Excel", "pdf": "PDF", "drawing": "Drawings", "doc": "Word", "slides": "PowerPoint", "picture": "Pictures",
           "mail": "Emails", "other": "Other", "link": "Links", "folder": "Links", **{mark: "Links" for mark in APP_MARKS.values()}}
_VISIO = (".vsd", ".vsdx", ".vsdm")
_TEXT = (".txt", ".md", ".log")
#: What a row is (``FileRow.kind``): ``Model.files_of``'s kinds, and a reference field's link and a link typed in notes.
KINDS = ("Saved file", "Old version", "Linked file", "Link", "Folder", "Email attachment", "Reference", "Text link")
#: The kinds held in DocRepo or read where they are: the files, whose versions fold (decision 1321).
_FILES = ("Saved file", "Old version", "Linked file", "Email attachment")
#: The groupings and sorts (decision 1320), their words as the menus say them.
GROUPS = {"type": "Type", "subtask": "Subtask", "month": "Month", "none": "None"}
SORTS = {"newest": "Newest", "opened": "Last opened", "name": "Name"}
#: The ring's tooltip (decision 1323).
RING_TIP = "A link: the file isn't held in DocRepo"
#: At hand's limits (decision 1325).
OPENED_LATELY, NEWEST_EMAILS, LATEST_MEETINGS = 5, 3, 3
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


@dataclass
class FileRow:
    """One of Files' rows (decision 1318): its key (``copy:<id>``, ``doc:<D>`` or ``url:<address>``), the task it's on and
    its document ("" for a reference field's link or one typed in notes); what it is (``KINDS``), its type
    (``overview.file_type``, or a link's ``links.link_type``) and its chip (``KIND_ORDER``); its name and the owner's
    description (a link's second line when it has none); ``href``, what its menu and a drag read (``file_drag.href_mime``,
    ``file_edits.targets_for_href``), and ``show``, what shows it in File Explorer ("" for a web link); a link's address;
    whether it's a link to a file (``ring``); when it came in (a day, or a time), when it was last opened from DocRepo
    ("" never), its place among the task picked's pins (-1 none), where it came from in words and when; its folded
    versions (``older``); its task's title, ↑ or ↳ when that's above or under the task picked, and its task's place in
    ``resource_order``; a saved file's record's ID."""

    key: str
    task: str
    document: str
    kind: str
    type: str
    chip: str
    name: str
    description: str = ""
    href: str = ""
    show: str = ""
    address: str = ""
    ring: bool = False
    added: str = ""
    opened: str = ""
    pin: int = -1
    came: str = ""
    came_at: str = ""
    older: list[FileRow] = field(default_factory=list)
    whose: str = ""
    arrow: str = ""
    place: int = 0
    copy: int | None = None
    second: str = ""

    @property
    def pinned(self) -> bool:
        return self.pin >= 0

    @property
    def is_link(self) -> bool:
        """A web link of any kind: opened in the browser, copied as its address."""
        return self.kind in ("Link", "Reference", "Text link")

    @property
    def day(self) -> str:
        return self.added[:10]


@dataclass
class Group:
    """A group of Files' rows (decision 1320): its key (kept folded while the window's open), its head's words and its rows."""

    key: str
    name: str
    rows: list[FileRow]


@dataclass(frozen=True)
class HandRow:
    """One of At hand's rows (decision 1325): where a click goes, its mark (an ``img`` source), its name and its day, its
    tooltip, and a file's row's key ("" for an email or a meeting)."""

    href: str
    mark: str
    name: str
    day: str
    tip: str = ""
    key: str = ""


@dataclass
class AtHand:
    """At hand's groups (decision 1325), each (its name, its rows), the empty ones left out."""

    groups: list[tuple[str, list[HandRow]]]


@dataclass
class CardFacts:
    """A file's card (decision 1326): its name, the owner's description, then its facts as (name, words)."""

    name: str
    description: str
    lines: list[tuple[str, str]]


# ---- kinds and marks ----
def links_to_a_file(address: str) -> bool:
    """Whether a link document's address names a file (release A's rule 1, ``links.link_type``): listed among the files
    under its type, with a ring (decision 1323); a page, a channel, a report or a library is a link, the Links kind."""
    kind = link_type(address)
    return kind != "link" and kind not in APP_MARKS.values()


def chip_of(kind: str, type_: str, name: str, ring: bool = False) -> str:
    """A row's chip (decision 1319): a link that isn't to a file, a folder, a reference field's link or one typed in notes
    is Links (decision 1323); a Visio drawing or a text file is told by its extension; else its type's group."""
    if kind in ("Folder", "Reference", "Text link") or (kind == "Link" and not ring):
        return "Links"
    ext = PurePath(name).suffix.lower()
    if ext in _VISIO:
        return "Visio"
    if ext in _TEXT:
        return "Text"
    return KIND_OF.get(type_, "Other")


def mark_of(r: FileRow) -> tuple[str, str]:
    """A row's mark in a list: an icon's name and its colour's token. A reference field's link is the accent's link, as
    the pages draw it; a link typed in notes is a note's."""
    from docrepo.file_rows import type_colour, type_icon

    if r.kind == "Reference":
        return "link", "accent"
    if r.kind == "Text link":
        return "note", "text2"
    return type_icon(r.type), type_colour(r.type)


def img_of(r: FileRow) -> str:
    """A row's mark in a page's HTML (``page_view.PageView``'s images)."""
    if r.kind == "Reference":
        return "lk:ref"
    if r.kind == "Text link":
        return "lk:note"
    return f"ft:{r.type}"


def type_words(r: FileRow) -> str:
    """A row's type in words, for its mark's tooltip: "Excel", "Folder", "Link"; the ring's words for a link to a file."""
    if r.ring:
        return RING_TIP
    if r.kind == "Reference":
        return "A reference field's link"
    if r.kind == "Text link":
        return "A link in the notes"
    return {"Visio": "Visio", "Text": "Text"}.get(r.chip) or TYPE_NAMES.get(r.type) or app_of(r.address) or "Other"


# ---- days ----
def opened_words(at: str, today: date) -> str:
    """Last opened (decision 1318): "today", "yesterday", else the short day; "" never."""
    if not at:
        return ""
    day = to_date(at[:10])
    n = (today - day).days
    return "today" if n == 0 else "yesterday" if n == 1 else short(day, today)


def day_words(at: str, today: date) -> str:
    """A day as a list's last column says it: the short day; "" when it isn't known."""
    return short(to_date(at[:10]), today) if at[:10] else ""


def month_of(at: str) -> tuple[str, str]:
    """A row's month, for Group by Month: its key ("2026-10") and its words ("October 2026"); ("", "No date") unknown."""
    if len(at) < 7:
        return "", "No date"
    return at[:7], f"{_MONTHS[int(at[5:7]) - 1]} {at[:4]}"


# ---- where it came from ----
def _sender(text: str) -> str:
    """A sender's name, without the address."""
    name = re.sub(r"\s*<[^>]*>\s*$", "", " ".join((text or "").split())).strip().strip('"')
    return name


def from_words(c: Capture | None, d: Document | None, saved: bool) -> str:
    """Where a file came from, in words (decision 1318's From): "an email from Dana Ortiz", "a drop" (pasted or dropped on
    a notes page), "an update", "a note"; "saved on the task" for a saved file whose capture isn't known; "" else."""
    if c is None:
        return "saved on the task" if saved else ""
    if c.source == "outlook_email":
        if c.emails and d is not None:
            who = _sender(_email_of(c, d).sender)
            return f"an email from {who}" if who else "an email"
        return "an email"
    if c.page_made:
        return "a drop"
    if "update" in c.types:
        return "an update"
    return "a note"


# ---- the rows ----
def _added(name_day: str, c: Capture | None) -> str:
    """When a file came in: its capture's time, or its name's day when that's all there is (or the capture's another day)."""
    at = c.saved if c is not None else ""
    if name_day and not at.startswith(name_day):
        return name_day
    return at or name_day


def _mark_rank(name: str) -> tuple[int, ...]:
    """A version mark's place among its file's, the later the higher (decision 1321): none or a draft first, then letters
    (rev A, rev B), then numbers (rev 0, rev 1, version 4, v2), then final."""
    stem = PurePath(dated_name(name)[1]).stem.strip()
    m = re.search(r"(?i)(?:rev(?:ision)?[\s._]*([a-z])(\d{0,2})|rev(?:ision)?[\s._]*(\d{1,3})|ver(?:sion)?\.?\s*(\d+(?:\.\d+)*)"
                  r"|\bv(\d+(?:\.\d+)*)|\b(draft|final))(?:\s*\d+)?$", stem)
    if m is None:
        return (0,)
    letter, letter_n, rev, ver, v, word = m.groups()
    if word:
        return (3,) if word.lower() == "final" else (0,)
    if letter:
        return (1, ord(letter.lower()) - ord("a"), int(letter_n or 0))
    number = rev or ver or v or "0"
    return (2, *(int(x) for x in number.split(".")))


#: An old version's name as Replace it keeps it (release 5.206, ``captures.old_version_name``): "(replaced <day>)" before
#: its type, " (2)" after that when the name was taken.
_REPLACED = re.compile(r"\s*\(replaced \d{4}-\d{2}-\d{2}\)(?:\s*\(\d+\))?(?=\.[^.\\/]*$|$)")


def _version_of(r: FileRow) -> tuple[str, ...] | None:
    """A row's ``duplicates.version_key``: an old version's without its "(replaced <day>)", so it folds under the file that
    took its place (decision 1321; found in building release 5.278, as every old version Replace it keeps is so named).
    A name with nothing left of it: its document's, so an old version found by its document still has a key to join."""
    key = version_key(_REPLACED.sub("", r.name) if r.kind == "Old version" else r.name)
    return key if key is not None else ("document", r.document) if r.document else None


def _newest(r: FileRow) -> tuple:
    return (r.kind != "Old version", r.day, _mark_rank(r.name), r.added)


def _fold(rows: list[FileRow]) -> list[FileRow]:
    """Versions of one file as one row (decision 1321): the newest, the rest under it, newest first. A pinned file stays a
    row of its own, so Pinned lists it; an old version on its file's document isn't pinned (``pin_rows``), so it folds under it.
    An old version joins the saved file on its task that holds its document first (Replace it keeps the old copy on the same
    document, release 5.206, whatever the new file's name), and only then a file of its name (release 5.278)."""
    current: dict[object, FileRow] = {}
    for r in rows:
        if r.kind == "Saved file" and r.document:
            current.setdefault((r.task, r.document), r)  # on its own task first, then on any task listed
            current.setdefault(r.document, r)
    keys: dict[tuple[str, ...], list[FileRow]] = {}
    for r in rows:
        if r.kind in _FILES or (r.kind == "Link" and r.ring):
            held_by = (current.get((r.task, r.document)) or current.get(r.document)) if r.kind == "Old version" else None
            k = _version_of(held_by if held_by is not None else r)
            if k is not None:
                keys.setdefault(k, []).append(r)
    folded: set[int] = set()
    for group in keys.values():
        if len(group) < 2:
            continue
        group.sort(key=_newest, reverse=True)
        head, rest = group[0], [r for r in group[1:] if not r.pinned]
        head.older = rest
        folded.update(id(r) for r in rest)
    return [r for r in rows if id(r) not in folded]


def rows(pages: Pages, picked: str, stop_at_projects: bool = False, uses: dict[str, str] | None = None,
         order: Sequence[str] | None = None) -> list[FileRow]:
    """Every file and link of what's gathered for ``picked`` (decisions 1318 and 1323), each once, versions folded
    (1321); in ``resource_order``, the task picked's first. ``uses``: each document's last use (``pins.last_uses``).
    ``order``: the tasks to list instead, in their order: the task page's, its scope's (release 5.278, decision 1333)."""
    m = pages.m
    uses = uses or {}
    if picked not in m.tasks:
        return []
    order = [x for x in (ws.resource_order(m, picked, stop_at_projects) if order is None else order) if x in m.tasks]
    place = {t: i for i, t in enumerate(order)}
    ups = set(ws.above(m, picked))
    came: dict[tuple[str, str], Capture] = {}
    for tid in order:
        for c in m.notes_of(tid):
            for d in c.document_ids:
                came.setdefault((tid, d), c)
    copies: dict[tuple[str, str, bool], SavedCopy] = {}
    for f in m.copies:
        copies.setdefault((f.task, f.name, f.old), f)
    # A document held on its task, an old version too, is that saved file: never its original again (``files_of`` lists an
    # old version's original as a linked file, as only the saved file it took the place of stands for it there).
    held_on = {(f.task, f.document) for f in m.copies}
    out: list[FileRow] = []

    def whose(row: FileRow) -> FileRow:
        row.whose = m.task(row.task).title
        row.arrow = "" if row.task == picked else "↑" if row.task in ups else "↳"
        row.place = place.get(row.task, len(order))
        row.opened = uses.get(row.document, "") if row.document else ""
        return row

    seen: set[object] = set()
    for f in pages.files_in(order):
        if f.kind == "Link":  # a link document's row is the Links' (below), named for what it is
            continue
        if f.kind in ("Linked file", "Email attachment") and (f.task, f.document) in held_on:
            continue
        key = (f.kind, f.name, f.task) if f.kind == "Old version" else f.document or (f.kind, f.name)
        if key in seen:
            continue
        seen.add(key)
        d = m.documents.get(f.document)
        original = d.original if d is not None and d.original else ""
        type_ = file_type(f.name, original)
        held = f.kind in ("Saved file", "Old version")
        copy = copies.get((f.task, f.name, f.kind == "Old version")) if held else None
        name_day, name = dated_name(f.name) if held else ("", f.name)
        c = (m.captures.get(copy.from_capture or "") if copy is not None else None) or came.get((f.task, f.document))
        if c is None and d is not None and d.capture:
            c = m.captures.get(d.capture)
        show = f"show:copy:{copy.id}" if copy is not None else f"show:doc:{f.document}"
        href = f"opendoc:{f.document}" if f.kind == "Folder" else show
        row_key = f"copy:{copy.id}" if copy is not None else f"doc:{f.document}"
        added = _added(name_day, c)
        out.append(whose(FileRow(row_key, f.task, f.document, f.kind, type_, chip_of(f.kind, type_, name), name,
                                 description(d) if d is not None else "", href, show, "", False, added,
                                 came=from_words(c, d, held), came_at=c.saved if c is not None else added,
                                 copy=copy.id if copy is not None else None)))
    addresses: set[str] = set()
    for tid in order:
        for x in links_of(m, tid, pages.reference_links):
            if x.kind == "folder" or x.address in addresses or (x.document and x.document in seen):
                continue
            addresses.add(x.address)
            if x.document:
                seen.add(x.document)
                d = m.documents.get(x.document)
                type_ = link_type(x.address)
                ring = links_to_a_file(x.address)
                own = description(d) if d is not None else ""
                words = own if own and own != x.name else ""
                c = came.get((tid, x.document))
                out.append(whose(FileRow(f"doc:{x.document}", tid, x.document, "Link", type_, chip_of("Link", type_, x.name, ring),
                                         x.name, words or x.where, f"opendoc:{x.document}", "", x.address, ring, x.at,
                                         came=from_words(c, d, False), came_at=x.at, second="" if words else x.where)))
            else:
                kind = "Reference" if x.kind == "reference" else "Text link"
                out.append(whose(FileRow(f"url:{x.address}", tid, "", kind, "link", "Links", x.name, x.where,
                                         "openurl:" + quote(x.address, safe=""), "", x.address, False, x.at,
                                         came="a reference field" if kind == "Reference" else "the notes", second=x.where)))
    return _fold(pin_rows(out, m.pins.get(picked, [])))


def pin_rows(rows: list[FileRow], pinned: Sequence[str]) -> list[FileRow]:
    """Each row's place among ``pinned`` (a task's pins, which are documents), or -1. A pin is its document's, so its
    current file's: an old version on the document of a saved file listed isn't pinned with it (Replace it keeps the old
    copy on the same document when the same file is saved again, release 5.278). An old version with a document of its
    own, the file that took its place a new one, keeps the pin set while it was current, so it stays listed in Pinned and
    can be unpinned. Find files' branches pin their rows again with this (release 5.279)."""
    pins = {d: i for i, d in enumerate(pinned)}
    held = {r.document for r in rows if r.kind == "Saved file" and r.document}
    for r in rows:
        own = r.document and not (r.kind == "Old version" and r.document in held)
        r.pin = pins.get(r.document, -1) if own else -1
    return rows


# ---- the chips, the groups and the sorts ----
def kinds(rows: list[FileRow]) -> list[tuple[str, int]]:
    """The chips after All (decision 1319): each kind present, with how many rows, in ``KIND_ORDER``."""
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.chip] = counts.get(r.chip, 0) + 1
    return [(k, counts[k]) for k in KIND_ORDER if counts.get(k)]


def matches(r: FileRow, words: list[str]) -> bool:
    """Whether a row has every word of the filter (decision 1318), as ``workspace.matches`` reads a row: in its name, its
    description, the task it's on and a link's address; its folded versions' names too."""
    hay = "\n".join((r.name, r.description, r.whose, r.address, r.second, *(o.name for o in r.older))).casefold()
    return all(w in hay for w in words)


def found(rows: list[FileRow], documents: list[str], words: list[str], neg: list[str] | tuple[str, ...] = (),
          recorded: set[str] | None = None, later: list[str] | tuple[str, ...] = ()) -> list[FileRow]:
    """Find files' search on its Files tab (release 5.279, decision 1360): the rows of ``documents``, the documents its
    first tier found, in their order, each row once; a folded version found brings its row. Then the rows with no record
    (no document, or one not in ``recorded`` when it's given), in their order, whose words have every one of ``words`` and
    none of ``neg``, so a reference field's link or a link typed in the notes is found by its words. Then the rows of
    ``later``, the second tier's documents, so its finds arrive below and nothing above them moves.

    A row with no record is matched as ``finder`` matches a record: its name, its second line, a link's address and its
    folded versions' names, accents folded (``overview.fold``, as ``finder.terms`` folds the words); not the task it's on,
    whose title would find every link on it."""
    by_doc: dict[str, FileRow] = {}
    for r in rows:
        if r.document:
            by_doc.setdefault(r.document, r)
        for o in r.older:
            if o.document:
                by_doc.setdefault(o.document, r)
    out: list[FileRow] = []
    seen: set[int] = set()

    def add(r: FileRow | None) -> None:
        if r is not None and id(r) not in seen:
            seen.add(id(r))
            out.append(r)

    for d in documents:
        add(by_doc.get(d))
    if words:
        for r in rows:
            if id(r) in seen or (r.document and (recorded is None or r.document in recorded)):
                continue
            hay = fold("\n".join((r.name, r.description, r.address, r.second, *(o.name for o in r.older))))
            if all(w in hay for w in words) and not any(n in hay for n in neg):
                add(r)
    for d in later:
        add(by_doc.get(d))
    return out


def opened_by(rows: list[FileRow], documents: list[str] | set[str]) -> set[str]:
    """The rows whose folded older version was found (release 5.279): they're shown with their versions open."""
    docs = set(documents)
    return {r.key for r in rows if any(o.document in docs for o in r.older)}


def _sorted(rows: list[FileRow], sort: str) -> list[FileRow]:
    newest = sorted(rows, key=lambda r: r.name.casefold())
    newest.sort(key=lambda r: r.added, reverse=True)
    if sort == "name":
        return sorted(rows, key=lambda r: (r.name.casefold(), r.added))
    if sort == "opened":  # the opened first, the latest first; then the never opened, the newest added first (1320)
        return sorted(newest, key=lambda r: r.opened or "", reverse=True)
    return newest


def grouped(rows: list[FileRow], group: str = "type", sort: str = "newest", kind: str = "", query: str = "") -> list[Group]:
    """Files' groups (decision 1320): the task picked's pinned files first, in their order, not listed again below; then
    by ``group`` ("type", "subtask", "month" or "none": one group, All files, or Not pinned under Pinned), each sorted by
    ``sort`` ("newest", "opened" or "name"). ``kind`` keeps one chip's rows; ``query``'s words filter, as you type. Empty
    groups are left out."""
    words = query.casefold().split()
    shown = [r for r in rows if (not kind or r.chip == kind) and (not words or matches(r, words))]
    out: list[Group] = []
    pinned = sorted((r for r in shown if r.pinned), key=lambda r: r.pin)
    if pinned:
        out.append(Group("pinned", "Pinned", pinned))
    rest = [r for r in shown if not r.pinned]
    if group == "type":
        for chip in KIND_ORDER:
            these = [r for r in rest if r.chip == chip]
            if these:
                out.append(Group(f"type:{chip}", chip, _sorted(these, sort)))
    elif group == "subtask":
        by: dict[str, list[FileRow]] = {}
        for r in sorted(rest, key=lambda r: r.place):
            by.setdefault(r.task, []).append(r)
        out += [Group(f"task:{t}", these[0].whose, _sorted(these, sort)) for t, these in by.items()]
    elif group == "month":
        months: dict[str, list[FileRow]] = {}
        for r in rest:
            months.setdefault(month_of(r.added)[0], []).append(r)
        for key in sorted(months, key=lambda k: (k != "", k), reverse=True):
            out.append(Group(f"month:{key}", month_of(months[key][0].added)[1], _sorted(months[key], sort)))
    elif rest:
        out.append(Group("all", "Not pinned" if pinned else "All files", _sorted(rest, sort)))
    return out


# ---- At hand (decision 1325) ----
def at_hand(rows: list[FileRow], pages: Pages, picked: str, emails: list[ws.Row] | None = None,
            meetings: list[ws.Row] | None = None) -> AtHand:
    """At hand's four short groups, each left out when it's empty: Pinned (the task picked's pins, in order), Opened lately
    (the files last opened from DocRepo, the newest five, not those pinned), Newest emails (the three newest conversations,
    ``emails`` as ``workspace._emails`` lists them, newest first) and Meetings (the three latest, ``meetings`` as
    ``workspace._meetings`` lists them)."""
    today = pages.today
    groups: list[tuple[str, list[HandRow]]] = []

    def file_row(r: FileRow, day: str) -> HandRow:
        return HandRow(f"wsfile:{r.key}", img_of(r), r.name, day, f"{r.name}\n{r.description}".strip(), r.key)

    pinned = sorted((r for r in rows if r.pinned), key=lambda r: r.pin)
    if pinned:
        groups.append(("Pinned", [file_row(r, day_words(r.added, today)) for r in pinned]))
    lately = sorted((r for r in rows if r.opened and not r.pinned), key=lambda r: r.opened, reverse=True)[:OPENED_LATELY]
    if lately:
        groups.append(("Opened lately", [file_row(r, opened_words(r.opened, today)) for r in lately]))
    if emails:
        hand = []
        for e in emails[:NEWEST_EMAILS]:
            n = re.search(r"(\d+)\s*</span>", e.after)
            hand.append(HandRow(e.href, e.mark, e.name + (f" · {n.group(1)}" if n else ""), e.day, f"{e.name}\n{e.second}".strip()))
        groups.append(("Newest emails", hand))
    if meetings:
        groups.append(("Meetings", [HandRow(r.href, r.mark, r.name, r.day, f"{r.name}\n{r.second}".strip()) for r in meetings[:LATEST_MEETINGS]]))
    return AtHand(groups)


# ---- the card (decision 1326) ----
def is_words(r: FileRow) -> str:
    """What a file is, for its card: "a link to an Excel file on SharePoint", "a saved file", "a linked file, read where it
    is", "an email's attachment"."""
    app = app_of(r.address) if r.address else ""
    on = f" on {app}" if app else ""
    if r.kind == "Link" and r.ring:
        name = {"Visio": "Visio", "Text": "text"}.get(r.chip) or TYPE_NAMES.get(r.type, "")
        what = f"{name} file" if name and name != "Other" else "file"
        return f"a link to {'an' if what[0].lower() in 'aeiou' else 'a'} {what}{on}"
    return {"Link": f"a link{' in ' + app if app else ''}", "Saved file": "a saved file", "Old version": "an older version, held",
            "Linked file": "a linked file, read where it is", "Email attachment": "an email's attachment",
            "Folder": "a folder, opened in File Explorer", "Reference": "a reference field's link",
            "Text link": "a link typed in the notes"}.get(r.kind, "a file")


def older_words(o: FileRow, today: date) -> str:
    """A folded version in words, for a card or a tooltip: its name, its day, and whether it's held or a link."""
    day = day_words(o.added, today)
    held = "a link" if o.is_link else "held"
    return ", ".join(x for x in (o.name, day, held) if x)


def card_facts(r: FileRow, pages: Pages) -> CardFacts:
    """A file's card (decision 1326): its name and description; what it is; the task it's on, with ↑ or ↳; where it came
    from and when; when it was last opened; its older versions with their days, each held or a link."""
    today = pages.today
    lines = [("Is", is_words(r)), ("On", f"{r.arrow} {r.whose}".strip())]
    when = long_date(to_date(r.came_at[:10]), today) if r.came_at[:10] else ""
    came = ", ".join(x for x in (r.came, when) if x)
    if came:
        lines.append(("From", came))
    if r.document:
        lines.append(("Opened", opened_words(r.opened, today) or "not from DocRepo yet"))
    if r.older:
        lines.append(("Older", "\n".join(older_words(o, today) for o in r.older)))
    if r.document and (notes := notes_words(pages, r.document)):
        lines.append(("Notes", notes))
    words = r.description if r.description and r.description != r.second else ""
    return CardFacts(r.name, words, lines)


def notes_words(pages: Pages, document_id: str) -> str:
    """The newest notes about a file for its card (release 5.324, decision 1601), a line each; "" with none."""
    from docrepo import file_notes

    shown, more = file_notes.newest(pages.m, document_id, pages.today)
    return "\n".join([*(words for _, _, words in shown), *([f"and {more} more, in its Details"] if more else [])])


def find(rows: list[FileRow], key: str) -> FileRow | None:
    """The row with ``key``, a folded version too."""
    for r in rows:
        if r.key == key:
            return r
        for o in r.older:
            if o.key == key:
                return o
    return None


__all__ = ["AtHand", "CardFacts", "FileRow", "GROUPS", "Group", "HandRow", "KINDS", "KIND_OF", "KIND_ORDER", "RING_TIP", "SORTS",
           "at_hand", "card_facts", "chip_of", "day_words", "find", "from_words", "grouped", "img_of", "is_words", "kinds", "links_to_a_file", "mark_of",
           "found", "matches", "month_of", "notes_words", "older_words", "opened_by", "opened_words", "pin_rows", "rows", "type_words"]
