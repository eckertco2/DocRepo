"""Taking a project off Today (release 5.342, the design workspace's ``docs/mods/work-and-places-plan.md``, decisions 1717 to
1727), without its window: the day each task comes back against the rules that really put it on Today, what's listed, one
save and its Undo. Every name here is made up."""
from __future__ import annotations

import itertools
import random
from datetime import date, datetime, timedelta

import pytest

from docrepo import agenda, current, db, edits, lists, off_today, pages, priorities, tasks, today_bulk
from docrepo.config import Settings
from docrepo.db import transaction
from docrepo.model import TODAY, Model, Tie
from docrepo.off_today import NEVER, Back, Board, Step, comes_back
from docrepo.tasks import KeyDateRow
from docrepo.today_bulk import Edit

SETTINGS = Settings(me="P001")
WEEK = frozenset(range(5))
NOW = datetime(2026, 10, 8, 9, 0)  # a Thursday
DAY = NOW.date()
MADE = datetime(2026, 9, 1, 8, 0)
FRI, MON, NEXT = "2026-10-09", "2026-10-12", "2026-10-15"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    yield conn, data_root, fs
    conn.close()


def make(env, title="Rigging plan", under: str | None = None, **fields) -> str:
    return tasks.create_task(env[0], SETTINGS, title=title, at=MADE, created_by="Browse tool", parents=[under] if under else [], **fields)


def key_dates(env, task: str, *rows: tuple[str | None, str | None, str]) -> list[int]:
    tasks.set_key_dates(env[0], task, [KeyDateRow(*r) for r in rows], at=MADE, via="Browse tool")
    return [r.id for r in tasks.key_date_rows(env[0], task)]


def add(env, *ids: str) -> None:
    for x in ids:
        edits.add_to_today(*env, x, "", NOW)


@pytest.fixture
def project(env) -> str:
    """A project on Today, and first on Now, with nothing under it."""
    p = make(env, "Cooling tower repair", project=True)
    add(env, p)
    current.put(env[0], make(env, "Something else"))
    current.put(env[0], p)
    return p


def view(env, project: str, at=NOW) -> off_today.View:
    return off_today.view(Model(env[0]), project, at, SETTINGS, current.stored(env[0]))


def apply(env, project: str, *edits_: Edit, steps=(), how="Removed", at=NOW, shown=None):
    return off_today.apply(*env, SETTINGS, shown or view(env, project, at), list(edits_), list(steps), how, at)


def on_today(env) -> set:
    return {a.subject for a in Model(env[0]).today_items()}


def everything(env) -> dict:
    """All it can touch, but the status log, which only grows, and what was made since."""
    q = ("SELECT id, state, closed, start, due, deadline, reminder, reminder_repeat, reminder_until FROM tasks WHERE coalesce(discarded, '') = '' ORDER BY id",
         "SELECT * FROM task_dates ORDER BY id", "SELECT * FROM task_ties ORDER BY 1, 2", "SELECT * FROM agenda_items ORDER BY id",
         "SELECT * FROM work_calendar ORDER BY 1, 2, 3")
    return {x: [tuple(r) for r in env[0].execute(x)] for x in q} | {"now": tuple(current.stored(env[0]))}


# ---- comes_back, against what really puts a task on Today (decision 1719) ----
def really(m: Model, wanted: set[str], start: date, days: int = 45) -> dict[str, date]:
    """The first day, from ``start`` on, that the reminders or the due dates pick each task."""
    found: dict[str, date] = {}
    for n in range(days):
        day = start + timedelta(days=n)
        for t in (*lists.reminders_due(m, day), *lists.due_for_today(m, day, SETTINGS)):
            if t.id in wanted:
                found.setdefault(t.id, day)
    return found


REMINDERS = (None, "2026-10-05", "2026-10-08", "2026-10-13", "repeating", "picked")
DUES = (None, "2026-10-05", "2026-10-08", "2026-10-12", "2026-10-20")
DEADLINES = (None, "2026-10-01", "2026-10-11")
KEYS = (None, (None, "2026-10-06"), (FRI, None), ("2026-10-01", "2026-10-14"), "done")
KINDS = ({}, {"state": "Parked"}, {"recurrence": "Weekly"}, {"project": True}, {"state": "Closed"})


