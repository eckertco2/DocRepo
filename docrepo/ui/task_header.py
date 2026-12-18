"""The task page's header (release 5.84, the task pane review's T2; made calmer in release 5.113, the task panel plan in
the design workspace's ``docs/mods/task-panel-plan.md``).

The facts above the notes: the path, the title and the description, then the **facts grid** (its state and flags, its
dates, its people and its labels, each a grey name beside its value, release 5.113's decision 422), as one HTML part;
the **status block** (``docrepo.ui.status_block``, the work window's too since release 5.229, decision 1014): the status
as a soft panel (no bar since release 5.185, the redesign's decision 859), its History behind the fold at its right (the
owner's stage two: a status panel that opens to its updates) and its commands as small buttons under its words;
then one **section** per group (Key dates, Agenda, Subtasks, Decisions since
release 5.124, Email conversations since release 5.122, Links, Files, Details), stacked in that order, open or closed. Every section's head
is the same row: a chevron hanging in the margin, the title, a count or a few words, and its one command at the right;
so the title, the grid, the sections, the notes and the history all start on one left edge (decision 423). Which groups
are open is the owner's, remembered per task. The bodies stay HTML from ``docrepo.detail``, so the page is still tested
as text.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLayout, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from docrepo.ui import tokens
from docrepo.ui.icons import icon
from docrepo.ui.page_view import FitPageView
from docrepo.ui.status_block import StatusBlock, StatusFacts, fit_view

#: The groups, in the page's order, with their titles. When and who went into the facts grid in release 5.113. Decisions
#: (release 5.124, the cold-eyes plan's decision 477) come after Subtasks and before Email conversations.
GROUPS = (("key_dates", "Key dates"), ("agenda", "Agenda"), ("summary", "Summary"), ("subtasks", "Subtasks"), ("follow_ups", "Follow-ups"),
          ("projects_inside", "Projects inside"), ("meetings", "Meetings"), ("decisions", "Decisions"),
          ("emails", "Email conversations"), ("links", "Links"), ("files", "Files"), ("details", "Details"))
#: Since release 5.142 (decision 611) a meeting's page has Follow-ups in Subtasks' place: what its notes made.
#: Open until the owner folds them: what's dated and what's next, the meetings it was in (release 5.140, the notes
#: consolidation plan's decision 607), what's been decided (release 5.124) and the task's emails (release 5.122, the
#: email section plan's decision 455). The rest open on a click, remembered per task.
#: A meeting's Summary (release 5.170, decision 796) comes after its agenda, open, as what was said comes before what it made.
#: Projects inside (release 5.222, the project plan's decision 986) comes after Subtasks, open.
OPEN_BY_DEFAULT = frozenset({"key_dates", "agenda", "summary", "subtasks", "follow_ups", "projects_inside", "meetings", "decisions", "emails"})
#: The narrow page's (the Today side panel's detail, release 5.230, the design workspace's docs/mods/views-standard-plan.md,
#: decision 1015): every section folded at first but Key dates and Subtasks, and a meeting's Follow-ups in Subtasks' place.
#: A fold the owner kept on the task, here or on its page, wins.
NARROW_OPEN = frozenset({"key_dates", "subtasks", "follow_ups"})
#: How far a section's chevron hangs into the margin, so its title starts on the page's left edge (decision 423).
HANG = 22
#: A section's head on its faint ground (release 5.225, the design workspace's docs/mods/views-standard-plan.md, decisions 962
#: and 1003): how far the ground stands in from the pane's left edge, and the room round the head's words on it.
GROUND_IN = tokens.SPACE["s"]
GROUND_PAD = tokens.SPACE["s"]
#: The air above a section's head (release 5.185, the redesign's decision 859).
SECTION_AIR = 14
_TAGS = re.compile(r"<[^>]+>")


def head_css() -> str:
    """The words of a section's head on its ground (release 5.225, decision 1003): its counts in the second grey, which keeps
    4.5:1 there, as the third doesn't."""
    return f".rel, .relb, .sub {{ color: {tokens.colour('text2')}; }}"


def words_of(html: str) -> str:
    """A summary's words for the closed group's label: its text without the links, images and spacing."""
    text = _TAGS.sub("", html).replace("&nbsp;", " ").replace("&amp;", "&")
    return " ".join(text.split())


