"""The meeting workspace's second column, **Group** (release 5.314; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 6, decisions 1515 to 1520): the follow-ups approved joined into the tasks
to be made.

``GroupView`` shows a **block** for each task: its number, its name, its follow-ups as cards, Owner, Due, Under and its notes,
each as it stands until the owner changes it. A follow-up is dragged onto a block or onto "Drop here for a new task"; the keys
1 to 9, N and Backspace and each card's menu do the same. Under is the capture window's item box (``TaskBox``), so new parent
tasks are typed in it, as deep as wanted, and offered to the other blocks. **Make tasks** makes everything in one step; after
it the column lists what was made, with Undo.

The blocks' rules are ``docrepo.meeting_groups``; the window (``MeetingWorkspace``) changes and keeps. Only a block that isn't
as it was is drawn again.
"""
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy, QStackedLayout, QVBoxLayout, QWidget,
)

from docrepo import items
from docrepo.meeting_check import fold
from docrepo.meeting_file import TOP
from docrepo.meeting_groups import NEW, Block, GroupError
from docrepo.sort_apply import day_words
from docrepo.ui import tokens
from docrepo.ui.due_edit import DueEdit
from docrepo.ui.icons import set_fold
from docrepo.ui.meeting_workspace_parts import (
    MIME, Card, CardState, Field, MadeRow, Painted, Scroll, Stack, Words, Wrapped, colour, draw_chip, foot_keys, keys_words,
)
from docrepo.ui.task_box import TaskBox
from docrepo.ui.workspace_screen import PersonPicker

if TYPE_CHECKING:
    from docrepo.ui.meeting_workspace import MeetingWorkspace

#: Under this width of the window, the blocks go in one column (decision 1521).
ONE_COLUMN = 760
NO_OWNER, NO_PARENT = "No owner", "No parent"
SUGGESTED = "Suggested: same parent, no clash of owner"
NOTES, NOTES_YOURS = "Notes, filled from its follow-ups", "Notes, as you've written them"
MADE_BY = "made by Make tasks"
HERE = "New, in another task here"
FIND = "Find a task, or type a new one"
START, DROP = "Drag a follow-up here to start a task", "Drop here for a new task"
KEYS = (("Click", "pick, Shift for a run"), ("1", "to 9 send to that task"), ("N", "new task"), ("Backspace", "remove"), ("F2", "name it"))
EACH = "Follow-ups not in a task become a task each."


def due_words(iso: str, today: date) -> str:
    """A Due as its field shows it: "Thu 24 Dec", with its year when it isn't this one."""
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return day_words(d) + (f" {d.year}" if d.year != today.year else "")


class _Due(DueEdit):
    """The Due typed in words; it says the day it reads only while that isn't what's typed."""

    filled = ""

    def _read(self, text: str) -> tuple[bool, str]:
        return (True, "") if text == self.filled else super()._read(text)

    def fill(self, words: str) -> None:
        self.filled = words
        if self.text() != words:
            self.setText(words)
        else:
            self._reread(words)


class _Notes(QPlainTextEdit):
    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.ignore()  # the window's: Make tasks
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.block.commit()

    block: BlockFrame


class _Remark(Painted):
    """A block's caution, on its tint."""

    def __init__(self) -> None:
        super().__init__()
        self.words = ""

    def say(self, words: str) -> None:
        self.words = words
        self.setAccessibleName(words)
        self.setVisible(bool(words))
        self.update()

    def height_for(self, width: int) -> int:
        return Wrapped(self.words, tokens.ui_font(tokens.CAPTION), width - 16).height + 6

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        draw_chip(p, Wrapped(self.words, tokens.ui_font(tokens.CAPTION), self.width() - 16), 0, 0, "caution", "caution_bg")
        p.end()


