"""The email intake (release 5.265, release B of the design workspace's ``docs/mods/email-intake-plan.md``, decisions
1189 to 1198 and 1227 to 1230, with the builder's calls from 1231). No Qt.

DocRepo pulls the owner's email from Outlook into captures on its own, while DocRepo and Outlook both run, with Settings'
"Pull my email into DocRepo" on (``Settings.email_intake``, off until the owner turns it on):

- **Which folders** (1189): the default Inbox and Sent Items, and each folder Settings lists by its path under the
  default mailbox (``Settings.intake_folders``), in that order. Nothing else.
- **When** (1192, 1228, 1229): at start (the app's first minute) and every 15 minutes the folders are only marked due
  (``Intake.tick``); the work is done in **slices** on the GUI thread (``Intake.slice``), run by the app only once nothing
  has been typed or clicked in DocRepo's own windows for 10 seconds, then every 2 seconds while work is due. A slice
  starts an email only while it's under its budget (300 ms), and always finishes the one it started: an email costs
  about half a second (1227), so a slice is one email, in practice.
- **The walk** (1192, the builder's call 1234): each folder from where it last got to, by time, as ``intake_folders``
  keeps it: everything from ``oldest`` to ``newest`` is done. At a sweep a folder's newest item is looked at; newer email
  than ``newest`` is pulled from the top down (``fill_top`` and ``fill_at``), and once it meets ``newest`` the two join.
  Then the **back-log**, down to the look back (``Settings.intake_days``, 90 days): newest first, across the folders,
  the folder whose ``oldest`` is newest going first, so this week's email is in before last month's. A folder read for
  the first time starts with ``newest`` and ``oldest`` at its newest item, so its 90 days are its back-log. Each step
  asks Outlook only for the items before its time (``outlook.items_before``, ``Items.Restrict`` on a time alone), so a
  slice never walks over what's done.
- **What's read** (1190, 1193): of each item only its kind, its time, its conversation index and its place, as the
  try-out reads them; an email is then copied whole through Outlook's own copy (``outlook.save_whole``, as Add selected
  Outlook email copies one) and read from that copy, never through its body.
- **What's skipped** (1193): an item that isn't an email; one already pulled (its place in ``intake_emails``); one
  already captured (by its Message-ID, read from its copy, a discarded capture's too: the builder's call 1233); one older
  than the look back. Each is counted, and nothing kept but the count. An email Outlook won't copy, or whose copy can't
  be read, is skipped too, its reason kept as its row's ``skipped`` (1190).
- **The watches first** (1230, the builder's call 1231): an email in Sent Items that the T-mail watch or Log progress's
  capture still waits for (``holds``) is left alone, kept as a ``held`` row, and tried again at the next sweep once
  nothing waits for it, found again by its place (``outlook.item_at``): then the Message-ID test skips it if the watch
  saved it. The watches' own saves are unchanged.
- **What's sure is filed** (1195, the builder's call 1232): an email whose conversation (or, for a reply DocRepo doesn't
  know the conversation of, the email it answers) was filed on exactly one task, and that task is open (not Closed, not
  discarded), or since release 5.274 (decision 1347) closed on or after the day the email was sent, is saved straight
  onto it (``sure_task``, the rule in ``docrepo.follow``), its row naming the task as ``filed``; with "Mark filed emails in
  Outlook" on, the email gets the task's name as a category, as a filed email does. Anything else is saved unfiled, for
  the sorter. An email docs.db knows nothing of (``might_be_filed``) is saved unfiled without building the model (the
  builder's call 1241). Each email becomes an email capture as a dragged one does (1194, ``sent_watch.save_sent``'s draft), and the
  save rewrites ``Views\\Unfiled emails.md`` as every save does (1200).
- **Only the email that has a home** (release 5.331, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``,
  decisions 1624 to 1626): with ``Settings.intake_pulls`` at "known", an email is copied only when its conversation, by
  its index read before any copy, is on one task, open or closed no earlier than the day the email came (``Intake._home``: ``follow.home``, the same rule). Any
  other is left in Outlook: its row keeps its place, time and conversation's key and says why (``LEFT``). The rows left
  are looked at again only when ``follow.stamp`` changes (``_look``), and those whose conversation has a home now are found
  again by their place and pulled in the same slices (``_catch_up``); with "every" again, all of them are. Both only
  within the look back and in the folders listed now. One that has left those folders is kept as ``gone``.
- **The order, so a crash repeats at most one email**: the skips, the copy, the Message-ID test, the filing, the save,
  then its row and the folder's place in one transaction. A crash between the save and the row leaves the folder's place
  before the email, so the next slice copies it again and the Message-ID test skips it: one capture.
- **What's said** (1197): ``status`` gives Settings' line (pulled today, waiting unfiled, how far the look back has come
  and the last problem), and ``by_itself_words`` the line over it and over Unfiled (release 5.331, decision 1628: filed by
  themselves, left in Outlook, when it last looked); ``report`` the troubleshooting report's section, counts, times and
  codes only, the folders by their place in the list, never by their names. Nothing goes in a notification.

It never starts Outlook: with the switch off, or Outlook's window not open, it does nothing. Nothing in Outlook is moved,
deleted, marked read or changed, but the category above under its setting.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING

from docrepo import conversations, follow
from docrepo.config import INTAKE_PULLS, intake_paths
from docrepo.db import get_state, set_state, transaction
from docrepo.layer0 import LinkRules
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from docrepo.save import CaptureDraft, EmailItem, SaveError, email_rows, save_capture

if TYPE_CHECKING:
    from docrepo.config import Settings
    from docrepo.outlook import FolderEmail

log = logging.getLogger(__name__)

#: The two folders every intake pulls from, by the names its records give them (decision 1189).
INBOX, SENT = "Inbox", "Sent Items"
#: How often the folders are marked due (decision 1192).
SWEEP_MINUTES = 15
#: A slice's budget: it starts no email after it (decisions 1192 and 1228).
BUDGET_MS = 300
#: How long nothing must have been typed or clicked in DocRepo's windows before a slice runs, and how often slices run
#: while work is due (decision 1229). The app's timers use them.
IDLE_SECONDS = 10
EVERY_SECONDS = 2
#: A row's ``skipped``, when no capture was made (decision 1196, with the builder's calls 1231 and 1237).
HELD = "held"
GONE = "gone"
NOT_READ = "not read"
NOT_SAVED = "not saved"
CAPTURED = "captured"
REFUSED = "refused"
#: Why an email was left in Outlook, with only conversations already on a task pulled (release 5.331, decision 1625).
LEFT = (follow.NOT_KNOWN, follow.MORE_THAN_ONE, follow.CLOSED_BEFORE)
#: Every email, or only conversations already on a task (``Settings.intake_pulls``, decision 1624).
KNOWN_ONLY = "known"
#: When a sweep last read every folder and took its newest email (release 5.331, decision 1628).
LOOKED_KEY = "intake_looked"
#: The days "filed by themselves" counts and lists, today with them.
BY_ITSELF_DAYS = 7
#: How many times an email that couldn't be saved is tried, a sweep apart, before it's skipped as not saved (call 1237).
SAVE_TRIES = 3
#: The last problem, as a time, a fixed phrase and a code (as the replies' watch keeps its own, decision 1145).
PROBLEM_KEY = "intake_problem"
#: A T-mail known only by its draft (release 5.141): its copy is sent from 5 minutes before it was opened to 30 minutes
#: after its send was seen (``sent_watch.match_drafts``), with 5 more for the two clocks (call 1231).
HOLD_BEFORE = timedelta(minutes=5)
HOLD_AFTER = timedelta(minutes=35)

#: Why it isn't pulling, in the report's words.
OFF = "the switch is off"
CLOSED = "Outlook isn't open"


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def _time(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


# ---- the folders ----
@dataclass(frozen=True)
class Folder:
    """A folder the intake pulls from: its path (``INBOX``, ``SENT``, or a path from Settings, as ``intake_folders`` keys
    it), the time its items are sorted by, and its label in the report ("folder 1": never its name)."""

    path: str
    time_field: str
    label: str


def folders_of(settings: Settings) -> list[Folder]:
    """The folders pulled, in order (decision 1189): the default Inbox, Sent Items (by the time sent), then each path in
    Settings, one naming the Inbox or Sent Items left out."""
    out = [Folder(INBOX, "ReceivedTime", INBOX), Folder(SENT, "SentOn", SENT)]
    for n, path in enumerate(intake_paths(settings.intake_folders), 1):
        if path.casefold() not in {f.path.casefold() for f in out}:
            out.append(Folder(path, "ReceivedTime", f"folder {n}"))
    return out


@dataclass
class FolderState:
    """A folder's row in ``intake_folders``: everything from ``oldest`` to ``newest`` is done; newer email is pulled from
    ``fill_top`` down, ``fill_at`` how far it has come."""

    path: str
    newest: datetime | None = None
    oldest: datetime | None = None
    fill_top: datetime | None = None
    fill_at: datetime | None = None
    error: str | None = None


def load_state(conn: sqlite3.Connection, path: str) -> FolderState:
    row = conn.execute("SELECT * FROM intake_folders WHERE path = ?", (path,)).fetchone()
    if row is None:
        return FolderState(path)
    return FolderState(path, _time(row["newest"]), _time(row["oldest"]), _time(row["fill_top"]), _time(row["fill_at"]), row["error"])


def _save_state(conn: sqlite3.Connection, st: FolderState) -> None:
    """Write a folder's row, in the caller's transaction or its own."""
    def text(at: datetime | None) -> str | None:
        return _stamp(at) if at is not None else None

    conn.execute("INSERT INTO intake_folders (path, newest, oldest, fill_top, fill_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(path) DO UPDATE SET newest = excluded.newest, oldest = excluded.oldest, fill_top = excluded.fill_top, "
                 "fill_at = excluded.fill_at", (st.path, text(st.newest), text(st.oldest), text(st.fill_top), text(st.fill_at)))


def save_state(conn: sqlite3.Connection, st: FolderState) -> None:
    with transaction(conn):
        _save_state(conn, st)


def _folder_error(conn: sqlite3.Connection, path: str, words: str | None, at: datetime) -> None:
    with transaction(conn):
        conn.execute("INSERT INTO intake_folders (path, error, error_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(path) DO UPDATE SET error = excluded.error, error_at = excluded.error_at",
                     (path, words, _stamp(at) if words else None))


# ---- the records ----
def pulled_before(conn: sqlite3.Connection, entry_id: str, store_id: str) -> bool:
    """Whether an email is in the intake's record already, by its place (decision 1193)."""
    return conn.execute("SELECT 1 FROM intake_emails WHERE entry_id = ? AND store_id = ?", (entry_id, store_id)).fetchone() is not None


