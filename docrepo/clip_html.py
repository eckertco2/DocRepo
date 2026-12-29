"""Copying out (release 5.249, the design workspace's ``docs/mods/notes-tasks-plan.md``, release J: decisions 1113 and 1095).

A copy from a notes page or the capture window's text puts clean HTML on the clipboard beside its plain text, written here
from the selection's lines rather than taken from Qt, whose HTML carried the theme's colours (a dark theme's highlight),
picture sources that resolve nowhere else (``docimg:``) and DocRepo's own links. The lines are a notes page's
(``docrepo.notes_page``); the capture window's markup comes in through ``from_markup``. Word and Outlook take what's
written with their own font and their own heading styles:

- **headings** at levels 1 and 2 as ``<h1>`` and ``<h2>``, Word's Heading 1 and 2; level 3, retired (decision 1095), as
  a bold line; a day heading as a grey line;
- **lists** as real ``<ul>`` and ``<ol>``, nested by level; a checklist line as a line that starts "☐ " or "☑ ";
- **marks** as ``<b>``, ``<i>``, ``<u>`` and ``<s>``; a highlight as a background in the light theme's colour, whichever
  theme is on;
- **links:** a web address in the words is a link. Release 5.66's "words <address>", a pasted link spelled out, keeps
  its words and angle brackets, its address a link: where the link's words started wasn't kept;
- **tables** with a 1 px border and 4 px padding, the first row as the header;
- **pictures** as ``<img>`` of the picture's own file (``file:///…``), which Word and Outlook read as they paste;
- **tiles** as "○ Book the crane", or "✓ Book the crane" when its task is closed, then Task details' words when a
  ``details`` is given (release 5.248's); a tile to make as its name, without the fields its line keeps after it;
- **captions**, day lines and the other lines DocRepo adds, as grey lines;
- **no font family or size** anywhere, and no space round a line or a list, as the page has none.

A selection that's one line of words is written as those words alone, so they paste into a line, not as a paragraph.
No Qt here: the editors hand over their lines, a tile's task and a picture's file (``ui/rich_edit.py``, ``ui/notes_edit.py``).
"""
from __future__ import annotations

import html
from collections.abc import Callable, Sequence
from pathlib import Path, PureWindowsPath

from docrepo import colours, markup, notes_page, tile_fields
from docrepo.links import ADDRESS, read_address

#: A made tile's task: its title and whether it's closed, or None for a task that's gone (its line's own words are used).
TileOf = Callable[[str], tuple[str, bool] | None]
#: A picture's document: its own file and the size it's shown at on the page, (path, width, height) in px, or None.
PictureOf = Callable[[str], tuple[str, int, int] | None]
#: Task details' words for a tile, "Tom · Fri 11 Dec", or "" (release 5.248's; passed while its switch is on): a made
#: tile's by its task's ID, a tile to make's ("" for the ID) by the fields its line keeps.
DetailsOf = Callable[[str, tile_fields.Fields], str]

#: A tile's circle as words: open, and closed.
OPEN, DONE = "○ ", "✓ "
#: A checklist line's box as words.
UNTICKED, TICKED = "☐ ", "☑ "
#: How far a tile or a checklist line steps in for each level under the left edge, in px (they're lines, not list items).
STEP = 24
#: The fragment's frame: Windows' clipboard takes what's between the two markers.
HEAD = '<html><head><meta charset="utf-8"></head><body><!--StartFragment-->'
TAIL = "<!--EndFragment--></body></html>"
_LINE = "margin:0"
_LIST = "margin-top:0;margin-bottom:0"


def _light(name: str) -> str:
    """A colour as the light theme has it: what's copied looks the same from either theme (decision 1113)."""
    return colours.THEMES["light"][name]


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _attr(text: str) -> str:
    return html.escape(text, quote=True)


# ---- words ----
def _linked(text: str) -> str:
    """Plain words as HTML, each web address in them a link (``links.read_address`` tidies it: a full stop after one is
    the sentence's)."""
    out, at = [], 0
    for m in ADDRESS.finditer(text):
        a = read_address(m.group(0), one=False)
        if a.kind != "link" or not a.value:
            continue
        end = m.start() + len(a.value)
        out.append(_esc(text[at:m.start()]))
        out.append(f'<a href="{_attr(a.value)}">{_esc(text[m.start():end])}</a>')
        at = end
    out.append(_esc(text[at:]))
    return "".join(out)


