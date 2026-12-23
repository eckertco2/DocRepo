"""Pack out's pass on Process with Copilot's step 7, and Draft the request… (release 5.300; the design workspace's
``docs/mods/meeting-emails-plan.md``, RQ4, RQ10 and RQ11, and PO1 to PO3). Drawing only: where the pass is comes from
``docrepo.request_pass``.

- **``PassAsk``** is step 7's ask (PO1): each open follow-up task the settled file made, then the summary email, 5.299's
  ``AskForm`` under it while it's ticked. Since release 5.310 (the design workspace's
  ``docs/mods/meeting-workspace-build-plan.md``, decision 1493) nothing starts ticked, and Ask waits until something is;
  asked again, it starts as asked before, but for each request already opened or set aside. The owner's own say "yours to
  do". With no follow-up to show it's the summary's form alone, on. Six are drafted at a time (PO2).
- **The pass** (PO3, RQ10): the card's head "3 of 6 sent", then the email it's on: the summary as 5.299 drew it, then
  each request, waiting for its draft (meeting-email's command), its draft in (Read the request), or opened and not
  logged (Log progress…); Set aside on each. Draft the next N and Leave the rest once the pass reaches the last asked.
  Its done line lists what waits on whom, what was closed, what was logged, set aside, and what's the owner's own.
- **Draft the request…** (RQ11) on New T-mail's arrow and the task page's More, for an open task a settled file made:
  the guide on step 7, the ask ready again with only that task ticked; with its draft in, **Read the request draft**.

No People field takes the focus when anything here is drawn (after the pictures of 5.299): the default button does.
"""
from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from docrepo import meeting_email as me
from docrepo import meeting_guide as mg
from docrepo import request_pass as rp
from docrepo.ui.icons import icon

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.meeting_guide import GuideWindow

#: The ask's words (PO1, PO2).
SUMMARY_TICK = "The summary email"
REQUESTS_HEAD = "Requests: one email to each follow-up's owner, asking what it asks"
YOURS = "yours to do"
NO_OWNER = "no owner"
TICK_FIRST = "Tick what to draft"  # beside Ask, while nothing is (release 5.310)
SIX_NOTE = "Six are drafted at a time: Draft the next ones comes once you reach the sixth."
#: The pass's words (PO3, RQ10).
LOG_IT = "Opened in Outlook{when}. Log progress on it: the line and the state are ready."
MORE_LINE = ("The requests asked are sent or set aside. Draft the next {n}: DocRepo writes what to draft for them into the "
             "pack, for meeting-email.")
LEAVE_TIP = "Don't draft the rest: Pack out is done without them"
#: RQ11's menu lines.
DRAFT_REQUEST = "Draft the request…"
READ_REQUEST = "Read the request draft"


def _label(text: str, name: str, wrap: bool = True) -> QLabel:
    out = QLabel(text, objectName=name)
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setWordWrap(wrap)
    return out


def _link(words: str, act, tip: str = "") -> QPushButton:
    b = QPushButton(words, objectName="link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setToolTip(tip)
    b.clicked.connect(lambda _=False: act())
    return b


# ---- the ask (PO1, PO2) ----
class Tick(QWidget):
    """A tick whose words wrap (after the pictures of 5.300: a QCheckBox's own text can't, so a long title ran the card past
    the guide's 480 px): a checkbox with no text, and a word-wrapping label beside it that toggles it when clicked. It
    answers as the checkbox did: ``isChecked``, ``setChecked``, ``toggled`` and ``text`` (the label's words)."""

    def __init__(self, words: str, tip: str = "") -> None:
        super().__init__(objectName="mgTick")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.box = QCheckBox()
        self.label = QLabel(words)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)  # a task's title is its owner's words, never markup
        self.label.mousePressEvent = lambda _e: self.box.toggle()  # type: ignore[method-assign]
        h.addWidget(self.box, 0, Qt.AlignmentFlag.AlignTop)
        h.addWidget(self.label, 1)
        self.toggled = self.box.toggled
        if tip:
            self.setToolTip(tip)

    def isChecked(self) -> bool:  # noqa: N802 - the checkbox's name
        return self.box.isChecked()

    def setChecked(self, on: bool) -> None:  # noqa: N802
        self.box.setChecked(on)

    def text(self) -> str:
        return self.label.text()


