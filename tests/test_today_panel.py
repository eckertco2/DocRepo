"""The Today side panel (release 5.43): its rules, without Qt, and the panel, driven offscreen over the sample data. Since
release 5.106, its width at rest, dragged and kept, and drops on its tasks."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QEnterEvent, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, current, db, edits, hotkey, panel_rules, prompts, wheels_config as wc  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.lists import reminders_due  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.panel_rules import Hover, Monitor, Place, Rect  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui import today_panel  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import today as today_list  # noqa: E402
from docrepo.ui.drop_target import DropRead, Dropped  # noqa: E402
from docrepo.views import due_cell, today_due_entries, today_groups  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)


# ---- hovering (decision 219) ----
def test_it_widens_after_resting_on_it():
    h = Hover(400, 1500)
    h.pointer_in(0)
    assert not h.tick(399)
    assert h.tick(400)


def test_one_crossing_on_its_way_past_does_nothing():
    h = Hover(400, 1500)
    h.pointer_in(0, (10, 10))
    h.pointer_moved(200, (40, 10))
    assert not h.tick(420)
    h.pointer_out(450)
    assert not h.tick(2000)


def test_a_little_drift_still_counts_as_resting():
    h = Hover(400, 1500)
    h.pointer_in(0, (10, 10))
    h.pointer_moved(200, (12, 11))
    assert h.tick(400)


def test_an_inner_edge_waits_longer():
    h = Hover(400, 1500)
    h.pointer_in(0)
    assert not h.tick(500, hover_ms=700)
    assert h.tick(700, hover_ms=700)


def test_it_contracts_after_the_pointer_leaves():
    h = Hover(400, 1500)
    h.pointer_in(0)
    h.tick(400)
    h.pointer_out(1000)
    assert h.tick(2499)
    assert not h.tick(2500)


def test_never_while_the_pointer_is_on_it():
    h = Hover(400, 1500)
    h.pointer_in(0)
    h.tick(400)
    assert h.tick(99999)


@pytest.mark.parametrize("what", ["typing in the box", "a menu", "a task's detail"])
def test_never_while_something_holds_it(what):
    h = Hover(400, 1500)
    h.pointer_in(0)
    h.tick(400)
    h.pointer_out(1000)
    assert h.tick(90000, holding=True), what
    assert not h.tick(90000)


def test_coming_back_stops_the_contraction():
    h = Hover(400, 1500)
    h.pointer_in(0)
    h.tick(400)
    h.pointer_out(1000)
    h.pointer_in(1500)
    assert h.tick(9000)


def test_hover_can_be_turned_off_and_a_click_widens_it():
    h = Hover(400, 1500, enabled=False)
    h.pointer_in(0)
    assert not h.tick(9000)
    h.open_wide()
    assert h.tick(9001)


def test_esc_contracts_under_a_resting_pointer_and_stays_narrow():
    """A pointer on the panel never stops Esc from working."""
    h = Hover(400, 1500)
    h.pointer_in(0)
    h.tick(400)
    h.contract()
    assert not h.tick(9000)
    h.pointer_out(9001)
    h.pointer_in(9002)
    assert h.tick(9402)


def test_the_timer_is_needed_only_while_something_can_change():
    h = Hover(400, 1500)
    assert not h.waiting()
    h.pointer_in(0)
    assert h.waiting()
    h.tick(400)
    assert not h.waiting()
    h.pointer_out(500)
    assert h.waiting() and not h.waiting(holding=True)


# ---- where it goes (decision 222) ----
MAIN, SECOND = Rect(0, 0, 1920, 1080), Rect(1920, 0, 1920, 1080)


@pytest.mark.parametrize(("x", "monitor", "side"), [(100, MAIN, "left"), (959, MAIN, "left"), (961, MAIN, "right"), (2000, SECOND, "left"), (3800, SECOND, "right")])
def test_a_drop_snaps_to_the_nearer_side_of_the_monitor_its_on(x, monitor, side):
    assert panel_rules.snap_side(x, monitor) == side


def test_where_each_side_is():
    assert panel_rules.edge_x("left", SECOND, 180) == 1920
    assert panel_rules.edge_x("right", SECOND, 180) == 3840 - 180


def test_an_inner_edge_is_one_that_meets_another_monitor():
    both = [MAIN, SECOND]
    assert panel_rules.is_inner_edge("right", MAIN, both) and panel_rules.is_inner_edge("left", SECOND, both)
    assert not panel_rules.is_inner_edge("left", MAIN, both) and not panel_rules.is_inner_edge("right", SECOND, both)
    assert not panel_rules.is_inner_edge("right", MAIN, [MAIN])
    above = Rect(1920, -2000, 1920, 1080)  # touching the same line, but not beside it
    assert not panel_rules.is_inner_edge("right", MAIN, [MAIN, above])


def test_next_monitor_goes_round():
    assert panel_rules.next_monitor(0, 2) == 1 and panel_rules.next_monitor(1, 2) == 0 and panel_rules.next_monitor(0, 0) == 0


A, B, C = Monitor("DISPLAY1", "S1", 1920, 1080), Monitor("DISPLAY2", "S2", 2560, 1440), Monitor("DISPLAY1", "S3", 1920, 1080)


def test_finding_a_saved_monitor():
    assert panel_rules.find_monitor(B, [A, B]) == 1
    assert panel_rules.find_monitor(Monitor("DISPLAY9", "S2", 2560, 1440), [A, B]) == 1  # its serial number, on another port
    assert panel_rules.find_monitor(Monitor("DISPLAY2", "", 2560, 1440), [A, B]) == 1  # no serial number: name and size
    assert panel_rules.find_monitor(C, [A, B]) is None or panel_rules.find_monitor(C, [A, B]) == 0
    assert panel_rules.find_monitor(Monitor("GONE", "S9", 1, 1), [A, B]) is None
    assert panel_rules.find_monitor(Monitor(), [A, B]) is None


def test_two_monitors_with_one_name_are_told_apart():
    assert panel_rules.find_monitor(C, [A, C]) == 1


def test_a_place_reads_what_it_wrote_and_survives_rubbish():
    place = Place("right", 40, B)
    assert Place.from_json(place.to_json()) == place
    assert Place.from_json("nonsense") == Place()
    assert Place.from_json({"side": "top", "top": "x"}) == Place()


def test_full_screen_means_filling_the_monitor():
    assert panel_rules.covers(Rect(0, 0, 1920, 1080), MAIN)
    assert panel_rules.covers(Rect(-8, -8, 1936, 1096), MAIN)
    assert not panel_rules.covers(Rect(0, 0, 1920, 1040), MAIN)  # maximized: it stops at the taskbar
    assert not panel_rules.covers(Rect(1920, 0, 1920, 1080), MAIN)  # full screen on the other monitor


# ---- the panel ----
@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def app(qapp, data_root, fs, monkeypatch):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, settings, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    a = CaptureApp(qapp, ctx)
    yield a
    for win in list(a.browse.work_windows.values()):
        win.close()  # its notes saved
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


@pytest.fixture(autouse=True)
def nothing_full_screen(monkeypatch):
    """The window in front on this computer's own desktop is no part of these tests."""
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])


@pytest.fixture
def panel(app):
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    assert panel.isVisible()
    return panel


def put_on_today(app, task="T000008"):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, task, "", NOW)
    app.browse.refresh(render=False)


def note_on_today(app, text="Sign the sheets"):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, None, text, NOW)
    app.browse.refresh(render=False)


def panel_task(app, item_id):
    return next(a.subject for a in Model(app.ctx.conn).agenda if a.id == item_id)


def key(panel, k):
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))


def test_the_row_source_is_the_today_views(app, panel):
    """One list, not two: the rows are today_groups' items, and Due in the next 7 days is the same entries."""
    m = Model(app.ctx.conn)
    expected = [a.id for _, items in today_groups(m, NOW.date()) for a in items]
    assert [r.item_id for r in panel.rows] == expected


