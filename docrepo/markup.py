"""Formatted content text (mods log round 2, M0045, release 5.7).

A formatted capture's content text is kept in its capture.md as a small, readable piece of Markdown, one block per line:

- ``**bold**``, ``*italic*``, ``~~strikethrough~~``, ``<u>underline</u>`` and ``<mark class="yellow">highlight</mark>``
  (yellow, green or pink);
- a list item: two spaces per level, then ``- `` or a number and ``. ``;
- a checklist line (release 5.26, decision 86): a list item whose text starts with a box, ``- [ ] `` or ``- [x] ``;
- a heading (release 5.28, mods log round 4): ``# ``, ``## `` or ``### `` and its words, at levels 1 to 3, as on a
  task's notes page. Its words are kept as typed, without marks;
- a picture or a file put among the words (release 5.255, the design workspace's ``docs/mods/notes-tasks-plan.md``,
  release G, decision 1108): a whole line, never inside words. While the capture window holds it,
  ``![<name>](capimg:<name>)`` for a picture and ``[File: <name>](capfile:<key>)`` for a file dropped on the text; once
  saved, each names its document, ``![<name>](document:D…)`` and ``[File: <name>](document:D…)`` (``placed_of``). Its
  words are none (``to_plain`` gives an empty line), so titles, Parse and populate and search read the text as before;
- a link among the words (release 5.257, the design workspace's ``docs/mods/notes-tasks-plan.md``, release I, decision
  1112): ``<a href="https://…">its words</a>``, or a path in the href, ``<a href="C:\\Docs\\Trial plan.xlsx">``. Only a
  web address or a path is kept as a link (``link_target``), never one of DocRepo's own schemes; the href's ``&`` and
  ``"`` are written ``&amp;`` and ``&quot;``. Its words are its plain text. A page written before keeps "Pump spec
  \\<https://…>" as it was: a typed ``<`` is still escaped, so it never reads as a tag;
- a link to a file DocRepo keeps (release 5.324, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``,
  decision 1599): the same tag, naming the document by its ID, ``<a href="document:D000012">its words</a>``, or, while
  the capture window holds a file that isn't saved yet, by the file's key there, ``<a href="capfile:9a1c3f20">``, which
  Save makes the document's (``swap_files``). It's the one mark a heading's words can have (``heading_segments``);
- any other line is a line of text, and an empty line stays empty.

A backslash keeps a character as itself: ``\\*``, ``\\~``, ``\\<``, and ``\\-`` or ``1\\.`` at a line's start, so a line of
text that starts like a list item stays text; a line of text that would read as a heading starts with a backslash
(``\\# Pump 3``). A backslash before anything else is just a backslash, so paths read as they are. Whatever reads content
text for its words (Parse and populate, titles, search) reads ``to_plain``, which gives a heading's words alone; pages
and the editor show ``to_html``. A capture with no formatting is kept as plain text, as before, and capture.md says which
(``content_format``).
"""
from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote, unquote

from docrepo import colours
from docrepo.links import read_address

#: The highlight colours, by name, as pages and the editor show them: tokens, read from the active theme (release 5.180).
HIGHLIGHTS = colours.LiveMap({"yellow": "mark_yellow", "green": "mark_green", "pink": "mark_pink"})
#: After a backslash, these stand for themselves.
ESCAPABLE = frozenset("\\*~<-.")
LIST_LINE = re.compile(r"^((?:  )*)(- |(\d+)\. )")
#: A heading (release 5.28): its level's hashes, a space and its words, as the notes page keeps one.
HEADING = re.compile(r"^(#{1,3}) (.*)$")
#: How much larger than the text each heading level is shown, on the pages (Qt's steps of font size).
HEADING_SIZES = {1: "large", 2: "medium", 3: "medium"}
#: A line that a backslash keeps from reading as a heading, or that needs one: any backslashes, then a heading's start.
_HEADING_LIKE = re.compile(r"^\\*#{1,3} ")
_ESCAPED_HEADING = re.compile(r"^\\+#{1,3} ")
#: A checklist line's box, at the start of a list item's text: "[ ] " or "[x] " (release 5.26).
CHECK = re.compile(r"\[([ xX])\] ")
_LIKE_LIST = re.compile(r"^(\s*)(-|\d+\.)(?=\s|\Z)")
_TAG = re.compile(r'<u>|</u>|<mark(?: class="(\w+)")?>|</mark>|<a href="([^"]*)">|</a>')
#: The marks, in the order they're written and nested. A link (release 5.257) is outside them all (``LINK``).
MARKS = ("b", "i", "s", "u", "mark")
_PAIRS = {"b": "**", "i": "*", "s": "~~"}
#: The marks written as tags, closed and opened again where a link starts or ends, so the tags stay nested.
_TAG_MARKS = ("u", "mark")


