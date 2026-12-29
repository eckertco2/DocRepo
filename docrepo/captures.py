"""Capture records in docs.db, and the capture.md file each capture keeps in its folder.

The content text lives only in capture.md, so the browse tool reads it back from
there (``read_content``) to show it, search it and edit it.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from docrepo import items, markup
from docrepo.db import next_id, note_used_id, transaction
from docrepo.links import is_link, keeps_no_text
from docrepo.model import Capture, Model
from docrepo.safe_fs import SafeFS

SOURCES = ("typed", "outlook_email", "file_path")
CAPTURE_TYPES = ("note", "new_task", "update")
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def add_capture(
    conn: sqlite3.Connection, *, saved: str, source: str, types: list[str], title: str, task: str | None = None,
    created_task: str | None = None, summary: str | None = None, summary_type: str | None = None,
    filed_to: str | None = None, filed: str | None = None, edited: str | None = None, capture_id: str | None = None,
    email_layer_0: str | None = None, formatted: bool = False, from_notes: str | None = None, item: str | None = None,
    meeting: str | None = None, page_made: bool = False,
) -> str:
    """Record a capture. ``saved`` is a stored time (``YYYY-MM-DD HH:MM:SS``). Returns its ID. ``formatted`` says its
    content text is markup (mods log round 2, M0045). ``from_notes``, ``item`` and ``meeting``: an item, the notes it
    came from and what it is, or the meeting the notes made (release 5.8)."""
    if source not in SOURCES:
        raise ValueError(f"Unknown capture source {source!r}.")
    unknown = [t for t in types if t not in CAPTURE_TYPES]
    if unknown or not types:
        raise ValueError(f"A capture needs one or more of the types {', '.join(CAPTURE_TYPES)}; got {types}.")
    with transaction(conn):
        if capture_id:
            note_used_id(conn, capture_id)
        else:
            capture_id = next_id(conn, "C")
        conn.execute(
            "INSERT INTO captures (id, saved, source, task, types, created_task, filed_to, filed, title, summary, summary_type, edited,"
            " email_layer_0, formatted, from_notes, item, meeting, page_made) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (capture_id, saved, source, task, ",".join(types), created_task, filed_to, filed, title, summary, summary_type, edited,
             email_layer_0, int(formatted), from_notes, item, meeting, int(page_made)),
        )
    return capture_id


def add_document(
    conn: sqlite3.Connection, *, name: str, description: str | None, original: str | None = None, capture: str | None = None,
    status: str = "Current", checked: str | None = None, document_id: str | None = None,
) -> str:
    """Record a document: a file where it is (``original`` is its path: a linked file, or where a saved file came from) or
    an email attachment (``capture`` holds it)."""
    with transaction(conn):
        if document_id:
            note_used_id(conn, document_id)
        else:
            document_id = next_id(conn, "D")
        conn.execute(
            "INSERT INTO documents (id, name, description, original, capture, status, checked) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (document_id, name, description, original, capture, status, checked),
        )
    return document_id


def link_document(conn: sqlite3.Connection, capture: str, document: str, *, save_a_copy: bool, extract: bool) -> None:
    """Add a document to a capture's list of files, with its choices. ``save_a_copy`` keeps its name and means saved
    (release 5.145, decision 634): the file is a saved file of DocRepo's own, not linked where it is."""
    with transaction(conn):
        pos = conn.execute("SELECT count(*) FROM capture_documents WHERE capture = ?", (capture,)).fetchone()[0]
        conn.execute(
            "INSERT INTO capture_documents (capture, document, pos, save_a_copy, extract) VALUES (?, ?, ?, ?, ?)",
            (capture, document, pos, int(save_a_copy), int(extract)),
        )


def add_email(conn: sqlite3.Connection, capture: str, pos: int, *, file: str | None, subject: str, sender: str, sent: str,
              description: str | None, identifiers: dict[str, object] | None = None, entry_id: str = "", store_id: str = "") -> None:
    """Record one of a capture's emails (round 7's item 93, release 5.74): its place among them, its .msg file, and the
    description typed on its row, or None. ``identifiers`` are Outlook's, as ``conversations.identifier_values`` gives
    them (the knowledge base's stage K8, release 5.101); ``entry_id`` and ``store_id`` are where Outlook keeps it (release
    5.93), so filing the capture later can mark it with its task, as a save does."""
    ids = identifiers or {}
    columns = ("conversation", "conversation_index", "conversation_id", "conversation_topic", "conversation_tracking", "message_id",
               "in_reply_to", "refs")
    with transaction(conn):
        conn.execute(f"INSERT INTO capture_emails (capture, pos, file, subject, sender, sent, description, entry_id, store_id, {', '.join(columns)}) "  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
                     f"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, {', '.join('?' for _ in columns)})",
                     (capture, pos, file, subject or "", sender or "", sent or "", description or None, entry_id or None, store_id or None,
                      *(ids.get(k) for k in columns)))


