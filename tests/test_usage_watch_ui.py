"""The usage tracker's ears, its page and its switch (release 5.322, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1586, 1587, 1589 and 1590), offscreen over the sample data: a button,
a menu's line, a key, a window and a view each counted once under a fixed name, with how it was reached; the owner's own words
on a button, a menu or a window never kept; the minutes in front, but for an idle minute; nothing counted offscreen, in a test
or with the switch off; and What you use… with its Copy as Markdown."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QObject, QPointF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QDropEvent, QKeyEvent, QKeySequence, QShortcut, QShortcutEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QPushButton, QTextEdit, QToolButton, QVBoxLayout, QWidget  # noqa: E402

from docrepo import hotkey, usage_count, usage_names  # noqa: E402
from docrepo.app import IdleWatch  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import current_ui, drop_target, task_menus, task_tile, usage_page, usage_watch  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.palette import Command, CommandPalette  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
OWN = "Call Dana about the V-110 inspection"


class _Quits(QObject):
    aboutToQuit = Signal()  # noqa: N815 - Qt's name


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    return AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)


@pytest.fixture
def app(qapp, ctx):
    """What the watch needs of the app, with its one event filter in place, as ``app.run`` has it."""
    idle = IdleWatch(system=lambda: 0.0)
    qapp.installEventFilter(idle)
    yield SimpleNamespace(ctx=ctx, idle=idle, qt=_Quits())
    usage_watch.end()
    qapp.removeEventFilter(idle)


@pytest.fixture
def watch(app):
    w = usage_watch.UsageWatch(app, app.idle)
    w.start()
    yield w
    w.stop()


@pytest.fixture
def browse(ctx):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.test_capture = capture
    w.confirm = lambda title, text: True
    yield w
    w.close()
    capture.deleteLater()
    w.deleteLater()


def counted(watch) -> dict[tuple[str, str, str], int]:
    watch.counter.begin("click")  # ends the last gesture
    return {(window, feature, how): n for (_, window, feature, how), n in watch.counter.counts.items()}


def shown(*widgets: QWidget) -> QWidget:
    host = QWidget()
    lay = QVBoxLayout(host)
    for w in widgets:
        lay.addWidget(w)
    host.show()
    QApplication.setActiveWindow(host)
    QApplication.processEvents()
    return host


# ---- 1586 and 1587: what's heard ----
def test_a_button_is_counted_by_its_name_and_never_by_the_owners_words(watch, ctx):
    known, own = QPushButton("&Make report…"), QPushButton(OWN)
    host = shown(known, own)
    QTest.mouseClick(known, Qt.MouseButton.LeftButton)
    QTest.mouseClick(own, Qt.MouseButton.LeftButton)
    QTest.mouseClick(own, Qt.MouseButton.LeftButton)
    found = counted(watch)
    assert sum(n for (_, f, _), n in found.items() if f == "other") == 2 and len(found) == 2 and "report.open" in {f for _, f, _ in found}
    watch.flush()
    text = (ctx.data_root / usage_count.FILE).read_text(encoding="utf-8")
    assert "Dana" not in text and "V-110" not in text and ",button,2," in text
    host.close()


def test_a_menus_line_by_mouse_and_by_enter(watch):
    menu = QMenu(OWN)
    menu.addAction("Edit task…")
    menu.addAction(OWN)
    menu.popup(menu.pos())
    QApplication.processEvents()
    QTest.mouseMove(menu, menu.actionGeometry(menu.actions()[0]).center())
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(menu.actions()[0]).center())
    menu.popup(menu.pos())
    menu.setActiveAction(menu.actions()[1])
    QTest.keyClick(menu, Qt.Key.Key_Return)
    assert {(f, h): n for (_, f, h), n in counted(watch).items()} == {("task.edit", "menu"): 1, ("other", "menu"): 1}


def test_a_key_is_counted_and_typing_is_not(watch, browse):
    browse.show_browse()
    QApplication.setActiveWindow(browse)
    QApplication.processEvents()
    counted(watch)
    watch.counter.counts.clear()
    done = []
    sc = QShortcut(QKeySequence("Ctrl+K"), QWidget(browse))
    event_keys = QKeySequence("Ctrl+K")
    QApplication.sendEvent(sc, QShortcutEvent(event_keys, sc))
    assert ("browse", "tool.palette", "key") in counted(watch) and not done
    watch.counter.counts.clear()
    box = QTextEdit()
    host = shown(box)
    box.setFocus()
    QTest.keyClicks(box, OWN)
    assert not counted(watch)
    host.close()


def test_a_window_counts_when_opened_by_the_owner_and_once(watch, browse):
    browse.show_browse()  # by itself: at DocRepo's start, say
    assert not counted(watch)
    browse.hide()
    usage_count.hotkey(hotkey.SETTING_OF[hotkey.HOTKEY_IDS["browse_hotkey"]])
    browse.show_browse()
    found = counted(watch)
    assert {f: n for (_, f, _), n in found.items()}["browse.open"] == 1 and all(h == "hotkey" for _, _, h in found)


def test_a_view_counts_when_it_changes(watch, browse):
    browse.show_browse()
    usage_count.begin("key", "browse")
    browse.set_view("timeline")
    browse.refresh()
    assert counted(watch) == {("browse", "view.timeline", "key"): 1}


def test_a_palette_row_with_the_owners_words(watch, browse):
    ran = []
    palette = CommandPalette(browse, [Command("Summary", OWN, lambda: ran.append(1))])
    palette.show()
    watch.counter.counts.clear()
    rows = palette.list
    palette._run_item(next(i for i in (rows.topLevelItem(n) for n in range(rows.topLevelItemCount())) if i.data(0, KEY_ROLE) is not None))
    assert ran and [f for _, f, _ in counted(watch)] == ["summary.saved"]


def test_the_minutes_in_front_leave_out_an_idle_minute(app, watch, browse, monkeypatch):
    now = [100.0]
    watch.counter.clock = lambda: now[0]
    watch.last_look = now[0]
    monkeypatch.setattr(usage_watch.QApplication, "activeWindow", lambda: browse)
    for quiet in (0, 59, 61, 300):
        monkeypatch.setattr(app.idle, "idle_for", lambda quiet=quiet: quiet)
        now[0] += 5
        watch.look()
    now[0] += 3600  # the computer slept
    monkeypatch.setattr(app.idle, "idle_for", lambda: 0)
    watch.look()
    assert watch.counter.seconds == {("2026-10-08", "browse"): 20.0}


def test_a_fault_in_the_ears_never_stops_the_press(watch, monkeypatch, caplog):
    monkeypatch.setattr(usage_watch, "kind_of", lambda w: 1 / 0)
    pressed = []
    b = QPushButton("Copy as Markdown")
    b.clicked.connect(lambda: pressed.append(1))
    host = shown(b)
    for _ in range(3):
        QTest.mouseClick(b, Qt.MouseButton.LeftButton)
    host.close()
    assert len(pressed) == 3 and len([r for r in caplog.records if "ZeroDivisionError" in r.getMessage()]) == 1


# ---- counted where the work is done ----
def features(watch) -> dict[str, int]:
    out: dict[str, int] = {}
    for (_, f, _), n in counted(watch).items():
        out[f] = out.get(f, 0) + n
    watch.counter.counts.clear()
    return out


def press(w: QWidget, key: Qt.Key, text: str = "", mods=Qt.KeyboardModifier.NoModifier, repeat: bool = False, at: int = 0) -> None:
    e = QKeyEvent(QEvent.Type.KeyPress, key, mods, text, repeat)
    e.setTimestamp(at)
    QApplication.sendEvent(w, e)


def test_a_letter_outside_a_box_starts_a_press_of_its_own(watch):
    page, box = QWidget(), QLineEdit()
    host = shown(page, box)
    watch.counter.begin("wheel", "browse")
    press(page, Qt.Key.Key_W, "w", at=10)
    assert watch.counter.gesture.how == "key"
    gesture = watch.counter.gesture
    press(host, Qt.Key.Key_W, "w", at=10)  # the same press, handed on to the window it's in
    press(page, Qt.Key.Key_W, "w", repeat=True, at=11)
    press(page, Qt.Key.Key_Shift, at=12)
    press(box, Qt.Key.Key_W, "w", at=13)  # a word being typed
    press(host, Qt.Key.Key_W, "w", at=13)
    assert watch.counter.gesture is gesture
    press(page, Qt.Key.Key_Down, at=14)
    assert watch.counter.gesture is not gesture
    host.close()


def test_a_held_shortcut_counts_once(watch, browse):
    browse.show_browse()
    QApplication.setActiveWindow(browse)
    counted(watch)
    watch.counter.counts.clear()
    keys = QKeySequence("Ctrl+K")
    sc = QShortcut(keys, QWidget(browse))
    for repeat in (False, True, True):
        QApplication.sendEvent(browse, QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier, "", repeat))
        QApplication.sendEvent(sc, QShortcutEvent(keys, sc))
    assert features(watch) == {"tool.palette": 1}


def test_enter_counts_only_on_a_button_it_presses(watch):
    tool, plain, default = QToolButton(), QPushButton("Make report…"), QPushButton("Make report…")
    tool.setText("Make report…")
    default.setAutoDefault(True)
    host = shown(tool, plain, default)
    for b in (tool, plain):
        press(b, Qt.Key.Key_Return)
    assert features(watch) == {}
    press(default, Qt.Key.Key_Return)
    press(tool, Qt.Key.Key_Space)
    assert features(watch) == {"report.open": 2}
    host.close()


def test_a_drop_counts_when_something_is_taken(watch, browse, tmp_path):
    """Words dropped in a box, or a drop that's refused, attach nothing."""
    box = QTextEdit()
    host = shown(box)
    words = QMimeData()
    words.setText(OWN)
    QApplication.sendEvent(box.viewport(), QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, words, Qt.MouseButton.LeftButton,
                                                      Qt.KeyboardModifier.NoModifier))
    assert features(watch) == {}
    file = tmp_path / "isolation list.txt"
    file.write_text("made up", encoding="utf-8")
    watch.counter.begin("drop", "capture")
    browse.test_capture.add_paths([str(file)])
    browse.test_capture.add_paths([str(file)])
    assert counted(watch) == {("capture", "capture.attach", "drop"): 1}
    watch.counter.counts.clear()
    watch.counter.begin("drop", "capture")
    browse.test_capture.add_paths([str(file)])  # already there
    assert features(watch) == {}
    host.close()


