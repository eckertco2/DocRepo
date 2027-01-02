"""A read-only snapshot of docs.db, and the questions DocRepo asks of it.

The generated pages, the lists and the capacity report all read from a ``Model``.
It loads every table at once, which is quick at DocRepo's scale (hundreds of
tasks), and keeps the rules in one place. The rules are ported from the mockup's
``model.js``. Changes are made by the write modules (``tasks``, ``people``,
``agenda``, ``captures``), never through a Model.
"""
from __future__ import annotations

import dataclasses
import os
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from docrepo.dates import long_date, to_date
from docrepo.links import is_folder, is_link
from docrepo.kinds import is_occurrence, is_work
from docrepo.schedule import due_of, held_on, start_of, windows
from docrepo.tagged import load as tagged_load

TYPE_NAMES = {"note": "Note", "new_task": "New task", "update": "Update"}


@dataclass
class Task:
    id: str
    title: str
    state: str
    closed: str | None
    urgent: bool
    meeting: bool
    recurrence: str | None
    repeat_until: str | None
    start: str | None
    due: str | None
    deadline: str | None
    deadline_desc: str | None
    reminder: str | None
    lead_hours: float | None
    assignee_hours: float | None
    inherit_labels: bool
    description: str
    current_status: str
    created: str
    created_by: str
    #: When it was discarded, and why (mods log round 1, M0021). A discarded task is hidden, never deleted.
    discarded: str | None = None
    discard_reason: str | None = None
    #: A plant event (mods log round 2, M0028): an outage or turnaround, drawn as a band across the timeline.
    plant_event: bool = False
    #: Its priority (mods log round 2, M0029, M0030, release 5.23): a bucket (``priorities.BUCKETS``) and its place in it.
    priority: str | None = None
    priority_rank: int | None = None
    #: Whether new captures went under a heading for their day on its notes page (release 5.25, decision 119). Unread
    #: since release 5.69, when they always do (``uses_day_headings``); kept so docs.db needs no change.
    day_headings: bool | None = None
    #: Release 5.46 (decisions 189 to 191): its length in days, kept when its dates move, whether those days run through
    #: weekends, and each role's hours a day. With a rate, ``lead_hours`` or ``assignee_hours`` is the total worked out from it.
    duration: int | None = None
    #: Release 5.117 (decision 416): how its reminder repeats (``repeats``' rule), and the last day it may come round.
    reminder_repeat: str | None = None
    reminder_until: str | None = None
    #: Release 5.128 (the weekly review, decisions 498 and 499): when it was last marked reviewed (a stored time), and its own
    #: review interval in weeks, 1, 2 or 4, or 0 for never; None follows Settings for a project and means none for a subtask.
    reviewed: str | None = None
    review_every: int | None = None
    calendar_days: bool = False
    lead_per_day: float | None = None
    assignee_per_day: float | None = None
    #: Release 5.49 (decision 260): each role's hours a week, instead of a day. A role has one rate at most.
    lead_per_week: float | None = None
    assignee_per_week: float | None = None
    #: Release 5.167 (decisions 774 and 775): a collection, a container in the task tree that isn't work. Its other fields
    #: stay as they were, unseen, so Make it a task brings them back. A task's kind is worked out (``docrepo.kinds``).
    collection: bool = False
    #: Release 5.220 (the design workspace's docs/mods/project-plan.md, decisions 971 and 994): a project, a task marked as the
    #: hub for the work under it. A routine, a meeting or a collection keeps its mark unseen (``kinds.is_project``).
    project: bool = False
    leads: list[str] = field(default_factory=list)
    assignees: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    #: Its reference fields (M0034), named in Settings, such as a change record's number: {name: value}.
    references: dict[str, str] = field(default_factory=dict)
    #: Release 5.47 (decision 196): each person's Involvement where it isn't 100: {(role, person): percent}, role being "lead" or "assignee".
    involvement: dict[tuple[str, str], int] = field(default_factory=dict)
    #: Release 5.50 (decision 245): its Start or Due set from another date: {"start": Tie, "due": Tie}.
    ties: dict[str, Tie] = field(default_factory=dict)

    def rate_of(self, role: str) -> tuple[float, str] | None:
        """A role's rate and what it's per, ``(6.0, "day")`` or ``(3.0, "week")``, or None when its hours are a total."""
        day, week = (self.lead_per_day, self.lead_per_week) if role == "lead" else (self.assignee_per_day, self.assignee_per_week)
        return (day, "day") if day is not None else (week, "week") if week is not None else None

    def share(self, role: str, person: str) -> int:
        """How much of a role's hours land on one person: their Involvement, 100 by default."""
        return self.involvement.get((role, person), 100)


@dataclass(frozen=True)
class Tie:
    """A date set from another date (release 5.50, decision 245): ``amount`` workdays or weeks, ``direction`` "before" or "after",
    the ``point``, "start" or "end", of task ``source``, or of its key date ``key_date``."""

    source: str
    point: str = "end"
    amount: int = 0
    unit: str = "workdays"
    direction: str = "after"
    key_date: int | None = None


@dataclass(frozen=True)
class TemplateOrigin:
    """Where a task made from a template came from (release 5.44, decision 180): the row, and the titles from the template's
    top row, which names it, down to that row. Only this reaches the Model: a template is never a Task."""

    row: int
    tree: str
    path: tuple[str, ...]
    discarded: bool = False

    @property
    def template(self) -> str:
        """The template's name: its top row's title."""
        return self.path[0]

    def words(self) -> str:
        """As Task.md says it: "Product trial, Trial execution window", or the template's name for its top row."""
        return self.path[0] if len(self.path) == 1 else f"{self.path[0]}, {self.path[-1]}"


@dataclass
class KeyDate:
    """A key date on a task (release 5.31, the key dates plan): a start, an end or both (YYYY-MM-DD), a description, and
    whether it's a plant activity (a plant event of its own), a hard deadline, or done (the day it was ticked)."""

    id: int
    task: str
    start: str | None
    end: str | None
    description: str = ""
    plant: bool = False
    deadline: bool = False
    done: str | None = None
    pos: int = 0


@dataclass
class Person:
    id: str
    name: str
    hours: float | None
    status: str
    added_note: str | None
    aliases: list[str] = field(default_factory=list)
    #: Release 5.9 (mods log round 2, M0031, M0033, M0038): an email address DocRepo only keeps, one group, and a role.
    email: str | None = None
    group: str | None = None
    role: str | None = None


@dataclass
class Label:
    id: int
    name: str
    status: str
    keywords: list[str] = field(default_factory=list)
    #: The label it's under (mods log round 2, M0051): one level, so a parent label is a heading with sublabels.
    parent: int | None = None


@dataclass
class CaptureDocument:
    document: str
    save_a_copy: bool
    extract: bool


@dataclass
class CaptureEmail:
    """One of a capture's emails (round 7's item 93, release 5.74): its .msg file, its subject, sender and sent time, and the
    description typed on its row. Emails captured before release 5.74 have none."""

    pos: int
    file: str | None
    subject: str
    sender: str
    sent: str
    description: str | None
    #: Outlook's identifiers, read from its .msg (the knowledge base's stage K8, release 5.101): the conversation's key (the
    #: GUID in its conversation index, ``docrepo.conversations``), the whole index as hex, and its Message-ID. Where Outlook
    #: keeps it (EntryID and StoreID, since release 5.93), to mark it or reply to it. "" for one not known.
    conversation: str = ""
    conversation_index: str = ""
    message_id: str = ""
    entry_id: str = ""
    store_id: str = ""
    #: Its In-Reply-To and References headers (release 5.122): a reply joins the conversation of the email it names,
    #: on the task page's Email conversations (``docrepo.email_conversations``).
    in_reply_to: str = ""
    refs: str = ""


@dataclass(frozen=True)
class TMail:
    """An email DocRepo opened from a task (the knowledge base's stage K8; made from release B on): new, or a reply to one
    of a capture's emails. Its conversation follows the task from the moment it's opened, and once it's sent, ``capture``
    is the capture its sent copy became (release C)."""

    id: int
    task: str
    kind: str  # "new", "reply", "ask" (Ask for an update, release 5.125) or "report" (a progress report on one task, emailed, release 5.294)
    reply_capture: str | None
    reply_pos: int | None
    opened: str
    conversation: str
    conversation_index: str
    capture: str | None


