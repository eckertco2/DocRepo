"""A page for every meeting, and every meeting listed by project and by year (release 5.254; the design workspace's
``docs/mods/agent-map-plan.md``, decision 1188), without Qt. Over the sample root with the notes example's project and
meetings, and over a made-up root of meetings (``meetings_root``: a weekly meeting that met 156 times, 20 one-offs),
which also times the writes. Every name and line here is made up."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from urllib.parse import unquote

import meetings_root
import pytest
from notes_example import SETTINGS, build

from docrepo import (agent_pack, capacity, db, edits, file_cards, meeting_pack, meeting_page, notes_page, project_page, prompts,
                     tasks, transcripts)
from docrepo.model import Model
from docrepo.pages import Pages, write_pages
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample, write_sample_files
from docrepo.save import CaptureDraft, NewTaskFields, save_capture

NOW = datetime(2026, 11, 13, 9, 0)
LINK = re.compile(r"\]\(([^)\s]+)\)")
SAID = "Speaker 1: The fan deck survey is booked.\nSpeaker 2: Good, and the crane for the 20th.\n"


@pytest.fixture
def ex(sample_root):
    conn, root, fs = sample_root
    return build(conn, root, fs)


def write(conn, root, fs, at: datetime = NOW, ids: list[str] | None = None) -> int:
    return write_pages(Model(conn), root, fs, at.date(), at, ids)


def read(root: Path, *parts: str) -> str:
    return root.joinpath(*parts).read_text(encoding="utf-8")


def meeting_md(root: Path, task_id: str) -> str:
    return read(root, "Tasks", task_id, meeting_page.MEETING_FILE)


def field(page: str, name: str) -> str:
    row = next(x for x in page.split("\n") if x.startswith(f"| {name} | "))
    return row[len(name) + 5:-2]


def has_field(page: str, name: str) -> bool:
    return any(x.startswith(f"| {name} | ") for x in page.split("\n"))


def section(page: str, heading: str) -> str:
    return page.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]


def items(text: str) -> list[str]:
    return [x for x in text.split("\n") if x.startswith("- ")]


def notes(sample_root, task: str | None, text: str, name: str = "", at: datetime = datetime(2026, 11, 6, 10, 0)):
    conn, root, fs = sample_root
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=text, task=task, meeting=True, meeting_name=name), at)
    assert r.capture_id, r
    return r


def new_task(sample_root, title: str, parent: str | None = None, **fields) -> str:
    conn, root, fs = sample_root
    return save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=title, task=parent, types={"new_task"},
                                                             new_task=NewTaskFields(title=title, **fields)), datetime(2026, 11, 2, 8, 0)).created_task


def broken_links(path: Path) -> list[str]:
    """The relative links in a page that don't reach a file or folder."""
    return [x for x in LINK.findall(path.read_text(encoding="utf-8"))
            if "://" not in x and not (path.parent / unquote(x)).exists()]


def regular(sample_root, ex) -> tuple[str, list[str]]:
    """A weekly meeting under the project that met twice (6 and 13 Nov), each time with notes; its times, oldest first."""
    series = new_task(sample_root, "Pump sync", ex.project, meeting=True, recurrence="Weekly", start="2026-11-06")
    first = notes(sample_root, series, "Attendees: Priya, Tom.\nPump 1's seal runs cool.\n- Order the spare seal @Tom")
    second = notes(sample_root, series, "Pump 2 is next.", at=datetime(2026, 11, 13, 8, 0))
    return series, [first.meeting, second.meeting]


# ---- which tasks get one ----
def test_every_meeting_gets_a_meeting_page_and_nothing_else_does(sample_root, ex):
    conn, root, fs = sample_root
    regular(sample_root, ex)
    write(conn, root, fs)
    m = Model(conn)
    meetings = {x for x, t in m.tasks.items() if meeting_page.is_meeting(t)}
    assert {"T000010", ex.kickoff, ex.weekly} <= meetings and len(meetings) == 6  # the sample's, two one-offs, a series and its two times
    assert {p.parent.name for p in (root / "Tasks").glob(f"*/{meeting_page.MEETING_FILE}")} == meetings
    assert "Meeting.md" not in read(root, "Tasks", "T000010", "Task.md")  # its Task.md as it was (test_pages.py checks it whole)


