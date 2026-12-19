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

Since release 5.292 (the small fixes; the design workspace's ``docs/mods/meeting-guide-plan.md``, section 7, MG14 and
MG16):

- **Three places** (MG14): a ``BarSlot`` holds the bar wherever a meeting is shown: under the facts on the task page and
  in the Today side panel's detail (``TaskHeader``'s slot, filled by ``show``), and in the work window above its status
  card, for the meeting read in its middle, else the task picked when it's a meeting (``ui/workspace.py``). The bar's
  buttons do the same from each.
- **Found again on coming back** (MG16): when the browse window or a work window becomes the active window, ``recheck``
  reads again what each shown bar depends on (``_stamp``) and fills again only a slot whose stamp changed since it was
  drawn. The page around it isn't drawn again, so the notes being typed are left as they are.
- **A failure shown** (MG16): a step that can't be found is a caution bar of its own kind (``meeting_steps.ERROR``),
  "This meeting's files couldn't be read", the error's kind as its code and no button, and the log line as before, where
  until then it was no bar at all.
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
from docrepo.meeting_steps import CONFIRM, ERROR, KEEP, SETTLE, Step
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
#: The bar's words when its step can't be found (release 5.292, MG16): the log says why.
ERROR_TITLE = meeting_steps.ERROR_TITLE
ERROR_LINE = "DocRepo's log says why. The rest of the page is as it was."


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
        step: Step | None = meeting_steps.waiting(browse.conn, ctx.data_root, ctx.settings, browse.model(), task_id,
                                                  ctx.now().date())
    except Exception as e:  # noqa: BLE001 - the bar never stops a page being drawn
        log.exception("the meeting bar's step for %s couldn't be found", task_id)
        # Shown, not hidden (release 5.292, MG16): a caution bar with the error's kind as its code, and no button.
        step = Step(ERROR, task_id, False, ERROR_TITLE, ERROR_LINE, (type(e).__name__,))
    if stamp is not None and (step is None or step.kind != ERROR):  # a failure is tried again next time, never kept
        if len(_FOUND) > 20:
            _FOUND.clear()
        _FOUND[task_id] = (stamp, step)
    return step


def bar_for(browse: BrowseWindow, task_id: str) -> MeetingBar | None:
    """The bar for a task's step waiting on the owner (release 5.292), or None when nothing waits or it isn't a meeting."""
    step = step_for(browse, task_id)
    return MeetingBar(browse, step) if step is not None else None


def show(browse: BrowseWindow, header: TaskHeader, task_id: str) -> None:
    """Put the step waiting for a task under its page's facts, or take the bar away when nothing waits: the task page's
    and, since release 5.292, the Today side panel's detail (``header.bar_slot``, a ``BarSlot``)."""
    header.bar_slot.fill(browse, task_id)


class BarSlot(QWidget):
    """Where a meeting's bar goes (release 5.292, MG14): on the task page and the side panel's detail under the facts
    (``TaskHeader.bar_slot``), and in the work window above the status card. It holds one bar or none, hidden when it
    holds none, and remembers the task it was filled for and what that bar was found from (``stamp``), so ``recheck``
    fills it again only when that changed."""

    def __init__(self, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> None:
        super().__init__(objectName="meetingBarSlot")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*margins)
        self.bar: QWidget | None = None
        #: The task it was last filled for ("" for none), and ``_stamp`` as it was then (None when it couldn't be said).
        self.task_id = ""
        self.stamp: tuple | None = None
        #: Whether its bar's buttons take the keyboard: not in the Today side panel, whose keys stay its own (decision 1040).
        self.takes_keys = True
        #: Whether the task it was filled for is a meeting: only those are looked at again by ``recheck``.
        self.meeting = False
        #: Where what Keep and Read it did is said: the window the slot is in (its message line or toast); None, the
        #: browse window's.
        self.say: Callable[[str, bool], None] | None = None
        self.hide()

    def set_bar(self, bar: QWidget | None) -> None:
        """Put ``bar`` here in place of the one there; None takes it away and hides the slot."""
        if self.bar is not None:
            self.bar.hide()
            self.bar.deleteLater()
        self.bar = bar
        if bar is not None:
            if not self.takes_keys:
                for w in bar.findChildren(QWidget):
                    w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.layout().addWidget(bar)
        self.setVisible(bar is not None)

    def fill(self, browse: BrowseWindow, task_id: str) -> None:
        """The bar for ``task_id``'s step waiting, or none, remembering what it was found from."""
        self.task_id = task_id
        t = browse.model().tasks.get(task_id) if task_id else None
        self.meeting = t is not None and bool(t.meeting)
        self.set_bar(bar_for(browse, task_id) if self.meeting else None)
        found = _FOUND.get(task_id) if self.meeting else None
        self.stamp = found[0] if found is not None else None

    def clear(self) -> None:
        """No meeting shown here: no bar, and nothing for ``recheck`` to look at."""
        self.task_id, self.stamp, self.meeting = "", None, False
        self.set_bar(None)

    def step(self) -> Step | None:
        """The step its bar shows, or None."""
        return self.bar.step if isinstance(self.bar, MeetingBar) else None


