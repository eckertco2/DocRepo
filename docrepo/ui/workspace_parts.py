"""The workspace's parts (release 5.152; the design workspace's ``docs/mods/workspace-view-plan.md``): the widgets
``docrepo.ui.workspace`` lays out. What they show is ``docrepo.workspace``'s; they draw it and say what was clicked.

- ``ChainOutline``: the notes' outline with the chain's pages round the page being edited (decision 683).
- ``WorkPane``: the task page's ``TaskPane`` as the workspace's middle column: the status block, the notes and Dates in
  one scroll, without the facts and the history (664). The status block with its quick entry bar (678, 701 and 702) is
  ``docrepo.ui.status_block``'s since release 5.229 (decision 1014), the task page's too.
- ``DatesView``: Dates under the notes (681, 698 and 699).
- ``ChainColumn``: the chain's tiles and this task's subtasks (664, 684 and 686).
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from docrepo import task_tile, topics
from docrepo import workspace as ws
from docrepo.ui import tokens
from docrepo.ui.icons import icon
from docrepo.ui.notes_outline import NotesOutline
from docrepo.ui.page_extras import DRAWN
from docrepo.ui.task_pane import TaskPane
from docrepo.ui.task_tile import TileWidget

#: The chain's column's width, and the resources'.
CHAIN_WIDTH = 270
RESOURCES_WIDTH = 300
#: How much of a task's current status a chain's tile shows.
STATUS_CHARS = 130
#: The switch over the middle's words on hover (release 5.202, decision 900).
PROJECT_TIPS = {
    "project": "The project's notes: the project and every task and meeting in its work, as one page, read only, a project "
               "inside it as one folded entry. This task's own lines have a soft edge: double-click one to write there, Alt+Left back",
    "all": "This task's page and the pages of every task and meeting under it, as one page, read only",
    "page": "This task's notes page, where you read and write its notes",
}


def _caption(text: str) -> QLabel:
    """A column's or a group's small heading, in sentence case since release 5.185 (the redesign's decision 859): "Up the
    chain", "Subtasks", "and under"."""
    lb = QLabel(text, objectName="wsCaption")
    lb.setFont(tokens.ui_font(tokens.LABEL, semibold=True))
    return lb


def _clip(text: str, n: int) -> str:
    words = " ".join(text.split())
    return words if len(words) <= n else words[: n - 1].rstrip() + "…"


# ---- the outline (decision 683) ----
class ChainOutline(NotesOutline):
    """The notes' outline in the workspace: the chain's pages before the page being edited (``before``), that page's name
    (``title``), its own headings from the editor (their block numbers, a level under its name), then the pages after it
    and Dates (``after``). The entries not in the editor carry numbers below -1, which ``WorkPane`` turns into places."""

    def __init__(self, notes=None) -> None:
        super().__init__(notes)
        self.before: list[tuple[int, int, bool, str]] = []
        self.title: tuple[int, int, bool, str] | None = None
        self.after: list[tuple[int, int, bool, str]] = []

    def set_frame(self, before: list, title: tuple | None, after: list) -> None:
        if (before, title, after) == (self.before, self.title, self.after):
            return
        self.before, self.title, self.after = list(before), title, list(after)
        self._entries = None  # drawn again, with the same headings
        self.rebuild()

    def rebuild(self) -> None:
        if self.notes is None:
            return
        own = [(b.blockNumber(), level + 1, day, " ".join(b.text().split()) or "(an empty heading)")
               for b, level, day in self.notes.outline(drawn=True)]  # a project's drawn Meetings heading too (release 5.266)
        self.set_entries(self.before + ([self.title] if self.title else []) + own + self.after)


# ---- the middle column ----
class WorkPane(TaskPane):
    """The task page's pane laid out for the workspace (decision 664): the status card at its top (``card_slot``), the
    Notes heading saying whose they are (``of_label``), the line over notes read in place or a subtask edited
    (``banner``), the notes, and Dates (``dates_slot``), with Project · All notes · This page over the notes since release
    5.202 (``set_work_switch``). The facts and the history aren't shown. ``place_picked`` carries
    an outline entry that isn't a heading of the page being edited: ("page", task, heading), ("dates",) or ("top",)."""

    OUTLINE = ChainOutline
    place_picked = Signal(object)
    banner_link = Signal(str)
    #: Include inner projects ticked or not (release 5.222, the project plan's decision 986).
    inner_toggled = Signal(bool)

    def __init__(self, css: str, margin: int) -> None:
        super().__init__(css, margin)
        self.setObjectName("workPane")
        self.facts.hide()
        self.history.hide()
        #: The outline's places that aren't the editor's headings, by their numbers.
        self.places: dict[int, tuple] = {}
        inner = self.widget().layout()
        self.card_slot = QWidget(objectName="wsCardSlot")
        cl = QVBoxLayout(self.card_slot)
        cl.setContentsMargins(self._margin, 14, self._margin, 0)  # the page's edge, PAGE_EDGE at least (release 5.185)
        inner.insertWidget(0, self.card_slot)
        self.of_label = QLabel("", objectName="notesSaved")
        self.of_label.setFont(tokens.ui_font(tokens.CAPTION))
        self.head_row.insertWidget(1, self.of_label)
        self.banner = QLabel(objectName="wsBanner")
        self.banner.setWordWrap(True)
        self.banner.setTextFormat(Qt.TextFormat.RichText)
        self.banner.linkActivated.connect(self.banner_link)
        self.banner.hide()
        # On the page's edge (release 5.186): the notes' wrap starts at the pane's, for their gutter to hang in the margin.
        banner_box = QWidget(objectName="wsBannerBox")
        bb = QVBoxLayout(banner_box)
        bb.setContentsMargins(self._margin, 0, 0, 0)
        bb.addWidget(self.banner)
        self.wrap.layout().insertWidget(1, banner_box)
        self.dates_slot = QWidget(objectName="wsDatesSlot")
        dl = QVBoxLayout(self.dates_slot)
        dl.setContentsMargins(self._margin, 4, self._margin, 18)
        inner.insertWidget(inner.indexOf(self.wrap) + 1, self.dates_slot)
        # The chain's outline is often taller than a short page: the notes start at the frame's top, beside it.
        self.notes_row.layout().setAlignment(self.notes, Qt.AlignmentFlag.AlignTop)
        self._build_switch()

    def _build_switch(self) -> None:
        """The switch over the middle (release 5.202, the notes history plan's decision 900): Project · All notes · This
        page, the task page's two with Project before them and This page last."""
        ml = self.mode_strip.layout()
        project = QPushButton(ws.NOTES_MODES["project"], objectName="subtle")
        project.setCheckable(True)
        project.setAccessibleName(f"Notes: {ws.NOTES_MODES['project']}")
        project.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        project.clicked.connect(lambda _=False: self.notes_mode.emit("project"))
        self.mode_group.addButton(project)
        self.mode_buttons["project"] = project
        ml.insertWidget(0, project)
        page = self.mode_buttons["page"]
        ml.removeWidget(page)
        ml.addWidget(page)
        for key, tip in PROJECT_TIPS.items():
            self.mode_buttons[key].setToolTip(tip)
        # Include inner projects (release 5.222, decision 986): beside the switch, after the Group strip, shown when the
        # task in view (or, for the workspace's own task, its project) has a project below it, a parent picked in the chain
        # too, the switch hidden then; in the Group strip's box, so a narrow pane moves it with that.
        gl = self.group_box.layout()
        self.group_parts = [gl.itemAt(i).widget() for i in range(gl.count()) if gl.itemAt(i).widget() is not None]
        self.inner_box = QCheckBox("Include inner projects", objectName="wsInner")
        self.inner_box.setFont(tokens.ui_font(tokens.CAPTION))
        self.inner_box.setToolTip("Gather the projects inside this one here too: their notes, dates, links, files, emails, "
                                  "meetings and decisions. Off, each gathers its own, and its notes are one folded entry")
        self.inner_box.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.inner_box.clicked.connect(self.inner_toggled)
        self.inner_box.hide()
        gl.addSpacing(10)
        gl.addWidget(self.inner_box)

    def set_work_switch(self, shown: bool, mode: str, with_all: bool, group: str, inner: bool | None = None) -> None:
        """The switch over the middle (decision 900), shown while this task is picked, on ``mode``: All notes there only
        ``with_all`` (something under the task that its project doesn't already give); the Group strip, on ``group``,
        while a task's All notes shows, the project's or this task's; Include inner projects (release 5.222), ticked or
        not, beside them, for the task in view, a parent picked in the chain too, unless ``inner`` is None."""
        self.mode_strip.setVisible(shown)
        self.mode_buttons["all"].setVisible(with_all)
        self.mode_buttons[mode if shown and mode in self.mode_buttons else "page"].setChecked(True)
        grouped = shown and mode in ("project", "all")
        for w in self.group_parts:
            w.setVisible(grouped)
        self.inner_box.setVisible(inner is not None)
        self.inner_box.setChecked(bool(inner))
        self.group_box.setVisible(grouped or self.inner_box.isVisibleTo(self.group_box))
        self.group_buttons[group if group in self.group_buttons else topics.DEFAULT_GROUP].setChecked(True)
        self._fit_head()

    def set_banner(self, html: str) -> None:
        self.banner.setText(html)
        self.banner.setVisible(bool(html))

    def _outline_picked(self, number: int) -> None:
        if number < -1 and number != DRAWN:  # a project's drawn Meetings heading is the editor's (release 5.266)
            place = self.places.get(number)
            if place is not None:
                self.place_picked.emit(place)
            return
        super()._outline_picked(number)

    def _all_picked(self, number: int) -> None:
        """Notes read in place, or All notes: an anchor in them scrolls there; any other place is the workspace's."""
        if not 0 <= number < len(self._all_targets):
            return
        place = self._all_targets[number]
        if place[0] == "anchor":
            self.all_outline.set_current(number)
            self.scroll_to_anchor(place[1])
        else:
            self.place_picked.emit(place)

    def scroll_to_anchor(self, name: str) -> None:
        top = self.all_view.anchor_top(name)
        if top is not None:
            y = self.all_view.viewport().mapTo(self.widget(), QPoint(0, top)).y()
            self.verticalScrollBar().setValue(max(0, y - 8))

    def scroll_to(self, w: QWidget) -> None:
        """Scroll so ``w``'s top is at the view's top: Dates, or the notes' heading."""
        y = w.mapTo(self.widget(), QPoint(0, 0)).y()
        self.verticalScrollBar().setValue(max(0, y - 8))


# ---- Dates (decisions 681, 698 and 699) ----
class DayBox(QLineEdit):
    """A day being changed: Enter keeps it, Esc leaves it (681)."""

    kept = Signal(str)
    left = Signal()

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()
            self.kept.emit(self.text())
            return
        if e.key() == Qt.Key.Key_Escape:
            e.accept()
            self.left.emit()
            return
        super().keyPressEvent(e)


#: A kind's chip, by its ``kind`` property, whose colours are the token file's (release 5.185): a deadline red, a reminder in the
#: caution colour, a meeting and a follow-up violet; a key date, a plant event and a Due in the quiet grey.
KIND_TONES = {"Deadline": "deadline", "Reminder": "reminder", "Meeting": "meeting", "Follow-up": "follow_up"}


class DatesView(QWidget):
    """Dates (681): its heading with its count and Add a date (``add``, its menu the workspace's, release 5.205), then a frame of rows: Show earlier, the earlier ones once
    shown, a line for today, and today's and the ones to come. Each row: its day (a click changes it in place), how far off,
    its kind, its words with whose it is, and its menu."""

    day_clicked = Signal(str)
    day_typed = Signal(str, str)
    day_left = Signal()
    row_menu = Signal(str, QPoint)
    earlier = Signal()
    add = Signal()
    link = Signal(str)

    def __init__(self) -> None:
        super().__init__(objectName="wsDates")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title = QLabel("Dates", font=tokens.ui_font(tokens.SECTION, semibold=True))
        self.count = QLabel("", objectName="count")
        self.words = QLabel("", objectName="hint")
        self.words.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        # Add a date (release 5.205, decision 912): a menu of Key date…, Plant event…, Due… and Reminder…, the workspace's.
        self.add_button = QPushButton("Add a date", objectName="wsLink")
        self.add_button.setFlat(True)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.setToolTip("A date on the task being edited: a key date or a plant event typed as a **key date line is, "
                                   "such as Vendor visit by fri; its Due in Quick edit; or its Reminder in Edit task")
        self.add_button.clicked.connect(self.add)
        for w in (self.title, self.count, self.words):
            head.addWidget(w)
        head.addStretch()
        head.addWidget(self.add_button)
        lay.addLayout(head)
        # A soft panel of its own name (release 5.185): it borrowed the notes' frame, which 5.186 takes away.
        self.frame = QFrame(objectName="wsDatesFrame")
        self.grid = QGridLayout(self.frame)
        self.grid.setContentsMargins(12, 8, 8, 8)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(4)
        lay.addWidget(self.frame)
        #: The rows shown, by key, for the tests: (row, its widgets).
        self.shown: dict[str, tuple[ws.DateRow, dict[str, QWidget]]] = {}
        self.box: DayBox | None = None

    def _clear(self) -> None:
        while self.grid.count():
            it = self.grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.shown = {}
        self.box = None

    def show_rows(self, rows: list[ws.DateRow], today, *, show_earlier: bool, editing: str, words: str,
                  cell: Callable[[ws.DateRow], str], shown_when: Callable[[ws.DateRow], str]) -> None:
        """Draw the rows. ``editing`` is the key of the row whose day is being changed; ``cell`` gives a row's words as
        HTML, with whose it is; ``shown_when`` a row's day as words."""
        self._clear()
        earlier, coming = ws.split_dates(rows, today)
        self.count.setText(str(len(rows)))
        self.words.setText(words)
        r = 0
        if earlier:
            more = QPushButton(("Hide " if show_earlier else "Show ") + f"{len(earlier)} earlier", objectName="wsLink")
            more.setFlat(True)
            more.setCursor(Qt.CursorShape.PointingHandCursor)
            more.clicked.connect(self.earlier)
            self.grid.addWidget(more, r, 0, 1, 5, Qt.AlignmentFlag.AlignLeft)
            r += 1
            if show_earlier:
                for row in earlier:
                    r = self._row(row, r, today, editing, cell, shown_when)
        line = QLabel(f"Today · {shown_when(ws.DateRow(today, 'Due', '', '', ''))}", objectName="wsTodayLine")
        line.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))  # its colour and rule are the token file's (release 5.185)
        self.grid.addWidget(line, r, 0, 1, 5)
        r += 1
        for row in coming:
            r = self._row(row, r, today, editing, cell, shown_when)
        if not rows:
            none = QLabel("No dates on these tasks yet. Add a date gives one a key date, a plant event, a Due or a Reminder.", objectName="hint")
            self.grid.addWidget(none, r, 0, 1, 5)
        self.grid.setColumnStretch(3, 1)

    def _row(self, row: ws.DateRow, r: int, today, editing: str, cell: Callable[[ws.DateRow], str], shown_when) -> int:
        parts: dict[str, QWidget] = {}
        if row.key == editing:
            box = DayBox(objectName="wsDayBox")
            box.setText(ws.day_text(row.day, today))
            box.selectAll()
            box.setFixedWidth(120)
            box.kept.connect(lambda text, k=row.key: self.day_typed.emit(k, text))
            box.left.connect(self.day_left)
            self.box = box
            parts["day"] = box
        else:
            day = QPushButton(shown_when(row), objectName="wsDay")
            day.setFlat(True)
            day.setCursor(Qt.CursorShape.PointingHandCursor)
            day.setEnabled(bool(row.field))
            day.setToolTip("Change the day: type it in words" if row.field else "A repeating meeting's or routine task's next one: change it in Edit task")
            day.clicked.connect(lambda _=False, k=row.key: self.day_clicked.emit(k))
            parts["day"] = day
        when = QLabel(row.when(today), objectName="wsWhen")
        soon = 0 <= (row.day - today).days <= 2
        when.setProperty("tone", "late" if row.day < today else "soon" if soon else "")
        kind = QLabel(("◆ " if row.deadline and row.kind != "Deadline" else "") + row.kind, objectName="wsKind")
        kind.setProperty("kind", KIND_TONES.get(row.kind, ""))
        words = QLabel(objectName="wsWords")
        words.setTextFormat(Qt.TextFormat.RichText)
        words.setWordWrap(True)
        words.setMinimumWidth(80)
        words.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        end = f' <span style="color: {tokens.colour("text2")}">to {shown_when(ws.DateRow(row.end, "", "", "", ""))}</span>' if row.end else ""
        words.setText(f"{cell(row)}{end}")
        words.linkActivated.connect(self.link)
        menu = QToolButton(objectName="iconOnly")
        menu.setIcon(icon("more"))
        menu.setAutoRaise(True)
        menu.setToolTip("Its menu")
        menu.clicked.connect(lambda _=False, k=row.key, b=menu: self.row_menu.emit(k, b.mapToGlobal(b.rect().bottomLeft())))
        parts.update(when=when, kind=kind, words=words, menu=menu)
        for col, w in enumerate((parts["day"], when, kind, words, menu)):
            # The words fill their column; the rest keep to their own width.
            across = Qt.AlignmentFlag(0) if col == 3 else Qt.AlignmentFlag.AlignRight if col == 4 else Qt.AlignmentFlag.AlignLeft
            self.grid.addWidget(w, r, col, Qt.AlignmentFlag.AlignVCenter | across)
        self.shown[row.key] = (row, parts)
        r += 1
        if row.key == editing:
            hint = QLabel(ws.DAY_HINT, objectName="hint")
            hint.setWordWrap(True)
            self.grid.addWidget(hint, r, 1, 1, 4)
            parts["hint"] = hint
            r += 1
        return r