class BlockFrame(QFrame):
    """One task to be made."""

    def __init__(self, view: GroupView, block_id: str) -> None:
        super().__init__(objectName="mwBlock")
        self.view, self.win, self.id = view, view.win, block_id
        self.cards: dict[str, Card] = {}
        self.box: TaskBox | None = None
        self._shown: tuple | None = None
        self._filled: dict[str, str] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.number = QLabel(objectName="mwNumber")
        top.addWidget(self.number)
        self.name = QLineEdit(objectName="mwName")
        self.name.setAccessibleName("The task's name")
        self.name.editingFinished.connect(self.commit)
        top.addWidget(self.name, 1)
        lay.addLayout(top)
        self.held = QVBoxLayout()
        self.held.setSpacing(7)
        lay.addLayout(self.held)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)
        for i, words in enumerate(("Owner", "Due")):
            grid.addWidget(QLabel(words, objectName="mwField"), 0, i)
            grid.setColumnStretch(i, 1)
        self.owner = Field("Owner")
        self.owner.clicked.connect(lambda _=False: self.pick_owner())
        grid.addWidget(self.owner, 1, 0)
        self.due = _Due(view.win.today)
        self.due.setMinimumWidth(60)
        self.due.setPlaceholderText("None")
        self.due.editingFinished.connect(self.commit)
        self.due.installEventFilter(view)
        grid.addWidget(self.due, 1, 1)
        lay.addLayout(grid)
        self.under_at = QVBoxLayout()
        self.under_at.setSpacing(2)
        self.under_at.addWidget(QLabel("Under", objectName="mwField"))
        self.under = Field("Under")
        self.under.clicked.connect(lambda _=False: self.open_under())
        self.under_at.addWidget(self.under)
        lay.addLayout(self.under_at)
        self.fold = QPushButton(objectName="mwFold")
        self.fold.setIconSize(QSize(12, 12))
        self.fold.clicked.connect(lambda _=False: self.open_notes(self.notes.isHidden()))
        lay.addWidget(self.fold)
        self.notes = _Notes(objectName="mwNotes")
        self.notes.block = self
        self.notes.setTabChangesFocus(True)
        self.notes.setAccessibleName("The task's notes")
        self.notes.setFixedHeight(tokens.SIZE["mw_new"] + tokens.SPACE["l"])
        self.notes.hide()
        lay.addWidget(self.notes)
        self.clash = _Remark()
        self.clash.hide()
        lay.addWidget(self.clash)
        self.suggested = Words("", SUGGESTED, (0, 0, 0, 0))
        self.suggested.paintEvent = self._paint_suggested  # type: ignore[method-assign]
        self.suggested.hide()
        lay.addWidget(self.suggested)

    def _paint_suggested(self, _event) -> None:
        p = QPainter(self.suggested)
        Wrapped(SUGGESTED, tokens.ui_font(tokens.CAPTION), self.suggested.width()).draw(p, 0, 0, colour("accent"))
        p.end()

    # ---- what it shows ----
    def block(self) -> Block:
        assert self.win.groups is not None
        return self.win.groups.block(self.id)

    def card_state(self, row: str) -> CardState:
        g = self.win.groups
        assert g is not None
        return CardState(g.words(row), picked=row in self.win.picked, current=row == self.win.cursor)

    def sync(self) -> bool:
        """The block as it stands now; True when its height may have changed. A field being typed in keeps what's typed."""
        g = self.win.groups
        assert g is not None
        b = self.block()
        v, n = g.view(b), g.number(b)
        shown = (tuple(b.rows), v, n, b.notes is None, b.suggested, tuple(g.path(v.under)), tuple(self.card_state(x) for x in b.rows))
        if shown == self._shown:
            return False
        was, self._shown = self._shown, shown
        if was is None or was[0] != shown[0] or was[6] != shown[6]:
            self._sync_cards(b)
        if was is not None and was[:6] == shown[:6]:
            return False
        self.number.setText(str(n))
        self._fill(self.name, "name", v.name)
        self.name.setToolTip(v.name)
        self.owner.show_parts([(g.model.person_name(v.owner), False)] if v.owner else [], NO_OWNER)
        words = due_words(v.due, self.win.today()) if v.due else ""
        if not self.due.hasFocus() or self.due.text() == self._filled.get("due", ""):
            self.due.fill(words)
            self.due.setCursorPosition(0)
        self._filled["due"] = words
        self.under.show_parts(g.path(v.under), NO_PARENT)
        if not self.notes.isHidden() or was is None:
            self._fill_notes(v.notes)
        set_fold(self.fold, NOTES if b.notes is None else NOTES_YOURS, not self.notes.isHidden())
        self.clash.say(g.clash_words(v))
        self.suggested.setVisible(b.suggested)
        self.setAccessibleName(f"Task {n}: {v.name}")
        return True

    def _fill(self, box: QLineEdit, name: str, text: str) -> None:
        if not box.hasFocus() or box.text() == self._filled.get(name, ""):
            if box.text() != text:
                box.setText(text)
            box.setCursorPosition(0)
        self._filled[name] = text

    def _fill_notes(self, text: str) -> None:
        if not self.notes.hasFocus() or self.notes.toPlainText() == self._filled.get("notes", ""):
            if self.notes.toPlainText() != text:
                self.notes.setPlainText(text)
        self._filled["notes"] = text

    def _sync_cards(self, b: Block) -> None:
        for x in [x for x in self.cards if x not in b.rows]:
            gone = self.cards.pop(x)
            self.held.removeWidget(gone)
            gone.hide()
            gone.deleteLater()
        for i, x in enumerate(b.rows):
            card = self.cards.get(x)
            if card is None:
                card = self.cards[x] = Card(self.win, x, self.card_state(x), self.id)
            else:
                card.show_state(self.card_state(x))
            at = self.held.itemAt(i)
            if at is None or at.widget() is not card:
                self.held.removeWidget(card)
                self.held.insertWidget(i, card)
                card.show()  # at once: a layout counts only what's shown, and Qt shows one added later

    def height_at(self, width: int) -> int:
        """Its height for a width: the cards and lines that wrap are given theirs first."""
        inner = width - 26
        for w in (*self.cards.values(), self.clash, self.suggested):
            tall = w.height_for(inner)
            if w.height() != tall or w.minimumHeight() != tall:
                w.setFixedHeight(tall)
        for lay in (self.held, self.under_at, self.layout()):  # a layout inside another keeps its old sizes till it's told
            lay.invalidate()
        return self.layout().sizeHint().height()

    # ---- its fields ----
    def commit(self) -> bool:
        """What's typed in its fields, kept. False when the Due can't be read: it stays as typed."""
        g = self.win.groups
        if g is None or self.win.still() or not any(b.id == self.id for b in g.ws.blocks):
            return True
        change: dict[str, str] = {}
        if self.name.text() != self._filled.get("name"):
            change["name"] = self.name.text()
        fine = True
        if self.due.text() != self._filled.get("due"):
            r = self.due.reading()
            if r.ok:
                change["due"] = r.iso
            else:
                fine = False
        if self._filled.get("notes") is not None and self.notes.toPlainText() != self._filled["notes"]:
            change["notes"] = self.notes.toPlainText()
        self._filled.update({name: {"name": self.name.text, "due": self.due.text, "notes": self.notes.toPlainText}[name]() for name in change})
        if change:
            self._shown = None  # filled again from what's kept
            self.win.edit_block(self.id, change)
        return fine

    def put_back_due(self) -> None:
        self.due.fill(self._filled.get("due", ""))

    def open_notes(self, on: bool) -> None:
        g = self.win.groups
        assert g is not None
        if on:
            self._fill_notes(g.view(self.block()).notes)
        self.notes.setVisible(on)
        set_fold(self.fold, NOTES if self.block().notes is None else NOTES_YOURS, on)
        self.view.refit()
        if on:
            self.view.scroll.reveal(self.notes)

    def pick_owner(self) -> PersonPicker:
        picker = PersonPicker(self.win, self.win.person_rows(), NO_OWNER)
        picker.picked.connect(lambda pid: self.win.edit_block(self.id, {"owner": pid}))
        self.win.popup = picker
        picker.popup(self.owner.mapToGlobal(QPoint(0, self.owner.height() + 2)))
        return picker

    # -- Under (1519) --
    def open_under(self) -> TaskBox:
        """The item box in the field's place, on the chain the block has now."""
        if self.box is not None:
            return self.box
        g = self.win.groups
        assert g is not None
        self.view.close_unders()
        box = TaskBox(self.win, self.win.model)
        box.made_words = MADE_BY
        box.kinds_offered = False  # Make tasks makes tasks only (release 5.337 gave the capture window's box kinds)
        box.extra_rows = self._offered
        box.list_above = True
        under = g.view(self.block()).under
        chain = g.chain(under)
        parents = [p for x in chain if (p := g.parent(x)) is not None]
        end = chain[-1] if chain and g.parent(chain[-1]) is None else None
        box.makes = [p.name for p in parents]
        box.ended = end is None
        self._show_end(box, end)
        self._had = bool(chain)
        box.picked.connect(self._under_picked)
        box.unpicked.connect(lambda: self._show_end(box, None))
        box.go_on.connect(lambda: self.close_under(keep=False))
        box.left.connect(self._under_left)
        self.box = box
        self.under.hide()
        self.under_at.addWidget(box)
        box.show()
        self.view.refit()
        box.edit.setFocus()
        box.open_list()
        return box

    def _show_end(self, box: TaskBox, task_id: str | None) -> None:
        g = self.win.groups
        assert g is not None
        title = g.model.tasks[task_id].title if task_id in g.model.tasks else ""
        box.show_task(task_id, [title] if title else [], "", FIND, "new_task")

    def _offered(self, typed: str) -> list[items.Option]:
        g, key = self.win.groups, fold(typed)
        assert g is not None
        return [items.Option(p.name, f"+ {p.name}", HERE, ref=p.id, add=True) for p in g.offered_parents(self.id) if key in fold(p.name)]

    def _under_picked(self, end: str | None) -> None:
        if self.box is None:
            return
        makes = list(self.box.makes)
        try:
            changed = self.win.put_under(self.id, makes, end or TOP)
        except GroupError as e:  # a loop, or a task closed since: refused as it's picked, and asked again
            self.box.ended = False
            self._show_end(self.box, None)
            self.box.open_list()
            self.win.say(str(e), error=True)
            return
        self.close_under(keep=False)
        if changed:
            self.win.groups_changed()

    def _under_left(self) -> None:
        """The box left without a pick: tasks to make with no top said go at the top; a chain taken off whole is No parent;
        words typed and not picked change nothing."""
        box = self.box
        if box is None or box.words() or box.finished():
            self.close_under(keep=False)
        elif box.makes or self._had:
            self._under_picked(None)
        else:
            self.close_under(keep=False)

    def close_under(self, keep: bool = True) -> None:
        box, self.box = self.box, None
        if box is None:
            return
        had = box.edit.hasFocus()
        box.popup.hide()
        box.popup.deleteLater()
        self.under_at.removeWidget(box)
        box.hide()
        box.deleteLater()
        self.under.show()
        self.view.refit()
        if had or keep:
            self.under.setFocus()


