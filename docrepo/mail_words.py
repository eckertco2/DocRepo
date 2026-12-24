"""A drafted email's words, read as the few marks they may hold (release 5.311; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, decision 1498). No Qt.

The words are an LLM's: data, never markup. This module is the one way they become HTML, so it's where nothing but the
marks listed here gets through. Every line is read into a ``Block`` of ``Span``s, plain text with a bold and an italic flag,
and the HTML is written here from those, every word of it escaped. So a tag, an address, an image or a table in the file is
only ever words, shown as it's typed.

What's read, and nothing else:

- a line is a **paragraph**; a blank line is an empty one (several together are one; none at the start or the end);
- ``**bold**`` and ``*italic*``, each opened and closed in its own line; a ``*`` with no partner stays a ``*``;
- ``- `` and ``1. `` **lists**, to two levels: an item two spaces in, or more, is under the item above it. A line stepped in
  under an item, with no mark of its own, goes on with that item;
- ``## `` as a small **bold line**, never a heading, so Outlook's heading colours don't come in.

What's given: ``read`` (the blocks, for a writer of its own, as a Word document's), ``outlook_html`` (Outlook's own
paragraph style, real lists, no font or size, so the owner's own default applies), ``view_html`` (DocRepo's read-only view),
``clip`` (the clipboard's HTML) and ``plain`` (the words with their marks off, for the clipboard and a plain email).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

from docrepo import clip_html, markup

#: A block's kinds: a paragraph, an empty line, a small bold line, and an item of a bulleted or a numbered list.
PARAGRAPH, BLANK, HEAD, BULLET, NUMBER = "paragraph", "blank", "head", "bullet", "number"
ITEMS = (BULLET, NUMBER)
#: Lists go this deep; an item deeper is shown at this level.
MAX_LEVEL = 2

_ITEM = re.compile(r"^( *)(?:- |(\d{1,3})\. )(.*)$")
_BREAKS = re.compile("\r\n|[\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")
#: Characters no email's words need, and HTML or COM may choke on: the control characters but the tab.
_CONTROLS = re.compile("[\x00-\x08\x0e-\x1b\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]")
_STARS = re.compile(r"\*+")
_SPACES = re.compile(" {2,}")


def one_line(text: str) -> str:
    """A title as one line, without the control characters Word's file can't hold."""
    return " ".join(_CONTROLS.sub("", _BREAKS.sub(" ", text)).split())


@dataclass(frozen=True)
class Span:
    """Some words of a line, as they're read: no mark left in them, never HTML."""

    text: str
    bold: bool = False
    italic: bool = False


@dataclass(frozen=True)
class Block:
    """A line: its kind, its words, an item's level (1 or 2) and a numbered item's number as typed."""

    kind: str
    spans: tuple[Span, ...] = ()
    level: int = 0
    number: int = 0

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)


# ---- a line's marks ----
def _paired(line: str) -> list[tuple[int, int]]:
    """The places of the line's ``*`` and ``**`` that open or close something, as (start, length). An opener has a word
    right after it, a closer right before it; a single ``*`` between two letters or digits (3*4) is neither, nor is one
    after a backslash, nor four or more together."""
    kept: list[tuple[int, int]] = []
    openers: list[tuple[int, int]] = []
    for m in _STARS.finditer(line):
        at, size = m.start(), len(m.group())
        before, after = line[at - 1:at], line[m.end():m.end() + 1]
        if size > 3 or before == "\\":
            continue
        inside = size == 1 and before.isalnum() and after.isalnum()
        opens = bool(after) and not after.isspace() and not inside
        closes = bool(before) and not before.isspace() and not inside
        left = size
        while closes and left:
            k = next((i for i in range(len(openers) - 1, -1, -1) if left == 3 or openers[i][1] == left), None)
            if k is None:
                break
            opener = openers[k]
            del openers[k:]  # what opened inside it and never closed stays as typed
            kept += [opener, (at, opener[1])]
            at, left = at + opener[1], left - opener[1]
        if opens and left:
            openers += [(at, 2), (at + 2, 1)] if left == 3 else [(at, left)]
    return sorted(kept)


def _spans(line: str) -> tuple[Span, ...]:
    """A line's words by their marks: everything but its paired stars escaped as DocRepo's own markup escapes it, then read
    by the reader the notes' copies use (``markup._segments``), so there's one reader of marks. An underline, a highlight,
    a strike or a link's tag is escaped first, so it's words."""
    safe, at = [], 0
    for start, size in _paired(line):
        safe += [markup.escape_inline(line[at:start]), "*" * size]
        at = start + size
    safe.append(markup.escape_inline(line[at:]))
    return tuple(Span(text, "b" in marks, "i" in marks) for text, marks, _colour in markup._segments("".join(safe)) if text)


