"""The markup window (release 5.256, the design workspace's ``docs/mods/notes-tasks-plan.md``, release H: decisions 1110 and
1111). Not ``markup``, which is the notes' formatting.

A double-click on a picture on a notes page opens it here (``mark_up``), at the picture's size up to 90% of the screen,
fitted to the window. Its tools, in the mock's order (board 9): Pick (V), Arrow (A), Box (B), Text (T, words on a white
ground), Highlight (H, a translucent band) and Crop (C); its colours red, the first, then yellow, blue and black, fixed
(``colours.MARKS``): they're drawn into the picture, so they're the same in every theme, where the window round them is
the theme's. A mark is picked with Pick or by pressing on it with any tool but Crop (a highlight only with Pick, so the
others draw over it): then it moves with a drag, Delete removes it, and a colour recolours it. Ctrl+Z and Ctrl+Y undo and redo every step (``QUndoStack``). Esc or Cancel throws
the marks away, asking first when there are any (``FormDialog.ask_discard``).

Save (Ctrl+S, Ctrl+Enter) draws the picture with its marks, cropped, into PNG bytes (``png``) and closes. **The window writes
nothing itself**: ``edits.add_marked_picture`` writes the marked-up copy through SafeFS, a new file of the task, and the
picture's line points at it (``NotesEdit.set_picture_ref``). The original stays a file of the task, unchanged. Drawn with
Qt's own graphics view: no new package.

In the capture window (the plan's step 5), a double-click on a picture in the text opens it here too: the copy takes the
picture's place in the text, a picture of the text like a pasted one, and the original goes with the capture as a row of
its file list, "<name> (original).png" (``CaptureWindow.mark_up_picture``); nothing is written before Save.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap,
                           QPolygonF, QShortcut, QTextCursor, QUndoCommand, QUndoStack)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGraphicsItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView, QHBoxLayout,
                               QLabel, QPushButton, QStyle, QStyleOptionGraphicsItem, QVBoxLayout, QWidget)

from docrepo import captures, edits
from docrepo.colours import MARK_GROUND, MARKS
from docrepo.safe_fs import WriteRefused
from docrepo.save import SaveError
from docrepo.ui import tokens
from docrepo.ui.icons import icon, tinted
from docrepo.ui.style import style_sheet
from docrepo.ui.widgets import FormDialog, InfoButton

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.task_pane import TaskPane

#: The tools, in the toolbar's order: (its key, its name, its key on the keyboard, its icon, what it does).
TOOLS = (
    ("pick", "Pick", "V", "mark-pick", "pick a mark to move it, recolour it or remove it"),
    ("arrow", "Arrow", "A", "mark-arrow", "drag from where it starts to what it points at"),
    ("box", "Box", "B", "mark-box", "drag across what to box"),
    ("text", "Text", "T", "mark-text", "click where the words go, and type"),
    ("highlight", "Highlight", "H", "highlight", "drag across what to highlight"),
    ("crop", "Crop", "C", "crop", "drag across the part to keep"),
)
#: The tool the window opens on: the first that draws.
FIRST_TOOL = "arrow"
#: What the line under the picture says for each tool, while nothing is picked.
SAID = {
    "pick": "Pick: click a mark to pick it, or drag round several. A picked mark moves with a drag; Delete removes it.",
    "arrow": "Arrow: drag from where it starts to what it points at.",
    "box": "Box: drag across what to box.",
    "text": "Text: click where the words go, and type. Esc or a click elsewhere ends them.",
    "highlight": "Highlight: drag across what to highlight.",
    "crop": "Crop: drag across the part to keep. Ctrl+Z puts the rest back.",
}
#: The default colour, the first of ``MARKS``.
FIRST_COLOUR = next(iter(MARKS))
#: The marks' sizes, in the picture's own pixels for a picture up to ``UNIT_PX`` across, and in proportion beyond it
#: (``unit_of``), so a mark on a full-screen screenshot still reads on the notes page, which shows it 560 px wide.
UNIT_PX = 700
STROKE = 3.0          # an arrow's and a box's line
HEAD_LENGTH = 3.4     # an arrow's head, in lines' widths, and its half width
HEAD_HALF = 1.7
WORDS_PX = 14         # a text box's words
WORDS_EDGE = 1.5      # its edge, in its words' colour
WORDS_ROOM = 5        # the room round its words
HIGHLIGHT_ALPHA = 0.42
MARK_ROUND = 2        # a highlight's and a text box's corners
#: A picked mark (never in the saved copy): its dashed outline this far outside it, and a picked arrow's square handles at its
#: ends this big, in pixels on the screen; ``PICK_ROOM`` is the room each mark keeps round it for them, in its own units.
PICK_GAP = 3
HANDLE = 7
PICK_ROOM = 10
#: How far the pointer moves, on the screen, before a drag draws anything (a click alone draws no arrow, box or crop).
MIN_DRAG = 4
#: The room round the picture in the window, and the share of the screen the window may take.
CANVAS_PAD = 24
SCREEN_SHARE = 0.9
#: A tool's button (the mock's 34 px row) and a colour's swatch, with the room for its ring.
TOOL_HEIGHT = 34
SWATCH = 22
SWATCH_BOX = 30


def unit_of(size: QSize) -> float:
    """How big the marks are drawn on a picture of ``size``: 1 up to ``UNIT_PX`` across, and in proportion beyond."""
    return max(1.0, max(size.width(), size.height()) / UNIT_PX)


def _outline_pen() -> QPen:
    """A picked mark's dashed outline: the window's accent, a pixel on the screen whatever the zoom. Never saved."""
    pen = QPen(QColor(tokens.colour("accent")), 1, Qt.PenStyle.DashLine)
    pen.setCosmetic(True)
    return pen


def _on_screen(p: QPainter, px: float) -> float:
    """``px`` pixels on the screen in the units ``p`` paints in, whatever the window's zoom."""
    return px / (abs(p.worldTransform().m11()) or 1.0)


