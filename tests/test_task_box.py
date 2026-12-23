"""The capture window's task box (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, release E, decisions
1302 to 1305): a task typed or picked in a box on the top line, its list the # list's rows, and a chain of tasks to make.
Offscreen, over the sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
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


def test_leaving_the_box_without_a_pick_forgets_the_update_hotkey(window):
    """The fault (decision 1304): Update's hotkey with no task opened the list, and after Esc a later pick by hand still
    switched the window to Update. Leaving the box without a pick forgets it."""
    window.open_with_hotkey("update")
    QApplication.processEvents()
    QTest.keyClick(QApplication.focusWidget() or window, Qt.Key.Key_Escape)  # the list shuts
    window.content.setFocus(Qt.FocusReason.MouseFocusReason)  # and the cursor leaves with nothing picked
    QApplication.processEvents()
    window._picked(INSTALLATION)  # a pick by hand, later
    assert window.types == {"note"} and window._after_pick is None


def box_type(window, words: str) -> None:
    window.task_box.edit.setFocus()
    QApplication.processEvents()
    QTest.keyClicks(window.task_box.edit, words)


def enter(window) -> None:
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Return)
    QApplication.processEvents()


def labels(window) -> list[str]:
    return [o.label for o in window.task_box.popup.rows()]


# ---- the box and its list (decision 1304) ----
def test_each_types_first_row_with_nothing_typed(window):
    window.task_box.edit.setFocus()
    QApplication.processEvents()
    assert window.task_box.popup.isVisible() and labels(window)[:2] == ["None", "Recent"]
    window.choose_type("new_task")
    window.task_box.open_list()
    assert window.task_box.popup.rows()[0].sub == "A new top-level task"
    window.open_with_hotkey("update")
    QApplication.processEvents()
    window.task_box.open_list()
    assert labels(window)[0] == "Recent"  # Update has no None: an update is to a task that's there


def test_enter_picks_the_first_match_and_moves_on(window):
    box_type(window, "rigging")
    assert labels(window) == ["Rigging plan", "+ Make “rigging”"]  # the # list's matches, then Make
    enter(window)
    assert window.task == RIGGING and window.by_hand and QApplication.focusWidget() is window.content
    assert window.task_box.text() == "Reactor impeller upgrade › Installation › Rigging plan"
    assert not window.task_box.popup.isVisible()


def test_tab_picks_after_words_and_with_nothing_typed_just_moves_on(window):
    window.choose_type("new_task")
    box_type(window, "install")
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Tab)
    assert window.task == INSTALLATION and QApplication.focusWidget() is window.title
    window.reset_draft()
    window.task_box.edit.setFocus()
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Tab)  # nothing typed, no row moved to: nothing picked
    assert window.task is None and QApplication.focusWidget() is window.content


def test_esc_shuts_the_list_only(window):
    box_type(window, "rig")
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Escape)
    assert not window.task_box.popup.isVisible() and window.isVisible() and window.task_box.words() == "rig"
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Escape)  # the list shut: Esc is the window's again
    assert not window.isVisible()


def test_words_left_unpicked_stop_save(window, ctx):
    window.content.setPlainText("Pump trials went well.")
    box_type(window, "pump")
    window.content.setFocus(Qt.FocusReason.MouseFocusReason)
    QApplication.processEvents()
    assert window.does.text() == "“pump” isn't picked: Enter in the task box picks it."
    window.save()
    assert window.error.text() == "“pump” isn't picked: Enter in the task box picks it."
    assert QApplication.focusWidget() is window.task_box.edit and window.isVisible() and not ctx.messages


def test_a_task_picked_in_the_box_holds_against_the_texts_hash(window):
    box_type(window, "rigging")
    enter(window)
    window.content.setPlainText("Crane booked #Installation")
    window.refresh()
    assert window.task == RIGGING  # picked by hand: the text's # no longer picks it


def test_typing_over_a_picked_task_starts_afresh(window):
    box_type(window, "rigging")
    enter(window)
    box_type(window, "inst")
    assert window.task is None and window.task_box.words() == "inst" and labels(window)[0] == "Installation"


# ---- a chain of tasks to make (decision 1305) ----
def chain_of_two(window) -> None:
    """order seals under pump trials, under Reactor impeller upgrade: typed, as the plan's example."""
    box_type(window, "order seals")
    assert labels(window) == ["+ Make “order seals”"]
    enter(window)
    assert window.task_box.asking() and labels(window)[:2] == ["Under which task?", "No parent"]
    QTest.keyClicks(window.task_box.edit, "pump trials")
    assert window.task_box.popup.rows()[-1].sub == "A new task over “order seals”, made when you save"
    enter(window)
    QTest.keyClicks(window.task_box.edit, "reactor")
    enter(window)


