"""Release 5.202 without Qt (the design workspace's notes history plan, decisions 897 to 900): which task is a task's
project in the workspace (``workspace.project_of``), the choices of the switch over its middle and the one kept, and All
notes with the acting task's own blocks under a soft edge, By topic, By meeting and By day. ``test_project_notes_ui.py``
has the workspace itself. Over the workspace's made-up work (``workspace_example``). Made up."""
from __future__ import annotations

from html.parser import HTMLParser

import pytest

from docrepo import colours, detail, tasks
from docrepo import workspace as ws
from docrepo.captures import read_content
from docrepo.detail import PageState, Pages
from docrepo.model import Model
from docrepo.save import add_quick_task
from notes_example import SETTINGS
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