@pytest.mark.parametrize("taken_off", [None, "Removed", "Done", edits.DUE])
@pytest.mark.parametrize("hour", [7, 9])  # before the reminder time, when the day before's Today hasn't ended, and after it
def test_every_mix_of_dates_comes_back_the_day_the_rules_first_pick_it(env, taken_off, hour):
    at, made = NOW.replace(hour=hour), {}
    conn = env[0]
    with transaction(conn):
        for reminder, due, deadline, key, kind in itertools.product(REMINDERS, DUES, DEADLINES, KEYS, KINDS):
            repeats = reminder in ("repeating", "picked")
            t = make(env, "A", due=due, deadline=deadline, **kind)
            values = {"reminder": "2026-10-16" if repeats else reminder, "reminder_repeat": "week:fri" if repeats else None}
            conn.execute("UPDATE tasks SET reminder = ?, reminder_repeat = ? WHERE id = ?", (*values.values(), t))
            if reminder == "picked":
                tasks.record(conn, t, MADE, "Later", [tasks.Change("Reminder", None, values["reminder"])])
            if key == "done":
                conn.execute("INSERT INTO task_dates (task, end_day, done, pos) VALUES (?, '2026-10-02', '2026-10-02', 1)", (t,))
            elif key:
                conn.execute("INSERT INTO task_dates (task, start_day, end_day, pos) VALUES (?, ?, ?, 1)", (t, *key))
            if taken_off:
                conn.execute("INSERT INTO agenda_items (subject, target, note, added, added_by, closed, how, closed_by) VALUES (?, ?, '', ?, ?, ?, ?, ?)",
                             (t, TODAY, "2026-10-07 08:00:00", "Browse tool", at.strftime("%Y-%m-%d %H:%M:%S"),
                              "Done" if taken_off == "Done" else "Removed", edits.DUE if taken_off == edits.DUE else "Today"))
            made[t] = (reminder, due, deadline, key, kind)
    m = Model(conn)
    board, truth = Board(m, at, SETTINGS), really(m, set(made), DAY)
    assert len(made) == 2250 and len(truth) > 900
    wrong = {made[t]: (b.day, truth.get(t)) for t in made if (b := comes_back(m, m.task(t), board)).day != truth.get(t) or b.here}
    assert not wrong, list(wrong.items())[:5]


@pytest.mark.parametrize("hour", [7, 9])
def test_the_project_being_taken_off_comes_back_the_day_the_rules_pick_it(env, hour):
    """``leaving``: the same answer before it's taken off as the rules give once it is."""
    at, ids = NOW.replace(hour=hour), []
    for reminder, key in itertools.product((None, "2026-10-13"), KEYS[:4]):
        p = make(env, "P", project=True, reminder=reminder, due="2026-10-01")
        if key:
            key_dates(env, p, (*key, "Vendor test"))
        ids.append(p)
    add(env, *ids)
    m = Model(env[0])
    board = Board(m, at, SETTINGS)
    said = {p: comes_back(m, m.task(p), board, leaving=True).day for p in ids}
    for p in ids:
        edits.close_today_item(*env, next(a.id for a in m.today_items() if a.subject == p), "Done", at)
    truth = really(Model(env[0]), set(ids), DAY)
    assert said == {p: truth.get(p) for p in ids} and any(said.values()) and not all(said.values())


def test_a_reminder_picked_now_on_a_repeating_one_holds_it(env):
    """As the window has it before OK, and as the rules have it after."""
    p = make(env, "Cooling tower repair", project=True)
    t = make(env, "Weekly walkdown", p, due=FRI)
    tasks.update_task(env[0], SETTINGS, t, at=MADE, via="Browse tool", reminder=MON, reminder_repeat="week:mon")
    add(env, p)
    m, v = Model(env[0]), view(env, p)
    assert v.lines[0].back == Back(date(2026, 10, 9), "Due")  # its next time holds nothing back
    e = Edit(t, dates={"reminder": NEXT})
    assert off_today.outlook(m, v, [e])[t] == Back(date(2026, 10, 15), "Reminder")
    apply(env, p, e)
    m = Model(env[0])
    assert really(m, {t}, DAY) == {t: date(2026, 10, 15)} and comes_back(m, m.task(t), Board(m, NOW, SETTINGS)).day == date(2026, 10, 15)
    asked = env[0].execute(f"SELECT {edits._PICKED} FROM tasks t WHERE t.id = :t", {"today": TODAY, "t": t}).fetchone()[0]  # noqa: S608 - DocRepo's own SQL
    assert asked and lists.day_picked(m, m.task(t))  # docs.db is asked the same


def test_what_brings_it_back_is_named(env):
    m_due, dead, key = make(env, "A", due=FRI, deadline="2026-10-01"), make(env, "B", deadline=FRI), make(env, "C")
    key_dates(env, key, (FRI, "2026-10-14", "Vendor test"))
    m = Model(env[0])
    board = Board(m, NOW, SETTINGS)
    assert [comes_back(m, m.task(x), board) for x in (m_due, dead, key)] == [
        Back(date(2026, 10, 9), "Due"), Back(date(2026, 10, 9), "Deadline"), Back(date(2026, 10, 14), "Vendor test", key=True)]


