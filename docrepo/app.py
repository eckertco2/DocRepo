"""The app: runs in the background with a tray icon, opens the capture window on the hotkey, and the browse tool.

Run it with ``pythonw -m docrepo app`` (no console window) or ``python -m docrepo app``;
``browse`` instead of ``app`` opens the browse tool as it starts. Only one copy
runs per data root; starting it again shows the open copy's window. At its first
start each day it rebuilds the capacity calendar and the generated pages, so
routine tasks roll forward. Reminders show as Windows notifications.
"""
from __future__ import annotations

import ctypes
import dataclasses
import gc
import logging
import os
import sys
import threading
import time as time_module
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QLockFile, QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox, QSystemTrayIcon, QWidget

from docrepo import (agent_files, backup, capacity, db, diagnose, edits, hotkey, intake, lists, notes_page, people, prompts, reply_watch,
                     search, sent_watch, system_idle, tagged, usage_count)
from docrepo.config import Settings
from docrepo.dates import long_date, stamp
from docrepo.model import Model
from docrepo.pages import write_pages
from docrepo.panel_rules import OPEN_KEY
from docrepo.safe_fs import SafeFS
from docrepo.kinds import is_work
from docrepo.schedule import due_of
from docrepo.ui import current_ui, follow_run, outlook_key, suggested_people
from docrepo.ui.browse_window import BrowseWindow
from docrepo.ui.capture_window import CaptureWindow
from docrepo.ui.context import AppContext
from docrepo.ui import motion, selection_bar, usage_watch
from docrepo.ui.app_icon import make_icon  # drawn in the accent (release 5.196, decision 871)
from docrepo.ui.style import apply_look
from docrepo.ui.wheels import Wheels

if TYPE_CHECKING:
    from docrepo.ui.today_panel import TodayPanel

log = logging.getLogger(__name__)

LOCK_FILE = Path("System") / "capture-app.lock"
#: The title of the window a second copy of DocRepo finds the first by (``wake_running_copy``): one never shown, made for
#: that alone since release 5.323, when capture window 1, which had it, became "Capture", a title any program might have.
FOUND_BY = "DocRepo Capture"
SHOW_MESSAGE = "DocRepo.ShowCapture"
SHOW_BROWSE_MESSAGE = "DocRepo.ShowBrowse"
HOTKEY_ID = hotkey.HOTKEY_IDS["hotkey"]
MAX_SINGLE_REMINDERS = 3
#: The most the daily work waits for the computer to be idle, from the minute's tick that finds it due (release 5.304).
DAILY_WAIT_SECONDS = 600
APP_ID = "DocRepo"  # Windows shows this as the name on notifications


def set_identity(qt: QApplication) -> None:
    """DocRepo's icon on every window, and its own name to the taskbar, which would otherwise group it under Python (release
    5.57). Before any window is made."""
    if os.name == "nt":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    qt.setWindowIcon(make_icon())


def show_message_id(name: str = SHOW_MESSAGE) -> int:
    return ctypes.windll.user32.RegisterWindowMessageW(name) if os.name == "nt" else 0


def wake_running_copy(browse: bool = False) -> bool:
    """Ask the copy that's already running to show its capture window, or its browse tool. True if one was found."""
    if os.name != "nt":
        return False
    hwnd = ctypes.windll.user32.FindWindowW(None, FOUND_BY)
    if not hwnd:
        return False
    ctypes.windll.user32.PostMessageW(hwnd, show_message_id(SHOW_BROWSE_MESSAGE if browse else SHOW_MESSAGE), 0, 0)
    return True


class IdleWatch(QObject):
    """DocRepo's idle measure (release 5.265, the email intake's decision 1229): when a key or a mouse button was last
    pressed in any of DocRepo's own windows, from an event filter on the whole application. It reads nothing of the event
    but its kind, and never stops one. The global hotkeys count too (``pressed``). One for the application (``of``)."""

    PRESSES = frozenset({QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick})

    def __init__(self, clock=time_module.monotonic, system: Callable[[], float | None] | None = None) -> None:
        super().__init__()
        self.clock = clock
        self.last = clock()
        #: What counts the features used, while it runs (release 5.322, decision 1586: ``ui/usage_watch.py``).
        self.listener: Callable[[QObject, QEvent], None] | None = None
        #: Seconds since the last input anywhere on the computer, or None when Windows can't say (release 5.304,
        #: decision 1486: ``system_idle.seconds``, which ``of`` gives it). None here: DocRepo's own measure alone.
        self.system = system

    @classmethod
    def of(cls, qt: QApplication) -> IdleWatch:
        """The application's one idle measure, made and installed the first time: a second CaptureApp on the same
        application (the tests make many) shares it, rather than adding a filter every event passes through."""
        global _IDLE
        if _IDLE is None or _IDLE[0] is not qt:
            watch = cls(system=lambda: system_idle.seconds())  # looked up at each read, so a test can stand in for it
            qt.installEventFilter(watch)
            _IDLE = (qt, watch)
        return _IDLE[1]

    def pressed(self) -> None:
        self.last = self.clock()

    def idle_for(self) -> float:
        """Seconds since the last key or mouse press in DocRepo or, when Windows says it's less, anywhere on the computer
        (release 5.304, decision 1486): the owner typing in Outlook or Word is at work. A reader that fails or has no
        answer leaves DocRepo's own measure alone."""
        own = self.clock() - self.last
        if self.system is None:
            return own
        try:
            anywhere = self.system()
        except Exception:  # noqa: BLE001 - a failing read of Windows never stops the idle measure
            return own
        return own if anywhere is None else min(own, anywhere)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() in self.PRESSES:
            self.last = self.clock()
        if self.listener is not None and event.type() in usage_watch.HEARD:
            self.listener(watched, event)
        return False