def settled(conn: sqlite3.Connection, entry_id: str, store_id: str, folder: str) -> bool:
    """Whether a walk of ``folder`` passes an email by: it's in the record, and not as one found again here. One left in
    Outlook from another folder (its folder renamed, or it moved, and this one listed since), or kept as gone, is new to
    this walk (release 5.331)."""
    row = conn.execute("SELECT skipped, folder = ? COLLATE NOCASE AS here FROM intake_emails WHERE entry_id = ? AND store_id = ?",
                       (folder, entry_id, store_id)).fetchone()
    return row is not None and not (row["skipped"] == GONE or (row["skipped"] in LEFT and not row["here"]))


def captured(conn: sqlite3.Connection, message_id: str) -> bool:
    """Whether an email with this Message-ID is in a capture already (decision 1193, ``captures.captured_before``'s first
    test), a discarded capture's too (call 1233), so an email put aside never comes back from another folder."""
    if not message_id.strip():
        return False
    return conn.execute("SELECT 1 FROM capture_emails WHERE message_id = ? LIMIT 1", (message_id,)).fetchone() is not None


def _record(conn: sqlite3.Connection, fe: FolderEmail, folder: str, at: datetime, capture: str | None = None, filed: str | None = None,
            skipped: str | None = None, conversation: str | None = None) -> None:
    """Write an email's row, in the caller's transaction: one held, left or gone is written again when it's pulled, with
    the folder it's in now."""
    conn.execute("INSERT INTO intake_emails (entry_id, store_id, folder, received, conversation, capture, filed, skipped, at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(entry_id, store_id) DO UPDATE SET folder = excluded.folder, "
                 "conversation = coalesce(excluded.conversation, conversation), capture = excluded.capture, "
                 "filed = excluded.filed, skipped = excluded.skipped, at = excluded.at",
                 (fe.entry_id, fe.store_id, folder, _stamp(fe.when) if fe.when else None, conversation, capture, filed, skipped, _stamp(at)))


