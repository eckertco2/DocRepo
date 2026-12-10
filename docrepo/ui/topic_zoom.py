"""Zoom into a topic on a notes page, and the page's level keys (release 5.260, the design workspace's
``docs/mods/notes-tasks-plan.md``, release F: decisions 1094 and 1098; what counts as a level is ``docrepo.nesting``'s).

- **Alt+Shift+1 and 2** fold the page to that level: 1 its topics alone, 2 its topics open and their subtopics folded;
  **Alt+Shift+0** unfolds it all, as OneNote's keys do (``level_key``; the page's ``fold_to``).
- **Zoom:** **Ctrl+]** in a topic, or **Zoom in** on its heading's fold arrow (its right-click), shows only that topic's
  section, its heading and the lines it reaches; Ctrl+] again in a subtopic zooms into that. **Ctrl+[** or **Esc** comes
  back out a step, the caret where it was; the sticky line (``task_pane``) shows the way back. An open drawer closes with Esc
  first (release 5.259), and the heading list too while it's open. A line the zoom hides is hidden as a fold hides one: a
  drawer on it closes, and going to it (Jump to, the outline, a capture's line) zooms out as far as it takes.
- While zoomed, **Ctrl+A** selects the topic, and **Ctrl+Home** and **Ctrl+End** (with Shift, selecting) go to its start
  and end, so nothing hidden is selected or typed over.

The zoom is the page's view, never its text: nothing is saved, and the page put in again (``set_page``) starts unzoomed.
``Zoom`` is the box's one helper, as ``tile_drawer.Drawers`` is: the notes page makes it, asks it which lines it shows, and
hands it the keys it claims.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence, QTextCursor

from docrepo import nesting
from docrepo.ui.rich_edit import FOLDED

ALT_SHIFT = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
#: A digit's key, and the symbol a US keyboard gives it with Shift, as Qt may report either (offscreen, or a layout's own).
DIGITS = {Qt.Key.Key_0: 0, Qt.Key.Key_1: 1, Qt.Key.Key_2: 2, Qt.Key.Key_ParenRight: 0, Qt.Key.Key_Exclam: 1, Qt.Key.Key_At: 2}
#: Windows' virtual keys for the digits' row (VK_0 to VK_9) and for ] and [ (VK_OEM_6, VK_OEM_4): the key's place, whatever
#: the layout makes of it with Shift.
VK_0, VK_9, VK_IN, VK_OUT = 0x30, 0x39, 0xDD, 0xDB
IN, OUT = "in", "out"
#: The keys a zoom keeps to the topic (scoped, not new): the whole selection and the ends.
ENDS = ("Ctrl+A", "Ctrl+Home", "Ctrl+End", "Ctrl+Shift+Home", "Ctrl+Shift+End")
NO_TOPIC = "Ctrl+] zooms into the topic the caret is in: put it under a heading first."
ALREADY = "This is the topic you're zoomed into. Ctrl+[ or Esc comes back out."
HINT = "Ctrl+[ or Esc"


def _mods(event) -> Qt.KeyboardModifier:
    return event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier


def level_key(event) -> int | None:
    """The level Alt+Shift and a digit folds the page to (1094): 1, 2, or 0 for none folded; None for any other key. On
    Windows it's read from the key's place (its virtual key), as Shift makes a digit a symbol, and which one is the layout's."""
    if _mods(event) != ALT_SHIFT:
        return None
    vk = event.nativeVirtualKey()
    n = vk - VK_0 if VK_0 <= vk <= VK_9 else DIGITS.get(Qt.Key(event.key()))
    return n if n in nesting.FOLD_LEVELS else None


def zoom_key(event) -> str | None:
    """Ctrl+] (``IN``) or Ctrl+[ (``OUT``), by its key or its place; None for any other key."""
    if _mods(event) != Qt.KeyboardModifier.ControlModifier:
        return None
    key, vk = event.key(), event.nativeVirtualKey()
    if key == Qt.Key.Key_BracketRight or vk == VK_IN:
        return IN
    if key == Qt.Key.Key_BracketLeft or vk == VK_OUT:
        return OUT
    return None


def _combo(event) -> str:
    return QKeySequence(event.keyCombination()).toString()


