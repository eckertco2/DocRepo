"""Notes linked to files in the capture window and its pinned window (release 5.324; the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1598, 1599 and 1602): ``ui.file_links`` given what this window has.

The list starts with the files this capture holds. One picked before it's saved has no document yet, so its row gets a key
(``save.FileRow.link_key``) and the link names that (``capfile:``): Save makes it the document's, and a draft keeps both.
"""
from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

from docrepo import file_notes, items, markup
from docrepo.duplicates import REPLACE, USE
from docrepo.ui import file_open
from docrepo.ui.file_links import FileLinker, FileMarks

if TYPE_CHECKING:
    from docrepo.save import FileRow
    from docrepo.ui.capture_window import CaptureWindow, ContentEdit, FileEntry

#: A row not picked yet, in the list: its number there (``CaptureWindow.link_rows`` keeps which row that is, however the
#: files change while the list is open). It gets a key when it's picked.
_ROW = "row:"


def _document(e: FileEntry) -> str:
    return e.row.match if e.row.answer in (USE, REPLACE) and e.row.match else e.doc or ""


def _kept(c: CaptureWindow) -> list[FileEntry]:
    """The window's files Save keeps a document for: not an email itself, nor a part of one that's unticked."""
    c._file_rows()  # what's typed as each one's description, into its row
    return [e for e in c.files if e.row.described]


def held(c: CaptureWindow) -> list[file_notes.Held]:
    entries = _kept(c)
    c.link_rows = [e.row for e in entries]
    return [file_notes.Held(e.row.link_key or f"{_ROW}{n}", e.row.name, e.row.description, _document(e)) for n, e in enumerate(entries)]


def _tasks(c: CaptureWindow) -> list[str]:
    """The capture's task, or the meeting's, else those of the # section the caret is in."""
    task = c.task or c.heading_task()
    return [task] if task else (c._cursor_section() or "").split()


def _take(c: CaptureWindow, target: str) -> str:
    """A pick's target: a file held here gets its key now, one it keeps from then on."""
    key = target.removeprefix("capfile:")
    if not key.startswith(_ROW):
        return target
    n = int(key.removeprefix(_ROW))
    row = c.link_rows[n] if n < len(c.link_rows) else None
    if row is None or not any(e.row is row for e in _kept(c)):  # taken off, or unticked, while the list was open
        return ""
    row.link_key = row.link_key or secrets.token_hex(4)
    return markup.held_link(row.link_key)


def clean(c: CaptureWindow, words: str) -> str:
    """A link's words without what the capture would read as a person, a task or an instruction: a file's name and its
    description may be someone else's words, and only what the owner types is an operator."""
    names = c.names()
    for _ in range(20):
        found = items.scan(words, names)
        if not found:
            break
        at = found[0].start
        words = words[:at] + words[at:].lstrip("@#*")
    return " ".join(words.split())


def _row_of(c: CaptureWindow, target: str) -> FileRow | None:
    key = target.removeprefix("capfile:")
    return next((e.row for e in c.files if key and e.row.link_key == key), None)


def facts(c: CaptureWindow, target: str) -> file_notes.FileFacts | None:
    doc = markup.document_of(target)
    if doc:
        return file_notes.facts(c.ctx.model(), doc)
    row = _row_of(c, target)
    return file_notes.FileFacts(row.name, row.name, row.described) if row is not None else None


def open_file(c: CaptureWindow, target: str) -> None:
    """Ctrl+click on a link to a file: a document as its page opens it. A file held here isn't one DocRepo has yet, so it
    isn't opened: Save makes it one."""
    def say(text: str, error: bool) -> None:
        if error:
            c._say_paste(text)

    if markup.document_of(target):
        file_open.open_document(target, c.ctx.model(), c.ctx.data_root, say, c)
        return
    row = _row_of(c, target)
    if row is None:
        say("The file this linked to isn't in this capture any more.", True)
    else:
        say(f"{row.name} opens once the capture is saved.", True)


def follow(c: CaptureWindow, box: ContentEdit, make_popup=None) -> None:
    """Give the window's text, or the pinned window's, its list of files, its links' facts and its marks."""
    box.file_facts = lambda target: facts(c, target)
    box.open_file = lambda target: open_file(c, target)
    box.file_marks = FileMarks(box, 0)
    box.file_links = FileLinker(box, lambda typed: [] if c.from_capture else file_notes.choices(c.ctx.model(), _tasks(c), typed, held(c)),
                                lambda target: _take(c, target), lambda words: clean(c, words), make_popup)
