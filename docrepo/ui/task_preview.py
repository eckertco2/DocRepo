"""A task's card on hover (release 5.200, the design workspace's ``docs/mods/today-work-preview-plan.md``, decisions 886
and 887, called its preview there): a card beside a task tile the pointer rests on, saying what the tile can't, from
``docrepo.preview``'s facts.

- ``PreviewCard`` (886): a frameless tool-tip window that never takes the keyboard or the mouse (it can't be activated or
  focused, and input passes through it), in the floating design of decision 862 (``look.floating``, so
  ``look.dress_window`` gives it Windows' round corners and edge as it shows), its colours and sizes the tokens' in both
  themes (lane D's rules in ``tokens.py``). The Today panel's follows its ``exclude_from_capture`` (decision 223); the
  browse window's doesn't, as the browse window isn't kept out of captures itself (release 5.218, decision 946).
- ``TaskPreview``: the one controller. ``show_for(anchor, task_id)`` arms it: after Windows' hover time
  (``windows_hover_ms``) the card shows beside ``anchor`` (a rectangle on the screen, or a function giving one when it
  shows), on the side asked for, or the one with room. ``hide()`` takes it away; so does any press, wheel or key anywhere
  in DocRepo while it's armed or shown.

Its clients: the Today side panel's rows (release 5.200, decision 887), each with a controller of its own, and since
release 5.218 (the design workspace's ``docs/mods/card-and-now-plan.md``, decisions 942 to 947) every task tile in the
browse window, through one controller there (``ui/browse_cards.py``): the lists' tile rows, Priorities' cards and the
workspace's chain cards. Settings' "Show a card when the pointer rests on a task or a file" (decision 945) turns them all off,
and the tooltips come back.
"""
from __future__ import annotations

import ctypes
import os
from collections.abc import Callable
from ctypes import wintypes
from datetime import date
from typing import TYPE_CHECKING, Optional, Union

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget

from docrepo import preview
from docrepo.ui import look, tokens
from docrepo.ui.style import style_sheet

if TYPE_CHECKING:
    from docrepo.model import Model

#: SetWindowDisplayAffinity's two values (decision 223): shown in captures, or kept out of them.
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0, 0x11
#: What takes the card away, anywhere in DocRepo, while it's armed or shown.
HIDE_ON = frozenset({QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.NonClientAreaMouseButtonPress,
                     QEvent.Type.Wheel, QEvent.Type.KeyPress, QEvent.Type.DragEnter})
#: Where the card goes: a rectangle on the screen, or a function giving one (or None, for nowhere) when it shows.
Anchor = Union[QRect, Callable[[], Optional[QRect]]]


def windows_hover_ms() -> int:
    """Windows' own hover time (SPI_GETMOUSEHOVERTIME), 400 ms unless it's been changed: the card's delay. Here since release
    5.218 (decision 943), from the Today panel's module, which imports it."""
    if os.name != "nt":
        return 400
    value = wintypes.UINT(400)
    return value.value if ctypes.windll.user32.SystemParametersInfoW(0x0066, 0, ctypes.byref(value), 0) else 400


def display_affinity(window: QWidget, exclude: bool) -> bool:
    """Decision 223's setting on a window of DocRepo's own: kept out of screen captures, screen shares and recordings, or
    not. Only on Windows' own platform (offscreen there's no window to ask about). Whether Windows took it."""
    if os.name != "nt" or QGuiApplication.platformName() != "windows":
        return False
    hwnd = ctypes.c_void_p(int(window.winId()))
    return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE))


