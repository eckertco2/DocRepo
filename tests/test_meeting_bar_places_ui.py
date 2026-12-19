"""A meeting's bar where the meeting is open, offscreen (release 5.292, the small fixes; the design workspace's
``docs/mods/meeting-guide-plan.md``, MG14 and MG16): in the work window above the status card, for the meeting itself and
for a meeting read in the middle; in the Today side panel's detail; found again when a window comes back to the front,
with nothing else drawn; and a step that can't be found shown as a caution bar. The made-up debrief only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sqlite3  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QEnterEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget  # noqa: E402

from docrepo import capacity, edits, hotkey, meeting_steps, prompts, tagged  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import meeting_bar, meeting_confirm, task_open, today_panel, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_meeting_steps import AT, NORMALIZE, RECORD, World, debrief  # noqa: E402

NOW = datetime(2026, 12, 15, 10, 0)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def world(sample_root, tmp_path) -> World:
    conn, root, fs = sample_root
    folder = tmp_path / "Copilot"
    folder.mkdir()
    w = World(conn, root, fs, folder)
    tagged.add_label(conn, "V-110", AT, "Isolation valve", aliases=["V110"])
    w.meeting = debrief(w)
    return w


@pytest.fixture
def w(qapp, sample_root, tmp_path):
    w = world(sample_root, tmp_path)
    w.ctx = AppContext(w.conn, w.root, w.fs, w.settings, notify=lambda t, m: None, now=lambda: NOW)
    w.capture = CaptureWindow(w.ctx)
    w.browse = BrowseWindow(w.ctx, w.capture)
    w.browse.confirm = lambda title, text: True
    w.browse.show_browse()
    w.browse.resize(1500, 900)
    meeting_bar._FOUND.clear()
    yield w
    win = meeting_confirm.confirm_of(w.browse)
    if win is not None:
        win.done = True
        win.close()
        win.deleteLater()
    for each in list(w.browse.work_windows.values()):
        each.close()
    w.browse.meetings_timer.stop()
    w.capture._draft_timer.stop()
    w.capture.hide()
    w.capture.deleteLater()
    w.browse.hide()
    w.browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def opened(w, task_id: str) -> work_window.WorkWindow:
    win = work_window.open_work_window(w.browse, task_id)
    settle()
    return win


def come_back(window: QWidget) -> None:
    """The window becoming the active one, as Windows tells Qt (offscreen Qt has no active window of its own)."""
    window.isActiveWindow = lambda: True
    QApplication.sendEvent(window, QEvent(QEvent.Type.ActivationChange))
    settle()


def page(w):
    w.browse.select("task", w.meeting)
    settle()
    return w.browse.task_pane.header.bar


# ---- the work window (MG14) ----
def test_the_meetings_work_window_shows_its_bar_above_the_status_card_and_confirm_opens_its_window(w):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w, w.meeting)
    ws = win.workspace
    bar = ws.bar_slot.bar
    assert bar is not None and ws.bar_slot.isVisibleTo(ws) and bar.head.text() == "Speaker map ready"
    inner = ws.pane.widget().layout()
    assert inner.indexOf(ws.bar_slot) == inner.indexOf(ws.pane.card_slot) - 1  # just above the status card
    assert ws.bar_slot.task_id == w.meeting and ws.bar_slot.stamp == meeting_bar._FOUND[w.meeting][0]
    bar.buttons["Confirm"].click()
    confirm = meeting_confirm.confirm_of(w.browse)
    assert confirm is not None and confirm.isVisible()


def test_a_meeting_read_in_the_middle_shows_its_bar_and_another_task_none(w):
    w.drop("normalize.json", NORMALIZE)
    other = next(t.id for t in Model(w.conn).tasks.values() if not t.meeting and not t.discarded and t.state != "Closed")
    win = opened(w, other)
    ws = win.workspace
    assert ws.bar_slot.bar is None and not ws.bar_slot.isVisibleTo(ws)  # a task that isn't a meeting has no bar
    ws.on_link(f"wsmeet:{w.meeting}")
    settle()
    assert ws.meeting == w.meeting
    assert ws.bar_slot.bar is not None and ws.bar_slot.bar.head.text() == "Speaker map ready"
    ws.pick(other)  # back to the task's own notes: no meeting in view, no bar
    settle()
    assert ws.meeting == "" and ws.bar_slot.bar is None and not ws.bar_slot.isVisibleTo(ws)


# ---- the side panel's detail (MG14) ----
@pytest.fixture
def app(qapp, sample_root, tmp_path, monkeypatch):
    w = world(sample_root, tmp_path)
    w.drop("normalize.json", NORMALIZE)
    capacity.rebuild_all(w.conn, NOW.date(), w.settings)
    prompts.write_defaults(w.fs, w.root)
    edits.add_to_today(w.conn, w.root, w.fs, w.meeting, "", NOW)
    ctx = AppContext(w.conn, w.root, w.fs, w.settings, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    meeting_bar._FOUND.clear()
    a = CaptureApp(qapp, ctx)
    a.world = w
    yield a
    for win in list(a.browse.work_windows.values()):
        win.close()
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.preview.hide()
        a.panel.deleteLater()
    for each in (a.wheels.window, a.window, a.browse):
        each.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)


def test_the_side_panels_detail_shows_the_bar_and_its_buttons_take_no_keyboard(app):
    meeting = app.world.meeting
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    panel.refresh()
    panel.open_detail(next(r for r in panel.rows if r.task_id == meeting).item_id)
    panel.place_window(animate=False)
    settle()
    pane = panel.side.pane
    bar = pane.header.bar
    assert pane.task_id == meeting and bar is not None and bar.head.text() == "Speaker map ready"
    assert pane.header.bar_slot.isVisibleTo(pane)
    assert list(bar.buttons) == ["Confirm"]
    assert all(b.focusPolicy() == Qt.FocusPolicy.NoFocus for b in bar.buttons.values())  # the panel's keys stay its own
    assert pane.header.bar_slot in meeting_bar.slots(app.browse)


# ---- coming back (MG16) ----
def test_a_file_landing_while_away_shows_on_coming_back_with_nothing_else_drawn(w, monkeypatch):
    assert page(w) is None
    pane = w.browse.task_pane
    doc = pane.notes.document()
    drawn: list[str] = []
    monkeypatch.setattr(pane, "show_parts", lambda *a, **k: drawn.append("parts"))
    monkeypatch.setattr(w.browse, "load_notes", lambda *a, **k: drawn.append("notes"))
    w.drop("normalize.json", NORMALIZE)
    come_back(w.browse)
    bar = pane.header.bar
    assert bar is not None and bar.head.text() == "Speaker map ready" and pane.header.bar_slot.isVisibleTo(pane)
    assert drawn == [] and pane.notes.document() is doc  # the page and the notes as they were
    stamp = meeting_bar._stamp(w.browse, w.meeting)
    assert meeting_bar._FOUND[w.meeting][0] == stamp == pane.header.bar_slot.stamp
    assert meeting_bar.recheck(w.browse) == []  # nothing changed since: nothing filled again


def test_the_work_window_coming_back_finds_its_bar_again(w, monkeypatch):
    win = opened(w, w.meeting)
    ws = win.workspace
    assert ws.bar_slot.bar is None
    drawn: list[str] = []
    monkeypatch.setattr(ws, "render", lambda *a, **k: drawn.append("render"))
    monkeypatch.setattr(ws, "_draw_middle", lambda *a, **k: drawn.append("middle"))
    monkeypatch.setattr(ws.pane.notes, "set_page", lambda *a, **k: drawn.append("notes"))
    w.drop("normalize.json", NORMALIZE)
    come_back(win)
    assert ws.bar_slot.bar is not None and ws.bar_slot.bar.head.text() == "Speaker map ready"
    assert drawn == []  # only the bar: not the window, its middle or its notes
    assert ws.bar_slot.stamp == meeting_bar._FOUND[w.meeting][0]


def test_the_side_panel_coming_back_finds_its_bar_again(app):
    """The Today panel is a window of its own, and a click on it takes no keyboard: the pointer coming onto it, or its
    becoming active, finds its detail's bar again (the reviewer's finding: neither the browse window's nor a work
    window's coming back reaches it)."""
    w = app.world
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    panel.refresh()
    panel.open_detail(next(r for r in panel.rows if r.task_id == w.meeting).item_id)
    panel.place_window(animate=False)
    settle()
    header = panel.side.pane.header
    assert header.bar is not None
    (w.folder / f"{w.meeting}-normalize.json").unlink()
    come_back(panel)
    assert header.bar is None and not header.bar_slot.isVisibleTo(panel.side.pane)
    w.drop("normalize.json", NORMALIZE)
    panel.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    settle()
    assert header.bar is not None and header.bar.head.text() == "Speaker map ready"


