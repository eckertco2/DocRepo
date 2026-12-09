"""Pasting into the content text: lists from OneNote, Word and Outlook keep their bullets (mods log round 1, M0022).

The content text box is plain text. A list copied from OneNote has its bullets
only in the clipboard's HTML; its plain text has none. So when the HTML holds a
list, it's turned into plain text here: each item a "- item" line (numbered
items keep "1." and so on), indented two spaces a level. Word and Outlook mark
their list paragraphs with ``mso-list`` and put the bullet in a hidden span,
which is read the same way. Bullet characters at the start of plain-text lines
("•", "·", "▪" and so on) become "- " too.

Since release 5.249 (the design workspace's ``docs/mods/notes-tasks-plan.md``, release J) the formatted content text
reads Word's and Outlook's lists as HTML too: ``mso_lists_to_html`` makes their list paragraphs real nested lists first,
so their marks are kept, and ``pictures_in`` counts the pictures a paste of words leaves out.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

BLOCKS = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "blockquote", "pre", "dt", "dd", "section", "article"}
SKIP = {"style", "script", "head", "title", "xml"}
_SPACES = re.compile(r"[ \t\r\n ]+")
_MARKER = re.compile(r"\(?[0-9A-Za-z]{1,3}[.)]")  # "1.", "a)", "(iv)": a numbered item's own number


def has_list(html: str) -> bool:
    """Whether clipboard HTML holds a list: HTML list items, or Word's and Outlook's list paragraphs."""
    return bool(re.search(r"<li[\s>]|mso-list\s*:", html, re.I))


def has_mso_list(html: str) -> bool:
    """Whether clipboard HTML holds Word's or Outlook's list paragraphs, which aren't real lists in HTML. Release 5.7's
    formatted content text reads every other kind of HTML as it is (``rich_edit``), and these as release 5.1 does."""
    return bool(re.search(r"mso-list\s*:", html, re.I))


class _ListText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.prefix = ""
        self.lists: list[list] = []  # [tag, count] for each open <ul> or <ol>
        self.skip = 0
        self.marker: list[str] | None = None  # Word's hidden bullet text, inside <![if !supportLists]>
        self.indent = ""
        self.empty_block = False

    def flush(self) -> None:
        text = _SPACES.sub(" ", "".join(self.cur)).strip()
        if text:
            self.lines.append(self.prefix + text)
        elif self.empty_block:
            self.lines.append("")  # an empty paragraph is a blank line
        self.cur, self.prefix, self.empty_block = [], "", False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP:
            self.skip += 1
            return
        if tag in ("ul", "ol"):
            self.flush()
            start = dict(attrs).get("start") or "1"
            self.lists.append([tag, int(start) - 1 if start.isdigit() else 0])
        elif tag == "li":
            self.flush()
            kind = self.lists[-1] if self.lists else ["ul", 0]
            if kind[0] == "ol":
                kind[1] += 1
            self.prefix = "  " * max(len(self.lists) - 1, 0) + (f"{kind[1]}. " if kind[0] == "ol" else "- ")
        elif tag in ("p", "div"):
            self.flush()
            level = re.search(r"mso-list\s*:\s*\S+\s+level(\d+)", dict(attrs).get("style") or "", re.I)
            self.indent = "  " * (int(level.group(1)) - 1) if level else ""
            self.prefix = self.indent + "- " if level else ""
            self.empty_block = not level
        elif tag in BLOCKS:
            self.flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP:
            self.skip = max(self.skip - 1, 0)
        elif tag in ("ul", "ol"):
            self.flush()
            if self.lists:
                self.lists.pop()
        elif tag == "li" or tag in BLOCKS:
            self.flush()

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.marker is not None:
            self.marker.append(data)
        else:
            self.cur.append(data)

    def _list_marker(self, text: str) -> None:
        d = text.strip().lower()
        if d.startswith("[if !supportlists]") or d.startswith("if !supportlists"):
            self.marker = []
        elif d in ("[endif]", "endif") and self.marker is not None:
            mark = _SPACES.sub("", "".join(self.marker))
            if _MARKER.fullmatch(mark):
                self.prefix = self.indent + mark + " "
            self.marker = None

    def handle_comment(self, data: str) -> None:  # <!--[if !supportLists]-->
        self._list_marker(data)

    def unknown_decl(self, data: str) -> None:  # <![if !supportLists]>
        self._list_marker(data)


def html_to_text(html: str) -> str:
    """Clipboard HTML as plain text, with each list item on its own "- " or "1. " line."""
    parser = _ListText()
    parser.feed(html)
    parser.close()
    parser.flush()
    text = "\n".join(parser.lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n")


# ---- Word's and Outlook's lists as real lists (release 5.249, the design workspace's docs/mods/notes-tasks-plan.md,
# release J: decision 1114) ----
#: A paragraph of Word's or Outlook's HTML: its attributes and what's in it. Their paragraphs hold no paragraph.
_PARAGRAPH = re.compile(r"<p\b([^>]*)>(.*?)</p\s*>", re.I | re.S)
#: A list paragraph's list and level, in its style: ``mso-list:l0 level2 lfo1``.
_MSO_LEVEL = re.compile(r"mso-list\s*:\s*(l\d+)\s+level(\d+)", re.I)
#: The bullet or number Word writes before a list paragraph's words, for browsers that don't know its lists: between
#: ``<![if !supportLists]>`` and ``<![endif]>``, or the same in comments, ``<!--[if !supportLists]-->``.
_SUPPORT_LISTS = re.compile(r"<!(?:--)?\[if\s+!supportLists\]\s*(?:--)?>(.*?)<!(?:--)?\[endif\]\s*(?:--)?>", re.I | re.S)
#: The same marker without the condition round it: a span Word tells its own reader to skip.
_IGNORE_SPAN = re.compile(r"<span\b[^>]*mso-list\s*:\s*Ignore[^>]*>", re.I)
_SPAN_TAG = re.compile(r"<(/?)span\b[^>]*>", re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _ignored_span(inner: str) -> tuple[str, str]:
    """A list paragraph's words without the ``mso-list:Ignore`` span that holds its marker, and that span's HTML."""
    m = _IGNORE_SPAN.search(inner)
    if not m:
        return inner, ""
    depth, at = 1, len(inner)
    for tag in _SPAN_TAG.finditer(inner, m.end()):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            at = tag.end()
            break
    return inner[:m.start()] + inner[at:], inner[m.start():at]


def _without_marker(inner: str) -> tuple[str, str]:
    """A list paragraph's words as HTML, without the bullet or number Word wrote before them, and that marker's text
    ("·", "o", "1.", "a)")."""
    m = _SUPPORT_LISTS.search(inner)
    if m:
        inner, marker = inner[:m.start()] + inner[m.end():], m.group(1)
    else:
        inner, marker = _ignored_span(inner)
    words = html.unescape(re.sub(r"<[^>]*>", "", _COMMENT.sub("", marker)))
    return inner, _SPACES.sub("", words)


def _nested(run: list[tuple[str, int, str, str]]) -> str:
    """A run of list paragraphs, each (its list, its level, "ul" or "ol", its words as HTML), as nested HTML lists. A new
    list at the left, or a change between bullets and numbers at a level, starts a new list there."""
    out: list[str] = []
    stack: list[list] = []  # the open lists: [kind, list, whether an item is open]

    def close_to(depth: int) -> None:
        while len(stack) > depth:
            kind, _, open_item = stack.pop()
            out.append(("</li>" if open_item else "") + f"</{kind}>")

    for list_id, level, kind, inner in run:
        level = max(1, level)
        close_to(level)
        if len(stack) == level and (stack[-1][0] != kind or (level == 1 and stack[-1][1] != list_id)):
            close_to(level - 1)
        if len(stack) == level and stack[-1][2]:
            out.append("</li>")
            stack[-1][2] = False
        while len(stack) < level:
            out.append(f"<{kind}>")
            stack.append([kind, list_id, False])
        out.append(f"<li>{inner}")
        stack[-1][2] = True
    close_to(0)
    return "".join(out)


def mso_lists_to_html(raw: str) -> str:
    """Clipboard HTML with Word's and Outlook's list paragraphs (``mso-list``, their bullet in a hidden span) made real
    nested lists, ``<ul>`` or ``<ol>`` by their marker, so they're read as any other HTML is, with their bold, italic,
    highlights and links kept. Everything else is left as it was; HTML with no such paragraph comes back unchanged."""
    if not has_mso_list(raw):
        return raw
    out: list[str] = []
    run: list[tuple[str, int, str, str]] = []
    at = run_start = run_end = 0
    for m in _PARAGRAPH.finditer(raw):
        level = _MSO_LEVEL.search(m.group(1))
        if not level:
            continue  # a paragraph that isn't a list's: left as it is, and it ends a run
        if run and _COMMENT.sub("", raw[run_end:m.start()]).strip():
            out += [raw[at:run_start], _nested(run)]
            at, run = run_end, []
        if not run:
            run_start = m.start()
        inner, marker = _without_marker(m.group(2))
        run.append((level.group(1).lower(), int(level.group(2)), "ol" if _MARKER.fullmatch(marker) else "ul", inner))
        run_end = m.end()
    if run:
        out += [raw[at:run_start], _nested(run)]
        at = run_end
    out.append(raw[at:])
    return "".join(out)


class _Pictures(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.count = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "img":
            self.count += 1


def pictures_in(raw: str) -> int:
    """How many pictures clipboard HTML shows among its words (release 5.249, decision 1114): its ``<img>`` tags. Word's
    second copy of each, for its own reader, is in a comment and isn't counted."""
    if not raw or "<img" not in raw.lower():
        return 0
    reader = _Pictures()
    reader.feed(raw)
    reader.close()
    return reader.count


