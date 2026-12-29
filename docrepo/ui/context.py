"""What the windows share: the data root, its settings, the database and a way to show notifications."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from docrepo.config import Settings
from docrepo.meetings import DayCalendars, TodayCalendar, UpcomingCalendar
from docrepo.model import Model
from docrepo.parse import ParseLabel, ParsePerson
from docrepo.safe_fs import SafeFS
from docrepo.ui.problems import ProblemLog


@dataclass
class AppContext:
    conn: sqlite3.Connection
    data_root: Path
    fs: SafeFS
    settings: Settings
    #: Shows a notification from the tray icon: (title, text).
    notify: Callable[[str, str], None] = lambda title, text: None
    now: Callable[[], datetime] = field(default=datetime.now)
    #: Told which settings the Settings view just changed, so the app can apply them (a new hotkey, say).
    settings_changed: Callable[[list[str]], None] = lambda keys: None
    #: Starts a backup on the app's own thread. Without the app (in tests), the Settings view backs up there and then.
    start_backup: Callable[[], bool] | None = None
    #: The wheels' slots, for the Ctrl+K palettes (release 5.41). Without the app (in tests), there are none.
    wheel_palette: Callable[[], list] = lambda: []
    #: Told when Today may have changed, so the Today side panel draws it again (release 5.43).
    today_changed: Callable[[], None] = lambda: None
    #: Saves every notes page open with typing not yet saved: the capture window asks before Save, as a note that's no
    #: capture goes straight onto its page, which only a capture's block would otherwise be merged into (release 5.69).
    save_open_pages: Callable[[], None] = lambda: None
    #: Shows a capture's page in the browse tool (release 5.93): the capture window's link to an email captured before.
    open_capture_page: Callable[[str], None] = lambda capture_id: None
    #: A T-mail was just opened (release 5.123): the app starts watching Sent Items for it.
    t_mail_opened: Callable[[], None] = lambda: None
    #: Log progress is about to send the owner's draft (release 5.237, decision 1043): the app joins Outlook and hears its
    #: sends and Sent Items first, reading nothing, so its own send is heard. True when it's listening.
    t_mail_sending: Callable[[], object] = lambda: False
    #: That send was refused, or stopped (release 5.325, decision 1593), with the draft's EntryID: the send heard is dropped.
    t_mail_refused: Callable[[str], None] = lambda entry_id: None
    #: The troubleshooting report's T-mail lines (release 5.123): the waiting T-mails, the watch and the last sweep.
    t_mail_report: Callable[[], list[str]] | None = None
    #: The troubleshooting report's Replies line (release 5.251, decision 1145): the switch, the Inbox watch and its last mark.
    reply_report: Callable[[], list[str]] | None = None
    #: The troubleshooting report's Email intake lines (release 5.265): the switch, each folder's progress, the counts.
    intake_report: Callable[[], list[str]] | None = None
    #: How many people are suggested from the captured emails, kept with docs.db's state (``suggested_people.count``, release 5.320).
    suggested_people: tuple[tuple, int] | None = None
    #: Opens the quick summary (release 5.131): on a subject's key ("person:P004"), or with its box for None.
    open_summary: Callable[[str | None], None] = lambda key=None: None
    #: Opens Log progress (release 5.139, decision 583) on a task, with no email: the status card's Log progress….
    #: Log progress on a task (release 5.139); since 5.166 with the state it opens on (a Today tick's Closed, decision 755;
    #: the state menu's Waiting on a reply, decision 762).
    log_progress: Callable[..., None] = lambda task=None, state=None: None
    #: Opens Log progress on a request DocRepo just opened (release 5.300, RQ6): a ``request_pass.LogRequest``, its draft,
    #: task, line and state; Enter there sends it (release 5.325, decision 1583).
    log_request: Callable[[Any], None] = lambda request: None
    #: Opens Recent captures (release 5.158, decision 723) from a window's command palette.
    open_recent: Callable[[], None] = lambda: None
    #: Opens the glossary lookup (release 5.172, decision 808) from a window's command palette.
    open_lookup: Callable[[], None] = lambda: None
    #: This session's saves that had problems (release 5.91), for the Problems lines of the capture and browse windows.
    problem_log: ProblemLog = field(default_factory=ProblemLog)
    #: Today's appointments from the Outlook calendar (release 5.127), read at most every 5 minutes, shared by the Today view
    #: and the Today side panel so they read it once.
    calendar: TodayCalendar = field(default_factory=TodayCalendar)
    #: Today's and the next 6 days' appointments (release 5.272, decision 1340), read when the capture window's list of
    #: meetings first opens, then at most every 5 minutes; F5 forgets it with Today's.
    upcoming: UpcomingCalendar = field(default_factory=UpcomingCalendar)
    #: The other days picked with Another date… (release 5.328, decision 1614), the last few, each kept 5 minutes.
    days: DayCalendars = field(default_factory=DayCalendars)
    #: The Model last loaded, and the database's state when it was (``model``).
    _model: Model | None = field(default=None, init=False, repr=False)
    _model_at: tuple[int, int] | None = field(default=None, init=False, repr=False)

    def model(self) -> Model:
        """Everything in docs.db, loaded again only once the database has changed (release 5.52): the capture window asks on
        each key pressed, and a load reads every table. All who ask share one Model, so it's read-only. ``total_changes``
        moves with this connection's writes and ``data_version`` with another's. Inside a transaction nothing is kept, since
        what's read there could still be rolled back."""
        if self.conn.in_transaction:
            return Model(self.conn)
        at = self._state()
        if self._model is None or at != self._model_at:
            self._model, self._model_at = Model(self.conn), at
        return self._model

    def _state(self) -> tuple[int, int]:
        return self.conn.total_changes, self.conn.execute("PRAGMA data_version").fetchone()[0]

    def keep(self, model: Model | None) -> bool:
        """Keep a Model a change read after its writes (release 5.159, the design workspace's ``docs/mods/bin-drop-speed-plan.md``,
        decision 730: an ``edits.Outcome``'s ``model``) as the shared one, so the windows drawn after the change don't read
        every table again. Only when it was read on this connection and docs.db is still as it read it, outside a
        transaction. True if it was kept. Since release 5.163 every change that writes its touched pages hands one back
        (``edits.hand_back``), and Quick edit and the quick summary keep theirs here too."""
        if model is None or model.read_at is None or self.conn.in_transaction:
            return False
        at = self._state()
        if model.read_at != (id(self.conn), *at):
            return False
        self._model, self._model_at = model, at
        return True

    def rolled_back(self, work: Callable[[], object]) -> object:
        """Run ``work``, which rolls back everything it writes (a what-if's picture, release 5.64), keeping the shared Model when
        nothing else changed, since ``total_changes`` counts writes that were rolled back too.

        Since release 5.163 (decision 746) the Model's own ``read_at`` moves on with it, so a change made after asking what
        a move would reach (``edits.edit_moves``, rolled back) is handed the shared Model as docs.db is (``edits.model_now``)."""
        before = self._state()
        try:
            return work()
        finally:
            if self._model_at == before and not self.conn.in_transaction:
                self._model_at = self._state()
                if self._model is not None and self._model.read_at == (id(self.conn), *before):
                    self._model.read_at = (id(self.conn), *self._model_at)

    def keep_state(self, key: str, value: str) -> None:
        """A window's own state (a fold, a view's choices, where a panel is) kept in ``app_state`` (release 5.95). It's a
        write to docs.db, but to nothing a Model reads, so the shared Model stays as it is: since release 5.90 the browse
        window uses it too, and a fold or a Timeline shift would otherwise load every table again, and work out a
        what-if's picture again."""
        from docrepo import db

        self.rolled_back(lambda: db.set_state(self.conn, key, value))

    def parse_people(self, model: Model) -> list[ParsePerson]:
        return [ParsePerson(p.id, p.name, tuple(p.aliases), p.status, p.id == self.settings.me) for p in model.people.values()]

    def parse_labels(self, model: Model) -> list[ParseLabel]:
        return [ParseLabel(label.name, tuple(label.keywords)) for label in model.active_labels()]
