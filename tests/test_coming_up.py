"""Release 5.232, Coming up in the Agendas view (the design workspace's ``docs/mods/calendar-agendas-plan.md``, decision 999),
without Qt: the week's events by day, a linked event with its target's open items, a recurring meeting's items under its next
occurrence only and its later ones saying where they are, an event not linked with none, and Copy as Markdown.
Every subject, place and name here is made up."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from docrepo import agenda, meetings
from docrepo.meetings import Appointment
from docrepo.model import Model
from docrepo.views import COMING, coming_markdown, coming_up, same_agenda_words

NOW = datetime(2026, 10, 8, 10, 40)  # a Thursday
TOM, BUSINESS = "P003", "T000010"


def on(d: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, d, h, m)


EVENTS = [
    Appointment("Morning safety huddle", on(8, 7, 30), on(8, 7, 45), "Control room", recurring=True),  # ended: left out
    Appointment("Business team meeting", on(8, 11), on(8, 12), "Conf room B", recurring=True),
    Appointment("Tom / Me: weekly 1:1", on(8, 13, 30), on(8, 14), recurring=True),
    Appointment("", on(8, 15), on(8, 15, 30), private=True),  # never listed
    Appointment("Spring outage review", on(9, 9), on(9, 10), "Conf room B"),
    Appointment("Business team meeting", on(12, 11), on(12, 12), "Conf room B", recurring=True),
    Appointment("Tom's shift handover", on(12, 15), on(12, 15, 30)),  # linked to Tom too
    Appointment("Spring outage walk-down", on(14, 14), on(14, 15)),
    Appointment("Outside the week", on(15, 9), on(15, 10)),  # the eighth day: not read
]


@pytest.fixture
def conn(sample_conn):
    return sample_conn


def groups_of(conn):
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    meetings.set_link(conn, "Tom / Me: weekly 1:1", TOM, NOW)
    meetings.set_link(conn, "Tom's shift handover", TOM, NOW)
    agenda.add_item(conn, subject=None, target=BUSINESS, note="Spare seals for P-204A", added="2026-10-08 09:00:00", added_by="test")
    agenda.add_item(conn, subject=None, target=TOM, note="Ask about V-110's valve", added="2026-10-08 09:00:00", added_by="test")
    m = Model(conn)
    rows = meetings.event_rows(EVENTS, m, meetings.links(conn), NOW)
    return m, coming_up(m, rows, NOW.date())


def test_coming_up_is_never_a_task_or_a_person():
    assert COMING == "coming" and not COMING.startswith(("T0", "P0"))


def test_the_week_by_day_with_each_linked_event_s_items_once(conn):
    m, groups = groups_of(conn)
    assert [head for head, _ in groups] == ["Today", "Tomorrow", "Mon 12 Oct", "Wed 14 Oct"]
    today = {e.row.appointment.title: e for e in groups[0][1]}
    assert list(today) == ["Business team meeting", "Tom / Me: weekly 1:1"]  # the huddle ended; the private one never shows
    business = today["Business team meeting"]
    assert business.row.target == BUSINESS and business.same_as == ""
    assert [a.note for a in business.items] == [a.note for a in m.open_items_for(BUSINESS)]
    assert "Spare seals for P-204A" in [a.note for a in business.items]
    tom = today["Tom / Me: weekly 1:1"]
    assert tom.row.target == TOM and "Ask about V-110's valve" in [a.note for a in tom.items]


def test_a_later_occurrence_says_where_its_agenda_is(conn):
    _m, groups = groups_of(conn)
    monday = {e.row.appointment.title: e for e in dict(groups)["Mon 12 Oct"]}
    business = monday["Business team meeting"]
    assert business.items == () and business.same_as == "Same agenda as today's"
    handover = monday["Tom's shift handover"]  # another event linked to the same person
    assert handover.items == () and handover.same_as == "Same agenda as today's"


def test_an_event_not_linked_has_no_items(conn):
    _m, groups = groups_of(conn)
    review = dict(groups)["Tomorrow"][0]
    assert review.row.appointment.title == "Spring outage review"
    assert review.row.target is None and review.items == () and review.same_as == "" and review.row.linked == "Not linked"


@pytest.mark.parametrize("first_day, later_day, words", [
    (8, 9, "Same agenda as today's"),
    (9, 12, "Same agenda as tomorrow's"),
    (12, 14, "Same agenda as Mon 12 Oct"),
])
def test_same_agenda_words(first_day, later_day, words):
    first = meetings.PickRow(date(2026, 10, first_day), time="11:00")
    later = meetings.PickRow(date(2026, 10, later_day), time="11:00")
    assert same_agenda_words(first, later, NOW.date()) == words


@pytest.mark.parametrize("time, words", [
    ("09:00", "Same agenda as the one at 09:00"),
    ("All day", "Same agenda as the all-day one"),
    ("until 11:00", "Same agenda as the one until 11:00"),  # one that began the day before
])
def test_same_agenda_on_the_same_day_names_the_first(time, words):
    first = meetings.PickRow(date(2026, 10, 9), time=time)
    later = meetings.PickRow(date(2026, 10, 9), time="15:00")
    assert same_agenda_words(first, later, NOW.date()) == words


def test_nothing_read_is_no_groups(conn):
    assert coming_up(Model(conn), [], NOW.date()) == []


def test_copy_as_markdown(conn):
    m, groups = groups_of(conn)
    text = coming_markdown(m, groups)
    lines = text.split("\n")
    assert lines[:2] == ["## Coming up", ""]
    assert "### Today" in lines and "### Mon 12 Oct" in lines
    at = lines.index("- 11:00 Business team meeting (its meeting task · "
                     f"{len(m.open_items_for(BUSINESS))} on its agenda)")
    assert "  - Spare seals for P-204A" in lines[at + 1:at + 1 + len(m.open_items_for(BUSINESS))]
    assert "- 09:00 Spring outage review (Not linked)" in lines
    assert "- 11:00 Business team meeting (Same agenda as today's)" in lines
    assert "Outside the week" not in text and "Morning safety huddle" not in text
