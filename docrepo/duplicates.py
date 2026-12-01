"""Versions of a file, caught at Save (release 5.206, the design workspace's docs/mods/workspace-files-plan.md, decisions
914 to 919): whether a file a capture brings is one DocRepo holds already, or likely a version of one.

A new file is compared with the files, saved and linked, of every task under the capture's project: the top-level task of
each chain its task is in (each project, when it's under two), and every task under it. Old versions aren't compared.

- **The same file** has the same SHA-256 and size.
- **Likely a version of it** has the same name once DocRepo's day, " (2)", " - Copy" and a version mark ("rev B",
  "version 4", "v2", "draft", "final") are taken off, and the same type. A date in a name stays: a dated series ("FEED
  review minutes 2026-11-10") isn't versions; and so does an equipment tag ("Reactor R1", "V-110").

A file inside the data root (a saved file edited where it is, and dropped again) is never compared: it's DocRepo's own.

Where a hash isn't known, the name and size stand for it: an email's attachment DocRepo has no bytes of (Outlook's size, as
Outlook gives it before anything is written), a linked file on the LAN over 50 MB (not read whole at Save), or a file
DocRepo couldn't read when it was saved.

No Qt here, so it's tested in the fast run. ``docrepo.ui.file_versions`` asks the owner, once for each row that matches,
and ``save.save_capture`` does what was answered: Use the one there, Replace it or Keep both. After the data-safety review
of 2026-11-30, Enter gives Use the one there only for the same bytes in a saved file that's there on disk, and Keep both
for every other match; Replace it is offered only for a row being saved, matching a saved file.
"""
from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo.extract import LAN_HASH_LIMIT, bytes_sha256, file_info, on_lan
from docrepo.file_rows import dated_name
from docrepo.links import is_folder, is_link
from docrepo.model import Model, SavedCopy
from docrepo.overview import family, file_type

if TYPE_CHECKING:
    from docrepo.save import FileRow

#: What the check finds (decision 914).
SAME, VERSION = "same", "version"
#: The owner's answers (decision 916): Use the one there, Replace it, Keep both. A row with none keeps both, as before.
USE, REPLACE, BOTH = "use", "replace", "both"
ANSWERS = (USE, REPLACE, BOTH)

#: What a list says a held file is, from ``Model.files_of``: the kinds compared. Links, folders and old versions aren't.
_COMPARED = ("Saved file", "Linked file", "Email attachment")
#: " (2)" and " - Copy", as Windows and DocRepo name a second file.
_NUMBERED = re.compile(r"\s*\(\d+\)$")
_COPY = re.compile(r"\s*-\s*copy$", re.IGNORECASE)
#: A version mark at a name's end, after a space, underscore, hyphen or dot: rev B, Rev. 2, revB, rev A1, revision C,
#: ver 3, version 4, draft, draft 2, final, in any case; and a lowercase v with digits, v2 or v1.2. A rev mark is a
#: letter (with up to two digits) or a number, so "Design review" keeps its last word. A capital R or V with digits is an
#: equipment tag ("Reactor R1", "V-110", "V2"), never a mark (the review of 2026-11-30, ruling 6).
_MARK = re.compile(r"[\s_.-]+(?:(?i:rev(?:ision)?[\s._]*(?:[a-z]\d{0,2}|\d{1,3})|ver(?:sion)?\.?\s*\d+(?:\.\d+)*"
                   r"|(?:draft|final)(?:\s*\d+)?)|v\d+(?:\.\d+)*)$")
_SPACES = re.compile(r"[\s_]+")


@dataclass(frozen=True)
class Held:
    """A file of the project's that a new one is compared with: its document, its name as a list shows it (a saved file's
    without its day), the task it's on, the day it came in, its SHA-256 and size as recorded, how it's held (Saved file,
    Linked file or Email attachment) and, for a saved file, its record: Replace it is offered only then (decision 916)."""

    document: str
    name: str
    task: str
    day: str
    sha256: str
    size: int | None
    kind: str
    saved: SavedCopy | None = None


@dataclass(frozen=True)
class Incoming:
    """A file a capture brings, as the check sees it: its name, its SHA-256 and size when they're known, and its original
    (a path), so a linked file isn't asked about against its own document."""

    name: str
    sha256: str = ""
    size: int | None = None
    original: str | None = None
    linked: bool = False


@dataclass(frozen=True)
class Match:
    """What the check found for a row: the same file, or likely a version of it, the held file it's about, and whether
    it's the same file by SHA-256 (not by name and size)."""

    kind: str
    held: Held
    by_hash: bool = False


