"""Release 5.345, what Enter keeps of a meeting (the design workspace's docs/mods/log-invite-plan.md, decisions 1755, 1762, 1768 and
1770 to 1777), without Qt: the wait on it, its reminder by the day picked, its subject's link, and the task made for it. Every
meeting and name here is made up."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

import pytest

from docrepo import capacity, conversations, current, db, edits, email_people, meetings, msg_meeting, pages, progress, search, tasks, waits
from docrepo.config import Settings
from docrepo.meeting_log import Meeting
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, EmailItem, SaveError, email_rows, save_capture
from meeting_msg import FakeMeeting, build_meeting
from msg_builder import FakeEmail, build

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)  # a Thursday
TODAY = AT.date()
RIGGING, MIKE = "T000012", "P004"
DAY, T_2 = date(2026, 10, 15), date(2026, 10, 13)
LIFT = Meeting("Lift plan review", datetime(2026, 10, 15, 10, 0), datetime(2026, 10, 15, 11, 0), False, "Control room")
KEY = "lift plan review"


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, TODAY, SETTINGS)
    yield c, data_root, fs
    c.close()


def log(env, meeting: Meeting | None = LIFT, state: str = progress.WAITING, on=(), task: str = RIGGING, line: str = "", **more) -> progress.Logged:
    conn, root, fs = env
    return progress.log_progress(conn, root, fs, SETTINGS, task_id=task, line=line or (meeting.line(TODAY) if meeting else "Asked"), on=list(on),
                                 follow_up=None, at=AT, state=state, meeting=meeting, **more)


def put_on_today(env) -> None:
    conn, root, fs = env
    if not on_today(conn):
        edits.add_to_today(conn, root, fs, RIGGING, "", AT - timedelta(hours=1))


def on_today(conn, task: str = RIGGING) -> bool:
    return any(a.subject == task for a in Model(conn).today_items())


def link(conn, key: str = KEY) -> str | None:
    held = meetings.links(conn).get(key)
    return held.target if held else None


def counts(conn) -> tuple[int, ...]:
    return tuple(conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("tasks", "captures", "waits", "meeting_links", "t_mails"))  # noqa: S608


# ---- the wait and its day ----
def test_it_waits_on_the_meeting_and_comes_back_on_its_day(env):
    conn = env[0]
    put_on_today(env)
    done = log(env, back=DAY)
    w = waits.current(Model(conn), RIGGING)
    assert (w.on, w.meeting, w.meeting_at, w.follow_up, w.remind) == ((), "Lift plan review", "2026-10-15 10:00", "2026-10-15", None)
    assert done.on_meeting and done.reminder == "2026-10-15" and done.back == "2026-10-15" and done.follow_up is None
    assert not on_today(conn) and done.t_mail is None and link(conn) == RIGGING
    assert Model(conn).task(RIGGING).current_status == "Meeting: Lift plan review, Thu 15 Oct 10:00"


def test_two_days_before_comes_first_and_stays_keeps_it_on_today(env):
    conn = env[0]
    put_on_today(env)
    done = log(env, remind=T_2, back=T_2)
    assert done.reminder == "2026-10-13" and waits.current(Model(conn), RIGGING).remind == "2026-10-13"
    put_on_today(env)
    done = log(env)  # Stays: the wait and its reminder all the same (decision 1771)
    assert on_today(conn) and done.reminder == "2026-10-15" and done.back is None and waits.current(Model(conn), RIGGING).remind is None


def test_one_today_leaves_it_on_today_with_its_own_reminder(env):
    conn = env[0]
    put_on_today(env)
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT - timedelta(days=1), via="test", reminder="2026-10-20")
    now = Meeting("Lift plan review", datetime(2026, 10, 8, 14, 0), datetime(2026, 10, 8, 15, 0))
    done = log(env, now)
    assert on_today(conn) and done.reminder == "2026-10-20" and waits.current(Model(conn), RIGGING).meeting_at == "2026-10-08 14:00"


def test_one_today_brings_an_item_that_isnt_there(env):
    conn, root, fs = env
    for a in [a for a in Model(conn).today_items() if a.subject == RIGGING]:
        edits.close_today_item(conn, root, fs, a.id, "Done", AT)
    done = log(env, Meeting("Lift plan review", datetime(2026, 10, 8, 14, 0), datetime(2026, 10, 8, 15, 0)))
    assert done.reminder == "2026-10-08"
    assert RIGGING in edits.reminders_to_today(conn, root, fs, SETTINGS, AT)


def test_one_over_or_with_no_time_cant_be_waited_on_but_is_linked(env):
    conn = env[0]
    for gone in (Meeting("Lift plan review", datetime(2026, 10, 8, 7, 0), datetime(2026, 10, 8, 8, 0)), Meeting("Lift plan review")):
        with pytest.raises(SaveError, match="nothing to wait for"):
            log(env, gone)
    done = log(env, Meeting("Lift plan review"), state=progress.IN_PROGRESS)
    assert not done.on_meeting and waits.current(Model(conn), RIGGING) is None and link(conn) == RIGGING


def test_another_state_makes_no_wait_and_a_person_is_waited_on_instead(env):
    conn = env[0]
    assert log(env, state=progress.PARKED).wait is None and link(conn) == RIGGING
    done = log(env, on=[MIKE])
    assert not done.on_meeting and waits.current(Model(conn), RIGGING).on == (MIKE,)


# ---- its link (decision 1777) ----
def test_a_link_to_another_open_item_or_a_person_is_kept(env):
    conn = env[0]
    for other in ("T000003", MIKE):
        meetings.set_link(conn, "Lift plan review", other, AT)
        done = log(env)
        assert (done.linking.how, done.linking.other) == (meetings.KEPT, other) and link(conn) == other


def test_a_link_to_a_closed_item_is_taken_and_no_subject_links_nothing(env):
    conn = env[0]
    closed = next(t.id for t in Model(conn).tasks.values() if t.state == "Closed" and not t.discarded)
    meetings.set_link(conn, "Lift plan review", closed, AT)
    assert log(env).linking.how == meetings.LINKED and link(conn) == RIGGING
    assert log(env).linking.how == meetings.ALREADY
    before = len(meetings.links(conn))
    done = log(env, Meeting("", LIFT.start, LIFT.end))
    assert done.linking.how == meetings.NO_WORDS and len(meetings.links(conn)) == before
    assert Model(conn).task(RIGGING).current_status == "Meeting, Thu 15 Oct 10:00"


# ---- + Make (decision 1776) ----
def test_the_task_made_has_the_update_the_wait_and_the_link(env):
    conn = env[0]
    done = log(env, task="", make=progress.MakeTask("  Lift   plan ", RIGGING), remind=T_2, back=T_2)
    m = Model(conn)
    t = m.task(done.task)
    assert (t.title, t.state, t.reminder, done.made) == ("Lift plan", "In progress", "2026-10-13", "Lift plan")
    assert m.parents_of(done.task) == [RIGGING] and waits.current(m, done.task).on_meeting and link(conn) == done.task
    assert m.captures[done.capture].task == done.task


def test_a_top_level_one_and_a_name_missing(env):
    conn = env[0]
    done = log(env, task="", make=progress.MakeTask("Lift plan"))
    assert Model(conn).parents_of(done.task) == []
    before = counts(conn)
    with pytest.raises(SaveError, match="Name the task") as e:
        log(env, task="", make=progress.MakeTask("  "))
    assert e.value.focus == "task" and counts(conn) == before


def test_a_failure_in_the_update_leaves_neither(env, monkeypatch):
    conn = env[0]
    before = counts(conn)

    def refuse(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(progress, "save_capture", refuse)
    with pytest.raises(sqlite3.OperationalError):
        log(env, task="", make=progress.MakeTask("Lift plan"))
    assert counts(conn) == before and not conn.in_transaction


def test_a_failure_after_the_update_says_which_task_and_the_next_try_makes_no_second(env, monkeypatch):
    conn = env[0]
    before = counts(conn)
    real = waits.start
    monkeypatch.setattr(waits, "start", lambda *_a, **_k: (_ for _ in ()).throw(sqlite3.OperationalError("busy")))
    with pytest.raises(progress.NotAllKept, match="The wait wasn't started") as e:
        log(env, task="", make=progress.MakeTask("Lift plan"))
    assert Model(conn).task(e.value.task).title == "Lift plan" and link(conn) is None  # the link rolled back with the wait
    monkeypatch.setattr(waits, "start", real)
    done = log(env, task=e.value.task, kept=e.value.capture)
    after = counts(conn)
    assert done.capture == e.value.capture and done.reminder == "2026-10-15" and link(conn) == done.task
    assert (after[0] - before[0], after[1] - before[1], after[2] - before[2]) == (1, 1, 1)


# ---- a dropped one is kept on the Update (decision 1768) ----
def test_the_dropped_msg_is_kept_with_no_t_mail_and_no_conversation(env):
    conn, root, _fs = env
    data = build_meeting(FakeMeeting())
    done = log(env, attached=msg_meeting.as_kept(LIFT, data), dropped=True)
    m = Model(conn)
    assert not conn.execute("SELECT 1 FROM capture_emails WHERE capture = ?", (done.capture,)).fetchall()
    assert m.captures[done.capture].source != "outlook_email" and not m.captures[done.capture].emails
    [kept] = [p for p in root.rglob("*Lift plan review.msg") if RIGGING in str(p)]  # a saved file, in the item's Files
    assert kept.parent.name == "Files" and kept.read_bytes() == data
    assert done.t_mail is None and waits.current(m, RIGGING).on_meeting


SECRET = ("Priya Example", "Dana Example", "Mike Example", "crane permit")


def said_anywhere(conn, root) -> list[str]:
    """Where a word of the meeting's people or text is, in docs.db or a generated file; the .msg itself is left as it came."""
    found = [f"docs.db: {w}" for line in conn.iterdump() for w in SECRET if w in line]
    for p in root.rglob("*"):
        if p.is_file() and p.suffix != ".msg" and not p.name.startswith("docs.db"):
            text = p.read_bytes().decode("utf-8", "replace")
            found += [f"{p.name}: {w}" for w in SECRET if w in text]
    return found


