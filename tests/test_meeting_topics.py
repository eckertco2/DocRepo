"""A regular meeting's notes start from its topics, without Qt (release 5.260; the design workspace's notes-tasks plan,
release F, decision 1099): last time's level 1 topic headings, then the agenda's open items as Start from the agenda writes
them. Over the sample data's regular meeting, Business team meeting (T000010, weekly), whose times are made here by
saving meeting notes on it, as Meeting notes does. Every line is made up."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from docrepo import capacity, db, meeting_topics
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, NewTaskFields, save_capture

SETTINGS = Settings(me="P001")
TODAY = date(2026, 10, 8)
MEETING = "T000010"
AGENDA = ["Agenda: Ask whether the December shutdown dates are confirmed.",
          "#Reactor impeller upgrade", "#Q4 overtime budget", "#Holiday coverage schedule"]


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, TODAY, SETTINGS)
    yield conn, data_root, fs
    conn.close()


def met(env, notes: str, at: datetime, task: str = MEETING) -> str:
    """Meeting notes saved on the meeting at ``at``: the time it met, made as its subtask. Its ID."""
    conn, root, fs = env
    saved = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=notes, formatted=True, task=task, meeting=True), at)
    return Model(conn).captures[saved.capture_id].task


def test_with_no_time_yet_it_starts_from_the_agenda_as_start_from_the_agenda_writes_it(env):
    m = Model(env[0])
    s = meeting_topics.start(m, MEETING, TODAY)
    assert s is not None and s.topics == [] and s.last is None and s.agenda == AGENDA
    assert s.markup == "\n\n".join(AGENDA) + "\n"  # each line with an empty line under it
    assert s.refs == {"#reactor impeller upgrade": "T000001", "#q4 overtime budget": "T000015", "#holiday coverage schedule": "T000016"}


def test_last_time_s_level_one_topic_headings_come_first_each_ready_to_type_under(env):
    time = met(env, "# Vendor quotes\nB is faster.\n\n# Safety review\n## Permits\nHot work.\n# vendor  QUOTES\nAgain.", datetime(2026, 10, 1, 14, 0))
    m = Model(env[0])
    assert m.tasks[time].start[:10] == "2026-10-01" and time in meeting_topics.times(m, MEETING, TODAY)
    s = meeting_topics.start(m, MEETING, TODAY)
    # Level 1 only (Permits stays with that day), each once with its first spelling, never the day heading.
    assert s.topics == ["Vendor quotes", "Safety review"] and s.last == time
    assert s.markup.split("\n") == ["# Vendor quotes", "", "# Safety review", "", *sum(([x, ""] for x in AGENDA), [])]


def test_last_time_is_the_newest_with_a_topic_heading_up_to_today(env):
    first = met(env, "# Budget\n410 k.\n# Schedule\nMarch.", datetime(2026, 9, 24, 14, 0))
    met(env, "Short week: nothing but the agenda.", datetime(2026, 10, 1, 14, 0))  # no topic heading: passed over
    m = Model(env[0])
    assert meeting_topics.last_topics(m, MEETING, TODAY) == (first, ["Budget", "Schedule"])
    newer = met(env, "# Schedule\nApril now.\n# Staffing\nTwo short.", datetime(2026, 10, 6, 9, 0))
    m = Model(env[0])
    assert meeting_topics.last_topics(m, MEETING, TODAY) == (newer, ["Schedule", "Staffing"])
    # A time dated after today isn't last time.
    assert meeting_topics.last_topics(m, MEETING, date(2026, 10, 5)) == (first, ["Budget", "Schedule"])
    assert meeting_topics.times(m, MEETING, date(2026, 9, 1)) == []


def test_an_agenda_item_a_topic_heading_has_already_is_left_out(env):
    met(env, "# q4 Overtime Budget\nOver by 6 %.\n# Ask whether the December shutdown dates are confirmed.\nYes.", datetime(2026, 10, 1, 14, 0))
    s = meeting_topics.start(Model(env[0]), MEETING, TODAY)
    assert s.topics == ["q4 Overtime Budget", "Ask whether the December shutdown dates are confirmed."]
    assert s.agenda == ["#Reactor impeller upgrade", "#Holiday coverage schedule"] and "#q4 overtime budget" not in s.refs


def test_words_that_could_read_as_marks_are_kept_as_typed(env):
    met(env, "# Budget \\*draft\\*\nOpen.", datetime(2026, 10, 1, 14, 0))
    s = meeting_topics.start(Model(env[0]), MEETING, TODAY)
    assert s.topics == ["Budget *draft*"] and s.markup.startswith("# Budget \\*draft\\*\n")


def test_nothing_for_any_other_task_or_a_regular_meeting_with_neither(env):
    conn = env[0]
    m = Model(conn)
    assert meeting_topics.start(m, None, TODAY) is None and meeting_topics.start(m, "T999999", TODAY) is None
    assert meeting_topics.start(m, "T000001", TODAY) is None  # not a meeting: Meeting notes make a new one
    time = met(env, "# Budget\n410 k.", datetime(2026, 10, 1, 14, 0))
    assert meeting_topics.start(Model(conn), time, TODAY) is None  # a time it met is a one-off, picked as it is
    one_off = save_capture(conn, env[1], env[2], SETTINGS, CaptureDraft(
        content="Vendor visit", types={"new_task"}, new_task=NewTaskFields(title="Vendor visit")), datetime(2026, 10, 2, 9, 0)).created_task
    conn.execute("UPDATE tasks SET meeting = 1 WHERE id = ?", (one_off,))
    conn.commit()
    assert meeting_topics.start(Model(conn), one_off, TODAY) is None
    # A regular meeting that never met with a topic heading and has no open item starts empty.
    conn.execute("UPDATE agenda_items SET closed = '2026-10-07', how = 'Removed', closed_by = 'P001' WHERE target = ?", (MEETING,))
    conn.execute("UPDATE task_pages SET body = ? WHERE task = ?", ("Nothing but the agenda.", time))
    conn.commit()
    assert meeting_topics.start(Model(conn), MEETING, TODAY) is None