# ---- what the window shows (decisions 1718, 1720 and 1721) ----
def test_every_open_task_under_it_soonest_first_meetings_left_out(env, project):
    a = make(env, "No day A", project)
    late = make(env, "By Thursday", project, due=NEXT)
    here = make(env, "On Today", project)
    parked = make(env, "Waiting for parts", project, state="Parked", reminder=FRI)
    inner = make(env, "Fan deck", project, project=True)
    deep = make(env, "Get a crane quote", inner, reminder=FRI)
    make(env, "Finished", project, state="Closed")
    kickoff = make(env, "Kickoff", project, meeting=True, reminder=FRI)
    weekly = make(env, "Weekly review", project, meeting=True, recurrence="Weekly", reminder=FRI)
    held = make(env, "From the kickoff", kickoff)
    folder = make(env, "Drawings", project, collection=True)
    kept = make(env, "Print P-204A's drawing", folder)
    add(env, here)
    v = view(env, project)
    assert [x.row.task for x in v.lines] == [here, deep, late, a, inner, held, kept, parked]
    assert [x.parked for x in v.lines] == [False] * 7 + [True] and weekly not in {r.task for r in v.rows}
    assert v.lines[0].back == Back(here=True) and v.lines[-1].back == NEVER and v.back == NEVER


def test_a_meeting_never_counts_as_coming_back(env, project):
    make(env, "Weekly review", project, meeting=True, recurrence="Weekly", reminder=FRI)
    v = view(env, project)
    assert v.lines == () and off_today.next_words("P", off_today.soonest([("P", "P", v.back)]), DAY) == off_today.NOTHING


def test_a_parked_task_on_today_is_on_today(env, project):
    t = make(env, "Waiting for parts", project, state="Parked")
    add(env, t)
    assert view(env, project).lines[0].back.here and not view(env, project).lines[0].parked


def test_the_update_and_who_is_asked_about(env, project):
    assert view(env, project).update == ""
    tasks.update_task(env[0], SETTINGS, project, at=NOW, via="Browse tool", current_status="Scaffold is up.\nCrane next.")
    assert view(env, project).update == "Scaffold is up. Crane next."
    m = Model(env[0])
    closed, plain = make(env, "Done with", project=True, state="Closed"), make(env, "A task")
    parked = make(env, "Not now", project=True, state="Parked")
    m = Model(env[0])
    assert [off_today.asks(m, x) for x in (project, parked, closed, plain, None)] == [True, True, False, False, False]


def test_the_words_of_what_comes_next():
    say = lambda found, **kw: off_today.next_words("T000001", found, DAY, **kw)  # noqa: E731 - three words, used here only
    assert say(("T000002", "Get a crane quote", Back(date(2026, 10, 9), "Due"))) == "Back on Today Fri 9 Oct: Get a crane quote"
    assert say(("T000002", "Get a crane quote", Back(DAY, "Due"))) == "Back on Today later today: Get a crane quote"
    assert say(("T000002", "Get a crane quote", Back(here=True))) == "Get a crane quote is on Today now"
    assert say(("T000001", "Cooling tower repair", Back(date(2026, 10, 9), "Reminder"))) == "Back on Today Fri 9 Oct: its Reminder"
    assert say(("T000001", "Cooling tower repair", Back(date(2026, 10, 9), "FAT", key=True))) == "Back on Today Fri 9 Oct: its key date, FAT"
    assert say(None) == off_today.NOTHING and say(None, parked=True) == off_today.NOTHING_PARKED
    a, b = Back(date(2026, 10, 9), "Due"), Back(here=True)
    assert off_today.soonest([("1", "A", NEVER), ("2", "B", a), ("3", "C", b)]) == ("3", "C", b) and off_today.soonest([("1", "A", NEVER)]) is None
    # a task of the project's own title is still that task, not "its Due"
    assert say(("T000002", "Cooling tower repair", Back(date(2026, 10, 9), "Due"))) == "Back on Today Fri 9 Oct: Cooling tower repair"