#: A page's title (release 5.181, the redesign's decision 849): a paragraph of class ``ptitle``, which the pages' styles set at
#: ``tokens.PAGE_TITLE``. Not an ``h2``: Qt's rich text sizes a heading by its level and takes no font size from a style for
#: it. Its margins are written on it, as Qt takes a paragraph's margins from its own style and not from a class.
TITLE_MARGINS = "margin-top: 2px; margin-bottom: 4px"


def page_title(words_html: str, tip: str = "", margins: str = TITLE_MARGINS) -> str:
    """A page's title: ``words_html`` (HTML already), with ``tip`` (escaped here) as its tooltip when given."""
    title = f' title="{esc(tip)}"' if tip else ""
    return f'<p class="ptitle" style="{margins}"{title}>{words_html}</p>'


def esc(text: object) -> str:
    """Any value as HTML text, for a page or a Qt label: ``&``, ``<``, ``>`` and both quotes escaped, so it's safe
    inside an attribute too; None is empty. DocRepo's one HTML escape (release 5.102)."""
    return html.escape(str(text if text is not None else ""), quote=True)


def plain_tip(text: str) -> str:
    """Words for a tooltip, shown as they are (release 5.345). Qt reads a tooltip that looks like HTML as HTML, so a title or a
    meeting's subject, which may be someone else's words, could draw a picture from a file or a network share. One with a
    ``<`` in it is escaped; any other is given back as it is. Not for a tooltip that's meant to be HTML."""
    return text if "<" not in text and "&lt;" not in text else f'<span style="white-space: pre-wrap">{esc(text)}</span>'


def tip_with(tip: str, line: str) -> str:
    """A tooltip from ``plain_tip`` with one more line of DocRepo's own under it, whether it was escaped or not."""
    if not tip:
        return plain_tip(line)
    return f"{tip}<br>{esc(line)}" if tip.startswith("<span ") else f"{tip}\n{line}"


# ---- writing ----
def escape_inline(text: str) -> str:
    """Text as markup that reads as the same text, within a line."""
    out = []
    for i, ch in enumerate(text):
        if ch in "*~<":
            out.append("\\" + ch)
        elif ch == "\\":
            nxt = text[i + 1] if i + 1 < len(text) else ""
            out.append("\\\\" if nxt in ESCAPABLE or not nxt else "\\")
        else:
            out.append(ch)
    return "".join(out)


def escape_line_start(line: str) -> str:
    """A line of text, already escaped within, that would read as a list item: its marker escaped, so it stays text."""
    m = _LIKE_LIST.match(line)
    if not m:
        return line
    marker = m.group(2)
    return m.group(1) + ("\\-" if marker == "-" else marker[:-1] + "\\.") + line[m.end():]


def escape_heading(line: str) -> str:
    """A line of text, already markup, that would read as a heading (release 5.28): a backslash before it, so it stays
    text. One that already starts with a backslash before a heading's start gets another, so it reads back as it was."""
    return "\\" + line if _HEADING_LIKE.match(line) else line


def heading_line(words: str, level: int) -> str:
    """A heading's line, from its words: they're kept as typed, on one line."""
    return f"{'#' * max(1, min(level, 3))} {escape_heading_words(' '.join(words.split()))}"


def heading_of(line: str) -> tuple[int, str] | None:
    """A heading line's level and words, or None for any other line. A link to a file in it (release 5.324) is its words
    alone; ``heading_segments`` reads the links."""
    m = HEADING.match(line)
    return (len(m.group(1)), heading_words(m.group(2))) if m else None


def heading_kept(line: str) -> str:
    """A heading's line written afresh from what it reads as, its links to files kept (release 5.324)."""
    m = HEADING.match(line)
    return f"{m.group(1)} {heading_marked(heading_segments(m.group(2)))}" if m else line


# ---- a heading's links to files (release 5.324, decision 1599) ----
#: What reads as a link to a file in a heading, or ends one, with the backslashes before it. An odd number of them keeps it
#: words; before a real link's tag each backslash of the owner's is doubled, so none is lost.
_HEADING_TAG = re.compile(r'(\\*)(<a href="(?:document|capfile):|</a>)')
_HEADING_OPEN = re.compile(r'<a href="(document:D\d+|capfile:[0-9a-f]+)">')


def escape_heading_words(words: str) -> str:
    """A heading's typed words as its line keeps them: as they are, but that words that would read as a link to a file
    get a backslash, so they stay words (and each backslash just before them is doubled)."""
    if '<a href="' not in words and "</a>" not in words:
        return words
    return _HEADING_TAG.sub(lambda m: m.group(1) * 2 + "\\" + m.group(2), words)


