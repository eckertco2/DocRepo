"""Libra's own icon (release 5.346, decision 1792), for the title bars, the taskbar, the tray and its notifications, and the
sidebar's head: drawn here, so no image file is needed and nothing is fetched.

The mark is Marked spine: three book spines standing side by side, the middle one a taller bookmark with a notched foot, in
white on a rounded tile that runs corner to corner from the logo's teal to its mint (``brand``, ``brand_b`` and ``brand_ink``,
the same in both themes, so the icon is one icon wherever Windows shows it). It's drawn on a 64-unit grid, twice: from 32 px
with a soft gloss and light side spines, and to 24 px (the title bar and the tray) with no gloss, heavier side spines and a
deeper notch, so it still reads there. It replaces the task tree on indigo that release 5.196 drew.

``draw`` also gives every other kind of window its icon (``window_kinds``, decision 1793): the same tile in the kind's colour,
running to a lighter tint of itself, with the kind's glyph on a 16-unit grid.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient

from libra.ui import tokens

#: The sizes Windows asks for: the title bar and the tray (16, 20, 24 at 125% and 150%), Alt+Tab and the taskbar (32 to 64),
#: and the large ones up to 256 (release 5.323, decision 1597).
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
#: To this size, in real pixels, the simpler drawing.
SMALL = 24
#: The grid the tile and the mark are drawn on, and the one the other windows' glyphs keep.
GRID, GLYPH_GRID = 64, 16
#: The tile, and its corner.
TILE = QRectF(1, 1, 62, 62)
CORNER = 15.5
#: How strong the gloss is at the top, and the hairline inside the tile's edge.
GLOSS, RIM = 0.30, 0.18
#: How far a kind's tile runs towards white at its far corner: enough to see, with the white glyph still clear of it.
TINT = 0.22


def _bookmark(left: float, right: float, top: float, foot: float, notch: float) -> QPainterPath:
    """The middle spine: a round head as wide as it is, straight sides, and a foot notched up to ``notch``."""
    path = QPainterPath(QPointF(left, top))
    path.arcTo(QRectF(left, top - (right - left) / 2, right - left, right - left), 180, -180)
    path.lineTo(right, foot)
    path.lineTo((left + right) / 2, notch)
    path.lineTo(left, foot)
    path.closeSubpath()
    return path


def marked_spine(p: QPainter, small: bool) -> None:
    """Libra's own mark on the 64-unit grid, in the painter's brush: the two side spines see-through, then the bookmark."""
    spines, corner, strength = ((QRectF(11, 17, 12, 33), QRectF(41, 17, 12, 33)), 6, 0.62) if small else (
        (QRectF(13, 16, 10.5, 34), QRectF(40.5, 16, 10.5, 34)), 5.25, 0.42)
    p.setOpacity(strength)
    for spine in spines:
        p.drawRoundedRect(spine, corner, corner)
    p.setOpacity(1)
    p.drawPath(_bookmark(26, 38, 15.5, 54, 47) if small else _bookmark(26.5, 37.5, 15.5, 53, 47.8))


def _mixed(colour: QColor, share: float) -> QColor:
    """``colour``, ``share`` of the way to white."""
    return QColor(*(round(c + (255 - c) * share) for c in (colour.red(), colour.green(), colour.blue())))


def _tile(p: QPainter, near: QColor, far: QColor, small: bool) -> None:
    run = QLinearGradient(TILE.topLeft(), TILE.bottomRight())
    run.setColorAt(0, near)
    run.setColorAt(1, far)
    p.setBrush(run)
    p.drawRoundedRect(TILE, CORNER, CORNER)
    if small:
        return
    white = QColor(tokens.colour("brand_ink"))
    gloss = QRadialGradient(QPointF(TILE.left() + TILE.width() / 4, TILE.top()), TILE.width())
    for at, strength in ((0.0, GLOSS), (0.65, 0.0)):
        white.setAlphaF(strength)
        gloss.setColorAt(at, white)
    p.setBrush(gloss)
    p.drawRoundedRect(TILE, CORNER, CORNER)
    white.setAlphaF(RIM)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(white, 1))
    p.drawRoundedRect(TILE.adjusted(0.5, 0.5, -0.5, -0.5), CORNER - 0.5, CORNER - 0.5)
    p.setPen(Qt.PenStyle.NoPen)


def draw(size: int, ground: str = "", glyph: Callable[[QPainter, QColor], None] | None = None) -> QPixmap:
    """The icon at ``size`` px square, transparent outside its tile: Libra's own, or since release 5.323 one of the same form
    in the colour ``ground`` (Libra's own tile with none) with another ``glyph`` (``window_kinds``), which draws on its
    16-unit grid with the painter's brush in ``brand_ink`` and no pen, and is given the ground's colour."""
    near = QColor(ground or tokens.colour("brand"))
    far = _mixed(near, TINT) if ground else QColor(tokens.colour("brand_b"))
    small = size <= SMALL
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / GRID, size / GRID)
    p.setPen(Qt.PenStyle.NoPen)
    _tile(p, near, far, small)
    p.setBrush(QColor(tokens.colour("brand_ink")))
    if glyph is None:
        marked_spine(p, small)
    else:
        p.scale(GRID / GLYPH_GRID, GRID / GLYPH_GRID)
        glyph(p, near)
    p.end()
    return pixmap


def icon_of(ground: str = "", glyph: Callable[[QPainter, QColor], None] | None = None) -> QIcon:
    """An icon at every size Windows asks for, so it's drawn for the size shown rather than scaled."""
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(draw(size, ground, glyph))
    return icon


def make_icon() -> QIcon:
    """Libra's own icon."""
    return icon_of()