def test_a_chain_of_two_under_a_task_thats_there(window, ctx):
    from docrepo.model import Model

    window.content.setPlainText("Seals for the pump trials are on order.")
    chain_of_two(window)
    box = window.task_box
    assert box.chain() == [{"make": "order seals"}, {"make": "pump trials"}, {"task": REACTOR}]
    assert window.task == REACTOR and box.finished() and QApplication.focusWidget() is window.content
    assert box.text() == "Reactor impeller upgrade › + pump trials › + order seals"
    assert window.does.text().startswith("Save puts the note on <b>order seals</b>. It makes 2 more tasks above it.")
    assert [c[1:] for c in box.cards("Reactor impeller upgrade")] == [("order seals", "under pump trials"),
                                                                               ("pump trials", "under Reactor impeller upgrade")]
    window.save()
    m = Model(ctx.conn)
    trials = next(t for t in m.tasks.values() if t.title == "pump trials")
    seals = next(t for t in m.tasks.values() if t.title == "order seals")
    assert m.parents_of(trials.id) == [REACTOR] and m.parents_of(seals.id) == [trials.id]
    assert ctx.messages[-1][1].startswith(f"Made pump trials ({trials.id}), under Reactor impeller upgrade, and order seals ({seals.id}), "
                                          "under pump trials.")


def test_enter_with_nothing_typed_puts_the_chain_at_the_top_level(window, ctx):
    from docrepo.model import Model

    window.choose_type("new_task")
    window.title.setText("Count the spare seals")
    box_type(window, "Seal inventory")
    enter(window)
    assert window.does.text() == "Still to say what “Seal inventory” goes under. Enter with nothing typed: top level."
    window.save()  # still asking: Save says so
    assert window.error.text() == "Say what “Seal inventory” goes under first." and window.isVisible()
    window.task_box.edit.setFocus()
    enter(window)
    assert window.task_box.chain() == [{"make": "Seal inventory"}, {"task": None}] and window.task is None
    assert window.task_box.text() == "+ Seal inventory"  # with New task's own grey crumb under it
    window.save()
    m = Model(ctx.conn)
    top = next(t for t in m.tasks.values() if t.title == "Seal inventory")
    new = next(t for t in m.tasks.values() if t.title == "Count the spare seals")
    assert m.parents_of(top.id) == [] and m.parents_of(new.id) == [top.id]


def test_backspace_takes_each_link_off_in_turn(window):
    chain_of_two(window)
    box = window.task_box
    box.edit.setFocus()
    QTest.keyClick(box.edit, Qt.Key.Key_Backspace)  # the task it ended on
    assert window.task is None and box.makes == ["order seals", "pump trials"] and box.asking()
    QTest.keyClick(box.edit, Qt.Key.Key_Backspace)
    assert box.makes == ["order seals"]
    QTest.keyClick(box.edit, Qt.Key.Key_Backspace)
    assert box.makes == [] and box.chain() == []
    window.reset_draft()
    box_type(window, "Seal inventory")
    enter(window)
    enter(window)  # top level
    QTest.keyClick(box.edit, Qt.Key.Key_Backspace)  # No parent comes off: it asks again
    assert box.makes == ["Seal inventory"] and box.asking()


def test_a_path_typed_with_arrows(window):
    box = window.task_box
    box_type(window, "reactor > pump trials > order seals")
    (row,) = box.popup.rows()
    assert row.label == "Reactor impeller upgrade  ›  + pump trials  ›  + order seals"  # as board D's path row
    enter(window)
    assert box.chain() == [{"make": "order seals"}, {"make": "pump trials"}, {"task": REACTOR}]
    window.reset_draft()
    box_type(window, "installation > rigging")  # every part there: an ordinary pick
    enter(window)
    assert window.task == RIGGING and box.makes == []
    window.reset_draft()
    box_type(window, "Seal inventory > counts")  # none there: both to make, asking
    enter(window)
    assert box.makes == ["counts", "Seal inventory"] and box.asking()


