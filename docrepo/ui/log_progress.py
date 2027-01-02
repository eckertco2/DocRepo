"""The Log progress window (release 5.139; the design workspace's ``docs/mods/email-progress-plan.md``, decisions 580 to 598,
and its mock; release 5.155, ``docs/mods/log-progress-choices-plan.md``, decisions 695 to 697, and its mock).

A window of its own, on top while it's open, from the Log progress hotkey over Outlook, the Execution wheel's NE
(``progress.log``; with no email since release 5.332),
the status card's **Log progress…**, a tick on a Today task (release 5.166) or the state menu's **Waiting on a reply…**
(5.166). At the top, the email it's for: the draft in front in Outlook when the hotkey was pressed (decision 584), or
"No email in front" (decision 592), where an email selected in Outlook can be attached (5.166). Then, in the order they're
read:
- **Task** (decision 585): from the email's conversation, "from conversation", else the ``#`` list (the shared
  ``TaskPicker``), which opens by itself when no task is known;
- **What you did** (decision 586): one line, typed, the task's current status;
- **State** (decision 695, since 5.155): a dropdown of ``progress.STATES``, In progress, Waiting on a reply, Parked and
  Closed, opening on Waiting on a reply when Waiting on has people, else In progress; the line under it says what Enter
  does to the task's state;
- **Waiting on** (decision 587): people chips, from the email's To where its copy gave it, a name typed from People;
- **Today** (release 5.166, decision 757, ``ui.back_row``): Back on Today, one row in place of 5.139's Follow up and
  5.155's Today: Stays or Done for today when the task is on Today, None when it isn't, and Back: Tomorrow to 1 month or
  Other…, Later's choices. With a wait the last choice is remembered and comes first.

State is kept in step with Waiting on (decision 695): another state empties Waiting on, the row dimmed, with "Pick Waiting
on a reply to wait on someone"; a person added picks Waiting on a reply, and the last one taken away picks In progress;
Waiting on a reply picked with nobody takes the email's To people back, or puts the cursor in Waiting on. With Closed the
Today row is off.

Enter keeps it all (``docrepo.progress.log_progress``) and then, under decision 590 A, sends the draft: one in its own
window, or since release 5.198 (the design workspace's ``docs/mods/fixes-2026-11-20-plan.md``, decision 878) a reply in
the reading pane, popped out into its own window first (``outlook.pop_out``); a send Outlook refuses, or a reply that
won't pop out, comes back to the front for the owner to send. Outlook is let take the foreground before the window hides
(decision 875), so what it shows comes in front. Esc closes it, keeping nothing. ``ui.wheels`` keeps one window, as it
keeps the quick summary.

Since release 5.164 (the design workspace's ``docs/mods/log-progress-whole-plan.md``, decisions 750 to 754):
- the draft is sent with nothing set on it first (750), and once sent, or shown, the window holds nothing of Outlook's;
  the kept draft is marked as sent by DocRepo just before, so nothing reads it on its way out (751);
- Enter checks, keeps, hides the window, and only then asks Outlook, so a prompt of Outlook's never sits under it (752);
- Enter always answers (753): in Waiting on it adds the person typed, or with the box empty logs; on Cancel it cancels;
  what stops a save is said by its row in the caution colour, with the cursor put there; any other error is caught and
  said ("Nothing was kept: the database is busy. Try again."); while it runs the button says "Logging…" and takes no
  second press;
- all or nothing (754): when the Update is kept and the rest isn't, it says so, and the next Enter keeps only the rest.

Since release 5.166 (the same plan, decisions 755 and 757 to 762):
- **Dates and reminder…** (758), a quiet link at the lower left, opens Edit task at More options for the task; closing it
  comes back here, the Today row reading the Reminder as it now is. It's Edit task's form, not a second editor of dates;
- **Attach the selected email** (759, Alt+E), with no draft in front: the one email selected in Outlook, kept on the
  Update; its subject and sender in the email line, with a cross to take it off; the task from its conversation when
  none is picked;
- **Log, then next…** (761, Ctrl+Enter) logs as Enter does, then opens again in the **next step** mode: "New task under"
  the logged task's parent, the line its title, State Not started, In progress or Waiting on a reply, the Today row with
  Put it on Today; Enter makes it (``progress.log_next``), Esc makes nothing;
- ``open_for`` takes a starting state: Closed from a Today tick (755), Waiting on a reply from the state menu (762).

Since release 5.175 (the same plan, decision 763) the rows (the line, State, Waiting on and Today) are a
``ui.progress_form.ProgressForm``, the same the workspace's status card opens into (decision 764): a change to one is a
change to both. The window keeps the email line, the Task row, its foot and what Enter does after the log, and names the
form's rows and state as it always has (``window.line``, ``window.people``, ``window.state_key`` and so on).

A request DocRepo opened (release 5.300, the design workspace's ``docs/mods/meeting-emails-plan.md``, RQ6), found by the
hotkey over it in Outlook (release 5.311, ``request_pass.found_request``; since release 5.332, decision 1632, the only way),
opens with its task, the line meeting-email wrote, selected, the state it asked for (PO6) and Waiting on its To. The log
takes the T-mail it was opened as over (``t_mail``, release 5.296), which is how the pass reads it back as logged.

Since release 5.325 (the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1583 and 1591 to 1593)
Enter stands in for Outlook's Send on **the draft in front, whoever filled it in**: the owner's own, or one DocRepo opened (a
request, a meeting's summary, an ask, a report, an agent action's). It ends the tests of decisions 1468 and 1501 (only to
People's addresses as it was opened) and 1558's "never by Log progress"; nothing sends without this Enter, and Settings' Log
progress sends still turns it all off. In place of those tests:
- **who it goes to is shown** (1591, ``docrepo.recipients``): To, Cc and Bcc under the email's line, every name Outlook
  holds, and a word for anyone DocRepo couldn't read;
- **what was shown is what's sent** (1592, ``_still_goes_to``): Enter reads it again before anything is kept. Changed, or
  nobody there: nothing is logged or sent, the window shows it as it is now and asks for Enter again, taken only after a
  moment (``HOLD_SECONDS``), so a second press meant for the first can't agree to names nobody has seen. Not readable: the
  owner's own draft sends, the window having said so; one DocRepo opened is logged and comes to the front. They're read once
  more on the very item about to be sent (``outlook.send_draft``), which by then is logged: ``NotChecked`` says so;
- **what Enter did is said, and why it didn't send** (1593), and kept as codes for the troubleshooting report
  (``diagnose.note_progress``). The draft's subject, index and place are read again too (``outlook.look_again``), as its
  sent copy is known by them.

Since release 5.334 (the design workspace's ``docs/mods/log-progress-outlook-plan.md``, decisions 1636 to 1639) an email that
has been sent, dropped on a task on Today, opens it too (``open_for``'s ``dropped``). It's held as an attached email is
(759), never as a draft, so nothing can be sent, whatever is in front in Outlook. The owner's own fills Waiting on from its
To; one received opens on In progress. The window says when a capture has the email already, and one with something of
the owner's in it is left as it is (``_in_use``).

Since release 5.345 (the design workspace's ``docs/mods/log-invite-plan.md``, decisions 1761 to 1777 and 1779) it opens on **a
meeting** too: the invite being written in front in Outlook, or a received meeting open in front (``open_for``'s ``invite``), or
one dropped on a Today item (``meeting``). It's never an email or a draft here, so nothing is sent, watched or categorised.
- The window says its subject, time and place, and that DocRepo sends or answers nothing; the task is the open one its subject
  is linked to (1775), or one made here (**+ Make**, 1776, ``ui.make_row``), and whose link it stays when it's another's (1777).
- Enter reads its subject and time again first (``_still_the_meeting``, 1764): changed, it shows them and logs nothing until
  the next Enter; cancelled, it logs nothing; closed since, it logs what was shown and says so. The invite then comes back to the
  front for the owner to send.
- A draft, an invite or a drop that comes while the window has something of the owner's in it waits (1765, ``_come_first``).
"""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import date
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from docrepo import current, diagnose, email_drop, meetings, outlook, progress, recipients, request_pass, usage_count, waits
from docrepo.dates import long_date
from docrepo.detail import esc
from docrepo.meeting_log import Meeting
from docrepo.model import Model
from docrepo.save import EmailItem
from docrepo.ui import back_row, tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.make_row import MakeRow
from docrepo.ui.progress_form import ProgressForm, guarded, said_after
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress
from docrepo.ui.task_picker import TaskPicker

