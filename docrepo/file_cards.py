"""A card for every file, and every file of a project listed (release 5.254; the design workspace's
``docs/mods/agent-map-plan.md``, decision 1187). No Qt.

A project's work can hold hundreds of files, so what DocRepo knows of each goes in three layers:

- **a card** for every file, ``Documents\\<document ID>\\card.md`` beside its ``extracted.txt`` (``card``): what it is,
  the owner's description, where it came from (``origin``: an email's sender, subject and time, a capture, or a save),
  when it came in, the tasks it's on and their projects, where it's kept, its size and whether its text could be read,
  and its versions; a meeting's transcript says whose it is (decision 1188). Every document ``file_rows.doc_places``
  gives a place has one; one that loses its place is retired (``agent_pack.retire``), never deleted. A card is written
  with the pages of a task it's on, and every card on ``rebuild``; the daily work writes only those not there yet (the
  amendment to decision 1187's timings, ``write_cards``);
- **one line** for a file wherever a project lists files (``line``): the day it came in, its kind, its name, its
  description cut, the email it came with, its task and its card;
- **a project's files**, ``Tasks\\<ID>\\Project files.md`` (``files_page``): every file of the project and its work once,
  by month, newest first, written and retired with its Project.md (``project_page``). Project.md's Files names it.

Task.md's own file lines are as they were: each carries the document ID, and the data root's guide says where its card is.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from docrepo import agent_pack, notes_page
from docrepo.dates import minutes
from docrepo.file_rows import DocPlace, doc_places
from docrepo.links import document_lines, is_folder, is_link, kept_title, listed_name, own_words
from docrepo.model import TYPE_NAMES, Capture, Document, FileEntry, Model, SavedCopy, Version
from docrepo.pages import TASK_FILE, _cell, _text, _write, capture_dir, cut, head_lines, rel_link, task_dir
from docrepo.safe_fs import SafeFS
from docrepo.task_tile import listed

if TYPE_CHECKING:
    from docrepo.pages import Pages

#: The folder of each document's files in the data root, and the card's name in it.
DOCUMENTS_DIR = "Documents"
CARD_FILE = "card.md"
#: A project's list of its files, in its task's folder.
PROJECT_FILES = "Project files.md"
#: Each kind of file (``Model.files_of``), in the order Project.md counts them, one and many.
KIND_WORDS = {
    "Saved file": ("saved file", "saved files"),
    "Old version": ("old version", "old versions"),
    "Email attachment": ("email attachment", "email attachments"),
    "Linked file": ("linked file", "linked files"),
    "Link": ("link", "links"),
    "Folder": ("folder", "folders"),
}
#: How much of a description, and of an email's subject, a file's line shows.
DESCRIPTION_CUT = 120
#: How many lines of one link's notes a card quotes (release 5.324): the rest are on the task's page.
NOTE_LINES = 60
SUBJECT_CUT = 60


def card_parts(document_id: str) -> list[str]:
    """A card's path from the data root, as parts: ``Documents``, its ID, ``card.md``."""
    return [DOCUMENTS_DIR, document_id, CARD_FILE]


@dataclass
class Index:
    """What every card reads, worked out once for a ``Pages``: each document's place, the capture it came with first,
    the tasks it's pinned on, its saved files and its versions."""

    places: dict[str, DocPlace]
    first: dict[str, str] = field(default_factory=dict)
    pinned: dict[str, list[str]] = field(default_factory=dict)
    copies: dict[str, list[SavedCopy]] = field(default_factory=dict)
    versions: dict[str, list[Version]] = field(default_factory=dict)


def index(pages: Pages) -> Index:
    """The cards' index for these pages, built when first asked."""
    if pages.cards is None:
        m = pages.m
        ix = Index(doc_places(m))
        for c in sorted(m.captures.values(), key=lambda c: (c.saved, c.id)):
            if not c.discarded:
                for d in c.document_ids:
                    ix.first.setdefault(d, c.id)
        for task, docs in m.pins.items():
            for d in docs:
                ix.pinned.setdefault(d, []).append(task)
        for f in m.copies:
            ix.copies.setdefault(f.document, []).append(f)
        for v in m.versions:
            ix.versions.setdefault(v.document, []).append(v)
        pages.cards = ix
    return pages.cards  # type: ignore[return-value]