def test_the_bars_words_are_said_in_the_window_it_was_pressed_in(w, monkeypatch):
    """Read it and Keep say what they did in the work window they were pressed in, on its own line, never on the browse
    window, which may be hidden in the tray (the reviewer's finding; decision 1006)."""
    w.drop("record.md", RECORD)
    win = opened(w, w.meeting)
    bar = win.workspace.bar_slot.bar
    assert bar is not None and bar.step.kind == meeting_steps.KEEP and "Read it" in bar.buttons
    browse_said: list[str] = []
    monkeypatch.setattr(w.browse, "say", lambda text, error=False: browse_said.append(text))
    (w.folder / f"{w.meeting}-record.md").unlink()
    bar.buttons["Read it"].click()
    settle()
    assert win.toast.label.text() == "meeting-reconcile's record isn't in Copilot's folder any more."
    assert browse_said == []


def test_a_step_that_couldnt_be_found_is_tried_again_and_coming_back_is_quiet_once_docs_db_is_shut(w, monkeypatch):
    """A failure isn't kept: the next look finds the step (the reviewer's finding). And coming back to a window as
    DocRepo closes, docs.db shut, never raises from Qt's event (the whole Qt suite's finding)."""
    real = meeting_steps.waiting

    def broken(*_a, **_k):
        raise RuntimeError("made up")
    monkeypatch.setattr(meeting_steps, "waiting", broken)
    w.drop("normalize.json", NORMALIZE)
    assert page(w).step.kind == meeting_steps.ERROR
    monkeypatch.setattr(meeting_steps, "waiting", real)
    assert meeting_bar.step_for(w.browse, w.meeting).title == "Speaker map ready"  # tried again, files unchanged

    def shut():
        raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
    monkeypatch.setattr(w.browse, "model", shut)
    come_back(w.browse)  # nothing raised
    assert meeting_bar.recheck(w.browse) == []


# ---- a failure shown (MG16) ----
def test_a_step_that_cant_be_found_is_a_caution_bar_with_no_button_and_a_log_line(w, monkeypatch, caplog):
    def broken(*_a, **_k):
        raise RuntimeError("made up")
    monkeypatch.setattr(meeting_steps, "waiting", broken)
    w.drop("normalize.json", NORMALIZE)
    with caplog.at_level("ERROR", logger="docrepo.ui.meeting_bar"):
        bar = page(w)
    assert bar is not None and bar.property("tone") == "caution" and bar.buttons == {}
    assert bar.step.kind == meeting_steps.ERROR and not bar.step.usable
    assert bar.head.text() == "This meeting's files couldn't be read"
    assert bar.line.text() == "DocRepo's log says why. The rest of the page is as it was."
    assert bar.codes.text() == "RuntimeError" and bar.codes.isVisibleTo(bar)
    assert f"the meeting bar's step for {w.meeting} couldn't be found" in caplog.text
