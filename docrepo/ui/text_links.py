"""Links shown as their words in the editors (release 5.257, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release I, decision 1112).

A link in the text is an anchor: its words in the link colour, its href DocRepo's own form of its address
(``markup.link_href``: ``openurl:`` for a web address, ``openpath:`` for a path), which ``markup.link_target`` reads back
and the markup keeps as ``<a href="…">``. Hovering underlines it and its tooltip gives its address; Ctrl+click opens it,
a web address through ``opener.start_link`` and a path through ``opener.start``'s allow-list, off the UI thread, or a
folder in File Explorer. Nothing here starts a program itself.

A path's link has its kind's icon before its words, as file rows draw it (``file_rows.type_icon``), by its extension:
the file isn't read. The icon is a picture in the text (``icon_format``), part of the link, and never saved: the markup
reads only words (``rich_edit._segments_of`` leaves out the object character). It's put in where a link is made: when a
page or a box's text is shown, at a paste, and by Ctrl+K (``dress``).
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat, QTextImageFormat
from PySide6.QtWidgets import QTextEdit

from docrepo import markup, opener
from docrepo.links import is_folder
from docrepo.ui import tokens

#: The scheme of a path link's icon, a resource of the text's document: ``linkicon:<kind>``.
ICON_SCHEME = "linkicon"
#: The object character a picture stands on in the text.
OBJECT = "￼"
#: The icon's size and the room after it, in pixels.
SIZE, GAP = 14.0, 4.0


# ---- reading ----
def target_of(fmt: QTextCharFormat) -> str:
    """The web address or path a character's format links to, or ""."""
    return markup.link_target(fmt.anchorHref()) if fmt.isAnchor() else ""


def is_icon(fmt: QTextFormat) -> bool:
    """Whether a character is a path link's icon."""
    return fmt.isImageFormat() and fmt.toImageFormat().name().startswith(ICON_SCHEME + ":")


def runs(block) -> list[tuple[int, int, str]]:
    """The links in a block, each (start, end, address): positions in its document, a run of characters with one href,
    its icon included."""
    out: list[list] = []
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid():
            fmt = frag.charFormat()
            href = fmt.anchorHref() if fmt.isAnchor() else ""
            target = markup.link_target(href) if href else ""
            start, end = frag.position(), frag.position() + frag.length()
            if target and out and out[-1][1] == start and out[-1][3] == href:
                out[-1][1] = end
            elif target:
                out.append([start, end, target, href])
        it += 1
    return [(s, e, t) for s, e, t, _ in out]


def run_at(doc: QTextDocument, pos: int, edges: bool = True) -> tuple[int, int, str] | None:
    """The link at ``pos``: the one whose character is there, else, with ``edges``, the one ending there. Without
    ``edges``, the caret is on a link only inside it, not at its start or its end."""
    found = [r for r in runs(doc.findBlock(pos)) if r[0] <= pos <= r[1]]
    if not edges:
        found = [r for r in found if r[0] < pos < r[1]]
    inside = [r for r in found if r[0] <= pos < r[1]]
    return (inside or found or [None])[0]


def link_under(edit: QTextEdit, point: QPoint) -> tuple[int, int, str] | None:
    """The link under the pointer, at ``point`` in the box's viewport."""
    href = edit.anchorAt(point)
    if not href or not markup.link_target(href):
        return None
    pos = edit.cursorForPosition(point).position()
    return next((r for r in runs(edit.document().findBlock(pos)) if r[0] <= pos <= r[1]
                 and markup.link_target(href) == r[2]), None)


def words_of(doc: QTextDocument, start: int, end: int) -> str:
    """The words between two positions, on one line, with no icon or picture."""
    c = QTextCursor(doc)
    c.setPosition(start)
    c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    return " ".join(c.selectedText().replace(OBJECT, "").replace(" ", " ").split())


def tip(target: str, facts=None) -> str:
    """A link's tooltip: its address, and what Ctrl+click does; for a link to a file (release 5.324), its name, from its
    ``facts`` (``file_notes.FileFacts``)."""
    if markup.is_file(target):
        if facts is None:
            return "The file this linked to isn't in DocRepo any more"
        if not facts.live:
            return f"{facts.name}, which was discarded"
        return f"Ctrl+click opens it: {facts.name}"
    if markup.is_web(target):
        return f"Ctrl+click opens it in your browser: {target}"
    if is_folder(target):
        return f"Ctrl+click opens it in File Explorer: {target}"
    return f"Ctrl+click opens it: {target}"


