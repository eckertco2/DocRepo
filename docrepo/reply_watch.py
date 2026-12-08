"""Replies categorised as they arrive (release 5.251, the design workspace's ``docs/mods/group-c-2026-12-03-plan.md``,
decisions 1139 to 1145; ask 3 of the memos of 2026-12-03, its last part).

Log progress (release 5.139) sends the owner's email and, since release 5.237, puts its task's name on the sent copy as
a category. This module gives the **replies** to it the same category as they arrive, so the whole conversation is
found by the task's name in Outlook:

- **Which conversations** (1140): each conversation a Log progress T-mail (kind ``progress``) was sent on, by its key,
  from that T-mail's ``opened`` time on (``conversations_on``, SQL alone, so a new email costs no model). Its task is the
  one the conversation follows now (``conversations.task_for``: refiled to another task, the next replies get the new
  task's name), while that task is open: there, not discarded and not Closed (``task_to_mark``).
- **Which emails:** an email in the default Inbox of such a conversation, received at or after the conversation's first
  Log progress send. The email the owner answered came before it, and is left alone, as decision 1046 leaves it.
- **How it's seen** (1139, 1141): while the switch is on (``Settings.reply_category``, decision 1143), Outlook's window is
  open and a conversation qualifies, the watch hears the default Inbox's ``ItemAdd`` (``outlook.watch_inbox``), reading
  each new email's kind, conversation index, time received and place, and nothing else; the work is done after the
  event has returned. It never starts Outlook, and reads no other folder, nor the Inbox's subfolders.
- **What arrived while it wasn't watching** (1142): on joining it looks back over the Inbox (``outlook.inbox_since``)
  from the last look (``app_state`` ``reply_watch_last``) or 7 days back, whichever is later, at most 500 emails; and
  every 15 minutes while joined it looks again, over the last hour (or back to the last look, when that's older: a
  computer that slept). Outlook's ``ItemAdd`` doesn't fire when many emails arrive at once, so this is the backstop.
- **What it writes:** only the category, through ``outlook.mark_filed``, which saves an email only when its categories
  change and puts the name on Outlook's list in Settings' colour, as for a filed email. Nothing else on the email
  changes; nothing is opened, moved, copied or captured.
- **When something goes wrong** (1145): nothing is said in a notice. The troubleshooting report has a Replies line
  (``report``): the switch, whether it's watching and why not, how many conversations qualify, when it last marked a
  reply, and the last problem as a fixed phrase and code (``app_state`` ``reply_watch_problem``). Never a subject. A
  failure while joining drops the watch, and the next minute's tick tries again.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from docrepo import conversations
from docrepo.db import get_state, set_state
from docrepo.model import Model
from docrepo.save import EmailItem

if TYPE_CHECKING:
    from docrepo.config import Settings
    from docrepo.outlook import InboxEmail

log = logging.getLogger(__name__)

#: When the last look over the Inbox started (decision 1142): the next look back starts there.
LAST_KEY = "reply_watch_last"
#: The last problem, as a time, a fixed phrase and Outlook's code (decision 1145).
PROBLEM_KEY = "reply_watch_problem"
#: When a reply was last marked (decision 1145).
MARKED_KEY = "reply_watch_marked"
#: How far back the look on joining goes at most, and how many of the Inbox's newest emails it looks at (decision 1142).
BACK_DAYS = 7
BACK_LIMIT = 500
#: How often, while joined, the watch looks back over the last hour (decision 1142).
RECHECK_MINUTES = 15
RECHECK_BACK = timedelta(hours=1)
#: The T-mail kind Log progress keeps its email as (``sent_watch.PROGRESS_KIND``, not imported, so this module needs
#: nothing of the T-mail watch).
PROGRESS_KIND = "progress"

#: Why the watch isn't watching, in the report's words.
OFF = "the switch is off"
CLOSED = "Outlook isn't open"
NO_CONVERSATION = "no conversation Log progress sent on"
REFUSED = "Outlook refused it"

_CODE = re.compile(r"0x[0-9A-F]{8}")


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def _time(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def conversations_on(conn: sqlite3.Connection) -> dict[str, str]:
    """Each conversation a Log progress T-mail was sent on, by its key, with its first send's ``opened`` time (decision
    1140). Read from ``t_mails`` alone, so a new Inbox email costs no model."""
    rows = conn.execute("SELECT conversation, MIN(opened) AS first FROM t_mails WHERE kind = ? AND conversation IS NOT NULL "
                        "GROUP BY conversation", (PROGRESS_KIND,)).fetchall()
    return {r["conversation"]: r["first"] for r in rows if r["conversation"] and r["first"]}


def task_to_mark(model: Model, key: str) -> str | None:
    """The task a reply in this conversation gets the name of: the one it follows now (``conversations.task_for``), while
    that task is open: there, not discarded and not Closed (decision 1140). None for a closed or discarded one."""
    filing = conversations.task_for(model, key)
    if filing is None:
        return None
    t = model.tasks.get(filing.task)
    return t.id if t is not None and not t.discarded and t.state != "Closed" else None


def _code(words: str) -> str:
    """The first COM error code in a problem's words, or "no code"."""
    found = _CODE.search(words or "")
    return found.group(0) if found else "no code"


