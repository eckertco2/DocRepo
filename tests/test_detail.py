"""The browse tool's pages, as the HTML its detail pane shows."""
from __future__ import annotations

import re
from datetime import date, datetime

import pytest

from docrepo import people, prompts, search, tasks
from docrepo.captures import read_content
from docrepo.config import Settings
from docrepo.detail import PageState, Pages
from docrepo.model import Model
from docrepo.save import CaptureDraft, FileRow, save_capture

TODAY = date(2026, 10, 8)


@pytest.fixture
def pages(sample_root):
    conn, root, _ = sample_root
    m = Model(conn)
    return Pages(m, TODAY, lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn)


def text(html: str) -> str:
    """The page's words, without tags, on one line."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ").replace("&#x27;", "'").split())


def links(html: str) -> list[str]:
    return re.findall(r'href="([^"]+)"', html)


def test_a_task_page(pages):
    """The visual overhaul's O9 (release 5.21, decisions 64 to 69): the task's story, top to bottom."""
    html = pages.task_page("T000008", PageState())
    words = text(html)
    assert words.startswith("Reactor impeller upgrade › Installation In progress Line 1 Strategic Plan Install and align")
    # Release 5.83 (the task pane review's R7): the status says its date, its age in the tooltip; a subtask row its date alone.
    order = ["Latest update Mon 5 Oct Procedure rev 2 approved. Waiting on the rigging plan.",
             "When Due Fri 30 Oct in 22 days Deadline too · Turnaround ends Starts Mon 19 Oct in 11 days",
             "Who Lead Me 8 h Assignees Tom Becker 60 h Mike Ortiz 60 h", "Subtasks 3 of 3 open New task under this one Rigging plan",
             "Details T000008 · Created Tue 22 Sep from C000005", "Captures 6 History 6 Summaries 1 Files 1 With subtasks ⇅ Oldest first",
             "This task September 2026", "Subtasks · 3"]
    at = [words.find(part) for part in order]
    assert -1 not in at and at == sorted(at), dict(zip(order, at))
    assert 'title="The latest update was written 3 days ago"' in html and 'title="Due Wed 14 Oct, in 6 days"' in html
    # one rule for time, two weights (R7, R10): no age in words but a tile's days, which carry their unit since release 5.183
    # (decision 857, "6 d")
    untiled = text(re.sub(r'<span class="(?:rel|caution|over)"[^>]*>.*?</span>', "", html))
    assert "3 days ago" not in words and "6 d" not in untiled and "<b>" not in html
    assert ">6 d</span>" in html
    for gone in ("Reminder", "—", "Subtasks Summaries", "SUBTASKS", "Scope:", "Order:", "Top-level task"):  # empty fields, the old tab and lines
        assert gone not in words, gone
    assert {"task:T000001", "person:P003", "label:Line%201", "fold:details", "menu:scope", "menu:order", "new:T000008", "tab:log",
            "chap:T000012"} <= set(links(html))
    assert 'src="avatar:me"' in html and 'src="avatar:TB"' in html and 'src="mark:ip"' in html and 'src="progress:0:3"' in html
    opened = pages.task_page("T000008", PageState(details=True))
    assert "ID T000008 Created Tue 22 Sep from C000005 Folder Tasks\\T000008" in text(opened) and "folder:T000008" in opened  # Start's in When


def test_the_page_shows_only_what_says_something(pages):
    """Decision 65: a deadline with no Due takes Due's place (M0003); a task with neither says No due date; a passed reminder
    is "ago"; a routine meeting counts to its next one, with hours per occurrence and its agenda before Details."""
    words = text(pages.task_page("T000002", PageState()))
    assert "When Deadline Sat 31 Oct in 23 days Verification walkthrough Who" in words and "No due date" not in words
    assert "Latest update Tue 1 Sep " in words and "5 weeks ago" not in words  # the Excel import's status: as old as the task
    assert "was written 5 weeks ago" in pages.task_page("T000002", PageState())
    words = text(pages.task_page("T000016", PageState()))
    assert "When Due No due date Reminder Wed 7 Oct yesterday Agenda Business team meeting Tue 13 Oct" in words
    assert "No update yet. Add one" in words and "update:T000016" in pages.task_page("T000016", PageState())
    words = text(pages.task_page("T000010", PageState()))
    assert "When Next meeting Tue 13 Oct in 5 days Who Lead Priya Shah 1.5 h per occurrence" in words
    assert words.index("Agenda 4 open Open agenda") < words.index("Details")
    assert "↻ Weekly Meeting" in words


def test_subtasks_closed_ones_and_the_description(pages, sample_root):
    """Decisions 66 and 67: the closed subtasks behind Show closed; a long description folds to its first 180 characters."""
    words = text(pages.task_page("T000001", PageState()))
    assert "Subtasks 3 of 4 open" in words and "Show 1 closed" in words and "Order spare mechanical seal" not in words.split("Details")[0]
    shown = text(pages.task_page("T000001", PageState(closed=True)))
    assert "Order spare mechanical seal" in shown.split("Details")[0] and "Hide closed" in shown
    conn, root, _ = sample_root
    tasks.update_task(conn, Settings(me="P001"), "T000017", at=datetime(2026, 10, 8, 9, 0), via="Browse tool",
                      description="Rails need to be painted red. " + "The rails by the stairs and the platform need it first. " * 4 + "Todd's on it.")
    m = Model(conn)
    p = Pages(m, TODAY, lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn)
    folded = p.task_page("T000017", PageState())
    assert "fold:desc" in folded and "Todd's on it" not in text(folded) and "…" in text(folded)
    assert "Todd's on it. Less" in text(p.task_page("T000017", PageState(desc=True)))


def test_the_wide_page_has_its_facts_on_the_right(pages):
    """Decision 69: from 760 px, When, Who and Details move into a rail, with Details open; narrow, When and Who stack."""
    main, rail = pages.task_page("T000008", PageState(), 900).split('class="rule"', 1)
    assert "Latest update" in main and "Subtasks" in main and "Captures" in main and "When" not in text(main)
    # The browse tool draws it in two parts, the notes page's editor between them (release 5.25).
    top, bottom = pages.task_page("T000008", PageState(), 900, "top"), pages.task_page("T000008", PageState(), 900, "bottom")
    assert "Captures" not in text(top) and "Folder" in text(top) and text(bottom).startswith("Captures 6 History")
    assert all(x in text(rail) for x in ("When Due Fri 30 Oct", "Who Lead", "Details ID T000008", "Folder"))
    assert '<td width="50%"' in pages.task_page("T000008", PageState(), 600)
    assert '<td width="50%"' not in pages.task_page("T000008", PageState(), 500)


def test_tabs_scopes_and_chapters(pages):
    log = text(pages.task_page("T000008", PageState(tab="log")))
    # The owner's updates (release 5.203, decisions 901 and 921); changes of state alone and the subtasks' milestones under
    # Show every change (902).
    assert "Procedure rev 2 approved" in log and "Work started" not in log and "↳ New task under this one" not in log
    assert log.endswith("Show every change")
    every = text(pages.task_page("T000008", PageState(tab="log", every_change=True)))
    assert "History 14" in every and "↳ New task under this one: Rigging plan · Mike Ortiz, due 14 Oct" in every
    assert every.endswith("Show updates only")
    closed = text(pages.task_page("T000008", PageState(tab="log", scope="self")))
    assert "Subtasks ·" not in closed and "This task" in closed  # the scope's name is its menu's
    assert log.count("History") == closed.count("History") and log.split("History ")[1][:2] != closed.split("History ")[1][:2]
    opened = text(pages.task_page("T000008", PageState(tab="log", chapters={"T000012"})))
    assert "Rigging plan In progress Lift study done" in opened and "Mike to write the rigging plan" in opened
    files = pages.task_page("T000001", PageState(tab="files"))
    assert "show:copy:" in files and "Impeller datasheet rev B.pdf" in text(files) and "⇅" not in text(files)
    old = text(pages.task_page("T000008", PageState(tab="subtasks")))  # a page left on the old Subtasks tab shows the raw text log
    assert "This task September 2026 Tue 22 Sep File · Started this task" in old
    sums = text(pages.task_page("T000001", PageState(tab="summaries")))
    assert sums.count("↗") >= 1  # entries from subtasks name the task they come from


def test_dates_in_words():
    from docrepo.dates import ago, days_words

    assert [days_words(date(2026, 10, d), TODAY) for d in (5, 7, 8, 9, 30)] == ["3 days overdue", "1 day overdue", "today", "tomorrow", "in 22 days"]
    assert [ago(date(2026, m, d), TODAY) for m, d in ((10, 8), (10, 7), (10, 5), (9, 1), (6, 1))] == [
        "today", "yesterday", "3 days ago", "5 weeks ago", "4 months ago"]


def test_newest_first_and_long_entries(pages, sample_root):
    conn, root, fs = sample_root
    long_text = "First sentence of a long note. " + "More words go here to make it long. " * 15
    save_capture(conn, root, fs, Settings(me="P001"), CaptureDraft(content=long_text, task="T000012", files=[FileRow("Spec sheet", "https://example.com/spec", "the spec")]),  # a capture (5.69)
                 datetime(2026, 10, 8, 15, 0))
    m = Model(conn)
    p = Pages(m, TODAY, lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn)
    # Captures (release 5.25, decision 104): the text is the notes page's to show; each entry links to its block there.
    page = p.task_page("T000012", PageState(scope="self"))
    assert "goto:T000012:C000026" in page and "More words go here" not in page
    conn.execute("UPDATE task_pages SET body = '' WHERE task = 'T000012'")
    off = Pages(Model(conn), TODAY, lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn).task_page("T000012", PageState(scope="self"))
    assert "Not on the notes page" in text(off) and "readd:T000012:C000026" in off
    newest = text(p.task_page("T000012", PageState(scope="self", order="new"))).split("Newest first", 1)[1]
    assert newest.index("First sentence of a long note") < newest.index("Mike to write the rigging plan")


def test_captured_content_is_shown_as_text_never_as_markup(sample_root):
    conn, root, fs = sample_root
    r = save_capture(conn, root, fs, Settings(me="P001"), CaptureDraft(content='<a href="task:T000001">click</a> <b>bold</b>'),
                     datetime(2026, 10, 8, 15, 0))
    m = Model(conn)
    html = Pages(m, TODAY, lambda cid: read_content(root, m.captures[cid]) or "").capture_page(r.capture_id, read_content(root, m.captures[r.capture_id]))
    assert "&lt;a href=&quot;task:T000001&quot;&gt;click&lt;/a&gt;" in html and "<b>bold</b>" not in html


def test_an_unfiled_capture_page(pages, sample_root):
    conn, root, _ = sample_root
    html = pages.capture_page("C000021", read_content(root, Model(conn).captures["C000021"]))
    words = text(html)
    assert words.startswith("Capture C000021 Steam trap survey quote Unfiled.")
    assert "What Save did Kept as an unfiled capture, to file later" in words and "Source Email" in words
    assert "Quote 4471.pdf D000003" in words and "Content text From:" in words


def test_a_filed_capture_page_says_what_save_did(pages, sample_root):
    conn, root, _ = sample_root
    words = text(pages.capture_page("C000017", read_content(root, Model(conn).captures["C000017"])))
    assert "What Save did Updated Vendor drawing package" in words and "Changes Due: 2026-10-16 → 2026-10-23" in words
    unreadable = text(pages.capture_page("C000017", None))
    assert "couldn't be read" in unreadable


def test_document_person_and_label_pages(pages):
    doc = text(pages.document_page("D000002"))
    assert "Installation procedure.docx" in doc and "Tasks Installation" in doc and "1 change in the raw text log of its tasks" in doc
    person = text(pages.person_page("P003"))
    assert "Tom Becker" in person and "Aliases Tom, Thomas" in person and "h this week" in person and "Agenda 1 open Open agenda" in person  # a section head since release 5.186
    me = text(pages.person_page("P001"))
    assert me.startswith("Person P001 Quick summary Me me")  # release 5.131: the quick summary's link beside the crumbs
    label = text(pages.label_page("Safety"))
    assert "Keywords" in label and "Rails need to be painted red inherited" in label


def test_capacity_detail(pages, sample_root):
    from docrepo import views

    conn, _, _ = sample_root
    weeks = views.capacity_weeks(TODAY)
    rows = views.capacity_grid(conn, pages.m, weeks)
    html = pages.capacity_detail(rows, weeks, ("P004", 2), ["T000017"], ["T000016"])
    words = text(html)
    assert words.startswith("Mike Ortiz, week of Mon 19 Oct Installation")
    assert "Unestimated (people, no hours): Rails need to be painted red" in words


def test_copy_prompt_sends_content_text_and_file_text(sample_root):
    conn, root, _ = sample_root
    m = Model(conn)
    general = prompts.DEFAULTS[0]
    blocks = prompts.task_blocks(general, m, "T000009", content_of=lambda cid: read_content(root, m.captures[cid]) or "")
    assert blocks == [("Latest raw text log entry (C000017)", "Vendor drawings came in late, so the package is now due Oct 23.")]
    report = prompts.DEFAULTS[2]
    blocks = prompts.task_blocks(report, m, "T000008", content_of=lambda cid: "", file_text_of=lambda d: search.extracted_text(root, d))
    assert any(label == "Text of Installation procedure.docx" and "7. Alignment" in body for label, body in blocks)
    every = prompts.SummaryType("all.md", "All", ("raw_text_all",), "self", "Summarize.")
    labels = [label for label, _ in prompts.task_blocks(every, m, "T000008", content_of=lambda cid: "x")]
    assert labels[0].startswith("Raw text log, Installation, 2026-09-22 10:31") and any("Installation procedure.docx changed" in x for x in labels)


def test_release_59_fields_on_the_pages(sample_root):
    """Release 5.9: a person's email, group and role; a task's Plant event and reference fields; a parent label's page."""
    conn, root, _ = sample_root
    tasks.update_task(conn, Settings(me="P001"), "T000012", at=datetime(2026, 10, 8, 9, 0), via="Browse tool", plant_event=True,
                      references={"Work order #": "48213"})
    people.add_label(conn, "Production line")
    people.update_label(conn, "Line 1", parent="Production line")
    m = Model(conn)
    pages = Pages(m, TODAY, lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn)
    assert "Email tom.becker@example.com Group Maintenance Role Planner" in text(pages.person_page("P003"))
    task = text(pages.task_page("T000012", PageState()))
    assert "In progress Plant event" in task and "Work order # 48213" in task
    parent = text(pages.label_page("Production line"))
    assert "Labels under it Line 1" in parent and "a heading: tasks get one of its labels, not it" in parent
    assert text(pages.label_page("Line 1")).startswith("Label › Production line Quick summary Line 1 Under Production line")