# ---- a file's facts ----
def live_tasks(m: Model, place: DocPlace | None) -> list[str]:
    """The tasks a file is on, not discarded, in the order they took it."""
    return [t for t in (place.tasks if place else []) if t in m.tasks and not m.tasks[t].discarded]


def came_in(ix: Index, m: Model, document_id: str) -> str:
    """When a file first came in, as stored: its first capture's time, else the capture its saved file came from."""
    place = ix.places.get(document_id)
    if place and place.added:
        return place.added
    for f in ix.copies.get(document_id, []):
        c = m.captures.get(f.from_capture or "")
        if c is not None:
            return c.saved
    return ""


def came_with(m: Model, d: Document, ix: Index | None = None) -> Capture | None:
    """The capture a file came with: its own (an attachment's or a picture's), else the one its saved file came from,
    else the first live capture that lists it."""
    for cid in (d.capture, *(f.from_capture for f in (ix.copies.get(d.id, []) if ix else m.copies) if f.document == d.id)):
        if cid and cid in m.captures:
            return m.captures[cid]
    if ix is not None:
        first = ix.first.get(d.id)
        return m.captures.get(first) if first else None
    found = [c for c in m.captures.values() if not c.discarded and d.id in c.document_ids]
    return min(found, key=lambda c: (c.saved, c.id)) if found else None


def _email_of(c: Capture, d: Document):
    """The email a file came with in an email capture: the one at the file's position, else the capture's first."""
    at = c.document_ids.index(d.id) if d.id in c.document_ids else 0
    return c.emails[at] if at < len(c.emails) else c.emails[0]


def kind_of(pages: Pages, d: Document, task: str | None) -> str:
    """A file's kind as ``files_of`` names it on ``task``; worked out as ``files_of`` does when it isn't there."""
    if task is not None:
        entry = next((f for f in pages.files_of(task) if f.document == d.id), None)
        if entry is not None:
            return entry.kind
    copies = index(pages).copies.get(d.id, [])
    if copies:
        return "Saved file" if any(not f.old for f in copies) else "Old version"
    return "Link" if is_link(d.original) else "Folder" if is_folder(d.original) else "Linked file" if d.original else "Email attachment"


def description(d: Document) -> str:
    """The owner's description on one line, or "" when there's none or DocRepo made it up (release 5.83's test,
    ``notes_page.made_up``, as ``links.own_words`` reads it: with a folder's "Attached folder" too)."""
    return own_words(d.description, d.name)


def origin(m: Model, d: Document, here: list[str], ix: Index | None = None) -> str:
    """Where a file came from, in words, with links from the folder ``here``: an email's sender, subject and time; an email
    captured before its emails were kept; a capture and its types; pasted or dropped on a task's notes; or saved on a task."""
    c = came_with(m, d, ix)
    if c is None:
        saved = next((f for f in (ix.copies.get(d.id, []) if ix else m.copies) if f.document == d.id and f.task in m.tasks), None)
        return f"saved on {_task_link(m, here, saved.task)}" if saved else "Not known"
    link = f"[{c.id}]({rel_link(here, [*capture_dir(c), 'capture.md'])})"
    if c.source == "outlook_email":
        if c.emails:
            e = _email_of(c, d)
            sent = f", sent {minutes(e.sent)}" if e.sent else ""
            return f'an email from {_one(e.sender) or "an unknown sender"}, "{_one(e.subject)}"{sent} ({link})'
        return f"an email captured {c.saved[:10]} ({link})"
    if c.page_made:
        task = next((t for t in m.capture_tasks(c) if t in m.tasks), None)
        on = f"{_task_link(m, here, task)}'s notes" if task else "a task's notes"
        return f"pasted or dropped on {on}, {c.saved[:10]}"
    types = ", ".join(TYPE_NAMES[k] for k in c.types if k in TYPE_NAMES)
    return f"a {types + ' ' if types else ''}capture, {c.saved[:10]} ({link})"