def _picked_outline(p: QPainter, rect: QRectF) -> None:
    """A picked mark's dashed outline, a little outside ``rect``."""
    gap = _on_screen(p, PICK_GAP)
    p.setPen(_outline_pen())
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(rect.adjusted(-gap, -gap, gap, gap))


def _handles(p: QPainter, points: Iterable[QPointF]) -> None:
    """A picked arrow's ends: small white squares edged in the accent, as the mock's board 9 draws them."""
    size = _on_screen(p, HANDLE)
    pen = QPen(QColor(tokens.colour("accent")), 1)
    pen.setCosmetic(True)
    p.setPen(pen)
    p.setBrush(QColor(MARK_GROUND))
    for at in points:
        p.drawRect(QRectF(at.x() - size / 2, at.y() - size / 2, size, size))


def _stroked(path: QPainterPath, width: float) -> QPainterPath:
    """``path``'s outline ``width`` wide: what a press finds a thin mark by."""
    s = QPainterPathStroker()
    s.setWidth(width)
    s.setCapStyle(Qt.PenCapStyle.RoundCap)
    return s.createStroke(path)


# ---- the marks ----
class ArrowMark(QGraphicsItem):
    """An arrow from ``tail`` to ``point``, its head filled, in the item's own coordinates (it moves by its position)."""

    kind = "arrow"

    def __init__(self, tail: QPointF, point: QPointF, colour: str, unit: float) -> None:
        super().__init__()
        self.tail, self.point, self.colour, self.unit = QPointF(tail), QPointF(point), colour, unit
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable | QGraphicsItem.GraphicsItemFlag.ItemIsMovable)

    @property
    def width(self) -> float:
        return STROKE * self.unit

    def set_points(self, tail: QPointF, point: QPointF) -> None:
        self.prepareGeometryChange()
        self.tail, self.point = QPointF(tail), QPointF(point)

    def set_colour(self, colour: str) -> None:
        self.colour = colour
        self.update()

    def _head(self) -> tuple[QPolygonF, QPointF]:
        """The head's triangle, and where the line meets it (so the line's round end doesn't show past the point)."""
        line = QLineF(self.point, self.tail)
        length = max(line.length(), 1e-6)
        ux, uy = line.dx() / length, line.dy() / length
        head = min(HEAD_LENGTH * self.width, length)
        half = HEAD_HALF * self.width * head / (HEAD_LENGTH * self.width)
        base = QPointF(self.point.x() + ux * head, self.point.y() + uy * head)
        nx, ny = -uy * half, ux * half
        return QPolygonF([self.point, QPointF(base.x() + nx, base.y() + ny), QPointF(base.x() - nx, base.y() - ny)]), base

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        m = HEAD_HALF * self.width + self.width + PICK_ROOM * self.unit
        return QRectF(self.tail, self.point).normalized().adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        path = QPainterPath(self.tail)
        path.lineTo(self.point)
        out = _stroked(path, max(3 * self.width, 10 * self.unit))
        out.addPolygon(self._head()[0])
        return out

    def paint(self, p: QPainter, _option, _widget=None) -> None:
        head, base = self._head()
        colour = QColor(self.colour)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(colour, self.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(self.tail, base)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawPolygon(head)
        if self.isSelected():
            p.setPen(_outline_pen())
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawLine(self.tail, self.point)
            _handles(p, (self.tail, self.point))


class _RectMark(QGraphicsItem):
    """A mark that's a rectangle: a box or a highlight."""

    kind = ""

    def __init__(self, rect: QRectF, colour: str, unit: float) -> None:
        super().__init__()
        self.rect, self.colour, self.unit = QRectF(rect).normalized(), colour, unit
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable | QGraphicsItem.GraphicsItemFlag.ItemIsMovable)

    def set_rect(self, rect: QRectF) -> None:
        self.prepareGeometryChange()
        self.rect = QRectF(rect).normalized()

    def set_colour(self, colour: str) -> None:
        self.colour = colour
        self.update()

    def _selected(self, p: QPainter, edge: float = 0.0) -> None:
        if self.isSelected():
            _picked_outline(p, self.rect.adjusted(-edge, -edge, edge, edge))


class BoxMark(_RectMark):
    """A box round something: its edge only, so what's in it shows, and a press inside it draws rather than picks."""

    kind = "box"

    @property
    def width(self) -> float:
        return STROKE * self.unit

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        m = self.width + PICK_ROOM * self.unit
        return self.rect.adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.rect)
        return _stroked(path, max(3 * self.width, 10 * self.unit))

    def paint(self, p: QPainter, _option, _widget=None) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(self.colour), self.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(self.rect)
        self._selected(p, self.width / 2)


class HighlightMark(_RectMark):
    """A translucent band over something, as a highlighter draws it."""

    kind = "highlight"

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        m = PICK_ROOM * self.unit
        return self.rect.adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.rect)
        return path

    def paint(self, p: QPainter, _option, _widget=None) -> None:
        colour = QColor(self.colour)
        colour.setAlphaF(HIGHLIGHT_ALPHA)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        corner = MARK_ROUND * self.unit
        p.drawRoundedRect(self.rect, corner, corner)
        self._selected(p)


