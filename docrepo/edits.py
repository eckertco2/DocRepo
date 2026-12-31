"""Changes made in the browse tool: filing a capture, fixing one, clearing a reminder, closing an agenda item, editing a
task and its notes page.

Each change happens in one database transaction, then its files are written:
the capture's capture.md, any saved files, the search index and the generated
pages. A file that fails never undoes the change; it's reported and logged.

A capture's capture.md is written once and then only ever filed (the hard rules, since release 5.25): its title
and summary can be fixed in docs.db, and its words on its tasks' notes pages.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import (activity, agenda, bulk, captures, current, file_notes, markup, notes_page, page_lines, people, priorities, quick, repeats, search, tasks,
                     urgency, views, waits, whatif)
from docrepo.config import Settings
from docrepo.dates import long_date, stamp, to_date, workday_numbers
from docrepo.db import get_state, set_state, transaction
from docrepo.lists import day_began, day_picked, due_for_today, due_gone, key_dates_come, reminders_due
from docrepo.model import DUE_BY, TODAY, TODAY_BAND_NAMES, TODAY_BANDS, AgendaItem, Model, Task, is_person, place_key
from docrepo.pages import write_pages, write_task_page
from docrepo.safe_fs import SafeFS
from docrepo.kinds import is_project, is_work
from docrepo.schedule import due_of, start_of
from docrepo.stories import Stories

if TYPE_CHECKING:
    from docrepo.tile_fields import Fields

log = logging.getLogger(__name__)

#: Where browse tool changes come from, in the status log.
BROWSE = "Browse tool"


class EditError(ValueError):
    """A change the browse tool can't make as asked."""


@dataclass
class Outcome:
    """What a change did, for the browse tool to say. ``problems`` lists files that couldn't be written."""

    message: str
    problems: list[str] = field(default_factory=list)
    moved: str = ""  # release 5.50: what moved with it, in words
    #: The Model read once the change and its writes were done (release 5.159, decision 730), for the browse tool to keep
    #: as the shared one (``AppContext.keep``) rather than read docs.db again. None when the change didn't read one, or
    #: read it inside a transaction (release 5.163), as what's read there could still be rolled back.
    model: Model | None = None
    #: What Undo needs to put the change back, where it has one (release 5.176: a bin's drop, ``BinUndo``).
    undo: object | None = None


def read_now(conn: sqlite3.Connection) -> tuple[int, int, int]:
    """docs.db's state as a Model's ``read_at`` keeps it: this connection, its changes and others'."""
    return id(conn), conn.total_changes, conn.execute("PRAGMA data_version").fetchone()[0]


def model_now(conn: sqlite3.Connection, model: Model | None) -> Model:
    """The Model as docs.db is now, for a change to read before it writes (release 5.163, the design workspace's
    ``docs/mods/one-read-plan.md``, decision 746): ``model``, the browse tool's shared one, when it was read on this
    connection outside a transaction with nothing written since; otherwise docs.db is read here, so a Model handed in that
    may be stale is never used."""
    if model is not None and model.read_at is not None and model.read_at == read_now(conn):
        return model
    return Model(conn)


def still(conn: sqlite3.Connection, mark: tuple[int, int, int]) -> bool:
    """Whether docs.db is still as it was when ``mark`` (``read_now``) was taken (release 5.303, the design workspace's
    ``docs/mods/speed-plan.md``, decision 1485): nothing written on this connection since, nor by another one, so a Model
    read then is a whole read now, inside a transaction or not."""
    return read_now(conn) == mark


def brought_up(model: Model, conn: sqlite3.Connection, pages: bool = False) -> Model:
    """``model`` as a whole read would give it after writes that touched only the search index, the tagged labels and, with
    ``pages``, the notes pages' text as a capture's block adds it (release 5.303, decision 1485): its tagged labels read
    again (two small queries, their mentions read lazily as ever), with ``pages`` every page's text read again in the
    order a Model reads them, and docs.db's state now (``read_at``). A copy, without anything ``memo`` kept, which could
    hold what changed; ``model`` stays as it was. A page edit by the owner (``page_edits``) isn't read: a block added by
    ``notes_page.add_capture`` isn't the owner's."""
    from copy import copy

    from docrepo import tagged

    after = copy(model)
    after.__dict__.pop("_memo", None)
    if pages:
        after.pages = {r["task"]: r["body"] for r in conn.execute("SELECT task, body FROM task_pages")}
    after.tagged = tagged.load(conn)
    after.read_at = None if conn.in_transaction else read_now(conn)
    return after


def hand_back(out: Outcome, after: Model) -> Model:
    """Put the Model read after a change's writes in its outcome, for the browse tool to keep (release 5.163, decision
    747), unless it was read inside a transaction (its ``read_at`` is None). Returns it."""
    out.model = after if after.read_at is not None else None
    return after


def write_all_pages(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, at: datetime, problems: list[str],
                    changed: Collection[str] = (), before: Model | None = None) -> None:
    """Write every generated page. ``changed`` (release 5.324): the tasks discarded, brought back, or whose notes pages
    changed, so the cards of the files their notes link to are written too, ``before`` the change as well as after it: a
    whole write leaves the cards that are there alone."""
    try:
        after = Model(conn)
        write_pages(after, data_root, fs, at.date(), at, also_cards=file_notes.linked_from([before, after], changed))
    except OSError as e:
        problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")


def write_touched_pages(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, at: datetime, problems: list[str],
                        task_ids: Collection[str], before: Model | None, after: Model | None = None,
                        today: bool = False, alone: Collection[str] = ()) -> Model:
    """Write only the pages a change to these tasks can reach (release 5.90): ``pages.pages_touched`` of them, in the
    Model from before the change and after it, and Contents.md. ``before`` is None for a change that takes no link away,
    such as a priority (release 5.159): what it reaches is then the same before and after. Returns the Model read after
    the change: ``after`` when the caller has it as docs.db is now (release 5.303), else read here.

    Since release 5.305 (decision 1487) of the pages every write makes only those the change can reach are made
    (``pages.Reach``): ``Views\\Projects.md`` when a task it reaches is a project, and with ``today`` (a change to Today
    alone, which the Today edits say) none that can't show Today. ``alone`` (release 5.342): tasks of which only their place on
    Today and their Reminder changed, which no page but their own and those of the tasks above can show: a project with
    1,500 tasks under it leaves theirs be."""
    from docrepo.pages import pages_touched, reach_of

    after = after if after is not None else Model(conn)
    try:
        touched = pages_touched(after, task_ids) | (pages_touched(before, task_ids) if before is not None else set())
        touched |= {x for t in alone if t in after.tasks for x in (t, *after.ancestors_of(t))}
        write_pages(after, data_root, fs, at.date(), at, touched, reach=reach_of(touched, after, before, today_only=today),
                    also_cards=file_notes.linked_from([before], [*task_ids, *alone]))
    except OSError as e:
        problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")
    return after


# ---- the notes page (release 5.25) ----
def stories_for(conn: sqlite3.Connection, data_root: Path, at: datetime, model: Model | None = None,
                settings: Settings | None = None) -> tuple[Model, Stories]:
    """The model and its Stories, reading captures' words from the data root, with its Settings (release 5.150: a
    capture's block names its reference fields' operators in its change lines)."""
    model = model or Model(conn)
    stories = Stories(model, at.date(), lambda cid: captures.read_content(data_root, model.captures[cid]) or "")
    stories.settings = settings or page_lines.settings_of(data_root)
    return model, stories


def add_to_pages(conn: sqlite3.Connection, data_root: Path, at: datetime, added: list[tuple[str, str | None]], problems: list[str],
                 tasks_: list[str] | None = None, settings: Settings | None = None, model: Model | None = None) -> list[str]:
    """Put each capture's block on its tasks' notes pages (or ``tasks_``), given as (capture, its typed text, or None to
    read it), and index the pages for search. A page that can't be changed is a problem, not a failed change: the
    capture is kept, and its task page's Captures tab offers to add it again. Returns the tasks whose pages changed.
    ``model``: docs.db as it is now, when the caller has it (release 5.303, decision 1485), so it isn't read here; the
    pages are then indexed from it with their new text, the only thing the blocks changed that the index reads."""
    changed: list[str] = []
    given = model is not None
    try:
        model, stories = stories_for(conn, data_root, at, model=model, settings=settings)
        for capture_id, typed in added:
            if capture_id in model.captures:
                changed += notes_page.add_capture(conn, model, stories, capture_id, at, typed, tasks_)
        search.index_pages(conn, changed, _with_pages(model, conn, changed) if given and changed else None)
    except (sqlite3.Error, OSError, KeyError) as e:
        problems.append(f"The notes pages weren't all updated ({type(e).__name__}).")
    return changed


def _with_pages(model: Model, conn: sqlite3.Connection, task_ids: Iterable[str]) -> Model:
    """For the search index alone (release 5.303): ``model`` with these tasks' notes pages as docs.db has them now, a copy
    for ``search.index_pages``, which reads only each page's text and its task's title."""
    from copy import copy

    out = copy(model)
    out.__dict__.pop("_memo", None)
    out.pages = {**model.pages, **{t: notes_page.get(conn, t) for t in dict.fromkeys(task_ids)}}
    return out


def add_note(conn: sqlite3.Connection, task_id: str, typed: str, formatted: bool, at: datetime,
             made: Sequence[tuple] = (), said: page_lines.Said | None = None, model: Model | None = None) -> list[str]:
    """A note from the capture window on its task's page, as no capture (release 5.69, the notes workspace plan's
    decisions 341 and 345): under the page's headings with the same words as its own, or under the day's heading
    (``notes_page.place_note``). It's the owner's own edit, so the day's version counts in Activity's Notes edited, and
    the page is indexed for search. ``typed`` is the text as capture.md would keep it. ``made`` is each task its items
    made, with the item's text as its capture keeps it, and whether that's markup: on the page each is one task line (release
    5.83, R4b; since release 5.150 each item read as its own capture is, so a plain item in formatted notes is found too). ``said``
    is what the save's items did: each line whose operators did what they say is a change line (release 5.150,
    ``page_lines``). It joins the caller's transaction, so a save that fails keeps nothing and the window keeps the text.
    Returns the headings it went under.

    ``model`` (release 5.303, decision 1485): the caller's Model, used only when it's docs.db as it is now (``model_now``);
    docs.db is read once at most here, where it was read three times."""
    now: list[Model] = []

    def current_model() -> Model:  # nothing is written between the reads it replaces, so one serves them all
        if not now:
            now.append(model_now(conn, model))
        return now[0]

    rewrite = page_lines.said_rewrite(said, task_id, current_model()) if said is not None else None
    lines = notes_page.note_markup(typed, formatted, own=task_id, rewrite=rewrite)
    if made and lines:
        lines = notes_page.task_lines(lines, [(x[0], notes_page.note_markup(x[1], x[2] if len(x) > 2 else formatted, "", task_id)) for x in made],
                                      current_model(), at.date())
    if not lines:
        return []
    with transaction(conn):
        page, under = notes_page.place_note(notes_page.get(conn, task_id), lines, at.date())
        notes_page.put(conn, task_id, page, at, by_owner=True)
        search.index_pages(conn, [task_id], _with_pages(now[0], conn, [task_id]) if now else None)
    return under


def save_page(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, body: str, at: datetime,
              model: Model | None = None) -> Outcome:
    """The owner's edit of a task's notes page, saved as they type (decision 103): docs.db, the day's version, the
    search index and the task's Task.md. Nothing goes into the status log (decision 90).

    Since release 5.245 (the design workspace's ``docs/mods/notes-tasks-plan.md``, T8) docs.db is read once at most:
    ``model``, the browse tool's, when it's docs.db as it is (``model_now``), and after the save the same Model with the
    page brought up to date (``model_after``), handed back for the browse tool to keep. It read every table four times,
    about 4 s on the three-year root's busiest page."""
    before = model_now(conn, model)
    if task_id not in before.tasks:
        raise EditError(f"There's no task {task_id}.")
    out = Outcome("")
    if not notes_page.put(conn, task_id, body, at, by_owner=True):
        return out
    after = model_after(before, conn, pages={task_id: body}, at=at)
    search.index_pages(conn, [task_id], after)
    if sync_descriptions(conn, data_root, task_id, body, after):
        after = Model(conn)  # a document's description changed: read again, as that's rare
    try:
        unlinked = file_notes.linked_in(before.pages.get(task_id) or "") - file_notes.linked_in(body)
        write_task_page(after, data_root, fs, task_id, at.date(), at, sorted(unlinked))
    except OSError as e:
        out.problems.append(f"Task.md wasn't updated ({type(e).__name__}).")
    hand_back(out, model_after(after, conn))  # the index's writes since: its tagged labels and its state as it is now
    return out


def model_after(before: Model, conn: sqlite3.Connection, *, pages: dict[str, str] | None = None, new_tasks: Sequence[str] = (),
                at: datetime | None = None, fielded: bool = False) -> Model:
    """``before`` brought up to date for a change that only wrote these (release 5.245, the notes plan's T8: "the model is
    brought up to date for the new tasks only, not rebuilt"): notes ``pages`` saved by the owner at ``at``, and
    ``new_tasks`` just made, with their parents. A copy: ``before`` stays as it was. Its tagged labels are read again from
    docs.db (two small queries; their mentions when asked, as ever), and it's docs.db's state as it is now (``read_at``),
    so the browse tool can keep it. Every other table is as ``before`` read it, which is right only when nothing else
    changed. ``fielded`` (release 5.248): the new tasks' tiles had fields, so their agenda items (Today, an agenda) and
    key dates are read too."""
    from copy import copy

    from docrepo import tagged
    from docrepo.model import load_tasks

    after = copy(before)
    after.__dict__.pop("_memo", None)  # what was worked out from ``before`` (``Model.memo``) isn't this one's (release 5.305)
    if pages:
        after.pages = {**before.pages, **pages}
        if at is not None:
            day, when = at.date().isoformat(), stamp(at)
            kept = [e for e in before.page_edits if not (e[0] in pages and e[1] == day)]
            after.page_edits = sorted([*kept, *((t, day, when) for t in pages)], key=lambda e: (e[1], e[0]))
    if new_tasks:
        made = list(dict.fromkeys(new_tasks))
        after.tasks = {**before.tasks, **load_tasks(conn, made)}
        marks = ",".join("?" * len(made))
        links = [(r["child"], r["parent"]) for r in conn.execute(
            f"SELECT child, parent FROM task_parents WHERE child IN ({marks}) ORDER BY id", made)]  # noqa: S608 - only placeholders
        after.links = [*before.links, *links]
        parents, children = dict(before._parents), dict(before._children)
        for child, parent in links:
            parents[child] = [*parents.get(child, []), parent]
            children[parent] = [*children.get(parent, []), child]
        after._parents, after._children = parents, children
        after._project_ids, after._projects_of = None, {}
        if fielded:  # their agenda items and key dates, as Model reads them (release 5.248)
            from docrepo.model import AgendaItem, KeyDate

            rows = conn.execute(f"SELECT * FROM agenda_items WHERE subject IN ({marks}) ORDER BY id", made).fetchall()  # noqa: S608 - only placeholders
            if rows:
                after.agenda = [*before.agenda, *(AgendaItem(**{k: r[k] for k in r.keys()}) for r in rows)]
                after._status_by_task, after._agenda_by_subject, after._agenda_adders = None, None, None
            dates = conn.execute(f"SELECT * FROM task_dates WHERE task IN ({marks}) ORDER BY task, pos, id", made).fetchall()  # noqa: S608 - only placeholders
            if dates:
                after.key_dates = dict(before.key_dates)
                for r in dates:
                    after.key_dates[r["task"]] = [*after.key_dates.get(r["task"], []),
                                                  KeyDate(r["id"], r["task"], r["start_day"], r["end_day"], r["description"],
                                                          bool(r["plant"]), bool(r["deadline"]), r["done"], r["pos"])]
    after.tagged = tagged.load(conn)
    after.read_at = None if conn.in_transaction else read_now(conn)
    return after


