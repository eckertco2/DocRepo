"""Due dates onto Today by themselves, and the dates given them in Bulk today edit (release 5.335, the design workspace's
``docs/mods/work-and-places-plan.md``, decisions 1640 to 1647 and 1652). No Qt. Every task is made up."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from docrepo import capacity, current, db, edits, lists, model as model_module, report, review, tasks, today_bulk, views
from docrepo.config import Settings
from docrepo.later import later_day
from docrepo.model import Model, Tie
from docrepo.today_bulk import Edit
from docrepo.tasks import KeyDateRow

NOW = datetime(2026, 10, 8, 9, 0)  # a Thursday
DAY = NOW.date()
SETTINGS = Settings(me="P001")
WEEK = frozenset(range(5))


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    yield conn, data_root, fs
    conn.close()


def make(env, title="Rigging plan", **fields) -> str:
    return tasks.create_task(env[0], SETTINGS, title=title, at=datetime(2026, 9, 1, 8, 0), created_by="Browse tool", **fields)


def key_date(env, task: str, start: str | None, end: str | None, words: str = "Vendor test") -> int:
    tasks.set_key_dates(env[0], task, [KeyDateRow(start, end, words)], at=datetime(2026, 9, 1, 8, 0), via="Browse tool")
    return tasks.key_date_rows(env[0], task)[-1].id


def put(env, at=NOW) -> list[str]:
    """What the minute does: the one question, then the change, which must agree."""
    ask = edits.due_waiting(env[0], at.date(), SETTINGS)
    done = edits.due_to_today(*env, SETTINGS, at)
    assert ask == bool(done)
    return done


def on_today(env) -> list[str]:
    return [a.subject for a in Model(env[0]).today_items()]


def item(env, task: str) -> int:
    return next(a.id for a in Model(env[0]).today_items() if a.subject == task)


# ---- which tasks ----
def test_due_today_overdue_and_a_deadline_come_and_a_later_one_doesnt(env):
    today = make(env, "Due today", due="2026-10-08")
    late = make(env, "Overdue", due="2026-10-01")
    deadline = make(env, "By its Deadline", deadline="2026-10-07")
    make(env, "Later", due="2026-10-09")
    make(env, "Its Due is ahead of a Deadline gone by", due="2026-10-20", deadline="2026-10-01")
    make(env, "No date")
    assert put(env) == [late, deadline, today]  # the oldest first
    assert [(a.subject, a.added_by, a.note) for a in Model(env[0]).today_items()] == [(x, edits.DUE, "") for x in (late, deadline, today)]
    assert put(env) == []  # and once


@pytest.mark.parametrize("fields", [{"state": "Parked"}, {"state": "Closed"}, {"recurrence": "Weekly"}, {"meeting": True}, {"collection": True},
                                    {"project": True}], ids=lambda f: next(iter(f)) + "=" + str(next(iter(f.values()))))
def test_the_kinds_left_out(env, fields):
    dates = {} if fields.get("collection") else {"due": "2026-10-01"}
    t = make(env, **dates, **fields)
    if fields.get("collection"):  # a collection has no dates of its own; one kept from before it was made one doesn't count
        env[0].execute("UPDATE tasks SET due = '2026-10-01' WHERE id = ?", (t,))
        env[0].commit()
    assert put(env) == []


def test_a_discarded_task_is_left_out(env):
    t = make(env, due="2026-10-01")
    edits.discard_task(*env, SETTINGS, t, "Made twice", NOW)
    assert put(env) == []


def test_the_question_asks_what_the_list_does_over_the_sample(sample_conn):
    """Never too little, or a task would miss Today; and never too much, or each minute would read a Model for nothing."""
    m = Model(sample_conn)
    for n in range(-40, 60):
        day = DAY + timedelta(days=n)
        assert edits.due_waiting(sample_conn, day, SETTINGS) == bool(lists.due_for_today(m, day, SETTINGS)), day


# ---- the daily rule ----
@pytest.mark.parametrize("how", ["Done", "Removed"])
def test_off_today_for_the_day_and_back_the_next(env, how):
    t = make(env, due="2026-10-08")
    put(env)
    edits.close_today_item(*env, item(env, t), how, NOW)
    assert put(env, NOW.replace(hour=16)) == []
    assert put(env, NOW + timedelta(days=1)) == [t]


def test_one_the_owner_put_there_and_took_off_stays_off_for_the_day_too(env):
    t = make(env, due="2026-10-09")
    edits.add_to_today(*env, t, "", NOW)
    edits.close_today_item(*env, item(env, t), "Done", NOW)
    edits.change_task(*env, SETTINGS, t, NOW, due="2026-10-08")
    assert put(env) == [] and put(env, NOW + timedelta(days=1)) == [t]


def test_already_on_today_it_isnt_added_twice(env):
    t = make(env, due="2026-10-08")
    edits.add_to_today(*env, t, "", NOW)
    assert put(env) == []


def test_a_date_set_to_today_at_noon_comes_at_once_and_a_new_date_ends_it(env):
    t = make(env)
    assert put(env) == []
    edits.change_task(*env, SETTINGS, t, NOW.replace(hour=12), due="2026-10-08")
    assert put(env, NOW.replace(hour=12, minute=1)) == [t]
    edits.change_task(*env, SETTINGS, t, NOW.replace(hour=13), due="2026-10-20")
    edits.close_today_item(*env, item(env, t), "Removed", NOW.replace(hour=13))
    assert put(env, NOW + timedelta(days=1)) == []


def test_three_days_with_docrepo_closed(env):
    a, b = make(env, "A", due="2026-10-09"), make(env, "B", due="2026-10-10")
    assert put(env) == []
    assert put(env, NOW + timedelta(days=3)) == [a, b]
    assert len(Model(env[0]).today_items()) == 2


# ---- a reminder holds it back ----
def test_a_reminder_still_to_come_holds_it_back_until_its_day(env):
    t = make(env, due="2026-10-08", reminder="2026-10-10")
    assert put(env) == []
    saturday = datetime(2026, 10, 10, 8, 0)
    assert edits.reminders_to_today(*env, SETTINGS, saturday) == [t]  # the reminder puts it there itself
    assert put(env, saturday) == [] and on_today(env) == [t]


def test_later_past_the_date(env):
    t = make(env, due="2026-10-08")
    put(env)
    edits.later(*env, SETTINGS, t, date(2026, 10, 12), NOW, item(env, t))
    assert put(env, NOW + timedelta(days=1)) == [] and on_today(env) == []
    monday = datetime(2026, 10, 12, 8, 0)
    assert edits.reminders_to_today(*env, SETTINGS, monday) == [t]


def test_the_forms_warning(env):
    assert lists.before_reminder("2026-10-12", "2026-10-08", None) and lists.before_reminder("2026-10-12", None, "2026-10-08")
    assert not lists.before_reminder("2026-10-12", "2026-10-12", "2026-10-01")  # its Due is what counts
    assert not lists.before_reminder(None, "2026-10-08", None) and not lists.before_reminder("2026-10-12", None, None)


# ---- key dates (decision 1652) ----
def test_a_key_date_come_brings_its_task_and_a_projects_too(env):
    task, project = make(env, "Pump swap", due="2026-11-20"), make(env, "Pump upgrade", project=True, due="2026-10-01")
    key_date(env, task, None, "2026-10-08")
    key_date(env, project, "2026-10-01", "2026-10-05", "Shop visit")
    assert put(env) == [project, task]
    come = lists.key_dates_come(Model(env[0]), DAY)
    assert views.come_words(come[task], DAY) == "Key date: Vendor test, today"
    assert views.come_words(come[project], DAY) == "Key date: Shop visit, 3 d late"


def test_a_key_date_ahead_done_or_on_a_kind_left_out_brings_nothing(env):
    a, b, c, d = make(env, "A"), make(env, "B"), make(env, "C", meeting=True), make(env, "D")
    key_date(env, a, None, "2026-10-09")
    edits.set_key_date_done(*env, key_date(env, b, None, "2026-10-01"), True, NOW)
    key_date(env, c, None, "2026-10-01")
    key_date(env, d, "2026-10-05", "2026-10-12")  # a window counts from its end
    assert put(env) == []


def test_a_start_alone_brings_it_from_its_day_until_its_done_or_moved(env):
    t = make(env)
    kid = key_date(env, t, "2026-10-08", None, "Site access")
    assert put(env, NOW - timedelta(days=1)) == [] and put(env) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", NOW)
    sunday = NOW + timedelta(days=3)  # DocRepo closed on the days between
    assert put(env, sunday) == [t]
    m = Model(env[0])
    assert views.come_words(lists.key_dates_come(m, sunday.date())[t], sunday.date()) == "Key date: Site access, started 3 d ago"
    assert views.come_words(lists.key_dates_come(m, DAY)[t], DAY) == "Key date: Site access, today"
    line = rows(env, sunday)[0].keys[0]
    assert (line.id, line.day, line.starts) == (kid, date(2026, 10, 8), True)
    assert today_bulk.first_words(env[0], m, sunday.date()) == ""  # begun, not overdue
    change(env, (t, kid, "2026-10-14"), at=sunday)
    assert Model(env[0]).key_dates_of(t)[0].start == "2026-10-14" and on_today(env) == []


def test_a_key_date_goes_by_the_daily_rule_and_the_reminder_until_its_done(env):
    t = make(env, reminder="2026-10-09")
    kid = key_date(env, t, None, "2026-10-08")
    assert put(env) == []
    edits.clear_reminder(*env, SETTINGS, t, NOW)
    assert put(env) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", NOW)
    assert put(env) == [] and put(env, NOW + timedelta(days=1)) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", NOW + timedelta(days=1))
    edits.set_key_date_done(*env, kid, True, NOW + timedelta(days=1))
    assert put(env, NOW + timedelta(days=2)) == []


def test_on_today_a_key_date_come_isnt_listed_again_under_overdue(env):
    t = make(env)
    key_date(env, t, None, "2026-10-08")
    entries = lambda: [views.entry_task(x).id for x in views.today_due_entries(Model(env[0]), DAY, "P001", False)]  # noqa: E731
    assert entries() == [t]
    put(env)
    assert entries() == []


# ---- the quiet minute, and the first day ----
def test_a_quiet_minute_reads_no_model(env, monkeypatch):
    make(env, due="2026-10-01", state="Parked")
    make(env, due="2026-10-01", meeting=True)
    off = make(env, due="2026-10-01")
    put(env)
    edits.close_today_item(*env, item(env, off), "Removed", NOW)
    monkeypatch.setattr(model_module.Model, "__init__", lambda *a, **k: pytest.fail("a Model was read"))
    assert not edits.due_waiting(env[0], DAY, SETTINGS)


def test_the_first_days_line_counts_the_overdue_and_stays_away_once_hidden(env):
    ids = [make(env, f"Late {n}", due="2026-10-01") for n in range(3)]
    make(env, "Today's own", due="2026-10-08")
    put(env)
    words = lambda at=DAY: today_bulk.first_words(env[0], Model(env[0]), at)  # noqa: E731
    assert words() == "3 overdue tasks were added."
    make(env, "Late too", due="2026-10-08")
    put(env, NOW + timedelta(days=1))
    assert db.get_state(env[0], edits.DUE_FIRST) == "3"  # the first day's alone
    for t in ids:
        edits.close_today_item(*env, item(env, t), "Removed", NOW)
    assert words() == ""  # nothing overdue left on Today
    db.set_state(env[0], edits.DUE_FIRST, "")
    put(env, NOW + timedelta(days=2))
    assert words(DAY + timedelta(days=2)) == "" and db.get_state(env[0], edits.DUE_FIRST) == ""


def test_a_first_day_with_nothing_overdue_never_says_the_line(env):
    make(env, due="2026-10-08")
    put(env)
    assert db.get_state(env[0], edits.DUE_FIRST) == ""


# ---- coming and going isn't work ----
def test_a_task_coming_back_daily_isnt_told_as_work(env):
    t = make(env, due="2026-10-01")
    before = [(e.at, e.field) for e in Model(env[0]).status_log_of(t)]
    for n in range(4):
        at = NOW + timedelta(days=n)
        assert put(env, at) == [t]
        edits.close_today_item(*env, item(env, t), "Removed", at)
    m = Model(env[0])
    assert [(e.at, e.field) for e in m.status_log_of(t)] == before
    assert review.gone_quiet(m, date(2026, 10, 20), 14) == {t: 49}  # still quiet since the day it was made, 1 Sep
    assert m.done_on(DAY) == []
    put(env, NOW + timedelta(days=5))
    edits.close_today_item(*env, item(env, t), "Done", NOW + timedelta(days=5))  # Done for today is the owner's word, and told
    assert [e.field for e in Model(env[0]).status_log_of(t)][len(before):] == ["Agenda"]


def test_the_troubleshooting_report_leaves_them_out(env):
    t = make(env, due="2026-10-01")
    put(env)
    edits.close_today_item(*env, item(env, t), "Removed", NOW)
    week = DAY - timedelta(days=DAY.weekday())
    lines = report.build_report(env[0], Model(env[0]), DAY, SETTINGS, [week], week).splitlines()
    assert any("Today" in x or "today" in x for x in lines) and not any("Removed" in x for x in lines)


def test_a_project_brought_by_a_key_date_still_wants_a_next_step(env):
    p = make(env, project=True)
    key_date(env, p, None, "2026-10-08")
    assert [t.id for t in review.no_next_step(Model(env[0]), DAY)] == [p]
    put(env)
    assert [t.id for t in review.no_next_step(Model(env[0]), DAY)] == [p]


# ---- Bulk today edit's dates (tests/test_today_bulk.py has the rest) ----
def test_the_three_choices():
    assert today_bulk.choices(DAY, WEEK) == [("Tomorrow", date(2026, 10, 9)), ("Monday", date(2026, 10, 12)), ("In a week", date(2026, 10, 15))]
    monday = date(2026, 10, 12)
    assert today_bulk.choices(monday, WEEK)[1] == ("Monday", date(2026, 10, 19))  # never today
    assert today_bulk.choices(DAY, frozenset({1, 2, 3, 4}))[1] == ("Monday", date(2026, 10, 13))  # a week that starts on Tuesday


def rows(env, at=NOW) -> list[today_bulk.Row]:
    """Every row Bulk today edit would show."""
    m = Model(env[0])
    return [r for g in today_bulk.groups(m, current.listed(env[0], m), at.date(), WEEK) for r in g.rows]


def edit_of(row: today_bulk.Row, key: int | None, day: str) -> Edit:
    return Edit(row.task, keys={key: day}) if key is not None else Edit(row.task, dates={"due" if row.due else "deadline": day})


def change(env, *picks: tuple[str, int | None, str], at=NOW, shown=None):
    """Each task's own date (its Due, else its Deadline), or a key date, moved to a day, in one bulk edit."""
    shown = shown if shown is not None else rows(env, at)
    by = {r.task: r for r in shown}
    return today_bulk.apply(*env, SETTINGS, shown, [edit_of(by[t], k, day) for t, k, day in picks], at)


