"""Pictures and files in the capture window's text (release 5.255, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release G, decision 1108).

A picture pasted in the capture window's text stays where it was put, among the words, at most ``PICTURE_WIDTH`` wide as
a notes page draws one; a file dropped on the text shows there as its kind's icon and its name, the icon its row has. Each
is on a line of its own, and that line is its markup (``markup.placed_line``): ``![<name>](capimg:<name>)`` for a
picture, ``[File: <key>](capfile:<key>)`` for a file, its key its name, or its name with a number when two dropped files
have one.

What's drawn is a resource of the text's document (``QTextDocument.addResource``), named by ``markup.placed_url``, so
every box showing the document draws it, the pinned window's too. The box keeps each as well, to give it back when Qt asks
for it again (``load``, from ``RichEdit.loadResource``). A picture is kept with its every pixel: its device pixel ratio
makes it ``PICTURE_WIDTH`` wide when it's wider, so a copy or a move of its line needs no size. The capture window keeps
the PNG Save writes (``CaptureWindow.in_text``); a box that doesn't take pictures puts none in.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextImageFormat

from docrepo import markup

#: The widest a picture is drawn in the text, as a notes page draws one (``notes_edit.PICTURE_WIDTH``).
PICTURE_WIDTH = 560
_IMAGE = int(QTextDocument.ResourceType.ImageResource.value)
#: The object replacement character: what a picture is in a block's text.
OBJECT = "\ufffc"


# ---- what each box keeps ----
def _kept(edit: Any) -> dict[tuple[str, str], QImage]:
    """The pictures and file lines a box put in its text, by (kind, key)."""
    kept = edit.__dict__.get("_placed_images")
    if kept is None:
        kept = edit.__dict__["_placed_images"] = {}
    return kept


def _keep(edit: Any, kind: str, key: str, image: QImage) -> None:
    _kept(edit)[(kind, key)] = image
    edit.document().addResource(_IMAGE, QUrl(markup.placed_url(kind, key)), image)


def forget(edit: Any) -> None:
    """The box was emptied (``RichEdit.clear``), its document's resources with it."""
    _kept(edit).clear()


def load(edit: Any, url: QUrl) -> QImage | None:
    """A picture or a file line the box put in its text, when Qt asks for it again; None for anything else."""
    found = markup.placed_key(url.toString())
    return _kept(edit).get(found) if found else None


def holds(edit: Any, kind: str, key: str) -> bool:
    """Whether the box's document can draw this picture or file line: one the box put in, or one put in its document by
    the box it shares it with."""
    if (kind, key) in _kept(edit):
        return True
    found = edit.document().resource(_IMAGE, QUrl(markup.placed_url(kind, key)))
    return isinstance(found, QImage) and not found.isNull()


# ---- drawing them ----
def sized(image: QImage) -> QImage:
    """A picture as the text draws it: at most ``PICTURE_WIDTH`` wide, every pixel kept (its device pixel ratio)."""
    out = QImage(image)
    out.setDevicePixelRatio(max(1.0, out.width() / PICTURE_WIDTH))
    return out


def file_line_image(name: str, path: str | None, font: QFont) -> QImage:
    """A file's line in the text, as a picture: its kind's icon in its kind's colour, as its row has it (release 5.114's
    decision 434), then its name, drawn at twice the size so it stays sharp."""
    from docrepo.file_rows import type_colour, type_icon
    from docrepo.overview import file_type
    from docrepo.ui import tokens
    from docrepo.ui.icons import tinted

    typed = file_type(name, path)
    metrics = QFontMetricsF(font)
    size, gap, pad, scale = 16.0, 6.0, 2.0, 2.0
    width = pad + size + gap + metrics.horizontalAdvance(name) + pad
    height = max(size + 6, metrics.height() + 6)
    image = QImage(int(width * scale) + 1, int(height * scale) + 1, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.drawPixmap(QRectF(pad, (height - size) / 2, size, size), tinted(type_icon(typed), tokens.colour(type_colour(typed)), int(size), scale),
                 QRectF(0, 0, size * scale, size * scale))
    p.setFont(font)
    p.setPen(QColor(tokens.colour("text")))
    p.drawText(QRectF(pad + size + gap, 0, width, height), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), name)
    p.end()
    return image