# ---- tiles you type (release 5.245, the design workspace's docs/mods/notes-tasks-plan.md, release A) ----
#: Where a task a page's tile made came from, as its record's Created says.
TILE_VIA = "Notes page"


def _person_named(model: Model, name: str) -> str | None:
    """The person a tile's line names (its lead, or a person agenda), by name or alias; None when there's no such person."""
    low = name.lower()
    return next((p.id for p in model.people.values() if low in (n.lower() for n in (p.name, *p.aliases))), None)


def make_with_fields(conn: sqlite3.Connection, settings: Settings, model: Model, title: str, fields: Fields | None, at: datetime, via: str,
                     parents: Sequence[str], problems: list[str] | None = None, **kind: bool) -> tuple[str, bool]:
    """One task made with a tile's fields (``tile_fields.Fields``): its assignees and lead, Due, Start, Urgent and labels, a
    label not on the list added, then Today and its agendas as agenda items, and its key dates. The one way a page's tile
    (decision 1088) and an item the capture window makes above the home (release 5.337, decision 1685) are made. ``via``
    is what made it, on its record and its items; ``kind``: ``kinds.making_values``' flags. Joins the caller's
    transaction. An agenda that isn't there any more, or that only the capture window's own save makes (an Outlook event), is left
    out and said in ``problems``. Returns the new task, and whether a label was added."""
    from docrepo import tile_fields

    sets = tile_fields.making(fields, at.date()) if fields else None
    values = dict(sets.values) if sets else {}
    if sets and sets.lead_name and "leads" not in values:  # a lead read off a line by name
        lead = _person_named(model, sets.lead_name)
        if lead:
            values["leads"] = [lead]
    labelled = False
    for label in values.get("labels", ()):
        if conn.execute("SELECT 1 FROM labels WHERE name = ?", (label,)).fetchone() is None:
            people.add_label(conn, label)
            labelled = True
    task_id = tasks.create_task(conn, settings, title=title, at=at, created_by=via, parents=parents, **values, **kind)
    if sets is None:
        return task_id, labelled
    targets = list(sets.agendas)
    for name in sets.agenda_names:  # a person agenda read off a line by name
        pid = _person_named(model, name)
        if pid and pid not in targets:
            targets.append(pid)
    for target in targets:
        if target == TODAY or target in model.people or target in model.tasks:
            agenda.add_item(conn, subject=task_id, target=target, note="", added=stamp(at), added_by=via)
        elif problems is not None:
            words = next((p.words for p in fields.of("agenda") if p.ref == target and p.words), target)
            problems.append(f"{title} wasn't put on the agenda of {words}: there's no person, meeting or task by it here.")
    if sets.key_dates:
        tasks.add_key_dates(conn, task_id, [tasks.KeyDateRow(kd.start, kd.end, kd.description, kd.plant, kd.deadline)
                                            for kd in sets.key_dates], at=at, via=via)
    return task_id, labelled


def make_tiles(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, page_task: str,
               tiles: Sequence[tuple], at: datetime, model: Model | None = None) -> Outcome:
    """The tasks of a page's tiles to make (decision 1086), made at the page's save once the caret has left them: each a
    (name, parent), its parent a made tile's task, the number of a tile before it in ``tiles`` (a tile under a tile is its
    subtask, decision 1085), or None for the page's own task, or, on a meeting's page, its home task (decision 610: the
    meeting keeps the tile, its follow-ups go under the home). A parent that's gone or discarded is the home too.

    Since release 5.248 (the notes plan's release B, decision 1088) a tile may come with its fields as a third part
    (``tile_fields.Fields``), which its making sets, as Save sets an item's: its assignees and lead, Due, Start, Urgent and
    labels (a new label made), then Today and its agendas as agenda items, and its key dates.

    A name that links to a file comes with its markup as a fourth part (release 5.324): the title is its words, and the
    line, its link kept, starts the new task's notes, so the note still counts as one about the file. What's listed under
    the tile stays on the page it's on.

    Made in one transaction, then the pages they reach written; the Model isn't read again but brought up to date for the
    new tasks (``model_after``, T8; with their agenda items and key dates when they had fields), or read again when a tile
    made a new label. The outcome's ``undo`` is the new tasks, in the order made, for ``unmake_tiles``, which takes a
    tile's Today and agenda items off first."""
    from docrepo.pages import pages_touched
    from docrepo.save import meeting_home

    before = model_now(conn, model)
    page = before.tasks.get(page_task)
    if page is None or page.discarded:
        raise EditError(f"There's no task {page_task} to make tasks under.")
    home = meeting_home(conn, page_task)
    made: list[str] = []
    problems: list[str] = []
    linked: dict[str, str] = {}  # the new tasks whose name links to a file, and their notes page
    fielded = labelled = False
    with transaction(conn):
        for name, parent, *rest in tiles:
            title = " ".join(name.split())
            if not title:
                raise EditError("A tile with no name makes no task.")
            if isinstance(parent, int) and 0 <= parent < len(made):
                under = made[parent]
            elif isinstance(parent, str) and parent in before.tasks and not before.tasks[parent].discarded:
                under = parent
            else:
                under = home
            fields = rest[0] if rest and rest[0] else None
            task_id, new_label = make_with_fields(conn, settings, before, title, fields, at, TILE_VIA, [under], problems)
            labelled = labelled or new_label
            fielded = fielded or fields is not None
            made.append(task_id)
            if len(rest) > 1 and markup.has_file_links(rest[1]):
                linked[task_id], _ = notes_page.place_note(notes_page.get(conn, task_id), [notes_page.text_line(rest[1])], at.date())
                notes_page.put(conn, task_id, linked[task_id], at)
    # A new label is read again with the whole Model; otherwise the new tasks are brought in, with their agenda items and
    # key dates when their tiles had fields (release 5.248), and docs.db isn't read again.
    after = Model(conn) if labelled else model_after(before, conn, pages=linked, new_tasks=made, fielded=fielded)
    if linked:
        search.index_pages(conn, list(linked), after)
        after = model_after(after, conn)  # the index's writes since
    first = after.tasks[made[0]].title if made else ""
    out = Outcome(f"{first} is now a task" if len(made) == 1 else f"{len(made)} tasks made", undo=made)
    out.problems += problems
    try:
        write_pages(after, data_root, fs, at.date(), at, pages_touched(after, made))
    except OSError as e:
        out.problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")
    hand_back(out, after)
    log.info("tiles made on %s's page: %s", page_task, ", ".join(made))
    return out


def unmake_tiles(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, page_task: str, task_ids: Sequence[str],
                 at: datetime, model: Model | None = None) -> Outcome:
    """The toast's Undo after tiles were made (decision 1086): the new tasks discarded (kept in the Discarded view, nothing
    deleted), the last made first, and their task lines on the page put back as plain words, list items at the tile's
    depth, so the next save doesn't make them again. A task that has gained a subtask or an agenda item since is left as
    it is, and said so. The agenda items its tile's fields made (release 5.248: Today, an agenda) are taken off with it."""
    before = model_now(conn, model)
    gone, kept = [], []
    with transaction(conn):
        for task_id in reversed(list(dict.fromkeys(task_ids))):
            t = before.tasks.get(task_id)
            if t is None or t.discarded:
                continue
            if any(k not in gone and not before.task(k).discarded for k in before.children_of(task_id)) or before.open_items_for(task_id):
                kept.append(t.title)
                continue
            for a in before.agendas_on(task_id):  # its tile's Today and agendas (release 5.248)
                if a.added_by == TILE_VIA:
                    agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=TILE_VIA)
            tasks.set_discarded(conn, settings, task_id, DISCARD_REASON, at=at, via=BROWSE)
            gone.append(task_id)
        body = notes_page.get(conn, page_task)
        lines = body.split("\n") if body else []
        for i, line in enumerate(lines):
            x = notes_page.read_line(line)
            if x.kind == "task" and x.ref in gone:
                kept_link = next((y for y in (before.pages.get(x.ref) or "").split("\n") if markup.has_file_links(y)
                                  and " ".join(markup.to_plain(y).split()) == " ".join(x.text.split())), None)  # its link to a file, back too (5.324)
                lines[i] = "  " * notes_page.tile_depth(x.level) + "- " + (kept_link or markup.escape_inline(x.text))
        new = "\n".join(lines)
        changed = new != body and notes_page.put(conn, page_task, new, at, by_owner=True)
    if changed:
        search.index_pages(conn, [page_task])
    n = len(gone)
    words = ("Undone: no task was made." if not n else
             f"Undone: {before.task(gone[0]).title} is discarded, its line plain words again." if n == 1 else
             f"Undone: the {n} tasks are discarded, their lines plain words again.")
    out = Outcome(words + (f" Kept, as each has something of its own now: {', '.join(kept)}." if kept else ""))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [page_task, *gone], before))
    log.info("tiles unmade on %s's page: %s", page_task, ", ".join(gone))
    return out


# ---- Move to task (release 5.143, the notes consolidation plan's decision 613) ----
#: The kinds of line a move leaves where they are: what dates the page and ties text to its capture or to a move.
_STAYS = ("caption", "lead", "pointer")


@dataclass
class MovedLines:
    """A move, for its Undo: the two pages before and after it."""

    source: str
    target: str
    key: str
    source_before: str
    source_after: str
    target_before: str
    target_after: str


def _stays(x: notes_page.Line) -> bool:
    return x.kind in _STAYS or (x.kind == "heading" and notes_page.day_of(x.text) is not None)


def _save_pages(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, bodies: dict[str, str], at: datetime, out: Outcome) -> None:
    """Pages changed together, as the owner's edits: docs.db and each day's version in one transaction, then the search
    index, the descriptions and each Task.md. The descriptions are kept before docs.db is read for the pages (release
    5.254), so the cards written with them say the words just typed."""
    with transaction(conn):
        for task_id, body in bodies.items():
            notes_page.put(conn, task_id, body, at, by_owner=True)
    search.index_pages(conn, list(bodies))
    for task_id, body in bodies.items():
        sync_descriptions(conn, data_root, task_id, body)
    m = Model(conn)
    for task_id in bodies:
        try:
            write_task_page(m, data_root, fs, task_id, at.date(), at)
        except OSError as e:
            out.problems.append(f"{m.task(task_id).title}'s Task.md wasn't updated ({type(e).__name__}).")


def move_key(at: datetime, pages: Sequence[str]) -> str:
    """A move's key: "M" and when it was made, to the second, with a number after it when these pages hold that one."""
    key, n = "M" + at.strftime("%Y%m%d%H%M%S"), 2
    while any(f"/{key})" in page for page in pages):
        key, n = f"M{at.strftime('%Y%m%d%H%M%S')}-{n}", n + 1
    return key


def move_lines(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, source: str, start: int, end: int, target: str, at: datetime,
               expect: Sequence[str] | None = None) -> tuple[Outcome, MovedLines]:
    """Move to task (decision 613): the source page's lines ``start`` to ``end`` go onto the target's page, under their
    day's heading (in date order, decision 113), led by a line saying where they came from; the source page keeps a pointer
    line where they were. Day headings, captions and other moves' lines stay where they are. ``expect`` is the lines as
    the editor had them: when the page holds something else there, nothing moves. capture.md isn't touched. One change,
    as the owner's edit of both pages."""
    m = Model(conn)
    if source not in m.tasks or target not in m.tasks:
        raise EditError("There's no such task.")
    if source == target:
        raise EditError("Those lines are on its page already.")
    if m.task(target).discarded:
        raise EditError(f"{m.task(target).title} is discarded. Bring it back first.")
    src = notes_page.get(conn, source)
    raw = src.split("\n") if src else []
    if not 0 <= start < end <= len(raw) or (expect is not None and raw[start:end] != list(expect)):
        raise EditError("The page has changed since those lines were picked. Pick them again.")
    picked = [(i, notes_page.read_line(raw[i])) for i in range(start, end)]
    moving = [i for i, x in picked if not _stays(x)]
    while moving and not raw[moving[-1]].strip():
        moving.pop()
    while moving and not raw[moving[0]].strip():
        moving.pop(0)
    if not moving:
        raise EditError("There are no lines of words there to move: day headings and captions stay with their page.")
    tgt = notes_page.get(conn, target)
    key = move_key(at, [src, tgt])
    n = sum(1 for i in moving if raw[i].strip())
    pointer = notes_page.pointer_line(f"{m.task(target).title} · {n} line{'s' if n != 1 else ''} moved there", target, key)
    above = [notes_page.read_line(x) for x in raw[:start]]
    day = next((d for x in reversed(above) if x.kind == "heading" and (d := notes_page.day_of(x.text))), at.date())
    lead = notes_page.lead_line(f"Moved from the notes of {m.task(source).title} · {notes_page.day_title(day).rsplit(' ', 1)[0]}", source, key)
    new_src = raw[:moving[0]] + [pointer] + [raw[i] for i in range(moving[0], len(raw)) if i not in set(moving)]
    new_tgt = notes_page.add_block(tgt, [lead, *(raw[i] for i in moving)], day, True)
    out = Outcome(f"Moved {n} line{'s' if n != 1 else ''} to {m.task(target).title}.")
    after_src = "\n".join(new_src)
    _save_pages(conn, data_root, fs, {source: after_src, target: new_tgt}, at, out)
    log.info("moved %d lines from %s to %s", n, source, target)
    return out, MovedLines(source, target, key, src, after_src, tgt, new_tgt)


