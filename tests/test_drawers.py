"""A made tile's drawers' contents (release 5.259, the design workspace's ``docs/mods/notes-tasks-plan.md``, release C:
decision 1092), without Qt: ``docrepo.drawers``. ``test_tile_drawer_ui.py`` has the drawers on a notes page. Every name
here is made up."""
from __future__ import annotations

from datetime import date

from docrepo import drawers, notes_page
from docrepo.drawers import NoteLine, Said
from docrepo.stories import Event

TODAY = date(2026, 12, 9)


def update(at: str, main: str, said: bool = True, state_words: str = "", facts=()) -> Event:
    return Event(at, "update", state="In progress", main=main, said=said, state_words=state_words, facts=list(facts))


def test_a_page_s_lines_as_the_quiet_page_draws_them():
    body = "\n".join([
        "# Mon 7 Dec 2026",
        "## Rigging",
        "- Slings ordered",
        "  - two of them",
        "1. Ring the vendor",
        "[ ] Check the shackles",
        "[Book the 50 t crane](task:T000020)",
        "[File: Lift plan.pdf](document:D000001)",
        "[File: Load chart.xlsx](document:D000002)",
        "",
        "| Item | Qty |",
        "|---|---|",
        "| Sling | 2 |",
        "Last line.",
    ])
    lines, more = drawers.note_lines(body, quiet=True, titles=lambda t: ("Book the crane", "In progress"))
    assert not more
    assert lines == (
        NoteLine("heading", "Rigging", 2),
        NoteLine("text", "Slings ordered", 1, "•"),
        NoteLine("text", "two of them", 2, "•"),
        NoteLine("text", "Ring the vendor", 1, "1."),
        NoteLine("text", "Check the shackles", 0, "☐"),
        NoteLine("task", "Book the crane", 0, state="In progress"),  # its task's title now, and its state
        # no files saved to the task (release 5.266, amending 891's one line for a run of them)
        NoteLine("row", "Item · Qty"),
        NoteLine("row", "Sling · 2"),
        NoteLine("text", "Last line."),
    )


def test_a_file_placed_among_words_and_one_dropped_on_the_page_are_drawn_on_the_quiet_page():
    """Release 5.266 (release K, step 3): a file saved to the task isn't drawn, unless its capture placed it among words of
    its own; a file dropped on the page is its line, with its description under it, and a picture is drawn as before."""
    body = "\n".join([
        "[File: Lift plan.pdf, the crane's lift plan](document:D000001)",
        "[File: Load chart.xlsx](document:D000002)",
        "- [Sling sheet.pdf](document:D000003)",
        "  - the vendor's sheet",
        "- ![Picture 2026-12-07 0900.png](document:D000004)",
    ])
    lines, _more = drawers.note_lines(body, quiet=True, placed=lambda d: d == "D000001")
    assert [(x.kind, x.words) for x in lines] == [("files", "Lift plan.pdf"), ("files", "Sling sheet.pdf"),
                                                  ("text", "the vendor's sheet"), ("picture", "Picture 2026-12-07 0900.png")]
    nothing, _more = drawers.note_lines(body, quiet=True)  # no way to ask: no file line drawn
    assert [x.kind for x in nothing] == ["files", "text", "picture"]
    assert drawers.file_name("File: Lift plan.pdf, the crane's lift plan") == "Lift plan.pdf"
    assert drawers.file_name("File: Vendor page, vendor B's page") == "Vendor page"


def test_with_show_what_docrepo_added_on_the_days_and_files_show():
    body = "# Mon 7 Dec 2026\n[File: Lift plan.pdf](document:D000001)\nWords."
    lines, _more = drawers.note_lines(body, quiet=False)
    assert [(x.kind, x.words) for x in lines] == [("day", "Mon 7 Dec 2026"), ("quiet", "File: Lift plan.pdf"), ("text", "Words.")]


def test_a_caption_and_docrepo_s_update_block_are_left_out_on_the_quiet_page():
    body = "\n".join(["[Update · 10:42](capture:C000101)", "Crane booked.", "Typed after it.", "Mine."])
    asked = []

    def own(capture_id, after):
        asked.append((capture_id, [x.text for x in after]))
        return 1  # the line after the caption is the capture's block as DocRepo added it

    lines, _more = drawers.note_lines(body, quiet=True, own=own)
    assert [x.words for x in lines] == ["Typed after it.", "Mine."]
    assert asked == [("C000101", ["Crane booked.", "Typed after it.", "Mine."])]
    shown, _more = drawers.note_lines(body, quiet=False, own=own)
    assert [x.words for x in shown][:2] == ["Update · 10:42", "Crane booked."]


def test_the_first_twelve_lines_and_whether_there_are_more():
    body = "\n".join(f"Line {n}" for n in range(1, 16))
    lines, more = drawers.note_lines(body, quiet=True)
    assert len(lines) == drawers.NOTES_LINES == 12 and lines[-1].words == "Line 12" and more
    lines, more = drawers.note_lines("\n".join(f"Line {n}" for n in range(1, 13)), quiet=True)
    assert len(lines) == 12 and not more
    assert drawers.note_lines("", quiet=True) == ((), False)


def test_empty_lines_are_spacing_and_aren_t_counted():
    lines, _more = drawers.note_lines("One\n\n\nTwo\n", quiet=True)
    assert [x.words for x in lines] == ["One", "Two"]


def test_a_task_gone_keeps_its_line_s_words():
    lines, _more = drawers.note_lines(notes_page.task_line("Order spares", "T000099"), quiet=True, titles=lambda t: None)
    assert lines == (NoteLine("task", "Order spares"),)


def test_the_newest_three_updates_and_how_many():
    events = [
        Event("2026-11-30T09:00", "created", state="Not started"),
        update("2026-12-01T09:00", "Asked for quotes."),
        update("2026-12-02T09:00", "", said=False, facts=["Due moved to Fri 11 Dec."]),  # not the owner's words
        update("2026-12-03T09:00", "Two quotes in."),
        update("2026-12-07T09:00", "Crane booked.", state_words="Work started"),
        update("2026-12-08T09:00", "Lift plan  sent\nto the vendor."),
    ]
    said, count = drawers.updates(events)
    assert count == 4  # how the task began and a change not in words aren't updates
    assert said == (Said("2026-12-08", "Lift plan sent to the vendor."), Said("2026-12-07", "Crane booked.", "Work started"),
                    Said("2026-12-03", "Two quotes in."))
    assert said[0].day_words(TODAY) == "Tue 8 Dec"


def test_no_updates():
    assert drawers.updates([Event("2026-11-30T09:00", "created", state="Not started")]) == ((), 0)


def test_both_drawers_together():
    f = drawers.facts("Words.", [update("2026-12-01T09:00", "Asked for quotes.")], quiet=True)
    assert f == drawers.Drawers((NoteLine("text", "Words."),), False, (Said("2026-12-01", "Asked for quotes."),), 1)
