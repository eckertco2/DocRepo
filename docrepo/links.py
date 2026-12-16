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
#: A web page's own extensions (release 5.270, decision 1322's "a file, not an app page"): a last part with one of these is
#: a page of the site's program, never a file. An ``.aspx`` is named only as a site page (``_site_page``).
_WEB_PAGES = frozenset({"aspx", "asp", "jsp", "php", "htm", "html", "shtml", "cfm", "cgi", "do", "action"})
#: The folders a SharePoint site page is kept in, case aside, and the pages there that are a site's home, which name nothing.
_PAGE_FOLDERS = frozenset({"sitepages", "pages"})
_HOME_PAGES = frozenset({"default", "home"})
#: The site a SharePoint address is on: /sites/Ops/… or /teams/Ops/….
_SITE = re.compile(r"/(?:sites|teams)/([^/]+)", re.IGNORECASE)
#: Words DocRepo writes as a description left empty (``save.default_description``), as ``notes_page.made_up`` reads them.
_MADE_UP = tuple(f" – {how} {kind} – " for how in ("Attached", "Pasted") for kind in ("picture", "document", "link", "folder"))


def _a_file(part: str) -> bool:
    """A last part, or a ``file=``, that is a file (decision 1322's rule 1): a name and an extension with a letter in it that
    isn't a web page's (``_WEB_PAGES``) or a OneNote section's (``.one``, read for its page instead). An unknown document
    type (``.dwg``) is a file; "v1.2.3", "policy.jsp" and "DispForm.aspx" aren't."""
    part = part.strip()
    if not _FILE_NAME.match(part):
        return False
    ext = part.rpartition(".")[2].lower()
    return any(c.isalpha() for c in ext) and ext not in _WEB_PAGES and ext != "one"


def _site_page(path: str) -> bool:
    """A path whose last part is a SharePoint site page: an ``.aspx`` in a ``SitePages`` or ``Pages`` folder, case aside,
    that isn't the site's home (``default.aspx``, ``Home.aspx``), outside ``_layouts``. Any other ``.aspx`` is the program
    rather than what it shows, and names nothing: a list's forms (DispForm, EditForm, NewForm), a library's views
    (AllItems), a site's ``default.aspx``, OneDrive's edit.aspx and view.aspx, Doc.aspx and OneNote.aspx."""
    parts = [p.strip().lower() for p in path.split("/") if p.strip()]
    if len(parts) < 2 or "_layouts" in parts or not _FILE_NAME.match(parts[-1]) or not parts[-1].endswith(".aspx"):
        return False
    return parts[-2] in _PAGE_FOLDERS and parts[-1][:-5].strip() not in _HOME_PAGES


def _onenote_parts(value: str) -> tuple[str, str]:
    """OneNote's ``wd=target(Section.one|…/Page title|…/)``: (the page's title, the section's name without ``.one``), ""
    for either it doesn't hold."""
    inner = value.strip()
    if not inner.lower().startswith("target(") or not inner.endswith(")"):
        return "", ""
    # A title's own / and | are written \/ and \|: kept aside while the parts are split.
    inner = inner[len("target("):-1].replace("\\/", "\u0000").replace("\\|", "\u0001").replace("\\)", ")")

    def back(text: str) -> str:
        return text.replace("\u0000", "/").replace("\u0001", "|").strip()

    parts = inner.split("|")
    page = back(parts[1].split("/", 1)[1]) if len(parts) > 1 and "/" in parts[1] else ""
    section = back(parts[0].rstrip("/").rpartition("/")[2])
    return page, (section[:-4].strip() if section.lower().endswith(".one") else section)


# ---- a link named for what it is (release 5.270, the design workspace's docs/mods/file-navigation-plan.md, decision 1322,
# amending 906 and 907): its name, its second line and its mark, worked out when it's listed, so no record is rewritten ----
#: The apps' names a page's title ends with, after a separator (``TITLE_SEPARATORS``): ``trim_title`` takes them off.
APP_TAILS = ("Microsoft Teams", "Teams", "SharePoint", "SharePoint Online", "OneNote", "Microsoft OneNote", "OneNote for the web",
             "OneDrive", "OneDrive for Business", "All Documents", "All Items", "Power BI", "Microsoft Power BI", "Adobe Acrobat",
             "Excel", "Microsoft Excel", "Word", "Microsoft Word", "PowerPoint", "Visio", "Microsoft Lists", "Planner",
             "Microsoft Edge", "Google Chrome")