def test_the_today_view_draws_the_same_due_rows_as_before(app):
    """The row source moved behind one function: the Today view shows what it showed."""
    from docrepo.lists import key_dates_due
    from docrepo.schedule import due_of
    from docrepo.views import due_this_week
    from datetime import date

    m, today = Model(app.ctx.conn), NOW.date()
    tasks = due_this_week(m, today, "P001", False)
    dues = key_dates_due(m, today, "P001", False)
    # Urgent ones first since release 5.97 (decision 386), then soonest first, a key date before a task on the same day.
    entries = sorted([*((not t.urgent, d.date if (d := due_of(t, today)) else date.max, 1, i, t) for i, t in enumerate(tasks)),
                      *((not d.task.urgent, d.day, 0, i, d) for i, d in enumerate(dues))], key=lambda e: e[:4])
    assert today_due_entries(m, today, "P001", False) == [e[4] for e in entries]
    app.show_browse("today")
    assert app.browse.view == "today"


def test_at_rest_it_is_narrow_and_says_the_count(app, panel):
    put_on_today(app)
    total = panel.count.property("total")
    assert total >= 1 and panel.count.text() == str(total)  # narrow, the number alone (release 5.189)
    assert panel.target_width() == 180
    assert not panel.box_row.isVisibleTo(panel)


def test_widened_it_shows_more(app, panel):
    put_on_today(app)
    panel.hover.open_wide()
    panel._update_state()
    assert panel.target_width() == 320
    assert panel.box_row.isVisibleTo(panel)
    # whole when widened; a task has no tick box since release 5.189 (decision 864): its circle is its state's menu
    assert panel.rows and (panel.rows[0].tile is None or not panel.rows[0].tile.compact)


def test_widths_come_from_the_config(app, panel, data_root, fs):
    fs.write_text(data_root / wc.CONFIG_FILE, wc.DEFAULT_TEXT.replace('"rest_width": 180', '"rest_width": 200'))
    assert app.wheels.reload()
    assert panel.target_width() == 200


def test_a_change_elsewhere_reaches_it(app, panel):
    before = len(panel.rows)
    put_on_today(app, "T000002")
    assert len(panel.rows) == before + 1


def test_a_tick_opens_log_progress_on_closed_and_esc_leaves_it(app, panel):
    """Release 5.166, decision 755: a tick on a task opens Log progress for it on Closed, the line empty; nothing changes
    until Enter, and Esc leaves the task as it was, on Today."""
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008").item_id
    panel.done(item)
    lp = app.wheels._log_progress
    assert lp.isVisible() and lp.task == "T000008" and lp.state_key == "Closed" and lp.line.text() == ""
    assert any(a.id == item for a in Model(app.ctx.conn).today_items()) and not app.window.isVisible()
    assert "Log progress is open" in panel.note_label.text()
    lp.hide()  # Esc
    m = Model(app.ctx.conn)
    assert any(a.id == item for a in m.today_items()) and m.task("T000008").state != "Closed"
    panel.done(item)
    lp.line.setText("Signed off")
    lp.submit()
    m = Model(app.ctx.conn)
    assert m.task("T000008").state == "Closed" and next(a for a in m.agenda if a.id == item).how == "Done"


def test_a_tick_can_log_it_as_done_for_today_and_still_open(app, panel):
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008").item_id
    panel.done(item)
    lp = app.wheels._log_progress
    lp.pick_state("In progress")
    lp.back.buttons["done"].click()
    lp.line.setText("Enough for today")
    lp.submit()
    m = Model(app.ctx.conn)
    assert m.task("T000008").state == "In progress" and next(a for a in m.agenda if a.id == item).how == "Done"


def test_a_closed_task_ticked_closes_as_before_with_undo(app, panel):
    """A task closed with its Today item left open, as closing left it before release 5.235 (decision 1038 closes the item
    with the task now): its tick still closes the item, with Undo."""
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008").item_id
    app.ctx.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-08' WHERE id = 'T000008'")
    app.ctx.conn.commit()
    panel.done(item)
    assert not any(a.id == item for a in Model(app.ctx.conn).today_items()) and app.window.isVisible()
    panel.note_undo.click()
    assert any(a.id == item for a in Model(app.ctx.conn).today_items())
    assert not app.window.isVisible() and "Back on Today." in panel.note_label.text()


def test_remove_in_the_panel_has_undo(app, panel):
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008").item_id
    panel.remove(item)
    assert not app.window.isVisible() and "taken off Today" in panel.note_label.text()
    panel.note_undo.click()
    assert any(a.id == item for a in Model(app.ctx.conn).today_items())


def test_a_note_ticked_is_just_done(app, panel):
    note_on_today(app)
    item = next(r for r in panel.rows if r.task_id is None).item_id
    panel.done(item)
    assert not app.window.isVisible() and not any(a.id == item for a in Model(app.ctx.conn).today_items())


def test_put_back_from_done_today(app, panel):
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008").item_id
    edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, item, "Done", NOW)  # as Log progress's Enter does
    db.set_state(app.ctx.conn, today_panel.DONE_OPEN_KEY, "1")
    panel.hover.open_wide()
    panel.refresh()
    back = next(b for w in panel.extras for b in w.findChildren(QPushButton) if b.text() == "Back on Today")
    back.click()
    assert any(a.id == item for a in Model(app.ctx.conn).today_items())
    # At the bottom since release 5.148 (decision 645), as a new item goes.
    assert panel.rows[-1].item_id == item and "Back on Today, at the bottom." in panel.note_label.text()


def test_remove_asks_nothing(app, panel):
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008")
    panel.remove(item.item_id)
    assert not any(a.id == item.item_id for a in Model(app.ctx.conn).today_items())
    assert not app.window.isVisible()  # no Update opens for Remove


def test_the_box_makes_a_quick_task_or_a_note(app, panel):
    panel.hover.open_wide()
    panel._update_state()
    panel.box.setText("Call the vendor")
    panel.add_from_box()
    assert any(r.title == "Call the vendor" for r in panel.rows) and panel.box.text() == ""
    panel._switch_kind()
    panel.box.setText("Sign the sheets")
    panel.add_from_box()
    note = next(r for r in panel.rows if r.title == "Sign the sheets")
    assert note.task_id is None


def test_clicking_an_item_shows_its_page_to_read(app, panel):
    """Since release 5.230 (decision 1015) the page is the task page, its notes to type in: ``detail_text`` reads it."""
    put_on_today(app)
    item = next(r for r in panel.rows if r.task_id == "T000008")
    panel.open_detail(item.item_id)
    assert panel.stack.currentIndex() == 1 and panel.target_width() == 420
    title = Model(app.ctx.conn).tasks["T000008"].title
    assert title in panel.detail_text()
    assert panel.detail_buttons["browse"].isVisibleTo(panel) and not panel.detail_buttons["make"].isVisibleTo(panel)
    assert panel._holding()
    panel.close_detail()
    assert panel.stack.currentIndex() == 0 and panel.target_width() == 320


def test_a_task_s_page_shows_its_change_lines(app, panel):
    """Release 5.150 (decision 654): a line whose operators did their work reads as its words and what it did, with 5.148's
    one list. Since release 5.230 (decision 1015) the detail is the task page, its notes as the page draws them: the words
    alone while it shows only the notes (release 5.201, decision 894), what it did too with Show what DocRepo added."""
    save_capture(app.ctx.conn, app.ctx.data_root, app.ctx.fs, app.ctx.settings,
                 CaptureDraft(content="Ask about the hire rate **agenda, Tom", task="T000008"), NOW)
    put_on_today(app)
    panel.open_detail(next(r for r in panel.rows if r.task_id == "T000008").item_id)
    shown = panel.detail_text()
    assert "Ask about the hire rate" in shown and "on Tom Becker's agenda" not in shown and "**agenda" not in shown
    app.browse.apply_show_added(True)
    shown = panel.detail_text()
    assert "Ask about the hire rate · on Tom Becker's agenda" in shown and "**agenda" not in shown


def test_a_note_shows_its_text_with_make_it_a_task(app, panel):
    note_on_today(app)
    item = next(r for r in panel.rows if r.title == "Sign the sheets")
    panel.open_detail(item.item_id)
    assert "Sign the sheets" in panel.detail_text()
    assert panel.detail_buttons["make"].isVisibleTo(panel) and not panel.detail_buttons["browse"].isVisibleTo(panel)
    panel._make_task()
    assert any(r.title == "Sign the sheets" and r.task_id for r in panel.rows)


