"""Release 5.231, Outlook's events in the capture window's agenda box (the design workspace's
``docs/mods/calendar-agendas-plan.md``, decisions 980 to 1001), without Qt: the scope's words, the events by day with today's
ended and private ones left out, what each says it's linked to, the narrowing (day words, "next week", a series once), the
recurrence a new regular meeting is preset to, a new meeting's chip value, and Save making the meeting task for an event not
linked, in the same transaction as the agenda item.
Every subject, place and name here is made up."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from docrepo import agenda, capacity, db, meetings, tasks
from docrepo.config import Settings
from docrepo.meetings import FREE, Appointment, NewMeeting
from docrepo.model import TODAY, Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, SaveError, save_capture

NOW = datetime(2026, 10, 8, 10, 40)  # a Thursday
SETTINGS = Settings(me="P001")
TOM, RIGGING, BUSINESS = "P003", "T000012", "T000010"


def on(d: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, d, h, m)


EVENTS = [
    Appointment("Morning safety huddle", on(8, 7, 30), on(8, 7, 45), "Control room", recurring=True),  # ended
    Appointment("Updated: Rigging plan review", on(8, 10, 30), on(8, 11), "Teams"),  # under way
    Appointment("Business team meeting", on(8, 11), on(8, 12), "Conf room B", recurring=True),
    Appointment("Lunch", on(8, 12), on(8, 13), busy=FREE),
    Appointment("Tom / Me: weekly 1:1", on(8, 13, 30), on(8, 14), recurring=True),
    Appointment("", on(8, 15), on(8, 15, 30), private=True),
    Appointment("Training week", datetime(2026, 10, 5), datetime(2026, 10, 10), all_day=True),
    Appointment("Morning safety huddle", on(9, 7, 30), on(9, 7, 45), "Control room", recurring=True),
    Appointment("Spring outage review", on(9, 9), on(9, 10), "Conf room B"),
    Appointment("Morning safety huddle", on(12, 7, 30), on(12, 7, 45), "Control room", recurring=True),
    Appointment("Business team meeting", on(12, 11), on(12, 12), "Conf room B", recurring=True),
    Appointment("Spring outage walk-down", on(14, 14), on(14, 15)),
]


@pytest.fixture
def conn(sample_conn):
    return sample_conn


def listed(rows):
    return [r.head if r.appointment is None else (r.time, r.appointment.title, r.linked) for r in rows]


def titles(rows):
    return [r.head if r.appointment is None else r.appointment.title for r in rows]


# ---- the scope's words (decision 997) ----
@pytest.mark.parametrize("text, rest", [
    ("cal ", ""), ("cal thu outage", "thu outage"), ("CAL Thu", "Thu"), ("Calendar next week", "next week"),
    ("cal", None), ("calibration", None), ("Cal", None), ("calendars ", None), (" cal x", None), ("", None),
])
def test_cal_and_a_space_switch_to_the_events(text, rest):
    assert meetings.calendar_typed(text) == rest


# ---- the events by day (decision 998) ----
def test_the_events_by_day_with_what_each_is_linked_to(conn):
    meetings.set_link(conn, "Tom / Me: weekly 1:1", TOM, NOW)
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    meetings.set_link(conn, "Rigging plan review", RIGGING, NOW)
    agenda.add_item(conn, subject=None, target=BUSINESS, note="Spare seals for P-204A", added="2026-10-08 09:00:00", added_by="test")
    m = Model(conn)
    rows = meetings.event_rows(EVENTS, m, meetings.links(conn), NOW)
    tom_n = len(m.open_items_for(TOM))
    rig_n = len(m.open_items_for(RIGGING))
    assert listed(rows) == [
        "Today",
        ("All day", "Training week", "Not linked"),  # begun on Monday: listed once, today
        ("10:30", "Updated: Rigging plan review", f"Rigging plan · {rig_n} on its agenda" if rig_n else "Rigging plan · nothing on its agenda"),
        ("11:00", "Business team meeting", f"its meeting task · {len(m.open_items_for(BUSINESS))} on its agenda"),
        ("12:00", "Lunch", "Not linked"),  # Free: listed, drawn grey
        ("13:30", "Tom / Me: weekly 1:1", f"Tom Becker · {tom_n} on the agenda" if tom_n else "Tom Becker · nothing on the agenda"),
        "Tomorrow",  # today's ended huddle and the private one left out
        ("07:30", "Morning safety huddle", "Not linked"),
        ("09:00", "Spring outage review", "Not linked"),
        "Mon 12 Oct",
        ("07:30", "Morning safety huddle", "Not linked"),
        ("11:00", "Business team meeting", f"its meeting task · {len(m.open_items_for(BUSINESS))} on its agenda"),
        "Wed 14 Oct",
        ("14:00", "Spring outage walk-down", "Not linked")]
    by = {r.appointment.subject: r for r in rows if r.appointment}
    assert by["Business team meeting"].target == BUSINESS and by["Tom / Me: weekly 1:1"].target == TOM
    assert by["Lunch"].target is None
    assert meetings.event_rows([], m, {}, NOW) == []


def test_an_event_under_way_stays_and_one_ended_goes(conn):
    m = Model(conn)
    rows = meetings.event_rows(EVENTS, m, {}, on(8, 11, 30))
    assert "Updated: Rigging plan review" not in titles(rows)[:4] and "Business team meeting" in titles(rows)
    assert titles(meetings.event_rows(EVENTS, m, {}, on(8, 12, 0)))[:3] == ["Today", "Training week", "Lunch"]


@pytest.mark.parametrize("typed, shown", [
    ("", None),  # every row, every occurrence: it's the calendar
    ("huddle", ["Tomorrow", "Morning safety huddle"]),  # a series once, at its next occurrence
    ("business", ["Today", "Business team meeting"]),
    ("mon business", ["Mon 12 Oct", "Business team meeting"]),
    ("thu outage", []),  # Thursday is today, and today has no outage
    ("fri outage", ["Tomorrow", "Spring outage review"]),
    ("outage", ["Tomorrow", "Spring outage review", "Wed 14 Oct", "Spring outage walk-down"]),
    ("next week", ["Mon 12 Oct", "Morning safety huddle", "Business team meeting", "Wed 14 Oct", "Spring outage walk-down"]),
    ("next week huddle", ["Mon 12 Oct", "Morning safety huddle"]),  # this week's left out by the day words
    ("Next  Week outage", ["Wed 14 Oct", "Spring outage walk-down"]),
])
def test_typing_narrows_the_events(conn, typed, shown):
    rows = meetings.event_rows(EVENTS, Model(conn), {}, NOW)
    got = meetings.narrow_events(rows, typed, NOW.date())
    assert (got == rows) if shown is None else (titles(got) == shown)


def test_next_week_always_reaches_past_the_days_read():
    assert meetings.next_week(date(2026, 10, 8)) == [date(2026, 10, 12 + n) for n in range(7)]
    assert meetings.next_week(date(2026, 10, 12)) == [date(2026, 10, 19 + n) for n in range(7)]  # a Monday: the Monday after
    for today in (date(2026, 10, 5 + n) for n in range(7)):  # whatever the day, next week's Sunday is past the 7 days read
        assert meetings.next_week(today)[-1] > today + timedelta(days=meetings.WEEK_DAYS - 1)
    assert meetings.reaches_past("next week")
    assert meetings.reaches_past("cal NEXT  week")
    assert not meetings.reaches_past("thu")


# ---- a new meeting for an event not linked (decision 1001) ----
def test_the_recurrence_a_new_regular_meeting_is_preset_to():
    def series(*days, subject="Weekly sync"):
        return [Appointment(subject, on(d, 9), on(d, 10), recurring=True) for d in days]

    assert meetings.repeat_guess(series(8, 9, 12), series(8)[0]) == "Daily"
    assert meetings.repeat_guess(series(9, 12), series(9)[0]) == "Daily"  # Friday to Monday: one working day
    assert meetings.repeat_guess(series(8, 15), series(8)[0]) == "Weekly"
    assert meetings.repeat_guess([*series(1), *series(15)], series(1)[0]) == "Bi-weekly"
    assert meetings.repeat_guess(series(8, 11), series(8)[0]) == "Weekly"  # anything else
    assert meetings.repeat_guess(series(8), series(8)[0]) == "Weekly"  # one occurrence read
    assert meetings.repeat_guess([*series(8), *series(9, subject="Other")], series(8)[0]) == "Weekly"  # another subject's aside


def test_a_new_meetings_chip_value_and_title():
    review = EVENTS[8]
    one = meetings.new_meeting(review)
    assert one == NewMeeting(date(2026, 10, 9), "Spring outage review")
    assert one.title == "2026-10-09 Spring outage review" and one.value == "event:2026-10-09::Spring outage review"
    assert meetings.new_meeting_of(one.value) == one
    huddle = EVENTS[0]
    reg = meetings.new_meeting(huddle, EVENTS, NOW, "Daily")
    assert reg == NewMeeting(date(2026, 10, 9), "Morning safety huddle", "Daily")  # today's has ended: next is tomorrow
    assert reg.title == "Morning safety huddle" and meetings.new_meeting_of(reg.value) == reg
    colon = meetings.new_meeting(Appointment("Tom / Me: weekly 1:1", on(8, 13), on(8, 14)))
    assert meetings.new_meeting_of(colon.value).subject == "Tom / Me: weekly 1:1"  # a colon in the subject is the subject's
    for bad in ("T000012", "P003", TODAY, "event:", "event:2026-13-01::X", "event:2026-10-09:Hourly:X", "event:2026-10-09::  "):
        assert meetings.new_meeting_of(bad) is None


def test_a_chips_name(conn):
    m = Model(conn)
    assert meetings.target_label(m, "event:2026-10-09::Spring outage review") == "2026-10-09 Spring outage review"
    assert meetings.target_label(m, "event:2026-10-09:Weekly:Spring outage review") == "Spring outage review"
    assert meetings.target_label(m, TOM) == "Tom Becker" and meetings.target_label(m, TODAY) == m.target_name(TODAY)


# ---- Save makes it (decisions 982 and 1001) ----
@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, NOW.date(), SETTINGS)
    yield conn, data_root, fs
    conn.close()


def save(env, draft: CaptureDraft):
    conn, root, fs = env
    return save_capture(conn, root, fs, SETTINGS, draft, NOW)


def test_a_one_off_event_not_linked_makes_its_meeting_task_at_save(env):
    conn = env[0]
    value = meetings.new_meeting(EVENTS[8]).value
    r = save(env, CaptureDraft(content="Ask about the spare seals for P-204A.", agenda=[value]))
    m = Model(conn)
    made = r.agenda_targets[0]
    t = m.tasks[made]
    assert (t.title, t.meeting, t.start, t.recurrence) == ("2026-10-09 Spring outage review", True, "2026-10-09", None)
    assert m.parents_of(made) == []  # no task picked: top-level
    assert meetings.links(conn)["spring outage review"].task == made
    items = m.open_items_for(made)
    assert [i.note for i in items] == ["Ask about the spare seals for P-204A."]
    assert "On the agenda of 2026-10-09 Spring outage review." in r.message


def test_a_new_regular_meeting_goes_under_the_picked_task_with_its_recurrence(env):
    conn = env[0]
    value = meetings.new_meeting(EVENTS[0], EVENTS, NOW, "Daily").value
    r = save(env, CaptureDraft(content="Walk the scaffold first.", task=RIGGING, types={"update"}, agenda=[value]))
    m = Model(conn)
    made = r.agenda_targets[0]
    t = m.tasks[made]
    assert (t.title, t.meeting, t.start, t.recurrence) == ("Morning safety huddle", True, "2026-10-09", "Daily")
    assert m.parents_of(made) == [RIGGING]
    assert [i.subject for i in m.open_items_for(made)] == [RIGGING]  # the update's task, as on any agenda


def test_an_event_linked_since_it_was_picked_goes_on_the_links_target(env):
    conn = env[0]
    value = meetings.new_meeting(EVENTS[8]).value
    meetings.set_link(conn, "Spring outage review", TOM, NOW)  # linked on Today meanwhile
    before = len(Model(conn).tasks)
    r = save(env, CaptureDraft(content="Bring the walk-down notes.", agenda=[value]))
    assert r.agenda_targets == [TOM] and len(Model(conn).tasks) == before


def test_a_note_split_by_task_makes_the_meeting_once(env):
    conn = env[0]
    value = meetings.new_meeting(EVENTS[8]).value
    before = len(Model(conn).tasks)
    r = save(env, CaptureDraft(content="#Installation\nCrane booked for Tuesday.\n\n#Rigging plan\nSling drawing approved.", agenda=[value]))
    assert len(r.parts) == 2
    m = Model(conn)
    made = [t for t in m.tasks.values() if t.title == "2026-10-09 Spring outage review"]
    assert len(made) == 1 and len(m.tasks) == before + 1
    assert m.parents_of(made[0].id) == []  # a split note's: top-level
    assert len(m.open_items_for(made[0].id)) == 2


def test_a_meeting_made_with_a_meeting_picked_goes_beside_it(env):
    """Not as one of that meeting's times: under its home task, or top-level when it has none."""
    conn = env[0]
    value = meetings.new_meeting(EVENTS[8]).value
    r = save(env, CaptureDraft(content="Bring the walk-down notes.", task=BUSINESS, types={"update"}, agenda=[value]))
    made = r.agenda_targets[0]
    assert Model(conn).parents_of(made) == []  # the Business team meeting is top-level: so is the new one
    one_off = tasks.create_task(conn, SETTINGS, title="Crane lift briefing", at=NOW, created_by="test", parents=[RIGGING], meeting=True)
    value = meetings.new_meeting(EVENTS[11]).value
    r = save(env, CaptureDraft(content="Who signs the lift plan?", task=one_off, types={"update"}, agenda=[value]))
    made = r.agenda_targets[0]
    assert Model(conn).parents_of(made) == [RIGGING]  # beside the briefing, under the task it's for