def _one(text: str | None) -> str:
    return " ".join((text or "").split())


def _task_link(m: Model, here: list[str], task_id: str) -> str:
    return f"[{_text(m.task(task_id).title)}]({rel_link(here, [*task_dir(task_id), TASK_FILE])})"


def _project_link(m: Model, here: list[str], task_id: str) -> str:
    """A task's link, with its project's page after it: "(project: [X](…/Project.md))"; nothing when it has none. A
    project's own is its page."""
    from docrepo.project_page import PROJECT_FILE

    homes = [task_id] if m.is_project(task_id) else m.projects_of(task_id)
    pages = [f"[{_text(m.task(p).title)}]({rel_link(here, [*task_dir(p), PROJECT_FILE])})" for p in homes]
    return _task_link(m, here, task_id) + (f" (project: {listed(pages)})" if pages else "")


def size_words(size: int | None) -> str:
    """A file's size: "18 KB", "2.4 MB"; "" when it isn't known."""
    if size is None:
        return ""
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024)):,} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def own_file(d: Document) -> list[str] | None:
    """A linked file that's in a task's Files folder in the data root, a picture pasted on its notes page (decision 124):
    its path from the data root, as parts; None for any other."""
    parts = PureWindowsPath(d.original or "").parts
    if len(parts) >= 4 and parts[-2] == "Files" and parts[-4] == "Tasks":
        return ["Tasks", parts[-3], "Files", parts[-1]]
    return None


def _where(pages: Pages, d: Document, kind: str, here: list[str]) -> str:
    """Where a file is kept: a saved file's copies in the data root as links, an old version saying so; a linked file's,
    a folder's or a link's path or address as code, never a link to follow (round 1's decision 5), but a picture pasted
    on a notes page, in a task's Files folder, as a link; an email attachment in its capture's folder."""
    m = pages.m
    own = own_file(d) if kind == "Linked file" else None
    if own is not None:
        return f"[{_text('/'.join(own))}]({rel_link(here, own)})"
    if kind in ("Saved file", "Old version"):
        found = []
        for f in index(pages).copies.get(d.id, []):
            parts = ["Tasks", f.task, "Files", *(["_old versions"] if f.old else []), f.name]
            words = f"[{_text('/'.join(parts))}]({rel_link(here, parts)})"
            found.append(words + ((f" (an old version, replaced {f.replaced})" if f.replaced else " (an old version)") if f.old else ""))
        return "; ".join(found) or "Not known"
    if kind in ("Linked file", "Folder", "Link"):
        return f"`{d.original}`" if d.original else "Not known"
    c = m.captures.get(d.capture or "")
    if c is None:
        return "Not known"
    parts = [*capture_dir(c), "attachments", d.name]
    return f"[{_text('/'.join(parts))}]({rel_link(here, parts)})"


def _text_words(d: Document, cap: int | None = None) -> str:
    """Whether its text could be read: a link to ``extracted.txt`` with its size, a part, none, or not read. ``cap``, a
    transcript's (decision 1188): how much of it is read, where other files are cut sooner."""
    note = _one(d.text_note)
    chars = f", {d.text_chars:,} characters" if d.text_chars is not None else ""
    if cap is not None:
        chars += f", read up to {cap:,} characters"
    if d.text_status == "ok":
        return f"[extracted.txt](extracted.txt){chars}"
    if d.text_status == "partial":
        return f"[extracted.txt](extracted.txt){chars}; partial: {note or 'not all of it could be read'}"
    if d.text_status == "none":
        return f"none: {note}" if note else "none"
    if d.text_status == "error":
        return f"error: {note}" if note else "error"
    return "not read"