def test_outlooks_drop_is_counted_by_the_drop_target(watch, monkeypatch):
    found = drop_target.DropRead()
    monkeypatch.setattr(drop_target, "can_take", lambda obj: True)
    monkeypatch.setattr(drop_target, "read", lambda obj: found)
    monkeypatch.setattr(drop_target.QTimer, "singleShot", lambda ms, run: run())
    got = []
    target = drop_target.DropTarget(got.append, lambda: None, None, lambda: "capture")
    target.DragEnter(None, 0, (0, 0), 1)
    target.Drop(None, 0, (0, 0), 1)
    assert features(watch) == {}  # nothing in it could be read
    found.items.append(SimpleNamespace(data=b"made up", name="a.msg"))
    target.Drop(None, 0, (0, 0), 1)
    assert counted(watch) == {("capture", "capture.attach", "drop"): 1} and len(got) == 2


def test_the_real_add_to_menu(watch, browse, ctx):
    """Today is Today, and a meeting is a meeting whatever its title."""
    m = browse.model()
    meeting = "T000010"  # the business team meeting
    ctx.conn.execute("UPDATE tasks SET title = 'Today' WHERE id = ?", (meeting,))
    ctx.conn.commit()
    browse.refresh()
    m = browse.model()
    on = {a.subject for a in m.today_items()}
    task_id = next(t for t in m.tasks if t != meeting and t not in on and m.tasks[t].state == "In progress" and not m.tasks[t].collection)
    watch.counter.counts.clear()
    menu = task_menus.add_to_menu(browse, task_id, None)
    lines = [a for a in menu.actions() if not a.isSeparator()]
    today = [a for a in lines if a.text().startswith("Today")]
    assert len(today) == 2, [a.text() for a in lines]
    for line in lines:
        assert usage_names.menu_feature("browse", menu.title(), line.text()) is None, line.text()
    for line, feature in ((today[1], "agenda.add"), (today[0], "today.add")):
        watch.counter.begin("menu", "browse")
        line.trigger()
        got = features(watch)
        assert got.get(feature) == 1 and ({"today.add", "agenda.add"} - {feature}).isdisjoint(got), got


