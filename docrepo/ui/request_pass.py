"""An email written from a meeting's task, reached from elsewhere than the meeting workspace (release 5.300; the design
workspace's ``docs/mods/meeting-emails-plan.md``, RQ11 and PO3). Step 7's form and its cards, which this module drew, went
to the workspace's Execute column in release 5.315 (``ui/workspace_execute.py``).

- **Log progress…** (``log_it``) on one opened and not logged.
- **Draft the request…** on New T-mail's arrow and the task page's More, for an open task a settled file made: the
  workspace opens on that task's card in Execute, moved in when it isn't there. With its draft in it reads **Read the request
  draft**, and opens on the same card.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMenu

from docrepo import meeting_email, meeting_runs
from docrepo import request_pass as rp
from docrepo.ui.icons import icon

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: RQ11's menu lines.
DRAFT_REQUEST = "Draft the request…"
READ_REQUEST = "Read the request draft"
DRAFT_TIP = "Write from this follow-up of {meeting}: its card in the meeting's workspace"
READ_TIP = "meeting-email's draft from this follow-up of {meeting}: read it on its card, then Open in Outlook"


def log_it(browse: BrowseWindow, r: rp.Request) -> None:
    """Log progress… on a request opened and not logged (PO3): on the request DocRepo just opened, when it's the one this
    session opened and still the one to log (``rp.fresh``: not logged, nor sent, nor taken over, and Outlook still has its
    draft, read again so Log progress shows who it goes to now; so Enter may send it, RQ8 (a)); else on its task, with no
    email, and the stale one is dropped (after a separate review of 5.300)."""
    from docrepo import outlook

    last = getattr(browse, "last_request", None)
    if isinstance(last, rp.LogRequest) and rp.fresh(browse.conn, last, r):
        copy = outlook.read_draft(last.draft.item, outlook.copy_path(browse.ctx.fs, browse.ctx.data_root))
        if copy is not None:  # gone from Outlook (deleted, or sent and moved) when it can't be read
            last.draft.copy = copy
            browse.ctx.log_request(last)
            return
    browse.last_request = None
    email = r.email()
    browse.ctx.log_progress(task=r.task, state=rp.STATES.get(email.state, None) if email is not None else None)


# ---- Draft the request… (RQ11) ----
def draft_request(browse: BrowseWindow, meeting_id: str, task_id: str) -> None:
    """The meeting workspace on this task's card in Execute."""
    from docrepo.ui import meeting_workspace

    meeting_workspace.open_workspace(browse, meeting_id, meeting_workspace.EXECUTE, task_id)


def _draft_in(browse: BrowseWindow, meeting: str, task_id: str) -> bool:
    """Whether a draft from this task is in, to read (RQ11)."""
    try:
        asked = meeting_email.load_ask(browse.conn, meeting)
        if asked is None or task_id not in asked.asked_tasks():
            return False
        s = meeting_runs.read(browse.conn, browse.ctx.data_root, browse.ctx.settings, browse.model(), meeting).standing(task_id)
    except Exception:  # noqa: BLE001 - a menu line, never an exception in a Qt slot
        return False
    return s is not None and s.state in (meeting_runs.READY, meeting_runs.STOPPED)


def add_menu(browse: BrowseWindow, task_id: str, menu: QMenu) -> None:
    """RQ11's line on a menu, for an open task a meeting's live settled file made: Draft the request…, or with its draft
    in, Read the request draft. Which is read when the menu opens, so drawing a page reads no draft."""
    ctx = browse.ctx
    try:
        meeting = rp.made_by(browse.conn, ctx.data_root, browse.model(), task_id)
    except Exception:  # noqa: BLE001 - a menu line, never an exception in a Qt slot
        return
    if meeting is None:
        return
    menu.setToolTipsVisible(True)
    a = menu.addAction(icon("mail"), DRAFT_REQUEST)
    a.setToolTip(DRAFT_TIP.format(meeting=meeting))

    def showing() -> None:
        ready = _draft_in(browse, meeting, task_id)
        a.setText(READ_REQUEST if ready else DRAFT_REQUEST)
        a.setToolTip((READ_TIP if ready else DRAFT_TIP).format(meeting=meeting))

    menu.aboutToShow.connect(showing)
    a.triggered.connect(lambda _=False: draft_request(browse, meeting, task_id))
