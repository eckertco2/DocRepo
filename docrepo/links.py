"""Links as files (mods log round 1, M0001): a web or SharePoint link kept as a document.

A link on a line of its own in the content text, or added with Add link…, gets a
file row like a file path, and is kept as a document whose original is the link.
DocRepo only keeps the address: it never fetches a link (the app makes no network
connections), so a link has no extracted text, and it never opens one in the
browser. The browse tool's Copy link puts it on the clipboard.

Since release 5.66 (round 6's item 89) an address is read the same way wherever it
comes from (``read_address``): what came round it is taken off, ``www.`` gets
``https://``, a ``file:`` address is the path it names, and anything else says
why it isn't kept. A folder is kept too, as a document whose original ends in
``\\`` (decision 318): DocRepo keeps where it is and reads nothing in it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlsplit

#: A line that is only a web link: http or https, with no spaces.
LINK_LINE = re.compile(r"^https?://[^\s<>\"]+$", re.IGNORECASE)
#: A web address inside words, such as in a note (release 5.67): tidied with ``read_address`` before it's used.
ADDRESS = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
_FILE_NAME = re.compile(r"^[^/\\]+\.[A-Za-z0-9]{1,5}$")
NAME_CHARS = 100
#: Why a link has no text, as the document page shows it.
NO_TEXT = "it's a link, and DocRepo never fetches links: it only opens one in your browser when you click it"
#: Why a folder has no text (release 5.66).
FOLDER_TEXT = "it's a folder: DocRepo keeps where it is, and reads nothing in it"
#: What DocRepo keeps, for the messages that say why something isn't kept.
KEEPS = "DocRepo keeps web links (http or https), files and folders"

_WEB = re.compile(r"^(?:https?://|www\.)", re.IGNORECASE)
_SCHEME = re.compile(r"^([a-z][a-z0-9+.-]+):", re.IGNORECASE)  # two letters at least, so C: is a drive
_PATH = re.compile(r"^(?:\\\\[^\\\s]|[A-Za-z]:[\\/])")
_WRAPS = (('"', '"'), ("<", ">"), ("'", "'"), ("“", "”"))


def is_link(original: str | None) -> bool:
    """True for a document's original, or a line of text, that is a web link rather than a file path."""
    return bool(original and LINK_LINE.match(original.strip()))


def is_folder(original: str | None) -> bool:
    """True for a document's original that is a folder: a path ending in ``\\`` (release 5.66)."""
    return bool(original) and original.endswith("\\") and not is_link(original)


def keeps_no_text(original: str | None) -> bool:
    """A link or a folder: kept by where it is, with no text, no saved file and nothing to extract."""
    return is_link(original) or is_folder(original)


def folder_original(path: str) -> str:
    """A folder's path as its document keeps it, with one ``\\`` at the end."""
    return path.rstrip("\\/") + "\\"


def link_name(url: str) -> str:
    """How a link is listed: the file it points to when its address names one ("Pump spec.docx", from SharePoint's
    ``file=`` or else the path's last part), else its host ("example.sharepoint.com")."""
    parts = urlsplit(url.strip())
    candidates = [*parse_qs(parts.query).get("file", []), unquote(parts.path.rstrip("/").rpartition("/")[2])]
    name = next((c.strip() for c in candidates if _FILE_NAME.match(c.strip())), "") or parts.hostname or url.strip()
    return name if len(name) <= NAME_CHARS else name[: NAME_CHARS - 1].rstrip() + "…"


def short_name(name: str) -> str:
    """A name a link was copied with, on one line and no longer than a link's own name may be."""
    name = " ".join((name or "").split())
    return name if len(name) <= NAME_CHARS else name[: NAME_CHARS - 1].rstrip() + "…"


# ---- a link's name read from its address, and its two lines (release 5.204, decisions 906 and 907) ----
#: Pages that are the program rather than the file or page it shows: their names say nothing about what the link is.
_APP_PAGES = frozenset({"onenote.aspx", "home.aspx", "doc.aspx", "allitems.aspx"})
#: The site a SharePoint address is on: /sites/Ops/… or /teams/Ops/….
_SITE = re.compile(r"/(?:sites|teams)/([^/]+)", re.IGNORECASE)
#: Words DocRepo writes as a description left empty (``save.default_description``), as ``notes_page.made_up`` reads them.
_MADE_UP = tuple(f" – {how} {kind} – " for how in ("Attached", "Pasted") for kind in ("picture", "document", "link", "folder"))


def _app_page(path: str) -> bool:
    """A path whose last part is an app page: any page in SharePoint's ``_layouts`` or a library's ``Forms``, OneNote.aspx,
    Home.aspx, Doc.aspx and AllItems.aspx, and a OneNote section file (``.one``), which is read for its page instead."""
    parts = [p.lower() for p in path.split("/") if p]
    if not parts:
        return False
    last = parts[-1]
    if last.endswith(".one"):
        return True
    return last.endswith(".aspx") and (last in _APP_PAGES or "_layouts" in parts[:-1] or (len(parts) > 1 and parts[-2] == "forms"))


