"""The timing budgets at scale (release 5.126, the cold-eyes plan's decisions 469 to 473): three years of a lead engineer's
made-up work (``docrepo.sample_scale``), and each everyday operation timed on it against its budget (``docrepo.timings``).

They take minutes, so they never run in the default or the fast run (decision 471): run them before each train with
``.venv\\Scripts\\python.exe -m pytest -m scale``. The data root is built once by ``load-sample --years 3`` and kept in
``.pytest_tmp\\scale-v<generator version>-s<schema version>-3y``, so only the first run, or the first after the generator
or the schema changes, builds it. (Before the train of 2026-11-13 the name had no schema, so a root built at schema 25 was
kept at 28, and `timings` refused it: every budget erred.)
The last run's times are kept beside it as ``last-timings.md``.

A missed budget fails with its time. A budget missed on the day it's built is recorded in ``MISSED`` (decision 473): its
test is expected to fail, with the time it took, and its fix is a release of its own.
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

import pytest

from docrepo import cli, db, sample_scale, timings
from docrepo.config import Settings
from docrepo.sample import SAMPLE_AS_OF

from conftest import TEMP_ROOT

pytestmark = pytest.mark.scale

YEARS = 3
#: Decision 473: the budgets missed on 2026-11-11, when they were first measured, with the time each took then. Each one's
#: fix is a release of its own; the release that fixes one takes it off this list.
MISSED: dict[str, str] = {
    # Release 5.160 (decisions 733 to 736): the mentions read when asked, and what's left measured on 2026-11-17.
    "model": "0.6 to 0.8 s on 2026-11-17 (1.5 s before release 5.160 read the 132,000 mentions when asked): the status log's 90,000 rows "
             "(0.26 s) and the 15,000 captures (0.11 s)",
    "search": "314 ms on 2026-11-11: LIKE over 91 MB of documents' text (row 8, ranked search, is its fix)",
    # Releases 5.302 to 5.309 (the design workspace's ``docs/mods/speed-plan.md``, decisions 1483 to 1492) brought five
    # missed budgets within: on 2026-12-20 a save 340 to 426 ms (2.9 s before them), a Today bin drop 226 ms (819 ms), a
    # Priorities move 257 ms (836 ms), a state change 253 ms (845 ms) and the daily work 3.9 s (14.2 s). What's left
    # is the whole read itself, which model and tree time with nothing to carry over.
    "tree": "0.6 to 0.9 s on 2026-11-17 (1.5 s before release 5.160): the model read again (see model)",
}


def built_root(years: int = YEARS) -> Path:
    """The scale data root, built once per generator version and schema version and kept in .pytest_tmp. Two runs at once
    each build their own and the second keeps the first's."""
    folder = TEMP_ROOT / f"scale-v{sample_scale.VERSION}-s{db.SCHEMA_VERSION}-{years}y"
    root = folder / "DocRepoData"
    if (folder / "built.txt").exists():
        return root
    building = TEMP_ROOT / f"scale-building-{os.getpid()}"
    shutil.rmtree(building, ignore_errors=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LOCALAPPDATA", str(building / "localappdata"))
        for args in (["init"], ["load-sample", "--years", str(years)]):
            assert cli.main(["--data-root", str(building / "DocRepoData"), *args]) == 0
    (building / "built.txt").write_text(f"load-sample --years {years}, generator version {sample_scale.VERSION}\n", encoding="utf-8")
    _close_log_file()  # Windows won't move a folder with DocRepo's log open in it
    try:
        building.rename(folder)
    except OSError:  # another run built it first
        shutil.rmtree(building, ignore_errors=True)
    assert (folder / "built.txt").exists(), f"the scale data root wasn't kept in {folder}"
    return root


def _close_log_file() -> None:
    """Detach DocRepo's log file, as conftest's close_log_file does after each test."""
    root = logging.getLogger()
    for handler in [h for h in root.handlers if h.get_name() == "docrepo-file"]:
        root.removeHandler(handler)
        handler.close()


@pytest.fixture(scope="module")
def scale_root() -> Path:
    return built_root()


@pytest.fixture(scope="module")
def timed(scale_root: Path) -> dict[str, timings.Timing]:
    """Every budget's time on the scale data root, measured once for the module, and kept as last-timings.md."""
    db_file = db.db_path(scale_root)
    before = (db_file.stat().st_mtime_ns, db_file.stat().st_size)
    found = timings.measure(scale_root, Settings.load(scale_root), SAMPLE_AS_OF)
    assert (db_file.stat().st_mtime_ns, db_file.stat().st_size) == before, "timing changed docs.db"
    text = timings.report(scale_root, found, SAMPLE_AS_OF, timings.counts(scale_root))
    (scale_root.parent / "last-timings.md").write_text(text, encoding="utf-8")
    print(text)
    return {x.key: x for x in found}


def test_the_data_root_holds_three_years_of_work(scale_root: Path):
    """Decision 469's sizes, three times over, on top of the sample's own."""
    conn = sqlite3.connect(db.db_path(scale_root))
    try:
        def n(table: str) -> int:
            return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608 - the tests' own table names

        want = sample_scale.totals(YEARS)
        assert n("tasks") >= want["tasks"]
        assert n("captures") >= want["captures"]
        assert n("capture_emails") >= want["emails"]
        assert n("documents") >= want["documents"]
        assert n("status_log") >= want["status_log"]
        assert n("agenda_items") >= want["agenda"]
        assert n("tagged_labels") >= want["tagged"]
        assert n("people") >= want["people"]
        assert n("tagged_mentions") > 0
        text = conn.execute("SELECT avg(length(body)) FROM search_text WHERE kind = 'document'").fetchone()[0]
        assert 10_000 < text < 14_000
    finally:
        conn.close()


def test_day_one_marks_release_5_219s_projects_over_three_years(scale_root: Path, tmp_path: Path):
    """Release 5.220 (decision 973): schema 32's upgrade, run on a copy of the scale root's docs.db with its mark taken
    away and set back to 31, marks exactly the tasks release 5.219's rule took as projects (a copy of the rule in
    ``test_projects``), open and closed."""
    from docrepo.model import Model
    from tests.test_projects import marked, rule_5_219

    copy = tmp_path / "docs.db"
    shutil.copyfile(db.db_path(scale_root), copy)
    conn = sqlite3.connect(copy, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("ALTER TABLE tasks DROP COLUMN project")
        conn.execute("DROP TABLE sort_items")  # and schema 33's tables (release 5.264), as a 31 database has none
        conn.execute("DROP TABLE sorts")
        conn.execute("DROP TABLE intake_emails")  # and schema 34's (release 5.265)
        conn.execute("DROP TABLE intake_folders")
        conn.execute("ALTER TABLE documents DROP COLUMN own_name")  # and schema 35's (release 5.270)
        conn.execute("DROP TABLE follows")  # and schema 36's (release 5.274)
        conn.execute("DROP TABLE sort_files")  # and schema 37's (release 5.281)
        conn.execute("DROP TABLE sort_batches")
        conn.execute("DROP TABLE email_reads")  # and schema 38's (release 5.320)
        conn.execute("DROP TABLE email_people")
        conn.execute("DROP TABLE email_people_answers")
        for column in ("meeting", "meeting_at", "remind"):  # and schema 39's (release 5.345)
            conn.execute(f"ALTER TABLE waits DROP COLUMN {column}")
        conn.execute("PRAGMA user_version = 31")
        db._ensure_schema(conn)
        m = Model(conn)
        expected = {t.id for t in m.tasks.values() if rule_5_219(m, t)}
        assert marked(conn) == expected
        states = {m.task(x).state for x in expected}
        assert "Closed" in states and states & {"In progress", "Not started"} and len(expected) >= YEARS * sample_scale.PER_YEAR.projects
    finally:
        conn.close()


def test_choose_projects_hints_within_budget(scale_root: Path):
    """Release 5.221 (decisions 988 and 989): Choose projects' hints, read once as the mode opens, over the three years'
    tasks, within their budget, timed alone (``-k choose_projects_hints``) without the module's whole run."""
    (x,) = timings.measure(scale_root, Settings.load(scale_root), SAMPLE_AS_OF, keys=("hints",))
    print(f"hints: {timings.duration(x.seconds)} ({x.note})")
    assert x.within, f"{x.budget.name} took {timings.duration(x.seconds)}, over its budget of {timings.duration(x.budget.seconds)} ({x.note})"


def test_the_glossary_lookup_within_its_budgets(scale_root: Path):
    """Release 5.239 (decision 1060): the glossary lookup's two budgets, a key typed over the scale root's people repeated
    to 1,000 and the glossaries searched by default, and in a 30,000-row glossary named first, timed alone (``-k
    glossary_lookup_within``) without the module's whole run."""
    found = timings.measure(scale_root, Settings.load(scale_root), SAMPLE_AS_OF, keys=("lookup", "lookup_named"))
    assert [x.key for x in found] == ["lookup", "lookup_named"]
    for x in found:
        print(f"{x.key}: {timings.duration(x.seconds)} ({x.note})")
    for x in found:
        assert x.within, f"{x.budget.name} took {timings.duration(x.seconds)}, over its budget of {timings.duration(x.budget.seconds)} ({x.note})"


#: Decision 473, for the side panel's task page below: missed on the day it was built, with what it took then.
SIDE_PANEL_MISSED = ("378 to 394 ms on 2026-12-09: ``task_parts``, the page in parts the browse window has drawn since release "
                     "5.84, 391 ms at its full width too (``page`` times ``task_page``, 222 ms); the history reads each of "
                     "the task's captures twice (2,186 reads for 1,081 notes)")


@pytest.mark.xfail(reason=SIDE_PANEL_MISSED, strict=False)
def test_the_side_panels_task_page_within_its_budget(scale_root: Path):
    """Release 5.230 (the design workspace's docs/mods/views-standard-plan.md, decision 1015): the Today side panel's detail
    is the task page in its narrow form, drawn only when it opens. What it reads to draw, for the task with the most
    captures, within the task page's budget (``page``), timed alone (``-k side_panels_task_page``): its parts at the panel's
    width (the facts in one column), its folds kept in docs.db and its notes page's lines. Qt's drawing isn't timed, as no
    budget times it. Expected to fail (``SIDE_PANEL_MISSED``): the parts cost what the browse window's page costs, at any
    width; their fix is a release of its own, which takes the mark off."""
    from docrepo import notes_page
    from docrepo.captures import read_content
    from docrepo.detail import SIDE_BY_SIDE, PageState, Pages
    from docrepo.model import Model

    settings = Settings.load(scale_root)
    conn = timings.open_read_only(scale_root)
    try:
        m = Model(conn)
        busiest, notes = timings.busiest_task(m)
        assert busiest

        def detail() -> int:
            pages = Pages(m, SAMPLE_AS_OF.date(), lambda cid: read_content(scale_root, m.captures[cid]) or "" if cid in m.captures else "",
                          settings.me, conn, hints=False, reference_links=settings.reference_links)
            parts = pages.task_parts(busiest, PageState(), SIDE_BY_SIDE - 1)
            folds = db.get_state(conn, f"page_folds:{busiest}") or ""
            return sum(len(v) for v in parts.values()) + len(folds) + len(notes_page.lines_of(m.pages.get(busiest, "")))

        seconds, _ = timings._clock(detail, 3)
    finally:
        conn.close()
    budget = timings.BUDGET["page"]
    print(f"side panel's task page: {timings.duration(seconds)} (its task has {notes:,} captures)")
    assert seconds <= budget.seconds, f"{budget.name}, at the side panel's width, took {timings.duration(seconds)}, over {timings.duration(budget.seconds)}"


#: Release 5.312 (decision 1503): where each of a year of meetings stands, worked out once an Activity drawing.
MEETING_STATES_SECONDS = 0.1


def test_a_years_meeting_states_within_their_budget(scale_root: Path, tmp_path: Path):
    """Release 5.312 (the design workspace's docs/mods/meeting-workspace-build-plan.md, decisions 1502 to 1504): Activity's
    Meetings over a year, under 100 ms, timed alone (``-k years_meeting_states``). The scale root has one meeting, so a copy
    of its docs.db is given ``meetings_root``'s (a weekly meeting that met 156 times and 20 one-off ones), and each run's
    files by name: a quarter packed out, processed, in progress and ready. The states, then the whole of the lines."""
    import meetings_root

    from docrepo import agent_pack, meeting_pack, meeting_state, transcripts, tree_files
    from docrepo.model import Model
    from docrepo.safe_fs import SafeFS

    root, copilot = tmp_path / "DocRepoData", tmp_path / "Copilot"
    db.db_path(root).parent.mkdir(parents=True)
    copilot.mkdir()
    shutil.copyfile(db.db_path(scale_root), db.db_path(root))
    fs = SafeFS([root])
    conn = db.connect(fs, root)
    try:
        made = meetings_root.build(conn, root, fs)
        today = meetings_root.TODAY.date()
        settings = Settings(me="P001", copilot_folder=str(copilot))
        (root / tree_files.IMPORTS).mkdir(parents=True, exist_ok=True)
        meetings = [*made.times, *made.one_offs]
        for n, x in enumerate(meetings):
            if n % 4 == 3:
                continue
            pack = agent_pack.root_of(root) / meeting_pack.FOLDER / x
            pack.mkdir(parents=True)
            for name in (meeting_pack.MEETING, meeting_pack.NUMBERED, meeting_pack.NOTES):
                (pack / name).write_text("made up\n" * 40, encoding="utf-8")
            (root / tree_files.IMPORTS / f"{x}-confirmed.json").write_text("{}", encoding="utf-8")
            for kind in ("normalize.json", "extract.md", "record.md", "proposals.json"):
                (copilot / f"{x}-{kind}").write_text("made up", encoding="utf-8")
            if n % 4 < 2:
                doc = transcripts.record(conn, x, conn.execute("SELECT id FROM captures WHERE meeting = ? OR task = ?", (x, x)).fetchone()[0], "record.md")
                conn.execute("UPDATE documents SET description = 'Meeting record (AI, reviewed Tue 15 Dec)' WHERE id = ?", (doc,))
                name = f"2026-09-01 0900 {x} proposals settled.json"
                (root / tree_files.IMPORTS / name).write_text("{}", encoding="utf-8")
                if n % 4 == 0:
                    db.set_state(conn, f"meeting-email-skip:{x}", f'{{"settled": "{name}", "at": "2026-09-01 10:00:00"}}')
        conn.commit()
        model = Model(conn)
        year = (today - timedelta(days=365), today)
        ids = list(meeting_state.held(model, *year, today))
        assert 55 <= len(ids) <= 65
        found = meeting_state.states(conn, root, settings, model, ids)
        assert {s.key for s in found.values()} >= {meeting_state.PROCESSED, meeting_state.PACKED_OUT, meeting_state.IN_PROGRESS}
        seconds, _ = timings._clock(lambda: len(meeting_state.states(conn, root, settings, model, ids)), 5)

        def first() -> int:
            fresh = Model(conn)  # with nothing worked out before, as after a change
            fresh.copies_of("")
            clock = time.perf_counter()
            meeting_state.lines(conn, root, settings, fresh, *year, today)
            return round((time.perf_counter() - clock) * 1000)

        print(f"a year's meeting states: {timings.duration(seconds)} for {len(ids)} meetings; the lines on a new Model, "
              f"its index made too: {min(first() for _ in range(3))} ms")
    finally:
        conn.close()
    assert seconds <= MEETING_STATES_SECONDS, f"a year's meeting states took {timings.duration(seconds)}"


@pytest.mark.parametrize("days", [0, 250], ids=["the_first_day", "a_year_on"])
def test_sixty_overdue_onto_today_within_a_state_changes_budget(scale_root: Path, tmp_path: Path, days: int):
    """Release 5.335 (the design workspace's docs/mods/work-and-places-plan.md): 60 overdue tasks put on Today at once, within
    a state change's budget (their own pages are the day's work's); the minute's question, most minutes the whole of it, in 20
    ms; and every task's open agenda items in 100 ms. On the first day, and with the 15,000 closed Today items that 60 tasks
    taken off each day leave in a year. On a copy of docs.db, timed alone (``-k sixty_overdue``)."""
    from docrepo import edits, lists
    from docrepo.model import Model
    from docrepo.safe_fs import SafeFS

    root, day = tmp_path / "DocRepoData", SAMPLE_AS_OF.date()
    db.db_path(root).parent.mkdir(parents=True)
    shutil.copyfile(db.db_path(scale_root), db.db_path(root))
    fs, settings = SafeFS([root]), Settings.load(scale_root)
    conn = db.connect(fs, root)
    try:
        due = lists.due_for_today(Model(conn), day, settings)
        conn.executemany("UPDATE tasks SET due = NULL, deadline = NULL WHERE id = ?", [(t.id,) for t in due[60:]])
        if len(due) < 60:
            spare = [t.id for t in Model(conn).tasks.values() if t.state == "Not started" and not t.discarded and not t.meeting
                     and not t.recurrence and not t.collection and not t.project and not t.reminder and t not in due]
            conn.executemany("UPDATE tasks SET due = '2026-01-05', deadline = NULL WHERE id = ?", [(x,) for x in spare[:60 - len(due)]])
        ids = [t.id for t in lists.due_for_today(Model(conn), day, settings)]
        assert len(ids) >= 60 and edits.due_waiting(conn, day, settings)
        for n in range(days, 0, -1):
            was = SAMPLE_AS_OF - timedelta(days=n)
            conn.executemany("INSERT INTO agenda_items (subject, target, note, added, added_by, closed, how, closed_by) "
                             "VALUES (?, 'today', '', ?, 'Due', ?, 'Removed', 'Today')", [(x, f"{was:%Y-%m-%d} 08:00:00", f"{was:%Y-%m-%d} 17:00:00") for x in ids])
        held = ids[:10]  # with a repeating reminder and a day picked with Later: asked of the status log each minute
        conn.commit()
        seconds = []
        for n in range(4):  # a day on each time, all of them come back
            at = SAMPLE_AS_OF + timedelta(days=n)
            before = Model(conn)
            clock = time.perf_counter()
            put = edits.due_to_today(conn, root, fs, settings, at, before)
            seconds.append(time.perf_counter() - clock)
            assert len(put) >= 60
            conn.executemany("UPDATE agenda_items SET closed = ?, how = 'Removed', closed_by = 'Today' WHERE subject = ? AND closed IS NULL",
                             [(f"{at:%Y-%m-%d} 18:00:00", t) for t in put])
            conn.commit()
        last = SAMPLE_AS_OF + timedelta(days=3)
        conn.executemany("UPDATE tasks SET reminder_repeat = 'week:mon', reminder = '2027-12-01' WHERE id = ?", [(x,) for x in held])
        conn.executemany("INSERT INTO status_log (task, at, field, from_value, to_value, via) VALUES (?, ?, 'Reminder', NULL, '2027-12-01', 'Later')",
                         [(x, f"{last:%Y-%m-%d} 18:00:00") for x in held])
        conn.execute("DELETE FROM agenda_items WHERE target = 'today' AND closed >= ? AND subject IN (SELECT id FROM tasks WHERE reminder_repeat IS NOT NULL)",
                     (f"{last:%Y-%m-%d}",))
        conn.commit()
        asked, _ = timings._clock(lambda: edits.due_waiting(conn, last.date(), settings), 5)
        assert not edits.due_waiting(conn, last.date(), settings)
        m = Model(conn)
        assert len(m.agenda) >= 60 * days
        clock = time.perf_counter()
        for t in m.tasks:
            m.agendas_on(t)
            m.open_items_for(t)
        every = time.perf_counter() - clock
    finally:
        conn.close()
    took = min(seconds[1:])
    print(f"60 overdue onto Today, {len(m.agenda)} agenda items: {timings.duration(took)}; the quiet minute's question: "
          f"{timings.duration(asked)}; every task's open items: {timings.duration(every)}")
    assert took <= timings.BUDGET["state"].seconds, timings.duration(took)
    assert asked <= 0.02, timings.duration(asked)
    assert every <= 0.1, timings.duration(every)


def test_taking_a_project_off_today_within_its_budgets(scale_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Release 5.342 (the design workspace's docs/mods/work-and-places-plan.md): Off Today on a project with 1,500 open
    tasks under it, its window worked out and drawn offscreen within a second, and its OK, with one step's Reminder set, at most
    half as long again as the same change made to a step of that project the ordinary way, the two timed in turn: what takes it
    is the project's own generated pages, which any change under it writes again. And within half a second. On a copy of docs.db,
    timed alone (``-k taking_a_project_off``)."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from docrepo import current, edits, off_today, today_bulk
    from docrepo.db import transaction
    from docrepo.model import Model
    from docrepo.safe_fs import SafeFS
    from docrepo.tasks import create_task
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.capture_window import CaptureWindow
    from docrepo.ui.context import AppContext
    from docrepo.ui.off_today import OffTodayDialog

    app = QApplication.instance() or QApplication([])
    root, day = tmp_path / "DocRepoData", SAMPLE_AS_OF.date()
    db.db_path(root).parent.mkdir(parents=True)
    shutil.copyfile(db.db_path(scale_root), db.db_path(root))
    fs, settings = SafeFS([root]), Settings.load(scale_root)
    conn = db.connect(fs, root)
    try:
        with transaction(conn):
            p = create_task(conn, settings, title="Cooling tower repair", project=True, at=SAMPLE_AS_OF, created_by="Browse tool")
            made = [create_task(conn, settings, title=f"Step {n}", at=SAMPLE_AS_OF, created_by="Browse tool", parents=[p],
                                due=(day + timedelta(days=1 + n % 90)).isoformat() if n % 3 else None) for n in range(1500)]
        edits.add_to_today(conn, root, fs, p, "", SAMPLE_AS_OF)
        browse = BrowseWindow(AppContext(conn, root, fs, settings, now=lambda: SAMPLE_AS_OF), capture := CaptureWindow(
            AppContext(conn, root, fs, settings, now=lambda: SAMPLE_AS_OF)))
        browse.model()
        opened = []
        for _ in range(3):
            clock = time.perf_counter()
            shown = off_today.view(browse.model(), p, SAMPLE_AS_OF, settings, current.stored(conn))
            dialog = OffTodayDialog(browse, shown, today_bulk.choices(day, range(5)), off_today.in_a_week(day, range(5)))
            dialog.show()
            app.processEvents()
            opened.append(time.perf_counter() - clock)
            assert len(shown.lines) == 1500
            dialog.close()
            dialog.deleteLater()
        took, plain = [], []
        remind = (day + timedelta(days=3)).isoformat()
        for _ in range(3):
            m = Model(conn)
            clock = time.perf_counter()
            edits.change_task(conn, root, fs, settings, made[0], SAMPLE_AS_OF, model=m, reminder=remind)
            plain.append(time.perf_counter() - clock)
            edits.change_task(conn, root, fs, settings, made[0], SAMPLE_AS_OF, reminder=None)
            m = Model(conn)
            shown = off_today.view(m, p, SAMPLE_AS_OF, settings, current.stored(conn))
            clock = time.perf_counter()
            out = off_today.apply(conn, root, fs, settings, shown, [today_bulk.Edit(made[0], dates={"reminder": remind})], [], "Removed", SAMPLE_AS_OF, m)
            took.append(time.perf_counter() - clock)
            off_today.undo(conn, root, fs, settings, out.undo, SAMPLE_AS_OF)
        browse.deleteLater()
        capture.deleteLater()
        app.processEvents()
    finally:
        conn.close()
    print(f"Off Today, 1,500 tasks under it: opened in {timings.duration(min(opened))}, OK {timings.duration(min(took))}, "
          f"an ordinary change to one of them {timings.duration(min(plain))}")
    assert min(opened) <= 1.0, timings.duration(min(opened))
    assert min(took) <= 0.5, timings.duration(min(took))
    assert min(took) <= 1.5 * min(plain), f"{timings.duration(min(took))} against {timings.duration(min(plain))}"


#: Release 5.314 (the design workspace's docs/mods/meeting-workspace-build-plan.md, section 6, Speed): with 70 follow-ups, an
#: Enter in the meeting workspace's Screen or a drop in its Group, what it redraws included; and Make tasks, no slower than
#: the Settle proposals window's Settle was at three years (release 5.308).
WORKSPACE_CHANGE_SECONDS = 0.05
WORKSPACE_MAKE_SECONDS = 11.0


def test_the_meeting_workspace_with_70_follow_ups_within_its_budgets(scale_root: Path, tmp_path: Path):
    """On a whole copy of the scale root, as Make tasks writes to it: Enter through 40 rows, 30 drops one at a time, then
    70 follow-ups made as 70 tasks. Timed alone (``-k workspace_with_70``)."""
    import json
    from statistics import median

    from test_meeting_steps import World, debrief
    from test_meeting_workspace_ui import CTRL, NEW, NOW, OUT, PROPOSALS, K, drop, kept, key

    from PySide6.QtWidgets import QApplication

    from docrepo.safe_fs import SafeFS
    from docrepo.ui import meeting_workspace
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.capture_window import CaptureWindow
    from docrepo.ui.context import AppContext

    app = QApplication.instance() or QApplication([])
    root, copilot = tmp_path / "DocRepoData", tmp_path / "Copilot"
    shutil.copytree(scale_root, root)
    copilot.mkdir()
    fs = SafeFS([root])
    conn = db.connect(fs, root)
    browse = capture = None
    try:
        w = World(conn, root, fs, copilot)
        w.meeting = debrief(w)
        data = json.loads(PROPOSALS)
        follow = [x for x in data["items"] if x["kind"] == "follow-up"]
        rest = [x for x in data["items"] if x["kind"] != "follow-up"]
        data["items"] = [dict(follow[n % len(follow)], id=f"A{n + 1}", text=f"{follow[n % len(follow)]['text']} ({n + 1})")
                         for n in range(70)] + rest
        kept(w, json.dumps(data))
        ctx = AppContext(conn, root, fs, w.settings, notify=lambda t, m: None, now=lambda: NOW)
        capture = CaptureWindow(ctx)
        browse = BrowseWindow(ctx, capture)
        browse.show_browse()
        win = meeting_workspace.open_workspace(browse, w.meeting)
        win.resize(1440, 860)
        app.processEvents()
        assert win.empty is None and len(win.screen_view.rows) >= 75

        def each(acts) -> list[float]:
            took = []
            for act in acts:
                clock = time.perf_counter()
                act()
                app.processEvents()
                took.append(time.perf_counter() - clock)
            return took

        for x in win.groups.follow_ups:
            win.approve(x, False)
        app.processEvents()
        enters = each([lambda: key(win, K.Key_Return)] * 40)
        assert sum(map(win.groups.approved, win.groups.follow_ups)) == 40
        for x in win.groups.follow_ups:
            win.approve(x, True)
        win.open_column(meeting_workspace.GROUP)
        for n in range(1, 31, 3):  # ten tasks of three
            win.move([f"A{n}", f"A{n + 1}", f"A{n + 2}"], NEW)
        app.processEvents()
        places = [b.id for b in win.groups.ws.blocks]
        drops = each([lambda n=n: drop(win, [f"A{31 + n}"], places[n % 10] if n % 3 else NEW) for n in range(30)])
        assert not [x for x in win.groups.loose() if 31 <= int(x[1:]) <= 60]
        drop(win, ["A31"], OUT)
        assert "A31" in win.groups.loose()
        win.ungroup()
        app.processEvents()
        clock = time.perf_counter()
        key(win, K.Key_Return, CTRL)
        make = time.perf_counter() - clock
        assert win.still() and len(win.made_lines()[2]) == 70
    finally:
        for x in (getattr(browse, "meeting_workspace", None), capture, browse):
            if x is not None:
                x.close()
                x.deleteLater()
        if browse is not None:
            browse.meetings_timer.stop()
        if capture is not None:
            capture._draft_timer.stop()
        app.processEvents()
        conn.close()
    said = (f"the meeting workspace with 70 follow-ups: an Enter {timings.duration(median(enters))} (the longest "
            f"{timings.duration(max(enters))}), a drop {timings.duration(median(drops))} (the longest {timings.duration(max(drops))}), "
            f"Make tasks {timings.duration(make)} for 70 tasks")
    print(said)
    assert median(enters) <= WORKSPACE_CHANGE_SECONDS and median(drops) <= WORKSPACE_CHANGE_SECONDS, said
    assert make <= WORKSPACE_MAKE_SECONDS, said


def _budget_params() -> list:
    return [pytest.param(b.key, id=b.key, marks=[pytest.mark.xfail(reason=MISSED[b.key], strict=False)] if b.key in MISSED else [])
            for b in timings.BUDGETS]


@pytest.mark.parametrize("key", _budget_params())
def test_budget(timed: dict[str, timings.Timing], key: str):
    """Decision 470: each operation within its budget on this computer. The message gives the time it took."""
    x = timed[key]
    assert x.within, f"{x.budget.name} took {timings.duration(x.seconds)}, over its budget of {timings.duration(x.budget.seconds)} ({x.note})"
