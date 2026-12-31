"""Every meeting has a place (release 5.343, the design workspace's docs/mods/work-and-places-plan.md, decisions 1730 to 1741),
without Qt: which meetings have none (``kinds.placeless``, listed by ``Model.unfiled_meetings``), filing one, and where its
follow-ups go.

- **File under…** (``file_under``, decisions 1732 and 1733): a meeting put under an item, in place of any discarded one it was
  under, with the tasks its notes made that are still directly under it, or under Quick tasks and nothing else. One Undo.
- **At Save** (``asked``, ``place_at_save``, decisions 1735 and 1736): notes on a meeting with no place that make a task naming
  no ``#`` task. The capture window asks where they go (``ui/meeting_place.py``) and keeps the answer on the draft; with no
  answer they go in Quick tasks, never under the meeting.
- **Move follow-ups out of meetings** (decisions 612, 1738 and 1739; moved here from ``edits.py``, which keeps the names):
  every task directly under a one-off meeting or an occurrence, those its notes made first and ticked, those put there by
  hand after them, each with where it will go.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import items, notes_page, quick, tasks, transcripts
from docrepo.config import Settings
from docrepo.db import transaction
from docrepo.kinds import is_line, is_occurrence, meeting_day
from docrepo.safe_fs import SafeFS

if TYPE_CHECKING:
    from docrepo.edits import Outcome
    from docrepo.model import Model, Task
    from docrepo.save import CaptureDraft

log = logging.getLogger(__name__)

#: The command's name, on a row, its menu and its page's bar (decision 1732), and its tooltip.
FILE_UNDER = "File under…"
FILE_TIP = "Put this meeting under the project or task it belongs to, and the tasks its notes made with it"
#: The Unfiled view's head over the meetings, when there are any (decision 1731).
HEAD = "Meetings with no project or task"

#: How many meetings Discard's question names before "and 4 more".
NAMED = 6

#: A task's parent links before a change and after it, for Undo (``tasks.parent_links``).
Moved = tuple[str, list[tuple[int, str]], list[tuple[int, str]]]


# ---- the tasks a meeting's notes made ----
def made_by(m: Model, meeting_id: str) -> list[str]:
    """The live tasks a meeting's notes made, wherever they are now, oldest first: those of its captures (its notes, or the
    one holding its transcript: ``transcripts.holders``), then those made by a tile on its notes page (decision 1737). A
    tile's task doesn't say which page made it, so one another meeting's page or notes have too is neither's."""
    from docrepo.edits import TILE_VIA

    notes = {c.id for c in transcripts.holders(m, meeting_id)}
    made = [c.created_task for c in sorted(m.captures.values(), key=lambda c: c.id)
            if c.from_notes in notes and c.item == "task" and not c.discarded and c.created_task]
    tiles = [x for x in _task_lines(m, meeting_id) if x in m.tasks and m.tasks[x].created_by == TILE_VIA]
    if tiles:
        others = [x for x, body in m.pages.items() if x != meeting_id and x in m.tasks and m.tasks[x].meeting and any(t in body for t in tiles)]
        theirs = {t for x in others for t in _task_lines(m, x)} | {c.created_task for c in m.captures.values() if c.from_notes not in notes}
        made += [x for x in tiles if x not in theirs]
    return [x for x in dict.fromkeys(made) if x in m.tasks and not m.tasks[x].discarded]


def _task_lines(m: Model, page: str) -> list[str]:
    """The tasks a notes page has lines of their own for."""
    return [x.ref for x in map(notes_page.read_line, (m.pages.get(page) or "").split("\n")) if x.kind == "task"]


# ---- File under… (decisions 1732 and 1733) ----
def can_file_under(m: Model, meeting_id: str, task_id: str) -> bool:
    """Whether File under… offers a task for this meeting: any item but a one-off meeting or an occurrence, and what's under
    the meeting. The list leaves out the closed and discarded itself."""
    t = m.tasks.get(task_id)
    return t is not None and not t.discarded and task_id != meeting_id and is_line(m, t) and task_id not in m.descendants_of(meeting_id)


def going_with(m: Model, meeting_id: str, target: str) -> list[str]:
    """The follow-ups filed with a meeting (decision 1733): tasks its notes made that are still directly under it and nothing
    else, or under Quick tasks and nothing else. One the owner put anywhere else stays."""
    out = []
    for x in made_by(m, meeting_id):
        parents = m.parents_of(x)
        waiting = len(parents) == 1 and (parents[0] == meeting_id or quick.is_parent(m.tasks[parents[0]]))
        if waiting and x != target and target not in m.descendants_of(x):
            out.append(x)
    return out


def file_records(conn: sqlite3.Connection, meeting_id: str, going: Sequence[str], target: str, at: datetime, via: str) -> list[Moved]:
    """The records of a filing, inside the caller's transaction: the meeting under ``target``, in place of any discarded
    parent, and ``going`` with it. Returns each one's links before and after. Nothing changed when it can't be done."""
    moved: list[Moved] = []
    for x in (meeting_id, *going):
        before = tasks.parent_links(conn, x)
        tasks.set_parents(conn, x, [target], at=at, via=via)
        moved.append((x, before, tasks.parent_links(conn, x)))
    return moved


def _follow_ups(n: int) -> str:
    return f"{n} follow-up{'s' if n != 1 else ''}"


def file_under(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, meeting_id: str, target: str, at: datetime,
               model: Model | None = None) -> Outcome:
    """File under… (decision 1732): a meeting with no place, under the item picked, with its follow-ups (1733). The outcome's
    ``undo`` is for ``undo_file``."""
    from docrepo.edits import BROWSE, EditError, Outcome, hand_back, model_now, write_touched_pages
    from docrepo.kinds import placeless

    m = model_now(conn, model)
    t = m.tasks.get(meeting_id)
    if t is None or not placeless(m, t):
        raise EditError(f"{t.title if t else meeting_id} isn't a meeting with no project or task any more, so it wasn't filed.")
    if not can_file_under(m, meeting_id, target):
        raise EditError(f"{m.tasks[target].title if target in m.tasks else target} can't take the meeting: pick a project, a task or a collection.")
    going = going_with(m, meeting_id, target)
    with transaction(conn):
        moved = file_records(conn, meeting_id, going, target, at, BROWSE)
    out = Outcome(f"Filed {t.title} under {m.tasks[target].title}" + (f", with its {_follow_ups(len(going))}." if going else "."), undo=moved)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [meeting_id, *going, target], m))
    log.info("meeting %s filed under %s, with %d follow-ups", meeting_id, target, len(going))
    return out


def undo_file(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, moved: Sequence[Moved], at: datetime,
              model: Model | None = None) -> Outcome:
    """File under…'s Undo: the meeting and each follow-up back under exactly the parents they had, one changed since left as
    it is, and said. Refused, changing nothing, when the meeting or where it was filed has been discarded since."""
    from docrepo.edits import EditError, Outcome, hand_back, model_now, write_touched_pages

    before = model_now(conn, model)
    for x in (moved[0][0], *(p for _, p in moved[0][2])):
        t = tasks.get_task(conn, x)
        if t.discarded:
            raise EditError(f"{t.title} has been discarded since, so nothing was undone.")
    back, kept = _put_back(conn, moved, at)
    first = moved[0][0]
    title = tasks.get_task(conn, first).title
    n = len([x for x in back if x != first])
    words = (f"Undone: {title} is where it was" if first in back else f"{title} has moved since, so it stayed") + (f", with its {_follow_ups(n)}." if n else ".")
    out = Outcome(words + _changed(conn, [x for x in kept if x != first]))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x, _had, _left in moved], before))
    return out


def _put_back(conn: sqlite3.Connection, moved: Sequence[Moved], at: datetime) -> tuple[list[str], list[str]]:
    """Each task back under the links it had, the last moved first: those put back, and those changed since, a parent it
    had discarded since among them (``tasks.restore_parents``)."""
    from docrepo.edits import BROWSE

    back, kept = [], []
    with transaction(conn):
        for task_id, had, left in reversed(moved):
            try:
                if tasks.get_task(conn, task_id).discarded:
                    raise tasks.TaskError("discarded since")
                tasks.restore_parents(conn, task_id, had, expect=left, at=at, via=BROWSE)
                back.append(task_id)
            except tasks.TaskError:
                kept.append(task_id)
    return back, kept


def _changed(conn: sqlite3.Connection, kept: Sequence[str]) -> str:
    return f" {', '.join(tasks.get_task(conn, x).title for x in kept)} changed since, so stayed." if kept else ""


def _held(m: Model, k: str, today: date) -> bool:
    """A one-off meeting or an occurrence whose day has come: a one-off's is before today, an occurrence's today or before."""
    t = m.task(k)
    if not is_meeting_record(m, t):
        return False
    return "" < meeting_day(t) <= today.isoformat() if is_occurrence(m, t) else bool(m.meeting_held(t, today))


def in_its_series(m: Model, k: str, task_id: str, today: date) -> bool:
    """Whether a meeting under ``task_id`` is an occurrence already held that's under its regular meeting too, so discarding
    the task leaves it there (decision 1740)."""
    series = [p for p in m.parents_of(k) if p != task_id and m.task(p).meeting and m.task(p).recurrence and not m.task(p).collection]
    return bool(series) and _held(m, k, today)


def _held_under(m: Model, task_id: str, today: date) -> list[str]:
    """The held meetings under a task, newest first."""
    return sorted((k for k in m.children_of(task_id) if _held(m, k, today)), key=lambda k: (meeting_day(m.task(k)), k), reverse=True)


def placeless_after(m: Model, task_id: str, today: date) -> list[str]:
    """The meetings Unfiled will list once this task is discarded (decision 1740): the held ones under it with nothing else
    live above them, but for those closed by hand, which Unfiled leaves out."""
    return [k for k in _held_under(m, task_id, today) if m.parents_of(k) == [task_id] and m.task(k).state != "Closed"]


def discard_words(m: Model, task_id: str, today: date) -> str:
    """What Discard's question adds for the held meetings under the task (decision 1740): the names of those Unfiled will
    list, then how many closed ones stay without being listed, then the ones that have another place. "" with none."""
    held = _held_under(m, task_id, today)
    left = placeless_after(m, task_id, today)
    closed = [x for x in held if m.parents_of(x) == [task_id] and x not in left]
    placed = [x for x in held if x not in left and x not in closed]
    said = []
    if left:
        shown = [m.task(x).title for x in left[:NAMED]]
        more = len(left) - len(shown)
        names = "".join(f"\n  {x}" for x in [*shown, *([f"and {more} more"] if more else [])])
        said.append(("One meeting under it was held and stays, listed in Unfiled until you file it. Bring back puts it back under it." if len(left) == 1 else
                     f"{len(left)} meetings under it were held and stay, listed in Unfiled until you file them. Bring back puts them back under it.") + names)
    if closed:
        one = len(closed) == 1
        said.append(f"{'One' if one and not left else len(closed)} closed meeting{'' if one else 's'} under it stay{'s' if one else ''}{' too' if left else ''}, "
                    f"and {'isn' if one else 'aren'}'t listed in Unfiled." + ("" if left else f" Bring back puts {'it' if one else 'them'} back under it."))
    if len(placed) == 1:
        said.append(f"{m.task(placed[0]).title} stays under {' and '.join(m.task(p).title for p in m.parents_of(placed[0]) if p != task_id)}.")
    elif placed:
        said.append(f"{len(placed)} meetings under it stay in the other places they have, such as their regular meeting.")
    return "\n".join(said)


def is_meeting_record(m: Model, t: Task) -> bool:
    """A live meeting that isn't an item: a one-off, or an occurrence."""
    return not t.discarded and t.meeting and not is_line(m, t)


