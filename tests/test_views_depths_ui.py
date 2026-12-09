"""A task reached the same way in every view (release 5.228, the design workspace's ``docs/mods/views-standard-plan.md``,
standard 956 and decisions 1011 to 1013), driven offscreen over the made-up sample data: the Timeline's double-click and
Enter open the task as Settings' Open a task in says, Shift the other way, its right-click is the tile's menu and its card
shows at rest but not in a drag; a key date's row's card has the key date as its note; the side panel's Done today rows
open on a double-click and have the tile's menu, and a task under Now that isn't on Today has Details; the quick summary's
agenda item opens its task; Find files' task record has the tile's menu; a chain card opens on Enter; a discarded task's
row opens nothing; the menu's first line follows Settings, Work on it third; a Saved file result opens the file and a
Notes result its words; and a task's link on a page shows its card at rest."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QKeyEvent, QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, current, db, edits, hotkey, prompts, search, tasks  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.tasks import KeyDateRow  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import task_open, task_preview, today_panel  # noqa: E402
from docrepo.ui import task_tile as tile_ui  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import page_commands  # noqa: E402
from docrepo.ui.quick_summary import QuickSummary  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE, NOTE_ROLE, OPENS_ROLE  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR, IMPELLER, INSTALL, RIGGING, HOLIDAY = "T000001", "T000002", "T000008", "T000012", "T000016"
TOM, MEETING = "P003", "T000010"
HOVER_MS = 400


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    return AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)


@pytest.fixture
def browse(ctx):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1440, 900)
    settle()
    yield w
    w.task_cards.hide()
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


@pytest.fixture
def plain(monkeypatch):
    """No Shift held, whatever the keyboard here says."""
    monkeypatch.setattr(task_open, "query_modifiers", lambda: Qt.KeyboardModifier.NoModifier)


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def labels(menu: QMenu) -> list[str]:
    return [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator() and a.text()]


def rest(cards) -> None:
    """Windows' hover time passes."""
    p = cards.preview
    assert p.timer.isActive() and p.timer.interval() == task_preview.windows_hover_ms()
    p.timer.stop()
    p._show()
    settle()


def opened_on(browse, task_id: str) -> str:
    """Where ``task_id`` was opened: "work window", "page" or "" (neither)."""
    if workspace_ui.opened(browse, task_id) is not None:
        return "work window"
    return "page" if browse.sel == ("task", task_id) else ""


# ---- the Timeline (rows 1 to 4) ----
def timeline(browse):
    browse.set_view("timeline")
    settle()
    return browse.timeline, browse.timeline.chart


def row_point(chart, task_id: str, x: float) -> QPoint:
    top = chart.top_of(task_id)
    assert top is not None, task_id
    return QPoint(int(x), top + chart.ROW_H // 2)


def test_the_timelines_double_click_opens_as_settings_say(browse, plain):
    """Row 2: a double-click opens the task, its work window as Settings start; Edit task is on the menu, Q Quick edit."""
    view, chart = timeline(browse)
    QTest.mouseDClick(chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, row_point(chart, IMPELLER, 300))
    settle()
    assert opened_on(browse, IMPELLER) == "work window"


def test_the_timelines_enter_opens_as_settings_say_and_shift_the_other_way(browse, monkeypatch):
    """Row 1: Enter opens the picked row's task as Settings say (its work window), Shift+Enter the other way (its page)."""
    view, chart = timeline(browse)
    view._pick(IMPELLER)
    monkeypatch.setattr(task_open, "query_modifiers", lambda: Qt.KeyboardModifier.NoModifier)
    QTest.keyClick(chart, Qt.Key.Key_Return)
    settle()
    assert opened_on(browse, IMPELLER) == "work window"
    browse.work_windows[IMPELLER].close()  # the window, its notes saved
    settle()
    assert workspace_ui.opened(browse, IMPELLER) is None
    view, chart = timeline(browse)
    view._pick(IMPELLER)
    monkeypatch.setattr(task_open, "query_modifiers", lambda: Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(chart, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    settle()
    assert workspace_ui.opened(browse, IMPELLER) is None and (browse.view, browse.sel) == ("tasks", ("task", IMPELLER))


def test_the_open_task_button_opens_as_settings_say(browse, plain):
    view, chart = timeline(browse)
    view._pick(IMPELLER)
    assert "as Settings" in view.open_button.toolTip()
    view.open_button.click()
    settle()
    assert opened_on(browse, IMPELLER) == "work window"


def test_the_timelines_right_click_is_the_tiles_menu(browse, monkeypatch):
    """Row 3: the right-click on a row picks it and shows the tile's one menu, its two opening lines saying Enter."""
    shown = []
    monkeypatch.setattr(browse, "run_menu", lambda menu, at: shown.append(menu.actions()))
    view, chart = timeline(browse)
    at = row_point(chart, IMPELLER, 300)
    QApplication.sendEvent(chart, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, chart.mapToGlobal(at)))
    assert view.sel == IMPELLER and len(shown) == 1
    texts = [a.text() for a in shown[0] if not a.isSeparator() and a.text()]
    assert texts[:3] == ["Open its work window\tEnter", "Open its page\tShift+Enter", "Work on it\tW"]
    assert {"State", "Add to", "Edit"} <= {a.menu().title() for a in shown[0] if a.menu() is not None}


def move(widget, pos: QPoint, buttons=Qt.MouseButton.NoButton) -> None:
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), QPointF(widget.mapToGlobal(pos)), Qt.MouseButton.NoButton,
                                               buttons, Qt.KeyboardModifier.NoModifier))


