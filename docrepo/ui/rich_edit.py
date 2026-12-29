"""The formatted content text box (mods log round 2, M0045, release 5.7).

``RichEdit`` is a QTextEdit with bold, italic, underline, strikethrough, three highlight colours, and bulleted and
numbered lists with levels. ``value()`` gives what to save: the markup (``docrepo.markup``) when anything is formatted,
else the plain text, as before. ``document_markup`` reads any QTextDocument the same way, so pasted HTML keeps only
what DocRepo can keep.

Keys, while typing in it, are OneNote's (mods log round 3, M0055, decisions 55 and 56): Ctrl+B, Ctrl+I, Ctrl+U,
Ctrl+- (strikethrough), Ctrl+Alt+H (highlight), Ctrl+. (bullets), Ctrl+/ (numbers); Ctrl+Up and Ctrl+Down to the paragraph
above or below (with Shift, selecting); Alt+Shift+Up and Alt+Shift+Down move the line, with the list items under it;
Tab and Shift+Tab, or Alt+Shift+Right and Alt+Shift+Left, move a list item in and out, or every one selected, together
(``block_indent``, release 5.329); "- ", "* " or "1. " at the start of a line starts a list; Enter on an empty
list item, or Backspace at its start, ends it. Release 5.7's own keys (Ctrl+Shift+X, H, L and O) still work. A list level is 20 px.

Checklists (release 5.26, the notes page plan's decisions 86 and 91): Ctrl+1 (OneNote's to-do key), the Checklist button, or
"[] " or "[ ] " at a line's start make checklist lines, a list item with a box; again takes the boxes off. A click on a box
ticks it, and a ticked line's words go grey. Enter after a ticked line starts an unticked one. They're kept as ``- [ ]``
and ``- [x]``. The new look draws its own tick box over Qt's.

Headings (release 5.28, mods log round 4), in a box that ``takes_headings``: Ctrl+Alt+1 and 2 make the line a heading,
and Ctrl+Alt+0 text again, as on the notes page, or the format bar's Heading menu; Enter at a heading's end starts a line
of text. They're kept as ``# `` and ``## `` (``docrepo.markup``). Level 3 is retired (release 5.260, the design workspace's
``docs/mods/notes-tasks-plan.md``, release F: decision 1095): Ctrl+Alt+3 makes none, and a ``### `` line already in a text
is drawn as bold words leading its line, kept as it is, folding nothing (``counted_level``, ``docrepo.nesting``). In a box that ``folds_here`` (the capture
window's), each heading has an arrow beside it that folds the lines under it, down to the next heading at its level or
above; Alt+Shift+- and Alt+Shift++ fold and unfold the section the caret is in, a folded heading says how many lines it
holds, and the arrow keys pass over a folded section. Folds are only for the draft: everything folded is still saved.
The notes page (``notes_edit``) has its own folding, with captions and tables.

Copy and paste with Word and Outlook (release 5.249, the design workspace's ``docs/mods/notes-tasks-plan.md``, release J:
decisions 1113 and 1114): a copy puts HTML written from the selection's lines on the clipboard (``clip_html``), headings,
real lists, marks, links, tables, pictures and tiles with no font named; a paste keeps headings at levels 1 and 2 in a box
that takes them, a deeper one as bold words, and Word's and Outlook's lists with their marks (``paste.mso_lists_to_html``).

Tiles (release 5.245, the design workspace's ``docs/mods/notes-tasks-plan.md``, release A), in a box that ``takes_tiles``
(the capture window's and the notes page): Ctrl+T makes the line a tile to make, a task drawn on its line with a dashed
circle; Enter, Tab and Shift+Tab type a list of them (``tile_edit``). Kept as item lines, ``- **task, Book the crane``,
which Save makes as items always were. Since release 5.248 (release B) the caret's tile has its Who, Due and ⋯ bubbles
after its name, Ctrl+Tab stepping through them (``tile_bubbles``), and its fields are kept on its item line too.

Links (release 5.257, the design workspace's ``docs/mods/notes-tasks-plan.md``, release I, decision 1112): a link is drawn as
its words in the link colour, underlined on hover, its address in a tooltip, a path's with its kind's icon before them
(``text_links``); Ctrl+click opens it. Ctrl+K makes one on selected words, or changes or removes the link the caret is
on (``link_box``); with no words selected and the caret on no link it's left to the window, whose command palette it
opens. A paste keeps its links, Outlook's Safe Links unwrapped. They're kept as ``<a href="…">`` (``docrepo.markup``).

The notes' text (release 5.282, the design workspace's ``docs/mods/notes-tasks-plan.md``, release L, decisions 1311 to 1316):
a box of the notes' words (``notes_words``) is Georgia at 11 pt, its lines at least 1.45 times the type, 6 px under each
paragraph and list item (``notes_look``); its bullets, rings, checkboxes and the guide lines down a nested list are painted
over Qt's own, and a ticked line struck through in paint, so nothing saved changes. A bar over the words selected
(``selection_bar``) takes the place of the fixed format bar, which "Show the format bar" brings back.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QFontInfo, QFontMetrics, QFontMetricsF, QKeySequence, QPainter, QPainterPath, QPen, QTextBlockFormat,
                           QTextCharFormat, QTextCursor, QTextDocument, QTextFormat, QTextListFormat)
from PySide6.QtWidgets import QHBoxLayout, QMenu, QTextEdit, QToolButton, QWidget

from docrepo import markup, nesting
from docrepo.ui.block_indent import NUMBERED
from docrepo.ui.icons import icon
from docrepo.ui import block_indent, notes_look, text_links, text_pictures, tile_bubbles, tile_edit, tokens

#: The new look's icons on the format bar (decision 4): the highlight, the lists and the checklist.
ICONS = {"mark": "highlight", "ul": "bullets", "ol": "numbers", "check": "checklist"}
MARKER = QTextBlockFormat.MarkerType

#: A list level's indent, in pixels: Qt's default is 40 (mods log round 3, M0055).
INDENT = 20

#: Each format bar button's key, as its tooltip and the Ctrl key tips show it.
KEYS = {"b": "Ctrl+B", "i": "Ctrl+I", "u": "Ctrl+U", "s": "Ctrl+-", "mark": "Ctrl+Alt+H", "ul": "Ctrl+.", "ol": "Ctrl+/", "check": "Ctrl+1",
        "heading": "Ctrl+Alt+1"}

#: A heading block's user state while its section is folded (here and on the notes page).
FOLDED = 1
#: Each heading level's size above the text's, in points (here and on the notes page). Level 3 is retired (release 5.260,
#: decision 1095): one already in a text is drawn as bold words.
HEADING_SIZES = {1: 3.5, 2: 1.5}
#: What Ctrl+Alt+3 says since then.
LEVEL_3_RETIRED = ("Level 3 headings are retired: Ctrl+Alt+1 makes a topic and Ctrl+Alt+2 a subtopic under it; for a line "
                   "that leads with its words, make them bold (Ctrl+B).")
#: The room left of the text for the fold arrows, while the box has a heading (release 5.28).
GUTTER = 18
#: The notes' marks (release 5.282, the design workspace's notes-tasks-plan.md, release L, decision 1313: board E), painted over
#: Qt's own in a box of the notes' words: a bullet 5 px across, 12 px from the words, its foot 3 px over the line's
#: baseline; a checklist line's box 14 px, 7 px from them; the room left of the words that Qt's mark is drawn in.
BULLET, BULLET_GAP, BULLET_LIFT = 5.0, 12.0, 3.0
CHECK_BOX, CHECK_GAP = 14.0, 7.0
MARK_ROOM = 22.0

#: A copy's token on the clipboard (release 5.249): the box it came from and which copy, so only that box pastes it back
#: as the markup it copied.
MARKUP_MIME = "application/x-docrepo-markup"
_SOFT_BREAKS = "  "


def highlight_name(colour: QColor) -> str | None:
    """The highlight a background colour stands for: the nearest of the three, or none for white."""
    if colour.alpha() == 0 or (colour.lightness() >= 235 and colour.hslSaturation() < 60):
        return None
    hue = colour.hslHue()
    if 70 <= hue <= 175:
        return "green"
    if hue >= 280 or 0 <= hue < 25:
        return "pink"
    return "yellow"


def _marks(fmt: QTextCharFormat) -> tuple[frozenset[str], str | None]:
    marks = set()
    if fmt.fontWeight() >= QFont.Weight.DemiBold.value:
        marks.add("b")
    if fmt.fontItalic():
        marks.add("i")
    if fmt.fontStrikeOut():
        marks.add("s")
    if fmt.fontUnderline() and not fmt.isAnchor():
        marks.add("u")
    if fmt.isAnchor():  # a link (release 5.257): a web address or a path only, never DocRepo's own
        target = markup.link_target(fmt.anchorHref())
        if target:
            marks.add(markup.LINK + target)
    colour = None
    if fmt.background().style() != Qt.BrushStyle.NoBrush:
        colour = highlight_name(fmt.background().color())
        if colour:
            marks.add("mark")
    return frozenset(marks), colour


def png_bytes(image) -> bytes:
    """A pasted picture as PNG (release 5.27): what DocRepo keeps of it."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    if hasattr(image, "toImage"):
        image = image.toImage()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(data)


def _span_of(block, span: tuple[int, int] | None) -> tuple[int, int]:
    """Where ``block``'s characters run, in its document, or the part of them ``span`` (a copy's selection) covers."""
    start, end = block.position(), block.position() + block.length()
    return (max(start, span[0]), min(end, span[1])) if span else (start, end)


def _segments_of(block, span: tuple[int, int] | None = None, bold: bool = False,
                 marked: bool = True) -> list[tuple[str, frozenset[str], str | None]]:
    """A block's words as (text, marks, highlight) segments, or those ``span`` covers: a no-break space a space, spaces at
    the end dropped. ``bold`` adds bold to every one (a heading read as words, decision 1095); ``marked`` off reads none."""
    lo, hi = _span_of(block, span)
    segments = []
    only_break = block.text() in _SOFT_BREAKS and block.text() != ""
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid():
            a, b = max(lo, frag.position()), min(hi, frag.position() + frag.length())
            text = "" if only_break or b <= a else frag.text()[a - frag.position():b - frag.position()].replace("￼", "")
            for ch in _SOFT_BREAKS + "\xa0":  # and a no-break space is a space
                text = text.replace(ch, " ")
            marks, colour = _marks(frag.charFormat()) if marked else (frozenset(), None)
            if text:
                segments.append((text, marks | {"b"} if bold else marks, colour))
        it += 1
    # Spaces at a line's end are dropped: pasted HTML leaves them after list items and in "empty" paragraphs.
    while segments and not segments[-1][0].rstrip():
        segments.pop()
    if segments:
        segments[-1] = (segments[-1][0].rstrip(), *segments[-1][1:])
    return segments


def heading_words_of(block, span: tuple[int, int] | None = None) -> str:
    """A heading's words as its line keeps them, or those ``span`` covers: no marks, and its links to files (release 5.324)."""
    return markup.heading_marked([(text, t if markup.is_file(t := markup.link_of(marks)) else "")
                                  for text, marks, _ in _segments_of(block, span)])


def heading_as_words(block, start: int, end: int) -> str:
    """Part of a heading, copied: its words as a line of text's, its links to files kept (release 5.324)."""
    return markup.marks_text([(markup.escape_inline(text), frozenset({k for k in marks if k.startswith(markup.LINK)
                                                                     and markup.is_file(k[len(markup.LINK):])}), None)
                              for text, marks, _ in _segments_of(block, (start, end))]).lstrip()


def words_between(block, start: int, end: int, marks: bool = True) -> str:
    """The words of ``block`` between ``start`` and ``end`` (positions in its document) as markup, for a copy of part of a
    line (release 5.249): with their marks, or without them (a heading's, whose bold is its look; a link's)."""
    segments = _segments_of(block, (start, end), marked=marks)
    return markup.marks_text([(markup.escape_inline(text), m, colour) for text, m, colour in segments]).lstrip()


def block_markup(block, headings: bool = True, deepest: int | None = None,
                 span: tuple[int, int] | None = None) -> tuple[str, bool]:
    """One block (a line) as markup, and whether it's formatted: a list item, a heading or any mark. With ``headings``
    off (pasted HTML in a box without them), a heading's line is read as its words in bold, with their marks; so is a
    heading deeper than ``deepest`` (release 5.249: a paste keeps levels 1 and 2, and a deeper one comes in as bold words
    leading its line, decision 1095). ``span`` (a copy's selection, release 5.249) cuts the line to the part it covers. A
    tile (release 5.245) is its item line, whole. A picture or a file line in the capture window's text (release 5.255,
    decision 1108) is its own line, ``![<name>](capimg:<name>)``; one on a line with words (typed beside it) comes after
    them, as a line of its own."""
    placed = text_pictures.placed_lines(block)
    if placed:
        lo, hi = _span_of(block, span)
        if not span or (lo <= block.position() and hi >= block.position() + block.length() - 1):
            words = block.text().replace(text_pictures.OBJECT, "").strip()
            line = _block_markup(block, headings, deepest, span)[0].replace(text_pictures.OBJECT, "") if words else ""
            return "\n".join([line] * bool(words) + placed), True
        text, formatted = _block_markup(block, headings, deepest, span)  # part of its words: without the picture
        return text.replace(text_pictures.OBJECT, ""), formatted
    return _block_markup(block, headings, deepest, span)


