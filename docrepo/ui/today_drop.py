"""An email dropped on a task on Today, in the side panel or the Today view (release 5.334, the design workspace's
``docs/mods/log-progress-outlook-plan.md``, decisions 1636 and 1637): one email that has been sent opens Log progress on
the task (``LogProgress.open_for``'s ``dropped``), which only logs it. Everything else goes to the capture window, as an
Update on the task, as since decisions 407 and 419.

The side panel's drop brings the email's own .msg (``drop_target.DropRead``). The Today view's says only that an email came
from Outlook, so the selected one is read, once the drag is over, as the capture window reads it; when it's for the
capture window it's handed over as read, so Outlook is asked once.

Since release 5.345 (the design workspace's ``docs/mods/log-invite-plan.md``, decisions 1766 to 1769) one meeting, a request or
one from the calendar, opens it too, read from its own .msg (``msg_meeting``) and never its people or text. An answer, a
cancellation, several at once and one that can't be read file as before. Only the side panel's drop brings a .msg: the browse
window has no drop target of DocRepo's own (decision 910), so the Today view's drop of a meeting is
as it was: refused, in the capture window's words, as Outlook's selection there takes emails only.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QTimer

from docrepo import email_drop, msg, msg_meeting, outlook
from docrepo.save import EmailItem

if TYPE_CHECKING:
    from docrepo.ui.drop_target import DropRead


def taken(browse: Any, task_id: str, kind: str, found: DropRead | None) -> bool:
    """Whether this drop on ``task_id`` is seen to here; False leaves it to ``BrowseWindow.drop_on_task``'s capture window.
    A task Log progress can't log on (closed, or a collection) is left to it too."""
    t = browse.model().tasks.get(task_id)
    if t is None or t.discarded or t.collection or t.state == "Closed":
        return False
    if found is not None:
        if (data := _one_meeting(found)) is not None and (meeting := msg_meeting.read(data)) is not None:
            browse.ctx.log_progress(task_id, dropped=msg_meeting.as_kept(meeting, data), meeting=meeting)
            return True
        email = _one_email(browse, found)
        if email is None:
            return False
        browse.ctx.log_progress(task_id, dropped=email)
        return True
    if kind != "outlook":
        return False
    QTimer.singleShot(0, lambda: _selected(browse, task_id))  # asking Outlook during its drag can hang it (release 5.33)
    return True


def _one_meeting(found: DropRead) -> bytes | None:
    """The one Outlook item a drop on the side panel held, which may be a meeting (release 5.345, decision 1766)."""
    if len(found.items) != 1 or found.problems or not found.items[0].email:
        return None
    return found.items[0].data


def _one_email(browse: Any, found: DropRead) -> EmailItem | None:
    """The one sent email a drop on the side panel held, with its place in Outlook when filed emails are marked, as the
    capture window's ``take_drop`` finds it; None for any other drop."""
    if len(found.items) != 1 or found.problems or not found.items[0].email:
        return None
    try:
        email = msg.read(found.items[0].data)
    except msg.MsgError:
        return None  # the capture window says so
    if not email_drop.logs(email):
        return None
    if found.outlook and browse.ctx.settings.outlook_categories:
        try:
            outlook.match_places([email], outlook.selected_places())
        except outlook.OutlookError:
            pass  # Log progress says it couldn't be marked
    return email


def _selected(browse: Any, task_id: str) -> None:
    """The Today view's drop: the email selected in Outlook, for Log progress when it's one sent email and nothing else is
    selected, else for a capture window, with whatever reading it raised."""
    ctx = browse.ctx
    read: Callable[[], list[EmailItem]]
    try:
        got = outlook.selected(outlook.copy_path(ctx.fs, ctx.data_root))
    except Exception as e:  # noqa: BLE001 - whatever Outlook or pywin32 raised: the capture window says it, as it always has
        read = _raising(e)
    else:
        if got.alone and len(got.emails) == 1 and email_drop.logs(got.emails[0]):
            ctx.log_progress(task_id, dropped=got.emails[0])
            return
        read = _giving(got.emails)
    w = browse.open_capture(task=task_id, mode="update", fields=False)  # the update line, not its other fields (5.337)
    if w is not None:
        w.take_selected(read)


def _giving(emails: list[EmailItem]) -> Callable[[], list[EmailItem]]:
    return lambda: emails


def _raising(error: Exception) -> Callable[[], list[EmailItem]]:
    def read() -> list[EmailItem]:
        raise error

    return read