# ---- Meeting.md: its fields ----
def test_a_one_offs_fields(sample_root, ex):
    conn, root, fs = sample_root
    write(conn, root, fs)
    page = meeting_md(root, ex.kickoff)
    assert page.startswith("# Cooling tower kickoff: meeting\n\n> Generated from docs.db on ")
    assert "From [Task.md](Task.md), which has its notes, agenda and history." in page
    assert field(page, "ID") == ex.kickoff and field(page, "Kind") == "One-off meeting"
    assert field(page, "Day") == "2026-11-03 · Held Tue 3 Nov"
    assert field(page, "Follow-ups go under") == f"[Cooling tower 2 rebuild](../{ex.project}/Task.md)"
    assert field(page, "Project") == f"[Cooling tower 2 rebuild](../{ex.project}/Task.md)"
    assert field(page, "Attendees") == "Priya Shah (P002), Tom Becker (P003), Mike Ortiz (P004) · from the notes' Attendees line"
    assert field(page, "Notes") == (f"[{ex.kickoff_notes}](../../{capture_path(Model(conn), ex.kickoff_notes)}) 2026-11-03 10:00 · "
                                   "its notes are under [Task.md](Task.md)'s Notes")
    assert field(page, "Summary") == "None" and field(page, "Transcript") == "None"
    assert not has_field(page, "Speakers named") and not has_field(page, "Pack")


def test_attendees_from_the_line_with_one_not_in_people_from_leads_and_none(sample_root, ex):
    conn, root, fs = sample_root
    named = notes(sample_root, ex.project, "Attendees: Priya, Wren Halloway\nThe basin is clean.", name="Basin walk")
    nobody = notes(sample_root, None, "The vendor will call back.", name="Vendor call")
    write(conn, root, fs)
    assert field(meeting_md(root, named.meeting), "Attendees") == (
        "Priya Shah (P002), Wren Halloway (not in People) · from the notes' Attendees line")
    assert field(meeting_md(root, "T000010"), "Attendees") == (
        "Priya Shah (P002), Tom Becker (P003), Mike Ortiz (P004), Me (P001) · from its leads and assignees")
    assert field(meeting_md(root, nobody.meeting), "Attendees") == "None listed"
    assert field(meeting_md(root, nobody.meeting), "Follow-ups go under") == "the meeting itself"


def test_a_regular_meeting_and_a_time_it_met(sample_root, ex):
    conn, root, fs = sample_root
    series, times = regular(sample_root, ex)
    write(conn, root, fs)
    page = meeting_md(root, series)
    assert field(page, "Kind") == "Regular meeting, Weekly, met 2 times"
    assert field(page, "Day").startswith("2026-11-06 · next ")
    assert field(page, "Follow-ups go under") == f"[Cooling tower 2 rebuild](../{ex.project}/Task.md)"
    each = items(section(page, "## Each time"))
    assert [x.split(" · ")[0] for x in each] == ["- 2026-11-13", "- 2026-11-06"]  # newest first
    assert all("one time of" not in x and x.endswith(f"[meeting page](../{t}/Meeting.md)") for x, t in zip(each, reversed(times)))
    first = meeting_md(root, times[0])
    assert field(first, "Kind") == f"One time of [Pump sync](../{series}/Meeting.md)"
    assert field(first, "Day") == "2026-11-06 · Held Fri 6 Nov"
    assert field(first, "Attendees") == "Priya Shah (P002), Tom Becker (P003) · from the notes' Attendees line"
    assert "## Each time" not in first
    assert field(meeting_md(root, "T000010"), "Kind") == "Regular meeting, Weekly, not met yet"
    assert items(section(meeting_md(root, "T000010"), "## Each time")) == [] and "_None yet._" in meeting_md(root, "T000010")


