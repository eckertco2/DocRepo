"""Release 5.246 (the design workspace's notes tasks plan, release D, decisions 1093 and 1089): the page's tiles as rows,
made and to make (release 5.245's tiles); the capture window's task items as rows; a Due typed in words; an item's line
rewritten by its row's Who and Today, where its line's block holds it; the order; and Copy as table. No Qt, so the fast
run has them; ``test_page_tasks_ui.py`` has the windows. Made up."""
from __future__ import annotations

from datetime import date

import pytest

from docrepo import agenda, items, page_tasks as pt
from docrepo.due_words import CANT_READ, read_due, shown_iso
from docrepo.model import TODAY as TODAY_TARGET, Model
from docrepo.parse import ParsePerson

TODAY = date(2026, 12, 4)  # a Friday
INSTALL, RIGGING = "T000008", "T000012"
PEOPLE = [ParsePerson("P002", "Priya Shah", ("Priya",), "active", False), ParsePerson("P003", "Tom Becker", ("Tom",), "active", False),
          ParsePerson("P004", "Mike Ortiz", ("Mike",), "active", False)]


@pytest.fixture
def names() -> items.Names:
    return items.Names(PEOPLE, [items.RefTask(RIGGING, "Rigging plan")])


def edited(text: str, edits) -> str:
    return pt.apply(text, edits)


# ---- Due in words (decision 1089) ----
@pytest.mark.parametrize("words, day", [
    ("fri", date(2026, 12, 11)), ("Friday", date(2026, 12, 11)), ("15 dec", date(2026, 12, 15)), ("next week", date(2026, 12, 11)),
    ("tomorrow", date(2026, 12, 5)), ("today", date(2026, 12, 4)), ("end of month", date(2026, 12, 31)), ("2026-12-11", date(2026, 12, 11)),
    ("by Friday", date(2026, 12, 11)), ("mon", date(2026, 12, 7)), ("wed", date(2026, 12, 9)), ("sat", date(2026, 12, 5)), ("sun", date(2026, 12, 6)),
    ("by mon", date(2026, 12, 7)),
])
def test_a_due_is_read_from_words_as_quick_edit_reads_them(words, day):
    r = read_due(words, TODAY)
    assert r.day == day and r.ok and r.iso == day.isoformat()


def test_a_due_shows_as_the_task_page_writes_a_day():
    assert read_due("fri", TODAY).shown == "Fri 11 Dec"
    assert read_due("8 jan 2027", TODAY).shown == "Fri 8 Jan 2027"  # another year says so
    assert shown_iso("2026-12-11", TODAY) == "Fri 11 Dec" and shown_iso("", TODAY) == ""


def test_words_with_no_date_say_so_and_blank_words_are_no_due():
    r = read_due("when the crane comes", TODAY)
    assert r.day is None and r.problem == CANT_READ and not r.ok
    assert not read_due("when it sat there", TODAY).ok
    blank = read_due("   ", TODAY)
    assert blank.day is None and blank.ok and blank.iso == ""


# ---- tiles to make (decision 1083) and the capture window's task items ----
def test_a_page_s_tile_to_make_is_its_name_alone():
    row = pt.tile_row("  Book   the crane ", key="4", order=2, level=1)
    assert (row.key, row.order, row.level, row.name, row.made, row.who, row.due, row.today) == ("4", 2, 1, "Book the crane", False, "", "", False)
    assert row.state_words == pt.NOT_MADE


def item_of(text: str, names) -> tuple[items.Item, items.Reading]:
    r = items.read(text, names, TODAY)
    return next(x for x in r.items if x.kind == "task" and x.line == 0), r


def test_a_task_item_reads_as_its_row(names):
    it, r = item_of("- @Tom Becker Book the crane **due, Fri. **today", names)
    row = pt.item_row(it, r, order=2, level=1)
    assert not row.made and row.task_id == "" and row.line == 0
    assert (row.order, row.level, row.name, row.who, row.due, row.today) == (2, 1, "Book the crane", "Tom Becker", "2026-12-11", True)
    assert row.due_key and row.due_shown(TODAY) == "Fri 11 Dec"


