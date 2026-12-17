"""Activity with No grouping (release 5.273, the design workspace's ``docs/mods/activity-flat-plan.md``, decisions 1342 to
1346): the rows newest first, one row for one thing, where each is, What's Captures, and Copy as Markdown, on the made-up
sample. No Qt here; the view is ``test_activity_flat_ui.py``'s."""
from __future__ import annotations

from datetime import date

import pytest

from docrepo import activity, db
from docrepo.activity import Activity, Filter, window
from docrepo.model import Model
from docrepo.sample import load_sample

TODAY = date(2026, 10, 8)  # a Thursday
WEEK = window("week", TODAY)
INSTALLATION, RIGGING, VERIFICATION, HOLIDAY = "T000008", "T000012", "T000002", "T000016"


@pytest.fixture
def conn():
    c = db.connect_memory()
    load_sample(c)
    yield c
    c.close()


def on_two(conn) -> None:
    """A note on Installation, filed on Rigging plan too, and the installation procedure on both."""
    conn.execute("UPDATE captures SET task = ?, filed_to = ?, filed = '2026-10-08 12:00:00' WHERE id = 'C000022'", (INSTALLATION, RIGGING))
    conn.execute("UPDATE captures SET filed_to = ? WHERE id = 'C000005'", (RIGGING,))


def this_week(conn) -> tuple[Activity, list[activity.Line]]:
    a = Activity(Model(conn), TODAY)
    return a, a.lines(*WEEK)


def test_the_choices():
    """Decisions 1342 and 1345: No grouping first in Group by, Captures first in What; Group by project stays the default."""
    assert activity.GROUPS[0] == ("none", "No grouping") and activity.GROUPS[1][0] == "top"
    assert activity.KINDS[0] == ("capture", "Captures")


def test_rows_newest_first_and_one_row_for_a_note_on_two_tasks(conn):
    """Decisions 1343 and 1344."""
    on_two(conn)
    a, lines = this_week(conn)
    rows = a.rows(lines)
    assert [r.line.at for r in rows] == sorted((r.line.at for r in rows), reverse=True)
    assert rows[0].line.key == lines[-1].key  # the newest line first
    note = next(r for r in rows if r.line.open == ("capture", "C000022"))
    assert note.keys == ["c:C000022:T000008", "c:C000022:T000012"] and note.places == ["Installation", "Rigging plan"]
    assert note.where == "Installation, Rigging plan" and note.facts == ["Filed here on 8 Oct"]
    assert sum(len(r.lines) for r in rows) == len(lines)  # every line in a row, once
    assert len({k for r in rows for k in r.keys}) == len(lines)


def test_a_version_on_two_tasks_is_one_row_and_a_new_task_with_its_update_two(conn):
    on_two(conn)
    conn.execute("UPDATE captures SET types = 'new_task,update' WHERE id = 'C000012'")  # Rigging plan made by an update
    a, lines = this_week(conn)
    rows = a.rows(lines)
    version = next(r for r in rows if r.line.open == ("doc", "D000002"))
    assert version.keys == ["v:1:T000008", "v:1:T000012"] and version.places == ["Installation", "Rigging plan"]
    assert version.chip == "Document" and len(version.facts) == 1
    made = [r for r in rows if r.line.key.startswith("c:C000012:")]
    assert sorted(r.line.key for r in made) == ["c:C000012:new", "c:C000012:upd"]
    assert {r.chip for r in made} == {"New task", "Update"}


def test_where_each_is(conn):
    """Decision 1343: the task it's listed under; "under <parent>" for a new subtask; "Not filed yet" for a capture not
    filed yet. Its chip is "New task" with No grouping."""
    a, lines = this_week(conn)
    by = {x.key: x for x in lines}
    assert a.place(by["e:6"]) == "Rigging plan"
    rigging = by["c:C000012:new"]
    assert a.place(rigging) == "under Installation" and rigging.chip == activity.UNDER_THIS_ONE
    assert a.rows([rigging])[0].chip == "New task"
    assert a.place(by["c:C000021"]) == "Not filed yet"
    assert a.place(by["c:C000016:new"]) == ""  # a new top-level task: its words are its title
    assert a.place(by["c:C000024:T000010"]) == "Business team meeting"  # a note put only on a meeting's agenda


def test_captures_in_what(conn):
    """Decision 1345: Captures keeps every line a capture made, and drops a change made outside a capture, a notes page
    edited and a document version; the summary's counts by kind don't change."""
    m = Model(conn)
    m.page_edits.append((RIGGING, "2026-10-08", "2026-10-08 12:00:00"))
    a = Activity(m, TODAY)
    lines = a.lines(*WEEK)
    captures = [x for x in lines if a.passes(x, Filter(kinds=("capture",)))]
    assert captures and all(x.key.startswith("c:") for x in captures)
    assert {x.key for x in captures} == {x.key for x in lines if x.key.startswith("c:")}
    dropped = {x.key for x in lines} - {x.key for x in captures}
    assert {"e:5", "v:1:T000008", f"p:{RIGGING}:2026-10-08"} <= dropped
    assert all(x.kinds[0] != "capture" and x.kinds[-1] == "capture" for x in captures)
    counts = {k: sum(1 for x in lines if x.kinds[0] == k) for k, _ in activity.KINDS}
    assert counts["capture"] == 0 and sum(counts.values()) == len(lines)
    # With another kind ticked too, it's either.
    both = [x for x in lines if a.passes(x, Filter(kinds=("capture", "change")))]
    assert {x.key for x in both} == {x.key for x in captures} | {x.key for x in lines if x.kinds[0] == "change"}


def test_copy_as_markdown(conn):
    """Decision 1346: a bullet per row, newest first, with where it is in brackets."""
    on_two(conn)
    a, lines = this_week(conn)
    md = a.markdown_rows(a.rows(lines), WEEK)
    assert md.startswith("## Activity, Mon 5 Oct to today\n\n- 8 Oct 13:52, update: Ask Tom whether the monitoring plan")
    bullets = [x for x in md.splitlines() if x.startswith("- ")]
    assert bullets[-1].startswith("- 5 Oct 06:30, document: Installation procedure.docx changed (Installation, Rigging plan). Procedure rev 2")
    assert ("- 8 Oct 11:30, note: Check whether the new guard drawings need to show the area 3 lockout points (Installation, Rigging plan). "
            "Filed here on 8 Oct.") in bullets
    assert "- 5 Oct 09:10, new task: Rigging plan (under Installation). Mike Ortiz, due 14 Oct." in bullets
    assert "- 8 Oct 10:05, email: Steam trap survey quote (Not filed yet). A document: Quote 4471.pdf." in bullets
    assert len(bullets) == len(lines) - 2  # the note and the version, each on two tasks, are a bullet each