def test_a_tiles_real_menu_has_no_line_without_a_name(browse):
    """Each line of a task's menu is a feature, or one that's counted where it succeeds: none is lost among the others."""
    def leaves(menu: QMenu):
        for a in menu.actions():
            if a.menu() is not None:
                yield from leaves(a.menu())
            elif not a.isSeparator() and a.text():
                yield menu.title(), a.text()

    m = browse.model()
    task_id = next(t for t in m.tasks if m.tasks[t].state == "In progress" and not m.tasks[t].recurrence)
    lines = list(leaves(task_tile.tile_menu(browse, task_id, None)))
    lost = [x for x in lines if usage_names.menu_feature("browse", *x) == usage_names.OTHER]
    assert len(lines) > 15 and not lost


def test_the_work_a_letter_does_is_counted_where_it_succeeds(watch, browse, monkeypatch):
    m = browse.model()
    on = {a.subject for a in m.today_items()}
    ids = [t for t in m.tasks if t not in on and m.tasks[t].state == "In progress" and not m.tasks[t].collection and not m.tasks[t].recurrence]
    monkeypatch.setattr("docrepo.ui.workspace.open_workspace", lambda *a, **k: None)
    watch.counter.counts.clear()

    def after(run) -> dict[str, int]:
        watch.counter.begin("key", "today_panel")
        run()
        return features(watch)

    assert after(lambda: current_ui.work_on(browse, ids[0])) == {"work.on_it": 1}
    assert after(lambda: current_ui.add_to_now(browse, ids[1])) == {"work.now": 1}
    assert after(lambda: current_ui.stop(browse, ids[1])) == {"work.now": 1}
    assert after(lambda: browse.add_to_today(ids[2])) == {"today.add": 1}
    assert after(lambda: browse.set_state(ids[2], "Parked", False)) == {"task.state": 1}
    monkeypatch.setattr(browse, "open_capture", lambda **k: None)  # kept back: nothing opened
    assert after(lambda: browse.capture_for(ids[0], "note")) == {}
    monkeypatch.setattr(browse, "open_capture", lambda **k: object())
    assert after(lambda: browse.capture_for(ids[0], "note")) == {"capture.note": 1}
    assert after(lambda: browse.capture_for(ids[0], "agenda")) == {"agenda.add": 1}


