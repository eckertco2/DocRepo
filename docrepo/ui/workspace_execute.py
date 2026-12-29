"""The meeting workspace's third column, **Execute** (release 5.315; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, section 7, decisions 1523 to 1533, and its mock): a card for each task the
settle made that the owner writes from, and the meeting's summary.

- **``MadeList``** is the tasks made, to drag from or click: Group's column, as a list, while Execute is open; inside Execute
  at its left while the window's too narrow for that, or when Execute stands alone, for as long as one is still to move in.
- **``ExecuteView``** holds the cards (``ui/run_card.py``), one open at a time, the place to drop another, **Add the meeting
  summary**, and its foot: **Draft with Copilot**, which writes each card's run file and puts the command on the clipboard,
  and **Done with this meeting**.

Where each card stands is ``meeting_runs.read``'s, from the files and the database: read when the column's drawn, after each
change here, and when the check finds one of Copilot's files or docs.db changed (``tick``, every 2 s while Execute shows, two
alike before it's believed, as Process with Copilot's; and at once on coming back to the window). Typing a prompt or ticking
keeps the card alone, in ``app_state``, and reads nothing else: no Model reads that table.

A drag of a task is a format of its own, so a follow-up's is never taken for one, nor anything from outside.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QDrag, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from docrepo import meeting_guide as mg, usage_count
from docrepo import meeting_runs, opener, outlook, run_document
from docrepo import meeting_email as me
from docrepo import request_pass as rp
from docrepo.meeting_pack import PackError
from docrepo.meeting_runs import SEARCH, Board, Card, ParentThings, Standing, SummaryCard, SummaryStanding
from docrepo.model import Model
from docrepo.ui import meeting_guide, meeting_open, tokens
from docrepo.ui.meeting_workspace_parts import Painted, Scroll, Stack, Words, Wrapped, colour, foot_keys, one_line
from docrepo.ui.run_card import STATE_INK, SUMMARY, RunCard, label

if TYPE_CHECKING:
    from docrepo.ui.meeting_workspace import MeetingWorkspace

log = logging.getLogger(__name__)

#: A made task being dragged.
MIME = "application/x-docrepo-made-task"
HINT = "Drag into Execute, or click, to write from a task."
START, DROP = "Drag a task here, or click one on the left", "Drag another task here"
NO_TASKS = "This meeting made no tasks to write from."
ALL_IN = "Every task is here."
ADD_SUMMARY = "Add the meeting summary"
DRAFT = "Draft with Copilot"
PASTE = "It's on your clipboard: in VS Code, paste it into a new chat and press Enter."
#: How long after a card moved Process with Copilot counts them again.
GUIDE_MS = 300


class TaskCard(Painted):
    """A task made, in the list: its name, and its owner or where its card stands. A click or a drag moves it into Execute."""

    def __init__(self, view: ExecuteView, task: str) -> None:
        super().__init__()
        self.view, self.task = view, task
        self.name = self.small = ""
        self.ink = "text2"
        self.inside = self.open = self.off = False
        self._pressed: QPoint | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def show_as(self, name: str, small: str, ink: str, inside: bool, open_: bool, off: bool) -> bool:
        """The task as it is now; True when its height may have changed."""
        new = (one_line(name), one_line(small), ink, inside, open_, off)
        was = (self.name, self.small, self.ink, self.inside, self.open, self.off)
        if new == was:
            return False
        self.name, self.small, self.ink, self.inside, self.open, self.off = new
        self.setAccessibleName(f"{self.name}. {self.small}")
        self.setCursor(Qt.CursorShape.ArrowCursor if off else Qt.CursorShape.PointingHandCursor if inside else Qt.CursorShape.OpenHandCursor)
        self.setToolTip("" if off else "Open its card" if inside else "Write from it")
        self.update()
        return new[:2] != was[:2]

    def _lay(self, width: int) -> tuple[Wrapped, Wrapped]:
        return Wrapped(self.name, tokens.ui_font(tokens.BODY), width - 20, 4), Wrapped(self.small, tokens.ui_font(tokens.CAPTION), width - 20, 1)

    def height_for(self, width: int) -> int:
        name, small = self._lay(width)
        return 16 + name.height + small.height

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        focus = self.hasFocus()
        edge = "accent" if self.open or focus else "control" if self.underMouse() and not self.off else "stroke_strong"
        p.setPen(QPen(colour(edge), 2 if focus else 1))
        p.setBrush(colour("selected") if self.open else Qt.BrushStyle.NoBrush if self.inside or self.off else colour("content"))
        inset = 1.0 if focus else 0.5
        p.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), tokens.RADIUS, tokens.RADIUS)
        name, small = self._lay(self.width())
        y = name.draw(p, 10, 8, colour("text2" if self.inside or self.off else "text"))
        small.draw(p, 10, y, colour(self.ink))
        p.end()

    def act(self) -> None:
        if not self.off:
            self.view.bring(self.task)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton and not self.off:
            self._pressed = event.position().toPoint()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._pressed is None or not event.buttons() & Qt.MouseButton.LeftButton or self.inside:
            return
        if (event.position().toPoint() - self._pressed).manhattanLength() < QApplication.startDragDistance():
            return
        start, self._pressed = self._pressed, None
        self.view.drag(self, start)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pressed, self._pressed = self._pressed, None
        if pressed is not None and self.rect().contains(event.position().toPoint()):
            self.act()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and not event.modifiers():
            self.act()
        else:
            super().keyPressEvent(event)


class MadeList(QFrame):
    """The tasks made, as a list."""

    def __init__(self, view: ExecuteView) -> None:
        super().__init__(objectName="mwTray")
        self.view = view
        self.cards: dict[str, TaskCard] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = Stack(7, (14, 6, 14, 14))
        self.scroll = Scroll(self.stack)
        lay.addWidget(self.scroll)
        self.hint = Words("", "", (0, 2, 0, 4))
        self._built: tuple[str, ...] | None = None

    def refresh(self) -> None:
        """Each task that isn't as it was; the list made again only when the tasks changed."""
        v, b = self.view, self.view.board
        tasks = b.tasks if b is not None else []
        m = v.model()
        if self.hint.set_words("", v.hint_words()) and self._built is not None:
            self.stack.refit(self.hint)
        built = tuple(f.task for f in tasks)
        fresh = built != self._built
        if fresh:
            self._built = built
            kept, self.cards = self.cards, {}
            for t in built:
                self.cards[t] = kept.get(t) or TaskCard(v, t)
        for f in tasks:
            s = b.standing(f.task) if b is not None else None
            held = v.held.get(f.task, 1)
            who = m.person_name(f.owner) if f.owner and f.owner in m.people else "No owner"
            small, ink = f"{who} · {held:,} follow-up{'s' if held != 1 else ''}", "text2"
            if s is not None:
                small, ink = ((meeting_runs.STATE_WORDS[s.state], STATE_INK.get(s.state, "text2")) if s.state != meeting_runs.NOT_STARTED
                              else ("In Execute", "text2"))
            elif not f.open:
                small = "Closed since"
            c = self.cards[f.task]
            if c.show_as(f.title, small, ink, s is not None, s is not None and v.open == f.task, s is None and not f.open) and not fresh:
                self.stack.refit(c)
        if fresh:
            self.stack.set_items([self.hint, *self.cards.values()])


