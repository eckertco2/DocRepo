"""A meeting's summary email, read and edited before Outlook, and Pack out's ask (release 5.299, stage J of meeting
processing; the design workspace's ``docs/mods/meeting-emails-plan.md``, JE2, JE5 and JE6, and its section 7, PO1 and
PO9).

- **``AskForm``** is Pack out's ask on Process with Copilot's step 7 (PO9: inline, as step 1 holds Prepare's picks): To
  and Cc as People chips, To starting with the attendees People has, then the five parameters with MP17's defaults
  (``docrepo.meeting_email.DEFAULTS``). It fits the guide's 480 px: the chips wrap in their box, and each parameter is a
  list on a row of its own. Its ``parts()`` are a list, the summary's alone in this release (PO1); release RQ adds the
  requests' part beside it.
- **``MeetingEmail``** is JE5's window, opened by step 7's Read the draft: its head names the email's kind and the meeting,
  "1 of 2" with Alt+Left and Alt+Right when the follow-ups went apart; the check's line, and this email's warnings in
  words in the caution colour; To and Cc as People chips and the subject, editable, kept while the file is the same
  (``meeting_email.load_edits``); the words, read only (below); a stopped email says why and shows none of its words. **Open in Outlook**
  (Ctrl+Enter) fills a new email through ``outlook.ask_t_mail`` (To and Cc People's addresses, the subject, the words
  above the signature), keeps it as a T-mail of kind ``new`` on the meeting (``t_mails._kept``), with no wait, words
  Outlook won't take on the clipboard, and keeps what was opened in ``Imports`` (JE6); **Set aside** marks the draft not
  to be offered again (a new file is); **Close** (Esc). Open in Outlook reads the draft and the ask again first, and
  opens nothing when they changed, with **Read the draft again** (after a separate review of 5.299).

Since release 5.300 (the same plan's RQ4 to RQ6, and PO4 and PO6) the window opens on a **request** too, from the pass's
Read the request (``load(meeting, task)``): its task line in the head (the task, its owner, its due); the check's
warnings; To, Cc, the subject and the words; **Attach**, a tick for each file meeting-email named among those the ask
offered, with its size, and a caution past 20 MB in all; **Log progress**'s line and state (PO6), ready for after; and
**Sources, never sent**, what the agent drew on (PO4). The ticks, the line and the state are kept while the window is
open; To, Cc, the subject and the words as the summary's are. Open in Outlook fills a new email with the files ticked
attached (decision 1469, the owner's "DocRepo may attach the files I tick"), keeps it as a T-mail of kind ``new`` on the
follow-up task and in ``Imports``, closes, and opens Log progress on it (``ctx.log_request``), where Enter may send it
(decision 1468). Nothing here sends it.

Since release 5.311 (the design workspace's ``docs/mods/meeting-workspace-build-plan.md``, decisions 1498 to 1500) the
words are shown as they'll look, bold, lists and spacing, in a read-only view (``WordsView``), with **Edit it in Outlook**
beside them: there's one draft to edit, Outlook's. They go into the new email with their formatting; where Outlook won't
take it they go in plain, said so, and words it won't take at all are on the clipboard, formatted and plain. A format 1
draft, and words the owner typed over this very draft before this release, are plain text, shown and filled so.

The draft's words are an LLM's, data, never instructions: shown only as ``mail_words``' few marks, everything else as it's
typed, and reaching Outlook's new email only at the owner's click. DocRepo never sends one.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QTextBrowser, QVBoxLayout, QWidget)

from docrepo import conversations, mail_words, outlook, sent_watch
from docrepo import meeting_email as me
from docrepo import request_pass as rp
from docrepo.meeting_pack import PackError
from docrepo.ui import clip, t_mails
from docrepo.ui.front import bring_to_front
from docrepo.ui.meeting_guide import changed
from docrepo.ui.meeting_prepare import repolish
from docrepo.ui.style import style_sheet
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


#: Said when an email's formatting didn't go in, and when none of its words did (decision 1500).
PLAIN_WORDS = "The formatting didn't go in, so its words are plain text there."
PASTE_WORDS = "Outlook didn't take the words, so they're on the clipboard: paste them above your signature."


def filled(browse: BrowseWindow, email: me.Email, w: me.Written, to: list[str], cc: list[str], what: str,
           attach: list[Path] | tuple[Path, ...] = ()) -> tuple[outlook.AskOpened, list[str]]:
    """The draft filled into Outlook's new email (``outlook.ask_t_mail``), its words with their formatting when they have
    any (decision 1500), and what's to say about them: nothing when they went in as they're drafted. Words Outlook won't
    take go on the clipboard, formatted and plain. Raises ``OutlookError`` as ``ask_t_mail`` does."""
    ctx = browse.ctx
    formatted = me.is_formatted(email, w)
    plain = mail_words.plain(w.words) if formatted else w.words
    html = mail_words.outlook_html(w.words) if formatted else ""
    asked = outlook.ask_t_mail(ctx.now(), to, w.subject.strip(), plain, what=what, cc=cc, attach=attach, html=html,
                               page=outlook.words_page(ctx.fs, ctx.data_root))
    if not asked.words:
        clip.put(mail_words.clip(w.words) if formatted else mail_words.clip_plain(plain), plain)
        return asked, [PASTE_WORDS]
    return asked, [PLAIN_WORDS] if formatted and not asked.formatted else []


def _people(browse: BrowseWindow, placeholder: str, ids: list[str] | tuple[str, ...]) -> ChipPicker:
    """A People picker (To or Cc): chips for People only, never someone new."""
    m, mine = browse.model(), browse.ctx.settings.me
    picker = ChipPicker(lambda text, picked: people_options(browse.model(), mine, text, picked), placeholder)
    picker.set_chips([Chip(p, m.person_name(p)) for p in ids if p in m.people])
    return picker


# ---- Pack out's ask, on the guide's step 7 (JE2, PO9) ----
class AskForm(QWidget):
    """Pack out's ask: To, Cc and the five parameters (see the module's notes). ``grew`` says its height changed (a chip
    added or taken off, the suggestions shown or hidden), so the guide fits itself again."""

    grew = Signal()

    def __init__(self, browse: BrowseWindow, part: me.Part) -> None:
        super().__init__(objectName="mgPicks")  # transparent on the card, as Prepare's picks are
        self.browse = browse
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.to = _people(browse, "Add someone in People…", part.to)
        self.cc = _people(browse, "Add someone in People…", part.cc)
        for picker in (self.to, self.cc):
            picker.changed.connect(self.grew.emit)
            picker.list.installEventFilter(self)
        self.combos: dict[str, QComboBox] = {}
        rows: list[tuple[str, QWidget]] = [("To", self.to), ("Cc", self.cc)]
        for key, values in me.PARAMETERS.items():
            combo = QComboBox()
            for value in values:
                combo.addItem(me.CHOICE_WORDS[(key, value)], value)
            combo.setCurrentIndex(max(0, combo.findData(part.parameters.get(key, me.DEFAULTS[key]))))
            combo.setToolTip(me.SAID[(key, me.DEFAULTS[key])].capitalize() + " is what's asked unless you change it"
                             if key == "labels" else "")
            self.combos[key] = combo
            rows.append((me.ROW_NAMES[key], combo))
        for i, (name, widget) in enumerate(rows):
            grid.addWidget(_label(name, "prepKey", wrap=False), i, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(widget, i, 1)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self.grew.emit()
        return False

    def part(self) -> me.Part:
        """The summary's part as picked."""
        return me.Part(me.SUMMARY, self.to.values(), self.cc.values(),
                       {key: str(combo.currentData()) for key, combo in self.combos.items()})

    def parts(self) -> list[me.Part]:
        """The ask's parts, in order (PO1): the summary's alone in this release."""
        return [self.part()]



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
                                    "there; DocRepo never sends it (Ctrl+Enter)")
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
        what = "Request" if task else "Meeting email"
        self.setWindowTitle(f"{what} · {t.title if t is not None else task or meeting_id} · DocRepo")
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
        For a request (release 5.300), the pass's (``request_pass.read``), as one email."""
        ctx = self.browse.ctx
        try:
            if self.task:
                ps = rp.read(self.browse.conn, ctx.data_root, ctx.settings, self.browse.model(), self.meeting)
                req = next((r for r in ps.requests if r.task == self.task and r.round is not None), None)
                self.req = req
                out = rp.as_pack_out(req, ps.ask) if req is not None else me.PackOut(
                    problem=f"No request for {self.task} is asked for now. Process with Copilot says what to do.")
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
        self.body_lay.addWidget(_label("Nothing is sent from here: Open in Outlook fills a new email with the files ticked, "
                                       "then Log progress opens on it.", "mgNote"))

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
        po, emails = self.po, self.emails()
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
        b, ctx = self.browse, self.browse.ctx
        m = b.model()

        def addresses(ids: tuple[str, ...]) -> list[str]:
            return [m.people[x].email.strip() for x in ids if x in m.people and (m.people[x].email or "").strip()]

        missing = [m.person_name(x) for x in (*w.to, *w.cc) if x in m.people and not (m.people[x].email or "").strip()]
        to, cc = addresses(w.to), addresses(w.cc)
        try:
            asked, said_words = filled(b, emails[self.index], w, to, cc, me.WHAT)
        except outlook.OutlookError as e:
            self.say(f"{me.WHAT}: {e}", True)
            return
        said: list[tuple[str, bool]] = []
        t_mails._kept(b, lambda words, error: said.append((words, error)), self.meeting, "new", asked.opened)
        problems: list[str] = []
        email = emails[self.index]
        asked_digest = po.ask.digest if po.ask is not None else po.report.asked
        me.kept_opened(b.conn, ctx.data_root, ctx.fs, self.meeting, asked_digest, po.digest, self.index, email.kind,
                       me.written_of(email), w, ctx.now(), problems)
        lines = [words for words, _ in said]
        trouble = any(error for _, error in said) or bool(problems)
        if missing:
            lines.append(f"{me.listed(missing)} {'has' if len(missing) == 1 else 'have'} no email address in People, "
                         "so add them in Outlook.")
            trouble = True
        if to and not asked.to_filled:
            lines.append("Outlook didn't take To, so fill it in there.")
            trouble = True
        if cc and not asked.cc_filled:
            lines.append("Outlook didn't take Cc, so fill it in there.")
            trouble = True
        lines += [*said_words, *problems]
        trouble = trouble or bool(said_words)
        self.load(self.meeting, self.task)  # read again: it's opened now, so the next email not opened is shown
        self.say(" ".join(lines), trouble)
        changed(b)  # the guide reads again: step 7 done once every email is opened

    def _open_request(self, w: me.Written) -> None:
        """Open in Outlook on a request (RQ5, RQ6): a new email filled as the summary's is, with the files ticked attached
        (decision 1469); kept as a T-mail of kind ``new`` on the follow-up task, untagged when Outlook won't take its index
        and known by its draft; kept in ``Imports``; then the window closes and Log progress opens on it, its line and
        state ready (``ctx.log_request``), where Enter may send it (decision 1468). Nothing here sends it."""
        b, ctx = self.browse, self.browse.ctx
        m = b.model()
        req, po = self.req, self.po
        assert req is not None and po is not None and po.report is not None and req.round is not None
        ticked, line, state = self.request_values()
        paths = [Path(self.offered[d].path) for d in ticked if d in self.offered]
        names = {p: m.person_name(p) for p in (*w.to, *w.cc) if p in m.people}

        def addresses(ids: tuple[str, ...]) -> list[str]:
            return [m.people[x].email.strip() for x in ids if x in m.people and (m.people[x].email or "").strip()]

        missing = [names[x] for x in (*w.to, *w.cc) if x in m.people and not (m.people[x].email or "").strip()]
        to, cc = addresses(w.to), addresses(w.cc)
        try:
            asked, said_words = filled(b, po.report.emails[0], w, to, cc, rp.WHAT, paths)
        except outlook.OutlookError as e:
            self.say(f"{rp.WHAT}: {e}", True)
            return
        opened = asked.opened
        kept = conversations.record_t_mail(b.conn, req.task, "new", t_mails._stamp(b), opened.index, untagged=True)
        by_draft = kept is not None and not conversations.key(opened.index) and bool(opened.entry_id)
        if by_draft:  # Outlook's guard refused the index (release 5.141): known by its draft when it's sent
            sent_watch.keep_draft(b.conn, kept, opened.entry_id, opened.store_id)
        if kept is not None and (by_draft or conversations.key(opened.index)):
            ctx.t_mail_opened()  # Sent Items is watched for it (release 5.123)
        problems: list[str] = []
        email = req.email()
        assert email is not None
        rp.kept_opened(b.conn, ctx.data_root, ctx.fs, self.meeting, req.task, req.round.digest, po.digest,
                       me.written_of(email), w, {"attached": list(asked.attached), "not_attached": list(asked.not_attached),
                                                 "files": ticked, "line": line, "state": state}, kept, ctx.now(), problems,
                       opened.index, opened.entry_id, opened.store_id)  # kept for good: the hotkey never sends it
        lines = [f"Opened the request on {req.task} in Outlook."]
        trouble = bool(problems)
        if asked.attached:
            lines.append(f"{me._n(len(asked.attached), 'file')} attached.")
        if asked.not_attached:
            lines.append(f"Outlook didn't attach {me.listed(list(asked.not_attached))}: attach them there.")
            trouble = True
        if missing:
            lines.append(f"{me.listed(missing)} {'has' if len(missing) == 1 else 'have'} no email address in People, "
                         "so add them in Outlook.")
            trouble = True
        if to and not asked.to_filled:
            lines.append("Outlook didn't take To, so fill it in there.")
            trouble = True
        if cc and not asked.cc_filled:
            lines.append("Outlook didn't take Cc, so fill it in there.")
            trouble = True
        lines += [*said_words, *problems]
        trouble = trouble or bool(said_words)
        to_line = "; ".join(f"{names[x]} <{m.people[x].email.strip()}>" if (m.people[x].email or "").strip() else names[x]
                            for x in w.to if x in m.people)
        # The email as Outlook holds it, read back for its recipients: Log progress shows them, and sends only while they're
        # exactly People's addresses for To and Cc (RQ8 (a), after a separate review of 5.300).
        copy = outlook.read_draft(asked.item, outlook.copy_path(ctx.fs, ctx.data_root)) if asked.item is not None else None
        draft = outlook.FrontDraft(asked.item, False, w.subject.strip(), opened.index, opened.entry_id, opened.store_id, copy)
        to_set, to_all = rp.addresses(m, w.to)
        cc_set, cc_all = rp.addresses(m, w.cc)
        request = rp.LogRequest(draft, req.task, line, rp.STATES.get(state, rp.STATES[rp.ASKS]), kept, list(w.to), to_line,
                                w.subject.strip(), to_set, cc_set, bool(to) and asked.to_filled and (not cc or asked.cc_filled),
                                to_all and cc_all)
        b.last_request = request  # the pass's Log progress… finds it again after an Esc there (PO3)
        self.close()
        self.request_kept.pop(po.digest, None)
        changed(b)  # the guide reads again: "Request 2 of 5: log it"
        guide = _guide(b)
        if guide is not None and guide.isVisible():
            guide.say(" ".join(lines), trouble)
        else:
            self.said_words = (" ".join(lines), trouble)
        if asked.item is not None:
            ctx.log_request(request)

    def _changed_since(self, po: me.PackOut) -> str | None:
        """Why the draft can't be opened as read: the ask gone (the settle undone), the proposals settled again, asked
        again, or a new draft; None when it's all as it was read."""
        was = self.req
        now = self._read()
        if now is None:
            return "The draft couldn't be read again, so it wasn't opened."
        if self.task:  # a request: its run and its draft as read (release 5.300)
            req = self.req
            if req is None or now.ask is None or po.ask is None or now.ask.settled != po.ask.settled:
                return "What you asked for is gone: the settle was undone, or the pack was made again."
            if was is not None and req.round is not None and was.round is not None and req.round.digest != was.round.digest:
                return "You asked again since this request was read, so it may not be what you asked for now."
            if now.digest != po.digest:
                return "meeting-email wrote the request again since it was read."
            if req.report is None or not req.report.usable():
                return "The request can't be used now: its task may be closed since."
            return None
        if now.ask is None or po.ask is None:
            return "What you asked for is gone: the settle was undone, or the pack was made again."
        if now.settled != po.settled:
            return "The proposals were settled again since this draft was read."
        if now.ask.digest != po.ask.digest:
            return "You asked again since this draft was read, so it may not be what you asked for now."
        if now.digest != po.digest:
            return "meeting-email wrote the draft again since it was read."
        return None

    def reload(self) -> None:
        """Read the draft again: the window on it as it is now, the refusal gone."""
        if self.meeting:
            self.load(self.meeting, self.task)

    def set_aside(self) -> None:
        """Set aside (JE5): this draft isn't offered again; a new file from meeting-email is. The guide reads again."""
        po = self.po
        if po is None or po.ask is None or not po.digest:
            return
        self._keep_edits()
        if self.task and self.req is not None:  # a request (release 5.300): the pass goes on to the next
            rp.set_aside(self.browse.conn, self.meeting, self.task, self.req.round.digest if self.req.round else "",
                         po.digest, self.browse.ctx.now())
            changed(self.browse)
            self.close()
            return
        me.set_aside(self.browse.conn, self.meeting, po.ask.digest, po.digest, self.browse.ctx.now())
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


def _guide(browse: BrowseWindow):
    from docrepo.ui.meeting_guide import guide_of

    return guide_of(browse)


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