def test_unpinning_is_not_opening(watch, browse):
    capture = browse.test_capture
    watch.counter.begin("hotkey", "outside")
    capture.show_capture()
    assert features(watch).get("capture.open") == 1
    capture.pin()
    watch.counter.counts.clear()
    watch.counter.begin("button", "pinned")
    capture.show_capture(keep=True)
    assert "capture.open" not in features(watch)
    capture.hide()


def test_the_view_already_on_screen_is_not_counted(app, browse):
    app.browse = browse
    browse.show_browse()
    w = usage_watch.UsageWatch(app, app.idle)
    w.start()
    w.counter.begin("click", "browse")
    browse.refresh()
    assert not counted(w)
    w.stop()


# ---- 1590: when it counts ----
def test_nothing_counts_offscreen(app):
    usage_watch.begin(app)
    assert usage_count.active is None and app.idle.listener is None


def test_the_switch_starts_and_stops_it(app, ctx, monkeypatch):
    monkeypatch.setattr(usage_watch.QApplication, "platformName", staticmethod(lambda: "windows"))
    ctx.settings.count_usage = False
    usage_watch.begin(app)
    assert usage_count.active is None and app.idle.listener is None
    ctx.settings.count_usage = True
    usage_watch.follow(app)
    usage_count.begin("key", "browse")
    usage_count.step("task.edit")
    ctx.settings.count_usage = False
    usage_watch.follow(app)
    assert usage_count.active is None and app.idle.listener is None
    path = ctx.data_root / usage_count.FILE
    assert "browse,task.edit,key,1" in path.read_text(encoding="utf-8")  # what was counted is written
    usage_count.step("task.edit")
    ctx.settings.count_usage = True
    usage_watch.follow(app)
    usage_count.begin("key", "browse")
    usage_count.step("task.split")
    app.qt.aboutToQuit.emit()  # and at quit
    assert usage_count.active is None and "task.split" in path.read_text(encoding="utf-8")


def test_the_switch_in_settings(browse):
    view = browse.settings_view
    view.load()
    assert view.usage_on.isChecked() and view.values()["count_usage"] is True
    view.usage_on.setChecked(False)
    assert view.values()["count_usage"] is False


# ---- 1589: the page ----
def test_what_you_use_and_its_copy(ctx, qapp, monkeypatch):
    copies = []
    monkeypatch.setattr(usage_page.clip, "put", lambda *a: copies.append(a[-1]))
    monkeypatch.setattr(usage_page, "bring_to_front", lambda w: None)
    page = usage_page.run_for(ctx)
    assert "Nothing is counted yet" in page.view.toPlainText()
    page.close()
    path = ctx.data_root / usage_count.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{usage_count.HEADER}2026-10-08,browse,task.edit,key,4,0.00\n2026-10-08,browse,{OWN},key,1,0.00\n2026-10-08,work,,,0,61.00\n",
                    encoding="utf-8")
    page = usage_page.run_for(ctx)
    text = page.view.toPlainText()
    assert "Edit task" in text and "1 h 1 min" in text and "Not used in the last 90 days" in text and "Dana" not in text
    page.copy()
    copied = copies[-1]
    assert copied.startswith("# What I use in DocRepo, as of 2026-10-08") and "| Edit task | Tasks | 4 | 4 | 4 | key 4 |" in copied
    assert "Dana" not in copied and page.said.text() == "Copied as Markdown."
    page.close()
    assert "couldn't be read" not in text
    with path.open("a", encoding="utf-8") as f:
        f.write("5/6/2026,browse,task.edit,key,1,0\n")
    page = usage_page.run_for(ctx)
    assert "1 line of the file couldn't be read" in page.view.toPlainText()
    page.close()


def test_the_page_is_in_the_palette(browse, monkeypatch):
    opened = []
    monkeypatch.setattr(usage_page, "run", lambda w: opened.append(w))
    next(c for c in browse.palette_commands() if c.name == usage_page.NAME).run()
    assert opened == [browse]
