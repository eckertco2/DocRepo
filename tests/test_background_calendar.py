"""Release 5.304 (background work): the whole computer's idle time reader and the capacity calendar's one read of the tasks.
No Qt here; the app's side is in ``test_background.py``."""
from __future__ import annotations

import os
from datetime import date
from types import SimpleNamespace

from docrepo import capacity, system_idle
from docrepo.config import Settings
from docrepo.db import transaction

TODAY = date(2026, 10, 8)
REAL_SECONDS = system_idle.seconds  # taken at import, before the autouse fixture stands in for it


def old_rebuild_all(conn, today, settings) -> int:
    """capacity.rebuild_all as it was before release 5.304: each task read again by itself."""
    count = 0
    with transaction(conn):
        conn.execute("DELETE FROM work_calendar")
        for task_id in [r[0] for r in conn.execute("SELECT id FROM tasks ORDER BY id")]:
            count += capacity.rebuild_task(conn, task_id, today, settings)
    return count


def rows(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute("SELECT rowid, person, date, task, hours FROM work_calendar ORDER BY rowid")]


def test_rebuild_all_writes_the_rows_it_always_did(sample_conn):
    settings = Settings(me="P001")
    new_count = capacity.rebuild_all(sample_conn, TODAY, settings)
    new_rows = rows(sample_conn)
    old_count = old_rebuild_all(sample_conn, TODAY, settings)
    assert new_count == old_count > 0
    assert new_rows == rows(sample_conn)  # the same rows, in the same order, with the same row numbers


def test_rebuild_all_reads_the_tasks_once(sample_conn):
    statements: list[str] = []
    sample_conn.set_trace_callback(statements.append)
    capacity.rebuild_all(sample_conn, TODAY, Settings(me="P001"))
    sample_conn.set_trace_callback(None)
    assert sum(1 for s in statements if s.lstrip().upper().startswith("SELECT") and "FROM task_ties" in s) == 1


def test_the_tick_counts_wrap_round():
    assert system_idle.elapsed_seconds(10_500, 10_000) == 0.5
    assert system_idle.elapsed_seconds(1_000, 2**32 - 4_000) == 5.0  # the count wrapped between the two reads
    assert system_idle.elapsed_seconds(7, 7) == 0.0


def test_the_real_reader_answers_a_number_or_nothing(monkeypatch):
    monkeypatch.setattr(system_idle, "seconds", REAL_SECONDS)  # the autouse stand-in out
    got = system_idle.seconds()
    assert got is None or got >= 0
    if os.name != "nt":
        assert got is None


def test_the_real_reader_off_windows_has_no_answer(monkeypatch):
    monkeypatch.setattr(system_idle, "os", SimpleNamespace(name="posix"))
    assert REAL_SECONDS() is None


def test_the_real_reader_gives_none_when_windows_fails(monkeypatch):
    monkeypatch.setattr(system_idle, "os", SimpleNamespace(name="nt"))

    def boom(*a, **k):
        raise OSError("no such library")

    monkeypatch.setattr(system_idle.ctypes, "WinDLL", boom, raising=False)
    assert REAL_SECONDS() is None