class PreviewCard(QFrame):
    """The card: the task's whole title, then a line per fact (its name in grey, its words beside it), then the place's own
    words, if it has any ("On Today since Mon", "Added Mon"). A fixed width (``tokens.SIZE["preview_width"]``) and as tall
    as it needs. ``owner`` is the window it's beside (the Today panel, or the browse window since release 5.218): still a
    window of its own, it goes when that one does."""

    def __init__(self, owner: QWidget | None = None) -> None:
        super().__init__(owner, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        self.setObjectName("taskPreview")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        look.floating(self)  # Windows' round corners and edge as it shows (decision 862)
        self.setStyleSheet(style_sheet())
        self.ensurePolished()  # its edge from the style sheet, which its width holds
        lay = QVBoxLayout(self)
        self.pad = tokens.SPACE["l"]
        lay.setContentsMargins(self.pad, tokens.SPACE["m"] + tokens.SPACE["xs"], self.pad, self.pad)
        lay.setSpacing(tokens.SPACE["m"])
        lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)  # as tall as its words, no taller
        self.title = self._label("previewTitle")
        # A project's own card says so under its title, in the card's caption style (release 5.220, decision 974).
        self.kind = self._label("previewKind", "Project")
        head = QVBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(tokens.SPACE["xs"])
        head.addWidget(self.title)
        head.addWidget(self.kind)
        self.kind.hide()
        lay.addLayout(head)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(tokens.SPACE["l"])
        self.grid.setVerticalSpacing(tokens.SPACE["s"])
        lay.addLayout(self.grid)
        self.note = self._label("previewNote")
        lay.addWidget(self.note)
        #: The lines shown, as (name, words, tone), for the tests and the pictures.
        self.lines: list[tuple[str, str, str]] = []

    def inner_width(self) -> int:
        """The words' width: the card's, ``tokens.SIZE["preview_width"]``, less its edge and its padding."""
        return tokens.SIZE["preview_width"] - 2 * (self.pad + self.frameWidth())

    def _label(self, name: str, text: str = "", wrap: bool = True, tone: str = "") -> QLabel:
        """A label of the card's, polished by the card's style sheet as it's made, so it's measured in the font it's drawn in."""
        label = QLabel(text, self, objectName=name)
        label.setProperty("tone", tone)  # before it's polished, so the style sheet's tone rule is the one it takes
        label.setWordWrap(wrap)
        label.setTextFormat(Qt.TextFormat.PlainText)  # a title or an update is the owner's words, never markup
        label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        label.ensurePolished()
        return label

    @staticmethod
    def _sized(label: QLabel, width: int) -> QLabel:
        """A label ``width`` wide, as tall as its words wrapped at that width: measured here, so the card's height never
        depends on how a layout shares out a wrapping label's room."""
        label.setFixedWidth(width)
        label.setFixedHeight(label.heightForWidth(width) if label.wordWrap() else label.sizeHint().height())
        return label

    def fill(self, p: preview.Preview, today: date, note: str = "") -> None:
        """Its words for one task (level A, decision 885), and the place's own under them."""
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        inner = self.inner_width()
        self.title.setText(p.title)
        self._sized(self.title, inner)
        self.kind.setVisible(p.is_project)
        if p.is_project:
            self._sized(self.kind, inner)
        facts = p.rows(today)
        names = [self._label("previewName", f.name, wrap=False) for f in facts]
        name_w = max((n.sizeHint().width() for n in names), default=0)
        words_w = inner - name_w - self.grid.horizontalSpacing()
        self.lines = []
        for i, (fact, name) in enumerate(zip(facts, names)):
            words = self._label("previewFact", fact.text, tone=fact.tone)
            self.grid.addWidget(self._sized(name, name_w), i, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.grid.addWidget(self._sized(words, words_w), i, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.lines.append((fact.name, fact.text, fact.tone))
        self.note.setText(note)
        self.note.setVisible(bool(note))
        if note:
            self._sized(self.note, inner)

    def place(self, anchor: QRect, side: str | None = None) -> None:
        """Beside ``anchor`` (on the screen), level with its top, ``preview_gap`` px off it: on ``side`` ("left" or "right")
        when there's room there, else the other side, else kept inside the screen. None takes the right when it fits."""
        self.layout().activate()
        self.adjustSize()
        w, h = self.width(), self.height()
        gap = tokens.SIZE["preview_gap"]
        spots = {"left": anchor.left() - gap - w, "right": anchor.right() + 1 + gap}
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        if screen is None:
            self.move(spots["left" if side == "left" else "right"], anchor.top())
            return
        area = screen.availableGeometry()

        def fits(x: int) -> bool:
            return area.left() <= x and x + w <= area.right() + 1

        first = side if side in spots else ("right" if fits(spots["right"]) else "left")
        other = "left" if first == "right" else "right"
        x = spots[first] if fits(spots[first]) else spots[other] if fits(spots[other]) else max(area.left(), min(spots[first], area.right() + 1 - w))
        y = max(area.top(), min(anchor.top(), area.bottom() + 1 - h))
        self.move(x, y)


class TaskPreview(QObject):
    """The one controller (decision 886): ``show_for`` arms it, the card shows after the hover time, and ``hide`` (or any
    press, wheel or key) takes it away. ``model`` and ``today`` are read when it shows; ``delay_ms`` is Windows' hover time
    (``windows_hover_ms``); ``excluded`` is decision 223's setting. Its parent, a window, owns the card: the Today panel's,
    or the browse window's (release 5.218)."""

    def __init__(self, model: Callable[[], Model], today: Callable[[], date], delay_ms: Callable[[], int],
                 excluded: Callable[[], bool] = lambda: False, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._model, self._today, self._delay, self._excluded = model, today, delay_ms, excluded
        self.card: PreviewCard | None = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._show)
        #: The task armed or shown, or None.
        self.task_id: str | None = None
        self._anchor: Anchor | None = None
        self._side: str | None = None
        self._note = ""
        self._watching = False

    def show_for(self, anchor: Anchor, task_id: str, side: str | None = None, note: str = "") -> None:
        """Arm the card for ``task_id``: it shows beside ``anchor`` after the hover time. Armed for that task already, it
        keeps its time and takes the new place; shown for it, it moves there at once; for another task, it starts again."""
        if task_id == self.task_id and (self.timer.isActive() or self.showing()):
            self._anchor, self._side, self._note = anchor, side, note
            if self.showing():
                self._show()
            return
        self.hide()
        self.task_id, self._anchor, self._side, self._note = task_id, anchor, side, note
        self.timer.start(max(0, int(self._delay())))
        self._watch(True)

    def hide(self) -> None:
        """Nothing armed, and the card gone."""
        self.timer.stop()
        self.task_id, self._anchor = None, None
        if self.card is not None and self.card.isVisible():
            self.card.hide()
        self._watch(False)

    def showing(self) -> bool:
        return self.card is not None and self.card.isVisible()

    def _make_card(self) -> PreviewCard:
        if self.card is None:
            owner = self.parent()
            self.card = PreviewCard(owner if isinstance(owner, QWidget) else None)
        return self.card

    def _show(self) -> None:
        """The hover time is up: the card, for the task armed, where its anchor is now."""
        task_id = self.task_id
        if task_id is None:
            return
        m = self._model()
        t = m.tasks.get(task_id)
        try:
            anchor = self._anchor() if callable(self._anchor) else self._anchor
        except RuntimeError:  # the row it was for was drawn again
            anchor = None
        if t is None or t.discarded or anchor is None:
            self.hide()
            return
        today = self._today()
        card = self._make_card()
        card.fill(preview.facts(m, task_id, today), today, self._note)
        card.place(anchor, self._side)
        card.winId()  # its window made, so it's kept out of captures before it's ever shown (decision 223)
        display_affinity(card, self._excluded())
        card.show()
        card.raise_()

    def _watch(self, on: bool) -> None:
        """While armed or shown, a press, a wheel or a key anywhere in DocRepo takes it away (decision 886)."""
        app = QApplication.instance()
        if app is None or on == self._watching:
            return
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._watching = on

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() in HIDE_ON:
            self.hide()
        return False
