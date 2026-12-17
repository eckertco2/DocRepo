"""The work window's Emails page (release 5.277, the design workspace's ``docs/mods/file-navigation-plan.md``, release C,
decisions 1327 to 1332): the conversations of what's gathered for the task picked, and the one opened as a tree, read in a
pane beside it.

- **The left pane** (a splitter's left side, 410 px to start, its width kept for every work window: ``work_emails_width``):
  Filter emails and the order menu (Your turn first or Newest first, kept as ``work_emails_order``; Newest first, saying
  why, with no owner named in Settings), then the conversations, two lines each: the subject (semibold when it's the
  owner's turn, after the accent's dot) and its newest day; who, its counts of emails and files, its branches when it
  forks, and "your turn on Lee's". A painted list (``EmailList``, as ``result_list.ResultList`` is): one model holds the
  conversation rows and, under the one opened, its tree's rows (``email_threads``): the rails and the dot in its branch's
  colour, at its level's indent, then the sender, the first words in grey and the time. A gap's row (1330) has a dashed
  rail and "1 email not here, about 15:20".
- **Opening one:** a click or Enter on a conversation opens its tree under its row and closes any other, choosing the
  newest email of a branch where it's the owner's turn, else the newest. A ``conv:`` link anywhere in the work window opens
  it here with its newest email chosen (``open_conversation``, 1327); Alt+Left goes back.
- **The right pane** reads the email chosen through ``Pages.email_block``, as a conversation's page draws it, with the line
  of what it answers over its words; its foot says the keys, then Open in Outlook · Reply all · Open capture. A gap's says
  DocRepo doesn't hold it, with Find in Outlook, which opens the email that answers it.
- **Keys** (1332): Up and Down to the email (or conversation) above or below, never a gap; Left to the email it answers,
  and from the first back to its conversation's row, closing it; Right to its first answer, or a conversation's row opened;
  [ and ] to the first email of the branch before or after; Enter Open in Outlook, or a conversation opened.

Every link is the owner's (``Workspace.on_link``) but Open in Outlook, Reply all, Find in Outlook and Show the quoted
emails, which are the page's own.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListView, QMenu, QSplitter, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget)

from docrepo import db, email_threads as et
from docrepo import email_conversations as ec
from docrepo import workspace as ws
from docrepo.dates import short, to_date
from docrepo.detail import PageState, esc
from docrepo.ui import tokens
from docrepo.ui.icons import tinted
from docrepo.ui.page_view import PageView
from docrepo.ui.style import page_css
from docrepo.ui.work_files import filter_box, menu_button
from docrepo.ui.work_pages import quiet_links

if TYPE_CHECKING:
    from docrepo.ui.workspace import Workspace

log = logging.getLogger(__name__)

#: App state: the order picked (1331) and the list's width (1328), for every work window.
ORDER_KEY, WIDTH_KEY = "work_emails_order", "work_emails_width"
EMPTY = "No emails on this task yet.\nNew T-mail sends one whose replies come back here."
NOTHING_FOUND = "No conversation here has those words.\nEsc clears the filter."
#: The pane's foot (1332), as board 11 says the keys.
KEYS_WORDS = ("↑ ↓ through the tree · ← to what it answers · → to its first answer · [ ] to the other branch · "
              "Alt+Left back to where you were")
NO_OWNER = "Your turn first needs you named in Settings, under Me"
ROW_ROLE = Qt.ItemDataRole.UserRole + 1
#: A row's heights: a conversation's two lines, the empty notice's.
CONVERSATION_HEIGHT, EMPTY_HEIGHT = tokens.SIZE["row_two_line"], 110


def read_order(conn) -> str:
    """The order last picked in any work window (1331): Your turn first until another is."""
    kept = db.get_state(conn, ORDER_KEY) or ""
    return kept if kept in et.ORDERS else "turn"


def read_width(conn) -> int:
    """The list's width as last left (1328): 410 px until it's moved."""
    try:
        width = int(db.get_state(conn, WIDTH_KEY) or 0)
    except ValueError:
        width = 0
    return width if 240 <= width <= 1200 else tokens.SIZE["email_list"]


@dataclass
class Row:
    """One row of the list: a conversation ("conv"), one of its tree's rows ("email" or "gap", ``line`` in its thread),
    or the empty notice ("empty"). The words are made when it's drawn."""

    kind: str
    thread: et.Thread | None = None
    line: int = -1
    title: str = ""
    words: str = ""
    when: str = ""
    turn: bool = False
    opened: bool = False
    first: bool = False   # the first row of the opened conversation's ground
    last: bool = False    # its last

    @property
    def choosable(self) -> bool:
        """Up and Down stop on a conversation and an email, never a gap (1330) or the notice."""
        return self.kind in ("conv", "email")

    @property
    def tree_line(self) -> et.Line | None:
        return self.thread.lines[self.line] if self.thread is not None and self.line >= 0 else None

    def accessible(self) -> str:
        if self.kind == "conv":
            return ", ".join(x for x in (self.title, self.words, self.when, "open" if self.opened else "") if x)
        return ", ".join(x for x in (self.title, self.words, self.when) if x)


