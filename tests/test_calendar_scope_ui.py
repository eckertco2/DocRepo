"""Release 5.231, Outlook's events in the capture window's agenda box (the design workspace's
``docs/mods/calendar-agendas-plan.md``, decisions 980 to 1001), offscreen, with a made-up week standing in for Outlook
(``ctx.upcoming``): the calendar button and "cal " switching the box to the events, the Outlook tag and the ways off, the
usual list with no events, the list by day and Ctrl+Down, the picks (a linked event's target, a one-off made at Save, a
recurring one's two ways), Settings' switch off, and ``**agenda, cal`` in the content text.
Every subject, place and name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date, datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QDate, Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import meetings  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.meetings import FREE, Appointment, DayCalendars, UpcomingCalendar  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import calendar_scope  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_list import Words  # noqa: E402
from docrepo.ui.widgets import EDIT_LEAST, Chip  # noqa: E402

NOW = datetime(2026, 10, 8, 10, 40)  # a Thursday
TOM, RIGGING, BUSINESS, INSTALLATION = "P003", "T000012", "T000010", "T000008"
ONE_TO_ONE, WEEKLY, OUTAGE, HUDDLE = "Tom / Me: weekly 1:1", "Business team meeting", "Spring outage review", "Morning safety huddle"


#: Another day's, for Another date… (release 5.328): a weekly one a fortnight on, and one not linked.
FAR = [
    Appointment(WEEKLY, datetime(2027, 1, 14, 12), datetime(2027, 1, 14, 13), "Conf room B", recurring=True),
    Appointment("Seal vendor visit", datetime(2027, 1, 14, 9), datetime(2027, 1, 14, 10), "Gate 2"),
    Appointment(HUDDLE, datetime(2027, 1, 14, 7, 30), datetime(2027, 1, 14, 7, 45), "Control room", recurring=True),
    Appointment("Turnaround forum", datetime(2027, 1, 14, 15), datetime(2027, 1, 14, 16), recurring=True),
]


def on(d: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, d, h, m)


WEEK = [
    Appointment(HUDDLE, on(8, 7, 30), on(8, 7, 45), "Control room", recurring=True),  # ended
    Appointment("Rigging plan review", on(8, 10, 30), on(8, 11), "Teams"),  # under way at 10:40
    Appointment(WEEKLY, on(8, 12), on(8, 13), "Conf room B", recurring=True),
    Appointment("Lunch", on(8, 13), on(8, 13, 30), busy=FREE),
    Appointment(ONE_TO_ONE, on(8, 13, 30), on(8, 14), "Tom's office", recurring=True),
    Appointment("", on(8, 15), on(8, 16), private=True),
    Appointment(HUDDLE, on(9, 7, 30), on(9, 7, 45), "Control room", recurring=True),
    Appointment(OUTAGE, on(9, 9), on(9, 10), "Conf room B"),
    Appointment(HUDDLE, on(12, 7, 30), on(12, 7, 45), "Control room", recurring=True),
    Appointment(WEEKLY, on(12, 12), on(12, 13), "Conf room B", recurring=True),
    Appointment("Pump trial wrap-up", on(14, 9), on(14, 10)),
]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    c = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)
    c.reads = []  # type: ignore[attr-defined]
    c.upcoming = UpcomingCalendar(read=lambda day: c.reads.append(day) or list(WEEK))
    c.day_reads = []  # type: ignore[attr-defined]
    c.days = DayCalendars(read=lambda day: c.day_reads.append(day) or [a for a in FAR if a.start.date() == day])
    meetings.set_link(conn, ONE_TO_ONE, TOM, NOW)
    meetings.set_link(conn, WEEKLY, BUSINESS, NOW)
    return c


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.show_capture()
    w.activateWindow()  # so the box can have the keyboard, offscreen
    QApplication.processEvents()
    yield w
    w._draft_timer.stop()
    w.hide()
    w.deleteLater()


def box(window):
    return window.agenda.edit


def type_in(window, text: str) -> None:
    box(window).setFocus()
    QTest.keyClicks(box(window), text)


def key(window, k, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.keyClick(box(window), k, mods)


def shown(window) -> list[str]:
    s = window.agenda_scope.list
    out = [o.label if isinstance(o, Words) or s.row_of(o) is None else f"{s.row_of(o).time} {o.label}" for o in s.popup.rows()]
    if not window.agenda_scope.off:
        assert out.pop() == "Another date…" and s.popup.foot.isVisibleTo(window)  # always its foot (release 5.328)
    return out


def current(window) -> str:
    return window.agenda_scope.list.popup.current().label


def chips(window) -> list[tuple[str, str, bool]]:
    return [(c.value, c.label, c.new) for c in window.agenda.chips()]


# ---- the scope (decision 997) ----
def test_the_calendar_button_switches_the_box_to_outlooks_events_and_back(window, ctx):
    picker, scope = window.agenda, window.agenda_scope
    button = picker.scope_button()
    assert button.isVisibleTo(window) and button.toolTip() == "Search Outlook events (or type cal and a space)"
    assert button.focusPolicy() == Qt.FocusPolicy.NoFocus and not button.isChecked()
    assert button.geometry().right() < picker.box.width() and button.y() < 10  # inside the box, at its right end, on its first line
    assert ctx.reads == []  # nothing read before it's asked for
    button.click()
    assert picker.scope is scope.scope and button.isChecked() and box(window).hasFocus()
    assert picker._tag is not None and picker._tag.text() == "Outlook ×" and picker._tag.isVisibleTo(window)
    assert box(window).placeholderText() == "Search events"
    assert picker.width() == calendar_scope.SCOPED_WIDTH  # widened, so the tag and the placeholder show whole
    assert scope.list.isVisible() and ctx.reads == [NOW.date()]
    assert shown(window) == ["Today", "10:30 Rigging plan review", "12:00 Business team meeting", "13:00 Lunch",
                             "13:30 Tom / Me: weekly 1:1", "Tomorrow", "07:30 Morning safety huddle", "09:00 Spring outage review",
                             "Mon 12 Oct", "07:30 Morning safety huddle", "12:00 Business team meeting", "Wed 14 Oct",
                             "09:00 Pump trial wrap-up"]  # today's ended huddle and the private one left out
    assert current(window) == "Rigging plan review"  # the first event
    assert scope.list.popup.width() >= 360 > picker.width()  # wider than the box
    button.click()
    assert picker.scope is None and not button.isChecked() and picker._tag is None and not scope.list.isVisible()
    assert box(window).placeholderText() == "Agenda"


def test_cal_and_a_space_switch_it_on_and_backspace_the_tag_and_esc_switch_it_off(window):
    picker = window.agenda
    type_in(window, "cal ")
    assert picker.scope is not None and box(window).text() == "" and window.agenda_scope.list.isVisible()
    key(window, Qt.Key.Key_Backspace)  # the empty box: the scope goes
    assert picker.scope is None
    type_in(window, "Calendar spr")
    assert picker.scope is not None and box(window).text() == "spr"
    assert shown(window) == ["Tomorrow", "09:00 Spring outage review"]
    picker._tag.click()  # the tag's ×: the usual search, the words kept
    assert picker.scope is None and box(window).text() == "spr"
    box(window).clear()
    type_in(window, "cal ")
    key(window, Qt.Key.Key_Escape)  # the first Esc hides the list
    assert picker.scope is not None and not window.agenda_scope.list.isVisible() and window.isVisible()
    key(window, Qt.Key.Key_Escape)  # the second switches the scope off
    assert picker.scope is None and window.isVisible()


def test_the_usual_list_has_no_events(window):
    type_in(window, "spring outage")
    options = [window.agenda.list.item(n).text() for n in range(window.agenda.list.count())]
    assert not any("Spring outage review" in o for o in options) and not window.agenda_scope.list.isVisible()
    type_in(window, " ")  # "cal" only at the start
    assert window.agenda.scope is None


def test_typing_narrows_and_ctrl_down_jumps_a_day(window):
    type_in(window, "cal ")
    key(window, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert current(window) == HUDDLE and window.agenda_scope.list.row_of(window.agenda_scope.list.popup.current()).day.day == 9
    key(window, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert window.agenda_scope.list.row_of(window.agenda_scope.list.popup.current()).day.day == 12
    key(window, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
    assert window.agenda_scope.list.row_of(window.agenda_scope.list.popup.current()).day.day == 9
    QTest.keyClicks(box(window), "huddle")  # a series once, at its next occurrence
    assert shown(window) == ["Tomorrow", "07:30 Morning safety huddle"]
    box(window).setText("")
    QTest.keyClicks(box(window), "next week")
    assert shown(window) == ["Mon 12 Oct", "07:30 Morning safety huddle", "12:00 Business team meeting", "Wed 14 Oct",
                             "09:00 Pump trial wrap-up"]
    QTest.keyClicks(box(window), " outage")  # next week ends past the days read
    assert shown(window) == [calendar_scope.PAST]


# ---- picks (decision 1001) ----
def test_a_linked_events_pick_is_its_target(window, ctx):
    type_in(window, "cal business")
    key(window, Qt.Key.Key_Return)
    assert chips(window) == [(BUSINESS, "Business team meeting", False)]
    assert window.agenda.scope is None and box(window).text() == "" and box(window).hasFocus()
    type_in(window, "cal tom")
    key(window, Qt.Key.Key_Return)
    assert chips(window)[-1] == (TOM, "Tom Becker", False)
    assert window._targets() == [BUSINESS, TOM]


def test_a_one_off_not_linked_is_made_at_save(window, ctx):
    type_in(window, "cal outage")
    key(window, Qt.Key.Key_Return)
    value = "event:2026-10-09::Spring outage review"
    assert chips(window) == [(value, "2026-10-09 Spring outage review", True)]
    chip = window.agenda._flow.itemAt(0).widget()  # the chip, before the typing
    # a long name is cut to the room beside the calendar button, its "new" and its × kept; the tip has it whole
    assert chip.text().startswith("202") and chip.text().endswith("  new  ×")  # how much shows is the platform's font's
    assert "2026-10-09 Spring outage review" in chip.toolTip() and "Created when you save" in chip.toolTip()
    assert "2026-10-09 Spring outage review" in window.does.text()  # what Save will do names it
    window.content.setPlainText("Bring the walk-down notes for P-204A.")
    window.save()
    m = Model(ctx.conn)
    made = next(t for t in m.tasks.values() if t.title == "2026-10-09 Spring outage review")
    assert made.meeting and made.start == "2026-10-09" and meetings.links(ctx.conn)["spring outage review"].task == made.id
    assert [i.note for i in m.open_items_for(made.id)] == ["Bring the walk-down notes for P-204A."]


def test_a_recurring_event_not_linked_asks_and_a_new_regular_meeting_is_made_at_save(window, ctx):
    type_in(window, "cal huddle")
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    assert ask is not None and ask.isVisible() and ask.label.text() == "Morning safety huddle repeats. Put it on:"
    assert ask.recurrence.currentText() == "Daily"  # the 8th, then the 9th
    assert chips(window) == []
    ask.new_button.click()
    assert not ask.isVisible()
    assert chips(window) == [("event:2026-10-09:Daily:Morning safety huddle", "Morning safety huddle", True)]
    window.content.setPlainText("Scaffold tags.")
    window.save()
    made = next(t for t in Model(ctx.conn).tasks.values() if t.title == HUDDLE)
    assert (made.meeting, made.recurrence, made.start) == (True, "Daily", "2026-10-09")


def test_a_recurring_events_link_is_written_at_once_and_esc_cancels(window, ctx):
    type_in(window, "cal huddle")
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    QTest.keyClick(ask.link_button, Qt.Key.Key_Escape)  # cancels the pick; the window stays
    assert not ask.isVisible() and window.isVisible() and chips(window) == [] and box(window).hasFocus()
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    ask.link_button.click()
    assert ask.picker is not None and ask.picker.isVisible()
    ask.picker.picked.emit(INSTALLATION)
    ask.picker.hide()
    assert meetings.links(ctx.conn)["morning safety huddle"].task == INSTALLATION  # written at once, as on Today
    assert chips(window) == [(INSTALLATION, Model(ctx.conn).tasks[INSTALLATION].title, False)]


def test_a_command_or_a_draft_keeps_an_events_chip(window, ctx):
    value = "event:2026-10-09::Spring outage review"
    window.show_capture(mode="note", agenda=[value, TOM])
    assert chips(window) == [(value, "2026-10-09 Spring outage review", True), (TOM, "Tom Becker", False)]


# ---- Settings off, and Outlook closed ----
def test_with_todays_meetings_off_nothing_is_read(window, ctx):
    ctx.settings.today_meetings = False
    type_in(window, "cal ")
    assert shown(window) == [calendar_scope.OFF] and ctx.reads == []


def test_outlook_closed_says_so_in_the_lists_own_line(window, ctx):
    def closed(day):
        from docrepo import outlook

        raise outlook.CalendarProblem("closed", "Outlook isn't open.", "finding Outlook", "")

    ctx.upcoming = UpcomingCalendar(read=closed)
    type_in(window, "cal ")
    assert shown(window) == ["Outlook isn't open, so there are no events to pick"]


# ---- **agenda, cal … (decision 981) ----
def test_the_agenda_operator_takes_the_same_scope(window, ctx):
    window.content.setFocus()
    QTest.keyClicks(window.content, "Seals for P-204A **agenda, cal busi")
    popup = window.ref_popup
    assert popup.isVisible()
    rows = popup.rows()
    assert [o.label for o in rows] == ["Today", "Business team meeting"]
    QTest.keyClick(window.content, Qt.Key.Key_Return)
    assert window.content.toPlainText() == "Seals for P-204A **agenda, #Business team meeting "
    window.content.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClicks(window.content, "and cal spring")
    assert [o.label for o in window.ref_popup.rows()][-1].endswith(calendar_scope.NOT_LINKED_TEXT)  # grey, not picked here


@pytest.mark.parametrize("off", [True, False])
def test_the_agenda_operators_list_with_nothing_to_pick_lets_enter_through(window, ctx, off):
    """Today's meetings off, or every match not linked: the list only says why, and Enter still makes a new line."""
    ctx.settings.today_meetings = not off
    window.content.setFocus()
    QTest.keyClicks(window.content, "- book the crane **agenda, cal " + ("fri" if off else "spring"))
    assert window.ref_popup.isVisible() and window.ref_popup.current() is None
    QTest.keyClick(window.content, Qt.Key.Key_Return)
    assert not window.ref_popup.isVisible()
    assert "\n" in window.content.toPlainText()