# ---- OK (decision 1726) ----
@pytest.mark.parametrize("how", ["Done", "Removed"])
def test_off_today_and_off_now_with_nothing_logged(env, project, how):
    t = make(env, "Get a crane quote", project, due=FRI)
    was, logged, n = everything(env), tasks.last_log(env[0]), Model(env[0]).task(project).reviewed
    out = apply(env, project, how=how)
    assert out.message == "Cooling tower repair is off Today. Get a crane quote comes back Fri 9 Oct."
    m = Model(env[0])
    item = next(a for a in m.agenda if a.subject == project)
    assert (item.how, item.closed_by) == (how, "Today") and project not in current.stored(env[0]) and t not in on_today(env)
    assert tasks.last_log(env[0]) == logged and m.task(project).state == "Not started" and m.task(project).reviewed == n  # decision 1727
    assert edits.due_to_today(*env, SETTINGS, NOW) == []
    back = off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert back.message == "Cooling tower repair is back on Today, as it was." and everything(env) == was
    assert current.stored(env[0])[0] == project


def test_rows_steps_and_its_reminder_in_one_save_and_undo(env, project):
    a, b, c = make(env, "A", project), make(env, "B", project, due=FRI), make(env, "C", project)
    add(env, b)
    current.put(env[0], b, None)
    was = everything(env)
    out = apply(env, project, Edit(a, dates={"reminder": NEXT}), Edit(b, dates={"due": MON}), Edit(c, "Closed"), Edit(project, dates={"reminder": MON}),
                steps=[Step("Get a  crane quote", reminder=FRI), Step("Tell Dana")])
    m = Model(env[0])
    crane, dana = out.undo.steps
    assert (m.task(a).reminder, m.task(b).due, m.task(c).state, m.task(project).reminder) == (NEXT, MON, "Closed", MON)
    assert (m.task(crane).title, m.task(crane).reminder, m.task(crane).state, m.parents_of(crane)) == ("Get a crane quote", FRI, "Not started", [project])
    assert m.task(dana).reminder is m.task(dana).due is None and m.task(dana).created_by == off_today.VIA
    assert on_today(env) == {b}  # added by the owner, its Due not come, so it stays
    assert out.message == "Cooling tower repair is off Today. B is on Today now."
    back = off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert everything(env) == was and back.message.endswith("The 2 steps made are discarded.")
    m = Model(env[0])
    assert m.task(crane).discarded and m.task(crane).discard_reason == off_today.UNDONE_REASON


def test_a_task_under_it_leaves_today_by_bulk_today_edits_rule(env, project):
    t = make(env, "Overdue", project, due="2026-10-07")
    edits.due_to_today(*env, SETTINGS, NOW)
    was = everything(env)
    v = view(env, project)
    e = Edit(t, dates={"due": MON})
    assert off_today.outlook(Model(env[0]), v, [e])[t] == Back(date(2026, 10, 12), "Due")
    out = apply(env, project, e)
    assert on_today(env) == set() and out.message.endswith("Overdue comes back Mon 12 Oct.")
    off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert everything(env) == was


def test_nothing_comes_back_and_everything_closed(env, project):
    assert apply(env, project).message == "Cooling tower repair is off Today. Nothing under it comes back by itself."
    add(env, project)
    t = make(env, "Last one", project)
    out = apply(env, project, Edit(t, "Closed"))
    assert out.message.endswith("Nothing under it comes back by itself.") and Model(env[0]).task(project).state == "Not started"


def test_its_own_key_date_brings_it_back(env, project):
    key_dates(env, project, (None, "2026-10-06", "Vendor test"))
    assert view(env, project).back == Back(date(2026, 10, 9), "Vendor test", key=True)  # come already, so tomorrow
    assert apply(env, project).message.endswith("It comes back Fri 9 Oct.")
    assert edits.due_to_today(*env, SETTINGS, NOW) == [] and edits.due_to_today(*env, SETTINGS, NOW + timedelta(days=1)) == [project]


def test_a_tied_due_stays_as_it_was_shown(env, project):
    first, second = make(env, "Order the parts", project, due=FRI), make(env, "Fit the parts", project, due=MON)
    tasks.put_ties(env[0], second, {"due": Tie(first, "end", 1)}, MADE, "Browse tool")
    row = {x.row.task: x.row for x in view(env, project).lines}
    assert row[second].held["due"] == today_bulk.TIED
    with pytest.raises(edits.EditError, match="tied"):
        apply(env, project, Edit(second, dates={"due": None}))
    apply(env, project, Edit(first, dates={"due": NEXT}))
    assert Model(env[0]).task(second).due == MON


def test_a_task_of_the_projects_own_title_is_named_as_itself(env, project):
    make(env, "Cooling tower repair", project, due=FRI)
    assert apply(env, project).message == "Cooling tower repair is off Today. Cooling tower repair comes back Fri 9 Oct."


