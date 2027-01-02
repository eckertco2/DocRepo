"""Log progress (release 5.139, the design workspace's ``docs/mods/email-progress-plan.md``, decisions 580 to 598): what the
Log progress window keeps, with no Qt, so the tests feed it directly.

With a finished draft in front in Outlook, or none (a call or a talk, decision 592), the owner gives a task, a line, who
they're waiting on and when to follow up. Enter keeps, in one go:
- **an Update capture** on the task (decision 591): the line as its text and the task's current status (decision 586),
  Not started or Parked made In progress (decision 589), and the Reminder the follow-up wants (decision 588);
- **the email** as a T-mail of kind ``progress``, so its sent copy is captured on the task when Outlook files it (release
  5.123) and its replies find the task: by its index, or, a new email Outlook wouldn't let DocRepo tag, by its draft (5.141);
- **a wait** on the people named (decision 580, ``docrepo.waits``), with the T-mail and the capture.

Sending is the window's (decision 590), once this is kept. ``got_it`` ends a wait by the owner's word.

Since release 5.155 (the design workspace's ``docs/mods/log-progress-choices-plan.md``, decisions 695 to 697) the owner
picks the **state** the line leaves the task in (``STATES``): In progress, Waiting on a reply (In progress with a wait, as
decision 580 has it, and the only choice that starts one), Parked or Closed (the task alone: its open subtasks stay open,
as Edit task's State leaves them). **Done for today** closes the task's Today item as Done, as the Today side panel's does
(decision 420), with no Update opened, since the line is the update; Closed always closes it.

Since release 5.164 (the design workspace's ``docs/mods/log-progress-whole-plan.md``, decisions 751 and 754) it's all or
nothing as far as it can be. ``save_capture`` keeps the Update first; it writes capture.md and the pages too, so it can't
join a transaction of its caller's. Everything after it (the T-mail, its draft, the wait, the last follow-up and the
Today item) is then one transaction: a failure there keeps none of it and raises ``NotAllKept``, which says so and names
the Update kept, and the window's next Enter passes it back as ``kept``, so it keeps no second Update. ``sending`` and
``not_sent`` mark a kept draft as sent by DocRepo around Log progress's send, so nothing of DocRepo's reads it on its
way out (``docrepo.sent_watch``).

Since release 5.166 (the same plan, decisions 757, 759 and 761):
- **Back on Today** (757): ``back``, the day the task comes back, whatever the state but Closed. It takes the task off
  Today now (its item closed as Done, under Done today) and sets its Reminder to that day, which puts it back (decision
  415); with a wait, that day is the wait's follow-up too, and the task's own earlier reminder still comes first (588).
  Its choices are Later's (``later.CHOICES``, or a day typed in Other…); the last one made with a wait is remembered.
- **An attached email** (759): ``attached``, the email selected in Outlook, read as Add selected Outlook email reads it,
  kept on the Update capture, so the task's page and its conversation show it with the line.
- **The next step** (761): ``log_next`` makes the task that comes next, under the logged task's parents, with no Update
  (nothing has been done on it), on Today or back on its day, with its wait.

Since release 5.237 (the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decisions 1042 to 1047; the owner's
report that the email was sent but not captured, and got no category) every email Log progress keeps is kept with its
draft's place and subject, whatever its conversation index, and with its subject alone when its save to Drafts failed:
a reply's index is read from its draft while it's being written, and Outlook may send it with another. So ``sending``
marks each as sent by DocRepo, and its sent copy is found by its whole index, by the index Outlook sent it with, or by
its conversation, its subject and the time (``docrepo.sent_watch``). Its copy gets the task's category by Settings' "Log
progress marks the email it sends" (``progress_category``, on by default).

Since release 5.296 (the design workspace's ``docs/mods/meeting-emails-plan.md``, RQ7: one email, one T-mail) an email
DocRepo opened itself (New T-mail, Reply all, Ask for an update) and then logged here on the same task isn't kept twice.
Log progress used to keep a second T-mail for the same draft, so the sent copy was captured once for each, or, both
known by the draft, left alone as two claims. Now it takes the first over (``t_mail_for``, ``conversations.take_over``):
the T-mail the window names (``t_mail``) when it may be this draft, or one still waiting for its copy whose whole
conversation index is the draft's or whose kept draft is this one, this task's first. It becomes kind ``progress``, so
its copy gets the category and its replies are watched for (release 5.251), as any email Log progress sent; an ask's
too. Logged on another task, that T-mail moves there with the email: the owner's choice of task wins, and a wait of the
first task's that names it stays there. From the hotkey, a draft whose conversation names no task takes its task from
that T-mail (``draft_t_mail``) before the current task.

Since release 5.334 (the design workspace's ``docs/mods/log-progress-outlook-plan.md``, decisions 1636 to 1639) an email
that has been sent, dropped on a task on Today, is logged here too (``dropped``): kept on the Update as an attached one is
(759), unless a capture on the task holds it already, and then only the line is kept. The owner's own (``own``) is kept as
a T-mail of kind ``progress`` that has its copy (``_sent_t_mail``), so nothing waits for one and any reply in its
conversation ends the wait. Nothing is sent.
"""
from __future__ import annotations

