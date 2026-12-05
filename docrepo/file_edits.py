"""Remove from this task and Move to another task (release 5.242, the design workspace's
``docs/mods/group-b-2026-12-03-plan.md``, decisions 1076 to 1080), without Qt.

- **Remove** (1077) takes a file off a task, and keeps every file. A saved file's record goes, with the records of the
  same document's old versions on that task, and each file is renamed into the task's ``Files\\_removed`` folder
  (``captures.REMOVED``), keeping its name, "(2)" when that's taken there. An old version alone goes the same way, its
  saved file staying. A linked file, a link, a folder or an email attachment loses the rows of the live captures on the
  task that list it; no file is touched.
- **Move** (1078) is for a saved file: it's renamed into the other task's ``Files`` folder, and its old versions into that
  task's ``_old versions``, the same records with a new task and, when a name is taken there, a new name.
- **Either way** (the plan's first departure) the live captures on the task that list the document are unlinked, so it
  doesn't come straight back as a linked file or an attachment; it comes off every task of those captures that doesn't
  keep it some other way (its own saved file, another live capture). A document no task holds any more stays in
  DocRepo, under the Documents view's Not filed yet.
- **What follows** (1079): its file, picture and attachment lines come off the notes page of each task it leaves (the
  earlier days' versions keep them), and Move puts one file line on the other task's page under today; its pin comes off
  each task it leaves; and each task's history has a "File" line, by "Browse tool". ``capture.md``, the search entries of
  the document and the captures, and ``document_uses`` stay as they are: none names a task.
- **One change, files last:** the records, pins, history lines and pages in one transaction, then the renames last inside
  it, through ``SafeFS.rename`` (one step, never a copy, never over a file that's there). Any failure, a held file or the
  commit's own, rolls docs.db back and renames the files back (``_moved_back_on_failure``, release 5.206's pattern). A
  file another program holds is refused with nothing changed (``FileHeld``).
- **Undo** (1080), once, within ten seconds: each record, each capture's row in its place, each pin in its place and each
  file back where it was, the same way round; a page only while it's exactly as the change left it.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from docrepo import captures, markup, notes_page, pins, search, tasks
from docrepo.db import transaction
from docrepo.edits import BROWSE, EditError, Outcome, hand_back, model_now, write_touched_pages
from docrepo.file_rows import dated_name
from docrepo.model import Model, SavedCopy
from docrepo.safe_fs import SafeFS, WriteRefused

log = logging.getLogger(__name__)

#: The history's field name for a file taken off a task or moved (decision 1079).
FIELD = "File"
#: The kinds of a task's files that are DocRepo's own, kept in its Files folder.
SAVED_KINDS = ("Saved file", "Old version")


class FileHeld(EditError):
    """A file another program holds (decisions 1079 and 1080): nothing changed, or nothing was undone, and Undo can be
    offered again."""


@dataclass(frozen=True)
class Target:
    """A document on a task, as a file's row shows it."""

    task: str
    document: str
    #: A ``FileEntry``'s kind: "Saved file", "Old version", "Linked file", "Link", "Folder" or "Email attachment".
    kind: str
    #: Its ``saved_copies`` id, for a saved file or an old version.
    copy: int | None = None


@dataclass(frozen=True)
class Link:
    """A ``capture_documents`` row, as it was."""

    capture: str
    document: str
    pos: int
    save_a_copy: bool
    extract: bool


@dataclass
class Plan:
    """What a Remove or a Move will do, worked out from one Model: for the question, and again inside the change."""

    target: Target
    to: str | None             # Move's task; None for Remove
    name: str                  # the file's name as its row shows it (a saved file's without the day it starts with)
    copies: list[SavedCopy]    # the saved file, then the old versions going with it (or the one old version)
    links: list[Link]          # the capture rows going (their places read inside the change)
    leaves: list[str]          # each task the document comes off, the target's task first when it does
    pins: list[tuple[str, int]] = field(default_factory=list)  # (task, place) of each pin coming off, filled by the change


