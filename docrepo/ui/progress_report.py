"""The progress report's window (release 5.294, the design workspace's ``docs/mods/reports-handover-plan.md``, decisions
1443 to 1445): the report as it reads, in rich text, its window on top, and Copy and Close. What it says is
``docrepo/progress_report.py``'s.

- **Where it's made** (decision 1443): **Make report** on Activity's controls (Activity's window, grouping, People and
  Labels; What doesn't narrow it), **Progress report…** on a task page's More and the work window's More (Activity's
  window, the task and everything under it, by project), and **Make this week's report** on the weekly review's Done step
  (This week, by project, no filters).
- **Its window** (decision 1444): This week, Last week, The last 7 days, Since the last report (when one is kept, decision
  1445) and From and to…; changing it makes the report again. It's the report's own: Activity's stays as it was.
- **Copy** puts the report on the clipboard as rich text and as Markdown together (``clip.put``), then keeps it in
  ``Reports`` in the data root, never over another; the window's line says so. A report only looked at isn't kept.
- **Email** (decision 1446, the owner's yes of 2026-12-18), beside Copy: the report's words as plain lines in a new
  Outlook email, its Subject filled and To left for the owner; opening it sends nothing. A report on one task (or of one block that's
  a task's) is a T-mail of kind ``report`` on that task, kept as Ask for an update's is (``t_mails.report_t_mail``); any
  other is a new email with no tag, only its subject kept (``outlook.filled_email``). An emailed report is kept in ``Reports`` as
  a copied one is.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from docrepo import activity, usage_count
from docrepo import progress_report as pr
from docrepo.activity import Filter
from docrepo.dates import to_date
from docrepo.safe_fs import WriteRefused
from docrepo.ui import clip, tokens
from docrepo.ui.style import style_sheet
from docrepo.ui.widgets import DateField

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: Shows the window, waiting until it closes. Tests replace it, so no window is shown and they can work it.
SHOW: Callable[[ReportWindow], None] | None = None


def report_css() -> str:
    """The report's look in the window: its headings on the type scale. Read when it's drawn; the words take the window's
    palette, so the theme reaches them. What's copied has none of it."""
    return (f"h2 {{ font-size: {tokens.SUBTITLE}pt; font-weight: 600; margin-bottom: {tokens.SPACE['s']}px; }}"
            f"h3 {{ font-size: {tokens.VIEW_TITLE}pt; font-weight: 600; margin-top: {tokens.SPACE['xl']}px; "
            f"margin-bottom: {tokens.SPACE['xs']}px; }}"
            f"p {{ margin-top: {tokens.SPACE['xs']}px; margin-bottom: {tokens.SPACE['xs']}px; }}"
            f"ul {{ margin-top: 0; margin-bottom: {tokens.SPACE['s']}px; }}")


