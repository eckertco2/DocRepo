"""The picture beside the files (release 5.330, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``, decision
1622): on the work window's Files page, a panel at the table's right that shows the file picked when it's a picture.

- **The picture** is fitted to the panel with its proportions kept, never larger than its own size, its name and its size in
  pixels under it. For any other file it says only pictures are previewed; no other type is read.
- **Shown or not:** the Preview button at the page's top, or V on the table. Its divider drags it wider. Both are kept for every
  work window (``STATE_KEY``). The table keeps ``TABLE_LEAST``: where there isn't room for both, the panel folds away, and
  comes back with the room.
- **The keyboard:** Up and Down on the table show each file as it's reached; with the panel itself picked (a click on it, or
  Tab), Up and Down go from picture to picture, past any other file. Enter there opens the file, and Esc goes back to the table.

``attach`` adds it to a page: the work window's, and not Find files', which has a preview of its own. A picture is read off the
window's thread and never held for (``picture_read``)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QSplitter, QTreeWidgetItem, QVBoxLayout, QWidget

from docrepo import db, usage_count
from docrepo.ui import picture_read, tokens
from docrepo.ui.icons import icon
from docrepo.ui.look import paint_focus_ring
from docrepo.ui.widgets import ElidedLabel

if TYPE_CHECKING:
    from docrepo.file_list import FileRow
    from docrepo.ui.work_files import FilesPage

log = logging.getLogger(__name__)
#: App state: whether the panel is on, and its width, for every work window.
STATE_KEY = "work_files_picture"
#: The width it starts at, the least it's dragged to, and the least the table keeps beside it.
WIDTH, LEAST, TABLE_LEAST = 340, 200, 420
KEY = "V"
#: The room between the picture and its name, and above the words shown in its place.
GAP, TOP = 6, 24
NOTHING = "Pick a picture to see it here."
ONLY_PICTURES = "Only pictures are previewed."
READING = "Reading…"
GONE = "It isn't there any more."
TIP = "Preview: shows the file picked beside the list when it's a picture"
NO_ROOM = "The window's too narrow for the picture beside the files. It comes back when there's room."


def read_state(conn) -> tuple[bool, int]:
    """Whether the panel is on, and its width, as last left in any work window: off, at ``WIDTH``, until then."""
    try:
        kept = json.loads(db.get_state(conn, STATE_KEY) or "{}")
        width = kept.get("width", WIDTH)
        return kept.get("on") is True, width if isinstance(width, int) and LEAST <= width <= 4000 else WIDTH
    except (ValueError, AttributeError):
        return False, WIDTH


class _View(QWidget):
    """Where the picture is drawn, or a line of words in its place."""

    def __init__(self, panel: PicturePanel) -> None:
        super().__init__(objectName="pictureView")
        self.panel = panel
        self.image: QImage | None = None
        self.own = (0, 0)
        self.words = ""
        self._words_at = TOP
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Preview")
        self.name = ElidedLabel(objectName="pictureName")
        self.facts = QLabel(objectName="fieldLabel")
        for label in (self.name, self.facts):
            label.setParent(self)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(WIDTH, 240)

    def room(self) -> tuple[int, int]:
        """The room for a picture, in the screen's own pixels: the view's, less its name and size under it."""
        scale = self.devicePixelRatioF()
        return max(1, int(self.width() * scale)), max(1, int((self.height() - self._captions()) * scale))

    def _captions(self) -> int:
        return 2 * GAP + self.name.sizeHint().height() + self.facts.fontMetrics().height()

    def place_captions(self) -> None:
        """The name and the size straight under the picture; with words in its place, above them."""
        y = self.place().bottom() + 1 + GAP if self.image is not None else TOP
        for label in (self.name, self.facts):  # each as wide as its words, in the middle
            h, wide = label.sizeHint().height(), min(self.width(), label.fontMetrics().horizontalAdvance(label.text()) + 2)
            label.setGeometry((self.width() - wide) // 2, y, wide, h)
            y += h
        self._words_at = y + GAP if self.name.text() else TOP
        self.update()

    def show_image(self, image: QImage, own: tuple[int, int]) -> None:
        self.image, self.own, self.words = image, own, ""
        self.place_captions()

    def say(self, words: str) -> None:
        self.image, self.own, self.words = None, (0, 0), words
        self.setAccessibleDescription(words)
        self.place_captions()

    def place(self) -> QRect:
        """Where the picture is drawn: at the top, in the middle, fitted, never past its own size."""
        scale = self.devicePixelRatioF()
        w, h = picture_read.fitted(self.own, self.room())
        w, h = max(1, round(w / scale)), max(1, round(h / scale))
        return QRect((self.width() - w) // 2, 0, w, h)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        if self.image is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(self.place(), self.image)
        elif self.words:
            p.setPen(QColor(tokens.colour("text2")))
            p.drawText(self.rect().adjusted(8, self._words_at, -8, 0), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
                       | int(Qt.TextFlag.TextWordWrap), self.words)
        if self.hasFocus():
            paint_focus_ring(p, self.rect())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.place_captions()
        self.panel.resized()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        key, plain = event.key(), event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
        if plain and self.panel.key(key):
            event.accept()
            return
        super().keyPressEvent(event)


class PicturePanel(QWidget):
    """The panel, for its ``page``: the picture, its name and its size in pixels."""

    def __init__(self, page: FilesPage, reads: picture_read.PictureReads | None = None) -> None:
        super().__init__(objectName="picturePanel")
        self.page = page
        self.on, self.wide = read_state(page.conn)
        self._shown: tuple[str, ...] | None = None  # the file shown: its row's key and its paths
        self._paths: list[Path] = []
        self._stamp: picture_read.Stamp = ()  # the file as it was when it was read
        self._refused: tuple[int, int] | None = None  # the room a larger read was tried for, and didn't come
        self._window: QWidget | None = None
        self._row: FileRow | None = None
        self.view = _View(self)
        self.name, self.facts = self.view.name, self.view.facts
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 4, 4, 8)
        lay.addWidget(self.view, 1)
        self.reads = reads or picture_read.PictureReads(self)
        self.reads.done.connect(self._read)
        self.reads.slow.connect(self._slow)
        self._soon = QTimer(self, singleShot=True, interval=60, timeout=self.refresh)  # a key held down reads the last only
        self._wait = QTimer(self, singleShot=True, interval=250, timeout=self._still_reading)
        self._larger = QTimer(self, singleShot=True, interval=200, timeout=self._read_larger)
        self._keep = QTimer(self, singleShot=True, interval=400, timeout=self._keep_state)
        self.button = QPushButton("Preview", objectName="subtle")
        self.button.setIcon(icon("type-picture"))
        self.button.setCheckable(True)
        self.button.setChecked(self.on)
        self.button.setToolTip(f"{TIP} ({KEY})")
        self.button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.button.setProperty("usage", "file.preview")
        self.button.clicked.connect(lambda _=False: self.toggle())
        self.split = QSplitter(Qt.Orientation.Horizontal, objectName="pictureSplit")
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(7)
        self.split.splitterMoved.connect(lambda _pos, _index: self._dragged())
        self.setMinimumWidth(LEAST)
        self.hide()

    # ---- shown, or not ----
    def toggle(self) -> None:
        self.on = not self.on
        self.button.setChecked(self.on)
        self._keep_state()
        self.fit()
        if self.on and self.isHidden():
            self.page.say(NO_ROOM)
        elif not self.on:
            self._shown = None
            if self.view.hasFocus():
                self.page.tree.setFocus()

    def fit(self) -> None:
        """The page's width shared out: the panel as wide as it was left, the table no narrower than ``TABLE_LEAST``; where
        the two don't fit, the panel away."""
        width, handle = self.split.width(), self.split.handleWidth()
        room = width - handle - TABLE_LEAST
        show = self.on and room >= LEAST
        self.button.setToolTip(NO_ROOM if self.on and not show else f"{TIP} ({KEY})")
        if show == self.isHidden():
            if not show and self.view.hasFocus():
                self.page.tree.setFocus()
            self.setVisible(show)
            if show:
                self._soon.start(0)
            else:
                self.reads.drop()
                self._shown = None
        if show:
            mine = min(self.wide, room)
            self.split.setSizes([width - handle - mine, mine])

    def _dragged(self) -> None:
        """The divider dragged: the panel's width kept, the table stopped at its least."""
        table, mine = self.split.sizes()
        if table < TABLE_LEAST:
            mine = max(LEAST, mine - (TABLE_LEAST - table))
            self.split.setSizes([self.split.width() - self.split.handleWidth() - mine, mine])
        self.wide = mine
        self._keep.start()

    def _keep_state(self) -> None:
        self._keep.stop()
        try:
            self.page.owner.browse.ctx.keep_state(STATE_KEY, json.dumps({"on": self.on, "width": self.wide}))
        except Exception as e:  # noqa: BLE001 - a choice that isn't kept never stops the page
            log.warning("the picture panel's width wasn't kept: %s", type(e).__name__)

    # ---- the file shown ----
    def picked(self) -> None:
        """Another file picked, or the table drawn again."""
        if not self.isHidden():
            self._soon.start(60)

    def _chosen(self) -> QTreeWidgetItem | None:
        item = self.page.tree.currentItem()
        return item if item is not None and item.isSelected() else None

    def refresh(self) -> None:
        """Show the file picked, unless it's the one shown."""
        if self.isHidden() or not self.isVisible():  # another page is shown: ``showEvent`` asks again
            return
        r = self.page.tree.row_of(self._chosen())
        picture = r is not None and not r.is_link and r.type == "picture"
        paths = self.page.paths_of(r) if picture else []
        now = (r.key, *map(str, paths)) if r is not None else None
        if now == self._shown and now is not None:
            self._read_larger()  # one cut short, by another page say, asked for again
            return
        self._shown, self._row, self._paths = now, r, paths
        self._stamp, self._refused = (), None
        self.reads.drop()
        self._wait.stop()
        self.name.setText(r.name if picture else "")
        self.facts.setText("")
        if r is None:
            self.view.say(NOTHING)
        elif not picture:
            self.view.say(ONLY_PICTURES)
        elif not paths:
            self.view.say(GONE)
        else:
            self.view.say("")
            self._wait.start()
            self.reads.ask(paths, self.view.room())

    def _still_reading(self) -> None:
        if self.reads.waiting() and self.view.image is None and not self.view.words:
            self.view.say(READING)

    def _read(self, picture: picture_read.Picture) -> None:
        """A read's answer. The picture on show stays when nothing better came: the same file, or one that can't be reached."""
        self._wait.stop()
        if picture.same:
            return
        if picture.image is None and self.view.image is not None and picture.stamp in ((), self._stamp):
            self._refused = self.view.room()
            return
        self._stamp, self._refused = picture.stamp, None
        w, h = picture.size
        self.facts.setText(f"{w:,} × {h:,} px" if w else "")
        if picture.image is None:
            self.view.say(picture.problem)
            return
        self.view.show_image(picture.image, picture.size)
        self.view.setAccessibleDescription(f"{self.name.text()}, {self.facts.text()}")

    def _slow(self) -> None:
        if self.view.image is None:
            self.view.say(picture_read.NO_ANSWER)

    def look_again(self) -> None:
        """The window's in front again: the file's time is asked for, off the window's thread, and a changed one read."""
        if self._shown is not None and self._paths and self.isVisible() and not self.reads.waiting():
            self._refused = None
            self.reads.ask(self._paths, self.view.room(), self._stamp)

    def resized(self) -> None:
        self._larger.start()

    def _read_larger(self) -> None:
        """The panel made larger than the picture was read for: read again, the one shown stretched until it's in."""
        image = self.view.image
        if image is None or not self._paths or self.reads.waiting() or self._refused == self.view.room():
            return
        if picture_read.fitted(self.view.own, self.view.room())[0] > image.width() + 1:
            self.reads.ask(self._paths, self.view.room())

    # ---- the panel's own keys ----
    def key(self, key: int) -> bool:
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.next_picture(-1 if key == Qt.Key.Key_Up else 1)
        elif key == Qt.Key.Key_Escape:
            self.page.tree.setFocus()
        elif key == Qt.Key.Key_V:
            usage_count.step("file.preview")
            self.toggle()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._row is not None:
            self.page.open_row(self._row)
        else:
            return False
        return True

    def next_picture(self, by: int) -> None:
        """The next picture down the table (``by`` 1) or up it (-1), past any other file; at the last one it stays."""
        from docrepo.ui.work_files import shown

        tree = self.page.tree
        rows = [(i, tree.row_of(i)) for i in tree.items() if shown(i)]
        at = next((n for n, (i, _r) in enumerate(rows) if i is tree.currentItem()), -1 if by > 0 else len(rows))
        for item, r in rows[at + 1:] if by > 0 else rows[:max(at, 0)][::-1]:
            if r is not None and r.type == "picture" and not r.is_link:
                tree.setCurrentItem(item)
                tree.scrollToItem(item)
                return

    # ---- Qt's ----
    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        if self.window() is not self._window:  # its window, to know when it's in front again
            self._window = self.window()
            self._window.installEventFilter(self)
        self._refused = None
        self._soon.start(0)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name: another page, the panel folded, or the window closed
        super().hideEvent(event)
        self.reads.drop()
        self._wait.stop()
        if self.view.image is None:  # cut short: asked for again when it's back
            self._shown = None

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is self.split and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self, self.fit)
        elif watched is self._window and event.type() == QEvent.Type.WindowActivate:
            self.look_again()
        return False


def attach(page: FilesPage, reads: picture_read.PictureReads | None = None) -> PicturePanel:
    """Give a Files page the panel: the table and it in a splitter, and its button at the page's top."""
    panel = PicturePanel(page, reads)
    lay = page.layout()
    lay.removeWidget(page.tree)
    panel.split.addWidget(page.tree)
    panel.split.addWidget(panel)
    panel.split.setStretchFactor(0, 1)
    panel.split.setStretchFactor(1, 0)
    lay.addWidget(panel.split, 1)
    page.top.addWidget(panel.button)
    panel.split.installEventFilter(panel)
    page.tree.itemSelectionChanged.connect(panel.picked)
    page.preview = panel
    return panel
