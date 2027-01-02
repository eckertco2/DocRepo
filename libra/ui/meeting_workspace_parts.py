"""What the meeting workspace's columns are drawn with (release 5.314; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 6, and its mock ``docs/ui-design/meeting-workspace-mock/``).

- ``Wrapped`` lays words out for a width, cut after so many lines; ``Painted`` is a widget that draws itself from such words
  and says its height for a width; ``Stack`` puts such widgets one under another and moves only what follows one that changed,
  so a press on one row of seventy draws that row (release 5.308's rule).
- ``Head`` is a column's head: its round number, or a tick once its work's done, its name and its count, along the top or
  down a strip. A follow-up dropped on Screen's goes back to the list.
- ``Card`` is a follow-up in the list or a block: its words, its owner, its block's number, ⋯ for its menu; picked by a click,
  dragged from there.
- ``Field`` is a field that opens a list (a block's Owner and Under), a path in it as crumbs.

Every word drawn here is plain text: a proposal's words are data, never markup.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap, QTextLayout, QTextOption
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QScrollArea, QSizePolicy, QWidget

from libra.ui import tokens
from libra.ui.icons import icon

if TYPE_CHECKING:
    from libra.ui.meeting_workspace import MeetingWorkspace

#: A follow-up being dragged: a format of its own, so nothing from outside is ever taken for one (decision 1517).
MIME = "application/x-libra-follow-up"
#: How often a view moves on while a drag is held near its edge.
EDGE_MS = 30
STRIP, LIST, WIDE = "strip", "list", "wide"


def colour(name: str) -> QColor:
    return QColor(tokens.colour(name))


def one_line(text: str) -> str:
    return " ".join(text.split())


# ---- words laid out ----
class Wrapped:
    """Words laid out for a width: its lines and their height, and whether ``limit`` lines cut them (the last then ends in
    an ellipsis)."""

    def __init__(self, text: str, font: QFont, width: int, limit: int | None = None) -> None:
        self.font, self.metrics = font, QFontMetrics(font)
        self.lines: list[str] = []
        self.cut = False
        text = one_line(text)
        layout = QTextLayout(text, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while text:
            line = layout.createLine()
            if not line.isValid():
                break
            if limit is not None and len(self.lines) == limit:
                self.cut = True
                break
            line.setLineWidth(max(width, 20))
            # a line's place is in UTF-16 units, as Qt counts; a character outside the first plane is two of them
            raw = text.encode("utf-16-le")
            start = line.textStart() * 2
            self.lines.append(raw[start:start + line.textLength() * 2].decode("utf-16-le", "ignore").rstrip())
            last = raw[start:].decode("utf-16-le", "ignore")
        layout.endLayout()
        if self.cut:
            self.lines[-1] = self.metrics.elidedText(last, Qt.TextElideMode.ElideRight, max(width, 20)) if limit else ""
            if not self.lines[-1].endswith("…"):
                self.lines[-1] = self.metrics.elidedText(self.lines[-1] + "…", Qt.TextElideMode.ElideRight, max(width, 20))
        self.step = self.metrics.height() + 1
        self.height = self.step * len(self.lines)

    def draw(self, p: QPainter, x: int, y: int, ink: QColor) -> int:
        """Drawn from ``x``, ``y``; the y under it."""
        p.setFont(self.font)
        p.setPen(ink)
        for line in self.lines:
            p.drawText(x, y + self.metrics.ascent(), line)
            y += self.step
        return y


class Painted(QWidget):
    """A widget that draws itself and says its height for a width (``height_for``)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def height_for(self, width: int) -> int:
        raise NotImplementedError


