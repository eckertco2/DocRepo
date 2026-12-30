"""An email dropped on a task on Today (release 5.334, the design workspace's ``docs/mods/log-progress-outlook-plan.md``,
decisions 1636 to 1639), with no Qt: which emails open Log progress (``logs``), whose they are (``owners``), and the
captures that hold one already (``held_on``, ``captured_note``). The drop itself is ``docrepo/ui/today_drop.py``'s, what
Enter keeps ``docrepo/progress.py``'s.
"""
from __future__ import annotations

import sqlite3
from datetime import date

from docrepo import captures, email_threads
from docrepo.dates import short
from docrepo.model import Model
from docrepo.save import EmailItem

#: An email's message class. Its kinds under it ("IPM.Note.SMIME", a signed one) are emails too; a meeting request and
#: its answers are "IPM.Schedule.Meeting…", an appointment "IPM.Appointment", a receipt or an undelivered notice "REPORT.IPM.Note…".
EMAIL_CLASS = "ipm.note"


def logs(email: EmailItem) -> bool:
    """Whether a dropped email opens Log progress (decision 1637): an email, by its message class, that's known to have been
    sent. Anything else, one whose class or signs couldn't be read among them, files as it always has."""
    kind = email.message_class.strip().casefold()
    return (kind == EMAIL_CLASS or kind.startswith(EMAIL_CLASS + ".")) and email.draft is False


def owners(m: Model, me: str | None, email: EmailItem) -> bool:
    """Whether the owner sent it (decision 1639): Outlook's flag says so, or its sender is the owner in People, by name or
    address, as for a copy the owner sent to themselves."""
    if email.from_me:
        return True
    owner = email_threads.Owner.of(m, me)
    return owner is not None and any(owner.is_me(who) for who in (email.sender, email.sender_address) if who)


def _holding(conn: sqlite3.Connection, email: EmailItem) -> list[tuple[str, str]]:
    return captures.captured_before(conn, email.sender, email.subject, email.sent, email.message_id)


def held_on(conn: sqlite3.Connection, m: Model, email: EmailItem, task: str | None, besides: str | None = None) -> str | None:
    """The newest capture on ``task`` that holds this email already (decision 1638), by its Message-ID, or, when either has
    none, its sender, subject and sent minute (``captures.captured_before``); None when none does. ``besides``: a capture
    left out, the Update an earlier try of the same log kept."""
    for cid, _saved in reversed(_holding(conn, email)):
        c = m.captures.get(cid)
        if c is not None and cid != besides and task in m.capture_tasks(c):
            return cid
    return None


def captured_note(conn: sqlite3.Connection, m: Model, email: EmailItem, today: date) -> tuple[str, str] | None:
    """What a drop says of an email a capture already holds (release 5.93, the review's F14), and that capture: "“Crane
    booking” is already captured on Rigging plan, 7 Oct.". None when none does."""
    found = _holding(conn, email)
    if not found:
        return None
    cid, saved = found[-1]
    c = m.captures.get(cid)
    on = m.tasks[t].title if c and (t := next(iter(m.capture_tasks(c)), None)) in m.tasks else "an unfiled capture"
    return f"“{email.subject[:60]}” is already captured on {on}, {short(date.fromisoformat(saved[:10]), today)}.", cid