class PassAsk(QWidget):
    """Step 7's ask: the follow-ups' ticks, then the summary's and 5.299's form (see the module's notes). ``ticked`` and
    ``summary_on`` are what starts ticked: nothing, unless it's asked again or drawn again. ``summary_was`` is whether
    the summary was on when the form first opened, kept through a redraw. ``kept()`` is what it holds, for a redraw;
    ``grew`` says its height changed, and ``picked`` that a tick did."""

    grew = Signal()
    picked = Signal()

    def __init__(self, browse: BrowseWindow, part: me.Part, follow: list[rp.FollowUp], ticked: Collection[str] = (),
                 summary_on: bool = False, summary_was: bool | None = None) -> None:
        from docrepo.ui.meeting_email import AskForm  # it imports the guide's module, which imports this one

        super().__init__(objectName="mgPicks")
        self.browse = browse
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        shown = [f for f in follow if f.open]
        self.ticks: dict[str, Tick] = {}
        self.note = _label(SIX_NOTE, "mgNote")
        if shown:
            v.addWidget(_label(REQUESTS_HEAD, "prepKey"))
            m = browse.model()
            for f in shown:
                who = m.person_name(f.owner) if f.owner and f.owner in m.people else NO_OWNER
                words = f"{f.task} {f.title} · {who}" + (f" · {YOURS}" if f.mine else "")
                box = Tick(words, f"Ask meeting-email for a request to {who}" if f.owner else
                           "It has no owner: give it one, or the request goes to someone at the meeting")
                box.setChecked(f.task in ticked)
                box.toggled.connect(lambda _=False: self._counted())
                self.ticks[f.task] = box
                v.addWidget(box)
            v.addWidget(self.note)
            v.addSpacing(6)  # with the layout's own, a gap between the requests and the summary
        # The summary last: the follow-ups are what's picked most (release 5.310, decision 1493).
        self.summary = Tick(SUMMARY_TICK)  # as the requests' ticks, so their words share a left edge
        self.summary.setChecked(summary_on or not shown)
        self.summary_was = self.summary.isChecked() if summary_was is None else summary_was
        self.form = AskForm(browse, part)
        self.form.grew.connect(self.grew.emit)
        self.summary.toggled.connect(lambda _=False: self._counted())
        v.addWidget(self.summary)
        v.addWidget(self.form)
        self.summary.setVisible(bool(shown))  # with no follow-up to ask about, it's 5.299's ask: the summary only
        self._counted()

    def _counted(self) -> None:
        self.note.setVisible(len(self.tasks()) > rp.MAX_ROUND)
        self.form.setVisible(self.summary.isChecked())  # its people and parameters are the summary's alone
        self.grew.emit()
        self.picked.emit()

    # 5.299's form's fields, as the guide and its tests name them
    to = property(lambda self: self.form.to)
    cc = property(lambda self: self.form.cc)
    combos = property(lambda self: self.form.combos)

    def part(self) -> me.Part:
        return self.form.part()

    def parts(self) -> list[me.Part]:
        """The summary's part when it's ticked, else none (PO1)."""
        return [self.form.part()] if self.summary.isChecked() else []

    def tasks(self) -> list[str]:
        """The follow-ups ticked, in order."""
        return [t for t, box in self.ticks.items() if box.isChecked()]

    def anything(self) -> bool:
        """Whether anything is ticked to ask for."""
        return self.summary.isChecked() or bool(self.tasks())

    def first(self) -> QWidget:
        """Where the keys start while nothing is ticked: the first follow-up's tick."""
        return next(iter(self.ticks.values()), self.summary).box

    def tick_only(self, tasks: list[str]) -> None:
        for t, box in self.ticks.items():
            box.setChecked(t in tasks)

    def kept(self) -> tuple[me.Part, list[str], bool, bool]:
        return self.form.part(), self.tasks(), self.summary.isChecked(), self.summary_was


