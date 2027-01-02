"""The Meetings view (release 5.330, decision 1619), offscreen over the sample data with the made-up debrief: in the sidebar next
to Activity and in the palette; the last 30 days, newest first, with a longer Show; its rows Activity's own; Process with Copilot…
as a button on a row that's Ready to process and on every row's menu; its picks its own; a double-click and Enter opening the
meeting. Made-up people and words only."""
from __future__ import annotations

import os
import time
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402
from test_meeting_activity_ui import browse, meeting_rows, qapp, w  # noqa: E402, F401 - fixtures
from test_meeting_steps import WHEN  # noqa: E402

from libra import meeting_state as ms  # noqa: E402
from libra.detail import PREPARE  # noqa: E402
from libra.save import CaptureDraft, save_capture  # noqa: E402
from libra.ui.lists import meetings  # noqa: E402
from libra.ui.tree_view import KEY_ROLE, LINE_ROLE  # noqa: E402


@pytest.fixture
def view(browse):  # noqa: F811
    wm = browse.w
    wm.old = save_capture(wm.conn, wm.root, wm.fs, wm.settings, CaptureDraft(
        content="The spare rotor is booked.", meeting=True, meeting_name="2026-10-20 Spare rotor"), WHEN).meeting
    browse.act["people"], browse.act["kinds"] = [], ["note"]
    browse.read_again()
    browse.set_view("meetings")
    return browse


def order(b) -> list[str]:
    return [k[1][2:] for i in b.tree.items() if (k := i.data(0, KEY_ROLE))]


def buttons(b) -> dict[str, QPushButton]:
    return {i.data(0, KEY_ROLE)[1][2:]: x for i in b.tree.items() if (box := b.tree.itemWidget(i, 2)) is not None
            for x in box.findChildren(QPushButton)}


def test_the_windows():
    today = date(2026, 12, 29)
    assert meetings.span_of("30d", today) == (date(2026, 11, 30), today)
    assert meetings.span_of("90d", today) == (date(2026, 10, 1), today)
    assert meetings.span_of("all", today)[0] < date(1990, 1, 1)


def test_its_in_the_sidebar_beside_activity_and_in_the_palette(view):
    plan = list(view.nav.members["Plan"])
    assert plan[plan.index("activity") + 1] == "meetings"
    [command] = [c for c in view.palette_commands() if c.group == "View" and c.name == "Meetings"]
    view.set_view("today")
    command.run()
    assert view.view == "meetings"


def test_the_last_30_days_newest_first_drawn_as_activity_draws_them(view):
    wm = view.w
    assert order(view) == [wm.notes_only, wm.meeting]
    mine = {k: i.data(0, LINE_ROLE) for k, i in meeting_rows(view).items()}
    view.act["kinds"], view.act["group"] = ["meeting"], "none"
    view.set_view("activity")
    theirs = {k: i.data(0, LINE_ROLE) for k, i in meeting_rows(view).items()}
    assert {k: (x.title, x.chips, x.icon) for k, x in mine.items()} == {k: (x.title, x.chips, x.icon) for k, x in theirs.items()}


def test_show_goes_further_back(view):
    wm = view.w
    meetings.pick(view, window="90d")
    assert order(view) == [wm.notes_only, wm.meeting, wm.old]
    assert [c.text() for c in view.head.chips.buttons()] == ["Show: last 90 days  ×"]
    view.head.chips.buttons()[0].click()
    assert order(view) == [wm.notes_only, wm.meeting]


def test_its_picks_are_its_own(view):
    wm = view.w
    [row] = view.head.pick_rows()
    assert row.name == "Processing" and row.chips[ms.READY].text() == "Ready to process 1"
    row.pick(ms.READY)
    assert order(view) == [wm.meeting] and view.act["kinds"] == ["note"] and view.act["processing"] == [] and view.act["win"] == "7d"
    view.set_view("activity")
    assert not meeting_rows(view)
    view.set_view("meetings")
    assert order(view) == [wm.meeting]


