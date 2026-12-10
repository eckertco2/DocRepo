"""Rename topic… (release 5.260; the design workspace's ``docs/mods/notes-topics-plan.md``, decision 718): on a topic's row
in All notes' outline By topic, every heading of that topic on the pages All notes reads, previewed, then renamed, with
Undo for ten seconds. ``docrepo.topic_rename`` finds and renames them, without Qt.

The preview: what's renamed and where it is, a box with the new words (the topic's own to start, the other topics beside
it offered, so drift is merged by a pick), and a row for each heading, ticked, saying its page, its day and its words
before and after. Rename changes the ticked ones; Cancel, nothing.

A module of its own (release 5.95, the review's F11): a function of the browse window, where the outline is (the task
page's, the side panel's or a work window's, each with its own ``FileHost``), its dialog, and the model.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from docrepo import edits, meetings, topic_rename, topics
from docrepo.markup import esc
from docrepo.model import Model
from docrepo.ui.widgets import dialog_buttons

if TYPE_CHECKING:
    from docrepo.detail import PageState
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.file_menu import FileHost

#: How many rows the preview shows before it scrolls.
ROWS_SHOWN = 12


def row_words(m: Model, f: topic_rename.Found, words: str, today: date) -> str:
    """A heading's row: its page, its day, then its words and what they'll be ("Fill media order · Tue 10 Nov  Vendors  →
    Vendor"), or "as it is" when they won't change."""
    t = m.tasks.get(f.page)
    page = (meetings.name_without_day(t.title, f.day) if t.meeting else t.title) if t is not None else f.page  # its day said once
    where = " · ".join(x for x in (page, topics.short_day(f.day, today) if f.day else "") if x)
    after = " ".join(words.split())
    change = f"{f.words}  (as it is)" if after == f.words or not after else f"{f.words}  →  {after}"
    return f"{where}    {change}"


def others(g: topics.Grouped, topic: topics.Topic) -> list[str]:
    """The words of the other topics beside this one (under the same topic, at the same depth) in All notes' bands, each
    once, in the order first used: what the box offers, so a drifted heading is merged by a pick."""
    seen = {topics.same(topic.words)}
    out: list[str] = []
    for band in g.bands:
        for t in band.topics:
            if len(t.key) == len(topic.key) and t.key[:-1] == topic.key[:-1] and topics.same(t.words) not in seen:
                seen.add(topics.same(t.words))
                out.append(t.words)
    return out


class RenameTopicDialog(QDialog):
    """The preview (decision 718): the new words, and each heading of the topic, ticked; Rename changes the ticked ones."""

    def __init__(self, parent: QWidget | None, m: Model, topic: topics.Topic, found: Sequence[topic_rename.Found],
                 offered: Sequence[str], today: date) -> None:
        super().__init__(parent)
        self.setWindowTitle("Rename topic")
        self.m, self.found, self.today = m, list(found), today
        lay = QVBoxLayout(self)
        n, pages = len(found), len({f.page for f in found})
        under = f" under <b>{esc(' › '.join(topic.path[:-1]))}</b>" if len(topic.path) > 1 else ""
        intro = QLabel(f"<b>{esc(topic.words)}</b>{under}: {n} heading{'s' if n != 1 else ''} on {pages} page{'s' if pages != 1 else ''} "
                       "here. Each ticked one gets the new words, at its own level; the rest of each page stays as it is. Pick "
                       "another topic's words to merge them.", wordWrap=True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel("Rename to"))
        self.box = QComboBox()
        self.box.setEditable(True)
        self.box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.box.setAccessibleName("The topic's new words")
        self.box.addItems(list(offered))
        self.box.setEditText(topic.words)
        self.box.lineEdit().selectAll()
        self.box.editTextChanged.connect(self._changed)
        row.addWidget(self.box, 1)
        lay.addLayout(row)
        self.problem = QLabel(objectName="error", wordWrap=True)
        self.problem.hide()
        lay.addWidget(self.problem)
        self.rows = QListWidget()
        self.rows.setAccessibleName("Headings to rename")
        self.rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for _found in self.found:  # its words are set by _changed, below
            it = QListWidgetItem()
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.rows.addItem(it)
        self.rows.itemChanged.connect(lambda _it: self._sync_button())
        lay.addWidget(self.rows, 1)
        lay.addLayout(dialog_buttons(self, "Rename", self.accept, self.reject))  # the one form design (release 5.193)
        self.rename_button = self.commit_button
        QWidget.setTabOrder(self.box, self.rows)
        self.resize(720, min(560, 200 + 28 * min(len(self.found), ROWS_SHOWN)))
        self._changed(topic.words)

    def words(self) -> str:
        return " ".join(self.box.currentText().split())

    def chosen(self) -> list[topic_rename.Found]:
        return [f for i, f in enumerate(self.found) if self.rows.item(i).checkState() == Qt.CheckState.Checked]

    def _changed(self, _text: str) -> None:
        words = self.words()
        self.rows.blockSignals(True)
        for i, f in enumerate(self.found):
            self.rows.item(i).setText(row_words(self.m, f, words, self.today))
        self.rows.blockSignals(False)
        why = topic_rename.problem(words)
        self.problem.setText(why)
        self.problem.setVisible(bool(why) and bool(self.box.currentText()))  # an empty box says nothing until Rename's tried
        self._sync_button()

    def _sync_button(self) -> None:
        words = self.words()
        self.rename_button.setEnabled(not topic_rename.problem(words) and any(f.words != words for f in self.chosen()))


def run(browse: BrowseWindow, host: FileHost, task_id: str | None, state: PageState, anchor: str,
        after: Callable[[], None] | None = None) -> bool:
    """Rename topic… on the topic ``anchor`` names in ``task_id``'s All notes By topic (as ``state`` draws it): the preview,
    then the change, said with Undo; ``after`` draws the page again, keeping its place, after each. True when something
    changed."""
    redraw = after or (lambda: None)
    browse.save_open_notes()  # typing not yet saved goes first, so the pages are read as they are
    m = browse.model()
    if not task_id or task_id not in m.tasks:
        return False
    g = topics.by_topic(m, task_id, browse.pages().trim(), state.stop_at_projects)  # as All notes drew it, so the rows match
    hit = topic_rename.topic_at(g, anchor)
    if hit is None:
        host.say("That topic isn't in All notes any more.", error=True)
        return False
    topic, _level = hit
    found = topic_rename.headings(m, topic_rename.scope(m, task_id, state.stop_at_projects), topic.key)
    if not found:
        host.say(f"No heading reads {topic.words} on these pages any more.", error=True)
        return False
    dialog = RenameTopicDialog(host.top, m, topic, found, others(g, topic), browse.today())
    if not browse.run_dialog(dialog):
        return False
    chosen, words = dialog.chosen(), dialog.words()
    if not chosen:
        host.say("Nothing ticked, so nothing changed.")
        return False
    conn, ctx = browse.conn, browse.ctx
    done = host.do(lambda: topic_rename.rename(conn, ctx.data_root, ctx.fs, chosen, words, browse._now()))
    if not isinstance(done, tuple):
        return False
    out, undo = done
    undone: list[bool] = []

    def back() -> None:
        if not undone:
            undone.append(True)
            host.do(lambda: edits.undo_tidy_notes(conn, ctx.data_root, ctx.fs, undo, browse._now()))
            redraw()

    message = out.message + (" Problems: " + " ".join(out.problems) if out.problems else "")
    if undo:
        host.say_undo(message, back)
    else:
        host.say(message)
    redraw()
    return True
