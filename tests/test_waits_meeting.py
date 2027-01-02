"""Release 5.345, a wait on a meeting (the design workspace's docs/mods/log-invite-plan.md, decisions 1755 to 1760), without
Qt: schema 39 from a version 38 root, the two reminders in turn, what ends it, and how it reads by the day. Every name and
meeting here is made up."""
from __future__ import annotations

import sqlite3
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from docrepo import capacity, db, edits, lists, msg, preview, progress_report, sort_apply, split, task_tile, tasks, waits, workspace
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.project_page import _waiting
from docrepo.pages import Pages
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, email_rows, save_capture
from msg_builder import FakeEmail, build

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)  # a Thursday
TODAY = AT.date()
MEETING = date(2026, 10, 15)  # the Thursday after
T_2 = date(2026, 10, 13)
RIGGING = "T000012"
MIKE = "P004"
SUBJECT = "Lift plan review"
ROOTS = Path(__file__).parent / "fixtures" / "roots"


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, TODAY, SETTINGS)
    yield c, data_root, fs
    c.close()


def reminder(conn) -> str | None:
    return Model(conn).task(RIGGING).reminder


def set_reminder(conn, day: str | None, at: datetime = AT - timedelta(days=1), **more) -> None:
    tasks.update_task(conn, SETTINGS, RIGGING, at=at, via="test", reminder=day, **more)


def on_meeting(conn, remind: date | None = T_2, day: date = MEETING, clock: str = " 10:00", at: datetime = AT, line: str = "") -> int:
    """A wait on the meeting, its Reminder set as Log progress sets it."""
    m = Model(conn)
    first = waits.reminder_for(m, RIGGING, remind or day)
    if first != m.task(RIGGING).reminder:
        tasks.update_task(conn, SETTINGS, RIGGING, at=at, via="Log progress", reminder=first)
    return waits.start(conn, m, RIGGING, at=waits.stamp_of(at), line=line or waits.meeting_line(SUBJECT, day.isoformat() + clock, at.date()), on=[], follow_up=day, via="Log progress", meeting=SUBJECT,
                       meeting_at=day.isoformat() + clock, remind=remind)


def on_day(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 8, 5)


def got_it(conn, at: datetime) -> str | None:
    m = Model(conn)
    w = waits.current(m, RIGGING)
    back = waits.end(conn, m, w, waits.stamp_of(at), waits.GOT_IT, waits.GOT_IT_VIA)
    if back is not None:
        tasks.update_task(conn, SETTINGS, RIGGING, at=at, via="Got it", reminder=back or None)
    return back


# ---- schema 39 (decision 1755) ----
def test_a_version_38_wait_keeps_its_people_and_has_no_meeting(tmp_path):
    root = tmp_path / "DocRepoData-v38"
    with zipfile.ZipFile(ROOTS / "v38.zip") as z:
        z.extractall(root)
    old = sqlite3.connect(root / "System" / "docs.db")
    assert old.execute("PRAGMA user_version").fetchone()[0] == 38
    old.close()
    conn = db.connect(SafeFS([root]), root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 39
        found = Model(conn).waits
        assert [(w.on, w.follow_up, bool(w.ended)) for w in found] == [(("P002",), "2026-10-13", False), (("P003",), None, True)]
        assert all((w.meeting, w.meeting_at, w.remind) == (None, None, None) and not w.on_meeting for w in found)
    finally:
        conn.close()


def test_a_wait_is_on_people_or_a_meeting_never_both(env):
    conn = env[0]
    with pytest.raises(ValueError, match="people or on a meeting"):
        waits.start(conn, Model(conn), RIGGING, at="2026-10-08 09:00:00", line="", on=[MIKE], follow_up=MEETING, via="x", meeting=SUBJECT, meeting_at="2026-10-15 10:00")
    with pytest.raises(ValueError, match="people or on a meeting"):  # its follow-up is its day
        waits.start(conn, Model(conn), RIGGING, at="2026-10-08 09:00:00", line="", on=[], follow_up=T_2, via="x", meeting=SUBJECT, meeting_at="2026-10-15 10:00")
    assert not Model(conn).waits


def test_the_meetings_own_day_is_no_earlier_reminder(env):
    on_meeting(env[0], remind=MEETING)
    w = waits.current(Model(env[0]), RIGGING)
    assert w.remind is None and w.follow_up == "2026-10-15" and w.on_meeting
    assert reminder(env[0]) == "2026-10-15"


# ---- the reminders in turn (decisions 1756 and 1757) ----
def test_t_minus_2_puts_it_on_today_then_the_meetings_day_does(env):
    conn, root, fs = env
    on_meeting(conn)
    assert reminder(conn) == "2026-10-13"
    assert RIGGING in edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(T_2)) 
    assert reminder(conn) == "2026-10-15"  # the next one
    row = next(a for a in Model(conn).today_items() if a.subject == RIGGING)
    edits.close_today_item(conn, root, fs, row.id, "Done", on_day(T_2))
    assert RIGGING in edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(MEETING)) 
    assert reminder(conn) is None and waits.current(Model(conn), RIGGING) is not None  # until Got it


