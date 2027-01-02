"""Outlook conversations, and the task each one follows (the knowledge base's stage K8, release 5.101, KB decisions 32 to 34).

Every email Outlook sends carries a conversation index (the ``Thread-Index`` header, ``PR_CONVERSATION_INDEX``), which a
reply keeps and adds to. MS-OXOMSG 2.2.1.3 gives its shape: a 22-byte header (a reserved byte that is 0x01, the time in
5 bytes, then the conversation's GUID in 16 bytes), then one 5-byte response level for each reply or forward. The GUID is
the conversation's **key**: the same in every email of the conversation, whatever its subject. Outlook's own
ConversationID is that GUID only when the email's conversation index tracking flag is set; otherwise it's an MD5 hash of
the subject (MS-OXOMSG 2.2.1.2), so DocRepo keys on the index and never on the ID, and never on the subject.

A conversation **follows the task it was last filed to** (KB decision 32): the newest live capture with an email of that
conversation and a task, or a T-mail opened from a task (K8's release B), whichever is later. A discarded task is
skipped, and the filing before it counts. The capture window fills its task picker from it (``pick``), shown as "from
conversation", for the owner to keep or change; a task picked by hand, then one ``#`` task, win over it (decision 33).

Since release 5.105 each email counts on its own (``email_filing``), from the corporate computer's first results: an
email that's already captured counts with its own capture's task, found by its Message-ID, before its conversation's
latest filing, so two captured emails filed on two tasks empty the picker; and a reply whose conversation DocRepo
doesn't know (Exchange gives a reply whose subject was changed a new conversation index) follows the captured email its
In-Reply-To or References names.

A **T-mail** (K8's release B, also release 5.105) is an email DocRepo opens in Outlook from a task, new or a Reply all
to a captured email, for the owner to write and send. ``record_t_mail`` keeps it in ``t_mails`` with its conversation,
so its conversation follows that task from the moment it's opened. ``new_index`` makes a new conversation's index in
MS-OXOMSG's shape, for a new email Outlook gives none (KB decision 39).

``backfill`` gives the emails captured before this release their identifiers, read from each saved .msg without Outlook
(KB decision 27): the ``email-ids`` command. It never changes a .msg file. On a dry run (release 5.207, KB decision 78)
``holdings`` also reads every saved .msg and counts what it holds: addresses by kind and route, recipient tables, the
from-me flag and the identifiers. Numbers only, never an address, a name or a subject.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import struct
import uuid
import weakref
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo.db import transaction

if TYPE_CHECKING:
    from docrepo.model import Capture, CaptureEmail, Model
    from docrepo.save import EmailItem

log = logging.getLogger(__name__)

HEADER = 22  # the conversation index's header: 0x01, the time in 5 bytes, the GUID in 16
LEVEL = 5  # each reply or forward adds a response level of 5 bytes
RESERVED = 0x01
GUID = slice(6, 22)
#: How long a T-mail is looked for in Sent Items after it's opened (KB decision 45, K8's release C).
WAIT_DAYS = 14

_HEX = re.compile(r"[0-9A-Fa-f]*\Z")


def clean_hex(value: object) -> str:
    """An index or ID as DocRepo keeps it: uppercase hex, from bytes or from Outlook's hex string. "" for nothing, or for
    text that isn't hex."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex().upper()
    if isinstance(value, str):
        text = "".join(value.split())
        return text.upper() if text and len(text) % 2 == 0 and _HEX.match(text) else ""
    return ""


def _bytes(index: str) -> bytes:
    try:
        return bytes.fromhex(index)
    except ValueError:
        return b""


def well_formed(index: str) -> bool:
    """Whether an index (as hex) has MS-OXOMSG's shape: at least the 22-byte header, 22 plus a multiple of 5 in all, and
    0x01 first."""
    raw = _bytes(clean_hex(index))
    return len(raw) >= HEADER and (len(raw) - HEADER) % LEVEL == 0 and raw[0] == RESERVED


def key(index: object) -> str:
    """The conversation's key: the GUID in the index's header, as 32 hex characters. "" when the index has no key."""
    hexed = clean_hex(index)
    return _bytes(hexed)[GUID].hex().upper() if well_formed(hexed) else ""


def replies(index: object) -> int:
    """How many replies and forwards deep the email is in its conversation: 0 for the first email; -1 for no key."""
    hexed = clean_hex(index)
    return (len(_bytes(hexed)) - HEADER) // LEVEL if well_formed(hexed) else -1


