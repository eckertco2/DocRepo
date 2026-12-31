"""Saving a capture from the capture window.

Everything that goes into docs.db happens in one transaction: new people and labels,
the new task or the update, the capture's record, its documents and saved files,
and its agenda items. Then the files are written: capture.md, each Outlook email's .msg file (email.msg, then
email 2.msg and so on), the saved files (an email's attachments always, and the files dropped on Save in DocRepo: in
the task's Files folder, or in an unfiled capture's own folder), the email's pictures, each document's extracted text
(a saved file's read from the file written, release 5.145), and the generated pages. A file that fails never undoes the
capture; it's reported in the result and the log.

Ported from the mockup's ``capture.js`` (``save``). SPEC section 7 describes it.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docrepo import (agenda, captures, conversations, duplicates, edits, items, kinds, layer0, markup, meeting_place, meetings, page_lines, people, priorities, quick,
                     search, tasks, tile_fields, transcripts, waits)
from docrepo.captures import copy_name
from docrepo.config import Settings
from docrepo.dates import long_date, stamp, workday_numbers
from docrepo.duplicates import BOTH, REPLACE, USE
from docrepo.db import next_id, transaction
from docrepo.extract import extract_text, file_info
from docrepo.file_rows import dated_name
from docrepo.links import FOLDER_TEXT, NO_TEXT, is_folder, is_link, keeps_no_text
from docrepo.model import TODAY, AgendaItem, Model, SavedCopy, is_person
from docrepo.pages import pages_touched, write_pages
from docrepo.parse import ParseLabel, ParsePerson, Who, parse_capture
from docrepo.safe_fs import SafeFS
from docrepo.text import capture_title, first_sentence, plain_text

log = logging.getLogger(__name__)

TYPE_ORDER = ("note", "new_task", "update")
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
#: A document made from a path DocRepo couldn't reach (release 5.214, decision 925): its text status is "error", with this
#: note, so its page says "Couldn't be read: not found when it was captured".
UNFOUND_TEXT = "not found when it was captured"


class SaveError(ValueError):
    """The capture can't be saved as it is. ``focus`` names the field to fix: task, title, content or file:<n>."""

    def __init__(self, message: str, focus: str = "content") -> None:
        super().__init__(message)
        self.focus = focus


@dataclass
class Attachment:
    """An Outlook email's attachment. ``save`` writes it to a path (Outlook's SaveAsFile); or, read from a .msg without
    Outlook, ``data`` holds its bytes, which DocRepo writes (release 5.33). Email layer 0 reads its size, its content ID
    (a picture in the body has one) and whether Outlook hides it."""

    name: str
    save: Callable[[Path], None] | None = None
    size: int = 0
    content_id: str = ""
    hidden: bool = False
    data: bytes | None = None


@dataclass(frozen=True)
class Recipient:
    """One of an email's recipients, as its .msg's recipient table holds it (release 5.207, the knowledge base's decision
    77): the name shown, its kind ("to", "cc", "bcc" or "" when not known), its address, and that address's kind ("smtp",
    "exchange" or "" for none)."""

    name: str
    kind: str
    address: str
    address_kind: str


@dataclass
class EmailItem:
    """An Outlook email added to a capture. ``save_msg`` writes it as a .msg file (Outlook's SaveAs)."""

    subject: str
    sender: str
    sent: str
    to: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)
    save_msg: Callable[[Path], None] | None = None
    refused: tuple[str, ...] = ()  # fields Outlook didn't give DocRepo, such as "Body"
    html: str = ""  # the HTML body, where email layer 0 finds the links and pictures
    #: The email's .msg file as Outlook handed it over in a drag, or as dropped from File Explorer (release 5.33): saved
    #: as it is, in place of ``save_msg``, and read without Outlook (``docrepo/msg.py``).
    msg_bytes: bytes | None = None
    #: Where Outlook keeps it (EntryID and the store's StoreID), to put its task's name on it as a category (release 5.33).
    entry_id: str = ""
    store_id: str = ""
    #: Why it has no place, when matching it to Outlook's selection was refused as unsafe (release 5.93), for Save to say.
    place_note: str = ""
    #: Outlook's identifiers (the knowledge base's stage K8, release 5.101), read from its .msg or, field by field, from
    #: Outlook: its conversation index (hex, whose GUID is the conversation's key, ``docrepo.conversations``), Outlook's
    #: ConversationID (hex) and topic, the conversation index tracking flag (None when not known), and its Message-ID,
    #: In-Reply-To and References headers. "" for one not known.
    conversation_index: str = ""
    conversation_id: str = ""
    conversation_topic: str = ""
    conversation_tracking: bool | None = None
    message_id: str = ""
    in_reply_to: str = ""
    refs: str = ""
    #: Addresses, read from its .msg without Outlook (release 5.207, KB decision 77); nothing uses them yet. The sender's
    #: address, its kind ("smtp", "exchange" or "" for none) and the property it came by (``msg.SENDER_ROUTES``' keys, ""
    #: for none), for ``email-ids --dry-run``'s counts; the recipient table; and whether Outlook flagged it as sent by the
    #: mailbox's owner (None when the flags aren't there).
    sender_address: str = ""
    sender_kind: str = ""
    sender_route: str = ""
    recipients: list[Recipient] = field(default_factory=list)
    #: Rows of the recipient table that couldn't be read, or 1 when the table couldn't be listed (release 5.300, after a
    #: separate review): who it goes to isn't known whole then, and Log progress says so (release 5.325).
    recipients_unread: int = 0
    from_me: bool | None = None
    #: What kind of item it is (its message class, "IPM.Note" for an email) and whether it's a draft, read from its .msg
    #: without Outlook (release 5.334, decision 1637); "" and None when not known, as for one read field by field.
    message_class: str = ""
    draft: bool | None = None

    def text(self) -> str:
        """The email as it goes into the content text: its header lines, then its body."""
        head = [f"From: {self.sender}", *([f"Sent: {self.sent}"] if self.sent else []), *([f"To: {self.to}"] if self.to else []),
                f"Subject: {self.subject}"]
        return "\n".join(head) + "\n\n" + self.body.strip()


@dataclass
class FileRow:
    """A file, link or email added to the capture, with its description and choices. ``path`` is its original: a file's
    path, or a link (``links.is_link``), which has nothing to copy or read, so its choices are always off.

    ``save_a_copy`` keeps its name and means **saved** (release 5.145, the save or link plan's decisions 630 and 634): the
    file becomes a saved file of DocRepo's own, in the task's Files folder, rather than a linked file read where it is. An
    email's attachment is always saved and a picture stays with its capture (decision 629); a link and a folder are linked.

    An email's row (``email``) holds its text and becomes its .msg file (``msg_name``). Its description, if typed, is kept with the
    email in ``capture_emails``, not as a document's (round 7's item 93, release 5.74). Each part email
    layer 0 finds in it (``part``: an attachment, a link or a picture) is a row of its own, ``of`` that email, kept only
    while ``keep`` is ticked (mods log round 1, M0024)."""

    name: str
    path: str | None = None
    description: str = ""
    save_a_copy: bool = False
    extract: bool = False
    email: EmailItem | None = None
    part: layer0.Part | None = None
    of: EmailItem | None = None
    keep: bool = True
    #: The # task whose section the text cursor was in when it was added: where it goes if several # tasks split the note
    #: (the knowledge base's decision 30, release 5.32). An email's parts go with the email.
    section: str | None = None
    #: Release 5.206 (the design workspace's docs/mods/workspace-files-plan.md, decisions 914 to 917): what the owner
    #: answered when Save found DocRepo holds this file already, or likely a version of it (``docrepo.duplicates``):
    #: "use" (Use the one there), "replace" (Replace it) or "both" (Keep both), and the document it's about. "" when
    #: nothing was asked: a save with no window keeps both, as before.
    answer: str = ""
    match: str | None = None
    #: Release 5.214 (the design workspace's docs/mods/paths-glossaries-meetings-plan.md, decisions 923 to 925): False for a
    #: path DocRepo couldn't reach when it was added (a LAN drive or a synced folder that isn't there at that moment). It's
    #: kept as a linked file all the same: Save links it, reads nothing from it and asks nothing about it.
    found: bool = True
    #: Release 5.255 (the design workspace's docs/mods/notes-tasks-plan.md, release G, decision 1108): the key of its line
    #: in the content text, ``markup.placed_line``'s, for a picture pasted there (which has no row in the window) or a file
    #: dropped there. Save makes that line name the file's document (``markup.swap_placed``). "" for any other.
    placed: str = ""
    #: Release 5.256 (the design workspace's docs/mods/notes-tasks-plan.md, release H, decision 1111): for a marked-up copy,
    #: the picture it was first made from: another row of the same capture (the capture window's "… (original).png") or a
    #: document's ID (a notes page's picture). Save names it in capture.md's ``marked_from``. None for any other.
    marked_from: FileRow | str | None = None
    #: Release 5.324 (the design workspace's docs/mods/email-notes-2026-12-28-plan.md, decision 1599): the key a link to this
    #: file in the content text names it by (``<a href="capfile:9a1c3f20">``), "" until something links to it. Save makes
    #: each such link one to the file's document.
    link_key: str = ""

    @property
    def described(self) -> bool:
        """Whether the row needs a description and becomes a document: not an email's own row, nor an unticked part."""
        return self.email is None and self.keep


def marked_from_of(rows: list[FileRow], docs: Mapping[int, str]) -> dict[str, str]:
    """Each marked-up copy's document among a capture's rows, and the first picture's it was made from (release 5.256,
    decision 1111): ``FileRow.marked_from``, a row of the same capture or a document's ID, its document from ``docs`` (by
    the row). For capture.md's ``marked_from``."""
    out: dict[str, str] = {}
    for row in rows:
        made, first = docs.get(id(row)), row.marked_from
        first = docs.get(id(first)) if isinstance(first, FileRow) else first
        if made and first and first != made:
            out[made] = first
    return out


def default_description(row: FileRow, task_title: str | None) -> str:
    """What a description left empty becomes (mods log round 2, M0041): "*task* – Attached document – *file name*", with
    "Attached link" or "Attached picture" for those, or just the file name when the capture has no task."""
    kind = "picture" if row.part and row.part.kind == "picture" else "link" if is_link(row.path) else "folder" if is_folder(row.path) else "document"
    how = "Pasted" if row.part and row.part.pasted else "Attached"  # release 5.27, decisions 125 and 129
    return f"{task_title.strip()} – {how} {kind} – {row.name}" if task_title and task_title.strip() else row.name


def email_rows(email: EmailItem, rules: layer0.LinkRules | None = None) -> list[FileRow]:
    """An email's row, then a row for each part email layer 0 finds in it, ticked or not as layer 0 starts them. ``rules``
    are Settings' link lists (release 5.146, ``layer0.LinkRules.of``), which every caller reading an email passes."""
    return [FileRow(email.subject, email=email),
            *(FileRow(p.name, p.url or None, part=p, of=email, keep=p.keep) for p in layer0.find(email, rules).parts)]


@dataclass
class NewTaskFields:
    title: str = ""
    labels: list[str] = field(default_factory=list)  # names; one that doesn't exist yet is created
    inherit_labels: bool = True
    leads: list[Who] = field(default_factory=list)  # people on the list, or new names to add
    assignees: list[Who] = field(default_factory=list)
    due: str | None = None
    deadline: str | None = None
    deadline_desc: str | None = None
    urgent: bool = False
    meeting: bool = False
    state: str = "Not started"
    start: str | None = None
    reminder: str | None = None
    recurrence: str | None = None
    repeat_until: str | None = None
    lead_hours: float | None = None
    assignee_hours: float | None = None
    plant_event: bool = False  # release 5.9
    references: dict[str, str] = field(default_factory=dict)  # reference field values by name (release 5.9)
    key_dates: list[tasks.KeyDateRow] = field(default_factory=list)  # the new task's key dates (release 5.31)
    duration: int | None = None  # release 5.46: its length, whether it runs through weekends, and each role's rate
    calendar_days: bool = False
    lead_per_day: float | None = None
    assignee_per_day: float | None = None
    lead_per_week: float | None = None  # release 5.49
    assignee_per_week: float | None = None
    #: What it's made as (release 5.337, the design workspace's docs/mods/capture-two-parts-plan.md, decision 1672): one of
    #: ``kinds.MAKES``.
    kind: str = kinds.TASK
    #: Its first Latest update, the capture window's update line (decision 1676).
    current_status: str = ""
    #: Named in the capture window's item box (decision 1682): the notes' first line isn't the new task itself then, so a line
    #: with an operator there is an entry like any other's.
    named: bool = False


