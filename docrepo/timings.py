"""How long DocRepo's everyday work takes on a data root, against its budgets (release 5.126, the cold-eyes plan's decisions
470 to 473). ``python -m docrepo timings`` runs it on any data root; ``tests/test_scale.py`` runs it on three years of made-up
work (``sample_scale``). Not to be confused with ``timing.py``, a template's ties.

It reads and changes nothing. What only reads (the model, the view counts, search, a task page, a task's preview on hover
since release 5.200, a notes page's tiles since release 5.245, the work window's Files since release 5.275, the task tree and the Timeline) is timed on docs.db opened read-only. What writes (saving a capture, a drop on a Today bin and a move on the
Priorities board since release 5.159, a state change since release 5.163, a page's save that makes its tiles' tasks since
release 5.245, the daily work and ``rebuild``) is timed on
a copy of docs.db in memory, with a stand-in for SafeFS that counts the files it would write and writes none, so a page is
still read from the data root to see whether it changed. What it prints, and keeps in ``System\\diagnostics``, is counts and
times only (decision 472): never a title, a name or a word of content.

Each budget is the data's part of the work, without Qt's drawing: the rows, the page's HTML and the chart's bars that the
browse tool then shows. The budgets are this computer's (decision 470); the corporate computer is taken as twice as slow.
"""
from __future__ import annotations

import gc
import logging
import os
import platform
import sqlite3
import statistics
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from docrepo import __version__, db
from docrepo.config import Settings
from docrepo.safe_fs import PathLike, SafeFS

log = logging.getLogger(__name__)

#: Where the output is kept, as the troubleshooting report's is.
REPORT_DIR = Path("System") / "diagnostics"
#: The words Search everything is timed with: plant words that most engineers' text holds.
DEFAULT_WORDS = "pump seal drawing"
#: How many made tiles a notes page is timed with (release 5.245, the design workspace's docs/mods/notes-tasks-plan.md,
#: decision 1100), and how many tiles to make its save makes.
PAGE_TILES = 50
SAVE_TILES = 5
#: The note saved on the busiest task, in the copy in memory only. Made up.
NOTE = "Timings check: a made-up note on the pump seal, saved to a copy of docs.db in memory and never kept."
#: The file Save's check of versions looks for (release 5.206), by a made-up name and hash. Made up.
VERSION_OF = "Seal flush plan rev B.xlsx"


@dataclass(frozen=True)
class Budget:
    key: str
    name: str
    seconds: float