def test_the_timelines_card_shows_at_rest_with_its_tooltip_as_its_note(browse):
    """Row 4: the pointer resting on a row arms its task's card; the rest of the row's tooltip is the card's note."""
    view, chart = timeline(browse)
    cards = browse.task_cards
    move(chart, row_point(chart, IMPELLER, 300))
    assert cards.preview.task_id == IMPELLER and cards.source is chart and not cards.showing()
    rest(cards)
    assert cards.showing() and cards.preview.card.title.text() == Model(browse.conn).task(IMPELLER).title
    move(chart, row_point(chart, IMPELLER, 340))  # along the same row: nothing new
    assert cards.showing()
    move(chart, QPoint(300, chart.height() - 2))  # off every row
    assert not cards.showing()


def test_the_timelines_card_never_shows_in_a_drag(browse):
    view, chart = timeline(browse)
    cards = browse.task_cards
    move(chart, row_point(chart, IMPELLER, 300), buttons=Qt.MouseButton.LeftButton)
    assert cards.source is not chart and not cards.preview.timer.isActive()


# ---- a key date's row (row 5) ----
def test_a_key_dates_row_is_a_tile_with_the_key_date_as_its_cards_note(browse, ctx):
    tasks.set_key_dates(ctx.conn, INSTALL, [KeyDateRow(None, "2026-10-12", "Target for trial preparations")], at=NOW, via="Browse tool")
    browse.refresh(render=False)
    browse.set_view("due")
    settle()
    item = next(i for i in browse.tree.items() if i.data(0, KEY_ROLE) == ("task", INSTALL) and "Target for trial" in (i.data(0, NOTE_ROLE) or ""))
    assert item.data(0, NOTE_ROLE) == "Target for trial preparations, by Mon 12 Oct"
    assert browse.tree.carded(browse.tree.indexFromItem(item))


# ---- a discarded task's row (row 13) ----
def test_a_discarded_tasks_row_opens_nothing(browse, ctx, plain):
    """Row 13: Enter and a double-click on a discarded task's row (in the Discarded view, say) open nothing."""
    edits.discard_task(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, HOLIDAY, "Made by mistake", NOW)
    browse.refresh(render=False)
    browse.set_view("tasks")
    settle()
    workspace_ui.open_row(browse, HOLIDAY)
    settle()
    assert workspace_ui.opened(browse, HOLIDAY) is None and browse.sel != ("task", HOLIDAY)
    workspace_ui.open_row(browse, RIGGING)  # a live one opens, as Settings say
    settle()
    assert workspace_ui.opened(browse, RIGGING) is not None


