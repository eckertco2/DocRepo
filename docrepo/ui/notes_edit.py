"""A task's notes page, edited in place on its task page (release 5.25; the notes page plan, decisions 95 to 120).

``NotesEdit`` is the capture window's ``RichEdit`` (decision 117: Qt's own text box, no new package) holding one page
(``docrepo.notes_page``): DocRepo's formatting and lists, headings of any text at three levels that fold, captions
that start each capture's block, and file lines. It's as tall as its text: the task page's one scroll holds it, with
the facts above and the history below (``task_pane``).

- **Headings** (decision 118): Ctrl+Alt+1 and 2, OneNote's keys, make the line a heading; Ctrl+Alt+0 makes it text
  again. Alt+Shift+D adds today's date as a heading at the caret (decision 110). Each heading folds, from the arrow
  beside it, or Alt+Shift+- and Alt+Shift++ for the section the caret is in. A folded heading says how many captures
  (or lines) it holds, and the arrow keys pass over its section. Which headings are folded is kept for each task.
- **Captions** (decisions 109 and 120): a click opens the capture. Typing on one goes to the line below; Backspace or
  Delete on one removes it, and its capture is then no longer on the page. Enter on a heading or a caption starts a
  line of text under it, and Backspace and Delete never join a line to one.
- **File lines** open the document.
- **Task lines** (release 5.150, the notes syntax plan's decision 652) are drawn as their task's tile, from ``tile_of``: the
  title, cut as a page's tiles are, with the state's circle before it (``tile_state``, the state menu) and the marks and
  days at the line's right; a right-click is the tile's menu (``tile_menu``). The page keeps the line as written
  (``PAGE_LINE``). **Change lines** and **set lines** (decisions 653, 654 and 657) are their words and, in grey, what
  they did, kept whole as a task line is; a click on one opens the task it changed, unless it's ``page_task``.
- **Copy and paste** inside the page keep whole lines as they are (headings, captions, lists); a line's words go in at
  the caret. Text from elsewhere comes in as ``RichEdit`` takes it.
- **Moving lines** (Alt+Shift+Up and Down) moves a line with the list items under it, or a folded heading with its
  section, keeping what each line is.
- **Saving** happens a moment after typing stops, and when the page loses the caret (``changed``).
- **Pictures, files and tables** (release 5.27, decisions 124 to 128): a picture pasted (``image_pasted``) or a file
  dropped (``files_dropped``) becomes a capture of the page's, which the browse window makes; ``insert_item`` then puts
  its picture or file line at the caret, with an empty list item under it for its description. A picture shows at its
  own size up to the page's width, from ``picture_path``. A table pasted from Excel, Word, Outlook or a web page stays a
  table (one line of text a cell, merged cells split); Tab and Shift+Tab go between cells, Tab in the last adds a row,
  Enter goes down a row, and right-click adds or removes rows and columns. ``insert_table`` makes one.
- **Checklists** (release 5.26): ``RichEdit``'s, on lines of text. The Checklist summary (``checklist_summary``) shows the
  page's checklist lines again, each row the line itself: ``checklist_blocks``, ``set_line_from``, ``remove_line``,
  ``add_check_item`` and ``go_to_block`` are what it uses.
- **Only the notes** (release 5.201, the notes history plan's decisions 890 to 896, ``docrepo.quiet_notes``): with
  ``show_added`` off (Notes ⋯ → Show what DocRepo added, off by default in the browse window), the page draws only the
  notes. Day headings, captions, set lines and lead lines are hidden blocks; an update-only capture's block, as DocRepo
  added it (``added_of``), is hidden too; a change line shows its words alone. Since release 5.266 (the notes tasks plan's
  release K, amending decision 891, whose paperclip retires) a file saved to the task isn't drawn: its file line is a
  hidden block unless its capture placed the file among words of its own (``placed_of``, release 5.255); a file dropped
  on the page (an attachment, with its description under it) and a picture are drawn. The page's lines are kept as they
  were: what it saves is what it read. Since release 5.290 a From the meeting block's lead line shows (call H17: it's
  the block's head, not something DocRepo added after).
- **A From the meeting block's turns** (release 5.290, stage H's part 2 of meeting processing; the design workspace's
  ``docs/mods/meeting-settle-plan.md``, decision 1396, calls H4 and H5): on its Said in line each turn ID and the word
  Notes are marked, as addresses are (never saved); hovering a turn shows its words from the meeting's transcript as the
  run reads it (``turns_of``, set by the browse window), and Ctrl+click opens the transcript there (``turn_opened``);
  Ctrl+click on Notes opens the meeting.
- **Tiles you type** (release 5.245, the design workspace's ``docs/mods/notes-tasks-plan.md``, release A: decisions 1083 to
  1087): Ctrl+T makes a line a tile to make, its circle dashed, and Enter, Tab and Shift+Tab type a list of them
  (``tile_edit``). The page keeps one as an item line, ``- **task, Book the crane``. Its task is made at the page's save
  once the caret has left it (``make_tiles``, set by the browse window), under the page's task, or a meeting's home
  task, or the tile it's under; the line is then its task line. A task line, made here or anywhere, is a made tile, edited
  in place: a click puts the caret in its name, a new name renames the task as the caret leaves the line
  (``tile_renamed``), Backspace on its empty name takes the line off the page and leaves the task (``tile_removed``),
  and Ctrl+click opens it. Its circle is the state menu and its right-click the tile's menu, as before; resting the
  pointer on its name is its task card (``tile_hover``). A task line whose task is gone is its words, a link, as before.
- **A tile's fields** (release 5.248, release B: decisions 1088 to 1091): the caret's tile shows its Who, Due and ⋯ pills
  (``tile_bubbles``); a tile to make keeps them on its item line and its making takes them, a made tile's go to its task
  at once (``tile_field_changed``, read back with ``tile_fields_of``). Once the caret leaves, a made tile is its circle
  and its name: its days, marks and flags show while it's open. Task details (``task_details``, Alt+Shift+T, kept per page
  by the browse window) says every tile's people and Due at its line's end.
- **A made tile's drawers** (release 5.259, release C: decision 1092): its Notes and Updates marks at its line's right end,
  on hover and while it's open, and the read-only drawer a mark or Alt+Down opens under its line (``drawers``, a
  ``tile_drawer.Drawers``, with ``drawer_of`` and ``all_updates`` set by the browse window). Alt+Up and Esc close it.
- **One way to nest** (release 5.260, release F: decisions 1094 to 1098, ``docrepo.nesting``): headings count at levels 1
  and 2 (``counted_level``), a topic and a subtopic; a level 3 already on a page is bold words leading its line, and
  Ctrl+Alt+3 makes none. On the quiet page a day heading is a **day line**, its date small and grey with a hairline after
  it, no level for folding, the outline or a topic's reach; with Show what DocRepo added on it's a heading, as before. The
  page keeps ``###`` and ``# Tue 10 Nov 2026`` as they are. Alt+Shift+1 and 2 fold the page to that level, Alt+Shift+0
  unfolds it (``fold_to``). Ctrl+], or Zoom in on a heading's arrow (its right-click), shows only that topic's section,
  and Ctrl+[ or Esc comes back out (``zoom``, a ``topic_zoom.Zoom``); ``where`` gives the day and topic a line is at, for
  the sticky line.
- **A project's notes** (release 5.266, release K: decisions 1104 to 1107, ``docrepo.ui.page_extras``): on a project's page
  (``is_project``), the grey Add a heading line at the top names its missing stock headings, each a click that writes it
  in its Settings place; and the Meetings heading, drawn above its first topic that isn't a stock heading, lists its
  meetings (``meetings_of``), folded until opened, each opened in place in a Notes drawer. Neither is text: the page's
  margins keep their room (``extras``, with ``base_top`` and ``outline(drawn=True)``).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date

import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QByteArray, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QTextBlockFormat, QTextCharFormat,
                           QTextCursor, QTextDocument, QTextFormat, QTextImageFormat, QTextLength, QTextListFormat, QTextTable,
                           QTextTableFormat)
from PySide6.QtWidgets import QMenu, QSizePolicy, QTextEdit, QWidget

from docrepo import markup, nesting, notes_page, quiet_notes, tile_fields
from docrepo.links import ADDRESS, read_address
from docrepo.notes_page import Line
from docrepo import task_tile
from docrepo.task_tile import page_title
from docrepo.ui import task_tile as tile_ui
from docrepo.ui import notes_look, page_extras, text_links, tile_drawer, tile_edit, tokens, topic_zoom
from docrepo.ui.icons import icon, tinted
from docrepo.ui.rich_edit import FOLDED, HEADING_SIZES, LEVEL_3_RETIRED, MARKER, MARKUP_MIME, NUMBERED, RichEdit, block_markup, heading_words_of

LEFT = 28   # the gutter beside the page, where the fold arrows and the captures' marks go
MARK = 14
#: Days older than this many days fold as a page opens, with the Notes menu's "Fold days older than two weeks" on for the
#: task (release 5.86, the task pane review's R9 and decision P7: off by default, since a folded day is hidden content).
OLD_DAYS = 14   # a capture's mark in the gutter (release 5.85, the task pane review's R3)
#: The mark for each kind of caption, by the first word of what it says ("Email from …", "File", "Update: …").
MARKS = {"Email": "mail", "File": "file", "Update": "update", "New": "task", "Decision": "decision", "Meeting": "agenda", "Note": "note"}
PAGE_MIME = "application/x-docrepo-notes-page"
#: What a pointer line shows before its words (release 5.143), as Task.md prints it; it isn't kept in its markup.
POINTER_MARK = "↪ "
#: A task, change or set line's page line as docs.db keeps it (release 5.150), kept on its characters: the editor shows
#: a task line as its task's tile and a change line as its words, so the line it writes back is this one.
PAGE_LINE = QTextFormat.Property.UserProperty.value + 11
#: The room before a tile's title in a task line, for its state circle (release 5.150, decision 652).
TILE_INDENT = 24
#: The kinds of line that are one link, written whole: typing goes to the line below and Backspace removes them.
LINKED = ("caption", "file", "task", "pointer", "lead", "change", "set")
#: The lines a block ends at, for where the caret lands for a line the quiet page leaves out (release 5.201).
BLOCK_ENDS = ("heading", "caption", "lead")
#: A From the meeting block's Said in line (release 5.290, ``meeting_file.from_meeting``), and the turns and Notes on it.
SAID_IN = "Said in:"
SAID_TOKEN = re.compile(r"\b(?:T\d{3,}|Notes)\b")
PROPORTIONAL = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
SAVE_AFTER_MS = 800
#: The widest a picture shows on the page, in pixels (release 5.27).
PICTURE_WIDTH = 560


def _grey() -> QColor:
    return QColor(tokens.colour("text2"))


def _faint() -> QColor:
    """A day's label (release 5.186, the redesign's decision 860): the third grey."""
    return QColor(tokens.colour("text3"))


#: The word a file line starts with (``notes_page.file_line``'s "File: Pump spec.docx, the vendor's datasheet").
FILE_WORD = "File: "
_NAME_END = re.compile(r"\.[A-Za-z0-9]{1,5}(?=, )")


def file_name_end(text: str, start: int = 0) -> int:
    """Where a file line's name ends, after ``start`` (release 5.114): at the ", " after its extension, else at the first
    ", ", else at the end. A name with a comma in it keeps its comma when it has an extension."""
    m = _NAME_END.search(text, start)
    if m:
        return m.end()
    comma = text.find(", ", start)
    return comma if comma >= 0 else len(text)


class NotesEdit(RichEdit):
    """The notes page's editor. ``changed`` carries the page to save; ``open_ref`` a capture's or document's ID."""

    changed = Signal(str)
    open_ref = Signal(str)
    #: Ctrl+click on a link or folder line ("opendoc:D000001"), or on an address in the words ("openurl:" and the address,
    #: quoted), for the browse window to open (release 5.67, round 6's decision 315). Since release 5.257 a link in the
    #: words: "openurl:" for a web address, "openpath:" for a path, then the address, quoted.
    open_link = Signal(str)
    message = Signal(str)
    folds_changed = Signal()
    files_dropped = Signal(list)  # local files dropped on the page (release 5.27)
    focus_changed = Signal(bool)  # the frame round the notes shows where you're typing (decision 130)
    page_set = Signal()  # a page was put in (``set_page``): the outline reads it at once (release 5.113)
    #: Move to task (release 5.143, decision 613): Alt+Shift+M or the right-click menu, for the window to pick a task.
    move_requested = Signal()
    #: A pointer line's Bring the lines back (decision 613): its move's key.
    bring_back = Signal(str)
    #: A task line drawn as its tile (release 5.150, decision 652): its circle clicked (the task, where the state menu
    #: goes), and a right-click on it (the task, where the tile's menu goes).
    tile_state = Signal(str, QPoint)
    tile_menu = Signal(str, QPoint)
    #: A made tile renamed (release 5.245, decision 1087): its task and its new name, as the caret leaves its line.
    tile_renamed = Signal(str, str)
    #: A made tile's line taken off the page by Backspace on its empty name: its task and its title. The task stays.
    tile_removed = Signal(str, str)
    #: The pointer came onto a made tile's name (its task), or off every tile (""): its task card (release 5.218's).
    tile_hover = Signal(str)
    #: A made tile's field changed in its bubble (release 5.248, decision 1088): its task, what ("who", "due", "pick" or
    #: "unpick") and the value (the people as (ID, name), the Due, or the ``tile_fields.Pick``).
    tile_field_changed = Signal(str, str, object)
    #: Task details turned on or off by its key (release 5.248, decision 1091), for the browse window to keep for the page.
    details_toggled = Signal(bool)
    #: An Updates drawer's All updates (release 5.259, decision 1092): its tile's task, to open with its History unfolded.
    all_updates = Signal(str)
    #: A zoom into a topic (release 5.260, decision 1098) about to change, in (True) or out (False), and changed: the pane
    #: keeps the place and says the way back on the sticky line.
    zooming = Signal(bool)
    zoom_changed = Signal()
    #: Ctrl+click on a turn on a From the meeting block's Said in line (release 5.290): the meeting and the turn.
    turn_opened = Signal(str, str)
    #: A meeting's turns as the run reads them, and whether they're cleaned (``meeting_steps.meeting_turns``), or None:
    #: set by the browse window (release 5.290).
    turns_of = None
    takes_pictures = True
    takes_tiles = True  # Ctrl+T (release 5.245)
    takes_headings = True  # the format bar's Heading menu (release 5.28); the page folds its headings itself
    #: A document's file, for its picture: set by the browse window.
    picture_path = None
    #: A task's tile (``docrepo.task_tile.Tile``) for its task line, or None to draw the line as its words: set by the
    #: browse window (release 5.150).
    tile_of = None
    #: An update-only capture's blocks as DocRepo added it, the lines after its caption (``quiet_notes.Added.candidates``), or
    #: None: set by the browse window (release 5.201).
    added_of = None
    #: Whether a file line's document was placed among its capture's own words (release 5.255), so the quiet page draws it
    #: (release 5.266, ``quiet_notes.placed``): set by the browse window; None, and no file line is drawn there.
    placed_of: Callable[[str], bool] | None = None
    #: Makes the tasks of the page's tiles to make (release 5.245, decision 1086): given each one's (name, parent), its
    #: parent a task, the number of one before it, or None for the page's home, the tasks made, in order; None when they
    #: weren't. Set by the browse window; None, and tiles wait as item lines.
    make_tiles: Callable[[list[tuple[str, str | int | None]]], list[str] | None] | None = None
    #: A made tile's fields (release 5.248): given its task, ``tile_fields.Fields`` as the model has them. Set by the browse
    #: window; None, and a made tile's pills are empty.
    tile_fields_of: Callable[[str], tile_fields.Fields] | None = None
    #: A made tile's Task details (release 5.248): given its task, (its people's names, its Due, whether it's closed).
    tile_people_of: Callable[[str], tuple[list[str], str, bool]] | None = None
    #: The picture a marked-up copy was made from (release 5.256): given a picture's document, the first picture's, or None
    #: when it isn't a marked-up copy. Set by the browse window; None, and the menu has no Start again from the original.
    marked_from_of: Callable[[str], str | None] | None = None
    #: A made tile's drawers (release 5.259, decision 1092): given its task, ``docrepo.drawers.Drawers``, what its Notes and
    #: Updates drawers show, or None. Set by the browse window; None, and the page's tiles have no drawers.
    drawer_of = None
    #: Whether a task is a project (release 5.266, release K): its page draws the Add a heading line and the Meetings
    #: heading (``extras``). Set by the browse window; None, and no page draws them.
    is_project: Callable[[str], bool] | None = None
    #: A project's meetings for its Meetings heading (``project_notes.meetings``): set by the browse window.
    meetings_of: Callable[[str], list] | None = None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("notesPage")
        # The notes' words at their own size (release 5.181, decision 849), in Georgia since release 5.282 (decision 1311):
        # RichEdit sets it, rather than the style sheet, so the pane measures its line with the font the words have.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.viewport().setMouseTracking(True)
        self.setPlaceholderText("Notes for this task. Captures saved on it are added here; type anywhere.")
        self.saved_body = ""     # the page as docs.db holds it, as far as this editor knows
        # The picture that last asked for the markup window (release 5.256): (its document, where its character is), so
        # the marked-up copy goes in that picture's place, whichever page in which window asked.
        self.picture_asked: tuple[str, int] | None = None
        self.day_headings = False
        #: Show what DocRepo added (release 5.201, decision 895): on, the page draws everything, as before; off, only the
        #: notes. On here, so a bare editor draws a page as it's kept; the browse window sets it from the owner's setting.
        self.show_added = True
        self._hidden: set[int] = set()        # the blocks only the notes leaves out, by number (``_quiet_layout``)
        self._run_lines: set[int] = set()     # the file lines it leaves out (release 5.266), carried with the line above
        self._fresh: set[str] = set()         # documents put on the page since it was set: they show until it's set again
        self.page_task = ""      # the task whose page this is: a change line on it isn't a link (release 5.150)
        self.on_page_key = None  # the pane's Page Up and Page Down: this box is as tall as its text
        self._quiet = self._moving = False
        self._hover = -1
        # Addresses in the words, underlined as they're typed, a moment after the last key (release 5.67).
        self._addresses = QTimer(self, singleShot=True, interval=250, timeout=self.mark_addresses)
        self.document().contentsChanged.connect(self._addresses.start)
        self._clip = None
        self._clip_lines = False
        self._clip_first = None  # the first copied line's format and list, which Qt's fragment loses
        self._clip_token = 0
        self._blocks = 0
        self._in_tile: QTextCursor | None = None  # the tile the caret is in, followed as the page changes (release 5.245)
        self._making = False
        self._hover_tile = ""
        self._pages = 0  # how many pages were put in, so a making knows the page it read is still there
        self.task_details = False  # release 5.248 (decision 1091): set per page by the browse window
        self.drawers = tile_drawer.Drawers(self)  # a made tile's Notes and Updates (release 5.259, decision 1092)
        self.zoom = topic_zoom.Zoom(self)  # one topic's section alone (release 5.260, decision 1098)
        self.extras = page_extras.PageExtras(self)  # a project's Add a heading line and Meetings heading (release 5.266)
        self.zoom_room = 0  # while zoomed, the box's least height: room for its heading to scroll to the top (the task page's)
        doc = self.document()
        doc.documentLayout().documentSizeChanged.connect(lambda _: self._fit())
        doc.contentsChange.connect(self._contents_change)
        self.cursorPositionChanged.connect(self._cursor_moved)
        self.cursorPositionChanged.connect(self._track_tile)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_AFTER_MS)
        self._save_timer.timeout.connect(self.save_now)
        self._restructure = QTimer(self)
        self._restructure.setSingleShot(True)
        self._restructure.setInterval(0)
        self._restructure.timeout.connect(self.refold)
        self._keys.update({
            "Alt+Shift+D": self.add_today_heading,
            "Alt+Shift+M": self.move_requested.emit,  # Move to task (release 5.143)
            "Ctrl+Alt+1": lambda: self.set_heading(1), "Ctrl+Alt+2": lambda: self.set_heading(2),
            "Ctrl+Alt+3": lambda: self.set_heading(3), "Ctrl+Alt+0": lambda: self.set_heading(0),
            "Alt+Shift+-": lambda: self.fold_here(True), "Alt+Shift+_": lambda: self.fold_here(True),
            "Alt+Shift++": lambda: self.fold_here(False), "Alt+Shift+=": lambda: self.fold_here(False),
            "Alt+Shift+T": self.toggle_task_details,  # Task details (release 5.248, decision 1091)
        })

    # ---- what a block is ----
    def blocks(self):
        b = self.document().begin()
        while b.isValid():
            yield b
            b = b.next()

    @staticmethod
    def ref_of(block) -> tuple[str, str] | None:
        """A caption's or file line's ("capture" or "document", ID): a line that starts with its link."""
        task = tile_edit.task_of(block)
        if task:  # a made tile (release 5.245): its task, though no link
            return ("task", task)
        it = block.begin()
        if it.atEnd():
            return None
        href = it.fragment().charFormat().anchorHref()
        scheme, _, ref = href.partition(":")
        return (scheme, ref) if scheme in ("capture", "document", "task", "moved", "from", "change", "set") and ref else None

    def kind(self, block) -> str:
        """"heading", "caption", "file", "task" (a line that's one link to a task, release 5.83), "pointer" and "lead" (where
        lines went, and where they came from, release 5.143), "change" and "set" (release 5.150), "picture", "attachment",
        "cell" (in a table) or "text"; and since release 5.245 "tile", a tile to make (a made tile is a "task")."""
        if tile_edit.is_tile(block):
            return "task" if tile_edit.task_of(block) else "tile"
        if block.blockFormat().headingLevel():
            return "heading"
        if QTextCursor(block).currentTable() is not None:
            return "cell"
        it = block.begin()
        while not it.atEnd():
            if it.fragment().charFormat().isImageFormat() and not text_links.is_icon(it.fragment().charFormat()):
                return "picture"  # a path link's icon (release 5.257) is part of its words
            it += 1
        ref = self.ref_of(block)
        if ref:
            return {"capture": "caption", "task": "task", "moved": "pointer", "from": "lead", "change": "change", "set": "set"}.get(
                ref[0], "attachment" if block.textList() is not None else "file")
        return "text"

    # ---- one way to nest (release 5.260, the notes tasks plan's release F: decisions 1094 to 1098) ----
    @staticmethod
    def is_day(block) -> bool:
        """Whether ``block`` is a day heading, "# Tue 10 Nov 2026"."""
        return bool(block.blockFormat().headingLevel()) and notes_page.day_of(block.text()) is not None

    def day_line(self, block) -> bool:
        """Whether ``block`` is drawn as a day line (decision 1096): a day heading on the page that shows only the notes."""
        return self.quiet and self.is_day(block)

    def counted_level(self, block) -> int:
        """The level a line counts at for folding, the outline and a topic's reach (decisions 1095 and 1096): 1 or 2 for a
        heading, 0 for text, a retired level 3 and a day line."""
        level = block.blockFormat().headingLevel()
        return nesting.counted(level, level != 0 and notes_page.day_of(block.text()) is not None, self.quiet)

    def where(self, block) -> tuple[date | None, list[str]]:
        """The day and the topic path ``block`` is at (decision 1097): the sticky line's "Thu 3 Dec › Vendor quotes". With
        Show what DocRepo added on, a day heading ends the topics above it, as it does their reach, so the path stops there."""
        def above():
            b = block
            while b.isValid():
                if self.is_day(b):
                    yield 0, b.text(), notes_page.day_of(b.text())
                    if not self.quiet:
                        return
                else:
                    yield self.counted_level(b), b.text(), None
                b = b.previous()
        return nesting.where(above())

    def fold_to(self, level: int) -> None:
        """Alt+Shift+1 and 2 (decision 1094): the page folded to that level, every heading at it or deeper folded and those
        above it open; Alt+Shift+0 (``level`` 0): every heading open. Kept for the task, as any fold is."""
        for b in self.blocks():
            lv = self.counted_level(b)
            if lv:
                b.setUserState(FOLDED if nesting.folded_at(lv, level) else -1)
        self.extras.set_open(level == 0, emit=False)  # a project's Meetings heading folds with level 1 (release 5.266)
        self.refold()
        self.folds_changed.emit()
        if self.zoom.depth and level:
            self.message.emit("Folded inside the topic you're zoomed into. Ctrl+[ or Esc comes back out.")

    def list_open(self) -> bool:
        """Whether a list is open at the caret (the heading list's, or the window's @ and # list): its Esc comes first."""
        if self._heading_list is not None and self._heading_list.isVisible():
            return True
        return bool(self.other_list_open is not None and self.other_list_open())

    def links_here(self, block) -> bool:
        """Whether a line's words can be a link (release 5.257): a line of text's only, not a heading's, a caption's, a
        file's, a tile's or a table's."""
        return self.kind(block) == "text"

    def files_here(self, block) -> bool:
        """Whether a line's words can link to a file (release 5.324, decision 1599): text's, a table cell's, and a heading's
        that isn't a day's."""
        kind = self.kind(block)
        return kind in ("text", "cell") or (kind == "heading" and not self.is_day(block))

    def line_kind(self, block) -> str:
        return self.kind(block)

    # ---- only the notes (release 5.201, the notes history plan's decisions 890 to 896) ----
    @property
    def quiet(self) -> bool:
        """Whether the page draws only the notes: Show what DocRepo added is off."""
        return not self.show_added

    def set_show_added(self, on: bool) -> None:
        """Show what DocRepo added on or off: the page drawn again from what it holds, saved first, with its folds, the
        caret near where it was and the view where it was (a change line's words are drawn differently)."""
        if on == self.show_added:
            return
        self.save_now()
        caret, folds = self.textCursor().position(), self.folds()
        self.show_added = on
        self.set_page(self.saved_body, folds, self.day_headings)
        c = self.textCursor()
        c.setPosition(min(caret, max(0, self.document().characterCount() - 1)))
        self.setTextCursor(c)

    def hidden_here(self, block) -> bool:
        """Whether the quiet page leaves ``block`` out (``_quiet_layout``): it's hidden whatever the folds say."""
        return self.quiet and block.blockNumber() in self._hidden

    def _quiet_layout(self) -> None:
        """What the quiet page leaves out (decisions 891 to 894): captions, set lines and lead lines; an update-only
        capture's block as DocRepo added it; and since release 5.266 (release K, amending 891's paperclip) each file line
        whose file wasn't placed among a capture's words (``placed_of``). A file put on the page since it was set stays a
        line; a file dropped on the page (an attachment) and a picture are drawn. Since release 5.260 (decision 1096,
        amending 892's no dates) a day heading is drawn as a day line, unless nothing under it shows (a day of updates
        alone): then it's left out too."""
        self._hidden, self._run_lines = set(), set()
        if self.show_added:
            return
        blocks = list(self.blocks())
        kinds = [self.kind(b) for b in blocks]
        hidden: set[int] = set()
        i, n = 0, len(blocks)
        while i < n:
            b, k = blocks[i], kinds[i]
            if k == "set" or (k == "lead" and not self.from_meeting(b)):
                hidden.add(i)
            elif k == "caption":
                hidden.add(i)
                span = self._added_span(blocks, kinds, i)
                hidden.update(range(i + 1, i + 1 + span))
                i += span
            elif k == "file" and not self._is_fresh(b) and not self._placed(b):
                hidden.add(i)  # a file saved to the task (release 5.266)
                self._run_lines.add(i)
            i += 1
        # A day line shows while a line of its day shows (decision 1096): words, a picture, a tile or a table's.
        day, shown = None, False
        for i in range(n + 1):
            if i == n or (kinds[i] == "heading" and self.is_day(blocks[i])):
                if day is not None and not shown:
                    hidden.add(day)
                day, shown = (i, False) if i < n else (None, False)
            elif day is not None and i not in hidden and (kinds[i] not in ("text", "heading") or blocks[i].text().strip()
                                                          or (kinds[i] == "heading" and self.counted_level(blocks[i]))):
                shown = True
        self._hidden = hidden

    # ---- a From the meeting block (release 5.290) ----
    def from_meeting(self, block) -> str | None:
        """The meeting a lead line names, when it's a From the meeting block's (call H17): its key is its follow-up's item
        capture, as ``notes_page.lead_captures`` reads one; a move's lead line keys a time, never a capture."""
        ref = self.ref_of(block)
        if not ref or ref[0] != "from":
            return None
        pair = notes_page.pair_of(ref[1])
        return pair[0] if pair and re.fullmatch(r"C\d+", pair[1]) else None

    def said_in_meeting(self, block) -> str | None:
        """The meeting whose From the meeting block holds ``block``, a "Said in:" line: the lead line above it, before any
        caption, other lead line, pointer or day heading (``notes_page.moved_block``'s reach)."""
        if not block.text().startswith(SAID_IN):
            return None
        b = block.previous()
        while b.isValid():
            k = self.kind(b)
            if k == "lead":
                return self.from_meeting(b)
            if k in ("caption", "pointer") or self.is_day(b):
                return None
            b = b.previous()
        return None

    def said_in_at(self, pos: QPoint) -> tuple[str, str] | None:
        """The meeting and the turn ID (or "Notes") under ``pos`` on a From the meeting block's Said in line."""
        c = self.cursorForPosition(pos)
        b, i = c.block(), c.positionInBlock()
        if not b.text().startswith(SAID_IN) or self.cursorRect(c).right() + 4 < pos.x() and i >= len(b.text()):
            return None
        for m in SAID_TOKEN.finditer(b.text(), len(SAID_IN)):
            if m.start() <= i <= m.end():
                meeting = self.said_in_meeting(b)
                return (meeting, m.group(0)) if meeting else None
        return None

    def turn_tip(self, meeting_id: str, turn_id: str) -> str:
        """A turn's hover on a Said in line (or Notes'): its words from the meeting's transcript, with what Ctrl+click does."""
        if turn_id == "Notes":
            return "Ctrl+click opens the meeting's notes."
        found = None
        if self.turns_of is not None:
            try:
                found = self.turns_of(meeting_id)
            except Exception:  # noqa: BLE001 - a transcript that can't be read leaves the hover plain
                found = None
        if not found:
            return f"Ctrl+click opens the meeting's transcript at {turn_id}."
        from docrepo.ui.transcript_view import turn_tip_html

        return turn_tip_html(found[0], turn_id, found[1], f"Ctrl+click opens the transcript at {turn_id}.") or \
            f"The meeting's transcript has no turn {turn_id}."

    def _is_fresh(self, block) -> bool:
        ref = self.ref_of(block)
        return bool(ref) and ref[1] in self._fresh

    def _placed(self, block) -> bool:
        """Whether a file line's file was placed among its capture's own words (release 5.255): the quiet page draws it."""
        ref = self.ref_of(block)
        return bool(ref) and self.placed_of is not None and bool(self.placed_of(ref[1]))

    def _added_span(self, blocks: list, kinds: list[str], i: int) -> int:
        """How many lines after the caption at ``i`` are an update-only capture's block as DocRepo added it (``added_of``):
        all of one of them, or none. A table's line, another caption or a lead line ends the match."""
        ref = self.ref_of(blocks[i])
        if self.added_of is None or not ref:
            return 0
        for added in self.added_of(ref[1]) or ():
            ok = len(added) > 0
            for k, line in enumerate(added):
                j = i + 1 + k
                if j >= len(blocks) or kinds[j] in ("cell", "caption", "lead") or \
                        quiet_notes.key(notes_page.read_line(self._line_out(blocks[j], kinds[j]))) != quiet_notes.key(line):
                    ok = False
                    break
            if ok:
                return len(added)
        return 0

    def landing(self, block):
        """Where the caret goes for a line the quiet page leaves out: the first line under it in its block that shows; else
        the nearest line above that shows, else below. The line itself otherwise."""
        if not self.hidden_here(block):
            return block
        b = block.next()
        while b.isValid() and self.kind(b) not in BLOCK_ENDS:
            if not self.hidden_here(b):
                return b
            b = b.next()
        for step in ("previous", "next"):
            b = getattr(block, step)()
            while b.isValid() and self.hidden_here(b):
                b = getattr(b, step)()
            if b.isValid():
                return b
        return block

    # ---- the heading list (release 5.156, the notes topics plan's decisions 704 to 708) ----
    def headings_markup(self) -> str:
        """The page as typed so far, as far as the heading list reads it (``topics.sections``, which reads only a page's
        headings, captions and lead lines): just those blocks' lines, in order, as ``page`` writes them, so a key typed on a
        heading doesn't serialise the whole page (release 5.307, decision 1489). Not docs.db."""
        skip = self.extras.pending_lines()
        out = []
        for b in self.blocks():
            if skip and b.blockNumber() in skip:
                continue
            kind = self.kind(b)
            if kind in ("heading", "caption", "lead"):
                out.append(self._line_out(b, kind))
        return "\n".join(out)

    def ends_reach(self, block) -> bool:
        """A day heading, a caption or a lead line ends a topic heading's reach (decision 708); a day line doesn't, since
        release 5.260 (decision 1096): it's a landmark, not a level."""
        if self.day_line(block):
            return self.kind(block) in ("caption", "lead")
        return super().ends_reach(block) or self.kind(block) in ("caption", "lead")

    def heading_of(self, block):
        """The nearest heading at or above ``block`` that counts (``counted_level``)."""
        b = block
        while b.isValid() and not self.counted_level(b):
            b = b.previous()
        return b if b.isValid() else None

    def section_end(self, heading):
        """The last line a heading reaches: up to the next heading that counts at its level or above."""
        level, last, b = self.counted_level(heading), heading, heading.next()
        while b.isValid() and not ((lv := self.counted_level(b)) and lv <= level):
            last, b = b, b.next()
        return last

    # ---- formats ----
    def _block_format(self, kind: str, level: int = 0, day: bool = False) -> QTextBlockFormat:
        """A line's spacing by its kind: a line of text's and a heading's are the notes' (release 5.282, decision 1312:
        ``notes_look``); a caption's, a lead's and a picture's are the page's own."""
        if kind == "heading":
            if day or level in nesting.LEVELS:  # a day: a small label with air above (release 5.186), as level 1 has
                f = notes_look.heading_format(1 if day else level)
            else:  # a retired level 3: a line of text (1095)
                f = notes_look.text_format(self.font())
            f.setHeadingLevel(level)
        elif kind in ("caption", "lead"):
            f = QTextBlockFormat()
            f.setTopMargin(10)
            f.setLineHeight(115, PROPORTIONAL)
        elif kind == "picture":  # a picture's line is as tall as the picture (release 5.27)
            f = QTextBlockFormat()
            f.setTopMargin(4)
            f.setBottomMargin(4)
            f.setLineHeight(100, PROPORTIONAL)
        else:
            f = notes_look.text_format(self.font())
        return f

    def fresh_block(self) -> QTextBlockFormat:
        """A new line of text's format, as ``style_block`` gives one (release 5.282)."""
        return self._block_format("text")

    def _char_format(self, kind: str, level: int = 0, href: str = "", day: bool = False) -> QTextCharFormat:
        f = QTextCharFormat()
        if kind == "heading" and day:  # a day heading is a quiet divider (release 5.85, R5); a small grey label since 5.186
            f.setFontPointSize(tokens.LABEL)
            f.setFontWeight(QFont.Weight.DemiBold)
            f.setForeground(_faint())
        elif kind == "heading" and level not in nesting.LEVELS:  # a retired level 3: bold words leading its line (1095)
            f.setFontWeight(QFont.Weight.Bold)
        elif kind == "heading":
            f.setFontPointSize(tokens.NOTES + HEADING_SIZES.get(level, 0.5))  # from the notes' size (release 5.282, 1311)
            f.setFontWeight(QFont.Weight.DemiBold)
        elif kind in LINKED:
            f.setAnchor(True)
            f.setAnchorHref(href)
            if kind in ("caption", "lead", "set"):
                f.setFontPointSize(tokens.CAPTION)
                f.setForeground(_grey())
            else:
                f.setForeground(QColor(tokens.colour("accent")))
        return f

    def style_block(self, block) -> None:
        """Give ``block`` its kind's spacing and look, keeping its words and their bold, italic and the like."""
        if tile_edit.is_tile(block):
            self.style_tile(block)
            return
        kind, bf = self.kind(block), block.blockFormat()
        day = kind == "heading" and notes_page.day_of(block.text()) is not None
        new = self._block_format(kind, bf.headingLevel(), day)
        for prop in (QTextFormat.Property.BlockTopMargin, QTextFormat.Property.BlockBottomMargin,
                     QTextFormat.Property.LineHeight, QTextFormat.Property.LineHeightType):
            if new.hasProperty(prop):
                bf.setProperty(prop, new.property(prop))
            else:
                bf.clearProperty(prop)
        if block == self.document().begin():
            bf.setTopMargin(2)
        room = self.extras.room_of(block) if kind == "heading" else 0
        if room:  # the Meetings heading's room over its line (release 5.266)
            bf.setTopMargin(bf.topMargin() + room)
        c = QTextCursor(block)
        c.setBlockFormat(bf)
        if kind != "text":
            ref = self.ref_of(block)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            fmt = self._char_format(kind, bf.headingLevel(), f"{ref[0]}:{ref[1]}" if ref else "", day)
            if kind == "heading" and not day:  # a heading that stops being a day heading gets its colour back
                fmt.clearForeground()
                files = text_links.file_runs(block)
                c.setCharFormat(fmt)
                for start, end, target in files:  # its links to files stay links (release 5.324)
                    c.setPosition(start)
                    c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                    c.setCharFormat(self._file_format(fmt, target))
            else:
                c.mergeCharFormat(fmt)
            if kind == "file":
                self._quiet_file_words(block)
            elif kind == "change":
                self._quiet_change_words(block)
            elif kind == "task":
                self._tile_words(block)

    def _file_format(self, base: QTextCharFormat, target: str) -> QTextCharFormat:
        """``base`` as a link to a file, drawn as plain words when the file isn't there any more (release 5.324)."""
        f = text_links.as_link(QTextCharFormat(base), target)
        facts = self.file_facts(target) if self.file_facts is not None else None
        if self.file_facts is not None and (facts is None or not facts.live):
            f.clearForeground()
        return f

    def place_stock(self, block, option) -> bool:
        """The heading list's pick of a stock heading a project's page lacks (release 5.266, decision 1104): written in its
        Settings place, as the Add a heading line's click writes it, not where it was being typed."""
        return self.extras.pick(block, option.value)

    def base_top(self, block) -> float:
        """A line's own top margin, as ``style_block`` gives it, without the Meetings heading's room (release 5.266)."""
        if block == self.document().begin():
            return 2
        if tile_edit.is_tile(block):
            return self._block_format("text").topMargin()
        kind = self.kind(block)
        return self._block_format(kind, block.blockFormat().headingLevel(), kind == "heading" and self.is_day(block)).topMargin()

    # ---- task lines as tiles, change lines (release 5.150, decisions 652, 654 and 657) ----
    @staticmethod
    def stored_line(block) -> str | None:
        """A task, change or set line's page line, as docs.db keeps it, from its characters (``PAGE_LINE``)."""
        it = block.begin()
        while not it.atEnd():
            value = it.fragment().charFormat().property(PAGE_LINE)
            if isinstance(value, str) and value:
                return value
            it += 1
        return None

    def tile(self, task_id: str):
        """The task's tile, from the browse window's ``tile_of``, or None (no model, or a task that's gone)."""
        if not self.tile_of or not task_id:
            return None
        try:
            return self.tile_of(task_id)
        except (KeyError, sqlite3.Error):  # a task gone, or the window closing: drawn as its words
            return None

    def _tile_room(self, t) -> int:
        """The room a tile's marks and days take at the line's right end."""
        return tile_ui.DAYS_W + (tile_ui.marks_width(t.marks) + 8 if t.marks else 0) + 8

    def _quiet_change_words(self, block) -> None:
        """A change line (decision 654): its words in the link's blue when they open another task, in the text's colour
        on the task's own page, and what it did after them in secondary text."""
        stored = self.stored_line(block)
        x = notes_page.read_line(stored) if stored else None
        if x is None or x.kind != "change":
            return
        words = len(x.text)
        own = QTextCharFormat()
        own.setForeground(QColor(tokens.colour("accent" if x.ref != self.page_task else "text")))
        grey = QTextCharFormat()
        grey.setForeground(_grey())
        c = QTextCursor(block)
        for a, b, f in ((0, words, own), (words, len(block.text()), grey)):
            if b > a:
                c.setPosition(block.position() + a)
                c.setPosition(block.position() + b, QTextCursor.MoveMode.KeepAnchor)
                c.mergeCharFormat(f)

    def style_tile(self, block) -> None:
        """A tile's spacing, as a line of text has it (release 5.245), its tile's own properties kept; a made tile's words."""
        new, bf = self._block_format("text"), block.blockFormat()
        for prop in (QTextFormat.Property.BlockTopMargin, QTextFormat.Property.BlockBottomMargin,
                     QTextFormat.Property.LineHeight, QTextFormat.Property.LineHeightType):
            if new.hasProperty(prop):
                bf.setProperty(prop, new.property(prop))
            else:
                bf.clearProperty(prop)
        if block == self.document().begin():
            bf.setTopMargin(2)
        room = self.drawers.room_of(block)
        if room is not None:  # an open drawer's room under its line (release 5.259)
            bf.setBottomMargin(room)
        QTextCursor(block).setBlockFormat(bf)
        if tile_edit.task_of(block):
            self._tile_words(block)

    @staticmethod
    def _extras(t) -> list[tuple[str, str]]:
        """What a tile draws after its title (``ui.task_tile``'s): Urgent's flag, and the two-parents mark."""
        return [(n, tip) for n, tip, on in (("urgent", "Urgent", t.urgent), ("parents", t.parents, bool(t.parents))) if on]

    def _tile_words(self, block) -> None:
        """A task line drawn as its tile (decision 652): its title in the text's colour, struck when it's closed, with room
        before it for the state circle and after it for the marks and days, which ``paintEvent`` draws. A made tile
        (release 5.245) has its room in its block's left margin, with its kind's mark's too, and room at the right for
        Urgent's flag after its words."""
        ref = self.ref_of(block)
        t = self.tile(ref[1]) if ref else None
        if t is None:
            return
        bf = block.blockFormat()
        if tile_edit.is_tile(block):
            room = tile_edit.ROOM + (tile_ui.KIND + tile_ui.KIND_GAP if task_tile.kind_mark(t) else 0)
            bf = tile_edit.tile_format(bf, t.task_id, tile_edit.depth_of(block), tile_edit.stored_of(block),
                                       tile_edit.shown_of(block), room)
            bf.setRightMargin(self._tile_room(t) + sum(tile_ui.FLAG + 6 for _ in self._extras(t)) + self.drawers.room())
        else:
            bf.setTextIndent(TILE_INDENT)
            bf.setRightMargin(self._tile_room(t))
        c = QTextCursor(block)
        c.setBlockFormat(bf)
        f = QTextCharFormat()
        f.setForeground(QColor(tokens.colour("text2" if t.closed else "text")))
        f.setFontStrikeOut(t.closed)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c.mergeCharFormat(f)

    def refresh_tiles(self) -> None:
        """Draw each task line's tile again from the model (a state changed, say): its title's colour and stroke, and its
        circle, marks and days. The page's words don't change, so nothing is saved. A project's meetings are read again too
        (release 5.266)."""
        self.extras.refresh()
        if self.tile_of is None:
            return
        self.drawers.refresh()  # what the drawers show, read again (release 5.259)
        quiet, self._quiet = self._quiet, True
        retitled = False  # release 5.246
        try:
            for b in list(self.blocks()):
                if self.kind(b) == "task":
                    retitled = self._retitle(b) or retitled  # release 5.246
                    self._tile_words(b)
        finally:
            self._quiet = quiet
        if retitled:  # release 5.246: Ctrl+Z would put the old title back as typed words, so renaming the task back
            self.document().clearUndoRedoStacks()
        self.viewport().update()

    # release 5.246 (a made tile's task renamed from Tasks, or anywhere else)
    def _retitle(self, block) -> bool:
        """A made tile whose task was renamed elsewhere (Tasks' name cell, say): drawn with its new title, as the page draws
        it when it opens, unless the caret is in it or its words were typed otherwise. Its line stays as the page kept it
        (``tile_edit.line_of``), so nothing is saved. Whether it changed."""
        task = tile_edit.task_of(block)
        t = self.tile(task) if task else None
        if t is None or tile_edit.renamed(block) or tile_edit.shown_of(block) in (None, t.title):
            return False
        if self._in_tile is not None and self._in_tile.block() == block:
            return False
        c = QTextCursor(block)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c.insertText(t.title, QTextCharFormat())
        QTextCursor(block).setBlockFormat(tile_edit.tile_format(block.blockFormat(), task, tile_edit.depth_of(block),
                                                                tile_edit.stored_of(block), t.title, tile_edit.room_of(block)))
        return True

    def tile_open(self, b) -> bool:
        """Whether a made tile is open (release 5.248, decision 1090): the caret's, so its days, marks and flags show. A
        task line that isn't a tile you type (an older page's) always shows them."""
        return not tile_edit.is_tile(b) or (self.bubbles is not None and self.bubbles.is_open(b))

    def tile_parts(self, b) -> list[tuple[QRect, str, str, str]]:
        """Where a task line's tile parts are, in the viewport (decision 652): its circle, then its days and its marks, each
        with what it is, its task and its tooltip. Empty for a line that isn't drawn as a tile. A collapsed made tile
        (release 5.248, decision 1090) has its circle and its kind's mark alone."""
        ref = self.ref_of(b) if b.isValid() and b.isVisible() and self.kind(b) == "task" else None
        t = self.tile(ref[1]) if ref else None
        if t is None:
            return []
        r = self._row(b)
        mid = r.center().y() + 1
        x = round(tile_edit.circle_rect(self, b).left()) if tile_edit.is_tile(b) else r.left() - TILE_INDENT + 3
        out = [(QRect(x - 2, mid - tile_ui.STATE // 2 - 2, tile_ui.STATE + 4, tile_ui.STATE + 4), "circle", t.task_id,
                f"{t.state}. Click to change the state.")]
        mark = task_tile.kind_mark(t) if tile_edit.is_tile(b) else None
        if mark is not None:  # a made tile's kind (release 5.245), between its circle and its name, as a tile has it
            out.append((QRect(x + tile_ui.STATE + 4, mid - tile_ui.KIND // 2, tile_ui.KIND, tile_ui.KIND), "kind", t.task_id, mark[1]))
        if not self.tile_open(b):  # collapsed: its circle and its name
            return out
        if tile_edit.is_tile(b) and self._extras(t):  # Urgent's flag after its words' last line
            end = QTextCursor(b)
            end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            er = self.cursorRect(end)
            fx = er.right() + 6
            for name, tip in self._extras(t):
                out.append((QRect(fx, er.center().y() + 1 - tile_ui.FLAG // 2, tile_ui.FLAG, tile_ui.FLAG), name, t.task_id, tip))
                fx += tile_ui.FLAG + 6
        right = self.viewport().width() - int(self.document().documentMargin()) - 2 - self._drawers_room(b)
        if t.days is not None:
            out.append((QRect(right - tile_ui.DAYS_W, r.top(), tile_ui.DAYS_W, r.height()), "days", t.task_id, t.days.tip))
        mx = right - tile_ui.DAYS_W - 8 - tile_ui.marks_width(t.marks)
        for mk in t.marks:
            if mk is not None:
                out.append((QRect(mx, mid - tile_ui.MARK // 2, tile_ui.MARK, tile_ui.MARK), "mark", t.task_id, mk.tip))
            mx += tile_ui.MARK + tile_ui.MARK_GAP
        return out

    def _paint_tile(self, p: QPainter, b) -> None:
        """A task line's circle, marks and days (decision 652), the tile's own, read from the model as it's drawn."""
        parts = self.tile_parts(b)
        if not parts:
            return
        t = self.tile(parts[0][2])
        scale = self.devicePixelRatioF()
        circle = parts[0][0]
        name, colour = tile_ui.STATE_ICONS.get(t.state, tile_ui.STATE_ICONS["Not started"])
        p.drawPixmap(QPoint(circle.left() + 2, circle.top() + 2), tinted(name, tokens.colour(colour), tile_ui.STATE, scale))
        mark = task_tile.kind_mark(t)
        for box, what, _task, _tip in parts[1:]:
            if what == "kind" and mark is not None:
                p.drawPixmap(box.topLeft(), tinted(mark[0], tokens.colour("text2"), tile_ui.KIND, scale))
            elif what in ("urgent", "parents"):
                p.drawPixmap(box.topLeft(), tinted(what, tokens.colour("critical" if what == "urgent" else "text2"), tile_ui.FLAG, scale))
            if what == "days" and t.days is not None:
                # As a tile draws them since release 5.183 (decision 857): with their unit, semibold only when soon or late.
                p.setFont(tokens.ui_font(tokens.CAPTION, semibold=bool(t.days.kind)))
                p.setPen(QColor(tokens.colour(tile_ui.days_colour(t.days))))
                p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, ("◆ " if t.days.deadline else "") + t.days.shown)
        if not self.tile_open(b):  # collapsed (release 5.248, decision 1090): with Task details, its people and Due
            if self.task_details:
                tile_edit.paint_details(self, p, b, self._drawers_room(b))
            return
        if t.marks:
            edge = self.viewport().width() - int(self.document().documentMargin()) - 2 - self._drawers_room(b) - tile_ui.DAYS_W - 8
            tile_ui.paint_marks(p, edge, circle.center().y(), t.marks, scale)

    def _drawers_room(self, b) -> int:
        """The room a made tile's drawers' marks take at its line's right end (release 5.259): its days and marks are
        left of it."""
        return self.drawers.room() if tile_edit.task_of(b) else 0

    def tile_hit(self, pos: QPoint) -> tuple[str, str, str] | None:
        """What's under ``pos`` of a tile's own parts: ("circle", "days" or "mark", its task, its tooltip)."""
        b = self.cursorForPosition(QPoint(LEFT + TILE_INDENT + 4, pos.y())).block()
        return next(((what, task, tip) for box, what, task, tip in self.tile_parts(b) if box.contains(pos)), None)

    def tile_block_at(self, pos: QPoint):
        """The task line drawn as a tile at ``pos``, or None."""
        b = self.cursorForPosition(pos).block()
        if not self.tile_parts(b):
            return None
        r = self._row(b)
        return b if r.top() - 3 <= pos.y() <= r.bottom() + 3 else None

    def _quiet_file_words(self, block) -> None:
        """A file line reads as its name (release 5.114, the file rows review's decision 434): "File:" before it and its
        description after it in secondary text, the name in the link's blue. The whole line still opens the file, and the
        page keeps its words as they were: only their colour changes."""
        text = block.text()
        start = len(FILE_WORD) if text.startswith(FILE_WORD) else 0
        end = file_name_end(text, start)
        grey = QTextCharFormat()
        grey.setForeground(_grey())
        c = QTextCursor(block)
        for a, b in ((0, start), (end, len(text))):
            if b > a:
                c.setPosition(block.position() + a)
                c.setPosition(block.position() + b, QTextCursor.MoveMode.KeepAnchor)
                c.mergeCharFormat(grey)

    # ---- the page in and out ----
    def _put(self, c: QTextCursor, line: Line, new_block: bool) -> None:
        """Write one page line at ``c``: into a new block after c's, or into c's own (empty) block."""
        tile = notes_page.tile_of(line.text) if line.kind == "text" else None
        if tile is not None:  # a tile to make (release 5.245, decision 1083), read as the page opens: not touched yet
            bf = tile_edit.tile_format(self._block_format("text"), tile_edit.TO_MAKE, tile[0])
            # Its fields off its line, kept on the tile (release 5.248, decision 1088): its name is its words.
            words = tile_fields.split(tile[1], today=tile_edit.today_of(self), person=tile_edit.person_finder(self))
            if words.fields:
                bf.setProperty(tile_edit.FIELDS, words.fields.dumps())
            if new_block:
                c.insertBlock(bf, QTextCharFormat())
            else:
                c.setBlockFormat(bf)
                c.setBlockCharFormat(QTextCharFormat())
            self._put_words(c, words.name)
            return
        if line.kind == "task" and (made := self.tile(line.ref)) is not None:
            # A made tile (release 5.245, decision 1087): its task's title, whole, to edit in place; the line as it's kept.
            bf = tile_edit.tile_format(self._block_format("text"), line.ref, notes_page.tile_depth(line.level),
                                       notes_page.write([line]), made.title)
            if new_block:
                c.insertBlock(bf, QTextCharFormat())
            else:
                c.setBlockFormat(bf)
                c.setBlockCharFormat(QTextCharFormat())
            c.insertText(made.title, QTextCharFormat())
            return
        if line.kind == "text":
            m = markup.LIST_LINE.match(line.text)
            bf, cf = self._block_format("text"), QTextCharFormat()
            if new_block:
                c.insertBlock(bf, cf)
            else:
                c.setBlockFormat(bf)
                c.setBlockCharFormat(cf)
            rest, done = line.text, None
            if m:
                self._join_list(c, len(m.group(1)) // 2 + 1, bool(m.group(3)))
                rest = line.text[m.end():]
                check = None if m.group(3) else markup.CHECK.match(rest)
                if check:  # a checklist line (release 5.26)
                    done = check.group(1) in "xX"
                    rest = rest[check.end():]
                    bf2 = c.blockFormat()
                    bf2.setMarker(MARKER.Checked if done else MARKER.Unchecked)
                    c.setBlockFormat(bf2)
            self._put_words(c, rest, bool(done))
            return
        if line.kind in ("picture", "attachment"):
            bf, cf = self._block_format("text"), self._char_format("file", 0, f"document:{line.ref}")
            if new_block:
                c.insertBlock(bf, QTextCharFormat())
            else:
                c.setBlockFormat(bf)
                c.setBlockCharFormat(QTextCharFormat())
            self._join_list(c, line.level, False)
            if line.kind == "picture":
                c.insertImage(self._image_format(line.text, line.ref))
            else:
                c.insertText(line.text, cf)
            c.setCharFormat(QTextCharFormat())
            return
        if line.kind in ("change", "set"):  # release 5.150: its words, then what it did, the page line kept on them
            bf, cf = self._block_format(line.kind), self._char_format(line.kind, 0, f"{line.kind}:{line.ref}")
            cf.setProperty(PAGE_LINE, notes_page.write([line]))
            if new_block:
                c.insertBlock(bf, QTextCharFormat())
            else:
                c.setBlockFormat(bf)
                c.setBlockCharFormat(QTextCharFormat())
            if line.kind == "change" and line.level > 0:
                self._join_list(c, line.level, False)
            # Only the notes (release 5.201, decision 894): a change line's words, without what it did after them.
            shown = (line.text or line.did) if self.quiet else notes_page.DOT.join(w for w in (line.text, line.did) if w)
            c.insertText(shown, cf)
            if line.kind == "change":
                self._quiet_change_words(c.block())
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            c.setCharFormat(QTextCharFormat())
            return
        scheme = {"caption": "capture", "task": "task", "pointer": "moved", "lead": "from"}.get(line.kind, "document")
        href = f"{scheme}:{line.ref}" if line.kind != "heading" else ""
        day = line.kind == "heading" and notes_page.day_of(line.text) is not None
        bf, cf = self._block_format(line.kind, line.level, day), self._char_format(line.kind, line.level, href, day)
        shown = POINTER_MARK + line.text if line.kind == "pointer" else line.text
        if line.kind == "task":  # a task that's gone (release 5.245): its words, a link, kept as it was
            cf.setProperty(PAGE_LINE, notes_page.write([line]))
            t = self.tile(line.ref)
            if t is not None:
                shown = page_title(t.title)
        if new_block:
            c.insertBlock(bf, cf)
        else:
            c.setBlockFormat(bf)
            c.setBlockCharFormat(cf)
        if line.kind == "heading" and line.marked:  # its links to files (release 5.324)
            for words, target in markup.heading_segments(line.marked):
                c.insertText(words, self._file_format(cf, target) if target else cf)
        else:
            c.insertText(shown, cf)
        if line.kind == "file":
            self._quiet_file_words(c.block())
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        if line.kind != "heading":
            c.setCharFormat(QTextCharFormat())  # what's typed after a link isn't part of it

    @staticmethod
    def _put_words(c: QTextCursor, words: str, done: bool = False) -> None:
        """A line's words, from their markup, at ``c``: bold, italic, struck, underlined and highlighted; grey when ticked.
        A link (release 5.257) in the link colour, a path's with its kind's icon before its words."""
        link_now = ""
        for text, marks, colour in markup._segments(words):
            f = QTextCharFormat()
            if done:
                f.setForeground(QColor(tokens.colour("ticked")))
            if "b" in marks:
                f.setFontWeight(QFont.Weight.Bold)
            if "i" in marks:
                f.setFontItalic(True)
            if "s" in marks:
                f.setFontStrikeOut(True)
            if "u" in marks:
                f.setFontUnderline(True)
            if "mark" in marks:
                f.setBackground(QBrush(QColor(markup.HIGHLIGHTS.get(colour or "yellow", markup.HIGHLIGHTS["yellow"]))))
            link = markup.link_of(marks)
            if link:
                text_links.as_link(f, link)
                if link != link_now and text_links.has_icon(link):
                    c.insertImage(text_links.icon_format(link, f))
            link_now = link
            c.insertText(text, f)

    @staticmethod
    def _join_list(c: QTextCursor, level: int, numbered: bool) -> None:
        """Make c's block a list item at ``level``, in the list just above at that level and kind if there is one, past
        what's nested deeper: items, and since release 5.329 tiles, as the capture window reads the same lines."""
        style = QTextListFormat.Style.ListDecimal if numbered else QTextListFormat.Style.ListDisc
        prev = c.block().previous()
        while prev.isValid() and tile_edit.deeper(prev, level):
            prev = prev.previous()
        lst = prev.textList() if prev.isValid() else None
        if lst is not None and lst.format().indent() == level and (lst.format().style() in NUMBERED) == numbered:
            lst.add(c.block())
        else:
            lf = QTextListFormat()
            lf.setStyle(style)
            lf.setIndent(level)
            c.createList(lf)

    def _write_lines(self, c: QTextCursor, lines: list[Line], fresh: bool) -> None:
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.kind == "row":  # a table: its rows, the separator line not among them
                rows = []
                while i < len(lines) and lines[i].kind == "row":
                    if not notes_page.is_separator(lines[i].text):
                        rows.append(notes_page.cells_of(lines[i].text))
                    i += 1
                if rows:
                    self._put_table(c, rows, fresh)
                    fresh = True  # the empty line Qt keeps after a table takes the next line
                continue
            self._put(c, line, not fresh)
            fresh = False
            i += 1

    # ---- tables (release 5.27, decision 128) ----
    def _table_format(self) -> QTextTableFormat:
        f = QTextTableFormat()
        # Qt's ordinary grid, which every cell gets, rows added later too. Qt 6 collapses borders unless told not to, and a
        # collapsed border needs each cell's own.
        f.setBorderCollapse(False)
        f.setBorder(1)
        f.setBorderBrush(QBrush(QColor(tokens.colour("stroke_strong"))))
        f.setBorderStyle(QTextTableFormat.BorderStyle.BorderStyle_Solid)
        # A cell's room is its lines' margins (_pad_cells), not the table's padding: a folded section's lines take no
        # room, so its table folds to its borders, which paintEvent covers.
        f.setCellPadding(0)
        f.setCellSpacing(0)
        f.setHeaderRowCount(1)
        f.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
        f.setTopMargin(4)
        f.setBottomMargin(6)
        return f

    def _put_table(self, c: QTextCursor, rows: list[list[str]], fresh: bool) -> QTextTable:
        """A table from its rows' cells (markup), after c's line, or in its place when that's an empty line."""
        columns = max(len(r) for r in rows)
        # Qt puts a table after the caret's line and an empty line after the table, so an empty line in its place goes.
        here = c.block()
        if fresh and not here.text() and here.previous().isValid():
            prev = here.previous()
            r = QTextCursor(self.document())
            r.setPosition(prev.position() + prev.length() - 1)
            r.setPosition(here.position() + here.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            r.removeSelectedText()
            c.setPosition(prev.position() + prev.length() - 1)
        elif not fresh:
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        table = c.insertTable(len(rows), columns, self._table_format())
        for r, cells in enumerate(rows):
            for col in range(columns):
                cell = table.cellAt(r, col)
                if r == 0:
                    cf = cell.format()
                    cf.setBackground(QColor(tokens.colour("base")))
                    cell.setFormat(cf)
                cc = cell.firstCursorPosition()
                for text, marks, colour in markup._segments(cells[col] if col < len(cells) else ""):
                    cc.insertText(text, self._marked(marks, colour, bold=r == 0))
        self._pad_cells(table)
        after = table.lastCursorPosition()
        after.movePosition(QTextCursor.MoveOperation.NextBlock)
        if after.block().textList() is not None:  # the line after a table is plain, whatever the line before it was
            after.block().textList().remove(after.block())
        bf = self._block_format("text")
        after.setBlockFormat(bf)
        after.setBlockCharFormat(QTextCharFormat())
        c.setPosition(after.position())
        return table

    @staticmethod
    def _pad_cells(table: QTextTable) -> None:
        """Give every line in the table's cells its room (rows and columns added later too), in the edit going on."""
        pad = QTextBlockFormat()
        pad.setLeftMargin(6)
        pad.setRightMargin(6)
        pad.setTopMargin(4)
        pad.setBottomMargin(4)
        for r in range(table.rows()):
            for col in range(table.columns()):
                cell = table.cellAt(r, col)
                b, last = cell.firstCursorPosition().block(), cell.lastCursorPosition().block()
                while b.isValid():
                    if b.blockFormat().leftMargin() != 6:
                        QTextCursor(b).mergeBlockFormat(pad)
                    if b == last:
                        break
                    b = b.next()

    def _change_table(self, table: QTextTable, change) -> None:
        """Rows or columns added or taken away, their cells given their room, as one step for Ctrl+Z."""
        c = self.textCursor()
        c.beginEditBlock()
        change()
        self._pad_cells(table)
        c.endEditBlock()

    @staticmethod
    def _marked(marks, colour, bold: bool = False) -> QTextCharFormat:
        f = QTextCharFormat()
        if "b" in marks or bold:
            f.setFontWeight(QFont.Weight.Bold if "b" in marks else QFont.Weight.DemiBold)
        if "i" in marks:
            f.setFontItalic(True)
        if "s" in marks:
            f.setFontStrikeOut(True)
        if "u" in marks:
            f.setFontUnderline(True)
        if "mark" in marks:
            f.setBackground(QBrush(QColor(markup.HIGHLIGHTS.get(colour or "yellow", markup.HIGHLIGHTS["yellow"]))))
        if markup.link_of(marks):  # a link in a table's cell (release 5.257)
            text_links.as_link(f, markup.link_of(marks))
        return f

    @staticmethod
    def table_lines(table: QTextTable) -> list[str]:
        """A table as the page keeps it: Markdown's rows, its first row the header, a cell's lines joined."""
        rows = []
        for r in range(table.rows()):
            cells = []
            for col in range(table.columns()):
                cell = table.cellAt(r, col)
                if cell.row() != r or cell.column() != col:  # a merged cell's other places: split, and empty
                    cells.append("")
                    continue
                b, last = cell.firstCursorPosition().block(), cell.lastCursorPosition().block()
                parts = []
                while b.isValid():
                    words, _ = block_markup(b)
                    if b == cell.firstCursorPosition().block() and table.format().headerRowCount() and r == 0:
                        words = words.replace("**", "") if words.startswith("**") and words.endswith("**") else words
                    if words.strip():
                        parts.append(words.strip())
                    if b == last:
                        break
                    b = b.next()
                cells.append(" ".join(parts))
            rows.append(cells)
        out = [notes_page.row_line(rows[0]), notes_page.separator_line(table.columns())] if rows else []
        return out + [notes_page.row_line(r) for r in rows[1:]]

    def insert_table(self, rows: int, columns: int) -> None:
        """A table of ``rows`` (the header row among them) by ``columns``, after the caret's line, the caret in its
        first cell (the Table button)."""
        c = self.textCursor()
        b = c.block()
        fresh = not b.text() and self.kind(b) == "text" and b.textList() is None
        c.beginEditBlock()
        table = self._put_table(c, [[""] * columns for _ in range(rows)], fresh)
        c.endEditBlock()
        self.setTextCursor(table.cellAt(0, 0).firstCursorPosition())
        self._restructure.start()

    def _table_key(self, event) -> bool:
        """Tab, Shift+Tab and Enter in a table: the next or previous cell, a new row after the last, or the cell below."""
        c = self.textCursor()
        table = c.currentTable()
        if table is None or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        key = event.key()
        cell = table.cellAt(c)
        r, col = cell.row(), cell.column()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            back = key == Qt.Key.Key_Backtab or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            n = r * table.columns() + col + (-1 if back else 1)
            if n < 0:
                return True
            if n >= table.rows() * table.columns():
                self._change_table(table, lambda: table.appendRows(1))
            self.setTextCursor(table.cellAt(n // table.columns(), n % table.columns()).firstCursorPosition())
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if r + 1 >= table.rows():
                self._change_table(table, lambda: table.appendRows(1))
            self.setTextCursor(table.cellAt(r + 1, col).firstCursorPosition())
            return True
        return False

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Right-click in a table adds or removes its rows and columns; on a task line drawn as its tile, the tile's own menu
        (release 5.150, decision 652); elsewhere, the usual menu."""
        tile = self.tile_block_at(event.pos())
        if tile is not None:
            self.tile_menu.emit(self.ref_of(tile)[1], event.globalPos())
            return
        h = self.heading_row_at(event.pos()) if event.pos().x() < LEFT else None
        if h is not None:  # a heading's fold arrow (release 5.260, decision 1098): fold, and zoom in or out
            self._arrow_menu(h, event.globalPos())
            return
        c = self.cursorForPosition(event.pos())
        table = c.currentTable()
        menu = self.createStandardContextMenu(event.pos())
        if table is not None:
            cell = table.cellAt(c)
            r, col = cell.row(), cell.column()
            menu.addSeparator()
            for text, act in (("Insert row above", lambda: table.insertRows(r, 1)), ("Insert row below", lambda: table.insertRows(r + 1, 1)),
                              ("Insert column left", lambda: table.insertColumns(col, 1)),
                              ("Insert column right", lambda: table.insertColumns(col + 1, 1))):
                menu.addAction(text, lambda act=act: self._change_table(table, act))
            menu.addSeparator()
            menu.addAction("Remove row", lambda: table.removeRows(r, 1) if table.rows() > 1 else None)
            menu.addAction("Remove column", lambda: table.removeColumns(col, 1) if table.columns() > 1 else None)
        hit = self.picture_hit(event.pos())
        if hit:  # a picture (release 5.165, decision 770): its file, or its document's page
            pic = hit[0]
            first = menu.actions()[0] if menu.actions() else None
            ahead: list[QAction] = []
            if not self.isReadOnly():  # the markup window (release 5.256, decision 1110), first, as the double-click is
                mark = QAction("Mark up…\tDouble-click", menu)
                mark.triggered.connect(lambda _=False, hit=hit: self.ask_markup("markpic", *hit))
                ahead.append(mark)
                if self.marked_from_of is not None and self.marked_from_of(pic):
                    again = QAction("Start again from the original", menu)
                    again.setToolTip("Mark up the picture this copy was made from: its Save makes a new copy")
                    again.triggered.connect(lambda _=False, hit=hit: self.ask_markup("markorig", *hit))
                    ahead.append(again)
            go = QAction("Go to its document", menu)
            go.triggered.connect(lambda _=False, pic=pic: self.open_ref.emit(pic))
            opens = QAction("Open picture\tCtrl+click", menu)
            opens.triggered.connect(lambda _=False, pic=pic: self.open_link.emit(f"openpic:{pic}"))
            menu.insertActions(first, [*ahead, opens, go])
            if first is not None:
                menu.insertSeparator(first)
        # Move to task (release 5.143, decision 613), and on a pointer line Bring the lines back.
        menu.addSeparator()
        menu.addAction("Move to task…\tAlt+Shift+M", self.move_requested.emit)
        here = self.ref_of(c.block())
        if here and here[0] == "moved" and (pair := notes_page.pair_of(here[1])) and pair[1].startswith("M"):
            menu.addAction("Bring the lines back", lambda key=pair[1]: self.bring_back.emit(key))
        self._menu = menu  # kept, so tests can reach it
        menu.popup(event.globalPos())

    def _arrow_menu(self, heading, at: QPoint) -> None:
        """A heading's fold arrow's right-click (decision 1098): Fold or Unfold, Zoom in on its topic, and Zoom out while
        zoomed."""
        menu = QMenu(self)
        menu.addAction("Unfold" if heading.userState() == FOLDED else "Fold", lambda: self.toggle_fold(heading))
        if heading != self.zoom.heading():
            menu.addAction("Zoom in\tCtrl+]", lambda: self.zoom.zoom_in(heading))
        if self.zoom.depth:
            menu.addAction("Zoom out\tCtrl+[", self.zoom.zoom_out)
        self._menu = menu  # kept, so tests can reach it
        menu.popup(at)

    # ---- pictures and files put on the page (release 5.27, decisions 124 to 126) ----
    def _image_format(self, name: str, document_id: str) -> QTextImageFormat:
        f = QTextImageFormat()
        f.setName(f"docimg:{document_id}")
        f.setToolTip(name)
        f.setAnchor(True)
        f.setAnchorHref(f"document:{document_id}")
        image = self._picture(document_id)
        if image is not None and not image.isNull():
            w = min(image.width(), PICTURE_WIDTH)
            f.setWidth(w)
            f.setHeight(image.height() * w / max(1, image.width()))
        else:
            f.setWidth(160)
            f.setHeight(24)
        return f

    def _picture(self, document_id: str) -> QImage | None:
        path = self.picture_path(document_id) if self.picture_path else None
        if path is None or not Path(path).is_file():
            return None
        image = QImage(str(path))
        return None if image.isNull() else image

    def loadResource(self, kind: int, url: QUrl):  # noqa: N802 - Qt's name
        if url.scheme() == "docimg":
            image = self._picture(url.path())
            if image is None:  # the file's gone: a grey box with its name, as the page still holds it
                image = QImage(160, 24, QImage.Format.Format_ARGB32)
                image.fill(QColor(tokens.colour("hover")))
            return image
        return super().loadResource(kind, url)

    def insert_item(self, kind: str, text: str, document_id: str) -> None:
        """A picture or a file put on the page, at the caret's line, with an empty list item under it for its
        description, the caret there (decisions 124 to 126). On the quiet page a file dropped there (an attachment line)
        is drawn as its line, with its description under it (release 5.266; from release 5.201 it went behind the
        paperclip once the page was set again)."""
        self._fresh.add(document_id)
        c = self.textCursor()
        c.clearSelection()
        b = c.block()
        fresh = not b.text() and self.kind(b) == "text" and b.textList() is None
        c.beginEditBlock()
        if not fresh:
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self._put(c, Line(kind, text, 1, document_id), not fresh)
        self.style_block(c.block())
        self._put(c, Line("text", "  - "), True)
        self.style_block(c.block())
        c.endEditBlock()
        self.setTextCursor(c)
        self.setFocus()
        self._restructure.start()

    def set_page(self, body: str, folds: list[str] = (), day_headings: bool = False) -> None:
        """Show a page, as docs.db holds it, with the headings in ``folds`` folded. Undo starts afresh."""
        self._save_timer.stop()
        if self.bubbles is not None:
            self.bubbles.close()  # a bubble open on the page before goes with it (release 5.248)
        self.drawers.close_all(strip=False)  # and its drawers, its lines going (release 5.259)
        self.drawers.forget()
        self.zoom.clear()  # and its zoom (release 5.260)
        self.extras.forget()  # and what a project's page drew (release 5.266)
        self._fresh = set()
        self._in_tile, self._pages = None, self._pages + 1
        doc = self.document()
        self._quiet = True
        doc.setUndoRedoEnabled(False)
        doc.clear()
        frame = doc.rootFrame().frameFormat()
        frame.setLeftMargin(LEFT)
        doc.rootFrame().setFrameFormat(frame)
        lines = notes_page.lines_of(body)
        # One edit, so Qt lays the page out once, at its end. Line by line, a page already shown was laid out again after
        # every line, as it's as tall as its text: a year of weekly meetings (1,508 lines) took 4 to 5 s to open (release
        # 5.68, found by the notes workspace sample). Moving lines was always one edit.
        c = QTextCursor(doc)
        c.beginEditBlock()
        if lines:
            self._write_lines(c, lines, True)
        for b in list(self.blocks()):
            self.style_block(b)
        text_links.settle(self)  # a discarded file's link is words (release 5.324)
        c.endEditBlock()
        wanted = set(folds)
        for b in self.blocks():
            if b.blockFormat().headingLevel() in nesting.LEVELS and self.fold_key(b) in wanted:  # a level 3 folds no more
                b.setUserState(FOLDED)
        doc.setUndoRedoEnabled(True)
        doc.setModified(False)
        self._quiet = False
        self.saved_body, self.day_headings = body, day_headings
        self._blocks = doc.blockCount()
        self.refold()
        self.extras.page_set(folds)  # a project's Add a heading line and Meetings heading (release 5.266)
        if self.file_links is not None:
            self.file_links.reset()  # a link being named on the page before isn't on this one (release 5.324)
        if self.file_marks is not None:
            self.file_marks.refresh()
        self.page_set.emit()

    def page(self) -> str:
        """The page as docs.db keeps it: a stock heading just written from the Add a heading line, with nothing typed under
        it yet, left out (release 5.266)."""
        out = self._lines_out(self.extras.pending_lines())
        while out and not out[-1].strip():
            out.pop()
        return "\n".join(out)

    def _lines_out(self, skip: set[int] = frozenset()) -> list[str]:
        out, done_tables = [], set()
        for b in self.blocks():
            if skip and b.blockNumber() in skip:
                continue
            kind = self.kind(b)
            if kind == "cell":
                table = QTextCursor(b).currentTable()
                if id(table) not in done_tables and table is not None:
                    done_tables.add(id(table))
                    out += self.table_lines(table)
                continue
            out.append(self._line_out(b, kind))
        return out

    def _line_out(self, b, kind: str) -> str:
        """A block that isn't a table's, as the page keeps its line."""
        if tile_edit.is_tile(b):  # a tile (release 5.245): an item line to make, or its task line
            return tile_edit.line_of(b)
        if kind in ("picture", "attachment"):
            level = b.textList().format().indent() if b.textList() is not None else 1
            ref = self.ref_of(b) or ("document", self._image_ref(b))
            text = self._image_name(b) if kind == "picture" else " ".join(b.text().split())
            return notes_page.item_line(kind, text, ref[1], level)
        stored = self.stored_line(b) if kind in ("change", "set", "task") else None
        if kind == "heading":
            return notes_page.heading_line("", b.blockFormat().headingLevel(), heading_words_of(b))
        if stored:  # release 5.150: the line as it's kept, a change line at the list level it's at now
            if kind == "change":
                x = notes_page.read_line(stored)
                stored = notes_page.change_line(x.text, x.ref, x.did, b.textList().format().indent() if b.textList() is not None else 0)
            return stored
        if kind in ("caption", "file", "task", "pointer", "lead"):
            ref = self.ref_of(b)
            text = " ".join(b.text().split())
            if kind in ("pointer", "lead"):
                return notes_page.write([Line(kind, text.removeprefix(POINTER_MARK.strip()).strip(), ref=ref[1])])
            return (notes_page.caption_line(text, ref[1]) if kind == "caption" else notes_page.task_line(text, ref[1]) if kind == "task"
                    else notes_page.file_line(text, ref[1]))
        return notes_page.text_line(block_markup(b)[0])

    @staticmethod
    def _image_ref(block) -> str:
        it = block.begin()
        while not it.atEnd():
            f = it.fragment().charFormat()
            if f.isImageFormat():
                return f.toImageFormat().name().removeprefix("docimg:")
            it += 1
        return ""

    @staticmethod
    def _image_name(block) -> str:
        it = block.begin()
        while not it.atEnd():
            f = it.fragment().charFormat()
            if f.isImageFormat():
                return f.toolTip() or f.toImageFormat().name().removeprefix("docimg:")
            it += 1
        return ""

    @property
    def dirty(self) -> bool:
        return self._save_timer.isActive()

    def save_now(self, leaving: bool = False) -> None:
        """Save what's typed, if anything changed: ``changed`` carries it to docs.db. First the tiles to make that the caret
        has left are made (release 5.245, decision 1086); ``leaving``: the page is losing the caret, so the one it's in too."""
        self._save_timer.stop()
        if self.make_tiles is not None and not self._making:
            # A tile whose bubble has the keyboard is still the caret's (release 5.248), so it isn't made yet.
            open_ = self.bubbles.block() if self.bubbles is not None and self.bubbles.holds_keyboard() else None
            self._make_pending(open_ if open_ is not None else None if leaving or not self.hasFocus() else self.textCursor().block())
        body = self.page()
        if body != self.saved_body:
            self.saved_body = body
            self.changed.emit(body)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.bubbles is not None and self.bubbles.holds_keyboard():  # into its tile's bubble (release 5.248): still in it
            super().focusOutEvent(event)
            return
        self.leave_tile()  # a renamed tile's task renamed: the caret has left it
        self.save_now(leaving=True)  # before the capture window, say, adds to the page
        self.focus_changed.emit(False)
        super().focusOutEvent(event)

    # ---- Task details (release 5.248, decision 1091) ----
    def set_task_details(self, on: bool) -> None:
        """Task details on or off: every tile's people and Due at its line's end. Only drawn: the page doesn't change."""
        if on != self.task_details:
            self.task_details = on
            self.viewport().update()

    def toggle_task_details(self) -> None:
        """Alt+Shift+T: Task details the other way, for the browse window to keep for this page (``details_toggled``)."""
        self.set_task_details(not self.task_details)
        self.details_toggled.emit(self.task_details)

    def has_caret(self) -> bool:
        """Whether the page has the caret: the keyboard, or one of its tile's bubbles has it (release 5.248), so it isn't
        drawn again under the typing."""
        return self.hasFocus() or (self.bubbles is not None and self.bubbles.holds_keyboard())

    def bubble_left(self) -> None:
        """The keyboard left a tile's bubble for somewhere off the page (release 5.248): the tile is left, as when the page
        loses the caret."""
        self.leave_tile()
        self.save_now(leaving=True)
        self.focus_changed.emit(False)
        self.viewport().update()

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.focus_changed.emit(True)
        super().focusInEvent(event)
        self._track_tile()

    # ---- tiles you type (release 5.245, decisions 1083 to 1087) ----
    def _can_tile(self, block) -> bool:
        """Ctrl+T makes a tile of a line of text or a list item: not a heading, a caption, a file, a picture or a table's cell."""
        return self.kind(block) == "text"

    def _track_tile(self) -> None:
        """The caret moved: the tile it left, if any, is left (``_left_tile``); a tile to make it's now in is touched, so the
        page makes it once the caret leaves it (``tile_edit.TOUCHED``)."""
        if self._quiet:
            return
        b = self.textCursor().block()
        prev = self._in_tile.block() if self._in_tile is not None else None
        if prev is not None and prev.isValid() and prev != b:
            self._in_tile = None
            self._left_tile(prev)
            self.viewport().update()  # the tile left is collapsed, its pills gone (release 5.248, decision 1090)
            b = self.textCursor().block()  # a renamed tile's save may have drawn the page again
        if tile_edit.is_tile(b) and self.hasFocus():
            if self._in_tile is None or self._in_tile.block() != b:
                self._in_tile = QTextCursor(b)
            if tile_edit.to_make(b):
                b.setUserState(tile_edit.TOUCHED)
        elif not tile_edit.is_tile(b):
            self._in_tile = None

    def leave_tile(self) -> None:
        """The caret's tile is left now (the page loses the caret, or its lines are moved): renamed, its task is."""
        prev = self._in_tile.block() if self._in_tile is not None else None
        self._in_tile = None
        if prev is not None and prev.isValid():
            self._left_tile(prev)

    def _left_tile(self, block) -> None:
        """The caret left ``block``. A made tile typed with a new name renames its task (decision 1087, amending 352): its
        line has the new name from now on. A tile to make with a name is made at the next save, a moment from now."""
        if not tile_edit.is_tile(block):
            return
        name = tile_edit.renamed(block)
        if name:
            task = tile_edit.task_of(block)
            quiet, self._quiet = self._quiet, True
            try:
                QTextCursor(block).setBlockFormat(tile_edit.tile_format(block.blockFormat(), task, tile_edit.depth_of(block), None, name,
                                                                        tile_edit.room_of(block)))
            finally:
                self._quiet = quiet
            self._save_timer.start()
            self.tile_renamed.emit(task, name)
        elif tile_edit.to_make(block) and tile_edit.name_of(block) and tile_edit.touched(block) and self.make_tiles is not None:
            self._save_timer.start()

    def _make_pending(self, caret) -> None:
        """Make the tasks of the tiles to make that the caret has left (decision 1086), through ``make_tiles``; each then the
        made tile of its task. Undo before a making is gone: the message's Undo takes the tasks back (``make_tiles``)."""
        pend = tile_edit.pending(self, caret)
        if not pend:
            return
        doc, page = self.document(), self._pages
        marks = [QTextCursor(x.block) for x in pend]
        self._making = True
        try:
            # Each with its fields when it has any (release 5.248, decision 1088): its making sets them.
            made = self.make_tiles([x.given() for x in pend])
        finally:
            self._making = False
        if page != self._pages:  # the page was put in again meanwhile: its lines are as docs.db has them
            return
        blocks = [m.block() for m in marks]
        quiet, self._quiet = self._quiet, True
        try:
            if not made:
                tile_edit.untouch(blocks)  # they wait, as item lines, until they're typed in again
                return
            tile_edit.mark_made(blocks, list(made))
            for b in blocks:
                self.style_tile(b)
        finally:
            self._quiet = quiet
        doc.clearUndoRedoStacks()  # Ctrl+Z would make a made tile a tile to make again, and so a second task
        self.viewport().update()

    # release 5.246 (Tasks, the page's tiles as rows): its one way in to the making above
    def make_tile_now(self, block) -> str:
        """A tile to make's task made now, for Tasks (release 5.246: Make it now, or its Who, Due or Today typed in its row):
        the tile touched, then the page saved as when the caret leaves it, so every tile the save makes is made
        (``_make_pending``, with ``make_tiles``' message and Undo). Its task, or "" when it isn't made: no ``make_tiles``,
        no name, a tile above it not made yet, or the making refused (its message says why)."""
        if self.make_tiles is None or self._making or not tile_edit.to_make(block) or not tile_edit.name_of(block):
            return ""
        number = block.blockNumber()
        block.setUserState(tile_edit.TOUCHED)
        self.save_now(leaving=True)
        return tile_edit.task_of(self.document().findBlockByNumber(number))

    def remove_tile(self, block) -> None:
        """Backspace on a made tile's empty name (decision 1087): the line off the page; its task stays (``tile_removed``)."""
        task, title = tile_edit.task_of(block), tile_edit.shown_of(block) or ""
        self._in_tile = None
        self._remove_line(block)
        if task:
            self.tile_removed.emit(task, title)

    def tile_rect(self) -> QRect | None:
        """The made tile the pointer rests on, its line across the page, on the screen; None once it's gone."""
        b = next((x for x in self.blocks() if tile_edit.task_of(x) == self._hover_tile), None) if self._hover_tile else None
        if b is None or not b.isVisible() or not self.isVisible():
            return None
        r = self.document().documentLayout().blockBoundingRect(b).toRect().translated(0, -self.verticalScrollBar().value())
        return QRect(self.viewport().mapToGlobal(QPoint(0, r.top())), QSize(self.viewport().width(), r.height()))

    def _tile_under(self, pos: QPoint) -> str:
        """The made tile whose name is under ``pos``: its task, or ""."""
        b = self.cursorForPosition(pos).block()
        task = tile_edit.task_of(b) if b.isValid() and b.isVisible() else ""
        if not task:
            return ""
        r = self.document().documentLayout().blockBoundingRect(b).translated(0, -self.verticalScrollBar().value())
        start = tile_edit.circle_rect(self, b).left()
        end = QTextCursor(b)
        end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        return task if r.top() <= pos.y() <= r.bottom() and start <= pos.x() <= self.cursorRect(end).right() + 4 else ""

    def _contents_change(self, _pos: int, removed: int, added: int) -> None:
        if self._quiet:
            return
        self._save_timer.start()
        if removed or self.document().blockCount() != self._blocks:
            self._blocks = self.document().blockCount()
            self._restructure.start()

    def _fit(self) -> None:
        """As tall as the page. The frame round the words is its width and the viewport's margins, not the box's height less
        its viewport's: those two disagree while a new height waits to be laid out, as when the quiet page (release 5.201)
        hides most of a page at once and the box is fitted twice in one go."""
        m = self.viewportMargins()
        h = int(self.document().size().height()) + 2 * self.frameWidth() + m.top() + m.bottom()
        if self.zoom.depth:
            h = max(h, self.zoom_room)
        if h != self.height():
            self.setFixedHeight(max(h, 64))

    # ---- checklists (release 5.26) ----
    def _checkable(self, block) -> bool:
        return self.kind(block) == "text"

    def checklist_blocks(self) -> list[tuple[object, str]]:
        """Every checklist line on the page, in page order, with the heading it sits under ("" for none)."""
        out, heading = [], ""
        for b in self.blocks():
            if b.blockFormat().headingLevel():
                heading = " ".join(b.text().split())
            elif self.is_check(b):
                out.append((b, heading))
        return out

    def set_line_from(self, block, source) -> None:
        """A checklist line's words from the summary's row (``source``, a block of its own document): one change, in
        the page's undo, keeping the line's box and greying its words if it's ticked."""
        done = block.blockFormat().marker() == MARKER.Checked
        c = QTextCursor(block)
        c.beginEditBlock()
        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c.removeSelectedText()
        it = source.begin()
        while not it.atEnd():
            fmt = QTextCharFormat(it.fragment().charFormat())
            if done:
                fmt.setForeground(QColor(tokens.colour("ticked")))
            else:
                fmt.clearForeground()
            c.insertText(it.fragment().text(), fmt)
            it += 1
        c.endEditBlock()

    def remove_line(self, block) -> None:
        """Take a line off the page, with its line break: the summary's Remove. Ctrl+Z puts it back."""
        doc, prev = self.document(), block.previous()
        c = QTextCursor(doc)
        c.beginEditBlock()
        if prev.isValid():
            c.setPosition(prev.position() + prev.length() - 1)
            c.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        elif block.next().isValid():
            c.setPosition(block.position())
            c.setPosition(block.next().position(), QTextCursor.MoveMode.KeepAnchor)
        else:
            c.setPosition(block.position())
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c.removeSelectedText()
        if not prev.isValid() and not block.next().isValid():
            self._set_tick(self.document().begin(), None)
        c.endEditBlock()
        self._restructure.start()

    def add_check_item(self, text: str):
        """The summary's Add item (decision 123): a new checklist line at the end of the page, under today's heading when
        the task uses day headings. Returns its block."""
        doc = self.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        last = doc.lastBlock()
        while last.previous().isValid() and not last.text() and self.kind(last) == "text" and not self.is_check(last) \
                and last.textList() is None and not last.previous().text() and self.kind(last.previous()) == "text":
            last = last.previous()
        c.setPosition(last.position() + last.length() - 1)
        fresh = doc.isEmpty() or (not last.text() and self.kind(last) == "text" and last.textList() is None)
        title = notes_page.day_title(date.today())
        if self.day_headings and not any(self.kind(b) == "heading" and b.text().strip() == title for b in self.blocks()):
            self._put(c, Line("heading", title, 1), not fresh)
            self.style_block(c.block())
            fresh = False
        self._put(c, Line("text", "- [ ] " + markup.escape_inline(" ".join(text.split()))), not fresh)
        self.style_block(c.block())
        c.endEditBlock()
        self._restructure.start()
        return c.block()

    def go_to_block(self, block) -> None:
        """The summary's Go to: the line on the page, unfolding what hides it, with the caret at its end."""
        self.reveal(block)
        c = QTextCursor(block)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self.setFocus()
        self.setTextCursor(c)

    # ---- folding ----
    @staticmethod
    def fold_key(block) -> str:
        return f"{block.blockFormat().headingLevel()}:{' '.join(block.text().split())}"

    def folds(self) -> list[str]:
        """The folded headings' keys, kept for the task: a day's too while it's a day line, so its fold is kept for the page
        with Show what DocRepo added on (release 5.260); and since release 5.266 a project's Meetings heading's, kept while it's
        open (``project_notes.MEETINGS_OPEN``)."""
        return [self.fold_key(b) for b in self.blocks()
                if b.blockFormat().headingLevel() in nesting.LEVELS and b.userState() == FOLDED] + self.extras.folds()

    def refold(self) -> None:
        """Show and hide blocks from the headings' folds: a block is hidden under any folded heading above it at a
        higher level. Only the blocks that change are laid out again. The quiet page's own hidden blocks (release 5.201,
        ``_quiet_layout``) are hidden whatever the folds say, and a day line folds nothing (release 5.260); so is what a zoom
        leaves out (``zoom``), a caret it would leave out zooming it out first."""
        doc = self.document()
        self._quiet_layout()
        self.zoom.keep_caret()
        span = self.zoom.span()
        lo, hi, hide_level = None, None, None
        for b in self.blocks():
            level = self.counted_level(b)
            if hide_level is not None and level and level <= hide_level:
                hide_level = None
            n = b.blockNumber()
            visible = (hide_level is None and not self.tucked(b) and n not in self._hidden
                       and (span is None or span[0] <= n <= span[1]))
            if b.isVisible() != visible:
                b.setVisible(visible)
                lo = b.position() if lo is None else lo
                hi = b.position() + b.length()
            if visible and level and b.userState() == FOLDED:
                hide_level = level
        if lo is not None:
            self._quiet = True
            doc.markContentsDirty(lo, hi - lo)
            self._quiet = False
        c = self.textCursor()
        if not c.block().isVisible():  # the caret was folded away: to the end of the line above that shows
            b = c.block()
            while b.isValid() and not b.isVisible():
                b = b.previous()
            if b.isValid():
                c.setPosition(b.position() + b.length() - 1)
                self._moving = True
                self.setTextCursor(c)
                self._moving = False
        self.drawers.check()  # a drawer whose line was folded away closes (release 5.259, T9)
        self.extras.check()  # a project's Meetings heading where it goes now (release 5.266)
        self._fit()
        self.viewport().update()

    def toggle_fold(self, heading) -> None:
        heading.setUserState(-1 if heading.userState() == FOLDED else FOLDED)
        self.refold()
        self.folds_changed.emit()

    def fold_here(self, fold: bool) -> None:
        """Alt+Shift+- and Alt+Shift++, as in OneNote: fold or unfold the section the caret is in: on the quiet page, the
        nearest heading it shows (release 5.201)."""
        h = self.heading_of(self.textCursor().block())
        while h is not None and self.hidden_here(h):
            h = self.heading_of(h.previous()) if h.previous().isValid() else None
        if h is not None:
            h.setUserState(FOLDED if fold else -1)
            self.refold()
            self.folds_changed.emit()

    def fold_all(self, fold: bool) -> None:
        for b in self.blocks():
            if self.counted_level(b):
                b.setUserState(FOLDED if fold else -1)
        self.extras.set_open(not fold, emit=False)
        self.refold()
        self.folds_changed.emit()

    def reveal(self, block) -> bool:
        """Unfold every heading that hides ``block``, and zoom out as far as it takes (release 5.260). Says whether any did."""
        if block.isVisible():
            return False
        self.zoom.out_to(block)
        bound, b = 99, block.previous()
        while b.isValid() and bound > 1:
            level = self.counted_level(b)
            if level and level < bound:
                if b.userState() == FOLDED and not self.hidden_here(b):  # a hidden day heading folds nothing (5.201)
                    b.setUserState(-1)
                bound = level
            b = b.previous()
        self.refold()
        self.folds_changed.emit()
        return True

    def caption_block(self, capture_id: str):
        return next((b for b in self.blocks() if self.ref_of(b) == ("capture", capture_id)), None)

    # ---- ways down a long page (release 5.86, the task pane review's R9 and decision P7) ----
    def outline(self, every: bool = False, drawn: bool = False) -> list[tuple]:
        """Every heading on the page in order, for Jump to: (block, level, whether it's a day), those under a fold too.
        The quiet page's lists its own headings only (release 5.201, decision 892); since release 5.260 only the headings
        that count, levels 1 and 2 (decision 1095), its day lines none (1096). ``every``: every heading, as the page keeps
        them (the workspace counts them so). ``drawn`` (release 5.266, for the outline and Jump to): a project's drawn
        Meetings heading too, where it's drawn, as a ``page_extras.Drawn`` in place of a block."""
        out = []
        for b in self.blocks():
            level = b.blockFormat().headingLevel()
            if level and (every or self.counted_level(b)):
                out.append((b, level, notes_page.day_of(b.text()) is not None))
        return self.extras.outline_at(out) if drawn else out

    def landmarks(self) -> list[tuple[int, int, bool, str]]:
        """Where the headings that show sit, for the scroll bar's marks: (top in the editor, level, whether it's a day, text)."""
        layout = self.document().documentLayout()
        return [(round(layout.blockBoundingRect(b).top()), level, day, " ".join(b.text().split()))
                for b, level, day in self.outline() if b.isVisible()]

    def fold_old_days(self, cutoff: date, fold: bool = True) -> int:
        """Fold (or unfold) every day heading before ``cutoff``, and say how many changed. The Notes menu's option does
        this as a page opens; it doesn't say the folds changed, so what's kept per task is the owner's own folding."""
        n = 0
        for b, _level, day in self.outline(every=True):
            d = notes_page.day_of(b.text()) if day else None
            if d is not None and d < cutoff and (b.userState() == FOLDED) != fold:
                b.setUserState(FOLDED if fold else -1)
                n += 1
        if n:
            self.refold()
        return n

    def go_to_end(self) -> None:
        """Latest: the caret at the page's end, where the newest day is."""
        c = self.textCursor()
        c.movePosition(QTextCursor.MoveOperation.End)
        self.setFocus()
        self.setTextCursor(c)

    # ---- captions as marks in the gutter (release 5.85, the task pane review's R3 and decision P2) ----
    def tucked(self, block) -> bool:
        """Whether a caption is tucked away: it has a line under it, so the page shows its mark beside that line, with
        the caption's words in the mark's tooltip, instead of the caption as a line. A caption with nothing under it
        stays a line, so it has somewhere to be. The quiet page has no captions to tuck (release 5.201): it hides them."""
        if self.quiet or self.kind(block) != "caption":
            return False
        n = block.next()
        return n.isValid() and self.kind(n) not in ("caption", "heading")

    def mark_of(self, block):
        """The tucked caption a visible block carries the mark of: the one just above it."""
        prev = block.previous()
        return prev if prev.isValid() and self.tucked(prev) else None

    @staticmethod
    def mark_name(caption_text: str) -> str:
        """The icon for a caption's words: "Thu 8 Oct 2026 · 10:42 am · Email from Tom Becker: …" is the mail mark."""
        label = caption_text.split(" · ")[-1] if " · " in caption_text else caption_text
        return MARKS.get(label.split(" ")[0].rstrip(":"), "note")

    def mark_at(self, pos: QPoint):
        """The tucked caption whose mark is under ``pos`` in the gutter, or None."""
        if pos.x() >= LEFT:
            return None
        b = self.cursorForPosition(QPoint(LEFT + 4, pos.y())).block()
        if not (b.isValid() and b.isVisible()):
            return None
        m = self.mark_of(b)
        if m is None:
            return None
        r = self._row(b)
        return m if r.top() - 2 <= pos.y() <= r.bottom() + 2 else None

    def _paint_mark(self, p: QPainter, b, caption) -> None:
        r = self._row(b)
        hover = b.blockNumber() == self._hover
        colour = tokens.colour("text2" if hover else "scroll")
        size = MARK
        icon(self.mark_name(caption.text()), colour, size=size).paint(p, QRect(round((LEFT - size) / 2), round(r.center().y() - size / 2), size, size))

    def go_to(self, capture_id: str, refs: Sequence[str] = ()) -> bool:
        """Put the caret on a capture's caption, unfolding what hides it (the Captures tab's On the notes page), or, for a
        capture with no caption (release 5.83), on the first of its documents' lines (``refs``)."""
        b = self.caption_block(capture_id)
        if b is None and refs:
            wanted = {("document", r) for r in refs}
            b = next((x for x in self.blocks() if (self.ref_of(x) or ("document", self._image_ref(x))) in wanted), None)
        if b is None:
            return False
        marked = self.tucked(b) or self.hidden_here(b)
        if self.hidden_here(b):  # the quiet page doesn't show it (release 5.201): the line it shows by
            b = self.landing(b)
        elif marked:  # its mark is beside the line under it (release 5.85): the caret goes to that line's start
            b = b.next()
        self.reveal(b)
        c = QTextCursor(b)
        if not marked:
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self.setFocus()
        self.setTextCursor(c)
        return True

    def go_to_key(self, key: str, scheme: str = "from") -> bool:
        """Put the caret on a move's lead line (``from``) or its pointer line (``moved``), unfolding what hides it (release
        5.143): where a pointer or a lead line was clicked to go."""
        b = next((x for x in self.blocks() if (r := self.ref_of(x)) and r[0] == scheme and (notes_page.pair_of(r[1]) or ("", ""))[1] == key), None)
        if b is None:
            return False
        b = self.landing(b)  # a lead line the quiet page doesn't show: the moved lines under it (release 5.201)
        self.reveal(b)
        c = QTextCursor(b)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self.setFocus()
        self.setTextCursor(c)
        return True

    def line_span(self) -> tuple[int, int, list[str]] | None:
        """The page's lines a Move to task takes (release 5.143, decision 613): the selection's lines, whole, or else the
        caret's line with the list items under it; as (start, end, their lines), places in the page as ``page`` writes it.
        A table counts as its lines, once."""
        c, doc = self.textCursor(), self.document()
        if c.hasSelection():
            first, last = doc.findBlock(c.selectionStart()), doc.findBlock(c.selectionEnd())
            if c.selectionEnd() == last.position() and last != first:
                last = last.previous()  # a selection that ends at a line's start doesn't take that line
        else:
            first = last = c.block()
            if first.textList() is not None:  # the list items under it
                level, b = first.textList().format().indent(), first.next()
                while b.isValid() and b.textList() is not None and b.textList().format().indent() > level and self.kind(b) == "text":
                    last, b = b, b.next()
        out, index, start, end, tables = self._lines_out(), 0, None, None, set()
        for b in self.blocks():
            n = 1
            if self.kind(b) == "cell":
                table = QTextCursor(b).currentTable()
                key = table.firstPosition() if table is not None else -1
                n = 0 if key in tables else len(self.table_lines(table)) if table is not None else 1
                tables.add(key)
            if b == first:
                start = index
            index += n
            if b == last:
                end = index
                break
        if start is None or end is None or end <= start:
            return None
        return start, end, out[start:end]

    def section_summary(self, heading) -> str:
        """What a folded heading's pill says: how many captures it holds, or how many lines. The quiet page counts the lines
        it would show (release 5.201): it names no captures."""
        end, b, captures, lines = self.section_end(heading), heading.next(), 0, 0
        while b.isValid() and b.position() <= end.position():
            if self.hidden_here(b):
                b = b.next()
                continue
            captures += self.kind(b) == "caption"
            table = QTextCursor(b).currentTable()
            if table is None:
                lines += 1
            else:  # a table is as many lines as it has rows
                cell = table.cellAt(b.position())
                lines += cell.column() == 0 and b == cell.firstCursorPosition().block()
            b = b.next()
        if captures:
            return f"{captures} capture{'s' if captures != 1 else ''}"
        return f"{lines} line{'s' if lines != 1 else ''}"

    def _cursor_moved(self) -> None:
        if self._moving or self._quiet or self.textCursor().block().isVisible():
            return
        b = self.textCursor().block()
        if self.zoom.depth and not self.zoom.shows(b):
            self._keep_in_zoom(b)
            return
        self.reveal(b)

    def _keep_in_zoom(self, b) -> None:
        """A key or a click that would take the caret out of the topic zoomed into (release 5.260): it stays at the topic's
        nearest end, its selection kept. Going to a line elsewhere (Jump to, the outline, a capture) zooms out first."""
        lo, hi = self.zoom.span()
        doc, c = self.document(), self.textCursor()
        if b.blockNumber() > hi:
            t = doc.findBlockByNumber(hi)
            while t.isValid() and t.blockNumber() > lo and not t.isVisible():
                t = t.previous()
            pos = t.position() + t.length() - 1
        else:
            pos = doc.findBlockByNumber(lo).position()
        c.setPosition(pos, QTextCursor.MoveMode.KeepAnchor if c.hasSelection() else QTextCursor.MoveMode.MoveAnchor)
        self._moving = True
        self.setTextCursor(c)
        self._moving = False

    # ---- headings ----
    def add_today_heading(self) -> None:
        """Alt+Shift+D (decision 110): today's heading at the caret. With day headings on, the day's captures go under it."""
        title = notes_page.day_title(date.today())
        existing = next((b for b in self.blocks() if self.kind(b) == "heading" and b.text().strip() == title), None)
        if existing is not None and self.hidden_here(existing):  # a day line with nothing under it that shows (release 5.260)
            self.message.emit(f"{title} is already on the page; what's under it shows with Notes ⋯ → Show what DocRepo added.")
            return
        if existing is not None:
            self.reveal(existing)
            c = QTextCursor(existing)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self.setTextCursor(c)
            self.message.emit(f"{title} is already on the page, so the caret went to it.")
            return
        c = self.textCursor()
        b = c.block()
        c.beginEditBlock()
        if not b.text() and self.kind(b) == "text" and b.textList() is None:
            self._put(c, Line("heading", title, 1), False)
        else:
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self._put(c, Line("heading", title, 1), True)
        self.style_block(c.block())
        self._put(c, Line("text", ""), True)
        self.style_block(c.block())
        c.endEditBlock()
        self.setTextCursor(c)
        self._restructure.start()

    def set_heading(self, level: int) -> None:
        """Ctrl+Alt+1 and 2 (OneNote's keys, decision 118): the line becomes a heading of that level, which folds;
        Ctrl+Alt+0 makes it text again; Ctrl+Alt+3 says level 3 is retired (release 5.260, decision 1095). A caption, a
        file line and a list item are left as they are. What's typed next has the line's new look at once, on an empty line
        too (release 5.197, decision 874)."""
        if level not in (0, *nesting.LEVELS):  # level 3 retired (release 5.260, decision 1095)
            self.message.emit(LEVEL_3_RETIRED)
            return
        c = self.textCursor()
        b = c.block()
        if self.kind(b) in (*LINKED, "tile") or b.textList() is not None:
            return
        c.beginEditBlock()
        bf = b.blockFormat()
        bf.setHeadingLevel(level)
        QTextCursor(b).setBlockFormat(bf)
        if not level:
            ranges, it = [], b.begin()
            while not it.atEnd():
                ranges.append((it.fragment().position(), it.fragment().length(), QTextCharFormat(it.fragment().charFormat())))
                it += 1
            r = QTextCursor(b)
            for pos, length, fmt in ranges:
                fmt.clearProperty(QTextFormat.Property.FontPointSize)
                fmt.setFontWeight(QFont.Weight.Normal)
                r.setPosition(pos)
                r.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
                r.setCharFormat(fmt)
            b.setUserState(-1)
        self.style_block(b)
        self._type_as_heading(b, level, c.hasSelection())
        c.endEditBlock()
        self._restructure.start()

    def _type_as_heading(self, block, level: int, selected: bool) -> None:
        """The look of words typed next on ``block``, just made a heading of ``level`` (0 for text): its block char format,
        which an empty line's caret takes, and the editor's current one. ``style_block`` styles only the words a line has,
        so on an empty line the heading's size waited for a second press (release 5.197, decision 874); and an emptied
        heading made text kept its size and weight, saving as bold."""
        now = QTextCharFormat(self.currentCharFormat())
        if level:
            cf = self._char_format("heading", level, "", notes_page.day_of(block.text()) is not None)
            now.setFontPointSize(cf.fontPointSize())
            now.setFontWeight(cf.fontWeight())
        else:
            cf = QTextCharFormat(block.charFormat())
            for f in (cf, now):
                f.clearProperty(QTextFormat.Property.FontPointSize)
                f.clearProperty(QTextFormat.Property.FontWeight)
        QTextCursor(block).setBlockCharFormat(cf)
        if not selected:  # with words selected, their look is the line's already, and the selection may run past it
            self.setCurrentCharFormat(now)

    # ---- moving lines, keeping what each line is ----
    def move_lines(self, step: int) -> None:
        """Alt+Shift+Up and Alt+Shift+Down, as in OneNote: move the line (or the selected lines) with the list items
        under it, or a folded heading with its section, past the line or unit next to it. One Ctrl+Z puts it back."""
        self.leave_tile()  # a tile renamed in it is renamed first, as the page is written from its lines (release 5.245)
        self.drawers.close_all()  # lines moved close their drawers (release 5.259, T9)
        doc, cursor = self.document(), self.textCursor()
        start, end = sorted((cursor.selectionStart(), cursor.selectionEnd()))
        first, last_block = doc.findBlock(start).blockNumber(), doc.findBlock(end)
        last = last_block.blockNumber()
        if cursor.hasSelection() and end == last_block.position() and last > first:
            last -= 1
        first, last = self._unit(first, last)
        if first > 0 and self.tucked(doc.findBlockByNumber(first - 1)):
            first -= 1  # a block's tucked caption moves with it (release 5.85)
        quiet = self.quiet
        if quiet:  # and on the quiet page (release 5.201) its hidden caption, and the file lines it doesn't draw (5.266)
            first, last = self._carried(first, last)
        count = doc.blockCount()
        shows = lambda n: doc.findBlockByNumber(n).isVisible()  # noqa: E731 - a one-line test
        if step < 0:
            if first == 0:
                return
            j = first - 1
            while j > 0 and not shows(j):
                j -= 1
            if quiet and not shows(j):
                return  # nothing shows above it: nothing to move past
            j = self._unit_start(j)
            if j > 0 and self.tucked(doc.findBlockByNumber(j - 1)):
                j -= 1
            if quiet:
                j = self._carried(j, j)[0]
            other = (j, first - 1)
        else:
            if last >= count - 1:
                return
            nxt = last + 1
            if quiet:  # past the next line that shows, with what it carries; the hidden lines between stay above it
                v = nxt
                while v < count - 1 and not shows(v):
                    v += 1
                if not shows(v):
                    return
                other = (nxt, self._carried(v, self._unit(v, v)[1])[1])
            else:
                other = self._unit(nxt, nxt + 1 if nxt + 1 < count and self.tucked(doc.findBlockByNumber(nxt)) else nxt)
        lines = notes_page.lines_of(self.page_all())
        if len(lines) != count:
            self.message.emit("Lines don't move on a page with a table yet. Cut and paste them instead.")
            return
        folded = {n for n in range(count) if doc.findBlockByNumber(n).userState() == FOLDED}
        touched = {n for n in range(count) if doc.findBlockByNumber(n).userState() == tile_edit.TOUCHED}
        unit, moved = list(range(first, last + 1)), list(range(other[0], other[1] + 1))
        order = (list(range(other[0])) + unit + moved + list(range(last + 1, count)) if step < 0
                 else list(range(first)) + moved + unit + list(range(other[1] + 1, count)))
        offset, column = cursor.blockNumber() - first, cursor.positionInBlock()
        new_first = order.index(first)
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        edit.select(QTextCursor.SelectionType.Document)
        edit.removeSelectedText()
        edit.setBlockFormat(QTextBlockFormat())
        edit.setCharFormat(QTextCharFormat())
        self._write_lines(edit, [lines[n] for n in order], True)
        for b in list(self.blocks()):
            self.style_block(b)
        edit.endEditBlock()
        for i, n in enumerate(order):
            doc.findBlockByNumber(i).setUserState(FOLDED if n in folded else tile_edit.TOUCHED if n in touched else -1)
        self.refold()
        block = doc.findBlockByNumber(min(doc.blockCount() - 1, new_first + offset))
        here = QTextCursor(block)
        here.setPosition(block.position() + min(column, block.length() - 1))
        self.setTextCursor(here)

    def _carried(self, first: int, last: int) -> tuple[int, int]:
        """Lines ``first`` to ``last`` with what the quiet page hides that goes with them (release 5.201): the hidden
        caption just above, and the hidden file lines just under (release 5.266: files saved to the task, not drawn)."""
        doc = self.document()
        if first > 0 and first - 1 in self._hidden and self.kind(doc.findBlockByNumber(first - 1)) == "caption":
            first -= 1
        while last + 1 < doc.blockCount() and last + 1 in self._run_lines:
            last += 1
        return first, last

    def _unit(self, first: int, last: int) -> tuple[int, int]:
        """Lines ``first`` to ``last``, with the list items under the last of them, or a folded heading's section."""
        doc = self.document()
        b = doc.findBlockByNumber(last)
        if self.counted_level(b) and b.userState() == FOLDED:
            return first, self.section_end(b).blockNumber()
        return super()._unit(first, last)

    def _unit_start(self, n: int) -> int:
        """The first line of the unit that ends at line ``n``: a folded heading whose section it's in, or itself."""
        b = self.document().findBlockByNumber(n)
        if b.isVisible():
            return n
        h = b
        while h.isValid() and not (h.isVisible() and self.counted_level(h)):
            h = h.previous()
        return h.blockNumber() if h.isValid() else n

    def page_all(self) -> str:
        """The page, every line kept, empty ones at its end too: what moving lines works on. (A table makes the
        lines and the blocks differ in number, so lines don't move on a page with one.)"""
        return "\n".join(self._lines_out())

    # ---- keys ----
    NAV = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}

    def _skip_hidden(self, step: int, keep: bool) -> None:
        """After a move, a caret in a folded section goes on past it, as if the section weren't there."""
        c = self.textCursor()
        b = c.block()
        if b.isVisible():
            return
        while b.isValid() and not b.isVisible():
            b = b.next() if step > 0 else b.previous()
        if not b.isValid():
            b = self.document().lastBlock() if step > 0 else self.document().begin()
            while b.isValid() and not b.isVisible():
                b = b.previous() if step > 0 else b.next()
        if not b.isValid():
            return
        # The near end of the line it lands on: past what's hidden, or back from an end with nothing that shows beyond it
        # (a zoom's, release 5.260), where it stays.
        pos = b.position() if b.position() > c.position() else b.position() + b.length() - 1
        c.setPosition(pos, QTextCursor.MoveMode.KeepAnchor if keep else QTextCursor.MoveMode.MoveAnchor)
        self._moving = True
        self.setTextCursor(c)
        self._moving = False

    def event(self, event) -> bool:  # noqa: D102 - Qt's
        if self.file_links is not None and self.file_links.handle(event):  # ``[[``'s list and its keys, before the rest (5.324)
            return True
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self.drawers.claims(event):
            # Alt+Down, Alt+Up and Esc on a made tile (release 5.259, decision 1092): its drawers, before any shortcut.
            if event.type() == QEvent.Type.KeyPress:
                self.drawers.key(event)
            event.accept()
            return True
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self.extras.claims(event):
            # Alt+Up and Esc while a meeting's drawer is open on a project's Meetings heading (release 5.266): it closes.
            if event.type() == QEvent.Type.KeyPress:
                self.extras.key(event)
            event.accept()
            return True
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self.zoom.claims(event):
            # Alt+Shift+0, 1 and 2, Ctrl+] and Ctrl+[, and while zoomed Esc (release 5.260, decisions 1094 and 1098): after a
            # drawer's Esc, before any shortcut, so a work window's Esc doesn't close it while a topic is zoomed into.
            if event.type() == QEvent.Type.KeyPress:
                self.zoom.key(event)
            event.accept()
            return True
        return super().event(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.drawers.place()  # each open drawer as wide as the page (release 5.259)
        self.extras.place()  # and a project's Add a heading line and Meetings heading (release 5.266)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        key, mods = event.key(), event.modifiers()
        combo = self._key_action(event)
        c = self.textCursor()
        b = c.block()
        kind = self.kind(b)
        if kind == "cell" and self._table_key(event):
            return
        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown) and self.on_page_key is not None:
            self.on_page_key(-1 if key == Qt.Key.Key_PageUp else 1, bool(mods & Qt.KeyboardModifier.ShiftModifier))
            return
        moving = key in self.NAV and not mods & Qt.KeyboardModifier.AltModifier
        if moving or (combo is not None and key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and mods & Qt.KeyboardModifier.ControlModifier
                      and not mods & Qt.KeyboardModifier.AltModifier):
            self._moving = True
            try:
                super().keyPressEvent(event)
            finally:
                self._moving = False
            self._skip_hidden(self.NAV.get(key, 1), bool(mods & Qt.KeyboardModifier.ShiftModifier))
            return
        if combo is not None:
            super().keyPressEvent(event)
            return
        if kind in ("tile", "task") and tile_edit.is_tile(b):
            # A tile's own keys and its name typed (release 5.245, decisions 1085 and 1087): RichEdit's, through ``tile_edit``.
            if self.quiet and not c.hasSelection() and self._joins_hidden(key, c, b):
                return
            if key == Qt.Key.Key_Delete and not c.hasSelection() and c.atBlockEnd() and b.next().isValid() \
                    and self.kind(b.next()) not in ("text", "cell", "tile"):
                self.message.emit("Delete here would join the heading or caption below to this line, so it does nothing.")
                return
            super().keyPressEvent(event)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and kind in ("picture", "attachment"):
            self._to_description(b)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and kind not in ("text", "cell"):
            # Enter on a heading, a caption or a file line never splits it: a new line of text under it.
            if b.userState() == FOLDED:
                b.setUserState(-1)
                self.refold()
            c.beginEditBlock()
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self._put(c, Line("text", ""), True)
            self.style_block(c.block())
            c.endEditBlock()
            self.setTextCursor(c)
            return
        if kind in (*LINKED, "picture", "attachment") and not c.hasSelection() and key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self._remove_line(b)
            return
        if self.quiet and not c.hasSelection() and kind != "cell" and self._joins_hidden(key, c, b):
            return
        if key == Qt.Key.Key_Backspace and not c.hasSelection() and c.positionInBlock() == 0 and b.previous().isValid() \
                and self.tucked(b.previous()) and kind != "cell":
            self._remove_line(b.previous())  # Backspace at a block's start takes its tucked caption off: the text is untied
            return
        if key == Qt.Key.Key_Backspace and not c.hasSelection() and c.positionInBlock() == 0 and b.previous().isValid() \
                and self.kind(b.previous()) not in ("text", "cell", "tile") and b.textList() is None and kind != "cell":
            if not b.text():
                c.select(QTextCursor.SelectionType.BlockUnderCursor)
                c.removeSelectedText()
            elif kind == "text":
                self.message.emit("Backspace here would join this line to the heading or caption above, so it does nothing.")
            else:
                super().keyPressEvent(event)
            return
        if key == Qt.Key.Key_Delete and not c.hasSelection() and c.atBlockEnd() and b.next().isValid() \
                and self.kind(b.next()) not in ("text", "cell") and kind != "cell":
            self.message.emit("Delete here would join the heading or caption below to this line, so it does nothing.")
            return
        if kind in ("picture", "attachment") and event.text() and event.text().isprintable() and not mods & Qt.KeyboardModifier.ControlModifier:
            self._to_description(b)  # typing on a picture or a file goes to its description
        elif kind in LINKED and event.text() and event.text().isprintable() and not mods & Qt.KeyboardModifier.ControlModifier:
            # Typing on a caption goes to the line below it: the caption stays the capture's (decision 109).
            nxt = b.next()
            if nxt.isValid() and self.kind(nxt) == "text" and nxt.isVisible():
                c = QTextCursor(nxt)
            else:
                c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                self._put(c, Line("text", ""), True)
                self.style_block(c.block())
            self.setTextCursor(c)
            self.setCurrentCharFormat(QTextCharFormat())
        super().keyPressEvent(event)

    def _joins_hidden(self, key: int, c: QTextCursor, b) -> bool:
        """Backspace at a line's start, or Delete at its end, next to a line the quiet page doesn't show (release 5.201):
        it would join the two, so it doesn't; an empty line goes on Backspace. Says whether it took the key."""
        if key == Qt.Key.Key_Backspace and c.positionInBlock() == 0 and b.previous().isValid() and self.hidden_here(b.previous()) \
                and b.textList() is None:
            if not b.text():
                c.select(QTextCursor.SelectionType.BlockUnderCursor)
                c.removeSelectedText()
            else:
                self.message.emit("Backspace here would join this line to one the page doesn't show, so it does nothing. "
                                  "Notes ⋯ → Show what DocRepo added shows it.")
            return True
        if key == Qt.Key.Key_Delete and c.atBlockEnd() and b.next().isValid() and self.hidden_here(b.next()):
            self.message.emit("Delete here would join a line the page doesn't show to this one, so it does nothing. "
                              "Notes ⋯ → Show what DocRepo added shows it.")
            return True
        return False

    def _description_of(self, block):
        """The list item under a picture or attachment, a level in: its description, if it has one."""
        nxt = block.next()
        level = block.textList().format().indent() if block.textList() is not None else 1
        if nxt.isValid() and nxt.textList() is not None and nxt.textList().format().indent() == level + 1 and self.kind(nxt) == "text":
            return nxt
        return None

    def _to_description(self, block) -> None:
        """The caret to a picture's or attachment's description, made if it has none."""
        d = self._description_of(block)
        c = QTextCursor(block)
        if d is None:
            level = block.textList().format().indent() if block.textList() is not None else 1
            c.beginEditBlock()
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self._put(c, Line("text", "  " * level + "- "), True)
            self.style_block(c.block())
            c.endEditBlock()
        else:
            c = QTextCursor(d)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self.setTextCursor(c)
        self.setCurrentCharFormat(QTextCharFormat())

    def _remove_line(self, block) -> None:
        """A caption or file line goes with the line break before it, so the line below keeps its own format. A picture
        or attachment goes with its description; its file and capture stay (decision 125)."""
        if self.kind(block) in ("picture", "attachment"):
            d = self._description_of(block)
            c = QTextCursor(self.document())
            c.beginEditBlock()
            if d is not None:
                self.remove_line(d)
            self.remove_line(block)
            c.endEditBlock()
            self.message.emit("Taken off the page. Its file and its capture stay, and Captures says it's not on the page. "
                              "Ctrl+Z puts it back.")
            return
        ref, prev = self.ref_of(block), block.previous()
        c = QTextCursor(self.document())
        c.beginEditBlock()
        if prev.isValid():
            c.setPosition(prev.position() + prev.length() - 1)
            c.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
        elif block.next().isValid():  # the first line: it goes with the line break after it; the next line keeps its format
            c.setPosition(block.position())
            c.setPosition(block.next().position(), QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
        else:
            c.setPosition(block.position())
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
            c.setBlockCharFormat(QTextCharFormat())
            self.style_block(c.block())
        c.endEditBlock()
        self.setTextCursor(c)
        if ref and ref[0] == "capture":
            self.message.emit(f"Caption removed: the text under it is no longer tied to {ref[1]}, and Captures says so. Ctrl+Z puts it back.")
        self._restructure.start()

    # ---- copy and paste: inside the page, lines stay what they are ----
    def createMimeDataFromSelection(self):  # noqa: N802 - Qt's name
        """A copy (release 5.249): ``RichEdit``'s, its HTML written from the page's lines with its tiles' tasks and its
        pictures' files (``copy_html``), and the page's own token, unique to this editor (its ``id`` with its count), so
        only this page pastes it back as its lines: the task page's editor and the workspace's could each paste the
        other's old copy when their counts met."""
        mime = super().createMimeDataFromSelection()
        self._copied = None  # the page's own copy is its fragment, below, not RichEdit's markup
        mime.removeFormat(MARKUP_MIME)
        c = self.textCursor()
        doc, start, end = self.document(), c.selectionStart(), c.selectionEnd()

        def at_edge(pos: int) -> bool:
            b = doc.findBlock(pos)
            return pos in (b.position(), b.position() + b.length() - 1)

        self._clip_token += 1
        self._clip = c.selection()
        self._clip_lines = doc.findBlock(start) != doc.findBlock(end) and at_edge(start) and at_edge(end)
        first = doc.findBlock(start)
        lst = first.textList()
        self._clip_first = (QTextBlockFormat(first.blockFormat()),
                            (lst.format().indent(), lst.format().style() in NUMBERED) if lst is not None else None)
        mime.setData(PAGE_MIME, QByteArray(self._clip_id().encode()))
        return mime

    def _clip_id(self) -> str:
        """The page's last copy's token: this editor's own, and which copy (release 5.249)."""
        return f"{id(self)}:{self._clip_token}"

    def copy_html(self, lines: list[str]) -> str:
        """The HTML a copy of the page's ``lines`` puts on the clipboard (``clip_html.page_html``), with each made tile's
        task's title and state and each picture's own file."""
        from docrepo import clip_html

        # With Task details on, a copied tile says its who and due too (decision 1113, joined with release 5.248).
        details = self._clip_details if self.task_details else None
        return clip_html.page_html(lines, picture=self._clip_picture, tile=self._clip_tile, details=details)

    def _clip_details(self, task_id: str, fields: tile_fields.Fields) -> str:
        """A tile's Task details for a copy, "Tom · Fri 11 Dec", as its line's end shows them (release 5.248): a made tile's
        from its task, a tile to make's from its fields."""
        if task_id:
            return tile_edit.task_details(self, task_id)[0]
        return tile_fields.details(tile_fields.field_people(fields), fields.due, tile_edit.today_of(self))[0]

    def _clip_tile(self, task_id: str) -> tuple[str, bool] | None:
        """A made tile's task, for a copy: its title, and whether it's closed."""
        t = self.tile(task_id)
        return (t.title, t.closed) if t is not None else None

    def _clip_picture(self, document_id: str) -> tuple[str, int, int] | None:
        """A picture's own file, for a copy, at the size the page shows it; None when there's none to read."""
        from PySide6.QtGui import QImageReader

        path = self.picture_path(document_id) if self.picture_path else None
        if path is None or not Path(path).is_file():
            return None
        size = QImageReader(str(path)).size()
        if size.width() <= 0 or size.height() <= 0:
            return None
        w = min(size.width(), PICTURE_WIDTH)
        return str(Path(path).resolve()), w, max(1, round(size.height() * w / size.width()))

    def _clip_block(self, block, start: int, end: int, seen: set[int]) -> list[str]:
        """A copied line as the page keeps it, a heading's or a line of text's cut to the selection; a table once, whole;
        a line only the notes hide (release 5.201) left out."""
        if self.hidden_here(block):
            return []
        kind = self.kind(block)
        if kind == "cell":
            table = QTextCursor(block).currentTable()
            if table is None or table.firstPosition() in seen:
                return []
            seen.add(table.firstPosition())
            return self.table_lines(table)
        cut = start > block.position() or end < block.position() + block.length() - 1
        if cut and kind == "heading":
            return [notes_page.heading_line("", block.blockFormat().headingLevel(), heading_words_of(block, (start, end)))]
        if cut and kind == "text":
            return [notes_page.text_line(block_markup(block, span=(start, end))[0])]
        return [self._line_out(block, kind)]

    def _words_line(self, block, start: int, end: int) -> str:
        """Part of one line, copied: its words, with their marks on a line of text or a tile's name, as a line of text."""
        from docrepo.ui.rich_edit import heading_as_words, words_between

        if self.kind(block) == "heading":
            return notes_page.text_line(markup.escape_line_start(heading_as_words(block, start, end)))
        marked = self.kind(block) in ("text", "tile")
        return notes_page.text_line(markup.escape_line_start(words_between(block, start, end, marks=marked)))

    def _style_pasted(self, first: int, last: int) -> None:
        """The lines a paste from elsewhere put in, ``first`` to ``last`` by number, given their kind's look (release
        5.249): a heading's size, room and weight, a line's spacing."""
        doc = self.document()
        for n in range(first, last + 1):
            b = doc.findBlockByNumber(n)
            if b.isValid() and self.kind(b) != "cell":
                self.style_block(b)

    def _paste_html_tables(self, html: str) -> None:
        """Pasted HTML with tables: each table as a table of the page's (one line of text a cell, merged cells split, no
        colours or widths), and the rest as lines of DocRepo's markup, in after the caret's line. Since release 5.249
        (decision 1114) a heading at level 1 or 2 stays a heading and a deeper one is bold words; Word's and Outlook's
        lists are real lists, their marks kept; a link stays a link, as ``RichEdit``'s paste keeps one (release 5.257, which
        ended 5.66's address spelled out after its words); and the message says how many pictures among the words weren't
        kept."""
        from docrepo import paste

        tmp = QTextDocument()
        tmp.setHtml(paste.mso_lists_to_html(html))
        text_links.keep_links(tmp)
        lines: list[Line] = []
        it = tmp.rootFrame().begin()
        while not it.atEnd():
            frame, b = it.currentFrame(), it.currentBlock()
            if frame is not None and isinstance(frame, QTextTable):
                lines += [Line("row", x) for x in self.table_lines(frame)]
            elif b.isValid():
                words, _ = block_markup(b, deepest=2)
                level = b.blockFormat().headingLevel()
                if 0 < level <= 2 and b.textList() is None and words:
                    lines.append(Line("heading", markup.heading_of(words)[1], level))
                elif words.strip():
                    lines.append(Line("text", words))
            it += 1
        self.say_pictures_left(paste.pictures_in(html))
        if not lines:
            return
        c = self.textCursor()
        c.clearSelection()
        here = c.block()
        fresh = not here.text() and self.kind(here) == "text" and here.textList() is None
        # The lines and their styling are one edit, so the page is laid out once and one Ctrl+Z takes the paste back.
        # Styled after the edit, each line was a relayout and a step of undo of its own: 2.5 s and 1,839 steps on a year
        # of weekly meetings (release 5.68).
        c.beginEditBlock()
        self._write_lines(c, lines, fresh)
        for b in list(self.blocks()):
            if self.kind(b) != "cell":
                self.style_block(b)
        c.endEditBlock()
        self.setTextCursor(c)
        self._restructure.start()

    def canInsertFromMimeData(self, source) -> bool:  # noqa: N802 - Qt's name
        return source.hasUrls() or source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:  # noqa: N802 - Qt's name
        # Read as data, not hasFormat: Qt's own copy lists only its own formats, as the clipboard hands it back here.
        ours = self._clip is not None and bytes(source.data(PAGE_MIME)).decode(errors="ignore") == self._clip_id()
        if not ours:
            if self.takes_drawing(source):  # a drawing from PowerPoint or Visio: its picture (release 5.255, decision 1109)
                self.image_pasted.emit(source.imageData())
                return
            files =[u.toLocalFile() for u in source.urls() if u.isLocalFile() and Path(u.toLocalFile()).is_file()] if source.hasUrls() else []
            if files:  # files dropped on the page: captures of the page's (decision 126)
                self.files_dropped.emit(files)
                return
            if source.hasHtml() and "<table" in source.html().lower():  # a table from Excel, Word or a web page (128)
                self._paste_html_tables(source.html())
                return
            super().insertFromMimeData(source)
            return
        tmp = QTextDocument()
        QTextCursor(tmp).insertFragment(self._clip)
        if tmp.rootFrame().childFrames():  # a table among what's pasted: Qt's own paste keeps it
            self.textCursor().insertFragment(self._clip)
            self._restructure.start()
            return
        rows = []
        b = tmp.begin()
        while b.isValid():
            rows.append(b)
            b = b.next()
        c = self.textCursor()
        if not self._clip_lines:
            # A line's words (Qt starts a whole line's words with a line break, to carry its format): in at the caret.
            c.beginEditBlock()
            c.removeSelectedText()
            for row in rows:
                it = row.begin()
                while not it.atEnd():
                    fmt = QTextCharFormat(it.fragment().charFormat())
                    if not text_links.target_of(fmt):  # a link in the words stays one (release 5.257); a line's link doesn't
                        fmt.setAnchor(False)
                        fmt.clearProperty(QTextFormat.Property.AnchorHref)
                    c.insertText(it.fragment().text(), fmt)
                    it += 1
            c.endEditBlock()
            self.setTextCursor(c)
            return
        first_kept = True
        if len(rows) > 1 and not rows[0].text():
            rows, first_kept = rows[1:], False
        if len(rows) > 1 and not rows[-1].text():
            rows = rows[:-1]
        c.clearSelection()
        here = c.block()
        fresh = not here.text() and self.kind(here) == "text" and here.textList() is None
        c.beginEditBlock()
        if not fresh:
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        for i, row in enumerate(rows):
            # A fragment's first line comes back without its format (a heading as plain text), so it's the copied one's.
            own = i == 0 and first_kept and self._clip_first is not None
            bf = QTextBlockFormat(self._clip_first[0] if own else row.blockFormat())
            bf.clearProperty(QTextFormat.Property.ObjectIndex)
            if i or not fresh:
                c.insertBlock(bf, QTextCharFormat())
            else:
                c.setBlockFormat(bf)
            listed = self._clip_first[1] if own else (
                (row.textList().format().indent(), row.textList().format().style() in NUMBERED) if row.textList() is not None else None)
            if listed is not None:
                self._join_list(c, *listed)
            it = row.begin()
            while not it.atEnd():
                c.insertText(it.fragment().text(), it.fragment().charFormat())
                it += 1
            self.style_block(c.block())
        c.endEditBlock()
        self.setTextCursor(c)
        self._restructure.start()

    # ---- the mouse: fold arrows, captions and file lines ----
    def _row(self, block) -> QRect:
        return self.cursorRect(QTextCursor(block))

    def heading_row_at(self, pos: QPoint):
        b = self.cursorForPosition(QPoint(LEFT + 4, pos.y())).block()
        if b.isValid() and b.isVisible() and self.counted_level(b):
            r = self._row(b)
            if r.top() - 4 <= pos.y() <= r.bottom() + 4:
                return b
        return None

    def picture_at(self, pos: QPoint) -> str | None:
        """The document ID of the pasted picture under ``pos`` (its image's name is ``docimg:<id>``), or None: a "File:"
        line's link is a document too, but no picture."""
        hit = self.picture_hit(pos)
        return hit[0] if hit else None

    def picture_hit(self, pos: QPoint) -> tuple[str, int] | None:
        """The pasted picture under ``pos``: (its document ID, where its character is), or None."""
        if not self.anchorAt(pos).startswith("document:"):
            return None
        at = self.cursorForPosition(pos).position()
        for p in (at, at - 1):
            if p >= 0 and (doc := self._picture_id_at(p)):
                return doc, p
        return None

    def _picture_id_at(self, position: int) -> str:
        """The document ID of the picture whose character is at ``position``, or ""."""
        if position < 0 or position + 1 >= self.document().characterCount():
            return ""
        c = QTextCursor(self.document())
        c.setPosition(position)
        c.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
        f = c.charFormat()
        if f.isImageFormat() and (name := f.toImageFormat().name()).startswith("docimg:"):
            return name.partition(":")[2]
        return ""

    def picture_char(self, document_id: str) -> int | None:
        """Where the first picture of ``document_id`` on the page has its character, or None when it isn't on the page."""
        for b in self.blocks():
            it = b.begin()
            while not it.atEnd():
                frag = it.fragment()
                f = frag.charFormat()
                if f.isImageFormat() and f.toImageFormat().name() == f"docimg:{document_id}":
                    return frag.position()
                it += 1
        return None

    def ask_markup(self, kind: str, document_id: str, at: int) -> None:
        """Ask for the markup window on the picture at ``at`` (release 5.256): ``markpic`` for the picture itself,
        ``markorig`` for the one a marked-up copy was made from. The browse window answers through ``open_link``."""
        self.picture_asked = (document_id, at)
        self.open_link.emit(f"{kind}:{document_id}")

    def set_picture_ref(self, old_id: str, new_id: str, name: str = "", at: int | None = None) -> bool:
        """The picture of ``old_id`` shows ``new_id`` instead (release 5.256: its marked-up copy, in its place), named
        ``name`` (its tooltip, and the page's line). The one at ``at`` when that's still it, else the first on the page.
        Its description, the list item under it, stays as it is. One step of the page's Undo, saved with the page. False
        when the picture isn't on the page any more. A new document, so Qt's cache of pictures can't show the old one."""
        if at is None or self._picture_id_at(at) != old_id:
            at = self.picture_char(old_id)
        if at is None:
            return False
        c = QTextCursor(self.document())
        c.setPosition(at)
        c.setPosition(at + 1, QTextCursor.MoveMode.KeepAnchor)
        old_name = c.charFormat().toolTip()
        c.beginEditBlock()
        c.setCharFormat(self._image_format(name or old_name or new_id, new_id))
        c.endEditBlock()
        return True

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """A double-click on a picture opens it in the markup window (release 5.256, decision 1110); until then it opened its
        file (release 5.165, decision 770), which Ctrl+click still does. A read-only page's picture opens its file."""
        if event.button() == Qt.MouseButton.LeftButton and (hit := self.picture_hit(event.position().toPoint())):
            if self.isReadOnly():
                self.open_link.emit(f"openpic:{hit[0]}")
            else:
                self.ask_markup("markpic", *hit)
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pos = event.position().toPoint()
        if self.bubbles is not None and not self.isReadOnly() and self.bubbles.press(event):
            return  # a tile's pill (release 5.248)
        if self.drawers.press(event):
            return  # a made tile's Notes or Updates mark: its drawer (release 5.259)
        if event.button() == Qt.MouseButton.LeftButton and (pic := self.picture_at(pos)):
            # A click on a picture stays where it is (release 5.165, decision 770): a plain click puts the cursor there,
            # nothing more; Ctrl+click opens its file. Its document is Go to its document, on the right-click menu. A
            # double-click opens it in the markup window (release 5.256).
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.open_link.emit(f"openpic:{pic}")
                return
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier \
                and (said := self.said_in_at(pos)) is not None:
            # A turn on a From the meeting block's Said in line (release 5.290): the transcript there; Notes, the meeting.
            if said[1] == "Notes":
                self.open_ref.emit(said[0])
            else:
                self.turn_opened.emit(*said)
            return
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier \
                and (link := text_links.link_under(self, pos)) is not None:
            # A link in the words (release 5.257, decision 1112): a web address to the browser, a path to its program.
            self.open_link.emit(markup.link_href(link[2]))
            return
        if event.button() == Qt.MouseButton.LeftButton:
            h = self.heading_row_at(pos) if pos.x() < LEFT else None
            if h is not None:
                self.toggle_fold(h)
                return
            m = self.mark_at(pos)
            if m is not None:
                ref = self.ref_of(m)
                if ref:
                    self.open_ref.emit(ref[1])
                return
            hit = self.tile_hit(pos)
            if hit is not None and hit[0] == "circle":  # a tile's circle opens the state menu (decision 652)
                self.tile_state.emit(hit[1], self.viewport().mapToGlobal(pos))
                return
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier and (task := self._tile_under(pos)):
                self.open_ref.emit(task)  # Ctrl+click on a made tile opens its task (decision 1087, amending 652)
                return
            scheme, _, ref = self.anchorAt(pos).partition(":")
            if scheme in ("change", "set") and ref and not event.modifiers():  # release 5.150: the task it changed
                if ref != self.page_task:
                    self.open_ref.emit(ref)
                    return
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:  # Ctrl+click opens a link (release 5.67)
                if scheme == "document" and ref:
                    self.open_link.emit(f"opendoc:{ref}")
                    return
                address = self.address_at(pos)
                if address:
                    self.open_link.emit("openurl:" + quote(address, safe=""))
                    return
            if scheme in ("capture", "document", "task") and ref and not event.modifiers():
                self.open_ref.emit(ref)
                return
            if scheme in ("moved", "from") and ref and not event.modifiers():  # release 5.143: where the lines went, or came from
                self.open_ref.emit(f"{scheme}:{ref}")
                return
        super().mousePressEvent(event)

    # ---- addresses in the page's words (release 5.67, round 6's decision 315) ----
    def address_at(self, pos: QPoint) -> str | None:
        """The web address in the words under ``pos``, tidied, or None."""
        c = self.cursorForPosition(pos)
        b, i = c.block(), c.positionInBlock()
        for m in ADDRESS.finditer(b.text()):
            if m.start() <= i < m.end() or (i == m.end() and pos.x() <= self.cursorRect(c).right() + 2):
                a = read_address(m.group(0), one=False)
                return a.value if a.kind == "link" else None
        return None

    def mark_addresses(self) -> None:
        """Underline each web address in the page's words in the accent colour, as extra selections: shown, never saved,
        so the page's markup doesn't change. Ctrl+click opens one."""
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(tokens.colour("accent")))
        fmt.setFontUnderline(True)
        marks = []
        b = self.document().begin()
        while b.isValid():
            text = b.text()
            if "http" in text.lower():
                for m in ADDRESS.finditer(text):
                    a = read_address(m.group(0), one=False)
                    if a.kind != "link":
                        continue
                    c = QTextCursor(b)
                    c.setPosition(b.position() + m.start())
                    # The tidied address starts where the match does and is no longer than it: a full stop after it is the sentence's.
                    c.setPosition(b.position() + m.start() + len(a.value), QTextCursor.MoveMode.KeepAnchor)
                    mark = QTextEdit.ExtraSelection()
                    mark.cursor, mark.format = c, fmt
                    marks.append(mark)
            if text.startswith(SAID_IN) and self.said_in_meeting(b):  # a From the meeting block's turns (release 5.290)
                for m in SAID_TOKEN.finditer(text, len(SAID_IN)):
                    c = QTextCursor(b)
                    c.setPosition(b.position() + m.start())
                    c.setPosition(b.position() + m.end(), QTextCursor.MoveMode.KeepAnchor)
                    mark = QTextEdit.ExtraSelection()
                    mark.cursor, mark.format = c, fmt
                    marks.append(mark)
            b = b.next()
        self.setExtraSelections(marks)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pos = event.position().toPoint()
        row = self.heading_row_at(pos)
        marked = self.mark_at(pos)
        hover = row.blockNumber() if row is not None else marked.next().blockNumber() if marked is not None else -1
        if hover != self._hover:
            self._hover = hover
            self.viewport().update()
        scheme, _, target = self.anchorAt(pos).partition(":")
        link_tip = text_links.hover(self, pos)  # a link in the words (release 5.257): underlined, its address
        address = self.address_at(pos) if not scheme else None
        mark = self.mark_at(pos)
        tile = self.tile_hit(pos)
        picture = self.picture_at(pos) is not None  # a picture's click puts the cursor there; Ctrl+click opens it (decision 770)
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        under = self._tile_under(pos)  # a made tile's name: its card, and Ctrl+click opens it (release 5.245)
        if under != self._hover_tile:
            self._hover_tile = under
            self.tile_hover.emit(under)
        to_make = tile_edit.to_make_at(self, pos) is not None
        if self.drawers.set_hover(pos):  # a made tile's line: its drawers' marks (release 5.259)
            self.viewport().update()
        drawer_tip = self.drawers.tip_at(pos)
        said = self.said_in_at(pos)  # a From the meeting block's turn (release 5.290)
        said_tip = self.turn_tip(*said) if said is not None else ""
        hand = (bool(said) and ctrl) or (bool(drawer_tip) or (row is not None and pos.x() < LEFT) or mark is not None
                or (scheme in ("capture", "document", "task", "moved", "from") and (not picture or ctrl))
                or (scheme in ("change", "set") and target != self.page_task) or (tile is not None and tile[0] == "circle")
                or self.checkbox_at(pos) is not None or (address is not None and event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                or (bool(under) and ctrl) or (bool(link_tip) and ctrl))
        self.viewport().setToolTip(drawer_tip if drawer_tip
                                   else said_tip if said_tip
                                   else f"{mark.text()}. Click to open the capture." if mark is not None
                                   else tile[2] if tile is not None
                                   else tile_edit.TO_MAKE_TIP if to_make
                                   else link_tip if link_tip
                                   else f"Ctrl+click opens it in your browser: {address}" if address
                                   else self.file_marks.tip_at(pos) if self.file_marks is not None else "")
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if hand else Qt.CursorShape.IBeamCursor)
        QTextEdit.mouseMoveEvent(self, event)  # the cursor's shape is set here, for the arrows and links too

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._hover = -1
        self.drawers.set_hover(None)
        if self._hover_tile:
            self._hover_tile = ""
            self.tile_hover.emit("")
        self.viewport().update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        area = event.rect()
        p = QPainter(self.viewport())
        self._cover_folded_tables(p)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        small = tokens.ui_font(tokens.CAPTION)
        layout = self.document().documentLayout()
        b = self.cursorForPosition(QPoint(LEFT + 4, area.top())).block()
        if b.previous().isValid():
            b = b.previous()
        while b.isValid():
            if b.isVisible():
                if layout.blockBoundingRect(b).top() > area.bottom():
                    break
                if self.counted_level(b):
                    self._paint_heading(p, b, small)
                elif self.day_line(b):
                    self._paint_day_line(p, b)
                elif b.blockFormat().headingLevel():
                    pass  # a retired level 3: its bold words, no arrow (release 5.260)
                else:
                    m = self.mark_of(b)
                    if m is not None:
                        self._paint_mark(p, b, m)
                    if self.tile_of is not None:  # a task line drawn as its tile (release 5.150)
                        self._paint_tile(p, b)
                        self.drawers.paint(p, b)  # a made tile's Notes and Updates marks (release 5.259)
            b = b.next()
        p.end()

    def _cover_folded_tables(self, p: QPainter) -> None:
        """A table in a folded section keeps its borders (Qt lays out a table whose lines are hidden), so they're covered."""
        layout, dy = self.document().documentLayout(), self.verticalScrollBar().value()
        for frame in self.document().rootFrame().childFrames():
            first = frame.firstCursorPosition().block() if isinstance(frame, QTextTable) else None
            if first is None or first.isVisible():
                continue
            # The gap between the lines that show above and below it: the table's leftovers are all in there.
            above, below = first.previous(), frame.lastCursorPosition().block().next()
            while above.isValid() and not above.isVisible():
                above = above.previous()
            while below.isValid() and not below.isVisible():
                below = below.next()
            top = layout.blockBoundingRect(above).bottom() if above.isValid() else 0
            bottom = layout.blockBoundingRect(below).top() if below.isValid() else self.document().size().height()
            if bottom > top:
                p.fillRect(QRectF(0, top - dy, self.viewport().width(), bottom - top),
                           QColor(tokens.colour("content")))

    def _paint_day_line(self, p: QPainter, b) -> None:
        """A day line (release 5.260, decision 1096): its date, drawn as the text, then a hairline to the page's right edge."""
        r = self._row(b)
        line = b.layout().lineAt(0)
        x = r.left() + line.naturalTextWidth() + 10
        right = self.viewport().width() - self.document().documentMargin()
        if right > x:
            y = round(r.center().y()) + 0.5
            p.setPen(QPen(QColor(tokens.colour("stroke")), 1))
            p.drawLine(QPointF(x, y), QPointF(right, y))

    def _paint_heading(self, p: QPainter, b, small: QFont) -> None:
        r = self._row(b)
        folded, hover = b.userState() == FOLDED, b.blockNumber() == self._hover
        cx, cy, s = LEFT / 2, r.center().y() + 0.5, 4.5
        path = QPainterPath()
        if folded:
            path.moveTo(cx - s / 2, cy - s)
            path.lineTo(cx + s * 0.75, cy)
            path.lineTo(cx - s / 2, cy + s)
        else:
            path.moveTo(cx - s, cy - s / 2)
            path.lineTo(cx + s, cy - s / 2)
            path.lineTo(cx, cy + s * 0.75)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tokens.colour("text2" if folded or hover else "scroll")))
        p.drawPath(path)
        if folded:
            line = b.layout().lineAt(0)
            text = self.section_summary(b)
            fm = QFontMetrics(small)
            x = r.left() + line.naturalTextWidth() + 12
            pill = QRectF(x, r.center().y() - fm.height() / 2 - 1, fm.horizontalAdvance(text) + 14, fm.height() + 2)
            p.setBrush(QColor(tokens.colour("hover")))
            p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            p.setFont(small)
            p.setPen(_grey())
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
