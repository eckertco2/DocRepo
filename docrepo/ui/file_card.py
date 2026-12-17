"""A file's card on hover (release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``, release B, decision
1326): what a file's row in the work window's Files or At hand can't say, beside it.

- ``FileCard`` is the task card (``task_preview.PreviewCard``, release 5.200) filled with a file's facts
  (``file_list.card_facts``) rather than a task's: its name, the owner's description under it, then Is, On, From, Opened
  and Older, each a line of the card's grid.
- ``FileCards`` is its controller, as ``task_preview.TaskPreview`` is the task card's: a row the pointer rests on arms it
  (``row``, called by ``RowTree`` as it calls a task card's; ``spot`` for At hand's rows, drawn in a page), and after
  Windows' hover time (``task_preview.windows_hover_ms``) the card shows beside the row; Space shows it at once for the
  row chosen (``show_now``). It goes on any key, press, wheel or drag in DocRepo, when its window stops being the active
  one or hides, and while a menu or a popup is open it doesn't arm, as the task card does.
- Settings' card switch (decision 945, "Show a card when the pointer rests on a task or a file") covers it.
- It takes no clicks (a planning call, as the task card takes none): Open, Copy link and Rename… are on the row's menu
  and keys.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QTreeWidgetItem, QWidget

from docrepo.file_list import CardFacts
from docrepo.ui import task_preview
from docrepo.ui.browse_cards import row_rect
from docrepo.ui.task_preview import HIDE_ON, Anchor, PreviewCard
from docrepo.ui.tree_view import KEY_ROLE


class FileCard(PreviewCard):
    """The task card's frame and grid, filled with a file's facts: its name, the owner's description, then a line per fact."""

    def __init__(self, owner: QWidget | None = None) -> None:
        super().__init__(owner)
        self.words = self._label("previewFact")
        self.layout().itemAt(0).layout().addWidget(self.words)  # under the name, where a project's card says Project
        self.words.hide()

    def fill_file(self, facts: CardFacts) -> None:
        """Its words for one file (decision 1326)."""
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        inner = self.inner_width()
        self.kind.hide()
        self.title.setText(facts.name)
        self._sized(self.title, inner)
        self.words.setText(facts.description)
        self.words.setVisible(bool(facts.description))
        if facts.description:
            self._sized(self.words, inner)
        names = [self._label("previewName", name, wrap=False) for name, _ in facts.lines]
        name_w = max((n.sizeHint().width() for n in names), default=0)
        words_w = inner - name_w - self.grid.horizontalSpacing()
        self.lines = []
        for i, ((name, text), label) in enumerate(zip(facts.lines, names)):
            words = self._label("previewFact", text)
            self.grid.addWidget(self._sized(label, name_w), i, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.grid.addWidget(self._sized(words, words_w), i, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.lines.append((name, text, ""))
        self.note.hide()


class FileCards(QObject):
    """A work window's file card (decision 1326): armed by a file's row, shown after the hover time beside it, taken away by
    its own rules and its window's. ``on`` is Settings' card switch; ``facts`` gives a row's facts by its key (None once
    it's gone); ``delay_ms`` is Windows' hover time."""

    def __init__(self, window: QWidget, on: Callable[[], bool], facts: Callable[[str], CardFacts | None],
                 delay_ms: Callable[[], int] = task_preview.windows_hover_ms) -> None:
        super().__init__(window)
        self.window = window
        self._on, self._facts, self._delay = on, facts, delay_ms
        self.card: FileCard | None = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._show)
        #: The row armed or shown (its ``file_list.FileRow`` key), what armed it, and where it goes.
        self.key: str | None = None
        self.source: QObject | None = None
        self._anchor: Anchor | None = None
        self._watching = False
        window.installEventFilter(self)

    def on(self) -> bool:
        """Settings' switch (decision 945)."""
        return bool(self._on())

    def _may_arm(self) -> bool:
        return self.on() and self.window.isActiveWindow() and QApplication.activePopupWidget() is None

    # ---- what arms it ----
    def row(self, tree, item: QTreeWidgetItem | None) -> None:
        """The file's row the pointer rests on in Files' table (None for none), as ``RowTree`` tells a task card."""
        if item is None or not self._may_arm():
            if self.source is tree:
                self.hide()
            return
        key = item.data(0, KEY_ROLE)
        if not (isinstance(key, tuple) and len(key) == 2 and key[0] == "file"):
            return
        self.show_for(lambda: row_rect(tree, item), key[1], tree)

    def spot(self, source: QWidget, anchor: Callable[[], QRect | None], key: str) -> None:
        """The pointer rests on a file's row drawn inside ``source`` (At hand's page)."""
        if not key or not self._may_arm():
            if self.source is source:
                self.hide()
            return
        self.show_for(anchor, key, source)

    def left(self, source: QObject) -> None:
        """The pointer left what ``source`` armed."""
        if self.source is source:
            self.hide()

    def show_for(self, anchor: Anchor, key: str, source: QObject | None = None) -> None:
        """Arm the card for ``key``, armed by ``source``: it shows beside ``anchor`` after the hover time. Armed for it already,
        it keeps its time."""
        if key == self.key and (self.timer.isActive() or self.showing()):
            self._anchor, self.source = anchor, source
            return
        self.hide()
        self.key, self._anchor, self.source = key, anchor, source
        self.timer.start(max(0, int(self._delay())))
        self._watch(True)

    def show_now(self, anchor: Anchor, key: str, source: QObject | None = None) -> bool:
        """Space on a row of Files (decision 1326): its card at once, with the switch on. Whether it showed."""
        if not self.on():
            return False
        self.hide()
        self.key, self._anchor, self.source = key, anchor, source
        self._show()
        self._watch(self.showing())
        return self.showing()

    def hide(self) -> None:
        """Nothing armed, and the card gone."""
        self.timer.stop()
        self.key, self._anchor, self.source = None, None, None
        if self.card is not None and self.card.isVisible():
            self.card.hide()
        self._watch(False)

    def showing(self) -> bool:
        return self.card is not None and self.card.isVisible()

    def _show(self) -> None:
        key = self.key
        if key is None:
            return
        facts = self._facts(key)
        try:
            anchor = self._anchor() if callable(self._anchor) else self._anchor
        except RuntimeError:  # the row it was for was drawn again
            anchor = None
        if facts is None or anchor is None:
            self.hide()
            return
        if self.card is None:
            self.card = FileCard(self.window)
        self.card.fill_file(facts)
        self.card.place(anchor)
        self.card.show()
        self.card.raise_()

    def _watch(self, on: bool) -> None:
        """While armed or shown, a press, a wheel or a key anywhere in DocRepo takes it away."""
        app = QApplication.instance()
        if app is None or on == self._watching:
            return
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._watching = on

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        kind = event.type()
        if watched is self.window and kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self.hide()
        elif self._watching and kind in HIDE_ON and not self._toggle(watched, event):
            self.hide()
        return False

    def _toggle(self, watched, event) -> bool:
        """Space on the table that showed the card: its own key, which takes the card away itself (``FilesPage.card_now``).
        Qt hands a key to the window before the table that has the keyboard, so it's spared there too while the table has
        it: else the window's turn would hide the card and the table's show it again."""
        if not (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            return False
        if watched is self.source:
            return True
        try:
            return isinstance(self.source, QWidget) and self.source.hasFocus()
        except RuntimeError:  # the table was drawn again
            return False
