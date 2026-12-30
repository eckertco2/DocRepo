"""The capture window's item box, the task box until release 5.337 (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, release E, decisions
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

from docrepo import capacity, db, kinds, prompts  # noqa: E402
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
    assert window.types == {"note"} and window.asked == "" and window._after_pick is None


def box_type(window, words: str) -> None:
    window.task_box.edit.setFocus()
    QApplication.processEvents()
    QTest.keyClicks(window.task_box.edit, words)


def enter(window) -> None:
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Return)
    QApplication.processEvents()


def labels(window) -> list[str]:
    """The list's rows, without the line saying what the lit kind is (release 5.337)."""
    return [o.label for o in window.task_box.popup.rows() if o.label not in kinds.MAKE_SAYS.values()]


# ---- the box and its list (decision 1304) ----
def test_the_first_row_with_nothing_typed(window):
    window.task_box.edit.setFocus()
    QApplication.processEvents()
    assert window.task_box.popup.isVisible() and labels(window)[:2] == ["No item", "Recent"]
    assert window.task_box.popup.rows()[0].sub == "Keep it unfiled"
    window.open_with_hotkey("update")
    QApplication.processEvents()
    window.task_box.open_list()
    assert labels(window)[0] == "Recent"  # Update's has no No item: an update needs one


def test_enter_picks_the_first_match_and_moves_on(window):
    box_type(window, "rigging")
    assert labels(window) == ["Rigging plan", "+ Make “rigging”"]  # the # list's matches, then Make
    enter(window)
    assert window.task == RIGGING and window.by_hand and QApplication.focusWidget() is window.content
    assert window.task_box.text() == "Reactor impeller upgrade › Installation › Rigging plan"
    assert not window.task_box.popup.isVisible()


def test_tab_picks_after_words_and_with_nothing_typed_just_moves_on(window):
    box_type(window, "install")
    QTest.keyClick(window.task_box.edit, Qt.Key.Key_Tab)
    assert window.task == INSTALLATION and QApplication.focusWidget() is window.content  # past the update line (decision 1681)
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
    assert window.does.text() == "“pump” isn't picked: Enter in the item box picks it."
    window.save()
    assert window.error.text() == "“pump” isn't picked: Enter in the item box picks it."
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
    assert window.task_box.asking() and labels(window)[:2] == ["Under which item?", "No parent"]
    QTest.keyClicks(window.task_box.edit, "pump trials")
    enter(window)
    QTest.keyClicks(window.task_box.edit, "reactor")
    enter(window)


def test_a_chain_of_two_under_a_task_thats_there(window, ctx):
    from docrepo.model import Model

    window.content.setPlainText("Seals for the pump trials are on order.")
    chain_of_two(window)
    box = window.task_box
    assert box.chain() == [{"make": "order seals", "kind": "task"}, {"make": "pump trials", "kind": "task"}, {"task": REACTOR}]
    assert window.task == REACTOR and box.finished() and QApplication.focusWidget() is window.content
    assert box.text() == "Reactor impeller upgrade › + pump trials › + order seals"
    assert window.does.text().startswith("Save puts the notes on <b>order seals</b>. It makes 2 items from the item box.")
    assert [c[1:] for c in box.cards("Reactor impeller upgrade")] == [("order seals", "under pump trials", "task"),
                                                                       ("pump trials", "under Reactor impeller upgrade", "task")]
    window.save()
    m = Model(ctx.conn)
    trials = next(t for t in m.tasks.values() if t.title == "pump trials")
    seals = next(t for t in m.tasks.values() if t.title == "order seals")
    assert m.parents_of(trials.id) == [REACTOR] and m.parents_of(seals.id) == [trials.id]
    assert seals.description == "Seals for the pump trials are on order." and window.types == {"note"}  # and the window's empty
    assert f"{seals.id}, order seals, under pump trials" in ctx.messages[-1][1]