def test_a_due_in_its_words_counts_when_no_due_sentence_says_one(names):
    it, r = item_of("- @Mike Book the crane by Friday", names)
    row = pt.item_row(it, r)
    assert row.who == "Mike Ortiz" and row.due == "2026-12-11" and not row.due_key
    it, r = item_of("- **task, Book the crane", names)  # a tile to make, as the capture window's Save reads it
    assert pt.item_row(it, r).due == ""


# ---- made tiles ----
def test_a_task_line_reads_as_its_task(sample_conn):
    m = Model(sample_conn)
    row = pt.made_row(m, INSTALL, TODAY, key="7", order=3)
    assert row.made and row.task_id == INSTALL and row.name == "Installation"
    assert row.who == "Tom Becker, Mike Ortiz" and row.lead == "Me" and row.due == "2026-10-30" and row.state == "In progress"
    assert not row.today and row.tile is not None and row.tile.task_id == INSTALL


def test_a_made_row_says_when_its_task_is_on_today(sample_conn):
    agenda.add_item(sample_conn, subject=RIGGING, target=TODAY_TARGET, note="", added="2026-12-04 09:00", added_by="Browse tool")
    sample_conn.commit()
    assert pt.made_row(Model(sample_conn), RIGGING, TODAY, key="0").today


def test_a_task_gone_has_no_row(sample_conn):
    assert pt.made_row(Model(sample_conn), "T999999", TODAY, key="0") is None


# ---- an item's line, rewritten (the capture window's Who and Today) ----
LINE = "@Tom Becker Book the crane **due, Fri."


def test_today_is_written_and_taken_off(names):
    assert edited(LINE, pt.today_edits(LINE, names, True)) == LINE + " **today"
    on = "@Tom Book the crane **today **due, Fri."
    assert pt.today_edits(on, names, True) == []  # already on
    assert edited(on, pt.today_edits(on, names, False)) == "@Tom Book the crane **due, Fri."
    said = "**task, Ask @Tom about the crane **agenda, today."
    assert edited(said, pt.today_edits(said, names, False)) == "**task, Ask @Tom about the crane"


def test_who_rewrites_the_people_at_its_start(names):
    assert edited(LINE, pt.who_edits(LINE, names, ["Priya Shah"])) == "@Priya Shah Book the crane **due, Fri."
    assert edited(LINE, pt.who_edits(LINE, names, ["Priya Shah", "Tom Becker"])) == "@Priya Shah @Tom Becker Book the crane **due, Fri."
    made = "**task, Book the crane"
    assert edited(made, pt.who_edits(made, names, ["Mike Ortiz"])) == "**task, @Mike Ortiz Book the crane"
    assert edited("@__ Book the crane", pt.who_edits("@__ Book the crane", names, ["Mike Ortiz"])) == "@Mike Ortiz Book the crane"


def test_no_one_leaves_it_a_task_still(names):
    assert edited(LINE, pt.who_edits(LINE, names, [])) == "**task, Book the crane **due, Fri."
    assert pt.who_edits("@__ Book the crane", names, []) == []
    led = "@L.Priya @Tom Book the crane"
    assert edited(led, pt.who_edits(led, names, [])) == "@L.Priya Book the crane"  # the lead stays, and makes it a task


def test_a_person_in_its_words_keeps_their_name_as_a_word(names):
    line = "**task, Ask @Tom about the crane"
    assert edited(line, pt.who_edits(line, names, ["Priya Shah"])) == "**task, @Priya Shah Ask Tom about the crane"


def test_the_rewrites_still_read_as_the_row_they_say(names):
    line = pt.apply(LINE, pt.who_edits(LINE, names, ["Mike Ortiz"]))
    line = pt.apply(line, pt.today_edits(line, names, True))
    it, r = item_of("- " + line, names)
    row = pt.item_row(it, r)
    assert (row.name, row.who, row.due, row.today) == ("Book the crane", "Mike Ortiz", "2026-12-11", True)


def test_a_change_is_one_span_so_the_words_around_it_keep_their_look():
    assert pt.words_edit("Book the crane", "Book the big crane") == [(9, 9, "big ")]
    assert pt.words_edit("Book the crane", "Hire the crane") == [(0, 4, "Hire")]
    assert pt.words_edit("Book the crane", "Book the crane") == []
    assert pt.apply("abab", pt.words_edit("abab", "ab")) == "ab"


