"""The work window's Files page (release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``, release B,
decisions 1318 to 1321 and 1323): every file of what's gathered for the task picked, one line each, in a table.

- **The top row:** Filter files (as you type, over the name, the description, the task it's on and a link's address),
  the kind chips (All, then each kind present with its count, one picked at a time), the Group menu (Type, Subtask, Month
  or None) and the Sort menu (Newest, Last opened or Name). Both menus' picks are kept for every work window (``work_files_view``).
- **The table** (``FilesTree``, a ``tree_view.RowTree`` with its header shown): Name (the type's mark, a ring round a link
  to a file, the name, "2 older" in grey when versions are folded, then ↑ or ↳ for a task above or under), Description (the
  owner's words in grey, the first column to go when the room runs out), Last opened and Added; Subtask and From from the
  header's right-click menu, kept with their widths (``work_files_columns``). A click on Name, Last opened or Added sorts
  by it, and the menu follows.
- **Groups:** the task picked's pinned files first, then by type in the chips' order, newest first; a click on a head
  folds it while the window is open. A file's older versions fold under it: a click on "n older", Right or the chevron
  shows them, Left folds them again.
- **Keys:** Enter or a double-click opens a file (``opener``, as Find files' Open does; a link in the browser; a folder in
  File Explorer), keeping a use so Last opened fills; Ctrl+Enter shows it in File Explorer; Ctrl+Shift+C copies its path or
  a link's address; P pins or unpins it on the task picked; Space shows its card (``file_card``); V shows
  or hides the picture beside the table, in the work window.
- **The right-click menu:** Open, Show in File Explorer, Copy path (Copy link), Pin or Unpin, then ``file_menu.add_lines``'
  Rename…, Remove and Move.
- **A drag out** carries the file as a copy, as Resources' rows did (release 5.243, decision 1081), marked as the work
  window's own so its drop box ignores it.

The rows are ``docrepo.file_list``'s; the page draws them and acts on them for its ``owner`` (``FilesOwner``): the work
window's ``Workspace``, or since release 5.279 (file navigation's release E, decision 1360) Find files' Files tab, through
``task_view_files.FindOwner``. The work window's has the picture panel beside the table (release 5.330, ``picture_panel``: V, or
Preview at the top). For Find files it also draws a search's finds (``show``'s ``found``): one head, Found, with
its count, never folded, the best match first; Group and Sort hidden, and the header's sort clicks ignored, while it does.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from html import unescape
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QItemSelectionModel, QObject, QPoint, QRect, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLineEdit, QMenu, QPushButton, QSizePolicy,
                               QStyleOptionViewItem, QToolButton, QTreeWidgetItem, QVBoxLayout, QWidget)

from docrepo import captures, db, edits, file_edits, file_list, opener, pins, usage_count
from docrepo.file_list import FileRow
from docrepo.ui import file_drag, file_menu, tokens
from docrepo.ui.empty_state import FIRST, Empty
from docrepo.ui.icons import icon
from docrepo.ui.tree_view import HEAD_ROLE, KEY_ROLE, LINE_ROLE, MIN_TITLE, Line, RowTree


class FilesHost(Protocol):
    """What the owner's ``host`` does for the page: the status line, menus and file changes (``file_menu.of_work_host``)."""

    def say(self, text: str, error: bool = False) -> None: ...
    def run_menu(self, menu: QMenu, at) -> object: ...
    def do(self, change) -> None: ...
    def say_undo(self, text: str, undo) -> None: ...
    def top(self) -> QWidget: ...


class FilesOwner(Protocol):
    """What the page reads of its owner (release 5.279, decision 1360): the work window's ``Workspace`` has these, and Find
    files' ``task_view_files.FindOwner`` gives them for its task. ``picked`` or ``here`` is the task pins and uses are kept
    on; ``render`` draws the owner again after a pin or a use; ``scope_ids`` is the tasks a file's Move and Remove reach;
    ``_drag_key`` marks the page's drags as the owner's own.

    Find files' owner has four more, which the page asks for when they're there (``getattr``): ``pinned_where``, P's words
    for where a pin puts a file; ``start_file`` and ``reveal_file``, which open or show a file of its records its own way
    (its starter, a word after two seconds, a file not at its path marked missing) and say False for one it leaves to the
    page; and ``is_missing``, a file it found missing, which doesn't drag. The work window has none, and the page does its
    own."""

    browse: object
    host: FilesHost
    picked: str | None
    here: str

    def render(self) -> None: ...
    def isVisible(self) -> bool: ...  # noqa: N802 - Qt's name
    def scope_ids(self) -> list[str]: ...
    def _drag_key(self) -> str: ...


log = logging.getLogger(__name__)
#: A tag in a cell's HTML, taken out to measure its words
TAG = re.compile(r"<[^>]+>")

