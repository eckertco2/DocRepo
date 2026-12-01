"""A task's preview on hover, without Qt (release 5.200, the design workspace's ``docs/mods/today-work-preview-plan.md``,
decision 885, with 922 of the memos of 2026-12-01): level A's facts from ``docrepo.preview``, the task's state and its
last three updates among them, and the workspace's per-task dates they share with Dates, a routine
task's next occurrence among them. Over the workspace's made-up project (``workspace_example``); every name here is made up."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from docrepo import preview, tasks
from docrepo import workspace as ws
from docrepo.model import Model
from notes_example import SETTINGS
from workspace_example import AT, Work, make

TODAY = AT.date()  # Thu 12 Nov 2026


@pytest.fixture
def work(sample_root) -> Work:
    return make(*sample_root)


def model(sample_root) -> Model:
    return Model(sample_root[0])


def lines(p: preview.Preview) -> list[tuple[str, str, str]]:
    """The card's lines, a day's words with plain spaces (``day_words`` keeps them on one line with no-break spaces)."""
    return [(f.name, f.text.replace(preview.NBSP, " "), f.tone) for f in p.rows(TODAY)]


# ---- the project and the parent ----
def test_a_subtask_under_a_project_shows_the_project_and_its_parent(sample_root, work):
    """A task two levels down: the project, and its parent, which isn't the project."""
    under = tasks.create_task(sample_root[0], SETTINGS, title="Book the 90 t crane", at=AT, created_by="P001", parents=[work.crane])
    p = preview.facts(model(sample_root), under, TODAY)
    assert (p.title, p.project, p.parent) == ("Book the 90 t crane", "Cooling tower 2 rebuild", "Crane for the fan lift")
    assert lines(p)[:2] == [("Project", "Cooling tower 2 rebuild", ""), ("Under", "Crane for the fan lift", "")]


def test_a_task_right_under_its_project_names_it_once(sample_root, work):
    p = preview.facts(model(sample_root), work.crane, TODAY)
    assert (p.project, p.parent) == ("Cooling tower 2 rebuild", "")
    assert [f.name for f in p.rows(TODAY)].count("Project") == 1 and "Under" not in [f.name for f in p.rows(TODAY)]


def test_a_top_level_task_shows_no_project(sample_root, work):
    p = preview.facts(model(sample_root), work.project, TODAY)
    assert (p.project, p.parent) == ("", "")
    assert not {"Project", "Under"} & {f.name for f in p.rows(TODAY)}


def test_a_task_under_two_parents_says_under_both(sample_root, work):
    """Its first chain's project, and both parents, oldest link first."""
    p = preview.facts(model(sample_root), work.rig, TODAY)
    assert p.project == "Cooling tower 2 rebuild"
    assert p.parent == "Crane for the fan lift and Spring outage 2027"


# ---- the latest update and the waiting mark ----
def test_the_latest_update_with_its_day(sample_root, work):
    p = preview.facts(model(sample_root), work.project, TODAY)
    assert ("Latest update", "Survey booked for 17 Nov. · Thu 12 Nov", "") in lines(p)


# ---- the state and the updates before the latest (decision 922) ----
def test_the_state_shows_after_the_project(sample_root, work):
    p = preview.facts(model(sample_root), work.crane, TODAY)
    names = [f.name for f in p.rows(TODAY)]
    assert p.state == model(sample_root).task(work.crane).state and ("State", p.state, "") in lines(p)
    assert names.index("Project") < names.index("State") < names.index("Latest update")


