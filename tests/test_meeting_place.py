"""Every meeting has a place (release 5.343, the design workspace's docs/mods/work-and-places-plan.md, decisions 1730 to 1741),
without Qt: which meetings have none, File under, where Save and a tile put follow-ups, Move follow-ups out of meetings, and
Discard and Bring back above a held meeting. Every name here is made up."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from docrepo import bulk, edits, kinds, meeting_place, notes_page, pages, quick, review, save, search, tasks, views
from docrepo.model import Model
from docrepo.save import CaptureDraft, NewTaskFields, save_capture
from notes_example import SETTINGS, build

AT = datetime(2026, 11, 13, 10, 0)
TODAY = AT.date()


@pytest.fixture
def ex(sample_root):
    return build(*sample_root)


def new_task(sample_root, title: str, parent: str | None = None, **fields) -> str:
    conn, root, fs = sample_root
    return save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=title, task=parent, types={"new_task"},
                                                             new_task=NewTaskFields(title=title, **fields)), datetime(2026, 11, 2, 8, 0)).created_task


def meeting(sample_root, title: str, parent: str | None = None, day: str | None = "2026-11-10", **fields) -> str:
    return new_task(sample_root, title, parent, meeting=True, due=day, **fields)


def notes(sample_root, task: str | None, text: str, name: str = "", at: datetime = AT, **fields):
    conn, root, fs = sample_root
    return save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=text, task=task, meeting=True, meeting_name=name, **fields), at)


def made(conn, r) -> dict[str, str]:
    m = Model(conn)
    return {m.tasks[m.captures[c].created_task].title: m.captures[c].created_task for c in r.items if m.captures[c].created_task}


def titles(m: Model, ids) -> list[str]:
    return [m.task(x).title for x in ids]


def parents(conn, task_id: str) -> list[str]:
    m = Model(conn)
    return titles(m, m.parents_of(task_id))


def unfiled(conn) -> list[str]:
    return [t.title for t in Model(conn).unfiled_meetings()]


def put(conn, task_id: str, over: list[str]) -> None:
    tasks.set_parents(conn, task_id, over, at=datetime(2026, 11, 11, 9, 0), via="test")


def discard(sample_root, task_id: str, at: datetime = AT):
    conn, root, fs = sample_root
    return edits.discard_task(conn, root, fs, SETTINGS, task_id, "Made by mistake", at)


def bring_back(sample_root, task_id: str, at: datetime = AT):
    conn, root, fs = sample_root
    return edits.bring_back_task(conn, root, fs, SETTINGS, task_id, at)


# ---- decision 1730: a meeting without a place ----
def test_which_meetings_have_no_place(sample_root, ex):
    conn = sample_root[0]
    collection = new_task(sample_root, "Vendors")
    conn.execute("UPDATE tasks SET collection = 1 WHERE id = ?", (collection,))
    held, coming = meeting(sample_root, "Vendor call"), meeting(sample_root, "Crane briefing", day="2026-11-20")
    undated = meeting(sample_root, "Tool store tour", day=None)
    series = new_task(sample_root, "Plant operations meeting", meeting=True, recurrence="Weekly")
    occurrence = notes(sample_root, series, "Nothing much").meeting
    placed, in_collection = meeting(sample_root, "Fan stack check-in", ex.project), meeting(sample_root, "Supplier day", collection)
    closed, gone = meeting(sample_root, "Old call"), meeting(sample_root, "Wrong call")
    conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-11-12' WHERE id = ?", (closed,))
    discard(sample_root, gone)
    m = Model(conn)
    assert {x for x in m.tasks if kinds.placeless(m, m.task(x))} == {held, coming, undated}
    assert not {series, occurrence, placed, in_collection, closed, gone, ex.project} & {t.id for t in m.unfiled_meetings()}
    assert unfiled(conn) == ["Crane briefing", "Vendor call", "Tool store tour"]  # newest day first, the one with no day last


# ---- decisions 1731 and 1734: listed and counted ----
def test_the_counts_the_review_and_contents_agree(sample_root, ex):
    conn, root, fs = sample_root
    m = Model(conn)
    before = views.view_counts(m, TODAY, "P001")["unfiled"]
    pages.write_pages(m, root, fs, TODAY, AT)
    assert f"## Unfiled ({before})" in (root / "Contents.md").read_text("utf-8") and meeting_place.HEAD not in (root / "Contents.md").read_text("utf-8")
    call = meeting(sample_root, "Vendor call")
    m = Model(conn)
    assert views.view_counts(m, TODAY, "P001")["unfiled"] == before + 1 == review.counts(m, TODAY, "P001", 4, 21)["unfiled"]
    pages.write_pages(m, root, fs, TODAY, AT)
    text = (root / "Contents.md").read_text("utf-8")
    assert f"## Unfiled ({before + 1})\n\n### {meeting_place.HEAD}\n\n- " in text
    assert "Vendor call" in text.split(meeting_place.HEAD)[1].split("### Captures")[0] and call in text
    assert "Vendor call" not in (root / "Views" / "Unfiled emails.md").read_text("utf-8")  # not the sorter's


# ---- decisions 1732 and 1733: File under ----
def test_file_under_takes_the_follow_ups_that_wait_and_undo_puts_them_back(sample_root, ex):
    conn, root, fs = sample_root
    r = notes(sample_root, None, "- Order the spare impeller @Tyler\n- Rigging plan @Tom\n- Crane survey @Mike\n- Book the hoist @Tom", name="Vendor call")
    kids = made(conn, r)
    hand = new_task(sample_root, "Agenda for the next call", r.meeting)  # the owner's own, under the meeting
    put(conn, kids["Rigging plan"], [r.meeting])       # as an older meeting holds it
    put(conn, kids["Crane survey"], [ex.fill])         # put under other work by hand
    waiting = quick.parent_id(conn)
    put(conn, kids["Book the hoist"], [waiting, ex.crane])  # under Quick tasks and other work: placed
    links = {x: tasks.parent_links(conn, x) for x in [r.meeting, hand, *kids.values()]}
    out = meeting_place.file_under(conn, root, fs, r.meeting, ex.project, AT)
    assert out.message == "Filed Vendor call under Cooling tower 2 rebuild, with its 2 follow-ups." and not out.problems
    assert parents(conn, r.meeting) == parents(conn, kids["Order the spare impeller"]) == parents(conn, kids["Rigging plan"]) == ["Cooling tower 2 rebuild"]
    assert parents(conn, kids["Crane survey"]) == ["Fill media order"] and parents(conn, hand) == ["Vendor call"]
    assert parents(conn, kids["Book the hoist"]) == ["Quick tasks", "Crane for the fan lift"]
    assert unfiled(conn) == [] and "Vendor call" in (root / "Tasks" / ex.project / "Task.md").read_text("utf-8")
    back = meeting_place.undo_file(conn, root, fs, out.undo, AT)
    assert back.message == "Undone: Vendor call is where it was, with its 2 follow-ups."
    assert {x: tasks.parent_links(conn, x) for x in links} == links and unfiled(conn) == ["Vendor call"]


def test_undo_leaves_what_changed_since(sample_root, ex):
    conn, root, fs = sample_root
    r = notes(sample_root, None, "- Order the spare impeller @Tyler", name="Vendor call")
    impeller = made(conn, r)["Order the spare impeller"]
    out = meeting_place.file_under(conn, root, fs, r.meeting, ex.project, AT)
    put(conn, impeller, [ex.fill])
    back = meeting_place.undo_file(conn, root, fs, out.undo, AT)
    assert back.message == "Undone: Vendor call is where it was. Order the spare impeller changed since, so stayed."
    assert parents(conn, impeller) == ["Fill media order"] and unfiled(conn) == ["Vendor call"]


def test_what_file_under_offers(sample_root, ex):
    conn, root, fs = sample_root
    call = meeting(sample_root, "Vendor call")
    under = new_task(sample_root, "Order the bolts", call)
    series = new_task(sample_root, "Plant operations meeting", meeting=True, recurrence="Weekly")
    m = Model(conn)
    offers = {x for x in m.tasks if meeting_place.can_file_under(m, call, x)}
    assert {ex.project, ex.fill, series} <= offers and not {call, under, ex.kickoff, ex.weekly} & offers
    for target in (call, under, ex.kickoff):
        with pytest.raises(edits.EditError):
            meeting_place.file_under(conn, root, fs, call, target, AT)
    with pytest.raises(edits.EditError, match="isn't a meeting with no project or task any more"):
        meeting_place.file_under(conn, root, fs, ex.kickoff, ex.project, AT)
    assert unfiled(conn) == ["Vendor call"]


# ---- decisions 1735 and 1736: Save ----
def asked(conn, draft: CaptureDraft) -> list[tuple[str, int]]:
    return [(a.title, a.depth) for a in meeting_place.asked(Model(conn), SETTINGS, draft, TODAY)]


def test_what_save_asks_about(sample_root, ex):
    conn = sample_root[0]
    draft = lambda text, task=None, **kw: CaptureDraft(content=text, task=task, meeting=True, meeting_name="Vendor call", **kw)  # noqa: E731
    call = meeting(sample_root, "Vendor call")
    series = new_task(sample_root, "Plant operations meeting", meeting=True, recurrence="Weekly")
    two = "- Rigging plan @Tom\n  - @Mike book the crane\n- Crane survey @Mike"
    assert asked(conn, draft(two)) == asked(conn, draft(two, call)) == [("Rigging plan", 0), ("Book the crane", 1), ("Crane survey", 0)]
    assert asked(conn, draft("Nothing to do.")) == []                                          # no tasks
    named = {"#fill media order": ex.fill}
    assert asked(conn, draft("- @Priya check the dates #Fill media order", refs=named)) == []  # all with a # task
    assert asked(conn, draft("- @Priya check the dates #Fill media order\n- Rigging plan @Tom", refs=named)) == [("Rigging plan", 0)]
    assert asked(conn, draft(two, ex.project)) == asked(conn, draft(two, ex.kickoff)) == []    # a home
    assert asked(conn, draft(two, series)) == []                                               # a regular meeting
    assert asked(conn, draft(two, chain=["Vendor work"], chain_kinds=["task"], chain_fields=["{}"])) == []  # a chain is its place
    assert asked(conn, CaptureDraft(content=two)) == []                                        # not meeting notes


def test_no_answer_puts_them_in_quick_tasks(sample_root, ex):
    conn = sample_root[0]
    r = notes(sample_root, None, "- Rigging plan @Tom\n  - @Mike book the crane\n- @Priya check the dates #Fill media order", name="Vendor call",
              refs={"#fill media order": ex.fill})
    kids = made(conn, r)
    assert parents(conn, kids["Rigging plan"]) == ["Quick tasks"] and parents(conn, kids["Book the crane"]) == ["Rigging plan"]
    assert parents(conn, kids["Check the dates"]) == ["Fill media order"]
    assert Model(conn).children_of(r.meeting) == [] and unfiled(conn) == ["Vendor call"]
    assert "Its follow-ups are in Quick tasks." in r.message


def test_an_answer_files_them_and_the_meeting(sample_root, ex):
    conn = sample_root[0]
    r = notes(sample_root, None, "- Rigging plan @Tom", name="Vendor call", follow_ups_under=ex.crane, file_meeting=True)
    assert parents(conn, made(conn, r)["Rigging plan"]) == parents(conn, r.meeting) == ["Crane for the fan lift"]
    assert unfiled(conn) == [] and "Filed Vendor call under Crane for the fan lift, its follow-ups there too." in r.message


def test_an_answer_can_leave_the_meeting_unfiled(sample_root, ex):
    conn = sample_root[0]
    r = notes(sample_root, None, "- Rigging plan @Tom", name="Vendor call", follow_ups_under=ex.crane)
    assert parents(conn, made(conn, r)["Rigging plan"]) == ["Crane for the fan lift"] and unfiled(conn) == ["Vendor call"]
    assert "Its follow-ups are under Crane for the fan lift." in r.message


def test_filing_at_save_takes_the_earlier_follow_ups(sample_root, ex):
    conn = sample_root[0]
    first = notes(sample_root, None, "- Rigging plan @Tom", name="Vendor call")
    r = notes(sample_root, first.meeting, "- Crane survey @Mike", follow_ups_under=ex.project, file_meeting=True, at=datetime(2026, 11, 13, 11, 0))
    assert r.meeting == first.meeting
    assert parents(conn, made(conn, first)["Rigging plan"]) == parents(conn, made(conn, r)["Crane survey"]) == ["Cooling tower 2 rebuild"]
    assert parents(conn, r.meeting) == ["Cooling tower 2 rebuild"]


@pytest.mark.parametrize("which", ["gone", "discarded", "one-off meeting"])
def test_an_answer_that_can_t_be_kept_goes_to_quick_tasks_and_says_so(sample_root, ex, which):
    conn = sample_root[0]
    if which == "discarded":
        discard(sample_root, ex.blades)
    target = {"gone": "T999999", "discarded": ex.blades, "one-off meeting": ex.kickoff}[which]
    r = notes(sample_root, None, "- Rigging plan @Tom", name="Vendor call", follow_ups_under=target, file_meeting=True)
    assert parents(conn, made(conn, r)["Rigging plan"]) == ["Quick tasks"] and unfiled(conn) == ["Vendor call"]
    assert any("can't take the follow-ups any more" in p for p in r.problems)


def test_the_meeting_isn_t_filed_under_its_own_task(sample_root, ex):
    """An answer under the meeting itself: the follow-up goes there, and the meeting stays, rather than going round."""
    conn = sample_root[0]
    call = meeting(sample_root, "Vendor call")
    under = new_task(sample_root, "Order the bolts", call)
    r = notes(sample_root, call, "- Rigging plan @Tom", follow_ups_under=under, file_meeting=True)
    assert parents(conn, made(conn, r)["Rigging plan"]) == ["Order the bolts"] and unfiled(conn) == ["Vendor call"]


# ---- decision 1737: a tile ----
def test_a_tile_on_its_notes_page_goes_in_quick_tasks_and_is_filed_with_it(sample_root, ex):
    conn, root, fs = sample_root
    call = meeting(sample_root, "Vendor call")
    out = edits.make_tiles(conn, root, fs, SETTINGS, call, [("Rigging plan", None), ("Book the crane", 0)], AT)
    plan, crane = out.undo
    assert out.message == "2 tasks made, 1 in Quick tasks"
    assert parents(conn, plan) == ["Quick tasks"] and parents(conn, crane) == ["Rigging plan"]
    placed = edits.make_tiles(conn, root, fs, SETTINGS, ex.kickoff, [("Crane survey", None)], AT)
    assert placed.message == "Crane survey is now a task" and parents(conn, placed.undo[0]) == ["Cooling tower 2 rebuild"]


# ---- decisions 1738 and 1739: Move follow-ups out of meetings ----
def test_what_the_list_has_and_where_each_goes(sample_root, ex):
    conn, root, fs = sample_root
    r = notes(sample_root, None, "- Rigging plan @Tom\n- Crane survey @Mike", name="Vendor call")
    kids = made(conn, r)
    put(conn, kids["Rigging plan"], [r.meeting])
    put(conn, kids["Crane survey"], [r.meeting, ex.fill])  # under other work already
    hand = new_task(sample_root, "Order the bolts", ex.kickoff)
    series = new_task(sample_root, "Plant operations meeting", ex.project, meeting=True, recurrence="Weekly")
    standing = new_task(sample_root, "Update the board", series)  # under a regular meeting: an item, not listed
    time = notes(sample_root, series, "Nothing much").meeting
    on_time = new_task(sample_root, "Print the plan", time)
    m = Model(conn)
    moves = {mv.task: mv for mv in edits.follow_ups_to_tidy(m, edits.meetings_in(m, None))}
    assert standing not in moves and r.meeting not in moves
    plan, survey = moves[kids["Rigging plan"]], moves[kids["Crane survey"]]
    assert plan.quick and not plan.ticked and not plan.by_hand and plan.parents == []
    assert survey.parents == [ex.fill] and survey.ticked and not survey.quick
    assert moves[hand].by_hand and not moves[hand].ticked and moves[hand].parents == [ex.project]
    assert moves[on_time].by_hand and moves[on_time].parents == [ex.project]
    picked = plan.under(ex.crane)
    assert picked.parents == [ex.crane] and not picked.quick and picked.under(ex.fill).parents == [ex.fill]
    out, undo = edits.tidy_follow_ups(conn, root, fs, [picked, survey, moves[hand]], AT, SETTINGS)
    assert out.message == "Moved 3 tasks out of 2 meetings."
    assert parents(conn, kids["Rigging plan"]) == ["Crane for the fan lift"] and parents(conn, kids["Crane survey"]) == ["Fill media order"]
    assert parents(conn, hand) == ["Cooling tower 2 rebuild"]
    edits.undo_tidy(conn, root, fs, undo, AT)
    assert parents(conn, kids["Rigging plan"]) == ["Vendor call"] and parents(conn, hand) == ["Cooling tower kickoff"]


def test_one_moved_with_nowhere_to_go_is_in_quick_tasks(sample_root):
    conn, root, fs = sample_root
    call = meeting(sample_root, "Vendor call")
    hand = new_task(sample_root, "Order the bolts", call)
    m = Model(conn)
    out, _undo = edits.tidy_follow_ups(conn, root, fs, edits.follow_ups_to_tidy(m, [call]), AT, SETTINGS)
    assert out.message == "Moved 1 task out of Vendor call." and parents(conn, hand) == ["Quick tasks"]


# ---- decision 1740: Discard above a held meeting, and Bring back ----
def test_a_task_with_only_held_meetings_can_be_discarded_and_brought_back(sample_root):
    conn, root, _fs = sample_root
    job = new_task(sample_root, "Crane survey")
    calls = [meeting(sample_root, "Vendor call", job), meeting(sample_root, "Site walk", job, day="2026-11-12")]
    m = Model(conn)
    assert edits.discard_problem(m, job, today=TODAY) == ""
    words = meeting_place.discard_words(m, job, TODAY)
    assert words.startswith("2 meetings under it were held and stay, listed in Unfiled") and words.endswith("\n  Site walk\n  Vendor call")
    out = discard(sample_root, job)
    assert "Its 2 meetings are in Unfiled now." in out.message
    assert unfiled(conn) == ["Site walk", "Vendor call"] and not Model(conn).task(calls[0]).discarded
    assert "Vendor call" in (root / "Contents.md").read_text("utf-8").split(meeting_place.HEAD)[1]
    back = bring_back(sample_root, job)
    assert back.message == "Brought back Crane survey, with its 2 meetings under it again."
    assert unfiled(conn) == [] and parents(conn, calls[0]) == ["Crane survey"]


def test_a_meeting_filed_since_stays_where_it_was_filed(sample_root, ex):
    conn, root, fs = sample_root
    job = new_task(sample_root, "Crane survey")
    call, walk = meeting(sample_root, "Vendor call", job), meeting(sample_root, "Site walk", job)
    discard(sample_root, job)
    filed = meeting_place.file_under(conn, root, fs, call, ex.project, AT)
    assert bring_back(sample_root, job).message == "Brought back Crane survey, with Site walk under it again."
    assert parents(conn, call) == ["Cooling tower 2 rebuild"] and parents(conn, walk) == ["Crane survey"]
    meeting_place.undo_file(conn, root, fs, filed.undo, AT)
    assert parents(conn, call) == ["Crane survey"]


def test_undo_of_a_filing_while_its_old_task_is_discarded(sample_root, ex):
    conn, root, fs = sample_root
    job = new_task(sample_root, "Crane survey")
    call = meeting(sample_root, "Vendor call", job)
    discard(sample_root, job)
    filed = meeting_place.file_under(conn, root, fs, call, ex.project, AT)
    meeting_place.undo_file(conn, root, fs, filed.undo, AT)
    assert unfiled(conn) == ["Vendor call"]
    bring_back(sample_root, job)
    assert parents(conn, call) == ["Crane survey"]


@pytest.mark.parametrize("what", ["coming", "both", "regular", "with a task", "today", "undated", "task under the meeting"])
def test_what_still_stops_a_discard(sample_root, what):
    conn = sample_root[0]
    job = new_task(sample_root, "Crane survey")
    if what in ("both", "with a task", "task under the meeting"):
        call = meeting(sample_root, "Vendor call", job)
    if what in ("coming", "both"):
        meeting(sample_root, "Crane briefing", job, day="2026-11-20")
    if what == "today":
        meeting(sample_root, "Crane briefing", job, day="2026-11-13")
    if what == "undated":
        meeting(sample_root, "Crane briefing", job, day=None)
    if what == "regular":
        new_task(sample_root, "Crane weekly", job, meeting=True, recurrence="Weekly")
    if what == "with a task":
        new_task(sample_root, "Order the bolts", job)
    if what == "task under the meeting":
        new_task(sample_root, "Order the bolts", call)
    with pytest.raises(edits.EditError) as stopped:
        discard(sample_root, job)
    said = str(stopped.value)
    if what in ("coming", "both", "today", "undated"):
        assert said.startswith("Crane survey has a meeting not held yet: Crane briefing.")
    elif what == "task under the meeting":
        assert said.startswith("Vendor call, a meeting under Crane survey, has tasks under it.")
    else:
        assert "has subtasks" in said
    assert not Model(conn).task(job).discarded


def test_a_regular_meeting_with_occurrences_still_can_t_be_discarded(sample_root):
    series = new_task(sample_root, "Plant operations meeting", meeting=True, recurrence="Weekly")
    notes(sample_root, series, "Nothing much", at=datetime(2026, 11, 3, 10, 0))
    with pytest.raises(edits.EditError, match="has subtasks"):
        discard(sample_root, series)


def test_a_discarded_held_meeting_comes_back_with_its_parent_gone(sample_root):
    conn = sample_root[0]
    job = new_task(sample_root, "Crane survey")
    call = meeting(sample_root, "Vendor call", job)
    discard(sample_root, call)
    discard(sample_root, job)
    bring_back(sample_root, call)
    assert unfiled(conn) == ["Vendor call"]


# ---- a live meeting under a discarded task, read everywhere ----
def test_every_reader_takes_a_live_meeting_under_a_discarded_task(sample_root):
    from docrepo.items import ancestor_titles

    conn, root, fs = sample_root
    top = new_task(sample_root, "Crane yard")
    job = new_task(sample_root, "Crane survey", top)
    r = notes(sample_root, job, "The hook is worn.\n- Rigging plan @Tom", name="Vendor call", at=datetime(2026, 11, 10, 10, 0))
    call, plan = r.meeting, made(conn, r)["Rigging plan"]
    put(conn, plan, [top])
    discard(sample_root, job)
    m = Model(conn)
    assert m.parents_of(call) == [] and m.children_of(job) == [] and m.discarded_above(call) == [job]
    assert m.chains_of(call) == [[call]]
    assert call not in m.descendants_of(top) and call not in m.descendants_of(job)
    assert ancestor_titles(m, call) == [] and views.full_path(m, call) == "Vendor call"
    assert call in [t.id for t in m.top_level()] and call in {t.id for t in m.unfiled_meetings()}
    assert "Crane survey" not in views.full_path(m, call)
    assert save.follow_up_place(m, call) is None and save.placed_home(conn, call) is None
    pages.write_pages(m, root, fs, TODAY, AT)
    task_md = (root / "Tasks" / call / "Task.md").read_text("utf-8")
    assert "The hook is worn" in task_md
    assert job not in task_md  # the discarded task is named nowhere as its parent
    assert "Vendor call" in (root / "Views" / "Meetings.md").read_text("utf-8")
    search.rebuild(conn, root)
    assert any("Vendor call" in str(h) or call in str(h) for h in search.search(conn, m, "hook"))
    # A second pass from another connection's Model says the same as the one carried over (release 5.302).
    assert [t.id for t in Model(conn).unfiled_meetings()] == [t.id for t in m.unfiled_meetings()]


@pytest.mark.parametrize("how", ["move", "also"])
def test_other_edits_keep_the_way_back_and_filing_ends_it(sample_root, ex, how):
    """An edit that isn't about its parents leaves the discarded one for Bring back; Edit selected's Parent files it."""
    conn = sample_root[0]
    job = new_task(sample_root, "Crane survey")
    call = meeting(sample_root, "Vendor call", job)
    discard(sample_root, job)
    with conn:
        tasks.update_task(conn, SETTINGS, call, at=AT, via="test", title="Vendor call, second try")
        tasks.set_parents(conn, call, [], at=AT, via="test")  # Edit task's Parents as it shows them: none
    assert Model(conn).discarded_above(call) == [job]
    out = bulk.run(conn, SETTINGS, [call], bulk.BulkEdit(parent=ex.project, parent_how=how), AT, "test")
    assert not out[0].problem and parents(conn, call) == ["Cooling tower 2 rebuild"] and Model(conn).discarded_above(call) == []


def test_the_day_a_meeting_is_held_by(sample_root):
    conn = sample_root[0]
    call = meeting(sample_root, "Vendor call", day="2026-11-12")
    m = Model(conn)
    assert kinds.is_held_meeting(m, m.task(call), date(2026, 11, 13)) and not kinds.is_held_meeting(m, m.task(call), date(2026, 11, 12))


# ---- the review of 5.343 ----
def test_a_meeting_moved_between_live_parents_keeps_its_way_back(sample_root, ex):
    """The Edit menu's Move from one live parent to another isn't a filing: the link to the discarded one stays."""
    conn = sample_root[0]
    job = new_task(sample_root, "Crane survey")
    call = meeting(sample_root, "Vendor call", job)
    tasks.add_parent(conn, call, ex.crane, at=AT, via="test")
    discard(sample_root, job)
    tasks.move_parent(conn, call, ex.crane, ex.fill, at=AT, via="test")
    assert parents(conn, call) == ["Fill media order"] and Model(conn).discarded_above(call) == [job]
    bring_back(sample_root, job)
    assert sorted(parents(conn, call)) == ["Crane survey", "Fill media order"]


def test_a_first_live_parent_isn_t_said_as_one_more(sample_root, ex):
    conn, root, fs = sample_root
    job = new_task(sample_root, "Crane survey")
    call = meeting(sample_root, "Vendor call", job)
    discard(sample_root, job)
    assert edits.move_task(conn, root, fs, call, None, ex.crane, AT).message == "Vendor call is under Crane for the fan lift now."
    assert edits.move_task(conn, root, fs, call, None, ex.fill, AT).message == "Vendor call is under Fill media order too."


NAMES = {"#crane for the fan lift": "T000024"}


@pytest.mark.parametrize("line", ["- **t, Fix the pump **parent, #Crane for the fan lift", "- **t, Fix the pump **parent, Crane for the fan lift",
                                  "- **t, Fix the pump\n  - **parent, Crane for the fan lift"])
def test_a_parent_named_on_a_task_is_its_place(sample_root, ex, line):
    conn = sample_root[0]
    assert ex.crane == "T000024"
    draft = CaptureDraft(content=line, meeting=True, meeting_name="Vendor call", refs=NAMES)
    assert asked(conn, draft) == []
    draft.content = line + "\n- Crane survey @Mike"
    assert asked(conn, draft) == [("Crane survey", 0)]
    kids = made(conn, notes(sample_root, None, draft.content, name="Vendor call", refs=NAMES))
    assert parents(conn, kids["Fix the pump"]) == ["Crane for the fan lift"]  # not in Quick tasks as well
    assert parents(conn, kids["Crane survey"]) == ["Quick tasks"]


def test_a_subtask_with_a_parent_of_its_own_stays_under_its_follow_up_too(sample_root, ex):
    conn = sample_root[0]
    r = notes(sample_root, None, "- Rigging plan @Tom\n  - **t, Fix the pump **parent, Crane for the fan lift", name="Vendor call")
    assert parents(conn, made(conn, r)["Fix the pump"]) == ["Rigging plan", "Crane for the fan lift"]


def test_a_parent_unticked_or_that_names_nothing_is_no_place(sample_root, ex):
    conn = sample_root[0]
    draft = CaptureDraft(content="- **t, Fix the pump **parent, Crane for the fan lift", meeting=True, meeting_name="Vendor call")
    key = next(it.key for it in save.read_draft(Model(conn), SETTINGS, draft, TODAY).items if it.kind == "param")
    draft.item_overrides = {key: {"off": True}}
    assert asked(conn, draft) == [("Fix the pump", 0)]
    assert asked(conn, CaptureDraft(content="- **t, Fix the pump **parent, No such task", meeting=True, meeting_name="Vendor call")) == [("Fix the pump", 0)]


def test_a_parent_named_for_the_meeting_is_the_meetings_place(sample_root, ex):
    conn = sample_root[0]
    text = "**parent, Crane for the fan lift\n\n- Rigging plan @Tom\n  - @Mike book the crane\n- **t, Fix the pump **parent, Fill media order"
    assert asked(conn, CaptureDraft(content=text, meeting=True, meeting_name="Vendor call")) == []
    r = notes(sample_root, None, text, name="Vendor call")
    kids = made(conn, r)
    assert parents(conn, r.meeting) == parents(conn, kids["Rigging plan"]) == ["Crane for the fan lift"] and unfiled(conn) == []
    assert parents(conn, kids["Book the crane"]) == ["Rigging plan"] and parents(conn, kids["Fix the pump"]) == ["Fill media order"]
    assert "Its follow-ups are under Crane for the fan lift." in r.message and quick.parent_id(conn) not in Model(conn).parents_of(kids["Rigging plan"])


def test_a_parent_that_is_a_meeting_with_no_place_places_nothing(sample_root, ex):
    """Named under another meeting: its place is that meeting's, and with none Save still asks."""
    conn = sample_root[0]
    meeting(sample_root, "Site walk")
    draft = lambda name: CaptureDraft(content=f"**parent, {name}\n- Rigging plan @Tom", meeting=True, meeting_name="Vendor call")  # noqa: E731
    assert asked(conn, draft("Site walk")) == [("Rigging plan", 0)] and asked(conn, draft("Cooling tower kickoff")) == []
    r = notes(sample_root, None, draft("Cooling tower kickoff").content, name="Vendor call")
    assert parents(conn, made(conn, r)["Rigging plan"]) == ["Cooling tower 2 rebuild"]
    r = notes(sample_root, None, draft("Site walk").content, name="Vendor call 2")
    assert parents(conn, made(conn, r)["Rigging plan"]) == ["Quick tasks"]


