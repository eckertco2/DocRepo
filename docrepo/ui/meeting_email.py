"""A drafted email's window: read it, change who it goes to and its subject, tick its files, then Open in Outlook
(release 5.299, stage J of meeting processing; the design workspace's ``docs/mods/meeting-emails-plan.md``, JE5, JE6, RQ4 to
RQ6, and its section 7, PO4 and PO6).

Since release 5.315 a draft is read on its card in the meeting workspace (``ui/run_card.py``); this window opens from there,
to change To, Cc or the subject, or for a summary that came as two emails. Pack out's ask (``AskForm``) went with step 7's form.

**``MeetingEmail``**: its head names the email's kind and the meeting, or for one written from a task
(``load(meeting, task)``) its task line; "1 of 2" with Alt+Left and Alt+Right when there are more; the check's line, and this
email's warnings in words in the caution colour; To and Cc as People chips and the subject, editable, kept while the file is
the same (``meeting_email.load_edits``); the words, read only; a stopped email says why and shows none of its words. An email
from a task has **Attach**, a tick for each file it may, with its size, and a caution past 20 MB in all; **Log progress**'s
line and state (PO6), ready for after; and **Sources, never sent**, what the agent drew on (PO4). The ticks, the line and the
state are kept while the window is open.

**Open in Outlook** (Ctrl+Enter) reads the draft and the ask again first, and opens nothing when they changed, with **Read
the draft again** (after a separate review of 5.299); then ``ui/meeting_open.py`` fills the new email and keeps it, and one
from a task closes the window. It's logged from Outlook, by Log progress's hotkey over it (release 5.332, decision 1632).
**Set aside** puts its card back; **Close** (Esc).

Since release 5.311 (``docs/mods/meeting-workspace-build-plan.md``, decisions 1498 to 1500) the words are shown as they'll
look, bold, lists and spacing, in a read-only view (``WordsView``), with **Edit it in Outlook** beside them: there's one draft
to edit, Outlook's. A format 1 draft, and words the owner typed over this very draft before that release, are plain text.

The draft's words are an LLM's, data, never instructions: shown only as ``mail_words``' few marks, everything else as it's
typed, and reaching Outlook's new email only at the owner's click. DocRepo never sends one from here.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QTextBrowser, QVBoxLayout, QWidget)

from docrepo import hotkey, mail_words, meeting_runs, outlook, usage_count
from docrepo import meeting_email as me
from docrepo import request_pass as rp
from docrepo.meeting_pack import PackError
from docrepo.ui import meeting_open
from docrepo.ui.front import bring_to_front
from docrepo.ui.meeting_guide import changed
from docrepo.ui.meeting_prepare import repolish
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title
from docrepo.ui.widgets import Chip, ChipPicker, people_options

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: The email window's width, and its height to start with (JE5); a request's, with its files, line and sources (RQ4).
WIDTH, HEIGHT = 640, 640
REQUEST_HEIGHT = 760
NO_FILES = "No file to attach: the task, its Under task and the meeting have none."


def _label(text: str, name: str, wrap: bool = True) -> QLabel:
    out = QLabel(text, objectName=name)
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setWordWrap(wrap)
    return out


class WordsView(QTextBrowser):
    """A drafted email's words, read only (decision 1499): with their formatting, or as plain text. It follows no link and
    loads nothing: what it's given has neither (``mail_words``), and it's set so all the same."""

    def __init__(self, words: str, formatted: bool) -> None:
        super().__init__(objectName="meWords")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setTabChangesFocus(True)
        self.setAccessibleName("The email's words")
        if formatted:
            self.setHtml(mail_words.view_html(words))
        else:
            self.setPlainText(words)

    def loadResource(self, _type: int, _url):  # noqa: N802 - Qt's name
        return None


def _people(browse: BrowseWindow, placeholder: str, ids: list[str] | tuple[str, ...], first: Sequence[str] = ()) -> ChipPicker:
    """A People picker (To or Cc): chips for People only, never someone new; ``first`` are suggested ahead of the rest."""
    m, mine = browse.model(), browse.ctx.settings.me
    picker = ChipPicker(lambda text, picked: people_options(browse.model(), mine, text, picked, first), placeholder)
    picker.set_chips([Chip(p, m.person_name(p)) for p in ids if p in m.people])
    return picker


# ---- the draft, read and edited (JE5, JE6) ----
def email_of(browse: BrowseWindow) -> MeetingEmail | None:
    return getattr(browse, "meeting_email", None)


class MeetingEmail(QWidget):
    """The meeting's email window: see the module's notes."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "meeting", "Email")
        self.setMinimumSize(WIDTH, 480)
        self.resize(WIDTH, HEIGHT)
        self.meeting = ""
        #: Step 7 as read when the window loaded: the draft, its digest and its check.
        self.po: me.PackOut | None = None
        #: The email shown, by its place in the file; the owner's edits, by place, while the file is the same.
        self.index = 0
        self.edits: dict[int, me.Written] = {}
        #: The shown email's fields, when it can be used.
        self.to: ChipPicker | None = None
        self.cc: ChipPicker | None = None
        self.subject: QLineEdit | None = None
        self.words: WordsView | None = None
        #: Edit it in Outlook, beside the words (decision 1499): Open in Outlook by the name of what it's for.
        self.edit_link: QPushButton | None = None
        #: What the window said last: the words, and whether they're an error.
        self.said_words: tuple[str, bool] | None = None
        #: Why Open in Outlook was refused, read again first (the ask gone, asked or settled again, a new draft), until the
        #: draft is read again; and Read the draft again's button while it's shown (after a separate review of 5.299).
        self.stale: str | None = None
        self.reload_button: QPushButton | None = None
        #: The kind of error the last read failed with, so a failure that lasts is logged once.
        self.failing: str | None = None
        #: A request's window (release 5.300): its task, the request as read, and its own fields; the ticks, line and
        #: state the owner set, by the draft's digest, kept while the window is open.
        self.task: str | None = None
        self.req: rp.Request | None = None
        self.ticks: dict[str, QCheckBox] = {}
        self.offered: dict[str, rp.Offered] = {}
        self.line: QLineEdit | None = None
        self.state: QComboBox | None = None
        self.size_note: QLabel | None = None
        self.request_kept: dict[str, tuple[list[str], str, str]] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 0)
        lay.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = _label("", "mgTitle")
        top.addWidget(self.title, 1)
        self.back = QPushButton("‹", objectName="link")
        self.back.setToolTip("The email before (Alt+Left)")
        self.back.clicked.connect(lambda _=False: self.step(-1))
        self.place_label = _label("", "mgNote", wrap=False)
        self.ahead = QPushButton("›", objectName="link")
        self.ahead.setToolTip("The next email (Alt+Right)")
        self.ahead.clicked.connect(lambda _=False: self.step(1))
        for w in (self.back, self.place_label, self.ahead):
            top.addWidget(w, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        self.check = _label("", "mgNote")
        lay.addWidget(self.check)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(8)
        lay.addWidget(self.body, 1)
        self.said = _label("", "mgSaid")
        self.said.setVisible(False)
        lay.addWidget(self.said)
        foot = QWidget(objectName="mgFoot")
        foot.setFixedHeight(52)
        row = QHBoxLayout(foot)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.aside_button = QPushButton("Set aside")
        self.aside_button.setToolTip("This draft isn't offered again; a new file from meeting-email is")
        self.aside_button.clicked.connect(lambda _=False: self.set_aside())
        row.addWidget(self.aside_button)
        row.addStretch(1)
        close = QPushButton("Close")
        close.setToolTip("Close: your changes to To, Cc and Subject are kept while the draft is the same (Esc)")
        close.clicked.connect(lambda _=False: self.close())
        row.addWidget(close)
        self.open_button = QPushButton("Open in Outlook", objectName="primary")
        self.open_button.setToolTip("A new email in Outlook with To, Cc, the subject and the words filled in, for you to send "
                                    f"there. {self._keys_words()} Opening it sends nothing (Ctrl+Enter)")
        self.open_button.clicked.connect(lambda _=False: self.open_in_outlook())
        row.addWidget(self.open_button)
        lay.addWidget(foot)
        for keys, act in (("Ctrl+Return", self.open_in_outlook), ("Ctrl+Enter", self.open_in_outlook),
                          ("Alt+Left", lambda: self.step(-1)), ("Alt+Right", lambda: self.step(1))):
            QShortcut(QKeySequence(keys), self, act, context=Qt.ShortcutContext.WindowShortcut)

    # ---- reading ----
    def load(self, meeting_id: str, task: str | None = None) -> None:
        """The window on a meeting's draft: read and checked again, the owner's edits on it kept, on the first email not
        opened yet. With ``task`` (release 5.300), on that follow-up's request."""
        if self.meeting:
            self._keep_edits()
        self.meeting, self.task, self.stale = meeting_id, task, None
        self.po = self._read() or me.PackOut(problem="The draft couldn't be read. Close this window and Read the draft again.")
        po = self.po
        self.edits = me.load_edits(self.browse.conn, self._edits_key(), po.digest) if po.digest else {}
        usable = po.report.usable() if po.report is not None else []
        opened = po.done.opened if po.done is not None else {}
        self.index = next((i for i in usable if i not in opened), usable[0] if usable else 0)
        t = self.browse.model().tasks.get(task or meeting_id)
        what = "Request" if task else "Email"
        self.setWindowTitle(window_title("meeting", what, t.title if t is not None else task or meeting_id))
        if task and self.height() < REQUEST_HEIGHT:
            self.resize(self.width(), REQUEST_HEIGHT)
        self.said_words = None
        self.draw()

    def _edits_key(self) -> str:
        """Where the owner's edits are kept: by the meeting for its summary, by the task for a request."""
        return self.task or self.meeting

    def _read(self) -> me.PackOut | None:
        """Step 7 read from the files (``meeting_email.pack_out``); a draft that can't be read is its problem said, and
        any other failure None, logged once while it lasts: never an exception in a Qt slot (after a separate review).
        For one from a task (release 5.300), its card's (``meeting_runs.read``), as one email."""
        ctx = self.browse.ctx
        try:
            if self.task:
                board = meeting_runs.read(self.browse.conn, ctx.data_root, ctx.settings, self.browse.model(), self.meeting)
                s = board.standing(self.task)
                self.req = req = s.request if s is not None and s.request.round is not None and s.request.document() is None else None
                out = rp.as_pack_out(req, board.ask) if req is not None else me.PackOut(
                    problem=f"No email is asked for from {self.task} now. The meeting's workspace says where it is.")
            else:
                self.req = None
                out = me.pack_out(self.browse.conn, ctx.data_root, ctx.settings, self.browse.model(), self.meeting)
        except PackError as e:
            out = me.PackOut(problem=str(e))
        except Exception:  # noqa: BLE001 - the window's caution, never a crash
            if self.failing is None:
                log.exception("meeting email: %s's draft couldn't be read", self.meeting)
            self.failing = "read"
            return None
        self.failing = None
        return out

    def emails(self) -> list[me.Email]:
        return self.po.report.emails if self.po is not None and self.po.report is not None else []

    def usable(self) -> bool:
        """Whether the shown email can be opened: the file usable and this email not stopped."""
        r = self.po.report if self.po is not None else None
        return r is not None and self.index in r.usable()

    def shown(self) -> me.Written | None:
        """The shown email as it stands: the owner's edits, else as written."""
        emails = self.emails()
        if not self.usable() or self.index >= len(emails):
            return None
        return self.edits.get(self.index, me.written_of(emails[self.index]))

    # ---- drawing ----
    def draw(self) -> None:
        """The head, the check's line, this email's warnings, its fields (or why it can't be used), and the foot."""
        self.to = self.cc = None
        self.subject, self.words, self.edit_link = None, None, None
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            if item.widget() is not None:  # hidden first, so the last draw's rows never paint under this one's
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                self._drop(item.layout())
        po, emails = self.po, self.emails()
        t = self.browse.model().tasks.get(self.meeting)
        name = f"{self.meeting} {t.title}" if t is not None else self.meeting
        report = po.report if po is not None else None
        kind = emails[self.index].kind if self.index < len(emails) else me.SUMMARY
        f = self.req.follow if self.req is not None else None
        if self.task:  # a request's task line (RQ4)
            self.title.setText(rp.task_line(self.browse.model(), f) if f is not None else f"Request · {self.task}")
        else:
            self.title.setText(f"{me.KIND_NAMES.get(kind, 'Meeting email')} · {name}")
        many = len(emails) > 1
        for w in (self.back, self.place_label, self.ahead):
            w.setVisible(many)
        self.place_label.setText(f"{self.index + 1} of {len(emails)}")
        self.back.setEnabled(self.index > 0)
        self.ahead.setEnabled(self.index < len(emails) - 1)
        self.check.setText(me.check_line(report) if report is not None else "")
        self.check.setVisible(report is not None)
        self.reload_button = None
        if self.stale is not None:  # Open in Outlook refused: read it again first
            box = self._caution("It wasn't opened in Outlook", [self.stale])
            self.reload_button = QPushButton("Read the draft again", objectName="link")
            self.reload_button.setToolTip("Read the draft and what you asked again, then open it")
            self.reload_button.clicked.connect(lambda _=False: self.reload())
            box.layout().addWidget(self.reload_button, 0, Qt.AlignmentFlag.AlignLeft)
            self.body_lay.addWidget(box)
        if report is None:
            self.body_lay.addWidget(self._caution("There's no draft to read",
                                                  [po.problem if po is not None and po.problem else
                                                   "meeting-email's draft isn't in Copilot's folder, or it's older than "
                                                   "what you asked. Process with Copilot says what to do."]))
        elif report.stopped or not self.usable():
            problems = [f.kind for f in report.problems if report.stopped or f.where == f"emails[{self.index}]"]
            codes = list(dict.fromkeys(problems))
            words = rp.code_words if self.task else me.code_words
            box = self._caution("The draft can't be used" if report.stopped else "This email can't be used",
                                [words(c) for c in codes], codes)
            self.body_lay.addWidget(box)
        else:
            self._fields()
        if not self.usable():
            self.body_lay.addStretch(1)
        opened = self.po.done.opened if self.po is not None and self.po.done is not None else {}
        self.open_button.setEnabled(self.usable() and self.stale is None)
        self.open_button.setText("Open in Outlook again" if self.index in opened else "Open in Outlook")
        self.aside_button.setEnabled(report is not None and bool(self.po and self.po.ask))
        if self.said_words is not None:
            self._show_said(*self.said_words)
        else:
            self.said.setVisible(False)

    @staticmethod
    def _drop(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                MeetingEmail._drop(item.layout())

    def _caution(self, head: str, lines: list[str], codes: list[str] | None = None) -> QFrame:
        box = QFrame(objectName="mgCaution")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        lay.addWidget(_label(head, "mgCautionHead"))
        for line in lines:
            lay.addWidget(_label(line, "mgLine"))
        if codes:
            lay.addWidget(_label(" · ".join(codes), "mgCode"))
        return box

    def _fields(self) -> None:
        """This email's warnings in words, then To, Cc and the subject, as edited or as written, and the words, read only
        (decision 1499)."""
        report = self.po.report if self.po is not None else None
        assert report is not None
        for line in me.missing(report):  # an email asked for and not written (after a separate review of 5.299)
            self.body_lay.addWidget(_label(line, "meWarn"))
        for code in report.of(self.index):
            self.body_lay.addWidget(_label((rp.code_words if self.task else me.code_words)(code), "meWarn"))
        opened = self.po.done.opened.get(self.index) if self.po is not None and self.po.done is not None else None
        if opened:
            self.body_lay.addWidget(_label(f"Opened in Outlook {opened[:16]}. Opening it again makes another new email.",
                                           "mgNote"))
        w = self.shown()
        assert w is not None
        formatted = me.is_formatted(report.emails[self.index], w)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.to = _people(self.browse, "Add someone in People…", w.to)
        self.cc = _people(self.browse, "Add someone in People…", w.cc)
        self.subject = QLineEdit(w.subject)
        self.subject.setMaxLength(me.MAX_SUBJECT)
        for i, (name, widget) in enumerate((("To", self.to), ("Cc", self.cc), ("Subject", self.subject))):
            grid.addWidget(_label(name, "prepKey", wrap=False), i, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(widget, i, 1)
        self.body_lay.addLayout(grid)
        head = QHBoxLayout()
        head.addWidget(_label("Words", "prepKey", wrap=False))
        head.addStretch(1)
        self.edit_link = QPushButton("Edit it in Outlook", objectName="link")
        self.edit_link.setToolTip("Opens it in Outlook, where you change its words (Ctrl+Enter)")
        self.edit_link.setEnabled(self.stale is None)
        self.edit_link.clicked.connect(lambda _=False: self.open_in_outlook())
        head.addWidget(self.edit_link)
        self.body_lay.addLayout(head)
        self.words = WordsView(w.words, formatted)
        self.body_lay.addWidget(self.words, 1)
        if w.words != report.emails[self.index].words:  # typed here before release 5.311, on this very draft
            self.body_lay.addWidget(_label("These are the words you typed over this draft, as plain text.", "mgNote"))
        if self.task:
            self._request_fields()
            return
        self.body_lay.addWidget(_label("To, Cc and Subject are kept as you change them while this draft is the same. Nothing "
                                       "is sent: Open in Outlook fills a new email for you to change and send there.", "mgNote"))

    def _request_fields(self) -> None:
        """A request's own rows (RQ4, PO4, PO6): Attach, a tick for every file offered (the task's, its Under task's and the
        meeting's saved and linked files that are there and ``opener`` allows), those meeting-email named first and ticked,
        the rest unticked, each with its size, and the caution past 20 MB; Log progress's line and state; and the sources,
        never sent."""
        req = self.req
        email = req.email() if req is not None else None
        assert req is not None and email is not None and req.follow is not None
        ctx = self.browse.ctx
        files = rp.files_for(self.browse.model(), ctx.data_root, [req.task, req.follow.under or "", self.meeting])
        self.offered = {x.doc: x for x in files}
        ticked, line, state = self.request_kept.get(self.po.digest if self.po else "", (list(email.attach), email.line,
                                                                                       email.state))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        files_box = QVBoxLayout()
        files_box.setSpacing(2)
        self.ticks = {}
        named = [d for d in email.attach if d in self.offered]
        for doc in named + [d for d in self.offered if d not in named]:  # every file offered (RQ4), its picks first
            x = self.offered[doc]
            box = QCheckBox(f"{x.name} · {_size(x.size)}")
            box.setChecked(doc in ticked)
            box.setToolTip("Attached to the new email when ticked")
            box.toggled.connect(lambda _=False: self._sized())
            self.ticks[doc] = box
            files_box.addWidget(box)
        if not self.offered:
            files_box.addWidget(_label(NO_FILES, "mgNote"))
        self.size_note = _label(rp.TOO_BIG_WORDS, "meWarn")
        files_box.addWidget(self.size_note)
        self.line = QLineEdit(line)
        self.line.setMaxLength(rp.MAX_LINE)
        self.line.setPlaceholderText("What you did, for Log progress after")
        self.state = QComboBox()
        for words, key in ((rp.ASKS, rp.ASKS), (rp.TELLS, rp.TELLS)):
            self.state.addItem(words, key)
        self.state.setCurrentIndex(max(0, self.state.findData(state)))
        self.state.setToolTip("The state Log progress opens on: Waiting on a reply when it asks, Closed when it only tells")
        log_row = QHBoxLayout()
        log_row.setSpacing(8)
        log_row.addWidget(self.line, 1)
        log_row.addWidget(self.state)
        sources = _label("\n".join(f"· {s}" for s in email.sources) if email.sources else "None given.", "mgNote")
        for i, (name, item) in enumerate((("Attach", files_box), ("Log progress", log_row), ("Sources, never sent", sources))):
            grid.addWidget(_label(name, "prepKey", wrap=False), i, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            if isinstance(item, QWidget):
                grid.addWidget(item, i, 1)
            else:
                grid.addLayout(item, i, 1)
        self.body_lay.addLayout(grid)
        self._sized()
        self.body_lay.addWidget(_label("Nothing is sent from here: Open in Outlook fills a new email with the files ticked. "
                                       + self._keys_words(), "mgNote"))

    def _keys_words(self) -> str:
        """Log progress's keys over Outlook, as set now (release 5.332, decision 1632)."""
        return hotkey.progress_words(self.browse.ctx.settings.progress_hotkey)

    def _sized(self) -> None:
        if self.size_note is None:
            return
        total = sum(self.offered[d].size for d, box in self.ticks.items() if box.isChecked() and d in self.offered)
        self.size_note.setVisible(total > rp.TOO_BIG)

    def request_values(self) -> tuple[list[str], str, str]:
        """A request's ticks, line and state as they stand."""
        try:
            ticked = [d for d, box in self.ticks.items() if box.isChecked()]
            line = self.line.text() if self.line is not None else ""
            state = str(self.state.currentData()) if self.state is not None else rp.ASKS
        except RuntimeError:  # its widgets gone with the window
            return self.request_kept.get(self.po.digest if self.po else "", ([], "", rp.ASKS))
        return ticked, line, state

    # ---- what the buttons do ----
    def _keep_edits(self) -> None:
        """The shown email's fields kept, when they differ from what was written, while the file is the same."""
        emails = self.emails()
        shown = self.shown()
        if self.po is None or not self.po.digest or self.to is None or self.subject is None or shown is None:
            return
        try:
            w = me.Written(tuple(self.to.values()), tuple(self.cc.values()) if self.cc is not None else (),
                           self.subject.text(), shown.words)  # the words are Outlook's to change (decision 1499)
        except RuntimeError:  # its widgets gone with the window
            return
        if w != me.written_of(emails[self.index]):
            self.edits[self.index] = w
        else:
            self.edits.pop(self.index, None)
        me.save_edits(self.browse.conn, self._edits_key(), self.po.digest, self.edits)
        if self.task and self.line is not None:  # a request's ticks, line and state, while the window is open (a call)
            self.request_kept[self.po.digest] = self.request_values()

    def step(self, by: int) -> None:
        """Alt+Left and Alt+Right: the email before or after, edits kept."""
        to = self.index + by
        if not 0 <= to < len(self.emails()):
            return
        self._keep_edits()
        self.index = to
        self.said_words = None
        self.draw()

    def open_in_outlook(self) -> None:
        """Open in Outlook (JE6): the email as edited filled into a new one, kept as a T-mail on the meeting and in
        ``Imports``; the guide reads again. Never sent."""
        po = self.po
        if po is None or po.report is None or not self.usable():
            return
        self._keep_edits()
        w = self.shown()
        assert w is not None
        if not w.subject.strip() or not w.words.strip():
            self.say("It needs a subject and words before it's opened.", True)
            return
        why = self._changed_since(po)  # read again first (after a separate review of 5.299)
        if why is not None:
            self.stale, self.said_words = why, None
            self.draw()
            return
        if self.task:
            self._open_request(w)
            return
        b = self.browse
        try:
            out = meeting_open.summary(b, self.meeting, po, self.index, w)
        except outlook.OutlookError as e:
            self.say(f"{me.WHAT}: {e}", True)
            return
        usage_count.step("meeting.in_outlook")  # release 5.322
        self.load(self.meeting, self.task)  # read again: it's opened now, so the next email not opened is shown
        self.say(out.words, out.trouble)
        changed(b)  # the guide and the card read again: done once every email is opened

    def _open_request(self, w: me.Written) -> None:
        """Open in Outlook on an email from a task (RQ5, RQ6; ``meeting_open.request``): then the window closes. Nothing here
        sends it, and Log progress opens on it only at its hotkey, over it in Outlook (release 5.332, decision 1632)."""
        b, req, po = self.browse, self.req, self.po
        assert req is not None and po is not None
        try:
            out = meeting_open.request(b, self.meeting, req, w, self.offered, *self.request_values())
        except outlook.OutlookError as e:
            self.say(f"{rp.WHAT}: {e}", True)
            return
        usage_count.step("meeting.in_outlook")  # release 5.322
        self.close()
        self.request_kept.pop(po.digest, None)
        changed(b)  # the guide and the card read again: opened, to log
        self.said_words = (out.words, out.trouble)
        win = getattr(b, "meeting_workspace", None)
        if win is not None and win.isVisible() and win.meeting == self.meeting:
            win.say(out.words, out.trouble)

    def _changed_since(self, po: me.PackOut) -> str | None:
        """Why the draft can't be opened as read: the ask gone (the settle undone), the proposals settled again, asked
        again, or a new draft; None when it's all as it was read."""
        was = self.req
        now = self._read()
        if now is None:
            return "The draft couldn't be read again, so it wasn't opened."
        if self.task:  # from a task: its run and its draft as read (release 5.300)
            return meeting_open.changed_since(was, po.ask, self.req, now.ask) if was is not None else now.problem
        return meeting_open.summary_changed_since(po, now)

    def reload(self) -> None:
        """Read the draft again: the window on it as it is now, the refusal gone."""
        if self.meeting:
            self.load(self.meeting, self.task)

    def set_aside(self) -> None:
        """Set aside (JE5): this draft isn't offered again, and its card goes back; a new file from meeting-email is offered."""
        po = self.po
        if po is None or po.ask is None or not po.digest:
            return
        self._keep_edits()
        ctx, conn = self.browse.ctx, self.browse.conn
        board = meeting_runs.read(conn, ctx.data_root, ctx.settings, self.browse.model(), self.meeting)
        if self.task and self.req is not None:  # from a task (release 5.300): its card is put back
            rp.set_aside(conn, self.meeting, self.task, self.req.round.digest if self.req.round else "", po.digest, ctx.now())
            s = board.standing(self.task)
            card = s.card if s is not None else None
        else:
            me.set_aside(conn, self.meeting, po.ask.digest, po.digest, ctx.now())
            card = board.summary.card if board.summary is not None else None
        if card is not None:
            meeting_runs.put_back(conn, card)
        changed(self.browse)
        self.close()

    def check_now(self) -> None:
        """On coming back to the window: a draft meeting-email wrote again is read again (edits on the old one aren't for
        the new)."""
        if not self.meeting or self.po is None:
            return
        now = self._read()
        if now is None:
            self.say("The draft couldn't be read again: what's shown is as it was read.", True)
            return
        if now.digest != self.po.digest:
            self.load(self.meeting, self.task)
            self.say("meeting-email wrote the draft again: this is the new one.")

    # ---- the window's line ----
    def say(self, words: str, error: bool = False) -> None:
        self.said_words = (words, error)
        self._show_said(words, error)

    def _show_said(self, words: str, error: bool) -> None:
        self.said.setText(words)
        self.said.setProperty("error", error)
        repolish(self.said)
        self.said.setVisible(bool(words))

    # ---- Qt's ----
    def changeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.check_now()

    def closeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        self._keep_edits()
        super().closeEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if e.key() == Qt.Key.Key_Escape:
            self.close()
            e.accept()
        else:
            super().keyPressEvent(e)


def _size(n: int) -> str:
    """A file's size in words: "840 KB", "1.2 MB"."""
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024)):,} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def open_email(browse: BrowseWindow, meeting_id: str, parent: QWidget | None = None, task: str | None = None) -> MeetingEmail:
    """The meeting's email window (JE5): one, kept on the browse window, read again each time it's opened, centred on
    ``parent`` when it isn't open already. With ``task`` (release 5.300), on that follow-up's request."""
    win = email_of(browse)
    if win is None:
        win = MeetingEmail(browse)
        browse.meeting_email = win
    shown = win.isVisible()
    win.load(meeting_id, task)
    if not shown:
        over = parent or browse
        if over is not None and over.isVisible():
            centre = over.frameGeometry().center()
            win.move(centre.x() - win.width() // 2, centre.y() - win.height() // 2)
    bring_to_front(win)
    if win.words is not None:
        win.words.setFocus()  # the arrows and Page Down read it
    return win
