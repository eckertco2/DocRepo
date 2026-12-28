"""The generated files against the mockup's examples.md: Task.md, Contents.md and capture.md."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from conftest import example_block

from docrepo import tasks
from docrepo.captures import capture_md
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.pages import Pages, rel_link, write_pages
from docrepo.sample import SAMPLE_AS_OF, read_sample

TODAY = SAMPLE_AS_OF.date()


@pytest.mark.parametrize("task_id", ["T000008", "T000010", "T000015"])
def test_task_page(sample_conn, task_id):
    model = Model(sample_conn)
    page = Pages(model, TODAY, SAMPLE_AS_OF).task_page(model.task(task_id))
    assert page == example_block(f"Tasks/{task_id}/Task.md")


def test_contents_page(sample_conn):
    from docrepo import stock_headings

    # With Settings' stock headings as they ship, whose line examples.md has since release 5.167 (release 5.169's).
    assert Pages(Model(sample_conn), TODAY, SAMPLE_AS_OF, stock=stock_headings.DEFAULTS).contents_page() == example_block("Contents.md")


@pytest.mark.parametrize("capture_id", ["C000020", "C000017", "C000014", "C000024", "C000003", "C000021"])
def test_capture_md(sample_conn, capture_id):
    content = {c["id"]: c["content"] for c in read_sample()["captures"]}[capture_id]
    assert capture_md(Model(sample_conn), capture_id, content) == example_block(f"Captures/{_folder(capture_id)}/capture.md")


def _folder(capture_id: str) -> str:
    saved = {c["id"]: c["at"] for c in read_sample()["captures"]}[capture_id]
    return f"{saved[:4]}/{saved[5:7]}/{capture_id}"


def test_capture_md_after_filing(sample_conn):
    sample_conn.execute("UPDATE captures SET filed_to = 'T000003', filed = '2026-10-08 14:05:00' WHERE id = 'C000021'")
    content = {c["id"]: c["content"] for c in read_sample()["captures"]}["C000021"]
    assert capture_md(Model(sample_conn), "C000021", content) == example_block("Captures/2026/10/C000021/capture.md, after filing")


def test_a_filed_capture_leaves_the_unfiled_list(sample_conn):
    sample_conn.execute("UPDATE captures SET filed_to = 'T000003', filed = '2026-10-08 14:05:00' WHERE id = 'C000021'")
    model = Model(sample_conn)
    assert [c.id for c in model.unfiled_captures()] == ["C000022", "C000023"]
    assert "C000021" in [e.capture.id for e in model.raw_log_of("T000003") if e.capture]


def test_relative_links():
    assert rel_link(["Tasks", "T000008"], ["Tasks", "T000001", "Task.md"]) == "../T000001/Task.md"
    assert rel_link(["Tasks", "T000008"], ["Captures", "2026", "10", "C000013", "capture.md"]) == "../../Captures/2026/10/C000013/capture.md"
    assert rel_link([], ["Tasks", "T000001", "Task.md"]) == "Tasks/T000001/Task.md"
    assert rel_link(["Tasks", "T1"], ["Tasks", "T1", "Files", "a (b).pdf"]) == "Files/a%20%28b%29.pdf"


def test_write_pages_skips_pages_whose_only_change_is_the_date(sample_conn, data_root, fs):
    model = Model(sample_conn)
    # Every Task.md, Contents.md and, since release 5.169, Views\Stock headings.md. Since release 5.254
    # (the agent map) also each project's Project.md and Project files.md (six projects in the sample),
    # Views\Projects.md, the data root's AGENTS.md and each placed document's card (four documents); and
    # (decision 1188) each project's Project meetings.md, the sample's one meeting's Meeting.md (T000010, a regular
    # meeting that hasn't met) and Views\Meetings.md, with no year's page, as the sample has no one-off and no time it met.
    # Since release 5.261 the agent's six files beside AGENTS.md: the workspace, the reader agent and four skills. Since
    # release 5.263 eight, the sorter agent and its skill too, and Views\Unfiled emails.md (the sample has no unfiled
    # email with an email row, so it says so). Since release 5.285 nine, the sorter's prompt file too. Since release
    # 5.288 sixteen, the meeting agents' four files and three prompt files too. Since release 5.310 twenty-one, the email
    # agent's prompt file (5.299) and the meeting agents' four skills too.
    # Since release 5.318 three more, the task agent's file, its prompt file and its skill.
    projects = len(model.project_ids())
    assert projects == 6
    meetings = [x for x, t in model.tasks.items() if t.meeting]
    assert meetings == ["T000010"]
    assert write_pages(model, data_root, fs, TODAY, SAMPLE_AS_OF) == len(model.tasks) + 2 + 3 * projects + 1 + 1 + 4 + 1 + 1 + 1 + 21 + 3 + 6  # + 3: the task agent's (5.318); + 6: meeting-process's (5.319)
    assert (data_root / "Tasks" / "T000008" / "Task.md").read_text(encoding="utf-8") == example_block("Tasks/T000008/Task.md")
    assert write_pages(model, data_root, fs, TODAY, datetime(2026, 10, 8, 9, 0)) == 0
    tasks.update_task(sample_conn, Settings(), "T000012", at=datetime(2026, 10, 8, 9, 5), via="Browse tool", current_status="Sling drawing done.")
    written = write_pages(Model(sample_conn), data_root, fs, TODAY, datetime(2026, 10, 8, 9, 5))
    # T000012's page; its parent's subtasks table and Contents.md don't show the status. Since release
    # 5.254 its project's Project.md too (Recent activity); Views\Projects.md shows only the day, already today.
    assert written == 2
    assert "Sling drawing done." in (data_root / "Tasks" / "T000012" / "Task.md").read_text(encoding="utf-8")


def test_a_whole_write_writes_the_agents_files_and_a_write_with_ids_doesnt(sample_conn, data_root, fs):
    """Release 5.261 (decision 1171): the workspace, the reader agent and its skills beside AGENTS.md, on a whole write;
    since release 5.263 the sorter agent and its skill too, eight files; since release 5.285 the sorter's prompt file, nine;
    since release 5.288 the meeting agents' files and prompt files, sixteen; since release 5.299 the email agent's prompt
    file, seventeen; since release 5.310 the meeting agents' four skills, twenty-one."""
    from docrepo import agent_files

    files = [data_root / name for name in agent_files.templates()]
    write_pages(Model(sample_conn), data_root, fs, TODAY, SAMPLE_AS_OF, ["T000012", "T000008"])
    assert not any(f.exists() for f in files)
    write_pages(Model(sample_conn), data_root, fs, TODAY, SAMPLE_AS_OF)
    assert all(f.exists() for f in files) and len(files) == 21 + 3 + 6  # the task agent's three (5.318), meeting-process's six (5.319)