def heading_segments(text: str) -> list[tuple[str, str]]:
    """A heading's text (after its hashes) as (words, the file it links to or "") pieces, in order."""
    if '<a href="' not in text and "</a>" not in text:
        return [(text, "")] if text else []
    out: list[tuple[str, str]] = []
    words, at = "", 0  # the words read since the last link's end
    opened: tuple[str, str, str] | None = None  # the link being read: the words before it, its tag as it's written, its file
    for m in _HEADING_TAG.finditer(text):
        if m.start(2) < at:
            continue
        slashes = len(m.group(1))
        words += text[at:m.start()] + "\\" * (slashes // 2)
        at = m.end()
        link = _HEADING_OPEN.match(text, m.start(2))
        if slashes % 2:
            words += m.group(2)
        elif m.group(2) == "</a>" and opened is not None:
            out += [(opened[0], ""), (words, opened[2])]
            words, opened = "", None
        elif link is not None:
            if opened is not None:  # the one before it never ended: its tag is words
                words = opened[0] + opened[1] + words
            opened, words, at = (words, link.group(0), link.group(1)), "", link.end()
        else:
            words += m.group(2)
    words += text[at:]
    out.append((opened[0] + opened[1] + words if opened is not None else words, ""))
    return [(w, target) for w, target in out if w]


def heading_words(text: str) -> str:
    """A heading's text as its words alone."""
    if '<a href="' not in text and "</a>" not in text:
        return text
    return "".join(words for words, _ in heading_segments(text))


def heading_marked(pieces: list[tuple[str, str]]) -> str:
    """A heading's text from its (words, the file it links to or "") pieces, spaces run together as ``heading_line`` has
    them: what ``heading_segments`` reads back."""
    kept: list[tuple[str, str]] = []
    for words, target in pieces:
        words, target = re.sub(r"\s+", " ", words), target if is_file(target) else ""
        if not kept or kept[-1][0].endswith(" "):  # nothing before it, or a space there already
            words = words.lstrip()
        if words and kept and kept[-1][1] == target:
            kept[-1] = (kept[-1][0] + words, target)
        elif words:
            kept.append((words, target))
    while kept and not kept[-1][0].strip():
        kept.pop()
    if kept:
        kept[-1] = (kept[-1][0].rstrip(), kept[-1][1])
    out: list[str] = []
    for n, (words, target) in enumerate(kept):
        text = escape_heading_words(words)
        if target or n + 1 < len(kept):  # just before a tag, a backslash would keep it as words: doubled, it's itself
            text += "\\" * (len(text) - len(text.rstrip("\\")))
        out.append(f"{link_tag(target)}{text}</a>" if target else text)
    return "".join(out)


def text_of(line: str) -> str:
    """A line of text's markup, without the backslash that keeps it from reading as a heading."""
    return line[1:] if _ESCAPED_HEADING.match(line) else line


# ---- links shown as their words (release 5.257, release I, decision 1112) ----
#: A link's mark among a segment's marks: this, then its address, a web address or a path.
LINK = "a:"
#: The scheme a link's anchor has in the editor and on the pages, so a click knows a web address from a path. DocRepo's
#: own: the markup keeps the address itself.
OPEN_SCHEMES = {"link": "openurl", "path": "openpath"}
_WEB_ADDRESS = re.compile(r"^https?://", re.IGNORECASE)


def link_of(marks: frozenset[str] | set[str]) -> str:
    """The address a segment's link mark names, or "" for words that aren't a link."""
    return next((m[len(LINK):] for m in marks if m.startswith(LINK)), "")


#: The scheme of a link to a file DocRepo keeps, or to one the capture window holds (release 5.324), in the editor and on
#: the pages: never ``document:``, which is a page's file line there. By the target's own scheme in the markup.
FILE_SCHEMES = {"document": "openfile", "capfile": "openrow"}
_FILE_TARGET = re.compile(r"document:D\d+|capfile:[0-9a-f]+")


def file_link(document_id: str) -> str:
    """The target of a link to a document (release 5.324, decision 1599): ``document:D000012``."""
    return f"document:{document_id}"


def held_link(key: str) -> str:
    """The target of a link to a file the capture window holds, not saved yet, by its key there."""
    return f"capfile:{key}"


def is_file(target: str) -> bool:
    """Whether a link's target is a file DocRepo keeps, or one the capture window holds: not an address."""
    return bool(_FILE_TARGET.fullmatch(target or ""))


def document_of(target: str) -> str:
    """The document a link's target names, or ""."""
    return target.partition(":")[2] if is_file(target) and target.startswith("document:") else ""


def has_file_links(text: str) -> bool:
    """Whether some markup may have a link to a file among its words: a quick look, before anything is read."""
    return '<a href="document:D' in text or '<a href="capfile:' in text


def file_links(text: str) -> list[str]:
    """The files a line of markup links to, in order, each once: its text after any list marker, or a heading's line."""
    if not has_file_links(text):
        return []
    m = HEADING.match(text)
    if m:
        return list(dict.fromkeys(t for _, t in heading_segments(m.group(2)) if t))
    return list(dict.fromkeys(t for _, marks, _ in _segments(text) if is_file(t := link_of(marks))))


def swap_files(text: str, documents: Mapping[str, str]) -> str:
    """The markup with each link to a file the capture window held (by its key) made one to its document, from
    ``documents`` ({key: document ID}), as Save keeps it (release 5.324). One whose file wasn't saved is its words."""
    if '<a href="capfile:' not in text:
        return text
    out = []
    for line in text.split("\n"):
        if '<a href="capfile:' not in line:
            out.append(line)
            continue
        m = HEADING.match(line)
        if m:
            pieces = [(w, _swapped(t, documents)) for w, t in heading_segments(m.group(2))]
            out.append(f"{m.group(1)} {heading_marked(pieces)}")
            continue
        segments = []
        for words, marks, colour in _segments_raw(line):
            target = link_of(marks)
            if target:
                now = _swapped(target, documents)
                marks = frozenset({k for k in marks if not k.startswith(LINK)} | ({LINK + now} if now else set()))
            segments.append((words, marks, colour))
        now = marks_text(segments)
        if not (_LIKE_LIST.match(line) or _HEADING_LIKE.match(line)):  # words at its start that were a link's stay words
            now = escape_heading(escape_line_start(now))
        out.append(now)
    return "\n".join(out)


def relink(text: str, line: str) -> str:
    """``text``, a line's words written afresh without its operators, with ``line``'s links to files put back on their
    words (release 5.324): a bullet that becomes a task keeps the file its note is about. A link whose words aren't there
    as they were is on all of the line's words, or after them when another link is there."""
    want = [(" ".join(words.split()), t) for words, t in _joined(line) if is_file(t) and words.strip()]
    if not want:
        return text
    m = LIST_LINE.match(text)
    head, body = (text[:m.end()], text[m.end():]) if m else ("", text_of(text))
    plain = "".join(words for words, _, _ in _segments(body))
    spans: list[tuple[int, int, str]] = []
    lost: list[tuple[str, str]] = []
    at = 0
    for words, target in want:
        found = plain.casefold().find(words.casefold(), at) if len(plain.casefold()) == len(plain) else plain.find(words, at)
        if found < 0:
            lost.append((words, target))
            continue
        at = found + len(words)
        spans.append((found, at, target))
    if lost and not spans and plain.strip():
        spans.append((0, len(plain), lost.pop(0)[1]))
    pieces: list[tuple[str, frozenset[str], str | None]] = []
    at = 0
    for start, end, target in spans:
        pieces += [(escape_inline(plain[at:start]), frozenset(), None), (escape_inline(plain[start:end]), frozenset({LINK + target}), None)]
        at = end
    pieces.append((escape_inline(plain[at:]), frozenset(), None))
    for words, target in lost:
        pieces += [(" ", frozenset(), None), (escape_inline(words), frozenset({LINK + target}), None)]
    made = marks_text([p for p in pieces if p[0]])
    return head + made if head else escape_heading(escape_line_start(made))


def _joined(line: str) -> list[tuple[str, str]]:
    """A line's words and what each piece links to, the pieces of one link (bold and not) joined."""
    out: list[tuple[str, str]] = []
    for words, marks, _ in _segments(line):
        target = link_of(marks)
        if out and out[-1][1] == target:
            out[-1] = (out[-1][0] + words, target)
        else:
            out.append((words, target))
    return out


def _swapped(target: str, documents: Mapping[str, str]) -> str:
    if not target.startswith("capfile:"):
        return target
    doc = documents.get(target.partition(":")[2], "")
    return file_link(doc) if doc else ""


def link_target(href: str) -> str:
    """The web address or path an anchor's ``href`` names, tidied by ``links.read_address``: the address itself, as the
    markup and pasted HTML have it, or as the editor and the pages give it (``openurl:`` or ``openpath:``, then the address
    encoded). "" for anything else, so DocRepo's own schemes (``document:``, ``task:``, ``capimg:`` and the rest), and
    ``mailto:`` and the like, are never kept as a link. A link to a file in the editor and on the pages (``openfile:`` and
    ``openrow:``, release 5.324) is its target; pasted HTML's never is (``text_links.keep_links``)."""
    scheme, sep, rest = (href or "").partition(":")
    if sep and scheme in FILE_SCHEMES.values():
        target = f"{next(k for k, v in FILE_SCHEMES.items() if v == scheme)}:{rest}"
        return target if is_file(target) else ""
    if sep and scheme in OPEN_SCHEMES.values():
        href = unquote(rest)
    if not (href or "").strip():
        return ""
    a = read_address(href)
    return a.value if a.kind in ("link", "path") else ""


def is_web(target: str) -> bool:
    """Whether a link's address is a web address (http or https), not a path."""
    return bool(_WEB_ADDRESS.match(target or ""))


def link_href(target: str) -> str:
    """A link's anchor in the editor and on the pages: ``openurl:`` for a web address, ``openpath:`` for a path, then the
    address, encoded, which a click hands to ``opener.start_link`` or ``opener.start``; ``openfile:`` and the document's ID
    for a link to a file (release 5.324), ``openrow:`` and its key for one the capture window holds."""
    if is_file(target):
        scheme, _, rest = target.partition(":")
        return f"{FILE_SCHEMES[scheme]}:{rest}"
    return f"{OPEN_SCHEMES['link' if is_web(target) else 'path']}:{quote(target, safe='')}"


def link_tag(target: str) -> str:
    """A link's opening tag in the markup: its address, with ``&``, ``<``, ``>`` and the quotes escaped."""
    return f'<a href="{esc(target)}">'


# ---- pictures and files among the words (release 5.255, release G, decision 1108) ----
#: A placed line: a picture's (``!``) or a file's link, whole, to the window's own picture or file, or to its document.
_PLACED = re.compile(r"^(!?)\[((?:[^\]\\]|\\.)*)\]\((capimg|capfile|document):(.+)\)$")
_DOCUMENT_ID = re.compile(r"D\d+")
_LABEL_ESCAPE = re.compile(r"\\([\]\\])")
#: The words a file's line starts with, as a page's file line does.
FILE_WORDS = "File: "
#: The scheme of a picture's and a file's resource in the capture window's text (``placed_url``).
SCHEMES = {"picture": "capimg", "file": "capfile"}


@dataclass(frozen=True)
class Placed:
    """A picture or a file put among the words: its ``kind`` ("picture" or "file") and ``name``, and while the capture
    window holds it its ``key``, which is its name there (a file's is its name with a number when two dropped files
    have one), or once saved its ``document``."""

    kind: str
    name: str
    key: str = ""
    document: str = ""


def placed_of(line: str) -> Placed | None:
    """A placed line's picture or file, or None for any other line. A line whose words aren't the window's key, or a
    file's that doesn't start "File: ", is words."""
    m = _PLACED.match(line)
    if not m:
        return None
    bang, label, scheme, target = m.groups()
    kind = "picture" if bang else "file"
    name = _LABEL_ESCAPE.sub(r"\1", label)
    if kind == "file":
        if not name.startswith(FILE_WORDS):
            return None
        name = name[len(FILE_WORDS):]
    if scheme == "document":
        return Placed(kind, name, document=target) if _DOCUMENT_ID.fullmatch(target) else None
    if scheme != SCHEMES[kind] or target != name:
        return None
    return Placed(kind, name, key=target)


def placed_line(kind: str, name: str, document: str = "") -> str:
    """A picture's or a file's line: to its ``document`` once saved, else to the window's own, ``name`` its key there."""
    label = name.replace("\\", "\\\\").replace("]", "\\]").replace("\n", " ")
    target = f"document:{document}" if document else f"{SCHEMES[kind]}:{name}"
    return f"![{label}]({target})" if kind == "picture" else f"[{FILE_WORDS}{label}]({target})"


def placed_url(kind: str, key: str) -> str:
    """The name of a picture's or a file's resource in the capture window's text: its scheme, then its key, encoded so a
    name with ``#`` or ``?`` in it stays one name."""
    return f"{SCHEMES[kind]}:{quote(key, safe='')}"


def placed_key(url: str) -> tuple[str, str] | None:
    """A resource name's (kind, key), or None for one that isn't a picture's or a file's in the capture window's text."""
    scheme, sep, rest = url.partition(":")
    kind = next((k for k, s in SCHEMES.items() if s == scheme), None)
    return (kind, unquote(rest)) if kind and sep and rest else None


def has_placed(text: str) -> bool:
    """Whether some markup has a picture or a file among its words."""
    return "](" in text and any(placed_of(line) for line in text.split("\n"))


def swap_placed(text: str, documents: Mapping[str, tuple[str, str]]) -> str:
    """The markup with each of the window's own pictures and files (by its key) made a line naming its document, from
    ``documents`` ({key: (document ID, its name)}), as Save keeps it in capture.md (release 5.255, step 3). One whose
    key isn't there wasn't saved, so its line goes."""
    if "](cap" not in text:
        return text
    out = []
    for line in text.split("\n"):
        p = placed_of(line)
        if p is None or p.document:
            out.append(line)
        elif p.key in documents:
            doc, name = documents[p.key]
            out.append(placed_line(p.kind, name, document=doc))
    return "\n".join(out)


def placed_words(p: Placed) -> str:
    """A placed picture or file in words, where it can't be shown: "Picture: <name>" or "File: <name>"."""
    return f"{'Picture: ' if p.kind == 'picture' else FILE_WORDS}{p.name}"


def escape(text: str) -> str:
    """Plain text as markup that reads as the same text."""
    return "\n".join(escape_heading(escape_line_start(escape_inline(line))) for line in text.split("\n"))


def from_list_lines(text: str) -> str:
    """Plain text whose "- item" and "1. item" lines (indented two spaces a level) are list items, as markup with real
    lists: what pasting a Word or Outlook list gives (``paste.html_to_text``)."""
    out = []
    for line in text.split("\n"):
        m = LIST_LINE.match(line)
        out.append(line[:m.end()] + escape_inline(line[m.end():]) if m else escape_heading(escape_line_start(escape_inline(line))))
    return "\n".join(out)


def marks_text(segments: list[tuple[str, frozenset[str], str | None]]) -> str:
    """One line's text from (text, marks, highlight colour) segments, already escaped. Each change writes only the marks
    that change: a mark is a switch, on then off, so a run of stars never reads back as other marks ("****" would read as
    bold twice, where "close italic, close bold, open italic" meant something else). A link (release 5.257) is outside
    the marks: where one starts or ends, the underline and the highlight, which are tags too, close and open again."""
    out: list[str] = []
    now: set[str] = set()
    colour_now: str | None = None
    link_now = ""
    for text, marks, colour in [*segments, ("", frozenset(), None)]:
        recolour = "mark" in marks and "mark" in now and colour != colour_now
        link = link_of(marks)
        relink = link != link_now
        for k in reversed(MARKS):  # closing innermost first, then opening outermost first, keeps them nested
            if k in now and (k not in marks or (k == "mark" and recolour) or (relink and k in _TAG_MARKS)):
                out.append(_close(k))
        if relink and link_now:
            out.append("</a>")
        if relink and link:
            out.append(link_tag(link))
        for k in MARKS:
            if k in marks and (k not in now or (k == "mark" and recolour) or (relink and k in _TAG_MARKS)):
                out.append(_open(k, colour))
        now, colour_now, link_now = set(marks), colour, link
        out.append(text)
    return "".join(out)


def _open(mark: str, colour: str | None) -> str:
    return _PAIRS.get(mark) or ("<u>" if mark == "u" else f'<mark class="{colour or "yellow"}">')


def _close(mark: str) -> str:
    return _PAIRS.get(mark) or ("</u>" if mark == "u" else "</mark>")


# ---- reading ----
#: The editor's own schemes for a link to a file, which the markup never keeps (it keeps the target itself).
_FILE_ANCHORS = tuple(f"{s}:" for s in FILE_SCHEMES.values())


def _segments_raw(line: str) -> list[tuple[str, frozenset[str], str | None]]:
    """A whole line of markup as segments whose words are markup still (escaped), its list marker or the backslash that
    keeps it from reading as a heading first, so ``marks_text`` writes the same line back."""
    m = LIST_LINE.match(line)
    head = line[:m.end()] if m else ""
    rest = line[m.end():] if m else line
    if not m and _ESCAPED_HEADING.match(line):
        head, rest = "\\", line[1:]
    if not m and not head and (like := re.match(r"^\s*(?:\\-|\d+\\\.)", line)):  # words that start as a list item would
        head, rest = like.group(0), line[like.end():]
    return [(head, frozenset(), None)] * bool(head) + [(escape_inline(t), marks, colour) for t, marks, colour in _segments(rest)]


def _segments(text: str) -> list[tuple[str, frozenset[str], str | None]]:
    """A line's text (after any list marker) as (text, marks, highlight colour) segments."""
    out: list[tuple[str, frozenset[str], str | None]] = []
    marks: set[str] = set()
    colour: str | None = None
    buf: list[str] = []

    def flush() -> None:
        if buf:
            out.append(("".join(buf), frozenset(marks), colour))
            buf.clear()

    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text) and text[i + 1] in ESCAPABLE:
            buf.append(text[i + 1])
            i += 2
            continue
        token = "**" if text.startswith("**", i) else "~~" if text.startswith("~~", i) else "*" if ch == "*" else None
        if token:
            flush()
            marks ^= {{"**": "b", "~~": "s", "*": "i"}[token]}
            i += len(token)
            continue
        if ch == "<":
            m = _TAG.match(text, i)
            if m and m.group(0).startswith("<a "):  # a link (release 5.257): only a web address or a path is one
                href = html.unescape(m.group(2))
                target = href if is_file(href) else "" if href.startswith(_FILE_ANCHORS) else link_target(href)
                if target:
                    flush()
                    marks = {k for k in marks if not k.startswith(LINK)} | {LINK + target}
                    i = m.end()
                    continue
                m = None
            elif m and m.group(0) == "</a>":
                if link_of(marks):
                    flush()
                    marks = {k for k in marks if not k.startswith(LINK)}
                    i = m.end()
                    continue
                m = None
            if m:
                flush()
                tag = m.group(0)
                if tag == "<u>":
                    marks.add("u")
                elif tag == "</u>":
                    marks.discard("u")
                elif tag == "</mark>":
                    marks.discard("mark")
                    colour = None
                else:
                    marks.add("mark")
                    colour = m.group(1) if m.group(1) in HIGHLIGHTS else "yellow"
                i = m.end()
                continue
        buf.append(ch)
        i += 1
    flush()
    return out


