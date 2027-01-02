"""Small widgets the capture window is built from: date fields, hours fields, chip pickers and "i" buttons. Also the
browse tool's forms' base, ``FormDialog``."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

from PySide6.QtCore import QDate, QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QPainter, QShortcut, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractButton,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
    QWidgetItem,
)

from libra.model import Model
from libra.ui import confirm
from libra.ui.tokens import C
from libra.ui.help_text import HELP
from libra.ui.look import LOOK, _Gate


SAVE_KEYS = ("Ctrl+Return", "Ctrl+Enter")
SCOPE_BUTTON = 22  # a chip picker's scope button, inside its box (release 5.231; the style's QWidget#chips QToolButton#iconButton)
EDIT_LEAST = 64  # the least room a chip picker's typing shares a line with its chips in, with a scope's button, whatever its hint (release 5.231)


def ask(parent: QWidget | None, title: str, text: str, yes: str, no: str = "Cancel") -> bool:
    """A question whose buttons say what they do, with no glossy icon, and Esc or Enter on the safe answer (release 5.61). True for ``yes``.
    Libra's own confirmation since release 5.187 (decision 863)."""
    return confirm.ask(parent, title, text, yes, no)


class FormDialog(QDialog):
    """A browse tool form. Ctrl+Enter saves it and closes it, as in the capture window (mods log round 2, M0035); Esc,
    Cancel or the window's close button closes it, asking first when something was changed.

    A form overrides ``save`` (check, then ``accept``) and, when its boxes aren't enough to tell, ``snapshot``, and calls
    ``mark_clean`` once it's filled. ``ask_discard`` is replaceable, so tests don't open a message box.
    """

    KEYS_HINT = "Ctrl+Enter saves. Esc closes, asking first if you've changed something."

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        for keys in SAVE_KEYS:
            QShortcut(QKeySequence(keys), self, self.save)
        self._clean: Any = None
        self.ask_discard: Callable[[], bool] = lambda: confirm.ask(self, "Close without saving?", f"What you changed in {self.windowTitle()} is lost.", "Close without saving", "Keep editing", danger=True)

    def save(self) -> None:
        self.accept()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """The footer's buttons changed sides in release 5.193; the keyboard's order didn't: the last field, the commit
        button, then Cancel."""
        super().showEvent(event)
        commit, cancel = getattr(self, "commit_button", None), getattr(self, "cancel_button", None)
        if commit is not None and cancel is not None and not getattr(self, "_tab_held", False):
            self._tab_held = True
            QWidget.setTabOrder(commit, cancel)

    def snapshot(self) -> Any:
        """What's in the form's boxes, to tell whether anything changed since ``mark_clean``."""
        out: list[Any] = []
        for w in self.findChildren(QWidget):
            if isinstance(w, QLineEdit):
                out.append(w.text())
            elif isinstance(w, QPlainTextEdit):
                out.append(w.toPlainText())
            elif isinstance(w, QComboBox):
                out.append(w.currentIndex())
            elif isinstance(w, QAbstractButton) and w.isCheckable():
                out.append(w.isChecked())
        return out

    def mark_clean(self) -> None:
        self._clean = self.snapshot()

    def changed(self) -> bool:
        return self.snapshot() != self._clean

    def reject(self) -> None:
        if self.changed() and not self.ask_discard():
            return
        super().reject()


def set_filled(widget: QWidget, filled: bool, name: str = "filled", value: bool | str | None = None) -> None:
    """Mark a field Parse and populate filled; the style sheet highlights it until it's edited. ``name`` and ``value`` set
    another style property instead, such as the found list's "empty"."""
    widget.setProperty(name, filled if value is None else value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class DropButton(QPushButton):
    """A button that opens a list, or moves on: its words, with a chevron 6 px after them, from the icon set, not a typed
    glyph (release 5.59). ``text()`` is only its words."""

    ROOM = 20

    def __init__(self, text: str = "", parent: QWidget | None = None, arrow: str = "chevron-down") -> None:
        super().__init__(text, parent)
        self.arrow = arrow

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        option = QStyleOptionButton()
        self.initStyleOption(option)
        edges = self.width() - self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self).width()
        return QSize(self.fontMetrics().horizontalAdvance(self.text().replace("&&", "&")) + self.ROOM + edges, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        from libra.ui import tokens
        from libra.ui.icons import tinted  # icons are drawn once there's an application, so not at import

        p = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        words, option.text = option.text, ""
        p.drawControl(QStyle.ControlElement.CE_PushButton, option)
        room = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        # Cut only when the words don't fit: Qt's eliding cuts some at exactly their width ("What-ifs", "Real plan", release 5.64).
        fits = self.fontMetrics().horizontalAdvance(words.replace("&&", "&")) <= room.width() - self.ROOM
        shown = words if fits else self.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, max(0, room.width() - self.ROOM))
        wide = self.fontMetrics().horizontalAdvance(shown.replace("&&", "&"))
        left = room.left()
        self.style().drawItemText(p, QRect(left, room.top(), wide + 2, room.height()),
                                  int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextShowMnemonic),
                                  option.palette, self.isEnabled(), shown, self.foregroundRole())
        colour = tokens.colour("disabled" if not self.isEnabled() else "text2")
        p.drawPixmap(left + wide + 6, (self.height() - 14) // 2, tinted(self.arrow, colour, 14, max(1.0, self.devicePixelRatioF())))


class ViewStack(QStackedWidget):
    """A stack that asks only for the room its page on show needs. Qt's holds the largest page's, so the widest view set the
    least width of every view, and the window couldn't snap to half a screen (release 5.58)."""

    def __init__(self) -> None:
        super().__init__()
        self.currentChanged.connect(lambda _: self.updateGeometry())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        page = self.currentWidget()
        return page.minimumSizeHint().expandedTo(page.minimumSize()) if page is not None else super().minimumSizeHint()


class ElidedLabel(QLabel):
    """One line of plain text that ends in "…" when it doesn't fit, with all of it in its tooltip. ``text()`` is always all of it
    (release 5.58)."""

    def __init__(self, text: str = "", parent: QWidget | None = None, objectName: str = "") -> None:  # noqa: N803 - Qt's name
        super().__init__(text, parent)
        if objectName:
            self.setObjectName(objectName)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(0, super().minimumSizeHint().height())

    def _shown(self) -> str:
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width())

    def setText(self, text: str) -> None:  # noqa: N802 - Qt's name
        super().setText(text)
        self.setToolTip(text if self._shown() != text else "")

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.setToolTip(self.text() if self._shown() != self.text() else "")

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        self.style().drawItemText(p, self.contentsRect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.palette(), self.isEnabled(),
                                  self._shown(), self.foregroundRole())


