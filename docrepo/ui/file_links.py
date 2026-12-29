"""Notes linked to files, in the editors (release 5.324; the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``,
decisions 1598, 1599 and 1602). What a link is and what it covers are ``docrepo.markup``'s and ``docrepo.file_notes``'s.

- ``FileLinker``: ``[[`` in the capture window's text and on a notes page opens the list of files (``file_notes.choices``),
  narrowed as it's typed. Its rows, look and keys are the ``#`` list's (``items_panel.RefPopup``): Up and Down move, Enter or
  Tab picks, Esc closes it and leaves the ``[[`` as typed; with nothing matching it's gone, and typing goes on. A pick puts
  in a link worded with the file's description, its words selected: what's typed next takes their place, in the link, until
  Right, End, Tab, Esc or Enter, or a click elsewhere, ends the naming.
- ``FileMarks``: a quiet line in the margin beside the lines a file covers, its tooltip naming the file. It's worked out a
  moment after the last key, from the text; where it's drawn follows the text in between (each end is a cursor).

A box has either only when its window gives it one (``RichEdit.file_links``, ``RichEdit.file_marks``).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QTextCharFormat, QTextCursor

from docrepo import file_notes, items, markup, usage_count
from docrepo.task_tile import listed
from docrepo.ui import text_links, tile_edit, tokens

#: The mark's width, and how long after the last key it's worked out again.
WIDTH, AFTER_MS = 2, 250
#: How close to the mark the pointer is for its tooltip.
NEAR = 6
_LIST_KEYS = (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Up, Qt.Key.Key_Down)
_COMMAND = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier


class FileLinker(QObject):
    """``[[`` in one box. ``choices`` gives the list's groups for what's typed; ``take`` a pick's target once it's picked (the
    capture window gives its file a key then), and ``clean`` the words a link gets, as the box can hold them."""

    def __init__(self, edit, choices: Callable[[str], Sequence[file_notes.Group]], take: Callable[[str], str] | None = None,
                 clean: Callable[[str], str] | None = None, make_popup: Callable[[], QObject] | None = None) -> None:
        super().__init__(edit)
        self.edit, self.choices = edit, choices
        self.take, self.clean, self._make = take, clean, make_popup
        self.popup = None
        self._rows: dict[str, file_notes.Choice] = {}
        self._at = -1  # where the brackets start, while the list is for them
        #: A cursor on each pair of brackets Esc closed the list on: they stay words for as long as they stand.
        self._shut: list[QTextCursor] = []
        #: The last key typed a character or was Backspace, and the text's revision it was typed in: only that opens the list.
        self._typed = False
        self._revision = edit.document().revision()
        #: The link being named after its pick: (where its words start, its format), or None.
        self._naming: tuple[int, QTextCharFormat] | None = None
        self._busy = False
        edit.cursorPositionChanged.connect(self.follow)

    # ---- the list ----
    def wanted(self) -> tuple[int, str] | None:
        """Where the brackets being typed after start, and what's typed after them; None when there are none, or Esc closed
        their list."""
        c = self.edit.textCursor()
        if c.hasSelection() or self.edit.isReadOnly() or not self.edit.files_here(c.block()):
            return None
        before = c.block().text()[:c.positionInBlock()]
        typed = file_notes.typing(before)
        if typed is None:
            return None
        at = c.block().position() + before.rfind(file_notes.OPENER)
        return None if any(s.position() == at for s in self._shut) else (at, typed)

    def _standing(self, c: QTextCursor) -> bool:
        """Whether the brackets Esc closed the list on are still there, ``c`` having followed them."""
        return c.document() is self.edit.document() and c.block().text()[c.positionInBlock():].startswith(file_notes.OPENER)

    def reset(self) -> None:
        """The box has another text: no naming, no list, and no brackets refused."""
        self._naming, self._shut, self._typed = None, [], False
        self._revision = self.edit.document().revision()
        self.hide()

    def showing(self) -> bool:
        return self.popup is not None and self.popup.isVisible()

    def hide(self) -> None:
        if self.popup is not None:
            self.popup.hide()

    def follow(self) -> None:
        """The caret moved, or something was typed: the list narrows or goes, and a naming ends once the caret has left the
        link. Only a character typed after the brackets, or Backspace, opens the list: a caret passing old ones doesn't."""
        if self._busy:
            return
        self._follow_naming()
        self._shut = [s for s in self._shut if self._standing(s)]
        revision = self.edit.document().revision()
        typed, self._revision = self._typed and revision != self._revision, revision
        if typed:
            self._typed = False  # used: a click after it opens nothing
        found = self.wanted() if self.edit.hasFocus() else None
        if found and not typed and not (self.showing() and found[0] == self._at):
            found = None
        groups = self.choices(found[1]) if found else []
        if not groups:
            self.hide()
            return
        self._at = found[0]
        rows: list = []
        self._rows = {}
        from docrepo.ui.task_list import Words

        for g in groups:
            rows.append(Words(g.title))
            for x in g.choices:
                self._rows[x.target] = x
                rows.append(items.Option(x.target, x.name, x.description))
        self._show(rows)

    def _show(self, rows: list) -> None:
        from docrepo.ui.items_panel import RefPopup

        host = self.edit.window()
        if self.popup is None or (not self.popup.isWindow() and self.popup.parentWidget() is not host):
            self.popup = self._make() if self._make is not None else RefPopup(host)
            self.popup.picked.connect(self.pick)
        rect = self.edit.cursorRect(self.edit.textCursor())
        view = self.edit.viewport()
        place = view.mapToGlobal if self.popup.isWindow() else lambda p: view.mapTo(host, p)
        self.popup.show_options(rows, place(rect.bottomLeft()) + QPoint(0, 3), place(rect.topLeft()).y() - 3)

    def pick(self, option) -> None:
        """A row taken: the brackets and what was typed after them become the link, its words selected (decision 1599)."""
        x = self._rows.get(option.value)
        self.hide()
        c = self.edit.textCursor()
        if x is None or not 0 <= self._at <= c.position():
            return
        target = self.take(x.target) if self.take is not None else x.target
        words = (self.clean(x.words) if self.clean is not None else x.words) or x.name
        if not markup.is_file(target):
            return
        self._busy = True
        try:
            start = self._at
            c.setPosition(start)
            before = c.charFormat() if not c.atBlockStart() else c.block().charFormat()
            c.setPosition(self.edit.textCursor().position(), QTextCursor.MoveMode.KeepAnchor)
            fmt = text_links.as_link(text_links.plain(before), target)
            c.beginEditBlock()
            c.insertText(words, fmt)
            c.endEditBlock()
            c.setPosition(start)
            c.setPosition(start + len(words), QTextCursor.MoveMode.KeepAnchor)
            self.edit.setTextCursor(c)
            self._naming, self._typed = (start, fmt), False
        finally:
            self._busy = False
        usage_count.step("notes.file_link")
        if self.edit.file_marks is not None:
            self.edit.file_marks.later()

    # ---- naming the link just put in ----
    def _follow_naming(self) -> None:
        """The naming ends once its link is gone (its words deleted, cut, undone or replaced), or the caret has left it."""
        if self._naming is None:
            return
        start, fmt = self._naming
        run = text_links.run_at(self.edit.document(), start)
        c = self.edit.textCursor()
        if run is None or run[0] != start or run[2] != text_links.target_of(fmt) \
                or c.selectionStart() < start or c.selectionEnd() > run[1]:
            self._naming = None

    def _end_naming(self) -> None:
        """The caret after the link, whose words are done: what's typed next isn't part of it."""
        start, _ = self._naming
        self._naming = None
        run = text_links.run_at(self.edit.document(), start)
        c = self.edit.textCursor()
        c.setPosition(run[1] if run is not None and run[0] == start else c.selectionEnd())
        self.edit.setTextCursor(c)
        self.edit.setCurrentCharFormat(text_links.plain(c.charFormat()))

    def _type(self, text: str) -> None:
        """A key typed while the link is named: in the link, in place of its words while they're selected."""
        c = self.edit.textCursor()
        self._busy = True
        try:
            c.insertText(text, self._naming[1])
            self.edit.setTextCursor(c)
        finally:
            self._busy = False
        self.edit.ensureCursorVisible()

    # ---- keys ----
    def claims(self, event) -> bool:
        """Whether a key is this one's before any shortcut: the open list's, and those that end a naming."""
        if event.modifiers() & (_COMMAND | Qt.KeyboardModifier.ShiftModifier):
            return False
        return event.key() in _LIST_KEYS if self.showing() else self._naming is not None and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Tab)

    def handle(self, event) -> bool:
        """The box's event, before anything else sees it: True when it's used here."""
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            self._follow_naming()  # before a key goes into a link: it may have gone with no caret to say so
        if event.type() == QEvent.Type.InputMethod:
            self._typed = bool(event.commitString())
            return False
        if event.type() == QEvent.Type.ShortcutOverride:
            if self.claims(event):
                event.accept()
                return True
            return False
        if event.type() != QEvent.Type.KeyPress:
            return False
        command = event.modifiers() & _COMMAND not in (Qt.KeyboardModifier.NoModifier, _COMMAND)  # AltGr is both, and types
        self._typed = not command and (event.key() == Qt.Key.Key_Backspace or bool(event.text()) and event.text().isprintable())
        if self.showing() and not event.modifiers() & (_COMMAND | Qt.KeyboardModifier.ShiftModifier):
            if event.key() == Qt.Key.Key_Escape:
                c = QTextCursor(self.edit.document())
                c.setPosition(self._at)
                self._shut.append(c)
            if self.popup.handle_key(event.key()):
                event.accept()
                return True
        if self._naming is None or event.modifiers() & _COMMAND:
            return False
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Tab, Qt.Key.Key_Right, Qt.Key.Key_End) \
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._end_naming()
            event.accept()
            return True
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._end_naming()  # and the line ends after the link
            return False
        if event.text() and event.text().isprintable():
            self._type(event.text())
            event.accept()
            return True
        return False