def replace_spans(text: str, spans: list[tuple[int, int, str]]) -> str:
    """A line's text (after any list marker) with spans of its words replaced, each (start, end, new words) in its plain
    text; the new words take the marks of the first character they replace (release 5.8: names kept with their IDs)."""
    chars = [(ch, marks, colour) for part, marks, colour in _segments(text) for ch in part]
    pieces: list[tuple[str, frozenset[str], str | None]] = []
    i = 0
    for start, end, new in sorted(spans):
        pieces.extend(chars[i:start])
        if start < len(chars):
            pieces.append((new, chars[start][1], chars[start][2]))
        i = end
    pieces.extend(chars[i:])
    merged: list[tuple[str, frozenset[str], str | None]] = []
    for t, marks, colour in pieces:
        if merged and merged[-1][1] == marks and merged[-1][2] == colour:
            merged[-1] = (merged[-1][0] + t, marks, colour)
        else:
            merged.append((t, marks, colour))
    return marks_text([(escape_inline(t), marks, colour) for t, marks, colour in merged])


def plain_line(text: str) -> str:
    """A line's text (after any list marker) as plain text, its marks dropped and its escapes undone, character for
    character as ``tail`` counts it (release 5.293)."""
    return "".join(part for part, _marks, _colour in _segments(text))