# ---- notes, summary, transcripts, the pack ----
def test_two_transcripts_and_two_summaries(sample_root, ex):
    conn, root, fs = sample_root
    one = transcripts.add_later(conn, root, fs, SETTINGS, ex.kickoff, SAID, datetime(2026, 11, 3, 12, 0))
    two = transcripts.add_later(conn, root, fs, SETTINGS, ex.kickoff, SAID * 3, datetime(2026, 11, 4, 9, 0))
    assert one.document and two.document and not one.problems and not two.problems
    earlier = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=ex.kickoff, summary="An early recap.", summary_type="Recap"),
                           datetime(2026, 11, 3, 11, 0))
    assert earlier.capture_id
    transcripts.set_summary(conn, root, fs, ex.kickoff, "Survey booked.\n\nCrane for the 20th.", datetime(2026, 11, 4, 10, 0),
                            "Meeting summary", SETTINGS)
    write(conn, root, fs)
    page = meeting_md(root, ex.kickoff)
    m = Model(conn)
    rows = field(page, "Transcript").split("; ")
    holder = m.documents[one.document].capture
    assert rows[0] == (f"[transcript.md](Files/transcript.md) · pasted 2026-11-03 with {holder} · {len(SAID):,} characters · "
                       f"[card](../../Documents/{one.document}/card.md)")
    assert rows[1].startswith("[transcript-2.md](Files/transcript-2.md) · pasted ") and f"{len(SAID) * 3:,} characters" in rows[1]
    assert field(page, "Summary") == f"Below, from [{ex.kickoff_notes}](../../{capture_path(m, ex.kickoff_notes)}), Meeting summary"
    summary = section(page, "## Summary")
    assert summary.startswith(f"\n_Meeting summary, from [{ex.kickoff_notes}](../../{capture_path(m, ex.kickoff_notes)}), 2026-11-03. "
                              "Pasted in by the owner, often from an AI or a meeting app: open its source before quoting it._\n\n"
                              "Survey booked.\n\nCrane for the 20th.\n")
    assert "_1 earlier summary is in [Task.md](Task.md)'s Summary log._" in summary
    line = next(x for x in items(read(root, "Tasks", ex.project, project_page.PROJECT_FILE)) if f"../{ex.kickoff}/Meeting.md" in x)
    assert " · notes, summary, 2 transcripts · " in line


def capture_path(m: Model, capture_id: str) -> str:
    c = m.captures[capture_id]
    return f"Captures/{c.saved[:4]}/{c.saved[5:7]}/{c.id}/capture.md"


def test_speakers_named_and_the_pack_only_when_their_files_are_there(sample_root, ex):
    conn, root, fs = sample_root
    folder = root.joinpath(*agent_pack.PACK_ROOT.parts, meeting_pack.FOLDER, ex.kickoff)
    clean = folder.joinpath(*meeting_pack.CLEAN.parts)
    fs.write_text(clean, "# Transcript, speakers named\n")
    write(conn, root, fs)
    page = meeting_md(root, ex.kickoff)
    assert field(page, "Speakers named") == (f"[transcript_clean.md](../../System/Agent/meetings/{ex.kickoff}/extract/transcript_clean.md), "
                                             "from the owner's confirmation")
    assert not has_field(page, "Pack")
    fs.write_text(folder / meeting_pack.README, "# The pack\n")
    agent_pack.retire(fs, clean, "the confirmation was replaced", NOW)
    write(conn, root, fs, NOW + timedelta(minutes=1))
    page = meeting_md(root, ex.kickoff)
    assert not has_field(page, "Speakers named")
    assert field(page, "Pack") == f"[README.md](../../System/Agent/meetings/{ex.kickoff}/README.md), made by kb meeting"