# ---- formats ----
def as_link(fmt: QTextCharFormat, target: str) -> QTextCharFormat:
    """``fmt`` made a link to ``target``, in the link colour. Its weight and size stay, a heading's too."""
    fmt.setAnchor(True)
    fmt.setAnchorHref(markup.link_href(target))
    fmt.setForeground(QColor(tokens.colour("accent")))
    fmt.setFontUnderline(False)
    return fmt


def plain(fmt: QTextCharFormat) -> QTextCharFormat:
    """A copy of ``fmt`` that's no link: no anchor, no link colour, and no icon."""
    f = QTextCharFormat(fmt)
    f.setAnchor(False)
    f.clearProperty(QTextFormat.Property.AnchorHref)
    f.clearProperty(QTextFormat.Property.AnchorName)
    f.clearForeground()
    if f.isImageFormat():
        f.setObjectType(0)
        f.clearProperty(QTextFormat.Property.ImageName)
        f.clearProperty(QTextFormat.Property.ImageWidth)
        f.clearProperty(QTextFormat.Property.ImageHeight)
    return f


def has_icon(target: str) -> bool:
    """Whether a link has its kind's icon before its words: a path's. A web link has none, nor one to a file DocRepo keeps
    (release 5.324), which reads as part of the sentence and is marked in the margin."""
    return bool(target) and not markup.is_web(target) and not markup.is_file(target)


def file_runs(block) -> list[tuple[int, int, str]]:
    """A block's links to files (release 5.324), as ``runs`` gives them."""
    return [r for r in runs(block) if markup.is_file(r[2])]


def any_files(doc: QTextDocument) -> bool:
    """Whether a text has, or had, a link to a file: a look at its formats, not at its lines."""
    return any(f.isCharFormat() and is_file_href(f.toCharFormat().anchorHref()) for f in doc.allFormats())


def is_file_href(href: str) -> bool:
    return href.startswith(tuple(f"{s}:" for s in markup.FILE_SCHEMES.values()))


def settle(edit) -> None:
    """Each link to a file that isn't there any more (discarded, or not DocRepo's) drawn as plain words (release 5.324,
    decision 1603), and one that is as a link; it stays a link in the text, so a file brought back is linked again."""
    doc = edit.document()
    if edit.file_facts is None or not any_files(doc):
        return
    c = QTextCursor(doc)
    b = doc.begin()
    while b.isValid():
        for s, e, target in file_runs(b):
            facts = edit.file_facts(target)
            live = facts is not None and facts.live
            c.setPosition(e)
            f = QTextCharFormat(c.charFormat())
            if live != (f.foreground().style() != Qt.BrushStyle.NoBrush):
                if live:
                    f = as_link(f, target)
                else:
                    f.clearForeground()
                c.setPosition(s)
                c.setPosition(e, QTextCursor.MoveMode.KeepAnchor)
                c.setCharFormat(f)
        b = b.next()


def kind_of(target: str) -> str:
    """A path's kind, as its file row has it, by its extension alone: the file isn't read."""
    from docrepo.overview import file_type

    return file_type(Path(target.rstrip("\\/")).name or target, target)


def icon_format(target: str, base: QTextCharFormat | None = None) -> QTextImageFormat:
    """A path link's icon: its kind's picture, part of the link."""
    f = QTextImageFormat(base) if base is not None else QTextImageFormat()
    f.setObjectType(QTextFormat.ObjectTypes.ImageObject.value)
    f.setName(f"{ICON_SCHEME}:{kind_of(target)}")
    f.setWidth(SIZE + GAP)
    f.setHeight(SIZE)
    f.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignMiddle)
    as_link(f, target)
    return f