class WrappedLabel(QLabel):
    """Plain text that's one line where there's room and wraps where there isn't, all of it shown (release 5.343). In a
    ``FlowLayout`` it stays beside what's before it while it fits there, so its words never set how narrow a window can be."""

    def __init__(self, text: str = "", parent: QWidget | None = None, objectName: str = "") -> None:  # noqa: N803 - Qt's name
        super().__init__(text, parent)
        if objectName:
            self.setObjectName(objectName)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        self.ensurePolished()
        m = self.contentsMargins()
        width = self.fontMetrics().horizontalAdvance(self.text()) + m.left() + m.right() + 2
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(0, self.sizeHint().height())


class ElidedCheck(QCheckBox):
    """A tick box whose words end in "…" when they don't fit. Its tooltip has all of them, and ``text()`` is always all of them
    (release 5.58)."""

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(48, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(48, super().sizeHint().height())

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        room = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self).width()
        option.text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room)
        p.drawControl(QStyle.ControlElement.CE_CheckBox, option)


class FlowLayout(QLayout):
    """Lays its items out left to right, wrapping onto new lines, like words in a paragraph. A widget whose ``flowEnd``
    property is set sits at its line's right end, and one whose ``flowFill`` is set has a line of its own, as high as its words
    take at that width (release 5.331). A ``WrappedLabel`` too wide for a whole line has one of its own, wrapped on it."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 4) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 - Qt's name
        self._items.append(item)

    def insert_widget(self, index: int, widget: QWidget) -> None:
        self.addChildWidget(widget)
        self._items.insert(index, QWidgetItem(widget))
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect: QRect, move: bool) -> int:
        """Set the items out inside the margins, each centred on its line, so a tick box sits level with a combo box beside it.
        Returns the height they take."""
        m = self.contentsMargins()
        left, right = rect.x() + m.left(), rect.right() - m.right()
        x, y, line = left, rect.y() + m.top(), 0
        lines: list[tuple[int, int, list[tuple[QLayoutItem, int, QSize]]]] = []
        current: list[tuple[QLayoutItem, int, QSize]] = []
        for item in self._items:
            if item.isEmpty():  # a hidden control takes no room
                continue
            hint = item.sizeHint()
            if x + hint.width() > right and line > 0:
                lines.append((y, line, current))
                current = []
                x, y, line = left, y + line + self.spacing(), 0
            widget = item.widget()
            if isinstance(widget, WrappedLabel) and hint.width() > right + 1 - left > 0:  # it's on a line of its own by now
                hint = QSize(right + 1 - left, widget.heightForWidth(right + 1 - left))
            if widget is not None and widget.property("flowFill"):
                hint = QSize(right + 1 - left, widget.heightForWidth(right + 1 - left) if widget.hasHeightForWidth() else hint.height())
                if line > 0:
                    lines.append((y, line, current))
                    current = []
                    x, y, line = left, y + line + self.spacing(), 0
            if widget is not None and widget.property("flowEnd"):  # kept at the line's end, as the task page's More is
                x = max(x, right + 1 - hint.width())
            current.append((item, x, hint))
            x += hint.width() + self.spacing()
            line = max(line, hint.height())
        if move:
            for top, height, items in (*lines, (y, line, current)):
                for item, at, hint in items:
                    item.setGeometry(QRect(QPoint(at, top + (height - hint.height()) // 2), hint))
        return y + line + m.bottom() - rect.y()


class InfoButton(_Gate, QToolButton):
    """The small "i" button that shows what a field is for. Shown only with Show hints on."""

    def __init__(self, key: str, note: QLabel) -> None:
        super().__init__()
        self._init_gate()
        self.setText("i")
        self.setObjectName("info")
        self.setCheckable(True)
        self.setToolTip("What is this?")
        self.setAccessibleName("About this field")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        note.setText(HELP.get(key, "").replace("\n\n", "<br><br>"))
        note.setWordWrap(True)
        note.setObjectName("tip")
        note.hide()
        self.toggled.connect(note.setVisible)
        if not LOOK.show_help:
            QToolButton.setVisible(self, False)


class Toggle(QCheckBox):
    """A switch (release 5.193, decision 868): for a setting that takes effect the moment it's flipped, where a tick box is
    for a yes or no saved with its form. A 30 by 18 px track with round ends, the accent's fill when on; a 14 px knob 2 px
    inside it; its words, when it has any, 8 px after. It's a tick box to the keyboard and to a screen reader: Space flips
    it, and a click anywhere on it does. Painted from the theme's colours, with no style rule."""

    TRACK = QSize(30, 18)
    KNOB = 14
    GAP = 8

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        #: Where the knob is drawn while it slides (release 5.195, decision 870): 0 off, 1 on; None at rest, as checked says.
        self.knob: float | None = None
        self.toggled.connect(self._slide)

    def _slide(self, on: bool) -> None:
        from libra.ui import motion

        motion.animate(self, "knob", 0.0 if on else 1.0, 1.0 if on else 0.0, motion.TICK_MS, self._at,
                       lambda: self._at(None))

    def _at(self, knob: float | None) -> None:
        self.knob = knob
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        words = self.fontMetrics().horizontalAdvance(self.text()) + self.GAP if self.text() else 0
        return QSize(self.TRACK.width() + words + 2, max(20, self.TRACK.height() + 2, self.fontMetrics().height()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.sizeHint()

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802 - Qt's name
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        from PySide6.QtCore import QRectF

        from libra.ui import tokens

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(1, (self.height() - self.TRACK.height()) / 2, self.TRACK.width(), self.TRACK.height())
        on = self.isChecked()
        fill = "stroke_strong" if not self.isEnabled() else "accent_fill" if on else "control"
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tokens.tick_fill(track) if fill == "accent_fill" else QColor(tokens.colour(fill)))
        p.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        inset = (self.TRACK.height() - self.KNOB) / 2
        along = (1.0 if on else 0.0) if self.knob is None else self.knob
        x = track.left() + inset + along * (track.width() - 2 * inset - self.KNOB)
        p.setBrush(QColor(tokens.colour("on_accent")))
        p.drawEllipse(QRectF(x, track.top() + inset, self.KNOB, self.KNOB))
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            from libra.ui.look import paint_focus_ring

            paint_focus_ring(p, track.toAlignedRect().adjusted(-1, -1, 1, 1))
        if self.text():
            p.setPen(QColor(tokens.colour("text" if self.isEnabled() else "disabled")))
            left = int(track.right()) + self.GAP
            p.drawText(QRect(left, 0, self.width() - left, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        p.end()


def field(label: str, widget: QWidget | None, help_key: str | None = None, sub: str = "") -> QWidget:
    """A labelled field: its label (with an "i" button when there's help), the help note, then the widget."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)  # the label 4 px over its field (release 5.193, decision 868)
    row = QHBoxLayout()
    row.setSpacing(6)
    sub = sub if LOOK.show_help else ""  # a label's own hint, such as "a description for each", only with Show hints
    text = QLabel(f"{label} <span style='color:{C.text2}'>{sub}</span>" if sub else label)
    text.setObjectName("fieldLabel")
    if widget is not None:
        text.setBuddy(widget)
    row.addWidget(text)
    note = QLabel()
    if help_key:
        row.addWidget(InfoButton(help_key, note))
    row.addStretch()
    layout.addLayout(row)
    if help_key:
        layout.addWidget(note)
    if widget is not None:
        layout.addWidget(widget)
    box.setProperty("label", text)
    return box


def section(layout: QVBoxLayout, title: str) -> QLabel:
    """A form's section heading (the visual overhaul's O4): bold, with 32 px above it, in place of a group box."""
    layout.addSpacing(16)
    label = QLabel(title, objectName="heading")
    layout.addWidget(label)
    return label


def dialog_buttons(dialog: QWidget, commit: str, on_commit: Callable[[], None], on_cancel: Callable[[], None],
                   note: QWidget | None = None, cancel: str = "Cancel") -> QVBoxLayout:
    """A form's footer (release 5.193, decision 868, one form design): a hairline across the form, 12 px over a row of the
    note at the left (the keys' hint, shown with Show hints), then Cancel, then the commit button at the right end, the
    window's one accent button and its default. ``dialog.commit_button``, ``dialog.cancel_button`` and ``dialog.footer_row``
    (the row) are set; ``FormDialog`` keeps Tab going from the commit button to Cancel, as before the two changed sides."""
    foot = QVBoxLayout()
    foot.setSpacing(12)
    rule = QFrame(objectName="divider")
    rule.setFrameShape(QFrame.Shape.HLine)
    rule.setFrameShadow(QFrame.Shadow.Plain)  # one line in the stroke colour, not a sunken pair
    rule.setFixedHeight(1)
    foot.addWidget(rule)
    row = QHBoxLayout()
    row.setSpacing(8)
    if note is not None:
        row.addWidget(note, 1)
    row.addStretch()
    button = QPushButton(commit, objectName="primary")  # made first, so it's first in the focus chain
    button.setDefault(True)
    button.setMinimumWidth(96)
    button.clicked.connect(lambda _=False: on_commit())
    close = QPushButton(cancel)
    close.setMinimumWidth(88)
    close.clicked.connect(lambda _=False: on_cancel())
    row.addWidget(close)
    row.addWidget(button)
    foot.addLayout(row)
    dialog.commit_button = button  # type: ignore[attr-defined]
    dialog.cancel_button = close  # type: ignore[attr-defined]
    dialog.footer_row = row  # type: ignore[attr-defined]
    return foot


def fit_dialog(dialog: QWidget, body: QWidget, width: int, chrome: int = 140) -> None:
    """Size a form to its content, up to most of the screen, so it scrolls only on a small screen (decision 3)."""
    from PySide6.QtGui import QGuiApplication

    screen = dialog.screen() or QGuiApplication.primaryScreen()
    limit = int(screen.availableGeometry().height() * 0.85) if screen else 900
    dialog.resize(width, min(limit, body.sizeHint().height() + chrome))


def month_calendar() -> QCalendarWidget:
    """The app's calendar for picking a date: a date field's, and Another date…'s in the lists of Outlook's meetings
    (release 5.328, ``libra.ui.day_popover``)."""
    calendar = QCalendarWidget()
    calendar.setGridVisible(False)
    weekend = QTextCharFormat()  # Qt's weekends are red, and red means something's wrong
    weekend.setForeground(QColor(C.text2))
    calendar.setWeekdayTextFormat(Qt.DayOfWeek.Saturday, weekend)
    calendar.setWeekdayTextFormat(Qt.DayOfWeek.Sunday, weekend)
    return calendar


class DateField(QWidget):
    """A date, typed or picked from a calendar. Empty means none. Its value is always YYYY-MM-DD.

    In the new look (the visual overhaul's O4) it reads like the rest of Libra, "Fri 9 Oct 2026", while you're not in
    it, and shows YYYY-MM-DD while you type in it; the calendar button is inside the field, which is as wide as a date.
    """

    edited = Signal()
    picked = Signal()  # chosen from its menu, a day on the calendar or No date, rather than typed
    WIDTH = 176  # the new look's width: a date in words, and the calendar button

    def __init__(self) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.line = QLineEdit()
        self.line.setObjectName("dateLine")
        self.line.setPlaceholderText("YYYY-MM-DD")
        self.line.textEdited.connect(self._typed)
        menu = QMenu(self)
        self.calendar = month_calendar()
        self.calendar.clicked.connect(self._picked)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.calendar)
        menu.addAction(action)
        menu.addAction("No date", lambda: self._set_by_user(None))
        menu.aboutToShow.connect(self._sync_calendar)
        self._menu = menu
        layout.addWidget(self.line, 1)
        from libra.ui.icons import icon  # icons are drawn once there's an application, so not at import

        pick = self.line.addAction(icon("calendar"), QLineEdit.ActionPosition.TrailingPosition)
        pick.setToolTip("Pick a date")
        pick.triggered.connect(lambda: menu.popup(self.line.mapToGlobal(self.line.rect().bottomLeft())))
        self.line.installEventFilter(self)
        self.setMaximumWidth(self.WIDTH)
        self._show_timer = QTimer(self)  # after a focus change, by a timer that goes with the field
        self._show_timer.setSingleShot(True)
        self._show_timer.setInterval(0)
        self._show_timer.timeout.connect(self._show)

    def value(self) -> str | None:
        """YYYY-MM-DD, or what was typed when it isn't a date (``is_valid`` says so), or None."""
        day = parse_day(self.line.text())
        return day.isoformat() if day else (self.line.text().strip() or None)

    def is_valid(self) -> bool:
        text = self.line.text().strip()
        return not text or parse_day(text) is not None

    def set_value(self, value: str | None) -> None:
        self.line.setText(value or "")
        self._show()

    def _show(self) -> None:
        """The new look: the date in words while you're not in the field, YYYY-MM-DD while you are. A date that isn't one
        is left as typed, so you can see what to fix."""
        day = parse_day(self.line.text())
        if day is not None:
            self.line.setText(day.isoformat() if self.line.hasFocus() else f"{day:%a} {day.day} {day:%b %Y}")

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is self.line and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._show_timer.start()
        return False

    def _typed(self) -> None:
        set_filled(self.line, False)
        self.edited.emit()

    def _set_by_user(self, value: str | None) -> None:
        self.set_value(value)
        self._typed()
        self.picked.emit()

    def _picked(self, day: QDate) -> None:
        self._menu.close()
        self._set_by_user(day.toString("yyyy-MM-dd"))

    def _sync_calendar(self) -> None:
        if self.is_valid() and self.value():
            self.calendar.setSelectedDate(QDate.fromString(self.value(), "yyyy-MM-dd"))


def parse_day(text: str) -> date | None:
    """A date typed as YYYY-MM-DD, or shown in words as "Fri 9 Oct 2026"; None when it's neither."""
    text = text.strip()
    if len(text) == 10 and text[4:5] == "-":
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    for form in ("%a %d %b %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, form).date()
        except ValueError:
            continue
    return None


class HoursField(QLineEdit):
    """Hours: a number such as 6 or 2.5, or empty."""

    def __init__(self) -> None:
        super().__init__()
        self.setPlaceholderText("Hours")
        self.textEdited.connect(lambda: set_filled(self, False))

    def value(self) -> float | None:
        text = self.text().strip()
        return float(text) if text else None

    def is_valid(self) -> bool:
        try:
            v = self.value()
            return v is None or v >= 0
        except ValueError:
            return False

    def set_value(self, value: float | str | None) -> None:
        if value is None or value == "":
            self.setText("")
        else:
            number = float(value)
            self.setText(str(int(number)) if number.is_integer() else str(number))


@dataclass(frozen=True)
class Option:
    """A choice in a chip picker. ``value`` is an ID, or a name for something new."""

    value: str
    label: str
    sub: str = ""
    new: bool = False


@dataclass
class Chip:
    value: str
    label: str
    new: bool = False
    filled: bool = False


class ScopeList(Protocol):
    """The list a chip picker's scope shows in place of its own suggestions (release 5.231): it picks into the picker
    itself (``ChipPicker.add``, then ``ChipPicker.set_scope(None)``)."""

    def show_for(self, text: str) -> None: ...

    def hide(self) -> None: ...

    def switched_off(self) -> None:
        """The scope switched off: its list hidden, and anything it was asking put away."""

    def isVisible(self) -> bool: ...  # noqa: N802 - as a widget's

    def key(self, key: int, mods: Any) -> bool: ...


@dataclass(frozen=True)
class Scope:
    """Another search a chip picker can switch to (release 5.231, the design workspace's
    ``docs/mods/calendar-agendas-plan.md``, decision 997): the agenda box's Outlook events. Switched on by its button at the
    box's right end (``icon``, ``tip``) or by one of its ``words`` typed at the start of the box with a space after, which is
    taken out; while it's on, its ``tag`` stands before the typing as a chip with its ×, the box's placeholder is
    ``placeholder``, the button shows as pressed, and ``list`` shows in place of the picker's own suggestions. Switched off
    by the tag's ×, the button, Backspace in the empty box, Esc with the list hidden, or a pick."""

    words: tuple[str, ...]
    tag: str
    placeholder: str
    icon: str
    tip: str
    list: ScopeList


def label_options(model: Model, text: str, picked: list[str]) -> list[Option]:
    """The labels a label picker suggests for what's typed: active ones not picked yet, by name. A sublabel shows as
    "Production line › Line 1", and typing either name finds it; a parent label is a heading, never offered on its own
    (release 5.9, mods log round 2, M0051)."""
    q = text.strip().lower()
    return [Option(lb.name, model.label_path(lb.name), ", ".join(lb.keywords)) for lb in model.active_labels()
            if lb.name not in picked and not model.is_parent_label(lb.name) and (not q or q in model.label_path(lb.name).lower())][:7]


def label_filter(model: Model) -> tuple[list[tuple[str, str]], list[tuple[str, list[str]]]]:
    """A Labels filter's choices and sets: each label a task can have, and each parent label, which ticks its sublabels."""
    choices = [(model.label_path(lb.name), lb.name) for lb in model.active_labels() if not model.is_parent_label(lb.name)]
    sets = [(f"{lb.name}: all", model.sublabels(lb.name)) for lb in model.active_labels() if model.is_parent_label(lb.name)]
    return choices, sets


def people_filter(model: Model) -> tuple[list[tuple[str, str]], list[tuple[str, list[str]]]]:
    """A People filter's choices and sets: each active person, and each group first, which ticks its people (M0033)."""
    return [(p.name, p.id) for p in model.active_people()], [(f"Group: {g}", model.group_people(g)) for g in model.groups()]


def people_options(model: Model, me: str | None, text: str, picked: list[str], first: Sequence[str] = ()) -> list[Option]:
    """The people a people picker suggests for what's typed: active ones not picked yet, by name or alias; those in ``first``
    (a meeting's attendees, release 5.321) ahead of the rest."""
    q = text.strip().lower()
    out = []
    for p in model.active_people():
        names = [p.name, *p.aliases]
        if p.id not in picked and (not q or any(q in n.lower() for n in names)):
            out.append(Option(p.id, p.name + (" (me)" if p.id == me else ""), ", ".join(p.aliases)))
    out.sort(key=lambda o: o.value not in first)
    return out[:7]


class ChipPicker(QWidget):
    """Picks several labels, people or agenda targets: chips for those picked, and a box to search for more.

    ``options(text, picked_values)`` gives the choices for what's typed. With ``create_text`` set, typing
    something that isn't there offers to create it (as "new", made when the capture is saved).
    """

    changed = Signal()

    def __init__(self, options: Callable[[str, list[str]], list[Option]], placeholder: str, create_text: str | None = None) -> None:
        super().__init__()
        self._options = options
        self._create_text = create_text
        self._chips: list[Chip] = []
        self._placeholder = placeholder
        #: Its scopes, their buttons, and the one switched on (release 5.231, ``add_scope``).
        self._scopes: list[tuple[Scope, QToolButton]] = []
        self.scope: Scope | None = None
        self._tag: QToolButton | None = None
        #: Its narrow and wide widths, when it fits itself (``fit_widths``); None keeps whatever width it's given. And its
        #: width while a scope is on, when it's wider (release 5.231): its tag and placeholder beside the typing.
        self._widths: tuple[int, int] | None = None
        self._scoped_width: int | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.box = QWidget()
        self.box.setObjectName("chips")
        self._flow = FlowLayout(self.box)
        self._flow.setContentsMargins(4, 1, 4, 1)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setFrame(False)
        self.edit.setMinimumWidth(max(120, self.edit.fontMetrics().horizontalAdvance(placeholder) + 24))  # the whole hint shows
        self.edit.textEdited.connect(self._suggest)
        self.edit.installEventFilter(self)
        self._flow.addWidget(self.edit)
        self.list = QListWidget()
        self.list.setObjectName("suggestions")
        self.list.setMaximumHeight(150)
        self.list.hide()
        self.list.itemClicked.connect(self._pick_item)
        layout.addWidget(self.box)
        layout.addWidget(self.list)
        self.box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

    def fit_widths(self, narrow: int, wide: int, scoped: int | None = None) -> None:
        """Narrow while nothing's picked and the box hasn't the keyboard, wide once it has either (release 5.268, the
        capture window's top line: its Agenda as small as board A draws it, so the item box has the room); ``scoped``
        while a scope is on (release 5.231), so its tag and its placeholder show whole beside the typing."""
        self._widths = (narrow, wide)
        self._scoped_width = scoped
        self._fit()

    def _fit(self) -> None:
        if self._widths is not None:
            self.setFixedWidth(self._width_to_be())
        self._edit_room()

    def _width_to_be(self) -> int:
        """The width ``fit_widths`` gives it now: narrow, wide, or its scope's."""
        if self._widths is None:
            return self.width()
        narrow, wide = self._widths
        if self.scope is not None:
            return max(wide, self._scoped_width or wide)
        return wide if self._chips or self.edit.hasFocus() else narrow

    # ---- scopes (release 5.231) ----
    def add_scope(self, scope: Scope) -> None:
        """A scope and its button, at the box's right end inside its frame. The button takes the mouse only, so the box
        keeps the keyboard; the box's typing is narrowed to leave it room."""
        from libra.ui.icons import icon, icon_size  # here, so the widgets don't need the icons to load

        button = QToolButton(self.box)
        button.setObjectName("iconButton")
        button.setIcon(icon(scope.icon))
        button.setIconSize(icon_size(14))
        button.setFixedSize(SCOPE_BUTTON, SCOPE_BUTTON)
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setToolTip(scope.tip)
        button.setAccessibleName(scope.tip)
        button.clicked.connect(lambda _=False, s=scope: self._toggle_scope(s))
        self._scopes.append((scope, button))
        m = self._flow.contentsMargins()
        self._flow.setContentsMargins(m.left(), m.top(), 4 + SCOPE_BUTTON * len(self._scopes) + 2, m.bottom())
        self.box.installEventFilter(self)
        self._place_scope_buttons()
        self._edit_room()

    def scope_button(self, scope: Scope | None = None) -> QToolButton | None:
        """A scope's button (the first scope's when none is named)."""
        return next((b for s, b in self._scopes if scope is None or s is scope), None)

    def _toggle_scope(self, scope: Scope) -> None:
        self.set_scope(None if self.scope is scope else scope)
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_scope(self, scope: Scope | None) -> None:
        """Switch a scope on (its tag, placeholder, pressed button and list) or off (None: the usual search again)."""
        if scope is self.scope:
            return
        if self.scope is not None:
            self.scope.list.switched_off()
        self.scope = scope
        for s, b in self._scopes:
            b.setChecked(s is scope)
        self.edit.setPlaceholderText(scope.placeholder if scope is not None else self._placeholder)
        self.list.hide()
        self._render()
        if scope is not None and (self.edit.hasFocus() or self.edit.text()):
            scope.list.show_for(self.edit.text())
        elif scope is None and self.edit.hasFocus() and self.edit.text():
            self._suggest()

    def _scope_typed(self) -> bool:
        """A scope's word typed at the start of the box, with a space: the scope switched on and the word taken out."""
        if self.scope is not None:
            return False
        text = self.edit.text()
        low = text.casefold()
        for scope, _ in self._scopes:
            word = next((w for w in scope.words if low.startswith(w.casefold() + " ")), None)
            if word is not None:
                self.edit.setText(text[len(word) + 1:])
                self.set_scope(scope)
                return True
        return False

    def _place_scope_buttons(self) -> None:
        """The scope buttons at the box's right end, centred on its first line."""
        line = self.edit.sizeHint().height() + self._flow.contentsMargins().top() + self._flow.contentsMargins().bottom()
        x = self.box.width() - 3
        for _, b in reversed(self._scopes):
            x -= SCOPE_BUTTON
            b.setGeometry(x, max(0, (min(line, self.box.height()) - SCOPE_BUTTON) // 2), SCOPE_BUTTON, SCOPE_BUTTON)
            b.raise_()

    def _edit_room(self) -> None:
        """With scopes, the typing takes the room the box's last line leaves it, after the chips and the tag, not its own
        wider wish, so the buttons stay on the first line in the box's narrow width; with too little left there for its whole
        hint (and at least ``EDIT_LEAST``), it has a line of its own (release 5.231)."""
        if not self._scopes:
            return
        m = self._flow.contentsMargins()
        line = self._width_to_be() - m.left() - m.right() - 2
        gap, x = self._flow.spacing(), 0
        for i in range(self._flow.count() - 1):  # the chips and the tag, flowed as the layout flows them; the typing is last
            w = self._flow.itemAt(i).widget()
            if w is None:
                continue
            w.ensurePolished()  # the style's padding, so it's measured as it's drawn
            width = min(w.sizeHint().width(), line)
            x = width if x and x + gap + width > line else x + (gap if x else 0) + width
        room = line - x - (gap if x else 0)
        least = self.hint_room()
        self.edit.setFixedWidth(room if room >= least else max(least, line))

    def hint_room(self) -> int:
        """The least the typing takes beside the chips: its hint whole, with the style's 7 px padding a side and Qt's own
        2 px margins, and never under ``EDIT_LEAST`` (release 5.231)."""
        return max(EDIT_LEAST, self.edit.fontMetrics().horizontalAdvance(self.edit.placeholderText()) + 2 * 7 + 2 * 2 + 2)

    # ---- the chips ----
    def chips(self) -> list[Chip]:
        return list(self._chips)

    def values(self) -> list[str]:
        return [c.value for c in self._chips]

    def set_chips(self, chips: list[Chip]) -> None:
        self._chips = list(chips)
        self._render()

    def add(self, chip: Chip) -> None:
        if any(c.value.lower() == chip.value.lower() and c.new == chip.new for c in self._chips):
            return
        for c in self._chips:
            c.filled = False
        self._chips.append(chip)
        self._render()
        self.changed.emit()

    def remove(self, index: int) -> None:
        del self._chips[index]
        for c in self._chips:
            c.filled = False
        self._render()
        self.changed.emit()

    def _render(self) -> None:
        while self._flow.count() > 1:
            item = self._flow.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        for i, chip in enumerate(self._chips):
            button = self._chip_widget(i, chip)
            self._flow.insert_widget(i, button)  # before the search box, which stays last
            button.show()
        self._tag = None
        if self.scope is not None:  # the scope's tag, before the typing (release 5.231)
            self._tag = QToolButton()
            self._tag.setObjectName("chip")
            self._tag.setProperty("scope", True)
            self._tag.setText(f"{self.scope.tag} ×")
            self._tag.setToolTip("Search as usual again (Backspace)")
            self._tag.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._tag.clicked.connect(lambda _=False: (self.set_scope(None), self.edit.setFocus()))
            self._flow.insert_widget(len(self._chips), self._tag)
            self._tag.show()
        self.box.updateGeometry()
        self._fit()

    def _chip_widget(self, i: int, chip: Chip) -> QWidget:
        """A chip: a click takes it off. A new one is made when the capture is saved. With a scope's button in the box
        (release 5.231), a long name is cut to the room beside it, its "new" and its × kept."""
        button = QToolButton()
        button.setObjectName("chip")
        button.setProperty("filled", chip.filled)
        suffix = f"{'  new' if chip.new else ''}  ×"
        label = chip.label
        if self._scopes:
            button.ensurePolished()  # the style's font, so the cut is measured in it
            fm = button.fontMetrics()
            m = self._flow.contentsMargins()
            room = self._width_to_be() - m.left() - m.right() - 2 - 20 - fm.horizontalAdvance(suffix)  # less its border and padding
            label = fm.elidedText(label, Qt.TextElideMode.ElideRight, max(40, room))
        button.setText(f"{label}{suffix}")
        button.setToolTip(f"Remove {chip.label}" + ("\nCreated when you save" if chip.new else ""))
        button.clicked.connect(lambda _=False, i=i: self.remove(i))
        return button

    # ---- suggestions ----
    def _suggest(self) -> None:
        if self._scope_typed():
            return
        if self.scope is not None:
            self.list.hide()
            self.scope.list.show_for(self.edit.text())
            return
        text = self.edit.text()
        options = self._options(text, self.values())
        query = text.strip()
        exact = any(o.label.lower() == query.lower() for o in options)
        if self._create_text and query and not exact:
            options.append(Option(query, self._create_text.format(query), "Created when you save", new=True))
        self.list.clear()
        for o in options:
            item = QListWidgetItem(f"{o.label}    {o.sub}" if o.sub else o.label)
            item.setData(Qt.ItemDataRole.UserRole, o)
            self.list.addItem(item)
        if options:
            self.list.setCurrentRow(0)
        self.list.setVisible(bool(options) and self.edit.hasFocus())

    def _pick_item(self, item: QListWidgetItem) -> None:
        option: Option = item.data(Qt.ItemDataRole.UserRole)
        self.edit.clear()
        self.list.hide()
        self.add(Chip(option.value, option.value if option.new else option.label.split("    ")[0], option.new))
        self.edit.setFocus()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is self.box and event.type() == QEvent.Type.Resize and self._scopes:
            self._place_scope_buttons()
        if watched is self.edit:
            if event.type() == event.Type.FocusIn:
                self._fit()
                self._suggest()
            elif event.type() == event.Type.FocusOut:
                if not self.list.underMouse():
                    self.list.hide()
                if self.scope is not None:
                    self.scope.list.hide()
                self._fit()
            elif event.type() == event.Type.KeyPress and isinstance(event, QKeyEvent) and self.scope is not None:
                return self._scope_key(event)
            elif event.type() == event.Type.KeyPress and isinstance(event, QKeyEvent):
                key = event.key()
                if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.list.isVisible():
                    row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                    self.list.setCurrentRow(max(0, min(row, self.list.count() - 1)))
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    if self.list.isVisible() and self.list.currentItem():
                        self._pick_item(self.list.currentItem())
                        return True
                if key == Qt.Key.Key_Escape and self.list.isVisible():
                    self.list.hide()
                    return True
                if key == Qt.Key.Key_Backspace and not self.edit.text() and self._chips:
                    self.remove(len(self._chips) - 1)
                    return True
        return super().eventFilter(watched, event)

    def _scope_key(self, event: QKeyEvent) -> bool:
        """A key in the box while a scope is on (decision 997): its list's keys first; then Esc with the list hidden, or
        Backspace in the empty box, switches the scope off (the tag goes before any chip); Tab closes the list."""
        scope, key = self.scope, event.key()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            scope.list.hide()
            return False
        if key == Qt.Key.Key_Escape and not event.modifiers():
            if scope.list.isVisible():
                scope.list.hide()
            else:
                self.set_scope(None)
            return True
        if key == Qt.Key.Key_Backspace and not self.edit.text() and not event.modifiers():
            self.set_scope(None)
            return True
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and not scope.list.isVisible() and not event.modifiers():
            scope.list.show_for(self.edit.text())
            return True
        return scope.list.key(key, event.modifiers())


class _StayOpenMenu(QMenu):
    """A menu whose tick boxes can be ticked one after another without it closing."""

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        action = self.activeAction()
        if action is not None and action.isEnabled() and action.isCheckable():
            action.trigger()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        action = self.activeAction()
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and action is not None and action.isCheckable():
            action.trigger()
            return
        super().keyPressEvent(event)


class CheckMenuButton(QPushButton):
    """A filter button whose menu has a tick box for each choice (mods log round 1, M0018). ``chosen`` sends the ticked
    values once the menu closes, so the list behind it is drawn again only then."""

    chosen = Signal(list)

    def __init__(self, noun: str, empty: str, choices: list[tuple[str, str]], picked: list[str],
                 sets: list[tuple[str, list[str]]] = ()) -> None:
        super().__init__()
        self.noun, self.empty = noun, empty
        self.picks = _StayOpenMenu(self)
        clear = self.picks.addAction(empty)
        clear.triggered.connect(lambda: [a.setChecked(False) for a in self.choices])
        self.picks.addSeparator()
        # Sets first (release 5.9): a group of people, or a parent label's sublabels. Ticking one ticks all of them.
        self.sets = []
        for label, members in sets:
            action = self.picks.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda on, ms=members: self._tick_set(ms, on))
            self.sets.append((action, list(members)))
        if self.sets:
            self.picks.addSeparator()
        self.choices = []
        for label, value in choices:
            action = self.picks.addAction(label)
            action.setCheckable(True)
            action.setChecked(value in picked)
            action.setData(value)
            action.toggled.connect(lambda _=False: self._name())
            self.choices.append(action)
        self.setMenu(self.picks)
        self._shown = self.values()
        self.picks.aboutToHide.connect(lambda: QTimer.singleShot(0, self._closed))  # after the action that closed it
        self._name()

    def values(self) -> list[str]:
        return [a.data() for a in self.choices if a.isChecked()]

    def _tick_set(self, members: list[str], on: bool) -> None:
        for a in self.choices:
            if a.data() in members:
                a.setChecked(on)

    def _name(self) -> None:
        picked = set(self.values())
        for action, members in self.sets:  # a set shows ticked when all of it is
            action.setChecked(bool(members) and set(members) <= picked)
        names = [a.text() for a in self.choices if a.isChecked()]
        shown = self.empty if not names else ", ".join(names) if len(names) <= 2 else f"{names[0]} and {len(names) - 1} more"
        self.setText(f"{self.noun}: {shown}")
        self.setToolTip(", ".join(names) if len(names) > 2 else "")
        # Room for the text and the menu's arrow: the stylesheet's padding isn't in the button's own size.
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance(self.text()) + 36)

    def _closed(self) -> None:
        if self.values() != self._shown:
            self._shown = self.values()
            self.chosen.emit(self._shown)