@dataclass
class CaptureDraft:
    """Everything in the capture window when Save is pressed."""

    content: str = ""
    task: str | None = None
    types: set[str] = field(default_factory=lambda: {"note"})
    files: list[FileRow] = field(default_factory=list)
    agenda: list[str] = field(default_factory=list)  # agenda targets: task or person IDs
    summary: str = ""
    summary_type: str | None = None
    #: A discussion's or meeting's transcript, pasted into its tab (release 5.170, decision 797): kept as ``transcript.md``
    #: in the meeting's Files, never in docs.db's rows or on the notes page, and never read for operators.
    transcript: str = ""
    new_task: NewTaskFields = field(default_factory=NewTaskFields)
    #: The Update fields, prefilled with the task's values; only those that differ are changed.
    update: dict[str, Any] = field(default_factory=dict)
    #: Update's key dates (release 5.31): the task's own, as changed in the window, or None when they weren't changed.
    update_key_dates: list[tasks.KeyDateRow] | None = None
    #: Make it a task: the unfiled capture the new task is made from. It's filed to the new task; no new capture is kept.
    from_capture: str | None = None
    #: A quick task (mods log round 2, M0039): with no task picked, the new task goes under the built-in Quick tasks. Since
    #: release 5.99 (the consolidation plan's decision 393) only Today's box, Make it a task and Ctrl+Shift+D's command make
    #: one: a New task with Today ticked is an ordinary new task on Today, a top-level task when no task is picked.
    quick: bool = False
    #: The content text is markup (mods log round 2, M0045; ``docrepo.markup``): it has formatting or lists.
    formatted: bool = False
    #: Meeting notes (release 5.8): the notes go on the meeting the picked task decides (``meeting_case``). This time's
    #: meeting of a regular meeting, or a new meeting, is made, named ``meeting_name`` (empty: the name it starts with).
    meeting: bool = False
    meeting_name: str = ""
    #: The past day the meeting was picked from (release 5.328, Another date…), "2026-10-02": a meeting Save makes starts then,
    #: as its notes are written late. Empty, or not a day gone by: it starts today.
    meeting_day: str = ""
    #: The meeting's agenda items ticked or unticked as discussed by hand, by ID; the rest follow the notes.
    agenda_ticks: dict[int, bool] = field(default_factory=dict)
    #: The agenda a new meeting's notes work through (release 5.223, decision 984): a person's or a task's ID, brought by
    #: a Today meeting's row linked to a person (a one-to-one) or to a task that isn't a meeting. A meeting task picked at
    #: the top has its own agenda instead (``meeting_agenda``).
    agenda_from: str | None = None
    #: The item cards' changes, by item key: {"0": {"off": True}, "2": {"title": "…", "due": "2026-10-23"}}.
    item_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Names picked from the @ and # lists, or kept with their IDs in the text: {"@tom becker": "P003", "#rigging plan": "T000012"}.
    refs: dict[str, str] = field(default_factory=dict)
    #: Made on a notes page (release 5.27): a picture pasted or a file dropped there. Its block is the line the page
    #: shows at the caret, so Save doesn't add one at the page's end.
    page_made: bool = False
    #: One of the captures a note split by # task makes (the knowledge base's decision 29, release 5.32): it isn't split
    #: again, and Add to agenda puts its task, with its text, on the agenda.
    split_part: bool = False
    #: A split note's files that go with more than one of its captures (release 5.165, decision 767), by ``id`` of their
    #: row: None until the first capture saves it, then its document, which the others link to. The parts share this.
    shared: dict[int, str | None] = field(default_factory=dict)
    #: Waiting on a reply picked in a State list (release 5.166, decision 762): who the saved task (the new task, else the
    #: updated one) waits on, by person ID; None when it wasn't picked. The wait's follow-up is the task's Reminder.
    waiting_on: list[str] | None = None
    #: A chain of tasks to make (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, decision 1305): their
    #: titles, top down, typed in the capture window's item box. Save makes them first, in its one transaction, the top
    #: one under ``task`` (top level when it's None), each next one under the one before; the capture then acts on the
    #: lowest as its picked task: a note goes on it, a new task goes under it. An update has no chain.
    chain: list[str] = field(default_factory=list)
    #: What each of ``chain`` is made as, one of ``kinds.MAKES`` (release 5.337, decision 1672); one it's too short for is a task.
    chain_kinds: list[str] = field(default_factory=list)
    #: What each of ``chain`` was given in its bubble (release 5.337, decision 1685): a ``tile_fields.Fields.dumps()``; "" is none.
    chain_fields: list[str] = field(default_factory=list)
    #: Where the tasks these meeting notes make go when the meeting has no place (release 5.343, the design workspace's
    #: docs/mods/work-and-places-plan.md, decisions 1735 and 1736): the item picked at Save's question, or None for Quick
    #: tasks, which is also what a save nobody could answer does.
    follow_ups_under: str | None = None
    #: Save's File the meeting there too: the meeting goes under ``follow_ups_under`` with them.
    file_meeting: bool = False
    #: Outlook events picked in the agenda box that weren't linked yet (release 5.231, decision 1001): each chip's value
    #: (``meetings.NewMeeting.value``), and the meeting task Save made for it, so a note split by # task makes it once.
    #: The parts share this.
    events_made: dict[str, str] = field(default_factory=dict)

    def words(self) -> str:
        """The content text's words, without its marks: what titles, descriptions and Parse and populate read."""
        content = self.content.strip()
        return markup.to_plain(content).strip() if self.formatted else content

    def lines(self) -> str:
        """The content text's words, line for line with the content text as it's kept: what items are read from."""
        content = self.content.strip()
        return markup.to_plain(content) if self.formatted else content

    def agenda_shown(self) -> bool:
        """Add to agenda applies with New task, with Update on a picked task, or with no task picked, and to each capture
        a split note makes."""
        return ("new_task" in self.types or ("update" in self.types and bool(self.task)) or (not self.task and not self.chain)
                or self.split_part)

    def own_task(self) -> str | None:
        """The capture's own task, whose page its note goes on: a note's or an update's picked task, not a new task's
        parent, nor a meeting's (items.read's ``own``). None while a chain's tasks are still to make: the lowest is its own
        once Save makes it (release 5.268)."""
        if self.chain:
            return None
        return self.task if self.task and not self.meeting and ("new_task" not in self.types or "update" in self.types) else None


@dataclass
class SaveResult:
    capture_id: str | None
    created_task: str | None
    updated_task: str | None
    changes: list[tasks.Change]
    added_people: list[str]
    message: str
    problems: list[str] = field(default_factory=list)
    agenda_targets: list[str] = field(default_factory=list)
    filed_capture: str | None = None  # Make it a task: the capture filed to the new task
    picked_task: str | None = None  # the task picked in the window
    # Release 5.8: the meeting the notes made, or went on; the items' captures; how many of each kind; agenda items discussed.
    meeting: str | None = None
    items: list[str] = field(default_factory=list)
    made: dict[str, int] = field(default_factory=dict)
    discussed: int = 0
    #: A note split by # task (release 5.32): each capture it made, in order. The fields above are the first one's.
    parts: list[SaveResult] = field(default_factory=list)
    #: Each email saved with a task, and the task, for its category in Outlook (release 5.33).
    filed_emails: list[tuple[EmailItem, str]] = field(default_factory=list)
    #: The lines whose items couldn't be made: they stay in the notes, as written (release 5.38, decision 205).
    unused: int = 0
    #: A note on a task's page, which is no capture (release 5.69, the notes workspace plan's decision 345): the task, and
    #: the headings it went under (the day's, or the page's own with the note's headings' words).
    noted_on: str | None = None
    noted_under: list[str] = field(default_factory=list)
    #: Save's Undo (release 5.91), set by the capture window when it can be undone (``can_undo``): it discards the capture
    #: and opens its form again as a draft.
    undo: Callable[[], bool] | None = field(default=None, repr=False)
    #: The documents whose saved file this save replaced (release 5.206, decision 917): each old one is in its task's
    #: ``Files\_old versions``.
    replaced: list[str] = field(default_factory=list)
    #: The tasks a chain made (release 5.268, decision 1305), top down: the capture's picked task is the last.
    chain_made: list[str] = field(default_factory=list)
    #: The Model read once the save and its writes were done (release 5.303, the design workspace's
    #: ``docs/mods/speed-plan.md``, decision 1485), for the window to keep as the shared one (``AppContext.keep``) rather
    #: than read docs.db again, as an ``edits.Outcome``'s ``model`` is. None when it was read inside a transaction.
    model: Model | None = field(default=None, repr=False, compare=False)
    #: Where the follow-ups of a meeting with no place went (release 5.343, decisions 1735 and 1736); None when it had one.
    placed: meeting_place.Placed | None = None


#: The reason a capture undone after its save is discarded with (release 5.91).
UNDONE = "undone"


def can_undo(r: SaveResult) -> bool:
    """Whether Save's Undo can take a save back whole (release 5.91): a capture that made no task, changed no field, put
    nothing on an agenda, made no items, wasn't split, discussed nothing and replaced no saved file (release 5.206: the
    old one is in ``_old versions``, which discarding the capture wouldn't undo) and made no chain's tasks (release 5.268).
    Discarding it then leaves nothing behind but the capture in the Discarded view. A save that did more has no Undo: the
    owner's choice on what it should take back is still to make."""
    return bool(r.capture_id) and not (r.created_task or r.updated_task or r.changes or r.agenda_targets or r.items or r.parts
                                       or r.discussed or r.noted_on or r.filed_capture or r.added_people or r.replaced
                                       or r.chain_made)


def meeting_case(model: Model, task_id: str | None) -> str:
    """Which meeting the notes go on (release 5.8): "regular" (this time's meeting, made as a subtask of the picked
    regular meeting), "oneoff" (the picked one-off meeting, as it is) or "new" (a new meeting, under the picked task)."""
    t = model.tasks.get(task_id) if task_id else None
    return "new" if not t or not t.meeting else "regular" if t.recurrence else "oneoff"


def meeting_agenda(model: Model, task_id: str | None, agenda_from: str | None) -> str | None:
    """The agenda a meeting's notes work through, whose ticked items close as Discussed: a picked meeting task's own; for
    a new meeting, ``agenda_from`` (release 5.223, decision 984), the person of a one-to-one or the task its Today row is
    linked to, while it's still there; else none."""
    if meeting_case(model, task_id) != "new":
        return task_id
    if agenda_from and (agenda_from in model.people if is_person(agenda_from) else agenda_from in model.tasks):
        return agenda_from
    return None


def _event_meeting(conn: sqlite3.Connection, settings: Settings, draft: CaptureDraft, value: str, at: datetime, via: str) -> str:
    """An Outlook event picked in the agenda box that wasn't linked (release 5.231, decision 1001): the meeting task its
    agenda lives on (decision 982), made now, with Meeting ticked, under the capture's picked task (top-level for a note
    split by # task, or with none; beside a picked meeting, under its home task, so it doesn't read as one of that meeting's
    times), its subject linked to it (``meeting_links``), all in the save's transaction. A one-off
    is named by its day and subject, its Start that day; a regular one is the subject, with its Recurrence and Start the
    day it next meets. One linked since it was picked (on Today, say) is that link's task or person instead."""
    if value in draft.events_made:
        return draft.events_made[value]
    new = meetings.new_meeting_of(value)
    if new is None:
        raise SaveError("That Outlook event can't be put on an agenda: pick it again.", "agenda")
    link = meetings.links(conn).get(meetings.subject_key(new.subject))
    linked = link.target if link is not None and conn.execute(
        "SELECT 1 FROM people WHERE id = ?" if link.person else "SELECT 1 FROM tasks WHERE id = ? AND discarded IS NULL",
        (link.target,)).fetchone() else None  # as meetings.live_target has it, without reading the whole model
    if linked is None:
        parent = draft.task if draft.task and not draft.split_part else None
        row = conn.execute("SELECT meeting FROM tasks WHERE id = ?", (parent,)).fetchone() if parent else None
        if row is not None and row["meeting"]:  # beside a meeting, not as one of its times
            home = meeting_home(conn, parent)
            above = conn.execute("SELECT meeting FROM tasks WHERE id = ?", (home,)).fetchone()
            parent = home if above is not None and not above["meeting"] else None
        linked = tasks.create_task(conn, settings, title=new.title, at=at, created_by=via, parents=[parent] if parent else [],
                                   meeting=True, start=new.day.isoformat(), recurrence=new.recurrence)
        meetings.set_link(conn, new.subject, linked, at)
        log.info("meeting %s made for an Outlook event's agenda", linked)
    draft.events_made[value] = linked
    return linked


def meeting_home(conn: sqlite3.Connection, meeting_id: str) -> str:
    """A meeting's home task (release 5.142, the notes consolidation plan's decision 610): the nearest task above it, by
    first parents, that isn't a meeting; with none, the topmost meeting (a regular meeting's series with no parent, or the
    meeting itself). Its follow-ups go under it, not under the meeting. A discarded task above it isn't one (release 5.343,
    decision 1740), and ``placed_home`` says when there's none."""
    def kind(x: str) -> str:
        row = conn.execute("SELECT meeting, collection, recurrence FROM tasks WHERE id = ?", (x,)).fetchone()
        return "place" if row is None or not row["meeting"] or row["collection"] else "series" if row["recurrence"] else "meeting"

    def above(x: str) -> list[str]:
        return [r["parent"] for r in conn.execute("SELECT p.parent FROM task_parents p JOIN tasks t ON t.id = p.parent"
                                                  " WHERE p.child = ? AND t.discarded IS NULL ORDER BY p.id", (x,))]

    return _home(meeting_id, kind, above)


def _home(meeting_id: str, kind: Callable[[str], str], above: Callable[[str], list[str]]) -> str:
    """``meeting_home``'s walk, over docs.db or a Model: the first place met going up by first parents, then by the others;
    with none, the topmost regular meeting; with none, the topmost meeting."""
    seen: set[str] = set()
    series = top = None
    stack = [meeting_id]
    walked_up = True  # still on the chain of first parents
    while stack:
        x = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        what = kind(x)
        if what == "place":
            return x
        if what == "series":
            series = x
        if walked_up:
            top = x
        parents = above(x)
        walked_up = walked_up and bool(parents)
        stack.extend(reversed(parents))
    return series or top or meeting_id


def follow_up_home(model: Model, task_id: str | None) -> str | None:
    """``meeting_home`` from a Model, for the item cards before Save (decision 610), Settle and the pages: a task that isn't
    a meeting is the new meeting's home; a meeting's (this time's of a regular meeting, or a one-off) is its own home task,
    or the topmost meeting with none; with no task picked, the new top-level meeting itself (None). ``follow_up_place``
    says when that's no place for them."""
    if not task_id or task_id not in model.tasks:
        return None

    def kind(x: str) -> str:
        t = model.tasks[x]
        return "place" if not t.meeting or t.collection else "series" if t.recurrence else "meeting"

    return _home(task_id, kind, lambda x: [p for p in model.parents_of(x) if p in model.tasks])


def follow_up_place(model: Model, task_id: str | None) -> str | None:
    """Where Meeting notes on ``task_id`` put their follow-ups, or None with no place for them (release 5.343, decision
    1735): no item picked, or a one-off meeting with nothing above it but such meetings. Save asks, then."""
    home = follow_up_home(model, task_id)
    return home if home is not None and kinds.is_line(model, model.tasks[home]) else None


def placed_home(conn: sqlite3.Connection, meeting_id: str) -> str | None:
    """``meeting_home``, or None when the meeting has no place (release 5.343, decision 1735): all there is above it, if
    anything, is one-off meetings, so its follow-ups go where the owner says at Save, or in Quick tasks, never under it."""
    home = meeting_home(conn, meeting_id)
    row = conn.execute("SELECT meeting, collection, recurrence FROM tasks WHERE id = ?", (home,)).fetchone()
    return None if row is not None and row["meeting"] and not row["collection"] and not row["recurrence"] else home


#: A new meeting under a task that isn't a meeting starts named by today's date and this word, "2026-12-03 Discussion"
#: (release 5.241, the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decision 1070).
DISCUSSION = "Discussion"


