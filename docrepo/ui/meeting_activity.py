"""Activity's Meetings (release 5.312; the design workspace's ``docs/mods/meeting-workspace-build-plan.md``, decisions 1502 to
1504): its lines while Meetings is ticked in What, What's row of chips (release 5.330, decision 1620) and the Processing
filter, how a meeting's row is drawn, and its right-click menu. The Meetings view (``lists/meetings.py``) draws with these
too, and has Processing as chips (decision 1621).
Where each meeting stands is ``meeting_state``'s. Functions of the browse window, its tree and the model."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QTreeWidgetItem

from docrepo import activity, meeting_state
from docrepo.detail import PREPARE
from docrepo.model import Model
from docrepo.ui.pick_chips import PickChips
from docrepo.ui.tree_view import OPENS_ROLE, Line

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


def processing_chips(w: BrowseWindow, picked: list[str], found: Counter, chosen: Callable[[list], None]) -> None:
    """Processing's row of chips, each state with its count (decision 1621)."""
    row = PickChips("Processing", meeting_state.STATES, picked, found, {meeting_state.READY: "What's left to do"})
    row.chosen.connect(chosen)
    w.head.add_chip_row(row)


def controls(w: BrowseWindow) -> None:
    """What's row of chips, and the Processing filter, a menu in the Filter panel, once Meetings is ticked."""
    what = PickChips("What", activity.KINDS, w.act["kinds"])
    what.chosen.connect(lambda values: set_kinds(w, values))
    w.head.add_chip_row(what)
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


def row_line(line: activity.Line, chip: str, where: str, facts: list[str], icon: str, day: str = "") -> Line:
    """A meeting's row: its title with its state as a chip (the second line's first words where there's no room), then what it
    waits on and what it made. The state is its first fact (Copy as Markdown's), so it isn't said twice. ``day`` starts the
    second line where When is hidden, unless the title has the date."""
    return Line(line.text, icon=icon, icon_tip=chip, chips=((meeting_state.WORDS[line.state], CHIPS[line.state]),), chips_fall=True,
                day="" if line.day.isoformat() in line.text else day,
                second=" · ".join(x for x in (chip, where, *facts[1:]) if x))


def menu(w: BrowseWindow, row: QTreeWidgetItem, line: activity.Line) -> None:
    """Process with Copilot… on a meeting's row, as its page's menu has it; and what its double-click or Enter opens, the
    meeting as a task's row anywhere opens (release 5.330)."""
    from docrepo.ui import meeting_prepare  # it brings the guide's modules with it
    from docrepo.ui import workspace as workspace_ui

    row.setData(0, OPENS_ROLE, lambda: workspace_ui.open_row(w, line.about))
    w.tree.set_menu_lines(row, [(PREPARE, lambda: meeting_prepare.prepare(w, line.about), MENU_TIP)])
