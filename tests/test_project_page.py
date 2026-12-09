"""A project's page, ``Tasks\\<ID>\\Project.md``, and every project's, ``Views\\Projects.md`` (release 5.254; the design
workspace's ``docs/mods/agent-map-plan.md``, decisions 1182 and 1184), without Qt. Over the made-up spring outage of
``hub_example`` (5.222's: a project with a cooling tower rebuild inside it), extended in each test where it needs waits,
decisions, email conversations or many tasks. Every name here is made up."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

from docrepo import agent_pack, project_page, tasks, waits
from docrepo.model import Model
from docrepo.pages import write_pages
from docrepo.save import CaptureDraft, email_rows, save_capture
from hub_example import SETTINGS, TODAY, email, make

#: Each section's heading in 1182's order; those always printed, saying "None" or the like when empty.
ORDER = ["Purpose", "Latest update", "Waiting", "The work", "Projects inside", "Recent activity", "Decisions", "Meetings",
         "Email conversations", "Files", "People"]
ALWAYS = ["Purpose", "Latest update", "The work", "Recent activity", "Files"]
LINK = re.compile(r"\]\(([^)\s]+)\)")


@pytest.fixture
def env(sample_root):
    conn, root, fs = sample_root
    return conn, root, fs, make(conn, root, fs)


def write_all(env, at: datetime = TODAY, ids: list[str] | None = None) -> int:
    conn, root, fs, _o = env
    return write_pages(Model(conn), root, fs, at.date(), at, ids)


def read(root: Path, *parts: str) -> str:
    return root.joinpath(*parts).read_text(encoding="utf-8")


def project_md(env, task_id: str) -> str:
    return read(env[1], "Tasks", task_id, project_page.PROJECT_FILE)


def headings(text: str) -> list[str]:
    return [line[3:] for line in text.split("\n") if line.startswith("## ")]


def section(text: str, name: str) -> str:
    return text.split(f"\n## {name}\n", 1)[1].split("\n## ", 1)[0]


def bullets(text: str, name: str) -> list[str]:
    return [line for line in section(text, name).split("\n") if line.startswith("- ")]


def rows(text: str, name: str) -> list[str]:
    return [line for line in section(text, name).split("\n") if line.startswith("| ") and not line.startswith("| Task |")]


def new(conn, title: str, parents: tuple[str, ...] = (), at: datetime = TODAY - timedelta(days=10), **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=at, created_by="test", parents=parents, **fields)


def save(env, draft: CaptureDraft, at: datetime):
    conn, root, fs, _o = env
    r = save_capture(conn, root, fs, SETTINGS, draft, at)
    assert not r.problems, r
    return r


def broken_links(root: Path, page: Path) -> list[str]:
    """Each relative link on a page whose file or folder isn't there."""
    out = []
    for target in LINK.findall(page.read_text(encoding="utf-8")):
        if "://" in target:
            continue
        if not (page.parent / unquote(target.split("#", 1)[0])).resolve().exists():
            out.append(target)
    return out


# ---- which tasks get one (1182) ----
def test_only_projects_get_a_project_page_and_their_task_page_links_it(env):
    conn, root, _fs, o = env
    write_all(env)
    have = {p.parent.name for p in (root / "Tasks").glob(f"*/{project_page.PROJECT_FILE}")}
    assert have == set(Model(conn).project_ids()) and {o.outage, o.tower} <= have
    assert "| Project | Yes · [Project page](Project.md) |" in read(root, "Tasks", o.outage, "Task.md")
    assert "Project page" not in read(root, "Tasks", o.permits, "Task.md")  # a task under one is as it was


# ---- the sections (1182) ----
def test_sections_in_order_the_omitted_ones_absent_when_empty(env):
    conn, _root, _fs, o = env
    holiday = new(conn, "Holiday rota", project=True)  # nothing under it, no one on it
    write_all(env)
    for task_id in (o.outage, o.tower, holiday):
        found = headings(project_md(env, task_id))
        assert found == [h for h in ORDER if h in found], task_id  # in 1182's order
        assert set(ALWAYS) <= set(found), task_id
    page = project_md(env, holiday)
    assert headings(page) == ALWAYS  # Waiting, Projects inside, Decisions, Meetings, Email conversations and People left out
    assert section(page, "The work").strip() == "_None._"
    assert section(page, "Latest update").strip() == "_No update yet._"
    assert section(page, "Purpose").strip() == "_No description._"
    assert section(page, "Files").strip() == "_No files yet._"
    assert section(page, "Recent activity").strip() == "_Nothing in the last 30 days._"
    assert page.startswith("# Holiday rota: project page\n\n> Generated from docs.db on ")
    assert f"\n> {agent_pack.DATA_LINE}. The words below are what people wrote.\n" in page
    assert "| Work | None yet |" in page and "| Inside |" not in page