def dates_kept(env) -> dict:
    """Everything a change of dates can touch, but the status log, which only grows."""
    q = ("SELECT id, start, due, deadline, duration, lead_hours, assignee_hours, reminder FROM tasks ORDER BY id",
         "SELECT * FROM task_dates ORDER BY id", "SELECT * FROM task_ties ORDER BY 1, 2", "SELECT * FROM task_links ORDER BY 1, 2",
         "SELECT * FROM agenda_items ORDER BY id", "SELECT * FROM work_calendar ORDER BY 1, 2, 3")
    return {x: [tuple(r) for r in env[0].execute(x)] for x in q}


def test_one_save_moves_the_dates_and_undo_puts_everything_back(env):
    kept = make(env, "Left alone", due="2026-10-02")
    due = make(env, "By its Due", start="2026-09-28", due="2026-10-01", duration=4, lead_hours=8, leads=[])
    deadline = make(env, "By its Deadline", deadline="2026-10-07")
    with_key = make(env, "With a key date", due="2026-11-20")
    kid = key_date(env, with_key, "2026-10-05", "2026-10-07")
    after = make(env, "After the first", due="2026-10-20")
    tasks.put_ties(env[0], after, {"due": Tie(due, "end", 2)}, NOW, "Browse tool")
    put(env)
    current.put(env[0], deadline)
    env[0].commit()
    before = dates_kept(env)
    commits: list[int] = []
    env[0].set_trace_callback(lambda s: commits.append(1) if s.strip().upper().startswith("COMMIT") else None)
    out = change(env, (due, None, "2026-10-12"), (deadline, None, "2026-10-15"), (with_key, kid, "2026-10-13"))
    env[0].set_trace_callback(None)
    m = Model(env[0])
    assert len(commits) == 1
    assert (m.task(due).due, m.task(due).deadline) == ("2026-10-12", None) and m.task(due).start > "2026-09-28"  # its Duration kept
    assert (m.task(deadline).due, m.task(deadline).deadline) == (None, "2026-10-15")  # the Deadline itself
    k = m.key_dates_of(with_key)[0]
    assert (k.start, k.end, m.task(with_key).due) == ("2026-10-11", "2026-10-13", "2026-11-20")  # the key date moved, whole
    assert m.task(after).due != "2026-10-20"  # tied to the first, with no line of its own, it followed
    assert kept in on_today(env) and not {due, deadline, with_key} & set(on_today(env))
    assert deadline not in current.stored(env[0])
    assert out.message.startswith("3 changes. 3 tasks off Today. Moved 1 task with it.")
    assert put(env, NOW + timedelta(minutes=1)) == []
    assert out.model is not None and out.model.task(due).due == "2026-10-12"

    back = today_bulk.undo(*env, SETTINGS, out.undo, NOW + timedelta(minutes=2))
    assert back.message == "Everything is as it was."
    assert dates_kept(env) == before
    assert deadline in current.stored(env[0])
    with pytest.raises(edits.EditError):  # and once
        today_bulk.undo(*env, SETTINGS, out.undo, NOW + timedelta(minutes=3))