# ---- dates tied to the ones changed: the promise is what OK does ----
def test_a_task_tied_to_the_date_being_set_gets_its_own_and_is_counted(env, project):
    order, prep = make(env, "Order parts", project), make(env, "Prep site", project)
    tasks.put_ties(env[0], prep, {"due": Tie(order, "end", 2, "workdays", "before")}, MADE, "Browse tool")
    m, v, e = Model(env[0]), view(env, project), Edit(order, dates={"due": "2026-10-20"})
    assert Model(env[0]).task(prep).due is None
    said = off_today.outlook(m, v, [e])
    assert said == {order: Back(date(2026, 10, 20), "Due"), prep: Back(date(2026, 10, 16), "Due")}
    assert apply(env, project, e).message == "Cooling tower repair is off Today. Prep site comes back Fri 16 Oct. Moved 1 task with it."


def test_followers_through_a_task_elsewhere_and_a_start_with_a_duration(env, project):
    order, far = make(env, "Order parts", project), make(env, "Elsewhere", due=MON)
    fit, last = make(env, "Fit", project, duration=3), make(env, "Last", project)
    tasks.put_ties(env[0], far, {"due": Tie(order, "end", 1)}, MADE, "Browse tool")
    tasks.put_ties(env[0], fit, {"start": Tie(far, "end", 0)}, MADE, "Browse tool")
    tasks.put_ties(env[0], last, {"due": Tie(fit, "end", 1, "weeks")}, MADE, "Browse tool")
    e, v = Edit(order, dates={"due": NEXT}), view(env, project)  # Elsewhere Fri 16, Fit Fri 16 to Tue 20, Last Tue 27
    said = off_today.outlook(Model(env[0]), v, [e])
    apply(env, project, e)
    m = Model(env[0])
    assert [(x, said[x].day) for x in (order, fit, last)] == [(x, date.fromisoformat(m.task(x).due)) for x in (order, fit, last)]
    assert m.task(far).due == "2026-10-16" and m.task(last).due == "2026-10-27"


@pytest.mark.parametrize("seed", range(40))
def test_what_it_promises_is_what_the_rules_then_do(env, seed):
    """A made-up project with ties, dates, states and changes at random: each task's promised day is the first the real rules
    pick it, stepped a day at a time after OK and the minute's tick."""
    r = random.Random(seed)  # noqa: S311 - made-up work, not a secret
    day = lambda lo=-6, hi=20: (DAY + timedelta(days=r.randint(lo, hi))).isoformat()  # noqa: E731 - used here only
    p = make(env, "P", project=True, due=day() if r.random() < 0.3 else None)
    ids = [p]
    for n in range(12):
        kind = r.choice([{}, {}, {}, {}, {"state": "Parked"}, {"project": True}, {"meeting": True}, {"state": "Closed"}])
        under = None if r.random() < 0.15 else r.choice([x for x in ids])
        ids.append(make(env, f"T{n}", under, **kind, due=day() if r.random() < 0.35 else None, deadline=day() if r.random() < 0.2 else None,
                        reminder=day() if r.random() < 0.2 else None, duration=r.choice([None, None, 1, 4])))
    for x in ids[2:]:
        for f in r.sample(["due", "start"], r.choice([0, 1, 1, 1, 2])):
            tie = Tie(r.choice(ids[1:ids.index(x)]), r.choice(["start", "end"]), r.randint(0, 5), r.choice(["workdays", "weeks"]), r.choice(["before", "after"]))
            tasks.put_ties(env[0], x, {**tasks.get_task(env[0], x).ties, f: tie}, MADE, "Browse tool")
    env[0].commit()
    add(env, p)
    edits.reminders_to_today(*env, SETTINGS, NOW)
    edits.due_to_today(*env, SETTINGS, NOW)
    v, m = view(env, p), Model(env[0])
    todo = []
    for row in r.sample([x.row for x in v.lines], min(4, len(v.lines))):
        dates = {f: day(0) for f in ("reminder", "due") if r.random() < 0.6 and not (f == "due" and row.is_project)}
        todo.append(Edit(row.task, r.choice([None, None, "In progress", "Parked", "Closed"]), {} if not dates else dates))
    todo = [e if e.state != "Closed" else Edit(e.task, "Closed") for e in todo if e.count and e.state != v_state(v, e.task)]
    said = {x.row.task: x.back.day for x in v.lines} | {p: v.back.day} | {x: b.day for x, b in off_today.outlook(m, v, todo).items()}
    here = {x.row.task for x in v.lines if x.back.here} - set(off_today.outlook(m, v, todo)) | {x for x, b in off_today.outlook(m, v, todo).items() if b.here}
    apply(env, p, *todo, shown=v)
    edits.reminders_to_today(*env, SETTINGS, NOW + timedelta(minutes=1))
    now_on = on_today(env)
    truth = {x: DAY for x in now_on if x not in here}
    edits.due_to_today(*env, SETTINGS, NOW + timedelta(minutes=1))
    now_on = on_today(env)
    truth = {x: DAY for x in now_on if x not in here}
    for x, d in really(Model(env[0]), set(said), DAY, 60).items():
        truth.setdefault(x, d)
    assert here <= now_on
    assert said == {x: None if x in here else truth.get(x) for x in said}


