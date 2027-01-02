"""A meeting's name picked from Outlook, in the capture window (release 5.272; the design workspace's
``docs/mods/meeting-pick-plan.md``, decisions 1336 to 1341). ``docrepo.meetings`` works out the rows, the row chosen, the
narrowing and what a pick gives; this draws them and takes the keys.

- **The button** (1337): a calendar at the right end of the meeting's name row, before its "i", "Pick the meeting from
  Outlook (Alt+Down)". It takes the mouse only, as the row's other buttons do (decision 1303), so the name box keeps the
  keyboard. Hidden, and Alt+Down doing nothing, for a one-off meeting picked at the top (its name is its own) and with
  Settings' Today's meetings off (decision 494: then nothing is read). The list never opens by itself.
- **The list** (1338): a ``RefPopup`` under the name box, the box keeping the keyboard, as the item box's list: at least
  360 px wide, up to 12 rows. Today and the next 6 days by day, under heads that can't be picked; each meeting's time, its
  subject (grey for a Free one) and what it's linked to. It opens on the meeting chosen (``meetings.chosen``), and the words
  typed in the box since it opened narrow it (``meetings.narrow``, day words too). Up and Down; Ctrl+Down and Ctrl+Up to
  the first meeting of the next or previous day; Enter or a click picks; Esc and Alt+Up close it, the box keeping what's in
  it; Tab closes it and goes on as Tab does.
- **The read** (1340): ``ctx.upcoming``, read when the list opens and its last try is 5 minutes old (F5 forgets it). A
  failed read's words are the list's own line, never the status line.
- **Another date** (release 5.328, decision 1614): the list's foot, always in view, is **Another date…**: the app's calendar
  (``docrepo.ui.day_popover``), any day, past ones too for notes written late. The day picked is read alone (``ctx.days``) and
  listed under its head, with **Back to this week**. A date typed whole that isn't in the list ("14 jan") offers
  **Meetings on Thu 14 Jan**, read only when that's picked. Enter with no meeting left does nothing, as before: the
  foot is reached with Down, Up or a click.
- **A pick** (1339, ``pick``): the meeting named by its day and subject (``meetings.pick_name``), counted as typed; with no
  task picked, what its link brings (``meetings.pick_target``): a meeting task, or an ordinary task with its agenda, or a
  person's agenda. Nothing is written: no link is made, nothing goes to Outlook.

A part of the capture window, as ``docrepo.ui.meeting_start`` is: its hooks there are one line each. The list itself,
``DayList``, is the agenda box's calendar scope's too (release 5.231, ``docrepo.ui.calendar_scope``).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem, QToolButton, QWidget

from docrepo import items, meetings, usage_count
from docrepo.dates import long_date
from docrepo.markup import plain_tip
from docrepo.save import meeting_case
from docrepo.ui import motion, tokens
from docrepo.ui.day_popover import DayPopover
from docrepo.ui.icons import icon, icon_size
from docrepo.ui.items_panel import RefPopup
from docrepo.ui.look import tip
from docrepo.ui.task_list import OPTION_ROLE, SUB_MIN, Row, TaskRowDelegate, Words, can_pick

if TYPE_CHECKING:
    from docrepo.ui.capture_window import CaptureWindow

#: The button's tooltip, and the name box's placeholder (decision 1337).
TIP, KEY = "Pick the meeting from Outlook", "Alt+Down"
PLACEHOLDER = "Name the meeting, or pick it from Outlook (Alt+Down)"
#: The list's least width and its most rows before it scrolls (decision 1338); it's the name box's width when that's wider.
LIST_W, LIST_ROWS = 360, 12
#: The line when typing leaves no meeting.
NO_MATCH = "No meetings match"
#: The list's foot, and the way back from a day picked with it (release 5.328, decision 1614).
ANOTHER, THIS_WEEK = "Another date…", "Back to this week"
#: What a row that isn't a meeting holds as its option's value, before its place among them.
ACT = "act:"


@dataclass(frozen=True)
class Act:
    """A row of the list that does something rather than name a meeting (release 5.328): **Another date…** (``pick``), or a
    list to show, ``day``'s, or this week's when that's None."""

    label: str
    day: date | None = None
    pick: bool = False


