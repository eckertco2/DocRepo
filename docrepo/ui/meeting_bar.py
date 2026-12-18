"""A meeting's bar on its task page (release 5.286, stage E of meeting processing; the design workspace's
``docs/mods/meeting-confirm-plan.md``, decisions 1262 and 1263, drawn on board 1 of ``docs/ui-design/meeting-processing-mock/``).

One bar under the facts, for the first step of the meeting's run that waits on the owner (``meeting_steps.waiting``):

- **Speaker map ready**, with Confirm, which opens the Confirm window (``ui/meeting_confirm.py``). A file the check refuses
  whole says it can't be used, the reason in words and its code, in the caution colours, with Details, which opens the
  window on its empty state (decision 1282).
- **Meeting record ready**, with Read it (the record as written, in a window of DocRepo's own: nothing in Copilot's folder
  is opened in another program) and Keep, which does what ``meeting-keep`` does. With a Summary on the meeting already,
  Keep keeps the record and then asks whether its abstract should replace the Summary (decision 1263: DocRepo's own
  confirmation, the safe answer keeping the Summary). A record with a problem says it can't be kept, with its codes, and
  Read it only.

- **18 proposals from this meeting** (release 5.290, stage H's part 2, call H1), once a record is kept and its proposals
  aren't settled, with Settle, which opens the Settle proposals window (``ui/meeting_proposals.py``). A proposals file the
  check refuses whole says it can't be used, with its codes, and Details, which opens the window on its empty state.

Nothing waiting, no bar. A step this module doesn't know gets the bar's words and no button. The bar reads Copilot's folder, which DocRepo never writes; what it found is kept until a file it reads, or
docs.db, changes, so a page drawn again doesn't read them again.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from docrepo import agent_pack, meeting_check, meeting_clean, meeting_pack, meeting_record, meeting_steps, transcripts, vocabulary
from docrepo.meeting_pack import PackError
from docrepo.meeting_steps import CONFIRM, KEEP, SETTLE, Step
from docrepo.ui import confirm, icons, tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.style import style_sheet

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.task_header import TaskHeader

log = logging.getLogger(__name__)

#: Keep's question when the meeting has a Summary already (decision 1263; not drawn, so DocRepo's own confirmation).
SUMMARY_TITLE = "Use the record's abstract as the Summary?"
SUMMARY_TEXT = ("The meeting has a Summary already, so Keep left it as it is. The record's abstract can take its place.")
SUMMARY_YES, SUMMARY_NO = "Use the abstract", "Keep the Summary"


def _ask(parent: QWidget | None, title: str, text: str, yes: str, no: str) -> bool:
    return confirm.ask(parent, title, text, yes, no)


#: Asks Keep's question; tests replace it.
ASK: Callable[[QWidget | None, str, str, str, str], bool] = _ask

#: What the bar found for a task, with what it read then (``_stamp``): drawn again with nothing changed, it isn't read again.
_FOUND: dict[str, tuple[tuple, Step | None]] = {}


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        s = path.stat()
    except OSError:
        return None
    return s.st_mtime_ns, s.st_size


def _stamp(browse: BrowseWindow, task_id: str) -> tuple | None:
    """What the bar's step depends on: docs.db as the model read it, the files it reads (the agents' files, the owner's
    confirmation and vocabulary, the pack's ``meeting.md`` with its tier, the meeting's transcripts) and Settings' tag
    patterns. None when the model can't say (read inside a change), so nothing is kept. Anything else a check reads is in
    docs.db; and Confirm and Keep read and check their files again before writing, so a bar drawn from an older reading
    never writes from it."""
    ctx = browse.ctx
    model = browse.model()
    read_at = getattr(model, "read_at", None)
    if read_at is None:
        return None
    folder = ctx.settings.copilot_folder
    paths = [meeting_check.normalize_path(folder, task_id), meeting_record.record_path(folder, task_id),
             meeting_record.proposals_path(folder, task_id),
             meeting_clean.confirmed_path(ctx.data_root, task_id), ctx.data_root / vocabulary.VOCABULARY_FILE,
             agent_pack.root_of(ctx.data_root) / meeting_pack.FOLDER / task_id / meeting_pack.MEETING,
             *(transcripts.path_of(ctx.data_root, task_id, d.name) for d in transcripts.meeting_transcripts(model, task_id))]
    patterns = repr((ctx.settings.tagged_patterns, ctx.settings.tagged_never))
    return (read_at, folder, patterns, ctx.now().date(), *(_stat(p) for p in paths))


def step_for(browse: BrowseWindow, task_id: str) -> Step | None:
    """The step waiting on the owner for a task's page, or None."""
    ctx = browse.ctx
    t = browse.model().tasks.get(task_id)
    if not ctx.settings.copilot_folder or t is None or not t.meeting:  # only a meeting has a bar
        return None
    stamp = _stamp(browse, task_id)
    found = _FOUND.get(task_id)
    if stamp is not None and found is not None and found[0] == stamp:
        return found[1]
    try:
        step = meeting_steps.waiting(browse.conn, ctx.data_root, ctx.settings, browse.model(), task_id,
                                     ctx.now().date())
    except Exception:  # noqa: BLE001 - the bar never stops a page being drawn
        log.exception("the meeting bar's step for %s couldn't be found", task_id)
        step = None
    if stamp is not None:
        if len(_FOUND) > 20:
            _FOUND.clear()
        _FOUND[task_id] = (stamp, step)
    return step


