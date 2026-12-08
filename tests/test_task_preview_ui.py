"""A task's preview on hover in the Today side panel (release 5.200, the design workspace's
``docs/mods/today-work-preview-plan.md``, decisions 886 to 889), driven offscreen over the sample data: the card shows after
Windows' hover time on a row of Due in the next 7 days, a Today row and Now, and goes on leave, a press, a drag, a redraw and
the panel shrinking; it never takes the keyboard; a Due row's click, double-click and right-click are a Today row's; and
the panel keeps its tooltips while it isn't active."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QEnterEvent, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSystemTrayIcon, QWidget  # noqa: E402

from docrepo import capacity, current, db, edits, hotkey, preview, prompts  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import task_preview, today_panel, tokens  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
HOVER_MS = 400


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
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


@pytest.fixture
def panel(app):
    """The panel open and widened, with Due in the next 7 days unfolded."""
    db.set_state(app.ctx.conn, today_panel.DUE_OPEN_KEY, "1")
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    wide(panel)
    return panel


def wide(panel) -> None:
    panel.hover.open_wide()
    panel._update_state()
    QApplication.processEvents()


def due_rows(panel) -> list:
    return [w for w in panel.extras if isinstance(w, today_panel._DueRow) and w.isVisibleTo(panel)]


def enter(row) -> None:
    """The pointer comes onto ``row``."""
    row.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    QApplication.sendEvent(row, QEnterEvent(QPointF(4, 4), QPointF(4, 4), QPointF(4, 4)))


def leave(row) -> None:
    row.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))


def rest(panel) -> None:
    """Windows' hover time passes."""
    assert panel.preview.timer.isActive() and panel.preview.timer.interval() == HOVER_MS
    panel.preview.timer.stop()
    panel.preview._show()
    QApplication.processEvents()


def card_lines(panel) -> dict[str, str]:
    return {name: words for name, words, _tone in panel.preview.card.lines if name}


def a_due_task_row(panel):
    """A Due row for a task (not a key date's), its task under a project."""
    rows = [r for r in due_rows(panel) if r.findChildren(QPushButton, "tpLink")]
    assert rows, "the sample has tasks due in the next 7 days"
    return rows[0]


# ---- the card on a Due row (decisions 886 and 887) ----
def test_the_card_shows_after_the_hover_time_on_a_due_row(app, panel):
    row = a_due_task_row(panel)
    enter(row)
    assert panel.preview.task_id == row.task_id and not panel.preview.showing()  # armed, not yet shown
    rest(panel)
    card = panel.preview.card
    assert panel.preview.showing() and card.title.text() == Model(app.ctx.conn).task(row.task_id).title
    p = preview.facts(Model(app.ctx.conn), row.task_id, NOW.date())
    assert card.lines == [(f.name, f.text, f.tone) for f in p.rows(NOW.date())]
    assert {"Latest update", "Next"} <= set(card_lines(panel)) or "Last update" in card_lines(panel)


def test_the_card_is_beside_the_panel_on_its_inner_side(app, panel):
    row = a_due_task_row(panel)
    enter(row)
    rest(panel)
    card, to = panel.preview.card, panel._to  # where the panel is: still widening, it's where it's going
    top = to.y() + row.mapTo(panel, QPoint(0, 0)).y()
    gap = tokens.SIZE["preview_gap"]
    if panel.place_.side == "right":
        assert card.geometry().right() + 1 + gap == to.left()
    else:
        assert card.geometry().left() == to.right() + 1 + gap
    assert card.y() == top or card.geometry().bottom() == card.screen().availableGeometry().bottom()
    assert card.width() == tokens.SIZE["preview_width"]
    # As tall as its words: the title at the top, each fact's words level with its name, no room left over.
    edge = card.frameWidth()
    assert card.title.y() == edge + tokens.SPACE["m"] + tokens.SPACE["xs"] and card.height() == card.layout().sizeHint().height() + 2 * edge
    names = card.findChildren(QLabel, "previewName")
    facts = card.findChildren(QLabel, "previewFact")
    assert names and [n.y() for n in names] == [f.y() for f in facts]
    last = max(facts + [card.note] if card.note.isVisibleTo(card) else facts, key=lambda w: w.geometry().bottom())
    assert card.height() - 1 - last.geometry().bottom() == edge + tokens.SPACE["l"]


