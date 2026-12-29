"""An unfiled email follows its conversation (release 5.274, release A of the design workspace's
``docs/mods/memos-2026-12-16-plan.md`` section 3, decisions 1347 to 1349). No Qt.

**The rule** (decision 1347, amending 1195). Each email is known by the filings ``known`` finds, the email intake's rule
(``intake.sure_task``, release 5.265) in one place for both: its Message-ID's filings when another capture of it is filed
(how ``message``), else every filing of its conversation (``conversation``), else every filing of the email it answers,
by its In-Reply-To, then its References from the newest back (``reply``). They must all lie on one task, and that task
mustn't be discarded. An open task (any state but Closed) is always followed. A **closed** task is followed only by an
email sent on or before the day it closed (``Task.closed``), since that's its work's email; one sent after is left for
the sorter, as a closed thread taken up again may be new work; and one with no sent time never follows onto a closed task.

- **An email as it's pulled** (``intake.sure_task``): the email's own sent time decides a closed task.
- **An unfiled email capture** (``follow_task``): every one of its emails must be known by a filing, all of them on the
  same one task; an email known by none keeps the capture where it is (the builder's call). For a closed task the
  capture's **newest** email decides: its sent day on or before the closing day, and every email with a sent time
  (``newest_sent``). Since release 5.285 (the design workspace's ``docs/mods/memos-2026-12-16-plan.md``, decision 1373)
  the sort file's check judges a closed task and Old by the same newest email (``sort_file.takes``,
  ``unfiled_page.age_of``).

**The sweep** (decision 1348): ``followers`` lists every unfiled email capture (``unfiled_page.unfiled_emails``) the rule
places, leaving out any capture with a ``follows`` row, undone or not, so none is followed twice. The app runs it from the
minute's tick once ``stamp`` (a cheap SQL measure of the email filings and the tasks' closings) has changed and DocRepo
has been idle for 10 seconds (``docrepo.ui.follow_run``), filing one capture a step (``file_one``).

**Recorded and undone** (decision 1349): each filing is a row in ``follows`` (schema 36): the capture, the task, the
capture whose filing it followed (``via``), how it was known, whether the task was closed, the saved files it moved (for
Undo, as a sort's filing keeps them), the sweep's time and when it was undone. ``undo_sweep`` un-files a sweep's filings
still standing (``edits.unfile_capture``, as the sort's Undo does) and stamps them undone. ``filed_row`` gives the
capture page's line, and ``toast_words`` the toast's.

**Before a copy is made** (release 5.331, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``, decisions
1624 to 1628): ``home`` asks the same rule of a conversation's key and a time alone (``ByConversation``), for the intake
with only conversations already on a task, and says why not when there's no task. ``by_itself`` lists what was filed with
nobody asked, by the intake as it was pulled or by a sweep, while that filing stands.

Nothing here reads an email's words, and nothing in Outlook changes here: marking a filed email with its task's name is
``follow_run``'s, under Settings' "Mark filed emails in Outlook" (``emails_to_mark`` gives it the emails).
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from docrepo import conversations, edits, unfiled_page
from docrepo.dates import stamp as stamp_of
from docrepo.db import transaction
from docrepo.model import Capture, Model, Task
from docrepo.safe_fs import SafeFS

if TYPE_CHECKING:
    from docrepo.save import EmailItem

log = logging.getLogger(__name__)

#: How an email was known (``follows.how``), from ``conversations.email_filing``'s words.
HOWS = {"email": "message", "conversation": "conversation", "reply": "reply"}
#: Why a conversation has no one task that takes its email (``home``, release 5.331, decision 1625): fixed words, kept as
#: the ``skipped`` of an email the intake left in Outlook.
NOT_KNOWN = "not known"
MORE_THAN_ONE = "on more than one task"
CLOSED_BEFORE = "its task closed before it came"


class AnEmail(Protocol):
    """What the rule reads of an email: an Outlook email as it's pulled (``save.EmailItem``) or a capture's email row
    (``model.CaptureEmail``). Its identifiers, and its sent time, "YYYY-MM-DD HH:MM" ("" when not known)."""

    message_id: str
    conversation_index: str
    in_reply_to: str
    refs: str
    sent: str


@dataclass(frozen=True)
class Known:
    """The one task an email's filings lie on, how it was known, and the capture whose filing it follows (None when that's
    a T-mail's alone)."""

    task: str
    how: str
    via: str | None