#: Decision 470's budgets, on the personal computer.
BUDGETS = (
    Budget("model", "Loading the model", 0.3),
    Budget("counts", "The view counts", 0.3),
    Budget("search", "Search everything, three words", 0.3),
    # Release 5.172 (the glossaries plan's decision 809): the slowest key typed in the glossary lookup, on a made-up
    # glossary of 20,000 rows in four columns (``sample_scale.glossary_rows``), in a database of its own in memory. Since
    # release 5.215 (decision 932), over every glossary at once, with a made-up instrument list of 5,000 rows beside it.
    # Since release 5.239 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decision 1060), over 1,000 people
    # too, with a made-up 30,000-row tag list beside them only when named; and that list named first, on its own.
    Budget("lookup", "The glossary lookup, a key typed, over people and the glossaries searched by default (25,000 rows), "
                     "with a 30,000-row one beside them only when named", 0.05),
    Budget("lookup_named", "The glossary lookup, a key typed, in a 30,000-row glossary named first", 0.05),
    Budget("page", "A task page with 300 notes", 0.3),
    # Release 5.245 (the design workspace's docs/mods/notes-tasks-plan.md, decision 1100): the busiest task's notes page with
    # 50 made tiles more, its lines read and each tile's task drawn (``task_tile.tile``), as the notes editor asks, given
    # the browse tool's Model; and a save of that page that makes five tiles' tasks (``edits.make_tiles``, then
    # ``edits.save_page`` with their task lines), each handed the Model the step before handed back.
    Budget("tiles", "A notes page with 50 tiles", 0.3),
    Budget("tilesave", "A page's save that makes 5 tasks from its tiles", 1.0),
    # Release 5.200 (the design workspace's docs/mods/today-work-preview-plan.md, decision 885): a task's preview on hover,
    # its facts (``preview.facts``) on the task with the most captures, given the browse tool's Model as it is.
    Budget("preview", "A task's preview on hover, on the busiest task", 0.02),
    # Release 5.275 (the design workspace's docs/mods/file-navigation-plan.md, release B, decision 1318): the work window's
    # Files on the busiest task, its rows (``file_list.rows``, with the last uses) and their groups by type, newest first,
    # given the browse tool's Model as it is.
    Budget("filelist", "The work window's Files, on the busiest task", 0.25),
    # Release 5.140 (the notes consolidation plan's decision 609): the task page's budget, for its All notes and Meetings.
    Budget("allnotes", "All notes and Meetings on the busiest project", 0.3),
    # Release 5.266 (the design workspace's docs/mods/notes-tasks-plan.md, release K: decision 1100): what a project's notes
    # page reads to open with its Meetings heading and its Add a heading line, on the busiest project, given the browse
    # tool's Model and read afresh (``project_notes.forget``): its meetings (``project_notes.meetings``), the stock headings
    # its page lacks, and All notes' heading open, its newest ten rows.
    Budget("projectnotes", "A project's notes page with its Meetings heading, on the busiest project", 0.3),
    # Release 5.157 (the notes topics plan's decision 714): All notes By meeting and By topic read every day, not eight weeks.
    Budget("grouped", "All notes by meeting and by topic, every day, on the busiest project", 0.3),
    Budget("save", "Saving a capture on a task", 0.5),
    # Release 5.206 (the design workspace's docs/mods/workspace-files-plan.md, decision 915): Save's check for a file DocRepo
    # holds already, or a version of one, among the files of every task under the busiest task's projects, given the Model.
    Budget("versions", "Finding a file's versions at Save", 0.1),
    # Release 5.159 (the design workspace's docs/mods/bin-drop-speed-plan.md, decision 728): the data change and its page
    # writes, given the browse tool's Model as it is before the change.
    Budget("bin", "A drop on a Today bin", 0.5),
    Budget("board", "A move to another column of the Priorities board", 0.5),
    # Release 5.163 (the design workspace's docs/mods/one-read-plan.md, decision 748): a state change from a row's state menu,
    # its data change and its page writes, given the browse tool's Model as it is before the change.
    Budget("state", "A state change", 0.5),
    Budget("tree", "Refreshing the task tree", 0.5),
    # Release 5.221 (the design workspace's docs/mods/project-plan.md, decisions 988 and 989): Choose projects' hints, read
    # once as the mode opens (``project_lists.hints``), over every task, given the browse tool's Model. At most 300 ms (the
    # plan); 47 ms on its first run at three years (2026-12-02, with another build's tests running), so 100 ms.
    Budget("hints", "Choose projects' hints, over every task", 0.1),
    Budget("timeline", "The Timeline over 12 months", 1.0),
    Budget("daily", "The daily work", 10.0),
    Budget("rebuild", "rebuild", 120.0),
)
BUDGET = {b.key: b for b in BUDGETS}


@dataclass
class Timing:
    """One operation's time, in seconds, the median of ``runs``. ``note`` says how much it handled, in numbers only."""

    key: str
    seconds: float
    runs: int = 1
    note: str = ""

    @property
    def budget(self) -> Budget:
        return BUDGET[self.key]

    @property
    def within(self) -> bool:
        return self.seconds <= self.budget.seconds


class CountingFS(SafeFS):
    """SafeFS's checks with none of its writes: each write is checked and counted, then dropped. For timing what writes,
    against a copy of docs.db in memory, without changing the data root."""

    def __init__(self, roots: list[PathLike]) -> None:
        super().__init__(roots)
        self.writes = 0

    def _count(self, path: PathLike) -> Path:
        self.writes += 1
        return self.checked_path(path)

    def makedirs(self, path: PathLike) -> Path:
        return self.checked_path(path)

    def write_text(self, path: PathLike, text: str) -> Path:
        return self._count(path)

    def append_text(self, path: PathLike, text: str) -> Path:
        return self._count(path)

    def write_picture(self, path: PathLike, data: bytes) -> Path:
        return self._count(path)

    def write_copy(self, path: PathLike, data: bytes) -> Path:
        return self._count(path)

    def copy_file(self, src: PathLike, dst: PathLike) -> Path:
        return self._count(dst)

    def replace_file(self, src: PathLike, dst: PathLike) -> Path:
        return self._count(dst)

    def replace(self, src: PathLike, dst: PathLike) -> Path:
        return self._count(dst)

    def move(self, src: PathLike, dst: PathLike) -> Path:
        return self._count(dst)


class TimingsError(Exception):
    """The data root can't be timed: no docs.db, or one at another schema version."""


