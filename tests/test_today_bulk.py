"""Bulk today edit (release 5.339, the design workspace's ``docs/mods/today-bulk-edit-plan.md``, decisions 1696 to 1716),
without its window: what it lists and why, what leaves Today, one save and its Undo. Every name here is made up."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from docrepo import agenda, current, db, edits, lists, priorities, tasks, today_bulk
from docrepo.config import Settings
from docrepo.model import TODAY, Model, Tie
from docrepo.tasks import KeyDateRow
from docrepo.today_bulk import Edit

SETTINGS = Settings(me="P001")
WEEK = frozenset(range(5))
NOW = datetime(2026, 10, 8, 9, 0)  # a Thursday
DAY = NOW.date()
LATE, AHEAD = "2026-10-01", "2026-10-12"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    yield conn, data_root, fs
    conn.close()


def make(env, title="Rigging plan", **fields) -> str:
    return tasks.create_task(env[0], SETTINGS, title=title, at=datetime(2026, 9, 1, 8, 0), created_by="Browse tool", **fields)


def key_dates(env, task: str, *rows: tuple[str | None, str | None, str]) -> list[int]:
    tasks.set_key_dates(env[0], task, [KeyDateRow(*r) for r in rows], at=datetime(2026, 9, 1, 8, 0), via="Browse tool")
    return [r.id for r in tasks.key_date_rows(env[0], task)]


def by_date(env, at=NOW) -> list[str]:
    return edits.due_to_today(*env, SETTINGS, at)


def add(env, task: str) -> None:
    edits.add_to_today(*env, task, "", NOW)


def groups(env, at=NOW) -> list[today_bulk.Group]:
    m = Model(env[0])
    return today_bulk.groups(m, current.listed(env[0], m), at.date(), WEEK)


def rows(env, at=NOW) -> dict[str, today_bulk.Row]:
    return {r.task: r for g in groups(env, at) for r in g.rows}


def apply(env, *edits_: Edit, at=NOW, shown=None):
    return today_bulk.apply(*env, SETTINGS, list((shown or rows(env, at)).values()), list(edits_), at)


def on_today(env) -> set:
    return {a.subject for a in Model(env[0]).today_items()}


def everything(env) -> dict:
    """All it can touch, but the status log, which only grows."""
    q = ("SELECT id, state, closed, start, due, deadline, duration, lead_hours, assignee_hours, reminder, discarded, discard_reason FROM tasks ORDER BY id",
         "SELECT * FROM task_dates ORDER BY id", "SELECT * FROM task_ties ORDER BY 1, 2", "SELECT * FROM task_links ORDER BY 1, 2",
         "SELECT * FROM agenda_items ORDER BY id", "SELECT * FROM work_calendar ORDER BY 1, 2, 3")
    return {x: [tuple(r) for r in env[0].execute(x)] for x in q} | {"now": tuple(current.stored(env[0]))}


# ---- what's listed ----
def test_each_task_says_why_its_on_today(env):
    due, deadline, key, both = make(env, "Due", due=LATE), make(env, "Deadline", deadline=LATE), make(env, "Key"), make(env, "Both", due="2026-10-08")
    key_dates(env, key, (None, "2026-10-08", "Vendor test"))
    key_dates(env, both, ("2026-10-08", None, "Site access"), (None, "2026-11-20", "Shop visit"))
    remind, mine = make(env, "Reminder", reminder="2026-10-08"), make(env, "Mine", due="2026-11-01")
    edits.reminders_to_today(*env, SETTINGS, NOW)
    by_date(env)
    add(env, mine)
    edits.add_to_today(*env, None, "A note with no task", NOW)
    got = rows(env)
    assert {t: r.why for t, r in got.items()} == {due: ("Due",), deadline: ("Deadline",), key: ("Key date",), both: ("Due", "Key date"),
                                                 remind: ("Reminder",), mine: ("Added by you",)}
    assert got[remind].used and today_bulk.used_words(got[remind], DAY) == "used today" and not got[mine].used
    assert [(k.words, k.day.isoformat(), k.come) for k in got[both].keys] == [("Site access", "2026-10-08", True), ("Shop visit", "2026-11-20", False)]
    edits.change_task(*env, SETTINGS, due, NOW, due="2026-11-01")  # put there by a date that's gone since
    assert rows(env)[due].why == ("Added by you",)


def test_a_reminder_and_a_due_are_both_said(env):
    t = make(env, reminder="2026-10-08", due=LATE)
    edits.reminders_to_today(*env, SETTINGS, NOW)
    assert rows(env)[t].why == ("Reminder", "Due")


def test_the_groups_are_todays_with_now_first_and_urgent_ones_ahead(env):
    ids = {b: make(env, f"In {b or 'none'}") for b in ("critical", "high", "medium", "", "parking")}
    for b, t in ids.items():
        if b:
            priorities.place(env[0], t, b, None, at=NOW, via="Browse tool")
        add(env, t)
    hot = make(env, "Urgent", urgent=True)
    priorities.place(env[0], hot, "high", None, at=NOW, via="Browse tool")
    add(env, hot)
    now = make(env, "Working on")
    add(env, now)
    current.put(env[0], now)
    env[0].commit()
    got = groups(env)
    assert [g.key for g in got] == ["now", "critical", "high", "medium", "", "parking"]
    assert [r.task for r in got[0].rows] == [now] and got[0].rows[0].on_now
    assert [r.task for r in got[2].rows] == [hot, ids["high"]]
    edits.close_today_item(*env, next(a.id for a in Model(env[0]).today_items() if a.subject == ids["medium"]), "Done", NOW)
    assert "medium" not in [g.key for g in groups(env)]  # an empty group, and today's done ones, aren't listed


# ---- each date, and only itself ----
@pytest.mark.parametrize("field", list(today_bulk.DATES))
def test_a_date_is_set_moved_and_taken_off_alone(env, field):
    t = make(env, reminder="2026-11-02", due="2026-11-03", deadline="2026-11-04")
    add(env, t)
    want = {"reminder": "2026-11-02", "due": "2026-11-03", "deadline": "2026-11-04"}
    for value in ("2026-11-05", None, "2026-11-06"):
        if t not in on_today(env):  # a Reminder ahead takes it off
            add(env, t)
        apply(env, Edit(t, dates={field: value}))
        want[field] = value
        x = Model(env[0]).task(t)
        assert {f: getattr(x, f) for f in want} == want


def test_a_key_date_moves_whole_or_goes(env):
    t = make(env)
    a, b = key_dates(env, t, ("2026-10-05", "2026-10-07", "Shutdown"), ("2026-11-20", None, "Site access"))
    add(env, t)
    apply(env, Edit(t, keys={a: "2026-10-14", b: "2026-11-23"}))
    assert [(k.start, k.end) for k in Model(env[0]).key_dates_of(t)] == [("2026-10-12", "2026-10-14"), ("2026-11-23", None)]
    add(env, t) if t not in on_today(env) else None
    apply(env, Edit(t, keys={a: None}))
    assert [k.id for k in Model(env[0]).key_dates_of(t)] == [b]


# ---- what leaves Today (decision 1708) ----
@pytest.mark.parametrize("fields, how, change, off", [
    ({"due": LATE}, "due", {"dates": {"reminder": AHEAD}}, True),                  # (a) later, whoever added it
    ({"due": LATE}, "me", {"dates": {"reminder": AHEAD}}, True),
    ({"due": LATE}, "due", {"dates": {"reminder": "2026-10-08"}}, False),          # today isn't later
    ({"due": LATE}, "due", {"dates": {"due": AHEAD}}, True),                       # (b) moved past today
    ({"due": LATE}, "me", {"dates": {"due": AHEAD}}, True),
    ({"deadline": LATE}, "due", {"dates": {"deadline": AHEAD}}, True),
    ({"deadline": LATE}, "due", {"dates": {"due": AHEAD}}, True),                  # a Due set in front of the Deadline
    ({"due": LATE}, "due", {"dates": {"due": "2026-10-08"}}, False),
    ({"due": LATE, "deadline": LATE}, "due", {"dates": {"due": None}}, False),     # its Deadline has come too
    ({"due": LATE}, "due", {"dates": {"due": None}}, True),                        # (c) taken off, and a date put it there
    ({"due": LATE}, "me", {"dates": {"due": None}}, False),
    ({"due": LATE}, "due", {"state": "Parked"}, True),
    ({"due": LATE}, "me", {"state": "Parked"}, False),
    ({"due": LATE}, "me", {"state": "Closed"}, True),
    ({"due": LATE}, "me", {"discard": True}, True),
    ({"due": LATE}, "due", {"state": "In progress"}, False),
    ({"due": "2026-11-01"}, "me", {"dates": {"due": "2026-11-05"}}, False),        # nothing had come
    ({}, "me", {"dates": {"due": AHEAD}}, False),
], ids=str)
def test_what_leaves_today(env, fields, how, change, off):
    t = make(env, **fields)
    by_date(env) if how == "due" else add(env, t)
    row, edit = rows(env)[t], Edit(t, **change)
    assert today_bulk.leaves(row, edit, DAY) is off
    out = apply(env, edit)
    assert (t not in on_today(env)) is off and ("1 task off Today" in out.message) is off
    assert t in on_today(env) or not by_date(env, NOW + timedelta(minutes=1))  # and the minute doesn't put it back


def test_a_key_date_come_keeps_it_there_until_it_too_is_moved(env):
    t = make(env, due=LATE)
    kid = key_dates(env, t, (None, "2026-10-07", "Vendor test"))[0]
    by_date(env)
    row = rows(env)[t]
    assert not today_bulk.leaves(row, Edit(t, dates={"due": AHEAD}), DAY)
    assert today_bulk.leaves(row, Edit(t, dates={"due": AHEAD}, keys={kid: AHEAD}), DAY)
    assert today_bulk.leaves(row, Edit(t, dates={"due": None}, keys={kid: None}), DAY)


def test_one_on_now_leaves_it_too(env):
    t = make(env, due=LATE)
    by_date(env)
    current.put(env[0], t)
    env[0].commit()
    apply(env, Edit(t, dates={"due": AHEAD}))
    assert t not in current.stored(env[0]) and t not in on_today(env)


def test_a_date_taken_off_by_mistake_and_given_back_today_brings_it_again(env):
    t = make(env, due=LATE)
    by_date(env)
    apply(env, Edit(t, dates={"due": None}))
    edits.change_task(*env, SETTINGS, t, NOW, due="2026-10-08")
    assert by_date(env) == [t]


def test_a_reminder_set_here_holds_a_repeating_task_back(env):
    t = make(env, due="2026-10-08")
    tasks.update_task(env[0], SETTINGS, t, at=NOW, via="Browse tool", reminder="2026-10-12", reminder_repeat="week:mon")
    by_date(env)
    apply(env, Edit(t, dates={"reminder": "2026-10-10"}))
    friday = NOW + timedelta(days=1)
    assert not edits.due_waiting(env[0], friday.date(), SETTINGS) and by_date(env, friday) == []
    assert not lists.due_for_today(Model(env[0]), friday.date(), SETTINGS)


# ---- what can't be ----
def test_tied_repeating_and_routine_dates_cant_be_taken_off(env):
    first, tied, routine = make(env, "First", due=LATE), make(env, "Tied", due=LATE), make(env, "Routine", recurrence="Weekly")
    tasks.put_ties(env[0], tied, {"due": Tie(first, "end", 0)}, NOW, "Browse tool")
    env[0].commit()
    again = make(env, "Again")
    tasks.update_task(env[0], SETTINGS, again, at=NOW, via="Browse tool", reminder="2026-10-12", reminder_repeat="week:mon")
    for t in (first, tied, again, routine):
        add(env, t)
    got = rows(env)
    assert got[tied].held == {"due": today_bulk.TIED} and got[again].held == {"reminder": today_bulk.REPEATS} and got[routine].routine
    before = everything(env)
    for edit, why in ((Edit(tied, dates={"due": None}), "tied to another date"), (Edit(again, dates={"reminder": None}), "repeats"),
                      (Edit(routine, dates={"due": AHEAD}), "from its repeat")):
        with pytest.raises(edits.EditError, match=why):
            apply(env, Edit(first, dates={"due": AHEAD}), edit)
        assert everything(env) == before
    apply(env, Edit(tied, dates={"due": AHEAD}))  # moved, it can be
    assert Model(env[0]).task(tied).due == AHEAD


def test_a_day_before_today_is_refused_whole(env):
    a, b = make(env, "A", due=LATE), make(env, "B", due=LATE)
    kid = key_dates(env, b, (None, LATE, "Vendor test"))[0]
    by_date(env)
    before = everything(env)
    for bad in (Edit(b, dates={"reminder": "2026-10-07"}), Edit(b, keys={kid: "2026-10-07"})):
        with pytest.raises(edits.EditError, match="can't be before today"):
            apply(env, Edit(a, dates={"due": AHEAD}), bad)
        assert everything(env) == before


@pytest.mark.parametrize("since", ["title only", "state", "deadline", "off Today", "discarded"])
def test_a_row_that_changed_while_the_window_was_open_refuses_it_whole(env, since):
    a, b = make(env, "A", due=LATE), make(env, "B", due=LATE)
    by_date(env)
    shown = rows(env)
    if since == "off Today":
        edits.close_today_item(*env, shown[b].item, "Removed", NOW)
    elif since == "discarded":
        edits.discard_task(*env, SETTINGS, b, "Made twice", NOW)
    else:
        edits.change_task(*env, SETTINGS, b, NOW, **{"title only": {"title": "B again"}, "state": {"state": "Parked"}, "deadline": {"deadline": AHEAD}}[since])
    before = everything(env)
    pair = (Edit(a, dates={"due": AHEAD}), Edit(b, dates={"due": AHEAD}))
    if since == "title only":  # nothing the window shows a change of
        apply(env, *pair, shown=shown)
        return
    with pytest.raises(edits.EditError, match="B has changed since Bulk today edit was opened"):
        apply(env, *pair, shown=shown)
    assert everything(env) == before


def test_a_failure_part_way_changes_nothing(env, monkeypatch):
    a, b = make(env, "A", due=LATE), make(env, "B", due=LATE)
    by_date(env)
    before, was = everything(env), tasks.update_task

    def fails(conn, settings, task_id, **k):
        if task_id == b:
            raise tasks.TaskError("No.")
        return was(conn, settings, task_id, **k)

    monkeypatch.setattr(today_bulk.tasks, "update_task", fails)
    with pytest.raises(edits.EditError, match="B: No"):
        apply(env, Edit(a, dates={"due": AHEAD}), Edit(b, dates={"due": AHEAD}))
    assert everything(env) == before


# ---- states and Discard ----
def test_each_state_is_that_tasks_alone(env):
    top = make(env, "Parent")
    kid = make(env, "Subtask", parents=[top])
    for state in ("In progress", "Parked", "Not started", "Closed"):
        if top not in on_today(env):
            add(env, top)
        apply(env, Edit(top, state=state))
        m = Model(env[0])
        assert (m.task(top).state, m.task(kid).state) == (state, "Not started")
    item = next(a for a in Model(env[0]).agenda if a.subject == top and a.target == TODAY and a.closed)
    assert item.how == "Done"  # Closed is under Done today, as anywhere


def test_discard_with_subtasks_and_with_open_agenda_items(env):
    top = make(env, "Parent")
    kid, other = make(env, "Subtask", parents=[top]), make(env, "Agenda")
    subject = make(env, "On its agenda")
    for t in (top, kid, other):
        add(env, t)
    agenda.add_item(env[0], subject=subject, target=other, note="", added="2026-10-08 08:00:00", added_by="Browse tool")
    env[0].commit()
    m = Model(env[0])
    going, why = today_bulk.discardable(m, {top, other})
    assert going == set() and "has subtasks" in why[top] and "agenda has open items" in why[other]
    assert today_bulk.discardable(m, {top, kid}) == ({top, kid}, {})
    with pytest.raises(edits.EditError, match="has subtasks"):
        apply(env, Edit(top, discard=True))
    out = apply(env, Edit(top, discard=True), Edit(kid, discard=True))
    m = Model(env[0])
    assert m.task(top).discarded and m.task(kid).discard_reason == edits.DISCARD_REASON and on_today(env) == {other}
    assert "2 changes. 2 tasks off Today." in out.message
    today_bulk.undo(*env, SETTINGS, out.undo, NOW)
    m = Model(env[0])
    assert not m.task(top).discarded and not m.task(kid).discarded and on_today(env) == {top, kid, other}


def test_a_meeting_is_held_or_to_come_by_the_day_given(env):
    """The day of the change, in the window and at Save, not the computer's (release 5.343)."""
    top = make(env, "Crane survey")
    add(env, top)
    make(env, "Vendor call", parents=[top], meeting=True, start="2026-10-07", due="2026-10-07")
    env[0].commit()
    m = Model(env[0])
    assert today_bulk.discardable(m, {top}, date(2026, 10, 8)) == ({top}, {})
    assert "not held yet" in today_bulk.discardable(m, {top}, date(2026, 10, 7))[1][top]
    apply(env, Edit(top, discard=True))
    assert Model(env[0]).task(top).discarded