@dataclass(frozen=True)
class Follow:
    """An unfiled email capture the rule places: its task, how its newest email was known, whether the task is closed,
    the capture whose filing it follows, and its newest email's sent time ("" when one of its emails has none)."""

    capture: str
    task: str
    how: str
    closed: bool
    via: str | None
    sent: str


# ---- the rule (decision 1347) ----
def known(model: Model, email: AnEmail) -> Known | None:
    """The task an email follows, when every filing it's known by lies on that one task and it isn't discarded; None
    otherwise. ``conversations.email_filing`` finds how it's known: its own Message-ID's filings, else its conversation's,
    else those of the email it answers (the one ``email_filing`` found it by). A filing on a task discarded since still
    counts as another task here, as it did for the intake (decision 1195)."""
    f = conversations.email_filing(model, email)  # type: ignore[arg-type] - it reads only the identifiers AnEmail has
    if f is None:
        return None
    if f.how == "conversation":
        found = conversations.filings(model).get(conversations.key(email.conversation_index), [])
    elif f.how == "reply":  # every filing of the email it answers, the one email_filing found it by
        found = [f]
        for mid in dict.fromkeys([*conversations.message_ids(email.in_reply_to), *reversed(conversations.message_ids(email.refs))]):
            filed = conversations.message_filings(model, mid)
            if any(x.capture == f.capture for x in filed):
                found = filed
                break
    else:  # its own Message-ID's filings: every other capture of this email that's filed
        found = [x for mid in conversations.message_ids(email.message_id)[:1] for x in conversations.message_filings(model, mid)] or [f]
    if {x.task for x in found} | {f.task} != {f.task}:
        return None
    t = model.tasks.get(f.task)
    if t is None or t.discarded:
        return None
    via = next((x.capture for x in reversed(found) if x.capture), f.capture)  # the latest capture of the filings, on its task
    return Known(t.id, HOWS.get(f.how, f.how), via)


def by_date(task: Task, sent: str) -> bool:
    """Whether an email sent then may follow onto the task: always onto an open one; onto a closed one only when it was
    sent on or before the day the task closed, and never with no sent time (decision 1347)."""
    if task.state != "Closed":
        return True
    return bool(sent) and bool(task.closed) and sent[:10] <= str(task.closed)[:10]


def sure_task(model: Model, email: EmailItem) -> str | None:
    """The task an email is filed on as the intake pulls it (decision 1195, amended by 1347), or None for unfiled: its
    filings on one task that isn't discarded, open, or closed on or after the day the email was sent."""
    return home(model, email)[0]


@dataclass(frozen=True)
class ByConversation:
    """An email known by its conversation's key and its time alone, before any copy of it is made (release 5.331, decision
    1625): what ``known`` reads of an email, its other identifiers empty."""

    key: str
    sent: str
    message_id: str = ""
    in_reply_to: str = ""
    refs: str = ""

    @property
    def conversation_index(self) -> str:
        """An index holding the key: its header's first byte, no time, then the GUID."""
        return f"01{'00' * 5}{self.key}" if self.key else ""


def home(model: Model, email: AnEmail) -> tuple[str | None, str]:
    """The task an email follows by the rule (``known`` and ``by_date``), or None and why not, in fixed words: its
    conversation isn't filed, it's on more than one task, or its task closed before the day in ``sent`` (which is when the
    email came, for one judged before it's copied)."""
    k = known(model, email)
    if k is not None:
        return (k.task, "") if by_date(model.tasks[k.task], email.sent) else (None, CLOSED_BEFORE)
    return None, NOT_KNOWN if conversations.email_filing(model, email) is None else MORE_THAN_ONE  # type: ignore[arg-type]