def background(conn, root, fs) -> None:
    """Everything that reads captures afterwards: the people on emails, the Outlook identifiers and their counts, the text and
    the index, and every generated page."""
    while email_people.read_some(conn, root):
        pass
    conversations.backfill(conn, root)
    conversations.holdings(conn, root)
    pages.write_pages(Model(conn), root, fs, TODAY, AT)
    search.rebuild(conn, root)
    assert email_people.unread(conn) == 0


def test_no_one_and_no_word_of_a_dropped_meeting_is_kept_anywhere(env):
    conn, root, fs = env
    before = said_anywhere(conn, root)
    log(env, attached=msg_meeting.as_kept(LIFT, build_meeting(FakeMeeting())), dropped=True)
    background(conn, root, fs)
    assert said_anywhere(conn, root) == before == []
    assert all("Priya Example" not in s.name for s in email_people.suggestions(conn, Model(conn)))


def test_nor_of_one_captured_as_an_email_by_an_older_way(env):
    """The capture window still keeps a meeting as an email, with what was handed to it; nothing afterwards reads more."""
    conn, root, fs = env
    data = build_meeting(FakeMeeting())
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Kept", task=RIGGING, files=email_rows(msg_meeting.as_kept(LIFT, data))), AT)
    assert conn.execute("SELECT count(*) FROM capture_emails WHERE subject = 'Lift plan review'").fetchone()[0] == 1
    background(conn, root, fs)
    assert said_anywhere(conn, root) == []