@dataclass(frozen=True)
class Wait:
    """A wait (release 5.139, ``docrepo.waits``): the owner waits for an answer from ``on`` (person IDs) on a task, since a
    stamp, until it ends. The line that started it, its email (a T-mail) and Update capture if any, the day its follow-up
    was set for, the task's own later reminder it keeps, and how it ended: reply, got it or logged again.

    Since release 5.345 (decision 1755) it may be on a meeting instead of people: ``meeting_at`` is its start
    ("2027-01-14 10:00", or only the day when it's all day), ``meeting`` its subject ("" for none), ``follow_up`` its day and
    ``remind`` the earlier day picked for the reminder, None when that's the meeting's day."""

    id: int
    task: str
    since: str
    line: str
    on: tuple[str, ...]
    t_mail: int | None
    capture: str | None
    follow_up: str | None
    reminder_before: str | None
    ended: str | None
    ended_by: str | None
    meeting: str | None = None
    meeting_at: str | None = None
    remind: str | None = None

    @property
    def on_meeting(self) -> bool:
        """Whether it's on a meeting rather than people (decision 1755)."""
        return bool(self.meeting_at)

    def come(self, today: date) -> bool:
        """Whether its follow-up day, or its meeting's day, has come."""
        return bool(self.follow_up) and str(self.follow_up) <= today.isoformat()

    def late(self, today: date) -> bool:
        """Whether it's late: from its follow-up day on; one on a meeting only once that day is over (decision 1759)."""
        return self.come(today) and not (self.on_meeting and self.follow_up == today.isoformat())


@dataclass
class Capture:
    id: str
    saved: str
    source: str
    task: str | None
    types: list[str]
    created_task: str | None
    filed_to: str | None
    filed: str | None
    title: str
    summary: str | None
    summary_type: str | None
    edited: str | None
    #: When it was discarded, and why. A discarded capture leaves its task's logs, the views and search; its folder stays.
    discarded: str | None = None
    discard_reason: str | None = None
    #: Email layer 0's line (mods log round 1, M0024): what it kept from the email and what it left out.
    email_layer_0: str | None = None
    #: Whether its content text in capture.md is markup (mods log round 2, M0045; ``docrepo.markup``), not plain text.
    formatted: bool = False
    #: Items and meeting notes (mods log round 2, M0048 phase 2, M0052; release 5.8): the notes an item came from, what
    #: it is (task, note, update or decision; "notes" for a meeting's notes), and the meeting the notes made.
    from_notes: str | None = None
    item: str | None = None
    meeting: str | None = None
    #: Made on a notes page (release 5.27): a picture pasted there, or a file dropped there.
    page_made: bool = False
    documents: list[CaptureDocument] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)
    emails: list[CaptureEmail] = field(default_factory=list)

    def has(self, capture_type: str) -> bool:
        """True when the capture is of this capture type."""
        return capture_type in self.types

    @property
    def document_ids(self) -> list[str]:
        """The IDs of the capture's documents, in order."""
        return [d.document for d in self.documents]


@dataclass
class Document:
    id: str
    name: str
    description: str | None
    original: str | None
    capture: str | None
    status: str
    checked: str | None
    text_status: str | None = None  # ok, partial, none or error
    text_chars: int | None = None
    text_note: str | None = None
    size: int | None = None
    modified: str | None = None
    sha256: str | None = None
    own_name: str = ""  # the name the owner gave a link with Rename… (release 5.270, decision 1324); "" when none


@dataclass
class Version:
    id: int
    document: str
    at: str
    difference: str
    summary: str | None
    summary_type: str | None


@dataclass
class SavedCopy:
    id: int
    task: str
    name: str
    document: str
    from_capture: str | None
    replaced: str | None
    old: bool


@dataclass
class AgendaItem:
    id: int
    subject: str | None
    target: str
    note: str
    added: str
    added_by: str
    closed: str | None
    how: str | None
    closed_by: str | None
    #: Its place in its list, 1 at the top (schema 29, release 5.148, decision 647): None until Today's items are put in an
    #: order of the owner's.
    pos: int | None = None


@dataclass(frozen=True)
class StatusEntry:
    """One line of a task's status log. A value of None shows as "None"."""

    task: str
    at: str
    field: str
    from_value: str | None
    to_value: str | None
    via: str
    target: str | None = None


@dataclass(frozen=True)
class RawEntry:
    """One raw text log entry: a capture, or a document version."""

    at: str
    capture: Capture | None = None
    version: Version | None = None


@dataclass(frozen=True)
class Summary:
    task: str
    at: str
    type: str | None
    text: str
    via: str


@dataclass(frozen=True)
class FileEntry:
    #: Saved file, Old version, Linked file, Link, Folder or Email attachment (release 5.145, decision 631: a saved file
    #: was a "Saved copy" and a linked file a "Tracked original"; the records are the same).
    kind: str
    name: str
    document: str
    task: str


#: Today (mods log round 1, M0016): the built-in agenda target that is the owner's list for the day.
TODAY = "today"
#: A Today item's ``added_by`` when its task's date put it there (release 5.335, the design workspace's
#: ``docs/mods/work-and-places-plan.md``, decisions 1640 and 1641).
DUE_BY = "Due"
#: The priorities (mods log round 2, M0029, M0030, decision 23), in order: each bucket's key and name. A task with none
#: is Not ranked. ``docrepo/priorities.py`` ranks tasks.
PRIORITY_NAMES = {"critical": "Critical", "high": "High", "medium": "Medium", "parking": "Parking lot"}
#: Today's bands, top to bottom (release 5.154, the design workspace's ``docs/mods/today-priority-plan.md``, decisions 688
#: and 693): the priority buckets, with Not ranked ("") between Medium and Parking lot, where a Low would be. A note has no
#: priority, so it's with Not ranked (decision 692).
TODAY_BANDS = ("critical", "high", "medium", "", "parking")
#: Each band's name.
TODAY_BAND_NAMES = {**PRIORITY_NAMES, "": "Not ranked"}


def is_person(item_id: str | None) -> bool:
    """True when an ID is a person's (P001), as an agenda target can be."""
    return bool(item_id and re.match(r"P\d", item_id))


def place_key(a: AgendaItem) -> tuple:
    """How a list's open agenda items are ordered (release 5.148, decision 647): those with a place by it, then any without
    one in the order they were added, which is the whole order until the first drag. ``agenda.ORDER`` is the same in SQL."""
    return (a.pos is None, a.pos or 0, a.added, a.id)


def _unique(items: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(items))


#: The tasks table's columns: what ``load_tasks`` reads, and the only names SQL built for the table may use (release 5.102).
TASK_COLUMNS = (
    "id", "title", "state", "closed", "urgent", "meeting", "recurrence", "repeat_until", "start", "due", "deadline", "deadline_desc",
    "reminder", "lead_hours", "assignee_hours", "inherit_labels", "description", "current_status", "created", "created_by", "discarded",
    "discard_reason", "plant_event", "priority", "priority_rank", "day_headings", "duration", "calendar_days", "lead_per_day",
    "assignee_per_day", "lead_per_week", "assignee_per_week", "reminder_repeat", "reminder_until", "reviewed", "review_every",
    "collection", "project",
)
_TASK_COLUMNS = ", ".join(TASK_COLUMNS)


def template_origins(conn: sqlite3.Connection) -> dict[str, TemplateOrigin]:
    """Each task made from a template: where it came from (release 5.44)."""
    made = conn.execute("SELECT task, row_id, tree FROM task_template").fetchall()
    if not made:
        return {}
    rows = {r["id"]: r for r in conn.execute("SELECT id, parent, title, template FROM template_rows")}
    gone = {r["id"] for r in conn.execute("SELECT id FROM templates WHERE discarded IS NOT NULL")}
    out: dict[str, TemplateOrigin] = {}
    for r in made:
        path, x = [], rows[r["row_id"]]
        while x is not None:
            path.insert(0, x["title"])
            x = rows.get(x["parent"])
        out[r["task"]] = TemplateOrigin(r["row_id"], r["tree"], tuple(path), rows[r["row_id"]]["template"] in gone)
    return out