def test_a_blocked_parent_blocks_the_one_above_it(env):
    a = make(env, "Top")
    b = make(env, "Middle", parents=[a])
    make(env, "Bottom", parents=[b])
    going, why = today_bulk.discardable(Model(env[0]), {a, b})
    assert going == set() and set(why) == {a, b}


# ---- one save, one Undo ----
def full(env) -> tuple[dict, list[Edit]]:
    """Every kind of change at once, with ties, a removed key date that something's tied to, Now, and another agenda."""
    x = {n: make(env, n, **f) for n, f in {
        "moved": {"start": "2026-09-28", "due": LATE, "duration": 4, "lead_hours": 8}, "closed": {"due": LATE, "state": "In progress"}, "parked": {"due": LATE},
        "later": {"due": LATE}, "keyed": {"deadline": LATE}, "parent": {"due": LATE}, "quiet": {"due": LATE}, "follower": {"due": "2026-10-20"},
        "off_key": {"due": "2026-11-20"}, "agenda": {}}.items()}
    x["kid"] = make(env, "kid", parents=[x["parent"]], due=LATE)
    x["go"], x["stay"] = key_dates(env, x["keyed"], (None, "2026-10-07", "Vendor test"), ("2026-11-01", "2026-11-03", "Shutdown"))
    tasks.put_ties(env[0], x["follower"], {"due": Tie(x["moved"], "end", 2)}, NOW, "Browse tool")
    tasks.put_ties(env[0], x["off_key"], {"due": Tie(x["keyed"], "end", 3, key_date=x["go"])}, NOW, "Browse tool")
    agenda.add_item(env[0], subject=x["kid"], target=x["agenda"], note="", added="2026-10-08 08:00:00", added_by="Browse tool")
    env[0].commit()
    by_date(env)
    for t in (x["closed"], x["moved"]):
        current.put(env[0], t)
    env[0].commit()
    return x, [Edit(x["moved"], dates={"due": AHEAD, "deadline": "2026-10-30"}), Edit(x["closed"], state="Closed"), Edit(x["parked"], state="Parked"),
               Edit(x["later"], dates={"reminder": "2026-10-15"}, state="In progress"), Edit(x["keyed"], dates={"deadline": None}, keys={x["go"]: None, x["stay"]: "2026-11-10"}),
               Edit(x["parent"], discard=True), Edit(x["kid"], discard=True)]