# ---- a second try (release 5.345) ----
def failed_once(env, monkeypatch, **more) -> progress.NotAllKept:
    with monkeypatch.context() as patch, pytest.raises(progress.NotAllKept) as e:
        patch.setattr(waits, "start", lambda *_a, **_k: (_ for _ in ()).throw(sqlite3.OperationalError("busy")))
        log(env, **more)
    return e.value


@pytest.mark.parametrize("own", [None, "2026-10-30"])
def test_a_second_try_with_another_day_leaves_no_stale_reminder(env, monkeypatch, own):
    conn = env[0]
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT - timedelta(days=1), via="test", reminder=own)
    kept = failed_once(env, monkeypatch, remind=T_2, back=T_2)
    assert Model(conn).task(RIGGING).reminder == "2026-10-13"
    done = log(env, kept=kept.capture)  # Stays, so the meeting's own day
    w = waits.current(Model(conn), RIGGING)
    assert done.reminder == "2026-10-15" and (w.remind, w.reminder_before) == (None, own)
    assert progress.got_it(conn, SETTINGS, RIGGING, AT) and Model(conn).task(RIGGING).reminder == own


@pytest.mark.parametrize("own", [None, "2026-10-30"])
def test_nor_does_one_that_waits_on_people(env, monkeypatch, own):
    conn = env[0]
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT - timedelta(days=1), via="test", reminder=own)
    kept = failed_once(env, monkeypatch, meeting=None, on=[MIKE], back=T_2)
    done = log(env, None, on=[MIKE], back=DAY, kept=kept.capture)
    assert done.reminder == "2026-10-15" and waits.current(Model(conn), RIGGING).reminder_before == own
    assert progress.got_it(conn, SETTINGS, RIGGING, AT) and Model(conn).task(RIGGING).reminder == own


def test_a_second_try_leaves_an_ended_waits_reminder_gone(env, monkeypatch):
    """The first try's Update held the reply that ended the wait, and with it the wait's Reminder: it isn't put back."""
    conn = env[0]
    log(env, None, on=[MIKE], back=T_2)
    reply = EmailItem("Re: the lift", Model(conn).people[MIKE].email, "", "2026-10-08 08:30:00", "Fine by me.", msg_bytes=build(FakeEmail()))
    with monkeypatch.context() as patch, pytest.raises(progress.NotAllKept) as e:
        patch.setattr(current, "stored", lambda *_a: (_ for _ in ()).throw(sqlite3.OperationalError("busy")))
        log(env, None, state=progress.IN_PROGRESS, done_today=True, attached=reply, dropped=True)
    assert Model(conn).task(RIGGING).reminder is None and waits.current(Model(conn), RIGGING) is None
    assert log(env, None, state=progress.IN_PROGRESS, kept=e.value.capture).reminder is None


def test_a_second_try_with_no_wait_puts_the_items_own_reminder_back(env, monkeypatch):
    conn = env[0]
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT - timedelta(days=1), via="test", reminder="2026-10-30")
    kept = failed_once(env, monkeypatch)
    assert log(env, state=progress.IN_PROGRESS, kept=kept.capture).reminder == "2026-10-30"


def test_a_subjects_operators_are_only_words(env):
    conn = env[0]
    odd = Meeting("Lift #T000003 **closed, @Mike", LIFT.start, LIFT.end)
    log(env, odd)
    m = Model(conn)
    words = m.task(RIGGING).current_status
    assert m.task(RIGGING).state == "In progress" and "\u2060#T000003 \u2060**closed, \u2060@Mike" in words