def test_over_the_sample_every_date_moves_a_week_and_undo_brings_all_of_it_back(sample_conn, data_root, fs):
    """People's hours, Durations and ties with it: the sample's own tasks, whatever they have."""
    env, day = (sample_conn, data_root, fs), datetime(2026, 11, 2, 8, 0)
    capacity.rebuild_all(sample_conn, day.date(), SETTINGS)
    assert len(put(env, day)) > 5
    before = dates_kept(env)
    shown = rows(env, day)
    late = [(r, None) for r in shown if {"Due", "Deadline"} & set(r.why)] + [(r, k.id) for r in shown for k in r.keys if k.come]
    week = later_day("1w", day.date(), WEEK)
    edits_ = {}
    for x, k in late:
        e = edits_.get(x.task, Edit(x.task))
        new = edit_of(x, k, week.isoformat())
        edits_[x.task] = Edit(x.task, dates={**e.dates, **new.dates}, keys={**e.keys, **new.keys})
    out = today_bulk.apply(*env, SETTINGS, shown, list(edits_.values()), day)
    m = Model(sample_conn)
    assert dates_kept(env) != before and put(env, day) == [] and not any(x.late(day.date()) for x in rows(env, day))
    assert all((m.task(x.task).due if x.due else m.task(x.task).deadline) == week.isoformat() for x, k in late if k is None)
    today_bulk.undo(*env, SETTINGS, out.undo, day)
    assert dates_kept(env) == before