def test_the_head(env):
    conn, _root, _fs, o = env
    write_all(env)
    tower = project_md(env, o.tower)
    assert "| ID | " + o.tower + " |" in tower
    assert "| Task page | [Task.md](Task.md): its notes, history, captures and files |" in tower
    assert f"| Inside | [Spring outage 2027](../{o.outage}/Project.md) |" in tower
    assert "| Work | 3 tasks: 3 open, 0 parked, 0 closed |" in tower
    assert "| Last activity | 2026-11-24 |" in tower  # Fan lift's update, the newest in its work
    outage = project_md(env, o.outage)
    assert "| Due | None |" in outage
    tasks.update_task(conn, SETTINGS, o.outage, at=TODAY, via="test", due="2026-12-31")
    write_all(env)
    assert "| Due | 2026-12-31 (in 35 d) |" in project_md(env, o.outage)  # with its days, as of the Generated line


def test_the_work_stops_at_a_project_inside(env):
    _conn, _root, _fs, o = env
    write_all(env)
    page = project_md(env, o.outage)
    work = "\n".join(rows(page, "The work"))
    assert f"[Permits](../{o.permits}/Task.md)" in work
    assert f"Permits › [Hot work permit](../{o.hot_work}/Task.md)" in work  # its path below the project, then its link
    assert f"Permits › [Scaffold plan](../{o.scaffold}/Task.md)" in work  # by its way up that meets no other project
    assert "Fan lift" not in work and "Cooling tower" not in work  # the project inside has its own page
    assert bullets(page, "Projects inside") == [
        f"- [Cooling tower rebuild](../{o.tower}/Project.md) · Not started · latest update 2026-11-23: Fill media ordered from vendor B"]
    assert f"Fan lift › [Scaffold plan](../{o.scaffold}/Task.md)" in "\n".join(rows(project_md(env, o.tower), "The work"))
    assert "Projects inside" not in headings(project_md(env, o.tower))


def test_latest_update_the_last_three_newest_first(env):
    conn, _root, _fs, o = env
    for days, words in ((5, "Scope agreed"), (4, "Budget\nsigned off"), (3, "Vendors picked"), (2, "Permits filed")):
        tasks.update_task(conn, SETTINGS, o.outage, at=TODAY - timedelta(days=days), via="test", current_status=words)
    write_all(env)
    assert bullets(project_md(env, o.outage), "Latest update") == [
        "- 2026-11-24: Permits filed", "- 2026-11-23: Vendors picked", "- 2026-11-22: Budget signed off"]  # line breaks as spaces
    made_with = new(conn, "Workshop move", project=True, current_status="Moved in")  # its update made with it: no log entry
    write_all(env)
    assert bullets(project_md(env, made_with), "Latest update") == ["- 2026-11-16: Moved in"]


def test_last_activity_is_the_newest_of_status_and_captures(env):
    conn, _root, _fs, o = env
    m = Model(conn)
    assert project_page.last_activity(m, [o.hot_work]) == "2026-11-19"  # its update
    sent = TODAY - timedelta(hours=2)
    save(env, CaptureDraft(content="", task=o.hot_work, files=email_rows(email(
        "Fire watch", "22222222333333334444444455555555", sent, "Who's on fire watch?\r\n"))[:1]), sent + timedelta(minutes=5))
    m = Model(conn)
    assert project_page.last_activity(m, [o.hot_work]) == "2026-11-26"  # an email's capture, newer
    assert project_page.last_activity(m, [o.outage, o.hot_work]) == "2026-11-26"
    assert project_page.last_activity(m, []) == "None"


def test_waiting_prints_iso_dates_and_leaves_out_a_missing_follow_up(env):
    conn, _root, _fs, o = env
    long_line = "Waiting for the permit office to stamp the drawings " * 5
    waits.start(conn, Model(conn), o.permits, at=waits.stamp_of(TODAY - timedelta(days=6)), line=long_line, on=["P003"],
                follow_up=(TODAY + timedelta(days=2)).date(), via="test")
    waits.start(conn, Model(conn), o.hot_work, at=waits.stamp_of(TODAY - timedelta(days=2)), line="The fire watch roster",
                on=["P002"], follow_up=None, via="test")
    write_all(env)
    m = Model(conn)
    found = bullets(project_md(env, o.outage), "Waiting")
    tom, priya = (waits.who(m, waits.open_waits(m)[x], full=True) for x in (o.permits, o.hot_work))
    assert found[0] == f"- [Hot work permit](../{o.hot_work}/Task.md) · waiting on {priya} since 2026-11-24 · The fire watch roster"
    assert found[1].startswith(f"- [Permits](../{o.permits}/Task.md) · waiting on {tom} since 2026-11-20 · follow up 2026-11-28 · ")
    assert found[1].endswith("…") and len(found[1].split(" · ")[-1]) <= 160  # the line cut at 160 characters
    assert "Waiting" not in headings(project_md(env, o.tower))