def link_address(target: str) -> str:
    """A link's address as a copy gives it (release 5.257): a web address as it is, a path as a ``file:`` address, which
    Word and Outlook open as a link to the file."""
    return target if markup.is_web(target) else PureWindowsPath(target).as_uri()


def words_html(text: str) -> str:
    """One line's words, as markup, as HTML: bold, italic, struck and underlined as tags, a highlight as a background in
    the light theme's colour, and each web address a link. A link shown as its words (release 5.257) is a link on them."""
    out = []
    for part, marks, colour in markup._segments(text):
        link = markup.link_of(marks)
        link = "" if markup.is_file(link) else link  # a link to a file DocRepo keeps means nothing elsewhere: its words (5.324)
        piece = _esc(part) if link else _linked(part)
        for k in reversed(markup.MARKS):  # the highlight innermost, bold outermost, as ``markup.inline_html``
            if k not in marks:
                continue
            if k == "mark":
                piece = f'<span style="background-color:{_light("mark_" + (colour or "yellow"))}">{piece}</span>'
            else:
                piece = f"<{k}>{piece}</{k}>"
        if link:
            piece = f'<a href="{_attr(link_address(link))}">{piece}</a>'
        out.append(piece)
    return "".join(out)


# ---- lines ----
def from_markup(lines: Sequence[str]) -> list[str]:
    """The capture window's lines of markup (``docrepo.markup``) as a page's lines: a heading as it is, any other line a
    page's line of text (``notes_page.text_line``), so words that look like a page's link stay words. A picture or a file
    in the text (release 5.255) is its name, as words: "Picture: <name>" or "File: <name>"."""
    out = []
    for line in lines:
        p = markup.placed_of(line)
        out.append(line if markup.heading_of(line) else notes_page.text_line(markup.escape_inline(markup.placed_words(p)) if p else line))
    return out


def _grey(text: str) -> str:
    return f'<p style="{_LINE};color:{_light("text2")}">{_esc(text) or "&nbsp;"}</p>'


def _stepped(inner: str, depth: int) -> str:
    style = f"margin:0 0 0 {depth * STEP}px" if depth > 0 else _LINE
    return f'<p style="{style}">{inner or "&nbsp;"}</p>'


def _tile(task_id: str, words_as_html: str, tile: TileOf | None, details: DetailsOf | None,
          fields: tile_fields.Fields | None = None) -> str:
    """A tile as words: its circle (✓ when its task is closed), its task's title, and Task details' words if any: a made
    tile's by ``task_id``, a tile to make's by its ``fields``."""
    known = tile(task_id) if tile is not None and task_id else None
    name, done = (_esc(known[0]), known[1]) if known else (words_as_html, False)
    extra = details(task_id, fields or tile_fields.Fields()) if details is not None and (task_id or fields) else ""
    return (DONE if done else OPEN) + name + (_esc(notes_page.DOT + extra) if extra else "")


def _picture(document_id: str, name: str, picture: PictureOf | None) -> str:
    """A picture as an ``<img>`` of its own file, at the size the page shows it; its name when the file isn't there."""
    found = picture(document_id) if picture is not None else None
    if not found:
        return _esc(name)
    path, width, height = found
    try:
        uri = Path(path).as_uri()
    except ValueError:  # not a full path: nothing Word or Outlook could read
        return _esc(name)
    return f'<img src="{_attr(uri)}" width="{int(width)}" height="{int(height)}" alt="{_attr(name)}">'