def test_undo_is_refused_once_anything_it_touches_has_changed(env):
    t, other = make(env, due="2026-10-01"), make(env, "Another", due="2026-10-01")
    put(env)
    out = change(env, (t, None, "2026-10-12"))
    edits.change_task(*env, SETTINGS, other, NOW, due="2026-10-30")  # not one of its own: nothing to refuse
    assert not today_bulk.changed_since(env[0], out.undo)
    edits.change_task(*env, SETTINGS, t, NOW, due="2026-10-13")
    before = dates_kept(env)
    with pytest.raises(edits.EditError, match="Rigging plan has changed since the bulk edit"):
        today_bulk.undo(*env, SETTINGS, out.undo, NOW)
    assert dates_kept(env) == before


def test_undo_is_refused_once_the_task_is_on_today_again(env):
    t = make(env, due="2026-10-01")
    put(env)
    out = change(env, (t, None, "2026-10-12"))
    edits.add_to_today(*env, t, "", NOW)
    with pytest.raises(edits.EditError):
        today_bulk.undo(*env, SETTINGS, out.undo, NOW)


def test_a_line_that_changed_while_the_window_was_open_refuses_the_whole_save(env):
    a, b = make(env, "A", due="2026-10-01"), make(env, "B", due="2026-10-02")
    put(env)
    shown = rows(env)
    edits.change_task(*env, SETTINGS, b, NOW, due="2026-10-03")
    before = dates_kept(env)
    for old, day in ((shown, "2026-10-12"), (rows(env), "2026-10-07")):  # not as shown; a day before today
        with pytest.raises(edits.EditError):
            change(env, (a, None, "2026-10-12"), (b, None, day), shown=old)
        assert dates_kept(env) == before


