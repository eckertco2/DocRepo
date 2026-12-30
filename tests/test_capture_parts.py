"""The capture window in two parts (release 5.337, the design workspace's docs/mods/capture-two-parts-plan.md, decisions 1666
to 1689): the item box says the home, the update line and the notes what goes on it, and the capture's types are worked out
from them. Offscreen, over the sample data. (What the type switch's tests held of the cursor and Tab is here too.)"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from capture_kit import make_home, type_update  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, drafts, prompts, tasks  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import capture_waiting  # noqa: E402
from docrepo.ui.capture_host import CaptureHost  # noqa: E402
from docrepo.ui.capture_window import PARSE_OFF, CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR, INSTALLATION, RIGGING = "T000001", "T000008", "T000012"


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


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier, text: str = "") -> None:
    """A key pressed on ``widget``, with the text Windows sends with it."""
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods, text))
    QApplication.processEvents()


def focus() -> object:
    return QApplication.focusWidget()


def held(window) -> object:
    """The window's own focus widget: shown again offscreen, it isn't the active window."""
    QApplication.processEvents()
    return window.focusWidget()


def box_type(window, words: str) -> None:
    window.task_box.edit.setFocus()
    QApplication.processEvents()
    QTest.keyClicks(window.task_box.edit, words)


def enter(window) -> None:
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Return)
    QApplication.processEvents()


def named(ctx, title: str):
    return next(t for t in Model(ctx.conn).tasks.values() if t.title == title)


# ---- the types, worked out (decision 1668) ----
def test_the_types_follow_the_home_and_whats_filled_in(window):
    assert window.types == {"note"}  # no home
    window.content.setPlainText("Seals arrived.")
    assert window.types == {"note"}
    window.set_task(INSTALLATION)
    assert window.types == {"note"}
    type_update(window, "Seals are in")
    assert window.types == {"note", "update"}
    window.content.clear()
    assert window.types == {"update"}
    window.update_line.clear()
    assert window.types == {"note"}  # an item with neither: nothing yet, a note's
    window.u_state.setCurrentText("Parked")
    assert window.types == {"update"}  # State alone is an update
    make_home(window, "order seals")
    assert window.types == {"new_task"}  # whatever else is filled in
    window.toggle_meeting()
    assert window.types == {"note"}
    with pytest.raises(AttributeError):
        window.types = {"update"}


def test_waiting_today_and_an_agenda_are_an_update_too(window):
    window.set_task(INSTALLATION)
    window.u_state.setCurrentText(capture_waiting.WAITING)
    assert window.types == {"update"}
    window.set_task(RIGGING)  # another home: its own State
    assert window.types == {"note"}
    window.set_today(True)
    assert window.types == {"update"}


def test_make_it_a_task_is_a_new_task(window, ctx):
    m = Model(ctx.conn)
    unfiled = next(c.id for c in m.live_captures() if not m.capture_tasks(c))
    window.show_capture(from_capture=unfiled)
    assert window.types == {"new_task"} and window.title_field.isVisibleTo(window)
    assert held(window) is window.title


# ---- what's made, and its kind (decisions 1669 to 1672) ----
def test_left_and_right_on_the_make_row_choose_what_it_makes(window):
    box_type(window, "Seal inventory")
    edit = window.task_box.edit
    key(edit, Qt.Key.Key_Right)
    assert window.task_box._make_kind == "project"
    key(edit, Qt.Key.Key_Right)
    assert window.task_box._make_kind == "collection"
    key(edit, Qt.Key.Key_Left)
    enter(window)
    enter(window)  # top level
    assert window.task_box.makes == ["Seal inventory"] and window.task_box.kinds == ["project"]


def test_a_pill_chooses_too_and_a_click_on_its_chip_flips_it(window):
    box_type(window, "Seal inventory")
    window.task_box.set_make_kind("collection")  # as a pill's click does
    enter(window)
    enter(window)
    assert window.task_box.kinds == ["collection"]
    (chip,) = window.task_box.chips()
    QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
    assert window.task_box.kinds == ["task"]
    window.task_box._press = None  # the double-click's time gone by
    window.task_box.chips()[0].pressed.emit()
    assert window.task_box.kinds == ["project"]


def test_a_project_under_a_task_is_made(window, ctx):
    """Allowed (the owner's answer): the tree takes it, as a mark on a task there does today."""
    make_home(window, "Seal trials", "project", under=INSTALLATION)
    window.save()
    made = named(ctx, "Seal trials")
    assert made.project and not made.collection and Model(ctx.conn).parents_of(made.id) == [INSTALLATION]


def test_a_project_that_recurs_or_is_a_meeting_is_refused_with_the_apps_words(window, ctx):
    make_home(window, "Weekly round")
    window.n_recurrence.setCurrentText("Weekly")
    assert window.task_box.refusal(0, "project") == tasks.NOT_A_PROJECT
    assert window.task_box.refusal(1, "project") == "" and window.task_box.refusal(0, "collection") == ""
    window.task_box.flip(0)
    assert window.task_box.kinds == ["collection"]  # Project passed over
    window.n_recurrence.setCurrentIndex(0)
    window.task_box.set_kind(0, "project")
    window.n_meeting.setChecked(True)  # set after: Save says so
    window.save()
    assert window.error.text() == tasks.NOT_A_PROJECT and window.isVisible() and focus() is window.task_box.edit


def test_a_home_to_make_is_saved_with_its_kind_its_update_and_its_state(window, ctx):
    make_home(window, "Seal trials", "project")
    window.content.setPlainText("Ring first.\nThen the vendor.")
    window.n_state.setCurrentText("In progress")
    type_update(window, "Kit is on site")
    assert window.does.text().startswith("Save puts the update and the notes on <b>Seal trials</b>. It makes 1 item from the item box.")
    draft = window.draft()
    assert draft.new_task.title == "Seal trials" and draft.new_task.named and draft.new_task.kind == "project" and draft.chain == []
    window.save()
    made = named(ctx, "Seal trials")
    assert made.project and made.state == "In progress" and made.current_status == "Kit is on site"
    assert "Ring first." in Model(ctx.conn).pages.get(made.id, "") + made.description


def test_a_chain_is_made_by_its_kinds(window, ctx):
    window.task_box.set_chain([{"make": "Day one", "kind": "task"}, {"make": "Pump trials", "kind": "project"},
                               {"make": "Trials", "kind": "collection"}, {"task": None}], task_there=False)
    window.refresh()
    draft = window.draft()
    assert (draft.chain, draft.chain_kinds) == (["Trials", "Pump trials"], ["collection", "project"])
    assert window.does.text() == "Save makes <b>Day one</b>, a task under <b>Pump trials</b>, and 2 more items above it."
    window.save()
    m = Model(ctx.conn)
    day, pumps, trials = named(ctx, "Day one"), named(ctx, "Pump trials"), named(ctx, "Trials")
    assert m.parents_of(day.id) == [pumps.id] and m.parents_of(pumps.id) == [trials.id] and m.parents_of(trials.id) == []
    assert pumps.project and trials.collection and not (day.project or day.collection)


def test_a_home_to_make_takes_nothing_from_the_notes_but_what_an_operator_says(window, ctx):
    """Decision 1682: no title and no fields read from the words; ``**due,`` still sets it."""
    make_home(window, "order seals", under=REACTOR)
    window.content.setPlainText("Mike must ring by Friday. Urgent.\n**due, 5 Nov.")
    window.save()
    made = named(ctx, "order seals")
    assert made.due == "2026-11-05" and not made.urgent and made.assignees == []


# ---- the update line, the notes, or both, on an item that's there (decisions 1673 to 1679) ----
def test_the_update_line_alone(window, ctx):
    window.set_task(INSTALLATION)
    page = Model(ctx.conn).pages.get(INSTALLATION, "")
    type_update(window, "Crane booked for the 14th")
    assert window.does.text() == "Save puts the update on <b>Installation</b>."
    window.save()
    m = Model(ctx.conn)
    assert m.tasks[INSTALLATION].current_status == "Crane booked for the 14th" and m.pages.get(INSTALLATION, "") == page


def test_the_notes_alone_go_straight_on_the_page_with_no_capture(window, ctx):
    m = Model(ctx.conn)
    before, status = len(m.captures), m.tasks[INSTALLATION].current_status
    window.set_task(INSTALLATION)
    window.content.setPlainText("Crane booked for the 14th.")
    window.refresh()
    assert window.does.text().startswith("Save puts the notes on <b>Installation</b>") and "update" not in window.does.text()
    window.save()
    m = Model(ctx.conn)
    assert "Crane booked for the 14th." in m.pages[INSTALLATION] and len(m.captures) == before
    assert m.tasks[INSTALLATION].current_status == status


def test_both_are_one_capture_of_both_types(window, ctx):
    before = set(Model(ctx.conn).captures)
    window.set_task(INSTALLATION)
    window.content.setPlainText("Two cranes were free; the bigger one is ours.")
    type_update(window, "Crane booked")
    window.u_state.setCurrentText("In progress" if Model(ctx.conn).tasks[INSTALLATION].state != "In progress" else "Parked")
    assert window.does.text() == ("Save puts the update and the notes on <b>Installation</b>. Its State goes into its history.")
    window.save()
    m = Model(ctx.conn)
    (new,) = set(m.captures) - before
    assert set(m.captures[new].types) == {"note", "update"}
    assert m.tasks[INSTALLATION].current_status == "Crane booked" and "Two cranes were free" in m.pages[INSTALLATION]


def test_an_empty_line_leaves_the_items_own_and_says_it_as_a_tooltip(window, ctx):
    tasks_now = Model(ctx.conn).tasks
    t = next(t for t in tasks_now.values() if t.current_status and not t.discarded)
    window.set_task(t.id)
    window.refresh()
    assert window.update_line.text() == "" and t.current_status[:30] in window.update_line.toolTip()
    assert window.update_changes(t) == {}


def test_state_is_off_with_no_item(window):
    assert not window.n_state.isEnabled() and not window.u_state.isVisibleTo(window) and not window.update_line.isEnabled()
    assert window.update_line.placeholderText() == "An update needs an item: pick or make one above"
    window.set_task(INSTALLATION)
    assert window.u_state.isEnabled() and window.u_state.isVisibleTo(window) and not window.n_state.isVisibleTo(window)
    make_home(window, "order seals")
    assert window.n_state.isVisibleTo(window) and not window.u_state.isVisibleTo(window)


def test_more_opens_the_updates_fields_and_they_stay_while_one_differs(window):
    window.set_task(INSTALLATION)
    window.refresh()
    assert not window.upd_group.isVisibleTo(window)
    window.update_row.more_button.click()
    assert window.upd_group.isVisibleTo(window)
    window.u_urgent.setChecked(not window.u_urgent.isChecked())
    window.refresh()
    window.update_row.more_button.click()
    assert window.upd_group.isVisibleTo(window)  # a change isn't folded out of sight
    window.u_urgent.setChecked(not window.u_urgent.isChecked())
    window.refresh()
    window.update_row.more_button.click()
    assert not window.upd_group.isVisibleTo(window)


def test_today_on_a_note_on_an_item_puts_the_item_on_today(window, ctx):
    """Decision 1677: a note used to refuse it, asking for a type."""
    window.set_task(RIGGING)
    window.content.setPlainText("Plan sent.")
    window.set_today(True)
    assert "It also puts it on <b>Today</b>." in window.does.text()
    window.save()
    assert RIGGING in [a.subject for a in Model(ctx.conn).today_items()]


def test_a_note_never_puts_back_what_changed_elsewhere_since(window, ctx):
    """Every home's fields are filled now, so a note kept open while its item changed mustn't take that for a change."""
    window.set_task(RIGGING)
    window.content.setPlainText("Plan sent.")
    window.refresh()
    tasks.update_task(ctx.conn, ctx.settings, RIGGING, at=NOW, via="test", due="2026-12-01")
    window.save()
    assert Model(ctx.conn).tasks[RIGGING].due == "2026-12-01"


# ---- the keys (decisions 1680 and 1681) ----
def test_the_window_opens_on_the_item_box_with_its_list(window):
    assert held(window) is window.task_box.edit and window.task_box.popup.isVisible()


def test_tab_and_shift_tab(window):
    edit = window.task_box.edit
    box_type(window, "installation")
    QTest.keyClick(edit, Qt.Key.Key_Tab)
    assert focus() is window.content
    key(window.content, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier, "\t")
    assert focus() is window.update_line and window.content.toPlainText() == ""
    key(window.update_line, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert focus() is edit
    QTest.keyClick(edit, Qt.Key.Key_Tab)  # said already: straight to the notes again
    assert focus() is window.content
    window.update_line.setFocus()
    QTest.keyClick(window.update_line, Qt.Key.Key_Tab)
    assert focus() is window.u_state
    QTest.keyClick(window.u_state, Qt.Key.Key_Tab)
    assert focus() is window.content
    window.update_line.setFocus()
    QTest.keyClick(window.update_line, Qt.Key.Key_Return)
    assert focus() is window.content


def test_shift_tab_on_a_list_item_still_takes_it_out(window):
    window.content.setFocus()
    window.content.setPlainText("Pump trials")
    window.content.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(window.content, Qt.Key.Key_Return)
    QTest.keyClicks(window.content, "- order seals")
    QTest.keyClick(window.content, Qt.Key.Key_Tab)
    level = window.content.textCursor().block().textList().format().indent()
    key(window.content, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier, "\t")
    assert focus() is window.content and window.content.textCursor().block().textList().format().indent() == level - 1


def test_alt_and_a_letter_go_to_their_place(window):
    window.go_update()  # no item yet
    assert window.error.text() == "An update needs an item: pick or make one first." and focus() is window.task_box.edit
    window.go_notes()
    assert focus() is window.content
    window.set_task(INSTALLATION)
    window.go_update()
    assert focus() is window.update_line
    window.go_item()
    assert focus() is window.task_box.edit and window.task_box.popup.isVisible()


def test_today_the_agenda_and_the_icon_buttons_take_the_mouse_only(window):
    for w in (window.today_button, window.agenda.edit, window.meeting_button, window.expand_button, window.pin_button, window.mods_button):
        assert w.focusPolicy() == Qt.FocusPolicy.ClickFocus


# ---- every way it's opened (decision 1688) ----
def test_a_note_on_a_task_opens_on_the_notes(window):
    window.show_capture(task=INSTALLATION, mode="note")
    assert window.task == INSTALLATION and held(window) is window.content and window.asked == ""


def test_a_new_item_under_a_task_asks_its_name(window, ctx):
    window.show_capture(task=REACTOR, mode="new_task")
    box = window.task_box
    assert held(window) is box.edit and box.naming and "Reactor impeller upgrade" in box.edit.placeholderText()
    assert window.does.text().startswith("Name the new item under <b>Reactor impeller upgrade</b>")
    window.save()
    assert window.error.text().startswith("Name the new item first") and window.isVisible()
    box_type(window, "order seals")
    enter(window)
    assert box.chain() == [{"make": "order seals", "kind": "task"}, {"task": REACTOR}] and focus() is window.content
    window.save()
    assert Model(ctx.conn).parents_of(named(ctx, "order seals").id) == [REACTOR]


def test_a_subtask_picked_while_naming_is_the_home_and_backspace_leaves_the_task(window):
    window.show_capture(task=REACTOR, mode="new_task")
    box_type(window, "installation")
    enter(window)
    assert window.task == INSTALLATION and not window.task_box.makes and not window.task_box.naming
    window.show_capture(task=REACTOR, mode="new_task")
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Backspace)
    assert window.task == REACTOR and not window.task_box.naming and window.types == {"note"}


def test_a_new_item_with_its_title_given_is_made_already(window):
    window.show_capture(task=REACTOR, mode="new_task", title="order seals")
    assert window.task_box.chain() == [{"make": "order seals", "kind": "task"}, {"task": REACTOR}] and held(window) is window.content
    window.reset_draft()
    window.show_capture(mode="new_task", title="order seals")
    assert window.task_box.asking() and held(window) is window.task_box.edit


def test_a_new_item_with_words_keeps_them_and_asks_a_name(window):
    window.show_capture(mode="new_task", content="Seals are short.", as_meeting=True)
    assert window.content.toPlainText() == "Seals are short." and window.n_meeting.isChecked()
    assert held(window) is window.task_box.edit


def test_an_update_opens_on_its_line_with_its_fields(window):
    window.show_capture(task=INSTALLATION, mode="update")
    assert held(window) is window.update_line and window.upd_group.isVisibleTo(window)
    window.reset_draft()
    window.show_capture(task=INSTALLATION, mode="update", content="From the email\nTwo lines")
    assert held(window) is window.content and window.content.toPlainText() == "From the email\nTwo lines"
    assert not window.upd_group.isVisibleTo(window)


@pytest.mark.parametrize("kind", ["note", "new_task"])
def test_note_and_new_tasks_hotkeys_open_on_the_item_box(window, kind):
    window.hide()
    window.open_with_hotkey(kind)
    assert held(window) is window.task_box.edit and window.task_box.popup.isVisible() and window.types == {"note"}


@pytest.mark.parametrize("kind", ["update", "agenda"])
def test_updates_and_agendas_hotkey_with_no_item_open_the_box_and_go_on_after_a_pick(window, kind):
    window.hide()
    window.open_with_hotkey(kind)
    assert held(window) is window.task_box.edit and window._after_pick == kind and window.task_box.kind == "update"
    window.activateWindow()
    box_type(window, "installation")
    enter(window)
    assert held(window) is (window.update_line if kind == "update" else window.agenda.edit) and window.task == INSTALLATION
    window.reset_draft()
    assert window._after_pick is None and window.task_box.kind == "note"


def test_updates_and_agendas_hotkey_with_an_item_go_straight_there(window):
    window.set_task(INSTALLATION)
    window.open_with_hotkey("update")
    assert held(window) is window.update_line and not window.upd_group.isVisibleTo(window)
    window.open_with_hotkey("agenda")
    assert held(window) is window.agenda.edit


def test_a_quick_task_from_the_item_box(window, ctx):
    window.hide()
    window.open_quick_task()
    assert held(window) is window.task_box.edit and window.today_on
    assert window.task_box.edit.placeholderText().startswith("Name the quick task: it goes under Quick tasks")
    window.activateWindow()
    box_type(window, "Ring the vendor")
    enter(window)
    enter(window)  # No parent
    assert window.does.text().startswith("Save makes <b>Ring the vendor</b>, a quick task, under <b>Quick tasks</b>")
    window.save()
    m = Model(ctx.conn)
    (parent,) = m.parents_of(named(ctx, "Ring the vendor").id)
    assert m.tasks[parent].title == "Quick tasks"


def test_an_update_command_finds_the_window_asked_for_it_or_updating_it(ctx, window):
    window.reset_draft()
    host = CaptureHost(ctx, window)
    try:
        first = host.open(task=INSTALLATION, mode="update")
        first.content.setPlainText("Words")  # so another command won't take the window
        assert host.open(task=INSTALLATION, mode="update") is first  # asked for, nothing typed in the line yet
        second = host.open(task=RIGGING, mode="note")
        second.content.setPlainText("Plan sent.")
        third = host.open(task=RIGGING, mode="update")
        assert third is not second  # a note on it is not its update
        third.reset_draft()
        type_update(second, "Plan sent")
        assert host._same_task({"task": RIGGING, "mode": "update"}) is second  # an update used there
    finally:
        for w in [w for w in host.windows if w is not window]:
            w.reset_draft()
            w.hide()


# ---- a drop on a Today task, and 5.335's reminder note ----
def test_a_drop_on_a_today_task_lands_on_its_update(window, tmp_path):
    """What isn't one sent email opens the window as an update on that task (releases 5.334 and 1688)."""
    dropped = tmp_path / "Lift plan.txt"
    dropped.write_text("made up", encoding="utf-8")
    window.show_capture(task=INSTALLATION, mode="update", fields=False)
    assert held(window) is window.update_line
    window.add_paths([str(dropped)])
    window.refresh()
    assert window.task == INSTALLATION and window.asked == "update"
    assert [e.row.name for e in window.files] == ["Lift plan.txt"] and not window.upd_group.isVisibleTo(window)


def test_the_reminder_note_stays_in_both_forms(window):
    assert window.n_reminder_late.parentWidget() is not None and window.u_reminder_late.parentWidget() is not None
    make_home(window, "order seals")
    window._set_fields_open(True)
    window.n_reminder.set_value("2026-10-08")
    assert window.new_group.isAncestorOf(window.n_reminder_late)
    window.reset_draft()
    window.set_task(INSTALLATION)
    window._set_fields_open(True)
    window.u_reminder.set_value("2026-10-08")
    assert window.upd_group.isAncestorOf(window.u_reminder_late)


# ---- Parse and populate (decision 1682) ----
def test_parse_is_off_for_an_item_to_make_and_on_for_an_update(window):
    make_home(window, "order seals")
    window.content.setPlainText("Closed. Mike rang.")
    assert not window.parse_button.isEnabled() and PARSE_OFF in window.parse_button.toolTip()
    window.parse()
    assert window.error.text() == PARSE_OFF and window.n_state.currentText() != "Closed"
    window.reset_draft()
    window.content.setPlainText("Closed. Mike rang.")
    window.parse()
    assert window.error.text().startswith("Pick an item first")
    window.set_task(INSTALLATION)
    window.parse()
    assert window.u_state.currentText() == "Closed" and window.update_line.text() == "Mike rang."
    assert window.types == {"note", "update"}


# ---- Save makes (decision 1689) ----
def test_the_panel_lists_the_boxs_items_first_with_their_kinds(window):
    make_home(window, "Seal trials", "project", under=REACTOR)
    window.content.setPlainText("- @Mike ring the vendor")
    window.read_items()
    (card,) = window.item_cards.chain_cards
    assert card.findChild(type(window.title), "chainName").text() == "Seal trials"
    assert "Project, under Reactor impeller upgrade" in [x.text() for x in card.findChildren(type(window.does))]
    assert "From its entries it makes 1 task." in window.does.text()


def test_the_footers_sentences(window):
    assert window.does.text() == "Save keeps this as an unfiled capture, to file later."
    make_home(window, "order seals", under=REACTOR)
    assert window.does.text() == "Save makes <b>order seals</b>, a task under <b>Reactor impeller upgrade</b>."
    window.reset_draft()
    window.set_task(INSTALLATION)
    window.u_urgent.setChecked(not window.u_urgent.isChecked())
    window.u_state.setCurrentText("Parked")
    assert window.does.text() == "Save updates <b>Installation</b>: its State and 1 more field go into its history."


# ---- drafts (decision 1689) ----
def test_a_draft_keeps_the_home_the_line_and_the_kinds(window, ctx):
    make_home(window, "Seal trials", "project", under=REACTOR)
    type_update(window, "Kit is on site")
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    window.show_capture()
    assert window.task_box.makes == [] and window.update_line.text() == ""
    window.open_draft(kept.id)
    assert window.task_box.chain() == [{"make": "Seal trials", "kind": "project"}, {"task": REACTOR}]
    assert window.update_line.text() == "Kit is on site"


def test_a_draft_kept_while_naming_asks_the_name_again(window, ctx):
    window.show_capture(task=REACTOR, mode="new_task")
    window.content.setPlainText("Seals are short.")
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    window.show_capture()
    window.open_draft(kept.id)
    assert window.task == REACTOR and window.task_box.naming


def old_draft(window, ctx, **data) -> None:
    """A draft as releases before 5.337 kept one: the types ticked, no ``asked`` nor what changed, Latest update's own box."""
    window.content.setPlainText("Words")
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    d = dict(kept.data)
    form = {k: v for k, v in d["form"].items() if k != "changed"}
    form["texts"] = {k: v for k, v in form["texts"].items() if k != "update_line"}
    form["plain"] = dict(form["plain"], u_status=data.pop("u_status", ""))
    for gone in ("asked", "naming"):
        d.pop(gone)
    d.update(form=form, note_auto=False, **data)
    drafts.write(ctx.fs, ctx.data_root, kept.id, d)
    window.show_capture()
    window.open_draft(kept.id)


def test_an_old_note_draft(window, ctx):
    old_draft(window, ctx, types=["note"], task=INSTALLATION)
    assert window.task == INSTALLATION and window.types == {"note"} and window.content.toPlainText() == "Words"


def test_an_old_new_task_draft_is_a_home_to_make_named_by_its_title(window, ctx):
    old_draft(window, ctx, types=["new_task"], title="Count the seals", task=REACTOR, chain=[{"make": "pump trials"}, {"task": REACTOR}])
    assert window.task_box.chain() == [{"make": "Count the seals", "kind": "task"}, {"make": "pump trials", "kind": "task"}, {"task": REACTOR}]
    assert window.types == {"new_task"} and window.title.text() == ""


def test_an_old_new_task_draft_with_no_chain_goes_under_its_task_or_at_the_top(window, ctx):
    old_draft(window, ctx, types=["new_task"], title="Count the seals", task=None, chain=[])
    assert window.task_box.chain() == [{"make": "Count the seals", "kind": "task"}, {"task": None}]


def test_an_old_new_task_draft_with_no_title_asks_its_name(window, ctx):
    old_draft(window, ctx, types=["new_task"], title="", task=REACTOR, chain=[])
    assert window.task_box.naming and window.task == REACTOR


def test_an_old_update_draft_puts_its_latest_update_in_the_line(window, ctx):
    old_draft(window, ctx, types=["update"], task=INSTALLATION, u_status="Crane booked")
    assert window.update_line.text() == "Crane booked" and window.types == {"note", "update"}


def test_an_old_update_draft_holding_the_items_own_words_leaves_the_line_empty(window, ctx):
    t = next(t for t in Model(ctx.conn).tasks.values() if t.current_status and not t.discarded)
    old_draft(window, ctx, types=["update"], task=t.id, u_status=t.current_status)
    assert window.update_line.text() == "Words" and window.types == {"update"}  # the draft's one line is its update


def test_an_old_update_draft_of_several_lines_stays_the_notes(window, ctx):
    old_draft(window, ctx, types=["update"], task=INSTALLATION, content="One\nTwo")
    assert window.update_line.text() == "" and window.content.toPlainText() == "One\nTwo" and "note" in window.types


def test_an_old_new_task_draft_with_words_only_is_named_by_them(window, ctx):
    old_draft(window, ctx, types=["new_task"], title="", task=None, chain=[], content="Order the seals. Two sets.")
    assert window.task_box.chain() == [{"make": "Order the seals", "kind": "task"}, {"task": None}]
    window.save()
    assert named(ctx, "Order the seals")


def test_an_old_draft_of_a_new_task_and_an_update_keeps_both_words(window, ctx):
    old_draft(window, ctx, types=["new_task", "update"], title="Count the seals", task=RIGGING, chain=[], u_status="Moved on")
    assert window.task_box.chain() == [{"make": "Count the seals", "kind": "task"}, {"task": RIGGING}]
    assert window.update_line.text() == "" and window.content.toPlainText() == "Moved on\nWords"
    title = ctx.model().task(RIGGING).title
    assert window.draft_label.text() == f"This draft held an update to {title} too: its words are the notes' first line."


# ---- what the review of 2026-12-30 found ----
def elsewhere(ctx, **changes) -> None:
    tasks.update_task(ctx.conn, ctx.settings, RIGGING, at=NOW, via="test", **changes)


def test_a_note_leaves_a_task_closed_elsewhere_closed(window, ctx):
    window.set_task(RIGGING)
    window.content.setPlainText("Plan sent.")
    window.refresh()
    elsewhere(ctx, state="Closed", current_status="All finished")
    window.refresh()
    assert window.types == {"note"} and window.draft().update == {}
    window.save()
    t = Model(ctx.conn).tasks[RIGGING]
    assert (t.state, t.current_status) == ("Closed", "All finished")


def test_an_update_line_leaves_the_state_changed_elsewhere_unless_one_is_picked(window, ctx):
    window.set_task(RIGGING)
    type_update(window, "Handed over")
    elsewhere(ctx, state="Closed")
    window.save()
    t = Model(ctx.conn).tasks[RIGGING]
    assert (t.state, t.current_status) == ("Closed", "Handed over")
    window.show_capture()
    window.set_task(RIGGING)
    window.u_state.setCurrentText("In progress")
    elsewhere(ctx, state="Parked")
    window.save()
    assert Model(ctx.conn).tasks[RIGGING].state == "In progress"


def test_only_the_field_changed_here_is_changed(window, ctx):
    window.set_task(RIGGING)
    window.u_due.set_value("2026-12-01")
    window.u_due.edited.emit()
    elsewhere(ctx, state="Closed", current_status="Done", urgent=True)
    window.refresh()
    assert window.draft().update == {"due": "2026-12-01"}
    window.save()
    t = Model(ctx.conn).tasks[RIGGING]
    assert (t.due, t.state, t.current_status, t.urgent) == ("2026-12-01", "Closed", "Done", True)


def test_a_wait_picked_here_outlives_a_change_elsewhere(window, ctx):
    window.set_task(RIGGING)
    window.u_state.setCurrentText(capture_waiting.WAITING)
    window.u_waiting.people = ["P002"]
    elsewhere(ctx, due="2026-12-01")
    window.refresh()
    assert capture_waiting.is_waiting(window.u_state) and window.waiting_on() == ["P002"] and window.u_due.value() == "2026-12-01"


@pytest.mark.parametrize("mode", ["note", "update"])
@pytest.mark.parametrize("closed", [True, False])
def test_a_name_asked_for_is_given_up_when_the_task_is_opened_for_something_else(ctx, window, mode, closed):
    host = CaptureHost(ctx, window)
    w = host.open(task=RIGGING, mode="new_task")
    assert w.task_box.naming
    if closed:
        w.hide()
        assert w.task is None and not w.task_box.naming  # it held nothing
    again = host.open(task=RIGGING, mode=mode)
    assert not again.task_box.naming and again.task == RIGGING and again.update_row.home == "there"


def test_a_drop_on_a_today_task_after_new_task_goes_on_the_task(ctx, window):
    host = CaptureHost(ctx, window)
    host.open(task=RIGGING, mode="new_task").hide()
    w = host.open(task=RIGGING, mode="update", fields=False)
    w.content.setPlainText("Dropped")
    before = len(Model(ctx.conn).tasks)
    w.save()
    assert w.error.isHidden() and len(Model(ctx.conn).tasks) == before


def test_an_update_whose_item_goes_keeps_its_words_and_stops_the_save(window, ctx):
    window.set_task(RIGGING)
    type_update(window, "Precious")
    window.content.setPlainText("Notes")
    window.set_task(None)
    window.refresh()
    said = "The update needs an item: pick or make one above, or clear the update line."
    assert window.update_line.isEnabled() and window.does.text() == said
    before = len(Model(ctx.conn).captures)
    window.save()
    assert window.error.text() == said and held(window) is window.task_box.edit
    assert window.update_line.text() == "Precious" and len(Model(ctx.conn).captures) == before
    window.update_line.clear()
    window.refresh()
    assert not window.update_line.isEnabled()
    window.save()
    assert len(Model(ctx.conn).captures) == before + 1


def test_meeting_notes_take_the_update_lines_words(window):
    window.set_task(INSTALLATION)
    type_update(window, "Seals are in")
    window.content.setPlainText("Who was there")
    window.toggle_meeting()
    assert window.content.toPlainText() == "Seals are in\nWho was there" and window.update_line.text() == ""
    assert window.draft_label.text() == "The update line's words are now the notes' first line."


def test_done_today_is_an_update_and_saves_as_one(window, ctx):
    window.show_capture(task=RIGGING, mode="update", content="Done today: ")
    assert window.update_line.text() == "Done today: " and held(window) is window.update_line and not window.content.toPlainText()
    QTest.keyClicks(window.update_line, "torqued it")
    window.save()
    t = Model(ctx.conn).tasks[RIGGING]
    assert t.current_status == "Done today: torqued it"
    assert ctx.conn.execute("SELECT 1 FROM status_log WHERE task = ? AND to_value = ?", (RIGGING, t.current_status)).fetchone()


def test_an_update_opened_with_several_lines_has_them_in_the_notes(window):
    window.show_capture(task=RIGGING, mode="update", content="One\nTwo")
    assert window.content.toPlainText() == "One\nTwo" and window.update_line.text() == ""


def test_undo_drops_an_update_nothing_was_typed_in(window):
    window.show_capture(task=RIGGING, mode="update", content="Discussed at Tom: ")
    window.update_line.setText("Discussed at Tom: yes")
    assert "stays open" in window.drop_if_untouched(RIGGING, "Discussed at Tom: ")
    window.update_line.setText("Discussed at Tom: ")
    assert window.drop_if_untouched(RIGGING, "Discussed at Tom: ") == "" and not window.isVisible()


def test_going_from_a_routine_task_to_one_with_rates_changes_nothing(window, ctx):
    elsewhere(ctx, lead_per_day=2.0, start="2026-10-12", due="2026-10-20", leads=["P002"])
    routine = next(t.id for t in ctx.model().tasks.values() if t.recurrence and not t.discarded)
    window.set_task(routine)
    window.set_task(RIGGING)
    fresh = window.does.text()
    assert window.types == {"note"} and window.upd_group.isHidden()
    window.reset_draft()
    window.set_task(RIGGING)
    assert window.does.text() == fresh


@pytest.mark.parametrize("line", ["**recurrence, weekly.", "**meeting, yes."])
def test_a_project_to_make_with_an_entry_it_cant_have_is_refused(window, ctx, line):
    make_home(window, "Seal upgrade", kind="project")
    window.content.setPlainText(line)
    before = len(Model(ctx.conn).tasks)
    window.save()
    assert window.error.text() == tasks.NOT_A_PROJECT and held(window) is window.content and len(Model(ctx.conn).tasks) == before
    window.task_box.set_kind(0, "task")
    window.save()
    assert named(ctx, "Seal upgrade")


# ---- the pinned window (decision 1689) ----
def test_the_pinned_window_has_no_type_toggles_and_says_the_home(window):
    window.pin()
    pin = window.pin_window
    assert not hasattr(pin, "type_boxes") and pin.task_button.text() == "No item picked"
    make_home(window, "order seals")
    pin.sync()
    assert pin.task_button.text() == "+ order seals"
    window.unpin()