# ---- put away when the capture is done with (the review of 2026-12-17) ----
def test_the_recurring_question_never_comes_back_over_the_next_capture(window, ctx):
    type_in(window, "cal huddle")
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    assert ask is not None and ask.isVisible()
    window.content.setFocus()
    window.content.setPlainText("Scaffold tags for V-110.")
    window.save()  # Ctrl+Enter
    assert window.agenda_scope.ask is None and not ask.isVisible()
    window.show_capture()
    QApplication.processEvents()
    assert not [w for w in window.findChildren(calendar_scope.EventAsk) if w.isVisible()]
    assert window.agenda.scope is None and chips(window) == []


def test_a_linked_pick_while_the_question_is_up_puts_it_away(window):
    type_in(window, "cal huddle")
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    assert ask.isVisible()
    box(window).setFocus()
    box(window).clear()
    QTest.keyClicks(box(window), "business")
    key(window, Qt.Key.Key_Return)
    assert chips(window) == [(BUSINESS, "Business team meeting", False)]
    assert window.agenda_scope.ask is None and not ask.isVisible()


def test_the_question_goes_when_the_scope_is_switched_off(window):
    type_in(window, "cal huddle")
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    window.agenda.scope_button().click()  # the button: off
    assert window.agenda.scope is None and window.agenda_scope.ask is None and not ask.isVisible()


