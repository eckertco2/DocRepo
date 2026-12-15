"""The project as a hub, without Qt (release 5.222, the design workspace's ``docs/mods/project-plan.md``, decisions 986 and
987): the walks that stop at a project below (``Model.work_of``, ``inner_projects``, ``scope_ids``), what gathers over
them (the task page's sections, Meetings, All notes and its groupings, the workspace's resources, Dates and words) with
Include inner projects off and on, Projects inside, the inner project's folded entry, and a project's History with In its
work. Over the made-up outage of ``hub_example``. Every name here is made up."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import timedelta

import pytest

from docrepo import all_notes, detail, edits, meeting_rows, project_notes, tasks, topics
from docrepo import workspace as ws
from docrepo.captures import read_content
from docrepo.detail import PageState, Pages
from docrepo.model import Model
from docrepo.save import CaptureDraft, save_capture
from docrepo.stories import Stories, history
from hub_example import SETTINGS, TODAY, Outage, make

OFF, ON = PageState(), PageState(inner_projects=True)


@pytest.fixture
def env(sample_root):
    conn, root, fs = sample_root
    return conn, root, fs, make(conn, root, fs)


def pages_of(env) -> Pages:
    conn, root = env[0], env[1]
    m = Model(conn)
    return Pages(m, TODAY.date(), lambda cid: (read_content(root, m.captures[cid]) or "") if cid in m.captures else "", SETTINGS.me, conn)


def text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ").replace("&gt;", ">").split())


def update(env, task: str, line: str, days_ago: float) -> None:
    conn, root, fs, _o = env
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=line, task=task, types={"update"}, update={"current_status": line}),
                     TODAY - timedelta(days=days_ago))
    assert r.capture_id, r


# ---- the walks (decision 986) ----
def test_work_of_stops_at_the_project_inside_and_inner_projects_finds_it(env):
    o: Outage = env[3]
    m = Model(env[0])
    assert m.work_of(o.outage) == [o.outage, o.permits, o.hot_work, o.scaffold]  # the scaffold too: reached by Permits
    assert m.inner_projects(o.outage) == [o.tower]
    assert set(m.work_of(o.tower)) == {o.tower, o.fan_lift, o.scaffold, o.weekly}
    assert m.inner_projects(o.tower) == [] and m.inner_projects(o.permits) == []
    assert m.work_of(o.permits) == [o.permits, o.hot_work, o.scaffold]


def test_inner_projects_are_the_nearest_on_each_way_down(env):
    o: Outage = env[3]
    tasks.set_project(env[0], o.fan_lift, True, at=TODAY, via="test")
    m = Model(env[0])
    assert m.inner_projects(o.outage) == [o.tower]  # Fan lift is the tower's, not the outage's
    assert m.inner_projects(o.tower) == [o.fan_lift]
    assert o.scaffold not in m.work_of(o.tower)  # from the tower, only through Fan lift
    assert o.scaffold in m.work_of(o.fan_lift) and o.scaffold in m.work_of(o.outage)  # and through Permits


def test_a_discarded_project_inside_is_no_ones_and_a_closed_one_still_is(env):
    o: Outage = env[3]
    conn, root, fs, _o = env
    old = tasks.create_task(conn, SETTINGS, title="Old pump survey", at=TODAY, created_by="test", parents=(o.outage,), project=True)
    assert Model(conn).inner_projects(o.outage) == [o.tower, old]
    edits.discard_task(conn, root, fs, SETTINGS, old, "Made by mistake", TODAY)
    assert Model(conn).inner_projects(o.outage) == [o.tower]
    tasks.update_task(conn, SETTINGS, o.tower, at=TODAY, via="test", state="Closed")
    m = Model(conn)
    assert m.inner_projects(o.outage) == [o.tower] and o.fan_lift not in m.work_of(o.outage)


def test_scope_ids_with_and_without_stopping(env):
    o: Outage = env[3]
    m = Model(env[0])
    every = m.scope_ids(o.outage, "descendants")
    assert {o.tower, o.fan_lift, o.weekly} <= set(every)
    work = m.scope_ids(o.outage, "descendants", stop_at_projects=True)
    assert work == [o.outage, o.permits, o.hot_work, o.scaffold]
    assert m.scope_ids(o.fan_lift, "family", True) == m.scope_ids(o.fan_lift, "family")  # nothing below it is a project
    assert m.scope_ids(o.outage, "self", True) == [o.outage]


# ---- the task page (decision 986) ----
def test_the_sections_gather_the_work_and_with_the_switch_everything(env):
    o: Outage = env[3]
    p = pages_of(env)
    off = p.task_parts(o.outage, OFF)
    assert text(off["emails_short"]) == "1 · 1 email"  # Permits' email; the crane booking is the tower's
    assert "meetings" not in off and "decisions" not in off  # the weekly and its decision are under the tower
    on = p.task_parts(o.outage, ON)
    assert text(on["emails_short"]) == "2 · 2 emails"
    # The outage is a project: since release 5.266 (release K, 1106) its meetings are its notes' Meetings heading's,
    # gathered the same way, not a section of its header.
    assert "meetings" not in on and on["decisions_short"] == "1"
    assert project_notes.meetings(p.m, o.outage, True) == [] and [x.meeting for x in project_notes.meetings(p.m, o.outage, False)] == [o.weekly]
    assert p.decision_register(o.outage, "descendants", True) == [] and len(p.decision_register(o.outage)) == 1


def test_projects_inside_lists_the_inner_project_with_its_latest_update(env):
    o: Outage = env[3]
    p = pages_of(env)
    off = p.task_parts(o.outage, OFF)
    assert off["projects_inside_short"] == "1"
    body = text(off["projects_inside"])
    assert "Cooling tower rebuild" in body and "Fill media ordered from vendor B · 23 Nov" in body
    assert f'href="task:{o.tower}"' in off["projects_inside"]  # a click opens it
    assert "innerprojects:on" in off["projects_inside_summary"]
    on = p.task_parts(o.outage, ON)
    assert on["projects_inside_short"] == "1 · their work included" and "innerprojects:off" in on["projects_inside_summary"]
    assert "projects_inside" not in p.task_parts(o.permits, OFF)  # none below it: no section


def test_a_project_deeper_down_says_what_its_under(env):
    o: Outage = env[3]
    tasks.set_project(env[0], o.outage, False, at=TODAY, via="test")  # the outage a plain task now, under a new project
    hub = tasks.create_task(env[0], SETTINGS, title="Site works 2027", at=TODAY, created_by="test", project=True)
    tasks.add_parent(env[0], o.outage, hub, at=TODAY, via="test")
    p = pages_of(env)
    assert "under Spring outage 2027" in text(p.task_parts(hub, OFF)["projects_inside"])


def test_meetings_gather_the_work(env):
    o: Outage = env[3]
    m = Model(env[0])
    assert meeting_rows.rows(m, o.outage, True) == []
    assert [r.meeting for r in meeting_rows.rows(m, o.outage)] == [o.weekly]
    assert [r.meeting for r in meeting_rows.rows(m, o.tower, True)] == [o.weekly]  # its own


# ---- All notes (decision 986) ----
def test_all_notes_leaves_out_the_inner_projects_pages_and_lists_it(env):
    o: Outage = env[3]
    m = Model(env[0])
    an = all_notes.compose(m, o.outage, None, stop_at_projects=True)
    assert set(an.pages) == {o.outage, o.permits, o.hot_work} and an.inner == [o.tower]
    every = all_notes.compose(m, o.outage, None)
    assert {o.tower, o.fan_lift} <= set(every.pages) and every.inner == []


def test_the_inner_projects_entry_folds_and_unfolds_and_the_switch_shows_it_as_before(env):
    o: Outage = env[3]
    p = pages_of(env)
    html, an = p.all_notes(o.outage, OFF)
    words = text(html)
    assert "Projects inside" in words and "Cooling tower rebuild · 5 notes" in words
    assert "Ground bearing study booked." not in words  # the Fan lift's note is the tower's
    assert f'href="allnotes:inner:{o.tower}"' in html and f'name="{topics.inner_anchor(o.tower)}"' in html
    opened = text(p.all_notes(o.outage, replace(OFF, inner_open={o.tower}))[0])
    assert "Ground bearing study booked." in opened and "Fill media lead time is 10 weeks." in opened
    on = text(p.all_notes(o.outage, ON)[0])
    assert "Projects inside" not in on and "Ground bearing study booked." in on


@pytest.mark.parametrize("group", ["topic", "meeting"])
def test_the_groupings_put_the_inner_project_in_its_place(env, group):
    o: Outage = env[3]
    m = Model(env[0])
    g = topics.grouped(m, o.outage, group, None, True)
    assert [b.task for b in g.bands if b.task in (o.tower, o.fan_lift)] == []
    places = g.places()
    assert o.tower in places
    assert places.index(o.tower) > next(i for i, x in enumerate(places) if not isinstance(x, str) and x.task == o.hot_work)
    assert topics.band_tasks(m, o.outage, True)[0] == [o.outage, o.permits, o.hot_work, o.scaffold]
    html = pages_of(env).grouped_notes(o.outage, replace(OFF, notes_group=group))[0]
    assert "Cooling tower rebuild · 5 notes" in text(html)
    entries = topics.outline(m, g, TODAY.date(), set())
    assert ("anchor", topics.inner_anchor(o.tower)) in [e.target for e in entries]
    every = topics.grouped(m, o.outage, group, None)
    assert every.inner == [] and o.tower in [b.task for b in every.bands]


def test_has_more_is_unchanged(env):
    o: Outage = env[3]
    m = Model(env[0])
    assert all_notes.has_more(m, o.outage) and all_notes.has_more(m, o.tower)


# ---- the workspace (decision 986) ----
def test_the_workspace_gathers_the_work(env):
    o: Outage = env[3]
    m = Model(env[0])
    p = pages_of(env)
    assert ws.under(m, o.outage, True) == [o.permits, o.hot_work, o.scaffold]
    off, on = ws.resources(p, o.outage, True), ws.resources(p, o.outage)
    assert [r.name for r in off["emails"]] == ["Permit office hours"]
    assert sorted(r.name for r in on["emails"]) == ["Crane booking", "Permit office hours"]
    assert [r.task for r in off["meetings"]] == [] and len(on["meetings"]) == 1
    day = TODAY.date()
    assert [(r.kind, r.task) for r in ws.dates(m, o.outage, day, True)] == [("Due", o.permits)]
    assert ("Due", o.fan_lift) in [(r.kind, r.task) for r in ws.dates(m, o.outage, day)]
    assert ws.outline_pages(m, o.outage, None, True) == [o.outage, o.permits, o.hot_work]
    assert o.tower in ws.outline_pages(m, o.outage)
    assert ws.scope_words(m, o.outage, o.outage, True) == ("Of this task and everything under it (3). Not the project inside it, "
                                                           "which gathers its own.")
    assert ws.scope_words(m, o.outage, o.outage) == "Of this task and everything under it (6)."
    assert ws.gathered_words(m, o.outage, True) == "Gathered from 4 pages: this task and 3 under it."


def test_the_workspace_offers_the_switch_where_theres_a_project_below(env):
    o: Outage = env[3]
    m = Model(env[0])
    assert ws.inner_shown(m, o.outage)
    assert ws.inner_shown(m, o.permits)  # its project's notes have one
    assert not ws.inner_shown(m, o.fan_lift)  # its project is the tower, with none below
    assert ws.INNER_KEY == "workspace_inner:"
    # A task picked in the chain is the task in view (the review of 5.222): a parent with a project below has its own tick.
    assert ws.inner_shown(m, o.fan_lift, o.outage)
    assert not ws.inner_shown(m, o.outage, o.permits)


def test_the_workspace_copies_the_decisions_it_lists(env):
    """The review of 5.222: Decisions' Copy in the workspace is the register of what it lists, gathered with its stop at a
    project below, not the task page's scope."""
    o: Outage = env[3]
    p = pages_of(env)
    assert ws.decision_register(p, o.outage, True) == [] and ws.resources(p, o.outage, True)["decisions"] == []
    listed = [r.name for r in ws.resources(p, o.outage)["decisions"]]
    assert listed and [row[1] for row in ws.decision_register(p, o.outage)] == listed
    assert [row[1] for row in ws.decision_register(p, o.tower, True)] == listed  # the tower's own