def test_the_page_in_parts(pages):
    """Release 5.84 (the task pane review's T2), made calmer in release 5.113 (the task panel plan): the head with the
    facts grid in place of the chips and the fact line, each section's summary (its count, its command at the right),
    its few words when closed and its body, the history with Captures and Summaries only, the Files section, and no
    rail on a wide page."""
    from docrepo.detail import split_section

    assert split_section('<p class="sec">Subtasks<span class="secx"> <span class="rel">3 of 4</span></span></p><table>x</table>') ==         ('<span class="rel">3 of 4</span>', "<table>x</table>")
    parts = pages.task_parts("T000008", PageState())
    head = text(parts["head"])
    # The path, the title and the description, then the grid: Status and When's rows on the left, Who's and Labels on the right.
    assert head.startswith("Reactor impeller upgrade › Installation Install and align the new impeller")
    assert "State In progress Due Fri 30 Oct in 22 days Deadline too" in head and "Starts Mon 19 Oct in 11 days" in head
    assert "Lead Me 8 h Assignees Tom Becker 60 h Mike Ortiz 60 h Labels Line 1 , Strategic Plan" in head
    grid = parts["head"].split("<table", 1)[1]
    assert 'href="state:T000008"' in parts["head"] and 'class="rel"' not in grid and 'class="sub"' not in grid  # one size in the grid
    assert (parts["status_name"], parts["status_when"], parts["status_age"]) == ("Latest update", "Mon 5 Oct", "3 days ago")
    assert "Procedure rev 2 approved" in parts["status_body"]
    # The History behind the card (release 5.203, decisions 901, 902 and 921): its count is the updates it shows, Show every
    # change the rest, Work started (a change of state alone) among them.
    assert parts["status_log_summary"] == "2 updates" and "Procedure rev 2 approved" in text(parts["status_log"])
    assert "Work started" not in text(parts["status_log"])
    assert "Added to the agenda" not in text(parts["status_log"]) and "history:every" in parts["status_log"]
    every = pages.task_parts("T000008", PageState(every_change=True))
    assert every["status_log_summary"] == f"{len(pages.stories.story('T000008'))} changes" and "Added to the agenda" in text(every["status_log"])
    assert text(parts["subtasks_summary"]) == "3 of 3 open New task under this one" and "Rigging plan" in text(parts["subtasks"]) and "Subtasks" not in text(parts["subtasks"])
    assert parts["subtasks_short"] == "3 of 3 open" and 'align="right"' in parts["subtasks_summary"]  # the command at the right
    assert "when_who" not in parts and "rail" not in parts  # When and who is the grid now
    assert parts["details_short"] == "" and "ID T000008" in text(parts["details"]) and "Folder" in text(parts["details"])
    history = text(parts["history"])
    assert history.startswith("Captures 6 Summaries 1 With subtasks") and "History" not in history and "Files 1" not in history  # the tabs
    # Each file once (release 5.145): the saved procedure, not its original as well; since release 5.278 (decision 1333) its
    # old version folded under it (decision 1321), so one row, "1 older".
    assert parts["history_short"] == "6 captures" and parts["files_short"] == "1" and text(parts["files_summary"]) == "1 Find files"  # release 5.98
    assert "1 older" in text(parts["files"])
    assert "to search, preview and open" not in text(parts["files"])  # Find files is the section's command, not a line in it
    assert "key_dates" not in parts or parts["key_dates"] == ""  # nothing in them
    wide = pages.task_parts("T000008", PageState(), 900)
    assert "rail" not in wide and "Folder" in text(wide["details"]) and 'width="760"' in wide["head"]  # the grid stops widening
    narrow = pages.task_parts("T000008", PageState(), 500)
    assert "Labels Line 1" in text(narrow["head"]) and 'width="50%"' not in narrow["head"]  # one column
    done = next(t for t in pages.m.tasks.values() if t.state == "Closed")  # a closed task says so in its grid
    assert f"Closed {pages.long(done.closed)}" in text(pages.task_parts(done.id, PageState())["head"])
    meeting = text(pages.task_parts("T000010", PageState())["head"])
    assert "Next meeting" in meeting and "Meeting " not in meeting.split("Next meeting")[0]  # its dates say it's a meeting


