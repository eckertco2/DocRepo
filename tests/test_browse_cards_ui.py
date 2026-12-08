"""A task's card on every task tile in the browse window (release 5.218, the design workspace's
``docs/mods/card-and-now-plan.md``, decisions 942 to 946), driven offscreen over the sample data: the pointer resting on a
task tile's row in a list arms the card, which shows after Windows' hover time beside the row with the task's facts; a
row that isn't a tile, a scroll, a key, a press, the list left or another view takes it away; the hit spots keep their
tooltips and the rest of the row's is the card's, its own words in the card's note; Priorities' cards and the workspace's
chain cards arm it; the card never takes the keyboard; and Settings' switch off brings every tooltip back, in the side
panel too."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QEnterEvent, QHelpEvent, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, edits, preview, tasks  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import browse_cards, task_preview, today_panel, tokens, tree_view  # noqa: E402
from docrepo import wheels_config as wc  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE, LINE_ROLE, NOTE_ROLE, TICKS_W, Line  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR, RIGGING, VENDOR, HOLIDAY = "T000001", "T000012", "T000009", "T000016"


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
    opened(w)
    yield w
    w.task_cards.hide()
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def item_of(browse, task_id: str):
    """``task_id``'s row, in sight (the fixture opens every row, so nothing has to scroll)."""
    item = next(i for i in browse.tree.items() if i.data(0, KEY_ROLE) == ("task", task_id))
    assert browse.tree.viewport().rect().contains(browse.tree.visualItemRect(item)), "the row is in sight"
    return item


def opened(browse) -> None:
    """Every row of the list shown opened."""
    with browse.tree.building():
        browse.tree.expandAll()
    settle()


def body(browse, item) -> QPoint:
    """A point on a row's body, clear of its spots (the circle, the ticks, the marks and the priority's edge)."""
    rect = browse.tree.visualItemRect(item)
    return QPoint(rect.left() + 150, rect.center().y())


def move(tree, pos: QPoint, buttons=Qt.MouseButton.NoButton) -> None:
    """The pointer moves to ``pos`` in the list's viewport."""
    view = tree.viewport()
    QApplication.sendEvent(view, QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), QPointF(view.mapToGlobal(pos)), Qt.MouseButton.NoButton,
                                             buttons, Qt.KeyboardModifier.NoModifier))


def rest(browse, cards=None) -> None:
    """Windows' hover time passes (on ``cards``, a work window's, or the browse window's)."""
    p = (cards or browse.task_cards).preview
    assert p.timer.isActive() and p.timer.interval() == task_preview.windows_hover_ms()
    p.timer.stop()
    p._show()
    settle()


def card_lines(browse) -> list:
    return browse.task_cards.preview.card.lines


def facts(browse, task_id: str) -> list:
    p = preview.facts(Model(browse.conn), task_id, NOW.date())
    return [(f.name, f.text, f.tone) for f in p.rows(NOW.date())]


def resting_on(browse, task_id: str):
    """The pointer rests on ``task_id``'s row of the list shown, and the hover time passes."""
    item = item_of(browse, task_id)
    move(browse.tree, body(browse, item))
    assert browse.task_cards.preview.task_id == task_id and not browse.task_cards.showing()  # armed, not yet shown
    rest(browse)
    return item


# ---- a list's tile row (decisions 942 and 943) ----
def test_resting_on_a_task_tree_row_shows_its_card_beside_the_row(browse):
    focus = QApplication.focusWidget()
    item = resting_on(browse, RIGGING)
    cards = browse.task_cards
    card = cards.preview.card
    assert cards.showing() and card.title.text() == Model(browse.conn).task(RIGGING).title
    assert card_lines(browse) == facts(browse, RIGGING) and ("Project", "Reactor impeller upgrade", "") in card_lines(browse)
    anchor = browse_cards.row_rect(browse.tree, item)
    gap, w = tokens.SIZE["preview_gap"], tokens.SIZE["preview_width"]
    area = card.screen().availableGeometry()
    right = anchor.right() + 1 + gap
    assert card.x() == (right if right + w <= area.right() + 1 else anchor.left() - gap - w)  # the right, else the left
    assert card.y() == anchor.top() or card.geometry().bottom() == area.bottom()
    assert card.parent() is browse  # the browse window owns it (decision 943)
    assert QApplication.focusWidget() is focus and not card.isActiveWindow()  # it never takes the keyboard