def newest_sent(c: Capture | None) -> str:
    """When a capture's newest email was sent, as kept ("YYYY-MM-DD HH:MM"); "" when it has no email, or any of its emails
    has no sent time, so it never goes onto a closed task by date (decisions 1347 and 1373)."""
    if c is None or not c.emails or any(not e.sent for e in c.emails):
        return ""
    return max(e.sent for e in c.emails)


def follow_task(m: Model, c: Capture) -> Follow | None:
    """Where an unfiled email capture follows its conversation (decision 1347), or None. Every one of its emails must be
    known by filings on one and the same task, which isn't discarded; onto a closed task only when its newest email was
    sent on or before the day it closed (``newest_sent``)."""
    found: list[tuple[str, int, Known]] = []
    for e in c.emails:
        k = known(m, e)
        if k is None:  # an email known by no filing keeps the capture where it is
            return None
        found.append((e.sent or "", e.pos, k))
    if not found or len({k.task for *_, k in found}) != 1:
        return None
    task = m.tasks[found[0][2].task]
    sent = newest_sent(c)
    if not by_date(task, sent):
        return None
    lead = max(found, key=lambda x: (x[0], x[1]))[2]  # how its newest email was known
    return Follow(c.id, task.id, lead.how, task.state == "Closed", lead.via, sent)


# ---- the sweep (decision 1348) ----
def followed_before(conn: sqlite3.Connection) -> set[str]:
    """Every capture with a ``follows`` row, undone or not: none of them is followed again."""
    return {r[0] for r in conn.execute("SELECT DISTINCT capture FROM follows")}


def followers(m: Model, conn: sqlite3.Connection) -> list[Follow]:
    """Every unfiled email capture that follows its conversation now, oldest first, leaving out any followed before."""
    before = followed_before(conn)
    return [f for c in unfiled_page.unfiled_emails(m) if c.id not in before and (f := follow_task(m, c)) is not None]


def stamp(conn: sqlite3.Connection) -> tuple:
    """A cheap measure of what the rule reads, from docs.db alone, with no Model: the email captures with a task (how many,
    and the newest saved or filed time), the T-mails (how many, how many with a conversation, the newest opened), and the
    tasks closed or discarded (how many, and the newest closing). It changes when anything is filed by the intake, a sort,
    the review or by hand, un-filed, discarded or brought back, when a T-mail is opened or learns its conversation, and
    when a task closes, reopens or is discarded: then a sweep may find new followers."""
    filed = conn.execute("SELECT count(*), max(max(c.saved, coalesce(c.filed, ''))) FROM captures c WHERE c.discarded IS NULL "
                         "AND (c.task IS NOT NULL OR c.filed_to IS NOT NULL) AND EXISTS (SELECT 1 FROM capture_emails e WHERE e.capture = c.id)"
                         ).fetchone()
    mails = conn.execute("SELECT count(*), count(conversation), max(opened) FROM t_mails").fetchone()
    tasks = conn.execute("SELECT sum(state = 'Closed'), max(CASE WHEN state = 'Closed' THEN closed END), count(discarded) FROM tasks").fetchone()
    return (*tuple(filed), *tuple(mails), *tuple(tasks))


def _closed_ok(conn: sqlite3.Connection, f: Follow) -> bool:
    """The task still takes it, read from docs.db: there, not discarded, and open or closed by date."""
    r = conn.execute("SELECT state, closed, discarded FROM tasks WHERE id = ?", (f.task,)).fetchone()
    if r is None or r["discarded"]:
        return False
    return r["state"] != "Closed" or (bool(f.sent) and bool(r["closed"]) and f.sent[:10] <= str(r["closed"])[:10])