def test_a_rows_tooltip_is_its_preview(app, panel):
    """887: the card takes the place of a Due row's title tooltip; the days' and the links' stay (889)."""
    row = a_due_task_row(panel)
    title = row.findChildren(today_panel._Elided)[0]
    assert title.toolTip() == "" and row.toolTip() == ""
    assert all(b.toolTip() for b in row.findChildren(QPushButton, "tpLink"))
    assert all(d.toolTip() for d in row.findChildren(QLabel, "tpDue") if d.text())


@pytest.mark.parametrize("how", ["leave", "press", "drag", "redraw", "shrink", "page", "key"])
def test_the_card_goes(app, panel, how):
    row = a_due_task_row(panel)
    enter(row)
    rest(panel)
    assert panel.preview.showing()
    if how == "leave":
        leave(row)
    elif how == "press":
        QApplication.sendEvent(row, QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(4, 4), QPointF(row.mapToGlobal(QPoint(4, 4))),
                                                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    elif how == "drag":
        panel.drag_in()
    elif how == "redraw":
        panel.refresh()
    elif how == "shrink":
        panel.hover.contract()
        panel._update_state()
    elif how == "page":
        panel.open_detail(None, row.task_id)
    else:
        QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    assert not panel.preview.showing() and panel.preview.task_id is None


def test_shown_for_the_same_task_it_moves_at_once_and_its_owned_by_the_panel(app, panel):
    row = a_due_task_row(panel)
    enter(row)
    rest(panel)
    card = panel.preview.card
    area = card.screen().availableGeometry()
    panel.preview.show_for(QRect(area.left() + 300, area.top() + 50, 100, 20), row.task_id, "right")
    assert panel.preview.showing() and not panel.preview.timer.isActive()
    assert (card.x(), card.y()) == (area.left() + 400 + tokens.SIZE["preview_gap"], area.top() + 50)
    assert card.parent() is panel and card.isWindow()  # a window of its own, which goes with the panel


def test_a_rows_drag_takes_it_away(app, panel, monkeypatch):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, "T000008", "", NOW)
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, "T000012", "", NOW)
    app.browse.refresh(render=False)
    panel.refresh()
    wide(panel)
    row = next(r for r in panel.rows if r.task_id == "T000008")
    enter(row)
    rest(panel)
    seen = []
    monkeypatch.setattr(panel, "run_drag", lambda drag: seen.append(panel.preview.showing()))
    panel.start_row_drag(row)
    assert seen == [False]


def test_at_rest_it_waits_for_the_panel_to_widen(app, panel):
    """Resting on a row at rest arms nothing; once the panel widens under the pointer, the row it rests on is armed."""
    panel.hover.contract()
    panel._update_state()
    QApplication.processEvents()
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, "T000008", "", NOW)
    app.browse.refresh(render=False)
    panel.refresh()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    enter(row)
    assert panel.preview.task_id is None
    wide(panel)
    assert panel.preview.task_id == "T000008" and panel.preview.timer.isActive()


def test_it_never_takes_the_keyboard_or_the_mouse(app, panel):
    app.browse.show_browse("tasks")
    QApplication.processEvents()
    focus, active = QApplication.focusWidget(), QApplication.activeWindow()
    row = a_due_task_row(panel)
    enter(row)
    rest(panel)
    card = panel.preview.card
    assert card.isVisible()
    assert QApplication.focusWidget() is focus and QApplication.activeWindow() is active
    flags = card.windowFlags()
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus and flags & Qt.WindowType.WindowTransparentForInput
    assert card.windowType() == Qt.WindowType.ToolTip and card.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert all(w.focusPolicy() == Qt.FocusPolicy.NoFocus for w in [card, *card.findChildren(QWidget)])
    assert card.property("floating")  # the floating design: Windows' corners and edge as it shows (decision 862)