def open_read_only(data_root: Path) -> sqlite3.Connection:
    """docs.db, read-only, with rows by name as DocRepo reads them. TimingsError when it's missing or at another schema."""
    if not db.db_path(data_root).exists():
        raise TimingsError(f"{data_root} has no docs.db to time. Run: python -m docrepo init")
    conn = db.connect_read_only(data_root)
    conn.row_factory = sqlite3.Row
    version = db.schema_version(conn)
    if version != db.SCHEMA_VERSION:
        conn.close()
        raise TimingsError(f"docs.db is at schema {version} and this DocRepo reads schema {db.SCHEMA_VERSION}. "
                           "Start DocRepo once, so it brings docs.db up to date, then time it.")
    return conn


def copy_in_memory(conn: sqlite3.Connection) -> sqlite3.Connection:
    """A copy of a docs.db in memory, which what writes is timed on."""
    mem = sqlite3.connect(":memory:", isolation_level=None, factory=db.Connection)
    conn.backup(mem)
    mem.row_factory = sqlite3.Row
    mem.execute("PRAGMA foreign_keys = ON")
    db.track_changes(mem)  # a Model carried over between reads, as the app's own connection has (release 5.302)
    return mem


def busiest_task(model) -> tuple[str | None, int]:
    """The task with the most captures, and how many: the task page that's timed."""
    counts = Counter(c.task for c in model.captures.values() if c.task and c.task in model.tasks)
    if not counts:
        return None, 0
    task, n = counts.most_common(1)[0]
    return task, n


def busiest_project(model) -> tuple[str | None, int]:
    """The top-level task with the most live tasks under it, and how many: the All notes that's timed (release 5.140)."""
    best, most = None, -1
    for t in model.tasks.values():
        if t.discarded or model.parents_of(t.id):
            continue
        n = sum(1 for x in model.descendants_of(t.id) if x in model.tasks and not model.tasks[x].discarded)
        if n > most:
            best, most = t.id, n
    return best, max(most, 0)


def _clock(work: Callable[[], object], runs: int) -> tuple[float, object]:
    """The median time of ``runs`` runs of ``work``, and what the last returned.

    Release 5.236: the garbage is collected first, so the budget timed before doesn't pay its bill on this one's clock;
    and an operation timed more than once is run once untimed before, so it's timed warm (the files it reads in the
    computer's cache, its first-call setup done). The daily work and ``rebuild``, timed once, aren't run twice.
    """
    if runs > 1:
        work()
    gc.collect()
    times, out = [], None
    for _ in range(runs):
        start = time.perf_counter()
        out = work()
        times.append(time.perf_counter() - start)
    return statistics.median(times), out