def test_a_meeting_with_a_place_keeps_its_follow_ups_there(sample_root, ex):
    r = notes(sample_root, ex.project, "- Rigging plan @Tom\n- **t, Fix the pump **parent, Crane for the fan lift", name="Vendor call")
    conn = sample_root[0]
    kids = made(conn, r)
    assert parents(conn, kids["Rigging plan"]) == ["Cooling tower 2 rebuild"] and parents(conn, kids["Fix the pump"]) == ["Crane for the fan lift"]


def test_the_discard_words_say_only_what_will_be(sample_root, ex):
    """A meeting still to come isn't "held"; one with another place, and one closed, are said for what they are."""
    conn = sample_root[0]
    job = new_task(sample_root, "Crane survey")
    call = meeting(sample_root, "Vendor call", job)
    m = Model(conn)
    coming = meeting(sample_root, "Crane briefing", job, day="2026-11-20")
    m = Model(conn)
    assert meeting_place.placeless_after(m, job, TODAY) == [call] and "Crane briefing" not in meeting_place.discard_words(m, job, TODAY)
    put(conn, coming, [])
    old = [meeting(sample_root, f"Old call {i}", job, day="2026-11-03") for i in (1, 2)]
    conn.executemany("UPDATE tasks SET state = 'Closed', closed = '2026-11-04' WHERE id = ?", [(x,) for x in old])
    both = meeting(sample_root, "Site walk", job)
    tasks.add_parent(conn, both, ex.crane, at=AT, via="test")
    words = meeting_place.discard_words(Model(conn), job, TODAY)
    assert words.startswith("One meeting under it was held and stays, listed in Unfiled until you file it.")
    assert "  Vendor call\n" in words and "2 closed meetings under it stay too, and aren't listed in Unfiled." in words
    assert words.endswith("Site walk stays under Crane for the fan lift.")
    conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-11-04' WHERE id IN (?, ?)", (call, old[0]))
    put(conn, both, [ex.crane])
    put(conn, old[1], [ex.crane])
    put(conn, old[0], [ex.crane])
    assert meeting_place.discard_words(Model(conn), job, TODAY) == "One closed meeting under it stays, and isn't listed in Unfiled. Bring back puts it back under it."