def held_day(typed: str, today: date) -> date | None:
    """The past day a meeting was held, as the capture kept it (``CaptureDraft.meeting_day``): None when there's none, or it
    isn't a day before ``today``."""
    try:
        day = date.fromisoformat(typed)
    except ValueError:
        return None
    return day if day < today else None


def meeting_name(model: Model, task_id: str | None, today: date) -> str:
    """The name the meeting starts with: a regular meeting's occurrence by its day, "2026-10-08 Business team meeting"
    (release 5.216, decision 935; "Business team meeting 8 Oct" before it), a one-off meeting's own title, since it's the
    meeting itself. A new meeting under a task that isn't a meeting is a discussion named by its day (release 5.241,
    decision 1070), "2026-12-03 Discussion", then "2026-12-03 Discussion 2" and on when the task already has one of that
    name, not discarded, so Save needs no name typed. With no task, none: a top-level meeting is named by hand."""
    case = meeting_case(model, task_id)
    if case == "regular":
        return meetings.name_with_day(today, model.task(task_id).title)
    if case == "oneoff":
        return model.task(task_id).title
    if not task_id or task_id not in model.tasks:
        return ""
    first = meetings.name_with_day(today, DISCUSSION)
    taken = {model.tasks[c].title for c in model.children_of(task_id) if c in model.tasks and not model.tasks[c].discarded}
    name, n = first, 1
    while name in taken:
        n += 1
        name = f"{first} {n}"
    return name


def item_names(model: Model, settings: Settings, refs: dict[str, str] | None = None) -> items.Names:
    """The people and tasks the content text's operators can name."""
    return items.names_of(model, _parse_people(model, settings), refs, settings.reference_fields, len(workday_numbers(settings.workdays)))


def read_draft(model: Model, settings: Settings, draft: CaptureDraft, today: date, names: items.Names | None = None) -> items.Reading:
    """The content text's items, as Save reads them."""
    is_new = "new_task" in draft.types
    return items.read(draft.lines(), names or item_names(model, settings, draft.refs), today, labels=_parse_labels(model), events=settings.event_words,
                      home=bool(draft.task) or is_new or draft.meeting, new_task=is_new and not draft.new_task.named,
                      overrides=draft.item_overrides, own=draft.own_task())


def msg_name(position: int) -> str:
    """The file a capture's email is saved as, by its place among the capture's emails: email.msg, then email 2.msg and
    so on (release 5.26.1: before it, every email went to email.msg, which Outlook overwrites, so only the last was kept)."""
    return "email.msg" if position == 0 else f"email {position + 1}.msg"


def attachment_name(name: str, taken: set[str]) -> str:
    """An email attachment's file name in its capture's attachments folder: cleaned of characters Windows forbids, and
    unique within the capture in any case, so a second email's image001.png is image001 (2).png (release 5.26.1).
    The attachment's document takes this name, so its file is always found by it."""
    clean = _FORBIDDEN.sub("", name).rstrip(". ") or "attachment"
    stem, dot, ext = clean.rpartition(".")
    if not dot:
        stem, ext = ext, ""
    ext = f".{ext}" if ext else ""
    lowered = {t.lower() for t in taken}
    candidate, n = stem + ext, 2
    while candidate.lower() in lowered:
        candidate = f"{stem} ({n}){ext}"
        n += 1
    return candidate


def quick_task_draft(model: Model, settings: Settings, line: str, today: date, on_today: bool = True) -> CaptureDraft:
    """A quick task from one line (mods log round 2, M0039): Parse and populate reads it as a new task, so "Call the vendor
    about seals by Fri" gets its title and Due date. Only people already on the list are kept: a one-liner adds no one.
    ``on_today`` puts it on Today; Make it a task, on a note already there, leaves that to the note's own item."""
    # A line's own ** parameters aren't for Parse and populate: Save fills them in, and the title leaves them out.
    r = parse_capture(items.without_params(line, item_names(model, settings)), "new_task", today, _parse_people(model, settings), _parse_labels(model),
                      settings.event_words)

    def iso(d: date | None) -> str | None:
        return d.isoformat() if d else None

    fields = NewTaskFields(
        title=r.title or first_sentence(plain_text(line)) or line.strip(), labels=list(r.labels), leads=[w for w in r.leads if w.id],
        assignees=[w for w in r.assignees if w.id], due=iso(r.due), deadline=iso(r.deadline), deadline_desc=r.deadline_desc or None,
        reminder=iso(r.reminder), start=iso(r.start), recurrence=r.recurrence or None, urgent=r.urgent,
        lead_hours=float(r.lead_hours) if r.lead_hours else None, assignee_hours=float(r.assignee_hours) if r.assignee_hours else None,
    )
    return CaptureDraft(content=line.strip(), types={"new_task"}, agenda=[TODAY] if on_today else [], new_task=fields, quick=True)


def _and_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _check(draft: CaptureDraft, task_exists: bool, today: date | None = None) -> None:
    is_new, is_upd = "new_task" in draft.types, "update" in draft.types
    content = draft.words()
    has_body = bool(content or draft.files or draft.summary.strip() or draft.transcript.strip())
    targets = draft.agenda if draft.agenda_shown() else []
    if draft.task and not task_exists:
        raise SaveError(f"There's no task {draft.task}.", "task")
    if is_new and not draft.new_task.title.strip() and not content and not any(f.email for f in draft.files):
        raise SaveError("A new task needs a title or some content text.", "title")
    if is_upd and not draft.task:
        raise SaveError("Pick a task to update first.", "task")
    if not draft.types:
        raise SaveError("Check Note, New task or Update.", "content")
    if draft.waiting_on is not None and not draft.waiting_on:  # release 5.166, decision 762
        raise SaveError("Who are you waiting on? Add a name from People in Waiting on, or pick another state.", "waiting")
    if not is_new and not is_upd and not has_body:
        raise SaveError("There's nothing to save yet. Type or paste something, or add a file or an email.", "content")
    if targets and not is_new and not is_upd and not draft.task and not content:
        raise SaveError("A note on an agenda needs some content text: it's what goes on the agenda.", "content")
    if any(x.startswith(meetings.EVENT) and meetings.new_meeting_of(x) is None for x in targets):  # release 5.231
        raise SaveError("That Outlook event can't be put on an agenda: pick it again.", "agenda")
    past = next((n for n in map(meetings.new_meeting_of, targets) if n is not None and not n.recurrence and today and n.day < today), None)
    if past is not None:  # a one-off's day gone by (a draft kept overnight, say): its meeting has been held (release 5.231)
        raise SaveError(f"{past.title} has been held, so it takes no agenda: take it off, or pick a meeting to come.", "agenda")


def _meeting_named(model: Model, draft: CaptureDraft, today: date) -> str:
    """The meeting's name, typed or the one it starts with; refused with neither."""
    name = draft.meeting_name.strip() or meeting_name(model, draft.task, today)
    if not name:
        raise SaveError("Name the meeting first: Save makes it as a task.", "meeting")
    return name


def check_form(model: Model, draft: CaptureDraft, today: date) -> None:
    """What Save would refuse on a meeting's form, for the capture window to say before it asks where the follow-ups go
    (release 5.343, decision 1735): the same refusals, in the same words. Anything else is ``save_capture``'s to say."""
    if draft.meeting and not draft.chain:
        _check(replace(draft, types={"note"}, agenda=[]), draft.task in model.tasks, today)
        _meeting_named(model, draft, today)


# ---- a note split by # task (the knowledge base's phase 0, decisions 29 and 30; release 5.32) ----
def goes_with(row: FileRow, files: list[FileRow], task_ids: list[str]) -> list[str | None]:
    """Which captures of a split note a file goes with (decision 30, as release 5.165's decision 767 amends it), by their
    tasks, None for the one for the lines under no # task. ``task_ids`` are the tasks the note names, in the order of
    their parts. A file added in a # section goes with that section's tasks (``section`` holds their IDs, the first the
    section's own; a pick by hand holds one); a file added outside any section goes with every task named; one moved to
    Unfiled by hand (``items.UNFILED``), or with no task named, with the unfiled one. An email's parts go with the email."""
    top = row if row.of is None else next((r for r in files if r.email is not None and r.email is row.of), row)
    if top.section == items.UNFILED:
        return [None]
    mine = [t for t in (top.section or "").split() if t in task_ids]
    if mine:
        return mine
    return list(task_ids) or [None]


def held_text(files: list[FileRow]) -> str:
    """What a capture's files are, in words: "2 emails, 1 file and 1 link", or "" for none. An email's parts count with it."""
    emails = sum(r.email is not None for r in files)
    links = sum(r.of is None and r.email is None and is_link(r.path) for r in files)
    folders = sum(r.of is None and r.email is None and is_folder(r.path) for r in files)
    others = sum(r.of is None and r.email is None and not keeps_no_text(r.path) for r in files)
    return _and_list([f"{n} {word}{'s' if n != 1 else ''}" for n, word in ((emails, "email"), (others, "file"), (folders, "folder"), (links, "link")) if n])


def split_parts(draft: CaptureDraft, reading: items.Reading, read_part: Callable[[CaptureDraft], items.Reading]) -> list[CaptureDraft] | None:
    """A note that names several # tasks, with no task picked and outside meeting notes, as one draft per task, then one
    for the lines and files under no # task, when there are any (decisions 29 and 30). None when it isn't split.
    ``read_part`` reads a part's items, so the item cards' changes carry over to them."""
    if draft.task or draft.chain or draft.meeting or draft.from_capture or draft.split_part or draft.types != {"note"}:
        return None
    if len(items.named_tasks(reading)) < 2:
        return None
    secs, rest = items.sections(reading)
    source = (draft.content.strip() if draft.formatted else draft.words()).split("\n")
    # Every task a section's heading or note names has a part, in the order its section comes: one named beside the
    # section's own (#Installation #Rigging plan) holds only the files that go with it (decision 767).
    task_ids = list(dict.fromkeys(t for sec in secs for t in sec.tasks or [sec.task]))
    lines_of = {sec.task: sec.lines for sec in secs}
    goes = {id(r): goes_with(r, draft.files, task_ids) for r in draft.files}
    if draft.formatted:  # a file a part's lines link to goes with that part too, so its link has its document (release 5.324)
        for task, numbers in [*lines_of.items(), (None, rest)]:
            text = "\n".join(source[n] for n in numbers if n < len(source))
            for r in draft.files:
                if r.link_key and markup.held_link(r.link_key) in text and task not in goes[id(r)]:
                    goes[id(r)] = [*goes[id(r)], task]
    shared: dict[int, str | None] = {key: None for key, where in goes.items() if len(where) > 1}

    def part(task: str | None, numbers: list[int]) -> CaptureDraft:
        lines: list[str] = []
        moved: dict[int, int] = {}  # a line's number in the whole text, to its number in the part's
        for n in numbers:
            if lines and n - 1 not in moved and lines[-1].strip():
                lines.append("")  # two pieces of one task's part are kept apart by an empty line
            moved[n] = len(lines)
            lines.append(source[n] if n < len(source) else "")
        lead = next((i for i, line in enumerate(lines) if line.strip()), 0)  # the empty lines the part's text loses at its start
        out = replace(draft, content="\n".join(lines[lead:]).rstrip(), task=task, agenda=list(draft.agenda), item_overrides={},
                      split_part=True, files=[r for r in draft.files if task in goes[id(r)]], shared=shared)
        if draft.item_overrides:
            mine = {it.line: it.key for it in read_part(out).items}
            for key, change in draft.item_overrides.items():
                it = next((x for x in reading.items if x.key == key), None)
                if it is not None and it.line in moved and moved[it.line] - lead in mine:
                    out.item_overrides[mine[moved[it.line] - lead]] = dict(change)
            if items.PEOPLE_KEY in draft.item_overrides:  # the new people unticked (release 5.92) hold for every part
                out.item_overrides[items.PEOPLE_KEY] = dict(draft.item_overrides[items.PEOPLE_KEY])
        return out

    def empty(p: CaptureDraft) -> bool:  # only # headings, and no files: nothing to keep
        return not p.files and all(not L.raw.strip() or L.heading for L in read_part(p).lines)

    parts = [p for p in (part(task, lines_of.get(task, [])) for task in task_ids) if not empty(p)]
    leftover = part(None, rest)
    if leftover.words().strip() or leftover.files:
        parts.append(leftover)
    return parts if any(p.task for p in parts) else None


def _save_split(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, parts: list[CaptureDraft], at: datetime) -> SaveResult:
    """Save each capture a split note makes (release 5.32), all checked first, so none is saved when one can't be."""
    model = Model(conn)
    for p in parts:
        _check(p, p.task is None or p.task in model.tasks, at.date())
    results = [save_capture(conn, data_root, fs, settings, p, at) for p in parts]
    made: dict[str, int] = {}
    for r in results:
        for kind, n in r.made.items():
            made[kind] = made.get(kind, 0) + n
    first = results[0]
    out = SaveResult(first.capture_id, None, None, [], list(dict.fromkeys(name for r in results for name in r.added_people)), "",
                     problems=[x for r in results for x in r.problems], agenda_targets=first.agenda_targets, picked_task=parts[0].task,
                     items=[c for r in results for c in r.items], made=made, parts=results,
                     filed_emails=[x for r in results for x in r.filed_emails], unused=sum(r.unused for r in results))
    model = Model(conn)
    kept = [(p, r) for p, r in zip(parts, results) if r.capture_id]
    said = [f"{r.capture_id}, {'a note on ' + model.task(p.task).title if p.task else 'an unfiled note'}"
            + (f" with {held}" if (held := held_text(p.files)) else "") for p, r in kept]
    # A part of text alone is no capture: it's on its task's page (release 5.69).
    noted = [model.task(r.noted_on).title for r in results if r.noted_on]
    out.noted_on = next((r.noted_on for r in results if r.noted_on), None)
    text = " ".join(
        [f"Added to the notes of {_and_list(noted)}, one part per #task."] * bool(noted)
        + [f"Saved {len(kept)} capture{'s' if len(kept) != 1 else ''}{', one per #task' if not noted else ''}: {'; '.join(said)}."] * bool(kept))
    if out.agenda_targets:
        others = [model.target_name(x) for x in out.agenda_targets if x != TODAY]
        text += " Each is on " + " and ".join(["Today"] * (TODAY in out.agenda_targets) + [f"the agenda of {_and_list(others)}"] * bool(others)) + "."
    counts = [f"{n} {items.KIND_NAMES[k].lower()}{'s' if n > 1 else ''}" for k, n in made.items() if n]
    if counts:
        text += f" Made {_and_list(counts)} from their entries."
    if out.unused:
        text += f" {_unused_text(out.unused)}"
    if out.added_people:
        text += f" Added {' and '.join(out.added_people)} to people."
    out.message = text
    log.info("note split by #task into %s", ", ".join(r.capture_id or (f"{r.noted_on}'s page" if r.noted_on else "(none kept)") for r in results))
    return out


