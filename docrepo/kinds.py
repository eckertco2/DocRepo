"""A task tree entry's kind (release 5.167, the design workspace's docs/mods/collections-and-kinds-plan.md, decisions 774 to 777).

The task tree holds two things: **tasks** and **collections**. A collection is a container that isn't work, a place for
notes, files, links, captures, tasks and other collections; it's stored as a flag on the task's row (``Task.collection``,
schema 30). A task is one of three kinds, worked out from what's already stored and never stored itself (decision 775),
in this order:

- **routine:** Recurrence is set, or it's an occurrence of a regular meeting (a meeting with no recurrence of its own
  under a meeting with one, as Meeting notes makes it);
- **parent:** it has at least one subtask that's a task. A discarded subtask doesn't count, a closed one does, and a
  collection under it doesn't, nor (since release 5.336) a meeting that isn't a regular one, whose own subtasks count in
  its place;
- **single:** the rest.

So a single task turns into a parent the moment a task is made under it, and back when the last one is moved away.
``is_work`` is what every list of work asks where it asked ``is_open`` before (decision 780).

``is_line`` (release 5.336, the design workspace's docs/mods/work-and-places-plan.md, decisions 1648 to 1651) is a question
beside it: a meeting held or to come is a record, not a line of work, so what counts a task's subtasks, the open tasks or
what closes with a project asks it. ``is_work`` still says yes to an open meeting, as agendas and the meeting lists need.

``placeless`` (release 5.343, decision 1730) is a third: a one-off meeting with nothing live above it, which Unfiled lists.

A **project** (release 5.220, the design workspace's docs/mods/project-plan.md, decisions 971 and 994) isn't a kind: it's a
mark the owner sets on a task, usually a parent task, as the hub for the work under it (``Task.project``, schema 32). A
routine task, a meeting or a collection can't be one; one made so keeps its mark unseen, and is a project again when it's
made back into a task. ``is_project`` says which marks count.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from typing import TYPE_CHECKING

from docrepo.schedule import is_open

if TYPE_CHECKING:
    from docrepo.model import Model, Task

COLLECTION = "collection"
SINGLE = "single"
PARENT = "parent"
ROUTINE = "routine"
KINDS = (COLLECTION, SINGLE, PARENT, ROUTINE)
#: Each kind's name, as Task.md's Kind row, a tooltip or a filter says it (decision 776).
NAMES = {COLLECTION: "Collection", SINGLE: "Single task", PARENT: "Parent task", ROUTINE: "Routine task"}
#: The status log's field and values for a change of kind (decision 779).
LOG_FIELD = "Kind"
LOG_COLLECTION = "Collection"
LOG_TASK = "Task"
#: The status log's field for a project's mark (release 5.220, decision 971), "No" to "Yes" and back.
PROJECT_FIELD = "Project"
#: The group of what's in no project, in Agendas, the quick summary and Activity (release 5.220, decision 974).
NOT_IN_A_PROJECT = "Not in a project"


def is_collection(t: Task | None) -> bool:
    """Whether a task tree entry is a collection."""
    return bool(t is not None and getattr(t, "collection", False))


def can_be_project(t: Task) -> bool:
    """Whether a task can be marked a project (decision 971): not a routine task, a meeting or a collection (Quick tasks
    among them). A plant event can. An occurrence of a regular meeting is a meeting, so its own fields say it."""
    return not t.recurrence and not t.meeting and not is_collection(t)


def is_project(t: Task | None) -> bool:
    """Whether a task is a project (decisions 971 and 994): marked, not discarded, and able to be one. A mark on a routine
    task, a meeting or a collection is kept, unseen; a discarded project is no one's project; a closed one is still one."""
    return bool(t is not None and getattr(t, "project", False) and not t.discarded and can_be_project(t))


#: What an item to make can be (release 5.337, the design workspace's docs/mods/capture-two-parts-plan.md, decision 1669), in
#: the order the Make row's pills and a chip's click go through them.
TASK, PROJECT = "task", "project"
MAKES = (TASK, PROJECT, COLLECTION)
#: Each one's name on a pill, and what it is, in the owner's plain words (decision 1669).
MAKE_NAMES = {TASK: "Task", PROJECT: "Project", COLLECTION: "Collection"}
MAKE_SAYS = {TASK: "Something you finish. It has a circle to tick.",
             PROJECT: "Where the work for one effort lives. No circle to tick.",
             COLLECTION: "The same kind of place, with no end."}


def making_values(kind: str) -> dict[str, bool]:
    """``tasks.create_task``'s ``project`` and ``collection`` for an item made as ``kind`` (one of ``MAKES``; anything else is a
    task). The one place that says how a project or a collection is made, so a change to how they're kept changes only this
    (release 5.337, the capture window's plan, "Shared with the rethink")."""
    return {"project": kind == PROJECT, "collection": kind == COLLECTION}