def test_got_it_after_t_minus_2_clears_the_meetings_reminder(env):
    conn, root, fs = env
    on_meeting(conn)
    edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(T_2))
    assert got_it(conn, on_day(T_2)) == ""
    assert reminder(conn) is None and waits.current(Model(conn), RIGGING) is None


def test_got_it_before_t_minus_2_clears_it_too(env):
    on_meeting(env[0])
    assert got_it(env[0], AT) == "" and reminder(env[0]) is None


def test_the_tasks_own_later_reminder_is_kept_and_given_back(env):
    conn, root, fs = env
    set_reminder(conn, "2026-10-20")
    on_meeting(conn)
    assert waits.current(Model(conn), RIGGING).reminder_before == "2026-10-20"
    assert got_it(conn, AT) == "2026-10-20" and reminder(conn) == "2026-10-20"
    on_meeting(conn)
    for day, after in ((T_2, "2026-10-15"), (MEETING, "2026-10-20")):
        edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(day))
        assert reminder(conn) == after


def test_the_tasks_own_earlier_reminder_stays_first(env):
    conn, root, fs = env
    set_reminder(conn, "2026-10-12")
    on_meeting(conn)
    assert reminder(conn) == "2026-10-12"
    edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(date(2026, 10, 12)))
    assert reminder(conn) == "2026-10-13"


def test_an_own_reminder_between_the_two_comes_between_them(env):
    conn, root, fs = env
    set_reminder(conn, "2026-10-14")
    on_meeting(conn)
    for day, after in ((T_2, "2026-10-14"), (date(2026, 10, 14), "2026-10-15"), (MEETING, None)):
        edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(day))
        assert reminder(conn) == after


def test_a_repeating_reminder_goes_on_around_the_meeting(env):
    conn, root, fs = env
    set_reminder(conn, "2026-10-09", reminder_repeat="week:fri")  # Fridays
    on_meeting(conn)
    edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(date(2026, 10, 9)))
    assert reminder(conn) == "2026-10-13"
    m = Model(conn)
    assert lists.day_picked(m, m.task(RIGGING))  # the wait's day holds a due task off Today, as a follow-up does
    assert conn.execute(f"SELECT {edits._PICKED} FROM tasks t WHERE t.id = :id", {"id": RIGGING, "today": "Today"}).fetchone()[0]  # noqa: S608 - DocRepo's own SQL
    edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(T_2))
    assert reminder(conn) == "2026-10-15"
    edits.reminders_to_today(conn, root, fs, SETTINGS, on_day(MEETING))
    assert reminder(conn) == "2026-10-16"  # Friday again


def test_logged_again_starts_from_the_tasks_own_reminder(env):
    conn = env[0]
    set_reminder(conn, "2026-10-20")
    on_meeting(conn)
    on_meeting(conn, remind=None, day=date(2026, 10, 22), at=AT + timedelta(hours=1))  # the meeting moved
    m = Model(conn)
    assert [w.ended_by for w in m.waits] == ["logged again", None]
    assert reminder(conn) == "2026-10-20" and waits.current(m, RIGGING).reminder_before is None  # it comes first now
    assert waits.after_reminder(m, RIGGING, date(2026, 10, 20), None) == "2026-10-22"


# ---- what ends it (decision 1758) ----
def test_no_email_ends_it(env):
    conn, root, fs = env
    on_meeting(conn)
    at = AT + timedelta(days=1)
    e = msg.read(build(FakeEmail(subject="RE: Lift plan review", sender="Mike Ortiz <mike.ortiz@example.com>", message_id="<1@example.com>",
                                 sent=at.replace(tzinfo=timezone.utc))))
    cid = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=RIGGING, types={"note"}, files=email_rows(e)), at).capture_id
    m = Model(conn)
    w = waits.current(m, RIGGING)
    assert w is not None and not waits.replied_by(m, w, m.captures[cid])
    assert waits.ended_by_captures(conn, [cid], waits.stamp_of(at), cid) == []


def test_closing_the_task_ends_it(env):
    conn = env[0]
    on_meeting(conn)
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT, via="test", state="Closed")
    assert waits.current(Model(conn), RIGGING) is None


def test_a_sorts_undo_gives_the_reminder_back(env):
    conn = env[0]
    set_reminder(conn, "2026-10-20")
    wait = on_meeting(conn)
    sort_apply._take_wait_back(conn, SETTINGS, wait, AT)
    m = Model(conn)
    assert not m.waits and m.task(RIGGING).reminder == "2026-10-20"
    assert conn.execute("SELECT from_value FROM status_log WHERE field = 'Waiting' ORDER BY id DESC").fetchone()[0] == "the meeting"