def ask_widget(guide: GuideWindow, po: me.PackOut | None, ps: rp.Pass | None) -> PassAsk:
    """Step 7's ask as it starts, nothing ticked (release 5.310, decision 1493), or as it held before a redraw
    (``guide.ask_kept``), or as asked before when asking again: the summary if it was asked, and each request asked or
    waiting its turn, but for those opened or set aside, which would otherwise be drafted a second time."""
    b = guide.browse
    follow = ps.follow if ps is not None else []
    kept = guide.ask_kept
    if kept is not None:
        part, ticked, summary_on, summary_was = kept
    else:
        ask = po.ask if po is not None else None
        part = ask.parts[0] if ask is not None and ask.parts else me.starting_part(b.model(), guide.meeting, b.ctx.settings.me)
        before = [*ask.asked_tasks(), *ask.waiting_tasks()] if ask is not None else []
        done = rp.handled(b.conn, guide.meeting, before)
        ticked, summary_on, summary_was = [t for t in before if t not in done], ask is not None and bool(ask.parts), None
    return PassAsk(b, part, follow, ticked, summary_on, summary_was)


# ---- the pass (PO3, RQ10) ----
def head(lay: QVBoxLayout, ps: rp.Pass) -> None:
    """The card's head (PO3): "1 of 4 sent", when there's a request."""
    if ps.requests:
        lay.addWidget(_label(ps.head(), "mgCardHead"))


def request_card(guide: GuideWindow, card: QWidget, lay: QVBoxLayout, step: mg.Step, ps: rp.Pass, r: rp.Request) -> None:
    """The request the pass is on: waiting for its draft (the command), its draft in (Read the request), a draft that
    can't be used (why, Details… and the command again), or opened and not logged (Log progress…); Set aside."""
    from docrepo.ui.meeting_guide import _label as g_label  # the guide's own look

    b = guide.browse
    f = r.follow
    lay.addWidget(g_label(rp.task_line(b.model(), f) if f is not None else r.task, "mgLine"))
    state = r.state
    if state == rp.WAITING:
        if step.line:
            card.setProperty("tone", "caution")
            lay.addWidget(g_label(step.line, "mgLine"))
        guide._command(lay, mg.PACK_OUT, mg.ASKED_LEAD)
        lay.addWidget(g_label(f"Waiting for {r.task}-email.json in Copilot's folder…", "mgNote"))
    elif state == rp.STOPPED:
        card.setProperty("tone", "caution")
        report = r.report
        assert report is not None
        lay.addWidget(g_label(me.check_line(report), "mgLine"))
        codes = list(dict.fromkeys(x.kind for x in report.problems))
        if codes:
            lay.addWidget(g_label(" · ".join(codes), "mgCode"))
        row = QHBoxLayout()
        row.addWidget(_link("Details…", lambda: open_request(b, guide.meeting, r.task, guide),
                            "The email window, which says why it can't be used"))
        row.addStretch(1)
        lay.addLayout(row)
        guide._command(lay, mg.PACK_OUT, mg.PACK_OUT_AGAIN)
    elif state == rp.READY:
        report = r.report
        assert report is not None
        lay.addWidget(g_label(me.check_line(report), "mgLine"))
        warned = list(dict.fromkeys(x.kind for x in report.warnings))
        if warned:
            lay.addWidget(g_label(" · ".join(warned), "mgCode"))
        _primary(guide, lay, "Read the request", lambda: open_request(b, guide.meeting, r.task, guide),
                 "Open the request to read and edit, tick its files, then Open in Outlook there (Enter)")
        lay.addWidget(g_label(mg.READ_REQUEST_NOTE, "mgNote"))
    elif state == rp.OPENED_STATE:
        when = f" at {r.done.opened[11:16]}" if r.done is not None and r.done.opened else ""
        lay.addWidget(g_label(LOG_IT.format(when=when), "mgLine"))
        _primary(guide, lay, "Log progress…", lambda: log_it(b, r),
                 "Log progress on the request: Enter there sends it when Settings let it (Enter)")
    row = QHBoxLayout()
    row.setSpacing(14)
    if state != rp.OPENED_STATE:
        row.addWidget(_link("Set aside", lambda: set_aside(guide, r), "Don't send this request: the pass goes on to the next"))
    else:
        row.addWidget(_link("Logged elsewhere? Set aside", lambda: set_aside(guide, r),
                            "The pass goes on without logging it here"))
    if ps.at_last():
        _more_links(guide, row, ps)
    row.addStretch(1)
    lay.addLayout(row)