# ---- the menu's first lines (decision 1011, row 14) ----
def test_the_menus_first_line_follows_settings_and_opens_without_changing_now(browse):
    menu = QMenu()
    tile_ui.fill_menu(browse, RIGGING, menu)
    assert labels(menu)[:4] == ["Open its work window", "Open its page", "Work on it", "Add to Now"]
    assert "Now stays as it is" in menu.actions()[0].toolTip() and menu.defaultAction() is menu.actions()[0]
    menu.actions()[1].trigger()  # Open its page
    settle()
    assert (browse.view, browse.sel) == ("tasks", ("task", RIGGING)) and not current.is_on_now(browse.conn, RIGGING, browse.model())
    browse.ctx.settings.open_tasks_in = "page"
    other = QMenu()
    tile_ui.fill_menu(browse, RIGGING, other)
    assert labels(other)[:3] == ["Open its page", "Open its work window", "Work on it"]


def test_a_chain_cards_menu_has_its_work_window_first(browse):
    browse.ctx.settings.open_tasks_in = "page"
    menu = tile_ui.tile_menu(browse, RIGGING, None, work_first=True)
    assert labels(menu)[:3] == ["Open its work window", "Open its page", "Work on it"]


# ---- Find files (row 11) ----
def test_find_files_task_record_has_the_tiles_menu_after_its_own(browse):
    browse.open_task_view(REACTOR)
    view = browse.task_views[REACTOR]
    view.set_kind("task")
    i = next(n for n, r in enumerate(view.list.rows) if r.record is not None and r.record.kind == "task")
    shown = []
    browse.run_menu = lambda menu, at: shown.append((labels(menu), menu.defaultAction()))
    view._row_menu(i, None)
    lines, default = shown[0]
    assert lines[:2] == ["Show what's in it", "Find files"] and default is not None and default.text().startswith("Show what's in it")
    assert lines[2:5] == ["Open its work window", "Open its page", "Work on it"]
    view.close()


# ---- the chain (row 12) ----
def test_a_chain_cards_enter_opens_its_work_window_and_up_down_step(browse, plain):
    workspace_ui.open_workspace(browse, RIGGING)
    settle()
    w = workspace_ui.opened(browse, RIGGING)  # its workspace, in its work window
    order = w.chain.card_order()
    assert len(order) >= 2
    stops = [c for c in order if c.focusPolicy() & Qt.FocusPolicy.TabFocus]
    assert stops == [w.chain.cards[RIGGING]]  # one Tab stop: this task's
    first = order[0]
    w.chain.step(w.chain.cards[RIGGING], -order.index(w.chain.cards[RIGGING]))
    QApplication.sendEvent(first, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier))
    settle()
    assert [c for c in order if c.focusPolicy() & Qt.FocusPolicy.TabFocus] == [order[1]]
    parent = next(c for c in order if c.task_id != RIGGING)
    QApplication.sendEvent(parent, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    settle()
    assert workspace_ui.opened(browse, parent.task_id) is not None and workspace_ui.opened(browse, RIGGING) is w


# ---- search results (decision 1012, row 15) ----
def run_search(browse, text: str) -> None:
    browse.search_box.setText(text)
    browse._run_search()
    settle()


def test_a_saved_files_result_opens_its_file_on_a_double_click_and_enter(browse, ctx, monkeypatch):
    """Decision 1012: a Saved file result opens the file, as File search's Enter does (through ``opener.start``, which
    the tests' stand-in takes); its click is still its task's page, and its tooltip says both."""
    from docrepo import opener

    started = []
    monkeypatch.setattr(page_commands, "PICTURE_STARTER", started.append)
    run_search(browse, "datasheet rev")
    item = next(i for i in browse.tree.items() if i.data(0, KEY_ROLE) == ("task", REACTOR) and i.data(0, OPENS_ROLE) is not None)
    assert "Double-click or Enter: the file" in item.toolTip(0)
    f = next(c for c in browse.model().copies if c.task == REACTOR and "datasheet" in c.name.lower())
    path = ctx.data_root / "Tasks" / f.task / "Files" / ("_old versions" if f.old else "") / f.name
    assert opener.openable(str(path))
    if not path.exists():  # the sample's saved files aren't made: a made-up one where it would be
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"made up")
    browse.double_click(item)
    assert started == [str(path)] and workspace_ui.opened(browse, REACTOR) is None
    browse.tree.setCurrentItem(item)
    QTest.keyClick(browse.tree, Qt.Key.Key_Return)
    assert started == [str(path)] * 2


