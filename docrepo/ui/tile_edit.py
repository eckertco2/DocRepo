"""Tiles you type (release 5.245, the design workspace's ``docs/mods/notes-tasks-plan.md``, release A: decisions 1083 to
1087, 1090's collapsed form, 1100 and 1101), in the notes editor and the capture window's content text (``RichEdit``).

A **tile** is a task drawn on a line, where it can be typed: its state's circle, then its name. It's **to make** until its
task exists, and its circle is dashed till then.

- **Ctrl+T** (decision 1084) makes the line a tile to make: an empty line an empty tile with the caret in its name, a line
  of text its words, a list item its words at its level, and each line of a selection one each. Ctrl+T again on a tile to
  make takes it back to words.
- **Typing a list** (decision 1085): Enter at a tile's end makes the next tile; Enter on an empty tile turns it back into a
  plain line, as Enter on an empty bullet ends a list; Tab and Shift+Tab nest and unnest it, and a tile under a tile is its
  subtask.
- **What's kept** (decision 1083): a tile to make is an item line, ``- **task, Book the crane`` (its stars escaped in the
  markup, ``notes_page.tile_line``), its list level its depth plus one, so the capture window's Save reads it as an item
  (``items.read``), a tile under it as its subtask; a made tile is a task line, ``[Book the crane](task:T000231)``, a list
  item from depth 1 (``notes_page.task_line``). No new markup.
- **Made** (decision 1086): in the capture window at Save, as items always were; on a notes page by its save timer, at the
  first save after the caret has left the tile (``pending`` and ``NotesEdit.save_now``), never while it's in it. A tile
  the page read as it opened is made only once the caret has been in it: ``TOUCHED``, so an item line an older capture left
  unmade doesn't become a task by itself.
- **A made tile is edited in place** (decision 1087): a click puts the caret in its name; rewording it renames the task
  when the caret leaves the line (``NotesEdit.tile_renamed``); Backspace on an empty name takes the line off the page and
  leaves the task (``NotesEdit.tile_removed``).

A tile is a block of the document with ``TILE`` (``TO_MAKE`` or its task's ID) and ``DEPTH`` among its format's
properties, not a list item: its name starts ``ROOM`` px in from its depth's indent, where its circle is drawn.

Release 5.248 (release B, decisions 1088 to 1091) gives a tile its fields: Who, Due and ⋯'s picks as pills after its name
while the caret is on it (``docrepo.ui.tile_bubbles``). A tile to make keeps them in ``FIELDS`` (``tile_fields.Fields``),
written round its name on its item line (``line_of``) and read back off it (``from_lists``, and the notes page as it opens);
a made tile's are its task's. Task details (decision 1091) says a tile's people and Due at its line's end
(``details_text``).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat

from docrepo import markup, notes_page, tile_fields
from docrepo.tile_fields import Fields
from docrepo.ui import text_links, tokens

#: A tile block's properties: what it is (``TO_MAKE``, or its task's ID once made), its depth (0 at the left) and, for a
#: made tile, its page line as the page kept it, written back as it was until the tile is renamed or moved in or out.
TILE = QTextFormat.Property.UserProperty.value + 21
DEPTH = QTextFormat.Property.UserProperty.value + 22
STORED = QTextFormat.Property.UserProperty.value + 23
#: A made tile's name as it was drawn (its task's title): typed otherwise, the tile is renamed as the caret leaves it.
SHOWN = QTextFormat.Property.UserProperty.value + 24
#: A tile to make's fields (release 5.248, decision 1088), as ``tile_fields.Fields.dumps`` keeps them.
FIELDS = QTextFormat.Property.UserProperty.value + 25
TO_MAKE = "make"
#: A tile to make's block state once it's been typed, made here or entered by the caret: the page makes only these.
TOUCHED = 2
#: The room before a tile's name, for its circle: as wide as a list's level, and a little.
ROOM = 24
#: A list level's indent (``rich_edit.INDENT``).
INDENT = 20
#: The deepest a tile nests.
DEEPEST = 6
#: The state circle's size (``ui.task_tile.STATE``).
CIRCLE = 16
#: What a tile to make's circle says.
TO_MAKE_TIP = "To make: its task is made once the caret leaves it (at Save, in the capture window)"
#: The words a line can start with that say it's a task, taken off when it's made a tile (``items``' ``**task,``).
OPERATORS = ("**task, ", "**task,", "**t, ", "**t,")
#: A list item that's a kept tile to make, as Qt reads the box's markup back (``from_lists``): its words start so.
KEPT = "**task, "


# ---- what a block is ----
def is_tile(block) -> bool:
    return block.isValid() and block.blockFormat().hasProperty(TILE)


def task_of(block) -> str:
    """A made tile's task, or "" (a tile to make, or no tile)."""
    value = block.blockFormat().property(TILE) if block.isValid() else None
    return value if isinstance(value, str) and value != TO_MAKE else ""