class FileMarks(QObject):
    """The margin's marks in one box (decision 1602). ``x`` is where the line is drawn, in the viewport."""

    def __init__(self, edit, x: float) -> None:
        super().__init__(edit)
        self.edit, self.x = edit, x
        #: Each mark: a cursor at its first line and at its last, the file's target it's for and its name, read
        #: here and not when it's painted: painting never reads docs.db.
        self.spans: list[tuple[QTextCursor, QTextCursor, str, str]] = []
        self._timer = QTimer(self, singleShot=True, interval=AFTER_MS, timeout=self.refresh)
        edit.document().contentsChanged.connect(self.later)

    def later(self) -> None:
        self._timer.start()

    def refresh(self) -> None:
        """The marks worked out again. A text no link to a file was ever put in is left at once: its formats say so."""
        doc = self.edit.document()
        had = bool(self.spans)
        self.spans = []
        if text_links.any_files(doc):
            rows, blocks = [], []
            b = doc.begin()
            while b.isValid():
                rows.append(self._row(b))
                blocks.append(b)
                b = b.next()
            for s in file_notes.cover(rows):
                facts = self._live(s.target)
                if facts is not None:
                    self.spans.append((QTextCursor(blocks[s.start]), QTextCursor(blocks[s.end - 1]), s.target, facts.name))
        if had or self.spans:
            self.edit.viewport().update()

    def _row(self, b) -> file_notes.Row:
        files = tuple(dict.fromkeys(t for _s, _e, t in text_links.file_runs(b)))
        level = b.blockFormat().headingLevel()
        if level:
            return file_notes.Row("heading", level, files)
        kind = self.edit.line_kind(b)
        if kind in ("caption", "lead"):
            return file_notes.Row("end")
        if tile_edit.is_tile(b):
            return file_notes.Row("item", tile_edit.depth_of(b), files if tile_edit.to_make(b) else ())
        lst = b.textList()
        if lst is not None:
            return file_notes.Row("item", max(0, lst.format().indent() - 1), files)
        return file_notes.Row("line" if kind != "text" or b.text().strip() else "blank", 0, files)

    def _live(self, target: str) -> file_notes.FileFacts | None:
        """The file a mark is for; None when it isn't there any more, whose mark isn't drawn."""
        f = self.edit.file_facts(target) if self.edit.file_facts is not None else None
        return f if f is not None and f.live else None

    def bars(self) -> list[tuple[float, float, str]]:
        """Each mark's top and bottom in the viewport, and its file's name; none for lines in a folded section."""
        out = []
        for first, last, _target, name in self.spans:
            a, z = first.block(), last.block()
            while a.isValid() and not a.isVisible() and a != z:
                a = a.next()
            while z.isValid() and not z.isVisible() and z != a:
                z = z.previous()
            if not a.isValid() or not a.isVisible() or a.blockNumber() > z.blockNumber():
                continue
            top = self.edit.cursorRect(QTextCursor(a)).top()
            end = QTextCursor(z)
            end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            out.append((float(top), float(self.edit.cursorRect(end).bottom()), name))
        return out

    def paint(self, area) -> None:
        if not self.spans:
            return
        p = QPainter(self.edit.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tokens.colour("stroke_strong")))
        for top, bottom, _ in self.bars():
            if bottom >= area.top() and top <= area.bottom():
                p.drawRoundedRect(QRectF(self.x, top + 1, WIDTH, max(4.0, bottom - top - 2)), tokens.RADIUS_HAIR, tokens.RADIUS_HAIR)
        p.end()

    def tip_at(self, pos: QPoint) -> str:
        """The mark's tooltip under ``pos``: the files its line's notes are about; "" away from it."""
        if not self.spans or not self.x - NEAR <= pos.x() <= self.x + WIDTH + NEAR:
            return ""
        names = list(dict.fromkeys(n for top, bottom, n in self.bars() if top <= pos.y() <= bottom))
        return f"Notes about {listed(names)}" if names else ""


def follow_page(notes, model: Callable[[], object]) -> None:
    """A notes page's list of files, its links' facts and its marks: ``model`` gives the browse tool's Model. A link opens
    through the page's ``open_link``."""
    from docrepo.ui.notes_edit import LEFT

    notes.file_facts = lambda target: file_notes.facts(model(), markup.document_of(target)) if markup.document_of(target) else None
    notes.file_marks = FileMarks(notes, LEFT - NEAR)
    notes.file_links = FileLinker(notes, lambda typed: file_notes.choices(model(), [notes.page_task] if notes.page_task else [], typed))
