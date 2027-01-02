"""The meeting workspace's first column, **Screen** (release 5.314; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 6, decisions 1510 to 1514): what to act on, read beside what was said.

``ScreenView`` is the column open: a row for each follow-up, then the decisions, questions and spellings under "Also from
this meeting", in one run the arrow keys go down. A row is its words, the owner's own line in the notes, and each turn it
cites as its speaker and words, about four lines in all, the rest behind More. Enter approves and moves on; Enter on a row
approved takes it back; Up and Down only move; Space is Enter without moving; F2 edits the words; Right and Left open and
shut a row's More. ``ListView`` is the column beside Group: the follow-ups approved as cards to drag, picked and moved by keys
and a menu too, those left out behind a line that brings them back, and + Add a follow-up.

Both only show and ask: the window (``MeetingWorkspace``) changes and keeps. A proposal's words are data, drawn as plain
text. ``PersonPicker`` lists People, for a question's person and a block's owner.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QToolTip, QVBoxLayout, QWidget

from libra import items, meeting_record
from libra.meeting_check import fold
from libra.meeting_groups import OUT
from libra.sort_apply import _n
from libra.ui import tokens
from libra.ui.icons import icon
from libra.ui.meeting_workspace_parts import (
    MIME, Card, CardState, Painted, Scroll, Stack, Words, Wrapped, colour, draw_chip, draw_tick, foot_keys, keys_words,
)
from libra.ui.task_list import TaskList
from libra.ui.task_list import Words as ListWords

if TYPE_CHECKING:
    from libra.ui.meeting_workspace import MeetingWorkspace

#: A row's turns show this many lines in all until More (decision 1511).
TURN_LINES = 4
#: Narrower than this, a row's turns go under its words.
STACKED = 640
CONFLICT = "Your notes and the transcript disagree"
NEEDS_PERSON = "Enter picks who it's for: they aren't someone People has once"
STARTS = "Those in your notes start approved. The rest start left out."
STARTS_TRANSCRIPT = "There are no notes of yours to go by, so they all start left out."
ALSO, ALSO_WORDS = "Also from this meeting", "Decisions, questions and spellings, with the same keys."
ADD = "+ Add a follow-up"
#: What the check found that a row shows some other way, or needn't.
_SHOWN = {meeting_record.NOTE_NOT_FOUND, meeting_record.PERSON_NOT_IN_PEOPLE}
KIND = {"decision": "Decision: ", "question": "Question: ", "spelling": "Spelling: "}


# ---- a person picked ----
class PersonPicker(QFrame):
    """A popup listing People, as the task picker lists tasks: typing narrows it, arrows move, Enter picks, Esc closes.
    ``picked`` sends a person's ID, or "" for the ``none`` row, when it has one."""

    picked = Signal(str)

    def __init__(self, parent: QWidget, people: list[tuple[str, str, str]], none: str = "") -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("taskPicker")
        self.people, self.none = people, none  # each person: (ID, name, the words typing matches)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.search = QLineEdit(placeholderText="Type a name")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.list = TaskList(self)
        self.list.setObjectName("taskPickerList")
        lay.addWidget(self.list)
        self.list.picked.connect(self._chosen)
        self.search.textChanged.connect(self._narrow)
        self.search.installEventFilter(self)
        self._narrow("")

    def _narrow(self, typed: str) -> None:
        key = fold(typed)
        found = [items.Option(name, name, "", pid) for pid, name, words in self.people
                 if not key or any(w.startswith(key) for w in [words, *words.split()])]
        if self.none and not key:
            found.insert(0, items.Option("", self.none, "", ""))
        self.list.show_rows(found or [ListWords("No one in People matches.", heading=False)])
        self.adjustSize()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Down, Qt.Key.Key_Up):
                return self.list.handle_key(key)
        return super().eventFilter(watched, event)

    def _chosen(self, o: items.Option) -> None:
        self.close()
        self.picked.emit(o.ref or "")

    def popup(self, at: QPoint) -> None:
        self.show()
        self.adjustSize()
        screen = QGuiApplication.screenAt(at) or self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(max(area.left(), min(at.x(), area.right() - self.width())),
                  max(area.top(), min(at.y(), area.bottom() - self.height())))
        self.raise_()
        self.search.setFocus()