import copy
import logging
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import agenda, conversations, current, edits, email_drop, kinds, later, meetings, msg_meeting, sent_watch, tasks, waits
from docrepo.db import set_state, transaction
from docrepo.layer0 import LinkRules
from docrepo.model import TODAY, Model, TMail
from docrepo.save import CaptureDraft, EmailItem, SaveError, email_rows, save_capture

if TYPE_CHECKING:
    from docrepo.config import Settings
    from docrepo.meeting_log import Meeting
    from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: The T-mail kind an email logged here is kept as (``t_mails.kind``, schema 26); ``sent_watch`` holds it, since it marks
#: this kind's sent copy by a switch of its own (release 5.237, decision 1046) and can't import this module.
KIND = sent_watch.PROGRESS_KIND
#: The T-mails Log progress takes over on their own draft (release 5.296, RQ7): each kind DocRepo opens an email for the
#: owner to send as (New T-mail, Reply all, Ask for an update, and since release 5.325 a progress report on one task), and
#: its own, from an earlier log on that draft. A report's was left out, so its sent copy went to the report's T-mail,
#: which has no category, and Log progress's was never captured (decision 1593).
TAKES_OVER = ("new", "reply", "ask", "report", KIND)
#: The command's name and the window's title.
LABEL = "Log progress"
#: Follow up (decision 588), from ``docrepo.waits``.
FOLLOW_UPS, DEFAULT_FOLLOW_UP, LAST_KEY = waits.FOLLOW_UPS, waits.DEFAULT_FOLLOW_UP, waits.LAST_KEY
follow_up_day, last_follow_up = waits.follow_up_day, waits.last_follow_up

#: State's choices (release 5.155, decisions 695 and 696): the key ``log_progress`` takes, the dropdown's words, and what
#: each does. Not started isn't one: something was just done.
IN_PROGRESS, WAITING, PARKED, CLOSED = "In progress", "Waiting", "Parked", "Closed"
STATES: tuple[tuple[str, str, str], ...] = (
    (IN_PROGRESS, "In progress", "Logged, nothing to wait for"),
    (WAITING, "Waiting on a reply", "In progress, with a wait on someone"),
    (PARKED, "Parked", "Off the board until you pick it up"),
    (CLOSED, "Closed", "Finished: off Today too"),
)
#: The task's state after each choice: Waiting on a reply is In progress with a wait (decision 580).
TASK_STATE = {IN_PROGRESS: "In progress", WAITING: "In progress", PARKED: "Parked", CLOSED: "Closed"}
#: Back on Today's choices (decision 757): Later's, then Other…, a day typed.
BACK = later.CHOICES
OTHER = "other"
#: The next step's states (decision 761): something not yet done, or begun.
NOT_STARTED = "Not started"
NEXT_STATES: tuple[tuple[str, str, str], ...] = (
    (NOT_STARTED, "Not started", "Nothing done on it yet"),
    (IN_PROGRESS, "In progress", "Started"),
    (WAITING, "Waiting on a reply", "In progress, with a wait on someone"),
)
NEXT_STATE = {NOT_STARTED: "Not started", IN_PROGRESS: "In progress", WAITING: "In progress"}
#: What Enter says to Waiting on a reply with nobody in Waiting on.
NOBODY = "Who are you waiting on? Type a name from People, or pick another state."
#: The same for a meeting that ended while the window was open, or whose time isn't known (release 5.345, decision 1772).
MEETING_OVER = "The meeting is over, so there's nothing to wait for: pick another state, or name who you're waiting on."