# ---- at Save (decisions 1735 and 1736) ----
@dataclass(frozen=True)
class Asked:
    """A task the notes will make with nowhere to go: its name, and how deep it's listed (1 under another of them)."""

    title: str
    depth: int = 0


def without_a_place(reading: items.Reading | None) -> list[Asked]:
    """The tasks a meeting's notes make that name no ``#`` task and no parent, so they'd go to the meeting's home (decision 610), with the
    tasks listed under them, which go wherever they do. Empty when every one has a place."""
    out: list[Asked] = []
    depth: dict[str, int] = {}
    for it in reading.items if reading else []:
        if it.kind != "task" or not it.on or it.problem:
            continue
        above = [w.ref for w in it.where if w.kind == "item" and w.ref in depth]
        if goes_home(it, reading):
            depth[it.key] = 0
        elif above:
            depth[it.key] = depth[above[0]] + 1
        else:
            continue
        out.append(Asked(it.title or items.KIND_NAMES["task"], depth[it.key]))
    return out


def parents_named(reading: items.Reading | None, it: items.Item | None = None) -> list[str]:
    """The parents a ticked ``**parent,`` line gives a task item, on its line or listed under it, or with ``it`` None the
    ones it gives the meeting itself."""
    def mine(p: items.Item) -> bool:
        return any(w.kind == "home" if it is None else w.kind == "item" and w.ref == it.key for w in p.where)

    return list(dict.fromkeys(x for p in (reading.items if reading else [])
                              if p.kind == "param" and p.op and p.op.task_field == "parents" and p.value and p.on and not p.problem and mine(p)
                              for x in p.value.changes.get("parents", ())))


