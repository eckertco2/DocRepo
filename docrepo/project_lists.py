"""Projects seen and found (release 5.221, the design workspace's docs/mods/project-plan.md, decisions 988 to 992): what the
task tree's Choose projects and Projects only show, and the projects first wherever a task is picked. Nothing here touches
Qt, so the fast run tests it; the task tree's controls are ``docrepo/ui/lists/choose_projects.py``.

- **The tree's order** (``tree_order``): every task once, depth first from the top-level tasks, as the task tree lists them.
- **Projects first** (992, ``projects_then_tops``): before anything's typed, the task picker, the ``#`` list and Search
  everything's ``#`` list the open projects in the tree's order, at any depth, then the other top-level tasks; each place
  keeps its own test of what's open.
- **Projects only** (990, ``projects_only``): the task tree's rows, as its filters left them, with only the projects, each
  under its nearest project shown above it (as ``Model.project_of`` finds it), the rest at the top in the tree's order.
- **Choose projects** (988, ``can_choose``): a tick box on every task that's a project, or has a task under it and can be one.
- **Its hints** (989, ``hints``): beside an unticked box, "looks like a project" when the task has two or more live tasks in
  its work (``Model.work_of``: under it, stopping at a project below) and at least one sign: an email on it or its work;
  three or more files; or updates (Latest update's changes, or Update captures) on it or its work over 21 days or more.
  Read in one pass, from indexes made once, when the mode opens; never in the plain tree, and they never tick anything.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from docrepo import kinds

if TYPE_CHECKING:
    from docrepo.model import Model, Task
    from docrepo.views import Node

#: The words beside an unticked box whose task looks like a project (decision 989).
HINT = "looks like a project"
#: The signs' thresholds (decision 989, Claude's call): live tasks in its work, files, and the days its updates span.
MIN_WORK = 2
MIN_FILES = 3
MIN_DAYS = 21
#: The status log's stored name for Latest update (``tasks.SHOWN_NAMES``).
LATEST_UPDATE = "Current status"


# ---- the tree's order and projects first (decision 992) ----
def tree_order(m: Model) -> list[str]:
    """Every task in the task tree's order: depth first from the top-level tasks, each once (a task under two parents where
    it's first met)."""
    out: list[str] = []
    seen: set[str] = set()
    stack = [t.id for t in reversed(m.top_level())]
    while stack:
        x = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        out.append(x)
        stack.extend(reversed(m.children_of(x)))
    return out


def projects_then_tops(m: Model) -> tuple[list[str], list[str]]:
    """The projects in the tree's order (at any depth), and the top-level tasks that aren't projects, in theirs: what a
    picker lists before anything's typed, under **Projects** and **Other top-level tasks**. Each place filters both by its
    own test of what's open."""
    ids = m.project_ids()
    return [x for x in tree_order(m) if x in ids], [t.id for t in m.top_level() if t.id not in ids]


# ---- Projects only (decision 990) ----
def projects_only(m: Model, nodes: list[Node]) -> list[Node]:
    """The task tree's rows with only the projects: each under its nearest project among those shown above it, on its first
    chain that has one (``Model.projects_of``'s order), else at the top; in the order the rows came, so a sort and the
    filters hold. A project shown dimmed (a parent kept for a filter's context) stays dimmed."""
    from docrepo.views import Node, walk

    order: dict[str, Node] = {}
    for n in walk(nodes):
        if n.kind == "task" and n.id not in order and m.is_project(n.id):
            order[n.id] = n

    def above(task_id: str) -> str | None:
        for chain in m.chains_of(task_id):
            nearest = next((x for x in reversed(chain[:-1]) if x in order), None)
            if nearest is not None:
                return nearest
        return None

    under: dict[str | None, list[str]] = {}
    for x in order:
        under.setdefault(above(x), []).append(x)

    def build(ids: list[str], depth: int) -> list[Node]:
        return [Node(x, depth=depth, group=order[x].group, match=order[x].match, children=build(under.get(x, []), depth + 1)) for x in ids]

    return build(under.get(None, []), 0)


