"""A row of chips to pick from, several at a time (release 5.330, the design workspace's
``docs/mods/email-notes-2026-12-29-plan.md``, decisions 1620 and 1621): Activity's What, and Processing in Activity and in the
Meetings view.

- **All comes first.** Nothing ticked is everything, so All shows ticked then.
- **A click** shows that one alone; **Ctrl+click** adds it or takes it away. A click on All, or on the only one ticked, shows
  everything again.
- **The keyboard:** the row is one Tab stop, and More, when there is one, another; Left, Right, Home and End move along it, Space or Enter is a click and Ctrl+Space
  or Ctrl+Enter is a Ctrl+click.
- **Narrow:** the chips wrap, onto ``LINES`` lines at most; those with no room go on a last chip's menu ("4 more"), which says
  what's ticked among them. None is cut or scrolled out of sight.

The view header (``view_options.ViewHeader.add_chip_row``) draws a row again with its view, and puts the keyboard back on the
chip it was on."""
from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QMenu, QToolButton, QWidget

from docrepo.ui.widgets import FlowLayout

ALL = "All"
#: A chip's key for All: no choice has it.
EVERYTHING = ""
HOW = "Ctrl+click adds it to what's shown, or takes it away"
#: The most lines a row takes, and the width under which it leaves its name off to make room for a chip.
LINES, NAMED = 3, 260
_CTRL = Qt.KeyboardModifier.ControlModifier


def picked_after(picked: Sequence[str], key: str, add: bool, order: Sequence[str]) -> list[str]:
    """What's ticked after a click on ``key`` (``add``: with Ctrl), in ``order``; nothing is everything."""
    if key == EVERYTHING:
        return []
    if not add:
        return [] if list(picked) == [key] else [key]
    now = {*picked} ^ {key}
    return [x for x in order if x in now]