def icon_image(url: QUrl) -> QImage | None:
    """The picture of a path link's icon, for ``RichEdit.loadResource``: its kind's icon in its kind's colour, then the
    room after it; None for any other resource."""
    if url.scheme() != ICON_SCHEME:
        return None
    from docrepo.file_rows import type_colour, type_icon
    from docrepo.ui.icons import tinted

    kind, scale = url.path() or "other", 2.0
    image = QImage(int((SIZE + GAP) * scale), int(SIZE * scale), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.drawPixmap(QRectF(0, 0, SIZE, SIZE), tinted(type_icon(kind), tokens.colour(type_colour(kind)), int(SIZE), scale),
                 QRectF(0, 0, SIZE * scale, SIZE * scale))
    p.end()
    return image


# ---- changing the text ----
def dress(doc: QTextDocument, start: int = 0, end: int | None = None) -> int:
    """Put each path link's icon before its words, between ``start`` and ``end``, and take an icon off a web link or off
    words that are no longer a link to a path. Returns how many it changed. One edit, joined to the one it follows."""
    end = doc.characterCount() if end is None else end
    first, last = doc.findBlock(max(0, start)), doc.findBlock(max(0, min(end, doc.characterCount() - 1)))
    changes: list[tuple[int, str]] = []  # (where, the path to give an icon there, or "" to take the one there off)
    b = first
    while b.isValid():
        changes += _changes_in(b)
        if b == last:
            break
        b = b.next()
    if not changes:
        return 0
    c = QTextCursor(doc)
    c.joinPreviousEditBlock()
    for at, target in sorted(changes, reverse=True):
        c.setPosition(at)
        if target:
            c.insertImage(icon_format(target, _format_at(doc, at)))
        else:
            c.setPosition(at + 1, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
    c.endEditBlock()
    return len(changes)


def _changes_in(block) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    pieces = []
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid():
            pieces.append((frag.position(), frag.length(), frag.charFormat()))
        it += 1
    for n, (pos, length, fmt) in enumerate(pieces):
        if not is_icon(fmt):
            continue
        # An icon stays only just before its own link's words, a path's; two together, the second stays.
        after = pieces[n + 1][2] if n + 1 < len(pieces) else None
        target = target_of(fmt)
        keep = has_icon(target) and after is not None and not is_icon(after) and target_of(after) == target
        out += [(pos + k, "") for k in range(length - 1 if keep else length)]
    for start, _end, target in runs(block):
        if not has_icon(target):
            continue
        fmt = next((f for p, _n, f in pieces if p == start), None)
        if fmt is not None and not is_icon(fmt):
            out.append((start, target))
    return out


def _format_at(doc: QTextDocument, pos: int) -> QTextCharFormat:
    """The format of the character at ``pos``."""
    c = QTextCursor(doc)
    c.setPosition(pos + 1 if pos + 1 < doc.characterCount() else pos)
    return c.charFormat()


def apply(edit, start: int, end: int, target: str | None) -> None:
    """Make the words between ``start`` and ``end`` a link to ``target``, or no link with None, in the lines that can
    hold one (``edit.links_here``), leaving pictures as they are; one step of Ctrl+Z. A link is made on the words alone,
    without spaces at either end."""
    doc = edit.document()
    if target:
        text = doc.toPlainText()
        while start < end and text[start:start + 1].isspace():
            start += 1
        while end > start and text[end - 1:end].isspace():
            end -= 1
    pieces: list[tuple[int, int, QTextCharFormat]] = []
    b = doc.findBlock(start)
    while b.isValid() and b.position() < end:
        if edit.links_here(b) or (edit.files_here(b) and (not target or markup.is_file(target))):  # 5.324: a heading's file
            it = b.begin()
            while not it.atEnd():
                frag = it.fragment()
                fmt = frag.charFormat()
                s, e = max(start, frag.position()), min(end, frag.position() + frag.length())
                if frag.isValid() and s < e and not fmt.isImageFormat():  # a picture, or a link's icon (``dress``)
                    pieces.append((s, e, as_link(QTextCharFormat(fmt), target) if target else plain(fmt)))
                it += 1
        b = b.next()
    c = QTextCursor(doc)
    c.beginEditBlock()
    for s, e, fmt in pieces:
        c.setPosition(s)
        c.setPosition(e, QTextCursor.MoveMode.KeepAnchor)
        c.setCharFormat(fmt)
    dress(doc, start, end)
    c.endEditBlock()


def before_typing(edit) -> None:
    """What's typed at a link's end, or at its start, isn't part of it; inside its words it is, in their format, never as
    its icon. Qt would carry the format of the character before the caret on."""
    c = edit.textCursor()
    if c.hasSelection():
        return
    fmt = c.charFormat()
    if not (is_icon(fmt) or target_of(fmt)):
        return
    doc, pos = edit.document(), c.position()
    block = c.block()
    before = _format_at(doc, pos - 1) if pos > block.position() else None
    after = _format_at(doc, pos) if pos < block.position() + block.length() - 1 else None
    inside = (before is not None and after is not None and not is_icon(after) and target_of(after)
              and markup.link_target(before.anchorHref()) == target_of(after))
    c.setCharFormat(QTextCharFormat(after) if inside else plain(fmt))
    edit.setTextCursor(c)


def keep_links(doc: QTextDocument) -> None:
    """Pasted HTML's links kept as links (release 5.257, replacing 5.66's address spelled out after the words): each
    anchor's address unwrapped from Outlook's Safe Links (``layer0.unwrap``) and tidied; an anchor that isn't a web address
    or a path (``mailto:``, a page's own ``#name``, or since release 5.324 one written like DocRepo's own link to a file) is
    its words alone."""
    from docrepo.layer0 import unwrap

    changes: list[tuple[int, int, QTextCharFormat]] = []
    b = doc.begin()
    while b.isValid():
        it = b.begin()
        while not it.atEnd():
            frag = it.fragment()
            fmt = frag.charFormat()
            if frag.isValid() and fmt.isAnchor():
                href = fmt.anchorHref()
                target = markup.link_target(unwrap(href)[0]) if href.strip() else ""
                if target and not markup.is_file(target):  # one that isn't stays an anchor, which the markup reads as its words alone
                    new = QTextCharFormat(fmt)
                    new.setAnchorHref(markup.link_href(target))
                    changes.append((frag.position(), frag.position() + frag.length(), new))
                elif is_file_href(href.strip()) or target:
                    changes.append((frag.position(), frag.position() + frag.length(), plain(fmt)))
            it += 1
        b = b.next()
    c = QTextCursor(doc)
    for s, e, fmt in changes:
        c.setPosition(s)
        c.setPosition(e, QTextCursor.MoveMode.KeepAnchor)
        c.setCharFormat(fmt)


# ---- hover ----
def hover(edit, point: QPoint | None) -> str:
    """Underline the link under ``point`` (None: the pointer has left), and give its tooltip, or ""."""
    run = link_under(edit, point) if point is not None else None
    key = run[:2] if run else None
    if key != getattr(edit, "_link_hovered", None):
        edit._link_hovered = key
        marks = []
        if run:
            c = QTextCursor(edit.document())
            c.setPosition(run[0])
            c.setPosition(run[1], QTextCursor.MoveMode.KeepAnchor)
            f = QTextCharFormat()
            f.setFontUnderline(True)
            f.setUnderlineColor(QColor(tokens.colour("accent")))
            mark = QTextEdit.ExtraSelection()
            mark.cursor, mark.format = c, f
            marks.append(mark)
        edit.set_link_hover(marks)
    if run and markup.is_file(run[2]):
        return tip(run[2], edit.file_facts(run[2]) if edit.file_facts is not None else None)
    return tip(run[2]) if run else ""


# ---- opening ----
class _Answer(QObject):
    """What opening a path came to, back on the UI thread."""

    said = Signal(str, bool)


def _off_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="DocRepo open", daemon=True).start()


#: Runs a path's opening off the UI thread, as Find files does, so a slow LAN drive never freezes the window: replaceable,
#: so tests run it at once.
run_off_thread: Callable[[Callable[[], None]], None] = _off_thread


def open_target(target: str, say: Callable[[str, bool], None], parent: QObject) -> None:
    """Open a link's address on the owner's Ctrl+click: a web address in the browser (``opener.start_link``, which checks
    it), a file on the allow-list in its own program (``opener.start``) and a folder in File Explorer, those two off the UI
    thread. ``say`` gets what happened and whether it's a problem."""
    if markup.is_file(target):
        return  # a file DocRepo keeps is opened by its window (``file_open``, release 5.324)
    if markup.is_web(target):
        problem = opener.start_link(target)
        say(problem or "Opened the link in your browser.", bool(problem))
        return
    answer = _Answer(parent)
    answer.said.connect(say)
    answer.said.connect(answer.deleteLater)
    name = Path(target.rstrip("\\/")).name or target

    def work() -> None:
        try:
            folder = is_folder(target) or Path(target).is_dir()
        except OSError:
            folder = False
        if folder:
            shown = opener.open_folder(Path(target))
            answer.said.emit(f"Opened {name} in File Explorer." if shown else f"{name} can't be reached now.", not shown)
        else:
            problem = opener.start(target)
            answer.said.emit(problem or f"Opened {name}.", bool(problem))

    run_off_thread(work)


def open_path(browse, path: str) -> None:
    """A path linked in a note's words, Ctrl+clicked on a notes page (``openpath:``): opened, the browse tool saying how it
    went."""
    target = markup.link_target(path)
    if not has_icon(target):
        return
    open_target(target, lambda text, error: browse.say(text, error=error), browse)