def test_a_held_occurrence_with_its_series_doesn_t_stop_a_discard(sample_root, ex):
    conn = sample_root[0]
    job = new_task(sample_root, "Crane survey")
    series = new_task(sample_root, "Plant operations meeting", meeting=True, recurrence="Weekly")
    time = notes(sample_root, series, "Nothing much", at=datetime(2026, 11, 3, 10, 0)).meeting
    new_task(sample_root, "Order the bolts", time)
    tasks.add_parent(conn, time, job, at=AT, via="test")
    m = Model(conn)
    assert edits.discard_problem(m, job, today=TODAY) == ""
    assert meeting_place.discard_words(m, job, TODAY).endswith("stays under Plant operations meeting.")
    out = discard(sample_root, job)
    assert "Unfiled" not in out.message and unfiled(conn) == [] and parents(conn, time) == ["Plant operations meeting"]
    bring_back(sample_root, job)
    assert parents(conn, time) == ["Plant operations meeting", "Crane survey"]
    with pytest.raises(edits.EditError, match="has subtasks"):  # the series itself still can't go with its times under it
        discard(sample_root, series)
    conn.execute("UPDATE tasks SET start = '2026-11-20', due = NULL, deadline = NULL WHERE id = ?", (time,))
    assert "not held yet" in edits.discard_problem(Model(conn), job, today=TODAY)


