"""Release 5.235 (the design workspace's docs/mods/fixes-2026-12-03-plan.md), without Qt: a closed task leaves Today
(decision 1038), wherever it's closed, and comes back in its place when the close is taken back the same day; the tidy that
takes off what was left before; and Clear finished (decision 1039), with ``Model.done_on``'s ``after``. Every name here is
made up."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from docrepo import agenda, capacity, db, edits, progress, tasks
from docrepo.config import Settings
from docrepo.dates import stamp
from docrepo.model import TODAY as TODAY_TARGET
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, save_capture

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)  # a Thursday
TODAY = AT.date()
INSTALLATION, RIGGING, Q4_COST, WALKTHROUGH = "T000008", "T000012", "T000003", "T000002"
BRANCH = (INSTALLATION, "T000012", "T000015", "T000019")  # Installation and its three subtasks


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, TODAY, SETTINGS)
    yield c, data_root, fs
    c.close()


def on_today(env, task: str, at: datetime = AT - timedelta(hours=1)) -> int:
    conn, root, fs = env
    edits.add_to_today(conn, root, fs, task, "", at)
    return next(a.id for a in Model(conn).today_items() if a.subject == task)


def item(conn, item_id: int):
    return next(a for a in Model(conn).agenda if a.id == item_id)


def states(env, changes: dict[str, str], at: datetime = AT) -> edits.Outcome:
    conn, root, fs = env
    return edits.set_states(conn, root, fs, SETTINGS, changes, at)


def today_ids(conn) -> list[int]:
    return [a.id for a in Model(conn).today_items()]


def closed_by_hand(conn, task: str, day: str = "2026-10-07") -> None:
    """A task closed with its Today item left open, as every close left it before this release."""
    conn.execute("UPDATE tasks SET state = 'Closed', closed = ? WHERE id = ?", (day, task))
    conn.commit()


# ================= a closed task leaves Today (decision 1038) =================
def test_a_task_closed_from_its_state_menu_leaves_today_as_done(env):
    conn = env[0]
    item_id = on_today(env, RIGGING)
    states(env, {RIGGING: "Closed"})
    a = item(conn, item_id)
    assert a.how == "Done" and a.closed == stamp(AT) and a.closed_by == tasks.TODAY_BY == "Today"
    m = Model(conn)
    assert item_id not in today_ids(conn) and item_id in [x.id for x in m.done_on(TODAY)]


def test_a_whole_branch_closed_at_once_takes_each_item_off(env):
    conn = env[0]
    ids = [on_today(env, t) for t in BRANCH]
    other = on_today(env, Q4_COST)
    states(env, dict.fromkeys(BRANCH, "Closed"))
    assert all(item(conn, i).how == "Done" for i in ids) and today_ids(conn) == [other]


def test_taking_the_close_back_the_same_day_puts_it_back_in_its_place(env):
    conn = env[0]
    for t in (Q4_COST, RIGGING, WALKTHROUGH):
        on_today(env, t)
    order = today_ids(conn)
    rigging = next(a.id for a in Model(conn).today_items() if a.subject == RIGGING)
    states(env, {RIGGING: "Closed"})
    assert rigging not in today_ids(conn)
    states(env, {RIGGING: "In progress"}, AT + timedelta(minutes=1))  # the Undo
    a = item(conn, rigging)
    assert not a.closed and not a.how and today_ids(conn) == order
    assert rigging not in [x.id for x in Model(conn).done_on(TODAY)]


def test_edit_task_and_an_update_capture_close_it_too(env):
    conn, root, fs = env
    rigging, installation = on_today(env, RIGGING), on_today(env, INSTALLATION)
    edits.edit_task(conn, root, fs, SETTINGS, RIGGING, AT, state="Closed")
    assert item(conn, rigging).how == "Done"
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Installation signed off.", task=INSTALLATION, types={"update"},
                                                        update={"state": "Closed"}), AT + timedelta(minutes=5))
    a = item(conn, installation)
    assert a.how == "Done" and a.closed_by == "Today" and today_ids(conn) == []


def test_reopening_it_on_a_later_day_leaves_it_off(env):
    conn = env[0]
    item_id = on_today(env, RIGGING)
    states(env, {RIGGING: "Closed"})
    states(env, {RIGGING: "In progress"}, AT + timedelta(days=1))
    assert item(conn, item_id).how == "Done" and today_ids(conn) == []


def test_a_done_today_from_before_the_close_isnt_brought_back(env):
    conn, root, fs = env
    item_id = on_today(env, RIGGING)
    edits.close_today_item(conn, root, fs, item_id, "Done", AT)  # done for today
    states(env, {RIGGING: "Closed"}, AT + timedelta(hours=1))
    states(env, {RIGGING: "In progress"}, AT + timedelta(hours=2))
    a = item(conn, item_id)
    assert a.how == "Done" and a.closed == stamp(AT) and today_ids(conn) == []


def test_another_state_leaves_it_on(env):
    conn = env[0]
    item_id = on_today(env, RIGGING)
    states(env, {RIGGING: "Parked"})
    assert today_ids(conn) == [item_id]


def test_a_collections_item_is_left_alone(env):
    conn = env[0]
    item_id = on_today(env, Q4_COST)
    conn.execute("UPDATE tasks SET collection = 1 WHERE id = ?", (Q4_COST,))  # an item made before it was a collection
    conn.commit()
    states(env, {Q4_COST: "Closed"})
    assert item(conn, item_id).closed is None
    edits.tidy_today(*env, AT)
    assert item(conn, item_id).closed is None


def test_log_progress_closed_still_says_done_for_today(env):
    conn, root, fs = env
    item_id = on_today(env, INSTALLATION)
    done = progress.log_progress(conn, root, fs, SETTINGS, task_id=INSTALLATION, line="Installation signed off", on=[], follow_up=None,
                                 at=AT, choice="", state=progress.CLOSED, done_today=False)
    m = Model(conn)
    assert done.done_today and item(conn, item_id).how == "Done"
    assert [a.id for a in m.agenda if a.target == TODAY_TARGET and a.subject == INSTALLATION] == [item_id]


# ================= the tidy (decision 1038) =================
def test_the_tidy_takes_off_what_was_left_before(env):
    conn = env[0]
    rigging, q4, installation = on_today(env, RIGGING), on_today(env, Q4_COST), on_today(env, INSTALLATION)
    edits.add_to_today(conn, env[1], env[2], None, "Call the crane company", AT - timedelta(hours=1))
    closed_by_hand(conn, RIGGING)
    conn.execute("UPDATE tasks SET discarded = ? WHERE id = ?", ("2026-10-07 16:00:00", Q4_COST))
    conn.commit()
    out = edits.tidy_today(*env, AT)
    assert out.message == "Off Today: 1 closed task, 1 discarded."
    a, b = item(conn, rigging), item(conn, q4)
    assert (a.how, a.closed_by) == ("Done", "Today") and (b.how, b.closed_by) == ("Removed", "Today")
    left = Model(conn).today_items()
    assert installation in [x.id for x in left] and any(x.subject is None for x in left)
    assert edits.tidy_today(*env, AT + timedelta(minutes=1)).message == "Nothing to tidy on Today."


def test_tidy_words():
    assert edits.tidy_words(2, 0) == "Off Today: 2 closed tasks."
    assert edits.tidy_words(1, 3) == "Off Today: 1 closed task, 3 discarded."
    assert edits.tidy_words(0, 0) == "Nothing to tidy on Today."


# ================= Clear finished (decision 1039) =================
def test_done_on_leaves_out_what_was_closed_by_its_moment(env):
    conn, root, fs = env
    first, second = on_today(env, RIGGING), on_today(env, INSTALLATION)
    edits.close_today_item(conn, root, fs, first, "Done", AT)
    edits.close_today_item(conn, root, fs, second, "Done", AT + timedelta(hours=2))
    m = Model(conn)
    assert [a.id for a in m.done_on(TODAY)] == [second, first]
    assert [a.id for a in m.done_on(TODAY, stamp(AT + timedelta(hours=1)))] == [second]
    assert m.done_on(TODAY, stamp(AT + timedelta(hours=2))) == []


def test_clear_finished_takes_off_the_closed_and_hides_what_was_done(env):
    conn, root, fs = env
    done, q4, installation = on_today(env, RIGGING), on_today(env, Q4_COST), on_today(env, INSTALLATION)
    edits.close_today_item(conn, root, fs, done, "Done", AT)
    closed_by_hand(conn, Q4_COST)
    at = AT + timedelta(hours=1)
    out = edits.clear_finished(conn, root, fs, at)
    assert out.message == "Cleared: 1 done, 1 closed."
    assert edits.cleared_at(conn, TODAY) == stamp(at)
    m = Model(conn)
    assert m.done_on(TODAY, edits.cleared_at(conn, TODAY)) == [] and [a.id for a in m.today_items()] == [installation]
    assert item(conn, q4).how == "Done"
    edits.close_today_item(conn, root, fs, installation, "Done", at + timedelta(minutes=30))  # a Done after the clear shows
    assert [a.id for a in Model(conn).done_on(TODAY, edits.cleared_at(conn, TODAY))] == [installation]
    assert edits.cleared_at(conn, TODAY + timedelta(days=1)) is None  # the next day starts whole
    assert edits.clear_finished(conn, root, fs, at + timedelta(hours=1)).message == "Cleared: 1 done."


def test_clear_finished_with_nothing_to_clear(env):
    conn, root, fs = env
    on_today(env, RIGGING)
    kept: dict[str, str] = {}
    out = edits.clear_finished(conn, root, fs, AT, keep_state=kept.__setitem__)
    assert out.message == "Nothing to clear." and kept == {edits.TODAY_CLEARED: stamp(AT)}
    assert len(Model(conn).today_items()) == 1


def test_cleared_words():
    assert edits.cleared_words(2, 1) == "Cleared: 2 done, 1 closed."
    assert edits.cleared_words(0, 0, 1) == "Cleared: 1 discarded."
    assert edits.cleared_words(0, 0) == "Nothing to clear."


def test_the_reopen_finds_its_item_by_the_close_s_own_moment(env):
    """The Undo brings back only the item the close itself took off: the one closed as Done at the moment of the task's last
    close, on the day it closed."""
    conn = env[0]
    item_id = on_today(env, RIGGING)
    states(env, {RIGGING: "Closed"})
    conn.execute("UPDATE agenda_items SET closed = ? WHERE id = ?", (stamp(AT - timedelta(minutes=5)), item_id))
    conn.commit()
    states(env, {RIGGING: "In progress"}, AT + timedelta(minutes=1))
    assert item(conn, item_id).closed and today_ids(conn) == []
    assert agenda.order_of(conn) == []
