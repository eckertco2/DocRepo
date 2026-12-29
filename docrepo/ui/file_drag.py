"""Dragging a file out of DocRepo (release 5.243, the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decision
1081): a file's link on a page (a task's Files), a file's row in a work window's Files and At hand (its Resources until
release 5.275), and a file's row in Find files and file search,
drag out into another program (an email, a folder, a Teams chat, a browser) as a copy.

- **A copy only.** A drag offers only the copy action (``ACTIONS``), so File Explorer copies even on the same drive, and
  Shift can't make it a move. What the target says it did is never read, and DocRepo deletes nothing.
- **What it carries:** a file, its path as a local URL (the saved file once there is one), so the target gets the file
  itself; a folder, itself, which File Explorer copies whole; a link, its address as a URL and as text, so a browser opens
  it and an email gets the address.
- **What doesn't drag:** a file in the data root that isn't there (one look when the drag starts, never before); a row Find
  files already marks missing; an email, a task, a note or a heading. A linked file elsewhere isn't looked for: the target
  says if it isn't there. A link with a name or password in it doesn't drag, as it doesn't open (``opener.start_link``).
- **DocRepo's mark** (``FROM``): a drag carries the key of the window it came from, in a format only DocRepo reads, so that
  window doesn't take it back (Find files from its own list, a work window's drop box from its own Files and At hand). DocRepo's other
  targets take it as they take a file from File Explorer.
- **As File Explorer drags it** (release 5.321, decision 1582): on Windows a file or a folder goes with the shell's own
  data object (``shell_drag``), so Outlook, Teams and the rest take the file and not its path as text. A link still drags
  as its address, and a path the shell can't make an object for drags through Qt, as before.

Nothing here writes or opens anything: a drag hands a path or an address to the program it's dropped on, which copies it.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from PySide6.QtCore import QByteArray, QDir, QMimeData, Qt, QUrl
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QWidget

from docrepo.links import is_folder, is_link
from docrepo.ui import shell_drag

if TYPE_CHECKING:
    from docrepo.model import Model
    from docrepo.overview import Record

#: The one action a drag offers (decision 1081): a copy, never a move.
ACTIONS = Qt.DropAction.CopyAction
#: DocRepo's mark on its drags: the key of the window a drag came from ("findfiles:T000008", "workspace:T000008").
FROM = "application/x-docrepo-from"

#: A drag's own note that it's a folder's, so a network one needn't be looked at to know. Not one of its formats.
FOLDER = "folder"


def _exec(drag: QDrag) -> None:
    drag.exec(ACTIONS, ACTIONS)  # its answer (what the target did) is never read


#: Runs Qt's drag, its own loop until it's dropped. Tests replace it.
run: Callable[[QDrag], None] = _exec


def start(source: QWidget, mime: QMimeData) -> None:
    """Drag ``mime`` out of ``source``, offering the copy action only: files and folders through the shell, as File
    Explorer does (decision 1582), and everything else, or a file the shell can't, through Qt."""
    paths = local_paths(mime)
    marks = {FROM: bytes(mime.data(FROM))} if mime.hasFormat(FROM) else None
    if paths and shell_drag.drag(source, paths, marks, folder=bool(mime.property(FOLDER))):
        return
    drag = QDrag(source)
    drag.setMimeData(mime)
    run(drag)


def local_paths(mime: QMimeData) -> list[str]:
    """The files and folders a drag carries, as Windows writes their paths; none when any of it is a web address."""
    urls = mime.urls()
    return [QDir.toNativeSeparators(u.toLocalFile()) for u in urls] if urls and all(u.isLocalFile() for u in urls) else []


# ---- what a drag carries ----
def file_mime(path: str) -> QMimeData:
    """A file or a folder, as File Explorer drags one: its path as a local URL, no text."""
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    return mime


def link_mime(address: str) -> QMimeData:
    """A web link: its address as a URL and as text."""
    mime = QMimeData()
    mime.setUrls([QUrl(address)])
    mime.setText(address)
    return mime


def web_address(address: str | None) -> str | None:
    """A web link that may drag: an http or https address with a host and no name or password in it, else None."""
    a = (address or "").strip()
    if not is_link(a):
        return None
    try:
        parts = urlsplit(a)
        host = parts.hostname
    except ValueError:
        return None
    return a if host and not (parts.username or parts.password) else None