_META = re.compile(r"<meta\b[^>]*>", re.I)
_ATTRIBUTE = re.compile(r"""\b(name|content)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I)
#: The programs whose copy is a drawing, as their HTML's Generator names them (release 5.255, decision 1109).
DRAWING_PROGRAMS = ("Microsoft PowerPoint", "Microsoft Visio")


def is_drawing(raw: str) -> bool:
    """Whether clipboard HTML is a drawing's (release 5.255, the design workspace's ``docs/mods/notes-tasks-plan.md``,
    release G: decision 1109): a shape copied from PowerPoint or Visio, whose HTML has ``<meta name=Generator
    content="Microsoft PowerPoint 15">`` or Visio's. Word's, Outlook's and Excel's copies name their own program, and
    paste as words."""
    if not raw or "generator" not in raw.lower():
        return False
    for tag in _META.findall(raw[:20000]):  # the head comes first
        found = {m.group(1).lower(): next(v for v in m.groups()[1:] if v is not None) for m in _ATTRIBUTE.finditer(tag)}
        if found.get("name", "").lower() == "generator" and found.get("content", "").strip().startswith(DRAWING_PROGRAMS):
            return True
    return False


_BULLET_LINE = re.compile(r"^([ \t]*)(?:[•·▪◦‣§●○■□➢➤✓]|o(?=\t))[ \t ]+", re.M)


def bullets_to_dashes(text: str) -> str:
    """Plain text with bullet characters starting its lines ("•\\tItem") as "- Item", two spaces for each tab before it."""
    return _BULLET_LINE.sub(lambda m: m.group(1).replace("\t", "  ") + "- ", text)


# ---- a link copied with its name (release 5.66, round 6's decision 319) ----
class _Anchors(HTMLParser):
    """The clipboard HTML's links, each with its words, and whether there are any words outside them."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.href: str | None = None
        self.words: list[str] = []
        self.outside = False
        self.skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in SKIP:
            self.skip += 1
        elif tag == "a":
            self.href = dict(attrs).get("href") or ""
            self.words = []

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.href is not None:
            self.links.append((self.href, _SPACES.sub(" ", "".join(self.words)).strip()))
            self.href = None

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.href is not None:
            self.words.append(data)
        elif data.strip():
            self.outside = True


