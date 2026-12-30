"""Release 5.332: Log progress's hotkey, held only while Outlook is in front, offscreen (the design workspace's
``docs/mods/log-progress-outlook-plan.md``, decisions 1629 to 1631). Windows is faked (``front_watch.CALLS`` and
``hotkey.register``): no real hook, hotkey or window. Made-up sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from ctypes import addressof, wintypes  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, db, front_watch, hotkey, outlook, prompts, selection, usage_count, wheels_config  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import SETTINGS_FILE, Settings  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import outlook_key, today_panel  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.settings_view import SettingsProblem, check_values  # noqa: E402
from docrepo.ui.wheel_commands import REGISTRY  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
KEYS = "Ctrl+Shift+Enter"


class Windows:
    """Windows, as far as the front window and hotkeys go."""

    def __init__(self) -> None:
        self.front, self.hooks, self.refuse_hook, self.breaks = "other", {}, False, False
        self.n, self.taken, self.held, self.log = 0, set(), {}, []

    def hook(self, heard) -> int:
        if self.refuse_hook:
            return 0
        self.n += 1
        self.hooks[self.n] = heard
        return self.n

    def unhook(self, handle: int) -> None:
        del self.hooks[handle]

    def outlook_in_front(self) -> bool:
        if self.breaks:
            raise OSError("user32")
        return self.front == "outlook"

    def register(self, hwnd, hotkey_id, keys) -> bool:
        hotkey.parse_hotkey(keys)
        assert hotkey_id not in self.held  # never taken twice
        if hotkey_id == outlook_key.ID:
            self.log.append(keys)
            if keys in self.taken:
                return False
        self.held[hotkey_id] = keys
        return True

    def unregister(self, hwnd, hotkey_id) -> None:
        del self.held[hotkey_id]  # and never given back twice

    def to(self, front: str) -> None:
        self.front = front
        for heard in list(self.hooks.values()):
            heard()

    @property
    def keys(self) -> str | None:
        return self.held.get(outlook_key.ID)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def windows(monkeypatch):
    fake = Windows()
    monkeypatch.setattr(front_watch, "CALLS", fake)
    monkeypatch.setattr(hotkey, "register", fake.register)
    monkeypatch.setattr(hotkey, "unregister", fake.unregister)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    return fake


@pytest.fixture
def start(qapp, windows, data_root, fs, monkeypatch):
    """DocRepo started with these settings; its notices in ``said``."""
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, NOW.date(), Settings(me="P001"))
    prompts.write_defaults(fs, data_root)
    made = []
    said: list[tuple[str, str]] = []
    notify = CaptureApp.notify
    monkeypatch.setattr(CaptureApp, "notify", lambda self, title, text, *a, **k: said.append((title, text)) or notify(self, title, text, *a, **k))

    def go(**settings) -> CaptureApp:
        s = Settings(me="P001", **settings)
        s.save(fs, data_root)
        a = CaptureApp(qapp, AppContext(conn, data_root, fs, s, now=lambda: NOW))
        a.said = said
        made.append(a)
        return a

    yield go
    for a in made:
        close(a)
    conn.close()


def close(a) -> None:
    if a.registered or a.outlook_key.keys:
        a.unregister_hotkeys()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    a.qt.removeNativeEventFilter(a.filter)


# ---- held only over Outlook (1629) ----
def test_the_keys_are_taken_as_outlook_comes_and_let_go_as_it_leaves(start, windows):
    a = start()
    assert windows.keys is None and len(windows.hooks) == 1 and not a.outlook_key.poll.isActive()
    windows.to("outlook")
    assert windows.keys == KEYS and a.outlook_key.held
    windows.to("outlook")  # an email opened in its own window: still Outlook, taken once
    assert windows.log == [KEYS]
    windows.to("other")
    assert windows.keys is None
    windows.to("outlook")
    assert windows.keys == KEYS
    a.unregister_hotkeys()  # as quitting does
    assert windows.keys is None and windows.hooks == {}


def test_outlook_already_in_front_as_it_starts(start, windows):
    windows.front = "outlook"
    start()
    assert windows.keys == KEYS


def test_a_front_window_still_changing_is_looked_at_again(start, windows, qapp):
    a = start()
    windows.to("other")  # the change is heard before Windows says what's in front
    windows.front = "outlook"
    assert windows.keys is None and a.outlook_key.again.isActive()
    QTest.qWait(outlook_key.AGAIN_MS + 100)
    assert windows.keys == KEYS


def test_no_hook_and_it_looks_every_quarter_second(start, windows):
    windows.refuse_hook = True
    a = start()
    assert a.outlook_key.poll.isActive() and a.outlook_key.poll.interval() == 250
    windows.front = "outlook"
    QTest.qWait(350)
    assert windows.keys == KEYS
    a.toggle_pause()
    assert windows.keys is None and not a.outlook_key.poll.isActive()


def test_pause_and_resume(start, windows):
    a = start()
    windows.to("outlook")
    a.toggle_pause()
    assert windows.keys is None and windows.hooks == {} and not a.outlook_key.again.isActive()
    windows.to("other")
    windows.to("outlook")
    assert windows.keys is None
    a.toggle_pause()  # resumed with Outlook in front: asked then
    assert windows.keys == KEYS and len(windows.hooks) == 1
    a.wheels_changed()
    assert windows.keys == KEYS and len(windows.hooks) == 1


def test_a_settings_change_is_followed_at_once(start, windows):
    a = start()
    windows.to("outlook")
    a.ctx.settings.progress_hotkey = "Ctrl+Alt+J"
    a.settings_changed(["progress_hotkey"])
    assert windows.keys == "Ctrl+Alt+J" and len(windows.hooks) == 1
    a.ctx.settings.progress_hotkey = hotkey.OFF
    a.settings_changed(["progress_hotkey"])
    assert windows.keys is None and windows.hooks == {}  # off: nothing is watched


def test_keys_that_are_taken_are_said_once(start, windows):
    windows.taken.add(KEYS)
    a = start()
    for _ in range(3):
        windows.to("outlook")
        windows.to("outlook")
        windows.to("other")
    a.toggle_pause(), a.toggle_pause()
    windows.to("outlook")
    said = [text for title, text in a.said if title == "Hotkey taken"]
    assert len(said) == 1 and KEYS in said[0] and "over Outlook" in said[0] and not a.outlook_key.held
    assert windows.log == [KEYS] * 4  # asked once each time Outlook comes, not at each change
    windows.to("other")
    windows.taken.clear()
    windows.to("outlook")
    assert windows.keys == KEYS  # free again


def test_windows_failing_never_raises(start, windows):
    a = start()
    windows.to("outlook")
    windows.breaks = True
    windows.to("other")
    assert windows.keys is None and not a.outlook_key.in_front()


def press(a, hotkey_id: int):
    msg = wintypes.MSG()
    msg.message, msg.wParam = hotkey.WM_HOTKEY, hotkey_id
    return a.filter.nativeEventFilter(b"windows_generic_MSG", addressof(msg))


def test_a_press_that_comes_late_does_nothing(start, windows, monkeypatch):
    a = start()
    counted, opened = [], []
    monkeypatch.setattr(usage_count, "hotkey", counted.append)
    a.hotkey_actions[outlook_key.ID] = lambda: opened.append(1)
    windows.to("outlook")
    assert press(a, outlook_key.ID) == (True, 0) and opened == [1] and counted == ["progress_hotkey"]
    windows.front = "other"  # gone since, its change not heard yet
    assert press(a, outlook_key.ID) == (True, 0) and opened == [1] and counted == ["progress_hotkey"]


def test_offscreen_nothing_is_watched():
    assert front_watch.CALLS is None and front_watch.calls() is None


class Function:
    def __init__(self, does) -> None:
        self.does = does

    def __call__(self, *args):
        return self.does(*args)


def test_windows_own_hook_is_out_of_context_and_its_callback_never_raises(monkeypatch):
    set_, off = [], []

    class User32:
        SetWinEventHook = Function(lambda *a: set_.append(a) or 77)
        UnhookWinEvent = Function(lambda h: off.append(h) or 1)

    monkeypatch.setattr(front_watch.ctypes, "WinDLL", lambda *a, **k: User32(), raising=False)
    calls = front_watch.WindowsCalls()
    heard = []

    def hears():
        heard.append(1)
        raise RuntimeError("inside the callback")

    assert calls.hook(hears) == 77 and calls.proc in front_watch._KEPT
    [(first, last, module, proc, process, thread, flags)] = set_
    assert (first, last, module, process, thread, flags) == (3, 3, None, 0, 0, 0) and proc is calls.proc
    proc(None, 3, None, 0, 0, 0, 0)  # as Windows calls it
    assert heard == [1]
    calls.unhook(77)
    proc(None, 3, None, 0, 0, 0, 0)
    assert heard == [1] and off == [77]
    monkeypatch.setattr(selection, "foreground", lambda: 5)
    for cls, program, ours in (("rctrl_renwnd32", "outlook.exe", True), ("Notepad", "notepad.exe", False)):
        monkeypatch.setattr(selection, "snapshot", lambda hwnd, cls=cls, program=program: selection.Snapshot(hwnd, window_class=cls, program=program))
        assert calls.outlook_in_front() is ours


# ---- the keys themselves (1630) ----
def test_the_default_and_off_in_settings_json(data_root, fs):
    file = data_root / SETTINGS_FILE

    def written(**kw) -> dict:
        Settings(**kw).save(fs, data_root)
        return json.loads(file.read_text(encoding="utf-8"))

    assert Settings().progress_hotkey == KEYS and "progress_hotkey" not in written()
    assert Settings.load(data_root).progress_hotkey == KEYS
    assert written(progress_hotkey="off")["progress_hotkey"] == "off" and Settings.load(data_root).progress_hotkey == "off"
    assert written(progress_hotkey="Ctrl+Alt+J")["progress_hotkey"] == "Ctrl+Alt+J"
    for by_hand, read in (("", "off"), (" OFF ", "off"), (7, KEYS)):
        fs.write_text(file, json.dumps({"progress_hotkey": by_hand}))
        assert Settings.load(data_root).progress_hotkey == read


def test_old_keys_are_replaced_once_and_said(start, windows, data_root):
    a = start(progress_hotkey="Ctrl+Alt+J")
    assert a.ctx.settings.progress_hotkey == KEYS and Settings.load(data_root).progress_hotkey == KEYS
    [text] = [t for title, t in a.said if "Log progress" in t]
    assert KEYS in text and "It was Ctrl+Alt+J" in text
    windows.to("outlook")
    assert windows.keys == KEYS
    close(a)
    a.said.clear()
    b = start(progress_hotkey="Ctrl+Alt+K")  # chosen since: kept
    assert b.ctx.settings.progress_hotkey == "Ctrl+Alt+K" and b.said == []


@pytest.mark.parametrize("keys", ["off", KEYS, "ctrl + shift + enter"])
def test_off_and_the_new_keys_are_kept_and_nothing_is_said(start, keys):
    a = start(progress_hotkey=keys)
    assert a.ctx.settings.progress_hotkey == keys and a.said == []


def test_a_settings_file_that_cant_be_written_is_tried_again(start, monkeypatch):
    def fails(*a, **k):
        raise PermissionError("in use")

    a = start(progress_hotkey="Ctrl+Alt+J")
    db.set_state(a.ctx.conn, outlook_key.MOVED_KEY, "")
    a.ctx.settings.progress_hotkey = "Ctrl+Alt+J"
    with monkeypatch.context() as m:
        m.setattr(Settings, "save", fails)
        assert outlook_key.replace_old_keys(a.ctx) == ""
    assert not db.get_state(a.ctx.conn, outlook_key.MOVED_KEY)
    assert a.ctx.settings.progress_hotkey == "Ctrl+Alt+J"  # put back, so a later save can't replace them unsaid
    assert KEYS in outlook_key.replace_old_keys(a.ctx)


def test_settings_box_empty_is_off(start):
    a = start()
    view = a.browse.settings_view
    a.browse.set_view("settings")
    box = view.more_hotkeys["progress_hotkey"]
    assert box.text() == KEYS and "only while Outlook is in front" in view.hotkey_labels["progress_hotkey"]
    box.setText("")
    assert view.save() == ["progress_hotkey"] and a.ctx.settings.progress_hotkey == "off"
    view.load()
    assert box.text() == "" and view.save() == []
    with pytest.raises(SettingsProblem, match="already the hotkey"):
        check_values(a.ctx, {"hotkey": "Ctrl+Shift+Space", "progress_hotkey": KEYS, "invite_hotkey": KEYS})


# ---- the window's Enter (1630) ----
MODS = Qt.KeyboardModifier
OTHERS = [MODS.ShiftModifier, MODS.AltModifier, MODS.ControlModifier | MODS.ShiftModifier, MODS.ControlModifier | MODS.AltModifier,
          MODS.AltModifier | MODS.ShiftModifier, MODS.ControlModifier | MODS.AltModifier | MODS.ShiftModifier, MODS.MetaModifier]


@pytest.mark.parametrize("where", ["line", "enter", "who", "cancel", "state_box"])
def test_enter_with_any_other_key_does_nothing_in_the_window(start, monkeypatch, where):
    a = start()
    a.wheels.log_progress("T000012", with_email=False)
    lp = a.wheels._log_progress
    did = []
    monkeypatch.setattr(lp, "submit", lambda: did.append("submit"))
    monkeypatch.setattr(lp, "log_then_next", lambda: did.append("next"))
    lp.line.setText("Rang the crane firm")
    lp.activateWindow()
    assert QTest.qWaitForWindowActive(lp)
    widget = getattr(lp, where)
    widget.setFocus()
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        for mods in OTHERS:
            QTest.keyClick(widget, key, mods)
            QApplication.sendEvent(lp, QKeyEvent(QEvent.Type.KeyPress, key, mods))
    assert did == [] and lp.isVisible() and lp.people == []
    lp.hide()


def test_a_plain_enter_and_ctrl_enter_still_act(start, monkeypatch):
    a = start()
    a.wheels.log_progress("T000012", with_email=False)
    lp = a.wheels._log_progress
    did = []
    monkeypatch.setattr(lp, "submit", lambda: did.append("submit"))
    for mods in (MODS.NoModifier, MODS.KeypadModifier):
        lp.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Enter, mods))
    assert did == ["submit", "submit"]
    lp.hide()


# ---- the wheel and the palette open on a task (1631) ----
def test_the_wheels_log_progress_never_asks_outlook(start, monkeypatch):
    def asked(*a, **k):
        raise AssertionError("Outlook was asked")

    a = start()
    monkeypatch.setattr(outlook, "front_draft", asked)
    monkeypatch.setattr(outlook, "outlook_window_open", asked)
    REGISTRY["progress.log"].run(a, {})
    lp = a.wheels._log_progress
    assert lp.isVisible() and lp.draft is None and lp.enter.text() == "Log"
    assert "email you're writing" not in REGISTRY["progress.log"].spec.title
    assert "progress.log" in wheels_config.DEFAULT_TEXT
    lp.picker.hide()
    lp.hide()