def measure(data_root: Path, settings: Settings, now: datetime, words: str = DEFAULT_WORDS, runs: int = 3,
            keys: tuple[str, ...] | None = None) -> list[Timing]:
    """Time each budget's operation on a data root, ``runs`` times for the quick ones (the median counts, after one run
    untimed) and once for the daily work and ``rebuild``. ``keys`` times only those. The data root and its docs.db are left
    as they were."""
    from docrepo import capacity, meeting_rows, notes_page, search, timeline
    from docrepo.captures import read_content
    from docrepo.detail import PageState, Pages
    from docrepo.model import Model
    from docrepo.pages import write_pages
    from docrepo.save import CaptureDraft, save_capture
    from docrepo.views import TreeFilter, due_cell, markers, sort_tree, task_tree, view_counts, walk

    data_root = Path(os.path.abspath(data_root))  # SafeFS takes a full path
    wanted = set(keys or BUDGET)
    today = now.date()
    out: list[Timing] = []
    logging.disable(logging.INFO)  # a save's and a rebuild's lines would say what wasn't kept, and cost time of their own
    conn = open_read_only(data_root)
    try:
        model_time, m = _clock(lambda: Model(conn), runs)
        if "model" in wanted:
            out.append(Timing("model", model_time, runs, f"{len(m.tasks):,} tasks, {len(m.captures):,} captures"))
        if "counts" in wanted:
            t, counts = _clock(lambda: view_counts(m, today, settings.me), runs)
            out.append(Timing("counts", t, runs, f"{len(counts)} views"))
        if "search" in wanted:
            t, results = _clock(lambda: search.search(conn, m, words, today), runs)
            out.append(Timing("search", t, runs, f"{len(results):,} results"))
        if wanted & {"lookup", "lookup_named"}:  # one database for both (release 5.239), built once
            base = lookup_database()
            try:
                if "lookup" in wanted:
                    out.append(_lookup(runs, base, m.active_people()))
                if "lookup_named" in wanted:
                    out.append(_lookup_named(runs, base))
            finally:
                base[0].close()
        busiest, notes = busiest_task(m)
        if "page" in wanted and busiest:
            def page() -> int:
                pages = Pages(m, today, lambda cid: read_content(data_root, m.captures[cid]) or "" if cid in m.captures else "",
                              settings.me, conn, hints=False, reference_links=settings.reference_links)
                html = pages.task_page(busiest, PageState())
                return len(html) + len(notes_page.lines_of(m.pages.get(busiest, "")))
            t, _ = _clock(page, runs)
            out.append(Timing("page", t, runs, f"its task has {notes:,} captures"))
        if "tiles" in wanted and busiest:
            from docrepo import task_tile
            from docrepo.schedule import is_open

            shown = [t.id for t in m.tasks.values() if is_open(t) and not t.discarded][:PAGE_TILES]
            body = "\n".join([m.pages.get(busiest, ""), *(notes_page.task_line(m.task(x).title, x) for x in shown)])

            def tiles() -> int:
                lines = notes_page.lines_of(body)
                return len([task_tile.tile(m, x.ref, today) for x in lines if x.kind == "task" and x.ref in m.tasks])
            t, drawn = _clock(tiles, runs)
            out.append(Timing("tiles", t, runs, f"{drawn:,} tiles on a page of {len(notes_page.lines_of(body)):,} lines"))
        if "preview" in wanted and busiest:
            from docrepo import preview

            t, shown = _clock(lambda: preview.facts(m, busiest, today), runs)
            out.append(Timing("preview", t, runs, f"{len(shown.rows(today))} lines"))
        if "filelist" in wanted and busiest:
            from docrepo import file_list, pins

            def files() -> int:
                pages = Pages(m, today, lambda cid: read_content(data_root, m.captures[cid]) or "" if cid in m.captures else "",
                              settings.me, conn, hints=False, reference_links=settings.reference_links)
                found = file_list.rows(pages, busiest, False, pins.last_uses(conn))
                return sum(len(g.rows) for g in file_list.grouped(found, "type", "newest"))
            t, shown = _clock(files, runs)
            out.append(Timing("filelist", t, runs, f"{shown:,} files"))
        if "versions" in wanted and busiest:
            from docrepo import duplicates

            def versions() -> int:
                held = duplicates.held_files(m, busiest)
                duplicates.match(duplicates.Incoming(VERSION_OF, "0" * 64, 1), held, m)
                return len(held)
            t, held = _clock(versions, runs)
            out.append(Timing("versions", t, runs, f"{held:,} files under its projects"))
        project, under = busiest_project(m)
        if "allnotes" in wanted and project:
            def all_notes() -> int:
                # Drawn with only the notes since release 5.201 (decision 896), as All notes opens until the owner asks for more.
                pages = Pages(m, today, lambda cid: read_content(data_root, m.captures[cid]) or "" if cid in m.captures else "",
                              settings.me, conn, hints=False, reference_links=settings.reference_links, quiet=True)
                # Its own blocks under the soft edge, as a top-level task's workspace opens on it (release 5.202, decision 899).
                html, _an = pages.all_notes(project, PageState(notes_acting=project))
                rows = meeting_rows.rows(m, project)
                return len(html) + len(pages.meeting_rows_html(m.task(project), rows, PageState()) if rows else "")
            t, _ = _clock(all_notes, runs)
            out.append(Timing("allnotes", t, runs, f"{under:,} tasks under it"))
        if "projectnotes" in wanted and project:
            from docrepo import project_notes

            def project_page() -> int:
                project_notes.forget(m)
                found = project_notes.meetings(m, project, True)
                project_notes.missing_stock((m.pages.get(project, "") or "").split("\n"), settings)
                pages = Pages(m, today, lambda cid: read_content(data_root, m.captures[cid]) or "" if cid in m.captures else "",
                              settings.me, conn, hints=False, reference_links=settings.reference_links, quiet=True)
                pages.stock_headings = tuple(settings.stock())
                return len(found) + len(pages.meetings_heading(project, PageState(notes_meetings=True)))
            t, _ = _clock(project_page, runs)
            out.append(Timing("projectnotes", t, runs, f"{len(project_notes.meetings(m, project, True)):,} meetings, "
                                                       f"{under:,} tasks under it"))
        if "grouped" in wanted and project:
            out.append(_grouped(m, conn, data_root, settings, today, project, runs))
        if "tree" in wanted:
            def tree() -> int:
                mm = Model(conn)
                nodes = sort_tree(mm, task_tree(mm, TreeFilter()), "default", today)
                shown = 0
                for node in walk(nodes):
                    t = mm.task(node.id)
                    markers(mm, t)
                    due_cell(t, today)
                    shown += 1
                return shown
            t, rows = _clock(tree, runs)
            out.append(Timing("tree", t, runs, f"{rows:,} rows, the model read again"))
        if "hints" in wanted:
            from docrepo import project_lists

            t, found = _clock(lambda: project_lists.hints(m), runs)
            out.append(Timing("hints", t, runs, f"{len(found):,} tasks hinted, {len(m.project_ids()):,} projects"))
        if "timeline" in wanted:
            t, chart = _clock(lambda: timeline.build(m, today, timeline.default_start(today), 52), runs)
            out.append(Timing("timeline", t, runs, f"{len(chart.rows):,} rows"))

        if wanted & {"save", "tilesave", "bin", "board", "state", "daily", "rebuild"}:
            mem = copy_in_memory(conn)
            fs = CountingFS([data_root])
            try:
                if "save" in wanted and busiest:
                    def save() -> object:
                        return save_capture(mem, data_root, fs, settings, CaptureDraft(content=NOTE, task=busiest), now)
                    t, _ = _clock(save, runs)
                    out.append(Timing("save", t, runs, "a note, on the task with the most captures"))
                if wanted & {"bin", "board"}:
                    out += _priority_moves(mem, data_root, fs, now, runs, wanted)
                if "state" in wanted:
                    out += _state_change(mem, data_root, fs, settings, now, runs)
                if "tilesave" in wanted:
                    out += _tile_save(mem, data_root, fs, settings, now, runs)
                if "daily" in wanted:
                    def daily() -> int:
                        capacity.rebuild_all(mem, today, settings)
                        written = write_pages(Model(mem), data_root, fs, today, now)
                        if search.needs_rebuild(mem):
                            search.rebuild(mem, data_root)
                        return written
                    fs.writes = 0
                    t, written = _clock(daily, 1)
                    out.append(Timing("daily", t, 1, f"{written:,} pages would be written"))
                if "rebuild" in wanted:
                    from docrepo.cli import _rebuild

                    fs.writes = 0
                    t, (rows, pages) = _clock(lambda: _rebuild(mem, data_root, settings, fs, now), 1)
                    out.append(Timing("rebuild", t, 1, f"{rows:,} calendar rows, {pages:,} pages would be written"))
            finally:
                mem.close()
    finally:
        conn.close()
        logging.disable(logging.NOTSET)
    order = [b.key for b in BUDGETS]
    out.sort(key=lambda x: order.index(x.key))
    log.info("timings: %s", ", ".join(f"{x.key} {x.seconds * 1000:.0f} ms" for x in out))
    return out


