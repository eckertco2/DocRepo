"""The type switch (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, release E, decision 1301): what a
capture is, Note, New task or Update, as one segmented switch at the start of the capture window's top line, worked by keys.

It's one tab stop. **Left and Right** choose the type before or after, alone, without wrapping; **Enter** goes on to the
task box (Tab does too, by the window's tab order); **a key that types a character** (Shift allowed; no Ctrl, Alt or Win,
nor Space) goes on to the title or the text, so a quick note costs no extra keys; **Space** does nothing and **Esc** goes to
the window, which hides. A click on a segment chooses that type alone; Ctrl+click ticks it beside the others, as Alt and its
letter do, since types still combine. Every type ticked is lit.

The three segments are today's tick boxes, kept as ``type_boxes`` so the capture window's ``set_type``, the key tips and the
tests keep their hold, each out of the tab order. The switch draws the track in ``sunken`` and each ticked segment in
``content`` with a 1 px shadow; focus is a 2 px ``accent`` ring around the chosen segment. One type chosen for another slides
its segment across (decision 1316, ``motion.TICK_MS``), off when Windows animates nothing and in the tests.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QWidget

from docrepo.ui import motion, tokens

#: The types in the switch's order: each one's key, its words and its Alt letter.
TYPES = (("note", "Note", "N"), ("new_task", "New task", "T"), ("update", "Update", "U"))
ORDER = tuple(k for k, _w, _l in TYPES)
#: A segment's words' room either side.
SEGMENT_PAD = 12


def types_key(event: QKeyEvent) -> bool:
    """Whether a key types a character that the switch sends on: words, not a command. Shift is allowed; Ctrl, Alt and Win
    aren't, except Ctrl and Alt held together, which is AltGr on Windows, typing a character of its own. Space isn't."""
    text = event.text()
    if not text or not text.isprintable() or text.isspace():
        return False
    mods = event.modifiers()
    ctrl, alt = bool(mods & Qt.KeyboardModifier.ControlModifier), bool(mods & Qt.KeyboardModifier.AltModifier)
    if mods & Qt.KeyboardModifier.MetaModifier:
        return False
    return not (ctrl or alt) or (ctrl and alt)


class _Segment(QCheckBox):
    """One type's segment: its words centred, semibold and in ``text`` when ticked, ``text2`` otherwise. The switch draws
    the ground under it."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.setObjectName("typeSegment")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.plain = tokens.ui_font(tokens.BODY)
        self.bold = tokens.ui_font(tokens.BODY, semibold=True)
        self.mods = Qt.KeyboardModifier.NoModifier  # the last click's keys held: Ctrl ticks beside the others

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.mods = event.modifiers()
        super().mouseReleaseEvent(event)
        self.mods = Qt.KeyboardModifier.NoModifier

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        # As wide as its words in semibold, so ticking it never moves its neighbours.
        return QSize(QFontMetrics(self.bold).horizontalAdvance(self.text()) + 2 * SEGMENT_PAD, tokens.SIZE["switch_segment"])

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.sizeHint()

    def hitButton(self, pos) -> bool:  # noqa: N802 - the whole segment is the button
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        on = self.isChecked()
        p.setFont(self.bold if on else self.plain)
        colour = "disabled" if not self.isEnabled() else "text" if on or self.underMouse() else "text2"
        p.setPen(QColor(tokens.colour(colour)))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class TypeSwitch(QWidget):
    """The switch. ``chosen`` sends a type chosen alone (Left, Right, a click); ``ticked`` a type ticked or unticked beside
    the others (Ctrl+click); ``entered`` Enter, on to the task box; ``typed`` a key that types a character, as its event,
    for the window to send on to the title or the text. ``sync`` shows the window's types."""

    chosen = Signal(str)
    ticked = Signal(str, bool)
    entered = Signal()
    typed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("typeSwitch")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("What the capture is: Note, New task or Update")
        lay = QHBoxLayout(self)
        pad = tokens.SIZE["switch_pad"]
        lay.setContentsMargins(pad, pad, pad, pad)
        lay.setSpacing(2)
        self.type_boxes: dict[str, QCheckBox] = {}
        for key, words, letter in TYPES:
            box = _Segment(words)
            box.setToolTip(f"{words} · Alt+{letter}")
            box.clicked.connect(lambda _checked=False, k=key: self._clicked(k))
            self.type_boxes[key] = box
            lay.addWidget(box)
        # While a segment slides from one type to another: where it starts, where it ends, and how far it's gone.
        self._slide: tuple[QRectF, QRectF, float] | None = None

    # ---- what it shows ----
    def ticked_keys(self) -> list[str]:
        return [k for k in ORDER if self.type_boxes[k].isChecked()]

    def sync(self, types: set[str], enabled: bool = True) -> None:
        """Show the window's types: each ticked segment lit. One type chosen for another slides across."""
        before = self.ticked_keys()
        for key, box in self.type_boxes.items():
            box.blockSignals(True)
            box.setChecked(key in types)
            box.setEnabled(enabled)
            box.blockSignals(False)
        after = self.ticked_keys()
        self.setEnabled(enabled)
        if len(before) == 1 and len(after) == 1 and before != after and self.isVisible():
            start = QRectF(self.type_boxes[before[0]].geometry())
            end = QRectF(self.type_boxes[after[0]].geometry())
            motion.animate(self, "slide", 0.0, 1.0, motion.TICK_MS, lambda v: self._slid(start, end, v), self._slid_done)
        self.update()

    def _slid(self, start: QRectF, end: QRectF, v: float) -> None:
        self._slide = (start, end, v)
        self.update()

    def _slid_done(self) -> None:
        self._slide = None
        self.update()

    def _segments(self) -> list[QRectF]:
        """The grounds to draw: each ticked segment's, or the sliding one's on its way."""
        if self._slide is not None:
            start, end, v = self._slide
            return [QRectF(start.x() + (end.x() - start.x()) * v, end.y(), start.width() + (end.width() - start.width()) * v, end.height())]
        return [QRectF(self.type_boxes[k].geometry()) for k in self.ticked_keys()]

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tokens.colour("sunken")))
        p.drawRoundedRect(QRectF(self.rect()), tokens.RADIUS, tokens.RADIUS)
        grounds = self._segments()
        for g in grounds:
            p.setBrush(QColor(tokens.colour("stroke")))  # the 1 px shadow under it
            p.drawRoundedRect(g.translated(0, 1), tokens.RADIUS_S, tokens.RADIUS_S)
            p.setBrush(QColor(tokens.colour("content")))
            p.drawRoundedRect(g, tokens.RADIUS_S, tokens.RADIUS_S)
        if self.hasFocus() and grounds:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(tokens.colour("accent")), 2))
            p.drawRoundedRect(grounds[0].adjusted(-2, -2, 2, 2), tokens.RADIUS_S + 2, tokens.RADIUS_S + 2)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(event)
        self.update()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.update()

    # ---- the mouse ----
    def _clicked(self, key: str) -> None:
        """A click chooses its type alone; Ctrl+click ticks it beside the others, or unticks it. The switch takes the cursor."""
        box = self.type_boxes[key]
        if (box.mods | QGuiApplication.keyboardModifiers()) & Qt.KeyboardModifier.ControlModifier:
            self.ticked.emit(key, box.isChecked())
        else:
            box.blockSignals(True)
            box.setChecked(not box.isChecked())  # the click's own tick undone: the window's types say what's lit
            box.blockSignals(False)
            self.chosen.emit(key)
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    # ---- the keys ----
    def step(self, by: int) -> str | None:
        """The type Left (-1) or Right (1) chooses: the one before the first ticked, or after the last, alone, not wrapping.
        None when there's none to choose: the one type ticked is already at that end."""
        ticked = self.ticked_keys() or ["note"]
        base = ORDER.index(ticked[0] if by < 0 else ticked[-1])
        target = min(max(base + by, 0), len(ORDER) - 1)
        if target == base and len(ticked) == 1:
            return None
        return ORDER[target]

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        key, mods = event.key(), event.modifiers()
        commands = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and not mods & commands:
            to = self.step(-1 if key == Qt.Key.Key_Left else 1)
            if to is not None:
                self.chosen.emit(to)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not mods & commands:
            self.entered.emit()
            event.accept()
            return
        if key == Qt.Key.Key_Space:
            event.accept()  # nothing: Space neither types nor ticks here
            return
        if types_key(event):
            self.typed.emit(event)
            event.accept()
            return
        super().keyPressEvent(event)  # Esc and the rest go to the window