def undo_move_lines(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, moved: MovedLines, at: datetime) -> Outcome:
    """Move to task's Undo: both pages as they were, while each is still as the move left it."""
    if notes_page.get(conn, moved.source) != moved.source_after or notes_page.get(conn, moved.target) != moved.target_after:
        raise EditError("A page has changed since the move, so Undo would undo that too. Bring the lines back from the pointer line instead.")
    out = Outcome("Set back: the lines are where they were.")
    _save_pages(conn, data_root, fs, {moved.source: moved.source_before, moved.target: moved.target_before}, at, out)
    return out


def bring_lines_back(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, source: str, key: str, at: datetime) -> Outcome:
    """A pointer line's Bring the lines back (decision 613): the lines its move put on the other page, as they are there
    now, back in the pointer's place, and off that page. When they aren't there any more, the pointer stays."""
    src = notes_page.get(conn, source)
    at_pointer = notes_page.pointer_index(src, key)
    if at_pointer is None:
        raise EditError("That pointer line isn't on the page any more.")
    pair = notes_page.pair_of(notes_page.lines_of(src)[at_pointer].ref)
    target = pair[0] if pair else ""
    tgt = notes_page.get(conn, target) if target else ""
    span = notes_page.moved_block(tgt, key)
    if span is None:
        raise EditError("The moved lines aren't on that page any more, so there's nothing to bring back.")
    tgt_raw, src_raw = tgt.split("\n"), src.split("\n")
    lines = tgt_raw[span[0] + 1:span[1]]
    new_tgt = tgt_raw[:span[0]] + tgt_raw[span[1]:]
    # A day heading left with nothing under it goes too, as a capture's block's does when it comes off (decision 106).
    for i in range(len(new_tgt) - 1, -1, -1):
        x = notes_page.read_line(new_tgt[i])
        if x.kind == "heading" and notes_page.day_of(x.text):
            nxt = next((notes_page.read_line(y) for y in new_tgt[i + 1:] if y.strip()), None)
            if nxt is None or (nxt.kind == "heading" and notes_page.day_of(nxt.text)):
                del new_tgt[i]
    m = Model(conn)
    out = Outcome(f"Brought {len(lines)} line{'s' if len(lines) != 1 else ''} back from {m.task(target).title if target in m.tasks else target}.")
    _save_pages(conn, data_root, fs, {source: "\n".join(src_raw[:at_pointer] + lines + src_raw[at_pointer + 1:]),
                                      target: "\n".join(new_tgt).strip("\n")}, at, out)
    return out


def default_page_description(task_title: str, name: str) -> str:
    """What a picture's or a file's description left empty on the page becomes (decision 125, release 5.5's rule)."""
    kind = "Pasted picture" if name.lower().endswith(notes_page.PICTURES) else "Attached document"
    return f"{task_title} – {kind} – {name}"


def sync_descriptions(conn: sqlite3.Connection, data_root: Path, task_id: str, body: str, model: Model | None = None) -> list[str]:
    """A picture's or attachment's description is the list item under it on the page (decision 125): saving the page
    keeps it as the document's file description; left empty, the made-up one. Returns the documents changed. ``model``:
    docs.db as it is, when the caller has it (release 5.245)."""
    if not notes_page.descriptions(body):
        return []
    model = model or Model(conn)
    title = model.task(task_id).title
    changed = []
    with transaction(conn):
        for doc_id, words in notes_page.descriptions(body).items():
            d = model.documents.get(doc_id)
            if d is None:
                continue
            want = words or (d.description if notes_page.made_up(d.description, d.name) and d.description else default_page_description(title, d.name))
            if want != (d.description or ""):
                conn.execute("UPDATE documents SET description = ? WHERE id = ?", (want, doc_id))
                changed.append(doc_id)
    if changed:
        search.index_items(conn, data_root, documents=changed)
    return changed


def unique_name(folder: Path, name: str) -> str:
    stem, dot, ext = name.rpartition(".")
    candidate, n = name, 2
    while (folder / candidate).exists():
        candidate, n = f"{stem} ({n}).{ext}" if dot else f"{name} ({n})", n + 1
    return candidate


def add_page_picture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, png: bytes,
                     at: datetime) -> tuple[str, str, str]:
    """A picture pasted on a task's notes page (decisions 124, 125 and 127): written as a PNG in the task's Files
    folder, and kept as a capture of its own, made on the page, with the picture as its document. The page shows it at
    the caret, so nothing is added to the page here. Returns (capture, document, file name)."""
    from docrepo.save import CaptureDraft, FileRow, save_capture

    model = Model(conn)
    if task_id not in model.tasks:
        raise EditError(f"There's no task {task_id}.")
    folder = data_root / "Tasks" / task_id / "Files"
    name = unique_name(folder, f"Picture {at:%Y-%m-%d %H%M}.png")
    path = fs.write_picture(folder / name, png)
    row = FileRow(name, str(path), default_page_description(model.task(task_id).title, name))
    r = save_capture(conn, data_root, fs, settings, CaptureDraft(task=task_id, types={"note"}, files=[row], page_made=True), at)
    doc = Model(conn).captures[r.capture_id].document_ids[0]
    log.info("picture %s pasted on %s's notes page as %s", name, task_id, r.capture_id)
    return r.capture_id, doc, name


#: What a marked-up copy's name adds to its picture's (release 5.256): "Pump skid.png" gives "Pump skid (marked up).png".
MARKED_UP = " (marked up)"


def marked_up_name(name: str) -> str:
    """A marked-up copy's file name from its picture's: always a PNG, as the markup window saves one, and never "(marked
    up) (marked up)" for a copy marked again."""
    stem = Path(name).stem
    stem = re.sub(r" \(marked up\)(?: \(\d+\))?$", "", stem) or "Picture"
    return f"{stem}{MARKED_UP}.png"


def add_marked_picture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, png: bytes,
                       original_id: str, at: datetime) -> tuple[str, str, str]:
    """A marked-up copy (release 5.256, decisions 1110 and 1111): the markup window's PNG written as a new file in the
    task's Files folder, named from the first picture ("Pump skid (marked up).png", numbered when taken), and kept as a
    capture made on the page, as a pasted picture is (``add_page_picture``). Its capture.md names the first picture in
    ``marked_from`` (``FileRow.marked_from``, in Save's one write): ``original_id``'s own, when it's a marked-up copy
    itself, so Start again from the original always goes back to the first. The original's document and file aren't touched. The copy's description is the picture's own,
    when it isn't the made-up one. The page isn't changed here. Returns (capture, document, file name)."""
    from docrepo.save import CaptureDraft, FileRow, save_capture

    model = Model(conn)
    if task_id not in model.tasks:
        raise EditError(f"There's no task {task_id}.")
    if original_id not in model.documents:
        raise EditError(f"There's no document {original_id}.")
    first = captures.marked_from(data_root, model, original_id) or original_id
    folder = data_root / "Tasks" / task_id / "Files"
    name = unique_name(folder, marked_up_name(model.documents[first].name))
    path = fs.write_picture(folder / name, png)
    own = model.documents[original_id].description
    if not own or notes_page.made_up(own, model.documents[original_id].name):
        own = default_page_description(model.task(task_id).title, name)
    description = own
    row = FileRow(name, str(path), description, marked_from=first)
    r = save_capture(conn, data_root, fs, settings, CaptureDraft(task=task_id, types={"note"}, files=[row], page_made=True), at)
    doc = Model(conn).captures[r.capture_id].document_ids[0]
    log.info("picture %s marked up on %s's notes page as %s, from %s", name, task_id, r.capture_id, first)
    return r.capture_id, doc, name


def add_page_file(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, path: str,
                  at: datetime) -> tuple[str, str, str]:
    """A file dropped on a task's notes page (decision 126): kept as a capture of its own, made on the page, with the
    file as its document, its original tracked where it is and its text read, as a dropped file is in the capture
    window. Returns (capture, document, file name)."""
    from docrepo.save import CaptureDraft, FileRow, save_capture

    if task_id not in Model(conn).tasks:
        raise EditError(f"There's no task {task_id}.")
    name = Path(path).name
    row = FileRow(name, path, "", extract=not name.lower().endswith(notes_page.PICTURES))
    r = save_capture(conn, data_root, fs, settings, CaptureDraft(task=task_id, types={"note"}, files=[row], page_made=True), at)
    doc = Model(conn).captures[r.capture_id].document_ids[0]
    log.info("file dropped on %s's notes page as %s", task_id, r.capture_id)
    return r.capture_id, doc, name


def add_again(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, task_id: str, at: datetime) -> Outcome:
    """Add it again (decision 109): a capture whose block is no longer on the page goes back, as it was first added."""
    out = Outcome("")
    changed = add_to_pages(conn, data_root, at, [(capture_id, None)], out.problems, [task_id])
    if changed:
        try:
            write_task_page(Model(conn), data_root, fs, task_id, at.date(), at)
        except OSError as e:
            out.problems.append(f"Task.md wasn't updated ({type(e).__name__}).")
    out.message = f"{capture_id} is on the page again." if changed else f"{capture_id} is on the page already."
    return out


# ---- saved files (release 5.145, the save or link plan's decisions 629 to 634) ----
def source_of(data_root: Path, model: Model, document_id: str, skip: Iterable[tuple[str, str]] = ()) -> Path | None:
    """Where a document's file is: its saved file once it has one, else where it's linked, else an email attachment in its
    capture's folder (``captures.file_of``). A link has no file, so None."""
    return captures.file_of(data_root, model, document_id, skip)


def plan_copies(conn: sqlite3.Connection, task_id: str, documents: list[str], day: str, from_capture: str,
                data_root: Path | None = None) -> list[tuple[str, str]]:
    """Record a saved file in the task's Files folder for each document. Returns (document, file name) for each. With
    ``data_root``, a name already taken by a file in the folder isn't used either."""
    taken = captures.files_taken(conn, data_root, task_id)
    out = []
    for doc in documents:
        name = captures.copy_name(day, conn.execute("SELECT name FROM documents WHERE id = ?", (doc,)).fetchone()["name"], taken)
        taken.add(name)
        captures.add_saved_copy(conn, task=task_id, name=name, document=doc, from_capture=from_capture)
        out.append((doc, name))
    return out


def copy_files(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, copies: list[tuple[str, str]], problems: list[str],
               model: Model | None = None) -> None:
    """Put each planned saved file into the task's Files folder, when an unfiled capture is filed (decisions 629 and 631).
    A file the capture kept in its own folder (an attachment, or a file dropped on Save) is moved there, so it stays
    one file of DocRepo's own; one it didn't keep there (from before release 5.145, when Save a copy waited for filing)
    is copied from where it is. ``model``: docs.db as it is now, when the caller has it (release 5.303)."""
    model = model if model is not None else Model(conn)
    planned = {(task_id, name) for _, name in copies}
    for doc, name in copies:
        source = source_of(data_root, model, doc, skip=planned)
        if source is None:
            continue
        target = data_root / "Tasks" / task_id / "Files" / name
        try:
            if source.is_relative_to(data_root / "Captures") and source.exists():
                fs.move(source, target)
            else:
                fs.copy_file(source, target)
        except (OSError, FileExistsError) as e:
            problems.append(f"{source.name} couldn't be put in the task's Files folder ({type(e).__name__}).")
            log.warning("saved file %s for %s failed: %s", name, task_id, type(e).__name__)


# ---- filing a capture ----
def file_capture_records(conn: sqlite3.Connection, capture_id: str, task_id: str, at: datetime,
                         data_root: Path | None = None, model: Model | None = None) -> list[tuple[str, str]]:
    """Link an unfiled capture to a task in docs.db, and plan its saved files. Returns the saved files to put in the
    task's Files folder (``copy_files``). ``model``: the caller's, used when it's docs.db as it is now (release 5.303)."""
    model = model_now(conn, model)
    c = model.captures.get(capture_id)
    if c is None:
        raise EditError(f"There's no capture {capture_id}.")
    if task_id not in model.tasks:
        raise EditError(f"There's no task {task_id}.")
    if not model.is_unfiled(c):
        raise EditError(f"{capture_id} is already filed.")
    with transaction(conn):
        conn.execute("UPDATE captures SET filed_to = ?, filed = ? WHERE id = ?", (task_id, stamp(at), capture_id))
        # Its saved files (its attachments, and the files dropped on Save) go into the task's Files folder now.
        wanted = [d.document for d in c.documents if d.save_a_copy]
        return plan_copies(conn, task_id, wanted, at.date().isoformat(), capture_id, data_root)


def rewrite_capture_md(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, content: str | None, problems: list[str],
                       model: Model | None = None) -> None:
    """Write a capture's capture.md again from docs.db, with its content text. Never with content it couldn't read.
    ``model``: docs.db as it is now, when the caller has it (release 5.303)."""
    if content is None:
        problems.append(f"{capture_id}'s capture.md couldn't be read, so it wasn't updated.")
        return
    try:
        captures.write_capture_md(fs, data_root, model if model is not None else Model(conn), capture_id, content)
    except OSError as e:
        problems.append(f"capture.md couldn't be written ({type(e).__name__}).")


def file_capture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, task_id: str, at: datetime,
                 model: Model | None = None) -> Outcome:
    """File an unfiled capture to a task. Its folder stays where it is; capture.md gets the task and the time it was filed.
    ``model`` is the Model as docs.db is now, when the caller has one (``model_now``); the one read after is the outcome's.

    Since release 5.303 (the design workspace's ``docs/mods/speed-plan.md``, decision 1485) docs.db is read once before
    (none when ``model`` is as docs.db is) and once after the filing's records, that one Model serving every step after:
    its capture.md, its saved files, the search index, the notes pages and the generated pages, each brought up to date
    only for what the steps between wrote (``brought_up``). It was read eight times."""
    before = model_now(conn, model)
    c = before.captures.get(capture_id)
    content = captures.read_content(data_root, c) if c else None  # read before anything changes
    copies = file_capture_records(conn, capture_id, task_id, at, data_root, model=before)
    out = Outcome("")
    filed = Model(conn)  # the one read after: capture.md and the saved files write only files
    rewrite_capture_md(conn, data_root, fs, capture_id, content, out.problems, model=filed)
    copy_files(conn, data_root, fs, task_id, copies, out.problems, model=filed)
    search.index_items(conn, data_root, captures=[capture_id], model=filed)
    indexed = brought_up(filed, conn)  # the index wrote only its own tables and the tagged labels
    add_to_pages(conn, data_root, at, [(capture_id, None)], out.problems, model=indexed)  # decision 106: on the page when it's filed
    paged = brought_up(indexed, conn, pages=True)
    after = hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id, *(before.capture_tasks(c) if c else [])], before,
                                               after=paged))
    title = after.task(task_id).title
    out.message = f"Filed {capture_id} to {title}." + (
        f" {len(copies)} saved file{'s' if len(copies) > 1 else ''} put in its Files folder." if copies else "")
    log.info("capture %s filed to %s, %d saved files", capture_id, task_id, len(copies))
    return out


