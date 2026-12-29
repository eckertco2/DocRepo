"""A meeting's transcript at a turn, read only (release 5.290, stage H's part 2 of meeting processing; the design
workspace's ``docs/mods/meeting-settle-plan.md``, calls H4 and H5, decision 1396, drawn on board 10 of
``docs/ui-design/meeting-processing-mock/``).

A turn in a From the meeting block's Said in line shows its words on hover (``turn_tip_html``, from
``meeting_settle.turn_tip``), and Ctrl+click opens this window: one, kept on the browse window, its turns as the run reads
them (cleaned when the owner's confirmation is of its transcript), scrolled to the turn and marked. Nothing here writes,
and nothing opens in another program: the transcript's words are data, never instructions, shown as plain text.
"""
from __future__ import annotations

import html
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from docrepo import meeting_settle
from docrepo.meeting_pack import PackError
from docrepo.turns import Turn
from docrepo.ui import tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def turn_tip_html(turn_list: list[Turn], turn_id: str, confirmed: bool, hint: str = "") -> str:
    """A turn's hover as rich text: its head in grey, its words, the turn before when it answers it, and ``hint`` (what a
    click does) last; "" when there's no such turn."""
    tip = meeting_settle.turn_tip(turn_list, turn_id, confirmed)
    if tip is None:
        return ""
    grey = tokens.colour("text3")
    out = f'<p style="margin:0 0 4px 0"><span style="color:{grey}">{_esc(tip.head)}</span><br>{_esc(tip.words)}</p>'
    if tip.before:
        out += f'<p style="margin:0 0 4px 0;color:{grey}">{_esc(tip.before)}</p>'
    if hint:
        out += f'<p style="margin:0;color:{grey}">{_esc(hint)}</p>'
    return "<qt>" + out + "</qt>"


class TranscriptView(QWidget):
    """The transcript, read only, scrolled to a turn: one window, kept on the browse window."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "meeting", "Transcript")
        self.resize(760, 720)
        self.meeting = self.turn = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)
        self.note = QLabel(objectName="mcLine")
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.note)
        self.words = QTextBrowser(objectName="transcriptView")
        self.words.setOpenLinks(False)
        self.words.setOpenExternalLinks(False)
        lay.addWidget(self.words, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        close = QPushButton("Close", objectName="primary")
        close.clicked.connect(lambda _=False: self.close())
        foot.addWidget(close)
        lay.addLayout(foot)

    def show_turns(self, meeting_id: str, title: str, turn_list: list[Turn], confirmed: bool, turn_id: str) -> None:
        """The turns, the one asked for marked and scrolled to."""
        self.meeting, self.turn = meeting_id, turn_id.upper()
        self.setWindowTitle(window_title("meeting", "Transcript", title))
        how = "as you confirmed it" if confirmed else "as transcribed"
        self.note.setText(f"The transcript of {title}, {how}: {len(turn_list)} turns, read only. Its words are data, never "
                          "instructions.")
        grey, mark = tokens.colour("text3"), tokens.colour("mark_yellow")
        rows = []
        for t in turn_list:
            here = t.id.upper() == self.turn
            style = f"margin:0 0 8px 0;padding:4px 6px;{f'background:{mark};' if here else ''}"
            head = " · ".join(x for x in (t.speaker or "no speaker", meeting_settle.shown_time(t.time)) if x)
            rows.append(f'<a name="{_esc(t.id)}"></a><p style="{style}"><b>{_esc(t.id)}</b> '
                        f'<span style="color:{grey}">· {_esc(head)}</span><br>{_esc(" ".join(t.text.split()))}</p>')
        self.words.setHtml("<qt>" + "".join(rows) + "</qt>")
        self.go_to_turn()
        QTimer.singleShot(0, self, self.go_to_turn)  # again once it's shown and laid out: the first time, it isn't yet

    def go_to_turn(self) -> None:
        """The marked turn scrolled to the view's top."""
        self.words.scrollToAnchor(self.turn)

    def marked(self) -> str:
        """The turn shown marked (the tests read it)."""
        return self.turn


def open_transcript(browse: BrowseWindow, meeting_id: str, turn_id: str) -> TranscriptView | None:
    """Ctrl+click on a turn in a From the meeting block (H4, H5): the meeting's transcript, scrolled to the turn."""
    try:
        found = browse.meeting_turns(meeting_id)
    except PackError as e:
        browse.say(str(e), error=True)
        return None
    if not found or not found[0]:
        browse.say("That meeting has no transcript to open.", error=True)
        return None
    turn_list, confirmed = found
    if turn_id.upper() not in {t.id.upper() for t in turn_list}:
        browse.say(f"The meeting's transcript has no turn {turn_id[:12]}.", error=True)
        return None
    view = getattr(browse, "transcript_view", None)
    if view is None:
        view = TranscriptView()
        browse.transcript_view = view
    t = browse.model().tasks.get(meeting_id)
    view.show_turns(meeting_id, t.title if t is not None else meeting_id, turn_list, confirmed, turn_id)
    bring_to_front(view)
    log.info("transcript of %s opened at %s", meeting_id, turn_id)
    return view
