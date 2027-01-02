"""The task tile's Qt side (release 5.138, the task tile plan's decisions 563 to 579).

- ``fill_menu``: the one right-click menu every tile has (decision 573).
- ``open_task``: what a tile's double-click and Enter do (572).
- ``TileWidget``: the tile painted as a widget, for the places that are widgets rather than item views: the Today side
  panel (576) and the Priorities board's cards and rows (575).

The browse window's lists paint their tiles in ``tree_view.HtmlDelegate``, and pages write theirs as HTML. What a tile
says is ``docrepo.task_tile``.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QMenu, QSizePolicy, QToolTip, QWidget

from docrepo import task_tile, usage_count
from docrepo.markup import plain_tip
from docrepo.model import PRIORITY_NAMES
from docrepo.ui import tokens
from docrepo.ui.icons import icon, tinted

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: One of a view's own lines on a tile's menu: (label, clicked, tooltip), as a row's actions are.
Own = tuple[str, Callable[[], None], str]
#: A menu's key column: a tab, so the key lines up at the menu's right (``task_menus.key_column`` in the new look).
KEY = "	"
#: Discussion or meeting…'s tooltips on a tile's menu (release 5.241, the design workspace's
#: ``docs/mods/group-b-2026-12-03-plan.md``, decision 1069): on a meeting task, and on any other.
DISCUSS_MEETING_TIP = "This meeting's notes, summary and transcript"
DISCUSS_TASK_TIP = "A discussion under it, named by today's date: its notes, summary and transcript"
#: A tile's menu's two ways to open the task (release 5.228, the design workspace's ``docs/mods/views-standard-plan.md``,
#: decision 1011): the first is what a double-click does, as Settings' Open a task in says; the second the other one.
OPEN_WORK = "Open its work window"
OPEN_PAGE = "Open its page"

# ---- sizes, shared with the painted rows in tree_view.py ----
STATE = 16          # the state circle
MARK = 14           # a mark's icon
MARK_GAP = 3        # between marks
FLAG = 13           # Urgent's flag and the two-parents mark
KIND = 12           # a parent's or a routine task's mark, between the circle and the title (release 5.168, decision 786)
KIND_GAP = 5        # after the kind's mark
TICK_SLOT = 12      # the depth ticks' slot, in a flat list
DAYS_W = 46         # the days number's column, with its unit (release 5.183, decision 857: "50 d")
PRIORITY_EDGES = {"critical": "pri_critical", "high": "pri_high", "medium": "pri_medium", "parking": "pri_parking"}
#: The state circle's icon and colour token for each state, and a collection's folder: defined here only, for every tile
#: (release 5.168, decision 786: one recipe for the three renderers). Colour as well as shape since release 5.181 (decision 858):
#: not started grey, in progress the accent, parked violet, closed green.
STATE_ICONS = {"Not started": ("state-ns", "text3"), "In progress": ("state-ip", "accent"), "Parked": ("state-pk", "parked"),
               "Closed": ("state-cl", "success"), "Collection": ("folder", "text2")}  # a collection's folder (release 5.167)


def lead_of(state: str, project: bool = False) -> tuple[str, str]:
    """What stands before a task's title, as (icon, colour token): its state's circle or a collection's folder, or a project's
    layers in its own colour, grey once it's closed (release 5.340, decision 1660). The one recipe for every tile."""
    if project:
        return task_tile.PROJECT_ICON, "text2" if state == "Closed" else "project"
    return STATE_ICONS.get(state, STATE_ICONS["Not started"])


def lead_icon(t: task_tile.Tile) -> tuple[str, str]:
    """``lead_of`` for a tile."""
    return lead_of(t.state, t.project)


def marks_width(marks: tuple) -> int:
    """The room a tile's marks take: a slot for each kind the view shows."""
    return len(marks) * MARK + max(0, len(marks) - 1) * MARK_GAP if marks else 0


def days_colour(d: task_tile.Days) -> str:
    """The days number's colour token: critical when late, caution when soon, else the third grey (release 5.183)."""
    return {"over": "critical", "soon": "caution"}.get(d.kind, "text3")


