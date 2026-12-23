"""The meeting workspace's rules, without Qt (release 5.314; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 6, decisions 1510 to 1520; its mock ``docs/ui-design/meeting-workspace-mock/``).

**What's kept.** ``Workspace`` holds what the owner has done with one proposals file: whether each row is approved and their
words for it, the follow-ups they added, the **blocks** (each one task to be made from the follow-ups in it) and the
**parents** to make that blocks go under. ``save`` keeps it whole in ``app_state`` as it's changed, under the file's digest
(``meeting_file.WORKSPACE_KEY``), and ``load`` gives it back, so the window can close at any time. What the Settle
proposals window kept before release 5.314 (its choices, merges and added follow-ups) is read once, when nothing's kept here
yet.

**A block** (decision 1516) holds None for each thing the owner hasn't changed; ``Groups.view`` says what stands then: the
first follow-up's words, the owner they share, their soonest due, the first one's parent, and notes of each one's words,
background and cited turns. Two owners and none picked: the first's stands, and the clash is said (``View.clash``).

**Moves** (1517) are ``Groups.move``, ``suggest``, ``ungroup`` and the edits; each keeps what stood before it, the last twenty,
for ``undo``. A block that loses its last follow-up goes. **Parents** (1519) are chosen with ``put_under``: a loop is refused
as it's picked (``GroupError``), and one no block uses isn't made (``used``).

**Handed to Settle** (``hand``, 1520): a plain yes or no for every row, a block of one as that row's own edits, two or more as
a ``Merge``, a follow-up in no block as a task of its own, and the parents. ``meeting_file.settle`` makes them.

The proposals' words are data: nothing here reads them as anything else. Nothing here writes a file.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from docrepo import meeting_file, save
from docrepo.db import get_state, set_state
from docrepo.meeting_file import TOP, WORKSPACE_KEY, Choice, Merge, Parent, Settled, added_proposal, cites_of, said_in, starting
from docrepo.meeting_record import Proposal, ProposalsReport
from docrepo.model import Model
from docrepo.sort_apply import _listed, _n

FORMAT = "docrepo-meeting-workspace-1"
#: How many moves Undo takes back.
UNDO_MOVES = 20
#: Where a follow-up can be moved, beside a block: a block of its own, and out of any.
NEW, OUT = "new", "out"
_BLOCK_ID = re.compile(r"B(\d{1,4})")
_PARENT_ID = re.compile(r"N(\d{1,4})")
#: A merge's or a row's edits from the old window that a block has no field for, carried through to Settle.
_CARRIED = ("people", "more_info", "background")


class GroupError(Exception):
    """Something the owner asked for that can't be, in words."""


@dataclass
class Block:
    """One task to be made: its ID ("B1"), its follow-ups in order, and what the owner has changed, None until they do.
    ``owner`` is a People ID or "" for no one; ``due`` ISO or "" for none; ``under`` a task's ID, a parent's to make ("N1")
    or ``meeting_file.TOP``. ``suggested`` until it's touched. ``carried`` is what the Settle proposals window kept that a
    block has no field for."""

    id: str
    rows: list[str]
    name: str | None = None
    owner: str | None = None
    due: str | None = None
    under: str | None = None
    notes: str | None = None
    suggested: bool = False
    carried: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class View:
    """A block as it stands, the owner's changes over what its follow-ups give. ``clash`` is the owners its follow-ups had
    when they differ and none was picked, by their People IDs."""

    name: str
    owner: str
    due: str
    under: str
    notes: str
    clash: tuple[str, ...] = ()


@dataclass
class Workspace:
    """What the owner has done with a proposals file (this module's docstring says each)."""

    choices: dict[str, Choice] = field(default_factory=dict)
    added: list[Choice] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    parents: list[Parent] = field(default_factory=list)


@dataclass(frozen=True)
class Handed:
    """What Make tasks gives ``meeting_file.settle``."""

    choices: dict[str, Choice]
    merges: list[Merge]
    added: list[Choice]
    parents: list[Parent]


def _next(prefix: str, ids: Iterable[str]) -> str:
    numbers = [int(x[1:]) for x in ids if x[:1] == prefix and x[1:].isdigit()]
    return f"{prefix}{max(numbers, default=0) + 1}"


