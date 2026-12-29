"""The Agent action window (release 5.318; the design workspace's ``docs/mods/agent-action-plan.md``, decisions 1549 to
1562): one piece of work the owner asks Copilot for on one task. What it asks, checks and keeps is
``docrepo/task_action.py``'s; this module draws it and reads its own fields.

- **Where it's offered** (decision 1550): **Agent action…** on a tile's menu, a task page's More and a work window's More
  (``add_menu``), the work window's bar and the palette (``for_task``), and **G** wherever M opens Discussion or meeting….
  Not on a discarded task nor a collection. With a draft the owner hasn't used, the menu's line says so.
- **The window** (decision 1552): a window for one task, not modal, one a task: asked for again, it comes to the front.
  Top to bottom: the task and its project; **Make** (an email, a document, an answer in the chat); **To**, one person from
  People; **What you want**, the owner's own prompt; **What Copilot may read** (decision 1553); **Ask Copilot**, then the
  command to copy and Open in VS Code; where it stands, in words; and the draft once it's ready, with **Open in Outlook**
  or **Save to the task**, and **Ask again**. Each choice is kept as it's made, so a restart keeps it.
- **Noticing a draft:** while the window is on the screen it looks at Copilot's folder every two seconds, by the answer
  file's time and size alone, and reads it once two looks agree. F5 reads now.
- **Open in Outlook** (decision 1558) reads the file and the ask again first, and opens nothing when either changed.
  Then a new email as ``ui/meeting_open.py`` fills one: To the person picked, by People's address, the subject, and the
  words with their formatting; kept as a T-mail of kind ``new`` on the task. No attachment, no Cc, and nothing is sent:
  this adds no way for Enter to send, and Log progress's Enter never sends this email. The draft's line is shown with Copy, for Log progress.
- **Save to the task** (decision 1559): a Word file in the task's ``Files``.

A draft's words are an LLM's, and a file's or an email's name someone's: data, shown as plain text or ``mail_words``' few
marks. A stopped draft's words are never shown.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLayout, QMenu, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from docrepo import agent_files, conversations, opener, outlook, run_document, sent_watch, usage_count
from docrepo import meeting_email as me
from docrepo import request_pass as rp
from docrepo import task_action as ta
from docrepo.meeting_pack import PackError
from docrepo.safe_fs import WriteRefused
from docrepo.ui import icons, meeting_open, t_mails, tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.meeting_email import WordsView, _people
from docrepo.ui.run_card import Pick, Prompt, Tick, label, link
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title
from docrepo.ui.widgets import Chip

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: Shows a window in front. Tests replace it, so no window is shown and they can work it.
SHOW: Callable[[ActionWindow], None] | None = None
#: What starts the agents' workspace (``opener.start_workspace``'s starter). Tests replace it, so nothing is started.
STARTER: Callable[[str], None] | None = None
#: How often Copilot's folder is looked at while a window is on the screen, as Process with Copilot looks.
TICK_MS = 2000
#: How many of a task's files or conversations are listed to tick before Show more.
FIRST = 6
#: The draft's words: as tall as they are, between these, so a short draft isn't a box to scroll inside a window to scroll.
WORDS_HEIGHT = (96, 520)

ASK, ASK_AGAIN = "Ask Copilot", "Ask again"
ASK_TIP = "Write what to make into the task's run file, and copy the command for VS Code (Ctrl+Enter)"
SEND_LEAD = "In VS Code, in a new chat, send this:"
ITSELF = "This window changes by itself when the draft arrives."
PASTE = "In VS Code, paste it into a new chat and press Enter."
MISSING = "start DocRepo again, which writes it"
SEARCH_IT, ONLY_TICKED = "Let Copilot search this task", "Only what I tick"
SEARCHES = ("Copilot reads this task's own folder: its page and notes, and, by their links, the cards and text of its files and "
            "its emails. Nothing else.")
PROJECT_TOO, PROJECT_TICK, PAGE_TICK = "and its project's page", "Its project's page", "This task's page"
NOTHING_THERE = "It has no project, files or emails to tick."
CANT_ENFORCE = "DocRepo can't enforce what Copilot reads: these are instructions. It checks what comes back."
STATE_INK = {ta.WAITING: "mgLine", ta.READY: "mwGood", ta.STOPPED: "meWarn", ta.OPENED: "mwGood", ta.SAVED: "mwGood"}


def windows(browse: BrowseWindow) -> dict[str, ActionWindow]:
    """The open Agent action windows, by task: kept on the browse window, one a task (decision 1552)."""
    held = getattr(browse, "agent_actions", None)
    if held is None:
        held = browse.agent_actions = {}
    return held


class ActionWindow(QWidget):
    """A task's Agent action: see the module's notes."""

    def __init__(self, browse: BrowseWindow, task_id: str) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse, self.task = browse, task_id
        self.setObjectName("browse")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setStyleSheet(style_sheet())
        dress(self, "copilot", ta.NAME)
        self.resize(tokens.SIZE["report_width"], tokens.SIZE["report_height"])
        self.setMinimumWidth(tokens.SIZE["report_min_width"])
        #: The action as the window has it, where it stands as read last, and what was drawn from it.
        self.action = ta.load(browse.conn, browse.model(), browse.ctx.settings.me, task_id)
        self.standing: ta.Standing = ta.Standing(self.action)
        self._drawn: tuple | None = None
        self._last: tuple | None = None
        self._lower_key: tuple | None = None
        self._reads_key: tuple | None = None
        self._head_key: tuple | None = None
        #: How many files and conversations are listed to tick, and the ticks by their keys.
        self.shown = {"files": FIRST, "emails": FIRST}
        self.ticks: dict[str, Tick] = {}
        #: The lower part's widgets, for the keys and the tests: None while they aren't drawn.
        self.command = ""
        self.copy_button: QPushButton | None = None
        self.code_button: QPushButton | None = None
        self.go: QPushButton | None = None
        self.again: QPushButton | None = None
        self.words: WordsView | None = None
        self.line_copy: QPushButton | None = None
        self.state_label: QLabel | None = None
        self.said_words: tuple[str, bool] | None = None
        self._build()
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.reread()

    # ---- its parts ----
    def _build(self) -> None:
        s = tokens.SPACE
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_head())
        self.scroll = QScrollArea(objectName="mgScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(objectName="mgBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(s["xxl"], s["xl"], s["xxl"], s["xl"])
        self.body.setSpacing(s["l"])
        self._build_form()
        self.lower = QWidget()
        self.lower_lay = QVBoxLayout(self.lower)
        self.lower_lay.setContentsMargins(0, 0, 0, 0)
        self.lower_lay.setSpacing(s["m"])
        self.body.addWidget(self.lower)
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        lay.addWidget(self.scroll, 1)
        lay.addWidget(self._build_foot())

    def _build_head(self) -> QWidget:
        head = QFrame(objectName="reportHead")
        v = QVBoxLayout(head)
        s = tokens.SPACE
        v.setContentsMargins(s["xxl"], s["xl"], s["xxl"], s["l"])
        v.setSpacing(s["xs"])
        self.title_label = label("", "reportTitle")
        self.under_label = label("", "mgNote")
        v.addWidget(self.title_label)
        v.addWidget(self.under_label)
        return head

    def _field(self, name: str, w: QWidget | QLayout) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        v.addWidget(label(name, "mwField", wrap=False))
        if isinstance(w, QWidget):
            v.addWidget(w)
        else:
            v.addLayout(w)
        self.body.addWidget(box)
        return box

    def _build_form(self) -> None:
        a = self.action
        self.kind = Pick(tuple((k, ta.KIND_NAMES[k]) for k in ta.KINDS), a.kind, lambda k: self.change(kind=k))
        self._field("Make", self.kind)
        to = QVBoxLayout()
        to.setSpacing(4)
        self.to = _people(self.browse, "Pick someone from People…", [a.to] if a.to else [])
        self.to.setAccessibleName("To")
        self.to.changed.connect(self._to_changed)
        self.to_note = label("", "meWarn")
        to.addWidget(self.to)
        to.addWidget(self.to_note)
        self.to_box = self._field("To", to)
        self.prompt = Prompt(a.prompt, lambda text: self.change(prompt=text), lambda: None)
        self.prompt.setAccessibleName("What you want")
        self._field("What you want", self.prompt)
        reads = QVBoxLayout()
        reads.setSpacing(6)
        self.reads = Pick(((ta.SEARCH, SEARCH_IT), (ta.TICKS, ONLY_TICKED)), a.reads, lambda k: self.change(reads=k))
        reads.addWidget(self.reads)
        self.reads_box = QWidget()
        self.reads_lay = QVBoxLayout(self.reads_box)
        self.reads_lay.setContentsMargins(0, 0, 0, 0)
        self.reads_lay.setSpacing(4)
        reads.addWidget(self.reads_box)
        self._field("What Copilot may read", reads)
        self.needs = label("", "meWarn")
        self.body.addWidget(self.needs)
        row = QHBoxLayout()
        row.setSpacing(tokens.SPACE["xl"])
        self.ask_button = QPushButton(ASK, objectName="primary")
        self.ask_button.setToolTip(ASK_TIP)
        self.ask_button.clicked.connect(lambda _=False: self.ask())
        row.addWidget(self.ask_button)
        row.addWidget(label("Ctrl+Enter", "mgNote", wrap=False))
        row.addStretch(1)
        self.body.addLayout(row)
        self.shared = label(ta.SHARED_FILE, "mgNote")
        self.body.addWidget(self.shared)

    def _build_foot(self) -> QWidget:
        foot = QFrame(objectName="reportFoot")
        row = QHBoxLayout(foot)
        s = tokens.SPACE
        row.setContentsMargins(s["xxl"], s["l"], s["xxl"], s["l"])
        row.setSpacing(s["m"] + s["xs"])
        self.said = QLabel(objectName="reportSaid")
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        self.said.setWordWrap(True)
        row.addWidget(self.said, 1)
        self.close_button = QPushButton("Close")
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(lambda _=False: self.close())
        row.addWidget(self.close_button)
        return foot

    # ---- reading ----
    def model(self):
        return self.browse.model()

    def _stamps(self) -> tuple:
        ctx = self.browse.ctx
        try:
            return ta.stamps(self.browse.conn, ctx.data_root, ctx.settings.copilot_folder, self.task)
        except Exception:  # noqa: BLE001 - a stamp, never an exception in a Qt slot: the next read says what's wrong
            return ()

    def _read(self) -> ta.Standing:
        ctx = self.browse.ctx
        return ta.read(self.browse.conn, ctx.data_root, ctx.settings, self.model(), self.task, self.action)

    def reread(self) -> bool:
        """The action as it stands now, drawn; False, said, when that can't be read."""
        self.prompt.commit()
        self._drawn = self._last = self._stamps()
        try:
            self.standing = self._read()
        except Exception:  # noqa: BLE001 - what's shown stays, and the window says so
            log.exception("agent action: %s couldn't be read", self.task)
            self._drawn = None
            self.say("It couldn't be read, so what's shown may be old. DocRepo's log says why.", error=True)
            return False
        self.draw()
        return True

    def tick(self) -> None:
        """A file's stamp that changed waits a tick; two alike that differ from what's drawn are read."""
        now = self._stamps()
        if now != self._last:
            self._last = now
        elif now != self._drawn:
            self.reread()

    def check_now(self) -> None:
        """On coming back to the window."""
        if self._stamps() != self._drawn:
            self.reread()

    # ---- drawing ----
    def draw(self) -> None:
        m, a, s = self.model(), self.action, self.standing
        t = m.tasks.get(self.task)
        project = ta.project_of(m, self.task) if t is not None else None
        head = (t.title if t is not None else "", project and m.tasks[project].title)
        if head != self._head_key:
            self._head_key = head
            title = " ".join(head[0].split()) or self.task
            self.title_label.setText(title)
            self.under_label.setText(f"{self.task} · in {' '.join(head[1].split())}" if head[1] else self.task)
            self.setWindowTitle(window_title("copilot", ta.NAME, title))
        for key, b in self.kind.buttons.items():
            b.setChecked(key == a.kind)
        for key, b in self.reads.buttons.items():
            b.setChecked(key == a.reads)
        self.to_box.setVisible(a.kind == ta.EMAIL)
        if self.to.values() != ([a.to] if a.to else []):
            self.to.set_chips([Chip(a.to, m.person_name(a.to))] if a.to in m.people else [])
        person = m.people.get(a.to) if a.kind == ta.EMAIL else None
        no_address = person is not None and not (person.email or "").strip()
        self.to_note.setText(ta.NO_ADDRESS.format(name=person.name) if no_address and person is not None else "")
        self.to_note.setVisible(no_address)
        self.prompt.fill(a.prompt)
        self._draw_reads()
        self.needs.setText(s.needs)
        self.needs.setVisible(bool(s.needs))
        self.ask_button.setEnabled(not s.needs)
        shared = ta.shared_words(self.browse.conn, self.task) if a.kind != ta.ANSWER else ""
        self.shared.setText(shared or ta.SHARED_FILE)
        self.shared.setVisible(bool(shared))
        self._draw_lower()

    def _clear(self, lay: QLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear(item.layout())

    def _tick(self, key: str, words: str, on: bool, changed: Callable[[bool], object], tip: str = "") -> Tick:
        t = Tick(words, tip)
        t.setChecked(on)
        t.toggled.connect(changed)
        self.ticks[key] = t
        self.reads_lay.addWidget(t)
        return t

    def _ticked(self, key: str, yes: bool) -> None:
        now = self.action.ticked
        self.change(ticked=[*(k for k in now if k != key), key] if yes else [k for k in now if k != key])

    def _draw_reads(self) -> None:
        """What Copilot may read (decision 1553): searching, with its project's page; or the ticks."""
        m, a = self.model(), self.action
        project = ta.project_of(m, self.task) if self.task in m.tasks else None
        things = ta.things(m, self.browse.ctx.data_root, self.task) if a.reads == ta.TICKS and self.task in m.tasks else None
        listed = ([x.key for x in things.files], [x.key for x in things.emails]) if things is not None else ()
        key = (a.reads, project, listed, tuple(self.shown.values()))
        if key == self._reads_key:
            on = set(a.ticked)
            for k, t in self.ticks.items():  # the same ticks: only what's on
                want = a.project if k == "search-project" else k in on
                if t.box.isEnabled() and t.isChecked() != want:
                    t.box.blockSignals(True)
                    t.setChecked(want)
                    t.box.blockSignals(False)
            return
        self._reads_key = key
        self._clear(self.reads_lay)
        self.ticks = {}
        lay = self.reads_lay
        if a.reads == ta.SEARCH:
            lay.addWidget(label(SEARCHES, "mgNote"))
            if project is not None:
                self._tick("search-project", f"{PROJECT_TOO}: {' '.join(m.tasks[project].title.split())}", a.project,
                           lambda x: self.change(project=x))
            lay.addWidget(label(CANT_ENFORCE, "mgNote"))
            return
        assert things is not None
        on = set(a.ticked)
        own = self._tick("page", PAGE_TICK, True, lambda _x: None, "Always: it's what the task is")
        own.box.setEnabled(False)
        if project is not None:
            self._tick(ta.PROJECT, f"{PROJECT_TICK}: {' '.join(m.tasks[project].title.split())}", ta.PROJECT in on,
                       lambda x: self._ticked(ta.PROJECT, x))
        for name, what, found in (("files", "Its files", things.files), ("emails", "Its email conversations", things.emails)):
            if not found:
                continue
            lay.addSpacing(4)
            lay.addWidget(label(what, "mwField", wrap=False))
            last = max((i for i, x in enumerate(found) if x.key in on), default=-1)
            upto = max(self.shown[name], last + 1)
            for x in found[:upto]:
                self._tick(x.key, " · ".join(w for w in (" ".join(x.name.split()), x.about) if w), x.key in on,
                           lambda y, k=x.key: self._ticked(k, y))
            if len(found) > upto:
                row = QHBoxLayout()
                row.addWidget(link(f"Show more ({len(found) - upto:,})", lambda n=name, at=upto: self._show_more(n, at)))
                row.addStretch(1)
                lay.addLayout(row)
        if project is None and not things.files and not things.emails:
            lay.addWidget(label(NOTHING_THERE, "mgNote"))
        lay.addWidget(label(CANT_ENFORCE, "mgNote"))

    def _show_more(self, name: str, at: int) -> None:
        self.shown[name] = at + FIRST
        self._draw_reads()

    def _draw_lower(self) -> None:
        """Where it stands, the command, and the draft: drawn again only when one of them changed."""
        s = self.standing
        run = s.action.run or {}
        key = (s.state, s.digest, s.note, run.get("digest"), tuple(s.report.problems) if s.report is not None else ())
        if key == self._lower_key:
            return
        self._lower_key = key
        had_focus = self.lower.isAncestorOf(QApplication.focusWidget()) if QApplication.focusWidget() is not None else False
        self._clear(self.lower_lay)
        self.copy_button = self.code_button = self.go = self.again = self.line_copy = None
        self.words = self.state_label = None
        self.command = ""
        v = self.lower_lay
        line = QFrame(objectName="divider")
        line.setFrameShape(QFrame.Shape.HLine)
        v.addWidget(line)
        self.state_label = label(self._state_words(s), STATE_INK.get(s.state, "mgLine"))
        self.state_label.setAccessibleName("Where it stands")
        v.addWidget(self.state_label)
        if s.state == ta.NOT_ASKED:
            return
        if s.note:
            v.addWidget(label(s.note, "meWarn"))
        if s.state == ta.STOPPED:
            self._stopped(v, s)
            QTimer.singleShot(0, self._to_draft)
        if s.state in (ta.WAITING, ta.STOPPED, ta.ANSWERED):
            v.addWidget(label(SEND_LEAD, "mgLine"))
            self._command_box(v)
            if s.state == ta.WAITING:
                v.addWidget(label(ITSELF, "mgNote"))
            return
        self._draft(v, s)
        if (had_focus or s.state == ta.READY) and self.go is not None and not self.prompt.hasFocus():
            self.go.setFocus()
        QTimer.singleShot(0, self._to_draft)  # the draft in view, not under the fold of what was asked

    def _state_words(self, s: ta.Standing) -> str:
        words = ta.STATE_WORDS[s.state]
        done = s.action.done or {}
        when = str(done.get("at") or "")
        at = f" on {when[:10]} at {when[11:16]}" if when else ""
        if s.state == ta.OPENED:
            return f"{words}{at}. Send it there; nothing is sent from here."
        if s.state == ta.SAVED:
            d = self.model().documents.get(str(done.get("document") or ""))
            return f"{words}{at}, as {d.name}." if d is not None else f"{words}{at}."
        return words

    def _command_box(self, v: QVBoxLayout) -> None:
        self.command = ta.command(self.task)
        row = QHBoxLayout()
        row.setSpacing(8)
        box = QFrame(objectName="mgCommand")
        box.setFixedHeight(tokens.FIELD)
        inside = QHBoxLayout(box)
        inside.setContentsMargins(10, 0, 10, 0)
        said = label(self.command, "mgCommandText", wrap=False)
        said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inside.addWidget(said)
        row.addWidget(box, 1)
        self.copy_button = copy = QPushButton("Copy", objectName="primary")
        copy.setIcon(icons.icon("copy", tokens.colour("on_accent")))
        copy.setToolTip("Copy the command, to paste into a new chat in VS Code")
        copy.clicked.connect(lambda _=False: self.copy(self.command))
        row.addWidget(copy)
        self.code_button = code = QPushButton(icons.icon("open"), "Open in VS Code")
        code.setToolTip(f"Open {agent_files.WORKSPACE_FILE}, which VS Code opens with the agents")
        code.clicked.connect(lambda _=False: self.open_in_code())
        row.addWidget(code)
        v.addLayout(row)
        v.addWidget(label(ta.fallback_words(self.task), "mgNote"))

    def _stopped(self, v: QVBoxLayout, s: ta.Standing) -> None:
        assert s.report is not None
        box = QFrame(objectName="mgCaution")
        inside = QVBoxLayout(box)
        inside.setContentsMargins(12, 10, 12, 10)
        inside.setSpacing(4)
        inside.addWidget(label("This draft can't be used, so none of its words are shown", "mgCautionHead"))
        for code in s.report.problems:
            inside.addWidget(label(ta.code_words(code), "mgLine"))
        inside.addWidget(label(" · ".join(s.report.problems), "mgCode"))
        v.addWidget(box)

    def _listed(self, v: QVBoxLayout, name: str, lines: list[str], none: str) -> None:
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(name, "mwField", wrap=False))
        for x in lines or [none]:
            box.addWidget(label(f"· {x}" if lines else x, "mgNote"))
        v.addLayout(box)

    def _draft(self, v: QVBoxLayout, s: ta.Standing) -> None:
        """The draft in, or what became of it, with its words while its file is there (decision 1552)."""
        d, m = s.draft, self.model()
        if d is None:  # used, and its file gone since
            v.addWidget(label("Its file isn't in Copilot's folder any more, so the draft isn't shown.", "mgNote"))
            self._buttons(v, None)
            return
        for code in s.report.warnings if s.report is not None else ():
            v.addWidget(label(ta.code_words(code), "meWarn"))
        if d.kind == ta.EMAIL:
            v.addWidget(label(f"To {m.person_name(d.to) if d.to in m.people else 'no one'}", "mwField", wrap=False))
        v.addWidget(label(d.subject, "mwDraftTitle"))
        self.words = WordsView(d.words, True)
        self.words.setAccessibleName("The draft's words")
        v.addWidget(self.words)
        self._fit_words()
        QTimer.singleShot(0, self._fit_words)  # again once it's laid out, at the width it has
        self._listed(v, "What it says it used (never sent)", d.sources, "It names nothing.")
        self._listed(v, "Gaps it left", d.gaps, "None.")
        if d.kind == ta.EMAIL and d.line:
            row = QHBoxLayout()
            row.setSpacing(8)
            said = label(d.line, "mgLine")
            said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.addWidget(said, 1)
            self.line_copy = QPushButton("Copy")
            self.line_copy.setIcon(icons.icon("copy"))
            self.line_copy.setToolTip("Copy the line, for Log progress once you've sent the email")
            self.line_copy.clicked.connect(lambda _=False, line=d.line: self.copy_line(line))
            row.addWidget(self.line_copy)
            holder = QVBoxLayout()
            holder.setSpacing(2)
            holder.addWidget(label("A line to log once it's sent", "mwField", wrap=False))
            holder.addLayout(row)
            v.addLayout(holder)
        self._buttons(v, d if s.state == ta.READY else None)

    def _to_draft(self) -> None:
        """Scrolled so where it stands is the first line in view, with the draft under it."""
        self._fit_words()
        self.body.activate()
        bar = self.scroll.verticalScrollBar()
        bar.setValue(min(bar.maximum(), self.lower.y()))

    def _fit_words(self) -> None:
        """The draft's words as tall as they are at this width, within ``WORDS_HEIGHT``."""
        box = self.words
        if box is None:
            return
        low, high = WORDS_HEIGHT
        doc = box.document()
        wide = box.viewport().width() if box.viewport().width() > 0 else self.width() - 2 * tokens.SPACE["xxl"]
        doc.setTextWidth(wide)
        tall = max(low, min(high, int(doc.size().height()) + 2 * box.frameWidth() + tokens.SPACE["l"]))
        if tall != box.minimumHeight() or tall != box.maximumHeight():
            box.setFixedHeight(tall)

    def _buttons(self, v: QVBoxLayout, ready: ta.Draft | None) -> None:
        row = QHBoxLayout()
        row.setSpacing(tokens.SPACE["xl"])
        if ready is not None and ready.kind == ta.EMAIL:
            self.go = QPushButton("Open in Outlook", objectName="primary")
            self.go.setToolTip("A new email there, filled in, for you to change and send. Nothing is sent from here")
            self.go.clicked.connect(lambda _=False: self.open_in_outlook())
        elif ready is not None:
            self.go = QPushButton("Save to the task", objectName="primary")
            self.go.setToolTip("A Word document in the task's files, for you to edit there")
            self.go.clicked.connect(lambda _=False: self.save())
        if self.go is not None:
            row.addWidget(self.go)
        self.again = QPushButton(ASK_AGAIN)
        self.again.setToolTip("Ask with what's above as it is now: the draft is written again, in place of this one (Ctrl+Enter)")
        self.again.clicked.connect(lambda _=False: self.ask())
        row.addWidget(self.again)
        row.addStretch(1)
        v.addLayout(row)

    # ---- what the owner does ----
    def say(self, words: str, error: bool = False) -> None:
        self.said_words = (words, error)
        self.said.setText(words)
        self.said.setProperty("error", error)
        self.said.style().unpolish(self.said)
        self.said.style().polish(self.said)

    def _to_changed(self) -> None:
        """One person (decision 1551): picking another takes the first one's place."""
        chips = self.to.chips()
        if len(chips) > 1:
            self.to.set_chips(chips[-1:])
        self.change(to=chips[-1].value if chips else "")

    def change(self, **to: Any) -> None:
        """A choice made: kept at once (decision 1552), and the window drawn from it."""
        m = self.model()
        if "prompt" not in to and self.prompt.toPlainText() != self.action.prompt:
            to["prompt"] = self.prompt.toPlainText()  # typed a moment ago: kept with the choice, never lost to it
        self.action = ta.changed(m, self.action, **to)
        try:
            self.browse.ctx.rolled_back(lambda: ta.save(self.browse.conn, self.action))
        except Exception:  # noqa: BLE001 - a choice that can't be kept is said, and the window goes on
            log.exception("agent action: %s couldn't be kept", self.task)
            self.say("That choice couldn't be kept. DocRepo's log says why.", error=True)
        self.standing = ta.Standing(self.action, self.standing.state, self.standing.report, self.standing.digest,
                                    self.standing.written, self.standing.note,
                                    ta.needs_of(m, self.browse.ctx.settings, self.action), self.standing.text)
        # Only the action as kept changed here: a draft that landed a moment ago is still to read (after a separate review).
        now = self._stamps()
        if self._drawn is not None:
            self._drawn = (*self._drawn[:-1], now[-1])
        self._last = now
        self.draw()

    def ask(self) -> None:
        """Ask Copilot (decisions 1554 and 1561): the run file written, and the command on the clipboard."""
        self.prompt.commit()
        ctx = self.browse.ctx
        asked: list[ta.Action] = []
        try:
            ctx.rolled_back(lambda: asked.append(ta.ask(self.browse.conn, ctx.data_root, ctx.fs, self.model(), ctx.settings,
                                                        self.action, ctx.now())))
        except (ta.ActionError, PackError) as e:
            self.reread()
            self.say(str(e), error=True)
            return
        except (OSError, WriteRefused) as e:
            self.reread()
            self.say(f"What to make couldn't be written for Copilot ({type(e).__name__}).", error=True)
            return
        self.action = asked[0]
        usage_count.step("agent.ask")  # release 5.322
        self.reread()
        command = ta.command(self.task)
        QGuiApplication.clipboard().setText(command)
        self.say(f"{command} is copied. {PASTE}")
        if self.copy_button is not None:
            self.copy_button.setFocus()

    def copy(self, command: str) -> None:
        usage_count.step("agent.copy")  # release 5.322
        QGuiApplication.clipboard().setText(command)
        self.say(f"{command} is copied. {PASTE}")

    def copy_line(self, line: str) -> None:
        usage_count.step("agent.copy")
        QGuiApplication.clipboard().setText(line)
        self.say("The line is copied, for Log progress.")

    def open_in_code(self) -> None:
        """Open in VS Code (decision 1561): the agents' workspace, on this click only."""
        problem = opener.start_workspace(self.browse.ctx.data_root, STARTER, MISSING)
        self.say(problem or "Opening VS Code.", error=bool(problem))

    def _checked(self) -> ta.Standing | None:
        """The draft and the ask read again just before the draft is used (decision 1558); None, said, when either
        changed, and nothing is opened or saved."""
        was = self.standing
        self.action = ta.load(self.browse.conn, self.model(), self.browse.ctx.settings.me, self.task)
        if not self.reread():
            return None
        why = ta.changed_since(was, self.standing)
        if why is None:
            return self.standing
        self.say(f"{why} It's shown as it is now.", error=True)
        return None

    def open_in_outlook(self) -> None:
        """Open in Outlook (decision 1558): a new email, filled in, kept as a T-mail of kind ``new`` on the task. Nothing is
        sent, here or by Log progress: the email is kept among the ones DocRepo opened with no one to send it to
        (``request_pass.remember_mail``), so Log progress's Enter logs it and brings it to the front, never sends it (after
        a separate review: an email Copilot wrote is sent by the owner's own Send, until the owner says otherwise)."""
        s = self._checked()
        d = s.draft if s is not None else None
        if s is None or d is None or d.kind != ta.EMAIL:
            return
        browse, ctx, m = self.browse, self.browse.ctx, self.model()
        if not ta.offered_on(m, self.task):  # discarded while its window was open
            self.say(f"There's no task {self.task} to open an email from.", error=True)
            return
        email = me.Email(ta.EMAIL, [d.to], [], d.subject, d.words, {}, True, formatted=True)
        w = me.written_of(email)
        to = meeting_open._addresses(m, w.to)
        try:
            asked, words = meeting_open.filled(browse, email, w, to, [], ta.WHAT)
        except outlook.OutlookError as e:
            self.say(f"{ta.WHAT}: {e}", error=True)
            return
        usage_count.step("agent.in_outlook")  # release 5.322
        opened = asked.opened
        kept = conversations.record_t_mail(browse.conn, self.task, "new", t_mails._stamp(browse), opened.index, untagged=True)
        rp.remember_mail(browse.conn, "", self.task, kept, opened.index, opened.entry_id, opened.store_id, w.subject)
        by_draft = kept is not None and not conversations.key(opened.index) and bool(opened.entry_id)
        if by_draft:  # Outlook's guard refused the index (release 5.141): known by its draft when it's sent
            sent_watch.keep_draft(browse.conn, kept, opened.entry_id, opened.store_id)
        if kept is not None and (by_draft or conversations.key(opened.index)):
            ctx.t_mail_opened()  # Sent Items is watched for it (release 5.123)
        problems: list[str] = []
        self.action = ta.mark_opened(browse.conn, ctx.fs, ctx.data_root, s.action, s.text, kept, ctx.now(), problems)
        out = meeting_open.OpenedEmail([f"Opened the email from {self.task} in Outlook. Nothing is sent from here."])
        meeting_open._said(out, m, w, to, [], asked, words, problems)
        self.reread()
        self.say(out.words, error=out.trouble)

    def save(self) -> None:
        """Save to the task (decision 1559): a Word document in its files."""
        s = self._checked()
        d = s.draft if s is not None else None
        if s is None or d is None or d.kind != ta.DOCUMENT:
            return
        ctx = self.browse.ctx
        try:
            out = ta.save_document(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, self.model(), s.action, d, s.text, ctx.now())
        except run_document.DocumentError as e:
            self.say(str(e), error=True)
            return
        usage_count.step("agent.save")  # release 5.322
        ctx.keep(out.model)
        self.action = ta.load(self.browse.conn, self.model(), ctx.settings.me, self.task)
        self.reread()
        from docrepo.ui import meeting_guide

        meeting_guide.changed(self.browse)  # the task's files, wherever they're listed
        self.say(f"Saved {out.name} on {self.task}." + "".join(f" Problem: {p}" for p in out.problems), error=bool(out.problems))

    # ---- Qt's ----
    def place(self, over: QWidget | None) -> None:
        """Centred on the window it was opened from, else on the screen."""
        if over is not None and over.isVisible():
            centre = over.frameGeometry().center()
        else:
            screen = QGuiApplication.primaryScreen()
            centre = screen.availableGeometry().center() if screen is not None else self.rect().center()
        self.move(centre.x() - self.width() // 2, max(0, centre.y() - self.height() // 2))

    def start(self) -> None:
        """Where the keys start: the draft's button when one is ready, else the prompt, its words selected to type over."""
        if self.standing.state == ta.READY and self.go is not None:
            self.go.setFocus()
        else:
            self.prompt.setFocus()
            self.prompt.selectAll()

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit_words)

    def showEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(e)
        self.timer.stop()

    def closeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        self.prompt.commit()
        super().closeEvent(e)

    def changeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(e)
        if e.type() == e.Type.ActivationChange and self.isActiveWindow() and self.isVisible():
            self.check_now()  # back from VS Code: read now, not at the next tick

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        """Ctrl+Enter asks, Esc closes, F5 reads again."""
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if self.ask_button.isEnabled():
                self.ask()
            e.accept()
        elif key == Qt.Key.Key_Escape:
            self.close()
            e.accept()
        elif key == Qt.Key.Key_F5:
            self.reread()
            e.accept()
        else:
            super().keyPressEvent(e)