def test_a_task_with_another_date_come_stays_on_today_and_so_does_one_given_today(env):
    t, u = make(env, "Two dates", due="2026-10-01"), make(env, "Today after all", due="2026-10-01")
    kid = key_date(env, t, None, "2026-10-08")
    put(env)
    change(env, (t, None, "2026-10-12"), (u, None, "2026-10-08"))
    assert set(on_today(env)) == {t, u}
    change(env, (t, kid, "2026-10-09"))
    assert on_today(env) == [u]


def test_sixty_overdue_at_once_are_all_there_after_one_minute(env, monkeypatch):
    ids = [make(env, f"Late {n}", due="2026-10-01") for n in range(60)]
    m, reads = Model(env[0]), []
    was = model_module.Model.__init__
    monkeypatch.setattr(model_module.Model, "__init__", lambda self, *a, **k: (reads.append(1), was(self, *a, **k))[1])
    assert len(edits.due_to_today(*env, SETTINGS, NOW, m)) == 60 and len(reads) == 1  # one read, after its writes
    assert on_today(env) == ids


def test_the_task_page_has_the_new_date(env):
    t = make(env, due="2026-10-01")
    put(env)
    out = change(env, (t, None, "2026-10-12"))
    assert not out.problems
    assert "2026-10-12 · Bulk today edit" in (env[1] / "Tasks" / t / "Task.md").read_text(encoding="utf-8")


def test_a_key_dates_words_lose_their_first_two_before_its_name_is_cut():
    from docrepo.task_tile import fit_named

    def fit(room):
        return fit_named("Key date: Vendor test, today", room, len, lambda s, w: s[:int(w) - 1] + "…")

    assert (fit(40), fit(20), fit(8)) == ("Key date: Vendor test, today", "Vendor test, today", "Vendor …")


def test_many_at_once_leave_their_pages_to_the_days_work(env):
    """Up to ``PAGES_AT_ONCE`` tasks' own pages are written as they go on Today; past that only Contents.md, and the day's
    work, which writes every page once the computer is idle, is due again."""
    conn, root, _fs = env
    few = [make(env, f"Early {n}", due="2026-10-08") for n in range(2)]
    db.set_state(conn, "daily", "2026-10-08")
    put(env)
    assert db.get_state(conn, "daily") == "2026-10-08" and all(list((root / "Tasks").glob(f"{t}*/Task.md")) for t in few)
    many = [make(env, f"Overdue {n}", due="2026-10-01") for n in range(edits.PAGES_AT_ONCE + 1)]
    assert sorted(put(env)) == sorted(many)
    assert db.get_state(conn, "daily") == "" and not any(list((root / "Tasks").glob(f"{t}*/Task.md")) for t in many)
    assert "Overdue 0" in (root / "Contents.md").read_text(encoding="utf-8")

# ---- the review of 5.335 (its eight points) ----
def tie(env, task: str, source: str) -> None:
    """Its Due tied to the other's end, with whatever gap keeps the date it has."""
    tasks.update_task(env[0], SETTINGS, task, at=NOW, via="Browse tool", ties={"due": Tie(source, "end", 0)}, due=Model(env[0]).task(task).due)