# ---- a row ----
@dataclass(frozen=True)
class RowState:
    """How a row stands. ``note`` is the owner's line, "" for notes with no line to show, None for none; ``turns`` each
    turn's ID, speaker and words; ``chips`` its cautions; ``lines`` grey lines of its own (where a spelling goes, who a question is
    for); ``more`` what the check found, shown with More."""

    words: str
    kind: str = ""
    approved: bool = False
    note: str | None = None
    chips: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()
    turns: tuple[tuple[str, str, str], ...] = ()
    more: tuple[str, ...] = ()
    still: bool = False


class Row(Painted):
    """A proposal to approve or leave out."""

    def __init__(self, view: ScreenView, row: str, state: RowState) -> None:
        super().__init__()
        self.view, self.row, self.state = view, row, state
        self.current = self.opened = False
        self.editor: QLineEdit | None = None
        self._laid: tuple | None = None
        self._turn_boxes: list[tuple[QRect, str]] = []
        self._more_box = QRect()
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._named()

    def _named(self) -> None:
        s = self.state
        self.setAccessibleName(f"{s.kind}{s.words}. {'Approved' if s.approved else 'Left out'}")

    def show_state(self, state: RowState) -> bool:
        """The row as it stands now; True when its height may have changed."""
        if state == self.state:
            return False
        was, self.state = self.state, state
        self._named()
        self.update()
        if (was.words, was.chips, was.lines, was.note, was.turns, was.more) != (state.words, state.chips, state.lines, state.note, state.turns, state.more):
            self._laid = None
            return True
        return False

    def set_current(self, on: bool) -> None:
        if on != self.current:
            self.current = on
            self.update()

    # -- its layout --
    def _lay(self, width: int) -> tuple:
        key = (width, self.opened, self.view.speaker)
        if self._laid is not None and self._laid[0] == key:
            return self._laid
        s, gap = self.state, tokens.SIZE["mw_gap"]
        left = 20 + 26 + gap
        room = width - left - 20
        stacked = width < STACKED or not s.turns
        wide = room if stacked else int((room - gap) * 5 / 12)
        lead = Wrapped(s.kind.strip(), tokens.ui_font(tokens.CAPTION), wide) if s.kind else None
        words = Wrapped(s.words, tokens.ui_font(tokens.VIEW_TITLE, semibold=True), wide)
        small = tokens.ui_font(tokens.CAPTION)
        notes = None if s.note is None else Wrapped(f"In your notes: “{s.note}”" if s.note else "In your notes", small, wide)
        chips = [Wrapped(c, small, wide - 16) for c in s.chips]
        lines = [Wrapped(x, small, wide) for x in s.lines]
        more = [Wrapped(x, small, wide - 16) for x in s.more] if self.opened else []
        turns_wide = (room if stacked else room - gap - wide) - self.view.speaker - 8
        shown = list(s.turns) if self.opened else list(s.turns[:TURN_LINES])
        turns, cut, free = [], len(shown) < len(s.turns), TURN_LINES
        for i, (tid, who, said) in enumerate(shown):
            limit = None if self.opened else max(1, free - (len(shown) - i - 1))
            laid = Wrapped(said, tokens.ui_font(tokens.BODY), turns_wide, limit)
            cut = cut or laid.cut
            free -= len(laid.lines)
            turns.append((tid, who, laid))
        link = "Less" if self.opened else "More" if cut or s.more else ""
        tall_left = (lead.height if lead else 0) + words.height + (notes.height + 3 if notes else 0) + sum(c.height + 11 for c in chips) \
            + sum(x.height + 3 for x in lines) + sum(m.height + 11 for m in more)
        tall_right = sum(t[2].height + 1 for t in turns) + (words.step if link else 0)
        inner = tall_left + (tall_right + 6 if tall_right else 0) if stacked else max(tall_left, tall_right)
        self._laid = (key, stacked, left, wide, lead, words, notes, chips, lines, more, turns, link, tall_left, max(inner, 22) + 25)
        return self._laid

    def height_for(self, width: int) -> int:
        return self._lay(width)[-1]

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        s, size = self.state, tokens.SIZE
        _key, stacked, left, wide, lead, words, notes, chips, lines, more, turns, link, tall_left, _h = self._lay(self.width())
        p = QPainter(self)
        if self.current:
            p.fillRect(self.rect(), colour("selected"))
            p.fillRect(0, 0, 3, self.height(), tokens.mark_fill(QRectF(0, 0, 3, self.height()), down=True))
        elif self.underMouse():
            p.fillRect(self.rect(), colour("hover"))
        draw_tick(p, self._tick_box(), s.approved, not s.still)
        y = 12
        if lead is not None:
            y = lead.draw(p, left, y, colour("text2"))
        if self.editor is None:
            words.draw(p, left, y, colour("text" if s.approved else "text2"))
        self._words_box = QRect(left, y, wide, words.height)
        y += words.height
        if notes is not None:
            y = notes.draw(p, left, y + 3, colour("text2"))
        for c in chips:
            y = draw_chip(p, c, left, y + 5, "caution", "caution_bg")
        for x in lines:
            y = x.draw(p, left, y + 3, colour("text2"))
        for m in more:
            y = draw_chip(p, m, left, y + 5, "caution", "caution_bg")
        x, y = (left, 12 + tall_left + 6) if stacked else (left + wide + size["mw_gap"], 12)
        self._turn_boxes = []
        name = tokens.ui_font(tokens.CAPTION, semibold=True)
        for tid, who, said in turns:
            speaker = Wrapped(who, name, self.view.speaker, 1)
            speaker.draw(p, x, y + (said.metrics.ascent() - speaker.metrics.ascent()), colour("text2"))
            under = said.draw(p, x + self.view.speaker + 8, y, colour("text"))
            self._turn_boxes.append((QRect(x, y, self.width() - x - 20, under - y), tid))
            y = under + 1
        self._more_box = QRect()
        if link:
            fm = Wrapped(link, tokens.ui_font(tokens.CAPTION), 200)
            self._more_box = QRect(x + self.view.speaker + 8 if turns else left, y, fm.metrics.horizontalAdvance(link) + 4, fm.height)
            fm.draw(p, self._more_box.x(), y, colour("accent"))
        p.fillRect(0, self.height() - 1, self.width(), 1, colour("stroke"))
        p.end()

    def _tick_box(self) -> QRect:
        return QRect(20, 13, tokens.SIZE["mw_tick"], tokens.SIZE["mw_tick"])

    def words_box(self) -> QRect:
        lead = self._lay(self.width())[4]
        return QRect(self._lay(self.width())[2], 12 + (lead.height if lead else 0), self._lay(self.width())[3], self._lay(self.width())[5].height)

    def can_open(self) -> bool:
        """Whether More has anything to show, or Less anything to put away."""
        return bool(self._lay(self.width())[11])

    # -- the mouse --
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        at = event.position().toPoint()
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        event.accept()
        self.view.go_to(self.row)
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            turn = self.turn_at(at)
            if turn:
                self.view.win.open_turn(turn)
        elif self._more_box.contains(at):
            self.view.open_more(self.row, not self.opened)
        elif self._tick_box().adjusted(-8, -8, 8, 8).contains(at):
            self.view.toggle(self.row)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.words_box().contains(event.position().toPoint()):
            self.view.edit(self.row)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        at = event.position().toPoint()
        hand = self._more_box.contains(at) or self._tick_box().contains(at) and not self.state.still
        self.setCursor(Qt.CursorShape.PointingHandCursor if hand else Qt.CursorShape.ArrowCursor)

    def turn_at(self, at: QPoint) -> str:
        return next((tid for box, tid in self._turn_boxes if box.contains(at)), "")

    def event(self, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.ToolTip:
            turn = self.turn_at(event.pos())
            QToolTip.showText(event.globalPos(), self.view.win.turn_tip(turn) if turn else "", self)
            return True
        return super().event(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.view.go_to(self.row)
        self.view.show_menu(self.row, event.globalPos())


class ScreenView(QWidget):
    """Screen, open."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__()
        self.win = win
        self.rows: dict[str, Row] = {}
        self.current: str | None = None
        self.speaker = tokens.SIZE["mw_speaker"]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.stack = Stack()
        self.scroll = Scroll(self.stack)
        lay.addWidget(self.scroll, 1)
        foot = QFrame(objectName="mwFoot")
        line = QHBoxLayout(foot)
        line.setContentsMargins(20, 10, 20, 10)
        line.setSpacing(14)
        said = QVBoxLayout()
        said.setSpacing(2)
        self.counts = QLabel(objectName="mwWho")
        self.counts.setTextFormat(Qt.TextFormat.PlainText)
        self.counts.setWordWrap(True)
        said.addWidget(self.counts)
        self.keys = foot_keys("")
        said.addWidget(self.keys)
        line.addLayout(said, 1)
        self.group_button = QPushButton("Group them", objectName="primary")
        self.group_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.group_button.setToolTip("Ctrl+Enter")
        self.group_button.clicked.connect(lambda _=False: win.open_column("group"))
        line.addWidget(self.group_button)
        lay.addWidget(foot)
        self.added = AddLine(win)
        self.lead = Words("", "")

    # ---- what it shows ----
    def order(self) -> list[str]:
        g = self.win.groups
        return [*g.order(), *g.others] if g is not None else []

    def build(self) -> None:
        """Every row made again: a file read, or its tasks made or taken back."""
        g, run = self.win.groups, self.win.run
        assert g is not None and run is not None
        self.speaker = self._speakers()
        self.rows = {x: Row(self, x, self.state_of(x)) for x in self.order()}
        ups = len(g.follow_ups)
        self.lead = Words(_n(ups, "follow-up"), STARTS if run.context.has_notes else STARTS_TRANSCRIPT)
        self.added = AddLine(self.win)
        self.added.setVisible(not self.win.still())
        self._stack_items()
        if self.current not in self.rows:
            self.current = next(iter(self.rows), None)
        if self.current is not None:
            self.rows[self.current].set_current(True)
        self.refresh()

    def _stack_items(self) -> None:
        g = self.win.groups
        assert g is not None
        out: list[QWidget] = [self.lead, *(self.rows[x] for x in g.order())]
        if not self.win.still():
            out.append(self.added)
        if g.others:
            out += [Words(ALSO, ALSO_WORDS, (20, 20, 20, 6)), *(self.rows[x] for x in g.others)]
        stopped = self.win.stopped_words()
        if stopped:
            self.stopped = Fold(self, *stopped)
            out.append(self.stopped)
        self.stack.set_items(out)

    def _speakers(self) -> int:
        """The speakers' column: as wide as the longest name it shows needs, within its limits."""
        fm = Wrapped("", tokens.ui_font(tokens.CAPTION, semibold=True), 100).metrics
        names = {who for x in self.order() for _t, who, _w in self.turns_of(x)}
        return min(tokens.SIZE["mw_speaker_max"], max([tokens.SIZE["mw_speaker"], *(fm.horizontalAdvance(n) + 2 for n in names)]))

    def turns_of(self, row: str) -> tuple[tuple[str, str, str], ...]:
        g = self.win.groups
        assert g is not None
        found = [self.win.turns.get(c.upper()) for c in g.proposal(row).cites if c.upper() != "N"]
        return tuple((t.id, t.speaker or "", " ".join(t.text.split())) for t in found if t is not None)

    def state_of(self, row: str) -> RowState:
        g = self.win.groups
        assert g is not None
        p, c = g.proposal(row), g.choice(row)
        chips, lines = [], []
        if p.source == "conflict":
            chips.append(CONFLICT)
        if p.kind == "question":
            who = (p.person_id if c.person is None else c.person) or ""
            if g.needs_person(row):
                chips.append(NEEDS_PERSON)
            else:
                lines.append(f"For {g.model.person_name(who)}, on their agenda")
        elif p.kind == "spelling":
            lines += self.win.spelling_goes(row)
        note = p.note if p.note else "" if "N" in [x.upper() for x in p.cites] else None
        return RowState(g.words(row), KIND.get(p.kind, ""), g.approved(row), note, tuple(chips), tuple(lines), self.turns_of(row),
                        tuple(self.win.warnings_of(row, _SHOWN)), self.win.still())

    def refresh_row(self, row: str) -> None:
        w = self.rows.get(row)
        if w is not None and w.show_state(self.state_of(row)):
            self.stack.refit(w)

    def refresh(self) -> None:
        """The counts and the foot; and each row that isn't as it was."""
        for x in self.rows:
            self.refresh_row(x)
        self.show_counts()

    def show_counts(self) -> None:
        g, still = self.win.groups, self.win.still()
        assert g is not None
        self.counts.setText(self.win.still_words() if still else g.counts_words())
        self.keys.setText("" if still else keys_words(("Enter", "approve, and on to the next"), ("↓", "leave it, and on"), ("↑", "back"),
                                                      ("F2", "edit the words")))
        self.keys.setVisible(not still)
        self.group_button.setVisible(not still)

    # ---- moving ----
    def go_to(self, row: str | None) -> None:
        if row is None or row not in self.rows:
            return
        if self.current != row:
            self.end_edit()
            if self.current in self.rows:
                self.rows[self.current].set_current(False)
            self.current = row
        self.rows[row].set_current(True)
        self.scroll.reveal(self.rows[row])

    def step(self, by: int) -> None:
        order = self.order()
        if not order:
            return
        at = order.index(self.current) if self.current in order else 0
        at = max(0, min(len(order) - 1, at + by))
        self.go_to(order[at])
        if at == 0 and by < 0:
            self.scroll.verticalScrollBar().setValue(0)  # the head over the first row

    def toggle(self, row: str, on: bool = False) -> bool:
        """Approve a row, or take it back; ``on``: approving moves to the next. A question for no one asks who first."""
        g = self.win.groups
        if g is None or self.win.still():
            return False
        want = not g.approved(row)
        if want and g.needs_person(row):
            self.pick_person(row, on)
            return False
        self.win.approve(row, want)
        if want and on:
            self.step(1)
        return True

    def pick_person(self, row: str, on: bool = False) -> PersonPicker:
        picker = PersonPicker(self.win, self.win.person_rows())
        w = self.rows[row]

        def picked(pid: str) -> None:
            self.win.set_person(row, pid)
            self.win.approve(row, True)
            if on:
                self.step(1)

        picker.picked.connect(picked)
        self.win.popup = picker
        picker.popup(w.mapToGlobal(QPoint(w.words_box().x(), w.height())))
        return picker

    def open_more(self, row: str, on: bool) -> None:
        w = self.rows[row]
        if w.opened != on and (not on or w.can_open()):
            w.opened = on
            w._laid = None
            w.update()
            self.stack.refit(w)
            self.scroll.reveal(w)

    # ---- editing the words ----
    def edit(self, row: str) -> QLineEdit | None:
        """F2: the words in a box where they stand; Enter or leaving it keeps them, Esc puts them back."""
        g = self.win.groups
        if g is None or self.win.still() or row not in self.rows:
            return None
        self.go_to(row)
        w = self.rows[row]
        if w.editor is not None:
            return w.editor
        box = w.words_box()
        w.editor = edit = QLineEdit(w)
        p, c = g.proposal(row), g.choice(row)
        edit.setText((p.term if c.term is None else c.term) if p.kind == "spelling" else g.words(row))
        edit.setAccessibleName("The term" if p.kind == "spelling" else "The words")
        edit.setGeometry(box.x() - 9, max(2, box.y() - 6), box.width() + 9, tokens.FIELD)
        edit.show()
        edit.setFocus()
        edit.selectAll()
        edit.installEventFilter(self)
        w.update()
        return edit

    def end_edit(self, keep: bool = True) -> None:
        w = next((r for r in self.rows.values() if r.editor is not None), None)
        if w is None:
            return
        edit, w.editor = w.editor, None
        assert edit is not None
        text = " ".join(edit.text().split())
        had = edit.hasFocus()
        edit.removeEventFilter(self)
        edit.hide()
        edit.deleteLater()
        if keep and text:
            self.win.set_words(w.row, text)
        w.update()
        if had:
            self.win.setFocus()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape) and not event.modifiers():
            self.end_edit(event.key() != Qt.Key.Key_Escape)
            return True
        if event.type() == QEvent.Type.FocusOut and event.reason() != Qt.FocusReason.PopupFocusReason:
            self.end_edit()
        return super().eventFilter(watched, event)

    # ---- its menu and keys ----
    def menu_of(self, row: str) -> QMenu:
        g = self.win.groups
        assert g is not None
        menu = QMenu(self)
        if not self.win.still():
            menu.addAction("Leave it out" if g.approved(row) else "Approve it", lambda: self.toggle(row))
            menu.addAction("Edit the term" if g.proposal(row).kind == "spelling" else "Edit the words", lambda: self.edit(row))
            if g.proposal(row).kind == "question":
                menu.addAction("Pick who it's for…", lambda: self.pick_person(row))
        if self.turns_of(row):
            menu.addAction("Show it in the transcript", lambda: self.win.open_turn(self.turns_of(row)[0][0]))
        return menu

    def show_menu(self, row: str, at: QPoint) -> None:
        menu = self.menu_of(row)
        if menu.actions():
            self.win.run_menu(menu, at)

    def key(self, event) -> bool:
        """A key pressed with no box being typed in; True when it was Screen's."""
        key, mods = event.key(), event.modifiers()
        if mods & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step(-1 if key == Qt.Key.Key_Up else 1)
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            self.step(-len(self.rows) if key == Qt.Key.Key_Home else len(self.rows))
        elif self.current is None:
            return False
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.toggle(self.current, on=True)
        elif key == Qt.Key.Key_Space:
            self.toggle(self.current)
        elif key == Qt.Key.Key_F2:
            self.edit(self.current)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Left):
            self.open_more(self.current, key == Qt.Key.Key_Right)
        elif key == Qt.Key.Key_Menu:
            w = self.rows[self.current]
            self.show_menu(self.current, w.mapToGlobal(QPoint(w.words_box().x(), w.height())))
        else:
            return False
        return True