def save_capture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, draft: CaptureDraft, at: datetime,
                 model: Model | None = None) -> SaveResult:
    """Save what's in the capture window. Raises SaveError, changing nothing, if something is missing.

    Since release 5.303 (the design workspace's ``docs/mods/speed-plan.md``, decision 1485) docs.db is read once before
    the save (none when ``model``, the caller's, is docs.db as it is: ``edits.model_now``) and once after its records,
    inside the transaction, as capture.md needs; that Model serves every step after the commit, and is read again only
    where a step wrote what it holds (a file's text read, a wait ended), each step brought up to date for what the steps
    before it wrote (``edits.brought_up``). The last is the result's ``model``. A save read every table 5 to 10 times."""
    if draft.chain:
        return _save_chain(conn, data_root, fs, settings, draft, at)
    if draft.from_capture:
        draft.types = {"new_task"}
    for row in draft.files:
        if keeps_no_text(row.path):
            row.save_a_copy = row.extract = False  # DocRepo keeps only a link's address (mods log round 1, M0001), or a folder's place
        if row.part and row.part.kind == "picture":
            # A picture has no text to read, and stays with its capture, shown on its notes page (release 5.145, decision 629).
            row.save_a_copy = row.extract = False
        elif row.part and row.part.kind == "attachment":
            row.save_a_copy = True  # an email's attachment is always saved in DocRepo (decision 629)
        if not row.found:
            row.save_a_copy = row.extract = False  # nothing to copy or read: it's linked to where it is (release 5.214, decision 923)
    if draft.meeting:
        draft.types, draft.agenda = {"note"}, []  # meeting notes are a note on the meeting
    is_new, is_upd, is_note = ("new_task" in draft.types, "update" in draft.types, "note" in draft.types)
    t = draft.task
    task_row = conn.execute("SELECT title FROM tasks WHERE id = ?", (t,)).fetchone() if t else None
    _check(draft, task_row is not None, at.date())
    model0 = edits.model_now(conn, model)
    case = meeting_case(model0, t) if draft.meeting else ""
    meet_name = _meeting_named(model0, draft, at.date()) if draft.meeting else ""
    words = draft.words()
    # A picture or a file line among the words (release 5.255) is markup, with words or not.
    formatted = draft.formatted and (bool(words) or markup.has_placed(draft.content))
    content = draft.content.strip() if formatted else words
    if formatted and not any(r.link_key for r in draft.files):
        # A link to a file taken off again is its words, on every path a save takes (release 5.324): one that keeps a
        # capture gives the others their documents below.
        content = markup.swap_files(content, {})
    emails = [f.email for f in draft.files if f.email]
    # Items (release 5.8): read from the content text's words, never from an email. capture.md keeps each @ and # with
    # its ID; titles read the words without the operators.
    names = item_names(model0, settings, draft.refs)
    labels = _parse_labels(model0)
    reading = None if draft.from_capture else read_draft(model0, settings, draft, at.date(), names)
    # Several # tasks, with no task picked, split a note into a capture per task (release 5.32).
    parts = split_parts(draft, reading, lambda p: items.read(p.lines(), names, at.date(), labels=labels, events=settings.event_words,
                                                            home=bool(p.task), overrides=p.item_overrides, own=p.own_task())) if reading else None
    if parts:
        return _save_split(conn, data_root, fs, settings, parts, at)
    if is_new and draft.new_task.kind == kinds.PROJECT and (draft.new_task.recurrence or draft.new_task.meeting or _makes_routine(reading)):
        raise SaveError(tasks.NOT_A_PROJECT, "content")  # as ``create_task`` says, before anything is made (release 5.337)
    own = items.self_fields(reading, names) if reading and is_new else None
    # capture.md keeps the markup, with each email's text escaped so it reads as itself; the rest reads the words.
    full_content = "\n\n".join([items.store(content, names, formatted)] * bool(content)
                               + [markup.escape(e.text()) if formatted else e.text() for e in emails])
    full_words = "\n\n".join([words] * bool(words) + [e.text() for e in emails])
    title_words = "\n\n".join([items.words(words, names)] * bool(words) + [e.text() for e in emails])
    # A new task's title and description leave out the lines that only fill its fields (release 5.38).
    own_words = items.without_params(words, names)
    task_words = "\n\n".join([items.words(own_words, names)] * bool(own_words) + [e.text() for e in emails])
    summary = draft.summary.strip()
    targets = list(dict.fromkeys(draft.agenda)) if draft.agenda_shown() else []
    not_on_today: list[str] = []  # collections Today was ticked for, left off it (release 5.167)
    # A note on a task, of text alone, is no capture (release 5.69, the notes workspace plan's decisions 341 and 345): its
    # text goes on the task's page, and its items are made as before. A file, an email, a link or a summary makes it a
    # capture still, a record of what arrived; so do an update, a new task and meeting notes.
    page_note = (is_note and not is_new and not is_upd and not draft.meeting and bool(t) and bool(content) and not draft.files
                 and not summary and not draft.page_made and not draft.from_capture)
    transcript = draft.transcript.strip("\n") + "\n" if draft.transcript.strip() else ""  # one line end at its close
    keep = bool(content or draft.files or summary or transcript) and not draft.from_capture and not page_note
    when, day = stamp(at), at.date().isoformat()
    source_capture = model0.captures.get(draft.from_capture) if draft.from_capture else None  # nothing's written since model0
    if draft.from_capture and source_capture is None:
        raise SaveError(f"There's no capture {draft.from_capture}.", "content")
    # Make it a task rewrites the capture's own capture.md, with its own content text, not the window's.
    source_content = captures.read_content(data_root, source_capture) if source_capture else None
    filed_copies: list[tuple[str, str]] = []
    added_people: list[str] = []
    documents: list[tuple[str, FileRow, Attachment | None]] = []  # (document ID, its row, the attachment it came from)
    copies: list[tuple[str, str]] = []  # (document ID, file name) for saved files in the task's Files folder
    changes: list[tasks.Change] = []
    created = None
    quick_task = is_new and not t and not draft.from_capture and draft.quick  # decision 393: Today alone doesn't make one
    holder_title = task_row["title"] if task_row else None  # the task the files belong to, for descriptions left empty
    said, said_doc = "", None  # the transcript's file name and document (release 5.170)
    # Replace it (release 5.206, decision 917): each saved file a new one takes the place of, and where each document's new
    # saved file goes when that's another task's Files folder than the capture's.
    replacing: list[_Replacing] = []
    places: dict[str, str] = {}
    old_notes: list[str] = []
    # The old files moved to _old versions: any failure before the transaction has committed, the commit's own included,
    # moves them back before it goes on (the review of 2026-11-30, ruling 8).
    moved_old: list[tuple[Path, Path]] = []
    left_out: list[str] = []  # rows left out because another row replaces their document, said as problems
    marked: dict[str, str] = {}  # each marked-up copy's document, and the first picture's it was made from (release 5.256)
    with _put_back_on_failure(fs, data_root, moved_old), transaction(conn):
        capture_id = next_id(conn, "C") if keep else None
        via = capture_id or draft.from_capture or "Capture window"

        def person(w: Who) -> str:
            if w.id:
                return w.id
            note = f"Added on {day} {'from ' + capture_id if capture_id else 'in the capture window'}. Aliases and hours aren't set yet."
            person_id, new = people.find_or_add(conn, w.name, note)
            if new:
                added_people.append(w.name.strip())
            return person_id

        if is_new:
            nt = draft.new_task
            for name in nt.labels:
                if conn.execute("SELECT 1 FROM labels WHERE name = ?", (name.strip(),)).fetchone() is None:
                    people.add_label(conn, name)
            source = full_words
            # With operators on its first line (release 5.8), that line without them gives the title, and its @ and #
            # fill the new task's people and parents.
            title = nt.title.strip() or title_from(conn, task_words, at, settings, own.text if own and own.any else "")
            holder_title = title
            parents = [t] if t else [quick.ensure_parent(conn, settings, at)] if quick_task else []
            parents += [p for p in (own.tasks if own else []) if p not in parents]
            leads = list(dict.fromkeys([person(w) for w in nt.leads] + [person(x.who()) for x in (own.leads if own else [])]))
            assignees = list(dict.fromkeys([person(w) for w in nt.assignees] + [person(x.who()) for x in (own.assignees if own else [])]))
            # Its description is its text's first line, as the text goes on its notes page (decision 115). Make it a task
            # keeps the window's whole text: the page gets the capture's own, so the window's would be kept nowhere else.
            described = first_line(plain_text(own_words)) if words and not draft.from_capture else plain_text(source)
            if nt.named and reading and reading.first_is_entry():  # an entry's line, not the item's own words (release 5.337)
                described = ""
            created = tasks.create_task(
                conn, settings, title=title, at=at, created_by=via, parents=parents, description=described,
                # Start left at today is no Start, except for a plant event, whose given Start makes it a range (release 5.30).
                state=nt.state, start=nt.start if nt.start and (nt.start != day or nt.plant_event) else None, due=nt.due, deadline=nt.deadline,
                deadline_desc=nt.deadline_desc, reminder=nt.reminder, recurrence=nt.recurrence, repeat_until=nt.repeat_until,
                urgent=nt.urgent, meeting=nt.meeting, leads=leads, assignees=assignees,
                lead_hours=nt.lead_hours, assignee_hours=nt.assignee_hours, labels=nt.labels, inherit_labels=nt.inherit_labels,
                plant_event=nt.plant_event or bool(own and own.plant_event), references=nt.references, duration=nt.duration,
                calendar_days=nt.calendar_days, lead_per_day=nt.lead_per_day, assignee_per_day=nt.assignee_per_day,
                lead_per_week=nt.lead_per_week, assignee_per_week=nt.assignee_per_week,
                current_status=nt.current_status.strip(), **kinds.making_values(nt.kind),
            )
            if nt.key_dates:  # its key dates (release 5.31), logged as the capture's
                tasks.add_key_dates(conn, created, nt.key_dates, at=at, via=via)
        # Meeting notes (release 5.8): this time's meeting of a regular meeting, or a new meeting, is made first, and
        # the notes go on it. It stays In progress until it's closed by hand. Its day is its Start, and it has no Due
        # (release 5.82): a meeting isn't something to get done, so it stays off Today and the due lists.
        # One picked from a past day in Outlook starts on that day (release 5.328).
        # The agenda the notes worked through: the meeting's own, or, for a new meeting, the one its row brought (5.223).
        agenda_task = meeting_agenda(model0, t, draft.agenda_from) if draft.meeting else None
        meeting_made = None
        if draft.meeting and case != "oneoff":
            held = held_day(draft.meeting_day, at.date()) or at.date()
            meeting_made = tasks.create_task(
                conn, settings, title=meet_name, at=at, created_by=via, parents=[t] if t else [], state="In progress", meeting=True,
                start=held.isoformat(),
                description=f"{task_row['title'] + ', ' if task_row else ''}{long_date(held, at.date())}. Its notes are in its raw text log.")
            t = meeting_made
            holder_title = meet_name
        if source_capture and created:
            filed_copies = edits.file_capture_records(conn, source_capture.id, created, at, data_root)
            if summary and not source_capture.summary:
                conn.execute("UPDATE captures SET summary = ?, summary_type = ? WHERE id = ?", (summary, draft.summary_type, source_capture.id))
        if is_upd and t:
            update = dict(draft.update)
            for key in ("leads", "assignees"):
                if key in update:
                    update[key] = [person(w) if isinstance(w, Who) else w for w in update[key]]
            changes = tasks.update_task(conn, settings, t, at=at, via=via, **update)
            if draft.update_key_dates is not None:  # its key dates as changed in the window (release 5.31)
                changes += tasks.set_key_dates(conn, t, draft.update_key_dates, at=at, via=via, settings=settings)
            if not is_new and not keep and not changes and not targets and not draft.waiting_on:
                raise SaveError("There's nothing to save yet. Change a field, add an agenda, or type the update in the content text.", "content")
        if capture_id:
            first_file = next((f.name for f in draft.files if f.described), None)
            source_kind = "outlook_email" if emails else "file_path" if any(not is_link(f.path) for f in draft.files) else "typed"
            captures.add_capture(
                conn, capture_id=capture_id, saved=when, source=source_kind,
                types=[k for k in TYPE_ORDER if k in draft.types and (k != "update" or t)],
                title=f"Notes of {meet_name}" if draft.meeting else capture_title(source_kind, title_words, first_file, capture_id),
                task=t, created_task=created, formatted=formatted,
                summary=summary or None, summary_type=draft.summary_type if summary else None,
                email_layer_0=" ".join(email_layer0_line(e, draft.files, layer0.LinkRules.of(settings)) for e in emails) or None,
                item="notes" if draft.meeting else None, meeting=meeting_made, page_made=draft.page_made,
            )
            # Each email, with what's typed on its row (round 7's item 93, release 5.74), named as the files below are written.
            for position, row in enumerate(f for f in draft.files if f.email):
                e = row.email
                # With Outlook's identifiers (stage K8, release 5.101), so its conversation follows this capture's task, and
                # where it is in Outlook (release 5.93), so filing the capture later can mark it with its task, as a save does.
                captures.add_email(conn, capture_id, position, file=msg_name(position) if e.msg_bytes is not None or e.save_msg else None,
                                   subject=e.subject, sender=e.sender, sent=e.sent, description=row.description.strip() or None,
                                   identifiers=conversations.identifier_values(e), entry_id=e.entry_id, store_id=e.store_id)
            attachment_names: set[str] = set()
            # Each row's answer (release 5.206), checked for the whole capture first: a document being replaced is touched by
            # its Replace row alone, and any other row that reaches it is left out (the review of 2026-11-30, ruling 1).
            answers = _answers(model0, draft, data_root)
            being_replaced = {a.doc for a in answers.values() if a.place is not None}
            # Each line of the content text a picture or a file holds (release 5.255): its document, and its name.
            placed: dict[str, tuple[str, str]] = {}
            linked: dict[str, str] = {}  # each file the text links to by its key, and its document (release 5.324)
            row_docs: dict[int, str] = {}  # each row's document, by the row (release 5.256: a marked-up copy's marked_from)

            def put_in_place(row: FileRow, doc: str) -> None:
                row_docs[id(row)] = doc
                if row.link_key:
                    linked[row.link_key] = doc
                if row.placed:
                    placed[row.placed] = (doc, str(conn.execute("SELECT name FROM documents WHERE id = ?", (doc,)).fetchone()["name"]))

            for position, row in enumerate(draft.files):
                if not row.described:
                    continue  # an email's own row is its text and its .msg file; an unticked part is left out
                if draft.shared.get(id(row)):
                    # A file of a split note that goes with several # tasks (release 5.165, decision 767): one document,
                    # saved once, with the first task named, and linked to this capture too, so it's on each task's page.
                    doc = str(draft.shared[id(row)])
                    if not conn.execute("SELECT 1 FROM capture_documents WHERE capture = ? AND document = ?", (capture_id, doc)).fetchone():
                        captures.link_document(conn, capture_id, doc, save_a_copy=row.save_a_copy, extract=row.extract)
                    put_in_place(row, doc)
                    continue
                typed = row.description.strip()
                desc = typed or default_description(row, holder_title)
                row.description = desc
                answered = answers.get(id(row))
                if answered is not None:
                    # Release 5.206 (decisions 916 and 917): a file DocRepo holds already, or a version of one. The document
                    # that's there keeps its own description unless the row's was typed.
                    doc = answered.doc
                    if typed:
                        conn.execute("UPDATE documents SET description = ? WHERE id = ?", (typed, doc))
                    a = row.part.attachment if row.part and row.part.attachment else None
                    if answered.place is not None:  # Replace it: the new file becomes the document's saved file
                        if a is not None:
                            name = attachment_name(a.name, attachment_names)
                            attachment_names.add(name)
                            captures.add_attachment(conn, capture_id, name)
                            conn.execute("UPDATE documents SET name = ?, original = NULL, capture = ? WHERE id = ?", (name, capture_id, doc))
                        else:
                            conn.execute("UPDATE documents SET name = ?, original = ? WHERE id = ?", (row.name, row.path, doc))
                        replacing.append(_Replacing(doc, answered.place, answered.olds, position))
                        documents.append((doc, row, a))
                    # Use the one there links the capture to it, with no new copy; Replace it saves the new file (ruling 10).
                    _link_answered(conn, capture_id, doc, saved=answered.place is not None, extract=row.extract)
                    if id(row) in draft.shared:
                        draft.shared[id(row)] = doc
                    put_in_place(row, doc)
                    continue
                if row.part and row.part.attachment:
                    # An email's attachment or picture (email layer 0), under a name no other attachment of the capture has
                    # (release 5.26.1). An attachment is a saved file, in the task's Files folder (release 5.145, decision
                    # 629); a picture, or an unfiled capture's attachment, is in the capture's attachments folder.
                    a = row.part.attachment
                    name = attachment_name(a.name, attachment_names)
                    attachment_names.add(name)
                    doc = captures.add_document(conn, name=name, description=desc, capture=capture_id)
                    captures.add_attachment(conn, capture_id, name)
                    captures.link_document(conn, capture_id, doc, save_a_copy=row.save_a_copy, extract=row.extract)
                    documents.append((doc, row, a))
                    if id(row) in draft.shared:
                        draft.shared[id(row)] = doc
                    put_in_place(row, doc)
                    continue
                link = is_link(row.path)  # a link is matched exactly; a path in any case, as Windows does
                same = "original = ?" if link else "lower(original) = lower(?)"
                existing = conn.execute(f"SELECT id FROM documents WHERE {same}", (row.path,)).fetchone()  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
                if existing and str(existing["id"]) in being_replaced:
                    # Its document is being replaced by another row of this capture, which alone touches it (ruling 1). A row
                    # answered Keep both is a document of its own, saved or linked as the row says, so what it holds is kept;
                    # any other is left out, and said (the second review of 2026-11-30, 1).
                    if row.answer == BOTH:
                        existing = None
                    else:
                        by = next(a.by for a in answers.values() if a.doc == str(existing["id"]) and a.place is not None)
                        left_out.append(f"{row.name} wasn't added: {by} replaces it in this capture.")
                        log.info("capture %s: a row on %s left out, as another row replaces it", capture_id, existing["id"])
                        continue
                if existing:
                    doc = str(existing["id"])
                    if typed:  # release 5.206 (decision 917): a document reused keeps its description unless the row's is typed
                        conn.execute("UPDATE documents SET description = ? WHERE id = ?", (typed, doc))
                else:
                    doc = captures.add_document(conn, name=row.name, description=desc, original=row.path)
                    if link or is_folder(row.path):  # a folder has no text either (release 5.66)
                        conn.execute("UPDATE documents SET text_status = 'none', text_note = ? WHERE id = ?", (NO_TEXT if link else FOLDER_TEXT, doc))
                    elif not row.found:  # release 5.214 (decision 925): kept, not read, and its page says why
                        conn.execute("UPDATE documents SET text_status = 'error', text_note = ? WHERE id = ?", (UNFOUND_TEXT, doc))
                if id(row) in draft.shared:
                    draft.shared[id(row)] = doc
                put_in_place(row, doc)
                if conn.execute("SELECT 1 FROM capture_documents WHERE capture = ? AND document = ?", (capture_id, doc)).fetchone():
                    continue
                captures.link_document(conn, capture_id, doc, save_a_copy=row.save_a_copy, extract=row.extract)
                documents.append((doc, row, None))
            marked = marked_from_of(draft.files, row_docs)
            as_typed = content
            if markup.has_placed(content):
                # Release 5.255 (the design workspace's notes plan, release G, step 3): each picture's and file's line in the
                # text names its document now, as capture.md keeps it; one whose file wasn't saved goes.
                content = markup.swap_placed(content, placed)
            if formatted:  # each link to one of the capture's files names its document (release 5.324, decision 1599)
                content = markup.swap_files(content, linked)
            if content != as_typed:
                full_content = "\n\n".join([items.store(content, names, formatted)] * bool(content)
                                           + [markup.escape(e.text()) if formatted else e.text() for e in emails])
            # A saved file goes into the task's Files folder now (decision 631), or into an unfiled capture's own folder,
            # and into its task's Files folder when it's filed.
            holder = created or t
            replaced_docs = {r.doc for r in replacing}
            if holder:
                taken = captures.files_taken(conn, data_root, holder)
                for doc, row, _ in documents:
                    if row.save_a_copy and doc not in replaced_docs:
                        name_row = conn.execute("SELECT name FROM documents WHERE id = ?", (doc,)).fetchone()
                        name = copy_name(day, name_row["name"], taken)
                        taken.add(name)
                        captures.add_saved_copy(conn, task=holder, name=name, document=doc, from_capture=capture_id)
                        copies.append((doc, name))
                if transcript:  # the transcript, a file of the meeting's own, once (release 5.170, decision 797)
                    said = transcripts.next_name(taken)
                    taken.add(said)
                    said_doc = transcripts.record(conn, holder, capture_id, said)
            # Replace it (release 5.206, decision 917, as the review of 2026-11-30 ruled): the new file is the document's
            # saved file, in the Files folder of its saved file under the capture's project, and every current saved file of
            # the document is an old version, each moved to its own folder's _old versions before the commit.
            for r in replacing:
                r.name_now = conn.execute("SELECT name FROM documents WHERE id = ?", (r.doc,)).fetchone()["name"]
                taken = captures.files_taken(conn, data_root, r.place.task) - {o.name for o in r.olds if o.task == r.place.task}
                name = copy_name(day, r.name_now, taken)
                for o in r.olds:
                    kept_as = captures.old_version_name(o.name, day, captures.old_versions_taken(conn, data_root, o.task))
                    captures.keep_as_old_version(conn, o.id, kept_as, day)
                    r.moves.append((o, kept_as))
                captures.add_saved_copy(conn, task=r.place.task, name=name, document=r.doc, from_capture=capture_id)
                copies.append((r.doc, name))
                places[r.doc] = r.place.task
        if draft.waiting_on and (created or (is_upd and t)):  # Waiting on a reply (release 5.166, decision 762)
            _start_wait(conn, draft, created or t, words, at, capture_id)
        subject = created if is_new else t if is_upd or draft.split_part else None
        note_text = "" if is_new else plain_text(words)
        # An Outlook event that wasn't linked (release 5.231, decision 1001): its meeting task is made first, in this save.
        targets = list(dict.fromkeys(_event_meeting(conn, settings, draft, x, at, via) if meetings.new_meeting_of(x) else x
                                     for x in targets))
        for target in list(targets):
            if target == TODAY and subject and agenda.is_collection(conn, subject):  # release 5.167: the capture is kept, not the Today item
                targets.remove(target)
                not_on_today.append(subject)
                continue
            # A split note's task on its own agenda is the note alone: a task can't be on its own agenda.
            agenda.add_item(conn, subject=None if subject == target else subject, target=target, note=note_text, added=when, added_by=via)
        item_files: list[tuple[str, str, bool]] = []  # (item capture, its block, whether it's markup)
        on_agendas: list[str] = []  # the tasks and targets **agenda, lines put on agendas (release 5.133), for their pages
        made: dict[str, int] = {}
        unused = 0
        put: meeting_place.Placed | None = None
        used: set[str] = set()  # the items that did something, and each task item's task (release 5.150)
        item_made: dict[str, str] = {}
        if (capture_id or page_note) and reading:
            # Meeting notes' follow-ups go under the meeting's home task, not the meeting (release 5.142, decision 610).
            follow_home = meeting_home(conn, t) if draft.meeting and t else None
            if follow_home and placed_home(conn, t) is None and any(meeting_place.goes_home(it, reading) for it in reading.items):
                # A meeting with no place (release 5.343, decisions 1735 and 1736): where the owner said, else Quick tasks.
                put = meeting_place.place_at_save(conn, settings, model0, draft, follow_home, at, via, reading)
                follow_home = put.home
            item_files, made, unused = _save_items(conn, settings, reading, names, content, formatted, via, capture_id, created or t, when, at,
                                                   person, home_is_new=bool(created or meeting_made), on_agendas=on_agendas,
                                                   follow_home=follow_home, used=used, made_tasks=item_made)
        noted_under = []
        if page_note:
            made_tasks = {r["id"]: r["created_task"] for r in conn.execute(
                "SELECT id, created_task FROM captures WHERE id IN (%s)" % ",".join("?" * len(item_files)), [cid for cid, _, _ in item_files])  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
            } if item_files else {}
            # Its lines whose operators did what they say are change lines (release 5.150), from this save's own reading.
            said = page_lines.Said(reading, names, used, item_made, at.date(), formatted) if reading else None
            noted_under = edits.add_note(conn, t, items.store(content, names, formatted), formatted, at,
                                         made=[(made_tasks[cid], items.store(text, names, f), f) for cid, text, f in item_files if made_tasks.get(cid)],
                                         said=said, model=model0)
        # Meeting notes: the agenda items the notes worked through close as Discussed.
        discussed = 0
        if agenda_task and capture_id:
            for a in Model(conn).open_items_for(agenda_task):
                if draft.agenda_ticks.get(a.id, items.discussed(reading, a.subject) if reading else False):
                    agenda.close_item(conn, a.id, how="Discussed", closed=when, closed_by=capture_id)
                    discussed += 1
        # capture.md is written before the transaction commits (release 5.89, the review's F3): it's the only place the
        # content text is kept, so a write that fails rolls the whole save back, and the window keeps the capture.
        saved_model, saved_mark = None, None
        if capture_id or item_files:
            model = saved_model = Model(conn)
            saved_mark = edits.read_now(conn)  # nothing below writes to docs.db before the commit: it's the Model after it
            if names.people != (now := _parse_people(model, settings)):  # someone was added: their @ is kept with their ID too
                names = items.names_of(model, now, draft.refs)
                full_content = "\n\n".join([items.store(content, names, formatted)] * bool(content)
                                           + [markup.escape(e.text()) if formatted else e.text() for e in emails])
            written = [(capture_id, full_content)] if capture_id else []
            written += [(cid, items.store(block, names, block_formatted)) for cid, block, block_formatted in item_files]
            # Replace it's old files go to _old versions last of all, so a move that fails rolls the save back as capture.md
            # does; whatever fails after them, capture.md or the commit, moves them back (release 5.206, decision 917).
            old_notes = _move_old_versions(fs, data_root, replacing, moved_old)
            for cid, text in written:
                try:
                    fs.makedirs(captures.capture_folder(data_root, cid, model.captures[cid].saved))
                    captures.write_capture_md(fs, data_root, model, cid, text, marked_from=marked if cid == capture_id and marked else None)
                except OSError as e:
                    log.warning("capture %s: capture.md not written (%s); the save is rolled back", cid, type(e).__name__)
                    raise SaveError(f"capture.md couldn't be written ({type(e).__name__}), so nothing was saved. Your capture is "
                                    "still here: try Save again in a moment.", "content") from e

    result = SaveResult(capture_id, created, t if is_upd else None, changes, added_people, "", agenda_targets=targets,
                        filed_capture=source_capture.id if source_capture else None, picked_task=draft.task,
                        meeting=t if draft.meeting else None, items=[cid for cid, _, _ in item_files], made=made, discussed=discussed, unused=unused,
                        noted_on=t if page_note else None, noted_under=noted_under, replaced=[r.doc for r in replacing])
    result.problems += left_out + old_notes
    result.placed = put
    if put is not None and put.problem:
        result.problems.append(put.problem)
    final, final_mark = None, None  # the Model as docs.db is after the save's last write, when it's known without a read
    if capture_id or item_files:
        # The Model read inside the transaction is the one after it, when nothing has been written since (release 5.303).
        model = saved_model if saved_mark is not None and edits.still(conn, saved_mark) else Model(conn)
        if capture_id:
            mark = edits.read_now(conn)
            filed = model.capture_tasks(model.captures[capture_id])  # the task the capture's page is on, a new task first
            _write_files(conn, data_root, fs, settings, capture_id, emails, documents, copies, created or t, result, places=places, model=model)
            if said_doc:
                write_transcript(conn, data_root, fs, settings, created or t, said_doc, said, transcript, result.problems)
            if not edits.still(conn, mark):  # a file's text read, or a saved file that couldn't be: its records changed
                model = Model(conn)
            result.filed_emails = [(e, filed[0]) for e in emails] if filed else []
        search.index_items(conn, data_root, captures=[*([capture_id] if capture_id else []), *result.items],
                           documents=[d for d, _, _ in documents] + [said_doc] * bool(said_doc), model=model)
        model = edits.brought_up(model, conn)  # the index wrote only its own tables and the tagged labels
        # The notes page (release 5.25): the capture's block on its tasks' pages, and each item's on its own task's. A
        # note that's no capture is on its page already (release 5.69).
        typed = items.store(content, names, formatted) if content else ""
        if not draft.page_made:
            edits.add_to_pages(conn, data_root, at, [*([(capture_id, typed)] if capture_id else []), *((cid, None) for cid in result.items)],
                               result.problems, settings=settings, model=model)
            model = edits.brought_up(model, conn, pages=True)  # the blocks wrote the pages' text, the index and its labels
        final, final_mark = model, edits.read_now(conn)
    if source_capture and created:
        edits.rewrite_capture_md(conn, data_root, fs, source_capture.id, source_content, result.problems)
        edits.copy_files(conn, data_root, fs, created, filed_copies, result.problems)
        search.index_items(conn, data_root, captures=[source_capture.id])
        edits.add_to_pages(conn, data_root, at, [(source_capture.id, None)], result.problems)
    if capture_id and emails:  # a reply ends the wait it answers, and the reminder it set (release 5.139, decision 581)
        usable = final if final is not None and edits.still(conn, final_mark) else None
        for task, back in waits.ended_by_captures(conn, [capture_id], at.strftime("%Y-%m-%d %H:%M:%S"), capture_id, model=usable):
            if back is not None:
                tasks.update_task(conn, settings, task, at=at, via=capture_id, reminder=back or None)
    try:  # only the pages this save can reach (release 5.90, the review's F5); the daily work rewrites them all
        after = final if final is not None and edits.still(conn, final_mark) else Model(conn)
        touched = {x for x in (t, created, draft.task, *targets, *on_agendas, *places.values(), *(o.task for r in replacing for o in r.olds)) if x}
        for cid in [capture_id, *result.items]:
            if cid and cid in after.captures:
                touched.update(after.capture_tasks(after.captures[cid]))
        if put is not None:
            touched.update(x for x in (put.home, put.filed, *(put.with_it or [])) if x)
        if source_capture:
            touched.update(model0.capture_tasks(source_capture))
        write_pages(after, data_root, fs, at.date(), at, pages_touched(after, touched) | pages_touched(model0, touched))
    except OSError as e:
        result.problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")
    # The generated pages write nothing a Model reads (the unfiled emails' batches, ``sort_batches``, at most), so the
    # Model read before them is the one after them too, as it was for the message (release 5.303).
    result.message = _message(conn, draft, result, targets, bool(draft.new_task.title.strip()), model=after)
    result.model = after if after.read_at is not None else None
    for subject in dict.fromkeys(not_on_today):  # release 5.167 (decision 780): said, as the Today item wasn't made
        result.message += " " + agenda.COLLECTION_NOT_ON_TODAY.format(title=tasks.get_task(conn, subject).title)
    for r in replacing:  # release 5.206 (decision 917)
        result.message += f" {r.name_now} replaced {dated_name(r.place.name)[1]}, which is kept in _old versions."
        elsewhere = [o.task for o in r.olds if o.task != r.place.task]  # the second review of 2026-11-30, 4
        if elsewhere:
            on = _and_list([tasks.get_task(conn, x).title for x in dict.fromkeys(elsewhere)])
            result.message += (f" Its saved files on {on} are kept in _old versions too." if len(elsewhere) > 1
                               else f" Its saved file on {on} is kept in _old versions too.")
    moved = tasks.moved_words(result.changes)  # no one to ask here, so it moves them and says so (decision 249)
    if moved:
        result.message += f" {moved}"
    log.info("capture %s saved: %s", capture_id or "(none kept)", _log_line(draft, result, targets, [d for d, _, _ in documents]))
    return result