class Expander(QWidget):
    """A section of the page: its head (the chevron and title on one button, a count or a few words, and the section's
    command at the right) and its body. Closed, the head shows ``short`` (a count) in the secondary colour; open, the
    summary in full, with its links. Since release 5.225 (decisions 962 and 1003) the head lies on a faint ground
    (``groupHeadRow``, the ``head`` token), from ``GROUND_IN`` in from the pane's edge to the page's right margin, with the air
    above it and ``tokens.HEAD_AIR`` under it. ``toggled`` carries the group's key and whether it's open now."""

    toggled = Signal(str, bool)

    def __init__(self, key: str, title: str, css: str, margin: int, body: FitPageView | None = None) -> None:
        super().__init__()
        self.key, self.margin = key, margin
        self.is_open = False
        self.present = False  # whether the page has anything for this group
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.lay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.head = QWidget(objectName="groupHeadRow")
        self.head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)  # its faint ground (release 5.225)
        hl = QHBoxLayout(self.head)
        # The chevron hangs in the margin: the title's words start where the page's do.
        # Air above each section and no rule (release 5.185, the redesign's decision 859), its title at the section size; since
        # release 5.225 on its ground, which starts GROUND_IN from the pane's edge (``wrap``'s margins, below).
        hl.setContentsMargins(max(0, margin - HANG - GROUND_IN), GROUND_PAD, GROUND_PAD, GROUND_PAD)
        hl.setSpacing(8)
        self.button = QToolButton(objectName="groupHead")
        self.button.setText(title)
        self.button.setFont(tokens.ui_font(tokens.SECTION, semibold=True))
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setIcon(icon("chevron-right"))
        self.button.setAutoRaise(True)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setToolTip(f"Show or hide {title[0].lower() + title[1:]}")
        self.button.clicked.connect(self.toggle)
        self.label = QLabel(objectName="groupSummaryLabel")  # the closed group's few words
        self.label.setFont(tokens.ui_font(tokens.CAPTION))
        self.label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.label.mousePressEvent = lambda _e: self.toggle()
        self.summary = fit_view(css + head_css(), (0, 2, 0, 0))  # the open group's summary in full, with its links
        self.summary.setObjectName("groupSummary")
        self.summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        hl.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(self.label, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(self.summary, 1, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(0)  # nothing centres when the summary is empty (release 5.84 drew an open Details in the middle)
        self.short = ""
        self.body = body if body is not None else fit_view(css, (margin, 0, margin, 8))
        self.body.hide()
        wrap = QHBoxLayout()  # the head's ground in from the pane's edges, the air above and under it; the head stays the section's row
        wrap.setContentsMargins(GROUND_IN, SECTION_AIR, margin, tokens.HEAD_AIR)
        wrap.addWidget(self.head)
        self.lay.addLayout(wrap)
        self.lay.addWidget(self.body)

    def set_content(self, summary_html: str, body_html: str | None = None, short: str | None = None) -> None:
        self.summary.setHtml(summary_html)
        self.short = words_of(summary_html) if short is None else short
        self.label.setText(self.short)
        self._show_summary()
        if body_html is not None:
            self.body.setHtml(body_html)

    def _show_summary(self) -> None:
        self.label.setVisible(bool(self.short) and not self.is_open)
        self.summary.setVisible(bool(self.summary.toPlainText().strip()) and self.is_open)

    def set_open(self, is_open: bool, emit: bool = False) -> None:
        self.is_open = is_open
        self.body.setVisible(is_open)
        self.button.setIcon(icon("chevron-down" if is_open else "chevron-right"))
        self._show_summary()
        if emit:
            self.toggled.emit(self.key, is_open)

    def toggle(self) -> None:
        self.set_open(not self.is_open, emit=True)

    def views(self) -> list[FitPageView]:
        return [self.summary, self.body]

    def text(self) -> str:
        """The group in words: its title and summary, and its body while it's open (what the tests read)."""
        parts = [self.button.text(), self.summary.toPlainText() if self.is_open else self.label.text()]
        if self.is_open:
            parts.append(self.body.toPlainText())
        return " ".join(x for x in parts if x)


class TaskHeader(QWidget):
    """The header: the head part (with the facts grid), the status block (``card``) and the sections. ``fold_changed``
    carries a group's key (or "status_log", the status block's History) and whether it's open now, for the browse window to
    keep per task. The status block's links come out through its own ``link`` (release 5.229, decision 1014). ``narrow``
    (the Today side panel's detail, release 5.230, decision 1015) opens only ``NARROW_OPEN``'s sections where the task has
    no fold kept."""

    fold_changed = Signal(str, bool)

    def __init__(self, css: str, margin: int, narrow: bool = False) -> None:
        super().__init__()
        self.setObjectName("taskHeader")
        self.margin = margin
        #: The sections open where the task has no fold kept: the page's, or the narrow page's (release 5.230).
        self.open_by_default = NARROW_OPEN if narrow else OPEN_BY_DEFAULT
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.head = fit_view(css, (margin, margin, margin, 0))
        # The status block: the page's one tinted block, its History behind the fold at its right (release 5.113: the
        # button's words, so the block reads as one and says what opens). The work window's is the same (release 5.229).
        self.card = StatusBlock(css)
        self.card.log_toggled.connect(lambda on: self.fold_changed.emit("status_log", on))
        #: A project's History's In its work (release 5.222, the project plan's decision 987): read when the fold opens,
        #: through this, which the browse window sets before each page is drawn (``Pages.work_history``).
        self.work_log: Callable[[], str] | None = None
        self.card_wrap = QWidget()
        wl = QVBoxLayout(self.card_wrap)
        wl.setContentsMargins(margin, 14, margin, 10)
        wl.addWidget(self.card)
        #: A meeting's bar under the facts (release 5.286, stage E of meeting processing, decision 1262): the step waiting
        #: on the owner, filled by the browse window (``ui/meeting_bar.py``) and empty on any other page.
        self.bar_slot = QWidget()
        bl = QVBoxLayout(self.bar_slot)
        bl.setContentsMargins(margin, 14, margin, 0)
        self.bar: QWidget | None = None
        self.bar_slot.hide()
        self.groups = {key: Expander(key, title, css, margin) for key, title in GROUPS}
        lay.addWidget(self.head)
        lay.addWidget(self.bar_slot)
        lay.addWidget(self.card_wrap)
        for g in self.groups.values():
            g.toggled.connect(self._toggled)
            lay.addWidget(g)

    def _place(self, g: Expander) -> None:
        """A group with nothing in it (``present`` off) shows nowhere."""
        g.setVisible(g.present)

    def _toggled(self, key: str, is_open: bool) -> None:
        self._place(self.groups[key])
        self.fold_changed.emit(key, is_open)

    def show_parts(self, parts: dict[str, str], folds: dict[str, bool]) -> None:
        """Draw the page's parts. A group whose body is empty (no subtasks, no links) isn't shown."""
        self.head.setHtml(parts["head"])
        self.card.show_facts(StatusFacts.of_parts(parts, self.work_log, folds.get("status_log", False)))
        for key, g in self.groups.items():
            body = parts.get(key, "")
            g.present = bool(body)
            if body:
                g.set_content(parts.get(key + "_summary", ""), body, parts.get(key + "_short"))
                g.set_open(folds.get(key, key in self.open_by_default))
            self._place(g)

    def set_bar(self, bar: QWidget | None) -> None:
        """Put a meeting's bar under the facts, in place of the one there; None takes it away (release 5.286)."""
        if self.bar is not None:
            self.bar.hide()
            self.bar.deleteLater()
        self.bar = bar
        if bar is not None:
            self.bar_slot.layout().addWidget(bar)
        self.bar_slot.setVisible(bar is not None)

    def set_log_open(self, is_open: bool, emit: bool = False) -> None:
        """Open or fold the status block's History; ``emit`` keeps it for the task (``fold_changed``)."""
        self.card.set_log_open(is_open, emit)

    def views(self) -> list[FitPageView]:
        """The header's HTML parts but the status block's, whose links come through its own signal."""
        out = [self.head]
        for g in self.groups.values():
            out += g.views()
        return out

    def text(self) -> str:
        bar = getattr(self.bar, "text", None)
        parts = [self.head.toPlainText(), bar() if callable(bar) else "", self.card.text()]
        parts += [g.text() for g in self.groups.values() if g.present]
        return "\n".join(x for x in parts if x)