def email_places(conn: sqlite3.Connection, capture: str) -> list[tuple[str, str]]:
    """Where a capture's emails are in Outlook, by position (release 5.93; in ``capture_emails`` since release 5.101):
    ("", "") for one never found."""
    rows = conn.execute("SELECT entry_id, store_id FROM capture_emails WHERE capture = ? ORDER BY pos", (capture,)).fetchall()
    return [(r["entry_id"] or "", r["store_id"] or "") for r in rows]


def captured_before(conn: sqlite3.Connection, sender: str, subject: str, sent: str, message_id: str = "") -> list[tuple[str, str]]:
    """The live captures already holding this email (release 5.93): (capture ID, when it was saved). From release 5.101 it's
    matched on its Message-ID, exactly, when both emails have one; otherwise on the same sender and subject, sent the same
    minute, as DocRepo keeps a sent time."""
    if not (message_id or (subject and sent)):
        return []
    rows = conn.execute(
        "SELECT DISTINCT c.id, c.saved FROM capture_emails e JOIN captures c ON c.id = e.capture WHERE c.discarded IS NULL AND ("
        "(? <> '' AND e.message_id = ?) OR ((? = '' OR e.message_id IS NULL OR e.message_id = '') AND ? <> '' AND e.subject = ? "
        "AND e.sender = ? AND substr(e.sent, 1, 16) = ?)) ORDER BY c.saved",
        (message_id, message_id, message_id, sent, subject, sender, sent[:16])).fetchall()
    return [(r["id"], r["saved"]) for r in rows]


def add_attachment(conn: sqlite3.Connection, capture: str, name: str) -> None:
    """Note an Outlook email's attachment by its name in the capture's attachments folder. Since release 5.145 a filed
    capture's attachments are saved files in its task's Files folder instead (decision 629); the name stays its own."""
    with transaction(conn):
        pos = conn.execute("SELECT count(*) FROM capture_attachments WHERE capture = ?", (capture,)).fetchone()[0]
        conn.execute("INSERT INTO capture_attachments (capture, pos, name) VALUES (?, ?, ?)", (capture, pos, name))


def add_version(
    conn: sqlite3.Connection, document: str, *, at: str, difference: str, summary: str | None = None, summary_type: str | None = None
) -> int:
    """Record that a linked file changed. It joins the raw text log of the document's tasks."""
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO document_versions (document, at, difference, summary, summary_type) VALUES (?, ?, ?, ?, ?)",
            (document, at, difference, summary, summary_type),
        )
    return int(cur.lastrowid)


def add_saved_copy(
    conn: sqlite3.Connection, *, task: str, name: str, document: str, from_capture: str | None = None,
    replaced: str | None = None, old: bool = False,
) -> int:
    """Record a saved file in a task's Files folder, or a replaced one in its ``_old versions`` folder. The table keeps its
    name, ``saved_copies`` (release 5.145, decision 634)."""
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO saved_copies (task, name, document, from_capture, replaced, old) VALUES (?, ?, ?, ?, ?, ?)",
            (task, name, document, from_capture, replaced, int(old)),
        )
    return int(cur.lastrowid)


def unsave(conn: sqlite3.Connection, capture: str, document: str, *, task: str | None, name: str | None) -> None:
    """A saved file that couldn't be made at Save (release 5.214, the design workspace's
    docs/mods/paths-glossaries-meetings-plan.md, decision 926): the file is linked after all. Its saved file's record, in
    ``task``'s Files folder as ``name``, goes, since no file was made for it, and the capture no longer says it saved it.
    Nothing on disk is touched."""
    with transaction(conn):
        if task and name:
            conn.execute("DELETE FROM saved_copies WHERE task = ? AND name = ? AND document = ? AND old = 0", (task, name, document))
        conn.execute("UPDATE capture_documents SET save_a_copy = 0 WHERE capture = ? AND document = ?", (capture, document))