def test_a_saved_files_result_that_is_gone_says_so(browse):
    said = []
    browse.say = lambda text, error=False, **k: said.append((text, error))
    page_commands.open_saved_copy(browse, "999999")
    assert said == [("That saved file isn't there any more.", True)]


def test_a_notes_result_goes_to_its_words(browse, ctx):
    browse.go_task(INSTALL)
    settle()
    notes = browse.task_pane.notes
    text = notes.toPlainText()
    words = next(w for w in text.split() if len(w) > 6 and w.isalpha())
    page_commands.open_notes_words(browse, INSTALL, words)
    settle()
    assert browse.sel == ("task", INSTALL) and words.lower() in notes.textCursor().block().text().lower()


def test_a_saved_file_and_a_notes_result_say_so_in_their_tooltips(browse):
    from docrepo.ui.lists.documents import FOUND_TIPS

    assert "Double-click or Enter: the file" in FOUND_TIPS["Saved file"]
    assert "Double-click or Enter: where the words are" in FOUND_TIPS["Notes"]
    r = search.Result("Saved file", "task", INSTALL, "x.pdf", "In it", found="7")
    assert browse._opens(r) is not None
    assert browse._opens(search.Result("Task", "task", INSTALL, "x", "y")) is None


# ---- a task's link on a page (956's rule) ----
def link_at(view, prefix: str = "task:") -> tuple[QPoint, str] | None:
    """A point on the first link starting ``prefix`` in ``view``, in its viewport, and the link."""
    doc = view.document()
    cur = QTextCursor(doc)
    for pos in range(1, doc.characterCount()):
        cur.setPosition(pos)
        href = cur.charFormat().anchorHref()
        if href.startswith(prefix):
            here = QTextCursor(doc)
            here.setPosition(pos - 1)
            rect = view.cursorRect(here)
            point = QPoint(rect.right() + 3, rect.center().y())
            if view.anchorAt(point) == href:
                return point, href
    return None


def test_a_tasks_link_on_a_page_shows_its_card_at_rest(browse):
    browse.go_task(INSTALL)
    settle()
    hit = next(((v, link_at(v)) for v in browse.task_pane.views() if link_at(v) is not None), None)
    assert hit is not None, "the task page has a subtask's link"
    view, (point, href) = hit
    cards = browse.task_cards
    move(view.viewport(), point)
    assert cards.preview.task_id == href.removeprefix("task:") and cards.source is view
    rest(cards)
    assert cards.showing()
    move(view.viewport(), QPoint(2, 2))
    assert not cards.showing()


# ---- the quick summary's agenda (row 10) ----
def test_an_agenda_items_task_opens_on_a_click_and_has_the_tiles_menu(ctx, browse, monkeypatch, plain):
    opened: list = []
    monkeypatch.setattr(task_open, "open_task", lambda b, task_id, other=False: opened.append((task_id, other)))
    app = types.SimpleNamespace(ctx=ctx, browse=browse, show_browse=lambda view=None, task=None: None)
    w = QuickSummary(app)
    try:
        w.open_it(None, f"agenda:{MEETING}")
        settle()
        body = w.agenda_bodies.get(MEETING) or w.agenda_body
        sec = w.view.section(f"agenda:{MEETING}") or w.view.section("agenda")
        assert sec is not None and body is not None
        rows = [a for a in sec.agenda if a.task]
        assert rows, "the sample's agenda has an item for a task"
        body.link.emit(f"task:{rows[0].task}")
        assert opened == [(rows[0].task, False)]
        shown = []
        real = tile_ui.tile_menu

        def made(browse_, task_id, parent, *a, **k):  # the tile's menu, read and not shown (its exec would wait for a click)
            menu = real(browse_, task_id, parent, *a, **k)
            shown.append((task_id, labels(menu)))
            menu.deleteLater()
            return None

        monkeypatch.setattr(tile_ui, "tile_menu", made)
        body.menu.emit(f"task:{rows[0].task}", QPoint(0, 0))
        assert shown and shown[0][0] == rows[0].task and shown[0][1][0] == "Open its work window"
    finally:
        w.hide()
        w.deleteLater()