def _save_chain(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, draft: CaptureDraft, at: datetime) -> SaveResult:
    """A capture on a chain of tasks to make (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, decision
    1305): the tasks are made top down, each with its title only and no capture of its own, the top one under the
    draft's task (top level with none), each next one under the one before; then the capture is saved as if the lowest
    were picked. All in one transaction: Save's own joins it, so a failure anywhere, before or after the tasks are made,
    makes none of them. Meeting notes too (release 5.328, decision 1616): the chain is made, then the meeting under its
    lowest, as a new meeting under a task that was there, with its follow-ups under that task.

    Since release 5.337 (decision 1672) each is made as its kind, a task, a project or a collection (``chain_kinds``), with
    what its bubble was given (``chain_fields``, decision 1685): ``edits.make_with_fields``, as a page's tile is."""
    names = [" ".join(n.split()) for n in draft.chain]
    if any(not n for n in names):
        raise SaveError("An item to make needs a name.", "task")
    made_as = [kinds.make_kind(k) for k in draft.chain_kinds[:len(names)]]
    made_as += [kinds.TASK] * (len(names) - len(made_as))
    # What each one's bubble was given (decision 1685); a collection has none.
    fields = [tile_fields.Fields.loads(x) for x in draft.chain_fields[:len(names)]]
    fields += [tile_fields.Fields()] * (len(names) - len(fields))
    fields = [tile_fields.Fields() if k == kinds.COLLECTION else f for f, k in zip(fields, made_as, strict=True)]
    if "update" in draft.types and not draft.meeting:  # a meeting's save is a note's, whatever types it's given
        raise SaveError("An update is to an item that's there: pick it in the item box.", "task")
    if draft.from_capture:
        raise SaveError("Make it a task makes one task: pick its parent in the item box.", "task")
    top = draft.task
    if top and conn.execute("SELECT 1 FROM tasks WHERE id = ?", (top,)).fetchone() is None:
        raise SaveError(f"There's no task {top}.", "task")
    made: list[str] = []
    problems: list[str] = []
    with transaction(conn):
        parent = top
        known = Model(conn) if any(fields) else None  # who and what its fields name
        for name, kind, f in zip(names, made_as, fields, strict=True):
            above_it = [parent] if parent else []
            if f and known is not None:
                parent, _ = edits.make_with_fields(conn, settings, known, name, f, at, "Capture window", above_it, problems,
                                                     **kinds.making_values(kind))
            else:
                parent = tasks.create_task(conn, settings, title=name, at=at, created_by="Capture window", parents=above_it,
                                           **kinds.making_values(kind))
            made.append(parent)
        result = save_capture(conn, data_root, fs, settings, replace(draft, task=made[-1], chain=[], chain_kinds=[], chain_fields=[]), at)
    result.chain_made = made
    result.problems += problems
    if known is not None:  # the save's own pages start at the lowest; an agenda one above was put on is written here
        try:
            after = result.model or Model(conn)
            write_pages(after, data_root, fs, at.date(), at, pages_touched(after, made))
        except OSError as e:
            result.problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")
    titles = {top: tasks.get_task(conn, top).title} if top else {}
    said = []
    for i, (task_id, name) in enumerate(zip(made, names, strict=True)):
        above = names[i - 1] if i else titles.get(top)
        what = f"{kinds.a_kind(made_as[i])} " if made_as[i] != kinds.TASK else ""  # a project or a collection is said as one
        said.append(f"{name} ({task_id}), {what}" + (f"under {above}" if above else "at the top level"))
    # Each part has a comma of its own, so the last is joined with ", and".
    result.message = f"Made {said[0] if len(said) == 1 else ', '.join(said[:-1]) + ', and ' + said[-1]}. " + result.message
    log.info("chain made: %s", ", ".join(made))
    return result