# ---- what it made ----
def test_what_it_made_each_group_a_discarded_item_left_out_and_lines_moved(sample_root, ex):
    conn, root, fs = sample_root
    raw = notes_page.get(conn, ex.kickoff).split("\n")
    start = next(i for i, x in enumerate(raw) if x.startswith("Shutdown window"))
    edits.move_lines(conn, root, fs, ex.kickoff, start, start + 2, ex.fill, NOW, expect=raw[start:start + 2])
    write(conn, root, fs)
    kickoff = section(meeting_md(root, ex.kickoff), "## What it made")
    assert items(section(kickoff, "### Follow-ups").split("\n### ")[0]) == [
        f"- [Structural survey of the fan deck](../{ex.survey}/Task.md) · Not started · due 2026-11-20 · under [Cooling tower 2 rebuild](../{ex.project}/Task.md)",
        f"- [Fill media order](../{ex.fill}/Task.md) · Not started · under [Cooling tower 2 rebuild](../{ex.project}/Task.md)",
        f"- [Crane for the fan lift](../{ex.crane}/Task.md) · Not started · under [Cooling tower 2 rebuild](../{ex.project}/Task.md)"]
    assert items(section(kickoff, "### Lines moved")) == [f"- 2 lines moved to [Fill media order](../{ex.fill}/Task.md)"]
    weekly = section(meeting_md(root, ex.weekly), "## What it made")
    assert [x.split("](")[0] for x in items(section(weekly, "### Follow-ups").split("\n### ")[0])] == [
        "- [Fan blade inspection", "- [Rig the east cell first"]
    decision = items(section(weekly, "### Decisions").split("\n### ")[0])
    assert len(decision) == 1 and decision[0].startswith("- Use the 90 t crane; the 50 t can't reach the east cell. · on [Crane for the fan lift]")
    assert items(section(weekly, "### Notes and updates")) and all(
        x.startswith("- a note on [Structural survey of the fan deck]") for x in items(section(weekly, "### Notes and updates")))
    edits.discard_task(conn, root, fs, SETTINGS, ex.blades, "Made by mistake", NOW + timedelta(minutes=1))
    write(conn, root, fs, NOW + timedelta(minutes=2))
    weekly = section(meeting_md(root, ex.weekly), "## What it made")
    assert "Fan blade inspection" not in weekly and "Rig the east cell first" in weekly


def test_a_follow_up_made_under_the_meeting_itself_counts(sample_root, ex):
    conn, root, fs = sample_root
    r = notes(sample_root, None, "- Order the spare impeller @Tom", name="Vendor call")
    write(conn, root, fs)
    made = section(meeting_md(root, r.meeting), "## What it made")
    assert items(made)[0].startswith("- [Order the spare impeller](../T") and items(made)[0].endswith(" · under [Vendor call](Task.md)")
    assert " · made a follow-up · " in next(x for x in items(read(root, "Views", "Meetings.md")) if f"../Tasks/{r.meeting}/Meeting.md" in x)


def test_a_write_with_an_items_task_rewrites_its_meetings_page(sample_root, ex):
    conn, root, fs = sample_root
    write(conn, root, fs)
    tasks.update_task(conn, SETTINGS, ex.fill, at=NOW + timedelta(minutes=1), via="test", state="Closed")
    write(conn, root, fs, NOW + timedelta(minutes=1), [ex.fill])
    line = next(x for x in items(meeting_md(root, ex.kickoff)) if x.startswith("- [Fill media order]"))
    assert " · Closed (2026-11-13" in line
    assert meeting_page.meetings_touching(Model(conn), [ex.fill]) == [ex.kickoff]


def test_unticking_meeting_retires_its_page(sample_root, ex):
    conn, root, fs = sample_root
    write(conn, root, fs)
    tasks.update_task(conn, SETTINGS, ex.weekly, at=NOW + timedelta(minutes=1), via="test", meeting=False)
    write(conn, root, fs, NOW + timedelta(minutes=1), [ex.weekly])
    path = root / "Tasks" / ex.weekly / meeting_page.MEETING_FILE
    assert path.exists() and agent_pack.is_retired(path) and f"{ex.weekly} is no longer a meeting" in path.read_text(encoding="utf-8")
    assert f"../Tasks/{ex.weekly}/Meeting.md" not in read(root, "Views", "Meetings.md")