def file_one(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, f: Follow, at: datetime) -> edits.Outcome:
    """File one follower onto its task (``edits.file_capture``, through ``sort_apply.file_with_moves`` so the saved files
    it moves are kept for Undo), then write its ``follows`` row, ``at`` its sweep's time. The row is written just after the
    filing, as a sort records its own (``sort_apply.apply_step``), since the files moved are known only once it's done; a
    filing that raised after it was made (a page that couldn't be written) is still recorded, so its Undo can find it.
    Refused (``edits.EditError``) with nothing changed: a capture followed before, filed or discarded meanwhile, or a task
    discarded, or closed before the email was sent, meanwhile."""
    from docrepo.sort_apply import file_with_moves

    if conn.execute("SELECT 1 FROM follows WHERE capture = ? LIMIT 1", (f.capture,)).fetchone():
        raise edits.EditError(f"{f.capture} followed its conversation before.")
    c = conn.execute("SELECT filed_to, discarded FROM captures WHERE id = ?", (f.capture,)).fetchone()
    if c is None or c["filed_to"] or c["discarded"]:
        raise edits.EditError(f"{f.capture} was filed or discarded meanwhile.")
    if not _closed_ok(conn, f):
        raise edits.EditError(f"{f.task} doesn't take {f.capture} any more.")
    closed = bool(conn.execute("SELECT state = 'Closed' FROM tasks WHERE id = ?", (f.task,)).fetchone()[0])
    try:
        out, moved = file_with_moves(conn, data_root, fs, f.capture, f.task, at)
    except (edits.EditError, OSError):
        after = conn.execute("SELECT filed_to FROM captures WHERE id = ?", (f.capture,)).fetchone()
        if after is not None and after["filed_to"] == f.task:  # filed, with a write that failed after
            _record(conn, f, closed, [], at)
        raise
    _record(conn, f, closed, moved, at)
    return out