class ReportWindow(QDialog):
    """A progress report: what it's of, its window, the report, and Copy and Close (decision 1444)."""

    def __init__(self, parent: QWidget | None, w: BrowseWindow, *, scope: str | None = None, how: str = "top",
                 people: Sequence[str] = (), labels: Sequence[str] = (), win: str = "week", start: str | None = None,
                 end: str | None = None) -> None:
        super().__init__(parent)
        self.w, self.scope, self.how = w, scope, how
        self.filter = Filter(tuple(people), tuple(labels))
        self.what = pr.title_of(w.model(), how, scope)
        self.setObjectName("progressReport")
        self.setWindowTitle(pr.heading(self.what))
        self.setModal(True)
        self.setStyleSheet(style_sheet())
        self.resize(tokens.SIZE["report_width"], tokens.SIZE["report_height"])
        self.setMinimumWidth(tokens.SIZE["report_min_width"])
        #: What's shown, as copied: its Markdown and HTML, and each report kept from this window.
        self.markdown = self.html = self.plain = ""
        self.blocks: list[pr.Block] = []
        self.kept: list = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_head(win, start, end))
        lay.addWidget(self._build_view(), 1)
        lay.addWidget(self._build_foot())
        self.remake()
        self.copy_button.setFocus()

    # ---- its parts ----
    def _build_head(self, win: str, start: str | None, end: str | None) -> QWidget:
        head = QFrame(objectName="reportHead")
        v = QVBoxLayout(head)
        s = tokens.SPACE
        v.setContentsMargins(s["xxl"], s["xl"], s["xxl"], s["l"])
        v.setSpacing(s["m"])
        self.title_label = QLabel(pr.heading(self.what), objectName="reportTitle")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.title_label.setWordWrap(True)
        v.addWidget(self.title_label)
        row = QHBoxLayout()
        row.setSpacing(s["m"])
        self.show_box = QComboBox()
        self.show_box.setAccessibleName("Show")
        row.addWidget(self.show_box)
        self.from_field, self.to_field = DateField(), DateField()
        for box, name in ((self.from_field, "From"), (self.to_field, "To")):
            box.setAccessibleName(name)
            box.edited.connect(self._dates_edited)
            row.addWidget(box)
        row.addStretch(1)
        v.addLayout(row)
        self._fill_windows(win)
        today = self.w.today()
        first, last = activity.window(win, today, to_date(start) if start else None, to_date(end) if end else None, self.last())
        self.from_field.set_value(first.isoformat())
        self.to_field.set_value(last.isoformat())
        self.show_box.currentIndexChanged.connect(self._window_changed)
        return head

    def _build_view(self) -> QTextBrowser:
        self.view = QTextBrowser(objectName="reportView")
        self.view.setReadOnly(True)
        self.view.setOpenLinks(False)
        self.view.document().setDefaultStyleSheet(report_css())
        self.view.setAccessibleName(pr.NAME)
        return self.view

    def _build_foot(self) -> QWidget:
        foot = QFrame(objectName="reportFoot")
        row = QHBoxLayout(foot)
        s = tokens.SPACE
        row.setContentsMargins(s["xxl"], s["l"], s["xxl"], s["l"])
        row.setSpacing(s["m"] + s["xs"])
        self.said = QLabel(objectName="reportSaid")
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        self.said.setWordWrap(True)
        row.addWidget(self.said, 1)
        self.close_button = QPushButton("Close")
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.reject)
        row.addWidget(self.close_button)
        # Where the report goes from here: Email (decision 1446), then Copy, the primary.
        self.sends = QHBoxLayout()
        self.sends.setSpacing(s["m"] + s["xs"])
        self.email_button = QPushButton(pr.EMAIL)
        self.email_button.setAutoDefault(False)
        self.email_button.clicked.connect(self.email)
        self.sends.addWidget(self.email_button)
        self.copy_button = QPushButton("Copy", objectName="primary")
        self.copy_button.setToolTip(f"Copy it as rich text and as Markdown, and keep it in {pr.REPORTS} in the data root")
        self.copy_button.setDefault(True)
        self.copy_button.clicked.connect(self.copy)
        self.sends.addWidget(self.copy_button)
        row.addLayout(self.sends)
        return foot

    # ---- its window ----
    def last(self) -> date | None:
        return pr.last_report(self.w.ctx.data_root)

    def _fill_windows(self, win: str) -> None:
        """The Show menu: Activity's windows, Since the last report only when one is kept."""
        last = self.last()
        self.show_box.blockSignals(True)
        self.show_box.clear()
        for key, label in activity.WINDOWS:
            if key != "since" or last is not None:
                self.show_box.addItem(f"Show: {label[0].lower()}{label[1:]}", key)
        self.show_box.setCurrentIndex(max(0, self.show_box.findData(win)))
        self.show_box.blockSignals(False)
        self._sync_dates()

    def choice(self) -> str:
        return self.show_box.currentData() or "week"

    def span(self) -> tuple[date, date]:
        a, b = self.from_field.value(), self.to_field.value()
        return activity.window(self.choice(), self.w.today(), to_date(a) if a else None, to_date(b) if b else None, self.last())

    def _sync_dates(self) -> None:
        rng = self.choice() == "range"
        self.from_field.setVisible(rng)
        self.to_field.setVisible(rng)

    def _window_changed(self) -> None:
        if self.choice() == "range":  # From and to… starts from the window shown
            first, last = self.shown_span
            self.from_field.set_value(first.isoformat())
            self.to_field.set_value(last.isoformat())
        self._sync_dates()
        self.remake()

    def _dates_edited(self) -> None:
        if self.choice() == "range" and all(b.is_valid() and b.value() for b in (self.from_field, self.to_field)):
            self.remake()

    # ---- the report ----
    def remake(self) -> None:
        """The report made again for the window chosen."""
        w, today = self.w, self.w.today()
        self.shown_span = span = self.span()
        self.blocks = blocks = pr.make(w.model(), today, span, self.how, self.filter, self.scope, w.content_of)
        self.markdown = pr.markdown(blocks, span, today, self.what)
        self.html = pr.html(blocks, span, today, self.what)
        self.plain = pr.plain(blocks, span, today, self.what)
        self.view.setHtml(self.html)
        task = self.email_task()
        self.email_button.setToolTip(
            f"A T-mail on {w.model().task(task).title} with the report in it, To left for you to fill in and send" if task
            else "A new email with the report in it, To left for you to fill in and send")

    def copy(self) -> None:
        """Copy (decision 1444): rich text and Markdown on the clipboard together, then the report kept in ``Reports``,
        never over another. A report that can't be kept is still copied, and the line says why."""
        clip.put(self.html, self.markdown)
        usage_count.step("report.copy")  # release 5.322
        kept, why = self._keep()
        if kept is None:
            self._say(f"Copied. It couldn't be kept in {pr.REPORTS} ({why}).", error=True)
            return
        self._say(f"Copied; kept in {pr.REPORTS} as {kept}.")

    def email_task(self) -> str | None:
        """The task an emailed report is a T-mail on (decision 1446): the task a report on one task is of, whatever blocks
        it has inside, or the task of a report's one block when it's a task's; else None, for an email with no tag."""
        if self.scope is not None:
            return self.scope
        if len(self.blocks) == 1 and self.blocks[0].task in self.w.model().tasks:
            return self.blocks[0].task
        return None

    def email(self) -> None:
        """Email (decision 1446): the report's plain lines in a new Outlook email above the owner's signature, its Subject
        filled, To left for the owner to fill in and send; one task's as a T-mail of kind ``report``, any other untagged. Then the
        report is kept in ``Reports``, as Copy keeps it. Outlook's refusal is said on the window's line, and nothing is
        kept."""
        from docrepo import conversations, outlook, request_pass
        from docrepo.ui import t_mails

        w, today, span = self.w, self.w.today(), self.shown_span
        task = self.email_task()
        title = w.model().task(task).title if task else None
        subject = pr.subject(self.what, span, today, title)
        lines: list[str] = []
        trouble = False
        try:
            if task is not None:
                asked, t_mail = t_mails.report_t_mail(w, task, subject, self.plain)
                placed = asked.words
                lines.append(f"Opened a T-mail on {title} in Outlook: fill in To, then send it.")
                tagged = conversations.key(asked.opened.index) or (t_mail is not None and asked.opened.entry_id)
                if not tagged:
                    lines.append(f"Outlook gave it no conversation index, so its replies won't find {title} by themselves.")
                    trouble = True
            else:
                placed = outlook.filled_email(subject, self.plain)
                # It has no place or index to know it by, only its subject (release 5.325, decision 1592).
                request_pass.remember_mail(w.conn, "", "", None, "", "", "", subject)
                lines.append("Opened a new email in Outlook: fill in To, then send it.")
        except outlook.OutlookError as e:
            self._say(f"{pr.EMAIL}: {e}", error=True)
            return
        usage_count.step("report.email")  # release 5.322
        if not placed:  # the window's report, for pasting above the signature
            clip.put(self.html, self.markdown)
            lines.append("Outlook didn't take the words, so the report is on the clipboard: paste it above your signature.")
            trouble = True
        kept, why = self._keep()
        lines.append(f"Kept in {pr.REPORTS} as {kept}." if kept else f"It couldn't be kept in {pr.REPORTS} ({why}).")
        self._say(" ".join(lines), error=trouble or kept is None)

    def _keep(self) -> tuple[str | None, str]:
        """The report kept in ``Reports`` (decision 1444), never over another: (its file's name, "") or (None, why not).
        Since the last report is offered once one is kept."""
        ctx = self.w.ctx
        try:
            path = pr.keep(ctx.fs, ctx.data_root, self.markdown, ctx.now(), self.what)
        except (OSError, WriteRefused) as e:
            return None, type(e).__name__
        self.kept.append(path)
        self._fill_windows(self.choice())  # Since the last report, now that one is kept
        return path.name, ""

    def _say(self, words: str, error: bool = False) -> None:
        self.said.setText(words)
        self.said.setProperty("error", error)
        self.said.style().unpolish(self.said)
        self.said.style().polish(self.said)


