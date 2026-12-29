"""Tab and Shift+Tab on a selection (release 5.329, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``,
decisions 1617 and 1618): every list item it holds moves a level in or out together, in the capture window's text and on
the notes page (``RichEdit``), Alt+Shift+Right and Alt+Shift+Left the same.

- **An item** is a list line (a bullet, a number, a checklist line, a picture or file in a list) or a tile. Plain lines,
  headings and blanks in the selection stay as they are; a table's cells are never part of it, nor lines the quiet notes
  page leaves out. A line the selection only touches, at its very start or its very end, is left out, as a copy leaves it
  (``RichEdit.selection_lines``).
- **Whole or not at all**: an item already at the first level keeps Shift+Tab from moving any, and a tile that can't go
  deeper (``tile_edit.deepest_under``, the items above it taken as moved, folded ones too) keeps Tab from it.
- **Lists**: a level's lines are a QTextList of their own, which is what numbers them. A line moved joins the list its new
  place belongs to, of its own kind, and the lines after it that then follow on from it, or no longer do, are numbered so.
  Numbers stay numbers and bullets bullets, whatever they move beside.

A selection inside one line isn't a block: Tab there is the line's own (``RichEdit.indent_item``, ``tile_edit.key``).
"""
from __future__ import annotations

from PySide6.QtGui import QTextCursor, QTextListFormat

from docrepo.ui import tile_edit

NUMBERED = (QTextListFormat.Style.ListDecimal, QTextListFormat.Style.ListLowerAlpha, QTextListFormat.Style.ListUpperAlpha,
            QTextListFormat.Style.ListLowerRoman, QTextListFormat.Style.ListUpperRoman)


def _is_item(block) -> bool:
    return (tile_edit.is_tile(block) or block.textList() is not None) and QTextCursor(block).currentTable() is None


def _left_out(edit):
    """What says a line is one the quiet notes page leaves out; none is, in a box that has no such page."""
    return getattr(edit, "hidden_here", lambda _block: False)


def _level(block) -> int:
    """An item's level, 1 the first: a tile's is its depth plus one."""
    return tile_edit.list_depth(block) + 1


def _numbered(lst) -> bool:
    return lst.format().style() in NUMBERED


def _lines(edit) -> tuple[list, bool]:
    """The items a selection of several lines moves, and whether it holds any item at all: one it only touches
    counts for that, so Tab doesn't move it, or type over the selection. No items for a selection inside one line."""
    c, doc = edit.textCursor(), edit.document()
    first, last = doc.findBlock(c.selectionStart()), doc.findBlock(c.selectionEnd())
    if not c.hasSelection() or first == last:
        return [], False
    hidden = _left_out(edit)

    def counts(b) -> bool:
        return _is_item(b) and not hidden(b)

    touched = counts(first) or counts(last)
    if c.selectionEnd() == last.position():
        last = last.previous()
    if first != last and first.length() > 1 and c.selectionStart() == first.position() + first.length() - 1:
        first = first.next()
    out, b = [], first
    while b.isValid() and b.blockNumber() <= last.blockNumber():
        if counts(b):
            out.append(b)
        b = b.next()
    if out and out[-1] == last:  # what's folded away under the last one goes with it
        b, level = last.next(), _level(last)
        while b.isValid() and not b.isVisible() and counts(b) and _level(b) > level:
            out.append(b)
            b = b.next()
    return out, touched or bool(out)


def takes(edit) -> bool:
    """Whether Tab and Shift+Tab are the block's: the selection is of several lines, a list item or a tile among them."""
    return _lines(edit)[1]


def move(edit, step: int) -> bool:
    """The selection's items a level in (``step`` 1) or out (-1), or none of them, as one step of Undo. The selection stays.
    Says whether the key was the block's, moved or not."""
    items, taken = _lines(edit)
    if not items:
        return taken
    levels = {b.blockNumber(): _level(b) + step for b in items}
    if not _allowed(edit, items, levels, step):
        return True
    doc = QTextCursor(edit.document())
    doc.beginEditBlock()
    try:
        _apply(edit, items, levels, step)
    finally:
        doc.endEditBlock()
    edit.viewport().update()
    return True


def _allowed(edit, items: list, levels: dict[int, int], step: int) -> bool:
    if step < 0:
        return min(levels.values()) >= 1

    def depth(b) -> int:
        return levels.get(b.blockNumber(), _level(b)) - 1

    hidden = _left_out(edit)
    return all(depth(b) <= tile_edit.deepest_under(b, depth, hidden) for b in items if tile_edit.is_tile(b))


