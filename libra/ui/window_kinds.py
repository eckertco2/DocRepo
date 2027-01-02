"""The kinds of window Libra opens, and what tells them apart (release 5.323, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1594 to 1597): with many open, each says what it is.

``KINDS`` is the one list. ``dress`` gives a window its kind's icon, title and line, and each window calls it once as it's
made; ``title`` words a title that changes later. Nothing else on a window changes.

- **The title** (1595) starts with the kind's word: "Work · Replace pump seals", "Capture 2", "Meeting · Confirm · Weekly
  review". The main window's is "Libra". A second copy of Libra finds the first by none of these (``app.FOUND_BY``).
- **The line** (1596), ``KindLine``: 3 px in the kind's colour across the top of the window, over what's there, so nothing
  moves and nothing under it loses a click. It's its own small widget, read by nothing and never focused.
- **The icon** (1597): Libra's tile in the kind's colour, running to a lighter tint of it since release 5.346 (decision 1793),
  with the kind's glyph in white, drawn as ``app_icon`` draws Libra's own, which stays the main window's. The Today side
  panel's is its sun on Libra's own tile. It's the light theme's colour in both themes, since the title bar and
  the taskbar are Windows'.
- **Dialogs** take the icon and line of the window they're over (``follow``, as they show), and keep their own titles. The
  Today side panel has only an icon.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from libra.ui import app_icon, tokens

#: The line's height, in Qt's pixels, so it's as thick at every scale.
LINE = 3
#: Between a title's parts.
DOT = " · "


# ---- the glyphs, in white on ``app_icon``'s 16-unit grid (``GLYPH_GRID``); edges on whole units where they can be, so 16 px is sharp ----
#: How round the envelope's corners and the two people's shoulders are, in the grid's units (not pixels, so not tokens).
_ENVELOPE, _FRONT, _BEHIND = (0.7, 0.7), (1.8, 1.8), (1.6, 1.6)


def _plus(p: QPainter, _ground: QColor) -> None:
    """Something new: the Capture window."""
    p.drawRect(QRectF(7, 3, 2, 10))
    p.drawRect(QRectF(3, 7, 10, 2))


def _columns(p: QPainter, _ground: QColor) -> None:
    """The work window's columns, as Work on it's icon has them."""
    for r in (QRectF(3, 4, 2, 8), QRectF(6, 4, 4, 8), QRectF(11, 4, 2, 8)):
        p.drawRect(r)


def _envelope(p: QPainter, ground: QColor) -> None:
    """An email: Log progress."""
    p.drawRoundedRect(QRectF(3, 4, 10, 8), *_ENVELOPE)
    p.setPen(QPen(ground, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(3, 5), QPointF(8, 9), QPointF(13, 5)]))


def _people(p: QPainter, _ground: QColor) -> None:
    """Two people, one in front, a whole unit apart so 16 px parts them: a meeting."""
    p.drawEllipse(QPointF(5, 5), 2, 2)
    p.drawRoundedRect(QRectF(2, 8, 6, 5), *_FRONT)
    p.drawEllipse(QPointF(11, 6), 1.6, 1.6)
    p.drawRoundedRect(QRectF(9, 9, 5, 4), *_BEHIND)


def _spark(p: QPainter, _ground: QColor) -> None:
    """A four-pointed spark, one alone so it holds at 16 px: Copilot's work."""
    middle, reach, waist = QPointF(8, 8), 6, 0.16
    path = QPainterPath(middle + QPointF(0, -reach))
    for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1)):  # each point in turn, drawn in towards the middle between them
        to = QPointF(x, y) * reach
        path.quadTo(middle + (to + path.currentPosition() - middle) * waist, middle + to)
    p.drawPath(path)