#: What the lookup's budget types, key by key (decision 809): a tag as it's written, then without its hyphen, then words.
LOOKUP_TYPED = ("p", "p-", "p-2", "p-26", "p-267", "p267", "pump", "pump feed", "line 2 pump")


#: The lookup's budgets' glossary only when named (release 5.239, decision 1060): a made-up tag list, and its size.
NAMED, NAMED_ROWS = "Plant tags", 30_000
#: How many people the lookup's budget searches (decision 1060): the data root's active people, repeated with new IDs.
LOOKUP_PEOPLE = 1_000


def lookup_database() -> tuple[sqlite3.Connection, int, int, int]:
    """The lookup's budgets' database, in memory: a made-up equipment list of 20,000 rows and four columns; since release
    5.215 (decision 932) a made-up instrument list of 5,000 beside it, for every glossary at once; and since release 5.239
    (decision 1060) a made-up tag list of 30,000, ``NAMED``, searched only when named. Returns the connection and the three
    glossaries' IDs."""
    from docrepo import glossaries, sample_scale

    mem = db.connect_memory()
    at = datetime(2026, 11, 19)
    equipment = glossaries.create(mem, "Equipment", sample_scale.GLOSSARY_COLUMNS, 1, sample_scale.glossary_rows(), "made up", at)
    instruments = glossaries.create(mem, "Instruments", sample_scale.INSTRUMENT_COLUMNS, 0, sample_scale.instrument_rows(),
                                    "made up", at)
    plant = glossaries.create(mem, NAMED, sample_scale.GLOSSARY_COLUMNS, 1,
                              sample_scale.glossary_rows(NAMED_ROWS, seed=sample_scale.SEED + 2), "made up", at)
    return mem, equipment, instruments, plant


def _people(people) -> list:
    """``people`` repeated with new IDs to ``LOOKUP_PEOPLE`` (decision 1060), so a big People list is timed."""
    from dataclasses import replace

    base = list(people)
    if not base:
        return []
    return [replace(base[n % len(base)], id=f"{base[n % len(base)].id}-{n}") for n in range(LOOKUP_PEOPLE)]


