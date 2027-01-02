"""The page's tasks as a list, drawn (release 5.246, the notes tasks plan's release D, decision 1093; 1089 for its Due).

- ``TaskTable``: the rows, a column each for the state circle, the name, Who, Due, State and Today, edited in place a
  spreadsheet's way: Tab across, Enter down, typing in a cell (or F2, or a double-click) changes it, Delete empties Who
  or Due, and the circle (a click, or Space) opens the state menu. A click on a column's head sorts by it, a second
  the other way, a third back to the page's order. Its cells only say what changed (``edited``); the caller changes the
  task or the line, and gives the rows again.
- ``PageTasks``: the table under a line saying how many tiles there are and in what order, with Copy as table.
- ``wire``: the task page's Tasks, beside This page and All notes (``TaskPane.set_tasks_view``). Its rows are the page's
  tiles (release 5.245's ``tile_edit``): a made row's edits go to its task as the browse window's own do
  (``edits.change_task``, ``edits.edit_task``, Today's Add and Remove, the state menu). A row to make has its name
  alone: renamed, its tile's words change, in one step of the page's undo, and the page saves them as typing would; its
  Who, Due or Today first makes its task as the page's save does (``NotesEdit.make_tile_now``, the same message and
  Undo), then sets it. Either way the tile and the row are drawn again from the same change.

The capture window's item cards use the same table for their task section (``items_panel.ItemCards``), Who and Today
written on the item's line there (``rewrite_item``). What the rows say is ``docrepo.page_tasks``; the Due's editor is
``docrepo.ui.due_edit.DueEdit``.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QModelIndex, QPoint, QRect, QRectF, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QKeyEvent, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from docrepo import db, edits, items, page_tasks as pt, task_tile, tile_fields
from docrepo.dates import short
from docrepo.due_words import shown_iso
from docrepo.markup import plain_tip
from docrepo.parse import Who
from docrepo.ui import task_tile as tile_ui, tile_edit, tokens
from docrepo.ui.due_edit import DueEdit, WordsEdit
from docrepo.ui.icons import icon, tinted

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.notes_edit import NotesEdit
    from docrepo.ui.task_pane import TaskPane

#: Each column's place.
COL = {name: i for i, name in enumerate(pt.COLUMNS)}
#: The columns' widths on a page, and in the capture window's narrow side (where State, the same for every row, hides).
WIDTHS = {"circle": 32, "who": 150, "due": 124, "state": 108, "today": 58}
NARROW = {"circle": 24, "who": 50, "due": 52, "state": 0, "today": 28}
#: A nested tile's step in, in the name's cell.
INDENT = 16
#: The Due cell's editor at least this wide: words like "end of next month" and the day they say, side by side.
DUE_EDIT = 250
#: The state circle's size; a tile to make's is dashed.
CIRCLE = tile_ui.STATE
#: Today's box.
BOX = 14
#: What the line under the table says (Show hints' kind of words, always shown: it's the only key help the list has).
KEYS = "Tab moves across and Enter down. Type in a cell to change it, Delete empties it; the circle, or Space on it, changes the state."
#: Where the kept choice is: the page's folds, beside All notes' (release 5.140).
KEPT = "tasks"


def _colour(name: str) -> QColor:
    return QColor(tokens.colour(name))


# ---- Who, with the people list as you type ----
class _PeopleCompleter(QCompleter):
    """The people list for the name being typed after the last comma, as the @ list offers them."""

    def splitPath(self, path: str) -> list[str]:  # noqa: N802 - Qt's name
        return [path.split(",")[-1].strip()]

    def pathFromIndex(self, index: QModelIndex) -> str:  # noqa: N802 - Qt's name
        typed = self.widget().text() if self.widget() is not None else ""
        before = typed.rsplit(",", 1)[0] + ", " if "," in typed else ""
        return before + str(index.data())


class WhoEdit(WordsEdit):
    """Who, as names on the people list, comma-separated: an assignee each (the lead is Edit task's). A name not on the list
    can't be taken here, as in Quick edit: add them to the people list first."""

    def __init__(self, names: items.Names, parent: QWidget | None = None) -> None:
        super().__init__(lambda _text: (True, ""), parent)
        self.names = names
        self.read = self._read
        self._reread(self.text())
        listed = sorted({n for n, _pid in names.person_names}, key=str.casefold)
        completer = _PeopleCompleter(QStringListModel(listed, self), self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self.setCompleter(completer)
        self.setPlaceholderText("Tom, Priya")
        self.setAccessibleName("Who: the people it's for")

    def _read(self, text: str) -> tuple[bool, str]:
        people, unknown = pt.people_of(text, self.names)
        if unknown:
            return False, f"Not on the people list: {', '.join(unknown)}. Add them there first, or in Edit task"
        return True, ""

    def people(self) -> list[tuple[str, str]]:
        return pt.people_of(self.text(), self.names)[0]


class _NameEdit(WordsEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(lambda text: (bool(text.strip()), "" if text.strip() else "A task needs a name"), parent)
        self.setAccessibleName("The task's name")


# ---- the cells ----
class _Delegate(QStyledItemDelegate):
    """Draws the circle (the state's, or a dashed one for a tile to make), the name as a tile's (its kind's mark, nested
    tiles stepped in, closed ones struck) and Today's box; edits the name, Who and Due."""

    def __init__(self, table: TaskTable) -> None:
        super().__init__(table)
        self.table = table

    # -- drawing --
    def paint(self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        t = self.table
        if not 0 <= index.row() < len(t.shown):
            return
        row, name = t.shown[index.row()], pt.COLUMNS[index.column()]
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        if name in ("circle", "name", "today"):
            opt.text = ""
            opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
            style = opt.widget.style() if opt.widget else None
            if style is not None:
                style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)
        else:
            super().paint(p, opt, index)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        mid = r.center().y() + 1
        scale = t.devicePixelRatioF()
        if name == "circle":
            self._circle(p, row, QRect(r.center().x() - CIRCLE // 2 + 1, mid - CIRCLE // 2, CIRCLE, CIRCLE), scale)
        elif name == "name":
            self._name(p, row, r, mid, scale)
        elif name == "today":
            self._box(p, row, QRect(r.center().x() - BOX // 2, mid - BOX // 2, BOX, BOX), scale)
        p.setPen(QPen(_colour("stroke"), 1))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.drawLine(r.bottomLeft(), r.bottomRight())
        p.restore()

    @staticmethod
    def _circle(p: QPainter, row: pt.Row, box: QRect, scale: float) -> None:
        if row.made and row.tile is not None:
            icon_name, colour = tile_ui.lead_icon(row.tile)
            p.drawPixmap(box.topLeft(), tinted(icon_name, tokens.colour(colour), CIRCLE, scale))
            return
        pen = QPen(_colour("text3" if not row.off else "disabled"), 1.3)  # a tile to make (decision 1090): dashed
        pen.setDashPattern([2.2, 2.0])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(box).adjusted(1.5, 1.5, -1.5, -1.5))

    def _name(self, p: QPainter, row: pt.Row, r: QRect, mid: int, scale: float) -> None:
        x = r.left() + 6 + INDENT * max(0, row.level)
        if row.tile is not None:
            x = tile_ui.paint_kind(p, x, mid, row.tile, scale, [])
        elif row.project:  # a tile to make that Save makes a project: the layers a made one's tile has (decision 977)
            p.drawPixmap(QPoint(x, mid - tile_ui.KIND // 2), tinted(task_tile.PROJECT_ICON, tokens.colour("project"), tile_ui.KIND, scale))
            x += tile_ui.KIND + tile_ui.KIND_GAP
        font = tokens.ui_font(tokens.BODY, semibold=bool(row.tile is not None and row.tile.project and row.level == 0))
        font.setStrikeOut(row.closed or row.off)
        p.setFont(font)
        p.setPen(_colour("text2" if row.closed or row.off else "text"))
        room = QRect(x, r.top(), max(0, r.right() - x - 6), r.height())
        p.drawText(room, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(font).elidedText(row.name, Qt.TextElideMode.ElideRight, room.width()))

    def _box(self, p: QPainter, row: pt.Row, box: QRect, scale: float) -> None:
        can = self.table.can_toggle(row)
        if row.today:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_colour("accent_fill" if can else "disabled"))
            p.drawRoundedRect(QRectF(box), tokens.RADIUS_BOX - 1, tokens.RADIUS_BOX - 1)
            p.drawPixmap(box.topLeft() + QPoint(1, 1), tinted("tick", tokens.colour("on_accent"), BOX - 2, scale))
            return
        p.setPen(QPen(_colour("control" if can else "stroke"), 1))
        p.setBrush(_colour("content"))
        p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), tokens.RADIUS_BOX - 1, tokens.RADIUS_BOX - 1)

    # -- editing --
    def createEditor(self, parent: QWidget, option, index: QModelIndex) -> QWidget:  # noqa: N802 - Qt's name
        name = pt.COLUMNS[index.column()]
        if name == "who":
            e: WordsEdit = WhoEdit(self.table.names(), parent)
        elif name == "due":
            e = DueEdit(self.table.today, parent)
        else:
            e = _NameEdit(parent)
        e.setFrame(False)
        e.setFont(tokens.ui_font(tokens.BODY))
        return e

    def setEditorData(self, editor: QWidget, index: QModelIndex) -> None:  # noqa: N802 - Qt's name
        row = self.table.shown[index.row()]
        name = pt.COLUMNS[index.column()]
        editor.setText(row.name if name == "name" else row.who if name == "who" else row.due_shown(self.table.today()))

    def setModelData(self, editor: QWidget, model, index: QModelIndex) -> None:  # noqa: N802 - Qt's name
        """What was typed, said to the table's caller once the editor has closed: the rows are given again after the
        change, so nothing is written into the cell here."""
        if not editor.hasAcceptableInput() or not 0 <= index.row() < len(self.table.shown):
            return
        row = self.table.shown[index.row()]
        name = pt.COLUMNS[index.column()]
        if name == "name":
            words = " ".join(editor.text().split())
            if words != row.name:
                self.table.later(row.key, "name", words)
        elif name == "who":
            people = editor.people()
            if ", ".join(n for _pid, n in people) != row.who:
                self.table.later(row.key, "who", people)
        elif name == "due":
            iso = editor.value()
            if iso != row.due:
                self.table.later(row.key, "due", iso)

    def updateEditorGeometry(self, editor: QWidget, option, index: QModelIndex) -> None:  # noqa: N802 - Qt's name
        r = QRect(option.rect)
        if pt.COLUMNS[index.column()] == "due" and r.width() < DUE_EDIT:  # room for the words and the day they say, over the
            view = self.table.viewport().rect()                            # cells beside it, as a spreadsheet's long entry goes
            r = QRect(max(view.left(), min(r.left(), view.right() - DUE_EDIT)), r.top(), min(DUE_EDIT, view.width()), r.height())
        if pt.COLUMNS[index.column()] == "name":
            row = self.table.shown[index.row()]
            r.setLeft(r.left() + INDENT * max(0, row.level) + (tile_ui.KIND + tile_ui.KIND_GAP if (row.tile and task_tile.kind_mark(row.tile)) or (row.tile is None and row.project) else 0))
        editor.setGeometry(r.adjusted(0, 1, 0, -1))


# ---- the table ----
class TaskTable(QTableWidget):
    """The rows, edited in place. ``edited(key, what, value)``: "name" (the words), "who" ([(person ID, name)]), "due"
    ("2026-12-11" or "") or "today" (bool), said after the editor closes. ``state_asked(key, at)``: the circle or State,
    clicked or Space. ``menu_asked(key, at)``: a right-click. ``open_asked(key)``: a double-click on the circle or State,
    or Ctrl+click on the name."""

    edited = Signal(str, str, object)
    state_asked = Signal(str, QPoint)
    menu_asked = Signal(str, QPoint)
    open_asked = Signal(str)
    order_changed = Signal()

    def __init__(self, today: Callable[[], date], names: Callable[[], items.Names], narrow: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(0, len(pt.COLUMNS), parent)
        self.setObjectName("pageTasks")
        self.today = today
        self.names = names
        #: Whether a row to make's Who and Today can be changed: on a page they make its task first (``makes_now``); in the
        #: capture window they rewrite its line, once the window can (``ItemCards.rewrite_in``).
        self.can_rewrite = True
        #: A page's Tasks: a row to make is a tile whose task can be made now (release 5.245's making), not at Save.
        self.makes_now = False
        self.rows_all: list[pt.Row] = []
        self.shown: list[pt.Row] = []
        self.sort_column: str | None = None
        self.descending = False
        self.narrow = narrow
        self._pending: list[pt.Row] | None = None
        self.setHorizontalHeaderLabels([pt.HEADS[c] for c in pt.COLUMNS])
        for name, i in COL.items():  # each head over its cells' words: the marks' heads centred, the words' at the left
            side = Qt.AlignmentFlag.AlignHCenter if name in ("circle", "today") else Qt.AlignmentFlag.AlignLeft
            self.horizontalHeaderItem(i).setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(tokens.TREE_ROW)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.setTabKeyNavigation(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setItemDelegate(_Delegate(self))
        head = self.horizontalHeader()
        head.setSectionsClickable(True)
        head.setHighlightSections(False)
        head.setSortIndicatorShown(False)
        head.setMinimumSectionSize(0)
        head.sectionClicked.connect(self._head_clicked)
        widths = NARROW if narrow else WIDTHS
        for name, i in COL.items():
            if name == "name":
                head.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
                continue
            head.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(i, widths[name])
            self.setColumnHidden(i, widths[name] == 0)
        head.model().setHeaderData(COL["circle"], Qt.Orientation.Horizontal, "State, as a circle", Qt.ItemDataRole.ToolTipRole)
        if narrow:  # Today's head as its mark, where the word doesn't fit
            self.horizontalHeaderItem(COL["today"]).setText("")
            self.horizontalHeaderItem(COL["today"]).setIcon(icon("sun"))
            self.horizontalHeaderItem(COL["today"]).setToolTip("Today")
        self._fit()

    # -- the rows --
    def set_rows(self, rows: Sequence[pt.Row]) -> None:
        """Show these rows, in the page's order or the column's, keeping the current cell on its row. While a cell is being
        typed in they wait for its editor to close, so a save of the page under it doesn't take the typing away."""
        if self.state() == QAbstractItemView.State.EditingState:
            self._pending = list(rows)
            return
        self._pending = None
        place = self.place()
        self.rows_all = list(rows)
        self._fill()
        self.go_to(*place)

    def _fill(self) -> None:
        self.shown = pt.sort_rows(self.rows_all, self.sort_column, self.descending)
        today = self.today()
        self.blockSignals(True)
        try:
            self.setRowCount(len(self.shown))
            for r, row in enumerate(self.shown):
                for name, c in COL.items():
                    it = QTableWidgetItem(self._words(row, name, today))
                    it.setFlags(self._flags(row, name))
                    it.setToolTip(self._tip(row, name, today))
                    if name in ("who", "due", "state"):
                        it.setForeground(_colour(self._ink(row, name, today)))
                    if name == "state" and not row.made:
                        f = tokens.ui_font(tokens.BODY)
                        f.setItalic(True)
                        it.setFont(f)
                    self.setItem(r, c, it)
        finally:
            self.blockSignals(False)
        self._fit()
        self._head_marks()

    def _words(self, row: pt.Row, name: str, today: date) -> str:
        if name == "name":
            return row.name
        if name == "who" and self.narrow:  # first names, in the capture window's narrow side
            return ", ".join(n.split()[0] for n in (row.who or row.lead).split(", ") if n.strip())
        if name == "who":
            return row.who or (f"{row.lead} (lead)" if row.lead else "")
        if name == "due" and self.narrow and row.due:  # "11 Dec", the weekday left to its tooltip
            return short(date.fromisoformat(row.due), today)
        if name == "due":
            return row.due_shown(today)
        if name == "state":
            return row.state_words
        return ""

    @staticmethod
    def _ink(row: pt.Row, name: str, today: date) -> str:
        if row.off:
            return "disabled"
        if name == "who" and not row.who:
            return "text3"
        if name == "due" and row.due and not row.closed and row.due < today.isoformat():
            return "critical"
        if name == "state":
            return "text3" if not row.made else "text2"
        return "text"

    def _tip(self, row: pt.Row, name: str, today: date) -> str:
        if name in ("circle", "state"):
            if not row.made:
                if self.makes_now:
                    return "To make: its task is made once the caret has been in its tile and left it. Click to make it now, or for its line."
                return "Not made yet: Save makes it. Click for its line."
            return f"{row.state}. Click, or Space, to change the state."
        if name == "name":
            if row.tile is not None:
                return plain_tip(task_tile.tooltip(row.tile))
            return "\n".join(x for x in (row.name, row.facts, row.problem) if x)
        if name == "who":
            whole = f"{row.who}. " if self.narrow and row.who else ""  # the first names shown: the whole names here
            lead = f"Lead: {row.lead}. " if row.lead else ""
            how = "Type names from the people list, with commas." if self.editable(row, "who") else "Write @ and the name on its line."
            return whole + lead + how + (" Its task is made first." if self.makes_now and not row.made else "")
        if name == "due":
            day = f"{row.due_shown(today)}. " if self.narrow and row.due else ""  # the weekday the narrow cell leaves out
            first = " Its task is made first." if self.makes_now and not row.made else ""
            return day + ("Type it in words: fri, 15 dec, next week. Delete takes it off." + first if self.editable(row, "due") else "")
        if name == "today":
            on = "On Today" if row.today else "Not on Today"
            first = " Its task is made first." if self.makes_now and not row.made else ""
            return on + (". Click, or Space, to change it." + first if self.can_toggle(row) else ". Write **today on its line.")
        return ""

    def editable(self, row: pt.Row, name: str) -> bool:
        """Whether a cell is typed in: the name and Due on every row Save makes; Who on a made row, or a row to make whose
        line can be rewritten."""
        if row.off and not row.made:
            return False
        if name in ("name", "due"):
            return True
        return name == "who" and (row.made or self.can_rewrite)

    def can_toggle(self, row: pt.Row) -> bool:
        """Whether Today's box changes on a click."""
        return (row.made or self.can_rewrite) and not (row.off and not row.made)

    def _flags(self, row: pt.Row, name: str) -> Qt.ItemFlag:
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if name in ("name", "who", "due") and self.editable(row, name):
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def _fit(self) -> None:
        """As tall as its rows: the page it's on has the one scroll."""
        head = self.horizontalHeader().sizeHint().height()
        self.setFixedHeight(head + tokens.TREE_ROW * max(1, self.rowCount()) + 2)

    # -- where the keyboard is --
    def place(self) -> tuple[str, int]:
        """The current cell, as its row's key and its column."""
        i = self.currentIndex()
        if not i.isValid() or not 0 <= i.row() < len(self.shown):
            return "", COL["name"]
        return self.shown[i.row()].key, i.column()

    def go_to(self, key: str, column: int) -> None:
        r = next((n for n, row in enumerate(self.shown) if row.key == key), -1)
        if r >= 0:
            self.setCurrentCell(r, column)

    def row_at(self, index: QModelIndex) -> pt.Row | None:
        return self.shown[index.row()] if index.isValid() and 0 <= index.row() < len(self.shown) else None

    def later(self, key: str, what: str, value) -> None:
        """An edit said once the editor has closed and the keyboard has moved on, so the rows can be given again."""
        QTimer.singleShot(0, lambda: self.edited.emit(key, what, value))

    # -- the order --
    def _head_clicked(self, section: int) -> None:
        name = pt.COLUMNS[section]
        if self.sort_column != name:
            self.sort_column, self.descending = name, False
        elif not self.descending:
            self.descending = True
        else:
            self.sort_column, self.descending = None, False
        self.sort_by(self.sort_column, self.descending)

    def sort_by(self, column: str | None, descending: bool = False) -> None:
        """Sort by a column, or with None, back to the page's order."""
        place = self.place()
        self.sort_column, self.descending = column, descending
        self._fill()
        self.go_to(*place)
        self.order_changed.emit()

    def _head_marks(self) -> None:
        head = self.horizontalHeader()
        head.setSortIndicatorShown(self.sort_column is not None)
        if self.sort_column is not None:
            head.setSortIndicator(COL[self.sort_column], Qt.SortOrder.DescendingOrder if self.descending else Qt.SortOrder.AscendingOrder)

    # -- keys and clicks --
    def closeEditor(self, editor: QWidget, hint) -> None:  # noqa: N802 - Qt's name
        super().closeEditor(editor, hint)
        if self._pending is not None:
            self.set_rows(self._pending)
        if hint == QAbstractItemDelegate.EndEditHint.SubmitModelCache:  # Enter: down a row, as a spreadsheet goes
            self._down()

    def _down(self) -> None:
        i = self.currentIndex()
        if i.isValid() and i.row() + 1 < self.rowCount():
            self.setCurrentCell(i.row() + 1, i.column())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        if self.state() == QAbstractItemView.State.EditingState:
            super().keyPressEvent(event)
            return
        i = self.currentIndex()
        row = self.row_at(i)
        name = pt.COLUMNS[i.column()] if i.isValid() else ""
        key = event.key()
        if row is not None and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._down()
            return
        if row is not None and key == Qt.Key.Key_Space:
            if name == "today":
                self._toggle(row)
            elif name in ("circle", "state"):
                self._ask_state(i)
            else:
                super().keyPressEvent(event)
            return
        if row is not None and key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and name in ("who", "due") and self.editable(row, name):
            if (row.who if name == "who" else row.due):
                self.edited.emit(row.key, name, [] if name == "who" else "")
            return
        if row is not None and key == Qt.Key.Key_Menu:
            self.menu_asked.emit(row.key, self.viewport().mapToGlobal(self.visualRect(i).bottomLeft()))
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        i = self.indexAt(event.position().toPoint())
        super().mousePressEvent(event)
        row = self.row_at(i)
        if row is None or event.button() != Qt.MouseButton.LeftButton:
            return
        name = pt.COLUMNS[i.column()]
        if name == "name" and event.modifiers() & Qt.KeyboardModifier.ControlModifier and row.made:
            self.open_asked.emit(row.key)
        elif name in ("circle", "state"):
            self._ask_state(i)
        elif name == "today":
            self._toggle(row)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        i = self.indexAt(event.position().toPoint())
        row = self.row_at(i)
        if row is not None and pt.COLUMNS[i.column()] in ("circle", "state", "today"):
            if row.made and pt.COLUMNS[i.column()] != "today":
                self.open_asked.emit(row.key)
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        i = self.indexAt(event.pos())
        row = self.row_at(i)
        if row is not None:
            self.setCurrentIndex(i)
            self.menu_asked.emit(row.key, event.globalPos())

    def _toggle(self, row: pt.Row) -> None:
        if self.can_toggle(row):
            self.edited.emit(row.key, "today", not row.today)

    def _ask_state(self, i: QModelIndex) -> None:
        row = self.row_at(i)
        if row is None:
            return
        cell = self.visualRect(self.model().index(i.row(), COL["circle"]))
        self.state_asked.emit(row.key, self.viewport().mapToGlobal(QPoint(cell.left(), cell.bottom())))

    # -- for the tests and the pane's words --
    def text(self) -> str:
        """The rows as words, a line each: what the tests read."""
        today = self.today()
        return "\n".join(" · ".join(x for x in (row.name, self._words(row, "who", today), row.due_shown(today), row.state_words,
                                                  "Today" if row.today else "") if x) for row in self.shown)


class PageTasks(QWidget):
    """The Tasks list: how many tiles and in what order, Copy as table, the table, and its keys."""

    copied = Signal(int)

    def __init__(self, today: Callable[[], date], names: Callable[[], items.Names], narrow: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageTasksBox")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 6)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.count = QLabel("", objectName="notesSaved")
        self.count.setFont(tokens.ui_font(tokens.CAPTION))
        head.addWidget(self.count)
        self.order = QLabel("", objectName="notesSaved")
        self.order.setFont(tokens.ui_font(tokens.CAPTION))
        head.addWidget(self.order)
        self.page_order = QPushButton("Page order", objectName="link")
        self.page_order.setToolTip("Back to the order the tiles have on the page")
        self.page_order.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.page_order.hide()
        head.addWidget(self.page_order)
        head.addStretch()
        # In the capture window's narrow side the Items head already counts the tasks: the order shows once it isn't the
        # text's, and Copy as table is shortened to its first word.
        self.copy_button = QPushButton("Copy" if narrow else "Copy as table", objectName="subtle")
        self.copy_button.setIcon(icon("copy"))
        self.copy_button.setToolTip("Copy the rows as a table, a row per task and a column per field, to paste into Excel")
        self.copy_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.copy_button.clicked.connect(self.copy)
        head.addWidget(self.copy_button)
        lay.addLayout(head)
        self.table = TaskTable(today, names, narrow)
        lay.addWidget(self.table)
        self.keys = QLabel(KEYS, objectName="notesSaved")
        self.keys.setFont(tokens.ui_font(tokens.CAPTION))
        self.keys.setWordWrap(True)
        lay.addWidget(self.keys)
        self.empty = QLabel("No tiles on this page.", objectName="notesSaved")
        self.empty.hide()
        lay.addWidget(self.empty)
        self.page_order.clicked.connect(lambda: self.table.sort_by(None))
        self.table.order_changed.connect(self._said)

    def set_rows(self, rows: Sequence[pt.Row]) -> None:
        self.table.set_rows(rows)
        self._said()

    def _said(self) -> None:
        rows = self.table.rows_all
        made = sum(r.made for r in rows)
        n = len(rows)
        parts = [f"{n} task{'s' if n != 1 else ''}"]
        if made and made < n:
            parts.append(f"{made} made, {n - made} to make")
        elif n and not made:
            parts.append("none made yet")
        self.count.setText(": ".join(parts))
        col = self.table.sort_column
        self.order.setText(f"By {pt.HEADS[col] or 'State'}{', last first' if self.table.descending else ''}" if col else "In the page's order")
        self.page_order.setVisible(col is not None)
        self.count.setVisible(not self.table.narrow)
        self.order.setVisible(col is not None or not self.table.narrow)
        self.table.setVisible(bool(rows))
        self.keys.setVisible(bool(rows) and not self.table.narrow)
        self.copy_button.setEnabled(bool(rows))
        self.empty.setVisible(not rows)

    def copy(self) -> None:
        """Copy as table: the rows as they're shown, tab-separated, for Excel."""
        QGuiApplication.clipboard().setText(pt.table_text(self.table.shown))
        self.copied.emit(len(self.table.shown))

    def text(self) -> str:
        return "\n".join(x for x in (self.count.text(), self.table.text()) if x)


# ---- the rows of a notes page ----
def list_level(block) -> int:
    """A block's level among the page's tiles, from 0: a tile's depth (release 5.245), else its list level less one."""
    if tile_edit.is_tile(block):
        return tile_edit.depth_of(block)
    lst = block.textList()
    return max(0, lst.format().indent() - 1) if lst is not None else 0


def page_rows(notes: NotesEdit, m, today: date) -> list[pt.Row]:
    """Every tile on the page in the editor, in its order (release 5.245's tiles): each made tile's task, and each tile to
    make that has a name. A page reads no operators (decision 657), so a list item that starts with ``@`` is no row."""
    rows: list[pt.Row] = []
    marks_ = None
    for b in notes.blocks():
        row = None
        if tile_edit.to_make(b):
            name = tile_edit.name_of(b)
            if name:
                row = pt.tile_row(name, key=str(b.blockNumber()), order=len(rows), level=list_level(b))
                f = tile_edit.fields_of(b)
                if f:  # its bubbles' fields, kept on it until its task is made (release 5.248)
                    row = replace(row, who=tile_fields.who_words(f), lead=f.lead.words if f.lead else "", due=f.due, today=f.today)
        elif (ref := notes.ref_of(b)) is not None and ref[0] == "task" and notes.kind(b) == "task":
            marks_ = marks_ if marks_ is not None else task_tile.marks(m, today)
            row = pt.made_row(m, ref[1], today, key=str(b.blockNumber()), order=len(rows), level=list_level(b), marks_=marks_)
        if row is not None:
            rows.append(row)
    return rows


def has_tiles(notes: NotesEdit) -> bool:
    """Whether the page has a tile, made or to make (with a name), so Tasks has something to list."""
    for b in notes.blocks():
        if tile_edit.to_make(b):
            if tile_edit.name_of(b):
                return True
        elif (ref := notes.ref_of(b)) is not None and ref[0] == "task" and notes.kind(b) == "task" and notes.tile(ref[1]) is not None:
            return True
    return False


def rewrite_block(notes: NotesEdit, block, changes: Sequence[pt.Edit]) -> None:
    """A line rewritten in its editor, as the characters that change, in one step of its undo: a page's tile to make,
    which the page saves as typing would (its save timer, then ``NotesEdit.changed``), or the capture window's item line."""
    if not changes or not block.isValid():
        return
    c = QTextCursor(block)
    c.beginEditBlock()
    try:
        for start, end, new in sorted(changes, key=lambda e: (e[0], e[1]), reverse=True):
            c.setPosition(block.position() + start)
            c.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(new)
    finally:
        c.endEditBlock()


def rewrite_item(edit, number: int, item_text: str, changes: Sequence[pt.Edit]) -> bool:
    """The capture window's Who and Today on a task's row: the changes to its item's words (``items.Line.text``) made on
    its line in the content text, in one step of its undo. A tile to make's line (release 5.245) holds its name without
    the ``**task, `` it's read with (``pt.in_block``). Says whether the line was rewritten: not when it's changed since."""
    block = edit.document().findBlockByNumber(number)
    if not block.isValid():
        return False
    out = pt.in_block(block.text(), item_text, changes, tile_edit.to_make(block))
    if out is None:
        return False
    rewrite_block(edit, block, out)
    return True


# ---- the task page's Tasks (decision 1093) ----
class _Names:
    """The operators' names for the model in view, made once per model: the people and every task."""

    def __init__(self, browse: BrowseWindow) -> None:
        self.browse = browse
        self._of: tuple[object, items.Names] | None = None

    def __call__(self) -> items.Names:
        from docrepo.save import item_names

        m = self.browse.model()
        if self._of is None or self._of[0] is not m:
            self._of = (m, item_names(m, self.browse.ctx.settings))
        return self._of[1]


def kept(browse: BrowseWindow, task_id: str | None) -> bool:
    """Whether Tasks is the switch's choice on this task: kept with its page's folds, as All notes is (decision 602)."""
    if not task_id:
        return False
    try:
        folds = json.loads(db.get_state(browse.conn, f"page_folds:{task_id}") or "{}")
    except ValueError:
        return False
    return isinstance(folds, dict) and bool(folds.get(KEPT))


def keep(browse: BrowseWindow, task_id: str | None, on: bool) -> None:
    if not task_id:
        return
    try:
        folds = json.loads(db.get_state(browse.conn, f"page_folds:{task_id}") or "{}")
    except ValueError:
        folds = {}
    if not isinstance(folds, dict):
        folds = {}
    if bool(folds.get(KEPT)) == on:
        return
    folds[KEPT] = on
    browse.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))


def wire(browse: BrowseWindow, pane: TaskPane) -> PageTasks:
    """Tasks on the task page: the list in the notes' place, kept per task, its edits made as the browse window's own."""
    names = _Names(browse)
    view = PageTasks(browse.today, names)
    view.table.makes_now = True
    pane.set_tasks_view(view)
    pane.tasks_kept = lambda: kept(browse, pane.task_id)
    pane.keep_tasks = lambda on: keep(browse, pane.task_id, on)
    pane.has_tiles = lambda: has_tiles(pane.notes)
    pane.refresh_tasks = lambda: view.set_rows(page_rows(pane.notes, browse.model(), browse.today()))
    t = view.table
    t.edited.connect(lambda key, what, value: _edited(browse, pane, view, key, what, value))
    t.state_asked.connect(lambda key, at: _state(browse, pane, view, key, at))
    t.menu_asked.connect(lambda key, at: _menu(browse, pane, view, key, at))
    t.open_asked.connect(lambda key: _open(browse, view, key))
    view.copied.connect(lambda n: browse.say(f"Copied {n} task{'s' if n != 1 else ''} as a table: paste it into Excel."))
    return view


def _row(view: PageTasks, key: str) -> pt.Row | None:
    return next((r for r in view.table.rows_all if r.key == key), None)


def _keeping(pane: TaskPane, view: PageTasks, change: Callable[[], object]) -> object:
    """Make a change that draws the task page again, and come back to where you were: the scroll, and the cell. What the
    change gave back."""
    bar = pane.verticalScrollBar()
    scroll, place = bar.value(), view.table.place()
    out = change()
    if pane.tasks_mode:
        pane.refresh_tasks()

    def back() -> None:
        bar.setValue(scroll)
        view.table.go_to(*place)
        if view.isVisible():
            view.table.setFocus()

    back()
    QTimer.singleShot(0, back)
    return out


def _edited(browse: BrowseWindow, pane: TaskPane, view: PageTasks, key: str, what: str, value) -> None:
    row = _row(view, key)
    if row is None:
        return
    if row.made:
        _edit_task(browse, pane, view, row, what, value)
        return
    block = pane.notes.document().findBlockByNumber(int(key))
    if not tile_edit.to_make(block):
        return
    if what == "name":  # its tile's words (release 5.245's tile): one step of the page's undo, saved as typing is
        name = " ".join(str(value).split())
        if name:
            place = view.table.place()
            rewrite_block(pane.notes, block, pt.words_edit(block.text(), name))
            pane.refresh_tasks()
            view.table.go_to(*place)
            view.table.setFocus()
        return
    if what in ("who", "due", "today") and value:  # nothing to set makes nothing
        _make_then(browse, pane, view, row, block, what, value)


def waits(notes: NotesEdit, block) -> bool:
    """Whether a tile to make is under one whose task isn't made yet, so it can't be made before that one (release 5.245's
    ``tile_edit.pending``: its parent's task doesn't exist yet)."""
    state = block.userState()
    block.setUserState(tile_edit.TOUCHED)
    try:
        return not any(x.block == block for x in tile_edit.pending(notes))
    finally:
        block.setUserState(state)


def make_now(browse: BrowseWindow, pane: TaskPane, block) -> str:
    """A tile to make's task made now, by release 5.245's making (``NotesEdit.make_tile_now``): its message, with Undo,
    says so. Its task, or "" when it isn't made, the message saying why."""
    name = tile_edit.name_of(block)
    if waits(pane.notes, block):
        browse.say(f"{name} is under a tile that isn't made yet: make that one first.", error=True)
        return ""
    return pane.notes.make_tile_now(block)


def _make_then(browse: BrowseWindow, pane: TaskPane, view: PageTasks, row: pt.Row, block, what: str, value) -> None:
    """A row to make's Who, Due or Today: its task made first, then the change made to it, as a made row's is. The message
    says both, and its Undo is the making's, taking the task back (its Today item off first)."""
    task_id = make_now(browse, pane, block)
    if not task_id:
        return
    undo = browse._undo  # the making's, when it had no problems
    made = pt.Row(row.key, True, task_id, row.name, row.level, order=row.order)
    out = _edit_task(browse, pane, view, made, what, value)
    m = browse.model()
    done = (any(a.subject == task_id for a in m.today_items()) if what == "today" else out is not None)
    if not done or undo is None:
        return
    words = ("for " + ", ".join(n for _pid, n in value) if what == "who" else f"due {shown_iso(value, browse.today())}" if what == "due"
             else "on Today")
    if what == "today":
        first = undo

        def undo() -> None:  # its Today item closed first, so the making's Undo can take the task back
            item = next((a for a in browse.model().today_items() if a.subject == task_id), None)
            if item is not None:
                browse.close_today_item(item.id, "Removed")
            first()

    browse.say_undo(f"{m.task(task_id).title} is now a task, {words}", undo)


def _edit_task(browse: BrowseWindow, pane: TaskPane, view: PageTasks, row: pt.Row, what: str, value) -> object:
    """A made row's edit, made as the browse window makes it elsewhere: one change in the task's history. Its outcome, or
    None when it wasn't made (the message says why; Today's box gives None either way)."""
    ctx, task_id = browse.ctx, row.task_id
    if what == "today":
        if value:
            return _keeping(pane, view, lambda: browse.add_to_today(task_id))
        item = next((a for a in browse.model().today_items() if a.subject == task_id), None)
        return _keeping(pane, view, lambda: browse.close_today_item(item.id, "Removed")) if item is not None else None
    if what == "name":
        fields = {"title": value}
    elif what == "due":
        fields = {"due": value or None}
    elif what == "who":
        return _keeping(pane, view, lambda: browse._do(lambda: edits.edit_task(
            browse.conn, ctx.data_root, ctx.fs, ctx.settings, task_id, browse._now(), browse.model(),
            assignees=[Who(pid, name) for pid, name in value])))
    else:
        return None
    return _keeping(pane, view, lambda: browse._do(lambda: edits.change_task(
        browse.conn, ctx.data_root, ctx.fs, ctx.settings, task_id, browse._now(), browse.model(), **fields)))


def _state(browse: BrowseWindow, pane: TaskPane, view: PageTasks, key: str, at: QPoint) -> None:
    """The circle's state menu on a made row, as the tile's on the page; a row to make's circle offers Make it now and its
    line."""
    row = _row(view, key)
    if row is None:
        return
    if not row.made:
        _menu(browse, pane, view, key, at)
        return
    bar = pane.verticalScrollBar()
    scroll, place = bar.value(), view.table.place()

    def after() -> None:
        pane.notes.refresh_tiles()
        if pane.tasks_mode:
            pane.refresh_tasks()
        bar.setValue(scroll)
        view.table.go_to(*place)
        QTimer.singleShot(0, lambda: bar.setValue(scroll))

    browse.popup_state_menu(row.task_id, at, after=after)


def _menu(browse: BrowseWindow, pane: TaskPane, view: PageTasks, key: str, at: QPoint) -> None:
    """A made row's right-click menu is its tile's (decision 573); a row to make's makes it now, or shows its line."""
    row = _row(view, key)
    if row is None:
        return
    if row.made:
        menu = tile_ui.tile_menu(browse, row.task_id, pane, after=lambda: (pane.notes.refresh_tiles(), pane.refresh_tasks()))
    else:  # a tile to make (release 5.245's): made now by its making, with its message and Undo; or its line
        menu = QMenu(pane)
        block = pane.notes.document().findBlockByNumber(int(key))
        menu.addAction("Make it now", lambda: _keeping(pane, view, lambda: make_now(browse, pane, block)))
        menu.addAction("Show its line on the page", lambda: show_line(pane, int(key)))
    if menu is None:
        return
    try:
        browse.run_menu(menu, at)
    finally:
        menu.deleteLater()


def show_line(pane: TaskPane, number: int) -> None:
    """This page, with the caret at a line's start, in view."""
    pane.mode_buttons["page"].click()
    block = pane.notes.document().findBlockByNumber(number)
    if block.isValid():
        pane.notes.go_to_block(block)
        pane.notes.setFocus()
        pane.scroll_to_caret()


def _open(browse: BrowseWindow, view: PageTasks, key: str) -> None:
    row = _row(view, key)
    if row is not None and row.made:
        tile_ui.open_task(browse, row.task_id)

