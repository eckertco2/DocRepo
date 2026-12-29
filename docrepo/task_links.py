"""A task's links in one place (release 5.67, round 6's items 88 and 90, decisions 316, 317 and 320).

What counts (decision 317): the task's reference fields that have a link address in Settings, its link and folder
documents (from its captures, Add link, and email layer 0's kept links), and the web addresses in its notes page's
words, each once. A subtask's are on its own page, and in the Task view, which covers subtasks.

The order, as mocked and approved: reference fields first, then the task's pinned links, then the newest. The task
page shows the first ``SHOWN``, then a button to the Task view, whose Link type lists the link documents.

Since release 5.270 (the file navigation plan's decision 1322) a link document is named by ``links.document_lines``: the
name the owner gave it with Rename…, what its address names, their description, the title it came with less its app's
tail, then where it is; its second line says its type and app, and its mark is its file's type or its app's.

Since release 5.204 (decisions 906 to 908) a link is named for what it is: a link document by ``links.link_lines``
(its name read from its address unless it was given one, the owner's description under it), and an address in a note's
words by the label it was written with on its line ("Pump spec <https://…>", or "Pump spec: https://…"), else by what
its address says it is. Since release 5.257 (release I, decision 1112) a link shown as its words, ``<a href="…">Pump
spec</a>``, is named by its words; a path linked that way isn't a web link, and stays out of the Links group.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from docrepo import markup, notes_page
from docrepo.links import ADDRESS, display_name, document_lines, is_folder, is_link, link_type, read_address, reference_link, short_name
from docrepo.model import Model
from docrepo.text import is_file_line

#: The Links group's rows on the task page before its button to the Task view (decision 316).
SHOWN = 5

#: A label and its address in angle brackets after it, as a link pasted or dropped inside words is written (decision 319).
_BRACKETED = re.compile(r"([^<>]*?)\s*<(https?://[^\s<>\"]+)>")
#: A line that is a label, a colon and an address: "Crane vendor's booking page: https://…".
_COLON = re.compile(r"^(.*?[^\s:])\s*:\s+(https?://[^\s<>\"]+)$")
#: What every web address holds (``links.ADDRESS``, ``markup.is_web``): a page or line without it has none, and isn't read
#: line by line (release 5.278, which reads every subtask's notes for the parent's Links group).
_HTTP = re.compile("http", re.IGNORECASE)
#: What's taken off a label's ends: spaces, dashes, colons and the like that only part it from its address.
_LABEL_ENDS = " \t-–—:·|,;\"'“”"


@dataclass(frozen=True)
class TaskLink:
    """One of a task's links: ``kind`` is "reference" (a reference field's link), "link" or "folder" (a document), or
    "text" (an address in its notes page's words). ``second``: a link document's line under its name, when it isn't
    its host: the owner's description (release 5.204, decision 907)."""

    kind: str
    name: str
    address: str
    document: str | None = None
    at: str = ""
    pinned: bool = False
    second: str = ""

    @property
    def mark(self) -> str:
        """A link document's type mark (release 5.270, decision 1322): its file's type or its app's (``links.link_type``);
        "" for any other link, which keeps the link mark it had ("as now", the plan says), and for a reference, a folder or an
        address in a note's words, which keep their own marks."""
        kind = link_type(self.address) if self.kind == "link" else ""
        return "" if kind == "link" else kind

    @property
    def where(self) -> str:
        """What the row says after the name: the host (or the owner's description in its place), "In a note" and the
        host, or Folder."""
        if self.kind == "folder":
            return "Folder"
        host = urlsplit(self.address).hostname or ""
        return f"In a note · {host}" if self.kind == "text" else self.second or host

    @property
    def opens(self) -> str:
        """Where it opens, for its tooltip: before the click, the whole address (decision 314)."""
        return f"Opens in File Explorer: {self.address}" if self.kind == "folder" else f"Opens in your browser: {self.address}"


def _label(words: str, address: str) -> str:
    """A label as it's listed: on one line, its ends tidied, and nothing when it's only the address again."""
    label = short_name(words.strip(_LABEL_ENDS))
    return "" if not label or label == address or ADDRESS.fullmatch(label) else label


def linked_words(line: str) -> list[tuple[str, str]]:
    """The links shown as their words in a line of markup (release 5.257), each (address, its words), in order: a web
    address or a path."""
    out: list[list[str]] = []
    last = ""
    for part, marks, _ in markup._segments(line):
        link = markup.link_of(marks)
        link = "" if markup.is_file(link) else link  # a link to a file DocRepo keeps is no address (release 5.324)
        if link and link == last:
            out[-1][1] += part
        elif link:
            out.append([link, part])
        last = link
    return [(a, w) for a, w in out]


def addresses_of(line: str) -> list[str]:
    """The web addresses in a line of markup's words, in order: a link's shown as its words (release 5.257), and each one
    written out, read from the line's words with their escapes undone."""
    out: list[str] = []
    for part, marks, _ in markup._segments(line):
        link = markup.link_of(marks)
        if link and not markup.is_file(link):
            if markup.is_web(link):
                out.append(link)
            continue
        out += ADDRESS.findall(part)
    return out


def _unlinked(line: str) -> str:
    """A line of markup with each link's words a ``>``, so a label before an address in angle brackets starts after the
    link, as it starts after an address."""
    if "<a href=" not in line:
        return line
    return markup.marks_text([(">" if markup.link_of(m) else markup.escape_inline(t), frozenset(k for k in m if k in markup.MARKS), c)
                              for t, m, c in markup._segments(line)])


def labels_in(line: str) -> dict[str, str]:
    """The labels a notes line gives its addresses (release 5.204, decision 908): a link's own words (release 5.257,
    ``<a href="https://…">Pump spec</a>``); the words before an address in angle brackets ("Pump spec <https://…>"), back
    to the line's start or the address before; or, on a line that is a label, a colon and an address, the words before
    the colon. Read from the line's plain text, without its list marker or box."""
    out: dict[str, str] = {}
    for address, words in linked_words(line):
        label = _label(words, address) if markup.is_web(address) else ""
        if label and address not in out:
            out[address] = label
    plain = markup.to_plain(_unlinked(line))
    m = markup.LIST_LINE.match(plain)
    plain = plain[m.end():] if m else plain
    plain = markup.CHECK.sub("", plain, count=1) if markup.CHECK.match(plain) else plain
    found = [(m.group(2), m.group(1)) for m in _BRACKETED.finditer(plain)]
    colon = _COLON.match(plain.strip())
    for raw, words in found or ([(colon.group(2), colon.group(1))] if colon else []):
        a = read_address(raw, one=False)
        label = _label(words, a.value) if a.kind == "link" else ""
        if label and a.value not in out:
            out[a.value] = label
    return out


def labelled_addresses(page: str) -> list[tuple[str, str]]:
    """The web addresses in a notes page's words, each once with the label it was written with ("" for none): not its
    file lines, which are documents, nor a link on a line of its own, which is one too. Each tidied as
    ``links.read_address`` tidies a link."""
    out: dict[str, str] = {}
    if not _HTTP.search(page or ""):
        return []
    for line in notes_page.lines_of(page):
        if line.kind not in ("text", "row") or not _HTTP.search(line.text) or is_file_line(line.text.strip()):
            continue
        labels = labels_in(line.text) if "http" in line.text else {}
        for raw in addresses_of(line.text):
            a = read_address(raw, one=False)
            if a.kind == "link" and not out.get(a.value):
                out[a.value] = labels.get(a.value, "")
    return list(out.items())


def addresses_in(page: str) -> list[str]:
    """The web addresses in a notes page's words (``labelled_addresses`` without their labels)."""
    return [address for address, _ in labelled_addresses(page)]


def links_of(model: Model, task_id: str, reference_links: Mapping[str, str] | None = None) -> list[TaskLink]:
    """The task's links, in the Links group's order. ``reference_links``: Settings' link address for each reference field."""
    t = model.task(task_id)
    out: list[TaskLink] = []
    seen: set[str] = set()

    def add(x: TaskLink) -> None:
        if x.address not in seen:
            seen.add(x.address)
            out.append(x)

    for name, value in t.references.items():
        address = reference_link((reference_links or {}).get(name), value)
        if address:
            add(TaskLink("reference", f"{name} {value}", address))
    pinned = set(model.pins.get(task_id, []))
    found: list[TaskLink] = []
    for c in model.notes_of(task_id):
        for doc_id in c.document_ids:
            d = model.documents.get(doc_id)
            if d is None or not d.original:
                continue
            if is_link(d.original):
                address = d.original.strip()
                name, second = document_lines(d)  # its name and second line (release 5.270, decision 1322)
                host = urlsplit(address).hostname or ""
                found.append(TaskLink("link", name, address, doc_id, c.saved, doc_id in pinned, "" if second == host else second))
            elif is_folder(d.original):
                found.append(TaskLink("folder", d.name, d.original, doc_id, c.saved, doc_id in pinned))
    found.sort(key=lambda x: x.at, reverse=True)
    found.sort(key=lambda x: not x.pinned)  # stable: the pinned first, each part newest first
    for x in found:
        add(x)
    for address, label in labelled_addresses(model.pages.get(task_id, "")):
        add(TaskLink("text", label or display_name(address), address))
    return out


def all_documents(links: list[TaskLink]) -> bool:
    """Whether every link is a document, so the Task view's Link type lists them all (decision 323)."""
    return all(x.document for x in links)