def test_a_line_left_alone_keeps_its_date_though_its_tied_to_one_that_moved(env):
    first, left, unseen = make(env, "First", due="2026-10-01"), make(env, "Left alone", due="2026-10-05"), make(env, "No line", due="2026-11-05")
    after = make(env, "After the one left alone", due="2026-11-20")
    tie(env, left, first)
    tie(env, unseen, first)
    tie(env, after, left)
    put(env)
    out = change(env, (first, None, "2026-10-22"))
    m = Model(env[0])
    assert m.task(left).due == "2026-10-05" and left in on_today(env)
    assert m.task(left).ties["due"].source == first  # still tied, with a new gap
    assert m.task(after).due == "2026-11-20"  # tied to the one that stayed
    assert m.task(unseen).due > "2026-11-05" and "Moved 1 task with it" in out.message
    before = {t: m.task(t).due for t in (left, after)}
    today_bulk.undo(*env, SETTINGS, out.undo, NOW)
    m = Model(env[0])
    assert {t: m.task(t).due for t in (left, after)} == before and m.task(first).due == "2026-10-01" and m.task(unseen).due == "2026-11-05"


def test_only_the_dates_the_window_showed_are_left_alone(env):
    first, came = make(env, "First", due="2026-10-01"), make(env, "Came while it was open", due="2026-10-05")
    tie(env, came, first)
    put(env)
    change(env, (first, None, "2026-10-22"), shown=[x for x in rows(env) if x.task == first])
    assert Model(env[0]).task(came).due > "2026-10-05"


def test_a_due_ahead_the_window_showed_stays_too(env):
    first, both = make(env, "First", due="2026-10-01"), make(env, "Key date come", due="2026-11-05")
    tie(env, both, first)
    kid = key_date(env, both, None, "2026-10-07")
    put(env)
    change(env, (first, None, "2026-10-22"), (both, kid, "2026-10-12"))
    m = Model(env[0])
    assert m.task(both).due == "2026-11-05" and m.key_dates_of(both)[0].end == "2026-10-12"


def test_a_key_date_picked_leaves_its_own_line_beside_it_alone(env):
    first, both = make(env, "First", due="2026-10-01"), make(env, "Both have come", due="2026-10-05")
    tie(env, both, first)
    kid = key_date(env, both, None, "2026-10-07")
    put(env)
    change(env, (first, None, "2026-10-22"), (both, kid, "2026-10-12"))
    assert Model(env[0]).task(both).due == "2026-10-05" and both in on_today(env)


def repeating(env, reminder: str, due="2026-10-08", rule="week:mon") -> str:
    t = make(env, "Repeats", due=due)
    tasks.update_task(env[0], SETTINGS, t, at=datetime(2026, 9, 1, 8, 0), via="Browse tool", reminder=reminder, reminder_repeat=rule)
    return t


def test_a_repeats_next_time_doesnt_hold_a_due_task_back_nor_hide_it(env):
    t = repeating(env, "2026-10-05")
    monday = datetime(2026, 10, 5, 9, 0)
    assert edits.reminders_to_today(*env, SETTINGS, monday) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", monday)
    assert Model(env[0]).task(t).reminder == "2026-10-12"
    tuesday = date(2026, 10, 6)  # its Due is ahead: the reminder still says when to hear about it
    assert t not in {x.id for x in views.due_this_week(Model(env[0]), tuesday, "P001")}
    assert t in {x.id for x in views.due_this_week(Model(env[0]), DAY, "P001")}
    assert put(env) == [t]


def test_a_repeating_tasks_key_date_isnt_hidden_from_overdue_either(env):
    t = repeating(env, "2026-10-12", due=None)
    key_date(env, t, None, "2026-10-08")
    entries = lambda day: [views.entry_task(x).id for x in views.today_due_entries(Model(env[0]), day, "P001", False)]  # noqa: E731
    assert entries(DAY) == [t] and entries(DAY - timedelta(days=1)) == []
    assert put(env) == [t]


def test_a_day_picked_with_later_holds_on_a_repeating_task_too(env, monkeypatch):
    t = repeating(env, "2026-10-12")
    put(env)
    edits.later(*env, SETTINGS, t, date(2026, 10, 10), NOW, item(env, t))
    friday = NOW + timedelta(days=1)
    assert put(env, friday) == [] and t not in {x.id for x in views.due_this_week(Model(env[0]), friday.date(), "P001")}
    with monkeypatch.context() as patch:  # and it costs no Model a minute
        patch.setattr(model_module.Model, "__init__", lambda *a, **k: pytest.fail("a Model was read"))
        assert not edits.due_waiting(env[0], friday.date(), SETTINGS)
    saturday = NOW + timedelta(days=2)
    assert edits.reminders_to_today(*env, SETTINGS, saturday) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", saturday)
    assert put(env, saturday + timedelta(days=1)) == [t]  # its reminder is the repeat's next time again