def to_make(block) -> bool:
    return is_tile(block) and not task_of(block)


def depth_of(block) -> int:
    value = block.blockFormat().property(DEPTH)
    return value if isinstance(value, int) else 0


def stored_of(block) -> str | None:
    value = block.blockFormat().property(STORED)
    return value if isinstance(value, str) and value else None


def shown_of(block) -> str | None:
    value = block.blockFormat().property(SHOWN)
    return value if isinstance(value, str) else None


def touched(block) -> bool:
    return block.userState() == TOUCHED


def name_of(block) -> str:
    """A tile's name, in words."""
    return " ".join(block.text().replace("\ufffc", "").split())


def fields_of(block) -> Fields:
    """A tile to make's fields (release 5.248); none for a made tile, whose fields are its task's."""
    value = block.blockFormat().property(FIELDS) if block.isValid() else None
    return Fields.loads(value) if isinstance(value, str) and value else Fields()


def set_fields(block, fields: Fields) -> None:
    """A tile to make's fields made ``fields``: one step of its box's undo, saved as typing is."""
    f = QTextBlockFormat(block.blockFormat())
    if fields:
        f.setProperty(FIELDS, fields.dumps())
    else:
        f.clearProperty(FIELDS)
    QTextCursor(block).setBlockFormat(f)


# ---- making and unmaking ----
def tile_format(base: QTextBlockFormat, value: str, depth: int, stored: str | None = None, shown: str | None = None,
                room: int = ROOM) -> QTextBlockFormat:
    """``base`` as a tile's block: ``value`` (``TO_MAKE`` or a task's ID), at ``depth``, its name ``room`` px in from its
    depth's indent (a made tile's kind mark takes a little more)."""
    f = QTextBlockFormat(base)
    f.setProperty(TILE, value)
    f.setProperty(DEPTH, max(0, min(DEEPEST, depth)))
    if value != TO_MAKE:  # a made tile's fields are its task's (release 5.248)
        f.clearProperty(FIELDS)
    for prop, v in ((STORED, stored), (SHOWN, shown)):
        if v is not None:
            f.setProperty(prop, v)
        else:
            f.clearProperty(prop)
    f.setHeadingLevel(0)
    f.setMarker(QTextBlockFormat.MarkerType.NoMarker)
    f.setIndent(0)
    f.setTextIndent(0)
    f.setLeftMargin(max(0, min(DEEPEST, depth)) * INDENT + room)
    return f


def room_of(block) -> int:
    """The room before a tile's name, for its circle (and a made tile's kind mark)."""
    return max(ROOM, round(block.blockFormat().leftMargin()) - depth_of(block) * INDENT)


def _leave_list(block) -> None:
    lst = block.textList()
    if lst is None:
        return
    lst.remove(block)
    bf = block.blockFormat()
    bf.setIndent(0)
    QTextCursor(block).setBlockFormat(bf)


def set_tile(block, value: str = TO_MAKE, depth: int = 0, stored: str | None = None, shown: str | None = None,
             touch: bool = True) -> None:
    """Make ``block`` a tile: out of any list, its words kept. ``touch``: a tile to make the page makes at its next save."""
    _leave_list(block)
    QTextCursor(block).setBlockFormat(tile_format(block.blockFormat(), value, depth, stored, shown))
    block.setUserState(TOUCHED if touch and value == TO_MAKE else -1)


