"""Now holding several, in the owner's order (release 5.219, the design workspace's docs/mods/card-and-now-plan.md, decisions
948 to 954), without Qt: put first and at the bottom, take, place and a move worked out; the first is the current task; a
closed or discarded task leaves the list and the next is first; 5.177's one current task read as a one-item list; Log
progress on the second ends only it; Today's order leaving every task on Now out; and a Today move while two tasks are on
Now and on Today, the places set from the whole of Today (decision 940). Every name here is made up."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import agenda, capacity, current, db, edits, progress, tasks, views
from docrepo.config import Settings
from docrepo.model import TODAY, Model
from docrepo.sample import load_sample

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)
RIGGING, HOLIDAY, INSTALL, MONITORING, OVERTIME, RAILS = "T000012", "T000016", "T000008", "T000011", "T000015", "T000017"


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, AT.date(), SETTINGS)
    yield c, data_root, fs
    c.close()


def listed(conn) -> list[str]:
    return current.listed(conn, Model(conn))


def test_work_on_it_puts_a_task_first_and_add_to_now_at_the_bottom(env):
    conn, _, _ = env
    assert listed(conn) == [] and current.get(conn, Model(conn)) is None
    current.start(conn, RIGGING)
    current.start(conn, HOLIDAY)  # Work on it: first, the one before second (decision 949)
    assert listed(conn) == [HOLIDAY, RIGGING] and current.get(conn, Model(conn)) == HOLIDAY
    current.put(conn, INSTALL, None)  # Add to Now: at the bottom
    assert listed(conn) == [HOLIDAY, RIGGING, INSTALL]
    current.start(conn, INSTALL)  # a task on Now already moves to the top
    assert listed(conn) == [INSTALL, HOLIDAY, RIGGING] and current.is_current(conn, Model(conn), INSTALL)
    assert current.is_on_now(conn, RIGGING) and not current.is_on_now(conn, MONITORING)


def test_take_place_and_the_next_becomes_first(env):
    conn, _, _ = env
    for task in (RIGGING, HOLIDAY, INSTALL):
        current.put(conn, task, None)
    current.place(conn, [INSTALL, RIGGING, HOLIDAY])
    assert listed(conn) == [INSTALL, RIGGING, HOLIDAY]
    current.place(conn, [HOLIDAY])  # a task left out keeps its place after those given
    assert listed(conn) == [HOLIDAY, INSTALL, RIGGING]
    current.take(conn, HOLIDAY)  # the first leaves: the next is the current task (decision 950)
    assert current.get(conn, Model(conn)) == INSTALL
    current.stop(conn, RIGGING)
    assert listed(conn) == [INSTALL]
    current.stop(conn)
    assert listed(conn) == [] and current.stored(conn) == []


def test_a_move_worked_out_on_nows_order():
    ids = ["A", "B", "C"]
    assert current.moved(ids, "C", to="top") == ["C", "A", "B"]
    assert current.moved(ids, "A", to="bottom") == ["B", "C", "A"]
    assert current.moved(ids, "B", to="up") == ["B", "A", "C"] and current.moved(ids, "A", to="up") == ids
    assert current.moved(ids, "B", to="down") == ["A", "C", "B"] and current.moved(ids, "C", to="down") == ids
    assert current.moved(ids, "A", beside=("C", "after")) == ["B", "C", "A"]
    assert current.moved(ids, "C", beside=("A", "before")) == ["C", "A", "B"]
    assert current.moved(ids, "A", beside=("A", "before")) == ids and current.moved(ids, "Z", to="top") == ids


def test_a_closed_or_discarded_task_leaves_now_and_the_next_is_first(env):
    conn, root, fs = env
    for task in (RIGGING, HOLIDAY, INSTALL, OVERTIME):
        current.put(conn, task, None)
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT, via="test", state="Closed")
    assert current.get(conn, Model(conn)) == HOLIDAY and RIGGING not in current.stored(conn)  # cleared, not only hidden
    edits.discard_task(conn, root, fs, SETTINGS, HOLIDAY, "Made by mistake", AT)
    assert listed(conn) == [INSTALL, OVERTIME]
    current.put(conn, "T999999", 1)  # gone
    assert listed(conn) == [INSTALL, OVERTIME] and current.stored(conn) == [INSTALL, OVERTIME]


def test_the_old_current_task_is_read_as_a_one_item_list(env):
    conn, _, _ = env
    db.set_state(conn, current.OLD_KEY, RIGGING)  # as release 5.177 kept it
    assert db.get_state(conn, current.KEY) is None
    assert listed(conn) == [RIGGING] and current.get(conn, Model(conn)) == RIGGING
    assert db.get_state(conn, current.OLD_KEY) == "" and db.get_state(conn, current.KEY) == f'["{RIGGING}"]'  # cleared, moved
    current.start(conn, HOLIDAY)
    assert listed(conn) == [HOLIDAY, RIGGING]


def test_the_old_key_read_inside_a_transaction_isnt_written(env):
    conn, _, _ = env
    db.set_state(conn, current.OLD_KEY, RIGGING)
    with db.transaction(conn):
        assert current.stored(conn) == [RIGGING]
    assert db.get_state(conn, current.KEY) is None and db.get_state(conn, current.OLD_KEY) == RIGGING


def test_log_progress_on_the_second_ends_only_it(env):
    conn, root, fs = env
    current.start(conn, HOLIDAY)
    current.start(conn, RIGGING)
    assert listed(conn) == [RIGGING, HOLIDAY]
    progress.log_progress(conn, root, fs, SETTINGS, task_id=HOLIDAY, line="Rota sent round", on=[], follow_up=None, at=AT,
                          state=progress.IN_PROGRESS, done_today=True)
    assert listed(conn) == [RIGGING]  # that task alone (decision 950)
    current.put(conn, HOLIDAY, None)
    progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="Crane booked for Tuesday", on=[], follow_up=None, at=AT,
                          state=progress.CLOSED)
    assert listed(conn) == [HOLIDAY] and current.get(conn, Model(conn)) == HOLIDAY  # the next is first


def put_on_today(env, *subjects: str) -> list[int]:
    conn, root, fs = env
    for s in subjects:
        edits.add_to_today(conn, root, fs, s, "", AT)
    m = Model(conn)
    return [next(a.id for a in m.today_items() if a.subject == s) for s in subjects]


def test_todays_order_leaves_every_task_on_now_out(env):
    conn, _, _ = env
    a, n1, b, n2 = put_on_today(env, HOLIDAY, INSTALL, MONITORING, OVERTIME)
    m = Model(conn)
    assert [x.id for x in views.today_order(m, AT.date(), None, [INSTALL, OVERTIME])] == [a, b]
    assert [x.id for x in views.today_order(m, AT.date())] == [a, n1, b, n2]  # without it, the whole of Today
    assert [x.id for x in views.today_order(m, AT.date(), None, INSTALL)] == [a, b, n2]  # one task, as 5.177 gave it
    bands = views.today_bands(m, AT.date(), None, [INSTALL, OVERTIME])
    assert [x.id for _, _, items in bands for x in items] == [a, b]


def whole(conn) -> list[int]:
    return agenda.order_of(conn, TODAY)


def test_a_today_move_with_two_tasks_on_now_and_on_today(env):
    """Decision 940, with 951's list: the move is worked out on the list as shown, and every open item gets its place, the
    items of the tasks on Now included, so ``place_items`` doesn't refuse it and they keep their places among the rest."""
    conn, root, fs = env
    a, n1, b, n2, c = put_on_today(env, HOLIDAY, INSTALL, MONITORING, OVERTIME, RAILS)
    current.start(conn, OVERTIME)
    current.start(conn, INSTALL)
    assert listed(conn) == [INSTALL, OVERTIME]
    out = edits.move_today_item(conn, root, fs, c, AT, to="top")  # failed before: "The list has changed since it was shown"
    assert out.message == "Rails need to be painted red: moved to the top."
    assert whole(conn) == [c, a, n1, b, n2]  # every open item placed; Now's kept where they were among the rest
    edits.move_today_item(conn, root, fs, a, AT, to="down")  # Alt+Down: past b, the next row shown, Now's item passed over
    assert [x for x in whole(conn) if x not in (n1, n2)] == [c, b, a]
    edits.move_today_item(conn, root, fs, b, AT, beside=(c, "before"))  # a drag's drop beside a row shown
    edits.move_today_item(conn, root, fs, a, AT, to="bottom")
    assert [x for x in whole(conn) if x not in (n1, n2)] == [b, c, a] and set(whole(conn)) == {a, b, c, n1, n2}
    assert edits.move_today_item(conn, root, fs, b, AT, to="up").message == ""  # at the top already: nothing to say
    with pytest.raises(edits.EditError, match="under Now"):  # a task on Now moves among Now's
        edits.move_today_item(conn, root, fs, n1, AT, to="top")
    with pytest.raises(edits.EditError):  # nor does a row land beside it
        edits.move_today_item(conn, root, fs, a, AT, beside=(n1, "before"))
    current.take(conn, INSTALL)  # off Now: back in its band, at the place it kept
    m = Model(conn)
    shown = [x.id for x in views.today_order(m, AT.date(), None, current.listed(conn, m))]
    assert shown == [x for x in whole(conn) if x != n2] and n1 in shown


def test_a_today_move_with_nothing_on_now_is_as_it_was(env):
    conn, root, fs = env
    a, b, c = put_on_today(env, HOLIDAY, MONITORING, RAILS)
    edits.move_today_item(conn, root, fs, c, AT, to="top")
    assert whole(conn) == [c, a, b]


def test_a_bin_drop_of_a_task_on_now(env):
    """A row under Now dropped on a bin (decision 952): off Now, then the bin sets its priority, as any row's drop."""
    conn, root, fs = env
    a, n = put_on_today(env, HOLIDAY, INSTALL)
    current.start(conn, INSTALL)
    current.take(conn, INSTALL)
    out = edits.today_bin(conn, root, fs, n, "high", AT)
    assert out.message and Model(conn).task(INSTALL).priority == "high" and listed(conn) == []