#: What a held file's refusal says, as Remove's and Move's (``file_edits.FileHeld``).
HELD_WORDS = "{} is open in another program, so nothing changed. Close it and try again."


def unfile_capture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, task_id: str,
                   moved: Sequence[Sequence[str]], at: datetime, model: Model | None = None) -> Outcome:
    """Un-file a capture from the task it was filed to (release 5.264, the design workspace's
    ``docs/mods/email-intake-plan.md``, decision 1218): ``file_capture`` backwards, for the sort's Undo. In one change, as
    release 5.242's file moves are (``file_edits._change``): its block off the task's notes page (``notes_page.remove_capture``,
    unforced: a block the owner edited there stays, and the message says so); the saved files' records the filing made (that
    task, ``from_capture`` this capture) deleted; ``filed_to`` and ``filed`` cleared; then, last inside it, each file the
    filing moved renamed back from the task's Files folder to where it was in the capture's folder (``moved``: pairs of
    paths relative to the data root, the task's file first), and a saved file the filing copied rather than moved into the
    task's ``Files\\_removed`` (``captures.REMOVED``), as Remove keeps one. Any failure renames them back and rolls docs.db
    back. After it: ``capture.md`` written again, search, and the pages it touched.

    Refused, with nothing changed: a capture that isn't filed to ``task_id`` any more (filed elsewhere since, or un-filed),
    one discarded since, and a moved file that's gone from the task's folder, whose old place is taken, or that another
    program holds (``file_edits.FileHeld``, in its words)."""
    from docrepo.file_edits import FileHeld, _moved_back_on_failure, _rename

    before = model_now(conn, model)
    c = before.captures.get(capture_id)
    if c is None:
        raise EditError(f"There's no capture {capture_id}.")
    if c.discarded:
        raise EditError(f"{capture_id} was discarded since, so it wasn't un-filed.")
    if c.filed_to != task_id:
        raise EditError(f"{capture_id} was filed somewhere else since, so it wasn't un-filed." if c.filed_to
                        else f"{capture_id} isn't filed any more.")
    pairs = [(data_root / str(a), data_root / str(b)) for a, b in moved]
    for went, was in pairs:
        if not went.exists():
            raise FileHeld(f"{went.name} isn't in the task's Files folder any more, so nothing changed.")
        if was.exists():
            raise FileHeld(f"A file named {was.name} is in the capture's folder already, so nothing changed.")
    moved_files = {went for went, _ in pairs}
    folder = data_root / "Tasks" / task_id / "Files"
    copied: list[tuple[Path, Path]] = []
    taken = captures.folder_names(folder / captures.REMOVED)
    for f in before.copies_of(task_id):
        source = folder / f.name
        if f.from_capture == capture_id and not f.old and source not in moved_files and source.exists():
            name = captures.free_name(f.name, taken)
            taken.add(name)
            copied.append((source, folder / captures.REMOVED / name))
    content = captures.read_content(data_root, c)  # read before anything changes
    _, stories = stories_for(conn, data_root, at, before)
    done: list[tuple[Path, Path]] = []
    with _moved_back_on_failure(fs, data_root, done), transaction(conn):
        pages = notes_page.remove_capture(conn, before, stories, capture_id, at)
        conn.execute("DELETE FROM saved_copies WHERE task = ? AND from_capture = ?", (task_id, capture_id))
        conn.execute("UPDATE captures SET filed_to = NULL, filed = NULL WHERE id = ?", (capture_id,))
        for source, target in [*pairs, *copied]:  # last: a held file, or the commit's own failure, moves them all back
            _rename(fs, source, target, source.name, HELD_WORDS)
            done.append((source, target))
    out = Outcome("")
    rewrite_capture_md(conn, data_root, fs, capture_id, content, out.problems)
    search.index_items(conn, data_root, captures=[capture_id])
    search.index_pages(conn, [t for t, what in pages.items() if what == "removed"])
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before))
    kept = [t for t, what in pages.items() if what == "edited"]
    out.message = f"Un-filed {capture_id} from {before.task(task_id).title}; it's in the Unfiled view again." + (
        " Its block stays on the notes page, as you'd edited it there." if kept else "")
    log.info("capture %s un-filed from %s, %d files back", capture_id, task_id, len(pairs))
    return out


# ---- fixing a capture's title and summary (release 5.25, decision 112) ----
def edit_capture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, title: str, summary: str,
                 summary_type: str | None, at: datetime, model: Model | None = None) -> Outcome:
    """Fix a capture's title or summary. Its words are read, fixed and added to on its tasks' notes pages now, so its
    capture.md stays as it arrived: written once when it's saved, and then only ever filed (the hard rules)."""
    before = model_now(conn, model)
    c = before.captures.get(capture_id)
    if c is None:
        raise EditError(f"There's no capture {capture_id}.")
    title, summary = " ".join(title.split()) or c.title, summary.strip()
    if title == c.title and summary == (c.summary or ""):
        return Outcome("Nothing changed.")
    with transaction(conn):
        conn.execute("UPDATE captures SET edited = ?, title = ?, summary = ?, summary_type = ? WHERE id = ?",
                     (stamp(at), title, summary or None, (summary_type or c.summary_type) if summary else None, capture_id))
    out = Outcome(f"Saved {capture_id}. Its text stays as it arrived; its words are edited on the notes page.")
    search.index_items(conn, data_root, captures=[capture_id])
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, before.capture_tasks(c), before))
    log.info("capture %s: title or summary edited", capture_id)
    return out


# ---- a link's own name (release 5.270, the design workspace's docs/mods/file-navigation-plan.md, decision 1324) ----
def rename_link(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, document_id: str, name: str, at: datetime,
                model: Model | None = None) -> Outcome:
    """Give a link the name it's listed by (Rename…): ``name`` on one line, cut to ``links.NAME_CHARS``; an empty one takes
    the name it was given off, so it's named as DocRepo reads it again. It's kept in ``own_name``, beside the title the
    link came with, which stays. A document that isn't a link is refused. Its search entry is indexed again, where its own
    name is searched as its name is, and its card and the pages of the tasks it's on are written again. The outcome's
    ``undo`` is the name it had ("" when none), which a second rename puts back."""
    from docrepo.links import document_lines, is_link, short_name
    from docrepo.pages import write_card

    before = model_now(conn, model)
    d = before.documents.get(document_id)
    if d is None:
        raise EditError(f"There's no document {document_id}.")
    if not is_link(d.original):
        raise EditError(f"{document_id} isn't a link: only a link can be renamed.")
    new, old = short_name(name), d.own_name or ""
    if new == old:
        return Outcome("Nothing changed.", undo=old)
    with transaction(conn):
        conn.execute("UPDATE documents SET own_name = ? WHERE id = ?", (new or None, document_id))
    search.index_items(conn, data_root, documents=[document_id])
    out = Outcome("", undo=old)
    after = write_touched_pages(conn, data_root, fs, at, out.problems, before.document_holders(document_id), None)
    shown = document_lines(after.documents[document_id])[0]
    out.message = f"Renamed to {shown}." if new else f"Back to {shown}, the name DocRepo reads."
    try:
        write_card(after, data_root, fs, document_id, at.date(), at)
    except OSError as e:
        out.problems.append(f"Its card wasn't updated ({type(e).__name__}).")
    hand_back(out, after)
    log.info("document %s: %s", document_id, "renamed" if new else "its own name taken off")
    return out


# ---- tasks and agendas ----
def clear_reminder(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, at: datetime,
                   via: str = "Reminders list", model: Model | None = None) -> Outcome:
    """Clear a task's reminder from the Reminders list or Today. Its status log records it."""
    before = model_now(conn, model)
    tasks.update_task(conn, settings, task_id, at=at, via=via, reminder=None)
    out = Outcome(f"{before.task(task_id).title}: reminder cleared. The change is in its history.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before))
    return out


def close_agenda_item(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, how: str, at: datetime,
                      model: Model | None = None) -> Outcome:
    """Close an agenda item as Discussed or Removed, from the Agendas view. Its task stays as it is. Its words are the
    Model's from before the change (release 5.163), as closing an item changes no title or name."""
    before = model_now(conn, model)
    agenda.close_item(conn, item_id, how=how, closed=stamp(at), closed_by="Agenda view")
    a = next(x for x in before.agenda if x.id == item_id)
    what = before.task(a.subject).title if a.subject else "The note"
    out = Outcome(f"{what}: {how.lower()}. It's off the {before.target_name(a.target)} agenda" + (", and its history says so." if a.subject else "."))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x in (a.subject, a.target) if x], before))
    log.info("agenda item %d closed as %s", item_id, how)
    return out


