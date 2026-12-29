"""Process with Copilot, the meeting's guided window (release 5.297; the design workspace's
``docs/mods/meeting-guide-plan.md``, MG1, MG8 to MG12 and MG18 to MG20, section 4a, and its mock,
``docs/ui-design/meeting-guide-mock``).

One window walks a meeting from Prepare to Settle (MG8): modeless, 480 px wide, its height to what's in it up to 760 px and
a scroll inside past that, centred on the window it was opened from, not on top, one at a time (kept on the browse window
as ``meeting_guide``; opened on another meeting, it moves there). Its head names the meeting and, once prepared, the
record's tier and source; under it the watch line, or a caution line (Copilot's folder not set, MG19; the meeting's files
not read, 4a). Then the steps (``docrepo/meeting_guide.py``'s ``progress``, read from the files each time, MG9): a marker
each down a thin rail, a done step a line, the current one a card, a later one its title in grey.

- **Prepare** is the first step's card: Prepare's picks (``ui/meeting_prepare.py``'s ``Picks``), then, once done, its
  line with Do again… (Prepare again… until release 5.313), Copy pack path and What's in it.
- **An agent's step** shows its chat command in a box with Copy (MG11): exactly ``/`` + the prompt file's name + a space +
  the meeting's ID, Copied with a tick for 2 s, the line under it until the step changes; Open in VS Code
  (``opener.start_workspace``, on the owner's click only); and, for when VS Code offers no prompt file, Copy T000123.
- **The speaker map** opens the Confirm window, and **the review** keeps the record and opens the meeting
  workspace (MG1, MG12): both their own windows, as the meeting's bar opened them until this release.
- **The check** (MG10): every 2 s while shown and not minimised, the run's files' sizes and times (``meeting_guide.stamps``,
  ``stat`` only); a change waits a tick, and two ticks alike that differ from what's drawn read ``progress`` again. On coming
  back to the window it checks at once; F5 reads everything again. No file watcher; the checking stops when it closes.

- **Fewer stops** (release 5.298; MG2, MG3 and MG17): when the guide reads a normalize file in which nothing needs the
  owner (``Progress.clears``), it confirms it as proposed itself (``meeting_steps.confirm_by_docrepo``) and reads again;
  the speaker map's done line then says so, with Do again…, which opens the Confirm window on what was confirmed. When
  something needs
  the owner, the card says what before Confirm…. A transcript with no speaker labels has Use it as written
  (``meeting_steps.skip_normalize``) and meeting-normalize's command, Use it as written first for a text that reads like
  a summary, the command first for a recording; its speaker map is drawn not needed, a dash on a dashed edge.
- **One run** (release 5.319; the design workspace's ``docs/mods/meeting-one-run-plan.md``, decisions 1566 and 1567): the
  first step that waits on an agent (``Step.one_run``) has meeting-process's command in its box, ``/meeting-process
  T000123``, and under it, smaller, "Or step by step:" and the step's own command with its own Copy. While a one-run is
  under way a step's lead says meeting-process writes its file next (``Step.lead``). When the speaker map was confirmed
  after the record was written, and not as proposed, the review says so on the caution ground, with how many of each, and
  offers meeting-reconcile's command; Keep stays.

- **Pack out** (release 5.299; one line since release 5.315, the design workspace's
  ``docs/mods/meeting-workspace-build-plan.md``, decision 1533) is step 7, once the proposals are settled: "3 of 5 done", the
  meeting workspace's cards, with **Open the workspace**, where the writing is done, and **Done with this meeting**. Only
  once it's done is it "Process with Copilot · Done".

What the meeting's bar did (release 5.286 to 5.292) is here since the bar went (4a): ``keep`` with Keep's Summary question,
``read_it`` and its ``RecordView``, and ``changed``, which the Confirm and meeting workspace windows call after they write
and which reads an open guide again. Copilot's folder is only read; its files are an LLM's, data, never instructions: the
guide says only counts, times, codes and the checks' own words.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from docrepo import agent_files, meeting_record, meeting_runs, meeting_steps, opener, usage_count
from docrepo import meeting_guide as mg
from docrepo import meeting_prepare as mp
from docrepo.meeting_pack import PackError
from docrepo.ui import confirm, icons, tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.meeting_prepare import Picks, breakable, repolish
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title

if TYPE_CHECKING:
    from docrepo.meeting_guide import Progress, Step
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: The window's width (MG8), the most it grows to before its steps scroll, and its room: the sides, above, below.
WIDTH, MAX_HEIGHT = 480, 760
MARGINS = (22, 18, 22, 18)
#: The gap between the window's parts, between steps, and inside a step's card.
GAP, GAP_STEP, GAP_CARD = 14, 12, 8
#: The foot's height; a marker's size; the tick in a done marker; Copied's tick.
FOOT, MARKER, MARKER_TICK, COPY_TICK = 52, 20, 12, 14
#: The room kept above and below the current step's card when it's scrolled into view: its title shows over it.
SCROLL_MARGIN = 32
#: The check's interval (MG10), and how long Copy says Copied (MG11), in ms.
TICK_MS, COPIED_MS = 2000, 2000
#: What Open in VS Code hands the workspace's path to: None is Windows' "open" (``os.startfile``, in ``opener.py``). Tests
#: replace it, so nothing is started.
STARTER: Callable[[str], None] | None = None

#: Keep's question when the meeting has a Summary already (decision 1263; not drawn, so DocRepo's own confirmation).
SUMMARY_TITLE = "Use the record's abstract as the Summary?"
SUMMARY_TEXT = ("The meeting has a Summary already, so Keep left it as it is. The record's abstract can take its place.")
SUMMARY_YES, SUMMARY_NO = "Use the abstract", "Keep the Summary"


def _ask(parent: QWidget | None, title: str, text: str, yes: str, no: str) -> bool:
    return confirm.ask(parent, title, text, yes, no)


#: Asks Keep's question; tests replace it.
ASK: Callable[[QWidget | None, str, str, str, str], bool] = _ask


def guide_of(browse: BrowseWindow) -> GuideWindow | None:
    return getattr(browse, "meeting_guide", None)


def changed(browse: BrowseWindow, guide_too: bool = True) -> None:
    """What a step did, shown: the browse window drawn again, or marked to be, and an open guide read again (MG12), unless
    it's the guide that's reading."""
    if browse.isVisible():
        browse.refresh()
    else:
        browse.dirty = True
        browse.redraw_work()
    guide = guide_of(browse)
    if guide_too and guide is not None and guide.isVisible():
        guide.reread()
    workspace = getattr(browse, "meeting_workspace", None)
    if workspace is not None and workspace.isVisible():  # its cards, where each draft is (release 5.315)
        workspace.cards_changed()


def keep(browse: BrowseWindow, meeting_id: str, say: Callable[[str, bool], None] | None = None,
         parent: QWidget | None = None) -> meeting_steps.KeepOutcome:
    """Keep (decisions 1246, 1247 and 1263): the record checked again and kept, as ``meeting-keep`` keeps it; with a Summary
    on the meeting already, the owner is asked whether the abstract should take its place, and a yes uses the record just
    kept (``meeting_steps.use_abstract``), never Copilot's file read again. What it did is said by ``say`` (the guide's
    line), else on the browse window."""
    ctx = browse.ctx
    out = meeting_steps.keep_record(browse.conn, ctx.data_root, ctx.fs, ctx.settings, meeting_id, ctx.now(), model=browse.model())
    words, error = out.words, out.error
    if out.kept is not None:
        usage_count.step("meeting.keep")  # release 5.322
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


# ---- Read the record ----
class RecordView(QWidget):
    """meeting-reconcile's record as written, read-only, in a window of DocRepo's own (one, kept on the browse window)."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "meeting", "Record")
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
        self.setWindowTitle(window_title("meeting", "Record", title))
        self.words.setPlainText(text)


