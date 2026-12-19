"""Handover folder… (release 5.295, the design workspace's ``docs/mods/reports-handover-plan.md``, section 4, decisions
1447 to 1450), on a task page's More and the work window's More: a small form, then the folder made by
``docrepo.handover``, said on the window it came from with **Show in File Explorer**.

The form has two ticks, both off: **Include closed tasks** (the cold-eyes plan's 509) and **Include copies of saved files
and emails** (1449). **Make** (Ctrl+Enter) makes the folder; Esc closes, as every form does. The folder is shown in File
Explorer only on the owner's click, through ``opener.open_folder``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QCheckBox, QLabel, QWidget

from docrepo import handover, opener
from docrepo.ui.dialogs import _Form

if TYPE_CHECKING:
    from pathlib import Path

    from docrepo.ui.browse_window import BrowseWindow

#: The menu item's words, on a task page's More and the work window's More.
MENU = handover.MENU
#: The form's title, its commit button's words and its ticks.
TITLE = "Handover folder"
COMMIT = "Make"
CLOSED = "Include closed tasks"
COPIES = "Include copies of saved files and emails"
#: The toast's second button.
SHOW = "Show in File Explorer"


class HandoverDialog(_Form):
    """The form: ``closed`` and ``copies``, a ``QCheckBox`` each, both off."""

    def __init__(self, parent: QWidget | None, title: str) -> None:
        super().__init__(parent, TITLE)
        self.commit_button.setText(COMMIT)  # type: ignore[attr-defined]
        note = QLabel(f"A folder of Markdown pages for whoever takes {title} over: its project page as README.md, its "
                      "decisions, emails, files and meetings, and a page for each task under it with its whole notes. It's "
                      "made in Exports\\Handover in the data root; its links reach only that folder.", objectName="handoverNote")
        note.setWordWrap(True)
        self.layout_.insertWidget(0, note)
        self.closed = QCheckBox(CLOSED)
        self.closed.setToolTip("Closed tasks under it get a page too, and count in its README.")
        self.copies = QCheckBox(COPIES)
        self.copies.setToolTip("Copies of the files saved in DocRepo, in its Files folder, and each email's .msg, in its "
                               "Emails folder. Linked files stay where they are: Files.md says where.")
        self.form.addRow("", self.closed)
        self.form.addRow("", self.copies)
        self.mark_clean()


def made_words(made: handover.Made) -> str:
    """What the toast says: the folder's name, how many task pages and, when copies were ticked, how many were made (none
    when nothing on the tasks is saved in DocRepo, which it says rather than leave the tick unanswered)."""
    n = len(made.tasks)
    words = f"Handover folder made: {made.folder.name}, {n} task page{'s' if n != 1 else ''}"
    copies = [f"{x} {kind}{'s' if x != 1 else ''}" for x, kind in ((made.files, "file"), (made.emails, "email")) if x]
    if copies:
        return words + f", copies of {' and '.join(copies)}."
    return words + ("; no saved files or emails to copy." if made.copies else ".")


def show(folder: Path) -> None:
    """Show in File Explorer: the folder, through ``opener`` (the only place File Explorer is started)."""
    opener.open_folder(folder)


def for_task(browse: BrowseWindow, task_id: str, parent: QWidget | None = None) -> handover.Made | None:
    """Handover folder…: the form over ``parent`` (the work window it came from, else the browse window), then the folder,
    said on that window with Show in File Explorer. None when the form is closed, or the task isn't there."""
    m = browse.model()
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        browse.say(f"There's no task {task_id}.", error=True)
        return None
    window = parent if parent is not None and hasattr(parent, "say_two") else browse
    dialog = HandoverDialog(parent or browse, t.title)
    try:
        if not browse.run_dialog(dialog):
            return None
        closed, copies = dialog.closed.isChecked(), dialog.copies.isChecked()
    finally:
        dialog.deleteLater()
    ctx = browse.ctx
    try:
        made = handover.made(m, ctx.data_root, ctx.fs, task_id, browse.today(), browse._now(), closed=closed,
                             copies=copies, me=ctx.settings.me)
    except OSError as e:  # a copy or a page that couldn't be written: said, with what's made left as it is
        window.say(f"The handover folder couldn't be finished: {e}", error=True)
        return None
    window.say_two(made_words(made), None, SHOW, lambda: show(made.folder))
    return made