def test_the_day_a_discard_is_judged_by_can_be_given(sample_root):
    """``today_bulk.discardable`` gives it (the review's point 10): the day of the change, not the computer's."""
    job = new_task(sample_root, "Crane survey")
    meeting(sample_root, "Vendor call", job, day="2026-11-10")
    m = Model(sample_root[0])
    assert edits.discard_problem(m, job, (), date(2026, 11, 11)) == "" and "not held yet" in edits.discard_problem(m, job, (), date(2026, 11, 10))


def snapshot(conn):
    return conn.execute("SELECT id, child, parent FROM task_parents ORDER BY id").fetchall(), conn.execute("SELECT count(*) FROM status_log").fetchone()[0]


@pytest.mark.parametrize("gone", ["the meeting", "the target"])
def test_undo_of_a_filing_after_a_discard_changes_nothing(sample_root, ex, gone):
    conn, root, fs = sample_root
    job = new_task(sample_root, "Crane hire")
    r = notes(sample_root, None, "- Rigging plan @Tom", name="Vendor call")
    plan = made(conn, r)["Rigging plan"]
    put(conn, plan, [r.meeting])  # as an older meeting holds it
    conn.execute("UPDATE tasks SET start = '2026-11-10' WHERE id = ?", (r.meeting,))
    out = meeting_place.file_under(conn, root, fs, r.meeting, job, AT)
    assert parents(conn, plan) == ["Crane hire"]
    if gone == "the target":
        put(conn, plan, [ex.crane])
    discard(sample_root, r.meeting if gone == "the meeting" else job)
    before = [tuple(map(tuple, x)) if isinstance(x, list) else x for x in snapshot(conn)]
    with pytest.raises(edits.EditError, match="discarded since, so nothing was undone"):
        meeting_place.undo_file(conn, root, fs, out.undo, AT)
    assert [tuple(map(tuple, x)) if isinstance(x, list) else x for x in snapshot(conn)] == before


