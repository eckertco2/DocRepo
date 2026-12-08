"""Meetings already held, left out of the lists an agenda item is put on from (release 5.238, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decisions 1048 to 1051): one rule, ``Model.meeting_held``, and the lists that ask it
without Qt: the ``**agenda,`` list, the Add to menu and ``views.meetings_for_menu``. ``test_held_meetings_ui.py`` has the
capture window's agenda box and Activity's Add to box. Made-up meetings over the sample data, whose day is Thu 8 Oct 2026."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from docrepo import items, tasks
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.save import item_names
from docrepo.task_commands import add_to_entries
from docrepo.views import meetings_for_menu

DAY = date(2026, 10, 8)  # a Thursday
AT = datetime(2026, 10, 8, 10, 0)
SETTINGS = Settings(me="P001")
SERIES = "T000010"  # the sample's Business team meeting, weekly on Tuesdays from Tue 6 Oct 2026

#: The made-up meetings: (title, fields, what ``meeting_held`` says on Thu 8 Oct).
MEETINGS = [
    ("2026-10-06 Business team meeting", {"parents": [SERIES], "state": "In progress", "start": "2026-10-06"}, "Held Tue 6 Oct"),
    ("2026-10-08 Business team meeting", {"parents": [SERIES], "start": "2026-10-08"}, "Held today"),
    ("2026-10-15 Business team meeting", {"parents": [SERIES], "start": "2026-10-15"}, "Part of Business team meeting"),
    ("Pump 3 seal review", {"state": "In progress", "start": "2026-10-07"}, "Held Wed 7 Oct"),
    ("Contractor walkthrough", {"deadline": "2026-10-07"}, "Held Wed 7 Oct"),
    ("Crane lift briefing", {"start": "2026-10-08"}, ""),
    ("Basin walkdown", {"start": "2026-10-05", "due": "2026-10-12"}, ""),
    ("Spring outage kickoff", {}, ""),
    ("Rigging toolbox talk", {"recurrence": "Weekly", "start": "2026-09-01", "repeat_until": "2026-09-29"}, "Last held Tue 29 Sep"),
    ("Vendor sync", {"recurrence": "Weekly", "start": "2028-01-04"}, ""),
]


def make(conn, title: str, **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=AT, created_by="test", meeting=True, **fields)


@pytest.fixture
def made(sample_conn):
    """The sample's connection, and each made-up meeting's ID by its title."""
    ids = {title: make(sample_conn, title, **fields) for title, fields, _ in MEETINGS}
    return sample_conn, ids


def title_of(m: Model, task_id: str) -> str:
    return m.task(task_id).title


def listed(text: str, names: items.Names, today: date | None = DAY) -> list[tuple[str, str]]:
    """The ``**agenda,`` list's rows for ``text``, each (its name, its grey part)."""
    t = items.typing(text, names)
    return [(o.label, o.sub) for o in items.options(t, names, today)] if t else []


# ---- the rule (decision 1048) ----
@pytest.mark.parametrize("title, words", [(title, words) for title, _, words in MEETINGS] + [("Business team meeting", "")])
def test_each_meeting_is_held_or_not_by_its_day(made, title, words):
    conn, _ = made
    m = Model(conn)
    task = next(t for t in m.tasks.values() if t.title == title)
    assert m.meeting_held(task, DAY) == words


def test_a_task_that_isnt_a_meeting_is_never_held(sample_conn):
    m = Model(sample_conn)
    assert m.meeting_held(m.task("T000008"), DAY) == ""  # Installation, due 30 Oct
    assert m.meeting_held(m.task("T000005"), DAY) == ""  # closed, and its Due long past, but not a meeting


def test_a_parked_one_off_is_held_by_its_day_too(sample_conn):
    gasket = make(sample_conn, "Gasket audit", state="Parked", start="2026-10-01")
    m = Model(sample_conn)
    assert m.meeting_held(m.task(gasket), DAY) == "Held Thu 1 Oct"
    assert gasket not in [t.id for t in m.open_meetings()]  # Parked: not on the box's list, held or not
    names = item_names(m, SETTINGS)
    assert listed("**agenda, gasket", names) == [("Gasket audit", "Held Thu 1 Oct")]  # the **agenda, list finds Parked ones


def test_a_series_that_never_had_a_time_has_ended(sample_conn):
    huddle = make(sample_conn, "Standards huddle", recurrence="Weekly", start="2026-09-10", repeat_until="2026-09-05")
    m = Model(sample_conn)
    assert m.meeting_held(m.task(huddle), DAY) == "Ended"


def test_a_running_series_and_a_dated_one_next_year(sample_conn):
    m = Model(sample_conn)
    assert m.meeting_held(m.task(SERIES), date(2027, 6, 1)) == ""  # no Repeat until: still running
    assert m.meeting_held(m.task(SERIES), date(2026, 10, 6)) == ""  # its first day, today
    later = make(sample_conn, "Year-end review", start="2026-12-01")
    m = Model(sample_conn)
    assert m.meeting_held(m.task(later), date(2027, 1, 4)) == "Held Tue 1 Dec 2026"  # a day of another year says its year