#: How the task picker says its task came from the current task (release 5.177, decision 830), as "from conversation" does.
CURRENT_HOW = "current task"
#: How it says its task came from the T-mail DocRepo opened the draft as (release 5.296, RQ7), before the current task.
T_MAIL_HOW = "from its T-mail"
#: How it says its task is the one the meeting's subject is linked to (release 5.345, decision 1775).
LINK_HOW = "this meeting's"
#: What the window says of a meeting (release 5.345): one being written (decision 1763), one received, and one received whose
#: time Outlook didn't give (1779).
INVITE_WORDS = "DocRepo doesn't send invites and can't show who it goes to. If it isn't sent yet, send it in Outlook."
CANCELLED_WORDS = "The meeting has been cancelled in Outlook, so nothing is logged. Press Esc to close this."
ENDED_WORDS = "The meeting has ended, so there's nothing to wait for. Check what this will log, then press Enter again."
RECEIVED_WORDS = "Enter only logs this. DocRepo doesn't answer it."
NO_TIME_WORDS = "Outlook didn't give this meeting's time, so no reminder is set on it. Drop it on its item in Today instead."

if TYPE_CHECKING:
    from docrepo.app import CaptureApp

log = logging.getLogger(__name__)

WIDTH = 600
#: What Enter's button says while it runs (decision 753).
LOGGING = "Logging…"
#: The keys of the problem lines (decision 753): SaveError's focus, the Today row's ("back", 5.166), and "" for the foot's.
#: "to" is who the email goes to (release 5.325).
PROBLEM_ROWS = ("to", "task", "content", "who", "back", "")
#: How long Enter waits after the window opened on a draft, or asked for Enter again (release 5.325, decision 1592): a press
#: meant for the window before, or a double press, mustn't agree to what it has only just drawn. A press meanwhile starts the wait again.
HOLD_SECONDS = 0.7
#: Enter with any keys but Ctrl alone: nothing here (release 5.332, decision 1630). Ctrl+Shift+Enter is the hotkey that opens
#: this window over Outlook, so pressed again, or held, it can't send.
OTHER_ENTERS = tuple(f"{mods}+{enter}" for enter in ("Return", "Enter") for mods in (
    "Shift", "Alt", "Meta", "Ctrl+Shift", "Ctrl+Alt", "Alt+Shift", "Ctrl+Alt+Shift", "Meta+Ctrl", "Meta+Shift", "Meta+Alt",
    "Meta+Ctrl+Shift", "Meta+Ctrl+Alt", "Meta+Alt+Shift", "Meta+Ctrl+Alt+Shift"))
#: The T-mail kinds DocRepo fills in, for one opened before release 5.325 kept them all (``opened_by_docrepo``).
FILLED_KINDS = ("ask", "report")
#: The most of the window who it goes to may take, in pixels, before it scrolls; less on a low screen (``_fit_to``).
TO_HEIGHT, TO_LEAST, REST_HEIGHT = 240, 60, 480
#: The next step's parent picker's entry for a task of its own (decision 761).
TOP_LEVEL = ("Top level", "A task of its own, under nothing")


def email_of(draft: outlook.FrontDraft | None) -> progress.Email | None:
    """What the save keeps of the draft: its subject, index and place, and from its copy, To and what it answers."""
    if draft is None:
        return None
    c = draft.copy
    return progress.Email(draft.subject, draft.index, draft.entry_id, draft.store_id, draft.inline, c.to if c else "",
                          c.in_reply_to if c else "", c.refs if c else "", c.message_id if c else "")


def breakable(text: str) -> str:
    """A long word with places to break it, so an address wider than the window wraps rather than being cut (1591)."""
    return re.sub(r"\S{30,}", lambda m: "\u200b".join(m.group()[n:n + 24] for n in range(0, len(m.group()), 24)), text)