def _one(text: str | None) -> str:
    return " ".join((text or "").split())


# ---- what's kept ----
def dumps(ws: Workspace) -> str:
    return json.dumps({"format": FORMAT, "choices": [asdict(c) for c in ws.choices.values()], "added": [asdict(c) for c in ws.added],
                       "blocks": [asdict(b) for b in ws.blocks], "parents": [asdict(p) for p in ws.parents]}, ensure_ascii=False)


def _block_of(d: Any) -> Block | None:
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not _BLOCK_ID.fullmatch(d["id"]):
        return None
    rows = d.get("rows")
    if not isinstance(rows, list) or not rows or not all(isinstance(x, str) and x for x in rows):
        return None
    b = Block(d["id"], list(dict.fromkeys(rows)), suggested=d.get("suggested") is True)
    for name in ("name", "owner", "due", "under", "notes"):
        if isinstance(d.get(name), str):
            setattr(b, name, d[name])
    if isinstance(d.get("carried"), dict):
        b.carried = {k: v for k, v in d["carried"].items() if k in _CARRIED}
    return b


def loads(raw: str | None) -> Workspace | None:
    """A workspace as it was kept; None when nothing is, or it can't be read. A part of the wrong shape is left out."""
    try:
        data = json.loads(raw) if raw else None
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return None

    def listed(name: str) -> list[Any]:
        return data[name] if isinstance(data.get(name), list) else []

    choices = [c for d in listed("choices") if (c := meeting_file._choice_of(d)) is not None]
    added = [c for d in listed("added") if (c := meeting_file._choice_of(d)) is not None and meeting_file.is_added(c.id)]
    parents = [Parent(d["id"], d["name"], d["under"]) for d in listed("parents")
               if isinstance(d, dict) and all(isinstance(d.get(k), str) for k in ("id", "name", "under")) and _PARENT_ID.fullmatch(d["id"])]
    return Workspace({c.id: c for c in choices}, added, [b for d in listed("blocks") if (b := _block_of(d)) is not None], parents)


def save_workspace(conn: sqlite3.Connection, digest: str, ws: Workspace) -> None:
    set_state(conn, WORKSPACE_KEY + digest, dumps(ws))


def load(conn: sqlite3.Connection, digest: str, report: ProposalsReport, mode: str) -> Workspace:
    """What's kept for a proposals file, a row with nothing kept, or kept with no choice by an older version, as it starts
    (decision 1510). With nothing kept here, what the Settle proposals window had kept is read into it."""
    starts = starting(report, mode)
    ws = loads(get_state(conn, WORKSPACE_KEY + digest))
    if ws is None:
        ws = _from_before(starts, meeting_file.load_choices(conn, digest), meeting_file.load_added(conn, digest),
                          meeting_file.load_merges(conn, digest))
    return _fitted(ws, report, starts)


def of_settled(settled: Settled, report: ProposalsReport, mode: str) -> Workspace:
    """The workspace as it was when its tasks were made, to look at (decision 1509): the one kept with the settle, or the
    choices of one from before release 5.314."""
    starts = starting(report, mode)
    ws = loads(settled.blocks) or _from_before(starts, {c.id: c for c in settled.choices}, settled.added, settled.merges)
    return _fitted(ws, report, starts)


def _fitted(ws: Workspace, report: ProposalsReport, starts: Mapping[str, Choice]) -> Workspace:
    """A workspace fitted to the proposals as they're read now: every row offered has a choice, and a block holds only
    follow-ups that are offered, approved and in no other."""
    offered = {p.id for p in report.offered()}
    ws.choices = {x: replace(c, accepted=starts[x].accepted if c.accepted is None else c.accepted, reason="")
                  for x in starts for c in [ws.choices.get(x) or starts[x]]}
    ws.added = [replace(c, accepted=c.accepted is not False, reason="") for c in {c.id: c for c in ws.added if c.id not in offered}.values()]
    taken: set[str] = set()
    ups = {p.id for p in report.offered("follow-up")} | {c.id for c in ws.added}
    approved = {x for x, c in ws.choices.items() if c.accepted} | {c.id for c in ws.added if c.accepted}
    for b in ws.blocks:
        b.rows = [x for x in b.rows if x in ups and x in approved and x not in taken]
        taken |= set(b.rows)
    ws.blocks = [b for b in ws.blocks if b.rows]
    ids = {p.id for p in ws.parents}
    for b in ws.blocks:
        if b.under is not None and _PARENT_ID.fullmatch(b.under) and b.under not in ids:
            b.under = None
    return ws


