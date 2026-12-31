"""Items and meeting notes in the capture window (mods log round 2, M0048 phase 2, M0049, M0052; release 5.8).

- ``OperatorHighlighter`` colours the content text's operators and tints each line by the item it makes. Its colours
  are shown, never saved: they're not part of the text's formatting.
- ``ItemCards``: a card for each item, beside the content text. Untick one to skip it, or change its title or due
  date: the change stays, even when its line is edited later. Since release 5.246 (the notes tasks plan's decision 1093)
  the tasks are its first card, a list a row each (``page_tasks.PageTasks``, as the task page's Tasks): their name and
  Due typed in place, the Due in words (1089, which retires the task card's date field), and the circle to skip one.
- ``AgendaPanel``: the meeting's open agenda items, each ticked once it's discussed, and Start from the agenda.
- ``RefPopup``: the list @ and # open while typing, narrowing as you type: the task list (``task_list``), which every
  task picker shares since release 5.103, at the text cursor.

Ported from the mockup's ``items.js`` and ``capture.js``. ``docrepo.items`` reads the operators.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QSyntaxHighlighter,
    QTextBlock,
    QTextBlockUserData,
    QTextCharFormat,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from docrepo import items, kinds, page_tasks as pt, tile_fields
from docrepo.dates import long_date, short
from docrepo.markup import esc
from docrepo.meeting_place import parents_named
from docrepo.model import AgendaItem, Model
from docrepo.ui import tile_edit, tokens
from docrepo.ui.tokens import C
from docrepo.ui.icons import icon
from docrepo.ui.look import Help
from docrepo.ui.task_list import MAX_W, MIN_W, ROWS, TaskList
# The names the @ and # list had here before release 5.103 moved them to the task list, for the capture window and the tests.
from docrepo.ui.task_list import HEAD_ROLE as _HEAD, OPTION_ROLE as _OPTION, task_colour  # noqa: F401 - the old names, kept
from docrepo.ui.widgets import ElidedCheck, ElidedLabel

#: Each line's tint, by the part it plays: the item it makes, the new task's own line, or a heading.
TINTS = tokens.LiveMap({"task": "item_task", "note": "item_note", "update": "item_update", "decision": "item_decision", "date": "item_date",
                        "param": "item_date", "heading": "item_heading"})
#: The operators' colours: (text, background).
REF_COLOURS = tokens.LiveMap({"person": ("accent", "info_bg"), "new": ("caution", "caution_bg"), "none": ("text2", "hover"),
                              "task": ("ref_task", "ref_task_bg"), "type": ("caution", "caution_bg")})
#: The words Parse and populate understood, tinted in the text itself (release 5.188, the redesign's decision 861): a fact's
#: ground, and a person's ink and ground. A fact keeps the text's own ink.
UNDERSTOOD = tokens.LiveMap({"fact": "caution_bg", "person": ("accent", "info_bg")})
#: A line's colours: (its tint, each operator's (start, length, a key of ``REF_COLOURS``), and each understood phrase's
#: (start, length, a key of ``UNDERSTOOD``), release 5.188).
NO_COLOURS: tuple[str | None, tuple[tuple[int, int, str], ...], tuple[tuple[int, int, str], ...]] = (None, (), ())


class _Coloured(QTextBlockUserData):
    """The colours a line was last given. It stays with its block as lines come and go above it."""

    def __init__(self, colours: tuple) -> None:
        super().__init__()
        self.colours = colours


class OperatorHighlighter(QSyntaxHighlighter):
    """Colours the operators and tints the lines of the content text, from the last ``items.read``."""

    def __init__(self, doc: QTextDocument) -> None:
        super().__init__(doc)
        self.reading: items.Reading | None = None
        self.kinds: dict[int, str] = {}
        self.understood: list[tuple[str, str]] = []

    def set_reading(self, reading: items.Reading | None) -> None:
        """Take a new reading. Only the lines whose colours change are coloured again, since that lays each one out again
        (release 5.52)."""
        self.reading = reading
        self.kinds = items.line_kinds(reading) if reading else {}
        self._recolour()

    def set_understood(self, phrases: list[tuple[str, str]]) -> None:
        """Tint the words Parse and populate understood (release 5.188, decision 861): each ``(phrase, kind)``, kind "fact" or
        "person", found in a line's own text where it is, so a phrase the owner changes loses its tint by itself. An empty list
        takes every tint off. As with a reading, only the lines whose colours change are coloured again."""
        self.understood = list(phrases)
        self._recolour()

    def _recolour(self) -> None:
        block = self.document().begin()
        while block.isValid():
            shown = block.userData()
            if (shown.colours if shown else NO_COLOURS) != self._colours(block):
                self.rehighlightBlock(block)
            block = block.next()

    def _found_in(self, text: str) -> tuple[tuple[int, int, str], ...]:
        """Where each understood phrase is in a line's text: its first place, a whole match as written, in order; a phrase
        that starts inside an earlier one, or that's shorter than two letters, gives nothing."""
        spans = sorted((at, len(phrase), kind) for phrase, kind in self.understood
                       if len(phrase) >= 2 and (at := text.find(phrase)) >= 0)
        out: list[tuple[int, int, str]] = []
        for start, length, kind in spans:
            if out and start < out[-1][0] + out[-1][1]:
                continue
            out.append((start, length, kind))
        return tuple(out)

    def _colours(self, block: QTextBlock) -> tuple:
        """What the last reading colours a block with, and the understood phrases in it."""
        found = self._found_in(block.text()) if self.understood else ()
        r = self.reading
        n = block.blockNumber()
        if not r or n >= len(r.lines):
            return (None, (), found)
        line = r.lines[n]
        # A list item made with the list buttons has no "- " in its text; one typed as text has. A tile to make (release
        # 5.245) holds its name alone, read with the "**task, " before it, whose colour isn't drawn; since release 5.248 its
        # fields round its name too (``tile_fields.line_fields``), which its pills show instead.
        top = None
        if tile_edit.is_tile(block):
            tile = tile_fields.line_fields(line.text)
            base, top = (-tile.start, tile.end) if tile is not None else (-len(pt.TILE_OP), None)
        else:
            base = 0 if block.textList() is not None else line.off
        return (TINTS.get(self.kinds.get(n, "")),
                tuple((base + x.start, x.end - x.start, "type" if x.kind in ("type", "param") else "task" if x.kind == "task"
                       else "none" if x.none else "new" if x.is_new else "person") for x in line.toks
                      if base + x.start >= 0 and (top is None or x.end <= top)),
                found)

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt's name
        colours = self._colours(self.currentBlock())
        self.setCurrentBlockUserData(_Coloured(colours))
        tint, spans, found = colours
        if tint:
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(tint))
            self.setFormat(0, len(text), fmt)
        for start, length, kind in found:  # under the operators, whose own colours win where they meet
            fmt = QTextCharFormat()
            if kind == "person":
                fg, bg = UNDERSTOOD["person"]
                fmt.setForeground(QColor(fg))
            else:
                bg = UNDERSTOOD["fact"]
            fmt.setBackground(QColor(bg))
            self.setFormat(start, length, fmt)
        for start, length, key in spans:
            fg, bg = REF_COLOURS[key]
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(fg))
            fmt.setBackground(QColor(bg))
            if key == "new":
                fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DashUnderline)
                fmt.setUnderlineColor(QColor(fg))
            self.setFormat(start, length, fmt)


