"""Suggested people… (release 5.320, the design workspace's ``docs/mods/email-people-plan.md``, decisions 1571 to 1580): the
People view's button and the command palette's line open this window, and ``PeopleRun`` reads the saved emails for it.

The window lists the people on captured emails who aren't on the people list, the most emails first: a tick, the name
(corrected in place), the address, how many emails, the last one's day and what adding does. **Add**, **Same as…** and
**Not a person** act on the ticked lines, or on the selected one when none is ticked. **Show left out** lists those marked
Not a person, with **Bring back**. ``docrepo/email_people.py`` does the work.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from docrepo import edits, email_people, intake
from docrepo.dates import long_date
from docrepo.email_people import Suggestion
from docrepo.people import PeopleError
from docrepo.ui.context import AppContext
from docrepo.ui.look import Help
from docrepo.ui.tokens import C

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: What the command is called, on the People view and in the command palette.
NAME = "Suggested people…"
#: The most lines the list draws; Find reaches the rest.
ROWS = 1000
#: The list's columns: the tick, the name, the address, how many emails, the last one's day, and what adding does.
TICK, NAME_COLUMN, ADDRESS, EMAILS, LAST, WHAT = range(6)
#: The pause between two steps of the reading, so the windows keep answering.
STEP_MS = 50


def count(ctx: AppContext) -> int:
    """How many people are suggested now, worked out again only when docs.db has changed."""
    stamp = (ctx.settings.me, id(ctx.conn), ctx.conn.total_changes, ctx.conn.execute("PRAGMA data_version").fetchone()[0])
    kept = ctx.suggested_people
    if kept is None or kept[0] != stamp:
        kept = ctx.suggested_people = (stamp, len(email_people.suggestions(ctx.conn, ctx.model(), ctx.settings.me)))
    return kept[1]


def named(n: int) -> str:
    """The People view's button: "Suggested people (6)…", or its name alone with nobody to suggest."""
    return f"Suggested people ({n:,})…" if n else NAME


class _NameOnly(QStyledItemDelegate):
    """Only the name is edited in place."""

    def createEditor(self, parent: QWidget, option: object, index: QModelIndex) -> QWidget | None:
        return super().createEditor(parent, option, index) if index.column() == NAME_COLUMN else None