def v_state(v, task: str) -> str:
    return next(x.state for x in v.rows if x.task == task)


# ---- the minute's tick while the window is open ----
def test_what_only_the_tick_changed_is_no_reason_to_refuse(env, project):
    d = make(env, "D", project, due="2026-10-08")
    edits.due_to_today(*env, SETTINGS, NOW)
    tasks.update_task(env[0], SETTINGS, d, at=NOW, via="Browse tool", due=NEXT)
    a, b, c = make(env, "A", project), make(env, "B", project, reminder="2026-10-08"), make(env, "C", project, due="2026-10-08")
    shown = view(env, project)
    edits.reminders_to_today(*env, SETTINGS, NOW + timedelta(minutes=1))
    edits.due_to_today(*env, SETTINGS, NOW + timedelta(minutes=1))
    m = Model(env[0])
    assert m.task(b).reminder is None and on_today(env) == {project, b, c}  # used up, put on, and D taken off
    assert off_today.changes(m, shown, view(env, project), [Edit(a, "In progress")]) == []
    was = everything(env)
    out = apply(env, project, Edit(a, "In progress"), shown=shown)
    assert on_today(env) == {b, c} and Model(env[0]).task(a).state == "In progress"
    off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert everything(env) == was


def test_the_projects_own_reminder_used_up_meanwhile_is_no_reason_either(env, project):
    tasks.update_task(env[0], SETTINGS, project, at=MADE, via="Browse tool", reminder="2026-10-08")
    shown = view(env, project)
    edits.reminders_to_today(*env, SETTINGS, NOW)
    apply(env, project, Edit(project, dates={"reminder": NEXT}), shown=shown)
    assert Model(env[0]).task(project).reminder == NEXT


def test_the_tick_on_a_row_changed_here_or_a_reminder_taken_off_by_hand_still_refuses(env, project):
    a, b = make(env, "A", project, reminder="2026-10-08"), make(env, "B", project, reminder="2026-10-08")
    shown = view(env, project)
    edits.reminders_to_today(*env, SETTINGS, NOW)
    with pytest.raises(edits.EditError, match="A has changed"):
        apply(env, project, Edit(a, dates={"reminder": NEXT}), shown=shown)
    shown = view(env, project)
    edits.change_task(*env, SETTINGS, b, NOW, reminder=FRI)
    with pytest.raises(edits.EditError, match="B has changed"):
        apply(env, project, shown=shown)


def test_what_changed_is_said(env, project):
    a, gone = make(env, "A", project), make(env, "Gone", project)
    shown = view(env, project)
    make(env, "New", project)
    edits.change_task(*env, SETTINGS, a, NOW, due=FRI, state="In progress")
    edits.set_states(*env, SETTINGS, {gone: "Closed"}, NOW)
    said = off_today.changes(Model(env[0]), shown, view(env, project), [])
    assert sorted(said) == ["A: its state and Due have changed", "Gone isn't an open task under it any more", "New has been added"]


# ---- refusals ----
def test_a_refusal_changes_nothing(env, project):
    t, other = make(env, "A", project), make(env, "B", project)
    shown = view(env, project)
    was = everything(env)
    for bad, words in ((dict(steps=[Step("Late", due="2026-10-07")]), "before today"), (dict(steps=[Step("  ")]), "needs some words")):
        with pytest.raises(edits.EditError, match=words):
            apply(env, project, Edit(t, dates={"reminder": FRI}), shown=shown, **bad)
    for e, words in ((Edit(t, dates={"reminder": "2026-10-07"}), "before today"), (Edit(project, dates={"reminder": "2026-10-08"}), "after today")):
        with pytest.raises(edits.EditError, match=words):
            apply(env, project, e, shown=shown, steps=[Step("Not made")])
    assert everything(env) == was
    tasks.update_task(env[0], SETTINGS, other, at=NOW, via="Browse tool", due=FRI)  # a row not even changed here
    was = everything(env)
    with pytest.raises(edits.EditError, match="B has changed"):
        apply(env, project, Edit(t, dates={"reminder": FRI}), shown=shown)
    assert everything(env) == was


