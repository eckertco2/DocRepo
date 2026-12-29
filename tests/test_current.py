"""The current task (release 5.177, the design workspace's docs/mods/current-task-plan.md, decisions 825 and 827), without Qt:
kept in ``app_state``, cleared by ``get`` when it's closed, discarded or made a collection; since release 5.219 the first on
Now, Work on it putting another first and keeping the one before second (its docs/mods/card-and-now-plan.md, decision 954);
Log progress with Done for today or Closed ending it in its own transaction, and a failed one leaving it as it was. Now's
list itself is ``test_now_list.py``'s. Every name here is made up."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest

from docrepo import capacity, collection_edits, current, db, edits, progress, tasks, waits
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)
RIGGING, HOLIDAY, INSTALL = "T000012", "T000016", "T000008"


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, AT.date(), SETTINGS)
    yield c, data_root, fs
    c.close()


def now(conn) -> str | None:
    return current.get(conn, Model(conn))


def test_work_on_it_puts_it_first_and_keeps_the_one_before_second(env):
    conn, _, _ = env
    assert now(conn) is None
    current.start(conn, RIGGING)
    assert now(conn) == RIGGING and current.is_current(conn, Model(conn), RIGGING)
    current.start(conn, HOLIDAY)  # first, without asking; since release 5.219 the one before stays, second (decision 954)
    assert now(conn) == HOLIDAY and current.listed(conn, Model(conn)) == [HOLIDAY, RIGGING]
    current.stop(conn)
    assert now(conn) is None and current.stored(conn) == []


def test_it_clears_itself_for_a_closed_task_a_discarded_one_and_a_collection(env):
    conn, root, fs = env
    current.start(conn, RIGGING)
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT, via="test", state="Closed")
    assert now(conn) is None and current.stored(conn) == []  # cleared, not only hidden
    current.start(conn, HOLIDAY)
    edits.discard_task(conn, root, fs, SETTINGS, HOLIDAY, "Made by mistake", AT)
    assert now(conn) is None
    current.start(conn, INSTALL)
    collection_edits.make_collection(conn, root, fs, SETTINGS, INSTALL, AT)
    assert now(conn) is None
    current.start(conn, "T999999")  # gone
    assert now(conn) is None


def test_taking_it_off_today_doesnt_end_it(env):
    conn, root, fs = env
    edits.add_to_today(conn, root, fs, RIGGING, "", AT)
    current.start(conn, RIGGING)
    item = next(a for a in Model(conn).today_items() if a.subject == RIGGING)
    edits.close_today_item(conn, root, fs, item.id, "Removed", AT)
    assert now(conn) == RIGGING


def log(env, state: str, done_today: bool = False, back: date | None = None) -> progress.Logged:
    conn, root, fs = env
    return progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="Crane booked for Tuesday",
                                 on=["P004"] if state == progress.WAITING else [], follow_up=None, at=AT, state=state, done_today=done_today, back=back)


@pytest.mark.parametrize(("state", "done_today", "later", "ends"), [
    (progress.IN_PROGRESS, False, False, False), (progress.IN_PROGRESS, True, False, True), (progress.IN_PROGRESS, False, True, True),
    (progress.WAITING, False, False, True), (progress.PARKED, False, False, True), (progress.CLOSED, False, False, True)])
def test_log_progress_ends_it_once_its_put_down(env, state, done_today, later, ends):
    """Release 5.327, decision 1610: a wait, Parked and Back on a later day too, beside Done for today and Closed (950)."""
    conn, _, _ = env
    current.start(conn, HOLIDAY)
    current.start(conn, RIGGING)
    log(env, state, done_today, date(2027, 1, 4) if later else None)
    assert current.stored(conn) == ([HOLIDAY] if ends else [RIGGING, HOLIDAY])


def test_a_wait_leaves_now_only_not_today(env):
    conn, root, fs = env
    edits.add_to_today(conn, root, fs, RIGGING, "", AT)
    current.start(conn, RIGGING)
    log(env, progress.WAITING)
    assert current.stored(conn) == [] and any(a.subject == RIGGING for a in Model(conn).today_items())


def test_log_progress_on_another_task_leaves_it(env):
    conn, _, _ = env
    current.start(conn, HOLIDAY)
    log(env, progress.CLOSED)
    assert now(conn) == HOLIDAY


def test_a_failed_log_progress_leaves_it_as_it_was(env, monkeypatch):
    conn, root, fs = env
    current.start(conn, RIGGING)

    def busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(waits, "start", busy)
    with pytest.raises(progress.NotAllKept):
        progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="Asked Mike for the quote", on=["P004"],
                              follow_up=progress.follow_up_day("3d", AT.date(), range(5)), at=AT, state=progress.WAITING, done_today=True)
    assert current.stored(conn) == [RIGGING]


# ---- put down, whichever way (release 5.327, decision 1610) ----
def _on_today(env, task: str) -> int:
    conn, root, fs = env
    edits.add_to_today(conn, root, fs, task, "", AT)
    return next(a.id for a in Model(conn).today_items() if a.subject == task)


def _three(conn: sqlite3.Connection) -> list[str]:
    """Rigging in the middle of Now, between two others."""
    for task in (HOLIDAY, RIGGING, INSTALL):
        current.put(conn, task, None)
    return current.stored(conn)


def test_done_for_today_and_its_undo(env):
    conn, root, fs = env
    was, item = _three(conn), _on_today(env, RIGGING)
    edits.close_today_item(conn, root, fs, item, "Done", AT)
    assert current.stored(conn) == [HOLIDAY, INSTALL]
    edits.reopen_agenda_item(conn, root, fs, item, AT, now=was)
    assert current.stored(conn) == was


def test_removed_from_today_stays_on_now(env):
    conn, root, fs = env
    was, item = _three(conn), _on_today(env, RIGGING)
    edits.close_today_item(conn, root, fs, item, "Removed", AT)
    assert current.stored(conn) == was


@pytest.mark.parametrize("on_today", [True, False])
def test_later_and_its_undo(env, on_today):
    conn, root, fs = env
    was, item = _three(conn), _on_today(env, RIGGING) if on_today else None
    edits.later(conn, root, fs, SETTINGS, RIGGING, date(2027, 1, 4), AT, item)
    assert current.stored(conn) == [HOLIDAY, INSTALL]
    edits.undo_later(conn, root, fs, SETTINGS, RIGGING, None, AT, item, now=was)
    assert current.stored(conn) == was


def test_parked_and_its_undo_and_a_parked_task_put_on_now_stays(env):
    conn, root, fs = env
    was, state = _three(conn), Model(conn).task(RIGGING).state
    edits.set_states(conn, root, fs, SETTINGS, {RIGGING: "Parked"}, AT)
    assert current.stored(conn) == [HOLIDAY, INSTALL]
    edits.set_states(conn, root, fs, SETTINGS, {RIGGING: state}, AT, now=was)
    assert current.stored(conn) == was
    edits.set_states(conn, root, fs, SETTINGS, {RIGGING: "Parked"}, AT)
    current.start(conn, RIGGING)
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT, via="test", state="Parked", due="2026-10-19")  # it was Parked already
    assert RIGGING in current.stored(conn)


def test_a_wait_takes_it_off_and_one_from_before_doesnt(env):
    conn, _, _ = env
    _three(conn)
    waits.start(conn, Model(conn), RIGGING, at=waits.stamp_of(AT), line="Asked", on=["P004"], follow_up=None, via="Capture window")
    assert current.stored(conn) == [HOLIDAY, INSTALL]
    current.start(conn, RIGGING)  # taken up again while the wait goes on
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT, via="test", due="2026-10-19")
    assert current.listed(conn, Model(conn))[0] == RIGGING


def test_restore_puts_back_only_what_was_there(env):
    conn, _, _ = env
    was = _three(conn)
    current.restore(conn, was, [RIGGING])
    assert current.stored(conn) == was  # on it still
    current.take(conn, HOLIDAY)
    current.take(conn, RIGGING)
    current.restore(conn, was, ["T000001", RIGGING, HOLIDAY])
    assert current.stored(conn) == was  # both at their places, and nothing that wasn't on it
    current.take(conn, RIGGING)
    current.restore(conn, [], [RIGGING])
    assert current.stored(conn) == [HOLIDAY, INSTALL]


def test_a_change_that_fails_leaves_it_on_now(env, monkeypatch):
    conn, root, fs = env
    was, item = _three(conn), _on_today(env, RIGGING)
    monkeypatch.setattr(current, "put_down", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk")))
    for change in (lambda: edits.close_today_item(conn, root, fs, item, "Done", AT),
                   lambda: edits.later(conn, root, fs, SETTINGS, RIGGING, date(2027, 1, 4), AT, item)):
        with pytest.raises(sqlite3.OperationalError):
            change()
        m = Model(conn)
        assert current.stored(conn) == was and any(a.id == item for a in m.today_items()) and m.task(RIGGING).reminder != "2027-01-04"