def _block_markup(block, headings: bool = True, deepest: int | None = None,
                  span: tuple[int, int] | None = None) -> tuple[str, bool]:
    if tile_edit.is_tile(block):
        line = tile_edit.line_of(block)
        return line, bool(line)
    level = block.blockFormat().headingLevel()
    kept = headings and (deepest is None or level <= deepest)
    if level and kept and block.textList() is None:  # a heading's words, without marks (release 5.28), its files' links kept
        words = heading_words_of(block, span)
        return (f"{'#' * max(1, min(level, 3))} {words}", True) if words else ("", False)
    segments = _segments_of(block, span, bold=bool(level) and block.textList() is None)
    formatted = any(marks for _, marks, _ in segments)
    line = markup.marks_text([(markup.escape_inline(text), marks, colour) for text, marks, colour in segments])
    lst = block.textList()
    if lst is not None:
        fmt = lst.format()
        marker = block.blockFormat().marker()
        if marker != MARKER.NoMarker:  # a checklist line (release 5.26)
            number = "- [x] " if marker == MARKER.Checked else "- [ ] "
        else:
            number = f"{lst.itemNumber(block) + 1}. " if fmt.style() in NUMBERED else "- "
        return "  " * max(0, fmt.indent() - 1) + number + line, True
    return markup.escape_line_start(line), formatted


def document_markup(doc: QTextDocument, headings: bool = True, deepest: int | None = None) -> tuple[str, bool]:
    """The document as markup, and whether anything in it is formatted. A line of text that would read as a heading
    keeps a backslash before it (release 5.28). A paste keeps headings at levels 1 and 2 (``deepest``, release 5.249,
    decision 1114) in a box that takes them (``headings``), and reads any other heading as bold words leading its line."""
    lines: list[str] = []
    formatted = False
    block = doc.begin()
    while block.isValid():
        line, marked = block_markup(block, headings, deepest)
        level = block.blockFormat().headingLevel()
        if block.textList() is None and not (headings and level and (deepest is None or level <= deepest)):
            line = markup.escape_heading(line)
        lines.append(line)
        formatted = formatted or marked
        block = block.next()
    return "\n".join(lines), formatted


class _FoldGutter(QWidget):
    """The strip left of a box's text with its headings' fold arrows (release 5.28): a click on one folds or opens it."""

    def __init__(self, edit: RichEdit) -> None:
        super().__init__(edit)
        self.edit = edit
        self.setMouseTracking(True)
        self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for b in self.edit._visible_headings(event.rect().top(), event.rect().bottom()):
            self.edit._paint_arrow(p, b)
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        h = self.edit.heading_row_at(int(event.position().y()))
        if event.button() == Qt.MouseButton.LeftButton and h is not None:
            self.edit.toggle_fold(h)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        h = self.edit.heading_row_at(int(event.position().y()))
        hover = h.blockNumber() if h is not None else -1
        self.setCursor(Qt.CursorShape.PointingHandCursor if h is not None else Qt.CursorShape.ArrowCursor)
        if hover != self.edit._hover:
            self.edit._hover = hover
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self.edit._hover != -1:
            self.edit._hover = -1
            self.update()
        super().leaveEvent(event)


