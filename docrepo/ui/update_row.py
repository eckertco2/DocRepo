"""The update row, between the capture window's top line and its notes (release 5.337, the design workspace's
docs/mods/capture-two-parts-plan.md, decisions 1673 to 1678): one line saying where the home stands now, its State at the
line's end, More, and under them who it waits on.

The home is the item a capture goes on, said in the item box over this row. For one that's there the line becomes its Latest
update and State starts at its own; for one to make the line is its first Latest update and State the one it's made with.
Which of the two State lists shows is ``sync``'s, as is what's off while there's no home. The words typed are the owner's:
picking another home leaves them, and an empty line changes nothing. ``CaptureWindow`` places the row and reads it; this
module holds what it looks like and its words.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from docrepo.db import STATES
from docrepo.model import Model
from docrepo.ui import capture_waiting
from docrepo.ui.icons import set_fold
from docrepo.ui.look import tip
from docrepo.ui.widgets import InfoButton

#: The line's placeholder (decision 1674), and the one with no home (decision 1675).
PLACEHOLDER = "An update, in a line: where it stands now"
NO_HOME = "An update needs an item: pick or make one above"
#: The home, as ``sync`` takes it: none, an item that's there, or one to make.
NONE, THERE, TO_MAKE = "", "there", "make"


class UpdateRow(QWidget):
    """The row. ``edited`` sends each change of the line by hand; ``state_changed`` a change of either State; ``more`` a
    press of More."""

    edited = Signal()
    state_changed = Signal()
    more = Signal()

    def __init__(self, model: Callable[[], Model], me: Callable[[], str | None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.home = NONE
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.line = QLineEdit(objectName="updateLine")
        self.line.setPlaceholderText(PLACEHOLDER)
        self.line.setAccessibleName("Update")
        self.line.textEdited.connect(lambda _t: self.edited.emit())
        label = QLabel("Update", objectName="fieldLabel")
        label.setBuddy(self.line)
        row.addWidget(label)
        note = QLabel()
        row.addWidget(InfoButton("status", note))
        row.addWidget(self.line, 1)
        row.addWidget(QLabel("State", objectName="fieldLabel"))
        self.there_state, self.make_state = QComboBox(), QComboBox()
        for combo in (self.there_state, self.make_state):
            combo.addItems(list(STATES))
            capture_waiting.add_waiting(combo)  # release 5.166, decision 762
            combo.setAccessibleName("State")
            combo.setFixedWidth(170)  # room for Waiting on a reply
            combo.currentTextChanged.connect(lambda _t: self.state_changed.emit())
            row.addWidget(combo)
        self.more_button = QPushButton("More", objectName="moreLink")
        self.more_button.setAccessibleName("The update's other fields")
        self.more_button.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Tab goes from State to the notes (decision 1681)
        tip(self.more_button, "The item's other fields: its Due, Deadline, people, hours, dates and the rest")
        self.more_button.clicked.connect(lambda _=False: self.more.emit())
        row.addWidget(self.more_button)
        lay.addLayout(row)
        # Who each State's wait is on, under the line (decisions 762 and 1675): one shows at a time, as its State does.
        self.there_waiting = capture_waiting.WaitingRow(model, me)
        self.make_waiting = capture_waiting.WaitingRow(model, me)
        for waiting in (self.there_waiting, self.make_waiting):
            waiting.hide()
            lay.addWidget(waiting)
        lay.addWidget(note)
        self.sync(NONE, "", False)

    def words(self) -> str:
        """The update typed, in one line."""
        return " ".join(self.line.text().split())

    def state(self) -> QComboBox:
        """The State that shows."""
        return self.there_state if self.home == THERE else self.make_state

    def sync(self, home: str, now: str, open_: bool) -> None:
        """Show the row for a home: ``now`` is its Latest update (an item that's there), ``open_`` whether More's fields
        show. With no home the line is off, but while it holds words, so they can still be read and taken out."""
        self.home = home
        typed = bool(self.line.text().strip())
        if self.line.isEnabled() != (bool(home) or typed):
            self.line.setEnabled(bool(home) or typed)
        self.line.setPlaceholderText(PLACEHOLDER if home else NO_HOME)
        self.line.setToolTip(f"Now: {now}" if home == THERE and now else "")
        self.there_state.setVisible(home == THERE)
        self.make_state.setVisible(home != THERE)
        self.make_state.setEnabled(home == TO_MAKE)
        self.more_button.setVisible(home == THERE)
        set_fold(self.more_button, "More", open_)
        self.sync_waiting()

    def sync_waiting(self) -> None:
        """Each Waiting on row shows while its State does and has Waiting on a reply."""
        self.there_waiting.setVisible(self.home == THERE and capture_waiting.is_waiting(self.there_state))
        self.make_waiting.setVisible(self.home == TO_MAKE and capture_waiting.is_waiting(self.make_state))

    def waiting_on(self) -> list[str] | None:
        """Who the home waits on, or None when its State isn't Waiting on a reply."""
        if self.home == NONE or not capture_waiting.is_waiting(self.state()):
            return None
        return list((self.there_waiting if self.home == THERE else self.make_waiting).people)