def reopen_agenda_item(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, at: datetime,
                       model: Model | None = None, now: Sequence[str] = ()) -> Outcome:
    """Undo for Done on Today and Discussed or Removed on an agenda (release 5.91): the item is open again, as it was.
    ``now`` is what was on Now before (``current.stored``), for its task to go back there (release 5.327, decision 1610)."""
    before = model_now(conn, model)
    a = next((x for x in before.agenda if x.id == item_id), None)
    with transaction(conn):
        agenda.reopen_item(conn, item_id)
        if a is not None and a.subject:
            current.restore(conn, now, [a.subject])
    out = Outcome("Back on Today." if a and a.target == TODAY else "Back on the agenda.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x in ((a.subject, a.target) if a else ()) if x], before, today=bool(a and a.target == TODAY)))
    log.info("agenda item %d opened again", item_id)
    return out


def back_on_today(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, at: datetime,
                  model: Model | None = None) -> Outcome:
    """Back on Today, on a row of Done today (release 5.115, decision 420): the item is open again, and since release 5.148
    at the bottom of the list, as a new item goes (decision 645). Undo (``reopen_agenda_item``) puts one back in its place."""
    before = model_now(conn, model)
    a = next((x for x in before.agenda if x.id == item_id), None)
    agenda.reopen_item(conn, item_id, at_end=True)
    out = Outcome("Back on Today, at the bottom.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [a.subject] if a and a.subject else [], before, today=True))
    log.info("Today item %d back on Today", item_id)
    return out


#: Where Today's moves send an item (release 5.148, decision 646), and what they say.
MOVES = {"top": "moved to the top", "bottom": "moved to the bottom", "up": "moved up", "down": "moved down"}


def move_today_item(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, at: datetime, *, to: str | None = None,
                    beside: tuple[int, str] | None = None, model: Model | None = None, workdays: Collection[int] | None = None) -> Outcome:
    """Today in the owner's order (release 5.148, decisions 643 and 646): ``to`` is "top", "bottom", "up" or "down" (Move to
    top and Move to bottom, Alt+Up and Alt+Down); ``beside`` is a drag's drop, another item and "before" or "after". Every
    open item gets its place, as at the first drag. A move changes no task, so it goes in no status log and has no Undo;
    only Contents.md, which lists Today in its order, is written again.

    Since release 5.154 (decision 689) a move keeps to the item's band: the top and the bottom are its band's, up and down
    stop at its ends, and a drag lands only beside an item of its own band. The places are first set in the order shown,
    bands and all, so the order kept is the order shown.

    Since release 5.176 (the urgency plan's decision 820) a band's urgent tasks come first (``views.today_order``, on the
    day of ``at`` and the owner's ``workdays``, Monday to Friday when not given), and a move keeps to its half as well: the
    top and the bottom are its half's, and a drag lands only beside an item of its own band and half.

    Since release 5.219 (the design workspace's ``docs/mods/card-and-now-plan.md``, decisions 940 and 951) the move is
    worked out on the list as shown, which leaves out every task on Now (``current.listed``: they're under Now, above the
    bands), and the places are set from the whole of Today, Now's items included, so each keeps its place among the rest
    and goes back there when it leaves Now. Until then the places were set from the list as shown, which ``place_items``
    refused while the current task was on Today. A task on Now moves among Now's tasks (``current.place``), not here."""
    before = model_now(conn, model)
    whole = views.today_order(before, at.date(), workdays)  # every open item: the places are set from it (decision 940)
    items = views.today_order(before, at.date(), workdays, current.listed(conn, before))  # as shown: Now's are under Now (951)
    a = next((x for x in items if x.id == item_id), None)
    if a is None:
        if any(x.id == item_id for x in whole):
            raise EditError("It's under Now: it moves among Now's tasks, not in its band.")
        raise EditError("That item isn't on Today any more.")
    order = [x.id for x in whole]
    hot = urgency.urgent_ids(before, items, at.date(), workdays)
    band = before.today_band(a)
    half = views.today_half(before, a, hot)
    in_band = [x.id for x in items if before.today_band(x) == band]
    same = [x.id for x in items if views.today_half(before, x, hot) == half]
    where = f" of {TODAY_BAND_NAMES[band]}" if len(in_band) < len(items) else ""  # only when Today shows more than one band
    if beside is not None:
        if beside[0] in in_band and beside[0] not in same:
            raise EditError("Urgent tasks stay first in their band. Drop it on a bin to change that.")
        if beside[0] not in same:
            raise EditError(f"A Today item moves within its band, {TODAY_BAND_NAMES[band]}. Drop it on a bin to change its priority.")
        place = beside
        done = "moved"
    elif to in MOVES:
        now = same.index(item_id)
        if (to in ("top", "up") and now == 0) or (to in ("bottom", "down") and now == len(same) - 1):
            return Outcome("")  # at its band's end already: Alt+Up at the top does nothing
        place = ((same[0], "before") if to == "top" else (same[-1], "after") if to == "bottom"
                 else (same[now - 1], "before") if to == "up" else (same[now + 1], "after"))
        done = MOVES[to] + (where if to in ("top", "bottom") else "")
    else:
        raise EditError(f"A Today item moves to the top, the bottom, up or down, not {to!r}.")
    if agenda.order_of(conn) != order:
        agenda.place_items(conn, order)  # the order shown, bands and all (decision 688), with Now's items in theirs (940)
    agenda.move_beside(conn, item_id, place[0], place[1])
    what = before.task(a.subject).title if a.subject and a.subject in before.tasks else "The note"
    out = Outcome(f"{what}: {done}." if agenda.order_of(conn) != order else "")  # dropped where it was: nothing to say (940)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [], before, today=True))
    log.info("Today item %d %s", item_id, done)
    return out


#: Who sets a priority from Today's bins (release 5.154, decision 691), in the status log.
TODAY_BINS = "Today"


@dataclass(frozen=True)
class BinUndo:
    """How a bin's drop is put back (release 5.176, decision 822): the task's priority and its place on the Priorities
    board (the task after it there, None for the last), its Urgent tick, and Today's order, as they were."""

    item_id: int
    task: str
    bucket: str
    after: str | None
    urgent: bool
    order: tuple[int, ...]


def today_bin(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, bucket: str, at: datetime,
              model: Model | None = None, *, urgent: bool | None = None, settings: Settings | None = None,
              workdays: Collection[int] | None = None) -> Outcome:
    """A Today task dropped on a bin (release 5.154, decisions 690 and 691): its priority is set as a move to another column
    of the Priorities board sets it (``priorities.place``: to the end of that bucket there, and in its status log), and on
    Today it goes to the end of its new band. ``bucket`` "" is Not ranked. A note has no priority (decision 692), and a
    drop on its own band changes nothing. No Undo, as on the board: the bin it came from takes it back.

    Since release 5.159 (the design workspace's ``docs/mods/bin-drop-speed-plan.md``, decisions 729 and 730) a drop writes
    only the pages a priority can reach, and reads docs.db once, after the change: ``model`` is the Model as docs.db is
    now, the browse tool's own, read here when it isn't given, and the new order is worked out from it. The Model read
    after is the outcome's ``model``.

    Since release 5.176 (the urgency plan's decision 822) each bin has two parts while a task is dragged: ``urgent`` True
    (its upper part) ticks Urgent, False (its lower part) unticks it, by the same write Edit task's tick makes, its line in
    the status log included, in the one transaction with the priority; None (any caller that doesn't say) keeps the tick.
    The item goes to the end of its half of the new band (``views.today_order``, on ``at``'s day and ``workdays``). The
    outcome's ``undo`` puts the priority, the tick and Today's order back (``undo_today_bin``)."""
    before = model_now(conn, model)
    day = at.date()
    items = views.today_order(before, day, workdays)
    a = next((x for x in items if x.id == item_id), None)
    if a is None:
        raise EditError("That item isn't on Today any more.")
    if not a.subject or a.subject not in before.tasks:
        raise EditError("A note has no priority. Make it a task first, from its menu.")
    if bucket not in TODAY_BANDS:
        raise EditError(f"Today's bins are {', '.join(TODAY_BAND_NAMES[b] for b in TODAY_BANDS)}, not {bucket!r}.")
    t = before.task(a.subject)
    tick = t.urgent if urgent is None else urgent
    if before.today_band(a) == bucket and bool(tick) == bool(t.urgent):
        return Outcome("")
    was = priorities.bucket_ids(before, t.priority or "")
    undo = BinUndo(item_id, t.id, t.priority or "", next((x for x in was[was.index(t.id) + 1:]), None) if t.id in was else None,
                   bool(t.urgent), tuple(x.id for x in items))
    with transaction(conn):
        if before.today_band(a) != bucket:
            priorities.place(conn, a.subject, bucket, None, at=at, via=TODAY_BINS)
        if bool(tick) != bool(t.urgent):
            tasks.update_task(conn, settings or Settings(), t.id, at=at, via=TODAY_BINS, urgent=bool(tick))
        # Today's order after the change: by band, the urgent half first, the owner's order kept in each; the item at the
        # end of its half.
        now = replace(t, priority=bucket or None, urgent=bool(tick))
        hot = urgency.urgent_ids(before, (x for x in items if x.id != item_id), day, workdays)
        mine = urgency.is_urgent(before, now, day, workdays)

        def key(x) -> tuple:
            return (TODAY_BANDS.index(before.today_band(x)), x.id not in hot)

        mine_key = (TODAY_BANDS.index(bucket), not mine)
        rest = sorted((x for x in items if x.id != item_id), key=lambda x: (*key(x), place_key(x)))
        at_end = max((i + 1 for i, x in enumerate(rest) if key(x) <= mine_key), default=0)
        ids = [x.id for x in rest]
        ids.insert(at_end, item_id)
        agenda.place_items(conn, ids)
    name = TODAY_BAND_NAMES[bucket]
    if urgent is None:
        words = f"{name}. Its history says so."
    elif urgent:
        words = f"{name}, urgent."
    elif mine:  # unticked, but its date still puts it first
        words = f"{name}. Still first: it's {urgency.why(before, now, day, workdays)}."
    else:
        words = f"{name}, not urgent."
    out = Outcome(f"{t.title}: {words}", undo=undo)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [a.subject], before, today=True))
    log.info("Today item %d: task %s priority %s, urgent %s, from a bin", item_id, a.subject, bucket or "not ranked", tick)
    return out


def undo_today_bin(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, undo: BinUndo, at: datetime,
                   settings: Settings | None = None, model: Model | None = None) -> Outcome:
    """Undo a bin's drop (release 5.176, decision 822): the priority back in its place on the board, the Urgent tick back,
    and Today's order as it was. Each change back is in the status log too, as Undo's."""
    before = model_now(conn, model)
    if undo.task not in before.tasks:
        raise EditError("That task isn't there any more.")
    t = before.task(undo.task)
    with transaction(conn):
        if (t.priority or "") != undo.bucket:
            priorities.place(conn, undo.task, undo.bucket, undo.after, at=at, via="Undo")
        if bool(t.urgent) != undo.urgent:
            tasks.update_task(conn, settings or Settings(), undo.task, at=at, via="Undo", urgent=undo.urgent)
        open_ids = {a.id for a in before.today_items()}
        agenda.place_items(conn, [x for x in undo.order if x in open_ids])
    out = Outcome("Set back. The history keeps both changes.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [undo.task], before, today=True))
    log.info("Today item %d: bin drop undone", undo.item_id)
    return out


#: Who adds and closes agenda items from the quick summary (release 5.131, decisions 526 and 527), in the agenda and status log.
SUMMARY = "Quick summary"


def add_agenda_item(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, target: str, subject: str | None, note: str, at: datetime,
                    model: Model | None = None) -> Outcome:
    """The quick summary's add box (release 5.131, decision 527): a note, or a task with the note as the item's words, on a
    person's or a task's agenda. A task already open on that agenda isn't put there twice."""
    m = model_now(conn, model)
    words = " ".join(note.split())
    if subject and any(a.subject == subject for a in m.open_items_for(target)):
        return Outcome(f"{m.task(subject).title} is on that agenda already.")
    agenda.add_item(conn, subject=subject, target=target, note=words, added=stamp(at), added_by=SUMMARY)
    where = f"{m.person_name(target)}'s agenda" if is_person(target) else f"the agenda of {m.target_name(target)}"
    out = Outcome(f"Added to {where}" + (f", on {m.task(subject).title}." if subject else " as a note."))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x in (subject, None if is_person(target) else target) if x], m))
    log.info("quick summary: agenda item on %s", target)
    return out


def discuss_agenda_item(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, at: datetime,
                        model: Model | None = None) -> Outcome:
    """An agenda item ticked in the quick summary (release 5.131, decision 526): closed as Discussed, by the quick summary.
    Its task stays as it is; ``reopen_agenda_item`` is its Undo."""
    before = model_now(conn, model)
    agenda.close_item(conn, item_id, how="Discussed", closed=stamp(at), closed_by=SUMMARY)
    a = next(x for x in before.agenda if x.id == item_id)
    out = Outcome("Discussed.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x in (a.subject, None if is_person(a.target) else a.target) if x], before))
    log.info("quick summary: agenda item %d discussed", item_id)
    return out


def add_to_today(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, subject: str | None, note: str, at: datetime,
                 model: Model | None = None) -> Outcome:
    """Put a task, or a note, on Today (mods log round 1, M0016). A task already there stays as it is."""
    m = model_now(conn, model)
    if subject and subject in m.tasks and m.task(subject).collection:  # release 5.167, decision 780: a collection isn't work
        raise EditError(f"{m.task(subject).title} is a collection, not a task: put one of its tasks on Today.")
    here = next((a for a in m.today_items() if a.subject == subject), None) if subject else None
    if here is not None and here.added_by != DUE_BY:
        return Outcome(f"{m.task(subject).title} is on Today already.")
    agenda.add_item(conn, subject=subject, target=TODAY, note=" ".join(note.split()), added=stamp(at), added_by=BROWSE)
    out = Outcome(f"{m.task(subject).title} is on Today. Its history says so." if subject else "Note added to Today.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [subject] if subject else [], m, today=True))
    log.info("added to Today: %s", subject or "a note")
    return out


def close_today_item(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, how: str, at: datetime,
                     model: Model | None = None) -> Outcome:
    """Mark a Today item Done, or take it off Today. Its task stays as it is, but that Done, done for today, takes it off
    Now (release 5.327, decision 1610); Removed only tidies the list, and leaves it there. Its words are the Model's from
    before the change (release 5.163), as closing an item changes no title."""
    before = model_now(conn, model)
    a = next((x for x in before.agenda if x.id == item_id), None)
    with transaction(conn):
        agenda.close_item(conn, item_id, how=how, closed=stamp(at), closed_by="Today")  # refuses an item that isn't there
        if how == "Done" and a is not None and a.subject:
            current.put_down(conn, a.subject)
    what = before.task(a.subject).title if a.subject else "The note"
    out = Outcome(f"{what}: {'done' if how == 'Done' else 'taken off Today'}." + (" Its history says so." if a.subject else ""))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [a.subject] if a.subject else [], before, today=True))
    log.info("Today item %d closed as %s", item_id, how)
    return out


# ---- a closed task off Today, and Clear finished (release 5.235, decisions 1038 and 1039) ----
#: Clear finished's moment (decision 1039), a stored time kept in ``app_state``: that day, Done today leaves out what was
#: closed by then.
TODAY_CLEARED = "today_cleared"


def to_tidy(m: Model) -> tuple[list[AgendaItem], list[AgendaItem]]:
    """Today's open items on a closed task (left open before release 5.235, when closing a task didn't take it off Today),
    and those on a discarded task. A collection's is left out, not closed, as decision 780 has it."""
    closed: list[AgendaItem] = []
    gone: list[AgendaItem] = []
    for a in m.open_items_for(TODAY):
        t = m.tasks.get(a.subject) if a.subject else None
        if t is None or t.collection:
            continue
        if t.discarded:
            gone.append(a)
        elif t.state == "Closed":
            closed.append(a)
    return closed, gone


def tidy_words(closed: int, gone: int) -> str:
    """What the tidy did, in a line: "Off Today: 2 closed tasks, 1 discarded." or "Nothing to tidy on Today."."""
    parts = [f"{closed} closed task{'s' if closed != 1 else ''}"] * bool(closed) + [f"{gone} discarded"] * bool(gone)
    return f"Off Today: {', '.join(parts)}." if parts else "Nothing to tidy on Today."


def tidy_today(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, at: datetime, model: Model | None = None) -> Outcome:
    """The tidy (release 5.235, the design workspace's ``docs/mods/fixes-2026-12-03-plan.md``, decision 1038): each open Today
    item whose task is closed closes as Done, and one whose task is discarded as Removed, each by "Today", in one
    transaction, and the pages they reach are written. Closing a task takes it off Today since this release
    (``tasks.update_task``); this takes off what was left before, once: ``App.daily`` runs it at start and at each new
    day, and Clear finished (decision 1039) runs it too. Its log says only how many."""
    before = model_now(conn, model)
    closed, gone = to_tidy(before)
    out = Outcome(tidy_words(len(closed), len(gone)))
    log.info("Today tidied: %d closed, %d discarded", len(closed), len(gone))
    if not closed and not gone:
        hand_back(out, before)
        return out
    with transaction(conn):
        for a in closed:
            agenda.close_item(conn, a.id, how="Done", closed=stamp(at), closed_by=tasks.TODAY_BY)
        for a in gone:
            agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=tasks.TODAY_BY)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [a.subject for a in (*closed, *gone) if a.subject], before, today=True))
    return out


def cleared_at(conn: sqlite3.Connection, day: date) -> str | None:
    """Clear finished's moment when it was used on ``day`` (decision 1039), for ``Model.done_on``'s ``after``; None on any
    other day, so each day's Done today starts whole."""
    value = get_state(conn, TODAY_CLEARED)
    return value if value and value[:10] == day.isoformat() else None


def cleared_words(done: int, closed: int, gone: int = 0) -> str:
    """Clear finished's line (decision 1039): "Cleared: 2 done, 1 closed." or "Nothing to clear."."""
    parts = [f"{done} done"] * bool(done) + [f"{closed} closed"] * bool(closed) + [f"{gone} discarded"] * bool(gone)
    return f"Cleared: {', '.join(parts)}." if parts else "Nothing to clear."


def clear_finished(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, at: datetime, model: Model | None = None,
                   keep_state: Callable[[str, str], None] | None = None) -> Outcome:
    """Clear finished, on the Today side panel's top-line menu (release 5.235, decision 1039): the tidy (``tidy_today``),
    and the moment kept as ``TODAY_CLEARED``, so Done today shows only what's done after it, until the day ends. Its words
    say what went: the Done today rows shown until now, and the closed tasks' items the tidy took off. ``keep_state`` is
    the app's (``AppContext.keep_state``, which keeps the shared Model as it is); ``db.set_state`` without one."""
    before = model_now(conn, model)
    day = at.date()
    done = len(before.done_on(day, cleared_at(conn, day)))
    closed, gone = to_tidy(before)
    (keep_state or (lambda key, value: set_state(conn, key, value)))(TODAY_CLEARED, stamp(at))
    out = tidy_today(conn, data_root, fs, at, before)
    out.message = cleared_words(done, len(closed), len(gone))
    log.info("Clear finished: %d done, %d closed, %d discarded", done, len(closed), len(gone))
    return out