# ---- release 5.185 (the redesign's decision 859): the task page ----
def test_status_actions(pages, sample_root):
    """The status card's commands: Log progress… alone on an open task, Got it first while it waits; none on a closed task, a
    discarded one or a collection. The card's words end with them as links, or leave them out for the buttons."""
    from dataclasses import replace

    from docrepo import waits

    m = pages.m
    t = m.task("T000008")
    assert [w for _, w, _ in pages.status_actions(t)] == ["Log progress…"]
    assert pages.status_actions(t)[0][0] == "progress:T000008"
    assert pages.status_parts(t)[3].endswith("Log progress…</a></span>") and "Log progress…" not in pages.status_parts(t, acts=False)[3]
    parts = pages.task_parts("T000008", PageState())
    assert parts["status_actions"] == "\t".join(pages.status_actions(t)[0]) and "Log progress…" not in parts["status_body"]
    for gone in (replace(t, state="Closed"), replace(t, discarded="2026-10-01T09:00:00"), replace(t, collection=True)):
        assert pages.status_actions(gone) == [] and "Log progress…" not in pages.status_parts(gone)[3]
    conn = sample_root[0]
    waits.start(conn, m, "T000008", at="2026-10-08T09:00:00", line="Asked Mike for the drawings", on=["P004"], follow_up=None, via="test")
    waiting = Pages(Model(conn), TODAY, pages.content_of, "P001", conn)
    acts = waiting.status_actions(waiting.m.task("T000008"))
    assert [w for _, w, _ in acts] == ["Got it", "Log progress…"] and acts[0][0] == "gotit:T000008"
    shown = waiting.task_parts("T000008", PageState())["status_actions"].split("\n")
    assert [line.split("\t")[1] for line in shown] == ["Got it", "Log progress…"]