@pytest.mark.parametrize("change", ["new task", "moved away", "off Today", "closed", "its reminder"])
def test_refused_once_what_it_showed_has_changed(env, project, change):
    t = make(env, "A", project)
    shown = view(env, project)
    if change == "new task":
        make(env, "New", project)
    elif change == "moved away":
        edits.edit_task(*env, SETTINGS, t, NOW, parents=[])
    elif change == "off Today":
        edits.close_today_item(*env, shown.project.item, "Done", NOW)
    elif change == "closed":
        edits.set_states(*env, SETTINGS, {project: "Closed"}, NOW)
    else:
        edits.change_task(*env, SETTINGS, project, NOW, reminder=FRI)
    was = everything(env)
    with pytest.raises(edits.EditError):
        apply(env, project, shown=shown)
    assert everything(env) == was


def test_a_repeating_reminder_cant_be_cleared(env, project):
    t = make(env, "Weekly walkdown", project)
    tasks.update_task(env[0], SETTINGS, t, at=MADE, via="Browse tool", reminder=MON, reminder_repeat="week:mon")
    with pytest.raises(edits.EditError, match="repeats"):
        apply(env, project, Edit(t, dates={"reminder": None}))


# ---- Undo ----
USES = {
    "an update": lambda env, x, p: edits.change_task(*env, SETTINGS, x, NOW, current_status="Asked"),
    "a state": lambda env, x, p: edits.set_states(*env, SETTINGS, {x: "Closed"}, NOW),
    "a subtask": lambda env, x, p: make(env, "Under it", x),
    "on Today": lambda env, x, p: add(env, x),
    "on an agenda": lambda env, x, p: agenda.add_item(env[0], subject=x, target=p, note="", added="2026-10-08 09:00:00", added_by="Browse tool"),
    "on Now": lambda env, x, p: current.put(env[0], x),
    "a meeting's link": lambda env, x, p: env[0].execute("INSERT INTO meeting_links (key, subject, task, linked) VALUES ('crane', 'Crane', ?, '2026-10-08 09:00:00')", (x,)),
    "a key date": lambda env, x, p: key_dates(env, x, (None, NEXT, "Vendor test")),
}


@pytest.mark.parametrize("use", USES)
def test_undo_is_refused_once_a_step_is_used(env, project, use):
    out = apply(env, project, steps=[Step("Get a crane quote", reminder=NEXT)])
    USES[use](env, out.undo.steps[0], project)
    was = everything(env)
    with pytest.raises(edits.EditError, match="Get a crane quote has changed"):
        off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert everything(env) == was


def test_every_table_that_can_name_a_step_is_asked(env):
    """Each column that refers to a task, but those a line in its status log tells of, those that go with a capture, a notes
    page or a template's use, which are asked by those, and DocRepo's own (the reminders shown, the calendar)."""
    told = {("captures", "meeting"), ("follows", "task"), ("reminders_shown", "task"), ("status_log", "task"), ("task_labels", "task"), ("task_links", "task"),
            ("task_page_versions", "task"), ("task_parents", "child"), ("task_people", "task"), ("task_references", "task"), ("task_template", "task"),
            ("task_template", "tree"), ("task_ties", "task"), ("work_calendar", "task")}
    named = set()
    for (table,) in env[0].execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        named |= {(table, r["from"]) for r in env[0].execute(f"PRAGMA foreign_key_list({table})") if r["table"] == "tasks"}
    asked = set(off_today._NAMING.items()) | {("captures", c) for c in ("task", "created_task", "filed_to")} | {("agenda_items", c) for c in ("target", "subject")}
    assert ("saved_copies", "task") in asked and ("meeting_links", "task") in asked
    assert named - asked == told


def test_undo_is_refused_once_a_row_or_the_project_has_changed(env, project):
    t = make(env, "A", project)
    out = apply(env, project, Edit(t, dates={"reminder": NEXT}))
    edits.change_task(*env, SETTINGS, project, NOW, current_status="Crane booked")
    with pytest.raises(edits.EditError, match="Cooling tower repair has changed"):
        off_today.undo(*env, SETTINGS, out.undo, NOW)