def open_report(w: BrowseWindow, *, scope: str | None = None, how: str = "top", window: tuple[str, str | None, str | None] | None = None,
                people: Sequence[str] = (), labels: Sequence[str] = (), parent: QWidget | None = None) -> ReportWindow | None:
    """A progress report's window over ``parent`` (the browse window, or a work window): of ``scope`` and everything under it
    when given, else of what Activity groups by ``how``; ``window`` is (its key, From, To), This week by default."""
    m = w.model()
    if scope is not None and (scope not in m.tasks or m.task(scope).discarded):
        return None
    win, start, end = window or ("week", None, None)
    dialog = ReportWindow(parent or w, w, scope=scope, how=how, people=people, labels=labels, win=win, start=start, end=end)
    (SHOW or (lambda d: d.exec()))(dialog)
    if dialog.kept and getattr(w, "view", None) == "activity":
        w.render_list()  # Activity's Show offers Since the last report now
    return dialog


def from_activity(w: BrowseWindow) -> ReportWindow | None:
    """Make report, on Activity's controls: Activity's window, grouping, People and Labels (decision 1443)."""
    a = w.act
    return open_report(w, how=a["group"], window=(a["win"], a["from"], a["to"]), people=a["people"], labels=a["labels"])


def for_task(w: BrowseWindow, task_id: str, parent: QWidget | None = None) -> ReportWindow | None:
    """Progress report…, on a task page's More or a work window's: the task and everything under it, by project, in
    Activity's window (decision 1443)."""
    a = w.act
    return open_report(w, scope=task_id, window=(a["win"], a["from"], a["to"]), parent=parent)


def this_week(w: BrowseWindow) -> ReportWindow | None:
    """Make this week's report, on the weekly review's Done step: This week, by project, no filters (decision 1443)."""
    return open_report(w, how="top", window=("week", None, None))