def _start_wait(conn: sqlite3.Connection, draft: CaptureDraft, task_id: str, words: str, at: datetime, capture_id: str | None) -> None:
    """Waiting on a reply picked in a State list (release 5.166, decision 762): the task's wait on the people named, its
    follow-up the task's Reminder as the save leaves it, its line the update line (release 5.337), else the content text's first
    line, else the task's title."""
    m = Model(conn)
    people = [p for p in dict.fromkeys(draft.waiting_on or []) if p in m.people]
    if not people:
        return
    t = m.task(task_id)
    follow = date.fromisoformat(t.reminder) if t.reminder else None
    said = draft.update.get("current_status") if "new_task" not in draft.types else draft.new_task and draft.new_task.current_status
    line = " ".join((said or "").split()) or first_line(plain_text(words)) or t.title
    waits.start(conn, m, task_id, at=waits.stamp_of(at), line=line, on=people, follow_up=follow, via=capture_id or "Capture window",
                capture=capture_id)


def first_line(text: str) -> str:
    """A new task's description from its text (decision 115): the first line that has words, without a list marker. The
    whole text goes on its notes page. A checklist line is left out (decision 87)."""
    for line in text.split("\n"):
        words = re.sub(r"^\s*(?:[-*•]|\d+\.)\s+", "", line).strip()
        if words and not markup.CHECK.match(words):
            return words
    return ""


def _save_items(conn: sqlite3.Connection, settings: Settings, reading: items.Reading, names: items.Names, content: str, formatted: bool,
                notes_id: str, from_notes: str | None, home: str | None, when: str, at: datetime, person: Callable[[Who], str],
                home_is_new: bool = False, on_agendas: list[str] | None = None,
                follow_home: str | None = None, used: set[str] | None = None,
                made_tasks: dict[str, str] | None = None) -> tuple[list[tuple[str, str, bool]], dict[str, int], int]:
    """Each ticked item as a small capture of its own, linked to the notes (release 5.8): ``from_notes``, the notes'
    capture, or None for a note on a task's page that's no capture (release 5.69). A task item makes its task, under the
    capture's task (or meeting, or new task) and its # tasks; a note, an update or a decision is filed to each of its
    tasks. A parameter (release 5.38), a key date among them, fills in or adds to each of its tasks, logged as
    ``notes_id``'s, with no capture of its own: its line stays in the notes; ``**agenda,`` (release 5.133) puts them on
    agendas, adding each task and target to ``on_agendas``. Returns each item's capture with its block as written (and
    whether that's markup), how many of each kind were made, and how many lines couldn't be used.

    In meeting notes (``follow_home``, the meeting's home task; release 5.142, decision 610) a task item goes under its
    ``#`` tasks when it has any, or the parents its own ``**parent,`` names (release 5.343), else under ``follow_home``, never
    under the meeting itself; its capture is still the
    meeting's record, filed to the meeting. A note, an update or a decision with no ``#`` is still the meeting's.

    ``used`` gains the key of each item that did something, and ``made_tasks`` each task item's task (release 5.150): a
    note that's no capture writes its change lines from them (``page_lines.Said``)."""
    on_agendas = on_agendas if on_agendas is not None else []
    used = used if used is not None else set()
    lines = content.split("\n")
    files: list[tuple[str, str, bool]] = []
    made: dict[str, int] = {}
    item_task: dict[str, str] = {}  # a task item's task, by its key, for the items listed under it
    day = at.date().isoformat()
    unused = sum(bool(x.problem) for x in reading.items)
    # A Duration counts by the task's calendar, and a share needs its person on the task, wherever on the line they're written.
    for it in sorted((x for x in reading.items if x.on), key=lambda x: _LAST.get(x.op.task_field, 0) if x.kind == "param" and x.op else 0):
        block = "\n".join(lines[n] for n in it.lines if n < len(lines))
        block_formatted = formatted and markup.is_formatted(block)
        text = block if block_formatted or not formatted else markup.to_plain(block)
        where: list[str] = []
        named = any(w.kind == "task" for w in it.where)
        if follow_home and it.kind == "task" and not named and any(w.kind == "home" for w in it.where) and (own := meeting_place.parents_named(reading, it)):
            where, named = own, True  # so does a **parent, of its own (release 5.343): its line finds it there already
        for w in it.where:
            if w.kind == "home" and it.kind == "task" and follow_home:
                if named:  # a # task decides alone in meeting notes (decision 610)
                    continue
                ref: str | None = follow_home
            else:
                ref = (quick.ensure_parent(conn, settings, at) if w.kind == "quick" else home if w.kind == "home"
                       else item_task.get(w.ref or "") if w.kind == "item" else w.ref)
            if ref and ref not in where:
                where.append(ref)
        title = it.title or items.KIND_NAMES[it.kind]
        if it.kind == "date":
            kd = it.key_date
            if kd is None or kd.problem or not where:
                continue
            description = it.title if it.changed else kd.description  # its card's title, when changed there
            for task_id in where:
                tasks.add_key_dates(conn, task_id, [tasks.KeyDateRow(kd.start, kd.end, description, kd.plant, kd.deadline)], at=at, via=notes_id)
            made["date"] = made.get("date", 0) + 1
            used.add(it.key)
            continue
        if it.kind == "param" and it.op and it.op.task_field == "agenda":  # not a field (release 5.133)
            added, already, ours = _put_on_agendas(conn, it, where, when, notes_id, on_agendas)
            if added:
                made["agenda"] = made.get("agenda", 0) + added
            if added or ours:  # an item an earlier line of this save added does for this one too (release 5.150)
                used.add(it.key)
            elif not already:
                unused += 1
            continue
        if it.kind == "param":
            # Nothing is being edited on a task this capture is making, so its line's value is used (decision 200).
            made_here = {*item_task.values(), *([home] if home_is_new and home else [])}
            if any([_fill_param(conn, settings, it, task_id, task_id in made_here, at, notes_id, person) for task_id in where]):
                made["param"] = made.get("param", 0) + 1
                used.add(it.key)
            else:
                unused += 1
            continue
        if it.kind == "task":
            cid = next_id(conn, "C")
            task_id = tasks.create_task(
                conn, settings, title=title, at=at, created_by=cid, parents=where, description=it.text, due=it.due, deadline=it.deadline,
                deadline_desc=it.deadline_desc or None, reminder=it.reminder, recurrence=it.recurrence or None,
                start=it.start if it.start and (it.start != day or it.plant_event) else None, urgent=it.urgent, leads=[person(x.who()) for x in it.leads],
                assignees=[person(x.who()) for x in it.assignees], lead_hours=float(it.lead_hours) if it.lead_hours else None,
                assignee_hours=float(it.assignee_hours) if it.assignee_hours else None, labels=it.labels, plant_event=it.plant_event,
                collection=getattr(it, "collection", False),  # **collection, (release 5.167, decision 784)
                project=getattr(it, "project", False))  # **project, (release 5.220, decision 971)
            item_task[it.key] = task_id
            if made_tasks is not None:
                made_tasks[it.key] = task_id
            filed = home if follow_home and home else where[0] if where else None  # in meeting notes, the meeting's record
            captures.add_capture(conn, capture_id=cid, saved=when, source="typed", types=["new_task"], title=title, task=filed,
                                 created_task=task_id, formatted=block_formatted, from_notes=from_notes, item="task")
            files.append((cid, text, block_formatted))
        else:
            for task_id in where:
                cid = next_id(conn, "C")
                if it.kind == "update":
                    changes = {"state": it.state} if it.state else {}
                    if it.text:
                        changes["current_status"] = it.text
                    tasks.update_task(conn, settings, task_id, at=at, via=cid, **changes)
                captures.add_capture(conn, capture_id=cid, saved=when, source="typed", types=["update" if it.kind == "update" else "note"],
                                     title=title, task=task_id, formatted=block_formatted, from_notes=from_notes, item=it.kind)
                files.append((cid, text, block_formatted))
        made[it.kind] = made.get(it.kind, 0) + 1
        used.add(it.key)
    return files, {k: made[k] for k in items.KIND_NAMES if k in made}, unused