def more_card(guide: GuideWindow, lay: QVBoxLayout, ps: rp.Pass) -> None:
    """Every request asked is done and more are ticked (PO2): Draft the next N, and Leave the rest."""
    from docrepo.ui.meeting_guide import _label as g_label

    n = min(rp.MAX_ROUND, len(ps.waiting()))
    lay.addWidget(g_label(MORE_LINE.format(n=n), "mgLine"))
    _primary(guide, lay, f"Draft the next {n}", lambda: draft_next(guide),
             "Write what to draft for the next requests into the pack, for meeting-email (Enter)")
    row = QHBoxLayout()
    row.addWidget(_link("Leave the rest", lambda: leave_rest(guide), LEAVE_TIP))
    row.addStretch(1)
    lay.addLayout(row)


def _more_links(guide: GuideWindow, row: QHBoxLayout, ps: rp.Pass) -> None:
    n = min(rp.MAX_ROUND, len(ps.waiting()))
    row.addWidget(_link(f"Draft the next {n}", lambda: draft_next(guide),
                        "Ask meeting-email for the next requests now, while you finish these"))
    row.addWidget(_link("Leave the rest", lambda: leave_rest(guide), LEAVE_TIP))


def _primary(guide: GuideWindow, lay: QVBoxLayout, words: str, act, tip: str) -> None:
    row = QHBoxLayout()
    row.setSpacing(8)
    go = QPushButton(words, objectName="primary" if guide.default_button is None else "")
    go.setToolTip(tip)
    go.clicked.connect(lambda _=False: act())
    row.addWidget(go)
    row.addStretch(1)
    lay.addLayout(row)
    if guide.default_button is None:
        guide.default_button = go


def done_panel(guide: GuideWindow, into: QVBoxLayout, ps: rp.Pass) -> None:
    """The pass's last panel (PO3), under step 7's done line: each head and its lines."""
    from docrepo.ui.meeting_guide import _label as g_label

    for name, lines in rp.last_panel(ps, guide.browse.model()):
        into.addWidget(g_label(name, "prepKey"))
        for line in lines:
            into.addWidget(g_label(line, "mgNote"))


# ---- what the pass's buttons do ----
def set_aside(guide: GuideWindow, r: rp.Request) -> None:
    b = guide.browse
    rp.set_aside(b.conn, guide.meeting, r.task, r.round.digest if r.round else "", r.digest, b.ctx.now())
    guide.reread()
    guide.say(f"The request on {r.task} set aside.")


def draft_next(guide: GuideWindow) -> None:
    """Draft the next N (PO2): a run more, with the summary's part when its draft isn't in yet."""
    from docrepo.meeting_pack import PackError

    b, ctx = guide.browse, guide.browse.ctx
    p = guide.progress
    ps = p.requests if p is not None else None
    if ps is None:
        return
    tasks = ps.waiting()[:rp.MAX_ROUND]
    summary_too = ps.summary_asked and not ps.summary.finished and ps.summary.report is None
    try:
        me.add_round(b.conn, ctx.data_root, ctx.fs, b.model(), guide.meeting, tasks, ctx.now(), summary_too)
    except (me.AskError, PackError) as e:
        guide.say(str(e), True)
        return
    except OSError as e:
        guide.say(f"The ask couldn't be written into the pack ({type(e).__name__}).", True)
        return
    guide.copied_kind = None
    guide.reread()
    guide.say(f"Asked for {len(tasks)} more request{'s' if len(tasks) != 1 else ''}: {me.ASK_FILE} is in the pack again.")


def leave_rest(guide: GuideWindow) -> None:
    me.leave_rest(guide.browse.conn, guide.meeting)
    guide.reread()
    guide.say("The rest of the requests left undrafted.")