def put_picture(edit: Any, name: str, image: QImage) -> None:
    """A picture, by its name, into the box's document, ready for its line."""
    _keep(edit, "picture", name, sized(image))


def put_file(edit: Any, key: str, name: str, path: str | None) -> None:
    """A file's line, by its key, into the box's document: its icon and ``name``."""
    _keep(edit, "file", key, file_line_image(name, path, edit.font()))


# ---- lines ----
def image_format(kind: str, key: str, tip: str = "") -> QTextImageFormat:
    f = QTextImageFormat()
    f.setName(markup.placed_url(kind, key))
    f.setToolTip(tip or key)
    return f


def own_line(cursor: QTextCursor, spacing: QTextBlockFormat | None = None) -> bool:
    """Make the cursor's place an empty line of its own, of no list, heading or indent: the line before the cursor's
    words when it's at their start, the line after them at their end, and a line between them in the middle, the words
    after it moved to a line of their own. Its format is ``spacing`` (a line of text's in the notes' words, release
    5.282), else none. Returns whether words follow it on the next line. Inside the caller's edit block."""
    if cursor.hasSelection():
        cursor.removeSelectedText()
    rest = False
    if cursor.block().text().strip():
        if cursor.atBlockStart():
            cursor.insertBlock()
            cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock)
            rest = True
        elif cursor.atBlockEnd():
            cursor.insertBlock()
        else:
            cursor.insertBlock()  # the words after the caret go to the next line
            cursor.insertBlock()
            cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock)
            rest = True
    block = cursor.block()
    if block.textList() is not None:
        block.textList().remove(block)
    cursor.setBlockFormat(QTextBlockFormat(spacing) if spacing is not None else QTextBlockFormat())
    cursor.setBlockCharFormat(QTextCharFormat())
    return rest


def insert(edit: Any, kind: str, key: str, tip: str = "") -> None:
    """A picture or a file line in at the box's caret, on a line of its own (``own_line``), as one step of Undo; the caret
    after it, on a new empty line, or at the start of the words that followed it."""
    c = edit.textCursor()
    c.beginEditBlock()
    spacing = edit.fresh_block() if hasattr(edit, "fresh_block") else None  # the gap under the picture too (release 5.282)
    rest = own_line(c, spacing)
    c.insertImage(image_format(kind, key, tip))
    if rest:
        c.movePosition(QTextCursor.MoveOperation.NextBlock)
    else:  # a line of text after it, with the text's spacing (release 5.282)
        c.insertBlock(QTextBlockFormat(spacing) if spacing is not None else QTextBlockFormat(), QTextCharFormat())
    c.endEditBlock()
    edit.setTextCursor(c)


def placed_in(block) -> list[tuple[str, str]]:
    """The pictures and file lines in a block, each (kind, key), in order."""
    out = []
    if OBJECT not in block.text():
        return out
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid() and frag.charFormat().isImageFormat():
            found = markup.placed_key(frag.charFormat().toImageFormat().name())
            if found:
                out += [found] * frag.length()
        it += 1
    return out


def placed_lines(block) -> list[str]:
    """A block's pictures and file lines as markup, one line each."""
    return [markup.placed_line(kind, key) for kind, key in placed_in(block)]


def all_placed(doc: QTextDocument) -> list[tuple[str, str]]:
    """Every picture and file line in the text, each (kind, key), in order."""
    out = []
    block = doc.begin()
    while block.isValid():
        out += placed_in(block)
        block = block.next()
    return out


def remove(edit: Any, kind: str, key: str) -> bool:
    """Take a picture or a file line out of the text, and its line when that's left empty, as one step of Undo. Returns
    whether it was there."""
    doc = edit.document()
    name = markup.placed_url(kind, key)
    block = doc.begin()
    while block.isValid():
        if (kind, key) in placed_in(block):
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and frag.charFormat().isImageFormat() and frag.charFormat().toImageFormat().name() == name:
                    c = QTextCursor(doc)
                    c.beginEditBlock()
                    c.setPosition(frag.position())
                    c.setPosition(frag.position() + 1, QTextCursor.MoveMode.KeepAnchor)
                    c.removeSelectedText()
                    _drop_if_empty(c)
                    c.endEditBlock()
                    return True
                it += 1
        block = block.next()
    return False