class RichEdit(QTextEdit):
    """The formatted content text box. ``formatting`` is sent when the cursor's formatting changes, for the toolbar."""

    formatting = Signal()
    #: A picture pasted (a screenshot, a copied image), for the box's window to keep as a file (release 5.27).
    image_pasted = Signal(object)
    #: Whether a pasted picture goes to ``image_pasted`` (the capture window and the notes page); else it's left out.
    takes_pictures = False
    #: Whether its lines can be made headings, with the keys and the format bar's Heading menu (release 5.28).
    takes_headings = False
    #: Whether it holds the notes' words (release 5.282, decisions 1311 and 1312): Georgia at 11 pt, the notes' spacing and
    #: marks, and the bar over a selection. A checklist's row (``checklist_summary``) is a line of the window's words.
    notes_words = True
    #: Whether this box draws and handles its headings' fold arrows itself (the capture window's; the notes page has its own).
    folds_here = False
    #: Whether another box shows the same document (``show_text_of``).
    _shares_text = False
    #: The heading list (release 5.156, the notes topics plan's decisions 704 to 708): given a topic heading's level, its
    #: words so far, the topic heading it's under and the box's other topic headings (``topics.Heading``), the box's
    #: window gives the rows (``topics.options`` for its task). None: no list in this box.
    heading_options: Callable[[int, str, str, list], object] | None = None
    #: Whether another list of the box's window is open at the caret (the capture window's @ and # list), which the
    #: heading list gives way to.
    other_list_open: Callable[[], bool] | None = None
    #: The stock headings (release 5.169, the stock headings plan's decision 790), from Settings: under one with nothing
    #: written yet, what belongs there is painted muted on the empty line below (``stock_hint``). None: not in this box.
    stock_headings: Callable[[], Sequence] | None = None
    #: Whether Ctrl+T makes tiles here (release 5.245, decisions 1083 to 1085): the capture window's box and the notes page.
    takes_tiles = False
    #: A tile's bubbles (release 5.248, decision 1088): the people, tasks and labels they offer (``items.Names``), and the
    #: day their words are read from, each a function its window sets; without them, no names and the computer's day.
    tile_names: Callable[[], object] | None = None
    tile_today: Callable[[], object] | None = None
    #: Task details (release 5.248, decision 1091): every tile's people and Due at its line's end. The notes page's switch.
    task_details = False
    #: ``[[`` opens the list of files here (release 5.324, the design workspace's email-notes-2026-12-28-plan.md, decision
    #: 1598), and the margin's marks beside what a file covers (1602): ``ui.file_links``'s, given by the box's window. What a
    #: link's file is (``file_notes.FileFacts``), given its target; None for one that isn't known.
    file_links = None
    file_marks = None
    file_facts: Callable[[str], object] | None = None
    #: Opens a link's file on the owner's Ctrl+click, given its target.
    open_file: Callable[[str], None] | None = None
    _said_tip = False
    #: The box's own extra selections, and the hovered link's underline drawn with them (release 5.257).
    _own_extras: tuple = ()
    _link_hover: tuple = ()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptRichText(True)
        self.setTabChangesFocus(False)
        self.document().setIndentWidth(INDENT)
        if self.notes_words:  # the notes' words and their spacing from the first line (release 5.282, decisions 1311 and 1312)
            self.setFont(tokens.notes_font())
            self._space_first()
        self.currentCharFormatChanged.connect(lambda _: self.formatting.emit())
        # A stock heading's muted line goes once anything is written under it, which may be lines below it (decision 790).
        self.textChanged.connect(lambda: self.stock_headings is not None and self.viewport().update())
        self.cursorPositionChanged.connect(self.formatting.emit)
        # Handled as keys, not shortcuts, so they win over a window's own (the browse tool's Ctrl+B hides its views).
        bullets, numbers = (lambda: self.toggle_list(False)), (lambda: self.toggle_list(True))
        self._keys: dict[str, Callable[[], None]] = {
            "Ctrl+B": self.toggle_bold, "Ctrl+I": self.toggle_italic, "Ctrl+U": self.toggle_underline,
            "Ctrl+-": self.toggle_strike, "Ctrl+Alt+H": self.toggle_highlight, "Ctrl+.": bullets, "Ctrl+/": numbers,
            "Ctrl+Up": lambda: self.to_paragraph(-1), "Ctrl+Down": lambda: self.to_paragraph(1),
            "Ctrl+Shift+Up": lambda: self.to_paragraph(-1, True), "Ctrl+Shift+Down": lambda: self.to_paragraph(1, True),
            "Alt+Shift+Up": lambda: self.move_lines(-1), "Alt+Shift+Down": lambda: self.move_lines(1),
            "Alt+Shift+Right": lambda: self.indent_item(1), "Alt+Shift+Left": lambda: self.indent_item(-1),
            "Ctrl+1": self.toggle_checklist,  # OneNote's to-do key (release 5.26, decision 86)
            # release 5.7's keys, kept (decision 56)
            "Ctrl+Shift+X": self.toggle_strike, "Ctrl+Shift+H": self.toggle_highlight, "Ctrl+Shift+L": bullets, "Ctrl+Shift+O": numbers,
            # The words alone, never a picture (release 5.255, the design workspace's notes plan, release G: decision 1109).
            "Ctrl+Shift+V": self.paste_words}
        if self.takes_headings:  # OneNote's heading keys, as on the notes page (release 5.28)
            self._keys.update({f"Ctrl+Alt+{n}": (lambda n=n: self.set_heading(n)) for n in range(4)})
        if self.takes_tiles:  # a tile you type (release 5.245, decision 1084); Ctrl+T was free in both boxes
            self._keys["Ctrl+T"] = self.ctrl_t
        #: The caret's tile's bubbles (release 5.248, decision 1088), in a box that takes tiles.
        self.bubbles = tile_bubbles.Bubbles(self) if self.takes_tiles else None
        self._hover = -1
        self._quiet_fold = False
        if self.folds_here:
            self._keys.update({"Alt+Shift+-": lambda: self.fold_here(True), "Alt+Shift+_": lambda: self.fold_here(True),
                               "Alt+Shift++": lambda: self.fold_here(False), "Alt+Shift+=": lambda: self.fold_here(False)})
            self._gutter = _FoldGutter(self)
            self.verticalScrollBar().valueChanged.connect(self._gutter.update)
            self._heading_timer = QTimer(self)
            self._heading_timer.setSingleShot(True)
            self._heading_timer.setInterval(0)
            self._heading_timer.timeout.connect(self.headings_changed)
            self.document().contentsChange.connect(self._contents_changed)
            self.cursorPositionChanged.connect(self._caret_moved)

    def setDocument(self, document: QTextDocument) -> None:  # noqa: N802 - Qt's name
        super().setDocument(document)
        document.setIndentWidth(INDENT)
        if self.folds_here:  # the pinned window shows the capture window's own text
            document.contentsChange.connect(self._contents_changed)
            self.headings_changed()

    def show_text_of(self, other: RichEdit) -> None:
        """Show another box's own document, as the pinned window's box does the capture window's. A document has one
        width, and any box showing it sets that width when its scroll bar comes or goes, hidden or not (item 75). So the
        box on screen holds it: a hidden box keeps its scroll bar as it is, and a box coming back takes the width."""
        self.setDocument(other.document())
        self._shares_text = other._shares_text = True

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        if self._shares_text:
            on = self.verticalScrollBar().isVisibleTo(self)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn if on else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        if self._shares_text:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.document().setPageSize(QSizeF(self.viewport().width(), -1))

    def _key_action(self, event) -> Callable[[], None] | None:
        return self._keys.get(QKeySequence(event.keyCombination()).toString())

    def event(self, event) -> bool:  # noqa: D102 - Qt's
        if self.file_links is not None and self.file_links.handle(event):  # the list ``[[`` opened, or a link being named
            return True
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self.bubbles is not None and self.bubbles.claims(event):
            # Ctrl+Tab and Ctrl+Shift+Tab on a tile (release 5.248, decision 1088): its bubbles, before Qt's focus chain
            # or a window's tabs; elsewhere they're as they were.
            if event.type() == QEvent.Type.KeyPress:
                self.bubbles.step(event.key() == Qt.Key.Key_Backtab or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return True
        if event.type() == QEvent.Type.ShortcutOverride and (self._key_action(event) or self._heading_keys(event)
                                                             or self._link_key(event)):
            event.accept()  # the key comes to keyPressEvent, not to a shortcut
            return True
        if event.type() == QEvent.Type.KeyPress and self.heading_options is not None:
            if self._heading_list_key(event):
                event.accept()
                return True
            handled = super().event(event)
            self._after_key(event)
            return handled
        return super().event(event)

    # ---- the heading list (release 5.156, decisions 704 to 708) ----
    def _heading_keys(self, event) -> bool:
        """Whether a key is the heading list's before any shortcut: Ctrl+Space on a topic heading (decision 704), and the
        list's own keys while it shows. Elsewhere Ctrl+Space stays the window's (the Task view's preview)."""
        if self.heading_options is None or event.type() != QEvent.Type.ShortcutOverride:
            return False
        combo = QKeySequence(event.keyCombination()).toString()
        if combo == "Ctrl+Space":
            return self.topic_level(self.textCursor().block()) > 0
        return self._heading_list is not None and self._heading_list.isVisible() and combo in ("Esc", "Tab", "Return", "Enter", "Up", "Down")

    _heading_list = None
    #: The block the list was shown for, and whether Esc closed it until more is typed (decision 706).
    _heading_block = -1
    _heading_shut = False

    def topic_level(self, block) -> int:
        """A topic heading's level (1 or 2), or 0 for any other line: text, a day heading, or a retired level 3, bold words
        since release 5.260 (decision 1095) (``docrepo.topics``)."""
        from docrepo import notes_page

        level = block.blockFormat().headingLevel()
        return level if level in nesting.LEVELS and notes_page.day_of(block.text()) is None else 0

    def counted_level(self, block) -> int:
        """The level a line counts at for folding (release 5.260, decision 1095): 1 or 2 for a heading, 0 for text and for a
        retired level 3, drawn as bold words. The notes page counts a day line as none too (decision 1096)."""
        return nesting.counted(block.blockFormat().headingLevel())

    def headings_markup(self) -> str:
        """The box's text as markup, which ``topics.sections`` reads for the box's own headings."""
        return self.value()[0]

    def ends_reach(self, block) -> bool:
        """Whether a line ends a topic heading's reach above it (decision 708): a day heading here; the notes page adds
        captions and lead lines."""
        from docrepo import notes_page

        return bool(block.blockFormat().headingLevel()) and notes_page.day_of(block.text()) is not None

    def heading_under(self, block, level: int) -> str:
        """The topic heading a heading at ``level`` on ``block`` is under: the nearest one above it at a lower level,
        within its reach (decision 708)."""
        from docrepo import topics

        b = block.previous()
        while b.isValid() and not self.ends_reach(b):
            lv = self.topic_level(b)
            if lv and lv < level:
                return topics.heading_words(b.text())
            b = b.previous()
        return ""

    def _heading_n(self, block) -> int:
        """The block's place among the box's heading lines, day headings counted: ``topics.Heading.n``."""
        n, b = -1, self.document().begin()
        while b.isValid():
            if b.blockFormat().headingLevel():
                n += 1
            if b == block:
                return n
            b = b.next()
        return -1

    def hide_heading_list(self) -> None:
        if self._heading_list is not None:
            self._heading_list.hide()

    def show_heading_list(self, force: bool = False) -> None:
        """The heading list for the caret's line (decision 704): when it's a topic heading with something typed, or at
        once with ``force`` (Ctrl+Space); hidden otherwise, or while the window's other list is open."""
        from datetime import date

        from docrepo import topics
        from docrepo.ui.heading_list import HeadingList, abouts, rows_of
        from docrepo.ui.task_list import can_pick

        cursor = self.textCursor()
        block = cursor.block()
        level = self.topic_level(block)
        typed = " ".join(block.text().split())
        if (self.file_links is not None and self.file_links.showing()) or (self.heading_options is None or not level or cursor.hasSelection() or (not typed and not force) or not self.hasFocus()
                or (self.other_list_open is not None and self.other_list_open()) or (self._heading_shut and not force)):
            self.hide_heading_list()
            return
        n = self._heading_n(block)
        own = [h for h in topics.sections(self.headings_markup()) if h.n != n]
        listing = self.heading_options(level, typed, self.heading_under(block, level), own)
        rows = rows_of(listing, date.today()) if isinstance(listing, topics.Listing) else []
        about = abouts(listing) if isinstance(listing, topics.Listing) else {}
        if not any(can_pick(r) for r in rows):
            self.hide_heading_list()
            return
        host = self.window()
        if self._heading_list is None or self._heading_list.parentWidget() is not host:
            self._heading_list = HeadingList(host)
            self._heading_list.picked.connect(self._pick_heading)
        self._heading_block = block.blockNumber()
        rect = self.cursorRect(cursor)
        at = self.viewport().mapTo(host, rect.bottomLeft()) + QPoint(0, 3)
        above = self.viewport().mapTo(host, rect.topLeft()).y() - 3
        self._heading_list.show_at(rows, at, above, about)

    def _heading_list_key(self, event) -> bool:
        """A key for the open list (decision 706): True when it used the key. Ctrl+Space shows it on a topic heading."""
        combo = QKeySequence(event.keyCombination()).toString()
        if combo == "Ctrl+Space":
            if not self.topic_level(self.textCursor().block()):
                return False
            self._heading_shut = False
            self.show_heading_list(force=True)
            return True
        hl = self._heading_list
        if hl is None or not hl.isVisible() or event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        if event.key() == Qt.Key.Key_Escape:
            self._heading_shut = True
        return hl.handle_key(event.key())

    def _after_key(self, event) -> None:
        """After a key has done its work: typing or deleting in a topic heading narrows the list, or shows it; a key that
        took the caret off its line hides it."""
        typed = bool(event.text()) and event.text().isprintable()
        if typed or event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self._heading_shut = False
            QTimer.singleShot(0, self.show_heading_list)  # after the window's other list has had its turn
        elif self._heading_list is not None and self._heading_list.isVisible() and self.textCursor().blockNumber() != self._heading_block:
            self.hide_heading_list()

    def _pick_heading(self, option) -> None:
        """A row taken (decision 706): the heading line's words become the row's, at the line's level; the caret goes to
        the line's end, and the list closes until something more is typed."""
        block = self.document().findBlockByNumber(self._heading_block)
        self.hide_heading_list()
        if not block.isValid() or not self.topic_level(block):
            return
        if self.place_stock(block, option):  # on a project's page, a missing stock heading goes in its place (release 5.266)
            self._heading_shut = True
            return
        keep = QTextCursor(block)
        if block.length() > 1:
            keep.movePosition(QTextCursor.MoveOperation.NextCharacter)
        fmt = keep.charFormat()
        if text_links.target_of(fmt):  # a line that starts with a link: the row's words aren't part of it (release 5.324)
            fmt = text_links.plain(fmt)
        c = QTextCursor(block)
        c.beginEditBlock()
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c.insertText(option.value, fmt)
        c.endEditBlock()
        self.setTextCursor(c)
        self._heading_shut = True

    def place_stock(self, block, option) -> bool:
        """Whether the heading list's pick (``option``) on ``block`` was written elsewhere, as the notes page writes a
        project's missing stock heading in its Settings place (release 5.266, decision 1104; ``NotesEdit``'s). Here, no."""
        return False

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(event)
        self.hide_heading_list()
        if self.file_links is not None:
            self.file_links.hide()

    def clear(self) -> None:
        """Empty the box, and start the next text with no formatting."""
        if self.bubbles is not None:
            self.bubbles.close()
        super().clear()
        if self.file_links is not None:
            self.file_links.reset()  # a link being named went with the text (release 5.324)
        text_pictures.forget(self)  # its pictures went with the document's resources (release 5.255)
        self.setCurrentCharFormat(QTextCharFormat())
        self._space_first()

    def loadResource(self, kind: int, url):  # noqa: N802 - Qt's name
        """A picture or a file line in the text (release 5.255, ``text_pictures``) that Qt asks for again, or a path
        link's icon (release 5.257, ``text_links``)."""
        found = text_pictures.load(self, url)
        if found is None:
            found = text_links.icon_image(url)
        return found if found is not None else super().loadResource(kind, url)

    # ---- the value ----
    def value(self) -> tuple[str, bool]:
        """What to save: (markup, True) when anything is formatted, else (the plain text, False)."""
        text, formatted = document_markup(self.document())
        return (text, True) if formatted else (self.toPlainText().replace(" ", "\n").replace(" ", "\n"), False)

    def plain(self) -> str:
        """The text in words: list items keep their markers ("- item"), marks are dropped."""
        text, formatted = self.value()
        return markup.to_plain(text) if formatted else text

    def setPlainText(self, text: str) -> None:  # noqa: N802 - Qt's name
        """Plain text, its lines given the notes' spacing (release 5.282, decision 1312): where Undo starts, as Qt has it."""
        super().setPlainText(text)
        if self.notes_words:
            self.style_spacing()
            self.undo_starts_here()

    def set_value(self, text: str, formatted: bool) -> None:
        """Show saved content text: markup when ``formatted``, else plain text."""
        if self.bubbles is not None:
            self.bubbles.close()
        if formatted:
            self.setHtml(markup.to_html(text))
            self.style_headings()
            if self.takes_tiles:  # a draft's tiles to make, from their item lines (release 5.245)
                self.tiles_from_lists()
            self.style_spacing()  # the notes' spacing (release 5.282, decision 1312)
            text_links.dress(self.document())  # a path link's icon (release 5.257)
            text_links.settle(self)  # a discarded file's link is words (release 5.324)
        else:
            self.setPlainText(text)
            self.style_spacing()
        # The text as it was given, its look included, is where Undo starts: the spacing and a link's icon are shown, not
        # something to undo.
        self.undo_starts_here()
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)
        if self.file_links is not None:
            self.file_links.reset()  # the text before it, and any link being named there, are gone
        if self.file_marks is not None:
            self.file_marks.refresh()

    def remove_line(self, line: str) -> None:
        """Delete the first line (block) whose text is ``line``, in any case, keeping the rest of the formatting."""
        block = self.document().begin()
        while block.isValid():
            if block.text().strip().lower() == line.strip().lower():
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                if block.blockNumber() == 0:  # the first block: take the line break after it instead of before
                    cursor = QTextCursor(block)
                    cursor.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
                    if cursor.position() == block.position():  # the only block
                        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
                return
            block = block.next()

    # ---- formatting ----
    def _merge(self, fmt: QTextCharFormat) -> None:
        cursor = self.textCursor()
        if not cursor.hasSelection():
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        cursor.mergeCharFormat(fmt)
        self.mergeCurrentCharFormat(fmt)

    def toggle_bold(self) -> None:
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Weight.Normal if self.fontWeight() >= QFont.Weight.DemiBold.value else QFont.Weight.Bold)
        self._merge(fmt)

    def toggle_italic(self) -> None:
        fmt = QTextCharFormat()
        fmt.setFontItalic(not self.fontItalic())
        self._merge(fmt)

    def toggle_underline(self) -> None:
        fmt = QTextCharFormat()
        fmt.setFontUnderline(not self.fontUnderline())
        self._merge(fmt)

    def toggle_strike(self) -> None:
        fmt = QTextCharFormat()
        fmt.setFontStrikeOut(not self.currentCharFormat().fontStrikeOut())
        self._merge(fmt)

    def current_highlight(self) -> str | None:
        fmt = self.currentCharFormat()
        return highlight_name(fmt.background().color()) if fmt.background().style() != Qt.BrushStyle.NoBrush else None

    def set_highlight(self, name: str | None) -> None:
        """Highlight the selection (or the word) yellow, green or pink, or take the highlight off (None)."""
        fmt = QTextCharFormat()
        fmt.setBackground(QBrush(QColor(markup.HIGHLIGHTS[name])) if name else QBrush(Qt.BrushStyle.NoBrush))
        self._merge(fmt)

    def toggle_highlight(self) -> None:
        self.set_highlight(None if self.current_highlight() else "yellow")

    def toggle_list(self, numbered: bool) -> None:
        """Make the line, or the selected lines, a bulleted or numbered list; again takes them out of it. A tile stays a tile
        (release 5.245): it nests with Tab."""
        cursor = self.textCursor()
        if tile_edit.is_tile(cursor.block()):
            return
        style = QTextListFormat.Style.ListDecimal if numbered else QTextListFormat.Style.ListDisc
        lst = cursor.currentList()
        if lst is not None and (lst.format().style() in NUMBERED) == numbered:
            self._unlist(cursor)
            return
        if lst is not None:
            fmt = lst.format()
            fmt.setStyle(style)
            lst.setFormat(fmt)
            return
        fmt = QTextListFormat()
        fmt.setStyle(style)
        fmt.setIndent(1)
        cursor.createList(fmt)

    @staticmethod
    def leave_list(block) -> None:
        """Take a line out of its list with no indent of its own: QTextList.remove hands it the list's, and on screen
        a line's indent and its list's add up, though the markup reads only the list's (item 74)."""
        block.textList().remove(block)
        bf = block.blockFormat()
        bf.setIndent(0)
        QTextCursor(block).setBlockFormat(bf)

    def _unlist(self, cursor: QTextCursor) -> None:
        start, end = sorted((cursor.selectionStart(), cursor.selectionEnd()))
        block = self.document().findBlock(start)
        while block.isValid() and block.position() <= end:
            if block.textList() is not None:
                self.leave_list(block)
            if block.blockFormat().marker() != MARKER.NoMarker:
                self._set_tick(block, None)
            block = block.next()

    def indent_item(self, delta: int) -> bool:
        """Tab or Shift+Tab in a list item: a level in or out, one step of undo. Out of the first level ends the list there.
        A selection of several lines moves its items together, or not at all (release 5.329, ``block_indent``)."""
        return block_indent.move(self, delta) or self._indent_line(delta)

    def _indent_line(self, delta: int) -> bool:
        """The caret's own line a level in or out (``indent_item``)."""
        cursor = self.textCursor()
        block = cursor.block()
        lst = block.textList()
        if lst is None:
            return False
        fmt = QTextListFormat(lst.format())
        level = fmt.indent() + delta
        cursor.beginEditBlock()
        if level < 1:
            self._unlist(cursor)
        else:
            # Rejoin a list at that level just above, so numbering carries on; else start one.
            prev = block.previous()
            while prev.isValid() and tile_edit.deeper(prev, level):  # past a tile under it too, as it's read back (5.329)
                prev = prev.previous()
            target = prev.textList() if prev.isValid() else None
            self.leave_list(block)
            if target is not None and target.format().indent() == level:
                target.add(block)
            else:
                fmt.setIndent(level)
                QTextCursor(block).createList(fmt)
        cursor.endEditBlock()
        return True

    # ---- tiles (release 5.245, decisions 1083 to 1085) ----
    def ctrl_t(self) -> None:
        """Ctrl+T: the line, or each selected line, a tile to make; again on one, its words again (``tile_edit.ctrl_t``)."""
        if tile_edit.ctrl_t(self, self._can_tile):
            b = self.textCursor().block()
            if tile_edit.is_tile(b):
                self.style_tile(b)
                self.setCurrentCharFormat(QTextCharFormat())
            self.viewport().update()

    def _can_tile(self, block) -> bool:
        """Whether a line can be made a tile: not a heading or a table's cell."""
        return not block.blockFormat().headingLevel() and QTextCursor(block).currentTable() is None

    def style_tile(self, block) -> None:
        """A tile's look beyond its block's format: a line's spacing (release 5.282); on the notes page a made tile's words
        too (``NotesEdit``)."""
        self.space_block(block)

    def tiles_from_lists(self) -> int:
        """The box's kept tiles to make, read back from their item lines as tiles (``tile_edit.from_lists``)."""
        n = tile_edit.from_lists(self)
        if n:
            for b in self.blocks():
                if tile_edit.is_tile(b):
                    self.style_tile(b)
        return n

    def _paint_tiles(self, p: QPainter, b) -> None:
        """A tile to make's dashed circle (decision 1090); the notes page paints its made tiles itself. With Task details
        (release 5.248, decision 1091), its people and Due at its line's end, unless it's open, when its pills say them."""
        if tile_edit.to_make(b):
            tile_edit.paint_to_make(self, p, b)
            if self.task_details and not (self.bubbles is not None and self.bubbles.is_open(b)):
                tile_edit.paint_details(self, p, b)

    # ---- checklists (release 5.26, decisions 86 and 91) ----
    def _checkable(self, block) -> bool:
        """Whether a line can be a checklist line (the notes page leaves out headings, captions and file lines; a tile is a
        task already, release 5.245)."""
        return not tile_edit.is_tile(block)

    @staticmethod
    def is_check(block) -> bool:
        return block.textList() is not None and block.blockFormat().marker() != MARKER.NoMarker

    def _set_tick(self, block, done: bool | None) -> None:
        """Tick (True), untick (False) or take the box off (None), greying a ticked line's words (decision 91)."""
        c = QTextCursor(block)
        bf = block.blockFormat()
        bf.setMarker(MARKER.NoMarker if done is None else MARKER.Checked if done else MARKER.Unchecked)
        c.setBlockFormat(bf)
        ranges, it = [], block.begin()
        while not it.atEnd():
            frag = it.fragment()
            ranges.append((frag.position(), frag.length(), QTextCharFormat(frag.charFormat())))
            it += 1
        for pos, length, fmt in ranges:
            if done:
                fmt.setForeground(QColor(tokens.colour("ticked")))
            else:
                fmt.clearForeground()
            r = QTextCursor(self.document())
            r.setPosition(pos)
            r.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            r.setCharFormat(fmt)
        if self.textCursor().block() == block:  # what's typed next on the line matches it
            fmt = self.currentCharFormat()
            if done:
                fmt.setForeground(QColor(tokens.colour("ticked")))
            else:
                fmt.clearForeground()
            self.setCurrentCharFormat(fmt)

    def toggle_tick(self, block) -> None:
        """Tick or untick a checklist line: one step of undo. A tick draws itself in (release 5.195, decision 870)."""
        if not self.is_check(block):
            return
        c = QTextCursor(block)
        c.beginEditBlock()
        done = block.blockFormat().marker() != MARKER.Checked
        self._set_tick(block, done)
        c.endEditBlock()
        self.formatting.emit()
        if done:
            from docrepo.ui import motion

            number = block.blockNumber()
            motion.animate(self, "tick", 0.0, 1.0, motion.TICK_MS, lambda t: self._drawing_tick(number, t),
                           lambda: self._drawing_tick(None, 1.0))

    def _drawing_tick(self, number: int | None, t: float) -> None:
        """The line whose tick is drawing, and how far (0 to 1), for ``_paint_box``; None when none is."""
        self._tick_drawing = None if number is None else (number, t)
        self.viewport().update()

    def _make_check(self, block) -> None:
        if block.textList() is None:
            prev = block.previous()
            lst = prev.textList() if prev.isValid() and self.is_check(prev) else None
            if lst is not None and lst.format().indent() == 1:
                lst.add(block)
            else:
                fmt = QTextListFormat()
                fmt.setStyle(QTextListFormat.Style.ListDisc)
                fmt.setIndent(1)
                QTextCursor(block).createList(fmt)
        self._set_tick(block, False)

    def toggle_checklist(self) -> None:
        """Ctrl+1 or the Checklist button: the line, or the selected lines, become checklist lines; again takes them out
        (decision 86), back to lines of text."""
        c = self.textCursor()
        start, end = sorted((c.selectionStart(), c.selectionEnd()))
        targets, b = [], self.document().findBlock(start)
        while b.isValid() and b.position() <= end:
            if self._checkable(b):
                targets.append(b)
            b = b.next()
        if not targets:
            return
        c.beginEditBlock()
        if all(self.is_check(t) for t in targets):
            for t in targets:
                self._set_tick(t, None)
                self.leave_list(t)
        else:
            for t in targets:
                if not self.is_check(t):
                    self._make_check(t)
        c.endEditBlock()
        self.formatting.emit()

    # ---- headings (release 5.28, mods log round 4) ----
    def blocks(self):
        b = self.document().begin()
        while b.isValid():
            yield b
            b = b.next()

    def _base_points(self) -> float:
        """The size headings are sized from: the notes' (release 5.282, decision 1311) in a box of the notes' words."""
        if self.notes_words:
            return float(tokens.NOTES)
        return QFontInfo(self.font()).pointSizeF() or float(tokens.BODY)

    # ---- the notes' spacing (release 5.282, decision 1312: ``notes_look``) ----
    #: The bar over the words selected (release 5.282, decision 1314), once its window asks for it (``use_selection_bar``).
    selection_bar = None

    def use_selection_bar(self):
        """The bar over the words selected, in a notes window's box (the notes page, a work window's, the capture window's):
        made once, and shown only while the box can be edited (``selection_bar``)."""
        if self.selection_bar is None:
            from docrepo.ui.selection_bar import SelectionBar

            self.selection_bar = SelectionBar(self)
        return self.selection_bar

    def fresh_block(self) -> QTextBlockFormat:
        """A new line of text's format: the notes' spacing in a box of the notes' words, else none."""
        return notes_look.text_format(self.font()) if self.notes_words else QTextBlockFormat()

    def space_block(self, block) -> None:
        """Give ``block`` its spacing as a heading or a line of text, keeping the rest of its format; a table's cell, a box
        not of the notes' words and a line that has it already are left as they are."""
        if not self.notes_words or QTextCursor(block).currentTable() is not None:
            return
        level = nesting.counted(block.blockFormat().headingLevel())
        new = notes_look.heading_format(level, not block.previous().isValid()) if level else notes_look.text_format(self.font())
        bf = block.blockFormat()
        if not notes_look.same_spacing(bf, new):
            QTextCursor(block).setBlockFormat(notes_look.apply(bf, new))

    def undo_starts_here(self, modified: bool = False) -> None:
        """Undo starts at the text as it is now, its look included, and the text counts as unchanged (as Qt's own
        ``setPlainText`` leaves it) unless ``modified``. Qt marks a document modified once its undo steps differ from those
        it had when it was last set unmodified, and clearing them doesn't move that mark: so it's set again here, or the
        next edit block, even a highlighter's tint, would mark the text modified."""
        doc = self.document()
        doc.clearUndoRedoStacks()
        if not modified:
            doc.setModified(True)
            doc.setModified(False)

    def style_spacing(self, first: int = 0, last: int | None = None) -> None:
        """Every line's spacing, ``first`` to ``last`` by number (all of them by default), in one edit block, so the text is
        laid out once, not once a line, and its height changes once. The spacing is a look, not an edit: the document is
        no more modified than it was."""
        if not self.notes_words:
            return
        doc = self.document()
        was = doc.isModified()
        block = QTextCursor(doc)
        block.beginEditBlock()
        try:
            b = doc.findBlockByNumber(first)
            while b.isValid() and (last is None or b.blockNumber() <= last):
                self.space_block(b)
                b = b.next()
        finally:
            block.endEditBlock()
        doc.setModified(was)

    def _space_first(self) -> None:
        """An empty box's line given the text's spacing, so what's typed and each Enter after it take it, with nothing to
        undo; a box showing another's text (the pinned window's) leaves it to that box."""
        doc = self.document()
        if self.notes_words and doc.blockCount() == 1 and not doc.begin().text():
            was = doc.isModified()
            self.space_block(doc.begin())
            self.undo_starts_here(was)

    def style_heading(self, block) -> None:
        """Give a heading its look (a little larger, semi-bold, room above), or a line of text back its own. A retired level 3
        (release 5.260, decision 1095) is bold words leading its line, at the text's size and spacing."""
        stored = block.blockFormat().headingLevel()
        level = nesting.counted(stored)
        bf = block.blockFormat()
        if self.notes_words:  # the notes' spacing (release 5.282, decision 1312), a heading's or a line's
            notes_look.apply(bf, notes_look.heading_format(level, not block.previous().isValid()) if level
                             else notes_look.text_format(self.font()))
        elif level:
            bf.setTopMargin({1: 10, 2: 8}.get(level, 6) if block.previous().isValid() else 2)
            bf.setBottomMargin(2)
        else:
            bf.clearProperty(QTextFormat.Property.BlockTopMargin)
            bf.clearProperty(QTextFormat.Property.BlockBottomMargin)
        c = QTextCursor(block)
        c.setBlockFormat(bf)
        ranges, it = [], block.begin()
        while not it.atEnd():
            frag = it.fragment()
            ranges.append((frag.position(), frag.length(), QTextCharFormat(frag.charFormat())))
            it += 1
        for pos, length, fmt in ranges:
            fmt.clearProperty(QTextFormat.Property.FontSizeAdjustment)
            if level:
                fmt.setFontPointSize(self._base_points() + HEADING_SIZES.get(level, 0.5))
                fmt.setFontWeight(QFont.Weight.DemiBold)
            else:
                fmt.clearProperty(QTextFormat.Property.FontPointSize)
                fmt.setFontWeight(QFont.Weight.Bold if stored else QFont.Weight.Normal)
            c.setPosition(pos)
            c.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            c.setCharFormat(fmt)
        cf = QTextCharFormat(block.charFormat())  # what's typed into an empty heading
        cf.clearProperty(QTextFormat.Property.FontSizeAdjustment)
        if level:
            cf.setFontPointSize(self._base_points() + HEADING_SIZES.get(level, 0.5))
            cf.setFontWeight(QFont.Weight.DemiBold)
        elif stored:
            cf.clearProperty(QTextFormat.Property.FontPointSize)
            cf.setFontWeight(QFont.Weight.Bold)
        else:
            cf.clearProperty(QTextFormat.Property.FontPointSize)
            cf.clearProperty(QTextFormat.Property.FontWeight)
        QTextCursor(block).setBlockCharFormat(cf)

    def style_headings(self) -> None:
        """Every heading's look, after the box has been given saved text (Qt's own heading sizes are far larger)."""
        for b in list(self.blocks()):
            if b.blockFormat().headingLevel():
                self.style_heading(b)
        if self.folds_here:
            self.headings_changed()

    def set_heading(self, level: int) -> None:
        """Ctrl+Alt+1 and 2 (OneNote's keys): the line, or each selected line, becomes a heading of that level; Ctrl+Alt+0
        makes it text again. A list item is left as it is. Ctrl+Alt+3 makes none since release 5.260 (decision 1095): it
        says so."""
        if not self.takes_headings:
            return
        if level not in (0, *nesting.LEVELS):
            self.message.emit(LEVEL_3_RETIRED)
            return
        cursor = self.textCursor()
        start, end = sorted((cursor.selectionStart(), cursor.selectionEnd()))
        doc = self.document()
        targets, b = [], doc.findBlock(start)
        while b.isValid() and b.position() <= end:
            if b.textList() is None and not tile_edit.is_tile(b):  # nor a tile (release 5.245)
                targets.append(b)
            b = b.next()
        if not targets:
            return
        cursor.beginEditBlock()
        for b in targets:
            bf = b.blockFormat()
            bf.setHeadingLevel(level)
            QTextCursor(b).setBlockFormat(bf)
            if not level:
                b.setUserState(-1)
            self.style_heading(b)
        cursor.endEditBlock()
        fmt = QTextCharFormat(self.currentCharFormat())
        if level:
            fmt.setFontPointSize(self._base_points() + HEADING_SIZES.get(level, 0.5))
            fmt.setFontWeight(QFont.Weight.DemiBold)
        else:
            fmt.clearProperty(QTextFormat.Property.FontPointSize)
            fmt.setFontWeight(QFont.Weight.Normal)
        self.setCurrentCharFormat(fmt)
        if self.folds_here:
            self.headings_changed()

    def heading_level(self) -> int:
        """The caret's line's heading level, 0 for text."""
        return self.textCursor().block().blockFormat().headingLevel()

    # ---- folding, in a box that folds_here ----
    def _contents_changed(self, *_args) -> None:
        if not self._quiet_fold:
            self._heading_timer.start()

    def headings_changed(self) -> None:
        """After an edit: the strip for the arrows while there's a heading, and the folds shown again. The strip is the
        box's own margin, not the text's, so it never becomes a step of Ctrl+Z."""
        has = any(self.counted_level(b) for b in self.blocks())
        if has != self._gutter.isVisible():
            self.setViewportMargins(GUTTER if has else 0, 0, 0, 0)
            self._gutter.setVisible(has)
            self._place_gutter()
        self.refold()

    def _place_gutter(self) -> None:
        cr = self.contentsRect()
        self._gutter.setGeometry(cr.left(), cr.top(), GUTTER, cr.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if self.folds_here:
            self._place_gutter()

    def heading_of(self, block):
        """The nearest heading at or above ``block`` that counts (level 1 or 2, release 5.260)."""
        b = block
        while b.isValid() and not self.counted_level(b):
            b = b.previous()
        return b if b.isValid() else None

    def section_end(self, heading):
        """The last line of a heading's section: up to the next heading at its level or above."""
        level, last, b = self.counted_level(heading), heading, heading.next()
        while b.isValid() and not (self.counted_level(b) and self.counted_level(b) <= level):
            last, b = b, b.next()
        return last

    def refold(self) -> None:
        """Show and hide lines from the headings' folds: a line is hidden under any folded heading above it at a higher
        level. Only the lines that change are laid out again. A retired level 3 folds nothing (release 5.260)."""
        lo = hi = hide_level = None
        for b in self.blocks():
            level = self.counted_level(b)
            if hide_level is not None and level and level <= hide_level:
                hide_level = None
            visible = hide_level is None
            if b.isVisible() != visible:
                b.setVisible(visible)
                lo = b.position() if lo is None else lo
                hi = b.position() + b.length()
            if visible and level and b.userState() == FOLDED:
                hide_level = level
        if lo is not None:
            self._quiet_fold = True
            self.document().markContentsDirty(lo, hi - lo)
            self._quiet_fold = False
        if not self.textCursor().block().isVisible():
            self._skip_hidden(-1, False)
        self.viewport().update()
        if self.folds_here:
            self._gutter.update()

    def toggle_fold(self, heading) -> None:
        heading.setUserState(-1 if heading.userState() == FOLDED else FOLDED)
        self.refold()

    def fold_here(self, fold: bool) -> None:
        """Alt+Shift+- and Alt+Shift++, as in OneNote: fold or unfold the section the caret is in."""
        h = self.heading_of(self.textCursor().block())
        if h is not None:
            h.setUserState(FOLDED if fold else -1)
            self.refold()

    def reveal(self, block) -> None:
        """Unfold every heading that hides ``block``."""
        if block.isVisible():
            return
        bound, b = 99, block.previous()
        while b.isValid() and bound > 1:
            level = self.counted_level(b)
            if level and level < bound:
                if b.userState() == FOLDED:
                    b.setUserState(-1)
                bound = level
            b = b.previous()
        self.refold()

    def _caret_moved(self) -> None:
        """A caret put inside a folded section by a click, Find or a list's key: the section opens."""
        if not self._quiet_fold and not self.textCursor().block().isVisible():
            self.reveal(self.textCursor().block())

    def _skip_hidden(self, step: int, keep: bool) -> None:
        """After an arrow key, a caret in a folded section goes on past it, as if the section weren't there."""
        c = self.textCursor()
        b = c.block()
        if b.isVisible():
            return
        while b.isValid() and not b.isVisible():
            b = b.next() if step > 0 else b.previous()
        if not b.isValid():
            b = self.document().lastBlock() if step > 0 else self.document().begin()
            while b.isValid() and not b.isVisible():
                b = b.previous() if step > 0 else b.next()
        if not b.isValid():
            return
        pos = b.position() if step > 0 and b.position() > c.position() else b.position() + b.length() - 1
        c.setPosition(pos, QTextCursor.MoveMode.KeepAnchor if keep else QTextCursor.MoveMode.MoveAnchor)
        self._quiet_fold = True
        self.setTextCursor(c)
        self._quiet_fold = False

    def section_lines(self, heading) -> int:
        end, b, n = self.section_end(heading), heading.next(), 0
        while b.isValid() and b.position() <= end.position():
            n += 1
            b = b.next()
        return n

    def heading_row_at(self, y: int):
        """The heading whose line is at height ``y`` (the viewport's, which the strip shares), if any."""
        b = self.cursorForPosition(QPoint(4, y)).block()
        if b.isValid() and b.isVisible() and self.counted_level(b):
            r = self.cursorRect(QTextCursor(b))
            if r.top() - 4 <= y <= r.bottom() + 4:
                return b
        return None

    def _visible_headings(self, top: int, bottom: int):
        """The headings shown between heights ``top`` and ``bottom`` of the viewport."""
        layout = self.document().documentLayout()
        b = self.cursorForPosition(QPoint(4, top)).block()
        if b.previous().isValid():
            b = b.previous()
        while b.isValid():
            if b.isVisible():
                if layout.blockBoundingRect(b).top() - self.verticalScrollBar().value() > bottom:
                    return
                if self.counted_level(b):
                    yield b
            b = b.next()

    # ---- what belongs under a stock heading (release 5.169, the stock headings plan's decision 790) ----
    def stock_hint(self, block) -> str:
        """What to paint on ``block``, muted: what belongs under the stock heading just above it, when ``block`` is the
        empty line below it and nothing is written under that heading yet (every line up to the next heading empty). ""
        otherwise. It's never in the text: not saved, searched or matched for tagged labels."""
        if self.stock_headings is None or not block.isValid() or block.text() or block.blockFormat().headingLevel():
            return ""
        if block.textList() is not None:
            return ""
        head = block.previous()
        if not head.isValid() or not (level := self.topic_level(head)):
            return ""
        from docrepo import stock_headings, topics

        words = stock_headings.about(self.stock_headings()).get((level, topics.same(topics.heading_words(head.text()))), "")
        if not words:
            return ""
        b = block.next()
        while b.isValid() and not b.blockFormat().headingLevel():
            if b.text().strip() or b.textList() is not None:
                return ""
            b = b.next()
        return words

    def _paint_stock_hints(self, area) -> None:
        """Decision 790: each empty line under a stock heading with nothing written yet shows what belongs there, in the
        placeholder's colour, in italics, as a page's own placeholder is drawn."""
        p = None
        b = self.cursorForPosition(QPoint(4, area.top())).block()
        if b.previous().isValid():
            b = b.previous()
        while b.isValid():
            if b.isVisible():
                r = self.cursorRect(QTextCursor(b))
                if r.top() > area.bottom():
                    break
                words = self.stock_hint(b)
                if words:
                    if p is None:
                        p = QPainter(self.viewport())
                        font = QFont(self.document().defaultFont())
                        font.setItalic(True)
                        p.setFont(font)
                        p.setPen(self.palette().color(self.palette().ColorRole.PlaceholderText))
                    room = self.viewport().width() - r.left() - 8
                    shown = QFontMetrics(p.font()).elidedText(words, Qt.TextElideMode.ElideRight, max(room, 0))
                    p.drawText(QRectF(r.left() + 1, r.top(), max(room, 0), r.height()),
                               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shown)
            b = b.next()
        if p is not None:
            p.end()

    def _paint_pills(self, area) -> None:
        """After a folded heading's words, how many lines it holds."""
        p = None
        for b in self._visible_headings(area.top(), area.bottom()):
            if b.userState() == FOLDED:
                if p is None:
                    p = QPainter(self.viewport())
                    p.setRenderHint(QPainter.RenderHint.Antialiasing)
                self._paint_pill(p, b)
        if p is not None:
            p.end()

    def _paint_arrow(self, p: QPainter, b) -> None:
        """A heading's arrow, in the strip left of the text: pointing down while open, right while folded."""
        r = self.cursorRect(QTextCursor(b))
        folded, hover = b.userState() == FOLDED, b.blockNumber() == self._hover
        cx, cy, s = GUTTER / 2, r.center().y() + 0.5, 4.0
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
        p.setBrush(QColor(tokens.colour("text2" if folded or hover else "scroll")))
        p.drawPath(path)

    def _paint_pill(self, p: QPainter, b) -> None:
        r = self.cursorRect(QTextCursor(b))
        n = self.section_lines(b)
        text = f"{n} line{'s' if n != 1 else ''}"
        small = tokens.ui_font(tokens.CAPTION)
        fm = QFontMetrics(small)
        end = QTextCursor(b)
        end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        x = self.cursorRect(end).right() + 10  # after the heading's words (its layout may not be laid out yet)
        pill = QRectF(x, r.center().y() - fm.height() / 2 - 1, fm.horizontalAdvance(text) + 12, fm.height() + 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tokens.colour("hover")))
        p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        p.setFont(small)
        p.setPen(QColor(tokens.colour("text2")))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    def checkbox_at(self, pos: QPoint):
        """The checklist line whose box is at ``pos``, in the viewport, if any."""
        b = self.cursorForPosition(pos).block()
        if b.isValid() and b.isVisible() and self.is_check(b):
            r = self.cursorRect(QTextCursor(b))
            if r.left() - 22 <= pos.x() < r.left() and r.top() <= pos.y() <= r.bottom():
                return b
        return None

    def checkbox_point(self, block) -> QPoint:
        r = self.cursorRect(QTextCursor(block))
        return QPoint(r.left() - 10, r.center().y())

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.bubbles is not None and not self.isReadOnly() and self.bubbles.press(event):
            return  # a tile's pill (release 5.248)
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            run = text_links.link_under(self, event.position().toPoint())
            if run is not None:  # Ctrl+click opens a link (release 5.257)
                self.open_link_target(run[2])
                return
        if event.button() == Qt.MouseButton.LeftButton and not self.isReadOnly():
            box = self.checkbox_at(event.position().toPoint())
            if box is not None:
                self.toggle_tick(box)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pos = event.position().toPoint()
        link_tip = text_links.hover(self, pos)  # a link's underline and address (release 5.257)
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shown = link_tip or (self.file_marks.tip_at(pos) if self.file_marks is not None else "")  # the margin's mark (5.324)
        if shown or self._said_tip:
            self.viewport().setToolTip(shown)
            self._said_tip = bool(shown)
        if not self.isReadOnly():
            on_box = self.checkbox_at(pos) is not None
            if on_box or (link_tip and ctrl) or self.viewport().cursor().shape() == Qt.CursorShape.PointingHandCursor:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if on_box or (link_tip and ctrl) else Qt.CursorShape.IBeamCursor)
            if self.takes_tiles:  # a tile to make's dashed circle says what it is (release 5.245)
                on_tile = tile_edit.to_make_at(self, pos) is not None
                if on_tile or self.viewport().toolTip() == tile_edit.TO_MAKE_TIP:
                    self.viewport().setToolTip(tile_edit.TO_MAKE_TIP if on_tile else link_tip)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        text_links.hover(self, None)
        super().leaveEvent(event)

    # ---- links (release 5.257, release I, decision 1112) ----
    def setExtraSelections(self, selections) -> None:  # noqa: N802 - Qt's name
        """The box's own extra selections (a notes page's addresses), with the hovered link's underline kept beside them."""
        self._own_extras = tuple(selections)
        super().setExtraSelections([*self._own_extras, *self._link_hover])

    def set_link_hover(self, selections) -> None:
        """The hovered link's underline, beside the box's own extra selections."""
        self._link_hover = tuple(selections)
        super().setExtraSelections([*self._own_extras, *self._link_hover])

    def links_here(self, block) -> bool:
        """Whether a line's words can be a link: a tile's name and a heading's words are kept without marks, so not
        theirs. The notes page takes lines of text only."""
        return not tile_edit.is_tile(block) and not block.blockFormat().headingLevel()

    def files_here(self, block) -> bool:
        """Whether a line's words can link to a file (release 5.324, decision 1599): a heading's can too."""
        return not tile_edit.is_tile(block)

    def line_kind(self, block) -> str:
        """What a line is, for the margin's marks: the notes page says more."""
        return "text"

    def link_key_applies(self) -> bool:
        """Whether Ctrl+K is the link's key here: words selected, or the caret on a link, in a box that can be typed in.
        Otherwise it's the window's, the command palette's."""
        if self.isReadOnly():
            return False
        c = self.textCursor()
        if c.hasSelection():
            return bool(text_links.words_of(self.document(), c.selectionStart(), c.selectionEnd()))
        return text_links.run_at(self.document(), c.position(), edges=False) is not None

    def _link_key(self, event) -> bool:
        return (event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and QKeySequence(event.keyCombination()).toString() == "Ctrl+K" and self.link_key_applies())

    def edit_link(self) -> None:
        """Ctrl+K (decision 1112): the link box, for the selected words or the link the caret is on. OK makes them a
        link to the address, Remove link takes the link off; one step of Ctrl+Z either way."""
        from docrepo.ui import link_box

        c = self.textCursor()
        doc = self.document()
        if c.hasSelection():
            start, end = c.selectionStart(), c.selectionEnd()
            run = text_links.run_at(doc, start)
            run = run if run is not None and run[1] > start else None
        else:
            run = text_links.run_at(doc, c.position(), edges=False)
            if run is None:
                return
            start, end = run[0], run[1]
        if run is not None and markup.is_file(run[2]) and start >= run[0] and end <= run[1]:
            self._edit_file_link(run)
            return
        run = None if run is not None and markup.is_file(run[2]) else run
        answer = link_box.ask(self, text_links.words_of(doc, start, end), run[2] if run else "")
        if answer is None:
            return
        if not answer and run is not None and not c.hasSelection():
            start, end = run[0], run[1]
        text_links.apply(self, start, end, answer or None)
        self.setFocus()

    def _edit_file_link(self, run: tuple[int, int, str]) -> None:
        """Ctrl+K on a link to a file (release 5.324): its words changed, or the link taken off them. Which file it is
        doesn't change here, nor the file's own name and description."""
        from docrepo.ui import link_box

        doc, (start, end, target) = self.document(), run
        facts = self.file_facts(target) if self.file_facts is not None else None
        was = text_links.words_of(doc, start, end)
        words = link_box.ask_file(self, was, facts.name if facts is not None else "")
        if words is None:
            return
        if not words:
            text_links.apply(self, start, end, None)
        elif words != was:
            c = QTextCursor(doc)
            c.setPosition(start + 1)
            fmt = QTextCharFormat(c.charFormat())
            c.setPosition(start)
            c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(words, fmt)
        self.setFocus()

    def open_link_target(self, target: str) -> None:
        """Open a link the owner Ctrl+clicked (``text_links.open_target``), saying only what went wrong. A link to a file
        (release 5.324) is opened by the box's window (``open_file``)."""
        if markup.is_file(target):
            if self.open_file is not None:
                self.open_file(target)
            return
        text_links.open_target(target, lambda text, error: self.message.emit(text) if error else None, self)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """The new look's tick box over Qt's (a box with an X): an outline, or the accent with a white tick; and in a box
        that folds, a folded heading's count of lines, with its arrow in the strip beside the text."""
        super().paintEvent(event)
        if self.stock_headings is not None:
            self._paint_stock_hints(event.rect())
        if self.folds_here:
            self._paint_pills(event.rect())
            if self._gutter.isVisible():
                self._gutter.update()
        area = event.rect()
        layout = self.document().documentLayout()
        p = None
        b = self.cursorForPosition(QPoint(4, area.top())).block()
        if b.previous().isValid():
            b = b.previous()
        while b.isValid():
            if b.isVisible():
                if layout.blockBoundingRect(b).top() - self.verticalScrollBar().value() > area.bottom():
                    break
                listed = self.notes_words and b.textList() is not None  # bullets and guide lines (release 5.282)
                check = self.is_check(b)
                tile = self.takes_tiles and tile_edit.is_tile(b)
                if (listed or check) and not tile and b.textDirection() == Qt.LayoutDirection.RightToLeft:
                    listed = check = False  # a right-to-left line keeps Qt's own marks, on its words' side (5.282)
                if listed or check or tile:
                    if p is None:
                        p = QPainter(self.viewport())
                        p.setRenderHint(QPainter.RenderHint.Antialiasing)
                    if check:
                        self._paint_box(p, b)
                    elif tile:
                        self._paint_tiles(p, b)
                    elif listed:
                        self._paint_bullet(p, b)
                    if listed:
                        self._paint_guides(p, b)
            b = b.next()
        if self.bubbles is not None and self.bubbles.block() is not None:  # the caret's tile's pills (release 5.248)
            if p is None:
                p = QPainter(self.viewport())
            self.bubbles.paint(p)
        if p is not None:
            p.end()
        if self.file_marks is not None:
            self.file_marks.paint(event.rect())

    def _paint_box(self, p: QPainter, b) -> None:
        """A checklist line's box over Qt's (release 5.282, decision 1313: 14 px, 4 px corners): the accent with its white
        tick, or a 1 px edge in ``control``; a ticked line's words struck through in paint (``_paint_strike``)."""
        r = self.cursorRect(QTextCursor(b))
        # Qt's own box is covered with the page's white: the notes page's box is transparent, so its palette's would show it.
        p.fillRect(QRectF(r.left() - MARK_ROOM, r.top(), MARK_ROOM - 1, r.height()), QColor(tokens.colour("content")))
        side = CHECK_BOX
        box = QRectF(r.left() - CHECK_GAP - side, r.center().y() - side / 2 + 0.5, side, side)
        if b.blockFormat().marker() == MARKER.Checked:
            self._paint_strike(p, b)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tokens.colour("accent")))
            p.drawRoundedRect(box, tokens.RADIUS_CHECK, tokens.RADIUS_CHECK)
            tick = QPainterPath()  # board E's tick, in a 14 px box
            tick.moveTo(box.left() + 3.5, box.top() + 7.2)
            tick.lineTo(box.left() + 6.0, box.top() + 9.6)
            tick.lineTo(box.left() + 10.6, box.top() + 4.6)
            pen = QPen(QColor(tokens.colour("on_accent")), 1.7)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            drawing = getattr(self, "_tick_drawing", None)
            if drawing is not None and drawing[0] == b.blockNumber() and drawing[1] < 1.0:  # drawn in from its left (5.195)
                p.save()
                p.setClipRect(QRectF(box.left(), box.top() - 2, box.width() * drawing[1], box.height() + 4))
                p.drawPath(tick)
                p.restore()
            else:
                p.drawPath(tick)
        else:
            p.setPen(QPen(QColor(tokens.colour("control")), 1))
            p.setBrush(QColor(tokens.colour("content")))
            p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), tokens.RADIUS_CHECK, tokens.RADIUS_CHECK)

    def _block_rect(self, b) -> QRectF:
        """A line's rectangle on the viewport, as the page is scrolled."""
        return self.document().documentLayout().blockBoundingRect(b).translated(-self.horizontalScrollBar().value(),
                                                                                -self.verticalScrollBar().value())

    def _paint_strike(self, p: QPainter, b) -> None:
        """A ticked line's words struck through (release 5.282, decision 1313): a 1 px line in ``stroke_strong`` over each of
        its laid-out lines, painted, so nothing is saved as struck."""
        layout = b.layout()
        rect = self._block_rect(b)
        fm = QFontMetricsF(self.font())
        p.save()
        p.setPen(QPen(QColor(tokens.colour("stroke_strong")), 1))
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            if line.naturalTextWidth() <= 0:
                continue
            y = round(rect.top() + line.y() + line.ascent() - fm.strikeOutPos()) + 0.5
            x = rect.left() + line.x()
            p.drawLine(QPointF(x, y), QPointF(x + line.naturalTextWidth(), y))
        p.restore()

    def strike_lines(self, b) -> list[tuple[float, float, float]]:
        """Where ``_paint_strike`` draws a ticked line's strokes: (y, left, right) for each laid-out line with words."""
        layout, rect, fm = b.layout(), self._block_rect(b), QFontMetricsF(self.font())
        return [(round(rect.top() + line.y() + line.ascent() - fm.strikeOutPos()) + 0.5, rect.left() + line.x(),
                 rect.left() + line.x() + line.naturalTextWidth())
                for line in (layout.lineAt(i) for i in range(layout.lineCount())) if line.naturalTextWidth() > 0]

    def bullet_centre(self, b) -> QPointF:
        """Where a list item's bullet is drawn: 12 px left of its words, its foot 3 px over the first line's baseline."""
        r = self.cursorRect(QTextCursor(b))
        line = b.layout().lineAt(0)
        return QPointF(r.left() - BULLET_GAP - BULLET / 2, r.top() + line.ascent() - BULLET_LIFT - BULLET / 2)

    def _paint_bullet(self, p: QPainter, b) -> None:
        """A list item's mark over Qt's (release 5.282, decision 1313): a 5 px disc at odd levels and a ring at even ones,
        in ``text3``; a numbered list's number in ``text2``. Qt's own is covered with the page's white, as a box is."""
        lst = b.textList()
        r = self.cursorRect(QTextCursor(b))
        style = lst.format().style()
        if style in NUMBERED:
            words = lst.itemText(b)
            fm = QFontMetricsF(self.font())
            space = fm.horizontalAdvance(" ")
            room = max(MARK_ROOM, fm.horizontalAdvance(words) + space + 2)
            p.fillRect(QRectF(r.left() - room, r.top(), room - 1, r.height()), QColor(tokens.colour("content")))
            p.save()
            p.setFont(self.font())
            p.setPen(QColor(tokens.colour("text2")))
            p.drawText(QPointF(r.left() - space - fm.horizontalAdvance(words), r.top() + b.layout().lineAt(0).ascent()), words)
            p.restore()
            return
        p.fillRect(QRectF(r.left() - MARK_ROOM, r.top(), MARK_ROOM - 1, r.height()), QColor(tokens.colour("content")))
        c, half = self.bullet_centre(b), BULLET / 2
        p.save()
        if lst.format().indent() % 2:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tokens.colour("text3")))
            p.drawEllipse(c, half, half)
        else:
            p.setPen(QPen(QColor(tokens.colour("text3")), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, half - 0.5, half - 0.5)
        p.restore()

    def guide_lines(self, b) -> list[tuple[float, float, float]]:
        """The guide lines beside the list item ``b`` (release 5.282, decision 1313), as (x, top, bottom) on the viewport: one
        under the mark of each item it's nested in, through it, down to the last item nested there; and one from under its
        own mark down to the next line, when items are nested under it."""
        level = b.textList().format().indent()
        nxt = b.next()
        deeper = nxt.textList().format().indent() if nxt.isValid() and nxt.isVisible() and nxt.textList() is not None else 0
        if level < 2 and deeper <= level:
            return []
        r = self.cursorRect(QTextCursor(b))
        rect = self._block_rect(b)
        layout = b.layout()
        last = layout.lineAt(layout.lineCount() - 1)
        words_end = rect.top() + last.y() + last.height()
        next_top = self._block_rect(nxt).top() if deeper else words_end
        out = []
        for k in range(1, level + 1):
            x = round(r.left() - (level - k) * INDENT - BULLET_GAP - BULLET / 2) + 0.5
            if k == level:
                if deeper <= level:
                    continue
                top = self.bullet_centre(b).y() + BULLET / 2 + 3  # from under its own mark
            else:
                top = rect.top()
            out.append((x, top, next_top if deeper > k else words_end))
        return out

    def _paint_guides(self, p: QPainter, b) -> None:
        lines = self.guide_lines(b)
        if not lines:
            return
        p.save()
        p.setPen(QPen(QColor(tokens.colour("stroke_strong")), 1))
        for x, top, bottom in lines:
            p.drawLine(QPointF(x, top), QPointF(x, bottom))
        p.restore()

    # ---- moving about (mods log round 3, M0055) ----
    def to_paragraph(self, step: int, select: bool = False) -> None:
        """Ctrl+Up and Ctrl+Down, as in Word and OneNote: to the start of this paragraph, or the one above when already
        there; or to the start of the next one (the end of the text after the last). With Shift, it selects as it goes."""
        cursor = self.textCursor()
        mode = QTextCursor.MoveMode.KeepAnchor if select else QTextCursor.MoveMode.MoveAnchor
        if step < 0:
            if cursor.positionInBlock() == 0:
                cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock, mode)
            else:
                cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, mode)
        elif not cursor.movePosition(QTextCursor.MoveOperation.NextBlock, mode):
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, mode)
        self.setTextCursor(cursor)

    @staticmethod
    def _level(block) -> int:
        """A line's list level: a tile's is its depth plus one, as it's kept (release 5.245)."""
        if tile_edit.is_tile(block):
            return tile_edit.depth_of(block) + 1
        lst = block.textList()
        return lst.format().indent() if lst is not None else 0

    def _unit(self, first: int, last: int) -> tuple[int, int]:
        """Lines ``first`` to ``last``, with the list items under the last of them (a block, as DocRepo reads it), or a
        folded heading's section with it."""
        doc = self.document()
        end = doc.findBlockByNumber(last)
        if self.counted_level(end) and end.userState() == FOLDED:
            return first, self.section_end(end).blockNumber()
        level = self._level(doc.findBlockByNumber(first))
        b = end.next()
        while b.isValid() and self._level(b) > level:
            last, b = b.blockNumber(), b.next()
        return first, last

    def move_lines(self, step: int) -> None:
        """Alt+Shift+Up and Alt+Shift+Down, as in OneNote: move the line (or the selected lines), with the list items
        under it, above the line before it or below the one after it, keeping its formatting. One Ctrl+Z puts it back."""
        doc, cursor = self.document(), self.textCursor()
        start, end = sorted((cursor.selectionStart(), cursor.selectionEnd()))
        first, last_block = doc.findBlock(start).blockNumber(), doc.findBlock(end)
        last = last_block.blockNumber()
        if cursor.hasSelection() and end == last_block.position() and last > first:
            last -= 1  # a selection ending at a line's start leaves that line where it is
        first, last = self._unit(first, last)
        count = doc.blockCount()
        if step < 0:
            if first == 0:
                return
            j = first - 1
            while j > 0 and not doc.findBlockByNumber(j).isVisible():  # a folded section above goes past with its heading
                j -= 1
            while j > 0 and self._level(doc.findBlockByNumber(j)) > self._level(doc.findBlockByNumber(first)):
                j -= 1
            other = (j, first - 1)
        else:
            if last >= count - 1:
                return
            other = self._unit(last + 1, last + 1)
        text, formatted = document_markup(doc)
        lines = text.split("\n") if formatted else [doc.findBlockByNumber(n).text() for n in range(count)]
        if len(lines) != count:
            return
        if step < 0:
            order = [*range(other[0]), *range(first, last + 1), *range(other[0], other[1] + 1), *range(last + 1, count)]
        else:
            order = [*range(first), *range(other[0], other[1] + 1), *range(first, last + 1), *range(other[1] + 1, count)]
        new, new_first = [lines[n] for n in order], order.index(first)
        folded = {n for n in range(count) if doc.findBlockByNumber(n).userState() == FOLDED}
        offset, column = cursor.blockNumber() - first, cursor.positionInBlock()
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        edit.select(QTextCursor.SelectionType.Document)
        edit.removeSelectedText()
        edit.setBlockFormat(QTextBlockFormat())
        edit.setCharFormat(QTextCharFormat())
        if formatted:
            edit.insertHtml(markup.to_html("\n".join(new)))
        else:
            edit.insertText("\n".join(new))
        edit.endEditBlock()
        edit.joinPreviousEditBlock()  # the lines' look is part of the move's one step of Undo
        if formatted:
            self.style_headings()
        self.style_spacing()  # release 5.282 (decision 1312)
        edit.endEditBlock()
        if folded:  # each folded heading stays folded where it went
            for i, n in enumerate(order):
                doc.findBlockByNumber(i).setUserState(FOLDED if n in folded else -1)
            self.refold()
        if self.takes_tiles:  # its tiles, from their item lines again (release 5.245)
            self.tiles_from_lists()
        block = doc.findBlockByNumber(min(doc.blockCount() - 1, new_first + offset))
        here = QTextCursor(block)
        here.setPosition(block.position() + min(column, block.length() - 1))
        self.setTextCursor(here)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._link_key(event):  # Ctrl+K on words or a link (release 5.257); elsewhere the window's palette
            self.edit_link()
            return
        if event.text() and event.text().isprintable() and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                                                                    | Qt.KeyboardModifier.AltModifier):
            text_links.before_typing(self)  # what's typed at a link's end isn't part of it (release 5.257)
        action = self._key_action(event)
        if action:
            action()
            self.formatting.emit()
            return
        cursor = self.textCursor()
        block = cursor.block()
        key = event.key()
        if self.folds_here and key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right) \
                and not event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self._quiet_fold = True  # a folded section is passed over, not opened
            try:
                super().keyPressEvent(event)
            finally:
                self._quiet_fold = False
            self._skip_hidden(1 if key in (Qt.Key.Key_Down, Qt.Key.Key_Right) else -1,
                              bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) \
                and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier) \
                and block_indent.move(self, -1 if key == Qt.Key.Key_Backtab or event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1):
            self.formatting.emit()  # the selection's list items and tiles, together (release 5.329, decision 1617)
            return
        if self.takes_tiles and tile_edit.is_tile(block):
            # A tile's Enter, Tab and Backspace (decision 1085); the rest is typing its name, with no list or checklist
            # started by "- " or "[] " in it. An @ or a ** opens its Who or ⋯ bubble instead (release 5.248, decision 1088).
            if self.bubbles is not None and self.bubbles.typed(event):
                return
            if not tile_edit.key(self, event):
                QTextEdit.keyPressEvent(self, event)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and block.blockFormat().headingLevel() and cursor.atBlockEnd() \
                and not cursor.hasSelection():
            # Enter at a heading's end starts a line of text under it (release 5.28); a folded heading opens first.
            if block.userState() == FOLDED:
                block.setUserState(-1)
                if self.folds_here:
                    self.refold()
            cursor.beginEditBlock()
            cursor.insertBlock(self.fresh_block(), QTextCharFormat())
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            self.setCurrentCharFormat(QTextCharFormat())
            return
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and block.textList() is not None:
            self.indent_item(-1 if key == Qt.Key.Key_Backtab or event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() and block.textList() is not None and not block.text():
            self._indent_line(-1)  # Enter on an empty item: up a level, or out of the list
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.is_check(block):
            super().keyPressEvent(event)
            nb = self.textCursor().block()
            if self.is_check(nb):  # the next checklist line starts unticked
                self._set_tick(nb, False)
            return
        if key == Qt.Key.Key_Backspace and block.textList() is not None and cursor.positionInBlock() == 0 and not cursor.hasSelection():
            self._unlist(cursor)
            return
        if key == Qt.Key.Key_Space and block.textList() is None and not event.modifiers() & ~Qt.KeyboardModifier.ShiftModifier:
            before = block.text()[: cursor.positionInBlock()]
            if before in ("[]", "[ ]") and self._checkable(block):  # "[] " or "[ ] " at a line's start starts a checklist
                c = QTextCursor(block)
                c.beginEditBlock()
                c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, len(before))
                c.removeSelectedText()
                self._make_check(block)
                c.endEditBlock()
                self.formatting.emit()
                return
            if before in ("-", "*") or re.fullmatch(r"\d+\.", before):  # "- " or "1. " starting a line starts a list
                c = QTextCursor(block)
                c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, len(before))
                c.removeSelectedText()
                self.toggle_list(before not in ("-", "*"))
                return
        super().keyPressEvent(event)

    # ---- copying (release 5.249, the design workspace's docs/mods/notes-tasks-plan.md, release J: decision 1113) ----
    #: Something to tell the owner, for the window's message line: a paste's pictures it didn't keep (release 5.249). The
    #: notes page's own ``message`` (release 5.25) is the same signal, and the browse window shows it.
    message = Signal(str)
    #: The box's last copy: its token on the clipboard (``MARKUP_MIME``) and its markup, which a paste of it puts back.
    _copied: tuple[str, str] | None = None
    _copies = 0

    def createMimeDataFromSelection(self):  # noqa: N802 - Qt's name
        """A copy: the selection's plain text as Qt gives it, and HTML written from its lines for Word and Outlook
        (``copy_html``, decision 1113), never Qt's own, which carried the theme's colours and DocRepo's own addresses. Its
        markup is kept with a token that's this box's alone, so pasting it here puts back what was copied, its tiles,
        checklists and headings too."""
        from PySide6.QtCore import QByteArray

        lines = self.selection_lines()
        # Qt's own data, made in C++, its formats put in place (``text`` reads them): a QMimeData made in Python is Python's
        # own object, still the clipboard's as the app closes, after Python has gone, and the app crashed (``ui/clip.py``).
        mime = super().createMimeDataFromSelection()
        if text_pictures.OBJECT in mime.text():  # a picture or a file line in the text (release 5.255) isn't a character
            mime.setText(mime.text().replace(text_pictures.OBJECT, ""))
        for kind in mime.formats():  # Qt's own HTML, Markdown and OpenDocument, its colours and addresses DocRepo's
            if kind != "text/plain":
                mime.removeFormat(kind)
        mime.setHtml(self.copy_html(lines))
        self._copies += 1
        token = f"{id(self)}:{self._copies}"
        self._copied = (token, "\n".join(lines))
        mime.setData(MARKUP_MIME, QByteArray(token.encode()))
        return mime

    def copy_html(self, lines: list[str]) -> str:
        """The HTML a copy of ``lines`` (the box's markup) puts on the clipboard (``clip_html.page_html``)."""
        from docrepo import clip_html

        # No details=: Task details are the notes page's switch (release 5.248), so a tile here is its circle and name.
        return clip_html.page_html(clip_html.from_markup(lines))

    def selection_lines(self) -> list[str]:
        """The selection as the box's lines (release 5.249): each line's, the first and last cut to the selection, and a
        selection inside one line as its words alone. Nothing selected, none."""
        c = self.textCursor()
        if not c.hasSelection():
            return []
        doc = self.document()
        start, end = c.selectionStart(), c.selectionEnd()
        first, last = doc.findBlock(start), doc.findBlock(end)
        if first == last and (start > first.position() or end < first.position() + first.length() - 1):
            return [self._words_line(first, start, end)]
        if last != first and end == last.position():  # whole lines: the line the selection ends at the start of isn't in it
            last = last.previous()
        if first != last and first.length() > 1 and start == first.position() + first.length() - 1:
            first = first.next()  # nor the line it starts at the end of
        out: list[str] = []
        seen: set[int] = set()
        b = first
        while b.isValid():
            out += self._clip_block(b, start, end, seen)
            if b == last:
                break
            b = b.next()
        return out

    def _clip_block(self, block, start: int, end: int, seen: set[int]) -> list[str]:
        """A copied line's markup, cut to the selection (``seen``: the tables already written, on the notes page)."""
        line, _ = block_markup(block, span=(start, end))
        if block.textList() is None and not block.blockFormat().headingLevel():
            line = markup.escape_heading(line)
        return [line]

    def _words_line(self, block, start: int, end: int) -> str:
        """Part of one line, copied: its words as a line of text."""
        if block.blockFormat().headingLevel():
            return markup.escape_heading(markup.escape_line_start(heading_as_words(block, start, end)))
        return markup.escape_heading(markup.escape_line_start(words_between(block, start, end)))

    # ---- pasting ----
    def _own_copy(self, source) -> str | None:
        """The markup of this box's own last copy, when that's what's pasted; else None."""
        if self._copied is None:
            return None
        token = bytes(source.data(MARKUP_MIME)).decode(errors="ignore")
        return self._copied[1] if token and token == self._copied[0] else None

    #: Ctrl+Shift+V or Paste words is pasting (release 5.255, decision 1109): the clipboard's words alone, never a picture.
    _words_only = False

    def paste_words(self) -> None:
        """Ctrl+Shift+V, and the right-click menu's Paste words (release 5.255, the design workspace's notes plan, release
        G: decision 1109): what's on the clipboard, pasted as words, with no picture, from any program."""
        if self.isReadOnly():
            return
        from PySide6.QtGui import QGuiApplication

        source = QGuiApplication.clipboard().mimeData()
        if source is not None:
            self.insert_words(source)
            self.ensureCursorVisible()

    def insert_words(self, source) -> None:
        """A paste of ``source``'s words alone: through the paste a box always makes, with its pictures left out."""
        self._words_only = True
        try:
            self.insertFromMimeData(source)
        finally:
            self._words_only = False

    def takes_drawing(self, source) -> bool:
        """Whether a paste is a drawing this box takes as its picture (release 5.255, decision 1109): a shape copied from
        PowerPoint or Visio, its HTML saying so, with its picture beside it. Word's, Outlook's and Excel's copies often
        carry a picture beside their HTML too, and paste as their words: the HTML alone decides."""
        from docrepo import paste

        return (self.takes_pictures and not self._words_only and source.hasImage() and source.hasHtml()
                and paste.is_drawing(source.html()))

    def createStandardContextMenu(self, position=None):  # noqa: N802 - Qt's name
        """The usual right-click menu, with Paste words (Ctrl+Shift+V, release 5.255) after Paste."""
        menu = super().createStandardContextMenu() if position is None else super().createStandardContextMenu(position)
        if not self.isReadOnly():
            paste_action = next((a for a in menu.actions() if a.objectName() == "edit-paste"), None)
            words = QAction("Paste words\tCtrl+Shift+V", menu)
            words.setObjectName("edit-paste-words")
            words.setEnabled(self.canPaste())
            words.triggered.connect(lambda _=False: self.paste_words())
            actions = menu.actions()
            after = actions[actions.index(paste_action) + 1] if paste_action in actions and actions.index(paste_action) + 1 < len(actions) else None
            if after is None:
                menu.addAction(words)
            else:
                menu.insertAction(after, words)
        return menu

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """The usual menu, with Paste words (release 5.255). Kept, so tests can reach it."""
        self._menu = self.createStandardContextMenu(event.pos())
        self._menu.popup(event.globalPos())

    def insertFromMimeData(self, source) -> None:  # noqa: N802 - Qt's name
        """Pasted text keeps bold, italic, underline, strikethrough, highlights and lists, and nothing else (no fonts,
        sizes or colours). Since release 5.249 (decision 1114) a box that takes headings keeps a heading at level 1 or 2,
        and a deeper one comes in as bold words leading its line (1095); Word's and Outlook's lists, which aren't real
        lists in their HTML, are made real ones first (``paste.mso_lists_to_html``), so their marks are kept too. The box's
        own copy comes back as it was copied.

        Since release 5.255 (the design workspace's notes plan, release G), in a box that takes pictures: a drawing from
        PowerPoint or Visio comes in as its picture (``takes_drawing``, decision 1109), and each picture among pasted
        words that's a file there to read (Word and Outlook put a copy's pictures in temporary files) comes in where it
        sat (1114), each to ``image_pasted`` in turn. The message says how many pictures among the words weren't kept.
        ``insert_words`` (Ctrl+Shift+V) takes no picture."""
        from docrepo import diagnose, paste

        if source.hasImage() and not source.text().strip():  # a picture alone: the box's window keeps it
            if self.takes_pictures and not self._words_only:
                self.image_pasted.emit(source.imageData())
            return
        own = self._own_copy(source)
        if own is not None:
            diagnose.note_drag("paste", list(source.formats()), 0, 0, "its own copy")
            self._insert_pasted(text_pictures.keep_held(self, own), own=True)
            return
        if self.takes_drawing(source):
            diagnose.note_drag("paste", list(source.formats()), 0, 0, "a drawing, as its picture")
            self.image_pasted.emit(source.imageData())
            return
        if source.hasHtml():
            raw = source.html()
            lists = paste.has_mso_list(raw)
            doc = QTextDocument()
            doc.setHtml(paste.mso_lists_to_html(raw) if lists else raw)
            text_links.keep_links(doc)  # release 5.257: links stay links, Safe Links unwrapped (5.66 spelled them out)
            found = text_pictures.take_files(doc) if self.takes_pictures and not self._words_only else []
            text, _ = document_markup(doc, headings=self.takes_headings, deepest=2)
            diagnose.note_drag("paste", list(source.formats()), 0, 0,
                               "formatted text, from its HTML" + (", with Word's or Outlook's lists" if lists else "")
                               + (f", {len(found)} of its pictures in place" if found else ""))
            self._insert_with_pictures(text.strip("\n"), found)
            if not self._words_only:
                self.say_pictures_left(max(0, paste.pictures_in(raw) - len(found)))
        elif source.hasText():
            diagnose.note_drag("paste", list(source.formats()), 0, 0, "text")
            text_links.before_typing(self)  # at a link's end, the words aren't part of it (release 5.257)
            self.insertPlainText(paste.bullets_to_dashes(source.text()))
        else:
            super().insertFromMimeData(source)

    def _insert_with_pictures(self, text: str, pictures: list) -> None:
        """Pasted markup with the pictures ``text_pictures.take_files`` found among its words: the words before each, then
        the picture, to ``image_pasted`` for the box's window to put at the caret, then on; one step of Ctrl+Z."""
        if not pictures:
            self._insert_pasted(text)
            return
        c = self.textCursor()
        c.beginEditBlock()
        chunk: list[str] = []
        after_picture = False

        def flush() -> None:
            nonlocal after_picture
            words = "\n".join(chunk).strip("\n")
            chunk.clear()
            if words:
                spare = self._after_picture() if after_picture else None
                self._insert_pasted(words)
                if spare is not None:
                    self._drop_spare(spare)
                after_picture = False

        for line in text.split("\n"):
            n = text_pictures.mark_of(line)
            if n is None or n >= len(pictures):
                chunk.append(line)
                continue
            flush()
            self.image_pasted.emit(pictures[n])
            after_picture = True
        flush()
        c.endEditBlock()

    def _after_picture(self) -> int | None:
        """After a picture a paste brought in, the words that follow go on a new line of text: on a notes page, after the
        empty line under the picture for what it shows, where the caret was left. Returns that empty line's number, which
        the words may leave behind them (``_drop_spare``), or None when the caret's line has words."""
        c = self.textCursor()
        b = c.block()
        if b.text().strip():
            return None
        if b.textList() is not None:
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            c.insertBlock(self.fresh_block(), QTextCharFormat())
            self.setTextCursor(c)
        return self.textCursor().blockNumber()

    def _drop_spare(self, n: int) -> None:
        """The empty line ``n`` a picture left for the words after it, when they came in as lines of their own below it (a
        list does): it goes."""
        b = self.document().findBlockByNumber(n)
        if not b.isValid() or b.text() or b.textList() is not None or b == self.textCursor().block() or not b.next().isValid():
            return
        c = QTextCursor(b)
        c.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
        keep_block, keep_char = b.next().blockFormat(), b.next().charFormat()
        lst = b.next().textList()
        c.removeSelectedText()
        c.setBlockFormat(keep_block)
        c.setBlockCharFormat(keep_char)
        if lst is not None and c.block().textList() is None:
            lst.add(c.block())

    def insert_markup(self, text: str) -> None:
        """Put markup in at the cursor: one plain line goes into the line, anything more as its own lines; a picture or
        a file line (release 5.255) on a line of its own."""
        cursor = self.textCursor()
        p = markup.placed_of(text) if "\n" not in text else None
        if p is not None and p.key:
            text_pictures.insert(self, p.kind, p.key)
            return
        start = cursor.selectionStart()
        if "\n" not in text and not markup.LIST_LINE.match(text):
            cursor.insertHtml(f'<span style="white-space:pre-wrap">{markup.inline_html(text)}</span>')
        else:
            cursor.insertHtml(markup.to_html(text))
        if "<a href=" in text:  # a path link's icon (release 5.257); the cursor moves on past what it puts in
            text_links.dress(self.document(), start, cursor.position())
        self.setTextCursor(cursor)

    def _insert_pasted(self, text: str, own: bool = False) -> None:
        """Pasted markup in at the caret, as one step of Ctrl+Z (release 5.249): a heading as a heading, given its look,
        unless it leads the paste into a line that has words, where it comes in as bold words, as Qt would put its words
        in that line all the same. ``own``: the box's own copy, whose tiles to make come back as tiles."""
        c = self.textCursor()
        doc = self.document()
        start, end = c.selectionStart(), c.selectionEnd()
        here, there = doc.findBlock(start), doc.findBlock(end)
        left = here.text()[:start - here.position()] + there.text()[end - there.position():]
        head, sep, rest = text.partition("\n")
        h = markup.heading_of(head)
        if h and left.strip():
            text = markup.marks_text([(markup.escape_inline(words), frozenset({"b", *([markup.LINK + t] if t else [])}), None)
                                      for words, t in markup.heading_segments(head.partition(" ")[2])]) + sep + rest
        c.beginEditBlock()
        first = here.blockNumber()
        if markup.heading_of(text) and "\n" not in text:  # one heading: a line of its own, not words in the line
            cursor = self.textCursor()
            cursor.insertHtml(markup.to_html(text))
            self.setTextCursor(cursor)
        else:
            self.insert_markup(text)
        self._style_pasted(first, self.textCursor().blockNumber())
        if own and self.takes_tiles:  # a tile to make comes back from its item line (release 5.245)
            self.tiles_from_lists()
        c.endEditBlock()

    def _style_pasted(self, first: int, last: int) -> None:
        """The look of the lines a paste put in, ``first`` to ``last`` by number: a heading's size and weight, and every
        line's spacing (release 5.282)."""
        doc = self.document()
        for n in range(first, last + 1):
            b = doc.findBlockByNumber(n)
            if b.isValid() and b.blockFormat().headingLevel():
                self.style_heading(b)
            elif b.isValid():
                self.space_block(b)

    def say_pictures_left(self, count: int) -> None:
        """Say how many pictures a paste of words left out (release 5.249, decision 1114): each one's kept when it's
        copied on its own. Since release 5.255 (release G) a box that takes pictures brings in those it can read where
        they sat, so this says only the rest: a picture file that isn't there any more, or one on a web page, which
        DocRepo never fetches, or any picture in a box that takes none."""
        if count == 1:
            self.message.emit("The picture among the pasted words wasn't kept: copy it on its own to paste it.")
        elif count > 1:
            self.message.emit(f"{count} pictures among the pasted words weren't kept: copy each on its own to paste it.")