# ---- what's sure (decision 1195, call 1232) ----
def might_be_filed(conn: sqlite3.Connection, email: follow.AnEmail) -> bool:
    """Whether a filed capture or a T-mail holds the email's conversation, or a filed capture the email it answers, from
    docs.db alone: when not, the email is saved unfiled without building the model ``sure_task`` reads, which a slice
    can't afford on a large data root (the builder's call 1241). Generous: a Message-ID found inside another's header
    counts."""
    filed = "SELECT 1 FROM capture_emails e JOIN captures c ON c.id = e.capture WHERE c.discarded IS NULL AND (c.task IS NOT NULL OR c.filed_to IS NOT NULL)"
    k = conversations.key(email.conversation_index)
    if k and conn.execute(f"{filed} AND e.conversation = ? UNION ALL SELECT 1 FROM t_mails WHERE conversation = ? LIMIT 1",  # noqa: S608 - DocRepo's own words
                          (k, k)).fetchone():
        return True
    ids = list(dict.fromkeys([*conversations.message_ids(email.in_reply_to), *conversations.message_ids(email.refs)]))
    if not ids:
        return False
    marks = ", ".join("?" * len(ids))
    if conn.execute(f"{filed} AND e.message_id IN ({marks}) LIMIT 1", ids).fetchone():  # noqa: S608 - only marks
        return True
    bare = [mid.strip("<>") for mid in ids if mid.strip("<>")]
    either = " OR ".join("instr(e.message_id, ?) > 0" for _ in bare)
    return bool(bare) and conn.execute(f"{filed} AND ({either}) LIMIT 1", bare).fetchone() is not None  # noqa: S608


def sure_task(model: Model, email: EmailItem) -> str | None:
    """The task an email is filed on as it's pulled, or None for unfiled (decision 1195, with the builder's call 1232,
    amended by release 5.274's decision 1347): ``conversations.email_filing`` finds its task, and every filing of the
    conversation it found it by (or of the email it answers, for a reply) is on that one task, which isn't discarded and
    is open, or closed on or after the day the email was sent (``Task.closed``). A conversation on two tasks, on a
    discarded one, or on one closed before the email was sent, is left for the sorter. The rule is ``follow.known`` and
    ``follow.by_date``, which an unfiled email capture follows its conversation by too."""
    return follow.sure_task(model, email)


# ---- the watches first (decision 1230, call 1231) ----
@dataclass(frozen=True)
class Holds:
    """What the T-mail watch and Log progress's capture still wait for in Sent Items: each conversation a waiting T-mail
    is on, by its key, with the earliest time its copy could have been sent; and each waiting T-mail known only by its
    draft, as the times its copy could be sent in (the end None while it's still a draft)."""

    keyed: dict[str, datetime] = field(default_factory=dict)
    windows: tuple[tuple[datetime, datetime | None], ...] = ()

    def __bool__(self) -> bool:
        return bool(self.keyed or self.windows)

    def holds(self, key: str, when: datetime | None, now: datetime) -> bool:
        """Whether a Sent Items email of this conversation, sent then, is left for the watch."""
        if key and key in self.keyed and (when is None or when >= self.keyed[key]):
            return True
        for start, end in self.windows:
            if when is None:
                return True
            if end is None and when >= max(start, now - HOLD_AFTER):  # still a draft: only what was sent lately could be it
                return True
            if end is not None and start <= when <= end:
                return True
        return False


def holds(conn: sqlite3.Connection, now: datetime) -> Holds:
    """What the watches still wait for (call 1231), from ``t_mails`` and the drafts kept, as ``sent_watch.waiting``
    reads them: a T-mail not captured, opened in the last 14 days, on a task that's not discarded."""
    from docrepo import sent_watch

    since = now - timedelta(days=conversations.WAIT_DAYS)
    rows = conn.execute("SELECT t.id, t.conversation, t.conversation_index, t.opened FROM t_mails t JOIN tasks k ON k.id = t.task "
                        "WHERE t.capture IS NULL AND t.opened >= ? AND k.discarded IS NULL", (_stamp(since),)).fetchall()
    if not rows:
        return Holds()
    kept = sent_watch.drafts(conn)
    keyed: dict[str, datetime] = {}
    windows: list[tuple[datetime, datetime | None]] = []
    for r in rows:
        opened = _time(r["opened"])
        if opened is None:
            continue
        start = opened - HOLD_BEFORE
        k = conversations.key(r["conversation_index"]) or (r["conversation"] or "")
        if k:
            keyed[k] = min(keyed.get(k, start), start)
        elif r["id"] in kept:
            gone = _time(kept[r["id"]].gone)
            windows.append((start, gone + HOLD_AFTER if gone else None))
    return Holds(keyed, tuple(windows))


# ---- the intake ----
class _Stop(Exception):
    """Something that stops the slice and waits for the next sweep: the scratch file, a save that failed."""

    def __init__(self, phrase: str, code: str) -> None:
        super().__init__(phrase)
        self.phrase, self.code = phrase, code


class _Refused(Exception):
    """Outlook wouldn't give back an email left there: its code, as ``intake_try.code_of`` has it."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class _Work:
    """A slice's budget: it starts nothing after it."""

    start: float
    budget_ms: int
    clock: Callable[[], float]

    def left(self) -> bool:
        return (self.clock() - self.start) * 1000 < self.budget_ms