def paint_ticks(painter: QPainter, x: int, mid: int, n: int) -> None:
    """Depth ticks (decision 570): one thin line a generation, at most ``task_tile.MAX_TICKS``, right-aligned in their slot
    that starts at ``x``, so the state circle after them keeps its place."""
    k = min(n, task_tile.MAX_TICKS)
    if k <= 0:
        return
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    colour = QColor(tokens.colour("control"))
    colour.setAlphaF(0.75)
    painter.setBrush(colour)
    right = x + TICK_SLOT - 2
    for i in range(k):
        painter.drawRoundedRect(right - i * 3 - 1, mid - 6, 1.5, 12, tokens.RADIUS_TICK, tokens.RADIUS_TICK)
    painter.restore()


def paint_kind(painter: QPainter, x: int, mid: int, tile: task_tile.Tile, scale: float, hits: list[tuple[QRect, str]]) -> int:
    """A tile's kind mark at ``x`` (release 5.168, decision 786): branches for a parent task, a loop for a routine task, in
    the secondary colour; nothing for a single task or a collection. Adds its rectangle and words to ``hits``; returns where
    the title starts."""
    mark = task_tile.kind_mark(tile)
    if mark is None:
        return x
    box = QRect(x, mid - KIND // 2, KIND, KIND)
    painter.drawPixmap(box.topLeft(), tinted(mark[0], tokens.colour("text2"), KIND, scale))
    hits.append((box, mark[1]))
    return x + KIND + KIND_GAP


def paint_marks(painter: QPainter, right: int, mid: int, marks: tuple, scale: float) -> list[tuple[QRect, str]]:
    """A tile's marks, their slots ending at ``right``: each where it's true, an empty slot where it isn't (decision 566).
    Returns each drawn mark's rectangle and tooltip, for hits."""
    out = []
    x = right - marks_width(marks)
    for mk in marks:
        if mk is not None:
            r = QRect(x, mid - MARK // 2, MARK, MARK)
            painter.drawPixmap(r.topLeft(), tinted(mk.icon, tokens.colour(mk.colour), MARK, scale))
            out.append((r, mk.tip))
        x += MARK + MARK_GAP
    return out


# ---- what a double-click opens (decision 572) ----
def open_task(browse: BrowseWindow, task_id: str) -> None:
    """A tile's double-click or Enter: the task's page, with the keyboard in it. In a view with the page beside, that page;
    from anywhere else (the side panel, the Priorities board, the quick summary), the browse window comes forward at the
    task's page in the Task tree, as the board's Open task did."""
    from docrepo.views import TASK_VIEWS

    m = browse.model()
    if task_id not in m.tasks:
        return
    usage_count.step("task.open")  # release 5.322
    if not browse.isVisible():
        browse.show_browse(task=task_id)
    elif browse.view in TASK_VIEWS:
        browse.select("task", task_id)
    else:
        browse.go_task(task_id)
    sizes = browse.split.sizes()
    if len(sizes) == 3 and sizes[2] < 200:  # the page pane was dragged shut: give it room again
        rest = sizes[1] + sizes[2]
        browse.split.setSizes([sizes[0], rest * 43 // 99, rest - rest * 43 // 99])
    browse.task_pane.setFocus(Qt.FocusReason.OtherFocusReason)
    from docrepo.ui.front import bring_to_front

    bring_to_front(browse)


def open_discussion(browse: BrowseWindow, task_id: str) -> None:
    """Discussion or meeting… on a tile's menu, and M on the side panel (release 5.241, decision 1069): what the browse
    window's M and the workspace's button do, a regular meeting's occurrence, a one-off meeting itself, or a new meeting
    under any other task, named by today's date (decision 1070)."""
    browse.open_capture(task=task_id, meeting=True)


# ---- the right-click menu (decision 573) ----
def others_on(browse: BrowseWindow, task_id: str) -> bool:
    """Whether someone besides the owner leads or is assigned the task, so Ask for an update has someone to ask."""
    t = browse.model().task(task_id)
    me = browse.ctx.settings.me
    return any(p != me for p in (*t.leads, *t.assignees))


def _copy(browse: BrowseWindow, text: str) -> None:
    QGuiApplication.clipboard().setText(text)
    browse.say(f"Copied: {text}")


def _priority_menu(browse: BrowseWindow, task_id: str, parent: QMenu) -> QMenu:
    """Priority: the four buckets and Not ranked with the board's keys, the current one ticked, then Urgent."""
    from docrepo import bulk, edits, priorities

    m = browse.model()
    t = m.task(task_id)
    menu = QMenu("Priority", parent)
    menu.setIcon(icon("priorities"))
    menu.setToolTipsVisible(True)
    picks = [(key, label, str(i + 1)) for i, (key, label) in enumerate(PRIORITY_NAMES.items())] + [("", "Not ranked", "0")]
    for key, label, k in picks:
        a = menu.addAction(f"{label}{KEY}{k}")
        a.setCheckable(True)
        a.setChecked((t.priority or "") == key)
        a.triggered.connect(lambda _=False, key=key: browse._do(  # no view's count follows a priority (release 5.159)
            lambda: edits.set_priority(browse.conn, browse.ctx.data_root, browse.ctx.fs, task_id, key, None, browse._now()), ("task", task_id),
            counts=False, reach=priorities.reach(m, task_id)))
    menu.addSeparator()
    urgent = menu.addAction(icon("urgent"), "Urgent")
    urgent.setCheckable(True)
    urgent.setChecked(bool(t.urgent))
    urgent.triggered.connect(lambda on: browse._do(
        lambda: edits.bulk_edit(browse.conn, browse.ctx.data_root, browse.ctx.fs, browse.ctx.settings, [task_id],
                                bulk.BulkEdit(fields={"urgent": bool(on)}), browse._now()), ("task", task_id)))
    return menu


def _copy_menu(browse: BrowseWindow, task_id: str, parent: QMenu) -> QMenu:
    t = browse.model().task(task_id)
    menu = QMenu("Copy", parent)
    menu.setIcon(icon("copy"))
    menu.addAction("Title", lambda: _copy(browse, t.title))
    menu.addAction(f"ID ({task_id})", lambda: _copy(browse, task_id))
    menu.addAction("Title and ID", lambda: _copy(browse, f"{t.title} (#{task_id})"))
    return menu


def fill_menu(browse: BrowseWindow, task_id: str, menu: QMenu, own: Iterable[Own] = (), *, anchor: QWidget | None = None,
              after: Callable[[], None] | None = None, tell: Callable[[str, Callable[[], None] | None], None] | None = None,
              ask_first: bool = False, open_it: bool = True, state_pick: Callable[[str, bool], None] | None = None,
              work_first: bool | None = None, enter: bool = False, default: bool = True) -> None:
    """A tile's right-click menu, the same on every tile (decision 573), after anything already in ``menu``:

    1. The two ways to open it, then Work on it, then Add to Now (release 5.228, the design workspace's
       ``docs/mods/views-standard-plan.md``, decision 1011). The first line, bold and the menu's default, is what a
       double-click does, as Windows has a menu's default: **Open its work window** or **Open its page**, as Settings'
       Open a task in says (``task_open.opens_workspace``; ``work_first`` says it instead). The second is the other one,
       as Shift and a double-click. **Work on it** (W), third, opens its work window and puts it first on Now
       (``current_ui.work_on``), so Now changes only when the owner means it to; **Add to Now** (Shift+W) puts it last
       there. With ``enter`` (a list's rows, the Priorities board, the Timeline, where Enter opens as a double-click
       does), the first two say Enter and Shift+Enter in their key column; elsewhere (the side panel, whose Enter shows its
       detail; Find files; a page; the work window's chain) they say no key. A collection opens only at its page, so it has
       no second line. Without ``default`` (Find files, whose own Enter line is first and the menu's default), neither is
       bold nor the default. A task on Now starts with Stop working on it (release 5.177, decision 827; any task on Now since
       5.219, decision 950);
    2. the view's ``own`` lines (Today's Done, Later and Remove; an agenda's Discussed; Reminders' Clear; Find files' Show
       what's in it), with Ask for an update first in Waiting on others (``ask_first``);
    3. State, Add to, Ask for an update (on a task someone else is on), Agent action… (release 5.318, decision 1550; not
       on a collection);
    4. Note, Update, Discussion or meeting (since release 5.241, decision 1069), New task under this one;
    5. Edit (with Quick edit), Priority and Copy.

    Nothing for a gone or discarded task. ``after`` and ``tell`` are a tree move's, and ``state_pick`` a state's, for a
    place outside the browse window that redraws itself (the side panel)."""
    from docrepo import task_commands
    from docrepo.kinds import placeless
    from docrepo.meeting_place import FILE_TIP, FILE_UNDER
    from docrepo.ui import meeting_place, t_mails, task_menus

    m = browse.model()
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        return
    menu.setToolTipsVisible(True)
    if not menu.isEmpty():
        menu.addSeparator()
    own = list(own)
    if placeless(m, t) and not any(a[0] == FILE_UNDER for a in own):  # a meeting with no project or task (release 5.343, decision 1732)
        own.insert(0, (FILE_UNDER, lambda: meeting_place.file_under(browse, task_id, anchor), FILE_TIP))
    if open_it:
        from docrepo.ui import task_open
        from docrepo.ui import workspace as workspace_ui

        if work_first is None:
            work_first = task_open.opens_workspace(browse, task_id)

        from docrepo import current
        from docrepo.ui import current_ui

        k = task_menus.key_column()
        # The menu of a task on Now starts with its end (release 5.177, decision 827; any task on Now since 5.219, decision 950).
        on_now = current.is_on_now(browse.conn, task_id, m)
        if on_now:
            stop = menu.addAction(icon("close"), current_ui.STOP, lambda: current_ui.stop(browse, task_id))
            stop.setToolTip("Off Now: it's no longer one of the tasks you're working on; the next on Now comes up if it was first")
            menu.addSeparator()
        # The two ways to open it (decision 1011): the first what a double-click does, the second Shift's, each only opening.
        keys = ("Enter", "Shift+Enter") if enter else ("", "")
        window = QAction(icon("workspace"), OPEN_WORK, menu)
        window.setToolTip("Its work window, a window of its own, to do the work: Now stays as it is")
        window.triggered.connect(lambda: workspace_ui.open_workspace(browse, task_id))
        page = QAction(icon("open"), OPEN_PAGE, menu)
        page.setToolTip("Its page in the browse tool, with the keyboard in it: Now stays as it is")
        page.triggered.connect(lambda: open_task(browse, task_id))
        # A collection opens only at its page, Shift too (``task_open.opens_workspace``): no second line for it.
        first, second = (window, page) if work_first else (page, None if t.collection else window)
        for a, key in zip((first, second), keys):
            if a is None:
                continue
            if key:
                a.setText(f"{a.text()}{k}{key}")
        if default:
            f = QFont(first.font())
            f.setBold(True)
            first.setFont(f)
        # Work on it, a line of its own (decision 1011): it opens the work window and makes the task the current one too
        # (release 5.177, decision 826), first on Now (5.219, decision 949).
        work = QAction(icon("workspace"), f"{workspace_ui.WORK_ON_IT}{k}W", menu)
        work.setToolTip(workspace_ui.WORK_TIP + "; it becomes the task you're working on, first on Today under Now")
        work.triggered.connect(lambda: current_ui.work_on(browse, task_id))
        add = None  # Add to Now, after Work on it: at the bottom of Now, opening nothing (decision 949)
        if not on_now and current.can_be_on_now(m, task_id):
            add = QAction(icon("add"), f"{current_ui.ADD}{k}{current_ui.ADD_KEY}", menu)
            add.setToolTip(current_ui.ADD_TIP)
            add.triggered.connect(lambda: current_ui.add_to_now(browse, task_id))
        for a in (first, second, work, add):
            if a is not None:
                menu.addAction(a)
        if default:
            menu.setDefaultAction(first)
    own = list(own)
    if own or ask_first:
        menu.addSeparator()
        if ask_first:
            t_mails.add_ask(browse, task_id, menu)
        for label, clicked, tip in own:
            a = menu.addAction(label, clicked)
            a.setToolTip(tip)
    menu.addSeparator()
    if state_pick is not None:
        from docrepo.ui.state_menu import state_menu

        menu.addMenu(state_menu(menu, m, task_id, state_pick, wait=browse.wait_on(task_id)))
    else:
        sub = browse.state_menu_for(task_id, menu)
        if sub is not None:
            menu.addMenu(sub)
    menu.addMenu(task_menus.add_to_menu(browse, task_id, menu))
    if not ask_first and others_on(browse, task_id):
        t_mails.add_ask(browse, task_id, menu)
    # Agent action… (release 5.318, decision 1550), under Ask for an update: one piece of work asked of Copilot on this task.
    from docrepo.ui import agent_action

    agent_action.add_menu(browse, task_id, menu, anchor.window() if anchor is not None else None, f"{task_menus.key_column()}G")
    add_wait_lines(browse, task_id, menu)
    put = task_commands.put_under(m, task_id)
    if put is not None:
        task_menus.fill(menu, [put], lambda e: task_menus.run(browse, task_id, e, anchor, after, tell))
    menu.addSeparator()
    k = task_menus.key_column()
    menu.addAction(icon("note"), f"Note…{k}N", lambda: browse.open_capture(task=task_id, mode="note")).setToolTip("A note on its notes page")
    menu.addAction(icon("update"), f"Update…{k}U", lambda: browse.open_capture(task=task_id, mode="update")).setToolTip(
        "Its state, latest update, dates and more")
    menu.addAction(icon("people"), f"Discussion or meeting…{k}M", lambda: open_discussion(browse, task_id)).setToolTip(
        DISCUSS_MEETING_TIP if t.meeting else DISCUSS_TASK_TIP)  # release 5.241, decision 1069
    menu.addAction(icon("add"), f"New task under this one…{k}T", lambda: browse.open_capture(task=task_id, mode="new_task"))
    menu.addSeparator()
    edit = task_menus.edit_menu(browse, task_id, menu, anchor, after, tell)
    actions = edit.actions()
    quick = QAction("Quick edit…", edit)
    quick.setToolTip("Its dates, people and hours, in words")
    quick.triggered.connect(lambda: browse.quick_edit(task_id, QRect(QCursor.pos(), QSize(1, 1))))
    edit.insertAction(actions[1] if len(actions) > 1 else None, quick)
    menu.addMenu(edit)
    if not t.collection:  # a collection has no priority (release 5.167, decision 774)
        menu.addMenu(_priority_menu(browse, task_id, menu))
    menu.addMenu(_copy_menu(browse, task_id, menu))
    from docrepo.ui import collections_ui

    collections_ui.add_kind_lines(browse, task_id, menu)  # release 5.167, decision 779


def add_wait_lines(browse: BrowseWindow, task_id: str, menu: QMenu) -> None:
    """Release 5.139's wait on a tile's menus (the task tile plan's decision 567): Log progress…, and Got it while the task
    waits. On the right-click menu after Ask for an update, and at the end of the circle's menu, under a line, as the owner
    looks for "waiting" where a state is set. Nothing on a closed or discarded task."""
    from docrepo import waits as wait_records

    m = browse.model()
    t = m.tasks.get(task_id)
    if t is None or t.discarded or t.state == "Closed" or t.collection:  # a collection isn't work (release 5.167)
        return
    menu.setToolTipsVisible(True)
    logged = menu.addAction(icon("waiting"), "Log progress…", lambda: browse.ctx.log_progress(task_id))
    logged.setToolTip("A line of what you did, who you're waiting on and when to follow up")
    wait = wait_records.current(m, task_id)
    if wait is not None:
        got = menu.addAction(icon("state-cl"), "Got it", lambda: browse.got_it(task_id))
        got.setToolTip(wait_records.got_it_tip(wait))


def tile_menu(browse: BrowseWindow, task_id: str, parent: QWidget | None, own: Iterable[Own] = (), **options) -> QMenu | None:
    """A tile's right-click menu, made: None for a gone or discarded task."""
    menu = QMenu(parent)
    fill_menu(browse, task_id, menu, own, **options)
    if menu.isEmpty():
        menu.deleteLater()
        return None
    return menu


# ---- a tile's parts as widgets: a Priorities card's (decision 575) ----
class MarksDays(QWidget):
    """A tile's marks and its days, at the end of a Priorities card's facts line, where the card keeps its wrapping title."""

    def __init__(self, tile: task_tile.Tile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tile = tile
        self._hits: list[tuple[QRect, str]] = []
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(marks_width(tile.marks) + (6 if tile.marks else 0) + DAYS_W, 18)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        mid = r.center().y() + 1
        self._hits = []
        if self.tile.days is not None:
            d = self.tile.days
            p.setFont(tokens.ui_font(tokens.CAPTION, semibold=bool(d.kind)))  # semibold only when soon or late (decision 857)
            p.setPen(QColor(tokens.colour(days_colour(d))))
            box = QRect(r.right() - DAYS_W, r.top(), DAYS_W, r.height())
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, ("◆ " if d.deadline else "") + d.shown)
            self._hits.append((box, d.tip))
        if self.tile.marks:
            self._hits += paint_marks(p, r.right() - DAYS_W - 6, mid, self.tile.marks, self.devicePixelRatioF())
        p.end()

    def event(self, e) -> bool:  # noqa: D102 - Qt's
        if e.type() == e.Type.ToolTip:
            for box, tip in self._hits:
                if box.contains(e.pos()):
                    QToolTip.showText(e.globalPos(), plain_tip(tip), self)
                    return True
        return super().event(e)


# ---- a tile as a widget: the Today side panel and the Priorities board ----
#: The least of a title left in sight beside a tile's ``named`` words (release 5.335), in pixels.
NAMED_TITLE = 76


class TileWidget(QWidget):
    """A ``task_tile.Tile`` painted on one line (the panel's rows, a Priorities card's title line and the rows inside a
    card). Its circle is a button (``state_clicked``); a double-click sends ``opened``; the right-click is the owner's
    (``contextMenuEvent`` of the place it's in). It paints no background: the place it's in gives the tile's tone."""

    state_clicked = Signal(str, QPoint)
    opened = Signal(str)

    def __init__(self, tile: task_tile.Tile, parent: QWidget | None = None, *, font: QFont | None = None, edge: bool = False,
                 circle: bool = True) -> None:
        super().__init__(parent)
        self.tile = tile
        self.edge = edge
        self.circle = circle
        if tile.project:  # a project's title is Semibold wherever its tile is (release 5.340, decision 1660)
            font = tokens.ui_font(font.pointSizeF() if font is not None else tokens.BODY, semibold=True)
        self._font = font or tokens.ui_font()
        self._hits: list[tuple[QRect, str]] = []
        self._circle_rect = QRect()
        self._lit = False
        self._pressed_circle = False
        #: At rest in the side panel (decision 576): the circle, the title and the days, without depth ticks or marks.
        self.compact = False
        #: Words the place adds under the tile's own tooltip: the side panel's project, "reminder" and "since…", which had
        #: a second line until release 5.165 (decision 772).
        self.more_tip = ""
        #: Its hover is a preview card's (release 5.200, the design workspace's today-work-preview-plan.md, decision 887): no
        #: tooltip of its own, so none covers the card; its circle's, its marks' and its days' stay.
        self.previewed = False
        #: Room kept clear at its right end for the place's own buttons, in place of the days (release 5.340, decision 1664),
        #: and the token of its quiet days: the panel's zones ask for the second grey, which reads on their grounds.
        self.reserve = 0
        self.quiet = "text3"
        #: Quiet words after the title, kept in sight, the title cut before them; none at rest (release 5.335, decision 1652:
        #: a key date whose day has come, on Today's rows in the side panel).
        self.named = ""
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{tile.title}, {tile.state}")
        self._tip()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(160, max(24, QFontMetrics(self._font).height() + 8))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(60, self.sizeHint().height())

    def set_tile(self, tile: task_tile.Tile) -> None:
        self.tile = tile
        self._tip()
        self.update()

    def set_more_tip(self, text: str) -> None:
        """Words under the tile's own tooltip (decision 772)."""
        self.more_tip = text
        self._tip()

    def set_previewed(self, on: bool = True) -> None:
        """Its hover is a preview card's (decision 887): its own tooltip goes; the spots' stay."""
        self.previewed = on
        self._tip()

    def _tip(self) -> None:
        if self.previewed:
            self.setToolTip("")
            return
        own = task_tile.tooltip(self.tile, PRIORITY_NAMES)
        self.setToolTip(plain_tip(chr(10).join(x for x in (own, self.more_tip) if x)))

    def set_compact(self, on: bool) -> None:
        if on != self.compact:
            self.compact = on
            self.update()

    def set_reserve(self, width: int) -> None:
        """Keep ``width`` pixels clear at the right end, the days going while it's kept (release 5.340); 0 for none."""
        if width != self.reserve:
            self.reserve = width
            self.update()

    def circle_rect(self) -> QRect:
        return QRect(self._circle_rect)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        t = self.tile
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = self.devicePixelRatioF()
        r = self.rect()
        mid = r.center().y() + 1
        x = 4
        if self.edge and t.priority in PRIORITY_EDGES:
            p.fillRect(0, 2, 3, r.height() - 4, QColor(tokens.colour(PRIORITY_EDGES[t.priority])))
        if t.depth >= 0 and not self.compact:
            paint_ticks(p, x, mid, t.depth)
            x += TICK_SLOT + 2
        self._hits = []
        if self.circle:
            name, colour = lead_icon(t)
            self._circle_rect = QRect(x - 2, mid - STATE // 2 - 2, STATE + 4, STATE + 4)
            if self._lit:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(tokens.colour("pressed")))
                p.drawRoundedRect(self._circle_rect, tokens.RADIUS, tokens.RADIUS)
            p.drawPixmap(QPoint(x, mid - STATE // 2), tinted(name, tokens.colour(colour), STATE, scale))
            x += STATE + 8
        x = paint_kind(p, x, mid, t, scale, self._hits)
        right = r.right() - 4
        fm = QFontMetrics(self._font)
        if t.days is not None and not self.reserve:
            p.setFont(tokens.ui_font(tokens.CAPTION, semibold=bool(t.days.kind)))  # semibold only when soon or late (decision 857)
            p.setPen(QColor(tokens.colour(days_colour(t.days) if t.days.kind else self.quiet)))
            text = ("◆ " if t.days.deadline else "") + t.days.shown
            box = QRect(right - DAYS_W, r.top(), DAYS_W, r.height())
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)
            self._hits.append((box, t.days.tip))
        right -= self.reserve or DAYS_W + 4
        if t.marks and not self.compact:
            self._hits += paint_marks(p, right, mid, t.marks, scale)
            right -= marks_width(t.marks) + 6
        extras = [(n, tip) for n, tip, on in (("urgent", "Urgent", t.urgent), ("parents", t.parents, bool(t.parents))) if on]
        room = right - x - sum(FLAG + 6 for _ in extras)
        named = ""
        if self.named and not self.compact and room - NAMED_TITLE >= 48:
            named = task_tile.fit_named(self.named, room - NAMED_TITLE, fm.horizontalAdvance,
                                        lambda s, w: fm.elidedText(s, Qt.TextElideMode.ElideRight, int(w)))
            room -= fm.horizontalAdvance(named) + 8
        title = task_tile.fit_title(t.title, room, fm.horizontalAdvance, lambda s, w: fm.elidedText(s, Qt.TextElideMode.ElideRight, int(w)))
        f = QFont(self._font)
        f.setStrikeOut(t.closed)
        p.setFont(f)
        p.setPen(QColor(tokens.colour("text2" if t.closed else "text")))
        w = fm.horizontalAdvance(title)
        p.drawText(QRect(x, r.top(), w + 2, r.height()), Qt.AlignmentFlag.AlignVCenter, title)
        x += w + 6
        for name, tip in extras:
            box = QRect(x, mid - FLAG // 2, FLAG, FLAG)
            p.drawPixmap(box.topLeft(), tinted(name, tokens.colour("critical" if name == "urgent" else "text2"), FLAG, scale))
            self._hits.append((box, tip))
            x += FLAG + 6
        if named:
            p.setFont(self._font)
            p.setPen(QColor(tokens.colour("text2")))
            box = QRect(x + 2, r.top(), fm.horizontalAdvance(named) + 2, r.height())
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter, named)
            self._hits.append((box, self.named))
        p.end()

    def event(self, e) -> bool:  # noqa: D102 - Qt's
        if e.type() == e.Type.ToolTip:
            for box, tip in self._hits:
                if box.contains(e.pos()):
                    QToolTip.showText(e.globalPos(), plain_tip(tip), self)
                    return True
            if self.circle and self._circle_rect.contains(e.pos()):
                QToolTip.showText(e.globalPos(), task_tile.state_words(self.tile), self)
                return True
        return super().event(e)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802 - Qt's name
        lit = self.circle and self._circle_rect.contains(e.position().toPoint())
        if lit != self._lit:
            self._lit = lit
            self.setCursor(Qt.CursorShape.PointingHandCursor) if lit else self.unsetCursor()
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if self._lit:
            self._lit = False
            self.unsetCursor()
            self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        self._pressed_circle = False
        if e.button() == Qt.MouseButton.LeftButton and self.circle and self._circle_rect.contains(e.position().toPoint()):
            e.accept()
            self._pressed_circle = True
            self.state_clicked.emit(self.tile.task_id, self.mapToGlobal(self._circle_rect.bottomLeft() + QPoint(0, 2)))
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if self._pressed_circle:  # the circle's click is the state menu's alone: the row under it doesn't open too
            self._pressed_circle = False
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if self.circle and self._circle_rect.contains(e.position().toPoint()):
            e.accept()
            return
        e.accept()
        self.opened.emit(self.tile.task_id)
