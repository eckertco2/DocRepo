"""Now and the current task in the browse window and on Today (release 5.177, the design workspace's
docs/mods/current-task-plan.md, decisions 826 to 829; since release 5.219 its docs/mods/card-and-now-plan.md, decisions 948
to 954, Now holding several in the owner's order). What's kept is ``docrepo.current``; this module is what the owner sees
and does with it.

- ``work_on``: **Work on it** (the tile menu's line, the W key, the page's action, and since release 5.199 a Today row's
  link, decisions 880 and 883) puts the task at the top of Now, the current task, and opens its work window; the task first
  before moves down to second (decision 949). A plain open (a double-click, Enter, Task search, a link) changes nothing.
- ``add_to_now``: **Add to Now** (the tile menu, after Work on it; Shift+W in the side panel and the lists) puts the task
  at the bottom of Now, opening nothing: the way to line up what's next (decision 949).
- ``stop``: **Stop working on it**, the first line of the menu of any task on Now: that task off Now, the next first if it
  was (decision 950).
- ``move_on_now``: Now in a new order, by a drag, Alt+Up and Alt+Down, Move to top and Move to bottom of Now (decision 952).
- ``back_to_it``: the command ``current.open`` and the hotkey ``current_hotkey``: the current task's work window, in
  front, or a line saying there's none (decision 829).
- ``add_now_view`` and ``add_now_panel``: on Today, first, under **Now** ("Now · 3" with more than one), each task on Now
  in order, the first with **Log progress** and **Work window** always shown under its title, whether or not it's on Today,
  and each shown once (decisions 828 and 951).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from docrepo import current, usage_count
from docrepo.model import TODAY

if TYPE_CHECKING:
    from datetime import date

    from docrepo.model import Model
    from docrepo.ui.browse_window import BrowseWindow

#: The heading over it, and what the command says with no current task (decision 829).
NOW = "Now"
NONE_YET = "No current task. Use Work on it on a task."
STOP = "Stop working on it"
#: The tile menu's line after Work on it, and its key (release 5.219, decision 949).
ADD = "Add to Now"
ADD_KEY = "Shift+W"
ADD_TIP = "At the bottom of Now, opening nothing: to line up what's next. Work on it puts a task first"
LOG = "Log progress"
WORKSPACE = "Work window"  # the owner's word since release 5.227 (decision 970)
#: The tooltip on Now's heading (decision 951).
HEAD_TIP = "The tasks you're working on, in your order: the first is the current task. Work on it puts a task first, Add to Now last"
#: Now's moves on a row's menu (decision 952).
TO_TOP, TO_BOTTOM = "Move to top of Now", "Move to bottom of Now"
Line = tuple[str, Callable[[], None], str]


def head_text(count: int) -> str:
    """Now's heading: "Now", or "Now · 3" with more than one task on it (decision 951)."""
    return NOW if count < 2 else f"{NOW} · {count}"


def now_task(browse: BrowseWindow, m: Model | None = None) -> str | None:
    """The current task's ID, the first on Now, or None (``current.get``: one ``app_state`` read)."""
    return current.get(browse.conn, m if m is not None else browse.model())


def now_tasks(browse: BrowseWindow, m: Model | None = None) -> list[str]:
    """The tasks on Now, in the owner's order (``current.listed``: one ``app_state`` read)."""
    return current.listed(browse.conn, m if m is not None else browse.model())


def work_on(browse: BrowseWindow, task_id: str) -> None:
    """Work on it (decision 826): the task becomes the current one, at the top of Now, the one first before moving down to
    second (release 5.219, decision 949), and its work window opens. A collection or a closed task can't be on Now: its
    work window opens as before, with nothing kept."""
    from docrepo.ui import workspace as workspace_ui

    m = browse.model()
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        return
    if current.can_be_on_now(m, task_id):
        current.start(browse.conn, task_id)
        usage_count.step("work.on_it")  # release 5.322
    workspace_ui.open_workspace(browse, task_id)
    redraw(browse)