class Intake:
    """The intake, for the app (decisions 1192 and 1229). ``now`` gives the time, ``model`` the app's model (built only
    when an email is to be saved), ``out`` the Outlook module (a fake's helpers in the tests), ``clock`` a monotonic clock
    in seconds for the budget. ``saved`` gathers the captures made, for the app to draw."""

    def __init__(self, conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, now: Callable[[], datetime],
                 model: Callable[[], Model], out=None, clock: Callable[[], float] = time.monotonic) -> None:
        if out is None:
            from docrepo import outlook as out
        self.conn, self.data_root, self.fs, self.settings, self.now, self.model, self.out, self.clock = (
            conn, data_root, fs, settings, now, model, out, clock)
        self.app: object | None = None
        self.due = False
        self.last_sweep: datetime | None = None
        self.checked: set[str] = set()  # the folders whose newest item was looked at this sweep
        self.skipped: set[str] = set()  # the folders left this sweep: not found, or Outlook refused them
        self.retried = False  # the held emails tried this sweep
        # The emails left in Outlook (release 5.331, decision 1626).
        self.look = False  # to be looked at again: which of them are to be pulled now
        self.caught: tuple | None = None  # the filings and settings as they were last looked at (``_token``)
        self.queue: list[tuple[str, str, str]] = []  # those to pull, by their place, with their folder, newest first
        self.tried: set[str] = set()  # those that failed this sweep, by EntryID
        self.stopped = False  # something went wrong: the queue and the next look wait for the next sweep
        self.looked = False  # every folder's newest email taken this sweep, and the time kept
        self.why = ""
        self.counts: Counter[str] = Counter()  # since DocRepo started: what was looked at and what came of it
        self.times: list[float] = []  # each slice's milliseconds, the last 500
        self.failures: Counter[str] = Counter()  # saves that failed, by EntryID (call 1237)
        self.saved: list[str] = []

    # ---- joining and letting go ----
    def _let_go(self, why: str) -> None:
        if self.app is not None:
            log.info("Email intake: Outlook let go (%s)", why)
        self.app, self.why = None, why
        self.last_sweep = None  # the first minute it's on and open again sweeps

    def _join(self) -> object | None:
        if self.app is None:
            try:
                self.app, _how = self.out.connect(quiet=True)
            except Exception as e:  # noqa: BLE001 - Outlook, pywin32 or COM: the next slice tries again
                self._problem("joining Outlook", e)
                self.app = None
                self.why = "Outlook refused it"
                return None
            self.why = ""
        return self.app

    def _problem(self, phrase: str, error: BaseException | str) -> None:
        """Keep the last problem for Settings and the report, as a time, a fixed phrase and a code: never Outlook's words,
        which can name the email."""
        from docrepo.intake_try import code_of

        code = error if isinstance(error, str) else code_of(error)
        set_state(self.conn, PROBLEM_KEY, f"{self.now():%Y-%m-%d %H:%M} · {phrase}: {code}")
        log.warning("Email intake: %s failed: %s", phrase, code)

    # ---- when ----
    def mark_due(self, now: datetime) -> None:
        """A sweep (decision 1229): the folders marked due; slices do the work."""
        self.last_sweep, self.due, self.retried, self.stopped = now, True, False, False
        self.checked, self.skipped, self.tried, self.looked = set(), set(), set(), False
        self.look = self.look or self._token() != self.caught

    def known_only(self) -> bool:
        return self.settings.intake_pulls == KNOWN_ONLY

    def _token(self) -> tuple:
        """What decides which emails left in Outlook are pulled now, from docs.db alone: the choice, the look back and the
        folders, and with only known conversations the filings (``follow.stamp``). Unchanged, none is looked at again."""
        s = self.settings
        return (s.intake_pulls, s.intake_days, tuple(s.intake_folders), follow.stamp(self.conn) if self.known_only() else None)

    def tick(self) -> bool:
        """Every minute from the app: with the switch off or Outlook's window closed, Outlook let go and nothing due; else at
        the first minute and every 15 minutes, the folders marked due. Returns whether work is due."""
        if not self.settings.email_intake:
            self._let_go(OFF)
            self.due = False
            return False
        if not self.out.outlook_window_open():
            self._let_go(CLOSED)
            self.due = False
            return False
        now = self.now()
        if self.last_sweep is None or now - self.last_sweep >= timedelta(minutes=SWEEP_MINUTES):
            self.mark_due(now)
        elif self.known_only() and not self.stopped and self._token() != self.caught:  # a conversation may have a home now
            self.look = self.due = True
        return self.due

    def floor(self) -> datetime:
        """How far back it looks (decision 1192): Settings' days before now."""
        return self.now() - timedelta(days=max(1, self.settings.intake_days))

    # ---- a slice ----
    def when_idle(self, idle_seconds: float, budget_ms: int = BUDGET_MS) -> int:
        """The app's 2-second timer (decision 1229): a slice only once nothing has been typed or clicked in DocRepo for
        ``IDLE_SECONDS`` (``idle_seconds`` is how long it's been), so typing never meets one; else nothing."""
        if idle_seconds < IDLE_SECONDS:
            return 0
        return self.slice(budget_ms)

    def slice(self, budget_ms: int = BUDGET_MS) -> int:
        """One slice (decision 1228): emails pulled while under ``budget_ms``, the one started always finished. Nothing
        with the switch off, nothing due or Outlook's window closed; it never starts Outlook. Returns how many captures
        it made."""
        if not self.due or not self.settings.email_intake:
            return 0
        if not self.out.outlook_window_open():
            self._let_go(CLOSED)
            self.due = False
            return 0
        start = self.clock()
        made = 0
        try:
            app = self._join()
            if app is not None:
                made = self._run(app, _Work(start, budget_ms, self.clock))
        except _Stop as stop:  # wait for the next sweep: the email is tried again then
            self._problem(stop.phrase, stop.code)
            self.due, self.stopped = False, True
        except Exception as e:  # noqa: BLE001 - a slice must never stop the app: the next sweep tries again
            log.exception("Email intake: a slice failed")
            self._problem("a slice", e)
            self.due, self.stopped = False, True
        finally:
            self.times.append((self.clock() - start) * 1000)
            del self.times[:-500]
            self.counts["slices"] += 1
        return made

    def _run(self, app: object, work: _Work) -> int:
        folders = folders_of(self.settings)
        floor = self.floor()
        made = 0
        for f in folders:  # each folder's newest item, once a sweep
            if f.path in self.checked or f.path in self.skipped:
                continue
            if not work.left():
                return made
            self._check_top(app, f)
            self.checked.add(f.path)
            if self.app is None:  # Outlook refused: joined again next slice
                return made
        if not self.retried:  # the held emails, once a sweep (call 1231)
            n, done = self._retry_held(app, work)
            made += n
            if not done:
                return made
            self.retried = True
        for f in folders:  # the newest emails, each folder from its top down
            if f.path in self.skipped:
                continue
            st = load_state(self.conn, f.path)
            if st.fill_top is not None:
                n, done = self._fill(app, f, st, True, floor, work)
                made += n
                if not done or self.app is None:
                    return made
        if not self.looked and not self.skipped:  # once a sweep, and only when every folder was read
            set_state(self.conn, LOOKED_KEY, _stamp(self.now()))
            self.looked = True
        if not self.stopped:  # the emails left in Outlook that have a home now (release 5.331, decision 1626)
            if self.look:
                if not work.left():
                    return made
                self._look()
            n, done = self._catch_up(app, folders, work)
            made += n
            if not done:
                return made
        while True:  # the back-log, newest first across the folders
            waiting = [(st.oldest, f, st) for f in folders if f.path not in self.skipped
                       and (st := load_state(self.conn, f.path)).oldest is not None and st.fill_top is None and st.oldest > floor]
            if not waiting:
                break
            if not work.left():
                return made
            _, f, st = max(waiting, key=lambda x: x[0])
            n, done = self._fill(app, f, st, False, floor, work)
            made += n
            if not done or self.app is None:
                return made
        self.due = False  # all done until the next sweep
        return made

    def _folder(self, app: object, f: Folder) -> object | None:
        """The folder in Outlook; None, with its error kept and the folder left this sweep, when it isn't there."""
        try:
            found = self._find(app, f)
        except Exception as e:  # noqa: BLE001 - COM raises its own errors
            self._leave(f, "finding the folder", e)
            return None
        if found is None:
            self._leave(f, "finding the folder", "not found")
            return None
        return found

    def _find(self, app: object, f: Folder) -> object | None:
        return (self.out.inbox(app) if f.path == INBOX else self.out.sent_items(app) if f.path == SENT
                else self.out.folder_at(app, f.path))

    def _leave(self, f: Folder, phrase: str, error: BaseException | str) -> None:
        """A folder left until the next sweep, its error kept; when Outlook refused, Outlook is let go too and joined again
        at the next slice."""
        from docrepo.intake_try import code_of

        code = error if isinstance(error, str) else code_of(error)
        self.skipped.add(f.path)
        _folder_error(self.conn, f.path, f"{phrase}: {code}", self.now())
        self._problem(f"{f.label}: {phrase}", code)
        if not isinstance(error, str):
            self.app = None

    def _check_top(self, app: object, f: Folder) -> None:
        """A sweep's look at a folder's newest item: a folder read for the first time starts there (its back-log below
        it); newer email than its newest done is pulled from the top down (call 1234)."""
        folder = self._folder(app, f)
        if folder is None:
            return
        refused: dict[str, str] = {}
        try:
            items = self.out.items_before(folder, f.time_field, None)
            item = items.GetFirst()
            top = self.out.read_folder_item(item, f.time_field, refused)[1] if item is not None else None
        except Exception as e:  # noqa: BLE001 - COM raises its own errors
            self._leave(f, "reading its newest item", e)
            return
        st = load_state(self.conn, f.path)
        if st.error:
            _folder_error(self.conn, f.path, None, self.now())
        if st.newest is None:
            st.newest = st.oldest = top or self.now()
        elif top is not None and top > st.newest and st.fill_top is None:
            st.fill_top = st.fill_at = top
        else:
            return
        save_state(self.conn, st)

    def _fill(self, app: object, f: Folder, st: FolderState, newest: bool, floor: datetime, work: _Work) -> tuple[int, bool]:
        """Pull a folder's emails from where it got to, down: the newest emails (``newest``) to its newest done, or the
        back-log to the look back. Returns how many captures it made, and whether it got there (False when the budget
        ran out first)."""
        folder = self._folder(app, f)
        if folder is None:
            return 0, True
        cursor = st.fill_at if newest else st.oldest
        stop = max(st.newest, floor) if newest and st.newest is not None else floor
        refused: dict[str, str] = {}
        made, last = 0, cursor
        try:
            items = self.out.items_before(folder, f.time_field, cursor)
            item = items.GetFirst()
            while item is not None:
                if not work.left():  # the next slice starts at this item's time: the back-log's order across folders
                    at = self.out.item_time(item, f.time_field, refused)
                    if at is None or at >= stop:
                        self._move(st, newest, at or last)
                        return made, False
                    break  # nothing left above the stop: this fill is done
                kind, when, fe = self.out.read_folder_item(item, f.time_field, refused, stop)
                self.counts["looked at"] += 1
                if when is not None and when < stop:
                    break
                if fe is None:
                    self.counts["not an email"] += 1
                elif not settled(self.conn, fe.entry_id, fe.store_id, f.path):
                    made += self._email(app, f, fe, st, newest)
                if when is not None:
                    last = when
                item = items.GetNext()
        except _Stop:
            self._move(st, newest, last)
            raise
        except Exception as e:  # noqa: BLE001 - COM raises its own errors: the folder waits for the next sweep
            self._move(st, newest, last)
            self._leave(f, "reading its emails", e)
            return made, True
        if newest:  # met what was done: the two join
            st.newest, st.fill_top, st.fill_at = st.fill_top, None, None
        else:
            st.oldest = min(st.oldest or floor, floor)
        save_state(self.conn, st)
        return made, True

    def _move(self, st: FolderState, newest: bool, at: datetime | None) -> None:
        """Keep how far a fill has come."""
        if at is None:
            return
        if newest:
            st.fill_at = at
        else:
            st.oldest = at
        save_state(self.conn, st)

    def _email(self, app: object, f: Folder, fe: FolderEmail, st: FolderState, newest: bool) -> int:
        """One email of a fill: left for a watch (call 1231), left in Outlook when only known conversations are pulled and
        its own has no home (decision 1625), or pulled."""
        now = self.now()
        if f.path == SENT:
            key = conversations.key(fe.index)
            if holds(self.conn, now).holds(key, fe.when, now):
                with transaction(self.conn):
                    _record(self.conn, fe, f.path, now, skipped=HELD, conversation=key)
                    self._place(st, newest, fe.when)
                self.counts["held for a watch"] += 1
                return 0
        return self._pull_known(app, f.path, fe, conversations.key(fe.index), (st, newest))

    def _home(self, key: str, when: datetime | None) -> tuple[str | None, str]:
        """The one task a conversation's email goes on by ``follow``'s rule, before any copy of it is made, or None and why
        not (decision 1625). The time is when it was received (or sent, in Sent Items). The model is built only when
        docs.db holds the conversation (call 1241)."""
        email = follow.ByConversation(key, when.strftime("%Y-%m-%d %H:%M") if when is not None else "")
        if not key or not might_be_filed(self.conn, email):
            return None, follow.NOT_KNOWN
        return follow.home(self.model(), email)

    def _pull_known(self, app: object, folder: str, fe: FolderEmail, key: str, place: tuple[FolderState, bool] | None) -> int:
        """Pull an email, unless only known conversations are pulled and its own has no home: then it's left in Outlook,
        never copied, its row and the folder's place kept in one transaction."""
        if not self.known_only():
            return self._pull(app, folder, fe, place)
        home, why = self._home(key, fe.when)
        if home is not None:
            return self._pull(app, folder, fe, place, home)
        with transaction(self.conn):
            _record(self.conn, fe, folder, self.now(), skipped=why, conversation=key)
            if place:
                self._place(*place, fe.when)
        self.counts["left in Outlook"] += 1
        return 0

    def _place(self, st: FolderState, newest: bool, when: datetime | None) -> None:
        """A fill's place moved to an email, in the caller's transaction."""
        if when is None:
            return
        if newest:
            st.fill_at = when
        else:
            st.oldest = when
        _save_state(self.conn, st)

    def _pull(self, app: object, folder: str, fe: FolderEmail, place: tuple[FolderState, bool] | None, home: str | None = None) -> int:
        """Copy one email, test it, file it when it's sure, save it and record it (decisions 1190, 1193 to 1196). ``home``
        is the task its conversation was found on before the copy (release 5.331), so it's never saved unfiled. Returns 1
        for a capture made."""
        from docrepo import msg
        from docrepo.intake_try import code_of

        scratch = self.out.copy_path(self.fs, self.data_root)
        if scratch is None:
            raise _Stop("copying an email", "the scratch file couldn't be written")
        now = self.now()
        try:
            self.out.save_whole(app, fe.item, scratch)
        except Exception as e:  # noqa: BLE001 - Outlook won't copy it (decision 1190): skipped, its reason kept
            code = code_of(e)
            with transaction(self.conn):
                _record(self.conn, fe, folder, now, skipped=f"{REFUSED}: {code}")
                if place:
                    self._place(*place, fe.when)
            self.counts["refused"] += 1
            self._problem("copying an email", code)
            return 0
        try:
            email = msg.read(scratch.read_bytes())
        except OSError as e:
            raise _Stop("reading an email's copy", code_of(e)) from e
        except Exception as e:  # noqa: BLE001 - msg.MsgError, or a copy that isn't what it should be
            with transaction(self.conn):
                _record(self.conn, fe, folder, now, skipped=NOT_READ)
                if place:
                    self._place(*place, fe.when)
            self.counts["not read"] += 1
            self._problem("reading an email's copy", code_of(e))
            return 0
        email.entry_id, email.store_id = fe.entry_id, fe.store_id
        if captured(self.conn, email.message_id):
            self.counts["captured already"] += 1
            with transaction(self.conn):
                if place:
                    self._place(*place, fe.when)
                if not place or pulled_before(self.conn, fe.entry_id, fe.store_id):  # one held or left, saved since: its row ends there
                    _record(self.conn, fe, folder, now, skipped=CAPTURED)
            return 0
        # The model is built only when docs.db holds the conversation (call 1241), and once: marking the email below reads
        # only the task's name, which the save doesn't change, so a filed email costs one build, not two.
        model = self.model() if home or might_be_filed(self.conn, email) else None
        task = home or (sure_task(model, email) if model is not None else None)
        draft = CaptureDraft(task=task, types={"note"}, files=email_rows(email, LinkRules.of(self.settings)))
        try:
            result = save_capture(self.conn, self.data_root, self.fs, self.settings, draft, now, model=model)
        except (SaveError, OSError, sqlite3.Error) as e:
            self.failures[fe.entry_id] += 1
            if self.failures[fe.entry_id] < SAVE_TRIES:
                raise _Stop("saving an email as a capture", type(e).__name__) from e
            with transaction(self.conn):  # tried three sweeps running: skipped, its reason kept (call 1237)
                _record(self.conn, fe, folder, now, skipped=NOT_SAVED)
                if place:
                    self._place(*place, fe.when)
            self._problem("saving an email as a capture", type(e).__name__)
            return 0
        if result.capture_id is None:
            raise _Stop("saving an email as a capture", "no capture made")
        with transaction(self.conn):
            _record(self.conn, fe, folder, now, capture=result.capture_id, filed=task)
            if place:
                self._place(*place, fe.when)
        self.counts["pulled"] += 1
        self.saved.append(result.capture_id)
        if task:
            self.counts["filed by its conversation"] += 1
            if self.settings.outlook_categories and result.filed_emails:  # as a filed email is marked (decision 1195)
                try:
                    _marked, troubles = self.out.mark_filed(result.filed_emails, model or self.model(), self.settings.outlook_category_colour)
                except Exception as e:  # noqa: BLE001 - the email simply stays unmarked
                    self._problem("marking a filed email", e)
                else:
                    if troubles:
                        self._problem("marking a filed email", "Outlook refused it")
        log.info("Email intake: %s saved from %s%s", result.capture_id, folder if folder in (INBOX, SENT) else "a listed folder",
                 f", filed on {task} by its conversation" if task else ", unfiled")
        return 1

    def _retry_held(self, app: object, work: _Work) -> tuple[int, bool]:
        """The held emails tried again (call 1231): each the watches no longer wait for is found by its place and pulled,
        or kept as gone when it isn't there. Returns how many captures it made, and whether it got through them."""
        rows = self.conn.execute("SELECT * FROM intake_emails WHERE skipped = ? ORDER BY received DESC", (HELD,)).fetchall()
        if not rows:
            return 0, True
        from docrepo.outlook import FolderEmail

        now = self.now()
        waiting = holds(self.conn, now)
        made = 0
        for r in rows:
            when = _time(r["received"])
            if waiting.holds(r["conversation"] or "", when, now):
                continue
            if not work.left():
                return made, False
            fe = FolderEmail("", when, r["entry_id"], r["store_id"])
            try:
                item = self.out.item_at(app, r["entry_id"], r["store_id"])
            except Exception as e:  # noqa: BLE001 - moved or deleted, or Outlook refused
                if self.out.not_found(e):
                    with transaction(self.conn):
                        _record(self.conn, fe, r["folder"], now, skipped=GONE)
                    self.counts["gone"] += 1
                    continue
                self._problem("finding a held email", e)
                return made, True
            made += self._pull_known(app, r["folder"], FolderEmail("", when, r["entry_id"], r["store_id"], item), r["conversation"] or "", None)
        return made, True

    # ---- the emails left in Outlook (release 5.331, decision 1626) ----
    def _look(self) -> None:
        """Work out which emails left in Outlook are to be pulled now, from docs.db alone: with every email pulled, all of
        them; with only known conversations, those whose conversation has a home now. Only those within the look back, in
        the folders listed (``_left``). The reason of one still left follows the filings."""
        token = self._token()
        where, given = _left(self.settings, self.now())
        if self.known_only():  # one nothing was filed on is passed over here, so nothing's read of the thousands
            where += (" AND (skipped != ? OR conversation IN (SELECT e.conversation FROM capture_emails e JOIN captures c ON c.id = e.capture "
                      "WHERE c.discarded IS NULL AND (c.task IS NOT NULL OR c.filed_to IS NOT NULL) AND e.conversation IS NOT NULL "
                      "UNION ALL SELECT conversation FROM t_mails WHERE conversation IS NOT NULL))")
            given = (*given, follow.NOT_KNOWN)
        rows = self.conn.execute(f"SELECT entry_id, store_id, folder, received, conversation, skipped FROM intake_emails WHERE {where} "  # noqa: S608
                                 "ORDER BY received DESC", given).fetchall()
        homes: dict[tuple[str, str], tuple[str | None, str]] = {}  # a conversation's by day, asked once: the rule reads no more of a time
        queue, changed = [], []
        for r in rows:
            if self.known_only():
                case = (r["conversation"] or "", (r["received"] or "")[:10])
                if case not in homes:
                    homes[case] = self._home(case[0], _time(r["received"]))
                home, why = homes[case]
                if home is None:
                    if why != r["skipped"]:
                        changed.append((why, r["entry_id"], r["store_id"]))
                    continue
            queue.append((r["entry_id"], r["store_id"], r["folder"]))
        if changed:
            with transaction(self.conn):
                self.conn.executemany("UPDATE intake_emails SET skipped = ? WHERE entry_id = ? AND store_id = ?", changed)
        self.queue, self.caught, self.look = queue, token, False

    def _catch_up(self, app: object, folders: list[Folder], work: _Work) -> tuple[int, bool]:
        """Pull the emails ``_look`` found, each found again by its place in Outlook. One that has left the folders pulled is
        kept as gone; one that fails is tried again at the next sweep, ``SAVE_TRIES`` times. Those of a folder that couldn't
        be read this sweep wait, so Outlook being down counts against none. Returns how many captures it made, and
        whether it got through them."""
        away = {path.casefold() for path in self.skipped}
        paths: set[str] | None = None  # where the folders pulled are in Outlook, once a slice
        made = at = 0
        while at < len(self.queue):
            entry, store, folder = self.queue[at]
            if entry in self.tried or folder.casefold() in away:
                at += 1
                continue
            if not work.left():
                return made, False
            if paths is None:
                paths = self._paths(app, folders)
            try:
                made += self._catch_one(app, entry, store, paths)
            except (_Stop, sqlite3.Error):
                raise
            except _Refused as e:  # Outlook, not the email, may be at fault: the rest at the next sweep
                self._failed(entry, store, "finding an email left in Outlook", e.code, f"{REFUSED}: {e.code}")
                self.stopped = True
                return made, True
            except Exception as e:  # noqa: BLE001 - this email's own fault: the others go on
                log.exception("Email intake: an email left in Outlook couldn't be pulled")
                self._failed(entry, store, "pulling an email left in Outlook", type(e).__name__, NOT_SAVED)
                at += entry in self.tried
                continue
            self.queue.pop(at)
        return made, True

    def _failed(self, entry: str, store: str, phrase: str, code: str, reason: str) -> None:
        """Count a failure of the email at that place in the queue: left for the next sweep, or after ``SAVE_TRIES`` given
        up, its reason kept."""
        self._problem(phrase, code)
        self.failures[entry] += 1
        self.tried.add(entry)
        if self.failures[entry] >= SAVE_TRIES:
            with transaction(self.conn):
                self.conn.execute("UPDATE intake_emails SET skipped = ?, at = ? WHERE entry_id = ? AND store_id = ?",
                                  (reason, _stamp(self.now()), entry, store))
            self.queue = [q for q in self.queue if q[:2] != (entry, store)]
            self.tried.discard(entry)

    def _catch_one(self, app: object, entry: str, store: str, paths: set[str]) -> int:
        """One email left in Outlook: found again and pulled, or its row brought up to date. Returns 1 for a capture made."""
        from docrepo.intake_try import code_of
        from docrepo.outlook import FolderEmail

        r = self.conn.execute("SELECT * FROM intake_emails WHERE entry_id = ? AND store_id = ?", (entry, store)).fetchone()
        if r is None or r["skipped"] not in LEFT:
            return 0
        fe, now, key = FolderEmail("", _time(r["received"]), entry, store), self.now(), r["conversation"] or ""
        if r["folder"] == SENT and holds(self.conn, now).holds(key, fe.when, now):  # a watch's now: it goes first (call 1231)
            with transaction(self.conn):
                _record(self.conn, fe, SENT, now, skipped=HELD)
            self.counts["held for a watch"] += 1
            return 0
        try:
            item = self.out.item_at(app, entry, store) if entry else None  # none kept: it can't be found again
        except Exception as e:  # noqa: BLE001 - moved or deleted, or Outlook refused
            if not self.out.not_found(e):
                raise _Refused(code_of(e)) from e
            item = None
        if item is not None and paths:
            path = self.out.item_folder_path(item)
            if path is not None and path not in paths:  # moved to a folder DocRepo doesn't read
                item = None
        if item is None:
            with transaction(self.conn):
                _record(self.conn, fe, r["folder"], now, skipped=GONE)
            self.counts["gone"] += 1
            return 0
        got = self._pull_known(app, r["folder"], FolderEmail("", fe.when, entry, store, item), key, None)
        self.counts["caught up"] += got
        return got

    def _paths(self, app: object, folders: list[Folder]) -> set[str]:
        """Where the folders pulled are in Outlook; none when it won't say for one of them, and then nothing is compared."""
        out: set[str] = set()
        for f in folders:
            try:
                found = self._find(app, f)
            except Exception:  # noqa: BLE001 - COM raises its own errors
                return set()
            if found is None:  # not in the mailbox: nothing is in it
                continue
            path = self.out.folder_path(found)
            if path is None:
                return set()
            out.add(path)
        return out

    # ---- what's said ----
    def state(self) -> str:
        if not self.settings.email_intake:
            return f"no ({OFF})"
        if self.app is not None:
            return "yes, pulling" if self.due else "yes, waiting for the next sweep"
        return f"no ({self.why})" if self.why else "not yet"

    def report(self) -> list[str]:
        """The troubleshooting report's lines, from the running app."""
        return report(self.conn, self.settings, self.now(), self)