# ---- names ----
def _stem_and_type(name: str) -> tuple[str, str]:
    """A name's stem and its type: the type's kind ("sheet" for .xls and .xlsx alike), or its extension for a type DocRepo
    has no kind for."""
    base = Path(name).name
    stem, dot, ext = base.rpartition(".")
    if not dot or not stem:
        stem, ext = base, ""
    kind = file_type(base)
    return stem, kind if kind != "other" else f".{ext.lower()}"


def plain_name(name: str) -> tuple[str, str]:
    """A name without DocRepo's day and " (2)", in lower case, with its type: what "the same name" means when a hash
    isn't known. "2026-11-02 Pump curve (2).pdf" gives ("pump curve", "pdf")."""
    stem, kind = _stem_and_type(dated_name(name)[1])
    return _SPACES.sub(" ", _NUMBERED.sub("", stem)).strip().casefold(), kind


def version_key(name: str) -> tuple[str, str] | None:
    """A name as its versions share it (decision 914): without DocRepo's day, " (n)", " - Copy" and a version mark, in
    lower case, with its type; None when nothing is left of it. "Rigging plan rev B.xlsx" and "2026-11-02 Rigging
    plan.xlsx" both give ("rigging plan", "sheet"); "FEED review minutes 2026-11-10.docx" keeps its date."""
    stem, kind = _stem_and_type(dated_name(name)[1])
    stem = _SPACES.sub(" ", stem).strip()
    while True:
        cut = _MARK.sub("", _COPY.sub("", _NUMBERED.sub("", stem))).strip()
        if cut == stem:
            break
        stem = cut
    return (stem.casefold(), kind) if stem.strip(" .-_") else None


# ---- what's held ----
def projects_of(m: Model, task_id: str | None) -> list[str]:
    """The top-level task of each chain a task is in: its projects, once each."""
    if not task_id or task_id not in m.tasks:
        return []
    return list(dict.fromkeys(chain[0] for chain in m.chains_of(task_id)))


def project_tasks(m: Model, task_id: str | None) -> list[str]:
    """Every task under a task's projects, in tree order, without discarded ones: where its files are compared."""
    return list(dict.fromkeys(x for p in projects_of(m, task_id) for x in family(m, p)))


def newest_saved_in(m: Model, document: str, tasks: list[str] | set[str]) -> SavedCopy | None:
    """A document's newest current saved file on one of ``tasks``: the one a match names, and the folder Replace it puts
    the new file in (the review of 2026-11-30, ruling 5: the capture's own project's, never another's)."""
    within = set(tasks)
    return next((f for f in reversed(m.saved_of(document)) if f.task in within), None)


def held_files(m: Model, task_id: str | None) -> list[Held]:
    """The files a new one on ``task_id`` is compared with (decision 914): every saved and linked file, and every email
    attachment in its capture's folder, of every task under its projects, each document once. A document saved on a task
    is that saved file (its newest under these projects), wherever else it's linked."""
    tasks = project_tasks(m, task_id)
    if not tasks:
        return []
    came: dict[str, str] = {}
    found: dict[str, tuple[str, str]] = {}  # document -> (its kind, the task it was found on)
    for t in tasks:
        for c in m.notes_of(t):
            for d in c.document_ids:
                if d not in came or c.saved < came[d]:
                    came[d] = c.saved
        for f in m.files_of(t):
            if f.kind not in _COMPARED or not f.document or f.document not in m.documents:
                continue
            if f.document not in found or (f.kind == "Saved file" and found[f.document][0] != "Saved file"):
                found[f.document] = (f.kind, t)
    out = []
    for doc, (kind, task) in found.items():
        d = m.documents[doc]
        copy = newest_saved_in(m, doc, tasks) if kind == "Saved file" else None
        day, shown = dated_name(copy.name) if copy else ("", d.name)
        out.append(Held(doc, shown, copy.task if copy else task, day or came.get(doc, "")[:10], getattr(d, "sha256", None) or "",
                        getattr(d, "size", None), kind, copy))
    return out


# ---- what a capture brings ----
def inside(path: str | None, root: Path | None) -> bool:
    """Whether a path is inside a folder (the data root), by where it really is."""
    if not path or root is None:
        return False
    try:
        Path(os.path.realpath(path)).relative_to(os.path.realpath(root))
    except ValueError:
        return False
    return True


