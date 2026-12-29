"""The task box (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, release E, decisions 1304 and 1305):
the capture window's box where a capture's task is typed or picked, and where a chain of tasks to make is typed. It takes
the task button's place on the window's top line; the pinned window keeps its button and the task picker.

**At rest** it shows the chain picked as crumbs, top down: "Reactor impeller upgrade › + pump trials › + order seals", a
task to make with a "+" and a dashed edge, then the grey words the button had ("from #", "from conversation"). With nothing
picked, its placeholder is the window's None words. Typed in, its list drops under it: a ``RefPopup`` the box drives, as
``search_scope.ScopeList`` drives one, so the box keeps the keyboard. Its rows are the task picker's (``task_rows``), with
a row of the box's own first (None, No parent) and **+ Make “words”** last, for Note and New task; Update has neither.

**Keys:** typing filters; Up and Down move; Enter picks the row chosen (the first unless moved), and Tab does when words are
typed or a row was moved to, else Tab goes on as Tab does; Esc closes the list (a second Esc hides the window); Backspace in
the empty box takes the chain's last link off; typing over a finished chain starts afresh.

**The chain** (decision 1305): + Make adds a task to make, and the box asks "Under which task?". Its list then offers No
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

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QWidget

from docrepo import items
from docrepo.model import Model
from docrepo.ui import motion, tokens
from docrepo.ui.items_panel import RefPopup
from docrepo.ui.task_list import Row, TaskRowDelegate, Words, subtask_options, task_mark
from docrepo.ui.task_picker import NO_MATCH, task_rows

#: The box's question while a chain's top is still to say: its placeholder and its list's heading.
UNDER = "Under which task?"
#: Update's words with nothing picked, and its list's line when nothing matches (an update needs a task that's there).
UPDATE_NONE = "Which task? Type to find it"
NO_TASK_MATCHES = "No task matches"
#: What makes a task to make, as its row says it: saving the capture; the meeting workspace says Make tasks (release 5.314).
MADE = "made when you save"
PATH_SUB = "The whole chain: + marks a task to make"
#: Between the crumbs, as the box's words say them.
SEP = " › "


def _live(t) -> bool:
    return not t.discarded and t.state != "Closed"


class _BoxRowDelegate(TaskRowDelegate):
    """The # list's rows, a Make row and a whole chain's in the accent, semibold (board A)."""

    def name_font(self, o: Row, head: bool):
        if not isinstance(o, Words) and o.add:
            return self.bold
        return super().name_font(o, head)

    def ink(self, o: Row) -> str:
        return tokens.colour("accent") if not isinstance(o, Words) and o.add else super().ink(o)