def clear_tile(block) -> None:
    """``block`` a line of words again, at the left."""
    f = QTextBlockFormat(block.blockFormat())
    for prop in (TILE, DEPTH, STORED, SHOWN, FIELDS):
        f.clearProperty(prop)
    f.setLeftMargin(0)
    f.setRightMargin(0)
    QTextCursor(block).setBlockFormat(f)
    block.setUserState(-1)


def set_depth(block, depth: int) -> None:
    f = block.blockFormat()
    QTextCursor(block).setBlockFormat(tile_format(f, f.property(TILE), depth, stored_of(block), shown_of(block), room_of(block)))


def _drop_operator(block) -> None:
    """A line that starts with ``**task,`` loses it: the tile says it's a task."""
    text = block.text()
    for op in OPERATORS:
        if text.startswith(op):
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, len(op))
            c.removeSelectedText()
            return


def list_depth(block) -> int:
    """The tile depth a line's place stands for: a list item's level less one, a tile's own depth, else 0."""
    if is_tile(block):
        return depth_of(block)
    lst = block.textList()
    return max(0, lst.format().indent() - 1) if lst is not None else 0


def ctrl_t(edit, can: Callable[[object], bool]) -> bool:
    """Ctrl+T (decision 1084): the line, or each line of the selection, a tile to make; on a tile to make alone, words again.
    ``can`` says whether a line can be one (not a heading, a caption or a table's cell). Says whether anything changed."""
    doc, c = edit.document(), edit.textCursor()
    start, end = sorted((c.selectionStart(), c.selectionEnd()))
    first, last = doc.findBlock(start), doc.findBlock(end)
    if c.hasSelection() and end == last.position() and last != first:
        last = last.previous()  # a selection ending at a line's start leaves that line be
    blocks = [first]
    while blocks[-1] != last and blocks[-1].next().isValid():
        blocks.append(blocks[-1].next())
    one = len(blocks) == 1
    edit_c = QTextCursor(doc)
    edit_c.beginEditBlock()
    changed = False
    try:
        if one and to_make(first):  # again: words again
            clear_tile(first)
            return True
        for b in blocks:
            if is_tile(b) or not can(b) or (not one and not b.text().strip()):
                continue
            depth = list_depth(b)
            _drop_operator(b)
            set_tile(b, TO_MAKE, depth)
            changed = True
    finally:
        edit_c.endEditBlock()
    return changed


def new_tile_after(edit, block, carry: bool = False):
    """A new tile to make after ``block``, at its depth, the caret in it. ``carry``: the words after the caret go with it,
    as Enter splits a line."""
    depth = depth_of(block)
    c = edit.textCursor()
    if not carry:
        c.clearSelection()
        c.setPosition(block.position() + block.length() - 1)
    c.beginEditBlock()
    base = edit.fresh_block() if hasattr(edit, "fresh_block") else QTextBlockFormat()  # a line's spacing (release 5.282)
    c.insertBlock(tile_format(base, TO_MAKE, depth), QTextCharFormat())
    c.endEditBlock()
    c.block().setUserState(TOUCHED)
    edit.setTextCursor(c)
    edit.setCurrentCharFormat(QTextCharFormat())
    return c.block()


def deeper(block, level: int) -> bool:
    """Whether a line is a list item or a tile nested deeper than ``level`` (1 the first): a list carries on past it."""
    return (is_tile(block) or block.textList() is not None) and list_depth(block) + 1 > level


def deepest_under(block, depth: Callable[[object], int] | None = None, passed: Callable[[object], bool] | None = None) -> int:
    """How deep a tile here may go: one deeper than the tile or list item above it, and not at all under a line of words.
    ``depth``: how deep a line counts as (``list_depth``), where some are about to move, and ``passed``: the lines
    above it that don't count, any out of sight unless given (release 5.329: a folded line is still the one above)."""
    passed = passed or (lambda b: not b.isVisible())
    prev = block.previous()
    while prev.isValid() and passed(prev):
        prev = prev.previous()
    return min(DEEPEST, (depth or list_depth)(prev) + 1) if prev.isValid() and (is_tile(prev) or prev.textList() is not None) else 0