def test_everything_at_once_in_one_commit_and_undo_puts_it_all_back(env):
    x, changes = full(env)
    before = everything(env)
    commits: list[int] = []
    env[0].set_trace_callback(lambda s: commits.append(1) if s.strip().upper().startswith("COMMIT") else None)
    out = apply(env, *changes)
    env[0].set_trace_callback(None)
    assert len(commits) == 1 and not out.problems and out.message.startswith("11 changes. 7 tasks off Today.")
    m = Model(env[0])
    assert on_today(env) == {x["quiet"]} and current.stored(env[0]) == []
    assert (m.task(x["closed"]).state, m.task(x["parked"]).state, m.task(x["later"]).state) == ("Closed", "Parked", "In progress")
    assert m.task(x["follower"]).due != "2026-10-20" and [(k.id, k.start, k.end) for k in m.key_dates_of(x["keyed"])] == [(x["stay"], "2026-11-08", "2026-11-10")]
    back = today_bulk.undo(*env, SETTINGS, out.undo, NOW + timedelta(minutes=2))
    assert back.message == "Everything is as it was." and everything(env) == before
    with pytest.raises(edits.EditError):  # and once
        today_bulk.undo(*env, SETTINGS, out.undo, NOW + timedelta(minutes=3))


def test_undo_is_refused_once_one_of_them_has_changed_and_changes_nothing(env):
    x, changes = full(env)
    out = apply(env, *changes)
    edits.change_task(*env, SETTINGS, x["quiet"], NOW, due=AHEAD)  # not one of its own
    assert not today_bulk.changed_since(env[0], out.undo)
    edits.change_task(*env, SETTINGS, x["later"], NOW, deadline=AHEAD)
    before = everything(env)
    with pytest.raises(edits.EditError, match="later has changed since the bulk edit"):
        today_bulk.undo(*env, SETTINGS, out.undo, NOW)
    assert everything(env) == before


