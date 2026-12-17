"""A file's right-click lines, **Remove from this task…** and **Move to another task…** (release 5.242, the design workspace's
``docs/mods/group-b-2026-12-03-plan.md``, decisions 1076, 1079 and 1080): the question, the task picker and Undo, for the
task page, a work window's Files and At hand (release 5.275) and Find files. The changes themselves are ``docrepo.file_edits``'s. A link's has
**Rename…** first (release 5.270, ``docs/mods/file-navigation-plan.md``, decision 1324: ``docrepo.ui.rename_link``).

Open notes are saved first, so a line typed a moment ago isn't lost when the page is changed under it. Undo is offered
once, for ten seconds; when a file another program holds stops it (``file_edits.FileHeld``), it's offered again with
those words, so it can be clicked once the file is closed.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QUrl
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QMenu, QWidget

from docrepo import file_edits
from docrepo.edits import EditError, Outcome
from docrepo.links import is_link
from docrepo.ui import confirm, rename_link

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.work_host import WorkHost

REMOVE_TIP = "Take it off this task. A saved file is kept in the task's Files\\_removed folder; a linked file stays where it is."
MOVE_TIP = "Move its saved file into another task's Files folder."
#: A link's Details on its menu (release 5.278): the task page's rows no longer have it as words after the link.
DETAILS_TIP = "The link's page: its name, its address and where it's used"


@dataclass(frozen=True)
class FileHost:
    """Where a file's menu runs and speaks: the browse window's page, a work window, or Find files."""

    do: Callable[[Callable[[], object]], object | None]  # the change made, its words said, the windows drawn again
    say_undo: Callable[[str, Callable[[], None]], None]
    run_menu: Callable[[QMenu, QPoint], None]
    top: QWidget
    say: Callable[..., None]  # (text, error=False): a Move's refusal, once a task is picked


def of_work_host(host: WorkHost) -> FileHost:
    """A work window's host as a file's menu needs it."""
    return FileHost(do=host.do, say_undo=host.say_undo, run_menu=host.run_menu, top=host.top(), say=host.say)


def browse_host(browse: BrowseWindow) -> FileHost:
    """The browse window's page: each of its methods looked up when it's called, so what a test puts in its place is
    what's used (through release 5.226's ``BrowseHost`` until that went with release 5.227)."""
    def say(text: str, error: bool = False) -> None:
        if error:
            browse.say(text, error=True)
        else:
            browse.say(text)

    return FileHost(do=lambda change: browse._do(change), say_undo=lambda text, undo: browse.say_undo(text, undo),
                    run_menu=lambda menu, at: browse.run_menu(menu, at), top=browse, say=say)


# ---- the task picker, which tests replace ----
_PICKER: list[QWidget] = []  # the picker shown, kept until the next one


def _pick(browse: BrowseWindow, parent: QWidget, at: QPoint, keep: Callable[[str], bool], picked: Callable[[str], None]) -> None:
    """The # list's task picker at ``at``, leaving out what ``keep`` says no to; ``picked`` gets the task picked."""
    from docrepo.ui.task_picker import TaskPicker

    picker = TaskPicker(parent, browse.model, None, keep=keep)
    picker.picked.connect(lambda task_id: picked(task_id) if task_id else None)
    picker.setMinimumWidth(360)
    _PICKER[:] = [picker]
    picker.popup(at)


#: ``(browse, parent, at, keep, picked)``: how Move picks its task. Tests replace it, as they replace ``confirm.run``.
PICK: Callable[[BrowseWindow, QWidget, QPoint, Callable[[str], bool], Callable[[str], None]], None] = _pick


# ---- the lines ----
def add_lines(menu: QMenu, browse: BrowseWindow, host: FileHost, targets: list[file_edits.Target], here: str) -> bool:
    """A file's lines on ``menu`` (decision 1076): Rename… for a link (release 5.270, decision 1324), once, as its name is
    the document's on every task; Remove for every kind, Move for a saved file. One target on ``here`` reads "this task";
    several, or one on another task, name their task. False when there's nothing to offer."""
    if not targets:
        return False
    m = browse.model()
    menu.setToolTipsVisible(True)
    alone = len(targets) == 1 and targets[0].task == here
    link = next((t for t in targets if t.kind == "Link"), None)
    if link is not None:
        a = menu.addAction("Rename…", lambda: rename_link.run(browse, host, link.document))
        a.setToolTip(rename_link.RENAME_TIP)
    for t in targets:
        title = m.task(t.task).title
        a = menu.addAction("Remove from this task…" if alone else f"Remove from {title}…", lambda t=t: remove(browse, host, t, here))
        a.setToolTip(REMOVE_TIP)
    for t in targets:
        if t.kind == "Saved file":
            title = m.task(t.task).title
            a = menu.addAction("Move to another task…" if alone else f"Move from {title} to another task…",
                               lambda t=t: move(browse, host, t, here))
            a.setToolTip(MOVE_TIP)
    return True