def key(edit, event) -> bool:
    """A key in a tile (decision 1085): Enter, Tab and Shift+Tab, Backspace at its start, Delete at its end. Says whether
    it took the key. Tab on a selection of several lines isn't its own: they move together (``block_indent``, release 5.329)."""
    c = edit.textCursor()
    b = c.block()
    if not is_tile(b):
        return False
    k, mods = event.key(), event.modifiers()
    held = mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
    made = bool(task_of(b))
    if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not held:
        if c.hasSelection() and c.selectionStart() >= b.position() and c.selectionEnd() <= b.position() + b.length() - 1:
            c.removeSelectedText()
        elif c.hasSelection():
            return False
        if not name_of(b):
            if made:
                remove = getattr(edit, "remove_tile", None)
                if remove is not None:
                    remove(b)
                return True
            clear_tile(b)  # Enter on an empty tile: a plain line, as on an empty bullet
            edit.viewport().update()
            return True
        new = new_tile_after(edit, b, carry=not made and not c.atBlockEnd())
        restyle = getattr(edit, "style_tile", None)
        if restyle is not None:
            restyle(new)
        return True
    if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and not held:
        step = -1 if k == Qt.Key.Key_Backtab or mods & Qt.KeyboardModifier.ShiftModifier else 1
        want = depth_of(b) + step
        if step > 0:
            want = min(want, deepest_under(b))
        if 0 <= want != depth_of(b):
            set_depth(b, want)
        edit.viewport().update()
        return True
    if k == Qt.Key.Key_Backspace and not held and not c.hasSelection() and c.positionInBlock() == 0:
        if made:
            if not name_of(b):
                remove = getattr(edit, "remove_tile", None)
                if remove is not None:
                    remove(b)
            return True  # a made tile's name never joins the line above
        clear_tile(b)  # a tile to make: its words again, as Backspace at a bullet's start ends it
        edit.viewport().update()
        return True
    if k == Qt.Key.Key_Delete and not held and not c.hasSelection() and c.atBlockEnd():
        nxt = b.next()
        return made or (nxt.isValid() and is_tile(nxt))  # a tile's name never takes in the line below it
    return False


# ---- what's kept ----
def words_markup(block) -> str:
    """A tile's name as markup, its bold, italic and so on kept."""
    segments = []
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid():
            text = frag.text().replace("\ufffc", "").replace("\u2028", " ").replace("\xa0", " ")
            if text:
                segments.append((text, frag.charFormat()))
        it += 1
    from docrepo.ui.rich_edit import _marks

    out = [(markup.escape_inline(text), *_marks(fmt)) for text, fmt in segments]
    return markup.marks_text(out).strip()


def renamed(block) -> str:
    """A made tile's name, when it's been typed otherwise than its task's title as drawn (decision 1087); else ""."""
    shown, name = shown_of(block), name_of(block)
    return name if task_of(block) and shown is not None and name and name != shown else ""


def line_of(block) -> str:
    """A tile as its box keeps it (decision 1083): a tile to make as an item line, a made one as its task line. A made
    tile's line is the one the page read (``STORED``) while its name and depth are as they were: its words, written as
    they were, may say more than the title the tile draws. Renamed, its line has its new name."""
    task = task_of(block)
    depth = depth_of(block)
    if not task:  # its fields round its name, as its item line's operators (release 5.248)
        return notes_page.tile_line(tile_fields.line_words(words_markup(block), fields_of(block)), depth)
    stored, name = stored_of(block), renamed(block) or ""
    words = name or (notes_page.read_line(stored).text if stored else name_of(block))
    if stored and not name and notes_page.tile_depth(notes_page.read_line(stored).level) == depth:
        return stored
    return notes_page.task_line(words or task, task, notes_page.tile_level(depth))


def from_lists(edit) -> int:
    """A box's list items that are item lines of tasks (``- **task, …``, as Qt reads a kept tile to make) made tiles to make
    again, at their level, as they were typed, their fields off their line and kept on the tile (release 5.248). How many."""
    n = 0
    b = edit.document().begin()
    while b.isValid():
        nxt = b.next()
        if b.textList() is not None and not is_tile(b) and b.text().startswith(KEPT) and b.text()[len(KEPT):].strip():
            depth = max(0, b.textList().format().indent() - 1)
            _drop_operator(b)
            fields = take_fields(edit, b)
            set_tile(b, TO_MAKE, depth, touch=False)
            if fields:
                set_fields(b, fields)
            n += 1
        b = nxt
    return n


