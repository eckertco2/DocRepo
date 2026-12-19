"""The progress report (release 5.294, the design workspace's ``docs/mods/reports-handover-plan.md``, decisions 1440 to
1445), with no Qt, over the made-up sample data: its blocks as Activity groups them, each section and when it's left out,
a decision, a key date done and an ask's wait, what's next leaving out routine work and meetings, a report on one task
with a project inside it, Markdown and HTML saying the same, a report kept never over another, and Since the last
report. The sample's today is Thursday 8 October 2026. Every name here is made up."""
from __future__ import annotations

import re
from datetime import date, datetime
from html import unescape

import pytest

from docrepo import activity, tasks, waits
from docrepo import progress_report as pr
from docrepo.activity import Filter
from docrepo.captures import read_content
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.save import CaptureDraft, save_capture

TODAY = date(2026, 10, 8)
WEEK = activity.window("week", TODAY)  # Mon 5 Oct to Thu 8 Oct
SETTINGS = Settings(me="P001")
REACTOR, VERIFY, Q4, HOLIDAY = "T000001", "T000002", "T000003", "T000016"
INSTALLATION, RIGGING, CONTRACTOR = "T000008", "T000012", "T000019"
TOM = "P003"


@pytest.fixture
def env(sample_root):
    return sample_root


def model(env) -> Model:
    return Model(env[0])


def by_title(blocks: list[pr.Block]) -> dict[str, pr.Block]:
    return {b.title: b for b in blocks}


# ---- the blocks (decision 1441) ----
def test_by_project_a_block_each_in_activitys_order_not_in_a_project_last(env):
    m = model(env)
    blocks = pr.make(m, TODAY, WEEK, "top")
    act = activity.Activity(m, TODAY)
    lines = [x for x in act.lines(*WEEK) if x.task]
    assert [b.title for b in blocks] == [g.name for g in act.groups(lines, "top")]
    assert blocks[0].title == "Reactor impeller upgrade" and blocks[0].task == REACTOR
    assert blocks[-1].title == pr.NOT_IN_A_PROJECT and blocks[-1].task is None
    assert not any(b.title == "Not filed yet" for b in blocks)  # a capture not filed yet is on no task


def test_by_person_a_block_each_as_activity_shows_them(env):
    blocks = by_title(pr.make(model(env), TODAY, WEEK, "person"))
    assert {"Me", "Mike Ortiz", "Todd", "No one"} <= set(blocks)
    assert all(b.task is None and not b.head for b in blocks.values())  # a person's block has no state line
    assert "New task: Rails need to be painted red" in blocks["Todd"].happened


def test_people_and_labels_narrow_it_but_what_doesnt(env):
    blocks = pr.make(model(env), TODAY, WEEK, "top", Filter(people=("P006",), kinds=("email",)))
    assert [b.title for b in blocks] == ["Verification walkthrough readiness"]
    assert "New task: Rails need to be painted red" in blocks[0].happened  # What's Emails didn't hide it


def test_no_grouping_is_one_block(env):
    blocks = pr.make(model(env), TODAY, WEEK, "none")
    assert [b.title for b in blocks] == [pr.EVERYTHING] and blocks[0].task is None
    assert pr.title_of(model(env), "none") == "everything shown"


# ---- the sections (decision 1442) ----
def test_a_task_blocks_first_line_is_its_state_and_latest_update(env):
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert reactor.head.startswith("In progress · “Impeller arrived on site on 1 Oct.")
    assert reactor.head.endswith("(Thu 1 Oct)")
    holiday = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Holiday coverage schedule"]
    assert holiday.head == "Not started"  # no update: its state alone


def test_what_happened_new_tasks_updates_and_the_rest_counted(env):
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert "New task: Rigging plan" in reactor.happened
    assert any(x.startswith("Update on Installation: “Procedure rev 2 approved.") and x.endswith("(Mon 5 Oct)") for x in reactor.happened)
    assert reactor.happened[-1].startswith("Also ") and "1 document" in reactor.happened[-1]
    assert [name for name, _ in reactor.sections()] == [pr.HAPPENED, pr.NEXT]  # nothing waiting or overdue: left out
    assert reactor.next == ["Book the alignment contractor, due Fri 9 Oct", "Rigging plan, due Wed 14 Oct"]


def test_a_closed_task_and_its_own_latest_update_said_once(env):
    conn, root, fs = env
    at = datetime(2026, 10, 7, 9, 0)
    tasks.update_task(conn, SETTINGS, RIGGING, at=at, via="Browse tool", state="Closed")
    tasks.update_task(conn, SETTINGS, REACTOR, at=at, via="Browse tool", current_status="Lift done; alignment next.")
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert "Closed: Rigging plan" in reactor.happened
    assert reactor.head == "In progress · “Lift done; alignment next.” (Wed 7 Oct)"
    assert not any("Lift done" in x for x in reactor.happened)  # it's the block's first line already
    assert not any(x.startswith("Rigging plan") for x in reactor.next)  # closed: not next


