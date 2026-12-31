"""An item to make's bubble (release 5.337, the design workspace's ``docs/mods/capture-two-parts-plan.md``, decisions 1683 to
1687): what the capture window's item box asks of an item it will make, under the item's chip.

- **Ctrl+Tab** in the box steps onto the chips to make, the lowest first, then back to the box's line; **Ctrl+Shift+Tab**
  the other way. A double-click on a chip opens its bubble too.
- **Kind** (Left and Right, or a click), **Who** (``page_tasks.WhoEdit``), **Due** (``due_edit.DueEdit``) and **⋯**
  (``tile_bubbles.MoreEdit``) are the tile's own editors; Tab and Shift+Tab move between them. **Enter** or **Esc** closes the
  bubble, the cursor back in the box. A collection has its Kind only.
- What's read is taken as its editor is left. Words that can't be read keep the bubble open on Enter and Tab, the editor
  saying why; Esc drops them. A row picked in ⋯'s list is taken at once, and ⋯ is ready for another; Backspace in it, empty,
  takes the last pick off.

An item above the home keeps its fields in the box (``TaskBox.fields``). The home's are the window's New task fields, which stay
as the store, out of sight (``HomeStore``, decision 1686): the bubble is the only editor of what it covers, and **More
fields…**, the last row of the home's ⋯ list, opens the panel with the rest.
"""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from docrepo import items, kinds, meetings
from docrepo import tile_fields as tf
from docrepo.agenda import TODAY
from docrepo.tasks import KeyDateRow
from docrepo.tile_fields import Fields, Pick
from docrepo.ui import calendar_scope
from docrepo.ui.due_edit import DueEdit
from docrepo.ui.icons import icon
from docrepo.ui.page_tasks import WhoEdit
from docrepo.ui.tile_bubbles import MoreEdit
from docrepo.ui.widgets import Chip, FlowLayout

if TYPE_CHECKING:
    from docrepo.ui.capture_window import CaptureWindow

#: The last row of the home's ⋯ list: the panel with the fields the bubble hasn't.
MORE_FIELDS = "More fields…"
#: The bubble's width, and the least it keeps from the window's sides.
WIDTH = 348
EDGE = 12


# ---- the home's fields: the window's own (decision 1686) ----
class HomeStore:
    """The home to make's fields, kept in the window's New task widgets: read as a bubble's, and written from one. Only what
    differs is written, so a chip or a key date the bubble doesn't show whole stays as it is."""

    def __init__(self, window: CaptureWindow) -> None:
        self.w = window
        self.order: list[list[str]] = []  # the picks as they were picked, which the window's fields don't say (``_id``)

    @staticmethod
    def _id(p: Pick) -> list[str]:
        return [p.kind, p.ref or p.words]

    def active(self) -> bool:
        """Whether the box's lowest item is the window's new task: not in meeting notes, where the whole chain is made for the
        meeting to go under, and the box keeps every item's fields."""
        return not self.w.meeting_on and not self.w.from_capture

    def read(self) -> Fields:
        w = self.w
        more = [Pick("lead", c.label, c.value) for c in w.n_leads.chips()]
        if w.today_on:
            more.append(Pick("today"))
        more += [Pick("agenda", c.label, c.value) for c in w.agenda.chips() if c.value != TODAY]
        if w.n_urgent.isChecked():
            more.append(Pick("urgent"))
        more += [Pick("label", c.value) for c in w.n_labels.chips()]
        more += [Pick("key date", tf.key_date_sentence(r)) for r in w.n_keydates.rows() if r.start or r.end]
        start = w.n_start.value()
        if start and start != w.ctx.now().date().isoformat():  # today is where the field starts
            more.append(Pick("start", start))
        more.sort(key=lambda p: self.order.index(self._id(p)) if self._id(p) in self.order else len(self.order))  # others after
        return Fields(tuple((c.value, c.label) for c in w.n_assignees.chips()), w.n_due.value() or "", tuple(more))

    def write(self, new: Fields) -> None:
        w, old = self.w, self.read()
        today = w.ctx.now().date()
        setting, w._setting = w._setting, True
        try:
            if new.who != old.who:
                w.n_assignees.set_chips([Chip(pid, name) for pid, name in new.who])
            if new.due != old.due:
                w.n_due.set_value(new.due or None)
            if new.of("lead") != old.of("lead"):
                w.n_leads.set_chips([Chip(p.ref, p.words) for p in new.of("lead")])
            if new.of("agenda") != old.of("agenda"):
                was = {c.value: c for c in w.agenda.chips()}
                w.agenda.set_chips([was.get(p.ref) or calendar_scope.chip(w, p.ref) for p in new.of("agenda")])
            w.n_urgent.setChecked(bool(new.of("urgent")))
            if new.of("label") != old.of("label"):
                known = set(w.names().labels)
                w.n_labels.set_chips([Chip(p.words, p.words, p.words not in known) for p in new.of("label")])
            if new.of("key date") != old.of("key date"):
                rows = {tf.key_date_sentence(r): r for r in w.n_keydates.rows()}
                w.n_keydates.set_rows([rows.get(p.words) or _key_date(p.words, today) for p in new.of("key date")])
            if new.of("start") != old.of("start"):
                start = next((p.words for p in new.of("start")), "")
                w.n_start.set_value(start or today.isoformat())
                (w.touched.add if start else w.touched.discard)("new.start")  # typed, so a plant event's counts too
        finally:
            w._setting = setting
        self.order = [self._id(p) for p in new.more]
        if new.today != old.today:
            w.set_today(new.today)

    def clear(self) -> None:
        """What the bubble covers emptied, for the next home: not Today or the agenda, which show at the top of the window."""
        kept = self.read()
        self.write(Fields(more=tuple(p for p in kept.more if p.kind in ("today", "agenda"))))

    def carry(self, given: Fields) -> None:
        """Meeting notes turned on or off: the lowest item's fields go from the window's to the box's own, or back. An Outlook
        event in the agenda box, not linked yet, stays there: only the window's own save makes its meeting."""
        box = self.w.task_box
        if not box.makes:
            return
        own = box.own_fields()
        if self.active():
            own[0] = Fields()
            box.fields = own
            events = tuple(p for p in self.read().more if _is_event(p))
            self.write(replace(given, more=(*given.more, *events)))
        else:
            given = replace(given, more=tuple(p for p in given.more if not _is_event(p)))
            own[0] = given or own[0]
            box.fields = own
            self.clear()