def test_titles_with_brackets_and_pipes_stay_readable(sample_conn):
    sample_conn.execute("UPDATE tasks SET title = 'Check [A|B] guards' WHERE id = 'T000012'")
    page = Pages(Model(sample_conn), TODAY, SAMPLE_AS_OF).task_page(Model(sample_conn).task("T000008"))
    assert "| T000012 | [Check \\[A\\|B\\] guards](../T000012/Task.md) |" in page


def test_days_until_due_on_the_page_follows_today(sample_conn):
    model = Model(sample_conn)
    page = Pages(model, date(2026, 11, 2), SAMPLE_AS_OF).task_page(model.task("T000008"))
    assert "| Due | 2026-10-30 (3 d overdue) |" in page


def test_plant_events_and_reference_fields_on_the_page(sample_conn):
    """Release 5.9 (M0028, M0034): a Plant event row after State, and each reference field after Deadline."""
    tasks.update_task(sample_conn, Settings(me="P001"), "T000012", at=SAMPLE_AS_OF, via="Browse tool", plant_event=True,
                      references={"Work order #": "48213"})
    model = Model(sample_conn)
    page = Pages(model, TODAY, SAMPLE_AS_OF).task_page(model.task("T000012"))
    # Since release 5.220 its project comes before Parents.
    assert "| State | In progress |\n| Kind | Single task |\n| Plant event | Yes |\n| Project | [Reactor impeller upgrade](../T000001/Task.md) |\n| Parents |" in page
    assert "| Deadline | None |\n| Work order # | 48213 |\n" in page