class DropPlace(QFrame):
    """Where a task is dropped, as large as the column while there's no card, and Add the meeting summary."""

    def __init__(self, view: ExecuteView) -> None:
        super().__init__()
        self.over, self.big = False, True
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.words = label(START, "mwWho")
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.words)
        self.add_button = QPushButton(ADD_SUMMARY, objectName="mwText")
        self.add_button.setToolTip("One email to the people who were there")
        self.add_button.clicked.connect(lambda _=False: view.add_summary())
        lay.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        self.view = view

    def show_as(self, words: str, big: bool, summary: bool) -> None:
        self.big = big
        self.words.setText(words)
        self.words.setHidden(not words)
        self.add_button.setHidden(summary)

    def height_for(self, width: int) -> int:
        lay = self.layout()
        lay.invalidate()
        least = max(lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height(), tokens.SIZE["mw_drop"])
        if not self.big:
            return least
        _l, top, _r, bottom = self.view.stack.margins
        return max(least, self.view.scroll.viewport().height() - top - bottom - self.view.stack.gap)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(colour("accent" if self.over else "stroke_strong"), 2, Qt.PenStyle.DashLine))
        p.setBrush(colour("selected") if self.over else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), tokens.RADIUS_L, tokens.RADIUS_L)
        p.end()


