"""Release 5.202 without Qt (the design workspace's notes history plan, decisions 897 to 900): which task is a task's
project in the workspace (``workspace.project_of``), the choices of the switch over its middle and the one kept, and All
notes with the acting task's own blocks under a soft edge, By topic, By meeting and By day. ``test_project_notes_ui.py``
has the workspace itself. Over the workspace's made-up work (``workspace_example``). Since release 5.266 (release K) also
``docrepo.project_notes``, a project's notes: its missing stock headings and its Meetings heading's meetings. Made up."""
from __future__ import annotations

from datetime import datetime
from html.parser import HTMLParser

import pytest

from docrepo import colours, detail, meeting_rows, project_notes, tasks
from docrepo import workspace as ws
from docrepo.captures import read_content
from docrepo.detail import PageState, Pages
from docrepo.model import Model
from docrepo.save import CaptureDraft, NewTaskFields, add_quick_task, save_capture
from docrepo.stock_headings import StockHeading
from notes_example import SETTINGS
from notes_example import build as notes_build
from workspace_example import AT, Work, make

TODAY = AT.date()


@pytest.fixture
def work(sample_root) -> Work:
    return make(*sample_root)


def pages_of(sample_root, quiet: bool = True) -> Pages:
    conn, root, _fs = sample_root
    m = Model(conn)
    return Pages(m, TODAY, lambda cid: (read_content(root, m.captures[cid]) or "") if cid in m.captures else "", SETTINGS.me, conn,
                 hints=False, quiet=quiet)