#: What parts a page's title from its app's name, and the parts of a title from each other.
TITLE_SEPARATORS = (" | ", " - ", " – ", " — ", " · ")
_SEPARATED = "(?:" + "|".join(re.escape(s) for s in TITLE_SEPARATORS) + ")"
_TAIL_NAMES = "(?:" + "|".join(re.escape(t) for t in sorted(APP_TAILS, key=len, reverse=True)) + ")"
_TAIL = re.compile(_SEPARATED + _TAIL_NAMES + "$", re.IGNORECASE)
_ONLY_TAIL = re.compile(_TAIL_NAMES, re.IGNORECASE)
#: The apps a link can be in (``app_of``), each with its type's mark (``link_type``): five type icons of their own, each
#: a rounded square with the app's letters, in a colour token of its own (``type_teams`` and so on).
APP_MARKS = {"Teams": "teams", "OneNote": "onenote", "Power BI": "powerbi", "SharePoint": "sharepoint", "OneDrive": "onedrive"}
#: Hosts whose addresses never name a file in their path: a Teams channel's or a report's last part is its name or an ID.
_NO_FILE_PATHS = ("teams.microsoft.com", "app.powerbi.com")


def _under(host: str, base: str) -> bool:
    """Whether ``host`` is ``base`` or a host under it."""
    return host == base or host.endswith("." + base)


def _named(url: str) -> tuple[str, str, str]:
    """What an address names, as rule 1 of decision 1322 reads it, with what it is: (the name, "file" | "page" | "onenote" |
    "section", a OneNote page's section). In order: SharePoint's ``file=`` when it's a file (``_a_file``); the path's last
    part when it's a site page ("page", without its ".aspx": ``_site_page``) or a file, outside Teams and Power BI;
    OneNote's page, else its section, in ``wd=target(…)``; a OneNote section file's page, named after its ``#``, else the
    section's own name; a ``file=`` that is a OneNote section's. ("", "", "") when it names nothing: any other web page
    (a list's form, a site's ``default.aspx``, a ``.jsp``) falls to the owner's words, the title and the place."""
    parts = urlsplit(url.strip())
    query = parse_qs(parts.query)
    path = unquote(parts.path)
    last = path.rstrip("/").rpartition("/")[2].strip()
    files = [f.strip() for f in query.get("file", []) if _FILE_NAME.match(f.strip())]
    found = next((f for f in files if _a_file(f)), "")
    if found:
        return found, "file", ""
    host = (parts.hostname or "").lower()
    if not any(_under(host, h) for h in _NO_FILE_PATHS):
        if _site_page(path):
            return last[:-5].strip(), "page", ""
        if _a_file(last):
            return last, "file", ""
    for value in query.get("wd", []):
        page, section = _onenote_parts(value)
        if page or section:
            return (page, "onenote", section) if page else (section, "section", "")
    if last.lower().endswith(".one"):  # OneNote's Copy link to a page: Section.one#Page title&section-id=…
        page = unquote(parts.fragment).split("&", 1)[0].strip()
        return (page, "onenote", last[:-4].strip()) if page and "=" not in page else (last[:-4].strip(), "section", "")
    one = next((f for f in files if f.lower().endswith(".one")), "")
    return (one[:-4].strip(), "section", "") if one else ("", "", "")


def named_in(url: str) -> str:
    """What a link's address names (decision 1322's rule 1): a file's own name (SharePoint's ``file=``, or the path's last
    part when it's a file), a SharePoint site page's, else OneNote's page, else its section. "" when it names nothing."""
    return _named(url)[0]


def _teams_place(parts) -> str:
    """The channel a Teams address is in, when it says (a call made in building release 5.270, as Teams' Get link to
    channel copies an address with no title): a message's ``teamName=`` and ``channelName=`` ("Pump package, General"),
    else the channel's name after its id in ``/l/channel/…/``; "" otherwise."""
    query = parse_qs(parts.query)
    team = " ".join((query.get("teamName") or [""])[0].split())
    channel = " ".join((query.get("channelName") or [""])[0].split())
    if not channel:
        bits = unquote(parts.path).strip("/").split("/")
        if len(bits) >= 4 and bits[0].lower() == "l" and bits[1].lower() == "channel":
            channel = " ".join(bits[3].split())
    return ", ".join(x for x in (team, channel) if x) if channel else ""