def test_it_follows_exclude_from_capture(app, panel, monkeypatch):
    """Decision 223's setting, on the card as on the panel."""
    asked = []
    monkeypatch.setattr(task_preview, "display_affinity", lambda w, exclude: asked.append((w, exclude)))
    excluded = replace(panel.settings, exclude_from_capture=True)
    monkeypatch.setattr(type(panel), "settings", property(lambda _self: excluded))
    row = a_due_task_row(panel)
    enter(row)
    rest(panel)
    assert asked == [(panel.preview.card, True)]


# ---- Today rows and Now (decision 887) ----
def test_a_today_row_previews_its_task_in_place_of_its_tooltip(app, panel):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, "T000008", "", datetime(2026, 10, 5, 9, 0))
    app.browse.refresh(render=False)
    panel.refresh()
    wide(panel)
    row = next(r for r in panel.rows if r.task_id == "T000008")
    assert row.toolTip() == "" and row.tile.toolTip() == ""  # its spots keep theirs (the circle, the marks, the days)
    enter(row)
    rest(panel)
    m = Model(app.ctx.conn)
    p = preview.facts(m, "T000008", NOW.date())
    assert panel.preview.card.lines == [(f.name, f.text, f.tone) for f in p.rows(NOW.date())]
    if p.project:
        assert card_lines(panel)["Project"] == p.project  # 772's project is in the card
    note = panel.preview.card.note
    assert note.isVisibleTo(panel.preview.card) and note.text().startswith("On Today since ")


def test_a_note_on_today_keeps_its_tooltip_and_has_no_card(app, panel):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, None, "Sign the sheets", NOW)
    app.browse.refresh(render=False)
    panel.refresh()
    wide(panel)
    row = next(r for r in panel.rows if r.task_id is None)
    enter(row)
    assert panel.preview.task_id is None and row.title_label.toolTip().startswith("Sign the sheets")


def test_now_previews_its_task(app, panel):
    current.start(app.ctx.conn, "T000008")
    panel.refresh()
    wide(panel)
    enter(panel.now_row)
    rest(panel)
    assert panel.preview.card.title.text() == Model(app.ctx.conn).task("T000008").title
    assert panel.preview.card.note.text() == "Not on Today"


# ---- a Due row's clicks (decision 888) ----
def _click(row, double: bool = False) -> None:
    from PySide6.QtTest import QTest

    label = row.findChildren(today_panel._Elided)[0]
    if double:
        QTest.mouseDClick(label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label.rect().center())
    else:
        QTest.mouseClick(label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label.rect().center())


def _details(panel, row, monkeypatch) -> None:
    """The row's right-click menu, and its Details (release 5.235, decision 1040)."""
    def run(menu, at):
        next(a for a in menu.actions() if a.text().split("\t")[0] == "Details").trigger()

    monkeypatch.setattr(panel, "run_menu", run)
    QApplication.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4), row.mapToGlobal(QPoint(4, 4))))


def test_a_click_on_a_due_row_does_nothing_and_details_opens_it_with_add_to_today(app, panel, monkeypatch):
    """Since release 5.235 (decision 1040) a click on a Due row does nothing; its right-click menu's Details opens the detail,
    with Add to Today, as the click did."""
    row = a_due_task_row(panel)
    task = row.task_id
    _click(row)
    assert panel.detail_id() is None and panel.stack.currentIndex() == 0
    _details(panel, row, monkeypatch)
    assert panel.detail_id() == ("task", None, task) and panel.stack.currentIndex() == 1
    shown = {k for k, b in panel.detail_buttons.items() if b.isVisibleTo(panel)}
    assert shown == {"back", "add", "edit", "browse"}
    panel.detail_buttons["add"].click()
    item = next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == task)
    assert panel.detail_id() == ("task", item, task)  # its Today row's detail now
    shown = {k for k, b in panel.detail_buttons.items() if b.isVisibleTo(panel)}
    assert shown == {"back", "done", "remove", "edit", "browse"}


def test_a_today_rows_detail_is_as_it_was(app, panel):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, "T000008", "", NOW)
    app.browse.refresh(render=False)
    panel.refresh()
    row = next(r for r in panel.rows if r.task_id == "T000008")
    panel.open_detail(row.item_id)
    shown = {k for k, b in panel.detail_buttons.items() if b.isVisibleTo(panel)}
    assert shown == {"back", "done", "remove", "edit", "browse"}