#: The application's idle measure, with the application it's installed on (``IdleWatch.of``).
_IDLE: tuple[QApplication, IdleWatch] | None = None


class _MessageFilter(QAbstractNativeEventFilter):
    """Hears the hotkey (WM_HOTKEY) and a second copy's request to show the window."""

    def __init__(self, app: CaptureApp) -> None:
        super().__init__()
        self.app = app
        self.show_id = show_message_id()
        self.browse_id = show_message_id(SHOW_BROWSE_MESSAGE)

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt's name
        try:
            msg = wintypes.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0
        if msg.message == hotkey.WM_HOTKEY and msg.wParam in self.app.hotkey_actions:
            if msg.wParam == outlook_key.ID and not self.app.outlook_key.in_front():  # release 5.332: a press that came late
                return True, 0
            self.app.idle.pressed()  # a hotkey is the owner at work, as a key pressed in DocRepo is (release 5.265)
            usage_count.hotkey(hotkey.SETTING_OF.get(msg.wParam, ""))  # release 5.322; a wheel's is counted as it opens
            self.app.hotkey_actions[msg.wParam]()
            return True, 0
        if self.show_id and msg.message == self.show_id:
            self.app.host.open()  # the last-used capture window (release 5.253, decision 1157)
            return True, 0
        if self.browse_id and msg.message == self.browse_id:
            self.app.show_browse()
            return True, 0
        return False, 0