class Zoom:
    """A notes page's zoom: the headings zoomed into, outermost first, each a cursor that follows the page's edits."""

    def __init__(self, edit) -> None:
        self.edit = edit
        self._steps: list[QTextCursor] = []

    # -- what it shows --
    @property
    def depth(self) -> int:
        return len(self._steps)

    def headings(self) -> list:
        """The headings zoomed into, outermost first (their blocks)."""
        return [self.edit.document().findBlock(c.position()) for c in self._steps]

    def heading(self):
        """The heading zoomed into, or None."""
        return self.edit.document().findBlock(self._steps[-1].position()) if self._steps else None

    def span(self) -> tuple[int, int] | None:
        """The lines shown, by number (the heading's and the last it reaches), or None when not zoomed. A step whose
        heading has gone, or is no longer a heading that counts, is dropped, with every step inside it."""
        if not self._steps:
            return None
        for i, c in enumerate(self._steps):
            b = self.edit.document().findBlock(c.position())
            if not b.isValid() or not self.edit.counted_level(b) or c.position() != b.position():
                del self._steps[i:]
                self.edit.zoom_changed.emit()
                break
        if not self._steps:
            return None
        h = self.heading()
        return h.blockNumber(), self.edit.section_end(h).blockNumber()

    def shows(self, block) -> bool:
        span = self.span()
        return span is None or span[0] <= block.blockNumber() <= span[1]

    # -- in and out --
    def zoom_in(self, heading=None) -> bool:
        """Zoom into ``heading``, or into the topic the caret is in (the nearest heading that counts, at or above it, deeper
        than the zoom it's in). Its fold opens; a caret outside it goes to the heading's end."""
        edit = self.edit
        h = heading if heading is not None else edit.heading_of(edit.textCursor().block())
        if h is None or not edit.counted_level(h):
            edit.message.emit(NO_TOPIC)
            return False
        current = self.heading()
        if current is not None and h == current:
            edit.message.emit(ALREADY)
            return False
        span = self.span()
        if span is not None and not span[0] < h.blockNumber() <= span[1]:  # a heading outside the zoom: from the page
            self._steps.clear()
        edit.zooming.emit(True)
        c = QTextCursor(h)
        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        self._steps.append(c)
        if h.userState() == FOLDED:
            h.setUserState(-1)
            edit.folds_changed.emit()
        caret = edit.textCursor()
        end = edit.section_end(h)
        if not h.position() <= caret.position() < end.position() + end.length():
            caret = QTextCursor(h)
            caret.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            edit.setTextCursor(caret)
        edit.refold()
        edit.zoom_changed.emit()
        return True

    def zoom_out(self, steps: int | None = 1) -> bool:
        """Back out ``steps`` steps (None: all the way), the caret where it is."""
        if not self._steps:
            return False
        self.edit.zooming.emit(False)
        del self._steps[len(self._steps) - min(len(self._steps), steps or len(self._steps)):]
        self.edit.refold()
        self.edit.zoom_changed.emit()
        return True

    def out_to(self, block) -> bool:
        """Back out as far as it takes for ``block`` to be shown: going to a line the zoom hides. Whether it zoomed out."""
        if self.shows(block):
            return False
        self.edit.zooming.emit(False)
        while self._steps and not self.shows(block):
            self._steps.pop()
        self.edit.zoom_changed.emit()
        return True

    def keep_caret(self) -> bool:
        """After an edit: a caret the zoom would hide (a new heading at its level ended the topic above it) zooms out until
        it's shown. Whether it did."""
        return self.out_to(self.edit.textCursor().block())

    def clear(self) -> None:
        """No zoom, the page put in again: nothing to draw yet."""
        if self._steps:
            self._steps.clear()
            self.edit.zoom_changed.emit()

    def path(self) -> list[str]:
        """The headings zoomed into, outermost first, as their words: the sticky line's way back."""
        return [" ".join(b.text().split()) or "(an empty heading)" for b in self.headings()]

    # -- keys --
    def claims(self, event) -> bool:
        """The level keys anywhere on the page; Ctrl+] and Ctrl+[; and while zoomed, Esc (unless the heading list is open)
        and the keys that would reach past the topic. Elsewhere keys are as they were."""
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if level_key(event) is not None or zoom_key(event) is not None:
            return True
        if not self._steps:
            return False
        combo = _combo(event)
        if combo == "Esc":
            return not self.edit.list_open()
        return combo in ENDS

    def key(self, event) -> None:
        level = level_key(event)
        if level is not None:
            self.edit.fold_to(level)
            return
        which = zoom_key(event)
        if which == IN:
            self.zoom_in()
            return
        if which == OUT or _combo(event) == "Esc":
            self.zoom_out()
            return
        self._end(_combo(event))

    def _end(self, combo: str) -> None:
        """Ctrl+A, Ctrl+Home and Ctrl+End in a zoom: the topic's, never the hidden page's."""
        span = self.span()
        if span is None:
            return
        doc = self.edit.document()
        first, last = doc.findBlockByNumber(span[0]), doc.findBlockByNumber(span[1])
        start, end = first.position(), last.position() + last.length() - 1
        c = self.edit.textCursor()
        if combo == "Ctrl+A":
            c.setPosition(start)
            c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        else:
            keep = QTextCursor.MoveMode.KeepAnchor if "Shift" in combo else QTextCursor.MoveMode.MoveAnchor
            c.setPosition(start if combo.endswith("Home") else end, keep)
        self.edit.setTextCursor(c)
