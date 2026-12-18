"""Release 5.232, offscreen with a made-up week (the design workspace's ``docs/mods/calendar-agendas-plan.md``, decisions 999
and 983): Coming up in the Agendas view, after Today in "Agenda for"; its events by day with a linked event's items and a
later one's "Same agenda as"; Ctrl+Down and Ctrl+Up by day; a click on a linked event showing its page; Add to agenda…;
Link… on an event not linked; Copy as Markdown; Outlook closed and the setting off; and Discussion or meeting writing the
agenda into empty notes, from Today's rows, Coming up and the Agendas view. Every subject, place and name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton  # noqa: E402

from docrepo import agenda, meetings, outlook  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.meetings import Appointment, UpcomingCalendar  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import coming_up  # noqa: E402
from docrepo.ui.tree_view import ACTIONS_ROLE, HTML_ROLE, KEY_ROLE, LINE_ROLE, MENU_ROLE  # noqa: E402
from docrepo.views import COMING  # noqa: E402

NOW = datetime(2026, 10, 8, 10, 40)  # a Thursday
TOM, RIGGING, BUSINESS, INSTALLATION = "P003", "T000012", "T000010", "T000008"
ONE_TO_ONE, WEEKLY, OUTAGE, HUDDLE = "Tom / Me: weekly 1:1", "Business team meeting", "Spring outage review", "Morning safety huddle"


def on(d: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, d, h, m)


WEEK = [
    Appointment(HUDDLE, on(8, 7, 30), on(8, 7, 45), "Control room", recurring=True),  # ended: left out
    Appointment(WEEKLY, on(8, 12), on(8, 13), "Conf room B", recurring=True),
    Appointment(ONE_TO_ONE, on(8, 13, 30), on(8, 14), "Tom's office", recurring=True),
    Appointment("", on(8, 15), on(8, 16), private=True),  # never listed
    Appointment(HUDDLE, on(9, 7, 30), on(9, 7, 45), "Control room", recurring=True),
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
    c = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: None, now=lambda: NOW)
    c.calendar = meetings.TodayCalendar(read=lambda day: [a for a in WEEK if a.start.date() == day])
    c.upcoming = UpcomingCalendar(read=lambda day: list(WEEK))
    meetings.set_link(conn, ONE_TO_ONE, TOM, NOW)
    meetings.set_link(conn, WEEKLY, BUSINESS, NOW)
    return c


@pytest.fixture
def browse(ctx):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse("today")
    w.activateWindow()
    QApplication.processEvents()
    yield w
    w.meetings_timer.stop()
    capture._draft_timer.stop()
    capture.hide()
    capture.deleteLater()
    w.deleteLater()


def add(conn, target: str, note: str) -> int:
    return agenda.add_item(conn, subject=None, target=target, note=note, added="2026-10-08 09:00:00", added_by="test")


def picker(browse) -> QComboBox:
    return next(c for c in browse.filters.findChildren(QComboBox) if c.accessibleName() == "Agenda for")


def rows(browse) -> list[str]:
    """Each row shown: a day's head as its words, an event as its subject and quiet words, an item as "- its words"."""
    out = []
    for item in browse.tree.items():
        line = item.data(0, LINE_ROLE)
        if line is None:
            out.append(" ".join((item.data(0, HTML_ROLE) or "").replace("<b>", "").replace("</b>", "").split()))
        elif item.parent() is not None and item.parent().data(0, LINE_ROLE) is not None:
            out.append(f"- {line.title}")
        else:
            out.append(f"{line.title} | {line.context}")
    return out


def event_row(browse, subject: str, day: int = 8):
    heads = browse.coming_heads
    for h in heads:
        for i in range(h.childCount()):
            item = h.child(i)
            if item.data(0, LINE_ROLE).title == subject and coming_day(browse, item) == day:
                return item
    raise AssertionError(subject)


def coming_day(browse, item) -> int:
    head_words = item.parent().data(0, HTML_ROLE)
    return {"Today": 8, "Tomorrow": 9, "Mon 12 Oct": 12, "Wed 14 Oct": 14}[head_words.replace("<b>", "").replace("</b>", "")]


def command(item, name: str):
    found = dict((a[0], a[1]) for a in item.data(0, ACTIONS_ROLE).actions)
    menu = item.data(0, MENU_ROLE)
    if menu is not None:
        found.update((a[0], a[1]) for a in menu.actions)
    return found[name]