def test_enter_with_nothing_typed_puts_the_chain_at_the_top_level(window, ctx):
    from docrepo.model import Model

    window.content.setPlainText("Count the spare seals")
    box_type(window, "Seal inventory")
    enter(window)
    assert window.does.text() == "Still to say what “Seal inventory” goes under. Enter with nothing typed: top level."
    window.save()  # still asking: Save says so
    assert window.error.text() == "Say what “Seal inventory” goes under first." and window.isVisible()
    window.task_box.edit.setFocus()
    enter(window)
    assert window.task_box.chain() == [{"make": "Seal inventory", "kind": "task"}, {"task": None}] and window.task is None
    assert window.task_box.text() == "+ Seal inventory"
    window.save()
    m = Model(ctx.conn)
    top = next(t for t in m.tasks.values() if t.title == "Seal inventory")
    assert m.parents_of(top.id) == [] and top.description == "Count the spare seals"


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
    assert box.chain() == [{"make": "order seals", "kind": "task"}, {"make": "pump trials", "kind": "task"}, {"task": REACTOR}]
    window.reset_draft()
    box_type(window, "installation > rigging")  # every part there: an ordinary pick
    enter(window)
    assert window.task == RIGGING and box.makes == []
    window.reset_draft()
    box_type(window, "Seal inventory > counts")  # none there: both to make, asking
    enter(window)
    assert box.makes == ["counts", "Seal inventory"] and box.asking()


def test_updates_hotkey_takes_an_item_to_make_too(window):
    """Until release 5.337 an update was only to a task that's there; now a home to make takes its first (decision 1676)."""
    window.open_with_hotkey("update")
    QApplication.processEvents()
    box = window.task_box
    box_type(window, "pump trials")
    assert labels(window) == ["+ Make “pump trials”"]
    box.edit.clear()
    QTest.keyClicks(box.edit, "reactor > installation")
    assert labels(window) == ["Reactor impeller upgrade  ›  Installation"]
    enter(window)
    assert window.task == INSTALLATION and QApplication.focusWidget() is window.update_line
    window.reset_draft()
    window.open_with_hotkey("update")
    box_type(window, "pump trials")
    enter(window)
    assert box.asking() and QApplication.focusWidget() is box.edit
    enter(window)  # top level
    assert QApplication.focusWidget() is window.update_line and window.types == {"new_task"}


# ---- a chain with meeting notes (release 5.328, decision 1616) ----
def test_meeting_notes_keep_the_chain_say_what_save_makes_and_make_it(window, ctx):
    from docrepo.model import Model

    window.content.setPlainText("Kit P-204A is two weeks out.")
    chain_of_two(window)
    window.toggle_meeting()
    assert window.task_box.makes == ["order seals", "pump trials"] and window.task == REACTOR
    assert window.meet_name.text() == "2026-10-08 Discussion" and window.meeting_task() is None
    assert window.meet_what.text().startswith("A new meeting under order seals, which Save makes first")
    assert window.does.text().startswith("Save makes 2 items, then <b>2026-10-08 Discussion</b>, a meeting under <b>order seals</b>, "
                                         "In progress until you close it, and keeps these notes on it.")
    window.toggle_meeting()  # off again: the chain stays
    assert window.task_box.makes == ["order seals", "pump trials"]
    assert window.does.text().startswith("Save puts the notes on <b>order seals</b>.")
    window.toggle_meeting()
    window.save()
    m = Model(ctx.conn)
    by = {t.title: t for t in m.tasks.values()}
    assert m.parents_of(by["2026-10-08 Discussion"].id) == [by["order seals"].id] and by["2026-10-08 Discussion"].meeting
    assert "Made the meeting 2026-10-08 Discussion, under order seals." in ctx.messages[-1][1]


def test_a_chain_typed_after_meeting_and_taken_off_again(window):
    window.set_task("T000010")  # a regular meeting
    window.toggle_meeting()
    assert window.meet_name.text() == "2026-10-08 Business team meeting" and window.agenda_panel.boxes
    assert window.content.value()[0].strip()  # its notes started from its topics
    box_type(window, "order seals")  # over it: afresh, + Make offered
    assert window.task_box.popup.rows()[-2].label == "+ Make “order seals”"
    enter(window)
    assert window.task_box.asking() and window.does.text().startswith("Still to say what “order seals” goes under.")
    assert window.meet_name.text() == "2026-10-08 Discussion"
    enter(window)  # top level
    assert window.does.text().startswith("Save makes 1 item, then <b>2026-10-08 Discussion</b>, a meeting under <b>order seals</b>")
    assert window.notes_agenda(window.ctx.model()) is None and not window.content.value()[0].strip()  # its start went with it
    window.task_box.edit.setFocus()
    for _ in range(2):  # No parent, then the task to make
        QTest.keyClick(window.task_box.edit, Qt.Key.Key_Backspace)
    assert window.task_box.makes == [] and window.meet_name.text() == "" and window.does.text().startswith("Save makes the meeting (name it first)")