# ---- the chain (decisions 664, 684 and 686) ----
class ChainCard(QFrame):
    """A tile in the chain's column: the tile's line (its circle, title and days), then its status's first words and the
    day it was written; this task's says so, with its waiting mark. A click picks it, a double-click works on it, the
    right-click is the tile's menu. Since release 5.218 (the design workspace's docs/mods/card-and-now-plan.md, decisions
    942 and 943) the pointer coming onto it and leaving it is ``hovered`` (the card, and whether it came on), for its
    task's card; with ``previewed`` its tile has no tooltip of its own, the card saying it (944). Since release 5.228 (the
    design workspace's ``docs/mods/views-standard-plan.md``, row 12) the keyboard reaches it: Tab comes into the chain at
    one card (``ChainColumn.finish``), Up and Down go from card to card (``stepped``), and Enter does what a double-click
    does, that task's own work window (684, 966). A card with the keyboard in it has the focus ring."""

    clicked = Signal(str)
    opened = Signal(str)
    menu = Signal(str, QPoint)
    state_clicked = Signal(str, QPoint)
    hovered = Signal(object, bool)
    #: Up (-1) or Down (1) on a card with the keyboard in it (release 5.228): the column moves the keyboard on.
    stepped = Signal(object, int)

    def __init__(self, tile: task_tile.Tile, *, status: str = "", this: bool = False, note: str = "", picked: bool = False,
                 compact: bool = False) -> None:
        super().__init__(objectName="wsChainCard")
        self.task_id = tile.task_id
        self.setProperty("picked", picked)
        self.setProperty("this", this)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 8, 5 if not compact else 4)  # a row in the chain's panel (release 5.185)
        lay.setSpacing(1)
        # A project's name Semibold, the chain being a tree of tasks (release 5.221, decision 977).
        self.tile = TileWidget(tile, self, font=tokens.ui_font(semibold=True) if tile.project else None)
        self.tile.state_clicked.connect(self.state_clicked)
        self.tile.opened.connect(self.opened)
        lay.addWidget(self.tile)
        self.labels: list[QLabel] = []
        for text, name in (("This task", "wsThis") if this else ("", ""), (status, "wsStatus"), (note, "wsNote")):
            if not text:
                continue
            lb = QLabel(text, objectName=name)
            lb.setWordWrap(True)
            lb.setFont(tokens.ui_font(tokens.CAPTION, semibold=name == "wsThis"))
            lb.setContentsMargins(26, 0, 0, 0)
            lay.addWidget(lb)
            self.labels.append(lb)
        self.setAccessibleName(f"{tile.title}{', this task' if this else ''}")

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.task_id)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802 - Qt's name
        e.accept()
        self.opened.emit(self.task_id)

    def contextMenuEvent(self, e) -> None:  # noqa: N802 - Qt's name
        e.accept()
        self.menu.emit(self.task_id, e.globalPos())

    # ---- the keyboard (release 5.228, row 12) ----
    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
            e.accept()
            self.opened.emit(self.task_id)  # as its double-click
        elif e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            e.accept()
            self.stepped.emit(self, -1 if e.key() == Qt.Key.Key_Up else 1)
        elif e.key() == Qt.Key.Key_Menu:  # the menu key: its tile's menu, under it
            e.accept()
            self.menu.emit(self.task_id, self.mapToGlobal(self.rect().bottomLeft()))
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(e)
        self.update()

    def paintEvent(self, e) -> None:  # noqa: N802 - Qt's name: the keyboard's ring, as a list's row has it
        super().paintEvent(e)
        if self.hasFocus() and self.window().testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange):
            from PySide6.QtGui import QPainter

            from docrepo.ui.look import paint_focus_ring

            p = QPainter(self)
            paint_focus_ring(p, self.rect())
            p.end()

    def enterEvent(self, e) -> None:  # noqa: N802 - Qt's name: its task's card (release 5.218, decision 943)
        super().enterEvent(e)
        self.hovered.emit(self, True)

    def leaveEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().leaveEvent(e)
        self.hovered.emit(self, False)

    def text(self) -> str:
        return "\n".join([self.tile.tile.title] + [lb.text() for lb in self.labels])