def card(pages: Pages, d: Document) -> str:
    """``Documents\\<document ID>\\card.md``: what DocRepo knows of one file."""
    m, ix = pages.m, index(pages)
    here = [DOCUMENTS_DIR, d.id]
    place = ix.places.get(d.id)
    tasks = live_tasks(m, place)
    kind = kind_of(pages, d, tasks[0] if tasks else None)
    rows = [("ID", d.id), ("Kind", kind)]
    name = listed_name(d)  # a link by the name it's listed by (release 5.270, decision 1322), its title kept below
    title = kept_title(d.original or "", d.name) if is_link(d.original) else ""  # a title, not DocRepo's reading or the address
    if title and title != name:
        rows.append(("Its title", title))
    of = _transcript_of(pages, d, here)
    if of:
        rows.append(("Transcript of", of))
    rows += [("Description", description(d) or "None"), ("Came from", origin(m, d, here, ix)),
            ("Came in", minutes(came_in(ix, m, d.id)) or "Not known"),
            ("On tasks", "; ".join(_project_link(m, here, t) for t in tasks) or "Not filed yet")]
    pinned = [t for t in ix.pinned.get(d.id, []) if t in m.tasks and not m.tasks[t].discarded]
    if pinned:
        rows.append(("Key document on", "; ".join(_task_link(m, here, t) for t in pinned)))
    rows.append(("Where it is", _where(pages, d, kind, here)))
    facts = [x for x in (size_words(d.size), f"modified {d.modified[:10]}" if d.modified else "") if x]
    if facts:
        rows.append(("File", ", ".join(facts)))
    from docrepo.transcripts import TEXT_CAP  # transcripts imports what pages does

    rows.append(("Text", _text_words(d, TEXT_CAP if of else None)))
    out = [f"# {name}", "", *head_lines(pages.generated, "Change the file in the browse tool."),
           "| Field | Value |", "|---|---|", *[f"| {a} | {_cell(b)} |" for a, b in rows], ""]
    versions = sorted(ix.versions.get(d.id, []), key=lambda v: (v.at, v.id), reverse=True)
    if versions:
        out += ["## Versions", ""]
        for v in versions:
            summary = ""
            if v.summary:
                summary = (f" · an AI's summary was pasted: see {_task_link(m, here, tasks[0])}'s Summary log" if tasks
                           else " · an AI's summary was pasted")
            out.append(f"- {minutes(v.at)} · {_one(v.difference) or 'changed'}{summary}")
        out.append("")
    out += _notes_about(pages, d, here)
    return "\n".join(out)


def _notes_about(pages: Pages, d: Document, here: list[str]) -> list[str]:
    """Notes about this file (release 5.324, decision 1601): the notes that link to it, by day and task, newest first, each
    day linking to the task's page. Quoted, as they're the owner's words, not the card's."""
    from docrepo import file_notes  # reads notes pages, which this module is imported beside

    m = pages.m
    groups = file_notes.notes_about(m, d.id)
    if not groups:
        return []
    out = ["## Notes about this file", ""]
    for g in groups:
        out += [f"### {notes_page.day_title(g.day) if g.day else 'No day'} · {_task_link(m, here, g.task)}", ""]
        for n in g.notes:
            was = file_notes.version_words(m, d.id, n)
            if was:
                out += [f"_{_text(was[:1].upper() + was[1:])}._", ""]
            out += [*(f"> {x}" for x in n.lines[:NOTE_LINES]),
                    *([f"> … and {len(n.lines) - NOTE_LINES} more lines"] if len(n.lines) > NOTE_LINES else []), ""]
    return out


def _transcript_of(pages: Pages, d: Document, here: list[str]) -> str:
    """A meeting's transcript (decision 1188): the meeting, a link to its Task.md, its day, and its meeting page; "" for any
    other file."""
    from docrepo import meeting_page, transcripts  # each imports what pages does

    m = pages.m
    if not transcripts.is_transcript(m, d.id):
        return ""
    task = next((f.task for f in index(pages).copies.get(d.id, []) if not f.old and f.task in m.tasks), None)
    if task is None:
        return ""
    words = _task_link(m, here, task)
    if meeting_page.is_meeting(m.tasks[task]):
        words += f", {meeting_page.facts(pages, task).day} · its [meeting page]({rel_link(here, [*task_dir(task), meeting_page.MEETING_FILE])})"
    return words