def tail(text: str, start: int) -> str:
    """A line's text (after any list marker) from character ``start`` of its plain text (``plain_line``) to its end, as
    markup that keeps the marks those characters had (release 5.293, the design workspace's ``docs/mods/task-lines-plan.md``,
    decision 1413): what follows a task's words on its line, as typed."""
    merged: list[tuple[str, frozenset[str], str | None]] = []
    for ch, marks, colour in [(ch, marks, colour) for part, marks, colour in _segments(text) for ch in part][max(0, start):]:
        if merged and merged[-1][1] == marks and merged[-1][2] == colour:
            merged[-1] = (merged[-1][0] + ch, marks, colour)
        else:
            merged.append((ch, marks, colour))
    return marks_text([(escape_inline(t), marks, colour) for t, marks, colour in merged])


def to_plain(markup: str) -> str:
    """The plain text: marks dropped, escapes undone. A list item keeps its marker and indent ("  - item"); a heading is
    its words alone."""
    lines = []
    for line in markup.split("\n"):
        h = heading_of(line)
        if h:
            lines.append(h[1])
            continue
        if placed_of(line):  # a picture or a file among the words (release 5.255): no words, its line kept
            lines.append("")
            continue
        line = text_of(line)
        m = LIST_LINE.match(line)
        head, rest = (line[:m.end()], line[m.end():]) if m else ("", line)
        lines.append(head + "".join(t for t, _, _ in _segments(rest)))
    return "\n".join(lines)


