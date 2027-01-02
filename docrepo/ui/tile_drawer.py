"""A made tile's drawers on a notes page (release 5.259, the design workspace's ``docs/mods/notes-tasks-plan.md``, release C:
decision 1092, with T9 and 1101; what they show is ``docrepo.drawers``'s).

- **Two marks at the tile's right end**, after its marks and days: **Notes**, a page, and **Updates**, its mark with how many
  updates the task's History has ("3"; none when it has none). They show while the pointer is on the tile's line, while the
  tile is open (the caret's, release 5.248's decision 1090) and while it has a drawer open, its mark lit.
- **A drawer** opens under the line by a click on a mark, or **Alt+Down** on the caret's tile: Notes first, then Alt+Down
  again, Updates. A click on the other mark changes it, on its own mark closes it, and so do **Alt+Up** and **Esc**. Several
  tiles can have one open, each one at a time.
- **Notes:** the task's own page as the page draws it, its first 12 lines, then **Open its page**, which opens the task as
  Ctrl+click on the tile does. **Updates:** the newest three of its History's updates, then **All updates (5)**, which opens
  the task with its History unfolded.

**A drawer isn't text** (T9): it's a widget laid on the editor's viewport over room kept by its line's bottom margin, so copy,
paste, search and the saved page never see it, and it's read-only. Qt keeps a block's format change as a step of Ctrl+Z, or,
with the document's undo turned off for it, forgets the steps before; the drawers take the second, as a page put in
(``set_page``) and a tile made (``_make_pending``) do: **opening or closing a drawer starts the page's Undo afresh**. A drawer
closes when its line is folded away, moved (Alt+Shift+Up and Down) or taken off the page, and when the page is put in again.

``Drawers`` is the box's one helper, as ``tile_bubbles.Bubbles`` is: the notes page makes it and asks it to paint, to take a
press or a key, and to check its drawers after the page changes. The capture window's text has no made tiles (its tiles are
made at Save, as it closes), so it has none.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QTextCursor
from PySide6.QtWidgets import QToolTip, QWidget

from docrepo import drawers as facts_of
from docrepo.markup import plain_tip
from docrepo.ui import task_tile as tile_ui
from docrepo.ui import notes_look, tile_edit, tokens
from docrepo.ui.icons import tinted

NOTES, UPDATES = "notes", "updates"
#: The marks' sizes: each a pill MARK_H tall, Notes' NOTE_W wide, Updates' UPDATE_W (its icon and a count to "99+").
MARK_H, NOTE_W, UPDATE_W, ICON = 20, 24, 42, 14
#: The room the two marks take at a made tile's line's right end, the tile's own marks and days moved left by it.
DRAWER_W = NOTE_W + 2 + UPDATE_W + 6
#: Between the line's words and its drawer, and between the drawer and the next line.
GAP_ABOVE, GAP_BELOW = 4, 8
#: The drawer's padding, its corners, and its lines' height.
PAD_X, PAD_Y, LINE_H, HEAD_H, FOOT_H = 16, 10, 20, 20, 24
#: The words of its head, its foot and its tips.
NOTES_HEAD, UPDATES_HEAD = "Notes · its own page, read only", "Updates · the newest three of its History"
CLOSES = "Alt+Up or Esc closes"
OPEN_PAGE = "Open its page"
OPEN_PAGE_TIP = "Its page, as Ctrl+click on the tile opens it"
CTRL_CLICK = " · Ctrl+click on the tile"


def ctrl_click(on: str) -> str:
    """The foot's words after Open its page: Ctrl+click on the tile, or since release 5.266 on a project's Meetings heading,
    on the row."""
    return f" · Ctrl+click on the {on}"
NOTES_TIP = "Notes: its own page, read only. Alt+Down"
EMPTY_NOTES = "No notes on its page yet."
EMPTY_UPDATES = "No updates yet."
KEYS = ("Alt+Down", "Alt+Up", "Esc")


def updates_tip(count: int) -> str:
    shown = min(count, facts_of.UPDATES)
    return f"Updates: {count} in its History, the newest {shown} here. Alt+Down twice" if count else "No updates yet"


def all_updates(count: int) -> str:
    return f"All updates ({count})"


class DrawerBox(QWidget):
    """One open drawer: a quiet box under its tile's line, painted, read-only. Its lines are each one line, cut with "…"
    (the whole in its tooltip), so its height is its lines', whatever the page's width, and its room stays as it was opened.
    ``on``: what Ctrl+click opens its page from, "tile", or since release 5.266 a Meetings heading's "row"."""

    open_page = Signal()
    all_updates = Signal()

    def __init__(self, parent: QWidget, kind: str, facts: facts_of.Drawers, today, on: str = "tile") -> None:
        super().__init__(parent)
        self.setObjectName("tileDrawer")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.kind, self.facts, self.today, self.on = kind, facts, today, on

    # -- what it shows --
    def rows(self) -> list[tuple[str, str, str, int, str]]:
        """Its lines as (left, words, kind, level, state): for Notes each page line's marker, words, kind, list depth and,
        for a task line, its task's state; for Updates each update's day, its words (its state's words first, "Closed ·
        …") and "update"."""
        if self.kind == NOTES:
            return [(x.marker, x.words, x.kind, x.level, x.state) for x in self.facts.notes] or [("", EMPTY_NOTES, "empty", 0, "")]
        return [(u.day_words(self.today()), f"{u.state} · {u.words}" if u.state and u.words else u.state or u.words, "update", 0, "")
                for u in self.facts.updates] or [("", EMPTY_UPDATES, "empty", 0, "")]

    def head(self) -> str:
        return NOTES_HEAD if self.kind == NOTES else UPDATES_HEAD

    def foot(self) -> str:
        if self.kind == NOTES:
            return OPEN_PAGE + ctrl_click(self.on)
        return all_updates(self.facts.count)

    def wanted_height(self) -> int:
        return PAD_Y + HEAD_H + 4 + len(self.rows()) * LINE_H + 4 + FOOT_H + PAD_Y - 4

    def link_words(self) -> str:
        return OPEN_PAGE if self.kind == NOTES else self.foot()

    def link_rect(self) -> QRect:
        """Where its foot's link is: Open its page, or All updates."""
        y = PAD_Y + HEAD_H + 4 + len(self.rows()) * LINE_H + 4
        return QRect(PAD_X, y, QFontMetrics(tokens.ui_font(tokens.CAPTION)).horizontalAdvance(self.link_words()) + 2, FOOT_H)

    # -- drawing --
    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, tokens.RADIUS, tokens.RADIUS)
        p.fillPath(path, QColor(tokens.colour("sunken")))
        p.setPen(QPen(QColor(tokens.colour("stroke")), 1))
        p.drawPath(path)
        w = self.width() - 2 * PAD_X
        y = PAD_Y
        caption = tokens.ui_font(tokens.CAPTION)
        p.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
        p.setPen(QColor(tokens.colour("text2")))
        p.drawText(QRect(PAD_X, y, w, HEAD_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.head())
        p.setFont(caption)
        p.setPen(QColor(tokens.colour("text3")))
        p.drawText(QRect(PAD_X, y, w, HEAD_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, CLOSES)
        y += HEAD_H + 4
        body = tokens.ui_font(tokens.BODY)
        left_w = self._left_width(caption, body)
        scale = self.devicePixelRatioF()
        for row in self.rows():
            self._paint_row(p, QRect(PAD_X, y, w, LINE_H), row, left_w, body, caption, scale)
            y += LINE_H
        p.setFont(caption)
        link = self.link_rect()
        p.setPen(QColor(tokens.colour("accent")))
        p.drawText(link, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.link_words())
        if self.kind == NOTES:
            p.setPen(QColor(tokens.colour("text3")))
            p.drawText(QRect(link.right() + 1, link.top(), w - link.width(), FOOT_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       self.foot()[len(OPEN_PAGE):])
        p.end()

    def _left_width(self, caption, body) -> int:
        """The width of the rows' left column: the updates' days, or the notes' widest marker."""
        if self.kind == UPDATES:
            fm = QFontMetrics(caption)
            return max([fm.horizontalAdvance(row[0]) for row in self.rows()] + [0]) + 14
        return 0

    def _paint_row(self, p: QPainter, box: QRect, row: tuple, left_w: int, body, caption, scale: float) -> None:
        """One line: a heading semibold, a day, a caption or a file in grey, a task with its state's circle, a list item
        indented with its marker, an update with its day in a column of its own."""
        left, words, kind, level, state = row
        x = box.left() + max(0, level - 1) * 16
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        tone, font = "text", body
        if kind == "update":
            p.setFont(caption)
            p.setPen(QColor(tokens.colour("text3")))
            p.drawText(QRect(x, box.top(), left_w, box.height()), align, left)
            x += left_w
        elif kind == "heading":
            font = tokens.ui_font(tokens.BODY, semibold=True)
        elif kind in ("day", "quiet", "files", "picture", "empty"):
            tone, font = "text3", caption
            words = {"files": "File: ", "picture": "Picture: "}.get(kind, "") + words
        elif kind == "task":
            name, colour = tile_ui.STATE_ICONS.get(state, tile_ui.STATE_ICONS["Not started"])
            p.drawPixmap(QPoint(x, box.top() + (box.height() - 12) // 2), tinted(name, tokens.colour(colour), 12, scale))
            x += 18
            tone = "text2" if state == "Closed" else "text"
        elif kind == "text" and left:
            p.setFont(body)
            p.setPen(QColor(tokens.colour("text2")))
            p.drawText(QRect(x, box.top(), 18, box.height()), align, left)
            x += 18
        p.setFont(font)
        p.setPen(QColor(tokens.colour(tone)))
        room = max(0, box.right() - x)
        p.drawText(QRect(x, box.top(), room, box.height()), align, QFontMetrics(font).elidedText(words, Qt.TextElideMode.ElideRight, room))

    # -- the pointer --
    def _row_at(self, pos: QPoint) -> int:
        top = PAD_Y + HEAD_H + 4
        n = (pos.y() - top) // LINE_H if pos.y() >= top else -1
        return n if 0 <= n < len(self.rows()) else -1

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        on = self.link_rect().contains(event.position().toPoint())
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton and self.link_rect().contains(event.position().toPoint()):
            (self.open_page if self.kind == NOTES else self.all_updates).emit()
        event.accept()  # a press on the drawer never reaches the page's words

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()

    def event(self, event) -> bool:  # noqa: D102 - Qt's
        if event.type() == QEvent.Type.ToolTip:
            pos = event.pos()
            if self.link_rect().contains(pos):
                tip = OPEN_PAGE_TIP.replace("tile", self.on) if self.kind == NOTES else "Its History, unfolded on its page"
                QToolTip.showText(event.globalPos(), tip, self)
                return True
            n = self._row_at(pos)
            if n >= 0:
                left, words = self.rows()[n][:2]
                QToolTip.showText(event.globalPos(), plain_tip(f"{left}  {words}".strip() if self.kind == UPDATES else words), self)
                return True
            QToolTip.hideText()
            event.ignore()
            return True
        return super().event(event)


@dataclass
class _Open:
    """A drawer that's open: where its tile is (a cursor, which follows the page's edits), its task, which drawer, its
    widget, and its line's bottom margin before it opened."""

    at: QTextCursor
    task: str
    kind: str
    box: DrawerBox
    base: float


class Drawers(QObject):
    """A notes page's drawers: their marks, what opens and closes them, and their boxes laid on the page. ``edit`` is a
    ``NotesEdit``; its ``drawer_of(task_id)`` gives a made tile's ``docrepo.drawers.Drawers``, or None (no drawers)."""

    def __init__(self, edit) -> None:
        super().__init__(edit)
        self.edit = edit
        self._open: list[_Open] = []
        self._facts: dict[str, facts_of.Drawers | None] = {}
        self.hover = ""  # the made tile whose line the pointer is on: its task
        self._busy = False
        self._check = QTimer(self, singleShot=True, interval=0, timeout=self.check)
        doc = edit.document()
        doc.contentsChange.connect(lambda *_a: self._check.start() if self._open else None)
        doc.documentLayout().documentSizeChanged.connect(lambda _s: self.place())
        edit.verticalScrollBar().valueChanged.connect(lambda _v: self.place())

    # -- what a tile has --
    def on(self) -> bool:
        """Whether the page has drawers: its window gives what's in them."""
        return getattr(self.edit, "drawer_of", None) is not None

    def room(self) -> int:
        """The room the marks take at a made tile's right end: none on a page with no drawers."""
        return DRAWER_W if self.on() else 0

    def has(self, block) -> bool:
        """Whether ``block`` is a made tile with drawers: a tile whose task is made, shown, on a page with drawers."""
        return self.on() and block is not None and block.isValid() and block.isVisible() and bool(tile_edit.task_of(block))

    def facts(self, task_id: str) -> facts_of.Drawers | None:
        """A made tile's drawers' contents, read once until ``forget``."""
        if task_id not in self._facts:
            try:
                self._facts[task_id] = self.edit.drawer_of(task_id) if self.on() else None
            except (KeyError, ValueError):  # a task gone meanwhile
                self._facts[task_id] = None
        return self._facts[task_id]

    def forget(self) -> None:
        """The page was put in again: each tile's contents read afresh when next asked."""
        self._facts.clear()

    def refresh(self) -> None:
        """The model changed (its tiles drawn again from it): each tile's contents read afresh, and each open drawer shows
        them, its room fitted to them."""
        self._facts.clear()
        for o in list(self._open):
            b = o.at.block()
            f = self.facts(o.task) if b.isValid() and tile_edit.task_of(b) == o.task else None
            if f is None:
                continue  # its task gone or its line changed: ``check`` closes it
            o.box.facts = f
            self._margin(b, o.base + self._room(o.box))
            o.box.update()
        self.place()

    def opened(self, block) -> _Open | None:
        return next((o for o in self._open if o.at.block() == block), None)

    def kind_of(self, block) -> str:
        """Which drawer ``block``'s tile has open: NOTES, UPDATES or ""."""
        o = self.opened(block)
        return o.kind if o is not None else ""

    def open_kinds(self) -> list[tuple[str, str]]:
        """Each open drawer, as (its task, which), in the page's order: for the tests and the pictures."""
        return [(o.task, o.kind) for o in sorted(self._open, key=lambda o: o.at.position())]

    def box(self, task_id: str) -> DrawerBox | None:
        return next((o.box for o in self._open if o.task == task_id), None)

    def room_of(self, block) -> float | None:
        """The bottom margin an open drawer's line keeps (its own, and the drawer's room), for ``style_tile``; else None."""
        o = self.opened(block)
        return o.base + self._room(o.box) if o is not None else None

    @staticmethod
    def _room(box: DrawerBox) -> int:
        return GAP_ABOVE + box.wanted_height() + GAP_BELOW

    # -- the marks --
    def shows_marks(self, block) -> bool:
        """The marks show on the tile's line under the pointer, on the open tile and on a tile with a drawer open."""
        if not self.has(block):
            return False
        return (tile_edit.task_of(block) == self.hover or self.opened(block) is not None
                or (self.edit.bubbles is not None and self.edit.bubbles.is_open(block)))

    def marks(self, block) -> list[tuple[QRect, str]]:
        """Where the marks are, in the viewport: (its box, NOTES or UPDATES); Updates only when the task has an update."""
        if not self.shows_marks(block):
            return []
        f = self.facts(tile_edit.task_of(block))
        if f is None:
            return []
        r = self.edit.cursorRect(QTextCursor(block))
        mid = r.center().y() + 1
        right = self.edit.viewport().width() - int(self.edit.document().documentMargin()) - 2
        top = mid - MARK_H // 2
        out = [(QRect(right - UPDATE_W - 2 - NOTE_W, top, NOTE_W, MARK_H), NOTES)]
        if f.count:
            out.append((QRect(right - UPDATE_W, top, UPDATE_W, MARK_H), UPDATES))
        return out

    def paint(self, p: QPainter, block) -> None:
        """A tile's marks, the open drawer's lit."""
        marks = self.marks(block)
        if not marks:
            return
        f = self.facts(tile_edit.task_of(block))
        lit = self.kind_of(block)
        scale = self.edit.devicePixelRatioF()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = tokens.ui_font(tokens.CAPTION, semibold=True)
        for box, kind in marks:
            on = kind == lit
            if on:
                path = QPainterPath()
                path.addRoundedRect(QRectF(box), tokens.RADIUS_S, tokens.RADIUS_S)
                p.fillPath(path, QColor(tokens.colour("selected")))
            colour = tokens.colour("accent" if on else "text3")
            y = box.top() + (MARK_H - ICON) // 2
            if kind == NOTES:
                p.drawPixmap(QPoint(box.left() + (NOTE_W - ICON) // 2, y), tinted("note", colour, ICON, scale))
            else:
                p.drawPixmap(QPoint(box.left() + 5, y), tinted("update", colour, ICON, scale))
                p.setFont(font)
                p.setPen(QColor(colour))
                count = str(f.count) if f.count < 100 else "99+"
                p.drawText(QRect(box.left() + 5 + ICON + 3, box.top(), box.width() - ICON - 8, MARK_H),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, count)
        p.restore()

    def hit(self, pos: QPoint):
        """The mark under ``pos``: (its tile's block, NOTES or UPDATES), or None."""
        b = self.block_at(pos)
        if b is None:
            return None
        return next(((b, kind) for box, kind in self.marks(b) if box.adjusted(-2, -2, 2, 2).contains(pos)), None)

    def tip_at(self, pos: QPoint) -> str:
        found = self.hit(pos)
        if found is None:
            return ""
        b, kind = found
        if kind == NOTES:
            return NOTES_TIP
        f = self.facts(tile_edit.task_of(b))
        return updates_tip(f.count if f is not None else 0)

    def block_at(self, pos: QPoint):
        """The made tile whose line ``pos`` is on, across the page's width, or None."""
        doc = self.edit.document()
        c = self.edit.cursorForPosition(QPoint(self.edit.viewport().width() // 2, pos.y()))
        b = c.block()
        if not self.has(b):
            return None
        r = doc.documentLayout().blockBoundingRect(b).translated(0, -self.edit.verticalScrollBar().value())
        return b if r.top() - 2 <= pos.y() <= r.bottom() + 2 else None

    def set_hover(self, pos: QPoint | None) -> bool:
        """The pointer moved over the page (None: it left): the tile whose line it's on shows its marks. Whether that changed."""
        b = self.block_at(pos) if pos is not None else None
        task = tile_edit.task_of(b) if b is not None else ""
        if task == self.hover:
            return False
        self.hover = task
        return True

    def press(self, event) -> bool:
        """A press on a mark: its drawer opened, or closed when it's the one open. Whether it took the press."""
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        found = self.hit(event.position().toPoint())
        if found is None:
            return False
        b, kind = found
        if self.kind_of(b) == kind:
            self.close(b)
        else:
            self.open(b, kind)
        return True

    # -- the keys --
    def claims(self, event) -> bool:
        """Alt+Down on the caret's made tile, and Alt+Up and Esc on one with a drawer open: the drawers' before any
        shortcut. Elsewhere they're as they were."""
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) or not self.edit.hasFocus():
            return False
        combo = QKeySequence(event.keyCombination()).toString()
        if combo not in KEYS:
            return False
        b = self.edit.textCursor().block()
        if combo == "Alt+Down":
            return self.has(b)
        return self.opened(b) is not None

    def key(self, event) -> None:
        """Alt+Down: Notes, then Updates; Alt+Up and Esc close the caret's tile's drawer."""
        combo = QKeySequence(event.keyCombination()).toString()
        b = self.edit.textCursor().block()
        if combo == "Alt+Down":
            self.open(b, UPDATES if self.kind_of(b) == NOTES else self.kind_of(b) or NOTES)
        else:
            self.close(b)

    # -- opening and closing --
    def open(self, block, kind: str) -> DrawerBox | None:
        """``block``'s tile's drawer ``kind`` opened, in place of the one it had: its contents read afresh, room kept under
        its line, its box laid there."""
        if not self.has(block):
            return None
        task = tile_edit.task_of(block)
        self._facts.pop(task, None)
        f = self.facts(task)
        if f is None:
            return None
        o = self.opened(block)
        if o is not None and o.kind == kind:
            return o.box
        if o is not None:
            o.box.kind, o.box.facts = kind, f
        else:
            box = DrawerBox(self.edit.viewport(), kind, f, self._today)
            box.open_page.connect(lambda: self._open_page(box))
            box.all_updates.connect(lambda: self._all_updates(box))
            # Its line's normal room is the notes' gap (release 5.282, decision 1312), where it comes back to when it closes.
            o = _Open(QTextCursor(block), task, kind, box, notes_look.gap())
            self._open.append(o)
        o.kind = kind
        self._margin(block, o.base + self._room(o.box))
        o.box.show()
        o.box.update()
        self.place()
        self.edit.viewport().update()
        return o.box

    def close(self, block) -> None:
        """``block``'s tile's drawer closed, its room given back."""
        o = self.opened(block)
        if o is not None:
            self._drop(o, strip=True)
            self.place()
            self.edit.viewport().update()

    def close_all(self, strip: bool = True) -> None:
        """Every drawer closed: its line moved, or the page put in again (``strip`` False: its lines are going anyway)."""
        for o in list(self._open):
            self._drop(o, strip)
        self.edit.viewport().update()

    def _drop(self, o: _Open, strip: bool) -> None:
        self._open.remove(o)
        b = o.at.block()
        if strip and b.isValid() and b.blockFormat().bottomMargin() == o.base + self._room(o.box) and self.opened(b) is None:
            self._margin(b, o.base)
        o.box.hide()
        o.box.deleteLater()

    def _margin(self, block, value: float) -> None:
        """A line's bottom margin set, as no step of Ctrl+Z and no change to save: the page's undo starts afresh (Qt's
        document forgets its steps when its undo is turned off), and its modified flag stays as it was."""
        doc = self.edit.document()
        if block.blockFormat().bottomMargin() == value:
            return
        was, quiet = doc.isModified(), getattr(self.edit, "_quiet", False)
        self.edit._quiet = True
        self._busy = True
        doc.setUndoRedoEnabled(False)
        try:
            bf = block.blockFormat()
            bf.setBottomMargin(value)
            QTextCursor(block).setBlockFormat(bf)
        finally:
            doc.setUndoRedoEnabled(True)
            doc.setModified(was)
            self.edit._quiet = quiet
            self._busy = False

    # -- after the page changes --
    def check(self) -> None:
        """Each open drawer still on its made tile, shown: else closed, its room given back (its line folded away, moved or
        taken off the page). The rest laid where their lines are now."""
        if self._busy:
            return
        seen = set()
        for o in list(self._open):
            b = o.at.block()
            if not b.isValid() or not b.isVisible() or tile_edit.task_of(b) != o.task or b.blockNumber() in seen:
                self._drop(o, strip=True)
            else:
                seen.add(b.blockNumber())
        self.place()

    def place(self) -> None:
        """Each open drawer's box under its line: from its name's left to the page's right edge, below its words."""
        if not self._open:
            return
        layout = self.edit.document().documentLayout()
        dy = self.edit.verticalScrollBar().value()
        right = self.edit.viewport().width() - int(self.edit.document().documentMargin()) - 2
        for o in self._open:
            b = o.at.block()
            if not b.isValid() or not b.isVisible():
                o.box.hide()
                continue
            r = layout.blockBoundingRect(b)
            left = round(tile_edit.circle_rect(self.edit, b).left()) + tile_edit.ROOM - 4
            o.box.setGeometry(QRect(left, round(r.bottom()) - dy + GAP_ABOVE, max(120, right - left), o.box.wanted_height()))
            o.box.show()

    # -- its links --
    def _today(self):
        return tile_edit.today_of(self.edit)

    def _task_of(self, box: DrawerBox) -> str:
        return next((o.task for o in self._open if o.box is box), "")

    def _open_page(self, box: DrawerBox) -> None:
        task = self._task_of(box)
        if task:
            self.edit.open_ref.emit(task)  # as Ctrl+click on the tile (decision 1087)

    def _all_updates(self, box: DrawerBox) -> None:
        task = self._task_of(box)
        if task:
            self.edit.all_updates.emit(task)
