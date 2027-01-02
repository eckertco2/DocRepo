"""The task page with its notes page (release 5.25; the notes page plan's "The task page in three parts").

The task page was one HTML view. Its notes page is edited in place, so the task page is three parts in one scroll:
the facts (``detail.task_page`` "top": where it sits, its status, When, Who, its agenda, subtasks and Details), the
Notes heading with the format bar and its menu, the Checklist summary (release 5.26, ``checklist_summary``), the notes
page's editor (``NotesEdit``), as tall as its text, and the history ("bottom": Captures, Status log, Summaries, Files). The two HTML parts are ``PageView``s as tall as their pages, so the pane has the one scroll bar. A wheel notch
glides there, and the scroll keeps the caret in view as you type (the Qt sample's findings).

Since release 5.230 (the design workspace's ``docs/mods/views-standard-plan.md``, decisions 958 and 1015) the Today side
panel's detail is this pane too, in its narrow form (``TaskPane(narrow=True)``): the facts grid in one column and the sections
folded at first but Key dates and Subtasks, their folds shared with the task page's.

Since release 5.260 (the design workspace's ``docs/mods/notes-tasks-plan.md``, release F: decisions 1097 and 1098) the sticky
title line says where you are: the task's title, the day line and the topic the caret is in, or the view's top ("Line 2
coating trial · Thu 3 Dec › Vendor quotes"); and while a topic is zoomed into it shows, wherever the page is scrolled, the
way back: "‹ Line 2 coating trial" all the way out, a topic zoomed into on the way a step back, and "Ctrl+[ or Esc".
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import QEasingCurve, QEvent, QMimeData, QPoint, QPropertyAnimation, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QShortcut, QTextCursor, QTextLength, QTextTable
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLayout, QMenu, QPushButton, QScrollArea, QScrollBar,
                               QSizePolicy, QToolButton, QToolTip, QVBoxLayout, QWidget)
from shiboken6 import isValid

from docrepo import nesting, topics
from docrepo.detail import esc
from docrepo.markup import plain_tip
from docrepo.ui import page_extras, selection_bar, tokens, topic_zoom
from docrepo.ui.icons import icon
from docrepo.ui.checklist_summary import ChecklistSummary
from docrepo.ui.notes_edit import LEFT, NotesEdit
from docrepo.ui.notes_outline import NUMBER, OUTLINE_MIN_TEXT, OUTLINE_WIDTH, NotesOutline, OutlineSlot
from docrepo.detail import OWN_EDGE_GAP, OWN_EDGE_WIDTH, RAIL, SIDE_BY_SIDE
from docrepo.ui.page_view import FitPageView, layout_of
from docrepo.ui.task_header import GROUND_IN, GROUND_PAD, Expander, TaskHeader
from docrepo.ui.rich_edit import FormatBar

#: The widest the Notes frame gets, as the task page's HTML stops widening at 1040 px (release 5.21).
NOTES_MAX = 1040
#: The most characters a line of notes holds (release 5.83, the task pane review's R11): the frame's chrome keeps its width,
#: the text stops at about 90 characters, the top of Butterick's 45 to 90 (Segoe UI Variable's average character is 6 px
#: at the Body size, so 90 is 552 px: narrower than the usual pane's 628 px of text, and far from the wide page's 1,000).
NOTES_LINE = 90
#: The page's left edge (release 5.185, the redesign's decision 859): the task page and the workspace's middle start their words
#: this far in, whatever their caller asks for, so the notes' 28 px gutter for fold arrows and marks fits in the margin (5.186).
PAGE_EDGE = 32
#: How long the format bar stays after the caret leaves the notes, so a click on one of its menus keeps it (release 5.83, R8).
BAR_LINGER_MS = 200
#: How close to a landmark the pointer has to be, in pixels along the scroll bar, for its tooltip (release 5.86).
LANDMARK_NEAR = 4


class LandmarkBar(QScrollBar):
    """The pane's scroll bar with landmarks (release 5.86, the task pane review's R9): a short line across the bar where
    each heading of the notes page sits in the scroll, the owner's headings in the accent and the day dividers in the
    handle's hover grey, with the heading's words in a tooltip. Alexander et al. (2009) and Mollashahi, Uddin and
    Gutwin (2018) found such marks cut the time to get back to a place on a long page."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self.marks: list[tuple[int, int, bool, str]] = []  # (top on the page, level, whether it's a day, text)
        self.total = 0  # the page's height, which the whole bar stands for

    def set_marks(self, marks: list[tuple[int, int, bool, str]], total: int) -> None:
        if (marks, total) != (self.marks, self.total):
            self.marks, self.total = list(marks), total
            self.update()

    def bar_y(self, page_y: int) -> int:
        """Where a place on the page falls along the bar."""
        return round(page_y / self.total * (self.height() - 4)) + 2 if self.total > 0 else 0

    def marks_near(self, y: int) -> list[str]:
        return [text for top, _level, _day, text in self.marks if abs(self.bar_y(top) - y) <= LANDMARK_NEAR]

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        if not self.marks or self.total <= 0:
            return
        p = QPainter(self)
        heading = QColor(tokens.colour("text2"))  # grey since release 5.186, as the outline's current row lost the accent
        divider = QColor(tokens.colour("scroll_hover"))
        for top, _level, day, _text in self.marks:
            p.fillRect(QRect(2, self.bar_y(top), self.width() - 4, 2), divider if day else heading)
        p.end()

    def event(self, event) -> bool:  # noqa: D102 - Qt's
        if event.type() == QEvent.Type.ToolTip:
            near = self.marks_near(event.pos().y())
            if near:
                QToolTip.showText(event.globalPos(), "\n".join(near[:6]), self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


@dataclass(frozen=True)
class LineClick:
    """Where a click (or a double-click) on All notes' line was (release 5.269, the design workspace's
    ``docs/mods/notes-tasks-plan.md``, release M, CW9: decision 1308): the line's words as Qt has them (``text``), the
    click's place in them (``at``, a position in ``text``), the line's middle on the screen (``y``, global) and where the
    pointer was (``point``, global)."""

    text: str
    at: int
    y: int
    point: QPoint


class AllNotesView(FitPageView):
    """All notes (release 5.140, the notes consolidation plan's decisions 602 to 605): the pages read as one, read only,
    as tall as its HTML. A double-click on a line opens the page it's on at its block: ``edit_there`` carries the task and
    the block's capture (empty for lines typed on the page), read from the nearest "block:" anchor above the line.

    Since release 5.269 (the design workspace's ``docs/mods/notes-tasks-plan.md``, release M: CW9 to CW11, decisions 1308
    to 1310), in the work window's All notes, whose acting task its window names (``writes_for``), one click writes:

    - **The click** (CW9, 1308): a left press and release on a line under the soft edge (``own_at``: in the edge's words,
      not its bar, and on ``writes_for``'s page), moved less than Qt's drag distance, not on a link, with no Ctrl or Shift
      held, sends ``edit_there`` as the double-click does, with where it was (``take_spot``). A drag selects as before; a
      link is followed; another task's line selects, and its double-click edits there. The double-click that follows a
      click that wrote is that click's, so it does nothing more.
    - **The pointer** (CW9): the text cursor over the task's own lines, the arrow over the rest, a link's hand over a link.
    - **Enter** (CW11, 1310): writes at the end of the task's page (``edit_there`` with ``END``), as the write line does,
      unless Qt would follow a link on it (one chosen by Tab); then the link is followed.

    Elsewhere (the task page's All notes, the side panel's) ``writes_for`` is "" and nothing changes."""

    edit_there = Signal(str, str)
    #: The capture word ``edit_there`` and the write line's link (``detail.write_line_html``) carry for "at the end of the
    #: page" (CW10 and CW11, decisions 1309 and 1310).
    END = "end"

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("allNotes")
        #: The words of the line last double-clicked, for the workspace to find it on its page (release 5.202); ``take_clicked``.
        self.clicked_line = ""
        #: The acting task whose own lines a click writes in (release 5.269): its work window's; "" where a click only selects.
        self.writes_for = ""
        #: Where the line last clicked or double-clicked to write was (CW9); ``take_spot``.
        self.clicked_spot: LineClick | None = None
        self._down: QPoint | None = None  # a left press on the task's own lines, not on a link: a click that may write
        self._wrote_at = -1.0  # when a click last wrote (``time.monotonic``): the double-click that follows is its own

    def take_clicked(self) -> str:
        """The words of the line a double-click left, read once."""
        words, self.clicked_line = self.clicked_line, ""
        return words

    def take_spot(self) -> LineClick | None:
        """Where the line a click or double-click left was (CW9), read once."""
        spot, self.clicked_spot = self.clicked_spot, None
        return spot

    # ---- the task's own lines (release 5.269, CW9) ----
    @staticmethod
    def is_edge(frame) -> bool:
        """Whether a frame is the soft edge's table (``detail.own_edge``): three columns, the bar's and the gap's fixed at
        their widths, the bar's cell filled. Read from the table, so it holds in either theme."""
        if not isinstance(frame, QTextTable) or frame.columns() != 3:
            return False
        widths = frame.format().columnWidthConstraints()
        fixed = QTextLength.Type.FixedLength
        return (len(widths) == 3 and widths[0].type() == fixed and widths[0].rawValue() == OWN_EDGE_WIDTH
                and widths[1].type() == fixed and widths[1].rawValue() == OWN_EDGE_GAP
                and frame.cellAt(0, 0).format().background().style() != Qt.BrushStyle.NoBrush)

    def in_edge(self, cursor: QTextCursor) -> bool:
        """Whether a place is in the words beside a soft edge (its third cell, at any depth inside it), not its bar or gap."""
        frame = cursor.currentFrame()
        while frame is not None:
            if self.is_edge(frame):
                cell = frame.cellAt(cursor)
                return cell.isValid() and cell.column() == 2
            frame = frame.parentFrame()
        return False

    def own_at(self, pos: QPoint) -> tuple[str, str] | None:
        """The page and capture of the line at a point on the view, when it's ``writes_for``'s own (under the soft edge);
        None for any other line, or where nothing writes."""
        if not self.writes_for or not self.in_edge(self.cursorForPosition(pos)):
            return None
        found = self.block_at(pos)
        return found if found is not None and found[0] == self.writes_for else None

    def _keep_spot(self, pos: QPoint, point: QPoint) -> None:
        """The line at ``pos`` and the click's place in it, for its page to put the caret there and keep the line where it is."""
        cur = self.cursorForPosition(pos)
        middle = self.viewport().mapToGlobal(self.cursorRect(cur).center()).y()
        self.clicked_spot = LineClick(cur.block().text(), cur.positionInBlock(), middle, point)

    def _clicked_words(self, pos: QPoint) -> None:
        words = self.cursorForPosition(pos).block().text().replace("￼", "")
        self.clicked_line = " ".join(words.split())

    def _just_wrote(self) -> bool:
        return time.monotonic() - self._wrote_at <= QApplication.doubleClickInterval() / 1000

    def _pointer(self, pos: QPoint) -> None:
        """The text cursor over the task's own lines and the arrow elsewhere (CW9); over a link, Qt's hand stays."""
        if not self.writes_for or self.anchorAt(pos):
            return
        shape = Qt.CursorShape.IBeamCursor if self.own_at(pos) is not None else Qt.CursorShape.ArrowCursor
        if self.viewport().cursor().shape() != shape:
            self.viewport().setCursor(shape)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pos = event.position().toPoint()
        mods = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self._down = (pos if event.button() == Qt.MouseButton.LeftButton and not mods and not self.anchorAt(pos)
                      and self.own_at(pos) is not None else None)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pos = event.position().toPoint()
        if self._down is not None and (pos - self._down).manhattanLength() >= QApplication.startDragDistance():
            self._down = None  # a drag: it selects
        super().mouseMoveEvent(event)
        self._pointer(pos)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        down, self._down = self._down, None
        pos = event.position().toPoint()
        super().mouseReleaseEvent(event)
        if (down is None or event.button() != Qt.MouseButton.LeftButton or (pos - down).manhattanLength() >= QApplication.startDragDistance()
                or self.anchorAt(pos)):
            return
        found = self.own_at(pos)
        if found is None:
            return
        self._clicked_words(pos)
        self._keep_spot(pos, event.globalPosition().toPoint())
        self._wrote_at = time.monotonic()
        self.edit_there.emit(*found)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Enter writes at the end of the task's page (CW11), unless Qt follows a link on it."""
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
        if enter and self.writes_for and not self.link_chosen():
            event.accept()
            self.clicked_line, self.clicked_spot = "", None
            self.edit_there.emit(self.writes_for, self.END)
            return
        super().keyPressEvent(event)

    def link_chosen(self) -> str:
        """The link Enter follows here, as Qt finds it (``QWidgetTextControl``'s: only with a selection, which Tab makes of a
        link, the character after its start); "" for none."""
        c = QTextCursor(self.textCursor())
        if not c.hasSelection():
            return ""
        c.setPosition(c.selectionStart())
        c.movePosition(QTextCursor.MoveOperation.NextCharacter)
        return c.charFormat().anchorHref()

    @staticmethod
    def anchors_of(block) -> list[str]:
        out, it = [], block.begin()
        while not it.atEnd():
            out += it.fragment().charFormat().anchorNames()
            it += 1
        return out

    def block_at(self, pos: QPoint) -> tuple[str, str] | None:
        """The page and capture of the block a point on the view is in: the nearest "block:" anchor at or above it, the
        last on its line (a block of the workspace's own opened into a meeting's first line names it after the meeting's,
        release 5.202)."""
        b = self.cursorForPosition(pos).block()
        while b.isValid():
            for name in reversed(self.anchors_of(b)):
                if name.startswith("block:"):
                    _kind, task, capture = name.split(":", 2)
                    return task, capture
            b = b.previous()
        return None

    def anchor_top(self, name: str) -> int | None:
        """Where an anchor's line starts in the view, or None."""
        b = self.document().begin()
        while b.isValid():
            if name in self.anchors_of(b):
                return int(self.document().documentLayout().blockBoundingRect(b).top())
            b = b.next()
        return None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.writes_for and self._just_wrote():  # the click before it wrote already (CW9): it's that click's
            event.accept()
            return
        pos = event.position().toPoint()
        found = self.block_at(pos)
        if found is not None:
            self._clicked_words(pos)
            if self.own_at(pos) is not None:  # on the task's own lines it does what the click does (CW11)
                self._keep_spot(pos, event.globalPosition().toPoint())
            self.edit_there.emit(*found)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


def _show_menu(menu: QMenu, at: QPoint) -> None:
    """A menu shown at ``at`` and waited for, then let go."""
    menu.exec(at)
    menu.deleteLater()


class TaskPane(QScrollArea):
    """The task page's one scroll: ``top``, the Notes heading with its menu, ``notes``, and ``bottom``."""

    #: A Notes menu choice: "fold", "unfold", "old_days", "history", "outline" (the outline shown or hidden, release 5.113) or
    #: "added" (Show what DocRepo added, release 5.201).
    notes_menu = Signal(str)
    #: The pane crossed a width at which the page lays itself out differently (release 5.84; PageView's did this before).
    layout_changed = Signal()
    #: The Notes heading's switch (release 5.140, decision 602): "page" for This page, "all" for All notes.
    notes_mode = Signal(str)
    #: All notes' Group strip (release 5.157, decision 709): "day", "meeting" or "topic".
    notes_group = Signal(str)
    #: A link All notes asks the window to follow: a page picked in its outline ("allnotes:only:T…"), or a double-click's
    #: block ("notesgo:T…:C…", decision 605).
    all_notes_link = Signal(str)
    #: The outline beside the notes: the page's headings; the workspace's lists the chain's pages round them (release 5.152).
    OUTLINE = NotesOutline

    def __init__(self, css: str, margin: int, narrow: bool = False) -> None:
        super().__init__()
        margin = max(margin, PAGE_EDGE)  # one left edge for every page (release 5.185)
        self.setObjectName("taskPane")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.task_id: str | None = None
        #: The narrow form (the Today side panel's detail, release 5.230, the design workspace's
        #: ``docs/mods/views-standard-plan.md``, decision 1015), for widths under about 560 px: the facts grid in one column
        #: (``parts_width``) and the sections folded at first but Key dates and Subtasks (``TaskHeader``'s ``NARROW_OPEN``).
        self.narrow = narrow
        #: The page's own state (a meeting's row unfolded, All notes' window and its grouping) when it isn't the browse
        #: window's task page, whose state is the window's: the side panel's detail keeps its own (release 5.230).
        self.page_state = None
        #: The task card for a made tile's name on its notes, when its window has its own (the side panel's, release 5.230;
        #: ``NotesPages._tile_hover``); None for the browse window's.
        self.own_cards = None
        #: Where its messages go: the window it's in says them (``BrowseWindow.wire_notes``).
        self.say = lambda text, error=False: None
        #: Rename topic… on a topic's row in All notes By topic (release 5.260, decision 718): the window it's in renames, given
        #: the row's anchor (``docrepo.ui.rename_topic``); None where it can't, so the row has no menu.
        self.rename_topic: Callable[[str], object] | None = None
        #: How the outline's menu is shown at a point on the screen, and let go: at once; the side panel's detail through its
        #: own, which keeps the panel wide while it's open (``PanelDetail._run``).
        self.run_outline_menu: Callable[[QMenu, QPoint], None] = _show_menu
        self.setVerticalScrollBar(LandmarkBar(self))  # with landmarks for the page's headings (release 5.86)
        self._anim = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        inner = QWidget(objectName="taskPaneInner")
        lay = QVBoxLayout(inner)
        lay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.top, self.bottom = FitPageView(), FitPageView()
        self.all_view = AllNotesView()  # All notes (release 5.140), shown in the notes' frame in their place
        self.all_view.setFont(tokens.notes_font())  # its document's words, the notes' (release 5.282, decision 1311)
        for view in (self.top, self.bottom):
            view.document().setDefaultStyleSheet(css)
            view.document().setDocumentMargin(margin)
        # Release 5.84 (the task pane review's T2): the facts are a header of widgets (the head, the status card and the
        # groups as expanders), with ``top`` as the rail beside it on a wide pane, and the history an expander after the notes.
        self.header = TaskHeader(css, margin, narrow)
        self.top.setFixedWidth(RAIL + 2 * margin)
        self.top.hide()
        self.facts = QWidget(objectName="factsRow")
        fl = QHBoxLayout(self.facts)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        fl.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        fl.addWidget(self.header, 1)
        fl.addWidget(self.top, 0, Qt.AlignmentFlag.AlignTop)
        # "Captures and summaries" since release 5.173, its two tabs: History is the changes behind the update card now (decision 811).
        self.history = Expander("history", "Captures and summaries", css, margin, body=self.bottom)
        self._layout, self._margin = -1, margin
        for view in (*self.views(), *self.header.card.views()):
            view.viewport().installEventFilter(self)
        # The Notes heading is a section's head over the frame (release 5.113, the task panel plan's decision 423), on the
        # page's left edge with the other sections' titles; the frame holds only what's typed in.
        head = QWidget(objectName="notesHead")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hv = QVBoxLayout(head)
        # On the page's edge (release 5.186, decision 860); the gutter of the notes under it hangs in the margin. Since release
        # 5.225 (decisions 962 and 1003, which amend 860) the heading's row lies on a faint ground, as a section's head does,
        # in place of the hairline over it: the ground GROUND_IN from the pane's edge, the heading's words on the page's edge.
        hv.setContentsMargins(GROUND_IN, 0, 0, 6)
        hv.setSpacing(4)
        self.head_ground = QWidget(objectName="notesHeadRow")
        self.head_ground.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QHBoxLayout(self.head_ground)
        hl.setContentsMargins(margin - GROUND_IN, GROUND_PAD, GROUND_PAD, GROUND_PAD)
        hv.addWidget(self.head_ground)
        self.head_lines = hv
        self.title = QLabel("Notes", font=tokens.ui_font(tokens.SECTION, semibold=True))  # a section's head (release 5.186)
        self.saved = QLabel("", objectName="notesSaved")
        self.saved.setFont(tokens.ui_font(tokens.CAPTION))
        self.menu_button = QToolButton(objectName="notesMenu")
        self.menu_button.setIcon(icon("more"))
        self.menu_button.setToolTip("Notes: fold, what DocRepo added, and the page's history")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setAutoRaise(True)
        menu = QMenu(self.menu_button)
        menu.addAction("Fold all headings", lambda: self.notes_menu.emit("fold"))
        menu.addAction("Unfold all", lambda: self.notes_menu.emit("unfold"))
        # Days older than a fortnight folded as the page opens (release 5.86, R9, decision P7): off until the owner asks,
        # per task, since a folded day is hidden content; Jump to and the fold arrow open one.
        self.old_days_action = menu.addAction("Fold days older than two weeks")
        self.old_days_action.setCheckable(True)
        self.old_days_action.triggered.connect(lambda: self.notes_menu.emit("old_days"))
        # Release 5.69 retired "Day headings for new captures" (decision 119): new notes and captures always go under
        # their day's heading, or a note under its own headings (the notes workspace plan's decision 345).
        # Show what DocRepo added (release 5.201, the notes history plan's decision 895): off, the notes show only the notes
        # (no days, captions, file lines or updates); on, everything, as before. One setting for every page and All notes,
        # which the window keeps and sets here (``NotesPages.apply_show_added``). Folding old days is there only while it's on.
        menu.addSeparator()
        self.added_action = menu.addAction("Show what DocRepo added")
        self.added_action.setCheckable(True)
        self.added_action.setToolTip("Days, captions, file lines, updates and what each change line did, on every notes page and All notes")
        self.added_action.triggered.connect(lambda: self.notes_menu.emit("added"))
        # Task details (release 5.248, the notes tasks plan's decision 1091): every tile's people and Due at its line's end.
        # Kept per page, off until the owner turns it on; Alt+Shift+T on the page does the same (``NotesEdit``).
        self.details_action = menu.addAction("Task details\tAlt+Shift+T")
        self.details_action.setCheckable(True)
        self.details_action.setToolTip("Every tile's people and Due at its line's end, on this page")
        self.details_action.triggered.connect(lambda: self.notes_menu.emit("details"))
        self.old_days_action.setVisible(False)
        # Show the format bar (release 5.282, decision 1314): the fixed bar back in this row, and the capture window's over its
        # text; one setting for every window (``selection_bar.set_fixed_bars``). Off, a selection has its bar over it.
        self.format_bar_action = menu.addAction("Show the format bar")
        self.format_bar_action.setCheckable(True)
        self.format_bar_action.setToolTip("The bar of formatting buttons here and over the capture window's text; "
                                          "without it, selecting words brings a bar over them")
        self.format_bar_action.triggered.connect(lambda: self.notes_menu.emit("format_bar"))
        menu.addSeparator()
        menu.addAction("Page history…", lambda: self.notes_menu.emit("history"))
        self.menu_button.setMenu(menu)
        self.notes = NotesEdit()
        self.notes.use_selection_bar()  # the bar over the words selected (release 5.282, decision 1314)
        self.format_bar = FormatBar(self.notes)  # the capture window's, with the Checklist button (release 5.26)
        self.fixed_bar = False  # Show the format bar (release 5.282): off, the format bar is out of the row, room and all
        # A table (release 5.27, decision 128): rows and columns from the menu; Tab adds rows, right-click adds columns.
        self.table_button = QToolButton(objectName="notesTable")
        self.table_button.setIcon(icon("table"))
        self.table_button.setToolTip("Insert a table: the first row is its header. Tab moves between cells; right-click adds or removes rows and columns.")
        self.table_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.table_button.setAutoRaise(True)
        self.table_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        sizes = QMenu(self.table_button)
        for rows, columns in ((2, 2), (3, 2), (3, 3), (4, 4)):
            sizes.addAction(f"{columns} columns, {rows} rows", lambda r=rows, c=columns: self.notes.insert_table(r, c))
        self.table_button.setMenu(sizes)
        # Jump to (release 5.86, R9): the page's headings and days in a popover, from this button or Ctrl+G.
        self.jump_button = QToolButton(objectName="notesJump")
        self.jump_button.setIcon(icon("jump"))
        self.jump_button.setToolTip("Jump to a heading or a day on the page, or to the latest notes (Ctrl+G)")
        self.jump_button.setAutoRaise(True)
        self.jump_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.jump_button.clicked.connect(lambda: self.show_jump_menu())
        self._jump_menu: QMenu | None = None
        # The outline (release 5.113, the notes workspace plan's decision 349): a column of the page's headings at the
        # notes' left, shown or hidden by this button and kept for every task. Where it doesn't fit, Jump to stands in.
        self.outline_button = QToolButton(objectName="notesOutlineButton")
        self.outline_button.setIcon(icon("outline"))
        self.outline_button.setCheckable(True)
        self.outline_button.setAutoRaise(True)
        self.outline_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.outline_button.setToolTip("Show or hide the outline: the page's headings and days at the notes' left")
        self.outline_button.clicked.connect(self._outline_clicked)
        self.outline_on = True
        #: The heading picked in the outline, kept marked until the page is scrolled by hand (the scroll it made can leave
        #: an earlier heading at the top, near the page's end), and the scroll that pick left.
        self._outline_hold: int | None = None
        self._hold_value: int | None = None
        QShortcut(QKeySequence("Ctrl+G"), self, context=Qt.ShortcutContext.WidgetWithChildrenShortcut, activated=self._jump_key)
        # This page or All notes (release 5.140, decision 602): shown when there's more than the page to read; the choice is
        # kept per task, as a section's fold is.
        self.mode_strip = QWidget(objectName="typeStrip")
        self.mode_strip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        ml = QHBoxLayout(self.mode_strip)
        ml.setContentsMargins(2, 2, 2, 2)
        ml.setSpacing(2)
        self.mode_group = QButtonGroup(self.mode_strip)
        self.mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QPushButton] = {}
        # Tasks (release 5.246, the notes tasks plan's decision 1093): every tile on the page as a row, edited in place. It
        # shows once something wires it (``page_tasks.wire``, for the task page) and the page has a tile.
        for key, name, tip in (("page", "This page", "This task's notes page, where you read and write its notes"),
                               ("all", "All notes", "This page and the pages of every task and meeting under it, as one page by day, "
                                                    "each meeting as it was said: read only"),
                               ("tasks", "Tasks", "Every tile on this page as a row, made and to make: Who, Due, State and Today, "
                                                  "changed in place, and Copy as table for Excel")):
            b = QPushButton(name, objectName="subtle")
            b.setCheckable(True)
            b.setChecked(key == "page")
            b.setToolTip(tip)
            b.setAccessibleName(f"Notes: {name}")
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _=False, k=key: self._mode_clicked(k))
            self.mode_group.addButton(b)
            self.mode_buttons[key] = b
            ml.addWidget(b)
        self.mode_buttons["tasks"].hide()
        self.mode_strip.hide()
        self.all_mode = False
        #: Tasks (release 5.246): the list in the notes' place, while ``tasks_mode``. ``page_tasks.wire`` sets the view and
        #: these: whether Tasks is the task's kept choice, keeping it, whether the page has a tile, and drawing the rows.
        self.tasks_view: QWidget | None = None
        self.tasks_mode = False
        self.tasks_kept = lambda: False
        self.keep_tasks = lambda on: None
        self.has_tiles = lambda: False
        self.refresh_tasks = lambda: None
        self._more = False        # whether All notes has more than the page to read, as the window last said
        self._switching = False   # a click on the switch, being answered
        # All notes' Group strip (release 5.157, the notes topics plan's decision 709): By day, By meeting or By topic, shown
        # beside the switch while All notes is on, kept per task as the switch is.
        self.group_box = QWidget(objectName="notesGroup")
        self.group_box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        gl = QHBoxLayout(self.group_box)
        gl.setContentsMargins(0, 0, 8, 0)  # its gap before Saved, only while it shows: a narrow pane keeps its width
        gl.setSpacing(6)
        group_label = QLabel("Group", objectName="notesSaved")
        group_label.setFont(tokens.ui_font(tokens.CAPTION))
        gl.addWidget(group_label)
        self.group_strip = QWidget(objectName="typeStrip")
        gs = QHBoxLayout(self.group_strip)
        gs.setContentsMargins(2, 2, 2, 2)
        gs.setSpacing(2)
        self.group_group = QButtonGroup(self.group_strip)
        self.group_group.setExclusive(True)
        self.group_buttons: dict[str, QPushButton] = {}
        for key, tip in (("day", "All notes by day, oldest first: each meeting's notes as they were said"),
                         ("meeting", "All notes by task, then by meeting or day: each task's notes from each meeting, every day of them"),
                         ("topic", "All notes by task, then by topic heading: each topic's lines from every meeting and day, oldest first, "
                                   "then the lines under no topic heading")):
            b = QPushButton(topics.GROUPS[key], objectName="subtle")
            b.setCheckable(True)
            b.setChecked(key == topics.DEFAULT_GROUP)
            b.setToolTip(tip)
            b.setAccessibleName(f"All notes: {topics.GROUPS[key]}")
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _=False, k=key: self.notes_group.emit(k))
            self.group_group.addButton(b)
            self.group_buttons[key] = b
            gs.addWidget(b)
        gl.addWidget(self.group_strip)
        self.group_box.hide()
        hl.addWidget(self.title)
        hl.addSpacing(8)
        hl.addWidget(self.mode_strip)
        hl.addSpacing(8)
        hl.addWidget(self.group_box)
        hl.addWidget(self.saved)
        hl.addStretch()
        hl.addWidget(self.format_bar)
        hl.addWidget(self.table_button)
        hl.addWidget(self.outline_button)
        hl.addWidget(self.jump_button)
        hl.addWidget(self.menu_button)
        # In a narrow pane the format bar has a line of its own, so the page can be as narrow as the pane (release 5.58).
        self.head_row, self.bar_row, self.head_margin = hl, None, margin
        self._mode_at = hl.indexOf(self.mode_strip)
        self._head_level = 0  # the Notes heading's lines: 0 one row, 1 the bar under it, 2 a line each (_fit_head)
        self.notes.viewport().installEventFilter(self)
        self.notes.on_page_key = self.page_key
        self.notes.cursorPositionChanged.connect(self.follow_caret)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)  # its left margin is _place_rows' (release 5.186)
        rl.setSpacing(6)
        self.outline = self.OUTLINE(self.notes)
        self.outline.picked.connect(self._outline_picked)
        self.outline_slot = OutlineSlot(self.outline, self._outline_offset, self._outline_view_height)
        self.outline_slot.hide()
        rl.addWidget(self.outline_slot)
        rl.addWidget(self.notes, 1)
        rl.addStretch(0)
        # The text stops at NOTES_LINE characters (R11), however wide the frame: the eye loses a longer line on the way back.
        margin_px = 2 * round(self.notes.document().documentMargin())
        self.notes.setMaximumWidth(round(QFontMetrics(self.notes.font()).averageCharWidth() * NOTES_LINE) + margin_px + 4)
        # Each layer of the frame holds at least what's in it, so the notes, as tall as their text, are never cut short.
        rl.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.summary = ChecklistSummary(self.notes)
        box = QWidget(objectName="summaryBox")
        bl = QHBoxLayout(box)
        bl.setContentsMargins(margin, 6, 0, 8)  # on the page's edge, with no frame round it (release 5.186)
        bl.addWidget(self.summary, 1)
        # The Checklist summary only when the page has a checklist line (R8): Ctrl+1 or the Checklist button makes the first.
        self.summary_box = box
        box.hide()
        self.summary.changed.connect(lambda n: box.setVisible(n > 0 and not self.all_mode))
        # The format bar only while the caret is in the notes (R8, decision P6), kept a moment for a click on one of its menus.
        self._bar_timer = QTimer(self)
        self._bar_timer.setSingleShot(True)
        self._bar_timer.setInterval(BAR_LINGER_MS)
        self._bar_timer.timeout.connect(self._bar_check)
        # Hidden, the bar and the table button keep their room (release 5.186, decision 860), so showing them while the notes
        # have the keyboard moves no word; whether the bar has a line of its own depends on the pane's width alone.
        for w in (self.format_bar, self.table_button):
            sp = w.sizePolicy()
            sp.setRetainSizeWhenHidden(w is self.table_button or self.fixed_bar)  # the format bar's only when it's shown (5.282)
            w.setSizePolicy(sp)
            # A click on the bar keeps the caret in the notes (release 5.186): a button that takes no focus hands the click's
            # focus up to the first ancestor that takes it, which was the pane, so the bar and the table button take it for
            # the notes.
            w.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            w.setFocusProxy(self.notes)
            w.hide()
        selection_bar.follow(self, self.set_fixed_bar)
        # The notes' container (decision 130's frame until release 5.186, the redesign's decision 860): no edge now, the notes
        # the page's body; its name and its "typing" property stay, and where you type shows by the caret and the format bar.
        self.card = QFrame(objectName="notesCard")
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        for w in (box, row):
            cl.addWidget(w)
        # All notes in the frame, in the notes' place (release 5.140, decisions 602 to 605): read only, with an outline of
        # its days and the pages in it, which narrow it to one.
        self.all_view.document().setDefaultStyleSheet(css)
        self.all_view.document().setDocumentMargin(4)  # its words on the page's edge, as the notes' (release 5.186)
        self.all_view.edit_there.connect(lambda task, capture: self.all_notes_link.emit(f"notesgo:{task}:{capture}"))
        self.all_outline = NotesOutline()
        self.all_outline.picked.connect(self._all_picked)
        self.all_outline.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)  # a topic's Rename topic… (release 5.260)
        self.all_outline.customContextMenuRequested.connect(self._all_menu)
        self.all_slot = OutlineSlot(self.all_outline, self._outline_offset_all, self._outline_view_height)
        self.all_slot.hide()
        self._all_targets: list[tuple[str, str]] = []
        self.all_row = QWidget(objectName="allNotesRow")
        al = QHBoxLayout(self.all_row)
        al.setContentsMargins(0, 0, 0, 0)  # its left margin is _place_rows' (release 5.186)
        al.setSpacing(6)
        al.addWidget(self.all_slot)
        al.addWidget(self.all_view, 1)
        al.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.all_row.hide()
        cl.addWidget(self.all_row)
        self.notes_row = row
        self.card.setMaximumWidth(NOTES_MAX)
        head.setMaximumWidth(NOTES_MAX)
        self.notes.focus_changed.connect(self._card_focus)
        # The notes start at the pane's edge (release 5.186): their gutter for fold arrows and marks hangs in the page's margin,
        # so their words start where the title's do; the heading, with the one hairline on the page over it, on the edge.
        self.wrap = QWidget(objectName="notesWrap")
        wl = QVBoxLayout(self.wrap)
        wl.setContentsMargins(0, 14, margin, 16)
        wl.setSpacing(0)
        wl.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        wl.addWidget(head)
        wl.addWidget(self.card, 1)
        self.notes_head = head
        lay.addWidget(self.facts)
        lay.addWidget(self.wrap)
        lay.addWidget(self.history)
        lay.addStretch(1)
        self.setWidget(inner)
        # The sticky title line (release 5.86, R9): the task's title once the header has scrolled off, with Jump to and
        # Latest, which goes to the page's end. Small, opaque and unanimated (NN/g's rule), over the page, not in it.
        self.sticky = QWidget(self, objectName="stickyTitle")
        self.sticky.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sl = QHBoxLayout(self.sticky)
        sl.setContentsMargins(margin, 3, 8, 3)
        sl.setSpacing(4)
        # Since release 5.260 (decision 1097) the title, then the day and the topic in the body's weight; zoomed, links back.
        self.sticky_name = QLabel(objectName="stickyName")
        self.sticky_name.setFont(tokens.ui_font(tokens.BODY))
        self.sticky_name.setTextFormat(Qt.TextFormat.RichText)
        self.sticky_name.linkActivated.connect(self._sticky_link)
        self.sticky_hint = QLabel(topic_zoom.HINT, objectName="stickyHint")
        self.sticky_hint.setFont(tokens.ui_font(tokens.CAPTION))
        self.sticky_hint.setToolTip("Back out of the topic you're zoomed into, to the same place")
        self.sticky_hint.hide()
        self.sticky_jump = QToolButton(objectName="stickyButton")
        self.sticky_jump.setText("Jump to")
        self.sticky_jump.setToolTip("Jump to a heading or a day on the page (Ctrl+G)")
        self.sticky_jump.clicked.connect(lambda: self.show_jump_menu(self.sticky_jump.mapToGlobal(self.sticky_jump.rect().bottomLeft())))
        self.sticky_latest = QToolButton(objectName="stickyButton")
        self.sticky_latest.setText("Latest")
        self.sticky_latest.setToolTip("The end of the notes, where the newest are")
        self.sticky_latest.clicked.connect(self.latest)
        for w in (self.sticky_jump, self.sticky_latest):
            w.setAutoRaise(True)
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            w.setCursor(Qt.CursorShape.PointingHandCursor)
        sl.addWidget(self.sticky_name, 1)
        sl.addWidget(self.sticky_hint)
        sl.addWidget(self.sticky_jump)
        sl.addWidget(self.sticky_latest)
        self.sticky.hide()
        self._title = ""
        self.sticky_words = ""  # what it says, as words: what the tests read
        # Where you are (release 5.260): the sticky line's words follow the caret and the scroll, a moment after.
        self._where_timer = QTimer(self, singleShot=True, interval=0, timeout=self._sticky_words)
        self.notes.cursorPositionChanged.connect(self._where_timer.start)
        self.notes.page_set.connect(self._where_timer.start)
        self.notes.folds_changed.connect(self._where_timer.start)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._where_timer.start())
        # A zoom (decision 1098): the place kept as it changes, and the way back on the sticky line.
        self._zoom_place: tuple | None = None
        self._zoom_inward = False
        self.notes.zooming.connect(self._zooming)
        self.notes.zoom_changed.connect(self._zoomed)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._sticky_check())
        self.verticalScrollBar().valueChanged.connect(lambda _: self._outline_follow_scroll())
        self.notes.cursorPositionChanged.connect(self._outline_follow_caret)
        self.outline.rebuilt.connect(self._fit_outline)
        self.notes.page_set.connect(self._outline_release)
        # The landmarks follow the page: the notes' layout, their folds, and the page's height as groups open and close.
        self._landmark_timer = QTimer(self, singleShot=True, interval=0, timeout=self._relandmark)
        self.notes.document().documentLayout().documentSizeChanged.connect(lambda _: self._landmark_timer.start())
        self.notes.folds_changed.connect(self._landmark_timer.start)
        inner.installEventFilter(self)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._fit_head()
        self._fit_outline()
        self._place_sticky()
        self._landmark_timer.start()
        now = layout_of(self.page_width())
        if self._layout not in (-1, now):
            self._layout = now
            self.layout_changed.emit()
        self._layout = now

    # ---- ways down a long page (release 5.86, R9) ----
    def set_title(self, title: str) -> None:
        self._title = " ".join(title.split())
        self._place_sticky()

    def _place_sticky(self) -> None:
        vp = self.viewport().geometry()
        self.sticky.setGeometry(vp.x(), vp.y(), vp.width(), self.sticky.sizeHint().height())
        self._sticky_words()
        self.sticky.raise_()

    def _sticky_check(self) -> None:
        """The sticky line shows once the facts have scrolled off the top, and goes as they come back; while a topic is
        zoomed into, it shows wherever the page is (release 5.260, decision 1098), in a work window too. Nothing once the
        pane is gone or going: its scroll bar moves as its page is destroyed, and a check deferred before then may run after."""
        if not isValid(self) or not isValid(self.facts):
            return
        on = self.notes.zoom.depth > 0 or (not self.facts.isHidden() and self.verticalScrollBar().value() > self.facts.geometry().bottom())
        if on != self.sticky.isVisible():
            self.sticky.setVisible(on)
        self.outline_slot.place()

    # ---- where you are, and the way back (release 5.260, decisions 1097 and 1098) ----
    def _sticky_block(self):
        """The line the sticky line names the topic of: the caret's while the notes have it and it's in view, else the line
        at the view's top, under the sticky line; None above the notes, or while they aren't the page shown."""
        if self.all_mode or self.tasks_mode:
            return None
        notes = self.notes
        covered = self.sticky.sizeHint().height()
        if notes.hasFocus():
            r = notes.cursorRect()
            y = notes.viewport().mapTo(self.viewport(), r.center()).y()
            if covered <= y <= self.viewport().height():
                return notes.textCursor().block()
        top = notes.viewport().mapFrom(self.viewport(), QPoint(0, covered + 4)).y()
        if top < 0:
            return None
        return notes.cursorForPosition(QPoint(LEFT + 4, min(top, notes.viewport().height() - 1))).block()

    def _sticky_words(self) -> None:
        """The sticky line's words: the title, the day and the topic where you are (1097); zoomed, the way back (1098)."""
        zoom = self.notes.zoom
        zoomed = zoom.depth > 0 and not (self.all_mode or self.tasks_mode)
        room = self.viewport().width() - self.sticky.layout().contentsMargins().left() - 8 - 16
        room -= (self.sticky_hint.sizeHint().width() if zoomed
                 else self.sticky_jump.sizeHint().width() + self.sticky_latest.sizeHint().width())
        fm = QFontMetrics(self.sticky_name.font())
        if zoomed:
            day, path = self.notes.where(zoom.heading())
            steps = zoom.path()
        else:
            block = self._sticky_block()
            day, path = self.notes.where(block) if block is not None else (None, [])
            steps = []
        words = nesting.trail(self._title, path, day, date.today())
        self.sticky_words = ("‹ " if zoomed else "") + words
        # The title is cut first, so the topic, the part that changes, stays whole while it can.
        rest = fm.horizontalAdvance(words) - fm.horizontalAdvance(self._title)
        title = fm.elidedText(self._title, Qt.TextElideMode.ElideRight, max(40, room - rest - (fm.horizontalAdvance("‹ ") if zoomed else 0)))
        grey = tokens.colour("text2")
        head = (f'<a href="zoom:out" style="text-decoration: none">‹ {esc(title)}</a>' if zoomed
                else f'<span style="font-weight: 600">{esc(title)}</span>')
        if day is not None:
            head += f'<span style="color: {grey}">{esc(nesting.DAY_SEPARATOR + nesting.short_day(day, date.today()))}</span>'
        parts, k = [], 0
        for i, topic in enumerate(path):
            if zoomed and i == len(path) - 1:
                parts.append(f'<span style="font-weight: 600">{esc(topic)}</span>')
            elif zoomed and k < len(steps) - 1 and topic == steps[k]:
                parts.append(f'<a href="zoom:{k}" style="text-decoration: none">{esc(topic)}</a>')
                k += 1
            else:
                parts.append(f'<span style="color: {grey if zoomed else tokens.colour("text")}">{esc(topic)}</span>')
        sep = f'<span style="color: {grey}">{esc(nesting.SEPARATOR)}</span>'
        self.sticky_name.setText(sep.join([head, *parts]))
        self.sticky_name.setToolTip(plain_tip(self.sticky_words))
        self.sticky_hint.setVisible(zoomed)
        for w in (self.sticky_jump, self.sticky_latest):
            w.setVisible(not zoomed)

    def _sticky_link(self, href: str) -> None:
        """A link on the zoomed sticky line: the title all the way out, a topic zoomed into on the way back to it."""
        zoom = self.notes.zoom
        if href == "zoom:out":
            zoom.zoom_out(None)
        elif href.startswith("zoom:") and href[5:].isdigit():
            zoom.zoom_out(max(1, zoom.depth - (int(href[5:]) + 1)))
        self.notes.setFocus()

    def _zooming(self, inward: bool) -> None:
        """A zoom about to change: the line to keep in its place on the screen, the caret's while it's in view, else the
        one at the view's top."""
        self._zoom_room()
        block = self._sticky_block() or self.notes.textCursor().block()
        top = self.notes.cursorRect(QTextCursor(block)).top()
        self._zoom_place = (QTextCursor(block), self.notes.viewport().mapTo(self.viewport(), QPoint(0, top)).y())
        self._zoom_inward = inward

    def _zoomed(self) -> None:
        """A zoom changed: in, its heading at the view's top, under the sticky line; out, the line kept in its place on the
        screen, so you come back out where you were."""
        self._zoom_room()
        self.notes._fit()
        self._sticky_check()
        self._sticky_words()
        self._landmark_timer.start()
        place, self._zoom_place = self._zoom_place, None
        if place is None:  # a zoom whose heading went: nothing to keep
            return
        if self._zoom_inward and self.notes.zoom.depth:
            self._block_to_top(self.notes.zoom.heading())
            QTimer.singleShot(0, lambda: self.notes.zoom.depth and self._block_to_top(self.notes.zoom.heading()))
        else:
            self._keep_place(place)
            QTimer.singleShot(0, lambda: self._keep_place(place))

    def _zoom_room(self) -> None:
        """While zoomed, the notes are at least a screen tall under the sticky line, so the topic's heading can go to the
        top however short its section, the facts scrolled off."""
        self.notes.zoom_room = max(0, self.viewport().height() - self.sticky.sizeHint().height())

    def _keep_place(self, place) -> None:
        cursor, y = place
        block = cursor.block()
        if not block.isValid():
            return
        while block.isValid() and not block.isVisible():
            block = block.previous()
        if not block.isValid():
            return
        top = self.notes.cursorRect(QTextCursor(block)).top()
        now = self.notes.viewport().mapTo(self.viewport(), QPoint(0, top)).y()
        bar = self.verticalScrollBar()
        bar.setValue(max(bar.minimum(), min(bar.maximum(), bar.value() + now - y)))

    def show_jump_menu(self, at: QPoint | None = None) -> None:
        """Jump to: the page's headings and day dividers in the page's order, with the owner's headings indented by level
        under their day, Top of the page first and Latest last. From the Notes header's button, the sticky line or Ctrl+G."""
        menu = QMenu(self)
        if not self.facts.isHidden():
            menu.addAction("Top of the page", lambda: self.verticalScrollBar().setValue(0))
        outline = self.notes.outline(drawn=True)  # a project's drawn Meetings heading too (release 5.266)
        if outline:
            menu.addSeparator()
        for b, level, day in outline:
            text = " ".join(b.text().split()) or "(an empty heading)"
            if page_extras.is_drawn(b):
                text += page_extras.SEP + "drawn"
            a = menu.addAction("\u2003" * (level - 1) + text)
            a.setFont(tokens.ui_font(tokens.BODY, semibold=not day))
            a.triggered.connect(lambda _=False, b=b: self.jump_to(b))
        menu.addSeparator()
        menu.addAction("Latest", self.latest)
        self._jump_menu = menu  # the tests read it
        menu.popup(at if at is not None else self.jump_button.mapToGlobal(self.jump_button.rect().bottomLeft()))

    def _jump_key(self) -> None:
        if self.notes.hasFocus():
            self.show_jump_menu(self.notes.viewport().mapToGlobal(self.notes.cursorRect().bottomLeft()))
        else:
            self.show_jump_menu()

    def jump_to(self, block) -> None:
        """A heading from Jump to: unfolded, with the caret at its end, and scrolled to the top of the pane. A project's
        drawn Meetings heading (release 5.266) is scrolled to, the caret left where it is."""
        if page_extras.is_drawn(block):
            self.notes.extras.go_to()
            self._drawn_to_top()
            QTimer.singleShot(0, self._drawn_to_top)
            return
        self.notes.go_to_block(block)
        self._block_to_top(block)
        QTimer.singleShot(0, lambda: self._block_to_top(block))  # again once the page has laid out what unfolded

    def _drawn_to_top(self) -> None:
        y = self.notes.viewport().mapTo(self.widget(), QPoint(0, self.notes.extras.top())).y()
        self.verticalScrollBar().setValue(max(0, y - self.sticky.sizeHint().height() - 8))

    def _block_to_top(self, block) -> None:
        if not block.isValid():
            return
        top = self.notes.cursorRect(QTextCursor(block)).top()
        y = self.notes.viewport().mapTo(self.widget(), QPoint(0, top)).y()
        self.verticalScrollBar().setValue(max(0, y - self.sticky.sizeHint().height() - 8))

    def latest(self) -> None:
        """Latest: the caret at the end of the notes, in view."""
        self.notes.go_to_end()
        self.scroll_to_caret()
        QTimer.singleShot(0, self.scroll_to_caret)

    def _relandmark(self) -> None:
        inner = self.widget()
        if self.all_mode or self.tasks_mode:  # the landmarks are the page's headings, which All notes and Tasks don't show
            self.verticalScrollBar().set_marks([], inner.height())
            return
        base = self.notes.viewport().mapTo(inner, QPoint(0, 0)).y()
        marks = [(base + top, level, day, text) for top, level, day, text in self.notes.landmarks()]
        self.verticalScrollBar().set_marks(marks, inner.height())

    def views(self) -> list[FitPageView]:
        """Every HTML part of the page but the status block's, whose links come through its one signal (release 5.229)."""
        return [self.top, self.bottom, *self.header.views(), self.history.summary, self.all_view]

    def wire_links(self, on_link: Callable[[QUrl], None], link_menu: Callable[[str, QPoint], bool] | None = None,
                   drag_out: Callable[[str], QMimeData | None] | None = None) -> None:
        """The page's links to the window it's in: every HTML part's click, and the status block's ``link`` (release 5.229,
        decision 1014), to ``on_link``; a link's right-click (``link_menu``) and its drag out (``drag_out``) on every part,
        the status block's too."""
        for view in self.views():
            view.anchorClicked.connect(on_link)
        self.header.card.link.connect(lambda href: on_link(QUrl(href)))
        for view in (*self.views(), *self.header.card.views()):
            view.link_menu = link_menu
            view.drag_out = drag_out

    # ---- All notes (release 5.140, the notes consolidation plan's decisions 602 to 605) ----
    def _mode_clicked(self, key: str) -> None:
        """A choice on the switch: Tasks is kept for the task (release 5.246) and This page or All notes takes it off, before
        the window answers ``notes_mode`` as it always has."""
        self.keep_tasks(key == "tasks")
        self._switching = True
        try:
            self.notes_mode.emit(key)
        finally:
            self._switching = False

    def set_mode_switch(self, shown: bool, mode: str, group: str = topics.DEFAULT_GROUP) -> None:
        """The Notes heading's switch, shown when there's more than the page to read, on ``mode``; and while All notes is
        on, its Group strip on ``group`` (release 5.157). Since release 5.246 Tasks is on it too once wired, while the page
        has a tile, so it shows for that alone; All notes only when there's more to read. A task opened on This page whose
        kept choice is Tasks opens on Tasks."""
        more = self._more if self._switching else shown  # a click says shown; whether there's more is what the window last said
        self._more = more
        tiles = self.tasks_view is not None and self.has_tiles()
        if mode == "page" and tiles and not self._switching and self.tasks_kept():
            mode = "tasks"
        if mode == "tasks" and not tiles:
            mode = "page"
        strip = more or tiles
        self.mode_strip.setVisible(strip)
        self.mode_buttons["all"].setVisible(more or self.tasks_view is None)
        self.mode_buttons["tasks"].setVisible(tiles)
        on = mode if mode in ("all", "tasks") and strip else "page"
        self.mode_buttons[on].setChecked(True)
        self.group_box.setVisible(shown and mode == "all")
        self.group_buttons[group if group in self.group_buttons else topics.DEFAULT_GROUP].setChecked(True)
        if self.tasks_view is not None:
            self.show_tasks(on == "tasks")
        self._fit_head()

    def set_tasks_view(self, view: QWidget) -> None:
        """Tasks' list (release 5.246), in the notes' frame in their place while it's on."""
        self.tasks_view = view
        view.hide()
        self.tasks_row = QWidget(objectName="pageTasksRow")
        tl = QHBoxLayout(self.tasks_row)
        tl.setContentsMargins(self._margin, 0, 0, 0)  # on the page's edge, as the notes' words
        tl.addWidget(view, 1)
        self.tasks_row.hide()
        self.card.layout().addWidget(self.tasks_row)
        # Typed on This page, a tile offers Tasks; a page put in again (a capture added to it) draws the rows again.
        self._tiles_timer = QTimer(self, singleShot=True, interval=0, timeout=self._tiles_again)
        self._tiles_rows = False
        self.notes.changed.connect(lambda _body: self._tiles_soon(False))
        self.notes.page_set.connect(lambda: self._tiles_soon(True))

    def _tiles_soon(self, rows: bool) -> None:
        self._tiles_rows = self._tiles_rows or rows
        self._tiles_timer.start()

    def _tiles_again(self) -> None:
        """The page changed: Tasks is offered while it has a tile, and its rows say what the page says now."""
        rows, self._tiles_rows = self._tiles_rows, False
        if self.tasks_view is None or self.all_mode or not self.task_id:
            return
        tiles = self.has_tiles()
        if tiles == self.mode_buttons["tasks"].isHidden() or (tiles and self.mode_strip.isHidden()):
            self.set_mode_switch(self._more, "tasks" if self.tasks_mode else "page")
        elif rows and self.tasks_mode:
            self.refresh_tasks()

    def show_tasks(self, on: bool) -> None:
        """Tasks in the notes' place, its rows drawn from the page in the editor; or the page again."""
        if self.tasks_view is None:
            return
        was, self.tasks_mode = self.tasks_mode, on
        if on:
            self.refresh_tasks()
        self.tasks_row.setVisible(on)
        self.tasks_view.setVisible(on)
        self.notes_row.setVisible(not on and not self.all_mode)
        if on:
            self.summary_box.hide()
        elif was and not self.all_mode:
            self.summary_box.setVisible(getattr(self.summary, "total", 0) > 0)
        if on != was:
            self._fit_outline()
            self._landmark_timer.start()

    def show_all_notes(self, html: str | None, entries=(), targets=(), current: int = -1, counts: dict[int, int] | None = None) -> None:
        """All notes in the frame with its outline's ``entries`` (with a ``targets`` entry each: ("day", "2026-11-03"),
        ("page", "T000022"), ("anchor", "topic:T000022:0"), ("band", "T000022"), or ("", "") for a heading), ``current``
        marked, and ``counts`` (a topic's runs, by its entry's number) at their right; or, with ``html`` None, the page."""
        self.all_mode = html is not None
        if self.all_mode and self.tasks_mode:
            self.show_tasks(False)
        self.notes_row.setVisible(not self.all_mode and not self.tasks_mode)
        self.all_row.setVisible(self.all_mode)
        if self.all_mode:
            self.summary_box.hide()
            self.all_view.setHtml(html)
            self._all_targets = list(targets)
            self.all_outline.set_entries(list(entries), counts)
            self.all_outline.current = -1
            self.all_outline.set_current(current)
        else:
            self.summary_box.setVisible(getattr(self.summary, "total", 0) > 0 and not self.tasks_mode)
        self._fit_outline()
        self._landmark_timer.start()

    def _all_picked(self, number: int) -> None:
        """A day, an occasion or a topic picked in All notes' outline goes there; a page narrows All notes to it, and a band
        (release 5.157, decision 713) folds or unfolds, then goes there (the window draws it again)."""
        if not 0 <= number < len(self._all_targets):
            return
        kind, key = self._all_targets[number]
        if kind in ("day", "anchor"):
            self.all_outline.set_current(number)
            self.scroll_to_all(f"day:{key}" if kind == "day" else key)
        elif kind == "page":
            self.all_notes_link.emit(f"allnotes:only:{key}")
        elif kind == "band":
            self.all_notes_link.emit(f"allnotes:fold:{key}")
            QTimer.singleShot(0, lambda: self.scroll_to_all(topics.band_anchor(key)))

    def topic_menu(self, number: int) -> QMenu | None:
        """A row of All notes' outline's menu: Rename topic… on a topic's (release 5.260, decision 718), where the window
        can rename; None for any other row."""
        target = self._all_targets[number] if 0 <= number < len(self._all_targets) else ()
        if self.rename_topic is None or len(target) < 2 or target[0] != "anchor" or not str(target[1]).startswith("topic:"):
            return None
        menu, anchor, rename = QMenu(self), str(target[1]), self.rename_topic
        menu.addAction("Rename topic…", lambda: rename(anchor))
        return menu

    def _all_menu(self, at: QPoint) -> None:
        item = self.all_outline.itemAt(at)
        menu = self.topic_menu(int(item.data(NUMBER))) if item is not None else None
        if menu is not None:
            self.run_outline_menu(menu, self.all_outline.viewport().mapToGlobal(at))

    def scroll_to_all(self, name: str) -> None:
        """Scroll All notes so an anchor's line is at the top of the view, under the sticky title line."""
        top = self.all_view.anchor_top(name)
        if top is not None:
            y = self.all_view.viewport().mapTo(self.widget(), QPoint(0, top)).y()
            self.verticalScrollBar().setValue(max(0, y - self.sticky.sizeHint().height() - 8))

    def _outline_offset_all(self) -> int:
        covered = self.sticky.height() if self.sticky.isVisible() else 0
        return covered - self.all_slot.mapTo(self.viewport(), QPoint(0, 0)).y()

    def show_parts(self, parts: dict[str, str], folds: dict[str, bool], wide: bool) -> None:
        """Draw a task's page from its parts (``Pages.task_parts``): the header, the rail when the pane is wide, and the
        history, open or closed as the owner left it on this task."""
        self.header.show_parts(parts, folds)
        rail = wide and bool(parts.get("rail"))  # no rail since release 5.113: the facts grid holds what it held
        self.top.setVisible(rail)
        if rail:
            self.top.setHtml(parts["rail"])
        self.history.set_content(parts["history_summary"], parts["history"], parts.get("history_short"))
        self.history.set_open(folds.get("history", False))
        self.set_title(parts.get("title", ""))
        QTimer.singleShot(0, self, self._sticky_check)  # dropped if the pane is gone by then

    def _fit_head(self) -> None:
        """The Notes heading's lines, by the pane's width alone (release 5.186, the redesign's decision 860): all in one row
        while it fits, the format bar (and the table button's room) counted whether shown or not; else the bar on a line
        of its own under the heading, there at rest and empty, so the notes don't move when it shows; and in the narrowest
        pane the This page or All notes switch and All notes' Group strip a line each too (from release 5.157 to 5.185 the
        Group strip, the switch and the bar shared one line, made only while they didn't fit)."""
        spare = self.viewport().width() - 2 * self.head_margin - 22 - GROUND_PAD  # the ground's room at its right end (5.225)

        def need(widgets) -> int:
            kept = (self.format_bar, self.table_button) if self.fixed_bar else (self.table_button,)
            return sum(w.sizeHint().width() + 8 for w in widgets if (not w.isHidden() or w in kept)
                       and (w is not self.format_bar or self.fixed_bar))

        row = (self.title, self.mode_strip, self.group_box, self.saved, self.table_button, self.outline_button, self.jump_button,
               self.menu_button)
        level = 0 if need((*row, self.format_bar)) <= spare else 1 if need(row) <= spare else 2
        if level == self._head_level:
            return
        self._unstack_head()
        self._head_level = level
        if level == 0:
            return
        moved = (self.format_bar,) if level == 1 else self.bar_widgets()
        shown = self._shown(moved)
        if self.mode_strip in moved:
            self._mode_at = self.head_row.indexOf(self.mode_strip)  # where it goes back, after the title (and the workspace's words)
        for w in moved:
            self.head_row.removeWidget(w)
        self.bar_row = QVBoxLayout()
        self.bar_row.setContentsMargins(self.head_margin - GROUND_IN, 0, 0, 0)  # on the page's edge, under the ground (5.225)
        self.bar_row.setSpacing(4)
        for w in moved:
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(w)
            line.addStretch()
            self.bar_row.addLayout(line)
        self.head_lines.addLayout(self.bar_row)
        self._show_again(shown)

    @staticmethod
    def _shown(widgets) -> dict[QWidget, bool]:
        """Whether each of ``widgets`` is shown, before a move between the heading's row and the lines under it. Since release
        5.225 the row is on its ground's widget and the lines aren't, so a move gives each a new parent, which hides it."""
        return {w: not w.isHidden() for w in widgets}

    @staticmethod
    def _show_again(shown: dict[QWidget, bool]) -> None:
        """Each moved widget shown or hidden again as it was before the move (``_shown``)."""
        for w, on in shown.items():
            w.setVisible(on)

    def _unstack_head(self) -> None:
        """Everything back in the heading's row, where it was."""
        if self.bar_row is None:
            return
        moved = self.bar_lines()
        shown = self._shown(moved)
        for i, w in enumerate(moved):
            self.bar_row.itemAt(i).layout().removeWidget(w)
        self.head_lines.removeItem(self.bar_row)
        self.bar_row = None
        if self.format_bar in moved:  # back before the table button, where it was built
            self.head_row.insertWidget(self.head_row.indexOf(self.table_button), self.format_bar)
        if self.group_box in moved:
            self.head_row.insertWidget(self.head_row.indexOf(self.saved), self.group_box)
        if self.mode_strip in moved:
            self.head_row.insertWidget(self._mode_at, self.mode_strip)
        self._show_again(shown)

    def bar_widgets(self) -> tuple[QWidget, ...]:
        """What goes under the Notes heading in the narrowest pane, a line each, in this order (the bar alone in a narrow one);
        the format bar only with Show the format bar on (release 5.282)."""
        return (self.mode_strip, self.group_box, self.format_bar) if self.fixed_bar else (self.mode_strip, self.group_box)

    def set_fixed_bar(self, on: bool) -> None:
        """Show the format bar on or off (release 5.282, decision 1314): on, it's in the heading's row as before release
        5.282, shown while the notes have the caret, its room kept; off, it's out of the row and keeps no room."""
        if on == self.fixed_bar:
            self.format_bar_action.setChecked(on)
            return
        self._unstack_head()
        self._head_level = 0
        self.fixed_bar = on
        self.format_bar_action.setChecked(on)
        sp = self.format_bar.sizePolicy()
        sp.setRetainSizeWhenHidden(on)
        self.format_bar.setSizePolicy(sp)
        self.format_bar.setVisible(on and not self.table_button.isHidden())
        self._fit_head()

    def bar_lines(self) -> list[QWidget]:
        """The widget on each of those lines, for the tests; none while they sit in the heading's row."""
        if self.bar_row is None:
            return []
        return [self.bar_row.itemAt(i).layout().itemAt(0).widget() for i in range(self.bar_row.count())]

    # ---- the outline (release 5.113) ----
    def set_outline_on(self, on: bool) -> None:
        """Show the outline beside the notes (where it fits), or hide it: the owner's choice, kept for every task."""
        self.outline_on = on
        self._fit_outline()

    def outline_fits(self) -> bool:
        """Whether the notes keep OUTLINE_MIN_TEXT of text beside the outline in this pane."""
        text = self.viewport().width() - 2 * self._margin - OUTLINE_WIDTH - 2 * round(self.notes.document().documentMargin()) - 40
        return text >= OUTLINE_MIN_TEXT

    def outline_shown(self) -> bool:
        return not self.outline_slot.isHidden()

    def gutter(self, view) -> int:
        """How far a view's words start in from its left: the notes' gutter for fold arrows and marks (``LEFT``) with their
        document's margin; All notes' document margin alone."""
        return (LEFT if view is self.notes else 0) + round(view.document().documentMargin())

    def _place_rows(self) -> None:
        """Where the notes and All notes start (release 5.186, decision 860): with the outline beside them, the outline's rows
        on the page's edge and the notes after it; without, the notes' gutter hung in the page's margin, so their words
        start on the edge, under the title's."""
        for row, view, slot in ((self.notes_row, self.notes, self.outline_slot), (self.all_row, self.all_view, self.all_slot)):
            left = self._margin if not slot.isHidden() else max(0, self._margin - self.gutter(view))
            m = row.layout().contentsMargins()
            if m.left() != left:
                row.layout().setContentsMargins(left, 0, 0, 0)

    def _fit_outline(self) -> None:
        """The outline shows when it's on, fits and the page has a heading; Jump to's button shows whenever it doesn't.
        In All notes (release 5.140) its own outline of days and pages shows instead, and Jump to isn't there."""
        try:
            self._fit_outline_now()
        finally:
            self._place_rows()

    def _fit_outline_now(self) -> None:
        fits = self.outline_fits()
        if self.all_mode:
            if self.outline_shown():
                self.outline_slot.hide()
            show_all = self.outline_on and fits and self.all_outline.count() > 0
            self.all_slot.setVisible(show_all)
            self.outline_button.setVisible(fits)
            self.outline_button.setChecked(self.outline_on and fits)
            self.jump_button.setVisible(False)
            if show_all:
                self.all_slot.place()
            return
        self.all_slot.hide()
        if self.tasks_mode:  # Tasks (release 5.246): the page's headings aren't there, so no outline and no Jump to
            self.outline_button.setVisible(False)
            self.jump_button.setVisible(False)
            return
        if self.outline.count() == 0 and self.outline_on:
            self.outline.rebuild()
        show = self.outline_on and fits and self.outline.count() > 0
        if show != self.outline_shown():
            self.outline_slot.setVisible(show)
        self.outline_button.setVisible(fits)
        self.outline_button.setChecked(self.outline_on and fits)
        self.jump_button.setVisible(not show)
        if show:
            self.outline_slot.place()
            self._outline_follow_scroll()

    def _outline_clicked(self) -> None:
        self.outline_on = not self.outline_on
        self._fit_outline()
        self.notes_menu.emit("outline")

    def _outline_offset(self) -> int:
        """How far the outline's slot has scrolled above the view's top, less the sticky line over it."""
        covered = self.sticky.height() if self.sticky.isVisible() else 0
        return covered - self.outline_slot.mapTo(self.viewport(), QPoint(0, 0)).y()

    def _outline_view_height(self) -> int:
        return self.viewport().height() - (self.sticky.height() if self.sticky.isVisible() else 0)

    def _outline_picked(self, number: int) -> None:
        if number == page_extras.DRAWN:  # a project's drawn Meetings heading (release 5.266)
            self.jump_to(page_extras.Drawn(self.notes.extras))
            self.outline.set_current(number)
            return
        block = self.notes.document().findBlockByNumber(number)
        if block.isValid():
            self._outline_hold, self._hold_value = number, None
            self.jump_to(block)
            self.outline.set_current(number)
            QTimer.singleShot(0, self._outline_settled)  # after jump_to's own second scroll

    def _outline_settled(self) -> None:
        if self._outline_hold is not None:
            self._hold_value = self.verticalScrollBar().value()

    def _outline_release(self) -> None:
        self._outline_hold = self._hold_value = None

    def _outline_follow_scroll(self) -> None:
        """Mark the heading at the top of the view: the last one whose line has reached it (the first, before any has)."""
        if self.all_mode:
            self.all_slot.place()
            return
        if not self.outline_shown():
            return
        self.outline_slot.place()
        bar = self.verticalScrollBar()
        if self._outline_hold is not None:
            if self._hold_value is None or bar.value() == self._hold_value:
                self.outline.set_current(self._outline_hold)
                return
            self._outline_release()  # scrolled by hand since
        covered = self.sticky.height() if self.sticky.isVisible() else 0
        top = self.notes.viewport().mapFrom(self.viewport(), QPoint(0, covered)).y()
        # At the page's end the last headings can't reach the top: the last one in view is where you are.
        line = top + (self.viewport().height() - covered - 24 if bar.maximum() > 0 and bar.value() >= bar.maximum() else 24)
        layout = self.notes.document().documentLayout()
        current = -1
        for b, _level, _day in self.notes.outline():
            if not b.isVisible():
                continue
            if current != -1 and layout.blockBoundingRect(b).top() > line:
                break
            current = b.blockNumber()
        self.outline.set_current(current)

    def _outline_follow_caret(self) -> None:
        """While you type, the heading over the caret is the one marked."""
        if not self.outline_shown() or not self.notes.hasFocus():
            return
        h = self.notes.heading_of(self.notes.textCursor().block())
        self.outline.set_current(h.blockNumber() if h is not None else -1)

    def _card_focus(self, on: bool) -> None:
        self.card.setProperty("typing", on)  # not "focus": every widget has a read-only one
        self.card.style().unpolish(self.card)
        self.card.style().polish(self.card)
        if on:
            self._bar_timer.stop()
            self._show_bar(True)
        else:
            self._bar_timer.start()

    def _bar_check(self) -> None:
        """The caret left the notes a moment ago: the bar goes unless one of its menus is open, or the caret came back."""
        if QApplication.activePopupWidget() is not None:
            self._bar_timer.start()
            return
        if not self.notes.hasFocus():
            self._show_bar(False)

    def _show_bar(self, on: bool) -> None:
        if self.table_button.isHidden() != on:
            return
        self.table_button.setVisible(on)
        self.format_bar.setVisible(on and self.fixed_bar)  # the format bar only with Show the format bar (release 5.282)
        self._fit_head()

    # ---- the one scroll ----
    def wheel(self, event) -> None:
        bar = self.verticalScrollBar()
        if not event.pixelDelta().isNull():  # a touchpad scrolls by pixels already
            self._anim.stop()
            bar.setValue(bar.value() - event.pixelDelta().y())
            return
        step = event.angleDelta().y() / 120 * QApplication.wheelScrollLines() * bar.singleStep()
        start = self._anim.endValue() if self._anim.state() == QPropertyAnimation.State.Running else bar.value()
        target = max(bar.minimum(), min(bar.maximum(), int(start - step)))
        self._anim.stop()
        self._anim.setStartValue(bar.value())
        self._anim.setEndValue(target)
        self._anim.start()

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.wheel(event)
        event.accept()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.Wheel and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.wheel(event)
            return True
        if watched is self.widget() and event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._landmark_timer.start()  # the page's height changed: the landmarks move with it
            self._sticky_check()
        return False

    def follow_caret(self) -> None:
        """The notes have no scroll bar of their own, so the pane keeps the caret in view as you type."""
        if not self.notes.hasFocus():
            return
        r = self.notes.cursorRect()
        p = self.notes.viewport().mapTo(self.widget(), r.center())
        self.ensureVisible(p.x(), p.y(), 20, r.height() + 40)

    def page_key(self, step: int, keep: bool) -> None:
        """Page Up and Page Down in the notes: the scroll moves a screen, and the caret keeps its place on the screen."""
        from PySide6.QtGui import QTextCursor

        bar = self.verticalScrollBar()
        r = self.notes.cursorRect()
        screen_y = self.notes.viewport().mapTo(self.viewport(), r.center()).y()
        bar.setValue(int(bar.value() + step * self.viewport().height() * 0.9))
        y = self.notes.viewport().mapFrom(self.viewport(), QPoint(0, screen_y)).y()
        c = self.notes.cursorForPosition(QPoint(r.x(), max(0, min(y, self.notes.viewport().height() - 1))))
        cur = self.notes.textCursor()
        cur.setPosition(c.position(), QTextCursor.MoveMode.KeepAnchor if keep else QTextCursor.MoveMode.MoveAnchor)
        self.notes.setTextCursor(cur)

    def scroll_to_caret(self) -> None:
        r = self.notes.cursorRect()
        p = self.notes.viewport().mapTo(self.widget(), r.center())
        self.ensureVisible(p.x(), p.y(), 20, max(80, self.viewport().height() // 3))

    def page_width(self) -> int:
        """The width a page's HTML has in this pane: the viewport's, less the document margins."""
        return self.viewport().width() - 2 * self._margin

    def parts_width(self) -> int:
        """The width the page's parts are drawn for (``Pages.task_parts``): the page's; in the narrow form (release 5.230)
        never as wide as ``SIDE_BY_SIDE``, so the facts grid is one column whatever the panel's width."""
        width = self.page_width()
        return min(width, SIDE_BY_SIDE - 1) if self.narrow else width

    def text(self) -> str:
        """Everything the pane shows, as words: what the tests read. The history's words are included whether it's open or
        not, as they were when it was always shown."""
        rail = self.top.toPlainText() if not self.top.isHidden() else ""
        notes = (self.all_view.toPlainText() if self.all_mode else self.tasks_view.text() if self.tasks_mode and self.tasks_view is not None
                 else self.notes.toPlainText())
        return "\n".join((self.header.text(), rail, "Notes", notes, "Captures and summaries", self.bottom.toPlainText()))
