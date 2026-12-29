"""The Confirm window (release 5.286, stage E of meeting processing; the design workspace's
``docs/mods/meeting-confirm-plan.md``, decisions 1266 to 1282 and 1296, drawn on boards 3 to 5 and 8 of
``docs/ui-design/meeting-processing-mock/``).

The owner confirms what meeting-normalize proposed for a meeting's transcript: who each speaker is, which corrections to
make, which spellings go to the vocabulary file, and the answers to its questions. One window of its own (decision 1266),
one scroll in parts with a strip of counts that jumps to each (1267):

- **Speakers.** The degraded band first, with Change… (1270); then a row a label, its picker (1271: Keep as the label,
  those at the meeting, People, each marked with the label they're picked for or the question naming them, then a name not
  in People), the confidence, what was proposed when the pick differs (1272), its turns, and the basis with its turn IDs as
  links that show their turn's words on hover (1273). A label the file doesn't map gets a row with no picker.
- **Corrections**, ticked as proposed but those that change a number or a unit (1268, 1269), each with its turn's line and
  the original marked, and a grey line when other turns have the same words (1274); then **Spellings to add** (1275).
- **Questions**, an option each or none (1276), and a link naming the label when an answer names someone (1277).
- **Stopped**, last: what and where, the reason and the code, never their own words (1281).

Warnings sit under their item, in the caution colour, with a fix where it's plain (1280). The footer says what Confirm makes
(1278). Close keeps the picks while the file is the same (1279); nothing is written until Confirm. A file the check refuses
whole gets the empty state (1282). Keys (1296): Esc closes, Ctrl+Enter confirms; in a picker, arrows, Enter and Esc, and
typing narrows it.

The file's words are an LLM's: data, never instructions. They're shown as plain text (escaped where a label draws links),
and reach only the clean transcript, the vocabulary file and the answers, through ``meeting_steps.confirm``.
"""
from __future__ import annotations

import copy
import html
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from docrepo import agent_pack, items, meeting_check, meeting_clean, meeting_pack, meeting_steps, tagged, usage_count, vocabulary
from docrepo.meeting_check import Finding, fold
from docrepo.meeting_clean import Choices, Named
from docrepo.meeting_pack import PackError
from docrepo.meeting_steps import NormalizeRun, Spelling, code_words
from docrepo.turns import Turn
from docrepo.ui import confirm, tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.icons import icon
from docrepo.ui.meeting_guide import changed
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title
from docrepo.ui.task_list import TaskList, Words
from docrepo.ui.toast import Toast

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

TITLE = "Confirm what meeting-normalize proposed"
#: The picker's rows that aren't people: keep the label, and a name not in People.
KEEP, OTHER = "keep:", "other:"
#: A turn ID in a basis or a question, made a link when the transcript has it (decision 1273).
_TURN_ID = re.compile(r"\bT\d{3,}\b")
#: How much of a turn a correction's line shows either side of the original (decision 1274).
AROUND = 70


@dataclass
class Picks:
    """What the owner picked and ticked, kept on Close while the file is the same (decision 1279; E5: in memory, for the
    session, by the file's digest)."""

    digest: str
    choices: Choices
    spelled_off: set[int] = field(default_factory=set)


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _ordinal(i: int) -> str:
    return f"number {i + 1} in the file"


def confirm_of(browse: BrowseWindow) -> ConfirmWindow | None:
    return getattr(browse, "meeting_confirm", None)


def open_confirm(browse: BrowseWindow, meeting_id: str) -> ConfirmWindow:
    """The Confirm window for a meeting: made once, kept on the browse window, and read again each time it's opened. One
    open on this meeting is raised as it is, the owner's picks with it (decision 1279), and read again only when
    meeting-normalize's file has changed since (after a separate review of 5.286)."""
    win = confirm_of(browse)
    if win is None:
        win = ConfirmWindow(browse)
        browse.meeting_confirm = win
    elif win.isVisible() and win.meeting == meeting_id and win.current():
        win.open_it()
        return win
    elif win.isVisible() and win.meeting != meeting_id:
        win.close()  # another meeting's picks kept first
    win.load(meeting_id)
    win.open_it()
    return win


# ---- the speaker picker (decision 1271) ----
class SpeakerPicker(QFrame):
    """A popup listing who a label can be, as the task picker lists tasks: typing narrows it, arrows move, Enter picks, Esc
    closes. ``picked`` sends a row's ref: ``KEEP``, a person's ID, or ``OTHER`` with what was typed after it."""

    picked = Signal(str)

    def __init__(self, parent: QWidget, rows: list[tuple[items.Option | Words, str]]) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("taskPicker")
        self.rows = rows  # each with the words typing is matched against ("" for a heading)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.search = QLineEdit(placeholderText="Type a name")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.list = TaskList(self)
        self.list.setObjectName("taskPickerList")
        lay.addWidget(self.list)
        self.list.picked.connect(self._chosen)
        self.search.textChanged.connect(self._narrow)
        self.search.installEventFilter(self)
        self._narrow("")

    def _narrow(self, typed: str) -> None:
        key = fold(typed)
        if not key:
            self.list.show_rows([r for r, _ in self.rows])
        else:
            found = [r for r, words in self.rows if isinstance(r, items.Option) and r.ref != OTHER
                     and any(w.startswith(key) for w in [words, *words.split()])]
            other = next(r for r, _ in self.rows if isinstance(r, items.Option) and r.ref == OTHER)
            self.list.show_rows([*found, other] if found else [Words("No one in People matches.", heading=False), other])
        self.adjustSize()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Down, Qt.Key.Key_Up):
                return self.list.handle_key(key)
        return super().eventFilter(watched, event)

    def _chosen(self, o: items.Option) -> None:
        self.close()
        self.picked.emit(o.ref + (self.search.text().strip() if o.ref == OTHER else ""))

    def popup(self, at: QPoint) -> None:
        self.show()
        self.adjustSize()
        screen = QGuiApplication.screenAt(at) or self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(max(area.left(), min(at.x(), area.right() - self.width())),
                  max(area.top(), min(at.y(), area.bottom() - self.height())))
        self.raise_()
        self.search.setFocus()