COORDINATION = """Outage coordination.
#Permits
- **decision, scaffold drawings go to the office first.
#Fan lift
- **decision, lift on the 9th if the ground study passes."""


def test_an_unfolded_meeting_marks_only_the_work_it_gathers(env):
    """The review of 5.222: a meeting about the outage's work and the project inside it, unfolded in the outage's
    Meetings, marks the lines about its own work only, as the section gathers it; with the switch, the tower's too."""
    conn, root, fs, o = env
    meeting = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=COORDINATION, task=o.outage, meeting=True,
                                                                  meeting_name="Outage coordination"), TODAY - timedelta(days=1)).meeting
    p = pages_of(env)
    row = next(r for r in meeting_rows.rows(p.m, o.outage, True) if r.meeting == meeting)

    def marked(stop: bool) -> list[str]:
        return [x.text for x, hit in meeting_rows.marked_lines(p.m, row, o.outage, p.content_of, stop) if hit]

    assert any("Permits" in x for x in marked(True)) and not any("Fan lift" in x for x in marked(True))
    assert any("Fan lift" in x for x in marked(False))
    off = p.meetings_heading(o.outage, replace(OFF, meeting_open=meeting, notes_meetings=True))  # a project's (5.266)
    on = p.meetings_heading(o.outage, replace(ON, meeting_open=meeting, notes_meetings=True))
    assert 0 < off.count("hitline") < on.count("hitline")