def test_moving_on_a_row_keeps_its_time_and_another_row_starts_again(browse):
    item = item_of(browse, RIGGING)
    move(browse.tree, body(browse, item))
    cards = browse.task_cards
    timer_id = cards.preview.timer.timerId()
    move(browse.tree, body(browse, item) + QPoint(40, 0))
    assert cards.preview.task_id == RIGGING and cards.preview.timer.timerId() == timer_id  # still the same hover time
    move(browse.tree, body(browse, item_of(browse, VENDOR)))
    assert cards.preview.task_id == VENDOR


def test_a_row_that_isnt_a_task_tile_takes_it_away(browse):
    browse.search_box.setText("crane booking")
    browse._run_search()
    settle()
    keys = browse.tree.keys()
    assert ("capture", "C000013") in keys
    capture = next(i for i in browse.tree.items() if i.data(0, KEY_ROLE) == ("capture", "C000013"))
    assert not browse.tree.carded(browse.tree.indexFromItem(capture))
    browse.search_box.setText("Rigging plan")
    browse._run_search()
    settle()
    task = next(i for i in browse.tree.items() if i.data(0, KEY_ROLE) == ("task", RIGGING))
    others = [i for i in browse.tree.items() if (i.data(0, KEY_ROLE) or ("",))[0] == "capture"]
    assert isinstance(task.data(0, LINE_ROLE), Line) and task.data(0, LINE_ROLE).tile and others
    move(browse.tree, body(browse, task))
    rest(browse)
    assert browse.task_cards.showing()
    assert browse.task_cards.preview.card.note.text() == task.data(0, LINE_ROLE).second  # a search row's second line (944)
    move(browse.tree, body(browse, others[0]))
    assert not browse.task_cards.showing() and browse.task_cards.preview.task_id is None


@pytest.mark.parametrize("how", ["scroll", "key", "press", "leave", "drawn", "view", "button held", "deactivate"])
def test_it_goes(browse, how):
    item = resting_on(browse, RIGGING)
    tree = browse.tree
    if how == "scroll":
        tree.verticalScrollBar().valueChanged.emit(1)
    elif how == "key":
        QApplication.sendEvent(tree, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier))
    elif how == "press":
        at = QPointF(body(browse, item))
        QApplication.sendEvent(tree.viewport(), QMouseEvent(QEvent.Type.MouseButtonPress, at, QPointF(tree.viewport().mapToGlobal(at.toPoint())),
                                                            Qt.MouseButton.RightButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier))
    elif how == "leave":
        QApplication.sendEvent(tree, QEvent(QEvent.Type.Leave))
    elif how == "drawn":
        browse.render_list()
    elif how == "view":
        browse.set_view("people")
    elif how == "button held":
        move(tree, body(browse, item_of(browse, VENDOR)), Qt.MouseButton.LeftButton)
    elif how == "deactivate":
        QApplication.sendEvent(browse, QEvent(QEvent.Type.WindowDeactivate))
    settle()
    assert not browse.task_cards.showing() and browse.task_cards.preview.task_id is None


def test_after_a_press_it_waits_for_the_pointer_to_move_onto_a_row_again(browse):
    item = resting_on(browse, RIGGING)
    QApplication.sendEvent(browse.tree, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier))
    move(browse.tree, body(browse, item) + QPoint(20, 0))  # the same row: nothing comes back
    assert browse.task_cards.preview.task_id is None
    move(browse.tree, body(browse, item_of(browse, VENDOR)))
    assert browse.task_cards.preview.task_id == VENDOR


def test_it_doesnt_arm_while_the_window_isnt_active_or_a_popup_is_open(browse, monkeypatch):
    monkeypatch.setattr(BrowseWindow, "isActiveWindow", lambda self: False)
    move(browse.tree, body(browse, item_of(browse, RIGGING)))
    assert browse.task_cards.preview.task_id is None