# ---- a meeting's line ----
def test_a_meetings_line_its_parts_in_order(sample_root, ex):
    conn, root, fs = sample_root
    series, times = regular(sample_root, ex)
    pages = Pages(Model(conn), NOW.date(), NOW)
    here = ["Views"]
    assert meeting_page.line(pages, here, "T000010") == (
        "- 2026-10-06 · [Business team meeting](../Tasks/T000010/Task.md) · regular, weekly · 4 attendees: Priya Shah, Tom Becker, "
        "Mike Ortiz and 1 more · notes · [meeting page](../Tasks/T000010/Meeting.md)")
    visit = new_task(sample_root, "Supplier visit", ex.project, meeting=True)
    pages = Pages(Model(conn), NOW.date(), NOW)
    assert meeting_page.line(pages, here, visit) == (
        f"- 2026-11-02 · [Supplier visit](../Tasks/{visit}/Task.md) · no notes yet · "
        f"for [Cooling tower 2 rebuild](../Tasks/{ex.project}/Project.md) · [meeting page](../Tasks/{visit}/Meeting.md)")
    assert meeting_page.line(pages, here, ex.kickoff) == (
        f"- 2026-11-03 · [Cooling tower kickoff](../Tasks/{ex.kickoff}/Task.md) · 3 attendees: Priya Shah, Tom Becker and Mike Ortiz · "
        f"notes · made 3 follow-ups · for [Cooling tower 2 rebuild](../Tasks/{ex.project}/Project.md) · "
        f"[meeting page](../Tasks/{ex.kickoff}/Meeting.md)")
    assert meeting_page.line(pages, here, times[1]) == (
        f"- 2026-11-13 · [2026-11-13 Pump sync](../Tasks/{times[1]}/Task.md) · one time of Pump sync · notes · "
        f"for [Cooling tower 2 rebuild](../Tasks/{ex.project}/Project.md) · [meeting page](../Tasks/{times[1]}/Meeting.md)")
    about = meeting_page.line(pages, here, ex.kickoff, about=ex.project)
    assert " · made Structural survey of the fan deck, Fill media order, Crane for the fan lift · " in about
    assert "for [Cooling tower 2 rebuild]" not in about
    assert " · one time of" not in meeting_page.line(pages, here, times[1], kind=False)


# ---- the project's meetings ----
def test_project_md_meetings_and_project_meetings_md(sample_root, ex):
    conn, root, fs = sample_root
    series, times = regular(sample_root, ex)
    write(conn, root, fs)
    meetings = section(read(root, "Tasks", ex.project, project_page.PROJECT_FILE), "## Meetings")
    assert meetings.startswith("\n5 meetings across the work, 0 with a transcript. Every one is in "
                               "[Project meetings.md](Project%20meetings.md), newest first by month.\n")
    assert [x.split(" · ")[0] for x in items(meetings)] == ["- 2026-11-13", "- 2026-11-10", "- 2026-11-06", "- 2026-11-06", "- 2026-11-03"]
    page = read(root, "Tasks", ex.project, meeting_page.PROJECT_MEETINGS)
    assert page.startswith("# Cooling tower 2 rebuild: meetings\n\n> Generated from docs.db on ")
    assert "From [Project.md](Project.md). 5 meetings across the work, newest first. Each line ends with its meeting page." in page
    assert items(section(page, "## Regular meetings")) == [meeting_page.line(Pages(Model(conn), NOW.date(), NOW), ["Tasks", ex.project],
                                                                             series, about=ex.project)]
    assert re.findall(r"^## (\S+)$", page, re.M) == ["2026-11"]
    linked = re.findall(r"\]\(\.\./(T\d{6})/Meeting\.md\)", page)
    assert sorted(linked) == sorted({series, *times, ex.kickoff, ex.weekly}) and len(linked) == len(set(linked))


def test_an_inner_projects_meetings_are_its_own(sample_root):
    from hub_example import make

    conn, root, fs = sample_root
    o = make(conn, root, fs)
    write_pages(Model(conn), root, fs, date(2026, 11, 26), datetime(2026, 11, 26, 9, 0))
    outage = read(root, "Tasks", o.outage, meeting_page.PROJECT_MEETINGS)
    assert f"../{o.weekly}/Meeting.md" not in outage
    assert f"Projects inside have their own: [Cooling tower rebuild](../{o.tower}/Project%20meetings.md)" in outage
    assert f"../{o.weekly}/Meeting.md" in read(root, "Tasks", o.tower, meeting_page.PROJECT_MEETINGS)
    tasks.set_project(conn, o.tower, False, at=datetime(2026, 11, 26, 9, 5), via="test")
    write_pages(Model(conn), root, fs, date(2026, 11, 26), datetime(2026, 11, 26, 9, 5))
    path = root / "Tasks" / o.tower / meeting_page.PROJECT_MEETINGS
    assert agent_pack.is_retired(path) and f"{o.tower} is no longer a project" in path.read_text(encoding="utf-8")
    assert f"../{o.weekly}/Meeting.md" in read(root, "Tasks", o.outage, meeting_page.PROJECT_MEETINGS)  # the outage's work now


