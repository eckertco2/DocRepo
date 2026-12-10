"""Rename topic… without Qt (release 5.260; the design workspace's notes topics plan, decision 718, pitfall P12): a By topic
outline's anchor read back as its topic, every heading of that topic on the pages All notes reads, and the rename, saved as
the owner's edits with Undo. Over the made-up cooling tower project with its topic headings (``topics_example``): Fill
media order's "Vendors" (drift typed before the heading list) beside its "Vendor" and "vendor "."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import edits, notes_page, topic_rename, topics
from docrepo.model import Model
from notes_example import build
from topics_example import give_topics

NOW = datetime(2026, 11, 17, 9, 0)
AT = datetime(2026, 11, 17, 9, 30)


@pytest.fixture
def setup(sample_root):
    conn, root, fs = sample_root
    ex = build(conn, root, fs)
    give_topics(conn, ex, NOW)
    return conn, root, fs, ex


def anchor_of(m: Model, task_id: str, words: str, band: str | None = None) -> str:
    """The outline anchor of the topic with these words in All notes By topic (in ``band``, else the first band with it)."""
    for b in topics.by_topic(m, task_id).bands:
        if band is not None and b.task != band:
            continue
        for n, (t, _level) in enumerate(b.ordered()):
            if t.words == words:
                return topics.topic_anchor(b.task, n)
    raise AssertionError(words)


def test_an_outline_anchor_is_read_back_as_its_topic(setup):
    conn, _root, _fs, ex = setup
    m = Model(conn)
    g = topics.by_topic(m, ex.project)
    topic, level = topic_rename.topic_at(g, anchor_of(m, ex.project, "Vendors", ex.fill))
    assert topic.key == ("vendors",) and level == 1
    topic, level = topic_rename.topic_at(g, anchor_of(m, ex.project, "Lead time", ex.fill))
    assert topic.key == ("vendor", "lead time") and level == 2
    # Anything else, or a topic no longer there, is none.
    for anchor in ("band:" + ex.fill, f"occ:{ex.fill}:0", f"topic:{ex.fill}:99", f"topic:{ex.fill}:x", "topic:T999999:0", ""):
        assert topic_rename.topic_at(g, anchor) is None


def test_every_heading_of_a_topic_on_the_pages_in_scope_by_its_path(setup):
    conn, _root, _fs, ex = setup
    m = Model(conn)
    scope = topic_rename.scope(m, ex.project)
    assert ex.project in scope and ex.kickoff in scope and ex.weekly in scope and ex.fill in scope  # the meetings' pages too
    # "Vendor" and "vendor " are one topic, case and spacing aside; "Vendors" isn't among them.
    found = topic_rename.headings(m, scope, ("vendor",))
    assert [(f.page, f.level, f.words) for f in found] == [(ex.fill, 1, "Vendor"), (ex.fill, 1, "vendor")]
    fill = m.pages[ex.fill].split("\n")
    assert [fill[f.line] for f in found] == ["# Vendor", "# vendor "]
    assert [f.day.isoformat() for f in found] == ["2026-11-10", "2026-11-12"]
    # A topic is its path (P4): Schedule's Tie-in only under Schedule, on the weekly's page; Schedule on both meetings'.
    assert [(f.page, f.words) for f in topic_rename.headings(m, scope, ("schedule",))] == [(ex.kickoff, "Schedule"), (ex.weekly, "Schedule")]
    assert [(f.page, f.path) for f in topic_rename.headings(m, scope, ("schedule", "tie-in"))] == [(ex.weekly, ("Schedule", "Tie-in"))]
    assert topic_rename.headings(m, scope, ("tie-in",)) == []
    # A task's own scope: Fill media order alone reads only its page.
    assert {f.page for f in topic_rename.headings(m, topic_rename.scope(m, ex.fill), ("schedule",))} == set()


def test_the_drift_renamed_merges_with_the_topic_and_each_page_keeps_the_rest(setup):
    conn, root, fs, ex = setup
    m = Model(conn)
    before = {t: m.pages[t] for t in topic_rename.scope(m, ex.project)}
    found = topic_rename.headings(m, topic_rename.scope(m, ex.project), ("vendors",))
    out, undo = topic_rename.rename(conn, root, fs, found, "Vendor", AT)
    assert out.message == "Renamed 1 heading on Fill media order's notes to Vendor." and not out.problems
    after = notes_page.get(conn, ex.fill)
    old, new = before[ex.fill].split("\n"), after.split("\n")
    assert [i for i, (a, b) in enumerate(zip(old, new)) if a != b] == [found[0].line] and len(old) == len(new)
    assert new[found[0].line] == "# Vendor"
    assert undo == [(ex.fill, before[ex.fill], after)]
    m = Model(conn)
    assert all(m.pages[t] == before[t] for t in before if t != ex.fill)  # no other page touched
    # By topic now has one Vendor topic on Fill media order, with Vendors' runs in it.
    band = next(b for b in topics.by_topic(m, ex.project).bands if b.task == ex.fill)
    assert [t.key for t, _lv in band.ordered()][:1] == [("vendor",)] and ("vendors",) not in {t.key for t in band.topics}
    vendor = next(t for t in band.topics if t.key == ("vendor",))
    assert [r.lines[0].text for r in vendor.runs] == ["Ask Tyler for quotes from two vendors."]  # Vendors' run, now Vendor's
    # Undo puts the page back while it's still as the rename left it.
    back = edits.undo_tidy_notes(conn, root, fs, undo, AT)
    assert back.message == "Set back: 1 page as it was." and notes_page.get(conn, ex.fill) == before[ex.fill]


def test_a_topic_under_another_renamed_at_its_own_level_on_every_page(setup):
    conn, root, fs, ex = setup
    m = Model(conn)
    found = topic_rename.headings(m, topic_rename.scope(m, ex.project), ("vendor", "lead time"))
    assert len(found) == 2
    out, undo = topic_rename.rename(conn, root, fs, found, "  Lead  time to site ", AT)
    page = notes_page.get(conn, ex.fill).split("\n")
    assert [page[f.line] for f in found] == ["## Lead time to site", "## Lead time to site"]  # its spacing made one
    assert out.message == "Renamed 2 headings on Fill media order's notes to Lead time to site." and len(undo) == 1
    # Renamed across pages: Schedule on both meetings' pages.
    m = Model(conn)
    found = topic_rename.headings(m, topic_rename.scope(m, ex.project), ("schedule",))
    out, undo = topic_rename.rename(conn, root, fs, found, "Timeline", AT)
    assert out.message == "Renamed 2 headings on 2 pages to Timeline." and {u[0] for u in undo} == {ex.kickoff, ex.weekly}
    assert "# Timeline\n## Tie-in" in notes_page.get(conn, ex.weekly)
    m = Model(conn)
    assert [f.path for f in topic_rename.headings(m, topic_rename.scope(m, ex.project), ("timeline", "tie-in"))] == [("Timeline", "Tie-in")]


def test_words_that_could_read_as_marks_are_kept_as_typed(setup):
    conn, root, fs, ex = setup
    m = Model(conn)
    found = topic_rename.headings(m, topic_rename.scope(m, ex.project), ("budget",))
    topic_rename.rename(conn, root, fs, found, "Budget *draft* <410k>", AT)
    m = Model(conn)
    assert [h.words for h in topics.sections(m.pages[ex.kickoff]) if h.level == 1][-1] == "Budget *draft* <410k>"


def test_a_heading_already_so_or_changed_since_is_left_and_bad_words_refused(setup):
    conn, root, fs, ex = setup
    m = Model(conn)
    found = topic_rename.headings(m, topic_rename.scope(m, ex.project), ("vendor",))
    # "Vendor" has those words already; "vendor " gets them.
    page, n = topic_rename.renamed(m.pages[ex.fill], found, "Vendor")
    assert n == 1 and page.split("\n")[found[1].line] == "# Vendor"
    # A line that's no longer that heading (the page changed since it was listed) is left as it is.
    lines = m.pages[ex.fill].split("\n")
    lines[found[0].line] = "# Suppliers"
    page, n = topic_rename.renamed("\n".join(lines), found[:1], "Vendor")
    assert n == 0 and page.split("\n")[found[0].line] == "# Suppliers"
    out, undo = topic_rename.rename(conn, root, fs, found[:1], "Vendor", AT)
    assert undo == [] and out.message.startswith("Nothing changed")
    # Words a topic can't have: none, or a day's, which would read as a day heading.
    assert topic_rename.problem("  ") == "Type the topic's new words."
    assert "day heading" in topic_rename.problem("Tue 10 Nov 2026")
    assert topic_rename.problem("Vendor") == ""
    with pytest.raises(edits.EditError):
        topic_rename.rename(conn, root, fs, found, "Thu 12 Nov 2026", AT)
    assert notes_page.get(conn, ex.fill) == m.pages[ex.fill]
