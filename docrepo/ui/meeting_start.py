"""A regular meeting's notes start from its topics, in the capture window (release 5.260; the design workspace's
``docs/mods/notes-tasks-plan.md``, decision 1099; ``docrepo.meeting_topics`` works out what goes in).

Meeting notes (Alt+M) on a regular meeting, turned on or picked while the notes are empty, put in last time's topic
headings and the agenda's open items (``meeting_topics.start``), with the caret on the empty line under the first, ready to
type. While the notes are still only that start, untouched, picking another task gives way to its meeting's start (or to
empty notes, for a task with none), and Meeting notes turned off takes it out; once a word is typed or anything changed,
the notes are the owner's and nothing here touches them. Ctrl+Z takes the start back out, as one step.

A function of the capture window, as ``docrepo.ui.drafts``' are: its hooks there are one line each.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QTextBlockFormat, QTextCharFormat, QTextCursor

from docrepo import markup, meeting_topics

if TYPE_CHECKING:
    from docrepo.ui.capture_window import CaptureWindow


def follow(c: CaptureWindow) -> None:
    """Meeting notes turned on or off, or another task picked with them on: the notes start from the meeting's topics while
    they're empty, or while they're still the start put in before, untouched (``CaptureWindow.topics_start``)."""
    current = c.content.value()[0]
    untouched = c.topics_start is not None and current == c.topics_start
    if current.strip() and not untouched:
        return  # the owner's words: never over them
    m = c.ctx.model()
    s = meeting_topics.start(m, c.meeting_task(), c.ctx.now().date()) if c.meeting_on else None
    c.topics_start = None
    if s is None:
        if untouched:
            _replace(c, "")
        return
    _replace(c, s.markup)
    c.ref_ids.update(s.refs)  # each # heading names that very task, as Start from the agenda's do
    c.topics_start = c.content.value()[0]
    first = c.content.document().findBlockByNumber(1)  # the empty line under the first heading
    if first.isValid():
        c.content.setTextCursor(QTextCursor(first))


def _replace(c: CaptureWindow, text: str) -> None:
    """The notes' words, all of them, replaced by ``text`` (markup: headings and lines of text) as one step of Ctrl+Z, each
    heading a heading block given its look and each empty line truly empty, so typing there makes one line."""
    edit = c.content
    cursor = QTextCursor(edit.document())
    cursor.beginEditBlock()
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.removeSelectedText()
    cursor.setBlockFormat(QTextBlockFormat())  # a plain paragraph to start from
    cursor.setBlockCharFormat(QTextCharFormat())
    for n, line in enumerate(text.split("\n") if text else []):
        h = markup.heading_of(line)
        bf = QTextBlockFormat()
        if h:
            bf.setHeadingLevel(h[0])
        if n:
            cursor.insertBlock(bf, QTextCharFormat())
        else:
            cursor.setBlockFormat(bf)
        cursor.insertText(markup.to_plain(h[1] if h else line), QTextCharFormat())
    edit.style_headings()  # inside the edit block, so Ctrl+Z takes the look back with the words
    edit.style_spacing()  # and each line's spacing, as a line typed has it (release 5.282)
    cursor.endEditBlock()