# ---- Views\Meetings.md and the years ----
def test_the_meetings_view_and_a_year_retired_when_it_empties(sample_root, ex):
    conn, root, fs = sample_root
    series, times = regular(sample_root, ex)
    old = notes(sample_root, ex.project, "The old pump was pulled.", name="Pump pull", at=datetime(2025, 6, 3, 10, 0))
    write(conn, root, fs)
    page = read(root, "Views", "Meetings.md")
    assert page.startswith("# Meetings\n\n> Generated from docs.db on 2026-11-13 09:00.")
    assert "7 meetings: 2 regular, 2 times they met, 3 one-off; 0 with a transcript. Each line ends with its meeting page." in page
    coming = items(section(page, "## Coming up"))
    assert [x.split(" · ")[1] for x in coming] == [f"[Pump sync](../Tasks/{series}/Task.md)", "[Business team meeting](../Tasks/T000010/Task.md)"]
    assert coming[1] == ("- Tue 17 Nov · [Business team meeting](../Tasks/T000010/Task.md) · regular, weekly · 4 open agenda items · "
                         "[meeting page](../Tasks/T000010/Meeting.md)")
    assert len(items(section(page, "## Regular meetings"))) == 2
    recent = items(section(page, "## The last 30 days"))
    assert [x.split(" · ")[0] for x in recent] == ["- 2026-11-13", "- 2026-11-10", "- 2026-11-06", "- 2026-11-03"]
    assert section(page, "## By year").strip() == "[2026](Meetings/2026.md) (4 meetings) · [2025](Meetings/2025.md) (1 meeting)"
    year = read(root, "Views", "Meetings", "2025.md")
    assert year.startswith("# Meetings in 2025\n\n> Generated from docs.db on ") and "From [Meetings.md](../Meetings.md)." in year
    assert re.findall(r"^## (\S+)$", year, re.M) == ["2025-06"] and f"../../Tasks/{old.meeting}/Meeting.md" in year
    assert re.findall(r"^## (\S+)$", read(root, "Views", "Meetings", "2026.md"), re.M) == ["2026-11"]
    edits.discard_task(conn, root, fs, SETTINGS, old.meeting, "Made by mistake", NOW + timedelta(minutes=1))
    write(conn, root, fs, NOW + timedelta(minutes=2))  # discarding writes every page too
    path = root / "Views" / "Meetings" / "2025.md"
    assert agent_pack.is_retired(path) and "no meeting falls in 2025 any more" in path.read_text(encoding="utf-8")
    assert "[2025]" not in read(root, "Views", "Meetings.md")


# ---- a transcript's card ----
def test_a_transcripts_card_says_whose_it_is(sample_root, ex):
    conn, root, fs = sample_root
    added = transcripts.add_later(conn, root, fs, SETTINGS, ex.kickoff, SAID, datetime(2026, 11, 3, 12, 0))
    write_pages(Model(conn), root, fs, NOW.date(), NOW, all_cards=True)
    card = read(root, *file_cards.card_parts(added.document))
    rows = [x.split(" | ")[0] for x in card.split("\n") if x.startswith("| ")]
    assert rows[:4] == ["| Field", "| ID", "| Kind", "| Transcript of"]
    assert field(card, "Transcript of") == (f"[Cooling tower kickoff](../../Tasks/{ex.kickoff}/Task.md), 2026-11-03 · its "
                                            f"[meeting page](../../Tasks/{ex.kickoff}/Meeting.md)")
    assert field(card, "Text") == f"[extracted.txt](extracted.txt), {len(SAID):,} characters, read up to 2,000,000 characters"
    other = next(d for d in Model(conn).documents if d != added.document and root.joinpath(*file_cards.card_parts(d)).exists())
    assert not has_field(read(root, *file_cards.card_parts(other)), "Transcript of")