def commands(item) -> list[str]:
    menu = item.data(0, MENU_ROLE)
    return [a[0] for a in item.data(0, ACTIONS_ROLE).actions] + ([a[0] for a in menu.actions] if menu is not None else [])


# ---- the list (decision 999) ----
def test_coming_up_is_after_today_and_lists_the_week_by_day(browse):
    add(browse.conn, BUSINESS, "Spare seals for P-204A")
    browse.show_agenda(COMING)
    assert browse.view == "agenda" and browse.target == COMING
    pick = picker(browse)
    assert [pick.itemText(i) for i in range(2)] == ["Today", "Coming up"] and pick.currentData() == COMING
    m = Model(browse.conn)
    n = len(m.open_items_for(BUSINESS))
    shown = rows(browse)
    assert shown[0] == "Today"
    at = shown.index(f"{WEEKLY} | its meeting task · {n} on its agenda")
    assert "- Spare seals for P-204A" in shown[at + 1:at + 1 + n]
    assert shown.index("Tomorrow") < shown.index(f"{OUTAGE} | Not linked")
    assert f"{WEEKLY} | Same agenda as today's" in shown  # Monday's: its items are under today's
    assert sum(r.startswith(HUDDLE) for r in shown) == 1  # today's has ended: Friday's alone is still to come
    assert shown.index("Tomorrow") < shown.index(f"{HUDDLE} | Not linked")


def test_a_click_on_a_linked_event_shows_its_page(browse):
    browse.show_agenda(COMING)
    item = event_row(browse, ONE_TO_ONE)
    assert item.data(0, KEY_ROLE) == ("person", TOM)
    browse.tree.setCurrentItem(item)
    browse._row_picked(item.data(0, KEY_ROLE))
    assert browse.sel == ("person", TOM) and browse.view == "agenda" and browse.target == COMING
    assert event_row(browse, OUTAGE, 9).data(0, KEY_ROLE) is None  # one not linked has no page


def test_each_event_says_what_it_is(browse):
    """There's no State column (decision L7): an event's icon and its tooltip say what it is."""
    browse.show_agenda(COMING)

    def kind(item) -> tuple[str, str]:
        line = item.data(0, LINE_ROLE)
        return line.icon, line.icon_tip

    assert kind(event_row(browse, ONE_TO_ONE)) == ("person", "A one-to-one: linked to Tom Becker's agenda")
    assert kind(event_row(browse, WEEKLY)) == ("agenda", "Linked to Business team meeting")
    assert kind(event_row(browse, OUTAGE, 9)) == ("calendar", "Not linked yet")


