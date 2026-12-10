"""One way to nest (release 5.260, the design workspace's ``docs/mods/notes-tasks-plan.md``, release F: decisions 1094 to
1098), without Qt: the levels that count, folding to a level, the day and topic a line is at, a section's reach and the
sticky line's words. ``test_nesting_ui.py`` has the editor and the task page. Every name here is made up."""
from __future__ import annotations

from datetime import date

from docrepo import nesting
from docrepo.workspace import Entry, headings

TODAY = date(2026, 12, 9)
DEC_3 = date(2026, 12, 3)


def test_levels_1_and_2_count_and_level_3_is_retired():
    assert [nesting.counted(n) for n in range(5)] == [0, 1, 2, 0, 0]  # a level 3 (or deeper) is bold words (1095)


def test_a_day_heading_counts_only_where_it_isn_t_a_day_line():
    assert nesting.counted(1, day=True, day_lines=True) == 0  # the quiet page: a day line, no level (1096)
    assert nesting.counted(1, day=True, day_lines=False) == 1  # Show what DocRepo added on: a heading, as before
    assert nesting.counted(1, day=False, day_lines=True) == 1 and nesting.counted(3, day=True) == 0


def test_folding_to_a_level():
    # Alt+Shift+1: every topic folded; Alt+Shift+2: topics open, subtopics folded; Alt+Shift+0: all open (1094).
    assert [nesting.folded_at(level, 1) for level in (1, 2)] == [True, True]
    assert [nesting.folded_at(level, 2) for level in (1, 2)] == [False, True]
    assert [nesting.folded_at(level, 0) for level in (1, 2)] == [False, False]


def lines_above(page: list[tuple[int, str, date | None]], at: int):
    return reversed(page[:at + 1])


#: A meeting's page on the quiet page: (counted level, words, the date of a day line).
PAGE = [
    (0, "Thu 26 Nov 2026", date(2026, 11, 26)),
    (1, "Vendor quotes", None),
    (0, "Vendor B quoted six weeks", None),
    (0, "Thu 3 Dec 2026", DEC_3),
    (1, "Safety review", None),
    (0, "Dust over the limit twice", None),
    (1, "Trial schedule", None),
    (2, "Run dates", None),
    (0, "8 to 10 Dec, line 2 day shift", None),
    (0, "Thu 10 Dec 2026", date(2026, 12, 10)),
    (0, "Crew booked", None),
]


def test_where_a_line_is_its_day_and_its_topic_path():
    assert nesting.where(lines_above(PAGE, 8)) == (DEC_3, ["Trial schedule", "Run dates"])
    assert nesting.where(lines_above(PAGE, 5)) == (DEC_3, ["Safety review"])
    assert nesting.where(lines_above(PAGE, 7)) == (DEC_3, ["Trial schedule", "Run dates"])  # a heading is in its own topic
    # A day line doesn't end a topic (1096): the line after it is still under Run dates, on its own day.
    assert nesting.where(lines_above(PAGE, 10)) == (date(2026, 12, 10), ["Trial schedule", "Run dates"])
    assert nesting.where(lines_above(PAGE, 0)) == (date(2026, 11, 26), [])
    assert nesting.where(iter([(0, "Words first", None)])) == (None, [])


def test_where_without_day_lines_stops_at_its_topic():
    seen = []

    def above():
        for line in lines_above(PAGE, 8):
            seen.append(line[1])
            yield line

    assert nesting.where(above(), days=False) == (None, ["Trial schedule", "Run dates"])
    assert seen[-1] == "Trial schedule"  # read no further than it needed


def test_a_subtopic_s_path_skips_a_sibling_above_it():
    page = [(1, "Trial schedule", None), (2, "Crew", None), (0, "Day shift", None), (2, "Run dates", None), (0, "8 Dec", None)]
    assert nesting.where(lines_above(page, 4), days=False) == (None, ["Trial schedule", "Run dates"])
    assert nesting.where(iter([(1, "  An   untidy  topic ", None)]), days=False) == (None, ["An untidy topic"])
    assert nesting.where(iter([(1, "", None)]), days=False) == (None, ["(an empty heading)"])


def test_a_section_reaches_the_next_heading_at_its_level_or_above():
    assert nesting.section_length(1, [0, 2, 0, 2, 0, 1, 0]) == 5
    assert nesting.section_length(2, [0, 0, 2, 0]) == 2
    assert nesting.section_length(2, [0, 0, 1]) == 2
    assert nesting.section_length(1, [0, 0]) == 2 and nesting.section_length(1, []) == 0


def test_the_sticky_line_s_words():
    assert nesting.trail("Line 2 coating trial", ["Vendor quotes"]) == "Line 2 coating trial › Vendor quotes"
    assert nesting.trail("Line 2 coating trial weekly", ["Trial schedule", "Run dates"], DEC_3, TODAY) == \
        "Line 2 coating trial weekly · Thu 3 Dec › Trial schedule › Run dates"
    assert nesting.trail("  Line 2   coating trial ", []) == "Line 2 coating trial"
    assert nesting.short_day(date(2025, 12, 4), TODAY) == "Thu 4 Dec 2025"  # another year's day says its year


def test_the_workspace_outline_leaves_a_retired_level_3_out_keeping_each_heading_s_number():
    from docrepo import workspace as ws

    class M:
        pages = {"T000001": "# Thu 12 Nov 2026\n## Quotes\n### Deep\n## Lead time"}

        @staticmethod
        def task(_task_id):
            return type("T", (), {"title": "Pump trial"})()

    assert headings(M.pages["T000001"])[2] == (3, False, "Deep")  # every heading, as the page keeps them
    assert ws.page_entries(M, "T000001") == [Entry("T000001", 1, False, "Pump trial"), Entry("T000001", 2, True, "Thu 12 Nov 2026", 0),
                                             Entry("T000001", 3, False, "Quotes", 1), Entry("T000001", 3, False, "Lead time", 3)]
