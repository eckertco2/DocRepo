"""Opening the file a link in the notes names (release 5.324, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decision 1599), on the owner's Ctrl+click and never by itself.

It opens as the file's own row would: a link in the browser (``opener.start_link``, which checks it), a folder in File
Explorer, and a file in its own program through ``opener.start``'s allow-list, off the window's thread, as it may be on a
slow drive. An email's attachment kept in its capture's folder, and any other kind of file, is shown in File Explorer
instead, saying why. A link's target is only ever a document's ID, so nothing in a note's words chooses what's opened.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject

from docrepo import captures, file_notes, markup, opener
from docrepo.links import is_folder, is_link
from docrepo.model import Model
from docrepo.overview import file_type
from docrepo.ui import text_links

#: Starts a file, replaceable so tests open nothing (None: ``opener``'s own).
STARTER: Callable[[str], None] | None = None
GONE = "The file this linked to isn't in DocRepo any more."


def _place(data_root: Path, m: Model, document_id: str) -> tuple[Path | None, bool]:
    """Where a document's file is, and whether it's an email's attachment still in its capture's folder."""
    d = m.documents[document_id]
    path = captures.file_of(data_root, m, document_id)
    held = not d.original and not m.saved_of(document_id) and file_type(d.name, None) != "picture"
    return path, held


def open_document(target: str, m: Model, data_root: Path, say: Callable[[str, bool], None], parent: QObject,
                  link_starter: Callable[[str], None] | None = None, reveal: Callable[[Path], bool] = opener.show_in_explorer,
                  used: Callable[[str, str], None] | None = None) -> None:
    """Open the document a link's ``target`` names. ``say`` gets what happened and whether it's a problem; ``used`` the
    document and how, once it opened."""
    doc = markup.document_of(target)
    facts = file_notes.facts(m, doc) if doc else None
    if facts is None or not facts.live:
        say(GONE if facts is None else f"{facts.name} was discarded, so its link is only words now.", True)
        return
    d = m.documents[doc]
    if is_link(d.original):
        problem = opener.start_link(d.original, link_starter)
        say(problem or f"Opened {facts.name} in your browser.", bool(problem))
        if not problem and used is not None:
            used(doc, "open")
        return
    if is_folder(d.original):
        open_place(Path(d.original), facts.name, say, parent, reveal, folder=True)
        if used is not None:
            used(doc, "show")
        return
    path, held = _place(data_root, m, doc)
    if path is None:
        say(f"{facts.name} isn't there any more.", True)
        return
    why = "An email attachment kept in its capture's folder is shown in File Explorer, not opened from DocRepo." if held else ""
    open_place(path, facts.name, say, parent, reveal, why=why)
    if used is not None:
        used(doc, "show" if why or not opener.openable(str(path)) else "open")


def open_place(path: Path, name: str, say: Callable[[str, bool], None], parent: QObject,
               reveal: Callable[[Path], bool] = opener.show_in_explorer, folder: bool = False, why: str = "") -> None:
    """Open a file by its place, or show it in File Explorer: a folder, a file DocRepo doesn't open, or one with a ``why``."""
    if not folder and not why and not opener.openable(str(path)):
        why = f"DocRepo opens documents only, and {name} isn't one, so it's shown in File Explorer."
    answer = text_links._Answer(parent)
    answer.said.connect(say)
    answer.said.connect(answer.deleteLater)

    def work() -> None:
        if folder or why:
            shown = reveal(path) is not False
            answer.said.emit((why or f"Opened {name} in File Explorer.") if shown else f"{name} isn't there now.", not shown)
        else:
            problem = opener.start(str(path), STARTER)
            answer.said.emit(problem or f"Opened {name}.", bool(problem))

    text_links.run_off_thread(work)