@dataclass(frozen=True)
class Email:
    """The draft the window is for, as DocRepo could read it: its subject and conversation index (Outlook's guard allows
    both), its place in Drafts, whether it's an inline reply in the reading pane, and, from its copy read without Outlook,
    its To line and what it answers."""

    subject: str
    index: str = ""
    entry_id: str = ""
    store_id: str = ""
    inline: bool = False
    to: str = ""
    in_reply_to: str = ""
    refs: str = ""
    message_id: str = ""


def task_for(m: Model, email: Email) -> tuple[str | None, str]:
    """The task an email is for (decision 585), by K8's rule as the capture window fills its picker: its conversation, or
    the email it answers. With the words that say how; (None, "") when nothing says."""
    item = EmailItem(subject=email.subject, sender="", sent="", to=email.to, body="", conversation_index=email.index,
                     message_id=email.message_id, in_reply_to=email.in_reply_to, refs=email.refs)
    pick = conversations.pick_emails(m, [item])
    t = m.tasks.get(pick.task or "")
    if t is None or t.discarded or t.state == "Closed":
        return None, ""
    return t.id, "from conversation"


def people_in(m: Model, to: str, me: str | None) -> list[str]:
    """Waiting on, from an email's To line (decision 587): each active person in People whose address, or whole name, is
    in it, in the order they're written there; never the owner."""
    text = to.casefold()
    found: list[tuple[int, str]] = []
    for p in m.people.values():
        if p.id == me or p.status != "active":
            continue
        for needle in (p.email or "", p.name):
            at = text.find(needle.casefold()) if needle else -1
            if at >= 0:
                found.append((at, p.id))
                break
    return [p for _, p in sorted(found)]


def is_draft(t: TMail, kept: Mapping[int, sent_watch.Draft], email: Email) -> bool:
    """Whether T-mail ``t`` is this very draft (release 5.296, RQ7), by either of two tests and nothing looser: its whole
    conversation index is the draft's (one with a key), or its kept draft (``sent_watch.keep_draft``) is this one by its
    EntryID, and by its StoreID when both have one."""
    hexed = conversations.clean_hex(email.index)
    if conversations.key(hexed) and conversations.clean_hex(t.conversation_index) == hexed:
        return True
    d = kept.get(t.id)
    return (d is not None and bool(email.entry_id) and d.entry_id == email.entry_id
            and (not d.store_id or not email.store_id or d.store_id == email.store_id))


def _may_be(t: TMail, kept: Mapping[int, sent_watch.Draft], email: Email) -> bool:
    """Whether the T-mail a window names may be this draft (release 5.296, RQ7): it is (``is_draft``), or the draft's
    index is of its conversation (a reply's index read again), or it has neither an index nor a kept draft to say."""
    if is_draft(t, kept, email):
        return True
    own = conversations.key(t.conversation_index)
    if own:
        return own == conversations.key(email.index)
    return t.id not in kept


def _waiting(conn: sqlite3.Connection, m: Model, at: datetime) -> tuple[list[TMail], dict[int, sent_watch.Draft]]:
    """The T-mails Log progress may take over (release 5.296, RQ7): each still waiting for its sent copy
    (``sent_watch.waiting``: not captured, opened in the last 14 days, its task still there), of a kind in ``TAKES_OVER``,
    oldest first as the watch matches them; and the drafts kept."""
    kept = sent_watch.drafts(conn)
    return [t for t in sent_watch.waiting(m, at, kept) if t.kind in TAKES_OVER], kept


def _named(m: Model, at: datetime, task_id: str, given: int) -> TMail | None:
    """The T-mail a window names, when it's one Log progress may take over on ``task_id`` (release 5.296, RQ7): on it, of
    a kind in ``TAKES_OVER``, not captured, opened in the last 14 days. Unlike ``_waiting`` it needn't be known to the
    watch yet: one with neither an index nor a kept draft is looked for once it's taken over, with the draft's."""
    t = next((x for x in m.t_mails if x.id == given), None)
    since = waits.stamp_of(at - timedelta(days=conversations.WAIT_DAYS))
    if t is None or t.task != task_id or t.kind not in TAKES_OVER or t.capture or t.opened < since:
        return None
    return t


def draft_t_mail(conn: sqlite3.Connection, m: Model, email: Email, at: datetime) -> TMail | None:
    """The waiting T-mail, on any task, that is this very draft (``is_draft``), oldest first; None when there's none.
    Log progress from the hotkey takes its task when the draft's conversation names none (release 5.296, RQ7): a new
    email Outlook wouldn't let DocRepo tag has no conversation to go by, only its draft."""
    found, kept = _waiting(conn, m, at)
    return next((t for t in found if is_draft(t, kept, email)), None)