def test_a_split_leaves_the_wait_and_its_reminder(env):
    on_meeting(env[0])
    moves = split.what_moves(Model(env[0]), RIGGING, TODAY)
    assert moves.reminder == "" and moves.wait == waits.THE_MEETING


# ---- how it reads (decision 1759) ----
@pytest.mark.parametrize("today, clock, said, late", [
    (TODAY, " 10:00", "waiting on the meeting, Thu 15 Oct", False),
    (T_2, " 10:00", "waiting on the meeting, Thu 15 Oct", False),
    (MEETING, " 10:00", "the meeting is today, 10:00", False),
    (MEETING, "", "the meeting is today", False),
    (date(2026, 10, 16), " 10:00", "the meeting was Thu 15 Oct", True),
])
def test_its_words_by_the_day(env, today, clock, said, late):
    on_meeting(env[0], clock=clock)
    m = Model(env[0])
    w = waits.current(m, RIGGING)
    assert waits.words(m, w, today) == waits.words(m, w, today, row=True) == said
    assert w.late(today) is late
    tile = task_tile.wait_of(m, RIGGING, today)
    assert tile.words == said and tile.late is late and SUBJECT in tile.tip and "reply" not in tile.tip.lower()
    shown = preview.facts(m, RIGGING, today)
    assert (shown.waiting, shown.waiting_late) == (said, late)
    assert not any(a.words == "The meeting" for a in shown.dates)  # the mark says it


def test_its_tooltip_names_the_meeting_and_the_reminder(env):
    on_meeting(env[0])
    m = Model(env[0])
    assert waits.tip(m, waits.current(m, RIGGING), TODAY) == "Waiting on the meeting “Lift plan review”, Thu 15 Oct 10:00. Reminder Tue 13 Oct."
    on_meeting(env[0], remind=None, clock="", line="Booked the review", at=AT + timedelta(hours=1))
    m = Model(env[0])
    assert waits.tip(m, waits.current(m, RIGGING), TODAY) == "Waiting on the meeting “Lift plan review”, Thu 15 Oct. Booked the review."
    assert "answer" not in waits.got_it_tip(waits.current(m, RIGGING))


def test_what_todays_row_says(env):
    on_meeting(env[0])
    m = Model(env[0])
    w = waits.current(m, RIGGING)
    assert waits.today_words(m, w, T_2) == ""  # on Today for another reason: the hourglass says it
    assert waits.today_words(m, w, T_2, put=True) == "waiting on the meeting, Thu 15 Oct"
    assert waits.today_words(m, w, MEETING) == "Follow up: the meeting is today, 10:00"
    assert waits.today_words(m, w, date(2026, 10, 16)) == "Follow up: the meeting was Thu 15 Oct"
    assert waits.today_words(m, None, TODAY, put=True) == ""


def test_the_progress_report_says_its_day_and_no_reply(env):
    on_meeting(env[0])
    m = Model(env[0])
    for today, said in ((TODAY, "Rigging plan: waiting on the meeting, Thu 15 Oct"), (date(2026, 10, 16), "Rigging plan: the meeting was Thu 15 Oct")):
        report = object.__new__(progress_report._Maker)
        report.m, report.today = m, today
        assert report.waiting([m.task(RIGGING)]) == [said]


def test_the_project_page_has_its_day_as_written(env):
    on_meeting(env[0])
    m = Model(env[0])
    text = "\n".join(_waiting(Pages(m, TODAY, AT), ["Tasks"], [RIGGING]))
    assert "waiting on the meeting “Lift plan review” on 2026-10-15 10:00, since 2026-10-08 · reminder 2026-10-13" in text
    assert "follow up" not in text


# ---- its date row (decision 1760) ----
def test_its_day_is_in_dates_and_cant_be_moved_there(env):
    conn, root, fs = env
    on_meeting(conn)
    rows = [r for r in workspace.task_dates(Model(conn), RIGGING, TODAY) if r.meeting]
    assert [(r.day, r.words, r.field) for r in rows] == [(MEETING, "The meeting", "")]
    assert not any(r.kind == "Reminder" for r in workspace.task_dates(Model(conn), RIGGING, TODAY))  # T-2 is the wait's
    with pytest.raises(edits.EditError, match="Moved in Outlook"):
        workspace.set_follow_up(conn, root, fs, SETTINGS, RIGGING, date(2026, 10, 20), AT)


@pytest.mark.parametrize("line", ["Meeting room booked for it", "Meeting: Lift plan review, Thu 15 Oct 10:00, and bring the drawings", "Meetings with the vendor first"])
def test_only_the_line_docrepo_wrote_is_left_out_of_the_longer_words(env, line):
    on_meeting(env[0], line=line)
    m = Model(env[0])
    assert line in waits.tip(m, waits.current(m, RIGGING), TODAY)
    report = object.__new__(progress_report._Maker)
    report.m, report.today = m, TODAY
    assert line in report.waiting([m.task(RIGGING)])[0]