def test_the_folded_entrys_count_is_what_unfolding_shows(env):
    """The review of 5.222: By day, the inner project's count is of the weeks its unfolded notes show, "· more earlier"
    after it when there are earlier days; by topic, of every day."""
    conn, root, fs, o = env
    for n, line in enumerate(("Basin drained.", "Old fill taken out.", "Frame inspected.")):
        save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=line, task=o.tower), TODAY - timedelta(weeks=13, days=n))
    p = pages_of(env)
    day = replace(OFF, notes_group="day")
    shown = p.all_notes(o.tower, day)[1]
    assert shown.earlier
    assert f"{len(shown.blocks())} notes · more earlier" in text(p.inner_entry(o.outage, o.tower, day))
    every = all_notes.compose(p.m, o.tower, None, trim=p.trim(), stop_at_projects=True).blocks()
    assert len(every) == len(shown.blocks()) + 3
    by_topic = text(p.inner_entry(o.outage, o.tower, replace(OFF, notes_group="topic")))
    assert f"{len(every)} notes" in by_topic and "more earlier" not in by_topic


# ---- a project's History (decision 987) ----
def test_in_its_work_groups_by_task_newest_first(env):
    o: Outage = env[3]
    work = pages_of(env).work_history(o.outage, OFF)
    words = text(work)
    assert words.startswith("In its work")
    order = [words.index(x) for x in ("Scaffold drawings sent", "Fill media ordered", "Hot work permit form sent")]
    assert order == sorted(order)  # Permits yesterday, the tower three days ago, the permit a week ago
    assert "Crane booked for 9 December" not in words  # the Fan lift's is the tower's work