def _lookup(runs: int, base: tuple[sqlite3.Connection, int, int, int], people=()) -> Timing:
    """The glossary lookup (release 5.172, decision 809): each of ``LOOKUP_TYPED`` looked up ``runs`` times, the slowest
    key's median counting. Since release 5.215 (decision 932) the keys are typed over every glossary at once, and since
    release 5.239 (decision 1060) through ``lookup.find``: over ``people`` (the data root's active people, repeated to
    1,000; their index built once, outside the timing, as the window builds it once each time it opens) and the glossaries searched by default, the
    made-up equipment list of 20,000 rows and instrument list of 5,000, with the tag list of 30,000 beside them only when
    named, in ``base``, ``lookup_database``'s database in memory. The note gives one glossary's slowest key too
    (``glossaries.lookup`` on the equipment list). The data root's own glossaries aren't read: the budget is the lookup's,
    on lists of that size."""
    from docrepo import glossaries, lookup

    mem, equipment, _instruments, plant = base
    g = glossaries.get(mem, equipment)
    assert g is not None
    listed = glossaries.by_recent(glossaries.all_glossaries(mem), [])
    named_only = [str(plant)]
    index = lookup.people_index(_people(people))
    searched = sum(x.rows for x in lookup.searched_by_default(listed, named_only))
    slowest, which, one = 0.0, "", 0.0
    for typed in LOOKUP_TYPED:
        t, _ = _clock(lambda typed=typed: lookup.find(mem, index, typed, listed, (), named_only), runs)
        if t >= slowest:
            slowest, which = t, typed
        t, _ = _clock(lambda typed=typed: glossaries.lookup(mem, g, typed), runs)
        one = max(one, t)
    return Timing("lookup", slowest, runs, f"{searched:,} rows in {len(listed) - len(named_only)} glossaries and {len(index):,} "
                                           f"people, {NAMED_ROWS:,} more only when named, {len(LOOKUP_TYPED)} keys, the "
                                           f"slowest {len(which)} characters; one glossary of {g.rows:,} rows {duration(one)}")


def _lookup_named(runs: int, base: tuple[sqlite3.Connection, int, int, int]) -> Timing:
    """The glossary lookup with a glossary named first (release 5.239, decision 1060): each of ``LOOKUP_TYPED`` typed after
    "Plant tags: ", in ``base``'s made-up tag list of 30,000 rows, searched alone (``lookup.find``), the slowest key's median
    counting."""
    from docrepo import glossaries, lookup

    mem, _equipment, _instruments, plant = base
    listed = glossaries.by_recent(glossaries.all_glossaries(mem), [])
    named_only = [str(plant)]
    slowest, which = 0.0, ""
    for typed in LOOKUP_TYPED:
        t, _ = _clock(lambda typed=typed: lookup.find(mem, (), f"{NAMED}: {typed}", listed, (), named_only), runs)
        if t >= slowest:
            slowest, which = t, typed
    return Timing("lookup_named", slowest, runs, f"{NAMED_ROWS:,} rows in one glossary named first, {len(LOOKUP_TYPED)} keys, "
                                                 f"the slowest {len(which)} characters")


def _grouped(m, conn: sqlite3.Connection, data_root: Path, settings: Settings, today, project: str, runs: int) -> Timing:
    """All notes By meeting and By topic on the busiest project, every day of it (release 5.157, decision 714): each timed
    on its own, the slower kept, as each is drawn when it's picked. The project's own blocks are under the soft edge, as the
    workspace opens on a top-level task's notes since release 5.202 (decisions 897 and 899), By topic unless kept otherwise."""
    from docrepo import topics
    from docrepo.captures import read_content
    from docrepo.detail import PageState, Pages

    def drawn(group: str) -> Callable[[], int]:
        def draw() -> int:
            pages = Pages(m, today, lambda cid: read_content(data_root, m.captures[cid]) or "" if cid in m.captures else "",
                          settings.me, conn, hints=False, reference_links=settings.reference_links, quiet=True)  # release 5.201
            return len(pages.grouped_notes(project, PageState(notes_group=group, notes_acting=project))[0])
        return draw
    by_meeting, _ = _clock(drawn("meeting"), runs)
    by_topic, _ = _clock(drawn("topic"), runs)
    g = topics.by_topic(m, project)
    blocks = sum(len(b) for _t, b in topics.band_blocks(m, project))
    note = (f"by meeting {duration(by_meeting)}, by topic {duration(by_topic)}; {blocks:,} blocks, "
            f"{sum(len(b.topics) for b in g.bands):,} topics")
    return Timing("grouped", max(by_meeting, by_topic), runs, note)


