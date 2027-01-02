"""The status block (release 5.229, the design workspace's ``docs/mods/views-standard-plan.md``, decisions 959 and 1014):
the update card as one widget, on the task page and in the work window (and, from release 5.230, the side panel's preview).

Its parts, the same wherever it is: its name ("Latest update", "Last update" once the task is closed) and when that was
written (its age in the tooltip), the waiting mark while the task waits (``statusWait``, in the caution colour from the
follow-up day, ending in "…" in a block too narrow for it, so the block fits the side panel), its words, Got it and Log progress… as small buttons at its bottom right (release 5.185, the redesign's
decision 859), and the **History** behind the fold at its right: always there with its words ("3 updates", "History"
while there's none yet), kept per task by whoever shows it, with Show every change at its foot (release 5.203); a
project's gathers what its work says when it opens (release 5.222, decision 987).

``StatusBlock(css, entry=True)`` is the work window's: whose block it is when another task is picked, and the quick entry
bar under it (release 5.152's decisions 678, 701 and 702), with More opening Log progress's form in it (release 5.175,
decision 764). Without ``entry`` there's no bar, and nothing of it is built.

What it shows comes as a ``StatusFacts``, made from ``Pages``' parts by whoever shows it (``StatusFacts.of_parts`` for
the task page's ``task_parts``). Every link it has goes out through its one signal, ``link``; a click on the fold through
``log_toggled``, for its host to keep.

``FoldButton``, ``CardActions`` and ``fit_view`` were ``task_header``'s, ``EntryBox`` and ``StateButton`` ``workspace_parts``'s,
moved here with the block they belong to.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QStyle, QStyleOptionButton,
                               QStylePainter, QToolButton, QVBoxLayout, QWidget)

from docrepo.markup import plain_tip
from docrepo.ui import tokens
from docrepo.ui.icons import icon
from docrepo.ui.page_view import FitPageView
from docrepo.ui.task_tile import STATE_ICONS
from docrepo.ui.widgets import DropButton, ElidedLabel

#: The quick entry, closed and opened into Log progress's form (release 5.175, decision 764).
HINT = "Enter update · Shift+Enter note"
MORE_HINT = "Enter logs it all · Shift+Enter note"
MORE_TIP = "More (Alt+Down): State, Waiting on and Today under the line, as Log progress has them"
LESS_TIP = "Less (Alt+Down): the line alone, Enter keeping an update"
#: Below this width the quick entry's hint goes, so the line keeps its room.
HINT_ROOM = 640
#: The History's words when the task has no History to count (decision 921's word for none yet).
HISTORY = "History"
#: The History's own page when there's nothing in it, nor anything gathered from a project's work to read.
NO_CHANGES = '<p class="note">No changes yet.</p>'


def fit_view(css: str, margins: tuple[int, int, int, int]) -> FitPageView:
    """A part of a page as tall as its words, with no ground of its own (release 5.84)."""
    view = FitPageView()
    view.document().setDefaultStyleSheet(css)
    view.set_margins(*margins)
    view.viewport().setAutoFillBackground(False)
    return view


def parse_actions(text: str) -> list[tuple[str, str, str]]:
    """The block's commands from ``task_parts``' "status_actions": a line each, address, words and tooltip by tabs."""
    return [tuple(line.split("\t", 2)) for line in text.split("\n") if line.count("\t") == 2]  # type: ignore[misc]


def set_late(label: QLabel, late: bool) -> None:
    """The waiting mark in the caution colour from the follow-up day, by its ``late`` property (release 5.185)."""
    label.setProperty("late", late)
    label.style().unpolish(label)
    label.style().polish(label)


@dataclass
class StatusFacts:
    """What the status block shows (``CardFacts`` until release 5.229): whose it is (empty for the task the window is
    about), its name ("Latest update"), when it was written and its age, the waiting mark, its words as HTML, its commands,
    and its History: whether it has one (a meeting's notes read in place don't), its page as HTML, its words ("3 updates")
    and whether it's open, as the owner left it on this task. ``work`` reads a project's In its work when the History
    opens (release 5.222, decision 987). The rest is the quick entry bar's (a block built with ``entry``): whether it's
    there (a task being edited), the task's title and state, and which of Later… or Add to Today shows (702)."""

    whose: str = ""
    name: str = "Latest update"
    when: str = ""
    when_tip: str = ""
    wait: str = ""
    wait_tip: str = ""
    late: bool = False
    body: str = ""
    #: The block's commands as buttons (release 5.185): (address, words, tooltip), as ``Pages.status_actions`` gives them.
    actions: list[tuple[str, str, str]] = field(default_factory=list)
    history: bool = False
    log: str = ""
    changes: str = ""
    log_open: bool = False
    work: Callable[[], str] | None = None
    entry: bool = False
    title: str = ""
    state: str = ""
    later: bool = False
    add: bool = False

    @classmethod
    def of_parts(cls, parts: dict[str, str], work: Callable[[], str] | None = None, log_open: bool = False) -> StatusFacts:
        """The facts from a task page's parts (``Pages.task_parts``' ``status_*`` keys): ``work`` is read only when the
        parts say there's a work to read (``status_log_work``)."""
        age = parts.get("status_age", "")
        due = bool(parts.get("status_log_work"))
        return cls(name=parts["status_name"], when=parts["status_when"], when_tip=f"The latest update was written {age}" if age else "",
                   wait=parts.get("status_wait", ""), wait_tip=parts.get("status_wait_tip", ""), late=bool(parts.get("status_wait_late")),
                   body=parts["status_body"], actions=parse_actions(parts.get("status_actions", "")),
                   history=True, log=parts["status_log"], changes=parts["status_log_summary"], log_open=log_open,
                   work=work if due else None)