def test_a_deeper_task_says_its_path_and_an_inner_project_its_latest_alone(env):
    o: Outage = env[3]
    update(env, o.tower, "Fill media quotes in from two vendors", 10)
    work = pages_of(env).work_history(o.outage, OFF)
    words = text(work)
    assert "Hot work permit Permits" in words  # its title, then its path below the project
    assert "Fill media ordered from vendor B" in words and "Fill media quotes in" not in words
    head = work[work.index(f"task:{o.tower}") - 300:work.index(f"task:{o.tower}")]
    assert "Cooling tower rebuild" not in text(head)


def test_the_folds_words_count_the_works_updates(env):
    o: Outage = env[3]
    p = pages_of(env)
    _log, words = p.history_log(o.outage, OFF)
    assert words == "History · 3 in its work"  # Permits, Hot work permit, and the tower's latest
    update(env, o.outage, "Outage plan issued", 0.5)
    update(env, o.permits, "Permit office booked a walkdown", 0.2)
    p = pages_of(env)
    assert p.history_log(o.outage, OFF)[1] == "1 update · 4 in its work"
    assert p.history_log(o.outage, replace(OFF, every_change=True))[1].endswith("· 4 in its work")
    assert p.task_parts(o.outage, OFF)["status_log_work"] == "1"


def test_a_task_that_isnt_a_project_is_unchanged(env):
    o: Outage = env[3]
    p = pages_of(env)
    assert p.history_log(o.permits, OFF)[1] == "1 update"
    assert p.work_history(o.permits, OFF) == "" and p.task_parts(o.permits, OFF)["status_log_work"] == ""
    assert p.history_words([], OFF) == "History"


def test_more_in_its_work_when_not_counted(env, monkeypatch):
    o: Outage = env[3]
    monkeypatch.setattr(detail, "WORK_COUNTED", False)
    assert pages_of(env).history_log(o.outage, OFF)[1] == "History · more in its work"


def test_said_count_counts_what_the_history_shows(env):
    """``Stories.said_count`` counts without telling the story: the same number of updates as ``history`` keeps, for
    every task of the sample and the outage."""
    p = pages_of(env)
    s, m = p.stories, p.m
    assert isinstance(s, Stories)
    for x in m.tasks:
        assert s.said_count(x) == sum(1 for e in history(s.story(x)) if e.kind == "update"), x
