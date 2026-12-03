"""A task tree entry's kind (release 5.167, the design workspace's docs/mods/collections-and-kinds-plan.md, decisions 774 to 777).

The task tree holds two things: **tasks** and **collections**. A collection is a container that isn't work, a place for
notes, files, links, captures, tasks and other collections; it's stored as a flag on the task's row (``Task.collection``,
schema 30). A task is one of three kinds, worked out from what's already stored and never stored itself (decision 775),
in this order:

- **routine:** Recurrence is set, or it's an occurrence of a regular meeting (a meeting with no recurrence of its own
  under a meeting with one, as Meeting notes makes it);
- **parent:** it has at least one subtask that's a task. A discarded subtask doesn't count, a closed one does, and a
  collection under it doesn't;
- **single:** the rest.

So a single task turns into a parent the moment a task is made under it, and back when the last one is moved away.
``is_work`` is what every list of work asks where it asked ``is_open`` before (decision 780).

A **project** (release 5.220, the design workspace's docs/mods/project-plan.md, decisions 971 and 994) isn't a kind: it's a
mark the owner sets on a task, usually a parent task, as the hub for the work under it (``Task.project``, schema 32). A
routine task, a meeting or a collection can't be one; one made so keeps its mark unseen, and is a project again when it's
made back into a task. ``is_project`` says which marks count.
"""
from __future__ import annotations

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


def has_subtasks(m: Model, t: Task) -> bool:
    """Whether a task has a subtask that's a task: not discarded, and not a collection. A closed one counts."""
    for c in m.children_of(t.id):
        child = m.tasks.get(c)
        if child is not None and not child.discarded and not child.collection:
            return True
    return False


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
