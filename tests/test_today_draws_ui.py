"""Today drawn once per action, and a work window drawn again only when a Today change can reach it (release 5.306, the
design workspace's ``docs/mods/speed-plan.md``, decision 1488). Driven offscreen over the sample data, with a made-up
tree of its own: a project, a parent under it and a task under that, all on Today, and an unrelated task in a tree of
its own, each with a work window open. Each kind of Today action is made from the side panel; the windows the change can
reach are drawn again and show it, the unrelated one isn't and is still right (drawn afresh, it's the same)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QSystemTrayIcon, QTextEdit  # noqa: E402

from docrepo import capacity, db, edits, hotkey, prompts, tasks  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.save import CaptureDraft, NewTaskFields, save_capture  # noqa: E402
from docrepo.ui import today_panel, work_window  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import today as today_list  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def nothing_full_screen(monkeypatch):
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])


def new_task(conn, root, fs, title: str, parent: str | None = None) -> str:
    made = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=title, types={"new_task"}, new_task=NewTaskFields(title=title)),
                        NOW).created_task
    if parent:
        tasks.add_parent(conn, made, parent, at=NOW, via="test")
    return made


class Tree:
    def __init__(self, conn, root, fs) -> None:
        self.project = new_task(conn, root, fs, "Pump house refit")
        self.parent = new_task(conn, root, fs, "Replace the intake screens", self.project)
        self.task = new_task(conn, root, fs, "Order the screen frames", self.parent)
        self.other = new_task(conn, root, fs, "Repaint the gatehouse")
        for t in (self.task, self.parent, self.project, self.other):
            edits.add_to_today(conn, root, fs, t, "", NOW)
        edits.add_to_today(conn, root, fs, None, "Sign the overtime sheets", NOW)


@pytest.fixture
def world(qapp, data_root, fs, monkeypatch):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, NOW.date(), SETTINGS)
    prompts.write_defaults(fs, data_root)
    tree = Tree(conn, data_root, fs)
    ctx = AppContext(conn, data_root, fs, SETTINGS, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    a = CaptureApp(qapp, ctx)
    a.browse.confirm = lambda title, text: True
    a.today_panel_action("open")
    panel = a.panel
    panel._check_full_screen()
    yield a, panel, tree
    for win in list(a.browse.work_windows.values()):
        win.close()
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


class Counts:
    """The panel's draws and each work window's, counted from here on."""

    def __init__(self, panel, windows, monkeypatch) -> None:
        self.panel = 0
        self.work: dict[str, int] = {w.task_id: 0 for w in windows}
        real = today_panel.TodayPanel.refresh

        def counted(p):
            self.panel += 1
            return real(p)

        monkeypatch.setattr(today_panel.TodayPanel, "refresh", counted)
        for w in windows:
            draw = w.redraw

            def counted_work(w=w, draw=draw):
                self.work[w.task_id] += 1
                return draw()

            monkeypatch.setattr(w, "redraw", counted_work)

    def zero(self) -> None:
        self.panel = 0
        self.work = dict.fromkeys(self.work, 0)


def shown(win) -> tuple:
    """What a work window shows, as words and switches: every label's text, every text box's words, every button's words,
    shown or not and enabled or not; widgets Qt hasn't deleted yet, and the message line, left out."""
    for child in win.findChildren(QObject):  # this window's own deferred deletes only: flushing every window's deletes
        if shiboken6.isValid(child):  # other tests' leftovers too, which has aborted Qt mid-suite
            QApplication.sendPostedEvents(child, QEvent.Type.DeferredDelete)
    def drawn(w) -> bool:  # its message line comes and goes by the clock, not by what's drawn
        return w.isVisibleTo(win) and not (w is win.toast or win.toast.isAncestorOf(w))

    labels = tuple(lb.text() for lb in win.findChildren(QLabel) if drawn(lb))
    texts = tuple(t.toPlainText() for t in win.findChildren(QTextEdit) if drawn(t))
    buttons = tuple((b.text(), b.isVisibleTo(win), b.isEnabled()) for b in win.findChildren(QAbstractButton) if drawn(b))
    return labels, texts, buttons


def still_right(win) -> None:
    """A work window left alone shows what it would drawn afresh."""
    before = shown(win)
    work_window.WorkWindow.redraw(win)
    settle()
    after = shown(win)
    for part, was, now in zip(("labels", "texts", "buttons"), before, after, strict=True):
        assert was == now, (win.task_id, part, [x for x in was if x not in now], [x for x in now if x not in was])