def test_an_update_takes_only_a_task_thats_there(window):
    window.open_with_hotkey("update")
    QApplication.processEvents()
    box = window.task_box
    box_type(window, "pump trials")
    assert labels(window) == ["No task matches"]  # no Make
    box.edit.clear()
    QTest.keyClicks(box.edit, "reactor > pump trials")
    assert "+ Make" not in " ".join(labels(window)) and "›" not in " ".join(labels(window))
    box.edit.clear()
    QTest.keyClicks(box.edit, "reactor > installation")
    assert labels(window) == ["Reactor impeller upgrade  ›  Installation"]
    enter(window)
    assert window.task == INSTALLATION and window.types == {"update"}


def test_choosing_update_or_meeting_notes_takes_the_chain_off(window):
    box_type(window, "order seals")
    enter(window)
    window.set_task(INSTALLATION)
    window.choose_type("update")
    assert window.task_box.makes == []
    window.reset_draft()
    box_type(window, "order seals")
    enter(window)
    window.toggle_meeting()
    assert window.task_box.makes == []


def test_the_items_panels_cards_rename_a_task_to_make(window):
    chain_of_two(window)
    window.read_items()
    cards = window.item_cards.chain_cards
    assert [c.findChild(type(window.title), "chainName").text() for c in cards] == ["order seals", "pump trials"]
    name = cards[1].findChild(type(window.title), "chainName")
    name.setText("pump trial runs")
    name.editingFinished.emit()
    assert window.task_box.makes == ["order seals", "pump trial runs"]
    assert window.task_box.text() == "Reactor impeller upgrade › + pump trial runs › + order seals"


def test_a_draft_keeps_the_chain_and_the_words(window, ctx):
    from docrepo import drafts

    window.content.setPlainText("Seal counts")
    box_type(window, "order seals")
    enter(window)
    QTest.keyClicks(window.task_box.edit, "pump")
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    assert kept.data["chain"] == [{"make": "order seals"}] and kept.data["task_words"] == "pump"
    window.show_capture()
    window.open_draft(kept.id)
    assert window.task_box.makes == ["order seals"] and window.task_box.words() == "pump" and window.task_box.asking()


def test_a_drafts_gone_task_is_dropped_and_the_box_asks_again(window, ctx):
    from docrepo import drafts

    window.content.setPlainText("Seal counts")
    chain_of_two(window)
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    data = dict(kept.data, task="T999999", chain=[{"make": "order seals"}, {"make": "pump trials"}, {"task": "T999999"}])
    drafts.write(ctx.fs, ctx.data_root, kept.id, data)
    window.show_capture()
    window.open_draft(kept.id)
    assert window.task is None and window.task_box.makes == ["order seals", "pump trials"] and window.task_box.asking()


# ---- the window's size (decision 1306) ----
def test_it_opens_small_and_grows_with_the_text_keeping_its_top(window):
    assert window.height() <= window.least_height() + 120  # the empty window: about six lines of text
    top, was = window.y(), window.height()
    window.content.setFocus()
    window.content.setPlainText("\n".join(f"line {i}" for i in range(14)))
    QApplication.processEvents()
    window._fit()
    QApplication.processEvents()
    assert window.height() > was and window.y() == top


def test_past_the_windows_room_the_text_scrolls_itself_keeping_its_caret_in_view(window):
    """Then the text scrolls (decision 1306): since release 5.282 the text is held to the room the window has, so it
    scrolls itself and its caret stays in view, where the window's page used to scroll, leaving the caret below it."""
    screen = window.screen().availableGeometry().height()
    box = window.content
    box.setFocus()
    for n in range(40):
        QTest.keyClicks(box, f"Line {n} of the walkdown, with the guards checked and the seals noted")
        QTest.keyClick(box, Qt.Key.Key_Return)
    for _ in range(6):
        QApplication.processEvents()
    assert window.height() <= int(screen * 0.88) and box.most is not None
    assert box.verticalScrollBar().isVisible() and window.scroll.verticalScrollBar().value() == 0
    caret = box.viewport().mapTo(window.scroll.viewport(), box.cursorRect().bottomLeft())
    assert 0 <= caret.y() <= window.scroll.viewport().height()  # the caret in view
    box.clear()  # fewer words than the room: held no more
    for _ in range(6):
        QApplication.processEvents()
    assert box.most is None and not box.verticalScrollBar().isVisible()