# ---- the spots and the tooltips (decision 944) ----
def help_at(tree, pos: QPoint) -> str | None:
    """What a tooltip at ``pos`` says: the delegate's own words, "" when it hides the tooltip, None when it shows none."""
    said: list[str] = []
    fake = SimpleNamespace(showText=lambda _at, text, _w=None: said.append(text), hideText=lambda: said.append(""))
    view = tree.viewport()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tree_view, "QToolTip", fake)
        QApplication.sendEvent(view, QHelpEvent(QEvent.Type.ToolTip, pos, view.mapToGlobal(pos)))
    return said[-1] if said else None


def test_over_the_depth_ticks_the_ticks_tooltip_not_the_card(browse, ctx):
    edits.add_to_today(ctx.conn, ctx.data_root, ctx.fs, RIGGING, "", NOW)
    browse.refresh()
    browse.set_view("today")
    settle()
    item = item_of(browse, RIGGING)
    line = item.data(0, LINE_ROLE)
    assert line.depth == 2
    rect = browse.tree.visualItemRect(item)
    ticks = QPoint(rect.left() + browse.tree.cell_pad + 2 + TICKS_W // 2, rect.center().y())
    move(browse.tree, ticks)
    assert browse.task_cards.preview.task_id is None  # no card over the ticks
    assert help_at(browse.tree, ticks) == line.depth_tip  # their own tooltip
    move(browse.tree, body(browse, item))
    assert browse.task_cards.preview.task_id == RIGGING
    assert help_at(browse.tree, body(browse, item)) == ""  # the row's tooltip is the card's
    assert item.toolTip(0).startswith("Reactor impeller upgrade › Installation › Rigging plan")  # its data stays (screen readers)


def test_the_today_views_row_has_its_own_words_as_the_note(browse, ctx):
    edits.add_to_today(ctx.conn, ctx.data_root, ctx.fs, RIGGING, "", datetime(2026, 10, 6, 9, 0))
    browse.refresh()
    browse.set_view("today")
    settle()
    item = resting_on(browse, RIGGING)
    assert item.data(0, NOTE_ROLE) == "Added Tue 6 Oct"
    assert browse.task_cards.preview.card.note.text() == "Added Tue 6 Oct" and browse.task_cards.preview.card.note.isVisible()


def test_the_now_row_says_working_on_it(browse, ctx):
    from docrepo import current

    edits.add_to_today(ctx.conn, ctx.data_root, ctx.fs, RIGGING, "", NOW)
    current.start(ctx.conn, RIGGING)
    browse.refresh()
    browse.set_view("today")
    settle()
    resting_on(browse, RIGGING)
    assert browse.task_cards.preview.card.note.text().startswith(browse_cards.NOW_NOTE)


# ---- Priorities' cards and the workspace's chain (decision 942) ----
def enter(w) -> None:
    w.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    QApplication.sendEvent(w, QEnterEvent(QPointF(4, 4), QPointF(4, 4), QPointF(4, 4)))


def leave(w) -> None:
    w.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    QApplication.sendEvent(w, QEvent(QEvent.Type.Leave))


def test_a_priorities_card_arms_it_and_keeps_no_tooltip(browse):
    browse.set_view("priorities")
    settle()
    card = browse.priorities.cards[RIGGING]
    assert card.toolTip() == ""
    enter(card)
    assert browse.task_cards.preview.task_id == RIGGING
    rest(browse)
    shown = browse.task_cards.preview.card
    assert shown.lines == facts(browse, RIGGING) and shown.y() == card.mapToGlobal(QPoint(0, 0)).y()
    leave(card)
    assert not browse.task_cards.showing()


def test_a_row_inside_a_parents_card_shows_its_own_task_with_its_priority(browse):
    browse.set_view("priorities")
    browse.priorities._set("show_what", "parents")
    settle()
    rows = [r for rs in browse.priorities.rows.values() for r in rs]
    assert rows, "the sample has a parent's card with subtasks inside it in Parents"
    row = rows[0]
    assert row.toolTip() == ""
    holder = browse.priorities.cards[row.holder]
    enter(holder)
    enter(row)
    assert browse.task_cards.preview.task_id == row.task_id and browse.task_cards.preview._note.startswith("Priority: ")
    leave(row)  # back on its parent's card
    assert browse.task_cards.preview.task_id == holder.task_id


def test_a_chain_card_arms_it(browse):
    workspace_ui.open_workspace(browse, RIGGING)
    settle()
    w = workspace_ui.opened(browse)
    cards = w.window().cards  # the work window's own (release 5.227): its card floats over it, not the browse window
    card = w.chain.cards[REACTOR]
    assert card.tile.previewed and card.tile.toolTip() == "" and cards is not browse.task_cards
    enter(card)
    assert cards.preview.task_id == REACTOR and browse.task_cards.preview.task_id is None
    rest(browse, cards)
    assert cards.showing() and cards.preview.card.lines == facts(browse, REACTOR) and cards.preview.parent() is w.window()
    leave(card)
    assert not cards.showing()


# ---- the switch (decision 945) ----
def test_the_switch_off_shows_the_old_tooltips_and_no_card(browse, ctx):
    ctx.settings.task_cards = False
    browse.render_list()
    opened(browse)
    item = item_of(browse, RIGGING)
    move(browse.tree, body(browse, item))
    assert browse.task_cards.preview.task_id is None
    said = help_at(browse.tree, body(browse, item))
    assert said is None or said.startswith(item.toolTip(0))  # its path, as before (Qt's own tooltip, or with its priority)
    assert not browse.tree.carded(browse.tree.indexFromItem(item))
    browse.set_view("priorities")
    settle()
    assert browse.priorities.cards[RIGGING].toolTip().startswith("Rigging plan\n")
    enter(browse.priorities.cards[RIGGING])
    assert browse.task_cards.preview.task_id is None
    workspace_ui.open_workspace(browse, RIGGING)
    settle()
    assert not workspace_ui.opened(browse).chain.cards[REACTOR].tile.previewed and workspace_ui.opened(browse).chain.cards[REACTOR].tile.toolTip()


def test_the_switch_in_the_settings_view(browse, ctx):
    browse.set_view("settings")
    view = browse.settings_view
    assert view.cards_on.isChecked()
    view.cards_on.setChecked(False)
    view.save()
    assert ctx.settings.task_cards is False and Settings.load(ctx.data_root).task_cards is False


@pytest.fixture
def panel(browse, monkeypatch):
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    edits.add_to_today(browse.conn, browse.ctx.data_root, browse.ctx.fs, RIGGING, "", datetime(2026, 10, 6, 9, 0))
    tasks.update_task(browse.conn, browse.ctx.settings, VENDOR, at=NOW, via="test", due="2026-10-12")  # due in the next 7 days
    db.set_state(browse.conn, today_panel.DUE_OPEN_KEY, "1")
    p = today_panel.TodayPanel(browse.ctx, browse, SimpleNamespace(config=wc.WheelsConfig(wheels=())))
    p.open_panel()
    p.hover.open_wide()  # widened, so Due in the next 7 days is drawn
    p._update_state()
    p.refresh()
    settle()
    yield p
    p.preview.hide()
    p.close_panel()
    p.deleteLater()


def test_the_side_panels_rows_with_the_switch_on_and_off(browse, panel):
    row = next(r for r in panel.rows if r.task_id == RIGGING)
    assert row.preview_task == RIGGING and row.toolTip() == "" and row.tile.toolTip() == ""
    due = [w for w in panel.extras if isinstance(w, today_panel._DueRow)]
    assert due and all(w.preview_task for w in due)
    browse.ctx.settings.task_cards = False
    panel.refresh()
    row = next(r for r in panel.rows if r.task_id == RIGGING)
    assert row.preview_task is None and "Reactor impeller upgrade" in row.toolTip()  # its project, as before 5.200
    assert "Rigging plan" in row.tile.toolTip() and "Reactor impeller upgrade" in row.tile.toolTip()
    due = [w for w in panel.extras if isinstance(w, today_panel._DueRow)]
    assert due and not any(w.preview_task for w in due)
    assert all(label.toolTip() for w in due for label in w.findChildren(today_panel._Elided))
    panel.hover.open_wide()
    panel._update_state()
    panel.preview_row(row)
    assert panel.preview.task_id is None  # no card


def test_the_panel_imports_the_hover_time_from_the_cards_module():
    assert today_panel.windows_hover_ms is task_preview.windows_hover_ms
    assert task_preview.windows_hover_ms() > 0
