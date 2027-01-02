"""The browse tool's pages: a task, a capture, a document, a person or a label, as HTML for its detail pane.

The pane is a QTextBrowser, so the HTML keeps to what Qt's rich text shows:
tables, coloured spans and links. Every link is handled by the browse tool
itself; none leaves DocRepo. A link's address says what it does:

- ``task:T000008``, ``capture:C000001``, ``doc:D000001``, ``person:P001``, ``label:Safety`` open an item;
- ``tab:notes``, ``scope:family``, ``order:new``, ``chap:T000009``, ``chapall:open``, ``more:C000012`` and
  ``orig:C000012`` change what the task page shows;
- ``agenda:T000010`` opens an agenda, ``show:copy:3`` (or ``show:doc:``, ``show:capture:``) shows a file in File Explorer,
  and ``copylink:D000001`` copies a link document's address (a link is only ever copied, never opened).

Nothing here touches Qt, so the pages are tested as text. Ported from the mockup's ``detail.js``.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from urllib.parse import quote

from docrepo import (all_notes, capacity, decisions, email_conversations, items, markup, meeting_rows, meetings, notes_page, quiet_notes, repeats, stories,
                     tagged, task_tile, ties, topics, transcripts, waits)
from docrepo.colours import colour
from docrepo.dates import ago, days_words, long_date, monday_of, short, to_date
from docrepo.file_rows import type_name
from docrepo.markup import esc, page_title, plain_tip
from docrepo.links import FOLDER_TEXT, NO_TEXT, document_lines, is_folder, is_link, link_type, listed_name, reference_link
from docrepo.model import PRIORITY_NAMES, TODAY, TYPE_NAMES, Capture, Document, Model, Task, TMail, is_person
from docrepo.overview import file_type, sender_of
from docrepo.pages import num
from docrepo.kinds import is_work
from docrepo.schedule import due_of, held_on, is_open, start_of
from docrepo.stories import Event, RawItem, Stories, clip
from docrepo.task_links import SHOWN
from docrepo.tasks import review_every_words, shown_name
from docrepo.views import INTAKE_CHIP, CapacityRow, label_tasks, markers

STATE_CLASS = {"Not started": "st-ns", "In progress": "st-ip", "Parked": "st-pk", "Closed": "st-cl"}
#: The task page's history (release 5.21): its tabs, and the names of its scopes. Subtasks is a section of its own now.
#: The history's tabs. The raw text log is Captures since the notes page (release 5.25, decision 104).
TABS = (("notes", "Captures"), ("log", "History"), ("summaries", "Summaries"), ("files", "Files"))
#: The History group's tabs since release 5.84 (the task pane review's R6): the status log is behind the status, the files are
#: a group of their own.
HISTORY_TABS = (("notes", "Captures"), ("summaries", "Summaries"))
#: The most files the Files group lists before pointing at Find files (release 5.84, decision P10).
FILES_SHOWN = 8
#: Find files' link in the Files group (release 5.98, the consolidation plan's decision 389: the Task view, renamed).
FIND_FILES_TIP = "Find files (O): a window of its own for searching, previewing and opening its files, emails and notes"
#: The Email conversations section's command (release 5.122, decision 455): New T-mail, as on the task page's bar.
NEW_T_MAIL_TIP = ("A new email in Outlook, empty, tagged so its replies come back to this task when you capture them. "
                  "You write it, then send it there or with Enter in Log progress.")
CONVERSATION_TIP = "Open the conversation: every email of it DocRepo holds, oldest first"
#: The Decisions section's command (release 5.124, decision 479): the decision register, on the clipboard.
COPY_DECISIONS_TIP = ("Copy the decision register: a table of each decision's date, its words, its task and the meeting it came "
                      "from, for an email or a document")
#: The Meetings section's command (release 5.140, decision 607): Meeting notes on this task, as M on its page.
MEETING_NOTES_TIP = ("Notes of a discussion or meeting on this task (Meeting notes until release 5.170): the capture window takes a meeting's notes, a new meeting under this task "
                     "(this time's, for a regular meeting), with its agenda beside them (M)")
#: All notes' link back to a block's own page (decision 605).
EDIT_THERE_TIP = "Open its page at these lines, to read or write them there (or double-click a line)"
#: Release 5.157 (the notes topics plan's decision 716): All notes' pencil, at the end of a day's line (By day) or a band's
#: (By meeting, By topic), in Edit there's place on every block.
DAY_PEN_TIP = "Open the day's first lines on their page, to write there (or double-click any line to open its own page)"
BAND_PEN_TIP = "Open this task's notes page, to write there (or double-click any line to open its own page)"
PEN = '<img src="lk:edit" width="14" height="14">'
#: A run of files as one line (decision 715): its paperclip, and the names shown before "+3 more".
CLIP = '<img src="lk:attach" width="14" height="14">'
ROLLED_SHOWN = 4
#: The kinds of line a run of files is made of (decision 715).
FILE_KINDS = ("file", "picture", "attachment")
#: The bar beside a follow-up's lines opened in its meeting's notes (decision 604), and beside a meeting's unfolded notes: colour
#: tokens, read from the active theme when a page is made (release 5.180).
NEST_BAR, UNFOLD_BAR = "nest_bar", "unfold_bar"
#: The bar beside lines a pointer line opens into (release 5.143): green, as moved lines aren't a follow-up's.
MOVED_BAR = "moved_bar"
#: A task line in All notes, quiet (release 5.293, the design workspace's ``docs/mods/task-lines-plan.md``, decision 1419):
#: its circle's size, and the pages' class for its words, a faint blue (the colour token ``task_words``).
TASK_LINE_CIRCLE = 12
TASK_WORDS = "tw"
#: The line between a conversation's emails: a block one pixel high in the rule's grey (Qt draws an <hr> dark).
RULE = '<p class="rule" style="font-size: 1px; margin-top: 16px; margin-bottom: 0px">&nbsp;</p>'
#: The room between two runs of a topic from different occasions, in place of the occasion's grey tag (release 5.201).
RUN_GAP = '<p style="font-size: 1px; margin-top: 6px; margin-bottom: 0px">&nbsp;</p>'
SCOPE_NAMES = {"self": "This task", "ancestors": "With parent tasks", "descendants": "With subtasks", "family": "Whole family"}
SOURCE_NAMES = {"typed": "Typed", "outlook_email": "Email", "file_path": "File path"}
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
#: A raw text log entry longer than this folds, with Show all.
FOLD_CHARS = 360
#: How much of an inner project's latest update Projects inside and All notes' folded entry show (release 5.222).
INNER_UPDATE_CHARS = 140
#: Whether a project's History counts its work's updates with the page (release 5.222, decision 987): "3 updates · 12 in
#: its work". Off, it says "· more in its work", and nothing's counted until the fold opens.
WORK_COUNTED = True


def multiline(text: str) -> str:
    """Text as HTML, its line breaks kept as ``<br>``."""
    return esc(text).replace("\n", "<br>")


#: The arrows on a page: the icons' chevrons, which ``PageView`` draws, in place of typed glyphs (release 5.59).
CHEVRON_RIGHT = '<img src="chev:right" width="14" height="14">'
CHEVRON_DOWN = '<img src="chev:down" width="14" height="14">'


def fold_link(href: str, text: str, is_open: bool) -> str:
    """A heading that folds: its chevron, then its words in the text colour, as it isn't a link to anywhere."""
    return f'<a href="{esc(href)}">{CHEVRON_DOWN if is_open else CHEVRON_RIGHT} <span class="foldword">{esc(text)}</span></a>'


def chip(text: str, cls: str) -> str:
    """Words in a chip: a small tinted label of class ``cls``."""
    return f'<span class="{cls}">&nbsp;{esc(text)}&nbsp;</span>'


def row_state(state: str) -> str:
    """A task's state in a list's row (the review's decision V6): In progress in words, Not started and Closed quieter, and a chip
    only for Parked, so a chip says something needs a look."""
    if state == "Parked":
        return state_chip(state)
    return esc(state) if state == "In progress" else f'<span class="faint">{esc(state)}</span>'


def state_chip(state: str, text: str | None = None) -> str:
    """A task's state as its coloured chip, with ``text`` in place of the state's name when given."""
    return chip(text or state, STATE_CLASS.get(state, "st-ns"))


#: Process with Copilot… (release 5.297, the design workspace's meeting-guide-plan.md, MG8; Prepare for Copilot… from release
#: 5.287, decision 1258): on a meeting's Summary head and its work window's Meetings page. It opens the meeting's guided
#: window, which walks it from Prepare to Settle.
PREPARE = "Process with Copilot…"
PREPARE_TIP = ("Walk this meeting through Copilot's meeting agents, from its pack to its record and proposals settled; "
               "DocRepo moves on by itself as each file lands")


def link(href: str, text: str, title: str = "", quiet: str = "") -> str:
    """A link. ``quiet`` ("tl" for primary text, "tq" for secondary) colours it as text, for a title that's a link
    (release 5.21): blue stays for what reads as an action or a reference."""
    tip = f' title="{esc(plain_tip(title))}"' if title else ""
    words = f'<span class="{quiet}">{esc(text)}</span>' if quiet else esc(text)
    return f'<a href="{esc(href)}"{tip}>{words}</a>'


def label_href(name: str) -> str:
    """The link that opens a label's page."""
    return "label:" + quote(name, safe="")


def none_text(text: str = "None") -> str:
    """A grey placeholder for a field with nothing in it."""
    return f'<span class="sub">{esc(text)}</span>'


def fields_table(rows: list[tuple[str, str]]) -> str:
    """Rows of a name and its value, as a two-column table; the values are HTML already. Since release 5.186 (the redesign's
    decision 860) in the task page's facts grid's look: a small name in the third grey, rows 26 px."""
    cells = "".join(f'<tr><td class="gk" width="118" valign="top" style="padding: 4px 14px 4px 0px">{esc(k)}</td>'
                    f'<td valign="top" style="padding: 4px 12px 4px 0px">{v}</td></tr>' for k, v in rows)
    return f'<table cellspacing="0" cellpadding="0">{cells}</table>'


#: The task page (the visual overhaul's O9, release 5.21): two columns from WIDE_PAGE wide, with the facts in a rail RAIL
#: wide; no wider than PAGE_MAX, so lines stay readable; When and Who side by side from SIDE_BY_SIDE.
WIDE_PAGE = 760
RAIL = 260
PAGE_MAX = 1040
SIDE_BY_SIDE = 540
#: A description longer than this folds, with More (decision 67).
DESC_CHARS = 180
#: A file's or a link's words after its name on the task page's Files and Links rows, one line each (release 5.278, the
#: design workspace's docs/mods/file-navigation-plan.md, release D, decision 1333): cut here, the whole in its tooltip.
ROW_DESC_CHARS = 70
#: The task page's Files rows' two days at the right (decision 1333, as the work window's Files table has them): their
#: columns' widths, named once on the first group's head.
OPENED_WIDTH, ADDED_WIDTH = 80, 56
#: A row's words after its name, fewer than this many characters of room left: left out (the whole is on the file's card);
#: a name is never cut shorter than NAME_LEAST.
ROW_WORDS_LEAST, NAME_LEAST = 16, 10
#: About how wide a character of the page's text is, in pixels, for ``row_room`` (Segoe UI at the page's size, with room
#: to spare, as ``summary``'s changed lines count their room in characters).
CHAR_PX = 6.6
#: A link to a file's mark on the task page (decision 1333): the ``ft:`` mark's 16 px with the work window's ring round it,
#: two pixels off it and a pixel wide, on each side (``ftr:``, drawn by ``ui/page_view.py``).
RING_MARK = 22
#: The Links group's order (release 5.67, decision 316; kept by release 5.278): the reference fields' links, then the
#: links and folders, then the links in the notes.
LINK_ORDER = {"Reference": 0, "Link": 1, "Folder": 1, "Text link": 2}
#: A Links row's mark, by its kind; a link's is its file's type or its app's (release 5.270), else the link mark.
LINK_MARKS = {"Reference": "lk:ref", "Text link": "lk:note", "Folder": "lk:folder"}
PROGRESS_WIDTH = 72
MARKS = {"Not started": "ns", "In progress": "ip", "Parked": "pk", "Closed": "cl", "Collection": "co"}


def row_room(width: int | None) -> int:
    """The characters a Files row's name cell holds on one line on a page ``width`` wide (release 5.278, decision 1333):
    the width less the mark, the two days and the cells' padding. No width: a wide page's (``WIDE_PAGE``). The page is
    drawn again at any change, and when a resize changes its layout; a page narrowed within its layout keeps its rows'
    words until then, so a row may wrap meanwhile."""
    width = WIDE_PAGE if width is None else width
    return max(24, int((width - 22 - OPENED_WIDTH - ADDED_WIDTH - 40) / CHAR_PX))


def link_room(width: int | None) -> int:
    """The characters a Links row's cell holds on one line on a page, or the wide page's rail, ``width`` wide (release
    5.278): the width less the mark and the cells' padding, as ``row_room`` without the two days."""
    width = WIDE_PAGE if width is None else width
    return max(24, int((width - 18 - 48) / CHAR_PX))


#: A name's type at its end, kept when the name is cut (release 5.278): a dot and up to five letters or digits.
_TYPE_END = re.compile(r"\.[A-Za-z0-9]{1,5}\Z")
#: A link to a file in a note's HTML (release 5.324, ``markup.link_href``): the document, and its words.
_FILE_ANCHOR = re.compile(r'<a href="openfile:(D\d+)"[^>]*>(.*?)</a>', re.S)
#: A cut name ends at a word when one ends this near the cut, else mid-word (release 5.278).
CUT_BACK = 10


def cut_name(name: str, limit: int) -> str:
    """A file's or a link's name cut to ``limit`` characters for its one line (release 5.278, decision 1333), its type kept:
    "2026 Q3 Vendor_data_book_for_the_new_pump.pdf" to 30 is "2026 Q3 Vendor_data_book….pdf". It's cut at a word when one
    ends within CUT_BACK characters of the cut, else mid-word, so a name whose last space is far back isn't cut to its first
    words. The whole is in the row's tooltip."""
    if len(name) <= limit:
        return name
    m = _TYPE_END.search(name)
    end = m.group(0) if m and m.start() > 0 else ""
    keep = max(1, limit - len(end) - 1)
    head = name[: len(name) - len(end)][:keep]
    space = head.rfind(" ")
    if space > 0 and keep - space <= CUT_BACK:
        head = head[:space]
    return head.rstrip(" .,;:-_") + "…" + end


def section(title: str, extra: str = "") -> str:
    """A section's heading in Body Strong, with ``extra`` (a count, a link) after it, in the regular weight (release
    5.83, the task pane review's R10: the page keeps to the playbook's two weights)."""
    return f'<p class="sec">{esc(title)}<span class="secx">{extra}</span></p>'


def fact_rows(rows: list[tuple[str, str]]) -> str:
    """Facts as a short grey label beside its value, the values on one left edge."""
    cells = "".join(f'<tr><td class="dt" valign="top">{esc(k)}</td><td valign="top">{v}</td></tr>' for k, v in rows)
    return f'<table cellspacing="0" cellpadding="3">{cells}</table>'


def group(title: str, rows: list[tuple[str, str]]) -> str:
    """A titled section of fact rows, or nothing when there are no rows."""
    return section(title) + fact_rows(rows) if rows else ""


_SECTION = re.compile(r'^<p class="sec">(?:<a [^>]*>.*?</a> &nbsp;)?[^<]*<span class="secx">(.*?)</span></p>(.*)$', re.S)


#: How wide the facts grid gets on a wide pane (release 5.113).
GRID_MAX = 760


def grid_column(rows: list[tuple[str, str]]) -> str:
    """Rows of the facts grid (release 5.113): a grey name beside its value, both at the Body size, the names' column a
    fixed width, so values line up down the grid; the first column's words on the page's left edge. Since release 5.185 (the
    redesign's decision 859) the names are small and in the third grey, and a row is 26 px, as the mock draws it."""
    cells = "".join(f'<tr><td class="gk" valign="top" style="padding: 4px 14px 4px 0px; white-space: nowrap">{esc(k)}</td>'
                    f'<td valign="top" style="padding: 4px 12px 4px 0px">{v}</td></tr>' for k, v in rows)
    return f'<table cellspacing="0" cellpadding="0">{cells}</table>'


#: The page's rows of tasks (a subtask's, an agenda item's), flat between hairlines (release 5.185, the redesign's decision
#: 859): the opener ``task_tile.TABLE`` was; the rows' height comes from ``.tile``'s padding above and below (33 px, measured), so the
#: cells keep 4 px at their sides and a days cell keeps its room. ``task_tile.TABLE`` stays for the others.
ROWS = '<table width="100%" cellspacing="0" cellpadding="4" style="border-collapse: collapse">'


def section_head(count: str, action: str = "", raw: bool = False) -> str:
    """An open section's summary beside its title (release 5.113, decision 423): its count in the secondary colour, then
    its one command at the right. ``count`` is HTML already when ``raw``."""
    words = count if raw else esc(count)
    left = f'<span class="rel">{words}</span>' if words else ""
    right = f'<td align="right" class="rel">{action}</td>' if action else ""
    return f'<table width="100%" cellspacing="0" cellpadding="0"><tr><td valign="middle">{left}</td>{right}</tr></table>'


def split_section(html: str) -> tuple[str, str]:
    """A section's heading split from its body (release 5.84): what followed its title (a count, a link), and the rest,
    for the pane to show the section as an expander with the title on its button."""
    m = _SECTION.match(html)
    return (m.group(1).strip(), m.group(2)) if m else ("", html)


def initials(name: str) -> str:
    """``Tom Becker`` is TB, ``Todd`` is T."""
    words = [w for w in name.split() if w[:1].isalpha()] or [name or "?"]
    return (words[0][0] + (words[-1][0] if len(words) > 1 else "")).upper()


def anchored(html: str, name: str) -> str:
    """HTML with a named anchor at the start of its first paragraph, where Qt keeps it: an anchor between paragraphs is
    lost. All notes names a block's first line so, where it has no line of its own (release 5.157, decision 716)."""
    if not name:
        return html
    a = f'<a name="{esc(name)}"></a>'
    i = html.find("<p")
    j = html.find(">", i) if i >= 0 else -1
    return html[:j + 1] + a + html[j + 1:] if j >= 0 else f'<p class="nl" style="margin: 0px">{a}</p>{html}'


#: The soft edge down the workspace's own blocks in All notes (release 5.202, the notes history plan's decision 899): the page
#: styles' class (lane C's, in the accent's tint, ``own_edge`` in both themes), its width and the room after it.
OWN_EDGE, OWN_EDGE_WIDTH, OWN_EDGE_GAP = "ownedge", 3, 9


def own_edge(inner: str) -> str:
    """``inner`` with the soft edge down its left side: the acting task's own blocks in the workspace's All notes."""
    return (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: 2px; margin-bottom: 2px"><tr>'
            f'<td width="{OWN_EDGE_WIDTH}" class="{OWN_EDGE}"></td><td width="{OWN_EDGE_GAP}"></td><td>{inner}</td></tr></table>')


class Edged:
    """All notes' lines as they're drawn, with the acting task's own blocks gathered under one soft edge a run of them
    (decision 899): ``into(own)`` is the list a block's lines go to, the run's while it's own and ``out`` otherwise;
    ``close`` ends a run."""

    def __init__(self, out: list[str], acting: str) -> None:
        self.out, self.acting = out, acting
        self.run: list[str] = []

    def own(self, page: str) -> bool:
        return bool(self.acting) and page == self.acting

    def into(self, page: str) -> list[str]:
        if self.own(page):
            return self.run
        self.close()
        return self.out

    def close(self) -> None:
        if self.run:
            self.out.append(own_edge("".join(self.run)))
            self.run = []


def write_line_html(task: str, title: str) -> str:
    """The write line under the acting task's lines in the work window's All notes (release 5.269, the design workspace's
    ``docs/mods/notes-tasks-plan.md``, release M, CW10: decision 1309): "Write in Seal inventory's notes", in the small size
    and the third grey with the pencil, as release 5.266's Add a heading line is drawn. Its link, ``notesgo:<task>:end``,
    writes at the end of the task's page, the caret at the end of its last line (``Workspace.edit_in_place``)."""
    words = f"Write in {title}'s notes"
    tip = "Write at the end of its notes page, here in place (Enter does too); Alt+Left comes back"
    return (f'<p class="nl" style="margin-top: 10px; margin-bottom: 6px"><a href="notesgo:{esc(task)}:end" title="{esc(tip)}">'
            f'<img src="lk:edit" width="14" height="14" style="vertical-align: middle"> <span class="rel">{esc(words)}</span></a></p>')


def box(inner: str, cls: str = "box") -> str:
    """HTML inside a full-width box of class ``cls``."""
    return f'<table width="100%" cellspacing="0" cellpadding="7"><tr><td class="{cls}">{inner}</td></tr></table>'


# ---- what came with a capture, as hover text (release 5.201, the notes history plan's decision 891) ----
def run_files(documents: Mapping[str, Document], lines: list[notes_page.Line], i: int) -> tuple[list[tuple[str, str, str]], int]:
    """The run of file, attachment and picture lines from ``i``, each with the description line under it: each file's
    document, name and description (its own words, or its document's), and where the run ends. A description DocRepo made
    up is left out (``notes_page.made_up``). The notes page's paperclip (``NotesEdit``) and All notes both read a run so.
    Since release 5.270 (decision 1322) a link is named as the lists name it (``links.document_lines``), with its second
    line as its description when it has no other words than its name."""
    out: list[tuple[str, str, str]] = []
    while i < len(lines) and lines[i].kind in FILE_KINDS:
        x = lines[i]
        i += 1
        d = documents.get(x.ref)
        words = x.text.removeprefix("File: ").removeprefix("Picture: ")
        name, desc = (d.name, "") if d is not None else (words, "")
        if x.kind == "file":
            if d is None:
                name, _, desc = words.partition(", ")
            elif words.startswith(d.name):
                desc = words[len(d.name):].lstrip(",").strip()
        elif i < len(lines) and lines[i].kind == "text" and (m := markup.LIST_LINE.match(lines[i].text)) \
                and len(m.group(1)) // 2 + 1 == x.level + 1:
            desc = " ".join(markup.to_plain(lines[i].text[m.end():]).split())
            i += 1
        if notes_page.made_up(desc, name):
            desc = ""
        if not desc and d is not None and not notes_page.made_up(d.description, d.name):
            desc = " ".join((d.description or "").split())
        if d is not None and is_link(d.original):  # by the name it's listed by, as the History has it (release 5.270)
            name, second = document_lines(d)
            desc = desc if desc and desc != name else (second if second != name else "")
        out.append((x.ref, name, desc))
    return out, i


def files_text(files: Iterable[tuple[str, str]]) -> str:
    """Files as hover text: a line each, "name — description", or the name alone when it has none."""
    return "\n".join(f"{name} — {desc}" if desc else name for name, desc in files)


def attached_text(m: Model, capture_id: str) -> str:
    """The files and links a capture brought, as hover text (release 5.201, decision 891): its files, then its links, a line
    each, "name — description", a description DocRepo made up left out (``files_text``). "" when it brought none. The marks
    beside the History's updates (release 5.203, decision 904) read it too. Since release 5.270 (decision 1322) a link is its
    two lines as the lists show them (``links.document_lines``)."""
    c = m.captures.get(capture_id)
    if c is None:
        return ""
    files: list[tuple[str, str]] = []
    links: list[tuple[str, str]] = []
    for document_id in c.document_ids:
        d = m.documents.get(document_id)
        if d is None:
            continue
        if is_link(d.original):  # named for what it is, its second line after (release 5.270, decision 1322)
            links.append(document_lines(d))
            continue
        desc = "" if notes_page.made_up(d.description, d.name) else " ".join((d.description or "").split())
        files.append((d.name, desc))
    return files_text(files + links)


#: The T-mail kind Log progress keeps its email as (``progress.KIND``; a test holds the two the same).
PROGRESS_MAIL = "progress"


def email_text(subject: str, sender: str, sent_by_docrepo: bool = False) -> str:
    """An email as a line of hover text: "Email: subject — from sender", and ", sent by DocRepo" for Log progress's own."""
    who = ", ".join(x for x in (f"from {sender}" if sender else "", "sent by DocRepo" if sent_by_docrepo else "") if x)
    return f"Email: {subject or '(no subject)'}" + (f" — {who}" if who else "")


def progress_mails(m: Model, c: Capture) -> list[TMail]:
    """The emails Log progress sent with an Update capture (release 5.139): the T-mail its wait names, or the T-mail it kept
    on the same task at the same time when nobody was waited on (``progress.log_progress`` keeps both at the capture's
    stamp). Each once, in the order they were opened."""
    return progress_index(m).get(c.id, [])


