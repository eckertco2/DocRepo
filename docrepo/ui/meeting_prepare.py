"""Prepare's picks (release 5.287, stage I of meeting processing; the design workspace's
``docs/mods/meeting-prepare-plan.md``, decisions 1258 to 1261, board 2 of ``docs/ui-design/meeting-processing-mock``), and
Process with Copilot… on a meeting (since release 5.297; the design workspace's ``docs/mods/meeting-guide-plan.md``, MG8).

Until release 5.297 Prepare for Copilot was a dialog of its own: its picks, then its result. Since then it's the first step
of Process with Copilot, the meeting's guided window (``ui/meeting_guide.py``): ``Picks`` is that step's first state, the
transcript (a radio card each, newest first, the one ``kb meeting`` reads picked; a line when the meeting has one) and the
record's tier (Full by default with a transcript, Light without), each card saying what it holds; its Prepare writes the
meeting's pack as ``kb meeting`` does (``docrepo/meeting_prepare.py``), and a refusal is said under the picks, in red.
``prepare`` refuses a task that isn't a meeting, or a meeting with nothing to prepare, on the window's line, and otherwise
opens the guide.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout, QWidget

from docrepo import meeting_pack
from docrepo import meeting_prepare as mp
from docrepo.safe_fs import WriteRefused

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.meeting_guide import GuideWindow

#: The gap between the picks' parts, between a group's name and its cards, and between cards.
GAP, GAP_GROUP, GAP_CARD = 14, 6, 6


def breakable(path: str) -> str:
    """A path that can wrap after each backslash (a zero-width space there), for a label: the clipboard gets the path."""
    return path.replace("\\", "\\\u200b")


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


class Picks(QWidget):
    """Prepare's picks (decisions 1259 and 1260), inside Process with Copilot's first step: the transcript, the record's
    tier, the line for a transcript only, the refusal in red, and Prepare (with Cancel beside it when it's Prepare
    again…). ``run`` prepares; what it did is the guide's to show."""

    def __init__(self, w: BrowseWindow, meeting_id: str, choices: list[mp.Choice], notes: bool, today: date,
                 again: bool = False) -> None:
        super().__init__(objectName="mgPicks")
        self.w, self.meeting_id, self.choices, self.notes, self.today = w, meeting_id, choices, notes, today
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(GAP)
        self.transcripts = QButtonGroup(self)
        self.transcript_options: list[Option] = []
        if len(choices) == 1:  # one transcript: no list, its name and counts a line
            only = choices[0]
            self.one_line = QLabel(f"{only.name} · {only.line(today)}", objectName="prepUnder")
            self.one_line.setTextFormat(Qt.TextFormat.PlainText)
            self.one_line.setWordWrap(True)
            v.addWidget(self.one_line)
        elif choices:
            v.addLayout(self._group("Transcript", [Option(c.name, c.name, c.marks(), c.line(today), self.transcripts)
                                                   for c in choices], self.transcript_options))
            first = next((o for o, c in zip(self.transcript_options, choices) if c.default), self.transcript_options[0])
            first.radio.setChecked(True)  # the one kb meeting reads: the confirmed one, else the newest (1259 with 1359)
        self.tiers = QButtonGroup(self)
        self.tier_options: list[Option] = []
        v.addLayout(self._group("The meeting record", [Option(t, t.capitalize(), "· " + mp.TIER_DEFAULT[t], mp.TIER_WORDS[t],
                                                              self.tiers) for t in ("full", "light")], self.tier_options))
        default = mp.default_tier(bool(choices))  # decision 1260
        next(o for o in self.tier_options if o.value == default).radio.setChecked(True)
        if choices and not notes:  # a transcript only (board 2's card)
            under = QLabel(mp.TRANSCRIPT_ONLY, objectName="prepUnder")
            under.setWordWrap(True)
            v.addWidget(under)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        v.addWidget(self.error)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.go = QPushButton("Prepare", objectName="primary")
        self.go.setToolTip("Write the meeting's pack for Copilot's meeting agents, as kb meeting does")
        row.addWidget(self.go)
        self.cancel: QPushButton | None = None
        if again:
            self.cancel = QPushButton("Cancel")
            self.cancel.setToolTip("Keep the pack as it is")
            row.addWidget(self.cancel)
        row.addStretch(1)
        v.addLayout(row)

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

    def focus_first(self) -> None:
        """The keyboard on the transcript picked, else the tier picked, so the arrow keys move the pick."""
        checked = self.transcripts.checkedButton() or self.tiers.checkedButton()
        if checked is not None:
            checked.setFocus()

    def picked_transcript(self) -> str | None:
        """The transcript picked: the card checked, the only one, or none."""
        if len(self.choices) == 1:
            return self.choices[0].name
        return next((o.value for o in self.transcript_options if o.radio.isChecked()), None)

    def picked_tier(self) -> str:
        return next((o.value for o in self.tier_options if o.radio.isChecked()), mp.default_tier(bool(self.choices)))

    def pick(self, transcript: str | None, tier: str | None) -> None:
        """Pick a transcript and a tier again (the guide drawn again keeps the owner's picks)."""
        for o in self.transcript_options:
            if o.value == transcript:
                o.radio.setChecked(True)
        for o in self.tier_options:
            if o.value == tier:
                o.radio.setChecked(True)

    def run(self) -> mp.Prepared | None:
        """Prepare: the pack written as ``kb meeting`` writes it. A refusal is said under the picks, in red, and they
        stay; None then."""
        ctx = self.w.ctx
        try:
            return mp.prepare(ctx.data_root, ctx.settings, ctx.fs, self.meeting_id, self.picked_tier(), self.picked_transcript(),
                              ctx.now().replace(second=0, microsecond=0))
        except meeting_pack.PackError as e:
            self._refused(str(e))
        except WriteRefused as e:
            self._refused(f"DocRepo wasn't let write the pack: {e}")
        except OSError as e:
            self._refused(f"The pack couldn't be written ({type(e).__name__}).")
        return None

    def _refused(self, words: str) -> None:
        self.error.setText(words)
        self.error.show()


def prepare(w: BrowseWindow, meeting_id: str, parent: QWidget | None = None,
            say: Callable[..., None] | None = None) -> GuideWindow | None:
    """Process with Copilot… on a meeting (decision 1258, since release 5.297 MG8): the guide, centred on ``parent`` (the
    browse window, or the work window), or, for a task that isn't a meeting or a meeting with no notes and no transcript,
    the reason on the window's line instead."""
    from docrepo.ui import meeting_guide  # the guide imports this module's picks

    say = say or w.say
    m = w.model()
    t = m.tasks.get(meeting_id)
    if t is None or t.discarded:
        return None
    if not t.meeting:  # a meeting's only (decision 1258)
        say(mp.NOT_A_MEETING.format(meeting_id))
        return None
    if not mp.choices(m, w.ctx.data_root, meeting_id) and not mp.has_notes(m, meeting_id):
        say(f"{meeting_id} has no notes and no transcript: there's nothing to prepare.")
        return None
    return meeting_guide.open_guide(w, meeting_id, parent or w)