def add_to_now(browse: BrowseWindow, task_id: str, tell: Callable[[str, None], None] | None = None) -> bool:
    """Add to Now (release 5.219, decision 949): the task at the bottom of Now, nothing opened, said on the status line, and
    with ``tell`` (the side panel's line) there too. A task on Now already stays where it is. True when it was added."""
    m = browse.model()
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        return False
    added = False
    if not current.can_be_on_now(m, task_id):
        words = f"{t.title}: {'a collection' if t.collection else 'a closed task'} can't be on Now."
    elif current.is_on_now(browse.conn, task_id, m):
        words = f"{t.title} is on Now already."
    else:
        current.put(browse.conn, task_id, None)
        added = True
        usage_count.step("work.now")  # release 5.322
        count = len(current.stored(browse.conn))
        words = (f"{t.title}: on Now, at the bottom ({count} on Now)." if count > 1
                 else f"{t.title}: on Now, the task you're working on.")
    browse.say(words)
    if tell is not None:
        tell(words, None)
    if added:
        redraw(browse)
    return added


def stop(browse: BrowseWindow, task_id: str | None = None, say: Callable[[str], None] | None = None) -> None:
    """Stop working on it (decisions 827 and 950): ``task_id`` off Now, or with None the current task; when it was first,
    the next becomes the current task. ``say``: where it's said (the work window's line, release 5.226); the
    status line by default."""
    m = browse.model()
    ids = current.listed(browse.conn, m)
    task_id = task_id if task_id is not None else (ids[0] if ids else None)
    if task_id is None or task_id not in current.stored(browse.conn):
        return
    current.take(browse.conn, task_id)
    usage_count.step("work.now")  # release 5.322
    t = m.tasks.get(task_id)
    words = f"{t.title}: off Now." if t is not None else "Off Now."
    if ids and ids[0] == task_id:
        first = current.get(browse.conn, m)
        words += f" {m.task(first).title} is first now." if first else " Not working on a task now."
    (say or browse.say)(words)
    redraw(browse)


def move_on_now(browse: BrowseWindow, task_id: str, *, to: str | None = None, beside: tuple[str, str] | None = None) -> bool:
    """Now in a new order (decision 952): a task on it to the top, the bottom, up or down, or beside another task on Now as a
    drag drops it. No status log, as Today's order has none. True when it moved."""
    ids = current.listed(browse.conn, browse.model())
    new = current.moved(ids, task_id, to=to, beside=beside)
    if new == ids:
        return False
    current.place(browse.conn, new)
    usage_count.step("today.move")  # release 5.322
    redraw(browse)
    return True


def now_moves(browse: BrowseWindow, task_id: str, ids: list[str]) -> list[Line]:
    """Move to top of Now and Move to bottom of Now, for a Now row's menu, each only where it would move it (decision 952)."""
    at = ids.index(task_id) if task_id in ids else -1
    lines: list[Line] = []
    if at > 0:
        lines.append((TO_TOP, lambda: move_on_now(browse, task_id, to="top"),
                      "First on Now: the task you're working on. Alt+Up moves it one place"))
    if 0 <= at < len(ids) - 1:
        lines.append((TO_BOTTOM, lambda: move_on_now(browse, task_id, to="bottom"), "Last on Now. Alt+Down moves it one place"))
    return lines


# ---- the work window's bar (decision 826) ----
WORK_ON_THIS = "Work on this"
WORKING_ON_THIS = "Working on this"


def bar_toggle(w) -> QPushButton:
    """The work window bar's toggle: **Work on this** while the task acted on isn't on Now, **Working on this** (pressed)
    while it is (release 5.219, decision 949). A press puts it first on Now, as Work on it does, or, pressed again, takes it
    off Now."""
    from docrepo.ui.icons import icon

    b = QPushButton(WORK_ON_THIS, objectName="subtle")
    b.setCheckable(True)
    b.setIcon(icon("workspace"))
    b.clicked.connect(lambda on: _toggled(w, on))
    return b