def test_section_commands_are_grey(pages):
    """A section's command at its head's right is a grey command (class cmd), never the accent: every task's every section.
    One exception, as board 1 of the meeting processing mock draws it: Process with Copilot… (Prepare for Copilot… until
    release 5.297) on a meeting's Summary head, in the accent (class cmdgo; release 5.287, decision 1258), and only a
    meeting's: on another task's it fails here."""
    seen = set()
    for task_id in pages.m.tasks:
        parts = pages.task_parts(task_id, PageState())
        for key, html in parts.items():
            if key.endswith("_summary"):
                for m in re.finditer(r"<a [^>]*>", html):
                    seen.add(key)
                    if m.group().startswith('<a href="prepare:') and key == "summary_summary" and pages.m.tasks[task_id].meeting:
                        assert html[m.end():].startswith('<span class="cmdgo">Process with Copilot'), (task_id, key, html)
                        continue
                    assert html[m.end():].startswith('<span class="cmd">'), (task_id, key, html)
    assert {"agenda_summary", "subtasks_summary", "files_summary", "summary_summary"} <= seen  # the sample has no meeting under a task


def test_the_grids_names_read_as_text(pages):
    """In the facts grid a person and an agenda are links in the text's colour; a tie's task, inside its sentence, stays a link
    in the accent (decision 844: a link inside a sentence is one of the accent's jobs)."""
    for t in pages.m.tasks.values():
        grid = pages.facts_grid(t)
        for m in re.finditer(r'<a href="(person|agenda):[^"]*"[^>]*>', grid):
            assert grid[m.end():].startswith('<span class="tl">'), (t.id, grid)
    tied = next((t for t in pages.m.tasks.values() if t.ties), None)
    if tied is not None:
        grid = pages.facts_grid(tied)
        source = next(iter(tied.ties.values())).source
        m = re.search(rf'<a href="task:{source}"[^>]*>', grid)
        assert m and not grid[m.end():].startswith("<span")
    on = next(t for t in pages.m.tasks.values() if pages.m.agendas_on(t.id))
    assert re.search(r'<a href="(person|task|agenda):[^"]*"[^>]*><span class="tl">', pages.facts_grid(on).split("Agenda")[-1])