def progress_index(m: Model) -> dict[str, list[TMail]]:
    """``progress_mails`` for every Update capture that has one, by capture ID: one pass over the waits and the T-mails, so a
    History with many updates doesn't go through them for each. Not an email the Update holds itself (release 5.334, an email
    dropped on a Today task): it's listed with the capture's own."""
    named: dict[int, str] = {w.t_mail: w.capture for w in m.waits if w.capture and w.t_mail is not None}
    timed = {t.id: (t.task, t.opened) for t in m.t_mails if t.kind == PROGRESS_MAIL and t.id not in named}
    if timed:
        at = {(c.task, c.saved): c.id for c in m.captures.values() if c.task and c.has("update")}
        named.update({i: at[k] for i, k in timed.items() if k in at})
    out: dict[str, list[TMail]] = {}
    for t in m.t_mails:
        if t.id in named and t.capture != named[t.id]:
            out.setdefault(named[t.id], []).append(t)
    return out


def brought(m: Model, capture_id: str, mails: Mapping[str, list[TMail]] | None = None) -> tuple[str, str]:
    """What an update's capture brought, for the mark beside it in the History (release 5.203, the notes history plan's
    decision 904): the mark's picture ("ft:mail" for an email, "lk:attach" for files and links alone; "" when it brought
    nothing) and its hover text, a line each. The emails first: the capture's own, by subject and sender, and the one Log
    progress sent with it, by its sent copy's when that's been captured, "sent by DocRepo"; then the files and links
    (``attached_text``). An update item from meeting notes brings what the notes brought. ``mails`` is ``progress_index``
    when it's already made."""
    c = m.captures.get(capture_id)
    if c is None:
        return "", ""
    emails: list[str] = []
    files: list[str] = []
    for x in (c, m.captures.get(c.from_notes) if c.from_notes else None):
        if x is None:
            continue
        emails += [email_text(e.subject, e.sender) for e in x.emails]
        held = attached_text(m, x.id)
        if held:
            files.append(held)
    for t in (progress_index(m) if mails is None else mails).get(c.id, []):
        copy = m.captures.get(t.capture) if t.capture else None
        e = copy.emails[0] if copy is not None and copy.emails else None
        sent = copy is not None and copy.saved >= t.opened  # captured before it was logged, DocRepo didn't send it (5.334)
        emails.append(email_text(e.subject, e.sender, sent) if e is not None else "Email: Log progress's own, its sent copy not on the task yet")
    if not (emails or files):
        return "", ""
    return ("ft:mail" if emails else "lk:attach"), "\n".join([*emails, *files])


@dataclass
class PageState:
    """What a task page shows: its tab, scope and order, and which chapters and entries are open."""

    tab: str = "notes"
    scope: str = "descendants"
    order: str = "old"
    chapters: set[str] = field(default_factory=set)
    expanded: set[str] = field(default_factory=set)  # long raw text log entries shown in full
    originals: set[str] = field(default_factory=set)  # entries with a summary showing their original text too
    details: bool = False  # Details open (release 5.21)
    desc: bool = False  # the whole description
    closed: bool = False  # the closed subtasks shown
    conversations: bool = False  # every email conversation shown, not only the newest few (release 5.122)
    decisions: bool = False  # every decision shown, not only the newest few (release 5.124)
    # Release 5.140 (the notes consolidation plan's decisions 603, 607 and 609): every meeting shown, the meeting whose
    # notes are unfolded under its row, how many weeks of All notes are shown (0 for all), and the page it's narrowed to.
    meetings: bool = False
    meeting_open: str = ""
    notes_weeks: int = all_notes.WEEKS
    notes_only: str = ""
    # Release 5.157 (the notes topics plan's decisions 709 and 713): All notes' grouping ("day", "meeting" or "topic"),
    # kept per task with the page's folds, and the bands folded in By meeting and By topic. By topic until the owner picks
    # another since release 5.201 (the notes history plan's decision 896).
    notes_group: str = "topic"
    notes_folded: set[str] = field(default_factory=set)
    # Release 5.202 (the notes history plan's decision 899): the task acted on in the workspace, whose own blocks All notes
    # marks with a soft edge (``own_edge``); "" on the task page, which marks none.
    notes_acting: str = ""
    # Release 5.203 (the notes history plan's decision 902): Show every change, clicked at the History's foot. Not kept: a
    # page opened on another task, or a workspace opened again, shows the owner's updates alone (decision 921).
    every_change: bool = False
    # Release 5.222 (the design workspace's docs/mods/project-plan.md, decision 986): Include inner projects, the scope
    # menu's tick, kept as the scope is (the workspace keeps its own per task); off, what gathers a task's work stops at a
    # project below it. And the inner projects whose notes are unfolded in All notes.
    inner_projects: bool = False
    inner_open: set[str] = field(default_factory=set)
    # Release 5.266 (the design workspace's docs/mods/notes-tasks-plan.md, release K: decisions 1106 and 1107): a project's
    # Meetings heading in All notes, drawn while ``meetings_heading`` (not in an inner project's notes unfolded); open while
    # ``notes_meetings``, which the window reads from the page's kept folds (``project_notes.MEETINGS_OPEN``); every meeting
    # listed while ``notes_meetings_all`` (Show all, not kept). A row's notes unfolded are ``meeting_open``'s.
    meetings_heading: bool = True
    notes_meetings: bool = False
    notes_meetings_all: bool = False

    @property
    def stop_at_projects(self) -> bool:
        """Whether what gathers the task's work stops at a project below it: while Include inner projects is off."""
        return not self.inner_projects