@dataclass
class Done:
    """What Undo needs: the plan; each file's (where it was, where it went); each page's (before, after); and each copy's
    name after the change, by its id."""

    plan: Plan
    files: list[tuple[Path, Path]]
    pages: dict[str, tuple[str, str]]
    names: dict[int, str]


# ---- which file, on which task (decision 1076) ----
def targets(m: Model, document_id: str, scope: Sequence[str], copy_id: int | None = None) -> list[Target]:
    """The rows a file's right-click can take it off. With ``copy_id``, that saved file's or old version's one Target, on its
    own task (when that's in ``scope``). Otherwise, for each task in ``scope`` in order (not a discarded one), the
    document's entry in its files that isn't an old version. Empty when nothing in scope holds it."""
    if copy_id is not None:
        f = next((x for x in m.copies if x.id == copy_id), None)
        if f is None or f.document != document_id or f.task not in scope or f.task not in m.tasks or m.task(f.task).discarded:
            return []
        return [Target(f.task, f.document, "Old version" if f.old else "Saved file", f.id)]
    out: list[Target] = []
    for t in dict.fromkeys(scope):
        if t not in m.tasks or m.task(t).discarded:
            continue
        entry = next((e for e in m.files_of(t) if e.document == document_id and e.kind != "Old version"), None)
        if entry is None:
            continue
        copy = (next((f.id for f in m.copies_of(t) if f.document == document_id and not f.old and f.name == entry.name), None)
                if entry.kind == "Saved file" else None)
        out.append(Target(t, document_id, entry.kind, copy))
    return out


def targets_for_href(m: Model, href: str, scope: Sequence[str]) -> list[Target]:
    """The Targets of a page's file link: ``show:copy:<id>``, ``show:doc:<D>``, ``doc:<D>`` or ``opendoc:<D>``. Anything
    else (a task's link, an ``openurl:`` address typed in notes or a reference field), or a document DocRepo doesn't
    have, gives none."""
    kind, _, rest = href.partition(":")
    if kind == "show":
        what, _, ident = rest.partition(":")
        if what == "copy":
            f = next((x for x in m.copies if str(x.id) == ident), None)
            return targets(m, f.document, scope, f.id) if f is not None else []
        if what != "doc":
            return []
        rest = ident
    elif kind not in ("doc", "opendoc"):
        return []
    return targets(m, rest, scope) if rest in m.documents else []


# ---- the plan ----
def plan_remove(m: Model, target: Target) -> Plan:
    """What Remove from this task will do (decision 1077)."""
    return _plan(m, target, None)


def plan_move(m: Model, target: Target, to: str) -> Plan:
    """What Move to another task will do (decision 1078), or why it can't."""
    if target.kind != "Saved file":
        raise EditError("Only a saved file moves to another task.")
    if to not in m.tasks:
        raise EditError("There's no such task.")
    if to == target.task:
        raise EditError(f"It's on {m.task(to).title} already.")
    if m.task(to).discarded:
        raise EditError(f"{m.task(to).title} is discarded. Bring it back first.")
    if any(f.document == target.document and not f.old for f in m.copies_of(to)):
        raise EditError(f"{m.task(to).title} has this file already. Remove it here instead.")
    return _plan(m, target, to)


def _plan(m: Model, target: Target, to: str | None) -> Plan:
    if target.task not in m.tasks or target.document not in m.documents:
        raise EditError("That file isn't in DocRepo as it was. Look again.")
    title = m.task(target.task).title
    gone = EditError(f"That file isn't on {title} any more.")
    on_task = m.copies_of(target.task)
    if target.kind in SAVED_KINDS:
        copy = next((f for f in on_task if f.id == target.copy and f.document == target.document), None)
        if copy is None or copy.old != (target.kind == "Old version"):
            raise gone
        copies = [copy] if copy.old else [copy, *(f for f in on_task if f.old and f.document == target.document)]
        name = dated_name(copy.name)[1]
    else:
        if not any(e.document == target.document and e.kind == target.kind for e in m.files_of(target.task)):
            raise gone
        copies, name = [], m.documents[target.document].name
    # The captures on the task that list it are unlinked, unless only an old version goes (its saved file stays).
    listing = [] if target.kind == "Old version" else [c for c in m.notes_of(target.task) if target.document in c.document_ids]
    links = [Link(c.id, target.document, 0, d.save_a_copy, d.extract) for c in listing for d in c.documents if d.document == target.document]
    moving, unlinked = {f.id for f in copies}, {c.id for c in listing}
    leaves = []
    for t in dict.fromkeys([target.task, *(t for c in listing for t in m.capture_tasks(c))]):
        if t == to or t not in m.tasks:
            continue
        kept = (any(f.document == target.document and f.id not in moving for f in m.copies_of(t))
                or any(target.document in c.document_ids and c.id not in unlinked for c in m.notes_of(t)))
        if not kept:
            leaves.append(t)
    return Plan(target, to, name, copies, links, leaves)