def load_tasks(conn: sqlite3.Connection, task_ids: Iterable[str] | None = None) -> dict[str, Task]:
    """Tasks with their leads, assignees and own labels, in ID order. All of them, or only ``task_ids``."""
    where, params = "", ()
    if task_ids is not None:
        params = tuple(task_ids)
        where = f" WHERE id IN ({','.join('?' * len(params))})" if params else " WHERE 0"
    tasks: dict[str, Task] = {}
    for r in conn.execute(f"SELECT {_TASK_COLUMNS} FROM tasks{where} ORDER BY id", params):  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
        tasks[r["id"]] = Task(**{k: r[k] for k in r.keys()})
        t = tasks[r["id"]]
        t.urgent, t.meeting, t.inherit_labels, t.plant_event = bool(t.urgent), bool(t.meeting), bool(t.inherit_labels), bool(t.plant_event)
        t.calendar_days, t.collection, t.project = bool(t.calendar_days), bool(t.collection), bool(t.project)
        t.day_headings = None if t.day_headings is None else bool(t.day_headings)
    # Only the tasks asked for, when some are (release 5.302): ``capacity.rebuild_task`` read four whole tables for one task.
    marks = (f" IN ({','.join('?' * len(params))})" if params else " IN (SELECT NULL WHERE 0)") if task_ids is not None else ""
    ask = params if task_ids is not None else ()
    some = (" WHERE task" + marks) if marks else ""
    for r in conn.execute("SELECT * FROM task_ties" + some, ask):  # noqa: S608 - placeholders only; values are parameters
        if r["task"] in tasks:
            tasks[r["task"]].ties[r["field"]] = Tie(r["source"], r["point"], r["amount"], r["unit"], r["direction"], r["key_date"])
    for r in conn.execute("SELECT task, person, role, involvement FROM task_people" + some + " ORDER BY id", ask):  # noqa: S608 - as above
        if r["task"] in tasks:
            (tasks[r["task"]].leads if r["role"] == "lead" else tasks[r["task"]].assignees).append(r["person"])
            if r["involvement"] != 100:
                tasks[r["task"]].involvement[(r["role"], r["person"])] = r["involvement"]
    labels_where = (" WHERE tl.task" + marks) if marks else ""
    for r in conn.execute("SELECT tl.task, l.name FROM task_labels tl JOIN labels l ON l.id = tl.label" + labels_where  # noqa: S608 - as above
                          + " ORDER BY tl.id", ask):
        if r["task"] in tasks:
            tasks[r["task"]].labels.append(r["name"])
    for r in conn.execute("SELECT task, name, value FROM task_references" + some + " ORDER BY task, rowid", ask):  # noqa: S608 - as above
        if r["task"] in tasks:
            tasks[r["task"]].references[r["name"]] = r["value"]
    return tasks


# ---- a Model carried over between reads (release 5.302, the design workspace's docs/mods/speed-plan.md) ----
#: Set to 1 (``tests/conftest.py`` sets it for every test but the scale run's, decision 1484), a Model built from a carry
#: also reads docs.db whole and raises ``AssertionError`` naming the first attribute that differs, order included.
VERIFY_SWITCH = "DOCREPO_VERIFY_MODEL"
#: A table with more rows changed than this since the carry is read whole: as quick by then, and simpler.
CARRY_MOST = 2000
#: Past this many rows in ``temp.model_changes``, the next read outside a transaction empties it and reads whole.
CARRY_LOG_MOST = 200_000
_IN_MOST = 500  # IDs named in one ``IN (...)``


@dataclass(frozen=True)
class _Carry:
    """What a Model read outside a transaction leaves on its tracked connection (``db.Connection.model_carry``) for the
    next: the change log's last ``seq`` and ``PRAGMA data_version`` as they were before it read the tables, and its own
    containers of the carried rows (copies: a Model's containers are its own; the rows in them are shared, and never changed
    after they're read)."""

    seq: int
    data_version: int
    captures: dict[str, Capture]
    documents: dict[str, Document]
    status: tuple[StatusEntry, ...]
    status_last: int


@dataclass(frozen=True)
class _Start:
    """Where a read on a tracked connection starts: the log's last ``seq`` and ``data_version`` now, the carry it may use
    (None when there's none, another connection wrote, or the triggers aren't all there), and the keys changed since it,
    by table."""

    seq: int
    data_version: int
    carry: _Carry | None
    changed: dict[str, set[str | None]]


class _ReadWhole(Exception):
    """Something about a carried table isn't as expected: it's read whole instead."""


def _carry_start(conn: sqlite3.Connection, read_at: tuple[int, int, int] | None) -> _Start | None:
    """How a Model read on ``conn`` can use and leave a carry, or None on a connection that isn't tracked."""
    from docrepo import db  # db's upgrades don't read a Model, but keep the import where it's used

    if not isinstance(conn, db.Connection) or not conn.tracked:
        return None
    try:
        version = read_at[2] if read_at is not None else conn.execute("PRAGMA data_version").fetchone()[0]
        triggers, seq = conn.execute(
            f"SELECT ({db.CARRY_TRIGGER_COUNT}), (SELECT max(seq) FROM temp.model_changes)").fetchone()  # noqa: S608 - DocRepo's own SQL
    except sqlite3.OperationalError:  # the log's table gone: read whole, and stop carrying
        conn.tracked, conn.model_carry = False, None
        return None
    seq = seq or 0
    if triggers != len(db.CARRY_TRIGGERS):  # a table dropped took its triggers: what changed since can't be known
        conn.model_carry = None
        if conn.in_transaction:
            return None
        db.track_changes(conn)  # made again where they can be, so the next read carries
        return _Start(seq, version, None, {}) if conn.tracked else None
    if seq > CARRY_LOG_MOST and not conn.in_transaction:
        db.reset_changes(conn)
        return _Start(0, version, None, {})
    carry = conn.model_carry
    if not isinstance(carry, _Carry) or carry.data_version != version or seq < carry.seq:
        return _Start(seq, version, None, {})
    changed: dict[str, set[str | None]] = {}
    if seq > carry.seq:
        for tbl, key in conn.execute("SELECT tbl, key FROM temp.model_changes WHERE seq > ?", (carry.seq,)):
            changed.setdefault(tbl, set()).add(key)
    return _Start(seq, version, carry, changed)


def _in_parts(column: str, ids: list[str] | None) -> Iterable[tuple[str, tuple]]:
    """A WHERE clause and its parameters for each part of ``ids`` (all rows for None)."""
    if ids is None:
        yield "", ()
        return
    for i in range(0, len(ids), _IN_MOST):
        part = tuple(ids[i:i + _IN_MOST])
        yield f" WHERE {column} IN ({','.join('?' * len(part))})", part


def _capture_rows(q: Callable[..., sqlite3.Cursor], ids: list[str] | None) -> dict[str, Capture]:
    """Captures with their documents, attachments and emails: all of them in ID order, or only ``ids``."""
    out: dict[str, Capture] = {}
    for where, params in _in_parts("id", ids):
        for r in q(f"SELECT * FROM captures{where} ORDER BY id", params):  # noqa: S608 - placeholders only; values are parameters
            values = {k: r[k] for k in r.keys()}
            values["types"] = values["types"].split(",") if values["types"] else []
            values["formatted"] = bool(values.get("formatted"))
            values["page_made"] = bool(values.get("page_made"))
            out[r["id"]] = Capture(**values)
    for where, params in _in_parts("capture", ids):
        for r in q(f"SELECT * FROM capture_documents{where} ORDER BY capture, pos", params):  # noqa: S608 - as above
            out[r["capture"]].documents.append(CaptureDocument(r["document"], bool(r["save_a_copy"]), bool(r["extract"])))
        for r in q(f"SELECT capture, name FROM capture_attachments{where} ORDER BY capture, pos", params):  # noqa: S608 - as above
            out[r["capture"]].attachments.append(r["name"])
        for r in q(f"SELECT * FROM capture_emails{where} ORDER BY capture, pos", params):  # noqa: S608 - as above
            if r["capture"] in out:
                out[r["capture"]].emails.append(
                    CaptureEmail(r["pos"], r["file"], r["subject"], r["sender"], r["sent"], r["description"],
                                 *(r[k] or "" for k in ("conversation", "conversation_index", "message_id", "entry_id", "store_id",
                                                        "in_reply_to", "refs"))))
    return out


