"""Release 5.293 (task lines on the notes page; the design workspace's ``docs/mods/task-lines-plan.md``, decisions 1412 to
1416): a follow-up's own line read as one line, ``notes_page.one_line``, without Qt: its list lead, the link's words and the
rest as typed, the task's people taken off; and the parser's trailing "Target" (1415). Over the sample data's people (Priya
Shah, Tom Becker, Mike Ortiz). Every name and line here is made up."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from docrepo import markup, notes_page, parse, tasks
from docrepo.config import Settings
from docrepo.model import Model

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 5, 10, 0)
PRIYA, TOM, MIKE = "P002", "P003", "P004"


@pytest.fixture
def made(sample_root):
    """A model with the tasks the lines are about, each with its people."""
    conn = sample_root[0]

    def task(title: str, *who: str, leads: tuple[str, ...] = ()) -> str:
        return tasks.create_task(conn, SETTINGS, title=title, at=AT, created_by="test", assignees=list(who), leads=list(leads))

    ids = {
        "slot": task("Book the trial slot with planning", PRIYA),
        "form": task("Send out the change request form", PRIYA, TOM),
        "survey": task("Structural survey of the fan deck", PRIYA),
        "walk": task("Schedule a walkthrough with Tom and Mike, Target", PRIYA),
        "vendor": task("Ring the vendor", leads=(MIKE,)),
        "rig": task("Rig the east cell first", MIKE),
        "crane": task("Book the crane", TOM),
    }
    return Model(conn), ids


def test_an_at_and_a_name_before_the_title_come_off(made):
    m, ids = made
    assert notes_page.one_line(m, ids["slot"], "@Priya Shah Book the trial slot with planning. Target 13 Oct.") == (
        "", "Book the trial slot with planning", ". Target 13 Oct.")


def test_a_name_as_release_5_150_writes_it_comes_off_too(made):
    m, ids = made
    assert notes_page.one_line(m, ids["slot"], "Priya Shah Book the trial slot with planning. Target 13 Oct.") == (
        "", "Book the trial slot with planning", ". Target 13 Oct.")
    # An alias, the lead's @L. and a first name after an @ are the person too.
    assert notes_page.one_line(m, ids["slot"], "@L.PS: Book the trial slot with planning")[1:] == ("Book the trial slot with planning", "")
    assert notes_page.one_line(m, ids["slot"], "@Priya book the trial slot with planning")[1] == "book the trial slot with planning"


def test_two_people_in_any_order(made):
    m, ids = made
    want = ("", "Send out the change request form", ". Target 20 Oct.")
    assert notes_page.one_line(m, ids["form"], "@Priya Shah @Tom Becker Send out the change request form. Target 20 Oct.") == want
    assert notes_page.one_line(m, ids["form"], "Tom Becker, Priya Shah Send out the change request form. Target 20 Oct.") == want
    assert notes_page.one_line(m, ids["form"], "Priya Shah and Tom Becker Send out the change request form. Target 20 Oct.") == want


def test_the_people_after_the_title_and_the_list_mark_come_off(made):
    m, ids = made
    # As release 5.150 leaves a bullet's item on its own page, an unformatted capture's list mark escaped.
    assert notes_page.one_line(m, ids["survey"], "\\- Structural survey of the fan deck Priya Shah") == (
        "\\- ", "Structural survey of the fan deck", "")
    lead, words, rest = notes_page.one_line(m, ids["survey"], "  - Structural survey of the fan deck, @Priya **by Friday**")
    assert (lead, words, rest) == ("  - ", "Structural survey of the fan deck", " **by Friday**")  # its marks kept


def test_a_lead_word_left_at_a_titles_end_is_matched_without_it(made):
    m, ids = made
    line = ("Priya Shah Schedule a walkthrough with Tom and Mike, Target EOW. Do this after your meeting with the vendor, see if "
            "Mike can join the walkthrough.")
    assert notes_page.one_line(m, ids["walk"], line) == (
        "", "Schedule a walkthrough with Tom and Mike",
        ", Target EOW. Do this after your meeting with the vendor, see if Mike can join the walkthrough.")
    assert notes_page.title_words("Schedule a walkthrough with Tom and Mike, Target") == "Schedule a walkthrough with Tom and Mike"
    assert notes_page.title_words("Order the panels  due") == "Order the panels" and notes_page.title_words("Target") == "Target"


def test_a_task_renamed_since_gives_its_title_and_the_whole_line(sample_root, made):
    m, ids = made
    conn = sample_root[0]
    tasks.update_task(conn, SETTINGS, ids["slot"], at=AT, via="test", title="Arrange the trial slot")
    assert notes_page.one_line(Model(conn), ids["slot"], "@Priya Shah Book the trial slot with planning. Target 13 Oct.") == (
        "", "Arrange the trial slot", " Book the trial slot with planning. Target 13 Oct.")


def test_a_line_that_is_only_the_title_or_only_people(made):
    m, ids = made
    assert notes_page.one_line(m, ids["crane"], "Book the crane") == ("", "Book the crane", "")
    assert notes_page.one_line(m, ids["rig"], "\\- rig the east cell first Mike Ortiz") == ("\\- ", "rig the east cell first", "")  # as typed
    assert notes_page.one_line(m, ids["crane"], "@Tom Becker") is None  # no words left: drawn as before
    assert notes_page.one_line(m, "T999999", "Book the crane") is None


def test_an_unknown_at_name_at_the_start_comes_off(made):
    m, ids = made
    assert notes_page.one_line(m, ids["crane"], "@Dana Book the crane by Friday.") == ("", "Book the crane", " by Friday.")


def test_a_name_in_the_words_stays(made):
    m, ids = made
    assert notes_page.one_line(m, ids["vendor"], "Mike Ortiz Ring the vendor, see if Mike can join.") == (
        "", "Ring the vendor", ", see if Mike can join.")
    assert notes_page.one_line(m, ids["slot"], "Book the trial slot with planning Priya Shah's way")[2] == " Priya Shah's way"
    assert notes_page.one_line(m, ids["survey"], "Structural survey of the fan deck Priya Shah and Tom Becker")[2] == " and Tom Becker"  # not its person


def test_a_subjects_verb_after_the_people_comes_off_with_them(made):
    m, ids = made
    assert notes_page.one_line(m, ids["vendor"], "Mike Ortiz to ring the vendor today") == ("", "ring the vendor", " today")


def test_the_rest_keeps_its_marks():
    assert markup.plain_line("Book **the trial** slot") == "Book the trial slot"
    assert markup.tail("Book **the trial** slot. *Target* 13", 9) == "**trial** slot. *Target* 13"
    assert markup.tail("Book the slot", 99) == ""


def test_the_parser_leaves_target_off_a_title():
    """Decision 1415: "…with Tom and Mike, Target EOW" makes the title "…with Tom and Mike"; a title with no date taken off
    keeps its words."""
    today = date(2026, 10, 5)
    r = parse.parse_capture("Schedule a walkthrough with Tom and Mike, Target EOW. Do this after your meeting with the vendor.",
                            "new_task", today, [], [], SETTINGS.event_words)
    assert r.title == "Schedule a walkthrough with Tom and Mike"
    r = parse.parse_capture("Order the panels, targeted 16 Oct", "new_task", today, [], [], SETTINGS.event_words)
    assert r.title == "Order the panels"
    r = parse.parse_capture("Oct 30 is the deadline, Friday is the target.", "new_task", today, [], [], SETTINGS.event_words)
    assert r.title == "Oct 30 is the deadline, Friday is the target"