class Pages:
    """Builds the pages for one Model, as of ``today``. ``content_of`` reads a capture's content text. ``hints`` adds the sentences
    that say how a page works, which show only with Show hints on (decision 7, release 5.59). ``quiet`` draws All notes and a
    page read in place with only the notes (release 5.201, ``docrepo.quiet_notes``): Show what DocRepo added off."""

    def __init__(self, model: Model, today: date, content_of: Callable[[str], str], me: str | None = None,
                 conn: sqlite3.Connection | None = None, hints: bool = True, reference_links: Mapping[str, str] | None = None,
                 quiet: bool = False) -> None:
        self.m = model
        self.quiet = quiet
        self._added: quiet_notes.Added | None = None
        self._mails: dict[str, list[TMail]] | None = None  # the T-mails Log progress sent, by Update capture (``progress_index``)
        #: Settings' link address for each reference field (release 5.67, round 6's decision 320).
        self.reference_links = dict(reference_links or {})
        self.hints = hints
        self.today = today
        self.content_of = content_of
        self.me = me
        self.conn = conn
        self.stories = Stories(model, today, content_of, model.person_name(me) if me and me in model.people else None)
        #: The stock headings (release 5.169), which the window sets: By topic draws a project's Meetings heading after them
        #: (release 5.266).
        self.stock_headings: tuple = ()

    # ---- small pieces ----
    def day(self, at: str) -> str:
        """A stored time's day, short, as the lists show one ("13 Oct")."""
        return short(to_date(at), self.today)

    def long(self, value: str) -> str:
        """A stored date with its weekday, as the pages write one ("Tue 13 Oct")."""
        return long_date(to_date(value), self.today)

    def task_link(self, task_id: str, quiet: str = "") -> str:
        """A link to a task's page, by its title; its ID alone when there's no such task."""
        return link(f"task:{task_id}", self.m.task(task_id).title, quiet=quiet) if task_id in self.m.tasks else esc(task_id)

    def capture_link(self, capture_id: str, text: str | None = None, quiet: str = "") -> str:
        """A link that opens a capture, with ``text`` or its ID as its words."""
        return link(f"capture:{capture_id}", text or capture_id, f"Open capture {capture_id}", quiet)

    def target_link(self, target: str, quiet: str = "") -> str:
        """A link to an agenda target: Today, a person or a task; ``quiet`` colours it as text (``link``'s)."""
        if target == TODAY:
            return link(f"agenda:{TODAY}", "Today", quiet=quiet)
        return link(f"person:{target}", self.m.person_name(target), quiet=quiet) if is_person(target) else self.task_link(target, quiet)

    def ref_link(self, via: str | None) -> str:
        """A link to where a change came from: a capture, or plain text such as "Browse tool"."""
        if via and via in self.m.captures:
            return self.capture_link(via)
        return esc(via or "")

    def from_chip(self, task_id: str, here: str) -> str:
        """A small link naming another task in the scope that an entry comes from."""
        if not task_id or task_id == here:
            return ""
        title = self.m.task(task_id).title
        return f' <a href="task:{esc(task_id)}" title="From {esc(title)}. Click to open it."><span class="sub">↗ {esc(clip(title, 40))}</span></a>'

    def roles(self, person_ids: list[str], hours: float | None, routine: bool) -> str:
        """Leads or assignees as links to their pages, each with their hours; per occurrence for a routine task."""
        if not person_ids:
            return none_text()
        per = ' <span class="sub">per occurrence</span>' if routine and hours else ""
        return ", ".join(link(f"person:{p}", self.m.person_name(p)) + (f' <span class="sub">{num(hours)} h</span>' if hours else "")
                         for p in person_ids) + per

    def markers_html(self, t: Task, critical: bool = True, routine: bool = True) -> str:
        """A task's markers (Critical, Urgent, routine, more than one parent) as chips, after a space each."""
        return "".join(" " + chip(text, cls) for text, cls in markers(self.m, t, critical, routine))

    def kind_html(self, t: Task) -> str:
        """A task's kind mark as a page draws it (release 5.168, decision 786): branches for a parent task, a loop for a
        routine task, its words in its tooltip; "" for a single task or a collection. A project's layers first (release 5.221)."""
        from docrepo import kinds, task_tile

        kind, project = kinds.kind_of(self.m, t), self.m.is_project(t.id)
        icon = task_tile.PROJECT_ICON if project else task_tile.KIND_ICONS.get(kind)
        tip = task_tile.kind_tip(self.m, t, kind, project)
        return f' <img src="tm:{icon}" width="12" height="12" style="vertical-align: middle" title="{esc(tip)}">' if icon else ""

    def priority_chip(self, t: Task) -> str:
        """The task page shows every bucket (release 5.23, decision 77); rows show only Critical."""
        return f" {chip(PRIORITY_NAMES[t.priority], 'pri-' + t.priority)}" if t.priority in PRIORITY_NAMES else ""

    def agenda_block(self, target: str) -> str:
        """A target's open agenda items, with a link to the agenda; empty when it has none."""
        items = self.m.open_items_for(target)
        if not items:
            return ""
        lines = []
        for a in items:
            note = f' <span class="sub">{esc(clip(a.note, 90))}</span>' if a.subject and a.note else ""
            lines.append((self.task_link(a.subject, "tl") if a.subject else esc(a.note)) + note)
        # A section's head with its count and a grey command, over its lines (release 5.186): no band.
        head = section("Agenda", f' <span class="rel">{len(items)} open</span> &nbsp;{link(f"agenda:{target}", "Open agenda", quiet="cmd")}')
        return head + f'<p style="margin-top: 0px">{"<br>".join(lines)}</p>'

    def discarded_box(self, at: str, reason: str | None, hidden_from: str) -> str:
        """The note on a discarded task's or capture's page (mods log round 1, M0021)."""
        why = f": {esc(reason.rstrip('.'))}" if reason else ""
        return box(f"<b>Discarded</b> {esc(self.long(at[:10]))}{why}. It's hidden from {esc(hidden_from)}. Nothing is deleted: Bring back "
                   "restores it as it was.", "warn")

    # ---- the task page (the visual overhaul's O9, release 5.21, decisions 64 to 69) ----
    def has_agenda(self, t: Task) -> bool:
        """True when a task has open agenda items, or is an open meeting."""
        return bool(self.m.open_items_for(t.id)) or (t.meeting and is_work(t))

    def task_page(self, task_id: str, state: PageState, width: int = 600, part: str = "all") -> str:
        """The task's story, top to bottom: where it sits and what it is, its current status, When and Who, a meeting's
        agenda, its subtasks, Details folded to one line, then its history. ``width`` is the page's: from WIDE_PAGE, When,
        Who and Details move into a rail on the right, and narrower than SIDE_BY_SIDE, When and Who stack.

        Since the notes page (release 5.25), the browse tool draws it in two ``part``s with the page's editor between
        them: "top", all but the history, and "bottom", the history. "all" is both, for anything that reads the page. The
        browse tool has drawn its page from ``task_parts`` since release 5.84, and the Today side panel's detail, the last
        to draw the two parts, has since release 5.230; the parts stay for the tests that read the page without its
        history (its links and Details, ``tests/test_open_links.py`` and ``tests/test_link_names.py``)."""
        if part == "bottom":
            t = self.m.task(task_id)
            history = self.history(t, state, width=min(width, PAGE_MAX))
            return (f'<table width="{min(width, PAGE_MAX)}" cellspacing="0" cellpadding="0"><tr><td>{history}</td></tr></table>'
                    if width >= WIDE_PAGE else history)
        if part == "top":
            return self._task_top(task_id, state, width, history=False)
        return self._task_top(task_id, state, width, history=True)

    def _task_top(self, task_id: str, state: PageState, width: int, history: bool) -> str:
        t = self.m.task(task_id)
        head = (self.discarded_box(t.discarded, t.discard_reason, "the task tree, the lists, the pickers, search and the capacity calendar")
                if t.discarded else "") + self.page_head(t, state)  # mods log round 1, M0021
        when, who = group("When", self.when_rows(t)) + self.key_dates_block(t), group("Who", self.who_rows(t))
        # The Files and Links rows over the page's tasks, built once (release 5.278): the Links group's, and the history's
        # Files tab's.
        ids = self.m.scope_ids(t.id, state.scope, state.stop_at_projects)
        rows = self.page_rows(t, ids)
        wide = width >= WIDE_PAGE
        # Release 5.67, decision 316: after When and Who, in the rail on a wide page, its rows cut to the rail's width.
        links = self.links_group(t, self.page_links(t, ids, rows), RAIL if wide else width)
        inner = self.projects_inside(t, state)  # release 5.222 (decision 986): after Subtasks
        inside = section("Projects inside", f' <span class="rel">{esc(inner[0])}</span>') + inner[2] if inner else ""
        files = self.page_files(t, ids, rows)
        if wide:
            column = min(width, PAGE_MAX) - 24 - 1 - 20 - RAIL  # the main column's, beside the rail
            main = (head + self.status_block(t) + self.agenda_section(t) + self.subtask_section(t, state) + inside
                    + (self.history(t, state, width=column, files=files) if history else ""))
            return (f'<table width="{min(width, PAGE_MAX)}" cellspacing="0" cellpadding="0"><tr><td valign="top">{main}</td>'
                    f'<td width="24"></td><td width="1" class="rule"></td><td width="20"></td>'
                    f'<td width="{RAIL}" valign="top">{when}{who}{links}{self.details(t, state, rail=True)}</td></tr></table>')
        facts = (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: 8px"><tr><td width="50%" valign="top">{when}</td>'
                 f'<td width="50%" valign="top">{who}</td></tr></table>' if width >= SIDE_BY_SIDE else when + who)
        return (head + self.status_block(t) + facts + links + self.agenda_section(t) + self.subtask_section(t, state) + inside
                + self.details(t, state) + (self.history(t, state, width=width, files=files) if history else ""))

    # ---- the page in parts (release 5.84, the task pane review's T2: R1, R2, R6 and decisions P1, P4, P10; release 5.113's
    # facts grid took the fact line's and the When and who group's place, the task panel plan's decision 422) ----
    def task_parts(self, task_id: str, state: PageState, width: int = 600) -> dict[str, str]:
        """The page as the browse window draws it since release 5.84: the header (the path, title and description, and
        since release 5.113 the facts grid in place of the chips and the fact line), the status card's pieces with the
        status log behind it, and each section's summary (its count, and its command at the right), its few words for
        when it's closed (``<key>_short``) and its body; then the history's. Since release 5.113 there's no rail on a
        wide pane: the grid holds what it held, and the sections are the same at any width (the task panel plan's decision
        424). Everything here is also in ``task_page``, which draws the page as one, for reading."""
        t = self.m.task(task_id)
        out: dict[str, str] = {}
        out["head"] = (self.discarded_box(t.discarded, t.discard_reason, "the task tree, the lists, the pickers, search and the capacity calendar")
                       if t.discarded else "") + self.page_head(t, state, grid=self.facts_grid(t, width))
        out["title"] = t.title  # the sticky title line's words (release 5.86)
        out["status_name"], out["status_when"], out["status_age"], out["status_body"] = self.status_parts(t, acts=False)
        # The card's commands as buttons under its words (release 5.185, decision 859): address, words and tooltip, a line each.
        out["status_actions"] = "\n".join("\t".join(a) for a in self.status_actions(t))
        out["status_wait"], out["status_wait_tip"], out["status_wait_late"] = self.wait_parts(t)
        # The History behind the card (release 5.203, decisions 901, 902 and 921): the owner's updates, Show every change.
        log_html, out["status_log_summary"] = self.history_log(task_id, state)
        out["status_log"] = log_html or '<p class="note">No changes yet.</p>'
        # A project's History gathers its work's updates (release 5.222, decision 987), read when the fold opens
        # (``work_history``): "1" when there's a work or an inner project to read.
        out["status_log_work"] = "1" if self.has_work_history(task_id) else ""
        if out["status_log_work"] and not log_html:
            out["status_log"] = ""  # the project's own History is empty, In its work follows
        kd = self.key_dates_block(t)
        if kd:
            kds = self.m.key_dates_of(t.id)
            open_n = sum(1 for x in kds if not x.done)
            out["key_dates_short"] = f"{open_n} open" if open_n != len(kds) else str(len(kds))
            out["key_dates_summary"], out["key_dates"] = section_head(out["key_dates_short"]), split_section(kd)[1]
        agenda = self.agenda_section(t)
        if agenda:
            n_open = len(self.m.open_items_for(t.id))
            out["agenda_short"] = f"{n_open} open"
            out["agenda_summary"] = section_head(out["agenda_short"], link(f"agenda:{t.id}", "Open agenda", quiet="cmd"))
            out["agenda"] = split_section(agenda)[1]
        # A meeting's Summary (release 5.170, the discussions plan's decisions 796 and 798): its notes' summaries and its
        # transcripts, above the notes, with Add summary… and Add transcript… at the right.
        said = self.summary_section(t)
        if said:
            out["summary_short"], out["summary_summary"], out["summary"] = said
        # Subtasks, the work only, or on a meeting's page its Follow-ups (release 5.142, decision 611).
        subtasks = self.subtask_section(t, state)
        if subtasks:
            key = "follow_ups" if t.meeting else "subtasks"
            kids = [self.m.task(k) for k in (self.follow_up_ids(t) if t.meeting else self.work_ids(t.id))]
            closed = sum(1 for k in kids if k.state == "Closed")
            n_open = sum(is_open(k) for k in kids)
            out[key + "_short"] = (f"{len(kids)} made here · {n_open} open" if t.meeting and all(t.id not in self.m.parents_of(k.id) for k in kids)
                                   else f"{n_open} of {len(kids)} open")
            bar = f'<img src="progress:{closed}:{len(kids)}" width="{PROGRESS_WIDTH}" height="4" title="{closed} of {len(kids)} closed">'
            out[key + "_summary"] = section_head(f'{esc(out[key + "_short"])} &nbsp;{bar}',
                                                 link(f"new:{t.id}", "New task under this one", "A new task under this one (T)", "cmd"), raw=True)
            out[key] = split_section(subtasks)[1]
        # Projects inside (release 5.222, the project plan's decision 986): the nearest projects below, after Subtasks, with
        # the switch on or off.
        inner = self.projects_inside(t, state)
        if inner:
            out["projects_inside_short"], out["projects_inside_summary"], out["projects_inside"] = inner
        # Meetings (release 5.140, the notes consolidation plan's decision 607): every meeting under the task, or whose
        # notes made, named or decided something on it or a task under it, newest first, after Subtasks and before
        # Decisions, with Meeting notes at the right; the section isn't there when there's none. Since release 5.222
        # (decision 986) the sections below gather the task's work, not going into a project below it, unless Include
        # inner projects is on. Since release 5.266 (release K, 1106: one list, not two) a project's isn't there: its
        # Meetings heading, on its notes, lists them.
        met = meeting_rows.rows(self.m, t.id, state.stop_at_projects) if not self.m.is_project(t.id) else []
        if met:
            out["meetings_short"] = f"{len(met)} · last {self.day(met[0].day)}"
            out["meetings_summary"] = section_head(out["meetings_short"], link(f"meetingnotes:{t.id}", "Discussion or meeting", MEETING_NOTES_TIP, "cmd"))
            out["meetings"] = self.meeting_rows_html(t, met, state)
        ids = self.m.scope_ids(t.id, state.scope, state.stop_at_projects)
        # Decisions (release 5.124, decisions 477 to 479): the task's and its subtasks' decisions, newest first, after
        # Subtasks and before Email conversations, with Copy at the right; the section isn't there when they have none.
        found = decisions.of_tasks(self.m, ids)  # their words are read for the rows shown (decision_rows)
        if found:
            out["decisions_short"] = str(len(found))
            out["decisions_summary"] = section_head(out["decisions_short"], link(f"copydecisions:{t.id}", "Copy", COPY_DECISIONS_TIP, "cmd"))
            out["decisions"] = self.decision_rows(t, found, state)
        # Email conversations (release 5.122, decisions 455 and 456): the task's and its subtasks' emails, a row per
        # conversation; the section isn't there when they have none.
        convs = email_conversations.for_tasks(self.m, ids)
        if convs:
            n = sum(len(cv.emails) for cv in convs)
            out["emails_short"] = f"{len(convs)} · {n} email{'s' if n != 1 else ''}"
            out["emails_summary"] = section_head(out["emails_short"], link(f"tmail:{t.id}", "New T-mail", NEW_T_MAIL_TIP, "cmd"))
            out["emails"] = self.conversation_rows(t, convs, ids, state)
        # Since release 5.278 (release D, decision 1333) the Files and Links groups share one build of the work window's
        # rows over the page's tasks: the links that aren't files are the Links group's, the rest the Files group's.
        rows = self.page_rows(t, ids)
        xs = self.page_links(t, ids, rows)
        links = self.links_group(t, xs, width)
        if links:
            out["links_short"] = str(len(xs))
            out["links_summary"], out["links"] = section_head(out["links_short"]), split_section(links)[1]
        files = self.page_files(t, ids, rows)
        # Find files opens from here (release 5.98, the consolidation plan's decision 389), and with O; so the group shows
        # with no files too, as the mock has it, and Find files always has a way in by the mouse.
        out["files"] = self.files_body(t, ids, FILES_SHOWN, intro=False, rows=files, width=width)
        out["files_short"] = str(len(files)) if files else "none yet"
        out["files_summary"] = section_head(out["files_short"], link(f"taskview:{t.id}", "Find files", FIND_FILES_TIP, "cmd"))
        out["details"] = grid_column(self.details_rows(t))
        out["details_short"] = " · ".join(f"{k} {v}" for k, v in t.references.items())
        out["details_summary"] = section_head(out["details_short"])
        out["history"] = self.history(t, state, HISTORY_TABS, width=width, files=files)
        n = self.history_counts(ids, files=files)["notes"]
        out["history_short"] = f"{n} capture{'s' if n != 1 else ''}"
        out["history_summary"] = section_head(out["history_short"])
        return out

    def summary_section(self, t: Task) -> tuple[str, str, str] | None:
        """A meeting's Summary section (release 5.170, decisions 796 to 798): each summary of its notes, newest first, with
        the day and the capture it's on, then its transcripts, each opening in its own program; at the right Add summary…
        (Edit summary… once there's one), Add transcript… and, since release 5.287 (decision 1258), Process with Copilot… (Prepare for
        Copilot… until release 5.297) in the accent. On a meeting's page always, so the two are there to use;
        elsewhere only when a capture on the task holds a summary or a transcript. Its few words, its head and its body."""
        sums = transcripts.summaries(self.m, t.id)
        said = transcripts.meeting_transcripts(self.m, t.id)
        if not (t.meeting or sums or said):
            return None
        rows = []
        for cid, text in sums:
            c = self.m.captures[cid]
            body = "<br>".join(esc(line) for line in text.strip().split("\n"))
            rows.append(f'<p style="margin: 0 0 2px 0">{body}</p><p class="sub" style="margin: 0 0 8px 0">{esc(self.day(c.saved))} · '
                        f'{link(f"capture:{cid}", cid, "Its capture", "tq")}</p>')
        if said:
            names = " &nbsp;".join(link(f"opensaved:{d.id}", d.name, "Open the transcript in its own program", "tl") for d in said)
            rows.append(f'<p class="sub" style="margin: 0">Transcript{"s" if len(said) > 1 else ""}: {names}</p>')
        if not rows:
            rows.append('<p class="note">No summary or transcript yet. A summary from the call, or the recording\'s '
                        "transcript, can be pasted in here.</p>")
        short_words = " · ".join([f"{len(sums)} summar{'ies' if len(sums) != 1 else 'y'}"] * bool(sums)
                                 + [f"{len(said)} transcript{'s' if len(said) != 1 else ''}"] * bool(said)) or "none yet"
        actions = (link(f"addsummary:{t.id}", "Edit summary…" if sums else "Add summary…", "Paste the summary: a Zoom AI summary, or one made later", "cmd")
                   + " &nbsp;" + link(f"addtranscript:{t.id}", "Add transcript…", "Paste the transcript: kept whole as a file of the meeting's", "cmd"))
        if t.meeting:  # a meeting's only (release 5.287, decision 1258): the section also shows on a task with a summary
            actions += " &nbsp;" + link(f"prepare:{t.id}", PREPARE, PREPARE_TIP, "cmdgo")
        return short_words, section_head(short_words, actions, raw=True), "".join(rows)

    def facts_grid(self, t: Task, width: int = 600) -> str:
        """The task's facts as one grid under its title (release 5.113, the task panel plan's decision 422): its state
        with its flags, then its dates (When's rows) on the left; its people (Who's rows) and its labels on the right; each
        a grey name beside its value, all at the Body size. From SIDE_BY_SIDE wide the two sit side by side, below it one
        under the other. It takes the place of the chips, the fact line and the When and who group. A collection's has its
        kind and labels alone (release 5.167, decision 781)."""
        if t.collection:
            left, right = [("Kind", self.status_value(t))], []
        else:
            left = [("State", self.status_value(t)), *self.when_rows(t)]
            right = list(self.who_rows(t))
        labels = self.labels_value(t)
        if labels:
            right.append(("Labels", labels))

        column = grid_column
        if width >= SIDE_BY_SIDE:
            wide = f'width="{GRID_MAX}"' if width >= WIDE_PAGE else 'width="100%"'
            html = (f'<table {wide} cellspacing="0" cellpadding="0" class="grid"><tr><td width="50%" valign="top">{column(left)}</td>'
                    f'<td width="50%" valign="top">{column(right)}</td></tr></table>')
        else:
            html = f'<table width="100%" cellspacing="0" cellpadding="0" class="grid"><tr><td>{column(left + right)}</td></tr></table>'
        # One size on the grid: the grey words (how far off a date is, "No due date") are Body size here, not Caption (R10).
        return html.replace('class="rel"', 'class="relb"').replace('class="sub"', 'class="relb"')

    def status_value(self, t: Task) -> str:
        """The grid's Status: the state's mark and name, which open the state menu (a discarded task's are only words),
        then its priority, flags and kind as chips, as a chip says something needs a look (the visual review's V6)."""
        if t.collection:  # release 5.167 (decision 781): a folder, which opens Archive and Make it a task
            word = "Collection, archived" if t.state == "Closed" else "Collection"
            if t.discarded:
                return f"{self.mark(t)} {esc(word)}"
            return (f'<a href="state:{t.id}" title="A collection. Click to archive it, or make it a task." style="text-decoration: none">'
                    f'<span class="pill">&nbsp;{self.mark(t)} <span class="tl">{esc(word)}</span>{CHEVRON_DOWN}&nbsp;</span></a>')
        if t.discarded:
            state = f"{self.mark(t)} {esc(t.state)}"
        else:
            # On a soft fill (release 5.185, decision 859): square-cornered, as rich text rounds nothing.
            state = (f'<a href="state:{t.id}" title="{esc(t.state)}. Click to change the state." style="text-decoration: none">'
                     f'<span class="pill">&nbsp;{self.mark(t)} <span class="tl">{esc(t.state)}</span>{CHEVRON_DOWN}&nbsp;</span></a>')
        state += self.kind_html(t)  # the kind's mark in the "↻ Weekly" chip's place (release 5.168, decision 786)
        # A meeting's dates already say it's one ("Next meeting", "Meeting"), so its chip would say it twice.
        said = t.meeting and any("eeting" in k for k, _ in self.when_rows(t))
        flags = (self.priority_chip(t) + self.markers_html(t, critical=False, routine=False) + (" " + chip("Meeting", "routine") if t.meeting and not said else "")
                 + (" " + chip("Plant event", "new") if t.plant_event else ""))
        return state + (f" &nbsp;{flags.strip()}" if flags.strip() else "")

    def labels_value(self, t: Task) -> str:
        """The grid's Labels: each label's name, which opens its page; an inherited one in the secondary colour."""
        return ", ".join(link(label_href(name), name, "Inherited from a parent task" if inherited else "Set on this task", "tq" if inherited else "tl")
                         for name, inherited in self.m.labels_of(t.id))

    def page_head(self, t: Task, state: PageState, fact: str = "", grid: str | None = None) -> str:
        """The path (none for a top-level task), the title, the state, flags and labels, ``fact`` (the fact line, release
        5.84) and the description in two lines. With ``grid`` (the facts grid, release 5.113) the description follows the
        title and the grid takes the place of the chips and the fact line."""
        m = self.m
        chains = [c for c in m.chains_of(t.id) if len(c) > 1]
        crumbs = ""
        if chains:
            more = ""
            if len(chains) > 1:
                others = "\n".join(" › ".join(m.task(x).title for x in c[:-1]) for c in chains[1:])
                more = f' &nbsp;<span class="rel" title="{esc(plain_tip(others))}">+{len(chains) - 1} more path{"s" if len(chains) > 2 else ""}</span>'
            crumbs = f'<p class="crumbs">{" › ".join(self.task_link(x, "tq") for x in chains[0][:-1])} ›{more}</p>'
        labels = "".join(f' <a href="{esc(label_href(name))}" title="{"Inherited from a parent task" if inherited else "Set on this task"}">'
                         f'{chip(name, "lbli" if inherited else "lbl")}</a>' for name, inherited in m.labels_of(t.id))
        tags = (self.state_button(t) + self.priority_chip(t) + self.markers_html(t, critical=False) + (" " + chip("Meeting", "routine") if t.meeting else "")
                + (" " + chip("Plant event", "new") if t.plant_event else "") + labels)
        desc = ""
        if t.description:
            short_text = clip(t.description, DESC_CHARS)
            folded = short_text != t.description
            more = f' {link("fold:desc", "Less" if state.desc else "More")}' if folded else ""
            desc = f'<p class="desc">{multiline(t.description if state.desc or not folded else short_text)}{more}</p>'
        origin = m.origins.get(t.id)
        made = ""
        if origin:  # release 5.44: the template it came from
            gone = " (discarded)" if origin.discarded else ""
            made = f'<p class="rel">From template: {link(f"tplrow:{origin.row}", " › ".join(origin.path), "Open it in Templates", "tq")}{gone}</p>'
        if grid is not None:
            return f'{crumbs}{page_title(esc(t.title), t.id)}{desc}{made}{grid}'
        return f'{crumbs}{page_title(esc(t.title), t.id)}<p class="tags">{tags}</p>{fact}{desc}{made}'

    def state_button(self, t: Task) -> str:
        """The task's state under its title: a link that opens the state menu, with its chevron, as a page has no hover to show
        it on (release 5.76, round 7's decision 361). A discarded task's is only its chip."""
        if t.discarded:
            return state_chip(t.state)
        return (f'<a href="state:{t.id}" title="{esc(t.state)}. Click to change the state." style="text-decoration: none">'
                f'{state_chip(t.state)}{CHEVRON_DOWN}</a>')

    def status_since(self, t: Task) -> str | None:
        """When the current status last changed: its latest status log entry, or the day the task was made, for a status
        that came with it (the Excel import's)."""
        changes = [e.at for e in self.m.status_log_of(t.id) if e.field == "Current status"]  # the task's own, indexed
        return max(changes)[:10] if changes else t.created[:10] if t.current_status else None

    def status_actions(self, t: Task) -> list[tuple[str, str, str]]:
        """The status card's commands (release 5.139, decisions 581 and 583), as (address, words, tooltip): Got it while the
        task waits, then Log progress…; none for a closed task, a discarded one or a collection. Buttons on the task page's
        card since release 5.185 (the redesign's decision 859); links at the end of the card's words where it's drawn as HTML."""
        if t.collection or t.state == "Closed" or t.discarded:
            return []
        acts = [(f"progress:{t.id}", "Log progress…", "A line of what you did, who you're waiting on and when to follow up")]
        w = waits.current(self.m, t.id)
        if w is not None:
            acts.insert(0, (f"gotit:{t.id}", "Got it", waits.got_it_tip(w)))
        return acts

    def status_parts(self, t: Task, acts: bool = True) -> tuple[str, str, str, str]:
        """The status card's pieces (release 5.84): its name, the date its text last changed, how long ago that was (the
        date's tooltip, release 5.83's R7) and its body. A collection's card says what it is (release 5.167, decision 779).
        With ``acts`` the body ends with the card's commands as links (``status_actions``); without, the task page's and the
        workspace's cards show them as buttons (release 5.185)."""
        if t.collection:
            return "A collection", "", "", ('<span class="sub">A place for notes, files, links, captures and tasks. It is not work, so it '
                                            "has no state, dates or people, and it isn't on Today, the Priorities board, the Timeline or "
                                            "the weekly review. Its tasks are, as any others.</span>")
        name = "Last update" if t.state == "Closed" else "Latest update"
        since = self.status_since(t)
        when = self.long(since) if t.current_status and since else ""
        age = ago(to_date(since), self.today) if when else ""
        body = (multiline(t.current_status) if t.current_status
                else f'<span class="sub">No update yet.</span> {link(f"update:{t.id}", "Add one", "Update this task")}')
        commands = self.status_actions(t) if acts else []
        if commands:  # Log progress, and Got it while it waits (release 5.139, decisions 581 and 583)
            body += f'<br><span class="sub">{" · ".join(link(href, words, tip) for href, words, tip in commands)}</span>'
        return name, when, age, body

    def wait_parts(self, t: Task) -> tuple[str, str, str]:
        """The status card's waiting mark (release 5.139, decision 580): "waiting on Dana since Thu · follow up Tue", or "no
        reply from Dana since Thu" from the follow-up day (then "1" in the third, for the caution colour), and its tooltip;
        empty strings when the task isn't waiting. A wait on a meeting says its day (release 5.345, decision 1759). It replaces 5.125's "asked Mon" (decision 593)."""
        w = waits.current(self.m, t.id)
        if w is None:
            return "", "", ""
        return waits.words(self.m, w, self.today), waits.tip(self.m, w, self.today), "1" if w.late(self.today) else ""

    def status_block(self, t: Task) -> str:
        """The page's one tinted block: where the task stands, the date that was written, and the waiting mark while the
        task waits (release 5.139; "asked Mon" in 5.125)."""
        name, date, age, body = self.status_parts(t)
        wait, wait_tip, late = self.wait_parts(t)
        when = f'<td align="right" class="rel" title="The latest update was written {age}">{esc(date)}</td>' if date else ""
        if wait:
            shown = f'<span class="over">{esc(wait)}</span>' if late else esc(wait)
            when += f'<td align="right" class="rel" width="1" title="{esc(plain_tip(wait_tip))}">&nbsp;·&nbsp;{shown}</td>'
        return (f'<table width="100%" cellspacing="0" cellpadding="12" style="margin-top: 12px"><tr><td class="stat">'
                f'<table width="100%" cellspacing="0" cellpadding="0"><tr><td class="sk">{name}</td>{when}</tr></table>'
                f'<p class="stext">{body}</p></td></tr></table>')

    def days(self, day: date) -> str:
        """How far off a date is, in words, in critical red once it's passed."""
        text = esc(days_words(day, self.today))
        return f'<span class="over">{text}</span>' if day < self.today else text

    def key_dates_block(self, t: Task) -> str:
        """Its key dates (release 5.31, the key dates plan), under When: a line each, in its order, with its Done tick
        (decision 148), its dates (how far off while it's open), its description, ⚑ for a plant activity and a red ◆ for a
        deadline, done ones grey (decision 153), and Make it a subtask (item 61)."""
        from docrepo import key_dates

        kds = self.m.key_dates_of(t.id)
        if not kds:
            return ""
        today, lines = self.today, []
        for kd in kds:
            done = bool(kd.done)
            tick = link(f"kd:{'undone' if done else 'done'}:{kd.id}", "☑" if done else "☐",
                        "Not done after all" if done else "Mark it done: off Today and the Overdue list, logged")
            when = esc(key_dates.when_text(kd, today))
            _, last = key_dates.first_last(kd)
            if not done and is_open(t) and (kd.end or last >= today):
                when += f' <span class="rel">{self.days(last)}</span>'
            what = esc(kd.description) if kd.description else '<span class="sub">Key date</span>'
            marks = (' <span class="caution">⚑ plant activity</span>' if kd.plant else "") + \
                    (' <span class="critical">◆</span> <span class="rel">deadline</span>' if kd.deadline else "")
            # Kept on one line (no-break spaces), so a narrow column doesn't split it.
            sub = link(f"kd:subtask:{kd.id}", "Make it a subtask".replace(" ", "\u00a0"), "A subtask of this task with these dates, in its place", quiet="tq")
            text = f"{when}<br>{what}{marks}"
            if done:
                text = f'<span class="faint"><s>{key_dates.when_text(kd, today)}</s><br>{esc(kd.description or "Key date")}</span>' \
                       f' <span class="rel">done {esc(self.long(kd.done))}</span>'
            lines.append(f'<tr><td valign="top" width="18">{tick}</td><td valign="top">{text} <span class="rel">· {sub}</span></td></tr>')
        open_n = sum(1 for kd in kds if not kd.done)
        count = f' <span class="rel">{open_n} open</span>' if open_n != len(kds) else ""
        return section("Key dates", count) + f'<table cellspacing="0" cellpadding="3">{"".join(lines)}</table>'

    def when_rows(self, t: Task) -> list[tuple[str, str]]:
        """Only the dates that say something. Due is always there, so a missing one is still seen, unless a deadline takes
        its place (mods log round 1, M0003)."""
        today, rows, open_ = self.today, [], is_open(t)

        def dated(value: str | date, extra: str = "") -> str:
            d = to_date(value)
            return esc(long_date(d, today)) + (f' <span class="rel">{self.days(d)}</span>' if open_ else "") + extra

        def note(text: str) -> str:
            return f'<br><span class="rel">{esc(text)}</span>'

        if t.state == "Closed":
            rows.append(("Closed", esc(self.long(t.closed)) if t.closed else "Closed"))
        nxt = due_of(t, today) if t.recurrence and open_ else None
        if nxt:
            rows.append(("Next meeting" if t.meeting else "Next due", dated(nxt.date)))
        elif t.due:
            same = t.deadline == t.due
            rows.append(("Due", dated(t.due, note("Deadline too" + (f" · {t.deadline_desc}" if t.deadline_desc else "")) if same else "")))
        elif held_on(t):  # a meeting's day, with no Due to count down to (release 5.82)
            rows.append(("Meeting", esc(long_date(held_on(t), today))))
        elif t.state != "Closed" and not t.recurrence and not t.deadline:
            rows.append(("Due", '<span class="sub">No due date</span>'))
        if t.deadline and t.deadline != t.due:
            rows.append(("Deadline", dated(t.deadline, note(t.deadline_desc) if t.deadline_desc else "")))
        if open_ and t.start and to_date(t.start) > today and not held_on(t):
            rows.append(("Starts", dated(t.start)))
        if t.duration:  # release 5.46
            rows.append(("Duration", esc(f"{t.duration} day{'' if t.duration == 1 else 's'}, through weekends" if t.calendar_days
                                         else f"{t.duration} workday{'' if t.duration == 1 else 's'}")))
        for f, tie in t.ties.items():  # release 5.50: "3 workdays after Line 2 outage ends", linked
            source = self.m.tasks.get(tie.source)
            name = link(f"task:{tie.source}", source.title) if source else "a task"
            if tie.key_date is not None:
                name += esc(ties.name_in(self.m, tie)[len(source.title):]) if source else ""
            waits = "" if ties.ref_in(self.m, tie) else note("Waiting for that date")
            rows.append((f"{ties.FIELDS[f]} tied", ties.words(tie, name) + (' <span class="rel">discarded</span>' if source and source.discarded else "") + waits))
        tied = self.m.tied_to(t.id)
        if tied:
            mine = ties.tops(self.m.parents_of, t.id)

            def named(x: Task) -> str:
                top = next(iter(ties.tops(self.m.parents_of, x.id)))
                other = "" if ties.tops(self.m.parents_of, x.id) & mine or top == x.id else f' <span class="rel">{esc(self.m.task(top).title)}</span>'
                return link(f"task:{x.id}", x.title, quiet="tl") + other
            rows.append(("Tied to this", ", ".join(named(x) for x in tied[:5]) + (f' <span class="rel">and {len(tied) - 5} more</span>' if len(tied) > 5 else "")))
        if open_ and t.reminder:
            r = to_date(t.reminder)
            rows.append(("Reminder", f'{esc(long_date(r, today))} <span class="rel">{ago(r, today) if r < today else days_words(r, today)}</span>'))
        if open_ and t.reminder_repeat:  # release 5.117, decision 416
            until = f", until {long_date(to_date(t.reminder_until), today)}" if t.reminder_until else ""
            rows.append(("Repeats", f'{esc(repeats.describe(t.reminder_repeat))}<span class="rel">{esc(until)}</span>'))
        if open_ and (t.reviewed or t.review_every is not None):  # release 5.128 (the weekly review, decisions 498 and 499)
            every = review_every_words(t.review_every)
            if t.reviewed:
                r = to_date(t.reviewed)
                rows.append(("Reviewed", f'{esc(long_date(r, today))} <span class="rel">{ago(r, today)}'
                                         f'{esc(f" · {every.lower()}") if every else ""}</span>'))
            else:
                rows.append(("Review", esc(every or "")))
        on = self.m.agendas_on(t.id)
        if on:
            def when_met(target: str) -> str:
                meeting = target in self.m.tasks and self.m.task(target).meeting
                return f' <span class="rel">{esc(self.m.meeting_when(target, today))}</span>' if meeting else ""
            rows.append(("Agenda", "<br>".join(self.target_link(a.target, "tl") + when_met(a.target) for a in on)))
        return rows

    def avatar(self, person_id: str) -> str:
        """A person's initials in a circle, drawn by the browse window's page view; the owner gets a figure, as their name is
        Me, so "Me" isn't said twice."""
        name = self.m.person_name(person_id)
        key = "me" if person_id == self.me else initials(name)
        return f'<img src="avatar:{quote(key, safe="")}" width="20" height="20" style="vertical-align: middle" title="{esc(plain_tip(name))}">'

    def who_rows(self, t: Task) -> list[tuple[str, str]]:
        """Faces first, then names and hours."""
        per = " per occurrence" if t.recurrence else ""

        def people(ids: list[str], hours: float | None, role: str) -> str:
            # Release 5.46: hours a day show beside the total worked out from them, or ask for a length, as hours a week do since
            # release 5.49. Release 5.47: each person's own hours, by their Involvement, which says so.
            stated_rate = t.rate_of(role)
            rate = f"{num(stated_rate[0])} h a {stated_rate[1]}" if stated_rate else ""

            def text(p: str) -> str:
                share = t.share(role, p)
                tail = f"{share}%" if share != 100 else rate
                if hours:
                    return f"{num(round(hours * share / 100, 2))} h{per}" + (f" · {tail}" if tail else "")
                if rate:
                    return f"{rate}, needs a length"
                return tail

            return "<br>".join(f'{self.avatar(p)} {link(f"person:{p}", self.m.person_name(p), quiet="tl")}' + (f' <span class="rel">{esc(text(p))}</span>' if text(p) else "")
                               for p in ids)

        rows = []
        if t.leads:
            rows.append(("Leads" if len(t.leads) > 1 else "Lead", people(t.leads, t.lead_hours, "lead")))
        if t.assignees:
            rows.append(("Assignees" if len(t.assignees) > 1 else "Assignee", people(t.assignees, t.assignee_hours, "assignee")))
        return rows or [("People", '<span class="sub">No one yet</span>')]

    def mark(self, t: Task) -> str:
        """A task's state as its small mark, with the state's name as its tooltip."""
        state = "Collection" if t.collection else t.state  # a collection's folder (release 5.167)
        return f'<img src="mark:{MARKS.get(state, "ns")}" width="14" height="14" style="vertical-align: middle" title="{esc(state)}">'

    def agenda_section(self, t: Task) -> str:
        """A meeting's (or any agenda target's) open agenda items: for a meeting, they're what's next."""
        items = self.m.open_items_for(t.id)
        if not items:
            return ""
        rows = []
        marks = task_tile.marks(self.m, self.today)
        for a in items:
            note = f'<span class="sub">{esc(clip(a.note, 90))}</span>' if a.subject and a.note else ""
            added = f'<span class="rel">added {esc(self.day(a.added))}</span>'
            if a.subject and a.subject in self.m.tasks:  # a task tile (release 5.138, decision 577); every row is on this agenda
                tile = task_tile.tile(self.m, a.subject, self.today, marks, hide=("agenda",))
                rows.append(task_tile.html(tile, lambda href, text: link(href, text, quiet="tl"), " · ".join(x for x in (note, added) if x)))
            else:
                rows.append(f'<tr><td class="tile" width="20"></td><td class="tile">{esc(a.note)} {added}</td><td class="tile"></td>'
                            f'<td class="tile"></td></tr>')
        return (section("Agenda", f' <span class="rel">{len(items)} open</span> &nbsp;{link(f"agenda:{t.id}", "Open agenda")}')
                + f'{ROWS}{"".join(rows)}</table>')

    def work_ids(self, task_id: str) -> list[str]:
        """A task's subtasks that are the work (release 5.142, the notes consolidation plan's decision 611): those that
        aren't meetings, which the Meetings section lists instead."""
        return [k for k in self.m.children_of(task_id) if not self.m.task(k).meeting]

    def follow_up_ids(self, t: Task) -> list[str]:
        """A meeting's follow-ups (decision 611): the live tasks its notes made, wherever they are now, oldest first, then
        any other task under it that isn't a meeting. Since release 5.284 a task made from any of the meeting's holders
        (``transcripts.holders``: its notes, or the capture holding its transcript) counts, so a follow-up settled from a
        meeting with only a transcript is listed too."""
        notes = {c.id for c in transcripts.holders(self.m, t.id)}
        made = [c.created_task for c in sorted(self.m.captures.values(), key=lambda c: c.id)
                if c.from_notes in notes and c.item == "task" and not c.discarded and c.created_task in self.m.tasks
                and not self.m.tasks[c.created_task].discarded]
        return list(dict.fromkeys([*made, *self.work_ids(t.id)]))

    def subtask_section(self, t: Task, state: PageState) -> str:
        """How far along the subtasks are, the ones still to do, and the closed ones behind Show closed. Since release
        5.142 (decision 611) the work only: the meetings under it are in Meetings. A meeting's page has its Follow-ups."""
        if t.meeting:
            return self.task_rows_section("Follow-ups", t, self.follow_up_ids(t), state)
        return self.task_rows_section("Subtasks", t, self.work_ids(t.id), state)

    def projects_inside(self, t: Task, state: PageState) -> tuple[str, str, str] | None:
        """Projects inside (release 5.222, the design workspace's docs/mods/project-plan.md, decision 986): a task's inner
        projects (``Model.inner_projects``), each a tile, a click opening it, with its latest update and its day under it;
        one deeper down says what it's under. Shown when there's one, with Include inner projects on or off, whose state
        its few words say. Its few words, its head and its body; None when there's none."""
        inner = self.m.inner_projects(t.id)
        if not inner:
            return None
        work = set(self.m.work_of(t.id))
        marks = task_tile.marks(self.m, self.today)
        rows = []
        for x in inner:
            parents = self.m.parents_of(x)
            up = next((p for p in parents if p in work), parents[0] if parents else t.id)
            where = "" if up == t.id else f'<span class="sub">· under {esc(self.m.task(up).title)}</span>'
            rows.append(task_tile.html(task_tile.tile(self.m, x, self.today, marks, under=up), lambda href, text: link(href, text, quiet="tl"), where))
            rows.append(f'<tr><td width="20"></td><td colspan="3" style="padding-top: 0px; padding-bottom: 6px">{self.update_line(self.m.task(x))}</td></tr>')
        short_words = str(len(inner)) + (" · their work included" if state.inner_projects else "")
        if state.inner_projects:
            act = link("innerprojects:off", "Leave their work out",
                       "Include inner projects is on: their notes, meetings, decisions, emails and files are gathered on this page "
                       "too. Click to leave them to each project (also in the History's menu of which tasks to show)", "cmd")
        else:
            act = link("innerprojects:on", "Include their work",
                       "Each project inside gathers its own notes, meetings, decisions, emails and files. Click to gather them on "
                       "this page too: Include inner projects (also in the History's menu of which tasks to show)", "cmd")
        return short_words, section_head(short_words, act), f'{ROWS}{"".join(rows)}</table>'

    def task_rows_section(self, title: str, t: Task, ids: list[str], state: PageState) -> str:
        """Subtasks' (or a meeting's Follow-ups') rows: the open ones, the closed ones behind Show closed. A follow-up that
        isn't under the meeting says where it is."""
        kids = [self.m.task(k) for k in ids]
        if not kids:
            return ""
        closed = [k for k in kids if k.state == "Closed"]
        shown = [k for k in kids if k.state != "Closed"] + (closed if state.closed else [])
        rows = []
        marks = task_tile.marks(self.m, self.today)
        for k in shown:
            # A task tile (release 5.138, the task tile plan's decision 577): the circle opens the state menu, the title is cut
            # to fit, then the flag, the two-parents mark, who it's with, the marks and the days. Before 5.138 the date itself.
            who = ([*k.leads, *k.assignees] or [None])[0]
            # A follow-up not under the meeting says where it is (release 5.142, decision 611), before who it's with.
            parents = self.m.parents_of(k.id)
            where = (f'<span class="sub">· under {esc(self.m.task(parents[0]).title)}</span>'
                     if t.meeting and parents and t.id not in parents else "")
            tile = task_tile.tile(self.m, k.id, self.today, marks, under=t.id)
            context = " ".join(x for x in (where, self.avatar(who) if who else "") if x)
            rows.append(task_tile.html(tile, lambda href, text: link(href, text, quiet="tl"), context))
        count = f'{sum(is_open(k) for k in kids)} of {len(kids)} open'
        bar = f' <img src="progress:{len(closed)}:{len(kids)}" width="{PROGRESS_WIDTH}" height="4" title="{len(closed)} of {len(kids)} closed">'
        toggle = (f'<p class="more">{link("fold:closed", "Hide closed" if state.closed else f"Show {len(closed)} closed")}</p>' if closed else "")
        return (section(title, f' <span class="rel">{count}</span>{bar} &nbsp;{link(f"new:{t.id}", "New task under this one", "A new task under this one (T)")}')
                + f'{ROWS}{"".join(rows)}</table>{toggle}')

    def reference_value(self, name: str, value: str) -> str:
        """A reference field's value in Details: a link to its page when Settings gives the field a link address (release
        5.67, decision 320), with Copy (the value) and Copy link; with no link address, Copy and Add a link (to Settings)."""
        copy = link("copyref:" + quote(name, safe=""), "Copy", f"Copy {name} {value}")
        address = reference_link(self.reference_links.get(name), value)
        if not address:
            return f'{esc(value)} &nbsp;{copy} &nbsp;{link("settings:reference", "Add a link", f"Give {name} a link address in Settings", "tq")}'
        return (f'{link("openurl:" + quote(address, safe=""), value, f"Opens in your browser: {address}")} &nbsp;{copy}'
                f' &nbsp;{link("copyaddr:" + quote(address, safe=""), "Copy link")}')

    def page_links(self, t: Task, ids: list[str] | None = None, rows: list | None = None) -> list:
        """The links the Links group lists (release 5.278, release D, decision 1333): the work window's rows over the
        page's tasks ``ids`` (``page_rows``; ``rows`` when they're built already) whose chip is Links, so only the links
        that aren't files (a link to a file is listed among the files, decision 1323): a link to a page, a channel, a report
        or a library, a folder, a reference field's link and a link in the notes, on the task or on a task the page
        gathers. In the Links group's order (release 5.67, decision 316): the reference fields' links, then the links and
        folders, those pinned on the task first, the newest first, then the links in the notes. No ``ids``: the page's
        own scope as it opens (``PageState``)."""
        if rows is None:
            st = PageState()
            ids = self.m.scope_ids(t.id, st.scope, st.stop_at_projects) if ids is None else ids
            rows = self.page_rows(t, ids)
        xs = sorted((r for r in rows if r.chip == "Links"), key=lambda r: r.added, reverse=True)
        xs.sort(key=lambda r: (LINK_ORDER.get(r.kind, 1), not r.pinned, r.pin))  # stable: each part newest first
        return xs

    def link_row(self, t: Task, r, room: int) -> str:
        """A link's row in the Links group (release 5.278, decision 1333), one line: its mark, its name (a click opens it, a
        folder in File Explorer), the pin when it's pinned on the task, ↑ or ↳ when it's on another task the page gathers
        (``arrow_chip``), its second line in grey, then Copy link (Copy path for a folder). ``room``: the characters its
        line holds (``link_room``); a name longer than the room is cut (``cut_name``), the whole in its tooltip, and the
        second line is cut to what's left, or left out."""
        folder = r.kind == "Folder"
        d = self.m.documents.get(r.document) if r.document else None
        address = (d.original if d is not None and d.original else "") if folder else r.address
        mark = (LINK_MARKS.get(r.kind) or (f"ft:{r.type}" if r.type and r.type != "link" else "lk:link"))
        opens = f"Opens in File Explorer: {address}" if folder else f"Opens in your browser: {address}"
        pin = ' <img src="lk:pin" width="12" height="12" title="Pinned on this task">' if r.pinned else ""
        arrow = self.arrow_chip(r.task, r.arrow)
        words = "Copy path" if folder else "Copy link"
        copy = link("copyaddr:" + quote(address, safe=""), words, f"Copy {address}", "tq")
        extras = len(words) + 2 + (2 if pin else 0) + (2 if arrow else 0)
        fits = max(NAME_LEAST, room - extras - 1)
        shown = cut_name(r.name, fits)
        tip = f"{r.name} · {opens}" if shown != r.name else opens
        left = min(ROW_DESC_CHARS, room - len(shown) - extras - 1)
        second = r.description or ("Folder" if folder else "")
        words_html = self.row_words(second, limit=left) if left >= ROW_WORDS_LEAST else ""
        line = link(r.href, shown, tip) + pin + arrow + (" " + words_html if words_html else "") + " &nbsp;" + copy
        return f'<tr><td valign="top" width="18"><img src="{mark}" width="14" height="14"></td><td valign="top">{line}</td></tr>'

    def links_group(self, t: Task, xs: list | None = None, width: int | None = None) -> str:
        """The task's links in one place (release 5.67, round 6's decision 316): its reference fields' links, then its
        pinned links, then the newest, SHOWN at most; each name opens it (a folder in File Explorer), with its host and
        Copy. With more, a link to Find files' Link type, named for what it lists (decision 323). Since release 5.204 a link
        is named for what it is, and the owner's description of it is in its host's place (decisions 906 and 907); since
        release 5.270 (decision 1322) a link document's mark is its file's type or its app's. Since release 5.278 (release
        D, decision 1333) the links that aren't files on the tasks the page gathers (``page_links``, its rows ``xs``), one
        line each (``link_row``), cut to the page's ``width`` (or the wide page's rail's), and the count beside Links
        counts them."""
        xs = self.page_links(t) if xs is None else xs
        if not xs:
            return ""
        room = link_room(width)
        rows = [self.link_row(t, r, room) for r in xs[:SHOWN]]
        more = ""
        if len(xs) > SHOWN:
            words = f"All {len(xs)} links" if all(r.document for r in xs) else "Show link files in Find files"
            more = f'<p>{link(f"taskviewlinks:{t.id}", words, "Find files, showing only links")}</p>'
        return section("Links", f' <span class="sub">{len(xs)}</span>') + f'<table cellspacing="0" cellpadding="2">{"".join(rows)}</table>' + more

    @staticmethod
    def row_words(words: str, cls: str = "faint", limit: int = ROW_DESC_CHARS) -> str:
        """A file's or a link's words after its name on the task page's rows (release 5.278, decision 1333): in grey, cut
        to ROW_DESC_CHARS at a word (or ``limit``, less when the row has less room), the whole in its tooltip when cut."""
        words = " ".join((words or "").split())
        if not words:
            return ""
        shown = clip(words, min(limit, ROW_DESC_CHARS))
        tip = f' title="{esc(plain_tip(words))}"' if shown != words else ""
        return f'<span class="{cls}"{tip}>{esc(shown)}</span>'

    def details_rows(self, t: Task) -> list[tuple[str, str]]:
        """The record's rows: the ID, when and from what the task was made, a passed start, the recurrence, every parent
        when there are several, each reference field, and the folder."""
        m = self.m
        rows = [("ID", t.id), ("Created", f"{esc(self.long(t.created))} from {self.ref_link(t.created_by)}")]
        start = start_of(t)
        if not (t.start and start > self.today):  # a start still to come is in When
            rows.append(("Start", esc(long_date(start, self.today)) + ("" if t.start else ' <span class="rel">the day it was entered</span>')))
        if t.recurrence:
            rows.append(("Repeats", f"{esc(t.recurrence)}, {'until ' + esc(self.long(t.repeat_until)) if t.repeat_until else 'with no end date'}"))
        chains = [c for c in m.chains_of(t.id) if len(c) > 1]
        if len(chains) > 1:
            rows.append(("Parents", "<br>".join(" › ".join(self.task_link(x) for x in c[:-1]) for c in chains)))
        for name, value in t.references.items():  # reference fields (release 5.9, M0034), with their links (release 5.67)
            rows.append((name, self.reference_value(name, value)))
        if m.tagged:  # release 5.79, decision 367: from its fields, notes page, captures and documents
            tags = tagged.task_tags(m, t.id)
            rows.append(("Tagged labels", "&nbsp; ".join(self.tagged_chip(lb, n) for lb, n in tags) if tags
                         else none_text("None found in its fields, notes, captures or documents")))
        rows.append(("Folder", link(f"folder:{t.id}", f"Tasks\\{t.id}", "Open it in File Explorer")))
        return rows

    def details(self, t: Task, state: PageState, rail: bool = False) -> str:
        """The record: folded to one line that still shows the ID, the reference fields and when the task was made. In the
        wide page's rail there's room, so it's open."""
        rows = self.details_rows(t)
        if rail:
            return group("Details", rows)
        if not state.details:
            made = f"Created {self.long(t.created)}" + (f" from {t.created_by}" if t.created_by else "")
            line = " · ".join([t.id, *(f"{k} {v}" for k, v in t.references.items()), made])
            return f'<p class="sec">{fold_link("fold:details", "Details", False)} &nbsp;<span class="rel">{esc(line)}</span></p>'
        return f'<p class="sec">{fold_link("fold:details", "Details", True)}</p>{fact_rows(rows)}'

    def history_counts(self, ids: list[str], state: PageState | None = None, files: list | None = None) -> dict[str, int]:
        """How many raw text log entries, History entries (as ``state`` shows them: the owner's updates, or with Show every
        change every one, release 5.203), summaries and files these tasks have, for the tabs. ``files``: the Files tab's
        rows when the caller has them (``page_files``, release 5.278), counted as they're listed; else the tasks' files."""
        state = state or PageState()
        raw = {r.capture or f"V{r.document}{r.at}" for x in ids for r in self.stories.raw_items(x)}
        return {"notes": len(raw), "log": sum(len(self.history_of(x, state)) for x in ids),
                "summaries": sum(len(self.m.summaries_of(x)) for x in ids),
                "files": len(files) if files is not None else len(self.files_in(ids))}

    def history(self, t: Task, state: PageState, tabs: tuple = TABS, width: int | None = None, files: list | None = None) -> str:
        """The tabs with their counts for the scope, and the scope and order as two menus on the same line. ``tabs`` is
        HISTORY_TABS on the pane since release 5.84; a tab that isn't there shows the captures. Since release 5.278 the Files
        tab counts what it lists and lists it at ``width``, its rows ``files`` when the page has built them (``page_files``),
        else built here once for both."""
        tab = "notes" if state.tab == "subtasks" or state.tab not in {k for k, _ in tabs} else state.tab
        ids = self.m.scope_ids(t.id, state.scope, state.stop_at_projects)
        if any(key == "files" for key, _ in tabs):  # the Files tab counts what it lists (release 5.278, decision 1333)
            files = self.page_files(t, ids) if files is None else files
        else:
            files = []  # not counted, as no tab shows it
        counts = self.history_counts(ids, state, files)
        cells = "".join(f'<td class="tabon">{esc(label)} <span class="rel">{counts[key]}</span></td>' if key == tab
                        else f'<td><a href="tab:{key}"><span class="tab">{esc(label)}</span></a> <span class="rel">{counts[key]}</span></td>'
                        for key, label in tabs)
        controls = f'<a href="menu:scope" title="Which tasks\' entries to show"><span class="cmd">{esc(SCOPE_NAMES[state.scope])}</span> {CHEVRON_DOWN}</a>'
        if tab in ("notes", "log"):
            controls += " &nbsp; " + link("menu:order", f"⇅ {'Newest' if state.order == 'new' else 'Oldest'} first", "Oldest or newest first", "cmd")
        # The tabs have a table of their own: the selected one's underline would make a full-width table a pixel too wide.
        strip = (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: 16px; margin-bottom: 4px"><tr>'
                 f'<td><table cellspacing="0" cellpadding="5"><tr>{cells}</tr></table></td>'
                 f'<td align="right" valign="middle" class="rel">{controls}</td></tr></table>')
        return strip + self.tab_body(t, state, tab, ids, width, files)

    def files_in(self, ids: list[str]) -> list:
        """These tasks' files, each once, in the tasks' order."""
        seen, out = set(), []
        for tid in ids:
            for f in self.m.files_of(tid):
                if (f.kind, f.name, f.task) not in seen:
                    seen.add((f.kind, f.name, f.task))
                    out.append(f)
        return out

    def tab_body(self, t: Task, state: PageState, tab: str, ids: list[str], width: int | None = None,
                 files: list | None = None) -> str:
        """The body of the task page's history tab ``tab`` over these tasks; the Files tab's at ``width``, its rows
        ``files`` when they're built already (release 5.278)."""
        if tab in ("notes", "log"):
            return self.story_tab(t, state, ids, tab)
        if tab == "summaries":
            sums = sorted((s for tid in ids for s in self.m.summaries_of(tid)), key=lambda s: s.at, reverse=True)
            if not sums:
                return '<p class="note">No summaries yet. Use Copy prompt, then paste the answer into a capture\'s Summary.</p>'
            rows = []
            for s in sums:
                src = link(f"doc:{s.via}", s.type or "Summary") if s.via in self.m.documents else self.capture_link(s.via, s.type or "Summary")
                rows.append(f'<tr><td class="day" valign="top" width="60">{self.day(s.at)}</td><td>{src}{self.from_chip(s.task, t.id)}'
                            f"<br>{multiline(s.text)}</td></tr>")
            return f'<table cellspacing="0" cellpadding="4">{"".join(rows)}</table>'
        return self.files_body(t, ids, rows=files, width=width)

    def page_rows(self, t: Task, ids: list[str]) -> list:
        """The work window's Files rows (``file_list.rows``) over the page's tasks, ``ids`` in their order (release 5.278,
        release D, decision 1333): the Files group's and the Links group's, built once for a page (``page_files``,
        ``page_links``); each file once, its versions folded under the newest (1321), a link to a file among the files
        with its ring (1323), and the last time each was opened (``pins.last_uses``)."""
        from docrepo import file_list, pins  # file_list reads Pages

        uses = pins.last_uses(self.conn) if self.conn is not None else {}
        return file_list.rows(self, t.id, uses=uses, order=ids)

    def page_files(self, t: Task, ids: list[str], rows: list | None = None) -> list:
        """The Files group's rows (release 5.278, release D, decision 1333): ``page_rows``' (``rows`` when they're built
        already) but the Links chip's, the task's own pins first. Links that aren't files, folders, reference fields' links
        and links in the notes are the Links group's (``page_links``)."""
        rows = self.page_rows(t, ids) if rows is None else rows
        return [r for r in rows if r.chip != "Links"]

    def arrow_chip(self, task_id: str, arrow: str) -> str:
        """↑ or ↳ after a file's name when it's on a task above or under the page's (release 5.278, decision 1333): drawn as
        ``from_chip`` draws its chip, a quiet link to that task, which its tooltip names; the arrow alone, as the work
        window's Files has it (1318: the subtask is a column there, turned on from its header)."""
        if not arrow or task_id not in self.m.tasks:
            return ""
        where = "above" if arrow == "↑" else "under"
        return (f' <a href="task:{esc(task_id)}" title="On {esc(self.m.task(task_id).title)}, {where} this task. Click to open it.">'
                f'<span class="sub">{arrow}</span></a>')

    def file_row(self, r, room: int = 0) -> str:
        """A file's row on the task page (release 5.278, decision 1333), one line, as the work window's Files table has it:
        its type's mark (a link to a file's with the ring, ``ftr:``), its name (a click shows it in File Explorer; a link
        opens in the browser), "n older" in grey when versions are folded under it (a link to Find files on the file's task,
        which lists them, the older ones named in its tooltip), ↑ or ↳, the owner's description in grey cut to
        ROW_DESC_CHARS (a link's second line when it has none), a link's Copy link, then Last opened and Added at the right.
        ``room``: the characters the name's cell holds on one line (``row_room``); the words are cut to what's left after the
        rest, and a name longer than the room itself is cut too (``cut_name``, its type kept), the whole in its tooltip."""
        from docrepo import file_list

        room = room or row_room(None)
        kind_words = file_list.type_words(r)
        old = ' <span class="sub">old version</span>' if r.kind == "Old version" else ""
        older = ""
        if r.older:
            tip = "Older: " + "; ".join(file_list.older_words(o, self.today) for o in r.older) + ". Click to see them in Find files."
            older = f' <a href="taskview:{esc(r.task)}" title="{esc(plain_tip(tip))}"><span class="sub">{len(r.older)} older</span></a>'
        arrow = self.arrow_chip(r.task, r.arrow)
        copy = f' &nbsp;{link(f"copylink:{r.document}", "Copy link", f"Copy {r.address}", "tq")}' if r.ring else ""
        # What the row holds besides its name and words, in characters, so the name is cut to the room that's left.
        extras = (12 if old else 0) + (8 if older else 0) + (2 if arrow else 0) + (11 if copy else 0) + (3 if r.kind == "Linked file" else 0)
        fits = max(NAME_LEAST, room - extras - 1)
        shown = cut_name(r.name, fits)
        whole = f"{r.name} · " if shown != r.name else ""
        if r.ring:  # a link to a file (decision 1323): it opens in the browser, and its address is copied
            name = link(r.href, shown, f"{whole}{file_list.RING_TIP}. Opens in your browser: {r.address}", "tl")
        elif r.kind == "Linked file":  # release 5.145, decision 631: the link mark beside its name, and where it's read
            d = self.m.documents.get(r.document)
            name = (link(r.show, shown, f"{whole}{type_name(r.type)} · Linked: read where it is, {d.original if d else ''}. Click to show it in File Explorer.", "tl")
                    + ' <img src="lk:link" width="12" height="12" title="Linked: read where it is">')
        else:
            name = link(r.show or r.href, shown, f"{whole}{type_name(r.type)} · {r.kind}. Click to show it in File Explorer.", "tl")
        left = min(ROW_DESC_CHARS, room - len(shown) - extras - 1)
        words = self.row_words(r.description or r.second, limit=left) if left >= ROW_WORDS_LEAST else ""
        opened, added = file_list.opened_words(r.opened, self.today), file_list.day_words(r.added, self.today)
        # A link to a file's mark is the ring's room larger: its cell has no padding, so its row is no taller and the marks'
        # column no wider (the 16 px mark's cell is 22 px with its padding, as the ring's is without).
        mark = (f'<td valign="middle" width="22" style="padding-left: 0px; padding-right: 0px; padding-top: 0px; padding-bottom: 0px">'
                f'<img src="ftr:{r.type}" width="{RING_MARK}" height="{RING_MARK}" title="{esc(kind_words)}"></td>'
                if r.ring else f'<td valign="middle" width="22"><img src="ft:{r.type}" width="16" height="16" title="{esc(kind_words)}"></td>')
        opened_tip = ' title="Last opened from DocRepo"' if opened else ""
        added_tip = f' title="Added {esc(self.long(r.added[:10]))}"' if added else ""
        return (f'<tr>{mark}<td valign="middle">{name}{old}{older}{arrow}{" " + words if words else ""}{copy}</td>'
                f'<td valign="middle" align="right" class="rel" width="{OPENED_WIDTH}"{opened_tip}>{esc(opened)}</td>'
                f'<td valign="middle" align="right" class="rel" width="{ADDED_WIDTH}"{added_tip}>{esc(added)}</td></tr>')

    def files_body(self, t: Task, ids: list[str], limit: int | None = None, intro: bool = True, rows: list | None = None,
                   width: int | None = None) -> str:
        """The files of the page's tasks ``ids``, each opening in File Explorer (a link in the browser), with Find files for
        searching, previewing and opening them (decision 166; the Task view until release 5.98, decision 389). ``limit``
        shows the first so many rows, across the groups, with the rest's count (the Files group, release 5.84). Without
        ``intro`` (the Files section since release 5.113, whose head has Find files at its right) the line about Find files
        is left out, and only "Show all n in Find files" follows the rows, when some aren't shown. ``rows``: ``page_files``',
        when they're read already; ``width``: the page's, so each row's words fit its line (``row_room``).

        Since release 5.278 (the design workspace's docs/mods/file-navigation-plan.md, release D, decision 1333) the rows are
        the work window's Files rows (``page_files``), one line a file (``file_row``), grouped as its table groups them
        by default: the task's pinned files first, then by type in the kind chips' order, newest first in each, each group
        under a small grey head with its count; the two days' columns are named on the first head."""
        from docrepo import file_list

        rows = self.page_files(t, ids) if rows is None else rows
        if not rows:
            return '<p class="note">No files yet.</p>'
        room = row_room(width)
        out, shown = [], 0
        for i, g in enumerate(file_list.grouped(rows, "type", "newest")):
            if limit is not None and shown >= limit:
                break
            air = "0" if i == 0 else "10"
            days = (f'<td align="right" class="rel" width="{OPENED_WIDTH}" valign="bottom">Last&nbsp;opened</td>'
                    f'<td align="right" class="rel" width="{ADDED_WIDTH}" valign="bottom">Added</td>') if i == 0 else '<td></td><td></td>'
            out.append(f'<tr><td colspan="2" valign="bottom" style="padding-top: {air}px"><span class="month">{esc(g.name)}</span>'
                       f' <span class="rel">{len(g.rows)}</span></td>{days}</tr>')
            for r in g.rows[:None if limit is None else limit - shown]:
                out.append(self.file_row(r, room))
                shown += 1
        # Decision 166: Find files is where a task's files are searched, previewed and opened; its link follows the list.
        table = f'<table width="100%" cellspacing="0" cellpadding="3">{"".join(out)}</table>'
        if shown < len(rows):
            more = (f'<p style="margin-top: 4px">{link(f"taskview:{t.id}", f"Show all {len(rows)} in Find files", FIND_FILES_TIP)} '
                    f'<span class="sub">(O)</span></p>')
        elif intro:
            more = f'<p style="margin-top: 4px">{link(f"taskview:{t.id}", "Find files", FIND_FILES_TIP)} <span class="sub">to search, preview and open them (O)</span></p>'
        else:
            more = ""
        return table + more

    # ---- decisions (release 5.124, the cold-eyes plan's decisions 477 to 479) ----
    def decision_rows(self, t: Task, found: list[decisions.Decision], state: PageState) -> str:
        """The Decisions section's body (decision 478): a row per decision, the newest first, as a conversation's row is
        drawn: the decision's mark, its words (its first line, all of them in the tooltip) in the text's colour, the subtask
        it's on (unless that's the meeting, which the next line names), a grey line naming the meeting it came from, and its
        day at the end. The words open its capture. The first ``SHOWN``, then Show all (decision 477); only the rows shown
        have their words read."""
        shown = found if state.decisions else found[:decisions.SHOWN]
        rows = []
        for d in (decisions.worded(self.m, x, self.content_of) for x in shown):
            tip = f"{d.more or d.words}\n\nClick to open its capture."
            words = link(f"capture:{d.capture}", d.words, tip, "tl")
            where = d.where(self.today)
            line = (f'<br><span class="sub">in {link(f"task:{d.meeting}", where, "Open the meeting", "tq")}</span>'
                    if where and d.meeting in self.m.tasks else f'<br><span class="sub">in {esc(where)}</span>' if where else "")
            chip = "" if d.task == d.meeting else self.from_chip(d.task, t.id)  # on the meeting itself: its line names it
            rows.append(f'<tr><td valign="top" width="22"><img src="lk:decision" width="14" height="14"></td>'
                        f'<td valign="top">{words}{chip}{line}</td>'
                        f'<td valign="top" align="right" class="rel" width="64">{esc(self.day(d.saved))}</td></tr>')
        table = f'<table width="100%" cellspacing="0" cellpadding="3">{"".join(rows)}</table>'
        if len(found) > decisions.SHOWN:
            words = "Show fewer" if state.decisions else f"Show all {len(found)} decisions"
            table += f'<p style="margin-top: 4px">{link("fold:decisions", words)}</p>'
        return table

    def decision_register(self, task_id: str, scope: str = "descendants", stop_at_projects: bool = False) -> list[tuple[str, str, str, str]]:
        """The decision register the Decisions section's Copy puts on the clipboard (decision 479): every decision on the
        task and the tasks under it (the page's scope), newest first, as Date, Decision, Task and Where."""
        return decisions.rows(self.m, decisions.of_tasks(self.m, self.m.scope_ids(task_id, scope, stop_at_projects), self.content_of), self.today)

    # ---- Meetings and All notes (release 5.140, the notes consolidation plan's decisions 602 to 607) ----
    def meeting_rows_html(self, t: Task, found: list[meeting_rows.MeetingRow], state: PageState) -> str:
        """The Meetings section's body (decision 607): a row per meeting, the newest first, drawn as a decision's row is:
        the meeting's mark, its name in the text's colour, a grey line saying what it did here, and its day at the end.
        A click on the name or the chevron unfolds its notes under the row; the first ``SHOWN``, then Show all. The name
        leaves out its day when that's the day at the row's end (release 5.216, decision 937)."""
        shown = found if state.meetings else found[:meeting_rows.SHOWN]
        rows = []
        for r in shown:
            opened = state.meeting_open == r.meeting
            tip = "Fold its notes" if opened else "Show its notes here, with the lines about this task marked"
            name = link(f"meetrow:{r.meeting}", meetings.name_without_day(self.m.task(r.meeting).title, r.day), tip, "tl")
            said = meeting_rows.words(self.m, r, t.id, self.content_of)
            arrow = f'<a href="meetrow:{esc(r.meeting)}" title="{esc(tip)}">{CHEVRON_DOWN if opened else CHEVRON_RIGHT}</a>'
            rows.append(f'<tr><td valign="top" width="22"><img src="lk:meeting" width="14" height="14"></td>'
                        f'<td valign="top">{name}{"<br>" + f"<span class=sub>{esc(said)}</span>" if said else ""}</td>'
                        f'<td valign="top" align="right" class="rel" width="84">{esc(self.day(r.day)) if r.day else ""}&nbsp;{arrow}</td></tr>')
            if opened:
                rows.append(f'<tr><td></td><td colspan="2">{self.meeting_unfold(t, r, state.stop_at_projects)}</td></tr>')
        table = f'<table width="100%" cellspacing="0" cellpadding="3">{"".join(rows)}</table>'
        if len(found) > meeting_rows.SHOWN:
            words = "Show fewer" if state.meetings else f"Show all {len(found)} meetings"
            table += f'<p style="margin-top: 4px">{link("fold:meetings", words)}</p>'
        return table

    def meeting_unfold(self, t: Task, r: meeting_rows.MeetingRow, stop_at_projects: bool = False) -> str:
        """A meeting's notes under its row (decision 607): its page, the lines about this task or a task under it marked
        (not a project below's, with ``stop_at_projects``, as the section's rows, release 5.222), and Open its notes. A run
        of files is one line since release 5.201 (decision 891), as All notes has it; quiet, since release 5.266 (release K),
        no file saved to a task is drawn, and a placed file, a file dropped on the page and a picture are lines of their own."""
        marked = [(x, hit) for x, hit in meeting_rows.marked_lines(self.m, r, t.id, self.content_of, stop_at_projects)
                  if x.kind != "caption" and self.shows_line(x)]
        found = [x for x, _hit in marked]
        lines, i = [], 0
        while i < len(marked):
            if found[i].kind in FILE_KINDS and not self.quiet:
                files, i = self.file_run(found, i)
                lines.append(self.files_line(files))
                continue
            lines.append(self.note_line_html(found[i], marked[i][1], page=r.meeting))
            i += 1
        body = "".join(lines) or '<p class="note">Its notes page is empty.</p>'
        foot = link(f"task:{r.meeting}", "Open its notes", f"Open {self.m.task(r.meeting).title}")
        return self._barred(body + f'<p class="rel" style="margin-top: 4px">{foot}</p>', UNFOLD_BAR, 0)

    # ---- a project's Meetings heading in All notes (release 5.266, the notes tasks plan's release K: 1106 and 1107) ----
    def meetings_heading(self, task_id: str, state: PageState) -> str:
        """A project's Meetings heading, as its notes page draws it (``docrepo.ui.page_extras``): its fold and "Meetings ·
        52 · last Thu 3 Dec", folded until its head is clicked (``allnotes:meetings``, kept in the page's folds as
        ``project_notes.MEETINGS_OPEN``); open, the newest ``project_notes.SHOWN`` meetings a compact row each, the day, the
        name and the home task when that isn't the project, then Show all (``allnotes:meetings-all``, not kept). A click on
        a row unfolds its notes under it (``allnotes:meetrow:<meeting>``, ``meeting_unfold``). "" for a task that isn't a
        project, a project with no meetings, and an inner project's notes unfolded."""
        from docrepo import project_notes

        if not state.meetings_heading or task_id not in self.m.tasks or not self.m.is_project(task_id):
            return ""
        found = project_notes.meetings(self.m, task_id, state.stop_at_projects)
        if not found:
            return ""
        last = project_notes.last_day(found)
        said = f"{len(found):,}" + (f" · last {long_date(to_date(last), self.today)}" if last else "")
        opened = state.notes_meetings
        tip = "Fold the meetings" if opened else "Show the project's meetings: the newest first"
        arrow = f'<a href="allnotes:meetings" title="{esc(tip)}">{CHEVRON_DOWN if opened else CHEVRON_RIGHT}</a>'
        out = [f'<p class="topic" style="margin-top: 14px; margin-bottom: 2px">{self.anchors("meetings")}{arrow} '
               f'{link("allnotes:meetings", project_notes.MEETINGS, tip, "tl")} <span class="rel">· {esc(said)}</span></p>']
        if not opened:
            return "".join(out)
        shown = found if state.notes_meetings_all else found[:project_notes.SHOWN]
        t = self.m.task(task_id)
        rows = []
        for x in shown:
            day = long_date(to_date(x.day), self.today) if x.day else ""
            unfolded = state.meeting_open == x.meeting
            row_tip = "Fold its notes" if unfolded else "Show its notes here, read only"
            home = f' <span class="rel">{esc(x.home)}</span>' if x.home else ""
            rows.append(f'<tr><td width="92" valign="top"><span class="faint">{esc(day)}</span></td>'
                        f'<td valign="top">{link(f"allnotes:meetrow:{x.meeting}", x.name, row_tip, "tl")}{home}</td></tr>')
            if unfolded and x.row is not None:
                rows.append(f'<tr><td></td><td>{self.meeting_unfold(t, x.row, state.stop_at_projects)}</td></tr>')
        out.append(f'<table cellspacing="0" cellpadding="1" style="margin-left: 18px">{"".join(rows)}</table>')
        if len(found) > len(shown):
            out.append(f'<p class="rel" style="margin-left: 18px; margin-top: 2px">{link("allnotes:meetings-all", f"Show all {len(found):,}")}</p>')
        return "".join(out)

    @staticmethod
    def _barred(inner: str, bar: str, indent: int) -> str:
        """``inner`` with a thin bar down its left side in the colour token ``bar``, ``indent`` px in."""
        pad = f'<td width="{indent}"></td>' if indent else ""
        return (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: 2px; margin-bottom: 4px"><tr>{pad}'
                f'<td width="2" bgcolor="{colour(bar)}"></td><td width="10"></td><td>{inner}</td></tr></table>')

    def file_words(self, html: str) -> str:
        """A note's HTML with its links to files DocRepo has: one to a file that was discarded is its words (release 5.324,
        decision 1603)."""
        if 'href="openfile:' not in html:
            return html
        from docrepo import file_notes

        def shown(found: re.Match) -> str:
            f = file_notes.facts(self.m, found.group(1))
            return found.group() if f is not None and f.live else found.group(2)

        return _FILE_ANCHOR.sub(shown, html)

    def note_line_html(self, x: notes_page.Line, hit: bool = False, also_on: str | None = None, page: str = "") -> str:
        """One line of a notes page, read only (All notes and a meeting's unfolded notes): a day heading small and grey,
        the owner's headings in bold, links for file, picture and attachment lines, a task line as its task's tile and a
        change line as its words and what it did (release 5.150), a table's row as its cells, and text with its marks,
        indented as it's indented. ``hit`` marks it; ``also_on`` names the task a copy of it is on; ``page`` is the page
        it's on, whose own task a change line doesn't link to."""
        cls = "hitline" if hit else "nl"
        tight = "margin-top: 0px; margin-bottom: 0px"  # Qt takes a paragraph's margins from its style, not a class's
        # A notes line's room under it is its class's since release 5.282 (decision 1312): the pages' CSS gives .nl the
        # notes' 6 px and their line; a marked line keeps .hitline's none.
        line = "margin-top: 0px" if cls == "nl" else tight
        if x.kind == "heading":
            words = self.file_words(markup.heading_html(x.marked)) if x.marked else esc(x.text)
            return f'<p class="anday">{esc(x.text)}</p>' if notes_page.day_of(x.text) else f'<p class="{cls}" style="{line}"><b>{words}</b></p>'
        if x.kind == "task" and x.ref in self.m.tasks and not self.m.task(x.ref).discarded:  # its tile (decision 652)
            t = task_tile.tile(self.m, x.ref, self.today)
            inner = (f"{task_tile.circle_html(t)} {task_tile.title_html(t, lambda href, text: link(href, text, quiet='tl'))}"
                     f"{task_tile.extras_html(t)} &nbsp;{task_tile.marks_html(t)} {task_tile.days_html(t.days, block=False)}")
            return f'<p class="{cls}" style="{line}">{inner}</p>'
        if x.kind in ("change", "set"):  # its words, then what it did, quietly (decisions 653 and 654)
            if self.quiet and x.kind == "set":  # release 5.201 (decision 894): no set line, and a change line's words alone
                return ""
            words = (link(f"task:{x.ref}", x.text) if x.text and x.ref in self.m.tasks and x.ref != page else esc(x.text))
            did = f'<span class="rel">{" · " if x.text else ""}{esc(x.did)}</span>' if x.did and not (self.quiet and x.text) else ""
            if x.kind == "set":
                return f'<p class="rel" style="{tight}">{words}{did}</p>'
            margin = f"; margin-left: {12 * (x.level - 1)}px" if x.level > 1 else ""
            return f'<p class="{cls}" style="{line}{margin}">{"• " if x.level else ""}{words}{did}</p>'
        if x.kind in ("file", "task"):
            href = f"task:{x.ref}" if x.kind == "task" else f"doc:{x.ref}"
            return f'<p class="{cls}" style="{line}">{link(href, x.text)}</p>'
        if x.kind in ("pointer", "lead"):  # release 5.143: where lines went, or came from, a link to that page
            pair = notes_page.pair_of(x.ref)
            words = ("↪ " if x.kind == "pointer" else "") + x.text
            inner = link(f"task:{pair[0]}", words) if pair and pair[0] in self.m.tasks else esc(words)
            return f'<p class="{"src" if x.kind == "lead" else cls}" style="{tight}">{inner}</p>'
        if x.kind in ("picture", "attachment"):
            words = f"Picture: {x.text}" if x.kind == "picture" else x.text
            return f'<p class="{cls}" style="{line}; margin-left: {12 * (x.level - 1)}px">• {link(f"doc:{x.ref}", words)}</p>'
        if x.kind == "row":
            if notes_page.is_separator(x.text):
                return ""
            cells = " &nbsp;│&nbsp; ".join(markup.inline_html(c) for c in notes_page.cells_of(x.text))
            return f'<p class="{cls}" style="{line}">{cells}</p>'
        text = x.text
        indent = len(text) - len(text.lstrip(" "))
        words = self.file_words(markup.to_line_html(text.lstrip(" "))) if text.strip() else "&nbsp;"
        also = (f' <span class="also">· also on {link(f"task:{also_on}", self.m.task(also_on).title, "", "also")}\'s page</span>'
                if also_on and also_on in self.m.tasks else "")
        margin = f"; margin-left: {6 * indent}px" if indent else ""
        return f'<p class="{cls}" style="{line}{margin}">{words}{also}</p>'

    def page_chip(self, page: str, here: str) -> str:
        """The page a block of All notes lives on, as a chip that opens it: "This task" for the page's own; a meeting's
        with its mark (decision 603)."""
        if page == here:
            return chip("This task", "lbl")
        t = self.m.task(page)
        mark = '<img src="lk:meeting" width="14" height="14"> ' if t.meeting else ""
        return f'{mark}<a href="task:{esc(page)}" title="Open {esc(t.title)}"><span class="{"lbl" if t.meeting else "multi"}">&nbsp;{esc(t.title)}&nbsp;</span></a>'

    # ---- a follow-up's task line (release 5.293, the design workspace's docs/mods/task-lines-plan.md, decisions 1411 to 1419) ----
    def one_line_html(self, x: all_notes.Block | notes_page.Line, task_id: str, *, opened: bool = False, cache: dict | None = None,
                      acting: str = "", outer: str = "") -> str:
        """A follow-up's own line as one line, quiet only: the task's circle at 12 px (``task_tile.circle_html``, the
        ``state:`` link that opens the state menu, ticked when the task is done), its words as a ``task:`` link in a faint
        blue (``TASK_WORDS``, the token ``task_words``; never struck or greyed), then the rest of the line as typed, in the
        text's colour, a space before it only when the rest began with one (``notes_page.one_line``: the people off, the
        title's words, decisions 1412 to 1416 and 1419). One ``<p class="nl">`` in the line's place, its list lead's
        indent kept, with no chip, head or bar. Given a block (``all_notes.is_follow_up``'s), its first line so, then its
        other lines under it (``lines_under``), ``opened``, ``cache``, ``acting`` and ``outer`` as ``note_lines_html``
        takes them. "" while Show what DocRepo added is on (decision 1411), for a task that isn't known, a line that isn't
        text, or one with no words left (``one_line``'s None): each path then draws it as before."""
        if not self.quiet or task_id not in self.m.tasks:
            return ""
        if isinstance(x, all_notes.Block):
            first = self.one_line_html(x.lines[0], task_id) if x.lines else ""
            if not first:
                return ""
            lead = notes_page.LIST_LEAD.match(x.lines[0].text).group(1)
            indent = len(lead) - len(lead.lstrip(" "))
            return first + self.lines_under(x.lines[1:], x.page, indent, opened=opened, cache=cache, acting=acting, outer=outer)
        if x.kind != "text":
            return ""
        parts = notes_page.one_line(self.m, task_id, x.text)
        if parts is None:
            return ""
        lead, words, rest = parts
        circle = task_tile.circle_html(task_tile.tile(self.m, task_id, self.today), TASK_LINE_CIRCLE)
        name = link(f"task:{task_id}", words, f"Open {self.m.task(task_id).title}", TASK_WORDS)
        kept = rest.lstrip(" ")
        # The rest is inside a line: one that would read as a list item or a heading at a line's start stays words.
        after = ((" " if kept != rest else "") + self.file_words(markup.to_line_html(markup.escape_heading(markup.escape_line_start(kept))))
                 if kept.strip() else "")
        indent = len(lead) - len(lead.lstrip(" "))
        margin = f"; margin-left: {6 * indent}px" if indent else ""
        return f'<p class="nl" style="margin-top: 0px{margin}">{circle}&nbsp;{name}{after}</p>'

    def lines_under(self, lines: list[notes_page.Line], page: str, indent: int = 0, **how) -> str:
        """The lines under a task line (release 5.293, decision 1412, in the owner's words: "continue to display the
        additional info as subbullets"), as ``note_lines_html`` draws them (``how``, its keywords), the sub-bullets indented
        as they are; a line of text typed with no list mark is drawn as a sub-bullet, a • at a first-level sub-bullet's
        indent, two spaces past the task line's ``indent``."""
        shown = [replace(x, text=" " * (indent + 2) + "- " + markup.text_of(x.text.lstrip(" ")))
                 if x.kind == "text" and x.text.strip() and not notes_page.LIST_LEAD.match(x.text).group(2) else x for x in lines]
        return self.note_lines_html(shown, page, **how) if shown else ""

    # ---- only the notes (release 5.201, the notes history plan's decisions 891 to 896) ----
    def added_blocks(self) -> quiet_notes.Added:
        """The update-only captures' blocks as DocRepo added them, read once for these pages."""
        if self._added is None:
            self._added = quiet_notes.Added(self.m, self.stories)
        return self._added

    def placed(self, document_id: str) -> bool:
        """Whether a file line's document was placed among its capture's own words (release 5.255): quiet, it's drawn
        (``quiet_notes.placed``, release 5.266)."""
        return quiet_notes.placed(self.m, self.content_of, document_id)

    def shows_line(self, x: notes_page.Line) -> bool:
        """Whether a page's line is drawn: quiet, since release 5.266 (release K, amending decision 891), a file saved to a
        task isn't, unless it was placed among a capture's own words; everything else is."""
        return not (self.quiet and x.kind == "file" and not (x.ref and self.placed(x.ref)))

    def trim(self) -> Callable[[list[all_notes.Block]], list[all_notes.Block]] | None:
        """What All notes does to its blocks while it's quiet (``quiet_notes.quiet_blocks``); None while it shows everything."""
        return (lambda blocks: quiet_notes.quiet_blocks(self.m, blocks, self.added_blocks())) if self.quiet else None

    def all_notes(self, task_id: str, state: PageState) -> tuple[str, all_notes.AllNotes]:
        """All notes By day (decisions 602 to 606 and 609; 715 and 716 since release 5.157): this task's page and every
        page under it as one, by day, read only. A day's line ends with the pencil, which opens its first lines on their
        page; a block's line names its page and what it is only when they change from the block above, its time in grey; a
        meeting's task lines open in place, a run of files is one line, and an email is one line that opens its
        conversation. The last ``state.notes_weeks`` weeks, with Show earlier above them. Quiet (release 5.201, decision
        896), a block's line is only its page's chip, when the page changes, and emails and updates aren't drawn. With
        ``state.notes_acting`` (the workspace's, release 5.202, decision 899) that task's own blocks are under a soft edge.
        Since release 5.222 (decision 986) it reads the task's work, and each inner project is one folded entry after the
        days, under Projects inside, unless Include inner projects is on. A project's Meetings heading (release 5.266,
        ``meetings_heading``) is at the top."""
        an = all_notes.compose(self.m, task_id, state.notes_weeks or None, state.notes_only, trim=self.trim(),
                               stop_at_projects=state.stop_at_projects)
        cache: dict[str, list[all_notes.Block]] = {}
        convs = self.conversations_of(task_id, state.stop_at_projects)
        out = [self.meetings_heading(task_id, state)]  # a project's (release 5.266), at the top By day
        if an.only:
            out.append(f'<p class="rel">Only {esc(self.m.task(an.only).title)}\'s page. {link("allnotes:only:", "Show every page")}</p>')
        if an.earlier:
            out.append(f'<p class="rel">{link("allnotes:earlier", f"Show {all_notes.WEEKS} weeks earlier")} · '
                       f'{link("allnotes:everything", "Show everything")}</p>')
        for day, blocks in an.days:
            # A named anchor takes the link colour in Qt, so its words carry their own (the outline goes to it, decision 603).
            first = blocks[0]
            pen = self.pen(f"notesgo:{first.page}:{first.capture or ''}", DAY_PEN_TIP)
            out.append(f'<p class="anday"><a name="day:{day.isoformat()}"><span class="anday">{esc(notes_page.day_title(day))}</span></a>'
                       f' &nbsp;{pen}</p>')
            before: tuple[str, str] | None = None
            edged = Edged(out, state.notes_acting)  # the workspace's own blocks under a soft edge (release 5.202)
            for b in blocks:
                edged.into(b.page).append(self.all_notes_block(task_id, b, cache, convs, before, state.notes_acting))
                before = (b.page, self.block_what(b))
            edged.close()
        if an.inner and not an.only:
            out.append('<p class="anday"><a name="inner"><span class="anday">Projects inside</span></a></p>')
            out += [self.inner_entry(task_id, x, state) for x in an.inner]
        elif not an.days:
            out.append('<p class="note">No notes yet, on this page or under it.</p>')
        return "".join(out), an

    def conversations_of(self, task_id: str, stop_at_projects: bool = False) -> dict[str, str]:
        """The email conversation each email capture under a task is in, by its capture: where its line in All notes goes.
        ``stop_at_projects`` as ``Model.scope_ids`` takes it (release 5.222)."""
        ids = self.m.scope_ids(task_id, "descendants", stop_at_projects)
        return {e.capture: cv.id for cv in email_conversations.for_tasks(self.m, ids) for e in cv.emails}

    # ---- an inner project in All notes (release 5.222, the design workspace's docs/mods/project-plan.md, decision 986) ----
    def project_mark(self, task_id: str, marks: task_tile.Marks | None = None) -> str:
        """A task's mark (a project's layers, else ``task_tile.kind_mark``), as a page's small picture before its name; ""
        for none."""
        tile = task_tile.tile(self.m, task_id, self.today, marks)
        found = (task_tile.PROJECT_ICON, tile.kind_tip) if tile.project else task_tile.kind_mark(tile)
        if not found:
            return ""
        icon, tip = found
        return f'<img src="tm:{icon}" width="12" height="12" style="vertical-align: middle" title="{esc(tip)}"> '

    def update_line(self, t: Task) -> str:
        """An inner project's latest update and its day, under its name (decision 986): "Crane booked for the 14th · 3 Nov";
        "No update yet" when it has none."""
        words = " ".join((t.current_status or "").split())
        if not words:
            return '<span class="rel">No update yet</span>'
        since = self.status_since(t)
        day = f' <span class="rel">· {esc(self.day(since))}</span>' if since else ""
        return f'<span class="sub">{esc(clip(words, INNER_UPDATE_CHARS))}</span>{day}'

    def inner_entry(self, here: str, task_id: str, state: PageState) -> str:
        """An inner project's entry in All notes (decision 986), in its place: its fold, the tasks from the All notes' task
        down to it in grey, its mark and its name (a link to its page), how many notes unfolding it shows, then its latest
        update and day. Unfolded (``state.inner_open``), its own All notes under it, read only, in the same grouping, behind
        a bar: its own inner projects folded in turn. By day, the count is of the weeks shown, "· more earlier" after it
        when there are earlier days, as the unfolded notes have Show earlier; by meeting or topic, of every day."""
        t = self.m.task(task_id)
        is_open = task_id in state.inner_open
        tip = "Fold its notes" if is_open else "Show its notes here, read only"
        fold = f'<a href="allnotes:inner:{esc(task_id)}" title="{esc(tip)}">{CHEVRON_DOWN if is_open else CHEVRON_RIGHT}</a>'
        path = " › ".join(self.m.task(x).title for x in topics.above(self.m, here, task_id))
        where = f'<span class="rel">{esc(path)} ›</span> ' if path else ""
        by_day = state.notes_group == "day" or state.notes_group not in topics.GROUPS
        an = all_notes.compose(self.m, task_id, (state.notes_weeks or None) if by_day else None, trim=self.trim(), stop_at_projects=True)
        n = len(an.blocks())
        count = (f"{n} note{'s' if n != 1 else ''}" if n else "no notes yet") + (" · more earlier" if an.earlier else "")
        name = link(f"task:{task_id}", t.title, f"Open {t.title}: a project of its own", "tl")
        out = (f'<p class="band" style="margin-top: 20px; margin-bottom: 0px">{self.anchors(topics.inner_anchor(task_id))}{fold} {where}'
               f'{self.project_mark(task_id)}{name} <span class="rel">· {esc(count)}</span></p>'
               f'<p style="margin-top: 0px; margin-bottom: 4px">{self.update_line(t)}</p>')
        if not is_open:
            return out
        inner = replace(state, notes_only="", notes_folded=state.notes_folded, inner_open=state.inner_open, inner_projects=False,
                        meetings_heading=False)
        body = self.all_notes(task_id, inner)[0] if by_day else self.grouped_notes(task_id, inner)[0]
        return out + self._barred(body, UNFOLD_BAR, 12)

    def block_what(self, b: all_notes.Block) -> str:
        """What a block of All notes is, as its line says: "Email", "Meeting notes", its caption's words, or "Notes"."""
        c = self.m.captures.get(b.capture or "")
        if c is not None and c.source == "outlook_email":
            return "Email"
        return "Meeting notes" if c is not None and c.item == "notes" else b.label or "Notes"

    @staticmethod
    def pen(href: str, tip: str) -> str:
        """All notes' pencil (decision 716): a link to a page at its lines, in Edit there's place."""
        return f'<a href="{esc(href)}" title="{esc(tip)}">{PEN}</a>'

    def all_notes_block(self, here: str, b: all_notes.Block, cache: dict, convs: dict[str, str],
                        before: tuple[str, str] | None = None, acting: str = "") -> str:
        """One block of All notes By day: a line naming its page and what it is, with its time in grey, when they aren't
        the block above's (``before``, its page and what it is; decision 716); then its lines, a meeting's task lines
        opened into the follow-ups' blocks (decision 604) and a run of files as one line (715). A block that's only files
        is that one line, its page and time at its right; an email is one line (decision 606). A follow-up's block on
        ``acting``'s page (the workspace's, release 5.202) is under the soft edge, and a double-click finds that page."""
        c = self.m.captures.get(b.capture or "")
        name = f"block:{b.page}:{b.capture or ''}"  # where a double-click finds the block's page (decision 605)
        if self.quiet:
            return self.quiet_block(here, b, cache, before, acting)
        when = f' <span class="faint">{esc(b.time)}</span>' if b.time else ""
        if c is not None and c.source == "outlook_email":
            href = f"conv:{here}/{convs[c.id]}" if c.id in convs else f"capture:{c.id}"
            return (f'<p class="src">{self.page_chip(b.page, here)} <img src="ft:mail" width="14" height="14"> '
                    f'{link(href, b.label, "Open the conversation" if c.id in convs else "Open the email", "tl")}{when}'
                    f' <a name="{esc(name)}"><span class="src">· in Email conversations</span></a></p>')
        what = self.block_what(b)
        same = (b.page, what) == before
        files, end = self.file_run(b.lines, 0)
        if files and end == len(b.lines):
            right = ("" if same else self.page_chip(b.page, here)) + when
            return self.files_line(files, right, name)
        notes = c.id if c is not None and c.item == "notes" else None
        lines = self.note_lines_html(b.lines, b.page, notes=notes, cache=cache, acting=acting, outer=name)
        if same:
            return anchored(lines, name)
        return (f'<p class="src">{self.page_chip(b.page, here)} <a name="{esc(name)}"><span class="src">{esc(what)}</span></a>{when}</p>'
                + lines)

    def quiet_block(self, here: str, b: all_notes.Block, cache: dict, before: tuple[str, str] | None = None, acting: str = "") -> str:
        """One block of All notes By day, quiet (release 5.201, decision 896): its lines, led by its page's chip only when
        the page isn't the block above's (the day's first block on the All notes' own page needs none); no caption's words,
        no time. Since release 5.266 (release K) a file saved to a task isn't drawn (``shows_line``), and a placed file, a
        file dropped on the page and a picture are lines of their own. Since release 5.293 (decision 1412) a follow-up's own
        block (``all_notes.is_follow_up``) is its task line, with no chip, and its other lines under it
        (``one_line_html``). ``acting`` as ``all_notes_block``'s."""
        c = self.m.captures.get(b.capture or "")
        name = f"block:{b.page}:{b.capture or ''}"
        one = self.one_line_html(b, b.page, opened=True, cache=cache, acting=acting, outer=name) if all_notes.is_follow_up(self.m, b) else ""
        if one:
            return anchored(one, name)
        same = b.page == (before[0] if before is not None else here)
        chip = "" if same else self.page_chip(b.page, here)
        lines = self.note_lines_html(b.lines, b.page, notes=c.id if c is not None and c.item == "notes" else None, cache=cache,
                                     acting=acting, outer=name)
        if not chip:
            return anchored(lines, name)
        return f'<p class="src">{chip}{self.anchors(name)}</p>' + lines

    def note_lines_html(self, lines: list[notes_page.Line], page: str, notes: str | None = None, cache: dict | None = None,
                        opened: bool = True, anchor: str = "", acting: str = "", outer: str = "") -> str:
        """Lines of a block, read only (All notes), each as ``note_line_html`` draws it and a run of files as one line
        (decision 715). With ``notes`` (a meeting's notes capture) the lines release 5.8 copied to a task's page say so;
        with ``opened`` too, each task line opens into its follow-up's block and each pointer line into the lines it points
        to (decision 604); else both stay one line (decision 710). ``anchor`` names the first line, for a double-click.
        A block opened into that's on ``acting``'s page (the workspace's, release 5.202, decision 899) is under the soft edge
        in place of its bar, named for its own page, and the line after it names ``outer``, the block it's in, again. Quiet,
        since release 5.293 (decision 1417), a follow-up's block opened into is its task line and the lines under it
        (``one_line_html``), with no head and no bar, the soft edge kept."""
        copies = all_notes.copied_to(self.m, notes) if notes else {}
        out: list[str] = []
        again = ""  # the block's own name, for the next line after a block of the acting task's opened into

        def put(piece: str) -> None:
            nonlocal again
            out.append(anchored(piece, again) if again and piece else piece)
            again = again if not piece else ""

        def opened_into(head: str, block: all_notes.Block, bar: str) -> None:
            nonlocal again
            inner = head + self.note_lines_html(block.lines, block.page, opened=False)
            if acting and block.page == acting:
                put(own_edge(anchored(inner, f"block:{block.page}:{block.capture or ''}")))
                again = outer
            else:
                put(self._barred(inner, bar, 12))

        i = 0
        while i < len(lines):
            x = lines[i]
            if not self.shows_line(x):  # quiet, a file saved to a task (release 5.266)
                i += 1
                continue
            if x.kind in FILE_KINDS and not self.quiet:  # quiet, each is a line of its own (release 5.266)
                files, i = self.file_run(lines, i)
                put(self.files_line(files))
                continue
            i += 1
            nb = all_notes.follow_up_block(self.m, notes, x.ref, cache) if opened and notes and x.kind == "task" else None
            # Quiet, the follow-up's block is its task line and the lines under it, with no head and no bar (release 5.293,
            # decision 1417); under the work window's soft edge when it's the acting task's.
            one = self.one_line_html(nb, nb.page) if nb is not None and all_notes.is_follow_up(self.m, nb) else ""
            if nb is not None and one:
                if acting and nb.page == acting:
                    put(own_edge(anchored(one, f"block:{nb.page}:{nb.capture or ''}")))
                    again = outer
                else:
                    put(one)
                continue
            if nb is not None:
                head = (f'<p class="nl" style="margin-top: 2px; margin-bottom: 2px">{self.page_chip(x.ref, "")} '
                        f'<span class="rel">follow-up, on its page</span></p>')
                opened_into(head, nb, NEST_BAR)
                continue
            # A pointer line opens into the lines it points to, on their page (release 5.143, decisions 604, 613 and 614).
            pb = all_notes.pointer_block(self.m, x.ref, cache) if opened and x.kind == "pointer" else None
            if pb is not None:
                head = (f'<p class="nl" style="margin-top: 2px; margin-bottom: 2px">{self.page_chip(pb.page, "")} '
                        f'<span class="rel">{"moved there" if pb.key else "on its page"}</span></p>')
                opened_into(head, pb, MOVED_BAR)
                continue
            key = " ".join(markup.to_plain(x.text).split()).casefold() if copies and x.kind == "text" else ""
            put(self.note_line_html(x, also_on=copies.get(key), page=page))
        return anchored("".join(out), anchor)

    def file_run(self, lines: list[notes_page.Line], i: int) -> tuple[list[tuple[str, str, str]], int]:
        """The run of file, attachment and picture lines from ``i`` (``run_files``)."""
        return run_files(self.m.documents, lines, i)

    def files_line(self, files: list[tuple[str, str, str]], right: str = "", anchor: str = "") -> str:
        """A run of files as one line (decision 715): the paperclip and the files' names, each opening its file with its
        description in its tooltip, "+3 more" after four (their names in its tooltip); ``right``, at the line's right,
        is a block's page and time when the block is only files. Drawn while All notes shows everything: quiet, since release
        5.266 (release K, amending decision 891's paperclip), a file saved to a task isn't drawn, and the rest are lines."""
        sep = ' <span class="faint">·</span> '
        names = CLIP + " " + sep.join(link(f"doc:{d}", name, desc or name) for d, name, desc in files[:ROLLED_SHOWN])
        rest = files[ROLLED_SHOWN:]
        if rest:
            names += f'{sep}<span class="rel" title="{esc(", ".join(n for _d, n, _x in rest))}">+{len(rest)} more</span>'
        a = f'<a name="{esc(anchor)}"></a>' if anchor else ""
        if right:
            return (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: 6px; margin-bottom: 2px"><tr>'
                    f'<td valign="top">{a}{names}</td><td valign="top" align="right" class="src">{right}</td></tr></table>')
        return f'<p class="nl" style="margin-top: 0px; margin-bottom: 0px">{a}{names}</p>'

    # ---- All notes By meeting and By topic (release 5.157, the notes topics plan's decisions 709 to 717) ----
    def grouped_notes(self, task_id: str, state: PageState) -> tuple[str, topics.Grouped]:
        """All notes By meeting or By topic, as ``state.notes_group`` says, every day of it (decision 714): a band per task
        in tree order, each led by its line (its fold, the tasks above it, its chip and the pencil, decision 716), unless
        it's folded (713). By meeting, each band's occasions oldest first (710); By topic, its topics in the order first
        used, each topic's runs oldest first, then its lines under no topic heading (711). Quiet (release 5.201, decision
        896): no counts after a topic, no grey tags or lead tags, no emails and no updates; the bands' lines stay. With
        ``state.notes_acting`` (release 5.202, decision 899) that task's own blocks and runs are under a soft edge."""
        g = topics.grouped(self.m, task_id, state.notes_group, self.trim(), state.stop_at_projects)
        convs = self.conversations_of(task_id, state.stop_at_projects)
        out = []
        # A project's Meetings heading (release 5.266): By topic in its own band, after its stock headings and before its
        # first other level 1 topic, as the notes page draws it; else at the top.
        heading = self.meetings_heading(task_id, state)
        own = next((b for b in g.bands if b.task == task_id and b.task not in state.notes_folded), None) if g.group == "topic" else None
        if heading and own is None:
            out.append(heading)
            heading = ""
        for band in g.places():  # an inner project (release 5.222, decision 986) is one folded entry in its place
            if isinstance(band, str):
                out.append(self.inner_entry(task_id, band, state))
                continue
            folded = band.task in state.notes_folded
            out.append(self.band_line(task_id, band, folded))
            if folded:
                continue
            if g.group == "meeting":
                for n, (o, blocks) in enumerate(band.occasions):
                    out.append(self.occasion_line(o, topics.occasion_anchor(band.task, n), blocks[0]))
                    edged = Edged(out, state.notes_acting)  # the workspace's own blocks under a soft edge (release 5.202)
                    for b in blocks:
                        edged.into(b.page).append(self.grouped_block(b, o, convs, task_id))
                    edged.close()
                continue
            here = f"block:{band.task}:"  # a double-click on a topic's line opens the band's page
            stock = {h.key for h in self.stock_headings}
            for n, (t, level) in enumerate(band.ordered()):
                if heading and band is own and level == 1 and (1, " ".join(t.words.split()).casefold()) not in stock:
                    out.append(heading)
                    heading = ""
                # A level 1 topic as a heading, its level 2 and 3 topics as bold lines, not indented (decision 711, P9).
                style = f"margin-top: {14 if level == 1 else 8}px; margin-bottom: 2px"
                count = "" if self.quiet else f' <span class="rel">· {topics.runs_words(band.runs_in(t))}</span>'
                out.append(f'<p class="{"topic" if level == 1 else "sub2"}" style="{style}">{self.anchors(topics.topic_anchor(band.task, n), here)}'
                           f'{esc(t.words)}{count}</p>')
                out += self.runs_html(t.runs, convs, task_id, state.notes_acting)
            if heading and band is own:  # no other level 1 topic: after its topics
                out.append(heading)
                heading = ""
            if band.loose:
                count = "" if self.quiet else f' <span class="rel">· {topics.runs_words(len(band.loose))}</span>'
                out.append(f'<p class="loose" style="margin-top: 14px; margin-bottom: 2px">{self.anchors(topics.loose_anchor(band.task), here)}'
                           f'{topics.LOOSE}{count}</p>')
                out += self.runs_html(band.loose, convs, task_id, state.notes_acting)
        if not g.bands and not g.inner:
            out.append('<p class="note">No notes yet, on this page or under it.</p>')
        return "".join(out), g

    @staticmethod
    def anchors(*names: str) -> str:
        """Named anchors for the start of a line: Qt keeps them only inside a paragraph."""
        return "".join(f'<a name="{esc(n)}"></a>' for n in names)

    def band_line(self, here: str, band: topics.Band, folded: bool) -> str:
        """A band's line (decisions 710 and 716): its fold, the tasks from the All notes' task down to it in grey, its chip
        ("this task" after the All notes' own), and the pencil, which opens its page."""
        tip = "Unfold this task's notes" if folded else "Fold this task's notes"
        fold = f'<a href="allnotes:fold:{esc(band.task)}" title="{esc(tip)}">{CHEVRON_RIGHT if folded else CHEVRON_DOWN}</a>'
        path = " › ".join(self.m.task(x).title for x in band.above)
        where = f'<span class="rel">{esc(path)} ›</span> ' if path else ""
        own = ' <span class="rel">this task</span>' if band.task == here else ""
        pen = self.pen(f"notesgo:{band.task}:", BAND_PEN_TIP)
        anchors = self.anchors(topics.band_anchor(band.task), f"block:{band.task}:")
        return (f'<p class="band" style="margin-top: 20px; margin-bottom: 4px">{anchors}{fold} {where}'
                f'{self.page_chip(band.task, "")}{own} &nbsp;{pen}</p>')

    def occasion_line(self, o: topics.Occasion, anchor: str, first: all_notes.Block) -> str:
        """By meeting's line for an occasion (decision 710): a meeting's mark and name, which opens it, or "Notes" or
        "Email"; then its day, once (716): a meeting's name without the day it starts or ends with (release 5.216,
        decision 937)."""
        mark = '<img src="lk:meeting" width="14" height="14"> ' if o.meeting else ""
        name = link(f"task:{o.meeting}", meetings.name_without_day(o.label, o.day), f"Open {o.label}", "tl") if o.meeting else esc(o.label)
        anchors = self.anchors(anchor, f"block:{first.page}:{first.capture or ''}")
        return (f'<p class="occ" style="margin-top: 10px; margin-bottom: 2px">{anchors}{mark}{name}'
                f' <span class="rel">· {esc(topics.short_day(o.day, self.today))}</span></p>')

    def tag_line(self, o: topics.Occasion, anchor: str) -> str:
        """By topic's grey line naming a run's occasion, when it changes (decision 711): "Cooling tower weekly · Tue 10 Nov"."""
        mark = '<img src="lk:meeting" width="14" height="14"> ' if o.meeting else ""
        return f'<p class="tag" style="margin-top: 6px; margin-bottom: 1px">{self.anchors(anchor)}{mark}{esc(topics.occasion_words(o, self.today))}</p>'

    def email_line(self, b: all_notes.Block, convs: dict[str, str], here: str, anchor: str) -> str:
        """An email's block in By meeting or By topic: one line, its mark and its words, opening its conversation (606)."""
        c = self.m.captures[b.capture or ""]
        href = f"conv:{here}/{convs[c.id]}" if c.id in convs else f"capture:{c.id}"
        return (f'<p class="nl" style="margin-top: 0px; margin-bottom: 0px">{self.anchors(anchor)}<img src="ft:mail" width="14" height="14"> '
                f'{link(href, b.label, "Open the conversation" if c.id in convs else "Open the email", "tl")}</p>')

    def grouped_block(self, b: all_notes.Block, o: topics.Occasion, convs: dict[str, str], here: str) -> str:
        """A block under its occasion in By meeting: its lines as written, its topic headings as headings, a task line and
        a pointer line each one line (decision 710), a run of files one line (715); lines moved from a page that isn't a
        meeting's led by where they came from. Quiet, a follow-up's own block is its task line and the lines under it
        (release 5.293, ``one_line_html``)."""
        name = f"block:{b.page}:{b.capture or ''}"
        if topics.is_email(self.m, b):
            return self.email_line(b, convs, here, name)
        one = self.one_line_html(b, b.page) if all_notes.is_follow_up(self.m, b) else ""
        if one:
            return anchored(one, name)
        c = self.m.captures.get(b.capture or "")
        lead = f'<p class="tag" style="margin-top: 4px; margin-bottom: 1px">{esc(b.label)}</p>' if b.key and not o.meeting and not self.quiet else ""
        lines = self.note_lines_html(b.lines, b.page, notes=c.id if c is not None and c.item == "notes" else None, opened=False)
        return anchored(lead + lines, name)

    def runs_html(self, runs: list[topics.Run], convs: dict[str, str], here: str, acting: str = "") -> list[str]:
        """A topic's runs, or a band's lines under no topic heading (decision 711): each run's lines, led by its occasion in
        grey when that changes from the run above; quiet (release 5.201, decision 896), a little room in its place. The
        runs of ``acting``'s own page are under a soft edge (release 5.202, decision 899). Quiet, a run that starts at a
        follow-up's own block's first line has that line as its task line (release 5.293, ``one_line_html``)."""
        out: list[str] = []
        edged = Edged(out, acting)
        last: topics.Occasion | None = None
        for r in runs:
            into = edged.into(r.block.page)
            name = f"block:{r.block.page}:{r.block.capture or ''}"
            if r.occasion != last and not self.quiet:
                into.append(self.tag_line(r.occasion, name))
            elif r.occasion != last and last is not None:
                into.append(RUN_GAP)
            last = r.occasion
            if not r.lines:
                into.append(self.email_line(r.block, convs, here, name))
                continue
            starts = r.block.lines and r.lines[0] is r.block.lines[0] and all_notes.is_follow_up(self.m, r.block)
            one = self.one_line_html(replace(r.block, lines=r.lines), r.block.page) if starts else ""
            if one:
                into.append(anchored(one, name))
                continue
            c = self.m.captures.get(r.block.capture or "")
            into.append(self.note_lines_html(r.lines, r.block.page, notes=c.id if c is not None and c.item == "notes" else None,
                                             opened=False, anchor=name))
        edged.close()
        return out

    # ---- email conversations (release 5.122, the email section plan's decisions 455 to 463) ----
    def me_name(self) -> str | None:
        """The owner's name, which a conversation says as "you"."""
        return self.m.person_name(self.me) if self.me and self.me in self.m.people else None

    def senders(self, cv: email_conversations.Conversation) -> list[str]:
        """Who wrote a conversation's emails; for an email kept without its rows (decision 463), from its From line."""
        return list(dict.fromkeys(x for x in (self.sender(e) for e in cv.emails) if x))

    def sender(self, e: email_conversations.Email) -> str:
        return e.sender or (sender_of(self.content_of(e.capture)) if e.pos < 0 else "")

    def conversation_rows(self, t: Task, convs: list, ids: list[str], state: PageState) -> str:
        """The Email conversations section's body (decision 458): a row per conversation, the newest first, as a file's row
        is drawn (release 5.114): the mail mark, its subject in the text's colour with its count of emails in grey and the
        subtask it's on, a grey line of who's written and the newest email's first words, and its newest day at the end.
        The subject opens the conversation's page. The first ``SHOWN``, then Show all (decision 456)."""
        ec = email_conversations
        me = self.me_name()
        shown = convs if state.conversations else convs[:ec.SHOWN]
        rows = []
        for cv in shown:
            n = len(cv.emails)
            subject = link(f"conv:{t.id}/{cv.id}", cv.subject, CONVERSATION_TIP, "tl")
            count = f' <span class="rel">&nbsp;{n}</span>' if n > 1 else ""
            where = ec.task_in(cv, ids)
            words = ec.snippet(ec.newest_words(self.m, cv, self.content_of))
            line = esc(ec.who(self.senders(cv), me)) + (f" · {esc(words)}" if words else "")
            rows.append(f'<tr><td valign="top" width="22"><img src="ft:mail" width="16" height="16"></td>'
                        f'<td valign="top">{subject}{count}{self.from_chip(where or "", t.id)}<br><span class="sub">{line}</span></td>'
                        f'<td valign="top" align="right" class="rel" width="64">{esc(short(to_date(cv.newest.at), self.today))}</td></tr>')
        table = f'<table width="100%" cellspacing="0" cellpadding="3">{"".join(rows)}</table>'
        if len(convs) > ec.SHOWN:
            words = "Show fewer" if state.conversations else f"Show all {len(convs)} conversations"
            table += f'<p style="margin-top: 4px">{link("fold:conversations", words)}</p>'
        return table

    def conversation_page(self, task_id: str, conversation_id: str, state: PageState) -> str:
        """A conversation's page (decision 459), opened from a task's Email conversations: back to the task, the subject, a
        line of facts, then every email of it DocRepo holds, oldest first, each with its sender, when, To, its own words
        (the quoted emails folded, decision 462), its capture's files, and Open in Outlook, Reply all and Open capture."""
        ec = email_conversations
        cv = ec.find(self.m, conversation_id)
        back = (f'<p class="crumbs">{link(f"task:{task_id}", "‹ " + self.m.task(task_id).title, "Back to the task", "tq")}</p>'
                if task_id in self.m.tasks else "")
        if cv is None:
            return back + '<p class="note">This conversation isn\'t here any more: the captures of its emails were discarded.</p>'
        me = self.me_name()
        n = len(cv.emails)
        first, last = cv.emails[0].at, cv.newest.at
        span = self.day(first) if first[:10] == last[:10] else f"{self.day(first)} to {self.day(last)}"
        tasks = cv.tasks()
        # The task it was opened from in words, as the crumbs above are the way back; the others as names (release 5.186).
        on = "on " + ", ".join(esc(self.m.task(x).title) if x == task_id else self.task_link(x, "tl") for x in tasks) if tasks \
            else '<span class="faint">not filed to a task</span>'
        head = (back + page_title(esc(cv.subject))
                + f'<p class="facts">{esc(ec.who(self.senders(cv), me, most=6))} · {n} email{"s" if n != 1 else ""} · {esc(span)} · {on}</p>')
        blocks, filed = [], set()
        for i, e in enumerate(cv.emails):
            blocks.append(self.email_block(cv, e, task_id, state, first=i == 0, newest=i == n - 1 and n > 1, files=e.capture not in filed))
            filed.add(e.capture)  # a capture's files, under the first of its emails here (decision 461)
        return head + RULE.join(blocks)

    def email_block(self, cv: email_conversations.Conversation, e: email_conversations.Email, task_id: str, state: PageState, *,
                    first: bool = True, newest: bool = False, files: bool = True, subject_line: bool = True, mark: str = "",
                    lead: str = "", acts: bool = True) -> str:
        """One email as a conversation's page draws it (decision 459), and the work window's Emails page reads it (release
        5.277, decision 1328): its sender, To and when, "Newest" on the page's last one, a subject of its own, ``lead`` (the
        Emails page's line of what it answers), its own words with the quoted ones folded (decision 462), what the owner
        wrote with it, its capture's files (``files``, decision 461), then Open in Outlook, Reply all and Open capture
        (``email_acts``). ``mark`` goes before the sender (the Emails page's dot in its branch's colour)."""
        ec = email_conversations
        me = self.me_name()
        text = ec.email_text(self.m, e, self.content_of(e.capture))
        own, quoted = ec.own_words(text.words)
        sender = ec.who([self.sender(e)], me) if self.sender(e) else "An unknown sender"
        when = f"{self.long(e.at)} {e.at[11:16]}".strip()
        to = f'<span class="sub"> &nbsp;to {esc(clip(ec.to_words(text.to, me), 120))}</span>' if text.to else ""
        chip_ = f" &nbsp;{chip('Newest', 'lbl')}" if newest else ""
        # An email whose subject was changed says its own (a reply joined by In-Reply-To, decision 457).
        own_subject = (f'<br><span class="sub">Subject: {esc(e.subject)}</span>'
                       if subject_line and e.subject and ec.clean_subject(e.subject) != cv.subject else "")
        parts = [f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: {4 if first else 16}px"><tr>'
                 f'<td valign="top">{mark}<span class="ttl">{esc(sender[:1].upper() + sender[1:])}</span>{to}{chip_}{own_subject}</td>'
                 f'<td valign="top" align="right" class="rel" style="white-space: nowrap">{esc(when)}</td></tr></table>']
        if lead:
            parts.append(f'<p class="sub" style="margin-top: 4px; margin-bottom: 0px">{lead}</p>')
        if own:
            parts.append(f'<p style="margin-top: 6px; margin-bottom: 0px">{multiline(own)}</p>')
        else:
            parts.append('<p class="note" style="margin-top: 6px">DocRepo has none of its words here; its capture\'s page has what was kept.</p>')
        if quoted:
            key = f"q:{e.ref}"
            if key in state.expanded:
                parts.append(f'<p class="sub" style="margin-top: 6px">{multiline(quoted)}</p>'
                             f'<p class="sub">{link("more:" + key, "Hide the quoted emails", quiet="cmd")}</p>')
            else:
                parts.append(f'<p class="sub" style="margin-top: 4px">{link("more:" + key, "Show the quoted emails", "What it quotes of the emails before it", "cmd")}</p>')
        if text.note:
            parts.append(f'<p class="sub" style="margin-top: 6px">Your words with it: {multiline(clip(text.note, 400))}</p>')
        if files:
            parts.append(self._capture_files(e.capture))
        if acts:
            parts.append(f'<p class="sub" style="margin-top: 6px">{self.email_acts(e, task_id)}</p>')
        return "".join(parts)

    def email_acts(self, e: email_conversations.Email, task_id: str) -> str:
        """An email's Open in Outlook, Reply all and Open capture (decision 460), the task it's on when it isn't
        ``task_id``, and the other captures of it."""
        acts = []
        if e.can_open:
            acts.append(link(f"outlook:{e.ref}", "Open in Outlook", "The email itself in Outlook: from its place there, else its saved .msg", "cmd"))
            acts.append(link(f"replyall:{e.ref}", "Reply all", "Reply all in Outlook, as a T-mail: its replies come back to its task", "cmd"))
        acts.append(self.capture_link(e.capture, "Open capture", "cmd"))
        where = (self.from_chip(e.tasks[0], task_id) if task_id not in e.tasks else "") if e.tasks else ' <span class="faint">not filed</span>'
        also = f' <span class="faint">· also in {esc(", ".join(c for c, _p in e.also))}</span>' if e.also else ""
        return f'{" &nbsp;·&nbsp; ".join(acts)}{where}{also}'

    def _capture_files(self, capture_id: str) -> str:
        """A capture's files under its email on a conversation's page: its attachments, and the links and pictures email
        layer 0 kept, each a row with its type's mark (decision 461)."""
        c = self.m.captures[capture_id]
        rows = []
        for doc_id in c.document_ids:
            d = self.m.documents.get(doc_id)
            if d is None:
                continue
            kind = file_type(d.name, d.original)
            shown, said = document_lines(d)  # a link named for what it is (release 5.270, decision 1322)
            if is_link(d.original):
                kind = link_type(d.original or "")
                name = link(f"opendoc:{d.id}", shown, "Opens in your browser: " + (d.original or ""), "tl")
            elif is_folder(d.original):
                name = link(f"opendoc:{d.id}", d.name, "Opens in File Explorer: " + (d.original or ""), "tl")
            else:
                name = link(f"show:doc:{d.id}", d.name, f"{type_name(kind)} · Email attachment. Click to show it in File Explorer.", "tl")
            desc = f' <span class="sub">{esc(said)}</span>' if said else ""
            rows.append(f'<tr><td valign="top" width="22"><img src="ft:{kind}" width="16" height="16"></td><td valign="top">{name}{desc}</td></tr>')
        return f'<table cellspacing="0" cellpadding="2" style="margin-top: 6px">{"".join(rows)}</table>' if rows else ""

    def show_key(self, f) -> str:
        """The address that shows a file in File Explorer: a saved file's, else its document's."""
        if f.kind in ("Saved file", "Old version"):
            copy = next((c for c in self.m.copies if c.task == f.task and c.name == f.name), None)
            return f"show:copy:{copy.id}" if copy else f"doc:{f.document}"
        return f"show:doc:{f.document}"

    # ---- stories ----
    def history_of(self, task_id: str, state: PageState) -> list[Event]:
        """A task's History as ``state`` shows it (release 5.203, the notes history plan's decisions 901 to 903, and 921): the
        owner's updates (``stories.history``), or with Show every change its whole story. Only the drawing filters."""
        return stories.history(self.stories.story(task_id), state.every_change)

    @staticmethod
    def history_foot(every: int, updates: int, state: PageState) -> str:
        """Show every change at the foot of a History that leaves some out (decision 902): ``every`` entries in all, of which
        ``updates`` are the owner's updates. Once it's clicked, Show updates only goes back."""
        hidden = every - updates
        if hidden <= 0:
            return ""
        if state.every_change:
            return (f'<p class="rel" style="margin-top: 6px">'
                    f'{link("history:updates", "Show updates only", "Only your updates, as the History shows them first")}</p>')
        tip = f"{hidden} more: changes of state, Today and agendas, reminders, waits, dates, people, labels, priority and subtasks"
        return f'<p class="rel" style="margin-top: 6px">{link("history:every", "Show every change", tip)}</p>'

    def history_log(self, task_id: str, state: PageState) -> tuple[str, str]:
        """The History behind a status card, on the task page and in the workspace (decisions 901, 902 and 921): its entries
        by day with Show every change at their foot, and its count's words (``history_words``: "3 updates", or "8 changes"
        with Show every change). ("", "") when there's nothing to show. A project's words count its work's too (release
        5.222, decision 987: "3 updates · 12 in its work"), whose lines ``work_history`` reads when the fold opens."""
        everything = self.stories.story(task_id)
        updates = stories.history(everything)
        log = everything if state.every_change else updates
        work = self.work_count(task_id) if WORK_COUNTED else None
        if not log:
            return ("", self.history_words([], state, work)) if work or (work is None and self.has_work_history(task_id)) else ("", "")
        foot = self.history_foot(len(everything), len(updates), state)
        return self.story_list(log, lambda e: self.log_item(e), state) + foot, self.history_words(log, state, work)

    @staticmethod
    def history_words(log: list[Event], state: PageState, work: int | None = 0) -> str:
        """The History's count on its fold: "3 updates", the owner's updates alone, how the task began not counted
        (decision 921); "History" when there's none yet, so the fold still opens on how it began and Show every change;
        with Show every change, "8 changes", every entry shown. A project's (release 5.222, decision 987) says what its
        work adds, "3 updates · 12 in its work", or "· more in its work" with ``work`` None, not counted with the page."""
        if state.every_change:
            own = f"{len(log)} change{'s' if len(log) != 1 else ''}"
        else:
            n = sum(1 for e in log if e.kind == "update")
            own = f"{n} update{'s' if n != 1 else ''}" if n else "History"
        if work is None:
            return f"{own} · more in its work"
        return f"{own} · {work} in its work" if work else own

    # ---- a project's History, gathered (release 5.222, the design workspace's docs/mods/project-plan.md, decision 987) ----
    def has_work_history(self, task_id: str) -> bool:
        """Whether a task's History has an In its work to read when its fold opens: a project with a work or an inner
        project. Read from the tree alone, with the page."""
        return self.m.is_project(task_id) and bool(self.m.work_walk(task_id))

    def work_count(self, task_id: str) -> int:
        """How many lines a project's In its work shows (decision 987): its work's updates in the owner's words
        (``Stories.said_count``: one pass over each task's status log and Update captures, with ``said``'s test, the
        stories not told), and one for each inner project with an update of its own. 0 for a task that isn't a project."""
        if not self.has_work_history(task_id):
            return 0
        n = sum(self.stories.said_count(x) for x in self.m.work_of(task_id)[1:])
        return n + sum(1 for p in self.m.inner_projects(task_id) if self.stories.said_count(p))

    def work_history(self, task_id: str, state: PageState) -> str:
        """A project's History's second part, In its work (decision 987), read when the fold opens: a group for each task in
        its work (``Model.work_of``) with updates in the owner's words, headed by its title (a link) and, when it's deeper
        than one level, its path below the project; its updates newest first, each with its day and its state chip, as the
        History's lines; and a group for each inner project with an update, its latest alone, its title with the project's
        mark. The groups by their newest update, newest first, the tree's order between equals. Show every change is the
        project's own list's, so these stay updates. "" for a task that isn't a project, or one whose work has no update."""
        if not self.has_work_history(task_id):
            return ""
        newest = replace(state, order="new")
        groups: list[tuple[str, str]] = []

        def said(x: str) -> list[Event]:
            return [e for e in stories.history(self.stories.story(x)) if e.kind == "update"]

        for x in self.m.work_of(task_id)[1:]:
            if log := said(x):
                groups.append((log[-1].at, self.work_group(task_id, x, log, newest)))
        marks = task_tile.marks(self.m, self.today)
        for x in self.m.inner_projects(task_id):
            if log := said(x):
                groups.append((log[-1].at, self.work_group(task_id, x, log[-1:], newest, self.project_mark(x, marks))))
        if not groups:
            return ""
        groups.sort(key=lambda g: g[0], reverse=True)
        tip = "The updates of the tasks in this project, and the latest of each project inside it, newest first"
        return (f'<p class="chs" style="margin-top: 14px"><span title="{esc(tip)}">In its work</span></p>'
                + "".join(h for _at, h in groups))

    def work_group(self, project: str, task_id: str, log: list[Event], state: PageState, mark: str = "") -> str:
        """One group of In its work (decision 987): the task's title, a link, its path below the project in grey when it's
        deeper than one level ("Installation › Rigging plan"), then its updates by day."""
        path = self.path_below(project, task_id)
        where = f'<br><span class="rel">{esc(" › ".join(self.m.task(x).title for x in path))}</span>' if path else ""
        head = f'<p style="margin-top: 8px; margin-bottom: 0px">{mark}<span class="ttl">{self.task_link(task_id)}</span>{where}</p>'
        return head + self.story_list(log, lambda e: self.log_item(e), state)

    def path_below(self, project: str, task_id: str) -> list[str]:
        """The tasks between a project and a task in its work, on the task's first way up through the project that meets no
        other project: [] for one directly under it."""
        ids = self.m.project_ids()
        found: list[str] | None = None
        for chain in self.m.chains_of(task_id):
            if project in chain:
                between = chain[chain.index(project) + 1:-1]
                if not any(x in ids for x in between):
                    return between
                found = between if found is None else found
        return found or []

    def story_tab(self, t: Task, state: PageState, ids: list[str], kind: str) -> str:
        """This task's story, with its parents' and subtasks' as chapters under sentence-case headings. The order and the
        chapters' Open all and Close all are in the history's menus."""
        anc = [x for x in dict.fromkeys(y for chain in self.m.chains_of(t.id) for y in chain[:-1]) if x in ids]
        subs = [(x, d) for x, d in self.stories.subtask_tree(t.id) if x in ids]
        out = []
        if anc:
            out.append('<p class="chs">Parent tasks</p>' + "".join(self.chapter(x, 0, kind, state) for x in anc))
        if anc or subs:
            out.append('<p class="chs">This task</p>')
        out.append(self.story_body(t.id, kind, state))
        if subs:
            out.append(f'<p class="chs">Subtasks · {len(subs)}</p>' + "".join(self.chapter(x, d, kind, state) for x, d in subs))
        if kind == "log":  # Show every change at the History's foot (decision 902), when it hides something
            out.append(self.history_foot(sum(len(self.stories.story(x)) for x in ids), sum(len(stories.history(self.stories.story(x))) for x in ids), state))
        return "".join(out)

    def story_body(self, task_id: str, kind: str, state: PageState) -> str:
        """A task's status log or raw text log as a list, with the page's folding and order."""
        if kind == "log":
            return self.story_list(self.history_of(task_id, state), lambda e: self.log_item(e), state)
        items = self.stories.raw_items(task_id)
        if not items:
            return '<p class="note">Nothing has come in yet.</p>'
        on_page = notes_page.on_page(self.m, task_id, self.m.pages.get(task_id, ""), self.stories)
        return self.story_list(items, lambda r: self.raw_item(r, state, task_id, on_page), state)

    def story_list(self, items: list, render: Callable, state: PageState) -> str:
        """Entries grouped by day, with a heading for each month when they span more than one."""
        xs = list(reversed(items)) if state.order == "new" else items
        days: list[tuple[str, list]] = []
        for x in xs:
            d = x.at[:10]
            if days and days[-1][0] == d:
                days[-1][1].append(x)
            else:
                days.append((d, [x]))
        spans = len({d[:7] for d, _ in days}) > 1
        rows, prev = [], ""
        for d, entries in days:
            if spans and d[:7] != prev:
                rows.append(f'<tr><td colspan="2" class="month">{MONTH_NAMES[int(d[5:7]) - 1]} {d[:4]}</td></tr>')
            prev = d[:7]
            rows.append(f'<tr><td class="day" valign="top" width="78">{esc(self.long(d))}</td>'
                        f'<td valign="top">{"".join(render(e) for e in entries)}</td></tr>')
        return f'<table width="100%" cellspacing="0" cellpadding="4">{"".join(rows)}</table>'

    def log_item(self, e: Event) -> str:
        """One status log entry as a line, with a link to the capture that made it: since release 5.203 (decision 904), an
        update whose capture brought an email, files or links has a mark there instead, an envelope or a paperclip, whose
        tooltip names them (``brought``). Since release 5.289 (decision 1398, "from C000456") a task an item made, from a
        meeting's notes or a settle of its proposals, says so: "Created under P-204A seal failures, from C000456.", the
        capture's ID its link, in place of the note link (the design workspace's ``docs/mods/meeting-settle-plan.md``,
        call H13)."""
        src = f' <a href="capture:{esc(e.via)}" title="Open the capture, {esc(e.via)}"><span class="sub">note</span></a>' if e.via in self.m.captures else ""
        if src and e.kind == "update":
            if self._mails is None:
                self._mails = progress_index(self.m)
            picture, said = brought(self.m, e.via or "", self._mails)
            if picture:
                tip = esc(plain_tip(f"{said}\nOpen the capture, {e.via}")).replace("\n", "&#10;")  # a line each, in Qt's tooltip too
                src = f' <a href="capture:{esc(e.via)}" title="{tip}"><img src="{picture}" width="14" height="14"></a>'
        if e.kind == "sub":
            what = self.task_link(e.task) if e.task else esc(e.text)
            return f'<p>↳ {esc(e.verb)}: {what}{f" <span class=sub>· {esc(e.note)}</span>" if e.note else ""}</p>'
        if e.kind == "created":
            head = {"import": "Imported from the Excel tracker", "unfiled": "Made into a task from an unfiled capture", "new": "Created"}[e.how]
            where = f" under {' and '.join(self.task_link(p) for p in e.parents)}" if e.parents else "" if e.how == "import" else " as a top-level task"
            item = self.m.captures.get(e.via or "")
            if src and item is not None and item.item == "task" and item.from_notes:  # an item's task (decision 1398)
                made = f'<a href="capture:{esc(e.via)}" title="Open the capture, {esc(e.via)}">{esc(e.via)}</a>'
                out = f"<p>{state_chip(e.state)} {head}{where}, from {made}."
            else:
                out = f"<p>{state_chip(e.state)} {head}{where}.{src}"
            if e.text:
                out += f"<br>{multiline(e.text)}"
            if e.status:
                out += f'<br><span class="sub">Update:</span> {multiline(e.status)}'
            if e.facts:
                out += f'<br><span class="facts">{" · ".join(esc(x) for x in e.facts)}</span>'
            return out + "</p>"
        facts = " ".join(e.facts)
        main = e.main or facts or ("" if e.state_words else "Updated, with no field changes.")
        rest = facts if e.main else ""
        out = f"<p>{state_chip(e.state, e.state_words) + ' ' if e.state_words else ''}{multiline(main)}{'' if rest else src}"
        if rest:
            out += f'<br><span class="facts">{esc(rest)}</span>{src}'
        return out + "</p>"

    def raw_item(self, r: RawItem, state: PageState, task_id: str = "", on_page: set[str] | None = None) -> str:
        """An entry on the Captures tab. A capture (release 5.25, decision 104) says whether its block is on the task's
        notes page, linking to it there, or offers to add it again (decision 109): its text is the page's to show. A
        document version still shows what changed."""
        key = r.capture or f"V{r.document}{r.at}"
        title = self.capture_link(r.capture, r.title, "tl") if r.capture else link(f"doc:{r.document}", r.title, quiet="tl")
        # An item (release 5.8) says whose notes it came from.
        notes = f' <span class="lead">· from the notes of</span> {self.capture_link(r.from_notes, r.from_title)}' if r.from_notes else ""
        out = f'<p><span class="lead">{esc(r.lead)}</span>{notes}<br><span class="ttl">{title}</span>'
        if r.capture and on_page is not None:
            if r.capture in on_page:
                out += f'<br>{link(f"goto:{task_id}:{r.capture}", "On the notes page", "Show its block on the notes page")}'
            else:
                out += (f'<br><span class="sub">Not on the notes page</span> · '
                        f'{link(f"readd:{task_id}:{r.capture}", "Add it again", "Put its block back on the notes page, as it was added")}')
            if r.documents:
                out += '<br><span class="facts">Files: ' + ", ".join(link(f"doc:{d}", name, desc) for d, name, desc in r.documents) + "</span>"
            return out + "</p>"

        def shown(text: str) -> str:
            return self.file_words(markup.to_line_html(text)) if r.formatted else multiline(text)

        if r.summary:
            out += f'<br><span class="lead">Summary · {esc(r.summary_type or "")}</span><br>{multiline(r.summary)}'
            if r.text:
                if key in state.originals:
                    out += f'<br>{link(f"orig:{key}", "Hide " + r.original_label.lower())}<br><span class="sub">{shown(r.text)}</span>'
                else:
                    out += f'<br>{link(f"orig:{key}", "Show " + r.original_label.lower())}'
        elif r.text:
            # A formatted capture's text is markup (mods log round 2, M0045): shown with its formatting, folded at a line.
            short_text = markup.clip(r.text, FOLD_CHARS) if r.formatted else clip(r.text, FOLD_CHARS)
            if short_text != r.text and key not in state.expanded:
                out += f'<br>{shown(short_text)} {link(f"more:{key}", "Show all")}'
            else:
                out += f"<br>{shown(r.text)}" + (f' {link(f"more:{key}", "Show less")}' if short_text != r.text else "")
        if r.documents:
            out += '<br><span class="facts">Files: ' + ", ".join(link(f"doc:{d}", name, desc) for d, name, desc in r.documents) + "</span>"
        return out + "</p>"

    def chapter(self, task_id: str, depth: int, kind: str, state: PageState) -> str:
        """Another task's story, behind a header with its state, latest status (or entry count) and latest date."""
        k = self.m.task(task_id)
        is_open_ = task_id in state.chapters
        notes = self.m.raw_log_of(task_id)
        empty = kind == "notes" and not notes
        dates = sorted(e.at for e in (self.history_of(task_id, state) if kind == "log" else notes))
        summary = (k.current_status or "No update yet") if kind == "log" else "No entries" if empty else f"{len(notes)} entr{'ies' if len(notes) > 1 else 'y'}"
        caret = "" if empty else f'<a href="chap:{esc(task_id)}">{CHEVRON_DOWN if is_open_ else CHEVRON_RIGHT}</a>'
        head = (f'<tr><td class="ch" width="{18 + 16 * depth}" align="right">{caret}</td><td class="ch"><span class="ttl">{esc(k.title)}</span> {state_chip(k.state)} '
                f'<span class="sub">{esc(clip(summary, 90))}{" · " + self.day(dates[-1]) if dates else ""}</span>'
                f' &nbsp;<a href="task:{esc(task_id)}" title="Open {esc(k.title)}"><span class="sub">Open ↗</span></a></td></tr>')
        body = f'<tr><td></td><td>{self.story_body(task_id, kind, state)}</td></tr>' if is_open_ and not empty else ""
        return f'<table width="100%" cellspacing="0" cellpadding="3">{head}{body}</table>'

    # ---- the capture page ----
    def what_save_did(self, c: Capture) -> str:
        """What saving a capture made and changed, in words with links."""
        out = []
        if c.created_task:
            out.append(f"Created {self.task_link(c.created_task)}" + (f" under {self.task_link(c.task)}" if c.task else " as a top-level task"))
        if c.has("update") and c.task:
            out.append(f"Updated {self.task_link(c.task)}")
        if c.has("note") and c.task and not c.created_task:
            out.append(f"Added to the raw text log of {self.task_link(c.task)}")
        if c.filed_to:
            out.append(f"Filed to {self.task_link(c.filed_to)}")
        # Meeting notes and items (release 5.8).
        if c.meeting:
            out.insert(0, f"Made the meeting {self.task_link(c.meeting)}")
        if c.from_notes:
            out.append(f"An item from the notes in {self.capture_link(c.from_notes)}")
        made = [x for x in self.m.captures.values() if x.from_notes == c.id]
        if made:
            def what(x: Capture) -> str:
                return (f"task {self.task_link(x.created_task)}" if x.created_task else
                        f"{'decision on' if x.item == 'decision' else 'update to' if x.item == 'update' else 'note on'} {self.task_link(x.task)}" if x.task else esc(x.title))
            out.append(f"Made {len(made)} item{'s' if len(made) > 1 else ''}: " + ", ".join(f'{self.capture_link(x.id)} <span class="sub">{what(x)}</span>' for x in made))
        for a in self.m.agenda:
            if a.closed_by == c.id and a.added_by != c.id:
                out.append(f"Discussed {esc(self.m.task(a.subject).title) if a.subject else 'a note'} from the agenda of {self.target_link(a.target)}")
            if a.added_by == c.id:
                what = esc(self.m.task(a.subject).title) if a.subject else "a note"
                closed = f' <span class="sub">{esc((a.how or "").lower())} {self.day(a.closed)}</span>' if a.closed else ""
                out.append(f"Put {what} on {'' if a.target == TODAY else 'the agenda of '}{self.target_link(a.target)}{closed}")
        if not out:
            out.append("Kept as an unfiled capture, to file later" if self.m.is_unfiled(c) else "Nothing else")
        return "<br>".join(out)

    def capture_page(self, capture_id: str, content: str | None, old_versions: int = 0) -> str:
        """A capture's page: its facts, what its save did, its files and its content text (``content``, read from capture.md)."""
        c = self.m.captures[capture_id]
        rows = [("Saved", esc(f"{self.long(c.saved)} {c.saved[11:16]}")), ("Source", esc(SOURCE_NAMES.get(c.source, c.source))),
                ("Capture types", esc(", ".join(TYPE_NAMES[k] for k in c.types) or "None")), ("What Save did", self.what_save_did(c))]
        pulled = self.m.pulled().get(c.id) if c.emails else None
        if pulled is not None:  # the email intake made it (release 5.265, decision 1198): from which folder, and when
            folder, received, by_conversation = pulled
            when = f", {self.long(received)} {received[11:16]}" if received else ""
            rows.insert(2, (INTAKE_CHIP, esc(f"{folder}{when}")))
            if by_conversation and not c.filed:  # filed as it was pulled (decision 1195)
                rows.append(("Filed", "By its conversation, as it was pulled"))
        if c.filed:
            # How a sort filed it, and the words that decided it (release 5.264, the email intake's decision 1223).
            how = []
            followed = None
            if self.conn is not None:
                from docrepo.follow import filed_row
                from docrepo.sort_apply import how_filed

                how = how_filed(self.conn, self.m, c.id)
                followed = filed_row(self.conn, self.m, c.id)  # filed by a sweep (release 5.274, decision 1349)
            filed = esc(f"{self.long(c.filed)} {c.filed[11:16]}")
            if followed is not None:
                with_whom = self.capture_link(followed.via) if followed.via else "a T-mail"
                filed += f"<br>By its conversation, with {with_whom}" + (", onto a closed task" if followed.closed else "")
            rows.append(("Filed", filed + "".join(f"<br>{esc(words)}" for name, words in how if name == "Filed")))
            rows += [(name, f"<i>{esc(words)}</i>") for name, words in how if name != "Filed"]
        changes = [e for e in self.m.status if e.via == c.id]
        if changes:
            rows.append(("Changes", "<br>".join(esc(f"{shown_name(e.field)}: {e.from_value or 'None'} → {e.to_value or 'None'}") for e in changes)))
        if c.emails:  # each email, its .msg file and what it's about (round 7's item 93, release 5.74)
            # Reply all beside each email DocRepo can find (release 5.105, the knowledge base's stage K8, release B).
            tip = "Reply all in Outlook, as a T-mail: its replies come back to its task"
            reply = {e.pos: f' &nbsp;{link(f"replyall:{c.id}:{e.pos}", "Reply all", tip, "cmd")}' for e in c.emails
                     if (e.entry_id or e.file) and not c.discarded}
            rows.append(("Emails", "<br>".join(
                f'{esc(e.subject or "(no subject)")} <span class="sub">{esc(e.file or "not saved as a file")}</span>{reply.get(e.pos, "")}'
                + (f"<br>{esc(e.description)}" if e.description else "") for e in c.emails)))
        if c.email_layer_0:
            rows.append(("Email layer 0", esc(c.email_layer_0)))
        if c.documents:
            files = []
            for cd in c.documents:
                d = self.m.documents[cd.document]
                # Saved or linked (release 5.145, decision 630), as its row said when it was saved.
                choices = (" · Link" if is_link(d.original) else " · Folder" if is_folder(d.original) else " · Saved" if cd.save_a_copy
                           else " · Linked" if d.original else "") + (" · Extract information" if cd.extract else "")
                files.append(f'{link(f"doc:{d.id}", listed_name(d), quiet="tl")} <span class="sub">{d.id}{choices}</span>'
                             + (f'<br><span class="sub">{esc(d.description)}</span>' if d.description else ""))
            rows.append(("Files", "<br>".join(files)))
        if c.summary:
            rows.append(("Summary", f'{multiline(c.summary)} <span class="sub">{esc(c.summary_type or "")}</span>'))
        if self.m.tagged:  # release 5.79, decision 367: once there's a glossary
            rows.append(("Tagged labels", self.tagged_row("capture", c.id)))
        if c.edited:
            kept = f' <span class="sub">{old_versions} earlier version{"s" if old_versions != 1 else ""} kept</span>' if old_versions else ""
            rows.append(("Edited", esc(f"{self.long(c.edited)} {c.edited[11:16]}") + kept))
        unfiled = ""
        if c.discarded:
            unfiled = self.discarded_box(c.discarded, c.discard_reason, "its tasks' logs, the Unfiled view and search. Its folder stays")
        if self.m.is_unfiled(c):
            unfiled = (box("<b>Unfiled.</b> Pick a task and File to task, or Make it a task, with the buttons above. Filing links it to the task "
                           "and sets the task in its capture.md; the folder stays where it is.") if self.hints
                       else f'<p>{chip("Unfiled", "st-ns")}</p>')
        content = items.unstore(content) if content else content  # each @ and # by its name (release 5.8)
        shown = self.file_words(markup.to_html(content)) if content and c.formatted else f'<span class="text">{multiline(content or "")}</span>'
        # The content text under a section's head, as the page's body, with no band (release 5.186).
        text = (section("Content text") + f'<p style="margin-top: 0px">{shown}</p>' if content
                else section("Content text") + '<p style="margin-top: 0px"><span class="sub">None</span></p>' if content == ""
                else box("This capture's capture.md couldn't be read, so its content text can't be shown.", "warn"))
        return f'<p class="crumbs">Capture {c.id}</p>{page_title(esc(c.title))}{unfiled}{fields_table(rows)}{text}'

    # ---- documents, people and labels ----
    def document_page(self, document_id: str) -> str:
        """A document's page: its facts, where its file is (saved, with where it came from, or linked), the tasks it's on
        and its versions."""
        m, d = self.m, self.m.documents[document_id]
        tasks = m.document_holders(document_id)
        copies = [f for f in m.copies if f.document == document_id]
        versions = [v for v in m.versions if v.document == document_id]
        text = {"ok": f"Extracted, {d.text_chars or 0:,} characters", "partial": f"Cut at {d.text_chars or 0:,} characters",
                "none": f"No text{': ' + d.text_note if d.text_note else ''}", "error": f"Couldn't be read{': ' + d.text_note if d.text_note else ''}"}
        if is_link(d.original):
            # A link (mods log round 1, M0001): only its address is kept, so it has no text, checks or saved file.
            rows = [("File description", esc(d.description) if d.description else none_text("None yet")), ("ID", d.id),
                    ("Link", f"<span>{esc(d.original)}</span>"), ("Text", esc(f"No text: {NO_TEXT}")),
                    ("Tasks", ", ".join(self.task_link(x, "tl") for x in tasks) or none_text("Not filed yet")), *self.tagged_rows("document", d.id)]
            return (f'<p class="crumbs">Link {d.id}</p>{page_title(esc(listed_name(d)))}{fields_table(rows)}'
                    '<p class="note">Open link hands it to your default browser, only when you click it (release 5.67). Copy link puts the address on the clipboard. DocRepo never fetches it.</p>'
                    + self.notes_about(document_id))
        if is_folder(d.original):
            # A folder (release 5.66, round 6's decision 318): kept by where it is, with no text, checks or saved file.
            rows = [("File description", esc(d.description) if d.description else none_text("None yet")), ("ID", d.id),
                    ("Folder", f"<span>{esc(d.original)}</span>"), ("Text", esc(f"No text: {FOLDER_TEXT}")),
                    ("Tasks", ", ".join(self.task_link(x, "tl") for x in tasks) or none_text("Not filed yet")), *self.tagged_rows("document", d.id)]
            return (f'<p class="crumbs">Folder {d.id}</p>{page_title(esc(d.name))}{fields_table(rows)}'
                    '<p class="note">Show in File Explorer opens the folder.</p>' + self.notes_about(document_id))
        # Release 5.145 (the save or link plan's decision 631): a saved file is a file of its own, and where it came from is
        # a fact; a linked file is read where it is.
        saved = [f for f in copies if not f.old]
        came = min((c.saved for c in m.captures.values() if document_id in c.document_ids), default="")
        day = f' <span class="sub">{esc(short(to_date(came[:10]), self.today))}</span>' if came else ""
        if saved:
            where = [("Saved file", "<br>".join(link(f"show:copy:{f.id}", f"Tasks\\{f.task}\\Files\\{f.name}", quiet="tl") for f in saved)),
                     ("Came from", (f"<span>{esc(d.original)}</span>" if d.original else f"An email, in {self.capture_link(d.capture)}"
                                    if d.capture else none_text()) + day)]
        elif d.original:
            where = [("Linked", f"Read where it is: <span>{esc(d.original)}</span>")]
        else:
            where = [("Email attachment", f"In the attachments folder of {self.capture_link(d.capture)}" if d.capture else none_text())]
        rows = [("File description", esc(d.description) if d.description else none_text("None yet")), ("ID", d.id), *where,
                ("Status", esc(d.status)), ("Text", esc(text.get(d.text_status or "", "Not read yet"))),
                ("Last checked", esc(d.checked[:16]) if d.checked else none_text("Not yet")),
                ("Versions", ", ".join(esc(self.long(v.at)) for v in versions) + f' <span class="sub">{len(versions)} change{"s" if len(versions) > 1 else ""} '
                             f'in the raw text log of its tasks</span>' if versions else none_text("No changes found yet")),
                ("Tasks", ", ".join(self.task_link(x, "tl") for x in tasks) or none_text("Not filed yet"))]
        if any(f.old for f in copies):
            rows.append(("Old versions", "<br>".join(link(f"show:copy:{f.id}", f"Tasks\\{f.task}\\Files\\_old versions\\{f.name}", quiet="tl")
                                                     for f in copies if f.old)))
        rows += self.tagged_rows("document", d.id)
        return f'<p class="crumbs">Document {d.id}</p>{page_title(esc(d.name))}{fields_table(rows)}{self.notes_about(document_id)}'

    #: How many lines of one link's notes a file's page shows, the link opening the rest.
    NOTE_LINES = 12

    def notes_about(self, document_id: str) -> str:
        """**Notes about this file** (release 5.324, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``,
        decision 1601): the notes that link to it, by day and task, newest first; each one's first line opens its place in
        the notes (``noteat:``). "" with none. One written on a version since replaced says which (1603)."""
        from docrepo import file_notes

        m = self.m
        groups = file_notes.notes_about(m, document_id)
        if not groups:
            return ""
        out = [section("Notes about this file")]
        for g in groups:
            day = esc(self.long(g.day.isoformat())) if g.day else "No day"
            out.append(f'<p style="margin: 10px 0px 2px 0px"><span class="sub">{day}</span> &nbsp;{self.task_link(g.task, "tl")}</p>')
            for n in g.notes:
                first, rest = n.lines[0].strip() if n.lines else n.words, n.lines[1:]
                shown = [link(f"noteat:{g.task}:{document_id}:{n.nth}", first or "The link", "Opens it in the notes")]
                for x in rest[:self.NOTE_LINES - 1]:
                    shown.append("&nbsp;" * (len(x) - len(x.lstrip())) + esc(x.strip()))
                if len(rest) >= self.NOTE_LINES:
                    more = len(rest) - self.NOTE_LINES + 1
                    shown.append(f'<span class="sub">and {more} more line{"s" if more != 1 else ""}</span>')
                was = file_notes.version_words(m, document_id, n)
                if was:
                    shown.append(f'<span class="sub">{esc(was[:1].upper() + was[1:])}</span>')
                out.append(f'<p style="margin: 0px 0px 6px 12px">{"<br>".join(shown)}</p>')
        return "".join(out)

    # ---- tagged labels (release 5.79, the tagged labels plan, decisions 367, 376 and 379) ----
    def tagged_chip(self, lb: tagged.Label, n: int = 0, item: str = "") -> str:
        """A tagged label as a small plate in the mono font, so it doesn't read as a task's label. It opens the label's
        page; ``item`` ("capture:C000123") adds × to remove it from that item. A suggested one, new from a pattern (release
        5.80, decision 374), is marked new, with the pattern's name on hover."""
        if lb.status == "suggested":
            tip = f"New: found by the {lb.pattern or ''} pattern, and not on the tag list yet"
            out = (f'<a href="tagged:{quote(lb.key, safe="")}" title="{esc(tip)}"><span class="tgn">&nbsp;{esc(lb.label)}&nbsp;</span></a>'
                   '<span class="tgw">&nbsp;new</span>')
        else:
            out = f'<a href="tagged:{quote(lb.key, safe="")}" title="{esc(lb.description or "A tagged label")}"><span class="tg">&nbsp;{esc(lb.label)}&nbsp;</span></a>'
        if n > 1:
            out += f'<span class="tq">&nbsp;{n}</span>'
        if item:
            what = "capture" if item.startswith("capture:") else "document"
            out += "&nbsp;" + link(f"taggedrm:{item}:{quote(lb.key, safe='')}", "×", f"Remove {lb.label} from this {what}. It stays removed.", "tq")
        return out

    def tagged_row(self, kind: str, item_id: str) -> str:
        """A capture's or document's tagged labels, each with × (decision 376), then Add, and any removed by the owner."""
        tg = self.m.tagged
        chips = [self.tagged_chip(lb, m.n if m else 0, f"{kind}:{item_id}") for lb, m in tg.item(kind, item_id)]
        add = link(f"taggedadd:{kind}:{item_id}", "Add", "Add a tagged label by hand, from the tag list", "tq")
        removed = tg.removed(kind, item_id)
        back = ('<br><span class="sub">Removed by you: ' + ", ".join(
            link(f"taggedback:{kind}:{item_id}:{quote(lb.key, safe='')}", lb.label, "Add it back") for lb in removed) + "</span>") if removed else ""
        return ("&nbsp;&nbsp;".join(chips) if chips else none_text("None found")) + f" &nbsp;{add}{back}"

    def tagged_rows(self, kind: str, item_id: str) -> list[tuple[str, str]]:
        """The Tagged labels row for an item, when there's a glossary; else none."""
        return [("Tagged labels", self.tagged_row(kind, item_id))] if self.m.tagged else []

    def _use_text(self, u: tagged.Use) -> str:
        if u.kind == "task":
            return tagged.task_text(self.m.task(u.id), self.m)
        if u.kind == "page":
            return tagged.page_text(self.m.pages.get(u.id, ""))
        if self.conn is None:
            return ""
        row = self.conn.execute("SELECT body FROM search_text WHERE kind = ? AND id = ?", (u.kind, u.id)).fetchone()
        return tagged.text_of_body(u.kind, row["body"]) if row else ""

    def _use_snippet(self, u: tagged.Use, lb: tagged.Label) -> str:
        """The words around the first mention, with the mention in bold."""
        text = self._use_text(u)
        hit = next((h for h in self.m.tagged.finder().find(text) if h.label == lb.id), None)
        if hit is None:
            return '<span class="sub">Added by you</span>' if u.how == "hand" else ""
        a, b = max(0, hit.start - 60), min(len(text), hit.end + 80)

        def one(part: str) -> str:
            return esc(" ".join(part.split()))

        return (f'<span class="sub">{"…" if a else ""}{one(text[a:hit.start])} </span><b>{one(text[hit.start:hit.end])}</b>'
                f'<span class="sub"> {one(text[hit.end:b])}{"…" if b < len(text) else ""}</span>')

    def _use_line(self, u: tagged.Use) -> tuple[str, str, list[str]]:
        """A use's link and grey words, its date to sort by, and the tasks it belongs to."""
        m = self.m
        if u.kind == "capture":
            c = m.captures[u.id]
            kind = "Email" if c.source == "email" else "Capture"
            return (f'{self.capture_link(c.id, c.title, "tl")} <span class="sub">{c.id} · {kind} · {esc(self.day(c.saved))}</span>', c.saved,
                    m.capture_tasks(c))
        if u.kind == "document":
            d = m.documents[u.id]
            when = min((c.saved for c in m.captures.values() if u.id in c.document_ids), default="")
            # A link by the name it's listed by (release 5.270, decision 1322).
            return f'{link(f"doc:{d.id}", listed_name(d), quiet="tl")} <span class="sub">{d.id} · Document</span>', when, m.document_holders(d.id)
        t = m.task(u.id)
        if u.kind == "page":
            return f'{link(f"task:{t.id}", f"Notes of {t.title}", quiet="tl")} <span class="sub">{t.id} · its notes page</span>', "", [t.id]
        return f'{self.task_link(t.id, "tl")} <span class="sub">{t.id} · the task&#8217;s own fields</span>', t.created or "", [t.id]

    #: The most glossary rows a tagged label's page shows for it (release 5.171): a tag in more than this many is rare.
    GLOSSARY_ROWS = 5

    def _glossary_rows(self, key: str, description: str = "") -> list[tuple[str, str]]:
        """A tagged label's rows in the glossaries with a tag column (release 5.171, the glossaries plan's decision 805):
        for each, the glossary's name and the row's other columns, "Line: Line 2 · Service: Reactor feed"."""
        if self.conn is None:
            return []
        from docrepo import glossaries

        try:
            found = glossaries.rows_for_tag(self.conn, key)
        except sqlite3.Error:
            return []
        out = []
        for tr in found[:self.GLOSSARY_ROWS]:
            g = tr.glossary
            cells = [f'<span class="sub">{esc(c)}:</span> {esc(tr.cells[i])}' for i, c in enumerate(g.columns)
                     if i != g.tag_column and i < len(tr.cells) and tr.cells[i] and tr.cells[i] != description]  # not the label's own description again
            out.append((f"In {esc(g.name)}", " · ".join(cells) or none_text("Nothing else in its row")))
        if len(found) > self.GLOSSARY_ROWS:
            out.append(("", none_text(f"And {len(found) - self.GLOSSARY_ROWS} more rows in the glossaries")))
        return out

    def tagged_page(self, key: str) -> str:
        """A tagged label's page (decision 379): its description and aliases, how it's found, how it's written, and every
        item that mentions it, newest first, under each top-level task, with the words around it."""
        m, lb = self.m, self.m.tagged.by_key[key]
        uses = tagged.uses_of(m, lb)
        written: dict[str, int] = {}
        for u in uses:
            for w, n in u.written.items():
                written[w] = written.get(w, 0) + n
        source = f" from {esc(lb.source)}" if lb.source else ""
        suggested = lb.status == "suggested"
        came = {"import": f"Imported{source}", "hand": "Added by hand",
                "pattern": f"Found by the {esc(lb.pattern or '')} pattern" + ("" if suggested else ", then added to the tag list")}.get(lb.came, "")
        found = (f"New: found by the <b>{esc(lb.pattern or '')}</b> pattern, spelled as its mask is, and not on the tag list"
                 if suggested else "On the tag list: " + (f"however its parts are joined ({esc(', '.join(tagged.spellings(lb.label)))})"
                                                          if len(tagged.spellings(lb.label)) > 1 else "as it's written")
                 + (", and by its aliases" if lb.aliases else ""))
        rows = [*([] if suggested else [("Description", esc(lb.description) or none_text("None")),
                                        *self._glossary_rows(key, lb.description),
                                        ("Aliases", esc("; ".join(lb.aliases)) or none_text("None"))]),
                ("How it's found", found),
                ("Written as", ", ".join(f'<span class="tg">&nbsp;{esc(w)}&nbsp;</span> <span class="tq">{n}</span>'
                                          for w, n in sorted(written.items(), key=lambda x: -x[1])) or none_text("Not found anywhere yet")),
                ("Mentioned in", f"{len(uses)} item{'s' if len(uses) != 1 else ''}"),
                ("Added", f"{esc(self.long(lb.added))} · {came}" if lb.added else came)]
        groups: dict[str | None, list[tuple[str, str]]] = {}
        for u in uses:
            line, when, tasks = self._use_line(u)
            tops = list(dict.fromkeys(m.chains_of(x)[0][0] for x in tasks if x in m.tasks)) or [None]
            entry = (when, f'<p class="line">{line}<br>{self._use_snippet(u, lb)}</p>')
            for top in tops:
                groups.setdefault(top, []).append(entry)
        order = sorted(groups, key=lambda g: (g is None, -len(groups[g]), m.task(g).title if g else ""))
        body = "".join(f'<p class="sec">{self.task_link(g, "tl") if g else "Not filed yet"} <span class="sub">{len(groups[g])}</span></p>'
                       + "".join(e for _, e in sorted(groups[g], key=lambda x: x[0], reverse=True)) for g in order)
        crumbs = "Tagged label" if lb.status == "glossary" else "Tagged label · suggested"
        what = ('<p class="note">Suggested (decision 374): it&#8217;s on what mentions it already, marked new. <b>Add to the tag list</b> '
                'makes it an ordinary tagged label, with a description. <b>Same as…</b> makes it an alias of another label and moves '
                'its mentions there. <b>Not a tag</b> removes it everywhere and puts it on Never a tag, so no pattern suggests it '
                'again.</p>') if suggested else ""
        plate = f'<span class="tgn">&nbsp;{esc(lb.label)}&nbsp;</span><span class="tgw">&nbsp;new</span>' if suggested else \
            f'<span class="tg">&nbsp;{esc(lb.label)}&nbsp;</span>'
        return (f'<p class="crumbs">{crumbs}</p>{page_title(plate)}{fields_table(rows)}{what}'
                + (body if uses else '<p class="note">Nothing mentions it yet.</p>'))

    def scheduled(self, person_id: str) -> tuple[float, float]:
        """A person's scheduled hours this week and next."""
        if self.conn is None:
            return 0.0, 0.0
        weeks = [monday_of(self.today), monday_of(self.today) + timedelta(weeks=1)]
        cells = capacity.week_cells(self.conn, weeks)
        return capacity.week_total(cells, person_id, weeks[0]), capacity.week_total(cells, person_id, weeks[1])

    def person_page(self, person_id: str) -> str:
        """A person's page: their open tasks as lead and assignee, their hours this week and next, and their agenda."""
        m, p = self.m, self.m.people[person_id]
        leads = [t.id for t in m.tasks.values() if is_work(t) and person_id in t.leads]
        assigned = [t.id for t in m.tasks.values() if is_work(t) and person_id in t.assignees]
        this_week, next_week = self.scheduled(person_id)
        chips = (" " + chip("me", "st-ip") if person_id == self.me else "") + (" " + chip("retired", "st-cl") if p.status == "retired" else "")
        rows = [("Aliases", esc(", ".join(p.aliases)) or none_text()),
                # Release 5.9 (mods log round 2, M0031, M0033, M0038): DocRepo only keeps the address; Copy email copies it.
                ("Email", esc(p.email) if p.email else none_text("None")), ("Group", esc(p.group) if p.group else none_text("None")),
                ("Role", esc(p.role) if p.role else none_text("None")),
                ("Hours a week", num(p.hours) if p.hours is not None else none_text("Not set")),
                ("Status", esc(p.status)), ("Scheduled", f"{this_week:.1f} h this week, {next_week:.1f} h next week"),
                ("Leads", ", ".join(self.task_link(x, "tl") for x in leads) or "None"),
                ("Assigned", ", ".join(self.task_link(x, "tl") for x in assigned) or "None")]
        added = f'<p class="note">{esc(p.added_note)}</p>' if p.added_note else ""
        tags = f'<p class="tags">{chips.strip()}</p>' if chips else ""  # under the name, at the chips' own size
        summary = link(f"summary:person:{p.id}", "Quick summary", "Their agenda, the tasks you share and what's changed (release 5.131)", "cmd")
        return f'<p class="crumbs">Person {p.id} &nbsp;{summary}</p>{page_title(esc(p.name))}{tags}{added}{fields_table(rows)}{self.agenda_block(person_id)}'

    def label_page(self, name: str) -> str:
        """A label's page: its tasks, or its sublabels' tasks under each sublabel."""
        label = next(lb for lb in self.m.labels if lb.name == name)
        subs = self.m.sublabels(name, active=False)
        # Nested labels (release 5.9, M0051): a parent label lists its sublabels' tasks, under each sublabel.
        if subs:
            rows = [("Keywords", esc(", ".join(label.keywords)) or none_text()), ("Status", esc(label.status)),
                    ("Labels under it", ", ".join(link(label_href(s), s, quiet="tl") for s in subs))]
            for s in subs:
                tasks = label_tasks(self.m, s)
                rows.append((s, "<br>".join(self.task_link(t, "tl") + (' <span class="sub">inherited</span>' if inh else "") for t, inh in tasks) or none_text()))
            return (f'<p class="crumbs">Label &nbsp;{self.summary_link(name)}</p>{page_title(esc(label.name))}{fields_table(rows)}'
                    '<p class="note">A label with labels under it is a heading: tasks get one of its labels, not it.</p>')
        tasks = label_tasks(self.m, name)
        parent = self.m.parent_label(name)
        rows = [*([("Under", link(label_href(parent), parent, quiet="tl"))] if parent else []),
                ("Keywords", esc(", ".join(label.keywords)) or none_text()), ("Status", esc(label.status)),
                ("Tasks", "<br>".join(self.task_link(t, "tl") + (' <span class="sub">inherited</span>' if inh else "") for t, inh in tasks) or none_text())]
        return (f'<p class="crumbs">{"Label › " + esc(parent) if parent else "Label"} &nbsp;{self.summary_link(name)}</p>'
                f'{page_title(esc(label.name))}{fields_table(rows)}')

    def summary_link(self, label_name: str) -> str:
        """A label's Quick summary (release 5.131): where its open tasks stand, what needs attention and what's changed."""
        return link("summary:label:" + quote(label_name, safe=""), "Quick summary", "Where its open tasks stand, what needs attention, what's changed", "cmd")

    # ---- capacity ----
    def capacity_detail(self, rows: list[CapacityRow], weeks: list[date], cell: tuple[str, int] | None, unestimated: list[str],
                        unscheduled: list[str]) -> str:
        """Under the capacity grid: the tasks in the picked cell, then the tasks the calendar can't place."""
        if cell:
            person, i = cell
            row = next(r for r in rows if r.person == person)
            c = row.cells[i]
            lines = [f"{self.task_link(t)} <span class=sub>{h:.1f} h</span>" for t, h in c.tasks] or ['<span class="sub">No scheduled hours.</span>']
            out = box(f"<b>{esc(row.name)}, week of {esc(long_date(weeks[i], self.today))}</b><br>" + "<br>".join(lines))
        else:
            out = '<p class="note">Click a cell to see which tasks fill it.</p>' if self.hints else ""
        links = lambda ids: ", ".join(self.task_link(x) for x in ids) or "None"  # noqa: E731
        return (out + f'<p class="note"><b>Unestimated</b> (people, no hours): {links(unestimated)}</p>'
                f'<p class="note"><b>Unscheduled</b> (hours, no dates): {links(unscheduled)}</p>')