def _is_event(p: Pick) -> bool:
    return p.kind == "agenda" and meetings.new_meeting_of(p.ref) is not None


def _key_date(sentence: str, today) -> KeyDateRow:
    kd = items.read_key_date(sentence, today)
    return KeyDateRow(kd.start, kd.end, kd.description, kd.plant, kd.deadline)


# ---- the bubble ----
class KindPills(QWidget):
    """Kind: the three as pills, one lit. Left and Right change it, passing over one that can't be made there."""

    picked = Signal(str)
    turned = Signal(int)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("kindPills")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(4)
        self.pills: dict[str, QToolButton] = {}
        for kind in kinds.MAKES:
            pill = QToolButton(objectName="kindPill")
            pill.setText(kinds.MAKE_NAMES[kind])
            pill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            pill.clicked.connect(lambda _=False, k=kind: self.picked.emit(k))
            lay.addWidget(pill)
            self.pills[kind] = pill
        lay.addStretch()

    def show_kind(self, now: str, refused) -> None:
        for kind, pill in self.pills.items():
            why = "" if kind == now else refused(kind)
            pill.setProperty("lit", kind == now)
            pill.setEnabled(not why)
            pill.setToolTip(why or kinds.MAKE_SAYS[kind])
            pill.style().unpolish(pill)
            pill.style().polish(pill)
        self.setAccessibleName(f"Kind: {kinds.MAKE_NAMES[now]}. Left and Right change it")

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.turned.emit(1 if event.key() == Qt.Key.Key_Right else -1)
            return
        super().keyPressEvent(event)