_LAST = {"duration": 1, "involvement": 2}


def _put_on_agendas(conn: sqlite3.Connection, it: items.Item, where: list[str], when: str, via: str, touched: list[str]) -> tuple[int, int]:
    """``**agenda,`` (release 5.133, decisions 543 and 544): each task the line goes on, on each agenda it names, with the
    line's other words as the note; with no task, those words alone. A task already open on an agenda isn't put on it
    again, and none goes on its own. Adds each task and target to ``touched``, for their pages. Returns how many items it
    added, how many were there already, and how many of those this same save added (release 5.150)."""
    targets = list(it.value.changes.get("agenda", ())) if it.value else []
    added = already = ours = 0
    for subject in where or ([None] if it.note else []):
        for target in targets:
            if subject == target:
                continue
            there = conn.execute("SELECT added, added_by FROM agenda_items WHERE subject = ? AND target = ? AND closed IS NULL",
                                 (subject, target)).fetchone() if subject else None
            if there:
                already += 1
                ours += (there[0], there[1]) == (when, via)
                continue
            try:
                agenda.add_item(conn, subject=subject, target=target, note=it.note, added=when, added_by=via)
            except agenda.AgendaError:
                continue
            added += 1
            touched.extend(x for x in (subject, target) if x)
    return added, already, ours


def _makes_routine(reading: items.Reading | None) -> bool:
    """Whether an entry of the text makes its home a routine task or a meeting, which a project can't be."""
    return any(it.on and it.kind == "param" and it.value is not None and any(w.kind == "home" for w in it.where)
               and bool(it.value.changes.get("recurrence") or it.value.changes.get("meeting")) for it in (reading.items if reading else []))


def _fill_param(conn: sqlite3.Connection, settings: Settings, it: items.Item, task_id: str, made_here: bool, at: datetime, via: str,
                person: Callable[[Who], str]) -> bool:
    """A parameter's value on a task (decisions 200 and 207). A filled field stays, unless the task is being made in this
    capture; a list adds. Returns whether it did anything. A value the task can't take, such as Repeat until with no
    recurrence, changes nothing and counts as not used."""
    op, value = it.op, it.value
    if op is None or value is None:
        return False
    t = tasks.get_task(conn, task_id)
    if (not made_here and items.value_now(t, op)) or items.stopped(op, value, items.known_of(t, made_here)):
        return False
    changes = dict(value.changes)
    if "weeks" in changes:
        changes["duration"] = changes.pop("weeks") * (7 if t.calendar_days else len(workday_numbers(settings.workdays)))
    if "ties" in changes:
        changes["ties"] = {**t.ties, **changes["ties"]}
    if "involvement" in changes:  # a person's share goes on each role they hold
        changes["involvement"] = {**t.involvement, **{(role, p): n for p, n in changes["involvement"].items()
                                                      for key, role in tasks.ROLES.items() if p in getattr(t, key)}}
    try:
        for parent in changes.pop("parents", []):
            if conn.execute("SELECT 1 FROM task_parents WHERE child = ? AND parent = ?", (task_id, parent)).fetchone() is None:
                tasks.add_parent(conn, task_id, parent, at=at, via=via)
        if "priority" in changes:
            priorities.place(conn, task_id, changes.pop("priority"), at=at, via=via)
        for key in ("leads", "assignees"):
            if key in changes:
                changes[key] = list(dict.fromkeys([*getattr(t, key), *(person(w) for w in changes[key])]))
        if "labels" in changes:
            for name in changes["labels"]:
                if conn.execute("SELECT 1 FROM labels WHERE name = ?", (name,)).fetchone() is None:
                    people.add_label(conn, name)
            changes["labels"] = list(dict.fromkeys([*t.labels, *changes["labels"]]))
        if changes:
            tasks.update_task(conn, settings, task_id, at=at, via=via, **changes)
    except tasks.TaskError:
        return False
    return True


def add_quick_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, line: str, at: datetime) -> SaveResult:
    """A quick task on Today from Today's box (mods log round 2, M0039): a capture of the one line, which makes the task
    under Quick tasks and puts it on Today."""
    if not line.strip():
        raise SaveError("Type the task first.", "content")
    model = Model(conn)  # read once, for the line's reading and the save (release 5.303)
    return save_capture(conn, data_root, fs, settings, quick_task_draft(model, settings, line, at.date()), at, model=model)


def note_to_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, item_id: int, at: datetime) -> SaveResult:
    """Make it a task, on a note on Today (mods log round 2, M0040): the note's text makes a quick task, which takes the
    note's place on Today, so it still carries over from the day the note was added."""
    model = Model(conn)  # read once, for the note, the line's reading and the save (release 5.303)
    a = next((x for x in model.agenda if x.id == item_id), None)
    if a is None or a.target != TODAY or a.subject or a.closed:
        raise SaveError("That isn't an open note on Today.", "content")
    result = save_capture(conn, data_root, fs, settings, quick_task_draft(model, settings, a.note, at.date(), on_today=False), at, model=model)
    agenda.make_task(conn, item_id, result.created_task)
    try:
        after = Model(conn)
        write_pages(after, data_root, fs, at.date(), at, pages_touched(after, [result.created_task] if result.created_task else []))
    except OSError as e:
        result.problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")
    result.message += " It's on Today in the note's place."
    return result


def answer_text(model: Model, item: AgendaItem, answer: str) -> str:
    """An answer's words (release 5.131, decision 526): who or where it was asked, the question, and the answer, on one line:
    'Mike Ortiz, on "Is the spare seal on site?": It is, fitting Friday.'"""
    where = model.target_name(item.target)
    question = " ".join((item.note or (model.task(item.subject).title if item.subject else "")).split())
    said = " ".join(answer.split())
    return f'{where}, on "{question}": {said}' if question else f"{where}: {said}"


def save_answer(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, item_id: int, answer: str, at: datetime) -> SaveResult:
    """What was said about a discussed agenda item, from the quick summary (release 5.131, decision 526), kept as a note: on
    the item's task, so it lands on its notes page; for a note on a meeting's agenda, on the meeting; for a note on a person's
    agenda, an unfiled capture. It's saved as the capture window saves a note, so its words may make items as any note's do."""
    model = Model(conn)
    item = next((a for a in model.agenda if a.id == item_id), None)
    if item is None:
        raise SaveError("That agenda item is gone.", "content")
    if not answer.strip():
        raise SaveError("Type the answer first.", "content")
    task = item.subject or (None if is_person(item.target) or item.target == TODAY else item.target)
    draft = CaptureDraft(content=answer_text(model, item, answer), task=task, types={"note"})
    return save_capture(conn, data_root, fs, settings, draft, at)


def email_layer0_line(email: EmailItem, rows: list[FileRow], rules: layer0.LinkRules | None = None) -> str:
    """Email layer 0's line for one email: the parts its rows kept, and what it, the link lists (``rules``, release 5.146)
    and the unticked rows left out."""
    parts = [r for r in rows if r.of is email and r.part]
    return layer0.line(layer0.find(email, rules), [r.part.kind for r in parts if r.keep], sum(not r.keep for r in parts))


def title_from(conn: sqlite3.Connection, words: str, at: datetime, settings: Settings, own: str = "") -> str:
    """A new task's title when none was given: what Parse and populate would give (from ``own``, its first line without its
    operators, when there is one), else the first sentence of ``words``."""
    return _parsed_title(conn, own or words, at, settings) or first_sentence(plain_text(words)) or "Untitled task"


def _parsed_title(conn: sqlite3.Connection, source: str, at: datetime, settings: Settings) -> str:
    """The title Parse and populate would give, when the Title box was left empty."""
    model = Model(conn)
    found = parse_capture(source, "new_task", at.date(), _parse_people(model, settings), _parse_labels(model), settings.event_words)
    return found.title


def _parse_people(model: Model, settings: Settings) -> list[ParsePerson]:
    return [ParsePerson(p.id, p.name, tuple(p.aliases), p.status, p.id == settings.me) for p in model.people.values()]


def _parse_labels(model: Model) -> list[ParseLabel]:
    return [ParseLabel(label.name, tuple(label.keywords)) for label in model.active_labels()]


@dataclass
class _Answer:
    """What a row's answer asks of the save (release 5.206, decision 916): the document; for Replace it, the saved file
    under the capture's project whose folder takes the new file, and every current saved file of the document, each to be
    kept as an old version (the review of 2026-11-30, ruling 5). ``place`` is None for Use the one there."""

    doc: str
    place: SavedCopy | None = None
    olds: list[SavedCopy] = field(default_factory=list)
    by: str = ""  # the row's name, for the words about a row its Replace it leaves out


@dataclass
class _Replacing:
    """A document Replace it puts a new file in place for (release 5.206, decision 917): its saved file whose folder takes
    the new one, every current saved file it retires, and the row's place in the capture; then the document's new name and
    each retired file's name in its folder's ``_old versions``."""

    doc: str
    place: SavedCopy
    olds: list[SavedCopy]
    position: int
    name_now: str = ""
    moves: list[tuple[SavedCopy, str]] = field(default_factory=list)


def _answers(m: Model, draft: CaptureDraft, data_root: Path) -> dict[int, _Answer]:
    """The answers a save applies, by the row (its ``id``), checked once for the whole capture (release 5.206, as the review
    of 2026-11-30 ruled). An answer applies only with a task picked (ruling 3); never to a file inside the data root
    (ruling 2); Replace it only for a row being saved (a file on Save in DocRepo, or an attachment) whose document has a
    saved file under the capture's project, and once a document (rulings 4 and 5). Anything else is saved as before, as
    Keep both."""
    out: dict[int, _Answer] = {}
    if not draft.task:
        return out
    tasks = duplicates.project_tasks(m, draft.task)
    replaced: set[str] = set()
    for row in draft.files:
        if row.answer not in (USE, REPLACE) or not row.match or row.match not in m.documents or duplicates.inside(row.path, data_root):
            continue
        if row.answer == USE:
            out[id(row)] = _Answer(row.match)
            continue
        saving = row.save_a_copy or bool(row.part and row.part.attachment)
        place = duplicates.newest_saved_in(m, row.match, tasks)
        if not saving or place is None or row.match in replaced:
            continue
        replaced.add(row.match)
        out[id(row)] = _Answer(row.match, place, m.saved_of(row.match), row.name)
    return out


def _link_answered(conn: sqlite3.Connection, capture_id: str, doc: str, *, saved: bool, extract: bool) -> None:
    """Link an answered row's document to the capture, saying rightly whether this capture saved it (ruling 10): Replace it
    did; Use the one there didn't, and doesn't undo another row's saving it."""
    if conn.execute("SELECT 1 FROM capture_documents WHERE capture = ? AND document = ?", (capture_id, doc)).fetchone() is None:
        captures.link_document(conn, capture_id, doc, save_a_copy=saved, extract=extract)
    elif saved:
        conn.execute("UPDATE capture_documents SET save_a_copy = 1 WHERE capture = ? AND document = ?", (capture_id, doc))


@contextmanager
def _put_back_on_failure(fs: SafeFS, data_root: Path, moved: list[tuple[Path, Path]]) -> Iterator[None]:
    """Around the save's transaction (release 5.206, the review of 2026-11-30, ruling 8): any exception, a SaveError or
    not, the commit's included, moves the old versions back to Files before it goes on. One that still can't go back
    after the wait (second review, 2) is named in a SaveError, where it is and where it belongs, as docs.db, rolled back,
    says it's in Files."""
    try:
        yield
    except BaseException as e:
        stuck = _move_back(fs, moved)
        moved.clear()
        if stuck and isinstance(e, Exception):
            said = str(e) if isinstance(e, SaveError) else f"The save failed ({type(e).__name__}), so nothing was saved."
            where = " ".join(f"The old {dated_name(source.name)[1]} couldn't go back to its Files folder: it's at "
                             f"{target.relative_to(data_root)}, and belongs at {source.relative_to(data_root)}; move it back before "
                             "saving again." for source, target in stuck)
            raise SaveError(f"{said} {where}", e.focus if isinstance(e, SaveError) else "content") from e
        raise


def _move_old_versions(fs: SafeFS, data_root: Path, replacing: list[_Replacing], moved: list[tuple[Path, Path]]) -> list[str]:
    """Move each retired saved file into its folder's ``_old versions`` (release 5.206, decision 917), by a rename inside
    the data root that never copies (``SafeFS.rename``, ruling 7): nothing is deleted or overwritten. Each move is added to
    ``moved``, for ``_put_back_on_failure``. Returns a problem for each old file that wasn't there to move (its record says
    it's old all the same). A move that fails raises SaveError naming the row, so the save is rolled back, the files moved
    back, and the window keeps the capture."""
    notes: list[str] = []
    for r in replacing:
        for old, kept_as in r.moves:
            files = data_root / "Tasks" / old.task / "Files"
            source, target = files / old.name, files / captures.OLD_VERSIONS / kept_as
            shown = dated_name(old.name)[1]
            if not source.exists():
                notes.append(f"The old {shown} wasn't in its task's Files folder, so nothing was moved to _old versions.")
                log.warning("saved file %s of %s not there to move to _old versions", old.id, r.doc)
                continue
            try:
                fs.rename(source, target)
            except OSError as e:
                log.warning("saved file %s of %s not moved to _old versions: %s", old.id, r.doc, type(e).__name__)
                raise SaveError(f"{shown} couldn't be moved to _old versions ({type(e).__name__}), so nothing was saved. If it's "
                                "open in another program, close it and Save again.", f"file:{r.position}") from e
            moved.append((source, target))
    return notes