def test_a_removed_key_dates_id_taken_since_gets_a_new_one_and_its_tie_with_it(env):
    x, _changes = full(env)
    out = apply(env, Edit(x["keyed"], keys={x["stay"]: None, x["go"]: None}))
    taken = key_dates(env, x["agenda"], (None, "2026-12-01", "Another"), (None, "2026-12-02", "One more"))
    today_bulk.undo(*env, SETTINGS, out.undo, NOW)
    m = Model(env[0])
    mine = {k.description: k.id for k in m.key_dates_of(x["keyed"])}
    assert set(mine) == {"Vendor test", "Shutdown"} and not set(mine.values()) & set(taken)
    assert m.task(x["off_key"]).ties["due"].key_date == mine["Vendor test"] and [k.id for k in m.key_dates_of(x["agenda"])] == taken


def test_the_history_and_the_page_say_it(env):
    t = make(env, due=LATE)
    by_date(env)
    out = apply(env, Edit(t, state="In progress", dates={"deadline": "2026-10-30"}))
    assert out.message == "2 changes." and {e.via for e in Model(env[0]).status_log_of(t) if e.field in ("State", "Deadline")} == {"Bulk today edit"}
    assert "2026-10-30 · Bulk today edit" in (env[1] / "Tasks" / t / "Task.md").read_text(encoding="utf-8")