#: Starts a file in its own program (``opener.start``'s ``starter``); tests replace it.
STARTER: Callable[[str], None] | None = None
#: Whether a file is there (``opener.start``'s ``exists``); tests replace it.
EXISTS: Callable[[Path], bool] = Path.exists
#: App state: Group and Sort's picks, for every work window; the columns shown and their widths.
VIEW_KEY, COLUMNS_KEY = "work_files_view", "work_files_columns"
EMPTY = "No files yet. Drop one on the box at the right, or save one with a note."
NOTHING_FOUND = "No file here has those words. Esc clears the filter."
#: Find files' search with a kind chip that hides everything found (release 5.279).
NONE_OF_KIND = "None of the {n} found is under {kind}. All shows them."
#: The table's columns, in order, and their widths; Subtask and From are off until the header's menu turns them on.
COLUMNS = ("Name", "Description", "Subtask", "From", "Last opened", "Added")
WIDTHS = {"Description": 240, "Subtask": 160, "From": 150, "Last opened": 92, "Added": 72}
OPTIONAL = ("Subtask", "From")
#: The header's columns that sort, and the sort each picks.
SORT_OF = {"Name": "name", "Last opened": "opened", "Added": "newest"}
#: A group head's ``file_list.Group`` key, the one its fold is kept by.
GROUP_ROLE = Qt.ItemDataRole.UserRole + 40
#: Find files' search's one group (release 5.279): its head's key, and its words.
FOUND, FOUND_WORDS = "found", "Found"
#: A chip's words and the Group and Sort buttons' words.
GROUP_WORDS = {"type": "Type", "subtask": "Subtask", "month": "Month", "none": "None"}


def read_view(conn) -> tuple[str, str]:
    """Group and Sort as last picked in any work window (decision 1319): ("type", "newest") until one is."""
    try:
        kept = json.loads(db.get_state(conn, VIEW_KEY) or "{}")
    except ValueError:
        kept = {}
    group, sort = kept.get("group", "type"), kept.get("sort", "newest")
    return (group if group in file_list.GROUPS else "type"), (sort if sort in file_list.SORTS else "newest")


def read_columns(conn) -> tuple[set[str], dict[str, int]]:
    """The optional columns turned on, and each column's width, as last left (decision 1318)."""
    try:
        kept = json.loads(db.get_state(conn, COLUMNS_KEY) or "{}")
    except ValueError:
        kept = {}
    on = {c for c in kept.get("on", []) if c in OPTIONAL}
    widths = dict(WIDTHS)
    for name, w in (kept.get("widths") or {}).items():
        if name in WIDTHS and isinstance(w, int) and 40 <= w <= 800:
            widths[name] = w
    return on, widths


def shown(item: QTreeWidgetItem) -> bool:
    """Whether a row can be seen: not hidden, and under no folded head or version."""
    parent = item.parent()
    while parent is not None and parent.isExpanded():
        parent = parent.parent()
    return parent is None and not item.isHidden()


def first_row(tree: RowTree) -> QTreeWidgetItem | None:
    """The first row shown that isn't a group's head: under no folded head, since making a row current opens its group."""
    return next((i for i in tree.items() if i.data(0, KEY_ROLE) is not None and i.data(0, HEAD_ROLE) is None and shown(i)), None)


def filter_box(words: str, name: str = "wsFilter") -> QLineEdit:
    """A page's filter box (decision 1317): each page has its own, in place of Resources' search box."""
    box = QLineEdit(objectName=name)
    box.setPlaceholderText(words)
    box.setClearButtonEnabled(True)
    box.setAccessibleName(words)
    box.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
    box.setFixedWidth(tokens.SIZE["filter_box"])
    return box


def menu_button(words: str, tip: str) -> QPushButton:
    """The Group and Sort menus' buttons: quiet, their chevron the style sheet's (A's grey controls, decision 1319)."""
    b = QPushButton(words, objectName="subtle")
    b.setProperty("menu", True)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    return b


class _Done(QObject):
    done = Signal(object)


class _Open(QRunnable):
    """A linked file started off the window's thread: on a LAN drive, finding it can take seconds."""

    def __init__(self, work: Callable[[], str | None]) -> None:
        super().__init__()
        self.work, self.signals = work, _Done()

    def run(self) -> None:
        try:
            result = self.work()
        except Exception as e:  # noqa: BLE001 - brought back to the window, which says so
            result = f"It couldn't be opened ({type(e).__name__})."
        self.signals.done.emit(result)


