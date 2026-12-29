"""The Meetings view (release 5.330, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``, decision 1619): the
meetings held in the last 30 days, or a longer Show, newest first, each with where its processing with Copilot stands.

Its rows are Activity's Meetings, drawn by Activity's own code (``_activity_line``, ``ui/meeting_activity.py``) from the same
lines (``meeting_state.lines``), with no grouping. What it adds: Process with Copilot (**Process…**) as a button on a row that's
Ready to process, and picks of its own (``Picks``, held until DocRepo closes), so Activity's filters stay as the owner left them.
Functions of the browse window, its tree and the model."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QWidget

from docrepo import activity, meeting_state
from docrepo.detail import PREPARE
from docrepo.ui import meeting_activity
from docrepo.ui.empty_state import FIRST, LEFT, Empty, say
from docrepo.ui.tree_view import KEY_ROLE
from docrepo.views import VIEW_IDS

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

VIEW = "meetings"
#: Show's windows: how many days back each goes, today counted; None for every meeting.
WINDOWS: tuple[tuple[str, str, int | None], ...] = (
    ("30d", "Last 30 days", 30), ("90d", "Last 90 days", 90), ("year", "Last 12 months", 365), ("all", "Every meeting", None))
#: The columns: the meeting, its day (the first to go in a narrow list), and Process with Copilot's button while a row shown
#: has it, whose words are short so the title keeps its room.
PROCESS = "Process…"
COLUMNS, WIDTHS = ["Meeting", "When", ""], [0, 72, 104]
#: The least room the title keeps before When goes: most meetings' names start with their day, so the name needs it more.
TITLE = 200


@dataclass
class Picks:
    """What the view shows: a window, and the Processing states ticked (none for every one)."""

    window: str = WINDOWS[0][0]
    processing: list[str] = field(default_factory=list)


def span_of(window: str, today: date) -> tuple[date, date]:
    """The first and last day of a Show window: a meeting is there once it's been held, so it ends today."""
    days = next((n for key, _words, n in WINDOWS if key == window), WINDOWS[0][2])
    return (date(1, 1, 1) if days is None else today - timedelta(days=days - 1)), today


def picks(w: BrowseWindow) -> Picks:
    if w.meetings_picks is None:
        w.meetings_picks = Picks()
    return w.meetings_picks


def pick(w: BrowseWindow, **values) -> None:
    """A pick changed, and the view drawn again."""
    for name, value in values.items():
        setattr(picks(w), name, value)
    w.render_list()


def view(w: BrowseWindow) -> None:
    """Draw the view (``BrowseWindow.render_list``)."""
    m, today, p = w.model(), w.today(), picks(w)
    held = meeting_state.lines(w.conn, w.ctx.data_root, w.ctx.settings, m, *span_of(p.window, today), today)
    lines = [x for x in held if not p.processing or x.state in p.processing]
    w._act_lines, w._act_rows = {x.key: x for x in held}, {}  # what a row's click reads, as Activity's rows' do
    words = next(label for key, label, _n in WINDOWS if key == p.window)
    w._set_head("Meetings", VIEW_IDS[VIEW].note, f"{len(lines)} meeting{'s' if len(lines) != 1 else ''}, {words[0].lower()}{words[1:]}")
    _show(w, p)
    meeting_activity.processing_chips(w, p.processing, Counter(x.state for x in held), lambda values: pick(w, processing=values))
    button = any(x.state == meeting_state.READY for x in lines)
    w.tree.set_columns(COLUMNS[:3 if button else 2], WIDTHS[:3 if button else 2], title=TITLE)
    if not held:
        if meeting_state.held(m, date(1, 1, 1), today, today):
            say(w, Empty(LEFT, f"No meetings in the {words[0].lower()}{words[1:]}.", "Show every meeting", lambda: pick(w, window="all")))
        else:
            say(w, Empty(FIRST, "The meetings you take notes in are listed here, each with where its processing with Copilot stands.",
                         "Discussion or meeting", lambda: w.open_capture(meeting=True)))
    act = activity.Activity(m, today)
    for row in act.rows(lines):
        w._activity_line(today, None, row.line, "", row.where, row.facts)
    if button:
        if not w.tree.property("meetingButtons"):  # once for the window: the rows reached by scrolling, or a taller window
            w.tree.setProperty("meetingButtons", True)
            bar = w.tree.verticalScrollBar()
            bar.valueChanged.connect(lambda _at: buttons_in_sight(w))
            bar.rangeChanged.connect(lambda _low, _high: buttons_in_sight(w))
        buttons_in_sight(w)


def _show(w: BrowseWindow, p: Picks) -> None:
    """Show, in the Filter panel as Activity's is, a chip while it's off the last 30 days."""
    box = QComboBox()
    box.setAccessibleName("Show")
    for key, label, _days in WINDOWS:
        box.addItem(f"Show: {label[0].lower()}{label[1:]}", key)
    box.setCurrentIndex(max(0, box.findData(p.window)))
    box.currentIndexChanged.connect(lambda _: pick(w, window=box.currentData()))
    w._filter_widget(box, "filter")
    if p.window != WINDOWS[0][0]:
        w.head.add_chip(box.currentText(), lambda: pick(w, window=WINDOWS[0][0]))


def buttons_in_sight(w: BrowseWindow) -> None:
    """Process… on the Ready rows in sight, once every row is there: a button costs more than its row, and one put on while
    the rows are being added has the tree lay them all out again."""
    tree = w.tree
    if w.view != VIEW or tree.columnCount() < len(COLUMNS):
        return
    item, bottom = tree.itemAt(0, 0), tree.viewport().height()
    while item is not None and tree.visualItemRect(item).top() < bottom:
        key = item.data(0, KEY_ROLE)
        line = w._act_lines.get(key[1]) if key else None
        if line is not None and line.state == meeting_state.READY and tree.itemWidget(item, 2) is None:
            tree.setItemWidget(item, 2, _process(w, line))
        item = tree.itemBelow(item)


def _process(w: BrowseWindow, line: activity.Line) -> QWidget:
    """Process with Copilot… on a row that's Ready to process. The mouse's: a key reaches it on the row's menu."""
    from docrepo.ui import meeting_prepare

    box = QWidget(objectName="rowButton")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 14, 0)  # inside the row's ground, which ends short of the list's edge
    b = QPushButton(PROCESS, objectName="rowProcess")
    b.setToolTip(f"{PREPARE} {meeting_activity.MENU_TIP}")
    b.setProperty("usage", "meeting.guide")
    b.setAccessibleName(f"{PREPARE} {line.text}")
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.clicked.connect(lambda: meeting_prepare.prepare(w, line.about))
    lay.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
    return box
