"""The capture window: the hotkey window where everything enters DocRepo.

Top to bottom, in two parts since release 5.337 (the design workspace's docs/mods/capture-two-parts-plan.md, decisions 1666
to 1689). The item part: the item box, which says the home, the item the capture goes on, Today and Agenda. The info part: the
update line with State at its end (``docrepo.ui.update_row``), then the notes, with the entries they make beside them. Under
them the files, Copy prompt and the summary, and the fields of a home to make or of an update. The capture types aren't
chosen: ``types`` works them out from the home and what's filled in. A "?" button opens the mods log. Esc closes the window,
and anything unsaved goes to Drafts; Ctrl+Enter saves; Alt+P parses; Alt+T goes to the item box, Alt+U to the update line and
Alt+N to the notes, Alt+A to the agenda picker and Alt+D to Today; F11 expands the notes; F1 lists the keys (mods log round 2,
M0036, M0037, M0042, M0046).

Release 5.8 (M0048 phase 2, M0049, M0052): the content text's operators make items, with a card for each beside it
(``docrepo.items``, ``items_panel``), and Meeting notes (Alt+M) takes a meeting's notes, with its agenda beside them.
The draft saves itself every 30 seconds to the data root.

Release 5.77 (round 7's item 94, decisions 333 to 338): every open starts empty. Closing the window with something unsaved
files it in Drafts, a folder for each in ``System\\Drafts`` (``docrepo.drafts``), and the footer's Drafts button opens one
again (``docrepo.ui.drafts``). After a crash or a restart, the capture is in Drafts.

Release 5.253 (the design workspace's ``docs/mods/group-c-2026-12-03-plan.md``, decisions 1155 to 1161): up to four
capture windows, kept by ``docrepo.ui.capture_host.CaptureHost`` (``host``), which picks the one a command takes; a
command for a window holding words opens another beside it, and only at four files the last-used one in Drafts.

Ported from the browse tool mockup's ``capture.js``; SPEC section 7 describes it.
"""
from __future__ import annotations

import json
import sqlite3
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QCursor,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QKeySequence,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from docrepo import captures, conversations, current, diagnose, drafts, edits, email_drop, items, key_dates, kinds, markup, meeting_topics, meetings, msg, notes_page, outlook, tasks, timeline, topics, usage_count
from docrepo.dates import long_date, workday_numbers
from docrepo.duplicates import REPLACE, USE
from docrepo.db import RECURRENCES
from docrepo.extract import extract_text, to_unc
from docrepo.layer0 import Part, size_text
from docrepo.markup import esc
from docrepo.file_rows import type_colour, type_icon
from docrepo.links import (folder_name, folder_original, is_folder, is_link, keeps_no_text, link_lines, link_name, link_of_line, link_type, read_address,
                           short_name)
from docrepo.overview import file_type
from docrepo.text import typed_path
from docrepo.model import TODAY, Model, Task
from docrepo.parse import Found, Known, Who, as_plant_event, parse_capture
from docrepo.prompts import capture_blocks, load_summary_types, prompt_text
from docrepo.meeting_place import place_named
from docrepo.save import (
    UNDONE,
    CaptureDraft,
    check_form,
    Attachment,
    EmailItem,
    FileRow,
    NewTaskFields,
    SaveError,
    can_undo,
    default_description,
    email_layer0_line,
    email_rows,
    DISCUSSION,
    held_day,
    follow_up_home,
    follow_up_place,
    item_names,
    meeting_agenda,
    meeting_case,
    meeting_name,
    held_text,
    msg_name,
    goes_with,
    save_capture,
    split_parts,
    title_from,
)
from docrepo.schedule import is_open, length_of, start_of, week_of
from docrepo.sort_apply import _inert
from docrepo.tasks import KeyDateRow, hours_values, stated
from docrepo.ui import block_indent, capture_facts, capture_file_links, confirm, item_bubble, notes_look, selection_bar, text_links, text_pictures, tile_edit, tokens
from docrepo.ui.tokens import C
from docrepo.ui.context import AppContext
from docrepo.ui import drafts as draft_ui
from docrepo.ui import link_filter
from docrepo.ui import capture_waiting
from docrepo.ui import reminder_note
from docrepo.ui import file_versions
from docrepo.ui import meeting_place
from docrepo.ui import meeting_start
from docrepo.ui import meeting_pick
from docrepo.ui import calendar_scope
from docrepo.ui.drop_target import DropOverlay, DropRead
from docrepo.ui.icons import icon, icon_size, set_fold
from docrepo.ui.items_panel import ASKED_AT_SAVE, AgendaPanel, ItemCards, OperatorHighlighter, RefPopup, _drop, task_colour, where_text
from docrepo.ui.keymap import KeyMapDialog
from docrepo.ui.drop_target import MAX_DROP, too_big
from docrepo.ui.save_link import SAVE, UNFOUND_SWITCH_TIP, SaveLinkSwitch, SaveLinkZones, zone_at
from docrepo.ui.explorer import show_in_explorer
from docrepo.ui.front import bring_to_front
from docrepo.ui.look import LOOK, Help, KeyBadge, KeyTips, set_hints, tip
from docrepo.ui.meeting_tabs import MeetingTabs
from docrepo.ui.problems import Problems, ProblemsLine
from docrepo.ui.mods_panel import ModsPanel
from docrepo.ui.palette import GLOSSARY_LOOKUP, RECENT_CAPTURES, Command, CommandPalette, summary_commands
from docrepo.ui.rich_edit import KEYS as FORMAT_KEYS, FormatBar, RichEdit
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress
from docrepo.ui.task_forms import BAD_DURATION, HoursRow, days_valid, typed_days
from docrepo.ui.task_box import TaskBox
from docrepo.ui.task_list import projects_first, subtask_options, task_mark
from docrepo.ui.task_picker import TaskPicker, path_text
from docrepo.ui.update_row import NONE, THERE, TO_MAKE, UpdateRow
from docrepo.ui.widgets import (
    Chip,
    ChipPicker,
    DateField,
    HoursField,
    InfoButton,
    Option,
    field,
    label_options,
    people_options,
    set_filled,
)

log = logging.getLogger(__name__)

#: A line of the content text that is a file path adds that file; deleting the line removes it. A link on a line of its
#: own does the same (``links.LINK_LINE``).
PATH_LINE = re.compile(r"^(?:\\\\[^\\\s][^\\]*\\.+|[A-Za-z]:\\.+)\.[A-Za-z0-9]{1,5}$")
#: A name that ends in a file's type, as ``PATH_LINE`` reads one: a path that can't be reached is a file with one, else a
#: folder (release 5.214, decision 923).
_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")
#: A path DocRepo couldn't reach when it was added (release 5.214, the design workspace's
#: docs/mods/paths-glossaries-meetings-plan.md, decisions 923 and 924): its row's grey note, and its tooltip after the path.
UNFOUND_NOTE = "Not found now: kept as a link to this path"
UNFOUND_TIP = "DocRepo couldn't reach it when it was added, so its text isn't read: Open works once it can be reached"
#: A link's empty description box (release 5.270, the design workspace's docs/mods/file-navigation-plan.md, decision 1324):
#: the owner's words name a link when its address doesn't, and the row's name shows what it will be listed by.
LINK_WORDS = "Your words for it: they name it when its address doesn't"
#: A file dropped on the content text (release 5.255, decision 1108): its row says its line is in the text too.
PLACED_NOTE = "Also in the text, where it was dropped."
#: The row of a picture marked up in the text keeps the picture as it was (release 5.256, the notes plan's release H).
ORIGINAL_NOTE = "As it was before it was marked up: kept with the capture, on its notes page."


def existing_file(path: str) -> str | None:
    """``path`` if it's a file, else the same path with its no-break spaces as spaces when that is one (a path copied
    from an email or a chat can have them), else None (release 5.26.1)."""
    for candidate in dict.fromkeys((path, path.replace(" ", " "))):
        try:
            if Path(candidate).is_file():
                return candidate
        except OSError:
            continue
    return None


def unfound_words(names: list[str]) -> str:
    """What the pinned window says of paths kept though DocRepo couldn't reach them (release 5.214, decision 924)."""
    if len(names) == 1:
        return f"{names[0]} can't be reached now: kept as a link to where it is."
    return f"{and_list(names)} can't be reached now: kept as links to where they are."


WIDTH = 940
#: Below this width, what Parse and populate found goes under the content text instead of beside it.
NARROW = 700
#: How often the capture keeps itself as a draft (release 5.8), in its folder in System\Drafts since release 5.77.
DRAFT_EVERY_MS = 30_000
DRAFT_NOTE = "The draft saves itself every 30 seconds."
#: How long after the last key the content text is read again. Longer than the gap between keys at an easy pace, about
#: 300 ms, so that it isn't read in the middle of a word (release 5.52).
ITEMS_WAIT_MS = 500
#: The content text's placeholder: what to type, while the box is empty (decision 7).
#: The text's placeholder, in a note and in meeting notes alike (release 5.282, decision 1315, board A): the operators' help is
#: the content text's ⓘ, F1 and the ** list.
CONTENT_PLACEHOLDER = "Notes: type or paste. @, # and ** make entries."  # release 5.337, decision 1679
MEETING_PLACEHOLDER = CONTENT_PLACEHOLDER
#: Parse's tooltip, and what Alt+P says, while the home is an item to make (release 5.337, decision 1682).
PARSE_OFF = "Parse and populate is off for an item to make: set its fields on the item (Ctrl+Tab in the item box)."
#: Words in the update line whose item was taken off: what Save says, and the Save line before it (release 5.337).
LINE_ASTRAY = "The update needs an item: pick or make one above, or clear the update line."
#: Meeting notes turned on with words in the update line: a meeting's save is a note's.
LINE_TO_NOTES = "The update line's words are now the notes' first line."
#: The new task's title (release 5.282, decision 1315): a line of the notes' type with no box, the notes' size plus 3.5.
TITLE_PLACEHOLDER = "Name the new task"
TITLE_POINTS = 3.5
#: The items' and the agenda's column, beside the content text.
SIDE_WIDTH = 300
#: The top line's Agenda: narrow while it's empty and hasn't the keyboard, as wide as before (220) once it has either
#: (release 5.268, ``ChipPicker.fit_widths``): its "Agenda" hint shows whole, and the item box has the room.
AGENDA_NARROW = 132
AGENDA_WIDE = 220
#: Under this window width the top line is tight (release 5.337): Today is its icon alone and the agenda box narrower, so the
#: item box, never under ``BOX_LEAST``, still shows words.
TIGHT = 640
AGENDA_TIGHT = (92, 132)
BOX_LEAST = 150
#: The content text's least height, in lines of its font (release 5.268, decision 1306): the window opens small, with
#: room for this many, and grows as the text does, up to most of the screen.
TEXT_LINES = 6
#: The placeholder in the found list, before Parse and populate runs (shown with Show hints).
#: More fields than this filled by Parse and populate, and each shows only its dot.
MOST_FILLED = 2
FOUND_EMPTY = ("<span style='color:{text2}'>Alt+P reads the content text and fills the fields. What it finds is listed here, beside "
               "the text, so you can check it without scrolling.</span>")


def and_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


@dataclass
class FileEntry:
    """A file or email added to the capture, with its row of widgets. An email's own row has a description of its own,
    kept with the email (round 7's item 93, release 5.74); its parts (email layer 0) are rows of their own, each with Keep."""

    row: FileRow
    src: str  # dropped, picked, pasted, added (Add link…), outlook (an email) or email (one of its parts)
    line: str | None = None  # for a pasted path or link, the line in the content text it came from
    doc: str | None = None  # an already tracked document this file reuses
    widget: QWidget | None = None
    desc: QLineEdit | None = None
    switch: SaveLinkSwitch | None = None  # Saved · Linked (release 5.145, decision 630), in Save a copy's old place
    extract: QCheckBox | None = None
    keep: QCheckBox | None = None  # an email's part: whether it's kept
    layer0: QLabel | None = None  # an email's row: what email layer 0 kept and left out
    note: QLabel | None = None  # the line beside its name (_file_note); an email's names its .msg file
    goes: QToolButton | None = None  # in a note split by # task, which capture it goes with (release 5.32)
    what: str = ""  # the description's question, the start of its placeholder
    email_desc: QLineEdit | None = None  # an email's row: what it's about (round 7's decision 331)
    name: QLabel | None = None  # its name; a link's is the name it will be listed by (release 5.270, decision 1324)


def read_drop(mime, links: bool = False) -> tuple[str, list[str]]:
    """What a drop holds: ("files", paths) for files that have a place on disk; ("outlook", []) for an email dragged
    from Outlook; ("virtual", []) for files only another program holds, such as one inside a zip folder; with ``links``,
    ("links", addresses) for web links dragged from a browser or an email (mods log round 3, M0053); ("", []) for
    anything else (text, which the content text box takes as text).

    Files come first: File Explorer's drags carry the same "virtual file" format as Outlook's (FileGroupDescriptorW)
    next to the files, so only Outlook's own formats mean an email. A browser's drag of a link carries it too, for the
    shortcut a drop on the desktop makes (release 5.204): one with a web address is a link, never a virtual file.
    """
    paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
    if paths:
        return "files", paths
    formats = mime.formats()
    if outlook.is_outlook_drop(formats):
        return "outlook", []
    browser = any(u.scheme().lower() in ("http", "https") for u in mime.urls() if not u.isLocalFile())
    if any("FileGroupDescriptor" in f for f in formats) and not browser:
        return "virtual", []
    # Exactly as dragged (release 5.66): toString() turns SharePoint's %20 back into a space, which no link may have.
    # Any address that isn't a file comes through, so one DocRepo doesn't keep (mailto:) says why rather than vanishing.
    web = [u.toString(QUrl.ComponentFormattingOption.FullyEncoded) for u in mime.urls() if not u.isLocalFile() and u.scheme()] if links else []
    if web:
        return "links", web
    return "", []


#: A browser's own format for a dragged link: its address, then its title on the next line (Qt names it so on Windows).
_MOZ_URL = ("text/x-moz-url", 'application/x-qt-windows-mime;value="text/x-moz-url"')


def link_labels(mime) -> dict[str, str]:
    """The words each dragged link comes with (release 5.204, decision 908), by its address as ``links.read_address``
    reads it: the title a browser gives it (``text/x-moz-url``, which Edge and Chrome put on every link they drag), else
    the words the drag's HTML shows it with. Nothing for a link dragged with no words but its address."""
    from docrepo import paste

    out: dict[str, str] = {}

    def put(address: str, words: str) -> None:
        a = read_address(address)
        name = short_name(words)
        if a.kind == "link" and name and name != a.value and not out.get(a.value):
            out[a.value] = name

    for fmt in (f for f in mime.formats() if f in _MOZ_URL):
        raw = bytes(mime.data(fmt))
        text = raw.decode("utf-16-le", errors="replace") if b"\x00" in raw else raw.decode("utf-8", errors="replace")
        lines = text.replace("\x00", "").replace("\r", "").split("\n")
        for address, title in zip(lines[0::2], lines[1::2], strict=False):
            put(address.strip(), title)
    if mime.hasHtml():
        for address, words in paste.link_words(mime.html()).items():
            put(address, words)
    return out


def note_drag(stage: str, mime, links: bool = False) -> str:
    """read_drop's answer, after noting the drag for the troubleshooting report: its formats' names and how many
    URLs it carried, never their paths or contents."""
    kind, _paths = read_drop(mime, links)
    urls = mime.urls()
    diagnose.note_drag(stage, list(mime.formats()), len(urls), sum(1 for u in urls if u.isLocalFile()), kind)
    return kind


def _accept_copy(event) -> None:
    """Take a drop as a copy, never a move: the original stays where it is."""
    event.setDropAction(Qt.DropAction.CopyAction)
    event.accept()


def is_command(options: Mapping[str, Any]) -> bool:
    """Whether an open of the capture window (``show_capture``'s keywords) is a command, which starts a capture afresh
    (decision 334): one for a task, a meeting, some text, a title or Make it a task, and not ``keep``. The main hotkey, a
    type's hotkey and ``keep`` leave what's there as it is. A command takes another window, up to four, when the one it
    would have taken holds words (release 5.253, decision 1156: ``capture_host.CaptureHost.open``)."""
    return not options.get("keep") and bool(options.get("task") or options.get("from_capture") or options.get("meeting")
                                            or options.get("content") is not None or options.get("title") is not None)