# ---- the words (decision 1076, the plan's Words) ----
def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def words(m: Model, plan: Plan, here: str) -> tuple[str, str, str]:
    """The question's title, its sentence and its yes button. ``here`` is the task the question is asked from."""
    t = plan.target
    title = m.task(t.task).title
    extra = ""
    olds = len(plan.copies) - 1 if t.kind == "Saved file" else 0
    if olds:
        extra += " Its old version goes with it." if olds == 1 else f" Its {olds} old versions go with it."
    others = [m.task(x).title for x in plan.leaves if x != t.task and x in m.tasks and not m.task(x).discarded]
    if others:
        brought = "the same capture brought it there" if len({x.capture for x in plan.links}) == 1 else "the same captures brought it there"
        extra += f" It comes off {_and(others)} too: {brought}."
    if plan.to is not None:
        to = m.task(plan.to).title
        return f"Move to {to}?", f"{plan.name} moves from {title}'s Files folder to {to}'s.{extra}", "Move"
    lead = {
        "Linked file": f"{plan.name} comes off {title}. The file stays where it is.",
        "Folder": f"{plan.name} comes off {title}. The folder stays where it is.",
        "Link": f"The link comes off {title}.",
        "Email attachment": f"{plan.name} comes off {title}. It stays with its email, in the email's capture.",
    }.get(t.kind, f"{plan.name} comes off {title}. Its file is kept in the task's Files\\_removed folder, never deleted.")
    return f"Remove from {title}?", lead + extra, "Remove"


# ---- the notes pages (decision 1079) ----
def without_file(page: str, document_id: str) -> str:
    """The page without the document's lines: each file, picture and attachment line of it, with a picture's or an
    attachment's description item under it, and each day heading left with nothing under it by that. The owner's own
    lines stay. A page with none comes back unchanged."""
    if not page:
        return page
    raw, read = page.split("\n"), notes_page.lines_of(page)
    drop: set[int] = set()
    for i, x in enumerate(read):
        if x.kind in ("file", "picture", "attachment") and x.ref == document_id:
            drop.add(i)
            nxt = read[i + 1] if x.kind != "file" and i + 1 < len(read) else None
            under = markup.LIST_LINE.match(nxt.text) if nxt is not None and nxt.kind == "text" else None
            if under and len(under.group(1)) // 2 + 1 == x.level + 1:
                drop.add(i + 1)
    if not drop:
        return page
    days = [i for i, x in enumerate(read) if x.kind == "heading" and notes_page.day_of(x.text)]
    for n, h in enumerate(days):
        section = range(h + 1, days[n + 1] if n + 1 < len(days) else len(raw))
        if any(i in drop for i in section) and all(i in drop or not raw[i].strip() for i in section):
            drop.update([h, *section])
    return "\n".join(x for i, x in enumerate(raw) if i not in drop)


def _file_line(m: Model, document_id: str) -> str:
    """The line a capture's block gives a file (``notes_page.block``): "File: name, description"."""
    d = m.documents[document_id]
    return notes_page.file_line(f"File: {d.name}" + (f", {d.description}" if d.description else ""), document_id)


