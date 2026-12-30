"""What tests do in the capture window since its types are worked out (release 5.337, the design workspace's
docs/mods/capture-two-parts-plan.md, decision 1668): say the home, and type an update on it."""
from __future__ import annotations

from typing import Any


def make_home(w: Any, name: str, kind: str = "task", under: str | None = None) -> None:
    """The home an item to make, named ``name``: under ``under``, else under the item the window has, else at the top level.
    As typing it in the item box and answering Under which item? leaves the window."""
    top = under or w.task
    if top != w.task:
        w.set_task(top)
    w.task_box.set_chain([{"make": name, "kind": kind}, {"task": top}], task_there=top is not None)
    w.by_hand = True
    w.refresh()


def type_update(w: Any, words: str) -> None:
    """An update typed in the update line, on the home that's there."""
    w.update_line.setText(words)
    w.refresh()


def make_it_a_task(w: Any, words: str, under: str | None = None) -> str:
    """The window on Make it a task, for an unfiled capture holding ``words``, saved here first; the capture's ID. The one
    way left to a new task with a title of its own, and the one Parse and populate fills in (decisions 1672 and 1682)."""
    before = set(w.ctx.model().captures)
    w.reset_draft()
    w.content.setPlainText(words)
    w.save()
    (capture,) = set(w.ctx.model().captures) - before
    w.show_capture(from_capture=capture)
    if under:
        w.set_task(under)
    w.refresh()
    return capture