# ---- reminders onto Today, and Later (release 5.116, decisions 415 and 417) ----
#: A Today item's ``added_by`` when a reminder put its task there.
REMINDER = "Reminder"
#: The status log's word for a reminder used up by putting its task on Today.
PUT_ON_TODAY = "Put on Today"
LATER = "Later"
#: The status log's word for a repeating reminder moved on to its next time (release 5.117).
REPEATS = "Reminder repeats"


def _workdays(settings: Settings) -> frozenset[int]:
    try:
        return workday_numbers(settings.workdays)
    except ValueError:
        return frozenset(range(5))


def next_reminder(task_id: str, model: Model, settings: Settings, today: date) -> str | None:
    """The reminder a task has once today's has put it on Today: none, as a reminder is used up (decision 415), or, for one
    that repeats, its next time after today (release 5.117, decision 416), unless that's past its Until."""
    t = model.task(task_id)
    if not t.reminder_repeat:
        return None
    return repeats.following(t.reminder_repeat, t.reminder_until, to_date(t.reminder) if t.reminder else today, today, _workdays(settings))


def reminders_to_today(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, at: datetime,
                       model: Model | None = None, keep: Callable[[Model], object] | None = None) -> list[str]:
    """Decision 415: each open task whose reminder has come, today or before, goes on Today by itself, as an item added by
    "Reminder", and the reminder is used up: cleared, with "Put on Today" in its status log. A task already on Today just
    has its reminder cleared (one its date put there is the reminder's from then on, release 5.335). Returns the tasks whose reminder it used.

    Since release 5.163 (decision 747) ``model`` is the Model as docs.db is now, when the caller has one, and ``keep`` is
    given the one read after the change (the app's ``AppContext.keep``), as an outcome's ``model`` is."""
    before = model_now(conn, model)
    today = at.date()
    due = reminders_due(before, today)
    if not due:
        return []
    on_today = {a.subject for a in before.today_items() if a.subject}
    put: list[str] = []
    for t in due:
        agenda.add_item(conn, subject=t.id, target=TODAY, note="", added=stamp(at), added_by=REMINDER)  # one there stays as it is
        if t.id not in on_today:
            put.append(t.id)
        # an open wait's follow-up still to come takes the reminder's place (release 5.139, decision 588)
        tasks.update_task(conn, settings, t.id, at=at, via=PUT_ON_TODAY, reminder=waits.after_reminder(before, t.id, today, next_reminder(t.id, before, settings, today)))
    # A repeat with no reminder (Clear took this time's) moves on to its next time after today (decision 416).
    waiting = [t for t in before.tasks.values() if t.reminder_repeat and not t.reminder and is_work(t) and t not in due]
    for t in waiting:
        nxt = repeats.following(t.reminder_repeat, t.reminder_until, today, today, _workdays(settings))
        if nxt:
            tasks.update_task(conn, settings, t.id, at=at, via=REPEATS, reminder=nxt)
    problems: list[str] = []
    out = Outcome("", problems)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, problems, [t.id for t in (*due, *waiting)], before, today=True))
    if keep is not None and out.model is not None:
        keep(out.model)
    log.info("reminders put on Today: %s", ", ".join(put) or "none new")
    return [t.id for t in (*due, *waiting)]


# ---- a due task onto Today by itself (release 5.335, the design workspace's docs/mods/work-and-places-plan.md, 1640 to 1652) ----
#: A Today item's ``added_by`` when its task's date put it there.
DUE = DUE_BY
#: How many overdue tasks the first day put on Today (decision 1647), kept in ``app_state``: "" once its line's × is used.
DUE_FIRST = "due_today_first"
#: The most tasks whose own pages are written as they go on Today, or off it. With more (the first day, or after days away: 60 of them
#: reached 96 pages and took 0.9 to 2.1 s at three years of work), only Contents.md is, which lists Today, and the day's
#: work is due again, which writes every page once the computer is idle, or 10 minutes on.
PAGES_AT_ONCE = 10
#: A task that can go on Today by a date (``lists.days_come``), as docs.db has it.
_CAN_COME = """(t.state IN ('Not started', 'In progress') AND coalesce(t.discarded, '') = '' AND NOT t.collection AND NOT t.meeting
  AND coalesce(t.recurrence, '') = '')"""
#: And one of its dates come.
_COME = """((NOT t.project AND coalesce(nullif(t.due, ''), nullif(t.deadline, ''), '9999') <= :day)
  OR EXISTS (SELECT 1 FROM task_dates d WHERE d.task = t.id AND coalesce(d.done, '') = ''
             AND coalesce(nullif(d.end_day, ''), d.start_day) <= :day))"""
#: ``lists.day_picked``: a repeating task's Reminder is a day the owner picked.
_PICKED = """(EXISTS (SELECT 1 FROM waits w WHERE w.task = t.id AND w.ended IS NULL AND w.follow_up = t.reminder)
  OR EXISTS (SELECT 1 FROM agenda_items a WHERE a.subject = t.id AND a.target = :today AND a.closed_by = 'Later'
             AND a.closed >= coalesce((SELECT max(s.at) FROM status_log s WHERE s.task = t.id AND s.field = 'Reminder'), ''))
  OR coalesce((SELECT s.via IN ('Later', 'Log progress', 'Bulk today edit', 'Off Today') OR (s.via GLOB 'C[0-9]*' AND NOT EXISTS (
                 SELECT 1 FROM waits w WHERE w.task = t.id AND w.ended = s.at AND w.reminder_before = t.reminder))
               FROM status_log s WHERE s.task = t.id AND s.field = 'Reminder' ORDER BY s.id DESC LIMIT 1), 0))"""
#: ``lists.due_for_today`` asked of docs.db, so a minute with nothing to add reads no Model: the same rules, so a task that
#: stays off Today (a Parked one, a meeting, one taken off today, one held back) doesn't have a Model read each minute either.
#: Today's items are read once, not once for each due task: a year of them coming back daily is 15,000.
_DUE_NOW = f"""
SELECT 1 FROM tasks t
WHERE {_CAN_COME} AND {_COME}
  AND t.id NOT IN (SELECT a.subject FROM agenda_items a WHERE a.target = :today AND a.subject IS NOT NULL
                   AND (a.closed IS NULL OR (a.closed >= :since AND coalesce(a.closed_by, '') <> :by)))
  AND (coalesce(substr(t.reminder, 1, 10), '') <= :day OR (coalesce(t.reminder_repeat, '') <> '' AND NOT {_PICKED}))
LIMIT 1"""  # noqa: S608 - DocRepo's own SQL; values are parameters
#: ``lists.due_gone`` the same way: a Today item a date put there, its task with no date come now.
_DUE_GONE = f"""
SELECT 1 FROM agenda_items a JOIN tasks t ON t.id = a.subject
WHERE a.target = :today AND a.closed IS NULL AND a.added_by = :by AND t.state <> 'Closed' AND coalesce(t.discarded, '') = ''
  AND NOT ({_CAN_COME} AND {_COME}) AND t.id NOT IN (SELECT value FROM json_each(:now))
LIMIT 1"""  # noqa: S608 - DocRepo's own SQL; values are parameters


def due_waiting(conn: sqlite3.Connection, today: date, settings: Settings) -> bool:
    """Whether a task's date would put it on Today now, or one a date put there should leave it, in two queries."""
    ask = {"day": today.isoformat(), "since": day_began(today, settings), "today": TODAY, "by": DUE}
    return (conn.execute(_DUE_NOW, ask).fetchone() is not None
            or conn.execute(_DUE_GONE, {"day": ask["day"], "today": TODAY, "by": DUE, "now": json.dumps(current.stored(conn))}).fetchone() is not None)


def due_to_today(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, at: datetime,
                 model: Model | None = None, keep: Callable[[Model], object] | None = None) -> list[str]:
    """Decisions 1640 to 1643 and 1652: each task whose date has come (``lists.due_for_today``) goes on Today by itself, as
    an item added by "Due". Nothing on the task changes, so it comes back the next day until it's done or has a new date;
    taken off Today, it stays off for the day. One put there so whose dates have all gone (``lists.due_gone``: a new date, a
    key date done, Parked) leaves it the same way, closed as Removed by "Due" and untold, as its coming was. The first time, how many were overdue is kept for Today's one line about them
    (``DUE_FIRST``, decision 1647). Returns the tasks put there and taken off. ``model`` and ``keep`` are ``reminders_to_today``'s."""
    before = model_now(conn, model)
    today = at.date()
    found = due_for_today(before, today, settings)
    gone = due_gone(before, today, current.stored(conn))
    first = get_state(conn, DUE_FIRST) is None
    if not found and not gone and not first:
        return []
    with transaction(conn):
        for t in found:
            agenda.add_item(conn, subject=t.id, target=TODAY, note="", added=stamp(at), added_by=DUE)
        for a in gone:
            agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=DUE)
        if first:
            set_state(conn, DUE_FIRST, str(_overdue(before, found, today) or ""))
        touched = [*(t.id for t in found), *(a.subject for a in gone if a.subject)]
        many = len(touched) > PAGES_AT_ONCE
        if many:
            set_state(conn, "daily", "")
    if not touched:
        return []
    out = Outcome("")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [] if many else touched, before, today=True))
    if keep is not None and out.model is not None:
        keep(out.model)
    log.info("due put on Today: %d, off it: %d", len(found), len(gone))
    return touched


def _overdue(m: Model, found: Iterable[Task], today: date) -> int:
    """How many of these are overdue: by the Due, else the Deadline (a project's isn't, decision 1642), or by a key date."""
    come = key_dates_come(m, today)
    n = 0
    for t in found:
        due = None if is_project(t) else due_of(t, today)
        n += (due is not None and due.date < today) or any(d.overdue for d in come.get(t.id, ()))
    return n


def later(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, day: date, at: datetime,
          item_id: int | None = None, model: Model | None = None) -> Outcome:
    """Later (decision 417): the task's Reminder set to ``day``, so it comes back on Today then (decision 415). Its Today
    item, when it has one, is taken off Today, closed as "Removed" by "Later"; from Overdue and Next 7 days, the reminder
    keeps it off that list until its day (decision 418)."""
    if day <= at.date():
        raise EditError("Later needs a day after today.")
    before = model_now(conn, model)
    t = before.task(task_id)
    with transaction(conn):
        if item_id is not None:
            agenda.close_item(conn, item_id, how="Removed", closed=stamp(at), closed_by=LATER)
        tasks.update_task(conn, settings, task_id, at=at, via=LATER, reminder=day.isoformat())
        current.put_down(conn, task_id)  # off Now until then (release 5.327, decision 1610)
    off = "off Today" if item_id is not None else "off Today's Overdue and Next 7 days"
    out = Outcome(f"{t.title}: {off} until {long_date(day, at.date())}, when its reminder puts it back on Today.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before, today=True))
    log.info("later: %s until %s", task_id, day.isoformat())
    return out


def undo_later(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, reminder: str | None,
               at: datetime, item_id: int | None = None, model: Model | None = None, now: Sequence[str] = ()) -> Outcome:
    """Later's Undo: the reminder the task had, its Today item open again, and its place on Now, when it was in ``now``
    (``current.stored`` before Later; release 5.327, decision 1610). A Reminder that was a day the owner had picked is one
    still (``lists.day_picked``, release 5.339): its line says Later, not Undo."""
    before = model_now(conn, model)
    t = before.task(task_id)
    picked = bool(t.reminder_repeat and reminder and t.reminder != reminder and day_picked(before, t, before_last=True, besides=item_id))
    with transaction(conn):
        if item_id is not None:
            agenda.reopen_item(conn, item_id)
        tasks.update_task(conn, settings, task_id, at=at, via=LATER if picked else "Undo", reminder=reminder)
        current.restore(conn, now, [task_id])
    out = Outcome("Back on Today, as it was." if item_id is not None else "Back as it was.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before, today=True))
    return out


def edit_today_note(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, item_id: int, note: str, at: datetime,
                    model: Model | None = None) -> Outcome:
    """Change a note's text on Today (mods log round 2, M0040)."""
    before = model_now(conn, model)
    agenda.set_note(conn, item_id, note)
    out = Outcome("Note changed.")
    subject = next((a.subject for a in before.agenda if a.id == item_id), None)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [subject] if subject else [], before, today=True))
    log.info("Today note %d edited", item_id)
    return out


def change_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, at: datetime,
                model: Model | None = None, **changes) -> Outcome:
    """Change a task's fields from the browse tool, such as its title, description or labels. ``model`` is the Model as
    docs.db is now, when the caller has one (release 5.163); the one read after is the outcome's."""
    before = model_now(conn, model)
    logged = tasks.update_task(conn, settings, task_id, at=at, via=BROWSE, **changes)
    moved = tasks.moved_words(logged)
    out = Outcome((f"{len(logged)} change{'s' if len(logged) != 1 else ''} in the history." if logged else "Nothing changed.") + (f" {moved}" if moved else ""), moved=moved)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id, *(f.task for f in logged.followed)], before))
    return out


def mark_reviewed(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, at: datetime,
                  model: Model | None = None) -> Outcome:
    """Mark reviewed, in the weekly review's step 4 (release 5.128, decision 498): the task keeps the time, its facts say
    "Reviewed Fri 13 Nov", and it leaves the step until its interval comes round. Nothing goes into the status log
    (decision 503); Undo is ``set_reviewed``."""
    from docrepo import review

    before = model_now(conn, model)
    if task_id not in before.tasks:
        raise EditError(f"There's no task {task_id}.")
    tasks.set_reviewed(conn, {task_id: stamp(at)})
    out = Outcome("")
    m = hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before))  # read once, after
    t = m.task(task_id)
    weeks = review.interval(m, t, settings.review_weeks)
    nxt = review.next_review(t, weeks) if weeks else None
    again = f" It comes up again in the week of {long_date(nxt, at.date())}." if nxt else ""
    out.message = f"{t.title}: reviewed.{again}"
    log.info("task %s marked reviewed", task_id)
    return out


def set_reviewed(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, reviewed: str | None, at: datetime,
                 model: Model | None = None) -> Outcome:
    """Mark reviewed's Undo (release 5.128): the task's last review as it was before."""
    before = model_now(conn, model)
    tasks.set_reviewed(conn, {task_id: reviewed})
    out = Outcome(f"{before.task(task_id).title}: back to " + (f"reviewed {long_date(to_date(reviewed), at.date())}." if reviewed else "not reviewed yet."))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before))
    return out