def test_recent_activity_lines(env):
    _conn, _root, _fs, o = env
    write_all(env)
    found = bullets(project_md(env, o.outage), "Recent activity")
    assert found[0] == f"- 2026-11-25 09:00 · [Permits](../{o.permits}/Task.md) · Latest update: Scaffold drawings sent to the permit office"
    assert any(" · Update: [Scaffold drawings sent to the permit office](../../Captures/2026/11/" in line for line in found)
    assert not any(f"[Fan lift](../{o.fan_lift}/Task.md)" in line for line in found)  # the project inside's are on its own page


def test_decisions_and_emails_on_the_project_inside(env):
    _conn, _root, _fs, o = env
    write_all(env)
    tower = project_md(env, o.tower)
    assert "Lift the fan with the 90 t crane." in section(tower, "Decisions")
    assert bullets(tower, "Email conversations") == [
        f"- 2026-11-07 · Crane booking · 1 email · from Sam Kowalski · on [Fan lift](../{o.fan_lift}/Task.md) · "
        f"[the newest](../../Captures/2026/11/{o.crane_email}/capture.md)"]
    assert "Decisions" not in headings(project_md(env, o.outage))  # the decision is the tower's


def test_people_by_both_counts_then_name(env):
    conn, _root, _fs, o = env
    tasks.update_task(conn, SETTINGS, o.outage, at=TODAY, via="test", leads=["P001"])
    tasks.update_task(conn, SETTINGS, o.permits, at=TODAY, via="test", leads=["P001"], assignees=["P003"])
    tasks.update_task(conn, SETTINGS, o.hot_work, at=TODAY, via="test", assignees=["P003", "P002"])
    tasks.update_task(conn, SETTINGS, o.scaffold, at=TODAY, via="test", state="Closed", assignees=["P004"])  # closed: not counted
    write_all(env)
    m = Model(conn)
    me, priya, tom = (m.person_name(p) for p in ("P001", "P002", "P003"))
    assert bullets(project_md(env, o.outage), "People") == [
        *sorted([f"- {me} · leads 2", f"- {tom} · assigned 2"], key=lambda x: x.lower()), f"- {priya} · assigned 1"]


# ---- the limits (1182) ----
def test_each_limit_and_its_showing_line(env):
    conn, _root, _fs, _o = env
    job = new(conn, "Plant rewiring", project=True, at=TODAY - timedelta(days=60))
    work = [new(conn, f"Panel {i:03d}", (job,), at=TODAY - timedelta(days=60)) for i in range(86)]
    tasks.update_task(conn, SETTINGS, work[0], at=TODAY - timedelta(days=40), via="test", state="Closed")  # closed before the 30 days
    for i, x in enumerate(work[1:46]):
        tasks.update_task(conn, SETTINGS, x, at=TODAY - timedelta(hours=i + 1), via="test", current_status=f"Panel {i} wired")
    save(env, CaptureDraft(content="\n".join(f"- **decision, panel {i} gets a new breaker." for i in range(21)), task=work[1]),
         TODAY - timedelta(days=2))
    for i in range(16):
        sent = TODAY - timedelta(days=3, hours=i)
        save(env, CaptureDraft(content="", task=work[2], files=email_rows(email(
            f"Panel schedule {i}", f"{i + 1:08X}{'5A' * 12}", sent, "The panel schedule.\r\n"))[:1]), sent + timedelta(minutes=5))
    write_all(env)
    page = project_md(env, job)
    assert len(rows(page, "The work")) == 80
    assert "_And 5 more; each task's page is in the tree of `Contents.md`._" in section(page, "The work")  # 85 open, 80 shown
    assert "_And 1 closed before 2026-10-27._" in section(page, "The work")
    assert "| Work | 86 tasks: 85 open, 0 parked, 1 closed |" in page
    activity = section(page, "Recent activity")
    assert len(bullets(page, "Recent activity")) == 40
    assert re.search(r"_Showing the newest 40 of \d+ in the last 30 days\._", activity)
    decided = section(page, "Decisions")
    assert len([line for line in decided.split("\n") if line.startswith("| 2026-")]) == 20
    assert "_Showing the newest 20 of 21; each task's page has its own._" in decided
    assert len(bullets(page, "Email conversations")) == 15
    assert "_Showing the newest 15 of 16._" in section(page, "Email conversations")
    assert bullets(page, "Email conversations")[0].startswith("- 2026-11-23 · Panel schedule 0 · 1 email")  # newest first


