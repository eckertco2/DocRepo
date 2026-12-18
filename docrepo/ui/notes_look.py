"""The notes' text, its spacing (release 5.282, the design workspace's docs/mods/notes-tasks-plan.md, release L, decision 1312).

One source for the room the notes' lines take, in both editors (``NotesEdit``, the notes page, and ``RichEdit``, the capture
window's text and the rest): a line of text is at least ``tokens.NOTES_LINE_EM`` times the type's pixel size (22 px at 11 pt
and 100%), as a least height so a taller line (a heading, a picture, a tile's circle) keeps its own; 6 px under each
paragraph and list item; a heading 16 px above it at level 1 and 10 at level 2, 4 under, at 115%. Each answer is a
``QTextBlockFormat`` holding only those properties, for ``apply`` to put on a block's own format, keeping the rest of it.
"""
from __future__ import annotations

from PySide6.QtGui import QFont, QFontInfo, QTextBlockFormat, QTextFormat

from docrepo.ui import tokens

MINIMUM = QTextBlockFormat.LineHeightTypes.MinimumHeight.value
PROPORTIONAL = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
#: The room above a heading, by its level (decision 1312, the page's since release 5.186); a retired level 3 is a line of text.
HEADING_TOP = {1: 16, 2: 10}
HEADING_BOTTOM = 4
HEADING_LINE = 115
#: The room above the box's first line, a heading's too.
FIRST_TOP = 2
#: The four properties that are a line's spacing: what ``apply`` sets, or clears when the new format hasn't it.
SPACING = (QTextFormat.Property.BlockTopMargin, QTextFormat.Property.BlockBottomMargin, QTextFormat.Property.LineHeight,
           QTextFormat.Property.LineHeightType)
_heights: dict[str, int] = {}


def line_height(font: QFont) -> int:
    """A line of text's least height in px: ``NOTES_LINE_EM`` times the type's pixel size, rounded. Where Qt can't say the
    pixel size (no font database, as off screen in the tests) it's the points' at 96 dpi, as Windows has them at 100%."""
    key = font.key()
    if key not in _heights:
        px = QFontInfo(font).pixelSize()
        if px <= 0:
            px = round((font.pointSizeF() if font.pointSizeF() > 0 else tokens.NOTES) * 4 / 3)
        _heights[key] = round(px * tokens.NOTES_LINE_EM)
    return _heights[key]


def gap() -> int:
    """The room under a paragraph or a list item, in px: where a tile's closed drawer and K's extras come back to."""
    return tokens.NOTES_GAP


def text_format(font: QFont) -> QTextBlockFormat:
    """A paragraph's or a list item's spacing: no room above, ``gap()`` under, lines at least ``line_height``."""
    f = QTextBlockFormat()
    f.setBottomMargin(gap())
    f.setLineHeight(line_height(font), MINIMUM)
    return f


def heading_format(level: int, first: bool = False) -> QTextBlockFormat:
    """A heading's spacing: 16 px above at level 1, 10 at level 2 (2 when it's the box's first line), 4 under, at 115%."""
    f = QTextBlockFormat()
    f.setTopMargin(FIRST_TOP if first else HEADING_TOP.get(level, 8))
    f.setBottomMargin(HEADING_BOTTOM)
    f.setLineHeight(HEADING_LINE, PROPORTIONAL)
    return f


def apply(bf: QTextBlockFormat, new: QTextBlockFormat) -> QTextBlockFormat:
    """``bf`` with ``new``'s spacing: each of the four properties taken from ``new``, or cleared when it hasn't it."""
    for prop in SPACING:
        if new.hasProperty(prop):
            bf.setProperty(prop, new.property(prop))
        else:
            bf.clearProperty(prop)
    return bf


def same_spacing(a: QTextBlockFormat, b: QTextBlockFormat) -> bool:
    """Whether two formats have the same spacing, so a block that has it already needn't be touched (nor its Undo)."""
    return all(a.hasProperty(p) == b.hasProperty(p) and (not a.hasProperty(p) or a.property(p) == b.property(p)) for p in SPACING)