def incoming(row: FileRow, data_root: Path | None = None) -> Incoming | None:
    """A capture's row as the check sees it, or None for one it doesn't compare: an email's own row (5.93 says when an email
    was captured before), a part left out, a picture, a link, a folder, a path DocRepo couldn't reach when it was added (it's
    only linked, as a link is: release 5.214, decision 925), and a file inside ``data_root``, DocRepo's own (the review of
    2026-11-30, ruling 2). A file on disk is read whole for its SHA-256, unless it's a linked file on the LAN over 50 MB; an
    attachment is hashed from the bytes in hand, else compared by its name and Outlook's size."""
    if row.email is not None or not row.described or not row.found or inside(row.path, data_root):
        return None
    part = row.part
    if part is not None and part.kind == "picture":
        return None
    if part is not None and part.attachment is not None:
        a = part.attachment
        if a.data is not None:
            return Incoming(row.name, bytes_sha256(a.data), len(a.data))
        return Incoming(row.name, size=a.size or None)
    if not row.path or is_link(row.path) or is_folder(row.path):
        return None
    path = Path(row.path)
    linked = not row.save_a_copy
    try:
        size = path.stat().st_size
        if linked and size > LAN_HASH_LIMIT and on_lan(row.path):
            return Incoming(row.name, size=size, original=row.path, linked=linked)
        info = file_info(path)
    except OSError:
        return Incoming(row.name, original=row.path, linked=linked)
    return Incoming(row.name, info.sha256, info.size, row.path, linked)


def _own(m: Model, new: Incoming) -> str | None:
    """The document a linked row's own path already is: linking it again makes nothing new, so it isn't asked about."""
    if not new.linked or not new.original:
        return None
    path = new.original.lower()
    return next((d.id for d in m.documents.values() if d.original and d.original.lower() == path), None)


def match(new: Incoming, held: list[Held], m: Model | None = None) -> Match | None:
    """The best match for a new file among ``held`` (decision 915): the same file first, then the newest likely version;
    None when there's neither. With ``m``, a linked row isn't matched with its own document."""
    own = _own(m, new) if m is not None else None
    pool = [h for h in held if h.document != own]
    plain = plain_name(new.name)
    same, hashed = [], set()
    for h in pool:
        if new.sha256 and h.sha256:
            if h.sha256 == new.sha256 and (h.size is None or new.size is None or h.size == new.size):
                same.append(h)
                hashed.add(h.document)
        elif new.size is not None and h.size == new.size and plain_name(h.name) == plain:
            same.append(h)  # no hash on one side: the same name and size stand for it
    if same:
        best = _newest(same)
        return Match(SAME, best, best.document in hashed)
    key = version_key(new.name)
    versions = [h for h in pool if key is not None and version_key(h.name) == key]
    return Match(VERSION, _newest(versions)) if versions else None


def _newest(found: list[Held]) -> Held:
    return max(found, key=lambda h: (h.day, h.document))


def offers_replace(found: Match, new: Incoming) -> bool:
    """Replace it is offered only for a row being saved (not linked) whose match is a saved file DocRepo holds (decision
    916, as the review of 2026-11-30 ruled)."""
    return found.held.saved is not None and not new.linked


def default_answer(found: Match, data_root: Path | None) -> str:
    """The answer Enter gives (decision 916, changed by the review of 2026-11-30, ruling 4): Use the one there only when
    the match is the same bytes (by SHA-256) and a saved file that's there on disk in ``data_root``; Keep both for every
    other match, likely versions included. Replace it and Use the one there are a click."""
    saved = found.held.saved
    if found.kind == SAME and found.by_hash and saved is not None and data_root is not None:
        if (data_root / "Tasks" / saved.task / "Files" / saved.name).is_file():
            return USE
    return BOTH


# ---- a replaced file's version ----
#: The most lines a document version's difference keeps; the rest are counted.
DIFFERENCE_LINES = 400


def difference(old: str, new: str, limit: int = DIFFERENCE_LINES) -> str:
    """What changed between a document's old text and its new, a line each, as a document version keeps it (the sample's
    D000002): "- " a line taken out, "+ " a line added. Blank lines are left out; past ``limit`` lines, the rest are
    counted."""
    a, b = old.splitlines(), new.splitlines()
    out: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == "equal":
            continue
        out += [f"- {x.strip()}" for x in a[i1:i2] if x.strip()]
        out += [f"+ {x.strip()}" for x in b[j1:j2] if x.strip()]
    if len(out) > limit:
        more = len(out) - limit
        out = [*out[:limit], f"… and {more:,} more line{'s' if more != 1 else ''}"]
    return "\n".join(out)