def test_a_chain_or_words_in_the_box_alone_are_kept_in_drafts(window, ctx):
    from docrepo import drafts

    box_type(window, "pump")
    assert window.holds_draft()
    window.reset_draft()
    window.set_task(INSTALLATION)
    assert not window.holds_draft()  # a task picked and nothing else isn't (decision 333)
    box_type(window, "order seals")  # typing over it starts afresh
    enter(window)
    window.content.setFocus()
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    assert kept.data["chain"] == [{"make": "order seals"}]


def test_the_agenda_stays_narrow_until_its_used_so_the_box_has_the_room(window):
    """The top line as board A draws it (release 5.268): the Agenda is narrow while it's empty and hasn't the keyboard,
    wide once it has an agenda picked or the keyboard, and narrow again when it's emptied and left."""
    from docrepo.ui.capture_window import AGENDA_NARROW, AGENDA_WIDE
    from docrepo.ui.widgets import Chip

    agenda = window.agenda
    window.resize(1200, window.height())  # offscreen fonts are wide: room for the line, so the box isn't at its least
    QApplication.processEvents()
    assert agenda.width() == AGENDA_NARROW
    narrow_box = window.task_box.width()
    agenda.edit.setFocus()
    QApplication.processEvents()
    assert agenda.width() == AGENDA_WIDE
    assert window.task_box.width() <= narrow_box - (AGENDA_WIDE - AGENDA_NARROW)  # the room the Agenda gives back is the box's
    window.task_box.edit.setFocus()
    QApplication.processEvents()
    assert agenda.width() == AGENDA_NARROW
    agenda.add(Chip("T000001", "Reactor impeller upgrade"))
    QApplication.processEvents()
    assert agenda.width() == AGENDA_WIDE
    agenda.remove(0)
    QApplication.processEvents()
    assert agenda.width() == AGENDA_NARROW


def test_the_lowest_crumb_is_cut_only_when_its_the_only_one_left(window):
    """Crumbs that don't fit fold from the top (release 5.268): the fold's "…" crumb is counted as they fold, so the lowest,
    the task the capture goes on, is never cut while a crumb above it still shows."""
    chain_of_two(window)
    box = window.task_box
    seen_folded = False
    for w in range(900, 1500, 6):  # the window's width: the box takes what the line leaves
        window.resize(w, window.height())
        QApplication.processEvents()
        shown = [c for c in box._parts if c.objectName() == "crumb" and not c.isHidden()]
        folded = any(c.property("fold") for c in shown)
        seen_folded = seen_folded or folded
        if shown and shown[-1].text() != shown[-1].property("whole"):  # the lowest cut, to "…" or to fewer words
            assert [bool(c.property("fold")) for c in shown] in ([True, False], [False]), (w, [c.text() for c in shown])
    assert seen_folded


def test_the_meeting_workspaces_hooks_give_rows_of_its_own_and_its_words(window):
    """Release 5.314 (decision 1519): Under's own rows come before the tasks, a pick of one sends its ref, and a task to make
    says what makes it; without them, the capture window's box is as it was."""
    from docrepo import items
    from docrepo.ui import task_box

    box = window.task_box
    box.edit.setText("Outage work")
    assert next(o for o in box.rows() if getattr(o, "add", False)).sub == "A new task, made when you save"
    box = task_box.TaskBox(window, window.ctx.model)
    asked: list[str] = []
    mine = items.Option("+1", "+ January outage", "New, in another task here", "+1")
    box.extra_rows = lambda q: asked.append(q) or ([mine] if "january" in q.casefold() or not q else [])
    box.made_words = "made by Make tasks"
    assert box.rows()[1] is mine and asked == [""]
    box.edit.setText("january")
    rows = box.rows()
    assert rows[0] is mine and rows[-1].label == "+ Make “january”" and rows[-1].sub == "A new task, made by Make tasks"
    picked: list = []
    box.picked.connect(picked.append)
    box._choose(rows[-1])
    box.edit.setText("Outage")
    assert box.rows()[-1].sub == "A new task over “january”, made by Make tasks"
    box._choose(mine)
    assert picked == ["+1"] and box.makes == ["january"]
    box.deleteLater()