def acts_for(kind: str, typed: date | None, day: date | None, today: date) -> list[Act]:
    """The rows under a list's meetings: "Meetings on Thu 14 Jan" (``kind`` "Meetings" or "Events") for a date typed whole
    that isn't in the list showing (``day``'s, or this week's when that's None), Back to this week from a day's, and
    Another date… last, always."""
    out: list[Act] = []
    here = typed == day if day is not None else typed is not None and 0 <= (typed - today).days < meetings.WEEK_DAYS
    if typed is not None and not here:
        out.append(Act(f"{kind} on {long_date(typed, today)}", typed))
    if day is not None:
        out.append(Act(THIS_WEEK))
    return [*out, Act(ANOTHER, pick=True)]


class MeetingRowDelegate(TaskRowDelegate):
    """A meeting's row: its time in a column of its own, in grey; then its subject, grey for a Free one, as Today's rows
    have it; then what it's linked to, grey and smaller, giving way first when the row is short. A day's head and the
    list's line are the task list's ``Words``."""

    def __init__(self, popup: RefPopup, row_of) -> None:
        super().__init__(popup)
        self.row_of = row_of
        fm = QFontMetrics(self.font)
        self.time_w = max(fm.horizontalAdvance(t) for t in ("00:00–00:00", "until 00:00", "from 00:00", "All day"))

    def natural_width(self, o: Row, head: bool) -> int:
        if isinstance(o, Words):
            return super().natural_width(o, head)
        if self.row_of(o) is None:  # Another date… and its like
            return 2 * self.PAD + 4 + QFontMetrics(self.font).horizontalAdvance(o.label)
        w = 2 * self.PAD + 4 + self.time_w + self.GAP + QFontMetrics(self.font).horizontalAdvance(o.label)
        return w + (self.GAP + QFontMetrics(self.small).horizontalAdvance(o.sub) if o.sub else 0)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index) -> None:
        o: Row = index.data(OPTION_ROLE)
        if isinstance(o, Words):
            self._words(p, o, option.rect)
            return
        row = self.row_of(o)
        rect = option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver):  # as the task list's rows
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tokens.colour("hover")))
            p.drawRoundedRect(QRectF(rect.adjusted(4, 1, -4, -1)), tokens.RADIUS_S, tokens.RADIUS_S)
        fn, fs = QFontMetrics(self.font), QFontMetrics(self.small)
        base = int(rect.top() + (rect.height() + fn.ascent() - fn.descent()) / 2)
        left, right = rect.left() + self.PAD, rect.left() + rect.width() - self.PAD
        grey = QColor(tokens.colour("text2"))
        p.setFont(self.font)
        if row is None:  # Another date… and its like: their words from the left edge, as the heads'
            p.setPen(QColor(tokens.colour("text")))
            p.drawText(QPoint(left, base), o.label)
            p.restore()
            return
        p.setPen(grey)
        p.drawText(QPoint(left, base), row.time)
        left += self.time_w + self.GAP
        room = max(0, right - left)
        name_w = fn.horizontalAdvance(o.label)
        sub_w = fs.horizontalAdvance(o.sub) if o.sub else 0
        sub_room = 0
        if o.sub:  # the grey part gives way first, down to SUB_MIN; then the name does
            sub_room = min(sub_w, max(room - name_w - self.GAP, min(sub_w, SUB_MIN)))
            if room - sub_room - self.GAP < fn.horizontalAdvance("…") * 4:
                sub_room = 0
        name_room = room - (sub_room + self.GAP if sub_room else 0)
        name = o.label if name_w <= name_room else fn.elidedText(o.label, Qt.TextElideMode.ElideRight, name_room)
        free = row.appointment is not None and row.appointment.free
        p.setPen(grey if free else QColor(tokens.colour("text")))
        p.drawText(QPoint(left, base), name)
        if sub_room:
            shown = o.sub if sub_w <= sub_room else fs.elidedText(o.sub, Qt.TextElideMode.ElideRight, sub_room)
            p.setFont(self.small)
            p.setPen(grey)
            p.drawText(QPoint(left + fn.horizontalAdvance(name) + self.GAP, base), shown)
        p.restore()