def test_ctrl_down_and_ctrl_up_go_by_day(browse):
    browse.show_agenda(COMING)
    tree = browse.tree
    tree.setFocus()
    tree.setCurrentItem(event_row(browse, WEEKLY))
    QTest.keyClick(tree, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert coming_day(browse, tree.currentItem()) == 9 and tree.currentItem().data(0, LINE_ROLE).title == HUDDLE
    QTest.keyClick(tree, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert coming_day(browse, tree.currentItem()) == 12
    QTest.keyClick(tree, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(tree, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
    assert coming_day(browse, tree.currentItem()) == 8 and tree.currentItem().data(0, LINE_ROLE).title == WEEKLY


def test_each_event_s_commands(browse):
    browse.show_agenda(COMING)
    assert commands(event_row(browse, WEEKLY)) == ["Add to agenda…", "Discussion or meeting"]  # linked, today
    assert commands(event_row(browse, OUTAGE, 9)) == ["Add to agenda…", "Link…", "Make a meeting task"]  # not linked, later
    assert commands(event_row(browse, WEEKLY, 12)) == ["Add to agenda…"]  # linked, later


def test_add_to_agenda_opens_the_capture_with_the_event(browse):
    browse.show_agenda(COMING)
    command(event_row(browse, WEEKLY), "Add to agenda…")()
    cap = browse.capture
    assert cap.isVisible() and [c.value for c in cap.agenda.chips()] == [BUSINESS] and cap.agenda_scope.ask is None
    command(event_row(browse, OUTAGE, 9), "Add to agenda…")()  # a one-off not linked: its meeting made at Save
    chip = cap.agenda.chips()[0]
    assert chip.new and chip.label == "2026-10-09 Spring outage review"
    cap.content.setPlainText("Bring the outage scope list.")
    cap.save()
    m = Model(browse.conn)
    made = next(t for t in m.tasks.values() if t.title == "2026-10-09 Spring outage review")
    assert made.meeting and [a.note for a in m.open_items_for(made.id)] == ["Bring the outage scope list."]


def test_add_to_agenda_on_a_recurring_event_not_linked_asks(browse):
    browse.show_agenda(COMING)
    command(event_row(browse, HUDDLE, 9), "Add to agenda…")()
    ask = browse.capture.agenda_scope.ask
    assert ask is not None and ask.isVisible() and ask.recurrence.currentText() == "Daily"


def test_link_on_an_event_not_linked(browse):
    browse.show_agenda(COMING)
    command(event_row(browse, OUTAGE, 9), "Link…")()
    browse.meeting_picker.picked.emit(INSTALLATION)
    assert meetings.live_target(Model(browse.conn), meetings.links(browse.conn)[meetings.subject_key(OUTAGE)]) == INSTALLATION
    browse.show_agenda(COMING)
    assert event_row(browse, OUTAGE, 9).data(0, KEY_ROLE) == ("task", INSTALLATION)


def test_copy_as_markdown(browse):
    browse.show_agenda(COMING)
    next(b for b in browse.filters.findChildren(QPushButton) if b.text() == "Copy as Markdown").click()
    text = QGuiApplication.clipboard().text()
    assert text.startswith("## Coming up\n\n### Today\n") and f"- 09:00 {OUTAGE} (Not linked)" in text


def test_outlook_closed_says_so(browse, ctx):
    def closed(_day):
        raise outlook.CalendarProblem("closed", "Outlook isn't open.", "finding Outlook", "the test")

    ctx.upcoming = UpcomingCalendar(read=closed)
    browse.show_agenda(COMING)
    assert coming_up.quiet_words(ctx.upcoming, 0) == "Outlook isn't open, so there are no events to show. They show once it's open."
    assert browse.coming_heads == []


def test_with_the_setting_off_there_is_no_coming_up(browse, ctx):
    ctx.settings.today_meetings = False
    browse.show_agenda(BUSINESS)
    pick = picker(browse)
    assert "Coming up" not in [pick.itemText(i) for i in range(pick.count())]
    browse.show_agenda(COMING)  # a stale pick: the first agenda instead
    assert browse.target != COMING


# ---- the notes start from the agenda (decision 983) ----
def today_notes(browse, subject: str) -> None:
    browse.set_view("today")
    row = next(i for i in browse.tree.items() if (line := i.data(0, LINE_ROLE)) is not None and line.title == subject)
    dict((a[0], a[1]) for a in row.data(0, ACTIONS_ROLE).actions)["Discussion or meeting"]()


def test_a_one_to_one_s_notes_start_from_the_person_s_agenda(browse):
    add(browse.conn, TOM, "Ask about the spare seals for P-204A.")
    today_notes(browse, ONE_TO_ONE)
    cap = browse.capture
    assert cap.meeting_on and cap.content.toPlainText().startswith("Agenda: Ask about the spare seals for P-204A.")


def test_notes_already_written_are_left_alone(browse):
    add(browse.conn, TOM, "Ask about the spare seals for P-204A.")
    cap = browse.capture
    cap.show_capture(meeting=True, meeting_name="2026-10-08 Tom / Me: weekly 1:1", content="Started before the meeting.", agenda_from=TOM,
                     start_agenda=True)
    assert cap.content.toPlainText() == "Started before the meeting."


def test_no_items_no_start(browse):
    cap = browse.capture
    cap.show_capture(meeting=True, meeting_name="2026-10-08 Vendor call", start_agenda=True)
    assert cap.content.toPlainText() == ""


def test_coming_up_s_discussion_or_meeting_and_the_agendas_view_s_button(browse, monkeypatch):
    opened = []
    monkeypatch.setattr(browse, "open_capture", lambda **options: opened.append(options))
    browse.show_agenda(COMING)
    command(event_row(browse, ONE_TO_ONE), "Discussion or meeting")()
    browse.show_agenda(BUSINESS)
    next(b for b in browse.filters.findChildren(QPushButton) if b.text() == "Discussion or meeting").click()
    assert opened == [{"meeting": True, "meeting_name": "2026-10-08 Tom / Me: weekly 1:1", "agenda_from": TOM, "start_agenda": True},
                      {"task": BUSINESS, "meeting": True, "start_agenda": True}]