def check_of(line: str) -> bool | None:
    """A line's box: True ticked, False not, None for a line that isn't a checklist line."""
    m = LIST_LINE.match(line)
    if not m or m.group(3):
        return None
    c = CHECK.match(line, m.end())
    return None if not c else c.group(1) in "xX"


def is_formatted(markup: str) -> bool:
    """Whether the markup has any list, heading, mark, link (release 5.257), or picture or file among its words (release
    5.255), so it needs keeping as markup rather than as plain text."""
    return any(LIST_LINE.match(line) or HEADING.match(line) or placed_of(line) or any(marks for _, marks, _ in _segments(text_of(line)))
               for line in markup.split("\n"))


def inline_html(text: str) -> str:
    """One line's text as HTML: its marks as tags, the rest escaped. A link (release 5.257) is an anchor in the link
    colour, its href DocRepo's own (``link_href``), so a click on a page opens it and the editor reads it back."""
    out = []
    for part, marks, colour in _segments(text):
        piece = html.escape(part, quote=False)
        for k in reversed(MARKS):
            if k in marks:
                tag = {"b": "b", "i": "i", "s": "s", "u": "u"}.get(k)
                piece = (f"<{tag}>{piece}</{tag}>" if tag else
                         f'<span style="background-color:{HIGHLIGHTS.get(colour or "yellow", HIGHLIGHTS["yellow"])}">{piece}</span>')
        link = link_of(marks)
        if link:
            piece = f'<a href="{esc(link_href(link))}" style="color:{colours.colour("accent")}; text-decoration:none">{piece}</a>'
        out.append(piece)
    return "".join(out)