# ---- the lines ----
def read(words: str) -> list[Block]:
    """The words as blocks, in order (see the module's notes)."""
    out: list[Block] = []
    blank = False
    for raw in _BREAKS.split(_CONTROLS.sub("", words)):
        line = raw.expandtabs(4).rstrip()
        if not line.strip():
            blank = bool(out)
            continue
        last = out[-1] if out else None
        m = _ITEM.match(line + " " if line.lstrip() == "-" else line)
        if m:
            under = last is not None and last.kind in ITEMS and len(m.group(1)) >= 2
            block = Block(NUMBER if m.group(2) else BULLET, _spans(m.group(3).strip()), MAX_LEVEL if under else 1,
                          int(m.group(2) or 0))
        elif last is not None and last.kind in ITEMS and not blank and line.startswith("  "):
            out[-1] = Block(last.kind, (*last.spans, Span(" "), *_spans(line.strip())), last.level, last.number)
            continue
        elif line.startswith("## ") and line[3:].strip():
            block = Block(HEAD, tuple(Span(s.text, True, s.italic) for s in _spans(line[3:].strip())))
        else:
            block = Block(PARAGRAPH, _spans(line))
        if blank and not (last is not None and last.kind in ITEMS and block.kind in ITEMS):
            out.append(Block(BLANK))  # but not between two items: that's one list, spaced out in the file
        blank = False
        out.append(block)
    return out


# ---- what they're given as ----
def _esc(text: str, first: bool) -> str:
    """Words as HTML: escaped, two spaces or more kept (and one that starts a line, ``first``), and anything past ASCII a
    number, so no reader mistakes it."""
    text = _SPACES.sub(lambda m: "\xa0" * (len(m.group()) - 1) + " ", text)
    if first and text.startswith(" "):
        text = "\xa0" + text[1:]
    return html.escape(text, quote=True).encode("ascii", "xmlcharrefreplace").decode("ascii")


def _words(spans: tuple[Span, ...]) -> str:
    out = []
    for i, s in enumerate(spans):
        piece = _esc(s.text, i == 0)
        if s.italic:
            piece = f"<i>{piece}</i>"
        out.append(f"<b>{piece}</b>" if s.bold else piece)
    return "".join(out) or "&nbsp;"


def _html(blocks: list[Block], mark: str) -> str:
    """The blocks as HTML: a paragraph or an item each with ``mark`` in its tag; real lists, one inside the item above it."""
    out: list[str] = []
    lists: list[str] = []  # the open lists' tags, each with an item open

    def close_to(depth: int) -> None:
        while len(lists) > depth:
            out.append(f"</li></{lists.pop()}>")

    for b in blocks:
        if b.kind not in ITEMS:
            close_to(0)
            out.append(f"<p{mark}>{_words(b.spans)}</p>")
            continue
        tag = "ol" if b.kind == NUMBER else "ul"
        close_to(b.level)
        if len(lists) == b.level and lists[-1] != tag:
            close_to(b.level - 1)
        if len(lists) == b.level:
            out.append("</li>")
        else:
            start = f' start="{b.number}"' if tag == "ol" and b.number != 1 else ""
            out.append(f'<{tag}{start} style="margin-top:0;margin-bottom:0">')
            lists.append(tag)
        out.append(f"<li{mark}>{_words(b.spans)}")
    close_to(0)
    return "".join(out)


def outlook_html(words: str) -> str:
    """For an email: Outlook's own paragraph style, its lists real ones, with no font or size of DocRepo's."""
    return _html(read(words), " class=MsoNormal")


def view_html(words: str) -> str:
    """For DocRepo's own read-only view."""
    return _html(read(words), ' style="margin:0"')


def clip(words: str) -> str:
    """For the clipboard, beside ``plain``: the email's HTML, in the frame Windows' clipboard takes."""
    return clip_html.HEAD + outlook_html(words) + clip_html.TAIL


def clip_plain(text: str) -> str:
    """The clipboard's HTML for words that are plain text, each line as it's typed."""
    lines = _BREAKS.split(_CONTROLS.sub("", text))
    return clip_html.HEAD + "".join(f"<p class=MsoNormal>{_words((Span(x),) if x else ())}</p>" for x in lines) + clip_html.TAIL


def plain(words: str) -> str:
    """The words with their marks taken off: an item keeps its "- " or its number, stepped in at its second level."""
    out = []
    for b in read(words):
        lead = "  " * (b.level - 1) + (f"{b.number}. " if b.kind == NUMBER else "- ") if b.kind in ITEMS else ""
        out.append(lead + b.text)
    return "\n".join(out)