class TextMark(QGraphicsTextItem):
    """A text box: words in the mark's colour on a white ground, edged in the same colour. Typed in place (``start``), and
    moved like the other marks once its words are done."""

    kind = "text"

    def __init__(self, colour: str, unit: float, words: str = "") -> None:
        super().__init__(words)
        self.colour, self.unit = colour, unit
        self.editing = False
        self.added = False     # whether its add is on the window's undo stack
        self.before = words    # its words when editing began
        self.on_done: Callable[[TextMark], None] | None = None
        font = tokens.ui_font(semibold=True)
        font.setPixelSize(max(8, round(WORDS_PX * unit)))
        self.setFont(font)
        self.document().setDocumentMargin(WORDS_ROOM * unit)
        self.setDefaultTextColor(QColor(colour))
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemIsFocusable)

    def set_colour(self, colour: str) -> None:
        self.colour = colour
        self.setDefaultTextColor(QColor(colour))
        self.update()

    def start(self) -> None:
        """Type its words: the caret at their end."""
        self.editing, self.before = True, self.toPlainText()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus()
        c = self.textCursor()
        c.movePosition(c.MoveOperation.End)
        self.setTextCursor(c)

    def stop(self) -> bool:
        """Its words are done: it's a mark again, to move. False when it wasn't being typed in."""
        if not self.editing:
            return False
        self.editing = False
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        c = self.textCursor()
        c.clearSelection()
        self.setTextCursor(c)
        if self.hasFocus():
            self.clearFocus()
        return True

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(event)
        if self.editing and self.on_done is not None:
            self.on_done(self)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() == Qt.Key.Key_Escape and self.on_done is not None:  # Esc ends the words, not the window
            self.on_done(self)
            event.accept()
            return
        super().keyPressEvent(event)

    def ground(self) -> QRectF:
        """Its white ground and edge, round its words, in its own units: the room for a picked outline left out."""
        return super().boundingRect()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        m = PICK_ROOM * self.unit
        return self.ground().adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.ground())
        return path

    def paint(self, p: QPainter, option, widget=None) -> None:
        r = self.ground()
        edge = WORDS_EDGE * self.unit
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(self.colour), edge))
        p.setBrush(QColor(MARK_GROUND))
        corner = MARK_ROUND * self.unit
        p.drawRoundedRect(r.adjusted(edge / 2, edge / 2, -edge / 2, -edge / 2), corner, corner)
        plain = QStyleOptionGraphicsItem(option)  # Qt's own dashed frame left out: the window draws its own
        plain.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        super().paint(p, plain, widget)
        if self.isSelected() or self.editing:
            _picked_outline(p, r)


MARK_TYPES = (ArrowMark, BoxMark, HighlightMark, TextMark)


# ---- what Ctrl+Z and Ctrl+Y undo and redo ----
class _Add(QUndoCommand):
    """Marks put on the picture. They're in the scene already when it's pushed: its first redo leaves them."""

    def __init__(self, scene: QGraphicsScene, items: list[QGraphicsItem], text: str) -> None:
        super().__init__(text)
        self.scene, self.items = scene, list(items)

    def redo(self) -> None:
        for item in self.items:
            if item.scene() is None:
                self.scene.addItem(item)

    def undo(self) -> None:
        for item in self.items:
            if item.scene() is not None:
                item.setSelected(False)
                self.scene.removeItem(item)


class _Remove(_Add):
    """Marks taken off: ``_Add`` the other way round."""

    def redo(self) -> None:
        super().undo()

    def undo(self) -> None:
        super().redo()


class _Move(QUndoCommand):
    """Marks moved by a drag: already where they are when it's pushed."""

    def __init__(self, moves: list[tuple[QGraphicsItem, QPointF, QPointF]]) -> None:
        super().__init__("Move")
        self.moves, self.first = moves, True

    def redo(self) -> None:
        if self.first:
            self.first = False
            return
        for item, _before, after in self.moves:
            item.setPos(after)

    def undo(self) -> None:
        for item, before, _after in self.moves:
            item.setPos(before)


class _Recolour(QUndoCommand):
    def __init__(self, items: list[QGraphicsItem], colour: str) -> None:
        super().__init__("Colour")
        self.items, self.colour = list(items), colour
        self.before = [item.colour for item in self.items]

    def redo(self) -> None:
        for item in self.items:
            item.set_colour(self.colour)

    def undo(self) -> None:
        for item, colour in zip(self.items, self.before, strict=True):
            item.set_colour(colour)


class _Words(QUndoCommand):
    """A text box's words changed: typed already when it's pushed."""

    def __init__(self, item: TextMark, before: str, after: str) -> None:
        super().__init__("Words")
        self.item, self.before, self.after, self.first = item, before, after, True

    def redo(self) -> None:
        if self.first:
            self.first = False
            return
        self.item.setPlainText(self.after)

    def undo(self) -> None:
        self.item.setPlainText(self.before)


class _Crop(QUndoCommand):
    def __init__(self, window: MarkupWindow, before: QRectF | None, after: QRectF | None) -> None:
        super().__init__("Crop")
        self.window, self.before, self.after = window, before, after

    def redo(self) -> None:
        self.window._set_crop(self.after)

    def undo(self) -> None:
        self.window._set_crop(self.before)