class FoldButton(QToolButton):
    """The History's fold on a status block. A project's words (release 5.222, the project plan's decision 987),
    "3 updates · 12 in its work", fall back to their first part, "3 updates", while the block is too narrow for them, so
    the narrowest pane still holds the block as it did; the tip keeps the whole. Its size asks for the whole words and
    settles for the first part."""

    def __init__(self) -> None:
        super().__init__(objectName="statusLog")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)  # a tool button's is fixed
        self._words = ""

    def setText(self, text: str) -> None:  # noqa: N802 - Qt's name
        self._words = text
        self.setToolTip(f"History: {text}" if text else "")
        self._fit()
        self.updateGeometry()

    def _with(self, words: str) -> QSize:
        """The button's size with ``words`` shown: Qt's own size for the words it shows (not through ``sizeHint``, which
        Qt's ``minimumSizeHint`` would call back), moved by the difference."""
        size = QToolButton.sizeHint(self)
        fm = self.fontMetrics()
        return QSize(size.width() + fm.horizontalAdvance(words) - fm.horizontalAdvance(self.text()), size.height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self._with(self._words)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self._with(self._words.split(" · ")[0])

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._fit()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Fitted again as it's shown: Qt sends a size given while hidden before the button counts as visible, so a block
        laid out narrow while hidden, or on a page of a stack switched in, would keep the whole words, cut off."""
        super().showEvent(event)
        self._fit()

    def _fit(self) -> None:
        narrow = self.isVisible() and self.width() < self.sizeHint().width()
        words = self._words.split(" · ")[0] if narrow else self._words
        if words != self.text():
            super().setText(words)


class WaitMark(QLabel):
    """The waiting mark (``statusWait``): its whole words while there's room for them, as before, and ending in "…" in a
    block too narrow for them, such as the side panel's preview (release 5.230), so the block fits the panel; its tooltip
    is the wait's own, with the whole. ``text()`` is always the whole."""

    def __init__(self) -> None:
        super().__init__("", objectName="statusWait")
        self.setTextFormat(Qt.TextFormat.PlainText)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), self.fontMetrics().horizontalAdvance("· …") + 2), hint.height())

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        room = self.contentsRect()
        words = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room.width())
        self.style().drawItemText(p, room, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.palette(), self.isEnabled(),
                                  words, self.foregroundRole())


class CardActions(QWidget):
    """The block's commands as small buttons at its bottom right (release 5.185, the redesign's decision 859): Got it
    while the task waits, then Log progress…. A click sends the command's address; Tab reaches them after the block's
    words, and a click doesn't take the keyboard from where it is."""

    link = Signal(str)

    def __init__(self) -> None:
        super().__init__(objectName="cardActions")
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 8, 0, 0)
        self.lay.setSpacing(6)
        self.lay.addStretch(1)
        self.buttons: list[QPushButton] = []

    def set_actions(self, actions: list[tuple[str, str, str]]) -> None:
        for b in self.buttons:
            b.hide()
            b.deleteLater()
        self.buttons = []
        for href, words, tip in actions:
            b = QPushButton(words, objectName="cardAction")
            b.setFont(tokens.ui_font(tokens.CAPTION))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, h=href: self.link.emit(h))
            self.lay.addWidget(b)
            self.buttons.append(b)
        self.setVisible(bool(actions))

    def text(self) -> str:
        """The buttons' words, for the tests."""
        return " ".join(b.text() for b in self.buttons)