def lone_link(html: str) -> tuple[str, str] | None:
    """When a paste is one link and nothing else, as SharePoint's, OneDrive's, Teams' and Outlook's Copy link put it on the
    clipboard (the file's name, linked to its address): (the address, its name). A Safe Links address is unwrapped.
    None for anything else, including a link inside other words, which the formatted paste spells out."""
    from docrepo.layer0 import unwrap

    if not html or "<a" not in html.lower():
        return None
    reader = _Anchors()
    reader.feed(html)
    reader.close()
    hrefs = {unwrap(href)[0] for href, _ in reader.links if href.strip()}
    if reader.outside or len(hrefs) != 1:
        return None
    address = hrefs.pop()
    name = next((words for _, words in reader.links if words), "")
    return address, ("" if name == address else name)


def link_words(html: str) -> dict[str, str]:
    """Each link in some HTML with the words it's shown with, {address: words}, a Safe Links address unwrapped: what a
    browser puts on a link it drags (release 5.204, decision 908). A link shown only by its address has no words."""
    from docrepo.layer0 import unwrap

    if not html or "<a" not in html.lower():
        return {}
    reader = _Anchors()
    reader.feed(html)
    reader.close()
    out: dict[str, str] = {}
    for href, words in reader.links:
        address = unwrap(href)[0] if href.strip() else ""
        if address and words and words != address and not out.get(address):
            out[address] = words
    return out