class Fold(Painted):
    """What the check stopped, a closed line at the end: how many, and with a click each one's place and why."""

    def __init__(self, view: ScreenView, lead: str, lines: Sequence[str]) -> None:
        super().__init__()
        self.view, self.lead, self.lines, self.opened = view, lead, list(lines), False
        self.setAccessibleName(lead)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _laid(self, width: int) -> list[Wrapped]:
        font = tokens.ui_font(tokens.CAPTION)
        return [Wrapped(self.lead, font, width - 60), *([Wrapped(x, font, width - 60) for x in self.lines] if self.opened else [])]

    def height_for(self, width: int) -> int:
        return 24 + sum(x.height + 3 for x in self._laid(width))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p, y = QPainter(self), 14
        for i, x in enumerate(self._laid(self.width())):
            if not i:
                icon("chevron-down" if self.opened else "chevron-right", size=14).paint(p, QRect(20, y + (x.step - 14) // 2, 14, 14))
            y = x.draw(p, 40, y, colour("text2")) + 3
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.opened = not self.opened
        self.update()
        self.view.stack.refit(self)


# ---- the list beside Group ----
class AddLine(QLineEdit):
    """+ Add a follow-up (decision 1480): its words typed, Enter adds it, approved."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__(placeholderText=ADD)
        self.win = win
        self.setObjectName("mwAdd")
        self.setAccessibleName("Add a follow-up")
        self.returnPressed.connect(self.add)

    def add(self) -> None:
        text = self.text().strip()
        if text:
            self.clear()
            self.win.add_follow_up(text)

    def sizeHint(self):  # noqa: N802 - Qt's name
        hint = super().sizeHint()
        hint.setHeight(tokens.FIELD)
        return hint


class LeftOut(Painted):
    """A follow-up left out, with Bring back."""

    def __init__(self, win: MeetingWorkspace, row: str, words: str) -> None:
        super().__init__()
        self.win, self.row, self.words = win, row, words
        self.setAccessibleName(f"Left out: {words}. Bring back")

    def _laid(self, width: int) -> Wrapped:
        return Wrapped(self.words, tokens.ui_font(tokens.BODY), width - 20, 4)

    def height_for(self, width: int) -> int:
        return self._laid(width).height + 8 + tokens.SIZE["control_s"] + 4

    def link(self) -> QRect:
        fm = Wrapped("", tokens.ui_font(tokens.CAPTION, semibold=True), 100).metrics
        return QRect(10, self.height() - tokens.SIZE["control_s"] - 2, fm.horizontalAdvance("Bring back") + 4, tokens.SIZE["control_s"])

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setPen(colour("stroke"))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), tokens.RADIUS, tokens.RADIUS)
        self._laid(self.width()).draw(p, 10, 7, colour("text2"))
        p.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
        p.setPen(colour("accent"))
        p.drawText(self.link(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Bring back")
        p.end()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.link().contains(event.position().toPoint()) else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.link().contains(event.position().toPoint()):
            self.win.approve(self.row, True)


class ListView(QFrame):
    """Screen as a list, beside Group: the follow-ups approved, each with its block's number once it's in one."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__(objectName="mwTray")
        self.win = win
        self.show_left = False
        self.cards: dict[str, Card] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = Stack(7, (14, 6, 14, 14))
        self.scroll = Scroll(self.stack)
        lay.addWidget(self.scroll)
        self.hint = Words("", "", (0, 2, 0, 4))
        self.add_line = AddLine(win)
        self.left_button = QPushButton(objectName="mwText")
        self.left_button.clicked.connect(lambda _=False: self.toggle_left())
        self._built: tuple | None = None
        self.setAcceptDrops(True)

    def state_of(self, row: str) -> CardState:
        win, g = self.win, self.win.groups
        assert g is not None
        b = g.holding(row)
        return CardState(g.words(row), g.model.person_name(g.owner(row)) if g.owner(row) else "No owner", g.number(b) if b else 0,
                         row in win.picked, row == win.cursor and not win.still(), win.still())

    def hint_words(self) -> str:
        g = self.win.groups
        assert g is not None
        if self.win.still():
            return "Approved, and now in tasks."
        if not g.ready():
            return "Nothing is approved yet. Approve follow-ups in Screen, or bring one back below."
        loose = len(g.loose())
        if not loose:
            return "All of them are in a task."
        return "Drag these into Group." + (f" {loose:,} not in a task yet." if g.ws.blocks else "")

    def refresh(self) -> None:
        """Each card that isn't as it was; the list made again only when who's in it changed."""
        g, still = self.win.groups, self.win.still()
        assert g is not None
        left = [] if still else g.left_out()
        built = (tuple(g.ready()), tuple(left) if self.show_left else len(left), still)
        if built == self._built:
            self.stack.refit(self.hint) if self.hint.set_words("", self.hint_words()) else None
            for x, card in self.cards.items():
                if card.show_state(self.state_of(x)):
                    self.stack.refit(card)
            return
        self._built = built
        self.hint.set_words("", self.hint_words())
        cards = {}
        for x in g.ready():
            card = self.cards.get(x)
            if card is None:
                card = Card(self.win, x, self.state_of(x), "list")
            else:
                card.show_state(self.state_of(x))
            cards[x] = card
        self.cards = cards
        out: list[QWidget] = [self.hint, *cards.values()]
        if not still:
            out.append(self.add_line)
            if left:
                self.left_button.setText(f"{'Hide' if self.show_left else 'Show'} the {len(left):,} left out")
                out.append(self.left_button)
                if self.show_left:
                    out += [LeftOut(self.win, x, g.words(x)) for x in left]
        for w in (self.add_line, self.left_button):  # kept, not made again: put aside when they aren't shown
            if w not in out and w in self.stack.items:
                self.stack.items.remove(w)
                w.hide()
        self.stack.set_items(out)

    def toggle_left(self) -> None:
        self.show_left = not self.show_left
        self.refresh()

    # a follow-up dropped here leaves its task (1517)
    def _takes(self, event) -> bool:
        g, dragging = self.win.groups, self.win.dragging
        return bool(event.mimeData().hasFormat(MIME) and dragging and g is not None and any(g.holding(x) for x in dragging))

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.mimeData().hasFormat(MIME):
            self.scroll.edge(self.scroll.viewport().mapFrom(self, event.position().toPoint()))
        event.setAccepted(self._takes(event))

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._takes(event):
            self.win.drop_on(OUT)
            event.acceptProposedAction()