# ---- the kind chips (decision 1319) ----
class KindChips(QWidget):
    """All, then each kind present with its count, in ``file_list.KIND_ORDER``; one picked at a time, All clearing it.
    Chips that don't fit go on a More chip's menu. ``picked`` sends the kind ("" for All)."""

    picked = Signal(str)

    def __init__(self) -> None:
        super().__init__(objectName="kindChips")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.chips: dict[str, QToolButton] = {}
        self.kinds: list[tuple[str, int]] = []
        self.kind = ""
        self.more = QToolButton(objectName="kindChip")
        self.more.setProperty("more", True)  # the chip with a menu: the icons' chevron after its words
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.more.setMenu(QMenu(self.more))
        self.more.hide()

    def show_kinds(self, kinds: list[tuple[str, int]], kind: str) -> None:
        self.kinds, self.kind = kinds, kind
        lay = self.layout()
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None and w is not self.more:
                w.hide()  # gone at once: it's deleted only once Qt's back in its loop
                w.deleteLater()
        self.chips = {}
        for name, n in [("", 0), *kinds]:
            chip = QToolButton(objectName="kindChip")
            chip.setText(f"{name} {n}" if name else "All")
            chip.setCheckable(True)
            chip.setChecked(name == kind)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.setToolTip(f"Only {name}" if name else "Every kind")
            chip.clicked.connect(lambda _on=False, k=name: self._pick(k))
            self.chips[name] = chip
            lay.addWidget(chip)
        lay.addWidget(self.more)
        lay.addStretch()
        self._fit()

    def _pick(self, kind: str) -> None:
        kind = "" if kind == self.kind else kind  # a chip picked again clears it, as All does
        for name, chip in self.chips.items():
            chip.setChecked(name == kind)
        self.kind = kind
        QTimer.singleShot(0, self, self._fit)  # More shows a kind picked from its menu; not while its action is running
        self.picked.emit(kind)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """The chips that fit, in order; the rest on More's menu, the one picked among them shown on More."""
        room, used, hidden = self.width(), 0, []
        more_w = self.more.sizeHint().width() + 4
        names = list(self.chips)
        for i, name in enumerate(names):
            chip = self.chips[name]
            w = chip.sizeHint().width() + 4
            last = i == len(names) - 1
            fits = used + w + (0 if last else more_w) <= room or name == ""
            if hidden or not fits:
                hidden.append(name)
                chip.hide()
            else:
                chip.show()
                used += w
        menu = self.more.menu()
        menu.clear()
        for name in hidden:
            n = dict(self.kinds).get(name, 0)
            a = menu.addAction(f"{name} {n}", lambda k=name: self._pick(k))
            a.setCheckable(True)
            a.setChecked(name == self.kind)
        self.more.setVisible(bool(hidden))
        self.more.setText(self.kind if self.kind in hidden else f"{len(hidden)} more")  # its chevron the style sheet's
        self.more.setCheckable(True)
        self.more.setChecked(self.kind in hidden)