# ---- the links, and the index against the functions it stands for ----
def test_every_link_in_the_meeting_pages_resolves(sample_root, ex):
    conn, root, fs = sample_root
    regular(sample_root, ex)
    transcripts.add_later(conn, root, fs, SETTINGS, ex.kickoff, SAID, datetime(2026, 11, 3, 12, 0))
    folder = root.joinpath(*agent_pack.PACK_ROOT.parts, meeting_pack.FOLDER, ex.kickoff)
    fs.write_text(folder.joinpath(*meeting_pack.CLEAN.parts), "# Transcript, speakers named\n")
    fs.write_text(folder / meeting_pack.README, "# The pack\n")
    write(conn, root, fs)
    pages = [*(root / "Tasks").glob("*/Meeting.md"), *(root / "Tasks").glob("*/Project meetings.md"), root / "Views" / "Meetings.md",
             *(root / "Views" / "Meetings").glob("*.md")]
    assert len(pages) >= 15
    assert {str(p.relative_to(root)): broken_links(p) for p in pages if broken_links(p)} == {}


def test_the_index_gives_what_the_functions_it_stands_for_give(sample_root, ex):
    conn, root, fs = sample_root
    regular(sample_root, ex)
    transcripts.add_later(conn, root, fs, SETTINGS, ex.kickoff, SAID, datetime(2026, 11, 3, 12, 0))
    same(Model(conn), root)


def same(m: Model, root: Path) -> None:
    pages = Pages(m, NOW.date(), NOW)
    pages.data_root = root
    ix = meeting_page.index(pages)
    meetings = [x for x, t in m.tasks.items() if meeting_page.is_meeting(t)]
    for x in meetings:
        t = m.task(x)
        assert [c.id for c in meeting_page.holders(ix, m, x)] == [c.id for c in transcripts.holders(m, x)], x
        assert [d.id for d in meeting_page.transcripts_of(m, x)] == [d.id for d in transcripts.meeting_transcripts(m, x)], x
        assert meeting_page.day_of(ix, m, t) == meeting_pack.meeting_day(m, t), x
        made = meeting_page.made_by(m, x)
        assert made == meeting_page.made_by(m, x, ix.items.get(x, [])), x
    some = [t for t in m.tasks if not meeting_page.is_meeting(m.tasks[t])][:40]
    assert meeting_page.meetings_touching(m, some) == meeting_page.meetings_touching(m, some, ix.items)


# ---- a made-up root of meetings: its pages, and the timings ----
@dataclass
class Big:
    conn: object
    root: Path
    fs: SafeFS
    made: meetings_root.Root
    first_write: float


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    root = tmp_path_factory.mktemp("meetings") / "DocRepoData"
    root.mkdir()
    fs = SafeFS([root])
    conn = db.connect(fs, root)
    load_sample(conn)
    write_sample_files(conn, root, fs)
    capacity.rebuild_all(conn, date(2026, 10, 8), meetings_root.SETTINGS)
    prompts.write_defaults(fs, root)
    made = meetings_root.build(conn, root, fs)
    at = meetings_root.TODAY
    start = perf_counter()
    write_pages(Model(conn), root, fs, at.date(), at)
    yield Big(conn, root, fs, made, perf_counter() - start)
    conn.close()


def big_days() -> tuple[list[date], list[date]]:
    """The days the weekly meeting met, and the one-offs' days, oldest first."""
    weekly = [meetings_root.FIRST + timedelta(weeks=i) for i in range(meetings_root.WEEKS)]
    one_offs = [meetings_root.FIRST + timedelta(days=11 + 53 * j) for j in range(meetings_root.ONE_OFFS)]
    return weekly, one_offs


def test_the_big_roots_project_pages(big):
    r = big.made
    project = read(big.root, "Tasks", r.project, project_page.PROJECT_FILE)
    meetings = section(project, "## Meetings")
    assert meetings.startswith("\n177 meetings across the work, 6 with a transcript. Every one is in ")
    shown = items(meetings)
    assert len(shown) == meeting_page.PROJECT_ROWS and shown[0].startswith("- 2026-09-22 · [2026-09-22 Weekly pump sync](")
    page = read(big.root, "Tasks", r.project, meeting_page.PROJECT_MEETINGS)
    assert items(section(page, "## Regular meetings"))[0].startswith(f"- 2023-10-03 · [Weekly pump sync](../{r.series}/Task.md) · regular, weekly · ")
    months = re.findall(r"^## (\d{4}-\d{2})$", page, re.M)
    assert months == sorted(months, reverse=True) and months[0] == "2026-09" and months[-1] == "2023-10"
    linked = re.findall(r"\]\(\.\./(T\d{6})/Meeting\.md\)", page)
    assert len(linked) == len(set(linked)) == 177