def test_the_scope_is_off_after_save_clear_and_meeting_notes(window):
    p = window.agenda
    p.scope_button().click()
    assert p.scope is not None
    window.content.setPlainText("Ask about the crane permit.")
    window.save()
    window.show_capture()
    assert p.scope is None and p._tag is None and not p.scope_button().isChecked()
    p.scope_button().click()
    window.clear()
    assert p.scope is None and p._tag is None
    p.scope_button().click()
    window.toggle_meeting()
    assert p.scope is None and p._tag is None


def test_the_typing_shares_the_chips_line_when_theres_room(window):
    """With the calendar button in the box, the typing takes the room left beside the last chip, a line of its own only
    when that's too little, so the box doesn't grow a line with each pick."""
    p = window.agenda
    m = p._flow.contentsMargins()
    p.fit_widths(200, 420)  # wide enough beside a chip in any font (offscreen's are wide)
    p.set_chips([Chip(TOM, "Tom")])
    QApplication.processEvents()
    line = p._width_to_be() - m.left() - m.right() - 2
    chip = p._flow.itemAt(0).widget()
    assert p.edit.width() == line - chip.width() - p._flow.spacing() >= p.hint_room() >= EDIT_LEAST  # its hint shows whole
    assert abs(p.edit.geometry().center().y() - chip.geometry().center().y()) <= 2  # on the chip's line
    p.set_chips([Chip(BUSINESS, "Business team meeting with the vendor and the night shift leads")])
    QApplication.processEvents()
    assert p.edit.width() == line and p.edit.geometry().top() > p._flow.itemAt(0).widget().geometry().top()  # a line of its own