def test_a_one_offs_day_gone_by_is_refused_at_save(env):
    """A one-off event's chip kept past its day (a draft opened the next morning): its meeting has been held."""
    conn = env[0]
    before = len(Model(conn).tasks)
    with pytest.raises(SaveError, match="has been held") as e:
        save(env, CaptureDraft(content="Seals.", agenda=["event:2026-10-07::Spring outage review"]))
    assert e.value.focus == "agenda" and len(Model(conn).tasks) == before
    regular = meetings.NewMeeting(date(2026, 10, 7), "Morning safety huddle", "Daily").value  # a series still meets: it's made
    r = save(env, CaptureDraft(content="Scaffold tags.", agenda=[regular]))
    assert Model(conn).tasks[r.agenda_targets[0]].recurrence == "Daily"


def test_a_chip_value_that_isnt_well_formed_is_refused_before_anything_is_saved(env):
    conn = env[0]
    before = conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0]
    with pytest.raises(SaveError, match="pick it again") as e:
        save(env, CaptureDraft(content="Seals.", agenda=["event:2026-10-09:Hourly:Spring outage review"]))
    assert e.value.focus == "agenda"
    assert conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == before


def test_a_failed_save_makes_no_meeting(env, monkeypatch):
    conn = env[0]
    value = meetings.new_meeting(EVENTS[8]).value
    before = len(Model(conn).tasks)

    def fail(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(agenda, "add_item", fail)
    with pytest.raises(RuntimeError):
        save(env, CaptureDraft(content="Seals.", agenda=[value]))
    assert len(Model(conn).tasks) == before and "spring outage review" not in meetings.links(conn)