def test_the_big_roots_meetings_view_and_years(big):
    r = big.made
    weekly, one_offs = big_days()
    page = read(big.root, "Views", "Meetings.md")
    assert "178 meetings: 2 regular, 156 times they met, 20 one-off; 6 with a transcript." in page
    coming = items(section(page, "## Coming up"))
    assert [x.split(" · ")[1] for x in coming] == [f"[Weekly pump sync](../Tasks/{r.series}/Task.md)",
                                                    "[Business team meeting](../Tasks/T000010/Task.md)"]
    assert [x.split(" · ")[0] for x in items(section(page, "## The last 30 days"))] == [
        f"- {d.isoformat()}" for d in reversed(weekly) if d >= meetings_root.TODAY.date() - timedelta(days=30)]
    years: dict[int, int] = {}
    for d in [*weekly, *one_offs]:
        years[d.year] = years.get(d.year, 0) + 1
    assert section(page, "## By year").strip() == " · ".join(
        f"[{y}](Meetings/{y}.md) ({n} meetings)" for y, n in sorted(years.items(), reverse=True))
    for y, n in years.items():
        year = read(big.root, "Views", "Meetings", f"{y}.md")
        assert len(items(year)) == n and all(x.startswith(f"- {y}-") for x in items(year))
    series = meeting_md(big.root, r.series)
    assert field(series, "Kind") == "Regular meeting, Weekly, met 156 times"
    each = [x.split(" · ")[0][2:] for x in items(section(series, "## Each time"))]
    assert each == [d.isoformat() for d in reversed(weekly)]


def test_the_big_roots_transcripts_and_links(big):
    r = big.made
    m = Model(big.conn)
    doc = r.transcripts[0]
    meeting = next(f.task for f in m.copies if f.document == doc)
    line = next(x for x in items(read(big.root, "Views", "Meetings", f"{meeting_page.day_of(meeting_page.index(Pages(m, meetings_root.TODAY.date(), meetings_root.TODAY)), m, m.task(meeting))[:4]}.md"))
                if f"Tasks/{meeting}/Meeting.md" in x)
    assert " · notes, transcript (300,000 characters) · " in line
    card = read(big.root, *file_cards.card_parts(doc))
    assert field(card, "Transcript of").startswith(f"[{m.task(meeting).title}](../../Tasks/{meeting}/Task.md), ")
    pages = [big.root / "Tasks" / x / "Meeting.md" for x in (r.series, meeting, r.times[0], r.one_offs[0])]
    pages += [big.root / "Tasks" / r.project / meeting_page.PROJECT_MEETINGS, big.root / "Views" / "Meetings.md",
              *(big.root / "Views" / "Meetings").glob("*.md")]
    assert {str(p.relative_to(big.root)): broken_links(p) for p in pages if broken_links(p)} == {}
    same(m, big.root)


def test_the_timings_on_the_big_root(big, capsys):
    """The whole write and a write with one time's id, printed for the release's Built record (decision 1188's
    timings). The gate, at most 100 ms over the release before on the same root, is the builder's, timed there too."""
    at = meetings_root.TODAY
    start = perf_counter()
    write_pages(Model(big.conn), big.root, big.fs, at.date(), at)
    whole = perf_counter() - start
    one = big.made.times[len(big.made.times) // 2]
    times = []
    for _ in range(5):
        start = perf_counter()
        write_pages(Model(big.conn), big.root, big.fs, at.date(), at, [one])
        times.append(perf_counter() - start)
    with capsys.disabled():
        print(f"\nmeetings root: first whole write {big.first_write:.2f} s, again {whole:.2f} s; "
              f"one time's id {sorted(times)[2] * 1000:.0f} ms (median of 5, best {min(times) * 1000:.0f} ms)")
    assert sorted(times)[2] < 1.0