# ---- the picture, as the window shows it ----
class _Canvas(QGraphicsView):
    """The picture and its marks, fitted to the window (never past its own size), on the theme's sunken ground. Drawing
    tools draw by dragging; Pick, or a press on a mark with any tool but Crop (a highlight only Pick's), picks and moves.
    Keys it doesn't use go to the window."""

    def __init__(self, window: MarkupWindow) -> None:
        super().__init__(window.scene)
        self.w = window
        self.setObjectName("markupCanvas")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setBackgroundBrush(QColor(tokens.colour("sunken")))
        self._drag: tuple[str, QPointF, QPointF, QGraphicsItem | None] | None = None  # (tool, start, where it's at, the mark)
        self._moving: dict[QGraphicsItem, QPointF] = {}

    def fit(self) -> None:
        """The picture, or what the crop keeps, as big as the window lets it be, up to its own size, in the middle."""
        area = self.w.area()
        room = self.viewport().size()
        if area.width() <= 0 or area.height() <= 0 or room.width() <= 0:
            return
        scale = min((room.width() - 2 * CANVAS_PAD) / area.width(), (room.height() - 2 * CANVAS_PAD) / area.height(), 1.0)
        self.resetTransform()
        self.scale(max(scale, 0.05), max(scale, 0.05))
        self.setSceneRect(area)
        self.centerOn(area.center())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.fit()

    def drawForeground(self, p: QPainter, _rect) -> None:  # noqa: N802 - Qt's name
        """What only the window shows, never the saved copy: the part a crop leaves out, dimmed; a crop being dragged; and
        a hairline round the picture."""
        w = self.w
        keep = w.crop
        if self._drag is not None and self._drag[0] == "crop":
            keep = QRectF(self._drag[1], self._drag[2]).normalized().intersected(w.picture_rect)
        if keep is not None:
            outside = QPainterPath()
            outside.addRect(w.picture_rect)
            inside = QPainterPath()
            inside.addRect(keep)
            dim = QColor(tokens.colour("base"))
            dim.setAlphaF(0.82)
            p.fillPath(outside.subtracted(inside), dim)
        frame = QPen(QColor(tokens.colour("stroke_strong")), 1)
        frame.setCosmetic(True)
        p.setPen(frame)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(keep if keep is not None else w.picture_rect)

    def _screen_distance(self, a: QPointF, b: QPointF) -> float:
        return QLineF(self.mapFromScene(a).toPointF(), self.mapFromScene(b).toPointF()).length()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        w = self.w
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        at = self.mapToScene(event.position().toPoint())
        typing = w.typing()
        if typing is not None and not typing.mapRectToScene(typing.ground()).contains(at):
            w.end_words(typing)  # a press elsewhere ends the words, and does nothing more
            event.accept()
            return
        hit = w.mark_at(at)
        if isinstance(hit, HighlightMark) and w.tool != "pick" and not hit.isSelected():
            hit = None  # a highlight covers what's under it: a drawing tool draws over it, and Pick picks it
        if w.tool == "text" and isinstance(hit, TextMark):
            w.edit_words(hit)
            event.accept()
            return
        if w.tool == "pick" or (hit is not None and w.tool != "crop") or typing is not None:
            super().mousePressEvent(event)
            self._moving = {m: QPointF(m.pos()) for m in w.marks() if m.isSelected()}
            return
        at = w.clamp(at)
        if w.tool == "text":
            w.start_text(at)
            event.accept()
            return
        mark = w.new_mark(w.tool, at, at)
        if mark is not None:
            w.scene.clearSelection()
            w.scene.addItem(mark)
        self._drag = (w.tool, at, at, mark)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._drag is None:
            super().mouseMoveEvent(event)
            return
        tool, start, _now, mark = self._drag
        now = self.w.clamp(self.mapToScene(event.position().toPoint()))
        self._drag = (tool, start, now, mark)
        if isinstance(mark, ArrowMark):
            mark.set_points(start, now)
        elif isinstance(mark, _RectMark):
            mark.set_rect(QRectF(start, now))
        self.viewport().update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._drag is None:
            super().mouseReleaseEvent(event)
            moved = [(m, before, QPointF(m.pos())) for m, before in self._moving.items() if m.pos() != before and m.scene() is not None]
            self._moving = {}
            if moved:
                self.w.stack.push(_Move(moved))
            return
        tool, start, now, mark = self._drag
        self._drag = None
        far = self._screen_distance(start, now) >= MIN_DRAG
        if tool == "crop":
            if far:
                self.w.set_crop(QRectF(start, now))
            self.viewport().update()
        elif mark is not None:
            if far:
                self.w.put(mark)
            else:
                self.w.scene.removeItem(mark)  # a click alone draws nothing
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        hit = self.w.mark_at(self.mapToScene(event.position().toPoint()))
        if isinstance(hit, TextMark) and self.w.tool != "crop":  # a text box's words, to type in again
            self.w.edit_words(hit)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.w.typing() is not None:
            super().keyPressEvent(event)  # to the text box being typed in
            return
        event.ignore()  # the window's keys: the arrow keys don't scroll the picture away