# ---- another date (release 5.328, decision 1615) ----
def far(window) -> None:
    """The agenda box on Outlook's events of Thu 14 Jan 2027, by its foot and the calendar."""
    type_in(window, "cal ")
    QTest.mouseClick(window.agenda_scope.list.popup.foot, Qt.MouseButton.LeftButton)
    cal = window.agenda_scope.list.calendar
    assert cal.isVisible() and cal.calendar.minimumDate() == QDate(2026, 10, 8)  # from today on only
    cal.calendar.clicked.emit(QDate(2027, 1, 14))


def test_another_dates_events_are_read_alone_and_listed(window, ctx):
    far(window)
    assert ctx.day_reads == [date(2027, 1, 14)] and ctx.reads == [NOW.date()] and window.agenda.scope is not None
    assert shown(window) == ["Thu 14 Jan 2027", "07:30 Morning safety huddle", "09:00 Seal vendor visit", "12:00 Business team meeting",
                             "15:00 Turnaround forum", "Back to this week"]
    popup = window.agenda_scope.list.popup
    popup.setCurrentRow(popup.count() - 2)
    key(window, Qt.Key.Key_Return)
    assert shown(window)[0] == "Today" and len(ctx.reads) == 1


def test_a_typed_date_offers_its_events_and_a_past_one_only_next_years(window, ctx):
    type_in(window, "cal thu 14 jan")
    assert shown(window) == ["Events on Thu 14 Jan 2027"] and ctx.day_reads == []
    key(window, Qt.Key.Key_Return)
    assert ctx.day_reads == [date(2027, 1, 14)] and box(window).text() == "" and shown(window)[0] == "Thu 14 Jan 2027"
    type_in(window, "2 oct")
    assert shown(window) == ["Events on Sat 2 Oct 2027", "Back to this week"]
    box(window).clear()
    type_in(window, "2026-10-02")  # past: nothing to offer
    assert shown(window) == [calendar_scope.NO_MATCH, "Back to this week"]