def heading_html(text: str) -> str:
    """A heading's text as HTML: its words, a link to a file in it (release 5.324) an anchor, as ``inline_html`` has one."""
    return "".join(f'<a href="{esc(link_href(t))}" style="color:{colours.colour("accent")}; text-decoration:none">{html.escape(w, quote=False)}</a>'
                   if t else html.escape(w, quote=False) for w, t in heading_segments(text))


def to_html(markup: str) -> str:
    """The markup as HTML, for the editor and the pages: a paragraph per line, and lists nested by level."""
    out: list[str] = []
    stack: list[list] = []  # open lists: [kind, li_open]

    def close_to(depth: int) -> None:
        while len(stack) > depth:
            kind, li_open = stack.pop()
            out.append(("</li>" if li_open else "") + f"</{kind}>")

    for line in markup.split("\n"):
        h = heading_of(line)
        if h:  # a heading (release 5.28): Qt's heading, a little larger than the text rather than its default sizes
            close_to(0)
            level = h[0]
            out.append(f'<h{level} style="margin-top:{8 if level == 1 else 6}px; margin-bottom:2px; font-size:{HEADING_SIZES[level]}; '
                       f'font-weight:600; white-space:pre-wrap">{heading_html(HEADING.match(line).group(2)) or "<br>"}</h{level}>')
            continue
        p = placed_of(line)
        if p:  # release 5.255: the window's own picture or file drawn, by its resource; a saved one in words
            close_to(0)
            inner = f'<img src="{esc(placed_url(p.kind, p.key))}">' if p.key else html.escape(placed_words(p), quote=False)
            out.append(f'<p style="margin:0; white-space:pre-wrap">{inner}</p>')
            continue
        line = text_of(line)
        m = LIST_LINE.match(line)
        if not m:
            close_to(0)
            out.append(f'<p style="margin:0; white-space:pre-wrap">{inline_html(line) or "<br>"}</p>')
            continue
        level, kind = len(m.group(1)) // 2, "ol" if m.group(3) else "ul"
        close_to(level + 1)
        if len(stack) == level + 1 and stack[-1][0] != kind:
            close_to(level)
        if len(stack) == level + 1 and stack[-1][1]:
            out.append("</li>")
            stack[-1][1] = False
        while len(stack) < level + 1:
            out.append(f'<{kind} style="margin-top:0; margin-bottom:0">')
            stack.append([kind, False])
        rest, check = line[m.end():], None if m.group(3) else CHECK.match(line, m.end())
        if check:  # a checklist line: Qt's list item with a box (release 5.26); ticked lines' words are grey (decision 91)
            done = check.group(1) in "xX"
            rest = line[check.end():]
            out.append(f'<li class="{"checked" if done else "unchecked"}" style="white-space:pre-wrap'
                       f'{"; color:" + colours.colour("ticked") if done else ""}">{inline_html(rest)}')
        else:
            out.append(f'<li style="white-space:pre-wrap">{inline_html(rest)}')
        stack[-1][1] = True
    close_to(0)
    return "".join(out)


