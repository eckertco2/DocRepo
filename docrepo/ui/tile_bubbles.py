"""A tile's bubbles (release 5.248, the design workspace's ``docs/mods/notes-tasks-plan.md``, release B: decisions 1088 to
1090), in the notes editor and the capture window's content text (``RichEdit`` with ``takes_tiles``).

While the caret is on a tile, its **open** form shows its name, then **Who**, **Due** and **⋯** as pills after it, an
empty one faint ("+ Who", "+ Due"), and each of ⋯'s picks as a pill of its own before ⋯. Once the caret leaves, the tile
is **collapsed**: its circle and its name (decision 1090). Only the caret's tile draws its pills.

- **Ctrl+Tab** moves name → Who → Due → ⋯ → name, **Ctrl+Shift+Tab** back (``step``); claimed before Qt's focus chain
  (``RichEdit.event``) only while the caret is on a tile. In a bubble, Tab and Shift+Tab do the same.
- **Enter** or **Esc** in a bubble goes back to the name's end, taking what it reads (``go``).
- **Who** is D's ``WhoEdit``, its people list as the @ list has them; **Due** is D's ``DueEdit``, read in words as typed
  (decision 1089); **⋯** is ``MoreEdit``, the ``**`` list's other fields: a kind, then a comma and its value. A click on
  a pill opens it; a pick's pill offers Remove.
- **Typing ``@`` or ``**``** in a tile's name opens Who or ⋯ instead (``typed``): the pick goes into its bubble, not the
  name.

A tile to make's fields are kept on its block (``tile_edit.FIELDS``), each change a step of the box's undo; a made tile's
go to its task at once, through the box's ``tile_field_changed`` (the browse window's ``edits``), read back with
``tile_fields_of``.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPoint, QRect, QRectF, QStringListModel, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import QApplication, QCompleter, QLineEdit, QMenu, QWidget

from docrepo import items, tile_fields as tf
from docrepo.tile_fields import Fields, Pick
from docrepo.ui import tile_edit, tokens
from docrepo.ui.due_edit import DueEdit, WordsEdit

#: The parts Ctrl+Tab steps through, in order (decision 1088).
NAME, WHO, DUE, MORE = "name", "who", "due", "more"
PARTS = (NAME, WHO, DUE, MORE)
#: The gap after the name, and between pills.
FIRST_GAP = 8
GAP = 6
#: A pill's padding at each side.
PAD = 10
#: Each bubble's editor's width.
EDIT_W = {WHO: 230, DUE: 210, MORE: 250}
#: What an empty pill says.
EMPTY = {WHO: "+ Who", DUE: "+ Due", MORE: "⋯"}


@dataclass(frozen=True)
class Pill:
    """A pill as drawn: its part (``WHO``, ``DUE``, ``MORE``, or "pick" for one of ⋯'s picks), its words, its place in the
    viewport, whether it's empty (faint and dashed), and the pick it is."""

    part: str
    text: str
    rect: QRectF
    empty: bool
    pick: Pick | None = None


def font() -> QFont:
    return tokens.ui_font(tokens.CAPTION)


def fields_here(edit, block) -> Fields:
    """A tile's fields: a tile to make's, kept on its block; a made tile's, its task's, from the box's ``tile_fields_of``."""
    task = tile_edit.task_of(block)
    if not task:
        return tile_edit.fields_of(block)
    hook = getattr(edit, "tile_fields_of", None)
    if hook is None:
        return Fields()
    try:
        return hook(task) or Fields()
    except (KeyError, LookupError):
        return Fields()


def set_tile_field(edit, number: int, what: str, value) -> bool:
    """A tile to make's Who, Due or Today set from a row of Tasks (``ItemCards``' task section in the capture window):
    kept on its tile, as its bubble would. Says whether line ``number`` is a tile to make, so it was set."""
    block = edit.document().findBlockByNumber(number)
    if not tile_edit.to_make(block):
        return False
    f = tile_edit.fields_of(block)
    if what == WHO:
        new = replace(f, who=tuple((pid, name) for pid, name in value))
    elif what == DUE:
        new = replace(f, due=str(value or ""))
    elif what == "today":
        new = f.with_today(bool(value))
    else:
        return False
    if new != f:
        tile_edit.set_fields(block, new)
    return True


# ---- ⋯'s editor ----
class _MoreCompleter(QCompleter):
    """⋯'s list: the kinds, then, after a kind's comma, what it takes (people, agendas or labels)."""

    def splitPath(self, path: str) -> list[str]:  # noqa: N802 - Qt's name
        return [path.split(",", 1)[1].strip() if "," in path else path.strip()]

    def pathFromIndex(self, index: QModelIndex) -> str:  # noqa: N802 - Qt's name
        typed = self.widget().text() if self.widget() is not None else ""
        if "," in typed:
            return typed.split(",", 1)[0] + ", " + str(index.data())
        return str(index.data())


class MoreEdit(WordsEdit):
    """⋯ (decision 1088): the ``**`` list's other fields, typed as a kind ("lead", "today", "agenda", "urgent", "label", "key
    date", "start"), then for most a comma and its value, read as typed (``tile_fields.read_more``)."""

    def __init__(self, names: items.Names | None, today: Callable[[], date], parent: QWidget | None = None, last: str = "") -> None:
        super().__init__(lambda _text: (True, ""), parent)
        self.names = names
        self.today = today
        self.last = last  # a row of the caller's after the kinds (an item to make's More fields…, release 5.337)
        self.read = self._read
        self._reread(self.text())
        self.model = QStringListModel(self)
        completer = _MoreCompleter(self.model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.setCompleter(completer)
        self.textEdited.connect(self._offer)
        self._offer(self.text())
        self.setPlaceholderText("lead, today, agenda, urgent, label…")
        self.setAccessibleName("More fields: lead, Today, an agenda, urgent, a label, a key date or start")

    def _read(self, text: str) -> tuple[bool, str]:
        pick, said = self.pick_of(text)
        return (pick is not None or not text.strip()), said

    def pick_of(self, text: str) -> tuple[Pick | None, str]:
        n = self.names
        if n is None:
            return tf.read_more(text, self.today())
        me = next((p.id for p in n.active if p.me), "")
        return tf.read_more(text, self.today(), people=n.person_names, person_name=n.person_name, me=me,
                            tasks=[(t.title, t.id) for t in n.tasks.values() if t.open], labels=n.labels)

    def pick(self) -> Pick | None:
        return self.pick_of(self.text())[0]

    def offer(self) -> None:
        """Its list filled for the words it holds now."""
        self._offer(self.text())

    def _offer(self, text: str) -> None:
        """The list for what's typed: the kinds, or a kind's values after its comma."""
        kind = tf.kind_of(text) if "," in text else ""
        rows: list[str] = []
        n = self.names
        if not kind:
            rows = [*tf.KINDS, *([self.last] if self.last else [])]
        elif n is not None and kind in ("lead", "agenda", "label"):
            q = text.split(",", 1)[1].strip()
            if kind == "lead":
                rows = [o.value for o in items.options(items.Typing("@", q, 0), n) if o.ref]
            else:
                rows = [o.value for o in items.options(items.Typing("", q, 0, "agendas" if kind == "agenda" else "labels"), n)
                        if not o.add]
        if self.model.stringList() != rows:
            self.model.setStringList(rows)


# ---- the bubbles ----
class Bubbles(QObject):
    """One box's open tile and its bubbles (decision 1088): which part has the caret, its editor, and the pills drawn."""

    def __init__(self, edit) -> None:
        super().__init__(edit)
        self.edit = edit
        self.part = NAME
        self.editor: QLineEdit | None = None
        self._at: QTextCursor | None = None  # the open tile, while a bubble has the caret
        self._task = ""  # its task, when it's made: found again if the page is drawn again meanwhile
        self._prefill = ""
        self._busy = False

    # -- which tile --
    def block(self):
        """The open tile: the one a bubble has the caret in, else the caret's while its box has the keyboard; or None."""
        if self.editor is not None and self._at is not None:
            b = self._at.block()
            if self._task and tile_edit.task_of(b) != self._task:
                b = next((x for x in _blocks(self.edit) if tile_edit.task_of(x) == self._task), None)
                if b is not None:
                    self._at = QTextCursor(b)
            return b if b is not None and tile_edit.is_tile(b) else None
        if not self.edit.hasFocus():
            return None
        b = self.edit.textCursor().block()
        return b if tile_edit.is_tile(b) and b.isVisible() else None

    def is_open(self, block) -> bool:
        b = self.block()
        return b is not None and block is not None and b == block

    def holds_keyboard(self) -> bool:
        """Whether one of this box's bubbles has the keyboard (its editor, or its list)."""
        if self.editor is None:
            return False
        w = QApplication.focusWidget()
        return w is not None and (w is self.editor or self.editor.isAncestorOf(w))

    def today(self) -> date:
        return tile_edit.today_of(self.edit)

    def names(self) -> items.Names | None:
        return tile_edit.names_of(self.edit)

    def fields(self, block=None) -> Fields:
        b = block if block is not None else self.block()
        return fields_here(self.edit, b) if b is not None else Fields()

    # -- the pills --
    def pills(self, block=None) -> list[Pill]:
        """The open tile's pills, where they're drawn: after its name's last line when they fit before the line's end,
        else in a row under it."""
        b = block if block is not None else self.block()
        if b is None:
            return []
        f, today, names = self.fields(b), self.today(), self.names()
        title = names.task_title if names is not None else None
        spec = [(WHO, tf.who_words(f), None), (DUE, tf.due_words(f, today), None)]
        spec += [("pick", tf.pick_words(p, today, title), p) for p in f.more]
        spec.append((MORE, "", None))
        fm = QFontMetrics(font())
        h = fm.height() + 4
        widths = []
        for part, words, _p in spec:
            text = words or EMPTY.get(part, "")
            w = fm.horizontalAdvance(text) + 2 * PAD
            if self.editor is not None and part == self.part:
                w = max(w, EDIT_W.get(part, 200))
            widths.append(w)
        end = QTextCursor(b)
        end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        er = self.edit.cursorRect(end)
        right = self.edit.viewport().width() - int(self.edit.document().documentMargin()) - 4 - round(b.blockFormat().rightMargin())
        total = sum(widths) + GAP * (len(widths) - 1)
        x, mid = er.right() + FIRST_GAP, er.center().y() + 1
        if x + total > right:  # under the name, from where it starts
            x = round(tile_edit.circle_rect(self.edit, b).left() + tile_edit.room_of(b))
            mid = er.bottom() + 4 + h / 2
        out = []
        for (part, words, p), w in zip(spec, widths, strict=True):
            out.append(Pill(part, words or EMPTY.get(part, ""), QRectF(x, mid - h / 2, w, h), not words, p))
            x += w + GAP
        return out

    def floating(self, pills: list[Pill], block) -> bool:
        """Whether the pills are in a row under the tile's line, over what's below it."""
        if not pills:
            return False
        end = QTextCursor(block)
        end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        return pills[0].rect.top() > self.edit.cursorRect(end).bottom()

    def paint(self, p: QPainter) -> None:
        """The open tile's pills (only the caret's tile draws them, decision 1100's speed)."""
        b = self.block()
        if b is None:
            return
        pills = self.pills(b)
        if not pills:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(font())
        h = pills[0].rect.height()
        if self.floating(pills, b):  # a plate under the row, so the line below doesn't show through
            plate = QRectF(pills[0].rect.left() - 4, pills[0].rect.top() - 3, pills[-1].rect.right() - pills[0].rect.left() + 8, h + 6)
            p.setPen(QPen(QColor(tokens.colour("stroke")), 1))
            p.setBrush(QColor(tokens.colour("content")))
            p.drawRoundedRect(plate, tokens.RADIUS_L, tokens.RADIUS_L)
        for pill in pills:
            if self.editor is not None and pill.part == self.part:
                continue  # its editor draws it
            r = pill.rect.adjusted(0.5, 0.5, -0.5, -0.5)
            if pill.empty:
                pen = QPen(QColor(tokens.colour("stroke_strong")), 1)
                pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(tokens.colour("hover")))
            p.drawRoundedRect(r, h / 2, h / 2)
            p.setPen(QColor(tokens.colour("text3" if pill.empty else "text2")))
            p.drawText(pill.rect, Qt.AlignmentFlag.AlignCenter, pill.text)
        p.restore()
        if self.editor is not None:
            QTimer.singleShot(0, self._place)  # the editor over its pill, once this paint is done

    def hit(self, pos: QPoint) -> Pill | None:
        """The pill under ``pos`` on the open tile, or None."""
        return next((x for x in self.pills() if x.rect.contains(pos.toPointF())), None)

    def press(self, event) -> bool:
        """A click on a pill opens its bubble; on a pick's, its menu (Remove). Says whether it took the click."""
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        pill = self.hit(event.position().toPoint())
        if pill is None:
            return False
        if pill.part == "pick":
            self._pick_menu(pill, self.edit.viewport().mapToGlobal(pill.rect.bottomLeft().toPoint()))
        else:
            self.go(pill.part)
        return True

    def _pick_menu(self, pill: Pill, at: QPoint) -> None:
        menu = QMenu(self.edit)
        menu.addAction(f"Remove {pill.text}", lambda: self.unpick(pill.pick))
        try:
            menu.exec(at)
        finally:
            menu.deleteLater()

    # -- the keys --
    def claims(self, event) -> bool:
        """Whether a key is the bubbles' in the box: Ctrl+Tab and Ctrl+Shift+Tab while the caret is on a tile."""
        held = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        return bool(held) and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and self.block() is not None

    def step(self, back: bool) -> None:
        """Ctrl+Tab (or Ctrl+Shift+Tab, ``back``): the next part, name → Who → Due → ⋯ → name."""
        i = PARTS.index(self.part) if self.part in PARTS else 0
        self.go(PARTS[(i + (-1 if back else 1)) % len(PARTS)])

    def typed(self, event) -> bool:
        """``@`` or ``**`` typed in a tile's name (decision 1088): Who's or ⋯'s bubble opens instead, the ``*`` before
        taken back off the name. Says whether it took the key."""
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        text = event.text()
        c = self.edit.textCursor()
        if text == "@" and not c.hasSelection():
            self.go(WHO)
            return True
        if text == "*" and not c.hasSelection() and c.positionInBlock() > 0 and c.block().text()[c.positionInBlock() - 1] == "*":
            c.deletePreviousChar()
            self.edit.setTextCursor(c)
            self.go(MORE)
            return True
        return False

    # -- opening and closing --
    def go(self, part: str) -> None:
        """Put the caret in ``part`` of the open tile: its name (at its end), or a bubble, taking what the bubble open now
        reads first."""
        if self._busy:
            return
        b = self.block()
        if b is None:
            return
        self._busy = True
        number, task = b.blockNumber(), tile_edit.task_of(b)
        try:
            self._commit()
            b = self.block()
            if b is None:  # the page drawn again by the change: the tile found by its place, or its task
                b = self.edit.document().findBlockByNumber(number)
                if task and tile_edit.task_of(b) != task:
                    b = next((x for x in _blocks(self.edit) if tile_edit.task_of(x) == task), b)
            self._close_editor()
            if not b.isValid():
                return
            self.part = part
            if part == NAME or not tile_edit.is_tile(b):
                self.part = NAME
                c = QTextCursor(b)
                c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                self.edit.setTextCursor(c)
                self.edit.setFocus(Qt.FocusReason.OtherFocusReason)
            else:
                self._open_editor(b, part)
        finally:
            self._busy = False
        self.edit.viewport().update()

    def _open_editor(self, block, part: str) -> None:
        self._at = QTextCursor(block)
        self._task = tile_edit.task_of(block)
        f = self.fields(block)
        if part == WHO:
            names = self.names()
            if names is not None:
                from docrepo.ui.page_tasks import WhoEdit

                ed: QLineEdit = WhoEdit(names, self.edit.viewport())
            else:
                ed = WordsEdit(lambda text: (not text.strip(), "No people list here" if text.strip() else ""), self.edit.viewport())
            self._prefill = tf.who_words(f) + (", " if f.who else "")
        elif part == DUE:
            ed = DueEdit(self.today, self.edit.viewport())
            self._prefill = tf.due_words(f, self.today())
        else:
            ed = MoreEdit(self.names(), self.today, self.edit.viewport())
            self._prefill = ""
        ed.setFont(font())
        h = QFontMetrics(font()).height() + 6
        ed.setFixedHeight(h)
        ed.setStyleSheet(f"QLineEdit {{ border: 1.5px solid {tokens.colour('accent')}; border-radius: {h // 2}px;"
                         f" background: {tokens.colour('content')}; color: {tokens.colour('text')}; padding: 0 6px; }}")
        ed.setText(self._prefill)
        if part == DUE:
            ed.selectAll()
        else:
            ed.end(False)
        ed.installEventFilter(self)
        completer = ed.completer()
        if completer is not None:
            completer.activated.connect(self._completed)
            completer.popup().installEventFilter(self)  # its list's keys too (release 5.344): ``_list_event``
        self.editor = ed
        self._place()
        ed.show()
        ed.setFocus(Qt.FocusReason.OtherFocusReason)
        if completer is not None and part in (WHO, MORE):
            QTimer.singleShot(0, lambda e=ed: self._offer_list(e))

    def _offer_list(self, ed) -> None:
        """The list opens with the bubble, as the @ list does."""
        if self.editor is not ed or not ed.isVisible():
            return
        c = ed.completer()
        # The box's whole words, as Qt's own typing gives them: the list still matches on ``splitPath``'s part, and with
        # no row picked (Down past the end, Up off the top) Qt puts these back, not only what's after the last comma,
        # which emptied a Who that had someone (release 5.344, decision 1754).
        c.setCompletionPrefix(ed.text())
        c.complete()

    def _completed(self, _text: str) -> None:
        """A row picked from ⋯'s list: a kind that takes nothing (Today, Urgent) is taken at once; a kind that takes a value
        waits for it after its comma; a value is taken at once. Once the box's own slot for a pick has put the row in it,
        which runs after this one's signal and put "label" back over "label, " (release 5.337)."""
        if isinstance(self.editor, MoreEdit):
            QTimer.singleShot(0, self, lambda e=self.editor: self._row_picked(e))

    def _row_picked(self, ed: MoreEdit) -> None:
        if self.editor is not ed:
            return
        text = ed.text()
        kind = tf.kind_of(text)
        if kind and "," not in text and kind not in ("today", "urgent"):
            ed.setText(text.strip() + ", ")
            ed.offer()
            self._offer_list(ed)
            return
        if ed.pick() is not None:
            self.go(NAME)

    def _place(self) -> None:
        """The editor over its pill."""
        ed = self.editor
        if ed is None:
            return
        pill = next((x for x in self.pills() if x.part == self.part), None)
        if pill is None:
            return
        r = pill.rect.toRect()
        width = max(r.width(), EDIT_W.get(self.part, 200))
        left = min(r.left(), max(0, self.edit.viewport().width() - width - 4))
        want = QRect(left, r.center().y() - ed.height() // 2, width, ed.height())
        if ed.geometry() != want:
            ed.setGeometry(want)

    def _close_editor(self) -> None:
        ed, self.editor = self.editor, None
        if ed is not None:
            ed.removeEventFilter(self)
            c = ed.completer()
            if c is not None and c.popup() is not None:
                c.popup().removeEventFilter(self)
                c.popup().hide()
            ed.hide()
            ed.deleteLater()
        self._at, self._task = None, ""
        self.part = NAME

    def close(self) -> None:
        """The bubble put away without taking anything (its tile is gone, or the box is set again)."""
        self._close_editor()
        self.edit.viewport().update()

    # -- what a bubble takes --
    def _commit(self) -> None:
        """What the open bubble reads, taken: Who's people, Due's day or ⋯'s pick. Nothing when it's as it opened, or when
        its words can't be read (it says why while it's open)."""
        ed, b = self.editor, self.block()
        if ed is None or b is None:
            return
        if self.part == MORE:
            pick = ed.pick() if isinstance(ed, MoreEdit) else None
            if pick is not None:
                self.change(b, "pick", pick)
            return
        if ed.text().strip() == self._prefill.strip():
            return
        if isinstance(ed, WordsEdit) and not ed.said()[0]:
            return
        if self.part == WHO and hasattr(ed, "people"):
            self.change(b, WHO, tuple(ed.people()))
        elif self.part == DUE and isinstance(ed, DueEdit):
            self.change(b, DUE, ed.value())

    def unpick(self, pick: Pick | None) -> None:
        b = self.block() or (self.edit.textCursor().block() if tile_edit.is_tile(self.edit.textCursor().block()) else None)
        if b is not None and pick is not None:
            self.change(b, "unpick", pick)
            self.edit.viewport().update()

    def change(self, block, what: str, value) -> None:
        """A field changed: on a tile to make, kept on its block (one step of its box's undo); on a made tile, sent to its
        task (``tile_field_changed``)."""
        task = tile_edit.task_of(block)
        if task:
            hook = getattr(self.edit, "tile_field_changed", None)
            if hook is not None:
                hook.emit(task, what, value)
            return
        f = tile_edit.fields_of(block)
        if what == WHO:
            new = replace(f, who=tuple(value))
        elif what == DUE:
            new = replace(f, due=value or "")
        elif what == "pick":
            new = f.with_pick(value)
        else:
            new = f.without(value)
        if new != f:
            tile_edit.set_fields(block, new)

    # -- the editor's keys --
    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if self.editor is None:
            return False
        if watched is not self.editor:
            return self._list_event(watched, event)
        t = event.type()
        if t == QEvent.Type.ShortcutOverride and self._own_key(event):
            event.accept()
            return True
        if t == QEvent.Type.KeyPress:
            k, mods = event.key(), event.modifiers()
            if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self.step(k == Qt.Key.Key_Backtab or bool(mods & Qt.KeyboardModifier.ShiftModifier))
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape) and not self._list_open():
                self.go(NAME)
                return True
            if k == Qt.Key.Key_Backspace and self.part == MORE and not self.editor.text():
                return self._last_pick_off()
        if t == QEvent.Type.FocusOut and event.reason() != Qt.FocusReason.PopupFocusReason:
            QTimer.singleShot(0, self._focus_gone)
        return False

    def _list_event(self, watched, event) -> bool:
        """A key given to the open bubble's list (release 5.344, decisions 1750 and 1751). An open list gets the keyboard's
        keys and hands what it doesn't use straight to its box, past this filter, so Tab only shut it and a second press
        moved on. Tab, Shift+Tab and Ctrl+Tab are the bubble's all the same: the row the arrows are on is taken, as Tab on a
        list's row takes it anywhere, and the caret moves on with the same press; a row of ⋯ that waits for its value does
        what Enter on it does. Backspace in an empty ⋯ takes its last pick off, its list open or not."""
        ed = self.editor
        c = ed.completer() if ed is not None else None
        if c is None or watched is not c.popup():
            return False
        t = event.type()
        if t not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        k, mods = event.key(), event.modifiers()
        if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            if t == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            popup = c.popup()
            chosen = popup.currentIndex()
            popup.hide()
            back = k == Qt.Key.Key_Backtab or bool(mods & Qt.KeyboardModifier.ShiftModifier)
            if chosen.isValid():
                ed.setText(c.pathFromIndex(c.completionModel().mapToSource(chosen)))
                if isinstance(ed, MoreEdit) and not back and ed.pick() is None and tf.kind_of(ed.text()):
                    self._row_picked(ed)  # a kind that takes a value: the bubble stays for it
                    return True
            self.step(back)
            return True
        if t == QEvent.Type.KeyPress and k == Qt.Key.Key_Backspace and self.part == MORE and not ed.text():
            return self._last_pick_off()
        return False

    def _last_pick_off(self) -> bool:
        """Backspace in an empty ⋯: its last pick off."""
        last = self.fields().more[-1:] if self.block() is not None else ()
        if last:
            self.unpick(last[0])
        return True

    @staticmethod
    def _own_key(event) -> bool:
        return event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)

    def _list_open(self) -> bool:
        c = self.editor.completer() if self.editor is not None else None
        return c is not None and c.popup() is not None and c.popup().isVisible()

    def _focus_gone(self) -> None:
        """The keyboard left the bubble: what it reads is taken and it closes; gone from the box too, the tile is left."""
        if self.editor is None or self._busy or self.holds_keyboard() or self._list_open():
            return
        self._busy = True
        try:
            self._commit()
            self._close_editor()
        finally:
            self._busy = False
        self.edit.viewport().update()
        if not self.edit.hasFocus():
            left = getattr(self.edit, "bubble_left", None)
            if left is not None:
                left()


def _blocks(edit):
    b = edit.document().begin()
    while b.isValid():
        yield b
        b = b.next()