def page_menu(browse: BrowseWindow, href: str, at: QPoint) -> bool:
    """A right-click on a file's link on a task's page: its lines, for the tasks the page gathers. False on any other page
    or link, or when no task in view holds it. A link's (``opendoc:`` on a link document) has Details first (release 5.278,
    the design workspace's docs/mods/file-navigation-plan.md, release D): a link's row has only Copy link after its name
    since, where it had Copy link and Details, so its page is reached from here."""
    if not browse.sel or browse.sel[0] != "task":
        return False
    m = browse.model()
    task_id = browse.sel[1]
    if task_id not in m.tasks:
        return False
    scope = m.scope_ids(task_id, browse.state.scope, browse.state.stop_at_projects)
    targets = file_edits.targets_for_href(m, href, scope)
    if not targets:
        return False
    menu = QMenu(browse)
    try:
        kind, _, doc = href.partition(":")
        d = m.documents.get(doc) if kind == "opendoc" else None
        if d is not None and d.original and is_link(d.original):
            a = menu.addAction("Details", lambda: browse.on_link(QUrl(f"doc:{doc}")))
            a.setToolTip(DETAILS_TIP)
        add_lines(menu, browse, browse_host(browse), targets, task_id)
        browse.run_menu(menu, at)
    finally:
        menu.deleteLater()
    return True


# ---- the changes ----
def remove(browse: BrowseWindow, host: FileHost, target: file_edits.Target, here: str) -> None:
    """Remove from this task (decision 1077): the question, then the change, with Undo."""
    browse.save_open_notes()
    m = browse.model()
    if target.task not in m.tasks:
        return
    title, text, yes = file_edits.words(m, file_edits.plan_remove(m, target), here)
    if not confirm.ask(host.top, title, text, yes, "Keep it"):
        return
    ctx = browse.ctx
    out = host.do(lambda: file_edits.remove(browse.conn, ctx.data_root, ctx.fs, target, browse._now(), browse.model()))
    _offer_undo(browse, host, out)


def move(browse: BrowseWindow, host: FileHost, target: file_edits.Target, here: str, at: QPoint | None = None) -> None:
    """Move to another task (decision 1078): the task picker, then the question, then the change, with Undo."""
    browse.save_open_notes()
    m = browse.model()
    if target.task not in m.tasks:
        return

    def keep(task_id: str) -> bool:  # not its own task, a discarded one, or one that has the document saved already
        mm = browse.model()
        return (task_id != target.task and task_id in mm.tasks and not mm.task(task_id).discarded
                and not any(f.document == target.document for f in mm.copies_of(task_id)))

    def picked(to: str) -> None:
        mm = browse.model()
        try:
            title, text, yes = file_edits.words(mm, file_edits.plan_move(mm, target, to), here)
        except EditError as e:
            host.say(str(e), error=True)
            return
        if not confirm.ask(host.top, title, text, yes, "Cancel"):
            return
        ctx = browse.ctx
        out = host.do(lambda: file_edits.move(browse.conn, ctx.data_root, ctx.fs, target, to, browse._now(), browse.model()))
        _offer_undo(browse, host, out)

    PICK(browse, host.top, at if at is not None else QCursor.pos(), keep, picked)


def _offer_undo(browse: BrowseWindow, host: FileHost, out: object | None) -> None:
    """Undo for ten seconds (decision 1080), run once; offered again, with its words, while a held file stops it."""
    if not isinstance(out, Outcome) or not isinstance(out.undo, file_edits.Done):
        return  # it didn't happen: ``do`` has said why
    done = out.undo
    used: list[bool] = []

    def change() -> object:
        try:
            return file_edits.undo(browse.conn, browse.ctx.data_root, browse.ctx.fs, done, browse._now())
        except file_edits.FileHeld as e:
            return e  # handed back, not raised, so Undo can be offered again

    def undo() -> None:
        if used:
            return
        used.append(True)
        back = host.do(change)
        if isinstance(back, file_edits.FileHeld):
            used.clear()
            host.say_undo(str(back), undo)

    host.say_undo(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), undo)