class NewZone(QFrame):
    """Drop here for a new task; as large as the column while there's none."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__()
        self.over, self.big = False, True
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.words = QLabel(START, objectName="mwWho")
        self.words.setWordWrap(True)
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.words)
        self.button = QPushButton(objectName="mwText")
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.clicked.connect(lambda _=False: win.move(win.acting(), NEW))
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)

    def show_picked(self, count: int, big: bool) -> None:
        self.big = big
        self.words.setText(START if big else DROP)
        self.button.setText(f"Make one from the {count:,} picked" if count else "or pick some and press N")
        self.button.setEnabled(bool(count))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(colour("accent" if self.over else "stroke_strong"), 2, Qt.PenStyle.DashLine))
        p.setBrush(colour("selected") if self.over else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), tokens.RADIUS_L, tokens.RADIUS_L)
        p.end()


class Board(QWidget):
    """The blocks and the new task's place, in as many columns as fit; one place that takes a follow-up dropped on any."""

    def __init__(self, view: GroupView) -> None:
        super().__init__(objectName="mwStack")
        self.view = view
        self.frames: list[BlockFrame] = []
        self.new = NewZone(view.win)
        self.new.setParent(self)
        self.over: QWidget | None = None
        self.setAcceptDrops(True)

    def columns(self, width: int) -> int:
        gap = tokens.SIZE["mw_gap"]
        return 1 if self.view.win.width() < ONE_COLUMN or not self.frames else max(1, (width - gap) // (tokens.SIZE["mw_block"] + gap))

    def refit(self) -> None:
        gap, width = tokens.SIZE["mw_gap"], self.width()
        count = self.columns(width)
        wide = (width - gap * (count + 1)) // count
        y, row = gap, []
        every = [*self.frames, self.new]
        for i, w in enumerate(every):
            if isinstance(w, BlockFrame):
                tall = w.height_at(wide)
            elif self.frames:
                tall = tokens.SIZE["mw_new"]
            else:
                tall = max(tokens.SIZE["mw_new"], min(self.view.scroll.viewport().height() - 2 * gap, 3 * tokens.SIZE["mw_new"]))
            where = QRect(gap + (i % count) * (wide + gap), y, wide, tall)
            if w.geometry() != where:
                w.setGeometry(where)
            if isinstance(w, BlockFrame):
                w.layout().activate()
            row.append(tall)
            if i % count == count - 1 or i == len(every) - 1:
                y += max(row) + gap
                row = []
        self.setMinimumHeight(y)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.refit()

    # ---- a follow-up dragged over it (1517) ----
    def target_at(self, at: QPoint) -> QWidget | None:
        """What a drop there would go to: a block not holding every follow-up dragged, or the new task's place."""
        g, dragging = self.view.win.groups, self.view.win.dragging
        if g is None or not dragging:
            return None
        found = next((w for w in (*self.frames, self.new) if w.geometry().contains(at)), None)
        if isinstance(found, BlockFrame) and all(x in found.block().rows for x in dragging):
            return None
        return found

    def show_over(self, w: QWidget | None) -> None:
        if w is self.over:
            return
        for x, on in ((self.over, False), (w, True)):
            if isinstance(x, NewZone):
                x.over = on
                x.update()
            elif x is not None:
                x.setProperty("over", on)
                x.style().unpolish(x)
                x.style().polish(x)
        self.over = w

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        at = event.position().toPoint()
        ours = event.mimeData().hasFormat(MIME) and self.view.win.dragging is not None
        if ours:
            self.view.scroll.edge(self.view.scroll.viewport().mapFrom(self, at))
        target = self.target_at(at) if ours else None
        self.show_over(target)
        event.setAccepted(target is not None)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.show_over(None)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt's name
        target = self.target_at(event.position().toPoint()) if event.mimeData().hasFormat(MIME) else None
        self.show_over(None)
        if target is not None:
            self.view.win.drop_on(target.id if isinstance(target, BlockFrame) else NEW)
            event.acceptProposedAction()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.view.win.setFocus()  # what's typed in a field is kept
        super().mousePressEvent(event)


class GroupView(QWidget):
    """Group, open: the blocks, or what was made of them."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__()
        self.win = win
        self.pages = QStackedLayout(self)
        self.pages.addWidget(self._working())
        self.pages.addWidget(self._made())

    def _working(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.middle = QHBoxLayout()  # the list stands at its left while the window is narrow
        self.middle.setSpacing(0)
        self.board: Board
        self.board = Board(self)
        self.scroll = Scroll(self.board)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._hide_lists())
        self.middle.addWidget(self.scroll, 1)
        lay.addLayout(self.middle, 1)
        foot = QFrame(objectName="mwFoot")
        line = QHBoxLayout(foot)
        line.setContentsMargins(20, 10, 20, 10)
        line.setSpacing(14)
        said = QVBoxLayout()
        said.setSpacing(2)
        said.addWidget(foot_keys(keys_words(*KEYS)))
        self.each = QLabel(EACH, objectName="mwKeys")
        self.each.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        said.addWidget(self.each)
        line.addLayout(said, 1)
        self.make_button = QPushButton("Make tasks", objectName="primary")
        self.make_button.setToolTip("Ctrl+Enter")
        self.make_button.clicked.connect(lambda _=False: self.win.do_make())
        line.addWidget(self.make_button)
        lay.addWidget(foot)
        # the head's own buttons, which the window puts on it
        self.tools = QWidget()
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 8, 0)
        tools.setSpacing(2)
        self.undo_button, self.suggest_button, self.ungroup_button = (QPushButton(x, objectName="mwText") for x in ("Undo", "Suggest groups", "Ungroup all"))
        for b, tip, do in ((self.undo_button, "The last move taken back (Ctrl+Z)", self.win.undo_move),
                           (self.suggest_button, "Join the follow-ups in no task that have the same parent and owner", self.win.suggest),
                           (self.ungroup_button, "Take every follow-up out of its task", self.win.ungroup)):
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, f=do: f())
            tools.addWidget(b)
        return page

    def _made(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.made = Stack()
        self.made_scroll = Scroll(self.made)
        lay.addWidget(self.made_scroll, 1)
        foot = QFrame(objectName="mwFoot")
        line = QHBoxLayout(foot)
        line.setContentsMargins(20, 10, 20, 10)
        line.setSpacing(8)
        self.undo_words = foot_keys("")
        self.undo_words.setTextFormat(Qt.TextFormat.PlainText)
        line.addWidget(self.undo_words, 1)
        self.unmake_button = QPushButton("Undo")
        self.unmake_button.clicked.connect(lambda _=False: self.win.unmake())
        line.addWidget(self.unmake_button)
        self.execute_button = QPushButton("Execute", objectName="primary")
        self.execute_button.setToolTip("Ctrl+3")
        self.execute_button.clicked.connect(lambda _=False: self.win.open_column("execute"))
        line.addWidget(self.execute_button)
        lay.addWidget(foot)
        return page

    # ---- the list beside it ----
    def hold_list(self, w: QWidget | None) -> None:
        """The list taken in at the left, while the window's too narrow for a column of its own; or given back."""
        if w is not None and self.middle.indexOf(w) < 0:
            w.setFixedWidth(tokens.SIZE["mw_tray"])
            self.middle.insertWidget(0, w)

    # ---- what it shows ----
    def refresh(self) -> None:
        """The blocks that aren't as they were, the new ones and the gone; then the head's buttons and the foot."""
        g = self.win.groups
        if g is None:
            return
        if self.win.still():
            self.pages.setCurrentIndex(1)
            self._show_made()
            return
        self.pages.setCurrentIndex(0)
        kept = {f.id: f for f in self.board.frames}
        frames = []
        for b in g.ws.blocks:
            f = kept.pop(b.id, None)
            if f is None:
                f = BlockFrame(self, b.id)
                f.setParent(self.board)
                f.show()
            f.sync()
            frames.append(f)
        for f in kept.values():
            f.close_under(keep=False)
            f.name.blockSignals(True)
            f.due.blockSignals(True)
            f.hide()
            f.deleteLater()
        self.board.frames = frames
        self.board.new.show_picked(len(self.win.picked), not frames)
        self.refit()
        self.undo_button.setEnabled(bool(g.history))
        self.suggest_button.setEnabled(len(g.loose()) > 1)
        self.ungroup_button.setEnabled(bool(frames))
        self.each.setVisible(bool(frames) and bool(g.loose()))
        self.make_button.setText(g.make_words())

    def refit(self) -> None:
        self.board.refit()

    def frame(self, block_id: str) -> BlockFrame | None:
        return next((f for f in self.board.frames if f.id == block_id), None)

    def show_picks(self) -> None:
        """Only what's picked, and the row the keys are on, changed."""
        for f in self.board.frames:
            f.sync()
        self.board.new.show_picked(len(self.win.picked), not self.board.frames)

    def _show_made(self) -> None:
        lead, words, lines = self.win.made_lines()
        rows = []
        for x in lines:
            w = MadeRow(x)
            w.clicked.connect(self.win.open_task)
            rows.append(w)
        self.made.set_items([Words(lead, words, size=tokens.BODY), *rows])
        blocked = self.win.blocked()
        self.unmake_button.setEnabled(not blocked)
        said = f"Can't be undone: {blocked[0]}" if blocked else "Undo takes the tasks away and puts your groups back."
        self.undo_words.setText(said)
        self.unmake_button.setToolTip(said)

    # ---- typing ----
    def commit(self) -> str:
        """Every field kept as it's typed; the number of a block whose Due can't be read, or ""."""
        bad = ""
        for f in list(self.board.frames):
            if f.box is not None:
                f._under_left()
            if not f.commit():
                bad = bad or f.number.text()
        return bad

    def close_unders(self) -> None:
        for f in self.board.frames:
            f.close_under(keep=False)

    def _hide_lists(self) -> None:
        for f in self.board.frames:
            if f.box is not None:
                f.box.popup.hide()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        """A Due that can't be read is put back as its field is left, and said."""
        if event.type() == event.Type.FocusOut and isinstance(watched, _Due) and event.reason() != Qt.FocusReason.PopupFocusReason:
            f = next((f for f in self.board.frames if f.due is watched), None)
            if f is not None and not self.win.still() and not f.commit():
                typed = watched.text().strip()
                f.put_back_due()
                self.win.say(f"“{typed}” can't be read as a date, so task {f.number.text()}'s Due is as it was.", error=True)
        return super().eventFilter(watched, event)


__all__ = ["BlockFrame", "GroupView"]
