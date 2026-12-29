"""Filed by themselves (release 5.331, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``, decision 1628):
the line that says the email intake is working, over the Unfiled view and in Settings, and the window its count opens.

``line`` is the line (``intake.by_itself_words``), its count a link; with the intake off, Unfiled's says so and links to the
switch. The window lists the emails filed with nobody asked in the last 7 days (``follow.by_itself``): each with its task,
when, and how. Enter or a double-click opens its capture. **Undo** is offered where it was before, on one a sweep filed
from Unfiled (``follow.undo_sweep``, that one alone); one filed as it was pulled has none.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from docrepo import follow, intake
from docrepo.dates import long_date
from docrepo.markup import esc
from docrepo.ui.context import AppContext
from docrepo.ui.follow_run import redraw
from docrepo.ui.tokens import SPACE, C

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

NAME = "Filed by themselves"
#: What the line's links say they open.
LIST, SETTING = "filed", "setting"
OFF = f'Email isn\'t pulled into DocRepo by itself. <a href="{SETTING}">Turn it on in Settings</a>.'
#: The list's columns.
EMAIL, TASK, WHEN, HOW = range(4)
PULLED = "As it was pulled"
SWEPT = "From Unfiled, since"


def line(ctx: AppContext) -> str:
    """The line, as a label's text: its count opens the list."""
    if not ctx.settings.email_intake:
        return OFF
    try:
        words = intake.by_itself_words(ctx.conn, ctx.settings, ctx.now())
    except Exception:  # noqa: BLE001 - the line must never stop a view from showing
        log.exception("the filed by themselves line couldn't be made")
        return "How many were filed by themselves couldn't be read."
    return f'{esc(words.before)}<a href="{LIST}">{esc(words.count)}</a>{esc(words.after)}'


def label(text: str) -> QLabel:
    """A label for the line, its links reached by mouse and by Tab."""
    out = QLabel(text)
    out.setTextFormat(Qt.TextFormat.RichText)
    out.setWordWrap(True)
    out.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    return out


def add_line(browse: BrowseWindow) -> None:
    """The line at the Unfiled view's top, in its tool row."""
    said = label(line(browse.ctx))
    said.setObjectName("filedLine")
    said.setProperty("flowFill", True)
    said.setMinimumWidth(120)  # a narrow list column wraps it rather than cutting it
    said.linkActivated.connect(lambda where: run(browse) if where == LIST else open_setting(browse))
    browse._filter_widget(said, "tool")


def open_setting(browse: BrowseWindow) -> None:
    """Settings at Pull my email into DocRepo, with the keyboard there."""
    browse.show_browse("settings")
    browse.settings_view.show_intake()