def test_undo_after_the_dates_it_set_came_by_themselves(env, project):
    """A step due today, and a Reminder of today, go on Today a minute later: OK's own doing, so Undo puts it back too."""
    t = make(env, "A", project)
    was = everything(env)
    out = apply(env, project, Edit(t, dates={"reminder": "2026-10-08"}), steps=[Step("Due now", due="2026-10-08"), Step("Remind now", reminder="2026-10-08")])
    later = NOW + timedelta(minutes=1)
    edits.reminders_to_today(*env, SETTINGS, later)
    edits.due_to_today(*env, SETTINGS, later)
    assert on_today(env) == {t, *out.undo.steps}
    off_today.undo(*env, SETTINGS, out.undo, later)
    assert on_today(env) == {project}
    now = everything(env)
    for q in was:
        assert now[q] == was[q] or "agenda_items" in q


def test_now_keeps_the_others_and_gives_it_its_place_back(env, project):
    other = current.stored(env[0])[1]
    third = make(env, "Third")
    current.put(env[0], third)  # third, project, other
    out = apply(env, project)
    assert current.stored(env[0]) == [third, other]
    off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert current.stored(env[0]) == [third, project, other]


def test_the_pages_are_written_once_and_say_it(env, project, monkeypatch):
    t = make(env, "A", project)
    calls = []
    real = edits.write_touched_pages
    monkeypatch.setattr(off_today, "write_touched_pages", lambda *a, **kw: (calls.append(a[5]), real(*a, **kw))[1])
    out = apply(env, project, Edit(t, dates={"reminder": FRI}), steps=[Step("Get a crane quote")])
    assert len(calls) == 1 and out.problems == []
    page = (env[1] / "Tasks" / t / "Task.md").read_text(encoding="utf-8")
    assert "Off Today" in page and (env[1] / "Tasks" / out.undo.steps[0] / "Task.md").exists()


def test_no_page_is_left_stale(env, project):
    """The project's subtasks' pages aren't written for its own change (release 5.342's ``alone``), as they can't show it: a
    whole write after OK, and after Undo, finds nothing to change."""
    top = make(env, "Site works", project=True)
    edits.edit_task(*env, SETTINGS, project, NOW, parents=[top])
    label = make(env, "A", project)
    inner = make(env, "Fan deck", project, project=True)
    make(env, "B", inner, due=FRI)
    key_dates(env, project, (None, NEXT, "Vendor test"))
    pages.write_pages(Model(env[0]), env[1], env[2], DAY, NOW)

    def stale() -> int:
        return pages.write_pages(Model(env[0]), env[1], env[2], DAY, NOW)
    assert stale() == 0
    out = apply(env, project, Edit(label, dates={"reminder": FRI}), Edit(project, dates={"reminder": MON}), steps=[Step("Get a crane quote", due=NEXT)])
    assert stale() == 0
    off_today.undo(*env, SETTINGS, out.undo, NOW)
    assert stale() == 0
    apply(env, project)
    assert stale() == 0


def test_a_priority_and_the_review_are_left_alone(env, project):
    t = make(env, "A", project)
    priorities.place(env[0], t, "high", at=NOW, via=priorities.VIA)
    edits.mark_reviewed(*env, SETTINGS, project, NOW)
    m = Model(env[0])
    was = (m.task(t).priority, m.task(project).reviewed)
    apply(env, project, Edit(t, dates={"due": NEXT}))
    m = Model(env[0])
    assert (m.task(t).priority, m.task(project).reviewed) == was


def test_the_day_offered_is_laters_week():
    assert off_today.in_a_week(DAY, WEEK) == date(2026, 10, 15)


def test_no_test_waits_on_the_window(tmp_path):
    """``conftest.off_today_answered``, each case in a run of its own: a test that imports Qt inside itself has the window
    answered, and one that comes to it by a name nobody could see fails, without Qt imported."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    from shutil import copyfile

    here = Path(__file__).parent
    copyfile(here / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "test_named.py").write_text("def test_it():\n    from docrepo.ui.off_today import OffTodayDialog\n"
                                            "    assert OffTodayDialog.exec.__name__ == 'answered'\n", "utf-8")
    (tmp_path / "test_hidden.py").write_text("def test_it():\n    import importlib, sys\n    try:\n"
                                             "        importlib.import_module('docrepo.ui.off_today')\n    finally:\n"
                                             "        assert 'PySide6.QtWidgets' not in sys.modules\n", "utf-8")
    env = {**os.environ, "PYTHONPATH": str(here.parent), "QT_QPA_PLATFORM": "offscreen"}
    for name, passes in (("named", True), ("hidden", False)):
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"test_{name}.py", "--basetemp", str(tmp_path / name)]
        out = subprocess.run(command,  # noqa: S603 - this Python, a fixed list
                             cwd=tmp_path, env=env, capture_output=True, text=True, timeout=100)
        assert (out.returncode == 0) is passes, out.stdout + out.stderr
        assert passes or "import of docrepo.ui.off_today halted" in out.stdout