def goes_home(it: items.Item, reading: items.Reading) -> bool:
    """Whether a task item goes to the meeting's home: no ``#`` task of its own (decision 610), and no ``**parent,`` either."""
    return (it.kind == "task" and it.on and any(w.kind == "home" for w in it.where) and not any(w.kind == "task" for w in it.where)
            and not parents_named(reading, it))


def place_named(m: Model, reading: items.Reading | None, meeting_id: str | None) -> str | None:
    """The place a ``**parent,`` line of the notes gives the meeting itself, for its follow-ups too: the first parent named
    that is one, or that has one above it (another meeting's home). None when none does, or it's under this meeting."""
    from docrepo.save import follow_up_place

    below = {meeting_id, *m.descendants_of(meeting_id)} if meeting_id in m.tasks else set()
    homes = (follow_up_place(m, x) for x in parents_named(reading) if x not in below)
    return next((x for x in homes if x and x not in below), None)


def asked(m: Model, settings: Settings, draft: CaptureDraft, today: date) -> list[Asked]:
    """What Save asks about (decision 1735): the tasks these notes make with nowhere to go. None unless it's meeting notes on a
    meeting with no place, or on a new one with no item picked; a chain of items to make above it is its place, and so is
    a parent its notes name for it (``**parent,`` on a line of its own)."""
    from docrepo import save

    if not draft.meeting or draft.chain or save.follow_up_place(m, draft.task) is not None:
        return []
    reading = save.read_draft(m, settings, draft, today)
    return [] if place_named(m, reading, draft.task) else without_a_place(reading)


