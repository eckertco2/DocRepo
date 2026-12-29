"""Ctrl+K's box (release 5.257, the design workspace's ``docs/mods/notes-tasks-plan.md``, release I, decision 1112): the
address a link on selected words goes to, or the address of the link the caret is on.

Address takes a web address, typed as a browser takes it (``www.`` and ``https://`` alike), or a file's or a folder's
path; ``links.read_address`` tidies what's typed and refuses what isn't one, saying why. Browse… only reads a path: it
opens nothing. On a link, Remove link takes the link off its words. ``ask`` gives the address, "" for Remove link, or
None for Cancel.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from docrepo.links import KEEPS, full_template, read_address
from docrepo.ui.look import Help
from docrepo.ui.style import style_sheet
from docrepo.ui.tokens import C
from docrepo.ui.widgets import FormDialog, dialog_buttons, field

#: The hint under Address.
HINT = "A web address, typed as a browser takes it, or a file path."
#: The most of the words the box's head shows.
WORDS = 48


def pick_file(parent: QWidget, start: str) -> str:
    """Browse…: a file's path, picked in Windows' own box, or "". It reads the path only, and opens nothing."""
    path, _ = QFileDialog.getOpenFileName(parent, "Link to a file", start)
    return path.replace("/", "\\") if path else ""


class LinkBox(FormDialog):
    """The link's address. ``address`` is what OK keeps, tidied; ``removed`` is set by Remove link."""

    def __init__(self, parent: QWidget | None, words: str, address: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Link")
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.setMinimumWidth(460)
        self.address = ""
        self.removed = False
        #: Browse…'s picker, replaceable so tests open no window.
        self.pick: Callable[[QWidget, str], str] = pick_file
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)  # the form design's (release 5.193, decision 868)
        layout.setSpacing(16)
        shown = words if len(words) <= WORDS else words[:WORDS - 1].rstrip() + "…"
        self.on = QLabel(f"On “{shown}”")
        self.on.setStyleSheet(f"color: {C.text2}")
        layout.addWidget(self.on)
        self.box = QLineEdit(address)
        self.box.setPlaceholderText("https://… or C:\\…")
        self.browse = QPushButton("Browse…")
        self.browse.clicked.connect(lambda _=False: self._browse())
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        line.addWidget(self.box, 1)
        line.addWidget(self.browse)
        layout.addWidget(field("Address", row))
        self.hint = Help(HINT)
        layout.addWidget(self.hint)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        self.remove_button = QPushButton("Remove link")
        self.remove_button.clicked.connect(lambda _=False: self._remove())
        left = QWidget()
        lay = QHBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.remove_button)
        lay.addStretch()
        self.remove_button.setVisible(bool(address))
        layout.addLayout(dialog_buttons(self, "OK", self.save, self.reject, left))
        self.box.selectAll()
        self.box.setFocus()
        self.mark_clean()

    def _browse(self) -> None:
        start = self.box.text().strip()
        a = read_address(start) if start else None
        path = self.pick(self, a.value if a is not None and a.kind == "path" else "")
        if path:
            self.box.setText(path)
            self.error.hide()

    def _remove(self) -> None:
        self.removed = True
        self.accept()

    def save(self) -> None:
        """OK: the address, tidied, or why it isn't one."""
        typed = self.box.text().strip()
        if not typed:
            self._say(f"Type a web address or a path. {KEEPS}.")
            return
        a = read_address(typed)
        if a.kind == "refused" and read_address(full_template(typed)).kind == "link":
            a = read_address(full_template(typed))  # a server's name and a /, as a browser's address bar takes it (546)
        if a.kind not in ("link", "path"):
            self._say(a.why)
            return
        self.address = a.value
        self.accept()

    def _say(self, words: str) -> None:
        self.error.setText(words)
        self.error.show()


class FileLinkBox(FormDialog):
    """Ctrl+K on a link to a file (release 5.324): the link's words, to change, and Remove link. ``name`` says which file."""

    def __init__(self, parent: QWidget | None, words: str, name: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Link to a file")
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.setMinimumWidth(460)
        self.words = ""
        self.removed = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(16)
        self.on = QLabel(f"To {name}" if name else "To a file that isn't in DocRepo any more")
        self.on.setWordWrap(True)
        self.on.setTextFormat(Qt.TextFormat.PlainText)
        self.on.setStyleSheet(f"color: {C.text2}")
        layout.addWidget(self.on)
        self.box = QLineEdit(words)
        layout.addWidget(field("Words", self.box))
        layout.addWidget(Help("The link's words only. The file's name and description stay as they are."))
        self.remove_button = QPushButton("Remove link")
        self.remove_button.clicked.connect(lambda _=False: self._remove())
        left = QWidget()
        lay = QHBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.remove_button)
        lay.addStretch()
        layout.addLayout(dialog_buttons(self, "OK", self.save, self.reject, left))
        self.box.selectAll()
        self.box.setFocus()
        self.mark_clean()

    def _remove(self) -> None:
        self.removed = True
        self.accept()

    def save(self) -> None:
        """OK: the words, on one line; with none typed, the box stays."""
        self.words = " ".join(self.box.text().split())
        if self.words:
            self.accept()


def ask_file(parent: QWidget | None, words: str, name: str) -> str | None:
    """A file link's words from ``FileLinkBox``: what OK keeps, "" for Remove link, None for Cancel."""
    box = FileLinkBox(parent, words, name)
    if not run(box):
        return None
    return "" if box.removed else box.words


def run(box: FormDialog) -> bool:
    """Show the box until it's answered: True for OK or Remove link. Replaceable, so tests open no window."""
    return box.exec() == LinkBox.DialogCode.Accepted


def ask(parent: QWidget | None, words: str, address: str = "") -> str | None:
    """The address for a link on ``words``: what OK keeps, "" for Remove link, None for Cancel."""
    box = LinkBox(parent, words, address)
    if not run(box):
        return None
    return "" if box.removed else box.address