def for_task(w: BrowseWindow, task_id: str, parent: QWidget | None = None) -> ActionWindow | None:
    """Agent action… on a task (decision 1550): its window, one a task; asked for again, it comes to the front. None, said,
    for a task that has none (gone, discarded, or a collection)."""
    m = w.model()
    if not ta.offered_on(m, task_id):
        t = m.tasks.get(task_id)
        if t is not None and t.collection and not t.discarded:
            w.say(f"{ta.NAME}: {t.title} is a collection, not a task.", error=True)
        return None
    held = windows(w)
    win = held.get(task_id)
    shown = win is not None and win.isVisible()
    if win is None:
        win = held[task_id] = ActionWindow(w, task_id)
    elif not shown:  # opened again: as kept, and as Copilot's folder is now
        win.action = ta.load(w.conn, m, w.ctx.settings.me, task_id)
        win.reread()
    if not shown:
        win.place(parent or QApplication.activeWindow() or w)
    (SHOW or bring_to_front)(win)
    if not shown:
        win.start()
    return win


def menu_words(browse: BrowseWindow, task_id: str) -> str:
    """The menu's line: with a draft the owner hasn't used, it says so (decision 1550), from the action's kept state and
    one file's time alone."""
    try:
        ready = ta.draft_ready(browse.conn, browse.ctx.settings.copilot_folder, task_id)
    except Exception:  # noqa: BLE001 - a menu's words, never an exception while a menu opens
        ready = False
    return ta.MENU_READY if ready else ta.MENU


def add_menu(browse: BrowseWindow, task_id: str, menu: QMenu, parent: QWidget | None = None, key: str = "") -> None:
    """Agent action… as a menu's line (decision 1550); nothing on a discarded task or a collection. ``key`` is the menu's
    key column and the letter, where the menu shows keys."""
    if not ta.offered_on(browse.model(), task_id):
        return
    menu.setToolTipsVisible(True)
    a = menu.addAction(icons.icon("wand"), menu_words(browse, task_id) + key, lambda: for_task(browse, task_id, parent))
    a.setToolTip(ta.TIP)
