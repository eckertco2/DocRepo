"""Release 5.203, a History of updates (the design workspace's ``docs/mods/notes-history-plan.md``, decisions 901 to 905),
without Qt: the History shows how a task began and its updates in the owner's words (decision 921, of the memos of
2026-12-01, took the changes of state out), with Show every change for the rest; every other reader of the status log, Task.md's History among them, still sees every row;
and an update whose capture brought an email, files or links has a mark in place of its note link, naming them. Every
name here is made up."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pytest

from docrepo import capacity, db, detail, edits, priorities, progress, sent_watch, tasks, waits
from docrepo.captures import read_content
from docrepo.config import Settings
from docrepo.detail import PageState, Pages
from docrepo.model import Model
from docrepo.pages import write_task_page
from docrepo.sample import load_sample
from docrepo.save import Attachment, CaptureDraft, EmailItem, FileRow, save_capture
from docrepo.stories import Event, Stories, history

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)
INSTALL, RIGGING, CONTRACTOR, MIKE = "T000008", "T000012", "T000019", "P004"


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, AT.date(), SETTINGS)
    yield c, data_root, fs
    c.close()


def pages(env) -> Pages:
    conn, root, _ = env
    m = Model(conn)
    return Pages(m, AT.date(), lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn)


def text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ").split())


def update(env, line: str, at: datetime, task: str = INSTALL, **more) -> str:
    conn, root, fs = env
    return save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=line, task=task, types={"update"},
                                                               update={"current_status": line}, **more), at).capture_id or ""


@pytest.fixture
def worked(env):
    """Installation worked a while: an update, a Today entry, a reminder, a wait, a priority, Parked and back, and a
    subtask closed."""
    conn, root, fs = env
    update(env, "Crane booked for Tuesday", AT)
    edits.add_to_today(conn, root, fs, INSTALL, "", AT + timedelta(minutes=5))
    tasks.update_task(conn, SETTINGS, INSTALL, at=AT + timedelta(minutes=10), via="Browse tool", reminder="2026-10-12")
    waits.start(conn, Model(conn), INSTALL, at=waits.stamp_of(AT + timedelta(minutes=15)), line="Asked Mike for the sling sizes", on=[MIKE],
                follow_up=date(2026, 10, 13), via="Log progress")
    priorities.place(conn, INSTALL, "high", at=AT + timedelta(minutes=20), via="Priorities view")
    tasks.update_task(conn, SETTINGS, INSTALL, at=AT + timedelta(minutes=25), via="Browse tool", state="Parked")
    tasks.update_task(conn, SETTINGS, INSTALL, at=AT + timedelta(minutes=30), via="Browse tool", state="In progress")
    tasks.update_task(conn, SETTINGS, CONTRACTOR, at=AT + timedelta(minutes=35), via="Browse tool", state="Closed")
    return env


# ---- what the History shows (decisions 901 and 921) ----
def test_the_history_keeps_the_owners_updates_and_how_it_began(worked):
    p = pages(worked)
    story = p.stories.story(INSTALL)
    shown = history(story)
    words = [(e.kind, e.state_words, e.main) for e in shown]
    assert words[0][0] == "created" and ("update", "", "Crane booked for Tuesday") in words
    assert all(e.said for e in shown if e.kind == "update")  # the owner's words only (decision 921)
    assert not [w for _, w, _ in words if w]  # Parked and back by the circle: changes of state alone, under Show every change
    assert all(e.kind != "sub" for e in shown) and all(not e.facts for e in shown if e.kind == "update")  # no subtasks or other changes
    assert shown[0].facts == story[0].facts  # how it began, whole: what it was made with
    everything = text(p.story_list(story, p.log_item, PageState()))
    for gone in ("Parked", "Picked back up", "Added to Today.", "Reminder set for", "Waiting:", "Ranked High", "Subtask closed",
                 "New task under this one", "Added to the agenda"):
        assert gone in everything, gone
        assert gone not in text(p.story_list(shown, p.log_item, PageState())), gone
    assert history(story, every=True) == story  # Show every change: the whole story, as before (decision 902)


def test_an_update_in_words_is_kept_with_its_other_changes_left_out(env):
    """An Update that also put the task on Today keeps its words; the Today entry is under Show every change."""
    cid = update(env, "Rigging plan approved **today", AT, RIGGING)
    shown = history(pages(env).stories.story(RIGGING))
    e = next(e for e in shown if e.via == cid)
    assert e.said and e.facts == [] and e.main.startswith("Rigging plan approved")


def test_a_change_with_no_words_of_the_owners_isnt_an_update(env):
    events = [Event("2026-10-08 09:00:00", "created"), Event("2026-10-08 09:10:00", "update", main="Pump notes", facts=["Due date moved to Fri 23 Oct."]),
              Event("2026-10-08 09:20:00", "update", facts=["Reminder cleared."]), Event("2026-10-08 09:30:00", "sub", task=RIGGING, verb="Subtask closed"),
              Event("2026-10-08 09:40:00", "update", state="Closed", state_words="Closed", facts=["Reminder cleared."]),
              Event("2026-10-08 09:50:00", "update", main="Seal fitted", said=True)]
    shown = history(events)
    assert [e.at[11:16] for e in shown] == ["09:00", "09:50"]  # a Note's words with a date aren't an update, nor Closed alone (921)
    assert events[4].facts == ["Reminder cleared."]  # the story itself is left as it was


def test_a_change_of_state_with_the_owners_words_keeps_its_chip():
    """Log progress on Closed with words: the update is kept, with its state chip, its other changes left out (decision 921)."""
    events = [Event("2026-10-08 09:00:00", "created"),
              Event("2026-10-08 09:40:00", "update", main="Seal fitted, pump back in service", state="Closed", state_words="Closed",
                    facts=["Reminder cleared."], said=True)]
    shown = history(events)
    assert [e.state_words for e in shown] == ["", "Closed"] and shown[1].facts == []


# ---- every other reader sees every row (decision 903) ----
def test_the_status_log_and_task_md_keep_every_row(worked):
    conn, root, fs = worked
    m = Model(conn)
    rows = m.status_log_of(INSTALL)
    assert {"Agenda", "Reminder", "Waiting", "Priority", "State", "Current status"} <= {e.field for e in rows}
    stories = Stories(m, AT.date(), lambda _cid: "")
    assert len(stories.log(INSTALL)) == len(rows) and any(u.others for u in stories.updates(INSTALL))
    write_task_page(m, root, fs, INSTALL, AT.date(), AT)
    md = (root / "Tasks" / INSTALL / "Task.md").read_text(encoding="utf-8").split("## History", 1)[1]
    assert len([x for x in md.splitlines() if x.startswith("- ")]) >= len(rows)
    for word in ("Reminder", "Waiting", "Priority", "Agenda"):
        assert word in md, word


# ---- the counts and Show every change (decision 902) ----
def test_the_counts_count_what_is_shown(worked):
    p = pages(worked)
    story, shown = p.stories.story(INSTALL), history(p.stories.story(INSTALL))
    parts = p.task_parts(INSTALL, PageState())
    n = sum(e.kind == "update" for e in shown)  # the fold counts the updates, how it began not among them (decision 921)
    assert parts["status_log_summary"] == f"{n} update{'s' if n != 1 else ''}" and text(parts["status_log"]).endswith("Show every change")
    assert 'href="history:every"' in parts["status_log"] and f"{len(story) - len(shown)} more" in parts["status_log"]
    every = p.task_parts(INSTALL, PageState(every_change=True))
    assert every["status_log_summary"] == f"{len(story)} changes" and 'href="history:updates"' in every["status_log"]
    ids = p.m.scope_ids(INSTALL, "self")
    assert p.history_counts(ids)["log"] == len(shown) and p.history_counts(ids, PageState(every_change=True))["log"] == len(story)
    tab = text(p.task_page(INSTALL, PageState(tab="log", scope="self")))
    assert f"History {len(shown)}" in tab and tab.endswith("Show every change")


def test_nothing_left_out_means_no_link(env):
    p = pages(env)
    html, words = p.history_log("T000004", PageState())  # made, and nothing since: nothing else to show
    assert words == "History" and "history:" not in html


def test_no_update_yet_still_opens_on_how_it_began(env):
    p = pages(env)
    html, words = p.history_log(RIGGING, PageState())  # made, and work started by the circle: no update of the owner's yet
    assert words == "History" and 'href="history:every"' in html and "1 more" in html


# ---- the mark beside an update that brought something (decision 904) ----
def test_log_progress_with_an_attached_file_and_a_sent_email_gets_a_mark_naming_both(env):
    conn, root, fs = env
    attached = EmailItem("Lift study", "Mike Ortiz", "2026-10-08 08:40", "Me", "The study is attached.",
                         attachments=[Attachment("Lift study.pdf", data=b"%PDF-1.4 made up", size=16)])
    done = progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="Sent Mike the lift points", on=[MIKE],
                                 follow_up=date(2026, 10, 12), at=AT, email=progress.Email("Lift points for review"), attached=attached)
    picture, said = detail.brought(Model(conn), done.capture)
    assert picture == "ft:mail" and said.splitlines() == ["Email: Lift study — from Mike Ortiz",
                                                         "Email: Log progress's own, its sent copy not on the task yet", "Lift study.pdf"]
    t = next(t for t in Model(conn).t_mails if t.id == done.t_mail)
    sent_watch.save_sent(conn, root, fs, SETTINGS, t, EmailItem("Lift points for review", "Me", "2026-10-08 09:01", "Mike Ortiz", "Points B and D."), AT)
    html, _ = pages(env).history_log(RIGGING, PageState())
    line = next(x for x in html.split("<p>") if "Sent Mike the lift points" in x)
    assert f'href="capture:{done.capture}"' in line and 'src="ft:mail"' in line and ">note<" not in line
    tip = re.search(r'title="([^"]*)"', line).group(1).split("&#10;")
    assert tip == ["Email: Lift study — from Mike Ortiz", "Email: Lift points for review — from Me, sent by DocRepo", "Lift study.pdf",
                   f"Open the capture, {done.capture}"]


def test_a_logged_email_with_nobody_waited_on_is_found_by_its_time(env):
    conn, root, fs = env
    done = progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="Sent the plan round", on=[], follow_up=None, at=AT,
                                 email=progress.Email("Rigging plan"))
    m = Model(conn)
    assert done.wait is None and [t.id for t in detail.progress_mails(m, m.captures[done.capture])] == [done.t_mail]
    assert detail.brought(m, done.capture)[0] == "ft:mail"


def test_files_and_links_get_a_paperclip_and_an_update_with_nothing_keeps_its_note_link(env, tmp_path):
    conn, _, _ = env
    sheet = tmp_path / "Sling sizes.xlsx"
    sheet.write_bytes(b"made up")
    with_files = update(env, "Sling sizes checked", AT, RIGGING, files=[FileRow("Sling sizes.xlsx", str(sheet), description="Sizes for the two lifts"),
                                                                        FileRow("Crane vendor", "https://example.com/cranes")])
    plain = update(env, "Lift points marked", AT + timedelta(minutes=5), RIGGING)
    m = Model(conn)
    picture, said = detail.brought(m, with_files)
    # Files, then links; a link with its second line, its host here, since release 5.270.
    assert picture == "lk:attach" and said.splitlines() == ["Sling sizes.xlsx — Sizes for the two lifts", "Crane vendor — example.com"]
    assert detail.brought(m, plain) == ("", "")
    html, _ = pages(env).history_log(RIGGING, PageState())
    lines = {x.split(" <a", 1)[0]: x for x in html.split("<p>")[1:]}
    assert 'src="lk:attach"' in lines["Sling sizes checked"] and ">note<" not in lines["Sling sizes checked"]
    assert f'href="capture:{plain}"' in lines["Lift points marked"] and ">note<" in lines["Lift points marked"] and "<img" not in lines["Lift points marked"]


def test_the_t_mail_kind_is_log_progress_own():
    assert detail.PROGRESS_MAIL == progress.KIND