def test_a_decision_dated_in_the_window(env):
    conn, root, fs = env
    before = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"].happened[-1]
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="**decision, we go with the 50 t crane. It's cheaper.", task=RIGGING),
                 datetime(2026, 10, 7, 11, 0))
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="**decision, an old one.", task=RIGGING), datetime(2026, 9, 30, 11, 0))
    m = model(env)
    reactor = by_title(pr.make(m, TODAY, WEEK, "top", content_of=lambda cid: read_content(root, m.captures[cid])))["Reactor impeller upgrade"]
    said = [x for x in reactor.happened if x.startswith("Decision:")]
    assert said == ["Decision: We go with the 50 t crane. It's cheaper (Rigging plan, Wed 7 Oct)"]
    assert reactor.happened[-1] == before  # its capture is said as the decision, not counted again as a note


def test_a_key_date_done(env):
    conn = env[0]
    at = datetime(2026, 10, 6, 15, 0)
    tasks.set_key_dates(conn, INSTALLATION, [tasks.KeyDateRow("2026-10-05", "2026-10-06", "Trial lift")], at=at, via="test")
    key = tasks.key_date_rows(conn, INSTALLATION)[0].id
    tasks.set_key_date_done(conn, key, True, at=at, via="test")
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert any(x.startswith("Key date done on Installation: Trial lift") and x.endswith("(Tue 6 Oct)") for x in reactor.happened)


def test_key_dates_ahead_are_whats_next(env):
    conn = env[0]
    tasks.set_key_dates(conn, INSTALLATION, [tasks.KeyDateRow(None, "2026-10-12", "Crane on site"),
                                             tasks.KeyDateRow(None, "2026-11-30", "Far off")],
                        at=datetime(2026, 10, 6, 15, 0), via="test")
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert reactor.next == ["Book the alignment contractor, due Fri 9 Oct", "Installation: Crane on site, by Mon 12 Oct",
                            "Rigging plan, due Wed 14 Oct"]


def test_an_asks_wait_in_its_own_words(env):
    conn = env[0]
    waits.start(conn, Model(conn), INSTALLATION, at="2026-10-05 09:00:00", line="Asked Tom Becker for an update", on=[TOM],
                follow_up=None, via="test")
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert reactor.waiting == ["Installation: Asked Tom Becker for an update, since Mon 5 Oct"]
    waits.start(conn, Model(conn), CONTRACTOR, at="2026-10-06 09:00:00", line="", on=[TOM], follow_up=date(2026, 10, 7), via="test")
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert reactor.waiting[-1] == "Book the alignment contractor: Waiting on Tom Becker, no reply since Tue 6 Oct"
    tasks.update_task(conn, SETTINGS, INSTALLATION, at=datetime(2026, 10, 7, 9, 0), via="Browse tool", state="Parked")
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert reactor.waiting[0] == "Installation: Asked Tom Becker for an update, since Mon 5 Oct"  # parked keeps its wait
    assert not any(x.startswith("Installation") for x in reactor.next + reactor.overdue)


def test_overdue_oldest_first(env):
    monday = date(2026, 10, 12)
    reactor = pr.make(model(env), monday, activity.window("last", monday), scope=REACTOR)[0]
    assert reactor.overdue == ["Book the alignment contractor, due Fri 9 Oct"]
    # Due in the next 14 days, soonest first: Installation's 30 Oct is past them, and Update area 3 guard drawings, due
    # 23 Oct too, is another project's.
    assert reactor.next == ["Rigging plan, due Wed 14 Oct", "Draft monitoring plan, due Fri 23 Oct", "Vendor drawing package, due Fri 23 Oct"]


def test_routine_tasks_meetings_and_plant_events_are_left_out_of_whats_next_and_overdue(env):
    conn = env[0]
    conn.execute("UPDATE tasks SET meeting = 1 WHERE id = ?", (RIGGING,))
    conn.execute("UPDATE tasks SET plant_event = 1 WHERE id = ?", (CONTRACTOR,))
    conn.commit()
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert not any(x.startswith(("Rigging plan", "Book the alignment contractor")) for x in reactor.next)
    conn.execute("UPDATE tasks SET meeting = 0, plant_event = 0, recurrence = 'Weekly' WHERE id = ?", (CONTRACTOR,))
    conn.commit()
    reactor = by_title(pr.make(model(env), TODAY, WEEK, "top"))["Reactor impeller upgrade"]
    assert not any(x.startswith("Book the alignment contractor") for x in reactor.next)