# ---- the change ----
def remove(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, target: Target, at: datetime, model: Model | None = None) -> Outcome:
    """Remove from this task (decisions 1077 and 1079). Its ``undo`` is a ``Done``."""
    return _change(conn, data_root, fs, target, None, at, model)


def move(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, target: Target, to: str, at: datetime, model: Model | None = None) -> Outcome:
    """Move to another task (decisions 1078 and 1079). Its ``undo`` is a ``Done``."""
    return _change(conn, data_root, fs, target, to, at, model)


def _files(data_root: Path, task_id: str, old: bool = False) -> Path:
    folder = data_root / "Tasks" / task_id / "Files"
    return folder / captures.OLD_VERSIONS if old else folder


def _rename(fs: SafeFS, source: Path, target: Path, shown: str, held: str) -> None:
    """One file renamed, a held one refused in ``held``'s words. ``WriteRefused`` (a place outside DocRepo's) goes up as it
    is; a target that's come since is a refusal too."""
    try:
        fs.rename(source, target)
    except (WriteRefused, FileNotFoundError):
        raise
    except FileExistsError as e:
        raise EditError(f"A file named {target.name} came into its folder just now, so nothing changed. Try again.") from e
    except OSError as e:
        log.warning("a file couldn't be renamed: %s", type(e).__name__)
        raise FileHeld(held.format(shown)) from e


def _change(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, target: Target, to: str | None, at: datetime,
            model: Model | None) -> Outcome:
    before = model_now(conn, model)
    plan = plan_move(before, target, to) if to is not None else plan_remove(before, target)
    doc, title = target.document, before.task(target.task).title
    # The pages: the document's lines off each task it leaves; Move's file line on the other task's page, under today.
    pages: dict[str, tuple[str, str]] = {}
    for t in plan.leaves:
        was = notes_page.get(conn, t)
        now = without_file(was, doc)
        if now != was:
            pages[t] = (was, now)
    if to is not None:
        was = notes_page.get(conn, to)
        if doc not in notes_page.document_ids(was):
            pages[to] = (was, notes_page.add_block(was, [_file_line(before, doc)], at.date(), True))
    # The renames, worked out before anything changes: each name free in its new folder, and among the names chosen.
    problems: list[str] = []
    renames: list[tuple[SavedCopy, Path, Path]] = []
    names: dict[int, str] = {}
    taken: dict[Path, set[str]] = {}
    for f in plan.copies:
        source = _files(data_root, f.task, f.old) / f.name
        shown = dated_name(f.name)[1]
        if to is None:
            folder = _files(data_root, f.task) / captures.REMOVED
            pool = taken.setdefault(folder, captures.folder_names(folder))
        else:
            folder = _files(data_root, to, f.old)
            pool = taken.setdefault(folder, (captures.old_versions_taken if f.old else captures.files_taken)(conn, data_root, to))
        name = captures.free_name(f.name, pool)
        pool.add(name)
        names[f.id] = name
        if not source.exists():
            if to is not None:
                raise EditError(f"{shown} isn't in its Files folder, so it wasn't moved.")
            problems.append(f"{shown} wasn't in its Files folder, so nothing was moved.")
            continue
        renames.append((f, source, folder / name))
    lines = _history(before, plan)
    moved: list[tuple[Path, Path]] = []
    with _moved_back_on_failure(fs, data_root, moved), transaction(conn):
        for f in plan.copies:
            if to is None:
                conn.execute("DELETE FROM saved_copies WHERE id = ?", (f.id,))
            else:
                conn.execute("UPDATE saved_copies SET task = ?, name = ? WHERE id = ?", (to, names[f.id], f.id))
        rows = [conn.execute("SELECT * FROM capture_documents WHERE capture = ? AND document = ?", (x.capture, x.document)).fetchone()
                for x in plan.links]
        plan.links = [Link(r["capture"], r["document"], r["pos"], bool(r["save_a_copy"]), bool(r["extract"])) for r in rows if r is not None]
        for x in plan.links:
            conn.execute("DELETE FROM capture_documents WHERE capture = ? AND document = ?", (x.capture, x.document))
        plan.pins = []
        for t in plan.leaves:
            have = pins.pins_of(conn, t)
            if doc in have:
                plan.pins.append((t, have.index(doc)))
                pins.set_pinned(conn, t, doc, False)
        for t, changes in lines.items():
            tasks.record(conn, t, at, BROWSE, changes)
        for t, (_, body) in pages.items():
            notes_page.put(conn, t, body, at, by_owner=True)
        for f, source, went in renames:  # last: a held file, or the commit's own failure, moves them all back
            _rename(fs, source, went, dated_name(f.name)[1], "{} is open in another program, so nothing changed. Close it and try again.")
            moved.append((source, went))
    search.index_pages(conn, list(pages))
    if to is not None:
        out = Outcome(f"Moved {plan.name} to {before.task(to).title}.")
    elif plan.copies and renames:
        out = Outcome(f"Removed {plan.name} from {title}. Its file is in Files\\_removed.")
    else:
        out = Outcome(f"Removed {plan.name} from {title}.")
    out.problems += problems
    touched = list(dict.fromkeys([target.task, *plan.leaves, *([to] if to else [])]))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, touched, before))
    out.undo = Done(plan, list(moved), pages, names)
    log.info("file %s %s %s", doc, "moved from" if to else "removed from", target.task)
    return out