# ---- the side panel (rows 7 and 8) ----
@pytest.fixture
def capture_app(qapp, data_root, fs, monkeypatch):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, settings, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    monkeypatch.setattr(today_panel, "windows_hover_ms", lambda: HOVER_MS)
    a = CaptureApp(qapp, ctx)
    yield a
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.preview.hide()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    for win in list(a.browse.work_windows.values()):
        win.close()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


def panel_of(app):
    db.set_state(app.ctx.conn, today_panel.DONE_OPEN_KEY, "1")
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    panel.hover.open_wide()
    panel._update_state()
    QApplication.processEvents()
    return panel


def done_rows(panel) -> list:
    return [w for w in panel.extras if isinstance(w, today_panel._DoneRow)]


def done_today(app, task_id: str) -> int:
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, task_id, "", NOW)
    item = next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == task_id)
    edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, item, "Done", NOW)
    return item


def test_a_done_rows_double_click_opens_it_and_its_right_click_is_the_tiles_menu(capture_app, monkeypatch):
    item = done_today(capture_app, RIGGING)
    panel = panel_of(capture_app)
    row = next(r for r in done_rows(panel) if r.item_id == item)
    assert row.task_id == RIGGING and row.preview_task == RIGGING and row.preview_note.startswith("Done at ")
    opened = []
    monkeypatch.setattr(task_open, "open_task", lambda browse, task_id, other=False: opened.append(task_id))
    label = row.findChildren(today_panel._Elided)[0]
    QTest.mouseClick(label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label.rect().center())
    assert opened == [] and panel._detail is None  # a click does nothing (decision 1040)
    QTest.mouseDClick(label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label.rect().center())
    assert opened == [RIGGING]
    shown = []
    monkeypatch.setattr(panel, "run_menu", lambda menu, at: shown.append(labels(menu)))
    QApplication.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4), row.mapToGlobal(QPoint(4, 4))))
    lines = shown[0]
    assert lines[0] == "Open its work window" and "Back on Today" in lines and "Details" in lines and "State" in lines
    # Its own lines under the two that open it and Work on it (decision 1011), before the rest of the tile's.
    assert lines.index("Add to Now") < lines.index("Back on Today") < lines.index("Details") < lines.index("State")
    assert row.findChild(QPushButton, "tpLink").text() == "Back on Today"
    assert row not in panel.drop_targets()  # it's done: no drop, as before (the spec's side panel)


def test_a_done_notes_row_has_back_on_today_alone(capture_app, monkeypatch):
    conn = capture_app.ctx.conn
    edits.add_to_today(conn, capture_app.ctx.data_root, capture_app.ctx.fs, None, "Call the vendor back", NOW)
    item = next(a.id for a in Model(conn).today_items() if not a.subject)
    edits.close_today_item(conn, capture_app.ctx.data_root, capture_app.ctx.fs, item, "Done", NOW)
    panel = panel_of(capture_app)
    row = next(r for r in done_rows(panel) if r.item_id == item)
    shown = []
    monkeypatch.setattr(panel, "run_menu", lambda menu, at: shown.append(labels(menu)))
    QApplication.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4), row.mapToGlobal(QPoint(4, 4))))
    assert shown == [["Back on Today"]]


def test_a_now_row_off_today_has_details(capture_app, monkeypatch):
    current.start(capture_app.ctx.conn, INSTALL)
    panel = panel_of(capture_app)
    shown = []

    def run(menu, at):
        shown.append(labels(menu))
        next(a for a in menu.actions() if a.text().split("\t")[0] == "Details").trigger()

    monkeypatch.setattr(panel, "run_menu", run)
    row = panel.now_row
    QApplication.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4), row.mapToGlobal(QPoint(4, 4))))
    # On Now, so Stop working on it first (decision 950), then the two ways to open it (1011), and Details (row 7).
    assert shown and shown[0][:3] == ["Stop working on it", "Open its work window", "Open its page"] and "Details" in shown[0]
    assert panel._detail is not None
