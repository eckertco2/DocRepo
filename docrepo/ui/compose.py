"""A new email and a meeting invite from the Execution wheel (release 5.252, the design workspace's
``docs/mods/group-c-2026-12-03-plan.md``, decisions 1146 to 1153).

- **Where they're reached** (1146, 1152): the Execution wheel's SW, **New email** (``mail.new``), and NW, **Meeting invite**
  (``meeting.invite``); a hotkey each in Settings (``mail_hotkey``, ``invite_hotkey``), none until set; both palettes, by
  the wheel's slots; and the browse tool's palette, on the selected task with no picker ("New T-mail", "Meeting invite").
- **The pick** (1147, ``ComposePick``): the task picker, opened from a host window of its own as task search's is, so it
  takes the keyboard over Outlook. Before anything's typed, Now's tasks come first in the owner's order, the current task
  highlighted, so Enter takes it; then Recent, a **No task** row ("A plain email", "A plain invite") and the tree. Closed
  tasks and collections are left out. It always shows, even with a current task: it's one Enter, and it shows which task
  the email is for. Esc opens nothing, and the keyboard goes back to the window you were in.
- **The email** (1148, ``email_for``): for a task, New T-mail as the task page has it (``t_mails.new_t_mail``), kept,
  watched and captured on the task when it's sent; for no task, a plain new email (``outlook.plain_email``), kept nowhere.
- **The invite** (1149, 1150, ``invite_for``): a new Outlook meeting request (``outlook.new_invite``), its subject the
  task's title (empty for no task), and nothing else filled in. Its subject is linked to the task as Today's meetings link
  one (``meetings.set_link``), so once it's sent it shows on Today as that task's meeting; unless the subject's key is
  already linked to another task or person still there, which is left as it is, and said. No meeting task is made.
- **What's said:** from the wheel or a hotkey, a notice from the tray (``tray_say``), as the browse window may be hidden;
  from the browse tool's palette, its status line. With Outlook closed it says to open Outlook first, and opens nothing.

DocRepo never sends or saves what it opens here: the owner sends it, in Outlook. Since release 5.345 Log progress's hotkey over an
invite reads its subject, time and place (``outlook.front_invite``), never its people or text.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QWidget

from docrepo import meetings, outlook
from docrepo.ui import current_ui, t_mails
from docrepo.ui.style import style_sheet
from docrepo.ui.task_picker import TaskPicker

if TYPE_CHECKING:
    from docrepo.app import CaptureApp
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.context import AppContext

log = logging.getLogger(__name__)

Say = Callable[[str, bool], None]
EMAIL, INVITE = "email", "invite"
#: Each one's name: the wheel slot's label and its notice's title (decision 1146).
TITLE = {EMAIL: "New email", INVITE: "Meeting invite"}
#: A new email for a task is a T-mail, and its notice says so.
T_MAIL = "New T-mail"
#: The picker's No task row (decision 1147): its name, and what it makes.
NO_TASK = {EMAIL: ("No task", "A plain email"), INVITE: ("No task", "A plain invite")}
#: The line under the picker's box: what it's for, and what Enter does.
HINT = {EMAIL: "A new email · Enter: a T-mail for the task · No task: a plain one",
        INVITE: "A meeting invite · Enter: one with the task's title · No task: a plain one"}
#: What's said when Outlook isn't running (the plan's finding in passing): DocRepo never starts it.
CLOSED = "Outlook isn't open, so nothing was opened. Open classic Outlook first, then try again."
WIDTH = 460


def tray_say(ctx: AppContext, title: str) -> Say:
    """Words said from the tray, titled with the command (decision 1148): the browse window may be hidden, and the owner is
    in Outlook, where a status line wouldn't be seen."""
    return lambda text, _trouble=False: ctx.notify(title, text)


def title_for(kind: str, task_id: str | None) -> str:
    """A notice's title: "New T-mail" for a task's email, else the command's name."""
    return T_MAIL if kind == EMAIL and task_id is not None else TITLE.get(kind, TITLE[EMAIL])


def _outlook_open(say: Say) -> bool:
    """Whether Outlook is running, asked as Today's meetings ask, never starting it. Closed, the owner is told to open it
    first and nothing is kept as a problem; any other failure is the command's own to say as it tries."""
    try:
        outlook.connect(quiet=True)
    except outlook.OutlookError as e:
        if e.step == "finding Outlook":
            say(CLOSED, True)
            return False
    return True


def email_for(browse: BrowseWindow, task_id: str | None, say: Say) -> bool:
    """A new email (decision 1148): New T-mail for a task, as the task page's, so it's kept and captured on the task when
    it's sent; a plain new email for none, which DocRepo keeps nothing of. True when Outlook was asked to open one."""
    if task_id is not None and task_id not in browse.model().tasks:
        return False
    if not _outlook_open(say):
        return False
    if task_id is not None:
        told: list[str] = []

        def tell(text: str, trouble: bool = False) -> None:
            told.append(text)
            say(text, trouble)

        t_mails.new_t_mail(browse, task_id, say=tell)  # unchanged: it says what happened, a failure too
        # Opened, even untagged, it says "Opened …"; Outlook's refusal is "New T-mail: …", and the keyboard goes back.
        return any(text.startswith("Opened") for text in told)
    try:
        outlook.plain_email()
    except outlook.OutlookError as e:
        say(f"{TITLE[EMAIL]}: {e}", True)
        return False
    say("Opened a new email in Outlook. It's for no task, so it isn't a T-mail, and DocRepo keeps nothing of it.", False)
    return True