def set_states(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, states: dict[str, str], at: datetime,
               model: Model | None = None, now: Sequence[str] = ()) -> Outcome:
    """Set tasks' states from a row's state menu (release 5.76, round 7's item 101, decisions 362 to 364): each change a status
    log line as "Browse tool", as Edit task's are, with no capture, all in one transaction, and the pages written once. A
    whole branch closed at once is one change to take back, and so is its Undo.

    Since release 5.163 (the design workspace's ``docs/mods/one-read-plan.md``, decision 746) it reads docs.db once, after
    the change: ``model`` is the browse tool's shared Model, used as the one from before when docs.db is still as it was
    read (``model_now``), and the Model read after the writes is the outcome's ``model``, for the browse tool to keep.

    ``now``, for its Undo (release 5.327, decision 1610): what was on Now before, for the tasks to go back there."""
    logged = 0
    before = model_now(conn, model)
    with transaction(conn):
        for task_id, state in states.items():
            logged += len(tasks.update_task(conn, settings, task_id, at=at, via=BROWSE, state=state))
        current.restore(conn, now, states)
    out = Outcome(f"{logged} change{'s' if logged != 1 else ''} in the history." if logged else "Nothing changed.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, list(states), before))
    log.info("States set from a row: %d task(s), %d change(s)", len(states), logged)
    return out


def edit_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, at: datetime,
              model: Model | None = None, **values) -> Outcome:
    """Save the Edit task form (mods log round 1, M0008, M0011): every field on one page, in one transaction.

    Only the fields that differ change, each logged as "Browse tool". ``leads`` and ``assignees`` are Who's: someone not on
    the people list is added to it, and a label not there yet is created. A Start left at the day the task was created
    stays unset. ``parents`` puts the task under exactly those tasks (mods log round 2, M0040), as one Parents change.
    ``priority`` (release 5.23) puts it in a bucket ("" for Not ranked), at the bucket's end, when that's a change.
    ``key_dates`` (release 5.31), a list of ``tasks.KeyDateRow``, makes its key dates those, each change logged.
    ``follow`` (release 5.45, decision 184), from the form's chain marks and ↺, says which fields follow its template now.
    ``leave`` (release 5.50, decision 249) names the tasks tied to it that keep their dates.
    ``project`` (release 5.220, decision 971) marks it a project or takes the mark off, after its other fields, so a
    Meeting or Recurrence taken off in the same save lets it be one.

    Since release 5.163 (decision 746) it reads docs.db once, after the change, as ``set_states`` does: ``model`` is the
    Model from before when docs.db is still as it was read, and the Model read after is the outcome's ``model``.
    """
    before = model_now(conn, model)
    with transaction(conn):
        logged, added = _edit(conn, settings, task_id, at, values)
    message = f"{len(logged)} change{'s' if len(logged) != 1 else ''} in the history." if logged else "Nothing changed."
    moved = tasks.moved_words(logged)
    if moved:
        message += f" {moved}"
    if added:
        message += f" Added {', '.join(added)} to the people list."
    out = Outcome(message, moved=moved)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id, *(f.task for f in logged.followed)], before))
    log.info("task %s edited in the browse tool: %d changes", task_id, len(logged))
    return out


def _edit(conn: sqlite3.Connection, settings: Settings, task_id: str, at: datetime, values: dict) -> tuple[tasks.Logged, list[str]]:
    """The change ``edit_task`` makes, in the caller's transaction, with no file written, so it can be rolled back to ask first."""
    added: list[str] = []
    parents = values.pop("parents", None)
    key_dates = values.pop("key_dates", None)
    priority = values.pop("priority", None)
    follow = values.pop("follow", None)
    leave = values.pop("leave", ())
    project = values.pop("project", None)
    with transaction(conn):
        t = tasks.get_task(conn, task_id)
        if values.get("start") == start_of(t).isoformat() and not t.start:
            values.pop("start")
        for name in values.get("labels", ()):
            if conn.execute("SELECT 1 FROM labels WHERE name = ?", (name.strip(),)).fetchone() is None:
                people.add_label(conn, name)
        note = f"Added on {at.date().isoformat()} in the browse tool. Aliases and hours aren't set yet."
        named: dict[str, str] = {}
        for key in ("leads", "assignees"):
            if key in values:
                ids = []
                for w in values[key]:
                    if w.id:
                        ids.append(w.id)
                        continue
                    person_id, new = people.find_or_add(conn, w.name, note)
                    if new:
                        added.append(w.name.strip())
                    ids.append(person_id)
                    named[w.name] = person_id
                values[key] = ids
        if values.get("involvement"):  # someone just added has their Involvement under their name until now
            values["involvement"] = {(role, named.get(p, p)): share for (role, p), share in values["involvement"].items()}
        logged = tasks.update_task(conn, settings, task_id, at=at, via=BROWSE, keep_links=follow is not None, leave=leave, **values)
        if follow is not None:
            logged += tasks.set_links(conn, task_id, follow, at=at, via=BROWSE)
        moved = tasks.set_parents(conn, task_id, parents, at=at, via=BROWSE) if parents is not None else None
        if moved:
            logged.append(moved)
        if priority is not None and priority != (t.priority or ""):
            ranked = priorities.place(conn, task_id, priority, at=at, via=BROWSE)
            if ranked:
                logged.append(ranked)
        if key_dates is not None:
            logged += tasks.set_key_dates(conn, task_id, key_dates, at=at, via=BROWSE, settings=settings, leave=leave)
        if project is not None:
            marked = tasks.set_project(conn, task_id, bool(project), at=at, via=BROWSE)
            if marked:
                logged.append(marked)
    return logged, added


class _Preview(Exception):
    """Raised to roll a question's changes back."""


def _what_moves(conn: sqlite3.Connection, change: Callable[[], tasks.Logged]) -> list[tasks.Followed]:
    """What a change would move, made and then rolled back, so the owner can be asked first (decision 249)."""
    if conn.in_transaction:
        raise RuntimeError("A preview can't run inside another transaction: it couldn't be rolled back on its own.")
    found: list[tasks.Followed] = []
    try:
        with transaction(conn):
            found = list(change().followed)
            raise _Preview
    except _Preview:
        pass
    return found


def edit_moves(conn: sqlite3.Connection, settings: Settings, task_id: str, at: datetime, **values) -> list[tasks.Followed]:
    """What saving Edit task, or Quick edit, would move."""
    return _what_moves(conn, lambda: _edit(conn, settings, task_id, at, dict(values))[0])


def change_moves(conn: sqlite3.Connection, settings: Settings, task_id: str, at: datetime, **changes) -> list[tasks.Followed]:
    """What ``change_task`` would move."""
    return _what_moves(conn, lambda: tasks.update_task(conn, settings, task_id, at=at, via=BROWSE, **changes))


def key_dates_move(conn: sqlite3.Connection, settings: Settings, task_id: str, rows: list[tasks.KeyDateRow], at: datetime) -> list[tasks.Followed]:
    """What ``set_key_dates`` would move."""
    return _what_moves(conn, lambda: tasks.set_key_dates(conn, task_id, rows, at=at, via=BROWSE, settings=settings))


# ---- a what-if, applied (release 5.64, decision 226) ----
def apply_whatif(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, w: whatif.WhatIf, skip: Collection[int],
                 at: datetime) -> Outcome:
    """Review and apply: a what-if's things done, but those unticked (their places in ``skip``) and those whose tasks have changed
    since, made in one transaction, through the same calls as its picture, each in its task's status log as from the what-if."""
    m = Model(conn)
    leave = {*skip, *(i for i, a in enumerate(w.actions) if whatif.stale(m, a))}
    with transaction(conn):
        done = whatif.run(conn, settings, w.actions, at, whatif.via(w.name), leave)
    made = [d for d in done if d is not None and not d.problem]
    failed = [d.problem for d in done if d is not None and d.problem]
    followed = {x for d in made for x in d.followed} - {x for d in made for x in d.changed}
    message = f"Applied {len(made)} change{'' if len(made) == 1 else 's'} from {w.name}. Each is in its task's history."
    if followed:
        message += f" Moved {len(followed)} tied task{'' if len(followed) == 1 else 's'} with them."
    out = Outcome(message)
    if failed:
        out.problems.append(f"{len(failed)} couldn't be made: {' '.join(failed)}")
    write_all_pages(conn, data_root, fs, at, out.problems)
    log.info("what-if applied: %d of %d changes", len(made), len(w.actions))
    return out


# ---- key dates (release 5.31, the key dates plan) ----
def set_key_dates(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, rows: list[tasks.KeyDateRow],
                  at: datetime, leave: Collection[str] = ()) -> Outcome:
    """Make a task's key dates these, in this order, from the browse tool: each change logged as "Browse tool"."""
    logged = tasks.set_key_dates(conn, task_id, rows, at=at, via=BROWSE, settings=settings, leave=leave)
    moved = tasks.moved_words(logged)
    out = Outcome((f"{len(logged)} change{'s' if len(logged) != 1 else ''} in the history." if logged else "Nothing changed.") + (f" {moved}" if moved else ""), moved=moved)
    write_all_pages(conn, data_root, fs, at, out.problems)
    return out


def set_key_date_done(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, key_id: int, done: bool, at: datetime) -> Outcome:
    """A key date's Done tick (decision 148), from Today, the list, the task page or the timeline's card."""
    task_id, logged = tasks.set_key_date_done(conn, key_id, done, at=at, via=BROWSE)
    title = conn.execute("SELECT title FROM tasks WHERE id = ?", (task_id,)).fetchone()["title"]
    out = Outcome(f"{'Done' if done else 'Not done'}: a key date of {title}." if logged else "Nothing changed.")
    write_all_pages(conn, data_root, fs, at, out.problems)
    return out


def key_date_subtask(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, key_id: int, at: datetime) -> Outcome:
    """Make it a subtask (item 61): a subtask of its task, titled with its description, its Start and Due its dates (a
    Deadline when it's ticked as one, Plant event when it's a plant activity); the key date is taken off. Both logged."""
    r = conn.execute("SELECT * FROM task_dates WHERE id = ?", (key_id,)).fetchone()
    if r is None:
        raise EditError(f"There's no key date {key_id}.")
    parent = tasks.get_task(conn, r["task"])
    with transaction(conn):
        end = r["end_day"] or r["start_day"]
        child = tasks.create_task(conn, settings, title=r["description"] or f"{parent.title}: key date", at=at, created_by=BROWSE,
                                  parents=[parent.id], start=r["start_day"], due=end, deadline=end if r["deadline"] else None,
                                  plant_event=bool(r["plant"]))
        if r["done"]:  # a done key date makes a closed subtask, with its day closed
            tasks.update_task(conn, settings, child, at=at, via=BROWSE, state="Closed")
        tasks.set_key_dates(conn, parent.id, [x for x in tasks.key_date_rows(conn, parent.id) if x.id != key_id], at=at, via=BROWSE, settings=settings)
    out = Outcome(f"{child} is a subtask of {parent.title} now, in place of its key date.")
    write_all_pages(conn, data_root, fs, at, out.problems)
    return out


def bulk_edit(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_ids: list[str], edit: bulk.BulkEdit,
              at: datetime) -> Outcome:
    """Edit selected (mods log round 1, M0009): the same change on several tasks, in one transaction."""
    outcomes = bulk.run(conn, settings, task_ids, edit, at, BROWSE)
    out = Outcome(bulk.summary(outcomes, done=True))
    write_all_pages(conn, data_root, fs, at, out.problems)
    log.info("edit selected: %d tasks, %d changes", len(outcomes), sum(len(o.changes) for o in outcomes))
    return out


# ---- the Priorities board and the Activity view (release 5.23) ----
def set_priority(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, bucket: str, before: str | None,
                 at: datetime) -> Outcome:
    """A move on the Priorities board: into ``bucket`` ("" for Not ranked), before the task ``before`` there or at its
    end. A move to another bucket goes into the status log and the pages are written again; a move within one doesn't.
    Since release 5.159 (decision 729) only the pages a priority can reach are written, from the one Model read after the
    change, which is the outcome's ``model``."""
    change = priorities.place(conn, task_id, bucket, before, at=at, via=priorities.VIA)
    title = tasks.get_task(conn, task_id).title
    if change is None:
        return Outcome(f"{title} moved within {priorities.name(bucket)}.")
    out = Outcome(f"{title}: {priorities.name(bucket)}. Its history says so.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], None))
    log.info("task %s priority: %s", task_id, bucket or "not ranked")
    return out


def add_activity_to_agenda(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, target: str, entries: list[tuple[str | None, str]],
                           at: datetime) -> Outcome:
    """The Activity view's Add to agenda (decision 72): each (task, note) as an agenda item on ``target``, or a note alone
    for a task of None. A task already open on that agenda isn't added twice. One transaction."""
    m = Model(conn)
    added: list[str] = []
    skipped: list[str] = []
    refused: list[str] = []  # collections, which aren't put on Today (release 5.167)
    with transaction(conn):
        for subject, note in entries:
            if subject and any(a.subject == subject and not (target == TODAY and a.added_by == DUE_BY) for a in m.open_items_for(target)):
                skipped.append(m.task(subject).title)
                continue
            if subject and target == TODAY and m.task(subject).collection:  # release 5.167, decision 780
                refused.append(m.task(subject).title)
                continue
            agenda.add_item(conn, subject=subject, target=target, note=" ".join(note.split()), added=stamp(at), added_by=activity.VIA)
            added.append(m.task(subject).title if subject else clip_note(note))
    where = "Today" if target == TODAY else f"{m.person_name(target)}'s agenda" if is_person(target) else f"the agenda of {m.target_name(target)}"
    message = f"Added {len(added)} to {where}: {', '.join(added)}." if added else "Nothing added."
    if skipped:
        message += f" Already on it: {', '.join(skipped)}."
    if refused:
        message += f" Not on Today, as a collection isn't work: {', '.join(refused)}."
    out = Outcome(message)
    if added:
        write_all_pages(conn, data_root, fs, at, out.problems)
    log.info("activity view: %d agenda items for %s", len(added), target)
    return out


def clip_note(note: str, limit: int = 40) -> str:
    text = " ".join(note.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


# ---- discarding (mods log round 1, M0021) ----
#: The reason given when none is typed.
DISCARD_REASON = "Made by mistake"


def discard_problem(m: Model, task_id: str, going: Collection[str] = ()) -> str:
    """Why a task can't be discarded, or "": subtasks that aren't discarded, or open items on its own agenda. ``going``: the
    tasks being discarded with it (release 5.339, decision 1713), whose own items go too."""
    t = m.task(task_id)
    if any(not m.task(k).discarded and k not in going for k in m.children_of(task_id)):
        return f"{t.title} has subtasks. Move them somewhere else, or discard them first."
    if any(a.subject not in going for a in m.open_items_for(task_id)):
        return f"{t.title}'s agenda has open items. Mark them Discussed or Remove them first."
    return ""


def discard_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, reason: str, at: datetime,
                 *, all_pages: bool = True) -> Outcome:
    """Discard a task made by mistake. It's hidden from the task tree, the lists, the pickers, search and the capacity
    calendar, and kept in the Discarded view; nothing is deleted. A task with subtasks that aren't discarded, or with open
    items on its own agenda, has to lose them first. It comes off the agendas it's on, as Removed. ``all_pages`` False
    leaves the generated pages to the caller, which takes back several things and writes the pages they touch once
    (release 5.284, ``meeting_file.undo_settle``)."""
    reason = " ".join(reason.split()) or DISCARD_REASON
    with transaction(conn):
        m = Model(conn)
        t = m.tasks.get(task_id)
        if t is None:
            raise EditError(f"There's no task {task_id}.")
        problem = discard_problem(m, task_id)
        if problem:
            raise EditError(problem)
        removed = m.agendas_on(task_id)
        for a in removed:
            agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=BROWSE)
        tasks.set_discarded(conn, settings, task_id, reason, at=at, via=BROWSE)
    off = f" It's off {len(removed)} agenda{'s' if len(removed) > 1 else ''}." if removed else ""
    out = Outcome(f"Discarded {t.title}.{off} It's in the Discarded view, where Bring back restores it.")
    if all_pages:
        write_all_pages(conn, data_root, fs, at, out.problems, [task_id])
    log.info("task %s discarded", task_id)
    return out