class ContentEdit(RichEdit):
    """The content text box, with formatting and lists (mods log round 2, M0045). Files and Outlook emails can be dropped
    on it; ``dropped`` sends read_drop's answer, with the zone a drop of files lands in (release 5.145): files from File
    Explorer put up the window's two zones, which take the drop, so one reaching the box itself goes by the half of the
    window it's in, as the zones would (``zone_of``, given the point on the screen). With links, the words each came with
    (``link_labels``, release 5.204), or None."""

    dropped = Signal(str, list, str, object)
    zone_of: Callable[[QPoint], str] | None = None
    #: Whether a web link dropped on it is added as a link, as the pinned window's box does, rather than typed in.
    take_links = False
    #: Headings that fold, while the note is taken (release 5.28, mods log round 4).
    takes_headings = True
    folds_here = True
    #: Ctrl+T makes the line a tile to make, its task made at Save as an item (release 5.245, the design workspace's
    #: ``docs/mods/notes-tasks-plan.md``, decisions 1083 to 1086).
    takes_tiles = True

    #: Called with read_drop's answer when a drag comes in (release 5.33): an email or a file with no path on disk puts
    #: up the window's DropOverlay, for DocRepo's own drop target; files from File Explorer, its two zones (release 5.145).
    drag_entered: Callable[[str, list[str]], None] | None = None
    #: Shift+Tab on a plain line goes back to the field before (release 5.268, decision 1303), as the capture window's Tab
    #: order has it; the pinned window's box keeps Qt's own.
    backtab_leaves = False
    #: Where Shift+Tab goes from here (release 5.337, decision 1681), when it isn't the field before in the Tab order: a
    #: function giving the field, or None.
    back_to: Callable[[], QWidget | None] | None = None

    #: The most room the window has for it (release 5.282), set by the capture window's ``_fit`` once its words are more
    #: than the window can show, so the text scrolls itself and keeps its caret in view; None while they fit.
    most: int | None = None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Its size follows its words (release 5.268, decision 1306): the layout asks again whenever the text's height changes.
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self.updateGeometry())

    def least_height(self) -> int:
        """Room for ``TEXT_LINES`` lines of its font, with its margins: its height when the window opens. A line is the notes'
        line since release 5.282 (decision 1312), 1.45 times the type."""
        frame = 2 * self.frameWidth() + self.contentsMargins().top() + self.contentsMargins().bottom()
        line = max(self.fontMetrics().lineSpacing(), notes_look.line_height(self.font()))
        return int(line * TEXT_LINES + 2 * self.document().documentMargin()) + frame

    def words_height(self) -> int:
        """As tall as its words (release 5.268, decision 1306), and at least ``TEXT_LINES`` lines."""
        frame = 2 * self.frameWidth() + self.contentsMargins().top() + self.contentsMargins().bottom()
        return max(self.least_height(), int(self.document().size().height()) + frame)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        """As tall as its words (``words_height``), the window's ``_fit`` following it, so the window grows and shrinks with
        the text, keeping its top; then the text scrolls, held to ``most``."""
        h = self.words_height()
        if self.most is not None:
            h = min(h, max(self.least_height(), self.most))
        return QSize(super().sizeHint().width(), h)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt's name
        if kind := note_drag("enter", event.mimeData(), self.take_links):
            _accept_copy(event)
            if self.drag_entered:
                self.drag_entered(kind, read_drop(event.mimeData(), self.take_links)[1])
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if read_drop(event.mimeData(), self.take_links)[0]:
            _accept_copy(event)
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        note_drag("drop", event.mimeData(), self.take_links)
        kind, paths = read_drop(event.mimeData(), self.take_links)
        if kind:
            _accept_copy(event)
            # The cursor goes where it was dropped: in a note split by # task, the file goes with that section (release 5.32).
            point = event.position().toPoint()
            self.setTextCursor(self.cursorForPosition(point))
            zone = self.zone_of(self.mapToGlobal(point)) if kind == "files" and self.zone_of else ""
            self.dropped.emit(kind, paths, zone, link_labels(event.mimeData()) if kind == "links" else None)
        else:
            super().dropEvent(event)

    #: The @ and # list's keys (release 5.8): given a key, True when the open list used it.
    list_keys: Callable[[int], bool] | None = None
    #: Given (the box, the address, its name) when a paste is one link and nothing else, as Copy link puts one on the
    #: clipboard; True when it was taken (release 5.66, round 6's decision 319).
    link_pasted: Callable[["ContentEdit", str, str], bool] | None = None

    def insertFromMimeData(self, source) -> None:  # noqa: N802 - Qt's name
        from docrepo import paste

        lone = paste.lone_link(source.html()) if source.hasHtml() else None
        if lone and self.link_pasted is not None and self.link_pasted(self, *lone):
            return
        super().insertFromMimeData(source)

    # ---- a picture of the text into the markup window (release 5.256, the design workspace's notes plan, release H,
    # step 5: decision 1110) ----
    #: Given (the box, a picture's name, where its character is, whether from the original): its window opens the markup
    #: window on it. None in a box whose pictures aren't marked up.
    marks_picture: Callable[["ContentEdit", str, int | None, bool], None] | None = None
    #: Given a picture's name, the picture it was first made from when it's a marked-up copy, else None.
    original_of: Callable[[str], str | None] | None = None

    def picture_hit(self, pos: QPoint) -> tuple[str, int] | None:
        """The picture of the text under ``pos`` (on the box's viewport): (its name, where its character is), or None. A
        file's line isn't one."""
        from docrepo.ui.picture_marks import picture_named_at

        at = self.cursorForPosition(pos).position()
        for p in (at, at - 1):
            name = picture_named_at(self, p)
            if not name:
                continue
            c = QTextCursor(self.document())
            c.setPosition(p)
            left = self.cursorRect(c)
            c.setPosition(p + 1)
            right = self.cursorRect(c)
            if QRect(QPoint(left.left(), left.top()), QPoint(right.left(), left.bottom())).contains(pos):
                return name, p
        return None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """A double-click on a picture in the text opens it in the markup window (decision 1110)."""
        if (event.button() == Qt.MouseButton.LeftButton and not self.isReadOnly() and self.marks_picture is not None
                and (hit := self.picture_hit(event.position().toPoint()))):
            event.accept()
            self.marks_picture(self, hit[0], hit[1], False)
            return
        super().mouseDoubleClickEvent(event)

    def createStandardContextMenu(self, position=None):  # noqa: N802 - Qt's name
        """The usual menu; on a picture of the text, Mark up… first, and Start again from the original on a marked-up copy
        (decision 1110, as on a notes page)."""
        menu = super().createStandardContextMenu(position)
        hit = self.picture_hit(position) if position is not None and self.marks_picture is not None and not self.isReadOnly() else None
        if hit is None:
            return menu
        name, at = hit
        first = menu.actions()[0] if menu.actions() else None
        mark = QAction("Mark up…\tDouble-click", menu)
        mark.triggered.connect(lambda _=False: self.marks_picture(self, name, at, False))
        ours = [mark]
        if self.original_of is not None and self.original_of(name):
            again = QAction("Start again from the original", menu)
            again.triggered.connect(lambda _=False: self.marks_picture(self, name, at, True))
            ours.append(again)
        for action in ours:
            menu.insertAction(first, action)
        if first is not None:
            menu.insertSeparator(first)
        return menu

    #: Called when the box loses the keyboard, to close that list.
    left: Callable[[], None] | None = None

    # A tile's bubbles (release 5.248, the notes tasks plan's decision 1088): the capture window's names and day, from the
    # window the box is in (the capture window, or the pinned window, which shows its text).
    def _capture(self):
        w = self.window()
        return getattr(w, "capture", w)

    @property
    def tile_names(self) -> Callable[[], items.Names] | None:
        names = getattr(self._capture(), "names", None)
        return names if callable(names) else None

    @property
    def tile_today(self) -> Callable[[], date] | None:
        ctx = getattr(self._capture(), "ctx", None)
        return (lambda: ctx.now().date()) if ctx is not None else None

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.list_keys and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier and self.list_keys(event.key()):
            event.accept()
            return
        if self.backtab_leaves and self._backtab_out(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def _backtab_out(self, event) -> bool:
        """Shift+Tab where it does nothing in the text (release 5.268, decision 1303): not a list item, which it takes out a
        level, not a tile, which it nests, nor a selection with either in it (release 5.329), and no list open. Qt would type
        a tab there when Windows sends Shift+Tab with its tab character, so it goes back along the Tab order to the field
        before."""
        back = event.key() == Qt.Key.Key_Backtab or (event.key() == Qt.Key.Key_Tab and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not back or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        block = self.textCursor().block()
        if block_indent.takes(self) or block.textList() is not None or (self.takes_tiles and tile_edit.is_tile(block)):
            return False
        to = self.back_to() if self.back_to else None
        if to is not None:
            to.setFocus(Qt.FocusReason.BacktabFocusReason)
            return True
        return QWidget.focusNextPrevChild(self, False)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        if self.left:
            self.left()


class _KeyDateLine(QFrame):
    """One key date in the Key dates rows: its description and ✕, then its dates and its three ticks."""

    changed = Signal()
    removed = Signal(object)

    def __init__(self, row: KeyDateRow | None = None) -> None:
        super().__init__(objectName="keyDateRow")
        self.key_id = row.id if row else None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 4)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.description = QLineEdit(row.description if row else "")
        self.description.setPlaceholderText("Description, such as Trial execution window")
        self.description.setAccessibleName("Key date description")
        self.description.textEdited.connect(lambda _: self.changed.emit())
        top.addWidget(self.description, 1)
        x = QToolButton(text="✕")
        x.setAutoRaise(True)
        x.setToolTip("Take this key date off")
        x.clicked.connect(lambda: self.removed.emit(self))
        top.addWidget(x)
        lay.addLayout(top)
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.start, self.end = DateField(), DateField()
        for w, name, value in ((self.start, "Start", row.start if row else None), (self.end, "End", row.end if row else None)):
            w.set_value(value)
            w.line.setPlaceholderText(name)
            w.line.setAccessibleName(f"Key date {name.lower()}")
            w.setMaximumWidth(150)
            w.edited.connect(self.changed.emit)
        bottom.addWidget(self.start)
        bottom.addWidget(QLabel("to", objectName="hint"))
        bottom.addWidget(self.end)
        self.plant, self.deadline, self.done = QCheckBox("Plant activity"), QCheckBox("Deadline"), QCheckBox("Done")
        for box, on, words in ((self.plant, row.plant if row else False, "A major plant activity: a plant event of its own"),
                             (self.deadline, row.deadline if row else False, "A hard deadline: a red diamond at its end"),
                             (self.done, row.done if row else False, "Done: off Today and the lists")):
            box.setChecked(on)
            box.setToolTip(words)
            box.toggled.connect(lambda _: self.changed.emit())
            bottom.addWidget(box)
        bottom.addStretch()
        lay.addLayout(bottom)

    def value(self) -> KeyDateRow:
        return KeyDateRow(self.start.value(), self.end.value(), self.description.text().strip(), self.plant.isChecked(),
                          self.deadline.isChecked(), self.done.isChecked(), self.key_id)

    def blank(self) -> bool:
        return not (self.start.line.text().strip() or self.end.line.text().strip() or self.description.text().strip())


class KeyDatesEditor(QWidget):
    """Key dates (release 5.31, the key dates plan, item 57) in New task and Update: any number of rows, each a start, an
    end, a description and the Plant activity, Deadline and Done ticks, with ✕, and Add key date. Since release 5.100 (the
    consolidation plan's decision 395) they sit straight inside More fields, as Edit task's are inside More options, under
    a heading with their count and no fold of their own. A ``**key date,`` line's card adds its key date only when the
    capture is saved, not here."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.toggle = QLabel("Key dates", objectName="fieldLabel")  # a heading, no longer a fold (release 5.100)
        self.toggle.setToolTip("Dates on the task beside its own: a start, an end or both, with a description")
        lay.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(2)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(2)
        bl.addLayout(self.rows_box)
        add = QPushButton("+ Add key date", objectName="link")
        add.clicked.connect(lambda: self.add_row(focus=True))
        bl.addWidget(add, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.body)
        self.lines: list[_KeyDateLine] = []

    def _sync(self) -> None:
        n = sum(not x.blank() for x in self.lines)
        self.toggle.setText(f"Key dates{f' ({n})' if n else ''}")

    def add_row(self, row: KeyDateRow | None = None, focus: bool = False) -> None:
        line = _KeyDateLine(row)
        line.changed.connect(self._changed)
        line.removed.connect(self._remove)
        self.rows_box.addWidget(line)
        self.lines.append(line)
        self.body.show()
        self._sync()
        if focus:
            line.description.setFocus()

    def _remove(self, line: _KeyDateLine) -> None:
        self.lines.remove(line)
        line.hide()
        line.setParent(None)
        line.deleteLater()
        self._changed()

    def _changed(self) -> None:
        self._sync()
        self.changed.emit()

    def set_rows(self, rows: list[KeyDateRow]) -> None:
        """Show these key dates (none: folded), without counting it as a change."""
        for line in self.lines:
            line.hide()
            line.setParent(None)
            line.deleteLater()
        self.lines = []
        for row in rows:
            self.add_row(row)
        self._sync()

    def rows(self) -> list[KeyDateRow]:
        """The key dates in the rows, in order; a row with nothing in it is left out."""
        return [x.value() for x in self.lines if not x.blank()]

    def problem(self) -> tuple[str, QWidget] | None:
        """The first row that can't be saved, as (what's wrong, where to put the cursor)."""
        for x in self.lines:
            if x.blank():
                continue
            for w, name in ((x.start, "start"), (x.end, "end")):
                if not w.is_valid():
                    return f"A key date's {name} isn't a date. Use YYYY-MM-DD.", w.line
            p = key_dates.problem(x.start.value(), x.end.value())
            if p:
                return p, x.start.line
        return None


class CaptureWindow(QWidget):
    """A capture window. Window 1 is made at start-up and the others on first need, up to four (release 5.253); each is
    shown or hidden, never deleted, so it opens at once."""

    #: Sends the SaveResult after each save, so the browse tool can show what Save did.
    saved = Signal(object)

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.ctx = ctx
        #: The capture windows it's one of (release 5.253, ``capture_host.CaptureHost``), once the host takes it; None for a
        #: window on its own, as the tests make them.
        self.host = None
        self.setObjectName("capture")
        dress(self, "capture")  # the host numbers the second to the fourth
        self.setStyleSheet(style_sheet())
        self.setAcceptDrops(True)
        self._setting = False  # True while the window fills fields itself, so it doesn't count as typing
        self._after_pick: str | None = None  # "update" or "agenda" when that hotkey opened the item box's list
        #: What the window was opened for (release 5.337, decision 1688): "new_task", "update" or "" for neither.
        self.asked = ""
        self._tight = False  # a narrow window's top line (``_arrange``)
        self._covered_shown = True  # as the fields are built, before ``_sync_covered``
        self._draft_said = ""  # what an old draft's words became, for the footer once it's open
        self._types_held: set[str] | None = None  # ``types`` while ``refresh`` draws, worked out once
        self._home_was: Task | None = None  # the home the Update fields were last filled from (``_sync_home``)
        self._summary_types: list = []
        self.expanded = False  # Expand (F11): the content text fills the window (mods log round 2, M0046, M0048 phase 1)
        self.pinned = False  # Pin (F12): the small window at the bottom right (mods log round 3, M0053, M0054)
        self.link_rows: list[FileRow] = []  # the files ``[[``'s list was last given (``capture_file_links``, release 5.324)
        self.pin_window = None  # made the first time it's pinned (docrepo/ui/pin_window.py)
        # DocRepo's own drop target, for emails from Outlook (release 5.33): a cover that's up while one is dragged over.
        self.drop_overlay = DropOverlay(self, self.take_drop)
        # Files from File Explorer: Save in DocRepo on the left, Link on the right, while they're dragged over (release 5.145).
        self.zones = SaveLinkZones(self, self.zone_dropped)
        self._saving = False
        self.today_on = False  # Today, beside the item box (M0037)
        # Path lines looked for and not found, waiting for the cursor to leave them before they're kept (release 5.214)
        self._unfound_waiting: set[str] = set()
        self._link_names: dict[str, str] = {}  # a link pasted with its name: the name its row is listed by (release 5.66)
        self._path_timer = QTimer(self)
        self._path_timer.setSingleShot(True)
        self._path_timer.setInterval(350)
        self._path_timer.timeout.connect(self._sync_paths)
        # Items and meeting notes (release 5.8): the content text is read again a moment after you stop typing.
        self.meeting_on = False
        self.reading: items.Reading | None = None
        self._names: items.Names | None = None
        self._typing: items.Typing | None = None
        self._pick_end: tuple[int, int, int, int] | None = None  # where the last pick ended, and its name started: the list doesn't open again there (decision 326)
        self._highlighting = False
        self._items_timer = QTimer(self)
        self._items_timer.setSingleShot(True)
        self._items_timer.setInterval(ITEMS_WAIT_MS)
        self._items_timer.timeout.connect(self.read_items)
        # The capture keeps itself as a draft every 30 seconds, in its own folder in System\Drafts (release 5.77): after a
        # crash or a restart it's in Drafts, and the window opens empty.
        self.draft_dirty = False
        self.draft_id: str | None = None  # the open capture's draft folder, once it's been kept
        self._kept: str | None = None  # what was kept last, so a capture that hasn't changed isn't written again
        self._undo: Callable[[], None] | None = None  # what the footer's Undo does: bring back a cleared capture or a discarded draft
        self._drafts_list: QWidget | None = None
        self._draft_timer = QTimer(self)
        self._draft_timer.setInterval(DRAFT_EVERY_MS)
        self._draft_timer.timeout.connect(self.keep_draft)
        # The new look's window fits its content (O3), a moment after a change, by a timer that goes with the window.
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit)
        self.in_text: dict[str, bytes] = {}  # the text's pictures (release 5.255), set again by reset_draft
        self._place_at: int | None = None
        # Release 5.256: each picture marked up in the text, and the first picture it was made from; set again by reset_draft.
        self.marked: dict[str, str] = {}
        self._originals_kept: dict[str, FileRow] = {}  # an original's row taken away by Ctrl+Z, for Ctrl+Y to bring back
        #: Runs a window of its own (the markup window, release 5.256) and says whether it was accepted; tests replace it.
        self.run_dialog: Callable[[QWidget], bool] = lambda dialog: bool(dialog.exec())
        self._build()
        self.reset_draft()
        # Releases 5.8's and 5.41's draft files (decision 337) move in once, at start-up, as the host is made (release 5.253,
        # decision 1158: ``CaptureHost``), not as each window is.
        self._sync_drafts()
        self._draft_timer.start()
        for keys, handler in (("Ctrl+Return", self.save), ("Ctrl+Enter", self.save), ("Alt+P", self.parse),
                              # One letter per topic (mods log round 2, M0036)
                              ("Alt+N", self.go_notes), ("Alt+T", self.go_item), ("Alt+U", self.go_update), ("Alt+A", self._alt_agenda), ("Alt+D", self._alt_today),
                              ("Alt+M", self.toggle_meeting), ("F11", self.toggle_expand), ("F12", self.toggle_pin),
                              ("F1", self.show_keys), ("Ctrl+K", self.open_palette)):
            QShortcut(QKeySequence(keys), self, handler)

    # ================= building the window =================
    def _build(self) -> None:
        """The new look (the visual overhaul's stage O3, release 5.12): the item box, Today and Agenda, and the icon tools on one
        row; the update line with State (or the meeting's name) under it (release 5.337); the content text in
        one outlined editor, with Parse, Attach and what Parse and populate understood under it; the items and the agenda
        beside it only when there are any; and a footer that says what Save will do, with More and Save."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.keytips = KeyTips(self)
        self.hotkey_label = KeyBadge(self.ctx.settings.hotkey)  # the main hotkey, shown with Show hints

        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        capture_page = QWidget()
        cp = QVBoxLayout(capture_page)
        cp.setContentsMargins(0, 0, 0, 0)
        cp.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(12, 12, 12, 12)
        self.body.setSpacing(12)
        scroll.setWidget(body)
        self.scroll = scroll
        cp.addWidget(scroll, 1)
        self._footer = self._build_footer()
        cp.addWidget(self._footer)
        self.pages.addWidget(capture_page)
        self.mods = ModsPanel(self.ctx)
        self.mods.back.connect(lambda: self.show_mods(False))
        self.pages.addWidget(self.mods)

        # ---- the top line: the item box, Today and Agenda, then Meeting notes, Expand and the mods log ----
        self._build_type_row()
        # ---- row 2: the update line and State, or the meeting's name ----
        self._build_task_row()
        # ---- the title and the content text on the left; the agenda and the items beside them (M0042, release 5.8) ----
        self._build_editor()
        self._set_tab_order()

    def _build_type_row(self) -> None:
        """The top line (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, decision 1300): the item box
        taking the spare width, Today and Agenda, then the divider and the Meeting notes, Expand, Pin and mods log buttons
        (part of ``_build``). The type switch and its join word went with release 5.337 (decision 1666); meeting notes put
        their heading before the box."""
        b = self.body
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.meeting_title = QLabel("Discussion or meeting notes", objectName="heading")  # release 5.170 (decision 794)
        self.meeting_title.hide()
        row1.addWidget(self.meeting_title)
        # The item box (decisions 1304, 1305 and 1667): typed in, its list the # list's rows, and a chain of items to make.
        self.task_box = TaskBox(self, self.ctx.model, lambda: current.listed(self.ctx.conn, self.ctx.model()))
        self.task_box.picked.connect(self._picked)
        self.task_box.unpicked.connect(lambda: self.set_task(None))
        self.task_box.refusal = self._make_refusal  # what can't be made there, said before Save (decision 1671)
        self.keytips.add(self.task_box, "T")
        self.task_box.links_changed.connect(self._links_changed)
        self.task_box.go_on.connect(self._after_box)
        self.task_box.left.connect(self._box_left)
        self.task_box.edit.textEdited.connect(self._box_typed)
        self.task_box.setMinimumWidth(BOX_LEAST)
        row1.addWidget(self.task_box, 1)
        task_note = QLabel()
        row1.addWidget(InfoButton("task", task_note))
        agenda_note = QLabel()
        row1.addWidget(InfoButton("agenda", agenda_note))
        self.today_button = QPushButton("Today", objectName="today")
        self.today_button.setIcon(icon("sun"))
        self.today_button.setCheckable(True)
        self.today_button.clicked.connect(self.set_today)
        self.keytips.add(self.today_button, "D")
        row1.addWidget(self.today_button)
        self.agenda = ChipPicker(self._agenda_options, "Agenda")
        # Narrow until an agenda's picked or it has the keyboard (release 5.268, the top line as board A draws it: the
        # item box takes the room; at 940 px it was about 190 px wide beside a 220 px Agenda).
        self.agenda.fit_widths(AGENDA_NARROW, AGENDA_WIDE, calendar_scope.SCOPED_WIDTH)
        self.agenda.changed.connect(self.refresh)
        self.agenda_scope = calendar_scope.CalendarScope(self, self.agenda)  # Outlook's events, its calendar button (release 5.231)
        self.keytips.add(self.agenda, "A")
        row1.addWidget(self.agenda)
        line = self.agenda_divider = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setObjectName("divider")
        row1.addWidget(line)
        self.meeting_button = self._icon_button("people", "Discussion or meeting: its name, its agenda, and notes, a summary and a transcript", "Alt+M", "M")
        self.meeting_button.setCheckable(True)
        self.meeting_button.clicked.connect(lambda _=False: self.toggle_meeting())
        row1.addWidget(self.meeting_button)
        self.expand_button = self._icon_button("expand", "Expand the content text", "F11", "F11")
        self.expand_button.clicked.connect(self.toggle_expand)
        row1.addWidget(self.expand_button)
        self.pin_button = self._icon_button("pin", "Pin: a small window at the bottom right, to drop files, emails and links on",
                                            "F12", "F12")
        self.pin_button.clicked.connect(self.pin)
        row1.addWidget(self.pin_button)
        self.mods_button = self._icon_button("feedback", "Mods log: note a change you want in DocRepo")
        self.mods_button.clicked.connect(lambda: self.show_mods(True))
        row1.addWidget(self.mods_button)
        b.addLayout(row1)
        b.addWidget(task_note)
        b.addWidget(agenda_note)

    def _build_task_row(self) -> None:
        """Row 2, under the top line: the update line with State at its end (release 5.337, ``UpdateRow``), or the meeting's
        name, then the help lines (part of ``_build``)."""
        b = self.body
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.update_row = UpdateRow(self.ctx.model, lambda: self.ctx.settings.me)
        self.update_line = self.update_row.line
        self.u_state, self.n_state = self.update_row.there_state, self.update_row.make_state
        self.u_waiting, self.n_waiting = self.update_row.there_waiting, self.update_row.make_waiting  # decision 762
        self.update_row.edited.connect(self._line_edited)
        self.update_row.state_changed.connect(self._state_changed)
        self.update_row.more.connect(lambda: self._more_pressed(not self.fields_open))
        self.update_line.returnPressed.connect(lambda: self.content.setFocus(Qt.FocusReason.TabFocusReason))
        self.keytips.add(self.update_line, "U")
        row2.addWidget(self.update_row, 1)
        self.meeting_row = QWidget()
        mr = QHBoxLayout(self.meeting_row)
        mr.setContentsMargins(0, 0, 0, 0)
        self.meet_name = QLineEdit()
        self.meet_name.setPlaceholderText(meeting_pick.PLACEHOLDER)  # "…, or pick it from Outlook (Alt+Down)", release 5.272
        self.meet_name.setAccessibleName("Meeting")
        self.meet_name.textEdited.connect(self._meet_typed)
        mr.addWidget(self.meet_name, 1)
        self.meet_pick = meeting_pick.MeetingPick(self)  # the name picked from Outlook (release 5.272, decision 1337)
        mr.addWidget(self.meet_pick.button)
        meet_note = QLabel()
        mr.addWidget(InfoButton("meetmode", meet_note))
        self.meeting_row.hide()
        row2.addWidget(self.meeting_row, 1)
        b.addLayout(row2)
        self.meet_what = Help()
        b.addWidget(self.meet_what)
        b.addWidget(meet_note)
        self.meet_what.hide()
        self._meet_name_typed = False

    def _set_tab_order(self) -> None:
        """Tab moves through the fields, and nothing else (release 5.268, decision 1303; release 5.337, decision 1681): the
        item box, the update line, State and who it waits on, the meeting's name, Make it a task's title, then the notes.
        From the item box Tab and Enter go straight on to the notes (``_after_box``), and Shift+Tab there to the update line
        (``ContentEdit.back_to``). Today, the agenda's box, the "i" buttons and the icon buttons take the mouse only, each
        keeping its key."""
        order = [self.task_box.edit, self.update_line, self.u_state, self.u_waiting.box, self.n_state, self.n_waiting.box,
                 self.meet_name, self.title, self.content]
        for a, b in zip(order, order[1:], strict=False):
            QWidget.setTabOrder(a, b)
        for w in (self.today_button, self.agenda.edit, self.meeting_button, self.expand_button, self.pin_button, self.mods_button,
                  *self.findChildren(InfoButton)):
            w.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.content.backtab_leaves = True
        self.content.back_to = self._before_notes

    def _build_editor(self) -> None:
        """The title and the content text on the left; the agenda and the items beside them (M0042, release 5.8) (part of ``_build``, release 5.95)."""
        b = self.body
        self.main = QWidget()
        self.main_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.main)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(16)
        left = QWidget()
        lc = QVBoxLayout(left)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(8)
        self.main_layout.addWidget(left, 8)
        b.addWidget(self.main)
        # The new task's title (release 5.282, the design workspace's docs/mods/notes-tasks-plan.md, decision 1315; board
        # A): a line over the text with no box and no label, in the notes' type, semibold; Show hints keeps its ⓘ.
        self.title = QLineEdit(objectName="newTitle")
        self.title.setFont(tokens.notes_font(tokens.NOTES + TITLE_POINTS, semibold=True))
        self.title.setPlaceholderText(TITLE_PLACEHOLDER)
        self.title.setAccessibleName("Title")
        self.title.setToolTip("The new task's title. Left empty, Save takes it from the content text's first sentence.")  # Make it a task only (5.337)
        self.title.textEdited.connect(lambda: self._touch("new.title", self.title))
        self.title.textChanged.connect(lambda _: self._apply_same_all())  # empty descriptions name the new task
        self.title_field = QWidget(objectName="newTitleField")
        tf = QVBoxLayout(self.title_field)
        tf.setContentsMargins(0, 0, 0, 0)
        tf.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        title_row.addWidget(self.title, 1)
        title_note = QLabel()
        title_row.addWidget(InfoButton("title", title_note))
        tf.addLayout(title_row)
        tf.addWidget(title_note)
        lc.addWidget(self.title_field)
        self.content = ContentEdit()
        self.content.takes_pictures = True  # a picture pasted becomes the capture's file (release 5.27, decision 129)
        self.content.image_pasted.connect(self._picture_pasted)
        self.content.marks_picture = self.mark_up_picture  # a picture's double-click (release 5.256, decision 1110)
        self.content.original_of = lambda name: self.marked.get(name)
        self.content.message.connect(self._say_paste)  # pictures a paste of words left out (release 5.249)
        self.keytips.add(self.content, "N")
        self.content.setMinimumHeight(120)
        self.content.setPlaceholderText(CONTENT_PLACEHOLDER)
        self.content.textChanged.connect(self._content_changed)
        self.content.dropped.connect(self._dropped_on_text)
        self.content.drag_entered = self._drag_entered
        self.content.zone_of = lambda point: zone_at(self.width(), self.mapFromGlobal(point).x())
        self.content.cursorPositionChanged.connect(self._ref_list)
        self.content.cursorPositionChanged.connect(self._keep_unfound_paths)
        self.content.list_keys = lambda key: self.ref_popup.handle_key(key)
        self.content.left = lambda: self.ref_popup.hide()
        # The heading list (release 5.156, the notes topics plan's decisions 704 to 708): the picked task's topic headings,
        # or in Meeting notes the meeting's home task's; it gives way to the @ and # list.
        self.content.heading_options = self._heading_options
        self.content.stock_headings = lambda: [] if getattr(self, "from_capture", None) else self.ctx.settings.stock()  # release 5.169 (790)
        self.content.other_list_open = lambda: self.ref_popup.isVisible()
        self.content.link_pasted = self._paste_link
        capture_file_links.follow(self, self.content)  # ``[[``: notes linked to a file (release 5.324)
        self.highlighter = OperatorHighlighter(self.content.document())
        self.content.use_selection_bar()  # the bar over the words selected (release 5.282, decision 1314)
        self.format_bar = FormatBar(self.content)
        for key, keys in FORMAT_KEYS.items():
            self.keytips.add(self.format_bar.buttons[key], keys, ctrl=True)
        # The text on the window's ground (release 5.282, decision 1315, board A): the editor's edge and ground went, so its
        # words start at the top line's left edge; the format bar along its top only with Show the format bar.
        editor = QFrame(objectName="editor")
        editor.setProperty("bare", True)
        el = QVBoxLayout(editor)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(0)
        self.format_bar.layout().setContentsMargins(0, 0, 0, 4)
        el.addWidget(self.format_bar)
        el.addWidget(self.content, 1)
        self.format_bar.show_on_use(editor)
        self.editor = editor
        selection_bar.follow(self, self.format_bar.set_fixed)
        # In Discussions and meetings, Notes, Summary and Transcript tabs over it (release 5.170, decision 795).
        self.tabs = MeetingTabs(editor)
        # The tabs' other pages don't size the text's place (release 5.268, decision 1306): it's as tall as the notes' words.
        for page in (self.tabs.summary_page, self.tabs.transcript):
            page.setSizePolicy(page.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Ignored)
        self.content_field = field("Content text", self.tabs, "content")
        self.content_field.property("label").setVisible(LOOK.show_help)  # the editor speaks for itself; its placeholder says what to type
        lc.addWidget(self.content_field, 1)
        self.content_hint = Help()
        lc.addWidget(self.content_hint)
        # Under the editor: Parse, Attach, and what Parse and populate understood (in place of the found panel)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.parse_button = QPushButton("Parse", objectName="subtle")
        self.parse_button.setIcon(icon("wand"))
        tip(self.parse_button, "Parse and populate: fill the fields from the content text", "Alt+P")
        self.parse_button.clicked.connect(self.parse)
        self.keytips.add(self.parse_button, "P")
        tools.addWidget(self.parse_button)
        parse_note = QLabel()
        tools.addWidget(InfoButton("parse", parse_note))
        self.attach_button = QPushButton("Attach", objectName="subtle")
        self.attach_button.setIcon(icon("attach"))
        self.attach_button.setProperty("menu", True)
        tip(self.attach_button, "Save or link files, add a link or the email selected in Outlook. Or drop files on this window: "
                                "on Save in DocRepo, or on Link.")
        attach_menu = QMenu(self.attach_button)
        # Release 5.145 (decision 630): a file saved in DocRepo, a file of its own, or one linked where it is.
        attach_menu.addAction(icon("file"), "Save files…", lambda: self._pick_files(saved=True))
        attach_menu.addAction(icon("link"), "Link files…", lambda: self._pick_files(saved=False))
        attach_menu.addAction(icon("link"), "A link…", self.add_link)
        attach_menu.addAction(icon("mail"), "The email selected in Outlook", self.add_outlook)
        self.attach_button.setMenu(attach_menu)
        tools.addWidget(self.attach_button)
        # The facts as chips (release 5.188, the redesign's decision 861), then the line of what no chip says (nothing found,
        # or what Parse didn't fill) and Clear, which takes the tint off the text.
        self.found_box = QFrame(objectName="found")
        fv = QVBoxLayout(self.found_box)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(4)
        self.fact_chips = capture_facts.FactChips()
        self.fact_chips.opened.connect(self._open_fact)
        self.fact_chips.more.connect(self._more_pressed)
        self.fact_chips.rebuilt.connect(self._chain_chips)
        fv.addWidget(self.fact_chips)
        fbl = QHBoxLayout()
        fbl.setSpacing(8)
        self.found_label = QLabel()
        self.found_label.setWordWrap(True)
        self.found_label.setTextFormat(Qt.TextFormat.RichText)
        self.found_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # it wraps to the room it has
        fbl.addWidget(self.found_label, 1)
        self.clear_found = QPushButton("Clear", objectName="link")
        tip(self.clear_found, "Forget what Parse and populate marked in the text. The fields keep their values.")
        self.clear_found.clicked.connect(self._clear_found)
        fbl.addWidget(self.clear_found, 0, Qt.AlignmentFlag.AlignTop)
        fv.addLayout(fbl)
        self._understood: list = []
        self.fields_open = False
        tools.addWidget(self.found_box, 1)
        tools.addStretch(0)
        lc.addLayout(tools)
        lc.addWidget(parse_note)
        # Beside the content text: the meeting's agenda and the items (release 5.8), only when there are any.
        self.side = QWidget()
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        self.agenda_panel = AgendaPanel()
        agenda_panel_note = QLabel()
        self.agenda_panel.info_slot.insertWidget(1, InfoButton("agendaPanel", agenda_panel_note))
        self.agenda_panel.ticked.connect(self._agenda_ticked)
        self.agenda_panel.start.connect(self.start_from_agenda)
        self.agenda_panel.hide()
        sl.addWidget(self.agenda_panel)
        sl.addWidget(agenda_panel_note)
        self.item_cards = ItemCards()
        items_note = QLabel()
        self.item_cards.info_slot.insertWidget(1, InfoButton("items", items_note))
        self.item_cards.changed.connect(self._item_changed)
        self.item_cards.open_capture.connect(lambda cid: self.ctx.open_capture_page(cid))  # release 5.93
        self.item_cards.chain_renamed.connect(lambda i, name: self.task_box.rename(i, name))  # release 5.268, decision 1305
        self.item_cards.go.connect(self._go_line)
        self.item_cards.rewrite_in(self.content)  # release 5.246: Who and Today on a task's row rewrite its line
        sl.addWidget(self.item_cards)
        sl.addWidget(items_note)
        sl.addStretch()
        self.side.setFixedWidth(SIDE_WIDTH)
        self.main_layout.addWidget(self.side, 0)
        self.ref_popup = RefPopup(self)
        self.ref_popup.picked.connect(self._pick_ref)
        # Below the content text: what Expand folds away
        self.folded = Help()
        self.folded.hide()
        b.addWidget(self.folded)
        # Files: a row for each, once there are any (Attach, above, adds them). An area of its own, apart from what Expand
        # folds away, as meeting notes keep it in view (release 5.135, decision 547).
        self.files_area = QWidget()
        fa = QVBoxLayout(self.files_area)
        fa.setContentsMargins(0, 0, 0, 0)
        fa.setSpacing(12)
        self.files_area.hide()
        b.addWidget(self.files_area)
        self.files_box = QVBoxLayout()
        self.files_box.setSpacing(8)
        self.files_label = field("Files", None, "files", "a description for each")
        fa.addWidget(self.files_label)
        fa.addLayout(self.files_box)
        self.same_all = QCheckBox("Use the first file's description and choices for every file")
        self.same_all.toggled.connect(self._apply_same_all)
        fa.addWidget(self.same_all)
        # Where saved files go (release 5.145, decision 630), always; what the choices do, with Show hints on.
        self.files_line = QLabel(objectName="hint")
        self.files_line.setWordWrap(True)
        fa.addWidget(self.files_line)
        self.files_help = Help("A saved file is a file of its own, named with today's date; a linked file is read where it is. "
                               "Extract information marks a file for the later processing stage.")
        fa.addWidget(self.files_help)
        self.lower = QWidget()
        self.lower_layout = QVBoxLayout(self.lower)
        self.lower_layout.setContentsMargins(0, 0, 0, 0)
        self.lower_layout.setSpacing(12)
        b.addWidget(self.lower)
        b = self.lower_layout
        # Copy prompt and the summary: the summary type is picked in More, beside Save
        self.prompt_type = QComboBox()
        self.prompt_type.setAccessibleName("Summary type")
        self.prompt_type.hide()
        b.addWidget(self.prompt_type)
        self.summary = QPlainTextEdit()
        self.summary.setFixedHeight(70)
        self.summary_field = field("Summary", self.summary, "summary", "paste the LLM's answer here")
        b.addWidget(self.summary_field)
        self._build_new_fields()
        self._build_update_fields()
        self.body.addStretch()
        self.fact_popover = capture_facts.FactPopover(self)
        self.item_bubble = item_bubble.ItemBubble(self)  # an item to make's fields, under its chip (release 5.337, decision 1683)

    def _icon_button(self, name: str, text: str, key: str = "", tip_key: str = "") -> QToolButton:
        """A 28 px icon button with its tooltip, and its key tip while Alt is held."""
        button = QToolButton(objectName="iconButton")
        button.setIcon(icon(name))
        button.setIconSize(icon_size(16))
        button.setFixedSize(tokens.ICON_BUTTON, tokens.ICON_BUTTON)
        button.setAccessibleName(text.split(":")[0])
        tip(button, text, key)
        if tip_key:
            self.keytips.add(button, tip_key)
        return button

    def _build_footer(self) -> QWidget:
        """The footer: what Save will do and the draft's state on the left; More and Save on the right."""
        footer = QWidget(objectName="footer")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(12, 10, 12, 10)
        fl.setSpacing(8)
        status = QVBoxLayout()
        status.setSpacing(2)
        self.does = QLabel(objectName="does")
        self.does.setWordWrap(True)
        status.addWidget(self.does)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        status.addWidget(self.error)
        state = QHBoxLayout()
        state.setSpacing(8)
        self.draft_label = QLabel(DRAFT_NOTE if LOOK.show_help else "", objectName="hint")
        self.draft_label.setToolTip("Kept in System\\Drafts in the data root. After a crash or a restart it's in Drafts, and the window opens empty.")
        state.addWidget(self.draft_label)
        self.undo_clear = QPushButton("Undo", objectName="link")
        self.undo_clear.clicked.connect(self._undo_clear)
        self.undo_clear.hide()
        state.addWidget(self.undo_clear)
        # The last save's problems, until they're opened (release 5.91, the review's F12).
        self.problems_line = ProblemsLine(self.ctx.problem_log, show_in_explorer)
        state.addWidget(self.problems_line)
        state.addStretch()
        status.addLayout(state)
        fl.addLayout(status, 1)
        footer_hint = Help("Ctrl+Enter saves. Esc closes the window; anything unsaved goes to Drafts. F1 lists the keys.")
        fl.addWidget(footer_hint)
        # Drafts, with how many, only when there are some (release 5.77, decision 335): in the row with More and Save,
        # at their height, rather than under the footer's words.
        self.drafts_button = QPushButton("Drafts", objectName="subtle")
        tip(self.drafts_button, "Captures closed before they were saved: open one, or discard it")
        self.drafts_button.clicked.connect(self.show_drafts)
        self.drafts_button.hide()
        fl.addWidget(self.drafts_button)
        more = QPushButton("More", objectName="subtle")  # its words and a chevron: the "…" icon said it twice
        more.setProperty("menu", True)
        tip(more, "Copy prompt, a summary, Clear, hints, keys and the mods log")
        self.more_menu = QMenu(more)
        self.more_menu.aboutToShow.connect(self._fill_more)
        more.setMenu(self.more_menu)
        fl.addWidget(more)
        save = capture_facts.KeyedButton("Save", "Ctrl Enter")  # its key on it (release 5.188)
        save.setObjectName("primary")
        self.save_button = save
        tip(save, "Save", "Ctrl+Enter")
        save.clicked.connect(self.save)
        self.keytips.add(save, "Ctrl+Enter", ctrl=True)
        fl.addWidget(save)
        self._undo_timer = QTimer(self)
        self._undo_timer.setSingleShot(True)
        self._undo_timer.setInterval(10_000)
        self._undo_timer.timeout.connect(self._undo_gone)
        return footer

    def _fill_more(self) -> None:
        """More, beside Save: Copy prompt for each summary type, a summary, Clear, Show hints, the keys and the mods log."""
        menu = self.more_menu
        menu.clear()
        self._load_summary_types()
        prompt = menu.addMenu(icon("copy"), "Copy prompt")
        for i in range(self.prompt_type.count()):
            prompt.addAction(self.prompt_type.itemText(i), lambda n=i: (self.prompt_type.setCurrentIndex(n), self.copy_prompt()))
        add = menu.addAction("Add a summary", lambda: self._show_summary(True))
        add.setEnabled(self.summary_field.isHidden())
        menu.addSeparator()
        menu.addAction("Clear the capture", self.clear)
        menu.addSeparator()
        hints = menu.addAction("Show hints", lambda: self._set_hints(not LOOK.hints))
        hints.setCheckable(True)
        hints.setChecked(LOOK.hints)
        bar = menu.addAction("Show the format bar", lambda: self._set_format_bar(not selection_bar.fixed_bars()))  # 5.282
        bar.setCheckable(True)
        bar.setChecked(selection_bar.fixed_bars())
        menu.addAction(icon("search"), "Command palette\tCtrl+K", self.open_palette)
        menu.addAction(icon("keyboard"), "Keys\tF1", self.show_keys)
        menu.addAction(icon("feedback"), "Mods log", lambda: self.show_mods(True))

    def palette_commands(self) -> list[Command]:
        """Every command the capture window's palette offers (the visual overhaul's O7)."""
        self._load_summary_types()
        out = [Command("Capture", "Notes", self.go_notes, "Alt+N"),
               Command("Capture", "Update line", self.go_update, "Alt+U"),
               Command("Capture", "Today", self._alt_today, "Alt+D"),
               Command("Capture", "Put it on an agenda", self._alt_agenda, "Alt+A"),
               Command("Capture", "Item box: pick or make its item", self.go_item, "Alt+T"),
               Command("Capture", "Parse and populate", self.parse, "Alt+P"),
               Command("Capture", "Discussion or meeting", self.toggle_meeting, "Alt+M"),
               Command("Capture", "Expand", self.toggle_expand, "F11"),
               Command("Capture", "Pin it at the bottom right", self.pin, "F12"),
               Command("Attach", "Save files in DocRepo", lambda: self._pick_files(saved=True)),
               Command("Attach", "Link files", lambda: self._pick_files(saved=False)),
               Command("Attach", "A link", self.add_link),
               Command("Attach", "The email selected in Outlook", self.add_outlook)]
        out += [Command("Copy prompt", self.prompt_type.itemText(i), lambda n=i: (self.prompt_type.setCurrentIndex(n), self.copy_prompt()))
                for i in range(self.prompt_type.count())]
        out += [Command("", "Add a summary", lambda: self._show_summary(True)),
                Command("", "Save", self.save, "Ctrl+Enter"),
                Command("", "Clear the capture", self.clear),
                Command("", "Drafts", self.show_drafts),
                Command("", RECENT_CAPTURES, lambda: self.ctx.open_recent()),  # release 5.158, decision 723
                Command("", GLOSSARY_LOOKUP, lambda: self.ctx.open_lookup()),  # release 5.172, decision 808
                Command("", "Hide hints" if LOOK.hints else "Show hints", lambda: self._set_hints(not LOOK.hints)),
                Command("", "Hide the format bar" if selection_bar.fixed_bars() else "Show the format bar",
                        lambda: self._set_format_bar(not selection_bar.fixed_bars())),  # release 5.282
                Command("", "Keys", self.show_keys, "F1"),
                Command("", "Mods log", lambda: self.show_mods(True)),
                Command("", "Close the window (anything unsaved goes to Drafts)", self.hide, "Esc"),
                *summary_commands(self.ctx),  # each saved set (release 5.149, decision 651)
                *self.ctx.wheel_palette()]  # the wheels' slots (release 5.41)
        return out

    def open_palette(self) -> None:
        """Ctrl+K: every command here, narrowed as you type (decision 6)."""
        if self.pages.currentIndex() != 0:
            return
        self._palette = CommandPalette(self, self.palette_commands())
        self._palette.open_over(self)

    def _set_format_bar(self, on: bool) -> None:
        """Show the format bar, from More (release 5.282, decision 1314): at once in every window, and kept in Settings."""
        selection_bar.set_format_bar(self.ctx, on)

    def _set_hints(self, on: bool) -> None:
        """Show hints, from More: at once, and kept in Settings."""
        set_hints(on)
        self.ctx.settings.show_hints = on
        try:
            self.ctx.settings.save(self.ctx.fs, self.ctx.data_root)
        except OSError as e:
            log.warning("Couldn't keep Show hints in settings.json: %s", e)
        if self.draft_label.text() in ("", DRAFT_NOTE):  # not while it says the draft was kept, cleared or brought back
            self.draft_label.setText(DRAFT_NOTE if LOOK.show_help else "")
        if on:
            self._set_fields_open(True)  # the hints explain the fields, so they show (release 5.188)
        self.refresh()

    def _build_new_fields(self) -> None:
        self.new_group = QGroupBox()
        g = QVBoxLayout(self.new_group)
        g.setSpacing(12)
        self.n_labels = ChipPicker(self._label_options, "Search or add", "Create label “{}”")
        self.n_inherit = QCheckBox("Inherit parent labels")
        self.n_inherit.setChecked(True)
        self.n_inherit.toggled.connect(self.refresh)
        self.n_inherited = QLabel(objectName="hint")
        # The compact block (the review's stage V6): Labels, then two pairs. The rest is under More fields, so the window doesn't scroll.
        # Since release 5.188 (decision 861) the whole block is behind the More fields chip, its values shown as chips.
        outer = g
        self.n_main = QWidget()
        g = QVBoxLayout(self.n_main)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(12)
        self.n_main.hide()
        outer.addWidget(self.n_main)
        #: The fields a home to make's bubble covers (release 5.337, decision 1686): out of sight for one, their widgets its store.
        self.n_covered: list[QWidget] = [field("Labels", self.n_labels, "labels")]
        g.addWidget(self.n_covered[0])
        inh = QHBoxLayout()
        inh.addWidget(self.n_inherit)
        inh.addWidget(self.n_inherited, 1)
        self.n_inherit_row = QWidget()
        self.n_inherit_row.setLayout(inh)
        grid = QGridLayout()
        self.n_leads = ChipPicker(self._people_options, "Search names and aliases", "Add “{}” to people")
        self.n_assignees = ChipPicker(self._people_options, "Search names and aliases", "Add “{}” to people")
        self.n_due, self.n_deadline = DateField(), DateField()
        for n, (label, w, key) in enumerate((("Lead", self.n_leads, "leads"), ("Assignees", self.n_assignees, "assignees"), ("Due", self.n_due, "due"))):
            self.n_covered.append(field(label, w, key))
            grid.addWidget(self.n_covered[-1], n // 2, n % 2)
        grid.addWidget(field("Deadline", self.n_deadline, "deadline"), 1, 1)
        g.addLayout(grid)
        self.n_deadline_desc = QLineEdit()
        self.n_during = self._during_label(g)
        flags = QHBoxLayout()
        flag_notes = []
        self.n_urgent, self.n_meeting, self.n_plant = QCheckBox("Urgent"), QCheckBox("Meeting"), QCheckBox("Plant event")
        for box, key in ((self.n_urgent, "urgent"), (self.n_meeting, "meeting"), (self.n_plant, "plantEvent")):
            flags.addWidget(box)
            note = QLabel()
            info = InfoButton(key, note)
            flags.addWidget(info)
            flag_notes.append(note)
            if box is self.n_urgent:
                self.n_covered.append(box)
                self.n_urgent_info = info
        flags.addStretch()
        self.n_keydates = KeyDatesEditor()  # release 5.31: the new task's key dates
        self.n_covered.append(self.n_keydates)
        self.n_keydates.changed.connect(self.refresh)
        self.n_more_button = QPushButton("More fields", objectName="moreLink")
        self.n_more_button.setIcon(icon("chevron-right"))
        self.n_more_button.clicked.connect(lambda: self._toggle_more(self.n_more, self.n_more_button))
        g.addWidget(self.n_more_button)
        self.n_more = QWidget()
        more = QGridLayout(self.n_more)
        more.setContentsMargins(0, 0, 0, 0)
        self.n_start, self.n_reminder, self.n_repeat = DateField(), DateField(), DateField()
        self.n_recurrence = QComboBox()
        self.n_recurrence.addItems(["No recurrence", *RECURRENCES])
        self.n_recurrence.currentIndexChanged.connect(self.refresh)
        self.n_lead_hours, self.n_asg_hours = HoursField(), HoursField()
        self.n_repeat_field = field("Repeat until", self.n_repeat, "repeatUntil")
        n_fields = {}
        for i, (w, label, key) in enumerate(((self.n_start, "Start", "start"),  # State is at the update line's end (5.337)
                                             (self.n_reminder, "Reminder", "reminder"), (self.n_recurrence, "Recurrence", "recurrence"))):
            n_fields[key] = field(label, w, key)
            more.addWidget(n_fields[key], i // 2, i % 2)
        self.n_covered.append(n_fields["start"])
        self._n_moving = (more, n_fields["reminder"], n_fields["recurrence"])  # side by side while Start is out of sight
        self.n_reminder_late = reminder_note.watch(n_fields["reminder"], self.n_reminder, self.n_due, self.n_deadline)  # 5.335, 1643
        more.addWidget(self.n_repeat_field, 2, 0)
        # Release 5.46: hours with their unit, and a Duration. What they come to is worked out when it's saved.
        n_week = lambda: self._week(self.n_calendar)  # noqa: E731
        self.n_lead_row = HoursRow(self.n_lead_hours, self._new_length, lambda: len(self.n_leads.chips()), week=n_week)
        self.n_asg_row = HoursRow(self.n_asg_hours, self._new_length, lambda: len(self.n_assignees.chips()), week=n_week)
        more.addWidget(field("Lead hours", self.n_lead_row, "hours"), 3, 0)
        more.addWidget(field("Assignee hours", self.n_asg_row), 3, 1)
        self.n_duration, self.n_calendar, self.n_length = self._length_fields()
        more.addWidget(self.n_length, 4, 0, 1, 2)
        self.n_refs_grid = QGridLayout()  # the reference fields' boxes (release 5.9), built by _sync_refs
        more.addLayout(self.n_refs_grid, 5, 0, 1, 2)
        self.n_refs: dict[str, QLineEdit] = {}
        more.addWidget(field("Deadline description", self.n_deadline_desc, "deadlineDesc"), 6, 0, 1, 2)
        more.addLayout(flags, 7, 0, 1, 2)
        for i, note in enumerate(flag_notes):
            more.addWidget(note, 8 + i, 0, 1, 2)
        more.addWidget(self.n_inherit_row, 11, 0, 1, 2)
        more.addWidget(self.n_keydates, 12, 0, 1, 2)
        self.n_more.hide()
        g.addWidget(self.n_more)
        g = outer
        self.new_heading = QLabel(objectName="heading")
        g.insertWidget(0, self.new_heading)
        g.setContentsMargins(0, 12, 0, 0)
        self.new_heading.hide()  # the task picker and the footer's line say where it goes, and the window keeps the room
        self.lower_layout.addWidget(self.new_group)
        self._watch("new", {"due": self.n_due, "deadline": self.n_deadline, "deadline_desc": self.n_deadline_desc, "urgent": self.n_urgent,
                            "meeting": self.n_meeting, "plant_event": self.n_plant, "state": self.n_state, "start": self.n_start,
                            "reminder": self.n_reminder, "recurrence": self.n_recurrence, "repeat_until": self.n_repeat,
                            "lead_hours": self.n_lead_hours, "assignee_hours": self.n_asg_hours})

    def _build_update_fields(self) -> None:
        self.upd_group = QGroupBox()  # State and Latest update are the update row's (release 5.337)
        g = QVBoxLayout(self.upd_group)
        g.setSpacing(12)
        self.u_due, self.u_deadline = DateField(), DateField()
        outer = g
        self.u_main = QWidget()  # Due, Deadline and the rest, behind the More fields chip (release 5.188, decision 861)
        g = QVBoxLayout(self.u_main)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(12)
        self.u_main.hide()
        outer.addWidget(self.u_main)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.addWidget(field("Due", self.u_due, "due"), 0, 0)
        grid.addWidget(field("Deadline", self.u_deadline, "deadline"), 0, 1)
        g.addLayout(grid)
        self.u_deadline_desc = QLineEdit()
        self.u_during = self._during_label(g)
        self.u_keydates = KeyDatesEditor()  # release 5.31: the task's key dates, to change, add to or take off
        self.u_keydates.changed.connect(self.refresh)
        self._u_keydates_were: list[KeyDateRow] = []
        self.u_more_button = QPushButton("More fields", objectName="moreLink")
        self.u_more_button.setIcon(icon("chevron-right"))
        self.u_more_button.clicked.connect(lambda: self._toggle_more(self.u_more, self.u_more_button))
        g.addWidget(self.u_more_button)
        self.u_more = QWidget()
        more = QGridLayout(self.u_more)
        more.setContentsMargins(0, 0, 0, 0)
        more.addWidget(field("Deadline description", self.u_deadline_desc, "deadlineDesc"), 20, 0, 1, 2)
        more.addWidget(self.u_keydates, 21, 0, 1, 2)
        self.u_leads = ChipPicker(self._people_options, "Search names and aliases", "Add “{}” to people")
        self.u_assignees = ChipPicker(self._people_options, "Search names and aliases", "Add “{}” to people")
        self.u_lead_hours, self.u_asg_hours = HoursField(), HoursField()
        u_week = lambda: self._week(self.u_calendar)  # noqa: E731
        self.u_lead_row = HoursRow(self.u_lead_hours, self._upd_length, lambda: len(self.u_leads.chips()), week=u_week)
        self.u_asg_row = HoursRow(self.u_asg_hours, self._upd_length, lambda: len(self.u_assignees.chips()), week=u_week)
        self.u_duration, self.u_calendar, self.u_length = self._length_fields()
        self.u_start, self.u_reminder, self.u_repeat = DateField(), DateField(), DateField()
        self.u_recurrence = QComboBox()
        self.u_recurrence.addItems(["No recurrence", *RECURRENCES])
        self.u_urgent, self.u_meeting, self.u_plant = QCheckBox("Urgent"), QCheckBox("Meeting"), QCheckBox("Plant event")
        self.u_repeat_field = field("Repeat until", self.u_repeat, "repeatUntil")
        reminder_field = field("Reminder", self.u_reminder, "reminder")
        self.u_reminder_late = reminder_note.watch(reminder_field, self.u_reminder, self.u_due, self.u_deadline)  # 5.335, 1643
        cells = [(field("Lead", self.u_leads, "leads"), 0, 0), (field("Assignees", self.u_assignees, "assignees"), 0, 1),
                 (field("Lead hours", self.u_lead_row, "hours"), 1, 0), (field("Assignee hours", self.u_asg_row), 1, 1),
                 (field("Start", self.u_start, "start"), 2, 0), (reminder_field, 2, 1),
                 (field("Recurrence", self.u_recurrence, "recurrence"), 3, 0), (self.u_repeat_field, 3, 1),
                 (self.u_urgent, 4, 0), (self.u_meeting, 4, 1), (self.u_plant, 5, 0)]
        for w, r, c in cells:
            more.addWidget(w, r, c)
        more.addWidget(self.u_length, 6, 0, 1, 2)
        self.u_refs_grid = QGridLayout()  # the reference fields' boxes (release 5.9), built by _sync_refs
        more.addLayout(self.u_refs_grid, 7, 0, 1, 2)
        self.u_refs: dict[str, QLineEdit] = {}
        self.u_more.hide()
        g.addWidget(self.u_more)
        g = outer
        self.changes_label = QLabel(objectName="hint")
        self.changes_label.setWordWrap(True)
        g.addWidget(self.changes_label)
        self.upd_heading = QLabel(objectName="heading")
        g.insertWidget(0, self.upd_heading)
        g.setContentsMargins(0, 12, 0, 0)
        self.upd_heading.setVisible(True)
        self.lower_layout.addWidget(self.upd_group)
        self._watch("upd", {"state": self.u_state, "current_status": self.update_line, "due": self.u_due, "deadline": self.u_deadline,
                            "deadline_desc": self.u_deadline_desc, "lead_hours": self.u_lead_hours, "assignee_hours": self.u_asg_hours,
                            "start": self.u_start, "reminder": self.u_reminder, "recurrence": self.u_recurrence, "repeat_until": self.u_repeat,
                            "urgent": self.u_urgent, "meeting": self.u_meeting, "plant_event": self.u_plant})
        for chips in (self.u_leads, self.u_assignees):
            chips.changed.connect(self.refresh)

    # ---- Duration and hours a day (release 5.46, decisions 189 to 191) ----
    def _length_fields(self) -> tuple[QLineEdit, QCheckBox, QWidget]:
        """A Duration box and its Runs through weekends tick, in a row of their own. A date worked out from them is worked out
        when the capture is saved, by the same rules as Edit task."""
        box = QLineEdit()
        box.setFixedWidth(64)
        box.setAccessibleName("Duration in days")
        box.setToolTip("How many days it takes. With one, changing Start or Due moves the block.")
        tick = QCheckBox("Runs through weekends")
        tick.setToolTip("Count every day, for its Due and where its hours land, not only workdays")
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(box)
        row.addWidget(QLabel("days", objectName="hint"))
        row.addSpacing(10)
        row.addWidget(tick)
        row.addStretch()
        wrap = field("Duration", holder)
        box.textEdited.connect(lambda _: self._length_edited())
        tick.toggled.connect(lambda _: self._length_edited())
        return box, tick, wrap

    def _length_edited(self) -> None:
        for row in (self.n_lead_row, self.n_asg_row, self.u_lead_row, self.u_asg_row):
            row.show_line()

    def _workdays(self) -> frozenset[int]:
        return workday_numbers(self.ctx.settings.workdays)

    def _week(self, tick: QCheckBox) -> int:
        """How many days make a week for h a week: the workdays in Settings, or 7 with Runs through weekends."""
        return week_of(workday_numbers(self.ctx.settings.workdays), tick.isChecked())

    def _new_length(self) -> int | None:
        """The new task's days. Start left at today is no Start, as saving has it."""
        start = self.n_start.value() if self.n_start.is_valid() else None
        due = self.n_due.value() if self.n_due.is_valid() else None
        return length_of(None if start == self.ctx.now().date().isoformat() else start, due, typed_days(self.n_duration), self._workdays(), self.n_calendar.isChecked())

    def _upd_length(self) -> int | None:
        t = self.ctx.model().tasks.get(self.task) if self.task else None
        start = self.u_start.value() if self.u_start.is_valid() else None
        if t is not None and not t.start and start == start_of(t).isoformat():
            start = None
        due = self.u_due.value() if self.u_due.is_valid() else None
        return length_of(start, due, typed_days(self.u_duration), self._workdays(), self.u_calendar.isChecked())

    @staticmethod
    def _during_label(g: QVBoxLayout) -> QLabel:
        """The line under a group's dates naming the plant event they fall in (release 5.9), filled by refresh."""
        label = QLabel(objectName="hint")
        label.setWordWrap(True)
        label.hide()
        g.addWidget(label)
        return label

    def _sync_refs(self) -> None:
        """One box per reference field named in Settings (release 5.9), under More fields in New task and Update.
        They're rebuilt when Settings changes the names; the More fields links name them."""
        names = list(self.ctx.settings.reference_fields)
        if names != getattr(self, "_ref_names", None):
            self._ref_names = names
            fields = self.__dict__.setdefault("_fields", {})
            for prefix, grid, boxes in (("new", self.n_refs_grid, self.n_refs), ("upd", self.u_refs_grid, self.u_refs)):
                for name in boxes:
                    fields.pop(f"{prefix}.ref:{name}", None)
                    self.touched.discard(f"{prefix}.ref:{name}")
                _drop(grid)
                boxes.clear()
                for i, name in enumerate(names):
                    boxes[name] = QLineEdit()
                    grid.addWidget(field(name, boxes[name], "references" if i == 0 else None), i // 2, i % 2)
                self._watch(prefix, {f"ref:{name}": box for name, box in boxes.items()})
        for button, words in ((self.n_more_button, ["urgent", "meeting", "key dates", "start", "reminder", "hours"]),
                              (self.u_more_button, ["people", "hours", "key dates", "start", "reminder", "recurrence", "urgent", "meeting"])):
            words += names
            button.setProperty("names", words)
        self._name_more()

    def _name_more(self) -> None:
        """The More fields links name what's behind them; for an item to make, not what its bubble has (release 5.337)."""
        for button in (self.n_more_button, self.u_more_button):
            words = list(button.property("names") or [])
            if button is self.n_more_button and not self.from_capture:
                words = ["reminder", "recurrence", *(w for w in words if w not in ("urgent", "key dates", "start", "reminder"))]
            if words:
                button.setText(f"More fields: {', '.join(words[:-1])} and {words[-1]}")

    def _show_during(self, m: Model) -> None:
        """Under New task's and Update's dates: each that falls in a plant event (release 5.9, M0028)."""
        today = self.ctx.now().date()
        for label, start, due, deadline, task_id, on in (
                (self.n_during, self.n_start, self.n_due, self.n_deadline, None, self._making()),
                (self.u_during, self.u_start, self.u_due, self.u_deadline, self.task, self._home_there())):
            text = timeline.during_text(m, [("Start", start.value()), ("Due", due.value()), ("Deadline", deadline.value())],
                                        today, task_id) if on else ""
            label.setText(text)
            label.setVisible(bool(text))

    def _watch(self, prefix: str, widgets: dict[str, QWidget]) -> None:
        """Note when the owner edits a field, so Parse and populate never overwrites it."""
        for key, w in widgets.items():
            name = f"{prefix}.{key}"
            if isinstance(w, DateField):
                w.edited.connect(lambda n=name, x=w.line: self._touch(n, x))
            elif isinstance(w, QLineEdit):
                w.textEdited.connect(lambda _=None, n=name, x=w: self._touch(n, x))
            elif isinstance(w, QPlainTextEdit):
                w.textChanged.connect(lambda n=name, x=w: self._touch(n, x))
            elif isinstance(w, QComboBox):
                w.activated.connect(lambda _=None, n=name, x=w: self._touch(n, x))
            elif isinstance(w, QCheckBox):
                w.clicked.connect(lambda _=None, n=name, x=w: self._touch(n, x))
        self.__dict__.setdefault("_fields", {}).update({f"{prefix}.{k}": w for k, w in widgets.items()})

    def _touch(self, name: str, widget: QWidget) -> None:
        if self._setting:
            return
        self.touched.add(name)
        set_filled(widget, False)
        self.refresh()

    # ================= showing and hiding =================
    def show_capture(self, task: str | None = None, mode: str | None = None, content: str | None = None, mods: bool = False,
                     agenda: list[str] | None = None, agenda_focus: bool = False, from_capture: str | None = None, meeting: bool = False,
                     keep: bool = False, meeting_name: str | None = None, title: str | None = None, as_meeting: bool = False,
                     pinned: bool = False, agenda_from: str | None = None, start_agenda: bool = False, fields: bool = True) -> None:
        """Open the window. ``mode`` says what for, since release 5.337 (decision 1688; it ticked a capture type before):
        "note" an ordinary open; "new_task" the cursor in the item box, asking for the name of an item under ``task``;
        "update" ``task`` the home and the cursor in the update line, its other fields open too unless it came with
        ``content``, for an agenda, or with ``fields`` off (a drop, a hotkey). ``agenda`` picks
        agenda targets under Add to agenda. ``from_capture`` starts Make it a task from an unfiled capture. ``meeting``
        turns on meeting notes (release 5.8), for the picked task's meeting. A pinned capture comes back in full, unless
        ``pinned`` asks for the small window (release 5.205, decision 911: the workspace's drop box), which opens without
        the full window showing first.

        From Today's meetings (release 5.127, the cold-eyes plan's decisions 491 and 492): ``meeting_name`` names the meeting
        notes' meeting, as if typed; ``title`` names the item to make, and ``as_meeting`` ticks its Meeting, as if clicked.
        ``agenda_from`` (release 5.223, decision 984) is the agenda a new meeting's notes work through: the person of a
        one-to-one, or the task a meeting under it is about. A command without one starts with none. ``start_agenda``
        (release 5.232, decision 983: Discussion or meeting from a meeting's row on Today, from Coming up, or from the
        Agendas view) writes the agenda's open items into the notes while they're empty, as Start from the agenda does.

        Every open starts empty, as closing files what the window held in Drafts (release 5.77, decision 333). While it's
        open, with something in it, a command for a task, a meeting, some text or Make it a task (``is_command``) puts that
        in Drafts first and starts afresh; the main hotkey, New task's, Update's and ``keep`` leave it as it is (decision 334).
        Since release 5.253 (decision 1155) the browse tool's and the wheels' commands come through the host, which gives
        a command to a window holding words only at four windows (``CaptureHost.open``), so this filing is the fourth's."""
        note = ""
        command = is_command({"keep": keep, "task": task, "from_capture": from_capture, "meeting": meeting, "content": content,
                              "title": title})
        if self.pinned:  # opened out again, not opened (release 5.322)
            usage_count.skip("capture.open")
        showing = self.isVisible() or (self.pinned and self.pin_window is not None and self.pin_window.isVisible())
        if command and showing and self.holds_draft() and self.file_draft():
            note = "Your other capture is in Drafts."
        self._close_pin()
        self._start_today()
        self._load_summary_types()
        self._names = None  # people and tasks may have changed in the browse tool
        self._sync_refs()  # and the reference fields, in Settings
        if command or agenda_from:
            self.agenda_from = agenda_from  # before the task and Meeting, so the panel shows the agenda it brings
        if from_capture:
            self.make_task_from(from_capture)
        else:
            if task:
                self.set_task(task)
            if meeting and not self.meeting_on:
                self.toggle_meeting(focus=False)
            if meeting_name and self.meeting_on:
                self.meet_name.setText(meeting_name)
                self._meet_name_typed, self.meet_day = True, ""
            if mode and not self.meeting_on:  # meeting notes are only notes (release 5.328)
                self.asked = mode if mode in ("new_task", "update") else ""
                self._sync_home()
            if mode != "new_task" and (mode or task or not keep):  # a name it was asking for: this open isn't for one
                self.task_box.stop_naming()
                self._sync_home()
            if title is not None:  # made already, under the task or asking what it goes under (release 5.337, decision 1688)
                links: list[dict] = [{"make": " ".join(title.split()), "kind": kinds.TASK}] if title.strip() else []
                self.task_box.set_chain([*links, *([{"task": self.task}] if self.task else [])], task_there=bool(self.task))
                self.by_hand = True
            if as_meeting:
                self.n_meeting.setChecked(True)
                self._touch("new.meeting", self.n_meeting)
            in_line = content is not None and mode == "update" and "\n" not in content.strip("\n") and self._home_there()
            if content is not None and in_line:  # "Done today: ", to go on from: the update's words (release 5.337)
                self.update_line.setText(content.strip("\n"))
                self.update_line.end(False)
                self.draft_dirty = True
            elif content is not None:
                self._set_plain(self.content, content)
                cursor = self.content.textCursor()
                cursor.movePosition(cursor.MoveOperation.End)
                self.content.setTextCursor(cursor)
            if agenda is not None:
                self.today_on = TODAY in agenda  # Today is its own button, beside the item box
                self.agenda.set_chips([calendar_scope.chip(self, x) for x in agenda if x != TODAY])
        self.error.hide()
        self.refresh()
        if mode == "new_task" and task and self.task and title is None and not self.meeting_on:
            self.task_box.start_under(self.task)  # its name asked for (decision 1688)
            self.refresh()
        elif mode == "update" and self._home_there():
            if fields and content is None and not agenda_focus and not agenda:
                self._set_fields_open(True)  # "Update…" names them: State, dates and the rest (decision 1678)
        self.show_mods(mods)
        if pinned:  # the small window alone (release 5.205): its text has the cursor, and the drafts' word is its line's
            self.pin()
            if note:
                self.pin_window.show_message(note)
        else:
            self._place()
            bring_to_front(self)  # restored if it was minimized (release 5.106, decision 405)
            words_in_notes = content is not None and not (mode == "update" and self.update_line.text())
            target = (self.mods.text if mods else self.agenda.edit if agenda_focus else self.meet_name if self._meet_name_first()
                      else self._opening_target(words_in_notes))
            target.setFocus()
            if target is self.task_box.edit:  # its list open too (decision 1680), once the window is placed
                QTimer.singleShot(0, self._open_box)
            if target is self.meet_name:  # a discussion's name as it started, selected so typing replaces it (release 5.241)
                self.meet_name.selectAll()
            if start_agenda:
                self._start_agenda()
        self.read_items()
        self._sync_drafts()
        if note:
            self.draft_label.setText(note)
        if self.host is not None:
            self.host.shown(self)  # the last-used window, and the one the next cascades from (decisions 1157 and 1160)

    def _opening_target(self, with_words: bool = False) -> QWidget:
        """Where the cursor starts when nothing else says (release 5.337, decision 1680): the item box, its list open; the
        notes once the home is said, in meeting notes, or with words put in them (``with_words``); the update line for an
        update; the title for Make it a task (its title read from the capture, to check)."""
        if self.from_capture:
            return self.title
        if self.meeting_on:
            return self.content
        if self.asked == "new_task" and not self.task_box.makes:  # it needs its name
            return self.task_box.edit
        if self.asked == "update" and self._home_there() and not with_words:
            return self.update_line
        return self.content if with_words or self.task_box.finished() else self.task_box.edit

    def _used(self) -> None:
        """This window, or its pinned window, was activated or pinned: the last-used window now (release 5.253, decision
        1157), which the hotkeys act on."""
        if self.host is not None:
            self.host.used(self)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._used()

    def open_with_hotkey(self, kind: str) -> None:
        """A command's own hotkey (mods log round 1, M0010 and M0020): "note", "new_task", "update" or "agenda", or
        "today" for a quick task on Today (round 2, M0039). Since release 5.337 (decision 1688) Note is an ordinary open, and
        New task opens on the item box. Update and Add to agenda need an item: with one in the window the cursor goes to the
        update line or the agenda box; with none the item box's list opens, and picking or making one goes there. While the
        window is open it keeps what it holds (decision 334); with meeting notes in it they only bring it forward (release
        5.328)."""
        if self.meeting_on:
            self.show_capture(keep=True)
            return
        if kind in ("note", "new_task"):
            self.show_capture(mode=kind, keep=True)
            if kind == "new_task":
                self.task_box.edit.setFocus()
            return
        if kind == "today":  # a quick task on Today (mods log round 2, M0039): Today on, the cursor in the item box
            self.open_quick_task()
            return
        agenda = kind == "agenda"
        if self._home_said():
            self.show_capture(mode="update", agenda_focus=agenda, keep=True, fields=False)
            if not agenda:
                self.update_line.setFocus()
            return
        self.show_capture(keep=True)
        self._after_pick = kind
        QTimer.singleShot(0, self.ask_task)  # once the window is placed, so the list opens under the item box (decision 1302)

    def open_quick_task(self) -> None:
        """Ctrl+Shift+D's command, the keyboard way to a quick task (release 5.99, the consolidation plan's decision 393),
        which the wheels' quick-task slots run too: the item box in quick mode with Today on (release 5.337, decision 1688),
        so an item made there with No parent is a quick task, under Quick tasks, and the box says so. Making one and picking
        Today by hand makes an ordinary new task on Today instead. With meeting notes in the window it only comes forward
        (release 5.328)."""
        if self.meeting_on:
            self.show_capture(keep=True)
            return
        self.show_capture(mode="new_task", agenda=[TODAY, *self.agenda.values()], keep=True)
        self.quick_mode = True
        self.refresh()
        self.task_box.edit.setFocus()
        QTimer.singleShot(0, self._open_box)

    def open_blank(self, mode: str | None = None) -> None:
        """The Capture wheel's blank capture window (release 5.41, decision 215), an ordinary open since release 5.77
        (decision 337): a capture open with something in it goes to Drafts first, and the window starts empty. Since
        release 5.253 the wheel comes through the host (``CaptureHost.blank``), which picks an empty window while there are
        fewer than four, so a capture goes to Drafts here only at four."""
        if self.pages.currentIndex() != 0:
            self.show_mods(False)
        showing = self.isVisible() or (self.pinned and self.pin_window is not None and self.pin_window.isVisible())
        moved = showing and self.holds_draft() and self.file_draft()
        if not self.holds_draft():  # a task picked and nothing else: nothing to keep, and the window is empty
            self.reset_draft()
        self.show_capture(mode=mode, keep=True)
        if moved:
            self.draft_label.setText("Your other capture is in Drafts.")

    def capture_selection(self, snap: object | None) -> None:
        """The Capture wheel's "Email or file" (release 5.42): the pinned window, with what's selected in the window you
        were in."""
        from docrepo.ui.selection_capture import capture_selection  # here, as it builds on this module

        capture_selection(self, snap)

    def _place(self) -> None:
        """Centred near the top of the screen the pointer is on; beside another capture window on screen, where the host
        says (release 5.253, decision 1160: where it is, or 32 px down and right of the last one shown)."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if self.expanded:  # most of the screen, for meeting notes
            self.setGeometry(area.adjusted(16, 16, -16, -16))
            return
        width = min(WIDTH, area.width() - 32)
        self.resize(width, self._fitting_height(area))
        at = self.host.where(self, self.size()) if self.host is not None else None
        if at is not None:
            self.move(at)
            return
        self.move(area.x() + (area.width() - width) // 2, area.y() + max(16, int(area.height() * 0.05)))

    def _fitting_height(self, area) -> int:
        """The window fits its content, up to most of the screen: since release 5.268 (decision 1306) the text's words too,
        as the content text's height follows them. Then the text scrolls: since release 5.282 the content text is held to
        the room the window has left (``ContentEdit.most``), so it scrolls itself and keeps its caret in view, where the
        window's page used to scroll instead, leaving the caret below it."""
        top = int(area.height() * 0.88)
        inner = self._inner_height()
        text = self.content
        room = top - inner
        if text.most is not None or room < 0:
            most = text.sizeHint().height() + room
            most = None if most >= text.words_height() else most
            if most != text.most:
                text.most = most
                text.updateGeometry()
                inner = self._inner_height()
        return min(top, max(self.least_height(), inner))

    def _inner_height(self) -> int:
        """The height the window's page and foot ask for, its layouts up to date."""
        self._settle_layouts()
        return self.scroll.widget().sizeHint().height() + self._footer.sizeHint().height() + 4

    def _settle_layouts(self) -> None:
        """The layouts from the text's frame up to the scroll area's page brought up to date, the innermost first, so the
        window measures the text's height as it is. Since release 5.282 the text takes the notes' spacing line by line as
        it's set (a draft, a capture's words), and its new height was found reaching the page (through the frame, the
        meeting's tabs and the columns) only on later turns of the event loop, after the window had measured."""
        page = self.scroll.widget()
        w = self.content.parentWidget()
        while w is not None:
            if w.layout() is not None:
                w.layout().activate()
            if w is page:
                break
            w = w.parentWidget()

    def least_height(self) -> int:
        """The window's least height (release 5.268, decision 1306, in place of 380 px): the top line, the update line,
        ``TEXT_LINES`` lines of text and the foot, measured."""
        m = self.body.contentsMargins()
        top = self.task_box.sizeHint().height()
        if not self.meeting_on:
            top += self.body.spacing() + self.update_row.sizeHint().height()
        return m.top() + top + self.body.spacing() + self.content.least_height() + m.bottom() + self._footer.sizeHint().height() + 4

    def _fit(self) -> None:
        """Grow or shrink to the content as its fields come and go, keeping the window's top where it is."""
        if self.expanded or not self.isVisible() or self.pages.currentIndex() != 0:
            return
        screen = self.screen() or QGuiApplication.primaryScreen()
        height = self._fitting_height(screen.availableGeometry())
        if abs(height - self.height()) > 8:
            self.resize(self.width(), height)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._arrange(self.width())
        popover = getattr(self, "fact_popover", None)
        if popover is not None and popover.is_open():  # it stays under its chip (release 5.188)
            popover.place()

    def _arrange(self, width: int) -> None:
        """Narrow, what Parse and populate found goes under the content text instead of beside it."""
        narrow = width < NARROW
        self.main_layout.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        if narrow:
            self.side.setMinimumWidth(0)
            self.side.setMaximumWidth(16_777_215)
        else:
            self.side.setFixedWidth(SIDE_WIDTH)
        tight = width < TIGHT
        if tight != self._tight:
            self._tight = tight
            self.today_button.setText("" if tight else "Today")
            self.today_button.setAccessibleName("Today")
            self.agenda.fit_widths(*(AGENDA_TIGHT if tight else (AGENDA_NARROW, AGENDA_WIDE)), calendar_scope.SCOPED_WIDTH)

    def toggle_expand(self) -> None:
        """Expand (F11, mods log round 2, M0046, M0048 phase 1): the content text fills the window, and the files, Copy
        prompt and the New task and Update fields fold away until it's turned off. Meeting notes, which expand, keep their
        files in view under the notes (release 5.135, decision 547)."""
        if self.pages.currentIndex() == 1:
            return
        self._set_expanded(not self.expanded)
        self.content.setFocus()

    def _set_expanded(self, on: bool) -> None:
        self.expanded = on
        if on and self.content.most is not None:  # expanded, the text isn't held to the usual window's room
            self.content.most = None
            self.content.updateGeometry()
        self.lower.setVisible(not self.expanded)
        self.content.setMinimumHeight(360 if self.expanded else 140)
        self.expand_button.setIcon(icon("collapse" if self.expanded else "expand"))
        tip(self.expand_button, "Back to the usual size" if self.expanded else "Expand the content text", "F11")
        self.refresh()
        if self.isVisible():
            self._place()

    # ---- meeting notes (release 5.8) ----
    def toggle_meeting(self, focus: bool = True) -> None:
        """Meeting notes (Alt+M): Expand, plus the meeting's name and its agenda. The task picked at the top decides the
        meeting (``save.meeting_case``). Files, folders, links, emails and pasted pictures are added as in any capture, and
        their rows stay in view under the notes (release 5.135): Save keeps them on the notes, on the meeting. A chain of tasks
        to make stays, on and off (release 5.328, decision 1616): Save makes it, then the meeting under its lowest."""
        if self.pages.currentIndex() == 1:
            return
        if self.from_capture:
            self._fail("Make it a task can't take meeting notes.", self.content)
            return
        given = self.task_box.fields_of(0)
        self.meeting_on = not self.meeting_on
        said = self.meeting_on and self._line_to_notes(self.update_row.words())
        self.agenda.set_scope(None)  # the agenda box's Outlook events off, its question put away (release 5.231)
        self.agenda_scope.cancel_ask()
        if self.meeting_on:
            self.today_on = False
            # An Outlook event picked for an item to make stays in the box, out of sight, for when they're turned off again.
            self.agenda.set_chips([c for c in self.agenda.chips() if self.task_box.makes and meetings.new_meeting_of(c.value)])
            self.agenda_ticks: dict[int, bool] = {}
            self._meet_name_typed, self.meet_day = False, ""
            self._fill_meet_name()
        self.item_bubble.store.carry(given)  # the lowest item to make's fields, where they're kept now (decision 1686)
        if self.expanded != self.meeting_on:
            self._set_expanded(self.meeting_on)
        meeting_start.follow(self)  # a regular meeting's notes start from its topics (release 5.260, decision 1099)
        self.error.hide()
        self._clear_found()
        self.read_items()
        if said:
            self.draft_label.setText(LINE_TO_NOTES)
        if focus:
            if self._meet_name_first():
                self.meet_name.setFocus()
                self.meet_name.selectAll()  # a discussion's name as it started, typed over (release 5.241, decision 1070)
            else:
                self.content.setFocus()

    def _line_to_notes(self, words: str) -> bool:
        """An update's words made the notes' first line, where there's no update for them any more: meeting notes, whose save
        is a note's, or an old draft's update beside its new task. The update line is empty after. False with no words. An
        ``@``, ``#`` or ``**`` in them is made inert, as a sorter's is: an update's words make nothing, so moved they don't."""
        if not words:
            return False
        self.update_line.clear()
        c = QTextCursor(self.content.document())
        c.insertText(_inert(words) + ("\n" if self.content.toPlainText().strip() else ""))
        self.draft_dirty = True
        return True

    def meeting_task(self) -> str | None:
        """The task that decides which meeting the notes go on (``save.meeting_case``): the picked one; none while the item box
        has tasks to make (release 5.328, decision 1616), as the new meeting goes under the lowest of those."""
        return None if self.task_box.makes else self.task

    def _meet_name_first(self) -> bool:
        """The name box takes the cursor: empty, or a new meeting's name as it started ("2026-12-03 Discussion"), not typed
        (release 5.241, decision 1070). A regular or one-off meeting's starts in the notes, as before."""
        return self.meeting_on and (not self.meet_name.text()
                                    or (not self._meet_name_typed and meeting_case(self.ctx.model(), self.meeting_task()) == "new"))

    def _fill_meet_name(self) -> None:
        """The meeting's name, unless you typed one: a regular meeting's by today's date ("2026-10-08 Business team meeting",
        release 5.216), a one-off's own, a new meeting's under a task that isn't a meeting by today's date and Discussion
        ("2026-12-03 Discussion", release 5.241, decision 1070) until you name it, as one under a task to make is (release
        5.328), else empty."""
        m, makes, task, today = self.ctx.model(), self.task_box.makes, self.meeting_task(), self.ctx.now().date()
        case = meeting_case(m, task)
        if not self._meet_name_typed:
            self.meet_name.setText(meetings.name_with_day(today, DISCUSSION) if makes else meeting_name(m, task, today))
        self.meet_name.setReadOnly(case == "oneoff")
        t = m.tasks.get(task) if task else None
        self.meet_what.setText(f"This time's meeting: a new subtask of {t.title}, In progress until you close it." if case == "regular" else
                               "This meeting, as it is." if case == "oneoff" else
                               f"A new meeting under {makes[0]}, which Save makes first, named by today's date until you name it." if makes else
                               f"A new meeting under {t.title}, named by today's date until you name it." if t else
                               "A new top-level meeting. Pick a task at the top to put it under one.")

    def _meet_typed(self, text: str) -> None:
        self._meet_name_typed = True
        if not text:
            self.meet_day = ""  # a past day's pick taken back (release 5.328)
        self.refresh()

    def _agenda_ticked(self, item_id: int, on: bool) -> None:
        self.agenda_ticks[item_id] = on
        self.refresh()

    def notes_agenda(self, m: Model) -> str | None:
        """The agenda the meeting notes work through (``save.meeting_agenda``): a picked meeting task's own, or, for a new
        meeting, the one its Today row brought (release 5.223, decision 984: a one-to-one's person, or the task it's
        under); else none."""
        return meeting_agenda(m, self.meeting_task(), self.agenda_from)

    def _show_agenda(self) -> None:
        """The agenda panel: the meeting's open agenda items, each ticked once it's discussed."""
        self.agenda_panel.setVisible(self.meeting_on)
        if not self.meeting_on:
            return
        m = self.ctx.model()
        meeting = self.notes_agenda(m)
        if meeting is None and not LOOK.show_help:
            self.agenda_panel.hide()
            return
        self.agenda_panel.show_agenda(m, meeting, m.open_items_for(meeting) if meeting else [], self._discussed)

    def _lands_where(self, m: Model) -> str:
        """Where on its item's page Save puts a note that's no capture (release 5.69; release 5.94's rule), as the end of
        "Save puts the notes on …": "" for its end, under today's heading. A heading of the note's that matches the page's
        last heading goes under it, and the sentence says so; one that matches a heading higher up goes at the end, and the
        sentence says that too."""
        content, formatted = self.content.value()
        typed = items.store(content.strip(), self.names(), formatted)
        lines = notes_page.note_markup(typed, formatted, own=self.task)
        _, _, landed = notes_page.place_note_where(m.pages.get(self.task, ""), lines, self.ctx.now().date())
        if not landed:
            return ""
        last = [x for x in landed if x.how == "under"]
        if last and len(last) == len(landed):
            return f", under {and_list([f'<b>{esc(x.words)}</b>' for x in last])}, the last heading there"
        higher = [x for x in landed if x.how == "end" and x.higher_up]
        aside = (f" ({and_list([f'a <b>{esc(x.words)}</b> heading' for x in higher])} {'is' if len(higher) == 1 else 'are'} higher up)"
                 if higher else "")
        return f", at the end of its notes{aside}"

    def _discussed(self, a: Any) -> bool:
        if a.id in self.agenda_ticks:
            return self.agenda_ticks[a.id]
        return items.discussed(self.reading, a.subject) if self.reading else False

    def _start_agenda(self) -> None:
        """On the day, the notes start from the agenda (release 5.232, decision 983): with meeting notes on, the notes
        empty and open items on the agenda they work through, the items are written in as Start from the agenda writes
        them. A regular meeting's own start (``meeting_start.follow``) has put them in already, so its notes aren't empty."""
        if not self.meeting_on or self.content.plain().strip():
            return
        m = self.ctx.model()
        target = self.notes_agenda(m)
        if target and m.open_items_for(target):
            self.start_from_agenda()

    def start_from_agenda(self) -> None:
        """Each open agenda item goes into the notes: a note on its own as an "Agenda:" line, then each task as a # heading."""
        m = self.ctx.model()
        target = self.notes_agenda(m)
        if not target:
            return
        have = {line.strip() for line in self.content.plain().split("\n")}
        add, refs = meeting_topics.agenda_lines(m, target)  # as a regular meeting's start writes them (release 5.260)
        self.ref_ids.update(refs)  # each heading names that very task
        add = [line for line in add if line not in have]
        if not add:
            self._fail("Every open item is in the notes already.", self.content)
            return
        cursor = self.content.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()  # one step of Ctrl+Z, the lines' spacing with them
        first = cursor.blockNumber()
        if self.content.toPlainText().strip():
            cursor.insertBlock(self.content.fresh_block(), QTextCharFormat())
            cursor.insertBlock(self.content.fresh_block(), QTextCharFormat())
        elif cursor.block().textList() is not None:
            self.content.leave_list(cursor.block())
        cursor.insertText("\n\n".join(add) + "\n")
        self.content.style_spacing(first)  # each line spaced as a line typed is (release 5.282)
        cursor.endEditBlock()
        self.content.setTextCursor(cursor)
        self.content.setFocus()
        self.read_items()

    # ---- items (release 5.8) ----
    def names(self) -> items.Names:
        if self._names is None:
            self._names = item_names(self.ctx.model(), self.ctx.settings, self.ref_ids)
        return self._names

    def read_items(self) -> None:
        """Read the content text's items again: the colours, the cards, the agenda and Save's line."""
        if not hasattr(self, "item_cards"):
            return
        self._items_timer.stop()
        if self.from_capture:
            self.reading = None
        else:
            self.reading = self._read()
            if self._follow_hash():
                self.reading = self._read()
            if self._follow_conversation():
                self.reading = self._read()
        self._highlighting = True
        try:
            self.highlighter.set_reading(self.reading)
        finally:
            self._highlighting = False
        if not self.item_cards.editing():
            home = self._home_name()
            follow = self._follow_up_home_name()
            self.item_cards.show_items(self.reading, None, lambda it: where_text(it, home, self.names(), self.reading, follow), self.names(),
                                       self._stripe)
            m = self.ctx.model()
            top = m.tasks[self.task].title if self.task in m.tasks else None
            self.item_cards.say_where(meeting_place.where_line(self))
            self.item_cards.show_chain(self.task_box.cards(top))  # the item box's items to make (release 5.268, decision 1305)
        cards = self.item_cards
        self.item_cards.setVisible(not self.from_capture and (bool(cards.cards or cards.unread_cards or cards.people_ticks or cards.before_notes
                                                                   or cards.chain_cards) or LOOK.show_help))
        self._show_agenda()
        self.side.setVisible(not self.item_cards.isHidden() or not self.agenda_panel.isHidden())
        self.refresh()

    def _read(self) -> items.Reading:
        """The content text's items, as Save will read them. The item box names an item to make (release 5.337, decision
        1682), so the text's first line is a line like any other."""
        m = self.ctx.model()
        makes = self.task_box.makes  # a chain's lowest item is the capture's, once Save makes it (release 5.268)
        own = self.task if self._home_there() else None
        return items.read(self.content.plain(), self.names(), self.ctx.now().date(), labels=self.ctx.parse_labels(m),
                          events=self.ctx.settings.event_words, home=bool(self.task) or bool(makes) or self.meeting_on,
                          new_task=False, overrides=self.item_ov, own=own)

    def _follow_hash(self) -> bool:
        """One # task in the content text fills the task picker, until a task is picked by hand; the # going, or a second
        # task, empties it again (the knowledge base's decision 28, release 5.32). True when the task changed."""
        if self.by_hand or self.meeting_on or self.from_capture or not self.reading or (self.task and not self.task_auto and not self.task_conv):
            return False
        m = self.ctx.model()
        named = [t for t in items.named_tasks(self.reading) if t in m.tasks and not m.tasks[t].discarded]
        want = named[0] if len(named) == 1 else None
        if want is None and self.task_conv:
            return False  # no one # task: the emails' conversation keeps its task (stage K8, decision 33)
        if want == self.task:
            if want and self.task_conv:  # the # names the conversation's own task: it's from the # now
                self.task_auto, self.task_conv = True, False
                return True
            return False
        self.task, self.task_auto, self.task_conv = want, bool(want), False
        self._sync_home()
        return True

    def _follow_conversation(self) -> bool:
        """An email whose conversation is filed to a task fills the task picker with that task, shown as "from
        conversation" (the knowledge base's stage K8, release 5.101, decisions 32 and 33). A task picked by hand, or one #
        task, wins over it; emails whose conversations follow different tasks fill nothing, and the picker names them. The
        rule is ``conversations.pick_emails``'s: since release 5.105 an email that's already captured counts with its own
        capture's task, and a reply whose conversation isn't known follows the email it answers. True when the task changed."""
        if self.by_hand or self.meeting_on or self.from_capture or self.task_auto or (self.task and not self.task_conv):
            self.conv_mixed = ()
            return False
        m = self.ctx.model()
        p = conversations.pick_emails(m, [e.row.email for e in self.files if e.row.email is not None])
        self.conv_mixed = tuple(m.tasks[t].title for t in p.mixed)
        self.conv_note = conversations.note(m, p)
        self.conv_closed = p.closed
        if p.task == self.task:
            return False
        self.task, self.task_conv = p.task, bool(p.task)
        self._sync_home()
        return True

    def split(self) -> list[CaptureDraft] | None:
        """The captures Save makes when several # tasks split this note (the knowledge base's decision 29, release 5.32),
        as save_capture's split_parts makes them, or None when it isn't split."""
        if self.task or self.task_box.makes or self.meeting_on or self.from_capture or not self.reading:
            return None
        if len(items.named_tasks(self.reading)) < 2:
            return None
        content, formatted = self.content.value()
        key = (content, formatted, tuple((id(e.row), e.row.section) for e in self.files))
        if key == getattr(self, "_split_key", None):  # refresh runs on each key pressed: the parts are read once per change
            return self._split_parts
        draft = CaptureDraft(content=content, formatted=formatted, files=self._all_rows())
        names, today = self.names(), self.ctx.now().date()

        def read(p: CaptureDraft) -> items.Reading:
            return items.read(p.lines(), names, today, home=bool(p.task), own=p.own_task())

        self._split_key, self._split_parts = key, split_parts(draft, read(draft), read)
        return self._split_parts

    def _cursor_section(self) -> str | None:
        """The # task whose section holds the text cursor: where a file added now goes, if several # tasks split the note
        (decision 30). Read afresh, as if no task were picked, so a # that's also the picked task counts."""
        box = self.pin_window.text if self.pinned and self.pin_window is not None else self.content
        reading = items.read(self.content.plain(), self.names(), self.ctx.now().date())
        # Every task the section's heading or note names, the section's own first (release 5.165, decision 767).
        return " ".join(items.section_tasks_at(reading, box.textCursor().blockNumber())) or None

    def _show_goes(self, parts: list[CaptureDraft] | None) -> None:
        """Each file's row says which captures of a split note it goes with, and its menu changes it (decision 30, and
        release 5.165's decision 767: a file outside any section goes with every task named)."""
        m = self.ctx.model()
        ids = [p.task for p in parts or [] if p.task]
        rows = [e.row for e in self.files]
        for e in self.files:
            if e.goes is None:
                continue
            e.goes.setVisible(bool(parts))
            if parts:
                where = goes_with(e.row, rows, ids)
                names = [m.tasks[t].title if t in m.tasks else "Unfiled" for t in where]
                e.goes.setText(f"→ {names[0] if len(names) == 1 else ' and '.join([', '.join(names[:-1]), names[-1]])}")
                e.goes.setToolTip("Several #tasks split this note into a capture per task. This goes with the ones shown, as one "
                                  "file on each task's page; click to change it.")

    def _goes_menu(self, entry: FileEntry) -> None:
        """The captures of a split note a file can go with: each #task's alone, every #task's, or the unfiled one."""
        menu = entry.goes.menu()
        menu.clear()
        m = self.ctx.model()
        ids = [p.task for p in self.split() or [] if p.task]
        now = goes_with(entry.row, [e.row for e in self.files], ids)
        choices: list[tuple[str, str | None, bool]] = [(m.tasks[t].title if t in m.tasks else t, t, now == [t]) for t in ids]
        if len(ids) > 1:
            choices.append(("Every #task", None, now == ids))
        choices.append(("Unfiled: the lines under no #task", items.UNFILED, now == [None]))
        for label, section, checked in choices:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(checked)
            action.triggered.connect(lambda _=False, section=section: self._set_goes(entry, section))

    def _set_goes(self, entry: FileEntry, section: str | None) -> None:
        """A file's captures picked by hand: one task's ID, None for every #task, or ``items.UNFILED``."""
        entry.row.section = section
        self.refresh()

    def _stripe(self, it: items.Item) -> str:
        """An item card's edge: the top-level task's colour of where it goes first (decision 9)."""
        m = self.ctx.model()
        for w in it.where:
            if w.kind == "task" and w.ref:
                return task_colour(m, w.ref)
            if w.kind == "home" and self.task:
                return task_colour(m, self.task)
        return tokens.colour("stroke_strong")

    def heading_task(self) -> str | None:
        """The task whose topic headings the heading list offers (decision 704): in Meeting notes the meeting's home task
        (decision 610), else the picked task; None with no task, or for a saved capture being looked at."""
        if self.from_capture or not self.task or self.task_box.makes:  # a chain's lowest isn't made yet (release 5.268)
            return None
        return follow_up_home(self.ctx.model(), self.task) if self.meeting_on else self.task

    def _heading_options(self, level: int, typed: str, under: str, own: list) -> topics.Listing:
        """The heading list's rows (release 5.156); since release 5.169 (decision 789) with the stock headings last, also
        before a task is picked. A saved capture being looked at gets none."""
        stock = [] if self.from_capture else self.ctx.settings.stock()
        return topics.options(self.ctx.model(), self.heading_task(), level, typed, under, own, stock=stock)

    def _follow_up_home_name(self) -> str | None:
        """In Meeting notes, where the follow-ups go, in words (release 5.142, decision 610): the meeting's home task, or since
        release 5.343 (decision 1736) that Save asks, when the meeting has no place. None outside Meeting notes."""
        if not self.meeting_on:
            return None
        if self.task_box.makes:  # the chain's lowest task to make (release 5.328, decision 1616)
            return self.task_box.makes[0]
        m = self.ctx.model()
        given = meeting_place.answer(self)  # said at a Save that then failed
        home = follow_up_place(m, self.task) or place_named(m, self.reading, self.task) or (given[0] if given else None)
        if given and not home:
            return "Quick tasks"
        return m.task(home).title if home and home in m.tasks else ASKED_AT_SAVE

    def _home_name(self) -> str:
        """What the items go under, in words: the meeting, the new task or the picked task."""
        if self.meeting_on:
            return self.meet_name.text().strip() or "the meeting"
        if self.from_capture:
            return f"“{self.title.text().strip()}”" if self.title.text().strip() else "the new task"
        if self.task_box.makes:  # the lowest item to make (release 5.268)
            return self.task_box.makes[0]
        t = self.ctx.model().tasks.get(self.task) if self.task else None
        return t.title if t else ""

    def _item_changed(self, key: str, what: str, value: Any) -> None:
        """A card's change: it stays, even when its line is edited later."""
        self.item_ov.setdefault(key, {})[what] = value
        if what == "off" or key == items.PEOPLE_KEY:  # a new person's tick (release 5.92) changes who the items are for
            self.read_items()
        else:
            self.refresh()

    def _go_line(self, n: int) -> None:
        block = self.content.document().findBlockByNumber(n)
        if block.isValid():
            cursor = self.content.textCursor()
            cursor.setPosition(block.position())
            self.content.setTextCursor(cursor)
        self.content.setFocus()

    def _ref_box(self) -> tuple[ContentEdit, RefPopup]:
        """The text box the @ and # list follows, and its list: the pinned window's own while pinned, where the full
        window's list can't show (release 5.32)."""
        if self.pinned and self.pin_window is not None:
            return self.pin_window.text, self.pin_window.ref_popup
        return self.content, self.ref_popup

    def _ref_list(self) -> None:
        """The @ or # list, while a name is being typed after one; and since release 5.144 (decision 620) the same list
        for a ``**label,`` or ``**agenda,`` sentence, of the names it takes."""
        if not hasattr(self, "ref_popup"):
            return
        box, popup = self._ref_box()
        cursor = box.textCursor()
        t = None
        box.file_links.follow()
        if box.file_links.showing():  # the list of files ``[[`` opened has the keys (release 5.324)
            popup.hide()
            self._typing = None
            return
        if not cursor.hasSelection() and not self.from_capture and box.hasFocus():
            t = items.typing(cursor.block().text()[:cursor.positionInBlock()], self.names())
            if t and self._pick_end == (id(box), cursor.blockNumber(), cursor.positionInBlock(), t.start):
                t = None  # right after a pick, whose name and space are what's "typed" (round 7's decision 326)
        options = items.options(t, self.names(), self.ctx.now().date()) if t else []  # the day: held meetings (release 5.238)
        cal = meetings.calendar_typed(t.q) if t and t.of == "agendas" else None
        if cal is not None:  # **agenda, cal …: Outlook's events (release 5.231, decision 981)
            options = self.agenda_scope.text_rows(cal)
        if not options:
            popup.hide()
            self._typing = None
            return
        popup.says_only = cal is not None and not any(isinstance(o, items.Option) for o in options)  # nothing to pick (5.231)
        tasks = t.sigil == "#" or t.of == "agendas"  # a list with tasks in it: their paths, marks and levels
        if tasks and cal is None:
            m = self.ctx.model()
            options = [replace(o, sub=path_text(m, o.ref) or "Top-level task") if o.ref in m.tasks and (t.sigil == "#" or not o.sub) else o
                       for o in options]
            if t.sigil == "#" and not t.q.strip():  # "#" alone: under Projects and Other top-level tasks (release 5.221, decision 992)
                options = projects_first(m, options)
        popup.subtasks = self._subtask_options if tasks and cal is None else None
        popup.task_info = self._task_mark if tasks else None  # each row's dot or ring (release 5.75)
        self._typing = t
        # Under the cursor, or above it where it wouldn't fit: in the window, or, for the pinned window's list, which is
        # a window of its own, on the screen. The list keeps itself in view as it changes size (release 5.65).
        rect = box.cursorRect(cursor)
        if popup is self.ref_popup:
            at = box.viewport().mapTo(self, rect.bottomLeft()) + QPoint(0, 3)
            above = box.viewport().mapTo(self, rect.topLeft()).y() - 3
        else:
            at = box.viewport().mapToGlobal(rect.bottomLeft()) + QPoint(0, 3)
            above = box.viewport().mapToGlobal(rect.topLeft()).y() - 3
        popup.show_options(options, at, above)

    def _subtask_options(self, task_id: str) -> list[items.Option]:
        """A task's subtasks that aren't closed, in the tree's order, for the # list's Right (release 5.65, decision 311),
        as the task list gives them (release 5.103). A parked one is there, as # finds parked tasks."""
        return subtask_options(self.ctx.model(), task_id, lambda k: k.state != "Closed" and not k.discarded)

    def _task_mark(self, task_id: str) -> tuple[bool, str] | None:
        """A task's mark in the # list (release 5.75, round 7's decisions 327 and 328), as the task list gives it."""
        return task_mark(self.ctx.model(), task_id)

    def _pick_ref(self, option: items.Option) -> None:
        """Put the picked name in, with a space after it; a picked one's ID is kept, ahead of names alike."""
        t = self._typing
        box, popup = self._ref_box()
        popup.hide()
        if not t:
            return
        cursor = box.textCursor()
        cursor.setPosition(cursor.position() - (cursor.positionInBlock() - t.start), QTextCursor.MoveMode.KeepAnchor)
        words = items.inserted(t, option)  # a value list's pick: @ for a person, # for a task (release 5.144, decision 622)
        key = items.remembered(t, option)
        if key:
            self.ref_ids[key] = option.ref
            self._names = None
        # Where the pick ends, and where its name starts, before it goes in: putting it in reads the list again (round 7's
        # decision 326). A list that opens there for the next thing, as a value list does after a ** list's pick, isn't this one.
        self._pick_end = (id(box), cursor.blockNumber(), t.start + len(words), t.start + len(t.lead))
        self._typing = None
        cursor.insertText(words)
        box.setTextCursor(cursor)
        self._ref_list()
        self.read_items()

    # ---- the draft keeps itself (release 5.8), in Drafts (release 5.77) ----
    def _draft_data(self) -> dict:
        """The capture's words and what it's on, as a draft's draft.json keeps them (with the rest of the form and the
        files, ``draft_ui.snapshot``)."""
        content, formatted = self.content.value()
        return {"saved": self.ctx.now().isoformat(timespec="seconds"), "task": self.task, "task_auto": self.task_auto, "task_conv": self.task_conv, "by_hand": self.by_hand,
                "types": sorted(self.types), "asked": self.asked, "title": self.title.text(),
                "content": content, "formatted": formatted, "meeting": self.meeting_on,
                "meeting_name": self.meet_name.text() if self._meet_name_typed else "", "refs": self.ref_ids,
                "meeting_day": self.meet_day,
                "quick": self.quick_mode, "start_day": self._start_day,
                # The item box's chain, the lowest first, and the words typed there and not picked (release 5.268, decision 1305).
                "chain": self.task_box.chain(), "task_words": self.task_box.words(),
                "naming": self.task_box.naming}  # a new item under the task, not named yet (release 5.337)

    def holds_draft(self) -> bool:
        """Whether the window holds something worth keeping as a draft (decision 333): a picked task alone isn't."""
        return draft_ui.holds_draft(self)

    def keep_draft(self, closing: bool = False) -> bool:
        """Every 30 seconds, and on closing: the capture goes to its folder in System\\Drafts, with its files, unless it
        holds nothing or hasn't changed since it was last kept. Returns whether it's kept there now. A file already in
        the folder isn't written again."""
        if not self.holds_draft():
            return False
        data, writes = draft_ui.snapshot(self)
        seen = json.dumps({k: v for k, v in data.items() if k != "saved"}, ensure_ascii=False, sort_keys=True, default=str)
        root = self.ctx.data_root
        if seen == self._kept and self.draft_id and (drafts.folder(root, self.draft_id) / drafts.DRAFT_JSON).exists():
            return True
        draft_id = self.draft_id or drafts.new_id(root, self.ctx.now())
        try:
            for stored, write in writes:
                path = drafts.file_path(root, draft_id, stored)
                if path is not None and not path.exists():
                    self.ctx.fs.makedirs(path.parent)
                    write(path)
            drafts.write(self.ctx.fs, root, draft_id, data)
        except Exception as e:  # noqa: BLE001 - Outlook's SaveAs can raise anything; the capture stays in the window
            log.warning("the capture wasn't kept as a draft: %s", type(e).__name__)
            self.draft_label.setText(f"The draft couldn't be kept ({type(e).__name__}).")
            return False
        self.draft_id, self._kept, self.draft_dirty = draft_id, seen, False
        if not closing:
            self.draft_label.setText(f"Draft kept at {self.ctx.now():%H:%M:%S}.")
        return True

    def file_draft(self) -> bool:
        """Put what the window holds in Drafts and empty the window (decisions 333 and 334). Returns False, leaving the
        window as it is, when it held nothing or couldn't be kept."""
        if not self.keep_draft(closing=True):
            return False
        log.info("capture filed in Drafts as %s", self.draft_id)
        self.draft_id, self._kept = None, None
        self.reset_draft()
        self.draft_label.setText(DRAFT_NOTE if LOOK.show_help else "")
        self._drafts_changed()
        return True

    def _closed(self) -> None:
        """The window, or the pinned window, closed: what it held goes to Drafts, without asking (decision 333)."""
        self._close_drafts_list()
        if self.holds_draft() and self.file_draft():
            usage_count.step("capture.unsaved")  # release 5.322
            self.ctx.notify("Kept in Drafts", "The capture window's Drafts button opens it.")
        elif not self.holds_draft():  # nothing worth keeping: the next open starts empty all the same (release 5.337)
            self.reset_draft()

    # ---- the Drafts list (decision 335) ----
    def _open_drafts(self) -> set[str]:
        """The drafts open in a window, left out of the Drafts list: this one's, and since release 5.253 (decision 1158)
        every capture window's."""
        if self.host is not None:
            return self.host.draft_ids()
        return {self.draft_id} if self.draft_id else set()

    def _drafts_changed(self) -> None:
        """A draft was filed, saved, opened or discarded here: every window's Drafts count follows (release 5.253, decision
        1158), this one's alone when it has no host."""
        if self.host is not None:
            self.host.drafts_changed()
        else:
            self._sync_drafts()

    def _sync_drafts(self) -> None:
        """The footer's Drafts button: how many there are, but those open in a window; hidden when there are none."""
        n = len(drafts.listed(self.ctx.data_root, but=self._open_drafts()))
        self.drafts_button.setText(f"Drafts {n}")
        self.drafts_button.setAccessibleName(f"Drafts: {n}")
        self.drafts_button.setVisible(n > 0)

    def show_drafts(self) -> None:
        """The Drafts button: the list, above it."""
        self._sync_drafts()
        if not drafts.listed(self.ctx.data_root, but=self._open_drafts()):
            self.draft_label.setText("There are no drafts. A capture closed before it's saved waits there.")
            return
        m = self.ctx.model()
        self._close_drafts_list()
        self._drafts_list = draft_ui.DraftsList(self, lambda: drafts.listed(self.ctx.data_root, but=self._open_drafts()),
                                                lambda t: m.tasks[t].title if t in m.tasks else "", self.ctx.now().date(),
                                                self.open_draft, self.discard_draft, self._undo_clear, self.draft_label.text)
        self._drafts_list.show_at(self.drafts_button)

    def _close_drafts_list(self) -> None:
        if self._drafts_list is not None:
            self._drafts_list.close()
            self._drafts_list = None

    def open_drafts(self) -> None:
        """The tray's Drafts…: the window, as it is or empty, with the list open."""
        if not self.isVisible():
            self.show_capture(keep=True)
        QTimer.singleShot(0, self.show_drafts)  # once the window is placed, so the list goes above its button

    def open_draft(self, draft_id: str) -> None:
        """A draft from the list, in the window. What the window held goes to Drafts first, so nothing is lost. A draft
        another capture window holds already (a list opened before it was taken) brings that window forward instead, so
        it's never open twice (release 5.253, decision 1158)."""
        other = self.host.holding(draft_id) if self.host is not None else None
        if other is not None and other is not self:
            self._close_drafts_list()
            self.host.forward(other)
            return
        if other is self:  # open here already
            self.show_capture(keep=True)
            return
        data = drafts.read(self.ctx.data_root, draft_id)
        if data is None:
            self.draft_label.setText("That draft can't be read any more.")
            self._sync_drafts()
            return
        swapped = self.holds_draft() and self.file_draft()
        if self.holds_draft():  # it couldn't be kept: the draft waits
            return
        self.reset_draft()
        lost = self._restore_draft(draft_id, data)
        usage_count.step("capture.draft")  # release 5.322
        self.draft_id, self._kept = draft_id, None
        log.info("draft %s opened", draft_id)
        self._drafts_changed()  # it leaves every window's list (decision 1158)
        self.show_capture(keep=True)
        if lost:
            self.draft_label.setText(f"Not everything came back: add {', '.join(lost)} again.")
        elif self._draft_said:
            self.draft_label.setText(self._draft_said)
        else:
            self.draft_label.setText("The capture you had is in Drafts." if swapped else "The draft is open. Saving it takes it out of Drafts.")

    def _restore_draft(self, draft_id: str, data: dict) -> list[str]:
        """A kept draft back in the window: its words, the rest of its form and its files. Returns what couldn't come back."""
        lost = draft_ui.restore_pictures(self, draft_id, data)  # before the words that draw them (release 5.255)
        self._restore_state(data)
        lost += draft_ui.restore_files(self, draft_id, data)
        text_links.settle(self.content)  # links to them, now that they're here (release 5.324)
        self.content.undo_starts_here()
        draft_ui.restore_transcript(self, draft_id, data)  # release 5.170 (decision 800)
        if not data.get("files") and data.get("file_names"):  # a draft set aside before release 5.77 kept no files
            lost += [str(n) for n in data["file_names"]]
        self.refresh()
        self.read_items()
        return lost

    def _restore_state(self, data: dict) -> None:
        """Everything but the files: the words, the task, the types and the rest of the form."""
        self._apply_draft({**data, "content": str(data.get("content") or "")})
        self._setting = True
        draft_ui.restore_form(self, data.get("form") or {}, updating="update" in (data.get("types") or []) and not (
            "new_task" in (data.get("types") or []) and "asked" not in data))
        self.today_on = bool(data.get("today"))
        self.touched = set(data.get("touched") or [])
        self._start_day = str(data.get("start_day") or self._start_day)
        self.item_ov = dict(data.get("item_ov") or {})
        self.agenda_ticks = {int(k): bool(v) for k, v in (data.get("agenda_ticks") or {}).items()}
        self.agenda_from = str(data["agenda_from"]) if data.get("agenda_from") else None  # release 5.223
        self.from_capture = data.get("from_capture")
        # A draft from before release 5.99 kept no "quick": then a new task on Today was a quick task, as it'd have saved.
        self.quick_mode = bool(data.get("quick", bool(data.get("today")) and "new_task" in (data.get("types") or [])))
        self._setting = False

    def discard_draft(self, draft_id: str) -> bool:
        """× in the list: the draft's folder moves to Done, with Undo in the footer for ten seconds (decision 338), and in the
        list, which stays open (release 5.333, decision 1635). Whether it was discarded."""
        try:
            done = drafts.finish(self.ctx.fs, self.ctx.data_root, draft_id)
        except OSError as e:
            self.draft_label.setText(f"The draft couldn't be discarded ({type(e).__name__}).")
            return False
        self._drafts_changed()

        def undo() -> None:
            if done:
                try:
                    drafts.bring_back(self.ctx.fs, self.ctx.data_root, done, draft_id)
                except OSError as e:
                    self.draft_label.setText(f"The draft couldn't come back ({type(e).__name__}). It's in System\\Drafts\\Done.")
                    return
            self._drafts_changed()
            self.draft_label.setText("The draft is back in Drafts.")

        self._offer_undo("Draft discarded.", undo)
        return True

    def _offer_undo(self, text: str, undo: Callable[[], None]) -> None:
        self._undo = undo
        self.draft_label.setText(text)
        self.undo_clear.show()
        self._undo_timer.start()

    def _undo_gone(self) -> None:
        self.undo_clear.hide()
        self._undo = None
        if self._drafts_list is not None:
            self._drafts_list.undo_gone()

    def _apply_draft(self, data: dict) -> None:
        """Put a kept draft back in the window."""
        m = self.ctx.model()
        self._setting = True
        task = data.get("task")
        self.task = task if task in m.tasks else None
        self.task_auto = bool(data.get("task_auto")) and self.task is not None
        self.task_conv = bool(data.get("task_conv")) and self.task is not None and not self.task_auto
        self.by_hand = bool(data.get("by_hand"))
        # The chain (release 5.268): a task that's gone is dropped from it, and the box asks Under which item? again.
        chain = data.get("chain")
        links = list(chain) if isinstance(chain, list) else []
        types, title = data.get("types") or [], str(data.get("title") or "").strip()
        naming = bool(data.get("naming"))
        old = "asked" not in data and not data.get("from_capture") and not data.get("meeting")  # from before release 5.337
        status = " ".join(str(((data.get("form") or {}).get("plain") or {}).get("u_status") or "").split())  # Latest update's box
        if status and self.task and status == " ".join(m.task(self.task).current_status.split()):
            status = ""  # the item's own words, not the owner's
        self._draft_said = ""
        if "new_task" in types and not data.get("from_capture") and "asked" not in data:
            # From before release 5.337 (decision 1689): a title makes a home to make, over the chain it was under. With no
            # title and nothing it was under picked, its words name it, as Save did.
            words = str(data["content"])
            words = markup.to_plain(words) if data.get("formatted") else words
            if not title and words.strip() and not self.task:
                title = title_from(self.ctx.conn, words.strip(), self.ctx.now(), self.ctx.settings)
            if title:
                links = [{"make": title}, *(links or [{"task": self.task}])]
                title = ""
            naming = not links and self.task is not None
        self.asked = str(data.get("asked") or "")
        self.task_box.set_chain(links, task_there=self.task is not None)
        if naming and self.task:
            self.task_box.task_id = self.task
            self.task_box.start_under(self.task)
        self.task_box.edit.setText(str(data.get("task_words") or ""))
        self.title.setText(title)
        self._sync_home()  # before the form, which says what of the home's was changed
        self.content.set_value(str(data["content"]), bool(data.get("formatted")))
        self.ref_ids = {str(k): str(v) for k, v in (data.get("refs") or {}).items()}
        if old and "update" in types and "new_task" in types and self.task and status:
            self._line_to_notes(status)  # the update's, not the new item's: a save makes one or the other now
            self._draft_said = f"This draft held an update to {m.task(self.task).title} too: its words are the notes' first line."
        elif old and "update" in types and "new_task" not in types and "note" not in types and not status:
            line = self.content.toPlainText().strip()
            if line and "\n" not in line and not self._text_rows():  # one line: the update itself; more stay the notes
                self.content.clear()
                self.update_line.setText(line)
        self._setting = False
        if data.get("meeting"):
            self.toggle_meeting(focus=False)
            if data.get("meeting_name"):
                self.meet_name.setText(str(data["meeting_name"]))
                self._meet_name_typed, self.meet_day = True, str(data.get("meeting_day") or "")

    def drop_if_untouched(self, task_id: str, opened_with: str) -> str:
        """Discussed's Undo (release 5.91): the Update capture it opened goes, if it's still as it was opened, on that task,
        with nothing typed or added. Returns "", or a sentence saying it stays because something was typed in it."""
        if not self.isVisible() or self.task != task_id:
            return ""
        held = [x for x in (self.update_line.text().strip(), self.content.toPlainText().strip()) if x]
        if held != [x for x in [opened_with.strip()] if x] or self.files or self.title.text().strip() or self.task_box.makes:
            return " The update you started stays open in the capture window."
        self.reset_draft()
        self.forget_draft()
        self._close_pin()
        self.hide()
        return ""

    def forget_draft(self) -> str | None:
        """Once the capture is saved or cleared, its draft is done: its folder moves to System\\Drafts\\Done (decision 336).
        Returns its name in Done, for Save's Undo (release 5.91), or None when there was none."""
        self.draft_dirty = False
        done = None
        if self.draft_id:
            try:
                done = drafts.finish(self.ctx.fs, self.ctx.data_root, self.draft_id)
            except OSError as e:
                log.warning("a finished draft's folder wasn't moved to Done: %s", type(e).__name__)
        self.draft_id, self._kept = None, None
        self.draft_label.setText(DRAFT_NOTE if LOOK.show_help else "")
        self._drafts_changed()
        return done

    def clear(self) -> None:
        """Clear: a fresh capture, and no draft (decision 338). In the new look, Undo in the footer brings it back for ten
        seconds, files and all."""
        self._file_rows()  # the description boxes into the rows
        state = {**self._draft_data(), "today": self.today_on, "touched": sorted(self.touched),
                 "item_ov": self.item_ov, "agenda_ticks": {str(k): v for k, v in self.agenda_ticks.items()}, "agenda_from": self.agenda_from,
                 "from_capture": self.from_capture, "form": draft_ui.form_of(self)}
        rows = [(e.row, e.src, e.line) for e in self.files]
        pictures = dict(self.in_text)  # the text's pictures (release 5.255)
        marked = dict(self.marked)  # and those marked up, with their originals' rows (release 5.256)
        self.reset_draft()
        self.forget_draft()
        if state["content"].strip() or state["title"].strip() or rows or state["chain"] or state["form"]["texts"]["update_line"].strip():

            def undo() -> None:
                self.reset_draft()
                self._put_pictures(pictures)
                self._restore_state(state)
                self.marked = marked  # before the rows, so an original's says what it is
                for row, src, line in rows:
                    self._add_file(row, src, line=line, focus=False)
                    draft_ui._fill(self, row)
                text_links.settle(self.content)  # links to them, now that they're back (release 5.324)
                self.content.undo_starts_here()
                self.draft_dirty = True
                self.draft_label.setText("Brought back.")
                self.refresh()
                self.read_items()
                self.content.setFocus()

            self._offer_undo("Cleared.", undo)

    def _undo_clear(self) -> None:
        """The footer's Undo: brings back what Clear cleared, or the draft just discarded."""
        undo, self._undo = self._undo, None
        self.undo_clear.hide()
        self._undo_timer.stop()
        if undo is not None:
            undo()

    def show_keys(self) -> None:
        """F1: every key, in one list (mods log round 2, M0036)."""
        KeyMapDialog(self, self.ctx.settings.hotkey, items.syntax_rows(self.names())).exec()  # with Settings' reference fields

    # ---- Alt and the topic's letter (mods log round 2, M0036) ----
    def go_notes(self) -> None:
        """Alt+N: the notes (release 5.337, decision 1681)."""
        if self.pages.currentIndex() == 0:
            self.content.setFocus()

    def go_item(self) -> None:
        """Alt+T: the item box, its list open while the home isn't said (decision 1681)."""
        if self.pages.currentIndex() == 0:
            self.ask_task()

    def go_update(self) -> None:
        """Alt+U: the update line; with no item to update, the item box, which says so (decisions 1675 and 1681)."""
        if self.pages.currentIndex() != 0 or self.meeting_on:  # meeting notes are only notes
            return
        if self.update_row.home or self.update_row.words():
            self.update_line.setFocus()
        else:
            self._fail("An update needs an item: pick or make one first.", self.task_box)

    def _alt_agenda(self) -> None:
        if self.pages.currentIndex() != 0:
            return
        if self._agenda_shown():
            self.agenda.edit.setFocus()
        else:
            self._fail("Meeting notes go on no agenda.", self.content)

    def _alt_today(self) -> None:
        if self.pages.currentIndex() == 0:
            self.set_today(not self.today_on)

    def set_today(self, on: bool) -> None:
        """Today, beside the item box (mods log round 2, M0037): on or off in one click. It acts on the home (release
        5.337, decision 1677): an item to make goes on it as it's made, one that's there at once, a note with none."""
        if on and not self._agenda_shown():
            self.today_button.setChecked(False)
            self._fail("Meeting notes don't go on Today.", self.content)
            return
        self.today_on = on
        self.error.hide()
        self.refresh()

    def _targets(self) -> list[str]:
        """The agenda targets Save puts the capture on: Today first, then the picker's."""
        if not self._agenda_shown():
            return []
        return [TODAY] * self.today_on + [x for x in self.agenda.values() if x != TODAY]

    def _quick(self) -> bool:
        """A quick task, under Quick tasks (mods log round 2, M0039): since release 5.99 (decision 393) only from Ctrl+Shift+D's
        command (``quick_mode``): one item to make, with no parent, that goes on Today. One made with Today ticked by hand is
        an ordinary new task on Today."""
        return (self.quick_mode and not self.task and len(self.task_box.makes) == 1 and not self.from_capture
                and TODAY in self._targets())

    # ---- pinned (mods log round 3, M0053, M0054) ----
    def toggle_pin(self) -> None:
        """F12 and the Pin hotkey: pin the capture, or bring the full window back."""
        if self.pinned:
            self.unpin()
        else:
            self.pin()

    def pin(self) -> None:
        """The capture as a small window at the bottom right, on top of the others, to drop files, emails and links on."""
        if self.pages.currentIndex() != 0:
            self.show_mods(False)
        if self.pin_window is None:
            from docrepo.ui.pin_window import PinWindow  # here, as it builds on this module

            self.pin_window = PinWindow(self)
        self._load_summary_types()
        self.pin_window.show_message("")
        self.pin_window.sync()
        self.pin_window.path.clear()
        self.pin_window.place()  # stacked above any other pinned window (release 5.253, decision 1160)
        self.pinned = True
        self._used()
        self.hide()
        self.pin_window.show()
        self.pin_window.raise_()
        self.pin_window.activateWindow()
        cursor = self.pin_window.text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)  # ready to add a line
        self.pin_window.text.setTextCursor(cursor)
        self.pin_window.text.setFocus()

    def unpin(self) -> None:
        """Back to the full window, on the same capture (the main hotkey, F12, or the pinned window's open button)."""
        self.show_capture(keep=True)

    def _close_pin(self) -> None:
        self.pinned = False
        if self.pin_window is not None:
            self.pin_window.hide()

    def hide_pinned(self) -> None:
        """Esc on the pinned window, or its ✕: it closes, and what it holds goes to Drafts, as the full window's do
        (release 5.77, decision 334)."""
        self._close_pin()
        self._closed()
        self.let_go_names()  # closed for good: no old Model kept while it waits (release 5.309)

    def show_mods(self, on: bool) -> None:
        self.pages.setCurrentIndex(1 if on else 0)
        if on:
            self.mods.refresh()
            self.mods.text.setFocus()
        else:
            self.content.setFocus()

    def closeEvent(self, event) -> None:  # noqa: N802 - the X hides it, never deleted (release 5.253); hideEvent files the draft
        event.ignore()
        self.hide()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Closing the window (X, Esc, Alt+F4, the main hotkey) files what it holds in Drafts, so the next open starts
        empty (decision 333). Not when it's pinned, which hides it for the pinned window, nor when it's minimized."""
        super().hideEvent(event)
        self.fact_popover.close_it(back=False)
        self.item_bubble.close_it(back=False)  # what was typed in it is the item's, before a draft is kept
        self.agenda_scope.cancel_ask()  # a question about an Outlook event never comes back over the next (release 5.231)
        if not event.spontaneous() and not self.pinned and not self._saving:
            self._closed()
            self.let_go_names()

    def let_go_names(self) -> None:
        """The window closed: its people and tasks (``names``) and its item cards' let go, so no old Model is kept while it
        waits (release 5.309, decision 1492); ``names`` reads them again when next asked, and the cards are given them at
        the next reading."""
        self._names = None
        if hasattr(self, "item_cards"):
            self.item_cards._names = None

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self.pages.currentIndex() == 1 and self.mods.editing:
                self.mods.cancel_edit()  # Esc first stops an edit, then goes back to the capture
            elif self.pages.currentIndex() == 1:
                self.show_mods(False)
            else:
                self.hide()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - files can be dropped anywhere on the window
        if kind := note_drag("enter", event.mimeData(), links=True):
            _accept_copy(event)
            self._drag_entered(kind, read_drop(event.mimeData(), links=True)[1])

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if read_drop(event.mimeData(), links=True)[0]:
            _accept_copy(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        note_drag("drop", event.mimeData(), links=True)
        kind, paths = read_drop(event.mimeData(), links=True)
        if kind:
            _accept_copy(event)
            self.zones.uncover()
            # Files the zones didn't take go by the half of the window they landed in, as the zones would.
            self.dropped(kind, paths, zone_at(self.width(), event.position().x()) if kind == "files" else "",
                         link_labels(event.mimeData()) if kind == "links" else None)

    def zone_dropped(self, zone: str, paths: list[str]) -> None:
        """Files dropped on one of the two zones (release 5.145): saved in DocRepo, or linked. Since release 5.255 (decision
        1108) the zone says only that: a drop whose point is over the content text puts each file's line there too."""
        self._place_at = self._text_spot(self.zones.dropped_at)
        if self._place_at is not None:  # the cursor goes where it was dropped, as a drop on the text puts it (release 5.32)
            c = self.content.textCursor()
            c.setPosition(self._place_at)
            self.content.setTextCursor(c)
        try:
            self.dropped("files", paths, zone)
        finally:
            self._place_at = None

    def _dropped_on_text(self, kind: str, paths: list[str], zone: str = "", names: Mapping[str, str] | None = None) -> None:
        """A drop that reached the content text itself, its cursor where it was dropped: files get their lines there
        (release 5.255)."""
        self._place_at = self.content.textCursor().position() if kind == "files" else None
        try:
            self.dropped(kind, paths, zone, names)
        finally:
            self._place_at = None

    def _text_spot(self, point: QPoint | None) -> int | None:
        """Where in the content text a drop at ``point`` (on the screen) lands, or None when it isn't over the text."""
        if point is None or not self.content.isVisible():
            return None
        here = self.content.viewport().mapFromGlobal(point)
        if not self.content.viewport().rect().contains(here):
            return None
        return self.content.cursorForPosition(here).position()

    def dropped(self, kind: str, paths: list[str], zone: str = "", names: Mapping[str, str] | None = None) -> None:
        """What a drop on the window, the content text or the pinned window brought: files, an Outlook email, web links,
        or files DocRepo can't read. Files dropped on Save in DocRepo are saved, any others linked (release 5.145,
        decision 627). ``names``: the words each link was dragged with (``link_labels``), which it's listed by (release
        5.204, decision 908), as a pasted link is."""
        if self.pin_window is not None:
            self.pin_window.show_message("")
        if kind == "files":
            self.add_paths(paths, saved=zone == SAVE)
        elif kind == "links":
            for url in paths:
                self.add_link_url(url, (names or {}).get(read_address(url).value, ""))
        elif kind == "outlook":
            # Outlook is asked only after its drag is over: asking during the drop can hang it (release 5.33).
            QTimer.singleShot(0, self._add_dropped_outlook)
        elif kind == "virtual":
            self._fail("These files come from a program that doesn't hand DocRepo a file it can read, such as a zip folder. "
                       "Save or extract them to a folder first, then drop them from there.", self.content)
        if self.pinned:
            self.pin_window.sync()
        if kind in ("files", "links"):
            self._come_forward()

    def take_selected(self, read: Callable[[], list[EmailItem]]) -> None:
        """An email dropped from Outlook that the Today view has read already (release 5.334, ``ui/today_drop.py``): added as
        ``dropped`` adds one, without asking Outlook again. ``read`` gives the emails, or raises what reading them did."""
        if self.pin_window is not None:
            self.pin_window.show_message("")
        self._add_dropped_outlook(read)
        if self.pinned:
            self.pin_window.sync()

    def _add_dropped_outlook(self, read: Callable[[], list[EmailItem]] | None = None) -> None:
        """An email dropped from Outlook, read through Outlook, then the window forward. The Outlook email hotkey leaves the
        keyboard in Outlook instead (release 5.33.1)."""
        held = len(self.files)
        self.add_outlook(read)
        if len(self.files) > held:
            usage_count.step("capture.attach")  # release 5.322
        self._come_forward()

    def _come_forward(self) -> None:
        """After a drop, the window it landed on comes forward, so typing goes into the description the cursor is in. A
        drop on Windows leaves the keyboard in the program the drag came from (round 7's decision 331, release 5.74)."""
        w = self.pin_window if self.pinned and self.pin_window is not None else self
        if w.isVisible():
            bring_to_front(w)

    def _drag_entered(self, kind: str, paths: list[str] | None = None) -> None:
        """A drag of an email from Outlook, or of a file only a program holds, puts up the cover with DocRepo's own drop
        target (release 5.33); a drag of files from File Explorer, the two zones (release 5.145, decision 627). Each on
        the pinned window while pinned. A web link gets neither: it's a link (decision 628)."""
        pinned = self.pinned and self.pin_window is not None
        if kind in ("outlook", "virtual"):
            (self.pin_window.drop_overlay if pinned else self.drop_overlay).cover(email=kind == "outlook")
        elif kind == "files":
            (self.pin_window.zones if pinned else self.zones).cover(list(paths or []))

    def take_drop(self, found: DropRead) -> None:
        """What DocRepo's own drop target took, after the drop (release 5.33): each email as its .msg, read without
        Outlook, and each other file (an attachment dragged from an email, a file in a zip folder) as its bytes. That
        file has no place on disk to link to, so it's saved, as an email's attachment is (release 5.145, decision 628)."""
        if self.pin_window is not None:
            self.pin_window.show_message("")
        emails, problems = [], list(found.problems)
        for item in found.items:
            if item.email:
                try:
                    emails.append(msg.read(item.data))
                except msg.MsgError as e:
                    problems.append(f"{item.name}: {e}")
            else:
                a = Attachment(item.name, size=len(item.data), data=item.data)
                self._add_file(FileRow(item.name, part=Part("attachment", item.name, a, size=len(item.data))), "dropped")
        if emails and found.outlook and self.ctx.settings.outlook_categories:
            try:  # where each is in Outlook, to mark it with its task when it's saved
                outlook.match_places(emails, outlook.selected_places())
            except outlook.OutlookError:
                pass  # Save says which couldn't be marked
        for n, email in enumerate(emails):
            self._add_email(email, focus=n == 0)
        if problems:
            self._fail("Not all of the drop could be read: " + "; ".join(problems) + ". Settings → Troubleshooting report has the details.",
                       self.content)
        if self.pinned:
            self.pin_window.sync()
        if found.items:
            self._come_forward()

    # ================= the draft =================
    def reset_draft(self) -> None:
        """Clear the window for a new capture."""
        self._setting = True
        self.task: str | None = None
        if hasattr(self, "item_bubble"):
            self.item_bubble.close_it(back=False, take=False)
        self.task_box.reset()  # no chain, nothing typed (release 5.268)
        self.where_answer: tuple | None = None  # Save's question about a meeting's follow-ups, answered (5.343; ui/meeting_place.answer)
        self._after_pick = None  # nor a hotkey's wait for a pick (decision 1304)
        # The task came from the content text's one # task, and follows it; by_hand: a task (or none) was picked by hand,
        # so the text no longer picks it (the knowledge base's decision 28, release 5.32).
        self.task_auto = False
        self.by_hand = False
        # The task came from the emails' conversation (stage K8, release 5.101): its tooltip, whether it's closed, and the
        # tasks named when the emails' conversations follow different ones.
        self.task_conv = False
        self.conv_note = ""
        self.conv_closed = False
        self.conv_mixed: tuple[str, ...] = ()
        self.from_capture: str | None = None
        self.today_on = False
        # Opened by Ctrl+Shift+D's command (release 5.99, decision 393): a new task on Today with no task picked is a quick task.
        self.quick_mode = False
        self.asked = ""  # nothing asked for (release 5.337)
        self._home_was = None
        self.touched: set[str] = set()
        self.files: list[FileEntry] = []
        for i in reversed(range(self.files_box.count())):
            w = self.files_box.itemAt(i).widget()
            if w:
                w.deleteLater()
        for w in (self.title, self.update_line, self.n_deadline_desc, self.u_deadline_desc, self.n_lead_hours, self.n_asg_hours, self.u_lead_hours, self.u_asg_hours,
                  self.n_duration, self.u_duration):
            w.clear()
        for row in (self.n_lead_row, self.n_asg_row, self.u_lead_row, self.u_asg_row):
            row.set_per_day(False)
        for box in (self.n_calendar, self.u_calendar):
            box.setChecked(False)
        for w in (self.content, self.summary, self.tabs.transcript):
            w.clear()
        if self.pin_window is not None:  # the same text, in a box of its own: its link being named is gone too (5.324)
            self.pin_window.text.file_links.reset()
        for d in (self.n_due, self.n_deadline, self.n_reminder, self.n_repeat, self.u_due, self.u_deadline, self.u_start, self.u_reminder, self.u_repeat):
            d.set_value(None)
        self._start_day = self.ctx.now().date().isoformat()  # an untouched Start's, today again at each open (``_start_today``)
        self.n_start.set_value(self._start_day)
        self.agenda.set_scope(None)  # the agenda box's Outlook events off, its question put away (release 5.231)
        self.agenda_scope.cancel_ask()
        for c in (self.n_labels, self.n_leads, self.n_assignees, self.u_leads, self.u_assignees, self.agenda):
            c.set_chips([])
        for box in (self.n_urgent, self.n_meeting, self.n_plant, self.u_urgent, self.u_meeting, self.u_plant):
            box.setChecked(False)
        self._sync_refs()
        for box in (*self.n_refs.values(), *self.u_refs.values()):
            box.clear()
        self.n_keydates.set_rows([])
        self.u_keydates.set_rows([])
        self._u_keydates_were = []
        self.n_inherit.setChecked(True)
        self.n_state.setCurrentText("Not started")
        self.n_waiting.reset()
        self.u_waiting.reset()
        self.n_recurrence.setCurrentIndex(0)
        self.same_all.setChecked(False)
        for w in self.__dict__.get("_fields", {}).values():
            set_filled(w.line if isinstance(w, DateField) else w, False)
        set_filled(self.title, False)  # the one field Parse and populate fills that isn't in _fields
        # Items and meeting notes (release 5.8)
        self.ref_ids: dict[str, str] = {}  # names picked from the @ and # lists, with their IDs
        self.item_ov: dict[str, dict[str, Any]] = {}  # the cards' changes, by item key
        self.captured_before: dict[int, tuple[str, str]] = {}  # an email a capture already holds (release 5.93), by the email
        if hasattr(self, "item_cards"):
            self.item_cards.show_captured_before([])
        self.agenda_ticks: dict[int, bool] = {}  # agenda items ticked or unticked by hand
        # The agenda a new meeting's notes work through, brought by a Today meeting's row (release 5.223, decision 984):
        # a person's or a task's ID. Kept when Meeting is unticked or another task picked; a fresh window drops it.
        self.agenda_from: str | None = None
        # A regular meeting's start (release 5.260, decision 1099; ``docrepo.ui.meeting_start``): the notes as it put them
        # in, while they're still only that; None once they're the owner's, or with none put in.
        self.topics_start: str | None = None
        # The pictures pasted in the content text (release 5.255, the design workspace's docs/mods/notes-tasks-plan.md,
        # release G, decision 1108): each one's PNG, by its name, the key of its line. Kept while the window's capture is,
        # so Undo can bring a line back; only those whose line is in the text are saved.
        self.in_text = {}
        # Where files dropped on the content text go in it (release 5.255): a position in the text, while a drop is added.
        self._place_at = None
        # The pictures marked up in the text (release 5.256, the notes plan's release H, step 5): each copy's name, and the
        # first picture's it was made from, whose row "<name> (original).png" goes with the capture while the copy's line
        # is in the text (``_sync_originals``).
        self.marked = {}
        self._originals_kept = {}
        self._names = None
        self._meet_name_typed = False
        # The past day a meeting was picked from with Another date…, its Start at Save (release 5.328); "" is today.
        self.meet_day = ""
        self.meet_name.clear()
        if self.meeting_on:
            self.meeting_on = False
            if self.expanded:
                self._set_expanded(False)
        self._setting = False
        self._show_summary(False)
        self._clear_found()
        self.error.hide()
        self.read_items()
        self._set_fields_open(LOOK.show_help)  # every new capture starts with its fields shut, unless hints are on (release 5.188)
        capture_facts.snapshot(self)

    def make_task_from(self, capture_id: str) -> None:
        """Make it a task: a new task from an unfiled capture. Saving creates it and files the capture to it."""
        from docrepo.captures import plain, read_content
        from docrepo.text import first_sentence, plain_text

        m = self.ctx.model()
        c = m.captures[capture_id]
        content = read_content(self.ctx.data_root, c) or ""
        self.reset_draft()
        self.from_capture = capture_id
        self._setting = True
        self.content.set_value(content, c.formatted)
        self._setting = False
        sentence = first_sentence(plain_text(plain(c, content) or ""), 400)
        title = parse_capture(sentence, "new_task", self.ctx.now().date(), self.ctx.parse_people(m), [], []).title if sentence else ""
        self.title.setText(title or c.title)
        self.refresh()

    def _start_today(self) -> None:
        """A new item's Start left as the window put it is today again, when the window, or a draft, is opened on a later day."""
        today = self.ctx.now().date().isoformat()
        if self.n_start.value() == self._start_day != today and "new.start" not in self.touched and not self.n_start.line.property("filled"):
            setting, self._setting = self._setting, True
            self.n_start.set_value(today)
            self._setting = setting
            self._start_day = today

    def set_task(self, task_id: str | None, auto: bool = False) -> None:
        """Pick the capture's task: by hand, or (``auto``) from the content text's one # task, which it then follows until
        a task, or none, is picked by hand (the knowledge base's decision 28, release 5.32)."""
        was = self.task_auto
        self.task_auto = auto and bool(task_id)
        self.by_hand = self.by_hand or not auto
        self.task_conv = False
        if task_id == self.task:
            if was != self.task_auto:
                self.refresh()
            return
        before, self.task = self.task, task_id
        self._sync_home()
        if self.meeting_on:  # another task picked: another meeting, and another agenda's ticks start afresh
            m = self.ctx.model()  # the same agenda keeps them: a one-to-one put under a task is still the person's (release 5.223)
            if not self.task_box.makes and meeting_agenda(m, before, self.agenda_from) != meeting_agenda(m, task_id, self.agenda_from):
                self.agenda_ticks = {}
            self._fill_meet_name()
            meeting_start.follow(self)  # its meeting's start, while the notes are empty or only the last one's (release 5.260)
        self._clear_found()
        self.error.hide()
        self.read_items()

    # ---- the home, and what the capture is (release 5.337, decisions 1668 to 1678) ----
    def _making(self) -> bool:
        """Whether the capture's home is a new item: one the item box makes, or one it's asking the name of, or Make it a
        task's. Never in meeting notes, whose home is the meeting."""
        return bool(self.from_capture) or (not self.meeting_on and (bool(self.task_box.makes) or self.task_box.naming))

    def _home_there(self) -> bool:
        """Whether the home is an item that's there."""
        return bool(self.task) and not self.meeting_on and not self._making()

    def _home_said(self) -> bool:
        """Whether there's a home of either kind."""
        return self._home_there() or self._making()

    @property
    def types(self) -> set[str]:
        """The capture's types, worked out from its home and what's filled in (decision 1668); never set."""
        return set(self._types_held if self._types_held is not None else self._worked_out_types())

    def _worked_out_types(self) -> set[str]:
        if self._making():
            return {"new_task"}
        if not self._home_there():
            return {"note"}
        out = set()
        if self._update_used():
            out.add("update")
        if self._notes_used():
            out.add("note")
        return out or {"note"}

    def _notes_used(self) -> bool:
        """The notes hold something: words, a file or a summary (decision 1668)."""
        return (bool(self.files) or bool(self.content.toPlainText().strip()) or bool(self._text_rows())
                or (not self.summary_field.isHidden() and bool(self.summary.toPlainText().strip())))

    def _update_used(self) -> bool:
        """For a home that's there: an update is in the window (decision 1673): words in the update line, a field or a key
        date that differs from the item's, someone waited on, or Today or an agenda picked."""
        return (bool(self.update_row.words()) or bool(self._targets()) or capture_waiting.is_waiting(self.u_state)
                or self.update_key_dates() is not None or bool(self.update_changes(self.ctx.model().tasks.get(self.task))))

    def _sync_home(self) -> None:
        """The Update fields filled from the home, when it's an item that's there: another one than last time, or the same
        one changed since elsewhere, where only what was changed here stays as it is (``refill_update``), so a note kept open
        never undoes what was done elsewhere (decision 1673: every home's fields are filled now, not only an update's)."""
        if not self._home_there():
            self._home_was = None
            return
        m = self.ctx.model()
        t, was = m.tasks.get(self.task), self._home_was
        if t is None or t is was:
            return
        if was is None or was.id != t.id:
            self.prefill()
        elif was != t or self._key_dates_of(m, t) != self._u_keydates_were:
            draft_ui.refill_update(self, was)
        else:
            self._home_was = t

    def _line_astray(self) -> bool:
        """Words in the update line with no item for them: the item was taken off (release 5.337)."""
        return bool(self.update_row.words()) and not self.meeting_on and not self._home_said()

    def _line_edited(self) -> None:
        """A key in the update line."""
        self.draft_dirty = True

    def _state_changed(self) -> None:
        """A State picked, or set by the window."""
        if not self._setting:
            self.draft_dirty = True
            self.refresh()
        else:
            self._sync_waiting()

    def _make_refusal(self, index: int, kind: str) -> str:
        """Why the item box can't make an item as ``kind`` (decision 1671), as ``tasks.create_task`` would refuse it: only the
        home has fields of its own, and one that recurs, or is a meeting, is never a project."""
        if index == 0 and kind == kinds.PROJECT and not self.meeting_on and (self.n_recurrence.currentIndex() > 0 or self.n_meeting.isChecked()):
            return tasks.NOT_A_PROJECT
        return ""

    @staticmethod
    def _key_dates_of(m: Model, t: Task) -> list[KeyDateRow]:
        return [KeyDateRow(kd.start, kd.end, kd.description, kd.plant, kd.deadline, bool(kd.done), kd.id) for kd in m.key_dates_of(t.id)]

    def prefill(self) -> None:
        """Fill State and the Update fields with the home's current values. The update line keeps its words: they're the
        owner's, and the item's own Latest update is its tooltip (release 5.337, decision 1674)."""
        if not self.task:
            return
        t = self.ctx.model().task(self.task)
        m = self.ctx.model()
        self._home_was = t
        self._setting = True
        self.u_state.setCurrentText(t.state)
        self.u_waiting.reset()
        self.u_due.set_value(t.due)
        self.u_deadline.set_value(t.deadline)
        self.u_deadline_desc.setText(t.deadline_desc or "")
        self.u_leads.set_chips([Chip(p, m.person_name(p)) for p in t.leads])
        self.u_assignees.set_chips([Chip(p, m.person_name(p)) for p in t.assignees])
        self.u_lead_row.set_stated(stated(t, "lead_hours"))
        self.u_asg_row.set_stated(stated(t, "assignee_hours"))
        self.u_duration.setText("" if t.duration is None else str(t.duration))
        self.u_calendar.setChecked(t.calendar_days)
        self.u_start.set_value(start_of(t).isoformat())
        self.u_reminder.set_value(t.reminder)
        self.u_recurrence.setCurrentText(t.recurrence or "No recurrence")
        self.u_repeat.set_value(t.repeat_until)
        self.u_urgent.setChecked(t.urgent)
        self.u_meeting.setChecked(t.meeting)
        self.u_plant.setChecked(t.plant_event)
        for name, box in self.u_refs.items():
            box.setText(t.references.get(name, ""))
        self._u_keydates_were = self._key_dates_of(m, t)
        self.u_keydates.set_rows(self._u_keydates_were)
        for key, w in self.__dict__.get("_fields", {}).items():
            if key.startswith("upd.") and w is not self.update_line:
                self.touched.discard(key)
                set_filled(w.line if isinstance(w, DateField) else w, False)
        self._setting = False
        capture_facts.snapshot(self)

    # ================= what Save will do =================
    def refresh(self) -> None:
        """Show the parts the home and what's filled in call for, and say what Save will do."""
        if not hasattr(self, "upd_group"):
            return
        self._sync_home()
        self._sync_routine()
        self._types_held = self._worked_out_types()  # once, however many ask for them while this draws
        try:
            self._refresh()
        finally:
            self._types_held = None

    def _sync_routine(self) -> None:
        """The Update hours rows told whether the home is routine before what differs from it is worked out: a routine task's
        rows hold no rate, so another home's rates read as changed until they were told (release 5.337)."""
        routine = self.u_recurrence.currentIndex() > 0
        for row in (self.u_lead_row, self.u_asg_row):
            if row.routine != routine:
                row.set_routine(routine)

    def _refresh(self) -> None:
        m = self.ctx.model()
        t = m.tasks.get(self.task) if self.task else None
        new, there = self._making(), self._home_there() and t is not None
        self._show_during(m)
        parts = self.split()
        self._show_task_box(m, t, new, parts)
        self._show_goes(parts)
        self.title_field.setVisible(bool(self.from_capture))
        self.content_field.property("label").setText("Notes" + (f"  <span style='color:{C.text2}'>becomes the new task's description</span>"
                                                                if self.from_capture else ""))
        off = new and not self.from_capture  # an item to make is filled in on the item (decision 1682)
        if self.parse_button.isEnabled() == off:
            self.parse_button.setEnabled(not off)
            tip(self.parse_button, PARSE_OFF if off else "Parse and populate: fill the fields from the content text", "" if off else "Alt+P")
        self.new_group.setVisible(new)
        makes = self.task_box.makes
        above = makes[1] if len(makes) > 1 else t.title if t else ""
        self.new_heading.setText(f"New item under {above}" if above else "New top-level item")
        inherited = [name for name, _ in m.labels_of(t.id)] if t else []
        self.n_inherit_row.setVisible(bool(t))
        self.n_inherited.setText(("Inherited: " + ", ".join(inherited) if inherited else "The parent has none.") if self.n_inherit.isChecked() else "")
        self.n_repeat_field.setVisible(self.n_recurrence.currentIndex() > 0)
        changes = self.update_changes(t) if there else {}
        opened = there and (self.fields_open or self._more_changed(changes))
        self.upd_group.setVisible(opened)
        for routine, rows, length, showing in ((self.n_recurrence.currentIndex() > 0, (self.n_lead_row, self.n_asg_row), self.n_length, new),
                                               (self.u_recurrence.currentIndex() > 0, (self.u_lead_row, self.u_asg_row), self.u_length, opened)):
            for row in rows:  # a routine task has no Duration or rate (release 5.46)
                if showing or row.routine != routine:  # a hidden group's rows are told only of a change: their lines are
                    row.set_routine(routine)  # brought up to date when the group shows, which is a refresh (release 5.307)
            length.setVisible(not routine)
        if t:
            self.upd_heading.setText(f"Update {t.title}")
        self.u_repeat_field.setVisible(self.u_recurrence.currentIndex() > 0)
        shown = self._agenda_shown()
        what = "the new item" if new else t.title if there else "this note"
        self.today_button.setEnabled(shown)
        self.today_button.setChecked(self.today_on and shown)
        self.today_button.setToolTip(f"Put {what} on Today (Alt+D)" if shown else "Meeting notes don't go on Today")
        self.agenda.setEnabled(shown)
        self.agenda.setToolTip(f"Put {what} on a meeting's, a task's or a person's agenda (Alt+A). "
                               "A meeting already held shows when you type its name." if shown else  # release 5.238, decision 1049
                               "Meeting notes go on no agenda")
        # Meeting notes keep their files in view while expanded (release 5.135, decision 547): they're the notes' own.
        files_folded = self.expanded and not self.meeting_on
        if self.expanded:
            folded = [f"{len(self.files)} file{'s' if len(self.files) != 1 else ''}"] * (bool(self.files) and files_folded) + ["Copy prompt and the summary"]
            folded += ["the new item's fields"] * new + ["the update's fields"] * opened
            self.folded.setText(f"While expanded, {and_list(folded)} {'are' if len(folded) > 1 else 'is'} folded away. "
                                + ("Files you add are listed under the notes. " if self.meeting_on else "Drop files on the window as usual. ")
                                + "F11 brings them back.")
        self.folded.setVisible(self.expanded)
        self.files_area.setVisible(bool(self.files) and not files_folded)
        self.files_label.setVisible(bool(self.files))
        self.same_all.setVisible(sum(e.desc is not None for e in self.files) > 1)
        self._apply_same_all()  # the placeholders name the task, or the meeting
        case = meeting_case(m, self.meeting_task()) if self.meeting_on else ""
        # Where saved files go (release 5.145, decision 630): "Saved files go in Pump trial's Files folder."
        where = ("go in the meeting's Files folder, once Save makes the meeting" if case in ("regular", "new") else
                 "go in the new item's Files folder" if new else f"go in {t.title}'s Files folder" if t else
                 "stay in the capture's own folder until it's filed, then go in its task's Files folder")
        # Rows that are or can be saved: a link or a folder alone has nothing to go in a Files folder.
        has_files = any(e.switch is not None and e.row.keep and (e.switch.saved() or not e.switch.fixed) for e in self.files)
        self.files_line.setText(f"Saved files {where}." if has_files else "")
        self.files_line.setVisible(has_files)
        self.files_help.setVisible(has_files)
        parts = [(k.replace('_', ' '), v) for k, v in changes.items() if k != "references"] + list(changes.get("references", {}).items())
        changed = list(changes)
        if there and self.update_key_dates() is not None:  # release 5.31
            changed.append("key_dates")
            parts.append(("key dates", f"{len(self.u_keydates.rows())} in all"))
        self.changes_label.setText(
            "History: " + "; ".join(f"{k} → {self._short(v)}" for k, v in parts)
            if parts else "Prefilled with the task's current values. Each change goes into its history.")
        self.does.setText(self._does(m, changed))
        if self.from_capture:
            self.does.setText(f"Save creates {'a subtask under <b>' + esc(t.title) + '</b>' if t else 'a top-level task'} from "
                              f"{self.from_capture}, with this content text as its description, and files {self.from_capture} to it. "
                              "The capture's own text stays as it was.")
        # Meeting notes (release 5.8): the meeting's name takes the update line's place.
        self.meeting_title.setVisible(self.meeting_on)
        self.meeting_row.setVisible(self.meeting_on)
        self.meet_pick.sync()  # its calendar button (release 5.272)
        self.update_row.setVisible(not self.meeting_on)
        self.update_row.sync(TO_MAKE if new else THERE if there else NONE, t.current_status if there else "", self.fields_open)
        for w in (self.today_button, self.agenda, self.agenda_divider):
            w.setVisible(not self.meeting_on)
        self.content.setPlaceholderText(MEETING_PLACEHOLDER if self.meeting_on else CONTENT_PLACEHOLDER)
        self.tabs.set_on(self.meeting_on and not self.from_capture, self.summary_field, self.summary, self.lower_layout)
        self.meet_what.setVisible(self.meeting_on)
        self.meeting_button.setChecked(self.meeting_on)
        self.meeting_button.setEnabled(not self.from_capture)
        self.content_field.property("label").setText("Discussion or meeting notes" if self.meeting_on else self.content_field.property("label").text())
        self.content_hint.setText(
            f"The content text of {self.from_capture}. It stays in that capture." if self.from_capture else
            "Each line with an operator becomes an entry when you save: @Tom a task for Tom, #Rigging plan a note on it, **closed, an update, "
            "**decision, a decision. Type @ or # for a list. Drop files or Outlook emails anywhere on this window: they go with the notes."
            if self.meeting_on else
            "Type or paste. Drop files or Outlook emails anywhere on this window. Start with “Closed.” or another state for a quick update. "
            "@, # and ** make entries (Save makes, on the right).")
        # The facts as chips (release 5.188): the popover closes first if its field's block is no longer showing.
        if not hasattr(self, "fact_popover"):
            return
        if self.fact_popover.is_open():
            key = self.fact_popover.key
            if (key.startswith("new.") and not new) or (key.startswith("upd.") and not there):
                self.fact_popover.close_it(back=False)
        self._sync_covered()
        self.task_box.follow_fields()
        self.fact_chips.show_facts(capture_facts.facts(self))
        self._show_found_box()
        self._fit_timer.start()
        if self.pinned:
            self.pin_window.sync()

    def _show_task_box(self, m: Model, t: Task | None, new: bool, parts: list[CaptureDraft] | None) -> None:
        """The item box's words, where the task button's were (release 5.268, decision 1304): the home's path as crumbs, then
        "from #" or "from conversation"; with none, the words for no item as its placeholder (release 5.337, decision 1667)."""
        ids = m.chains_of(t.id)[0] if t else []
        path = [m.task(x).title for x in ids]
        tints = [kinds.PROJECT if kinds.is_project(m.task(x)) else kinds.COLLECTION if kinds.is_collection(m.task(x)) else kinds.TASK for x in ids]
        note = ("from #" if self.task_auto else "from conversation, closed" if self.task_conv and self.conv_closed else
                "from conversation" if self.task_conv else "") if t else ""
        none = ("Name the quick task: it goes under Quick tasks" if self.quick_mode and not self.from_capture
                else "No parent: a new top-level task" if self.from_capture
                else "No item: split by #task" if parts else
                f"No item: these emails belong to {' and '.join(self.conv_mixed)}, so pick the item" if self.conv_mixed
                else "No item: keep it unfiled")
        kind = "update" if self._after_pick or (self.asked == "update" and not t) else "new_task" if self.from_capture else "note"
        ghost = (self.title.text().strip() or "the new task") if self.from_capture else None
        self.task_box.show_task(t.id if t else None, path, note, none, kind, quick=self.quick_mode, ghost=ghost,
                                make=not self.from_capture,
                                tip=self.conv_note if t and self.task_conv else "", path_kinds=tints)

    @staticmethod
    def _short(value: Any) -> str:
        text = ", ".join(w.name if isinstance(w, Who) else str(w) for w in value) if isinstance(value, list) else "none" if value in (None, "") else str(value)
        return text if len(text) <= 40 else text[:40] + "…"

    def _agenda_shown(self) -> bool:
        """Today and the agendas act on the home, whichever it is, or on a note with none (release 5.337, decision 1677);
        meeting notes go on neither."""
        return not self.meeting_on

    def _does(self, m: Model, changed: list[str]) -> str:
        """The Save line: the home, then what's made (release 5.337, decision 1689). ``changed``: the update's fields that
        differ from the item's, by ``update_changes``' names."""
        t = m.tasks.get(self.task) if self.task else None
        name = f"<b>{esc(t.title)}</b>" if t else ""
        # The items each line with an operator makes (release 5.8).
        its = [it for it in self.reading.items if it.on] if self.reading and not self.from_capture else []
        in_row = self.item_cards.in_row(its)  # a tile's Due and Today are its row's, not counted apart (release 5.248)
        its = [it for it in its if it.key not in in_row]
        counts = [f"{n} {label.lower()}{'s' if n > 1 else ''}" for k, label in items.KIND_NAMES.items() if (n := sum(it.kind == k for it in its))]
        items_text = f" From its entries it makes {and_list(counts)}." if counts else ""
        if self.meeting_on:
            asks = self._box_asks()  # words not picked, or a chain's top still to say (release 5.328)
            if asks:
                return asks
            makes = self.task_box.makes
            case, typed = meeting_case(m, self.meeting_task()), self.meet_name.text().strip()
            meeting = f"<b>{esc(typed)}</b>" if typed else "the meeting (name it first)"
            target = self.notes_agenda(m)  # a new meeting's too, when its row brought one (release 5.223)
            done = sum(self._discussed(a) for a in m.open_items_for(target)) if target else 0
            held = held_text(self._all_rows())  # the notes' files go with them, on the meeting (release 5.135)
            with_files = f", with {held}" if held else ""
            day = held_day(self.meet_day, self.ctx.now().date())  # picked from a past day (release 5.328)
            stays = (f"starting {long_date(day, self.ctx.now().date())}, " if day else "") + "In progress until you close it"
            return (f"Save keeps these notes on {name}{with_files}." if case == "oneoff" else
                    f"Save makes {len(makes)} item{'s' if len(makes) > 1 else ''}, then {meeting}, a meeting under <b>{esc(makes[0])}</b>, "
                    f"{stays}, and keeps these notes on it{with_files}." if makes else  # decision 1616
                    f"Save makes {meeting}, a meeting {'under ' + name if t else 'at the top level'}, {stays}, and keeps "
                    f"these notes on it{with_files}.") + items_text + (f" {done} agenda item{'s close' if done > 1 else ' closes'} as Discussed." if done else "")
        asks = self._box_asks()
        if asks:
            return asks
        if self._line_astray():
            return LINE_ASTRAY
        if self.task_box.makes:
            return self._chain_does(m, items_text)
        split = self.split()
        if split:
            said = []
            for p in split:
                held = held_text(p.files)
                if p.task and not held:  # text alone is no capture: it goes on the task's page (release 5.69)
                    said.append(f"a part on the notes of <b>{esc(m.task(p.task).title)}</b>")
                elif p.task:
                    said.append(f"a note on <b>{esc(m.task(p.task).title)}</b> with {held}")
                elif p.words().strip():
                    said.append("an unfiled note with the lines under no #task" + (f" and {held}" if held else ""))
                else:
                    said.append(f"an unfiled note with {held}")
            agenda_text = " Each goes on the agenda you picked." if self._targets() else ""
            # A note on a part's own task is its text, not an item: the parts' items are counted, not the whole text's.
            names, today = self.names(), self.ctx.now().date()
            its = [it for p in split for it in items.read(p.lines(), names, today, home=bool(p.task), own=p.own_task()).items if it.on]
            counts = [f"{n} {label.lower()}{'s' if n > 1 else ''}" for k, label in items.KIND_NAMES.items() if (n := sum(it.kind == k for it in its))]
            return (f"Save splits this by #task: {and_list(said)}.{agenda_text}"
                    + (f" From their entries it makes {and_list(counts)}." if counts else ""))
        on = self._targets_text(m)
        if not t or self.from_capture:
            return (f"Save puts this note on {on}." if on else "Save keeps this as an unfiled capture, to file later.") + items_text
        line, others = bool(self.update_row.words()), [k for k in changed if k != "current_status"]
        state = "state" in others or capture_waiting.is_waiting(self.u_state)
        more = len([k for k in others if k != "state"])
        fields = ["its State"] * state + [f"{more} {'more ' if state else ''}field{'s' if more > 1 else ''}"] * bool(more)
        go = "go" if len(fields) > 1 or more > 1 else "goes"
        if self._notes_used():
            held = held_text(self._all_rows())
            words = bool(self.content.toPlainText().strip()) or not held
            alone = words and not held and "update" not in self.types and not self.summary.toPlainText().strip()
            what = and_list(["the update"] * line + ["the notes"] * words + [held] * bool(held))
            # Text alone is no capture (release 5.69, the notes workspace plan's decision 345): where on the page it lands.
            said = f"Save puts {what} on {name}{self._lands_where(m) if alone else ''}."
            if fields:
                said += f" {and_list(fields)[0].upper()}{and_list(fields)[1:]} {go} into its history."
        elif line and not fields:
            said = f"Save puts the update on {name}."
        elif fields:
            fields = ["the update"] * line + fields
            said = f"Save updates {name}: {and_list(fields)} {'go' if len(fields) > 1 else go} into its history."
        elif on:
            return f"Save puts {name} on {on}." + items_text
        else:
            said = f"Nothing to save on {name} yet: an update, or notes."
        return said + (f" It also puts it on {on}." if on else "") + items_text

    def _targets_text(self, m: Model) -> str:
        """Today and the agendas picked, in words; "" with none."""
        targets = self._targets()
        others = [f"<b>{esc(meetings.target_label(m, x))}</b>" for x in targets if x != TODAY]
        return " and ".join(["<b>Today</b>"] * (TODAY in targets) + [f"the agenda of {and_list(others)}"] * bool(others))

    def _box_asks(self) -> str:
        """The Save line while the item box waits for something: words typed and not picked, a new item with no name yet, or
        one still to say what it goes under; else ""."""
        box = self.task_box
        if box.words() and not box.edit.hasFocus():
            return f"“{esc(box.words())}” isn't picked: Enter in the item box picks it."
        if box.naming and not self.meeting_on:
            m = self.ctx.model()
            return f"Name the new item under <b>{esc(m.task(self.task).title)}</b>. Backspace: no new item." if self.task in m.tasks else ""
        if box.asking():
            return f"Still to say what “{esc(box.makes[-1])}” goes under. Enter with nothing typed: top level."
        return ""

    def _chain_does(self, m: Model, items_text: str) -> str:
        """The Save line for a home to make (decisions 1672 and 1689): the notes and the update on it and how many items the
        box makes, or, with neither yet, what it is and where it goes."""
        box, t = self.task_box, m.tasks.get(self.task) if self.task else None
        n, name = len(box.makes), f"<b>{esc(box.makes[0])}</b>"
        what = ["the update"] * bool(self.update_row.words()) + ["the notes"] * self._notes_used()
        if what:
            said = f"Save puts {and_list(what)} on {name}. It makes {n} item{'s' if n > 1 else ''} from the item box."
            if self._quick():
                said += " It's a quick task, under <b>Quick tasks</b> until you put it under its real task."
        elif self._quick():
            said = f"Save makes {name}, a quick task, under <b>Quick tasks</b> until you put it under its real task."
        else:
            above = box.makes[1] if n > 1 else t.title if t else ""
            said = f"Save makes {name}, {kinds.a_kind(box.kind_of(0))} {f'under <b>{esc(above)}</b>' if above else 'at the top level'}"
            said += f", and {n - 1} more item{'s' if n > 2 else ''} above it." if n > 1 else "."
        on = self._targets_text(m)
        return said + (f" It also puts it on {on}." if on else "") + items_text

    # ================= the item box, the task picker and other pickers =================
    def ask_task(self) -> None:
        """The cursor in the item box with its list open (release 5.268, decision 1304): Alt+T, and Update's or Add to
        agenda's hotkey with no item."""
        if self.pinned and self.pin_window is not None:  # the pinned window keeps its picker (mods log round 3, M0062)
            self._open_picker(self.pin_window.task_button)
            return
        self.refresh()
        self.task_box.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.task_box.open_list()

    def _open_box(self) -> None:
        """The item box's list, when the window has just opened there."""
        if self.isVisible() and self.focusWidget() is self.task_box.edit and not self.task_box.popup.isVisible():
            self.task_box.open_list()

    def _after_box(self) -> None:
        """On from the item box, by Tab or Enter with the home said, or a pick (release 5.337, decision 1681): straight to the
        notes; to the meeting's name, or Make it a task's title, first."""
        for w in (self.meet_name, self.title, self.content):
            if w.isVisibleTo(self) and w.isEnabled():
                w.setFocus(Qt.FocusReason.TabFocusReason)
                return

    def _before_notes(self) -> QWidget:
        """Where Shift+Tab goes from the notes (decision 1681): the update line, or what stands in its place."""
        for w in (self.title, self.meet_name, self.update_line):
            if w.isVisibleTo(self) and w.isEnabled():
                return w
        return self.task_box.edit

    def _box_left(self) -> None:
        """The cursor left the item box for another place in the window: a hotkey's wait for a pick is over (decision 1304),
        and the Save line says whether words were left there."""
        self._after_pick = None
        self.refresh()

    def _box_typed(self, _text: str) -> None:
        self.draft_dirty = True
        self.refresh()

    def _links_changed(self) -> None:
        """The chain's tasks to make changed (decision 1305): a pick by hand, so the text's # no longer picks the task. In
        meeting notes the meeting is another one with it (release 5.328, decision 1616): its name and its start follow."""
        if self.task_box.makes:
            self.by_hand = True
        elif self.item_bubble.store.active():
            self.item_bubble.store.clear()  # the item to make came off, and what its bubble was given with it
        self._sync_home()  # with the last one taken off, the item it was under is the home (release 5.337)
        if self.meeting_on:
            self._fill_meet_name()
            meeting_start.follow(self)
        self.draft_dirty = True
        self.error.hide()
        self.read_items()

    def _open_picker(self, anchor: QWidget | None = None) -> None:
        """The task picker, under the item box, or under ``anchor`` (the pinned window's, mods log round 3, M0062). Since
        release 5.268 the capture window's own task is typed in its item box; the pinned window keeps this."""
        # Under the item box, as wide as the text, as it was under the task button's full row.
        wide = self.content.width() if anchor is None else 0
        anchor = anchor or self.task_box
        none = ("No parent", "A new top-level task") if self.from_capture else ("No item", "Keep it unfiled")
        self.picker = TaskPicker(self, self.ctx.model, none)
        self.picker.picked.connect(self._picked)
        self.picker.setMinimumWidth(max(300, anchor.width(), wide))
        self.picker.popup(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _picked(self, task_id: str | None) -> None:
        same = task_id == self.task
        self.set_task(task_id)  # by hand: the text's # no longer picks it
        if same:  # nothing changed there, but the box's chain has ended on it, or at the top level (release 5.337)
            self.read_items()
        after, self._after_pick = self._after_pick, None
        if not self._home_said():
            self.asked = ""  # No item: nothing to update
        elif after:  # Update's or Add to agenda's hotkey opened the list: on to what it was for (decision 1688)
            self.asked = "update"
            self.refresh()
            (self.agenda.edit if after == "agenda" else self.update_line).setFocus()
            return
        if self.pinned:  # picked on the pinned window: the cursor goes back to its box
            self.pin_window.text.setFocus()
            return
        self._after_box()  # on to the next field (release 5.268, decision 1302)

    def _label_options(self, text: str, picked: list[str]) -> list[Option]:
        return label_options(self.ctx.model(), text, picked)

    def _people_options(self, text: str, picked: list[str]) -> list[Option]:
        return people_options(self.ctx.model(), self.ctx.settings.me, text, picked)

    def _agenda_options(self, text: str, picked: list[str]) -> list[Option]:
        """The open meetings still to come and people; typing also finds any open task. The task going on the agenda is left
        out. Today has its own button beside the item box (mods log round 2, M0037). Since release 5.103 a meeting or a
        task is found as the `#` list finds it (``items.task_matches``), and a person still by any part of a name or alias.
        Since release 5.238 (decision 1049) a meeting already held (``Model.meeting_held``) shows only once something is
        typed, after everything else found, with when it was held as its grey part; the nine-row cut comes after that order,
        so it never pushes out a live one."""
        m = self.ctx.model()
        q = text.strip()
        subject = None if self._making() else self.task
        today = self.ctx.now().date()

        def found(tasks: list[Task]) -> list[Task]:
            return [m.task(x) for x in items.task_matches(q, [(t.id, t.title) for t in tasks], lambda i: items.ancestor_titles(m, i))] if q else tasks

        meetings = m.open_meetings()
        held = {t.id: words for t in meetings if (words := m.meeting_held(t, today))}
        options = [Option(t.id, t.title, f"Meeting, next {m.meeting_when(t.id, today)}" if t.recurrence else "Meeting", )
                   for t in found([t for t in meetings if t.id not in held])]
        options += [Option(p.id, p.name, " · ".join(["Person", *p.aliases])) for p in m.active_people()
                    if p.id != self.ctx.settings.me and (not q or any(q.lower() in n.lower() for n in (p.name, *p.aliases)))]
        if q:
            options += [Option(t.id, t.title, path_text(m, t.id) or "Top-level task") for t in found([t for t in m.tasks.values() if is_open(t) and not t.meeting])]
            options += [Option(t.id, t.title, held[t.id]) for t in found([t for t in meetings if t.id in held])]
        return [o for o in options if o.value != subject and o.value not in picked][:9]

    # ================= content text and files =================
    def _set_plain(self, edit: QPlainTextEdit, text: str) -> None:
        self._setting = True
        edit.setPlainText(text)
        self._setting = False

    def _content_changed(self) -> None:
        if self._highlighting:  # the operators' colours, not a change to the text
            return
        self._path_timer.start()
        self._items_timer.start()
        if not self._setting:
            self.draft_dirty = True
            self._sync_originals()  # a marked-up picture's Ctrl+Z or Ctrl+Y (release 5.256)
            self.refresh()

    def _sync_paths(self) -> None:
        """A line of the content text that's a file's path, or a link, adds a row for it; deleting the line removes it. A
        path may have the quotes File Explorer's Copy as path puts round it (release 5.26.1). Only a row that came from a
        line goes with its line: a pasted picture has none, and stays (release 5.135, decision 548).

        A path line that isn't a file DocRepo can find now, on a drive or a share that isn't there at the moment, is kept
        all the same, as a linked file whose row says so (release 5.214, decisions 923 and 924), once the cursor has left the
        line: a path being typed matches the pattern before it's finished. It isn't looked for again until it's edited."""
        lines = [line.strip() for line in self.content.toPlainText().split("\n") if PATH_LINE.match(typed_path(line)) or link_of_line(line)]
        keep = {line.lower() for line in lines}
        for entry in [e for e in self.files if e.src == "pasted" and e.line and e.line.lower() not in keep]:
            self._remove_file(entry, from_content=False)
        self._unfound_waiting &= set(lines)
        for line in lines:
            link = link_of_line(line)  # with angle brackets or a full stop taken off, or www. made https:// (release 5.66)
            if not any(line.lower() == (e.line or "").lower() or typed_path(line).lower() == (e.row.path or "").lower()
                       or (link and link == e.row.path) for e in self.files):
                if link:
                    # No focus move: a link typed by hand matches before it's finished, and typing must go on.
                    self._add_file(FileRow(self._link_names.get(link) or link_name(link), link), "pasted", line, focus=False)
                    continue
                if line in self._unfound_waiting:
                    continue  # looked for already; editing the line looks again
                path = existing_file(typed_path(line))
                if path:
                    self._add_file(FileRow(Path(path).name, to_unc(path)), "pasted", line)
                else:
                    self._unfound_waiting.add(line)
        self._keep_unfound_paths()

    def _typing_box(self) -> QPlainTextEdit:
        """The box the content text is typed in: the pinned window's while it's pinned, which shares its document."""
        return self.pin_window.text if self.pinned and self.pin_window is not None else self.content

    def _keep_unfound_paths(self, everywhere: bool = False) -> None:
        """Each path line DocRepo couldn't find, kept as a linked file once the cursor has left it (release 5.214, decisions
        923 and 924), or every one at Save (``everywhere``). A line edited since it was looked for is looked for again
        instead. Its row says it; nothing is called an error."""
        if not self._unfound_waiting:
            return
        now = list(dict.fromkeys(line.strip() for line in self.content.toPlainText().split("\n")))
        self._unfound_waiting &= set(now)
        here = "" if everywhere else self._typing_box().textCursor().block().text().strip()
        ready = [line for line in now if line in self._unfound_waiting and line != here]  # in the text's order
        if not ready:
            return
        names = []
        for line in ready:
            self._unfound_waiting.discard(line)
            # A path copied from an email or a chat can have no-break spaces: kept as spaces, as existing_file reads them.
            names.append(self._add_unfound(typed_path(line).replace(" ", " "), "pasted", line))
        self._say_unfound(names)

    def _add_unfound(self, typed: str, src: str, line: str | None = None) -> str:
        """A path that isn't a file or a folder now, or can't be reached, kept as a linked file all the same (release 5.214,
        decision 923): a file when its name has a type, else a folder, its original ending in ``\\``. A mapped drive's path
        is its network path when Windows can say, else as typed. Returns the name its row is listed by, or "" when it's
        added already. A row from a line of the text leaves the keyboard there; a dropped or added one gets its
        description ready, as any file does."""
        original = to_unc(typed)
        name = Path(original).name
        if not _EXTENSION.search(name):
            original = folder_original(original)
            name = folder_name(original)
        if any((e.row.path or "").lower() == original.lower() for e in self.files):
            return ""
        self._add_file(FileRow(name, original, found=False), src, line, focus=line is None)
        return name

    def _say_paste(self, text: str) -> None:
        """What a paste couldn't keep (release 5.249, decision 1114: pictures among pasted words): on the pinned window's
        message line while pinned, the window's own message line otherwise, until the next thing it says."""
        if self.pinned and self.pin_window is not None:
            self.pin_window.show_message(text)
            return
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def _say_unfound(self, names: list[str]) -> None:
        """While pinned, where the rows aren't in view, the pinned window's message line says it once (decision 924)."""
        names = [n for n in names if n]
        if names and self.pinned and self.pin_window is not None:
            self.pin_window.show_message(unfound_words(names))

    def add_paths(self, paths: list[str], saved: bool = False) -> None:
        """Files and folders dropped, picked or typed: ``saved`` for those dropped on Save in DocRepo or picked with Save
        files…, which become saved files; the rest are linked (release 5.145, decisions 627 and 630). A .msg file is read
        as an email, whichever (decision 628). A folder is kept as where it is (release 5.66, round 6's decision 318), so
        it's linked, and one dropped on Save says so. Something that isn't there, or can't be reached, is kept as a linked
        file all the same, its row saying so (release 5.214, decisions 923 and 924)."""
        unfound: list[str] = []
        folders_linked = []
        held = len(self.files)
        placed: list[FileEntry] = []  # files dropped on the content text, which get a line there too (release 5.255)
        for p in paths:
            path = Path(p)
            if path.suffix.lower() == ".msg":
                try:
                    size = path.stat().st_size
                except OSError:
                    size = 0
                if size > MAX_DROP:  # release 5.93: never read into memory
                    self._fail(too_big(path.name, size) + ".", self.content)
                    continue
                self._read_emails(lambda path=path: [read_msg_file(path)], "reading a dropped .msg file")
                continue
            try:
                is_file, is_dir = path.is_file(), path.is_dir()
            except OSError:
                is_file = is_dir = False
            if is_dir:
                original = folder_original(to_unc(str(path)))
                if not any((e.row.path or "").lower() == original.lower() for e in self.files):
                    self._add_file(FileRow(folder_name(original), original), "dropped")
                    if saved:
                        folders_linked.append(folder_name(original))
                        self.files[-1].note.setText("Dropped on Save: a folder isn't copied, so it's linked. DocRepo keeps where it is.")
            elif not is_file:  # not there now, or can't be reached: kept, linked (release 5.214, decision 923)
                unfound += [name] if (name := self._add_unfound(str(path), "dropped")) else []
            elif not any((e.row.path or "").lower() == to_unc(str(path)).lower() for e in self.files):
                self._add_file(FileRow(path.name, to_unc(str(path)), save_a_copy=saved), "dropped", focus=self._place_at is None)
                placed.append(self.files[-1])
        self._place_files(placed)
        if len(self.files) > held:
            usage_count.step("capture.attach")  # release 5.322
        if self.pinned and self.pin_window is not None and (unfound or folders_linked):  # its rows aren't in view: it says so
            said = [unfound_words(unfound)] * bool(unfound)
            said += [f"{and_list(folders_linked)}: a folder isn't copied, so it's linked."] * bool(folders_linked)
            self.pin_window.show_message(" ".join(said))

    def _pick_files(self, saved: bool = False) -> None:
        """Attach's Save files… or Link files… (release 5.145, decision 630)."""
        paths, _ = QFileDialog.getOpenFileNames(self, "Save files in DocRepo" if saved else "Link files")
        self.add_paths(paths, saved=saved)

    def add_link(self) -> None:
        """Add link…: asks for the address, starting with the clipboard's when it holds one."""
        clip = QGuiApplication.clipboard().text().strip()
        url = confirm.ask_text(self, "Add link", "A web or SharePoint link. DocRepo keeps the address and never fetches it; it opens in your browser when you click it.",
                               read_address(clip).value if read_address(clip).kind == "link" else "", yes="Add link")
        if url is not None and url.strip():
            self.add_link_url(url)

    def add_link_url(self, url: str, name: str = "") -> None:
        """An address added with Add link, dropped, pasted, or typed in the pinned window's landing row: a link as a row of
        its own, like a file (mods log round 1, M0001), or a file or folder. Read as ``links.read_address`` reads it
        (release 5.66): what came round it taken off, www. made https://, a file: address its path. Anything else says
        why it isn't kept. ``name``: the words a link was copied with, which it's listed by."""
        a = read_address(url)
        if a.kind == "path":
            self.add_paths([a.value])
        elif a.kind == "refused":
            diagnose.note_refused_link(url)
            self._fail(a.why, self.content)
        elif (there := next((e for e in self.files if e.row.path == a.value), None)) is not None:
            self._fail(f"{self.listed_as(there)} is already added.", self.content)  # by the name its row shows (release 5.270)
        else:
            self._add_file(FileRow(short_name(name) or link_name(a.value), a.value), "added")
            usage_count.step("capture.attach")  # release 5.322

    def _paste_link(self, box: "ContentEdit", address: str, name: str) -> bool:
        """A paste that is one link (release 5.66, decision 319). On a line of its own in the full window, it goes in as
        the address on that line, which gives it its row, listed by the name it was copied with; in the pinned window
        it's added as a dropped link is. Inside other words it's left to the paste, which writes "name <address>"."""
        a = read_address(address)
        if a.kind == "refused":
            return False
        if box.take_links:
            self.add_link_url(a.value, name)
            if self.pinned and self.pin_window is not None:
                self.pin_window.sync()
            return True
        if a.kind != "link" or box.textCursor().block().text().strip():
            return False
        if name:
            self._link_names[a.value] = short_name(name)
        box.insertPlainText(a.value)
        return True

    def add_outlook(self, read: Callable[[], list[EmailItem]] | None = None) -> None:
        """The email selected in Outlook, copied whole through an attachment where Outlook allows it (release 5.33.1).
        ``read``: gives the emails instead, already read (``take_selected``)."""
        if read is None:
            scratch = outlook.copy_path(self.ctx.fs, self.ctx.data_root)
            self._read_emails(lambda: outlook.selected_emails(scratch), "adding the selected Outlook email")
        else:
            self._read_emails(read, "adding the selected Outlook email")

    def add_selected_email(self) -> None:
        """The Outlook email hotkey (release 5.33.1): the email selected in Outlook joins the capture. The pinned window shows
        it; it opens first when nothing is showing, and otherwise the keyboard stays in Outlook, for the next email."""
        if not (self.pinned and self.pin_window is not None and self.pin_window.isVisible()) and not self.isVisible():
            self.pin()
        if self.pinned and self.pin_window is not None:
            self.pin_window.show_message("")
        self.add_outlook()
        if self.pinned and self.pin_window is not None:
            self.pin_window.sync()

    def _read_emails(self, read: Callable[[], list[EmailItem]], step: str) -> None:
        """Add the emails ``read`` gets from Outlook. Every failure shows here, never silently: under pythonw an error
        that escaped would show nowhere."""
        try:
            emails = read()
        except outlook.OutlookError as e:
            self._fail(str(e), self.content)
            return
        except Exception as e:  # noqa: BLE001 - anything Outlook or pywin32 raises that outlook.py didn't expect
            detail = outlook.record_problem(step, e)
            log.exception("Outlook: %s failed", step)
            self._fail(f"Outlook didn't give DocRepo the email ({detail}). Settings → Troubleshooting report collects the details.", self.content)
            return
        for n, email in enumerate(emails):
            self._add_email(email, focus=n == 0)  # the cursor in the first new email's description
        note = outlook.refused_note(emails)
        if note:
            self._fail(note, self.content)

    def _add_email(self, email: EmailItem, focus: bool = True) -> None:
        """The email's row, then a row for each attachment, link and picture email layer 0 finds in it (mods log round 1,
        M0024). With ``focus``, the cursor goes in the email's own description (round 7's decision 331, release 5.74),
        attachments or not: before, it went to the first kept part's, so an email with none had nothing to type in. Settings'
        link lists sort its links (release 5.146, decision 640)."""
        for row in email_rows(email, link_filter.rules(self)):
            self._add_file(row, "outlook" if row.email else "email", focus=False)
        self._show_layer0()  # once its parts' rows are there: the email's row was drawn before them (release 5.146)
        self._note_captured_before(email)
        if self._follow_conversation():  # its conversation may fill the task picker (stage K8, release 5.101)
            self.read_items()
        if focus:
            own = next((e for e in self.files if e.row.email is email), None)
            (own.email_desc if own and own.email_desc else self.content).setFocus()

    def _note_captured_before(self, email: EmailItem) -> None:
        """Release 5.93 (the review's F14): an email a capture already holds (the same sender, subject and sent minute) is
        said in the Items panel, with a link to that capture. Nothing stops it: the owner may want it twice."""
        found = email_drop.captured_note(self.ctx.conn, self.ctx.model(), email, self.ctx.now().date())
        if found is None:
            return
        self.captured_before[id(email)] = found
        self._show_captured_before()

    def _show_captured_before(self) -> None:
        held = {id(e.row.email) for e in self.files if e.row.email}
        self.captured_before = {k: v for k, v in self.captured_before.items() if k in held}
        self.item_cards.show_captured_before(list(self.captured_before.values()))
        cards = self.item_cards
        cards.setVisible(not self.from_capture and (bool(cards.cards or cards.unread_cards or cards.people_ticks or cards.before_notes)
                                                    or LOOK.show_help))
        self.side.setVisible(not self.item_cards.isHidden() or not self.agenda_panel.isHidden())

    def _file_note(self, row: FileRow, doc_id: str | None, link: bool) -> str:
        """The line beside a row's name: where its file stays or goes, or what layer 0 made of it."""
        part = row.part
        if row.email:
            emails = [e.row for e in self.files if e.row.email]
            position = next((n for n, r in enumerate(emails) if r is row), len(emails))
            return f"Saved as {msg_name(position)} in the capture's folder."
        if part and part.kind != "link":
            size = f"{size_text(part.size)}. " if part.size else ""
            if part.kind == "picture":  # it stays with the capture, on its notes page (release 5.145, decision 629)
                if part.pasted and self._original_entry_name(row.name):  # release 5.256
                    return size + ORIGINAL_NOTE
                return size + ("Pasted: kept with the capture, on its notes page." if part.pasted else
                               "In the email's body. Small, so probably a logo or signature picture: unticked." if part.small
                               else "In the email's body. Kept with the capture, on its notes page.")
            # Saved in DocRepo, with no choice (decisions 628 and 629): it has no place on disk to link to.
            return size + ("An email's attachment is always saved in DocRepo." if row.of is not None
                           else "A program handed it over, with no place on disk to link to, so it's saved in DocRepo.")
        if not row.found:  # release 5.214 (decision 924): the row says it, rather than an error line
            return UNFOUND_NOTE
        if row.placed:  # dropped on the text (release 5.255): its line is there too
            return (f"Already tracked as {doc_id}, so that record is reused. " if doc_id else "") + PLACED_NOTE
        if doc_id:
            return f"Already tracked as {doc_id}, so that record is reused."
        if link:
            said = "Unwrapped from Outlook's Safe Links. " if part and part.safe else ""
            if part and part.rule == "keep":  # Settings' link lists (release 5.146, decisions 636 and 637)
                return said + "Its site is on Always keep. Only the address is kept."
            if part and part.rule == "other" and not part.keep:
                return said + "Its site is on neither list, so it starts unticked."
            return said + "Only the address is kept, and DocRepo never fetches it."
        if is_folder(row.path):
            return "It stays where it is. DocRepo keeps where it is, and reads nothing in it."
        return ""  # a file stays where it is, as files do (decision 434): only what's different is said

    def _picture_pasted(self, image) -> None:
        """A picture pasted in the content text (release 5.27, decision 129): a file of the capture's, written as a PNG in
        the capture's attachments folder when it's saved, and shown on its task's notes page. Since release 5.255 (the
        design workspace's docs/mods/notes-tasks-plan.md, release G, decision 1108) it stays in the text where it was put,
        on a line of its own, with no row in the file list, and the page shows it there too. Taking its line out takes it
        out of the capture; Undo brings it back."""
        from docrepo.ui.rich_edit import png_bytes

        data = png_bytes(image)
        taken = {e.row.name for e in self.files} | set(self.in_text)
        base = f"Picture {self.ctx.now():%Y-%m-%d %H%M}"
        name, n = f"{base}.png", 2
        while name in taken:
            name, n = f"{base} ({n}).png", n + 1
        self.in_text[name] = data
        text_pictures.put_picture(self.content, name, image if not hasattr(image, "toImage") else image.toImage())
        text_pictures.insert(self.content, "picture", name)
        self.content.setFocus()

    def _put_pictures(self, pictures: Mapping[str, bytes]) -> list[str]:
        """Pictures of the text back (a draft's, or Clear's Undo), each by its name, before or after its line: returns the
        names whose PNG couldn't be read."""
        from PySide6.QtGui import QImage

        lost = []
        for name, data in pictures.items():
            image = QImage.fromData(data, "PNG")
            if image.isNull():
                lost.append(name)
                continue
            self.in_text[name] = data
            text_pictures.put_picture(self.content, name, image)
        text_pictures.refresh(self.content)
        return lost

    # ---- a picture of the text marked up (release 5.256, the design workspace's notes plan, release H, step 5) ----
    def mark_up_picture(self, box: ContentEdit, name: str, at: int | None = None, from_original: bool = False) -> None:
        """A picture of the content text, or of the pinned window's, which shows the same text, into the markup window
        (decisions 1110 and 1111): on its double-click, or Mark up… on its menu; ``from_original``, Start again from the
        original, opens the first picture a marked-up copy was made from. At Save the copy takes the picture's place in
        the text, a picture of the text as a pasted one is, named "<first picture> (marked up).png", and the first picture
        goes with the capture as a row of its file list, "<name> (original).png" (``_sync_originals``). Nothing is written
        before the capture is saved. One step of the text's Undo: Ctrl+Z puts the picture back and takes the original's row
        away, Ctrl+Y brings both back."""
        from PySide6.QtGui import QImage

        from docrepo.ui import picture_marks

        source = self.marked.get(name, name) if from_original else name
        data = self.in_text.get(source)
        picture = QImage.fromData(data, "PNG") if data else QImage()
        if picture.isNull():
            self._say_paste("That picture can't be read now, so it can't be marked up.")
            return
        window = picture_marks.MarkupWindow(box.window(), picture, source)
        try:
            if not self.run_dialog(window) or window.png is None:
                return
            png = window.png
        finally:
            window.deleteLater()  # not kept as a child of the window it opened over
        copy_image = QImage.fromData(png, "PNG")
        first = self.marked.get(source, source)
        copy = self._free_name(edits.marked_up_name(first))
        self.in_text[copy] = png
        text_pictures.put_picture(self.content, copy, copy_image)
        self.marked[copy] = first  # before the swap, whose change keeps the original's row (_content_changed)
        if not picture_marks.swap_in_text(box, name, at, copy):
            del self.marked[copy]
            self._say_paste("That picture isn't in the text any more, so its marked-up copy wasn't put in.")
            return
        self._sync_originals()
        box.setFocus()

    def _free_name(self, name: str) -> str:
        """``name``, or with a number after it when a row or a picture of the text has it already (release 5.256)."""
        taken = {e.row.name for e in self.files} | set(self.in_text)
        stem, dot, ext = name.rpartition(".")
        out, n = name, 2
        while out in taken:
            out, n = (f"{stem} ({n}).{ext}" if dot else f"{name} ({n})"), n + 1
        return out

    def _original_entry_name(self, name: str) -> bool:
        """Whether a row's name is that of the original of a picture marked up in the text."""
        from docrepo.ui.picture_marks import original_name

        return any(original_name(first) == name for first in self.marked.values())

    def _original_entry(self, first: str) -> FileEntry | None:
        """The row of the original of a picture marked up in the text, when it's in the file list."""
        from docrepo.ui.picture_marks import original_name

        name = original_name(first)
        return next((e for e in self.files if e.row.name == name and e.row.part is not None and e.row.part.pasted), None)

    def _sync_originals(self) -> None:
        """The originals of the pictures marked up in the text (release 5.256): each goes with the capture as a row of its
        file list while a copy made from it has its line in the text and it hasn't; so Ctrl+Z on a markup takes the row
        away as the picture comes back, and Ctrl+Y brings it back as the copy does. A row taken off by hand stays off
        (``_remove_file``)."""
        if not self.marked:
            return
        from docrepo.layer0 import Part
        from docrepo.save import Attachment
        from docrepo.ui.picture_marks import original_name

        fs = self.ctx.fs
        held = {key for kind, key in text_pictures.all_placed(self.content.document()) if kind == "picture"}
        wanted = {first for copy, first in self.marked.items() if copy in held and first not in held}
        for first in dict.fromkeys(self.marked.values()):
            entry = self._original_entry(first)
            if first in wanted and entry is None and first in self.in_text:
                row = self._originals_kept.pop(first, None)
                if row is None:
                    data, name = self.in_text[first], original_name(first)
                    attachment = Attachment(name, save=lambda target, data=data: fs.write_picture(target, data), size=len(data))
                    row = FileRow(name, None, part=Part("picture", name, attachment=attachment, size=len(data), pasted=True))
                self._add_file(row, "pasted", focus=False)
            elif first not in wanted and entry is not None:
                self._originals_kept[first] = entry.row
                self._remove_file(entry, from_content=False)

    def _text_rows(self) -> list[FileRow]:
        """The pictures whose lines are in the content text, as Save takes them (release 5.255): a row each, as a pasted
        picture's was, with its line's key; with no task picked, it goes with the # section its line is in (decision 30)."""
        from docrepo.save import Attachment

        fs = self.ctx.fs
        rows = []
        reading = None
        doc = self.content.document()
        block = doc.begin()
        while block.isValid():
            for kind, name in text_pictures.placed_in(block):
                data = self.in_text.get(name)
                if kind != "picture" or data is None or any(r.name == name for r in rows):
                    continue
                attachment = Attachment(name, save=lambda target, data=data: fs.write_picture(target, data), size=len(data))
                row = FileRow(name, None, part=Part("picture", name, attachment=attachment, size=len(data), pasted=True), placed=name)
                if not self.task and not self.from_capture:
                    if reading is None:
                        reading = items.read(self.content.plain(), self.names(), self.ctx.now().date())
                    row.section = " ".join(items.section_tasks_at(reading, block.blockNumber())) or None
                rows.append(row)
            block = block.next()
        if self.marked:  # a marked-up copy names the first picture it was made from, in capture.md (release 5.256)
            by_name = {r.name: r for r in rows}
            for row in rows:
                first = self.marked.get(row.name)
                entry = self._original_entry(first) if first else None
                row.marked_from = by_name.get(first) if first else None
                if entry is not None:
                    row.marked_from = entry.row
                    if row.section is not None:  # the original goes with its copy's # section
                        entry.row.section = row.section
        return rows

    def _all_rows(self) -> list[FileRow]:
        """Every file Save would keep: the rows, then the pictures in the text (release 5.255)."""
        return [e.row for e in self.files] + (self._text_rows() if self.in_text else [])

    def _place_files(self, entries: list[FileEntry]) -> None:
        """Files dropped on the content text (release 5.255, decision 1108): each keeps its row, with its Save or link switch
        and its description, and gets a line where it was dropped, its icon and its name. Taking the line out leaves the
        row; removing the row takes its line out."""
        if self._place_at is None or not entries:
            return
        c = self.content.textCursor()
        c.setPosition(min(self._place_at, max(0, self.content.document().characterCount() - 1)))
        self.content.setTextCursor(c)
        taken = {e.row.placed for e in self.files if e.row.placed} | set(self.in_text)
        for entry in entries:
            key, n = entry.row.name, 2
            stem, dot, ext = entry.row.name.rpartition(".")
            while key in taken:
                key, n = (f"{stem} ({n}).{ext}" if dot else f"{entry.row.name} ({n})"), n + 1
            taken.add(key)
            entry.row.placed = key
            text_pictures.put_file(self.content, key, entry.row.name, entry.row.path)
            text_pictures.insert(self.content, "file", key, entry.row.path or entry.row.name)
            if entry.note is not None:
                entry.note.setText(self._file_note(entry.row, entry.doc, False))
        self._place_at = self.content.textCursor().position()

    def _add_file(self, row: FileRow, src: str, line: str | None = None, focus: bool = True) -> None:
        m = self.ctx.model()
        link = is_link(row.path)  # a link is matched exactly; a path in any case, as Windows does
        kind = row.part.kind if row.part else ""

        def same(original: str) -> bool:
            return original == row.path if link else original.lower() == (row.path or "").lower()

        doc = next((d for d in m.documents.values() if row.path and d.original and same(d.original)), None)
        entry = FileEntry(row, src, line=line, doc=doc.id if doc else None)
        if row.of is None and row.section is None:
            row.section = self._cursor_section()  # where it goes if several # tasks split the note (release 5.32)
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(18 if row.of else 0, 0, 0, 0)  # an email's parts sit under it
        frame = QFrame(objectName="fileRow")
        hl.addWidget(frame)
        if link_filter.is_email_link(entry):  # Always keep or Never keep its site (release 5.146, decision 638)
            frame.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            frame.customContextMenuRequested.connect(lambda pos: link_filter.show_menu(self, entry, frame.mapToGlobal(pos)))
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(8, 5, 6, 6)
        fl.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        if row.of is not None:
            entry.keep = QCheckBox("Keep")
            entry.keep.setChecked(row.keep)
            entry.keep.setToolTip("Untick to leave it out of the capture")
            entry.keep.toggled.connect(lambda on: self._keep(entry, on))
            top.addWidget(entry.keep)
        folder = is_folder(row.path)
        label = "Email" if row.email else {"attachment": "Attachment", "picture": "Picture"}.get(kind) or (
            "Link" if link else "Folder" if folder else "Path" if src == "pasted" else "File")
        # Release 5.114 (the file rows review's decision 434): its type's mark in its type's colour says what it is, as in every
        # list, rather than a word before its name; the word is the mark's tooltip.
        typed = "mail" if row.email else "picture" if kind == "picture" else link_type(row.path or "") if link else file_type(row.name, row.path)
        mark = QLabel()
        mark.setPixmap(icon(type_icon(typed), tokens.colour(type_colour(typed))).pixmap(icon_size(16)))
        mark.setToolTip(label)
        mark.setAccessibleName(label)
        top.addWidget(mark)
        name = QLabel(f"<b>{esc(row.name)}</b>")
        name.setToolTip(row.path or "" if row.found else f"{row.path}\n{UNFOUND_TIP}")  # release 5.214 (decision 924)
        name.setAccessibleName(f"{label} {row.name}")
        entry.name = name
        top.addWidget(name)
        entry.note = QLabel(self._file_note(row, doc.id if doc else None, link), objectName="hint")
        if row.placed and not text_pictures.holds(self.content, "file", row.placed):
            text_pictures.put_file(self.content, row.placed, row.name, row.path)  # a draft's, or Clear's Undo (release 5.255)
            text_pictures.refresh(self.content)  # its line was laid out before it could be drawn
        if not row.found:
            entry.note.setToolTip(UNFOUND_TIP)
        top.addWidget(entry.note, 1)
        if row.of is None:
            entry.goes = QToolButton(objectName="goes")
            entry.goes.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            entry.goes.setMenu(QMenu(entry.goes))
            entry.goes.menu().aboutToShow.connect(lambda: self._goes_menu(entry))
            entry.goes.hide()
            top.addWidget(entry.goes)
            remove = QToolButton(text="×")
            remove.setToolTip(f"Remove {row.name}")
            remove.clicked.connect(lambda: self._remove_file(entry))
            top.addWidget(remove)
        fl.addLayout(top)
        entry.widget = holder
        self.files.append(entry)
        self.files_box.addWidget(holder)
        if row.email:
            # What the email is about (round 7's item 93, decision 331): kept with the email, not as a document's description.
            entry.email_desc = QLineEdit(row.description)
            entry.email_desc.setAccessibleName(f"Description of the email {row.name}")
            entry.email_desc.setPlaceholderText("What's this email about? Optional: its subject already names it.")
            fl.addWidget(entry.email_desc)
            entry.layer0 = QLabel(objectName="hint")
            entry.layer0.setWordWrap(True)
            fl.addWidget(entry.layer0)
            self._show_layer0()
            self.refresh()
            return
        entry.what = ("What's at this link?" if link else "What does this picture show?" if kind == "picture"
                      else "What's in this folder?" if folder else "What's in this file?")
        entry.desc = QLineEdit(doc.description or "" if doc else "")
        entry.desc.setAccessibleName(f"Description of {row.name}")
        opts = QHBoxLayout()  # the description and its two choices on one line (decision 434)
        opts.setSpacing(10)
        opts.addWidget(entry.desc, 1)
        # Saved · Linked (release 5.145, decision 630), set by where the file was dropped. A picture stays with the capture,
        # so it has none; an attachment is always saved, and a folder, a web link or a path DocRepo couldn't reach (release
        # 5.214, decision 923: there's nothing to copy) always linked.
        if kind != "picture":
            fixed = link or folder or kind == "attachment" or not row.found
            entry.switch = SaveLinkSwitch(kind == "attachment" or (row.save_a_copy and not fixed), fixed=fixed,
                                          tip=UNFOUND_SWITCH_TIP if not row.found else "")
            entry.switch.setAccessibleName(f"Saved or linked: {row.name}")
            entry.switch.changed.connect(lambda _on: self._apply_same_all())
            opts.addWidget(entry.switch)
        entry.extract = QCheckBox("Extract information")
        opts.addWidget(entry.extract)
        fl.addLayout(opts)
        # A link or a folder has nothing to read, a picture no text, and a path DocRepo couldn't reach isn't read (5.214).
        entry.extract.setVisible(not link and not folder and kind != "picture" and row.found)
        entry.desc.textEdited.connect(self._apply_same_all)
        entry.extract.toggled.connect(self._apply_same_all)
        self._apply_same_all()
        self.refresh()
        if focus:
            entry.desc.setFocus()

    def _keep(self, entry: FileEntry, on: bool) -> None:
        """Keep, on an email's part: unticked, it's left out of the capture, and the email's layer 0 line says so."""
        entry.row.keep = on
        self._apply_same_all()
        self._show_layer0()
        self.refresh()

    def _show_layer0(self) -> None:
        rows = [e.row for e in self.files]
        rules = link_filter.rules(self)
        for e in self.files:
            if e.layer0 is not None and e.row.email is not None:
                links = any(link_filter.is_email_link(x) and x.row.of is e.row.email for x in self.files)
                e.layer0.setText(f"<b>Email layer 0</b>  {esc(email_layer0_line(e.row.email, rows, rules))} "
                                 "Each part has its own row below; untick one to leave it out."
                                 + (" Right-click a link to always or never keep its site's links." if links else ""))

    def links_changed(self) -> None:
        """Settings' link lists changed (release 5.146): each email's link rows follow (``link_filter.follow``)."""
        link_filter.follow(self)

    def _remove_file(self, entry: FileEntry, from_content: bool = True) -> None:
        # Removing an email removes the rows email layer 0 made for its parts.
        gone = [entry, *(e for e in self.files if entry.row.email is not None and e.row.of is entry.row.email)]
        for e in gone:
            if e in self.files:
                self.files.remove(e)
            if e.widget:
                e.widget.deleteLater()
        for e in self.files:  # the emails after a removed one move up: email 2.msg becomes email.msg
            if e.row.email and e.note:
                e.note.setText(self._file_note(e.row, e.doc, False))
        if from_content and entry.src == "pasted" and entry.line:
            self._setting = True
            self.content.remove_line(entry.line)  # the rest keeps its formatting
            self._setting = False
        if from_content and entry.row.placed:  # a file dropped on the text: its line goes with its row (release 5.255)
            text_pictures.remove(self.content, "file", entry.row.placed)
        if from_content and self.marked:  # a marked-up picture's original, taken off by hand, stays off (release 5.256)
            from docrepo.ui.picture_marks import original_name

            self.marked = {c: f for c, f in self.marked.items() if original_name(f) != entry.row.name}
        if sum(e.desc is not None for e in self.files) < 2:
            self.same_all.setChecked(False)
        if any(e.row.link_key for e in gone):
            text_links.settle(self.content)  # links to it are words now (release 5.324)
        if entry.row.email is not None and self._follow_conversation():
            self.read_items()
        self.refresh()

    def _apply_same_all(self) -> None:
        """With "Use the first file's…" on, the other described rows follow the first. An unticked part is left out.
        A description box left empty shows what Save will put there (mods log round 2, M0041)."""
        if not hasattr(self, "same_all"):
            return  # still being built
        described = [e for e in self.files if e.desc is not None]
        same = self.same_all.isChecked() and len(described) > 1
        first = described[0] if described else None
        for e in described:
            follows = same and e is not first
            for w in (e.desc, e.switch, e.extract):
                if w is not None:
                    w.setEnabled(e.row.keep and not follows)
            if follows and e.switch is not None and first.switch is not None:
                e.switch.set_saved(first.switch.saved())  # it carries the switch, as it carried Save a copy (decision 630)
            e.desc.setPlaceholderText("Left out" if not e.row.keep else "Same as the first file" if follows
                                      else LINK_WORDS if is_link(e.row.path) else f"{e.what} Left empty: {self._default_desc(e.row)}")
            self._show_link_name(e, (first if follows else e).desc.text())

    def listed_as(self, e: FileEntry, words: str | None = None) -> str:
        """The name a row's link will be listed by (release 5.270, decision 1324): what its address names, the owner's words
        (``words``, else those typed in its box), the title it came with less its app's tail, or where it is; or the name
        the owner gave a link DocRepo already keeps, with Rename…. Any other row's own name."""
        if not is_link(e.row.path):
            return e.row.name
        d = self.ctx.model().documents.get(e.doc) if e.doc else None
        said = words if words is not None else e.desc.text() if e.desc is not None else ""
        return link_lines(e.row.path or "", d.name if d else e.row.name, said, d.own_name if d else "")[0]

    def _show_link_name(self, e: FileEntry, words: str) -> None:
        """A link's row says the name it will be listed by, as the owner types (decision 1324: no question asked at a drop)."""
        if e.name is None or not is_link(e.row.path):
            return
        name = self.listed_as(e, words)
        e.name.setText(f"<b>{esc(name)}</b>")
        e.name.setAccessibleName(f"Link {name}")

    def _default_desc(self, row: FileRow) -> str:
        """The description Save gives a row left empty: the meeting's name in meeting notes (release 5.135), else the new
        task's title, or the picked task's."""
        if self.meeting_on:
            title = self.meet_name.text().strip() or "(the meeting's name)"
        elif self.task_box.makes:
            title = self.task_box.makes[0]
        elif self.from_capture:
            title = self.title.text().strip() or "(the new task's title)"
        else:
            t = self.ctx.model().tasks.get(self.task) if self.task else None
            title = t.title if t else None
        return default_description(row, title)

    def _file_rows(self) -> list[FileRow]:
        described = [e for e in self.files if e.desc is not None]
        first = described[0] if described else None
        for e in described:
            # A row answered Use the one there or Replace it (release 5.206) keeps its own description: the first file's
            # would overwrite the document that's there (the review of 2026-11-30, ruling 9).
            follows = self.same_all.isChecked() and e is not first and e.row.answer not in (USE, REPLACE)
            source = first if follows else e
            e.row.description = source.desc.text()
            # A choice a row doesn't offer (a link's, a picture's Extract information) stays off; a switch that can't change
            # keeps its own (release 5.145).
            if e.switch is None:
                e.row.save_a_copy = False
            else:
                e.row.save_a_copy = e.switch.saved() if e.switch.fixed or source.switch is None else source.switch.saved()
            e.row.extract = source.extract.isChecked() and not e.extract.isHidden()
        for e in self.files:
            if e.email_desc is not None:
                e.row.description = e.email_desc.text()
        return [e.row for e in self.files]

    def _email_texts(self) -> list[str]:
        return [e.row.email.text() for e in self.files if e.row.email]

    # ================= Parse and populate =================
    def parse(self) -> None:
        """Fill the update's fields from the content text, or Make it a task's. Fields you typed in stay as they are. Off for
        an item to make, whose fields are set on the item (release 5.337, decision 1682)."""
        if self.pages.currentIndex() == 1:
            return
        if self._making() and not self.from_capture:
            self._fail(PARSE_OFF, self.content)
            return
        m = self.ctx.model()
        content = self.content.plain()  # its words: list items keep "- ", marks are dropped
        self.read_items()
        if self.reading:  # the items' lines are theirs: Parse and populate reads the rest (release 5.8)
            content = items.parse_text(self.reading, self.names())
        if not self._home_said():  # nor meeting notes
            self._fail("Meeting notes aren't parsed: their lines with an operator make entries." if self.meeting_on
                       else "Pick an item first: Parse and populate fills in its update.", self.content if self.meeting_on else self.task_box)
            return
        text = "\n".join([content, *self._email_texts()])
        understood: list = []
        today = self.ctx.now().date()
        people, labels, events = self.ctx.parse_people(m), self.ctx.parse_labels(m), self.ctx.settings.event_words
        found: list[tuple[str, Found]] = []
        if self.from_capture:
            typed = lambda key, w: w.value() if f"new.{key}" in self.touched else None  # noqa: E731
            known = Known(start=date.fromisoformat(self.n_start.value()) if self.n_start.is_valid() and self.n_start.value() else today,
                          due=_as_date(typed("due", self.n_due)), deadline=_as_date(typed("deadline", self.n_deadline)),
                          recurrence=self.n_recurrence.currentText() if self.n_recurrence.currentIndex() else "")
            r = parse_capture(text, "new_task", today, people, labels, events, known, refs=self.ctx.settings.reference_fields)
            own = items.self_fields(self.reading, self.names()) if self.reading else None
            if own and own.plant_event and not r.plant_event:  # **event, on its own line (mods log round 3, M0059)
                as_plant_event(r, "**event,")
            self._fill("new", r)
            self._hours_read(r, self.n_lead_row, self.n_asg_row)
            for name in r.labels:
                if name not in self.n_labels.values():
                    self.n_labels.set_chips([*self.n_labels.chips(), Chip(name, name, filled=True)])
            for who, chips in ((r.leads, self.n_leads), (r.assignees, self.n_assignees)):
                for w in who:
                    value = w.id or w.name
                    if value not in chips.values():
                        chips.set_chips([*chips.chips(), Chip(value, m.person_name(w.id) if w.id else w.name, new=w.is_new, filled=True)])
            # What it fills under More fields is on the Understood line, so More stays shut and the window doesn't scroll.
            found += [("", f) for f in r.found]
            understood += [("new", f) for f in r.found]
        else:
            r = parse_capture(text, "update", today, people, labels, events, refs=self.ctx.settings.reference_fields)
            self._fill("upd", r)
            self._hours_read(r, self.u_lead_row, self.u_asg_row)
            found += [("", f) for f in r.found]
            understood += [("upd", f) for f in r.found]
        self._settle_filled()
        self._understood = understood
        self._show_found(found)
        self._tint(capture_facts.understood_phrases(found))
        self.refresh()

    def _settle_filled(self) -> None:
        """A tint on the one or two fields Parse and populate filled. When it filled more, each has only its dot, since a tint on
        most of a window marks nothing (the playbook's rule, release 5.60)."""
        fields = [*self.__dict__.get("_fields", {}).values(), self.title]
        filled = [t for t in (w.line if isinstance(w, DateField) else w for w in fields) if t.property("filled")]
        for target in filled:
            set_filled(target, True, value="dot" if len(filled) > MOST_FILLED else True)

    @staticmethod
    def _hours_read(r: Any, lead: HoursRow, assignee: HoursRow) -> None:
        """Parse and populate reads a total, so a box it filled means hours in all."""
        for f in r.found:
            if not f.why and f.key in ("lead_hours", "assignee_hours"):
                (lead if f.key == "lead_hours" else assignee).set_per_day(False)

    def _fill(self, prefix: str, r: Any) -> None:
        fields = self.__dict__.get("_fields", {})
        title_widget = {"new.title": self.title}
        for f in r.found:
            if f.key in ("labels", "leads", "assignees") or f.why:
                continue
            key = "current_status" if f.key == "status" else f"ref:{f.field}" if f.key == "refs" else f.key
            name = f"{prefix}.{key}"
            widget = title_widget.get(name) or fields.get(name)
            if widget is None:
                continue
            if name in self.touched:
                f.why = "Not filled: you typed in this field."
                continue
            value = r.refs[f.field] if f.key == "refs" else getattr(r, f.key)
            self._setting = True
            if isinstance(widget, DateField):
                widget.set_value(value.isoformat() if value else None)
                target = widget.line
            elif isinstance(widget, HoursField):
                widget.set_value(value)
                target = widget
            elif isinstance(widget, QComboBox):
                widget.setCurrentText(value or "No recurrence")
                target = widget
            elif isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
                target = widget
            elif isinstance(widget, QPlainTextEdit):
                widget.setPlainText(value)
                target = widget
            else:
                widget.setText(value)
                target = widget
            self._setting = False
            set_filled(target, True)

    def _clear_found(self) -> None:
        """Before Parse and populate runs, or after Clear: no tint in the text and no line (its placeholder with hints on).
        The chips stay: they're the fields' values (release 5.188)."""
        self._understood = []
        self._tint([])
        self.found_label.setText(FOUND_EMPTY.format(text2=C.text2) if LOOK.show_help else "")
        self.found_label.setVisible(LOOK.show_help)
        self.found_box.setToolTip("")
        self.clear_found.hide()
        set_filled(self.found_box, False, "empty", True)
        self._show_found_box()

    def _show_found(self, found: list[tuple[str, Found]]) -> None:
        """After a parse: the line says what no chip does, "Nothing found" (and the fields open, to be filled by hand), or the
        finds Parse didn't fill, each with why; where each value came from is in the box's tooltip and on its chip."""
        missed = [(lead, f) for lead, f in found if f.why]
        if not found:
            self.found_label.setText(f"<span style='color:{C.text2}'>Nothing found. Fill in the fields by hand.</span>")
        elif missed:
            self.found_label.setText(f"<span style='color:{C.caution}'>" + " &nbsp;·&nbsp; ".join(
                f"<b>{esc(lead + f.field)}</b> {esc(f.value[:40])}: {esc(f.why)}" for lead, f in missed) + "</span>")
        else:
            self.found_label.setText("")
        self.found_label.setVisible(bool(self.found_label.text()))
        if found:
            self.found_box.setToolTip("<br>".join(f"<b>{esc(lead + f.field)}</b> from “{esc(f.source[:80])}”" for lead, f in found))
        self.clear_found.show()
        set_filled(self.found_box, False, "empty", False)
        if not found:
            self._set_fields_open(True)
        self._show_found_box()

    def _show_found_box(self) -> None:
        """The box shows when it has a chip, More fields (for an item to make; an update's are behind More, at its row's end,
        release 5.337), a line, or, with hints on, its placeholder."""
        new = self._making()
        self.fact_chips.more_chip.setVisible(new)
        self.found_box.setVisible(new or bool(self.fact_chips.chips) or not self.found_label.isHidden())

    # ---- the facts' chips and the fields behind More fields (release 5.188, decision 861) ----
    def _tint(self, phrases: list[tuple[str, str]]) -> None:
        """Tint the understood words, as colours, not a change to the text: no draft is marked changed."""
        self._highlighting = True
        try:
            self.highlighter.set_understood(phrases)
        finally:
            self._highlighting = False

    def _set_fields_open(self, on: bool) -> None:
        """Show or hide the New task and Update fields, as the More fields chip does."""
        self.fact_popover.close_it(back=False)
        self.fields_open = on
        self.n_main.setVisible(on)
        self.u_main.setVisible(on)
        self.fact_chips.set_more(on)
        opened = self._home_there() and (on or self._more_changed())
        self.upd_group.setVisible(opened)
        for row in (self.u_lead_row, self.u_asg_row) if opened else ():  # told only of a change while hidden (release 5.307)
            row.set_routine(self.u_recurrence.currentIndex() > 0)
        self.update_row.sync(self.update_row.home, self._own_status(), on)
        self._fit_timer.start()

    def _sync_covered(self) -> None:
        """The New task fields an item to make's bubble covers, out of sight for one (decision 1686); Make it a task, with no
        chip in the box, keeps them."""
        shown = bool(self.from_capture)
        for w in self.n_covered:
            if w.isHidden() == shown:
                w.setVisible(shown)
        self.n_urgent_info.setMaximumWidth(16777215 if shown else 0)  # its own look hides it with the hints off
        if shown != self._covered_shown:
            self._covered_shown = shown
            grid, reminder, recurrence = self._n_moving
            for w, at in ((reminder, (0, 1) if shown else (0, 0)), (recurrence, (1, 0) if shown else (0, 1))):
                grid.removeWidget(w)
                grid.addWidget(w, *at)
            self._name_more()

    def open_new_fields(self) -> None:
        """More fields…, in an item to make's bubble: the fields the bubble hasn't, all of them, the first ready."""
        self._set_more(self.n_more, self.n_more_button, True)
        self._set_fields_open(True)
        self.refresh()
        self.n_deadline.line.setFocus()
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.n_more))

    def _more_pressed(self, on: bool) -> None:
        """More at the update line's end, or the More fields chip. An update's fields stay open while one of them differs from
        the item's (release 5.337, decision 1678)."""
        self._set_fields_open(on or self._more_changed())

    def _more_changed(self, changes: dict[str, Any] | None = None) -> bool:
        """Whether an update's field behind More differs from the item's (``changes``: ``update_changes``' answer, when known)."""
        if not self._home_there():
            return False
        if changes is None:
            changes = self.update_changes(self.ctx.model().tasks.get(self.task))
        return bool(set(changes) - {"state", "current_status"}) or self.update_key_dates() is not None

    def _own_status(self) -> str:
        """The home's own Latest update."""
        t = self.ctx.model().tasks.get(self.task) if self.task else None
        return t.current_status if t else ""

    def _chain_chips(self) -> None:
        """The chips in the Tab order where the line was: after Attach, before Clear."""
        capture_facts.chain_focus(self.attach_button, [*self.fact_chips.chips, self.fact_chips.more_chip], self.clear_found)

    @staticmethod
    def _field_focus(widget: QWidget) -> QWidget:
        """The part of a field the keyboard goes to."""
        if isinstance(widget, DateField):
            return widget.line
        if isinstance(widget, ChipPicker):
            return widget.edit
        box = getattr(widget, "box", None)  # Waiting on
        return box if isinstance(box, QLineEdit) else widget

    def _open_fact(self, fact: capture_facts.Fact) -> None:
        """A chip pressed: with the fields open, its field in place, keyboard and all; with them shut, the field in a popover
        under the chip. The same chip again closes the popover."""
        if self.fact_popover.is_open() and self.fact_popover.key == fact.key:
            self.fact_popover.close_it()
            return
        if fact.widget is None:
            self._set_fields_open(True)
            return
        focus = self._field_focus(fact.widget)
        if self.fields_open:
            for box, button in ((self.n_more, self.n_more_button), (self.u_more, self.u_more_button)):
                if box.isAncestorOf(fact.widget) and box.isHidden():
                    self._set_more(box, button, True)
            self.scroll.ensureWidgetVisible(fact.widget)
            focus.setFocus()
            return
        blocks = (self.n_main, self.n_more, self.u_main, self.u_more)
        wrapper = capture_facts.wrapper_of(fact.widget, blocks)
        chip = self.fact_chips.chip_for(fact.key)
        home = capture_facts.home_of(wrapper, wrapper.parentWidget().layout()) if wrapper is not None else None
        if wrapper is None or chip is None or home is None:
            self._set_fields_open(True)
            focus.setFocus()
            return
        self.fact_popover.open_for(chip, wrapper, home, focus)

    # ================= Copy prompt =================
    def _load_summary_types(self) -> None:
        current = self.prompt_type.currentText()
        self._summary_types = load_summary_types(self.ctx.data_root)
        self.prompt_type.clear()
        self.prompt_type.addItems([st.name for st in self._summary_types])
        if current:
            self.prompt_type.setCurrentText(current)

    def copy_prompt(self) -> None:
        if not self._summary_types:
            self._fail("There are no summary types in Config\\prompts.", self.prompt_type)
            return
        st = self._summary_types[self.prompt_type.currentIndex()]
        # The markup, as saved: an LLM reads Markdown's bold and lists (mods log round 2, M0045).
        text = "\n\n".join(x for x in [self.content.value()[0].strip(), *self._email_texts()] if x)
        cap = self.ctx.settings.extracted_text_cap_chars
        file_texts = [(e.row.name, extract_text(Path(e.row.path), cap).text) for e in self.files if e.row.path and not keeps_no_text(e.row.path)]
        blocks = capture_blocks(st, self.ctx.model(), text, file_texts, self.task)
        if not blocks:
            self._fail("Type or paste something first. This summary type sends the capture's content text."
                       if "raw_text_latest" in st.fields else "Pick a task first. This summary type sends the task's records.", self.content)
            return
        prompt = prompt_text(st, blocks)
        QGuiApplication.clipboard().setText(prompt)
        warn = self.ctx.settings.prompt_warn_chars
        long_note = f" That's long (over {warn}); check the LLM takes that much." if len(prompt) > warn else ""
        self.ctx.notify("Prompt copied", f"{len(prompt)} characters.{long_note} Paste the answer into Summary.")
        self._show_summary(True)

    def _show_summary(self, on: bool) -> None:
        self.summary_field.setVisible(on)
        if on:
            self.summary.setFocus()

    def _toggle_more(self, box: QWidget, button: QPushButton) -> None:
        self._set_more(box, button, box.isHidden())

    @staticmethod
    def _set_more(box: QWidget, button: QPushButton, on: bool) -> None:
        box.setVisible(on)
        set_fold(button, button.text(), on)

    # ================= Save =================
    def _fail(self, message: str, focus: QWidget | None = None) -> None:
        if self.pinned and not self._saving:  # a problem with something added, or a type, shows on the pinned window
            self.pin_window.show_message(message)
            return
        if self.pinned:  # Save couldn't save: the full window shows where to fix it
            self.unpin()
        self.error.setText(message)
        self.error.show()
        self.scroll.ensureWidgetVisible(self.error)
        if focus is not None and hasattr(self, "n_main") and (self.n_main.isAncestorOf(focus) or self.u_main.isAncestorOf(focus)):
            if not self.fields_open:  # the field at fault is behind More fields: open them (release 5.188)
                self._set_fields_open(True)
            for box, button in ((self.n_more, self.n_more_button), (self.u_more, self.u_more_button)):
                if box.isAncestorOf(focus) and box.isHidden():
                    self._set_more(box, button, True)
            self.scroll.ensureWidgetVisible(focus)
        if focus is not None:
            focus.setFocus()

    @staticmethod
    def _hours_values(lead: HoursRow, assignee: HoursRow) -> dict[str, Any]:
        """Each role's hours: a rate, whose total is worked out, or a total, with no rate (decisions 189, 260)."""
        out: dict[str, Any] = {}
        for row, hours in ((lead, "lead_hours"), (assignee, "assignee_hours")):
            out.update(hours_values(hours, row.unit_name(), row.number()))
        return out

    def _chips_people(self, chips: ChipPicker) -> list[Who]:
        return [Who(name=c.value) if c.new else Who(c.value) for c in chips.chips()]

    def update_values(self) -> dict[str, Any]:
        """The Update fields' values, in the form tasks.update_task takes them."""
        recurrence = self.u_recurrence.currentText() if self.u_recurrence.currentIndex() else None
        return {
            "state": capture_waiting.state_of(self.u_state), "current_status": self.update_row.words() or self._own_status(), "due": self.u_due.value(),
            "deadline": self.u_deadline.value(), "deadline_desc": self.u_deadline_desc.text().strip() or None,
            "leads": self._chips_people(self.u_leads), "assignees": self._chips_people(self.u_assignees),
            **self._hours_values(self.u_lead_row, self.u_asg_row), "duration": typed_days(self.u_duration), "calendar_days": self.u_calendar.isChecked(),
            "start": self.u_start.value(), "reminder": self.u_reminder.value(), "recurrence": recurrence,
            "repeat_until": self.u_repeat.value() if recurrence else None, "urgent": self.u_urgent.isChecked(), "meeting": self.u_meeting.isChecked(),
            "plant_event": self.u_plant.isChecked(), "references": {name: box.text().strip() for name, box in self.u_refs.items()},
        }

    def update_changes(self, t: Any) -> dict[str, Any]:
        """The Update fields that differ from the task: only these are changed."""
        if t is None:
            return {}
        current = {
            "state": t.state, "current_status": t.current_status, "due": t.due, "deadline": t.deadline, "deadline_desc": t.deadline_desc,
            "leads": [Who(p) for p in t.leads], "assignees": [Who(p) for p in t.assignees], "lead_hours": t.lead_hours,
            "assignee_hours": t.assignee_hours, "start": start_of(t).isoformat(), "reminder": t.reminder, "recurrence": t.recurrence,
            "repeat_until": t.repeat_until, "urgent": t.urgent, "meeting": t.meeting, "plant_event": t.plant_event, "duration": t.duration,
            "calendar_days": t.calendar_days, "lead_per_day": t.lead_per_day, "assignee_per_day": t.assignee_per_day,
            "lead_per_week": t.lead_per_week, "assignee_per_week": t.assignee_per_week,
        }
        values = self.update_values()
        out = {k: v for k, v in values.items() if k != "references" and v != current[k]}
        refs = {name: v for name, v in values["references"].items() if v != t.references.get(name, "")}
        if refs:  # only the reference fields that changed (release 5.9)
            out["references"] = refs
        return out

    def _check_fields(self) -> bool:
        groups = []
        new, there = self._making(), self._home_there()
        if new:
            groups += [(self.n_due, "Due"), (self.n_deadline, "Deadline"), (self.n_start, "Start"), (self.n_reminder, "Reminder"),
                       (self.n_repeat, "Repeat until"), (self.n_lead_hours, "Lead hours"), (self.n_asg_hours, "Assignee hours")]
        if there:
            groups += [(self.u_due, "Due"), (self.u_deadline, "Deadline"), (self.u_start, "Start"), (self.u_reminder, "Reminder"),
                       (self.u_repeat, "Repeat until"), (self.u_lead_hours, "Lead hours"), (self.u_asg_hours, "Assignee hours")]
        for w, name in groups:
            if not w.is_valid():
                hours = isinstance(w, HoursField)
                self._fail(f"{name} isn't {'a number of hours' if hours else 'a date. Use YYYY-MM-DD'}.", w if hours else w.line)
                return False
        for on, box in ((new, self.n_duration), (there, self.u_duration)):
            if on and not days_valid(box):
                self._fail(BAD_DURATION, box)
                return False
        for on, editor in ((new, self.n_keydates), (there, self.u_keydates)):
            p = editor.problem() if on else None
            if p:
                self._fail(p[0], p[1])
                return False
        return True

    def _check_task_box(self) -> bool:
        """Words left in the item box, a new item with no name, one still asking what it goes under, or a home that can't be
        made as what it's set to, stop Save with the cursor in the box (release 5.268, decisions 1304 and 1305; release
        5.337, decision 1671)."""
        box = self.task_box
        if self._line_astray():
            self._fail(LINE_ASTRAY, box)
            return False
        if box.words():
            self._fail(f"“{box.words()}” isn't picked: Enter in the item box picks it.", box)
            return False
        if box.naming and not self.meeting_on:
            self._fail(f"Name the new item first, or press Backspace in the item box to use {box.path[-1] if box.path else 'the one shown'} itself.", box)
            return False
        if box.asking():
            self._fail(f"Say what “{box.makes[-1]}” goes under first.", box)
            return False
        refused = self._make_refusal(0, box.kind_of(0)) if box.makes else ""
        if refused:
            self._fail(refused, box)
            return False
        return True

    def update_key_dates(self) -> list[KeyDateRow] | None:
        """Update's key dates when they differ from the task's own (release 5.31), else None."""
        rows = self.u_keydates.rows()
        return rows if rows != self._u_keydates_were else None

    def draft(self) -> CaptureDraft:
        """Everything in the window, ready for save_capture. A home to make is its new task, named by the item box, and the
        items above it its chain, top down (release 5.337, decision 1672); in meeting notes the whole chain is made and the
        meeting goes under its lowest (release 5.328)."""
        makes, made_as = self.task_box.makes, self.task_box.make_kinds()
        named = self._making() and not self.from_capture
        above = 1 if named else 0
        recurrence = self.n_recurrence.currentText() if self.n_recurrence.currentIndex() else None
        # A plant event's Start counts only when it was typed or Parse and populate read it: the field starts at today,
        # and an event with no Start is one day (release 5.30).
        start = self.n_start.value()
        if self.n_plant.isChecked() and "new.start" not in self.touched and not self.n_start.line.property("filled"):
            start = None
        new = NewTaskFields(
            title=self.title.text() if not named else makes[0] if makes else "", named=named, kind=made_as[0] if named and makes else kinds.TASK,
            current_status=self.update_row.words() if self._making() else "", labels=self.n_labels.values(), inherit_labels=self.n_inherit.isChecked(),
            leads=self._chips_people(self.n_leads), assignees=self._chips_people(self.n_assignees), due=self.n_due.value(),
            deadline=self.n_deadline.value(), deadline_desc=self.n_deadline_desc.text().strip() or None, urgent=self.n_urgent.isChecked(),
            meeting=self.n_meeting.isChecked(), state=capture_waiting.state_of(self.n_state), start=start, reminder=self.n_reminder.value(),
            recurrence=recurrence, repeat_until=self.n_repeat.value() if recurrence else None,
            plant_event=self.n_plant.isChecked(), references={name: box.text().strip() for name, box in self.n_refs.items() if box.text().strip()},
            key_dates=self.n_keydates.rows(), duration=typed_days(self.n_duration), calendar_days=self.n_calendar.isChecked(),
            **self._hours_values(self.n_lead_row, self.n_asg_row),
        )
        if new.named and new.kind == kinds.COLLECTION:  # its bubble has its kind only (decision 1683): what it held as a task stays here
            new = replace(new, labels=[], leads=[], assignees=[], due=None, urgent=False, start=None, key_dates=[])
        t = self.ctx.model().tasks.get(self.task) if self.task else None
        summary_type = self._summary_types[self.prompt_type.currentIndex()].name if not self.summary_field.isHidden() and self._summary_types else None
        content, formatted = self.content.value()
        types = self.types
        return CaptureDraft(
            content=content, formatted=formatted, task=self.task, types=types, files=self._file_rows() + self._text_rows(),
            agenda=self._targets(), summary=self.summary.toPlainText() if not self.summary_field.isHidden() else "",
            summary_type=summary_type, new_task=new, update=self.update_changes(t) if "update" in types else {},
            update_key_dates=self.update_key_dates() if "update" in types and t else None,
            from_capture=self.from_capture, quick=self._quick(),
            # The meeting's name only when typed (or given, as a Today meeting's row gives one), as a draft keeps it: else
            # Save names it then (``save.meeting_name``), against what's saved by then, so two windows' discussions on one
            # day are "Discussion" and "Discussion 2" (release 5.253, decision 1159).
            meeting=self.meeting_on, meeting_name=self.meet_name.text() if self.meeting_on and self._meet_name_typed else "",
            agenda_ticks=dict(self.agenda_ticks),
            meeting_day=self.meet_day if self.meeting_on else "", agenda_from=self.agenda_from, transcript=self.tabs.transcript_text(),
            item_overrides={k: dict(v) for k, v in self.item_ov.items()}, refs=dict(self.ref_ids), waiting_on=self.waiting_on(),
            chain=list(reversed(makes[above:])), chain_kinds=list(reversed(made_as[above:])),  # top down (release 5.268, decision 1305)
            chain_fields=[self.task_box.fields_of(i).dumps() for i in reversed(range(above, len(makes)))],  # their bubbles' (1685)
        )

    # ---- Waiting on a reply (release 5.166, decision 762; docrepo.ui.capture_waiting) ----
    def _sync_waiting(self) -> None:
        """Each Waiting on row shows while its State list has Waiting on a reply and shows itself (``UpdateRow``)."""
        if hasattr(self, "update_row"):
            self.update_row.sync_waiting()

    def waiting_on(self) -> list[str] | None:
        """Who the saved item waits on: the home's, new or there; None when its State isn't Waiting on a reply."""
        return self.update_row.waiting_on() if self._home_said() else None

    def save(self) -> None:
        if self.pages.currentIndex() == 1:
            self.mods.save()
            return
        self.fact_popover.close_it(back=False)  # its field goes home before anything reads it (release 5.188)
        if not self.item_bubble.ready():
            return
        self._saving = True
        self._sync_home()  # what's compared with is the item as it is now (release 5.337)
        try:
            if self._items_timer.isActive():  # keys just before Save: a # among them still fills the task picker
                self.read_items()
            # A path typed just before Save is looked for, and one DocRepo couldn't find is kept even with the cursor still
            # on its line (release 5.214, decision 923).
            if self._path_timer.isActive():
                self._path_timer.stop()
                self._sync_paths()
            self._keep_unfound_paths(everywhere=True)
            if not self._check_fields() or not self._check_task_box():
                return
            draft = self.draft()
            try:  # what's missing is said before anything is asked: a question about a meeting with no name can't name it (5.343)
                check_form(self.ctx.model(), draft, self.ctx.now().date())
            except SaveError as e:
                self._refused(e)
                return
            # A file DocRepo holds already, or likely a version of one, is asked about first (release 5.206, decisions 915 and
            # 916): Esc stops the save here, with nothing written.
            if not file_versions.check(self, draft):
                return
            from docrepo.ui import projects_ui  # an Update closing a project with open work asks first (release 5.240, decision 1062)
            if not projects_ui.check_update(self, draft):
                return
            # Notes on a meeting with no project or task that make follow-ups ask where they go (release 5.343, decision 1735).
            if not meeting_place.check(self, draft):
                return
            # A note can go straight onto its task's page (release 5.69): any page open with unsaved typing is saved first.
            self.ctx.save_open_pages()
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                result = save_capture(self.ctx.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, draft, self.ctx.now())
            except (SaveError, tasks.TaskError) as e:  # a TaskError: an item can't be made with what its bubble was given
                QGuiApplication.restoreOverrideCursor()
                self._refused(e)
                self.read_items()  # an answer given to where the follow-ups go is said over them, for the next Save (5.343)
                return
            QGuiApplication.restoreOverrideCursor()
        finally:
            self._saving = False
        usage_count.step("capture.saved")  # release 5.322
        self.ctx.keep(result.model)  # release 5.303: the Model the save read after, so what's drawn next doesn't read again
        found = list(result.problems)
        message = result.message
        if self.ctx.settings.outlook_categories and result.filed_emails:  # release 5.33
            marked, trouble = outlook.mark_filed(result.filed_emails, self.ctx.model(), self.ctx.settings.outlook_category_colour)
            message += f" Marked {marked} email{'s' if marked != 1 else ''} in Outlook with {'its' if len(result.filed_emails) == 1 else 'their'} task's name." if marked else ""
            found += trouble
        problems = (" Problems: " + " ".join(found)) if found else ""
        self.ctx.notify("Saved", message + problems)
        if found:  # release 5.91: kept for the session, and shown until they're opened
            folder = None
            c = self.ctx.model().captures.get(result.capture_id) if result.capture_id else None
            if c is not None:
                folder = captures.capture_folder(self.ctx.data_root, c.id, c.saved)
            self.ctx.problem_log.add(Problems(self.ctx.now(), message, found, folder))
        self.problems_line.refresh()
        # Save's Undo (release 5.91): for a capture that made or changed nothing else, its form is kept as a draft first, so
        # Undo can discard the capture ("undone") and open the draft again. Nothing is deleted.
        draft_id = self.draft_id if can_undo(result) and self.keep_draft(closing=True) else None
        self.reset_draft()
        done = self.forget_draft()  # its draft, if it was one, is done: to System\Drafts\Done
        if draft_id and done:
            result.undo = self._save_undo(result.capture_id, done, draft_id)
            self._offer_undo(f"Saved {result.capture_id}.", result.undo)
        self._close_pin()
        self.hide()
        self.saved.emit(result)

    def _refused(self, e: Exception) -> None:
        """Why Save couldn't, with the cursor on what's at fault."""
        self._fail(str(e), {"task": self.task_box, "title": self.title if self.from_capture else self.task_box, "content": self.content, "meeting": self.meet_name,
                            "agenda": self.agenda.edit}.get(getattr(e, "focus", "task")))

    def _save_undo(self, capture_id: str, done: str, draft_id: str) -> Callable[[], bool]:
        """Save's Undo: the capture is discarded with the reason "undone", and its draft comes back from Done into the window.
        Once only; False when it couldn't be undone, with why in the footer."""
        used = []

        def undo() -> bool:
            if used:
                return False
            used.append(True)
            try:
                edits.discard_capture(self.ctx.conn, self.ctx.data_root, self.ctx.fs, capture_id, UNDONE, self.ctx.now(), off_edited_pages=True)
            except (edits.EditError, OSError, sqlite3.Error) as e:
                self.draft_label.setText(f"{capture_id} couldn't be undone: {e}")
                return False
            try:
                drafts.bring_back(self.ctx.fs, self.ctx.data_root, done, draft_id)
            except OSError as e:
                self.draft_label.setText(f"{capture_id} is discarded, but its draft couldn't come back ({type(e).__name__}). "
                                         "It's in System\\Drafts\\Done.")
                return True
            log.info("save undone: %s discarded, draft %s back", capture_id, draft_id)
            self.open_draft(draft_id)
            self.draft_label.setText(f"{capture_id} is undone: it's discarded, and your capture is back to save again.")
            return True

        return undo


def read_msg_file(path: Path) -> EmailItem:
    """A .msg file dropped from File Explorer (release 5.33): read without Outlook, and kept as it is; through Outlook
    only when DocRepo's own reader can't read it."""
    try:
        return msg.read(path.read_bytes())
    except (OSError, msg.MsgError):
        return outlook.open_msg_file(path)


def _as_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None