def _document_rows(q: Callable[..., sqlite3.Cursor], ids: list[str] | None) -> dict[str, Document]:
    """Documents: all of them in ID order, or only ``ids``."""
    out: dict[str, Document] = {}
    for where, params in _in_parts("id", ids):
        for r in q(f"SELECT * FROM documents{where} ORDER BY id", params):  # noqa: S608 - placeholders only; values are parameters
            out[r["id"]] = Document(**{k: ("" if k == "own_name" and r[k] is None else r[k]) for k in r.keys()})
    return out


def _carried(q: Callable[..., sqlite3.Cursor], table: str, carried: dict[str, Any] | None, start: _Start | None,
             read: Callable[[Callable[..., sqlite3.Cursor], list[str] | None], dict[str, Any]]) -> dict[str, Any]:
    """A carried table's rows by ID, in ID order: the carry's when nothing in it changed; the carry's with the changed rows
    read again (new ones in, deleted ones out) for up to ``CARRY_MOST`` changed; else read whole."""
    if carried is not None and start is not None:
        keys = start.changed.get(table, set())
        if not keys:
            return dict(carried)
        if len(keys) <= CARRY_MOST:
            try:
                return _patched(q, table, carried, keys, read)
            except _ReadWhole:
                pass
    return read(q, None)


def _patched(q: Callable[..., sqlite3.Cursor], table: str, carried: dict[str, Any], keys: set[str | None],
             read: Callable[[Callable[..., sqlite3.Cursor], list[str] | None], dict[str, Any]]) -> dict[str, Any]:
    """The carry's rows with ``keys``' read again, put in the whole read's order (its IDs, read in its ORDER BY)."""
    if None in keys:
        raise _ReadWhole
    fresh = read(q, sorted(keys))  # type: ignore[arg-type]
    out: dict[str, Any] = {}
    for (row_id,) in q(f"SELECT id FROM {table} ORDER BY id"):  # noqa: S608 - one of CARRIED_TABLES
        if row_id in fresh:
            out[row_id] = fresh[row_id]
        elif row_id in keys or row_id not in carried:  # changed but not read again, or never seen: not as expected
            raise _ReadWhole
        else:
            out[row_id] = carried[row_id]
    return out


def _status_entry(r: sqlite3.Row) -> StatusEntry:
    return StatusEntry(r["task"], r["at"], r["field"], r["from_value"], r["to_value"], r["via"])


def _carried_status(q: Callable[..., sqlite3.Cursor], carry: _Carry | None, start: _Start | None) -> tuple[list[StatusEntry], int]:
    """The status log in ID order, and its last ID: the carry's with the lines appended since, when none was changed,
    deleted or put below the last (the triggers' flag) and the count fits; else read whole."""
    if carry is not None and start is not None and "status_log" not in start.changed:
        new = q("SELECT * FROM status_log WHERE id > ? ORDER BY id", (carry.status_last,)).fetchall()
        if q("SELECT count(*) FROM status_log").fetchone()[0] == len(carry.status) + len(new):
            return [*carry.status, *map(_status_entry, new)], (new[-1]["id"] if new else carry.status_last)
    out = [_status_entry(r) for r in q("SELECT * FROM status_log ORDER BY id")]
    return out, q("SELECT max(id) FROM status_log").fetchone()[0] or 0


def read_whole(conn: sqlite3.Connection) -> Model:
    """A Model read whole, carrying nothing over and leaving the connection's carry as it was (``VERIFY_SWITCH``'s check).
    It doesn't go through ``Model.__init__``, so what counts the reads a change makes doesn't count the check's."""
    m = Model.__new__(Model)
    m._read(conn, carry=False)
    return m


def verify_against_whole(carried: Model, whole: Model) -> None:
    """Raise ``AssertionError`` naming the first attribute where a Model built from a carry differs from a whole read of
    the same docs.db, order included (decision 1484)."""
    where = _differs(vars(carried), vars(whole), "Model")
    if where:
        raise AssertionError(f"A Model carried over from the last read differs from a whole read at {where}.")


def _differs(a: Any, b: Any, path: str) -> str | None:
    """Where two values first differ, comparing dicts' keys in order, lists item by item and dataclasses field by field."""
    if a is b:
        return None
    if type(a) is not type(b):
        return f"{path} (a {type(a).__name__} against a {type(b).__name__})"
    if isinstance(a, dict):
        if list(a) != list(b):
            return f"{path} (its keys, or their order)"
        for k, v in a.items():
            found = _differs(v, b[k], f"{path}[{k!r}]")
            if found:
                return found
        return None
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return f"{path} (its length, {len(a)} against {len(b)})"
        for i, (x, y) in enumerate(zip(a, b)):
            found = _differs(x, y, f"{path}[{i}]")
            if found:
                return found
        return None
    if dataclasses.is_dataclass(a) and not isinstance(a, type):
        for f in dataclasses.fields(a):
            found = _differs(getattr(a, f.name), getattr(b, f.name), f"{path}.{f.name}")
            if found:
                return found
        return None
    if isinstance(a, (str, int, float, bytes, frozenset, set, sqlite3.Connection)) or not hasattr(a, "__dict__"):
        return None if a == b else path
    return _differs(vars(a), vars(b), path)