def _take_out(layout, w: QWidget) -> None:
    """One widget leaves a layout and the window at once."""
    layout.removeWidget(w)
    w.hide()
    w.setParent(None)
    w.deleteLater()


def _drop(layout) -> None:
    """Empty a layout at once: its widgets leave the window now, not when Qt gets round to deleting them."""
    while layout.count():
        w = layout.takeAt(0).widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()


def _pretty(text: str) -> str:
    """A parameter's words with its dates as you'd read them: "Due is already Fri 30 Oct"."""
    today = date.today()

    def one(m: re.Match[str]) -> str:
        try:
            return long_date(date.fromisoformat(m.group(0)), today)
        except ValueError:
            return m.group(0)  # a reference number that only looks like a date

    return re.sub(r"\d{4}-\d{2}-\d{2}", one, text)


def _facts(it: items.Item, where: str) -> str:
    who = lambda xs: ", ".join(x.name + (" (new)" if x.is_new else "") for x in xs)  # noqa: E731
    out = []
    if it.kind == "task":
        out.append(f"For {who(it.assignees)}" if it.assignees else "No one yet" if it.none else "")
        out.append(f"lead {who(it.leads)}" if it.leads else "no lead")
        if it.deadline:
            day = date.fromisoformat(it.deadline)
            out.append(f"deadline {short(day, day)}")
        if it.labels:
            out.append(", ".join(it.labels))
        if it.assignee_hours or it.lead_hours:
            out.append(f"{it.assignee_hours or it.lead_hours} h")
        out.append(f"under {where}")
    elif it.kind == "param" and it.op and it.op.task_field == "agenda":  # what goes on the agendas (release 5.133)
        out.append(f"puts {where} on it" if it.where else "a note on its own")
        if it.note:
            out.append(f"note: {it.note}")
    elif it.kind == "param":  # whose field it fills (release 5.38)
        if it.where:
            out.append(f"on {where}")
    elif it.kind == "date" and it.key_date:  # a key date (release 5.31): its dates, its ticks, and whose it is
        kd = it.key_date
        a, b = (date.fromisoformat(kd.start) if kd.start else None), (date.fromisoformat(kd.end) if kd.end else None)
        today = date.today()  # the year shows when it isn't this year's
        out.append(f"on {short(a, today)}" if a and a == b else f"{short(a, today)} to {short(b, today)}" if a and b
                   else f"from {short(a, today)}" if a else f"by {short(b, today)}" if b else "")
        out += ["plant activity" * kd.plant, "deadline" * kd.deadline]
        if it.where:
            out.append(f"on {where}")
    elif it.where:
        out.append(f"{'updates' if it.kind == 'update' else 'on'} {where}" + (f": {it.state}" if it.state else ""))
    return " · ".join(x for x in out if x)


