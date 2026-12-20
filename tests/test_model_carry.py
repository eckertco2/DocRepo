"""A Model carried over between reads (release 5.302, the design workspace's docs/mods/speed-plan.md, decisions 1483 and
1484): on a tracked connection a Model takes the captures, documents and status log from the last one read there, with
only the rows changed since read again. Each test changes docs.db, reads a Model and compares it with a whole read."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from docrepo import db, model, timings
from docrepo.model import Model, load_tasks, read_whole, verify_against_whole
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample

WHOLE = ("SELECT * FROM captures ORDER BY id", "SELECT * FROM documents ORDER BY id", "SELECT * FROM status_log ORDER BY id")


@pytest.fixture
def conn(sample_conn: sqlite3.Connection) -> sqlite3.Connection:
    return sample_conn


def read(conn: sqlite3.Connection) -> tuple[Model, list[str]]:
    """A Model read on ``conn``, checked against a whole read, and the statements its read ran."""
    ran: list[str] = []
    switch = os.environ.pop(model.VERIFY_SWITCH, None)  # the switch's own whole read would be traced too: checked here instead
    conn.set_trace_callback(ran.append)
    try:
        m = Model(conn)
    finally:
        conn.set_trace_callback(None)
        if switch is not None:
            os.environ[model.VERIFY_SWITCH] = switch
    verify_against_whole(m, read_whole(conn))
    return m, ran


def whole_reads(ran: list[str]) -> set[str]:
    """Which carried tables a read read whole."""
    return {w.split()[3] for w in WHOLE if any(" ".join(s.split()) == w for s in ran)}


def carried_read(conn: sqlite3.Connection, change: Callable[[], object]) -> tuple[Model, set[str]]:
    """Read once (so there's a carry), make ``change``, then read again: the Model and the tables it read whole."""
    read(conn)
    assert conn.model_carry is not None
    change()
    m, ran = read(conn)
    return m, whole_reads(ran)


def test_the_app_s_connections_are_tracked_and_a_read_only_one_never_carries(data_root: Path, fs: SafeFS) -> None:
    conn = db.connect(fs, data_root)
    try:
        assert isinstance(conn, db.Connection) and conn.tracked
        assert conn.execute(db.CARRY_TRIGGER_COUNT).fetchone()[0] == len(db.CARRY_TRIGGERS)
        load_sample(conn)
        Model(conn)
        assert conn.model_carry is not None
    finally:
        conn.close()
    ro = db.connect_read_only(data_root)
    ro.row_factory = sqlite3.Row
    try:
        assert not isinstance(ro, db.Connection)
        m1, m2 = Model(ro), Model(ro)
        verify_against_whole(m2, m1)
        assert not hasattr(ro, "model_carry")
    finally:
        ro.close()


def test_nothing_changed_reads_none_of_the_carried_tables_whole(conn: sqlite3.Connection) -> None:
    m, whole = carried_read(conn, lambda: None)
    assert whole == set()
    first = conn.model_carry
    assert m.captures == first.captures and m.captures is not first.captures  # its own container, the same rows
    assert all(m.captures[k] is first.captures[k] for k in m.captures)


def test_a_capture_inserted_updated_deleted_and_its_key_changed(conn: sqlite3.Connection) -> None:
    def change() -> None:
        conn.execute("INSERT INTO captures (id, saved, source, task, types, title) VALUES ('C000900', '2026-10-08 09:00', 'typed', "
                     "'T000001', 'note', 'A made-up note')")
        conn.execute("INSERT INTO captures (id, saved, source, task, types, title) VALUES ('C000000', '2026-10-08 09:01', 'typed', "
                     "NULL, 'note', 'First by its ID')")
        conn.execute("UPDATE captures SET title = 'Retitled', types = 'note,update' WHERE id = 'C000002'")
        conn.execute("DELETE FROM captures WHERE id = 'C000001' AND NOT EXISTS (SELECT 1 FROM capture_documents WHERE capture = 'C000001')"
                     " AND NOT EXISTS (SELECT 1 FROM documents WHERE capture = 'C000001')")
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("UPDATE captures SET id = 'C000950' WHERE id = 'C000004'")
        conn.execute("PRAGMA foreign_keys = ON")

    m, whole = carried_read(conn, change)
    assert whole == set()
    assert list(m.captures)[0] == "C000000" and "C000950" in m.captures and "C000004" not in m.captures
    assert m.captures["C000002"].types == ["note", "update"]


def test_a_capture_s_documents_attachments_and_emails_added_and_removed(conn: sqlite3.Connection) -> None:
    def change() -> None:
        conn.execute("INSERT INTO capture_documents (capture, document, pos) VALUES ('C000002', 'D000002', 3)")
        conn.execute("INSERT INTO capture_attachments (capture, pos, name) VALUES ('C000002', 0, 'made-up.pdf')")
        conn.execute("INSERT INTO capture_emails (capture, pos, subject, sender, sent) VALUES ('C000002', 0, 'Pump trial', 'A Sender', "
                     "'2026-10-08 09:00')")
        conn.execute("DELETE FROM capture_documents WHERE capture = 'C000003'")

    m, whole = carried_read(conn, change)
    assert whole == set()
    assert m.captures["C000002"].attachments == ["made-up.pdf"] and m.captures["C000002"].emails[0].subject == "Pump trial"
    assert m.captures["C000003"].documents == []
    _, whole = carried_read(conn, lambda: conn.execute("UPDATE capture_emails SET subject = 'Changed' WHERE capture = 'C000002'"))
    assert whole == set()
    _, whole = carried_read(conn, lambda: conn.execute("DELETE FROM capture_emails"))
    assert whole == set()


def test_documents_inserted_updated_deleted(conn: sqlite3.Connection) -> None:
    def change() -> None:
        conn.execute("INSERT INTO documents (id, name, original) VALUES ('D000900', 'Made-up.docx', 'C:\\\\made-up\\\\Made-up.docx')")
        conn.execute("UPDATE documents SET own_name = 'My words', status = 'Superseded' WHERE id = 'D000002'")
        conn.execute("DELETE FROM documents WHERE id = 'D000900'")
        conn.execute("INSERT INTO documents (id, name, original) VALUES ('D000901', 'Another.docx', 'C:\\\\made-up\\\\Another.docx')")

    m, whole = carried_read(conn, change)
    assert whole == set()
    assert m.documents["D000002"].own_name == "My words" and "D000901" in m.documents and "D000900" not in m.documents


def test_the_status_log_appended_updated_deleted_and_put_below_the_last(conn: sqlite3.Connection) -> None:
    line = "INSERT INTO status_log ({}task, at, field, from_value, to_value, via) VALUES ({}'T000001', '2026-10-08 09:00', 'State', 'Open', " \
           "'Doing', 'test')"
    m, whole = carried_read(conn, lambda: (conn.execute(line.format("", "")), conn.execute(line.format("", ""))))
    assert whole == set() and m.status[-1].to_value == "Doing"
    _, whole = carried_read(conn, lambda: conn.execute("UPDATE status_log SET via = 'changed' WHERE id = 1"))
    assert whole == {"status_log"}
    _, whole = carried_read(conn, lambda: conn.execute("DELETE FROM status_log WHERE id = 2"))
    assert whole == {"status_log"}
    _, whole = carried_read(conn, lambda: conn.execute(line.format("id, ", "2, ")))  # into the gap the delete left
    assert whole == {"status_log"}
    _, whole = carried_read(conn, lambda: conn.execute(line.replace("INSERT", "INSERT OR REPLACE").format("id, ", "3, ")))
    assert whole == {"status_log"}


def test_a_change_inside_a_transaction_is_read_before_commit_and_gone_after_rollback(conn: sqlite3.Connection) -> None:
    read(conn)
    carry = conn.model_carry
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("UPDATE captures SET title = 'Not kept' WHERE id = 'C000002'")
    m, ran = read(conn)
    assert m.captures["C000002"].title == "Not kept" and whole_reads(ran) == set()
    assert conn.model_carry is carry  # used, never moved on, inside a transaction
    conn.execute("ROLLBACK")
    conn.execute("INSERT INTO captures (id, saved, source, task, types, title) VALUES ('C000901', '2026-10-08 09:00', 'typed', NULL, "
                 "'note', 'After the rollback')")  # takes the rolled-back change's place in the log
    m, ran = read(conn)
    assert m.captures["C000002"].title != "Not kept" and "C000901" in m.captures and whole_reads(ran) == set()
    with db.transaction(conn):
        conn.execute("UPDATE captures SET title = 'Kept' WHERE id = 'C000002'")
        read(conn)
    m, _ = read(conn)
    assert m.captures["C000002"].title == "Kept"


def test_another_connection_s_write_drops_the_carry(data_root: Path, fs: SafeFS) -> None:
    conn = db.connect(fs, data_root)
    other = db.connect(fs, data_root)
    try:
        load_sample(conn)
        read(conn)
        other.execute("UPDATE captures SET title = 'From elsewhere' WHERE id = 'C000002'")  # its triggers log on its own connection only
        m, ran = read(conn)
        assert m.captures["C000002"].title == "From elsewhere"
        assert whole_reads(ran) == {"captures", "documents", "status_log"}
        _, ran = read(conn)
        assert whole_reads(ran) == set()
    finally:
        other.close()
        conn.close()


def test_more_than_the_most_changed_reads_that_table_whole(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model, "CARRY_MOST", 3)
    _, whole = carried_read(conn, lambda: conn.execute("UPDATE captures SET edited = '2026-10-08 10:00' WHERE id <= 'C000004'"))
    assert whole == {"captures"}
    _, whole = carried_read(conn, lambda: conn.execute("UPDATE captures SET edited = '2026-10-08 11:00' WHERE id <= 'C000003'"))
    assert whole == set()


def test_triggers_gone_mean_a_whole_read_and_are_made_again(conn: sqlite3.Connection) -> None:
    read(conn)
    conn.execute("DROP TRIGGER temp.model_carry_documents_u")
    conn.execute("UPDATE documents SET name = 'Unlogged.docx' WHERE id = 'D000002'")
    m, ran = read(conn)
    assert m.documents["D000002"].name == "Unlogged.docx" and whole_reads(ran) == {"captures", "documents", "status_log"}
    assert conn.execute(db.CARRY_TRIGGER_COUNT).fetchone()[0] == len(db.CARRY_TRIGGERS)
    _, whole = carried_read(conn, lambda: conn.execute("UPDATE documents SET name = 'Logged.docx' WHERE id = 'D000002'"))
    assert whole == set()


def test_a_table_dropped_and_made_again_means_a_whole_read(conn: sqlite3.Connection) -> None:
    read(conn)
    schema = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'capture_attachments'").fetchone()[0]
    rows = conn.execute("SELECT * FROM capture_attachments").fetchall()
    conn.execute("DROP TABLE capture_attachments")  # its temp triggers go with it
    conn.execute(schema)
    conn.executemany("INSERT INTO capture_attachments VALUES (?, ?, ?)", [tuple(r) for r in rows])
    conn.execute("INSERT INTO capture_attachments (capture, pos, name) VALUES ('C000002', 5, 'unlogged.pdf')")
    m, ran = read(conn)
    assert "unlogged.pdf" in m.captures["C000002"].attachments and whole_reads(ran) == {"captures", "documents", "status_log"}
    _, whole = carried_read(conn, lambda: conn.execute("DELETE FROM capture_attachments WHERE name = 'unlogged.pdf'"))
    assert whole == set()


def test_the_log_past_its_cap_is_emptied_without_moving_total_changes(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model, "CARRY_LOG_MOST", 5)
    read(conn)
    for n in range(6):
        conn.execute("UPDATE captures SET edited = ? WHERE id = 'C000002'", (f"2026-10-08 10:0{n}",))
    before = conn.total_changes
    m, ran = read(conn)
    assert whole_reads(ran) == {"captures", "documents", "status_log"} and conn.total_changes == before
    assert m.read_at == (id(conn), conn.total_changes, conn.execute("PRAGMA data_version").fetchone()[0])
    assert conn.execute("SELECT count(*) FROM temp.model_changes").fetchone()[0] == 0
    _, whole = carried_read(conn, lambda: conn.execute("UPDATE captures SET title = 'After' WHERE id = 'C000002'"))
    assert whole == set()


def test_the_verify_switch_names_what_differs(conn: sqlite3.Connection) -> None:
    a, b = read_whole(conn), read_whole(conn)
    verify_against_whole(a, b)
    b.captures = dict(reversed(list(b.captures.items())))
    with pytest.raises(AssertionError, match="captures"):
        verify_against_whole(a, b)


def test_a_copy_in_memory_is_tracked(sample_conn: sqlite3.Connection) -> None:
    mem = timings.copy_in_memory(sample_conn)
    try:
        assert mem.tracked
        _, whole = carried_read(mem, lambda: mem.execute("UPDATE captures SET title = 'In memory' WHERE id = 'C000002'"))
        assert whole == set()
    finally:
        mem.close()


def test_load_tasks_for_some_tasks_reads_only_theirs_and_gives_the_same(conn: sqlite3.Connection) -> None:
    everything = load_tasks(conn)
    some = list(everything)[::3]
    ran: list[str] = []
    conn.set_trace_callback(ran.append)
    got = load_tasks(conn, some)
    conn.set_trace_callback(None)
    assert got == {k: everything[k] for k in some}
    assert all(" IN (" in s for s in ran)
    assert load_tasks(conn, []) == {}


def test_tied_to_from_its_index_is_the_scan(conn: sqlite3.Connection) -> None:
    ids = [r[0] for r in conn.execute("SELECT id FROM tasks ORDER BY id LIMIT 4")]
    conn.executemany("INSERT INTO task_ties (task, field, source, point, amount, unit, direction) VALUES (?, ?, ?, 'end', 1, 'workdays', 'after')",
                     [(ids[1], "start", ids[0]), (ids[1], "due", ids[0]), (ids[2], "start", ids[0]), (ids[3], "due", ids[2])])
    m = Model(conn)
    for t in m.tasks.values():
        assert m.tied_to(t.id) == [x for x in m.tasks.values() if not x.discarded and any(y.source == t.id for y in x.ties.values())]
    assert any(m.tied_to(t.id) for t in m.tasks.values())