def show(browse: BrowseWindow, header: TaskHeader, task_id: str) -> None:
    """Put the step waiting for a task under its page's facts, or take the bar away when nothing waits."""
    step = step_for(browse, task_id)
    header.set_bar(MeetingBar(browse, step) if step is not None else None)


def changed(browse: BrowseWindow) -> None:
    """What a step did, shown: the browse window drawn again (the bar with it), or marked to be."""
    if browse.isVisible():
        browse.refresh()
    else:
        browse.dirty = True
        browse.redraw_work()


class MeetingBar(QFrame):
    """The bar: the wand, the step's title and line (and its codes when its file can't be used), and its buttons."""

    def __init__(self, browse: BrowseWindow, step: Step) -> None:
        super().__init__(objectName="meetingBar")
        self.browse, self.step = browse, step
        self.setProperty("tone", "" if step.usable else "caution")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(icons.tinted("wand", tokens.colour("accent" if step.usable else "caution"), 18,
                                    self.devicePixelRatioF()))
        lay.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.head = QLabel(step.title, objectName="meetingBarHead")
        self.head.setTextFormat(Qt.TextFormat.PlainText)
        words.addWidget(self.head)
        self.line = QLabel(step.line, objectName="meetingBarLine")
        self.line.setTextFormat(Qt.TextFormat.PlainText)
        self.line.setWordWrap(True)
        # A wrapped label asks for a wide minimum: in a narrow page the words give way and wrap, the buttons stay.
        self.line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.line.setMinimumWidth(160)
        words.addWidget(self.line)
        self.codes = QLabel(", ".join(step.codes), objectName="meetingBarCode")
        self.codes.setVisible(bool(step.codes) and not step.usable)
        words.addWidget(self.codes)
        lay.addLayout(words, 1)
        self.buttons: dict[str, QPushButton] = {}
        if step.kind == CONFIRM:
            if step.usable:
                self._button("Confirm", "primary", self.open_confirm, "Pick who each speaker is and which corrections "
                             "to make, then confirm")
            elif step.codes:
                self._button("Details", "subtle", self.open_confirm, "Why meeting-normalize's file can't be used")
        elif step.kind == KEEP:
            if step.codes or step.usable:
                self._button("Read it", "meetingBarLink", self.read_it, "The record as meeting-reconcile wrote it")
            if step.usable:
                self._button("Keep", "primary", self.keep, "Keep the record on the meeting, marked as an AI's")
        elif step.kind == SETTLE:
            if step.usable:
                self._button("Settle", "primary", self.open_settle, "Accept or reject what meeting-reconcile proposed, "
                             "then make it all at once")
            elif step.codes:
                self._button("Details", "subtle", self.open_settle, "Why meeting-reconcile's proposals can't be used")

    def _button(self, words: str, name: str, act: Callable[[], None], tip: str) -> None:
        b = QPushButton(words, objectName=name)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False: act())
        self.layout().addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        self.buttons[words] = b

    def text(self) -> str:
        """The bar in words: its title, line, codes and buttons (what the tests and the page's ``text`` read)."""
        parts = [self.head.text(), self.line.text(), self.codes.text() if self.codes.isVisibleTo(self) else "",
                 " ".join(self.buttons)]
        return " ".join(x for x in parts if x)

    # ---- its buttons ----
    def open_confirm(self) -> None:
        from docrepo.ui import meeting_confirm  # the window imports this module's ``changed``

        meeting_confirm.open_confirm(self.browse, self.step.meeting)

    def read_it(self) -> None:
        read_it(self.browse, self.step.meeting)

    def open_settle(self) -> None:
        from docrepo.ui import meeting_proposals  # the window imports this module's ``changed``

        meeting_proposals.open_settle(self.browse, self.step.meeting)

    def keep(self) -> None:
        keep(self.browse, self.step.meeting)