def to_line_html(markup: str) -> str:
    """The markup as lines of HTML joined by ``<br>``, for text shown inside a paragraph (the raw text log): list items
    as indented bullets and numbers, and headings in bold."""
    out = []
    for line in markup.split("\n"):
        h = heading_of(line)
        if h:
            out.append(f"<b>{heading_html(HEADING.match(line).group(2))}</b>")
            continue
        p = placed_of(line)
        if p:  # a picture or a file among the words (release 5.255), in words
            out.append(html.escape(placed_words(p), quote=False))
            continue
        line = text_of(line)
        m = LIST_LINE.match(line)
        if m:
            marker, rest = f"{m.group(3)}." if m.group(3) else "•", line[m.end():]
            check = None if m.group(3) else CHECK.match(line, m.end())
            if check:
                marker, rest = ("☑" if check.group(1) in "xX" else "☐"), line[check.end():]
            out.append("&nbsp;" * (4 * (len(m.group(1)) // 2) + 1) + f"{marker}&nbsp;{inline_html(rest)}")
        else:
            out.append(inline_html(line))
    return "<br>".join(out)


def clip(markup: str, limit: int) -> str:
    """The first lines of the markup whose plain text comes to about ``limit`` characters, at least one line."""
    kept, size = [], 0
    for line in markup.split("\n"):
        if kept and size + len(to_plain(line)) > limit:
            break
        kept.append(line)
        size += len(to_plain(line)) + 1
    return "\n".join(kept)


def without_title_line(markup: str, title: str) -> str:
    """The markup without its first line when that line is just the capture's title (its first sentence), so the raw
    text log doesn't show it twice."""
    first, _, rest = markup.partition("\n")
    plain = re.sub(r"\.\Z", "", re.sub(r"\s+", " ", to_plain(first)).strip())
    return rest.lstrip("\n") if plain and plain == title.strip() else markup