class Model:
    """Everything in docs.db, as of one moment."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        """Read docs.db. On a tracked connection (``db.Connection``, release 5.302, decision 1483) the captures, documents
        and status log are carried over from the last Model read there, with only the rows changed since read again, when
        no other connection has written since. ``read_whole`` reads everything."""
        self._read(conn, carry=True)

    def _read(self, conn: sqlite3.Connection, carry: bool) -> None:
        q = conn.execute
        #: The connection it was read from (release 5.171), kept only so the generated pages can ask docs.db for what the
        #: Model never reads itself: the glossaries' names for Contents.md (``glossaries.summaries``).
        self.conn = conn
        #: docs.db's state as it was read (release 5.159): the connection, its changes and others', as ``AppContext.model``
        #: keys its shared Model, so a Model read after a change can be kept as the shared one (``AppContext.keep``). None
        #: inside a transaction, as what's read there could still be rolled back.
        self.read_at: tuple[int, int, int] | None = (None if conn.in_transaction
                                                     else (id(conn), conn.total_changes, q("PRAGMA data_version").fetchone()[0]))
        start = _carry_start(conn, self.read_at) if carry else None
        old = start.carry if start is not None else None
        self.tasks = load_tasks(conn)
        self.people: dict[str, Person] = {
            r["id"]: Person(r["id"], r["name"], r["hours_per_week"], r["status"], r["added_note"], email=r["email"], group=r["person_group"],
                            role=r["role"])
            for r in q("SELECT * FROM people ORDER BY id")
        }
        for r in q("SELECT person, alias FROM person_aliases ORDER BY person, pos"):
            self.people[r["person"]].aliases.append(r["alias"])
        labels = {r["id"]: Label(r["id"], r["name"], r["status"], parent=r["parent"]) for r in q("SELECT * FROM labels ORDER BY id")}
        for r in q("SELECT label, keyword FROM label_keywords ORDER BY label, pos"):
            labels[r["label"]].keywords.append(r["keyword"])
        self.labels: list[Label] = list(labels.values())
        self.links: list[tuple[str, str]] = [(r["child"], r["parent"]) for r in q("SELECT child, parent FROM task_parents ORDER BY id")]
        #: Each task's key dates (release 5.31), in its own order.
        self.key_dates: dict[str, list[KeyDate]] = {}
        for r in q("SELECT * FROM task_dates ORDER BY task, pos, id"):
            self.key_dates.setdefault(r["task"], []).append(KeyDate(r["id"], r["task"], r["start_day"], r["end_day"], r["description"],
                                                                    bool(r["plant"]), bool(r["deadline"]), r["done"], r["pos"]))
        #: The tree's links (release 5.343, the design workspace's docs/mods/work-and-places-plan.md, decision 1740): every one
        #: of ``links`` but a live task's to a discarded parent, kept in ``_discarded_above``. A held meeting stays live when
        #: the task above it is discarded, its link kept for Bring back; until then it reads as a task with nothing above it
        #: everywhere, since every reader asks ``parents_of`` and ``children_of``. A discarded task keeps all its parents.
        self._parents: dict[str, list[str]] = {}
        self._children: dict[str, list[str]] = {}
        self._discarded_above: dict[str, list[str]] = {}
        for child, parent in self.links:
            if self.hides_link(child, parent):
                self._discarded_above.setdefault(child, []).append(parent)
                continue
            self._parents.setdefault(child, []).append(parent)
            self._children.setdefault(parent, []).append(child)
        self.captures: dict[str, Capture] = _carried(q, "captures", old.captures if old else None, start, _capture_rows)
        self.t_mails: list[TMail] = [
            TMail(r["id"], r["task"], r["kind"], r["reply_capture"], r["reply_pos"], r["opened"], r["conversation"] or "",
                  r["conversation_index"] or "", r["capture"])
            for r in q("SELECT * FROM t_mails ORDER BY id")
        ]
        waiting_on: dict[int, list[str]] = {}
        for r in q("SELECT wait, person FROM wait_people ORDER BY rowid"):
            waiting_on.setdefault(r["wait"], []).append(r["person"])
        #: Waits, oldest first (release 5.139).
        self.waits: list[Wait] = [
            Wait(r["id"], r["task"], r["since"], r["line"], tuple(waiting_on.get(r["id"], [])), r["t_mail"], r["capture"], r["follow_up"],
                 r["reminder_before"], r["ended"], r["ended_by"], r["meeting"], r["meeting_at"], r["remind"])
            for r in q("SELECT * FROM waits ORDER BY id")
        ]
        self.documents: dict[str, Document] = _carried(q, "documents", old.documents if old else None, start, _document_rows)
        self.versions: list[Version] = [Version(**{k: r[k] for k in r.keys()}) for r in q("SELECT * FROM document_versions ORDER BY id")]
        copies = [
            SavedCopy(r["id"], r["task"], r["name"], r["document"], r["from_capture"], r["replaced"], bool(r["old"]))
            for r in q("SELECT * FROM saved_copies ORDER BY id")
        ]
        left = self._left_by_discard(copies)
        #: Saved files, less those a discarded capture left on its task (release 5.242, the design workspace's
        #: docs/mods/group-b-2026-12-03-plan.md, decision 1075): every reader of a task's files goes through these.
        self.copies: list[SavedCopy] = [f for f in copies if f.id not in left]
        #: The saved files left out of ``copies``: their files stay in their tasks' Files folders, and Bring back lists them.
        self.discarded_copies: list[SavedCopy] = [f for f in copies if f.id in left]
        self.agenda: list[AgendaItem] = [AgendaItem(**{k: r[k] for k in r.keys()}) for r in q("SELECT * FROM agenda_items ORDER BY id")]
        self._holders: dict[str, list[str]] | None = None  # document -> tasks, worked out when first asked
        # Release 5.220 (decision 974): the projects, worked out once on first use, and each task's projects as asked.
        self._project_ids: frozenset[str] | None = None
        self._projects_of: dict[str, list[str]] = {}
        # Per-task indexes (release 5.90, the review's F5), each built once on first use. A Model is a read-only snapshot
        # of docs.db, so they can't go stale: each page asked its own question of every capture before.
        self._captures_by_task: dict[str, list[Capture]] | None = None
        self._status_by_task: dict[str, list[StatusEntry]] | None = None
        self._agenda_by_subject: dict[str, list[AgendaItem]] | None = None
        self._copies_by_task: dict[str, list[SavedCopy]] | None = None
        self._saved_by_doc: dict[str, list[SavedCopy]] | None = None  # release 5.145: a document's saved files
        self._saving: dict[str, list[Capture]] | None = None  # release 5.145: the captures that saved a document
        self._versions_by_task: dict[str, list[Version]] | None = None
        # Release 5.162 (the design workspace's docs/mods/view-counts-plan.md, decisions 742 and 743): the documents only
        # discarded captures brought, and the captures that added an agenda item, each worked out once for the view counts.
        self._discarded_only: frozenset[str] | None = None
        self._agenda_adders: frozenset[str | None] | None = None
        self._pulled: dict[str, tuple[str, str | None, str | None]] | None = None  # release 5.265: read when first asked
        self.status: list[StatusEntry]
        self.status, status_last = _carried_status(q, old, start)
        #: Each task's notes page (release 5.25; ``docrepo.notes_page``), and the days the owner edited it, with the time
        #: of the day's last edit.
        self.pages: dict[str, str] = {r["task"]: r["body"] for r in q("SELECT task, body FROM task_pages")}
        #: Each task's pinned files, its key documents, in order (the Task view, release 5.35).
        self.pins: dict[str, list[str]] = {}
        for r in q("SELECT task, document FROM task_pins ORDER BY task, pos"):
            self.pins.setdefault(r["task"], []).append(r["document"])
        self.page_edits: list[tuple[str, str, str]] = [(r["task"], r["day"], r["at"]) for r in q(
            "SELECT task, day, at FROM task_page_versions WHERE by_owner = 1 ORDER BY day, task")]
        #: The tasks made from a template, and where each came from (release 5.44).
        self.origins: dict[str, TemplateOrigin] = template_origins(conn)
        #: Tagged labels (release 5.79): the glossary, what each item mentions, and the owner's own changes. Since release
        #: 5.160 (decision 733) the mentions are read from ``conn`` when something first asks for them, all or a few items'
        #: (``tagged.Tagged``), not here: three years of work hold 132,000, two thirds of this read.
        self.tagged = tagged_load(conn)
        self._tied: dict[str, list[Task]] | None = None  # release 5.302: each task's tied tasks, worked out when first asked
        if start is not None:
            if not conn.in_transaction:  # what's read inside one could still be rolled back, and its log rows with it
                conn.model_carry = _Carry(start.seq, start.data_version, dict(self.captures), dict(self.documents),
                                          tuple(self.status), status_last)
            if old is not None and os.environ.get(VERIFY_SWITCH) == "1":
                verify_against_whole(self, read_whole(conn))

    # ---- names ----
    def _left_by_discard(self, rows: list[SavedCopy]) -> set[int]:
        """The saved files a discarded capture left on its task (release 5.242, decision 1075), by ID: a saved file (not an
        old version) whose capture is discarded, on one of that capture's tasks (so a file Move took elsewhere never goes),
        where no live capture on the task lists its document and the task has no old version of it (Replace it keeps the
        pair together, decision 917). Read once, as docs.db is read: when no saved file's capture is discarded, the usual
        case, nothing more is worked out."""
        gone = {c.id for c in self.captures.values() if c.discarded}
        candidates = [f for f in rows if not f.old and f.from_capture in gone]
        if not candidates:
            return set()
        on = {f.task for f in candidates}
        listed: set[tuple[str, str]] = set()  # (task, document) a live capture on the task lists
        for c in self.captures.values():
            if not c.discarded:
                for t in self.capture_tasks(c):
                    if t in on:
                        listed.update((t, d) for d in c.document_ids)
        olds = {(f.task, f.document) for f in rows if f.old}
        return {f.id for f in candidates
                if f.task in self.capture_tasks(self.captures[f.from_capture])
                and (f.task, f.document) not in listed and (f.task, f.document) not in olds}

    def __copy__(self) -> Model:
        """A copy to change (``edits.model_after``, ``whatif``): everything this Model read, without what was worked out
        from it as a whole (``memo``'s indexes and the tied tasks' index, release 5.302), which the changed copy works out
        again when asked. The other lazy indexes are the copier's to reset, as before."""
        new = type(self).__new__(type(self))
        new.__dict__.update(self.__dict__)
        new.__dict__.pop("_memo", None)
        new._tied = None
        return new

    def memo(self, key: str, build: Callable[[], Any]) -> Any:
        """Something worked out from this Model, built once and kept with it (release 5.302, the design workspace's
        ``docs/mods/speed-plan.md``): an index another module needs over every capture, document or task, which it would
        otherwise work out again for each task it's asked about. A Model is a read-only snapshot of docs.db, so what's
        kept can't go stale; ``build`` must read only this Model (and, for what a Model reads lazily, its connection), and
        whoever gets the result must not change it. ``key`` names the index, by its module: ``"decisions.by_task"``."""
        kept = self.__dict__.setdefault("_memo", {})
        if key not in kept:
            kept[key] = build()
        return kept[key]

    def uses_day_headings(self, task_id: str) -> bool:
        """Whether the task's new captures go under a heading for their day: always, since release 5.69 (the notes
        workspace plan's decision 345, which retires decision 119's per-task choice). ``Task.day_headings`` is kept in
        docs.db, unread."""
        return task_id in self.tasks

    def task(self, task_id: str) -> Task:
        """A task by its ID."""
        return self.tasks[task_id]

    def person_name(self, person_id: str) -> str:
        """A person's name, or the ID itself for someone not on the list."""
        p = self.people.get(person_id)
        return p.name if p else person_id

    def target_name(self, target: str) -> str:
        """An agenda target's name: Today, a person's name or a task's title."""
        if target == TODAY:
            return "Today"
        if is_person(target):
            return self.person_name(target)
        return self.tasks[target].title if target in self.tasks else target

    def active_people(self) -> list[Person]:
        """The people who aren't retired."""
        return [p for p in self.people.values() if p.status == "active"]

    def active_labels(self) -> list[Label]:
        """The labels that aren't retired."""
        return [label for label in self.labels if label.status == "active"]

    # ---- groups, label nesting and plant events (release 5.9) ----
    def groups(self) -> list[str]:
        """The groups active people are in, A to Z (mods log round 2, M0033)."""
        return sorted({p.group for p in self.active_people() if p.group}, key=str.lower)

    def group_people(self, group: str) -> list[str]:
        """The active people in a group."""
        return [p.id for p in self.active_people() if p.group == group]

    def label(self, name: str) -> Label | None:
        """A label by its name, in any case, or None."""
        return next((lb for lb in self.labels if lb.name.lower() == name.lower()), None)

    def parent_label(self, name: str) -> str | None:
        """The label a sublabel is under (M0051)."""
        lb = self.label(name)
        parent = next((x for x in self.labels if lb and x.id == lb.parent), None)
        return parent.name if parent else None

    def sublabels(self, name: str, active: bool = True) -> list[str]:
        """The labels under a parent label."""
        lb = self.label(name)
        return [x.name for x in self.labels if lb and x.parent == lb.id and (x.status == "active" or not active)]

    def is_parent_label(self, name: str) -> bool:
        """A label with labels under it: a heading that tasks don't get on their own."""
        return bool(self.sublabels(name, active=False))

    def label_path(self, name: str) -> str:
        """A label as pickers show it: "Production line › Line 1"."""
        parent = self.parent_label(name)
        return f"{parent} › {name}" if parent else name

    def tied_to(self, task_id: str) -> list[Task]:
        """The tasks with a date tied to this one's dates or key dates (release 5.50), but not discarded ones."""
        if self._tied is None:  # release 5.302: one pass over every task, where each call made its own
            index: dict[str, list[Task]] = {}
            for t in self.tasks.values():
                if not t.discarded:
                    for source in dict.fromkeys(x.source for x in t.ties.values()):
                        index.setdefault(source, []).append(t)
            self._tied = index
        return list(self._tied.get(task_id, ()))

    def key_dates_of(self, task_id: str) -> list[KeyDate]:
        """A task's key dates (release 5.31), in its own order."""
        return self.key_dates.get(task_id, [])

    def plant_activities(self) -> list[tuple[Task, KeyDate]]:
        """The key dates ticked as a plant activity (release 5.31, decision 149), on tasks that aren't discarded: each a
        plant event of its own."""
        return [(t, kd) for t in self.tasks.values() if not t.discarded for kd in self.key_dates.get(t.id, []) if kd.plant]

    def plant_events(self) -> list[Task]:
        """The plant events (M0028): tasks with Plant event ticked, but discarded ones, soonest first."""
        return sorted((t for t in self.tasks.values() if t.plant_event and not t.discarded), key=lambda t: (start_of(t), t.title.lower()))

    # ---- the tree ----
    def parents_of(self, task_id: str) -> list[str]:
        """A task's parents' IDs, oldest link first; a live task's discarded ones left out (``discarded_above``)."""
        return self._parents.get(task_id, [])

    def hides_link(self, child: str, parent: str) -> bool:
        """Whether a parent link is out of the tree for now: a live task's to a discarded one (release 5.343)."""
        c, p = self.tasks.get(child), self.tasks.get(parent)
        return c is not None and p is not None and not c.discarded and bool(p.discarded)

    def discarded_above(self, task_id: str) -> list[str]:
        """A live task's discarded parents, which ``parents_of`` leaves out: where Bring back would put it back (release
        5.343, decision 1740)."""
        return self._discarded_above.get(task_id, [])

    def children_of(self, task_id: str) -> list[str]:
        """A task's subtasks' IDs."""
        return self._children.get(task_id, [])

    def top_level(self) -> list[Task]:
        """The tasks with no parent."""
        return [t for t in self.tasks.values() if not self.parents_of(t.id)]

    def _walk(self, task_id: str, step: Callable[[str], list[str]]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()

        def go(x: str) -> None:
            for y in step(x):
                if y not in seen:
                    seen.add(y)
                    out.append(y)
                    go(y)

        go(task_id)
        return out

    def ancestors_of(self, task_id: str) -> list[str]:
        """Every task above a task, at any depth."""
        return self._walk(task_id, self.parents_of)

    def descendants_of(self, task_id: str) -> list[str]:
        """Every task under a task, at any depth."""
        return self._walk(task_id, self.children_of)

    def chains_of(self, task_id: str) -> list[list[str]]:
        """Every chain from a top-level task down to this one."""
        parents = self.parents_of(task_id)
        if not parents:
            return [[task_id]]
        return [chain + [task_id] for p in parents for chain in self.chains_of(p)]

    # ---- projects (release 5.220, the design workspace's docs/mods/project-plan.md, decision 974) ----
    def project_ids(self) -> frozenset[str]:
        """Every task that's a project (``kinds.is_project``: marked, not discarded, nor a collection, routine or meeting),
        worked out once."""
        if self._project_ids is None:
            from docrepo.kinds import is_project  # kinds reads the Model

            self._project_ids = frozenset(t.id for t in self.tasks.values() if is_project(t))
        return self._project_ids

    def is_project(self, task_id: str) -> bool:
        return task_id in self.project_ids()

    def projects_of(self, task_id: str) -> list[str]:
        """A task's projects: the nearest project above it on each of its chains, in ``chains_of``'s order, each once. A
        discarded project is above no live task (``hides_link``), and a mark a routine, a meeting or a collection keeps unseen, is passed over for the one above it.
        Empty for a task with no project above it, which has no project (no fallback to its top-level task)."""
        if task_id not in self._projects_of:
            ids = self.project_ids()
            out: list[str] = []
            if task_id in self.tasks:
                for chain in self.chains_of(task_id):
                    nearest = next((x for x in reversed(chain[:-1]) if x in ids), None)
                    if nearest is not None and nearest not in out:
                        out.append(nearest)
            self._projects_of[task_id] = out
        return self._projects_of[task_id]

    def project_of(self, task_id: str) -> str | None:
        """A task's project: the first of ``projects_of``, or None."""
        found = self.projects_of(task_id)
        return found[0] if found else None

    def home_of(self, task_id: str) -> str | None:
        """Where a task's work is gathered: the task itself when it's a project, else its project, else None."""
        return task_id if self.is_project(task_id) else self.project_of(task_id)

    def work_walk(self, task_id: str) -> list[tuple[str, bool]]:
        """The walk down from a task that ``work_of`` and ``inner_projects`` read (decision 986): every task under it, each
        once, in tree order, discarded ones too (walked through, as ``descendants_of`` walks), with True for a project met,
        which isn't gone into: the project below and everything under it are left out, unless another way down reaches a
        task. A discarded project is no one's project, so it's walked through."""
        ids = self.project_ids()
        out: list[tuple[str, bool]] = []
        seen: set[str] = {task_id}

        def go(x: str) -> None:
            for y in self.children_of(x):
                if y in seen:
                    continue
                seen.add(y)
                out.append((y, y in ids))
                if y not in ids:
                    go(y)

        go(task_id)
        return out

    def work_of(self, task_id: str) -> list[str]:
        """A task and every live task under it, not going into a project below it (decision 986): the project below and
        everything under it are left out, unless another way down reaches a task. In tree order, each once."""
        return [task_id, *(x for x, project in self.work_walk(task_id)
                           if not project and x in self.tasks and not self.tasks[x].discarded)]

    def inner_projects(self, task_id: str) -> list[str]:
        """A task's inner projects (release 5.222, decision 986): the nearest projects below it, the first met on each way
        down, each once, in tree order. Closed ones too (a closed project is still a project, decision 994)."""
        return [x for x, project in self.work_walk(task_id) if project]

    def scope_ids(self, task_id: str, scope: str, stop_at_projects: bool = False) -> list[str]:
        """The tasks a scope covers: self, ancestors, descendants or family (ancestors and descendants). With
        ``stop_at_projects`` (release 5.222, decision 986: what gathers a task's work, unless Include inner projects is on)
        the descendants don't go into a project below it; every other caller is unchanged."""
        ids = [task_id]
        if scope in ("ancestors", "family"):
            ids += self.ancestors_of(task_id)
        if scope in ("descendants", "family"):
            ids += ([x for x, project in self.work_walk(task_id) if not project] if stop_at_projects
                    else self.descendants_of(task_id))
        return _unique(ids)

    def labels_of(self, task_id: str) -> list[tuple[str, bool]]:
        """The task's labels as (name, inherited): its own first, then those of every parent, unless it doesn't inherit."""
        t = self.tasks[task_id]
        out = [(name, False) for name in t.labels]
        if t.inherit_labels:
            for parent in self.parents_of(task_id):
                for name, _ in self.labels_of(parent):
                    if all(name != have for have, _ in out):
                        out.append((name, True))
        return out

    # ---- captures, documents and the raw text log ----
    def capture_tasks(self, c: Capture) -> list[str]:
        """The tasks a capture belongs to: the task it created; the task it picked, unless it only made a subtask
        there (New task without Update); and the task it was filed to."""
        out = []
        if c.created_task:
            out.append(c.created_task)
        if c.task and (not c.created_task or c.has("update")):
            out.append(c.task)
        if c.filed_to:
            out.append(c.filed_to)
        return _unique(out)

    def is_unfiled(self, c: Capture) -> bool:
        """No task, and no agenda item: it waits in the Unfiled view. A discarded capture doesn't. The captures that added an
        agenda item are worked out once (release 5.162, decision 743), where each capture with no task went through the
        whole agenda."""
        if self._agenda_adders is None:
            self._agenda_adders = frozenset(a.added_by for a in self.agenda)
        return not c.discarded and not self.capture_tasks(c) and c.id not in self._agenda_adders

    def pulled(self) -> dict[str, tuple[str, str | None, str | None]]:
        """Each capture the email intake made (release 5.265, the design workspace's docs/mods/email-intake-plan.md,
        decision 1198), with its folder, when its email was received or sent, and the task its conversation filed it on
        (None when it was saved unfiled): read from ``intake_emails`` when first asked."""
        if self._pulled is None:
            self._pulled = {r["capture"]: (r["folder"], r["received"], r["filed"]) for r in self.conn.execute(
                "SELECT capture, folder, received, filed FROM intake_emails WHERE capture IS NOT NULL")}
        return self._pulled

    def unfiled_captures(self) -> list[Capture]:
        """The captures with no task linked yet."""
        return [c for c in self.captures.values() if self.is_unfiled(c)]

    def unfiled_meetings(self) -> list[Task]:
        """The meetings without a place (``kinds.placeless``; release 5.343, decision 1730), newest day first, those with no
        day last: Unfiled's group above the captures."""
        from docrepo.kinds import meeting_day, placeless  # kinds reads the Model

        return sorted((t for t in self.tasks.values() if placeless(self, t)), key=lambda t: (meeting_day(t), t.id), reverse=True)

    def live_captures(self) -> list[Capture]:
        """Every capture that isn't discarded."""
        return [c for c in self.captures.values() if not c.discarded]

    def notes_of(self, task_id: str) -> list[Capture]:
        """The task's live captures, in ID order (release 5.90: from one index of every capture, built once)."""
        if self._captures_by_task is None:
            index: dict[str, list[Capture]] = {}
            for c in self.live_captures():
                for t in self.capture_tasks(c):
                    index.setdefault(t, []).append(c)
            self._captures_by_task = index
        return list(self._captures_by_task.get(task_id, ()))

    def copies_of(self, task_id: str) -> list[SavedCopy]:
        """The task's saved files and their old versions, in ID order (release 5.90)."""
        if self._copies_by_task is None:
            index: dict[str, list[SavedCopy]] = {}
            for f in self.copies:
                index.setdefault(f.task, []).append(f)
            self._copies_by_task = index
        return list(self._copies_by_task.get(task_id, ()))

    def saved_of(self, document_id: str) -> list[SavedCopy]:
        """A document's saved files in tasks' Files folders, not old versions, in ID order (release 5.145, decision 631):
        once there's one, it's the document's file."""
        if self._saved_by_doc is None:
            index: dict[str, list[SavedCopy]] = {}
            for f in self.copies:
                if not f.old:
                    index.setdefault(f.document, []).append(f)
            self._saved_by_doc = index
        return list(self._saved_by_doc.get(document_id, ()))

    def saving_captures(self, document_id: str) -> list[Capture]:
        """The captures that saved a document (``save_a_copy``, which means saved since release 5.145), in ID order."""
        if self._saving is None:
            index: dict[str, list[Capture]] = {}
            for c in self.captures.values():
                for d in c.documents:
                    if d.save_a_copy:
                        index.setdefault(d.document, []).append(c)
            self._saving = index
        return list(self._saving.get(document_id, ()))

    # ---- discarded tasks and captures (mods log round 1, M0021) ----
    def discarded_tasks(self) -> list[Task]:
        """The discarded tasks, which Bring back can restore."""
        return [t for t in self.tasks.values() if t.discarded]

    def discarded_captures(self) -> list[Capture]:
        """The discarded captures, which Bring back can restore."""
        return [c for c in self.captures.values() if c.discarded]

    def only_in_discarded(self, document_id: str) -> bool:
        """True for a document that came in only with discarded captures, and has no saved file (an old version counts as
        one). Worked out for every document at once, the first time it's asked (release 5.162, decision 742): the view
        counts, the Documents view and the tagged labels ask it of each document, and each answer went through every
        capture and every saved file."""
        if self._discarded_only is None:
            live: set[str] = set()
            discarded: set[str] = set()
            for c in self.captures.values():
                (discarded if c.discarded else live).update(c.document_ids)
            self._discarded_only = frozenset(discarded - live - {f.document for f in self.copies})
        return document_id in self._discarded_only

    def document_holders(self, document_id: str) -> list[str]:
        """The tasks a document belongs to: those of the captures it came in with, and those it's saved in."""
        if self._holders is None:
            holders: dict[str, list[str]] = {}
            for c in self.live_captures():
                for d in c.document_ids:
                    holders.setdefault(d, []).extend(self.capture_tasks(c))
            for f in self.copies:
                holders.setdefault(f.document, []).append(f.task)
            self._holders = {d: _unique(ts) for d, ts in holders.items()}
        return self._holders.get(document_id, [])

    def versions_of(self, task_id: str) -> list[Version]:
        """The versions of the task's documents, in ID order (release 5.90: from one index, built once)."""
        if self._versions_by_task is None:
            index: dict[str, list[Version]] = {}
            for v in self.versions:
                for t in self.document_holders(v.document):
                    index.setdefault(t, []).append(v)
            self._versions_by_task = index
        return list(self._versions_by_task.get(task_id, ()))

    def raw_log_of(self, task_id: str) -> list[RawEntry]:
        """The task's raw text log, oldest first: its captures and its documents' versions."""
        entries = [RawEntry(c.saved, capture=c) for c in self.notes_of(task_id)]
        entries += [RawEntry(v.at, version=v) for v in self.versions_of(task_id)]
        return sorted(entries, key=lambda e: e.at)

    def summaries_of(self, task_id: str) -> list[Summary]:
        """The task's summary log, oldest first: pasted summaries from its captures and its documents' versions."""
        out = [Summary(task_id, c.saved, c.summary_type, c.summary, c.id) for c in self.notes_of(task_id) if c.summary]
        out += [Summary(task_id, v.at, v.summary_type, v.summary, v.document) for v in self.versions_of(task_id) if v.summary]
        return sorted(out, key=lambda s: s.at)

    def files_of(self, task_id: str) -> list[FileEntry]:
        """Every file connected to a task: its saved files, then the documents of its captures: linked files, links,
        folders, and email attachments kept in their capture's folder (an unfiled capture's, or one from before release
        5.145, decision 629)."""
        copies = self.copies_of(task_id)
        # Old versions after the saved files (release 5.206): a file Replace it kept is listed under the one that took its place.
        out = [FileEntry("Old version" if f.old else "Saved file", f.name, f.document, task_id) for f in sorted(copies, key=lambda f: f.old)]
        # Each file once (decision 631): a document saved on the task is that saved file, not a linked file or an attachment too.
        saved = {f.document for f in copies if not f.old}
        for doc_id in _unique(d for c in self.notes_of(task_id) for d in c.document_ids if d not in saved):
            d = self.documents[doc_id]
            kind = "Link" if is_link(d.original) else "Folder" if is_folder(d.original) else "Linked file" if d.original else "Email attachment"
            out.append(FileEntry(kind, d.name, doc_id, task_id))
        return out

    # ---- the status log ----
    def status_log_of(self, task_id: str) -> list[StatusEntry]:
        """The task's field changes, then its agenda items as they were added and closed (release 5.90: from indexes of
        the status log and the agenda, built once). A Today item the task's date put there (release 5.335, ``DUE_BY``) comes
        back each day until the task is done or has a new date, by nobody's hand, so its coming and its being taken off
        Today aren't told, and aren't the task's activity; Done for today is."""
        if self._status_by_task is None:
            by_task: dict[str, list[StatusEntry]] = {}
            for e in self.status:
                by_task.setdefault(e.task, []).append(e)
            by_subject: dict[str, list[AgendaItem]] = {}
            for a in self.agenda:
                if a.subject:
                    by_subject.setdefault(a.subject, []).append(a)
            self._status_by_task, self._agenda_by_subject = by_task, by_subject
        out = list(self._status_by_task.get(task_id, ()))
        for a in self._agenda_by_subject.get(task_id, ()):
            name = self.target_name(a.target)
            by_date = a.target == TODAY and a.added_by == DUE_BY
            if not by_date:
                out.append(StatusEntry(task_id, a.added, "Agenda", None, name, a.added_by, a.target))
            if a.closed and not (by_date and a.how == "Removed"):
                out.append(StatusEntry(task_id, a.closed, "Agenda", name, a.how, a.closed_by or "", a.target))
        return out

    def agenda_of(self, task_id: str) -> list[AgendaItem]:
        """A task's agenda items, open and closed, from ``status_log_of``'s index."""
        self.status_log_of(task_id)
        return list((self._agenda_by_subject or {}).get(task_id, ()))

    # ---- agendas ----
    def open_items_for(self, target: str) -> list[AgendaItem]:
        """An agenda target's open agenda items."""
        return list(self._open_agenda()[0].get(target, ()))

    def agendas_on(self, task_id: str) -> list[AgendaItem]:
        """The open agenda items that bring this task up."""
        return list(self._open_agenda()[1].get(task_id, ()))

    def _open_agenda(self) -> tuple[dict[str, list[AgendaItem]], dict[str, list[AgendaItem]]]:
        """The open agenda items by target and by subject, built once (release 5.335): a task's date puts it on Today again
        each day, so a year of closed Today items isn't read through for each task asked about."""
        def build() -> tuple[dict[str, list[AgendaItem]], dict[str, list[AgendaItem]]]:
            by_target: dict[str, list[AgendaItem]] = {}
            by_subject: dict[str, list[AgendaItem]] = {}
            for a in self.agenda:
                if not a.closed:
                    by_target.setdefault(a.target, []).append(a)
                    if a.subject:
                        by_subject.setdefault(a.subject, []).append(a)
            return by_target, by_subject

        return self.memo("model.open_agenda", build)

    def open_meetings(self) -> list[Task]:
        """The open tasks with Meeting ticked."""
        return [t for t in self.tasks.values() if t.meeting and is_work(t)]

    def meeting_held(self, task: Task, today: date) -> str:
        """The words a list shows for a meeting already held, or "" when it hasn't been held (release 5.238, the design
        workspace's docs/mods/group-b-2026-12-03-plan.md, decision 1048). The one rule every list an agenda item is put on
        from asks, whatever the meeting's state. ``today`` is the computer's day; dates have no time of day, so a meeting on
        today hasn't been held all day.

        - A task that isn't a meeting: "".
        - An occurrence of a regular meeting is held whatever its day, since notes work through the series' agenda, never
          its own: "Held Tue 1 Dec" for a day before today, "Held today", or "Part of Business team meeting" (the series'
          title) for a later day or none.
        - A regular meeting is held once its series has ended: no next time, and it has started (one starting more than
          400 days ahead has no next time either). "Last held Tue 29 Sep", its last occurrence's last day, or "Ended".
        - A one-off meeting is held when its day (Due, else Deadline, else Start) is before today: "Held Tue 1 Dec". One on
          today, or with no date, isn't."""
        if not task.meeting:
            return ""
        on = task.due or task.deadline or task.start
        day = to_date(on) if on else None  # a one-off's or an occurrence's day
        if is_occurrence(self, task):
            if day is not None and day < today:
                return f"Held {long_date(day, today)}"
            if day == today:
                return "Held today"
            series = next((self.tasks[p] for p in self.parents_of(task.id)
                           if p in self.tasks and self.tasks[p].meeting and self.tasks[p].recurrence and not self.tasks[p].collection), None)
            return f"Part of {series.title if series is not None else 'a regular meeting'}"
        if task.recurrence:
            if due_of(task, today) is not None or start_of(task) > today:
                return ""
            past = windows(task, today)
            return f"Last held {long_date(past[-1][1], today)}" if past else "Ended"
        return f"Held {long_date(day, today)}" if day is not None and day < today else ""

    def meetings_to_come(self, today: date) -> list[Task]:
        """The open meetings that haven't been held (decision 1048), in ``open_meetings``' order: what a list an agenda item
        is put on from offers with nothing typed (release 5.238)."""
        return [t for t in self.open_meetings() if not self.meeting_held(t, today)]

    def agenda_targets(self) -> list[str]:
        """Open meetings first, then any other task or person with open items. Today has a view of its own."""
        out = [t.id for t in self.open_meetings()]
        for a in self.agenda:
            if not a.closed and a.target != TODAY and a.target not in out:
                out.append(a.target)
        return out

    # ---- Today (mods log round 1, M0016) ----
    def today_items(self) -> list[AgendaItem]:
        """Today's open items, in priority order and the owner's order within each band (release 5.154, decision 688):
        Critical, High, Medium, Not ranked (and notes), Parking lot; within a band by their places once they have them
        (release 5.148, decisions 643 to 645), and until then the oldest first. They carry over until they're closed. An item
        whose task is a collection isn't one (release 5.167, decision 780): one made before is left out, not closed."""
        items = [a for a in self.open_items_for(TODAY) if not (a.subject in self.tasks and self.tasks[a.subject].collection)]
        return sorted(items, key=lambda a: (TODAY_BANDS.index(self.today_band(a)), place_key(a)))

    def today_band(self, a: AgendaItem) -> str:
        """The band a Today item is in (decision 688): its task's priority, or "" for Not ranked and for a note."""
        t = self.tasks.get(a.subject) if a.subject else None
        p = (t.priority or "") if t is not None else ""
        return p if p in TODAY_BANDS else ""

    def done_on(self, day: date, after: str | None = None) -> list[AgendaItem]:
        """Today's items marked Done on ``day``, the latest first. ``after``, a stored time (release 5.235, decision 1039:
        Clear finished's moment, ``edits.cleared_at``), leaves out those closed at or before it."""
        done = [a for a in self.agenda if a.target == TODAY and a.how == "Done" and (a.closed or "")[:10] == day.isoformat()
                and (after is None or (a.closed or "") > after)]
        return sorted(done, key=lambda a: a.closed or "", reverse=True)

    def meeting_when(self, target: str, today: date) -> str:
        """When a task target next happens, such as "Tue 13 Oct"; "" for a person or Today. A one-off meeting with no Due
        happens on its Start (release 5.82)."""
        if is_person(target) or target == TODAY:
            return ""
        t = self.tasks[target]
        due = due_of(t, today)
        if due:
            return long_date(due.date, today)
        held = held_on(t)
        return long_date(held, today) if held else "no date set"