def layout(index: object) -> str:
    """The index's layout in words, for the troubleshooting report: never its value."""
    raw = _bytes(clean_hex(index))
    if not raw:
        return "none"
    if well_formed(clean_hex(index)):
        depth = (len(raw) - HEADER) // LEVEL
        return f"MS-OXOMSG's layout, {len(raw)} bytes: the header and {depth} repl{'y' if depth == 1 else 'ies'}"
    return f"another layout: {len(raw)} bytes, first byte 0x{raw[0]:02X}, so no key"


def within(child: object, parent: object) -> bool:
    """Whether ``child`` is a reply (or a reply's reply) in ``parent``'s conversation, by its index starting with the
    parent's whole index and going on."""
    c, p = clean_hex(child), clean_hex(parent)
    return bool(key(c)) and len(c) > len(p) and c.startswith(p) and key(c) == key(p)


#: Seconds from FILETIME's start (1601-01-01) to the Unix epoch's.
_FILETIME_EPOCH = 11_644_473_600


def new_index(now: datetime, guid: bytes | None = None) -> str:
    """A new conversation's index, as hex, in MS-OXOMSG 2.2.1.3's shape (KB decision 39): 0x01, the time in 5 bytes, then
    a new GUID. The time is the FILETIME's bytes after its first (0x01 from 1829 to 2057), to the nearest 6.5 ms, as
    Outlook writes it; only the GUID is the key."""
    when = now if now.tzinfo else now.astimezone()
    ticks = int((when.astimezone(timezone.utc).timestamp() + _FILETIME_EPOCH) * 10_000_000)
    raw = bytes([RESERVED]) + struct.pack(">Q", ticks)[1:6] + (guid if guid is not None else uuid.uuid4().bytes)
    return raw.hex().upper()