def take_fields(edit, block) -> Fields:
    """A line's fields as ``line_words`` writes them round its name (release 5.248), taken off it, its name's look kept."""
    text = block.text()
    s = tile_fields.split(text, escaped=False, today=today_of(edit), person=person_finder(edit))
    if not s.fields:
        return Fields()
    c = QTextCursor(block)
    for start, end in ((s.end, len(text)), (0, s.start)):  # the end first, so the start's places hold
        if end > start:
            c.setPosition(block.position() + start)
            c.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
    return s.fields


def today_of(edit) -> date:
    """The day a box's words are read from: its window's (``tile_today``), else the computer's."""
    hook = getattr(edit, "tile_today", None)
    return hook() if callable(hook) else date.today()


def person_finder(edit) -> Callable[[str], str | None] | None:
    """A person's ID by name, from the box's names (``tile_names``), for an agenda read off a line; None without them."""
    names = names_of(edit)
    if names is None:
        return None
    return lambda name: next((pid for n, pid in names.person_names if n.lower() == name.strip().lower()), None)


def names_of(edit):
    """The box's people, tasks and labels (``items.Names``), from its window (``tile_names``), or None."""
    hook = getattr(edit, "tile_names", None)
    try:
        return hook() if callable(hook) else None
    except Exception:  # noqa: BLE001 - a window closing: the bubbles offer no names
        return None


# ---- the page's making (decision 1086) ----
@dataclass
class Pending:
    """A tile the page makes at this save: its block, its name, its parent (a made tile's task, the number of a tile
    before it in this save, or None for the page's home), its fields (release 5.248), and its name as markup when it links
    to a file (release 5.324), else ""."""

    block: object
    name: str
    parent: str | int | None
    fields: Fields = field(default_factory=Fields)
    linked: str = ""

    def given(self) -> tuple:
        """What ``edits.make_tiles`` takes for it: its fields and its markup only when it has them."""
        if self.linked:
            return self.name, self.parent, self.fields or None, self.linked
        return (self.name, self.parent, self.fields) if self.fields else (self.name, self.parent)


def pending(edit, caret=None) -> list[Pending]:
    """The tiles to make that this save makes, in the page's order: named, touched, and not ``caret``'s block (the one the
    caret is in). A tile under one that waits waits too, as its parent's task doesn't exist yet. A tile's parent is the
    nearest tile above it at a smaller depth with nothing between them but tiles, list items and their lines, as Save reads
    a list (``items.read``)."""
    out: list[Pending] = []
    stack: list[tuple[int, str | int | None]] = []  # (depth, the tile's task, its number in out, or None when it waits)
    b = edit.document().begin()
    while b.isValid():
        if is_tile(b):
            d = depth_of(b)
            while stack and stack[-1][0] >= d:
                stack.pop()
            parent = stack[-1][1] if stack else None
            waits = bool(stack) and parent is None
            task = task_of(b)
            if task:
                stack.append((d, task))
            elif not waits and name_of(b) and touched(b) and (caret is None or b != caret):
                words = words_markup(b)
                out.append(Pending(b, name_of(b), parent, fields_of(b), words if markup.has_file_links(words) else ""))
                stack.append((d, len(out) - 1))
            else:
                stack.append((d, None))
        elif b.textList() is not None:
            d = b.textList().format().indent() - 1
            while stack and stack[-1][0] >= d:
                stack.pop()
        else:  # a line of words, a heading or an empty line ends the list, as Save reads one
            stack = []
        b = b.next()
    return out


def mark_made(blocks: list, task_ids: list[str]) -> None:
    """Tiles to make made: each block now its task's tile, at its depth, its name as drawn."""
    for b, task_id in zip(blocks, task_ids, strict=False):
        if b.isValid() and to_make(b):
            QTextCursor(b).setBlockFormat(tile_format(b.blockFormat(), task_id, depth_of(b), None, name_of(b)))
            b.setUserState(-1)
            for start, end, _ in text_links.file_runs(b):  # its link is on its task's notes now (release 5.324)
                c = QTextCursor(b)
                c.setPosition(end)
                f = text_links.plain(c.charFormat())
                c.setPosition(start)
                c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                c.setCharFormat(f)