class DayPopup(RefPopup):
    """The list with its last row, **Another date…**, kept in view as a foot under the rows that scroll (release 5.328,
    decision 1614: "always shown"). It's still the list's last row to the keys, hidden there and drawn by the foot."""

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.foot = _Foot(self)
        self.currentRowChanged.connect(lambda _row: self.foot.update())

    def pin_last(self, on: bool) -> None:
        """Hide the last row and give its place to the foot, or (not ``on``) no foot. Called each time the rows are filled."""
        self.setViewportMargins(0, 0, 0, self.delegate.row_height() if on else 0)
        if on:
            self.setRowHidden(self.count() - 1, True)
        self.foot.setVisible(on)
        self._place_foot()

    def current(self) -> Row | None:
        """The row chosen, and none when none is (no meeting to pick): Another date… is never picked by an Enter meant for a
        meeting."""
        return super().current() if self.currentRow() >= 0 else None

    def _place_foot(self) -> None:
        v = self.viewport().geometry()
        self.foot.setGeometry(v.left(), v.bottom() + 1, v.width(), self.delegate.row_height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._place_foot()


class _Foot(QWidget):
    """The popup's last row, drawn under its viewport with a hairline over it; a click picks it."""

    def __init__(self, popup: DayPopup) -> None:
        super().__init__(popup)
        self.popup = popup
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pop = self.popup
        last = pop.item(pop.count() - 1)
        if last is None:
            return
        p = QPainter(self)
        option = QStyleOptionViewItem()
        option.rect = self.rect()
        if pop.currentRow() == pop.count() - 1:
            option.state |= QStyle.StateFlag.State_Selected
        if self.underMouse():
            option.state |= QStyle.StateFlag.State_MouseOver
        pop.delegate.paint(p, option, pop.indexFromItem(last))
        p.setPen(QPen(QColor(tokens.colour("stroke")), 1))
        p.drawLine(0, 0, self.width(), 0)
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()  # not the window's: the box keeps the keyboard

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        pop = self.popup
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()) and pop.count():
            pop.picked.emit(pop.item(pop.count() - 1).data(OPTION_ROLE))