def t_mail_for(conn: sqlite3.Connection, m: Model, task_id: str, email: Email, at: datetime, given: int | None = None) -> TMail | None:
    """The T-mail DocRepo already keeps for this draft, for Log progress on ``task_id`` to take over rather than keep a
    second (release 5.296, RQ7). First ``given`` (the T-mail a window opened the email as), when it's on this task, not
    captured, opened in the last 14 days (``_named``), and may be this draft (``_may_be``). Else one still waiting for
    its sent copy, of a kind in ``TAKES_OVER`` (``_waiting``), that is this draft (``is_draft``): this task's first, else
    another task's, by the same two tests and nothing looser, which the caller moves to ``task_id``: the owner's choice
    of task wins, one email, one T-mail. None when there's none, and a new T-mail is kept."""
    found, kept = _waiting(conn, m, at)
    mine = [t for t in found if t.task == task_id]
    named = _named(m, at, task_id, given) if given is not None else None
    if named is not None and _may_be(named, kept, email):
        return named
    return next((t for t in mine if is_draft(t, kept, email)), None) or next((t for t in found if is_draft(t, kept, email)), None)


def email_of_item(item: EmailItem) -> Email:
    """An email DocRepo has read whole (attached, decision 759, or dropped) as ``task_for`` and ``t_mail_for`` read one."""
    return Email(item.subject, item.conversation_index, item.entry_id, item.store_id, False, item.to, item.in_reply_to,
                 item.refs, item.message_id)


def _sent_t_mail(conn: sqlite3.Connection, m: Model, task_id: str, item: EmailItem, holder: str, at: datetime) -> int | None:
    """The T-mail of an email the owner has sent already, dropped on ``task_id`` and held by the capture ``holder`` (release
    5.334, decision 1639): one email, one T-mail. First one of this task's whose sent copy is ``holder``'s email; it becomes
    kind ``progress``, its time as it was. Then one still waiting for this email's copy (``t_mail_for``), which stops
    waiting: this is its copy. Else a new one. None when the email has no conversation, as nothing could follow it."""
    index = conversations.clean_hex(item.conversation_index)
    found = next((t for t in m.t_mails if t.task == task_id and t.capture == holder and conversations.clean_hex(t.conversation_index) == index), None)
    if found is not None:
        conn.execute("UPDATE t_mails SET kind = ? WHERE id = ?", (KIND, found.id))
        return found.id
    stamp = waits.stamp_of(at)
    waiting = t_mail_for(conn, m, task_id, email_of_item(item), at)
    if waiting is not None:
        conversations.take_over(conn, waiting.id, KIND, stamp, item.conversation_index, task=task_id if waiting.task != task_id else None)
        sent_watch.drop_draft(conn, waiting.id)
        kept: int | None = waiting.id
    else:
        kept = conversations.record_t_mail(conn, task_id, KIND, stamp, item.conversation_index)
    if kept is not None:
        conn.execute("UPDATE t_mails SET capture = ? WHERE id = ?", (holder, kept))
    return kept


class NotAllKept(SaveError):
    """The Update was kept and what comes after it wasn't (decision 754): ``capture`` is the Update, for ``kept`` on the
    next try."""

    def __init__(self, message: str, capture: str, task: str = "") -> None:
        super().__init__(message, "content")
        self.capture = capture
        #: The task the Update is on: the one + Make made, for the next try (release 5.345, decision 1776).
        self.task = task


@dataclass(frozen=True)
class MakeTask:
    """The task to make and log on, a meeting's **+ Make** row (release 5.345, decision 1776): its title, and what it goes
    under, None for the top level."""

    title: str
    parent: str | None = None


@dataclass(frozen=True)
class Logged:
    """What Enter kept: the Update capture, the T-mail, the wait, the task's state and Reminder after, and whether its Today
    item closed as Done (release 5.155, decision 697)."""

    task: str
    capture: str
    t_mail: int | None
    wait: int | None
    state: str
    reminder: str | None
    follow_up: str | None
    done_today: bool = False
    #: The day it comes back on Today (release 5.166, decision 757), or None.
    back: str | None = None
    #: Whether a dropped email was on the task already, so only the line was kept (release 5.334, decision 1638).
    already: bool = False
    #: Whether the wait is on a meeting (release 5.345, decision 1755), how its subject's link came out (``meetings.Linking``;
    #: None for no meeting), and the title of the task made for it, "" when none was.
    on_meeting: bool = False
    linking: meetings.Linking | None = None
    made: str = ""