def read_it(browse: BrowseWindow, meeting_id: str, say: Callable[[str, bool], None] | None = None) -> RecordView | None:
    """Read the record: as meeting-reconcile wrote it, read from Copilot's folder and shown as plain text. What went wrong
    is said by ``say`` (the guide's line, release 5.292's rule), else on the browse window."""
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


# ---- the guide ----
def _label(text: str, name: str, rich: bool = False, wrap: bool = True) -> QLabel:
    out = QLabel(text, objectName=name)
    out.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    out.setWordWrap(wrap)
    return out


def _link(words: str, act: Callable[[], None], tip: str = "") -> QPushButton:
    """A quiet command, grey words (decision 844's links that are commands)."""
    out = QPushButton(words, objectName="link")
    out.setCursor(Qt.CursorShape.PointingHandCursor)
    if tip:
        out.setToolTip(tip)
    out.clicked.connect(lambda _=False: act())
    return out


def _again(line: str, agent: str) -> str:
    """A step's line without its "Have … write it again" sentence, which the card says over the command box instead."""
    return line.removesuffix(" " + meeting_steps.AGAIN.format(agent=agent)).strip()


class GuideWindow(QWidget):
    """Process with Copilot: see the module's notes."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "meeting", "Process with Copilot")
        self.setFixedWidth(WIDTH)
        self.meeting = ""
        #: What the window shows: where the run is, read last; the stamps it was read with; the last tick's.
        self.progress: Progress | None = None
        self.drawn: tuple | None = None
        self.last: tuple | None = None
        #: What Prepare did, while the guide is on the meeting (the done line's What's in it).
        self.prepared: mp.Prepared | None = None
        #: Prepare's Do again… opened the picks; What's in it opened the rows; the step Copy was pressed on.
        self.again = False
        self.whats_in = False
        self.copied_kind: str | None = None
        #: The picks as they were, kept across a redraw.
        self.picks: Picks | None = None
        self.kept_picks: tuple[str | None, str, bool] | None = None
        #: What the window said last (its line under the steps): the words, and whether they're an error.
        self.said_words: tuple[str, bool] | None = None
        #: The kind of error the last read failed with, so a failure that lasts is logged once.
        self.failing: str | None = None
        #: The normalize files (by digest) DocRepo tried to confirm and couldn't (MG3): not tried again at every check.
        self.not_confirmed: set[str] = set()
        #: The buttons the keys press: the current step's first (Enter), Copy and Close.
        self.default_button: QPushButton | None = None
        self.copy_button: QPushButton | None = None
        #: Each command's Copy as drawn, by what it copies (a step's kind, or ``mg.ONE_RUN``), and the first command's label;
        #: with the one-run's command offered first (release 5.319), the step's own command's label and Copy under it.
        self.copy_buttons: dict[str, QPushButton] = {}
        self.command_label: QLabel | None = None
        self.step_command_label: QLabel | None = None
        self.step_copy_button: QPushButton | None = None
        #: The review's caution line as drawn (release 5.319, decision 1566), None without one.
        self.changed_line: QLabel | None = None
        #: The current step's card as drawn, and whether it's to be scrolled into view at the next draw: on opening, and when
        #: the current step's kind changes, never while the owner types (after the pictures of 5.299).
        self.current_card: QFrame | None = None
        self.scroll_due = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.scroll = QScrollArea(objectName="mgScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        self.body: QWidget | None = None
        foot = QWidget(objectName="mgFoot")
        foot.setFixedHeight(FOOT)
        row = QHBoxLayout(foot)
        row.setContentsMargins(MARGINS[0], 0, MARGINS[2], 0)
        row.setSpacing(10)
        self.keys = _label("Enter: the current step · Esc closes", "mgKeys", wrap=False)
        row.addWidget(self.keys)
        row.addStretch(1)
        self.close_button = QPushButton("Close")
        self.close_button.setToolTip("Close Process with Copilot: nothing is lost, and it opens again on the step waiting (Esc)")
        self.close_button.clicked.connect(lambda _=False: self.close())
        row.addWidget(self.close_button)
        lay.addWidget(foot)
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.copied_timer = QTimer(self)
        self.copied_timer.setSingleShot(True)
        self.copied_timer.setInterval(COPIED_MS)
        self.copied_timer.timeout.connect(self._copy_again)

    # ---- reading ----
    def load(self, meeting_id: str) -> None:
        """The guide on a meeting: what it showed of another is let go, and the run read from its files."""
        if meeting_id != self.meeting:  # the last meeting's picks aren't kept for this one (after a separate review)
            self.picks = None
            self.meeting, self.prepared, self.again, self.whats_in = meeting_id, None, False, False
            self.copied_kind, self.kept_picks, self.said_words = None, None, None
            self.not_confirmed.clear()  # another meeting's files (after a separate review of 5.298)
            self.scroll_due = True
        t = self.browse.model().tasks.get(meeting_id)
        self.setWindowTitle(window_title("meeting", "Process with Copilot", t.title if t is not None else meeting_id))
        self.reread()

    def _stamps(self) -> tuple:
        ctx = self.browse.ctx
        try:  # each draft asked for from a task is watched too (release 5.300)
            requests = meeting_runs.watched_tasks(self.browse.conn, self.meeting) if self.meeting else ()
        except Exception:  # noqa: BLE001 - a stamp, never an exception in a Qt slot: the next read says what's wrong
            requests = ()
        return mg.stamps(ctx.data_root, ctx.settings.copilot_folder, self.meeting, requests)

    def _may_confirm(self, found: Progress | None) -> bool:
        """Whether DocRepo may confirm the speaker map now (MG3): it clears the gate, DocRepo hasn't failed to confirm
        this file while the guide's been open, and the guide is on the screen, never hidden or minimised (after a separate
        review of 5.298)."""
        return (found is not None and found.clears and found.run is not None and found.run.digest not in self.not_confirmed
                and self.isVisible() and not self.isMinimized())

    def reread(self) -> None:
        """Read where the run is (``meeting_guide.progress``) and draw it again. A run that can't be read is the caution
        line, with the error's kind, and isn't kept: the next check tries again (4a). The speaker map is confirmed by
        DocRepo only while the guide is on the screen (``_may_confirm``)."""
        ctx = self.browse.ctx
        self.drawn = self.last = self._stamps()
        error: Exception | None = None
        said: tuple[str, bool] | None = None
        try:
            found = mg.progress(self.browse.conn, ctx.data_root, ctx.settings, self.browse.model(), self.meeting,
                                ctx.now().date())
            if self._may_confirm(found):
                said = self._confirm(found)  # MG3: nothing needs the owner, so DocRepo confirms it
                self.drawn = self.last = self._stamps()
                found = mg.progress(self.browse.conn, ctx.data_root, ctx.settings, self.browse.model(), self.meeting,
                                    ctx.now().date())
            if found.again_done:  # the step done again (release 5.313): its new file is in, so its mark goes
                mg.clear_again(self.browse.conn, self.meeting)
        except Exception as e:  # noqa: BLE001 - a run that can't be read is the guide's caution line, never a crash
            if self.failing != type(e).__name__:  # logged once, not at every check while it lasts
                log.exception("Process with Copilot: %s's run couldn't be read", self.meeting)
            found, error, self.drawn = None, e, None
        self.failing = type(error).__name__ if error is not None else None
        was = self.progress.current if self.progress is not None else None
        before = was.kind if was is not None else None
        self.progress = found
        current = found.current if found is not None else None
        now = current.kind if current is not None else None
        if now == before and was is not None and current is not None and current.title != was.title:
            self.scroll_due = True  # the same step in its next state: its card in view
        if now != before:  # the step changed: Copied's line, the opened parts and the window's line are the last step's
            self.copied_kind, self.whats_in, self.said_words = None, False, None
            self.scroll_due = True
            if now != mg.PREPARE:
                self.again = False
        if said is not None:
            self.said_words = said
        self.draw(error)

    def _confirm(self, found: Progress) -> tuple[str, bool] | None:
        """DocRepo confirms meeting-normalize's file as proposed, nothing in it needing the owner (MG3, decision 1422): what
        ``kb meeting --confirm-as-proposed`` keeps, no spelling added. One it can't confirm isn't tried again while the
        guide is open, and the guide's line says why; a pack that couldn't be made again is said in red too."""
        ctx, run = self.browse.ctx, found.run
        assert run is not None
        try:
            out = meeting_steps.confirm_by_docrepo(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, run, ctx.now())
        except (ValueError, OSError) as e:
            self.not_confirmed.add(run.digest)
            log.warning("Process with Copilot: %s's speaker map couldn't be confirmed by DocRepo: %s", self.meeting,
                        type(e).__name__)
            why = str(e).rstrip(".") if isinstance(e, ValueError) else (
                f"the confirmation couldn't be written ({type(e).__name__})")
            return f"DocRepo couldn't confirm the speaker map: {why}. Confirm… opens it.", True
        changed(self.browse, guide_too=False)
        return (" ".join(out.problems), True) if out.problems else None

    def tick(self) -> None:
        """The check (MG10): a stamp that changed waits a tick; two alike that differ from what's drawn read again."""
        if not self.isVisible() or self.isMinimized() or not self.meeting:
            return
        now = self._stamps()
        if now != self.last:
            self.last = now
            return
        if now != self.drawn:
            self.reread()

    def check_now(self) -> None:
        """On coming back to the window (MG10): read again at once when anything changed since it was drawn, or when the
        speaker map, read while the guide was hidden or minimised, may be confirmed now."""
        if self.meeting and (self._stamps() != self.drawn or self._may_confirm(self.progress)):
            self.reread()

    # ---- drawing ----
    def draw(self, error: Exception | None = None) -> None:
        """The head, the watch line or a caution line, the steps and the window's line, drawn again from ``progress``."""
        if self.picks is not None:
            self.kept_picks = (self.picks.picked_transcript(), self.picks.picked_tier(), self.picks.tier_touched)
        self.picks, self.default_button, self.copy_button = None, None, None
        self.copy_buttons, self.command_label, self.step_command_label, self.step_copy_button = {}, None, None, None
        self.changed_line = None
        self.current_card = None
        kept = self.scroll.verticalScrollBar().value()  # a body drawn afresh starts at the top: kept, unless it's due
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.body = QWidget(objectName="mgBody")
        v = QVBoxLayout(self.body)
        v.setContentsMargins(*MARGINS)
        v.setSpacing(GAP)
        p = self.progress
        v.addLayout(self._head(p))
        if error is not None or p is None:  # the meeting's files not read (4a): under the watch line, F5 to try again
            v.addWidget(_label(mg.WATCH, "mgWatch"))
            v.addWidget(self._caution(meeting_steps.ERROR_TITLE, mg.ERROR_LINE, (type(error).__name__,) if error else (), []))
        else:
            if not p.folder:
                v.addWidget(self._caution("", mg.FOLDER_UNSET, (), [("Settings…", self.open_settings,
                                                                     "Open Settings at Files and prompts, where Copilot's folder is set")]))
            elif not p.reachable:
                v.addWidget(self._caution("", mg.FOLDER_GONE, (), []))
            elif not p.workspace_knows:
                v.addWidget(self._caution("", mg.PREPARE_AGAIN, (), []))
            elif p.pack is not None and not p.finished:
                v.addWidget(_label(mg.WATCH, "mgWatch"))
            shown = p.shown()
            steps = QVBoxLayout()
            steps.setSpacing(0)
            for i, step in enumerate(shown, 1):
                steps.addWidget(self._step(i, step, i == len(shown)))
            v.addLayout(steps)
        self.said = _label("", "mgSaid")
        self.said.setVisible(False)
        v.addWidget(self.said)
        if self.said_words is not None:
            self._show_said(*self.said_words)
        v.addStretch(1)
        self.scroll.setWidget(self.body)
        if self.default_button is None:
            self.default_button = self.close_button
        self.close_button.setObjectName("primary" if self.default_button is self.close_button else "")
        repolish(self.close_button)
        self.fit()
        if self.scroll_due and self.current_card is not None:
            QTimer.singleShot(0, self._show_card)  # once the body's laid out at the window's height
        elif kept:
            QTimer.singleShot(0, self, lambda: self._scroll_back(kept))  # drawn again on the same step: no jump
        self.scroll_due = False
        if self.picks is not None:
            self.picks.focus_first()
        elif self.isVisible():
            self.default_button.setFocus()

    def _scroll_back(self, kept: int) -> None:
        """Where the steps were scrolled before the body was drawn again on the same step (F5, Copy's line, a file
        rewritten), as far as the new body goes (after the pictures of 5.299: any redraw went back to the top)."""
        bar = self.scroll.verticalScrollBar()
        bar.setValue(min(kept, bar.maximum()))

    def _show_card(self) -> None:
        """The current step's card scrolled into view, its title over it: all of it when it fits, else its top, so its
        first lines and button show (after the pictures of 5.299: step 7's ask began below the foot). The card drawn
        last, when the body was drawn again before this ran."""
        card = self.current_card
        if card is None or self.body is None:
            return
        try:
            self.body.layout().activate()
            self.scroll.ensureWidgetVisible(card, 0, SCROLL_MARGIN)
            bar = self.scroll.verticalScrollBar()
            top = card.mapTo(self.body, QPoint(0, 0)).y() - SCROLL_MARGIN
            if top < bar.value():
                bar.setValue(max(0, top))
        except RuntimeError:  # drawn again since: that draw scrolls, if it's due
            return

    def _head(self, p: Progress | None) -> QVBoxLayout:
        head = QVBoxLayout()
        head.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        done = p is not None and p.finished
        if done:
            tick = QLabel()
            tick.setPixmap(icons.tinted("tick", tokens.colour("success"), 18, self.devicePixelRatioF()))
            top.addWidget(tick)
        self.title_label = _label("Process with Copilot · Done" if done else "Process with Copilot", "mgTitle", wrap=False)
        top.addWidget(self.title_label)
        top.addStretch(1)
        head.addLayout(top)
        t = self.browse.model().tasks.get(self.meeting)
        name = escape(t.title if t is not None else self.meeting)
        if p is not None and p.pack is not None:
            lead = f"<b>{name}</b> · {escape(p.pack.source_words())}"
        else:
            lead = f"<b>{name}.</b> {escape(mg.LEAD_UNPREPARED)}"
        self.lead = _label(lead, "mgLead", rich=True)
        head.addWidget(self.lead)
        return head

    def _caution(self, head: str, line: str, codes: tuple[str, ...], buttons: list[tuple[str, Callable[[], None], str]]) -> QFrame:
        """A caution line: Copilot's folder not set (MG19), or the meeting's files not read (4a)."""
        box = QFrame(objectName="mgCaution")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        if head:
            lay.addWidget(_label(head, "mgCautionHead"))
        self.caution_line = _label(line, "mgLine")
        lay.addWidget(self.caution_line)
        if codes:
            lay.addWidget(_label(" · ".join(codes), "mgCode"))
        if buttons:
            row = QHBoxLayout()
            row.setSpacing(10)
            for words, act, tip in buttons:
                row.addWidget(_link(words, act, tip))
            row.addStretch(1)
            lay.addLayout(row)
        return box

    def _step(self, number: int, step: Step, last: bool) -> QWidget:
        """One step: its marker on the rail, its title, and its done line or its card."""
        row = QWidget(objectName="mgStep")
        row.setProperty("kind", step.kind)
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(0)
        marker = QLabel(objectName="mgMarker")
        marker.setFixedSize(MARKER, MARKER)
        marker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        marker.setProperty("state", step.state)
        if step.state == mg.DONE:
            marker.setPixmap(icons.tinted("tick", tokens.colour("content"), MARKER_TICK, self.devicePixelRatioF()))
        elif step.state == mg.NOT_NEEDED:  # MG2: a dash, on a dashed edge
            marker.setText("\u2013")
        else:
            marker.setText(str(number))
        left.addWidget(marker, 0, Qt.AlignmentFlag.AlignHCenter)
        if not last:
            rail = QFrame(objectName="mgRail")
            rail.setFixedWidth(2)
            rail.setMinimumHeight(GAP_STEP)
            left.addWidget(rail, 1, Qt.AlignmentFlag.AlignHCenter)
        else:
            left.addStretch(1)
        h.addLayout(left)
        right = QVBoxLayout()
        right.setContentsMargins(0, 1, 0, 0 if last else GAP_STEP)
        right.setSpacing(4)
        title = _label(step.title, "mgStepTitle")
        title.setProperty("state", step.state)
        right.addWidget(title)
        if step.state == mg.DONE:
            link = self._back_link(step)
            if link is not None:
                line = QHBoxLayout()
                line.setSpacing(10)
                line.addWidget(_label(step.done, "mgDone"), 1)
                line.addWidget(link, 0, Qt.AlignmentFlag.AlignTop)
                right.addLayout(line)
            else:
                right.addWidget(_label(step.done, "mgDone"))
            if step.kind == mg.PREPARE:
                self._prepared(right)
            elif step.kind == mg.PACK_OUT:
                self._packed(right)
        elif step.state == mg.CURRENT:
            self.current_card = self._card(step)
            right.addWidget(self.current_card)
        h.addLayout(right, 1)
        return row

    # ---- going back a step (release 5.313, decisions 1505 to 1508) ----
    def _back_link(self, step: Step) -> QPushButton | None:
        """The link beside a done step's line: Do again… on the agents' steps and the speaker map (Prepare's and Pack out's
        sit with their own links), and Undo… on a review that's settled, while what it made is kept."""
        if step.kind in (*mg.CAN_MARK, mg.SPEAKERS):
            return _link(mg.DO_AGAIN, lambda k=step.kind: self.do_again(k), mg.AGAIN_TIPS[step.kind])
        p = self.progress
        if step.kind == mg.REVIEW and p is not None and p.settled is not None:
            return _link(mg.UNDO, self.undo_settle, f"Can't be undone: {p.blocked[0]}" if p.blocked else mg.UNDO_TIP)
        return None

    def do_again(self, kind: str) -> None:
        """Do again… (1505): Prepare's picks, the Confirm window on what was confirmed last, or an agent's step made the
        current one until its file is written again. Once tasks were made from the meeting, the owner is asked first."""
        ctx = self.browse.ctx
        go, said = self._ask_first()
        if not go:
            return
        usage_count.step("meeting.again")  # release 5.322
        if kind == mg.PREPARE:
            self.prepare_again()
        elif kind == mg.SPEAKERS:
            self.open_confirm()
        else:
            mg.mark_again(self.browse.conn, ctx.settings, self.meeting, kind, ctx.now())
            self.reread()
        if said is not None:
            self.say_in_view(*said)  # the Undo's words, after moving back

    def _ask_first(self) -> tuple[bool, tuple[str, bool] | None]:
        """Going back once tasks were made (1506): Undo the tasks first, Go on or Cancel, on Cancel. Whether to go back,
        and what an Undo said."""
        from docrepo.ui import meeting_workspace

        made = mg.made_before(self.browse.conn, self.browse.ctx.data_root, self.browse.model(), self.meeting)
        if made is None:
            return True, None
        answer = confirm.choose(self, mg.AGAIN_TITLE, made.words(),
                                confirm.Verbs(mg.GO_ON, "Cancel", other=mg.UNDO_FIRST if made.undo else ""), confirm.NO)
        if answer == confirm.YES:
            return True, None
        if answer != confirm.OTHER:
            return False, None
        said: list[tuple[str, bool]] = []
        for settled in made.undo:
            if meeting_workspace.undo_settled(self.browse, settled, self, lambda w, e: said.append((w, e)), sure=True) is None:
                self.say_in_view(*said[-1])
                return False, None
        return True, (" ".join(w for w, _ in said), any(e for _, e in said))

    def cancel_step(self) -> None:
        """Cancel on a step being done again: the file it had stands, and the run goes on from where it was."""
        mg.clear_again(self.browse.conn, self.meeting)
        self.reread()

    def undo_settle(self) -> None:
        """Undo… on the settled line (1507), by the meeting workspace's own path."""
        from docrepo.ui import meeting_workspace

        p = self.progress
        if p is not None and p.settled is not None:
            meeting_workspace.undo_settled(self.browse, p.settled, self, self.say_in_view)

    # ---- step 1: Prepare ----
    def _prepared(self, into: QVBoxLayout) -> None:
        """Prepare's done line's links (MG18): Do again…, Copy pack path, What's in it; the notes-only line; the
        pack's remarks; and the picks again, or the rows, when opened."""
        p = self.progress
        assert p is not None and p.pack is not None
        if p.pack.mode == mg.NOTES_ONLY:
            into.addWidget(_label(mg.NOTES_ONLY_LINE, "mgNote"))
        if self.prepared is not None:
            for remark in self.prepared.remarks:
                said = _label(breakable(remark), "prepRemark")
                said.setProperty("tone", "caution" if remark.startswith(mp.REMARKS[-1]) else "")
                into.addWidget(said)
        if self.again:
            into.addWidget(self._picks(again=True))
            return
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_link(mg.DO_AGAIN, lambda: self.do_again(mg.PREPARE), mg.AGAIN_TIPS[mg.PREPARE]))
        row.addWidget(_link("Copy pack path", self.copy_path, "Copy the pack's folder"))
        row.addWidget(_link("What's in it", self.toggle_whats_in, "What the pack holds, counts only"))
        row.addStretch(1)
        into.addLayout(row)
        if self.whats_in:
            into.addLayout(self._rows())

    def _rows(self) -> QGridLayout:
        """What's in it: Prepare's rows when the guide prepared the pack, else the pack's own facts from ``meeting.md``."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1, 1)
        rows = self.prepared.rows if self.prepared is not None else mg.pack_rows(self.browse.ctx.data_root, self.meeting)
        for i, (name, words) in enumerate(rows):
            grid.addWidget(_label(name, "prepKey", wrap=False), i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(_label(breakable(words), "prepValue"), i, 1)
        return grid

    def _picks(self, again: bool = False) -> Picks:
        w, m = self.browse, self.browse.model()
        picks = Picks(w, self.meeting, mp.choices(m, w.ctx.data_root, self.meeting), mp.has_notes(m, self.meeting),
                      w.ctx.now().date(), again=again)
        if self.kept_picks is not None:
            picks.pick(*self.kept_picks)
        picks.go.clicked.connect(lambda _=False: self.run_prepare())
        if picks.cancel is not None:
            picks.cancel.clicked.connect(lambda _=False: self.cancel_again())
        self.picks = picks
        self.default_button = picks.go
        return picks

    def run_prepare(self) -> None:
        """Prepare (decision 1261): the pack written; the guide reads its files again and moves on to step 2."""
        if self.picks is None:
            return
        done = self.picks.run()
        if done is None:
            self.fit()
            return
        self.prepared, self.again, self.kept_picks = done, False, None
        self.reread()
        self.say(f"Prepared the pack: {done.pack.folder.name}.")  # after moving on, so step 2 keeps it

    def prepare_again(self) -> None:
        self.again = True
        self.draw()

    def cancel_again(self) -> None:
        self.again, self.kept_picks = False, None
        self.draw()

    def toggle_whats_in(self) -> None:
        self.whats_in = not self.whats_in
        self.draw()

    def copy_path(self) -> None:
        """Copy pack path: the pack's folder, as it is, on the clipboard."""
        folder = mg.pack_path(self.browse.ctx.data_root, self.meeting).parent
        QGuiApplication.clipboard().setText(str(folder))
        self.say(f"Copied the pack's folder: {folder.name}.")

    # ---- the current step's card ----
    def _card(self, step: Step) -> QFrame:
        card = QFrame(objectName="mgCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(GAP_CARD)
        if step.kind == mg.PREPARE:
            lay.addWidget(self._picks())
        elif step.kind == mg.NORMALIZE and step.title == mg.NO_SPEAKERS:
            self._no_speakers(lay, step)
        elif step.kind in (mg.NORMALIZE, mg.EXTRACT):
            if step.line:
                lay.addWidget(_label(step.line, "mgLine"))
            self._command(lay, step.kind, step.lead or mg.LEADS[step.kind], waiting=True, one_run=step.one_run)
        elif step.kind == mg.SPEAKERS:
            self._speakers(card, lay, step)
        elif step.kind == mg.RECONCILE:
            self._reconcile(card, lay, step)
        elif step.kind == mg.REVIEW:
            self._review(card, lay)
        elif step.kind == mg.PACK_OUT:
            self._pack_out(lay, step)
        if step.again:
            row = QHBoxLayout()
            row.addWidget(_link("Cancel", self.cancel_step, "Keep the file this step had, and go on from where the run was"))
            row.addStretch(1)
            lay.addLayout(row)
        return card

    def _no_speakers(self, lay: QVBoxLayout, step: Step) -> None:
        """No speaker map to make (MG2, board 7): the line; for a text that reads like a summary, its line, Use it as
        written first, then meeting-normalize's command alone; for a recording with no labels, the command first, as step
        2's, and Use it as written under it."""
        p = self.progress
        assert p is not None and p.pack is not None
        lay.addWidget(_label(step.line, "mgLine"))
        if p.pack.summary:
            lay.addWidget(_label(mg.SUMMARY_SAID, "mgLine"))
            self._as_written(lay, first=True)
            self._command(lay, mg.NORMALIZE, mg.NORMALIZE_INSTEAD, brief=True)
        else:
            # With the one-run's command first (release 5.319), meeting-normalize's is the other way, said as board 7 says it.
            self._command(lay, mg.NORMALIZE, step.lead or mg.NORMALIZE_FIRST, waiting=True, one_run=step.one_run,
                          own_lead=mg.NORMALIZE_INSTEAD)
            self._as_written(lay, first=False)

    def _as_written(self, lay: QVBoxLayout, first: bool) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        go = QPushButton(mg.USE_AS_WRITTEN, objectName="primary" if first else "")
        go.setToolTip("Use the transcript as it is: no speaker map and no corrections, then meeting-extract"
                      + (" (Enter)" if first else ""))
        go.clicked.connect(lambda _=False: self.use_as_written())
        row.addWidget(go)
        if not first:
            row.addWidget(_label(mg.AS_WRITTEN_NOTE, "mgNote"), 1)
        row.addStretch(1)
        lay.addLayout(row)
        if first and self.default_button is None:  # Prepare's picks, open above, keep Enter
            self.default_button = go

    def _command_box(self, lay: QVBoxLayout, kind: str, small: bool = False) -> tuple[QLabel, QPushButton]:
        """One command in its box with its Copy, and Copied's line under it once it was copied: ``kind`` is a step's, or
        ``mg.ONE_RUN`` for meeting-process's. ``small`` (release 5.319) is the step's own command under the one-run's: its
        words a size down, its Copy never the primary. Returns the command's label and its Copy."""
        agent = mg.AGENTS[kind]
        row = QHBoxLayout()
        row.setSpacing(8)
        box = QFrame(objectName="mgCommand")
        box.setFixedHeight(tokens.FIELD)
        inside = QHBoxLayout(box)
        inside.setContentsMargins(10, 0, 10, 0)
        label = _label(mg.command(agent, self.meeting), "mgCommandSmall" if small else "mgCommandText", wrap=False)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inside.addWidget(label)
        row.addWidget(box, 1)
        first = self.default_button is None and not small
        copy = QPushButton("Copy", objectName="primary" if first else "")
        self._copy_look(copy, False)
        copy.setToolTip("Copy the command, to paste into a new chat in VS Code" + (" (Enter)" if first else ""))
        copy.clicked.connect(lambda _=False, a=agent, k=kind: self.copy_command(a, k))
        row.addWidget(copy)
        lay.addLayout(row)
        self.copy_buttons[kind] = copy
        if first:
            self.default_button = copy
        if self.copied_kind == kind:
            if self.copied_timer.isActive():
                self._copy_look(copy, True)
            lay.addWidget(_label(mg.COPIED, "mgNote"))
        return label, copy

    def _command(self, lay: QVBoxLayout, kind: str, lead: str, waiting: bool = False, brief: bool = False,
                 one_run: bool = False, own_lead: str = mg.STEP_BY_STEP) -> None:
        """An agent's command (MG11): the lead, the box with Copy, Copied's line, Open in VS Code, the line for when VS
        Code offers no prompt file, and what DocRepo waits for; ``brief``, the lead and the box with Copy alone (MG2's
        other way, as board 7 draws it). ``one_run`` (release 5.319, decision 1567): meeting-process's command is the box's,
        under its own lead, and the step's own command is under it, smaller, after "Or step by step:" (``own_lead``), with
        its own Copy; the line for when VS Code offers no prompt file is then meeting-process's."""
        agent = mg.AGENTS[mg.ONE_RUN if one_run else kind]
        lay.addWidget(_label(mg.ONE_RUN_LEAD if one_run else lead, "mgLine"))
        self.command_label, self.copy_button = self._command_box(lay, mg.ONE_RUN if one_run else kind)
        if one_run:
            lay.addWidget(_label(own_lead, "mgNote"))
            self.step_command_label, self.step_copy_button = self._command_box(lay, kind, small=True)
        if brief:
            return
        code = QHBoxLayout()
        code.setSpacing(8)
        open_code = QPushButton(icons.icon("open"), "Open in VS Code")
        open_code.setToolTip(f"Open {agent_files.WORKSPACE_FILE}, which VS Code opens with the agents")
        open_code.clicked.connect(lambda _=False: self.open_in_code())
        code.addWidget(open_code)
        code.addWidget(_label(f"opens {agent_files.WORKSPACE_FILE}", "mgNote", wrap=False))
        code.addStretch(1)
        lay.addLayout(code)
        fallback = QHBoxLayout()
        fallback.setSpacing(4)
        fallback.addWidget(_label(mg.fallback_words(agent, self.meeting), "mgNote"), 1)
        fallback.addWidget(_link(f"Copy {self.meeting}", self.copy_id, "Copy the meeting's ID alone"), 0,
                           Qt.AlignmentFlag.AlignTop)
        lay.addLayout(fallback)
        if waiting:
            lay.addWidget(_label(mg.waiting_words(kind, self.meeting), "mgNote"))

    def _cant_use(self, card: QFrame, lay: QVBoxLayout, file: meeting_steps.Step, agent: str,
                  details: tuple[str, Callable[[], None], str]) -> None:
        """A file that can't be used: the caution ground, its reason and codes, a way to see more, and the agent's command
        to write it again."""
        card.setProperty("tone", "caution")
        lay.addWidget(_label(_again(file.line, agent), "mgLine"))
        if file.codes:
            lay.addWidget(_label(" · ".join(file.codes), "mgCode"))
        row = QHBoxLayout()
        row.addWidget(_link(*details))
        row.addStretch(1)
        lay.addLayout(row)

    def _speakers(self, card: QFrame, lay: QVBoxLayout, step: Step) -> None:
        """The speaker map (step 3): Speaker map ready, what needs the owner (MG3), and Confirm…; or a file that can't be
        used or read."""
        file = step.file
        assert file is not None
        if file.usable:
            lay.addWidget(_label(file.line, "mgLine"))
            p = self.progress
            if p is not None and p.needs:
                lay.addWidget(_label(meeting_steps.needs_words(p.needs), "mgLine"))
            row = QHBoxLayout()
            go = QPushButton("Confirm…", objectName="primary")
            go.setToolTip("Open the Confirm window on meeting-normalize's file (Enter)")
            go.clicked.connect(lambda _=False: self.open_confirm())
            row.addWidget(go)
            row.addStretch(1)
            lay.addLayout(row)
            if self.default_button is None:  # Prepare's picks, open above, keep Enter (after a separate review)
                self.default_button = go
            return
        self._cant_use(card, lay, file, "meeting-normalize",
                       ("Details…", self.open_confirm, "Open the Confirm window, which says what the check found"))
        self._command(lay, mg.NORMALIZE, mg.AGAIN[mg.NORMALIZE])

    def _reconcile(self, card: QFrame, lay: QVBoxLayout, step: Step) -> None:
        """meeting-reconcile's step (step 5): its command, or a record that can't be kept, with Read it."""
        if step.file is not None:
            self._cant_use(card, lay, step.file, "meeting-reconcile",
                           ("Read it", self.read_record, "The record as meeting-reconcile wrote it, read-only"))
            self._command(lay, mg.RECONCILE, mg.AGAIN[mg.RECONCILE])
            return
        if step.line:
            lay.addWidget(_label(step.line, "mgLine"))
        self._command(lay, mg.RECONCILE, step.lead or mg.LEADS[mg.RECONCILE], waiting=True, one_run=step.one_run)

    def _review(self, card: QFrame, lay: QVBoxLayout) -> None:
        """The review (step 6, MG1): the record's line and the proposals', Read the record and Keep and settle…; Settle…
        once kept; Keep alone with proposals that can't be used, and meeting-reconcile's command."""
        p = self.progress
        assert p is not None and p.review is not None
        r = p.review
        for line in mg.review_lines(p, self.browse.ctx.now().date()):
            lay.addWidget(_label(line, "mgLine"))
        caution = mg.changed_words(p)  # release 5.319, decision 1566: the speaker map changed after the record was written
        if caution:
            card.setProperty("tone", "caution")
            self.changed_line = _label(caution, "mgLine")
            lay.addWidget(self.changed_line)
        usable = r.proposals is not None and r.proposals.usable and not r.settled  # settled before a later record: Keep
        row = QHBoxLayout()
        row.setSpacing(8)
        if r.record is not None:
            read = QPushButton("Read the record")
            read.setToolTip("The record as meeting-reconcile wrote it, read-only")
            read.clicked.connect(lambda _=False: self.read_record())
            row.addWidget(read)
            go = QPushButton("Keep and settle…" if usable else "Keep", objectName="primary")
            go.setToolTip("Keep the record on the meeting, marked AI, then open the meeting workspace (Enter)" if usable
                          else "Keep the record on the meeting, marked AI (Enter)")
            go.clicked.connect(lambda _=False: self.keep_and_settle())
        else:
            go = QPushButton("Settle…", objectName="primary")
            go.setToolTip("Open the meeting workspace: screen what it proposes, and make the tasks (Enter)")
            go.clicked.connect(lambda _=False: self.open_settle())
            go.setEnabled(usable)
        row.addStretch(1)
        row.addWidget(go)
        lay.addLayout(row)
        if self.default_button is None:  # Prepare's picks, open above, keep Enter (after a separate review)
            self.default_button = go
        if r.record is not None and usable:
            lay.addWidget(_label(mg.KEEP_NOTE, "mgNote"))
        if r.proposals is not None and not r.proposals.usable:
            card.setProperty("tone", "caution")
            if r.proposals.codes:
                lay.addWidget(_label(" · ".join(r.proposals.codes), "mgCode"))
            self._command(lay, mg.RECONCILE, mg.AGAIN[mg.RECONCILE])
        elif caution:  # Keep stays, above; meeting-reconcile's command writes the record again
            self._command(lay, mg.RECONCILE, mg.CHANGED_LEAD)

    # ---- step 7: Pack out (release 5.299, PO9; one line since release 5.315, decision 1533) ----
    def _pack_out(self, lay: QVBoxLayout, step: Step) -> None:
        """Pack out: how many of the workspace's cards are done, Open the workspace, and Done with this meeting."""
        p = self.progress
        assert p is not None and p.board is not None
        lay.addWidget(_label(step.line, "mgLine"))
        if p.board.blocked:
            lay.addWidget(_label(p.board.blocked, "mgNote"))
        row = QHBoxLayout()
        row.setSpacing(14)
        go = QPushButton(mg.OPEN_WORKSPACE, objectName="primary" if self.default_button is None else "")
        go.setToolTip(f"{mg.OPEN_TIP} (Enter)")
        go.clicked.connect(lambda _=False: self.open_execute())
        row.addWidget(go)
        row.addWidget(_link(mg.DONE_WITH, self.done_with, mg.DONE_WITH_TIP))
        row.addStretch(1)
        lay.addLayout(row)
        if self.default_button is None:
            self.default_button = go

    def _packed(self, into: QVBoxLayout) -> None:
        """Step 7 done: the workspace again, for a card more or a draft written again."""
        row = QHBoxLayout()
        row.addWidget(_link(mg.OPEN_WORKSPACE, self.open_execute, mg.OPEN_TIP))
        row.addStretch(1)
        into.addLayout(row)

    def open_execute(self) -> None:
        from docrepo.ui import meeting_workspace  # the window imports this module's ``changed``

        meeting_workspace.open_workspace(self.browse, self.meeting, meeting_workspace.EXECUTE)

    def done_with(self) -> None:
        """Done with this meeting: packed out, whatever is still in Execute."""
        p = self.progress
        if p is None or p.board is None or p.board.path is None:
            return
        meeting_runs.done_with(self.browse.conn, p.board, self.browse.ctx.now())
        changed(self.browse)
        self.say("Done with this meeting. Move a task into Execute to write something more.")

    # ---- what the buttons do ----
    def copy_command(self, agent: str, kind: str) -> None:
        """Copy (MG11): exactly the command on the clipboard; Copied with a tick for 2 s; the line under the box until the
        step changes."""
        QGuiApplication.clipboard().setText(mg.command(agent, self.meeting))
        usage_count.step("meeting.copy_command")  # release 5.322
        first = self.copied_kind != kind
        self.copied_kind = kind
        self.copied_timer.start()
        if first:
            self.draw()  # Copied's line under the box
        elif kind in self.copy_buttons:
            self._copy_look(self.copy_buttons[kind], True)

    @staticmethod
    def _copy_look(button: QPushButton, copied: bool) -> None:
        """Copy, or Copied with a tick (MG11), its icon in the primary button's colour when it's the primary."""
        colour = tokens.colour("on_accent") if button.objectName() == "primary" else None
        button.setText("Copied" if copied else "Copy")
        button.setIcon(icons.icon("tick" if copied else "copy", colour))

    def _copy_again(self) -> None:
        """Copied's 2 s are up: Copy again. Its line under the box stays until the step changes."""
        for button in self.copy_buttons.values():
            self._copy_look(button, False)

    def copy_id(self) -> None:
        """Copy T000123: the meeting's ID alone, for an agent picked by hand."""
        QGuiApplication.clipboard().setText(self.meeting)
        self.say(f"Copied {self.meeting}. Pick the agent in VS Code's chat, then paste it and Enter.")

    def open_in_code(self) -> None:
        """Open in VS Code (decision 1261): the agents' workspace, through ``opener.start_workspace``, on this click only."""
        problem = opener.start_workspace(self.browse.ctx.data_root, STARTER)
        self.say(problem or f"Opening {agent_files.WORKSPACE_FILE}.", bool(problem))

    def use_as_written(self) -> None:
        """Use it as written (MG2): the transcript confirmed as it is, with no speaker map; the guide reads again and moves on
        to meeting-extract. What went wrong is said on the guide's line."""
        p, ctx = self.progress, self.browse.ctx
        if p is None or p.pack is None or p.pack.transcript is None:
            return
        try:
            out = meeting_steps.skip_normalize(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, self.meeting,
                                               p.pack.transcript, ctx.now())
        except (PackError, ValueError) as e:
            self.say(str(e), True)
            return
        except OSError as e:
            self.say(f"The confirmation couldn't be written ({type(e).__name__}).", True)
            return
        usage_count.step("meeting.as_written")  # release 5.322
        mg.clear_again(self.browse.conn, self.meeting)  # step 2 done again, this way (release 5.313)
        changed(self.browse)
        if out.problems:
            self.say(" ".join(out.problems), True)
        else:
            self.say(f"Used {p.pack.transcript} as written: meeting-extract is next.")

    def open_confirm(self) -> None:
        from docrepo.ui import meeting_confirm  # the window imports this module's ``changed``

        meeting_confirm.open_confirm(self.browse, self.meeting)

    def open_settle(self) -> None:
        from docrepo.ui import meeting_workspace  # the window imports this module's ``changed``

        meeting_workspace.open_workspace(self.browse, self.meeting)

    def read_record(self) -> None:
        read_it(self.browse, self.meeting, self.say)

    def keep_and_settle(self) -> None:
        """Keep and settle… (MG1): the record kept as Keep keeps it, Keep's Summary question first when there's a Summary;
        then, with proposals to settle, the meeting workspace."""
        p = self.progress
        usable = p is not None and p.review is not None and p.review.proposals is not None and p.review.proposals.usable
        out = keep(self.browse, self.meeting, self.say, self)
        if out.kept is not None and usable:
            self.open_settle()

    def open_settings(self) -> None:
        """Settings…: Settings at Files and prompts, where Copilot's folder is set (MG19)."""
        b = self.browse
        b.show_browse("settings")
        b.settings_view.show_files()
        bring_to_front(b)

    # ---- the window's line ----
    def say(self, words: str, error: bool = False) -> None:
        """What a button did, said on the guide's own line (red for an error), not the browse window's."""
        self.said_words = (words, error)
        self._show_said(words, error)
        self.fit()

    def say_in_view(self, words: str, error: bool = False) -> None:
        """``say``, the line scrolled into view: for a link high in the steps, whose line may be under a tall card (Undo…'s
        refusal under Pack out's, in the pictures of 5.313)."""
        self.say(words, error)
        QTimer.singleShot(0, self, lambda: self._show_line())

    def _show_line(self) -> None:
        self.scroll.ensureWidgetVisible(self.said, 0, SCROLL_MARGIN)

    def _show_said(self, words: str, error: bool) -> None:
        self.said.setText(words)
        self.said.setProperty("error", error)
        repolish(self.said)
        self.said.setVisible(bool(words))

    # ---- size and place ----
    def fit(self) -> None:
        """The window's height for what's in it at its width, up to ``MAX_HEIGHT``, its steps scrolling past that."""
        if self.body is None:
            return
        # A body drawn afresh isn't polished yet: its style sheet's fonts and margins are applied first, so the words are
        # measured as they'll be drawn (else a card's wrapped lines are counted short and the last step is cut off).
        for widget in (self.body, *self.body.findChildren(QWidget)):
            widget.ensurePolished()
        lay = self.body.layout()
        lay.invalidate()
        lay.activate()
        inner = WIDTH
        h = lay.totalHeightForWidth(inner) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        # What fits needs no scroll bar, so none is shown: else one shown while the window was another height stays, the
        # words narrower beside it wrap longer, and the last step is cut off at the foot.
        fits = h + FOOT <= MAX_HEIGHT
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if fits
                                               else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFixedHeight(min(MAX_HEIGHT, h + FOOT))

    def place(self, over: QWidget | None) -> None:
        """Centred on the window it was opened from, else on the screen."""
        if over is not None and over.isVisible():
            centre = over.frameGeometry().center()
        else:
            screen = QGuiApplication.primaryScreen()
            centre = screen.availableGeometry().center() if screen is not None else self.rect().center()
        self.move(centre.x() - self.width() // 2, centre.y() - self.height() // 2)

    # ---- Qt's ----
    def showEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt's name
        self.timer.stop()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        self.timer.stop()
        self.copied_timer.stop()
        self.not_confirmed.clear()  # opened again, DocRepo tries again (after a separate review of 5.298)
        super().closeEvent(e)

    def changeEvent(self, e) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.check_now()

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        """Enter is the current step's first button, Esc closes, F5 reads again (MG20)."""
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.default_button is not None:
            if self.default_button.isEnabled():
                self.default_button.click()
            e.accept()
        elif key == Qt.Key.Key_Escape:
            self.close()
            e.accept()
        elif key == Qt.Key.Key_F5:
            self.reread()
            e.accept()
        else:
            super().keyPressEvent(e)


def open_guide(browse: BrowseWindow, meeting_id: str, parent: QWidget | None = None) -> GuideWindow:
    """Process with Copilot on a meeting (MG8): one guide, kept on the browse window; on another meeting it moves there, its
    steps read from the files. Centred on ``parent`` (the window it was opened from) when it isn't open already."""
    win = guide_of(browse)
    if win is None:
        win = GuideWindow(browse)
        browse.meeting_guide = win
    shown = win.isVisible()
    win.scroll_due = True  # opening: the current step's card in view (after the pictures of 5.299)
    win.load(meeting_id)
    if not shown:
        win.place(parent or browse)
    bring_to_front(win)
    win.check_now()  # read while hidden: DocRepo confirms only once it's on the screen (MG3)
    return win