def test_later_to_the_very_day_the_repeat_is_on_holds_too(env):
    t = repeating(env, "2026-10-12")  # its reminder doesn't change, so its history has no line for it
    put(env)
    edits.later(*env, SETTINGS, t, date(2026, 10, 12), NOW, item(env, t))
    assert put(env, NOW + timedelta(days=1)) == []
    monday = NOW + timedelta(days=4)
    assert edits.reminders_to_today(*env, SETTINGS, monday) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", monday)
    assert put(env, monday + timedelta(days=1)) == [t]


def test_later_undone_on_a_repeating_task_holds_nothing(env):
    t = repeating(env, "2026-10-12")
    put(env)
    i = item(env, t)
    edits.later(*env, SETTINGS, t, date(2026, 10, 20), NOW, i)
    edits.undo_later(*env, SETTINGS, t, "2026-10-12", NOW, i)
    edits.close_today_item(*env, i, "Removed", NOW)
    assert put(env, NOW + timedelta(days=1)) == [t]


def test_a_day_picked_with_later_is_kept_when_a_second_later_is_undone(env):
    t = repeating(env, "2026-10-12")
    put(env)
    i = item(env, t)
    edits.later(*env, SETTINGS, t, date(2026, 10, 13), NOW, i)
    for day in ("2026-10-20", "2026-10-21"):  # and again after an Undo
        edits.later(*env, SETTINGS, t, date.fromisoformat(day), NOW + timedelta(minutes=1))
        edits.undo_later(*env, SETTINGS, t, "2026-10-13", NOW + timedelta(minutes=1))
        assert put(env, NOW + timedelta(days=1)) == []


def test_log_progresss_day_and_a_waits_follow_up_hold_a_repeating_task(env):
    from docrepo import progress, waits

    a, b = repeating(env, "2026-10-12"), repeating(env, "2026-10-19")
    env[0].execute("INSERT INTO people (id, name) VALUES ('P002', 'Dana')")
    env[0].commit()
    put(env)
    progress.log_progress(*env, SETTINGS, task_id=a, line="Asked for the drawing", on=[], follow_up=None, at=NOW, state=progress.IN_PROGRESS, back=date(2026, 10, 10))
    progress.log_progress(*env, SETTINGS, task_id=b, line="Asked Dana", on=["P002"], follow_up=date(2026, 10, 10), at=NOW)
    edits.close_today_item(*env, item(env, b), "Removed", NOW) if b in on_today(env) else None
    friday = NOW + timedelta(days=1)
    assert [Model(env[0]).task(x).reminder for x in (a, b)] == ["2026-10-10"] * 2 and put(env, friday) == []
    # answered: the wait's end puts the repeat's next time back, which holds nothing
    with db.transaction(env[0]):
        m = Model(env[0])
        back = waits.end(env[0], m, waits.current(m, b), "2026-10-09 09:00:00", "got it", "C000001")
        tasks.update_task(env[0], SETTINGS, b, at=friday, via="C000001", reminder=back or None)
    assert Model(env[0]).task(b).reminder == "2026-10-19" and put(env, friday) == [b]


def test_the_scan_agrees_with_the_list_over_every_mix(env):
    """The SQL question and ``lists`` on each kind of reminder, date and Today item together, over two weeks."""
    for due in ("2026-10-06", "2026-10-10", None):
        for reminder, rule in ((None, None), ("2026-10-09", None), ("2026-10-12", "week:mon")):
            t = make(env, f"{due} {reminder} {rule}", due=due)
            tasks.update_task(env[0], SETTINGS, t, at=NOW, via="Browse tool", reminder=reminder, reminder_repeat=rule)
            if rule:
                edits.later(*env, SETTINGS, make(env, "Later", due=due), date(2026, 10, 11), NOW)
    for n in range(-3, 12):
        day = DAY + timedelta(days=n)
        m = Model(env[0])
        assert edits.due_waiting(env[0], day, SETTINGS) == bool(lists.due_for_today(m, day, SETTINGS) or lists.due_gone(m, day)), day
        put(env, datetime.combine(day, NOW.time()))


# ---- on Today by its date alone, and the date gone (the review's sixth point) ----
@pytest.mark.parametrize("fields", [{"due": "2026-10-20"}, {"due": None}, {"state": "Parked"}, {"recurrence": "Weekly"}], ids=str)
def test_it_leaves_today_once_no_date_of_it_has_come(env, fields):
    t = make(env, due="2026-10-01")
    put(env)
    logged = len(Model(env[0]).status_log_of(t))
    edits.change_task(*env, SETTINGS, t, NOW, **fields)
    told = len(Model(env[0]).status_log_of(t))
    assert put(env, NOW + timedelta(minutes=1)) == [t] and on_today(env) == [] and told > logged
    assert len(Model(env[0]).status_log_of(t)) == told  # untold, as its Remove is
    assert put(env, NOW + timedelta(minutes=2)) == []