class ChainColumn(QScrollArea):
    """The chain's column (664): "Up the chain", a tile per task from the project down, a group's words over a second path
    ("and under") and over the task under both (686: nothing about a parent's other subtasks), this task's tile, then
    "Subtasks" with its count, its open subtasks, New task and Show closed. Since release 5.185 (decision 859) it's a soft
    rounded panel set in from the workspace's edges, its tasks rows in it."""

    picked = Signal(str)
    opened = Signal(str)
    menu = Signal(str, QPoint)
    state_clicked = Signal(str, QPoint)
    link = Signal(str)
    #: A card the pointer came onto (True) or left (False), for its task's card (release 5.218, decision 943).
    hovered = Signal(object, bool)

    def __init__(self) -> None:
        super().__init__(objectName="wsChain")
        #: Whether its cards' tiles leave their tooltip to the task's card (release 5.218, decision 944): the workspace sets
        #: it from Settings' switch before it adds them.
        self.previewed = False
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedWidth(CHAIN_WIDTH)
        self.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget(objectName="wsChainInner")
        self.lay = QVBoxLayout(inner)
        self.lay.setContentsMargins(10, 10, 8, 10)
        self.lay.setSpacing(2)
        self.setWidget(inner)
        self.cards: dict[str, ChainCard] = {}

    def clear(self) -> None:
        while self.lay.count():
            it = self.lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.cards = {}

    def add_caption(self, text: str, link_html: str = "", count: str = "") -> None:
        """A group's heading, with ``count`` ("3 of 4 open") beside it in the regular weight and ``link_html`` at its right."""
        if not link_html and not count:
            self.lay.addWidget(_caption(text))
            return
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 8, 0, 0)
        rl.setSpacing(8)
        rl.addWidget(_caption(text))
        if count:
            n = QLabel(count, objectName="wsCount")
            n.setFont(tokens.ui_font(tokens.LABEL))
            n.setContentsMargins(0, 6, 0, 0)  # level with the caption's words, which have its padding above
            rl.addWidget(n)
        rl.addStretch()
        if link_html:
            lb = QLabel(link_html, objectName="hint")
            lb.setTextFormat(Qt.TextFormat.RichText)
            lb.linkActivated.connect(self.link)
            rl.addWidget(lb)
        self.lay.addWidget(row)

    def add_card(self, card: ChainCard, indent: int = 0) -> None:
        card.clicked.connect(self.picked)
        card.opened.connect(self.opened)
        card.menu.connect(self.menu)
        card.state_clicked.connect(self.state_clicked)
        card.hovered.connect(self.hovered)
        card.stepped.connect(self.step)
        card.tile.set_previewed(self.previewed)
        if indent:
            box = QWidget()
            bl = QHBoxLayout(box)
            bl.setContentsMargins(min(indent, 3) * 10, 0, 0, 0)
            bl.addWidget(card)
            self.lay.addWidget(box)
        else:
            self.lay.addWidget(card)
        self.cards[card.task_id] = card

    def add_link(self, html: str) -> None:
        lb = QLabel(html, objectName="hint")
        lb.setTextFormat(Qt.TextFormat.RichText)
        lb.linkActivated.connect(self.link)
        self.lay.addWidget(lb)

    def finish(self) -> None:
        """The column's end. Tab comes into the chain at one card (release 5.228, row 12): the one picked, else this task's,
        else the first; Up and Down go on from there."""
        self.lay.addStretch(1)
        order = self.card_order()
        stop = next((c for c in order if c.property("picked")), None) or next((c for c in order if c.property("this")), None)
        if stop is None and order:
            stop = order[0]
        if stop is not None:
            stop.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def card_order(self) -> list[ChainCard]:
        """The cards as they're shown, top to bottom."""
        inner = self.widget()
        return [c for c in inner.findChildren(ChainCard) if not c.isHidden()] if inner is not None else []

    def step(self, card: ChainCard, by: int) -> None:
        """Up or Down from ``card``: the keyboard to the card above or below, which becomes the chain's one Tab stop, scrolled
        into sight. Nothing past either end."""
        order = self.card_order()
        if card not in order:
            return
        i = order.index(card) + by
        if not 0 <= i < len(order):
            return
        to = order[i]
        to.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        to.setFocus(Qt.FocusReason.TabFocusReason)
        card.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        card.update()
        self.ensureWidgetVisible(to)

    def text(self) -> str:
        return "\n".join(c.text() for c in self.cards.values())

    def captions(self) -> list[str]:
        """The column's headings and counts, for the tests."""
        return [lb.text() for lb in self.widget().findChildren(QLabel) if lb.objectName() in ("wsCaption", "wsCount")]


def status_line(text: str, day: str) -> str:
    """A chain tile's status: its first words, then the day it was written."""
    clipped = _clip(text, STATUS_CHARS)
    return f"{clipped} · {day}" if clipped and day else clipped


def search_box() -> QLineEdit:
    box = QLineEdit(objectName="wsSearch")
    box.setPlaceholderText("Search links, files, emails, meetings")
    box.setClearButtonEnabled(True)
    box.setAccessibleName("Search the resources")
    box.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
    box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return box
