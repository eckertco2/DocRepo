"""Release 5.272, a meeting's name picked from Outlook in the capture window (the design workspace's
``docs/mods/meeting-pick-plan.md``, decisions 1336 to 1341), offscreen, with a made-up week standing in for Outlook
(``ctx.upcoming``): the calendar button and when it's there, Alt+Down and the button opening the list on the meeting chosen,
the keys, typing that narrows it, a pick (its name, and with no task picked what its link brings), Outlook closed, the read
every 5 minutes and F5, and Save. Every subject, place and name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import meetings, outlook, tasks  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.meetings import FREE, Appointment, UpcomingCalendar  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import meeting_pick, today_meetings  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_list import Words  # noqa: E402

NOW = datetime(2026, 10, 8, 10, 40)  # a Thursday
TOM, RIGGING, BUSINESS, INSTALLATION = "P003", "T000012", "T000010", "T000008"
ONE_TO_ONE, REVIEW, WEEKLY, OUTAGE = "Tom / Me: weekly 1:1", "Rigging plan review", "Business team meeting", "Spring outage review"


def on(d: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, d, h, m)


WEEK = [
    Appointment("Morning safety huddle", on(8, 7, 30), on(8, 7, 45), "Control room", recurring=True),  # ended
    Appointment(REVIEW, on(8, 10, 30), on(8, 11), "Teams"),  # under way at 10:40
    Appointment(WEEKLY, on(8, 12), on(8, 13), "Conf room B", recurring=True),
    Appointment("Lunch", on(8, 13), on(8, 13, 30), busy=FREE),
    Appointment(ONE_TO_ONE, on(8, 13, 30), on(8, 14), "Tom's office", recurring=True),
    Appointment("", on(8, 15), on(8, 16), private=True),
    Appointment(OUTAGE, on(9, 9), on(9, 10), "Conf room B"),
    Appointment(WEEKLY, on(12, 12), on(12, 13), "Conf room B", recurring=True),
    Appointment("Pump trial wrap-up", on(14, 9), on(14, 10)),
]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    messages: list[tuple[str, str]] = []
    clock = {"now": NOW}
    c = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: messages.append((t, m)), now=lambda: clock["now"])
    c.reads = []  # type: ignore[attr-defined]
    c.clock, c.messages = clock, messages  # type: ignore[attr-defined]
    c.upcoming = UpcomingCalendar(read=lambda day: c.reads.append(day) or list(WEEK))
    meetings.set_link(conn, ONE_TO_ONE, TOM, NOW)
    meetings.set_link(conn, REVIEW, RIGGING, NOW)  # Rigging plan isn't a meeting
    meetings.set_link(conn, WEEKLY, BUSINESS, NOW)
    return c


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.show_capture()
    yield w
    w._draft_timer.stop()
    w.hide()
    w.deleteLater()


def alt(window, key=Qt.Key.Key_Down) -> None:
    QTest.keyClick(window.meet_name, key, Qt.KeyboardModifier.AltModifier)


def key(window, k, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.keyClick(window.meet_name, k, mods)


def shown(window) -> list[str]:
    """The list's rows: a day's head or a line as its words, a meeting as its time and subject."""
    pick = window.meet_pick
    return [o.label if isinstance(o, Words) else f"{pick.row_of(o).time} {o.label}" for o in pick.popup.rows()]


def current(window) -> str:
    return window.meet_pick.popup.current().label


# ---- the button (decision 1337) ----
def test_the_button_is_there_with_meeting_notes_and_not_for_a_one_off_or_with_the_switch_off(window, ctx):
    pick = window.meet_pick
    assert not pick.button.isVisibleTo(window)  # no meeting notes
    window.toggle_meeting()
    assert pick.button.isVisibleTo(window) and pick.button.toolTip() == "Pick the meeting from Outlook (Alt+Down)"
    assert pick.button.focusPolicy() == Qt.FocusPolicy.NoFocus  # the mouse's only (decision 1303)
    assert window.meet_name.placeholderText() == "Name the meeting, or pick it from Outlook (Alt+Down)"
    one_off = tasks.create_task(ctx.conn, ctx.settings, title="Pump trial kickoff", at=NOW, created_by="test", meeting=True)
    window.set_task(one_off)  # a one-off picked at the top: its name is its own
    assert window.meet_name.isReadOnly() and not pick.button.isVisibleTo(window)
    alt(window)
    assert not pick.popup.isVisible() and ctx.reads == []  # Alt+Down does nothing, and nothing is read
    window.set_task(None)
    assert pick.button.isVisibleTo(window)
    ctx.settings.today_meetings = False  # Settings' Today's meetings off (decision 494): nothing is read
    window.refresh()
    assert not pick.button.isVisibleTo(window)
    alt(window)
    assert not pick.popup.isVisible() and ctx.reads == []


# ---- the list (decision 1338) ----
def test_alt_down_opens_the_week_on_the_meeting_under_way(window, ctx):
    window.toggle_meeting()
    alt(window)
    pick = window.meet_pick
    assert pick.popup.isVisible() and ctx.reads == [NOW.date()]
    assert shown(window) == ["Today", "07:30–07:45 Morning safety huddle", "10:30–11:00 Rigging plan review",
                             "12:00–13:00 Business team meeting", "13:00–13:30 Lunch", "13:30–14:00 Tom / Me: weekly 1:1",
                             "Tomorrow", "09:00–10:00 Spring outage review", "Mon 12 Oct", "12:00–13:00 Business team meeting",
                             "Wed 14 Oct", "09:00–10:00 Pump trial wrap-up"]  # the private one left out
    assert current(window) == REVIEW
    links = {o.label: o.sub for o in pick.popup.rows() if not isinstance(o, Words)}
    assert links[ONE_TO_ONE] == "Tom Becker" and links[REVIEW] == "Rigging plan" and links["Lunch"] == ""
    assert links[WEEKLY] == "its meeting task"  # a meeting task with its words isn't named again
    assert pick.popup.width() >= meeting_pick.LIST_W and pick.popup.parentWidget() is window
    assert pick.popup.y() >= window.meet_name.mapTo(window, QPoint(0, window.meet_name.height())).y()  # under the box
    key(window, Qt.Key.Key_Down)
    assert current(window) == WEEKLY
    alt(window, Qt.Key.Key_Up)  # Alt+Up closes it
    assert not pick.popup.isVisible()
    pick.button.click()  # and the button opens it, and closes it
    assert pick.popup.isVisible() and current(window) == REVIEW and ctx.reads == [NOW.date()]  # read once in 5 minutes
    pick.button.click()
    assert not pick.popup.isVisible()


def test_ctrl_down_and_up_go_by_day(window):
    window.toggle_meeting()
    alt(window)
    ctrl = Qt.KeyboardModifier.ControlModifier
    key(window, Qt.Key.Key_Down, ctrl)
    assert current(window) == OUTAGE  # tomorrow's first
    key(window, Qt.Key.Key_Down, ctrl)
    key(window, Qt.Key.Key_Down, ctrl)
    assert current(window) == "Pump trial wrap-up"
    key(window, Qt.Key.Key_Down, ctrl)  # nothing after the last day
    assert current(window) == "Pump trial wrap-up"
    key(window, Qt.Key.Key_Up, ctrl)
    assert current(window) == WEEKLY and window.meet_pick.row_of(window.meet_pick.popup.current()).day.day == 12
    key(window, Qt.Key.Key_Up, ctrl)
    key(window, Qt.Key.Key_Up, ctrl)
    assert current(window) == "Morning safety huddle"  # today's first


def test_typing_narrows_the_list_by_words_and_day_words(window):
    window.toggle_meeting()
    alt(window)
    QTest.keyClicks(window.meet_name, "mon")
    assert shown(window) == ["Mon 12 Oct", "12:00–13:00 Business team meeting"]
    QTest.keyClicks(window.meet_name, " xyz")
    assert shown(window) == ["No meetings match"] and window.meet_pick.popup.current() is None
    for _ in range(4):
        key(window, Qt.Key.Key_Backspace)
    QTest.keyClicks(window.meet_name, "day business")  # "monday business"
    assert shown(window) == ["Mon 12 Oct", "12:00–13:00 Business team meeting"]


def test_esc_closes_the_list_and_keeps_what_was_typed(window):
    window.toggle_meeting()
    alt(window)
    QTest.keyClicks(window.meet_name, "Crane talk")
    key(window, Qt.Key.Key_Escape)
    assert not window.meet_pick.popup.isVisible() and window.isVisible() and window.meet_name.text() == "Crane talk"
    key(window, Qt.Key.Key_Escape)  # again, with the list shut: the window's own Esc
    assert not window.isVisible()


def test_tab_closes_the_list(window):
    window.toggle_meeting()
    alt(window)
    key(window, Qt.Key.Key_Tab)
    assert not window.meet_pick.popup.isVisible()


# ---- a pick (decision 1339) ----
def test_enter_picks_and_a_linked_ordinary_task_comes_with_its_agenda(window, ctx):
    window.toggle_meeting()
    alt(window)
    key(window, Qt.Key.Key_Return)
    assert not window.meet_pick.popup.isVisible()
    assert window.task == RIGGING and window.agenda_from == RIGGING  # the new meeting goes under it, its agenda shown
    assert window.meet_name.text() == "2026-10-08 Rigging plan review" and window._meet_name_typed
    window.set_task(INSTALLATION)  # counted as typed: a task picked afterwards doesn't overwrite it
    assert window.meet_name.text() == "2026-10-08 Rigging plan review"


def test_a_linked_regular_meeting_is_picked_and_named_by_the_day_picked(window, ctx):
    window.toggle_meeting()
    alt(window)
    QTest.keyClicks(window.meet_name, "mon")
    key(window, Qt.Key.Key_Enter)
    assert window.task == BUSINESS and window.agenda_from is None
    assert window.meet_name.text() == "2026-10-12 Business team meeting" and window._meet_name_typed
    assert window.agenda_panel.isVisibleTo(window) and len(window.agenda_panel.boxes) == 4  # its own agenda
    window.content.setPlainText("Shutdown dates confirmed.")
    window.save()
    assert ctx.messages[-1][1].startswith("Saved C000026. Made the meeting 2026-10-12 Business team meeting, under Business team meeting.")
    m = Model(ctx.conn)
    meeting = m.task(m.captures["C000026"].task)
    assert meeting.title == "2026-10-12 Business team meeting" and meeting.start == "2026-10-08"  # made today, as every meeting is


def test_a_one_to_one_brings_the_persons_agenda(window):
    window.toggle_meeting()
    alt(window)
    QTest.keyClicks(window.meet_name, "tom")
    assert shown(window) == ["Today", "13:30–14:00 Tom / Me: weekly 1:1"]
    key(window, Qt.Key.Key_Return)
    assert window.task is None and window.agenda_from == TOM  # top-level until a task is picked
    assert window.meet_name.text() == "2026-10-08 Tom / Me: weekly 1:1"
    assert window.agenda_panel.isVisibleTo(window) and window.agenda_panel.title.text() == "Agenda of Tom Becker"


def test_a_click_picks_an_unlinked_one_and_save_makes_it_with_that_name(window, ctx):
    window.toggle_meeting()
    alt(window)
    popup = window.meet_pick.popup
    row = next(n for n in range(popup.count()) if popup.item(n).data(Qt.ItemDataRole.UserRole).label == OUTAGE)
    popup.itemClicked.emit(popup.item(row))
    assert window.task is None and window.agenda_from is None and window.meet_name.text() == "2026-10-09 Spring outage review"
    links_before = meetings.links(ctx.conn)
    window.content.setPlainText("Scope frozen.")
    window.save()
    assert ctx.messages[-1][1].startswith("Saved C000026. Made the meeting 2026-10-09 Spring outage review.")
    m = Model(ctx.conn)
    meeting = m.task(m.captures["C000026"].task)
    assert meeting.meeting and meeting.start == "2026-10-08" and not m.parents_of(meeting.id)
    assert meetings.links(ctx.conn) == links_before  # nothing linked by a pick


def test_with_a_task_picked_the_pick_names_the_meeting_only(window, ctx):
    window.show_capture(task=INSTALLATION, meeting=True)
    assert window.meet_name.selectedText() == "2026-10-08 Discussion"
    alt(window)
    QTest.keyClicks(window.meet_name, "outage")  # over the discussion's name, selected: the words typed are the search
    assert shown(window) == ["Tomorrow", "09:00–10:00 Spring outage review"]
    key(window, Qt.Key.Key_Return)
    assert window.task == INSTALLATION and window.agenda_from is None  # the task picked stays; the link brings nothing
    assert window.meet_name.text() == "2026-10-09 Spring outage review"
    window.content.setPlainText("Walk-down booked.")
    window.save()
    assert ctx.messages[-1][1].startswith("Saved C000026. Made the meeting 2026-10-09 Spring outage review, under Installation.")


def test_a_regular_meeting_picked_at_the_top_names_by_the_day_picked(window):
    window.show_capture(task=BUSINESS, meeting=True)
    assert window.meet_name.text() == "2026-10-08 Business team meeting"
    alt(window)
    QTest.keyClicks(window.meet_name, "outage")  # any meeting: a regular one's notes are its time, on the day picked
    key(window, Qt.Key.Key_Return)
    assert window.task == BUSINESS and window.meet_name.text() == "2026-10-09 Business team meeting"


# ---- the read (decision 1340) ----
def test_outlook_closed_says_so_and_a_name_can_still_be_typed(window, ctx):
    def closed(day):
        raise outlook.CalendarProblem("closed", "Outlook isn't open.", "finding Outlook", "")

    ctx.upcoming = UpcomingCalendar(read=closed)
    window.toggle_meeting()
    alt(window)
    assert shown(window) == ["Outlook isn't open, so there are no meetings to pick: type the name"]
    key(window, Qt.Key.Key_Return)  # nothing to pick
    assert window.meet_name.text() == "" and window.task is None
    key(window, Qt.Key.Key_Escape)
    QTest.keyClicks(window.meet_name, "Pump vendor call")
    window.content.setPlainText("Seal lead time is 6 weeks.")
    window.save()
    assert ctx.messages[-1][1].startswith("Saved C000026. Made the meeting Pump vendor call.")


def test_a_failed_read_keeps_the_last_list_under_its_line(window, ctx):
    window.toggle_meeting()
    alt(window)
    alt(window, Qt.Key.Key_Up)

    def busy(day):
        raise outlook.CalendarProblem("busy", "busy", "reading", "0x8001010A")

    ctx.upcoming.read = busy
    ctx.clock["now"] = NOW + timedelta(minutes=5)
    alt(window)
    rows = shown(window)
    assert rows[0] == "Outlook is busy (a dialog may be open in it) now; this is the list read at 10:40" and rows[1] == "Today"
    assert current(window) == REVIEW and ctx.messages == []  # its own line, not the status line


def test_the_week_is_read_again_when_five_minutes_old_and_after_f5(window, ctx):
    window.toggle_meeting()
    for minutes in (0, 4, 5):
        ctx.clock["now"] = NOW + timedelta(minutes=minutes)
        alt(window)
        alt(window, Qt.Key.Key_Up)
    assert len(ctx.reads) == 2
    today_meetings.read_again(ctx)  # F5
    alt(window)
    assert len(ctx.reads) == 3