def to_file(m: Model, draft: CaptureDraft) -> str | None:
    """The meeting File the meeting there too files: the topmost one above these notes, which has no place, or None for the new
    one Save makes."""
    from docrepo.save import follow_up_home

    return follow_up_home(m, draft.task)


@dataclass
class Placed:
    """Where a save's follow-ups went, when the meeting had no place: the item, what was filed, and anything said."""

    home: str
    quick: bool = False
    filed: str | None = None
    with_it: list[str] | None = None
    problem: str = ""


def place_at_save(conn: sqlite3.Connection, settings: Settings, m: Model, draft: CaptureDraft, meeting_id: str, at: datetime,
                  via: str, reading: items.Reading | None = None) -> Placed:
    """Where a meeting with no place puts the follow-ups its notes are about to make, inside the save's transaction: the item
    the owner picked at Save, the meeting filed there too when that was ticked (with the follow-ups it already had, 1733), or
    Quick tasks (decision 1736). A parent the notes name for the meeting is its place, whatever else was said; the save
    puts the meeting under it with the notes' other fields. ``m`` is the Model from before the save, ``meeting_id`` the topmost meeting."""
    named = place_named(m, reading, meeting_id)
    if named:
        return Placed(named)
    target = draft.follow_ups_under
    picked = conn.execute("SELECT title, discarded, meeting, collection, recurrence FROM tasks WHERE id = ?", (target,)).fetchone() if target else None
    if target and (picked is None or picked["discarded"] or (picked["meeting"] and not picked["collection"] and not picked["recurrence"])):
        gone = picked["title"] if picked else target
        return Placed(quick.ensure_parent(conn, settings, at), quick=True, problem=f"{gone} can't take the follow-ups any more, so they're in Quick tasks.")
    if not target:
        return Placed(quick.ensure_parent(conn, settings, at), quick=True)
    out = Placed(target)
    if draft.file_meeting and target != meeting_id and target not in tasks.descendant_ids(conn, meeting_id):
        out.with_it = going_with(m, meeting_id, target) if meeting_id in m.tasks else []
        file_records(conn, meeting_id, out.with_it, target, at, via)
        out.filed = meeting_id
    return out


# ---- Move follow-ups out of meetings (decisions 612, 1738 and 1739) ----
@dataclass
class Tidy:
    """A task directly under a meeting, and where it goes: its other parents, with the meeting's home added when none of them is
    the work (decision 610). ``quick``: with nowhere to go, Quick tasks, made if it isn't there. ``by_hand``: the owner put it
    under the meeting; its notes didn't make it (decision 1738)."""

    task: str
    meeting: str
    parents: list[str]
    quick: bool = False
    by_hand: bool = False
    #: The part of ``parents`` that's the meeting's home, or was picked: what another pick takes the place of.
    home: tuple[str, ...] = ()

    @property
    def ticked(self) -> bool:
        """Whether its row starts ticked (decisions 1738 and 1739)."""
        return not self.by_hand and not self.quick

    def under(self, picked: str) -> Tidy:
        """The same task going under the item picked with Under…, beside any other work it's under already."""
        kept = [p for p in self.parents if p not in self.home]
        return Tidy(self.task, self.meeting, list(dict.fromkeys([*kept, picked])), by_hand=self.by_hand, home=(picked,))