def open_windows(app, tree):
    wins = [work_window.open_work_window(app.browse, t) for t in (tree.task, tree.parent, tree.project, tree.other)]
    settle()
    return wins


def item_of(app, task_id: str | None, note: str = "") -> int:
    m = Model(app.ctx.conn)
    return next(a.id for a in m.today_items() if (a.subject == task_id if task_id else a.note == note))


@pytest.fixture(params=["hidden", "shown"])
def browse_state(request, world):
    app, _panel, _tree = world
    if request.param == "shown":
        app.browse.show_browse(view="today")
    else:
        app.browse.hide()
    settle()
    return request.param


# ---- the reach, without windows ----
def test_a_change_reaches_its_task_the_tasks_above_and_below_and_their_trees_only(world):
    app, _panel, tree = world
    m = Model(app.ctx.conn)
    reach = today_list.work_reach(m, [tree.task])
    for t in (tree.task, tree.parent, tree.project):
        assert today_list.window_reached(m, t, "", reach)
    assert not today_list.window_reached(m, tree.other, "", reach)
    assert today_list.work_reach(m, []) == set()  # Today's order, a note: no work window


def test_a_meetings_notes_bring_the_tasks_they_touched_into_the_reach(world):
    """A meeting's notes show in the windows of every task it touched, so a task they name reaches those windows too."""
    app, _panel, tree = world
    conn, root, fs = app.ctx.conn, app.ctx.data_root, app.ctx.fs
    walk = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="- Fix the gate latch @Tom\n#Order the screen frames\n- frames due Friday",
                                                               task=tree.other, meeting=True, meeting_name="Gatehouse walk-round"), NOW).meeting
    lone = new_task(conn, root, fs, "Sweep the yard")
    m = Model(conn)
    latch = next(t.id for t in m.tasks.values() if t.title == "Fix the gate latch")
    assert latch in m.pages[walk]
    reach = today_list.work_reach(m, [latch])
    assert today_list.window_reached(m, tree.other, "", reach)  # the meeting is under it
    assert today_list.window_reached(m, tree.task, "", reach)  # the meeting's notes went on it, so its window shows them
    assert today_list.window_reached(m, tree.project, "", reach)
    assert not today_list.window_reached(m, lone, "", reach)
    assert today_list.work_reach(m, ["T9999999"]) is None


def test_a_page_naming_a_task_brings_its_tree_into_the_reach(world):
    app, _panel, tree = world
    conn, root, fs = app.ctx.conn, app.ctx.data_root, app.ctx.fs
    edits.save_page(conn, root, fs, tree.other, f"- [Order the screen frames](task:{tree.task})", NOW)
    m = Model(conn)
    reach = today_list.work_reach(m, [tree.task])
    assert today_list.window_reached(m, tree.other, "", reach)
    # an ID that only starts the same isn't a mention
    assert not today_list._mentioning(m, {tree.task[:-1]})


def test_a_quick_tasks_touches(world):
    from docrepo.save import SaveResult

    app, _panel, tree = world
    m = Model(app.ctx.conn)
    r = SaveResult(None, tree.task, None, [], [], "", agenda_targets=[tree.other, "P001"])
    assert today_list.quick_touches(m, r) == {tree.task, tree.other}
    assert today_list.quick_touches(m, SaveResult(None, None, None, [], [], "")) is None


# ---- each Today action, with work windows open ----
def check(counts, wins, tree, drawn: set[str]) -> None:
    assert counts.panel == 1, f"the panel drawn {counts.panel} times"
    for w in wins:
        assert counts.work[w.task_id] == (1 if w.task_id in drawn else 0), (w.task_id, counts.work)
    for w in wins:
        if w.task_id not in drawn:
            still_right(w)


