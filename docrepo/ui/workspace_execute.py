"""The meeting workspace's third column, **Execute** (release 5.314): for now, the tasks made and **Pack out…**, which opens
Process with Copilot at its step 7 for the emails. Release 5.315 fills it with a card for each task (the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 7).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from docrepo.ui import tokens
from docrepo.ui.meeting_workspace_parts import MadeRow, Scroll, Stack, Words, foot_keys

if TYPE_CHECKING:
    from docrepo.ui.meeting_workspace import MeetingWorkspace

LEAD = "Send what the meeting asked for."
WORDS = "Pack out has Copilot draft the summary email and a request for each task you pick, for you to read and send."


class ExecuteView(QWidget):
    """Execute, open."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.stack = Stack()
        lay.addWidget(Scroll(self.stack), 1)
        foot = QFrame(objectName="mwFoot")
        line = QHBoxLayout(foot)
        line.setContentsMargins(20, 10, 20, 10)
        line.addWidget(foot_keys("Opens Process with Copilot, at Pack out."), 1)
        self.pack_out_button = QPushButton("Pack out…", objectName="primary")
        self.pack_out_button.setToolTip("Ask meeting-email for the emails (Ctrl+Enter)")
        self.pack_out_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pack_out_button.clicked.connect(lambda _=False: win.pack_out())
        line.addWidget(self.pack_out_button)
        lay.addWidget(foot)

    def refresh(self) -> None:
        rows = []
        for x in self.win.made_lines()[2]:
            if x.head == "Parent":
                continue
            w = MadeRow(x)
            w.clicked.connect(self.win.open_task)
            rows.append(w)
        self.stack.set_items([Words(LEAD, WORDS, size=tokens.BODY), *rows])