def test_a_double_click_on_a_due_row_opens_its_workspace(app, panel, monkeypatch):
    from docrepo.ui import task_open

    opened = []
    monkeypatch.setattr(task_open, "open_task", lambda browse, task_id, other=False: opened.append(task_id))
    row = a_due_task_row(panel)
    _click(row, double=True)
    assert opened == [row.task_id]  # the work window knows its task is on Today itself (release 5.227, decision 1154)


def test_a_right_click_on_a_due_row_is_the_tiles_menu(app, panel, monkeypatch):
    shown = []
    monkeypatch.setattr(panel, "run_menu", lambda menu, at: shown.append([a.text().split("\t")[0] for a in menu.actions() if a.text()]))
    row = a_due_task_row(panel)
    QApplication.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4), row.mapToGlobal(QPoint(4, 4))))
    lines = shown[0]
    assert {"Add to Today", "Later…", "Work on it"} <= set(lines) and "Done for today" not in lines
    assert lines.index("Work on it") < lines.index("Add to Today") < lines.index("Later…") < lines.index("Details")  # its own after the tile's first


def test_a_key_dates_row_does_the_same_for_its_task(app, panel, monkeypatch):
    """A key date's row previews its task, and its clicks are its task's; its whole words are under the card's facts."""
    from docrepo import tasks

    tasks.set_key_dates(app.ctx.conn, "T000012", [tasks.KeyDateRow(None, "2026-10-10", "Crane on site")], at=NOW, via="test")
    app.browse.refresh(render=False)
    panel.refresh()
    wide(panel)
    row = next((r for r in due_rows(panel) if r.task_id == "T000012" and not r.findChildren(QPushButton, "tpLink")), None)
    assert row is not None
    enter(row)
    rest(panel)
    assert panel.preview.card.title.text() == Model(app.ctx.conn).task("T000012").title
    assert panel.preview.card.note.text().startswith("Crane on site, ")
    _click(row)
    assert panel.detail_id() is None  # a click does nothing since release 5.235 (decision 1040)
    _details(panel, row, monkeypatch)
    assert panel.detail_id()[2] == "T000012"


# ---- the panel's own tooltips (decision 889) ----
def test_the_panel_shows_its_tooltips_while_it_isnt_active(app, panel):
    assert panel.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)


# ---- the card itself ----
def test_the_card_is_placed_where_there_is_room(qapp):
    card = task_preview.PreviewCard()
    try:
        area = card.screen().availableGeometry()
        card.place(QRect(area.left() + 4, area.top() + 40, 200, 30), "left")  # no room on the left: the right
        assert card.x() == area.left() + 4 + 200 + tokens.SIZE["preview_gap"]
        card.place(QRect(area.right() - 200, area.bottom() - 4, 200, 30), "right")  # no room on the right or below
        assert card.geometry().right() < area.right() - 200 and card.geometry().bottom() <= area.bottom()
    finally:
        card.deleteLater()


def test_the_cards_words_are_plain_text(qapp):
    """A title or an update is the owner's words: never read as markup."""
    card = task_preview.PreviewCard()
    try:
        p = preview.Preview("T1", "<b>Pump</b> & seals", "", "", "Latest update", "<i>x</i>", None, "", False, ())
        card.fill(p, NOW.date())
        assert card.title.textFormat() == Qt.TextFormat.PlainText and card.title.text() == "<b>Pump</b> & seals"
        assert all(w.textFormat() == Qt.TextFormat.PlainText for w in card.findChildren(QLabel))
    finally:
        card.deleteLater()


def test_the_cards_rules_are_in_both_themes():
    for theme in ("light", "dark"):
        tokens.use(theme)
        try:
            sheet = tokens.qss()
            assert f"QFrame#taskPreview {{ background: {tokens.colour('content')}; border: 1px solid {tokens.colour('stroke_strong')}" in sheet
            assert f'QLabel#previewFact[tone="late"] {{ color: {tokens.colour("critical")}; }}' in sheet
        finally:
            tokens.use("light")