def _make(conn: sqlite3.Connection, settings: Settings, m: Model, make: MakeTask, at: datetime) -> str:
    """The task a meeting is logged on, made as an item box's chain makes one (``save._save_chain``, decision 1305): a title
    and what it goes under, nothing else."""
    title = " ".join(make.title.split())
    if not title:
        raise SaveError("Name the task to make.", "task")
    above = m.tasks.get(make.parent) if make.parent else None
    if make.parent and (above is None or above.discarded):
        raise SaveError("What it goes under is gone: pick another, or Top level.", "task")
    return tasks.create_task(conn, settings, title=title, at=at, created_by=LABEL, parents=[above.id] if above else [],
                             **kinds.making_values(kinds.TASK))


def log_progress(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, *, task_id: str, line: str,
                 on: Sequence[str], follow_up: date | None, at: datetime, email: Email | None = None, choice: str = "",
                 state: str | None = None, done_today: bool = False, kept: str | None = None, back: date | None = None,
                 attached: EmailItem | None = None, t_mail: int | None = None, dropped: bool = False, own: bool = False,
                 meeting: Meeting | None = None, remind: date | None = None, make: MakeTask | None = None) -> Logged:
    """Keep one Log progress (decisions 586 to 592). Raises SaveError, keeping nothing, when the task is gone or closed,
    the line is empty, or it's to wait with nobody named.

    ``state`` (release 5.155, decision 695) is one of ``STATES``' keys: Waiting starts a wait on ``on``; the others start
    none and leave ``on`` and ``follow_up`` aside; Parked and Closed set the task's state, Closed the task alone (696). None
    is 5.139's rule: Waiting when ``on`` names someone in People, else In progress; Not started or Parked is made In
    progress either way. ``done_today`` (decision 697) closes the task's Today item as Done, as the side panel's Done for
    today does, with no Update opened; Closed closes it too. A task not on Today has nothing to close.

    ``kept`` (release 5.164, decision 754) is the Update capture an earlier try kept before the rest failed
    (``NotAllKept``): this try keeps the rest only, with no second Update. Any other error (a busy database) is raised as
    it is, with nothing kept when it comes from the Update.

    ``back`` (release 5.166, decision 757) is the day the task comes back on Today, whatever the state but Closed: its
    Reminder is set to it, and its Today item closes as Done now; with a wait it's the follow-up, in place of
    ``follow_up``, which is 5.139's (a wait's follow-up, leaving Today as it is). ``attached`` (decision 759) is an email
    kept on the Update capture.

    ``t_mail`` (release 5.296, RQ7) is the T-mail DocRepo opened ``email`` as, when the caller knows it; it's taken only
    when it may be this draft (``t_mail_for``). With ``email``, a T-mail DocRepo keeps for the same draft (that one, or one
    found by the draft's whole index or its place in Outlook) is taken over (``conversations.take_over``) rather than a
    second kept: one email, one T-mail, so its sent copy is captured once. One of another task's is moved to ``task_id``,
    the owner's choice of task; a wait of that task's that names it (an Ask for an update's) stays there as it was, open,
    naming it still, and ends as any wait there does: by a reply filed on that task, Got it, or another log there. The lookup and
    the takeover are inside the transaction, so a failure in either keeps nothing but the Update and the T-mail is left
    as it was.

    ``dropped`` (release 5.334, decision 1638): ``attached`` was dropped on a task on Today, and isn't kept a second time
    when a capture on the task holds it. ``own`` (1639): the owner sent it, so it's kept as a T-mail too (``_sent_t_mail``).

    ``meeting`` (release 5.345, the design workspace's ``docs/mods/log-invite-plan.md``) is the invite, or the meeting dropped,
    this logs. With ``state`` Waiting and nobody in ``on``, the wait is on it (decision 1755): its follow-up is the meeting's
    day, and ``remind`` an earlier day for the task to come back first (1770). ``back`` then only takes it off Today now. One
    today leaves it on Today (1772); one that's over, or with no time, can't be waited on. Its subject is linked to the task,
    unless the link is another open item's or a person's (1777). ``make`` (1776) makes the task first, in the Update's own
    transaction, so a failure there leaves neither."""
    line = " ".join(line.split())
    making = make is not None and not kept
    with transaction(conn) if making else nullcontext():  # the Update's save joins it, as it joins a chain's: both kept, or neither
        if making and make is not None:
            task_id = _make(conn, settings, Model(conn), make, at)
        m = Model(conn)
        t = m.tasks.get(task_id)
        if t is None or t.discarded:
            raise SaveError("Pick a task first: type # or a few words.", "task")
        if t.collection:  # release 5.167, decision 780: a collection isn't work, so there's no progress to log on it
            raise SaveError(f"{t.title} is a collection, not a task: pick one of its tasks.", "task")
        if t.state == "Closed" and not kept:  # on a second try, Closed may be the Update's own doing
            raise SaveError(f"{t.title} is closed. Reopen it, or pick another task.", "task")
        if not line:
            raise SaveError("Say in a line what you sent or asked.", "content")
        people = [p for p in dict.fromkeys(on) if p in m.people]
        if state is None:
            state = WAITING if people else IN_PROGRESS
        if state not in TASK_STATE:
            raise ValueError(f"Not a Log progress state: {state!r}.")
        if state != WAITING:
            people = []
        # The wait is on the meeting (release 5.345, decision 1755) when nobody's named and it can still be waited on (1772).
        meets = meeting if meeting is not None and state == WAITING and not people and meeting.can_wait(at) else None
        if state == WAITING and not people and meets is None:
            raise SaveError(NOBODY if meeting is None else MEETING_OVER, "who")
        leaves = back is not None and state != CLOSED  # Back on Today (decision 757)
        day = back if leaves else follow_up if people else None
        if meets is not None:
            day = remind or meets.day
        update: dict[str, object] = {"current_status": line}
        if t.state != TASK_STATE[state]:  # Not started or Parked made In progress (decision 589); or Parked, or Closed
            update["state"] = TASK_STATE[state]
        # Since release 5.235 (decision 1038) the Update's own Closed takes the task off Today as it saves, so whether it was on
        # Today is noted first: Closed then still says it closed its Today item (``Logged.done_today``, the workspace's words).
        had_today = any(a.subject == task_id for a in m.today_items())
        stays = meets is not None and meets.day == at.date() and had_today  # a meeting today leaves it there (decision 1772)

        if kept:  # the Reminder the first try's Update set isn't the task's own (release 5.345)
            m = _before(m, task_id, kept)

        def wanted(now: Model) -> str | None:
            """The task's Reminder with this log's day."""
            return waits.reminder_for(now, task_id, None if stays else day) if people or meets is not None else day.isoformat() if day else None

        if day is not None:  # a wait's follow-up keeps an earlier reminder of the task's own (588); Back alone sets it (757)
            reminder = wanted(m)
            if reminder != t.reminder:
                update["reminder"] = reminder
        msg_file = attached.msg_bytes if meeting is not None and attached is not None else None  # a dropped meeting, never an email
        held = email_drop.held_on(conn, m, attached, task_id, besides=kept) if dropped and attached is not None and not msg_file else None
        if kept:
            capture = kept
        else:
            files = ([msg_meeting.file_row(meeting, msg_file)] if meeting is not None and msg_file else
                     email_rows(attached, LinkRules.of(settings)) if attached is not None and held is None else [])
            result = save_capture(conn, data_root, fs, settings,
                                  CaptureDraft(content=line, task=task_id, types={"update"}, update=update, files=files), at)
            capture = result.capture_id or ""
    stamp = waits.stamp_of(at)
    given, t_mail, wait = t_mail, None, None
    linked: meetings.Linking | None = None
    closed_today = False
    try:
        with transaction(conn):  # the rest, all or nothing (decision 754)
            if email is not None:
                # the T-mail DocRepo opened this draft as, found inside the transaction so a failure keeps nothing more:
                # one email, one T-mail (release 5.296, RQ7), moved here from another task when it was there
                taken = t_mail_for(conn, m, task_id, email, at, given)
                if taken is not None:
                    conversations.take_over(conn, taken.id, KIND, stamp, email.index, task=task_id if taken.task != task_id else None)
                    t_mail = taken.id
                else:
                    t_mail = conversations.record_t_mail(conn, task_id, KIND, stamp, email.index, untagged=True)
                if t_mail is not None:  # every email, whatever its index, with no place too (release 5.237, decision 1042)
                    sent_watch.keep_draft(conn, t_mail, email.entry_id, email.store_id, email.subject)
            elif own and attached is not None:  # sent already, by the owner (release 5.334, decision 1639)
                t_mail = _sent_t_mail(conn, m, task_id, attached, held or capture, at)
            if people:
                wait = waits.start(conn, m, task_id, at=stamp, line=line, on=people, follow_up=day, via=capture or LABEL, t_mail=t_mail,
                                   capture=capture or None)
            elif meets is not None and meets.day is not None:  # on the meeting (release 5.345, decision 1755)
                wait = waits.start(conn, m, task_id, at=stamp, line=line, on=[], follow_up=meets.day, via=capture or LABEL,
                                   capture=capture or None, meeting=meets.subject, meeting_at=meets.at, remind=remind)
            if meeting is not None:  # whatever the state: once it's on the calendar it shows as this task's (decision 1777)
                linked = meetings.link_subject(conn, m, meeting.subject, task_id, at, over_closed=True)
            # Kept on the Update, the email may have ended the task's last wait as a reply, and with it a reminder on the very
            # day picked here, a wait's follow-up or Back on Today: it's put back (release 5.334). Read as it stands now. A
            # second try keeps no Update to set it, and may have another day than the first's, or none (release 5.345).
            if kept or (attached is not None and day is not None):
                first = wanted(m) if day is not None else m.task(task_id).reminder
                if Model(conn).task(task_id).reminder != first:
                    tasks.update_task(conn, settings, task_id, at=at, via=capture or LABEL, reminder=first)
            if choice in dict(FOLLOW_UPS) and people:
                set_state(conn, LAST_KEY, choice)
            # The owner has put it down (release 5.327, decision 1610): waiting, parked, back on a later day, done for today
            # or closed. In progress that stays on Today is still being worked on.
            if (done_today or leaves or state in (WAITING, PARKED, CLOSED)) and task_id in current.stored(conn):
                current.put_down(conn, task_id)  # since release 5.219 that task alone leaves Now, the next first if it was (950)
            if done_today or state == CLOSED or leaves:  # under Done today, where Back on Today puts it back (697, 757)
                now = Model(conn)
                item = next((a for a in now.today_items() if a.subject == task_id), None)
                if item is not None:
                    edits.close_today_item(conn, data_root, fs, item.id, "Done", at, now)
                    closed_today = True
                elif state == CLOSED and had_today:  # the Update's Closed closed it already (decision 1038)
                    closed_today = True
    except Exception as e:  # noqa: BLE001 - whatever it was, the Update is kept and the rest isn't: said, and tried again
        log.warning("Log progress on %s: capture %s kept, the rest rolled back (%s)", task_id, capture, type(e).__name__)
        raise NotAllKept(f"The update was kept. {_missing(people, email, done_today or state == CLOSED or leaves, meets is not None)}: press Enter to try again.",
                         capture, task_id) from e
    after = Model(conn).task(task_id)
    log.info("Log progress on %s: %s, capture %s, T-mail %s, wait %s, Today item closed %s", task_id, state, capture, t_mail, wait,
             closed_today)
    return Logged(task_id, capture, t_mail, wait, after.state, after.reminder, day.isoformat() if day and people else None, closed_today,
                  day.isoformat() if leaves and day else None, already=held is not None, on_meeting=meets is not None, linking=linked,
                  made=t.title if making else "")