class SuggestedPeopleDialog(QDialog):
    """The window. ``outcomes`` is what was done in it, for the status line; ``changed`` whether the people list did."""

    def __init__(self, parent: QWidget | None, ctx: AppContext) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Suggested people")
        self.setStyleSheet(f"QDialog {{ background: {C.content}; }} QLabel#error {{ background: {C.critical_bg}; color: {C.critical}; "
                           f"padding: 6px 10px; }} QLabel#sub {{ color: {C.text2}; }}")
        self.resize(900, 600)
        self.found: list[Suggestion] = []
        self.ticked: set[str] = set()
        self.names: dict[str, str] = {}  # names corrected here, kept while the list is drawn again
        self.outcomes: list[str] = []
        self.changed = False
        self._filling = False
        self._build()
        self.load()

    # ---- building ----
    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.addWidget(Help("The people on the emails you've captured who aren't on your people list, by address, then by name. Nobody is "
                           "added until you say so. Double-click a name to correct it first."))
        top = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a name or an address")
        self.find.setAccessibleName("Find")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _: self._show())
        self.show_left = QCheckBox("Show left out")
        self.show_left.setToolTip("Those you marked Not a person, to bring back")
        self.show_left.toggled.connect(lambda _: self._switched())
        top.addWidget(self.find, 1)
        top.addWidget(self.show_left)
        lay.addLayout(top)
        self.summary = QLabel(objectName="sub")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self._build_lines(lay)
        self.said = QLabel(objectName="sub")
        self.said.setWordWrap(True)
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        self.said.hide()
        lay.addWidget(self.said)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.hide()
        lay.addWidget(self.error)
        self._build_buttons(lay)

    def _build_lines(self, lay: QVBoxLayout) -> None:
        self.lines = QTreeWidget()
        self.lines.setAccessibleName("Suggested people")
        self.lines.setRootIsDecorated(False)
        self.lines.setUniformRowHeights(True)
        self.lines.setHeaderLabels(["", "Name", "Email address", "Emails", "Last email", "Adding it"])
        self.lines.setItemDelegate(_NameOnly(self.lines))
        self.lines.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        h = self.lines.header()
        h.setStretchLastSection(True)
        h.setSectionResizeMode(TICK, QHeaderView.ResizeMode.ResizeToContents)
        for column, width in ((NAME_COLUMN, 210), (ADDRESS, 260), (EMAILS, 60), (LAST, 100)):
            h.resizeSection(column, width)
        self.lines.itemChanged.connect(self._item_changed)
        self.lines.currentItemChanged.connect(lambda *_: self._count())
        lay.addWidget(self.lines, 1)

    def _build_buttons(self, lay: QVBoxLayout) -> None:
        row = QHBoxLayout()
        self.ticked_words = QLabel(objectName="sub")
        self.not_button = QPushButton("Not a person")
        self.not_button.setToolTip("A group's address or a shared mailbox: not suggested again")
        self.not_button.clicked.connect(self.not_a_person)
        self.same_button = QPushButton("Same as…")
        self.same_button.setToolTip("Someone already on the list: the name becomes their alias")
        self.same_button.clicked.connect(self.same_as)
        self.back_button = QPushButton("Bring back")
        self.back_button.setToolTip("Suggest it again")
        self.back_button.clicked.connect(self.put_back)
        self.back_button.hide()
        self.add_button = QPushButton("Add", objectName="primary")
        self.add_button.clicked.connect(self.add)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        for b in (self.not_button, self.same_button, self.back_button, close, self.add_button):
            b.setAutoDefault(False)  # Enter in Find, or ending a name's edit, never adds anyone
        row.addWidget(self.ticked_words)
        row.addStretch()
        for b in (self.not_button, self.same_button, self.back_button, close, self.add_button):
            row.addWidget(b)
        lay.addLayout(row)

    # ---- the lines ----
    def load(self) -> None:
        """Read the list again, keeping the ticks and the corrected names of the lines still there."""
        left = self.show_left.isChecked()
        self.found = email_people.left_out(self.ctx.conn) if left else email_people.suggestions(
            self.ctx.conn, self.ctx.model(), self.ctx.settings.me)
        self.ticked &= {s.key for s in self.found}
        for s in self.found:
            s.name = self.names.get(s.key, s.name)
        for b in (self.not_button, self.same_button, self.add_button):
            b.setVisible(not left)
        self.back_button.setVisible(left)
        self._show()

    def _switched(self) -> None:
        self.ticked.clear()
        self._say("")
        self.load()

    def shown(self) -> list[Suggestion]:
        """The lines Find leaves."""
        words = self.find.text().casefold().split()
        return [s for s in self.found if all(w in f"{s.name} {s.address} {' '.join(s.names)}".casefold() for w in words)]

    def _show(self) -> None:
        rows = self.shown()
        today = self.ctx.now().date()
        self._filling = True
        current = self.current_key()
        self.lines.clear()
        for s in rows[:ROWS]:
            day = long_date(date.fromisoformat(s.last), today) if s.last else ""
            what = "Marked Not a person" if self.show_left.isChecked() else s.words()
            item = QTreeWidgetItem(["", s.name, s.address or "–", str(s.emails), day, what])
            item.setData(TICK, Qt.ItemDataRole.UserRole, s.key)
            flags = item.flags() | Qt.ItemFlag.ItemIsUserCheckable
            if s.person is None and not self.show_left.isChecked():
                flags |= Qt.ItemFlag.ItemIsEditable
            item.setFlags(flags)
            item.setCheckState(TICK, Qt.CheckState.Checked if s.key in self.ticked else Qt.CheckState.Unchecked)
            item.setTextAlignment(EMAILS, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setForeground(WHAT, QBrush(QColor(C.text2)))
            also = [n for n in s.names if n != s.name]
            item.setToolTip(NAME_COLUMN, "On your emails as " + ", ".join(also[:5]) if also else s.name)
            item.setToolTip(ADDRESS, s.address)
            self.lines.addTopLevelItem(item)
            if s.key == current:
                self.lines.setCurrentItem(item)
        self._filling = False
        self.summary.setText(self._summary(len(rows)))
        self._count()

    def _summary(self, n: int) -> str:
        if self.show_left.isChecked():
            words = f"{n:,} left out." if n else "Nobody is left out."
        elif n:
            words = f"{n:,} on your emails who {'isn’t' if n == 1 else 'aren’t'} on your list, or {'has' if n == 1 else 'have'} no address there."
        else:
            words = "Nobody matches." if self.found else "Nobody to suggest: everyone on your captured emails is on your list or answered."
        if n > ROWS:
            words += f" The first {ROWS:,} are shown; Find reaches the rest."
        waiting = email_people.unread(self.ctx.conn)
        if waiting:
            words += f" {waiting:,} captured email{'s' if waiting != 1 else ''} still to be read, while the computer is idle."
        return words

    def _item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._filling:
            return
        key = item.data(TICK, Qt.ItemDataRole.UserRole)
        if column == TICK:
            (self.ticked.add if item.checkState(TICK) == Qt.CheckState.Checked else self.ticked.discard)(key)
        elif column == NAME_COLUMN:
            s = next(x for x in self.found if x.key == key)
            name = email_people.clean_name(item.text(NAME_COLUMN))
            if name:
                s.name = self.names[key] = name
            self._filling = True
            item.setText(NAME_COLUMN, s.name)  # as kept, or as it was when it was cleared
            self._filling = False
        self._count()

    def current_key(self) -> str | None:
        item = self.lines.currentItem()
        return item.data(TICK, Qt.ItemDataRole.UserRole) if item is not None else None

    def chosen(self) -> list[Suggestion]:
        """What a button acts on: the ticked lines, those Find hides too, or the selected one when none is ticked."""
        if self.ticked:
            return [s for s in self.found if s.key in self.ticked]
        key = self.current_key()
        return [s for s in self.found if s.key == key]

    def _count(self) -> None:
        n = len(self.ticked)
        hidden = len(self.ticked - {s.key for s in self.shown()[:ROWS]})
        self.ticked_words.setText(f"{n} ticked" + (f", {hidden} of them not shown" if hidden else "") if n else "")
        for b in (self.add_button, self.same_button, self.not_button, self.back_button):
            b.setEnabled(bool(self.chosen()))
        self.add_button.setText(f"Add {n}" if n else "Add")

    # ---- the answers ----
    def _say(self, words: str, problem: bool = False) -> None:
        for label, text in ((self.said, "" if problem else words), (self.error, words if problem else "")):
            label.setText(text)
            label.setVisible(bool(text))

    def _do(self, change: Callable[[], str], people: bool = True) -> None:
        """Make a change, say what it did, and draw the list again."""
        try:
            words = change()
        except (PeopleError, sqlite3.Error) as e:
            self._say(f"Nothing was changed: {e}", problem=True)
            return
        self.ticked.clear()
        self.changed = self.changed or people
        self.outcomes.append(words)
        self.load()
        self._say(words)

    def add(self) -> None:
        chosen = self.chosen()
        if chosen:
            self._do(lambda: email_people.add(self.ctx.conn, chosen, self.ctx.now()).words())

    def same_as(self) -> None:
        chosen = self.chosen()
        listed = {p.name if n == 1 else f"{p.name} ({p.id})": p.id
                  for active in [self.ctx.model().active_people()] for p in active for n in [sum(x.name == p.name for x in active)]}
        if not chosen or not listed:
            return
        label = chosen[0].name if len(chosen) == 1 else f"These {len(chosen)}"
        value = self.choose_person(sorted(listed, key=str.casefold), label)
        if not value or not value.strip():
            return
        pid = next((v for k, v in listed.items() if k.casefold() == value.strip().casefold()), None)
        if pid is None:
            self._say(f"{value.strip()} isn't on your people list. Pick someone from it.", problem=True)
            return

        def change() -> str:
            email_people.same_as(self.ctx.conn, chosen, pid, self.ctx.now())
            return f"{label} {'is' if len(chosen) == 1 else 'are'} {self.ctx.model().person_name(pid)}."
        self._do(change)

    def choose_person(self, names: list[str], label: str) -> str | None:
        """Someone on the people list, picked or typed. Tests replace it."""
        value, ok = QInputDialog.getItem(self, "Same as", f"{label} {'are' if label.startswith('These ') else 'is'} the same as:", names, 0, True)
        return value if ok else None

    def not_a_person(self) -> None:
        chosen = self.chosen()

        def change() -> str:
            email_people.not_a_person(self.ctx.conn, chosen, self.ctx.now())
            return f"{chosen[0].name if len(chosen) == 1 else len(chosen)} left out. Show left out has {'it' if len(chosen) == 1 else 'them'}, to bring back."
        if chosen:
            self._do(change, people=False)

    def put_back(self) -> None:
        chosen = self.chosen()

        def change() -> str:
            email_people.put_back(self.ctx.conn, [s.key for s in chosen])
            return f"{chosen[0].name if len(chosen) == 1 else len(chosen)} brought back."
        if chosen:
            self._do(change, people=False)


def run(browse: BrowseWindow) -> None:
    """Suggested people… from the People view or the palette: the window, then the pages when the people list changed, and
    the People view drawn again."""
    dialog = SuggestedPeopleDialog(browse, browse.ctx)
    browse.run_dialog(dialog)
    if not dialog.outcomes:
        return
    out = edits.Outcome(dialog.outcomes[-1] if len(dialog.outcomes) == 1 else "The people list is up to date with your answers.")
    if dialog.changed:
        edits.write_all_pages(browse.conn, browse.ctx.data_root, browse.ctx.fs, browse.ctx.now(), out.problems)
    browse.refresh(render=False)
    if browse.view != "people":
        browse.set_view("people")
    else:
        browse.render_all()
    browse.say(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), bool(out.problems))