def test_the_last_three_updates_newest_first(sample_root, work):
    """Four updates written after the example's own: the latest, then the two before it, each with its day; the rest are
    left out."""
    conn = sample_root[0]
    for hours, words in ((1, "Crane company called back."), (2, "Lift plan drafted."), (3, "Lift plan sent for review."),
                         (4, "Lift plan approved.")):
        tasks.update_task(conn, SETTINGS, work.crane, at=AT + timedelta(hours=hours), via="test", current_status=words)
    p = preview.facts(model(sample_root), work.crane, TODAY)
    got = lines(p)
    i = got.index(("Latest update", "Lift plan approved. · Thu 12 Nov", ""))
    assert got[i + 1:i + 3] == [("", "Lift plan sent for review. · Thu 12 Nov", ""), ("", "Lift plan drafted. · Thu 12 Nov", "")]
    assert "Crane company called back." not in " ".join(t for _, t, _ in got)


def test_a_cleared_or_repeated_update_isnt_counted_again(sample_root, work):
    conn = sample_root[0]
    for hours, words in ((1, "Survey done."), (2, ""), (3, "Survey done."), (4, "Report drafted.")):
        tasks.update_task(conn, SETTINGS, work.crane, at=AT + timedelta(hours=hours), via="test", current_status=words)
    p = preview.facts(model(sample_root), work.crane, TODAY)
    # the clearing and the same words again aren't updates of their own: the one before them is the example's
    assert [e.text for e in p.earlier][0] == "Survey done." and [e.text for e in p.earlier].count("Survey done.") == 1


def test_an_earlier_update_is_cut_shorter():
    assert preview.EARLIER_CHARS < preview.UPDATE_CHARS and preview.UPDATES == 3


def test_a_collection_has_no_state_or_updates(sample_root, work):
    tasks.set_collection(sample_root[0], SETTINGS, work.survey, True, at=AT, via="test")
    p = preview.facts(model(sample_root), work.survey, TODAY)
    assert p.state == "" and p.earlier == () and "State" not in [f.name for f in p.rows(TODAY)]


def test_no_update_yet(sample_root, work):
    blank = tasks.create_task(sample_root[0], SETTINGS, title="Hire the riggers", at=AT, created_by="P001", parents=[work.crane])
    p = preview.facts(model(sample_root), blank, TODAY)
    assert ("Latest update", "No update yet", "quiet") in lines(p)
    assert ("Next", "No dates ahead", "quiet") in lines(p)


def test_a_closed_tasks_is_its_last_update(sample_root, work):
    tasks.update_task(sample_root[0], SETTINGS, work.project, at=AT, via="test", state="Closed")
    p = preview.facts(model(sample_root), work.project, TODAY)
    assert p.update_name == "Last update" and p.dates == ()


def test_a_long_update_is_cut_at_a_word():
    words = "Pump seals ordered from the second vendor, " * 10
    cut = preview._cut(words)
    assert cut.endswith("…") and len(cut) <= preview.UPDATE_CHARS + 1 and " ".join(words.split()).startswith(cut[:-1])
    assert preview._cut("Pump seals\n ordered") == "Pump seals ordered"


def test_the_waiting_mark_and_its_follow_up(sample_root, work):
    """The wait's words carry the follow-up, so the follow-up isn't among the dates too."""
    m = model(sample_root)
    p = preview.facts(m, work.crane, TODAY)
    assert p.waiting == "waiting on Mike since today · follow up Tue" and not p.waiting_late
    assert ("", "waiting on Mike since today · follow up Tue", "") in lines(p)
    assert all(a.kind != "Follow-up" for a in p.dates)
    late = preview.facts(m, work.crane, date(2026, 11, 18))
    assert late.waiting == "no reply from Mike since Thu" and late.waiting_late
    assert any(f.tone == "late" for f in late.rows(date(2026, 11, 18)))