def _record(conn: sqlite3.Connection, f: Follow, closed: bool, moved: list[list[str]], at: datetime) -> None:
    """A filing's ``follows`` row."""
    with transaction(conn):
        conn.execute("INSERT INTO follows (capture, task, via, how, closed, moved, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (f.capture, f.task, f.via, f.how, int(closed), json.dumps(moved) if moved else None, stamp_of(at)))
    log.info("capture %s followed its conversation (%s) onto %s%s", f.capture, f.how, f.task, ", closed" if closed else "")


def undo_sweep(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, sweep_at: str, at: datetime, capture: str | None = None) -> edits.Outcome:
    """Undo a sweep (decision 1349): each of its filings still standing un-filed (``edits.unfile_capture``, with the
    saved files it moved going back), and its row stamped ``undone``. One refused (filed elsewhere or discarded since, or
    a file held open) stays as it was, and is counted. None of them is followed again (``followers``). With ``capture``,
    that one filing of the sweep alone (release 5.331: the list of what was filed by itself)."""
    rows = [r for r in conn.execute("SELECT * FROM follows WHERE at = ? AND undone IS NULL ORDER BY capture", (sweep_at,))
            if capture is None or r["capture"] == capture]
    undone, refused, problems = 0, 0, []
    for r in rows:
        try:
            moved = json.loads(r["moved"]) if r["moved"] else []
            out = edits.unfile_capture(conn, data_root, fs, r["capture"], r["task"], moved if isinstance(moved, list) else [], at)
        except edits.EditError as e:
            refused += 1
            log.info("a followed capture's undo was refused: %s", type(e).__name__)
            continue
        problems += out.problems
        with transaction(conn):
            conn.execute("UPDATE follows SET undone = ? WHERE capture = ? AND at = ?", (stamp_of(at), r["capture"], sweep_at))
        undone += 1
    if undone:
        message = (f"Undid {undone:,}: {'it is' if undone == 1 else 'they are'} in the Unfiled view again, and won't follow "
                   f"{'its conversation' if undone == 1 else 'their conversations'} again.")
    else:
        message = "Nothing was undone."
    if refused:
        message += f" {refused:,} couldn't be undone: {'it was' if refused == 1 else 'they were'} changed since, or a file is open."
    log.info("sweep of %s undone: %d un-filed, %d refused", sweep_at, undone, refused)
    return edits.Outcome(message, problems)


# ---- the words (decision 1349) ----
def _n(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def toast_words(filed: int, closed: int) -> str:
    """What a sweep did, for the toast: "12 emails followed their conversations onto their tasks, 3 of them closed." The
    closed part only when any were."""
    if filed == 1:
        return "1 email followed its conversation onto its task" + (", a closed one." if closed else ".")
    return f"{_n(filed, 'email', 'emails')} followed their conversations onto their tasks" + (f", {closed:,} of them closed." if closed else ".")


@dataclass(frozen=True)
class FiledRow:
    """A ``follows`` row still standing, for the capture page: the capture whose filing it followed, and whether its task
    was closed."""

    via: str | None
    closed: bool


def filed_row(conn: sqlite3.Connection, m: Model, capture_id: str) -> FiledRow | None:
    """How a sweep filed a capture, while that filing stands: its newest ``follows`` row not undone, on the task the
    capture is filed to now. None for a capture no sweep filed, one undone, or one filed elsewhere since."""
    c = m.captures.get(capture_id)
    if c is None or not c.filed_to:
        return None
    r = conn.execute("SELECT via, closed FROM follows WHERE capture = ? AND task = ? AND undone IS NULL ORDER BY at DESC LIMIT 1",
                     (capture_id, c.filed_to)).fetchone()
    return FiledRow(r["via"], bool(r["closed"])) if r is not None else None


#: What was filed with nobody asked, while it stands (release 5.331, decision 1628): the emails the intake filed as it
#: pulled them, and the unfiled ones a sweep filed since, each still on that task. None is both: the intake's was never unfiled.
_BY_ITSELF = """
SELECT i.capture AS capture, i.filed AS task, i.at AS at, NULL AS sweep FROM intake_emails i JOIN captures c ON c.id = i.capture
 WHERE i.filed IS NOT NULL AND i.at >= :since AND c.discarded IS NULL AND i.filed IN (c.task, c.filed_to)
UNION ALL
SELECT f.capture, f.task, f.at, f.at FROM follows f JOIN captures c ON c.id = f.capture
 WHERE f.undone IS NULL AND f.at >= :since AND c.discarded IS NULL AND c.filed_to = f.task"""


@dataclass(frozen=True)
class ByItself:
    """An email filed by itself: its capture, its task, when, and the sweep that filed it (None when the intake filed it as
    it pulled it, which has no Undo)."""

    capture: str
    task: str
    at: str
    sweep: str | None


def by_itself(conn: sqlite3.Connection, since: str) -> list[ByItself]:
    """What was filed by itself since then, newest first."""
    return [ByItself(r["capture"], r["task"], r["at"], r["sweep"])
            for r in conn.execute(f"{_BY_ITSELF} ORDER BY at DESC, capture DESC", {"since": since})]


def count_by_itself(conn: sqlite3.Connection, today: str, since: str) -> tuple[int, int]:
    """How many were filed by themselves today, and since the later day's start: ``by_itself``'s, counted."""
    row = conn.execute(f"SELECT sum(at >= :today), count(*) FROM ({_BY_ITSELF})", {"since": since, "today": today}).fetchone()  # noqa: S608
    return row[0] or 0, row[1]


def emails_to_mark(conn: sqlite3.Connection, m: Model, followed: Sequence[Follow]) -> list[tuple[EmailItem, str]]:
    """Each followed capture's emails with their task, from where the save found them in Outlook (``captures.email_places``),
    as ``BrowseWindow.mark_emails`` hands them to ``outlook.mark_filed``."""
    from docrepo.captures import email_places
    from docrepo.save import EmailItem

    out: list[tuple[EmailItem, str]] = []
    for f in followed:
        c = m.captures.get(f.capture)
        if c is None:
            continue
        places = email_places(conn, f.capture)
        for e in c.emails:
            entry, store = places[e.pos] if e.pos < len(places) else ("", "")
            out.append((EmailItem(e.subject, e.sender, e.sent, "", "", entry_id=entry, store_id=store), f.task))
    return out