def test_nothing_changed_writes_nothing(env):
    t = make(env, due=LATE)
    by_date(env)
    before = tasks.last_log(env[0])
    assert apply(env, Edit(t)).message == "Nothing changed." and tasks.last_log(env[0]) == before


def test_the_choices_are_workdays():
    assert today_bulk.choices(date(2026, 10, 9), WEEK)[0] == ("Tomorrow", date(2026, 10, 12))  # Friday's tomorrow is Monday, as Later has it


# ---- faults a review of the build found (2026-12-30) ----
def test_a_due_worked_out_from_a_tied_start_and_a_duration_cant_be_taken_off(env):
    first = make(env, "First", start="2026-09-25", due="2026-09-28")
    held, plain = (make(env, x, start="2026-09-29", due=LATE, **d) for x, d in (("Held", {"duration": 3}), ("Plain", {})))
    for t in (held, plain):
        tasks.put_ties(env[0], t, {"start": Tie(first, "end", 1)}, NOW, "Browse tool")
    env[0].commit()
    by_date(env)
    got, before = rows(env), everything(env)
    assert got[held].held == {"due": today_bulk.FOLLOWS} and got[plain].held == {}  # with no Duration it can go
    with pytest.raises(edits.EditError, match="Held: .*its Start is tied"):
        apply(env, Edit(held, dates={"due": None}))
    assert everything(env) == before
    apply(env, Edit(plain, dates={"due": None}))
    assert Model(env[0]).task(plain).due is None


