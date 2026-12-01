"""The only module that writes, copies or moves files, or creates folders.

Every path is first resolved to its real location, following ``..``, symlinks and
junctions. A write is refused unless that location lies inside one of the allowed
roots: the data root, the backup folder and DocRepo's own folder in
``%LOCALAPPDATA%``. Paths that Windows treats specially (device paths, alternate
data streams, reserved names such as NUL) are refused before they're resolved.

There is deliberately no delete function. Every refusal is logged.

Windows refuses to replace a file while anything has it open, even for an instant, so a replace waits a moment and tries
again before it gives up (``_replace``, release 5.40.1).

Copying and moving never overwrite (``write_text`` replaces DocRepo's own text
files). The one exception is inside the "replace roots" a SafeFS is given: only
the backup folder, where a backup brings its copies up to date
(``replace_file`` and ``replace``).
"""
from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import NoReturn

log = logging.getLogger(__name__)

#: How long a replace keeps trying, in seconds, and its first wait. A refusal from something that only looks at the file clears in
#: milliseconds: Qt's file watcher, on the wheels' config, was gone within 70 ms in 1500 saves. Antivirus and the search indexer
#: can take longer, and a file that truly can't be replaced costs only this wait before it says so.
REPLACE_PATIENCE, REPLACE_FIRST_WAIT = 1.0, 0.005

#: The only kinds of file ``write_text`` produces. .jsonc is the wheels' config (JSON with comments); .csv their usage log.
#: ``.code-workspace`` (release 5.107) is JSON too: the VS Code workspace file of a consultant.
TEXT_SUFFIXES = frozenset({".md", ".json", ".jsonc", ".txt", ".log", ".csv", ".code-workspace"})

_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_FORBIDDEN_CHARS = re.compile(r'[<>"|?*\x00-\x1f]')

PathLike = str | os.PathLike[str]


class WriteRefused(PermissionError):
    """A write would land outside DocRepo's folders, or would break one of its file rules."""


def path_problem(raw: str) -> str | None:
    """Return why ``raw`` can't be used as a write target, or None if its shape is fine.

    This checks only the text of the path. Whether it lands inside an allowed
    root is checked after resolving it.
    """
    if raw.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
        return "device and namespace paths aren't allowed"
    drive, rest = os.path.splitdrive(raw)
    if not drive or not rest.startswith(("\\", "/")):
        return "it isn't a full path"
    if ":" in rest:
        return "alternate data streams aren't allowed"
    for part in re.split(r"[\\/]+", rest):
        if part in ("", ".", ".."):
            continue
        if part != part.rstrip(". "):
            return f"the name {part!r} ends with a dot or a space"
        if _FORBIDDEN_CHARS.search(part):
            return f"the name {part!r} contains a character Windows doesn't allow"
        if part.split(".")[0].strip().upper() in _RESERVED_NAMES:
            return f"{part!r} is a name Windows reserves for devices"
    return None


def _is_within(path: Path, root: Path) -> bool:
    """True if ``path`` is ``root`` or lies inside it. Both must already be resolved."""
    p = os.path.normcase(str(path))
    r = os.path.normcase(str(root)).rstrip("\\/")
    return p == r or p.startswith(r + os.sep)


def _patiently(step: Callable[[PathLike, PathLike], None], source: PathLike, target: PathLike) -> None:
    """``step`` (``os.replace`` or ``os.rename``), waiting out "access denied" for a moment. Windows gives that while anything
    has either file open, which happens to a file just written or being watched (an indexer, antivirus, Explorer's
    preview). It's how pip replaces files too, for the same reason."""
    deadline = time.monotonic() + REPLACE_PATIENCE
    wait = REPLACE_FIRST_WAIT
    while True:
        try:
            step(source, target)
            return
        except PermissionError:
            if time.monotonic() + wait > deadline:
                raise
        time.sleep(wait)
        wait = min(wait * 2, 0.1)


def _replace(source: PathLike, target: PathLike) -> None:
    """``os.replace``, waiting out "access denied" for a moment (``_patiently``)."""
    _patiently(os.replace, source, target)


