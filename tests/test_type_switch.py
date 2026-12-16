"""The type switch and the capture window worked by keys (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md,
release E, decisions 1300 to 1303): one tab stop for the capture's type, worked by the arrows; the window opening on it; and
Tab through the fields only. Offscreen, over the sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.type_switch import TypeSwitch, types_key  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR, INSTALLATION, BUSINESS_MEETING = "T000001", "T000008", "T000010"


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
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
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


# ---- the switch alone ----
def test_the_switch_steps_one_type_alone_without_wrapping(qapp):
    s = TypeSwitch()
    chosen, entered, typed = [], [], []
    s.chosen.connect(chosen.append)
    s.entered.connect(lambda: entered.append(True))
    s.typed.connect(lambda e: typed.append(e.text()))
    s.sync({"note"})
    assert s.step(-1) is None and s.step(1) == "new_task"
    s.sync({"update"})
    assert s.step(1) is None and s.step(-1) == "new_task"
    s.sync({"note", "update"})  # two ticked (Alt and its letter): the arrows choose one beside them
    assert (s.step(-1), s.step(1)) == ("note", "update")
    s.sync({"note"})
    key(s, Qt.Key.Key_Right)
    key(s, Qt.Key.Key_Left)  # still on Note: Left chooses nothing
    key(s, Qt.Key.Key_Return)
    key(s, Qt.Key.Key_Space, text=" ")  # Space does nothing
    key(s, Qt.Key.Key_P, text="p")
    key(s, Qt.Key.Key_P, Qt.KeyboardModifier.ShiftModifier, "P")
    key(s, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier, "\x10")  # Ctrl+P is the window's
    assert chosen == ["new_task"] and entered == [True] and typed == ["p", "P"]
    s.deleteLater()


def test_which_keys_type_a_character():
    def ev(k, mods, text):
        return QKeyEvent(QEvent.Type.KeyPress, k, mods, text)

    ctrl, alt, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ShiftModifier
    assert types_key(ev(Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"))
    assert types_key(ev(Qt.Key.Key_NumberSign, shift, "#"))
    assert types_key(ev(Qt.Key.Key_E, ctrl | alt, "€"))  # AltGr on Windows types a character of its own
    assert not types_key(ev(Qt.Key.Key_N, alt, "n"))  # Alt+N is the window's
    assert not types_key(ev(Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " "))
    assert not types_key(ev(Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier, "\t"))
    assert not types_key(ev(Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "\x1b"))


def test_a_click_chooses_alone_and_ctrl_click_ticks_beside(qapp):
    s = TypeSwitch()
    chosen, ticked = [], []
    s.chosen.connect(chosen.append)
    s.ticked.connect(lambda k, on: ticked.append((k, on)))
    s.sync({"note"})
    s.resize(s.sizeHint())
    QTest.mouseClick(s.type_boxes["update"], Qt.MouseButton.LeftButton)
    assert chosen == ["update"] and not s.type_boxes["update"].isChecked()  # the window says what's lit, through sync
    QTest.mouseClick(s.type_boxes["new_task"], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
    assert ticked == [("new_task", True)]
    s.deleteLater()


# ---- the switch in the window (decision 1301) ----
def test_the_arrows_choose_one_type_alone_and_keep_the_cursor(window):
    sw = window.type_switch
    assert focus() is sw
    key(sw, Qt.Key.Key_Right)
    assert window.types == {"new_task"} and focus() is sw and window.join_word.text() == "under"
    assert window.title_field.isVisibleTo(window)  # New task's title shows; the arrows don't jump to it
    key(sw, Qt.Key.Key_Right)  # Update with no task: chosen, the Save line asking for one
    assert window.types == {"update"} and focus() is sw and window.does.text() == "Pick the task to update."
    assert window.join_word.text() == "on"
    key(sw, Qt.Key.Key_Left)
    key(sw, Qt.Key.Key_Left)
    assert window.types == {"note"} and window.type_switch.ticked_keys() == ["note"]


def test_update_chosen_with_no_task_then_save_puts_the_cursor_in_the_task_box(window):
    key(window.type_switch, Qt.Key.Key_Right)
    key(window.type_switch, Qt.Key.Key_Right)
    window.content.setPlainText("Seals arrived.")
    window.save()
    assert window.error.text() == "Pick a task to update first." and focus() is window.task_box.edit
    assert window.isVisible()


def test_enter_and_tab_on_the_switch_reach_the_task_box(window):
    key(window.type_switch, Qt.Key.Key_Return)
    assert focus() is window.task_box.edit
    window.type_switch.setFocus()
    QTest.keyClick(window.type_switch, Qt.Key.Key_Tab)
    assert focus() is window.task_box.edit


def test_a_letter_on_the_switch_starts_the_note(window):
    window.content.setPlainText("Pump trials: day one went well.")
    window.type_switch.setFocus()
    QTest.keyClick(window.type_switch, Qt.Key.Key_Return)  # (QTest stops the run on a typed "\n": no key of its own)
    assert focus() is window.task_box.edit  # Enter went on to the task box
    window.type_switch.setFocus()
    key(window.type_switch, Qt.Key.Key_A, text="A")
    assert focus() is window.content and window.content.toPlainText() == "Pump trials: day one went well.A"  # at its end


def test_a_hash_and_a_dash_typed_on_the_switch_do_what_they_do_in_the_text(window):
    key(window.type_switch, Qt.Key.Key_NumberSign, Qt.KeyboardModifier.ShiftModifier, "#")
    assert window.content.toPlainText() == "#" and window.ref_popup.isVisible()  # the # list opens
    window.reset_draft()
    window.type_switch.setFocus()
    key(window.type_switch, Qt.Key.Key_Minus, text="-")
    QTest.keyClicks(window.content, " order seals")
    assert window.content.textCursor().block().textList() is not None  # "- " starts a list there


def test_a_letter_goes_to_the_new_tasks_empty_title(window):
    key(window.type_switch, Qt.Key.Key_Right)  # New task
    key(window.type_switch, Qt.Key.Key_P, Qt.KeyboardModifier.ShiftModifier, "P")
    assert focus() is window.title and window.title.text() == "P" and window.content.toPlainText() == ""
    window.type_switch.setFocus()
    key(window.type_switch, Qt.Key.Key_U, text="u")  # the title has words now: the text takes it
    assert focus() is window.content and window.content.toPlainText() == "u" and window.title.text() == "P"


def test_space_does_nothing_on_the_switch(window):
    key(window.type_switch, Qt.Key.Key_Space, text=" ")
    assert window.types == {"note"} and window.content.toPlainText() == "" and focus() is window.type_switch


def test_alt_and_its_letter_tick_a_second_type_and_the_switch_lights_both(window):
    window.set_task(INSTALLATION)
    window.type_switch.setFocus()
    window._alt_type("new_task")
    window._alt_type("note")
    assert window.types == {"note", "new_task"} and window.type_switch.ticked_keys() == ["note", "new_task"]
    window._alt_type("update")
    assert window.type_switch.ticked_keys() == ["note", "new_task", "update"]


def test_a_click_on_a_segment_chooses_alone_and_ctrl_click_ticks_beside(window):
    window.set_task(INSTALLATION)
    QTest.mouseClick(window.type_boxes["update"], Qt.MouseButton.LeftButton)
    assert window.types == {"update"} and focus() is window.type_switch
    QTest.mouseClick(window.type_boxes["note"], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
    assert window.types == {"update", "note"} and window.type_switch.ticked_keys() == ["note", "update"]
    QTest.mouseClick(window.type_boxes["note"], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
    assert window.types == {"update"}


def test_make_it_a_task_disables_the_switch(window, ctx):
    from docrepo.model import Model

    unfiled = next(c.id for c in Model(ctx.conn).live_captures() if not Model(ctx.conn).capture_tasks(c))
    window.show_capture(from_capture=unfiled)
    assert not window.type_switch.isEnabled() and window.types == {"new_task"}
    key(window.type_switch, Qt.Key.Key_Left)
    assert window.types == {"new_task"}


# ---- where the cursor starts (decision 1302) ----
def held(window) -> object:
    """The window's own focus widget: shown again offscreen, it isn't the active window."""
    QApplication.processEvents()
    return window.focusWidget()


def test_the_window_opens_on_the_type(window):
    assert held(window) is window.type_switch  # the main hotkey
    window.hide()
    window.open_with_hotkey("note")
    assert held(window) is window.type_switch and window.types == {"note"}
    window.hide()
    window.open_with_hotkey("new_task")
    assert held(window) is window.type_switch and window.types == {"new_task"}


def test_a_draft_opens_on_the_type(window, ctx):
    from docrepo import drafts

    window.content.setPlainText("Seal inventory counted.")
    window.hide()  # kept in Drafts
    window.show_capture()
    (kept,) = drafts.listed(ctx.data_root)
    window.open_draft(kept.id)
    assert held(window) is window.type_switch and window.content.toPlainText() == "Seal inventory counted."
    window.activateWindow()
    window.type_switch.setFocus()
    key(window.type_switch, Qt.Key.Key_X, text="x")  # a typed letter just continues the text
    assert window.content.toPlainText() == "Seal inventory counted.x"


@pytest.mark.parametrize("kind", ["update", "agenda"])
def test_updates_and_agendas_hotkey_with_no_task_opens_the_box_and_its_list(window, kind):
    window.hide()
    window.open_with_hotkey(kind)
    assert held(window) is window.task_box.edit
    assert window._after_pick == kind and window.task_box.kind == "update"  # its rows are an update's: a task that's there
    window.task_box.open_list()
    rows = window.task_box.popup.rows()
    assert window.task_box.popup.isVisible() and all(getattr(o, "ref", "-") for o in rows if not hasattr(o, "heading"))
    assert not any(getattr(o, "add", False) for o in rows)  # no None, no Make: an update is to a task that's there
    window.reset_draft()
    assert window._after_pick is None and window.task_box.kind == "note"


def test_updates_hotkey_with_a_task_opens_on_the_text_and_agendas_on_the_agenda(window):
    window.set_task(INSTALLATION)
    window.hide()
    window.open_with_hotkey("update")
    assert held(window) is window.content and window.types == {"update"}
    window.hide()
    window.open_with_hotkey("agenda")
    assert held(window) is window.agenda.edit


def test_the_mods_page_the_meetings_name_and_a_quick_task_as_before(window):
    window.hide()
    window.show_capture(mods=True)
    assert held(window) is window.mods.text
    window.show_mods(False)
    window.reset_draft()
    window.hide()
    window.show_capture(meeting=True)
    assert held(window) is window.meet_name
    window.reset_draft()
    window.hide()
    window.open_quick_task()
    assert held(window) is window.title


def test_make_it_a_task_opens_on_its_title(window, ctx):
    from docrepo.model import Model

    m = Model(ctx.conn)
    unfiled = next(c.id for c in m.live_captures() if not m.capture_tasks(c))
    window.hide()
    window.show_capture(from_capture=unfiled)
    assert held(window) is window.title


# ---- Tab through the fields, and nothing else (decision 1303) ----
def tab_round(window, start, back: bool = False) -> list:
    seen = [start]
    start.setFocus()
    QApplication.processEvents()
    for _ in range(6):
        w = focus()
        if back:
            key(w, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        else:
            QTest.keyClick(w, Qt.Key.Key_Tab)
        QApplication.processEvents()
        if focus() is seen[-1] or focus() is window.content and seen[-1] is window.content:
            break
        seen.append(focus())
        if focus() is window.content or focus() is window.type_switch:
            break
    return seen


def test_tab_goes_through_the_fields_for_each_type(window):
    names = {id(window.type_switch): "switch", id(window.task_box.edit): "box", id(window.u_state): "state",
             id(window.meet_name): "meeting", id(window.title): "title", id(window.content): "text"}

    def order(start, back=False):
        return [names.get(id(w), type(w).__name__) for w in tab_round(window, start, back)]

    assert order(window.type_switch) == ["switch", "box", "text"]  # a note
    window.choose_type("new_task")
    assert order(window.type_switch) == ["switch", "box", "title", "text"]
    window.set_task(INSTALLATION)
    window.choose_type("update")
    assert order(window.type_switch) == ["switch", "box", "state", "text"]
    assert order(window.content, back=True) == ["text", "state", "box", "switch"]
    window.reset_draft()
    window.set_task(REACTOR)
    window.toggle_meeting()
    assert order(window.task_box.edit) == ["box", "meeting", "text"]


def test_today_the_agenda_and_the_icon_buttons_take_the_mouse_only(window):
    for w in (window.today_button, window.agenda.edit, window.meeting_button, window.expand_button, window.pin_button,
              window.mods_button):
        assert w.focusPolicy() == Qt.FocusPolicy.ClickFocus


def test_shift_tab_in_the_text(window):
    """Qt's own: on a plain line, Shift+Tab with Windows' tab character typed a tab there (checked offscreen first, so pinned
    here). Now it goes back to the field before; on a list item it still takes the item out a level."""
    window.choose_type("new_task")
    window.content.setFocus()
    window.content.setPlainText("Pump trials")
    key(window.content, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier, "\t")
    assert focus() is window.title and window.content.toPlainText() == "Pump trials"
    window.content.setFocus()
    window.content.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(window.content, Qt.Key.Key_Return)
    QTest.keyClicks(window.content, "- order seals")
    QTest.keyClick(window.content, Qt.Key.Key_Tab)  # into a level
    block = window.content.textCursor().block()
    level = block.textList().format().indent()
    key(window.content, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier, "\t")
    assert focus() is window.content and window.content.textCursor().block().textList().format().indent() == level - 1
