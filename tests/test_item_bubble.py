"""An item to make's bubble (release 5.337, the design workspace's docs/mods/capture-two-parts-plan.md, decisions 1683 to 1687):
its keys, what it writes where, and what Save makes of it. Offscreen, over the sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date, datetime, timedelta  # noqa: E402

import pytest  # noqa: E402
from capture_kit import make_home, make_it_a_task, type_update  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, drafts, meetings, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo import tile_fields as tf  # noqa: E402
from docrepo.agenda import TODAY  # noqa: E402
from docrepo.tile_fields import Fields, Pick  # noqa: E402
from docrepo.ui import calendar_scope  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR = "T000001"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    messages: list[tuple[str, str]] = []
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: messages.append((t, m)), now=lambda: NOW)
    context.messages = messages  # type: ignore[attr-defined]
    yield context
    conn.close()


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.show_capture()
    w.activateWindow()
    QApplication.processEvents()
    yield w
    QApplication.processEvents()
    w._items_timer.stop()
    w.hide()
    w.deleteLater()


CTRL, CTRL_SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier, text: str = "") -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods, text))
    QApplication.processEvents()


def chain(w, *names: str, kinds: tuple[str, ...] = (), top: str | None = REACTOR) -> None:
    """Items to make, the lowest first, under ``top``."""
    w.set_task(top)
    w.task_box.set_chain([*({"make": n, "kind": k} for n, k in zip(names, kinds or ("task",) * len(names), strict=True)), {"task": top}],
                         task_there=top is not None)
    w.by_hand = True
    w.refresh()
    QApplication.processEvents()


def step(w, back: bool = False) -> None:
    """Ctrl+Tab, where the keyboard is: the box, or the bubble."""
    at = QApplication.focusWidget()
    assert at is not None
    key(at, Qt.Key.Key_Backtab if back else Qt.Key.Key_Tab, CTRL_SHIFT if back else CTRL)


def made(ctx, title: str):
    return next(t for t in Model(ctx.conn).tasks.values() if t.title == title)


def shown(w) -> list[str]:
    """The chips' words, the lowest first, whole."""
    return [c.property("whole") or c.text() for c in w.task_box.chips()]


def name_of(ctx, person: str) -> str:
    return ctx.model().people[person].name


# ---- the keys (decision 1683) ----
def test_ctrl_tab_steps_onto_each_chip_and_back_to_the_box(window):
    chain(window, "order seals", "pump trials")
    window.task_box.edit.setFocus()
    b = window.item_bubble
    step(window)
    assert b.is_open() and b.index == 0 and QApplication.focusWidget() is b.kind
    step(window)
    assert b.index == 1
    step(window)
    assert not b.is_open() and QApplication.focusWidget() is window.task_box.edit
    step(window, back=True)
    assert b.index == 1
    step(window, back=True)
    step(window, back=True)
    assert not b.is_open() and QApplication.focusWidget() is window.task_box.edit


def test_ctrl_tab_with_nothing_to_make_is_left_alone(window):
    window.set_task(REACTOR)
    window.task_box.edit.setFocus()
    step(window)
    assert not window.item_bubble.is_open()


def test_tab_moves_between_its_editors_and_round(window):
    chain(window, "order seals")
    b = window.item_bubble
    b.open_for(0)
    seen = []
    for _ in range(4):
        seen.append(QApplication.focusWidget())
        for ed in (b.who, b.more):
            ed.completer().popup().hide()
        key(QApplication.focusWidget(), Qt.Key.Key_Tab)
    assert seen == [b.kind, b.who, b.due, b.more] and QApplication.focusWidget() is b.kind
    key(b.kind, Qt.Key.Key_Backtab)
    assert QApplication.focusWidget() is b.more