class LogProgress(QWidget):
    """One window per DocRepo, kept and brought back. Its rows are a ``ProgressForm`` (release 5.175), the status card's
    too; what the window adds is the email line, the Task row, its foot and what Enter does after the log."""

    def __init__(self, app: CaptureApp) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.app, self.ctx = app, app.ctx
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "progress")
        self.setFixedWidth(WIDTH)
        self.draft: outlook.FrontDraft | None = None
        self.email: progress.Email | None = None
        self.attached: EmailItem | None = None  # an email selected in Outlook, kept on the Update (decision 759)
        #: Whether ``attached`` was dropped on a Today task, whether the owner sent it, whether the task has it already, and
        #: what's said of a capture that has it (release 5.334, decisions 1636 to 1639).
        self.dropped = self.own = self.on_task = False
        self.captured_note = ""
        #: The meeting it's opened on, and, from the hotkey, the live one in Outlook (release 5.345); never an email.
        self.meeting: Meeting | None = None
        self.invite: outlook.Invite | None = None
        self.meeting_after = ""  # what became of the invite by Enter, said after (decision 1764)
        self.filled: tuple = ()  # the fields as DocRepo opened them (``_fields``), so a drop knows what the owner changed
        self.task_how = ""
        self.next_parent: str | None = None
        self.next_after = ""  # the task just logged, for the email line
        self.then_next = False
        self.own_problems: dict[str, QLabel] = {}  # the Task row's and the foot's; the form has its rows' (decision 753)
        self.kept: str | None = None  # the Update an Enter kept when the rest wasn't (decision 754)
        #: The request DocRepo opened that the hotkey found the draft to be (releases 5.311 and 5.332): its line,
        #: state and T-mail. Whether DocRepo opened the email, filled in; and who the window shows it goes to (release 5.325).
        self.request: request_pass.LogRequest | None = None
        self.docrepos = False
        self.goes_to = recipients.UNREAD
        self.tried: diagnose.ProgressTry | None = None  # this attempt, for the troubleshooting report (1593)
        self.unseen = ""  # why there's no draft, when one was looked for (1593)
        self.over = False  # kept: Enter does nothing more until it's opened again
        self.clock = monotonic
        self.hold_until = 0.0
        self.busy = False  # while Enter runs (decision 753)
        self.form = ProgressForm(self.ctx, self)
        self.form.submit.connect(self.submit)
        self.form.changed.connect(self.render)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(12)
        self._build_email(lay)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        self._build_task(grid)
        self.form.place(grid, 2)
        self.form.line.textEdited.connect(self._line_typed)
        lay.addLayout(grid)
        self._build_foot(lay)

        self.picker = TaskPicker(self, self.ctx.model, none_entry=None)
        self.picker.picked.connect(self._task_picked)
        self.picker.making.connect(self._make_picked)
        self.parent_picker = TaskPicker(self, self.ctx.model, none_entry=TOP_LEVEL)  # the next step's (decision 761)
        self.parent_picker.picked.connect(self._parent_picked)
        QShortcut(QKeySequence("Escape"), self, self.hide)
        QShortcut(QKeySequence("Ctrl+T"), self, self.pick_task)
        QShortcut(QKeySequence("Alt+E"), self, self.attach)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(keys), self, self.log_then_next).setAutoRepeat(False)  # never by a key held down (5.325)
        for keys in OTHER_ENTERS:  # taken here before a box or a button can: the hotkey pressed twice sends nothing (5.332)
            QShortcut(QKeySequence(keys), self, lambda: None)

    # ---- the form's rows and state, as the window has always named them ----
    line = property(lambda self: self.form.line)
    line_name = property(lambda self: self.form.line_name)
    state_box = property(lambda self: self.form.state_box)
    state_note = property(lambda self: self.form.state_note)
    who = property(lambda self: self.form.who)
    who_name = property(lambda self: self.form.who_name)
    who_note = property(lambda self: self.form.who_note)
    chips = property(lambda self: self.form.chips)
    back = property(lambda self: self.form.back)
    today_name = property(lambda self: self.form.today_name)
    today_note = property(lambda self: self.form.today_note)
    _dimmed = property(lambda self: self.form._dimmed)
    choice = property(lambda self: self.form.choice)
    done_today = property(lambda self: self.form.done_today)

    def _form_attr(name: str):  # a property maker, used only here in the class body
        return property(lambda self: getattr(self.form, name), lambda self, value: setattr(self.form, name, value))

    task = _form_attr("task")
    people = _form_attr("people")
    to_people = _form_attr("to_people")
    state_key = _form_attr("state_key")
    picked = _form_attr("picked")
    next_step = _form_attr("next_step")
    del _form_attr

    def pick_state(self, key: str) -> None:
        self.form.pick_state(key)

    def add_person(self) -> None:
        self.form.add_person()

    def drop_person(self, person: str) -> None:
        self.form.drop_person(person)

    def back_day(self) -> date | None:
        return self.form.back_day()

    def state_words(self, m: Model) -> str:
        return self.form.state_words(m)

    def back_words(self, m: Model) -> str:
        return self.form.back_words(m)

    def on_today(self, m: Model) -> bool:
        return self.form.on_today(m)

    @property
    def problems(self) -> dict[str, QLabel]:
        return {**self.own_problems, **self.form.problems}

    # ---- building ----
    def _build_email(self, lay: QVBoxLayout) -> None:
        """The email line, with Attach the selected email and its cross (decision 759)."""
        row = QHBoxLayout()
        row.setSpacing(8)
        self.email_line = QLabel(objectName="progressEmail")
        self.email_line.setTextFormat(Qt.TextFormat.RichText)
        self.email_line.setWordWrap(True)
        row.addWidget(self.email_line, 1)
        self.attach_button = QPushButton("Attach the selected email", objectName="link")
        self.attach_button.setToolTip("Alt+E: the email selected in Outlook, kept on the update with the line")
        self.attach_button.clicked.connect(self.attach)
        row.addWidget(self.attach_button, 0, Qt.AlignmentFlag.AlignTop)
        self.detach_button = QPushButton("✕", objectName="link")
        self.detach_button.setToolTip("Take the email off")
        self.detach_button.clicked.connect(self.detach)
        row.addWidget(self.detach_button, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(row)
        self.to_line = QLabel(objectName="progressTo")
        self.to_line.setTextFormat(Qt.TextFormat.RichText)
        self.to_line.setWordWrap(True)
        self.to_line.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.to_box = QScrollArea(objectName="progressToBox")  # it scrolls only past its height (``_fit_to``): never cut
        self.to_box.setFrameShape(QFrame.Shape.NoFrame)
        self.to_box.setWidgetResizable(True)
        self.to_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.to_box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.to_box.setWidget(self.to_line)
        lay.addWidget(self.to_box)
        lay.addWidget(self._problem_label("to"))

    def _build_task(self, grid: QGridLayout) -> None:
        self.task_button = QPushButton(objectName="progressTask")  # drawn as a field that opens a list, in lane E's block (release 5.193)
        self.task_button.setToolTip("The task (Ctrl+T, or #): the # list")
        self.task_button.clicked.connect(self.pick_task)
        name = QLabel("Task", objectName="fieldLabel")
        name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(name, 0, 0)
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        column.addWidget(self.task_button)
        self.make_row = MakeRow()  # the task made for a meeting (release 5.345, decision 1776)
        self.make_row.place.connect(self._pick_parent)
        column.addWidget(self.make_row)
        grid.addWidget(box, 0, 1)
        grid.addWidget(self._problem_label("task"), 1, 1)

    def _build_foot(self, lay: QVBoxLayout) -> None:
        foot = QHBoxLayout()
        self.dates_link = QPushButton("Dates and reminder…", objectName="link")
        self.dates_link.setToolTip("Edit task, at More options: its key dates, Reminder and the reminder's repeat")
        self.dates_link.clicked.connect(self.open_dates)
        self.message = self._problem_label("")  # what has no row: an error that isn't a field's (decision 753)
        self.cancel = QPushButton("Cancel")
        self.cancel.setToolTip("Esc: close it, keeping nothing")
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.hide)
        self.cancel.installEventFilter(self)  # Enter on Cancel cancels (decision 753)
        self.next_button = QPushButton("Log, then next…")
        self.next_button.setToolTip("Ctrl+Enter: log it, then the task that comes next")
        self.next_button.setAutoDefault(False)
        self.next_button.clicked.connect(self.log_then_next)
        self.enter = QPushButton(objectName="primary")
        self.enter.setDefault(True)
        self.enter.clicked.connect(self.submit)
        foot.addWidget(self.dates_link)
        foot.addWidget(self.message, 1)
        foot.addWidget(self.cancel)
        foot.addWidget(self.next_button)
        foot.addWidget(self.enter)
        lay.addLayout(foot)
        self.after = QLabel(objectName="hint")
        self.after.setWordWrap(True)
        self.after.setAlignment(Qt.AlignmentFlag.AlignRight)
        lay.addWidget(self.after)

    def _problem_label(self, key: str) -> QLabel:
        """A problem line of the window's own (decision 753): the Task row's, hidden until there's something to say, and
        the foot's (""), which stays, empty, so Cancel and Enter keep to the right."""
        label = QLabel(objectName="progressProblem")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setVisible(not key)
        self.own_problems[key] = label
        return label

    def say(self, key: str, words: str) -> None:
        """Say what stops the save by its row (``key``: task, content, who, back, or "" for the foot), the others cleared."""
        mine = key in self.form.problems
        self.form.say(key if mine else "", words if mine else "")
        for k, label in self.own_problems.items():
            label.setText(words if k == key else "")
            label.setVisible(not k or (k == key and bool(words)))

    def clear_problems(self) -> None:
        self.say("", "")

    def model(self) -> Model:
        return self.ctx.model()

    def today(self) -> date:
        return self.ctx.now().date()

    # ---- opening ----
    def open_for(self, draft: outlook.FrontDraft | None, task: str | None = None, screen=None, state: str | None = None,
                 looked: str = "", unseen: str = "", dropped: EmailItem | None = None,
                 invite: outlook.Invite | None = None, meeting: Meeting | None = None) -> None:
        """Open for the draft (or none, a call or a talk) on ``task``, or the task its email's conversation names, or since
        release 5.296 (RQ7) the task of the waiting T-mail that is this draft (``progress.draft_t_mail``), before the
        current task: a new T-mail Outlook wouldn't let DocRepo tag has only its draft to go by. ``state``
        (release 5.166) is where State starts: Closed from a Today tick (decision 755), Waiting on a reply from the state
        menu (decision 762). A draft that's a request DocRepo opened brings its line, selected (RQ6). ``looked`` (release 5.325, decision 1593) is what looking for a draft found when it found none, in a
        code for the troubleshooting report, and ``unseen`` the same in words, said after Enter.
        ``dropped`` (release 5.334, decision 1639) is a sent email dropped on ``task`` on Today, with no draft: the owner's own
        fills Waiting on from its To, one received opens on In progress. A window open with something of the owner's in it
        isn't written over: it comes forward and says what to do with the email.
        ``invite`` (release 5.345, decision 1761) is the meeting in front in Outlook, and ``meeting`` one dropped on ``task``,
        ``dropped`` then its .msg as the Update keeps it (1768)."""
        meeting = invite.meeting if invite is not None else meeting
        if (dropped is not None or draft is not None or invite is not None) and self._in_use():
            what = (meeting.subject or "the meeting") if meeting is not None else draft.subject if draft is not None else dropped.subject if dropped else ""
            self._come_first(what, by_drop=dropped is not None)
            return
        m = self.model()
        request: request_pass.LogRequest | None = None
        self.request, self.docrepos = None, False
        self.draft, self.email, self.attached = draft, email_of(draft), dropped
        self.dropped = dropped is not None
        self.own = dropped is not None and email_drop.owners(m, self.ctx.settings.me, dropped)
        self.goes_to = recipients.of(getattr(draft, "copy", None))
        self.shown_before: recipients.Held | None = None
        self.unseen, self.over, self.hold_until = unseen, False, 0.0
        self.meeting, self.invite, self.meeting_after = meeting, invite, ""
        self.make_row.close_it()
        self.picker.make = self._make_name if meeting is not None else None
        if self.email is not None:
            try:  # a request found from the hotkey: its line, state and T-mail (decision 1501)
                request = self.request = request_pass.found_request(self.ctx.conn, m, draft, self.email)
                self.docrepos = self._opened_here(m)
            except sqlite3.Error:
                request = self.request = None
                self.docrepos = True  # not known whose it is: sent only if who it goes to is read (decision 1592)
            if request is not None:
                state = state or request.state or None
        found, self.task_how = None, ""
        if task in m.tasks:
            found = task
        elif self.email is not None:
            found, self.task_how = progress.task_for(m, self.email)
            if found is None:  # no conversation to go by: the T-mail DocRepo opened this draft as (release 5.296, RQ7)
                mine = progress.draft_t_mail(self.ctx.conn, m, self.email, self.ctx.now())
                if mine is not None and m.tasks[mine.task].state != "Closed":
                    found, self.task_how = mine.task, T_MAIL_HOW
                elif request is not None and (t := m.tasks.get(request.task)) is not None and not t.discarded and t.state != "Closed":
                    found, self.task_how = request.task, T_MAIL_HOW  # the request's own (release 5.311)
        if found is None and meeting is not None and (mine := self._linked_task(m, meeting)):
            found, self.task_how = mine, LINK_HOW
        if found is None:  # no conversation to go by: the task you're working on (release 5.177, decision 830)
            now = current.get(self.ctx.conn, m)
            if now is not None:
                found, self.task_how = now, CURRENT_HOW
        to_people = self._to_people(m)
        self.form.reset(found, to_people, state, meeting=meeting)
        self._look_for_copies()
        if request is not None and request.line:
            self.line.setText(request.line)
        if meeting is not None:
            self.line.setText(meeting.line(self.today()))
        self.filled = self._fields()
        self.clear_problems()
        self.kept, self.busy = None, False
        self.enter.setEnabled(True)
        self.tried = None
        if self.email is not None:
            self.tried = diagnose.note_progress("reading pane" if self.email.inline else "own window", "DocRepo's" if self.docrepos else "yours",
                                                self._read_code())
        elif invite is not None:
            self.tried = diagnose.note_progress("a received meeting" if invite.received else "a meeting invite")
        elif looked:
            self.tried = diagnose.note_progress(looked)
        self.render()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2, area.y() + max(0, (area.height() - 420) // 3))
        bring_to_front(self)
        if self.email is not None or meeting is not None:  # an Enter meant for the window before this one never sends unseen (release 5.325)
            self.hold_until = self.clock() + HOLD_SECONDS
        if not self.task:
            self.pick_task()
        else:
            self.line.setFocus()  # the line first, even waiting with nobody: Enter then asks who
            if request is not None or meeting is not None:
                self.line.selectAll()  # meeting-email's line, ready to keep or type over (RQ6)

    def _opened_here(self, m: Model) -> bool:
        """Whether DocRepo opened this draft filled in (release 5.325, decision 1592): one it kept as it opened it, or, opened
        before that was kept for every kind, an ask's or a report's T-mail. A New T-mail and a Reply all are the owner's
        own: they wrote it, and who it goes to."""
        if self.request is not None or request_pass.opened_by_docrepo(self.ctx.conn, self.email):
            return True
        mine = progress.draft_t_mail(self.ctx.conn, m, self.email, self.ctx.now())
        return mine is not None and mine.kind in FILLED_KINDS

    def _to_people(self, m: Model) -> list[str]:
        """Waiting on, from who the email goes to now; as a request was opened when Outlook won't say."""
        me = self.ctx.settings.me
        if self.goes_to.whole and self.goes_to.rows:
            return progress.people_in(m, recipients.as_text(self.goes_to), me)
        if self.request is not None:
            return [p for p in self.request.to if p in m.people and p != me]
        if self.dropped:  # sent already: who the owner sent it to; nobody for one received (release 5.334, decision 1639)
            if not self.own or self.attached is None:
                return []
            held = recipients.of(self.attached)
            return progress.people_in(m, recipients.as_text(held) if held.whole and held.rows else self.attached.to, me)
        return progress.people_in(m, self.email.to, me) if self.email is not None and self.email.to else []

    def _in_use(self) -> bool:
        """Whether the window is open with something of the owner's in it (release 5.334, decision 1639): words typed, a person,
        a state, a task or anything on the Today row picked, an email attached, or a log half kept. What DocRepo filled in
        itself (a draft's To, a request's line) isn't."""
        return self.isVisible() and (self.busy or self.kept is not None or bool(self.who.text().strip()) or self.form.picked
                                     or (self.attached is not None and not self.dropped) or self._fields() != self.filled)

    def _fields(self) -> tuple:
        """What the owner may change and DocRepo may have filled in: the line, Waiting on, State, and the task (or where the
        next step goes)."""
        return self.line.text().strip(), tuple(self.form.people), self.form.state_key, self.task, self.next_parent, self.make_row.value()

    def _linked_task(self, m: Model, meeting: Meeting) -> str | None:
        """The open item the meeting's subject is linked to (decision 1775); None for a person's, a closed one's or none."""
        target = meetings.live_target(m, meetings.links(self.ctx.conn).get(meetings.subject_key(meeting.subject)))
        t = m.tasks.get(target or "")
        return t.id if t is not None and t.state != "Closed" and not t.collection else None

    def _come_first(self, subject: str, by_drop: bool = True) -> None:
        """In use, so the dropped email waits (release 5.334), and since release 5.345 (decision 1765) a draft or an invite the
        hotkey found, and a meeting: the window comes forward as it is, saying what Enter does here.
        With a draft it would send, it says so, and Enter waits as when the window opens on one (decision 1592). Said under
        the email, the window's whole width: the foot's line is too narrow for it."""
        named = f"“{(subject or '(no subject)')[:60]}”"
        again = f"drop {named} again." if by_drop else f"press the hotkey over {named} again."
        if self.email is not None and self.sends():
            self.say("to", f"The email “{(self.email.subject or '(no subject yet)')[:60]}” isn’t sent or logged yet. Enter sends and logs it; "
                           f"Esc leaves it. Then {again}")
        else:
            self.say("to", f"This isn’t logged yet. Press Enter to log it, or Esc, then {again}")
        self.adjustSize()
        bring_to_front(self)
        if self.email is not None or self.meeting is not None:
            self.hold_until = self.clock() + HOLD_SECONDS

    def _look_for_copies(self) -> None:
        """Whether a capture has the dropped email already (release 5.334, decision 1638): on this task, so only the line is
        kept, or elsewhere, which a drop says and allows."""
        self.on_task, self.captured_note = False, ""
        if self.dropped and self.attached is not None:
            m = self.model()
            self.on_task = email_drop.held_on(self.ctx.conn, m, self.attached, self.task, besides=self.kept) is not None
            note = email_drop.captured_note(self.ctx.conn, m, self.attached, self.today())
            self.captured_note = note[0] if note is not None and self.kept is None else ""

    def _read_code(self) -> str:
        return "read" if self.goes_to.known else "read, an address missing" if self.goes_to.whole else "partly read" if self.goes_to.rows else "not read"

    def open_next(self, after: str) -> None:
        """Log, then next…'s second window (decision 761): the next step after ``after``, under its parent (its first, as the
        tree lists it), or a top-level task when it has none."""
        m = self.model()
        parents = m.parents_of(after) if after in m.tasks else []
        self.next_after = after
        self.next_parent = parents[0] if parents else None
        self.draft = self.email = self.attached = None
        self._not_dropped()
        self._no_meeting()
        self.request, self.docrepos = None, False
        self.goes_to, self.shown_before, self.unseen, self.tried = recipients.UNREAD, None, "", None
        self.over, self.hold_until = False, 0.0
        self.task_how = ""
        self.form.reset_next()
        self.filled = self._fields()
        self.clear_problems()
        self.kept, self.busy = None, False
        self.enter.setEnabled(True)
        self.render()
        bring_to_front(self)
        self.line.setFocus()

    # ---- drawing ----
    def render(self) -> None:
        m = self.model()
        self._render_email(m)
        self._render_task(m)
        self.form.render(m)
        self._render_foot()
        self.adjustSize()

    def _render_email(self, m: Model) -> None:
        e, a = self.email, self.attached
        strong = f"color:{tokens.colour('text')}; font-weight:600"
        soft = f"color:{tokens.colour('text2')}"
        if self.next_step:
            after = m.tasks[self.next_after].title if self.next_after in m.tasks else "the task"
            self.email_line.setText(f"<span style='{strong}'>Next step, after {esc(after)}</span><br>"
                                    f"<span style='{soft}'>Logged. Now the task that comes next: Enter makes it, Esc makes "
                                    "nothing.</span>")
        elif e is not None:
            where = "a reply in the reading pane" if e.inline else "a draft in its own window"
            self.email_line.setText(f"<span style='{strong}'>{esc(e.subject or '(no subject yet)')}</span><br>"
                                    f"<span style='{soft}'>{where[0].upper()}{where[1:]}</span>")
        elif self.meeting is not None:
            self.email_line.setText(self._meeting_words(m, self.meeting, strong, soft))
        elif a is not None:
            sender = a.sender.split("<")[0].strip() or "an unknown sender"
            whose = "Sent by you" if self.own else f"From {esc(sender)}"
            kept = ("already on this task: only the line is kept" if self.on_task else
                    f"{'dropped here' if self.dropped else 'attached'}: kept on the update with the line")
            self.email_line.setText(f"<span style='{strong}'>{esc(a.subject or '(no subject)')}</span><br>"
                                    f"<span style='{soft}'>{whose} · {kept}</span>"
                                    + (f"<br><span style='{soft}'>{esc(self.captured_note)}</span>" if self.captured_note and not self.on_task else ""))
        else:
            self.email_line.setText(f"<span style='{strong}'>No email in front</span><br>"
                                    f"<span style='{soft}'>A call, a talk or a message: logged the same way, with nothing to "
                                    "send.</span>")
        free = e is None and not self.next_step and self.meeting is None
        self.attach_button.setVisible(free and a is None)
        self.detach_button.setVisible(free and a is not None)
        self._render_to()

    def _meeting_words(self, m: Model, meeting: Meeting, strong: str, soft: str) -> str:
        """The meeting (release 5.345, decision 1763): its subject, its time and place, why no reminder is set when none is,
        and whose link its subject stays (1777)."""
        when = meeting.when(self.today())
        rows = [f"<span style='{strong}'>{esc(breakable(meeting.subject or '(no subject)'))}</span>"]
        if about := " · ".join(x for x in (when, meeting.place) if x):
            rows.append(f"<span style='color:{tokens.colour('text')}'>{esc(breakable(about))}</span>")
        caution = f"color:{tokens.colour('caution')}"
        if meeting.start is None:
            words = NO_TIME_WORDS if self.invite is not None and self.invite.received else "Its time couldn't be read, so no reminder is set on it."
            rows.append(f"<span style='{caution}'>{esc(words)}</span>")
        elif not meeting.can_wait(self.ctx.now()):
            rows.append(f"<span style='{soft}'>It's over, so there's nothing to wait for.</span>")
        if self.task or self.make_row.on:
            found = meetings.linking(m, meetings.links(self.ctx.conn), meeting.subject, self.task or "", over_closed=True)
            if found.how == meetings.KEPT:
                rows.append(f"<span style='{caution}'>Its subject stays linked to {esc(meetings.target_name(m, found.other))}, where it shows on Today.</span>")
        return "<br>".join(rows)

    def _render_to(self) -> None:
        """Who it goes to, as Outlook holds it (release 5.325, decision 1591): every name in To, Cc and Bcc, in the text
        colour, and in the caution colour what couldn't be read. Scrolls past its height, never cut."""
        shown = self.email is not None and not self.next_step
        self.to_box.setVisible(shown)
        if not shown:
            self.to_line.setText("")
            return
        held = self.goes_to
        rows = [f"<b>{head}</b>&nbsp; {esc(breakable(recipients.joined(names)))}" for head, names in recipients.lines(held, self.shown_before)]
        if since := recipients.changes(self.shown_before, held):  # first, so a change far down a long list is seen
            rows.insert(0, f"<span style='color:{tokens.colour('caution')}'>Since you looked: {esc(breakable(since))}</span>")
        if held.nobody:
            rows.append("<b>To</b>&nbsp; nobody yet")
        if unread := recipients.unread_words(held):
            rows.append(f"<span style='color:{tokens.colour('caution')}'>{esc(breakable(unread[0].upper() + unread[1:]))}</span>")
        self.to_line.setText(f"<span style='color:{tokens.colour('text')}'>{'<br>'.join(rows)}</span>")
        self.to_box.verticalScrollBar().setValue(0)
        if self._fit_to():  # some are out of sight until it's scrolled: how many there are is said above it
            self.email_line.setText(f"{self.email_line.text()}<br><span style='color:{tokens.colour('text')}'>"
                                    f"{recipients.counts(held)}: scroll to see everyone</span>")

    def _fit_to(self) -> bool:
        """Give who it goes to its height; whether it has to scroll."""
        margins = self.layout().contentsMargins()
        width = self.width() - margins.left() - margins.right()
        needs = self.to_line.heightForWidth(width)
        screen = self.screen()
        room = max(TO_LEAST, min(TO_HEIGHT, screen.availableGeometry().height() - REST_HEIGHT)) if screen is not None else TO_HEIGHT
        if needs > room:  # narrower by the scroll bar
            needs = self.to_line.heightForWidth(width - self.to_box.verticalScrollBar().sizeHint().width())
        self.to_box.setFixedHeight(min(needs, room))
        return needs > room

    def _render_task(self, m: Model) -> None:
        if self.next_step:
            self.make_row.hide()
            under = m.tasks[self.next_parent].title if self.next_parent in m.tasks else ""
            self.task_button.setText(f"New task under {under}" if under else "New top-level task")
            self.task_button.setToolTip("Where the next step goes (Ctrl+T): the # list, or Top level")
            return
        self.task_button.setToolTip("The task (Ctrl+T, or #): the # list")
        self.make_row.render_it(m)
        if self.make_row.on:
            self.task_button.setText("+ Make a new task")
            return
        if self.task and self.task in m.tasks:
            how = f"  ·  {self.task_how}" if self.task_how else ""
            self.task_button.setText(f"{m.tasks[self.task].title}{how}")
        else:
            self.task_button.setText("# a task")

    def _render_foot(self) -> None:
        sends = self.sends()
        nxt = self.next_step
        self.enter.setText("Make it" if nxt else "Send and log" if sends else "Log")
        self.enter.setToolTip("Enter")
        self.next_button.setVisible(not nxt)
        self.dates_link.setVisible(not nxt and not self.make_row.on)  # one to make has no dates yet
        if nxt:
            self.after.setText("Nothing is logged on it: it's a task to do, with no update yet.")
        elif self.meeting is not None:
            self.after.setText("Nothing is sent: the line and the meeting are kept on the item." if self.invite is None
                               else RECEIVED_WORDS if self.invite.received else INVITE_WORDS)
        elif self.email is None:
            self.after.setText("Nothing is sent: the email is on the task already, so only the line is kept." if self.on_task
                               else "Nothing is sent: the line and the email are kept on the task." if self.dropped and self.attached is not None
                               else "Nothing is sent: the line and the email you attached are kept on the task." if self.attached is not None
                               else "Nothing is sent: the line, the wait and the day it comes back are kept.")
        elif not self.ctx.settings.progress_sends:
            self.after.setText("Log progress sends is off in Settings: logged here, the email comes to the front. Press Send there.")
        elif not sends:  # one DocRepo opened, and Outlook won't say who it goes to (decision 1592)
            self.after.setText(f"Logged here, it comes to the front: {recipients.not_known(self.goes_to)}. Check it and press Send there.")
        elif self.goes_to.nobody:
            self.after.setText("Nobody is in To, Cc or Bcc yet: add someone in Outlook, then press Enter.")
        else:
            words = ("DocRepo sends this reply once it's logged: it pops out of the reading pane for a moment." if self.email.inline
                     else "DocRepo sends this email for you once it's logged.")
            self.after.setText(words if self.goes_to.whole else f"{recipients.NOT_READ}. {words}")

    def sends(self) -> bool:
        """Whether Enter sends (decision 590 A): the draft, in its own window or (since release 5.198, decision 878) in the
        reading pane, with Settings' Log progress sends on; since release 5.325 (decision 1583) whoever filled it in. One
        DocRepo opened isn't sent when Outlook won't say who it goes to, an address for each (1592). Enter reads that again first
        (``_still_goes_to``)."""
        if self.email is None or not self.ctx.settings.progress_sends or self.next_step:
            return False
        return self.goes_to.known or not self.docrepos

    # ---- the fields ----
    def pick_task(self) -> None:
        picker = self.parent_picker if self.next_step else self.picker
        picker.popup(self.task_button.mapToGlobal(QPoint(0, self.task_button.height())))

    def _task_picked(self, task_id: str | None) -> None:
        if task_id:
            self.make_row.close_it()
            if task_id != self.task:
                self.kept = None  # an Update kept on the other task stays there; this one gets its own
                self.clear_problems()
            self.form.set_task(task_id)
            self.task_how = ""
            self._look_for_copies()
            self.render()
            self.line.setFocus()

    # ---- + Make, for a meeting (release 5.345, decision 1776) ----
    def _make_name(self, typed: str) -> str:
        """What the picker's last row makes: the words typed, or else the meeting's subject."""
        return " ".join(typed.split()) or (self.meeting.words() if self.meeting is not None else "")

    def _make_picked(self, name: str) -> None:
        """+ Make picked: its title to change, and what it goes under, before Enter makes it."""
        self.kept = None
        self.clear_problems()
        self.form.set_task(None)
        self.task_how = ""
        self.make_row.open(name)
        self._look_for_copies()
        self.render()
        self.make_row.title.setFocus()
        self.make_row.title.selectAll()

    def _pick_parent(self) -> None:
        self.parent_picker.popup(self.make_row.under.mapToGlobal(QPoint(0, self.make_row.under.height())))

    def _parent_picked(self, task_id: str | None) -> None:
        """The next step's parent (decision 761): a task, or None for Top level; or what the task to make goes under (1776)."""
        if self.make_row.on:
            self.make_row.parent_task = task_id
            self.render()
            self.make_row.title.setFocus()
            return
        self.next_parent = task_id
        self.render()
        self.line.setFocus()

    def _line_typed(self, text: str) -> None:
        if text == "#":  # # in an empty line picks the task, as in the capture window
            self.line.clear()
            self.pick_task()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        from PySide6.QtCore import QEvent

        if watched is self.cancel and event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat() and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
                self.hide()  # decision 753: Enter on Cancel cancels
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Enter anywhere else logs: Waiting on's is the form's, Cancel's the event filter's (decision 753). A key held down
        logs once: its repeats do nothing (release 5.325, decision 1592). Only a plain Enter: one with any modifier is the
        shortcuts' (release 5.332, decision 1630)."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.focusWidget() not in (self.who, self.cancel):
            plain = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier == Qt.KeyboardModifier.NoModifier
            if plain and not event.isAutoRepeat():
                self.submit()
            return
        super().keyPressEvent(event)

    # ---- Dates and reminder…, and an attached email (decisions 758 and 759) ----
    def open_dates(self) -> None:
        """Edit task at More options for the task (decision 758); closing it comes back here, the Today row reading the
        Reminder as it now is. Edit task's own form: no second editor of dates."""
        if not self.task or self.next_step:
            self.pick_task()
            return
        edit = getattr(self.app, "edit_task_dates", None)
        if edit is None:
            return
        self.hide()
        try:
            edit(self.task)
        finally:
            self.render()
            bring_to_front(self)
            self.line.setFocus()
            if self.email is not None or self.meeting is not None:  # an Enter meant for Edit task doesn't send the draft (release 5.334)
                self.hold_until = self.clock() + HOLD_SECONDS

    def attach(self) -> None:
        """Attach the selected email (decision 759, Alt+E): the one email selected in Outlook, read as Add selected Outlook
        email reads it. Never without the key or a click; with several selected, it says to select one. Not over an email
        dropped here (release 5.334): its cross takes that off first."""
        if self.email is not None or self.next_step or self.dropped or self.meeting is not None:
            return
        try:
            found = outlook.selected_emails(outlook.copy_path(self.ctx.fs, self.ctx.data_root))
        except outlook.OutlookError as e:
            self.say("", f"Outlook didn't give DocRepo the email ({e}).")
            return
        except Exception as e:  # noqa: BLE001 - COM or pywin32: said, and the window stays as it was
            self.say("", f"Outlook didn't give DocRepo the email ({outlook.record_problem('reading the selected email for Log progress', e)}).")
            return
        if not found:
            self.say("", "Select an email in Outlook first: none is selected.")
            return
        if len(found) > 1:
            self.say("", f"{len(found)} emails are selected in Outlook: select one.")
            return
        self.attached = found[0]
        self.clear_problems()
        if not self.task:
            task, self.task_how = progress.task_for(self.model(), progress.email_of_item(self.attached))
            self.form.set_task(task)
        self.render()
        if self.task:
            self.line.setFocus()
        else:
            self.pick_task()

    def _not_dropped(self) -> None:
        self.dropped = self.own = self.on_task = False
        self.captured_note = ""

    def _no_meeting(self) -> None:
        """Nothing of a meeting's left (release 5.345)."""
        self.meeting, self.invite, self.meeting_after, self.picker.make = None, None, "", None
        self.make_row.close_it()

    def detach(self) -> None:
        self.attached = None
        self._not_dropped()
        self.render()
        self.line.setFocus()

    # ---- Enter ----
    def log_then_next(self) -> None:
        """Log, then next… (decision 761, Ctrl+Enter): log as Enter does, then the next step."""
        if self.next_step:
            self.submit()
            return
        self.then_next = True
        try:
            self.submit()
        finally:
            self.then_next = False

    def submit(self) -> None:
        """Check, keep, hide, then send (decision 590 A) or bring the draft back for the owner to send, then tell the app
        (decision 752). What stops it is said by its row (753); while it runs, a second press does nothing, nor one just
        after the window opened on a draft, or asked for Enter again, nor any once it's kept (release 5.325, decision 1592)."""
        if self.busy or self.over:
            return
        if self.clock() < self.hold_until:
            self.hold_until = self.clock() + HOLD_SECONDS  # presses in a row never get through
            return
        if not self.task and not self.next_step and not self.make_row.on:
            self.pick_task()
            return
        if self.form.meeting_ended():  # while the window was open: the ordinary form first (release 5.345)
            self.render()
            self.stop("content", ENDED_WORDS)
            self.adjustSize()
            self.hold_until = self.clock() + HOLD_SECONDS
            return
        stopped = ("task", "Name the task to make.") if self.make_row.on and not self.make_row.title.text().strip() else self.form.check()
        if stopped is not None:
            self.stop(*stopped)
            return
        then_next = self.then_next
        self.busy = True
        label = self.enter.text()
        self.enter.setText(LOGGING)
        self.enter.setEnabled(False)
        self.enter.repaint()
        asks = ""
        try:
            asks = self._still_goes_to()  # before anything is kept (release 5.325, decision 1592)
            asks = asks or self._still_the_meeting()  # the same for a meeting (release 5.345, decision 1764)
            done = None if asks else self._keep_next() if self.next_step else self._keep()
        finally:
            self.busy = False
            self.enter.setText(label)
            self.enter.setEnabled(True)
        if asks:
            self.render()
            self.stop("to", asks)
            self.adjustSize()
            self.hold_until = self.clock() + HOLD_SECONDS
            return
        if done is None:
            diagnose.note_enter(self.tried, "not kept")
            self._render_email(self.model())  # who it goes to may have been read, or not, just now: the button says what Enter does
            self._render_foot()
            return
        self.over = True
        if isinstance(done, progress.Next):
            self._after_next(done)
            return
        self._after(done)
        if then_next:
            self.open_next(done.task)

    def _still_goes_to(self) -> str:
        """Who the email goes to, read again from Outlook at Enter, before anything is kept (release 5.325, decision 1592): ""
        to go on, else what to say, with nothing logged or sent. Only when Enter would send: otherwise the owner does, in
        Outlook, where they see it. The draft's subject, index and place are read again too, for its sent copy (1593)."""
        if self.email is None or self.draft is None or self.next_step:
            return ""
        asks, came = "", ""
        if self.sends():
            self.draft.scratch = outlook.copy_path(self.ctx.fs, self.ctx.data_root)
            copy = outlook.read_draft(self.draft.item, self.draft.scratch)
            now, shown = recipients.of(copy), self.goes_to
            if not now.known and self.docrepos:
                self.goes_to = now  # logged, and it comes to the front (``sends`` is False now)
            elif now.nobody:
                asks, came = recipients.NOBODY_WORDS, "stopped: nobody in To, Cc or Bcc"
            elif not now.same(shown):  # unread both times is the same: the window has said so
                asks = (recipients.READ_NOW_WORDS if not shown.whole and now.whole
                        else recipients.UNREAD_NOW_WORDS if now.blank or (shown.whole and not now.whole) else recipients.CHANGED_WORDS)
                came = f"stopped: who it goes to {'changed' if asks == recipients.CHANGED_WORDS else 'read now' if now.whole else 'not read again'}"
            if copy is not None:
                self.draft.copy = copy
            if asks:
                self._shows(now)
                diagnose.note_enter(self.tried, came)
        outlook.look_again(self.draft)
        self.email = email_of(self.draft)
        return asks

    def _still_the_meeting(self) -> str:
        """The meeting in Outlook read again at Enter, before anything is kept (release 5.345, decision 1764): "" to go on, else
        what to say, with its new subject and time shown and nothing logged. One cancelled since
        logs nothing. Closed since, or not readable now, what was shown is logged, and what's said after says so."""
        invite, shown = self.invite, self.meeting
        if invite is None or shown is None or self.next_step:
            return ""
        now, how = outlook.invite_now(invite)
        self.meeting_after = ""
        if how == "cancelled":
            diagnose.note_enter(self.tried, "stopped: the meeting is cancelled")
            return CANCELLED_WORDS
        if now is None:
            what = "The meeting was closed" if invite.received else "The invite was closed"  # sent or not isn't known
            self.meeting_after = (f"{what} before Enter: what the window showed is logged." if how == "gone"
                                  else "Outlook didn't give its time again: what the window showed is logged.")
            return ""
        if now.same_time(shown):
            return ""
        mine = self.line.text().strip() != shown.line(self.today())
        invite.meeting = self.meeting = now
        self.form.meet_again(now)
        if not mine:
            self.line.setText(now.line(self.today()))
            self.filled = (now.line(self.today()), *self.filled[1:])
        diagnose.note_enter(self.tried, "stopped: the meeting changed")
        return "The meeting changed in Outlook since you looked, and nothing is logged yet. Check it, then press Enter again."

    def _shows(self, now: recipients.Held) -> None:
        """Show who it goes to now; Waiting on follows it while it's still who the email went to."""
        followed = self.form.people == self.form.to_people
        self.shown_before, self.goes_to = self.goes_to, now
        people = self._to_people(self.model()) if now.whole else self.form.to_people
        if followed and people and self.form.people:
            if self.filled and self.filled[1] == tuple(self.form.people):  # DocRepo's own change, not the owner's
                self.filled = (self.filled[0], tuple(people), *self.filled[2:])
            self.form.people = list(people)
        self.form.to_people = list(people)

    def stop(self, key: str, words: str) -> None:
        """Say what stops the save by its row, and put the cursor there."""
        key = key if key in PROBLEM_ROWS else "content"
        self.say(key, words)
        if key == "task":
            (self.make_row.title if self.make_row.on else self.task_button).setFocus()
        else:
            self.form.focus(key)

    def _keep(self) -> progress.Logged | None:
        """Keep it (``progress.log_progress``), with the form's values (decision 763)."""
        values = self.form.values()

        t_mail = self.request.t_mail if self.request is not None and self.draft is self.request.draft else None

        def keep():
            try:
                return progress.log_progress(self.ctx.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id=self.task or "",
                                             at=self.ctx.now(), email=self.email, kept=self.kept, attached=self.attached,
                                             t_mail=t_mail, dropped=self.dropped, own=self.own, make=self.make_row.value(), **values)
            except progress.NotAllKept as e:
                if self.make_row.on:  # made, with its Update: the next Enter goes on with it, and makes no second (decision 1776)
                    self.make_row.close_it()
                    self.form.set_task(e.task)
                    self.render()
                raise

        done = guarded(keep, self.task, self.stop, lambda capture: setattr(self, "kept", capture))
        if done is not None:
            self.kept = None
            self.clear_problems()
        return done

    def _keep_next(self) -> progress.Next | None:
        """Make the next step (``progress.log_next``, decision 761)."""
        back = self.form.back.day() if self.form.back.is_day() else None
        choice = self.choice if self.choice in dict(progress.BACK) else ""
        done = guarded(lambda: progress.log_next(
            self.ctx.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, parent=self.next_parent, title=self.line.text(),
            state=self.state_key, on=self.people, at=self.ctx.now(), today=self.choice == back_row.PUT, back=back, choice=choice),
            None, self.stop)
        if done is not None:
            self.clear_problems()
        return done

    def _after_next(self, done: progress.Next) -> None:
        """The next step made: the window goes, and the app is told."""
        usage_count.step("progress.next")  # release 5.322
        self.hide()
        m = self.model()
        t = m.task(done.task)
        under = m.tasks[self.next_parent].title if self.next_parent in m.tasks else ""
        where = f" under {under}" if under else ", a top-level task"
        wait = f", waiting on {waits.who(m, waits.current(m, done.task))}" if done.wait and waits.current(m, done.task) else ""
        when = ", on Today" if done.on_today else f", on Today {long_date(date.fromisoformat(done.reminder), self.today())}" if done.reminder else ""
        self.form.leave_next_step()
        self.app.progress_logged(done, f"Next step made{where}: {t.title}{wait}{when}.", False)

    def _after(self, done: progress.Logged) -> None:
        """Kept: the window goes first, then Outlook is asked (decision 752), then the app is told. The window holds
        nothing of Outlook's after (decision 751)."""
        usage_count.step("progress.logged")  # release 5.322
        sends = self.sends()
        draft, subject = self.draft, self.email.subject if self.email else ""
        attached, dropped = self.attached, self.dropped
        tried, unseen, shown = self.tried, self.unseen, self.goes_to
        on = self.ctx.settings.progress_sends
        self.draft = self.email = self.attached = None  # the window holds nothing of Outlook's (decision 751)
        self.request, self.docrepos, self.goes_to, self.tried = None, False, recipients.UNREAD, None
        self._not_dropped()
        invite, meeting, meeting_after = self.invite, self.meeting, self.meeting_after
        self._no_meeting()
        writing = invite is not None and not invite.received and not meeting_after  # to bring back (release 5.345, decision 1764)
        if draft is not None or writing:  # while DocRepo is still in front, Outlook is let come forward (release 5.198, decision 875)
            outlook.allow_outlook("Log progress")
        self.hide()  # before Outlook is asked, so no prompt of Outlook's sits under it (decision 752)
        said, trouble = said_after(self.model(), done, self.state_key, self.today()), False
        if meeting is not None:
            said += self._after_meeting(done, meeting, meeting_after)
            if writing and invite is not None:
                if outlook.show_invite(invite):  # whether it's sent isn't known, so it isn't said
                    said += " The invite is in front in Outlook."
        elif attached is not None:
            said = f"{said} {'The email was on the task already.' if done.already else 'The email is kept with it.'}"
            if dropped:
                said += self._categorise(attached, done.task)
        elif draft is None and unseen:  # looked for, and none seen: nothing was sent (release 5.325, decision 1593)
            said = f"{said} {unseen}"
        came = "logged, a meeting" if meeting is not None else "logged, no draft to send"
        if draft is not None:
            sent = False
            if sends:
                self._mark(progress.sending, done, subject, self.ctx.now())  # nothing of DocRepo's reads it on its way out (751)
                self.ctx.t_mail_sending()  # listening first, so its own send is heard (release 5.237, decision 1043)
                # who it goes to is read once more, on the very item sent, against what the window showed (release 5.325, 1592)
                draft.shown = shown
                try:
                    outlook.send_draft(draft)
                    sent, came = True, "logged and sent"
                    usage_count.step("progress.sent")  # release 5.322
                except outlook.OutlookError as e:
                    self.ctx.t_mail_refused(draft.entry_id)  # the send heard on the way isn't one (release 5.325, 1593)
                    self._mark(progress.not_sent, done)  # the owner sends it: watched as before
                    if isinstance(e, outlook.NotChecked):  # DocRepo's own stop, Outlook refused nothing
                        said, trouble = f"{said} {e} Check it and press Send in Outlook.", True
                        came = f"logged, stopped at {e.step}: {e.detail}"
                    else:
                        why = str(e).rstrip(".")
                        why = why if why.startswith("Outlook didn't send it") else f"Outlook didn't send it ({why})"
                        said, trouble = f"{said} {why}: press Send in Outlook.", True
                        came = f"logged, refused {f'at {e.step}, ' if e.step else ''}{outlook.error_codes(e)}"
            if sent:
                said = f"Sent, and l{said[1:]}"
            else:
                outlook.show_draft(draft)
                if not on:
                    said, came = f"{said} DocRepo didn't send it: Log progress sends is off in Settings. Press Send in Outlook.", "logged only: sending is off"
                elif not sends:
                    said, trouble = f"{said} DocRepo didn't send it: {recipients.not_known(shown).replace('DocRepo', 'it', 1)}. Check it and press Send in Outlook.", True
                    came = "logged only: who it goes to not read"
            del draft
            self.ctx.t_mail_opened()  # its sent copy is watched for (release 5.123)
        diagnose.note_enter(tried, came)
        if done.done_today and not done.back:  # decision 697: what Enter did says so, last
            said = f"{said} Done for today."
        self.app.progress_logged(done, said, trouble)

    def _after_meeting(self, done: progress.Logged, meeting: Meeting, after: str) -> str:
        """What's said of the meeting once it's logged (release 5.345), a space first: what became of it, and its link."""
        said = f" {after}" if after else ""
        if done.linking is not None and done.linking.how == meetings.KEPT:
            said += f" “{meeting.subject}” stays linked to {meetings.target_name(self.model(), done.linking.other)}."
        return said

    def _categorise(self, email: EmailItem, task: str) -> str:
        """With Settings' "Mark filed emails in Outlook" on, the dropped email gets its task's name as a category, as a dropped
        email does at a capture's Save (release 5.334, decision 1638); what to say of it, a space first."""
        if not self.ctx.settings.outlook_categories:
            return ""
        marked, trouble = outlook.mark_filed([(email, task)], self.model(), self.ctx.settings.outlook_category_colour)
        return (" Marked 1 email in Outlook with its task's name." if marked else "") + "".join(f" {t}" for t in trouble)

    def _mark(self, how, done: progress.Logged, *args) -> None:
        """Mark the kept draft around the send (decision 751). The log is kept already, so a database too busy for the
        mark is only logged: the draft is then looked at as before."""
        try:
            how(self.ctx.conn, done, *args)
        except sqlite3.Error as e:
            log.warning("Log progress: the draft's mark wasn't kept (%s)", type(e).__name__)