def _drop_if_empty(c: QTextCursor) -> None:
    """The cursor's line goes when nothing's left on it, the lines round it as they were: with the line break before it,
    or for the first line the one after it, the next line keeping its own look."""
    block = c.block()
    if block.text().strip() or block.document().blockCount() < 2:
        return
    prev, nxt = block.previous(), block.next()
    if prev.isValid():
        c.setPosition(prev.position() + prev.length() - 1)
        c.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        c.removeSelectedText()
        return
    keep_block, keep_char = nxt.blockFormat(), nxt.charFormat()
    c.setPosition(block.position())
    c.setPosition(nxt.position(), QTextCursor.MoveMode.KeepAnchor)
    c.removeSelectedText()
    c.setBlockFormat(keep_block)
    c.setBlockCharFormat(keep_char)


def keep_held(edit: Any, text: str) -> str:
    """Pasted markup (the box's own copy) without the picture and file lines this box's document can't draw: a copy made
    before the window was emptied."""
    if "](cap" not in text:
        return text
    out = []
    for line in text.split("\n"):
        p = markup.placed_of(line)
        if p is None or not p.key or holds(edit, p.kind, p.key):
            out.append(line)
    return "\n".join(out)


# ---- pictures among pasted words (release 5.255, step 7: decision 1114's second half) ----
#: Where a picture among pasted words sat, as a line of its own while the words are read (``take_files``): a character of
#: Unicode's private use, the picture's number, and the character again.
_MARK = "\ue000"


def mark_of(line: str) -> int | None:
    """The number of the picture whose place a line of pasted markup marks, or None for any other line."""
    line = line.strip()
    if len(line) > 2 and line[0] == _MARK and line[-1] == _MARK and line[1:-1].isdigit():
        return int(line[1:-1])
    return None


def _read_picture(url: QUrl) -> QImage | None:
    """A picture among pasted words, from the file it names, when that's a file there to read; else None."""
    if not url.isLocalFile():
        return None  # a web page's: DocRepo never fetches one
    image = QImage(url.toLocalFile())
    return None if image.isNull() else image


def take_files(doc: QTextDocument) -> list[QImage]:
    """Each picture among pasted words (``doc``, the paste's HTML read) that's a file there to read, read, in order: Word
    and Outlook put a copy's pictures in temporary files, named by ``<img src="file:///…">``. Its place in ``doc`` becomes
    a line of its own holding its mark (``mark_of``), of no list or heading, so the words' markup says where it goes. A
    picture that can't be read is left as it was, which the markup leaves out."""
    spots: list[tuple[int, QImage]] = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid() and frag.charFormat().isImageFormat():
                image = _read_picture(QUrl(frag.charFormat().toImageFormat().name()))
                if image is not None:
                    spots += [(frag.position() + k, image) for k in range(frag.length())]
            it += 1
        block = block.next()
    for n in reversed(range(len(spots))):  # from the end, so each place is where it was found
        c = QTextCursor(doc)
        c.setPosition(spots[n][0])
        c.setPosition(spots[n][0] + 1, QTextCursor.MoveMode.KeepAnchor)
        c.removeSelectedText()
        if not c.atBlockStart():
            c.insertBlock()
        c.insertText(f"{_MARK}{n}{_MARK}", QTextCharFormat())
        if not c.atBlockEnd():
            c.insertBlock()  # the words after it go on a line of their own, without the space that was before them
            words = c.block().text()
            if k := len(words) - len(words.lstrip()):
                c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, k)
                c.removeSelectedText()
            c.movePosition(QTextCursor.MoveOperation.PreviousBlock)
        here = c.block()
        if here.textList() is not None:
            here.textList().remove(here)
        c.setBlockFormat(QTextBlockFormat())
    return [image for _, image in spots]


def refresh(edit: Any) -> None:
    """Lay the text out again: a picture Qt asked for before it was put in (a draft's, read after its words) is drawn."""
    doc = edit.document()
    doc.markContentsDirty(0, doc.characterCount())