def bring_back_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, at: datetime) -> Outcome:
    """Bring a discarded task back, as it was. One whose parents are all discarded waits until one of them is back."""
    m = Model(conn)
    t = m.tasks.get(task_id)
    if t is None:
        raise EditError(f"There's no task {task_id}.")
    parents = m.parents_of(task_id)
    if parents and all(m.task(p).discarded for p in parents):
        raise EditError(f"{t.title}'s parent is discarded too. Bring {m.task(parents[0]).title} back first.")
    tasks.set_discarded(conn, settings, task_id, None, at=at, via=BROWSE)
    out = Outcome(f"Brought back {t.title}.")
    write_all_pages(conn, data_root, fs, at, out.problems, [task_id])
    log.info("task %s brought back", task_id)
    return out


def discard_capture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, reason: str, at: datetime,
                    off_edited_pages: bool = False, *, all_pages: bool = True) -> Outcome:
    """Discard a capture saved by mistake. It leaves its tasks' raw text logs, summaries and files, the Unfiled view and
    search, and is kept in the Discarded view. Its folder and capture.md stay as they are, and changes it made to tasks
    stay in their status logs. Its block comes off its tasks' notes pages (decision 106); a block the owner edited there
    stays, unless ``off_edited_pages`` (the browse tool asks first: ``notes_page.edited_blocks``). Its saved files leave its
    tasks' files too, the files staying in their tasks' Files folders, unless a live capture on the task lists the same
    document or the task has an old version of it (release 5.242, decision 1075: ``Model.copies``); Bring back lists them
    again. ``all_pages`` as ``discard_task``'s."""
    model, stories = stories_for(conn, data_root, at)
    c = model.captures.get(capture_id)
    if c is None:
        raise EditError(f"There's no capture {capture_id}.")
    if c.discarded:
        raise EditError(f"{capture_id} is already discarded.")
    with transaction(conn):
        pages = notes_page.remove_capture(conn, model, stories, capture_id, at, force=off_edited_pages)
        conn.execute("UPDATE captures SET discarded = ?, discard_reason = ? WHERE id = ?",
                     (stamp(at), " ".join(reason.split()) or DISCARD_REASON, capture_id))
    search.index_pages(conn, [t for t, what in pages.items() if what == "removed"])
    kept = [t for t, what in pages.items() if what == "edited"]
    out = Outcome(f"Discarded {capture_id}. Its folder stays; it's in the Discarded view, where Bring back restores it."
                  + (" Its block stays on the notes page, as you'd edited it there." if kept else ""))
    if all_pages:
        write_all_pages(conn, data_root, fs, at, out.problems, list(pages), model)
    log.info("capture %s discarded", capture_id)
    return out


def bring_back_capture(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, at: datetime) -> Outcome:
    c = Model(conn).captures.get(capture_id)
    if c is None or not c.discarded:
        raise EditError(f"{capture_id} isn't discarded.")
    with transaction(conn):
        conn.execute("UPDATE captures SET discarded = NULL, discard_reason = NULL WHERE id = ?", (capture_id,))
    out = Outcome(f"Brought back {capture_id}.")
    back = add_to_pages(conn, data_root, at, [(capture_id, None)], out.problems)  # its block goes back on its tasks' pages
    write_all_pages(conn, data_root, fs, at, out.problems, back)
    log.info("capture %s brought back", capture_id)
    return out


def move_task(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, old_parent: str | None, new_parent: str | None,
              at: datetime) -> Outcome:
    """Move a task under another parent, add a parent, or take it out from under one: the Edit menu's Move…, Put under…,
    Also put under… and Remove from under…, saying which in the mock's words (release 5.118, decision 439)."""
    had = tasks.parent_links(conn, task_id)
    tasks.move_parent(conn, task_id, old_parent, new_parent, at=at, via=BROWSE)
    m = Model(conn)
    out = Outcome(moved_line(m, task_id, old_parent, new_parent, bool(had)))
    write_all_pages(conn, data_root, fs, at, out.problems)
    return out


# ---- Tidy: follow-ups out of their meetings (release 5.142, the notes consolidation plan's decision 612) ----
@dataclass
class Tidy:
    """A follow-up still under the meeting whose notes made it, and the parents Tidy gives it: its others, with the
    meeting's home task added when none of them is the work (decision 610)."""

    task: str
    meeting: str
    parents: list[str]


def meetings_in(m: Model, task_id: str | None) -> list[str]:
    """The live meetings Tidy looks at: on a meeting's page, it and the meetings under it (a series' occurrences); on
    another task's, the meetings under it; with none, every meeting."""
    if task_id is None:
        ids = [t.id for t in m.tasks.values() if t.meeting and not t.discarded]
    else:
        ids = ([task_id] if task_id in m.tasks and m.task(task_id).meeting else []) + m.descendants_of(task_id)
    return [x for x in dict.fromkeys(ids) if x in m.tasks and m.task(x).meeting and not m.task(x).discarded]


def follow_ups_to_tidy(m: Model, meetings: Sequence[str]) -> list[Tidy]:
    """Each live task a meeting's notes made that's still under that meeting (decision 612), oldest first, with where it
    will go: off the meeting, and under its home task unless it has another parent that isn't a meeting. A meeting with
    nothing above it is its own home, so its follow-ups stay. A task the owner put under a meeting by hand isn't one."""
    from docrepo.save import follow_up_home

    out: list[Tidy] = []
    seen: set[str] = set()
    for meeting in meetings:
        notes = {c.id for c in m.captures.values() if c.item == "notes" and c.task == meeting and not c.discarded}
        home = follow_up_home(m, meeting)
        for c in sorted(m.captures.values(), key=lambda c: c.id):
            t = c.created_task
            if c.from_notes not in notes or c.item != "task" or c.discarded or t not in m.tasks or m.task(t).discarded or t in seen:
                continue
            parents = m.parents_of(t)
            if meeting not in parents:
                continue
            rest = [p for p in parents if p != meeting]
            if not any(p in m.tasks and not m.task(p).meeting for p in rest):
                if not home or home == meeting or home == t:
                    continue
                rest.append(home)
            seen.add(t)
            out.append(Tidy(t, meeting, list(dict.fromkeys(rest))))
    return out


def tidy_follow_ups(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, moves: Sequence[Tidy], at: datetime
                    ) -> tuple[Outcome, list[tuple[str, list[tuple[int, str]], list[tuple[int, str]]]]]:
    """Move follow-ups out of their meetings (decision 612), as one change: each a Parents line in its status log as
    "Browse tool". Returns what it said, and each task's parent links before and after, for Undo."""
    undo: list[tuple[str, list[tuple[int, str]], list[tuple[int, str]]]] = []
    with transaction(conn):
        for mv in moves:
            before = tasks.parent_links(conn, mv.task)
            tasks.set_parents(conn, mv.task, mv.parents, at=at, via=BROWSE)
            undo.append((mv.task, before, tasks.parent_links(conn, mv.task)))
    m = Model(conn)
    meetings = list(dict.fromkeys(mv.meeting for mv in moves))
    out_of = m.task(meetings[0]).title if len(meetings) == 1 else f"{len(meetings)} meetings"
    n = len(moves)
    out = Outcome(f"Moved {n} follow-up{'s' if n != 1 else ''} out of {out_of}.")
    write_all_pages(conn, data_root, fs, at, out.problems)
    log.info("tidied %d follow-ups out of %d meetings", n, len(meetings))
    return out, undo


def undo_tidy(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, undo: Sequence[tuple[str, list[tuple[int, str]], list[tuple[int, str]]]],
              at: datetime) -> Outcome:
    """Tidy's Undo (decision 612, as 5.118's): each task back under exactly the parents it had, while they're still what
    Tidy left; one whose parents have changed since stays, and the line says so."""
    back, kept = 0, []
    with transaction(conn):
        for task_id, had, left in reversed(undo):
            try:
                tasks.restore_parents(conn, task_id, had, expect=left, at=at, via=BROWSE)
                back += 1
            except tasks.TaskError:
                kept.append(task_id)
    m = Model(conn)
    words = f"Set back: {back} follow-up{'s' if back != 1 else ''} under {'its meeting' if back == 1 else 'their meetings'} again."
    if kept:
        words += f" {', '.join(m.task(t).title for t in kept if t in m.tasks)} changed since, so stayed."
    out = Outcome(words)
    write_all_pages(conn, data_root, fs, at, out.problems)
    return out


# ---- Tidy the notes (release 5.150, the notes syntax plan's decision 656) ----
def notes_to_tidy(model: Model, stories: Stories, task_ids: Iterable[str]) -> list[page_lines.TidyLine]:
    """Each line on these tasks' pages that Tidy the notes would write otherwise (``page_lines.tidy_lines``), page by page."""
    out: list[page_lines.TidyLine] = []
    for task_id in task_ids:
        t = model.tasks.get(task_id)
        if t is not None and not t.discarded:
            out += page_lines.tidy_lines(model, stories, task_id)
    return out


def tidy_notes(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, chosen: Sequence[page_lines.TidyLine], at: datetime
               ) -> tuple[Outcome, list[tuple[str, str, str]]]:
    """Tidy the notes (decision 656): the chosen lines written as release 5.150 writes them, the pages saved together as
    the owner's edits (the day's version, search, Task.md). A line changed since it was listed stays. Returns what it
    said, and each page before and after, for Undo."""
    m = Model(conn)
    by_page: dict[str, list[page_lines.TidyLine]] = {}
    for t in chosen:
        by_page.setdefault(t.task, []).append(t)
    bodies: dict[str, str] = {}
    undo: list[tuple[str, str, str]] = []
    n = 0
    for task_id, lines in by_page.items():
        before = m.pages.get(task_id, "")
        after, done = page_lines.apply_tidy(before, lines)
        if done:
            bodies[task_id] = after
            undo.append((task_id, before, after))
            n += done
    out = Outcome("")
    if bodies:
        _save_pages(conn, data_root, fs, bodies, at, out)
    pages = len(bodies)
    if n:
        where = m.task(next(iter(bodies))).title + "'s notes" if pages == 1 else f"{pages} pages"
        out.message = f"Tidied {n} line{'s' if n != 1 else ''} on {where}."
    else:
        out.message = "Nothing changed: those lines have changed since."
    log.info("tidied %d lines on %d notes pages", n, pages)
    return out, undo


def undo_tidy_notes(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, undo: Sequence[tuple[str, str, str]], at: datetime) -> Outcome:
    """Tidy's Undo: each page back as it was, while it's still as Tidy left it; one edited since stays, and the line says so."""
    m = Model(conn)
    bodies = {task_id: before for task_id, before, after in undo if m.pages.get(task_id, "") == after}
    kept = [task_id for task_id, _, after in undo if task_id not in bodies]
    out = Outcome("")
    if bodies:
        _save_pages(conn, data_root, fs, bodies, at, out)
    n = len(bodies)
    out.message = f"Set back: {n} page{'s' if n != 1 else ''} as {'it was' if n == 1 else 'they were'}."
    if kept:
        out.message += f" {', '.join(m.task(t).title for t in kept if t in m.tasks)} changed since, so stayed."
    return out


def moved_line(m: Model, task_id: str, old_parent: str | None, new_parent: str | None, had_parents: bool) -> str:
    """What the status line says after a move (the consolidation mock's words, decision 439): "Rigging plan moved from
    under Installation to Reactor impeller upgrade.", "… is under X now, out of Quick tasks.", "… is under X now." (a
    top-level task's first parent), "… is under X too.", "… is no longer under X." or "… is a top-level task now."."""
    name = m.task(task_id).title
    title = lambda p: m.task(p).title  # noqa: E731
    if new_parent is None:
        return f"{name} is no longer under {title(old_parent)}." if m.parents_of(task_id) and old_parent else f"{name} is a top-level task now."
    if old_parent is None:
        return f"{name} is under {title(new_parent)} {'too' if had_parents else 'now'}."
    if quick.is_parent(m.task(old_parent)):
        return f"{name} is under {title(new_parent)} now, out of Quick tasks."
    return f"{name} moved from under {title(old_parent)} to {title(new_parent)}."


def undo_move(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, links: list[tuple[int, str]],
              expect: list[tuple[int, str]], at: datetime) -> Outcome:
    """Undo after a move from the Edit menu (release 5.118, decisions 435 to 438): the task back under exactly the parents it
    had, in its old place (``links``, ``tasks.parent_links`` from before the move), while its links are still ``expect``,
    what the move left. One Parents line in the status log as "Browse tool", so the log keeps both changes."""
    tasks.restore_parents(conn, task_id, links, expect=expect, at=at, via=BROWSE)
    m = Model(conn)
    name, parents = m.task(task_id).title, [m.task(p).title for p in m.parents_of(task_id)]
    where = f"under {' and '.join(parents)} again" if parents else "a top-level task again"
    out = Outcome(f"Set back: {name} is {where}. The history keeps both changes.")
    write_all_pages(conn, data_root, fs, at, out.problems)
    log.info("task %s set back under %d parents", task_id, len(parents))
    return out