def _whose(name: str) -> str:
    """A name with its possessive: "Mike's", "Pump trials'"."""
    return name + ("'" if name.endswith("s") else "'s")


def link_invite(browse: BrowseWindow, task_id: str, subject: str) -> str:
    """The invite's subject linked to its task (decision 1150), so once it's sent it shows on Today as the task's meeting,
    and later in its agenda box and Coming up, with no new read of Outlook. A key already linked to another task or person
    still there is left as it is; one linked to a discarded task is linked again. Returns what's said."""
    m = browse.model()
    title = m.tasks[task_id].title
    opened = f"Opened a meeting invite for {title} in Outlook."
    try:
        found = meetings.link_subject(browse.conn, m, subject, task_id, browse.ctx.now())
    except (meetings.LinkError, sqlite3.Error) as e:
        log.warning("the meeting invite's link wasn't kept: %s", type(e).__name__)
        return f"{opened} Its link to {title} couldn't be kept, so link it on Today once it's on your calendar."
    if found.how == meetings.NO_WORDS:
        return f"{opened} Its subject has no words to link it by, so on Today it won't show as {_whose(title)}."
    if found.how == meetings.KEPT:
        other = meetings.target_name(m, found.other)
        return f"{opened} “{subject}” is already linked to {other}, so once it's sent it shows on Today as {_whose(other)}."
    return f"{opened} Once it's sent, it shows on Today as {_whose(title)} meeting."


def invite_for(browse: BrowseWindow, task_id: str | None, say: Say) -> bool:
    """A meeting invite (decisions 1149 and 1150): a new Outlook meeting request, its subject the task's title, or empty
    for no task, and nothing else filled in; then its subject linked to the task. True when Outlook opened it."""
    task = browse.model().tasks.get(task_id) if task_id is not None else None
    if task_id is not None and (task is None or task.discarded):
        return False
    if not _outlook_open(say):
        return False
    subject = task.title if task is not None else ""
    try:
        outlook.new_invite(subject)
    except outlook.OutlookError as e:
        say(f"{TITLE[INVITE]}: {e}", True)
        return False
    if task is None:
        say("Opened a meeting invite in Outlook, for no task: fill it in and send it there.", False)
    else:
        say(link_invite(browse, task.id, subject), False)
    return True


def compose(browse: BrowseWindow, kind: str, task_id: str | None, say: Say) -> bool:
    """The email or the invite for the task picked, or for none. True when Outlook was asked to open one."""
    return invite_for(browse, task_id, say) if kind == INVITE else email_for(browse, task_id, say)


class ComposePick(QWidget):
    """The host window, and the task picker that opens from it (decision 1147), as task search has them: a popup opened from
    no window can't take the keyboard from Outlook."""

    def __init__(self, app: CaptureApp) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.app = app
        self.kind = EMAIL
        self.setFixedSize(1, 1)
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.picker = TaskPicker(self, app.ctx.model, none_entry=NO_TASK[EMAIL], keep=self._keep, first=self._now)
        self.picker.setMinimumWidth(WIDTH)
        self.picker.picked.connect(self._picked)
        self.picker.aboutToHide.connect(lambda: QTimer.singleShot(0, self._hidden))
        self._opened = False

    def _now(self) -> list[str]:
        """Now's tasks, in the owner's order, the current task first (``current_ui.now_tasks``)."""
        return current_ui.now_tasks(self.app.browse, self.picker.model)

    def _keep(self, task_id: str) -> bool:
        """Not a collection, which isn't work (release 5.167); the picker leaves closed tasks out itself."""
        t = self.picker.model.tasks.get(task_id)
        return t is not None and not t.collection

    def open_it(self, kind: str, screen) -> None:
        """At the centre of ``screen``, a sixth of the way down, as task search opens: "email" or "invite"."""
        self.kind = kind if kind in TITLE else EMAIL
        self.picker.none_entry = NO_TASK[self.kind]
        self.picker.hint = HINT[self.kind]
        self._opened = False
        area = screen.availableGeometry()
        at = QPoint(area.x() + (area.width() - WIDTH) // 2, area.y() + area.height() // 6)
        self.move(at)
        self.show()
        self.raise_()
        self.activateWindow()
        self.picker.popup(at)
        self.picker.search.setFocus()

    def _hidden(self) -> None:
        """Just after the picker closes, so what it picked has already opened while this window held the foreground: unless
        Outlook opened something, the keyboard goes back to the window you were in (Esc, or Outlook closed)."""
        if not self._opened:
            self.app.wheels.give_back()
        self.hide()

    def _picked(self, task_id: str | None) -> None:
        """A task, or None for the No task row (Esc picks nothing, and never comes here)."""
        self._opened = compose(self.app.browse, self.kind, task_id, tray_say(self.app.ctx, title_for(self.kind, task_id)))