class PeopleRun:
    """The app's reading of saved emails for their people (decision 1572). ``later`` runs a step after a short pause;
    ``idle_for`` gives the seconds since the last key or mouse press."""

    def __init__(self, browse: BrowseWindow, later: Callable[[Callable[[], None]], None], idle_for: Callable[[], float]) -> None:
        self.browse = browse
        self.later = later
        self.idle_for = idle_for
        self.running = False
        self.read = 0
        #: Emails whose file couldn't be opened: passed over until DocRepo next starts.
        self.skipped: set[tuple[str, int]] = set()

    def tick(self) -> bool:
        """Start reading when the computer is idle and emails are waiting. True when it started."""
        if self.running or self.idle_for() < intake.IDLE_SECONDS or email_people.unread(self.browse.ctx.conn) <= len(self.skipped):
            return False
        self.running, self.read = True, 0
        self.later(self._step)
        return True

    def _step(self) -> None:
        """Some emails read; then the next step, until none is left or the owner is back (the next minute's tick goes on)."""
        ctx = self.browse.ctx
        n = 0
        try:
            if self.idle_for() >= intake.IDLE_SECONDS:
                n = email_people.read_some(ctx.conn, ctx.data_root, skip=self.skipped)
        except Exception:  # noqa: BLE001 - a background step must never stop the app
            log.exception("reading the people on emails failed")
        self.read += n
        if n:
            self.later(self._step)
            return
        self.running = False
        log.info("people on emails: %d emails read", self.read)
        if self.read and self.browse.isVisible() and self.browse.view == "people":
            self.browse.render_list()  # the button's count