def sync_toggle(w) -> None:
    """The toggle as it is now, for the task the workspace acts on. Hidden for a collection, which can't be on Now. Since
    release 5.226 the workspace (``w``) gives the app's services through ``w.browse`` and its window's line through
    ``w.host``."""
    b = getattr(w, "current_button", None)
    if b is None:
        return
    m = w.browse.model()
    task_id = w.acting
    t = m.tasks.get(task_id)
    ids = current.listed(w.browse.conn, m)
    on = task_id in ids
    b.setVisible(t is not None and not t.collection)
    b.blockSignals(True)
    b.setChecked(on)
    b.blockSignals(False)
    b.setText(WORKING_ON_THIS if on else WORK_ON_THIS)
    if on:
        b.setToolTip(("The task you're working on, first on Today under Now" if ids[0] == task_id
                      else "On Now, lined up after the task you're working on") + ": press to take it off Now")
    else:
        b.setToolTip("Make it the task you're working on: first on Today under Now, and the hotkey comes back to it")


def _toggled(w, on: bool) -> None:
    browse, task_id = w.browse, w.acting
    if on:
        current.start(browse.conn, task_id)
        usage_count.step("work.now")  # release 5.322
        w.host.say("Working on it: it's first on Today under Now.")
        browse.ctx.today_changed()
    else:
        stop(browse, task_id, say=w.host.say)
    sync_toggle(w)


def redraw(browse: BrowseWindow) -> None:
    """Today as it is now, in the side panel, and in the browse window when it shows Today; and each work window's toggle,
    so taking a task off Now from a menu (a chain card's, the side panel's) shows on its bar at once (release 5.236)."""
    browse.ctx.today_changed()
    if browse.view == TODAY:
        browse.render_list()
    for w in browse.workspaces():
        sync_toggle(w)


def back_to_it(browse: BrowseWindow) -> bool:
    """Back to the task you're working on (decision 829), the first on Now: its work window, in front (release 5.227).
    With none, says so where the owner is looking, the browse window brought forward. True when it opened."""
    from docrepo.ui import workspace as workspace_ui

    task_id = now_task(browse)
    if task_id is None:
        if not browse.isVisible():
            browse.show_browse()
        from docrepo.ui.front import bring_to_front

        bring_to_front(browse)
        browse.say(NONE_YET)
        return False
    usage_count.step("work.back")  # release 5.322
    workspace_ui.open_workspace(browse, task_id)
    return True


#: The current task's row this wide or wider shows its two buttons at rest: narrower, they'd cover its circle and its title
#: (release 5.340). The pointer widens the panel, and they show then.
NOW_BUTTONS_FROM = 150
LOG_TIP = "A line of what you did, who you're waiting on and when to follow up: on this task"
WORKSPACE_TIP = "Its work window, to do the work"


def _buttons(browse: BrowseWindow, task_id: str, name: str, link: str, left: int = 28) -> QWidget:
    """Log progress and Work window, under the current task's title on the Today view, always shown (decision 828)."""
    from docrepo.ui import tokens
    from docrepo.ui import workspace as workspace_ui
    from docrepo.ui.icons import icon, icon_size

    box = QWidget(objectName=name)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(left, 0, 2, 2)  # under the title
    lay.setSpacing(4)
    for label, tip, do in ((LOG, LOG_TIP,
                            lambda: browse.ctx.log_progress(task_id)),
                           (WORKSPACE, WORKSPACE_TIP, lambda: workspace_ui.open_workspace(browse, task_id))):
        b = QPushButton(label, objectName=link)
        b.setIcon(icon("edit" if label == LOG else "workspace", tokens.colour("text2")))  # as in the side panel (5.340)
        b.setIconSize(icon_size(14))
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(do)
        lay.addWidget(b)
    lay.addStretch()
    return box