# ---- a file's line, and a project's files ----
def _file_link(m: Model, here: list[str], d: Document, entry: FileEntry | None) -> str:
    """A file's name, a link to the file when DocRepo holds it (a saved file or an attachment), plain text otherwise."""
    name = _text(listed_name(d))
    if entry is not None and entry.kind in ("Saved file", "Old version"):
        parts = ["Tasks", entry.task, "Files", *(["_old versions"] if entry.kind == "Old version" else []), entry.name]
        return f"[{_text(entry.name)}]({rel_link(here, parts)})"
    if (entry is None or entry.kind == "Email attachment") and d.capture and d.capture in m.captures:
        return f"[{name}]({rel_link(here, [*capture_dir(m.captures[d.capture]), 'attachments', d.name])})"
    own = own_file(d) if entry is None or entry.kind == "Linked file" else None
    return f"[{name}]({rel_link(here, own)})" if own else name


def line(pages: Pages, here: list[str], d: Document, task: str,
         place: Callable[[Document, str], str] | None = None) -> str:
    """One file as a project lists it, from the folder ``here``: the day it came in, its kind, its name, its description
    cut at 120 characters, the email it came with (or "pasted on the notes"), the task it's on with "and 2 more" when it's
    on others, and its card. With ``place`` (release 5.295, a handover folder's Files.md, decision 1448), where the file is,
    in its words from its kind, in the card's place."""
    m, ix = pages.m, index(pages)
    entry = next((f for f in pages.files_of(task) if f.document == d.id), None)
    kind = entry.kind if entry is not None else kind_of(pages, d, None)
    parts = [came_in(ix, m, d.id)[:10] or "undated", kind, _file_link(m, here, d, entry)]
    # A link's second line, as every list has it (release 5.270, decision 1322): the owner's words when they aren't its name.
    words = document_lines(d)[1] if is_link(d.original) else description(d)
    if words:
        parts.append(cut(words, DESCRIPTION_CUT))
    c = came_with(m, d, ix)
    if c is not None and c.source == "outlook_email":
        if c.emails:
            e = _email_of(c, d)
            parts.append(f'from {_one(e.sender) or "an unknown sender"}\'s email "{cut(e.subject or "", SUBJECT_CUT)}"')
        else:
            parts.append("from an email")
    elif c is not None and c.page_made:
        parts.append("pasted on the notes")
    others = [t for t in live_tasks(m, ix.places.get(d.id)) if t != task]
    parts.append(f"on {_task_link(m, here, task)}" + (f" and {len(others)} more" if others else ""))
    parts.append(place(d, kind) if place is not None else f"[card]({rel_link(here, card_parts(d.id))})")
    return "- " + " · ".join(parts)


def files_in(pages: Pages, ids: Iterable[str]) -> list[tuple[Document, str]]:
    """Every file of these tasks once, with the first task it's on among them, in their order."""
    seen: dict[str, str] = {}
    for t in ids:
        for f in pages.files_of(t):
            if f.document in pages.m.documents:
                seen.setdefault(f.document, t)
    return [(pages.m.documents[d], t) for d, t in seen.items()]


def newest_first(pages: Pages, found: list[tuple[Document, str]]) -> list[tuple[Document, str]]:
    """Files by the time they came in, newest first."""
    ix = index(pages)
    return sorted(found, key=lambda x: (came_in(ix, pages.m, x[0].id), x[0].id), reverse=True)


def kind_counts(pages: Pages, found: list[tuple[Document, str]]) -> str:
    """"131 saved files, 2,250 email attachments, 1 link": each kind with any, in ``KIND_WORDS``' order."""
    counts: dict[str, int] = {}
    for d, t in found:
        entry = next((f for f in pages.files_of(t) if f.document == d.id), None)
        k = entry.kind if entry is not None else kind_of(pages, d, None)
        counts[k] = counts.get(k, 0) + 1
    order = [*KIND_WORDS, *sorted(k for k in counts if k not in KIND_WORDS)]
    return ", ".join(f"{counts[k]:,} {KIND_WORDS.get(k, (k.lower(), k.lower() + 's'))[counts[k] != 1]}" for k in order if counts.get(k))


