"""A card in the meeting workspace's Execute column (release 5.315; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, decisions 1523 to 1532, and its mock): a task to write from, or the meeting's
summary.

- **``CardHead``** is always there: its name, what it makes or where it stands, and a chevron; a click, Enter or Space opens
  the card. × takes it out of Execute.
- **``RunCard``** shows a card as ``meeting_runs`` says it stands. Not started: what to make, who it goes to, the prompt, and
  what Copilot may read, each kept as it's changed; the summary's, what to include, To and Cc. With Copilot: the command, to
  copy. Its draft in: the words as they'll look (``ui/meeting_email.py``'s ``WordsView``), the check's cautions, what it used,
  the files to attach and the line to log, with **Open in Outlook**, or **Save to the task** for a document. Then opened, sent
  and filed, or saved. **Draft again…** goes back to its prompt.

Its body is drawn again only when where it stands changes, so typing and ticking draw nothing anew. What it does is the
view's (``ui/workspace_execute.py``); this module draws and reads its own fields.

A draft's words are an LLM's, and a file's or an email's name someone's: data, shown as plain text or ``mail_words``' few marks.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from docrepo import agent_files, hotkey, meeting_runs
from docrepo import meeting_email as me
from docrepo import meeting_guide as mg
from docrepo import request_pass as rp
from docrepo.meeting_runs import DOCUMENT, EMAIL, EMAILS, FILE, FIRST, SEARCH, TICKS, UPDATE, Standing, SummaryStanding
from docrepo.ui import icons, tokens
from docrepo.ui.meeting_email import WordsView, _people, _size
from docrepo.ui.meeting_workspace_parts import Wrapped, colour, one_line
from docrepo.ui.person_pick import PersonPick
from docrepo.ui.widgets import Chip

if TYPE_CHECKING:
    from docrepo.ui.workspace_execute import ExecuteView

#: The summary's card, by the name the view knows it: no task's ID.
SUMMARY = "summary"
#: How long after a key the prompt is kept.
KEEP_MS = 500
#: The prompt's height, in lines, at its least and most.
LINES = (2, 9)
#: A draft's words take up to this much of the view before they scroll inside.
WORDS_SHARE = 0.55

NOTES_TICK = "This task's notes, and the lines it came from"
TRANSCRIPT_TICK = "The whole transcript, for background"
RECORD_TICK = "The meeting record"
ONLY_TICKED, SEARCH_IT = "Only what I tick", "Let Copilot search it"
SEARCHES = "Copilot reads that task's own pages, in a chat of its own, and lists what it used."
NOTHING_THERE = "It has no update, files or emails to tick."
SEND_LEAD, SEND_ALONE = "In VS Code, in a new chat, send this:", "In VS Code, in a new chat of its own, send this:"
ITSELF = "This card changes by itself when the draft arrives."
SHARED_NOTE = "One command drafts every card waiting, but those with a command of their own."
STATE_INK = {meeting_runs.WAITING: "accent", meeting_runs.READY: "accent", meeting_runs.STOPPED: "caution", meeting_runs.OPENED: "accent",
             meeting_runs.SENT: "success", meeting_runs.SAVED: "success"}


def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    out = QLabel(text, objectName=name)
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setWordWrap(wrap)
    return out


def link(words: str, act: Callable[[], object], tip: str = "") -> QPushButton:
    out = QPushButton(words, objectName="link")
    out.setCursor(Qt.CursorShape.PointingHandCursor)
    out.setToolTip(tip)
    out.clicked.connect(lambda _=False: act())
    return out


class Tick(QWidget):
    """A tick whose words wrap (after the pictures of 5.300: a QCheckBox's own text can't): a checkbox with no text, and a
    word-wrapping label beside it that toggles it when clicked."""

    def __init__(self, words: str, tip: str = "") -> None:
        super().__init__(objectName="mgTick")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.box = QCheckBox()
        self.box.setAccessibleName(words)
        self.label = label(words)
        self.label.mousePressEvent = lambda _e: self.box.click()  # type: ignore[method-assign]
        h.addWidget(self.box, 0, Qt.AlignmentFlag.AlignTop)
        h.addWidget(self.label, 1)
        self.toggled = self.box.toggled
        self.setToolTip(tip)

    def isChecked(self) -> bool:  # noqa: N802 - the checkbox's name
        return self.box.isChecked()

    def setChecked(self, on: bool) -> None:  # noqa: N802
        self.box.setChecked(on)

    def text(self) -> str:
        return self.label.text()


class Pick(QWidget):
    """Two or more choices of which one is on, side by side."""

    def __init__(self, choices: Sequence[tuple[str, str]], on: str, picked: Callable[[str], object]) -> None:
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for key, words in choices:
            b = QPushButton(words, objectName="mcOption")
            b.setCheckable(True)
            b.setChecked(key == on)
            b.clicked.connect(lambda _=False, k=key: picked(k))
            self.group.addButton(b)
            self.buttons[key] = b
            h.addWidget(b)
        h.addStretch(1)


class Prompt(QPlainTextEdit):
    """The owner's prompt: as tall as what's in it, kept a moment after the last key and as it's left."""

    def __init__(self, text: str, kept: Callable[[str], object], grew: Callable[[], object]) -> None:
        super().__init__(text)
        self.setObjectName("mwPrompt")
        self.setAccessibleName("Your prompt")
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._kept, self._grew, self._last = kept, grew, text
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(KEEP_MS)
        self._timer.timeout.connect(self.commit)
        self.textChanged.connect(self._typed)
        self._fit()

    def _typed(self) -> None:
        self._timer.start()
        self._fit()

    def _fit(self) -> None:
        lines = max(LINES[0], min(LINES[1], int(self.document().size().height())))
        tall = lines * self.fontMetrics().lineSpacing() + 2 * int(self.document().documentMargin()) + 2 * self.frameWidth() + 6
        if tall != self.minimumHeight() or tall != self.maximumHeight():
            self.setFixedHeight(tall)
            self._grew()

    def commit(self) -> None:
        self._timer.stop()
        text = self.toPlainText()
        if text != self._last:
            self._last = text
            self._kept(text)

    def fill(self, text: str) -> None:
        """The words as the card has them now, when they aren't what's typed."""
        self._last = text
        if text != self.toPlainText():
            self.blockSignals(True)
            self.setPlainText(text)
            self.blockSignals(False)
            self._fit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fit()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.ignore()  # the window's: Draft with Copilot
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(event)
        self.commit()