def meetings_in(m: Model, task_id: str | None) -> list[str]:
    """The live meetings Tidy looks at: on a meeting's page, it and the meetings under it (a series' occurrences); on
    another task's, the meetings under it; with none, every meeting."""
    if task_id is None:
        ids = [t.id for t in m.tasks.values() if t.meeting and not t.discarded]
    else:
        ids = ([task_id] if task_id in m.tasks and m.task(task_id).meeting else []) + m.descendants_of(task_id)
    return [x for x in dict.fromkeys(ids) if x in m.tasks and m.task(x).meeting and not m.task(x).discarded]


def _movable(m: Model, t: Task) -> bool:
    return not t.discarded and is_line(m, t)


def follow_ups_to_tidy(m: Model, meetings: Sequence[str]) -> list[Tidy]:
    """Every live task directly under a one-off meeting or an occurrence (decision 1738), with where it will go (1739): first
    those the meetings' notes made, meeting by meeting, oldest first, then those put there by hand. One under a regular
    meeting is under an item, so it isn't listed; nor is a meeting."""
    from docrepo.save import follow_up_place

    found: list[Tidy] = []
    seen: set[str] = set()
    for meeting in meetings:
        if is_line(m, m.task(meeting)):
            continue
        here = [x for x in m.children_of(meeting) if _movable(m, m.task(x))]
        made = [x for x in made_by(m, meeting) if x in here]
        home = follow_up_place(m, meeting)
        for t in (*made, *(x for x in here if x not in made)):
            if t in seen:
                continue
            seen.add(t)
            rest = [p for p in m.parents_of(t) if p != meeting]
            mv = Tidy(t, meeting, list(dict.fromkeys(rest)), by_hand=t not in made)
            if not any(is_line(m, m.task(p)) for p in rest):
                if home is None or home == t:
                    mv.quick = True
                else:
                    mv.parents, mv.home = list(dict.fromkeys([*rest, home])), (home,)
            found.append(mv)
    return [x for x in found if not x.by_hand] + [x for x in found if x.by_hand]


def tidy_follow_ups(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, moves: Sequence[Tidy], at: datetime,
                    settings: Settings | None = None) -> tuple[Outcome, list[Moved]]:
    """Move tasks out of their meetings (decision 612), as one change: each a Parents line in its status log as
    "Browse tool". Returns what it said, and each task's parent links before and after, for Undo."""
    from docrepo.edits import BROWSE, Outcome, write_all_pages
    from docrepo.model import Model

    undo: list[Moved] = []
    with transaction(conn):
        for mv in moves:
            before = tasks.parent_links(conn, mv.task)
            parents = [*mv.parents, quick.ensure_parent(conn, settings or Settings(), at)] if mv.quick else mv.parents
            tasks.set_parents(conn, mv.task, parents, at=at, via=BROWSE)
            undo.append((mv.task, before, tasks.parent_links(conn, mv.task)))
    m = Model(conn)
    meetings = list(dict.fromkeys(mv.meeting for mv in moves))
    out_of = m.task(meetings[0]).title if len(meetings) == 1 else f"{len(meetings)} meetings"
    what = "task" if any(mv.by_hand for mv in moves) else "follow-up"
    n = len(moves)
    out = Outcome(f"Moved {n} {what}{'s' if n != 1 else ''} out of {out_of}.")
    write_all_pages(conn, data_root, fs, at, out.problems)
    log.info("tidied %d follow-ups out of %d meetings", n, len(meetings))
    return out, undo


def undo_tidy(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, undo: Sequence[Moved], at: datetime) -> Outcome:
    """Tidy's Undo (decision 612, as 5.118's): each task back under exactly the parents it had, while they're still what
    Tidy left; one whose parents have changed since stays, and the line says so."""
    from docrepo.edits import Outcome, write_all_pages

    back, kept = _put_back(conn, undo, at)
    n = len(back)
    out = Outcome(f"Set back: {_follow_ups(n)} under {'its meeting' if n == 1 else 'their meetings'} again." + _changed(conn, list(reversed(kept))))
    write_all_pages(conn, data_root, fs, at, out.problems)
    return out