def count(nodes: Iterable[Node]) -> int:
    """How many projects a Projects only tree shows that match its filters, for the header's "N projects"."""
    from docrepo.views import walk

    return sum(1 for n in walk(list(nodes)) if n.kind == "task" and n.match)


# ---- Choose projects (decision 988) ----
def can_choose(m: Model, t: Task) -> bool:
    """Whether Choose projects gives a task a tick box: a project, or a task with a task under it that can be one (not a
    routine task, a meeting or a collection, nor discarded). Since release 5.336 a task with only a one-off meeting under
    it has none, unless the meeting has a task under it."""
    if t.discarded or not kinds.can_be_project(t):
        return False
    return m.is_project(t.id) or kinds.has_subtasks(m, t)


@dataclass(frozen=True)
class Hint:
    """Why a task looks like a project: its live tasks, and the signs it has (decision 989)."""

    task_id: str
    work: int
    reasons: tuple[str, ...]

    @property
    def tip(self) -> str:
        """The hint's tooltip: "Looks like a project: 4 tasks in its work; 2 emails; 5 files. Tick it to make it one."."""
        return "Looks like a project: " + "; ".join((f"{self.work} tasks in its work", *self.reasons)) + ". Tick it to make it one."


@dataclass
class _Signs:
    """What each task has of the signs, read once from the Model."""

    emails: dict[str, int]
    files: dict[str, set[str]]
    updates: dict[str, tuple[str, str]]  # its first and last day


def _signs(m: Model) -> _Signs:
    emails: dict[str, int] = {}
    days: dict[str, list[str]] = {}

    def day(task_id: str, at: str) -> None:
        span = days.setdefault(task_id, [at, at])
        span[0], span[1] = min(span[0], at), max(span[1], at)

    for c in m.live_captures():
        if c.emails:
            for t in m.capture_tasks(c):
                emails[t] = emails.get(t, 0) + 1
        if c.task and c.has("update"):
            day(c.task, c.saved[:10])
    for e in m.status:
        if e.field == LATEST_UPDATE and e.at:
            day(e.task, e.at[:10])
    return _Signs(emails, {}, {k: (v[0], v[1]) for k, v in days.items()})


def _files(m: Model, signs: _Signs, task_id: str) -> set[str]:
    if task_id not in signs.files:
        signs.files[task_id] = {f.document for f in m.files_of(task_id) if f.kind != "Old version"}
    return signs.files[task_id]


def hint(m: Model, t: Task, signs: _Signs) -> Hint | None:
    """The hint for one task that can be chosen and isn't a project yet, or None."""
    work = [x for x in m.work_of(t.id) if x in m.tasks and not m.tasks[x].collection]
    n = len(work) - 1  # the tasks in its work, not counting itself
    if n < MIN_WORK:
        return None
    reasons: list[str] = []
    mails = sum(signs.emails.get(x, 0) for x in work)
    if mails:
        reasons.append("an email" if mails == 1 else f"{mails} emails")
    files: set[str] = set()
    for x in work:
        files |= _files(m, signs, x)
    if len(files) >= MIN_FILES:
        reasons.append(f"{len(files)} files")
    spans = [signs.updates[x] for x in work if x in signs.updates]
    if spans:
        first, last = min(s[0] for s in spans), max(s[1] for s in spans)
        span = (date.fromisoformat(last) - date.fromisoformat(first)).days
        if span >= MIN_DAYS:
            reasons.append(f"updates over {span // 7} weeks")
    return Hint(t.id, n, tuple(reasons)) if reasons else None


def hints(m: Model) -> dict[str, Hint]:
    """Every task Choose projects would hint at (decision 989): those with a box that aren't projects, with two or more live
    tasks in their work and a sign. One pass over the captures and the status log, then each candidate's work."""
    signs = _signs(m)
    out: dict[str, Hint] = {}
    for t in m.tasks.values():
        if m.is_project(t.id) or not can_choose(m, t):
            continue
        h = hint(m, t, signs)
        if h is not None:
            out[t.id] = h
    return out
