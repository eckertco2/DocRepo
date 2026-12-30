"""The item box (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, release E, decisions 1304 and 1305; called
the task box until release 5.337): the capture window's box where a capture's home, the item it goes on, is typed or picked,
and where a chain of items to make is typed. It takes the task button's place on the window's top line; the pinned window keeps
its button and the task picker.

**What's made is a task, a project or a collection** (release 5.337, the design workspace's docs/mods/capture-two-parts-plan.md,
decisions 1667 to 1671). The Make row carries the three as pills, Task lit: Left and Right on it change them, or a click on a
pill, and the line under it says what the one lit is. A chip shows its kind by its colour and symbol, and a click on one still to
make turns it into the next. A kind that can't be made there (``refusal``, the window's) is grey, its tooltip saying why. The
next Make row starts at Task again. The code's names (``TaskBox``, ``task_box``) stay.

**An item to make's fields** (decisions 1683 to 1686): Ctrl+Tab in the box, or a double-click on a chip, opens its bubble
(``ui/item_bubble.py``); what it was given shows beside its name ("+ order seals · Mike · Fri 15 Jan"), the rest in the chip's
tooltip.

**Naming under an item** (``start_under``, decision 1688): a new item on an item that's there. The box shows that item's crumbs
and asks for a name; its rows are that item's open subtasks that match, a pick making one the home instead, then Make, which ends
the chain on it. Backspace in the empty box leaves the naming, the item itself the home.

**At rest** it shows the chain picked as crumbs, top down: "Reactor impeller upgrade › + pump trials › + order seals", a
task to make with a "+" and a dashed edge, then the grey words the button had ("from #", "from conversation"). With nothing
picked, its placeholder is the window's None words. Typed in, its list drops under it: a ``RefPopup`` the box drives, as
``search_scope.ScopeList`` drives one, so the box keeps the keyboard. Its rows are the task picker's (``task_rows``), with
a row of the box's own first (No item, No parent) and **+ Make “words”** last.

**Keys:** typing filters; Up and Down move; Enter picks the row chosen (the first unless moved), and Tab does when words are
typed or a row was moved to, else Tab goes on as Tab does; Esc closes the list (a second Esc hides the window); Backspace in
the empty box takes the chain's last link off; typing over a finished chain starts afresh.

**The chain** (decision 1305): + Make adds an item to make, and the box asks "Under which item?". Its list then offers No
parent first; picking an existing task, or No parent, ends the chain, as Enter with nothing typed does (No parent). A path
typed with ``>`` ("reactor > pump trials > order seals") is one row, the whole chain: its first part matched as the list
matches, each next part among the task before's subtasks by a title starting with its words, and the parts that match
nothing to make. Nothing is made until Save (``save.save_capture``, ``CaptureDraft.chain``). In meeting notes (release
5.328, decision 1616) it's kept and typed the same way, and Save makes the meeting under its lowest task.

The existing task at the chain's top is the capture window's picked task (``CaptureWindow.task``), which the window shows
here (``show_task``); the tasks to make are the box's (``makes``, the lowest first).

The meeting workspace's Under is this box too (release 5.314, decision 1519), by two hooks: ``extra_rows`` gives rows of its
own for what's typed, before the tasks (the parents its other blocks are making), a pick of one sending its ``ref``; and
``made_words`` says what makes a task to make, there not a save.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Protocol

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QToolTip, QWidget

from docrepo import items, kinds
from docrepo.model import Model
from docrepo.tile_fields import Fields, details, field_people, pick_words
from docrepo.ui import motion, tokens
from docrepo.ui.icons import tinted
from docrepo.ui.items_panel import RefPopup
from docrepo.ui.task_list import OPTION_ROLE, Row, TaskRowDelegate, Words, subtask_options, task_mark
from docrepo.ui.task_picker import NO_MATCH, task_rows

#: The box's question while a chain's top is still to say: its placeholder and its list's heading.
UNDER = "Under which item?"
#: The same where only tasks are made (the meeting workspace).
UNDER_TASK = "Under which task?"
#: Update's words with nothing picked, and the list's line when nothing matches and nothing can be made.
UPDATE_NONE = "Which item? Type to find it"
NO_TASK_MATCHES = "No item matches"
#: What makes a task to make, as its row says it: saving the capture; the meeting workspace says Make tasks (release 5.314).
MADE = "made when you save"
PATH_SUB = "The whole chain: + marks an item to make"
#: The symbols a project's and a collection's chip have before their names, as release 5.340 draws them.
SYMBOLS = {kinds.PROJECT: "kind-project", kinds.COLLECTION: "folder"}
#: Between the crumbs, as the box's words say them.
SEP = " › "


def _live(t) -> bool:
    return not t.discarded and t.state != "Closed"


class _BoxRowDelegate(TaskRowDelegate):
    """The # list's rows, a Make row and a whole chain's in the accent, semibold (board A). Since release 5.337 a Make row ends
    with its kinds as pills (decision 1669), the one lit filled, one that can't be made there grey."""

    PILL_PAD, PILL_GAP, PILL_H = 8, 4, 20

    def __init__(self, popup: _BoxList) -> None:
        super().__init__(popup)
        self.list = popup

    def pills(self, o: Row, rect: QRect) -> list[tuple[str, QRect]]:
        """The Make row's pills in the row at ``rect``, each (its kind, its box); none for another row."""
        if self.list.make_kinds is None or not self.list.is_make(o):
            return []
        fm = QFontMetrics(self.small)
        widths = [fm.horizontalAdvance(kinds.MAKE_NAMES[k]) + 2 * self.PILL_PAD + 2 for k in kinds.MAKES]
        x = rect.left() + rect.width() - self.PAD - sum(widths) - self.PILL_GAP * (len(widths) - 1)
        out = []
        for kind, w in zip(kinds.MAKES, widths, strict=True):
            out.append((kind, QRect(x, rect.top() + (rect.height() - self.PILL_H) // 2, w, self.PILL_H)))
            x += w + self.PILL_GAP
        return out

    def natural_width(self, o: Row, head: bool) -> int:
        boxes = self.pills(o, QRect(0, 0, 0, self.row_height()))
        return super().natural_width(o, head) + (self.GAP + sum(b.width() + self.PILL_GAP for _k, b in boxes) if boxes else 0)

    def paint(self, p: QPainter, option, index) -> None:
        o = index.data(OPTION_ROLE)
        boxes = self.pills(o, option.rect)
        super().paint(p, option, index)
        if not boxes:
            return
        rect = option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        first = boxes[0][1].left() - self.GAP
        name = QFontMetrics(self.name_font(o, False)).horizontalAdvance(o.label)
        if rect.left() + self.PAD + self.SLOT + 8 + name > first:  # a long name: cut before the pills, not under them
            p.fillRect(QRect(first, rect.top() + 2, rect.right() - first - 5, rect.height() - 4), QColor(tokens.colour("content")))
        now, refused = self.list.make_kinds()
        fm = QFontMetrics(self.small)
        p.setFont(self.small)
        for kind, box in boxes:
            lit = kind == now
            edge = QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5)
            p.setPen(QPen(QColor(tokens.colour("accent_fill" if lit else "stroke_strong")), 1))
            p.setBrush(QColor(tokens.colour("accent_fill" if lit else "content")))
            p.drawRoundedRect(edge, self.PILL_H / 2, self.PILL_H / 2)
            p.setPen(QColor(tokens.colour("on_accent" if lit else "disabled" if refused(kind) else "text2")))
            p.drawText(box.left() + self.PILL_PAD + 1, int(box.top() + (box.height() + fm.ascent() - fm.descent()) / 2), kinds.MAKE_NAMES[kind])
        p.restore()

    def name_font(self, o: Row, head: bool):
        if not isinstance(o, Words) and o.add:
            return self.bold
        return super().name_font(o, head)

    def ink(self, o: Row) -> str:
        return tokens.colour("accent") if not isinstance(o, Words) and o.add else super().ink(o)


class _BoxList(RefPopup):
    """The box's list: the # list, with the Make row's pills (release 5.337, decision 1669). A click on a pill sends its kind
    (``pill``) and picks nothing; a pill that can't be chosen says why in its tooltip."""

    pill = Signal(str)

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        #: The kind lit and why a kind can't be made there, or None when the box offers no kinds.
        self.make_kinds: Callable[[], tuple[str, Callable[[str], str]]] | None = None
        self.is_make: Callable[[Row], bool] = lambda _o: False
        self._on_pill = False
        self.delegate = _BoxRowDelegate(self)
        self.setItemDelegate(self.delegate)

    def pill_at(self, pos: QPoint) -> str | None:
        """The pill at ``pos`` in the viewport, by its kind."""
        item = self.itemAt(pos)
        if item is None:
            return None
        return next((k for k, box in self.delegate.pills(item.data(OPTION_ROLE), self.visualItemRect(item)) if box.contains(pos)), None)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        kind = self.pill_at(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
        self._on_pill = kind is not None
        if kind is not None:
            self.pill.emit(kind)
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._on_pill:  # the click was the pill's: the row isn't picked
            self._on_pill = False
            return
        super().mouseReleaseEvent(event)

    def viewportEvent(self, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.ToolTip:
            kind = self.pill_at(event.pos())
            if kind is not None:
                QToolTip.showText(event.globalPos(), self.pill_tip(kind), self)
                return True
        return super().viewportEvent(event)

    def pill_tip(self, kind: str) -> str:
        """A pill's tooltip: why it can't be made there, else what it is."""
        assert self.make_kinds is not None
        return self.make_kinds()[1](kind) or kinds.MAKE_SAYS[kind]


class Crumb(QLabel):
    """A chip in the box: an item's name, with its kind's symbol before it for a project or a collection (release 5.337,
    decision 1670). One still to make sends ``pressed`` when it's clicked, which turns it into the next kind."""

    pressed = Signal()

    def __init__(self, words: str, kind: str, make: bool, ghost: bool = False) -> None:
        super().__init__(words)
        self.setObjectName("crumb")
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.setMinimumWidth(1)  # the box folds its crumbs itself (``_fit_crumbs``), so they never widen the window
        self.kind, self.make = kind, make
        self.setProperty("kind", kind)
        self.setProperty("make", make)
        self.setProperty("ghost", ghost)
        self.flips = make  # not in the meeting workspace, which makes tasks only
        if make:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        symbol = SYMBOLS.get(self.kind)
        if symbol:
            p = QPainter(self)
            ink = ("project_ink" if self.kind == kinds.PROJECT else "text2") if self.make else ("project" if self.kind == kinds.PROJECT else "text2")
            p.drawPixmap(7, (self.height() - 14) // 2, tinted(symbol, tokens.colour(ink), 14, self.devicePixelRatioF()))
            p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.flips and event.button() == Qt.MouseButton.LeftButton:
            event.accept()  # the chip's, not the box's: the list doesn't open
            self.pressed.emit()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.mousePressEvent(event)  # the second press of a double-click, which the box tells by its time


class HomeFields(Protocol):
    """Where the lowest item's fields are kept when it isn't the box (``item_bubble.HomeStore``), and whether they're there."""

    def active(self) -> bool: ...
    def read(self) -> Fields: ...
    def write(self, new: Fields) -> None: ...


class TaskBox(QFrame):
    """The box. ``picked`` sends the task a pick ended the chain on, or None (None, No parent); ``unpicked`` says the existing
    task at the chain's top was taken off (Backspace, or typing over it); ``links_changed`` that the tasks to make changed;
    ``go_on`` that Enter was pressed with the chain finished and nothing typed; ``left`` that the cursor left the box for
    another place in the window. ``step`` and ``chip_opened`` ask for an item to make's bubble (``ui/item_bubble.py``)."""

    picked = Signal(object)
    unpicked = Signal()
    links_changed = Signal()
    go_on = Signal()
    left = Signal()
    step = Signal(int)  # Ctrl+Tab (1) or Ctrl+Shift+Tab (-1) in the box (decision 1683)
    chip_opened = Signal(int)  # a chip to make double-clicked, by its place in ``makes``
    laid = Signal()  # the chips were laid out or folded again: a bubble goes back under its own

    def __init__(self, window: QWidget, model_fn: Callable[[], Model], first: Callable[[], list[str]] | None = None) -> None:
        super().__init__()
        self.setObjectName("taskBox")
        self.setProperty("focused", False)
        self.window_ = window
        self.model_fn = model_fn
        self.first = first  # Now's tasks, listed first with nothing typed (decision 1147's)
        self.model: Model | None = None
        #: What the list's first row is with nothing typed: "note" (No item), "new_task" (No parent) or "update" (none).
        self.kind = "note"
        self.quick = False  # quick mode's None words for New task
        #: The tasks to make, the lowest first: the note's (or the new task's parent) is ``makes[0]``.
        self.makes: list[str] = []
        #: What each is made as, beside ``makes`` (release 5.337): read by ``kind_of``, as the meeting workspace sets ``makes``
        #: alone.
        self.kinds: list[str] = []
        #: What each one's bubble was given (decision 1685), beside ``makes`` as ``kinds`` is: read by ``fields_of``. The home's
        #: own, ``makes[0]``'s, are the window's New task fields when ``home`` is set (decision 1686).
        self.fields: list[Fields] = []
        #: Where the home's fields are, when it isn't here.
        self.home: HomeFields | None = None
        self.today: Callable[[], date] = date.today
        self.kinds_offered = True  # not in the meeting workspace, which makes tasks only
        self._make_kind = kinds.TASK  # the Make row's, a task again for each
        #: Why an item to make at this place in ``makes`` can't be this kind, in words, or "" (decision 1671): the window's.
        self.refusal: Callable[[int, str], str] = lambda _i, _kind: ""
        self.naming = False  # asking for the name of a new item under the item shown (``start_under``)
        self.path_kinds: list[str] = []  # the kinds of ``path``'s items, for their chips
        self._made_row: items.Option | None = None
        #: A pick said the top: No parent with a chain, or None with none.
        self.ended = False
        #: What the window shows: its picked task, the titles on that task's path (top down), the grey words after them,
        #: the placeholder with nothing picked, and the new task's own crumb.
        self.task_id: str | None = None
        self.path: list[str] = []
        self.note = ""
        self.none_words = ""
        self.ghost: str | None = None
        self.make = True  # whether + Make is offered: not for Make it a task (in meeting notes too since release 5.328)
        #: The meeting workspace's hooks (release 5.314): rows of its own for the words typed, and what makes a task to make.
        self.extra_rows: Callable[[str], list[items.Option]] | None = None
        self.made_words = MADE
        self.list_above = False  # its list goes over the box, not over its words, where there's no room under it
        self.tip = ""  # the tooltip the window gives it (a conversation's), else its words
        self._laid_width = -1
        self._laying = False  # while the parts are laid out or folded: a resize then is the layout's own
        self._moved = False  # a row was moved to with Up or Down since the list was last filled
        self._press: tuple[int, str, QElapsedTimer] | None = None  # the last press on a chip: its place, its kind before, when
        self._shown_fields: list[tuple[str, str]] = []  # beside each of ``makes``, as last laid out
        self._special: dict[items.Option, tuple] = {}  # the box's own rows: None, No parent, Make and a whole chain
        self._parts: list[QWidget] = []  # the crumbs, their separators and the note, as laid out
        self.setFixedHeight(tokens.SIZE["task_box"])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.lay = QHBoxLayout(self)
        self.lay.setSpacing(4)
        self.edit = QLineEdit()
        self.edit.setObjectName("taskBoxEdit")
        self.edit.setFrame(False)
        self.edit.setAccessibleName("The item")
        self.edit.textEdited.connect(self._typed)
        self.edit.installEventFilter(self)
        self.setFocusProxy(self.edit)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self._set_focused(False)
        self.popup = _BoxList(window)
        self.popup.make_kinds = lambda: (self._make_kind, lambda k: self.refusal(len(self.makes), k))
        self.popup.is_make = lambda o: self.kinds_offered and o is not None and o == self._made_row
        self.popup.pill.connect(self.set_make_kind)
        self.popup.min_width = self.popup.max_width = tokens.SIZE["task_box_list"]
        self.popup.subtasks = lambda task_id: subtask_options(self._model(), task_id, lambda k: _live(k) and k.state != "Parked")
        self.popup.task_info = lambda task_id: task_mark(self._model(), task_id)
        self.popup.picked.connect(self._choose)
        self._lay_out()

    def _model(self) -> Model:
        if self.model is None:
            self.model = self.model_fn()
        return self.model

    # ---- the chain ----
    def question(self) -> str:
        """What it asks while a chain's top is still to say."""
        return UNDER if self.kinds_offered else UNDER_TASK

    def asking(self) -> bool:
        """Whether the box asks Under which item?: an item to make whose top isn't said yet."""
        return bool(self.makes) and self.task_id is None and not self.ended

    def finished(self) -> bool:
        """Whether an item, No item or No parent was picked (or the window's item is shown): typing starts afresh."""
        return (self.task_id is not None or self.ended) and not self.naming

    def kind_of(self, index: int) -> str:
        """What an item to make is made as."""
        return kinds.make_kind(self.kinds[index]) if 0 <= index < len(self.kinds) else kinds.TASK

    def make_kinds(self) -> list[str]:
        """``kind_of`` for each of ``makes``, the lowest first."""
        return [self.kind_of(i) for i in range(len(self.makes))]

    def set_kind(self, index: int, kind: str) -> None:
        """Make an item to make a task, a project or a collection, unless it can't be one there."""
        if not 0 <= index < len(self.makes) or kind == self.kind_of(index) or self.refusal(index, kind):
            return
        self.kinds = self.make_kinds()
        self.kinds[index] = kinds.make_kind(kind)
        self.links_changed.emit()
        self._lay_out()

    def flip(self, index: int) -> None:
        """A chip clicked (decision 1670): Task, Project, Collection and round again, passing over one that can't be."""
        self.set_kind(index, self.next_kind(self.kind_of(index), 1, index))

    def _pressed(self, index: int) -> None:
        """A press on a chip to make: it flips the kind. The second press of a double-click puts the kind back and opens the
        chip's bubble instead (decision 1683). The flip draws the chips again, so Qt may call the second an ordinary press on a
        new chip: it's told by its place and the time since."""
        last, self._press = self._press, None
        clock = QElapsedTimer()
        clock.start()
        if last is not None and last[0] == index and last[2].elapsed() <= QApplication.doubleClickInterval():
            self._press = (index, "", clock)  # a third press just after, or Qt's own word of the second, does nothing more
            if last[1]:
                self.set_kind(index, last[1])
                self.chip_opened.emit(index)
            return
        self._press = (index, self.kind_of(index), clock)
        self.flip(index)

    def fields_of(self, index: int) -> Fields:
        """What an item to make's bubble was given; the home's as the window's New task fields have it."""
        if index == 0 and self.makes and self.home_elsewhere():
            assert self.home is not None
            return self.home.read()
        return self.fields[index] if 0 <= index < len(self.fields) else Fields()

    def home_elsewhere(self) -> bool:
        """Whether the lowest item's fields are the window's (decision 1686), not the box's."""
        return self.home is not None and self.home.active()

    def follow_fields(self) -> None:
        """The chips laid out again when the fields beside them changed elsewhere (Today's button, a draft's fields)."""
        if self.makes and [self.shown_fields(i) for i in range(len(self.makes))] != self._shown_fields:
            self._lay_out()

    def set_fields(self, index: int, fields: Fields) -> None:
        """Give an item to make its fields, shown beside its chip."""
        if not 0 <= index < len(self.makes) or fields == self.fields_of(index):
            return
        if index == 0 and self.home_elsewhere():
            assert self.home is not None
            self.home.write(fields)
        else:
            self.fields = self.own_fields()
            self.fields[index] = fields
        self.links_changed.emit()
        self._lay_out()

    def own_fields(self) -> list[Fields]:
        """``fields``, one for each of ``makes``."""
        return (self.fields + [Fields()] * len(self.makes))[:len(self.makes)]

    def shown_fields(self, index: int) -> tuple[str, str]:
        """The words beside a chip ("Mike · Fri 15 Jan", ``tile_fields.details``), and its tooltip's lines: everyone and each of
        ⋯'s picks (decision 1684). None for a collection, whose fields are kept but not made."""
        f = self.fields_of(index) if self.kinds_offered and self.kind_of(index) != kinds.COLLECTION else Fields()
        if not f:
            return "", ""
        today = self.today()
        tasks = self._model().tasks
        picks = [pick_words(p, today, lambda i: tasks[i].title if i in tasks else i) for p in f.more]
        who = ["Who: " + ", ".join(n for _pid, n in f.who)] if f.who else []
        return details(field_people(f), f.due, today)[0], "\n".join([*who, *picks])

    def next_kind(self, kind: str, by: int, index: int) -> str:
        at = kinds.MAKES.index(kind)
        for n in range(1, len(kinds.MAKES)):
            k = kinds.MAKES[(at + by * n) % len(kinds.MAKES)]
            if not self.refusal(index, k):
                return k
        return kind

    def set_make_kind(self, kind: str) -> None:
        """The Make row's kind (decision 1669), by Left and Right or a pill; one that can't be made there stays as it is."""
        if self.refusal(len(self.makes), kind):
            return
        self._make_kind = kinds.make_kind(kind)
        for i in range(self.popup.count()):
            item = self.popup.item(i)
            if item.data(OPTION_ROLE) == self._made_row:
                item.setText(self._made_words())
                under = self.popup.item(i + 1)
                if under is not None:
                    under.setData(OPTION_ROLE, Words(kinds.MAKE_SAYS[self._make_kind], heading=False))
                    under.setText(kinds.MAKE_SAYS[self._make_kind])
        self.popup.viewport().update()

    def _made_words(self) -> str:
        """The Make row in a screen reader's words: its name and what it makes."""
        o = self._made_row
        return f"{o.label if o else ''}, {kinds.a_kind(self._make_kind)}. Left and Right change it."

    def start_under(self, task_id: str) -> None:
        """Ask for the name of a new item under ``task_id``, the item shown (decision 1688)."""
        if task_id and self.task_id == task_id and not self.makes:
            self.naming = True
            self._lay_out()

    def stop_naming(self) -> None:
        """Leave the naming: the item shown is the home itself."""
        if self.naming:
            self.naming = False
            self._lay_out()

    def words(self) -> str:
        """The words typed and not picked."""
        return self.edit.text().strip()

    def chain(self) -> list[dict]:
        """The chain as a draft keeps it (decision 1305): the lowest first, each ``{"make": name, "kind": kind}``
        (its kind since release 5.337, a task when there's none; ``"fields"`` too, what its bubble was given), then ``{"task": id}``
        for the existing task it ended on, or ``{"task": None}`` for No parent."""
        links: list[dict] = [{"make": n, "kind": self.kind_of(i)} for i, n in enumerate(self.makes)]
        for i, link in enumerate(links):
            if self.fields_of(i) and not (i == 0 and self.home_elsewhere()):  # the window's fields keep the home's
                link["fields"] = self.fields_of(i).dumps()
        if self.makes and self.task_id:
            links.append({"task": self.task_id})
        elif self.makes and self.ended:
            links.append({"task": None})
        return links

    def set_chain(self, links: list[dict], task_there: bool) -> None:
        """A draft's chain back (``chain``'s form). ``task_there``: its existing task is still there, as the window has it;
        when it's gone, the box asks Under which item? again."""
        made = [x for x in links if isinstance(x, dict) and x.get("make")]
        self.makes = [str(x["make"]) for x in made]
        self.kinds = [kinds.make_kind(x.get("kind")) for x in made]
        self.fields = [Fields.loads(x["fields"]) if isinstance(x.get("fields"), str) else Fields() for x in made]
        self.naming = False
        top = next((x for x in links if isinstance(x, dict) and "task" in x), None)
        self.ended = bool(self.makes) and top is not None and top.get("task") is None
        if top is not None and top.get("task") and not task_there:
            self.ended = False
        self._lay_out()

    def reset(self) -> None:
        """A fresh capture: no chain, nothing typed, the list shut."""
        self.makes, self.kinds, self.fields, self.ended, self._moved, self.naming = [], [], [], False, False, False
        self._press = None
        self._make_kind = kinds.TASK
        self.edit.clear()
        self.popup.hide()
        self._lay_out()

    def clear_chain(self) -> None:
        """Take every item to make off."""
        if self.makes:
            self.makes, self.kinds, self.fields, self.ended = [], [], [], False
            self.links_changed.emit()
            self._lay_out()

    def rename(self, index: int, name: str) -> None:
        """A task to make renamed from its card in the Items panel."""
        name = " ".join(name.split())
        if 0 <= index < len(self.makes) and name and name != self.makes[index]:
            self.makes[index] = name
            self.links_changed.emit()
            self._lay_out()

    def cards(self, top: str | None) -> list[tuple[int, str, str, str]]:
        """The Save makes panel's cards for the items to make, the lowest first: (its place in ``makes``, its name, where it goes,
        in words, its kind). ``top``: the title of the existing task the chain ended on."""
        out = []
        for i, name in enumerate(self.makes):
            if i + 1 < len(self.makes):
                where = f"under {self.makes[i + 1]}"
            elif self.task_id and top:
                where = f"under {top}"
            elif self.ended:
                where = "top level"
            else:
                where = "what it goes under still to say"
            out.append((i, name, where, self.kind_of(i)))
        return out

    # ---- what it shows ----
    def show_task(self, task_id: str | None, path: list[str], note: str, none_words: str, kind: str, quick: bool = False,
                  ghost: str | None = None, make: bool = True, tip: str = "", path_kinds: list[str] | None = None) -> None:
        """The window's picked task (its path's titles, top down), the grey words after it, the words with nothing picked,
        the capture's type, New task's own crumb ("+ Pump datasheet", or "+ the new task"), whether + Make is offered, and
        the tooltip the window gives it."""
        shown = (task_id, list(path), note, none_words, kind, quick, ghost, make, tip)
        tints = list(path_kinds or [])
        if shown == (self.task_id, self.path, self.note, self.none_words, self.kind, self.quick, self.ghost, self.make, self.tip) \
                and tints == self.path_kinds:
            return
        self.path_kinds = tints
        if task_id != self.task_id:
            self.naming = False
        kind_changed = (kind, make) != (self.kind, self.make)
        self.task_id, self.path, self.note, self.none_words, self.kind, self.quick, self.ghost, self.make, self.tip = shown
        self._lay_out()
        if kind_changed and self.popup.isVisible():
            self._refill(show=True)

    def text(self) -> str:
        """The box's words, as it shows them: the crumbs, top down, and the grey words in brackets; the placeholder with
        nothing picked."""
        crumbs = [c for c, what, _k, _i in self._crumbs() if what != "ghost"]
        if not crumbs:
            return self.edit.placeholderText()
        return SEP.join(crumbs) + (f"  ({self.note})" if self.note else "")

    def _crumbs(self) -> list[tuple[str, str, str, int]]:
        """The crumbs, top down, each (its words; "task" for an item that's there, "make" or "ghost"; its kind; its place in
        ``makes``, or -1)."""
        tints = self.path_kinds + [kinds.TASK] * len(self.path)
        out = [(t, "task", tints[n], -1) for n, t in enumerate(self.path if self.task_id else [])]
        out += [(f"+ {self.makes[i]}", "make", self.kind_of(i), i) for i in reversed(range(len(self.makes)))]
        if self.ghost and out:  # Make it a task's own crumb, under what it goes under
            out.append((f"+ {self.ghost}", "ghost", kinds.TASK, -1))
        return out

    def chips(self) -> list[Crumb]:
        """The chips to make, as shown, the lowest first."""
        return [w for w in reversed(self._parts) if isinstance(w, Crumb) and w.make]

    def _placeholder(self) -> str:
        if self.asking():
            return self.question()
        if self.naming and self.path:
            return f"Name the new item under {self.path[-1]}"
        if self.finished() and (self.task_id or self.makes):
            return ""
        return UPDATE_NONE if self.kind == "update" and not self.task_id else self.none_words

    def _lay_out(self) -> None:
        """The crumbs, their separators, the grey words and the box's line, in order: while it asks Under which task?, the
        line first, as what's typed goes above the chain."""
        self._laying = True
        try:
            for w in self._parts:
                self.lay.removeWidget(w)
                w.hide()
                w.deleteLater()
            self._parts = []
            self.lay.removeWidget(self.edit)
            crumbs = self._crumbs()
            asking = self.asking()
            widgets: list[QWidget] = []
            given = self._shown_fields = [self.shown_fields(i) for i in range(len(self.makes))]
            for n, (words, what, kind, place) in enumerate(crumbs):
                if n or asking:
                    widgets.append(self._label("›", "crumbSep"))
                beside, tips = given[place] if what == "make" else ("", "")
                words += f" · {beside}" if beside else ""
                crumb = Crumb(words, kind, what == "make", what == "ghost")
                crumb.flips = what == "make" and self.kinds_offered
                crumb.setFixedHeight(tokens.SIZE["crumb"])
                crumb.setAccessibleName((f"{kinds.MAKE_NAMES[kind]} to make: " if what == "make" else "") + words.lstrip("+ "))
                if crumb.flips:
                    crumb.setProperty("tip", f"{tips}\n" * bool(tips) + f"{kinds.MAKE_NAMES[kind]}: click to change what it's made as, "
                                      "double-click or Ctrl+Tab for its fields")
                    crumb.pressed.connect(lambda i=place: self._pressed(i))
                widgets.append(crumb)
            if self.naming:
                widgets.append(self._label("›", "crumbSep"))
            if self.note and crumbs:
                widgets.append(self._label(self.note, "crumbNote"))
            self._parts = widgets
            self.edit.setPlaceholderText(self._placeholder())
            # Room for what's typed: Under which item? whole while it asks, so the chain's crumbs beside it fold first.
            self.edit.setMinimumWidth(self.edit.fontMetrics().horizontalAdvance(self.question()) + 8 if asking else 150 if self.naming or not crumbs else 24)
            if asking:
                self.lay.addWidget(self.edit, 1)
            for w in widgets:
                self.lay.addWidget(w)
                w.show()
            if not asking:
                self.lay.addWidget(self.edit, 1)
            self.setToolTip(self.tip or (self.text() if crumbs else "The item this capture goes on: type to find it, or to make it"))
        finally:
            self._laying = False
        self._fit_crumbs()
        self.laid.emit()

    def _label(self, words: str, name: str) -> QLabel:
        label = QLabel(words)
        label.setObjectName(name)
        label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        if name != "crumbSep":
            label.setMinimumWidth(1)  # the box folds its crumbs itself (``_fit_crumbs``), so they never widen the window
        return label

    def _fit_crumbs(self) -> None:
        """Crumbs that don't fit the box's width (a long path): each one's words cut at ``crumb_max`` px, then the top ones
        folded into one "…" crumb, its tooltip the whole path, keeping at least the lowest. Run again at each new width."""
        if self._laying:
            return
        self._laying = True
        try:
            self._laid_width = self.width()
            for w in [w for w in self._parts if w.property("fold")]:  # the last fold's "…": unfolded, then folded afresh
                self._parts.remove(w)
                self.lay.removeWidget(w)
                w.hide()
                w.deleteLater()
            crumbs = [w for w in self._parts if w.objectName() == "crumb"]
            if not crumbs:
                return
            for w in self._parts:
                w.setHidden(False)
            cap = tokens.SIZE["crumb_max"]
            for c in crumbs:
                whole = c.property("whole") or c.text()
                c.setProperty("whole", whole)
                fm = c.fontMetrics()
                c.setText(fm.elidedText(whole, Qt.TextElideMode.ElideRight, cap) if fm.horizontalAdvance(whole) > cap else whole)
                c.setToolTip("\n".join(x for x in (whole if c.text() != whole else "", c.property("tip") or "") if x))
            if self.width() <= 0:
                return
            margins = self.lay.contentsMargins()
            room = self.width() - margins.left() - margins.right() - self.edit.minimumWidth() - 2
            parts = self._parts

            def width(ws: list[QWidget]) -> int:
                total = 0
                for w in ws:
                    w.ensurePolished()
                    total += w.sizeHint().width() + self.lay.spacing()
                return total

            # The fold's "…" crumb and its separator, counted from the first crumb folded: without them the crumbs left
            # fitted, and the fold then pushed the lowest down to "…" alone.
            probe = [self._label("…", "crumb"), self._label("›", "crumbSep")]
            probe[0].setFixedHeight(tokens.SIZE["crumb"])
            fold = width(probe)
            for w in probe:
                w.deleteLater()
            shown = list(parts)
            while width(shown) + (fold if len(shown) < len(parts) else 0) > room:
                first = next((w for w in shown if w.objectName() == "crumb"), None)
                if first is None or sum(w.objectName() == "crumb" for w in shown) <= 1:
                    break
                i = shown.index(first)
                for w in shown[i:i + 2]:  # the crumb and the separator after it
                    w.hide()
                shown = [w for w in parts if not w.isHidden()]
            if any(w.isHidden() for w in parts):
                more = self._label("…", "crumb")
                more.setProperty("fold", True)
                more.setFixedHeight(tokens.SIZE["crumb"])
                more.setToolTip(SEP.join(c.property("whole") or c.text() for c in crumbs))
                sep = self._label("›", "crumbSep")
                sep.setProperty("fold", True)
                at = self.lay.indexOf(next(w for w in parts if not w.isHidden()))
                for w in (sep, more):
                    self.lay.insertWidget(max(0, at), w)
                    w.show()
                    self._parts.insert(0, w)
                    shown.insert(0, w)
                self._parts[0:2] = [more, sep]
                shown[0:2] = [more, sep]
            # Still too long with one crumb left: its words cut to the room there is, the whole of them in its tooltip.
            lowest = [w for w in shown if w.objectName() == "crumb" and not w.property("fold")][-1]
            over = width(shown) - room
            if over > 0:
                whole = lowest.property("whole") or lowest.text()
                fm = lowest.fontMetrics()
                padding = lowest.sizeHint().width() - fm.horizontalAdvance(lowest.text())
                fit = lowest.sizeHint().width() - over - padding
                least = 2 * tokens.SIZE["crumb"]  # under it a cut name reads as noise ("+ .."): the crumb is "…" alone
                folded = [w for w in shown if w.property("fold")]
                path = ""
                if fit < least and folded:  # in a narrow window (release 5.337) the "…" before it goes first, not its words
                    fit += width(folded)
                    path = SEP.join(c.property("whole") or c.text() for c in crumbs)
                    for w in folded:
                        w.hide()
                lowest.setText(fm.elidedText(whole, Qt.TextElideMode.ElideRight, fit) if fit >= least else "…")
                lowest.setToolTip("\n".join(x for x in (path or (whole if lowest.text() != whole else ""), lowest.property("tip") or "") if x))
        finally:
            self._laying = False

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if not self._laying and self.width() != self._laid_width:
            self._fit_crumbs()  # the crumbs folded again for the new width
            self.laid.emit()

    def _set_focused(self, on: bool) -> None:
        """The accent edge fields have while the box has the cursor: 2 px, so its inside keeps its place."""
        self.setProperty("focused", on)
        edge = 2 if on else 1
        self.lay.setContentsMargins(9 - edge, 6 - edge, 9 - edge, 6 - edge)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - a click anywhere on the box puts the cursor in it
        self.edit.setFocus(Qt.FocusReason.MouseFocusReason)
        if not self.popup.isVisible():
            self.open_list()
        super().mousePressEvent(event)

    # ---- its list ----
    def rows(self) -> list[Row]:
        """The list for what's typed (decision 1304): with nothing typed, the box's own row (None, No parent) and the
        picker's rows; with words, the matches, then + Make for Note and New task; a path with ``>``, the whole chain."""
        m = self.model = self.model_fn()
        q = self.words()
        self._special = {}
        self._made_row = None
        if self.naming and self.task_id:
            return self._naming_rows(m, q)
        out: list[Row] = [Words(self.question())] if self.asking() else []
        if ">" in q:
            path = self._path_row(m, q)
            if path is not None:
                return out + [path]
            q = " ".join(q.replace(">", " ").split())
        extra: list[Row] = list(self.extra_rows(q)) if self.extra_rows is not None else []
        if not q:
            lead = self._lead_row()
            return out + ([lead] if lead is not None else []) + extra + task_rows(m, "", first=self.first)
        found = task_rows(m, q)
        if found == [Words(NO_MATCH, heading=False)]:
            found = []
        found = extra + found
        if not self.make:
            return out + (found or [Words(NO_TASK_MATCHES, heading=False)])
        return out + found + self._make_rows(q)

    def _make_rows(self, q: str) -> list[Row]:
        """+ Make for the words typed, its kinds as pills, and under it what the kind lit is (decision 1669); in the meeting
        workspace, which offers no kinds, the one row with what makes it."""
        if not self.kinds_offered:
            sub = f"A new task over “{self.makes[-1]}”, {self.made_words}" if self.makes else f"A new task, {self.made_words}"
            make = items.Option(q, f"+ Make “{q}”", sub, add=True)
            self._special[make] = ("make", q)
            return [make]
        if self.refusal(len(self.makes), self._make_kind):
            self._make_kind = kinds.TASK
        make = self._made_row = items.Option(q, f"+ Make “{q}”", add=True)
        self._special[make] = ("make", q)
        return [make, Words(kinds.MAKE_SAYS[self._make_kind], heading=False)]

    def _naming_rows(self, m: Model, q: str) -> list[Row]:
        """The rows while a new item under the item shown is named (decision 1688): its open subtasks that match, then Make."""
        low = q.casefold()
        kids = [o for o in subtask_options(m, self.task_id or "", lambda k: _live(k) and k.state != "Parked") if low in o.label.casefold()]
        head = [Words(f"Under {self.path[-1]}")] if kids and self.path else []
        return [*head, *kids, *(self._make_rows(q) if q else [])] or [Words("Type its name", heading=False)]

    def _lead_row(self) -> items.Option | None:
        """The row before the items, with nothing typed: No parent while the box asks (quick mode: a quick task); No item for a
        note; No parent for Make it a task; none for an update."""
        if self.asking():
            o = items.Option("", "No parent", "A quick task, under Quick tasks" if self.quick and len(self.makes) == 1
                             else f"“{self.makes[-1]}” is a new top-level {'item' if self.kinds_offered else 'task'}")
        elif self.kind == "note":
            o = items.Option("", "No item", "Keep it unfiled")
        elif self.kind == "new_task":
            o = items.Option("", "No parent", "A quick task, under Quick tasks" if self.quick else "A new top-level task")
        else:
            return None
        self._special[o] = ("none",)
        return o

    def _path_row(self, m: Model, q: str) -> items.Option | None:
        """A path typed with ``>``, as one row: the parts found, then the parts to make, each "+"; None for a single part.
        Where nothing can be made, only a path whose every part is found."""
        parts = [x.strip() for x in q.split(">") if x.strip()]
        if len(parts) < 2:
            return None
        found = items.task_matches(parts[0], [(t.id, t.title) for t in m.tasks.values() if _live(t)],
                                   lambda i: items.ancestor_titles(m, i))
        ids: list[str] = []
        if found:
            ids.append(found[0])
            for part in parts[1:]:
                low = part.lower()
                kid = next((k for k in m.children_of(ids[-1]) if k in m.tasks and _live(m.tasks[k])
                            and m.tasks[k].title.lower().startswith(low)), None)
                if kid is None:
                    break
                ids.append(kid)
        to_make = parts[len(ids):]
        if not self.make and to_make:
            return None
        label = "  ›  ".join([m.task(x).title for x in ids] + [f"+ {x}" for x in to_make])
        o = items.Option(q, label, PATH_SUB, add=bool(to_make))
        self._special[o] = ("path", ids[-1] if ids else None, to_make)
        return o

    def open_list(self) -> None:
        """Open the list under the box, as typing or Down does."""
        self._refill(show=True)

    def _refill(self, show: bool = False) -> None:
        """Fill the list again; it drops under the box's left edge, and rises into place the first time (decision 1316)."""
        if not (show or self.popup.isVisible()):
            return
        rows = self.rows()
        self._moved = False
        was = self.popup.isVisible()
        at = self.mapTo(self.window_, QPoint(0, self.height() + 4))
        self.popup.show_options(rows, at, self.mapTo(self.window_, QPoint(0, -4)).y() if self.list_above else None)
        if not was:
            x, y = self.popup.x(), self.popup.y()
            motion.animate(self.popup, "rise", float(motion.POPUP_RISE), 0.0, motion.POPUP_MS,
                           lambda v: self.popup.move(x, y + int(round(v))))

    def _typed(self, text: str) -> None:
        """Typing: over a finished chain it starts afresh, the words the search; the list follows."""
        if text.strip() and self.finished():
            had = self.task_id is not None
            self.makes, self.kinds, self.fields, self.ended = [], [], [], False
            self._make_kind = kinds.TASK
            if had:
                self.unpicked.emit()
            self.links_changed.emit()
            self._lay_out()
        self._refill(show=True)

    def _choose(self, o: Row) -> None:
        """A row picked: an item ends the chain on it; No item or No parent ends it at the top; + Make adds an item to make and
        asks Under which item? (naming a new one under an item, it ends there); a whole chain adds its tasks to make and ends on its first found task, or asks."""
        if isinstance(o, Words):
            return
        kind = self._special.get(o)
        if kind is None:
            if o.ref:
                self._end(o.ref)
            return
        if kind[0] == "none":
            self._end(None)
        elif kind[0] == "make":
            self.kinds = [*self.make_kinds(), self._make_kind]
            self.fields = [*self.own_fields(), Fields()]
            self.makes.append(kind[1])
            self._make_kind = kinds.TASK  # each new layer is a task unless it's changed (the owner)
            self.ended = False
            self.edit.clear()
            if self.naming:  # under the item shown, at once: the chain ends on it
                self.links_changed.emit()
                self._end(self.task_id)
                return
            self.links_changed.emit()
            self._lay_out()
            self._refill(show=True)
        elif kind[0] == "path":
            _p, top, to_make = kind
            self.kinds = [*self.make_kinds(), *([kinds.TASK] * len(to_make))]
            self.fields = [*self.own_fields(), *([Fields()] * len(to_make))]
            self.makes += list(reversed(to_make))
            self.edit.clear()
            if top is not None:
                self._end(top)
            else:
                self.ended = False
                self.links_changed.emit()
                self._lay_out()
                self._refill(show=True)

    def _end(self, task_id: str | None) -> None:
        self.ended, self.naming = task_id is None, False
        self.edit.clear()
        self.popup.hide()
        self._lay_out()
        self.picked.emit(task_id)

    def _back(self) -> bool:
        """Backspace in the empty box: the link added last comes off, one at a time. True when one did. Naming a new item, it
        leaves the naming: the item shown is the home."""
        if self.naming:
            self.naming = False
            self.popup.hide()
            self.links_changed.emit()
            self._lay_out()
            return True
        if self.makes and self.task_id:
            self.unpicked.emit()  # the existing task that ended the chain: the box asks again
        elif self.makes and self.ended:
            self.ended = False
        elif self.makes:
            self.kinds = self.make_kinds()[:-1]
            self.fields = self.own_fields()[:-1]
            self.makes.pop()
        elif self.task_id:
            self.ended = False
            self.unpicked.emit()
        else:
            return False
        self.links_changed.emit()
        self._lay_out()
        self._refill(show=True)
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is not self.edit:
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride and self.steps(event):
            event.accept()  # ours, before Qt's focus chain
            return True
        if kind == QEvent.Type.KeyPress:
            return self._key(event)
        if kind == QEvent.Type.FocusIn:
            self._set_focused(True)
            if event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason) \
                    and not self.finished():
                self.open_list()
        elif kind == QEvent.Type.FocusOut:
            self._set_focused(False)
            self.popup.hide()
            if event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
                self.left.emit()
        return super().eventFilter(watched, event)

    def steps(self, event) -> bool:
        """Whether a key is Ctrl+Tab or Ctrl+Shift+Tab with a chip to step onto (decision 1683)."""
        return bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) \
            and bool(self.makes) and self.kinds_offered

    def _key(self, event) -> bool:
        key, mods = event.key(), event.modifiers()
        if self.steps(event):
            self.step.emit(-1 if key == Qt.Key.Key_Backtab or mods & Qt.KeyboardModifier.ShiftModifier else 1)
            return True
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False  # the window's keys (Ctrl+Enter, Alt+N and the rest)
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            if not self.popup.isVisible():
                self.open_list()
            else:
                self.popup.handle_key(key)
                self._moved = True
            return True
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.popup.isVisible():
            if self.popup.is_make(self.popup.current()):  # the Make row's kinds, round (decision 1669)
                self.set_make_kind(self.next_kind(self._make_kind, 1 if key == Qt.Key.Key_Right else -1, len(self.makes)))
                return True
            return self.popup.handle_key(key)  # into a task's subtasks and back, only when it does something
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.finished() and not self.words():
                self.go_on.emit()
                return True
            if not self.popup.isVisible():
                self.open_list()
            o = self.popup.current()
            if o is not None:
                self._choose(o)
            return True
        if key == Qt.Key.Key_Tab:
            if not (self.words() or (self._moved and self.popup.isVisible())):
                if self.finished() and self.kinds_offered:  # the home's said: straight on to the notes, as Enter goes (release 5.337, decision 1681)
                    self.go_on.emit()
                    return True
                return False  # nothing typed and no row moved to: Tab goes on, as through any field, picking nothing
            if not self.popup.isVisible():
                self.open_list()
            o = self.popup.current()
            if o is not None:
                self._choose(o)
            return True
        if key == Qt.Key.Key_Escape:
            if self.popup.isVisible():
                self.popup.hide()
                return True
            return False  # the window's: it hides
        if key == Qt.Key.Key_Backspace and not self.edit.text() and not self.edit.hasSelectedText():
            return self._back()
        return False
