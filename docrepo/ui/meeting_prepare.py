"""Prepare for Copilot… (release 5.287, stage I of meeting processing; the design workspace's
``docs/mods/meeting-prepare-plan.md``, decisions 1258 to 1261, board 2 of ``docs/ui-design/meeting-processing-mock``): a
small dialog over the meeting's page, or its work window, that writes the meeting's pack as ``kb meeting`` does, so the
work goes on with no terminal.

Its first state picks the transcript (a radio card each, newest first, the newest picked; none when the meeting has one or
none) and the record's tier (Full by default with a transcript, Light without), each card saying what it holds. Enter
prepares; Esc cancels. Its second state (decision 1261) is the result: the pack's folder with Copy path, counts only, the
next step in the command's words, Open in VS Code (``opener.start_workspace``, on the owner's click only) and Done. What it
does is ``docrepo/meeting_prepare.py``'s.
"""
from __future__ import annotations

from collections.abc import Callable
from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton,
                               QVBoxLayout, QWidget)

from docrepo import agent_files, meeting_pack, opener
from docrepo import meeting_prepare as mp
from docrepo.safe_fs import WriteRefused
from docrepo.ui import tokens
from docrepo.ui.icons import icon, tinted
from docrepo.ui.style import style_sheet

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: The dialog's width, as board 2 draws it (decision 1259), and its room: the sides, above the heading, under the last part.
WIDTH = 410
MARGINS = (22, 18, 22, 18)
#: The gap between the dialog's parts, between a group's name and its cards, and between cards.
GAP, GAP_GROUP, GAP_CARD = 14, 6, 6
#: The footer's height and the gap between its buttons.
FOOT, GAP_BUTTONS = 56, 10
#: The width of a result row's name (the mock's grid).
KEY_WIDTH = 84
#: The tick before "Ready for Copilot", in px.
TICK = 18

#: Shows the dialog, waiting until it closes. Tests replace it, so no window is shown and they can work it.
SHOW: Callable[[PrepareDialog], None] | None = None
#: What Open in VS Code hands the workspace's path to: None is Windows' "open" (``os.startfile``, in ``opener.py``). Tests
#: replace it, so nothing is started.
STARTER: Callable[[str], None] | None = None


def breakable(path: str) -> str:
    """A path that can wrap after each backslash (a zero-width space there), for a label: the clipboard gets the path."""
    return path.replace("\\", "\\​")


def repolish(widget: QWidget) -> None:
    """A widget and what's in it styled again, after a property the style sheet reads has changed."""
    for w in (widget, *widget.findChildren(QWidget)):
        w.style().unpolish(w)
        w.style().polish(w)