# ---- the Today view (``TodayList._today_view``) ----
def add_now_view(lists, m: Model, today: date) -> list[str]:
    """Now on the Today view (decisions 828 and 951): a heading in the accent colour ("Now · 3" with more than one), then
    each task on Now in order as a tile row. The first, the current task, has the accent edge and the ``now`` ground
    (``tree_view.NOW_ROLE``) and a row under it with the two buttons; the others are plain tile rows. With more than one,
    each row moves among Now's by a drag, Alt+Up and Alt+Down (its ``MOVE_ROLE`` is ``("now", task)``, release 5.219,
    decision 952) and by Move to top and Move to bottom of Now on its menu. Returns the tasks on Now, for the bands to
    leave out; nothing drawn with none."""
    from docrepo.detail import esc
    from docrepo.ui import tokens
    from docrepo.ui.lists.common import _shape, tile_cells
    from docrepo.ui.tree_view import GROUND_ROLE, MOVE_ROLE, NOW_ROLE

    ids = now_tasks(lists, m)
    if not ids:
        return []
    on_today = {a.subject: a for a in m.today_items() if a.subject in ids}
    head = lists.tree.add_row(None, None, [f'<span style="color:{tokens.colour("accent")}; font-weight:600">{esc(head_text(len(ids)))}</span>'],
                              selectable=False, span=True, tip=HEAD_TIP)
    head.setData(0, GROUND_ROLE, "head")  # a section's head's faint ground (release 5.225, decision 962)
    for i, task_id in enumerate(ids):
        t = m.task(task_id)
        a = on_today.get(task_id)
        line, days = tile_cells(m, task_id, today, context="" if a else "not on Today", flat=True, hide=("today",))
        tip = f"Working on {esc(t.title)}" if i == 0 else f"On Now, {i + 1} of {len(ids)}: Work on it puts it first"
        item = lists.tree.add_row(head, ("task", task_id), _shape([line, "", days]), tip=tip)
        if i == 0:
            item.setData(0, NOW_ROLE, True)
        if len(ids) > 1:  # moved among Now's rows only (decision 952)
            item.setData(0, MOVE_ROLE, ("now", task_id))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
        moves = now_moves(lists, task_id, ids)
        if a is not None:  # its strip without Work on it on the first, as it's being worked; Done and Remove on its menu (5.199)
            lists.tree.set_actions(item, lists._today_actions(a.id, task_id, work=i > 0))
            lists.tree.set_menu_lines(item, [*lists._today_closers(a.id, task_id), *moves])
        else:
            if i > 0:
                from docrepo.ui import workspace as workspace_ui

                lists.tree.set_actions(item, [(workspace_ui.WORK_ON_IT, lambda x=task_id: work_on(lists, x),
                                               "It becomes the task you're working on, first on Now, and its work window opens (W)")])
            if moves:
                lists.tree.set_menu_lines(item, moves)
        if i == 0:
            under = lists.tree.add_row(head, None, [""], selectable=False, span=True)
            lists.tree.setItemWidget(under, 0, _buttons(lists, task_id, "nowButtons", "link"))
    head.setExpanded(True)
    return ids


# ---- the side panel (``TodayPanel.refresh``) ----
def add_now_panel(panel, m: Model, today: date) -> list[str]:
    """Now in the Today side panel (decisions 828 and 951): a heading in the accent colour ("Now · 3" with more than one),
    then each task on Now in order as a Now row (``NowRow``, a Today row: its menu, its double-click, its card on hover; among
    the keyboard's rows since release 5.327, decision 1612; a file or an email dropped on it goes to its task, release 5.197, decision 873). The first,
    the current task, has Log progress and Work window at its right end, at rest and widened, as icon buttons since release
    5.340 (decision 1664; words under its title before); the others are plain rows with a Today row's links. Widened, each is
    dragged within Now, or out onto the list to take it off Now (release 5.219, decision 952). ``panel.now_rows`` is the
    rows, ``panel.now_row`` the first, ``panel.now_head`` the heading. Returns the tasks on Now, for the bands to leave
    out."""
    from docrepo import task_tile, urgency
    from docrepo.ui import tokens

    ids = now_tasks(panel.browse, m)
    panel.now_rows = []
    panel.now_head = None
    if not ids:
        return []
    on_today = {a.subject: a for a in m.today_items() if a.subject in ids}
    workdays = panel.browse._workdays()
    box = QWidget(objectName="tpNow")
    box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(3, 2, 0, 2)
    lay.setSpacing(0)
    heading = QLabel(head_text(len(ids)), objectName="tpNowHead")
    heading.setToolTip(HEAD_TIP)
    lay.addWidget(heading)
    marks = task_tile.marks(m, today)
    for i, task_id in enumerate(ids):
        t = m.task(task_id)
        a = on_today.get(task_id)
        tile = task_tile.tile(m, task_id, today, marks, hide=("today",), flat=True)
        # The current task has the accent down its left edge; no row has its priority's strip (release 5.340, decision 1665).
        row = NowRow(panel, a.id if a else None, task_id, t.title, "" if a else "Not on Today", None, t.state,
                     tokens.colour("accent") if i == 0 else "", tile, first=i == 0)
        if a is not None:  # where it goes when it leaves Now: its band and half (decisions 820 and 952)
            row.band = m.today_band(a)
            row.urgent = urgency.is_urgent(m, task_id, today, workdays)
        lay.addWidget(row)
        panel.now_rows.append(row)
    panel.now_row = panel.now_rows[0]
    panel.now_head = heading
    panel._add(box)  # not one of the panel's extras, which go at rest: Now stays, at rest and widened
    return ids