def test_open_in_the_browse_tool(app, panel, monkeypatch):
    from docrepo.ui import task_open

    put_on_today(app)
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    panel.open_detail(next(r for r in panel.rows if r.task_id == "T000008").item_id)
    panel._open_detail_in_browse()
    assert _ws_open(app, "T000008")  # as Open a task in says: its work window (a window of its own since release 5.227)
    monkeypatch.setattr(task_open, "shift_held", lambda: True)  # Shift: its page, in the browse window
    panel.open_detail(next(r for r in panel.rows if r.task_id == "T000008").item_id)
    panel._open_detail_in_browse()
    assert app.browse.isVisible() and app.browse.sel == ("task", "T000008")


def test_the_keyboard(app, panel, monkeypatch):
    put_on_today(app)
    put_on_today(app, "T000002")
    panel.take_keyboard()
    assert panel.hover.wide and panel.cursor == 0
    key(panel, Qt.Key.Key_Down)
    assert panel.cursor == 1
    key(panel, Qt.Key.Key_Return)
    assert panel.stack.currentIndex() == 1
    key(panel, Qt.Key.Key_Escape)
    assert panel.stack.currentIndex() == 0 and panel.hover.wide
    second = panel.rows[1].item_id
    key(panel, Qt.Key.Key_Delete)
    assert not any(a.id == second for a in Model(app.ctx.conn).today_items())
    first = panel.rows[0].item_id
    panel.cursor = 0
    key(panel, Qt.Key.Key_Space)
    lp = app.wheels._log_progress  # Space ticks it: Log progress opens on Closed (release 5.166, decision 755)
    assert lp.isVisible() and lp.task == panel_task(app, first) and lp.state_key == "Closed"
    assert any(a.id == first for a in Model(app.ctx.conn).today_items())
    lp.hide()
    panel.hover.open_wide()
    key(panel, Qt.Key.Key_Escape)
    assert not panel.hover.wide


def test_the_toggle_and_the_hotkey(app, panel, monkeypatch):
    app.today_panel_action("toggle")
    assert not panel.isVisible() and db.get_state(app.ctx.conn, panel_rules.OPEN_KEY) == "0"
    app.today_panel_action("toggle")
    assert panel.isVisible() and db.get_state(app.ctx.conn, panel_rules.OPEN_KEY) == "1"
    taken = []
    monkeypatch.setattr(panel, "take_keyboard", lambda: taken.append(True))
    app.today_panel_action("hotkey")  # open but not active: the keyboard comes to it
    assert taken == [True] and panel.isVisible()
    monkeypatch.setattr(panel, "isActiveWindow", lambda: True)
    app.today_panel_action("hotkey")  # active: it closes
    assert not panel.isVisible()
    monkeypatch.undo()
    app.today_panel_action("hotkey")  # closed: it opens
    assert panel.isVisible()


def test_open_is_remembered_across_restarts(app, qapp, panel):
    assert db.get_state(app.ctx.conn, panel_rules.OPEN_KEY) == "1"


def test_it_comes_from_the_wheel_and_the_tray_and_the_palette(app):
    app.wheels.run("today.panel", {"do": "open"})
    assert app.panel.isVisible()
    app.wheels.run("today.panel", {"do": "close"})
    assert not app.panel.isVisible()
    palette = next(c for c in app.wheels.palette_commands() if c.label == "Execution wheel, right: Today panel")
    palette.run()
    assert app.panel.isVisible()


def test_its_hotkey_has_a_settings_box_and_no_default(app):
    assert ("today_panel_hotkey", "Open or close the Today side panel") in hotkey.HOTKEYS
    assert "today_panel_hotkey" not in hotkey.SUGGESTED and Settings().today_panel_hotkey == ""
    assert hotkey.HOTKEY_IDS["today_panel_hotkey"] in app.hotkey_actions


def test_nothing_in_it_stops_it_being_narrow(app, panel):
    """Its detail's buttons, its rows and its folded headings don't set its width: the settings do."""
    put_on_today(app)
    note_on_today(app, "A note with a very long line of text that goes on for quite a while and then some more")
    assert panel.minimumSizeHint().width() <= 180
    assert panel.geometry().width() == 180


def test_a_drop_snaps_and_remembers(app, panel):
    screen = QApplication.primaryScreen().geometry()
    panel.dropped(QPoint(screen.right() - 10, screen.y() + 200))
    assert panel.place_.side == "right"
    assert panel.geometry().right() >= screen.right() - 1
    stored = panel._read_place()
    assert stored.side == "right" and stored.monitor.name == QApplication.primaryScreen().name()
    panel.dropped(QPoint(screen.x() + 10, screen.y() + 200))
    assert panel.place_.side == "left" and panel.geometry().x() == QApplication.primaryScreen().availableGeometry().x()


def test_a_saved_monitor_thats_gone_goes_to_the_main_one(app, panel):
    panel.place_ = Place("left", 0, Monitor("GONE", "S9", 1, 1))
    assert panel._screen() is QApplication.primaryScreen()
    panel.place_window()
    assert panel.geometry().x() == QApplication.primaryScreen().availableGeometry().x()


def test_full_screen_hides_it_until_that_ends(app, panel, monkeypatch):
    covered = [True]
    monkeypatch.setattr(panel, "covered_now", lambda: covered[0])
    panel._check_full_screen()
    assert not panel.isVisible() and panel._hidden_for_full_screen
    covered[0] = False
    panel._check_full_screen()
    assert panel.isVisible()


def test_hiding_for_full_screen_can_be_turned_off(app, panel, monkeypatch, data_root, fs):
    fs.write_text(data_root / wc.CONFIG_FILE, wc.DEFAULT_TEXT.replace('"hide_on_full_screen": true', '"hide_on_full_screen": false'))
    assert app.wheels.reload()
    monkeypatch.setattr(panel, "covered_now", lambda: True)
    panel._check_full_screen()
    assert panel.isVisible()


def test_a_click_only_takes_the_keyboard_on_the_box():
    """Checked by name here; that Windows honours it is for the hand test."""
    from docrepo.ui import today_panel

    assert today_panel.MA_NOACTIVATE == 3 and today_panel.WM_MOUSEACTIVATE == 0x21 and today_panel.WS_EX_NOACTIVATE == 0x08000000


def test_folds_remember(app, panel):
    assert db.get_state(app.ctx.conn, "today_panel_due_open") in (None, "0")
    panel._fold_clicked = None
    fold = next(w for w in panel.extras if w.objectName() == "tpFold" and "Next 7 days" in w.text())
    fold.click()
    assert db.get_state(app.ctx.conn, "today_panel_due_open") == "1"


def _reminder_fold(panel):
    return next((w for w in panel.extras if w.objectName() == "tpFold" and "Reminders" in w.text()), None)


def _reminder_links(panel):
    """Each reminder's row, as the names of its links, while Due in the next 7 days stays folded."""
    return [[b.text() for b in w.findChildren(QPushButton)] for w in panel.extras if w.objectName() == "tpRow"]


def _click(panel, row, name):
    rows = [w for w in panel.extras if w.objectName() == "tpRow"]
    next(b for b in rows[row].findChildren(QPushButton) if b.text() == name).click()


def test_reminders_reach_the_panel_as_today_items(app, panel):
    """Release 5.116, decision 415: no Reminders fold; a reminder whose day has come puts its task on Today, marked as a
    reminder's. The app does it each minute, once it's past the reminder time."""
    due = reminders_due(Model(app.ctx.conn), NOW.date())
    assert len(due) == 2 and _reminder_fold(panel) is None
    app.reminders_to_today()
    rows = {r.task_id: r for r in panel.rows}
    assert {t.id for t in due} <= set(rows) and "reminder" in rows[due[0].id].subtitle.full
    assert _reminder_fold(panel) is None


def test_later_from_a_panel_row(app, panel, monkeypatch):
    """Release 5.116, decision 417: a task's row has Later, whose menu is the Today view's; what it did is said here. Since
    release 5.199 (decision 880) Later and Work on it are its links, in place of Later, Done and Remove."""
    put_on_today(app)
    row = next(r for r in panel.rows if r.task_id == "T000008")
    assert [b.accessibleName() for b in row.buttons.findChildren(QPushButton)] == ["Later", "Work on it"]
    monkeypatch.setattr(today_list, "show_menu", lambda menu, at: menu.actions()[0].trigger())  # Tomorrow
    row.later_clicked()
    m = Model(app.ctx.conn)
    assert "T000008" not in [a.subject for a in m.today_items()] and m.task("T000008").reminder == "2026-10-09"
    assert "off Today until Fri 9 Oct" in panel.note_label.text()
    panel.note_undo.click()
    assert "T000008" in [a.subject for a in Model(app.ctx.conn).today_items()]