def _priority_moves(mem: sqlite3.Connection, data_root: Path, fs: CountingFS, now: datetime, runs: int,
                    wanted: set[str]) -> list[Timing]:
    """A drop on a Today bin and a move to another column of the Priorities board (release 5.159, decision 728), each to a
    band other than its own on every run, on the copy in memory: the data change and its page writes. The drop is given the
    Model from before it, as the browse tool hands it its own, and the next run the one it read after. Both move the Today
    task with the most captures; with no task on Today, the open task with the most captures is put there, in the copy."""
    from docrepo import agenda, edits
    from docrepo.model import TODAY, TODAY_BANDS, Model
    from docrepo.pages import pages_touched
    from docrepo.schedule import is_open

    m = Model(mem)
    caps = Counter(c.task for c in m.captures.values() if c.task)
    if not any(a.subject in m.tasks for a in m.today_items()):
        open_ = [t for t in m.tasks.values() if is_open(t) and not t.discarded]
        if not open_:
            return []
        busiest = max(open_, key=lambda t: (caps[t.id], t.id))
        agenda.add_item(mem, subject=busiest.id, target=TODAY, note="", added=f"{now:%Y-%m-%d %H:%M:%S}", added_by="Timings")
        m = Model(mem)
    item = max((a for a in m.today_items() if a.subject in m.tasks), key=lambda a: (caps[a.subject], -a.id))
    task = item.subject or ""
    note = f"its task has {caps[task]:,} captures; {len(pages_touched(m, [task])):,} task pages and Contents.md"
    out: list[Timing] = []

    def other(n: int) -> str:
        own = mem.execute("SELECT priority FROM tasks WHERE id = ?", (task,)).fetchone()[0] or ""
        return [b for b in TODAY_BANDS if b != own][n % (len(TODAY_BANDS) - 1)]

    if "bin" in wanted:
        held, n = [m], [0]

        def drop() -> object:
            done = edits.today_bin(mem, data_root, fs, item.id, other(n[0]), now, held[0])
            held[0], n[0] = done.model or Model(mem), n[0] + 1
            return done
        t, _ = _clock(drop, runs)
        out.append(Timing("bin", t, runs, note))
    if "board" in wanted:
        k = [0]

        def move() -> object:
            k[0] += 1
            return edits.set_priority(mem, data_root, fs, task, other(k[0]), None, now)
        t, _ = _clock(move, runs)
        out.append(Timing("board", t, runs, note))
    return out


def _state_change(mem: sqlite3.Connection, data_root: Path, fs: CountingFS, settings: Settings, now: datetime, runs: int) -> list[Timing]:
    """A state change from a row's state menu (release 5.163, decision 748), on the copy in memory: the open task with the
    most captures to Parked and back on alternate runs, through ``edits.set_states``, the data change and its page writes.
    It's given the Model from before it, as the browse tool hands it its own, and the next run the one it read after."""
    from docrepo import edits
    from docrepo.model import Model
    from docrepo.pages import pages_touched
    from docrepo.schedule import is_open

    m = Model(mem)
    caps = Counter(c.task for c in m.captures.values() if c.task)
    open_ = [t for t in m.tasks.values() if is_open(t)]
    if not open_:
        return []
    task = max(open_, key=lambda t: (caps[t.id], t.id))
    was = task.state
    held, n = [m], [0]

    def change() -> object:
        done = edits.set_states(mem, data_root, fs, settings, {task.id: "Parked" if n[0] % 2 == 0 else was}, now, held[0])
        held[0], n[0] = done.model or Model(mem), n[0] + 1
        return done
    t, _ = _clock(change, runs)
    note = f"its task has {caps[task.id]:,} captures; {len(pages_touched(m, [task.id])):,} task pages and Contents.md"
    return [Timing("state", t, runs, note)]


def _tile_save(mem: sqlite3.Connection, data_root: Path, fs: CountingFS, settings: Settings, now: datetime, runs: int) -> list[Timing]:
    """A notes page's save that makes its tiles' tasks (release 5.245, decision 1100), on the copy in memory: five tiles to
    make on the page of the task with the most captures made under it (``edits.make_tiles``), then the page saved with
    their task lines (``edits.save_page``), each handed the Model the step before handed back, as the browse tool does; the
    next run five more. The tiles' names are made up, numbered."""
    from docrepo import edits, notes_page
    from docrepo.model import Model

    m = Model(mem)
    task, notes = busiest_task(m)
    if not task:
        return []
    held, n = [m], [0]

    def make_and_save() -> object:
        n[0] += 1
        names = [f"Timings tile {n[0]}.{i}" for i in range(1, SAVE_TILES + 1)]
        made = edits.make_tiles(mem, data_root, fs, settings, task, [(x, None) for x in names], now, held[0])
        body = "\n".join([held[0].pages.get(task, ""), *(notes_page.task_line(x, t) for x, t in zip(names, made.undo, strict=True))])
        saved = edits.save_page(mem, data_root, fs, task, body, now, made.model)
        held[0] = saved.model or Model(mem)
        return saved
    t, _ = _clock(make_and_save, runs)
    return [Timing("tilesave", t, runs, f"its task has {notes:,} captures")]