def slots(browse: BrowseWindow) -> list[BarSlot]:
    """The slots showing a meeting's page now: the task page's, the side panel's detail's and each open work window's,
    each filled for the task it shows."""
    out: list[BarSlot] = []
    for pane in (getattr(browse, "task_pane", None), getattr(browse, "side_pane", None)):
        slot = getattr(getattr(pane, "header", None), "bar_slot", None)
        if isinstance(slot, BarSlot) and slot.meeting and slot.task_id and pane.task_id == slot.task_id:
            out.append(slot)
    for ws in browse.workspaces() if hasattr(browse, "work_windows") else ():  # none while the window is being made
        slot = getattr(ws, "bar_slot", None)
        if isinstance(slot, BarSlot) and slot.meeting and slot.task_id:
            out.append(slot)
    return out


def recheck(browse: BrowseWindow) -> list[BarSlot]:
    """Coming back to a window (release 5.292, MG16): each shown meeting's bar checked against what it depends on
    (``_stamp``), and only a slot whose stamp changed since it was drawn filled again; nothing else is drawn, so the page
    and the notes being typed stay as they are. A step found the same as the bar's keeps its bar. Returns the slots filled
    again. A slot drawn while docs.db was being read (no stamp now) waits for the next time."""
    again: list[BarSlot] = []
    try:
        shown = slots(browse)
        if not shown:
            return again
        model = browse.model()
    except Exception:  # noqa: BLE001 - coming back to a window never stops it: docs.db may be shut as DocRepo closes
        log.debug("the meeting bars couldn't be checked again", exc_info=True)
        return again
    for slot in shown:
        try:
            t = model.tasks.get(slot.task_id)
            if t is None or not t.meeting:
                continue
            stamp = _stamp(browse, slot.task_id)
            if stamp is None or stamp == slot.stamp:
                continue
            if step_for(browse, slot.task_id) == slot.step():
                slot.stamp = stamp
                continue
            slot.fill(browse, slot.task_id)
            again.append(slot)
        except Exception:  # noqa: BLE001 - coming back to a window never stops it
            log.exception("the meeting bar for %s couldn't be checked again", slot.task_id)
    if again:
        log.info("meeting bar: %d found again on coming back", len(again))
    return again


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

    def _say(self) -> Callable[[str, bool], None] | None:
        """Where the bar's window says what Keep and Read it did (release 5.292): its slot's, else the browse window's."""
        return getattr(self.parentWidget(), "say", None)

    def read_it(self) -> None:
        read_it(self.browse, self.step.meeting, self._say())

    def open_settle(self) -> None:
        from docrepo.ui import meeting_proposals  # the window imports this module's ``changed``

        meeting_proposals.open_settle(self.browse, self.step.meeting)

    def keep(self) -> None:
        keep(self.browse, self.step.meeting, self._say(), self.window())


def keep(browse: BrowseWindow, meeting_id: str, say: Callable[[str, bool], None] | None = None,
         parent: QWidget | None = None) -> meeting_steps.KeepOutcome:
    """Keep (decisions 1246, 1247 and 1263): the record checked again and kept, as ``meeting-keep`` keeps it; with a Summary
    on the meeting already, the owner is asked whether the abstract should take its place, and a yes uses the record just
    kept (``meeting_steps.use_abstract``), never Copilot's file read again."""
    ctx = browse.ctx
    out = meeting_steps.keep_record(browse.conn, ctx.data_root, ctx.fs, ctx.settings, meeting_id, ctx.now())
    words, error = out.words, out.error
    if out.kept is not None and not out.kept.already and out.kept.summary == "left":
        if ASK(parent or browse, SUMMARY_TITLE, SUMMARY_TEXT, SUMMARY_YES, SUMMARY_NO):
            used = meeting_steps.use_abstract(browse.conn, ctx.data_root, ctx.fs, ctx.settings, meeting_id, out.kept,
                                              ctx.now())
            words, error = f"{words} {used.words}", error or used.error
        else:
            words += " The meeting's Summary is as it was."
    changed(browse)
    (say or (lambda w, e: browse.say(w, error=e)))(words, error)  # in the window Keep was pressed in (release 5.292)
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


def read_it(browse: BrowseWindow, meeting_id: str, say: Callable[[str, bool], None] | None = None) -> RecordView | None:
    """Read it: the record as meeting-reconcile wrote it, read from Copilot's folder and shown as plain text. What went
    wrong is said in the window Read it was pressed in (``say``, release 5.292), else the browse window's."""
    tell = say or (lambda w, e: browse.say(w, error=e))
    try:
        text = meeting_record.read_record(browse.ctx.settings.copilot_folder, meeting_id)
    except PackError as e:
        tell(str(e), True)
        return None
    if text is None:
        tell("meeting-reconcile's record isn't in Copilot's folder any more.", True)
        return None
    view = getattr(browse, "meeting_record_view", None)
    if view is None:
        view = RecordView()
        browse.meeting_record_view = view
    t = browse.model().tasks.get(meeting_id)
    view.show_record(t.title if t is not None else meeting_id, text)
    bring_to_front(view)
    return view