# ---- the toolbar's buttons, painted from the theme's tokens ----
class _ToolButton(QAbstractButton):
    """A tool: its icon, its name and its key in grey, as the mock's board 9 draws them; the accent's tint while it's on."""

    def __init__(self, key: str, name: str, letter: str, icon_name: str, tip: str) -> None:
        super().__init__()
        self.key, self.letter, self.icon_name = key, letter, icon_name
        self.setText(name)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(f"{name} ({letter}): {tip}")
        self.setAccessibleName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        from PySide6.QtGui import QFontMetrics

        name = QFontMetrics(tokens.ui_font(tokens.BODY, semibold=True)).horizontalAdvance(self.text())
        letter = QFontMetrics(tokens.ui_font(tokens.CAPTION)).horizontalAdvance(self.letter)
        return QSize(9 + 16 + 6 + name + 6 + letter + 9, TOOL_HEIGHT)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        ground = "selected" if on else "hover" if self.underMouse() else ""
        if ground:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tokens.colour(ground)))
            p.drawRoundedRect(QRectF(self.rect()), tokens.RADIUS, tokens.RADIUS)
        ink = tokens.colour("accent" if on else "text")
        x = 9
        p.drawPixmap(x, (self.height() - 16) // 2, tinted(self.icon_name, ink, 16, self.devicePixelRatioF()))
        x += 16 + 6
        font = tokens.ui_font(tokens.BODY, semibold=on)
        p.setFont(font)
        p.setPen(QColor(ink))
        name_w = p.fontMetrics().horizontalAdvance(self.text())
        p.drawText(QRect(x, 0, name_w + 2, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        x += name_w + 6
        p.setFont(tokens.ui_font(tokens.CAPTION))
        p.setPen(QColor(tokens.colour("text3")))
        p.drawText(QRect(x, 0, self.width() - x, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.letter)
        p.end()


class _Swatch(QAbstractButton):
    """A colour: a round swatch of the mark's own colour, ringed while it's the one picked."""

    def __init__(self, name: str, value: str) -> None:
        super().__init__()
        self.name, self.value = name, value
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(f"{name}: new marks, and the picked ones")
        self.setAccessibleName(name)
        self.setFixedSize(SWATCH_BOX, SWATCH_BOX)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(SWATCH_BOX, SWATCH_BOX)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = QPointF(self.width() / 2, self.height() / 2)
        colour = QColor(self.value)
        # Its edge a shade darker (the mock's yellow), or the third grey where it's as dark as the ground (black, dark theme).
        near_ground = abs(colour.lightness() - QColor(tokens.colour("content")).lightness()) < 60
        p.setPen(QPen(QColor(tokens.colour("text3")) if near_ground else colour.darker(115), 1))
        p.setBrush(colour)
        p.drawEllipse(centre, SWATCH / 2, SWATCH / 2)
        if self.isChecked():  # a ring of the ground, then one of the words' colour, as the mock draws it
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(tokens.colour("content")), 2))
            p.drawEllipse(centre, SWATCH / 2 + 1, SWATCH / 2 + 1)
            p.setPen(QPen(QColor(tokens.colour("text")), 2))
            p.drawEllipse(centre, SWATCH / 2 + 3, SWATCH / 2 + 3)
        p.end()


# ---- the window ----
class MarkupWindow(FormDialog):
    """The markup window on one picture. ``png`` is the marked-up copy's PNG once it's saved; the window writes nothing."""

    def __init__(self, parent: QWidget | None, image: QImage, name: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Mark up {name}")
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.name = name
        self.png: bytes | None = None
        picture = QImage(image)
        picture.setDevicePixelRatio(1.0)  # one of the scene's units is one of the picture's pixels
        self.picture_rect = QRectF(0, 0, picture.width(), picture.height())
        self.unit = unit_of(picture.size())
        self.crop: QRectF | None = None
        self.tool = FIRST_TOOL
        self.colour = MARKS[FIRST_COLOUR]
        self._z = 0
        # The undo stack first, so it goes first when the window does: clearing it says its index changed, and what that
        # updates (the scene, the line under the picture) is still there.
        self.stack = QUndoStack(self)
        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(self.picture_rect)
        self.picture = self.scene.addPixmap(QPixmap.fromImage(picture))
        self.picture.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.picture.setZValue(-1)
        self._build()
        self.stack.indexChanged.connect(lambda _i: self._update())
        self.scene.selectionChanged.connect(self._update)
        QShortcut(QKeySequence("Ctrl+S"), self, self.save)
        self.pick_tool(FIRST_TOOL)
        self._size_to(picture.size())

    # ---- building ----
    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_tools())
        lay.addWidget(self._rule())
        self.view = _Canvas(self)
        lay.addWidget(self.view, 1)
        lay.addWidget(self._rule())
        lay.addWidget(self._build_foot())

    @staticmethod
    def _rule() -> QFrame:
        rule = QFrame(objectName="divider")
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFrameShadow(QFrame.Shadow.Plain)
        rule.setFixedHeight(1)
        return rule

    def _build_tools(self) -> QWidget:
        """The tools, the colours, then Undo and Redo at the right, as the mock's board 9 has them."""
        bar = QWidget()
        self.tools_bar = bar
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 9, 14, 9)
        row.setSpacing(2)
        tools, colours = QButtonGroup(bar), QButtonGroup(bar)  # one tool and one colour on, each apart from the other
        self.tool_buttons: dict[str, _ToolButton] = {}
        for key, name, letter, icon_name, tip in TOOLS:
            b = _ToolButton(key, name, letter, icon_name, tip)
            b.clicked.connect(lambda _=False, key=key: self.pick_tool(key))
            self.tool_buttons[key] = b
            tools.addButton(b)
            row.addWidget(b)
        bar_rule = QFrame(objectName="divider")
        bar_rule.setFrameShape(QFrame.Shape.VLine)
        bar_rule.setFrameShadow(QFrame.Shadow.Plain)
        bar_rule.setFixedSize(1, 22)
        row.addSpacing(10)
        row.addWidget(bar_rule)
        row.addSpacing(10)
        self.swatches: dict[str, _Swatch] = {}
        for name, value in MARKS.items():
            s = _Swatch(name, value)
            s.clicked.connect(lambda _=False, name=name: self.pick_colour(name))
            self.swatches[name] = s
            colours.addButton(s)
            row.addWidget(s)
        self.swatches[FIRST_COLOUR].setChecked(True)
        row.addStretch()
        self.undo_button = self._step_button("undo", "Undo (Ctrl+Z)", self.stack.undo)
        self.redo_button = self._step_button("redo", "Redo (Ctrl+Y)", self.stack.redo)
        self.stack.canUndoChanged.connect(self.undo_button.setEnabled)
        self.stack.canRedoChanged.connect(self.redo_button.setEnabled)
        row.addWidget(self.undo_button)
        row.addWidget(self.redo_button)
        return bar

    @staticmethod
    def _step_button(name: str, tip: str, run: Callable[[], None]) -> QPushButton:
        b = QPushButton(objectName="iconOnly")
        b.setIcon(icon(name))
        b.setToolTip(tip)
        b.setAccessibleName(tip.partition(" (")[0])
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setEnabled(False)
        b.clicked.connect(lambda _=False: run())
        return b

    def _build_foot(self) -> QWidget:
        """What's picked and what to do, then Cancel and Save, as a form's footer has them (release 5.193)."""
        from docrepo.ui.capture_facts import KeyedButton

        foot = QWidget()
        column = QVBoxLayout(foot)
        column.setContentsMargins(20, 12, 20, 12)
        column.setSpacing(8)
        note = QLabel()  # the "i" button's words, shown with Show hints on (help_text's "markup")
        column.addWidget(note)
        row = QHBoxLayout()
        row.setSpacing(8)
        column.addLayout(row)
        self.said = QLabel(objectName="hint")
        self.said.setWordWrap(True)
        row.addWidget(InfoButton("markup", note))
        row.addWidget(self.said, 1)
        close = QPushButton("Cancel")
        close.setMinimumWidth(88)
        close.setAutoDefault(False)
        close.clicked.connect(lambda _=False: self.reject())
        save = KeyedButton("Save", "Ctrl+S")
        save.setObjectName("primary")
        save.setMinimumWidth(96)
        save.setAutoDefault(False)  # Enter on the picture doesn't save: Ctrl+S and Ctrl+Enter do
        save.setToolTip("Save the marked-up copy as a new file of the task, in the picture's place (Ctrl+S)")
        save.clicked.connect(lambda _=False: self.save())
        row.addWidget(close)
        row.addWidget(save)
        self.commit_button, self.cancel_button = save, close
        return foot

    def _size_to(self, size: QSize) -> None:
        """At the picture's size, up to 90% of the screen, and never narrower than its tools."""
        parent = self.parentWidget()
        screen = (parent.screen() if parent is not None else None) or QGuiApplication.primaryScreen()
        room = screen.availableGeometry() if screen is not None else QRect(0, 0, 1600, 1000)
        chrome = self.tools_bar.sizeHint().height() + self.commit_button.sizeHint().height() + 24 + 2 + 2 * CANVAS_PAD
        width = max(size.width() + 2 * CANVAS_PAD, self.tools_bar.sizeHint().width())
        self.resize(min(width, int(room.width() * SCREEN_SHARE)), min(size.height() + chrome, int(room.height() * SCREEN_SHARE)))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self.view.fit()
        self.view.setFocus()

    # ---- the marks ----
    def marks(self) -> list[QGraphicsItem]:
        """The marks on the picture, the top one first."""
        return [i for i in self.scene.items() if isinstance(i, MARK_TYPES)]

    def picked(self) -> list[QGraphicsItem]:
        return [i for i in self.marks() if i.isSelected()]

    def mark_at(self, at: QPointF) -> QGraphicsItem | None:
        """The top mark under ``at``, by its shape (a box by its edge)."""
        return next((i for i in self.scene.items(at) if isinstance(i, MARK_TYPES)), None)

    def area(self) -> QRectF:
        """What Save keeps: the crop, or the whole picture."""
        return QRectF(self.crop) if self.crop is not None else QRectF(self.picture_rect)

    def clamp(self, at: QPointF) -> QPointF:
        r = self.picture_rect
        return QPointF(min(max(at.x(), r.left()), r.right()), min(max(at.y(), r.top()), r.bottom()))

    def new_mark(self, tool: str, start: QPointF, end: QPointF) -> QGraphicsItem | None:
        """A mark of ``tool``'s from ``start`` to ``end``, in the colour picked, above those before it (a highlight under
        the rest, as a highlighter's ink is). None for a tool that doesn't draw by dragging."""
        self._z += 1
        if tool == "arrow":
            mark: QGraphicsItem = ArrowMark(start, end, self.colour, self.unit)
        elif tool == "box":
            mark = BoxMark(QRectF(start, end), self.colour, self.unit)
        elif tool == "highlight":
            mark = HighlightMark(QRectF(start, end), self.colour, self.unit)
            mark.setZValue(self._z)
            return mark
        else:
            return None
        mark.setZValue(10_000 + self._z)
        return mark

    def put(self, mark: QGraphicsItem) -> None:
        """A mark drawn: on the picture, as one step of Undo."""
        if mark.scene() is None:
            self.scene.addItem(mark)
        self.stack.push(_Add(self.scene, [mark], mark.kind.capitalize()))

    def add_arrow(self, tail: QPointF, point: QPointF) -> ArrowMark:
        mark = self.new_mark("arrow", tail, point)
        self.put(mark)
        return mark

    def add_box(self, rect: QRectF) -> BoxMark:
        mark = self.new_mark("box", rect.topLeft(), rect.bottomRight())
        self.put(mark)
        return mark

    def add_highlight(self, rect: QRectF) -> HighlightMark:
        mark = self.new_mark("highlight", rect.topLeft(), rect.bottomRight())
        self.put(mark)
        return mark

    def add_text(self, at: QPointF, words: str) -> TextMark:
        """A text box with its words already typed, at ``at``."""
        mark = self._text_mark(at, words)
        self.scene.addItem(mark)
        mark.added = True
        self.stack.push(_Add(self.scene, [mark], "Text"))
        return mark

    def _text_mark(self, at: QPointF, words: str) -> TextMark:
        self._z += 1
        mark = TextMark(self.colour, self.unit, words)
        mark.setZValue(10_000 + self._z)
        mark.setPos(at)
        mark.on_done = self.end_words
        return mark

    def start_text(self, at: QPointF) -> TextMark:
        """A text box at ``at``, its caret ready for its words. It's kept, as one step of Undo, once they're done."""
        mark = self._text_mark(at, "")
        self.scene.clearSelection()
        self.scene.addItem(mark)
        mark.start()
        self._update()
        return mark

    def edit_words(self, mark: TextMark) -> None:
        """A text box's words, to type in again."""
        self.scene.clearSelection()
        mark.start()
        self._update()

    def typing(self) -> TextMark | None:
        """The text box whose words are being typed, if any."""
        return next((i for i in self.marks() if isinstance(i, TextMark) and i.editing), None)

    def end_words(self, mark: TextMark) -> None:
        """A text box's words done: a new one kept (or left out with no words), a changed one's words a step of Undo, and
        one whose words were all taken out removed, which Undo brings back as it was."""
        if not mark.stop():
            return
        words = mark.toPlainText().strip()
        if words != mark.toPlainText():
            mark.setPlainText(words)
        if not mark.added:
            if words:
                mark.added = True
                self.stack.push(_Add(self.scene, [mark], "Text"))
            elif mark.scene() is not None:
                self.scene.removeItem(mark)
        elif not words:
            mark.setPlainText(mark.before)
            self.stack.push(_Remove(self.scene, [mark], "Remove"))
        elif words != mark.before:
            self.stack.push(_Words(mark, mark.before, words))
        self._update()

    def remove(self, items: Iterable[QGraphicsItem]) -> None:
        items = [i for i in items if isinstance(i, MARK_TYPES) and i.scene() is not None]
        if items:
            self.stack.push(_Remove(self.scene, items, "Remove"))

    def set_crop(self, rect: QRectF | None) -> None:
        """Keep only ``rect`` of the picture (None: all of it), as one step of Undo."""
        rect = QRectF(rect).normalized().intersected(self.picture_rect).toAlignedRect() if rect is not None else None
        after = QRectF(rect) if rect is not None and rect.width() > 0 and rect.height() > 0 else None
        if after != self.crop:
            self.stack.push(_Crop(self, self.crop, after))

    def _set_crop(self, rect: QRectF | None) -> None:
        self.crop = QRectF(rect) if rect is not None else None
        self.view.fit()
        self.view.viewport().update()
        self._update()

    # ---- the tools and the colours ----
    def pick_tool(self, tool: str) -> None:
        typing = self.typing()
        if typing is not None:
            self.end_words(typing)
        self.tool = tool
        self.tool_buttons[tool].setChecked(True)
        self.view.setDragMode(QGraphicsView.DragMode.RubberBandDrag if tool == "pick" else QGraphicsView.DragMode.NoDrag)
        cursor = {"pick": Qt.CursorShape.ArrowCursor, "text": Qt.CursorShape.IBeamCursor}.get(tool, Qt.CursorShape.CrossCursor)
        self.view.viewport().setCursor(cursor)
        self._update()

    def pick_colour(self, name: str) -> None:
        """The colour new marks take; the picked marks take it too, as one step of Undo."""
        self.colour = MARKS[name]
        self.swatches[name].setChecked(True)
        typing = self.typing()
        targets = [typing] if typing is not None else self.picked()
        targets = [i for i in targets if i.colour != self.colour]
        if targets:
            self.stack.push(_Recolour(targets, self.colour))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """The window's keys: Ctrl+Z, Ctrl+Y (and Ctrl+Shift+Z), Delete, and each tool's letter. Esc closes, asking first
        when there are marks (``FormDialog.reject``)."""
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and key == Qt.Key.Key_Z:
            (self.stack.redo if shift else self.stack.undo)()
            return
        if ctrl and key == Qt.Key.Key_Y:
            self.stack.redo()
            return
        if not ctrl and not (mods & Qt.KeyboardModifier.AltModifier):
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.remove(self.picked())
                return
            letter = event.text().upper()
            tool = next((k for k, _n, lt, _i, _t in TOOLS if lt == letter), None)
            if tool is not None:
                self.pick_tool(tool)
                return
        super().keyPressEvent(event)

    # ---- saving ----
    def changed(self) -> bool:
        """Whether there's anything to lose: a mark, or a crop."""
        return bool(self.marks()) or self.crop is not None

    def image(self) -> QImage:
        """The picture with its marks, cropped, at the picture's own pixels: what Save keeps. Nothing the window shows
        only (a picked mark's outline, the dimmed edges of a crop) is in it."""
        typing = self.typing()
        if typing is not None:
            self.end_words(typing)
        area = self.area().toAlignedRect()
        picked = self.picked()
        for item in picked:
            item.setSelected(False)
        out = QImage(area.size(), QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        self.scene.render(p, QRectF(out.rect()), QRectF(area))
        p.end()
        for item in picked:
            item.setSelected(True)
        return out

    def save(self) -> None:
        """Ctrl+S, Ctrl+Enter or Save: the marked-up copy's PNG kept in ``png``, and the window closed. With nothing marked
        or cropped there's no copy to make, and it says so."""
        typing = self.typing()
        if typing is not None:
            self.end_words(typing)
        if not self.changed():
            self.said.setText("Nothing's marked yet: draw a mark or crop the picture, or Cancel.")
            return
        from docrepo.ui.rich_edit import png_bytes

        self.png = png_bytes(self.image())
        self.accept()

    # ---- what the line under the picture says ----
    def _update(self) -> None:
        picked = self.picked()
        if self.typing() is not None:
            text = "Typing a text box's words: Esc or a click elsewhere ends them."
        elif len(picked) == 1:
            text = (f"{picked[0].kind.capitalize()} picked: drag it to move it, Delete removes it, a colour recolours it. "
                    "Ctrl+Z undoes, Ctrl+Y redoes.")
        elif picked:
            text = f"{len(picked)} marks picked: drag them to move them, Delete removes them, a colour recolours them."
        else:
            text = SAID[self.tool]
        self.said.setText(text)
        self.commit_button.setEnabled(self.changed())


# ---- from a notes page ----
def _asking(w: BrowseWindow, document_id: str) -> tuple[TaskPane | None, int | None]:
    """The open notes page whose picture asked for the markup window (``NotesEdit.picture_asked``), with where the
    picture was: the task page's, or a work window's. Asked some other way, the first open page that shows the picture."""
    panes = [p for p in w.note_panes() if p.task_id]
    for pane in panes:
        asked = pane.notes.picture_asked
        if asked is not None and asked[0] == document_id:
            pane.notes.picture_asked = None
            return pane, asked[1]
    for pane in panes:
        if pane.notes.picture_char(document_id) is not None:
            return pane, None
    return None, None


def mark_up(w: BrowseWindow, document_id: str, from_original: bool = False) -> None:
    """A notes page's picture into the markup window (decision 1110): ``markpic:``, from a double-click on it or Mark up… on
    its menu, or ``markorig:``, Start again from the original, on a marked-up copy's menu, which opens the picture the copy
    was made from (``captures.marked_from``). At Save the copy is kept as a new file of the page's task
    (``edits.add_marked_picture``), the picture's line points at it with its description kept (``set_picture_ref``), and
    the page is saved. ``w`` is the browse window: the picture may be on its task page or in a work window."""
    pane, at = _asking(w, document_id)
    if pane is None:
        w.say("That picture isn't on an open notes page any more.", error=True)
        return
    m, root = w.model(), w.ctx.data_root
    source = document_id
    if from_original:
        first = captures.marked_from(root, m, document_id)
        if first is None:
            pane.say("The picture this copy was made from isn't known any more, so it can't be started again.", error=True)
            return
        source = first
    path = edits.source_of(root, m, source) if source in m.documents else None
    picture = QImage(str(path)) if path is not None and path.is_file() else QImage()
    if picture.isNull():
        pane.say("That picture's file isn't there any more, or can't be read as a picture.", error=True)
        return
    window = MarkupWindow(pane.notes.window(), picture, m.documents[source].name)
    try:
        if not w.run_dialog(window) or window.png is None:
            return
        png = window.png
    finally:
        window.deleteLater()  # not kept as a child of the window it opened over
    original = m.documents[source].name
    try:
        _capture, doc, name = edits.add_marked_picture(w.conn, root, w.ctx.fs, w.ctx.settings, pane.task_id, png, source, w._now())
    except (edits.EditError, SaveError, WriteRefused, OSError, sqlite3.Error) as e:
        pane.say(f"The marked-up copy wasn't kept: {e}", error=True)
        return
    if not pane.notes.set_picture_ref(document_id, doc, name, at):
        pane.notes.insert_item("picture", name, doc)  # its line went while the window was open: the copy goes at the caret
    pane.notes.save_now()
    w._history_again(pane.task_id)
    pane.say(f"Kept {name} with the task's files, in the picture's place. {original} stays a file of the task, as it was.")


# ---- from the capture window's text (the plan's step 5) ----
#: What the original of a picture marked up in the capture window's text is called on its row: "<name> (original).png".
ORIGINAL = " (original)"


def original_name(name: str) -> str:
    """The row's name for the original of a picture marked up in the capture window's text."""
    stem = name[:-4] if name.lower().endswith(".png") else name
    return f"{stem}{ORIGINAL}.png"


def picture_char(edit, name: str) -> int | None:
    """Where the first picture of the capture window's text named ``name`` has its character, or None."""
    from docrepo import markup

    url = markup.placed_url("picture", name)
    block = edit.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid() and frag.charFormat().isImageFormat() and frag.charFormat().toImageFormat().name() == url:
                return frag.position()
            it += 1
        block = block.next()
    return None


def picture_named_at(edit, position: int) -> str:
    """The name of the capture window's picture whose character is at ``position`` in the text, or ""."""
    from docrepo import markup

    if position < 0 or position + 1 >= edit.document().characterCount():
        return ""
    c = QTextCursor(edit.document())
    c.setPosition(position)
    c.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
    f = c.charFormat()
    found = markup.placed_key(f.toImageFormat().name()) if f.isImageFormat() else None
    return found[1] if found and found[0] == "picture" else ""


def swap_in_text(edit, name: str, at: int | None, copy: str) -> bool:
    """The capture window's picture ``name`` shows its marked-up copy instead, its line's key now ``copy``: the one at
    ``at`` when that's still it, else the first in the text. One step of the text's Undo. False when it isn't in the text
    any more. The copy must be in the text's document already (``text_pictures.put_picture``)."""
    from docrepo.ui import text_pictures

    if at is None or picture_named_at(edit, at) != name:
        at = picture_char(edit, name)
    if at is None:
        return False
    c = QTextCursor(edit.document())
    c.setPosition(at)
    c.setPosition(at + 1, QTextCursor.MoveMode.KeepAnchor)
    c.beginEditBlock()
    c.setCharFormat(text_pictures.image_format("picture", copy))
    c.endEditBlock()
    return True