def test_no_undo_puts_a_task_back_under_a_discarded_one(sample_root, ex):
    """Move follow-ups' Undo and the Edit menu's: a task whose old parent was discarded since stays where it is."""
    conn, root, fs = sample_root
    call = meeting(sample_root, "Vendor call")
    bolts = new_task(sample_root, "Order the bolts", call)
    moves = [mv.under(ex.crane) for mv in meeting_place.follow_ups_to_tidy(Model(conn), [call])]
    _out, undo = meeting_place.tidy_follow_ups(conn, root, fs, moves, AT, SETTINGS)
    discard(sample_root, call)
    back = meeting_place.undo_tidy(conn, root, fs, undo, AT)
    assert parents(conn, bolts) == ["Crane for the fan lift"] and "Order the bolts changed since, so stayed." in back.message
    job = new_task(sample_root, "Crane hire")
    nuts = new_task(sample_root, "Order the nuts", job)
    had = tasks.parent_links(conn, nuts)
    tasks.move_parent(conn, nuts, job, ex.crane, at=AT, via="test")
    left = tasks.parent_links(conn, nuts)
    discard(sample_root, job)
    with pytest.raises(tasks.TaskError, match="Crane hire has been discarded since"):
        edits.undo_move(conn, root, fs, nuts, had, left, AT)
    assert parents(conn, nuts) == ["Crane for the fan lift"]


def test_a_tile_pasted_from_another_meetings_page_isn_t_taken_along(sample_root, ex):
    conn, root, fs = sample_root
    first, second = meeting(sample_root, "Vendor call"), meeting(sample_root, "Site walk")
    plan = edits.make_tiles(conn, root, fs, SETTINGS, first, [("Rigging plan", None)], AT).undo[0]
    survey = edits.make_tiles(conn, root, fs, SETTINGS, second, [("Crane survey", None)], AT).undo[0]
    lines = {x: notes_page.task_line(f"Task: {title}", x) for x, title in ((plan, "Rigging plan"), (survey, "Crane survey"))}
    edits.save_page(conn, root, fs, first, lines[plan], AT)
    edits.save_page(conn, root, fs, second, lines[plan] + "\n" + lines[survey], AT)
    m = Model(conn)
    assert meeting_place.made_by(m, second) == [survey] == meeting_place.going_with(m, second, ex.project)
    edits.save_page(conn, root, fs, second, lines[survey], AT)
    assert meeting_place.made_by(Model(conn), first) == [plan]