class FiledItselfDialog(QDialog):
    """The window. ``picked`` is the capture to open once it has closed; ``undone`` whether anything was un-filed in it."""

    def __init__(self, parent: QWidget | None, ctx: AppContext) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.picked: str | None = None
        self.undone = False
        self.found: list[follow.ByItself] = []
        self.setWindowTitle(NAME)
        self.setStyleSheet(f"QDialog {{ background: {C.content}; }} QLabel#sub {{ color: {C.text2}; }} "
                           f"QTreeWidget::item {{ border: 0; padding: {SPACE['xs']}px; }}")
        self.resize(860, 520)
        lay = QVBoxLayout(self)
        self.summary = QLabel(objectName="sub")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.lines = QTreeWidget()
        self.lines.setAccessibleName(NAME)
        self.lines.setRootIsDecorated(False)
        self.lines.setUniformRowHeights(True)
        self.lines.setHeaderLabels(["Email", "Task", "When", "How"])
        head = self.lines.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(EMAIL, QHeaderView.ResizeMode.Stretch)
        for column, width in ((TASK, 230), (WHEN, 110), (HOW, 140)):
            head.resizeSection(column, width)
        self.lines.itemActivated.connect(lambda *_: self.open_picked())  # Enter, or a double-click
        self.lines.currentItemChanged.connect(lambda *_: self._buttons())
        lay.addWidget(self.lines, 1)
        row = QHBoxLayout()
        self.undo_button = QPushButton("Undo")
        self.undo_button.clicked.connect(self.undo)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        self.open_button = QPushButton("Open", objectName="primary")
        self.open_button.setToolTip("Opens its capture (Enter, or a double-click)")
        self.open_button.clicked.connect(self.open_picked)
        for b in (self.undo_button, close, self.open_button):
            b.setAutoDefault(False)
        row.addWidget(self.undo_button)
        row.addStretch()
        row.addWidget(close)
        row.addWidget(self.open_button)
        lay.addLayout(row)
        self.load()

    def load(self) -> None:
        """Read the list again, keeping the row."""
        m, now, at = self.ctx.model(), self.ctx.now(), self.lines.currentIndex().row()
        self.found = [f for f in follow.by_itself(self.ctx.conn, intake.by_itself_since(now)) if f.capture in m.captures and f.task in m.tasks]
        self.lines.clear()
        for f in self.found:
            when = datetime.fromisoformat(f.at)
            day = f"{when:%H:%M}" if when.date() == now.date() else long_date(when.date(), now.date())
            item = QTreeWidgetItem([m.captures[f.capture].title, m.task(f.task).title, day, SWEPT if f.sweep else PULLED])
            item.setToolTip(EMAIL, m.captures[f.capture].title)
            item.setToolTip(TASK, m.task(f.task).title)
            item.setToolTip(WHEN, f"{when:%Y-%m-%d %H:%M}")
            self.lines.addTopLevelItem(item)
        if self.found:
            self.lines.setCurrentItem(self.lines.topLevelItem(min(max(at, 0), len(self.found) - 1)))
        self.summary.setText(f"Emails DocRepo filed in the last {intake.BY_ITSELF_DAYS} days because their conversation is on that task. "
                             "Undo puts back in Unfiled one that was filed from there." if self.found else
                             f"No email was filed by itself in the last {intake.BY_ITSELF_DAYS} days.")
        self._buttons()

    def current(self) -> follow.ByItself | None:
        row = self.lines.currentIndex().row()
        return self.found[row] if 0 <= row < len(self.found) else None

    def _buttons(self) -> None:
        f = self.current()
        self.open_button.setEnabled(f is not None)
        self.undo_button.setEnabled(f is not None and f.sweep is not None)
        self.undo_button.setToolTip("Puts it back in Unfiled; it won't follow its conversation again" if f is None or f.sweep else
                                    "It was filed as it was pulled, so it was never in Unfiled. Move it from its capture's page")

    def open_picked(self) -> None:
        f = self.current()
        if f is not None:
            self.picked = f.capture
            self.accept()

    def undo(self) -> None:
        """Un-file the selected one, when a sweep filed it, and say what happened."""
        f = self.current()
        if f is None or f.sweep is None:
            return
        try:
            out = follow.undo_sweep(self.ctx.conn, self.ctx.data_root, self.ctx.fs, f.sweep, self.ctx.now(), f.capture)
        except Exception as e:  # noqa: BLE001 - said, never stopping the app
            log.exception("a follow's undo failed")
            words = f"It couldn't be undone ({type(e).__name__})."
        else:
            words = " ".join(x for x in (out.message, *out.problems) if x)
            self.undone = True
        self.load()
        self.summary.setText(words)


def run(browse: BrowseWindow) -> None:
    """The window, from the line's count; then the capture picked in it, or what an Undo changed drawn."""
    from docrepo.ui.browse_window import NO_PAGE_VIEWS

    dialog = FiledItselfDialog(browse, browse.ctx)
    browse.run_dialog(dialog)
    if dialog.undone:
        redraw(browse)
        if browse.view == "settings":
            browse.settings_view.show_intake_status()
    if dialog.picked:
        if browse.view in NO_PAGE_VIEWS:  # Settings has no page beside it
            browse.view = "unfiled"
        browse.go_capture(dialog.picked)