LONG_VALUE = 30  # characters a field's box on a card shows whole at its narrowest


class ItemCard(QFrame):
    """One item: tick, kind, its line, its title, what was read from it, and a task's due date. In the new look its edge is
    its top-level task's colour, and its kind is an icon and a word (decision 9)."""

    changed = Signal(str, str, object)  # key, "off", "title" or "due", value
    go = Signal(int)  # show its line in the content text

    def __init__(self, it: items.Item, where: str, stripe: str | None = None) -> None:
        super().__init__(objectName="itemCard")
        self.key = it.key
        self.setProperty("kind", it.kind if it.on else "off")
        if stripe:
            self.setStyleSheet(f"QFrame#itemCard {{ border-left: 3px solid {stripe if it.on else tokens.colour('stroke_strong')}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 6, 6)
        lay.setSpacing(3)
        top = QHBoxLayout()
        # A project's card says so (release 5.220, decision 971), and a plant event that's one says both.
        name = (("Plant event and project" if it.project else "Plant event") if it.plant_event
                else "Project" if it.project else it.label or items.KIND_NAMES[it.kind])
        self.tick = QCheckBox(name + (f": {it.state}" if it.state else ""))
        self.tick.setIcon(icon("task" if it.kind == "task" else "calendar" if it.kind == "date"
                               else it.kind if it.kind in ("note", "update", "decision") else "note"))
        self.tick.setChecked(it.on)
        self.tick.setEnabled(not it.problem)
        self.tick.setToolTip("Untick to skip it")
        self.tick.toggled.connect(lambda on: self.changed.emit(self.key, "off", not on))
        top.addWidget(self.tick)
        if it.changed:
            top.addWidget(QLabel("changed here", objectName="hint"))  # state, not help
        top.addStretch()
        self.line_at = it.line
        self.line_button = QPushButton(f"line {it.line + 1}", objectName="link")
        self.line_button.setToolTip("Show its line in the content text")
        self.line_button.clicked.connect(lambda: self.go.emit(self.line_at))
        top.addWidget(self.line_button)
        lay.addLayout(top)
        self.title = QLineEdit(_pretty(it.title) if it.kind == "param" else it.title)
        self.title.setAccessibleName(f"{name} title")
        self.title.setEnabled(it.on)
        self.title.setReadOnly(it.kind == "param")  # a field's value is read from its line, and changed there
        self.title.textEdited.connect(lambda text: self.changed.emit(self.key, "title", text))
        lay.addWidget(self.title)
        if it.kind == "param" and len(self.title.text()) > LONG_VALUE:  # it wraps, so it keeps its end: a tie's last word says which end it counts from
            self.title.hide()
            said = QLabel(self.title.text(), objectName="itemValue", textFormat=Qt.TextFormat.PlainText, wordWrap=True)
            said.setEnabled(it.on)
            said.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            lay.addWidget(said)
        facts = QLabel(_facts(it, where) + (f"  <b style='color:{C.critical}'>{esc(_pretty(it.problem))}</b>" if it.problem else ""), objectName="hint")
        facts.setWordWrap(True)
        facts.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(facts)
        # A task's Due field went in release 5.246 (decision 1089): tasks are rows of the Tasks list, their Due typed in words.

    @staticmethod
    def shows(it: items.Item, where: str, stripe: str | None = None) -> tuple:
        """Everything ``__init__`` draws except the item's place, which ``moved`` can change: items alike in this need one
        card, kept. Anything new a card draws goes here too."""
        return (it.kind, it.on, it.plant_event, it.label, it.state, it.changed, it.title, it.problem, it.due, _facts(it, where), stripe)

    def moved(self, it: items.Item) -> None:
        """The same item in another place: a line was added or taken away above it."""
        self.key, self.line_at = it.key, it.line
        self.line_button.setText(f"line {it.line + 1}")


class _UnreadCard(QFrame):
    """An Unread line card (release 5.92): a click goes to its line, as an item's card does."""

    go = Signal(int)

    def __init__(self, line: int) -> None:
        super().__init__(objectName="itemCard")
        self.setProperty("kind", "off")
        self.line = line

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.go.emit(self.line)
        super().mousePressEvent(event)


class ItemCards(QFrame):
    """A card for each item, beside the content text: the tasks first, as the Tasks list's rows (release 5.246)."""

    changed = Signal(str, str, object)
    go = Signal(int)
    open_capture = Signal(str)  # an email's capture, from its Already captured line (release 5.93)
    chain_renamed = Signal(int, str)  # a chain's task to make renamed on its card (release 5.268): its place, its new name

    def __init__(self) -> None:
        super().__init__(objectName="items")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(QLabel("<b>Save makes</b>"))
        self.info_slot = head  # the capture window adds the "i" button here
        head.addStretch()
        self.count = QLabel(objectName="hint")
        head.addWidget(self.count)
        lay.addLayout(head)
        # Where a meeting's follow-ups go, when Save asks (release 5.343, decision 1736): ``ui/meeting_place.where_line``'s words.
        self.where_line = QLabel(objectName="hint")
        self.where_line.setTextFormat(Qt.TextFormat.PlainText)
        self.where_line.setWordWrap(True)
        self.where_line.hide()
        lay.addWidget(self.where_line)
        # The item box's chain (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, decision 1305): a card for
        # each task to make, the lowest first, before the text's tiles: its name, which renames it, and where it goes.
        self.chain_box = QVBoxLayout()
        self.chain_box.setSpacing(6)
        lay.addLayout(self.chain_box)
        self.chain_cards: list[QFrame] = []
        self._chain_shown: list[tuple[int, str, str]] = []
        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(6)
        lay.addLayout(self.cards_box)
        self.hint = Help()  # what the operators do, and how the cards work: with Show hints (decision 7)
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.hint)
        self.cards: list[QWidget] = []  # what cards_box shows, in its order: the tasks' list while there's a task, then each card
        self._rows: list[tuple] = []  # what each card shows (``ItemCard.shows``)
        # The tasks (release 5.246, decision 1093): a row each, in the narrow side's columns. Their name and Due change in place,
        # as a card's did; Who and Today are their line's, written there by ``rewrite_line`` (the line's number, its item's
        # words as read and the changes to them; whether it wrote them), which the capture window sets (``rewrite_in``).
        from docrepo.ui.page_tasks import PageTasks

        self.tasks = PageTasks(self._today, lambda: self._names, narrow=True)
        self.tasks.setObjectName("itemTasks")
        self.tasks.hide()
        self.task_rows: list[pt.Row] = []
        self._names: items.Names | None = None
        self._reading: items.Reading | None = None
        self.rewrite_line: Callable[[int, str, list[pt.Edit]], bool] | None = None
        # A tile to make's Who, Due and Today (release 5.248): kept on its tile, as its bubbles keep them (the line's
        # number, what, the value; whether the line is a tile to make, so it was set).
        self.tile_field: Callable[[int, str, object], bool] | None = None
        # Whether a line of the text is a tile to make: its Due and Today show in its row only, with no card (release 5.248).
        self.tile_line: Callable[[int], bool] | None = None
        t = self.tasks.table
        t.can_rewrite = False
        t.edited.connect(self._task_edited)
        t.state_asked.connect(self._task_menu)
        t.menu_asked.connect(self._task_menu)
        self.tasks.copied.connect(lambda n: self.count.setText(f"Copied {n} task{'s' if n != 1 else ''} as a table"))
        self._own_box: QFrame | None = None
        self._own_said: str | None = None
        # Release 5.92: a card for each ** line that read as nothing, and one for each new person an @ makes, ticked.
        self.extra_box = QVBoxLayout()
        self.extra_box.setSpacing(6)
        lay.insertLayout(lay.indexOf(self.hint), self.extra_box)
        self.unread_cards: list[QFrame] = []
        self.people_ticks: dict[str, QCheckBox] = {}
        self._extra: tuple = ()
        # Release 5.93: an email already captured, with a link to the capture that holds it.
        self.before_box = QVBoxLayout()
        self.before_box.setSpacing(4)
        lay.insertLayout(lay.indexOf(self.hint), self.before_box)
        self.before_notes: list[QLabel] = []

    def say_where(self, words: str) -> None:
        """The line over the follow-ups: "Save asks where these follow-ups go". Gone with no words."""
        self.where_line.setText(words)
        self.where_line.setVisible(bool(words))

    def show_chain(self, cards: list[tuple[int, str, str, str]]) -> None:
        """The item box's items to make (release 5.268, decision 1305; release 5.337, decision 1689), as ``TaskBox.cards``
        gives them: (its place, its name, where it goes, its kind). Each card's name is a field, whose edit renames its item
        to make; its kind and where it goes are its second line. Not rebuilt while one is being renamed."""
        if cards == self._chain_shown or any(c.isAncestorOf(self.focusWidget() or self) for c in self.chain_cards):
            return
        for card in self.chain_cards:
            _take_out(self.chain_box, card)
        self.chain_cards = []
        for index, name, where, kind in cards:
            card = QFrame(objectName="chainCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 6, 10, 6)
            cl.setSpacing(1)
            edit = QLineEdit(name, objectName="chainName")
            edit.setFrame(False)
            edit.setAccessibleName(f"{kinds.MAKE_NAMES[kind]} to make")
            edit.setToolTip(f"{kinds.a_kind(kind).capitalize()} Save makes: type to rename it")
            edit.editingFinished.connect(lambda e=edit, i=index: self.chain_renamed.emit(i, e.text()))
            cl.addWidget(edit)
            cl.addWidget(QLabel(f"{kinds.MAKE_NAMES[kind]}, {where}", objectName="chainUnder"))
            self.chain_box.addWidget(card)
            self.chain_cards.append(card)
        self._chain_shown = list(cards)
        if cards and self.property("empty"):
            self.setProperty("empty", False)
            self.style().unpolish(self)
            self.style().polish(self)

    def editing(self) -> bool:
        """Whether a card's title or due date has the keyboard: the cards aren't rebuilt under you."""
        w = self.focusWidget()
        return w is not None and isinstance(w, QLineEdit) and self.isAncestorOf(w)

    def show_items(self, r: items.Reading | None, own: items.SelfFields | None, where_text: Callable[[items.Item], str], names: items.Names,
                   stripe: Callable[[items.Item], str] | None = None) -> None:
        """Show a reading's items. A card takes some milliseconds to make and this runs whenever typing pauses, so one is made
        only for what no card shows yet. The rest stay, even when a line added above moves them (release 5.52). The tasks
        are the Tasks list's rows (release 5.246), given again each time: a row is no widget of its own."""
        its = r.items if r else []
        self._names, self._reading = names, r
        self.task_rows = self._task_rows(r, where_text)
        self.tasks.table.can_rewrite = self.rewrite_line is not None
        self.tasks.set_rows(self.task_rows)
        in_row = self.in_row(its)
        its_cards = [it for it in its if it.kind != "task" and it.key not in in_row]
        said = None
        if own and own.any:
            parts = [f"Assignees: {', '.join(x.name for x in own.assignees)}" * bool(own.assignees),
                     f"Lead: {', '.join(x.name for x in own.leads)}" * bool(own.leads),
                     f"Also under: {', '.join(names.task_title(t) for t in own.tasks)}" * bool(own.tasks)]
            said = " · ".join(s for s in parts if s)
        if said != self._own_said:
            self._show_own(said)
        spare: dict[tuple, list[ItemCard]] = {}
        for row, card in zip(self._rows, self.cards):
            if card is not self.tasks:  # the tasks' list is one widget, kept: its rows are given again above
                spare.setdefault(row, []).append(card)
        cards, rows = ([self.tasks], [("tasks",)]) if self.task_rows else ([], [])
        for it in its_cards:
            where, edge = where_text(it), stripe(it) if stripe else None
            row = ItemCard.shows(it, where, edge)
            if spare.get(row):
                card = spare[row].pop(0)
                card.moved(it)
            else:
                card = ItemCard(it, where, edge)
                card.changed.connect(self.changed)
                card.go.connect(self.go)
            cards.append(card)
            rows.append(row)
        for left in spare.values():
            for card in left:
                _take_out(self.cards_box, card)
        if self.task_rows:
            self.tasks.show()
        elif self.tasks in self.cards:  # no task now: the list goes out of sight, kept for the next one
            self.cards_box.removeWidget(self.tasks)
            self.tasks.hide()
        first = 0 if self._own_box is None else 1
        for i, card in enumerate(cards):
            held = self.cards_box.itemAt(first + i)
            if held is None or held.widget() is not card:
                self.cards_box.removeWidget(card)
                self.cards_box.insertWidget(first + i, card)
        self.cards, self._rows = cards, rows
        self._show_extra(r)
        on = [it for it in its if it.on and it.key not in in_row]  # what has a row or a card
        counts = [f"{n} {name.lower()}{'s' if n > 1 else ''}" for k, name in items.KIND_NAMES.items() if (n := sum(it.kind == k for it in on))]
        self.count.setText(_and(counts) if counts else "Nothing to make" if its else "")
        self.hint.setText(
            "Each line with an operator is a card, and each task a row of Tasks. Untick a card, or click a task's circle, to skip it; "
            "change a task's name or Due in its row (the Due in words: fri, 15 dec): your change stays even when you edit the line."
            if its or said is not None else
            "A line with an operator is an entry: <b>@Tom</b> makes a task for Tom, <b>@L.Tom</b> makes him its lead, <b>@__</b> a task for no one yet, "
            "<b>#Rigging plan</b> files a note to that task, and <b>**closed,</b>, <b>**u,</b>, <b>**n,</b>, <b>**t,</b>, <b>**decision,</b> "
            "or <b>**event,</b> say what a line is. <b>**due, 5 Nov.</b> or <b>**key date, trial run 1 to 5 Dec, plant activity.</b> fills in "
            "a field: any field, by its name. Type @ or # for a list.")
        empty = not its and said is None and not self.unread_cards and not self.people_ticks and not self._chain_shown
        if self.property("empty") != empty:
            self.setProperty("empty", empty)
            self.style().unpolish(self)
            self.style().polish(self)

    def in_row(self, its: list[items.Item]) -> set[str]:
        """The fields a tile to make's row shows, its Due and Today (release 5.248): no card of their own, and not counted
        apart, as its Who is an assignee (decision 1089 retired the card's Due for the same reason). Save still sets
        each once. A tile's other fields (an agenda, a label, a key date, Start, Lead, Urgent) keep a card each."""
        if self.tile_line is None:
            return set()
        return {it.key for it in its if it.kind == "param" and it.op is not None and it.op.names[0] in ("due", "today")
                and not it.problem and self.tile_line(it.line)}

    # ---- the tasks' rows (release 5.246) ----
    def _today(self) -> date:
        """The day the Due's words are read from: the capture window's own clock, where it has one."""
        ctx = getattr(self.window(), "ctx", None)
        now = getattr(ctx, "now", None)
        return now().date() if callable(now) else date.today()

    def _task_rows(self, r: items.Reading | None, where_text: Callable[[items.Item], str]) -> list[pt.Row]:
        """A row for each task item, in the text's order, a task listed under another task item a step in."""
        if r is None:
            return []
        tasks = [it for it in r.items if it.kind == "task"]
        by_key = {it.key: it for it in tasks}
        out = []
        for it in tasks:
            level, up = 0, it.parent_item
            while up in by_key and level < 6:
                level, up = level + 1, by_key[up].parent_item
            kind = (("Plant event and project" if it.project else "Plant event") if it.plant_event else "Project" if it.project else "")
            said = (kind, f"made {it.state}" if it.state else "", _facts(it, where_text(it)), "changed here" if it.changed else "")
            facts = " · ".join(x for x in said if x)  # the card's words, in the name's tooltip
            out.append(pt.item_row(it, r, order=len(out), level=level, facts=facts))
        return out

    def _task_row(self, key: str) -> pt.Row | None:
        return next((x for x in self.task_rows if x.key == key), None)

    def _task_edited(self, key: str, what: str, value) -> None:
        """A row's change: the name and Due as a card's title and Due were (kept, even when the line is edited later), a
        ``**due,`` sentence on its line unticked so the Due typed here is the one Save uses; Who and Today on its line."""
        row = self._task_row(key)
        if row is None:
            return
        if what == "name":
            self._row_now(replace(row, name=value))
            self.changed.emit(key, "title", value)
        elif what == "due" and self.tile_field is not None and self.tile_field(row.line, what, value):
            self._row_now(replace(row, due=value, due_key=""))  # a tile to make's Due, on its tile (release 5.248)
        elif what == "due":
            self._row_now(replace(row, due=value, due_key=""))
            self.changed.emit(key, "due", value)
            if row.due_key:
                self.changed.emit(row.due_key, "off", True)
        elif what in ("who", "today") and self.tile_field is not None and self.tile_field(row.line, what, value):
            pass  # a tile to make's Who or Today, kept on its tile as its bubble keeps them (release 5.248)
        elif what in ("who", "today") and self.rewrite_line is not None and self._reading is not None and self._names is not None:
            line = self._reading.lines[row.line] if 0 <= row.line < len(self._reading.lines) else None
            if line is None:
                return
            changes = (pt.who_edits(line.text, self._names, [n for _pid, n in value]) if what == "who"
                       else pt.today_edits(line.text, self._names, bool(value)))
            if changes and not self.rewrite_line(row.line, line.text, changes):
                self.count.setText("Its line changed meanwhile: change it there")

    def rewrite_in(self, edit) -> None:
        """Who and Today on a task's row rewrite its line in ``edit``, the capture window's content text (release 5.246)."""
        from docrepo.ui.page_tasks import rewrite_item
        from docrepo.ui.tile_bubbles import set_tile_field

        self.rewrite_line = lambda n, text, changes: rewrite_item(edit, n, text, changes)
        self.tile_field = lambda n, what, value: set_tile_field(edit, n, what, value)
        self.tile_line = lambda n: tile_edit.to_make(edit.document().findBlockByNumber(n))

    def _row_now(self, row: pt.Row) -> None:
        """A row as its change makes it, at once: the capture window reads the text again only for some changes."""
        self.task_rows = [row if x.key == row.key else x for x in self.task_rows]
        self.tasks.set_rows(self.task_rows)

    def _task_menu(self, key: str, at: QPoint) -> None:
        """A task's circle: Save makes it, or skips it; and its line in the text."""
        row = self._task_row(key)
        if row is None:
            return
        menu = QMenu(self)
        make = menu.addAction("Save makes it")
        make.setCheckable(True)
        make.setChecked(not row.off)
        make.setEnabled(not row.problem)
        make.toggled.connect(lambda on: self.changed.emit(key, "off", not on))
        menu.addAction(f"Show its line (line {row.line + 1})", lambda: self.go.emit(row.line))
        self.run_menu(menu, at)
        menu.deleteLater()

    def run_menu(self, menu: QMenu, at: QPoint) -> None:
        """Show a menu and wait for it. Tests replace it."""
        menu.exec(at)

    def show_captured_before(self, notes: list[tuple[str, str]]) -> None:
        """For each email a capture already holds: its sentence, and Open it, which shows that capture's page."""
        for w in self.before_notes:
            self.before_box.removeWidget(w)
            w.deleteLater()
        self.before_notes = []
        for text, cid in notes:
            note = QLabel(f"{esc(text)} <a href='{esc(cid)}'>Open {esc(cid)}</a>. Save keeps it again, as a capture of its own.",
                          objectName="hint")
            note.setWordWrap(True)
            note.linkActivated.connect(self.open_capture)
            self.before_box.addWidget(note)
            self.before_notes.append(note)

    def _show_extra(self, r: items.Reading | None) -> None:
        """The Unread line cards and the new people's ticks (release 5.92, the review's F6), made again only when they change,
        so a tick isn't rebuilt under the pointer."""
        unread, people = (tuple(r.unread), tuple(r.new_people)) if r else ((), ())
        if (unread, people) == self._extra:
            return
        self._extra = (unread, people)
        while self.extra_box.count():
            w = self.extra_box.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.unread_cards, self.people_ticks = [], {}
        for n, text in unread:
            card = _UnreadCard(n)
            card.go.connect(self.go)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(8, 5, 6, 6)
            cl.addWidget(QLabel(f"<b>Unread line</b>  <span style='color:{C.text2}'>line {n + 1}</span>"))
            words = QLabel(f"This ** line wasn't read; check its name and comma. <i>“{esc(text[:120])}”</i> Save keeps it as it is.",
                           objectName="hint")
            words.setWordWrap(True)
            cl.addWidget(words)
            self.extra_box.addWidget(card)
            self.unread_cards.append(card)
        for name, on in people:
            tick = QCheckBox(f"Add {name} to people")
            tick.setChecked(on)
            tick.setToolTip(f"Saving adds {name} to the people list, as @{name} names no one there yet. Untick it if that's a slip: "
                            f"the line's item is then for no one yet.")
            tick.toggled.connect(lambda checked, name=name: self.changed.emit(items.PEOPLE_KEY, name.lower(), checked))
            self.extra_box.addWidget(tick)
            self.people_ticks[name] = tick

    def _show_own(self, said: str | None) -> None:
        """The new task's own card, above the items, while its first line says anything."""
        if self._own_box is not None:
            _take_out(self.cards_box, self._own_box)
            self._own_box = None
        self._own_said = said
        if said is None:
            return
        box = QFrame(objectName="itemCard")
        box.setProperty("kind", "self")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(8, 5, 6, 6)
        bl.addWidget(QLabel(f"<b>The new task</b>  <span style='color:{C.text2}'>its first line</span>"))
        facts = QLabel(said, objectName="hint")
        facts.setWordWrap(True)
        bl.addWidget(facts)
        self.cards_box.insertWidget(0, box)
        self._own_box = box


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


class AgendaPanel(QFrame):
    """The meeting's open agenda items, each ticked once the notes discuss it, and Start from the agenda."""

    ticked = Signal(int, bool)  # agenda item ID, discussed
    start = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="agendaPanel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(5)
        head = QHBoxLayout()
        self.title = ElidedLabel()  # a meeting's name can be long: it ends in "…", and the count keeps its room
        self.title.setFont(tokens.ui_font(semibold=True))
        head.addWidget(self.title, 1)
        self.info_slot = head
        self.count = QLabel(objectName="hint")
        head.addWidget(self.count)
        lay.addLayout(head)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(3)
        lay.addLayout(self.rows)
        row = QHBoxLayout()
        self.start_button = QPushButton("Start from the agenda")
        self.start_button.setToolTip("Put each open item in the notes: a task as a # heading, a note on its own as an “Agenda:” line")
        self.start_button.clicked.connect(self.start)
        row.addWidget(self.start_button)
        row.addStretch()
        lay.addLayout(row)
        self.hint = Help()
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.hint)
        self.boxes: dict[int, QCheckBox] = {}

    def show_agenda(self, m: Model, meeting: str | None, open_items: list[AgendaItem], done: Callable[[AgendaItem], bool]) -> None:
        """Show an agenda's open items, each with a box ticked by ``done``; just the title with none. ``meeting`` is the
        agenda's target: a meeting task, or since release 5.223 (decision 984) a person or a task a new meeting's Today row
        brought, named as an agenda target is ("Agenda of Tom Becker")."""
        _drop(self.rows)
        self.boxes = {}
        if not meeting:
            self.title.setText("Agenda")
            self.count.setText("")
            self.hint.setText("A new meeting has no agenda yet. Pick a meeting at the top to work through its agenda here.")
            self.start_button.hide()
            return
        self.title.setText(f"Agenda of {m.target_name(meeting)}")
        n = 0
        for a in open_items:
            text = (m.task(a.subject).title + (f"  ·  {a.note}" if a.note else "")) if a.subject else a.note
            box = ElidedCheck(text)
            box.setToolTip(f"{text}\n\nTicked items close as Discussed when you save")
            box.setChecked(done(a))
            n += box.isChecked()
            box.toggled.connect(lambda on, i=a.id: self.ticked.emit(i, on))
            self.rows.addWidget(box)
            self.boxes[a.id] = box
        self.count.setText(f"{n} of {len(open_items)} discussed" if open_items else "No open items")
        self.start_button.setVisible(bool(open_items))
        self.hint.setText("Ticked items close as Discussed when you save. An item is ticked for you once its heading has notes under it."
                          if open_items else "")