class TaskBox(QFrame):
    """The box. ``picked`` sends the task a pick ended the chain on, or None (None, No parent); ``unpicked`` says the existing
    task at the chain's top was taken off (Backspace, or typing over it); ``links_changed`` that the tasks to make changed;
    ``go_on`` that Enter was pressed with the chain finished and nothing typed; ``left`` that the cursor left the box for
    another place in the window."""

    picked = Signal(object)
    unpicked = Signal()
    links_changed = Signal()
    go_on = Signal()
    left = Signal()

    def __init__(self, window: QWidget, model_fn: Callable[[], Model], first: Callable[[], list[str]] | None = None) -> None:
        super().__init__()
        self.setObjectName("taskBox")
        self.setProperty("focused", False)
        self.window_ = window
        self.model_fn = model_fn
        self.first = first  # Now's tasks, listed first with nothing typed (decision 1147's)
        self.model: Model | None = None
        #: The capture's type, as the window has it: "note", "new_task" or "update" (Update has no None and no Make).
        self.kind = "note"
        self.quick = False  # quick mode's None words for New task
        #: The tasks to make, the lowest first: the note's (or the new task's parent) is ``makes[0]``.
        self.makes: list[str] = []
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
        self._special: dict[items.Option, tuple] = {}  # the box's own rows: None, No parent, Make and a whole chain
        self._parts: list[QWidget] = []  # the crumbs, their separators and the note, as laid out
        self.setFixedHeight(tokens.SIZE["task_box"])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.lay = QHBoxLayout(self)
        self.lay.setSpacing(4)
        self.edit = QLineEdit()
        self.edit.setObjectName("taskBoxEdit")
        self.edit.setFrame(False)
        self.edit.setAccessibleName("The task")
        self.edit.textEdited.connect(self._typed)
        self.edit.installEventFilter(self)
        self.setFocusProxy(self.edit)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self._set_focused(False)
        self.popup = RefPopup(window)
        self.popup.delegate = _BoxRowDelegate(self.popup)
        self.popup.setItemDelegate(self.popup.delegate)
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
    def asking(self) -> bool:
        """Whether the box asks Under which task?: a task to make whose top isn't said yet."""
        return bool(self.makes) and self.task_id is None and not self.ended

    def finished(self) -> bool:
        """Whether a task, None or No parent was picked (or the window's task is shown): typing starts afresh."""
        return self.task_id is not None or self.ended

    def words(self) -> str:
        """The words typed and not picked."""
        return self.edit.text().strip()

    def chain(self) -> list[dict]:
        """The chain as a draft keeps it (decision 1305): the lowest first, each ``{"make": name}``, then ``{"task": id}``
        for the existing task it ended on, or ``{"task": None}`` for No parent."""
        links: list[dict] = [{"make": n} for n in self.makes]
        if self.makes and self.task_id:
            links.append({"task": self.task_id})
        elif self.makes and self.ended:
            links.append({"task": None})
        return links

    def set_chain(self, links: list[dict], task_there: bool) -> None:
        """A draft's chain back (``chain``'s form). ``task_there``: its existing task is still there, as the window has it;
        when it's gone, the box asks Under which task? again."""
        self.makes = [str(x["make"]) for x in links if isinstance(x, dict) and x.get("make")]
        top = next((x for x in links if isinstance(x, dict) and "task" in x), None)
        self.ended = bool(self.makes) and top is not None and top.get("task") is None
        if top is not None and top.get("task") and not task_there:
            self.ended = False
        self._lay_out()

    def reset(self) -> None:
        """A fresh capture: no chain, nothing typed, the list shut."""
        self.makes, self.ended, self._moved = [], False, False
        self.edit.clear()
        self.popup.hide()
        self._lay_out()

    def clear_chain(self) -> None:
        """Take every task to make off (Update chosen: it has no chain)."""
        if self.makes:
            self.makes, self.ended = [], False
            self.links_changed.emit()
            self._lay_out()

    def rename(self, index: int, name: str) -> None:
        """A task to make renamed from its card in the Items panel."""
        name = " ".join(name.split())
        if 0 <= index < len(self.makes) and name and name != self.makes[index]:
            self.makes[index] = name
            self.links_changed.emit()
            self._lay_out()

    def cards(self, top: str | None) -> list[tuple[int, str, str]]:
        """The Items panel's cards for the tasks to make, the lowest first: (its place in ``makes``, its name, where it goes,
        in words). ``top``: the title of the existing task the chain ended on."""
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
            out.append((i, name, where))
        return out

    # ---- what it shows ----
    def show_task(self, task_id: str | None, path: list[str], note: str, none_words: str, kind: str, quick: bool = False,
                  ghost: str | None = None, make: bool = True, tip: str = "") -> None:
        """The window's picked task (its path's titles, top down), the grey words after it, the words with nothing picked,
        the capture's type, New task's own crumb ("+ Pump datasheet", or "+ the new task"), whether + Make is offered, and
        the tooltip the window gives it."""
        shown = (task_id, list(path), note, none_words, kind, quick, ghost, make, tip)
        if shown == (self.task_id, self.path, self.note, self.none_words, self.kind, self.quick, self.ghost, self.make, self.tip):
            return
        kind_changed = (kind, make) != (self.kind, self.make)
        self.task_id, self.path, self.note, self.none_words, self.kind, self.quick, self.ghost, self.make, self.tip = shown
        self._lay_out()
        if kind_changed and self.popup.isVisible():
            self._refill(show=True)

    def text(self) -> str:
        """The box's words, as it shows them: the crumbs, top down, and the grey words in brackets; the placeholder with
        nothing picked."""
        crumbs = [c for c, _kind in self._crumbs() if _kind != "ghost"]
        if not crumbs:
            return self.edit.placeholderText()
        return SEP.join(crumbs) + (f"  ({self.note})" if self.note else "")

    def _crumbs(self) -> list[tuple[str, str]]:
        """The crumbs, top down, each with its kind: "task", "make" or "ghost"."""
        out = [(t, "task") for t in (self.path if self.task_id else [])]
        out += [(f"+ {n}", "make") for n in reversed(self.makes)]
        if self.ghost and out:  # New task's own crumb, under what it goes under
            out.append((f"+ {self.ghost}", "ghost"))
        return out

    def _placeholder(self) -> str:
        if self.asking():
            return UNDER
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
            for n, (words, kind) in enumerate(crumbs):
                if n or asking:
                    widgets.append(self._label("›", "crumbSep"))
                crumb = self._label(words, "crumb")
                crumb.setProperty("make", kind == "make")
                crumb.setProperty("ghost", kind == "ghost")
                crumb.setFixedHeight(tokens.SIZE["crumb"])
                crumb.setAccessibleName(("A task to make: " if kind == "make" else "") + words.lstrip("+ "))
                widgets.append(crumb)
            if self.note and crumbs:
                widgets.append(self._label(self.note, "crumbNote"))
            self._parts = widgets
            self.edit.setPlaceholderText(self._placeholder())
            # Room for what's typed: Under which task? whole while it asks, so the chain's crumbs beside it fold first.
            self.edit.setMinimumWidth(self.edit.fontMetrics().horizontalAdvance(UNDER) + 8 if asking else 150 if not crumbs else 24)
            if asking:
                self.lay.addWidget(self.edit, 1)
            for w in widgets:
                self.lay.addWidget(w)
                w.show()
            if not asking:
                self.lay.addWidget(self.edit, 1)
            self.setToolTip(self.tip or (self.text() if crumbs else "The task this capture belongs to: type to find it"))
        finally:
            self._laying = False
        self._fit_crumbs()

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
                c.setToolTip(whole if c.text() != whole else "")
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
                # Under two crumbs' height of room, a cut name reads as noise ("+ .."): the crumb is "…" alone.
                lowest.setText(fm.elidedText(whole, Qt.TextElideMode.ElideRight, fit) if fit >= 2 * tokens.SIZE["crumb"] else "…")
                lowest.setToolTip(whole if lowest.text() != whole else "")
        finally:
            self._laying = False

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if not self._laying and self.width() != self._laid_width:
            self._fit_crumbs()  # the crumbs folded again for the new width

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
        out: list[Row] = [Words(UNDER)] if self.asking() else []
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
        if self.kind == "update" or not self.make:
            return out + (found or [Words(NO_TASK_MATCHES, heading=False)])
        sub = f"A new task over “{self.makes[-1]}”, {self.made_words}" if self.makes else f"A new task, {self.made_words}"
        make = items.Option(q, f"+ Make “{q}”", sub, add=True)
        self._special[make] = ("make", q)
        return out + found + [make]

    def _lead_row(self) -> items.Option | None:
        """The row before the tasks, with nothing typed: No parent while the box asks; None for a note; No parent for a new
        task (quick mode: a quick task); none for an update."""
        if self.asking():
            o = items.Option("", "No parent", f"“{self.makes[-1]}” is a new top-level task")
        elif self.kind == "note":
            o = items.Option("", "None", "Keep it unfiled")
        elif self.kind == "new_task":
            o = items.Option("", "No parent", "A quick task, under Quick tasks" if self.quick else "A new top-level task")
        else:
            return None
        self._special[o] = ("none",)
        return o

    def _path_row(self, m: Model, q: str) -> items.Option | None:
        """A path typed with ``>``, as one row: the parts found, then the parts to make, each "+"; None for a single part.
        For Update, only a path whose every part is found."""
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
        if (self.kind == "update" or not self.make) and to_make:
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
            self.makes, self.ended = [], False
            if had:
                self.unpicked.emit()
            self.links_changed.emit()
            self._lay_out()
        self._refill(show=True)

    def _choose(self, o: Row) -> None:
        """A row picked: a task ends the chain on it; None or No parent ends it at the top; + Make adds a task to make and
        asks Under which task?; a whole chain adds its tasks to make and ends on its first found task, or asks."""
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
            self.makes.append(kind[1])
            self.ended = False
            self.edit.clear()
            self.links_changed.emit()
            self._lay_out()
            self._refill(show=True)
        elif kind[0] == "path":
            _p, top, to_make = kind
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
        self.ended = task_id is None
        self.edit.clear()
        self.popup.hide()
        self._lay_out()
        self.picked.emit(task_id)

    def _back(self) -> bool:
        """Backspace in the empty box: the link added last comes off, one at a time. True when one did."""
        if self.makes and self.task_id:
            self.unpicked.emit()  # the existing task that ended the chain: the box asks again
        elif self.makes and self.ended:
            self.ended = False
        elif self.makes:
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

    def _key(self, event) -> bool:
        key, mods = event.key(), event.modifiers()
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