def place_of(url: str) -> str:
    """Where a link is (decision 1322's rule 4): the folder a library's ``id=`` names, else the site in /sites/…/ or
    /teams/…/, else a Teams address's channel, else the host."""
    parts = urlsplit(url.strip())
    folder = next((p.rstrip("/").rpartition("/")[2].strip() for p in parse_qs(parts.query).get("id", []) if p.startswith("/")), "")
    site = _SITE.search(unquote(parts.path))
    teams = _teams_place(parts) if _under((parts.hostname or "").lower(), "teams.microsoft.com") else ""
    return folder or (site.group(1).strip() if site else "") or teams or parts.hostname or url.strip()


def _onenote_address(url: str) -> bool:
    """An address that is OneNote's: one rule 1 reads a OneNote page or section from, a host that is onenote.com or under
    it, or a notebook opened in the browser (``OneNote.aspx``)."""
    parts = urlsplit(url.strip())
    last = unquote(parts.path).rstrip("/").rpartition("/")[2].lower()
    return _named(url)[1] in ("onenote", "section") or _under((parts.hostname or "").lower(), "onenote.com") or last == "onenote.aspx"


def app_of(url: str) -> str:
    """The app a link is in, read from its host and path: Teams, Power BI, OneNote, OneDrive or SharePoint; "" for any other.
    OneNote is read before OneDrive, so a notebook kept in someone's OneDrive is still OneNote."""
    host = (urlsplit(url.strip()).hostname or "").lower()
    if _under(host, "teams.microsoft.com"):
        return "Teams"
    if _under(host, "app.powerbi.com") or host.endswith(".powerbi.com"):
        return "Power BI"
    if _onenote_address(url):
        return "OneNote"
    if host.endswith("-my.sharepoint.com") or _under(host, "onedrive.live.com") or host == "1drv.ms":
        return "OneDrive"
    if host.endswith(".sharepoint.com"):
        return "SharePoint"
    return ""


def _what_it_is(url: str, app: str) -> str:
    """What a link in an app is, in a word, when its address says: a Power BI report or dashboard, a library's folder (an
    ``id=`` path), a Teams channel, message or meeting, or a OneNote notebook; "" otherwise."""
    parts = urlsplit(url.strip())
    path = unquote(parts.path).lower()
    if app == "Power BI":
        return "report" if "/reports/" in path else "dashboard" if "/dashboards/" in path else ""
    if app == "Teams":
        return "channel" if "/l/channel/" in path else "message" if "/l/message/" in path else "meeting" if "/l/meetup-join/" in path else ""
    if app == "OneNote" and path.rstrip("/").endswith("/onenote.aspx"):
        return "notebook"
    return "folder" if any(p.startswith("/") for p in parse_qs(parts.query).get("id", [])) else ""


def link_type(url: str) -> str:
    """A link's mark, used wherever ``overview.file_type`` says "link": a file named by its address takes its file's type
    ("pdf", "sheet"); any other its app's ("teams", "onenote", "powerbi", "sharepoint" or "onedrive"); else "link". Read
    from the address alone: never a favicon, as DocRepo fetches nothing."""
    name, what, _ = _named(url)
    if what == "file":
        from docrepo.overview import file_type  # overview reads links

        return file_type(name)
    return APP_MARKS.get(app_of(url), "link")


def _type_words(name: str) -> str:
    """A file's type in a word for a link's second line: "PDF", "Excel"; an unknown type's extension in capitals ("ZIP")."""
    from docrepo.overview import TYPE_NAMES, file_type  # overview reads links

    kind = file_type(name)
    return TYPE_NAMES.get(kind, "Other") if kind != "other" else name.rsplit(".", 1)[-1].upper()


def trim_title(title: str | None) -> str:
    """A page's title without its app's tail: from the end, again and again, a separator and one of ``APP_TAILS``, case
    aside ("Pump package | General | Microsoft Teams" is "Pump package | General"). "" for a title that's only a tail
    ("OneNote")."""
    t = " ".join((title or "").split())
    while (m := _TAIL.search(t)) is not None:
        t = t[:m.start()].rstrip()
    return "" if _ONLY_TAIL.fullmatch(t) else t


def kept_title(url: str, stored: str | None) -> str:
    """The title a link was kept with, on one line, as it came (release 5.270): "" when what it was stored with is DocRepo's
    own reading of the address (``link_name``, before release 5.204), the address itself, or nothing."""
    s = " ".join((stored or "").split())
    return "" if not s or s == link_name(url) or ADDRESS.fullmatch(s) else s