class SafeFS:
    """Writes files, but only inside the allowed roots."""

    def __init__(self, roots: Iterable[PathLike], replace_roots: Iterable[PathLike] = ()) -> None:
        self._roots: list[Path] = []
        for root in roots:
            raw = os.fspath(root)
            problem = path_problem(raw)
            if problem:
                raise ValueError(f"Can't use {raw} as an allowed folder: {problem}.")
            self._roots.append(Path(os.path.abspath(raw)))
        if not self._roots:
            raise ValueError("SafeFS needs at least one allowed folder.")
        self._replace_roots = [Path(os.path.abspath(os.fspath(r))) for r in replace_roots]
        for r in self._replace_roots:
            if not any(_is_within(Path(os.path.realpath(r)), Path(os.path.realpath(a))) for a in self._roots):
                raise ValueError(f"{r} can't be a replace root: it isn't inside an allowed folder.")

    @property
    def roots(self) -> tuple[Path, ...]:
        """The allowed roots, as given (not resolved)."""
        return tuple(self._roots)

    def checked_path(self, path: PathLike) -> Path:
        """Return the real, absolute location of ``path``, or raise WriteRefused.

        Use this before handing a path to code that writes on its own, such as
        SQLite, the logging module or Outlook's SaveAs.
        """
        raw = os.fspath(path)
        problem = path_problem(raw)
        if problem:
            self._refuse(raw, problem)
        real = Path(os.path.realpath(raw))
        roots = [Path(os.path.realpath(r)) for r in self._roots]
        if not any(_is_within(real, root) for root in roots):
            self._refuse(raw, "it's outside DocRepo's folders")
        return real

    def makedirs(self, path: PathLike) -> Path:
        """Create a folder, and any missing parents, inside the allowed roots."""
        target = self.checked_path(path)
        target.mkdir(parents=True, exist_ok=True)
        return target

    def write_text(self, path: PathLike, text: str) -> Path:
        """Write a Markdown, JSON, text or log file atomically, as UTF-8.

        The text goes to a temporary file in the same folder first, which then
        replaces the target in one step, so a crash never leaves half a file.
        """
        target = self.checked_path(path)
        if target.suffix.lower() not in TEXT_SUFFIXES:
            self._refuse(os.fspath(path), f"DocRepo doesn't write {target.suffix or 'extensionless'} files")
        self.makedirs(target.parent)
        fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            _replace(tmp, target)
        except BaseException:
            # Removes only the temporary file this call just created.
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return target

    def append_text(self, path: PathLike, text: str) -> Path:
        """Add a line to one of DocRepo's own text files, such as a log, making it if it's new (release 5.41)."""
        target = self.checked_path(path)
        if target.suffix.lower() not in TEXT_SUFFIXES:
            self._refuse(os.fspath(path), f"DocRepo doesn't write {target.suffix or 'extensionless'} files")
        self.makedirs(target.parent)
        with open(target, "a", encoding="utf-8", newline="") as f:
            f.write(text)
        return target

    def write_picture(self, path: PathLike, data: bytes) -> Path:
        """Write a picture the owner pasted, as a PNG file (release 5.27, the notes page plan's decision 127): the one
        kind of file DocRepo makes that isn't text, its database or a copy. Never overwrites, and atomically, as
        ``write_text`` does."""
        target = self.checked_path(path)
        if target.suffix.lower() != ".png":
            self._refuse(os.fspath(path), "DocRepo writes pictures only as PNG files")
        return self._write_new(target, data)

    def write_copy(self, path: PathLike, data: bytes) -> Path:
        """Write a file the owner dragged in from a program that holds it, exactly as that program handed it over
        (release 5.33, the knowledge base's decision 22): an Outlook email as its .msg file, the email's attachments, or a
        file inside a zip folder. It's a saved file of DocRepo's own (release 5.145). Never overwrites, and atomically, as ``write_text``
        does."""
        return self._write_new(self.checked_path(path), data)

    def _write_new(self, target: Path, data: bytes) -> Path:
        """Write bytes to a new file at an already checked path, through a temporary file; refuses one that exists."""
        if target.exists():
            raise FileExistsError(f"{target} already exists.")
        self.makedirs(target.parent)
        fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            if target.exists():
                raise FileExistsError(f"{target} already exists.")
            _replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return target

    def copy_file(self, src: PathLike, dst: PathLike) -> Path:
        """Copy a file the owner asked to keep. The source is only read.

        Never overwrites: replacing a filed copy means moving the old one to
        ``_old versions`` first.
        """
        target = self.checked_path(dst)
        if target.exists():
            raise FileExistsError(f"{target} already exists.")
        self.makedirs(target.parent)
        shutil.copy2(os.fspath(src), target)
        return target

    def _replaceable(self, path: PathLike) -> Path:
        target = self.checked_path(path)
        if not any(_is_within(target, Path(os.path.realpath(r))) for r in self._replace_roots):
            self._refuse(os.fspath(path), "DocRepo replaces files only in the backup folder")
        return target

    def replace_file(self, src: PathLike, dst: PathLike) -> Path:
        """Copy ``src`` over ``dst``, or to it if it's new. Only inside a replace root (the backup folder).

        The copy goes to a temporary file next to ``dst`` first, which then replaces it in one step.
        """
        target = self._replaceable(dst)
        self.makedirs(target.parent)
        fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        os.close(fd)
        try:
            shutil.copy2(os.fspath(src), tmp)
            _replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)  # only the temporary file this call just created
            raise
        return target

    def replace(self, src: PathLike, dst: PathLike) -> Path:
        """Move ``src`` over ``dst`` in one step. Both must be inside a replace root (the backup folder)."""
        source, target = self._replaceable(src), self._replaceable(dst)
        _replace(source, target)
        return target

    def move(self, src: PathLike, dst: PathLike) -> Path:
        """Move a file or folder from one place inside the allowed roots to another."""
        source = self.checked_path(src)
        target = self.checked_path(dst)
        if target.exists():
            raise FileExistsError(f"{target} already exists.")
        self.makedirs(target.parent)
        shutil.move(source, target)
        return target

    def rename(self, src: PathLike, dst: PathLike) -> Path:
        """Rename a file to another place inside the allowed roots, on the same volume, in one step (release 5.206: an old
        version into its folder's ``_old versions``). Unlike ``move`` it never falls back to copying, so a file another
        program holds is refused where it is, with no copy left behind; and a target that exists is refused (Windows'
        rename never replaces one, and it's checked first everywhere). "Access denied" is waited out for a moment, as
        ``_replace`` does. The target's folder is made only once the checks have passed, and taken away again, if this call
        made it and the rename then fails, so a refused rename leaves nothing behind (the second review of 2026-11-30)."""
        source = self.checked_path(src)
        target = self.checked_path(dst)
        if target.exists():
            raise FileExistsError(f"{target} already exists.")
        if not os.path.lexists(source):
            raise FileNotFoundError(f"{source} isn't there.")
        made = not target.parent.exists()
        self.makedirs(target.parent)
        try:
            _patiently(os.rename, source, target)
        except BaseException:
            if made:
                with contextlib.suppress(OSError):
                    os.rmdir(target.parent)  # only the empty folder this call just made
            raise
        return target

    def _refuse(self, path: str, reason: str) -> NoReturn:
        log.warning("Write refused (%s): %s", reason, path)
        raise WriteRefused(f"Refused to write {path}: {reason}.")