def log_it(browse: BrowseWindow, r: rp.Request) -> None:
    """Log progress… on a request opened and not logged (PO3): on the request DocRepo just opened, when it's the one this
    session opened and still the one to log (``rp.fresh``: not logged, nor sent, nor taken over, and Outlook still has its
    draft, read again so Log progress shows who it goes to now; so Enter may send it, RQ8 (a)); else on its task, with no
    email, and the stale one is dropped (after a separate review of 5.300)."""
    from docrepo import outlook

    last = getattr(browse, "last_request", None)
    if isinstance(last, rp.LogRequest) and rp.fresh(browse.conn, last, r):
        copy = outlook.read_draft(last.draft.item, outlook.copy_path(browse.ctx.fs, browse.ctx.data_root))
        if copy is not None:  # gone from Outlook (deleted, or sent and moved) when it can't be read
            last.draft.copy = copy
            browse.ctx.log_request(last)
            return
    browse.last_request = None
    email = r.email()
    browse.ctx.log_progress(task=r.task, state=rp.STATES.get(email.state, None) if email is not None else None)


def open_request(browse: BrowseWindow, meeting_id: str, task_id: str, parent: QWidget | None = None) -> QWidget:
    """The email window on a request (RQ4)."""
    from docrepo.ui.meeting_email import open_email

    return open_email(browse, meeting_id, parent, task=task_id)


# ---- Draft the request… (RQ11) ----
def draft_request(browse: BrowseWindow, meeting_id: str, task_id: str) -> None:
    """The guide on step 7 with the ask ready again, only this task ticked and the summary not."""
    from docrepo.ui.meeting_guide import open_guide

    guide = open_guide(browse, meeting_id, browse)
    p = guide.progress
    po = p.pack_out if p is not None else None
    part = po.ask.parts[0] if po is not None and po.ask is not None and po.ask.parts else \
        me.starting_part(browse.model(), meeting_id, browse.ctx.settings.me)
    guide.ask_form = None  # drawn as it stands, a form already open would be kept in place of this one
    guide.asking, guide.ask_kept, guide.scroll_due = True, (part, [task_id], False, False), True
    guide.draw()


def _draft_in(browse: BrowseWindow, meeting: str, task_id: str) -> bool:
    """Whether this follow-up's request draft is in, to read (RQ11)."""
    ctx = browse.ctx
    try:
        ps = rp.read(browse.conn, ctx.data_root, ctx.settings, browse.model(), meeting)
    except Exception:  # noqa: BLE001 - a menu line, never an exception in a Qt slot
        return False
    r = next((x for x in ps.requests if x.task == task_id), None)
    return r is not None and r.state in (rp.READY, rp.STOPPED)


def add_menu(browse: BrowseWindow, task_id: str, menu: QMenu) -> None:
    """RQ11's line on a menu, for an open task a meeting's live settled file made: Draft the request…, or with its draft
    in, Read the request draft. Which is read when the menu opens, so drawing a page reads no draft."""
    ctx = browse.ctx
    try:
        meeting = rp.made_by(browse.conn, ctx.data_root, browse.model(), task_id)
    except Exception:  # noqa: BLE001 - a menu line, never an exception in a Qt slot
        return
    if meeting is None:
        return
    menu.setToolTipsVisible(True)
    a = menu.addAction(icon("mail"), DRAFT_REQUEST)
    a.setToolTip(f"Ask meeting-email for a request from this follow-up of {meeting}, in Process with Copilot")

    def showing() -> None:
        ready = _draft_in(browse, meeting, task_id)
        a.setText(READ_REQUEST if ready else DRAFT_REQUEST)
        a.setToolTip(f"meeting-email's request for this follow-up of {meeting}: read and edit it, then Open in Outlook"
                     if ready else f"Ask meeting-email for a request from this follow-up of {meeting}, in Process with "
                     "Copilot")

    def chosen() -> None:
        if a.text() == READ_REQUEST:
            open_request(browse, meeting, task_id, browse)
        else:
            draft_request(browse, meeting, task_id)

    menu.aboutToShow.connect(showing)
    a.triggered.connect(lambda _=False: chosen())