def _onenote_target(value: str) -> str:
    """OneNote's ``wd=target(Section.one|…/Page title|…/)``: the page's title, else the section's name without ``.one``."""
    inner = value.strip()
    if not inner.lower().startswith("target(") or not inner.endswith(")"):
        return ""
    # A title's own / and | are written \/ and \|: kept aside while the parts are split.
    inner = inner[len("target("):-1].replace("\\/", "\u0000").replace("\\|", "\u0001").replace("\\)", ")")

    def back(text: str) -> str:
        return text.replace("\u0000", "/").replace("\u0001", "|").strip()

    parts = inner.split("|")
    page = back(parts[1].split("/", 1)[1]) if len(parts) > 1 and "/" in parts[1] else ""
    section = back(parts[0].rstrip("/").rpartition("/")[2])
    return page or (section[:-4].strip() if section.lower().endswith(".one") else section)


def _read_name(url: str) -> str:
    """What an address says it is, in the order 906 tries: SharePoint's ``file=``; the path's last part when it's a file
    and not an app page (a site page without its ".aspx"); OneNote's page or section in ``wd=target(…)``; the last part of
    ``id=``, a library's server-relative path; a OneNote section file's page, named after its ``#``, else the section's own
    name; the site in /sites/…/; then the host."""
    parts = urlsplit(url.strip())
    query = parse_qs(parts.query)
    path = unquote(parts.path)
    last = path.rstrip("/").rpartition("/")[2].strip()
    found = next((f.strip() for f in query.get("file", []) if _FILE_NAME.match(f.strip())), "")
    if not found and _FILE_NAME.match(last) and not _app_page(path):
        found = last[:-5] if last.lower().endswith(".aspx") else last
    found = found or next((n for n in (_onenote_target(v) for v in query.get("wd", [])) if n), "")
    found = found or next((p.rstrip("/").rpartition("/")[2].strip() for p in query.get("id", []) if p.startswith("/")), "")
    if not found and last.lower().endswith(".one"):  # OneNote's Copy link to a page: Section.one#Page title&section-id=…
        page = unquote(parts.fragment).split("&", 1)[0].strip()
        found = page if page and "=" not in page else last[:-4].strip()
    site = _SITE.search(path)
    return found or (site.group(1).strip() if site else "") or parts.hostname or url.strip()


def display_name(url: str, stored: str | None = None) -> str:
    """How a link is listed (release 5.204, decision 906): the name it was given (by the owner, or the words it was pasted
    or dropped with) when it has one, else what its address says it is. ``stored`` is DocRepo's own when it's what
    ``link_name`` makes of the address, so a link kept before 5.204 lists by its better name without its record being
    rewritten. An address alone (``stored`` None or "", as in a note's words) is read for its name too."""
    if stored and stored.strip() and stored != link_name(url):
        return stored
    name = " ".join(_read_name(url).split())
    return name if len(name) <= NAME_CHARS else name[: NAME_CHARS - 1].rstrip() + "…"


def own_words(description: str | None, name: str) -> str:
    """A link's or folder's description when it's the owner's words, on one line; "" when it's empty or one DocRepo made up
    ("Rigging plan – Attached link – OneNote.aspx", or the name alone), as ``notes_page.made_up`` tells them."""
    d, name = " ".join((description or "").split()), " ".join((name or "").split())
    if not d or d == name or any(f"{made}{name}" in d for made in _MADE_UP):
        return ""
    return d


def link_lines(original: str, stored: str | None, description: str | None) -> tuple[str, str]:
    """A link document's first and second lines wherever it's listed (release 5.204, decisions 906 and 907): its name
    (``display_name``) and its host. The owner's description, when there is one, takes the host's place; when the name is
    only the host, the description is the first line and the host stays under it."""
    address = (original or "").strip()
    name, host = display_name(address, stored), urlsplit(address).hostname or ""
    words = own_words(description, stored or "")
    if not words:
        return name, host
    return (short_name(words), host) if name == host else (name, words)


def folder_name(original: str) -> str:
    """How a folder is listed: its own name, or the whole path for a drive or a share."""
    path = original.rstrip("\\")
    return path.rpartition("\\")[2] if path.count("\\") > (3 if path.startswith("\\\\") else 0) else path + "\\"


# ---- reading an address as typed, pasted or dropped (release 5.66) ----
@dataclass(frozen=True)
class Address:
    """What some text is as an address: ``kind`` "link" (a web link), "path" (a file or folder, not yet looked for), or
    "refused", with ``why`` in words."""

    kind: str
    value: str = ""
    why: str = ""


def _unwrap(text: str) -> str:
    """Quotes and angle brackets round an address taken off, as often as they're there."""
    t = text.strip()
    while len(t) > 1 and any(t.startswith(a) and t.endswith(b) for a, b in _WRAPS):
        t = t[1:-1].strip()
    return t