def counts(data_root: Path) -> list[tuple[str, str]]:
    """How much the data root holds, in numbers only."""
    conn = open_read_only(data_root)
    try:
        def n(sql: str) -> int:
            return conn.execute(sql).fetchone()[0]

        rows = [
            ("Tasks", n("SELECT count(*) FROM tasks")),
            ("Top-level tasks", n("SELECT count(*) FROM tasks WHERE id NOT IN (SELECT child FROM task_parents)")),
            ("Open tasks", n("SELECT count(*) FROM tasks WHERE state IN ('Not started', 'In progress')")),
            ("Captures", n("SELECT count(*) FROM captures")),
            ("Emails in captures", n("SELECT count(*) FROM capture_emails")),
            ("Documents", n("SELECT count(*) FROM documents")),
            ("Status-log rows", n("SELECT count(*) FROM status_log")),
            ("Agenda items", n("SELECT count(*) FROM agenda_items")),
            ("Tagged labels", n("SELECT count(*) FROM tagged_labels")),
            ("Tagged label mentions", n("SELECT count(*) FROM tagged_mentions")),
            ("People", n("SELECT count(*) FROM people")),
            ("Notes pages", n("SELECT count(*) FROM task_pages")),
            ("Items in the search index", n("SELECT count(*) FROM search_text")),
        ]
        text = n("SELECT coalesce(sum(length(CAST(body AS BLOB))), 0) FROM search_text WHERE kind = 'document'")
    finally:
        conn.close()
    out = [(name, f"{value:,}") for name, value in rows]
    out.append(("Documents' text in the search index", megabytes(text)))
    out.append(("docs.db", megabytes(os.path.getsize(db.db_path(data_root)))))
    return out


def megabytes(size: int) -> str:
    return f"{size / 1_000_000:,.1f} MB"


def duration(seconds: float) -> str:
    """A time as the budgets give one: "212 ms", "1.4 s"."""
    return f"{seconds * 1000:,.0f} ms" if seconds < 1 else f"{seconds:,.1f} s"


def verdict(x: Timing) -> str:
    """Within the budget, within twice it (the corporate computer's), or over both."""
    if x.within:
        return "Within"
    return "Within twice" if x.seconds <= 2 * x.budget.seconds else "Over"


def report(data_root: Path, timings: list[Timing], now: datetime, data_counts: list[tuple[str, str]]) -> str:
    """The output, as Markdown: what was timed with, how much the data root holds, and each time against its budget."""
    lines = [
        f"# DocRepo timings, {now:%Y-%m-%d %H:%M}",
        "",
        f"DocRepo {__version__}, schema {db.SCHEMA_VERSION}, Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, "
        f"{platform.system()} {platform.release()}, {os.cpu_count()} processors.",
        "Counts and times only: no titles, names or words of content. docs.db was read, and copied into memory to time what "
        "writes; nothing in the data root was changed.",
        "",
        "## What the data root holds",
        "",
        "| What | How many |",
        "|---|---|",
        *(f"| {name} | {value} |" for name, value in data_counts),
        "",
        "## Times",
        "",
        "The budgets are the personal computer's; the corporate computer is taken as twice as slow, so its budget is the "
        "second column. A quick operation's time is the median of its runs.",
        "",
        "| Operation | Time | Budget | Twice the budget | | Runs | What it handled |",
        "|---|---|---|---|---|---|---|",
        *(f"| {x.budget.name} | {duration(x.seconds)} | {duration(x.budget.seconds)} | {duration(2 * x.budget.seconds)} | "
          f"{verdict(x)} | {x.runs} | {x.note} |" for x in timings),
        "",
    ]
    return "\n".join(lines)


def save_report(fs: SafeFS, data_root: Path, text: str, now: datetime, prefix: str = "timings") -> Path:
    """Keep the output as System\\diagnostics\\timings YYYY-MM-DD HHMM.md, never over an earlier one."""
    folder = data_root / REPORT_DIR
    name = f"{prefix} {now:%Y-%m-%d %H%M}"  # ``prefix``: another command's report, as appbar-try's (release 5.178)
    path, n = folder / f"{name}.md", 2
    while path.exists():
        path, n = folder / f"{name} ({n}).md", n + 1
    return fs.write_text(path, text)