def test_a_note_has_no_links(app, panel):
    """No Later on a note (decision 417); since release 5.199 (decision 881) no links at all: its circle ticks it, and Remove
    is on its menu and the Delete key."""
    note_on_today(app)
    row = next(r for r in panel.rows if r.task_id is None)
    assert row.buttons.findChildren(QPushButton) == []


# ---- a row's two lines (release 5.119, the owner's voice memo of 2026-11-11, decisions 440 to 443) ----
def _with_a_due(app) -> str:
    """A sample task with a date in its row, put on Today."""
    m = Model(app.ctx.conn)
    task = next(t.id for t in m.tasks.values() if not t.discarded and t.state != "Closed" and due_cell(t, NOW.date()) is not None)
    put_on_today(app, task)
    return task


def _wide(panel) -> None:
    panel.hover.open_wide()
    panel._update_state()
    QApplication.processEvents()


def test_a_task_is_its_tile_with_its_project_in_its_preview(app, panel):
    """Release 5.138 (the task tile plan's decision 576): a task's line is its tile (its circle, title, marks and days);
    widened, Today's Done box before it; at rest, the tile alone, without its ticks and marks. Since release 5.165
    (decision 772, amending 440) there's no second line, and the links are over the row. Its project was in its tooltip
    until release 5.200 (decision 887): its preview on hover has it now, and neither the row nor its tile has a tooltip of
    its own (``test_task_preview_ui.py``)."""
    task = _with_a_due(app)
    _wide(panel)
    row = next(r for r in panel.rows if r.task_id == task)
    assert row.tile is not None and row.tile.tile.task_id == task and not row.tile.compact
    assert not hasattr(row, "second") and row.buttons.parent() is row and not row.subtitle.isVisibleTo(row)
    assert not row.tick.isVisibleTo(row) and row.tile.toolTip() == "" and row.toolTip() == ""  # no tick box (5.189)
    assert row.preview_task == task
    panel.hover.contract()
    panel._update_state()
    assert not row.tick.isVisibleTo(row) and row.tile.compact


def test_a_row_keeps_one_height_at_rest_widened_and_under_the_pointer(app, panel):
    """Decision 772: one line in all three, the links drawn over its right-hand end, outside the layout."""
    task = _with_a_due(app)
    row = next(r for r in panel.rows if r.task_id == task)
    QApplication.processEvents()
    rest = row.sizeHint().height()
    _wide(panel)
    QApplication.processEvents()
    wide = row.sizeHint().height()
    QApplication.sendEvent(row, QEnterEvent(QPointF(2, 2), QPointF(2, 2), QPointF(2, 2)))
    QApplication.processEvents()
    hovered = row.sizeHint().height()
    assert rest == wide == hovered and row.buttons.isVisibleTo(row)
    assert row.buttons.geometry().right() <= row.width() and row.buttons.geometry().height() <= row.height()


def test_a_band_head_is_a_dot_a_name_and_a_count_at_rest(app, panel):
    """Release 5.189 (decision 864, in place of 772's thin rule): a band's head is a dot, its name in sentence case and its
    count, at rest as well as widened; since release 5.340 (decision 1662) at the top of its zone, 26 px high under the room
    between two zones."""
    put_on_today(app)
    panel.hover.contract()
    panel.refresh()
    band = next(h for h in panel.heads if h.count)
    tokens = today_panel.tokens
    assert band.isVisibleTo(panel) and band.height() == tokens.SIZE["today_head"] + today_panel.ZONE_TOP
    assert band.ground_rect().height() == tokens.SIZE["today_head"] and band.ground_rect().top() == today_panel.ZONE_TOP
    assert band.text() == f"{band.name} {band.count}" and band.name in ("Critical", "High", "Medium", "Not ranked", "Parking lot")


def test_the_state_is_the_tiles_circle_and_the_date_its_number(app, panel):
    """Decision 441 kept, 442 changed by 5.138's 568: the state is the tile's circle, the date its number of days, its whole
    dates in its tooltip; the hover's links come over the row's right-hand end (release 5.165, decision 772)."""
    from docrepo import task_tile

    task = _with_a_due(app)
    _wide(panel)
    t = Model(app.ctx.conn).task(task)
    row = next(r for r in panel.rows if r.task_id == task)
    assert row.tile.tile.state == t.state and row.tile.tile.days == task_tile.days(t, NOW.date())
    assert not row.due.text()  # a task's days are on its tile
    QApplication.sendEvent(row, QEnterEvent(QPointF(2, 2), QPointF(2, 2), QPointF(2, 2)))
    assert row.buttons.isVisibleTo(row)
    QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))
    assert not row.buttons.isVisibleTo(row)


def test_a_note_s_row_shows_nothing_under_the_pointer(app, panel):
    """Release 5.199 (decision 881, in place of 772's links over a note's row): no bar, at rest, under the pointer or as the
    keyboard's row."""
    note_on_today(app)
    _wide(panel)
    row = next(r for r in panel.rows if r.task_id is None)
    assert row.tile is None and not row.buttons.isVisibleTo(row)
    QApplication.sendEvent(row, QEnterEvent(QPointF(2, 2), QPointF(2, 2), QPointF(2, 2)))
    assert not row.buttons.isVisibleTo(row)
    panel._move_cursor(panel.rows.index(row))
    assert not row.buttons.isVisibleTo(row) and row.tick.isVisibleTo(row)  # its circle still ticks it


def test_overdue_and_next_7_days_are_two_groups_of_tiles(app, panel):
    """Release 5.340 (decision 1665, amending 443): each task its tile, with its days, no priority down its edge; Overdue
    opens as Next 7 days does until it's clicked, then keeps its own."""
    tasks_ = app.ctx.conn
    tasks_.execute("UPDATE tasks SET due = '2026-10-01', reminder = NULL WHERE id = 'T000012'")
    tasks_.commit()
    put_on_today(app)
    app.ctx.keep_state(today_panel.DUE_OPEN_KEY, "1")
    panel.refresh()
    _wide(panel)
    folds = [w for w in panel.extras if w.objectName() == "tpFold"]
    assert folds[0].text() == "Overdue · 1" and folds[0].property("late") and folds[1].text().startswith("Next 7 days · ")
    rows = [w for w in panel.extras if isinstance(w, today_panel._DueRow)]
    assert rows[0].task_id == "T000012" and rows[0].tile.tile.days and not rows[0].edge
    assert [b.accessibleName() for b in rows[0].buttons.findChildren(QPushButton)] == ["Add to Today", "Later"]
    assert rows[0].sizeHint().height() == panel.rows[0].sizeHint().height()  # the same size as Today's
    folds[0].click()
    assert app.ctx.conn.execute("SELECT value FROM app_state WHERE key = ?", (today_panel.OVERDUE_OPEN_KEY,)).fetchone()[0] == "0"
    folds = [w for w in panel.extras if w.objectName() == "tpFold"]
    assert panel.extras.index(folds[1]) == panel.extras.index(folds[0]) + 1  # Overdue shut, Next 7 days still open
    assert db.get_state(app.ctx.conn, today_panel.DUE_OPEN_KEY) == "1"


# ---- the width at rest (release 5.106, decision 406) ----
def test_dragging_the_inner_edge_follows_the_side_and_stays_in_bounds():
    least = panel_rules.MIN_REST_WIDTH
    assert panel_rules.dragged_width("left", 180, -50, 320) == 130  # on the left, the inner edge is the right one
    assert panel_rules.dragged_width("right", 180, -50, 320) == 230  # on the right, dragging left widens it
    assert panel_rules.dragged_width("left", 180, -500, 320) == least
    assert panel_rules.dragged_width("right", 180, -500, 320) == 320  # never wider than it widens to on hover
    assert panel_rules.dragged_width("left", 180, 0, 60) == least  # a hover width under the least doesn't squeeze it