def untouch(blocks: list) -> None:
    """Tiles a save couldn't make: they wait until they're typed in again, so each save doesn't try once more."""
    for b in blocks:
        if b.isValid() and to_make(b):
            b.setUserState(-1)


# ---- drawing ----
def circle_rect(edit, block) -> QRectF:
    """Where a tile's circle goes, in the viewport: at the start of the room before its name, on its first line."""
    r = edit.cursorRect(QTextCursor(block))
    mid = r.center().y() + 1
    x = r.left() - room_of(block) + 3
    return QRectF(x, mid - CIRCLE / 2, CIRCLE, CIRCLE)


def paint_to_make(edit, p: QPainter, block) -> None:
    """A tile to make's circle, dashed (decision 1090)."""
    r = circle_rect(edit, block).adjusted(1.5, 1.5, -1.5, -1.5)
    pen = QPen(QColor(tokens.colour("text3")), 1.3)
    pen.setStyle(Qt.PenStyle.CustomDashLine)
    pen.setDashPattern([2.2, 1.8])
    p.save()
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(r)
    p.restore()


# ---- Task details (release 5.248, decision 1091) ----
def details_of(edit, block) -> tuple[str, bool]:
    """A tile's Task details, "Tom · Fri 11 Dec", and whether it's overdue: a tile to make's from its fields, a made tile's
    from its task (the box's ``tile_people_of``: its people, its Due and whether it's closed). "" when there's nothing."""
    today = today_of(edit)
    task = task_of(block)
    if not task:
        f = fields_of(block)
        return tile_fields.details(tile_fields.field_people(f), f.due, today) if f else ("", False)
    return task_details(edit, task, today)


def task_details(edit, task: str, today=None) -> tuple[str, bool]:
    """A made tile's Task details by its task: its people, its Due and whether it's overdue, through the box's
    ``tile_people_of``; ("", False) when there's no such task. ``details_of`` and release 5.249's copy share it."""
    hook = getattr(edit, "tile_people_of", None)
    if hook is None:
        return "", False
    try:
        people, due, closed = hook(task)
    except LookupError:
        return "", False
    return tile_fields.details(people, due, today_of(edit) if today is None else today, closed)


def details_text(edit, block) -> str:
    """A tile's Task details in words (decision 1091): its people's first names and its Due, "Tom · Fri 11 Dec"; "" when
    there's nothing to say. Release J's copy says the same."""
    return details_of(edit, block)[0]


def paint_details(edit, p: QPainter, block, inset: int = 0) -> None:
    """A tile's Task details at its line's end, in the third grey, overdue in the critical colour; after its name when the
    line's end is too near. ``inset``: the room kept at the line's end for its drawers' marks (release 5.259)."""
    text, overdue = details_of(edit, block)
    if not text:
        return
    from docrepo.ui import tokens as t

    font = t.ui_font(t.CAPTION, semibold=overdue)
    fm = QFontMetrics(font)
    end = QTextCursor(block)
    end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    er = edit.cursorRect(end)
    right = edit.viewport().width() - int(edit.document().documentMargin()) - 4 - inset
    w = fm.horizontalAdvance(text)
    x = max(er.right() + 14, right - w)
    if x >= right - 8:
        return
    if x + w > right:
        text = fm.elidedText(text, Qt.TextElideMode.ElideRight, right - x)
    p.save()
    p.setFont(font)
    p.setPen(QColor(t.colour("critical" if overdue else "text3")))
    p.drawText(QRect(x, er.top(), right - x, er.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
    p.restore()


def to_make_at(edit, pos: QPoint):
    """The tile to make whose circle is at ``pos``, or None."""
    b = edit.cursorForPosition(pos).block()
    if b.isValid() and b.isVisible() and to_make(b) and circle_rect(edit, b).adjusted(-2, -2, 2, 2).contains(pos.toPointF()):
        return b
    return None