def _title(url: str, stored: str | None) -> str:
    """The title a link came with, trimmed (rule 3), when it's a title (``kept_title``)."""
    return trim_title(kept_title(url, stored))


def _name(url: str, stored: str | None, words: str, own: str | None) -> tuple[str, str]:
    """A link's name and the rule that gave it (decision 1322): "own" (Rename…, 1324), "address" (what it names), "words"
    (the owner's description), "title" (the title it came with, trimmed) or "place" (where it is)."""
    for name, how in ((own, "own"), (named_in(url), "address"), (words, "words"), (_title(url, stored), "title")):
        name = short_name(name or "")
        if name:
            return name, how
    return short_name(place_of(url)), "place"


def _commas(title: str) -> str:
    """A title's separators as commas: "Pump package | General" is "Pump package, General"."""
    return re.sub(_SEPARATED, ", ", title)


def _second(url: str, stored: str | None, words: str, name: str, how: str) -> str:
    """A link's second line (decision 1322): the first of the owner's words, when they aren't the name; a file's type and
    app ("PDF on OneDrive"); a OneNote page's section ("OneNote · Seal flush"); with the owner's words as the name, the app
    and the trimmed title, its separators commas ("Teams · Pump package, General"), or the app and where it is; else the
    app and what it is ("Power BI report", "SharePoint folder"), the app alone, or the host."""
    if words and how != "words" and words != name:
        return short_name(words)
    named, what, section = _named(url)
    app = app_of(url)
    if what == "file":
        kind = _type_words(named)
        return f"{kind} on {app}" if app else kind
    if what == "onenote" and section:
        return f"OneNote · {section}"
    if how == "words":
        title = _title(url, stored)
        where = _commas(title) if title else place_of(url)
        host = urlsplit(url.strip()).hostname or ""
        if not (app and where == host):  # an app's host says nothing its name doesn't (a call made in building 5.270)
            return " · ".join(x for x in (app, where) if x)
    if app:
        what_it_is = _what_it_is(url, app)
        return f"{app} {what_it_is}" if what_it_is else app
    return urlsplit(url.strip()).hostname or ""


def display_name(url: str, stored: str | None = None, own: str | None = "") -> str:
    """How a link is listed (release 5.270, decision 1322, amending 5.204's 906): the name the owner gave it with Rename…
    (``own``, decision 1324), else what its address names, else the title it was kept with less its app's tail, else where
    it is. With no description to go by: ``link_lines`` puts the owner's words between the address and the title. A title
    that is DocRepo's own reading of the address (``link_name``, before 5.204) is no title. An address alone (``stored``
    None or "", as in a note's words) is read for its name too."""
    return _name((url or "").strip(), stored, "", own)[0]


def own_words(description: str | None, name: str) -> str:
    """A link's or folder's description when it's the owner's words, on one line; "" when it's empty or one DocRepo made up
    ("Rigging plan – Attached link – OneNote.aspx", or the name alone), as ``notes_page.made_up`` tells them."""
    d, name = " ".join((description or "").split()), " ".join((name or "").split())
    if not d or d == name or any(f"{made}{name}" in d for made in _MADE_UP):
        return ""
    return d


def link_lines(original: str, stored: str | None, description: str | None, own: str | None = "") -> tuple[str, str]:
    """A link document's first and second lines wherever it's listed (release 5.270, decision 1322, amending 5.204's 906
    and 907): its name, from the first rule that gives words (the owner's own name for it, ``own``; what its address
    names; the owner's description; the title it came with, trimmed; where it is), and its second line (``_second``).
    Worked out when it's listed: no record is rewritten, so links kept already read better at once."""
    address = (original or "").strip()
    words = own_words(description, stored or "")
    name, how = _name(address, stored, words, own)
    return name, _second(address, stored, words, name, how)


def document_lines(d) -> tuple[str, str]:
    """A document's two lines as a list shows them: a link's name and second line (``link_lines``, with the name the owner
    gave it, ``own_name``, release 5.270's decision 1324); any other document's name and description."""
    if not is_link(d.original):
        return d.name, d.description or ""
    return link_lines(d.original or "", d.name, d.description, getattr(d, "own_name", "") or "")


def listed_name(d) -> str:
    """A document's name as a list shows it: a link's from ``document_lines``, any other's own."""
    return document_lines(d)[0] if is_link(d.original) else d.name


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