def _apply(edit, items: list, levels: dict[int, int], step: int) -> None:
    formats = {}
    for b in items:
        if tile_edit.is_tile(b):
            tile_edit.set_depth(b, levels[b.blockNumber()] - 1)
        else:
            formats[b.blockNumber()] = QTextListFormat(b.textList().format())
    for b in items:
        if b.blockNumber() in formats:
            edit.leave_list(b)
    done = -1  # each run of items on consecutive lines once, from its first line, so its lists are known
    for b in items:
        if b.blockNumber() <= done:
            continue
        top = b
        while top.previous().isValid() and (_is_item(top.previous()) or top.previous().blockNumber() in levels):
            top = top.previous()
        done = _relist(top, levels, formats, step)


def _relist(b, levels: dict[int, int], formats: dict[int, QTextListFormat], step: int) -> int:
    """Put a run's moved lines (``formats``, out of any list) in the lists of their new places, from ``b``, its first line,
    down. A line that wasn't moved changes list only where a moved one now comes between it and its list, or no longer
    does between two. Returns the run's last line's number."""
    open_: dict[int, tuple] = {}  # each level's list a line there would carry on, and whether its last line was moved
    cut: set[int] = set()         # the levels a moved line ended, with nothing at them since
    left: set[int] = set()        # the levels a line has moved in from, with nothing at them since
    seen: set[int] = set()        # the lists met so far
    n = b.blockNumber()
    while b.isValid() and (_is_item(b) or b.blockNumber() in levels):
        n = b.blockNumber()
        level, moved = levels.get(n) or _level(b), n in levels
        deeper = {k for k in open_ if k > level}
        cut = cut | deeper if moved else {k for k in cut if k <= level}
        for k in deeper:
            del open_[k]
        left = {k for k in left if k <= level} | ({level - 1} if moved and step > 0 else set())
        if tile_edit.is_tile(b):  # a tile is in no list: lines at its own level start afresh after it
            open_.pop(level, None)
            left.discard(level)
            cut = cut | {level} if moved else cut - {level}
            b = b.next()
            continue
        here, last_moved = open_.get(level, (None, False))
        if n in formats:
            fmt = formats[n]
            if here is None or _numbered(here) != (fmt.style() in NUMBERED):
                here = _list_below(b, level, fmt.style() in NUMBERED, levels, formats, seen)
            if here is not None:
                here.add(b)
            else:
                fmt.setIndent(level)
                here = QTextCursor(b).createList(fmt)
        else:
            own = b.textList()
            alike = here is not None and _numbered(here) == _numbered(own)
            parted = level in cut if here is None else last_moved and not alike
            if alike and (last_moved or level in left) and here.objectIndex() != own.objectIndex():
                for x in _from(own, b):  # it follows on from a moved line now, or from the line above those that moved in
                    here.add(x)
            elif parted and own.objectIndex() in seen:  # a moved line parts it from its list
                rest = _from(own, b)
                here = QTextCursor(b).createList(QTextListFormat(own.format()))
                for x in rest[1:]:
                    here.add(x)
            else:
                here = own
        open_[level] = (here, moved)
        cut.discard(level)
        left.discard(level)
        seen.add(here.objectIndex())
        b = b.next()
    return n


def _from(lst, block) -> list:
    """A list's lines from ``block`` on, in order."""
    return [x for x in (lst.item(i) for i in range(lst.count())) if x.position() >= block.position()]


def _list_below(b, level: int, numbered: bool, levels: dict[int, int], formats: dict[int, QTextListFormat],
                seen: set[int]):
    """The list a line at ``level`` starts again above: that of the next line there that wasn't moved, with only deeper
    lines or moved ones of its kind there between; None when there's none, or it's one from further up the run."""
    x = b.next()
    while x.isValid() and (_is_item(x) or x.blockNumber() in levels):
        at = levels.get(x.blockNumber()) or _level(x)
        if at < level or (at == level and tile_edit.is_tile(x)):
            return None
        if at == level and x.blockNumber() in formats:
            if (formats[x.blockNumber()].style() in NUMBERED) != numbered:
                return None
        elif at == level:
            lst = x.textList()
            return lst if _numbered(lst) == numbered and lst.objectIndex() not in seen else None
        x = x.next()
    return None