class Words(Painted):
    """A line or two of words with a bold lead: Screen's heads, the list's hint."""

    def __init__(self, lead: str, words: str = "", margins: tuple[int, int, int, int] = (20, 10, 20, 6), size: float = tokens.CAPTION) -> None:
        super().__init__()
        self.lead, self.words, self.margins, self.size = lead, words, margins, size
        self.setAccessibleName(one_line(f"{lead} {words}"))

    def set_words(self, lead: str, words: str) -> bool:
        """The words changed; True when they were."""
        if (lead, words) == (self.lead, self.words):
            return False
        self.lead, self.words = lead, words
        self.setAccessibleName(one_line(f"{lead} {words}"))
        self.update()
        return True

    def _laid(self, width: int) -> tuple[Wrapped | None, Wrapped, int]:
        left, _top, right, _bottom = self.margins
        room = width - left - right
        lead = Wrapped(self.lead, tokens.ui_font(self.size, semibold=True), room) if self.lead else None
        at = lead.metrics.horizontalAdvance(self.lead) + 10 if lead is not None else 0
        beside = at and at + QFontMetrics(tokens.ui_font(self.size)).horizontalAdvance(self.words) <= room
        return lead, Wrapped(self.words, tokens.ui_font(self.size), room), at if beside or lead is None else -1

    def height_for(self, width: int) -> int:
        lead, words, at = self._laid(width)
        inner = max(lead.height if lead else 0, words.height) if at >= 0 else (lead.height if lead else 0) + words.height
        return self.margins[1] + inner + self.margins[3]

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        lead, words, at = self._laid(self.width())
        x, y = self.margins[0], self.margins[1]
        if lead is not None:
            under = lead.draw(p, x, y, colour("text"))
            y = y if at >= 0 else under
        words.draw(p, x + max(at, 0), y, colour("text2"))
        p.end()


