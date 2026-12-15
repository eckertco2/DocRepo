"""What a project's notes page draws beside its words (release 5.266, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release K: decisions 1104 to 1107, as the owner amended them once board 7 was seen, 2026-12-14). What it shows is
``docrepo.project_notes``'; only a page whose task is a project (5.220) draws either.

- **The Add a heading line** (1104 as amended): one line at the page's top, "Add a heading: Background · Decisions · Open
  questions", in the small size and the third grey, naming the stock headings (5.169) the page doesn't have, in Settings'
  order, while one is missing. Each name is a click, underlined under the pointer, its hint as its tooltip: it writes that
  heading and an empty line in its Settings place (``project_notes.stock_place``), the caret under it, as picking it from
  the heading list does on a project. Left empty, untouched, as the caret leaves, the two lines go again, by Ctrl+Z's own
  step, so they leave none of their own.
- **The Meetings heading** (1106 and 1107 as amended): a level 1 heading DocRepo draws above the page's first level 1
  topic that isn't a stock heading (above its day line when one comes just before it), or under the page's last line when
  there's none; its fold arrow, "Meetings" and, in the second grey, "· 52 · last Thu 3 Dec". Folded by default; open, it's
  kept open on that page (``project_notes.MEETINGS_OPEN`` among the page's folds). Open, the newest ten meetings, a compact
  row each (the day, the name, the home task in the third grey when it isn't the project), then "Show all 52". A click on a
  row opens the meeting's page under it in 5.259's Notes drawer, read only; a second click, Alt+Up or Esc closes it, and
  Ctrl+click opens its page. A page that has its own level 1 "Meetings" heading gets the rows at that heading's end, and no
  second heading.

**Neither is text** (T9, as the drawers): each is a widget laid on the editor over room nothing reads. The Add a heading
line's room is the editor's top viewport margin, and so is the Meetings heading's under the last line (its bottom
margin): no block changes for them. The Meetings heading's room above a topic is that heading's top margin (or its day
line's), as a drawer's is a line's bottom margin; ``NotesEdit.style_block`` keeps it (``room_of``). Saving, merging, moving
lines and ``line_span`` see the blocks they always did. Where that room goes changes with the page's headings: a change
that came with an edit of the page joins that edit's step of Ctrl+Z, and one that would be a step of its own waits for the
next edit (so Ctrl+Z never undoes only the room). Opening or folding the Meetings heading, Show all and a meeting's drawer
start the page's Undo afresh, as opening a drawer does.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QTextCursor, QTextDocument
from PySide6.QtWidgets import QToolTip, QWidget

from docrepo import project_notes
from docrepo.dates import long_date, to_date
from docrepo.notes_page import Line, heading_line
from docrepo.stock_headings import same
from docrepo.ui import tile_drawer, tile_edit, tokens
from docrepo.ui.rich_edit import FOLDED, HEADING_SIZES

#: The drawn Meetings heading's number in the outline (``NotesEdit.outline(drawn=True)``): no block has it.
DRAWN = -1000
#: The Add a heading line's room at the page's top.
ADD_H = 26
#: A meeting's row (the owner's "compact enough to scroll through the list quickly").
ROW_H = 22
#: Above the Meetings heading's head (a level 1 heading's own air), and under its last row.
PAD_TOP, PAD_BOTTOM = 12, 6
#: Above the rows at a typed Meetings heading's end, where there's no head.
TYPED_PAD = 4
#: The words.
ADD_WORDS = "Add a heading: "
SEP = " · "
HEAD_TIP_OPEN = "Fold the meetings. Alt+Shift+1 folds them with the page's topics"
HEAD_TIP_SHUT = "The project's meetings, the newest first: its own at any depth, and others whose notes changed its work"
ROW_TIP = "Click: its notes here, read only. Ctrl+click: its page"
MORE_TIP = "Every meeting, until the page is shown again"
DRAWER_KEYS = ("Alt+Up", "Esc")


def show_all_words(count: int) -> str:
    return f"Show all {count:,}"


class Drawn:
    """The drawn Meetings heading in the outline and Jump to (``NotesEdit.outline(drawn=True)``): a stand-in for a block,
    numbered ``DRAWN``, which a pane takes to the heading (``PageExtras.go_to``). ``drawn`` marks it."""

    drawn = True

    def __init__(self, extras: PageExtras) -> None:
        self.extras = extras

    def blockNumber(self) -> int:  # noqa: N802 - a block's name
        return DRAWN

    def text(self) -> str:
        return project_notes.MEETINGS

    def isVisible(self) -> bool:  # noqa: N802 - a block's name
        return self.extras.head_shown()

    def isValid(self) -> bool:  # noqa: N802 - a block's name
        return True


@dataclass
class _Pending:
    """A stock heading just written from the Add a heading line or the heading list: where its two lines are, Ctrl+Z's
    steps once they were written, and the page's first line's fold before, when they went in above it."""

    head: QTextCursor
    line: QTextCursor
    steps: int
    first_state: int | None


def _small() -> QFont:
    return tokens.ui_font(tokens.CAPTION)


# ---- the Add a heading line ----
class AddLine(QWidget):
    """The Add a heading line, painted in the editor's top margin: its words, and each missing heading's name a click."""

    def __init__(self, edit, extras: PageExtras) -> None:
        super().__init__(edit)
        self.setObjectName("addHeadingLine")
        self.edit, self.extras = edit, extras
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.hover = -1

    def targets(self) -> list[tuple[QRect, object]]:
        """Each missing heading's name and where it's drawn: (its box, its ``StockHeading``)."""
        fm = QFontMetrics(_small())
        x = self.extras.text_left() + fm.horizontalAdvance(ADD_WORDS)
        out = []
        for n, h in enumerate(self.extras.missing):
            if n:
                x += fm.horizontalAdvance(SEP)
            w = fm.horizontalAdvance(h.name)
            out.append((QRect(x, 0, w, self.height()), h))
            x += w
        return out

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        font = _small()
        p.setFont(font)
        p.setPen(QColor(tokens.colour("text3")))
        fm = QFontMetrics(font)
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        x0 = self.extras.text_left()
        p.drawText(QRect(x0, 0, fm.horizontalAdvance(ADD_WORDS) + 2, self.height()), align, ADD_WORDS)
        for n, (box, h) in enumerate(self.targets()):
            if n:
                p.setFont(font)
                p.drawText(QRect(box.left() - fm.horizontalAdvance(SEP), 0, fm.horizontalAdvance(SEP) + 1, self.height()), align, SEP)
            f = QFont(font)
            f.setUnderline(n == self.hover)
            p.setFont(f)
            p.setPen(QColor(tokens.colour("text2" if n == self.hover else "text3")))
            p.drawText(box.adjusted(0, 0, 2, 0), align, h.name)
            p.setPen(QColor(tokens.colour("text3")))
        p.end()

    def _at(self, pos: QPoint) -> int:
        return next((n for n, (box, _h) in enumerate(self.targets()) if box.adjusted(-2, 0, 2, 0).contains(pos)), -1)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        n = self._at(event.position().toPoint())
        if n != self.hover:
            self.hover = n
            self.setCursor(Qt.CursorShape.PointingHandCursor if n >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.hover = -1
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        n = self._at(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else -1
        if n >= 0:
            self.extras.make_stock(self.targets()[n][1])
        event.accept()

    def event(self, event) -> bool:  # noqa: D102 - Qt's
        if event.type() == QEvent.Type.ToolTip:
            n = self._at(event.pos())
            if n >= 0:
                h = self.targets()[n][1]
                QToolTip.showText(event.globalPos(), f"{h.name}: {h.description}" if h.description else f"Add {h.name}", self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


# ---- the Meetings heading ----
class MeetingsBox(QWidget):
    """The Meetings heading, painted in the room its place keeps: its head (none at a typed Meetings heading's end), its
    rows while open, Show all, and an open meeting's drawer (a ``tile_drawer.DrawerBox``, a child of this)."""

    def __init__(self, edit, extras: PageExtras) -> None:
        super().__init__(edit)
        self.setObjectName("meetingsHeading")
        self.edit, self.extras = edit, extras
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.hover: tuple[str, str] | None = None
        self.drawer: tile_drawer.DrawerBox | None = None

    # -- what's where --
    def head_font(self) -> QFont:
        f = QFont(self.edit.font())
        f.setPointSizeF(tokens.BODY + HEADING_SIZES[1])
        f.setWeight(QFont.Weight.DemiBold)
        return f

    def head_h(self) -> int:
        return round(QFontMetrics(self.head_font()).height() * 1.15) + 4

    def parts(self) -> list[tuple[str, str, QRect]]:
        """Its parts top to bottom, as (what, which, where): ("head", "", …), ("row", meeting, …), ("drawer", meeting, …) and
        ("more", "", …), in its own coordinates."""
        x = self.extras
        w = max(self.width(), self.edit.viewport().width())
        out: list[tuple[str, str, QRect]] = []
        y = TYPED_PAD if x.typed_mode() else PAD_TOP
        if not x.typed_mode():
            out.append(("head", "", QRect(0, y, w, self.head_h())))
            y += self.head_h()
        if x.rows_shown():
            for m in x.shown():
                out.append(("row", m.meeting, QRect(0, y, w, ROW_H)))
                y += ROW_H
                if m.meeting == x.meeting and self.drawer is not None:
                    h = self.drawer.wanted_height()
                    out.append(("drawer", m.meeting, QRect(0, y + tile_drawer.GAP_ABOVE, w, h)))
                    y += tile_drawer.GAP_ABOVE + h + tile_drawer.GAP_BELOW
            if len(x.found) > len(x.shown()):
                out.append(("more", "", QRect(0, y, w, ROW_H)))
                y += ROW_H
        out.append(("end", "", QRect(0, y, w, PAD_BOTTOM)))
        return out

    def wanted_height(self) -> int:
        return self.parts()[-1][2].bottom() + 1

    def day_width(self) -> int:
        fm = QFontMetrics(_small())
        today = self.extras.today()
        widest = max([fm.horizontalAdvance(self.extras.day_words(m.day, today)) for m in self.extras.shown()] + [0])
        return max(widest, fm.horizontalAdvance("Wed 30 Sep")) + 14

    def at(self, pos: QPoint) -> tuple[str, str] | None:
        """The part under ``pos``: ("head", ""), ("row", meeting) or ("more", ""); None elsewhere. The head is its arrow in
        the gutter and its words."""
        for what, which, box in self.parts():
            if what in ("head", "row", "more") and box.contains(pos):
                return what, which
        return None

    # -- drawing --
    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x0 = self.extras.text_left()
        right = self.width() - int(self.edit.document().documentMargin()) - 2
        small = _small()
        fm = QFontMetrics(small)
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        today = self.extras.today()
        dw = self.day_width()
        for what, which, box in self.parts():
            lit = self.hover == (what, which)
            if what == "head":
                self._paint_arrow(p, box, lit)
                f = self.head_font()
                p.setFont(f)
                p.setPen(QColor(tokens.colour("text")))
                words = project_notes.MEETINGS
                ww = QFontMetrics(f).horizontalAdvance(words)
                p.drawText(QRect(x0, box.top(), ww + 4, box.height() - 4), align, words)
                p.setFont(small)
                p.setPen(QColor(tokens.colour("text2")))
                p.drawText(QRect(x0 + ww + 6, box.top(), max(0, right - x0 - ww - 6), box.height() - 4), align, self.extras.head_words())
            elif what == "row":
                m = next(x for x in self.extras.shown() if x.meeting == which)
                if lit or which == self.extras.meeting:
                    ground = QPainterPath()
                    ground.addRoundedRect(QRectF(x0 - 6, box.top() + 1, right - x0 + 6, box.height() - 2), tokens.RADIUS_S, tokens.RADIUS_S)
                    p.fillPath(ground, QColor(tokens.colour("selected" if which == self.extras.meeting else "hover")))
                p.setFont(small)
                p.setPen(QColor(tokens.colour("text2")))
                p.drawText(QRect(x0, box.top(), dw, box.height()), align, self.extras.day_words(m.day, today))
                name_x = x0 + dw
                room = max(0, right - name_x)
                name = fm.elidedText(m.name, Qt.TextElideMode.ElideRight, room)
                p.setPen(QColor(tokens.colour("text")))
                p.drawText(QRect(name_x, box.top(), room, box.height()), align, name)
                if m.home:
                    hx = name_x + fm.horizontalAdvance(name) + 10
                    if hx < right:
                        p.setPen(QColor(tokens.colour("text3")))
                        p.drawText(QRect(hx, box.top(), right - hx, box.height()), align,
                                   fm.elidedText(m.home, Qt.TextElideMode.ElideRight, right - hx))
            elif what == "more":
                f = QFont(small)
                f.setUnderline(lit)
                p.setFont(f)
                p.setPen(QColor(tokens.colour("accent")))
                p.drawText(QRect(x0, box.top(), right - x0, box.height()), align, show_all_words(len(self.extras.found)))
        p.end()

    def _paint_arrow(self, p: QPainter, box: QRect, lit: bool) -> None:
        """Its fold arrow in the gutter, as a heading's is (``NotesEdit._paint_heading``)."""
        folded = not self.extras.opened
        cx, cy, s = self.extras.gutter() / 2, box.top() + (box.height() - 4) / 2 + 0.5, 4.5
        path = QPainterPath()
        if folded:
            path.moveTo(cx - s / 2, cy - s)
            path.lineTo(cx + s * 0.75, cy)
            path.lineTo(cx - s / 2, cy + s)
        else:
            path.moveTo(cx - s, cy - s / 2)
            path.lineTo(cx + s, cy - s / 2)
            path.lineTo(cx, cy + s * 0.75)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tokens.colour("text2" if folded or lit else "scroll")))
        p.drawPath(path)

    def place_drawer(self) -> None:
        if self.drawer is None:
            return
        part = next((box for what, _w, box in self.parts() if what == "drawer"), None)
        if part is None:
            self.drawer.hide()
            return
        left = self.extras.text_left()
        right = self.width() - int(self.edit.document().documentMargin()) - 2
        self.drawer.setGeometry(QRect(left, part.top(), max(120, right - left), part.height()))
        self.drawer.show()

    # -- the pointer --
    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        now = self.at(event.position().toPoint())
        if now != self.hover:
            self.hover = now
            self.setCursor(Qt.CursorShape.PointingHandCursor if now is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        part = self.at(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
        if part is not None:
            what, which = part
            if what == "head":
                self.extras.set_open(not self.extras.opened)
            elif what == "row" and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.edit.open_ref.emit(which)  # its page, as Ctrl+click on a tile opens its task
            elif what == "row":
                self.extras.open_meeting("" if self.extras.meeting == which else which)
            elif what == "more":
                self.extras.set_show_all()
        event.accept()  # a press here never reaches the page's words

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()

    def event(self, event) -> bool:  # noqa: D102 - Qt's
        if event.type() == QEvent.Type.ToolTip:
            part = self.at(event.pos())
            tip = ""
            if part is not None and part[0] == "head":
                tip = HEAD_TIP_OPEN if self.extras.opened else HEAD_TIP_SHUT
            elif part is not None and part[0] == "row":
                m = next((x for x in self.extras.shown() if x.meeting == part[1]), None)
                if m is not None:
                    said = " · ".join(w for w in (self.extras.day_words(m.day, self.extras.today()), m.name, m.home) if w)
                    tip = f"{said}\n{ROW_TIP}"
            elif part is not None:
                tip = MORE_TIP
            if tip:
                QToolTip.showText(event.globalPos(), tip, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


# ---- the two, on one page ----
class PageExtras(QObject):
    """A notes page's Add a heading line and Meetings heading. ``edit`` is a ``NotesEdit``; its window sets
    ``is_project(task_id)``, ``meetings_of(task_id)`` (``project_notes.meetings``), ``stock_headings()`` and ``drawer_of``
    (5.259's, for a meeting's drawer). With no ``is_project`` the page draws neither."""

    def __init__(self, edit) -> None:
        super().__init__(edit)
        self.edit = edit
        self.on = False                  # the page is a project's
        self.missing: list = []          # its missing stock headings, in Settings' order
        self.found: list = []            # its meetings (``project_notes.MeetingLine``), newest first
        self.opened = False              # the Meetings heading open
        self.all = False                 # Show all taken, until the page is shown again
        self.meeting = ""                # the meeting whose drawer is open
        self._at: QTextCursor | None = None  # the line whose top margin keeps the Meetings heading's room
        self._room = 0                   # that room
        self._bottom = 0                 # the room under the last line, in the bottom margin
        self._typed: QTextCursor | None = None  # a typed level 1 "Meetings" heading, which takes the rows
        self._revision = -1  # the document's revision when the room was last fitted
        self._pending: _Pending | None = None
        self._busy = False
        self.add = AddLine(edit, self)
        self.box = MeetingsBox(edit, self)
        self.add.hide()
        self.box.hide()
        # The missing headings and the heading's place, read again a moment after the page's words change.
        self._later = QTimer(self, singleShot=True, interval=150, timeout=self.check)
        doc = edit.document()
        doc.contentsChanged.connect(lambda: self._later.start() if self.on and not self._busy else None)
        doc.documentLayout().documentSizeChanged.connect(lambda _s: self.place())
        edit.cursorPositionChanged.connect(self._caret_moved)

    # -- what the page is --
    def stock(self) -> list:
        hook = getattr(self.edit, "stock_headings", None)
        try:
            return list(hook()) if callable(hook) else []
        except (KeyError, ValueError):
            return []

    def _is_project(self) -> bool:
        hook = getattr(self.edit, "is_project", None)
        task = getattr(self.edit, "page_task", "")
        try:
            return bool(callable(hook) and task and hook(task))
        except (KeyError, ValueError, sqlite3.Error):
            return False

    def _read(self) -> list:
        hook = getattr(self.edit, "meetings_of", None)
        try:
            return list(hook(self.edit.page_task)) if callable(hook) and self.on else []
        except (KeyError, ValueError, sqlite3.Error):  # a task gone, or the window closing
            return []

    def today(self):
        return tile_edit.today_of(self.edit)

    @staticmethod
    def day_words(day: str, today) -> str:
        return long_date(to_date(day), today) if day else ""

    def head_words(self) -> str:
        last = project_notes.last_day(self.found)
        return f"· {len(self.found):,}" + (f" · last {self.day_words(last, self.today())}" if last else "")

    def gutter(self) -> int:
        return round(self.edit.document().rootFrame().frameFormat().leftMargin())

    def text_left(self) -> int:
        return self.gutter() + round(self.edit.document().documentMargin())

    def shown(self) -> list:
        return self.found if self.all else self.found[:project_notes.SHOWN]

    def typed_mode(self) -> bool:
        return self._typed is not None

    def rows_shown(self) -> bool:
        if self.typed_mode():
            b = self._typed.block()
            return b.isValid() and b.isVisible() and b.userState() != FOLDED
        return self.opened

    def drawn(self) -> bool:
        """Whether the Meetings heading (or a typed one's rows) is drawn: a project's page with meetings."""
        return self.on and bool(self.found)

    def head_shown(self) -> bool:
        return self.drawn() and not self.typed_mode() and not self.box.isHidden()

    # -- the page put in, and read again --
    def forget(self) -> None:
        """A page is being put in (``set_page``): what the last one kept goes, its drawer too."""
        self._at, self._room, self._typed, self._pending, self._revision = None, 0, None, None, -1
        self.on, self.found, self.missing, self._bottom = False, [], [], 0
        self.meeting, self.all = "", False
        self._close_drawer()

    def page_set(self, folds) -> None:
        """The page put in: whether it's a project's, its meetings and its missing headings read, the heading open as its
        folds say, and its room kept (the page's Undo is empty, so nothing of it is lost)."""
        self.on = self._is_project()
        self.opened = project_notes.MEETINGS_OPEN in set(folds or ())
        self.found = self._read()
        self.fit("off")

    def refresh(self) -> None:
        """The model changed: the meetings read again; their room fitted when they show differently."""
        on = self._is_project()
        found = self._read() if on else []
        if on == self.on and found == self.found:
            return
        self.on, self.found = on, found
        if self.meeting and self.meeting not in {m.meeting for m in self.found}:
            self._close_drawer()
        elif self.box.drawer is not None:
            self._fill_drawer()
        self.fit("off")

    def folds(self) -> list[str]:
        """What the page's kept folds hold for it: the Meetings heading's key while it's open."""
        return [project_notes.MEETINGS_OPEN] if self.on and self.opened else []

    # -- opening and folding --
    def set_open(self, on: bool, emit: bool = True) -> None:
        """The Meetings heading opened or folded (its head, or Alt+Shift+0, 1 and 2 with the page's topics); kept with the
        page's folds."""
        if on == self.opened:
            return
        self.opened = on
        if not on:
            self.all = False
            self._close_drawer()
        self.fit("off")
        if emit:
            self.edit.folds_changed.emit()

    def set_show_all(self) -> None:
        self.all = True
        self.fit("off")

    def open_meeting(self, meeting: str) -> None:
        """A meeting's drawer opened under its row ("" closes it): its page as a Notes drawer shows a tile's page."""
        if meeting == self.meeting:
            return
        self._close_drawer()
        self.meeting = meeting
        if meeting:
            self._fill_drawer()
        self.fit("off")

    def _fill_drawer(self) -> None:
        hook = getattr(self.edit, "drawer_of", None)
        try:
            facts = hook(self.meeting) if callable(hook) and self.meeting else None
        except (KeyError, ValueError):
            facts = None
        if facts is None:
            self.meeting = ""
            self._close_drawer()
            return
        if self.box.drawer is None:
            box = tile_drawer.DrawerBox(self.box, tile_drawer.NOTES, facts, self.today, on="row")
            box.open_page.connect(lambda: self.edit.open_ref.emit(self.meeting) if self.meeting else None)
            self.box.drawer = box
        self.box.drawer.facts = facts
        self.box.drawer.update()

    def _close_drawer(self) -> None:
        self.meeting = ""
        if self.box.drawer is not None:
            self.box.drawer.hide()
            self.box.drawer.deleteLater()
            self.box.drawer = None

    def claims(self, event) -> bool:
        """Alt+Up and Esc while a meeting's drawer is open and the page has the caret: they close it, before any shortcut."""
        if not self.meeting or event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) or not self.edit.hasFocus():
            return False
        return QKeySequence(event.keyCombination()).toString() in DRAWER_KEYS

    def key(self, _event) -> None:
        self.open_meeting("")

    # -- where its room is --
    def room_of(self, block) -> int:
        """The room a heading's top margin keeps for the Meetings heading over its own (``style_block``): none elsewhere."""
        if self._at is None or not self._room or not block.blockFormat().headingLevel():
            return 0
        return self._room if self._at.block() == block else 0

    def _anchor(self):
        """Where the Meetings heading goes: (the line whose top margin keeps its room, or None for under the last line;
        a typed Meetings heading or None; the line it goes by, its day line aside). Above the first level 1 topic that isn't
        a stock heading, or above its day line when one comes just before it (the quiet page's hidden lines aside) and
        shows (a topic folded above can hold it); else under the last line; at a typed level 1 "Meetings" heading, its rows
        at its section's end."""
        stock = {h.key for h in self.stock()}
        first = None
        for b in self.edit.blocks():
            if b.blockFormat().headingLevel() != 1 or self.edit.is_day(b):
                continue
            words = " ".join(b.text().split())
            if not words:
                continue
            if project_notes.is_meetings(1, words):
                nxt = self.edit.section_end(b).next()
                return (nxt if nxt.isValid() else None), b, b
            if first is None and (1, same(words)) not in stock:
                first = b
        if first is None:
            return None, None, None
        before = first.previous()
        while before.isValid() and self.edit.hidden_here(before) and not self.edit.is_day(before):
            before = before.previous()
        if before.isValid() and self.edit.is_day(before) and (before.isVisible() or not first.isVisible()):
            return before, None, first
        return first, None, first

    def fit(self, how: str = "join") -> None:
        """The missing headings read again, and the Meetings heading's room kept where it goes now, its size what it shows
        (``how``: "off", as a change of what it shows, starting the page's Undo afresh; "join", as the page's headings
        changed, joining the edit that changed them, or waiting for the next one); then both laid on the page."""
        if self._busy:
            return
        self.missing = project_notes.missing_stock(self._heading_lines(), self.stock()) if self.on else []
        where, typed, _plain = self._anchor() if self.drawn() else (None, None, None)
        self._typed = QTextCursor(typed) if typed is not None else None
        room = self.box.wanted_height() if self.drawn() and (typed is None or self.rows_shown()) else 0
        changes, holder = [], None
        if self.on:
            for b in self.edit.blocks():
                if not b.blockFormat().headingLevel():
                    continue
                base = self.edit.base_top(b)
                if holder is None and self._room and abs(b.blockFormat().topMargin() - base - self._room) < 0.5:
                    holder = b  # where the room is now, for the heading to stay drawn there if the change waits
                want = base + (room if where is not None and b == where else 0)
                if b.blockFormat().topMargin() != want:
                    changes.append((b.position(), want))
        elif self._at is not None and self._at.block().isValid():  # a page no longer a project's: its room goes
            b = self._at.block()
            if b.blockFormat().topMargin() != self.edit.base_top(b):
                changes.append((b.position(), self.edit.base_top(b)))
        # With the page's words unchanged since it was last fitted, what moved it is a fold or what it shows, not an edit:
        # a change of its own, as a drawer's is (never with a step to redo, which only an undo leaves).
        doc = self.edit.document()
        if how == "join" and self._revision == doc.revision() and not doc.isRedoAvailable():
            how = "off"
        if not changes or self._apply(changes, how):
            self._at = QTextCursor(where) if where is not None and room else None
            self._room = room if where is not None else 0
            self._bottom = room if where is None else 0
            self._revision = doc.revision()
        elif holder is not None:
            self._at = QTextCursor(holder)  # it waits: drawn where its room still is
        self._margins()
        self.place()

    def check(self) -> None:
        """The page's words or headings changed: ``fit``, joining the edit, unless nothing it draws is on this page."""
        if self.on or self._at is not None or self._bottom or self.missing:
            self.fit("join")

    def _heading_lines(self) -> list[str]:
        return [heading_line(" ".join(b.text().split()), lv) if (lv := b.blockFormat().headingLevel()) else b.text()
                for b in self.edit.blocks()]

    def _apply(self, changes: list[tuple[int, float]], how: str) -> bool:
        """Each line's top margin set (by its position): with the document's Undo off ("off", or a page with no steps to
        lose), else joined to the last step of Ctrl+Z when that step is an edit block. After typing (a step that isn't
        one) or an undo (a step to redo), it waits for the next edit: Ctrl+Z never undoes only the room. Whether it was set."""
        doc: QTextDocument = self.edit.document()
        was, quiet = doc.isModified(), self.edit._quiet
        self.edit._quiet = True
        self._busy = True
        try:
            if how == "off" or (doc.availableUndoSteps() == 0 and not doc.isRedoAvailable()):
                doc.setUndoRedoEnabled(False)
                try:
                    self._set(changes)
                finally:
                    doc.setUndoRedoEnabled(True)
                return True
            if doc.isRedoAvailable() or not joinable(doc):
                return False  # Ctrl+Y would lose its step, or the room would be a step of its own: it waits
            c = QTextCursor(doc)
            c.joinPreviousEditBlock()
            self._set(changes, c)
            c.endEditBlock()
            return True
        finally:
            doc.setModified(was)
            self.edit._quiet = quiet
            self._busy = False

    def _set(self, changes: list[tuple[int, float]], c: QTextCursor | None = None) -> None:
        doc = self.edit.document()
        c = c or QTextCursor(doc)
        for position, value in changes:
            b = doc.findBlock(position)
            bf = b.blockFormat()
            bf.setTopMargin(value)
            c.setPosition(b.position())
            c.setBlockFormat(bf)

    def _margins(self) -> None:
        """The editor's top margin for the Add a heading line, and its bottom one for the Meetings heading under the last
        line: room no block holds."""
        zoomed = bool(self.edit.zoom.depth)
        top = ADD_H if self.on and self.missing and not zoomed else 0
        bottom = self._bottom if self.drawn() and not zoomed else 0
        m = self.edit.viewportMargins()
        if (m.top(), m.bottom()) != (top, bottom):
            self.edit.setViewportMargins(m.left(), top, m.right(), bottom)
            self.edit._fit()

    def place(self) -> None:
        """The Add a heading line in the top margin, and the Meetings heading in its room."""
        vp = self.edit.viewport().geometry()
        m = self.edit.viewportMargins()
        if m.top():
            self.add.setGeometry(QRect(vp.left(), vp.top() - m.top(), vp.width(), m.top()))
            self.add.show()
            self.add.raise_()
            self.add.update()
        else:
            self.add.hide()
        geo = None
        if self.drawn() and self._at is not None and self._room:
            b = self._at.block()
            # Only where the room still is: an edit that took it (its line gone, or no longer a heading) and couldn't
            # move it in the same step leaves it unshown until the next edit moves it.
            if b.isValid() and b.isVisible() and abs(b.blockFormat().topMargin() - self.edit.base_top(b) - self._room) < 0.5:
                r = self.edit.document().documentLayout().blockBoundingRect(b)
                top = r.top() - self.edit.base_top(b) - self._room - self.edit.verticalScrollBar().value()
                geo = QRect(vp.left(), vp.top() + round(top), vp.width(), self._room)
        elif self.drawn() and self._bottom and m.bottom():
            geo = QRect(vp.left(), vp.bottom() + 1, vp.width(), m.bottom())
        if self.typed_mode() and not self.rows_shown():
            geo = None
        if geo is None:
            self.box.hide()
            return
        self.box.setGeometry(geo)
        self.box.place_drawer()
        self.box.show()
        self.box.raise_()
        self.box.update()

    def top(self) -> int:
        """Where the Meetings heading's head is, in the editor's viewport, for the outline's jump."""
        return self.box.geometry().top() - self.edit.viewport().geometry().top() + (TYPED_PAD if self.typed_mode() else PAD_TOP)

    # -- a stock heading made real --
    def make_stock(self, heading, focus: bool = True) -> None:
        """A missing stock heading written in its Settings place (``project_notes.stock_place``) with an empty line under
        it, the caret there; until something is typed it's pending, and goes again as the caret leaves (``_caret_moved``)."""
        edit = self.edit
        doc = edit.document()
        n = project_notes.stock_place(self._heading_lines(), self.stock(), heading)
        first = doc.begin()
        first_state = first.userState() if n == 0 else None
        c = QTextCursor(doc)
        c.beginEditBlock()
        if n == 0:
            c.setPosition(0)
            c.insertBlock()
            c.setPosition(0)
            edit._put(c, Line("heading", heading.name, heading.level), False)
        else:
            prev = doc.findBlockByNumber(min(n, doc.blockCount()) - 1)
            if QTextCursor(prev).currentTable() is not None:
                prev = prev.next() if prev.next().isValid() else prev
                while QTextCursor(prev).currentTable() is not None and prev.next().isValid():
                    prev = prev.next()
            c.setPosition(prev.position() + prev.length() - 1)
            edit._put(c, Line("heading", heading.name, heading.level), True)
        head = c.block()
        head.setUserState(-1)
        edit.style_block(head)
        edit._put(c, Line("text", ""), True)
        line = c.block()
        line.setUserState(-1)
        edit.style_block(line)
        after = line.next()
        if after.isValid():
            if n == 0 and first_state is not None:
                after.setUserState(first_state)
            edit.style_block(after)  # the page's first line before has its own top margin again
        c.endEditBlock()
        edit.refold()  # its room, if the heading's place changed, joins this step
        here = QTextCursor(line)
        edit.reveal(line)
        if focus:
            edit.setFocus()
        edit.setTextCursor(here)
        self.fit("join")
        self._pending = _Pending(QTextCursor(head), QTextCursor(line), doc.availableUndoSteps(), first_state)

    def pick(self, block, words: str) -> bool:
        """The heading list's pick on a project (``RichEdit.place_stock``): a missing stock heading at the line's level is
        written in its Settings place, as the Add a heading line's click writes it, the topic line being typed taken off
        first (a step of its own). Whether it took the pick."""
        if not self.on:
            return False
        level = block.blockFormat().headingLevel()
        h = next((x for x in self.missing if x.key == (level, same(words))), None)
        if h is None:
            return False
        edit = self.edit
        if block.isValid():
            edit.remove_line(block)
            edit.refold()
        self.fit("join")
        if h.key not in {x.key for x in self.missing}:
            return True  # it's there after all
        self.make_stock(h)
        return True

    def pending_lines(self) -> set[int]:
        """The lines of a stock heading just written and not yet touched, which a save leaves out until something is typed
        under it (so the page as kept never has one written but left empty)."""
        p = self._pending
        if p is None or not self._untouched(p):
            return set()
        return {p.head.block().blockNumber(), p.line.block().blockNumber()}

    def _untouched(self, p: _Pending) -> bool:
        doc = self.edit.document()
        line = p.line.block()
        return (doc.availableUndoSteps() == p.steps and not doc.isRedoAvailable() and line.isValid() and not line.text()
                and p.head.block().isValid() and p.head.block() != line)

    def _caret_moved(self) -> None:
        p = self._pending
        if p is None or self._busy:
            return
        here = self.edit.textCursor().block()
        if here in (p.head.block(), p.line.block()):
            return
        QTimer.singleShot(0, lambda: self._take_back(p))

    def _take_back(self, p: _Pending) -> None:
        """The caret left a stock heading just written with nothing typed under it: Ctrl+Z's own step takes its two lines
        off again, and Ctrl+Y can't put them back. Anything typed since, and it stays."""
        if self._pending is not p:
            return
        self._pending = None
        if not self._untouched(p):
            return
        doc = self.edit.document()
        self._busy = True
        try:
            doc.undo()
            doc.clearUndoRedoStacks(QTextDocument.Stacks.RedoStack)
        finally:
            self._busy = False
        if p.first_state is not None and doc.begin().isValid():
            doc.begin().setUserState(p.first_state)
        self.edit.refold()

    # -- the outline --
    def outline_at(self, entries: list) -> list:
        """``NotesEdit.outline``'s entries with the drawn Meetings heading among them where it's drawn (``Drawn``): before
        its line's entry, or last when it's under the last line. None at a typed Meetings heading, which is listed itself."""
        if not self.drawn() or self.typed_mode():
            return entries
        marker = (Drawn(self), 1, False)
        at = self._at.block() if self._at is not None else None
        if at is None:
            return [*entries, marker]
        out, put = [], False
        for e in entries:
            if not put and e[0].blockNumber() >= at.blockNumber():
                out.append(marker)
                put = True
            out.append(e)
        return out if put else [*out, marker]

    def go_to(self) -> None:
        """The outline's or Jump to's pick: the Meetings heading unzoomed and shown, its page's caret left where it is."""
        if self.edit.zoom.depth:
            self.edit.zoom.clear()
            self.edit.refold()
        if self._at is not None and not self._at.block().isVisible():
            self.edit.reveal(self._at.block())
        self.place()


def joinable(doc: QTextDocument) -> bool:
    """Whether Ctrl+Z's last step is an edit block, which a change can join without becoming part of the step before it
    or a step of its own. Qt says so only by a signal: an empty join emits ``undoCommandAdded`` when, and only when, the
    last command is part of an edit block (a typed character's isn't), and changes nothing either way."""
    fired: list[bool] = []
    note = lambda: fired.append(True)  # noqa: E731 - a one-line slot
    doc.undoCommandAdded.connect(note)
    try:
        c = QTextCursor(doc)
        c.joinPreviousEditBlock()
        c.endEditBlock()
    finally:
        doc.undoCommandAdded.disconnect(note)
    return bool(fired)


def is_drawn(entry) -> bool:
    """Whether an outline entry's block is the drawn Meetings heading."""
    return bool(getattr(entry, "drawn", False))