def status(conn: sqlite3.Connection, settings: Settings, now: datetime) -> str:
    """Settings' line (decision 1197): how many emails were pulled today, how many wait unfiled, how far the look back has
    come, and the last problem. How many were filed by themselves is ``by_itself_words``' (release 5.331)."""
    if not settings.email_intake:
        return "Off. Turned on, DocRepo pulls the Inbox, Sent Items and the folders listed here into captures while it and Outlook run."
    day = now.strftime("%Y-%m-%d")
    pulled = conn.execute("SELECT count(*) FROM intake_emails WHERE capture IS NOT NULL AND at >= ?", (day,)).fetchone()[0]
    unfiled = conn.execute(
        "SELECT count(*) FROM intake_emails i JOIN captures c ON c.id = i.capture WHERE c.discarded IS NULL AND c.task IS NULL "
        "AND c.filed_to IS NULL AND c.created_task IS NULL AND NOT EXISTS (SELECT 1 FROM agenda_items a WHERE a.added_by = c.id)"
    ).fetchone()[0]
    problem = get_state(conn, PROBLEM_KEY)
    return f"Today: {pulled:,} pulled. Waiting unfiled: {unfiled:,}. {look_back(conn, settings, now)} Last problem: {problem or 'none'}."


def by_itself_since(now: datetime) -> str:
    """The start of the days "in the last 7 days" counts, today among them."""
    return (now - timedelta(days=BY_ITSELF_DAYS - 1)).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class ByItselfWords:
    """The line that says it's working (release 5.331, decision 1628): ``count`` is the part that opens the list."""

    before: str
    count: str
    after: str

    def __str__(self) -> str:
        return self.before + self.count + self.after