def capture_folder(data_root: Path, capture_id: str, saved: str) -> Path:
    """A capture's folder, ``Captures\\YYYY\\MM\\<id>``. It never moves."""
    return data_root / "Captures" / saved[:4] / saved[5:7] / capture_id


# ---- saved files (release 5.145, the save or link plan's decisions 629 to 634) ----
def copy_name(day: str, name: str, taken: Iterable[str]) -> str:
    """A saved file's name: "YYYY-MM-DD name", cleaned of characters Windows forbids, at most 100 characters, and unique
    among ``taken``, in any case."""
    lowered = {t.lower() for t in taken}
    stem, dot, ext = _FORBIDDEN.sub("", name).rpartition(".")
    if not dot:
        stem, ext = ext, ""
    ext = f".{ext}" if ext else ""
    base = f"{day} {stem}".rstrip(". ")[: 100 - len(ext)].rstrip(". ")
    candidate, n = base + ext, 2
    while candidate.lower() in lowered:
        candidate = f"{base[: 100 - len(ext) - 4]} ({n}){ext}"
        n += 1
    return candidate


#: Where a replaced saved file is kept, in its task's Files folder (release 5.206, the design workspace's
#: docs/mods/workspace-files-plan.md, decision 917).
OLD_VERSIONS = "_old versions"
#: Where a file Remove from this task takes off its task is kept, in its task's Files folder (release 5.242, the design
#: workspace's docs/mods/group-b-2026-12-03-plan.md, decision 1077): moved there, never deleted.
REMOVED = "_removed"


def free_name(name: str, taken: Iterable[str]) -> str:
    """``name`` when no name in ``taken`` is it in any case, else "stem (2).ext", then (3) and on (release 5.242): a file
    Remove keeps in ``_removed``, or Move renames into another task's folder."""
    lowered = {t.lower() for t in taken}
    if name.lower() not in lowered:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    ext = f".{ext}" if ext else ""
    n = 2
    while f"{stem} ({n}){ext}".lower() in lowered:
        n += 1
    return f"{stem} ({n}){ext}"


def folder_names(folder: Path) -> set[str]:
    """The names in a folder, files and folders alike; empty when it isn't there (release 5.242)."""
    return {p.name for p in folder.iterdir()} if folder.is_dir() else set()


def old_version_name(name: str, day: str, taken: Iterable[str]) -> str:
    """A replaced saved file's name in its task's ``Files\\_old versions`` (release 5.206, decision 917): its own, with
    "(replaced <day>)" before its type, as the sample's D000002 has it ("2026-09-22 Installation procedure (replaced
    2026-10-05).docx"), and unique among ``taken``, in any case."""
    lowered = {t.lower() for t in taken}
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = ext, ""
    ext = f".{ext}" if ext else ""
    base = f"{stem} (replaced {day})"
    candidate, n = base + ext, 2
    while candidate.lower() in lowered:
        candidate = f"{base} ({n}){ext}"
        n += 1
    return candidate


def old_versions_taken(conn: sqlite3.Connection, data_root: Path, task_id: str) -> set[str]:
    """The names a file newly kept in a task's ``_old versions`` mustn't take: its old versions' and every file already
    in the folder."""
    taken = {r["name"] for r in conn.execute("SELECT name FROM saved_copies WHERE task = ? AND old = 1", (task_id,))}
    folder = data_root / "Tasks" / task_id / "Files" / OLD_VERSIONS
    if folder.is_dir():
        taken.update(p.name for p in folder.iterdir())
    return taken


def keep_as_old_version(conn: sqlite3.Connection, copy_id: int, name: str, day: str) -> None:
    """Record a saved file replaced by a newer one (release 5.206, decision 917): it's an old version since ``day``, under
    its name in ``_old versions``. The file itself is moved there by the save, through SafeFS; nothing is deleted."""
    with transaction(conn):
        conn.execute("UPDATE saved_copies SET name = ?, old = 1, replaced = ? WHERE id = ?", (name, day, copy_id))


def files_taken(conn: sqlite3.Connection, data_root: Path | None, task_id: str) -> set[str]:
    """The names a new saved file in a task's Files folder mustn't take: its saved files' and, with ``data_root``, every
    file already in the folder, such as a picture pasted on its notes page, which has no saved file's record."""
    taken = {r["name"] for r in conn.execute("SELECT name FROM saved_copies WHERE task = ?", (task_id,))}
    folder = data_root / "Tasks" / task_id / "Files" if data_root else None
    if folder is not None and folder.is_dir():
        taken.update(p.name for p in folder.iterdir())
    return taken