def _history(m: Model, plan: Plan) -> dict[str, list[tasks.Change]]:
    """The "File" lines of a change (decision 1079), by task."""
    t, name = plan.target, plan.name
    out: dict[str, list[tasks.Change]] = {}
    if plan.to is not None:
        out[t.task] = [tasks.Change(FIELD, name, f"Moved to {m.task(plan.to).title}")]
        out[plan.to] = [tasks.Change(FIELD, None, f"{name}, moved from {m.task(t.task).title}")]
    for x in plan.leaves or [t.task]:  # an old version alone leaves nothing, but goes from its task
        out.setdefault(x, [tasks.Change(FIELD, name, "Removed")])
    return out


# ---- Undo (decision 1080) ----
def undo(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, done: Done, at: datetime) -> Outcome:
    """Everything a Remove or a Move did, back: checked first, changing nothing; then one transaction with the renames back
    last. A file not where the change put it undoes nothing; a held file undoes nothing and raises ``FileHeld``, so Undo
    can be offered again; a name taken since gives "(2)"; a page changed since keeps the change."""
    plan, before = done.plan, Model(conn)
    t, to, doc = plan.target, plan.to, plan.target.document
    title = before.task(t.task).title if t.task in before.tasks else t.task
    where = "Files\\_removed" if to is None else f"{before.task(to).title if to in before.tasks else to}'s Files folder"
    renamed = {went for _, went in done.files}
    for _, went in done.files:
        if not went.exists():
            raise EditError(f"{dated_name(went.name)[1]} isn't in {where} any more, so Undo can't put it back.")
    if to is not None:
        for f in plan.copies:
            r = conn.execute("SELECT task FROM saved_copies WHERE id = ?", (f.id,)).fetchone()
            if r is None or r["task"] != to:
                raise EditError(f"{plan.name} isn't on {before.task(to).title} any more, so Undo can't put it back.")
    said: list[str] = []
    back_names: dict[int, str] = {}
    renames: list[tuple[Path, Path]] = []
    taken: dict[Path, set[str]] = {}
    for f in plan.copies:
        folder = _files(data_root, t.task, f.old)
        if folder not in taken:
            records = {r["name"] for r in conn.execute("SELECT name FROM saved_copies WHERE task = ? AND old = ?", (t.task, int(f.old)))}
            taken[folder] = captures.folder_names(folder) | records
        name = captures.free_name(f.name, taken[folder])
        taken[folder].add(name)
        back_names[f.id] = name
        if name != f.name:
            said.append(f"{dated_name(f.name)[1]} came back as {name}, as a file of its name is in its folder now.")
        went = (_files(data_root, f.task) / captures.REMOVED if to is None else _files(data_root, to, f.old)) / done.names[f.id]
        if went in renamed:  # a file that wasn't in its folder at the change wasn't moved, and has nothing to come back
            renames.append((went, folder / name))
    lines: dict[str, list[tasks.Change]] = {}
    if to is not None:
        lines[t.task] = [tasks.Change(FIELD, f"Moved to {before.task(to).title}", plan.name)]
        lines[to] = [tasks.Change(FIELD, plan.name, f"Moved back to {title}")]
    for x in plan.leaves or [t.task]:
        lines.setdefault(x, [tasks.Change(FIELD, "Removed", plan.name)])
    put_back: list[str] = []
    moved: list[tuple[Path, Path]] = []
    with _moved_back_on_failure(fs, data_root, moved), transaction(conn):
        for f in plan.copies:
            if to is not None:
                conn.execute("UPDATE saved_copies SET task = ?, name = ? WHERE id = ?", (t.task, back_names[f.id], f.id))
            elif conn.execute("SELECT 1 FROM saved_copies WHERE id = ?", (f.id,)).fetchone() is None:
                conn.execute("INSERT INTO saved_copies (id, task, name, document, from_capture, replaced, old) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (f.id, f.task, back_names[f.id], f.document, f.from_capture, f.replaced, int(f.old)))
            else:
                conn.execute("INSERT INTO saved_copies (task, name, document, from_capture, replaced, old) VALUES (?, ?, ?, ?, ?, ?)",
                             (f.task, back_names[f.id], f.document, f.from_capture, f.replaced, int(f.old)))
        for x in plan.links:
            conn.execute("INSERT OR IGNORE INTO capture_documents (capture, document, pos, save_a_copy, extract) VALUES (?, ?, ?, ?, ?)",
                         (x.capture, x.document, x.pos, int(x.save_a_copy), int(x.extract)))
        for task_id, place in plan.pins:
            pins.pin_at(conn, task_id, doc, place)
        for task_id, changes in lines.items():
            tasks.record(conn, task_id, at, BROWSE, changes)
        for task_id, (was, now) in done.pages.items():
            if notes_page.get(conn, task_id) == now:
                notes_page.put(conn, task_id, was, at, by_owner=True)
                put_back.append(task_id)
            else:
                name = before.task(task_id).title if task_id in before.tasks else task_id
                said.append(f"{name}'s notes page has changed since, so " + ("the File line Move put there stays." if task_id == to
                                                                             else "its File line wasn't put back."))
        for went, was in renames:  # last, and moved back again on any failure
            _rename(fs, went, was, dated_name(went.name)[1], "{} is open in another program. Close it, then Undo.")
            moved.append((went, was))
    search.index_pages(conn, put_back)
    head = "Moved back" if to is not None else "Put back"
    out = Outcome(f"{head}: {plan.name} is on {title} again." + "".join(f" {x}" for x in said))
    touched = list(dict.fromkeys([t.task, *plan.leaves, *([to] if to else [])]))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, touched, before))
    log.info("file %s put back on %s", doc, t.task)
    return out


@contextmanager
def _moved_back_on_failure(fs: SafeFS, data_root: Path, moved: list[tuple[Path, Path]]) -> Iterator[None]:
    """Around a change's transaction, as the save's ``_put_back_on_failure`` (release 5.206): any exception, an EditError
    or not, the commit's included, renames each file back, the last first, before it goes on. One that still can't go
    back is named in an EditError, where it is and where it belongs, as docs.db, rolled back, says it's where it was."""
    try:
        yield
    except BaseException as e:
        stuck = []
        for source, target in reversed(moved):
            try:
                fs.rename(target, source)
            except OSError as err:
                log.warning("a file couldn't go back: %s", type(err).__name__)
                stuck.append((source, target))
        moved.clear()
        if stuck and isinstance(e, Exception):
            said = str(e) if isinstance(e, EditError) else f"The change failed ({type(e).__name__}), so nothing changed."
            where = " ".join(f"{target.name} couldn't go back: it's at {target.relative_to(data_root)}, and belongs at "
                             f"{source.relative_to(data_root)}; move it back by hand." for source, target in stuck)
            raise EditError(f"{said} {where}") from e
        raise