def by_itself_words(conn: sqlite3.Connection, settings: Settings, now: datetime) -> ByItselfWords:
    """How many emails were filed by themselves today and in the last 7 days (as they were pulled, or since, by a sweep),
    how many are left in Outlook within the look back, and when it last looked."""
    today, week = follow.count_by_itself(conn, now.strftime("%Y-%m-%d"), by_itself_since(now))
    after = "."
    if settings.intake_pulls == KNOWN_ONLY:
        after += f" {left_words(conn, settings, now)}"
    looked = _time(get_state(conn, LOOKED_KEY))
    when = "not yet" if looked is None else f"{looked:%H:%M}" if looked.date() == now.date() else f"{looked.day} {looked:%b, %H:%M}"
    unread = sum(1 for f in folders_of(settings) if load_state(conn, f.path).error)
    if unread:
        when += f", {'as' if looked is None else 'but'} {unread} folder{'s' if unread != 1 else ''} couldn't be read{'' if looked is None else ' since'}"
    return ByItselfWords(f"Filed by themselves: {today:,} today, ", f"{week:,} in the last {BY_ITSELF_DAYS} days", f"{after} Last looked: {when}.")


def _left(settings: Settings, now: datetime) -> tuple[str, tuple[str, ...]]:
    """Which rows of ``intake_emails`` are emails left in Outlook that could still be pulled, as SQL and what it's given:
    within the look back, in the folders listed now."""
    folders = [f.path for f in folders_of(settings)]
    floor = now - timedelta(days=max(1, settings.intake_days))
    return (f"skipped IN ({', '.join('?' * len(LEFT))}) AND (received IS NULL OR received >= ?) "
            f"AND folder COLLATE NOCASE IN ({', '.join('?' * len(folders))})", (*LEFT, _stamp(floor), *folders))


