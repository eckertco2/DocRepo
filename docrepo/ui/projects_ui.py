"""A row's project line in the browse window (release 5.220, the design workspace's docs/mods/project-plan.md, decision
971): Make it a project and Not a project, beside a task's kind lines (``collections_ui.add_kind_lines``). Each is saved
at once, through ``docrepo.project_edits``, and says what it did in the status line.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from docrepo import project_edits

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow


def mark(browse: BrowseWindow, task_id: str, on: bool) -> None:
    """Make it a project (``on``), or Not a project."""
    ctx = browse.ctx
    browse._do(lambda: project_edits.set_project(browse.conn, ctx.data_root, ctx.fs, task_id, on, browse._now(), model=browse.model()))


def run(browse: BrowseWindow, task_id: str, do: str) -> bool:
    """What a project line does; False for an entry that isn't one."""
    if do not in ("project", "not_project"):
        return False
    mark(browse, task_id, do == "project")
    return True