@pytest.mark.parametrize("change", [{"dates": {"due": AHEAD}}, {"state": "Parked"}, {"keys": "2026-11-02"}])
def test_a_change_that_didnt_take_refuses_it_whole(env, monkeypatch, change):
    t, other = make(env, "Stuck", due=LATE), make(env, "Other", due=LATE)
    (key,) = key_dates(env, t, (None, "2026-10-08", "Vendor test"))
    by_date(env)
    before = everything(env)
    name = "set_key_dates" if "keys" in change else "update_task"
    was = getattr(tasks, name)
    monkeypatch.setattr(today_bulk.tasks, name, lambda conn, *a, **k: tasks.Logged() if t in a else was(conn, *a, **k))
    edit = Edit(t, keys={key: change["keys"]}) if "keys" in change else Edit(t, **change)
    with pytest.raises(edits.EditError, match="Stuck: .* couldn't be changed"):
        apply(env, Edit(other, dates={"due": AHEAD}), edit)
    assert everything(env) == before


@pytest.mark.parametrize("due", [None, AHEAD])  # AHEAD: it left Today, so the minute puts it there again
def test_undo_after_the_minute_used_a_reminder_set_to_today(env, due):
    t = make(env, due=LATE)
    by_date(env)
    before = everything(env)
    out = apply(env, Edit(t, dates={"reminder": "2026-10-08", **({"due": due} if due else {})}))
    minute = NOW + timedelta(seconds=5)
    assert edits.reminders_to_today(*env, SETTINGS, minute) == [t] and rows(env)[t].why[0] == "Reminder"
    today_bulk.undo(*env, SETTINGS, out.undo, NOW + timedelta(seconds=8))
    after = everything(env)
    items = next(k for k in before if "agenda_items" in k)
    assert after[items][:len(before[items])] == before[items] and rows(env)[t].why == ("Due",)
    assert all(r[-3] or r[-2] for r in after[items][len(before[items]):]) or len(after[items]) == len(before[items])
    assert {k: v for k, v in after.items() if k != items} == {k: v for k, v in before.items() if k != items}
    assert len([a for a in Model(env[0]).today_items() if a.subject == t]) == 1


