"""Activity's Meetings (release 5.312; the design workspace's ``docs/mods/meeting-workspace-build-plan.md``, decisions 1502 to
1504): its lines while Meetings is ticked in What, the Processing filter beside it, how a meeting's row is drawn, and its
right-click menu. Where each meeting stands is ``meeting_state``'s. Functions of the browse window, its tree and the model."""
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QTreeWidgetItem

from docrepo import activity, meeting_state
from docrepo.detail import PREPARE
from docrepo.model import Model
from docrepo.ui.tree_view import Line

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: A state's chip (``tree_view.CHIPS``): the one waiting for the owner to start stands out, the finished ones are quiet.
CHIPS = {meeting_state.NO_TRANSCRIPT: "st-ns", meeting_state.READY: "new", meeting_state.IN_PROGRESS: "st-ip",
         meeting_state.PROCESSED: "st-cl", meeting_state.PACKED_OUT: "st-cl"}
TIP = "Only the meetings whose processing stands here: Ready to process is what's left to do"
MENU_TIP = "Open the meeting's steps: prepare, confirm, review, settle and pack out"


def ticked(act: dict) -> bool:
    """Whether Meetings is ticked in What."""
    return "meeting" in act["kinds"]


def with_meetings(w: BrowseWindow, m: Model, span: tuple[date, date], found: list[activity.Line]) -> list[activity.Line]:
    """Activity's own lines, untouched while Meetings isn't ticked (decision 1504); ticked, with the meetings held in the
    window among them, oldest first as they are. A meeting has only its day, so it comes ahead of the day's other lines."""
    if not ticked(w.act):
        return found
    held = meeting_state.lines(w.conn, w.ctx.data_root, w.ctx.settings, m, *span, w.today())
    return sorted([*held, *found], key=lambda x: x.at)


def picked(act: dict) -> tuple[str, ...]:
    """The Processing filter's states: none while its filter isn't shown."""
    return tuple(act["processing"]) if ticked(act) else ()


def controls(w: BrowseWindow) -> None:
    """The Processing filter, beside What once Meetings is ticked."""
    if ticked(w.act):
        w._check_menu("Processing", "any", [(words, key) for key, words in meeting_state.STATES], w.act["processing"], [],
                      lambda values: w._set_act("processing", values), TIP)


def set_kinds(w: BrowseWindow, values: list[str]) -> None:
    """What's choices. Unticking Meetings clears Processing, so it isn't still on when Meetings is ticked again."""
    if "meeting" not in values:
        w.act["processing"] = []
    w._set_act("kinds", values)


def alone(lines: list[activity.Line]) -> bool:
    """Whether a task's only line is its own as a meeting: its row then goes straight under the group, as the task's row over
    it would only say the same title again."""
    return len(lines) == 1 and bool(lines[0].state)


def row_line(line: activity.Line, chip: str, where: str, facts: list[str], icon: str) -> Line:
    """A meeting's row: its title with its state as a chip, then what it waits on and what it made. The state is its first
    fact (Copy as Markdown's), so it isn't said twice."""
    return Line(line.text, icon=icon, icon_tip=chip, chips=((meeting_state.WORDS[line.state], CHIPS[line.state]),),
                second=" · ".join(x for x in (chip, where, *facts[1:]) if x))


def menu(w: BrowseWindow, row: QTreeWidgetItem, line: activity.Line) -> None:
    """Process with Copilot… on a meeting's row, as its page's menu has it."""
    from docrepo.ui import meeting_prepare  # it brings the guide's modules with it

    w.tree.set_menu_lines(row, [(PREPARE, lambda: meeting_prepare.prepare(w, line.about), MENU_TIP)])
