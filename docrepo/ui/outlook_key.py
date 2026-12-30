"""Log progress's hotkey, held only while Outlook is in front (release 5.332; the design workspace's
``docs/mods/log-progress-outlook-plan.md``, decisions 1629 and 1630).

``OutlookKey`` is the one place that takes it from Windows and gives it back. ``CaptureApp.register_hotkey`` starts it and
``unregister_hotkeys`` stops it, so it follows Pause, Resume, a settings change and quitting as every hotkey does, and it's
never taken twice. In between it follows the front window (``front_watch``): taken as Outlook comes to the front, its main
window or an email in its own, and let go as it leaves. When Windows won't tell DocRepo of the changes, it looks every
quarter of a second instead. A press that arrives once Outlook has gone does nothing (``in_front``, asked by the app's
message filter).

``replace_old_keys`` moves an owner who had chosen other keys onto the new ones, once.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from docrepo import db, front_watch, hotkey
from docrepo.ui.context import AppContext

if TYPE_CHECKING:
    from docrepo.app import CaptureApp

log = logging.getLogger(__name__)

SETTING = "progress_hotkey"
ID = hotkey.HOTKEY_IDS[SETTING]
#: How often it looks when the hook can't be set; and how long after a change it looks once more, as Windows can say no
#: window is in front while one takes over from another.
POLL_MS, AGAIN_MS = 250, 150
#: docs.db's mark that an older choice of keys has been dealt with (decision 1630).
MOVED_KEY = "progress_hotkey_over_outlook"


class OutlookKey(QObject):
    def __init__(self, app: CaptureApp) -> None:
        super().__init__(app)
        self.app = app
        self.calls = front_watch.calls()
        self.keys = ""  # the keys being followed; "" while it's stopped or off
        self.held = False
        self.handle = 0
        self.tried = False  # refused since Outlook came to the front: not tried again until it does next
        self.said: set[str] = set()  # keys whose refusal has been said, once a run
        self.poll = QTimer(self, interval=POLL_MS)
        self.poll.timeout.connect(self.follow)
        self.again = QTimer(self, interval=AGAIN_MS, singleShot=True)
        self.again.timeout.connect(self.follow)

    # ---- started and stopped with every other hotkey ----
    def start(self) -> None:
        """Follow the front window, holding the keys Settings names while Outlook is there; nothing when they're off."""
        self.stop()
        keys = self.app.ctx.settings.progress_hotkey
        if hotkey.is_off(keys) or self.calls is None:
            return
        try:
            hotkey.parse_hotkey(keys)
        except ValueError as e:
            self._say(keys, "Hotkey", f"{keys} isn't a hotkey DocRepo can use: {e} Choose another in Settings.")
            return
        self.keys = keys
        try:
            self.handle = self.calls.hook(self.changed)
        except Exception:  # noqa: BLE001 - ctypes or Windows: it looks for itself then
            log.exception("the front window's hook couldn't be set")
        if not self.handle:
            log.warning("Windows doesn't tell DocRepo of the front window: looking every %d ms", POLL_MS)
            self.poll.start()
        self.follow()  # no change comes for a window that's already in front

    def stop(self) -> None:
        """Let the keys go, and stop following."""
        self.poll.stop()
        self.again.stop()
        handle, self.handle, self.keys = self.handle, 0, ""
        if handle and self.calls is not None:
            try:
                self.calls.unhook(handle)
            except Exception:  # noqa: BLE001 - ctypes or Windows; what it still hears does nothing
                log.exception("the front window's hook couldn't be taken off")
        self._let_go()

    # ---- the front window ----
    def changed(self) -> None:
        """Windows said the front window changed: look now, and once more a moment later."""
        if self.keys:
            self.follow()
            self.again.start()

    def in_front(self) -> bool:
        """Whether Outlook is in front now. False when Windows can't say."""
        try:
            return self.calls is not None and self.calls.outlook_in_front()
        except Exception:  # noqa: BLE001 - ctypes or Windows
            log.exception("the front window couldn't be read")
            return False

    def follow(self) -> None:
        """Take the keys when Outlook is in front, let them go when it isn't."""
        if not self.keys:
            return
        if not self.in_front():
            self._let_go()
        elif not self.held and not self.tried:
            self.held = hotkey.register(self.app.hwnd, ID, self.keys)
            if not self.held:
                self.tried = True
                self._say(self.keys, "Hotkey taken", f"{self.keys} (Log progress, over Outlook) is taken by another program, or by "
                                                     "another of DocRepo's hotkeys. Choose other keys in Settings.")

    def _let_go(self) -> None:
        self.tried = False
        if self.held:
            self.held = False
            hotkey.unregister(self.app.hwnd, ID)

    def _say(self, keys: str, title: str, words: str) -> None:
        if keys not in self.said:
            self.said.add(keys)
            log.warning("hotkey %s (%s) can't be used", keys, SETTING)
            self.app.notify(title, words)


def replace_old_keys(ctx: AppContext) -> str:
    """Decision 1630: at the first start of release 5.332, keys chosen for Log progress before it are replaced by the new
    ones, once; what to say about it, or "". Keys chosen after that, or Off, are the owner's and are kept."""
    if db.get_state(ctx.conn, MOVED_KEY):
        return ""
    old, new = ctx.settings.progress_hotkey, hotkey.PROGRESS_KEYS
    said = ""
    if not hotkey.is_off(old) and not hotkey.same(old, new):
        ctx.settings.progress_hotkey = new
        try:
            ctx.settings.save(ctx.fs, ctx.data_root)
        except OSError:  # tried again at the next start; until then the old ones, or a later save would replace them unsaid
            ctx.settings.progress_hotkey = old
            log.exception("settings.json couldn't be written with Log progress's new keys")
            return ""
        said = (f"Log progress's hotkey is now {new}, over the email you're writing in Outlook, and only while Outlook is in "
                f"front. It was {old}. You can choose other keys in Settings.")
    db.set_state(ctx.conn, MOVED_KEY, "1")
    return said
