"""The faint teal wash in two corners of the main window's frame and the capture window's ground (release 5.346, decision
1801): the logo's teal from the top left and its mint from the bottom right, each fading to nothing.

Each corner's is one small picture of a fixed size, painted once a theme and a scale and laid down after that, so a window
resized, or a row on the frame redrawn under the pointer, paints no gradient again. It's only on those two windows: none in a
dialog, a work window or behind a page's words.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from libra.ui import tokens

#: How strong each is at its corner (about 6% and 5%), and how far it reaches on the main window's frame.
TEAL, MINT = 0.06, 0.05
FRAME = (720, 480)
#: On the capture window, shorter: gone before its text starts, and as tall as its footer.
TOP, FOOT = (560, 130), (420, 90)


@lru_cache(maxsize=32)
def _corner(theme: str, name: str, strength: float, width: int, height: int, scale: float) -> QPixmap:
    """A quarter of an ellipse from the picture's top left, in ``name``'s colour, fading outwards."""
    picture = QPixmap(round(width * scale), round(height * scale))
    picture.setDevicePixelRatio(scale)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.scale(1, height / width)
    fade = QRadialGradient(QPointF(0, 0), width)
    shade = QColor(tokens.THEMES[theme][name])
    for at in (0.0, 0.25, 0.5, 0.75, 1.0):  # eased, so it has no edge where it ends
        shade.setAlphaF(strength * (1 - at) ** 1.5)
        fade.setColorAt(at, shade)
    p.fillRect(0, 0, width, width, fade)
    p.end()
    return picture


def paint(widget: QWidget, event: QPaintEvent, top: tuple[int, int] | None, foot: tuple[int, int] | None) -> None:
    """The wash over ``widget``'s own ground, in the part being drawn: ``top`` from its top left, ``foot`` from its bottom
    right, each a size or None."""
    p = QPainter(widget)
    p.setClipRect(event.rect())
    scale = widget.devicePixelRatioF()
    if top is not None and event.rect().left() < top[0] and event.rect().top() < top[1]:
        p.drawPixmap(0, 0, _corner(tokens.theme(), "brand", TEAL, *top, scale))
    if foot is not None and event.rect().right() >= widget.width() - foot[0] and event.rect().bottom() >= widget.height() - foot[1]:
        p.translate(widget.width(), widget.height())
        p.rotate(180)
        p.drawPixmap(0, 0, _corner(tokens.theme(), "brand_b", MINT, *foot, scale))
    p.end()


class Ground(QWidget):
    """A plain widget whose ground is the style sheet's with the wash on it: the capture window's body, and its footer."""

    def __init__(self, top: tuple[int, int] | None = None, foot: tuple[int, int] | None = None, name: str = "") -> None:
        super().__init__()
        self.setObjectName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._top, self._foot = top, foot

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt's name
        paint(self, event, self._top, self._foot)