def held_files(data_root: Path, model: Model, capture: Capture) -> dict[str, Path]:
    """Where a capture saved files in its own folder (decision 631): an unfiled capture's files dropped on Save, in its
    folder's ``Files``, named as saved files are ("2026-11-13 Pump curve.pdf"), so nothing depends on the original staying
    put. Worked out again the way they were named: in the capture's order, each name unique. An email's attachments are
    in its ``attachments`` folder instead, and a link or a folder has no file. A filed capture's saved files go straight
    into its task's Files folder, so these paths are only where they'd be: ask whether one exists."""
    folder = capture_folder(data_root, capture.id, capture.saved) / "Files"
    taken: set[str] = set()
    out: dict[str, Path] = {}
    for cd in capture.documents:
        d = model.documents.get(cd.document)
        if not cd.save_a_copy or d is None or not d.original or keeps_no_text(d.original):
            continue
        name = copy_name(capture.saved[:10], d.name, taken)
        taken.add(name)
        out[d.id] = folder / name
    return out


def file_of(data_root: Path, model: Model, document_id: str, skip: Iterable[tuple[str, str]] = (),
            exists: Callable[[Path], bool] = Path.exists) -> Path | None:
    """Where a document's file is (release 5.145, decision 631): its saved file in a task's Files folder, once it has one,
    as that file is the document from then on; else the one an unfiled capture saved in its own folder; else, for a
    linked file, where it is; else an email attachment in its capture's ``attachments`` folder. ``skip`` leaves out saved
    files by (task, name), such as the ones filing is about to make. A link has no file, so None: DocRepo never hands
    one to File Explorer, which would open it in the browser. ``exists`` answers for a file an unfiled capture may hold."""
    d = model.documents[document_id]
    if is_link(d.original):
        return None
    passed = set(skip)
    for f in model.saved_of(document_id):
        if (f.task, f.name) not in passed:
            return data_root / "Tasks" / f.task / "Files" / f.name
    if d.original and not keeps_no_text(d.original):
        for c in model.saving_captures(document_id):
            held = held_files(data_root, model, c).get(document_id)
            if held is not None and exists(held):
                return held
    if d.original:
        return Path(d.original)
    if d.capture and d.capture in model.captures:
        c = model.captures[d.capture]
        return capture_folder(data_root, c.id, c.saved) / "attachments" / d.name
    return None


def write_capture_md(fs: SafeFS, data_root: Path, model: Model, capture_id: str, content: str,
                     marked_from: Mapping[str, str] | None = None) -> Path:
    """Write a capture's capture.md in its folder. ``marked_from`` (release 5.256): each marked-up copy among its documents,
    and the first picture it was made from; when it isn't given, a capture.md that has it keeps it, so filing or a fix
    doesn't lose it."""
    c = model.captures[capture_id]
    path = capture_folder(data_root, c.id, c.saved) / "capture.md"
    if marked_from is None:
        marked_from = _marks(_front_value(path, "marked_from"))
    return fs.write_text(path, capture_md(model, capture_id, content, marked_from))


def _marks(value: object) -> dict[str, str]:
    """A capture.md's ``marked_from``, read: each copy's document and its first picture's, both IDs; anything else left
    out."""
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, str) and k and v and k != v}