def make_kind(kind: object) -> str:
    """``kind`` if it's one of ``MAKES``, else a task: a chain link from a draft with none, or one that can't be read."""
    return kind if isinstance(kind, str) and kind in MAKES else TASK


def a_kind(kind: str) -> str:
    """An item's kind with its article, in lower case: "a task", "a project", "a collection"."""
    return f"a {MAKE_NAMES[make_kind(kind)].lower()}"


def is_work(t: Task) -> bool:
    """Open work: Not started or In progress, not discarded, and not a collection (decision 780)."""
    return is_open(t) and not is_collection(t)


def is_occurrence(m: Model, t: Task) -> bool:
    """A regular meeting's occurrence: a meeting with no recurrence of its own under a meeting with one (``save.py``'s
    Meeting notes makes each one so)."""
    if not t.meeting or t.recurrence:
        return False
    for p in m.parents_of(t.id):
        parent = m.tasks.get(p)
        if parent is not None and parent.meeting and parent.recurrence and not parent.collection:
            return True
    return False


def is_routine(m: Model, t: Task) -> bool:
    """A routine task: a task with Recurrence set, or an occurrence of a regular meeting (decision 787). Never a collection."""
    return not is_collection(t) and (bool(t.recurrence) or is_occurrence(m, t))


def is_line(m: Model, t: Task) -> bool:
    """Whether a task tree entry counts as a line of work (release 5.336, decision 1648): not a one-off meeting, nor an
    occurrence of a regular one, which are both meetings with no recurrence of their own. A regular meeting is one, and so
    is everything else. Closed or discarded doesn't matter here: a list of open work asks ``is_work`` too."""
    return is_collection(t) or not t.meeting or bool(t.recurrence)


def is_held_meeting(m: Model, t: Task, today: date) -> bool:
    """A one-off meeting already held, by the one rule for it (``Model.meeting_held``): not a regular meeting, nor an
    occurrence of one, which has its series. A task with only these under it can be discarded (release 5.343, the design
    workspace's docs/mods/work-and-places-plan.md, decision 1740)."""
    return t.meeting and not is_line(m, t) and not is_occurrence(m, t) and bool(m.meeting_held(t, today))


def placeless(m: Model, t: Task) -> bool:
    """A meeting without a place (release 5.343, decision 1730): a one-off meeting, held or to come, not discarded, with
    nothing live above it, so nobody meets it from a project. A regular meeting is an item itself, an occurrence has its
    series, and a collection is a place. One closed by hand is left out, so years of old ones don't arrive at once."""
    return t.meeting and not is_line(m, t) and not t.discarded and t.state != "Closed" and not m.parents_of(t.id)


def meeting_day(t: Task) -> str:
    """A meeting's day, as ``Model.meeting_held`` takes it: its Due, else its Deadline, else its Start; "" with none."""
    return t.due or t.deadline or t.start or ""


def subtasks(m: Model, task_id: str, through: Callable[[Task], bool] | None = None) -> Iterator[Task]:
    """A task's subtasks, each once in the tree's order, with the subtasks of a meeting that isn't a line (or of what
    ``through`` says) standing in its place. Closed, discarded ones and collections are the caller's to leave out."""
    skip = through or (lambda t: not is_line(m, t))
    seen = {task_id}
    stack = list(reversed(m.children_of(task_id)))
    while stack:
        x = stack.pop()
        if x in seen or x not in m.tasks:
            continue
        seen.add(x)
        t = m.tasks[x]
        if skip(t):
            stack.extend(reversed(m.children_of(x)))
        else:
            yield t


def has_subtasks(m: Model, t: Task) -> bool:
    """Whether a task has a subtask that's a task: not discarded, and not a collection. A closed one counts. A one-off
    meeting or an occurrence doesn't, but a task under it does (release 5.336, decision 1649)."""
    return any(not x.discarded and not x.collection for x in subtasks(m, t.id))


def kind_of(m: Model, t: Task) -> str:
    """A task tree entry's kind: ``COLLECTION``, ``ROUTINE``, ``PARENT`` or ``SINGLE``, in that order (decision 775). Asks
    only the Model's own indexes, so it adds nothing to reading one."""
    if is_collection(t):
        return COLLECTION
    if is_routine(m, t):
        return ROUTINE
    if has_subtasks(m, t):
        return PARENT
    return SINGLE


def name_of(m: Model, t: Task) -> str:
    """A task tree entry's kind in words: Collection, Single task, Parent task or Routine task."""
    return NAMES[kind_of(m, t)]