class ReplyWatch:
    """The watch on the default Inbox, for the app (decisions 1139 to 1145). ``model`` gives the app's model (built only
    when an email's conversation matches); ``schedule`` runs work after an Outlook event has returned (the app's
    ``QTimer.singleShot``); ``out`` is the Outlook module, a fake in the tests."""

    def __init__(self, conn: sqlite3.Connection, settings: Settings, now: Callable[[], datetime], model: Callable[[], Model],
                 schedule: Callable[[Callable[[], None]], None], out=None) -> None:
        if out is None:
            from docrepo import outlook as out
        self.conn, self.settings, self.now, self.model, self.schedule, self.out = conn, settings, now, model, schedule, out
        self.app: object | None = None  # the Outlook joined
        self.watch: object | None = None  # the ItemAdd watch, kept so its events keep coming
        self.pending: list[InboxEmail] = []  # emails the event handed on, not yet looked at
        self.why = ""  # why it isn't watching, in the report's words
        self.last_back: datetime | None = None  # when the last look back started, this run
        self.done: set[str] = set()  # the EntryIDs marked this run, not asked of Outlook again

    def watching(self) -> bool:
        return self.watch is not None

    # ---- joining and letting go ----
    def _let_go(self, why: str) -> None:
        """Let the Inbox go: its events stop. The next tick joins again, when it may."""
        if self.watch is not None:
            close = getattr(self.watch, "close", None)
            try:
                if close is not None:
                    close()
            except Exception:  # noqa: BLE001 - Outlook may be gone already; the watch is dropped either way
                log.info("Reply watch: the Inbox couldn't be let go cleanly")
            log.info("Reply watch: stopped (%s)", why)
        self.app, self.watch, self.pending, self.why = None, None, [], why

    def stop(self, why: str = OFF) -> None:
        """Stop watching (the switch turned off, or DocRepo quitting). Categories already set stay."""
        self._let_go(why)

    def _problem(self, phrase: str, words: str) -> None:
        """Keep the last problem for the report, as a time, a fixed phrase and Outlook's code: never its words, which can
        name a task."""
        set_state(self.conn, PROBLEM_KEY, f"{self.now():%Y-%m-%d %H:%M} · {phrase}: {_code(words)}")

    def ensure(self) -> bool:
        """Join Outlook and watch the Inbox, when the switch is on, Outlook's window is open and a conversation Log progress
        sent on is kept (decision 1141); look back on joining (decision 1142). True while watching."""
        if not self.settings.reply_category:
            if self.watch is not None:
                self.stop(OFF)
            self.why = OFF
            return False
        if self.watch is not None:
            return True
        if not self.out.outlook_window_open():
            self.why = CLOSED
            return False
        if not conversations_on(self.conn):
            self.why = NO_CONVERSATION
            return False
        try:
            self.app, _how = self.out.connect()
            self.watch = self.out.watch_inbox(self.app, self._heard)
        except Exception as e:  # noqa: BLE001 - Outlook, pywin32 or COM; tried again on the next tick (decision 1145)
            words = self.out.record_problem("watching the Inbox for replies (ItemAdd)", e)
            self._problem("watching the Inbox", words)
            self._let_go(REFUSED)
            return False
        self.why = ""
        log.info("Reply watch: watching the Inbox")
        self.look_back()
        return self.watch is not None

    def tick(self) -> None:
        """Every minute from the app, and when the switch changes: let the Inbox go when the switch is off or Outlook has
        closed; join it when it may; and every 15 minutes while joined, look back over the last hour (decision 1142)."""
        if not self.settings.reply_category:
            self.ensure()
            return
        if self.watch is not None and not self.out.outlook_window_open():
            self._let_go(CLOSED)
            return
        joined = self.watch is not None
        if not self.ensure() or not joined:
            return
        now = self.now()
        if self.last_back is None or now - self.last_back >= timedelta(minutes=RECHECK_MINUTES):
            last = _time(get_state(self.conn, LAST_KEY))
            since = now - RECHECK_BACK if last is None else min(last, now - RECHECK_BACK)
            self.look_back(since)

    # ---- looking ----
    def look_back(self, since: datetime | None = None) -> int:
        """Look over the Inbox for the emails received since ``since``: by default the last look, or 7 days back, whichever
        is later; never further than 7 days, and at most the 500 newest (decision 1142). Each is treated as a new one.
        Returns how many replies were marked."""
        if self.app is None:
            return 0
        started = self.now()
        floor = started - timedelta(days=BACK_DAYS)
        if since is None:
            last = _time(get_state(self.conn, LAST_KEY))
            since = floor if last is None else max(last, floor)
        since = max(since, floor)
        try:
            found = self.out.inbox_since(self.out.inbox(self.app), since, BACK_LIMIT)
        except Exception as e:  # noqa: BLE001 - Outlook busy or gone: the next tick joins again
            words = self.out.record_problem("looking back over the Inbox for replies", e)
            self._problem("looking back over the Inbox", words)
            self._let_go(REFUSED)
            return 0
        self.last_back = started
        set_state(self.conn, LAST_KEY, _stamp(started))  # its start, so an email arriving during the look is seen again
        return self.look(found)

    def _heard(self, email: InboxEmail) -> None:
        """Inside Outlook's event: only note it, and look after the event has returned."""
        self.pending.append(email)
        self.schedule(self.look)

    def look(self, found: list[InboxEmail] | None = None) -> int:
        """Look at the emails the event handed on (or ``found`` by a look back): each one whose conversation Log progress
        sent on, received at or after its first send, on a task that's open, is marked with the task's name (decision
        1140). The model is built only when a conversation matches. Returns how many were marked."""
        if found is None:
            found, self.pending = self.pending, []
        if not found or not self.settings.reply_category:  # an event heard just before the switch went off
            return 0
        on = conversations_on(self.conn)
        if not on:
            return 0
        hits: list[tuple[InboxEmail, str]] = []
        for email in found:
            key = conversations.key(email.index)
            first = _time(on.get(key)) if key else None
            if first is None or not email.entry_id or email.entry_id in self.done:
                continue
            if email.received is None or email.received < first:  # the email the owner answered, or a time not known
                continue
            hits.append((email, key))
        if not hits:
            return 0
        model = self.model()
        todo = [(email, task) for email, key in hits if (task := task_to_mark(model, key)) is not None]
        return self.mark(todo, model)

    def mark(self, todo: list[tuple[InboxEmail, str]], model: Model | None = None) -> int:
        """Put each email's task name on it as a category, through ``mark_filed``, which changes nothing else and saves an
        email only when its categories change. Returns how many were marked."""
        if not todo:
            return 0
        model = model if model is not None else self.model()
        filed = [(EmailItem(subject="", sender="", sent="", to="", body="", entry_id=email.entry_id, store_id=email.store_id), task)
                 for email, task in todo]
        try:
            marked, troubles = self.out.mark_filed(filed, model, self.settings.outlook_category_colour)
        except Exception as e:  # noqa: BLE001 - the reply simply stays unmarked (decision 1145)
            words = self.out.record_problem("marking a reply with its task's category", e)
            self._problem("marking a reply", words)
            return 0
        if troubles:
            self._problem("marking a reply", troubles[0])
        else:
            self.done.update(email.entry_id for email, _ in todo)
        if marked:
            set_state(self.conn, MARKED_KEY, _stamp(self.now()))
        log.info("Reply watch: %d of %d replies marked with their task's name", marked, len(todo))
        return marked

    # ---- the troubleshooting report ----
    def state(self) -> str:
        """Whether it's watching the Inbox, and why not, in the report's words."""
        if self.watch is not None:
            return "yes"
        return f"no ({self.why})" if self.why else "not yet"

    def report(self) -> list[str]:
        """The troubleshooting report's Replies line, from the running app."""
        return report(self.conn, self.settings, self.state())


def report(conn: sqlite3.Connection, settings: Settings, joined: str | None) -> list[str]:
    """The troubleshooting report's Replies line (decision 1145): the switch; whether the running app watches the Inbox and
    why not (``joined``, None from the command line); how many conversations Log progress sent on still qualify (their
    task open); when a reply was last marked; and the last problem as a phrase and a code. Counts, times and codes only,
    never a subject."""
    on = conversations_on(conn)
    if on:
        model = Model(conn)
        qualify = sum(task_to_mark(model, key) is not None for key in on)
    else:
        qualify = 0
    marked = get_state(conn, MARKED_KEY)
    last = get_state(conn, LAST_KEY)
    problem = get_state(conn, PROBLEM_KEY)
    watching = joined if joined is not None else "not known from the command line (the running app watches)"
    return [f"Replies: the switch {'on' if settings.reply_category else 'off'}; watching the Inbox: {watching}; "
            f"{qualify} conversation{'s' if qualify != 1 else ''} Log progress sent on, on an open task "
            f"(of {len(on)}); last look {last[:16] if last else 'none yet'}; last reply marked {marked[:16] if marked else 'none yet'}; "
            f"last problem: {problem or 'none'}"]