def test_the_width_at_rest_is_the_kept_one_or_the_configs():
    assert panel_rules.rest_width(None, 180, 320) == 180
    assert panel_rules.rest_width("", 180, 320) == 180  # reset
    assert panel_rules.rest_width("rubbish", 180, 320) == 180
    assert panel_rules.rest_width("120", 180, 320) == 120
    assert panel_rules.rest_width("40", 180, 320) == panel_rules.MIN_REST_WIDTH
    assert panel_rules.rest_width("900", 180, 320) == 320


def test_the_grip_is_on_the_inner_edge_at_rest_and_widened(app, panel):
    put_on_today(app)
    assert panel.place_.side == "left" and panel.grip.isVisibleTo(panel)
    assert panel.grip.geometry().right() == panel.width() - 1 and panel.grip.geometry().top() == panel.top.height()
    screen = QApplication.primaryScreen().geometry()
    panel.dropped(QPoint(screen.right() - 10, screen.y() + 200))  # moved to the right side: the grip goes to its left edge
    assert panel.place_.side == "right" and panel.grip.geometry().x() == 0
    panel.hover.open_wide()
    panel._update_state()
    assert panel.grip.isVisibleTo(panel)  # widened too since release 5.154, for the width widened (decision 694)
    panel.hover.contract()
    panel._update_state()
    assert panel.grip.isVisibleTo(panel)
    panel.open_detail(panel.rows[0].item_id)  # not with a task's page showing
    assert not panel.grip.isVisibleTo(panel)


def test_dragging_the_grip_sets_the_width_at_rest_and_its_kept(app, panel):
    put_on_today(app)
    panel.size_rest(180, -500)
    assert panel.geometry().width() == panel_rules.MIN_REST_WIDTH  # nothing in it holds it wider, not even the count
    panel.size_rest(180, -60)
    assert panel.target_width() == 120 and panel.geometry().width() == 120
    assert panel.geometry().x() == QApplication.primaryScreen().availableGeometry().x()  # still against its edge
    panel.keep_rest()
    assert db.get_state(app.ctx.conn, panel_rules.REST_WIDTH_KEY) == "120"
    again = today_panel.TodayPanel(app.ctx, app.browse, app.wheels)  # as after a restart
    try:
        assert again.target_width() == 120
    finally:
        again.drop_cover.release()
        again.deleteLater()
    panel.hover.open_wide()
    panel._update_state()
    assert panel.target_width() == 320  # it widens on hover as before
    panel.hover.contract()
    panel.reset_rest()
    assert panel.target_width() == 180 and not db.get_state(app.ctx.conn, panel_rules.REST_WIDTH_KEY)


def test_the_pointer_on_the_grip_doesnt_widen_it(app, panel):
    clock = [0]
    panel.clock = lambda: clock[0]
    panel.hover.pointer_in(0)
    panel.on_grip(True)
    clock[0] = 5000
    panel._hover_tick()
    assert not panel.hover.wide


def test_a_width_at_rest_from_the_config_still_counts_until_one_is_dragged(app, panel, data_root, fs):
    fs.write_text(data_root / wc.CONFIG_FILE, wc.DEFAULT_TEXT.replace('"rest_width": 180', '"rest_width": 150'))
    assert app.wheels.reload()
    assert panel.target_width() == 150
    panel.size_rest(150, 20)
    assert panel.target_width() == 170


# ---- drops on a task (release 5.106, decisions 407 and 408) ----
def _dropped_file(tmp_path, name="Pump curve.txt"):
    folder = tmp_path / "Inbox"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text("Made up for the test", encoding="utf-8")
    return path


def _files(path):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    return mime


def _at(panel, row):
    return row.mapTo(panel, row.rect().center())


def _drag(panel, mime, at: QPoint, drop: bool = True):
    """A drag of ``mime`` coming over the panel, moving to ``at``, and dropped there."""
    buttons, keys, copy = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, Qt.DropAction.CopyAction
    enter = QDragEnterEvent(QPoint(2, 2), copy, mime, buttons, keys)
    QApplication.sendEvent(panel, enter)
    QApplication.processEvents()
    move = QDragMoveEvent(at, copy, mime, buttons, keys)
    QApplication.sendEvent(panel, move)
    if not drop:
        return enter, move, None
    dropped = QDropEvent(QPointF(at), copy, mime, buttons, keys)
    QApplication.sendEvent(panel, dropped)
    QApplication.processEvents()
    return enter, move, dropped


def test_the_tasks_are_the_drop_targets_and_a_note_isnt(app, panel):
    put_on_today(app)
    note_on_today(app)
    panel.drag_in()
    targets = panel.drop_targets()
    assert [w.task_id for w in targets if w in panel.rows] == [r.task_id for r in panel.rows if r.task_id]
    assert all(w.task_id for w in targets) and any(r.task_id is None for r in panel.rows)
    panel.drag_over()