# ---- a speaker's row ----
@dataclass
class SpeakerRow:
    """The widgets of a speaker's row that change with its pick."""

    label: str
    proposed: Named | None
    pick: QPushButton
    note: QLabel


class ConfirmWindow(QWidget):
    """The Confirm window: see the module's notes."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "meeting", "Confirm")
        self.resize(860, 820)
        self.meeting = ""
        self.run: NormalizeRun | None = None
        self.choices = Choices()
        self.spelled_off: set[int] = set()
        self.done = False  # confirmed: Close keeps nothing
        self.started = ""  # what it starts on, when that isn't the file as proposed for the first time (release 5.313)
        self.content: QWidget | None = None
        self.empty: QWidget | None = None
        self.picker: SpeakerPicker | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.toast = Toast(self)

    # ---- reading ----
    def load(self, meeting_id: str) -> None:
        """Read meeting-normalize's file for the meeting and draw the window, or its empty state."""
        self.meeting, self.done = meeting_id, False
        ctx, model = self.browse.ctx, self.browse.model()
        t = model.tasks.get(meeting_id)
        self.setWindowTitle(window_title("meeting", "Confirm", t.title if t is not None else meeting_id))
        try:
            run = meeting_steps.read_run(self.browse.conn, ctx.data_root, ctx.settings, model, meeting_id)
        except PackError as e:
            self.run = None
            self._show_empty("meeting-normalize's file can't be read", str(e), ())
            return
        self.run = run
        if run is None:
            self._show_empty("There's nothing to confirm", "meeting-normalize's file for this meeting isn't in Copilot's "
                             "folder, or the meeting has no transcript.", ())
            return
        if run.report.stopped:
            codes = tuple(dict.fromkeys(f.kind for f in run.report.problems))[:3]
            self._show_empty("This file can't be used", code_words(codes[0]) if codes else "", codes)
            return
        last, again = None, False
        kept = getattr(self.browse, "meeting_confirm_picks", {}).get(meeting_id)
        if kept is not None and kept.digest == run.digest:
            self.choices, self.spelled_off = copy.deepcopy(kept.choices), set(kept.spelled_off)
            self.started = ""
        else:
            self.choices, self.spelled_off, self.started = meeting_clean.starting(run.report), set(), ""
            last = run.kept if run.kept is not None and run.kept.how != meeting_clean.NO_SPEAKER_MAP else None
            again = last is not None and last.source == run.digest and last.fingerprint == run.said.fingerprint
            if last is not None and again:  # what was confirmed last, from this file (release 5.313, decision 1505)
                self.choices = meeting_clean.from_confirmed(run.report, last)
                who = " by DocRepo" if last.how == meeting_clean.BY_DOCREPO else ""
                self.started = f"It starts on what was confirmed{who} last."
            elif last is not None:
                self.started = ("The speaker map confirmed last wasn't made from this file, so it starts as "
                                "meeting-normalize proposes.")
        self.labels = tagged.read_labels(self.browse.conn)
        self.vocabulary = vocabulary.read(ctx.data_root)
        if again and last is not None and last.how == meeting_clean.IN_THE_WINDOW:
            self.spelled_off = {s.index for s in self.spellings()}  # offered then too, and not added
        self._draw()

    def current(self) -> bool:
        """The window shows meeting-normalize's file as it is now: one it read (not the empty state), with the same
        digest."""
        run = self.run
        if run is None or self.empty is not None:
            return False
        try:
            now = meeting_check.read_normalize(self.browse.ctx.settings.copilot_folder, self.meeting)
        except PackError:
            return False
        return now is not None and meeting_clean.digest(now) == run.digest

    def _set_content(self, widget: QWidget) -> None:
        if self.content is not None:
            self.content.hide()
            self.content.deleteLater()
        self.content = widget
        self.layout().addWidget(widget)
        self.toast.raise_()

    # ---- the empty state (decision 1282) ----
    def _show_empty(self, title: str, why: str, codes: tuple[str, ...]) -> None:
        self.empty = page = QWidget(objectName="mcEmpty")
        outer = QHBoxLayout(page)
        column = QWidget()
        column.setMaximumWidth(520)
        outer.addStretch(1)
        outer.addWidget(column, 4)
        outer.addStretch(1)
        lay = QVBoxLayout(column)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(2)
        head = QLabel(title, objectName="mcTitle")
        lay.addWidget(head, 0, Qt.AlignmentFlag.AlignHCenter)
        line = QLabel(why, objectName="mcLine")
        line.setTextFormat(Qt.TextFormat.PlainText)
        line.setWordWrap(True)
        line.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(line)
        if codes:
            code = QLabel(", ".join(codes), objectName="mcCode")
            lay.addWidget(code, 0, Qt.AlignmentFlag.AlignHCenter)
        todo = QLabel(f"Nothing in it is offered. In VS Code, in a new chat, run /meeting-normalize {self.meeting} again; "
                      "the meeting's page offers Confirm when its new file is there.", objectName="mcGrey")
        todo.setWordWrap(True)
        todo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(6)
        lay.addWidget(todo)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.copy_button = QPushButton("Copy the pack's path")
        self.copy_button.clicked.connect(lambda _=False: self.copy_path())
        buttons.addWidget(self.copy_button)
        close = QPushButton("Close", objectName="primary")
        close.clicked.connect(lambda _=False: self.close())
        buttons.addWidget(close)
        buttons.addStretch(1)
        lay.addSpacing(12)
        lay.addLayout(buttons)
        lay.addStretch(3)
        self._set_content(page)
        close.setFocus()

    def pack_path(self) -> str:
        return str(agent_pack.root_of(self.browse.ctx.data_root) / meeting_pack.FOLDER / self.meeting)

    def copy_path(self) -> None:
        QGuiApplication.clipboard().setText(self.pack_path())
        self.toast.say("The pack's path is copied.")

    # ---- the window ----
    def _draw(self) -> None:
        run = self.run
        assert run is not None and run.report.normalize is not None
        self.empty = None
        n, report = run.report.normalize, run.report
        self.turns = run.turn_list()
        self.turn_at = {t.id: i for i, t in enumerate(self.turns)}
        self.proposed = meeting_clean.as_proposed(report).speakers
        page = QWidget(objectName="mcPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._header(run))
        self.scroll = QScrollArea(objectName="mcScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(objectName="mcBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(24, 12, 24, 24)
        self.body.setSpacing(8)
        self.parts: dict[str, QWidget] = {}
        self.speaker_rows: dict[str, SpeakerRow] = {}
        self.ticks: dict[int, QCheckBox] = {}
        self.options: dict[str, dict[str, QPushButton]] = {}
        self.answer_boxes: dict[str, QLineEdit] = {}
        self.name_links: dict[str, QPushButton] = {}
        self.groups: dict[str, QButtonGroup] = {}
        self._speakers(n, report)
        self._corrections(n, report)
        self._questions(n, report)
        self._stopped(report)
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        root.addWidget(self._footer())
        self._set_content(page)
        self._counts()
        self.confirm_button.setFocus()

    def _header(self, run: NormalizeRun) -> QWidget:
        head = QWidget(objectName="mcHead")
        lay = QVBoxLayout(head)
        lay.setContentsMargins(24, 18, 24, 10)
        lay.setSpacing(4)
        lay.addWidget(QLabel(TITLE, objectName="mcTitle"))
        written = f"Its file of {meeting_steps.when_words(run.written)}" if run.written else "Its file"
        n = len(self.turns)
        line = QLabel(f"{written}, for <b>{_esc(run.said.name)}</b>: {n} turn{'s' * (n != 1)}. "
                      f"{_esc(meeting_steps.check_words(run.report, window=True))} Nothing is written until you press "
                      f"Confirm.{' ' + _esc(self.started) if self.started else ''}", objectName="mcLine")
        line.setTextFormat(Qt.TextFormat.RichText)
        line.setWordWrap(True)
        lay.addWidget(line)
        strip = QHBoxLayout()
        strip.setSpacing(6)
        self.jumps: dict[str, QPushButton] = {}
        for part in ("Speakers", "Corrections", "Questions", "Stopped"):
            b = QPushButton(part, objectName="mcJump")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, p=part: self.jump(p))
            strip.addWidget(b)
            self.jumps[part] = b
        strip.addStretch(1)
        strip.addWidget(QLabel("One page: these jump to each part", objectName="mcGrey"))
        lay.addSpacing(6)
        lay.addLayout(strip)
        return head

    def jump(self, part: str) -> None:
        w = self.parts.get(part)
        if w is not None:
            self.scroll.verticalScrollBar().setValue(max(0, w.y() - 8))

    def _part(self, name: str, count: int, note: str) -> QVBoxLayout:
        part = QWidget(objectName="mcPart")
        lay = QVBoxLayout(part)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel(f"{name.upper()} · {count}", objectName="mcPartHead"))
        head.addStretch(1)
        head.addWidget(QLabel(note, objectName="mcPartNote"))
        lay.addLayout(head)
        self.body.addWidget(part)
        self.parts[name.split()[0].capitalize()] = part
        return lay

    def _row(self, held: bool = False) -> tuple[QFrame, QVBoxLayout]:
        row = QFrame(objectName="mcRow")
        row.setProperty("held", held)
        lay = QVBoxLayout(row)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        return row, lay

    def _linked(self, text: str, cls: str) -> QLabel:
        """Words from the file, escaped, their turn IDs links that show the turn on hover (decision 1273)."""
        out = _TURN_ID.sub(lambda m: f'<a href="turn:{m.group(0)}">{m.group(0)}</a>' if m.group(0) in self.turn_at
                           else m.group(0), _esc(text))
        return self._rich(out, cls)

    def _rich(self, words: str, cls: str) -> QLabel:
        label = QLabel(words, objectName=cls)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                      | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        label.linkHovered.connect(self._hovered)
        label.linkActivated.connect(self._clicked)
        return label

    @staticmethod
    def _code(code: str) -> str:
        """A check's code in small grey type, kept on one line: its hyphens non-breaking (U+2011), as Qt breaks a line at a
        hyphen whatever the span's white-space says."""
        return (f'<span style="font-family:Consolas;color:{tokens.colour("text3")}">'
                f'{_esc(code).replace("-", chr(0x2011))}</span>')

    def _turn_link(self, turn_id: str) -> str:
        return f'<a href="turn:{turn_id}">{turn_id}</a>' if turn_id in self.turn_at else _esc(turn_id)

    def _speaker_name(self, label: str | None) -> str:
        if not label:
            return "no label"
        pick = next((v for k, v in self.choices.speakers.items() if fold(k) == fold(label)), None)
        return f"{label} ({pick.name})" if pick is not None else label

    def turn_tip(self, turn_id: str) -> str:
        """A turn's words for its link's hover, with the turn before when it was someone else's (decision 1273, E8)."""
        i = self.turn_at.get(turn_id)
        if i is None:
            return ""
        t = self.turns[i]
        shown = [t]
        if i > 0 and self.turns[i - 1].speaker != t.speaker:
            shown.insert(0, self.turns[i - 1])

        def one(x: Turn) -> str:
            words = x.text if len(x.text) <= 400 else x.text[:400] + "…"
            grey = tokens.colour("text3")
            return (f'<p style="margin:0 0 4px 0"><b>{x.id}</b> <span style="color:{grey}">· '
                    f'{_esc(self._speaker_name(x.speaker))}</span><br>{_esc(words)}</p>')
        return "<qt>" + "".join(one(x) for x in shown) + "</qt>"

    def _hovered(self, href: str) -> None:
        if href.startswith("turn:"):
            QToolTip.showText(QCursor.pos(), self.turn_tip(href[5:]), self)
        else:
            QToolTip.hideText()

    def _clicked(self, href: str) -> None:
        if href.startswith("turn:"):
            QToolTip.showText(QCursor.pos(), self.turn_tip(href[5:]), self)
        elif href.startswith("pick:"):  # a warning's fix (decision 1280): pick:<label>|<person>
            label, _, person = href[5:].partition("|")
            p = self.browse.model().people.get(person)
            if p is not None:
                self.set_pick(label, Named(p.id, p.name))

    def _warnings(self, lay: QVBoxLayout, found: list[Finding], fix: Callable[[Finding], str] | None = None,
                  held: bool = False) -> None:
        """An item's warnings, under it in the caution colour, with the fix where it's plain (decision 1280)."""
        for f in found:
            words = code_words(f.kind)
            if held:
                words = f"{words.rstrip('.')}, {meeting_steps.RULE}"
            link = fix(f) if fix is not None else ""
            label = self._rich(f'{_esc(words)}{" " + link if link else ""} {self._code(f.kind)}', "mcWarn")
            lay.addWidget(label)

    # ---- Speakers ----
    def _speakers(self, n: meeting_check.Normalize, report: meeting_check.Report) -> None:
        offered = [(i, s) for i, s in enumerate(n.speakers) if s.ok]
        unmapped = [f for f in report.warnings if f.kind == meeting_check.LABEL_UNMAPPED and f.turn in self.turn_at]
        lay = self._part("Speakers", len(offered) + len(unmapped), "Pick who each label is; one left as its label stays so")
        self.band = QFrame(objectName="mcBand")
        bl = QHBoxLayout(self.band)
        bl.setContentsMargins(12, 8, 12, 8)
        self.band_words = QLabel(objectName="mcBandWords")
        self.band_words.setWordWrap(True)
        bl.addWidget(self.band_words, 1)
        change = QPushButton("Change…", objectName="link")
        change.setCursor(Qt.CursorShape.PointingHandCursor)
        change.clicked.connect(lambda _=False: self.change_degraded())
        bl.addWidget(change, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.band)
        self._band()
        others = [f for f in report.warnings if f.where == meeting_check.DEGRADED]
        if others:
            box = QVBoxLayout()
            self._warnings(box, others)
            lay.addLayout(box)
        for i, s in offered:
            lay.addWidget(self._speaker_row(i, s, report))
        for f in unmapped:
            lay.addWidget(self._unmapped_row(self.turns[self.turn_at[f.turn]].speaker or "", f))

    def _band(self) -> None:
        words = meeting_steps.degraded_words(self.turns, self.choices.degraded_from)
        self.band_words.setText(words or "The speakers can be told apart all through. Change… if they can't from a turn on.")
        self.band.setProperty("tone", "caution" if words else "")
        self.band.style().unpolish(self.band)
        self.band.style().polish(self.band)

    def change_degraded(self) -> None:
        """Change… (decision 1270): move where the speakers can't be told apart from, or clear it."""
        typed = confirm.ask_text(self, "Where the speakers can't be told apart",
                                 "The turn from which the transcript's labels can't be trusted, such as T037. Leave it "
                                 "blank if they can be told apart all through.", self.choices.degraded_from or "",
                                 yes="Use it", placeholder="A turn, such as T037")
        if typed is None:
            return
        typed = typed.strip().upper()
        if typed and typed not in self.turn_at:
            self.toast.say(f"The transcript has no turn {typed[:12]}: it runs from {self.turns[0].id} to "
                           f"{self.turns[-1].id}.", error=True)
            return
        self.choices.degraded_from = typed or None
        self._band()
        self._counts()

    def _label_turns(self, label: str) -> list[Turn]:
        return [t for t in self.turns if t.speaker and fold(t.speaker) == fold(label)]

    def _turns_words(self, label: str) -> str:
        said = self._label_turns(label)
        if not said:
            return "no turns"
        return f"{len(said)} turn{'s' * (len(said) != 1)} · first {self._turn_link(said[0].id)}"

    def _speaker_row(self, i: int, s: meeting_check.Speaker, report: meeting_check.Report) -> QFrame:
        row, lay = self._row()
        top = QHBoxLayout()
        top.setSpacing(10)
        label = QLabel(s.label, objectName="mcLabel")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setMinimumWidth(78)
        top.addWidget(label)
        pick = QPushButton(objectName="mcPick")
        pick.setCursor(Qt.CursorShape.PointingHandCursor)
        pick.setIcon(icon("chevron-down", size=12))  # the icons' chevron, never a typed arrow (5.179)
        pick.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the chevron after the name
        pick.setToolTip(f"Who {s.label} is (Alt+Down opens the list)")
        pick.clicked.connect(lambda _=False, lb=s.label: self.open_picker(lb))
        top.addWidget(pick)
        level = fold(s.confidence) if fold(s.confidence) in ("high", "medium", "low") else ""
        if s.confidence.strip():
            pill = QLabel(s.confidence.strip()[:12], objectName="mcPill")
            pill.setTextFormat(Qt.TextFormat.PlainText)
            pill.setProperty("level", level)
            pill.setToolTip("How sure meeting-normalize is")
            top.addWidget(pill)
        note = QLabel(objectName="mcNote")
        note.setTextFormat(Qt.TextFormat.PlainText)
        top.addWidget(note, 1)
        top.addWidget(self._rich(self._turns_words(s.label), "mcTurns"))
        lay.addLayout(top)
        if s.basis.strip():
            lay.addWidget(self._linked(s.basis.strip(), "mcBasis"))
        where = f"speakers[{i}]"

        def fix(f: Finding) -> str:
            if f.kind != meeting_check.PERSON_NOT_GIVEN:
                return ""
            p = next((p for p in self.browse.model().people.values()
                      if fold(s.name) in {fold(x) for x in (p.name, *p.aliases) if x.strip()}), None)
            return f'<a href="pick:{_esc(s.label)}|{p.id}">Pick {_esc(p.name)}</a>' if p is not None else ""
        self._warnings(lay, [f for f in report.warnings if f.where == where], fix)
        self.speaker_rows[s.label] = SpeakerRow(s.label, self.proposed.get(s.label), pick, note)
        self._show_pick(s.label)
        return row

    def _unmapped_row(self, label: str, f: Finding) -> QFrame:
        """A label the file doesn't map (E9): no picker; it stays as transcribed."""
        row, lay = self._row()
        top = QHBoxLayout()
        top.setSpacing(10)
        name = QLabel(label, objectName="mcLabel")
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setMinimumWidth(78)
        top.addWidget(name)
        top.addWidget(self._rich(f"{_esc(code_words(f.kind))} {self._code(f.kind)}", "mcGrey"), 1)
        top.addWidget(self._rich(self._turns_words(label), "mcTurns"))
        lay.addLayout(top)
        return row

    def _show_pick(self, label: str) -> None:
        row = self.speaker_rows[label]
        pick = self.choices.speakers.get(label)
        row.pick.setText(f"{pick.name if pick is not None else 'Keep as ' + label}")
        if pick == row.proposed:
            row.note.setText("")
        else:
            was = row.proposed.name if row.proposed is not None else f"keep as {label}"
            row.note.setText(f"your pick; proposed: {was}")

    def picker_rows(self, label: str) -> list[tuple[items.Option | Words, str]]:
        """The picker's rows (decision 1271): Keep as the label; those at the meeting; the rest of People; a name not in
        People. Each person marked with the labels they're picked for and the questions naming them; the pick has a tick."""
        model = self.browse.model()
        current = self.choices.speakers.get(label)
        t = model.tasks.get(self.meeting)
        at = [a.person for a in meeting_pack.attendees(model, t, model.pages.get(self.meeting, ""))[0]
              if a.person] if t is not None else []
        n = self.run.report.normalize if self.run is not None else None
        questions = [q for q in (n.questions if n is not None else []) if q.ok]

        def marks(pid: str, name: str) -> str:
            out = [k for k, v in self.choices.speakers.items() if v is not None and v.person == pid and k != label]
            out += [f"in {q.id}" for q in questions
                    if any(fold(o) == fold(name) for o in q.options) or fold(name) in fold(q.question)]
            return " · ".join(out)

        def person(pid: str) -> tuple[items.Option, str]:
            p = model.people[pid]
            tick = "✓ " if current is not None and current.person == pid else ""
            return items.Option(p.name, tick + p.name, marks(pid, p.name), pid), " ".join(fold(x) for x in (p.name, *p.aliases))

        keep = items.Option(label, ("✓ " if current is None else "") + f"Keep as {label}", "stays as transcribed", KEEP)
        rows: list[tuple[items.Option | Words, str]] = [(keep, fold(label))]
        at = [p for p in dict.fromkeys(at) if p in model.people]
        if at:
            rows.append((Words("At the meeting"), ""))
            rows += [person(p) for p in at]
        rest = sorted((p for p in model.people.values() if p.id not in at and p.id != self.browse.ctx.settings.me
                       and p.status == "active"), key=lambda p: fold(p.name))
        me = model.people.get(self.browse.ctx.settings.me)
        if me is not None and me.id not in at:
            rest.insert(0, me)
        if rest:
            rows.append((Words("People"), ""))
            rows += [person(p.id) for p in rest]
        named = current.name if current is not None and current.person is None else ""
        rows.append((items.Option("", ("✓ " if named else "") + "A name not in People…", named, OTHER), ""))
        return rows

    def open_picker(self, label: str) -> SpeakerPicker:
        row = self.speaker_rows[label]
        self.picker = SpeakerPicker(self, self.picker_rows(label))
        self.picker.picked.connect(lambda ref, lb=label: self._picked(lb, ref))
        self.picker.popup(row.pick.mapToGlobal(QPoint(0, row.pick.height() + 2)))
        return self.picker

    def _picked(self, label: str, ref: str) -> None:
        if ref == KEEP:
            self.set_pick(label, None)
        elif ref.startswith(OTHER):
            current = self.choices.speakers.get(label)
            typed = confirm.ask_text(self, "A name not in People",
                                     f"The name {label} gets in the clean transcript. It isn't added to People.",
                                     ref[len(OTHER):] or (current.name if current is not None and current.person is None
                                                          else ""), yes="Use the name", placeholder="A name")
            if typed is not None and typed.strip():
                self.set_pick(label, Named(None, " ".join(typed.split())))
        else:
            p = self.browse.model().people.get(ref)
            if p is not None:
                self.set_pick(label, Named(p.id, p.name))
        self.speaker_rows[label].pick.setFocus()

    def set_pick(self, label: str, pick: Named | None) -> None:
        """A label's pick (decision 1271: someone picked twice is only marked)."""
        self.choices.speakers[label] = pick
        self._show_pick(label)
        self._name_links()
        self._counts()

    # ---- Corrections and Spellings ----
    def _corrections(self, n: meeting_check.Normalize, report: meeting_check.Report) -> None:
        offered = [(i, c) for i, c in enumerate(n.corrections) if c.ok]
        lay = self._part("Corrections", len(offered), "A ticked one is made in its turn only")
        for i, c in offered:
            lay.addWidget(self._correction_row(i, c, report))
        if not offered:
            lay.addWidget(QLabel("meeting-normalize proposes no corrections.", objectName="mcGrey"))
        self.spelling_lay = QVBoxLayout()
        self.spelling_lay.setSpacing(6)
        lay.addSpacing(6)
        head = QHBoxLayout()
        self.spelling_head = QLabel(objectName="mcPartHead")
        head.addWidget(self.spelling_head)
        head.addStretch(1)
        head.addWidget(QLabel("Each a mis-hearing: a heard as on its term's row, never an alias", objectName="mcPartNote"))
        lay.addLayout(head)
        lay.addLayout(self.spelling_lay)
        self.spelling_ticks: dict[int, QCheckBox] = {}
        self._spellings()

    def _correction_row(self, i: int, c: meeting_check.Correction, report: meeting_check.Report) -> QFrame:
        warned = [f for f in report.warnings if f.where == f"corrections[{i}]"]
        held = [f for f in warned if f.kind in meeting_clean.HELD]
        row, lay = self._row(held=bool(held))
        top = QHBoxLayout()
        top.setSpacing(10)
        tick = QCheckBox()
        tick.setChecked(i in self.choices.corrections)
        tick.setAccessibleName(f"Make the correction in {c.turn}")
        tick.toggled.connect(lambda on, k=i: self.set_tick(k, on))
        top.addWidget(tick)
        top.addWidget(self._rich(self._turn_link(c.turn), "mcChip"))
        basis = f' <span style="color:{tokens.colour("text3")}">· by {_esc(c.basis)}</span>' if c.basis.strip() else ""
        words = self._rich(f"{_esc(c.original)} → <b>{_esc(c.corrected)}</b>{basis}", "mcWords")
        top.addWidget(words, 1)
        if held:
            pill = QLabel("number changes" if held[0].kind == meeting_check.NUMBER_CHANGED else "unit changes",
                          objectName="mcPill")
            pill.setProperty("level", "held")
            top.addWidget(pill)
        lay.addLayout(top)
        lay.addWidget(self._rich(self._quote(c), "mcQuote"))
        others = self._same_words(c)
        if others:
            ids = ", ".join(self._turn_link(x) for x in others[:4]) + (" and more" if len(others) > 4 else "")
            lay.addWidget(self._rich(f"The same words are in {ids} too: only {self._turn_link(c.turn)} changes.", "mcGrey"))
        self._warnings(lay, held, held=True)
        self._warnings(lay, [f for f in warned if f not in held])
        self.ticks[i] = tick
        return row

    def _quote(self, c: meeting_check.Correction) -> str:
        """One line of the correction's turn, the original marked (decision 1274)."""
        i = self.turn_at.get(c.turn)
        if i is None:
            return ""
        text = " ".join(self.turns[i].text.split())
        pattern = meeting_check.words_pattern(c.original)
        m = pattern.search(text) if pattern is not None else None
        if m is None:
            return _esc(text[:2 * AROUND])
        start, end = max(0, m.start() - AROUND), min(len(text), m.end() + AROUND)
        mark = tokens.colour("mark_yellow")
        return ("…" if start else "") + _esc(text[start:m.start()]) + \
            f'<span style="background:{mark}">{_esc(m.group(0))}</span>' + _esc(text[m.end():end]) + \
            ("…" if end < len(text) else "")

    def _same_words(self, c: meeting_check.Correction) -> list[str]:
        pattern = meeting_check.words_pattern(c.original)
        if pattern is None:
            return []
        return [t.id for t in self.turns if t.id != c.turn and pattern.search(t.text)]

    def set_tick(self, i: int, on: bool) -> None:
        ticked = set(self.choices.corrections)
        (ticked.add if on else ticked.discard)(i)
        self.choices.corrections = sorted(ticked)
        self._spellings()
        self._counts()

    def spellings(self) -> list[Spelling]:
        assert self.run is not None
        return meeting_steps.spellings(self.run, self.browse.model(), self.labels, self.choices.corrections,
                                       self.vocabulary)

    def _spellings(self) -> None:
        while self.spelling_lay.count():
            w = self.spelling_lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.spelling_ticks = {}
        found = self.spellings()
        self.spelling_head.setText(f"SPELLINGS TO ADD · {len(found)}")
        if not found:
            self.spelling_lay.addWidget(QLabel("None: the vocabulary file has every spelling the ticked corrections use.",
                                               objectName="mcGrey"))
        for s in found:
            row = QWidget(objectName="mcSpelling")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 0, 14, 0)
            rl.setSpacing(10)
            tick = QCheckBox()
            tick.setChecked(s.index not in self.spelled_off)
            tick.setAccessibleName(f"Add the spelling for {s.term}")
            tick.toggled.connect(lambda on, k=s.index: self.set_spelling(k, on))
            rl.addWidget(tick)
            said = self._rich(f"“{_esc(s.heard)}” for <b>{_esc(s.term)}</b>", "mcWords")
            said.setWordWrap(False)
            rl.addWidget(said)
            where = f"on {_esc(s.term)}'s row" if s.on_row else "a new row"
            rl.addWidget(self._rich(f"→ {_esc(vocabulary.SHOWN)}, heard as, {where}", "mcGrey"), 1)
            self.spelling_lay.addWidget(row)
            self.spelling_ticks[s.index] = tick

    def set_spelling(self, i: int, on: bool) -> None:
        (self.spelled_off.discard if on else self.spelled_off.add)(i)
        self._counts()

    # ---- Questions ----
    def _questions(self, n: meeting_check.Normalize, report: meeting_check.Report) -> None:
        offered = [(i, q) for i, q in enumerate(n.questions) if q.ok]
        lay = self._part("Questions", len(offered), "Answers are kept with the confirmation")
        for i, q in offered:
            lay.addWidget(self._question_row(i, q, report))
        if not offered:
            lay.addWidget(QLabel("meeting-normalize asks no questions.", objectName="mcGrey"))
        self._name_links()

    def _question_row(self, i: int, q: meeting_check.Question, report: meeting_check.Report) -> QFrame:
        row, lay = self._row()
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel(q.id, objectName="mcChip"))
        if q.turn:
            top.addWidget(self._rich(self._turn_link(q.turn), "mcChip"))
        question = self._linked(q.question, "mcQuestion")
        top.addWidget(question, 1)
        lay.addLayout(top)
        answers = QHBoxLayout()
        answers.setSpacing(6)
        group = QButtonGroup(row)
        group.setExclusive(True)
        self.groups[q.id] = group
        self.options[q.id] = {}
        current = self.choices.answers.get(q.id, "")
        for option in q.options:
            b = QPushButton(option, objectName="mcOption")
            b.setCheckable(True)
            b.setChecked(option == current)
            b.clicked.connect(lambda _=False, qid=q.id, o=option: self.set_answer(qid, o))
            group.addButton(b)
            answers.addWidget(b)
            self.options[q.id][option] = b
        leave = QPushButton("Leave unanswered", objectName="mcOption")
        leave.setCheckable(True)
        leave.setChecked(not current or (current not in q.options and len(q.options) >= 2))
        leave.clicked.connect(lambda _=False, qid=q.id: self.set_answer(qid, ""))
        group.addButton(leave)
        answers.addWidget(leave)
        self.options[q.id][""] = leave
        answers.addStretch(1)
        lay.addLayout(answers)
        if len(q.options) < 2:  # E7: fewer than two options, so an answer can be typed too
            box = QLineEdit(placeholderText="Or type an answer")
            box.setText(current if current not in q.options else "")
            box.textEdited.connect(lambda text, qid=q.id: self.set_answer(qid, text, typed=True))
            lay.addWidget(box)
            self.answer_boxes[q.id] = box
        link = QPushButton(objectName="mcLink")
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        link.setToolTip("Picks them for that label too; nothing is named by an answer alone")
        link.clicked.connect(lambda _=False, qid=q.id: self.name_from(qid))
        link.hide()
        lay.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
        self.name_links[q.id] = link
        self._warnings(lay, [f for f in report.warnings if f.where in (q.id, f"questions[{i}]")])
        return row

    def set_answer(self, qid: str, answer: str, typed: bool = False) -> None:
        answer = answer.strip()
        if answer:
            self.choices.answers[qid] = answer
        else:
            self.choices.answers.pop(qid, None)
        buttons = self.options.get(qid, {})
        if typed and qid in self.groups:  # a typed answer: no option, or the one it is
            group = self.groups[qid]
            group.setExclusive(False)
            for words, b in buttons.items():
                b.setChecked(words == answer if answer else words == "")
            group.setExclusive(True)
        elif qid in self.answer_boxes:
            self.answer_boxes[qid].setText("")
        self._name_links()
        self._counts()

    def naming(self, qid: str) -> tuple[str, Named] | None:
        """The label an answer names someone for (decision 1277): the question names one label the file maps, and the
        answer is someone in People. None otherwise, or when the label is picked so already."""
        n = self.run.report.normalize if self.run is not None else None
        q = next((q for q in (n.questions if n is not None else []) if q.id == qid and q.ok), None)
        answer = self.choices.answers.get(qid, "")
        if q is None or not answer:
            return None
        labels = [lb for lb in self.speaker_rows
                  if re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, lb.split())) + r"(?!\w)", q.question, re.IGNORECASE)]
        p = next((p for p in self.browse.model().people.values()
                  if fold(answer) in {fold(x) for x in (p.name, *p.aliases) if x.strip()}), None)
        if len(labels) != 1 or p is None:
            return None
        named = Named(p.id, p.name)
        return None if self.choices.speakers.get(labels[0]) == named else (labels[0], named)

    def _name_links(self) -> None:
        for qid, link in self.name_links.items():
            found = self.naming(qid)
            if found is not None:
                link.setText(f"Name {found[0]} {found[1].name} too")
            link.setVisible(found is not None)

    def name_from(self, qid: str) -> None:
        found = self.naming(qid)
        if found is not None:
            self.set_pick(*found)

    # ---- Stopped (decision 1281) ----
    def _stopped(self, report: meeting_check.Report) -> None:
        places: dict[str, list[Finding]] = {}
        for f in report.problems:
            if f.where not in (meeting_check.FILE, meeting_check.DEGRADED):
                places.setdefault(f.where, []).append(f)
        lay = self._part("Stopped", len(places), "Never offered: meeting-normalize can write them again")
        self.jumps["Stopped"].setVisible(bool(places))
        self.parts["Stopped"].setVisible(bool(places))
        for where, found in places.items():
            row, rl = self._row()
            top = QHBoxLayout()
            top.setSpacing(10)
            top.addWidget(QLabel("⊘", objectName="mcStop"))
            what = self._rich(f"<b>{self._what(where, found)}</b>", "mcWords")
            what.setWordWrap(False)
            top.addWidget(what)
            top.addWidget(QLabel(code_words(found[0].kind), objectName="mcGrey"), 1)
            top.addWidget(QLabel(", ".join(dict.fromkeys(f.kind for f in found)), objectName="mcCode"))
            rl.addLayout(top)
            lay.addWidget(row)

    def _what(self, where: str, found: list[Finding]) -> str:
        """What a stopped item is and where, without its own words: its kind, and its turn when the check found one."""
        turn = next((f.turn for f in found if f.turn), None)
        at = f" in {self._turn_link(turn)}" if turn else ""
        m = re.fullmatch(r"(speakers|corrections|questions)\[(\d+)\]", where)
        if m:
            kind = {"speakers": "A speaker", "corrections": "A correction", "questions": "A question"}[m.group(1)]
            return f"{kind}{at}" if at else f"{kind}, {_ordinal(int(m.group(2)))}"
        return f"Question {_esc(where)}{at}"

    # ---- the footer (decision 1278) ----
    def _footer(self) -> QWidget:
        foot = QFrame(objectName="mcFoot")
        lay = QHBoxLayout(foot)
        lay.setContentsMargins(24, 12, 24, 12)
        lay.setSpacing(10)
        self.footer = QLabel(objectName="mcLine")
        self.footer.setWordWrap(True)
        self.footer.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.footer, 1)
        close = QPushButton("Close")
        close.setToolTip("Keeps your picks while the file is the same (Esc)")
        close.clicked.connect(lambda _=False: self.close())
        lay.addWidget(close)
        self.confirm_button = QPushButton("Confirm", objectName="primary")
        self.confirm_button.setToolTip("Ctrl+Enter")
        self.confirm_button.clicked.connect(lambda _=False: self.do_confirm())
        lay.addWidget(self.confirm_button)
        return foot

    def counts(self) -> tuple[int, int, int, int, int]:
        """Speakers named, corrections ticked, spellings ticked, answers and items stopped, as the footer says them."""
        assert self.run is not None
        named = sum(1 for v in self.choices.speakers.values() if v is not None)
        spelled = sum(1 for s in self.spellings() if s.index not in self.spelled_off)
        return (named, len(self.choices.corrections), spelled, len(self.choices.answers),
                meeting_steps.stopped_items(self.run.report))

    def _counts(self) -> None:
        named, corrections, spelled, answers, stopped = self.counts()
        self.footer.setText(meeting_steps.footer_words(named, corrections, spelled, answers, stopped))
        n = self.run.report.normalize if self.run is not None else None
        if n is not None:
            shown = {"Speakers": len(self.speaker_rows), "Corrections": sum(1 for c in n.corrections if c.ok),
                     "Questions": sum(1 for q in n.questions if q.ok),
                     "Stopped": meeting_steps.stopped_items(self.run.report)}
            for part, count in shown.items():
                self.jumps[part].setText(f"{part} {count}")

    # ---- Confirm and Close ----
    def do_confirm(self) -> meeting_steps.Confirmation | None:
        """Confirm: the file read again first (one written again since is shown again, nothing confirmed), then
        ``meeting_steps.confirm``; the window closes and the page says what was made."""
        run = self.run
        if run is None or run.report.normalize is None or self.empty is not None:
            return None
        ctx = self.browse.ctx
        try:
            now = meeting_check.read_normalize(ctx.settings.copilot_folder, self.meeting)
        except PackError:
            now = None
        if now is None or meeting_clean.digest(now) != run.digest:
            self.load(self.meeting)
            self.toast.say("meeting-normalize's file changed since this window read it, so it's read again. Nothing was "
                           "confirmed.", error=True)
            return None
        spelled = [s for s in self.spellings() if s.index not in self.spelled_off]
        try:
            done = meeting_steps.confirm(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, run, self.choices, spelled,
                                         ctx.now())
        except (ValueError, OSError) as e:
            log.warning("the confirmation of %s couldn't be kept: %s", self.meeting, type(e).__name__)
            self.toast.say(f"The confirmation couldn't be kept ({type(e).__name__}). Nothing was confirmed.", error=True)
            return None
        getattr(self.browse, "meeting_confirm_picks", {}).pop(self.meeting, None)
        usage_count.step("meeting.confirm")  # release 5.322
        self.done = True
        self.close()
        changed(self.browse)
        words = done.words(self.meeting) + "".join(f" Problem: {p}" for p in done.problems)
        self.browse.say(words, error=bool(done.problems))
        return done

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Esc closes, Ctrl+Enter confirms (decision 1296, E10): the keys the window's parts don't use themselves."""
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.do_confirm()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Close keeps the picks while the file is the same (decision 1279)."""
        if not self.done and self.run is not None and self.empty is None:
            if not hasattr(self.browse, "meeting_confirm_picks"):
                self.browse.meeting_confirm_picks = {}
            self.browse.meeting_confirm_picks[self.meeting] = Picks(self.run.digest, copy.deepcopy(self.choices),
                                                                    set(self.spelled_off))
        super().closeEvent(event)

    def open_it(self) -> None:
        if not self.isVisible():
            where = self.browse if self.browse.isVisible() else None
            screen = (where.screen() if where is not None else None) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2, area.y() + max(0, (area.height() - self.height()) // 4))
        bring_to_front(self)