class _Chip(QToolButton):
    """One chip of a row, which it tells what was done to it, and whether with Ctrl."""

    def __init__(self, row: PickChips, key: str, words: str) -> None:
        super().__init__(objectName="kindChip")
        self.row, self.key = row, key
        self.add = False  # whether Ctrl was held at the click that's being let go
        self.setText(words)
        self.setCheckable(True)
        self.setProperty("usage", "task.sort")  # its words hold a count, so it says which feature it is (``usage_watch``)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clicked.connect(self._clicked)

    def _clicked(self) -> None:
        self.row.pick(self.key, self.add)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.add = bool(event.modifiers() & _CTRL)
        super().mouseReleaseEvent(event)
        self.add = False

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        key = event.key()
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            if not event.isAutoRepeat():
                self.row.pick(self.key, bool(event.modifiers() & _CTRL))
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            event.accept()
            self.row.step(self.key, {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(key, 0), end=key == Qt.Key.Key_End)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() == Qt.Key.Key_Space:  # its press did it already
            event.accept()
            return
        super().keyReleaseEvent(event)


class PickChips(QWidget):
    """All, then a chip for each of ``choices`` ((key, words)), those in ``picked`` ticked. ``chosen`` sends the keys ticked,
    in the choices' order, none for everything; ``counts``, when given, is each choice's number after its words."""

    chosen = Signal(list)

    def __init__(self, name: str, choices: Sequence[tuple[str, str]], picked: Sequence[str], counts: dict[str, int] | None = None,
                 tips: dict[str, str] | None = None) -> None:
        super().__init__(objectName="pickChips")
        self.name = name
        self.words = dict(choices)
        self.order = [key for key, _words in choices]
        self.picked = [key for key in self.order if key in picked]
        self.setAccessibleName(name)
        lay = FlowLayout(self, spacing=4)
        self.label = QLabel(name, objectName="fieldLabel")
        self.label.setContentsMargins(0, 0, 4, 0)
        lay.addWidget(self.label)
        self.chips: dict[str, _Chip] = {}
        for key, words in [(EVERYTHING, ALL), *choices]:
            n = "" if counts is None or key == EVERYTHING else f" {counts.get(key, 0)}"
            chip = _Chip(self, key, f"{words}{n}")
            chip.setChecked(key in self.picked if key else not self.picked)
            chip.setAccessibleName(f"{name}: {words}{n}")
            chip.setToolTip("Everything" if key == EVERYTHING else ". ".join(
                x for x in ((tips or {}).get(key, ""), f"Only {words}", HOW) if x))
            self.chips[key] = chip
            lay.addWidget(chip)
        self.more = QToolButton(objectName="kindChip")
        self.more.setProperty("more", True)  # the chip with a menu, its chevron the style sheet's
        self.more.setProperty("usage", "task.sort")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.more.setCheckable(True)
        self.more.setMenu(QMenu(self.more))
        lay.addWidget(self.more)
        self.more.hide()
        self._fitted = -1
        self._stop(self.picked[0] if self.picked else EVERYTHING)

    def _stop(self, key: str) -> None:
        """Make one chip the row's Tab stop. A click never takes the keyboard from the list."""
        for k, chip in self.chips.items():
            chip.setFocusPolicy(Qt.FocusPolicy.TabFocus if k == key else Qt.FocusPolicy.NoFocus)

    # ---- the room ----
    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt's name
        """As tall as its chips at this width, folded onto More where they'd take more than ``LINES``. Asking changes nothing:
        a layout asks for widths the row never gets."""
        n, lead = self._holds(width)
        tall, gap = self.chips[EVERYTHING].sizeHint().height(), self.layout().spacing()
        chips = [chip.sizeHint().width() for chip in self.chips.values()]
        rows = self._lines(chips[:n] + ([self._more_width()] if n < len(chips) else []), width, lead)
        return rows * tall + (rows - 1) * gap

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._fit(self.width())
        super().resizeEvent(event)

    def folded(self) -> list[str]:
        """The choices on More's menu now."""
        return [k for k, chip in self.chips.items() if chip.isHidden()]

    def _lines(self, widths: list[int], width: int, lead: int) -> int:
        """How many lines chips this wide take, after the row's name (``lead`` wide)."""
        n, x, gap = 1, lead, self.layout().spacing()
        for w in widths:
            if x and x + w > width:
                n, x = n + 1, 0
            x += w + gap
        return n

    def _more_width(self) -> int:
        """More's widest: the longest choice's words, bold when ticked, and its chevron."""
        return max(chip.sizeHint().width() for chip in self.chips.values()) + 26

    def _holds(self, width: int) -> tuple[int, int]:
        """How many chips are shown at this width, and the room the row's name takes, 0 where it's left off."""
        lead = self.label.sizeHint().width() + self.layout().spacing() if width >= NAMED else 0
        wide = [chip.sizeHint().width() for chip in self.chips.values()]
        if self._lines(wide, width, lead) <= LINES:
            return len(wide), lead
        most = self._more_width()
        return next((i for i in range(len(wide) - 1, 0, -1) if self._lines([*wide[:i], most], width, lead) <= LINES), 1), lead

    def _fit(self, width: int) -> None:
        """Show the chips ``LINES`` lines hold, in order, and put the rest on More."""
        if width == self._fitted or width <= 0:
            return
        self._fitted = width
        n, lead = self._holds(width)
        self.label.setVisible(lead > 0)
        keys = list(self.chips)
        for i, k in enumerate(keys):
            self.chips[k].setVisible(i < n)
        self._say_more(keys[n:])
        self.more.setVisible(n < len(keys))
        self.layout().invalidate()

    def _say_more(self, hidden: list[str]) -> None:
        """More's words: the one ticked among its choices, or how many are; else how many it has. And its menu."""
        on = [k for k in hidden if k in self.picked]
        self.more.setText(self.chips[on[0]].text() if len(on) == 1 else f"{len(on)} of {len(hidden)} more" if on else f"{len(hidden)} more")
        self.more.setChecked(bool(on))
        if self.more.property("ticked") is not bool(on):  # its chevron white on the accent: a style sheet can't tell by the tick
            self.more.setProperty("ticked", bool(on))
            self.more.style().unpolish(self.more)
            self.more.style().polish(self.more)
        self.more.setAccessibleName(f"{self.name}: {self.more.text()}")
        menu = self.more.menu()
        menu.clear()
        for k in hidden:
            a = menu.addAction(self.chips[k].text())
            a.setCheckable(True)
            a.setChecked(k in on)
            # after the menu has closed, as the row may be drawn again; Ctrl as it was at the click
            a.triggered.connect(lambda _on=False, k=k: self._from_menu(k, bool(QGuiApplication.keyboardModifiers() & _CTRL)))

    def _from_menu(self, key: str, add: bool) -> None:
        QTimer.singleShot(0, self, lambda: self.pick(key, add))

    def pick(self, key: str, add: bool = False) -> None:
        """A click on a chip (``add``: a Ctrl+click)."""
        self.picked = picked_after(self.picked, key, add, self.order)
        for k, chip in self.chips.items():
            chip.setChecked(k in self.picked if k else not self.picked)
        self.chosen.emit(list(self.picked))

    def step(self, key: str, by: int, end: bool = False) -> None:
        """The keyboard along the row: ``by`` chips from ``key``, stopping at its ends; with 0, to its first, or its last."""
        keys = [k for k in self.chips if k not in self.folded()]
        if len(keys) < len(self.chips) and (end or keys.index(key) + by == len(keys)):  # past the last shown is More
            self.focus_chip(self.folded()[0])
            return
        at = min(max(keys.index(key) + by, 0), len(keys) - 1) if by else (len(keys) - 1 if end else 0)
        self.focus_chip(keys[at])

    def focus_chip(self, key: str) -> None:
        if key in self.folded():
            self.more.setFocus(Qt.FocusReason.OtherFocusReason)
        elif key in self.chips:
            self._stop(key)
            self.chips[key].setFocus(Qt.FocusReason.OtherFocusReason)

    def focused(self) -> str | None:
        """The chip with the keyboard, the first of More's when More has it; None when it isn't here."""
        at = self.window().focusWidget()  # the window's own, which needn't be the active one
        if at is self.more and self.folded():
            return self.folded()[0]
        return next((k for k, chip in self.chips.items() if chip is at), None)