def test_a_file_dropped_on_a_task_opens_an_update_with_it(app, panel, tmp_path):
    put_on_today(app)
    path = _dropped_file(tmp_path)
    mime = _files(path)
    enter = QDragEnterEvent(QPoint(2, 2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(panel, enter)
    assert enter.isAccepted() and panel.hover.wide and panel.target_width() == 320  # it widens, so the tasks can be read
    QApplication.processEvents()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    _enter, move, dropped = _drag(panel, mime, _at(panel, row))
    assert move.isAccepted() and dropped.isAccepted()
    w = app.window
    assert w.isVisible() and w.task == "T000008" and w.types == {"update"}
    assert [e.row.path for e in w.files] == [str(path)] and w.files[0].src == "dropped"
    assert not panel._dragging and panel._drop_at is None


def test_the_row_under_a_drag_is_marked(app, panel, tmp_path):
    put_on_today(app)
    mime = _files(_dropped_file(tmp_path))
    QApplication.sendEvent(panel, QDragEnterEvent(QPoint(2, 2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                                  Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    _drag(panel, mime, _at(panel, row), drop=False)
    assert panel._drop_at is row and row.property("drop") is True
    QApplication.sendEvent(panel, QDragLeaveEvent())
    assert row.property("drop") is False and not panel._dragging


def test_a_drop_on_a_note_or_off_the_tasks_is_refused(app, panel, tmp_path):
    put_on_today(app)
    note_on_today(app)
    mime = _files(_dropped_file(tmp_path))
    QApplication.sendEvent(panel, QDragEnterEvent(QPoint(2, 2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                                  Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    note = next(r for r in panel.rows if r.task_id is None)
    _enter, move, dropped = _drag(panel, mime, _at(panel, note))
    assert not move.isAccepted() and not dropped.isAccepted()
    _enter, move, dropped = _drag(panel, mime, QPoint(panel.width() // 2, 2))  # on the top line
    assert not move.isAccepted() and not dropped.isAccepted()
    assert not app.window.isVisible()


def test_a_drag_closes_a_task_page_to_show_the_list(app, panel):
    put_on_today(app)
    panel.open_detail(next(r for r in panel.rows if r.task_id == "T000008").item_id)
    assert panel.stack.currentIndex() == 1
    panel.drag_in()
    assert panel.stack.currentIndex() == 0 and panel.detail_id() is None
    panel.drag_over()


def test_a_web_link_dropped_on_a_task_is_added_as_a_link(app, panel):
    put_on_today(app)
    mime = QMimeData()
    mime.setUrls([QUrl("https://example.com/pump-curves")])
    QApplication.sendEvent(panel, QDragEnterEvent(QPoint(2, 2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                                  Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    _drag(panel, mime, _at(panel, row))
    assert app.window.task == "T000008" and app.window.types == {"update"}
    assert any("example.com/pump-curves" in (e.row.path or "") for e in app.window.files)


def test_a_drop_on_a_due_task_goes_to_it(app, panel, tmp_path):
    db.set_state(app.ctx.conn, today_panel.DUE_OPEN_KEY, "1")
    panel.refresh()
    panel.drag_in()
    QApplication.processEvents()
    due = [w for w in panel.drop_targets() if w not in panel.rows]
    assert due, "the sample has tasks due in the next 7 days"
    path = _dropped_file(tmp_path)
    _drag(panel, _files(path), _at(panel, due[0]))
    assert app.window.task == due[0].task_id and [e.row.path for e in app.window.files] == [str(path)]


class _Pointer:
    """Where the cover asks the pointer is: a point on the screen the test sets."""

    at = QPoint(0, 0)

    @classmethod
    def pos(cls):
        return cls.at


def test_an_email_dropped_on_the_cover_goes_to_the_task_under_it(app, panel, monkeypatch):
    put_on_today(app)
    note_on_today(app)
    monkeypatch.setattr(today_panel, "QCursor", _Pointer)
    panel.drag_in()
    QApplication.processEvents()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    _Pointer.at = row.mapToGlobal(row.rect().center())
    assert panel.cover_allows() and panel._cover_target is row
    note = next(r for r in panel.rows if r.task_id is None)
    _Pointer.at = note.mapToGlobal(note.rect().center())
    assert not panel.cover_allows()  # a note isn't a task: the pointer says no
    _Pointer.at = row.mapToGlobal(row.rect().center())
    assert panel.cover_allows()
    panel.drop_cover.uncover()  # the drop: the cover goes first, then what it took arrives
    assert not panel._dragging
    panel.cover_dropped(DropRead(items=[Dropped("Lift plan.txt", b"Lift plan, made up")]))
    w = app.window
    assert w.isVisible() and w.task == "T000008" and w.types == {"update"}
    assert [e.row.name for e in w.files] == ["Lift plan.txt"]


def test_the_cover_takes_nothing_off_a_task(app, panel, monkeypatch):
    put_on_today(app)
    monkeypatch.setattr(today_panel, "QCursor", _Pointer)
    panel.drag_in()
    QApplication.processEvents()
    _Pointer.at = panel.mapToGlobal(QPoint(panel.width() // 2, 2))
    assert not panel.cover_allows()
    panel.cover_dropped(DropRead(items=[Dropped("Lift plan.txt", b"x")]))
    assert not app.window.isVisible()


# ---- the Now row takes a dropped file (release 5.197, the design workspace's docs/mods/fixes-2026-11-20-plan.md, decision 873) ----
def _working_on(app, panel, task="T000008", on_today=True) -> None:
    """``task`` made the current task, on Today or off it, and the panel drawn with its Now row, widened for a drag."""
    if on_today:
        put_on_today(app, task)
    current.start(app.ctx.conn, task)
    panel.refresh()
    panel.drag_in()
    QApplication.processEvents()
    assert panel.now_row is not None and panel.now_row.task_id == task


def test_the_now_row_is_a_drop_target_but_not_one_of_the_rows(app, panel):
    _working_on(app, panel)
    assert panel.now_row in panel.drop_targets() and panel.now_row not in panel.rows
    assert panel.now_row not in panel.extras
    panel.drag_over()


def test_a_file_dropped_on_now_opens_an_update_on_its_task(app, panel, tmp_path):
    _working_on(app, panel)
    path = _dropped_file(tmp_path)
    mime = _files(path)
    enter = QDragEnterEvent(QPoint(2, 2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(panel, enter)
    QApplication.processEvents()
    _enter, move, _ = _drag(panel, mime, _at(panel, panel.now_row), drop=False)
    assert move.isAccepted() and panel._drop_at is panel.now_row and panel.now_row.property("drop") is True
    _enter, move, dropped = _drag(panel, mime, _at(panel, panel.now_row))
    assert move.isAccepted() and dropped.isAccepted()
    w = app.window
    assert w.isVisible() and w.task == "T000008" and w.types == {"update"}
    assert [e.row.path for e in w.files] == [str(path)] and w.files[0].src == "dropped"
    sheet = today_panel.panel_qss()
    assert sheet.index('QFrame#tpRow[now="true"][drop="true"]') > sheet.index('QFrame#tpRow[now="true"]:hover')  # shown over Now's own


def test_a_file_dropped_on_now_goes_to_its_task_off_today_too(app, panel, tmp_path):
    _working_on(app, panel, on_today=False)
    assert panel.now_row.item_id is None
    path = _dropped_file(tmp_path)
    _drag(panel, _files(path), _at(panel, panel.now_row))
    w = app.window
    assert w.isVisible() and w.task == "T000008" and w.types == {"update"} and [e.row.path for e in w.files] == [str(path)]


def test_an_email_dropped_on_the_cover_over_now_goes_to_its_task(app, panel, monkeypatch):
    _working_on(app, panel)
    monkeypatch.setattr(today_panel, "QCursor", _Pointer)
    _Pointer.at = panel.now_row.mapToGlobal(panel.now_row.rect().center())
    assert panel.cover_allows() and panel._cover_target is panel.now_row
    panel.drop_cover.uncover()
    panel.cover_dropped(DropRead(items=[Dropped("Lift plan.txt", b"Lift plan, made up")]))
    w = app.window
    assert w.isVisible() and w.task == "T000008" and w.types == {"update"}
    assert [e.row.name for e in w.files] == ["Lift plan.txt"]


# ---- a double-click opens the task's work window (release 5.165's decision 756; a window of its own since release 5.227) ----
def _double_click(row) -> None:
    from PySide6.QtTest import QTest

    QTest.mouseDClick(row.tile, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, row.tile.rect().center())


def _ws_open(app, task) -> bool:
    from docrepo.ui import workspace as workspace_ui

    w = workspace_ui.opened(app.browse, task)
    return w is not None and w.window().isVisible()


def test_a_double_click_opens_its_work_window_and_leaves_the_browse_window_hidden(app, panel):
    from docrepo.ui import workspace as workspace_ui

    put_on_today(app)
    panel.refresh()
    app.browse.hide()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    _double_click(row)
    assert _ws_open(app, "T000008") and not app.browse.isVisible()  # decision 965: the browse window as it was
    w = workspace_ui.opened(app.browse)
    assert w.buttons["done"].isVisibleTo(w) and not w.window().isMaximized()  # on Today: Done for today (decision 1154)


def test_a_double_click_with_the_browse_window_minimised_or_on_another_view(app, panel):
    put_on_today(app)
    put_on_today(app, "T000012")
    panel.refresh()
    app.browse.show_browse("tasks")
    app.browse.setWindowState(Qt.WindowState.WindowMinimized)
    _double_click(next(r for r in panel.rows if r.task_id == "T000008"))
    assert app.browse.isMinimized() and _ws_open(app, "T000008") and app.browse.view == "tasks"
    # One open already: the other task's opens beside it, in a window of its own (decision 966).
    _double_click(next(r for r in panel.rows if r.task_id == "T000012"))
    assert _ws_open(app, "T000012") and _ws_open(app, "T000008") and app.browse.isMinimized()


def test_the_browse_window_keeps_its_size_and_place(app, panel):
    put_on_today(app)
    panel.refresh()
    app.browse.show_browse("tasks")
    app.browse.setWindowState(Qt.WindowState.WindowNoState)
    app.browse.setGeometry(100, 100, 900, 600)
    before = app.browse.geometry()
    _double_click(next(r for r in panel.rows if r.task_id == "T000008"))
    assert _ws_open(app, "T000008") and not app.browse.isMaximized() and app.browse.geometry() == before  # 771 retires
    app.browse.work_windows["T000008"].close()
    assert not app.browse.isMaximized() and app.browse.geometry() == before


def test_a_note_s_row_has_no_workspace(app, panel):
    note_on_today(app)
    panel.refresh()
    row = next(r for r in panel.rows if r.task_id is None)
    assert row.tile is None  # nothing to double-click into: a note's row does what it did


# ---- one circle a row, and "Add a task" (release 5.189, the redesign's decision 864) ----
def test_a_task_has_no_tick_box_and_a_notes_circle_ticks_it(app, panel, monkeypatch):
    task = _with_a_due(app)
    note_on_today(app)
    _wide(panel)
    task_row = next(r for r in panel.rows if r.task_id == task)
    note_row = next(r for r in panel.rows if r.task_id is None)
    assert not task_row.tick.isVisibleTo(task_row) and isinstance(note_row.tick, today_panel._Circle) and note_row.tick.isVisibleTo(note_row)
    asked = []
    monkeypatch.setattr(panel, "state_clicked", lambda row, at=None: asked.append(row.task_id))
    task_row.tile.state_clicked.emit(task, QPoint(1, 1))
    assert asked == [task]  # the tile's circle is still its state's menu
    note_id = note_row.item_id
    note_row.tick.click()
    assert note_id not in [a.id for a in Model(app.ctx.conn).today_items()]


def test_add_a_task_becomes_the_box(app, panel):
    put_on_today(app)
    _wide(panel)
    assert panel.add_button.isVisibleTo(panel) and not panel.box.isVisibleTo(panel)
    panel.add_button.click()
    assert panel.box.isVisibleTo(panel) and not panel.add_button.isVisibleTo(panel)
    panel._show_add(True)  # left empty: the quiet row again (the box's focus going is what calls it)
    key(panel, Qt.Key.Key_N)
    assert panel.box.isVisibleTo(panel)
    assert panel._takes_keyboard(panel.add_button) and panel._takes_keyboard(panel.box) and not panel._takes_keyboard(panel.rows[0])


# ---- Work on it on Today's rows (release 5.199, the design workspace's docs/mods/today-work-preview-plan.md, 880 to 884) ----
def _opened(monkeypatch) -> list:
    """The work window's opening, faked: what it was asked to open."""
    from docrepo.ui import workspace as workspace_ui

    opened: list = []
    monkeypatch.setattr(workspace_ui, "open_workspace", lambda browse, task_id: opened.append(task_id))
    return opened


def test_a_tasks_row_has_later_and_work_on_it_and_it_works_it(app, panel, monkeypatch):
    """Decision 880: Later and Work on it in place of Done and Remove; Work on it is the tile menu's line, so the task becomes
    the current one, its workspace opens, and, drawn again, it's under Now."""
    put_on_today(app)
    put_on_today(app, "T000012")
    _wide(panel)
    row = next(r for r in panel.rows if r.task_id == "T000008")
    links = {b.accessibleName(): b for b in row.buttons.findChildren(QPushButton)}
    assert all(not b.text() and not b.icon().isNull() for b in links.values())  # icons (release 5.340, decision 1664)
    assert list(links) == ["Later", "Work on it"] and "Done" not in links and "Remove" not in links
    assert "work window" in links["Work on it"].toolTip() and "(W)" in links["Work on it"].toolTip()
    opened = _opened(monkeypatch)
    links["Work on it"].click()
    assert opened == ["T000008"]  # its Done for today shows while it's on Today, however it's opened (decision 1154)
    assert current.get(app.ctx.conn, Model(app.ctx.conn)) == "T000008"
    assert panel.now_row is not None and panel.now_row.task_id == "T000008"
    assert "T000008" not in [r.task_id for r in panel.rows]  # shown once, under Now
    assert any(a.subject == "T000008" for a in Model(app.ctx.conn).today_items())  # still on Today


def _now_on(app, panel, task="T000008", on_today=True) -> None:
    """``task`` the current task, on Today or off it, and the panel drawn widened with its Now row."""
    if on_today:
        put_on_today(app, task)
    current.start(app.ctx.conn, task)
    panel.refresh()
    _wide(panel)
    assert panel.now_row is not None and panel.now_row.task_id == task


def test_work_on_it_puts_it_first_and_keeps_the_one_before_second(app, panel, monkeypatch):
    """Release 5.219 (decision 954, changing 5.177's replace): the task worked on before stays on Now, second."""
    _now_on(app, panel, "T000012")
    put_on_today(app)
    opened = _opened(monkeypatch)
    next(r for r in panel.rows if r.task_id == "T000008").work_clicked()
    assert opened == ["T000008"] and current.get(app.ctx.conn, Model(app.ctx.conn)) == "T000008"
    assert panel.now_row.task_id == "T000008" and [r.task_id for r in panel.now_rows] == ["T000008", "T000012"]
    assert "T000012" not in [r.task_id for r in panel.rows]  # under Now, not in its band


@pytest.mark.parametrize("on_today", [True, False])
def test_the_now_row_has_its_own_two_always(app, panel, on_today):
    """Decision 882: Now is being worked, with Log progress and Work window of its own; since release 5.340 (decision 1664)
    icon buttons at its end, always shown; on Today or off it."""
    _now_on(app, panel, on_today=on_today)
    now = panel.now_row
    def shown() -> list[str]:
        return [b.accessibleName() for b in now.buttons.findChildren(QPushButton) if b.isVisibleTo(panel)]

    assert shown() == ["Log progress", "Work window"] and now.tile.reserve == now.buttons.width()  # the title stops short
    QApplication.sendEvent(now, QEnterEvent(QPointF(2, 2), QPointF(2, 2), QPointF(2, 2)))
    QApplication.sendEvent(now, QEvent(QEvent.Type.Leave))
    assert shown() == ["Log progress", "Work window"]


def test_the_now_rows_menu_keeps_done_and_remove(app, panel, monkeypatch):
    _now_on(app, panel)
    shown = []
    monkeypatch.setattr(panel, "run_menu", lambda menu, at: shown.append([a.text().split("\t")[0] for a in menu.actions()]))
    panel.row_menu(panel.now_row, QPoint(0, 0))
    assert {"Done for today", "Remove from Today", "Later…"} <= set(shown[-1])


def test_w_works_on_the_keyboards_row(app, panel, monkeypatch):
    """Decision 884: W on the keyboard's row is Work on it; on a note it does nothing."""
    put_on_today(app)
    note_on_today(app)
    panel.take_keyboard()
    opened = _opened(monkeypatch)
    note = next(i for i, r in enumerate(panel.rows) if r.task_id is None)
    panel._move_cursor(note)
    key(panel, Qt.Key.Key_W)
    assert opened == [] and current.get(app.ctx.conn, Model(app.ctx.conn)) is None
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id == "T000008"))
    key(panel, Qt.Key.Key_W)
    assert opened == ["T000008"] and current.get(app.ctx.conn, Model(app.ctx.conn)) == "T000008"


def test_space_and_delete_still_do_done_and_remove(app, panel):
    """Decision 880: Done stays on Space, opening Log progress on Closed; Remove on Delete, off Today with Undo."""
    put_on_today(app)
    put_on_today(app, "T000012")
    panel.take_keyboard()
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id == "T000008"))
    key(panel, Qt.Key.Key_Space)
    lp = app.wheels._log_progress
    assert lp.isVisible() and lp.task == "T000008" and lp.state_key == "Closed"
    lp.hide()
    panel.take_keyboard()
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id == "T000012"))
    key(panel, Qt.Key.Key_Delete)
    assert "T000012" not in [a.subject for a in Model(app.ctx.conn).today_items()] and panel.note_undo.isVisibleTo(panel)


def test_dones_words_say_what_it_does_now(app, panel, monkeypatch):
    """Decision 884: the menu's Done and the key map say Log progress on Closed, as Done has done since release 5.166."""
    from docrepo.ui import keymap

    put_on_today(app)
    shown = []
    monkeypatch.setattr(panel, "run_menu", lambda menu, at: shown.append({a.text().split("\t")[0]: a.toolTip() for a in menu.actions()}))
    panel.row_menu(next(r for r in panel.rows if r.task_id == "T000008"), QPoint(0, 0))
    assert shown[-1]["Done for today"] == today_panel.DONE_TIP and "Log progress" in today_panel.DONE_TIP
    keys = dict(keymap.PANEL_KEYS)
    assert "Log progress" in keys["Space"] and "Update" not in keys["Space"] and keys["W"].startswith("Work on it")


# ---- release 5.235 (docs/mods/fixes-2026-12-03-plan.md): a closed task off Today (1038), Clear finished (1039), no click (1040) ----
def _closed_left_on_today(app, task="T000012") -> int:
    """A task closed with its Today item left open, as every close left it before release 5.235: made with SQL."""
    put_on_today(app, task)
    app.ctx.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-07' WHERE id = ?", (task,))
    app.ctx.conn.commit()
    app.browse.refresh(render=False)
    return next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == task)


def _folds(panel) -> list[str]:
    return [w.text() for w in panel.extras if w.objectName() == "tpFold"]


def _done_today_in_browse(app) -> list[str]:
    app.show_browse("today")
    tree = app.browse.tree
    heads = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    done = next((h for h in heads if "Done today" in (h.data(0, Qt.ItemDataRole.UserRole + 1) or "")), None)
    return [] if done is None else [done.child(i).text(0) for i in range(done.childCount())]


def test_closing_a_task_by_its_circle_takes_it_off_with_undo(app, panel):
    """Decision 1038: a task closed from its state menu leaves Today, as Done; Undo puts it back where it was."""
    put_on_today(app, "T000002")
    put_on_today(app)
    put_on_today(app, "T000012")
    panel.refresh()
    order = [r.item_id for r in panel.rows]
    item = next(r for r in panel.rows if r.task_id == "T000008").item_id
    app.browse.set_state("T000008", "Closed", False, panel.refresh, panel.tell_state)
    assert item not in [r.item_id for r in panel.rows] and next(a for a in Model(app.ctx.conn).agenda if a.id == item).how == "Done"
    panel.note_undo.click()
    assert [r.item_id for r in panel.rows] == order and Model(app.ctx.conn).task("T000008").state != "Closed"


def test_the_top_lines_menu_has_clear_finished(app, panel, monkeypatch):
    menu = panel.top_menu()
    clear = next(a for a in menu.actions() if a.text() == "Clear finished")
    assert clear.toolTip() == today_panel.CLEAR_TIP and menu.toolTipsVisible()
    menu.deleteLater()


def test_clear_finished_clears_done_today_and_the_closed_tasks_rows(app, panel):
    """Decision 1039: the Done today fold goes, a closed task's row left open before goes, the browse window's Today view
    shows the same, and a Done made after it shows."""
    put_on_today(app)
    put_on_today(app, "T000002")
    done = next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == "T000008")
    edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, done, "Done", NOW)
    closed = _closed_left_on_today(app)
    db.set_state(app.ctx.conn, today_panel.DONE_OPEN_KEY, "1")
    panel.hover.open_wide()
    panel.refresh()
    assert "Done today · 1" in _folds(panel) and closed in [r.item_id for r in panel.rows]
    assert len(_done_today_in_browse(app)) == 1
    panel.clear_finished()
    assert not any(f.startswith("Done today") for f in _folds(panel)) and closed not in [r.item_id for r in panel.rows]
    assert panel.note_label.text() == "Cleared: 1 done, 1 closed."
    assert _done_today_in_browse(app) == []
    later = next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == "T000002")
    edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, later, "Done", NOW.replace(hour=15))
    app.ctx.now = lambda: NOW.replace(hour=15)
    app.browse.refresh(render=False)
    panel.refresh()
    assert "Done today · 1" in _folds(panel) and len(_done_today_in_browse(app)) == 1


def test_the_days_first_run_tidies_today(app, panel):
    """Decision 1038: what was left on Today for a closed task goes in the day's first run (``App.daily``), once."""
    closed = _closed_left_on_today(app)
    db.set_state(app.ctx.conn, "daily", "")
    app.daily()
    assert closed not in [a.id for a in Model(app.ctx.conn).today_items()]


def test_a_click_on_a_task_row_does_nothing(app, panel):
    """Decision 1040: a single click on a task's row, in a band, does nothing; a note's row still opens its detail."""
    from PySide6.QtTest import QTest

    put_on_today(app)
    note_on_today(app)
    panel.refresh()
    _wide(panel)
    row = next(r for r in panel.rows if r.task_id == "T000008")
    QTest.mouseClick(row.tile, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, row.tile.rect().center())
    assert panel.detail_id() is None and panel.stack.currentIndex() == 0
    note = next(r for r in panel.rows if r.task_id is None)
    QTest.mouseClick(note, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, note.rect().center())
    assert panel.detail_id() is not None and panel.detail_id()[1] == note.item_id and panel.stack.currentIndex() == 1


def test_a_click_on_nows_row_does_nothing(app, panel):
    from PySide6.QtTest import QTest

    _now_on(app, panel)
    row = panel.now_row
    QTest.mouseClick(row, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(row.width() // 2, row.height() // 2))
    assert panel.detail_id() is None and panel.stack.currentIndex() == 0


def test_a_double_click_opens_the_task_with_no_detail_behind_it(app, panel, monkeypatch):
    from docrepo.ui import task_open

    opened = []
    monkeypatch.setattr(task_open, "open_task", lambda browse, task_id, other=False: opened.append(task_id))
    put_on_today(app)
    panel.refresh()
    _double_click(next(r for r in panel.rows if r.task_id == "T000008"))
    assert opened == ["T000008"] and panel.detail_id() is None


def test_details_on_the_menu_and_enter_open_the_detail(app, panel, monkeypatch):
    put_on_today(app)
    panel.refresh()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    shown = []

    def run(menu, at):
        lines = {a.text(): a for a in menu.actions() if a.text()}
        shown.append([t.split("\t")[0] for t in lines])
        assert lines["Details\tEnter"].toolTip() == today_panel.DETAILS_TIP
        lines["Details\tEnter"].trigger()

    monkeypatch.setattr(panel, "run_menu", run)
    panel.row_menu(row, QPoint(0, 0))
    lines = shown[-1]
    assert lines.index("Details") == lines.index("Remove from Today") + 1  # after Remove from Today, before any move
    assert panel.detail_id() == ("task", row.item_id, "T000008") and panel.stack.currentIndex() == 1
    panel.close_detail()
    panel.take_keyboard()
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id == "T000008"))
    key(panel, Qt.Key.Key_Return)
    assert panel.detail_id() == ("task", row.item_id, "T000008")


# ---- release 5.241 (docs/mods/group-b-2026-12-03-plan.md): M and Discussion or meeting… (1069), hover off (1073) ----
def _discussions(app, monkeypatch) -> list:
    """The capture window's opening, faked: the options it was opened with."""
    opened: list = []
    monkeypatch.setattr(app.browse, "open_capture", lambda **options: opened.append(options))
    return opened


def test_m_opens_a_discussion_on_the_keyboards_row(app, panel, monkeypatch):
    """Decision 1069: M on the keyboard's row is Discussion or meeting on its task; on a note's row, or with Shift, nothing."""
    put_on_today(app)
    note_on_today(app)
    panel.take_keyboard()
    opened = _discussions(app, monkeypatch)
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id is None))
    key(panel, Qt.Key.Key_M)
    assert opened == []
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id == "T000008"))
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_M, Qt.KeyboardModifier.ShiftModifier))
    assert opened == []
    key(panel, Qt.Key.Key_M)
    assert opened == [{"task": "T000008", "meeting": True}]