def _move_back(fs: SafeFS, moved: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    """Put old versions back where they were, when the save they were moved for is rolled back, each waiting out "access
    denied" for a moment (``SafeFS.rename``). Returns those that still couldn't go back: (where it belongs, where it is)."""
    stuck = []
    for source, target in reversed(moved):
        try:
            fs.rename(target, source)
        except OSError as e:
            log.warning("an old version couldn't go back to Files: %s", type(e).__name__)
            stuck.append((source, target))
    return stuck


def _old_text(data_root: Path, doc: str) -> str:
    """A document's extracted text as it was, before a new file replaces it: what its version's difference starts from."""
    try:
        return (data_root / "Documents" / doc / "extracted.txt").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _write_files(
    conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, capture_id: str, emails: list[EmailItem],
    documents: list[tuple[str, FileRow, Attachment | None]], copies: list[tuple[str, str]], holder: str | None, result: SaveResult,
    places: dict[str, str] | None = None,
    model: Model | None = None,
) -> None:
    """Write the capture's other files, after its capture.md and its commit: its emails, its saved files, its pictures,
    then each document's extracted text. Each step that fails is noted in ``result.problems`` and the log, and the rest go
    on.

    Release 5.145 (the save or link plan's decisions 629 and 631): an attachment is written straight into the task's Files
    folder as a saved file, and a file dropped on Save is copied there, so its text is read from that file, which is the
    document from then on. With no task (an unfiled capture), both stay in the capture's own folder until it's filed: an
    attachment in its ``attachments``, a saved file in its ``Files`` (``captures.held_files``).

    Release 5.206 (decision 917): ``places`` names the task whose Files folder a replaced document's new saved file goes
    in, the one the old file was in. When the old text and the new both have words, a document version keeps what
    changed. ``model``: docs.db as it is now, when the caller has it (release 5.303)."""
    model = model if model is not None else Model(conn)
    folder = captures.capture_folder(data_root, capture_id, model.captures[capture_id].saved)
    saved_names = dict(copies)  # document -> its name in the task's Files folder
    files = data_root / "Tasks" / holder / "Files" if holder else None
    places = places or {}

    def files_for(doc: str) -> Path | None:
        return data_root / "Tasks" / places[doc] / "Files" if doc in places else files

    held = {} if holder else captures.held_files(data_root, model, model.captures[capture_id])
    # Outlook's SaveAs and SaveAsFile replace a file of the same name without asking, so each email and attachment has a
    # name of its own (release 5.26.1).
    for position, email in enumerate(emails):
        if email.msg_bytes is not None or email.save_msg:
            name = msg_name(position)
            try:
                if email.msg_bytes is not None:  # the email as Outlook handed it over, or as dropped (release 5.33)
                    fs.write_copy(folder / name, email.msg_bytes)
                else:
                    email.save_msg(fs.checked_path(folder / name))
            except Exception as e:  # noqa: BLE001 - Outlook can fail in many ways; the capture stays saved
                result.problems.append(f"The email couldn't be saved as {name} ({type(e).__name__}).")
                log.warning("capture %s: %s not saved: %s", capture_id, name, type(e).__name__)
    sources: dict[str, Path] = {}
    for doc, row, attachment in documents:
        if attachment:
            name = model.documents[doc].name  # attachment_name made it unique within the capture
            place = files_for(doc)
            saved = saved_names.get(doc) if place is not None else None
            target = fs.checked_path(place / saved if place is not None and saved else folder / "attachments" / name)
            try:
                # Outlook's SaveAsFile replaces a file without asking, so one that's there already is never handed to it.
                if target.exists():
                    raise FileExistsError(name)
                fs.makedirs(target.parent)
                if attachment.data is not None:  # read from the email's .msg, or a file a program handed over (release 5.33)
                    fs.write_copy(target, attachment.data)
                elif attachment.save:
                    attachment.save(target)
                sources[doc] = target
            except Exception as e:  # noqa: BLE001
                result.problems.append(f"The attachment {name} couldn't be saved ({type(e).__name__}).")
                log.warning("capture %s: attachment %s not saved: %s", capture_id, doc, type(e).__name__)
                continue
        elif row.path and not keeps_no_text(row.path) and row.found:  # a path that couldn't be reached isn't read (release 5.214)
            sources[doc] = Path(row.path)
            # A file dropped on Save: a file of DocRepo's own from now on, so nothing depends on the original staying put.
            place = files_for(doc)
            target = place / saved_names[doc] if place is not None and doc in saved_names else held.get(doc) if row.save_a_copy else None
            if target is None:
                continue
            try:
                sources[doc] = fs.copy_file(Path(row.path), target)
            except (OSError, FileExistsError) as e:  # its text is still read from where it is
                result.problems.append(f"{Path(row.path).name} couldn't be saved in DocRepo ({type(e).__name__}), so it's read where it is for now.")
                log.warning("capture %s: saved file for %s failed: %s", capture_id, doc, type(e).__name__)
                # Release 5.214 (decision 926): it's linked after all, so no saved file's record names a file that isn't there.
                captures.unsave(conn, capture_id, doc, task=places.get(doc, holder) if doc in saved_names else None,
                                name=saved_names.get(doc))
    pictures = {doc for doc, row, _ in documents if row.part and row.part.kind == "picture"}
    for doc, source in sources.items():
        before = _old_text(data_root, doc) if doc in result.replaced else ""
        text = _record_text(conn, data_root, fs, settings, doc, source, result, picture=doc in pictures, shown=model.documents[doc].name,
                            fresh=doc in result.replaced)
        if before.strip() and text.strip() and before != text:
            difference = duplicates.difference(before, text)
            if difference:
                captures.add_version(conn, doc, at=model.captures[capture_id].saved, difference=difference)


def write_transcript(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, doc: str, name: str,
                     text: str, problems: list[str]) -> None:
    """Write a transcript's file in the meeting's Files folder and read its text for search, whole up to its own cap
    (release 5.170, decisions 797 and 799). A failure is a problem said, never its words in the log."""
    try:
        path = transcripts.write(fs, data_root, task_id, name, text)
    except OSError as e:
        problems.append(f"The transcript couldn't be saved as {name} ({type(e).__name__}).")
        log.warning("transcript %s not written: %s", doc, type(e).__name__)
        return
    holder = SaveResult(None, None, None, [], [], "")
    _record_text(conn, data_root, fs, settings, doc, path, holder, cap=transcripts.TEXT_CAP)
    problems.extend(holder.problems)


def write_meeting_record(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, doc: str,
                         name: str, text: str, problems: list[str]) -> None:
    """Write a kept meeting record's file in the meeting's Files folder and read its text for search, as a transcript's is
    (release 5.267, decision 1247). A failure is a problem said, never its words in the log."""
    try:
        path = fs.write_text(transcripts.path_of(data_root, task_id, name), text)
    except OSError as e:
        problems.append(f"The meeting record couldn't be saved as {name} ({type(e).__name__}).")
        log.warning("meeting record %s not written: %s", doc, type(e).__name__)
        return
    holder = SaveResult(None, None, None, [], [], "")
    _record_text(conn, data_root, fs, settings, doc, path, holder, cap=transcripts.TEXT_CAP)
    problems.extend(holder.problems)


def _record_text(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, doc: str, source: Path, result: SaveResult,
                 picture: bool = False, shown: str = "", cap: int | None = None, fresh: bool = False) -> str:
    """Pull a document's plain text into Documents/<id>/extracted.txt, and note its size, time and checksum. A picture has
    no text to read, so that isn't a problem (release 5.33). ``shown`` is the name a problem says: the document's, not its
    saved file's dated one. With ``fresh`` (a document whose saved file was just replaced, release 5.206), extracted.txt
    is written even with no text, so the old file's words don't stay as the new one's. Returns the text read.

    A file that can't be opened is a problem said. Its document is marked "error" only when it has no text already: one
    reused with its text from an earlier capture keeps its text and status (release 5.214, decision 925)."""
    name = shown or source.name
    try:
        info = file_info(source)
    except OSError as e:
        result.problems.append(f"{name} couldn't be opened ({type(e).__name__}), so its text wasn't saved.")
        had = conn.execute("SELECT text_chars FROM documents WHERE id = ?", (doc,)).fetchone()
        if fresh or not (had and had["text_chars"]):
            conn.execute("UPDATE documents SET text_status = 'error', text_note = ? WHERE id = ?", (f"couldn't open it ({type(e).__name__})", doc))
        return ""
    found = extract_text(source, cap or settings.extracted_text_cap_chars)
    if found.text or fresh:
        try:
            fs.write_text(data_root / "Documents" / doc / "extracted.txt", found.text)
        except OSError as e:
            result.problems.append(f"The text of {name} couldn't be saved ({type(e).__name__}).")
    if found.status == "error" or found.status == "none" and not picture:
        result.problems.append(f"{name}: {found.note}.")
    with transaction(conn):
        conn.execute(
            "UPDATE documents SET text_status = ?, text_chars = ?, text_note = ?, size = ?, modified = ?, sha256 = ?, checked = ? WHERE id = ?",
            (found.status, len(found.text), found.note or None, info.size, info.modified, info.sha256, stamp(datetime.now()), doc),
        )
    return found.text


def _unused_text(n: int) -> str:
    return "1 line wasn't used: it stays in the notes." if n == 1 else f"{n} lines weren't used: they stay in the notes."


def _message(conn: sqlite3.Connection, draft: CaptureDraft, r: SaveResult, targets: list[str], typed_title: bool,
             model: Model | None = None) -> str:
    """What Save did, in a sentence or two, for the notification. ``model``: docs.db as it is now, when the caller has it
    (release 5.303)."""
    model = model if model is not None else Model(conn)
    t = model.tasks.get(draft.task) if draft.task else None
    bits = []
    if r.created_task and r.filed_capture:
        new = model.task(r.created_task)
        bits.append(f"Created {new.id}, {new.title}{f', under {t.title}' if t else ''}, and filed {r.filed_capture} to it.")
    elif r.created_task:
        new = model.task(r.created_task)
        under = t.title if t else model.task(model.parents_of(new.id)[0]).title if model.parents_of(new.id) else ""  # a quick task's
        what = kinds.a_kind(draft.new_task.kind) if draft.new_task.kind != kinds.TASK else ""  # release 5.337 (decision 1672)
        where = " ".join(x for x in (what, f"under {under}" if under else "") if x)
        bits.append(f"Created {new.id}, {new.title}{f', {where}' if where else ''}." + ("" if typed_title else " The title came from the content text."))
    if r.updated_task and t:
        n = len(r.changes)
        bits.append(f"{n} change{'s' if n != 1 else ''} in the history of {t.title}." if n else f"Added to the history of {t.title}." if r.capture_id else "")
    if r.noted_on:  # a note that's no capture (release 5.69)
        page = model.task(r.noted_on).title
        bits.append(f"Added to the notes of {page}, under {_and_list(r.noted_under)}." if r.noted_under else f"Added to the notes of {page}.")
    elif "note" in draft.types and not r.created_task and not r.updated_task and not r.meeting:
        bits.append(f"Added to the raw text log of {t.title}." if t else "" if targets else "Kept as an unfiled capture, listed under Unfiled.")
    if targets:
        others = [model.target_name(x) for x in targets if x != TODAY]
        bits.append("On " + " and ".join(["Today"] * (TODAY in targets) + [f"the agenda of {_and_list(others)}"] * bool(others)) + ".")
    # Meeting notes and items (release 5.8).
    if r.meeting:
        m = model.task(r.meeting)
        if r.meeting != draft.task:
            bits.insert(0, f"Made the meeting {m.title}{f', under {t.title}' if t else ''}.")
        bits.append(f"Added to the raw text log of {m.title}.")
    counts = [f"{n} {items.KIND_NAMES[k].lower()}{'s' if n > 1 else ''}" for k, n in r.made.items() if n]
    if counts:
        bits.append(f"Made {_and_list(counts)} from its entries.")
    if r.placed:  # a meeting that had no place (release 5.343, decisions 1735 and 1736)
        into = model.task(r.placed.home).title
        if r.placed.filed:
            earlier = len(r.placed.with_it or [])
            bits.append(f"Filed {model.task(r.placed.filed).title} under {into}, its follow-ups there too"
                        + (f", {earlier} from before among them." if earlier else "."))
        else:
            bits.append(f"Its follow-ups are {'in' if r.placed.quick else 'under'} {into}.")
    if r.unused:
        bits.append(_unused_text(r.unused))
    if r.discussed:
        bits.append(f"{r.discussed} agenda item{'s' if r.discussed > 1 else ''} closed as Discussed.")
    text = (f"Saved {r.capture_id}. " if r.capture_id else "") + " ".join(b for b in bits if b)
    if r.added_people:
        text += f" Added {' and '.join(r.added_people)} to people."
    return text.strip()


def _log_line(draft: CaptureDraft, r: SaveResult, targets: list[str], documents: list[str]) -> str:
    """The log's account of a save: IDs and counts only, never content."""
    parts = []
    if r.created_task:
        parts.append(f"new task {r.created_task}" + (f" under {draft.task}" if draft.task else ""))
    if r.updated_task:
        parts.append(f"update to {r.updated_task}, {len(r.changes)} changes")
    if r.noted_on:
        parts.append(f"note on {r.noted_on}'s notes page, no capture")
    elif "note" in draft.types and draft.task and not r.created_task and not r.updated_task:
        parts.append(f"raw text log of {draft.task}")
    if targets:
        parts.append(f"agenda items for {', '.join(targets)}")
    if documents:
        parts.append(f"documents {', '.join(documents)}")
    if r.meeting:
        parts.append(f"meeting {r.meeting}")
    if r.items:
        parts.append(f"items {', '.join(r.items)}")
    if r.discussed:
        parts.append(f"{r.discussed} agenda items discussed")
    if r.problems:
        parts.append(f"{len(r.problems)} problems with files")
    return "; ".join(parts) or "unfiled"
