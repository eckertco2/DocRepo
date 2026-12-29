"""One person picked from everyone in People (release 5.321, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decision 1581): who a card's email goes to, in the meeting workspace's Execute.

A drop-down with a few people first (the task's owner, then the meeting's attendees), a line, and everyone else by name. It's
typed in too: part of a name or an alias lists who has it, and Enter, a click or leaving the box picks.

**The box never names one person while another is picked.** What's typed counts only when it says one person: a whole name or
alias, or a part only one person has. Enter on anything else picks nobody and leaves the words to go on with; leaving the
box on words that say nobody, or several people, empties it and picks no one, so an email is never drafted for someone the
box didn't show.

A name here is a person's in People, shown as plain text.
"""
from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QModelIndex, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QComboBox, QCompleter, QStyledItemDelegate, QStyleOptionViewItem

from docrepo.model import Model
from docrepo.ui import tokens

#: A row's person, and the words it's found by: the name and the aliases.
ID_ROLE, FIND_ROLE = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
PLACEHOLDER = "Pick someone, or type a name"
#: How many rows the list shows before it scrolls.
ROWS_SHOWN = 14


def told_apart(model: Model, people: Sequence[str]) -> dict[str, str]:
    """What each person is called in the list and the box: their name, and where two would look the same, their group too,
    then their address, then their ID, as far as it takes."""
    more = {p: [*(x.strip() for x in (model.people[p].group, model.people[p].email) if x and x.strip()), p] for p in people}
    used = dict.fromkeys(people, 0)

    def text(p: str) -> str:
        return model.person_name(p) + (f" ({', '.join(more[p][:used[p]])})" if used[p] else "")

    while True:
        seen: dict[str, list[str]] = {}
        for p in people:
            seen.setdefault(" ".join(text(p).split()).casefold(), []).append(p)
        alike = [p for same in seen.values() if len(same) > 1 for p in same if used[p] < len(more[p])]
        if not alike:
            return {p: text(p) for p in people}
        for p in alike:
            used[p] += 1


class _Finder(QCompleter):
    """Finds a row by any part of its name or aliases, and writes its name."""

    def __init__(self, box: PersonPick) -> None:
        super().__init__(box.model(), box)
        self.setCompletionRole(FIND_ROLE)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterMode(Qt.MatchFlag.MatchContains)
        self.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

    def pathFromIndex(self, index: QModelIndex) -> str:  # noqa: N802 - Qt's name
        return str(index.data(Qt.ItemDataRole.DisplayRole) or "")


class _Rows(QStyledItemDelegate):
    """The list's rows, and its line between those first and everyone else in a colour that shows in both themes."""

    def _line(self, index: QModelIndex) -> bool:
        return index.data(Qt.ItemDataRole.AccessibleDescriptionRole) == "separator"

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802 - Qt's name
        return QSize(1, tokens.SPACE["s"]) if self._line(index) else super().sizeHint(option, index)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        if self._line(index):
            y = option.rect.center().y()
            p.fillRect(option.rect.left(), y, option.rect.width(), 1, QColor(tokens.colour("stroke")))
        else:
            super().paint(p, option, index)


class PersonPick(QComboBox):
    """See the module's notes. ``picked`` gives a person's ID, or "" for nobody, when the owner changes it."""

    picked = Signal(str)

    def __init__(self, model: Model, first: Sequence[str], rest: Sequence[str], who: str = "") -> None:
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(ROWS_SHOWN)
        self.lineEdit().setPlaceholderText(PLACEHOLDER)
        rows = QStandardItemModel(self)
        self.setModel(rows)
        listed = [p for p in (*first, *rest) if p in model.people]
        for p, text in told_apart(model, listed).items():
            person = model.people[p]
            item = QStandardItem(text)
            item.setData(p, ID_ROLE)
            item.setData("\n".join([text, *person.aliases]), FIND_ROLE)
            rows.appendRow(item)
        ahead = sum(p in model.people for p in first)
        if ahead and ahead < len(listed):
            self.insertSeparator(ahead)
        self.view().setItemDelegate(_Rows(self))
        self.setCompleter(_Finder(self))
        self._who = ""
        self.show_person(who)
        self.activated.connect(lambda _row: self._take(self.currentIndex()))
        self.lineEdit().returnPressed.connect(lambda: self.settle(leaving=False))
        self.lineEdit().editingFinished.connect(self._left)

    def person(self) -> str:
        """Who is picked, "" for nobody. Not what's being typed."""
        return self._who

    def show_person(self, who: str) -> None:
        """Show who is picked, saying nothing of it; someone not listed (gone from People) shows as nobody."""
        row = self.findData(who, ID_ROLE) if who else -1
        with QSignalBlocker(self):
            self.setCurrentIndex(row)
            self.setEditText(self.itemText(row) if row >= 0 else "")
        self._who = who if row >= 0 else ""

    def typing(self) -> bool:
        """Whether the box holds words that aren't who is picked."""
        return self.currentText().strip() != self._name()

    def _name(self) -> str:
        row = self.findData(self._who, ID_ROLE) if self._who else -1
        return self.itemText(row) if row >= 0 else ""

    def found(self, words: str) -> int:
        """The row of the one person ``words`` says, or -1: a whole name or alias first, then any part of one."""
        words = " ".join(words.split()).casefold()
        if not words:
            return -1
        whole, part = [], []
        for row in range(self.count()):
            names = [n.casefold() for n in str(self.itemData(row, FIND_ROLE) or "").split("\n") if n]
            if words in names:
                whole.append(row)
            elif any(words in n for n in names):
                part.append(row)
        rows = whole or part
        return rows[0] if len(rows) == 1 else -1

    def settle(self, leaving: bool = True) -> None:
        """What's typed made a pick, when it says one person; else, on leaving, nobody."""
        if not self.typing():
            return
        row = self.found(self.currentText())
        if row >= 0:
            self._take(row)
        elif leaving or not self.currentText().strip():
            self._take(-1)

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.ignore()  # the column scrolls: a wheel over the box never changes who an email goes to

    def _left(self) -> None:
        if not self.lineEdit().hasFocus():  # also said on Enter, which returnPressed has dealt with
            self.settle()

    def _take(self, row: int) -> None:
        who = str(self.itemData(row, ID_ROLE) or "") if row >= 0 else ""
        was = self._who
        self.show_person(who)
        if self._who != was:
            self.picked.emit(self._who)