def files_page(pages: Pages, t, ids: list[str] | None = None, place: Callable[[Document, str], str] | None = None) -> str:
    """``Tasks\\<ID>\\Project files.md``: every file of a project and its work once, by month of the day it came in,
    newest first, each as a line; then the projects inside, which have their own. With ``ids`` (release 5.295, a handover
    folder's Files.md, decision 1448) the files of those tasks, the projects inside among them, so none is named apart;
    with ``place``, each line ends with where the file is (``line``) rather than its card."""
    m = pages.m
    here = task_dir(t.id)
    from docrepo.project_page import PROJECT_FILE

    found = newest_first(pages, files_in(pages, m.work_of(t.id) if ids is None else ids))
    n = len(found)
    ends = "where the file is" if place is not None else "the file's card"
    out = [f"# {t.title}: files", "", *head_lines(pages.generated, "Change the project in the browse tool."),
           f"From [Project.md]({rel_link(here, [*here, PROJECT_FILE])}). {n:,} file{'s' if n != 1 else ''} across the work, "
           f"newest first. Each line ends with {ends}.", ""]
    if not found:
        out += ["_No files yet._", ""]
    ix = index(pages)
    month = None
    for d, task in found:
        mo = came_in(ix, m, d.id)[:7] or "Undated"
        if mo != month:
            if month is not None:
                out.append("")
            out += [f"## {mo}", ""]
            month = mo
        out.append(line(pages, here, d, task, place))
    if found:
        out.append("")
    inner = m.inner_projects(t.id) if ids is None else []
    if inner:
        named = " · ".join(f"[{_text(m.task(x).title)}]({rel_link(here, [*task_dir(x), PROJECT_FILES])})" for x in inner)
        out += [f"Projects inside have their own: {named}", ""]
    return "\n".join(out)


# ---- writing the cards ----
def write_card(pages: Pages, data_root: Path, fs: SafeFS, document_id: str) -> int:
    """Write one document's card when its text changed (release 5.270: a link renamed). Returns 1 when it was written."""
    d = pages.m.documents.get(document_id)
    return _write(fs, data_root.joinpath(*card_parts(document_id)), card(pages, d)) if d is not None else 0


def write_cards(pages: Pages, data_root: Path, fs: SafeFS, task_ids: list[str] | None, all_cards: bool = False,
                also: Iterable[str] = ()) -> int:
    """Write the cards, each only when its text changed. With ``task_ids``, those of the files of the tasks written, and of
    those their notes link to (release 5.324; ``also``, more documents). On a
    whole write (``task_ids`` None) with ``all_cards`` (``rebuild``), every one, retiring each whose file has no place any
    more; without it (the daily work), only those whose ``card.md`` isn't there, by a check that it exists (no read), and
    none retired: re-reading 7,504 cards to compare took 1.35 s of the daily work at three years (the amendment to decision
    1187's timings), and those in ``also``, whose notes changed. Returns how many were written."""
    m, ix = pages.m, index(pages)
    if task_ids is None:
        wanted = [d for d in ix.places if d in m.documents]
        if not all_cards:
            named = set(also)  # release 5.324: a task discarded or brought back takes its notes about them with it
            wanted = [d for d in wanted if d in named or not data_root.joinpath(*card_parts(d)).exists()]
    else:
        from docrepo import file_notes

        # And of the files these tasks' notes link to (release 5.324), wherever they are; ``also``, those just unlinked.
        linked = [d for t in task_ids for d in sorted(file_notes.linked_in(m.pages.get(t) or ""))]
        wanted = list(dict.fromkeys(d for d in [*(f.document for t in task_ids for f in pages.files_of(t)), *linked, *also]
                                    if d in ix.places and d in m.documents))
    written = 0
    for d in wanted:
        written += _write(fs, data_root.joinpath(*card_parts(d)), card(pages, m.documents[d]))
    if task_ids is None and all_cards:
        for d in m.documents:
            if d not in ix.places:
                written += agent_pack.retire(fs, data_root.joinpath(*card_parts(d)), f"{d} is on no task or capture any more",
                                             pages.generated_at)
    return written