def test_a_rows_menu_has_discussion_or_meeting_after_update(app, panel, monkeypatch):
    put_on_today(app)
    opened = _discussions(app, monkeypatch)
    shown = []

    def run(menu, at):
        lines = [a for a in menu.actions() if a.text()]
        words = [a.text().split("\t")[0] for a in lines]
        shown.append(words)
        lines[words.index("Discussion or meeting…")].trigger()

    monkeypatch.setattr(panel, "run_menu", run)
    panel.row_menu(next(r for r in panel.rows if r.task_id == "T000008"), QPoint(0, 0))
    words = shown[-1]
    assert words.index("Discussion or meeting…") == words.index("Update…") + 1
    assert opened == [{"task": "T000008", "meeting": True}]


def _click_top(panel) -> None:
    from PySide6.QtTest import QTest

    QTest.mouseClick(panel.top, Qt.MouseButton.LeftButton)


def test_with_hover_off_a_click_widens_it_and_only_a_second_click_narrows_it(app, panel):
    """Decision 1073: with ``"hover": false`` the pointer leaving no longer narrows it after a top-line click; a second
    click does."""
    clock = [0]
    panel.clock = lambda: clock[0]
    panel.hover.enabled = False
    _click_top(panel)
    assert panel.hover.wide and panel.target_width() == panel.wide_width()
    panel.leaveEvent(QEvent(QEvent.Type.Leave))
    clock[0] = panel.hover.contract_ms + 10_000
    panel._hover_tick()
    assert panel.hover.wide and not panel.hover.waiting()
    _click_top(panel)
    assert not panel.hover.wide and panel.target_width() == panel.rest_width()


def test_with_hover_on_a_second_click_leaves_it_wide(app, panel):
    _click_top(panel)
    assert panel.hover.wide
    _click_top(panel)
    assert panel.hover.wide


def test_the_panels_keys_list_m():
    from docrepo.ui import keymap

    keys = dict(keymap.PANEL_KEYS)
    assert keys["M"].startswith("Discussion or meeting") and "docked to stay wide" in keys["Esc"]
    assert [k for k, _ in keymap.PANEL_KEYS].index("M") == [k for k, _ in keymap.PANEL_KEYS].index("Shift+W") + 1
