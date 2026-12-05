"""A box whose words are read as they're typed, and the Due typed in words (release 5.246, decision 1089).

``WordsEdit`` is a one-line box that reads its words on each key and says what it read at its right end, in the third
grey, or why it can't read them, in the critical colour. Until it can, its words aren't acceptable input: Enter and Tab
leave it open (a table's delegate asks ``hasAcceptableInput``), and leaving it puts the words back as they were.

``DueEdit`` reads a Due in words as Quick edit does (``docrepo.due_words.read_due``): "fri" says "Fri 11 Dec", and "when
the crane comes" says it can't read the words. It's the Due cell's editor in the Tasks list (``docrepo.ui.page_tasks``)
and, from the notes tasks plan's release B, the tile's Due bubble: one editor for a tile's Due wherever it's typed.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QValidator
from PySide6.QtWidgets import QLineEdit, QWidget

from docrepo.due_words import DueWords, read_due
from docrepo.ui import tokens

#: The room the said words get at the box's right, at most.
SAID_MAX = 160
#: What a box that can't read its words says in its room; its tooltip says the rest.
CANT = "Can't read it"


class _Reads(QValidator):
    """Acceptable while the box can read its words; else Intermediate, so typing goes on but Enter doesn't take them."""

    def __init__(self, edit: WordsEdit) -> None:
        super().__init__(edit)
        self.edit = edit

    def validate(self, text: str, pos: int):
        ok, _said = self.edit.read(text)
        return (QValidator.State.Acceptable if ok else QValidator.State.Intermediate, text, pos)


class WordsEdit(QLineEdit):
    """A one-line box that reads its words as they're typed: ``read(words)`` gives (whether they can be taken, what to say),
    drawn at the box's right end."""

    def __init__(self, read: Callable[[str], tuple[bool, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.read = read
        self._said, self._ok = "", True
        self.setValidator(_Reads(self))
        self.textChanged.connect(self._reread)
        self._reread(self.text())

    def said(self) -> tuple[bool, str]:
        """Whether the words can be taken, and what the box says of them."""
        return self._ok, self._said

    def _reread(self, text: str) -> None:
        self._ok, self._said = self.read(text)
        self.setToolTip(self._said)
        room = min(SAID_MAX, QFontMetrics(self._said_font()).horizontalAdvance(self._shown()) + 10) if self._said else 0
        m = self.textMargins()
        self.setTextMargins(m.left(), m.top(), room, m.bottom())
        self.update()

    def _said_font(self):
        return tokens.ui_font(tokens.CAPTION, semibold=not self._ok)

    def _shown(self) -> str:
        """What fits at the box's right: the said words, or for words it can't read, ``CANT``."""
        return self._said if self._ok else CANT

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        if not self._said:
            return
        p = QPainter(self)
        p.setFont(self._said_font())
        p.setPen(QColor(tokens.colour("text3" if self._ok else "critical")))
        r = self.rect().adjusted(0, 0, -8, 0)
        text = QFontMetrics(p.font()).elidedText(self._shown(), Qt.TextElideMode.ElideRight, SAID_MAX)
        p.drawText(QRect(r.right() - SAID_MAX, r.top(), SAID_MAX, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)
        p.end()


class DueEdit(WordsEdit):
    """A Due typed in words (decision 1089): it says the day it read ("Fri 11 Dec"), or that it can't read the words.
    Blank words take the Due off. ``today``: the day the words are read from, or a function giving it."""

    def __init__(self, today: date | Callable[[], date], parent: QWidget | None = None) -> None:
        super().__init__(lambda _text: (True, ""), parent)
        self._today = today
        self.read = self._read
        self._reread(self.text())
        self.setPlaceholderText("fri, 15 dec, next week")
        self.setAccessibleName("Due, in words")

    def today(self) -> date:
        return self._today() if callable(self._today) else self._today

    def reading(self) -> DueWords:
        """What the words come to now."""
        return read_due(self.text(), self.today())

    def value(self) -> str:
        """The Due the words give, as docs.db keeps it ("2026-12-11"), or "" for none (blank words, or words it can't read)."""
        return self.reading().iso

    def _read(self, text: str) -> tuple[bool, str]:
        r = read_due(text, self.today())
        return r.ok, r.shown or r.problem