def test_done_for_today_on_a_task(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    assert wins[0].workspace.buttons["done"].isVisibleTo(wins[0])
    counts = Counts(panel, wins, monkeypatch)
    with panel._drawn_once():  # as the panel's own actions are made
        app.browse.close_today_item(item_of(app, tree.task), "Done")
    panel.refresh()
    check(counts, wins, tree, {tree.task, tree.parent, tree.project})
    assert not wins[0].workspace.buttons["done"].isVisibleTo(wins[0])  # off Today: its window shows it


def test_remove_then_put_back(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)
    item = item_of(app, tree.task)
    panel._close_item(item, "Removed")
    check(counts, wins, tree, {tree.task, tree.parent, tree.project})
    assert not wins[0].workspace.buttons["done"].isVisibleTo(wins[0])
    counts.zero()
    panel.put_back(item)
    check(counts, wins, tree, {tree.task, tree.parent, tree.project})
    assert wins[0].workspace.buttons["done"].isVisibleTo(wins[0])


def test_a_state_from_the_circle(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)

    def pick(menu, at):
        next(a for a in menu.actions() if a.text().split("\t")[0] == "In progress").trigger()

    monkeypatch.setattr(app.browse, "run_menu", pick)
    row = next(r for r in panel.rows if r.task_id == tree.task)
    panel.state_clicked(row)
    assert Model(app.ctx.conn).task(tree.task).state == "In progress"
    check(counts, wins, tree, {tree.task, tree.parent, tree.project})
    assert "In progress" in wins[0].workspace.facts.text()


def test_a_move_reaches_no_work_window(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)
    before = [a.id for a in Model(app.ctx.conn).today_items()]
    panel.move_item(item_of(app, tree.task), to="bottom")
    assert [a.id for a in Model(app.ctx.conn).today_items()] != before
    check(counts, wins, tree, set())


def test_a_bin_drop(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)
    panel.bin_item(item_of(app, tree.task), ("high", False))
    assert Model(app.ctx.conn).task(tree.task).priority == "high"
    check(counts, wins, tree, {tree.task, tree.parent, tree.project})


def test_later(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)
    monkeypatch.setattr(today_list, "show_menu", lambda menu, at: menu.actions()[0].trigger())  # Tomorrow
    panel.later(tree.task, item_of(app, tree.task))
    assert Model(app.ctx.conn).task(tree.task).reminder
    check(counts, wins, tree, {tree.task, tree.parent, tree.project})
    assert not wins[0].workspace.buttons["done"].isVisibleTo(wins[0])


def test_a_note_done_and_a_note_from_the_box_reach_no_work_window(world, browse_state, monkeypatch):
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)
    panel._close_item(item_of(app, None, "Sign the overtime sheets"), "Done")
    check(counts, wins, tree, set())
    counts.zero()
    panel._note_kind = "note"
    panel.box.setText("Book the scaffold inspection")
    panel.add_from_box()
    assert any(a.note == "Book the scaffold inspection" for a in Model(app.ctx.conn).today_items())
    check(counts, wins, tree, set())


def test_a_quick_task_from_the_box(world, browse_state, monkeypatch):
    app, panel, tree = world
    panel._note_kind = "task"
    panel.box.setText("Call the vendor about seals")
    panel.add_from_box()  # makes the quick tasks' home, whose window this test opens
    m = Model(app.ctx.conn)
    made = next(t for t in m.tasks.values() if t.title == "Call the vendor about seals")
    home = m.parents_of(made.id)[0]
    wins = open_windows(app, tree) + [work_window.open_work_window(app.browse, home)]
    settle()
    counts = Counts(panel, wins, monkeypatch)
    count_before = [w for w in shown(wins[-1])[0] if w.endswith(" open")]
    panel.box.setText("Check the seal stock")
    panel.add_from_box()
    check(counts, wins, tree, {home})
    if browse_state == "hidden":
        assert app.browse.dirty  # drawn when it's shown, not now
    count_after = [w for w in shown(wins[-1])[0] if w.endswith(" open")]
    assert count_after and count_after != count_before  # its home's window counts it among its subtasks


def test_a_change_outside_today_still_draws_every_work_window(world, monkeypatch):
    """Only a Today change says what it reaches; any other draws every work window, as before."""
    app, panel, tree = world
    wins = open_windows(app, tree)
    counts = Counts(panel, wins, monkeypatch)
    app.browse.refresh(render=False)
    assert all(n == 1 for n in counts.work.values())


def test_log_progress_kept_draws_the_panel_once(world, monkeypatch):
    app, panel, tree = world
    app.browse.show_browse(view="today")
    settle()
    counts = Counts(panel, [], monkeypatch)
    app.progress_logged(None, "Logged.", False)
    assert counts.panel == 1
    app.browse.hide()
    counts.zero()
    app.progress_logged(None, "Logged.", False)
    assert counts.panel == 1


def test_the_list_is_whole_and_shown_after_a_draw(world):
    app, panel, tree = world
    panel.refresh()
    settle()
    assert panel.list_widget.isVisible() and panel.list_widget.updatesEnabled()
    assert all(r.isVisible() for r in panel.rows)
    assert {tree.task, tree.parent, tree.project, tree.other} <= {r.task_id for r in panel.rows}