@pytest.mark.parametrize("k", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_enter_or_esc_closes_it_with_the_cursor_in_the_box(window, k):
    chain(window, "order seals")
    window.item_bubble.open_for(0)
    key(window.item_bubble.kind, k)
    assert not window.item_bubble.is_open() and QApplication.focusWidget() is window.task_box.edit and window.isVisible()
    assert not window.task_box.popup.isVisible()


def test_left_and_right_change_its_kind_and_pass_over_one_it_cant_be(window):
    chain(window, "order seals")
    b = window.item_bubble
    b.open_for(0)
    key(b.kind, Qt.Key.Key_Right)
    assert window.task_box.kinds == ["project"]
    window.task_box.refusal = lambda _i, k: "No" if k == "collection" else ""
    key(b.kind, Qt.Key.Key_Right)
    assert window.task_box.kinds == ["task"] and not b.kind.pills["collection"].isEnabled()
    assert b.kind.pills["collection"].toolTip() == "No"


def test_a_double_click_opens_it_and_leaves_the_kind(window):
    chain(window, "order seals", "pump trials")
    QTest.mouseClick(window.task_box.chips()[0], Qt.MouseButton.LeftButton)
    assert window.task_box.kinds == ["project", "task"]
    QTest.mouseDClick(window.task_box.chips()[0], Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert window.item_bubble.index == 0 and window.task_box.make_kinds() == ["task", "task"]


def test_two_presses_on_two_chips_flip_both(window):
    chain(window, "order seals", "pump trials")
    window.task_box.chips()[0].pressed.emit()
    window.task_box.chips()[1].pressed.emit()
    assert window.task_box.kinds == ["project", "project"] and not window.item_bubble.is_open()


def test_a_press_elsewhere_takes_what_it_reads_and_shuts_it(window):
    chain(window, "order seals")
    window.item_bubble.open_for(0)
    window.item_bubble.due.setText("15 jan")
    QTest.mouseClick(window.content.viewport(), Qt.MouseButton.LeftButton)
    assert not window.item_bubble.is_open() and window.n_due.value() == "2027-01-15"


# ---- beside the chip (decision 1684) ----
def test_whats_entered_shows_beside_the_chip_and_in_its_tooltip(window, ctx):
    chain(window, "order seals", "pump trials")
    b = window.item_bubble
    b.open_for(1)
    b.who.setText(name_of(ctx, "P002"))
    b.due.setText("15 jan")
    b.more.setText("label, rigging")
    key(b.kind, Qt.Key.Key_Return)
    first = name_of(ctx, "P002").split()[0]
    assert shown(window)[1] == f"+ pump trials · {first} · {tf.shown_iso('2027-01-15', NOW.date())}"
    chip = window.task_box.chips()[1]
    assert "Label: rigging" in chip.toolTip() and name_of(ctx, "P002") in chip.toolTip()
    assert shown(window)[0] == "+ order seals"


def test_a_name_not_on_the_people_list_is_refused(window):
    chain(window, "order seals")
    b = window.item_bubble
    b.open_for(0)
    b.who.setText("Nobody Known")
    b.who.setFocus()
    key(b.who, Qt.Key.Key_Return)
    assert b.is_open() and "Not on the people list" in b.who.said()[1]
    window.save()
    assert "Not on the people list" in window.error.text() and b.is_open()
    key(b.who, Qt.Key.Key_Escape)
    assert not b.is_open() and window.n_assignees.values() == [] and window.task_box.makes == ["order seals"]


def test_a_collections_bubble_has_its_kind_only(window, ctx):
    chain(window, "seal papers", kinds=("collection",))
    window.task_box.set_kind(0, "task")
    window.item_bubble.store.write(Fields((("P002", "x"),), "2027-01-15"))
    window.task_box.set_kind(0, "collection")
    b = window.item_bubble
    b.open_for(0)
    assert b.who.isHidden() and b.due.isHidden() and b.more.isHidden() and not b.kind.isHidden()
    assert shown(window) == ["+ seal papers"]
    window.save()
    t = made(ctx, "seal papers")
    assert t.collection and t.due is None and t.assignees == []


# ---- the home's store (decision 1686) ----
def every(ctx) -> Fields:
    return Fields((("P002", name_of(ctx, "P002")),), "2027-01-15",
                  (Pick("lead", name_of(ctx, "P003"), "P003"), Pick("today"), Pick("agenda", name_of(ctx, "P004"), "P004"), Pick("urgent"),
                   Pick("label", "rigging"), Pick("key date", "2026-12-14 to 2026-12-18 Crane lift"), Pick("start", "2026-11-02")))


def test_the_homes_bubble_writes_the_new_fields_and_reads_them_back(window, ctx):
    chain(window, "order seals")
    f = every(ctx)
    window.task_box.set_fields(0, f)
    w = window
    assert w.n_assignees.values() == ["P002"] and w.n_due.value() == "2027-01-15" and w.n_leads.values() == ["P003"]
    assert w.today_on and w.today_button.isChecked() and w.agenda.values() == ["P004"] and w.n_urgent.isChecked()
    assert w.n_labels.values() == ["rigging"] and w.n_start.value() == "2026-11-02" and "new.start" in w.touched
    (kd,) = w.n_keydates.rows()
    assert (kd.start, kd.end, kd.description) == ("2026-12-14", "2026-12-18", "Crane lift")
    assert window.task_box.fields_of(0) == f and window.task_box.fields == [Fields()]
    window.task_box.set_fields(0, Fields())
    assert window.task_box.fields_of(0) == Fields() and w.n_start.value() == NOW.date().isoformat() and "new.start" not in w.touched
    assert not w.today_on and w.agenda.values() == []


def test_the_today_button_shows_in_the_homes_bubble(window):
    chain(window, "order seals")
    window.set_today(True)
    window.item_bubble.open_for(0)
    assert window.task_box.fields_of(0).today and "Today" in window.task_box.chips()[0].toolTip()
    key(window.item_bubble.kind, Qt.Key.Key_Tab)
    window.item_bubble.more.setFocus()
    key(window.item_bubble.more, Qt.Key.Key_Backspace)
    assert not window.today_on


def test_a_home_is_made_with_everything_its_bubble_was_given(window, ctx):
    chain(window, "order seals")
    window.task_box.set_fields(0, every(ctx))
    window.save()
    check_made(ctx, made(ctx, "order seals"))


def check_made(ctx, t) -> None:
    assert (t.assignees, t.leads, t.due, t.urgent, t.labels, t.start) == (["P002"], ["P003"], "2027-01-15", True, ["rigging"], "2026-11-02")
    assert [d.description for d in Model(ctx.conn).key_dates_of(t.id)] == ["Crane lift"]
    on = {r["target"] for r in ctx.conn.execute("SELECT target FROM agenda_items WHERE subject = ?", (t.id,))}
    assert on == {TODAY, "P004"}


def test_an_item_above_the_home_is_made_with_everything_its_bubble_was_given(window, ctx):
    chain(window, "order seals", "pump trials", "seal week")
    window.task_box.set_fields(1, every(ctx))
    window.save()
    check_made(ctx, made(ctx, "pump trials"))
    low, high = made(ctx, "order seals"), made(ctx, "seal week")
    assert low.assignees == high.assignees == [] and low.due is None and (low.id, made(ctx, "pump trials").id) in Model(ctx.conn).links


def test_more_fields_opens_the_panel_without_what_the_bubble_covers(window):
    chain(window, "order seals")
    b = window.item_bubble
    b.open_for(0)
    assert b.more.model.stringList()[-1] == "More fields…"
    b.more.setText("More fields…")
    b._completed("More fields…")
    QApplication.processEvents()
    assert not b.is_open() and window.fields_open
    shown_now = [w.isVisibleTo(window) for w in (window.n_deadline, window.n_reminder, window.n_recurrence, window.n_meeting, window.n_plant)]
    assert all(shown_now)
    assert not any(w.isVisibleTo(window) for w in (window.n_due, window.n_start, window.n_leads, window.n_assignees, window.n_labels,
                                                   window.n_urgent, window.n_keydates))


def test_only_the_homes_list_has_more_fields(window):
    chain(window, "order seals", "pump trials")
    window.item_bubble.open_for(1)
    assert "More fields…" not in window.item_bubble.more.model.stringList()


def test_the_facts_row_leaves_the_homes_covered_fields_to_its_chip(window, ctx):
    chain(window, "order seals")
    window.task_box.set_fields(0, every(ctx))
    window.n_deadline.set_value("2027-02-01")
    window.refresh()
    assert [c.fact.key for c in window.fact_chips.chips] == ["new.deadline"]


def test_make_it_a_task_keeps_its_fields_and_their_chips(window, ctx):
    make_it_a_task(window, "Order the seals")
    window.n_due.set_value("2027-01-15")
    window._set_fields_open(True)
    window.refresh()
    assert window.n_due.isVisibleTo(window) and "new.due" in [c.fact.key for c in window.fact_chips.chips]


def test_the_next_home_doesnt_take_the_last_ones_fields(window, ctx):
    chain(window, "order seals", top=None)
    window.task_box.ended = False
    window.task_box.set_fields(0, every(ctx))
    window.task_box.edit.setFocus()
    key(window.task_box.edit, Qt.Key.Key_Backspace)
    assert window.task_box.makes == []
    assert window.n_due.value() is None and window.n_assignees.values() == [] and window.n_labels.values() == [] and window.today_on


def test_a_pick_from_the_list_is_taken_and_more_is_ready_for_another(window):
    chain(window, "order seals")
    b = window.item_bubble
    b.open_for(0)
    b.more.setFocus()
    b.more.setText("urgent")
    b._completed("urgent")
    QTest.qWait(20)
    assert window.n_urgent.isChecked() and b.is_open() and b.more.text() == ""
    b.more.setText("label")
    b._completed("label")
    QTest.qWait(20)
    assert b.more.text() == "label, "


# ---- drafts and meeting notes ----
@pytest.mark.parametrize("meeting", [False, True])
def test_a_draft_keeps_every_chips_fields(window, ctx, meeting):
    chain(window, "order seals", "pump trials")
    if meeting:
        window.toggle_meeting()
    low, high = Fields((("P002", name_of(ctx, "P002")),), "2027-01-15", (Pick("label", "rigging"),)), every(ctx)
    window.task_box.set_fields(0, low)
    window.task_box.set_fields(1, high)
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    window.show_capture()
    assert window.task_box.makes == [] and window.n_due.value() is None
    window.open_draft(kept.id)
    assert window.meeting_on == meeting and [window.task_box.fields_of(i) for i in (0, 1)] == [low, high]


def test_a_draft_takes_whats_typed_in_the_bubble(window, ctx):
    chain(window, "order seals")
    window.item_bubble.open_for(0)
    window.item_bubble.due.setText("15 jan")
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    window.show_capture()
    window.open_draft(kept.id)
    assert window.n_due.value() == "2027-01-15"


def test_meeting_notes_make_the_whole_chain_with_its_fields(window, ctx):
    chain(window, "order seals", "pump trials")
    window.task_box.set_fields(0, every(ctx))
    window.task_box.set_fields(1, Fields(due="2027-02-01"))
    window.toggle_meeting()
    assert window.task_box.fields_of(0) == every(ctx) and window.n_due.value() is None
    window.toggle_meeting()
    assert window.task_box.fields_of(0) == every(ctx) and window.n_due.value() == "2027-01-15" and window.today_on
    window.toggle_meeting()
    window.content.setPlainText("Said")
    window.save()
    check_made(ctx, made(ctx, "order seals"))
    assert made(ctx, "pump trials").due == "2027-02-01"


def test_save_takes_whats_typed_in_the_bubble(window, ctx):
    make_home(window, "order seals", under=REACTOR)
    window.item_bubble.open_for(0)
    window.item_bubble.due.setText("15 jan")
    window.save()
    assert made(ctx, "order seals").due == "2027-01-15"


def test_the_bubble_stays_inside_the_window_and_goes_with_its_item(window):
    window.resize(window.minimumWidth(), window.height())
    chain(window, "order seals", "pump trials")
    b = window.item_bubble
    b.open_for(1)
    assert b.x() >= 0 and b.geometry().right() < window.width()
    window.task_box.clear_chain()
    assert not b.is_open()


def test_a_narrow_windows_top_line_leaves_the_item_box_room(window):
    """At its narrowest the box was 78 px and its chips blank: Today is its icon there, the agenda box narrower."""
    chain(window, "order seals", "pump trials", top=REACTOR)
    window._arrange(480)  # the width itself depends on the fonts here
    assert window.task_box.minimumWidth() == 150 and window.today_button.text() == ""
    assert window.today_button.accessibleName() == "Today" and window.agenda.width() == 92
    window._arrange(940)
    assert window.today_button.text() == "Today" and window.agenda.width() == 132


def test_a_chain_in_a_box_with_little_room_keeps_its_lowest_items_words(window):
    chain(window, "order seals", "pump trials", top=REACTOR)
    box = window.task_box
    box.setFixedWidth(150)
    QApplication.processEvents()
    seen = [w for w in box._parts if not w.isHidden()]
    assert len(seen) == 1 and seen[0].text().startswith("+ or")
    assert "pump trials" in seen[0].toolTip() and "Reactor impeller upgrade" in seen[0].toolTip()


# ---- keys as they arrive: to the window, or to the list that's open over it (the second review) ----
def send(w, k, mods=Qt.KeyboardModifier.NoModifier) -> None:
    """A key as Windows gives it: to the open list's window, else the capture window's."""
    popup = QApplication.activePopupWidget()
    QTest.keyClick(popup.windowHandle() if popup is not None else w.windowHandle(), k, mods)
    QTest.qWait(30)


def type_keys(w, words: str) -> None:
    for c in words:
        popup = QApplication.activePopupWidget()
        QTest.keyClick(popup.windowHandle() if popup is not None else w.windowHandle(), c)
    QTest.qWait(30)


def to_more(w) -> None:
    """The home's bubble, and Tab to More, whose list opens by itself."""
    w.item_bubble.open_for(0)
    for _ in range(3):
        send(w, Qt.Key.Key_Tab)
    assert QApplication.focusWidget() is w.item_bubble.more and w.item_bubble._list_open()


def pick_row(w, row: str, how: str) -> None:
    """A row of the open list picked, by the arrows and Enter or by a click."""
    popup = QApplication.activePopupWidget()
    rows = [popup.model().index(n, 0).data() for n in range(popup.model().rowCount())]
    n = rows.index(row)
    if how == "enter":
        for _ in range(n + 1):
            send(w, Qt.Key.Key_Down)
        send(w, Qt.Key.Key_Return)
    else:
        QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, pos=popup.visualRect(popup.model().index(n, 0)).center())
        QTest.qWait(30)


def test_tab_goes_round_with_the_lists_open(window):
    chain(window, "order seals")
    b = window.item_bubble
    to_more(window)
    send(window, Qt.Key.Key_Tab)
    assert b.is_open() and QApplication.focusWidget() is b.kind and not b._list_open()
    send(window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is b.more and b._list_open()
    send(window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is b.due
    send(window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is b.who and b._list_open()


@pytest.mark.parametrize("back", [False, True])
def test_tab_with_a_list_open_takes_whats_typed(window, ctx, back):
    chain(window, "order seals")
    b = window.item_bubble
    b.open_for(0)
    send(window, Qt.Key.Key_Tab)
    type_keys(window, name_of(ctx, "P002"))
    send(window, Qt.Key.Key_Backtab if back else Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier if back else Qt.KeyboardModifier.NoModifier)
    assert QApplication.focusWidget() is (b.kind if back else b.due)
    assert window.n_assignees.values() == ["P002"]


def test_ctrl_tab_steps_at_the_first_press_with_a_list_open(window):
    chain(window, "order seals", "pump trials")
    b = window.item_bubble
    to_more(window)
    send(window, Qt.Key.Key_Tab, CTRL)
    assert b.index == 1 and QApplication.focusWidget() is b.kind
    send(window, Qt.Key.Key_Tab)
    send(window, Qt.Key.Key_Tab, CTRL)
    assert not b.is_open() and QApplication.focusWidget() is window.task_box.edit


def test_esc_puts_the_list_away_first_and_then_the_bubble(window):
    chain(window, "order seals")
    b = window.item_bubble
    to_more(window)
    send(window, Qt.Key.Key_Escape)
    assert b.is_open() and not b._list_open() and window.isVisible()
    send(window, Qt.Key.Key_Escape)
    assert not b.is_open() and window.isVisible() and QApplication.focusWidget() is window.task_box.edit


def test_backspace_in_an_empty_more_takes_the_last_pick_off(window, ctx):
    """With its list open, as it is on the way there; and the last picked, not the last of a fixed order."""
    chain(window, "order seals")
    lead = Pick("lead", name_of(ctx, "P002"), "P002")
    window.task_box.set_fields(0, Fields(more=(Pick("label", "rigging"), Pick("urgent"))))
    window.task_box.set_fields(0, window.task_box.fields_of(0).with_pick(lead))
    to_more(window)
    send(window, Qt.Key.Key_Backspace)
    assert window.task_box.fields_of(0).more == (Pick("label", "rigging"), Pick("urgent"))
    send(window, Qt.Key.Key_Backspace)
    assert window.task_box.fields_of(0).more == (Pick("label", "rigging"),) and window.item_bubble.is_open()


def test_a_draft_keeps_the_order_the_picks_were_picked_in(window, ctx):
    chain(window, "order seals")
    more = (Pick("label", "rigging"), Pick("urgent"), Pick("lead", name_of(ctx, "P002"), "P002"))
    window.task_box.set_fields(0, Fields(more=more))
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    w = CaptureWindow(ctx)
    w.open_draft(kept.id)
    assert w.task_box.fields_of(0).more == more
    w.hide()
    w.deleteLater()


@pytest.mark.parametrize("how", ["enter", "click"])
@pytest.mark.parametrize("kind", ["lead", "agenda", "label", "key date", "start"])
def test_a_kind_picked_from_mores_list_waits_for_its_value(window, kind, how):
    chain(window, "order seals")
    b = window.item_bubble
    to_more(window)
    pick_row(window, kind, how)
    assert b.is_open() and b.more.text() == f"{kind}, "
    assert b._list_open() == (kind in ("lead", "agenda", "label"))  # its values; a day is typed


def test_a_kind_reached_by_tab_waits_for_its_value_too(window):
    chain(window, "order seals")
    b = window.item_bubble
    to_more(window)
    send(window, Qt.Key.Key_Down)
    send(window, Qt.Key.Key_Tab)
    assert b.more.text() == "lead, " and QApplication.focusWidget() is b.more


@pytest.mark.parametrize("how", ["enter", "click"])
def test_a_value_and_a_plain_kind_picked_from_mores_list_are_taken(window, ctx, how):
    chain(window, "order seals")
    b = window.item_bubble
    to_more(window)
    pick_row(window, "today", how)
    assert window.today_on and b.is_open() and b.more.text() == ""
    type_keys(window, "lab")
    pick_row(window, "label", how)
    popup = QApplication.activePopupWidget()
    row = popup.model().index(0, 0).data()
    pick_row(window, row, how)
    assert window.task_box.fields_of(0).more == (Pick("today"), Pick("label", row)) and b.more.text() == ""


@pytest.mark.parametrize("how", ["enter", "click"])
def test_more_fields_picked_from_the_list_opens_the_panel(window, how):
    chain(window, "order seals")
    to_more(window)
    pick_row(window, "More fields…", how)
    assert not window.item_bubble.is_open() and window.fields_open


# ---- what the window keeps, and for how long (the second review) ----
def test_a_drafts_item_doesnt_give_the_next_one_its_fields(window, ctx):
    chain(window, "order seals")
    window.task_box.set_fields(0, Fields((("P002", name_of(ctx, "P002")),), "2027-01-15"))
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    w = CaptureWindow(ctx)
    w.show_capture()
    w.open_draft(kept.id)
    assert w.n_due.value() == "2027-01-15"
    w.activateWindow()
    w.task_box.edit.setFocus()
    type_keys(w, "zz new")
    got = w.task_box.makes, w.n_due.value(), w.n_assignees.values()
    w.task_box.edit.clear()
    w.hide()
    w.deleteLater()
    assert got == ([], None, [])


def test_make_it_a_task_keeps_its_fields_as_its_parent_is_typed_over(window, ctx):
    chain(window, "order seals")
    window._links_changed()
    window.content.setPlainText("Words")
    window.save()
    make_it_a_task(window, "Pump words", under=REACTOR)
    window.n_due.set_value("2027-01-15")
    window.n_assignees.set_chips([calendar_scope.Chip("P002", name_of(ctx, "P002"))])
    window.activateWindow()
    window.task_box.edit.setFocus()
    type_keys(window, "p")
    assert window.n_due.value() == "2027-01-15" and window.n_assignees.values() == ["P002"]


def test_an_outlook_event_isnt_carried_into_meeting_notes(window, ctx):
    chain(window, "order seals")
    event = meetings.NewMeeting(date(2026, 10, 9), "Outage review").value
    window.agenda.set_chips([calendar_scope.chip(window, event), calendar_scope.chip(window, "P002")])
    window.refresh()
    window.toggle_meeting()
    assert [p.ref for p in window.task_box.fields_of(0).of("agenda")] == ["P002"]
    assert window.agenda.values() == [event] and window._targets() == []
    window.toggle_meeting()
    assert sorted(window.agenda.values()) == sorted([event, "P002"])  # back as it was
    window.toggle_meeting()
    window.content.setPlainText("Said")
    window.save()
    m = Model(ctx.conn)
    assert [a.target for a in m.agendas_on(made(ctx, "order seals").id)] == ["P002"]
    assert not any("Outage review" in t.title for t in m.tasks.values())


def test_an_agenda_that_cant_be_taken_is_a_problem_of_the_save(window, ctx):
    chain(window, "order seals", "pump trials")
    window.task_box.set_fields(1, Fields(more=(Pick("agenda", "Rigging plan", "T999999"), Pick("agenda", "Gone", "P999"))))
    window.save()
    assert made(ctx, "pump trials")
    said = ctx.messages[-1][1]
    assert "pump trials wasn't put on the agenda of Rigging plan" in said and "pump trials wasn't put on the agenda of Gone" in said


def test_a_new_item_starts_the_day_its_made(window, ctx):
    """The window's fields were cleared yesterday; and a draft's, kept then."""
    ctx.now = lambda: NOW + timedelta(days=1)
    window.show_capture()
    chain(window, "order seals")
    assert not window.task_box.fields_of(0)
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    ctx.now = lambda: NOW + timedelta(days=2)
    window.show_capture()
    window.open_draft(kept.id)
    assert not window.task_box.fields_of(0) and window.n_start.value() == "2026-10-10"


def test_a_start_the_owner_gave_stays_the_next_day(window, ctx):
    chain(window, "order seals")
    window.task_box.set_fields(0, Fields(more=(Pick("start", "2026-10-12"),)))
    ctx.now = lambda: NOW + timedelta(days=1)
    window.show_capture(keep=True)
    assert window.n_start.value() == "2026-10-12"


def test_a_save_that_cant_make_an_item_says_why(window, ctx):
    chain(window, "order seals", "pump trials")
    window.task_box.set_fields(1, Fields((("P999", "Gone"),)))
    before = len(Model(ctx.conn).tasks)
    window.save()
    assert QApplication.overrideCursor() is None and not window._saving
    assert window.isVisible() and not window.error.isHidden() and "P999" in window.error.text()
    assert QApplication.focusWidget() is window.task_box.edit
    assert len(Model(ctx.conn).tasks) == before


def test_a_pasted_summary_is_kept_when_the_window_is_shut(window, ctx):
    window.set_task(REACTOR)
    window._show_summary(True)
    window.summary.setPlainText("The pump was late.")
    send(window, Qt.Key.Key_Escape)
    assert not window.isVisible()
    (kept,) = drafts.listed(ctx.data_root)
    window.show_capture()
    window.open_draft(kept.id)
    assert window.summary.toPlainText() == "The pump was late." and not window.summary_field.isHidden()
    assert window.draft().summary == "The pump was late."


@pytest.mark.parametrize("what", ["line", "field", "today"])
def test_an_update_alone_is_kept_when_the_window_is_shut(window, ctx, what):
    """The Drafts list left out a draft with no words in its notes, so an update alone was kept where nothing showed it."""
    window.set_task(REACTOR)
    if what == "line":
        type_update(window, "Seals ordered")
    elif what == "field":
        window.u_due.set_value("2027-01-15")
    else:
        window.set_today(True)
    window.refresh()
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    assert kept.words() == ("Seals ordered" if what == "line" else "An update")
    window.show_capture()
    window.open_draft(kept.id)
    assert window.task == REACTOR and "update" in window.types
    assert window.update_line.text() == ("Seals ordered" if what == "line" else "")
    assert (window.u_due.value() == "2027-01-15") == (what == "field") and window.today_on == (what == "today")


@pytest.mark.parametrize("words", ["ask @Tom Becker about the pump", "**task, order seals", "see #Rigging plan"])
def test_the_update_line_in_the_notes_makes_nothing(window, ctx, words):
    window.set_task(REACTOR)
    type_update(window, words)
    before = set(Model(ctx.conn).tasks)
    send(window, Qt.Key.Key_M, Qt.KeyboardModifier.AltModifier)
    assert window.meeting_on and window.content.toPlainText().replace("\u2060", "").strip() == words
    window.read_items()
    assert window.reading.items == []
    window.save()
    new = [t for i, t in Model(ctx.conn).tasks.items() if i not in before]
    assert [t.meeting for t in new] == [True]  # the meeting alone


def test_a_collections_notes_may_give_it_a_recurrence(window, ctx):
    """As before release 5.337: ``tasks.create_task`` refuses a recurrence for a project only. A collection keeps one unseen
    (``kinds.is_routine`` is never a collection), so Save doesn't refuse what an entry of its notes gives it."""
    chain(window, "Job aids", kinds=("collection",))
    window.content.setPlainText("**recurrence, weekly")
    window.save()
    t = made(ctx, "Job aids")
    assert t.collection and t.recurrence == "Weekly"


@pytest.mark.parametrize("keys", [(Qt.Key.Key_Down, Qt.Key.Key_Up), (Qt.Key.Key_Up, Qt.Key.Key_Down)])
def test_the_arrows_off_the_end_of_a_kind_s_values_keep_the_kind(window, keys):
    """Release 5.344 (decision 1754): no row picked puts back what the box read, not only what's after its comma. (Who's
    list opens by itself only on an empty box here, so it's More's that could lose its words.)"""
    chain(window, "order seals")
    to_more(window)
    pick_row(window, "lead", "enter")
    b = window.item_bubble
    assert b.more.text() == "lead, " and b._list_open()
    for k in keys:
        send(window, k)
    assert b.more.text() == "lead, "