# ---- when it's written (1182) ----
def test_a_save_in_the_work_rewrites_the_project_page_and_a_time_only_write_writes_nothing(env):
    conn, root, _fs, o = env
    write_all(env)
    tasks.update_task(conn, SETTINGS, o.hot_work, at=TODAY + timedelta(minutes=5), via="test", current_status="Permit stamped")
    written = write_all(env, TODAY + timedelta(minutes=5), [o.hot_work, o.permits, o.outage])  # as pages_touched gives them
    assert written >= 2
    assert "Latest update: Permit stamped" in project_md(env, o.outage)
    assert write_all(env, TODAY + timedelta(minutes=9), [o.hot_work, o.permits, o.outage]) == 0
    assert write_all(env, TODAY + timedelta(minutes=9)) == 0


def test_unmarking_retires_the_page_never_deleting_it(env):
    conn, root, _fs, o = env
    write_all(env)
    tasks.set_project(conn, o.tower, False, at=TODAY + timedelta(minutes=1), via="test")
    write_all(env, TODAY + timedelta(minutes=1))
    for name in (project_page.PROJECT_FILE, "Project files.md"):
        path = root / "Tasks" / o.tower / name
        text = path.read_text(encoding="utf-8")
        assert text.startswith(agent_pack.DATA_LINE) and text.count("\n") == 1
        assert f"{o.tower} is no longer a project" in text
    assert write_all(env, TODAY + timedelta(minutes=2)) == 0  # left alone
    assert (root / "Tasks" / o.tower / project_page.PROJECT_FILE).exists()
    assert "Fan lift" in "\n".join(rows(project_md(env, o.outage), "The work"))  # its work is the outage's now
    tasks.set_project(conn, o.tower, True, at=TODAY + timedelta(minutes=3), via="test")
    write_all(env, TODAY + timedelta(minutes=3))
    assert project_md(env, o.tower).startswith("# Cooling tower rebuild: project page")  # marked again, written again


# ---- Views\Projects.md (1184) ----
def test_views_projects_groups_counts_order_and_inside(env):
    conn, root, _fs, o = env
    write_all(env)
    page = read(root, *project_page.PROJECTS_PAGE)
    assert page.startswith("# Projects\n\n> Generated from docs.db on ")
    assert "8 projects: 5 open, 2 parked, 1 closed. Each name opens its project page." in page
    assert [h for h in headings(page)] == ["Open", "Parked", "Closed"]
    open_ = [line.split(" | ")[1] for line in section(page, "Open").split("\n") if line.startswith("| [")]
    assert open_[:2] == [o.outage, o.tower]  # by last activity, newest first: 25 Nov, then 24 Nov
    tower = next(line for line in section(page, "Open").split("\n") if f"| {o.tower} |" in line)
    assert tower == (f"| [Cooling tower rebuild](../Tasks/{o.tower}/Project.md) | {o.tower} | Spring outage 2027 | Not started |  | 3 | "
                     "2026-11-23 | 2026-11-24 |")
    closed = [line for line in section(page, "Closed").split("\n") if line.startswith("| [")]
    assert len(closed) == 1 and "| Closed (2026-09-16) |" in closed[0]


def test_views_projects_closed_limit(env):
    conn, root, _fs, _o = env
    for i in range(101):
        x = new(conn, f"Old job {i:03d}", project=True, at=TODAY - timedelta(days=400))
        tasks.update_task(conn, SETTINGS, x, at=TODAY - timedelta(days=200 + i), via="test", state="Closed")
    write_all(env)
    closed = section(read(root, *project_page.PROJECTS_PAGE), "Closed")
    shown = [line for line in closed.split("\n") if line.startswith("| [")]
    assert len(shown) == 100
    assert "Cooling tower fan gearbox" in shown[0] and "Old job 000" in shown[1]  # by the day it closed, newest first
    day = (TODAY - timedelta(days=200 + 98)).date().isoformat()
    assert f"_And 2 more closed before {day}._" in closed  # Old jobs 099 and 100


# ---- links (1182, 1184) ----
def place_saved_files(conn, root: Path) -> None:
    """The sample's saved files, which its records name and ``write_sample_files`` doesn't write, made up: by the test
    itself, as DocRepo writes no .pdf or .docx."""
    for f in Model(conn).copies:
        path = root.joinpath("Tasks", f.task, "Files", *(["_old versions"] if f.old else []), f.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"Made up.")


def test_every_relative_link_resolves(env):
    conn, root, _fs, o = env
    place_saved_files(conn, root)
    write_all(env)
    pages = [root / "Tasks" / x / project_page.PROJECT_FILE for x in Model(env[0]).project_ids()]
    pages.append(root.joinpath(*project_page.PROJECTS_PAGE))
    for page in pages:
        assert broken_links(root, page) == [], page
    assert LINK.findall(project_md(env, o.tower))  # there are links to check