def level_times(index: object) -> list[datetime]:
    """When each email of an index's chain was sent, as the index says it (release 5.277, the design workspace's
    ``docs/mods/file-navigation-plan.md``, decision 1329): the first item the header's time (the conversation's first
    email), then one for each response level, so ``level_times(index)[d]`` is the email ``d`` replies deep. Each in UTC.

    MS-OXOMSG 2.2.1.3: the header's 5 time bytes are the FILETIME's after its first, to 6.5 ms; each level's first 32 bits
    are a code bit and 31 bits of the time since the header's, in FILETIME's 100 ns units: with code 0 they're the
    difference's bits from bit 18 up, with code 1 from bit 23 up. [] for an index without MS-OXOMSG's shape."""
    raw = _bytes(clean_hex(index))
    if not well_formed(clean_hex(index)):
        return []
    start = int.from_bytes(raw[:6], "big") << 16  # 0x01 is the FILETIME's own first byte from 1829 to 2057
    out = []
    for at in [start] + [start + _delta(raw[HEADER + i * LEVEL:HEADER + i * LEVEL + 4]) for i in range((len(raw) - HEADER) // LEVEL)]:
        seconds = at / 10_000_000 - _FILETIME_EPOCH
        try:
            out.append(datetime.fromtimestamp(seconds, timezone.utc))
        except (OverflowError, OSError, ValueError):  # a time no clock can say: the index is someone else's shape
            return []
    return out


def _delta(level: bytes) -> int:
    """A response level's time since the header's, in 100 ns units (``level_times``)."""
    bits = int.from_bytes(level, "big")
    return (bits & 0x7FFFFFFF) << (23 if bits >> 31 else 18)


_MESSAGE_ID = re.compile(r"<[^<>\s]+>")


def message_ids(text: str) -> list[str]:
    """The Message-IDs in a Message-ID, In-Reply-To or References header, in order: each ``<…>``, or the whole text when
    it's one ID without its angle brackets."""
    found = _MESSAGE_ID.findall(text or "")
    if found:
        return found
    bare = (text or "").strip()
    return [f"<{bare}>"] if bare and not any(ch.isspace() for ch in bare) and "@" in bare else []


# ---- which task a conversation follows ----
@dataclass(frozen=True)
class Filing:
    """One time a conversation was filed to a task: by a capture (``capture``) or by a T-mail opened from it."""

    task: str
    at: str  # a stored time, "YYYY-MM-DD HH:MM:SS"
    capture: str | None = None
    t_mail: int | None = None
    #: How an email found it (release 5.105): "conversation" (its conversation's latest filing), "email" (the email's own
    #: capture, by its Message-ID) or "reply" (the capture of the email its In-Reply-To or References names).
    how: str = "conversation"


@dataclass(frozen=True)
class Pick:
    """What the capture window's task picker takes from a capture's emails: one task, or nothing with the tasks that
    disagree (``mixed``)."""

    task: str | None = None
    closed: bool = False
    filing: Filing | None = None
    mixed: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Known:
    """What a model's captures and T-mails teach: each conversation's filings, and each captured email's, by its
    Message-ID, oldest first."""

    by_conversation: dict[str, list[Filing]]
    by_message: dict[str, list[Filing]]


_KNOWN: "weakref.WeakKeyDictionary[Model, _Known]" = weakref.WeakKeyDictionary()


def _known(model: Model) -> _Known:
    """Worked out once per model."""
    cached = _KNOWN.get(model)
    if cached is not None:
        return cached
    out: dict[str, list[Filing]] = {}
    messages: dict[str, list[Filing]] = {}
    for c in model.captures.values():
        task = c.task or c.filed_to
        if c.discarded or not task:
            continue
        at = max(c.saved, c.filed or "")
        for e in c.emails:
            if e.conversation:
                out.setdefault(e.conversation, []).append(Filing(task, at, capture=c.id))
            for mid in message_ids(e.message_id)[:1]:
                messages.setdefault(mid, []).append(Filing(task, at, capture=c.id, how="email"))
    for t in model.t_mails:
        if t.conversation:
            out.setdefault(t.conversation, []).append(Filing(t.task, t.opened, t_mail=t.id))
    for found in (*out.values(), *messages.values()):
        found.sort(key=lambda f: (f.at, f.capture or "", f.t_mail or 0))
    known = _Known(out, messages)
    _KNOWN[model] = known
    return known


def filings(model: Model) -> dict[str, list[Filing]]:
    """Each conversation's filings, oldest first: every live capture with a task and an email of it, and every T-mail."""
    return _known(model).by_conversation


def message_filings(model: Model, message_id: str) -> list[Filing]:
    """Every filing of the email with this Message-ID (as ``message_ids`` gives it), by each live capture of it with a
    task, oldest first: what the email intake asks of a reply's answered email (release 5.265, call 1232)."""
    return list(_known(model).by_message.get(message_id, []))


def _latest_live(model: Model, found: list[Filing]) -> Filing | None:
    """The latest of ``found`` whose task is still there: a discarded task is skipped, and the filing before it counts."""
    for f in reversed(found):
        t = model.tasks.get(f.task)
        if t is not None and not t.discarded:
            return f
    return None


def task_for(model: Model, conversation: str) -> Filing | None:
    """The filing a conversation follows: its latest to a task that's still there (decision 32)."""
    return _latest_live(model, filings(model).get(conversation, []))


def email_filing(model: Model, email: EmailItem) -> Filing | None:
    """The filing one email follows (release 5.105): its own capture's, when it's already captured (by its Message-ID);
    else its conversation's latest filing; else, when DocRepo doesn't know its conversation (a reply whose subject was
    changed has a new one), the capture of the email it answers, by its In-Reply-To, then its References from the
    newest back."""
    known = _known(model)
    for mid in message_ids(email.message_id)[:1]:
        if (f := _latest_live(model, known.by_message.get(mid, []))) is not None:
            return f
    k = key(email.conversation_index)
    if k and (f := task_for(model, k)) is not None:
        return f
    answered = [*message_ids(email.in_reply_to), *reversed(message_ids(email.refs))]
    for mid in dict.fromkeys(answered):
        if (f := _latest_live(model, known.by_message.get(mid, []))) is not None:
            return replace(f, how="reply")
    return None


def _choose(model: Model, found: Iterable[Filing | None]) -> Pick:
    """One task from the filings found, or none with the tasks named when they disagree (decision 33)."""
    tasks: dict[str, Filing] = {}
    for f in found:
        if f is not None and (f.task not in tasks or f.at > tasks[f.task].at):
            tasks[f.task] = f
    if len(tasks) == 1:
        task, f = next(iter(tasks.items()))
        return Pick(task, model.tasks[task].state == "Closed", f)
    return Pick(mixed=tuple(sorted(tasks))) if tasks else Pick()


def pick(model: Model, conversations: list[str]) -> Pick:
    """The task a capture's emails' conversations follow: their one task, or none with the tasks named when they follow
    different tasks (decision 33)."""
    return _choose(model, (task_for(model, c) for c in dict.fromkeys(c for c in conversations if c)))


def pick_emails(model: Model, emails: list[EmailItem]) -> Pick:
    """The task a capture's emails follow, each by ``email_filing`` (release 5.105): their one task, or none with the
    tasks named when they disagree. The capture window and the pinned window use it."""
    return _choose(model, (email_filing(model, e) for e in emails))


def note(model: Model, p: Pick) -> str:
    """The picker's tooltip for a task from the conversation: where the link came from."""
    if p.task is None or p.filing is None:
        return ""
    t, f = model.tasks[p.task], p.filing
    day = f.at[:10]
    if f.how == "email":
        return f"This email was filed to {t.title} on {day} ({f.capture}). Pick another task to change it."
    if f.how == "reply":
        return f"The email this one answers was filed to {t.title} on {day} ({f.capture}). Pick another task to change it."
    if f.capture:
        return f"An email in this conversation was filed to {t.title} on {day} ({f.capture}). Pick another task to change it."
    return f"This conversation started with a T-mail from {t.title} on {day}. Pick another task to change it."


def email_keys(emails: list[EmailItem]) -> list[str]:
    """The conversations of a capture's emails, in order, with no key left out."""
    return [k for k in (key(e.conversation_index) for e in emails) if k]


# ---- T-mails (K8's release B, release 5.105) ----
def record_t_mail(conn: sqlite3.Connection, task: str, kind: str, opened: str, index: str, reply_capture: str | None = None,
                  reply_pos: int | None = None, untagged: bool = False) -> int | None:
    """Keep a T-mail DocRepo opened: its task, its kind (new, a reply to which capture's email, or since release 5.125
    an ask), when, and its conversation from its whole index, so the conversation follows the task from now on. None,
    and nothing kept, when the index has no key: then nothing could find the task by it. With ``untagged`` (an ask,
    whose "asked Mon" counts even so) it's kept with no conversation, and its id is returned."""
    k = key(index)
    if not k and not untagged:
        return None
    with transaction(conn):
        cur = conn.execute("INSERT INTO t_mails (task, kind, reply_capture, reply_pos, opened, conversation, conversation_index) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)", (task, kind, reply_capture, reply_pos, opened, k or None, clean_hex(index) or None))
    log.info("T-mail %s opened from %s (%s%s), conversation %s", cur.lastrowid, task, kind,
             f" to {reply_capture} email {reply_pos + 1}" if reply_capture is not None and reply_pos is not None else "",
             f"{k[:8]}…" if k else "none")
    return cur.lastrowid


def learn_index(conn: sqlite3.Connection, t_mail: int, index: str, same_conversation: bool = False) -> bool:
    """Give a T-mail kept with no conversation the index Outlook gave its email later (release 5.141): a new email Outlook
    wouldn't let DocRepo tag gets one only when it's sent. From then on its conversation follows its task, as any T-mail's
    does. False, and nothing changed, for an index with no key or a T-mail that already has a conversation.

    With ``same_conversation`` (release 5.237, the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decisions
    1043 and 1044: an email Log progress sent) a T-mail that has a conversation also takes the index when it's of the
    **same** conversation (the same key) and differs from the one kept: the index Outlook sent the email with, which a
    reply read from its draft may not have had yet. An index of another conversation is never taken. True when it changed
    anything."""
    k = key(index)
    if not k:
        return False
    hexed = clean_hex(index)
    with transaction(conn):
        if same_conversation:
            changed = conn.execute("UPDATE t_mails SET conversation = ?, conversation_index = ? WHERE id = ? AND (conversation IS NULL "
                                   "OR (conversation = ? AND (conversation_index IS NULL OR conversation_index <> ?)))",
                                   (k, hexed, t_mail, k, hexed)).rowcount
        else:
            changed = conn.execute("UPDATE t_mails SET conversation = ?, conversation_index = ? WHERE id = ? AND conversation IS NULL",
                                   (k, hexed, t_mail)).rowcount
    if changed:
        log.info("T-mail %s: its conversation index learned when sent, %s… (%s)", t_mail, k[:8], layout(hexed))
    return bool(changed)


def take_over(conn: sqlite3.Connection, t_mail: int, kind: str, opened: str, index: str, task: str | None = None) -> None:
    """A T-mail DocRepo opened, taken over by Log progress logged on its own draft (release 5.296, the design workspace's
    ``docs/mods/meeting-emails-plan.md``, RQ7: one email, one T-mail), in place of a second T-mail for the same email.
    Its kind becomes ``kind`` (``progress``, which the table's check allows: no schema change) and its time ``opened``,
    the log's, as the T-mail Log progress kept would have had them, so the update logged with it finds it and the watch
    waits for its copy from then. It learns the draft's index when that's of its own conversation, or it had none
    (``learn_index``). ``task``, when given, is the task it moves to, Log progress's on another task: its conversation
    follows it there. The email a reply answers, its capture (none yet) and the waits that name it stay as they are."""
    with transaction(conn):
        learn_index(conn, t_mail, index, same_conversation=True)
        if task is None:
            conn.execute("UPDATE t_mails SET kind = ?, opened = ? WHERE id = ?", (kind, opened, t_mail))
        else:
            conn.execute("UPDATE t_mails SET kind = ?, opened = ?, task = ? WHERE id = ?", (kind, opened, task, t_mail))
    log.info("T-mail %s taken over by Log progress, as %s%s", t_mail, kind, f", moved to {task}" if task else "")


def reply_task(model: Model, capture: Capture, preferred: str | None = None) -> str | None:
    """The task a Reply all to one of a capture's emails is a T-mail of: ``preferred`` (the task whose page or Find files
    it was clicked on) when the capture belongs to it, else the first task it belongs to that's still there; None for an
    unfiled capture, whose reply is opened but not kept."""
    live = [t for t in model.capture_tasks(capture) if t in model.tasks and not model.tasks[t].discarded]
    return preferred if preferred in live else (live[0] if live else None)


def can_reply(email: CaptureEmail) -> bool:
    """Whether Reply all can find an email: by its place in Outlook, or its saved .msg."""
    return bool(email.entry_id or email.file)


def latest_email(model: Model, task_id: str) -> tuple[Capture, CaptureEmail] | None:
    """The newest email filed to a task, by when it was sent (then when it was captured), that Reply all can find: New
    T-mail's arrow offers Reply all to it (decision 36)."""
    best: tuple[tuple[str, str, int], Capture, CaptureEmail] | None = None
    for c in model.captures.values():
        if c.discarded or task_id not in model.capture_tasks(c):
            continue
        for e in c.emails:
            if can_reply(e):
                rank = (e.sent or "", c.saved, e.pos)
                if best is None or rank > best[0]:
                    best = (rank, c, e)
    return (best[1], best[2]) if best else None


# ---- the backfill: email-ids ----
_MSG_NAME = re.compile(r"email(?: (\d+))?\.msg\Z", re.IGNORECASE)

IDENTIFIERS = ("conversation", "conversation_index", "conversation_id", "conversation_topic", "conversation_tracking",
               "message_id", "in_reply_to", "refs")


@dataclass
class Backfill:
    """What ``email-ids`` found and did, as counts."""

    captures: int = 0
    filled: int = 0  # rows given their identifiers
    made: int = 0  # rows made for captures from before release 5.74, which had none
    keyed: int = 0  # of those, how many have a conversation key
    missing: int = 0  # .msg files named in docs.db and not in the capture's folder
    unreadable: list[str] = field(default_factory=list)  # capture IDs whose .msg couldn't be read
    #: What every saved email holds, counted on a dry run (release 5.207, KB decision 78): the report's second block.
    holds: Holdings | None = None

    def lines(self, dry_run: bool) -> list[str]:
        return self._first(dry_run) + (["", *self.holds.lines()] if self.holds is not None else [])

    def _first(self, dry_run: bool) -> list[str]:
        verb = "Would give" if dry_run else "Gave"
        return [
            f"Looked at {self.captures} capture{'s' if self.captures != 1 else ''} with saved emails.",
            f"{verb} {self.filled} email row{'s' if self.filled != 1 else ''} their Outlook identifiers, and "
            f"{'would make' if dry_run else 'made'} {self.made} row{'s' if self.made != 1 else ''} for emails captured before release 5.74.",
            f"{self.keyed} of them have a conversation key, so their conversations now follow their captures' tasks."
            if not dry_run else f"{self.keyed} of them have a conversation key.",
            *([f"{self.missing} .msg file{'s are' if self.missing != 1 else ' is'} named in docs.db but not in its capture's folder."]
              if self.missing else []),
            *([f"Couldn't read the .msg of {', '.join(self.unreadable[:10])}{' and more' if len(self.unreadable) > 10 else ''}."]
              if self.unreadable else []),
            "No .msg file was changed." if not dry_run else "Nothing was recorded (--dry-run).",
        ]


@dataclass
class Holdings:
    """What the saved emails hold (release 5.207, the knowledge base's decision 78), as counts only: for the corporate
    computer to say whether the index can match people by address (KB decision 88), and how many old emails thread. No
    address, name or subject is ever kept here."""

    emails: int = 0  # emails in captures
    with_msg: int = 0  # of them, those with a .msg named
    missing: int = 0  # .msg files named and not in their capture's folder
    unreadable: int = 0
    read: int = 0
    sender_routes: dict[str, int] = field(default_factory=dict)  # SMTP senders, by the route that gave the address
    sender_exchange: int = 0  # an Exchange address only
    sender_none: int = 0
    with_table: int = 0  # emails with a recipient table
    recipients_smtp: int = 0
    recipients_exchange: int = 0
    recipients_none: int = 0
    from_me: int = 0
    not_from_me: int = 0
    no_flags: int = 0
    keyed: int = 0  # with a conversation key
    message_id: int = 0
    replied: int = 0  # with In-Reply-To or References

    def count(self, email: EmailItem) -> None:
        """Count one email read from its .msg."""
        self.read += 1
        if email.sender_kind == "smtp":
            self.sender_routes[email.sender_route] = self.sender_routes.get(email.sender_route, 0) + 1
        elif email.sender_kind == "exchange":
            self.sender_exchange += 1
        else:
            self.sender_none += 1
        self.with_table += bool(email.recipients)
        for r in email.recipients:
            if r.address_kind == "smtp":
                self.recipients_smtp += 1
            elif r.address_kind == "exchange":
                self.recipients_exchange += 1
            else:
                self.recipients_none += 1
        if email.from_me is None:
            self.no_flags += 1
        elif email.from_me:
            self.from_me += 1
        else:
            self.not_from_me += 1
        self.keyed += bool(key(email.conversation_index))
        self.message_id += bool(email.message_id)
        self.replied += bool(email.in_reply_to or email.refs)

    def lines(self) -> list[str]:
        """The block, numbers and the routes' names only."""
        from docrepo.msg import SENDER_ROUTES

        smtp = sum(self.sender_routes.values())
        routes = "; ".join(f"{self.sender_routes.get(route, 0)} by {words}" for route, words in SENDER_ROUTES.items())
        return [
            "What the saved emails hold (counts only, release 5.207):",
            f"  Emails in captures: {self.emails}; with a .msg named: {self.with_msg}; .msg missing: {self.missing}; "
            f"unreadable: {self.unreadable}; read: {self.read}.",
            f"  Senders: {smtp} with an SMTP address ({routes}); {self.sender_exchange} with an Exchange address only; "
            f"{self.sender_none} with none.",
            f"  Recipients: {self.with_table} emails with a recipient table; {self.recipients_smtp} recipients with an SMTP address; "
            f"{self.recipients_exchange} with an Exchange address only; {self.recipients_none} with none.",
            f"  Flagged from me: {self.from_me}; not: {self.not_from_me}; without the flags: {self.no_flags}.",
            f"  With a conversation key: {self.keyed}; with a Message-ID: {self.message_id}; with In-Reply-To or References: {self.replied}.",
        ]


def holdings(conn: sqlite3.Connection, data_root: Path) -> Holdings:
    """Read every saved email's .msg, without Outlook, and count what it holds (KB decision 78). Every row of
    ``capture_emails``, and the saved .msg files of emails captured before release 5.74, which have no rows. Reads only."""
    from docrepo import msg, msg_meeting
    from docrepo.captures import capture_folder

    out = Holdings()
    for c in conn.execute("SELECT id, saved, source FROM captures ORDER BY id").fetchall():
        held = conn.execute("SELECT file FROM capture_emails WHERE capture = ? ORDER BY pos", (c["id"],)).fetchall()
        folder = capture_folder(data_root, c["id"], c["saved"])
        if held:
            out.emails += len(held)
            paths = [folder / r["file"] for r in held if r["file"]]
        elif c["source"] == "outlook_email":
            paths = saved_msg_files(folder)
            out.emails += len(paths)
        else:
            continue
        out.with_msg += len(paths)
        for path in paths:
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                out.missing += 1
                continue
            except OSError:
                out.unreadable += 1
                continue
            if msg_meeting.holds_meeting(data):  # not an email: nothing of it is read (release 5.345)
                continue
            try:
                out.count(msg.read(data))
            except msg.MsgError:
                out.unreadable += 1
    log.info("email-ids (dry run): counted %d saved emails, %d read", out.emails, out.read)
    return out


def identifier_values(email: EmailItem) -> dict[str, object]:
    """An email's identifiers as ``capture_emails`` keeps them (None for one it hasn't)."""
    tracking = email.conversation_tracking
    return {
        "conversation": key(email.conversation_index) or None,
        "conversation_index": clean_hex(email.conversation_index) or None,
        "conversation_id": clean_hex(email.conversation_id) or None,
        "conversation_topic": email.conversation_topic or None,
        "conversation_tracking": None if tracking is None else int(bool(tracking)),
        "message_id": email.message_id or None,
        "in_reply_to": email.in_reply_to or None,
        "refs": email.refs or None,
    }


def saved_msg_files(folder: Path) -> list[Path]:
    """A capture's saved emails, in their order: email.msg, then email 2.msg, email 3.msg and so on."""
    try:
        names = [p for p in folder.iterdir() if p.is_file() and _MSG_NAME.match(p.name)]
    except OSError:
        return []
    return sorted(names, key=lambda p: int(_MSG_NAME.match(p.name).group(1) or 1))  # type: ignore[union-attr]


def backfill(conn: sqlite3.Connection, data_root: Path, dry_run: bool = False) -> Backfill:
    """Read the Outlook identifiers of every saved email that has none from its .msg file, and record them; make the rows
    of emails captured before release 5.74. Only reads .msg files, never writes one (KB decisions 27 and 34)."""
    from docrepo import msg, msg_meeting
    from docrepo.captures import capture_folder

    out = Backfill()
    rows = conn.execute("SELECT id, saved, source FROM captures ORDER BY id").fetchall()
    for c in rows:
        held = conn.execute("SELECT pos, file, conversation_index, message_id FROM capture_emails WHERE capture = ? ORDER BY pos",
                            (c["id"],)).fetchall()
        folder = capture_folder(data_root, c["id"], c["saved"])
        if held:
            todo = [(r["pos"], r["file"]) for r in held if r["file"] and not r["conversation_index"] and not r["message_id"]]
            files = [(pos, folder / name) for pos, name in todo]
        elif c["source"] == "outlook_email":
            files = [(pos, path) for pos, path in enumerate(saved_msg_files(folder))]
        else:
            continue
        if not files and not held:
            continue
        out.captures += 1
        updates: list[tuple[int, str, object, bool]] = []
        for pos, path in files:
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                out.missing += 1
                continue
            except OSError:
                out.unreadable.append(c["id"])
                continue
            if msg_meeting.holds_meeting(data):  # not an email: nothing of it is read (release 5.345)
                continue
            try:
                email = msg.read(data)
            except msg.MsgError:
                out.unreadable.append(c["id"])
                continue
            updates.append((pos, path.name, email, bool(held)))
        if not updates:
            continue
        for _pos, _name, email, _had in updates:
            out.keyed += bool(key(email.conversation_index))
        out.filled += sum(had for *_, had in updates)
        out.made += sum(not had for *_, had in updates)
        if dry_run:
            continue
        with transaction(conn):
            for pos, name, email, had in updates:
                values = identifier_values(email)
                if had:
                    conn.execute(f"UPDATE capture_emails SET {', '.join(f'{k} = ?' for k in IDENTIFIERS)} WHERE capture = ? AND pos = ?",  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
                                 (*values.values(), c["id"], pos))
                else:
                    conn.execute(f"INSERT INTO capture_emails (capture, pos, file, subject, sender, sent, description, {', '.join(IDENTIFIERS)}) "  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
                                 f"VALUES (?, ?, ?, ?, ?, ?, NULL, {', '.join('?' for _ in IDENTIFIERS)})",
                                 (c["id"], pos, name, email.subject, email.sender, email.sent, *values.values()))
    log.info("email-ids%s: %d captures, %d rows filled, %d made, %d keyed", " (dry run)" if dry_run else "", out.captures, out.filled,
             out.made, out.keyed)
    if dry_run:
        out.holds = holdings(conn, data_root)  # the second block (release 5.207)
    return out