def test_undo_is_still_refused_when_the_reminder_was_changed_by_hand(env):
    t = make(env, due=LATE)
    by_date(env)
    out = apply(env, Edit(t, dates={"reminder": "2026-10-08"}))
    edits.reminders_to_today(*env, SETTINGS, NOW + timedelta(seconds=5))
    edits.change_task(*env, SETTINGS, t, NOW + timedelta(seconds=6), reminder="2026-11-02")
    with pytest.raises(edits.EditError, match="has changed since"):
        today_bulk.undo(*env, SETTINGS, out.undo, NOW + timedelta(seconds=8))


@pytest.mark.parametrize("picked", [True, False])
def test_undo_keeps_a_repeating_reminder_a_day_the_owner_picked(env, picked):
    t = make(env, due=LATE)
    tasks.update_task(env[0], SETTINGS, t, at=NOW, via="Browse tool", reminder="2026-10-12", reminder_repeat="week:mon")
    if picked:
        tasks.update_task(env[0], SETTINGS, t, at=NOW, via="Later", reminder="2026-10-14")
    add(env, t)

    def held() -> tuple[bool, bool]:
        m, day = Model(env[0]), NOW + timedelta(days=1)
        for a in m.today_items():
            env[0].execute("UPDATE agenda_items SET closed = '2026-10-08 10:00:00', how = 'Removed', closed_by = 'Panel' WHERE id = ?", (a.id,))
        out = lists.day_picked(m, m.task(t)), not edits.due_waiting(env[0], day.date(), SETTINGS)  # docs.db asked the same
        env[0].execute("UPDATE agenda_items SET closed = NULL, how = NULL, closed_by = NULL")
        env[0].commit()
        return out

    by_date(env)
    assert held() == (picked, picked)
    out = apply(env, Edit(t, dates={"reminder": "2026-10-20"}))
    today_bulk.undo(*env, SETTINGS, out.undo, NOW)
    assert held() == (picked, picked) and Model(env[0]).task(t).reminder == ("2026-10-14" if picked else "2026-10-12")