def test_a_far_days_picks_link_name_and_ask_by_its_own_day(window, ctx):
    far(window)
    QTest.keyClicks(box(window), "business")
    key(window, Qt.Key.Key_Return)
    assert chips(window) == [(BUSINESS, "Business team meeting", False)] and window.agenda.scope is None
    far(window)
    QTest.keyClicks(box(window), "seal")
    key(window, Qt.Key.Key_Return)
    assert chips(window)[-1] == ("event:2027-01-14::Seal vendor visit", "2027-01-14 Seal vendor visit", True)
    far(window)
    key(window, Qt.Key.Key_Return)  # the huddle: it repeats, daily by the week read
    ask = window.agenda_scope.ask
    assert ask.recurrence.currentText() == "Daily"
    ask.new_button.click()
    assert chips(window)[-1] == ("event:2027-01-14:Daily:Morning safety huddle", HUDDLE, True)
    far(window)
    QTest.keyClicks(box(window), "forum")
    key(window, Qt.Key.Key_Return)
    ask = window.agenda_scope.ask
    assert ask.recurrence.currentText() == "Weekly"  # none in the week to tell by
    ask.new_button.click()
    window.content.setPlainText("Bring the V-110 seal list.")
    window.save()
    m = Model(ctx.conn)
    made = {t.title: t for t in m.tasks.values()}
    assert (made["2027-01-14 Seal vendor visit"].start, made["Turnaround forum"].start, made[HUDDLE].start) == ("2027-01-14",) * 3


def test_the_scope_switched_off_comes_back_on_this_week_and_esc_in_the_calendar_keeps_the_list(window, ctx):
    far(window)
    window.agenda.set_scope(None)
    type_in(window, "cal ")
    assert shown(window)[0] == "Today"
    QTest.mouseClick(window.agenda_scope.list.popup.foot, Qt.MouseButton.LeftButton)
    QTest.keyClick(window.agenda_scope.list.calendar.calendar, Qt.Key.Key_Escape)
    assert window.agenda_scope.isVisible() and window.agenda.scope is not None and shown(window)[0] == "Today"

@pytest.mark.parametrize("then", ["text", "week"])
def test_an_open_question_keeps_the_events_it_was_asked_from(window, ctx, then):
    far(window)
    key(window, Qt.Key.Key_Return)  # the huddle of 14 January, which repeats
    s, ask = window.agenda_scope, window.agenda_scope.ask
    if then == "text":  # **agenda, cal in the content text lists this week's
        window.content.setFocus()
        QTest.keyClicks(window.content, "- @Tom Becker x **agenda, cal hud")
        QApplication.processEvents()
        assert s.day == date(2027, 1, 14)  # the box's list as it was
    else:
        s.day = None
        s.read()
    assert s.ask is ask
    ask.new_button.click()
    assert chips(window)[-1][0].startswith("event:2027-01-14")


def test_the_text_lists_this_week_whatever_day_the_box_is_on(window, ctx):
    week = [r.label for r in window.agenda_scope.text_rows("")]
    far(window)
    assert [r.label for r in window.agenda_scope.text_rows("")] == week
    assert shown(window)[0] == "Thu 14 Jan 2027"
