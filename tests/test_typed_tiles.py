"""Tiles you type (release 5.245, the design workspace's ``docs/mods/notes-tasks-plan.md``, release A): a tile to make as a
page keeps it, a made tile's task line at its depth, the tasks a page's tiles make and the toast's Undo, and a capture's
tiles made at Save as items. Every name here is made up."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import edits, markup, notes_page, search
from docrepo.model import Model
from docrepo.save import CaptureDraft, save_capture
from notes_example import SETTINGS, build

AT = datetime(2026, 11, 13, 10, 0)


# ---- the page's lines ----
def test_a_tile_to_make_is_an_item_line_with_its_operator_escaped():
    assert notes_page.tile_line("Book the crane") == "- \\*\\*task, Book the crane"
    assert notes_page.tile_line("Ring Tom Becker", 1) == "  - \\*\\*task, Ring Tom Becker"
    assert notes_page.tile_line("   ") == ""  # a tile with no name is an empty line
    for words, depth in (("Book the crane", 0), ("Ring **Tom** Becker", 2), ("Check the - rigging", 1)):
        assert notes_page.tile_of(notes_page.tile_line(words, depth)) == (depth, words)
    # Only as tile_line writes it: the short operator, no space, or spaces around the name stay words.
    for line in ("- \\*\\*t, Order spares", "- \\*\\*task,Order spares", "- \\*\\*task, ", "- \\*\\*task, Order spares ",
                 "- **task, Order spares", "\\*\\*task, Order spares", "   - \\*\\*task, Odd indent"):
        assert notes_page.tile_of(line) is None, line
    assert notes_page.read_line(notes_page.tile_line("Book the crane")).kind == "text"  # words to the page's reader


def test_a_made_tile_s_task_line_keeps_its_depth():
    assert notes_page.task_line("Book the crane", "T000231") == "[Book the crane](task:T000231)"
    assert notes_page.task_line("Book the crane", "T000231", 1) == "[Book the crane](task:T000231)"
    assert notes_page.task_line("Ring Tom Becker", "T000232", 2) == "  - [Ring Tom Becker](task:T000232)"
    for level, depth in ((0, 0), (1, 0), (2, 1), (3, 2)):
        assert notes_page.tile_depth(level) == depth
        assert notes_page.tile_depth(notes_page.tile_level(depth)) == depth
    x = notes_page.read_line("    - [Order the \\] spares](task:T000233)")
    assert (x.kind, x.text, x.level, x.ref) == ("task", "Order the ] spares", 3, "T000233")
    assert notes_page.write([x]) == "    - [Order the \\] spares](task:T000233)"
    # Words that would read as one are kept as words.
    assert notes_page.text_line("  - [Ring Tom](task:T000232)") == "\\  - [Ring Tom](task:T000232)"


def test_task_lines_keep_a_subtask_under_its_tile(sample_root):
    conn = sample_root[0]
    m = Model(conn)
    lines = ["- Book the crane", "  - Ring Tom Becker", "Words after"]
    out = notes_page.task_lines(lines, [("T000008", ["- Book the crane"]), ("T000017", ["  - Ring Tom Becker"])], m, AT.date())
    assert out[0].startswith("[Task: ") and out[0].endswith("(task:T000008)")
    assert out[1].startswith("  - [Task: ") and out[1].endswith("(task:T000017)")
    assert out[2] == "Words after"


def test_task_md_draws_a_tile_s_subtask_nested():
    page = "[Book the crane](task:T000231)\n  - [Ring Tom Becker](task:T000232)\nWords"
    assert notes_page.task_md(page, lambda _: None) == ["- Book the crane", "  - Ring Tom Becker", "", "Words"]


# ---- making a page's tiles ----
@pytest.fixture
def ex(sample_root):
    conn, root, fs = sample_root
    return build(conn, root, fs)


def test_tiles_on_a_task_s_page_go_under_it_and_under_each_other(sample_root):
    conn, root, fs = sample_root
    before = Model(conn)
    out = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Book the  crane", None), ("Ring Tom Becker", 0),
                                                                    ("Order spares", "T000017")], AT, before)
    a, b, c = out.undo
    m = Model(conn)
    assert out.message == "3 tasks made" and not out.problems
    assert m.tasks[a].title == "Book the crane"  # its spaces as one
    assert m.parents_of(a) == ["T000008"] and m.parents_of(b) == [a] and m.parents_of(c) == ["T000017"]
    assert {m.tasks[t].created_by for t in out.undo} == {edits.TILE_VIA}
    # The Model handed back is docs.db as it is now, without reading it again.
    assert out.model is not None
    assert {t: out.model.tasks[t].title for t in out.undo} == {t: m.tasks[t].title for t in out.undo}
    assert out.model.parents_of(b) == [a] and out.model.children_of("T000008")[-1] == a
    assert a not in before.tasks  # the one passed in is left as it was
    one = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Rig plan", None)], AT, out.model)
    assert one.message == "Rig plan is now a task"


def test_a_tile_needs_a_name_and_a_page(sample_root):
    conn, root, fs = sample_root
    with pytest.raises(edits.EditError, match="no name"):
        edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Fine", None), ("  ", None)], AT)
    assert not [t for t in Model(conn).tasks.values() if t.title == "Fine"]  # all or none
    with pytest.raises(edits.EditError):
        edits.make_tiles(conn, root, fs, SETTINGS, "T999999", [("Fine", None)], AT)


def test_tiles_on_a_meeting_s_page_go_under_its_home(sample_root, ex):
    """Decision 610: the meeting keeps the tile, its follow-ups go under the home task."""
    conn, root, fs = sample_root
    out = edits.make_tiles(conn, root, fs, SETTINGS, ex.kickoff, [("Check the anchor bolts", None), ("Ring Mike Ortiz", 0)], AT)
    m = Model(conn)
    first, second = out.undo
    assert m.parents_of(first) == [ex.project] and m.parents_of(second) == [first]
    assert m.children_of(ex.kickoff) == []


def test_undo_discards_the_tasks_and_puts_their_lines_back_as_words(sample_root):
    conn, root, fs = sample_root
    out = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Book the crane", None), ("Ring Tom [Becker]", 0)], AT)
    a, b = out.undo
    page = notes_page.get(conn, "T000008")
    page += f"\n{notes_page.task_line('Book the crane', a)}\n{notes_page.task_line('Ring Tom [Becker]', b, 2)}\nAfter"
    edits.save_page(conn, root, fs, "T000008", page, AT)
    back = edits.unmake_tiles(conn, root, fs, SETTINGS, "T000008", out.undo, datetime(2026, 11, 13, 10, 1))
    m = Model(conn)
    assert m.tasks[a].discarded and m.tasks[b].discarded  # kept, in the Discarded view
    assert back.message == "Undone: the 2 tasks are discarded, their lines plain words again."
    lines = notes_page.get(conn, "T000008").split("\n")
    assert lines[-3:] == ["- Book the crane", "  - Ring Tom [Becker]", "After"]
    assert not [x for x in notes_page.lines_of(notes_page.get(conn, "T000008")) if x.ref in (a, b)]
    assert markup.to_plain(lines[-2]) == "  - Ring Tom [Becker]"


def test_undo_keeps_a_task_that_has_work_of_its_own_now(sample_root):
    conn, root, fs = sample_root
    out = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Book the crane", None)], AT)
    (a,) = out.undo
    edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Its own subtask", a)], AT)
    back = edits.unmake_tiles(conn, root, fs, SETTINGS, "T000008", out.undo, AT)
    assert not Model(conn).tasks[a].discarded
    assert back.message.startswith("Undone: no task was made.") and "Book the crane" in back.message


def test_a_page_s_save_reads_docs_db_once_and_hands_its_model_back(sample_root):
    conn, root, fs = sample_root
    m = Model(conn)
    out = edits.save_page(conn, root, fs, "T000008", "Words on the page\n- \\*\\*task, Book the crane", AT, m)
    assert out.model is not None and out.model.pages["T000008"] == "Words on the page\n- \\*\\*task, Book the crane"
    assert out.model.pages["T000008"] == Model(conn).pages["T000008"]
    assert m.pages.get("T000008") != out.model.pages["T000008"]  # the one passed in is left as it was
    assert "Book the crane" in search.page_body(Model(conn), "T000008")


# ---- the capture window: tiles made at Save, as items ----
def test_a_capture_s_tiles_are_made_at_save_as_items(sample_root):
    """The capture window's content as ContentEdit.value() gives it: the operator escaped in its markup."""
    conn, root, fs = sample_root
    content = "Notes first\n" + "\n".join([notes_page.tile_line("Book the crane"), notes_page.tile_line("Ring Tom Becker", 1),
                                           notes_page.tile_line("Check the - rigging", 1)]) + "\nAfter"
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, formatted=True, task="T000008"), AT)
    m = Model(conn)
    made = {m.tasks[m.captures[c].created_task].title: m.captures[c].created_task for c in r.items if m.captures[c].created_task}
    assert set(made) == {"Book the crane", "Ring Tom Becker", "Check the - rigging"}
    assert m.parents_of(made["Book the crane"]) == ["T000008"]
    assert m.parents_of(made["Ring Tom Becker"]) == [made["Book the crane"]]
    assert m.parents_of(made["Check the - rigging"]) == [made["Book the crane"]]