def _from_before(starts: Mapping[str, Choice], choices: Mapping[str, Choice], added: Sequence[Choice], merges: Sequence[Merge]) -> Workspace:
    """The Settle proposals window's choices, merges and added follow-ups (until release 5.314) as a workspace: a merge
    accepted is a block, one rejected leaves its follow-ups out."""
    ws = Workspace(dict(choices), list(added))
    for g in merges:
        for x in g.rows:
            if x in starts:
                ws.choices[x] = replace(g.before.get(x) or ws.choices.get(x) or Choice(x), accepted=g.choice.accepted is not False)
        if g.choice.accepted is False:
            continue
        c = g.choice
        carried = {k: v for k in _CARRIED if (v := getattr(c, k)) is not None}
        # "" was the meeting's home task: the first follow-up's own Under, unless it had one
        ws.blocks.append(Block(_next("B", (b.id for b in ws.blocks)), list(g.rows), c.text, c.owner, c.due, c.task or None, c.notes,
                               carried=carried))
    return ws


# ---- the groups ----
class Groups:
    """A workspace being worked on: its rows' values, its moves and their Undo. The window saves it after each change
    (``save_workspace``)."""

    def __init__(self, ws: Workspace, report: ProposalsReport, model: Model, meeting_id: str) -> None:
        self.ws, self.report, self.meeting = ws, report, meeting_id
        self.proposals: dict[str, Proposal] = {p.id: p for p in report.offered()}
        self.follow_ups = [p.id for p in report.offered("follow-up")]
        self.others = [p.id for kind in ("decision", "question", "spelling") for p in report.offered(kind)]
        self.history: list[str] = []
        self.use(model)

    def use(self, model: Model) -> None:
        """Read tasks and People from this Model from here on (the window's, read once a drawing)."""
        self.model = model
        self.home = save.follow_up_home(model, self.meeting) or ""

    # ---- rows ----
    def order(self) -> list[str]:
        """Every follow-up, the file's and then the owner's own."""
        return [*self.follow_ups, *(c.id for c in self.ws.added)]

    def choice(self, row: str) -> Choice:
        if meeting_file.is_added(row):
            return next(c for c in self.ws.added if c.id == row)
        return self.ws.choices[row]

    def proposal(self, row: str) -> Proposal:
        return self.proposals.get(row) or added_proposal(Choice(row))

    def words(self, row: str) -> str:
        c, p = self.choice(row), self.proposal(row)
        return _one(p.text if c.text is None else c.text)

    def owner(self, row: str) -> str:
        c = self.choice(row)
        return (self.proposal(row).owner_id or "") if c.owner is None else c.owner

    def due(self, row: str) -> str:
        c = self.choice(row)
        return (self.proposal(row).due or "") if c.due is None else c.due

    def under(self, row: str) -> str:
        """Where a follow-up's own task goes: the owner's pick, the open task its proposal names, or the meeting's home."""
        c, p = self.choice(row), self.proposal(row)
        if c.task:
            return c.task
        return p.task if c.task is None and p.task and meeting_file._open(self.model, p.task) else self.home

    def approved(self, row: str) -> bool:
        return self.choice(row).accepted is True

    def approve(self, row: str, on: bool) -> None:
        """Approve a row, or leave it out: a follow-up left out leaves its block too. A question needs someone to ask."""
        if on and self.needs_person(row):
            raise GroupError("Pick who the question is for: they aren't someone People has once.")
        self.choice(row).accepted = on
        if not on:
            for b in self.ws.blocks:
                b.rows = [x for x in b.rows if x != row]
            self._prune()

    def needs_person(self, row: str) -> bool:
        p, c = self.proposal(row), self.choice(row)
        return p.kind == "question" and ((p.person_id if c.person is None else c.person) or "") not in self.model.people

    def add(self, words: str) -> str:
        """A follow-up of the owner's own (decision 1480), approved; its row's ID."""
        words = _one(words)
        if not words:
            raise GroupError("A follow-up needs its words.")
        c = Choice(meeting_file.next_added_id(self.ws.added), True, text=words)
        self.ws.added.append(c)
        return c.id

    def left_out(self) -> list[str]:
        return [x for x in self.order() if not self.approved(x)]

    def ready(self) -> list[str]:
        """The follow-ups approved, in order."""
        return [x for x in self.order() if self.approved(x)]

    def loose(self) -> list[str]:
        """The follow-ups approved that are in no block: each becomes a task of its own."""
        held = {x for b in self.ws.blocks for x in b.rows}
        return [x for x in self.ready() if x not in held]

    # ---- blocks ----
    def block(self, block_id: str) -> Block:
        found = next((b for b in self.ws.blocks if b.id == block_id), None)
        if found is None:
            raise GroupError("That task isn't there any more.")
        return found

    def holding(self, row: str) -> Block | None:
        return next((b for b in self.ws.blocks if row in b.rows), None)

    def number(self, block: Block) -> int:
        """A block's number, its place among them: the keys 1 to 9 send to it."""
        return self.ws.blocks.index(block) + 1

    def notes_of(self, rows: Sequence[str]) -> str:
        """The notes that stand until they're edited: each follow-up's words, its background under it, and the turns it
        cites."""
        out = []
        for x in rows:
            p, c = self.proposal(x), self.choice(x)
            why, cited = cites_of(_one(p.background if c.background is None else c.background))
            said = " ".join("Notes" if y == "N" else y for y in said_in([p.cites, cited]))
            said = f" ({said})" if said else ""
            out.append(f"- {self.words(x)}" + ("" if why else said))
            if why:
                out.append(f"  - {why}{said}")
        return "\n".join(out)

    def view(self, block: Block) -> View:
        """A block as it stands (decision 1516)."""
        owners = list(dict.fromkeys(o for x in block.rows if (o := self.owner(x))))
        dues = sorted(d for x in block.rows if (d := self.due(x)))
        return View(name=self.words(block.rows[0]) if block.name is None else block.name,
                    owner=(owners[0] if owners else "") if block.owner is None else block.owner,
                    due=(dues[0] if dues else "") if block.due is None else block.due,
                    under=self.under(block.rows[0]) if block.under is None else block.under,
                    notes=self.notes_of(block.rows) if block.notes is None else block.notes,
                    clash=tuple(owners) if block.owner is None and len(owners) > 1 else ())

    def clash_words(self, view: View) -> str:
        """"Tom's and Priya's: pick who has it"; "" with no clash."""
        names = [self.first_name(x) for x in view.clash]
        return f"{_listed([f'{n}{chr(39)}s' for n in names])}: pick who has it" if names else ""

    def first_name(self, person: str) -> str:
        """A person's first name, or their whole name when someone else at this meeting has the same one."""
        full = self.model.person_name(person)
        first = full.split()[0] if full.split() else full
        others = {self.model.person_name(o) for x in self.order() if (o := self.owner(x)) and o != person}
        return full if any(o.split()[:1] == [first] for o in others) else first

    # ---- moves, each undone ----
    def _keep(self) -> None:
        self.history.append(json.dumps({"blocks": [asdict(b) for b in self.ws.blocks], "parents": [asdict(p) for p in self.ws.parents]}))
        del self.history[:-UNDO_MOVES]

    def undo(self) -> bool:
        """The last move or change of a block taken back; False when there's none. A follow-up left out since isn't put
        back in a block."""
        if not self.history:
            return False
        data = json.loads(self.history.pop())
        self.ws.blocks = [Block(**b) for b in data["blocks"]]
        self.ws.parents = [Parent(**p) for p in data["parents"]]
        for b in self.ws.blocks:
            b.rows = [x for x in b.rows if self.approved(x)]
        self._prune()
        return True

    def _prune(self) -> None:
        self.ws.blocks = [b for b in self.ws.blocks if b.rows]

    def _new(self, rows: list[str], suggested: bool = False) -> Block:
        used = [b.id for b in self.ws.blocks] + [b["id"] for h in self.history for b in json.loads(h)["blocks"]]
        b = Block(_next("B", used), rows, suggested=suggested)
        self.ws.blocks.append(b)
        return b

    def move(self, rows: Sequence[str], to: str) -> Block | None:
        """Follow-ups moved together to a block, to a new one (``NEW``) or out of theirs (``OUT``); the block they're in now,
        or None. A move that changes nothing isn't one."""
        rows = [x for x in dict.fromkeys(rows) if x in self.order() and self.approved(x)]
        if to not in (NEW, OUT):
            target = self.block(to)
            rows = [x for x in rows if x not in target.rows]
        elif to == OUT:
            rows = [x for x in rows if self.holding(x) is not None]
        if not rows:
            return None
        self._keep()
        for b in self.ws.blocks:
            if any(x in b.rows for x in rows):
                b.suggested = False
            b.rows = [x for x in b.rows if x not in rows]
        self._prune()
        if to == OUT:
            return None
        if to == NEW:
            return self._new(rows)
        target = self.block(to)
        if target.notes is not None:  # notes the owner has edited keep every follow-up put in after
            target.notes = "\n".join(x for x in (target.notes.rstrip("\n"), self.notes_of(rows)) if x)
        target.rows += rows
        target.suggested = False
        return target

    def suggest(self) -> int:
        """Groups of the follow-ups in no block (decision 1515): those with the same parent and the same owner; one with no
        owner joins the first such group with its parent, or others like it. Only groups of two or more; how many."""
        groups: dict[tuple[str, str], list[str]] = {}
        loose = self.loose()
        for x in loose:
            if self.owner(x):
                groups.setdefault((self.under(x), self.owner(x)), []).append(x)
        for x in loose:
            if not self.owner(x):
                up = self.under(x)
                key = next((k for k in groups if k[0] == up), (up, ""))
                groups.setdefault(key, []).append(x)
        found = [rows for rows in groups.values() if len(rows) > 1]
        if found:
            self._keep()
            for rows in found:
                self._new(rows, suggested=True)
        return len(found)

    def ungroup(self) -> None:
        if self.ws.blocks:
            self._keep()
            self.ws.blocks = []

    def edit(self, block_id: str, name: str, value: str) -> bool:
        """A block's name, owner, due or notes changed by the owner; False when it already said so. A name or notes emptied
        go back to what its follow-ups give."""
        b = self.block(block_id)
        if name == "name":
            value = _one(value)
        if name not in ("name", "owner", "due", "notes"):
            raise GroupError(f"A task to make has no {name}.")
        now, view = getattr(b, name), self.view(b)
        new = None if name in ("name", "notes") and not value.strip() else value
        picked = name == "owner" and bool(view.clash)  # the owner shown, picked, settles whose it is
        if new == now or (now is None and value == getattr(view, name) and not picked):
            return False
        self._keep()
        setattr(b, name, new)
        b.suggested = False
        return True

    # ---- parents to make ----
    def parent(self, parent_id: str) -> Parent | None:
        return next((p for p in self.ws.parents if p.id == parent_id), None)

    def chain(self, under: str) -> list[str]:
        """What a block goes under, lowest first: the parents to make, then the task they go under, if any."""
        out: list[str] = []
        while under and under != TOP and under not in out:
            out.append(under)
            p = self.parent(under)
            under = p.under if p is not None else ""
        return out

    def put_under(self, block_id: str, makes: Sequence[str], end: str) -> bool:
        """A block put under a chain (decision 1519): ``makes``, the names of parents to make, lowest first, then ``end``, a
        task's ID, another parent's ("N1") or ``TOP``. A parent the block has already keeps its place in other blocks when
        its name is the same. Refused, with nothing changed, when a parent would be under itself."""
        b = self.block(block_id)
        end = end or TOP
        if end != TOP and self.parent(end) is None and not meeting_file._open(self.model, end):
            raise GroupError("That task isn't open, so nothing can go under it.")
        names = [_one(x) for x in makes]
        if any(not x for x in names):
            raise GroupError("A task to make needs a name.")
        had = [p for x in self.chain(self.view(b).under) if (p := self.parent(x)) is not None]
        was = (dumps(self.ws), b.under)
        self._keep()
        up = "" if end == TOP else end
        for name in reversed(names):
            p = next((x for x in had if x.name == name and x.id != end), None)
            if p is None:
                p = Parent(_next("N", [x.id for x in self.ws.parents] + self._kept_parents()), name)
                self.ws.parents.append(p)
            else:
                had.remove(p)
            p.under = up
            up = p.id
        b.under = up or TOP
        if any(self._loops(p.id) for p in self.ws.parents):
            self.undo()
            raise GroupError("That would put a task under itself.")
        if (dumps(self.ws), b.under) == was:
            self.history.pop()
            return False
        b.suggested = False
        return True

    def _kept_parents(self) -> list[str]:
        return [p["id"] for h in self.history for p in json.loads(h)["parents"]]

    def _loops(self, start: str) -> bool:
        seen, here = {start}, self.parent(start)
        while here is not None and here.under:
            if here.under in seen:
                return True
            seen.add(here.under)
            here = self.parent(here.under)
        return False

    def used(self) -> list[Parent]:
        """The parents a block goes under, in the order made; one no block uses isn't made."""
        reached = {x for b in self.ws.blocks for x in self.chain(self.view(b).under)}
        return [p for p in self.ws.parents if p.id in reached]

    def offered_parents(self, block_id: str) -> list[Parent]:
        """The parents other blocks are making, for this block's Under."""
        own = set(self.chain(self.view(self.block(block_id)).under))
        return [p for p in self.used() if p.id not in own]

    def path(self, under: str) -> list[tuple[str, bool]]:
        """What stands above, top down: each task's title or parent's name, and whether it's one to make."""
        out: list[tuple[str, bool]] = []
        for x in reversed(self.chain(under)):
            p = self.parent(x)
            out.append((p.name, True) if p is not None else (self.model.tasks[x].title if x in self.model.tasks else x, False))
        return out

    # ---- counts and what's made ----
    def tasks(self) -> int:
        return len(self.ws.blocks) + len(self.loose())

    def counts_words(self) -> str:
        """Screen's foot: "14 approved, 9 left out", of the follow-ups, then the decisions, questions and spellings."""
        ready, out = len(self.ready()), len(self.left_out())
        said = f"{ready:,} approved, {out:,} left out"
        if self.others:
            n = sum(1 for x in self.others if self.approved(x))
            said += f". Also approved: {n:,} of {len(self.others):,} from this meeting"
        return said

    def make_words(self) -> str:
        """The button's words: "Make 6 tasks and 2 parents"."""
        n = self.tasks()
        if not n:
            others = sum(1 for x in self.others if self.approved(x))
            return f"File {_n(others, 'approved item')}, no tasks" if others else "Finish with nothing made"
        parents = len(self.used())
        return f"Make {_n(n, 'task')}" + (f" and {_n(parents, 'parent')}" if parents else "")

    def blank_due(self) -> list[str]:
        """The blocks whose Due isn't a date, by number: Make tasks waits on them."""
        return [str(self.number(b)) for b in self.ws.blocks if (d := self.view(b).due) and not meeting_file._is_date(d)]

    def hand(self) -> Handed:
        """The workspace as ``meeting_file.settle`` takes it (decision 1520). What a block shows is what's handed over: its
        owner, due and Under as they stand, not left for Settle to work out again."""
        choices = {x: replace(c, accepted=c.accepted is True, reason="") for x, c in self.ws.choices.items()}
        added = {c.id: replace(c, accepted=c.accepted is True, reason="") for c in self.ws.added}
        merges: list[Merge] = []
        for b in self.ws.blocks:
            v = self.view(b)
            edits: dict[str, Any] = {**b.carried, "owner": v.owner, "due": v.due, "task": v.under or None, "notes": b.notes}
            if len(b.rows) == 1:
                x = b.rows[0]
                into = added if x in added else choices
                into[x] = replace(into[x], text=v.name if b.name is not None else into[x].text, **edits)
            else:
                mid = f"M{b.id[1:]}"
                merges.append(Merge(mid, list(b.rows), {x: replace(added.get(x) or choices[x]) for x in b.rows},
                                    Choice(mid, True, text=v.name, **edits)))
        return Handed(choices, merges, list(added.values()), [replace(p) for p in self.used()])