class Stack(QWidget):
    """Widgets one under another, each its ``height_for`` the width (or its size hint). ``refit`` lays out from one that
    changed on; the rest stay where they are."""

    def __init__(self, gap: int = 0, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> None:
        super().__init__(objectName="mwStack")
        self.gap, self.margins = gap, margins
        self.items: list[QWidget] = []
        self._heights: dict[int, tuple[int, int]] = {}  # each one's width and height, as last asked

    def set_items(self, items: Sequence[QWidget]) -> None:
        for w in self.items:
            if w not in items:
                w.hide()
                w.deleteLater()
        self.items = list(items)
        self._heights = {}
        for w in self.items:
            w.setParent(self)
            w.show()
        self.refit()

    def _height(self, w: QWidget, width: int) -> int:
        kept = self._heights.get(id(w))
        if kept is None or kept[0] != width:
            tall = w.height_for(width) if hasattr(w, "height_for") else w.sizeHint().height()
            kept = self._heights[id(w)] = (width, tall)
        return kept[1]

    def refit(self, changed: QWidget | None = None) -> None:
        if changed is not None:
            self._heights.pop(id(changed), None)
        left, y, right, bottom = self.margins
        width = max(0, self.width() - left - right)
        for w in self.items:
            if w.isHidden():
                continue
            tall = self._height(w, width)
            where = QRect(left, y, width, tall)
            if w.geometry() != where:
                w.setGeometry(where)
            y += tall + self.gap
        self.setMinimumHeight(y + bottom)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.refit()


class Scroll(QScrollArea):
    """A scroll area over a stack or a board, on the ground it stands on; ``edge`` scrolls it as a drag nears its top or foot."""

    def __init__(self, inner: QWidget) -> None:
        super().__init__(objectName="mwScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.viewport().setAutoFillBackground(False)
        self.setWidget(inner)
        inner.setAutoFillBackground(False)

        self._by = 0
        self._edge = QTimer(self)
        self._edge.setInterval(EDGE_MS)
        self._edge.timeout.connect(lambda: self.verticalScrollBar().setValue(self.verticalScrollBar().value() + self._by))

    def edge(self, at: QPoint) -> None:
        """A drag at ``at``, in the viewport: near an edge the view moves on, for as long as it's held there."""
        near = tokens.SPACE["xxxl"]
        self._by = -tokens.SPACE["l"] if at.y() < near else tokens.SPACE["l"] if at.y() > self.viewport().height() - near else 0
        if not self._by:
            self._edge.stop()
        elif not self._edge.isActive():
            self._edge.start()

    def stop_edge(self) -> None:
        self._edge.stop()

    def reveal(self, w: QWidget) -> None:
        """A widget in it scrolled into view, its top first when it's taller than the view."""
        inner = self.widget()
        top = w.mapTo(inner, QPoint(0, 0)).y()
        bar, tall = self.verticalScrollBar(), self.viewport().height()
        if top < bar.value() or w.height() >= tall:
            bar.setValue(top)
        elif top + w.height() > bar.value() + tall:
            bar.setValue(top + w.height() - tall)


# ---- small things drawn ----
def draw_tick(p: QPainter, box: QRect, on: bool, enabled: bool = True) -> None:
    """A row's tick box, filled in the accent with a tick when it's approved."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(box).adjusted(0.75, 0.75, -0.75, -0.75)
    lit = on and enabled
    p.setPen(QPen(tokens.tick_fill(r) if lit else colour("control"), 1.5))
    p.setBrush(tokens.tick_fill(r) if lit else colour("control" if on else "content"))
    p.drawRoundedRect(r, tokens.RADIUS_BOX, tokens.RADIUS_BOX)
    if on:
        draw_mark(p, box, colour("on_accent"))
    p.restore()


def draw_mark(p: QPainter, box: QRect, ink: QColor) -> None:
    """A tick's two strokes in a box."""
    s = box.width() / 20
    p.setPen(QPen(ink, 1.8 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    x, y = box.x(), box.y()
    p.drawPolyline([QPointF(x + 5.5 * s, y + 10.4 * s), QPointF(x + 8.7 * s, y + 13.5 * s), QPointF(x + 14.6 * s, y + 6.8 * s)])


def draw_chip(p: QPainter, words: Wrapped, x: int, y: int, ink: str, ground: str) -> int:
    """Words on a tinted ground, a caution or a number; the y under it."""
    wide = max((words.metrics.horizontalAdvance(x_) for x_ in words.lines), default=0)
    box = QRectF(x, y, wide + 16, words.height + 6)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(colour(ground))
    p.drawRoundedRect(box, tokens.RADIUS_BOX, tokens.RADIUS_BOX)
    p.restore()
    words.draw(p, x + 8, y + 3, colour(ink))
    return y + words.height + 6


# ---- a column's head ----
class Head(Painted):
    """A column's head: always there, along the top or down a strip. A click opens its column (``opened``)."""

    opened = Signal()

    def __init__(self, win: MeetingWorkspace, number: int, name: str) -> None:
        super().__init__()
        self.win, self.number, self.name = win, number, name
        self.count, self.open, self.done, self.off, self.over = "", False, False, False, False
        self.strip = False
        self.room = 0  # what the buttons at its right take
        #: Whether a follow-up may be dropped on it: Screen's, while it's a strip or a list.
        self.takes: Callable[[], bool] = lambda: False
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def show_as(self, *, count: str, open_: bool, done: bool, off: bool, strip: bool) -> None:
        new = (count, open_, done, off, strip)
        if new == (self.count, self.open, self.done, self.off, self.strip):
            return
        self.count, self.open, self.done, self.off, self.strip = new
        self.setAccessibleName(one_line(f"{self.name} {count}"))
        self.setCursor(Qt.CursorShape.ArrowCursor if open_ or off else Qt.CursorShape.PointingHandCursor)
        self.setToolTip("" if open_ else f"Open {self.name} (Ctrl+{self.number})" if not off else "Opens once the tasks are made")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.over:
            p.fillRect(self.rect(), colour("selected"))
            p.setPen(QPen(colour("accent"), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))
        elif self.underMouse() and not self.open and not self.off:
            p.fillRect(self.rect(), colour("hover"))
        side = tokens.SIZE["mw_badge"]
        badge = QRect((self.width() - side) // 2, tokens.SIZE["mw_gap"], side, side) if self.strip else QRect(
            tokens.SIZE["mw_gap"] + (4 if self.open else 0), (self.height() - side) // 2, side, side)
        ticked = self.done and not self.open
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour("accent_fill" if self.open else "success_bg" if ticked else "sunken"))
        p.drawEllipse(badge)
        if ticked:
            draw_mark(p, badge, colour("success"))
        else:
            p.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
            p.setPen(colour("on_accent" if self.open else "text3" if self.off else "text2"))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(self.number))
        name, small = tokens.ui_font(tokens.VIEW_TITLE, semibold=True), tokens.ui_font(tokens.CAPTION)
        ink = colour("text3" if self.off else "text")
        if self.strip:  # down the strip, read from the top
            p.translate(self.width() / 2, badge.bottom() + 12)
            p.rotate(90)
            x, middle = 0, 0
            room = self.height() - badge.bottom() - 20
        else:
            x, middle = badge.right() + 11, self.height() // 2
            room = self.width() - self.room - 8
        for words, font, pen in ((self.name, name, ink), (self.count, small, colour("text3" if self.off else "text2"))):
            fm = QFontMetrics(font)
            left = room - x
            if not words or left < 16:
                continue
            p.setFont(font)
            p.setPen(pen)
            said = fm.elidedText(words, Qt.TextElideMode.ElideRight, int(left))
            p.drawText(int(x), int(middle + (fm.ascent() - fm.descent()) / 2), said)
            x += fm.horizontalAdvance(said) + 11
        p.end()

    def height_for(self, width: int) -> int:
        return tokens.SIZE["mw_head"]

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()) and not self.open:
            self.opened.emit()

    # a follow-up dropped on Screen's head goes back to the list (1521)
    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        takes = self.takes() and event.mimeData().hasFormat(MIME) and self.win.dragging is not None
        self.set_over(takes)
        event.setAccepted(takes)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.set_over(False)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.set_over(False)
        if self.takes() and event.mimeData().hasFormat(MIME) and self.win.dragging is not None:
            from libra.meeting_groups import OUT

            self.win.drop_on(OUT)
            event.acceptProposedAction()

    def set_over(self, on: bool) -> None:
        if on != self.over:
            self.over = on
            self.update()


# ---- a follow-up as a card ----
@dataclass(frozen=True)
class CardState:
    """How a card stands: its words, the small words under them, the number of the block it's in (0 for none), picked, and
    whether it's the row the keys are on."""

    words: str
    small: str = ""
    number: int = 0
    picked: bool = False
    current: bool = False
    still: bool = False  # nothing to pick, drag or move: the tasks are made


class Card(Painted):
    """A follow-up in the list or in a block. The window picks, moves and drags it."""

    def __init__(self, win: MeetingWorkspace, row: str, state: CardState, where: str) -> None:
        super().__init__()
        self.win, self.row, self.state, self.where = win, row, state, where  # "list", or its block's ID
        self._pressed: QPoint | None = None
        self._laid: tuple[int, Wrapped, Wrapped | None] | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._named()

    def _named(self) -> None:
        s = self.state
        self.setAccessibleName(one_line(f"{s.words}. {s.small}" + (f". In task {s.number}" if s.number else "") + (". Picked" if s.picked else "")))
        self.setCursor(Qt.CursorShape.ArrowCursor if s.still else Qt.CursorShape.OpenHandCursor)
        self.setToolTip(f"In task {s.number}" if s.number else "")

    def show_state(self, state: CardState) -> bool:
        """The card as it stands now; True when its height may have changed."""
        if state == self.state:
            return False
        was, self.state = self.state, state
        words = (was.words, was.small, bool(was.number)) != (state.words, state.small, bool(state.number))
        if words:
            self._laid = None
        self._named()
        self.update()
        return words

    def _menu_box(self) -> QRect:
        side = tokens.SIZE["control_s"]
        return QRect(self.width() - side - 4, 5, side, side)

    def _lay(self, width: int) -> tuple[Wrapped, Wrapped | None]:
        if self._laid is None or self._laid[0] != width:
            room = width - 10 - (12 if self.state.still else tokens.SIZE["control_s"] + 8) - (30 if self.state.number else 0)
            self._laid = (width, Wrapped(self.state.words, tokens.ui_font(tokens.BODY), room, 4),
                          Wrapped(self.state.small, tokens.ui_font(tokens.CAPTION), room, 1) if self.state.small else None)
        return self._laid[1], self._laid[2]

    def height_for(self, width: int) -> int:
        words, small = self._lay(width)
        return max(16 + words.height + (small.height if small else 0), tokens.SIZE["control_s"] + 10)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        s = self.state
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        inside = self.where == "list" and s.number > 0
        edge = "accent" if s.picked or s.current else "control" if self.underMouse() and not s.still else "stroke_strong"
        p.setPen(QPen(colour(edge), 2 if s.current else 1))
        p.setBrush(colour("selected") if s.picked else Qt.BrushStyle.NoBrush if inside else colour("content"))
        inset = 1.0 if s.current else 0.5
        p.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), tokens.RADIUS, tokens.RADIUS)
        words, small = self._lay(self.width())
        y = words.draw(p, 10, 8, colour("text2" if inside else "text"))
        if small is not None:
            small.draw(p, 10, y, colour("text2"))
        right = self.width() - 8
        if not s.still:
            box = self._menu_box()
            icon("more").paint(p, box.adjusted(4, 4, -4, -4))
            right = box.x() - 2
        if s.number:
            font = tokens.ui_font(tokens.CAPTION, semibold=True)
            fm = QFontMetrics(font)
            wide = max(fm.horizontalAdvance(str(s.number)) + 12, 20)
            chip = QRect(right - wide, 7, wide, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour("selected"))
            p.drawRoundedRect(chip, tokens.RADIUS_BOX, tokens.RADIUS_BOX)
            p.setFont(font)
            p.setPen(colour("accent"))
            p.drawText(chip, Qt.AlignmentFlag.AlignCenter, str(s.number))
        p.end()

    # -- picking and dragging --
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.state.still or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        at = event.position().toPoint()
        event.accept()
        if self._menu_box().contains(at):
            self.win.show_menu(self.row, self.mapToGlobal(self._menu_box().bottomLeft()))
            return
        self._pressed = at
        self.win.press_card(self.row, event.modifiers())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._pressed is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self._pressed).manhattanLength() < QApplication.startDragDistance():
            return
        start, self._pressed = self._pressed, None
        self.win.drag_cards(self, start)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._pressed is not None:
            self._pressed = None
            self.win.release_card(self.row, event.modifiers())

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if not self.state.still:
            self.win.show_menu(self.row, event.globalPos())

    def picture(self, count: int) -> QPixmap:
        """What follows the pointer: this card, and how many go with it."""
        pic = self.grab()
        if count > 1:
            p = QPainter(pic)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            chip = QRect(self.width() - 34, 4, 28, 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour("accent_fill"))
            p.drawRoundedRect(chip, tokens.RADIUS_L, tokens.RADIUS_L)
            p.setPen(colour("on_accent"))
            p.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
            p.drawText(chip, Qt.AlignmentFlag.AlignCenter, str(count))
            p.end()
        return pic