def _folder(path: str) -> str:
    """A folder's path without its trailing backslash, but a drive's root keeps it ("C:\\")."""
    p = path.rstrip("\\/")
    return p + "\\" if not p or p.endswith(":") else p


def _in(root: Path, path: Path) -> bool:
    try:
        return path.is_relative_to(root)
    except (TypeError, ValueError):
        return False


def _there(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _local(data_root: Path, path: str | Path | None, folder: bool = False) -> QMimeData | None:
    """A file's or a folder's drag, or None when there's no path, or it's in the data root and isn't there (one look,
    now). A path elsewhere isn't looked for: the target says if it isn't there."""
    if not path:
        return None
    text = _folder(str(path)) if folder else str(path)
    if _in(data_root, Path(text)) and not _there(Path(text)):
        return None
    mime = file_mime(text)
    mime.setProperty(FOLDER, folder)
    return mime


def mark(mime: QMimeData, key: str) -> QMimeData:
    """Put DocRepo's mark on a drag: the key of the window it came from."""
    if key:
        mime.setData(FROM, QByteArray(key.encode("utf-8")))
    return mime


def came_from(mime: QMimeData | None) -> str:
    """The key of the DocRepo window a drag came from, or "" for any other drag. The shell's object hands its bytes back
    with a zero after them (release 5.321)."""
    if mime is None or not mime.hasFormat(FROM):
        return ""
    return bytes(mime.data(FROM)).rstrip(b"\0").decode("utf-8", errors="replace")


def href_mime(m: Model, data_root: Path, href: str, key: str = "") -> QMimeData | None:
    """What a page's link carries when it's dragged out, or None when it doesn't drag (decision 1081):

    - ``show:copy:<id>``: the saved file or old version, in its task's ``Files`` (or ``_old versions``);
    - ``show:doc:<D>``, ``doc:<D>``: where the document's file is (``edits.source_of``: its saved file, an unfiled
      capture's, the original, an email attachment); a link has none;
    - ``opendoc:<D>``: a link's address, a folder itself, else as ``show:doc:``;
    - ``openurl:<address>``: a web link's address;
    - anything else (a task, a person, a capture, a command): None.

    With ``key``, DocRepo's mark."""
    mime = _href_mime(m, data_root, href)
    return mark(mime, key) if mime is not None else None


def _href_mime(m: Model, data_root: Path, href: str) -> QMimeData | None:
    kind, _, rest = (href or "").partition(":")
    if kind == "show":
        what, _, ident = rest.partition(":")
        if what == "copy":
            from docrepo.captures import OLD_VERSIONS

            f = next((x for x in m.copies if str(x.id) == ident), None)
            if f is None:
                return None
            return _local(data_root, data_root / "Tasks" / f.task / "Files" / (OLD_VERSIONS if f.old else "") / f.name)
        return _doc(m, data_root, ident) if what == "doc" else None
    if kind == "doc":
        return _doc(m, data_root, rest)
    if kind == "opendoc":
        d = m.documents.get(rest)
        if d is None:
            return None
        if is_link(d.original):
            address = web_address(d.original)
            return link_mime(address) if address else None
        if is_folder(d.original):
            return _local(data_root, d.original, folder=True)
        return _doc(m, data_root, rest)
    if kind == "openurl":
        address = web_address(unquote(rest))
        return link_mime(address) if address else None
    return None


def _doc(m: Model, data_root: Path, document_id: str) -> QMimeData | None:
    if document_id not in m.documents:
        return None
    from docrepo import edits  # here, so page_view.py can import this module without the edits' imports

    source = edits.source_of(data_root, m, document_id)
    return _local(data_root, source, folder=is_folder(m.documents[document_id].original)) if source else None


def record_mime(r: Record, data_root: Path, missing: bool = False, key: str = "") -> QMimeData | None:
    """What a Find files or file search row carries when it's dragged out, or None: a file's only (an email, a note or a
    subtask doesn't drag); a link as its address; else its saved file (``copy``) or its path, a file or a folder. None for
    a row marked ``missing``, or a path in the data root that isn't there. With ``key``, DocRepo's mark."""
    if r.kind != "file" or missing:
        return None
    if r.type == "link":
        address = web_address(r.path)
        mime = link_mime(address) if address else None
    else:
        path = r.copy or r.path
        mime = _local(data_root, path, folder=is_folder(path))
    return mark(mime, key) if mime is not None else None