def _front_value(path: Path, key: str) -> object | None:
    """One value of a capture.md's front matter, as its JSON; None when the file, the key or its value can't be read."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        return None
    for line in lines[1:]:
        if line == "---":
            break
        name, sep, value = line.partition(": ")
        if sep and name == key:
            try:
                return json.loads(value)
            except ValueError:
                return None
    return None


def marked_from(data_root: Path, model: Model, document_id: str) -> str | None:
    """The picture a marked-up copy was made from (release 5.256, decision 1111): the copy's entry in ``marked_from`` in
    the front matter of a capture holding it (made on a notes page, or saved from the capture window), when it names a
    document DocRepo knows. None for any other picture."""
    for c in model.captures.values():
        if document_id in c.document_ids:
            first = _marks(_front_value(capture_md_path(data_root, c), "marked_from")).get(document_id)
            if first and first in model.documents:
                return first
    return None


def _iso_t(stored: str) -> str:
    """A stored time as capture.md writes it: ``2026-10-08T08:40:00``."""
    return stored.replace(" ", "T")


def capture_md(model: Model, capture_id: str, content: str, marked_from: Mapping[str, str] | None = None) -> str:
    """The text of a capture's capture.md: front matter (JSON values, also valid YAML), the content text, then any summary.
    ``marked_from`` (release 5.256): after its documents, each marked-up copy among them and the first picture it was made
    from, by their IDs."""
    c = model.captures[capture_id]
    front: dict[str, object] = {
        "id": c.id,
        "saved": _iso_t(c.saved),
        "source": c.source,
        "task": c.task or c.filed_to or None,
        "capture_types": list(c.types),
    }
    if c.filed:
        front["filed"] = _iso_t(c.filed)
    if c.edited:
        front["edited"] = _iso_t(c.edited)
    if c.created_task:
        front["created_task"] = c.created_task
    changes = [e for e in model.status if e.via == c.id]
    if changes:
        front["changes"] = [{"field": e.field, "from": e.from_value or "None", "to": e.to_value or "None"} for e in changes]
    agenda = [a for a in model.agenda if a.added_by == c.id]
    if agenda:
        front["agenda"] = [{"subject": a.subject, "target": a.target} for a in agenda]
    front["documents"] = [
        {"id": d.document, "name": model.documents[d.document].name, "original": model.documents[d.document].original,
         "description": model.documents[d.document].description, "save_a_copy": d.save_a_copy, "extract": d.extract}
        for d in c.documents
    ]
    if marked_from:
        front["marked_from"] = dict(marked_from)
    if c.emails:  # each email, with the description typed on its row (round 7's item 93, release 5.74)
        front["emails"] = [{"file": e.file, "subject": e.subject, "sender": e.sender, "sent": e.sent, "description": e.description,
                            # and its conversation's key and Message-ID, when Outlook gave them (stage K8, release 5.101)
                            **({"conversation": e.conversation} if e.conversation else {}),
                            **({"message_id": e.message_id} if e.message_id else {})}
                           for e in c.emails]
    if c.email_layer_0:  # what email layer 0 kept and left out (mods log round 1, M0024), for later layers
        front["email_layer_0"] = c.email_layer_0
    if c.formatted:  # the content text below is markup (mods log round 2, M0045), not plain text
        front["content_format"] = "markdown"
    # Items and meeting notes (release 5.8): the meeting the notes made, the items they made, an item's notes and kind.
    if c.meeting:
        front["meeting"] = c.meeting
    made = [x.id for x in model.captures.values() if x.from_notes == c.id]
    if made:
        front["items"] = made
    if c.from_notes:
        front["from_notes"] = c.from_notes
    if c.item:
        front["item"] = c.item
    front["summary_type"] = c.summary_type
    lines = ["---", *[f"{k}: {json.dumps(v, ensure_ascii=False, separators=(',', ':'))}" for k, v in front.items()], "---", "", content]
    if c.summary:
        lines += ["", "## Summary", "", c.summary]
    return "\n".join(lines) + "\n"


def capture_md_path(data_root: Path, c: Capture) -> Path:
    return capture_folder(data_root, c.id, c.saved) / "capture.md"


def split_capture_md(text: str, summary: str | None) -> str:
    """The content text in a capture.md's text: what's between the front matter and the Summary section."""
    text = text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        text = text[end + 5:] if end >= 0 else text
    text = text.removeprefix("\n")
    tail = f"\n\n## Summary\n\n{summary}\n" if summary else ""
    if tail and text.endswith(tail):
        text = text[: -len(tail)]
    return text.removesuffix("\n")


def read_content(data_root: Path, c: Capture) -> str | None:
    """A capture's content text, read from its capture.md, as it's kept: markup when the capture is formatted (``plain``
    gives its words). None if the file can't be read."""
    try:
        return split_capture_md(capture_md_path(data_root, c).read_text(encoding="utf-8"), c.summary)
    except (OSError, UnicodeDecodeError):
        return None


def plain(c: Capture, content: str | None) -> str | None:
    """A capture's content text in words: a formatted capture's markup without its marks (mods log round 2, M0045), and
    each @ and # as its name, without the ID capture.md keeps (release 5.8)."""
    if content is None:
        return None
    return items.unstore(markup.to_plain(content) if c.formatted else content)