class EmailModel(QAbstractListModel):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Row] = []

    def set_rows(self, rows: list[Row]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802, B008 - Qt's name and Qt's own default
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == ROW_ROLE:
            return row
        if role == Qt.ItemDataRole.DisplayRole:
            return row.title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return row.accessible()
        if role == Qt.ItemDataRole.ToolTipRole and row.kind in ("conv", "email"):
            return f"{row.title}\n{row.words}"  # the words a narrow list cuts, whole
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid() or self.rows[index.row()].kind == "empty":
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


def _c(name: str) -> QColor:
    return QColor(tokens.colour(name))


class EmailDelegate(QStyledItemDelegate):
    """Paints the rows from the tokens (1328 and 1330)."""

    def __init__(self, view: EmailList) -> None:
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt's name
        row: Row = index.data(ROW_ROLE)
        h = {"conv": CONVERSATION_HEIGHT, "empty": EMPTY_HEIGHT}.get(row.kind, tokens.SIZE["email_tree_row"])
        return QSize(1, h)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index) -> None:
        row: Row = index.data(ROW_ROLE)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        if row.kind == "empty":
            self.paint_empty(p, rect, row)
        else:
            self.paint_ground(p, option, rect, row)
            if row.kind == "conv":
                self.paint_conversation(p, rect, row)
            else:
                self.paint_line(p, rect, row, bool(option.state & QStyle.StateFlag.State_Selected))
        p.restore()

    # ---- grounds ----
    def paint_ground(self, p: QPainter, option, rect: QRect, row: Row) -> None:
        """The opened conversation's faint ground (``now``) under its row and its tree's, rounded at its ends; a chosen row's
        accent tint and the hover grey, with the focus ring, as every painted list has them."""
        box = QRectF(rect.adjusted(6, 0, -6, 0))
        r = tokens.RADIUS_L
        if row.opened:
            p.save()
            p.setClipRect(box)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_c("now"))
            p.drawRoundedRect(box.adjusted(0, 0 if row.first else -2 * r, 0, 0 if row.last else 2 * r), r, r)
            p.restore()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        inner = box.adjusted(0, 1, 0, -1) if not row.opened else box.adjusted(4, 1, -4, -1)
        if selected or hovered and row.kind != "gap":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_c("selected" if selected else "hover"))
            p.drawRoundedRect(inner, tokens.RADIUS_S, tokens.RADIUS_S)
        if selected and self.view.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_c("accent"), 2))
            p.drawRoundedRect(inner.adjusted(1, 1, -1, -1), tokens.RADIUS_S - 1, tokens.RADIUS_S - 1)

    def ground_of(self, row: Row, selected: bool) -> QColor:
        return _c("selected") if selected else _c("now") if row.opened else _c("content")

    # ---- a conversation's row ----
    def paint_conversation(self, p: QPainter, rect: QRect, row: Row) -> None:
        """Two lines (1328): the accent's dot when it's the owner's turn, the chevron when it's open, the subject (semibold on
        the owner's turn) and its newest day; then who, the counts, its branches and whose turn, in grey."""
        body, bold, small = tokens.ui_font(tokens.BODY), tokens.ui_font(tokens.BODY, semibold=True), tokens.ui_font(tokens.CAPTION)
        left, right = rect.left() + 16, rect.right() - 16
        top = rect.top() + 7
        fm, sm = QFontMetrics(bold if row.turn else body), QFontMetrics(small)
        h1 = fm.height()
        x = left
        if row.turn:
            d = 7
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_c("accent"))
            p.drawEllipse(QRectF(x, top + (h1 - d) / 2, d, d))
            x += d + 6
        if row.opened:
            size = tokens.SIZE["icon_s"]
            p.drawPixmap(QPoint(x - 2, top + (h1 - size) // 2), tinted("chevron-down", tokens.colour("text2"), size, p.device().devicePixelRatioF()))
            x += size
        p.setFont(small)
        p.setPen(_c("text3"))
        day_w = sm.horizontalAdvance(row.when)
        p.drawText(QRect(right - day_w, top, day_w, h1), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, row.when)
        p.setFont(bold if row.turn else body)
        p.setPen(_c("text"))
        room = max(0, right - day_w - 10 - x)
        p.drawText(QRect(x, top, room, h1), Qt.AlignmentFlag.AlignVCenter, fm.elidedText(row.title, Qt.TextElideMode.ElideRight, room))
        p.setFont(small)
        p.setPen(_c("text3"))
        y2 = top + h1 + 2
        room = max(0, right - left)
        p.drawText(QRect(left, y2, room, sm.height()), Qt.AlignmentFlag.AlignVCenter, sm.elidedText(row.words, Qt.TextElideMode.ElideRight, room))

    # ---- a tree's row ----
    def paint_line(self, p: QPainter, rect: QRect, row: Row, selected: bool) -> None:
        """One email or gap of the opened conversation (1328 and 1330): at its level's indent, its rail joining the rows
        above and below in its chain and its dot, in its branch's colour; then the sender, the first words cut first, and
        the time. A gap's rail is dashed and its words grey."""
        x = row.tree_line
        if x is None:
            return
        col = rect.left() + 16 + x.level * tokens.SIZE["email_level"]
        rail = tokens.SIZE["email_rail"]
        cx, cy = col + rail / 2, rect.top() + rect.height() / 2
        lane = QColor(tokens.branch_colour(x.lane))
        pen = QPen(lane if x.kind == et.EMAIL else _c("text3"), tokens.SIZE["email_rail_width"])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        if x.kind == et.GAP:
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setColor(lane if x.lane >= 0 else _c("text3"))
        p.setPen(pen)
        if x.joins_up:
            p.drawLine(QPointF(cx, rect.top()), QPointF(cx, cy))
        if x.joins_down:
            p.drawLine(QPointF(cx, cy), QPointF(cx, rect.bottom() + 1))
        d = tokens.SIZE["email_dot"]
        if x.kind == et.EMAIL:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.ground_of(row, selected))
            p.drawEllipse(QPointF(cx, cy), d / 2 + 2, d / 2 + 2)  # a ring of the ground round the dot, as the mock has it
            p.setBrush(lane if x.lane >= 0 else _c("text"))
            p.drawEllipse(QPointF(cx, cy), d / 2, d / 2)
        else:
            p.setBrush(self.ground_of(row, selected))
            ring = QPen(_c("text3"), 1.5)
            ring.setStyle(Qt.PenStyle.DashLine)
            p.setPen(ring)
            p.drawEllipse(QPointF(cx, cy), d / 2 - 1, d / 2 - 1)
        left = int(col + rail + 6)
        right = rect.right() - 16
        small = tokens.ui_font(tokens.CAPTION)
        sm = QFontMetrics(small)
        if x.kind == et.GAP:
            italic = QFont(small)
            italic.setItalic(True)
            p.setFont(italic)
            p.setPen(_c("text3"))
            room = max(0, right - left)
            p.drawText(QRect(left, rect.top(), room, rect.height()), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(italic).elidedText(row.words, Qt.TextElideMode.ElideRight, room))
            return
        bold = tokens.ui_font(tokens.BODY, semibold=True)
        bm = QFontMetrics(bold)
        when_w = sm.horizontalAdvance(row.when)
        p.setFont(small)
        p.setPen(_c("text3"))
        p.drawText(QRect(right - when_w, rect.top(), when_w, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, row.when)
        room = max(0, right - when_w - 10 - left)
        name = bm.elidedText(row.title, Qt.TextElideMode.ElideRight, room)  # the sender is cut last: the words go first
        p.setFont(bold)
        p.setPen(_c("text"))
        name_w = bm.horizontalAdvance(name)
        p.drawText(QRect(left, rect.top(), name_w + 1, rect.height()), Qt.AlignmentFlag.AlignVCenter, name)
        rest = room - name_w - 6
        if rest > 24 and row.words:
            p.setFont(small)
            p.setPen(_c("text3"))
            p.drawText(QRect(left + name_w + 6, rect.top(), rest, rect.height()), Qt.AlignmentFlag.AlignVCenter,
                       sm.elidedText(row.words, Qt.TextElideMode.ElideRight, rest))

    def paint_empty(self, p: QPainter, rect: QRect, row: Row) -> None:
        title, _, rest = row.title.partition("\n")
        p.setFont(tokens.ui_font(tokens.BODY, semibold=True))
        p.setPen(_c("text"))
        p.drawText(rect.adjusted(16, 18, -16, -60), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, title)
        p.setFont(tokens.ui_font(tokens.CAPTION))
        p.setPen(_c("text2"))
        p.drawText(rect.adjusted(24, 46, -24, -8), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, rest)


class EmailList(QListView):
    """The conversations and the opened one's tree, painted (1328), with the tree's keys (1332). ``page`` acts on them."""

    def __init__(self, page: EmailsPage) -> None:
        super().__init__()
        self.page = page
        self.model_ = EmailModel()
        self.setModel(self.model_)
        self.delegate = EmailDelegate(self)
        self.setItemDelegate(self.delegate)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setObjectName("wsEmailList")
        self.setAccessibleName("Email conversations")
        self.selectionModel().currentChanged.connect(lambda cur, _old: page.chosen(cur.row() if cur.isValid() else -1))
        self._double = False  # a double-click's second release, which mustn't close what its first click opened

    @property
    def rows(self) -> list[Row]:
        return self.model_.rows

    def current(self) -> int:
        i = self.currentIndex()
        return i.row() if i.isValid() else -1

    def choose(self, row: int) -> None:
        if not 0 <= row < len(self.rows):
            return
        index = self.model_.index(row)
        self.setCurrentIndex(index)
        self.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if not self.page.key(event.key(), event.modifiers(), event.text()):
            before = self.current()
            super().keyPressEvent(event)  # Page Up and Down, Home, End: then off a gap, which keys don't choose (1330)
            now = self.current()
            if 0 <= now < len(self.rows) and not self.rows[now].choosable and now != before:
                self.page.step(1 if now > before else -1)

    def keyboardSearch(self, search: str) -> None:  # noqa: N802 - Qt's name
        """Typed letters don't jump between rows: the senders and "Emails not here" aren't what the owner types."""
        return

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        index = self.indexAt(event.position().toPoint())
        if self._double:
            self._double = False
            super().mouseReleaseEvent(event)
            return
        if index.isValid() and event.button() == Qt.MouseButton.LeftButton and self.rows[index.row()].kind == "conv":
            super().mouseReleaseEvent(event)
            self.page.toggle(index.row())
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        index = self.indexAt(event.position().toPoint())
        self._double = True
        if index.isValid() and self.rows[index.row()].kind in ("email", "gap"):
            self.page.act(index.row())
            return
        if index.isValid() and self.rows[index.row()].kind == "conv":
            return  # its click opened or closed it
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        index = self.indexAt(self.viewport().mapFromGlobal(event.globalPos())) if event.reason() == event.Reason.Mouse else self.currentIndex()
        if index.isValid() and self.rows[index.row()].kind in ("email", "gap"):
            event.accept()
            self.page.row_menu(index.row(), event.globalPos())
            return
        super().contextMenuEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802 - the chosen row's focus ring
        super().focusInEvent(event)
        self.viewport().update()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self.viewport().update()


class EmailsPage(QWidget):
    """Emails (decisions 1327 to 1332) for its ``owner``, the work window's ``Workspace``: ``show_rows`` takes the
    conversations ``workspace.work_lists`` gathered for the task picked, as its rows (``workspace.Row``), and draws them,
    keeping the filter, the conversation opened and the row chosen."""

    #: A command's or a link's href, for the owner's ``on_link``.
    link = Signal(str)

    def __init__(self, owner: Workspace) -> None:
        super().__init__(objectName="wsEmails")
        self.owner = owner
        self.listed: list[ws.Row] = []
        self.pages = None
        self.picked = ""
        self.threads: list[et.Thread] = []
        self.extra = ""          # a conversation a link opened that isn't gathered here: listed first while it's open
        self.open_id = ""        # the conversation opened
        self.state = PageState()  # the reading pane's Show the quoted emails
        self.reading: tuple[str, int] | None = None  # the conversation and the row read in the right pane
        self.order = read_order(self.conn)
        self._cache: tuple[tuple[int, str], dict[str, et.Thread], dict[str, ec.Conversation]] | None = None
        self._redraw_keep: tuple[str, int] | None = None  # what the right pane read before a redraw chose it again
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal, objectName="wsEmailSplit")
        self.split.setChildrenCollapsible(False)
        lay.addWidget(self.split)
        self.split.addWidget(self._build_list())
        self.split.addWidget(self._build_reader())
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([read_width(self.conn), 600])
        self._keep_width = QTimer(self, singleShot=True, interval=400, timeout=self._width_kept)
        self.split.splitterMoved.connect(lambda _pos, _i: self._keep_width.start())
        self._say_order()

    def _build_list(self) -> QWidget:
        left = QWidget(objectName="wsEmailLeft")
        left.setMinimumWidth(240)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 10, 0, 0)
        ll.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 8, 0)
        top.setSpacing(8)
        self.filter = filter_box("Filter emails")
        self.filter.setMinimumWidth(100)  # narrower than Files' when the list is
        self.filter.setMaximumWidth(tokens.SIZE["filter_box"])
        self.filter.textChanged.connect(lambda _t: self.draw())
        self.order_button = menu_button("", "The conversations' order: your turn first, or the newest first")
        self.order_button.setMenu(QMenu(self.order_button))
        self.order_button.menu().aboutToShow.connect(self._fill_order)
        top.addWidget(self.filter, 1)
        top.addWidget(self.order_button)
        top.addStretch()
        ll.addLayout(top)
        self.list = EmailList(self)
        ll.addWidget(self.list, 1)
        return left

    def _build_reader(self) -> QWidget:
        right = QWidget(objectName="wsEmailRight")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(20, 10, 12, 0)
        rl.setSpacing(6)
        top = QHBoxLayout()
        top.addStretch()
        self.commands = QLabel(objectName="hint")
        self.commands.setTextFormat(Qt.TextFormat.RichText)
        self.commands.linkActivated.connect(self.link.emit)
        self.commands.setMinimumHeight(tokens.SIZE["control"] - 4)
        top.addWidget(self.commands)
        rl.addLayout(top)
        self.reader = PageView()
        self.reader.setObjectName("wsEmailReader")
        self.reader.setOpenLinks(False)
        self.reader.setOpenExternalLinks(False)
        self.reader.document().setDefaultStyleSheet(page_css())
        self.reader.setFrameShape(QFrame.Shape.NoFrame)
        self.reader.anchorClicked.connect(lambda url: self.on_link(url.toString()))
        rl.addWidget(self.reader, 1)
        self.keys_line = QLabel(KEYS_WORDS, objectName="hint")
        self.keys_line.setWordWrap(True)
        self.keys_line.setFont(tokens.ui_font(tokens.CAPTION))
        self.acts = QLabel(objectName="wsEmailActs")
        self.acts.setTextFormat(Qt.TextFormat.RichText)
        self.acts.linkActivated.connect(self.on_link)
        self.acts.setContentsMargins(0, 8, 0, 6)
        rl.addWidget(self.keys_line)
        rl.addWidget(self.acts)
        return right

    # ---- what it reads ----
    @property
    def conn(self):
        return self.owner.browse.conn

    def model(self):
        return self.owner.browse.model()

    def owner_person(self) -> et.Owner | None:
        pages = self.pages or self.owner.browse.pages()
        return et.Owner.of(pages.m, pages.me)

    def say(self, text: str, error: bool = False) -> None:
        self.owner.host.say(text, error)

    # ---- drawing ----
    def show_rows(self, rows: list[ws.Row], pages, picked: str, commands: str = "") -> None:
        """The conversations gathered for the task picked (``workspace.work_lists``' "emails"), and its commands (New
        T-mail) at the right pane's top."""
        if picked != self.picked:
            self.extra = ""
        self.listed, self.pages, self.picked = rows, pages, picked
        self.commands.setText(quiet_links(commands))
        self.commands.setVisible(bool(commands))
        self.draw()

    def _threads(self) -> dict[str, et.Thread]:
        """Every conversation's tree, made once for each model."""
        pages = self.pages
        key = (id(pages.m), pages.me)
        if self._cache is None or self._cache[0] != key:
            # Each conversation by its ID, once per model: the rows' links name it so, and ``ec.find`` walks them all.
            self._cache = (key, {}, {cv.id: cv for cv in ec.all_of(pages.m)})
        return self._cache[1]

    def thread_of(self, conversation_id: str) -> et.Thread | None:
        """A conversation's tree, by an ID a link names (``Conversation.names``)."""
        if self.pages is None:
            return None
        made = self._threads()
        cv = self._cache[2].get(conversation_id) or ec.find(self.pages.m, conversation_id)
        if cv is None:
            return None
        t = made.get(cv.id)
        if t is None:
            m, content_of = self.pages.m, self.pages.content_of
            t = made[cv.id] = et.build(cv, et.Owner.of(m, self.pages.me), lambda e: ec.email_text(m, e, content_of(e.capture)).to)
        return t

    def shown(self) -> list[tuple[ws.Row | None, et.Thread]]:
        """The conversations listed, in the order picked, through the filter: each with its row (None for one a link
        opened from elsewhere)."""
        out: list[tuple[ws.Row | None, et.Thread]] = []
        for r in self.listed:
            t = self.thread_of(r.href.partition("/")[2])
            if t is not None:
                out.append((r, t))
        words = ws.words_of(self.filter.text())
        if words:
            out = [(r, t) for r, t in out if r is not None and ws.matches(r, words)]
        by = {id(t): r for r, t in out}
        out = [(by[id(t)], t) for t in et.ordered([t for _r, t in out], self.order if self.owner_person() is not None else "newest")]
        if self.extra and all(t.conversation.id != self.extra for _r, t in out):
            t = self.thread_of(self.extra)
            if t is not None:
                out.insert(0, (None, t))
        return out

    def draw(self) -> None:
        """The rows again, keeping the conversation opened and the row chosen."""
        if self.pages is None:
            return
        self._say_order()  # Settings' Me may have changed since
        keep = self._chosen_key()
        owner = self.owner_person()
        today = self.pages.today
        rows: list[Row] = []
        shown = self.shown()
        self.threads = [t for _r, t in shown]
        if self.open_id and all(t.conversation.id != self.open_id for t in self.threads):
            self.open_id = ""
        for _r, t in shown:
            cv = t.conversation
            opened = cv.id == self.open_id
            rows.append(Row("conv", t, title=cv.subject, words=et.facts(t, owner, et.file_count(self.pages.m, cv)),
                            when=short(to_date(cv.newest.at), today), turn=t.turn, opened=opened, first=opened, last=opened and not t.lines))
            if opened:
                rows.extend(self._tree_rows(t, owner))
        if not rows:
            rows.append(Row("empty", title=EMPTY if not self.listed and not self.extra else NOTHING_FOUND))
        self.list.model_.set_rows(rows)
        self.list.viewport().update()
        at = self._find(keep)
        if at >= 0:
            # A redraw (the intake's, a change anywhere) chooses the same row again: the email being read keeps its scroll.
            self._redraw_keep = self.reading
            try:
                self.list.choose(at)
            finally:
                self._redraw_keep = None
        else:
            self.read(-1)

    def _tree_rows(self, t: et.Thread, owner: et.Owner | None) -> list[Row]:
        m, content_of, today = self.pages.m, self.pages.content_of, self.pages.today
        out: list[Row] = []
        above: datetime | None = None
        for i, x in enumerate(t.lines):
            node = t.nodes[x.node]
            if x.kind == et.GAP:
                out.append(Row("gap", t, i, title="Emails not here", words=et.gap_words(x, above, today), opened=True))
                continue
            e = x.email
            who = "You" if owner is not None and owner.is_me(e.sender) else (et.name_of(e.sender) or "An unknown sender")
            own = ec.own_words(ec.email_text(m, e, content_of(e.capture)).words)[0]
            out.append(Row("email", t, i, title=who, words=ec.snippet(own, 120), when=et.when_words(node.at, above, today), opened=True))
            above = node.at
        if out:
            out[-1].last = True
        return out

    def text(self) -> str:
        """What it shows, as words, for the tests."""
        out = []
        for r in self.list.rows:
            if r.kind == "conv":
                out.append(f"{r.title} {r.when}\n{r.words}")
            elif r.kind == "email":
                out.append(f"  {r.title} {r.words} {r.when}".rstrip())
            else:
                out.append(f"  {r.words or r.title}")
        return "\n".join(out)

    # ---- what's chosen ----
    def _chosen_key(self) -> tuple[str, str] | None:
        i = self.list.current()
        if not 0 <= i < len(self.list.rows):
            return None
        r = self.list.rows[i]
        if r.thread is None:
            return None
        if r.kind == "conv":
            return r.thread.conversation.id, ""
        x = r.tree_line
        return r.thread.conversation.id, x.email.ref if x.email is not None else f"gap:{x.node}"

    def _find(self, key: tuple[str, str] | None) -> int:
        if key is None:
            return -1
        cid, what = key
        for i, r in enumerate(self.list.rows):
            if r.thread is None or r.thread.conversation.id != cid:
                continue
            if r.kind == "conv" and not what:
                return i
            x = r.tree_line
            if x is not None and what and (x.email.ref if x.email is not None else f"gap:{x.node}") == what:
                return i
        return -1

    def conv_row(self, conversation_id: str) -> int:
        return next((i for i, r in enumerate(self.list.rows) if r.kind == "conv" and r.thread.conversation.id == conversation_id), -1)

    def chosen(self, i: int) -> None:
        """A row chosen: the right pane reads it."""
        self.list.viewport().update()
        self.read(i)

    # ---- opening ----
    def toggle(self, i: int) -> None:
        """A click on a conversation's row: its tree opened under it (any other closed), or closed when it's open."""
        r = self.list.rows[i] if 0 <= i < len(self.list.rows) else None
        if r is None or r.kind != "conv":
            return
        if r.opened:
            self.close_conversation()
        else:
            self.open_row(i)

    def open_row(self, i: int, line: int | None = None) -> None:
        """A conversation's tree opened under its row, its first row chosen (1328): the newest email of a branch where it's
        the owner's turn, else the newest; ``line`` another."""
        t = self.list.rows[i].thread
        if t.conversation.id != self.extra:
            self.extra = ""  # one a link opened is listed only while it's open
        self.open_id = t.conversation.id
        self.state.expanded.clear()
        self.draw()
        at = self.conv_row(t.conversation.id)
        target = t.first_line() if line is None else line
        if at >= 0 and 0 <= target < len(t.lines):
            self.list.choose(at + 1 + target)
        elif at >= 0:
            self.list.choose(at)

    def close_conversation(self) -> None:
        """The opened conversation closed, its row chosen."""
        cid, self.open_id = self.open_id, ""
        self.extra = ""  # one a link opened is listed only while it's open
        self.draw()
        at = self.conv_row(cid)
        if at >= 0:
            self.list.choose(at)

    def open_conversation(self, conversation_id: str) -> bool:
        """A ``conv:`` link (1327): the conversation opened here, its newest email chosen; one that isn't gathered for the
        task picked is listed first while it's open. False when there's no such conversation."""
        t = self.thread_of(conversation_id)
        if t is None:
            return False
        if self.filter.text():
            self.filter.blockSignals(True)
            self.filter.clear()
            self.filter.blockSignals(False)
        listed = {x.conversation.id for x in (self.thread_of(r.href.partition("/")[2]) for r in self.listed) if x is not None}
        self.extra = "" if t.conversation.id in listed else t.conversation.id
        self.open_id = t.conversation.id
        self.state.expanded.clear()
        self.draw()
        newest = t.line_of(t.conversation.newest)
        at = self.conv_row(t.conversation.id)
        if at >= 0:
            self.list.choose(at + 1 + newest if newest >= 0 else at)
        return True

    def select_href(self, href: str) -> bool:
        """Back to the conversation a ``conv:`` link named (Alt+Left)."""
        if not href.startswith("conv:"):
            return False
        return self.open_conversation(href.partition(":")[2].partition("/")[2])

    def focus_rows(self) -> None:
        """Alt+3 or the tab: the keyboard on the list, a row chosen."""
        self.list.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if self.list.current() < 0:
            first = next((i for i, r in enumerate(self.list.rows) if r.choosable), -1)
            if first >= 0:
                self.list.choose(first)

    # ---- the keys (1332) ----
    def key(self, k: int, mods, text: str) -> bool:
        """The tree's keys: whether the page took it."""
        rows = self.list.rows
        i = self.list.current()
        r = rows[i] if 0 <= i < len(rows) else None
        if text in ("[", "]") and r is not None and r.kind in ("email", "gap"):  # whatever keys a layout types them with
            self._to_branch(r, 1 if text == "]" else -1)
            return True
        if mods & ~(Qt.KeyboardModifier.KeypadModifier | Qt.KeyboardModifier.ShiftModifier):
            return False
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step(-1 if k == Qt.Key.Key_Up else 1)
            return True
        if r is None:
            return False
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Right) and r.kind == "conv":
            if r.opened:
                self._to_line(r.thread, r.thread.first_line())
            else:
                self.open_row(i)
            return True
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.act(i)
            return True
        if k == Qt.Key.Key_Right:
            self._to_answer(r)
            return True
        if k == Qt.Key.Key_Left:
            if r.kind == "conv":
                if r.opened:
                    self.close_conversation()
            else:
                self._to_parent(r)
            return True
        return False

    def step(self, by: int) -> None:
        """Up or Down: the conversation or email above or below, never a gap (1330)."""
        rows = self.list.rows
        choosable = [j for j, r in enumerate(rows) if r.choosable]
        if not choosable:
            return
        cur = self.list.current()
        if cur in choosable:
            k = choosable.index(cur) + by
        else:
            k = next((n for n, j in enumerate(choosable) if j > cur), len(choosable)) - (1 if by < 0 else 0)
        self.list.choose(choosable[max(0, min(len(choosable) - 1, k))])

    def _to_line(self, t: et.Thread, line: int) -> None:
        at = self.conv_row(t.conversation.id)
        if at >= 0 and 0 <= line < len(t.lines):
            self.list.choose(at + 1 + line)

    def _to_parent(self, r: Row) -> None:
        """Left: to the email it answers, past any gap; from the first email back to its conversation's row, closing it."""
        t, node = r.thread, r.thread.nodes[r.tree_line.node]
        while node.parent is not None:
            node = t.nodes[node.parent]
            if node.kind == et.EMAIL:
                self._to_line(t, node.line)
                return
        self.close_conversation()

    def _to_answer(self, r: Row) -> None:
        """Right: to its first answer (in time order), past any gap."""
        t = r.thread
        node = t.nodes[r.tree_line.node]
        while node.answers:
            node = t.nodes[sorted(node.answers, key=t._order)[0]]
            if node.kind == et.EMAIL:
                self._to_line(t, node.line)
                return

    def _to_branch(self, r: Row, by: int) -> None:
        """[ and ]: to the first email of the branch before or after (in the tree's order)."""
        t = r.thread
        starts = []
        for b in t.branches:
            if not b.forked:
                continue
            first = next((t.nodes[n].line for n in b.nodes if t.nodes[n].kind == et.EMAIL), -1)
            if first >= 0:
                starts.append((t.nodes[b.first].line, first))
        if not starts:
            return
        here = r.line
        mine = max((s for s, _f in starts if s <= here), default=None)
        if by > 0:
            target = min((f for s, f in starts if s > here), default=None)  # the nearest below: branches are made fork by fork
        else:
            target = max((f for s, f in starts if mine is not None and s < mine), default=None)
        if target is not None:
            self._to_line(t, target)

    # ---- acting ----
    def act(self, i: int) -> None:
        """Enter or a double-click on a tree's row: an email opened in Outlook; a gap's answer found there (1330)."""
        r = self.list.rows[i]
        x = r.tree_line
        if x is None:
            return
        if x.kind == et.GAP:
            self.find_in_outlook(r.thread, r.line)
        elif not x.email.can_open:
            self.say("Open in Outlook: neither this email's place in Outlook nor its .msg file was kept, so it can't be opened.", True)
        else:
            self.open_in_outlook(x.email.capture, x.email.pos)

    def open_in_outlook(self, capture_id: str, pos: int) -> None:
        """Open in Outlook (decision 460), said on the work window's line."""
        from docrepo.ui import conversation_page

        conversation_page.open_email(self.owner.browse, capture_id, pos, say=self.say)

    def find_in_outlook(self, t: et.Thread, line: int) -> None:
        """Find in Outlook (1330): the email that answers the gap, which Outlook shows in its conversation."""
        e = t.answered_by(line)
        if e is None:
            self.say("Find in Outlook: DocRepo holds no email that answers this one.", True)
            return
        self.open_in_outlook(e.capture, e.pos)

    def reply_all(self, capture_id: str, pos: int) -> None:
        """Reply all, as a T-mail of the task picked when the email's on it (decision 37), said on the work window's line."""
        from docrepo.ui import t_mails

        m = self.model()
        t_mails.reply_all(self.owner.browse, capture_id, pos, self.picked if self.picked in m.tasks else None, say=self.say)

    def row_menu(self, i: int, at: QPoint) -> None:
        """A tree row's right-click menu: an email's Open in Outlook, Reply all and Open capture; a gap's Find in Outlook."""
        r = self.list.rows[i]
        x = r.tree_line
        if x is None:
            return
        self.list.choose(i)
        menu = QMenu(self)
        if x.kind == et.GAP:
            menu.addAction("Find in Outlook", lambda: self.find_in_outlook(r.thread, r.line))
        else:
            e = x.email
            a = menu.addAction("Open in Outlook", lambda: self.open_in_outlook(e.capture, e.pos))
            a.setEnabled(e.can_open)
            b = menu.addAction("Reply all", lambda: self.reply_all(e.capture, e.pos))
            b.setEnabled(e.can_open)
            menu.addAction("Open capture", lambda: self.link.emit(f"capture:{e.capture}"))
        try:
            self.owner.host.run_menu(menu, at)
        finally:
            menu.deleteLater()

    def on_link(self, href: str) -> None:
        """The reading pane's and its foot's links: Open in Outlook, Reply all, Find in Outlook and Show the quoted emails
        here; the rest the owner's."""
        kind, _, rest = href.partition(":")
        if kind in ("outlook", "replyall"):
            capture_id, _, pos = rest.rpartition(":")
            if not capture_id or not pos.lstrip("-").isdigit():
                return
            if kind == "outlook":
                self.open_in_outlook(capture_id, int(pos))
            else:
                self.reply_all(capture_id, int(pos))
        elif kind == "findoutlook":
            cid, _, line = rest.rpartition(":")
            t = self.thread_of(cid)
            if t is not None and line.isdigit() and int(line) < len(t.lines):
                self.find_in_outlook(t, int(line))
        elif kind == "more":
            self.state.expanded ^= {rest}
            self.read(self.list.current(), keep_scroll=True)
        else:
            self.link.emit(href)

    # ---- the reading pane (1328 and 1330) ----
    def read(self, i: int, keep_scroll: bool = False) -> None:
        """The right pane: the email chosen, a gap's words, or a conversation's first email while its row is chosen."""
        rows = self.list.rows
        r = rows[i] if 0 <= i < len(rows) else None
        bar = self.reader.verticalScrollBar()
        y = bar.value()
        if r is None or r.thread is None or self.pages is None:
            self.reading = None
            self.reader.setHtml("")
            self.acts.setText("")
            return
        t = r.thread
        line = r.line if r.kind != "conv" else t.first_line()
        if self._redraw_keep is not None and self._redraw_keep == (t.conversation.id, line):
            keep_scroll = True
        self.reading = (t.conversation.id, line)
        x = t.lines[line] if 0 <= line < len(t.lines) else None
        if x is None:
            self.reader.setHtml("")
            self.acts.setText("")
            return
        if x.kind == et.GAP:
            said = esc(et.gap_said(t, line, self.pages.today))
            find = f'<a href="findoutlook:{esc(t.conversation.id)}:{line}"><span class="cmd">Find in Outlook</span></a>'
            self.reader.setHtml(f'<p class="sub" style="margin-top: 4px"><i>{esc(et.gap_words(x, None, self.pages.today))}</i></p>'
                                f'<p style="margin-top: 8px">{said}</p>')
            self.acts.setText(quiet_links(find) if t.answered_by(line) is not None else "")
            return
        owner = self.owner_person()
        e = x.email
        dot = (f'<span style="color: {tokens.branch_colour(x.lane) if x.lane >= 0 else tokens.colour("text")}">●</span>&nbsp;')
        lead = esc(et.answers_words(t, line, owner, self.pages.today))
        self.reader.setHtml(self.pages.email_block(t.conversation, e, self.picked, self.state, subject_line=False, mark=dot,
                                                   lead=lead, acts=False))
        self.acts.setText(quiet_links(self.pages.email_acts(e, self.picked)))
        if keep_scroll:
            QTimer.singleShot(0, bar, lambda: bar.setValue(y))

    # ---- the order (1331) and the width ----
    def set_order(self, how: str) -> None:
        if how in et.ORDERS and how != self.order:
            self.order = how
            try:
                self.owner.browse.ctx.keep_state(ORDER_KEY, how)  # to nothing a Model reads: no reload
            except Exception as e:  # noqa: BLE001 - a choice that isn't kept never stops the page
                log.warning("Emails' order wasn't kept: %s", type(e).__name__)
            self._say_order()
            self.draw()

    def _say_order(self) -> None:
        how = self.order if self.owner_person() is not None else "newest"
        self.order_button.setText(et.ORDERS[how])

    def _fill_order(self) -> None:
        menu = self.order_button.menu()
        menu.clear()
        owner = self.owner_person()
        for key, words in et.ORDERS.items():
            a = menu.addAction(words, lambda k=key: self.set_order(k))
            a.setCheckable(True)
            a.setChecked(key == (self.order if owner is not None else "newest"))
            if key == "turn" and owner is None:
                a.setEnabled(False)
        if owner is None:
            menu.addSeparator()
            why = menu.addAction(NO_OWNER)
            why.setEnabled(False)

    def _width_kept(self) -> None:
        width = self.split.sizes()[0]
        try:
            self.owner.browse.ctx.keep_state(WIDTH_KEY, str(width))  # to nothing a Model reads: no reload
        except Exception as e:  # noqa: BLE001 - a width that isn't kept never stops the page
            log.warning("Emails' width wasn't kept: %s", type(e).__name__)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Esc in the filter clears it (decision 679); with nothing in it, Esc goes on to the window, which closes."""
        if event.key() == Qt.Key.Key_Escape and self.filter.text():
            event.accept()
            self.filter.clear()
            return
        super().keyPressEvent(event)


__all__ = ["EmailList", "EmailsPage", "KEYS_WORDS", "ORDER_KEY", "WIDTH_KEY", "read_order", "read_width"]
