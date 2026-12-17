"""Find files' Files tab (release 5.279, the design workspace's ``docs/mods/file-navigation-plan.md``, release E, decision
1360): the work window's Files table (``work_files.FilesPage``) in place of the list on Find files' Files tab, for its task.

- ``FindOwner`` is what the table reads of its owner (``work_files.FilesOwner``), given for Find files' task: pins and uses
  are kept on that task; drawing again is Find files' ``refresh(keep=True)``; a file's Move and Remove reach the task and
  every task under it (``overview.family``); and a drag out is marked as Find files' own, so its drop zones don't take it
  back. A file of Find files' records is opened and shown as Find files' list did (``start_file``, ``reveal_file``): its
  starter, a word after two seconds on a slow drive, and a file not at its path marked missing, which the preview,
  ``is:missing`` and the drag then follow (``is_missing``). Its ``host`` says things in Find files' footer, runs menus as
  the browse window does, and makes a file's changes with their Undo in the footer, as Find files' list did.
- ``make_page`` makes the table for a Find files window: its own filter box hidden (Find files' search box drives it), no
  margins of its own, and its first row chosen outright when none was, so the preview follows it.
- ``TableRows`` is the table's rows for the outline's branch, kept while the model and the branch are the same: the work
  window's rows gathered for the branch's top (``file_list.rows``: its own first, then what's under it, then the tasks
  above it), kept to the branch, pinned and folded again for Find files' task by ``branch``.

The rest (what the search finds, the filters, the preview, the keys) is Find files' own, in ``task_view``.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from docrepo import file_list, overview, pins
from docrepo.file_list import FileRow
from docrepo.overview import Record
from docrepo.ui import work_files


class FindHost:
    """The table's ``host`` in Find files: its footer, the browse window's menus, and a file's changes with Undo."""

    def __init__(self, view) -> None:
        self.view = view

    def say(self, text: str, error: bool = False) -> None:
        self.view.say(text, error)

    def run_menu(self, menu, at) -> object:
        return self.view.browse.run_menu(menu, at)

    def do(self, change) -> None:
        self.view.browse._do(change)

    def say_undo(self, text: str, undo) -> None:
        self.view._tell_file(text, undo)

    def top(self):
        return self.view


class FindOwner:
    """``work_files.FilesOwner`` for one Find files window (``view``, a ``task_view.TaskView``)."""

    #: Where a pin puts a file, in P's words (``FilesPage.pin_row``).
    pinned_where = "on the Files tab and Overview"

    def __init__(self, view) -> None:
        self.view = view
        self.host = FindHost(view)

    @property
    def browse(self):
        return self.view.browse

    @property
    def picked(self) -> str:
        return self.view.task_id

    @property
    def here(self) -> str:
        return self.view.task_id

    def render(self) -> None:
        """After a pin or a use: Find files reads its pins and uses again and draws itself, keeping the row chosen."""
        self.view.files_changed()

    def isVisible(self) -> bool:  # noqa: N802 - Qt's name, as the work window's
        return self.view.isVisible()

    def scope_ids(self) -> list[str]:
        return overview.family(self.view.model(), self.view.task_id)

    def _drag_key(self) -> str:
        return self.view._drag_key()

    # ---- a file opened or shown as Find files' list did ----
    def record(self, r: FileRow) -> Record | None:
        """The row's record in Find files when the row is that record's own file: a web link, a link or old version with
        no record of its own, or an old version kept by Replace it (a file of its own, though on a document with a
        record), is None."""
        if not r.document or r.is_link or r.kind == "Old version":
            return None
        rec = self.view.by_key.get(("file", r.document))
        return rec if rec is not None and rec.type != "link" else None

    def start_file(self, r: FileRow, path: Path) -> bool:
        """Open the file through Find files (``TaskView._start``): its starter and ``exists``, on a worker thread with a
        word after two seconds, a file not at its path marked missing. False for a row with no record: the page opens it."""
        rec = self.record(r)
        if rec is None:
            return False
        self.view._start(str(path), rec)
        return True

    def reveal_file(self, r: FileRow, path: Path, said: str) -> bool:
        """Show the file in File Explorer through Find files (``TaskView.show_file``), saying ``said``; a file that isn't
        there is marked missing. False for a row with no record: the page shows it."""
        rec = self.record(r)
        if rec is None:
            return False
        self.view.show_file(rec, said, path)
        return True

    def is_missing(self, r: FileRow) -> bool:
        """Whether Find files found the row's file not at its path: then it doesn't drag, as Find files' list didn't."""
        rec = self.record(r)
        return rec is not None and rec.id in self.view.missing


def make_page(view) -> work_files.FilesPage:
    """The table for Find files' Files tab: its filter box hidden, no margins, its first row chosen outright."""
    page = work_files.FilesPage(FindOwner(view))
    page.setObjectName("tvFiles")
    page.filter.hide()
    page.layout().setContentsMargins(0, 0, 0, 0)
    page.choose_first = True
    return page


def branch(rows: list[FileRow], family: set[str], pinned: list[str], here: str) -> list[FileRow]:
    """``file_list.rows`` gathered for the branch's top, kept to the branch and made Find files' task's (``here``): Find
    files' records are the task and every task under it, not its parents, so a row on a task above the branch goes, a
    version above it isn't kept under a file of the branch, and a file of the branch folded under a newer version above it
    stands in its place. ``pinned`` is Find files' task's pins (``Model.pins``), which come first, whatever the branch: the
    rows are pinned from them and folded again (``file_list._fold``, which never folds a pinned row), so a version pinned on
    Find files' task stands as its own row in a subtask's branch, and one pinned only on the subtask folds. ↳ marks a row
    on a task under Find files' task, as the plan has it; none is above it. The rows gathered are left as they were."""
    at = {d: i for i, d in enumerate(pinned)}
    flat: list[FileRow] = []
    for r in rows:
        for x in (r, *r.older):
            if x.task in family:
                flat.append(replace(x, older=[], pin=at.get(x.document, -1) if x.document else -1,
                                    arrow="" if x.task == here else "↳"))
    return file_list._fold(flat)  # the work window's fold, as file_list.rows folds them


class TableRows:
    """The table's rows for a branch, read again only when the model or the branch changes (a pin or a use writes to
    docs.db, so the model is read again and the rows with it)."""

    def __init__(self) -> None:
        self._at: tuple[object, str] | None = None  # the model itself is kept, so its id can't be another's
        self._rows: list[FileRow] = []
        self.pages = None

    def get(self, view, scope: str) -> list[FileRow]:
        m = view.model()
        if self._at is None or self._at[0] is not m or self._at[1] != scope:
            self.pages = view.browse.pages()
            gathered = file_list.rows(self.pages, scope, uses=pins.last_uses(view.conn))
            self._rows = branch(gathered, set(overview.family(m, scope)), m.pins.get(view.task_id, []), view.task_id)
            self._at = (m, scope)
        return self._rows

    def forget(self) -> None:
        self._at = None


__all__ = ["FindHost", "FindOwner", "TableRows", "branch", "make_page"]