class ExecuteView(QWidget):
    """Execute, open: see the module's notes."""

    def __init__(self, win: MeetingWorkspace) -> None:
        super().__init__()
        self.win, self.browse = win, win.browse
        self.board: Board | None = None
        #: The card that's open: a task's ID, ``SUMMARY`` or "".
        self.open = ""
        self.cards: dict[str, RunCard] = {}
        #: How many follow-ups each task was made of; the live settled file, read once each time the window's loaded.
        self.held: dict[str, int] = {}
        self.found: Any = None
        #: A draft's ticks, line and state as the owner has them, by its digest, while the window is open.
        self.kept: dict[str, tuple[list[str], str, str]] = {}
        self._things: dict[str, ParentThings] = {}
        self._model: Model | None = None
        self._drawn: tuple | None = None
        self._last: tuple | None = None
        self._dropped = False
        self.dragging: str | None = None
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.middle = QHBoxLayout()  # the list stands at its left while it has no column
        self.middle.setSpacing(0)
        self.stack = Stack(10, (20, 14, 20, 14))
        self.scroll = Scroll(self.stack)
        self.middle.addWidget(self.scroll, 1)
        lay.addLayout(self.middle, 1)
        self.made_list = MadeList(self)
        self.made_list.hide()
        self.made_list.setParent(self)
        self.place = DropPlace(self)
        foot = QFrame(objectName="mwFoot")
        line = QHBoxLayout(foot)
        line.setContentsMargins(20, 10, 20, 10)
        line.setSpacing(10)
        self.foot_label = foot_keys("")
        self.foot_label.setTextFormat(Qt.TextFormat.PlainText)
        line.addWidget(self.foot_label, 1)
        self.done_button = QPushButton(mg.DONE_WITH, objectName="mwText")
        self.done_button.setToolTip(mg.DONE_WITH_TIP)
        self.done_button.clicked.connect(lambda _=False: self.done_with())
        line.addWidget(self.done_button)
        self.draft_button = QPushButton(DRAFT, objectName="primary")
        self.draft_button.setToolTip("Write what each card asks for into the meeting's pack, for meeting-email (Ctrl+Enter)")
        self.draft_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.draft_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.draft_button.clicked.connect(lambda _=False: self.draft())
        line.addWidget(self.draft_button)
        lay.addWidget(foot)
        self.timer = QTimer(self)
        self.timer.setInterval(meeting_guide.TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.guide_timer = QTimer(self)
        self.guide_timer.setSingleShot(True)
        self.guide_timer.setInterval(GUIDE_MS)
        self.guide_timer.timeout.connect(self._tell_guide)

    # ---- reading ----
    def model(self) -> Model:
        return self.browse.model()

    def clear(self) -> None:
        """Nothing shown: another meeting, or its tasks taken back."""
        self.commit()
        self.board, self.found, self.open, self._drawn, self._last = None, None, "", None, None
        self.cards, self.held = {}, {}
        if self.stack.items:
            self.stack.set_items([])
            self.place = DropPlace(self)
        self._things, self._model = {}, None

    def load(self) -> bool:
        """The meeting's live settle found afresh and its cards read; False when it has none."""
        self.clear()
        self.found = me.settled_file(self.browse.conn, self.browse.ctx.data_root, self.win.meeting)
        if self.found is None:
            return False
        for g in self.found[1].get("merges") or []:
            made = g.get("made") if isinstance(g, dict) else None
            if isinstance(made, dict) and made.get("task") and isinstance(g.get("rows"), list):
                self.held[str(made["task"])] = len(g["rows"])
        return self.reread()

    def _stamps(self) -> tuple:
        ctx = self.browse.ctx
        try:
            asked = meeting_runs.watched_tasks(self.browse.conn, self.win.meeting)
        except Exception:  # noqa: BLE001 - a stamp, never an exception in a Qt slot: the next read says what's wrong
            asked = ()
        return mg.stamps(ctx.data_root, ctx.settings.copilot_folder, self.win.meeting, asked)

    def reread(self) -> bool:
        """Every card as it stands now; False, said, when that can't be read."""
        ctx = self.browse.ctx
        self._drawn = self._last = self._stamps()
        m = self.model()
        if m is not self._model:
            self._model, self._things = m, {}
        try:
            self.board = meeting_runs.read(self.browse.conn, ctx.data_root, ctx.settings, m, self.win.meeting, self.found)
        except Exception:  # noqa: BLE001 - what's shown stays, and the window says so
            log.exception("meeting workspace: %s's cards couldn't be read", self.win.meeting)
            self._drawn = None
            self.win.say("The cards couldn't be read, so what's shown may be old. DocRepo's log says why.", error=True)
            return False
        return True

    def standing(self, key: str) -> Standing | SummaryStanding | None:
        b = self.board
        if b is None:
            return None
        return b.summary if key == SUMMARY else b.standing(key)

    def card(self, key: str) -> Card | SummaryCard | None:
        s = self.standing(key)
        return s.card if s is not None else None

    def things(self, s: Standing) -> ParentThings:
        """The task above's things to tick, read once while docs.db is the same."""
        assert s.parent is not None
        if s.parent not in self._things:
            self._things[s.parent] = meeting_runs.parent_things(self.model(), self.browse.ctx.data_root, s.parent)
        return self._things[s.parent]

    def files(self, s: Standing) -> list[rp.Offered]:
        """The files a draft may attach: what its run offered, or for one asked for before there were cards, as then."""
        m, root = self.model(), self.browse.ctx.data_root
        found = rp.files_for(m, root, [s.card.task, s.parent or "", s.follow.under or "", self.win.meeting])
        ctx = s.request.context
        return [x for x in found if ctx is None or x.doc in ctx.files]

    def _edit_key(self, key: str) -> str:
        return self.win.meeting if key == SUMMARY else key

    def written(self, key: str, digest: str, email: me.Email) -> me.Written:
        """An email as the owner has it: To, Cc and the subject as changed in its window, else as drafted."""
        return me.load_edits(self.browse.conn, self._edit_key(key), digest).get(0, me.written_of(email))

    def edited(self, key: str) -> str:
        """Whether, and how, a draft in was changed in its window: for its card to be drawn again."""
        s = self.standing(key)
        digest = s.request.digest if isinstance(s, Standing) else s.out.digest if s is not None else ""
        return repr(me.load_edits(self.browse.conn, self._edit_key(key), digest)) if digest else ""

    # ---- drawing ----
    def refresh(self) -> None:
        """The cards read again and drawn."""
        if self.reread():
            self.draw()
            self.win.check_tray()  # the list goes once every task is in, while it stands in here

    def draw(self) -> None:
        b = self.board
        if b is None:
            return
        found: dict[str, Standing | SummaryStanding] = {s.card.task: s for s in b.cards}
        if b.summary is not None:
            found[SUMMARY] = b.summary
        if self.open not in found:
            self.open = ""
        fresh = [k for k in found if k not in self.cards]
        gone = [k for k in self.cards if k not in found]
        for k in fresh:
            self.cards[k] = RunCard(self, k)
        for k in gone:
            self.cards.pop(k)
        order = [self.cards[k] for k in found]
        listed = [f for f in b.tasks if f.open and f.task not in found]
        words = (START if self.has_list() else "") if not found else DROP if listed else ALL_IN if b.tasks else ""
        if not b.tasks:
            words = NO_TASKS
        self.place.show_as(words, not found, b.summary is not None)
        changed = [k for k, s in found.items() if self.cards[k].show_as(s, k == self.open)]
        items = [*order, self.place]
        if fresh or gone or self.stack.items != items:
            self.stack.set_items(items)
        else:
            for k in changed:
                self.stack.refit(self.cards[k])
            self.stack.refit(self.place)
        self.made_list.refresh()
        self._foot()
        self.win.show_heads()

    def redraw(self, key: str) -> None:
        """One card drawn again, a part of it opened."""
        s = self.standing(key)
        if s is not None and self.cards[key].show_as(s, key == self.open):
            self.stack.refit(self.cards[key])

    def has_list(self) -> bool:
        """Whether there's a task to move in."""
        b = self.board
        return b is not None and any(f.open and b.standing(f.task) is None for f in b.tasks)

    def hint_words(self) -> str:
        b = self.board
        if b is None or not b.tasks:
            return NO_TASKS
        return HINT if self.has_list() else "All of them are in Execute."

    def hold_list(self, w: QWidget | None) -> None:
        """The list taken in at the left, or given back."""
        if w is not None and self.middle.indexOf(w) < 0:
            w.setFixedWidth(tokens.SIZE["mw_tray"])
            self.middle.insertWidget(0, w)
        elif w is None and self.middle.indexOf(self.made_list) >= 0:
            self.middle.removeWidget(self.made_list)
            self.made_list.setMinimumWidth(0)
            self.made_list.setMaximumWidth(16777215)

    def _foot(self) -> None:
        b = self.board
        assert b is not None
        n = len(b.ready()) + (b.summary is not None and b.summary.ready)
        self.draft_button.setText(f"{DRAFT} ({n})" if n else DRAFT)
        self.draft_button.setEnabled(bool(n) and not b.blocked)
        said = meeting_runs.foot_words(b, bool((self.browse.ctx.settings.copilot_folder or "").strip()))
        self.foot_label.setText("You're done with this meeting. Move something in to write more." if b.done else said)
        self.done_button.setHidden(b.finished)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if event.oldSize().height() != event.size().height():
            self.stack._heights = {}  # a draft's words, and the empty place, are as tall as the view lets them be
            QTimer.singleShot(0, self, self.stack.refit)

    # ---- the check (decision 1531) ----
    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self.timer.stop()

    def _stale(self) -> bool:
        return self._drawn is None or self.model() is not self._model

    def tick(self) -> None:
        """A file's stamp that changed waits a tick; two alike that differ from what's drawn, or a change in docs.db (an email
        sent and filed), are read."""
        if not self.isVisible() or self.win.isMinimized() or self.board is None:
            return
        now = self._stamps()
        if now != self._last:
            self._last = now
        elif now != self._drawn or self._stale():
            self.refresh()

    def check_now(self) -> None:
        """On coming back to the window."""
        if self.board is not None and (self._stamps() != self._drawn or self._stale()):
            self.refresh()

    def _tell_guide(self) -> None:
        guide = meeting_guide.guide_of(self.browse)
        if guide is not None and guide.isVisible() and guide.meeting == self.win.meeting:
            guide.reread()

    def start(self) -> None:
        """Where the keys start as Execute opens: Draft with Copilot, else the first task to move in."""
        first = next((c for c in self.made_list.cards.values() if not c.inside and not c.off), None)
        if self.draft_button.isEnabled():
            self.draft_button.setFocus()
        elif first is not None:
            first.setFocus()

    # ---- moving cards (decision 1523) ----
    def _keep(self, act: Callable[[], object]) -> None:
        """A card kept in ``app_state``, which no Model reads, so none is read again for it."""
        self.browse.ctx.rolled_back(act)
        self.guide_timer.start()

    def bring(self, task: str) -> None:
        """A task moved into Execute, or its card opened when it's there."""
        self.commit()
        b = self.board
        if b is None or not any(f.task == task for f in b.tasks):
            return
        if b.standing(task) is None:
            f = next(f for f in b.tasks if f.task == task)
            if not f.open:
                self.win.say(f"{task} is closed, so there's nothing to write from it.", error=True)
                return
            self._keep(lambda: meeting_runs.bring_in(self.browse.conn, self.model(), b, task, self.browse.ctx.now()))
        self.open = task
        self._after_move(task)

    def add_summary(self) -> None:
        self.commit()
        b = self.board
        if b is None:
            return
        self._keep(lambda: meeting_runs.add_summary(self.browse.conn, self.model(), self.browse.ctx.settings, b, self.browse.ctx.now()))
        self.open = SUMMARY
        self._after_move(SUMMARY)

    def _after_move(self, key: str) -> None:
        self.refresh()
        card = self.cards.get(key)
        if card is not None:
            card.head.setFocus()
            QTimer.singleShot(0, self, lambda: self._reveal(key))

    def _reveal(self, key: str) -> None:
        card = self.cards.get(key)
        if card is not None:
            self.scroll.reveal(card)

    def put_back(self, key: str) -> None:
        """× : a card taken out, its words kept."""
        self.commit()
        card = self.card(key)
        if card is None:
            return
        self._keep(lambda: meeting_runs.put_back(self.browse.conn, card))
        if self.open == key:
            self.open = ""
        self.refresh()
        self.win.setFocus()

    def toggle(self, key: str) -> None:
        """A card's head pressed: opened, the last one closed; or closed."""
        self.commit()
        self.open = "" if self.open == key else key
        self.draw()
        if self.open:
            QTimer.singleShot(0, self, lambda: self._reveal(key))

    def change(self, key: str, **to: Any) -> None:
        """A card changed by its owner: kept at once, and only what shows it drawn again."""
        s = self.standing(key)
        if s is None:
            return
        card = s.card
        new = replace(card, **to) if isinstance(card, SummaryCard) else meeting_runs.changed(self.model(), card, **to)
        if new == card:
            return
        self._keep(lambda: meeting_runs.keep(self.browse.conn, new))
        s.card = new  # type: ignore[assignment]
        if "prompt" in to:
            return  # nothing else shows it
        if "again" in to:
            self.refresh()
            return
        s.needs = (meeting_runs.summary_needs(self.model(), new) if isinstance(new, SummaryCard)
                   else meeting_runs.needs_of(self.model(), new, self.board.offered.get(key, []) if self.board is not None else []))
        self.redraw(key)
        self._foot()
        self.win.show_heads()

    def commit(self) -> None:
        for c in list(self.cards.values()):
            c.commit()

    # ---- a drag ----
    def drag(self, card: TaskCard, at: QPoint) -> None:
        mime = QMimeData()
        mime.setData(MIME, QByteArray(b"task"))
        drag = QDrag(self.win)
        drag.setMimeData(mime)
        drag.setPixmap(card.grab())
        drag.setHotSpot(at)
        self.dragging, self._dropped = card.task, False
        try:
            self.win.run_drag(drag)
        finally:
            task, self.dragging = self.dragging, None
            self._over(False)
        if self._dropped and task is not None:
            self.bring(task)

    def _over(self, on: bool) -> None:
        if on != self.place.over:
            self.place.over = on
            self.place.update()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        takes = (event.mimeData().hasFormat(MIME) and self.dragging is not None
                 and not (self.middle.indexOf(self.made_list) >= 0 and self.made_list.geometry().contains(event.position().toPoint())))
        self._over(takes)
        event.setAccepted(takes)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._over(False)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._over(False)
        if event.mimeData().hasFormat(MIME) and self.dragging is not None:
            self._dropped = True
            event.acceptProposedAction()

    # ---- Draft with Copilot (decision 1530) ----
    def draft(self) -> None:
        """Every card ready asked for: a run file each, the command on the clipboard, and the first one asked opened."""
        self.commit()
        ctx = self.browse.ctx
        if not self.reread():
            return
        b = self.board
        assert b is not None
        asked: list[meeting_runs.Asked] = []
        try:
            ctx.rolled_back(lambda: asked.append(meeting_runs.ask(self.browse.conn, ctx.data_root, ctx.fs, self.model(), b, ctx.now())))
        except (me.AskError, PackError) as e:
            self.draw()
            self.win.say(str(e), error=True)
            return
        except OSError as e:
            self.draw()
            self.win.say(f"What to draft couldn't be written into the pack ({type(e).__name__}).", error=True)
            return
        usage_count.step("meeting.draft")  # release 5.322
        a = asked[0]
        first = [*a.together, *([SUMMARY] if a.summary else []), *a.searching]
        if self.open not in first:
            self.open = first[0]
        self.refresh()
        self.guide_timer.start()
        QTimer.singleShot(0, self, lambda: self._reveal(self.open))
        agent = mg.AGENTS[mg.PACK_OUT]
        command = mg.command(agent, self.win.meeting) if a.shared else mg.command(agent, self.win.meeting, a.searching[0])
        QGuiApplication.clipboard().setText(command)
        alone = len(a.searching) - (0 if a.shared else 1)
        said = f"{command} is copied. In VS Code, paste it into a new chat and press Enter."
        if alone:
            said += f" {'Another task has' if alone == 1 else f'{alone} more tasks have'} a command of {'its' if alone == 1 else 'their'} own, on {'its card' if alone == 1 else 'their cards'}."
        self.win.say(said)

    def copy(self, command: str) -> None:
        QGuiApplication.clipboard().setText(command)
        self.win.say(f"{command} is copied. {PASTE}")

    def open_in_code(self) -> None:
        """Open in VS Code (decision 1261): the agents' workspace, on this click only."""
        problem = opener.start_workspace(self.browse.ctx.data_root, meeting_guide.STARTER)
        self.win.say(problem or "Opening VS Code.", error=bool(problem))

    # ---- a draft (decisions 1531 and 1532) ----
    def _checked(self, key: str) -> Standing | SummaryStanding | None:
        """The card's draft, read again just before it's used; None, said, when it isn't as it was shown."""
        self.commit()
        was, ask = self.standing(key), self.board.ask if self.board is not None else None
        if was is None or not self.reread():
            return None
        now = self.standing(key)
        if isinstance(was, SummaryStanding):
            why = meeting_open.summary_changed_since(was.out, now.out) if isinstance(now, SummaryStanding) else "Its card was put back."
        else:
            why = meeting_open.changed_since(was.request, ask, now.request if isinstance(now, Standing) else None,
                                             self.board.ask if self.board is not None else None)
        if why is None and now is not None and now.state in (meeting_runs.READY, meeting_runs.OPENED):
            return now
        self.draw()
        self.win.say(f"{why or 'It is not ready to use any more.'} It's shown as it is now.", error=True)
        return None

    def open_in_outlook(self, key: str) -> None:
        """Open in Outlook (``ui/meeting_open.py``), then Log progress on it. Nothing is sent."""
        values = self.cards[key].values() if key in self.cards else ([], "", rp.ASKS)
        s = self._checked(key)
        if s is None:
            return
        try:
            if isinstance(s, SummaryStanding):
                email = s.out.report.emails[0] if s.out.report is not None else None
                assert email is not None
                w = self.written(key, s.out.digest, email)
                out = meeting_open.summary(self.browse, self.win.meeting, s.out, 0, w)
            else:
                email = s.request.email()
                assert email is not None
                w = self.written(key, s.request.digest, email)
                out = meeting_open.request(self.browse, self.win.meeting, s.request, w, {x.doc: x for x in self.files(s)}, *values)
                self.kept.pop(s.request.digest, None)
        except outlook.OutlookError as e:
            self.draw()
            self.win.say(f"{me.WHAT if key == SUMMARY else rp.WHAT}: {e}", error=True)
            return
        usage_count.step("meeting.in_outlook")  # release 5.322
        meeting_guide.changed(self.browse)
        self.win.say(out.words, error=out.trouble)
        if out.request is not None:
            self.browse.ctx.log_request(out.request)

    def open_window(self, key: str) -> None:
        """The email window: To, Cc and the subject, or a draft opened before."""
        from docrepo.ui.meeting_email import open_email

        self.commit()
        open_email(self.browse, self.win.meeting, self.win, None if key == SUMMARY else key)

    def log(self, key: str) -> None:
        from docrepo.ui import request_pass

        s = self.standing(key)
        if isinstance(s, Standing):
            usage_count.step("meeting.log")  # release 5.322
            request_pass.log_it(self.browse, s.request)

    def save(self, key: str) -> None:
        """Save to the task (decision 1532): a Word document in its files."""
        s = self._checked(key)
        if not isinstance(s, Standing) or s.state != meeting_runs.READY:
            return
        r, ctx = s.request, self.browse.ctx
        draft = r.document()
        if draft is None or r.round is None:
            return
        try:
            out = run_document.save(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, self.model(), self.win.meeting, s.follow,
                                    r.round.digest, r.digest, draft, ctx.now())
        except run_document.DocumentError as e:
            self.draw()
            self.win.say(str(e), error=True)
            return
        usage_count.step("meeting.save_draft")  # release 5.322
        ctx.keep(out.model)
        meeting_guide.changed(self.browse)
        self.win.say(f"Saved {out.name} on {key}." + "".join(f" Problem: {p}" for p in out.problems), error=bool(out.problems))

    # ---- done (decision 1533) ----
    def done_with(self) -> None:
        self.commit()
        b = self.board
        if b is None or b.path is None:
            return
        self.browse.ctx.rolled_back(lambda: meeting_runs.done_with(self.browse.conn, b, self.browse.ctx.now()))
        usage_count.step("meeting.done")  # release 5.322
        meeting_guide.changed(self.browse)
        self.win.say("Done with this meeting. It's packed out until you move something in again.")


__all__ = ["ExecuteView", "MadeList", "RunCard", "SEARCH", "TaskCard"]