class ItemBubble(QFrame):
    """The bubble, a child of the capture window under its item's chip. One at a time: ``index`` is its item's place in the
    box's ``makes``, or -1 while it's shut."""

    def __init__(self, window: CaptureWindow) -> None:
        super().__init__(window)
        self.setObjectName("itemBubble")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.w, self.box = window, window.task_box
        self.store = HomeStore(window)
        self.index = -1
        self._busy = False
        self._was: dict[QLineEdit, str] = {}  # each editor's words as it was filled
        grid = self.grid = QGridLayout(self)
        grid.setContentsMargins(12, 8, 12, 10)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.kind = KindPills(self)
        self.kind.picked.connect(self._set_kind)
        self.kind.turned.connect(lambda by: self._set_kind(self.box.next_kind(self.box.kind_of(self.index), by, self.index)))
        self._row(0, "Kind", self.kind)
        self.who = self.due = self.more = None
        self._labels: list[QLabel] = []
        self.picks = QWidget()
        self.picks_flow = FlowLayout(self.picks)
        self.picks_flow.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.picks, 4, 1)
        self.hide()
        self.box.home = self.store
        self.box.today = lambda: window.ctx.now().date()
        self.box.step.connect(self._from_box)
        self.box.chip_opened.connect(self.open_for)
        self.box.laid.connect(self._laid)

    def _row(self, n: int, words: str, widget: QWidget) -> QLabel:
        label = QLabel(words, objectName="hint")
        self.grid.addWidget(label, n, 0)
        self.grid.addWidget(widget, n, 1)
        return label

    # -- opening and closing --
    def is_open(self) -> bool:
        return self.index >= 0

    def _from_box(self, by: int) -> None:
        self.open_for(0 if by > 0 else len(self.box.makes) - 1)

    def open_for(self, index: int) -> None:
        """Open under item ``index``'s chip, the keyboard on its Kind."""
        if not 0 <= index < len(self.box.makes) or not self.box.kinds_offered:
            return
        self.close_it(back=False)
        self.index = index
        self._make_editors()
        self._fill()
        self._place()
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)
        self.kind.setFocus(Qt.FocusReason.PopupFocusReason)

    def close_it(self, back: bool = True, take: bool = True) -> None:
        """Shut it, taking what its editors read (``take``); ``back``: the cursor in the box."""
        if self.index < 0 or self._busy:
            return
        self._busy = True
        try:
            if take:
                self._take()
            QApplication.instance().removeEventFilter(self)
            self.index = -1
            for ed in self._editors():
                if ed.completer() is not None:
                    ed.completer().popup().hide()
            if back:
                self.box.edit.setFocus(Qt.FocusReason.PopupFocusReason)
            self.hide()
        finally:
            self._busy = False

    def ready(self) -> bool:
        """Before Save: what it holds taken and the bubble shut. False, with the reason said, when words in it can't be read."""
        bad = self._unreadable()
        if bad is not None:
            self.w._fail(f"{bad.said()[1]}.".replace("..", "."), bad)
            return False
        self.close_it(back=False)
        return True

    def _editors(self) -> list:
        return [x for x in (self.who, self.due, self.more) if x is not None]

    def _make_editors(self) -> None:
        """The three editors afresh, on the people, tasks and labels as they are now."""
        for x in [*self._editors(), *self._labels]:
            self.grid.removeWidget(x)
            x.hide()
            x.deleteLater()
        names, today = self.w.names(), self.box.today
        self.who = WhoEdit(names, self)
        self.due = DueEdit(today, self)
        self.due.setPlaceholderText("fri, 15 jan, next week")
        self.more = MoreEdit(names, today, self, last=MORE_FIELDS if self._is_home() else "")
        self._labels = [self._row(1, "Who", self.who), self._row(2, "Due", self.due), self._row(3, "More", self.more)]  # ⋯ on a tile, too faint to read as a label
        self._labels[2].setToolTip("The other fields: a lead, Today, an agenda, urgent, a label, a key date or start")
        self.more.completer().activated.connect(self._completed)

    def _is_home(self) -> bool:
        return self.index == 0 and self.store.active()

    # -- what it shows --
    def _fill(self) -> None:
        """Each editor as the item's fields are."""
        f, today = self.box.fields_of(self.index), self.box.today()
        self.who.setText(tf.who_words(f))
        self.due.setText(tf.due_words(f, today))
        self.more.clear()
        self._was = {self.who: self.who.text(), self.due: self.due.text(), self.more: ""}
        self._sync()

    def _sync(self) -> None:
        """Its kind and picks, and which rows it has."""
        i = self.index
        now = self.box.kind_of(i)
        self.kind.show_kind(now, lambda k: self.box.refusal(i, k))
        only = now == kinds.COLLECTION
        for x in [*self._editors(), *self._labels]:
            x.setVisible(not only)
        while (item := self.picks_flow.takeAt(0)) is not None:
            item.widget().hide()
            item.widget().deleteLater()
        tasks, today = self.w.ctx.model().tasks, self.box.today()
        picks = [] if only else self.box.fields_of(i).more
        for p in picks:
            words = tf.pick_words(p, today, lambda ref: tasks[ref].title if ref in tasks else ref)
            chip = QToolButton(objectName="fact")
            chip.setText(self.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, WIDTH - 120))
            chip.setIcon(icon("close"))
            chip.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the cross after the words
            chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.setAccessibleName(f"Remove {words}")
            chip.setToolTip(f"{words}. Click to take it off.")
            chip.clicked.connect(lambda _=False, x=p: self._unpick(x))
            self.picks_flow.addWidget(chip)
        self.picks.setVisible(bool(picks))
        self._place()

    def _place(self) -> None:
        """Under its chip (the box's left edge while the chip is folded), inside the window."""
        if self.index < 0:
            return
        width = min(WIDTH, self.w.width() - 2 * EDGE)
        self.box.lay.activate()
        chips = self.box.chips()
        chip = chips[self.index] if self.index < len(chips) else None
        at = chip if chip is not None and not chip.isHidden() else self.box
        x = at.mapTo(self.w, QPoint(0, 0)).x()
        y = self.box.mapTo(self.w, QPoint(0, self.box.height() + 4)).y()
        self.grid.activate()
        inner = width - 24 - 10 - max([x.sizeHint().width() for x in self.findChildren(QLabel) if not x.isHidden()], default=0)
        if not self.picks.isHidden():
            self.picks.setFixedHeight(self.picks_flow.heightForWidth(inner))
        self.setFixedWidth(width)
        self.grid.activate()
        self.resize(width, self.grid.sizeHint().height())
        self.move(max(EDGE, min(x, self.w.width() - width - EDGE)), y)

    def _laid(self) -> None:
        """The box laid its chips out again: the bubble follows its own, or shuts when its item was taken off."""
        if self.index < 0 or self._busy:
            return
        if self.index >= len(self.box.makes):
            self.close_it(back=False, take=False)
        else:
            QTimer.singleShot(0, self, self._place)

    # -- what it takes --
    def _unreadable(self):
        """An editor whose words can't be read, or None."""
        if self.index < 0 or self.box.kind_of(self.index) == kinds.COLLECTION:
            return None
        return next((ed for ed in self._editors() if ed.text().strip() != self._was[ed].strip() and not ed.said()[0]), None)

    def _take(self) -> None:
        """What each changed editor reads, given to the item."""
        if self.index >= len(self.box.makes) or self.box.kind_of(self.index) == kinds.COLLECTION:
            return
        f = new = self.box.fields_of(self.index)
        if self._changed(self.who):
            new = replace(new, who=tuple(self.who.people()))
        if self._changed(self.due):
            new = replace(new, due=self.due.value())
        pick = self.more.pick() if self._changed(self.more) else None
        if pick is not None:
            new = new.with_pick(pick)
        if new != f:
            self.box.set_fields(self.index, new)

    def _changed(self, ed) -> bool:
        return ed.text().strip() != self._was[ed].strip() and ed.said()[0]

    def _took(self) -> None:
        """What was typed so far taken, and shown as it reads."""
        self._busy = True
        try:
            self._take()
        finally:
            self._busy = False
        self._fill()

    def _unpick(self, pick: Pick) -> None:
        self.box.set_fields(self.index, self.box.fields_of(self.index).without(pick))
        self._sync()

    def _set_kind(self, kind: str) -> None:
        self.box.set_kind(self.index, kind)
        if self.index >= 0:
            self._sync()

    def _completed(self, _text: str) -> None:
        """A row picked in ⋯'s list: More fields… opens the panel; a kind that takes a value waits for it after its comma; one
        that takes none, or a value, is taken. Once the box's own slot for a pick has put the row in it, which runs after this
        one's signal (release 5.337's second review)."""
        QTimer.singleShot(0, self, self._row_picked)

    def _row_picked(self) -> None:
        ed = self.more
        if self.index < 0 or ed is None:
            return
        text = ed.text()
        if text == MORE_FIELDS:
            ed.clear()
            self._open_panel()
            return
        kind = tf.kind_of(text)
        if kind and "," not in text and kind not in ("today", "urgent"):
            ed.setText(text.strip() + ", ")
            ed.offer()
            self._offer()
        elif ed.pick() is not None:
            self._took()

    def _open_panel(self) -> None:
        self.close_it(back=False)
        self.w.open_new_fields()

    def _offer(self) -> None:
        """The list of the editor with the keyboard, as the tile's bubbles open theirs."""
        ed = next((x for x in (self.who, self.more) if x is not None and x.hasFocus()), None)
        if ed is not None and self.index >= 0:
            c = ed.completer()
            c.setCompletionPrefix(ed.text())  # the whole words, which no row picked puts back (release 5.344, decision 1754)
            c.complete()

    # -- its keys --
    def _stops(self) -> list[QWidget]:
        return [self.kind] if self.box.kind_of(self.index) == kinds.COLLECTION else [self.kind, *self._editors()]

    def _move(self, by: int) -> None:
        """Tab: the next field, round; what the one left reads is taken."""
        stops = self._stops()
        at = next((n for n, x in enumerate(stops) if x.hasFocus()), 0)
        if self._unreadable() is not None:
            return
        self._took()
        target = stops[(at + by) % len(stops)]
        target.setFocus(Qt.FocusReason.TabFocusReason)
        if isinstance(target, QLineEdit):
            target.selectAll() if target is self.due else target.end(False)
        if target in (self.who, self.more) and not target.text():
            QTimer.singleShot(0, self, self._offer)

    def _step(self, by: int) -> None:
        """Ctrl+Tab: the next chip up, then the box's line."""
        if self._unreadable() is not None:
            return
        to = self.index + by
        if 0 <= to < len(self.box.makes):
            self.open_for(to)
        else:
            self.close_it()

    def _list_open(self) -> bool:
        return any(x.completer() is not None and x.completer().popup().isVisible() for x in self._editors())

    def _listing(self, obj: QObject):
        """The editor whose list ``obj`` is, or None."""
        return next((x for x in self._editors() if x.completer() is not None and x.completer().popup() is obj), None)

    def _list_key(self, ed, event) -> bool:
        """A key given to ``ed``'s open list, which gets the keyboard's while it's open and hands what it doesn't use straight
        to the editor, past the app's filters: Tab, Ctrl+Tab and Backspace in an empty More are the bubble's all the same."""
        key = event.key()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            popup = ed.completer().popup()
            chosen = popup.currentIndex().isValid()
            popup.hide()
            forward = key == Qt.Key.Key_Tab and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            words = ed.text().strip()
            if chosen and forward and ed is self.more and (words == MORE_FIELDS or (words in tf.KINDS and ed.pick() is None)):
                self._row_picked()  # a row that waits for its value, or opens the panel, as Enter on it does
                return True
            return self._key(event)
        if key == Qt.Key.Key_Backspace and ed is self.more and not ed.text():
            return self._key(event)
        return False

    def _inside(self, obj: QObject) -> bool:
        return isinstance(obj, QWidget) and (obj is self or self.isAncestorOf(obj))

    def _key(self, event) -> bool:
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            by = -1 if key == Qt.Key.Key_Backtab or mods & Qt.KeyboardModifier.ShiftModifier else 1
            (self._step if ctrl else self._move)(by)
            return True
        if ctrl or mods & Qt.KeyboardModifier.AltModifier:
            return False
        if key == Qt.Key.Key_Backspace and self.more.hasFocus() and not self.more.text():  # its list open or not
            last = self.box.fields_of(self.index).more[-1:]
            if last:
                self._unpick(last[0])
            return True
        if self._list_open():
            return False
        if key == Qt.Key.Key_Escape:
            self.close_it()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._unreadable() is None:
                self.close_it()
            return True
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        """While it's open: its own keys, before Qt's focus chain and the window's; a press elsewhere in the window, or the
        keyboard gone elsewhere in it, takes what it reads and shuts it."""
        if self.index < 0 or self._busy or not isinstance(watched, QWidget):
            return False
        t = event.type()
        listing = self._listing(watched) if t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) else None
        if listing is not None:
            if t == QEvent.Type.KeyPress:
                return self._list_key(listing, event)
            if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                event.accept()
                return True
        elif t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self._inside(watched) and watched.hasFocus():
            if t == QEvent.Type.KeyPress:
                return self._key(event)
            tab = event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
            plain = not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
            if tab or (plain and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter)):
                event.accept()
                return True
        elif t in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn) and watched.window() is self.w and not self._inside(watched):
            if t == QEvent.Type.MouseButtonPress or event.reason() != Qt.FocusReason.ActiveWindowFocusReason:
                self.close_it(back=False)
        elif t == QEvent.Type.Resize and watched is self.w:
            QTimer.singleShot(0, self, self._place)
        return False