class DayList:
    """The list of a week's meetings by day (decision 1338): a ``RefPopup`` under a box in a window, the box keeping the
    keyboard; the list's lines first (a failed read's words, "No meetings match"), then each day's head, which can't be
    picked, and its meetings, each drawn by ``MeetingRowDelegate``. At least ``LIST_W`` wide, as wide as the box when that's
    wider, up to ``LIST_ROWS`` rows, fitted under the box. ``picked`` gets the row picked (Enter or a click); the list has
    closed by then. The meeting's name box has it (``MeetingPick``), and the agenda box's calendar scope (release 5.231).

    Under them since release 5.328 are its acts (``acts_for``), Another date… always in view at its foot; ``shown_day`` gets
    the day one asks for (None for this week), typed, picked in the calendar (``ask_day``) or Back to this week."""

    def __init__(self, window: QWidget, box: QWidget, picked: Callable[[meetings.PickRow], None],
                 linked_tip: Callable[[meetings.PickRow], str] | None = None,
                 shown_day: Callable[[date | None], None] | None = None) -> None:
        self.window, self.box, self.on_pick, self.on_day = window, box, picked, shown_day
        #: Another date…'s calendar while it's open: the day it starts on, its first day, and what Esc in it does.
        self.calendar: DayPopover | None = None
        self.start_day, self.least_day = date.min, None
        self.on_left: Callable[[], None] = lambda: None
        #: The rows that do something (release 5.328), by their option's value.
        self.acts: dict[str, Act] = {}
        #: A row's last tooltip line: what it's linked to.
        self.linked_tip = linked_tip or (lambda r: f"Linked to {r.linked}" if r.linked else "")
        self.popup = DayPopup(window)
        self.popup.delegate = MeetingRowDelegate(self.popup, self.row_of)
        self.popup.setItemDelegate(self.popup.delegate)
        self.popup.picked.connect(self._picked)
        #: The rows showing, by their option's value.
        self.shown: dict[str, meetings.PickRow] = {}
        #: Its most width: as wide as its rows, up to this (the agenda box's events, release 5.231); None keeps it at its
        #: least, as the meeting's name list has it.
        self.most: int | None = None

    def row_of(self, o: Row | None) -> meetings.PickRow | None:
        return self.shown.get(o.value) if isinstance(o, items.Option) else None

    def isVisible(self) -> bool:  # noqa: N802 - as the popup's
        return self.popup.isVisible()

    def hide(self) -> None:
        self.popup.hide()

    def show(self, rows: Sequence[meetings.PickRow], lines: Sequence[str], chosen: int, today: date, acts: Sequence[Act] = ()) -> None:
        """Show ``rows`` (heads and meetings, as ``meetings.week_rows`` gives them) under the list's ``lines``, on the row
        at ``chosen`` (an index in ``rows``; -1 for none), with ``acts`` under them: on a typed date's when there's no
        meeting, else on none, so Enter there does nothing."""
        w, p = self.window, self.popup
        out: list[Row] = [Words(line, heading=False) for line in lines]
        self.shown = {}
        for i, r in enumerate(rows):
            if r.appointment is None:
                out.append(Words(r.head))
                continue
            key = str(i)
            self.shown[key] = r
            out.append(items.Option(key, r.appointment.title, r.linked))
        lead = len(out) - len(rows)
        self.acts = {f"{ACT}{i}": x for i, x in enumerate(acts)}
        out += [items.Option(key, x.label) for key, x in self.acts.items()]
        if chosen < 0:
            offered = next((i for i, x in enumerate(acts) if x.day is not None), None)
            chosen = -lead - 1 if offered is None else len(rows) + offered
        width = max(LIST_W, self.box.width())
        p.min_width, p.max_width = width, max(width, self.most or width)
        at = self.box.mapTo(w, QPoint(0, self.box.height() + 4))
        p.max_rows = max(3, min(LIST_ROWS, (w.rect().bottom() - 4 - at.y()) // p.delegate.row_height()))  # under the box
        was = p.isVisible()
        p.show_options(out, at)
        for n in range(p.count()):  # what a screen reader says, and the tooltip, with the meeting's time and place
            r = self.row_of(p.item(n).data(OPTION_ROLE))
            if r is not None:
                a = r.appointment
                p.item(n).setText(", ".join(x for x in (r.time, a.title, r.linked) if x))
                p.item(n).setToolTip(plain_tip("\n".join(x for x in (a.title, f"{long_date(r.day, today)}, {r.time}", a.location,
                                                                      self.linked_tip(r)) if x)))
        p.pin_last(bool(acts))
        p.setCurrentRow(lead + chosen)
        if p.currentItem() is not None:
            p.scrollToItem(p.currentItem())
        if not was:
            x, y = p.x(), p.y()
            motion.animate(p, "rise", float(motion.POPUP_RISE), 0.0, motion.POPUP_MS, lambda v: p.move(x, y + int(round(v))))

    def key(self, key: int, mods) -> bool:
        """A key in the box while the list is open: Up and Down, Enter, and Ctrl+Down and Ctrl+Up by day. True when the
        list used it."""
        if not self.popup.isVisible():
            return False
        up_down = key in (Qt.Key.Key_Down, Qt.Key.Key_Up)
        if up_down and mods & Qt.KeyboardModifier.ControlModifier:
            self.by_day(1 if key == Qt.Key.Key_Down else -1)
            return True
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False  # the window's keys (Ctrl+Enter and the rest)
        if up_down or key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return self.popup.handle_key(key)
        return False

    def by_day(self, by: int) -> None:
        """Ctrl+Down and Ctrl+Up: the first meeting of the next or the previous day; nothing at either end."""
        p = self.popup
        picks = [(n, r) for n in range(p.count()) if (r := self.row_of(p.item(n).data(OPTION_ROLE))) is not None]
        here = self.row_of(p.item(p.currentRow()).data(OPTION_ROLE)) if p.currentItem() is not None else None
        if here is None:
            return
        days = sorted({r.day for _, r in picks})
        at = days.index(here.day) + by
        if 0 <= at < len(days):
            p.setCurrentRow(next(n for n, r in picks if r.day == days[at]))
            p.scrollToItem(p.currentItem())

    def _picked(self, o: Row) -> None:
        act = self.acts.get(o.value) if can_pick(o) else None
        if act is not None:
            if act.pick:
                self.ask_day()
            elif self.on_day is not None:
                self.on_day(act.day)
            return
        r = self.row_of(o) if can_pick(o) else None
        self.popup.hide()
        if r is not None and r.appointment is not None:
            self.on_pick(r)

    def ask_day(self) -> None:
        """Another date…: the calendar in the list's place, on ``start_day``. The day picked goes to ``shown_day``; Esc brings
        the list back (``on_left``), the box having the keyboard either way."""
        self.popup.hide()
        self.calendar = DayPopover(self.window, self.start_day, self.least_day, self._day_got, self._day_left)
        self.calendar.open_at(self.box.mapToGlobal(QPoint(0, self.box.height() + 4)))

    def _day_got(self, day: date) -> None:
        self.calendar = None
        if self.on_day is not None:
            self.on_day(day)

    def _day_left(self) -> None:
        self.calendar = None
        self.on_left()


class MeetingPick(QObject):
    """The button, the list and its keys, for the capture window's meeting name box (``CaptureWindow.meet_name``)."""

    def __init__(self, window: CaptureWindow) -> None:
        super().__init__(window)
        self.window = window
        self.box = window.meet_name
        self.button = QToolButton(objectName="iconButton")
        self.button.setIcon(icon("calendar"))
        self.button.setIconSize(icon_size(16))
        self.button.setFixedSize(tokens.ICON_BUTTON, tokens.ICON_BUTTON)
        self.button.setAccessibleName(TIP)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the mouse's only (decision 1303); the box keeps the keyboard
        tip(self.button, TIP, KEY)
        self.button.clicked.connect(self.toggle)
        self.list = DayList(window, self.box, lambda r: pick(self.window, r.appointment, self.day), shown_day=self.go)
        self.list.on_left = self._back
        #: The day picked with Another date… (release 5.328), or None for this week's list; and whether the box's name was
        #: typed when the list opened.
        self.day: date | None = None
        self.base_typed = False
        self.popup = self.list.popup
        #: The rows read for the list, before typing narrows them.
        self.rows: list[meetings.PickRow] = []
        self.base = ""  # what the box held when the list opened: words typed after it narrow the list
        self.now = window.ctx.now()
        self.cal: meetings.UpcomingCalendar = window.ctx.upcoming  # whose rows they are: the week's, or a day's
        self.box.installEventFilter(self)
        self.box.textEdited.connect(self._typed)

    # ---- when it's there ----
    def offered(self) -> bool:
        """Whether there's a list to pick from (decision 1337): meeting notes on, Settings' Today's meetings on, and the
        meeting not a one-off picked at the top."""
        w = self.window
        return w.meeting_on and w.ctx.settings.today_meetings and meeting_case(w.ctx.model(), w.meeting_task()) != "oneoff"

    def sync(self) -> None:
        """The button shown or hidden as the window changes; the list closed when there's none to pick from."""
        on = self.offered()
        self.button.setVisible(on)
        if not on:
            self.popup.hide()

    def row_of(self, o: Row | None) -> meetings.PickRow | None:
        return self.list.row_of(o)

    # ---- opening and filling ----
    def toggle(self) -> None:
        if self.popup.isVisible():
            self.popup.hide()
        else:
            self.open()

    def open(self) -> None:
        """Read the week when it's due and open the list on the meeting chosen. The box gets the keyboard."""
        if not self.offered():
            return
        self.base, self.base_typed = self.box.text(), self.window._meet_name_typed
        self._show(None)

    def go(self, day: date | None) -> None:
        """Another date…'s day, or a typed one, read alone and listed (release 5.328, decision 1614), or this week again
        (None). A date typed to get there comes out of the box, which holds what it did; other words stay in it."""
        w = self.window
        if meetings.typed_day(self.typed(), self.now.date(), past=True) is not None:
            self.box.setText(self.base)
            w._meet_name_typed = self.base_typed
            w.refresh()  # Save's line names the meeting
        self.base, self.base_typed = self.box.text(), w._meet_name_typed
        self._show(day)
        self._select_name()

    def _back(self) -> None:
        """Esc in the calendar: the list as it was, and the box."""
        self.box.setFocus(Qt.FocusReason.OtherFocusReason)
        self._select_name()
        self._fill()

    def _select_name(self) -> None:
        """The name DocRepo put in the box selected again, as it was when the meeting opened, so typing replaces it (decision
        1070); one the owner typed or picked is left with the cursor where it is."""
        if self.box.text() and not self.window._meet_name_typed:
            self.box.selectAll()

    def _show(self, day: date | None) -> None:
        w = self.window
        self.day, self.now = day, w.ctx.now()
        known = meetings.links(w.ctx.conn)
        self.cal = w.ctx.upcoming.get(self.now) if day is None else w.ctx.days.get(day, self.now)
        self.rows = meetings.week_rows(self.cal.appointments, w.ctx.model(), known, self.now, *(() if day is None else (1, day)))
        if not self.box.hasFocus():
            self.box.setFocus(Qt.FocusReason.OtherFocusReason)
        self._fill()

    def typed(self) -> str:
        """The words typed in the box since the list opened (decision 1338), not what it held then: all of it when what it
        held was typed over."""
        text, base = self.box.text(), self.base
        if text.startswith(base):
            return text[len(base):]
        return "" if base.startswith(text) else text

    def _fill(self) -> None:
        """The list for what's typed: the list's line when there's one, then the days and their meetings, on the chosen
        (another day's on its first), then what else can be picked (``acts_for``)."""
        today, typed = self.now.date(), self.typed()
        shown = meetings.narrow(self.rows, typed, today)
        acts = acts_for("Meetings", meetings.typed_day(typed, today, past=True), self.day, today)
        lines = [x for x in (self.cal.line(sum(1 for r in self.rows if r.appointment is not None)),) if x]
        if self.rows and not any(r.appointment for r in shown) and acts[0].day is None:
            lines.append(NO_MATCH)
        if self.day is None or self.day == today:
            at = meetings.chosen(shown, self.now)
        else:
            at = next((i for i, r in enumerate(shown) if r.appointment is not None), -1)
        self.list.start_day = self.day or today
        self.list.show(shown, lines, at, today, acts)

    def _typed(self, _text: str) -> None:
        if self.popup.isVisible():
            self._fill()

    # ---- keys ----
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is self.box:
            if event.type() == QEvent.Type.KeyPress:
                return self._key(event)
            if event.type() == QEvent.Type.FocusOut:
                self.popup.hide()
        return super().eventFilter(watched, event)

    def _key(self, event) -> bool:
        key, mods = event.key(), event.modifiers()
        up_down = key in (Qt.Key.Key_Down, Qt.Key.Key_Up)
        down = key == Qt.Key.Key_Down
        if up_down and mods & Qt.KeyboardModifier.AltModifier:
            if not self.offered():
                return False
            if down and not self.popup.isVisible():
                self.open()
            elif not down:
                self.popup.hide()
            return True
        if not self.popup.isVisible():
            return False
        if key == Qt.Key.Key_Escape:  # the list closes; the window stays, the box keeping what's in it
            self.popup.hide()
            return True
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.popup.hide()
            return False  # and goes on as Tab does
        return self.list.key(key, mods)

    def by_day(self, by: int) -> None:
        """Ctrl+Down and Ctrl+Up: the first meeting of the next or the previous day; nothing at either end."""
        self.list.by_day(by)


def pick(c: CaptureWindow, a: meetings.Appointment, day: date | None = None) -> None:
    """A meeting picked from the list (decision 1339). With no task picked, what its link brings first, as its Today row
    does: its task (a meeting's, or one the new meeting goes under) and the agenda a new meeting's notes work through,
    which a link that brings none clears. Then its name (``meetings.pick_name``), counted as typed, so a task picked after
    doesn't overwrite it; a one-off meeting's is its own. With tasks to make in the item box (release 5.328, decision 1616)
    the new meeting goes under them, so a pick only names it. ``day``: the other day it was picked from (Another date…); from
    a past one, the meeting starts on its own day, the one in its name (``meet_day``), as the notes are written late; else it's
    made today, as before. Nothing is written; the cursor goes to the notes."""
    usage_count.step("capture.meeting_pick")  # release 5.322
    m = c.ctx.model()
    if not c.task and not c.task_box.makes:
        before = c.notes_agenda(m)
        brings = meetings.pick_target(m, meetings.links(c.ctx.conn), a)
        c.agenda_from = brings.agenda_from
        if brings.task:
            c._meet_name_typed = False  # a one-off's own name; a regular meeting's is set below
            c.set_task(brings.task)
        if c.notes_agenda(m) != before:
            c.agenda_ticks = {}
    c.meet_day = ""
    if meeting_case(m, c.meeting_task()) != "oneoff":
        c.meet_day = a.start.date().isoformat() if day is not None and day < c.ctx.now().date() else ""
        c.meet_name.setText(meetings.pick_name(m, c.meeting_task(), a))
        c._meet_name_typed = True
    c.read_items()
    c.content.setFocus(Qt.FocusReason.OtherFocusReason)