def test_dated_back_or_unparked_the_same_day_it_comes_again(env):
    t = make(env, due="2026-10-01")
    put(env)
    edits.change_task(*env, SETTINGS, t, NOW, state="Parked")
    put(env)
    edits.change_task(*env, SETTINGS, t, NOW, state="In progress")
    assert put(env) == [t] and on_today(env) == [t]  # DocRepo took it off, not the owner


def test_a_key_date_done_or_a_tie_moved_takes_it_off_too(env):
    a, first, b = make(env, "Key date"), make(env, "First", due="2026-10-20"), make(env, "Tied", due="2026-10-08")
    kid = key_date(env, a, None, "2026-10-08")
    tie(env, b, first)
    put(env)
    assert set(on_today(env)) == {a, b}
    edits.set_key_date_done(*env, kid, True, NOW)
    edits.change_task(*env, SETTINGS, first, NOW, due="2026-11-20")
    assert set(put(env)) == {a, b} and on_today(env) == []


def test_it_stays_while_a_date_has_come_on_now_or_once_the_owner_added_it(env):
    keyed, now, added, theirs = (make(env, x, due="2026-10-01") for x in ("Key date too", "On Now", "Added again", "Reminder ahead"))
    key_date(env, keyed, None, "2026-10-08")
    put(env)
    current.put(env[0], now)
    env[0].commit()
    edits.add_to_today(*env, added, "", NOW)
    for t in (keyed, now, added):
        edits.change_task(*env, SETTINGS, t, NOW, due="2026-10-20")
    edits.change_task(*env, SETTINGS, theirs, NOW, reminder="2026-10-15")
    assert put(env) == [] and set(on_today(env)) == {keyed, now, added, theirs}
    current.take(env[0], now)
    env[0].commit()
    assert put(env) == [now]


def test_every_way_of_adding_it_makes_it_the_owners(env):
    from docrepo import agenda
    from docrepo.model import TODAY

    a, b, c, d = (make(env, x, due="2026-10-01") for x in "ABCD")
    put(env)
    agenda.add_item(env[0], subject=a, target=TODAY, note="", added="2026-10-08 10:00:00", added_by="C000009")  # **today
    edits.add_activity_to_agenda(*env, TODAY, [(b, "")], NOW)
    edits.close_today_item(*env, item(env, c), "Done", NOW)
    agenda.reopen_item(env[0], next(x.id for x in Model(env[0]).agenda if x.subject == c), at_end=True)  # Back on Today
    edits.change_task(*env, SETTINGS, d, NOW, reminder="2026-10-08")
    edits.reminders_to_today(*env, SETTINGS, NOW)  # its reminder asked for it today
    for t in (a, b, c, d):
        edits.change_task(*env, SETTINGS, t, NOW, due="2026-10-20")
    assert put(env) == [] and set(on_today(env)) == {a, b, c, d}
    assert "Agenda" in [e.field for e in Model(env[0]).status_log_of(b)]  # and told as an add is


def test_split_off_without_its_dates_the_new_tasks_place_on_today_is_the_owners(env):
    from docrepo import split

    for moves in (False, True):
        t = make(env, f"Pump swap {moves}", due="2026-10-01")
        put(env)
        new = split.split_off(*env, SETTINGS, t, split.SplitChoice("Swap it", dates=moves), NOW).undo.new
        put(env)
        assert new in on_today(env)
        assert next(a.added_by for a in Model(env[0]).today_items() if a.subject == new) == (edits.DUE if moves else split.VIA)


def test_one_the_owner_put_on_today_is_never_taken_off(env):
    t = make(env, due="2026-10-20")
    edits.add_to_today(*env, t, "", NOW)
    assert put(env) == [] and on_today(env) == [t]


# ---- the rest of the review ----
def test_a_projects_own_dates_arent_why_and_dont_keep_it_on_today(env):
    p = make(env, "Pump upgrade", project=True, due="2026-10-01")
    kid = key_date(env, p, None, "2026-10-08")
    put(env)
    assert [(x.task, x.why) for x in rows(env)] == [(p, ("Key date",))]
    change(env, (p, kid, "2026-10-12"))
    assert on_today(env) == [] and Model(env[0]).task(p).due == "2026-10-01" and put(env) == []


def test_taken_off_after_midnight_it_is_back_that_morning(env):
    t = make(env, due="2026-10-07")
    wednesday = NOW - timedelta(days=1)
    put(env, wednesday)
    edits.close_today_item(*env, item(env, t), "Removed", datetime(2026, 10, 8, 0, 10))
    assert put(env) == [t]
    edits.close_today_item(*env, item(env, t), "Removed", datetime(2026, 10, 8, 8, 0))  # from the reminder time on, for the day
    assert put(env) == []


def test_the_day_begins_at_the_reminder_time(env):
    assert lists.day_began(DAY, SETTINGS) == "2026-10-08 08:00:00"
    assert lists.day_began(DAY, Settings(reminder_time="06:30")) == "2026-10-08 06:30:00"
    assert lists.day_began(DAY, Settings(reminder_time="early")) == "2026-10-08 08:00:00"