def test_process_with_copilot_is_a_button_on_a_ready_row_and_on_every_rows_menu(view, monkeypatch):
    from libra.ui import meeting_prepare

    wm, asked = view.w, []
    monkeypatch.setattr(meeting_prepare, "prepare", lambda b, meeting: asked.append(meeting))
    assert {k: b.text() for k, b in buttons(view).items()} == {wm.meeting: meetings.PROCESS}
    buttons(view)[wm.meeting].click()
    for item in meeting_rows(view).values():
        menu = view.tree.row_menu(item)
        [action] = [a for a in menu.actions() if a.text() == PREPARE]
        action.trigger()
        menu.deleteLater()
    assert asked == [wm.meeting, wm.notes_only, wm.meeting]
    view.head.pick_rows()[0].pick(ms.NO_TRANSCRIPT)  # none ready shown: no empty column
    assert not buttons(view) and view.tree.columnCount() == 2


def test_many_ready_meetings_are_drawn_fast_and_get_their_buttons_as_theyre_reached(view, monkeypatch):
    """Release 5.330's review: a button put on as each row was added had the tree lay out every row again each time."""
    conn = view.conn
    by = conn.execute("SELECT created_by FROM tasks LIMIT 1").fetchone()[0]
    conn.executemany("INSERT INTO tasks (id, title, state, meeting, created, created_by) VALUES (?, ?, 'Not started', 1, ?, ?)",
                     [(f"T9{i:05d}", f"2026-12-{1 + i % 10:02d} Meeting {i}", "2026-12-01 08:00:00", by) for i in range(400)])
    conn.commit()
    monkeypatch.setattr(ms, "states", lambda _c, _r, _s, _m, ids: {x: ms.State(ms.READY) for x in ids})
    view.read_again()
    took = []
    for _ in range(3):
        start = time.perf_counter()
        view.render_list()
        took.append(time.perf_counter() - start)
        QApplication.processEvents()
    assert min(took) < 1.0, took  # 0.07 s alone, 2.4 s as it was: room for a busy computer
    assert 0 < len(buttons(view)) < 100
    last = list(view.tree.items())[-1]
    assert view.tree.itemWidget(last, 2) is None
    view.tree.scrollToBottom()
    QApplication.processEvents()
    [button] = view.tree.itemWidget(last, 2).findChildren(QPushButton)
    assert button.text() == meetings.PROCESS


def test_a_meeting_with_no_date_in_its_name_shows_its_day_when_the_days_column_goes(view):
    wm = view.w
    wm.conn.execute("UPDATE tasks SET title = 'Pump trip debrief' WHERE id = ?", (wm.meeting,))
    wm.conn.commit()
    view.read_again()
    view.render_list()
    mine = {k: i.data(0, LINE_ROLE) for k, i in meeting_rows(view).items()}
    assert mine[wm.meeting].day == "10 Dec" and mine[wm.notes_only].day == ""  # the other's name has it
    tree, line = view.tree, mine[wm.meeting]
    tree.setColumnHidden(1, False)  # a narrow list may have hidden it already
    second = tree.itemDelegate().second_words
    on = {line.chips[0][0]}
    assert second(line, on) == line.second
    tree.setColumnHidden(1, True)
    assert second(line, on).startswith("10 Dec") and second(line, set()).startswith("10 Dec · Ready to process")
    assert not second(mine[wm.notes_only], on).startswith("11 Dec")


def test_a_click_shows_a_meeting_and_a_double_click_or_enter_opens_it(view, monkeypatch):
    from libra.ui import workspace

    wm, opened = view.w, []
    monkeypatch.setattr(workspace, "open_row", lambda b, task: opened.append(task))
    row = meeting_rows(view)[wm.meeting]
    view.tree.setCurrentItem(row)
    assert view.sel == ("task", wm.meeting) and view.tree.currentItem() is row
    view.render_list()  # drawn again: the row still chosen
    assert view.tree.currentItem().data(0, KEY_ROLE) == ("actline", f"m:{wm.meeting}")
    view.double_click(view.tree.currentItem())
    QApplication.sendEvent(view.tree, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert opened == [wm.meeting, wm.meeting]


def test_nothing_in_the_window_offers_every_meeting(view, monkeypatch):
    monkeypatch.setattr(meetings, "WINDOWS", (("30d", "Last 1 day", 1), *meetings.WINDOWS[1:]))
    view.ctx.now = lambda: WHEN.replace(year=2027)
    view.read_again()
    empty = view.tree._empty.empty
    assert empty.button == "Show every meeting"
    empty.action()
    assert len(order(view)) >= 3