def _before(m: Model, task_id: str, kept: str) -> Model:
    """The Model with the task's Reminder as it was before an earlier try's Update, ``kept``, set it (release 5.345), so this try
    works its own day out, and its wait keeps the task's own later reminder. As it is when that Update set none (Closed ended
    a wait and took its reminder away), or it has been changed since."""
    t = m.task(task_id)
    set_by = next((e for e in m.status_log_of(task_id) if e.via == kept and e.field == "Reminder"), None)
    if set_by is None or not t.reminder or set_by.to_value != t.reminder:
        return m
    was = set_by.from_value if set_by.from_value not in ("", "None") else None
    out = copy.copy(m)
    out.tasks = {**m.tasks, task_id: replace(t, reminder=was)}
    return out


def back_day(choice: str, today: date, workdays: Collection[int]) -> date | None:
    """The day a Back on Today choice brings the task back (decision 757), as Later's (``later.later_day``); None for
    any other key."""
    return later.later_day(choice, today, workdays) if choice in dict(BACK) else None


@dataclass(frozen=True)
class Next:
    """What Log, then next… kept (decision 761): the new task, its wait, whether it's on Today, and its Reminder."""

    task: str
    wait: int | None
    on_today: bool
    reminder: str | None


def log_next(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, *, parent: str | None, title: str,
             state: str, on: Sequence[str], at: datetime, today: bool = True, back: date | None = None, choice: str = "") -> Next:
    """The next step (release 5.166, decision 761): a new task under ``parent`` (None: a top-level task), named ``title``,
    in ``state`` (``NEXT_STATES``: Waiting starts a wait on ``on``), with no Update, since nothing has been done on it.
    ``today`` puts it on Today; ``back`` instead sets its Reminder to that day, which puts it on Today then (decision 415),
    and is a wait's follow-up too. Raises SaveError, making nothing, when the title is empty, the parent is gone or
    closed, or it's to wait with nobody named."""
    title = " ".join(title.split())
    m = Model(conn)
    if not title:
        raise SaveError("Name the next step in a line.", "content")
    if parent is not None:
        p = m.tasks.get(parent)
        if p is None or p.discarded or p.state == "Closed":
            raise SaveError("The task to put it under is gone or closed: pick another.", "task")
    if state not in NEXT_STATE:
        raise ValueError(f"Not a next step's state: {state!r}.")
    people = [x for x in dict.fromkeys(on) if x in m.people] if state == WAITING else []
    if state == WAITING and not people:
        raise SaveError(NOBODY, "who")
    reminder = back.isoformat() if back is not None else None
    put = today and back is None
    stamp = waits.stamp_of(at)
    with transaction(conn):
        task = tasks.create_task(conn, settings, title=title, at=at, created_by=LABEL, parents=[parent] if parent else [],
                                 state=NEXT_STATE[state], reminder=reminder)
        if put:
            agenda.add_item(conn, subject=task, target=TODAY, note="", added=stamp, added_by=LABEL)
        wait = None
        if people:
            wait = waits.start(conn, Model(conn), task, at=stamp, line=title, on=people, follow_up=back, via=LABEL)
            if choice in dict(BACK):
                set_state(conn, LAST_KEY, choice)
    problems: list[str] = []
    edits.write_touched_pages(conn, data_root, fs, at, problems, [task, *([parent] if parent else [])], m)
    log.info("Log progress, next step: %s under %s, %s, on Today %s, wait %s", task, parent or "(top level)", state, put, wait)
    return Next(task, wait, put, reminder)