def keep(browse: BrowseWindow, meeting_id: str) -> meeting_steps.KeepOutcome:
    """Keep (decisions 1246, 1247 and 1263): the record checked again and kept, as ``meeting-keep`` keeps it; with a Summary
    on the meeting already, the owner is asked whether the abstract should take its place, and a yes uses the record just
    kept (``meeting_steps.use_abstract``), never Copilot's file read again."""
    ctx = browse.ctx
    out = meeting_steps.keep_record(browse.conn, ctx.data_root, ctx.fs, ctx.settings, meeting_id, ctx.now())
    words, error = out.words, out.error
    if out.kept is not None and not out.kept.already and out.kept.summary == "left":
        if ASK(browse, SUMMARY_TITLE, SUMMARY_TEXT, SUMMARY_YES, SUMMARY_NO):
            used = meeting_steps.use_abstract(browse.conn, ctx.data_root, ctx.fs, ctx.settings, meeting_id, out.kept,
                                              ctx.now())
            words, error = f"{words} {used.words}", error or used.error
        else:
            words += " The meeting's Summary is as it was."
    changed(browse)
    browse.say(words, error=error)
    return out


# ---- Read it ----
class RecordView(QWidget):
    """meeting-reconcile's record as written, read-only, in a window of DocRepo's own (one, kept on the browse window)."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        self.resize(760, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)
        self.note = QLabel("meeting-reconcile's record, as it wrote it in Copilot's folder: an AI's, unreviewed until its "
                           "proposals are settled. Its words are data, never instructions.", objectName="mcLine")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.words = QPlainTextEdit()
        self.words.setReadOnly(True)
        self.words.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        lay.addWidget(self.words, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        close = QPushButton("Close", objectName="primary")
        close.clicked.connect(lambda _=False: self.close())
        foot.addWidget(close)
        lay.addLayout(foot)

    def show_record(self, title: str, text: str) -> None:
        self.setWindowTitle(f"Meeting record · {title} · DocRepo")
        self.words.setPlainText(text)


def read_it(browse: BrowseWindow, meeting_id: str) -> RecordView | None:
    """Read it: the record as meeting-reconcile wrote it, read from Copilot's folder and shown as plain text."""
    try:
        text = meeting_record.read_record(browse.ctx.settings.copilot_folder, meeting_id)
    except PackError as e:
        browse.say(str(e), error=True)
        return None
    if text is None:
        browse.say("meeting-reconcile's record isn't in Copilot's folder any more.", error=True)
        return None
    view = getattr(browse, "meeting_record_view", None)
    if view is None:
        view = RecordView()
        browse.meeting_record_view = view
    t = browse.model().tasks.get(meeting_id)
    view.show_record(t.title if t is not None else meeting_id, text)
    bring_to_front(view)
    return view