# ---- release 5.186 (the redesign's decision 860): the other pages ----
def test_the_other_pages_use_the_grid(pages):
    """The capture, person, document, label and tagged label pages take the task page's facts grid, and a capture's content
    text is the page's body under a section's head, with no band."""
    m = pages.m
    capture = next(c for c in m.captures.values() if not c.discarded)
    shown = [pages.capture_page(capture.id, "Words of the capture."), pages.person_page("P003"), pages.document_page("D000002"),
             pages.label_page("Line 1")]
    if m.tagged and m.tagged.by_key:
        shown.append(pages.tagged_page(next(iter(m.tagged.by_key))))
    for html in shown:
        assert 'class="gk"' in html and 'class="k"' not in html
    page = shown[0]
    assert '<p class="sec">Content text' in page
    words = page.index("Words of the capture.")
    assert 'class="box"' not in page[:words] or page.rfind("</table>", 0, words) > page.rfind('class="box"', 0, words)


def test_links_on_the_other_pages(pages):
    """Decision 844's rule on the other pages: a name that opens an item reads as text, a command is grey, a link inside a
    sentence stays in the accent."""
    person = pages.person_page("P003")
    tasks = person.split(">Leads<")[1].split("</table>")[0]  # Leads and Assigned: their tasks as names
    assert re.search(r'<a href="task:[^"]+"[^>]*><span class="tl">', tasks) and not re.search(r'<a href="task:[^"]+"[^>]*>[^<]', tasks)
    assert re.search(r'<a href="summary:person:P003"[^>]*><span class="cmd">Quick summary', person)
    assert re.search(r'<a href="agenda:P003"[^>]*><span class="cmd">Open agenda', person)
    label = pages.label_page("Line 1")
    assert re.search(r'<a href="summary:label:[^"]+"[^>]*><span class="cmd">Quick summary', label)
    assert re.search(r'<a href="task:[^"]+"[^>]*><span class="tl">', label)
    made = next(c for c in pages.m.captures.values() if c.created_task and c.task)  # "Created … under …", a sentence
    did = pages.what_save_did(made)
    assert re.search(r'<a href="task:[^"]+"[^>]*>[^<]', did)