# ---- the table ----
class FilesTree(RowTree):
    """Files' table: a ``RowTree`` with its header shown, one line a file, under its group's head; a file's older versions
    a step in under it. Its optional columns are on only when the header's menu turned them on."""

    sort_picked = Signal(str)

    def __init__(self, page: FilesPage) -> None:
        self.page = page
        self.on_columns: set[str] = set()
        self.widths = dict(WIDTHS)
        super().__init__()
        self.setObjectName("rowTree")
        self.set_density(tokens.LIST_ROW)
        self.setHeaderHidden(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(False)
        self._press: tuple[QPoint, QTreeWidgetItem] | None = None
        self._sizing = False  # while the table sizes its own columns, a width isn't the owner's to keep
        self._dragged = False
        header = self.header()
        header.setSectionsClickable(True)
        header.setHighlightSections(False)
        header.sectionClicked.connect(self._header_clicked)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(lambda at: self.header_menu().exec(header.mapToGlobal(at)))
        header.sectionResized.connect(self._resized)
        self._keep = QTimer(self, singleShot=True, interval=400, timeout=self._keep_columns)
        self.itemClicked.connect(self._clicked)
        self.itemExpanded.connect(lambda item: self._folds(item, True))
        self.itemCollapsed.connect(lambda item: self._folds(item, False))
        self.setup_columns()

    # ---- the columns ----
    def setup_columns(self) -> None:
        self.set_columns(list(COLUMNS), [0] + [self.widths[c] for c in COLUMNS[1:]])

    def column_of(self, name: str) -> int:
        return COLUMNS.index(name)

    def _fit_columns(self) -> None:
        """As a list's columns go in a narrow list, Description first (decision 1318), but only those turned on."""
        if len(self._widths) != len(COLUMNS):  # RowTree's own columns, before ours are set
            super()._fit_columns()
            return
        wanted = [i for i in range(1, len(COLUMNS)) if COLUMNS[i] not in OPTIONAL or COLUMNS[i] in self.on_columns]
        shown = list(wanted)
        while shown and self.viewport().width() - sum(self._widths[i] for i in shown) < MIN_TITLE:
            shown.pop(0)
        self._sizing = True
        try:
            for i in range(1, len(COLUMNS)):
                if self.isColumnHidden(i) == (i in shown):
                    self.setColumnHidden(i, i not in shown)
                    if i in shown:
                        self.setColumnWidth(i, self._widths[i])
        finally:
            self._sizing = False

    def _size_columns(self) -> None:
        self._sizing = True
        try:
            super()._size_columns()
        finally:
            self._sizing = False

    def _cell_width(self, html: str, option: QStyleOptionViewItem) -> int:
        """A cell's words in one font, a colour's span at most (``cells_of``): measured by the font, as fast as a
        table of a few hundred files needs, the same width as laid out (its 2 px margins each side)."""
        return QFontMetrics(option.font).horizontalAdvance(unescape(TAG.sub("", html))) + 4

    def _resized(self, column: int, _old: int, new: int) -> None:
        """A column dragged wider or narrower: kept (decision 1318), once the drag settles."""
        if self.is_building or self._sizing or column == 0 or self.isColumnHidden(column) or new <= 0:
            return
        name = COLUMNS[column]
        if self.widths.get(name) != new:
            self.widths[name] = new
            if column < len(self._widths):
                self._widths[column] = new
            self._keep.start()

    def _keep_columns(self) -> None:
        try:
            # the browse window's keep_state: app_state only, so the shared Model isn't read again (release 5.279)
            self.page.owner.browse.ctx.keep_state(COLUMNS_KEY, json.dumps({"on": sorted(self.on_columns), "widths": self.widths}))
        except Exception as e:  # noqa: BLE001 - a choice that isn't kept never stops the table
            log.warning("Files' columns weren't kept: %s", type(e).__name__)

    def header_menu(self) -> QMenu:
        """The header's right-click menu: Subtask and From, each on or off."""
        menu = QMenu(self)
        for name, tip in (("Subtask", "The task each file is on"), ("From", "Where each file came from: a note, an email, a drop")):
            a = menu.addAction(name, lambda n=name: self.toggle_column(n))
            a.setCheckable(True)
            a.setChecked(name in self.on_columns)
            a.setToolTip(tip)
        menu.setToolTipsVisible(True)
        return menu

    def toggle_column(self, name: str) -> None:
        if name not in OPTIONAL:
            return
        self.on_columns ^= {name}
        self._fit_columns()
        self._keep_columns()

    def show_sort(self, sort: str) -> None:
        """The header says which column sorts, with ↓ after its name."""
        for i, name in enumerate(COLUMNS):
            self.headerItem().setText(i, f"{name} ↓" if SORT_OF.get(name) == sort else name)

    def _header_clicked(self, column: int) -> None:
        sort = SORT_OF.get(COLUMNS[column]) if 0 <= column < len(COLUMNS) else None
        if sort and self.page.found is None:  # a search's finds are in its order, best match first (release 5.279)
            self.sort_picked.emit(sort)

    # ---- the rows ----
    def line_of(self, r: FileRow, older: bool = False) -> Line:
        icon_name, colour = file_list.mark_of(r)
        muted = (f"{len(r.older)} older",) if r.older and not older else ()
        hint_tip = (f"On {r.whose}, {'above' if r.arrow == '↑' else 'under'} the task picked" if r.arrow and r.whose else "")
        return Line(r.name, icon=icon_name, icon_colour=colour, icon_tip=file_list.type_words(r), muted=muted,
                    hint="" if older else r.arrow, hint_tip=hint_tip, dim=older, ring=r.ring)

    def cells_of(self, r: FileRow) -> list:
        from docrepo.detail import esc

        today = self.page.today()
        words = r.description or r.second
        return [self.line_of(r), f'<span class="faint">{esc(words)}</span>' if words else "", esc(r.whose),
                f'<span class="faint">{esc(r.came)}</span>' if r.came else "", esc(file_list.opened_words(r.opened, today)),
                esc(file_list.day_words(r.added, today))]

    def add_file(self, parent: QTreeWidgetItem | None, r: FileRow) -> QTreeWidgetItem:
        item = self.add_row(parent, ("file", r.key), self.cells_of(r), tip="")
        for o in r.older:
            child = self.add_row(item, ("file", o.key), self.cells_of(o))
            child.setData(0, LINE_ROLE, self.line_of(o, older=True))
        return item

    def carded(self, index) -> bool:
        """A file's row has its card in its tooltip's place (decision 1326), with the card switch on."""
        if self.task_cards is None or not index.isValid():
            return False
        key = index.siblingAtColumn(0).data(KEY_ROLE)
        return isinstance(key, tuple) and len(key) == 2 and key[0] == "file" and self.task_cards.on()

    def row_of(self, item: QTreeWidgetItem | None) -> FileRow | None:
        key = item.data(0, KEY_ROLE) if item is not None else None
        if not (isinstance(key, tuple) and len(key) == 2 and key[0] == "file"):
            return None
        return file_list.find(self.page.rows, key[1])

    def older_spot(self, item: QTreeWidgetItem, pos: QPoint) -> bool:
        """Whether ``pos`` is on a row's "n older"."""
        line = item.data(0, LINE_ROLE)
        if not isinstance(line, Line) or not line.muted:
            return False
        index = self.indexFromItem(item, 0)
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        option.font = self.font()
        rect = self.visualRect(index)
        cell = QRect(rect.left() + self.cell_pad, rect.top(), rect.width() - self.cell_pad - 3, rect.height())
        _first, _two, _ticks, _icon, parts, _marks = self.itemDelegate()._layout(line, cell, option, index)
        return any(part == "muted" and box.adjusted(-2, 0, 2, 0).contains(pos) for part, _t, box in parts)

    @staticmethod
    def is_found_head(item: QTreeWidgetItem | None) -> bool:
        """Find files' Found head (release 5.279): never folded."""
        return item is not None and item.data(0, HEAD_ROLE) is not None and item.data(0, GROUP_ROLE) == FOUND

    def _clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        """A click on a group's head folds it, or unfolds it (decision 1320); Found's stays open."""
        if item.data(0, HEAD_ROLE) is not None and not self.is_found_head(item):
            item.setExpanded(not item.isExpanded())

    def _folds(self, item: QTreeWidgetItem, opened: bool) -> None:
        if self.is_building:
            return
        head = item.data(0, HEAD_ROLE)
        if head is not None:
            if self.is_found_head(item):
                if not opened:
                    item.setExpanded(True)
                return
            group = item.data(0, GROUP_ROLE) or head.name
            (self.page.folded.discard if opened else self.page.folded.add)(group)
            return
        r = self.row_of(item)
        if r is not None:
            (self.page.unfolded.add if opened else self.page.unfolded.discard)(r.key)
            if opened:
                usage_count.step("file.versions")  # release 5.322
            else:
                self.page.found_open.discard(r.key)

    # ---- the mouse ----
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._press, self._dragged = None, False
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if event.button() == Qt.MouseButton.LeftButton and item is not None:
            if self.older_spot(item, pos):  # "n older": its versions shown, or folded again (decision 1321)
                event.accept()
                self.setCurrentItem(item)
                item.setExpanded(not item.isExpanded())
                return
            if self.row_of(item) is not None:
                self._press = (pos, item)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            at, item = self._press
            if (event.position().toPoint() - at).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                mime = self.page.drag_mime(self.row_of(item))
                if mime is not None:
                    self._dragged = True
                    event.accept()
                    file_drag.start(self, mime)
                    self.setState(QAbstractItemView.State.NoState)
                    self.stopAutoScroll()
                    return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._press = None
        if self._dragged:
            self._dragged = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        item = self.itemAt(event.position().toPoint())
        r = self.row_of(item)
        if r is not None and not self.older_spot(item, event.position().toPoint()):
            event.accept()
            self.page.open_row(r)
            return
        super().mouseDoubleClickEvent(event)

    def row_menu(self, item: QTreeWidgetItem | None) -> QMenu | None:
        r = self.row_of(item)
        return self.page.row_menu(r) if r is not None else None

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """A file's menu, run by the work window (its one place menus are shown, which tests replace)."""
        at = self.viewport().mapFromGlobal(event.globalPos())
        item = self.itemAt(at) if event.reason() == event.Reason.Mouse else self.currentItem()
        menu = self.row_menu(item)
        if menu is None:
            event.ignore()
            return
        event.accept()
        try:
            self.page.owner.host.run_menu(menu, event.globalPos())
        finally:
            menu.deleteLater()

    # ---- the keys ----
    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        key = event.key()
        ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
        item = self.currentItem()
        r = self.row_of(item)
        if item is not None and item.data(0, HEAD_ROLE) is not None and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            event.accept()
            if not self.is_found_head(item):
                item.setExpanded(not item.isExpanded())
            return
        if r is not None:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and mods == Qt.KeyboardModifier.NoModifier:
                event.accept()
                self.page.open_row(r)
                return
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and mods == ctrl:
                event.accept()
                self.page.show_row(r)
                return
            if key == Qt.Key.Key_C and mods == ctrl | shift:
                event.accept()
                self.page.copy_row(r)
                return
            if key == Qt.Key.Key_P and mods == Qt.KeyboardModifier.NoModifier:
                event.accept()
                self.page.pin_row(r)
                return
            if key == Qt.Key.Key_V and mods == Qt.KeyboardModifier.NoModifier and self.page.preview is not None:
                event.accept()
                usage_count.step("file.preview")
                if not item.isSelected():  # the keyboard's place when nothing was picked yet: picked now, to be shown
                    self.setCurrentItem(item)
                self.page.preview.toggle()
                return
            if key == Qt.Key.Key_Space and mods == Qt.KeyboardModifier.NoModifier:
                event.accept()
                self.page.card_now(item)
                return
        super().keyPressEvent(event)


# ---- the page ----
class FilesPage(QWidget):
    """Files (decisions 1318 to 1321 and 1323) for its ``owner`` (``FilesOwner``), the work window's ``Workspace`` or Find
    files' Files tab: ``show`` draws the rows ``file_list.rows`` gathered, keeping the filter, the chip, the folds and the
    row chosen."""

    def __init__(self, owner: FilesOwner) -> None:
        super().__init__(objectName="wsFiles")
        self.owner = owner
        self.rows: list[FileRow] = []
        self.pages = None
        self.kind = ""
        #: Find files' search (release 5.279): the rows found, in its order, or None; those shown with their versions open.
        self.found: list[FileRow] | None = None
        self.found_open: set[str] = set()
        self._found_before: set[str] = set()  # the rows opened by the search last drawn
        #: Whether the first row, when none was chosen, is chosen outright (Find files, whose preview follows it) rather than
        #: only made the keyboard's place (the work window).
        self.choose_first = False
        #: The words under the chips when nothing has the words typed: Find files gives its own (release 5.279).
        self.nothing_found = NOTHING_FOUND
        self.group, self.sort = read_view(self.conn)
        #: Group heads folded, and files whose older versions show, while the window is open (decisions 1320 and 1321).
        self.folded: set[str] = set()
        self.unfolded: set[str] = set()
        self.cards = None  # the window's ``file_card.FileCards``, given by the owner
        # The window drawn again after a use (Last opened, At hand's Opened lately): its own timer, so nothing's drawn once
        # the page is gone, nor while its window is closed.
        self._redraw = QTimer(self, singleShot=True, interval=0, timeout=self._redraw_now)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 8, 0)
        lay.setSpacing(8)
        self.top = top = QHBoxLayout()
        top.setSpacing(8)
        #: The picture beside the table (release 5.330), which the work window adds (``picture_panel.attach``); None in Find files.
        self.preview = None
        self.filter = filter_box("Filter files")
        self.filter.textChanged.connect(lambda _t: self.draw())
        self.chips = KindChips()
        self.chips.picked.connect(self._kind)
        self.group_button = menu_button("", "Group the files: by type, by subtask, by month, or not at all")
        self.group_button.setMenu(QMenu(self.group_button))
        self.group_button.menu().aboutToShow.connect(self._fill_group)
        self.sort_button = menu_button("", "Sort the files: newest first, last opened first, or by name")
        self.sort_button.setMenu(QMenu(self.sort_button))
        self.sort_button.menu().aboutToShow.connect(self._fill_sort)
        top.addWidget(self.filter)
        top.addWidget(self.chips, 1)
        top.addWidget(self.group_button)
        top.addWidget(self.sort_button)
        lay.addLayout(top)
        self.tree = FilesTree(self)
        on, widths = read_columns(self.conn)
        self.tree.on_columns, self.tree.widths = on, widths
        self.tree.setup_columns()
        self.tree.sort_picked.connect(self.set_sort)
        lay.addWidget(self.tree, 1)
        self._say_view()

    # ---- what it reads ----
    @property
    def conn(self):
        return self.owner.browse.conn

    def model(self):
        return self.owner.browse.model()

    def today(self):
        return self.owner.browse.today()

    def say(self, text: str, error: bool = False) -> None:
        self.owner.host.say(text, error=error)

    # ---- drawing ----
    def show(self, rows: list[FileRow], pages, found: list[FileRow] | None = None, opened: set[str] | None = None,  # noqa: A003
             keep: bool = True) -> None:
        """The rows gathered for the task picked, drawn again, keeping what's chosen (a page's rows shown, not
        QWidget.show). Find files (release 5.279) gives a search's ``found`` rows, in its order, and ``opened``, the rows
        shown with their versions open; ``keep`` False draws them afresh, the first row chosen and the table at its top."""
        self.rows, self.pages = rows, pages
        opened = set(opened or ())
        if found is None or self.found is None or not keep:
            self.found_open = set(opened)
        else:  # the second tier's finds: only rows newly found open, so one folded by Left stays folded
            self.found_open |= opened - self._found_before
        self._found_before = opened
        self.found = found
        # While searching the chips count what's found, as Find files' tab does; a chip picked stays, at 0 when nothing
        # found is under it, so it can be unpicked (release 5.279).
        kinds = file_list.kinds(rows if found is None else found)
        if self.kind and self.kind not in dict(kinds):
            if found is None:
                self.kind = ""
            else:
                order = file_list.KIND_ORDER
                kinds = sorted([*kinds, (self.kind, 0)], key=lambda k: order.index(k[0]) if k[0] in order else len(order))
        self.chips.show_kinds(kinds, self.kind)
        self.draw(keep)

    def groups(self) -> list[file_list.Group]:
        """What's drawn: Find files' finds under Found, narrowed by the chip picked; else Group and Sort's groups."""
        if self.found is not None:
            rows = [r for r in self.found if not self.kind or r.chip == self.kind]
            return [file_list.Group(FOUND, FOUND_WORDS, rows)] if rows else []
        return file_list.grouped(self.rows, self.group, self.sort, self.kind, self.filter.text())

    def draw(self, keep: bool = True) -> None:
        t = self.tree
        current = t.currentItem()
        # a row in a folded group isn't chosen again: choosing it would open its group
        chosen = current.data(0, KEY_ROLE) if keep and current is not None and shown(current) else None
        y = t.verticalScrollBar().value() if keep else 0
        searching = self.found is not None
        for b in (self.group_button, self.sort_button):
            if b.isHidden() != searching:
                b.setVisible(not searching)
        groups = self.groups()
        t.begin()
        with t.building():
            for g in groups:
                head = t.add_head(None, g.name, str(len(g.rows)))
                head.setData(0, GROUP_ROLE, g.key)
                for r in g.rows:
                    item = t.add_file(head, r)
                    item.setExpanded(r.key in self.unfolded or (searching and r.key in self.found_open))
                head.setExpanded(searching or g.key not in self.folded)
        if not groups:
            if not self.rows:
                words = EMPTY
            elif searching and self.found and self.kind:  # Find files' finds, all under other chips
                words = NONE_OF_KIND.format(n=len(self.found), kind=self.kind)
            else:
                words = self.nothing_found
            t.show_state(Empty(FIRST, words), "file" if not self.rows else "search")
        t.end(chosen)
        current = t.currentItem()
        if current is None or t.row_of(current) is None:  # the keyboard starts on the first file, not a group's head
            first = first_row(t)
            if first is not None:
                if self.choose_first:
                    t.setCurrentItem(first)
                else:
                    t.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        t.show_sort("" if searching else self.sort)
        if self.preview is not None:
            self.preview.picked()
        QTimer.singleShot(0, t, lambda: t.verticalScrollBar().setValue(y))  # not once the table is gone

    def text(self) -> str:
        """What it shows, as words, for the tests."""
        out = []
        for item in self.tree.items():
            words = [item.text(0) or (item.data(0, LINE_ROLE).words() if item.data(0, LINE_ROLE) else "")]
            head = item.data(0, HEAD_ROLE)
            if head is not None:
                words = [f"{head.name} {head.count}"]
            out.append(" ".join(w for w in words if w))
        return "\n".join(out)

    # ---- the controls ----
    def _kind(self, kind: str) -> None:
        self.kind = kind
        self.draw()

    def set_group(self, group: str) -> None:
        if group in file_list.GROUPS and group != self.group:
            self.group = group
            self._keep_view()
            self.draw()

    def set_sort(self, sort: str) -> None:
        if sort in file_list.SORTS and sort != self.sort:
            self.sort = sort
            self._keep_view()
            self.draw()

    def _keep_view(self) -> None:
        self._say_view()
        try:
            # the browse window's keep_state: app_state only, so the shared Model isn't read again (release 5.279)
            self.owner.browse.ctx.keep_state(VIEW_KEY, json.dumps({"group": self.group, "sort": self.sort}))
        except Exception as e:  # noqa: BLE001 - a choice that isn't kept never stops the page
            log.warning("Files' Group and Sort weren't kept: %s", type(e).__name__)

    def _say_view(self) -> None:
        self.group_button.setText(f"Group: {GROUP_WORDS[self.group]}")
        self.sort_button.setText(file_list.SORTS[self.sort])

    def say_view(self) -> None:
        """Group and Sort's buttons say what's picked: Find files sets them from ``read_view`` before it draws (release 5.279),
        so a pick in a work window is read there too."""
        self._say_view()

    def _fill_group(self) -> None:
        menu = self.group_button.menu()
        menu.clear()
        for key, words in GROUP_WORDS.items():
            a = menu.addAction(words, lambda k=key: self.set_group(k))
            a.setCheckable(True)
            a.setChecked(key == self.group)

    def _fill_sort(self) -> None:
        menu = self.sort_button.menu()
        menu.clear()
        for key, words in file_list.SORTS.items():
            a = menu.addAction(words, lambda k=key: self.set_sort(k))
            a.setCheckable(True)
            a.setChecked(key == self.sort)

    # ---- acting on a file ----
    def _path_of(self, r: FileRow) -> Path | None:
        """Where a file is: a saved file's in its task's Files folder; else the document's own place (``edits.source_of``)."""
        root, m = self.owner.browse.ctx.data_root, self.model()
        if r.copy is not None:
            f = next((x for x in m.copies if x.id == r.copy), None)
            if f is not None:
                return root / "Tasks" / f.task / "Files" / ("_old versions" if f.old else "") / f.name
        if r.document and r.kind not in ("Link",):
            return edits.source_of(root, m, r.document)
        return None

    def paths_of(self, r: FileRow) -> list[Path]:
        """Where a file may be, the likeliest first, without asking any drive (release 5.330): the first that's there is the
        file, else the last. ``_path_of`` for a thread to finish."""
        held: list[Path] = []
        root, m = self.owner.browse.ctx.data_root, self.model()
        saved = r.copy is not None and any(x.id == r.copy for x in m.copies)
        last = self._path_of(r) if saved or not r.document or r.kind == "Link" else \
            captures.file_of(root, m, r.document, exists=lambda p: held.append(p))
        return [*held, last] if last is not None else held

    def _use(self, r: FileRow, action: str) -> None:
        """A use kept, so Last opened fills (decision 1318), on the task picked."""
        if not r.document:
            return
        b = self.owner.browse
        try:
            pins.record_use(self.conn, r.document, self.owner.picked or self.owner.here, action, b.ctx.now())
            r.opened = f"{b.ctx.now():%Y-%m-%d %H:%M:%S}"
        except Exception as e:  # noqa: BLE001 - a use that isn't kept never stops the action
            log.warning("a use of %s wasn't kept: %s", r.document, type(e).__name__)

    def open_row(self, r: FileRow) -> None:
        """Enter or a double-click: a file opens in its own program (on the allow-list), a link in the browser, a folder in
        File Explorer; an email's attachment and anything else is shown in File Explorer, saying why."""
        usage_count.file_act("open")  # release 5.322
        b = self.owner.browse
        if r.is_link:
            problem = opener.start_link(r.address, b.link_starter)
            if problem:
                self.say(problem, error=True)
                return
            self._use(r, "open")
            self.say(f"Opened {r.name} in your browser.")
            self._redraw_soon()
            return
        path = self._path_of(r)
        if path is None:
            self.say(f"{r.name} isn't there any more.", error=True)
            return
        if r.kind == "Folder":
            self._reveal(r, path, f"Opened {r.name} in File Explorer.")
            return
        if r.kind == "Email attachment" and r.copy is None:
            self._reveal(r, path, "An email attachment kept in its capture's folder is shown in File Explorer, not opened from DocRepo.")
            return
        if not opener.openable(str(path)):
            ext = path.suffix.lower() or "no extension"
            self._reveal(r, path, f"DocRepo opens documents only, and a {ext} file isn't one, so it's shown in File Explorer.")
            return
        own = getattr(self.owner, "start_file", None)  # Find files opens a file of its records its own way (release 5.279)
        if own is not None and own(r, path):
            self._redraw_soon()
            return
        if r.copy is not None:  # in the data root: found at once
            problem = opener.start(str(path), STARTER, EXISTS)
            self._opened(r, problem)
            return
        job = _Open(lambda p=str(path), s=STARTER, e=EXISTS: opener.start(p, s, e))
        job.signals.done.connect(lambda problem, r=r, job=job: self._opened(r, problem, job))
        self._jobs = [*getattr(self, "_jobs", []), job]
        self._use(r, "open")
        QThreadPool.globalInstance().start(job)

    def _opened(self, r: FileRow, problem: str | None, job: _Open | None = None) -> None:
        self._jobs = [j for j in getattr(self, "_jobs", []) if j is not job]
        try:
            self.objectName()
        except RuntimeError:  # the window closed while a slow drive answered
            return
        if problem:
            self.say(problem, error=True)
            return
        if r.copy is not None:
            self._use(r, "open")
        self.say(f"Opened {r.name}.")
        self._redraw_soon()

    def show_row(self, r: FileRow) -> None:
        """Ctrl+Enter: the file in File Explorer. A web link has no place there: it's said so."""
        usage_count.file_act("show")
        if r.is_link:
            self.say(f"{r.name} is a link: Enter opens it in your browser, Ctrl+Shift+C copies it.")
            return
        path = self._path_of(r)
        if path is None:
            self.say(f"{r.name} isn't there any more.", error=True)
            return
        self._reveal(r, path, f"Showed {r.name} in File Explorer.")

    def _reveal(self, r: FileRow, path: Path, said: str) -> None:
        own = getattr(self.owner, "reveal_file", None)  # Find files shows a file of its records its own way (release 5.279)
        if own is not None and own(r, path, said):
            self._redraw_soon()
            return
        found = self.owner.browse.reveal(path)
        if found is False:
            self.say(f"{r.name} isn't at {opener.folder_of(str(path))} any more. File Explorer shows the nearest folder that's there.",
                     error=True)
            return
        self._use(r, "show")
        self.say(said)
        self._redraw_soon()

    def copy_row(self, r: FileRow) -> None:
        """Ctrl+Shift+C: its path, or a link's address, on the clipboard."""
        usage_count.file_act("copy")
        if r.is_link:
            QGuiApplication.clipboard().setText(r.address.strip())
            self._use(r, "copy_link")
            self.say(f"Copied the link to {r.name}.")
            return
        path = self._path_of(r)
        if path is None:
            self.say(f"{r.name} isn't there any more.", error=True)
            return
        QGuiApplication.clipboard().setText(opener.copy_text([str(path)]))
        self._use(r, "copy_path")
        self.say(f"Copied the path of {r.name}.")

    def pin_row(self, r: FileRow) -> None:
        """P: pinned on the task picked, first in the owner's places (Files and At hand in the work window); or unpinned."""
        usage_count.file_act("pin")
        picked = self.owner.picked or self.owner.here
        if not r.document:
            self.say("Only a file or a link DocRepo keeps can be pinned: this one is in a reference field or the notes.")
            return
        on = not r.pinned
        try:
            pins.set_pinned(self.conn, picked, r.document, on)
        except Exception as e:  # noqa: BLE001 - said, and nothing else changes
            self.say(f"{r.name} wasn't {'pinned' if on else 'unpinned'} ({type(e).__name__}).", error=True)
            return
        self.owner.browse.task_view_pins_changed(picked)
        title = self.model().task(picked).title if picked in self.model().tasks else ""
        where = getattr(self.owner, "pinned_where", "in Files and At hand")
        self.say(f"Pinned {r.name} on {title}: it's first {where}." if on else f"Unpinned {r.name}.")
        self.owner.render()

    def card_now(self, item: QTreeWidgetItem) -> None:
        """Space: the file's card at once, beside its row (decision 1326)."""
        from docrepo.ui.browse_cards import row_rect

        r = self.tree.row_of(item)
        if r is None or self.cards is None:
            return
        if self.cards.showing() and self.cards.key == r.key:
            self.cards.hide()
            return
        if not self.cards.show_now(lambda: row_rect(self.tree, item), r.key, self.tree):
            self.say("File cards are off: Settings' card switch turns them on.")

    def _redraw_soon(self) -> None:
        self._redraw.start()

    def _redraw_now(self) -> None:
        if self.owner.isVisible():
            self.owner.render()

    def drag_mime(self, r: FileRow | None):
        """What a file's row carries when it's dragged out (decision 1081), or None."""
        if r is None:
            return None
        missing = getattr(self.owner, "is_missing", None)  # Find files' file not at its path doesn't drag (release 5.279)
        if missing is not None and missing(r):
            return None
        b = self.owner.browse
        return file_drag.href_mime(b.model(), b.ctx.data_root, r.href, self.owner._drag_key())

    def row_menu(self, r: FileRow) -> QMenu:
        """A file's right-click menu (decision 1318): Open, Show in File Explorer, Copy path (Copy link), Pin or Unpin, then
        Rename…, Remove and Move."""
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.addAction("Open", lambda: self.open_row(r)).setShortcut("Enter")
        if not r.is_link:
            menu.addAction("Show in File Explorer", lambda: self.show_row(r)).setShortcut("Ctrl+Enter")
        menu.addAction("Copy link" if r.is_link else "Copy path", lambda: self.copy_row(r)).setShortcut("Ctrl+Shift+C")
        if r.document:
            menu.addAction("Unpin" if r.pinned else "Pin", lambda: self.pin_row(r)).setShortcut("P")
        m = self.model()
        scope = [x for x in self.owner.scope_ids() if x in m.tasks]
        targets = file_edits.targets_for_href(m, r.href, scope) if r.href else []
        if targets:
            menu.addSeparator()
            file_menu.add_lines(menu, self.owner.browse, file_menu.of_work_host(self.owner.host), targets, self.owner.here)
        return menu

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Esc in the filter clears it (decision 679); with nothing in it, Esc goes on to the window, which closes."""
        if event.key() == Qt.Key.Key_Escape and self.filter.text():
            event.accept()
            self.filter.clear()
            return
        super().keyPressEvent(event)


__all__ = ["COLUMNS", "COLUMNS_KEY", "EMPTY", "FOUND", "FilesHost", "FilesOwner", "FilesPage", "FilesTree", "KindChips", "VIEW_KEY",
           "filter_box", "menu_button", "read_columns", "read_view"]