def left_counts(conn: sqlite3.Connection, settings: Settings, now: datetime) -> dict[str, int]:
    """How many emails are left in Outlook that could still be pulled, by why."""
    where, given = _left(settings, now)
    return {r["skipped"]: r["n"] for r in conn.execute(
        f"SELECT skipped, count(*) AS n FROM intake_emails WHERE {where} GROUP BY skipped", given)}  # noqa: S608 - only marks


def left_words(conn: sqlite3.Connection, settings: Settings, now: datetime) -> str:
    """How many emails are left in Outlook: those whose conversation isn't on a task, then the others."""
    counts = left_counts(conn, settings, now)
    n, many, closed = (counts.get(k, 0) for k in LEFT)
    whose = "its conversation isn't" if n == 1 else "their conversations aren't"
    words = f"Left in Outlook: {n:,}, as {whose} on a task" if n else "Left in Outlook: none"
    more = [*([f"{many:,} on more than one task"] if many else []),
            *([f"{closed:,} on a task that closed before {'it' if closed == 1 else 'they'} came"] if closed else [])]
    return ("Left in Outlook: " + ", ".join(more) if more and not n else ", and ".join([words, *more])) + "."


def look_back(conn: sqlite3.Connection, settings: Settings, now: datetime) -> str:
    """How far the look back has come, in words: done, or the day it has reached."""
    floor = now - timedelta(days=max(1, settings.intake_days))
    states = [load_state(conn, f.path) for f in folders_of(settings)]
    if any(st.newest is None for st in states):
        return "Looking back: not started on every folder yet."
    reached = [st.oldest for st in states if st.oldest is not None and st.oldest > floor]
    if not reached:
        return f"Looking back: done, to {floor:%d %b}."
    return f"Looking back: reached {max(reached):%d %b} of {floor:%d %b}."