# ---- a report on one task (decision 1443) ----
def test_a_task_and_everything_under_it_by_the_projects_inside_it(env):
    conn = env[0]
    tasks.set_project(conn, INSTALLATION, True, at=datetime(2026, 9, 1, 9, 0), via="test")
    blocks = pr.make(model(env), TODAY, WEEK, "top", scope=REACTOR)
    assert [b.title for b in blocks] == ["Reactor impeller upgrade", "Installation"]  # the task's own block first
    reactor, installation = blocks
    assert "New task: Rigging plan" in installation.happened and "New task: Rigging plan" not in reactor.happened
    assert installation.next == ["Book the alignment contractor, due Fri 9 Oct", "Rigging plan, due Wed 14 Oct"]
    assert not any("Rigging plan" in x for x in reactor.next)  # the project inside says it
    assert pr.title_of(model(env), "top", REACTOR) == "Reactor impeller upgrade"


def test_a_task_whose_project_is_above_it_heads_its_own_block(env):
    blocks = pr.make(model(env), TODAY, WEEK, "top", scope=INSTALLATION)
    assert [b.title for b in blocks] == ["Installation"]
    assert blocks[0].head.startswith("In progress · “Procedure rev 2 approved.")
    assert "New task: Rigging plan" in blocks[0].happened
    assert not any("Vendor drawing package" in x for x in blocks[0].next)  # not under it


def test_a_task_with_nothing_in_the_window_still_has_its_block(env):
    blocks = pr.make(model(env), TODAY, activity.window("range", TODAY, date(2026, 1, 1), date(2026, 1, 2)), scope=HOLIDAY)
    assert [b.title for b in blocks] == ["Holiday coverage schedule"] and blocks[0].head == "Not started"


# ---- what it says (decision 1442's form) ----
def test_markdown_and_html_say_the_same_with_no_table(env):
    blocks = pr.make(model(env), TODAY, WEEK, "top")
    md = pr.markdown(blocks, WEEK, TODAY, "by project")
    html = pr.html(blocks, WEEK, TODAY, "by project")
    assert md.startswith("## Progress report: by project\n\nMon 5 Oct to Thu 8 Oct\n\n### Reactor impeller upgrade\n")
    assert "**What happened**\n\n- New task: Rigging plan" in md and "|" not in md
    assert html.startswith("<h2>Progress report: by project</h2>") and "<table" not in html
    md_words = [re.sub(r"^(#+ |- |\*\*)|\*\*$", "", x) for x in md.splitlines() if x]
    html_words = [unescape(re.sub(r"<[^>]+>", "", x)) for x in html.splitlines() if re.sub(r"<[^>]+>", "", x)]
    assert md_words == html_words


def test_html_is_escaped(env):
    b = pr.Block("Pumps <A&B>", happened=["New task: Check <seal>"])
    html = pr.html([b], WEEK, TODAY, "by project")
    assert "<h3>Pumps &lt;A&amp;B&gt;</h3>" in html and "<li>New task: Check &lt;seal&gt;</li>" in html


def test_nothing_happened(env):
    span = (date(2026, 1, 5), date(2026, 1, 6))
    assert pr.make(model(env), TODAY, span, "top") == []
    assert "Nothing happened from Mon 5 Jan to Tue 6 Jan." in pr.markdown([], span, TODAY, "by project")


# ---- kept in Reports, and Since the last report (decisions 1444 and 1445) ----
def test_keep_never_overwrites_and_names_it_by_what_its_of(env):
    _conn, root, fs = env
    at = datetime(2026, 10, 8, 16, 5)
    first = pr.keep(fs, root, "## One\n", at, "Rigging: plan?")
    second = pr.keep(fs, root, "## Two", at, "Rigging: plan?")
    assert first.name == "2026-10-08 1605 Progress report Rigging- plan-.md"
    assert second.name == "2026-10-08 1605 Progress report Rigging- plan- (2).md"
    assert first.read_text(encoding="utf-8") == "## One\n" and second.read_text(encoding="utf-8") == "## Two\n"
    assert first.parent == root / pr.REPORTS


def test_the_last_report_is_read_from_the_names_alone(env):
    _conn, root, fs = env
    assert pr.last_report(root) is None
    pr.keep(fs, root, "x", datetime(2026, 10, 2, 9, 0), "by project")
    pr.keep(fs, root, "x", datetime(2026, 10, 6, 17, 30), "Reactor impeller upgrade")
    fs.write_text(root / pr.REPORTS / "2026-10-07 notes.md", "not a report")
    assert pr.last_report(root) == date(2026, 10, 6)


def test_since_the_last_report_is_a_window(env):
    assert activity.window("since", TODAY, last_report=date(2026, 10, 6)) == (date(2026, 10, 7), TODAY)
    assert activity.window("since", TODAY, last_report=TODAY) == (TODAY, TODAY)  # kept today: today
    assert activity.window("since", TODAY) == activity.window("week", TODAY)  # none kept: This week
    assert ("since", "Since the last report") in activity.WINDOWS


def test_the_name_is_in_one_place():
    assert pr.MENU == f"{pr.NAME}…" and pr.heading("by project") == f"{pr.NAME}: by project"
    assert pr.NAME == "Progress report"  # decision 1440, the owner's to confirm