class EdgeWords(HTMLParser):
    """The words of All notes' HTML inside the soft edge's tables, and the words outside them."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.tables: list[bool] = []  # each open table: whether it's an edge
        self.inside: list[str] = []
        self.outside: list[str] = []
        self.feed(html)

    def handle_starttag(self, tag, attrs) -> None:
        if tag == "table":
            self.tables.append(False)
        elif tag == "td" and dict(attrs).get("class") == detail.OWN_EDGE and self.tables:
            self.tables[-1] = True

    def handle_endtag(self, tag) -> None:
        if tag == "table" and self.tables:
            self.tables.pop()

    def handle_data(self, data) -> None:
        (self.inside if any(self.tables) else self.outside).append(data)

    def edged(self, words: str) -> bool:
        return words in " ".join(self.inside)

    def bare(self, words: str) -> bool:
        return words in " ".join(self.outside)


# ---- which task is the project (decision 898) ----
def test_the_project_is_the_first_chains_root(sample_root, work):
    m = Model(sample_root[0])
    assert ws.project_of(m, work.crane) == work.project
    assert ws.project_of(m, work.rig) == work.project  # under two parents: its first chain, as the rows take it
    assert ws.project_of(m, work.survey) == work.project
    assert ws.project_of(m, work.project) == work.project  # a task with no parent is its own project
    assert ws.project_of(m, work.outage) == work.outage


def test_a_collection_at_the_root_is_passed_over(sample_root):
    conn, root, fs = sample_root
    quick = add_quick_task(conn, root, fs, SETTINGS, "Order the spare gaskets", AT).created_task
    shelf = tasks.create_task(conn, SETTINGS, title="Reference shelf", at=AT, created_by="test", collection=True)
    pump = tasks.create_task(conn, SETTINGS, title="Pump P-204A overhaul", at=AT, created_by="test", parents=[shelf])
    seals = tasks.create_task(conn, SETTINGS, title="Seal kit for P-204A", at=AT, created_by="test", parents=[pump])
    m = Model(conn)
    assert m.task(m.parents_of(quick)[0]).collection  # under the built-in Quick tasks
    assert ws.project_of(m, quick) == quick  # a quick task's project is itself, not Quick tasks
    # Since release 5.220 (decision 974) the project is the one marked: until the pump is, the seals are in none.
    assert ws.project_of(m, seals) == seals and ws.project_of(m, pump) == pump
    tasks.set_project(conn, pump, True, at=AT, via="test")
    m = Model(conn)
    assert ws.project_of(m, seals) == pump == ws.project_of(m, pump)  # the project, under the collection
    assert ws.project_of(m, shelf) == shelf


# ---- the switch and what's kept (decision 900) ----
def test_all_notes_is_offered_only_where_the_project_doesnt_already_give_it(sample_root, work):
    m = Model(sample_root[0])
    assert ws.notes_modes(m, work.crane) == ["project", "all", "page"]  # Rig the east cell first is under it
    assert ws.notes_modes(m, work.project) == ["project", "page"]  # its own All notes is the project's
    assert ws.notes_modes(m, work.rig) == ["project", "page"]  # nothing under it
    assert [ws.NOTES_MODES[k] for k in ws.notes_modes(m, work.crane)] == ["Project", "All notes", "This page"]


def test_a_lone_top_level_task_has_this_page_alone(sample_root):
    conn, _root, _fs = sample_root
    lone = tasks.create_task(conn, SETTINGS, title="Order the spare gaskets", at=AT, created_by="test")
    m = Model(conn)
    assert ws.notes_modes(m, lone) == ["page"]  # its project's notes would be this one page, read only
    assert ws.notes_mode(None, ["page"]) == "page" and ws.notes_mode("project", ["page"]) == "page"


def test_a_kept_choice_holds_while_the_switch_offers_it():
    assert ws.DEFAULT_NOTES == "project"
    assert ws.notes_mode(None, ["project", "page"]) == "project"
    assert ws.notes_mode("page", ["project", "page"]) == "page"
    assert ws.notes_mode("all", ["project", "page"]) == "project"  # All notes no longer offered: the project's notes
    assert ws.notes_mode("all", ["project", "all", "page"]) == "all"


# ---- the acting task's own blocks (decision 899) ----
def test_by_topic_the_acting_tasks_own_lines_are_under_the_edge(sample_root, work):
    html, _g = pages_of(sample_root).grouped_notes(work.project, PageState(notes_acting=work.crane))
    words = EdgeWords(html)
    assert words.edged("Crane vendor's booking page") and words.edged("Use the 90 t crane")
    assert words.bare("Attendees: Priya, Tom, Mike.") and words.bare("drawings found; survey booked")  # the project's, the survey's
    assert words.bare("rig the east cell first")  # under it, but another task's page
    assert not words.edged("Attendees") and not words.edged("drawings found")


def test_by_meeting_and_by_day_too(sample_root, work):
    p = pages_of(sample_root)
    html, _g = p.grouped_notes(work.project, PageState(notes_group="meeting", notes_acting=work.crane))
    words = EdgeWords(html)
    assert words.edged("Crane vendor's booking page") and words.bare("Fan deck is worse") and not words.edged("Fan deck")
    html, _an = p.all_notes(work.project, PageState(notes_group="day", notes_weeks=0, notes_acting=work.crane))
    words = EdgeWords(html)
    assert words.edged("Crane vendor's booking page") and words.bare("Fan deck is worse") and not words.edged("Fan deck")


def test_the_edge_doesnt_lose_a_blocks_anchor_or_show_without_an_acting_task(sample_root, work):
    p = pages_of(sample_root)
    html, _g = p.grouped_notes(work.project, PageState(notes_acting=work.crane))
    edge = html.index(f'class="{detail.OWN_EDGE}"')
    assert f'name="block:{work.crane}:' in html[edge:]  # a double-click still finds the block's page (decision 605)
    for state in (PageState(), PageState(notes_group="meeting"), PageState(notes_group="day", notes_weeks=0)):
        html = p.grouped_notes(work.project, state)[0] if state.notes_group != "day" else p.all_notes(work.project, state)[0]
        assert detail.OWN_EDGE not in html  # the task page's All notes marks nothing
    html, _g = pages_of(sample_root, quiet=False).grouped_notes(work.project, PageState(notes_acting=work.crane))
    assert EdgeWords(html).edged("Crane vendor's booking page")  # with Show what DocRepo added on too


def test_the_edge_is_a_token_in_both_themes():
    assert colours.LIGHT["own_edge"] != colours.DARK["own_edge"]
    assert colours.LIGHT["own_edge"] not in (colours.LIGHT["nest_bar"], colours.LIGHT["info_line"])  # not a follow-up's bar


# ---- release 5.266 (the notes tasks plan's release K: decisions 1104 to 1107): a project's notes ----
# ``docrepo.project_notes`` without Qt: the missing stock headings and where one is written, and the Meetings heading's
# meetings, over the notes example's project (``notes_example``). ``test_page_extras_ui.py`` has the editor. Made up.
STOCK = [StockHeading("Background"), StockHeading("Path forward"), StockHeading("Decisions"), StockHeading("Open questions")]


def subtask(sample_root, title: str, parent: str) -> str:
    conn, root, fs = sample_root
    return save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=title, task=parent, types={"new_task"},
                                                             new_task=NewTaskFields(title=title)), datetime(2026, 11, 4, 8, 0)).created_task


def test_the_missing_stock_headings_in_settings_order():
    assert [h.name for h in project_notes.missing_stock(["Some words", "## Background"], STOCK)] == [
        "Background", "Path forward", "Decisions", "Open questions"]  # a level 2 Background isn't the stock one
    lines = ["# open QUESTIONS", "who signs?", "#  Background ", "why"]
    assert [h.name for h in project_notes.missing_stock(lines, STOCK)] == ["Path forward", "Decisions"]
    assert project_notes.missing_stock(lines, SETTINGS) == [h for h in SETTINGS.stock() if h.name in ("Path forward", "Decisions")]
    assert project_notes.missing_stock(["# Background", "# Path forward", "# Decisions", "# Open questions"], STOCK) == []
    assert project_notes.missing_stock(["# Background"], []) == []  # an emptied list: nothing missing


def test_a_stock_heading_goes_before_a_later_one_after_an_earlier_ones_section_or_at_the_top():
    decisions = STOCK[2]
    lines = ["Kickoff words", "# Background", "why", "## Detail", "more", "# Pumps", "p", "# Open questions", "who?"]
    assert project_notes.stock_place(lines, STOCK, decisions) == 7  # before Open questions, which comes after it
    assert project_notes.stock_place(lines[:7], STOCK, decisions) == 5  # after Background's section, before the next topic
    assert project_notes.stock_place(["# Background", "why", "", ""], STOCK, decisions) == 2  # at the end, not after empty lines
    assert project_notes.stock_place(["Words", "# Pumps"], STOCK, decisions) == 0  # none there: the top
    assert project_notes.stock_place(lines, STOCK, StockHeading("Not stock")) == 0
    assert project_notes.stock_place(["Words", "# Decisions", "d", "# Open questions"], STOCK, STOCK[0]) == 1  # first in
    # Settings' order: before the first one there, under the page's opening words


def test_a_projects_meetings_newest_first_with_their_names_and_homes(sample_root):
    conn, root, fs = sample_root
    ex = notes_build(conn, root, fs)
    sub = subtask(sample_root, "Fan deck works", ex.project)
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Deck walkdown.", task=sub, meeting=True,
                                                        meeting_name="Deck walkdown 12 Nov"), datetime(2026, 11, 12, 9, 0))
    found = project_notes.meetings(Model(conn), ex.project)
    assert [(x.day, x.name, x.home) for x in found] == [
        ("2026-11-12", "Deck walkdown", "Fan deck works"),  # its day out of its name, its home task named
        ("2026-11-10", "Cooling tower weekly", ""),  # the project's own: no home
        ("2026-11-03", "Cooling tower kickoff", ""),
    ]
    assert found[0].home_id == sub and found[1].meeting == ex.weekly and found[1].row.meeting == ex.weekly
    assert project_notes.last_day(found) == "2026-11-12" and project_notes.last_day([]) == ""
    assert project_notes.meetings(Model(conn), "T999999") == []


def test_a_regular_meeting_is_left_out_where_the_times_it_met_are_listed(sample_root):
    conn, root, fs = sample_root
    ex = notes_build(conn, root, fs)
    series = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Pump sync", task=ex.project, types={"new_task"},
                                                                 new_task=NewTaskFields(title="Pump sync", meeting=True, recurrence="Weekly",
                                                                                        start="2026-11-06")),
                          datetime(2026, 11, 2, 8, 0)).created_task
    met = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Pump 1's seal runs cool.", task=series, meeting=True),
                       datetime(2026, 11, 6, 10, 0)).meeting
    m = Model(conn)
    assert series in {r.meeting for r in meeting_rows.rows(m, ex.project)}  # the task page's section lists it
    ids = [x.meeting for x in project_notes.meetings(m, ex.project)]
    assert met in ids and series not in ids


def test_inner_projects_follow_the_switch(sample_root):
    conn, root, fs = sample_root
    ex = notes_build(conn, root, fs)
    inner = subtask(sample_root, "Basin repair", ex.project)
    conn.execute("UPDATE tasks SET project = 1 WHERE id = ?", (inner,))
    walk = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Basin is dry.", task=inner, meeting=True, meeting_name="Basin walk"),
                        datetime(2026, 11, 12, 9, 0)).meeting
    m = Model(conn)
    assert walk not in [x.meeting for x in project_notes.meetings(m, ex.project)]  # Include inner projects off
    assert walk in [x.meeting for x in project_notes.meetings(m, ex.project, stop_at_projects=False)]


def test_the_list_is_read_once_per_model(sample_root, monkeypatch):
    conn, root, fs = sample_root
    ex = notes_build(conn, root, fs)
    m = Model(conn)
    calls = []
    real = meeting_rows.rows
    monkeypatch.setattr(meeting_rows, "rows", lambda *a: calls.append(a) or real(*a))
    first = project_notes.meetings(m, ex.project)
    assert project_notes.meetings(m, ex.project) is first and len(calls) == 1
    project_notes.meetings(m, ex.project, stop_at_projects=False)
    assert len(calls) == 2  # the other switch is a list of its own
    project_notes.forget(m)
    project_notes.meetings(m, ex.project)
    assert len(calls) == 3
    project_notes.meetings(Model(conn), ex.project)
    assert len(calls) == 4  # a new model (a change saved) reads again


def test_a_typed_meetings_heading_is_matched_at_level_one_only():
    assert project_notes.is_meetings(1, "meetings ") and project_notes.is_meetings(1, "MEETINGS")
    assert not project_notes.is_meetings(2, "Meetings") and not project_notes.is_meetings(1, "Meetings notes")


def test_the_write_line_names_its_task_and_writes_at_the_end_of_its_page():
    """Release 5.269 (the design workspace's notes-tasks-plan.md, release M, CW10: decision 1309): the write line, with
    K's Add a heading line's look (the small size, the third grey) and the pencil; its link writes at the page's end."""
    html = detail.write_line_html("T000024", "Seal inventory <P-204A & B>")
    assert 'href="notesgo:T000024:end"' in html and 'src="lk:edit"' in html and 'class="rel"' in html
    assert "Write in Seal inventory &lt;P-204A &amp; B&gt;&#x27;s notes" in html
    assert "<P-204A" not in html  # the title is escaped