def test_a_chain_over_a_one_off_meeting_makes_a_new_one(window, ctx):
    from docrepo import tasks

    one_off = tasks.create_task(ctx.conn, ctx.settings, title="Pump trial kickoff", at=NOW, created_by="test", meeting=True)
    window.toggle_meeting()
    box_type(window, "kickoff > order seals")
    enter(window)
    assert window.task == one_off and window.task_box.makes == ["order seals"]
    assert not window.meet_name.isReadOnly() and window.meet_name.text() == "2026-10-08 Discussion"
    assert window.meet_pick.button.isVisibleTo(window)


def test_a_meetings_follow_ups_go_under_the_lowest_task_to_make(window):
    chain_of_two(window)
    window.toggle_meeting()
    window.content.setPlainText("@Tom call the seal supplier")
    window.read_items()
    assert window._follow_up_home_name() == "order seals"


def test_a_chain_still_asking_stops_a_meetings_save(window, ctx):
    from docrepo.model import Model

    before = set(Model(ctx.conn).tasks)
    window.toggle_meeting()
    window.content.setPlainText("Agreed.")
    box_type(window, "order seals")
    enter(window)
    window.save()
    assert "Say what “order seals” goes under first." in window.error.text() and set(Model(ctx.conn).tasks) == before


def test_a_failed_meeting_save_keeps_the_window_and_makes_no_task(window, ctx, monkeypatch):
    from docrepo import captures
    from docrepo.model import Model

    before = set(Model(ctx.conn).tasks)
    chain_of_two(window)
    window.toggle_meeting()
    window.content.setPlainText("Agreed.")

    def broken(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(captures, "add_capture", broken)
    try:
        window.save()
    except OSError:
        pass  # said by the app's own handler
    assert set(Model(ctx.conn).tasks) == before
    assert window.isVisible() and window.task_box.makes == ["order seals", "pump trials"] and window.meeting_on


@pytest.mark.parametrize("named", [True, False])
def test_a_draft_keeps_the_chain_and_the_meeting(window, ctx, named):
    from docrepo import drafts

    window.content.setPlainText("Seal counts")
    chain_of_two(window)
    window.toggle_meeting()
    if named:
        window.meet_name.clear()
        QTest.keyClicks(window.meet_name, "Seal supplier call")
    window.hide()
    (kept,) = drafts.listed(ctx.data_root)
    window.show_capture()
    assert not window.meeting_on and window.task_box.makes == []
    window.open_draft(kept.id)
    assert window.meeting_on and window.task_box.makes == ["order seals", "pump trials"] and window.task == REACTOR
    name = "Seal supplier call" if named else "2026-10-08 Discussion"
    assert window.meet_name.text() == name and f"then <b>{name}</b>, a meeting under <b>order seals</b>" in window.does.text()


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
    assert kept.data["chain"] == [{"make": "order seals", "kind": "task"}] and kept.data["task_words"] == "pump"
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
    assert kept.data["chain"] == [{"make": "order seals", "kind": "task"}]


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
    assert next(o for o in box.rows() if getattr(o, "add", False)).label == "+ Make “Outage work”"
    box = task_box.TaskBox(window, window.ctx.model)
    asked: list[str] = []
    mine = items.Option("+1", "+ January outage", "New, in another task here", "+1")
    box.kinds_offered = False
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

@pytest.mark.parametrize("kind", ["update", "agenda", "new_task", "note", "today"])
@pytest.mark.parametrize("top", [REACTOR, None])
def test_a_types_hotkey_leaves_meeting_notes_on_a_chain_as_they_are(window, ctx, kind, top):
    from docrepo.model import Model

    if top:
        chain_of_two(window)
    else:
        box_type(window, "order seals")
        enter(window)
        enter(window)
    window.toggle_meeting()
    window.content.setPlainText("Agreed.")
    makes = list(window.task_box.makes)
    window.open_with_hotkey(kind)
    QApplication.processEvents()
    assert window.types == {"note"} and window.meeting_on and window.task_box.makes == makes
    assert not window.quick_mode and window._after_pick is None
    window.save()
    assert not window.error.text()
    assert any(t.title == "2026-10-08 Discussion" for t in Model(ctx.conn).tasks.values())