class CardHead(QAbstractButton):
    """A card's head, painted: its name, what it makes or where it stands, and the chevron."""

    def __init__(self, card: RunCard) -> None:
        super().__init__()
        self.card = card
        self.name = self.says = ""
        self.ink = "text2"
        self.open = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def show_as(self, name: str, says: str, ink: str, open_: bool) -> None:
        self.name, self.says, self.ink, self.open = one_line(name), one_line(says), ink, open_
        self.setAccessibleName(f"{self.name}. {self.says}")
        self.setAccessibleDescription("Open" if open_ else "Closed")
        self.setToolTip("" if open_ else "Open it")
        self.update()

    def _lay(self, width: int) -> tuple[Wrapped, int, bool]:
        """The name's lines, the width the state's words take, and whether they stand under the name."""
        fm = QFontMetrics(tokens.ui_font(tokens.CAPTION))
        says = min(fm.horizontalAdvance(self.says) + 2 if self.says else 0, max(width - 60, 40))
        bold = QFontMetrics(tokens.ui_font(tokens.BODY, semibold=True)).horizontalAdvance(self.name)
        beside = width - 44 - says - 14
        under = beside < min(bold, 220)
        return Wrapped(self.name, tokens.ui_font(tokens.BODY, semibold=True), width - 44 if under else beside, 2), says, under

    def height_for(self, width: int) -> int:
        name, _says, under = self._lay(width)
        small = QFontMetrics(tokens.ui_font(tokens.CAPTION)).height() + 2 if under and self.says else 0
        return max(name.height + small + 18, tokens.CONTROL + 6)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(200, self.height_for(max(self.width(), 200)))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = self.rect().adjusted(2, 2, -2, -2)
        if self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour("hover"))
            p.drawRoundedRect(box, tokens.RADIUS, tokens.RADIUS)
        if self.hasFocus():
            p.setPen(QPen(colour("accent"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, tokens.RADIUS, tokens.RADIUS)
        name, says, under = self._lay(self.width())
        small = tokens.ui_font(tokens.CAPTION)
        fm = QFontMetrics(small)
        words = fm.elidedText(self.says, Qt.TextElideMode.ElideRight, says)
        icons.icon("chevron-down" if self.open else "chevron-right", size=14).paint(p, QRect(10, 9 + (name.step - 14) // 2, 14, 14))
        if under:
            y = name.draw(p, 32, 9, colour("text"))
            p.setFont(small)
            p.setPen(colour(self.ink))
            p.drawText(32, y + fm.ascent(), words)
        else:
            name.draw(p, 32, (self.height() - name.height) // 2, colour("text"))
            p.setFont(small)
            p.setPen(colour(self.ink))
            p.drawText(self.width() - 8 - says, (self.height() + fm.ascent() - fm.descent()) // 2, words)
        p.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            self.click()
        else:
            super().keyPressEvent(event)


class RunCard(QFrame):
    """One card: see the module's notes."""

    def __init__(self, view: ExecuteView, key: str) -> None:
        super().__init__(objectName="mwCard")
        self.view, self.key = view, key
        self.s: Standing | SummaryStanding | None = None
        self.open = False
        self._drawn: tuple | None = None
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(1, 1, 1, 1)
        self.lay.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 6, 0)
        top.setSpacing(0)
        self.head = CardHead(self)
        self.head.clicked.connect(lambda _=False: view.toggle(self.key))
        top.addWidget(self.head, 1)
        self.out_button = QToolButton(objectName="mwOut")
        self.out_button.setIcon(icons.icon("close"))
        self.out_button.setFixedSize(tokens.SIZE["control_s"], tokens.SIZE["control_s"])
        self.out_button.setToolTip("Take it out of Execute: its words are kept for the next time")
        self.out_button.setAccessibleName("Take it out of Execute")
        self.out_button.clicked.connect(lambda _=False: view.put_back(self.key))
        top.addWidget(self.out_button)
        self.lay.addLayout(top)
        self.body: QWidget | None = None
        self.more = False
        self.shown = {"files": FIRST, "emails": FIRST}
        self._reset()

    def _reset(self) -> None:
        self.prompt: Prompt | None = None
        self.kind: Pick | None = None
        self.to: PersonPick | None = None
        self.address_note: QLabel | None = None
        self.needs_note: QLabel | None = None
        self.ticks: dict[str, Tick] = {}
        self.parent_pick: Pick | None = None
        self.pick_to = self.pick_cc = None
        self.combos: dict[str, QComboBox] = {}
        self.command = ""
        self.copy_button: QPushButton | None = None
        self.words: WordsView | None = None
        self.attach: dict[str, Tick] = {}
        self.offered: dict[str, rp.Offered] = {}
        self.line: QLineEdit | None = None
        self.state: QComboBox | None = None
        self.size_note: QLabel | None = None
        self.go: QPushButton | None = None

    # ---- its height ----
    def height_for(self, width: int) -> int:
        inner = max(width - 2, 60)
        head = self.head.height_for(inner - tokens.SIZE["control_s"] - 6)
        self.head.setFixedHeight(head)
        if self.body is None:
            return head + 2
        self._fit_words(inner)
        lay = self.body.layout()
        lay.invalidate()
        tall = lay.totalHeightForWidth(inner) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        return head + tall + 2

    def _fit_words(self, inner: int) -> None:
        """The draft's words as tall as they are, up to a share of the view, then scrolled inside."""
        if self.words is None:
            return
        left, _t, right, _b = self.body.layout().getContentsMargins() if self.body is not None else (0, 0, 0, 0)
        doc = self.words.document()
        doc.setTextWidth(max(inner - left - right - 2 * tokens.SPACE["l"], 80))
        most = max(200, int(self.view.scroll.viewport().height() * WORDS_SHARE))
        self.words.setFixedHeight(min(int(doc.size().height()) + 2 * tokens.SPACE["l"], most))

    def refit(self) -> None:
        self.view.stack.refit(self)

    # ---- what it shows ----
    def _name(self) -> str:
        return "Meeting summary" if self.key == SUMMARY else self.s.follow.title  # type: ignore[union-attr]

    def _says(self) -> tuple[str, str]:
        """What the head says at its right, and its colour."""
        s = self.s
        assert s is not None
        if s.state != meeting_runs.NOT_STARTED:
            return meeting_runs.STATE_WORDS[s.state], STATE_INK.get(s.state, "text2")
        if s.needs:
            return {meeting_runs.NO_ONE: "Pick who it goes to", meeting_runs.NOBODY: "Nobody in People"}.get(
                s.needs, "Tick something to put in it"), "caution"
        m = self.view.model()
        if isinstance(s, SummaryStanding):
            n = len(s.card.to)
            return (f"Email to {m.person_name(s.card.to[0])}" if n == 1 else f"Email to {n} people"), "text2"
        return ("Document" if s.card.kind == DOCUMENT else f"Email to {m.person_name(s.card.to)}"), "text2"

    def _key(self) -> tuple:
        """What the body was drawn from: not the prompt, the ticks, To or Cc, which its own fields hold, nor what's said of
        them (``_notes``), so a pick never draws again the box it's made in."""
        s = self.s
        assert s is not None
        if isinstance(s, SummaryStanding):
            po = s.out
            return (s.state, s.card.again, po.digest, po.problem, repr(po.done), self.more, self.view.edited(self.key))
        r = s.request
        return (s.state, s.card.again, s.card.kind, s.card.parent, s.parent, r.digest, r.problem, repr(r.done),
                self._offered(), tuple(self.shown.values()), self._command(), self._keys_words(), self.view.things(s) if self._asks_parent() else None, self.view.edited(self.key))

    def _asks_parent(self) -> bool:
        s = self.s
        return isinstance(s, Standing) and s.state == meeting_runs.NOT_STARTED and s.parent is not None and s.card.parent == TICKS and self.open

    def _offered(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Who the card's email may be picked for (decision 1581): the task's owner and the attendees, then the rest of
        People."""
        b = self.view.board
        first = tuple(b.offered.get(self.key, ())) if b is not None else ()
        return first, tuple(meeting_runs.everyone_else(self.view.model(), first))

    def _no_address(self) -> str:
        """What the card says, before it's drafted, of someone it goes to with no email address (decision 1581)."""
        s = self.s
        if s is None or s.state != meeting_runs.NOT_STARTED:
            return ""
        if isinstance(s, SummaryStanding):
            who = [*s.card.to, *s.card.cc]
        else:
            who = [s.card.to] if s.card.kind == EMAIL and s.card.to else []
        return meeting_runs.no_address_words(self.view.model(), who)

    def _command(self) -> str:
        """The command that drafts this card: its own when it searches, else the meeting's."""
        s = self.s
        alone = isinstance(s, Standing) and s.asked_searching
        return mg.command(mg.AGENTS[mg.PACK_OUT], self.view.win.meeting, self.key if alone else "")

    def show_as(self, s: Standing | SummaryStanding, open_: bool) -> bool:
        """The card as it stands; True when its height may have changed."""
        self.s, was = s, self.open
        self.open = open_
        says, ink = self._says()
        self.head.show_as(self._name(), says, ink, open_)
        if not open_:
            if self.body is not None:
                self.commit()
                self._drop()
            self._drawn = None
            return was
        key = self._key()
        if key == self._drawn and self.body is not None:
            self._sync()
            return self._notes()
        focus = self._focus()
        self.commit()
        s = self.s = self.view.standing(self.key) or s  # what was typed is kept, and the card is as it is with it
        self._drop()
        self._drawn = self._key()
        self._build(s)
        self._refocus(focus)
        return True

    # a body drawn again keeps the keys where they were
    def _focus(self) -> tuple[str, str | int]:
        if self.prompt is not None and self.prompt.hasFocus():
            return "prompt", self.prompt.textCursor().position()
        if self.to is not None and self.to.hasFocus():
            return "to", ""
        for name, box in (("pick_to", self.pick_to), ("pick_cc", self.pick_cc)):
            if box is not None and box.edit.hasFocus():
                return name, box.edit.text()
        for name, pick in (("kind", self.kind), ("parent", self.parent_pick)):
            if pick is not None and any(b.hasFocus() for b in pick.buttons.values()):
                return name, ""
        return "tick", next((k for k, t in self.ticks.items() if t.box.hasFocus()), "")

    def _refocus(self, was: tuple[str, str | int]) -> None:
        name, at = was
        if name == "prompt" and self.prompt is not None:
            cursor = self.prompt.textCursor()
            cursor.setPosition(min(int(at), len(self.prompt.toPlainText())))
            self.prompt.setTextCursor(cursor)
            self.prompt.setFocus()
        elif name == "to" and self.to is not None:
            self.to.setFocus()
        elif name in ("pick_to", "pick_cc"):
            box = self.pick_to if name == "pick_to" else self.pick_cc
            if box is not None:
                box.edit.setText(str(at))
                box.edit.setFocus()
        elif name in ("kind", "parent"):
            pick = self.kind if name == "kind" else self.parent_pick
            b = pick.group.checkedButton() if pick is not None else None
            if b is not None:
                b.setFocus()
        elif at in self.ticks:
            self.ticks[str(at)].box.setFocus()

    def _drop(self) -> None:
        if self.body is not None:
            self.body.hide()
            self.lay.removeWidget(self.body)
            self.body.deleteLater()
            self.body = None
        self._reset()

    def _sync(self) -> None:
        """The prompt and To as the card has them, when the card changed them."""
        if isinstance(self.s, Standing) and self.prompt is not None:
            if not self.prompt.hasFocus():
                self.prompt.fill(self.s.card.prompt)
            if self.to is not None and not (self.to.hasFocus() and self.to.typing()):  # a name half typed is left alone
                self.to.show_person(self.s.card.to)
        if isinstance(self.s, SummaryStanding):
            m = self.view.model()
            for box, ids in ((self.pick_to, self.s.card.to), (self.pick_cc, self.s.card.cc)):
                if box is not None and box.values() != list(ids):
                    box.set_chips([Chip(p, m.person_name(p)) for p in ids if p in m.people])

    def _notes(self) -> bool:
        """What's said of who it goes to, and of what it still needs, as the card stands; True when that changed."""
        changed = False
        for note, words in ((self.address_note, self._no_address()), (self.needs_note, self.s.needs if self.s is not None else "")):
            if note is not None and note.text() != words:
                note.setText(words)
                note.setVisible(bool(words))
                changed = True
        return changed

    def _note(self, v: QVBoxLayout, words: str) -> QLabel:
        note = label(words, "meWarn")
        v.addWidget(note)  # in the card before it's shown or hidden: on its own it would be a window
        if not words:
            note.hide()
        return note

    def commit(self) -> None:
        """What's typed, kept: who it goes to, and the prompt; and a draft's ticks, line and state, while the window is open."""
        if self.to is not None:
            self.to.settle()  # a name typed and not picked: that person, or nobody, before anything is asked for
        if self.prompt is not None:
            self.prompt.commit()
        s = self.s
        if self.line is not None and isinstance(s, Standing) and s.request.digest:
            self.view.kept[s.request.digest] = self.values()

    def values(self) -> tuple[list[str], str, str]:
        """An email's files ticked, its line and its state, as they stand."""
        return ([d for d, box in self.attach.items() if box.isChecked()], self.line.text() if self.line is not None else "",
                str(self.state.currentData()) if self.state is not None else rp.ASKS)

    def _build(self, s: Standing | SummaryStanding) -> None:
        self.body = QWidget(objectName="mwCardBody")
        v = QVBoxLayout(self.body)
        v.setContentsMargins(tokens.SPACE["xxl"], tokens.SPACE["s"], tokens.SPACE["xxl"], tokens.SPACE["xl"])
        v.setSpacing(tokens.SPACE["m"])
        state = s.state
        if state == meeting_runs.NOT_STARTED:
            self._ask_summary(v, s) if isinstance(s, SummaryStanding) else self._ask(v, s)
        elif state == meeting_runs.WAITING:
            self._waiting(v, s)
        elif state == meeting_runs.STOPPED:
            self._stopped(v, s)
        elif state == meeting_runs.GONE:
            v.addWidget(label("Its task is closed or discarded, so there's nothing to write from it.", "mgLine"))
        else:
            self._draft(v, s)
        self.lay.addWidget(self.body)
        self.body.show()

    # ---- not started ----
    def _field(self, v: QVBoxLayout | QGridLayout, name: str, w: QWidget, *at: Any) -> None:
        box = QVBoxLayout()
        box.setSpacing(4)
        head = label(name, "mwField", wrap=False)
        box.addWidget(head)
        box.addWidget(w)
        if isinstance(v, QGridLayout):
            row, column, where = at
            v.addLayout(box, row, column, where)
        else:
            v.addLayout(box)

    def _ask(self, v: QVBoxLayout, s: Standing) -> None:
        card, view = s.card, self.view
        top = QGridLayout()
        top.setHorizontalSpacing(tokens.SPACE["xxl"])
        self.kind = Pick(((EMAIL, "Email"), (DOCUMENT, "Document")), card.kind, lambda k: view.change(self.key, kind=k))
        self._field(top, "What to make", self.kind, 0, 0, Qt.AlignmentFlag.AlignTop)
        if card.kind == EMAIL:
            self.to = to = PersonPick(view.model(), *self._offered(), card.to)
            to.setAccessibleName("Who it goes to")
            to.setToolTip("The task's owner and the people at the meeting first, then everyone else in People. Type a name to find it.")
            to.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            to.picked.connect(lambda who: view.change(self.key, to=who))
            self._field(top, "Who it goes to", to, 0, 1, Qt.AlignmentFlag.AlignTop)
        else:
            top.addWidget(label("Saved in the task's files as a Word document. It goes to no one.", "mgNote"), 0, 1,
                          Qt.AlignmentFlag.AlignBottom)
        top.setColumnStretch(1, 1)
        v.addLayout(top)
        self.address_note = self._note(v, self._no_address())
        self.prompt = Prompt(card.prompt, lambda text: view.change(self.key, prompt=text), self.refit)
        self._field(v, "Your prompt", self.prompt)
        reads = QVBoxLayout()
        reads.setSpacing(4)
        reads.addWidget(label("What Copilot can read", "mwField", wrap=False))
        own = Tick(NOTES_TICK, "Always: it's what the task is")
        own.setChecked(True)
        own.box.setEnabled(False)
        reads.addWidget(own)
        for name, words, on in (("transcript", TRANSCRIPT_TICK, card.transcript), ("record", RECORD_TICK, card.record)):
            self._tick(reads, name, words, on, lambda x, n=name: view.change(self.key, **{n: x}))
        v.addLayout(reads)
        if s.parent is not None:
            self._parent(v, s)
        self.needs_note = self._note(v, s.needs)
        self._back_to_draft(v, card.again)

    def _tick(self, into: QVBoxLayout, key: str, words: str, on: bool, changed: Callable[[bool], object]) -> None:
        t = Tick(words)
        t.setChecked(on)
        t.toggled.connect(changed)
        self.ticks[key] = t
        into.addWidget(t)

    def _parent(self, v: QVBoxLayout, s: Standing) -> None:
        """The task above (decision 1527): only what's ticked, or searched."""
        view, card = self.view, s.card
        assert s.parent is not None
        t = view.model().tasks[s.parent]
        box = QVBoxLayout()
        box.setSpacing(6)
        box.addWidget(label(f"{one_line(t.title)}, the parent task", "mwField"))
        self.parent_pick = Pick(((TICKS, ONLY_TICKED), (SEARCH, SEARCH_IT)), card.parent, lambda k: view.change(self.key, parent=k))
        box.addWidget(self.parent_pick)
        v.addLayout(box)
        if card.parent == SEARCH:
            box.addWidget(label(SEARCHES, "mgNote"))
            return
        things = view.things(s)
        if not things.keys():
            box.addWidget(label(NOTHING_THERE, "mgNote"))
            return
        ticks = QVBoxLayout()
        ticks.setSpacing(4)
        on = set(card.ticked)

        def ticked(key: str, yes: bool) -> None:
            now = view.card(self.key)
            if now is not None:
                view.change(self.key, ticked=[*now.ticked, key] if yes else [k for k in now.ticked if k != key])

        if things.update:
            self._tick(ticks, UPDATE, f"Its latest update: {one_line(things.update)[:120]}", UPDATE in on, lambda x: ticked(UPDATE, x))
        for name, what, found, prefix in (("files", "Files", things.files, FILE), ("emails", "Email conversations", things.emails, EMAILS)):
            if not found:
                continue
            ticks.addSpacing(4)
            ticks.addWidget(label(what, "mwField", wrap=False))
            last = max((i for i, x in enumerate(found) if x.key in on), default=-1)
            upto = max(self.shown[name], last + 1)
            for x in found[:upto]:
                assert x.key.startswith(prefix)
                self._tick(ticks, x.key, " · ".join(w for w in (x.name, x.about) if w), x.key in on, lambda y, k=x.key: ticked(k, y))
            if len(found) > upto:
                row = QHBoxLayout()
                row.addWidget(link(f"Show more ({len(found) - upto:,})", lambda n=name, at=upto: self._show_more(n, at)))
                row.addStretch(1)
                ticks.addLayout(row)
        box.addLayout(ticks)

    def _show_more(self, name: str, at: int) -> None:
        self.shown[name] = at + FIRST
        self.view.redraw(self.key)

    def _back_to_draft(self, v: QVBoxLayout, again: bool) -> None:
        if not again:
            return
        row = QHBoxLayout()
        row.addWidget(link("Keep the draft there was", lambda: self.view.change(self.key, again=False), "Don't draft it again: go back to the last draft"))
        row.addStretch(1)
        v.addLayout(row)

    def _ask_summary(self, v: QVBoxLayout, s: SummaryStanding) -> None:
        """The summary (decision 1529): what to include, To and Cc, and under More who it's written for and the unconfirmed."""
        view, card = self.view, s.card
        inc = QVBoxLayout()
        inc.setSpacing(4)
        inc.addWidget(label("What to include", "mwField", wrap=False))

        def set_one(key: str, value: str) -> None:
            now = view.card(self.key)
            if now is not None:
                view.change(self.key, parameters={**now.parameters, key: value})

        for key in me.CONTENTS:
            self._tick(inc, key, me.CONTENT_WORDS[key], card.parameters[key] == me.IN, lambda x, k=key: set_one(k, me.IN if x else me.OUT))
        v.addLayout(inc)
        for name, ids in (("To", card.to), ("Cc", card.cc)):
            picker = _people(view.browse, "Add someone in People…", ids, view.board.attending if view.board is not None else ())
            field = name.lower()
            picker.changed.connect(lambda p=picker, f=field: (view.change(self.key, **{f: p.values()}), self.refit()))
            picker.list.installEventFilter(self)
            self._field(v, name, picker)
            if name == "To":
                self.pick_to = picker
            else:
                self.pick_cc = picker
        self.address_note = self._note(v, self._no_address())
        row = QHBoxLayout()
        fold = QPushButton(objectName="mwFold")
        icons.set_fold(fold, "More", self.more)
        fold.clicked.connect(lambda _=False: self._fold_more())
        row.addWidget(fold)
        row.addStretch(1)
        v.addLayout(row)
        if self.more:
            grid = QGridLayout()
            grid.setHorizontalSpacing(tokens.SPACE["xl"])
            grid.setColumnStretch(1, 1)
            for i, key in enumerate(me.ROW_NAMES):
                combo = QComboBox()
                for value in me.CARD_PARAMETERS[key]:
                    combo.addItem(me.CHOICE_WORDS[(key, value)], value)
                combo.setCurrentIndex(max(0, combo.findData(card.parameters[key])))
                combo.setAccessibleName(me.ROW_NAMES[key])
                combo.activated.connect(lambda _i, c=combo, k=key: set_one(k, str(c.currentData())))
                self.combos[key] = combo
                grid.addWidget(label(me.ROW_NAMES[key], "mwField", wrap=False), i, 0)
                grid.addWidget(combo, i, 1)
            v.addLayout(grid)
        self._back_to_draft(v, card.again)

    def _fold_more(self) -> None:
        self.more = not self.more
        self.view.redraw(self.key)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() in (event.Type.Show, event.Type.Hide):  # a picker's list opened or shut
            QTimer.singleShot(0, self, self.refit)
        return False

    # ---- with Copilot ----
    def _waiting(self, v: QVBoxLayout, s: Standing | SummaryStanding) -> None:
        alone = isinstance(s, Standing) and s.asked_searching
        problem = s.request.problem if isinstance(s, Standing) else s.out.problem
        if problem:
            v.addWidget(label(problem, "meWarn"))
        v.addWidget(label(SEND_ALONE if alone else SEND_LEAD, "mgLine"))
        self._command_box(v, alone)
        v.addWidget(label(ITSELF + ("" if alone else f" {SHARED_NOTE}"), "mgNote"))
        self._links(v, again="Change it and ask again…")

    def _command_box(self, v: QVBoxLayout, alone: bool) -> None:
        self.command = self._command()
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
        copy.clicked.connect(lambda _=False: self.view.copy(self.command))
        row.addWidget(copy)
        code = QPushButton(icons.icon("open"), "Open in VS Code")
        code.setToolTip(f"Open {agent_files.WORKSPACE_FILE}, which VS Code opens with the agents")
        code.clicked.connect(lambda _=False: self.view.open_in_code())
        row.addWidget(code)
        v.addLayout(row)
        v.addWidget(label(mg.fallback_words(mg.AGENTS[mg.PACK_OUT], self.view.win.meeting, self.key if alone else ""), "mgNote"))

    def _stopped(self, v: QVBoxLayout, s: Standing | SummaryStanding) -> None:
        report = s.request.report if isinstance(s, Standing) else s.out.report
        assert report is not None
        box = QFrame(objectName="mgCaution")
        inside = QVBoxLayout(box)
        inside.setContentsMargins(12, 10, 12, 10)
        inside.setSpacing(4)
        inside.addWidget(label("This draft can't be used, so none of its words are shown", "mgCautionHead"))
        words = rp.code_words if isinstance(s, Standing) else me.code_words
        codes = list(dict.fromkeys(f.kind for f in report.problems))
        for code in codes:
            inside.addWidget(label(words(code), "mgLine"))
        inside.addWidget(label(" · ".join(codes), "mgCode"))
        v.addWidget(box)
        v.addWidget(label("Have meeting-email write it again, in a new chat:", "mgLine"))
        self._command_box(v, isinstance(s, Standing) and s.asked_searching)
        self._links(v)

    # ---- its draft ----
    def _keys_words(self) -> str:
        """Log progress's keys over Outlook, as set now (release 5.332, decision 1632)."""
        return hotkey.progress_words(self.view.browse.ctx.settings.progress_hotkey)

    def _draft(self, v: QVBoxLayout, s: Standing | SummaryStanding) -> None:
        """The draft in, or what became of it: opened, sent and filed, or saved, with its words while its file is there."""
        view, m, state = self.view, self.view.model(), s.state
        done = s.request.done if isinstance(s, Standing) else None
        if state == meeting_runs.OPENED:
            when = done.opened if done is not None else s.out.done.last() if isinstance(s, SummaryStanding) and s.out.done else ""
            at = f" on {when[:10]} at {when[11:16]}" if when else ""
            v.addWidget(label(f"Opened in Outlook{at}. " + (f"Send it there. {self._keys_words()}" if isinstance(s, Standing) else "Send it there."), "mgLine"))
        elif state == meeting_runs.SENT and done is not None:
            names = me.listed([m.person_name(p) for p in done.to])
            v.addWidget(label(f"Sent{' to ' + names if names else ''}, and filed on {self.key}.", "mwGood"))
        elif state == meeting_runs.SAVED and done is not None:
            d = m.documents.get(done.document)
            v.addWidget(label(f"Saved as {d.name if d is not None else 'a document'} on {self.key}.", "mwGood"))
        if isinstance(s, SummaryStanding):
            self._summary_draft(v, s)
            return
        r = s.request
        document, email = r.document(), r.email()
        if document is not None:
            self._warned(v, r.report, rp.code_words)
            v.addWidget(label(document.subject, "mwDraftTitle"))
            self._words(v, document.words, True)
            self._used(v, document.sources)
            if state == meeting_runs.READY:
                self._primary(v, "Save to the task", lambda: view.save(self.key), "A Word document in the task's files, for you to edit there")
                return
        elif email is not None:
            self._warned(v, r.report, rp.code_words)
            w = view.written(self.key, r.digest, email)
            self._addressed(v, w)
            self._words(v, w.words, me.is_formatted(email, w))
            if state == meeting_runs.READY:
                self._sending(v, s, email)
            self._used(v, email.sources)
            if state == meeting_runs.READY:
                self._primary(v, "Open in Outlook", lambda: view.open_in_outlook(self.key),
                              f"A new email there, filled in, for you to change and send. {self._keys_words()} Nothing is sent from here",
                              ("Change who it goes to…", lambda: view.open_window(self.key), "To, Cc and the subject, in a window of its own"))
                return
        if state == meeting_runs.OPENED:
            self._primary(v, "Log progress…", lambda: view.log(self.key), "Log it on the task, with no email: the email stays in Outlook, for you to send",
                          ("Read the draft…", lambda: view.open_window(self.key), "The draft as it was, to open again if you need to") if email is not None else None)
        elif state in (meeting_runs.SAVED, meeting_runs.SENT):
            self._links(v, first=("Open the task", lambda: view.win.open_task(self.key), "Its page in DocRepo"))
        else:
            self._links(v)

    def _summary_draft(self, v: QVBoxLayout, s: SummaryStanding) -> None:
        view, po = self.view, s.out
        usable = po.report.usable() if po.report is not None else []
        if po.report is not None and len(po.report.emails) == 1 and usable:
            email = po.report.emails[0]
            self._warned(v, po.report, me.code_words)
            w = view.written(self.key, po.digest, email)
            self._addressed(v, w)
            self._words(v, w.words, me.is_formatted(email, w))
        elif po.report is not None:  # one asked for before release 5.315, its follow-ups apart
            v.addWidget(label(me.check_line(po.report), "mgLine"))
        if s.state != meeting_runs.READY:
            self._links(v)
        elif po.report is not None and len(po.report.emails) == 1:
            self._primary(v, "Open in Outlook", lambda: view.open_in_outlook(self.key), "A new email there, filled in, for you to change and send. Nothing is sent from here",
                          ("Change who it goes to…", lambda: view.open_window(self.key), "To, Cc and the subject, in a window of its own"))
        else:
            self._primary(v, "Read the drafts…", lambda: view.open_window(self.key), "Both emails, each to open in Outlook")

    def _warned(self, v: QVBoxLayout, report: me.EmailReport | None, words: Callable[[str], str]) -> None:
        for code in dict.fromkeys(f.kind for f in report.warnings) if report is not None else ():
            v.addWidget(label(words(code), "meWarn"))

    def _addressed(self, v: QVBoxLayout, w: me.Written) -> None:
        m = self.view.model()
        grid = QGridLayout()
        grid.setHorizontalSpacing(tokens.SPACE["xl"])
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(1, 1)
        rows = [("To", me.listed([m.person_name(p) for p in w.to]) or "No one yet"), *([("Cc", me.listed([m.person_name(p) for p in w.cc]))] if w.cc else []),
                ("Subject", w.subject)]
        for i, (name, said) in enumerate(rows):
            grid.addWidget(label(name, "mwField", wrap=False), i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(label(said), i, 1)
        v.addLayout(grid)

    def _words(self, v: QVBoxLayout, words: str, formatted: bool) -> None:
        self.words = WordsView(words, formatted)
        self.words.setAccessibleName("The draft's words")
        v.addWidget(self.words)

    def _used(self, v: QVBoxLayout, sources: Sequence[str]) -> None:
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label("What it says it used (never sent)", "mwField", wrap=False))
        for x in sources or ["It names nothing."]:
            box.addWidget(label(f"· {x}" if sources else x, "mgNote"))
        v.addLayout(box)

    def _sending(self, v: QVBoxLayout, s: Standing, email: rp.RequestEmail) -> None:
        """The files to attach, those it named first and ticked, and the line to log with its state."""
        view, r = self.view, s.request
        self.offered = {x.doc: x for x in view.files(s)}
        ticked, line, state = view.kept.get(r.digest, (list(email.attach), email.line, email.state))
        if self.offered:
            box = QVBoxLayout()
            box.setSpacing(4)
            box.addWidget(label("Attach", "mwField", wrap=False))
            named = [d for d in email.attach if d in self.offered]
            for d in [*named, *(d for d in self.offered if d not in named)]:
                t = Tick(f"{self.offered[d].name} · {_size(self.offered[d].size)}", "Attached to the new email when ticked")
                t.setChecked(d in ticked)
                t.toggled.connect(lambda _on: self._sized())
                self.attach[d] = t
                box.addWidget(t)
            self.size_note = label(rp.TOO_BIG_WORDS, "meWarn")
            box.addWidget(self.size_note)
            v.addLayout(box)
            self._sized()
        row = QHBoxLayout()
        row.setSpacing(8)
        self.line = QLineEdit(line)
        self.line.setMaxLength(rp.MAX_LINE)
        self.line.setPlaceholderText("What you did, for Log progress after")
        self.line.setAccessibleName("The line to log")
        self.state = QComboBox()
        for x in (rp.ASKS, rp.TELLS):
            self.state.addItem(x, x)
        self.state.setCurrentIndex(max(0, self.state.findData(state)))
        self.state.setToolTip("The state Log progress opens on, over the email in Outlook")
        row.addWidget(self.line, 1)
        row.addWidget(self.state)
        holder = QWidget(objectName="mgPicks")
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self._field(v, "To log once it's sent", holder)

    def _sized(self) -> None:
        if self.size_note is not None:
            total = sum(self.offered[d].size for d, box in self.attach.items() if box.isChecked())
            was = self.size_note.isHidden()
            self.size_note.setHidden(total <= rp.TOO_BIG)
            if was != self.size_note.isHidden():
                self.refit()

    def _primary(self, v: QVBoxLayout, words: str, act: Callable[[], object], tip: str,
                 other: tuple[str, Callable[[], object], str] | None = None) -> None:
        row = QHBoxLayout()
        row.setSpacing(tokens.SPACE["xl"])
        self.go = go = QPushButton(words, objectName="primary")
        go.setToolTip(tip)
        go.clicked.connect(lambda _=False: act())
        row.addWidget(go)
        if other is not None:
            row.addWidget(link(*other))
        row.addWidget(link("Draft again…", lambda: self.view.change(self.key, again=True), "Change its prompt or what Copilot may read, then ask again"))
        row.addStretch(1)
        v.addLayout(row)

    def _links(self, v: QVBoxLayout, first: tuple[str, Callable[[], object], str] | None = None, again: str = "Draft again…") -> None:
        row = QHBoxLayout()
        row.setSpacing(tokens.SPACE["xl"])
        if first is not None:
            row.addWidget(link(*first))
        row.addWidget(link(again, lambda: self.view.change(self.key, again=True), "Change its prompt or what Copilot may read, then ask again"))
        row.addStretch(1)
        v.addLayout(row)