_NOW_ROW: type | None = None


def NowRow(*args, first: bool = True, **kwargs):  # noqa: N802 - it makes the class once, when the panel's module is there, then an instance
    """A task's row under Now in the side panel: a Today row (``today_panel._Row``) selected and keyed as one since
    release 5.327 (decision 1612), and, when the task isn't on Today, has no tick and the tile's own menu. The first (``first``), the current task, has the
    ``now`` ground and Log progress and Work window always shown at its end (release 5.340, decision 1664); the others are plain rows with a
    Today row's Later and Work on it (release 5.219, decision 951). Each is dragged as a Today row is, while the panel is
    widened: within Now, or out onto the list (decision 952). Its menu has Move to top and Move to bottom of Now. A row for a
    task that isn't on Today opens nothing on a click (decision 1040): since release 5.228 (the design workspace's
    ``docs/mods/views-standard-plan.md``, row 7) its menu has **Details**, the panel's detail, as a Due row's has."""
    global _NOW_ROW
    if _NOW_ROW is None:
        from docrepo.ui import panel_select
        from docrepo.ui import today_panel as tp

        class _NowRow(tp._Row):
            part = panel_select.NOW

            def __init__(self, *a, first: bool = True, **k) -> None:
                self.first = first
                super().__init__(*a, **k)
                self.on_now = True
                self.setProperty("now", first)

            def bar_links(self) -> list:
                if not self.first:
                    return super().bar_links()
                from docrepo.ui import workspace as workspace_ui

                browse, task_id = self.panel.browse, self.task_id  # it's being worked already (decision 882)
                return [(LOG, lambda: browse.ctx.log_progress(task_id), LOG_TIP),
                        (WORKSPACE, lambda: workspace_ui.open_workspace(browse, task_id), WORKSPACE_TIP)]

            def show_buttons(self, on: bool) -> None:
                super().show_buttons(on or (self.first and self.width() >= NOW_BUTTONS_FROM))

            def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
                super().resizeEvent(event)
                if self.first:  # shown at rest only while its title has room beside them
                    self.show_buttons(self.underMouse())

            def set_wide(self, wide: bool) -> None:
                super().set_wide(wide)
                if self.item_id is None:
                    self.tick.hide()

            def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
                if self.item_id is not None:
                    super().mouseReleaseEvent(event)
                else:
                    self._press = None

            def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
                event.accept()
                panel = self.panel
                if self.item_id is not None:
                    panel.row_menu(self, event.globalPos())
                    return
                from docrepo.ui import task_tile as tile_ui

                from docrepo.ui.today_panel import DETAILS_TIP

                task_id = self.task_id
                # Details first of its own lines (release 5.228, row 7).
                own = [("Details\tEnter", lambda: panel.open_detail(None, task_id), DETAILS_TIP),
                       *now_moves(panel.browse, task_id, [r.task_id for r in panel.now_rows])]
                menu = tile_ui.tile_menu(panel.browse, task_id, panel, own,
                                         state_pick=lambda to, branch: panel.browse.set_state(task_id, to, branch, panel.refresh, panel.tell_state))
                if menu is not None:
                    panel.run_menu(menu, event.globalPos())
                    menu.deleteLater()
                    panel.refresh()

        _NOW_ROW = _NowRow
    return _NOW_ROW(*args, first=first, **kwargs)