# ---- the next two dates ----
def test_the_next_two_dates_in_order_with_their_days_to_go(sample_root, work):
    """Crane for the fan lift: its key date's window, then its Due; the follow-up is the waiting mark's."""
    p = preview.facts(model(sample_root), work.crane, TODAY)
    assert [(a.kind, a.words, a.day, a.when) for a in p.dates] == [
        ("Key date", "Crane on site", date(2026, 11, 24), "in 12 days"),
        ("Due", "", date(2026, 11, 27), "in 15 days"),
    ]
    assert [text for _name, text, _tone in lines(p) if text.startswith(("Key date", "Due"))] == [
        "Key date Tue 24 Nov · in 12 days · Crane on site", "Due Fri 27 Nov · in 15 days"]
    assert [f.name for f in p.rows(TODAY)][-2:] == ["Next", ""]


def test_a_window_already_begun_counts_by_its_end(sample_root, work):
    p = preview.facts(model(sample_root), work.crane, date(2026, 11, 25))
    assert (p.dates[0].kind, p.dates[0].day, p.dates[0].ends) == ("Key date", date(2026, 11, 26), True)
    assert p.dates[0].text(date(2026, 11, 25)) == "Key date ends Thu\u00a026\u00a0Nov · tomorrow · Crane on site"  # the day on one line


def test_a_routine_tasks_next_is_among_its_dates(sample_root, work):
    routine = tasks.create_task(sample_root[0], SETTINGS, title="Walk the fan deck", at=AT, created_by="P001", parents=[work.crane],
                                recurrence="Weekly", start="2026-11-02", reminder="2026-11-20")
    p = preview.facts(model(sample_root), routine, TODAY)
    assert [(a.kind, a.day) for a in p.dates] == [("Next", date(2026, 11, 16)), ("Reminder", date(2026, 11, 20))]


def test_a_meetings_next_one(sample_root, work):
    weekly = tasks.create_task(sample_root[0], SETTINGS, title="Cooling tower standup", at=AT, created_by="P001", parents=[work.project],
                               recurrence="Weekly", start="2026-11-04", meeting=True)
    p = preview.facts(model(sample_root), weekly, TODAY)
    assert [(a.kind, a.day) for a in p.dates] == [("Meeting", date(2026, 11, 18))]


def test_past_dates_are_left_out(sample_root, work):
    p = preview.facts(model(sample_root), work.crane, date(2026, 11, 28))
    assert p.dates == ()


# ---- the workspace's Dates, through the same helper ----
def test_dates_gain_a_routine_tasks_next(sample_root, work):
    """Decision 885: the per-task loop is ``task_dates``, which Dates and the preview share; a routine task's next
    occurrence is listed now, with no field to change (it moves with its series), and once on its Due's day."""
    conn = sample_root[0]
    routine = tasks.create_task(conn, SETTINGS, title="Walk the fan deck", at=AT, created_by="P001", parents=[work.crane],
                                recurrence="Weekly", start="2026-11-02")
    rows = [r for r in ws.dates(model(sample_root), work.crane, TODAY) if r.task == routine]
    assert [(r.day, r.kind, r.field) for r in rows] == [(date(2026, 11, 16), "Next", "")]
    with_due = tasks.create_task(conn, SETTINGS, title="Grease the fan", at=AT, created_by="P001", parents=[work.crane],
                                 recurrence="Monthly", start="2026-11-20", due="2026-11-20")
    assert [r.kind for r in ws.task_dates(model(sample_root), with_due, TODAY)] == ["Due"]  # its first is its Due: once


def test_dates_are_as_before_for_the_rest(sample_root, work):
    """Moved behind ``task_dates`` and unchanged: the workspace's own test of every kind still holds (test_workspace.py)."""
    m = model(sample_root)
    one = [r for tid in ws.gathered(m, work.crane) if not m.task(tid).meeting for r in ws.task_dates(m, tid, TODAY)]
    assert {r.kind for r in one} == {"Follow-up", "Key date", "Due", "Plant event"}
    assert ws.task_dates(m, work.kickoff, TODAY)[0].kind == "Meeting"


def test_levels_live_in_the_code_only():
    assert preview.Level.A.value == ("project", "parent", "state", "update", "waiting", "dates")
    assert [x.name for x in preview.Level] == ["A"]