def _missing(people: list[str], email: Email | None, today: bool, meets: bool = False) -> str:
    """What ``NotAllKept`` says wasn't kept: the first of what there was to keep after the Update."""
    if people or meets:
        return "The wait wasn't started"
    if email is not None:
        return "The email wasn't kept with it"
    return "Its Today item wasn't closed" if today else "The rest wasn't kept"


def sending(conn: sqlite3.Connection, done: Logged, subject: str, at: datetime) -> None:
    """Just before Log progress sends the draft (decision 751): a kept draft is marked as sent by DocRepo, so nothing of
    DocRepo's fetches it again on its way out. Since release 5.237 (decision 1042) every email's draft is kept, so every
    one is marked."""
    if done.t_mail is not None:
        sent_watch.sent_by_docrepo(conn, done.t_mail, subject, at)


def not_sent(conn: sqlite3.Connection, done: Logged) -> None:
    """Outlook refused the send: the draft is watched as before, for the owner to send."""
    if done.t_mail is not None:
        sent_watch.not_sent(conn, done.t_mail)


def got_it(conn: sqlite3.Connection, settings: Settings, task_id: str, at: datetime) -> bool:
    """Got it (decision 581): the task's wait ends by the owner's word, and the reminder it set goes with it. False when
    the task isn't waiting."""
    m = Model(conn)
    w = waits.current(m, task_id)
    if w is None:
        return False
    back = waits.end(conn, m, w, waits.stamp_of(at), waits.GOT_IT, waits.GOT_IT_VIA)
    if back is not None:
        tasks.update_task(conn, settings, task_id, at=at, via=waits.GOT_IT_VIA, reminder=back or None)
    return True


def replies_landed(conn: sqlite3.Connection, settings: Settings, capture_ids: list[str], at: datetime, via: str) -> list[str]:
    """After captures land on tasks: the waits they answer end (decision 581), each taking away the reminder it set.
    Returns the tasks whose wait ended."""
    ended = waits.ended_by_captures(conn, capture_ids, waits.stamp_of(at), via)
    for task, back in ended:
        if back is not None:
            tasks.update_task(conn, settings, task, at=at, via=via, reminder=back or None)
    return [task for task, _ in ended]