def format_states(e: RichEdit) -> dict[str, bool]:
    """Which formatting the caret is in, by the format bar's buttons' keys: the format bar's and the bar over the words
    selected's (release 5.282) states."""
    lst = e.textCursor().currentList()
    states = {"b": e.fontWeight() >= QFont.Weight.DemiBold.value, "i": e.fontItalic(), "u": e.fontUnderline(),
              "s": e.currentCharFormat().fontStrikeOut(), "mark": e.current_highlight() is not None,
              "ul": lst is not None and lst.format().style() not in NUMBERED and not e.is_check(e.textCursor().block()),
              "ol": lst is not None and lst.format().style() in NUMBERED, "check": e.is_check(e.textCursor().block())}
    if e.takes_headings:
        level = e.counted_level(e.textCursor().block())
        states["heading"] = bool(level)
        states["b"] = states["b"] and not level  # a heading's own weight isn't bold
    return states


class FormatBar(QWidget):
    """The buttons above a RichEdit, each with its key in its tooltip. Since release 5.282 (decision 1314) the notes' windows
    show it only with Show the format bar on (``set_fixed``); the bar over the words selected takes its place."""

    #: Whether it shows at all: the template editor's always does; the capture window's and the Notes head row's only with
    #: Show the format bar (``selection_bar.fixed_bars``).
    fixed = True
    _frame: QWidget | None = None

    def __init__(self, edit: RichEdit, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("formatBar")
        self.edit = edit
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.buttons: dict[str, QToolButton] = {}
        for key, text, tip, action, checkable in (
                ("b", "B", "Bold (Ctrl+B)", edit.toggle_bold, True), ("i", "I", "Italic (Ctrl+I)", edit.toggle_italic, True),
                ("u", "U", "Underline (Ctrl+U)", edit.toggle_underline, True), ("s", "S", "Strikethrough (Ctrl+-)", edit.toggle_strike, True),
                ("mark", "Highlight", "Highlight (Ctrl+Alt+H): yellow, or the arrow for green and pink", edit.toggle_highlight, True),
                ("ul", "• List", "Bulleted list (Ctrl+.), or type “- ”. Tab and Shift+Tab change the level; Alt+Shift+Up and "
                                 "Alt+Shift+Down move a line.", lambda: edit.toggle_list(False), True),
                ("ol", "1. List", "Numbered list (Ctrl+/), or type “1. ”", lambda: edit.toggle_list(True), True),
                ("check", "☐ Checklist", "Checklist (Ctrl+1), or type “[] ” at a line's start; a click on a box ticks it",
                 edit.toggle_checklist, True)):
            b = QToolButton(text=text)
            if key in ICONS:  # icons for the highlight and the lists, their names in the tooltip
                b.setText("")
                b.setIcon(icon(ICONS[key]))
                b.setAccessibleName(tip.split(" (")[0])
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the cursor stays in the text
            b.clicked.connect(lambda _=False, a=action: (a(), self.sync()))
            f = b.font()
            if key == "b":
                f.setBold(True)
            elif key == "i":
                f.setItalic(True)
            elif key == "u":
                f.setUnderline(True)
            elif key == "s":
                f.setStrikeOut(True)
            b.setFont(f)
            lay.addWidget(b)
            self.buttons[key] = b
        menu = QMenu(self)
        for name in markup.HIGHLIGHTS:
            menu.addAction(name.capitalize(), lambda n=name: (edit.set_highlight(n), self.sync()))
        menu.addAction("No highlight", lambda: (edit.set_highlight(None), self.sync()))
        self.buttons["mark"].setMenu(menu)
        self.buttons["mark"].setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        if edit.takes_headings:  # headings (release 5.28): a menu of the three levels and Text
            b = QToolButton(text="H")
            f = b.font()
            f.setBold(True)
            b.setFont(f)
            b.setToolTip("Heading (Ctrl+Alt+1 for a topic, 2 for a subtopic; Ctrl+Alt+0 for text). A heading folds what's under it.")
            b.setAccessibleName("Heading")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            heading_menu = QMenu(self)
            for level, name in ((1, "Heading 1"), (2, "Heading 2"), (0, "Text")):  # level 3 retired (release 5.260, decision 1095)
                heading_menu.addAction(f"{name}\tCtrl+Alt+{level}", lambda n=level: (edit.set_heading(n), self.sync()))
            b.setMenu(heading_menu)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            lay.insertWidget(0, b)
            self.buttons["heading"] = b
        lay.addStretch()
        edit.formatting.connect(self.sync)
        self.sync()

    def show_on_use(self, frame: QWidget) -> None:
        """The new look (mods log round 3, M0055): the buttons show only while the box has the cursor or the mouse is over
        ``frame``, the box's outline. The bar keeps its room, so the text never moves."""
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self._frame = frame
        self._shown_timer = QTimer(self)
        self._shown_timer.setSingleShot(True)
        self._shown_timer.setInterval(0)
        self._shown_timer.timeout.connect(self._sync_shown)
        frame.installEventFilter(self)
        self.edit.installEventFilter(self)
        self._sync_shown()

    def set_fixed(self, on: bool) -> None:
        """Show the format bar, on or off (release 5.282): off, it's hidden and keeps no room, so the text moves up."""
        self.fixed = on
        if self._frame is not None:
            policy = self.sizePolicy()
            policy.setRetainSizeWhenHidden(on)
            self.setSizePolicy(policy)
            self._sync_shown()

    def _sync_shown(self) -> None:
        menu_open = any(b.menu() is not None and b.menu().isVisible() for b in self.buttons.values())
        self.setVisible(self.fixed and (self.edit.hasFocus() or self._frame.underMouse() or menu_open))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.Enter, QEvent.Type.Leave):
            self._shown_timer.start()
        return False

    def sync(self) -> None:
        """Show which formatting the cursor is in."""
        for key, on in format_states(self.edit).items():
            if key in self.buttons:
                self.buttons[key].setChecked(bool(on))