#: The @ and # list (release 5.65, decision 310): as wide as its longest row, between these, and this many rows in view
#: before it scrolls. It never scrolls sideways: a scroll bar there hid a lone row's name.
REF_MIN_W, REF_MAX_W, REF_ROWS = MIN_W, MAX_W, ROWS


class RefPopup(TaskList):
    """The list @ and # open while typing the content text: Up and Down move, Enter or Tab picks, Esc closes it. For #,
    Right on a task with open subtasks lists them under the task itself, and Left goes back up (release 5.65, decisions
    311 and 312); typing goes back to the search, as the text box shows a new list. Its rows, levels and keys are the task
    list's (``task_list.TaskList``, release 5.103), which every task picker shares; this adds where it shows, at the text
    cursor."""

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setObjectName("refPopup")
        self._at, self._above = QPoint(), None
        #: Set by the content text for a list with nothing to pick, whose keys go on to the text (release 5.231).
        self.says_only = False
        self.hide()

    def show_options(self, options: list[items.Option], at: QPoint, above: int | None = None) -> None:
        """The list for what's typed, at ``at`` (in its parent, or on the screen when it's a window of its own), or
        with its foot at ``above`` when it wouldn't fit under the cursor."""
        self._at, self._above = QPoint(at), above
        self.show_rows(options)
        self.show()
        self.raise_()

    def _area(self) -> QRect:
        if self.isWindow():
            return super()._area()
        parent = self.parentWidget()
        return parent.rect().adjusted(4, 4, -4, -4) if parent is not None else QRect(0, 0, REF_MAX_W, 600)

    def _fit(self, rows) -> None:
        """Size it to its rows, and keep it in view: under the cursor, or above it when it wouldn't fit there."""
        super()._fit(rows)
        area = self._area()
        x = max(area.left(), min(self._at.x(), area.right() - self.width()))
        y = self._at.y()
        if y + self.height() > area.bottom() and self._above is not None:
            y = self._above - self.height()
        self.move(x, max(area.top(), min(y, area.bottom() - self.height())))

    def handle_key(self, key: int) -> bool:
        """A key typed in the content text while the list is open; True when the list used it. A list the text marks
        ``says_only`` (``**agenda, cal …`` with nothing to pick: Outlook's events off, Outlook closed, or none linked;
        release 5.231) only says why: every key but Esc goes to the text, Enter and Tab closing it."""
        if not self.isVisible():
            return False
        if key == Qt.Key.Key_Escape:
            self.hide()
            return True
        if self.says_only and self.current() is None:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self.hide()
            return False
        return super().handle_key(key)


#: Where a follow-up goes when its meeting has no project or task (release 5.343, decision 1736): Save asks.
ASKED_AT_SAVE = "asked at Save"


def where_text(it: items.Item, home: str, names: items.Names, r: items.Reading, follow_home: str | None = None) -> str:
    """Where an item goes, in words: "Business team meeting 8 Oct and Reactor impeller upgrade". In meeting notes
    (``follow_home``, the meeting's home task's name; release 5.142, decision 610) a task goes under its # tasks, else
    under that, never under the meeting; and under the parents its own ``**parent,`` names (release 5.343) in its place."""
    out = []
    named = any(w.kind == "task" for w in it.where)
    own = parents_named(r, it) if follow_home is not None and it.kind == "task" else []
    for w in it.where:
        if w.kind == "quick":
            out.append("Quick tasks")
        elif w.kind == "home" and follow_home is not None and it.kind == "task":
            if not named:
                out += [names.task_title(x) for x in own] or [follow_home]
        elif w.kind == "home":
            out.append(home or "the capture's task")
        elif w.kind == "item":
            parent = next((x for x in r.items if x.key == w.ref), None)
            out.append(f"“{parent.title}”" if parent else "the task above")
        else:
            out.append(names.task_title(w.ref or ""))
    return _and(out)
