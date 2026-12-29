"""T-mails captured when they're sent (the knowledge base's stage K8, release C, as release 5.123; KB decisions 42 to 45).

A T-mail (``docrepo.conversations``, ``docrepo.ui.t_mails``) is an email DocRepo opened in Outlook from a task, new or
a Reply all, kept in ``t_mails`` with its whole conversation index. When the owner sends it, Outlook keeps a copy in
Sent Items with that same index, and DocRepo saves that copy as a capture on the T-mail's task, with no window
(decision 44): a Note holding the email, as a dragged email makes, with its .msg, its attachments and its text.

DocRepo sees the copy arrive through Outlook's ``ItemAdd`` event on Sent Items (decision 43), and a sweep is the
backstop: at start-up, when the watch is joined to Outlook again, and every 5 minutes while a T-mail waits. A T-mail
is waited for 14 days from when it was opened (decision 45). Only an email whose **whole** conversation index is a
waiting T-mail's is opened; every other email in Sent Items is left alone. Each T-mail is captured once: its row then
names its capture, however often the event and the sweep see it.

**A new T-mail known by its draft** (release 5.141, the design workspace's ``docs/mods/email-progress-plan.md``,
decision 582). Where Outlook's security guard refuses DocRepo's conversation index (``PropertyAccessor``), a new email
has no index until it's sent, so nothing could match it. Such a T-mail is kept with its draft's place in Outlook
(``app_state``, ``t_mail_draft:<id>``, until a schema change moves it into ``t_mails``) and known when it's sent:
- the send is seen by Outlook's ``ItemSend`` event, which names the draft by its EntryID before it moves, with its final
  subject (and its index, should it have one by then); or, as the backstop, by the draft leaving Drafts, looked at every
  minute while it waits (``outlook.draft_state``: only its subject and index are read);
- its sent copy is then the email in Sent Items with a **new conversation's** index (22 bytes: no reply in it), that
  subject, sent between when the T-mail was opened and 30 minutes after the send was seen. Two such emails, or one that
  two T-mails could claim, are all left alone, and the report says so. Its index is then the T-mail's (``learn_index``),
  so its replies find the task, and it's saved like any T-mail's copy. Nothing is ever written on the email.

**A draft DocRepo sent itself** (release 5.164, the design workspace's ``docs/mods/log-progress-whole-plan.md``, decision
751). Log progress sends the owner's draft (``outlook.send_draft``). Just before it does, the kept draft is marked as
sent by DocRepo (``sent_by_docrepo``), so nothing of DocRepo's fetches or reads it again on its way out: Classic Outlook
stops sending an Outbox item that something has opened. Its sent copy is still known by its subject and the time it was
sent, as a draft seen sent is. When Outlook refuses the send, the mark comes off (``not_sent``) and the draft is watched
as before, for the owner to send.

**Log progress's sent email, captured and categorised** (release 5.237, the design workspace's
``docs/mods/group-b-2026-12-03-plan.md``, decisions 1042 to 1047, the owner's report: "sent but not captured, and it
gets no Outlook categorization"). A reply's index is read from its draft while it's being written, and Outlook may send
it with another; and a reply kept with no index, or one whose send nobody heard, could never be found. So:
- every email Log progress keeps is kept with its draft's place and subject (``keep_draft``), whatever its index, and
  one with no place (its save to Drafts failed) with its subject alone; ``sending`` marks each as sent by DocRepo;
- the watch listens before Log progress sends (``Watcher.listen``: Outlook joined and both events heard, nothing read),
  and at the send a DocRepo-sent draft takes the index Outlook gives the email then, when it's of the same
  conversation (``conversations.learn_index(same_conversation=True)``); the draft is kept, with DocRepo's send time,
  until its copy is captured;
- the backstop: a DocRepo-sent T-mail's copy is the one email in Sent Items in its conversation (any reply's depth; any
  index at all with no conversation yet), with its subject, sent from DocRepo's send to 30 minutes after
  (``match_drafts``); its index then becomes the T-mail's;
- since release 5.325 (the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decision 1593) an email Log
  progress logged and the **owner** then sent (its send refused, or Settings' switch off) is found the same way: its send,
  heard by ``ItemSend``, gives the time and the index, and marks it as DocRepo's own send does. Before, one with a
  conversation was looked for by the index read from its draft alone, so when Outlook sent it with another it was never
  captured and got no category. One with no subject is found too, in a known conversation;
- since the same release, when in doubt no copy is filed on a task: the send heard from Log progress's own refused attempt
  is dropped (``Watcher.refused``); none is taken while the draft is still in Drafts (``outlook.in_drafts``), none sent
  before the email was logged (``CLOCK_SKEW``), and none by subject and time for ``INDEX_FIRST`` when the send was heard
  with an index. The notice below says what wasn't found;
- 30 minutes after the send, a T-mail still waiting gets one notice, saying why when DocRepo knows (two emails would do,
  or its copy couldn't be saved: kept as ``t_mail_problem:<id>``); told once (``t_mail_told:<id>``);
- the sent copy of an email Log progress sent gets its task's category with Settings' "Log progress marks the email it
  sends" on (on by default), whatever "Mark filed emails in Outlook" says, and a category that wasn't set is said.

This module holds what doesn't need Outlook, so it's tested here: which T-mails wait, the match, and the save.
``docrepo.outlook`` reads Sent Items and copies the email; ``docrepo.app`` runs the watch and the sweep.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import conversations
from docrepo.db import set_state, transaction
from docrepo.layer0 import LinkRules
from docrepo.model import Model
from docrepo.outlook import OutlookError
from docrepo.save import CaptureDraft, EmailItem, SaveResult, email_rows, save_capture

if TYPE_CHECKING:
    from docrepo.config import Settings
    from docrepo.model import TMail
    from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: How often the sweep runs while a T-mail waits (decision 43).
SWEEP_MINUTES = 5
#: The most emails in Sent Items one sweep looks at, newest first, so a full Sent Items can't hold DocRepo up.
SWEEP_LIMIT = 400
#: A new T-mail's sent copy is looked for this long after its send was seen (release 5.141): the owner's own delay rule
#: holds an email in the Outbox a minute, and Outlook may be slow to file it.
SENT_WITHIN = timedelta(minutes=30)
#: How much earlier than the send a copy may say it was sent: Outlook's clock and DocRepo's, no more (release 5.325). An
#: earlier reply in the same conversation, sent just before this one was logged, is never taken for it.
CLOCK_SKEW = timedelta(seconds=10)
#: How long a copy is looked for only by the index its send was heard with, before its subject and time will do.
INDEX_FIRST = timedelta(minutes=5)
#: A new conversation's index: its 22-byte header and no reply (MS-OXOMSG 2.2.1.3), as hex.
NEW_INDEX_HEX = 44
DRAFT_KEY = "t_mail_draft:"
#: ``Draft.how`` for a draft Log progress sent itself (release 5.164, decision 751).
BY_DOCREPO = "docrepo"
#: The T-mail kind Log progress keeps its email as (``progress.KIND`` reads it here, as ``progress`` imports this module;
#: release 5.237, decision 1046).
PROGRESS_KIND = "progress"
#: A DocRepo-sent T-mail told as not captured yet, and when (release 5.237, decision 1045), dropped with its draft.
TOLD_KEY = "t_mail_told:"
#: Why a T-mail's copy wasn't captured, or its category set (release 5.237, decisions 1045 and 1046): words only, never
#: an email's content.
PROBLEM_KEY = "t_mail_problem:"
#: The notice's title, 30 minutes after a DocRepo send whose copy isn't found (decision 1045).
LATE_TITLE = "Log progress: email not captured yet"
#: What the report keeps of a category that wasn't set: the words the notice gave may name the task or the email, and
#: the report is copied out of DocRepo; a step Outlook refused is in its Outlook problems.
CATEGORY_NOT_SET = "its category wasn't set (an Outlook problem below says why, when Outlook refused it)"


# ---- a new T-mail's draft (release 5.141) ----
@dataclass(frozen=True)
class Draft:
    """Where a new T-mail Outlook wouldn't let DocRepo tag was kept as a draft, its subject when last seen, and when its
    send was seen ("" while it's still a draft), and how: "send" (``ItemSend``), "draft" (gone from Drafts) or
    ``BY_DOCREPO`` (Log progress sent it, release 5.164). ``index`` (release 5.325) is the one its send was heard with."""

    entry_id: str
    store_id: str
    subject: str = ""
    gone: str = ""
    how: str = ""
    index: str = ""


def keep_draft(conn: sqlite3.Connection, t_mail: int, entry_id: str, store_id: str, subject: str = "") -> None:
    """Keep a new T-mail's draft place, so it's known when it's sent. Since release 5.237 (decision 1042) Log progress
    keeps every email's, with its subject, whatever its index: with no place too, when its save to Drafts failed, so it's
    still known by its subject and the time DocRepo sent it."""
    _save(conn, t_mail, Draft(entry_id, store_id, subject))


def _save(conn: sqlite3.Connection, t_mail: int, d: Draft) -> None:
    set_state(conn, f"{DRAFT_KEY}{t_mail}", json.dumps({"entry": d.entry_id, "store": d.store_id, "subject": d.subject,
                                                         "gone": d.gone, "how": d.how, "index": d.index}))


def drop_draft(conn: sqlite3.Connection, t_mail: int) -> None:
    """Forget a new T-mail's draft: it has its index now, or it no longer waits, or (release 5.237) its copy is captured;
    and whether it was told as not captured yet, with it."""
    with transaction(conn):
        conn.execute("DELETE FROM app_state WHERE key IN (?, ?)", (f"{DRAFT_KEY}{t_mail}", f"{TOLD_KEY}{t_mail}"))


def keep_problem(conn: sqlite3.Connection, t_mail: int, words: str) -> None:
    """Why a T-mail's copy wasn't captured, or its category set (release 5.237, decisions 1045 and 1046): the problem's
    words only, for the notice and the report."""
    set_state(conn, f"{PROBLEM_KEY}{t_mail}", words)


def forget_problem(conn: sqlite3.Connection, t_mail: int) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM app_state WHERE key = ?", (f"{PROBLEM_KEY}{t_mail}",))


def _keyed(conn: sqlite3.Connection, prefix: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for row in conn.execute("SELECT key, value FROM app_state WHERE substr(key, 1, ?) = ?", (len(prefix), prefix)):
        try:
            out[int(row["key"][len(prefix):])] = str(row["value"] or "")
        except ValueError:
            continue
    return out


def problems(conn: sqlite3.Connection) -> dict[int, str]:
    """Every T-mail's kept problem (release 5.237), by T-mail ID."""
    return _keyed(conn, PROBLEM_KEY)


def told_when(conn: sqlite3.Connection) -> dict[int, str]:
    """The T-mails told as not captured yet (release 5.237, decision 1045), and when, by T-mail ID."""
    return _keyed(conn, TOLD_KEY)


def _problem_words(error: BaseException) -> str:
    """A capture's failure in words safe to keep and show: Outlook's own message (``outlook.describe``'s, with no address
    in it), or only the error's kind."""
    return str(error) if isinstance(error, OutlookError) else type(error).__name__


def sent_by_docrepo(conn: sqlite3.Connection, t_mail: int, subject: str, at: datetime) -> None:
    """Log progress is sending this T-mail's draft (release 5.164, decision 751): it's marked as sent then, by DocRepo, so
    ``watch_drafts`` never fetches it again; its copy is known by ``subject`` and ``at``. Nothing when no draft is kept
    (an email with a conversation index is known by it)."""
    d = drafts(conn).get(t_mail)
    if d is not None:
        _save(conn, t_mail, replace(d, subject=subject or d.subject, gone=_stamp(at), how=BY_DOCREPO, index=""))


def not_sent(conn: sqlite3.Connection, t_mail: int) -> None:
    """Outlook refused Log progress's send: the draft is kept as before, watched until the owner sends it."""
    d = drafts(conn).get(t_mail)
    if d is not None and d.how == BY_DOCREPO:
        _save(conn, t_mail, replace(d, gone="", how="", index=""))


def drafts(conn: sqlite3.Connection) -> dict[int, Draft]:
    """Every new T-mail's draft still kept, by T-mail ID."""
    out: dict[int, Draft] = {}
    for row in conn.execute("SELECT key, value FROM app_state WHERE substr(key, 1, ?) = ?", (len(DRAFT_KEY), DRAFT_KEY)):
        try:
            t_mail, v = int(row["key"][len(DRAFT_KEY):]), json.loads(row["value"])
            out[t_mail] = Draft(str(v.get("entry") or ""), str(v.get("store") or ""), str(v.get("subject") or ""),
                                str(v.get("gone") or ""), str(v.get("how") or ""), str(v.get("index") or ""))
        except (ValueError, TypeError, AttributeError):
            continue
    return out


def new_conversation(index: object) -> bool:
    """Whether an index starts a conversation: a key, and no reply in it (a new email's, not a reply's or a forward's)."""
    hexed = conversations.clean_hex(index)
    return bool(conversations.key(hexed)) and len(hexed) == NEW_INDEX_HEX


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def _opened_at(t: TMail) -> datetime | None:
    try:
        return datetime.fromisoformat(t.opened)
    except ValueError:
        return None


def waiting(model: Model, now: datetime, kept: Mapping[int, Draft] | None = None) -> list[TMail]:
    """The T-mails still looked for in Sent Items: not captured yet, opened in the last 14 days (decision 45), with an
    index that has a key, or (release 5.141) with no index but a draft kept in ``kept``, on a task that's still there.
    Oldest first."""
    since = now - timedelta(days=conversations.WAIT_DAYS)
    kept = kept or {}
    out = []
    for t in model.t_mails:
        at = _opened_at(t)
        task = model.tasks.get(t.task)
        known = conversations.key(t.conversation_index) or t.id in kept
        if t.capture or at is None or at < since or not known or task is None or task.discarded:
            continue
        out.append(t)
    return sorted(out, key=lambda t: (t.opened, t.id))


def any_waiting(conn: sqlite3.Connection, now: datetime) -> bool:
    """Whether a T-mail could still be waiting, read from ``t_mails`` alone: one not captured, opened in the last 14 days,
    with an index, or (release 5.141) with its draft kept. The app's tick asks this every minute, so on the days with none
    it builds no model."""
    since = (now - timedelta(days=conversations.WAIT_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    row = conn.execute("SELECT 1 FROM t_mails t WHERE t.capture IS NULL AND t.opened >= ? AND (t.conversation_index IS NOT NULL OR "
                       "EXISTS (SELECT 1 FROM app_state a WHERE a.key = ? || t.id)) LIMIT 1", (since, DRAFT_KEY)).fetchone()
    return row is not None


def oldest(waits: list[TMail]) -> datetime | None:
    """When the oldest waiting T-mail was opened: the sweep looks at the emails sent since then."""
    times = [x for x in (_opened_at(t) for t in waits) if x is not None]
    return min(times) if times else None


def match(waits: list[TMail], index: object) -> TMail | None:
    """The waiting T-mail whose whole conversation index is this email's, or None. A reply in the same conversation
    has a longer index, and an email of another conversation another key, so neither matches."""
    hexed = conversations.clean_hex(index)
    if not conversations.key(hexed):
        return None
    return next((t for t in waits if conversations.clean_hex(t.conversation_index) == hexed), None)


def _same_subject(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _gone_at(d: Draft) -> datetime | None:
    """When a draft's send was seen, or DocRepo sent it; None while it's a draft."""
    try:
        return datetime.fromisoformat(d.gone) if d.gone else None
    except ValueError:
        return None


def _index_first(t: TMail, d: Draft, now: datetime | None) -> bool:
    """Whether a T-mail's copy is still looked for only by its whole index (release 5.325, decision 1593): its send was
    heard with one, less than ``INDEX_FIRST`` ago."""
    gone = _gone_at(d)
    heard = conversations.clean_hex(d.index)
    return bool(conversations.key(heard)) and heard == conversations.clean_hex(t.conversation_index) and (
        now is None or gone is None or now < gone + INDEX_FIRST)


def _fits(copy, ours: bool, keyed: str) -> bool:
    """Whether a sent email's index could be a kept draft's copy: for 5.141's new T-mails a new conversation's only; for
    a draft Log progress sent (release 5.237, decision 1044) one in the T-mail's conversation, at any depth, or with no
    conversation kept, any index at all."""
    if not ours:
        return new_conversation(copy.index)
    return not keyed or conversations.key(copy.index) == keyed


def _logged_and_sent(kind: str, d: Draft) -> bool:
    """Whether a kept draft is one Log progress kept and that's been sent: by DocRepo, or, since release 5.325 (decision
    1593), by the owner, its send heard."""
    return d.how == BY_DOCREPO or (kind == PROGRESS_KIND and d.how == "send" and bool(d.gone))


def _window_open(kind: str, d: Draft, now: datetime) -> bool:
    """Whether the copy of a draft Log progress kept, and that's been sent, could still arrive in Sent Items within the time ``match_drafts`` takes it,
    with 5 minutes to spare for the two clocks."""
    gone = _gone_at(d)
    return _logged_and_sent(kind, d) and gone is not None and now <= gone + SENT_WITHIN + timedelta(minutes=5)


def match_drafts(waits: list[TMail], kept: Mapping[int, Draft], copies: list, now: datetime | None = None) -> tuple[list[tuple[TMail, object]], list[int]]:
    """New T-mails known by their draft (release 5.141), paired with their sent copies: for each whose send was seen
    and whose subject is known, the one email among ``copies`` with a new conversation's index, that subject, sent
    from when its send was seen (from when it was opened, when only its draft leaving Drafts was seen), less
    ``CLOCK_SKEW``, to 30 minutes after. Returns the pairs, and the T-mails left alone
    because two emails would do, or because another T-mail could claim the same email.

    A draft Log progress sent itself (release 5.237, decision 1044) is looked for even when its T-mail has a conversation:
    its copy is the email in that conversation (a reply at any depth: the index it was kept with may not be the one Outlook
    sent it with), or, with no conversation yet, an email with any index or none. The subject and the time are as for
    the others. One Log progress kept and the owner sent, its send heard, is looked for the same way (release 5.325, decision
    1593).

    When in doubt none is taken, as a wrong one would be filed on the task (release 5.325): one whose send was heard with an
    index is looked for by that index alone (``match``) until ``now`` is ``INDEX_FIRST`` past the send, and one with no
    subject only in a known conversation, since any other blank email would fit it. The late notice says it wasn't found."""
    claims: dict[int, list] = {}
    for t in waits:
        d = kept.get(t.id)
        opened = _opened_at(t)
        ours = d is not None and _logged_and_sent(t.kind, d)
        keyed = conversations.key(t.conversation_index)
        if d is None or (keyed and not ours) or not d.gone or not (d.subject.strip() or (ours and keyed)) or opened is None:
            continue
        if _index_first(t, d, now):
            continue
        gone = _gone_at(d)
        if gone is None:
            continue
        # Seen by the send, or sent by DocRepo, it was sent then; seen by the draft leaving Drafts, it was sent some time
        # after it was opened. Never before either (release 5.325).
        since = (max(gone, opened) if d.how in ("send", BY_DOCREPO) else opened) - CLOCK_SKEW
        claims[t.id] = [c for c in copies if _fits(c, ours, keyed) and _same_subject(c.subject, d.subject) and c.sent is not None
                        and since <= c.sent <= gone + SENT_WITHIN]
    by_entry: dict[str, int] = {}
    for found in claims.values():
        for c in found:
            by_entry[c.entry_id] = by_entry.get(c.entry_id, 0) + 1
    pairs, unsure = [], []
    for t in waits:
        found = claims.get(t.id)
        if not found:
            continue
        if len(found) == 1 and by_entry[found[0].entry_id] == 1:
            pairs.append((t, found[0]))
        else:
            unsure.append(t.id)
    return pairs, unsure


def still_waiting(conn: sqlite3.Connection, t_mail_id: int) -> bool:
    """Whether the T-mail hasn't been captured yet, read again from docs.db, so the event and the sweep never both save it."""
    row = conn.execute("SELECT capture FROM t_mails WHERE id = ?", (t_mail_id,)).fetchone()
    return row is not None and not row["capture"]


@dataclass(frozen=True)
class Captured:
    """A T-mail saved as a capture: its capture, task and subject, for the notification."""

    t_mail: int
    capture: str
    task: str
    subject: str
    result: SaveResult
    #: Why its category wasn't set, in Outlook's words, when it was to be (release 5.237, decision 1046); "" otherwise.
    category_problem: str = ""


def save_sent(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, t: TMail, email: EmailItem,
              at: datetime) -> Captured | None:
    """Save a T-mail's sent copy as a Note on its task (decision 44), as a dragged email is saved, and note the capture
    on its ``t_mails`` row. None when it was captured already."""
    if not still_waiting(conn, t.id):
        return None
    # Settings' link lists sort its links, as in the capture window (release 5.146, decision 640): Log progress's email too.
    draft = CaptureDraft(task=t.task, types={"note"}, files=email_rows(email, LinkRules.of(settings)))
    result = save_capture(conn, data_root, fs, settings, draft, at)
    if result.capture_id is None:
        return None
    with transaction(conn):
        conn.execute("UPDATE t_mails SET capture = ? WHERE id = ? AND capture IS NULL", (result.capture_id, t.id))
    log.info("T-mail %s captured when sent, as %s on %s", t.id, result.capture_id, t.task)
    return Captured(t.id, result.capture_id, t.task, email.subject, result)


def _short(subject: str) -> str:
    subject = (subject or "(no subject)").strip() or "(no subject)"
    return subject[:57] + "…" if len(subject) > 60 else subject


def _sentence(words: str) -> str:
    """A problem's words to follow a colon: its first letter small unless it starts with a name, its full stop its own."""
    words = words.strip().rstrip(".")
    first = words.split(" ", 1)[0]
    if words[:1].isupper() and first not in ("Outlook", "Outlook's", "DocRepo", "DocRepo's", "Windows") and not first.isupper():
        words = words[:1].lower() + words[1:]
    return words + "."


def notice(model: Model, c: Captured) -> str:
    """The notification's words (decision 44): "Captured your T-mail “Seal delivery” on Pump trial (C000412)". Since
    release 5.237 (decision 1046) a category that wasn't set says so, with Outlook's first problem."""
    title = model.tasks[c.task].title if c.task in model.tasks else c.task
    words = f"Captured your T-mail “{_short(c.subject)}” on {title} ({c.capture}). Click to open it; Discard is on its page."
    if c.category_problem:
        words += f" Its category wasn't set: {_sentence(c.category_problem)}"
    return words


def _ago(gap: timedelta) -> str:
    minutes = max(0, round(gap.total_seconds() / 60))
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = round(minutes / 60)
    if hours < 48:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{round(hours / 24)} days"


def late_notice(model: Model, t: TMail, d: Draft, now: datetime, unsure: bool = False, problem: str = "") -> str:
    """The notice 30 minutes after a DocRepo send whose copy isn't found (release 5.237, decision 1045): the email by its
    subject, its task by its name, and why when DocRepo knows (its copy found but not saved, or two emails that would
    do), else where to look."""
    title = model.tasks[t.task].title if t.task in model.tasks else t.task
    gone = _gone_at(d) or now
    if problem:
        why = f"Its copy was found but couldn't be saved: {_sentence(problem)}"
    elif unsure:
        why = "Two sent emails could be it, so DocRepo left both alone."
    else:
        why = "Settings → Troubleshooting report says why."
    return (f"“{_short(d.subject)}” was sent {_ago(now - gone)} ago, and DocRepo hasn't found its copy in Sent Items, so it "
            f"isn't on {title} yet. It keeps looking for {conversations.WAIT_DAYS} days. {why}")


class Watcher:
    """The watch on Sent Items and the sweep, for the app (decision 43). It joins Outlook only while a T-mail waits, and
    only when Outlook's window is open, so it never starts Outlook. ``schedule`` runs work after an Outlook event has
    returned (the app's ``QTimer.singleShot``); ``told`` gets each capture made, for the notification; ``told_late``
    (release 5.237, decision 1045) gets a title and words for each DocRepo-sent email not captured 30 minutes on. ``out``
    is the Outlook module, a fake in the tests."""

    def __init__(self, conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, now, told, schedule, out=None,
                 told_late=None) -> None:
        if out is None:
            from docrepo import outlook as out
        self.conn, self.data_root, self.fs, self.settings = conn, data_root, fs, settings
        self.now, self.told, self.schedule, self.out, self.told_late = now, told, schedule, out, told_late
        self.app: object | None = None  # the Outlook joined
        self.watch: object | None = None  # the ItemAdd watch, kept so its events keep coming
        self.send_watch: object | None = None  # the ItemSend watch (release 5.141), kept the same way
        self.pending: list = []  # SentCopy objects the event handed on, not yet looked at
        self.sends: list = []  # SendSeen objects ItemSend handed on, not yet looked at (release 5.141)
        self.unsure: list[int] = []  # new T-mails the last sweep left alone: two emails would do
        self.last_sweep: datetime | None = None
        self.last_found = 0  # captures the last sweep made
        self.last_problem = ""

    # ---- joining Outlook ----
    def waits(self) -> list[TMail]:
        return waiting(Model(self.conn), self.now(), drafts(self.conn))

    def watching(self) -> bool:
        return self.watch is not None

    def _drop(self, why: str) -> None:
        """Outlook went away (closed, or restarted): the next tick joins it again, and sweeps."""
        if self.watch is not None:
            log.info("T-mail watch: stopped (%s)", why)
        self.app, self.watch, self.send_watch, self.last_problem = None, None, None, why

    def listen(self) -> bool:
        """Join Outlook and hear both its events, Sent Items' ``ItemAdd`` and ``ItemSend``, when Outlook is open, and
        nothing more: no draft is read and no sweep runs, so nothing of DocRepo's touches Drafts or Sent Items (decision
        751). Log progress calls it just before it sends (release 5.237, decision 1043), so its own send is heard, whether
        or not a T-mail was waiting. True while listening."""
        if self.watch is not None:
            return True
        if not self.out.outlook_window_open():
            return False
        try:
            self.app, _how = self.out.connect()
            self.watch = self.out.watch_sent(self.app, self._heard)
        except Exception as e:  # noqa: BLE001 - Outlook, pywin32 or COM; tried again on the next tick
            self._drop(self.out.record_problem("watching Sent Items for T-mails (ItemAdd)", e))
            return False
        log.info("T-mail watch: watching Sent Items")
        try:
            self.send_watch = self.out.watch_send(self.app, self._heard_send)  # release 5.141; the draft watch is the backstop
        except Exception as e:  # noqa: BLE001 - Outlook, pywin32 or COM: drafts are still looked at every minute
            self.send_watch = None
            self.out.record_problem("watching Outlook's sends for T-mails (ItemSend)", e)
        return True

    def ensure(self) -> bool:
        """Join Outlook and watch Sent Items, when a T-mail waits and Outlook is open; sweep on joining (decision 43).
        True while watching."""
        if self.watch is not None:
            return True
        if not self.waits() or not self.listen():
            return False
        self.watch_drafts()
        self.sweep()
        return self.watch is not None

    def started(self) -> None:
        """A T-mail was just opened: watch for it now, rather than at the next tick."""
        self.ensure()

    def refused(self, entry_id: str) -> None:
        """Outlook refused, or DocRepo stopped, Log progress's own send (release 5.325, decision 1593): the send it was heard
        making is dropped before it's looked at, or it would mark the draft, still in Drafts, as sent."""
        self.sends = [s for s in self.sends if s.entry_id != entry_id]

    # ---- the event ----
    def _heard(self, copy) -> None:
        """Inside Outlook's event: only note it, and look after the event has returned."""
        self.pending.append(copy)
        self.schedule(self.look)

    def look(self) -> None:
        """Look at the emails the event handed on. One that matches no T-mail by its index, while a new T-mail known
        by its draft has been sent, brings the sweep, which sees every candidate before it takes one (release 5.141).
        Since release 5.237 (decision 1044) any email that matches none brings it while a draft Log progress sent waits
        for its copy, a reply too."""
        copies, self.pending = self.pending, []
        if not copies:
            return
        waits = self.waits()
        kept = drafts(self.conn)
        now = self.now()
        ours = any(_window_open(w.kind, kept[w.id], now) for w in waits if w.id in kept)
        sweep = False
        for copy in copies:
            t = match(waits, copy.index)
            if t is not None:
                self._capture(t, copy)
            elif ours or (new_conversation(copy.index) and any(kept[w.id].gone for w in waits if w.id in kept)):
                sweep = True
        if sweep:
            self.sweep()

    # ---- a new T-mail's send (release 5.141) ----
    def _heard_send(self, seen) -> None:
        """Inside Outlook's ItemSend: only note it, and look after the event has returned."""
        self.sends.append(seen)
        self.schedule(self.look_sends)

    def look_sends(self) -> None:
        """A new T-mail's draft being sent: its final subject and the time, and its index if it has one by now. Since
        release 5.237 (decision 1043) a draft Log progress sent takes the index Outlook sends it with, in its conversation."""
        seen, self.sends = self.sends, []
        if not seen:
            return
        for s in seen:
            kept = drafts(self.conn)
            logged = {r["id"] for r in self.conn.execute("SELECT id FROM t_mails WHERE kind = ?", (PROGRESS_KIND,))}
            for t_mail, d in kept.items():
                # one Log progress kept is heard each time (release 5.325): a send Outlook refused, or the owner stopped at
                # one of its prompts, is heard too, and the one that goes comes after
                if s.entry_id and s.entry_id == d.entry_id and (not d.gone or d.how == BY_DOCREPO or t_mail in logged):
                    self._sent(t_mail, d, s.subject or d.subject, s.index, "send", t_mail in logged)

    def _sent(self, t_mail: int, d: Draft, subject: str, index: str, how: str, logged: bool = False) -> None:
        if d.how == BY_DOCREPO:  # Log progress's own send, heard (release 5.237, decision 1043)
            learned = conversations.learn_index(self.conn, t_mail, index, same_conversation=True)
            if (subject and subject != d.subject) or index:
                _save(self.conn, t_mail, replace(d, subject=subject or d.subject, index=index or d.index))
            # The draft is kept, with DocRepo's send time, until its copy is captured: the backstop and the notice need it.
            log.info("T-mail %s: Log progress's send heard%s", t_mail, ", with the index it was sent with" if learned else "")
            return
        if logged:  # Log progress kept it and the owner sends it (release 5.325, decision 1593): as above, from now
            conversations.learn_index(self.conn, t_mail, index, same_conversation=True)
            _save(self.conn, t_mail, replace(d, subject=subject, gone=_stamp(self.now()), how=how, index=index))
            log.info("T-mail %s: logged by Log progress, the owner's send heard", t_mail)
            return
        if conversations.learn_index(self.conn, t_mail, index):
            drop_draft(self.conn, t_mail)  # an ordinary T-mail now, matched by its index
            return
        _save(self.conn, t_mail, replace(d, subject=subject, gone=_stamp(self.now()), how=how))
        log.info("T-mail %s: its draft was sent (seen by %s)", t_mail, "the send" if how == "send" else "its draft leaving Drafts")

    def watch_drafts(self) -> None:
        """Every minute: each new T-mail's draft still in Drafts is looked at again, for its subject, an index Outlook
        may have given it, and whether it's gone. Drafts of T-mails no longer waiting are forgotten. Since release 5.237
        (decision 1042) Log progress keeps every email's draft: one kept with no place (its save to Drafts failed) can't be
        looked at, and one whose T-mail has a conversation isn't, as its index finds it (a look could open it in the Outbox
        as the owner sends it, which stops the send)."""
        kept = drafts(self.conn)
        if not kept:
            return
        waits = {t.id: t for t in self.waits()}
        for t_mail, d in kept.items():
            if t_mail not in waits:
                drop_draft(self.conn, t_mail)
                continue
            if d.gone or self.app is None or not d.entry_id or conversations.key(waits[t_mail].conversation_index):
                continue
            try:
                state = self.out.draft_state(self.app, d.entry_id, d.store_id)
            except Exception as e:  # noqa: BLE001 - Outlook busy or gone: the next tick tries again
                self._drop(self.out.record_problem("looking at a new T-mail's draft", e))
                return
            if state.gone:
                self._sent(t_mail, d, state.subject or d.subject, state.index, "draft")
            elif conversations.learn_index(self.conn, t_mail, state.index):
                drop_draft(self.conn, t_mail)
            elif state.subject and state.subject != d.subject:
                _save(self.conn, t_mail, replace(d, subject=state.subject))

    # ---- the sweep ----
    def sweep(self) -> int:
        """Look through Sent Items for the waiting T-mails, among the emails sent since the oldest was opened. Returns how
        many were captured."""
        waits = self.waits()
        since = oldest(waits)
        self.last_sweep = self.now()
        self.last_found = 0
        if since is None or self.app is None:
            return 0
        try:
            copies = self.out.sent_since(self.out.sent_items(self.app), since, SWEEP_LIMIT)
        except Exception as e:  # noqa: BLE001
            self._drop(self.out.record_problem("looking through Sent Items for T-mails", e))
            return 0
        for copy in copies:
            t = match(waits, copy.index)
            if t is not None and self._capture(t, copy):
                self.last_found += 1
        kept = drafts(self.conn)
        pairs, self.unsure = match_drafts(self.waits(), kept, copies, self.now())
        for t, copy in pairs:
            if not self._left_drafts(t.id, kept[t.id]):
                continue
            # Its index becomes the T-mail's: one of its own conversation for a draft Log progress sent (release 5.237,
            # decision 1044). The capture doesn't wait on it: the index may be the one kept already.
            conversations.learn_index(self.conn, t.id, copy.index, same_conversation=bool(conversations.key(t.conversation_index)))
            if self._capture(t, copy):
                self.last_found += 1
        log.info("T-mail sweep: %d waiting, %d sent email(s) looked at, %d captured", len(waits), len(copies), self.last_found)
        return self.last_found

    def _left_drafts(self, t_mail: int, d: Draft) -> bool:
        """Whether a draft heard being sent has gone from Drafts, asked only when another email's copy would do for it
        (release 5.325, decision 1593): Outlook tells of a send before it can refuse it, or the owner stop it. Not when
        Outlook can't say: the next sweep asks again."""
        if not d.entry_id:
            return True
        try:
            still = self.out.in_drafts(self.app, d.entry_id, d.store_id)
        except Exception as e:  # noqa: BLE001 - Outlook busy or gone: never filed on a guess
            self.out.record_problem("looking for a sent T-mail's draft in Drafts", e)
            return False
        if still:
            log.info("T-mail %s: its send was heard, but it's still in Drafts: not sent", t_mail)
        return not still

    def tick(self) -> None:
        """Every minute from the app: join Outlook when a T-mail waits, and sweep every 5 minutes while one does; then
        (release 5.237) say which emails Log progress sent aren't captured 30 minutes on. The model is built only when
        ``t_mails`` has one that could be waiting."""
        if not any_waiting(self.conn, self.now()) or not self.waits():
            return
        joined = self.watch is not None
        if self.ensure():
            if joined:  # joining just now looked at the drafts already (release 5.141)
                self.watch_drafts()
            if self.last_sweep is None or self.now() - self.last_sweep >= timedelta(minutes=SWEEP_MINUTES):
                self.sweep()
        self.tell_late()

    def tell_late(self) -> int:
        """Each email Log progress sent whose copy isn't captured 30 minutes after the send (``SENT_WITHIN``, the time the
        backstop gives it) gets one notice, through ``told_late`` (release 5.237, decision 1045): why, when DocRepo
        knows. Told once per T-mail, kept as ``t_mail_told:<id>`` and dropped with its draft. Returns how many were told."""
        if self.told_late is None:
            return 0
        now = self.now()
        kept = drafts(self.conn)
        late = {t_mail: d for t_mail, d in kept.items()
                if d.how == BY_DOCREPO and (gone := _gone_at(d)) is not None and now >= gone + SENT_WITHIN}
        before = told_when(self.conn)
        if not any(t_mail not in before for t_mail in late):
            return 0
        model = Model(self.conn)
        waits = {t.id: t for t in waiting(model, now, kept)}
        kept_problems = problems(self.conn)
        count = 0
        for t_mail, d in late.items():
            t = waits.get(t_mail)
            if t is None or t_mail in before:
                continue
            words = late_notice(model, t, d, now, t_mail in self.unsure, kept_problems.get(t_mail, ""))
            set_state(self.conn, f"{TOLD_KEY}{t_mail}", _stamp(now))  # kept first, so it's never told twice
            log.info("T-mail %s: told as not captured %s after Log progress sent it", t_mail, _ago(now - (_gone_at(d) or now)))
            self.told_late(LATE_TITLE, words)
            count += 1
        return count

    # ---- the capture ----
    def _capture(self, t: TMail, copy) -> bool:
        if not still_waiting(self.conn, t.id) or self.app is None:
            return False
        try:
            email = self.out.copy_sent(self.app, copy, self.out.copy_path(self.fs, self.data_root))
        except Exception as e:  # noqa: BLE001 - OutlookError, or COM: the next sweep tries again
            self.last_problem = str(e)
            keep_problem(self.conn, t.id, _problem_words(e))  # for the notice and the report (release 5.237, decision 1045)
            log.warning("T-mail %s: its sent copy couldn't be read: %s", t.id, e)
            return False
        try:
            captured = save_sent(self.conn, self.data_root, self.fs, self.settings, t, email, self.now())
        except Exception as e:  # noqa: BLE001 - a save that fails is said, and tried again on the next sweep
            self.last_problem = f"saving T-mail {t.id}: {type(e).__name__}"
            keep_problem(self.conn, t.id, self.last_problem)
            log.exception("T-mail %s: its capture couldn't be saved", t.id)
            return False
        if captured is None:
            return False
        drop_draft(self.conn, t.id)  # captured: its draft, and its notice, are done with
        forget_problem(self.conn, t.id)
        # "Mark filed emails in Outlook" (release 5.33), or, for the email Log progress sent, its own switch, on by default
        # (release 5.237, decision 1046): the category goes on the sent copy, so nobody on the email sees it.
        marks = self.settings.outlook_categories or (t.kind == PROGRESS_KIND and self.settings.progress_category)
        if marks and captured.result.filed_emails:
            trouble = ""
            try:
                _marked, troubles = self.out.mark_filed(captured.result.filed_emails, Model(self.conn), self.settings.outlook_category_colour)
                trouble = troubles[0] if troubles else ""
            except Exception as e:  # noqa: BLE001 - the capture is saved; only the category is missing
                detail = self.out.record_problem("marking the sent T-mail with its task's category", e)
                trouble = f"Outlook didn't mark it ({detail})."
            if trouble:
                captured = replace(captured, category_problem=trouble)
                keep_problem(self.conn, t.id, CATEGORY_NOT_SET)
                log.warning("T-mail %s: captured as %s, its category not set", t.id, captured.capture)
        self.told(captured)
        return True

    def report(self) -> list[str]:
        """The troubleshooting report's lines: the waiting T-mails, the watch, and the last sweep; since release 5.237, the
        T-mails captured with a problem kept (a category not set)."""
        model, now, kept_problems = Model(self.conn), self.now(), problems(self.conn)
        lines = ages(model, now, drafts(self.conn), self.unsure, kept_problems) or ["No T-mail is waiting to be sent."]
        lines += captured_problems(model, now, kept_problems)
        lines.append("Watching Sent Items: " + ("yes" if self.watching() else "no" + (f" ({self.last_problem})" if self.last_problem else "")))
        lines.append("Watching Outlook's sends, for a new T-mail known by its draft: " + ("yes" if self.send_watch is not None else "no"))
        lines.append("Last sweep: " + (f"{self.last_sweep:%Y-%m-%d %H:%M}, {self.last_found} captured" if self.last_sweep else "none yet"))
        return lines


def _age(now: datetime, at: datetime | None) -> str:
    hours = (now - at).total_seconds() / 3600 if at else 0
    return f"{hours:.0f} hour{'s' if round(hours) != 1 else ''}" if hours < 48 else f"{hours / 24:.0f} days"


def ages(model: Model, now: datetime, kept: Mapping[int, Draft] | None = None, unsure: list[int] | None = None,
         kept_problems: Mapping[int, str] | None = None) -> list[str]:
    """The waiting T-mails for the troubleshooting report, as IDs and ages, and how each will be known: by its index, or
    (release 5.141) by its draft, still one or sent (seen by the send, or by the draft leaving Drafts). Since release
    5.237 (decision 1045) an email Log progress sent says so, with when, and the layout of the index it's known by, and
    every T-mail its kept problem. Never content: no subject, no index's value."""
    kept, kept_problems = kept or {}, kept_problems or {}
    out = []
    for t in waiting(model, now, kept):
        d = kept.get(t.id)
        index = f"its index {conversations.layout(t.conversation_index)}"
        if d is not None and d.how == BY_DOCREPO:
            known = (f"{index if conversations.clean_hex(t.conversation_index) else 'no index yet'}, sent by Log progress at "
                     f"{d.gone[11:16]}" + ("" if d.entry_id else "; its draft had no place in Outlook"))
        elif conversations.key(t.conversation_index) or d is None:
            known = index
        elif not d.gone:
            known = "known by its draft, still in Drafts"
        else:
            seen = "seen by the send" if d.how == "send" else "seen by its draft leaving Drafts"
            known = f"known by its draft, sent at {d.gone[11:16]} ({seen})"
        if t.id in (unsure or []):
            known += "; two sent emails would do, so it's left alone"
        if kept_problems.get(t.id):
            known += f"; its copy was found but couldn't be saved: {_sentence(kept_problems[t.id])}"
        out.append(f"T-mail {t.id} ({t.kind}, on {t.task}), opened {_age(now, _opened_at(t))} ago, {known}")
    return out


def captured_problems(model: Model, now: datetime, kept_problems: Mapping[int, str]) -> list[str]:
    """The T-mails opened in the last 14 days, captured, with a problem kept (release 5.237, decision 1046: a category
    that wasn't set), for the troubleshooting report. Never content."""
    since = now - timedelta(days=conversations.WAIT_DAYS)
    out = []
    for t in model.t_mails:
        at = _opened_at(t)
        if t.capture and t.id in kept_problems and at is not None and at >= since:
            out.append(f"T-mail {t.id} ({t.kind}, on {t.task}), opened {_age(now, at)} ago, captured as {t.capture}; {kept_problems[t.id]}")
    return out