# ---- a field that opens a list ----
class Field(QAbstractButton):
    """A block's Owner or Under: words, or a path as crumbs with what's to be made in the accent; a click, Enter, Space or
    Down opens its list."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.parts: list[tuple[str, bool]] = []
        self.none = "None"
        self.setObjectName("mwPick")
        self.setAccessibleName(name)
        self.name = name
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(tokens.FIELD)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_parts(self, parts: Sequence[tuple[str, bool]], none: str) -> None:
        self.parts, self.none = list(parts), none
        said = " › ".join(f"+ {w}" if made else w for w, made in self.parts) or none
        self.setAccessibleDescription(said)
        self.setToolTip(said if len(self.parts) > 1 else "")
        self.update()

    def said(self) -> str:
        return self.accessibleDescription()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(80, tokens.FIELD)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(60, tokens.FIELD)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        focus = self.hasFocus()
        p.setPen(QPen(colour("accent" if focus else "control" if self.underMouse() else "stroke_strong"), 2 if focus else 1))
        p.setBrush(colour("content"))
        inset = 1.0 if focus else 0.5
        p.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), tokens.RADIUS, tokens.RADIUS)
        mark = QRect(self.width() - 22, (self.height() - 14) // 2, 14, 14)
        icon("chevron-down", size=14).paint(p, mark)
        plain, bold = tokens.ui_font(tokens.BODY), tokens.ui_font(tokens.BODY, semibold=True)
        x, room = 9, mark.x() - 6
        y = (self.height() + QFontMetrics(plain).ascent() - QFontMetrics(plain).descent()) // 2
        if not self.parts:
            p.setFont(plain)
            p.setPen(colour("text2"))
            p.drawText(x, y, QFontMetrics(plain).elidedText(self.none, Qt.TextElideMode.ElideRight, room - x))
            p.end()
            return
        gap = QFontMetrics(plain).horizontalAdvance(" › ")

        def wide(parts: Sequence[tuple[str, bool]]) -> int:
            return sum(QFontMetrics(bold if m else plain).horizontalAdvance(f"+ {w}" if m else w) for w, m in parts) + gap * (len(parts) - 1)

        shown = list(self.parts)
        while len(shown) > 1 and wide(shown) + (gap * 2 if len(shown) < len(self.parts) else 0) > room - x:
            shown.pop(0)  # the lowest is what matters: the top goes first, into the "…"
        if len(shown) < len(self.parts):
            p.setFont(plain)
            p.setPen(colour("text3"))
            p.drawText(x, y, "… › ")
            x += QFontMetrics(plain).horizontalAdvance("… › ")
        for i, (w, made) in enumerate(shown):
            font = bold if made else plain
            fm = QFontMetrics(font)
            words = fm.elidedText(f"+ {w}" if made else w, Qt.TextElideMode.ElideRight, room - x)
            p.setFont(font)
            p.setPen(colour("accent" if made else "text"))
            p.drawText(x, y, words)
            x += fm.horizontalAdvance(words)
            if i + 1 < len(shown):
                p.setFont(plain)
                p.setPen(colour("text3"))
                p.drawText(x, y, " › ")
                x += gap
        p.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down) and not event.modifiers():
            self.click()
            return
        super().keyPressEvent(event)


# ---- a made task's line ----
@dataclass
class Line:
    """A task made, or a parent: its number or "Parent", its name, and where it went."""

    head: str
    name: str
    where: str
    task: str = ""
    laid: dict[int, Any] = field(default_factory=dict)


class MadeRow(Painted):
    """A task made, in Group and Execute: a click opens it in Libra."""

    clicked = Signal(str)

    def __init__(self, line: Line) -> None:
        super().__init__()
        self.line = line
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAccessibleName(one_line(f"{line.head} {line.name}. {line.where}"))
        if line.task:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip("Open it in Libra")

    def _lay(self, width: int) -> tuple[Wrapped, Wrapped, bool, int]:
        kept = self.line.laid.get(width)
        if kept is None:
            first, narrow = 86, width < 560
            room = width - 40 - first
            names = room if narrow else (room - 14) // 2
            kept = (Wrapped(self.line.name, tokens.ui_font(tokens.BODY, semibold=True), names),
                    Wrapped(self.line.where, tokens.ui_font(tokens.CAPTION), names), narrow, first)
            self.line.laid = {width: kept}
        return kept

    def height_for(self, width: int) -> int:
        name, where, narrow, _first = self._lay(width)
        return 22 + (name.height + where.height if narrow else max(name.height, where.height + 2)) + 1

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        if self.underMouse() and self.line.task:
            p.fillRect(self.rect(), colour("hover"))
        name, where, narrow, first = self._lay(self.width())
        Wrapped(self.line.head, tokens.ui_font(tokens.CAPTION), first).draw(p, 20, 12, colour("text2"))
        y = name.draw(p, 20 + first, 11, colour("text"))
        if narrow:
            where.draw(p, 20 + first, y, colour("text2"))
        else:
            where.draw(p, 20 + first + (self.width() - 40 - first - 14) // 2 + 14, 13, colour("text2"))
        p.fillRect(0, self.height() - 1, self.width(), 1, colour("stroke"))
        p.end()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton and self.line.task and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.line.task)


def keys_words(*pairs: tuple[str, str]) -> str:
    """The foot's keys, each a cap and what it does, as rich text of this module's own words."""
    edge, ground = tokens.colour("stroke_strong"), tokens.colour("content")
    cap = f'<span style="background:{ground};border:1px solid {edge};color:{tokens.colour("text")}">&nbsp;%s&nbsp;</span>&nbsp;%s'
    return "&nbsp;&nbsp;&nbsp; ".join(cap % (key, does.replace(" ", "&nbsp;")) for key, does in pairs)


def foot_keys(words: str) -> QLabel:
    label = QLabel(words, objectName="mwKeys")
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label
