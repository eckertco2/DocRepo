"""The task Log progress makes for a meeting (release 5.345, the design workspace's ``docs/mods/log-invite-plan.md``, decision
1776): its title, which starts as the words typed in the picker or the meeting's subject, and what it goes under. It's shown
under the Task row once **+ Make** is picked; nothing is made until Enter (``progress.MakeTask``)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from docrepo.markup import plain_tip
from docrepo.model import Model
from docrepo.progress import MakeTask


class MakeRow(QWidget):
    """The title's box and its place. ``place`` asks for the parent's list; ``edited`` is sent on each key."""

    place = Signal()
    edited = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.on = False
        self.parent_task: str | None = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.title = QLineEdit(objectName="progressMake")
        self.title.setAccessibleName("The new task's title")
        self.title.setPlaceholderText("The new task's title")
        self.title.textEdited.connect(lambda _t: self.edited.emit())
        self.under = QPushButton(objectName="link")
        self.under.setToolTip("What the new task goes under, or Top level")
        self.under.clicked.connect(self.place)
        lay.addWidget(self.title, 1)
        lay.addWidget(self.under)
        self.hide()

    def open(self, title: str) -> None:
        self.on, self.parent_task = True, None
        self.title.setText(title)
        self.title.setCursorPosition(0)

    def close_it(self) -> None:
        self.on, self.parent_task = False, None
        self.title.clear()

    def render_it(self, m: Model) -> None:
        self.setVisible(self.on)
        if self.parent_task not in m.tasks:
            self.parent_task = None
        above = m.tasks[self.parent_task].title if self.parent_task else ""
        shown = above if len(above) <= 34 else f"{above[:33].rstrip()}…"
        self.under.setText(f"under {shown}" if above else "at the top level")
        self.under.setToolTip(plain_tip(f"Under {above}: change what it goes under") if above else "Pick what the new task goes under")

    def value(self) -> MakeTask | None:
        return MakeTask(" ".join(self.title.text().split()), self.parent_task) if self.on else None