def _lens(p: QPainter, _ground: QColor) -> None:
    """A magnifying glass: what looks things up."""
    white = p.brush().color()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(white, 1.8))
    p.drawEllipse(QPointF(7, 7), 3.4, 3.4)
    p.setPen(QPen(white, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(10, 10), QPointF(12.4, 12.4))


def _sun(p: QPainter, _ground: QColor) -> None:
    """The sun, Today's icon everywhere in Libra."""
    p.drawEllipse(QPointF(8, 8), 2.6, 2.6)
    p.setPen(QPen(p.brush().color(), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    for turn in range(8):
        p.save()
        p.translate(8, 8)
        p.rotate(45 * turn)
        p.drawLine(QPointF(0, -4), QPointF(0, -5.8))
        p.restore()


@dataclass(frozen=True)
class Kind:
    """A kind of window: the word its titles start with, its colour's token and its icon's glyph (None: Libra's own icon)."""

    word: str
    colour: str
    glyph: Callable[[QPainter, QColor], None] | None


#: The seven kinds (decision 1594), and the Today side panel's icon.
KINDS: dict[str, Kind] = {
    "capture": Kind("Capture", "kind_capture", _plus),
    "browse": Kind("Libra", "kind_browse", None),
    "work": Kind("Work", "kind_work", _columns),
    "progress": Kind("Log progress", "kind_progress", _envelope),
    "meeting": Kind("Meeting", "kind_meeting", _people),
    "copilot": Kind("Copilot", "kind_copilot", _spark),
    "lookup": Kind("Look up", "kind_lookup", _lens),
    "today": Kind("Today", "brand", _sun),
}


# ---- the title and the icon ----
def title(kind: str, *parts: str) -> str:
    """A window's title: its kind's word, then what it's on, each on one line; an empty part is left out."""
    return DOT.join([KINDS[kind].word, *(words for part in parts if (words := " ".join(part.split())))])


@lru_cache(maxsize=None)
def kind_icon(kind: str) -> QIcon:
    """A kind's icon, at every size Windows asks for."""
    k = KINDS[kind]
    own = k.glyph is None or k.colour == "brand"  # on Libra's own tile, teal to mint
    return app_icon.icon_of("" if own else tokens.on_windows(k.colour), k.glyph)


# ---- the line ----
class KindLine(QWidget):
    """The line across the top of a window, inside its edge: over everything, and nothing to the mouse or the keyboard."""

    def __init__(self, window: QWidget, kind: str) -> None:
        super().__init__(window)
        self.kind = kind
        self.setObjectName("kindLine")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        #: A window with no frame of Windows' draws its own edge, 1 px, which the line sits inside.
        self.edge = 1 if window.windowFlags() & Qt.WindowType.FramelessWindowHint else 0
        window.installEventFilter(self)
        self.place(window)
        self.show()

    def place(self, window: QWidget) -> None:
        """Across the window's top, over the widgets added since."""
        self.setGeometry(self.edge, self.edge, max(0, window.width() - 2 * self.edge), LINE)
        beside = window.children()
        if beside and beside[-1] is not self:
            self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.ChildPolished) and isinstance(watched, QWidget):
            self.place(watched)
        return False

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(tokens.colour(KINDS[self.kind].colour)))
        p.end()


def line_of(window: QWidget) -> KindLine | None:
    """A window's line, or None."""
    return window.findChild(KindLine, options=Qt.FindChildOption.FindDirectChildrenOnly)


# ---- dressing a window ----
def dress(window: QWidget, kind: str, *parts: str) -> None:
    """Make ``window`` one of a kind: its icon, its title (``title``) and its line. Once, as it's made."""
    window.setWindowIcon(kind_icon(kind))
    window.setWindowTitle(title(kind, *parts))
    KindLine(window, kind)


def follow(dialog: QWidget) -> None:
    """A dialog as it shows: the icon and line of the window it's over, and its own title. Nothing when that window has no
    kind, or the dialog has a line already."""
    over = dialog.parentWidget()
    line = line_of(over.window()) if over is not None else None
    if line is not None and line_of(dialog) is None:
        dialog.setWindowIcon(kind_icon(line.kind))
        KindLine(dialog, line.kind)