class CaptureApp(QObject):
    #: A backup finished on its own thread: its BackupResult, or the exception that stopped it.
    backup_finished = Signal(object)

    def __init__(self, qt: QApplication, ctx: AppContext) -> None:
        super().__init__()
        self.qt = qt
        self.ctx = ctx
        qt.aboutToQuit.connect(self.give_back_strip)  # a docked Today panel's strip, however DocRepo quits (release 5.178)
        self.paused = False
        self.reminder_task: str | None = None
        self.reminder_many = False
        self.tray = QSystemTrayIcon(make_icon(), qt)
        self.tray.setToolTip("DocRepo")
        ctx.notify = self.notify
        ctx.settings_changed = self.settings_changed
        ctx.start_backup = self.start_backup
        self._backup_thread: threading.Thread | None = None
        #: When the minute's tick first found the daily work due (``IdleWatch.clock``'s time), kept in memory only.
        self.daily_due_since: float | None = None
        self.backup_finished.connect(self._backup_done)
        # Window 1, made at start-up and never deleted (release 5.253, decision 1157): every global hotkey is registered on
        # its handle. The others, up to four, are the host's to make on need.
        self.window = CaptureWindow(ctx)
        self.hwnd = int(self.window.winId())
        self.found_by = QWidget()  # what a second copy finds: never shown, its handle made here
        self.found_by.setWindowTitle(FOUND_BY)
        self.found_by.winId()
        self.browse = BrowseWindow(ctx, self.window)
        self.host = self.browse.capture_host  # the capture windows (``capture_host.CaptureHost``), made around window 1
        self.wheels = Wheels(self)  # the navigation wheels (release 5.41)
        ctx.wheel_palette = self.wheels.palette_commands
        ctx.open_summary = self.wheels.quick_summary  # the quick summary, from a page or Ctrl+K (release 5.131)
        # the status card's (release 5.139); a Today tick's and the state menu's, with the state it opens on (release 5.166);
        # a sent email dropped on a Today task (release 5.334)
        # or a meeting dropped there (release 5.345)
        ctx.log_progress = lambda task=None, state=None, dropped=None, meeting=None: self.wheels.log_progress(
            task, with_email=False, state=state, dropped=dropped, meeting=meeting)
        ctx.open_recent = self.wheels.recent_captures_from_palette  # Recent captures, from Ctrl+K (release 5.158)
        ctx.open_lookup = self.wheels.glossary_lookup_from_palette  # the glossary lookup, from Ctrl+K (release 5.172)
        self.panel: TodayPanel | None = None  # the Today side panel, made the first time it opens (release 5.43)
        menu = QMenu()
        menu.aboutToShow.connect(lambda: usage_count.begin("menu", "outside"))  # what it opens is counted (release 5.322)
        # The tray's capture lines act on the last-used capture window (release 5.253, decision 1157).
        menu.addAction("New capture", lambda: self.host.open())
        menu.addAction("Drafts…", lambda: self.host.last.open_drafts())  # captures closed before they were saved (release 5.77)
        menu.addAction("Open browse tool", lambda: self.show_browse())
        menu.addAction("Mods log", lambda: self.host.open(mods=True))
        self.pause_action = QAction("Pause hotkeys", menu)
        self.pause_action.triggered.connect(self.toggle_pause)
        menu.addAction(self.pause_action)
        menu.addSeparator()
        menu.addAction("Today side panel", lambda: self.today_panel_action("toggle"))
        menu.addAction("Reload wheels", lambda: self.wheels.reload())
        menu.addAction("Open wheels config", lambda: self.wheels.open_config())
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        self._menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_clicked)
        self.tray.messageClicked.connect(self._message_clicked)
        self.tray.show()
        self.wheels.say_problem()  # a config file that can't be used, found as the wheels were made
        self.idle = IdleWatch.of(qt)  # the email intake's idle measure (release 5.265), before the hotkeys can be heard
        self.filter = _MessageFilter(self)
        qt.installNativeEventFilter(self.filter)
        self.registered: list[int] = []
        #: What each hotkey's Windows ID does (hotkey.HOTKEYS). The capture window's act on the last-used one (release 5.253,
        #: decision 1157).
        self.hotkey_actions: dict[int, Callable[[], None]] = {
            hotkey.HOTKEY_IDS["hotkey"]: self.toggle_window,
            hotkey.HOTKEY_IDS["browse_hotkey"]: lambda: self.show_browse(),
            hotkey.HOTKEY_IDS["note_hotkey"]: lambda: self.host.with_hotkey("note"),
            hotkey.HOTKEY_IDS["new_task_hotkey"]: lambda: self.host.with_hotkey("new_task"),
            hotkey.HOTKEY_IDS["update_hotkey"]: lambda: self.host.with_hotkey("update"),
            hotkey.HOTKEY_IDS["agenda_hotkey"]: lambda: self.host.with_hotkey("agenda"),
            hotkey.HOTKEY_IDS["today_hotkey"]: lambda: self.host.quick_task(),  # the wheels' today.new_item runs it too (release 5.99)
            hotkey.HOTKEY_IDS["pin_hotkey"]: lambda: self.host.last.toggle_pin(),
            hotkey.HOTKEY_IDS["outlook_hotkey"]: lambda: self.host.last.add_selected_email(),
            hotkey.HOTKEY_IDS["today_panel_hotkey"]: lambda: self.today_panel_action("hotkey"),
            # Release 5.139, decision 583: taken from Windows only while Outlook is in front (release 5.332: ``outlook_key``).
            hotkey.HOTKEY_IDS["progress_hotkey"]: lambda: self.wheels.log_progress(),
            hotkey.HOTKEY_IDS["lookup_hotkey"]: lambda: self.wheels.glossary_lookup(),  # release 5.172, decision 808
            hotkey.HOTKEY_IDS["current_hotkey"]: lambda: current_ui.back_to_it(self.browse),  # release 5.177, decision 829
            hotkey.HOTKEY_IDS["mail_hotkey"]: lambda: self.wheels.compose_from_hotkey("email"),  # release 5.252, decision 1152
            hotkey.HOTKEY_IDS["invite_hotkey"]: lambda: self.wheels.compose_from_hotkey("invite"),
        }
        self.outlook_key = outlook_key.OutlookKey(self)
        moved = outlook_key.replace_old_keys(ctx)
        self.register_hotkey()
        if moved:
            self.notify("Hotkey", moved)
        if db.get_state(ctx.conn, OPEN_KEY) == "1":  # open or closed is remembered across restarts (release 5.43)
            QTimer.singleShot(0, lambda: self.today_panel_action("open"))
        # T-mails captured when they're sent (K8's release C, release 5.123): Sent Items watched while one waits.
        self.message_capture: str | None = None
        self.sent = sent_watch.Watcher(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, ctx.now, self.t_mail_captured,
                                       lambda work: QTimer.singleShot(0, work), told_late=self.t_mail_late)
        ctx.t_mail_opened = self.sent.started
        ctx.t_mail_sending = self.sent.listen  # release 5.237, decision 1043: Log progress's own send heard
        ctx.t_mail_refused = self.sent.refused  # release 5.325, decision 1593
        ctx.t_mail_report = self.sent.report
        # Replies categorised as they arrive (release 5.251, decisions 1139 to 1145): the default Inbox watched while a
        # conversation Log progress sent on is kept, the switch is on and Outlook's window is open.
        self.replies = reply_watch.ReplyWatch(ctx.conn, ctx.settings, ctx.now, ctx.model, lambda work: QTimer.singleShot(0, work))
        ctx.reply_report = self.replies.report
        # The email intake (release 5.265, decisions 1192, 1228 and 1229): the folders marked due each minute's tick, at
        # the first and every 15 minutes; a slice every 2 seconds while work is due, once nothing has been typed or clicked
        # in DocRepo for 10 seconds.
        self.intake = intake.Intake(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, ctx.now, ctx.model)
        ctx.intake_report = self.intake.report
        self.intake_timer = QTimer(self)
        self.intake_timer.setInterval(intake.EVERY_SECONDS * 1000)
        self.intake_timer.timeout.connect(self.intake_slice)
        # An unfiled email follows its conversation (release 5.274, decisions 1348 and 1349): a sweep from the minute's
        # tick, once the email filings have changed and DocRepo has been idle for 10 seconds, a capture a step.
        self.follow = follow_run.FollowRun(self.browse, lambda work: QTimer.singleShot(0, work), self.idle.idle_for)
        # The people on saved emails read for Suggested people… (release 5.320, decision 1572), in short steps at idle.
        self.people_run = suggested_people.PeopleRun(self.browse, lambda work: QTimer.singleShot(suggested_people.STEP_MS, work),
                                                     self.idle.idle_for)
        self.timer = QTimer(self)
        self.timer.setInterval(60_000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    # ---- the hotkeys ----
    def register_hotkey(self) -> None:
        """Register the capture window's hotkey and each of the others that's set (hotkey.HOTKEYS). Log progress's is taken
        only while Outlook is in front, so it's followed from here instead, once the rest are registered."""
        taken = []
        for setting, label in hotkey.HOTKEYS:
            if setting == outlook_key.SETTING:
                continue
            keys = getattr(self.ctx.settings, setting)
            if not keys:
                continue
            hotkey_id = hotkey.HOTKEY_IDS[setting]
            try:
                ok = hotkey.register(self.hwnd, hotkey_id, keys)
            except ValueError as e:
                self.notify("Hotkey", f"{keys} isn't a hotkey DocRepo can use: {e} Choose another in Settings.")
                continue
            if ok:
                self.registered.append(hotkey_id)
                log.info("hotkey %s registered (%s)", keys, setting)
            else:
                log.warning("hotkey %s (%s) is taken by another program", keys, setting)
                taken.append(f"{keys} ({label.lower()})")
        for hotkey_id, keys, label, action in self.wheels.hotkeys():  # the wheels' (release 5.41), from Config\wheels.jsonc
            try:
                ok = hotkey.register(self.hwnd, hotkey_id, keys)
            except ValueError as e:
                self.notify("Hotkey", f"{keys} isn't a hotkey DocRepo can use: {e} Choose another in Settings.")
                continue
            if ok:
                self.registered.append(hotkey_id)
                self.hotkey_actions[hotkey_id] = action
                log.info("hotkey %s registered (%s)", keys, label)
            else:
                log.warning("hotkey %s (%s) is taken by another program", keys, label)
                taken.append(f"{keys} ({label})")
        if taken:
            self.notify("Hotkey taken", f"Another program uses {', '.join(taken)}. Choose another in Settings, or for the capture window "
                        "with: python -m docrepo set-hotkey \"Ctrl+Alt+Space\". The tray icon still opens the capture window.")
        self.outlook_key.start()

    def unregister_hotkeys(self) -> None:
        self.outlook_key.stop()
        for hotkey_id in self.registered:
            hotkey.unregister(self.hwnd, hotkey_id)
        self.registered = []

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        if self.paused:
            self.unregister_hotkeys()
        else:
            self.register_hotkey()
        self.pause_action.setText("Resume hotkeys" if self.paused else "Pause hotkeys")
        self.host.set_hotkey_words("Hotkeys paused" if self.paused else self.ctx.settings.hotkey)  # every capture window's
        self.notify("Hotkey", "Hotkeys paused. They do nothing until you resume them." if self.paused else "Hotkeys resumed.")

    def show_browse(self, view: str | None = None, task: str | None = None) -> None:
        self.browse.show_browse(view, task)

    def settings_changed(self, keys: list[str]) -> None:
        """Apply what the Settings view changed: a new hotkey works at once, and today's meetings show or go from the Today
        side panel (release 5.127). The link lists (release 5.146): the capture window's email link rows follow, and
        Settings' boxes show a site a row's right-click menu added. A task's card turned on or off (release 5.218, decision
        945): the side panel is drawn again with its rows' cards or tooltips, and the browse window's card goes."""
        if "today_meetings" in keys or "task_cards" in keys:
            self.ctx.today_changed()
        if "task_cards" in keys:
            self.browse.task_cards.hide()
        if "reply_category" in keys:  # release 5.251 (decision 1143): the Inbox joined or let go at once
            self.tick_replies()
        if any(k in ("email_intake", "intake_folders", "intake_days", "intake_pulls") for k in keys):  # release 5.265: a sweep at once
            self.intake.last_sweep = None
            self.tick_intake()
        if "count_usage" in keys:  # release 5.322 (decision 1590): counting starts or stops at once
            usage_watch.follow(self)
        if any(k in ("links_keep", "links_drop", "other_links") for k in keys):
            self.host.each(lambda w: w.links_changed())  # every capture window's (release 5.253, decision 1159)
            self.browse.settings_view.show_link_lists()
        if any(k in hotkey.HOTKEY_IDS or k == "wheel_hotkeys" for k in keys):
            self.unregister_hotkeys()
            self.paused = False
            self.pause_action.setText("Pause hotkeys")
            self.register_hotkey()
            self.host.set_hotkey_words(self.ctx.settings.hotkey)

    def wheels_changed(self) -> None:
        """The config file's wheels changed: their hotkeys follow, and Settings' boxes."""
        if not self.paused:
            self.unregister_hotkeys()
            self.register_hotkey()
        self.browse.settings_view.load()

    def today_panel_action(self, do: str) -> None:
        """The Today side panel (release 5.43): "toggle", "open" or "close" from a wheel, the tray or the palette; "hotkey"
        from its own hotkey, which also brings the keyboard to it when it's open but not active."""
        from docrepo.ui.today_panel import TodayPanel

        if self.panel is None:
            self.panel = TodayPanel(self.ctx, self.browse, self.wheels)
        self.panel.action(do)

    def toggle_window(self) -> None:
        """The main hotkey, on the last-used capture window (release 5.253, decision 1157): shown, or hidden when it's the
        active window; a pinned one comes back in full (mods log round 3, M0054)."""
        self.host.toggle()

    def _tray_clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.host.open()

    # ---- notifications and reminders ----
    def edit_task_dates(self, task_id: str) -> None:
        """Log progress's Dates and reminder… (release 5.166, decision 758): Edit task for the task, at More options, as
        Quick edit's More options… opens it. It returns once Edit task is closed."""
        self.browse.edit_task(task_id, more=True)

    def progress_logged(self, done, said: str, trouble: bool) -> None:
        """Log progress kept it (release 5.139): say so from the tray, and bring the lists up to date."""
        self.notify("Log progress" if not trouble else "Log progress: press Send in Outlook", said)
        if self.browse.isVisible():
            self.browse.refresh()  # which draws the Today side panel too, once (release 5.306, decision 1488)
        else:
            self.ctx.today_changed()
            self.browse.dirty = True
            self.browse.redraw_work()  # its work windows show it now, the browse window hidden or not (release 5.227)
        from docrepo.ui.meeting_guide import guide_of

        guide = guide_of(self.browse)  # Pack out's pass moves on to the next request (release 5.300, PO3)
        if guide is not None and guide.isVisible():
            guide.reread()

    def notify(self, title: str, text: str) -> None:
        self.tray.showMessage(title, text, make_icon(), 6000)

    def t_mail_captured(self, captured: sent_watch.Captured) -> None:
        """A sent T-mail is a capture now (decision 44): say so; clicking the notification opens it."""
        self.reminder_task, self.reminder_many = None, False
        self.message_capture = captured.capture
        self.notify("T-mail captured", sent_watch.notice(self.ctx.model(), captured))
        if self.browse.isVisible():
            self.browse.refresh()  # which draws the Today side panel too, once (release 5.306, decision 1488)
        else:
            self.ctx.today_changed()
            self.browse.dirty = True
            self.browse.redraw_work()  # its work windows show it now (release 5.227)

    def t_mail_late(self, title: str, words: str) -> None:
        """An email Log progress sent isn't captured 30 minutes on (release 5.237, decision 1045): say so, once, and why
        when DocRepo knows. Clicking it opens nothing."""
        self.reminder_task, self.reminder_many, self.message_capture = None, False, None
        self.notify(title, words)

    def _message_clicked(self) -> None:
        """Clicking a reminder opens the browse tool's Reminders list, on that task when there's one; clicking a T-mail's
        notification opens its capture (release 5.123)."""
        if self.message_capture:
            capture, self.message_capture = self.message_capture, None
            self.show_browse()
            self.browse.go_capture(capture)
            return
        if self.reminder_task or self.reminder_many:  # on Today, where the reminder put it (release 5.116, decision 415)
            self.show_browse("today", self.reminder_task)
        self.reminder_task, self.reminder_many = None, False

    def show_reminders(self) -> int:
        """Show each open task's reminder that's due and hasn't been shown yet. Returns how many were shown."""
        conn, now = self.ctx.conn, self.ctx.now()
        today = now.date()
        # Most minutes nothing is due: one query says so, and no Model is read (release 5.304, decision 1486). It asks for
        # a little more than ``is_work`` (a collection isn't left out), never less; the Model below decides.
        if conn.execute(
            "SELECT 1 FROM tasks t WHERE t.reminder IS NOT NULL AND t.reminder <= ? AND t.state IN ('Not started', 'In progress')"
            " AND (t.discarded IS NULL OR t.discarded = '')"
            " AND NOT EXISTS (SELECT 1 FROM reminders_shown s WHERE s.task = t.id AND s.reminder = t.reminder) LIMIT 1",
            (today.isoformat(),),
        ).fetchone() is None:
            return 0
        model = self.ctx.model()
        shown = {(r["task"], r["reminder"]) for r in conn.execute("SELECT task, reminder FROM reminders_shown")}
        due = [t for t in model.tasks.values() if is_work(t) and t.reminder and t.reminder <= today.isoformat() and (t.id, t.reminder) not in shown]
        if not due:
            return 0
        if len(due) <= MAX_SINGLE_REMINDERS:
            lines = []
            for t in due:
                who = ", ".join(model.person_name(p) for p in t.assignees)
                d = due_of(t, today)
                lines.append(" · ".join(x for x in (t.title, who, f"{d.label.lower()} {long_date(d.date, today)}" if d else "") if x))
            self.message_capture = None
            self.reminder_task = due[0].id if len(due) == 1 else None
            self.reminder_many = len(due) > 1
            self.notify("Reminder" if len(due) == 1 else f"{len(due)} reminders", "\n".join(lines))
        else:
            self.reminder_task, self.reminder_many = None, True
            self.notify(f"{len(due)} reminders today", ", ".join(t.title for t in due[:6]) + ("…" if len(due) > 6 else ""))
        with db.transaction(conn):
            conn.executemany("INSERT OR IGNORE INTO reminders_shown (task, reminder, shown) VALUES (?, ?, ?)",
                             [(t.id, t.reminder, now.strftime("%Y-%m-%d %H:%M:%S")) for t in due])
        log.info("reminders: shown for %s", ", ".join(t.id for t in due))
        return len(due)

    # ---- the notes pages' first build (release 5.25) ----
    def build_pages(self) -> int:
        """Each task's first notes page, from its raw text log (decision 107), the first time release 5.25 starts, after
        a backup. The build only adds pages, so a backup that can't be made doesn't stop it; the notification says so."""
        conn, now = self.ctx.conn, self.ctx.now()
        try:
            backup.record(conn, backup.run_backup(self.ctx.data_root, self.ctx.settings, now))
            backed = True
        except (backup.BackupError, OSError, ValueError) as e:
            log.warning("no backup before building the notes pages: %s", e)
            backed = False
        model, stories = edits.stories_for(conn, self.ctx.data_root, now)
        made = notes_page.build_all(conn, model, stories, now)
        search.rebuild(conn, self.ctx.data_root)
        write_pages(Model(conn), self.ctx.data_root, self.ctx.fs, now.date(), now)
        log.info("notes pages built: %d, backup first: %s", made, backed)
        self.notify("Notes pages", f"Each task's notes are one page now: {made} pages made from the raw text logs"
                    + (", after a backup." if backed else ". No backup could be made first: check Settings, Backups."))
        return made

    # ---- the daily work ----
    def daily(self) -> bool:
        """At the first start each day: rebuild the capacity calendar and the generated pages. True if it ran. Since release
        5.235 (decision 1038) it tidies Today first (``edits.tidy_today``): an item left open on a closed or discarded task
        goes, so those left before closing a task took it off Today go once."""
        now = self.ctx.now()
        if db.get_state(self.ctx.conn, "daily") == now.date().isoformat():
            return False
        self.ctx.keep(edits.tidy_today(self.ctx.conn, self.ctx.data_root, self.ctx.fs, now, self.ctx.model()).model)
        rows = capacity.rebuild_all(self.ctx.conn, now.date(), self.ctx.settings)
        pages = write_pages(Model(self.ctx.conn), self.ctx.data_root, self.ctx.fs, now.date(), now)
        if search.needs_rebuild(self.ctx.conn):
            search.rebuild(self.ctx.conn, self.ctx.data_root)
        db.set_state(self.ctx.conn, "daily", now.date().isoformat())
        log.info("daily start: %d calendar rows, %d pages written", rows, pages)
        if backup.is_due(self.ctx.conn, self.ctx.settings, now):
            self.start_backup()
        return True

    # ---- backups ----
    def start_backup(self) -> bool:
        """Start a backup on its own thread, so the windows stay quick. A notification says when it's done."""
        if self._backup_thread is not None and self._backup_thread.is_alive():
            self.notify("Backup", "A backup is already running.")
            return False
        root, settings, now = self.ctx.data_root, dataclasses.replace(self.ctx.settings), self.ctx.now()

        def work() -> None:
            try:
                result: object = backup.run_backup(root, settings, now)
            except Exception as e:  # noqa: BLE001 - reported in the notification and the log
                result = e
            self.backup_finished.emit(result)

        self._backup_thread = threading.Thread(target=work, name="DocRepo backup", daemon=True)
        self._backup_thread.start()
        log.info("backup started")
        return True

    def _backup_done(self, result: object) -> None:
        if isinstance(result, backup.BackupResult):
            backup.record(self.ctx.conn, result)
            self.notify("Backup", result.message())
        else:
            log.warning("backup failed: %s", result)
            backup.record_failure(self.ctx.conn, stamp(self.ctx.now()), f"The backup couldn't be made. {result}")  # for Settings (5.89)
            self.notify("Backup", f"The backup couldn't be made. {result}")
        self.browse.settings_view.show_backup_status()

    def reminders_to_today(self) -> list[str]:
        """Decision 415: each task whose reminder has come goes on Today, after its notification; the views and the Today
        side panel read it again."""
        used = edits.reminders_to_today(self.ctx.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, self.ctx.now(),
                                        self.ctx.model(), self.ctx.keep)
        if used:
            self._today_moved()
        return used

    def _today_moved(self) -> None:
        """Today drawn again once something went on it, or off it, by itself. The browse window only when it's showing, else marked to
        be (release 5.304, decision 1486: a hidden one's refresh was 0.85 s); the work windows and the Today side panel are
        drawn again as before."""
        if self.browse.isVisible() and self.browse.view != "settings":
            self.browse.refresh()
        else:
            self.browse.dirty = True
            self.browse.redraw_work()
            self.ctx.today_changed()

    def due_to_today(self) -> list[str]:
        """Release 5.335 (decisions 1640 to 1647 and 1652): each task whose date has come goes on Today, without a
        notification, and one whose date has gone leaves it. Most minutes neither has: docs.db says so, and no Model is read."""
        conn, now = self.ctx.conn, self.ctx.now()
        if not edits.due_waiting(conn, now.date(), self.ctx.settings):
            if db.get_state(conn, edits.DUE_FIRST) is None:  # the first day, with nothing to say (decision 1647)
                self.ctx.keep_state(edits.DUE_FIRST, "")
            return []
        moved = edits.due_to_today(conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, now, self.ctx.model(), self.ctx.keep)
        if moved:
            self._today_moved()
        return moved

    def daily_waits(self) -> bool:
        """Whether the daily work is due but should wait a little (release 5.304, decision 1486): from the minute's tick it
        runs once the computer has been idle ``intake.IDLE_SECONDS``, or after ``DAILY_WAIT_SECONDS`` of being due,
        whichever comes first, so a morning's first minutes aren't frozen for it. False when it isn't due or may run now.
        When it's due the wait's start is kept, in memory only."""
        if db.get_state(self.ctx.conn, "daily") == self.ctx.now().date().isoformat():
            self.daily_due_since = None
            return False
        moment = self.idle.clock()
        if self.daily_due_since is None:
            self.daily_due_since = moment
        if self.idle.idle_for() >= intake.IDLE_SECONDS or moment - self.daily_due_since >= DAILY_WAIT_SECONDS:
            return False
        return True

    def tick(self) -> None:
        """Every minute: the daily work after midnight (once the computer is idle, or has waited 10 minutes), and reminders
        once it's past reminder_time."""
        try:
            if not self.daily_waits():
                self.daily()
                self.daily_due_since = None
            if self.ctx.now().time() >= lists.reminder_time(self.ctx.settings):
                self.show_reminders()
                self.reminders_to_today()
                self.due_to_today()  # after the reminders, which say why first (release 5.335)
        except Exception:  # noqa: BLE001 - a background check must never stop the app
            log.exception("background check failed")
        try:
            self.sent.tick()  # T-mails: join Outlook while one waits, and sweep every 5 minutes (release 5.123)
        except Exception:  # noqa: BLE001
            log.exception("T-mail watch failed")
        self.tick_replies()
        self.tick_sort()
        self.tick_follow()
        self.tick_intake()
        self.tick_people()

    def tick_intake(self) -> None:
        """The email intake (release 5.265): the folders marked due at the first minute and every 15 minutes, and the slices'
        timer started while work is due (decision 1229); with the switch off or Outlook closed, it stops. The windows are
        drawn again at most once a minute while slices save captures (the builder's call 1235). Its failures never stop the
        app."""
        try:
            due = self.intake.tick()
        except Exception:  # noqa: BLE001 - a background check must never stop the app
            log.exception("email intake failed")
            due = False
        if due and not self.intake_timer.isActive():
            self.intake_timer.start()
        elif not due:
            self.intake_timer.stop()
        self.intake_drawn()

    def intake_slice(self) -> None:
        """Every 2 seconds while the intake's work is due: a slice once nothing has been typed or clicked in DocRepo for 10
        seconds (decision 1229). When the work is done, the timer stops and the windows are drawn again."""
        try:
            self.intake.when_idle(self.idle.idle_for())
        except Exception:  # noqa: BLE001 - a background slice must never stop the app
            log.exception("email intake slice failed")
            self.intake.due = False
        if not self.intake.due:
            self.intake_timer.stop()
            self.intake_drawn()

    def intake_drawn(self) -> None:
        """The captures the intake made, shown: the browse window drawn again when it's showing, else marked to be, as a sort's
        filings are (``sort_review.changed``). Never while Settings shows, whose drawing would undo what's being changed
        there."""
        if not self.intake.saved:
            return
        self.intake.saved.clear()
        if self.browse.isVisible() and self.browse.view != "settings":
            self.browse.refresh()
        else:
            self.browse.dirty = True
            self.browse.redraw_work()

    def tick_sort(self) -> None:
        """The sort (release 5.264, the email intake's decision 1216): a new sort file in Copilot's folder found, checked, kept
        in Imports and recorded, then its sure ones applied a step at a time (``sort_review.run_found``). Its failures never
        stop the app."""
        from docrepo import sort_apply
        from docrepo.ui import sort_review

        try:
            found = sort_apply.find_new(self.ctx.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, self.ctx.now())
        except Exception:  # noqa: BLE001 - a background check must never stop the app
            log.exception("the sort's check failed")
            return
        for f in sort_apply.merge(found):  # a tick's files of one sort run as one, with one toast (release 5.281)
            sort_review.run_found(self.browse, f, lambda work: QTimer.singleShot(0, work))

    def tick_follow(self) -> None:
        """The sweep (release 5.274, decision 1348): each unfiled email whose conversation is on one task filed onto it, when
        the email filings changed since the last sweep and DocRepo has been idle (``follow_run.FollowRun.tick``). Its failures
        never stop the app."""
        try:
            self.follow.tick()
        except Exception:  # noqa: BLE001 - a background check must never stop the app
            log.exception("the follow sweep failed")

    def tick_people(self) -> None:
        """The people on saved emails (release 5.320, decision 1572), read once the computer is idle. Its failures never stop the
        app."""
        try:
            self.people_run.tick()
        except Exception:  # noqa: BLE001 - a background check must never stop the app
            log.exception("reading the people on emails failed")

    def tick_replies(self) -> None:
        """The replies' watch (release 5.251): join the Inbox when it may, look back every 15 minutes, and let it go when
        the switch is off or Outlook has closed. Its failures never stop the app."""
        try:
            self.replies.tick()
        except Exception:  # noqa: BLE001 - a background check must never stop the app
            log.exception("reply watch failed")

    def give_back_strip(self) -> None:
        """A docked Today panel's strip given back to Windows (release 5.178, the today docked plan's decision 835); nothing
        when it isn't docked, and nothing the second time."""
        if self.panel is not None:
            self.panel.dock.undock()

    def quit(self) -> None:
        self.host.keep_all()  # each open capture waits in Drafts for the next start (release 5.77), every window's (5.253)
        self.replies.stop("DocRepo quit")  # the Inbox let go (release 5.251)
        self.intake_timer.stop()  # no slice after this (release 5.265)
        self.give_back_strip()
        self.unregister_hotkeys()
        self.tray.hide()
        self.qt.quit()


def ask_who_i_am(ctx: AppContext) -> None:
    """The first time, ask for the owner's name and add them to the people list as me."""
    if ctx.settings.me:
        return
    name, ok = QInputDialog.getText(None, "DocRepo", "What's your name? DocRepo adds you to the people list as “me”,\n"
                                                     "so “I” and “me” in a capture mean you.")
    name = name.strip()
    if not ok or not name:
        return
    row = ctx.conn.execute("SELECT id FROM people WHERE lower(name) = lower(?)", (name,)).fetchone()
    ctx.settings.me = row["id"] if row else people.add_person(ctx.conn, name)
    ctx.settings.save(ctx.fs, ctx.data_root)
    log.info("first run: me is %s", ctx.settings.me)


# ---- garbage collection off the owner's actions (release 5.309, decision 1492) ----
#: Python's thresholds with the oldest generation's raised, so a full collection rarely starts on its own inside an action
#: (a Model read makes some 200,000 objects, which under the default 10 set one off every read or two).
GC_THRESHOLDS = (700, 10, 10_000)
#: How often the idle collector looks, how long DocRepo must have been idle for it to collect, and the longest it waits.
GC_EVERY_MS = 5_000
GC_IDLE_SECONDS = 5.0
GC_AT_MOST_SECONDS = 300.0
_gc_frozen = [False]


class IdleCollector:
    """Runs a full garbage collection when DocRepo has been idle ``GC_IDLE_SECONDS`` or more (``idle_for``) and something
    was made since the last one (``counts``, Python's own counts of objects made since each generation's collection), or
    once ``GC_AT_MOST_SECONDS`` have gone by without one while anything waits. ``tick`` never raises."""

    def __init__(self, idle_for: Callable[[], float], clock: Callable[[], float] = time_module.monotonic,
                 collect: Callable[[], object] = gc.collect, counts: Callable[[], tuple[int, int, int]] = gc.get_count) -> None:
        self.idle_for, self.clock, self.collect, self.counts = idle_for, clock, collect, counts
        self.last = clock()
        self.runs = 0
        self.timer: QTimer | None = None  # the timer that runs ``tick``, when ``start_gc_policy`` made one

    def tick(self) -> bool:
        """One look: True if it collected."""
        try:
            if not any(self.counts()):
                return False  # nothing made since the last collection
            if self.idle_for() < GC_IDLE_SECONDS and self.clock() - self.last < GC_AT_MOST_SECONDS:
                return False
            self.collect()
            self.last = self.clock()
            self.runs += 1
            return True
        except Exception as e:  # noqa: BLE001 - a collection that fails never stops DocRepo
            log.warning("idle garbage collection: %s", type(e).__name__)
            return False


def start_gc_policy(parent: QObject, idle_for: Callable[[], float]) -> IdleCollector | None:
    """Once DocRepo has started: everything made so far collected, then frozen (``gc.freeze``, once, so no later collection
    walks it), the oldest generation's threshold raised (``GC_THRESHOLDS``), and a timer on ``parent`` every
    ``GC_EVERY_MS`` running ``IdleCollector.tick``. The real app's ``run`` only, so no test's application gets it. Never
    raises: None if it couldn't start, and Python's own collections go on as before."""
    try:
        if not _gc_frozen[0]:
            gc.collect()
            gc.freeze()
            _gc_frozen[0] = True
        gc.set_threshold(*GC_THRESHOLDS)
        collector = IdleCollector(idle_for)
        timer = QTimer(parent)
        timer.setInterval(GC_EVERY_MS)
        timer.timeout.connect(collector.tick)
        timer.start()
        collector.timer = timer
        return collector
    except Exception as e:  # noqa: BLE001 - the policy is a speed-up only; DocRepo starts without it
        log.warning("garbage collection policy not started: %s", type(e).__name__)
        return None


def run(data_root: Path, settings: Settings, fs: SafeFS, browse: bool = False) -> int:
    """Start the app, with the browse tool open if ``browse``. Returns the exit code."""
    qt = QApplication.instance() or QApplication(sys.argv)
    qt.setQuitOnLastWindowClosed(False)
    qt.setApplicationName("DocRepo")
    apply_look(qt, settings.theme, settings.show_hints)  # Settings' Theme (release 5.194): light, dark, or as Windows is set
    motion.start()  # the four animations (release 5.195), when Windows' animation effects are on
    selection_bar.set_fixed_bars(settings.format_bar)  # Show the format bar (release 5.282), before any window is made
    set_identity(qt)
    lock = QLockFile(str(fs.checked_path(data_root / LOCK_FILE)))
    lock.setStaleLockTime(0)
    if not lock.tryLock(200):
        if wake_running_copy(browse):
            return 0
        print("DocRepo is already running, or its lock file is stuck:", data_root / LOCK_FILE, file=sys.stderr)
        return 1
    try:
        conn = db.connect(fs, data_root)
    except db.DatabaseError as e:  # newer, not DocRepo's, or damaged (release 5.88): said in a window, as pythonw has no console
        log.error("docs.db can't be used: %s", e)
        QMessageBox.critical(None, "DocRepo can't start", str(e))
        lock.unlock()
        return 1
    prompts.write_defaults(fs, data_root)
    # AGENTS.md and the agent's files at each start, never stopping it (5.261), the workspace with Copilot's folder (5.263)
    # and the sorter's prompt file with the first of the meeting agents' models (5.285)
    agent_files.write_at_start(fs, data_root, settings.copilot_folder, models=settings.meeting_agents_models)
    ctx = AppContext(conn, data_root, fs, settings)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("no system tray; the capture window opens with the hotkey only")
    ask_who_i_am(ctx)
    app = CaptureApp(qt, ctx)
    diagnose.install_excepthook(app.notify)  # under pythonw an error nothing caught would otherwise vanish
    if notes_page.needs_build(conn):
        app.build_pages()
    app.daily()
    if search.needs_rebuild(conn):
        search.rebuild(conn, data_root)
    tagged.use_settings(conn, settings)  # release 5.80: docs.db's copy of the tag patterns, as settings.json has them
    if browse:
        app.show_browse()
    app.show_reminders()
    QTimer.singleShot(3000, app.sent.tick)  # the start-up sweep, once the windows are up (release 5.123)
    # The first follow sweep (release 5.274, decision 1348), once DocRepo could have been idle long enough; if it's in use
    # then, the minute's tick takes it up.
    QTimer.singleShot((intake.IDLE_SECONDS + 1) * 1000, app.tick_follow)
    gc_policy = start_gc_policy(qt, app.idle.idle_for)  # full collections at idle, not in the owner's actions (release 5.309)
    usage_watch.begin(app)  # which features are used, counted while the switch is on (release 5.322, decision 1590)
    log.info("capture app started")
    code = qt.exec()
    del gc_policy
    conn.close()
    lock.unlock()
    log.info("capture app stopped")
    return code