def _table(rows: list[str]) -> str:
    """A page's table: its first row the header, a 1 px border and 4 px padding round every cell."""
    cells = [notes_page.cells_of(r) for r in rows if not notes_page.is_separator(r)]
    if not cells:
        return ""
    columns = max(len(r) for r in cells)
    edge = f"border:1px solid {_light('control')};padding:4px;vertical-align:top;text-align:left"
    out = ['<table style="border-collapse:collapse">']
    for i, row in enumerate(cells):
        tag = "th" if i == 0 else "td"
        out.append("<tr>" + "".join(f'<{tag} style="{edge}">{words_html(row[c]) if c < len(row) else ""}</{tag}>'
                                    for c in range(columns)) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _one_line_of_words(read: list[notes_page.Line]) -> str | None:
    """A copy that's one line of words, not a list item or a tile: its words alone, to paste into a line. Else None."""
    if len(read) != 1 or read[0].kind != "text":
        return None
    text = markup.text_of(read[0].text)
    if markup.LIST_LINE.match(text) or notes_page.tile_of(text) is not None:
        return None
    return words_html(text)


def page_html(lines: Sequence[str], picture: PictureOf | None = None, tile: TileOf | None = None,
              details: DetailsOf | None = None) -> str:
    """The clipboard's HTML for a copy of ``lines``, a notes page's lines (decision 1113). ``picture`` gives a picture's
    file and size, ``tile`` a made tile's task's title and whether it's closed, and ``details`` Task details' words for a
    tile (release 5.248's, while its switch is on; without it a tile is its circle and name)."""
    read = [notes_page.read_line(line) for line in lines]
    alone = _one_line_of_words(read)
    if alone is not None:
        return HEAD + alone + TAIL
    out: list[str] = []
    stack: list[list] = []  # the open lists: [kind, whether an item is open]

    def close_to(depth: int) -> None:
        while len(stack) > depth:
            kind, open_item = stack.pop()
            out.append(("</li>" if open_item else "") + f"</{kind}>")

    def item(level: int, kind: str, inner: str) -> None:
        level = max(1, level)
        close_to(level)
        if len(stack) == level and stack[-1][0] != kind:
            close_to(level - 1)
        if len(stack) == level and stack[-1][1]:
            out.append("</li>")
            stack[-1][1] = False
        while len(stack) < level:
            out.append(f'<{kind} style="{_LIST}">')
            stack.append([kind, False])
        out.append(f"<li>{inner}")
        stack[-1][1] = True

    def line(block: str) -> None:
        close_to(0)
        out.append(block)

    i = 0
    while i < len(read):
        x = read[i]
        if x.kind == "row":
            rows = []
            while i < len(read) and read[i].kind == "row":
                rows.append(read[i].text)
                i += 1
            line(_table(rows))
            continue
        i += 1
        if x.kind == "heading":
            if notes_page.day_of(x.text) is not None:
                line(_grey(x.text))
            elif x.level <= 2:
                line(f"<h{x.level}>{_esc(x.text) or '&nbsp;'}</h{x.level}>")
            else:  # level 3 is retired (decision 1095): bold words
                line(f'<p style="{_LINE}"><b>{_esc(x.text)}</b></p>')
        elif x.kind in ("caption", "lead"):
            line(_grey(x.text))
        elif x.kind == "set":
            line(_grey(notes_page.DOT.join(w for w in (x.text, x.did) if w)))
        elif x.kind == "pointer":
            line(_stepped(_esc("↪ " + x.text), 0))
        elif x.kind == "file":
            line(_stepped(_esc(x.text), 0))
        elif x.kind == "attachment":
            item(x.level, "ul", _esc(x.text))
        elif x.kind == "picture":
            item(x.level, "ul", _picture(x.ref, x.text, picture))
        elif x.kind == "change":
            words = _esc(notes_page.DOT.join(w for w in (x.text, x.did) if w))
            if x.level > 0:
                item(x.level, "ul", words)
            else:
                line(_stepped(words, 0))
        elif x.kind == "task":  # a made tile, at its depth
            line(_stepped(_tile(x.ref, _esc(x.text), tile, details), notes_page.tile_depth(x.level)))
        else:
            _text_line(markup.text_of(x.text), item, line, tile, details)
    close_to(0)
    return HEAD + "".join(out) + TAIL


def _text_line(text: str, item: Callable[[int, str, str], None], line: Callable[[str], None], tile: TileOf | None,
               details: DetailsOf | None) -> None:
    """A page's line of text: a tile to make, a checklist line, a list item or a line of words."""
    to_make = notes_page.tile_of(text)
    if to_make is not None:
        made = tile_fields.split(to_make[1])  # its name, without its fields (release 5.248)
        line(_stepped(_tile("", words_html(made.name), tile, details, made.fields), to_make[0]))
        return
    m = markup.LIST_LINE.match(text)
    if not m:
        line(_stepped(words_html(text), 0))
        return
    level, rest = len(m.group(1)) // 2 + 1, text[m.end():]
    check = None if m.group(3) else markup.CHECK.match(rest)
    if check:  # a checklist line: its box as words, the line stepped in to its level
        box = TICKED if check.group(1) in "xX" else UNTICKED
        line(_stepped(box + words_html(rest[check.end():]), level - 1))
    else:
        item(level, "ol" if m.group(3) else "ul", words_html(rest) or "&nbsp;")