def _trim_end(url: str) -> str:
    """A full stop, comma, semicolon, colon, ! or ? after a web link taken off, and a closing bracket that has no opening
    one in the address: they belong to the sentence it was in."""
    while url:
        last = url[-1]
        if last in ".,;:!?'\"":
            url = url[:-1]
        elif last in ")]" and url.count({")": "(", "]": "["}[last]) < url.count(last):
            url = url[:-1]
        else:
            break
    return url


def file_url_path(url: str) -> str | None:
    """The path a ``file:`` address names: ``file:///C:/Docs/a%20b.pdf`` is ``C:\\Docs\\a b.pdf``, and
    ``file://server/share/a.pdf`` is ``\\\\server\\share\\a.pdf``. None when it names no drive or share."""
    parts = urlsplit(url.strip())
    path = unquote(parts.path)
    if parts.netloc and parts.netloc.lower() != "localhost":
        return "\\\\" + parts.netloc + path.replace("/", "\\")
    path = path.lstrip("/")
    return path.replace("/", "\\") if re.match(r"^[A-Za-z]:(?:/|$)", path) else None


def read_address(text: str, one: bool = True) -> Address:
    """What ``text`` is as an address. ``one``: it's a box for one address (the landing row, Add link), so an http or
    https address's spaces are its own and become %20; elsewhere a line with a space in it is words.

    OneNote's Copy link brings two lines, a web link and an ``onenote:`` one: the web link is taken (decision 321)."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return Address("refused", why="There's no link or path to add.")
    if len(lines) > 1:
        webs = [_unwrap(line) for line in lines if _WEB.match(_unwrap(line))]
        if not webs:
            return Address("refused", why="That's more than one line. Add one link or path at a time.")
        lines = webs[:1]
    t = _unwrap(lines[0])
    if t.lower().startswith("www."):
        t = "https://" + t
    if re.match(r"^https?://", t, re.IGNORECASE):
        t = _trim_end(t)
        if one:
            t = re.sub(r"\s", "%20", t)
        if LINK_LINE.match(t) and urlsplit(t).hostname:
            return Address("link", t)
        return Address("refused", why="That link has a space or a character a link can't have. " + KEEPS + ".")
    if t.lower().startswith("file:"):
        path = file_url_path(t)
        return Address("path", path) if path else Address("refused", why="That file: address doesn't name a drive or a share.")
    if _PATH.match(t):
        return Address("path", t.replace("/", "\\") if re.match(r"^[A-Za-z]:/", t) else t)
    scheme = _SCHEME.match(t)
    if scheme:
        return Address("refused", why=f"That's a {scheme.group(1).lower()}: link. {KEEPS}.")
    return Address("refused", why="That isn't a link or a path: a link starts with http://, https:// or www., and a path with a "
                                  "drive (C:\\) or \\\\server.")


#: A link address typed with no http:// or https:// (release 5.134, decision 546): a server's name, with its port if it has
#: one, then a / or a ?, as "intranet/record?" or "records.example.com/view?id=" are typed in a browser's address bar.
_BARE_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*(?::\d+)?[/?]")


def full_template(template: str | None) -> str:
    """A reference field's link address with its http:// or https:// in front (release 5.134, decision 546). One typed
    without them is read as a browser's address bar reads it: a server's name and a / take http://
    ("intranet/record?" is http://intranet/record?), and www. takes https://, as Add link gives it. Anything else, such
    as a path or a mailto: address, is left as it was, for ``check_link_template`` to refuse."""
    t = (template or "").strip()
    if not t or re.match(r"^https?://", t, re.IGNORECASE):
        return t
    if t.lower().startswith("www."):
        return "https://" + t
    return "http://" + t if _BARE_HOST.match(t) else t


def reference_link(template: str | None, value: str | None) -> str:
    """A reference field's link (release 5.67, round 6's decision 320): its value put into the link address Settings
    gives the field, where ``{}`` is or at the end, encoded as an address needs. "" when either is empty, or what they
    make isn't a web link. Since release 5.134 an address typed with no http:// or https:// gets one (``full_template``)."""
    template, value = full_template(template), (value or "").strip()
    if not template or not value:
        return ""
    v = quote(value, safe="")
    made = template.replace("{}", v) if "{}" in template else template + v
    return made if LINK_LINE.match(made) and urlsplit(made).hostname else ""


def check_link_template(template: str) -> str:
    """Why a reference field's link address can't be used, in words, or "" when it can: it must be an http or https
    address, or a server's name and a / that takes http:// (release 5.134), with ``{}`` where the value goes or the value
    going at its end."""
    t = full_template(template)
    if not t:
        return ""
    if not re.match(r"^https?://", t, re.IGNORECASE):
        return "starts with http://, https:// or a server's name and a /"
    if t.count("{}") > 1:
        return "has {} once at most"
    if not reference_link(t, "1234"):
        return "is a web address with no spaces"
    return ""


def link_of_line(line: str) -> str | None:
    """The web link a line of the content text is, tidied, or None: a link on a line of its own, with or without angle
    brackets round it or a full stop after it, or one starting www. A line with a space in it is words."""
    t = _unwrap(line)
    if not _WEB.match(t):
        return None
    a = read_address(t, one=False)
    return a.value if a.kind == "link" else None