def test_an_item_s_edits_land_where_its_line_s_block_holds_its_words(names):
    edits = pt.who_edits(LINE, names, ["Priya Shah"])
    # a list item made with the list buttons: its block is the item's words
    assert pt.apply(LINE, pt.in_block(LINE, LINE, edits)) == "@Priya Shah Book the crane **due, Fri."
    # one typed as text, "- " and all
    assert pt.apply("- " + LINE, pt.in_block("- " + LINE, LINE, edits)) == "- @Priya Shah Book the crane **due, Fri."
    # a tile to make (release 5.245): its block is its name, read with "**task, " before it
    item = "**task, Book the crane"
    out = pt.in_block("Book the crane", item, pt.who_edits(item, names, ["Mike Ortiz"]), tile=True)
    assert pt.apply("Book the crane", out) == "@Mike Ortiz Book the crane"
    item = "**task, Book the crane **today"
    out = pt.in_block("Book the crane **today", item, pt.today_edits(item, names, False), tile=True)
    assert pt.apply("Book the crane **today", out) == "Book the crane"


def test_a_line_changed_since_it_was_read_isn_t_rewritten(names):
    edits = pt.who_edits(LINE, names, ["Priya Shah"])
    assert pt.in_block("@Tom Becker Book the big crane **due, Fri.", LINE, edits) is None
    item = "**task, Book the crane"
    assert pt.in_block("Book the crane", item, [(0, 8, "")], tile=True) is None  # its **task, can't go


# ---- Who's words ----
def test_who_reads_names_and_aliases_and_says_who_it_doesnt_know(names):
    assert pt.people_of("tom, Priya Shah and @Mike", names) == ([("P003", "Tom Becker"), ("P002", "Priya Shah"), ("P004", "Mike Ortiz")], [])
    assert pt.people_of("Tom, Bob", names) == ([("P003", "Tom Becker")], ["Bob"])
    assert pt.people_of("Tom, tom becker", names) == ([("P003", "Tom Becker")], [])
    assert pt.people_of("  ", names) == ([], [])


# ---- the order and Copy as table ----
def rows() -> list[pt.Row]:
    return [pt.Row("0", True, "T000020", "Order the seals", who="Tom Becker", due="2026-12-15", state="In progress", order=0),
            pt.Row("1", False, "", "Book the crane", who="", due="2026-12-11", today=True, order=1),
            pt.Row("2", True, "T000021", "Check the guard", who="Mike Ortiz", due="", state="Not started", order=2)]


def test_the_order_is_the_page_s_until_a_column_sorts_it():
    assert [r.key for r in pt.sort_rows(rows()[::-1])] == ["0", "1", "2"]
    assert [r.key for r in pt.sort_rows(rows(), "due")] == ["1", "0", "2"]  # no Due last
    assert [r.key for r in pt.sort_rows(rows(), "due", descending=True)] == ["0", "1", "2"]  # still last
    assert [r.key for r in pt.sort_rows(rows(), "name")] == ["1", "2", "0"]
    assert [r.key for r in pt.sort_rows(rows(), "who")] == ["2", "0", "1"]
    assert [r.key for r in pt.sort_rows(rows(), "state")] == ["2", "0", "1"]  # Not started, In progress, then not made yet
    assert [r.key for r in pt.sort_rows(rows(), "today")] == ["1", "0", "2"]


def test_copy_as_table_is_a_row_per_task_tab_separated():
    text = pt.table_text(rows())
    assert text.split("\n") == ["Task\tWho\tDue\tState\tToday",
                                "Order the seals\tTom Becker\t2026-12-15\tIn progress\t",
                                "Book the crane\t\t2026-12-11\tNot made yet\tYes",
                                "Check the guard\tMike Ortiz\t\tNot started\t", ""]
    odd = pt.Row("0", False, "", "Book\tthe\ncrane", lead="Priya Shah", order=0)
    assert pt.table_text([odd]).split("\n")[1] == "Book the crane\tPriya Shah\t\tNot made yet\t"  # a lead when no one's assigned