def test_meetings_to_come_keeps_open_meetings_order_without_the_held(made):
    conn, ids = made
    m = Model(conn)
    come = [t.id for t in m.meetings_to_come(DAY)]
    assert come == [t.id for t in m.open_meetings() if not m.meeting_held(t, DAY)]
    assert [title_of(m, x) for x in come] == ["Business team meeting", "Crane lift briefing", "Basin walkdown", "Spring outage kickoff", "Vendor sync"]
    assert len(m.open_meetings()) == 11  # every made-up meeting is open; only the lists leave the held ones out


# ---- the **agenda, list (decision 1050) ----
def test_the_agenda_list_leaves_held_meetings_out_before_typing(made):
    conn, _ = made
    names = item_names(Model(conn), SETTINGS)
    assert listed("- @Mike book the crane **agenda, ", names) == [
        ("Today", "Your own agenda"), ("Business team meeting", "Meeting"), ("Crane lift briefing", "Meeting"),
        ("Basin walkdown", "Meeting"), ("Spring outage kickoff", "Meeting"), ("Vendor sync", "Meeting"),
        ("Priya Shah", "Person · Priya · PS"), ("Tom Becker", "Person · Tom · Thomas"), ("Mike Ortiz", "Person · Mike · Michael"),
        ("Tyler Nguyen", "Person · Tyler · Tyler N."), ("Todd", "Person")]


def test_typing_finds_a_held_meeting_last_with_its_words(made):
    conn, _ = made
    names = item_names(Model(conn), SETTINGS)
    assert listed("**agenda, seal", names) == [("Pump 3 seal review", "Held Wed 7 Oct")]
    assert listed("**agenda, business", names) == [
        ("Business team meeting", "Meeting"), ("2026-10-06 Business team meeting", "Held Tue 6 Oct"),
        ("2026-10-08 Business team meeting", "Held today"), ("2026-10-15 Business team meeting", "Part of Business team meeting")]
    # Contractor walkthrough comes before Basin walkdown in its rank, and is held: it goes after the live ones.
    assert listed("**agenda, walk", names) == [
        ("Verification walkthrough readiness", ""), ("Basin walkdown", "Meeting"), ("Contractor walkthrough", "Held Wed 7 Oct")]
    assert listed("**agenda, 2026-10-06", names) == [("2026-10-06 Business team meeting", "Held Tue 6 Oct")]  # a dated one by its date


def test_the_cut_at_eight_comes_after_the_held_go_last(sample_conn):
    for n in range(12):  # the first four held (made first, so first in their rank), then eight to come
        make(sample_conn, f"Shift handover {n}", start="2026-10-01" if n < 4 else "2026-10-20")
    names = item_names(Model(sample_conn), SETTINGS)
    rows = listed("**agenda, shift", names)
    assert rows == [(f"Shift handover {n}", "Meeting") for n in range(4, 12)]  # eight live ones fill it: no held one pushes one out
    assert listed("**agenda, shift handover 2", names) == [("Shift handover 2", "Held Thu 1 Oct")]  # narrower words bring it in


def test_the_agenda_list_with_no_day_is_as_before(made):
    conn, _ = made
    m = Model(conn)
    names = item_names(m, SETTINGS)
    rows = listed("**agenda, ", names, today=None)
    assert rows[1:12] == [(t.title, "Meeting") for t in m.open_meetings()]  # every open meeting, held or not
    assert listed("**agenda, seal", names, today=None) == [("Pump 3 seal review", "Meeting")]


def test_a_typed_line_still_names_a_held_meeting(made):
    """Reading a line is unchanged: a held meeting written in full is still that meeting's agenda, as before."""
    conn, ids = made
    names = item_names(Model(conn), SETTINGS)
    r = items.read("Check the slings **agenda, 2026-10-06 Business team meeting.", names, DAY, home=True, own="T000008")
    [it] = [it for it in r.items if it.op and it.op.task_field == "agenda"]
    assert it.value.changes == {"agenda": [ids["2026-10-06 Business team meeting"]]} and not it.problem


# ---- Add to (decision 1051) ----
def test_add_to_leaves_held_meetings_out(made):
    conn, ids = made
    m = Model(conn)
    entries = add_to_entries(m, "T000008", DAY)
    agendas = [e.args[0] for e in entries if e.do == "agenda"]
    assert agendas == [t.id for t in m.meetings_to_come(DAY)]  # Business team meeting, with open items, first already
    assert agendas[0] == SERIES and m.open_items_for(SERIES)
    assert not {ids["Pump 3 seal review"], ids["2026-10-06 Business team meeting"], ids["Rigging toolbox talk"]} & set(agendas)
    assert entries[-1].label == "An agenda…" and entries[-1].do == "agenda_other"


def test_meetings_for_menu_leaves_out_the_held_and_the_task_itself(made):
    conn, ids = made
    m = Model(conn)
    crane = ids["Crane lift briefing"]
    assert [title_of(m, t.id) for t in meetings_for_menu(m, crane, DAY)] == [
        "Business team meeting", "Basin walkdown", "Spring outage kickoff", "Vendor sync"]
    assert [t.id for t in meetings_for_menu(m, ids["Pump 3 seal review"], DAY)] == [t.id for t in m.meetings_to_come(DAY)]