class Option(QFrame):
    """A radio card (board 2): the radio's ring, a name with its marks after it in grey, and a line under it. A click
    anywhere on it picks it; the arrow keys move between the cards of its group."""

    def __init__(self, value: str, name: str, marks: str, what: str, group: QButtonGroup) -> None:
        super().__init__(objectName="prepOption")
        self.value = value
        self.setProperty("picked", False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)
        self.radio = QRadioButton(objectName="prepRadio")
        self.radio.setAccessibleName(name)
        group.addButton(self.radio)
        lay.addWidget(self.radio, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.name_label = QLabel(name, objectName="prepName")
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        top.addWidget(self.name_label)
        self.marks_label = QLabel(marks, objectName="prepWhat")
        self.marks_label.setTextFormat(Qt.TextFormat.PlainText)
        self.marks_label.setVisible(bool(marks))
        top.addWidget(self.marks_label)
        top.addStretch(1)
        words.addLayout(top)
        self.what_label = QLabel(what, objectName="prepWhat")
        self.what_label.setTextFormat(Qt.TextFormat.PlainText)
        self.what_label.setWordWrap(True)
        words.addWidget(self.what_label)
        lay.addLayout(words, 1)
        self.setProperty("focused", False)
        self.radio.installEventFilter(self)
        self.radio.toggled.connect(self._picked)

    def _picked(self, on: bool) -> None:
        self.setProperty("picked", on)
        repolish(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        """The card's focus ring, when the keyboard brought its radio the focus (Tab, or an arrow key in its group), not a
        click or the dialog opening."""
        if watched is self.radio and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            on = event.type() == QEvent.Type.FocusIn and event.reason() in (Qt.FocusReason.TabFocusReason,
                                                                             Qt.FocusReason.BacktabFocusReason)
            if self.property("focused") != on:
                self.setProperty("focused", on)
                repolish(self)
        return super().eventFilter(watched, event)

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        self.radio.setChecked(True)
        self.radio.setFocus(Qt.FocusReason.MouseFocusReason)
        e.accept()


class PrepareDialog(QDialog):
    """Prepare for Copilot: the picks, then the result, in one dialog (decision 1261)."""

    def __init__(self, parent: QWidget | None, w: BrowseWindow, meeting_id: str, title: str, choices: list[mp.Choice],
                 notes: bool) -> None:
        super().__init__(parent)
        self.setObjectName("prepare")
        self.setWindowTitle("Prepare for Copilot")
        self.setModal(True)
        self.setFixedWidth(WIDTH)
        self.setStyleSheet(style_sheet())
        self.w, self.meeting_id, self.title, self.choices, self.notes = w, meeting_id, title, choices, notes
        self.today = w.today()
        #: What Prepare did, once it's done.
        self.prepared: mp.Prepared | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.page = self._picks()
        lay.addWidget(self.page)
        self.fit()

    # ---- the first state: the picks ----
    def _picks(self) -> QWidget:
        page = QWidget(objectName="prepPage")
        body, v = self._body(page)
        v.addLayout(self._head("Prepare for Copilot", f"<b>{escape(self.title)}.</b> DocRepo writes its pack for Copilot's "
                                                      "meeting agents, and changes nothing else."))
        self.transcripts = QButtonGroup(self)
        self.transcript_options: list[Option] = []
        if len(self.choices) == 1:  # one transcript: no list, its name and counts a line under the heading
            only = self.choices[0]
            self.one_line = QLabel(f"{only.name} · {only.line(self.today)}", objectName="prepUnder")
            self.one_line.setTextFormat(Qt.TextFormat.PlainText)
            self.one_line.setWordWrap(True)
            v.itemAt(0).layout().addWidget(self.one_line)
        elif self.choices:
            v.addLayout(self._group("Transcript", [Option(c.name, c.name, c.marks(), c.line(self.today), self.transcripts)
                                                   for c in self.choices], self.transcript_options))
            first = next((o for o, c in zip(self.transcript_options, self.choices) if c.default), self.transcript_options[0])
            first.radio.setChecked(True)  # the one kb meeting reads: the confirmed one, else the newest (1259 with 1359)
        self.tiers = QButtonGroup(self)
        self.tier_options: list[Option] = []
        v.addLayout(self._group("The meeting record", [Option(t, t.capitalize(), "· " + mp.TIER_DEFAULT[t], mp.TIER_WORDS[t], self.tiers)
                                                       for t in ("full", "light")], self.tier_options))
        default = mp.default_tier(bool(self.choices))  # decision 1260
        next(o for o in self.tier_options if o.value == default).radio.setChecked(True)
        if self.choices and not self.notes:  # a transcript only (board 2's card)
            under = QLabel(mp.TRANSCRIPT_ONLY, objectName="prepUnder")
            under.setWordWrap(True)
            v.addWidget(under)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        v.addWidget(self.error)
        self.cancel = QPushButton("Cancel")
        self.go = QPushButton("Prepare", objectName="primary")
        self.cancel.setAutoDefault(False)
        self.go.setDefault(True)  # Enter prepares; Esc cancels
        self.cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.run)
        self._foot(page, body, [self.cancel, self.go])
        checked = self.transcripts.checkedButton() or self.tiers.checkedButton()
        if checked is not None:
            checked.setFocus()
        return page

    def picked_transcript(self) -> str | None:
        """The transcript picked: the card checked, the only one, or none."""
        if len(self.choices) == 1:
            return self.choices[0].name
        return next((o.value for o in self.transcript_options if o.radio.isChecked()), None)

    def picked_tier(self) -> str:
        return next((o.value for o in self.tier_options if o.radio.isChecked()), mp.default_tier(bool(self.choices)))

    def run(self) -> None:
        """Prepare: the pack written as ``kb meeting`` writes it, then the result. A refusal is said here, in red, and the
        picks stay."""
        ctx = self.w.ctx
        try:
            done = mp.prepare(ctx.data_root, ctx.settings, ctx.fs, self.meeting_id, self.picked_tier(), self.picked_transcript(),
                              ctx.now().replace(second=0, microsecond=0))
        except meeting_pack.PackError as e:
            self._refused(str(e))
            return
        except WriteRefused as e:
            self._refused(f"DocRepo wasn't let write the pack: {e}")
            return
        except OSError as e:
            self._refused(f"The pack couldn't be written ({type(e).__name__}).")
            return
        self.prepared = done
        old = self.page
        self.page = self._result(done)
        self.layout().replaceWidget(old, self.page)
        old.hide()
        old.deleteLater()
        self.page.show()  # a widget put in a window that's shown is hidden until it's shown
        self.fit()
        self.done_button.setFocus()

    def _refused(self, words: str) -> None:
        self.error.setText(words)
        self.error.show()
        self.fit()

    # ---- the second state: the result (decision 1261) ----
    def _result(self, done: mp.Prepared) -> QWidget:
        page = QWidget(objectName="prepPage")
        body, v = self._body(page)
        head = QVBoxLayout()
        head.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        tick = QLabel()
        tick.setPixmap(tinted("tick", tokens.colour("success"), TICK, self.devicePixelRatioF()))
        top.addWidget(tick)
        ready = QLabel("Ready for Copilot", objectName="prepTitle")
        top.addWidget(ready)
        top.addStretch(1)
        head.addLayout(top)
        lead = QLabel(f"The pack for <b>{escape(self.title)}</b> is written.", objectName="prepLead")
        lead.setTextFormat(Qt.TextFormat.RichText)
        lead.setWordWrap(True)
        head.addWidget(lead)
        v.addLayout(head)

        folder = QVBoxLayout()
        folder.setSpacing(GAP_GROUP)
        folder.addWidget(QLabel("The pack's folder", objectName="prepGroup"))
        row = QHBoxLayout()
        row.setSpacing(8)
        sunken = QFrame(objectName="prepPathBox")
        inside = QHBoxLayout(sunken)
        inside.setContentsMargins(10, 7, 10, 7)
        self.path_label = QLabel(breakable(str(done.pack.folder)), objectName="prepPath")
        self.path_label.setTextFormat(Qt.TextFormat.PlainText)
        self.path_label.setWordWrap(True)
        inside.addWidget(self.path_label)
        row.addWidget(sunken, 1)
        self.copy_button = QPushButton(icon("copy"), "Copy path")
        self.copy_button.setAutoDefault(False)
        self.copy_button.clicked.connect(self.copy_path)
        row.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignVCenter)
        folder.addLayout(row)
        v.addLayout(folder)

        what = QVBoxLayout()
        what.setSpacing(GAP_GROUP)
        what.addWidget(QLabel("What's in it", objectName="prepGroup"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(5)
        grid.setColumnMinimumWidth(0, KEY_WIDTH)
        grid.setColumnStretch(1, 1)
        for i, (name, words) in enumerate(done.rows):
            key = QLabel(name, objectName="prepKey")
            value = QLabel(breakable(words), objectName="prepValue")
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(True)
            grid.addWidget(key, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value, i, 1)
        what.addLayout(grid)
        for line in done.remarks:
            remark = QLabel(breakable(line), objectName="prepRemark")
            remark.setTextFormat(Qt.TextFormat.PlainText)
            remark.setWordWrap(True)
            what.addWidget(remark)
        v.addLayout(what)

        box = QFrame(objectName="prepNext")
        inside = QHBoxLayout(box)
        inside.setContentsMargins(12, 10, 12, 10)
        inside.setSpacing(10)
        arrow = QLabel("→", objectName="prepArrow")
        inside.addWidget(arrow, 0, Qt.AlignmentFlag.AlignTop)
        self.next_label = QLabel(next_html(done.next_step, self.w.ctx.data_root))
        self.next_label.setTextFormat(Qt.TextFormat.RichText)
        self.next_label.setWordWrap(True)
        inside.addWidget(self.next_label, 1)
        v.addWidget(box)

        self.problem = QLabel(objectName="error")
        self.problem.setWordWrap(True)
        self.problem.hide()
        v.addWidget(self.problem)
        self.said = QLabel(objectName="prepRemark")
        self.said.setWordWrap(True)
        self.said.hide()
        v.addWidget(self.said)

        self.code_button = QPushButton("Open in VS Code")
        self.code_button.setAutoDefault(False)
        self.code_button.setToolTip(f"Open {agent_files.WORKSPACE_FILE}, which VS Code opens with the agents")
        self.code_button.clicked.connect(self.open_in_code)
        self.done_button = QPushButton("Done", objectName="primary")
        self.done_button.setDefault(True)
        self.done_button.clicked.connect(self.accept)
        self._foot(page, body, [self.code_button, self.done_button])
        return page

    def copy_path(self) -> None:
        """Copy path: the pack's folder, as it is, on the clipboard."""
        if self.prepared is not None:
            QGuiApplication.clipboard().setText(str(self.prepared.pack.folder))
            self._say(f"Copied the pack's folder: {self.prepared.pack.folder.name}.")

    def open_in_code(self) -> None:
        """Open in VS Code (decision 1261): the agents' workspace, through ``opener.start_workspace``, on this click only.
        What went wrong is said here; the dialog stays."""
        problem = opener.start_workspace(self.w.ctx.data_root, STARTER)
        if problem:
            self.problem.setText(problem)
            self.problem.show()
            self.said.hide()
        else:
            self.problem.hide()
            self._say(f"Opening {agent_files.WORKSPACE_FILE}.")
        self.fit()

    def _say(self, words: str) -> None:
        self.said.setText(words)
        self.said.show()
        self.fit()

    # ---- shared parts ----
    def _body(self, page: QWidget) -> tuple[QWidget, QVBoxLayout]:
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(*MARGINS)
        v.setSpacing(GAP)
        outer.addWidget(body)
        return body, v

    def _head(self, title: str, lead: str) -> QVBoxLayout:
        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(QLabel(title, objectName="prepTitle"))
        words = QLabel(lead, objectName="prepLead")
        words.setTextFormat(Qt.TextFormat.RichText)
        words.setWordWrap(True)
        head.addWidget(words)
        return head

    def _group(self, name: str, options: list[Option], into: list[Option]) -> QVBoxLayout:
        group = QVBoxLayout()
        group.setSpacing(GAP_GROUP)
        group.addWidget(QLabel(name, objectName="prepGroup"))
        cards = QVBoxLayout()
        cards.setSpacing(GAP_CARD)
        for o in options:
            cards.addWidget(o)
            into.append(o)
        group.addLayout(cards)
        return group

    def _foot(self, page: QWidget, body: QWidget, buttons: list[QPushButton]) -> None:
        foot = QWidget(objectName="prepFoot")
        foot.setFixedHeight(FOOT)
        row = QHBoxLayout(foot)
        row.setContentsMargins(MARGINS[0], 0, MARGINS[2], 0)
        row.setSpacing(GAP_BUTTONS)
        row.addStretch(1)
        for b in buttons:
            row.addWidget(b)
        page.layout().addWidget(foot)

    def fit(self) -> None:
        """The dialog's height for what's in it at its width: a wrapped label's own size hint doesn't know its width."""
        lay = self.layout()
        lay.activate()
        self.setFixedHeight(lay.totalHeightForWidth(WIDTH) if lay.hasHeightForWidth() else lay.totalSizeHint().height())


def next_html(words: str, data_root) -> str:
    """The next step's words (``cli._meeting_next``) as the result's box says them: "Next:" in semibold, and the workspace
    named by its file's name, as board 2 does, since Open in VS Code is beside it."""
    words = words.replace(str(agent_files.workspace_file(data_root)), agent_files.WORKSPACE_FILE)
    if words.startswith("Next:"):
        return f"<b>Next:</b>{escape(breakable(words.removeprefix('Next:')))}"
    return escape(breakable(words))


def prepare(w: BrowseWindow, meeting_id: str, parent: QWidget | None = None, say: Callable[..., None] | None = None) -> None:
    """Prepare for Copilot… on a meeting (decision 1258): the dialog over ``parent`` (the browse window, or the work
    window), or, when the meeting has no notes and no transcript, the reason on the window's line instead."""
    say = say or w.say
    m = w.model()
    t = m.tasks.get(meeting_id)
    if t is None or t.discarded:
        return
    if not t.meeting:  # a meeting's only (decision 1258)
        say(mp.NOT_A_MEETING.format(meeting_id))
        return
    found = mp.choices(m, w.ctx.data_root, meeting_id)
    notes = mp.has_notes(m, meeting_id)
    if not found and not notes:
        say(f"{meeting_id} has no notes and no transcript: there's nothing to prepare.")
        return
    dialog = PrepareDialog(parent or w, w, meeting_id, t.title, found, notes)
    if SHOW is not None:
        SHOW(dialog)
        return
    dialog.exec()