class EntryBox(QLineEdit):
    """The quick entry's line: Enter keeps an Update, Shift+Enter a note (701); ``entered`` says which."""

    entered = Signal(str, bool)
    #: Esc with nothing typed, before it goes back: True when it did something (the block's form closed, release 5.175).
    on_escape: Callable[[], bool] | None = None

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        if e.key() == Qt.Key.Key_Escape and not self.text() and self.on_escape is not None and self.on_escape():
            e.accept()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()
            self.entered.emit(self.text(), bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        if e.key() == Qt.Key.Key_Escape and self.text():  # Esc clears what's typed first, then goes back
            e.accept()
            self.clear()
            return
        super().keyPressEvent(e)


class StateButton(DropButton):
    """The quick entry bar's state dropdown: the state's circle, its name and the icons' chevron (no typed arrow)."""

    def __init__(self, objectName: str = "") -> None:  # noqa: N803 - Qt's keyword
        super().__init__()
        self.setObjectName(objectName)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        hint = super().sizeHint()
        return QSize(hint.width() + (self.iconSize().width() + 6 if not self.icon().isNull() else 0), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        from docrepo.ui.icons import tinted

        p = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        words, option.text, option.icon = option.text, "", QIcon()
        p.drawControl(QStyle.ControlElement.CE_PushButton, option)
        room = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        left = room.left()
        if not self.icon().isNull():
            size = self.iconSize()
            p.drawPixmap(left, (self.height() - size.height()) // 2, self.icon().pixmap(size))
            left += size.width() + 6
        wide = self.fontMetrics().horizontalAdvance(words)
        self.style().drawItemText(p, QRect(left, room.top(), wide + 2, room.height()),
                                  int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), option.palette, self.isEnabled(), words,
                                  self.foregroundRole())
        p.drawPixmap(left + wide + 6, (self.height() - 14) // 2, tinted(self.arrow, tokens.colour("text2"), 14, max(1.0, self.devicePixelRatioF())))


class StatusBlock(QFrame):
    """The status block: the page's one tinted block (``statusCard``), on the task page and in the work window alike
    (decision 1014). ``link`` carries every address it's asked to follow: a link in its words, its whose or its History,
    and its commands. ``log_toggled`` says the owner opened or folded its History, for its host to keep for the task.

    With ``entry`` (the work window's) it has the quick entry bar under it: ``entered`` (the line, and whether it's a note),
    ``state_clicked`` and ``later_clicked`` (where to show their menus), ``add_clicked``, and ``more_toggled`` as More
    opens it into Log progress's form or closes it."""

    link = Signal(str)
    log_toggled = Signal(bool)
    entered = Signal(str, bool)
    state_clicked = Signal(QPoint)
    later_clicked = Signal(QPoint)
    add_clicked = Signal()
    #: More (release 5.175, decision 764): the block opened into Log progress's form, or closed again.
    more_toggled = Signal(bool)

    def __init__(self, css: str, entry: bool = False) -> None:
        super().__init__(objectName="statusCard")
        self.entry = entry
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 12)  # the plan's 16 and 12 at the sides held the narrowest pane open by 3 px
        lay.setSpacing(0)
        self._build_row(lay)
        self.body = fit_view(css, (0, 4, 0, 0))
        self.body.anchorClicked.connect(lambda url: self.link.emit(url.toString()))
        self.log = fit_view(css, (0, 8, 0, 0))
        self.log.anchorClicked.connect(lambda url: self.link.emit(url.toString()))
        self.log.hide()
        self.log_open = False
        self._log_html = ""
        self._work: Callable[[], str] | None = None  # a project's In its work, read once per drawing (release 5.222)
        self.actions = CardActions()
        self.actions.link.connect(self.link)
        self.actions.hide()
        lay.addWidget(self.body)
        lay.addWidget(self.log)
        lay.addWidget(self.actions, 0, Qt.AlignmentFlag.AlignRight)
        self.more_open = False
        if entry:
            self._build_entry(lay)

    def _build_row(self, lay: QVBoxLayout) -> None:
        """Its top line: whose (the work window's, for another task), its name, when, the waiting mark, then the fold."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.whose = QLabel(objectName="wsWhose")
        self.whose.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
        self.whose.setTextFormat(Qt.TextFormat.RichText)
        self.whose.linkActivated.connect(self.link)
        self.whose.hide()
        self.name = QLabel("Latest update", objectName="statusName")
        self.name.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
        self.when = QLabel("", objectName="statusWhen")
        self.when.setFont(tokens.ui_font(tokens.CAPTION))
        # The waiting mark while the task waits (release 5.139, decision 580; "asked Mon" in release 5.125): one label in both
        # places since release 5.229, in the third grey, the caution colour from the follow-up day.
        self.wait = WaitMark()
        self.wait.setFont(tokens.ui_font(tokens.CAPTION))
        self.wait.hide()
        self.fold = FoldButton()
        self.fold.setIcon(icon("chevron-right"))
        self.fold.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.fold.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the chevron after the words
        self.fold.setFont(tokens.ui_font(tokens.CAPTION))
        self.fold.setAutoRaise(True)
        self.fold.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fold.clicked.connect(lambda: self.set_log_open(not self.log_open, emit=True))
        for w in (self.whose, self.name, self.when, self.wait):
            row.addWidget(w)
        row.addStretch()
        row.addWidget(self.fold)
        lay.addLayout(row)

    def _build_entry(self, lay: QVBoxLayout) -> None:
        """The quick entry bar (678): the line, the state's dropdown, Later… or Add to Today (702), and More's form (764)."""
        self.entry_row = QWidget(objectName="wsEntryRow")
        el = QHBoxLayout(self.entry_row)
        el.setContentsMargins(0, 8, 4, 0)
        el.setSpacing(6)
        self.box = EntryBox(objectName="wsEntry")
        self.box.setMinimumWidth(140)
        self.box.setAccessibleName("Quick entry: Enter keeps an update, Shift+Enter a note")
        self.box.setToolTip("Enter keeps an update, Shift+Enter a note; More (Alt+Down) for State, Waiting on and Today")
        self.box.entered.connect(self.entered)
        self.box.addAction(icon("update"), QLineEdit.ActionPosition.LeadingPosition)
        # More (release 5.175, decision 764): the block grows to show Log progress's form under the line. The arrow is in
        # the line, at its end, so it takes no room from the line.
        self.more_action = self.box.addAction(icon("chevron-right"), QLineEdit.ActionPosition.TrailingPosition)
        self.more_action.setToolTip(MORE_TIP)
        self.more_action.setText("More: State, Waiting on and Today")
        self.more_action.triggered.connect(lambda: self.set_more(not self.more_open))
        QShortcut(QKeySequence("Alt+Down"), self.box, lambda: self.set_more(not self.more_open),
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.box.on_escape = lambda: self.more_open and (self.set_more(False) or True)
        self.hint = ElidedLabel(HINT, objectName="hint")  # it gives way first when the block is narrow, ending in "…" (5.175)
        self.hint.setToolTip("Enter keeps an update: its words become the latest update. Shift+Enter keeps a note under today's day.")
        self.state_button = StateButton(objectName="wsState")
        self.state_button.setToolTip("Change the state")
        self.state_button.clicked.connect(lambda: self.state_clicked.emit(self.state_button.mapToGlobal(self.state_button.rect().bottomLeft())))
        self.later_button = QPushButton("Later…", objectName="wsLater")
        self.later_button.setIcon(icon("reminders"))
        self.later_button.setToolTip("Off Today until a day you pick: Tomorrow, 3 days, 1 week, 2 weeks, 1 month or Other…")
        self.later_button.clicked.connect(lambda: self.later_clicked.emit(self.later_button.mapToGlobal(self.later_button.rect().bottomLeft())))
        self.add_button = QPushButton("Add to Today", objectName="wsAdd")
        self.add_button.setIcon(icon("sun"))
        self.add_button.setToolTip("Put it on Today (D)")
        self.add_button.clicked.connect(self.add_clicked)
        el.addWidget(self.box, 1)
        el.addWidget(self.hint)
        for w in (self.state_button, self.later_button, self.add_button):
            el.addWidget(w)
        lay.addWidget(self.entry_row)
        self.form_box = QWidget(objectName="wsForm")  # Log progress's form, placed here by the work window (place_form)
        self.form_grid = QGridLayout(self.form_box)
        self.form_grid.setContentsMargins(0, 8, 4, 0)
        self.form_grid.setHorizontalSpacing(12)
        self.form_grid.setVerticalSpacing(8)
        self.form_grid.setColumnStretch(1, 1)
        self.form_box.hide()
        lay.addWidget(self.form_box)
        self._buttons_shown = (False, False)

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        """A narrow block gives the quick entry's line the hint's room (release 5.175): the hint goes, its words in the
        line's tooltip."""
        super().resizeEvent(e)
        if self.entry:
            self.hint.setVisible(self.width() >= HINT_ROOM)

    # ---- what it shows ----
    def show_facts(self, f: StatusFacts) -> None:
        """Draw ``f``: its words, its commands, its History (open or folded as ``f`` says), and the quick entry bar's state."""
        self.whose.setText(f.whose)
        self.whose.setVisible(bool(f.whose))
        self.name.setText(f.name)
        self.when.setText(f"· {f.when}" if f.when else "")
        self.when.setToolTip(f.when_tip)
        self.wait.setText(f"· {f.wait}" if f.wait else "")
        self.wait.setToolTip(plain_tip(f.wait_tip))
        set_late(self.wait, f.late)  # from the follow-up day, in the caution colour
        self.wait.setVisible(bool(f.wait))
        self.body.setHtml(f.body)
        self.actions.set_actions(f.actions)
        # The History behind the fold, always there with its words while there's a History (decision 1014: the task page's rule).
        self._log_html = f.log or ("" if f.work else NO_CHANGES)
        self._work = f.work
        self.log.setHtml(self._log_html)
        self.fold.setText((f.changes or HISTORY) if f.history else "")
        self.fold.setVisible(f.history)
        self.set_log_open(f.history and f.log_open)
        self.setProperty("empty", not f.when)
        self.style().unpolish(self)
        self.style().polish(self)
        if self.entry:
            self._show_entry(f)

    def _show_entry(self, f: StatusFacts) -> None:
        self.entry_row.setVisible(f.entry)
        if not f.entry:
            self.set_more(False)
            return
        self.box.setPlaceholderText(f"Type an update, or a note, for {f.title}")
        name, colour = STATE_ICONS.get(f.state, STATE_ICONS["Not started"])
        self.state_button.setIcon(icon(name, tokens.colour(colour)))
        self.state_button.setText(f.state)
        self._buttons_shown = (f.later, f.add)
        self.later_button.setVisible(f.later and not self.more_open)
        self.add_button.setVisible(f.add and not self.more_open)
        self.state_button.setVisible(not self.more_open)

    def set_log_open(self, on: bool, emit: bool = False) -> None:
        """Open or fold the History; ``emit`` (the owner's click) says so through ``log_toggled``. A project's In its work is
        read the first time it opens after each drawing (decision 987)."""
        self.log_open = on
        if on and self._work is not None:
            work, self._work = self._work, None
            self.log.setHtml(self._log_html + work())
        self.log.setVisible(on)
        self.fold.setIcon(icon("chevron-down" if on else "chevron-right"))
        if emit:
            self.log_toggled.emit(on)

    # ---- the quick entry bar's More (release 5.175, decision 764) ----
    def place_form(self, form) -> None:
        """Put Log progress's form (``ui.progress_form.ProgressForm``, its line this block's box) under the entry row."""
        form.place(self.form_grid, 0)

    def set_more(self, on: bool) -> None:
        """Open the block into the form, or close it (decision 764). Open, the form has State and Today, so the block's own
        State button and Later… or Add to Today step aside; Enter then logs it all at once."""
        if not self.entry or on == self.more_open:
            return
        self.more_open = on
        self.more_action.setIcon(icon("chevron-down" if on else "chevron-right"))
        self.more_action.setToolTip(LESS_TIP if on else MORE_TIP)
        self.form_box.setVisible(on)
        self.hint.setText(MORE_HINT if on else HINT)
        self.state_button.setVisible(not on)
        later, add = self._buttons_shown
        self.later_button.setVisible(later and not on)
        self.add_button.setVisible(add and not on)
        self.box.setFocus()
        self.more_toggled.emit(on)

    # ---- for its host and the tests ----
    def views(self) -> list[FitPageView]:
        """Its HTML parts, its words and its History, for a host that hangs a link's menu or a drag on them; their links
        come out through ``link``."""
        return [self.body, self.log]

    def text(self) -> str:
        """What it shows, as words: its name and when, its words, its commands, and its History while it's open."""
        parts = [self.name.text(), self.when.text(), self.body.toPlainText(), self.actions.text()]
        if self.log_open:
            parts.append(self.log.toPlainText())
        return "\n".join(x for x in parts if x)