def report(conn: sqlite3.Connection, settings: Settings, now: datetime, live: Intake | None = None) -> list[str]:
    """The troubleshooting report's Email intake section: the switch, whether the running app is pulling (``live``, None
    from the command line), each folder's progress by its place in the list, the records' counts, the running app's
    counts and slice times, and the last problem. Counts, times and codes only: never a folder's name, nor anything of an
    email."""
    lines = [f"The switch: {'on' if settings.email_intake else 'off'}, {INTAKE_PULLS[settings.intake_pulls].lower()}; look back {settings.intake_days} days; "
             f"{len(intake_paths(settings.intake_folders))} folder{'s' if len(intake_paths(settings.intake_folders)) != 1 else ''} listed besides the Inbox and Sent Items; "
             f"pulling: {live.state() if live is not None else 'not known from the command line (the running app pulls)'}"]
    for f in folders_of(settings):
        st = load_state(conn, f.path)
        if st.newest is None and not st.error:
            lines.append(f"{f.label}: not read yet")
            continue
        days = f"{(now - st.oldest).days} days back" if st.oldest else "none yet"
        fill = f"; newer email being pulled, reached {st.fill_at:%Y-%m-%d %H:%M}" if st.fill_at else ""
        lines.append(f"{f.label}: done from {st.oldest:%Y-%m-%d %H:%M} ({days}) to {st.newest:%Y-%m-%d %H:%M}{fill}"
                     if st.oldest and st.newest else f"{f.label}: not read yet")
        if st.error:
            lines[-1] += f"; last error: {st.error}"
    counts = {(r["kind"] or "pulled"): r["n"] for r in conn.execute(
        "SELECT CASE WHEN capture IS NOT NULL THEN NULL WHEN skipped LIKE ? THEN ? ELSE skipped END AS kind, count(*) AS n "
        "FROM intake_emails GROUP BY kind", (f"{REFUSED}%", REFUSED))}
    filed = conn.execute("SELECT count(*) FROM intake_emails WHERE filed IS NOT NULL").fetchone()[0]
    lines.append(f"In the record: {counts.get('pulled', 0)} pulled, {filed} of them filed by their conversation; "
                 + "; ".join(f"{counts.get(k, 0)} {k}" for k in (HELD, CAPTURED, REFUSED, NOT_READ, NOT_SAVED, GONE)))
    left = left_counts(conn, settings, now)
    lines.append("Left in Outlook, by their conversation: " + "; ".join(f"{left.get(k, 0)} {k}" for k in LEFT))
    today, week = follow.count_by_itself(conn, now.strftime("%Y-%m-%d"), by_itself_since(now))
    lines.append(f"Filed by themselves, still there: {today} today, {week} in the last {BY_ITSELF_DAYS} days; "
                 f"last looked: {(get_state(conn, LOOKED_KEY) or 'not yet')[:16]}")
    codes = [r["skipped"] for r in conn.execute("SELECT DISTINCT skipped FROM intake_emails WHERE skipped LIKE ? LIMIT 5", (f"{REFUSED}%",))]
    if codes:
        lines.append("Refusals: " + "; ".join(codes))
    if live is not None:
        c = live.counts
        times = live.times
        timing = (f"median {median(times):.0f} ms, slowest {max(times):.0f} ms" if times else "none yet")
        lines.append(f"Since DocRepo started: {c['slices']} slices ({timing}); {c['looked at']} items looked at, "
                     f"{c['not an email']} not an email, {c['captured already']} captured already, {c['pulled']} pulled, "
                     f"{c['filed by its conversation']} filed by their conversation, {c['held for a watch']} held for a T-mail watch, "
                     f"{c['refused']} refused, {c['not read']} not read, {c['left in Outlook']} left in Outlook, {c['caught up']} of them pulled since")
    lines.append(f"Last problem: {get_state(conn, PROBLEM_KEY) or 'none'}")
    return lines
