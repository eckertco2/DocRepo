"""Rename… on a link (release 5.270, the design workspace's ``docs/mods/file-navigation-plan.md``, decision 1324): the name
a link is listed by, given by the owner, which nothing its address or title says then overrides. On a link's right-click
menu wherever ``file_menu.add_lines`` makes a file's menu (the task page's rows, a work window's Files and At hand, Find files).

The dialog is a small floating surface in the forms' design (decision 862, as ``confirm`` draws its questions), titled
"Rename link": one box holding the name the link is listed by now, selected; under it, in grey, its address cut in the
middle and the line ``LEAVE_EMPTY``; Cancel and Rename. Rename (or Enter) keeps the name, Esc leaves it as it was. The
window's line then says "Renamed to <name>." with Undo, which puts the name it had back. ``edits.rename_link`` makes the
change, without Qt.

A module of its own (release 5.95, the review's F11): a function of the browse window, where the menu is (its
``FileHost``), the dialog, and the model.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from docrepo import edits
from docrepo.links import NAME_CHARS, document_lines, is_link
from docrepo.ui import look
from docrepo.ui.confirm import GAP_BETWEEN, GAP_BOX, GAP_BUTTONS, MARGINS, WIDTH

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.file_menu import FileHost

TITLE = "Rename link"
#: The line under the address: an empty box gives the link back the name DocRepo reads.
LEAVE_EMPTY = "Leave it empty to go back to the name DocRepo reads."
#: How much of the address shows, cut in the middle so its host and its end both show.
ADDRESS_CHARS = 52
#: The menu line's tooltip.
RENAME_TIP = "Give it a name of your own, which it's listed by everywhere. Its address and the title it came with stay."


def middle(text: str, chars: int = ADDRESS_CHARS) -> str:
    """``text`` cut in the middle with "…" when it's longer than ``chars``: its start and its end both show."""
    if len(text) <= chars:
        return text
    head = (chars - 1) // 2
    return text[:head] + "…" + text[len(text) - (chars - 1 - head):]


class RenameLinkDialog(QDialog):
    """The name box, the address and what an empty box does, and Cancel and Rename."""

    def __init__(self, parent: QWidget | None, name: str, address: str) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("confirm")  # the confirmations' floating surface (decision 862)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setFixedWidth(WIDTH)
        look.floating(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*MARGINS)
        lay.setSpacing(0)
        title = QLabel(TITLE, objectName="confirmTitle")
        title.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(title)
        lay.addSpacing(GAP_BOX)
        self.box = QLineEdit(name)
        self.box.setMaxLength(NAME_CHARS * 4)  # cut to NAME_CHARS when it's kept, after its spaces are tidied
        self.box.setAccessibleName("The link's name")
        self.box.selectAll()
        lay.addWidget(self.box)
        lay.addSpacing(6)
        self.address = QLabel(middle(" ".join(address.split())), objectName="confirmText")
        self.address.setTextFormat(Qt.TextFormat.PlainText)
        self.address.setToolTip(address)
        lay.addWidget(self.address)
        self.leave = QLabel(LEAVE_EMPTY, objectName="confirmText")
        self.leave.setTextFormat(Qt.TextFormat.PlainText)
        self.leave.setWordWrap(True)
        lay.addWidget(self.leave)
        lay.addSpacing(GAP_BUTTONS)
        row = QHBoxLayout()
        row.setSpacing(GAP_BETWEEN)
        row.addStretch(1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setAutoDefault(False)
        self.rename_button = QPushButton("Rename", objectName="primary")
        self.rename_button.setDefault(True)  # Enter, from the box, keeps the name
        row.addWidget(self.cancel_button)
        row.addWidget(self.rename_button)
        lay.addLayout(row)
        self.cancel_button.clicked.connect(self.reject)
        self.rename_button.clicked.connect(self.accept)
        self.setTabOrder(self.box, self.cancel_button)
        self.setTabOrder(self.cancel_button, self.rename_button)
        self.box.setFocus()

    def typed(self) -> str:
        """The name typed, on one line."""
        return " ".join(self.box.text().split())

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.ensurePolished()
        self.leave.setFixedHeight(self.leave.heightForWidth(WIDTH - MARGINS[0] - MARGINS[2]))
        self.setFixedHeight(self.layout().totalMinimumSize().height())
        parent = self.parentWidget()
        if parent is not None:  # over the middle of the window that asked, as a confirmation is
            area = parent.window().frameGeometry()
            self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)
        super().showEvent(event)


def run(browse: BrowseWindow, host: FileHost, document_id: str) -> bool:
    """Rename… on the link ``document_id``: the dialog, then the change, said on ``host``'s line with Undo for ten seconds.
    True when its name changed. The name it's listed by kept as it is changes nothing, so a link isn't held to a name
    DocRepo read only because Rename was pressed."""
    m = browse.model()
    d = m.documents.get(document_id)
    if d is None or not is_link(d.original):
        return False
    shown = document_lines(d)[0]
    dialog = RenameLinkDialog(host.top, shown, d.original or "")
    try:
        if not browse.run_dialog(dialog):
            return False
        typed = dialog.typed()
    finally:
        dialog.deleteLater()  # a dialog each time, not kept on the window that asked
    if typed == shown or (not typed and not d.own_name):
        return False
    conn, ctx = browse.conn, browse.ctx
    out = host.do(lambda: edits.rename_link(conn, ctx.data_root, ctx.fs, document_id, typed, browse._now(), browse.model()))
    if not isinstance(out, edits.Outcome) or out.message == "Nothing changed.":
        return False
    old = out.undo if isinstance(out.undo, str) else ""
    used: list[bool] = []

    def undo() -> None:
        if not used:
            used.append(True)
            host.do(lambda: edits.rename_link(conn, ctx.data_root, ctx.fs, document_id, old, browse._now(), browse.model()))

    host.say_undo(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), undo)
    return True
