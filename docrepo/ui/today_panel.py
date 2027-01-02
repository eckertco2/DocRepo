"""The Today side panel (release 5.43; ``docs/ui-design/wheel-design.md``, section 7, decisions 217 to 223).

The Today view, pinned as a floating strip: a readable list at rest, more on hover, and a task's page on Enter or Details. **One list,
not two:** its rows come from what the Today view reads (``views.today_groups``, ``lists.reminders_due``, ``views.today_due_entries``,
``Model.done_on``), and Done, Remove, Edit and the box call the browse tool's own methods, so an item done here is done there.

It never takes the keyboard from the window you're in, except when you click in its box or press its hotkey, so you can tick
something off and carry on typing in Outlook. Answering WM_MOUSEACTIVATE with "don't activate" isn't enough for that: tried with
real clicks, it leaves no window in front at all, and typing goes nowhere. So the window has WS_EX_NOACTIVATE, lifted only while
its box or its hotkey has the keyboard.

Release 5.106 (``docs/mods/today-panel-plan.md`` in the design workspace): its inner edge can be dragged to set its width at
rest, which it remembers (decision 406), and a file, a link or an email dropped on one of its tasks opens the capture window
as an Update on that task, with what was dropped in it (decisions 407 and 408).

Release 5.119 (``docs/mods/rows-and-bullets-plan.md``, decisions 440 to 443, the owner's voice memo of 2026-11-11): a row's
title has its line to itself. Its state, as its icon, and its date, short ("8 d"), are on its second line, at the right,
where Later, Done and Remove show on the pointer; Overdue and Next 7 days have the short date too.

Release 5.148 (``docs/mods/today-order-plan.md``, decisions 643 to 648): Today's rows are one list in the owner's order.
While the panel is widened a row can be dragged, with a line where it will land; Alt+Up and Alt+Down move the one the
keyboard is on, and the right-click menu has Move to top and Move to bottom. The move is the browse tool's own. A row's drag
is told from a file's by its own format, so a file, link or email dropped on a task's row still opens an Update.

Release 5.199 (``docs/mods/today-work-preview-plan.md``, decisions 880 to 884): a task's row shows Later and **Work on it**
under the pointer, in place of Done and Remove, and W on the keyboard's row does the same; a note's row and Now show none.
Done is still Space, the right-click menu, the detail's bar and Log progress; Remove is Delete, the menu and the detail's bar.

Release 5.200 (the same plan, decisions 885 to 889): while it's widened, the pointer resting on a Today row, Now or a row of
Overdue and Next 7 days show the task's preview beside the panel (``ui/task_preview.py``), in place of the row's tooltip;
a Due row's click, double-click and right-click are a Today row's, its detail with Add to Today; and the panel shows the
tooltips it keeps while it isn't the active window.

Release 5.235 (``docs/mods/fixes-2026-12-03-plan.md``, decisions 1039 and 1040): a single click on a task's row, in a band,
under Now or in Overdue and Next 7 days, does nothing; the task's detail is Enter on the keyboard's row, or **Details** on its
right-click menu, and a double-click still opens it as Settings' Open a task in says. A note's row keeps its click. The top
line's menu has **Clear finished**: closed tasks off Today, and today's done ones out of sight until tomorrow.

Release 5.241 (``docs/mods/group-b-2026-12-03-plan.md``, decisions 1069 to 1074): M on the keyboard's row is **Discussion
or meeting…**, the tile menu's new line (a new discussion under a task that isn't a meeting, named by today's date). Docked
with **Stay wide while docked**, under Dock at this edge on the top line's menu, the strip is the width widened and the panel
is pinned wide (``pin_wide``): it never narrows, and the grip sets that width and moves the strip. With the wheels config's
``"hover": false`` the pointer neither widens nor narrows it, and a second click on its top line narrows it. The two Resets
move a docked strip, and the width widened is capped at two thirds of the whole screen, not of what a strip leaves of it.

Release 5.230 (``docs/mods/views-standard-plan.md``, decisions 958 and 1015): a task's detail is its task page, the browse
window's ``TaskPane`` in its narrow form (``panel_detail``), under the panel's own bar, its Open in the browse tool now
**Open**: the facts in one column, the sections folded at first but Key dates and Subtasks with their folds shared with
the page's, and the notes to type in. A task's link in it shows that task there and Back returns; its circle is the state
menu and its right-click the tile's menu. A click in its notes takes the keyboard, and while the page has it the panel's
keys are off but Esc, which saves the notes and gives the keyboard back to them. It's built when a task's detail first
opens, never at rest. A note's detail is its words, as before.

Release 5.327 (``docs/mods/email-notes-2026-12-29-plan.md``, decisions 1612 and 1613; ``ui/panel_select.py``): a click on a
task's row, under Now, in a band, in Overdue and Next 7 days or in Done today, selects it and gives the panel the keyboard;
nothing opens. The keys act on the row selected, a work window's letters among them (N is its Note; with no task selected
it's still Add a task), and Esc gives the keyboard back. A click on a row's circle or links, on a note or on anything else
still leaves the keyboard where it is.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QByteArray, QEasingCurve, QMimeData, QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QDrag, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from docrepo import current as now_list
from docrepo import appbar, db, edits, key_dates, lists, meetings, off_today, panel_rules, selection, task_tile, urgency, waits
from docrepo.detail import esc
from docrepo.dates import WEEKDAYS
from docrepo.markup import plain_tip, tip_with
from docrepo.model import TODAY_BAND_NAMES, TODAY_BANDS, Model, is_person
from docrepo.panel_rules import OPEN_KEY, REST_WIDTH_KEY, WIDE_WIDTH_KEY, Hover, Monitor, Place, Rect
from docrepo.ui import look, tokens
from docrepo.ui.browse_window import TODAY_MINE_KEY
from docrepo.ui.capture_window import note_drag, read_drop
from docrepo.ui.context import AppContext
from docrepo.ui.drop_target import DropOverlay, DropRead
from docrepo.ui.icons import icon, icon_size, tinted
from docrepo.ui.page_view import PageView
from docrepo.ui import current_ui, off_today as off_today_ui, panel_select, task_preview, today_bins, today_bulk, today_meetings
from docrepo.ui.panel_detail import PanelDetail
from docrepo.ui.task_preview import windows_hover_ms  # Windows' hover time, in the card's module since release 5.218
from docrepo.ui import task_tile as tile_ui
from docrepo.ui import today_dock
from docrepo.ui.state_menu import UNDO_MS, UndoButton
from docrepo.ui.style import page_css, style_sheet
from docrepo.ui.tokens import C
from docrepo.ui.wheel_window import animations_on
from docrepo.ui.window_kinds import kind_icon
from docrepo.ui.workspace import WORK_ON_IT
from docrepo.views import OVERDUE, DueCell, come_words, due_cell, due_groups, project_text, since_text, today_bands, today_due_entries

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.wheels import Wheels

log = logging.getLogger(__name__)

PLACE_KEY = "today_panel_place"
REMINDERS_OPEN_KEY = "today_panel_reminders_open"
DUE_OPEN_KEY = "today_panel_due_open"
#: Overdue's fold (release 5.340, decision 1665): as Next 7 days' until it's clicked.
OVERDUE_OPEN_KEY = "today_panel_overdue_open"
DONE_OPEN_KEY = "today_panel_done_open"
HOVER_TICK_MS = 40
FULL_SCREEN_CHECK_MS = 1500
MAX_HEIGHT_SHARE = 0.9
WM_MOUSEACTIVATE, MA_ACTIVATE, MA_NOACTIVATE = 0x0021, 1, 3
WM_LBUTTONDOWN = 0x0201  # the click a WM_MOUSEACTIVATE is about, in its lParam's high word
GWL_EXSTYLE, WS_EX_NOACTIVATE = -20, 0x08000000
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0, 0x11
#: PowerPoint's slide show window, which isn't in front while Presenter View has the keyboard on another monitor.
SLIDE_SHOW_CLASS = "screenClass"
NEWLINE = chr(10)
#: The grip on the inner edge, in pixels (decision 406).
GRIP_WIDTH = 5
#: What the cover says while an email, or a file only a program holds, is dragged over the panel (decision 408).
COVER_EMAIL = "Drop on a task: DocRepo keeps the email whole"
COVER_FILE = "Drop on a task: DocRepo keeps the file as it's handed over"
#: A Today row dragged within the panel (release 5.148, decision 643): its item's number. Not a file, link or email.
ROW_MIME = "application/x-docrepo-today-item"
#: Work on it's tooltip on a task's row (release 5.199, decision 880).
WORK_ON_TIP = "It becomes the task you're working on, first on Today under Now, and its work window opens (W)"
#: Done's tooltip on the panel's menus (release 5.199, decision 884): what it has done since release 5.166 (decision 755).
DONE_TIP = "Log progress on it, on Closed: Enter takes it off Today"
#: Clear finished's tooltip on the top line's menu (release 5.235, decision 1039).
CLEAR_TIP = "Takes closed tasks off Today, and puts today's done ones out of sight until tomorrow"
#: Details on a task's right-click menu (release 5.235, decision 1040): the panel's detail, which a click no longer opens.
DETAILS_TIP = "This task's page here in the panel"
#: The detail's Back and Open (release 5.230, the design workspace's docs/mods/views-standard-plan.md, decision 1015).
BACK_TIP = "Back to the task before, after a task's link was followed here; else back to the list (Esc)"
OPEN_TIP = "Open it as Settings' Open a task in says: its work window, or its page. Shift opens the other"

QSS = """
QWidget#todayPanel {{ background: {content}; border: 1px solid {stroke_strong}; }}
QWidget#tpTop, QWidget#tpList {{ background: {content}; border: none; }}
QLabel#tpHead {{ color: {text}; font-size: {view_title}pt; font-weight: 600; }}
QLabel#tpGroup {{ color: {text3}; font-size: {caption}pt; font-weight: 400; }}
QFrame#tpRow {{ background: transparent; border-radius: {radius_s}px; margin: 1px 0; }}
QFrame#tpRow:hover {{ background: {hover}; }}
/* a project's teal and a collection's grey (release 5.340, decision 1660), under the selection's */
QFrame#tpRow[tint="project"] {{ background: {project_bg}; }}
QFrame#tpRow[tint="project"]:hover {{ background: {project_hover}; }}
QFrame#tpRow[tint="collection"] {{ background: {collection_bg}; }}
QFrame#tpRow[tint="collection"]:hover {{ background: {collection_hover}; }}
QFrame#tpRow[current="true"], QFrame#tpRow[current="true"]:hover {{ background: {selected}; }}
QFrame#tpRow[lit="true"], QFrame#tpRow[lit="true"]:hover {{ background: {selected}; border-radius: 0; }}
QFrame#tpRow[drop="true"] {{ background: {selected}; border: 1px solid {accent}; }}
QFrame#tpDropLine {{ background: {accent}; border: 0; }}
QLabel#tpTitle {{ color: {text}; }}
QLabel#tpSub, QLabel#tpDue {{ color: {text3}; font-size: {caption}pt; }}
QWidget#tpHoverBar {{ background: transparent; border: none; }}
QLabel#tpDone {{ color: {disabled}; text-decoration: line-through; }}
QToolButton#tpFold {{ border: 0; color: {text2}; background: transparent; border-radius: {radius_s}px; font-size: {label}pt; font-weight: 600;
  margin: {air}px 0; padding: 5px 4px 5px 6px; }}
QToolButton#tpFold[late="true"] {{ color: {critical}; }}
QToolButton#tpFold:hover {{ background: {hover}; }}
QPushButton#tpLink {{ border: 0; background: transparent; color: {text2}; padding: 0 3px; min-height: 0; font-size: {caption}pt; }}
QPushButton#tpLink:hover {{ color: {text}; text-decoration: underline; }}
/* a row's icon buttons (release 5.340, decision 1664) */
QPushButton#tpLink[icon="true"] {{ border-radius: {radius_s}px; padding: 0; min-height: 26px; max-height: 26px; }}
QPushButton#tpLink[icon="true"]:hover {{ background: {pressed}; }}
QPushButton#tpState {{ border: 0; border-radius: {radius_s}px; background: transparent; color: {text2}; padding: 0 3px; min-height: 0; font-size: {caption}pt; }}
QPushButton#tpState:hover {{ background: {pressed}; }}
QWidget#tpNow {{ background: transparent; border: none; }}
QLabel#tpNowHead {{ color: {text2}; background: transparent; font-size: {label}pt; font-weight: 600;
  margin: {air}px 0; padding: 5px 4px 5px 10px; }}
QFrame#tpRow[now="true"] {{ background: {selected}; }}
QFrame#tpRow[now="true"]:hover {{ background: {selected}; }}
QFrame#tpRow[now="true"][drop="true"], QFrame#tpRow[now="true"][drop="true"]:hover {{ background: {selected}; border: 1px solid {accent}; }}
QWidget#tpBoxRow {{ border-top: 1px solid {stroke}; }}
QPushButton#tpAdd {{ border: none; background: transparent; color: {text3}; text-align: left; padding: 0 10px; min-height: 30px; }}
QPushButton#tpAdd:hover {{ color: {text}; background: {hover}; border-radius: {radius_s}px; }}
"""


def panel_qss() -> str:
    """The panel's own sheet in the active theme, its sizes from the tokens' scales (release 5.189). Since release 5.225
    (decisions 962 and 1003) Now's heading and the folds stand ``air`` clear of the rows round them; since release 5.340
    (decision 1662) on no ground of their own, which is the priority zones'."""
    return QSS.format(caption=tokens.CAPTION, label=tokens.LABEL, view_title=tokens.VIEW_TITLE, radius=tokens.RADIUS,
                      radius_s=tokens.RADIUS_S, air=tokens.HEAD_AIR, **tokens.active())


#: The hairline's tooltip (release 5.176, the urgency plan's decision 821).
RULE_TIP = "Above: urgent (ticked, overdue, or due within two workdays)"


def _half(row) -> tuple[str, bool]:
    """A Today row's band and whether it's in the band's urgent half (release 5.176, decision 820)."""
    return getattr(row, "band", ""), bool(getattr(row, "urgent", False))

class _Elided(QLabel):
    """A line cut off to fit, with all of it in the tooltip."""

    def __init__(self, text: str, name: str = "tpTitle") -> None:
        super().__init__(objectName=name)
        self.full = text
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.setText(QFontMetrics(self.font()).elidedText(self.full, Qt.TextElideMode.ElideRight, max(0, self.width())))


class _EdgeFrame(QFrame):
    """A row, with a coloured left edge when it has one: the current task's accent. A priority's strip went with release 5.340
    (decision 1665): a zone says its rows' priority."""

    edge = ""
    #: The hairline's colour over the first of a band's rest (release 5.176, the urgency plan's decision 821), or "": drawn in
    #: the row's own top pixel, at rest and widened alike, so it takes no height.
    rule = ""
    #: The task a drop on this row goes to (decision 407), and its title; None for a note on Today.
    task_id: str | None = None
    title = ""
    #: The panel it's in, the task its hover previews (release 5.200, decision 887; None for none) and the row's own words for
    #: the card, which takes the place of its tooltip ("On Today since Mon", a key date's whole line).
    panel: TodayPanel | None = None
    preview_task: str | None = None
    preview_note = ""
    #: The part of the panel it's selected in (``panel_select``, release 5.327, decision 1612), or "": a row that isn't selected.
    part = ""

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name: a click on a task's row selects it (decision 1612)
        if event.button() == Qt.MouseButton.LeftButton and self.part and self.task_id and self.panel is not None:
            self.panel.select(self)
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt's name: the preview's hover time starts (decision 886)
        super().enterEvent(event)
        if self.preview_task and self.panel is not None:
            self.panel.preview_row(self)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().leaveEvent(event)
        if self.panel is not None:
            self.panel.preview_off(self)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        if self.rule:
            p = QPainter(self)
            p.fillRect(4, 0, self.width() - 8, 1, QColor(self.rule))
            p.end()
        if self.edge:
            p = QPainter(self)
            p.fillRect(0, 2, 3, self.height() - 4, QColor(self.edge))
            p.end()
        if self.property("current"):  # selected: a line round it, the accent's while the panel's keys act on it (decision 1612)
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(tokens.colour("accent" if self.window().isActiveWindow() else "stroke_strong")), 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 1.5, -0.5, -1.5), tokens.RADIUS_S, tokens.RADIUS_S)
            p.end()


def due_label(cell: DueCell | task_tile.Days | None) -> QLabel:
    """A row's date, short (release 5.119, decision 442): "8 d", "Today", "3 d late", red when it's late and caution's
    colour within two days, as the browse tool's Due column, a deadline in Due's place with its red ◆, and the whole
    date in the tooltip ("Due Fri 20 Nov, in 8 d"). Since release 5.138 a task's is the tile's number (decision 568):
    "8", "0", "−3", ◆ before a Deadline in the number's colour."""
    label = QLabel(objectName="tpDue")
    if cell is not None:
        fill_due(label, cell)
    return label


def fill_due(label: QLabel, cell: DueCell | task_tile.Days) -> None:
    """``due_label``'s words, in a label made already: a meeting's minutes move on in place (release 5.127). A task's
    days are the tile's number since release 5.138 (decision 568)."""
    if isinstance(cell, task_tile.Days):
        colour = tile_ui.days_colour(cell)
        weight = "; font-weight:600" if cell.kind else ""
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText(f'<span style="color:{tokens.colour(colour)}{weight}">{"◆ " if cell.deadline else ""}{esc(cell.shown)}</span>')
        label.setProperty("days", cell.text)
        label.setToolTip(plain_tip(cell.tip))
        return
    label.setTextFormat(Qt.TextFormat.RichText)
    mark = f'<span style="color:{tokens.colour("critical")}">◆</span> ' if cell.deadline else ""
    colour = {"over": "critical", "soon": "caution"}.get(cell.cls)
    style = f' style="color:{tokens.colour(colour)}; font-weight:600"' if colour else ""
    label.setText(f"{mark}<span{style}>{esc(cell.days)}</span>")
    label.setProperty("days", cell.days)
    label.setToolTip(plain_tip(cell.tip))


#: A band head's dot, in pixels.
DOT = 7
#: A priority zone's block (release 5.340, decision 1662): the room over its head's words' ground, how far it runs past its
#: last row and past its rows' sides, so 8 px of the panel show between two zones.
ZONE_TOP, ZONE_END, ZONE_SIDE = 11, 3, 4
#: A row's icon buttons (release 5.340, decision 1664), by what each does: its words are its name and start its tooltip.
ROW_ICONS = {"Later": "clock", WORK_ON_IT: "play", "Add to Today": "add", current_ui.LOG: "edit", current_ui.WORKSPACE: "workspace"}
ICON_W, ICON_H = 28, 26


def icon_button(label: str, do: Callable[[], object], tip: str) -> QPushButton:
    """One of a row's icon buttons."""
    b = QPushButton(objectName="tpLink")
    b.setProperty("icon", True)
    b.setIcon(icon(ROW_ICONS[label], tokens.colour("text2")))
    b.setIconSize(icon_size(16))
    b.setFixedSize(ICON_W, ICON_H)
    b.setAccessibleName(label)
    b.setToolTip(f"{label}: {tip}")
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.clicked.connect(lambda _=False: do())
    return b


class _ZoneList(QWidget):
    """The list's own ground, with each priority band's zone on it (release 5.340, decision 1662): one faint rounded block
    behind the band's head and its rows, in the band's hue. Painted rather than a box round them, so every row stays the
    list's own child, as the drags measure them. A band lit in a drag is the drop's colour."""

    def __init__(self, panel: TodayPanel) -> None:
        super().__init__(objectName="tpList")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.panel = panel

    def zones(self) -> list[tuple[_GroupHead, QRect]]:
        """Each band showing, by its head, and its block."""
        out = []
        for head in getattr(self.panel, "heads", []):
            if head.isHidden():
                continue
            box = head.ground_rect().translated(head.pos())
            rows = [r for half in self.panel.band_rows.get(head.band, ([], [])) for r in half]
            if rows:
                box.setBottom(max(r.geometry().bottom() for r in rows) + ZONE_END)
            out.append((head, box.adjusted(-ZONE_SIDE, 0, ZONE_SIDE, 0)))
        return out

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for head, box in self.zones():
            p.setBrush(QColor(tokens.colour("selected" if head.lit else today_bins.ground_of(head.band))))
            p.drawRoundedRect(box, tokens.RADIUS, tokens.RADIUS)
        p.end()


class _GroupHead(QWidget):
    """A priority band's head on Today (release 5.189, the redesign's decision 864, in place of decision 772's thin rule): a
    dot in its priority's colour, its name in sentence case, in its band's ink, and its count, shown at rest as well as
    widened, since release 5.340 (decision 1662) at the top of its band's zone, which ``_ZoneList`` paints. While a task's row is dragged it's a target: the count gives way to what a drop does ("Make it High") when it's
    lit, on the drop's ground in place of its own, and an Urgent chip at its right end takes a drop that ticks Urgent. A band
    with nothing on Today has a head too, hidden but for a drag, when it's a slim target."""

    def __init__(self, band: str, name: str, count: int) -> None:
        super().__init__(objectName="tpBand")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)  # its ground, lit
        self.band, self.name, self.count = band, name, count
        self.colour = today_bins.colour_of(band)
        self.words: str | None = None
        self.lit = False
        self.urgent_lit = False
        self.show_urgent = False
        # its words ``today_head`` high, with the room above its zone (release 5.225; the zone's since 5.340)
        self.setFixedHeight(ZONE_TOP + tokens.SIZE["today_head"] if count else tokens.SIZE["today_head_empty"])
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def text(self) -> str:
        """"High 3": its name and its count."""
        return f"{self.name} {self.count}"

    def set_drop(self, words: str | None, lit: bool, urgent_lit: bool, show_urgent: bool) -> None:
        """Its look in a drag: lit or not, what a drop does in place of the count, and the Urgent chip."""
        if (words, lit, urgent_lit, show_urgent) == (self.words, self.lit, self.urgent_lit, self.show_urgent):
            return
        self.words, self.lit, self.urgent_lit, self.show_urgent = words, lit, urgent_lit, show_urgent
        self.setProperty("lit", lit)
        self.update()
        if self.parentWidget() is not None:
            self.parentWidget().update()  # its zone's colour

    def urgent_rect(self) -> QRect:
        """The Urgent chip's rectangle, in the head's coordinates."""
        return today_bins.chip_rect(self.ground_rect().adjusted(0, 0, -4, 0))

    def ground_rect(self) -> QRect:
        """Its part of its zone (release 5.340, decision 1662): from ``ZONE_TOP`` down, or, for an empty band's slim target,
        all of it but the air round it."""
        air = tokens.HEAD_AIR
        return self.rect().adjusted(0, ZONE_TOP, 0, 0) if self.count else self.rect().adjusted(0, air, 0, -air)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        ground = self.ground_rect()  # painted by the list, with its rows' (release 5.340, decision 1662)
        top, height = ground.top(), ground.height()
        p.setBrush(self.colour)  # the dot keeps its full colour: it names the band (decision 1003)
        p.drawEllipse(10, top + (height - DOT) // 2, DOT, DOT)
        right = self.urgent_rect().left() - 6 if self.show_urgent else self.width() - 6
        name_font = tokens.ui_font(tokens.LABEL, semibold=True)
        x = 10 + DOT + 8
        p.setFont(name_font)
        # its band's own ink, 4.5:1 or more on its ground (release 5.340, decision 1662; the second grey since 5.225)
        p.setPen(QColor(tokens.colour("accent" if self.lit else today_bins.ink_of(self.band))))
        fm = QFontMetrics(name_font)
        name = fm.elidedText(self.name, Qt.TextElideMode.ElideRight, max(0, right - x))
        p.drawText(QRect(x, top, max(0, right - x), height), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        x += fm.horizontalAdvance(name) + 6
        tail = self.words if self.lit and self.words else str(self.count)
        if x < right:  # the count, or the drop's words, goes first when the panel is narrow
            if not self.lit:
                p.setPen(QColor(tokens.colour("text2")))
            p.setFont(tokens.ui_font(tokens.LABEL, semibold=bool(self.lit and self.words)))
            p.drawText(QRect(x, top, right - x, height), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(p.font()).elidedText(tail, Qt.TextElideMode.ElideRight, right - x))
        if self.show_urgent:
            today_bins.paint_chip(p, self.urgent_rect(), self.urgent_lit, self.devicePixelRatioF())
        p.end()


class _Circle(QAbstractButton):
    """A note's Done on Today (release 5.189, decision 864): a 14 px ring in the third grey that ticks it, in place of the
    square tick box."""

    SIZE = 14

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = tokens.colour("accent" if self.isDown() or self.underMouse() else "text3")
        p.setPen(QPen(QColor(ink), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(1, 1, self.SIZE - 2, self.SIZE - 2)
        if self.isDown():
            p.drawPixmap(2, 2, tinted("tick", ink, self.SIZE - 4, self.devicePixelRatioF()))
        p.end()


class _Row(_EdgeFrame):
    """One Today item. A task's is a task tile (release 5.138, the task tile plan's decision 576): at rest its state's
    circle, its title and the days to its nearer date; widened, Today's Done box before it and its depth ticks and marks.
    A note keeps its tick box, its title and its date. A row is one line, at rest, widened and under the pointer (release
    5.165, decision 772, in place of decision 440's second line): its project, "reminder" and how long it's been carried
    are in its tooltip, and a task's Later and Work on it (release 5.199, decision 880, in place of Later, Done and
    Remove) are drawn over its right-hand end while the pointer is on it, or it's the current row, outside the layout, so
    nothing moves; a note has none (decision 881). A note's click opens the panel's detail, where its Edit and Make it a
    task are; since release 5.235 (the design workspace's ``docs/mods/fixes-2026-12-03-plan.md``, decision 1040) a task's
    click opens nothing, in a band or under Now, and its detail is Enter's and the right-click menu's **Details**; since
    release 5.327 (decision 1612) that click selects the row, for the keys. A task's
    double-click opens its work window (release 5.165, decision 756), with no detail behind it, and its right-click is the
    tile's menu (573), with Done, Later…, Remove and Details. Since release 5.200 (decision 887) a task's row has no tooltip
    of its own: resting on it, widened, shows its preview, the project in it, and ``note`` (the row's own words, "On Today
    since Mon"; ``sub`` when it's not given) under it."""

    part = panel_select.TODAY

    def __init__(self, panel: TodayPanel, item_id: int, task_id: str | None, title: str, sub: str, due: DueCell | None,
                 state: str = "", edge: str = "", tile: task_tile.Tile | None = None, note: str | None = None) -> None:
        super().__init__(objectName="tpRow")
        self.edge = edge
        self.panel, self.item_id, self.task_id, self.title = panel, item_id, task_id, title
        self.band = ""  # its band on Today (release 5.154, decision 688), set as the list is drawn
        self.setProperty("current", False)
        self.setFixedHeight(tokens.SIZE["row_today"])  # one 30 px line (release 5.189, decision 864)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 8, 0)
        lay.setSpacing(8)
        # A task's circle is its tile's, which opens the state menu as everywhere; it has no tick box. A note's box is a
        # circle that ticks it Done (release 5.189). ``tick`` stays a widget for those who ask whether it shows.
        if task_id and tile is not None:
            self.tick: QWidget = QWidget()
            self.tick.setFixedSize(0, 0)
            self.tick.hide()
        else:
            self.tick = self.lead()
            lay.addWidget(self.tick, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title_label = _Elided(title)
        #: What the second line said until release 5.165 (its project, "reminder", "since…"): the row's tooltip now.
        self.subtitle = _Elided(sub, "tpSub")
        self.subtitle.setParent(self)
        self.subtitle.hide()
        self.tile: tile_ui.TileWidget | None = None
        if task_id and tile is not None:
            self.tile = tile_ui.TileWidget(tile)
            self.tile.quiet = "text2"  # its days read on its zone's ground (release 5.340)
            self.setProperty("tint", task_tile.tint_of(tile))  # a project's teal, a collection's grey (decision 1660)
            cards = panel.cards_on()  # Settings' switch (release 5.218, decision 945): off, its tooltips as before 5.200
            if cards:
                self.tile.set_previewed()  # its preview takes the place of its tooltip (release 5.200, decision 887)
            else:
                self.tile.set_more_tip(sub)
                self.setToolTip(plain_tip(sub))
            self.tile.state_clicked.connect(lambda _task, at: panel.state_clicked(self, at))
            self.tile.opened.connect(panel.open_in_browse)
            lay.addWidget(self.tile, 1)
            self.title_label.hide()
            self.title_label.setToolTip("")
            if cards:
                self.preview_task, self.preview_note = task_id, sub if note is None else note
        else:
            self.title_label.setToolTip(plain_tip(NEWLINE.join(x for x in (title, sub) if x)))
            lay.addWidget(self.title_label, 1)
            self.setToolTip(plain_tip(sub))
        # A task's state and days are on its tile's own line (decision 576); a note's date is on its line.
        self.state_button: QPushButton | None = None
        self.due = due_label(None if self.tile is not None else due)
        lay.addWidget(self.due)
        self.buttons = QWidget(self, objectName="tpHoverBar")
        self.buttons.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QHBoxLayout(self.buttons)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(2)
        for label, how, tip in self.bar_links():
            bl.addWidget(icon_button(label, how, tip))
        self.buttons.setFixedHeight(ICON_H)  # before its buttons have their sheet's height
        self.buttons.hide()
        self.setMouseTracking(True)
        self._press: QPoint | None = None  # where the left button went down, for a drag (release 5.148)

    def lead(self) -> QWidget:
        """What stands before a row with no tile: a note's circle, which ticks it Done."""
        tick = _Circle()
        tick.setToolTip("Done: take it off Today")
        tick.clicked.connect(lambda: self.panel.done(self.item_id))
        return tick

    def bar_links(self) -> list[tuple[str, Callable[[], None], str]]:
        """What's drawn over the row's right-hand end (release 5.199, the design workspace's
        ``docs/mods/today-work-preview-plan.md``, decisions 880 and 881, in place of decision 772's Later, Done and Remove): a
        task's Later and Work on it; a note's nothing, as its circle ticks it and Remove is on its menu and the Delete key.
        Done stays on Space, the right-click menu, the detail's bar and Log progress."""
        if not self.task_id:
            return []
        return [("Later", self.later_clicked, "Off Today until a later day, when its reminder puts it back"),
                (WORK_ON_IT, self.work_clicked, WORK_ON_TIP)]

    def show_buttons(self, on: bool) -> None:
        """The bar's icon buttons at the row's right-hand end, outside the layout (decision 772), in place of its days, its
        title stopping short of them (release 5.340, decision 1664); never for a row with none."""
        on = on and bool(self.buttons.findChildren(QPushButton))
        if on:
            self.buttons.adjustSize()
            size = self.buttons.sizeHint()
            self.buttons.setGeometry(self.width() - size.width() - 4, (self.height() - ICON_H) // 2, size.width(), ICON_H)
            self.buttons.raise_()
        self.buttons.setVisible(on)
        if self.tile is not None:  # the tile ends 8 px in from the row, the buttons 4
            self.tile.set_reserve(self.buttons.width() if on else 0)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if not self.buttons.isHidden():  # placed for the new width, also before the panel shows
            self.show_buttons(True)

    def later_clicked(self) -> None:
        """Later (release 5.116, decision 417): its menu, under the pointer."""
        self.panel.later(self.task_id, self.item_id)

    def work_clicked(self) -> None:
        """Work on it (release 5.199, decision 880): the tile menu's line, from the row."""
        self.panel.work_on(self.task_id)

    def set_wide(self, wide: bool) -> None:
        """At rest a task is its tile alone, without its ticks and marks; widened, the Done box and the marks come
        (decision 576), on the same line (decision 772). A note keeps its box. A task's links show under the pointer, or
        on the current row, while it's widened."""
        self.due.setVisible(bool(self.due.text()))
        self.tick.setVisible(self.tile is None)  # a note's circle, at rest and widened; a task has none (release 5.189)
        if self.tile is not None:
            self.tile.set_compact(not wide)
        self.show_buttons(wide and not self.panel.detail_id() and (self.underMouse() or bool(self.property("current"))))

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        if self.panel.hover.wide and not self.panel.detail_id():
            self.show_buttons(True)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.show_buttons(self.panel.hover.wide and bool(self.property("current")) and not self.panel.detail_id())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._press = event.globalPosition().toPoint() if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - a drag, once the pointer has gone far enough (decision 643)
        if (self._press is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.globalPosition().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            if self.panel.can_drag_rows():
                event.accept()
                self.panel.start_row_drag(self)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - a note's click opens its detail; a task's was its press, which selects it (decision 1612)
        self._press = None
        if (self.task_id is None and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.panel.open_detail(self.item_id)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()  # a task's is the tile's menu, a note's Today's own lines (release 5.148)
        self.panel.row_menu(self, event.globalPos())


class _DueRow(_Row):
    """A row of Overdue or Next 7 days (release 5.200, the design workspace's ``docs/mods/today-work-preview-plan.md``,
    decision 888). Since release 5.340 (decision 1665) it's drawn as a Today row is: its task's tile, the same size, with Add
    to Today and Later as icon buttons at its end under the pointer or while it's selected; a key date's has a calendar, its
    words and no buttons. Its clicks are a Today row's, for its task (a key date's, its task's): a click selects it (release
    5.327, decision 1612), a double-click opens it as Settings' Open a task in says, a right-click is the tile's menu, with
    Add to Today, Later… and Details on top. It's a drop target (decision 407), and isn't dragged."""

    part = panel_select.DUE

    def lead(self) -> QWidget:
        mark = QLabel()
        mark.setPixmap(icon("calendar", tokens.colour("text2"), size=16).pixmap(icon_size(16)))
        mark.setToolTip("A key date")
        return mark

    def bar_links(self) -> list[tuple[str, Callable[[], None], str]]:
        if self.tile is None:
            return []
        return [("Add to Today", lambda: self.panel.browse.add_to_today(self.task_id), "Put it on Today (D)"),
                ("Later", self.later_clicked, "Off this list until a later day, when its reminder puts it on Today")]

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name: it isn't on Today, so there's nothing to move
        self._press = None
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name: a tile's own is the tile's ``opened``
        event.accept()
        if self.task_id and self.tile is None:
            self.panel.open_in_browse(self.task_id)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()
        if self.task_id:
            self.panel.due_menu(self, event.globalPos())


class _DoneRow(_EdgeFrame):
    """A row of Done today (release 5.115, decision 420), with its Back on Today link. Since release 5.228 (the design
    workspace's ``docs/mods/views-standard-plan.md``, row 8) a task's row is reached as a Today row is: a click does nothing
    (decision 1040); a double-click opens it as Settings' Open a task in says (its work window, to start); a right-click is
    the tile's menu, with Back on Today and Details as its own lines, under the two that open it; its card shows while the
    panel is widened. A note's row has a menu of Back on Today alone. It takes no drop (``drop_targets``): it's done.
    Since release 5.327 (decision 1612) a click on a task's selects it, for the keys."""

    part = panel_select.DONE

    #: The Today item it was, for Back on Today.
    item_id: int | None = None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()
        if self.task_id and self.panel is not None:
            self.panel.open_in_browse(self.task_id)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.accept()
        if self.panel is not None and self.item_id is not None:
            self.panel.done_menu(self, event.globalPos())


class _Grip(QWidget):
    """The panel's inner edge (decision 406): at rest, drag it to set the width at rest, and the pointer on it doesn't widen
    the panel, so it can be dragged narrow; since release 5.154 (decision 694), while widened, drag it to set the width it
    widens to, and the panel stays wide while it's dragged."""

    def __init__(self, panel: TodayPanel) -> None:
        super().__init__(panel)
        self.panel = panel
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Drag to set its width at rest. Right-click the top line to reset it")  # widened: ``_place_grip`` says so
        self.setMouseTracking(True)
        self._from: int | None = None
        self._start = 0

    def dragging(self) -> bool:
        return self._from is not None

    def paintEvent(self, event) -> None:  # noqa: N802 - a line on the edge while it's under the pointer
        if self.underMouse() or self.dragging():
            p = QPainter(self)
            x = 0 if self.panel.place_.side == "right" else self.width() - 2
            p.fillRect(x, 0, 2, self.height(), QColor(C.accent))
            p.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.panel.on_grip(True)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        if not self.dragging():
            self.panel.on_grip(False)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = event.globalPosition().toPoint().x()
            self._start = self.panel.width()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._from is not None:
            self.panel.size_edge(self._start, event.globalPosition().toPoint().x() - self._from)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._from is not None:
            self._from = None
            self.panel.keep_edge()
            if not self.rect().contains(event.position().toPoint()):
                self.panel.on_grip(False)
            self.update()


class _DropCover(DropOverlay):
    """DocRepo's own drop target over the panel (decision 408), while an email from Outlook, or a file only a program
    holds, is dragged over it. It draws the panel's tasks where they are, marks the one under the pointer, and takes a
    drop only on a task."""

    def __init__(self, panel: TodayPanel) -> None:
        super().__init__(panel, panel.cover_dropped, panel.cover_allows)
        self.panel = panel
        self.email = True

    def cover(self, email: bool = True) -> None:
        self.email = email
        self.panel._cover_target = None
        super().cover(email)

    def uncover(self) -> None:
        super().uncover()
        self.panel.drag_over()

    def paintEvent(self, event) -> None:  # noqa: N802 - drawn here, so the rows show through as targets
        panel = self.panel
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(C.info_bg))
        font = p.font()
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(C.accent))
        top = QRect(8, 0, self.width() - 16, panel.top.height())
        hint = COVER_EMAIL if self.email else COVER_FILE
        p.drawText(top, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(font).elidedText(hint, Qt.TextElideMode.ElideRight, top.width()))
        font.setBold(False)
        p.setFont(font)
        viewport = panel.scroll.viewport()
        p.setClipRect(QRect(viewport.mapTo(panel, QPoint(0, 0)), viewport.size()))
        for w in panel.drop_targets():
            r = QRect(w.mapTo(panel, QPoint(0, 0)), w.size()).adjusted(1, 1, -1, -1)
            hot = w is panel._cover_target
            p.setPen(QPen(QColor(C.accent), 2 if hot else 1, Qt.PenStyle.SolidLine if hot else Qt.PenStyle.DashLine))
            p.setBrush(QColor(tokens.colour("selected" if hot else "content")))
            p.drawRoundedRect(r, tokens.RADIUS_S, tokens.RADIUS_S)
            p.setPen(QColor(tokens.colour("text")))
            words = r.adjusted(8, 0, -8, 0)
            p.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(font).elidedText(w.title, Qt.TextElideMode.ElideRight, words.width()))
        p.setClipping(False)
        p.setPen(QPen(QColor(C.accent), 2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), tokens.RADIUS, tokens.RADIUS)
        p.end()


class TodayPanel(QWidget):
    """One panel per DocRepo, made the first time it opens."""

    def __init__(self, ctx: AppContext, browse: BrowseWindow, wheels: Wheels) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.ctx, self.browse, self.wheels = ctx, browse, wheels
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        # Its tooltips (a row's days, the links) show while it isn't the active window, as when Outlook has the keyboard:
        # Qt shows them only for an active window otherwise (release 5.200, decision 889).
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        # A task's preview on hover (release 5.200, decisions 886 and 887): one controller, after Windows' hover time.
        self.preview = task_preview.TaskPreview(lambda: self.ctx.model(), lambda: self.ctx.now().date(), windows_hover_ms,
                                                lambda: self.settings.exclude_from_capture, self)
        self._previewed: _EdgeFrame | None = None
        self.setObjectName("todayPanel")
        look.floating(self)  # Windows' round corners and edge while it floats (release 5.187, decision 862)
        self.setStyleSheet(style_sheet() + panel_qss())
        self.setWindowTitle("Today")
        self.setWindowIcon(kind_icon("today"))  # its icon only (release 5.323, decision 1594)
        self.setAccessibleName("Today side panel")
        self.setMouseTracking(True)
        self.clock = lambda: int(time.perf_counter() * 1000)
        settings = self.settings
        self.hover = Hover(settings.hover_ms if settings.hover_ms is not None else windows_hover_ms(), settings.contract_ms, settings.hover)
        self.place_ = self._read_place()
        self.dock = today_dock.Dock(self)  # docked at its edge when the owner ticks it (release 5.178)
        self.rows: list[_Row] = []
        self.picked: panel_select.Picked | None = None  # the row selected, which the keys act on (release 5.327)
        self.now_rows: list[_Row] = []
        self.extras: list[QWidget] = []
        self._detail: tuple[str, int | None, str | None] | None = None  # ("task" or "note", the Today item, the task)
        self._note_kind = "task"
        self._came_from = 0
        self._held_by_hotkey = False  # its hotkey gave it the keyboard, which holds it wide (release 5.327)
        self._drag_from: QPoint | None = None
        self._hidden_for_full_screen = False
        self._menu_open = False
        self.user_open = False
        self._built_for: date | None = None
        self._width_now = settings.rest_width
        self._rest = db.get_state(self.ctx.conn, REST_WIDTH_KEY)  # the width at rest, dragged and kept (decision 406)
        self._wide = db.get_state(self.ctx.conn, WIDE_WIDTH_KEY) or None  # the width widened, dragged and kept (decision 694)
        self._binned: tuple[int, tuple[str, bool]] | None = None  # a row's drag dropped on a bin: the item and its target (691, 822)
        self._own_drop = False  # a drop of the panel's own is being made: it draws once, after (release 5.159, decision 730)
        self.bins: today_bins.DropGroups | None = None  # the drop targets while a task's row is dragged (release 5.189)
        self.heads: list[_GroupHead] = []  # the bands' heads, at rest and widened (release 5.189)
        self.band_rows: dict[str, tuple[list[_Row], list[_Row]]] = {}  # each band's rows: its urgent half, then the rest
        self._dimmed: _Row | None = None
        self._dragging = False  # a drag of files, links or an email is over the panel (decision 407)
        self._moving: int | None = None  # the Today item one of its rows is being dragged to move (release 5.148)
        self._moved: tuple[int, int, str] | None = None  # where that drag was dropped: the item, the row beside, before or after
        # Now (release 5.219, the design workspace's docs/mods/card-and-now-plan.md, decisions 951 and 952): its rows, the first
        # the current task's, and its heading; a Now row being dragged (its task), and where a drag was dropped: a Today row
        # joining Now at a place, a Now row to a place on Now, or off Now (onto the list, beside a row or on a bin).
        self.now_rows: list[_Row] = []
        self.now_row: _Row | None = None
        self.now_head: QLabel | None = None
        self._now_moving: str | None = None
        self._joined: tuple[int, int] | None = None
        self._now_dropped: tuple | None = None
        self._drop_at: _EdgeFrame | None = None  # the row a drop would go to, marked
        self._cover_target: _EdgeFrame | None = None  # the same, under the cover
        self._grow = QVariantAnimation(self)
        self._grow.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._grow.valueChanged.connect(self._grown)
        self._build()
        self.grip = _Grip(self)
        self.grip.hide()
        self.setAcceptDrops(True)
        self.drop_cover = _DropCover(self)
        self._hover_timer = QTimer(self, interval=HOVER_TICK_MS, timeout=self._hover_tick)
        self._full_screen_timer = QTimer(self, interval=FULL_SCREEN_CHECK_MS, timeout=self._check_full_screen)
        self._day_timer = QTimer(self, interval=60_000, timeout=self._new_day)
        ctx.today_changed = self._today_changed
        screens = QGuiApplication.instance()
        screens.screenRemoved.connect(lambda _s: QTimer.singleShot(0, self.place_window))
        screens.screenAdded.connect(lambda _s: QTimer.singleShot(0, self.place_window))
        self.winId()
        self._set_no_activate(True)

    @property
    def settings(self):
        return self.wheels.config.today_panel

    def _monitors(self) -> list[Monitor]:
        return [Monitor(s.name(), s.serialNumber(), s.size().width(), s.size().height()) for s in QGuiApplication.screens()]

    # ================= building =================
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        top = QWidget(objectName="tpTop")
        top.setCursor(Qt.CursorShape.SizeAllCursor)
        top.setToolTip("Drag to move it. It snaps to the nearer side. Right-click for more")
        top.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        top.customContextMenuRequested.connect(self._top_menu)
        top.installEventFilter(self)
        self.top = top
        tl = QHBoxLayout(top)
        tl.setContentsMargins(16, 10, 8, 6)
        tl.setSpacing(8)
        head = QLabel("Today", objectName="tpHead")  # release 5.189 (decision 864): the panel's name, then the day and the count
        head.setMinimumWidth(1)  # its words' width when there's room; dragged narrow, it gives way too (decision 406)
        tl.addWidget(head)
        self.count = QLabel(objectName="tpGroup")
        self.count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # dragged narrow, the width decides (decision 406)
        self.count.setProperty("total", 0)
        tl.addWidget(self.count, 1)
        bulk = QToolButton()  # release 5.339, decision 1696
        bulk.setIcon(icon("checklist"))  # not Log progress's pencil, just under it
        bulk.setToolTip(today_bulk.NAME)
        bulk.setAccessibleName(today_bulk.TITLE)
        bulk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bulk.setAutoRaise(True)
        bulk.clicked.connect(lambda: self.bulk_edit())
        tl.addWidget(bulk)
        self.bulk_button = bulk  # shown while widened, with tasks on Today
        close = QToolButton()
        close.setIcon(icon("close"))
        close.setToolTip("Close the panel")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setAutoRaise(True)
        close.clicked.connect(lambda: self.action("close"))
        tl.addWidget(close)
        self.close_button = close  # shown while widened
        outer.addWidget(top)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        # The list
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list_widget = _ZoneList(self)
        self.list_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # the panel's width decides, not its rows
        self.list_lay = QVBoxLayout(self.list_widget)
        self.list_lay.setContentsMargins(6, 0, 6, 6)
        self.list_lay.setSpacing(0)  # flat rows that meet, so a lit group's rows meet too (release 5.189, decision 864)
        self.scroll.setWidget(self.list_widget)
        self.stack.addWidget(self.scroll)
        # Where a dragged row will land: a line between two rows (release 5.148, decision 643), outside the layout.
        self.row_line = QFrame(self.list_widget, objectName="tpDropLine")
        self.row_line.hide()
        # The detail: the panel's own bar, then a task's page (release 5.230, the design workspace's
        # docs/mods/views-standard-plan.md, decision 1015: the task page's TaskPane in its narrow form, built when a task's
        # detail first opens, ``panel_detail``), or a note's words.
        detail = QWidget()
        detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # its buttons mustn't widen the panel at rest
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 4)
        bar.setSpacing(4)
        self.detail_buttons = {}
        for key, label, how, tip in (("back", "Back", self.back, BACK_TIP), ("done", "Done", lambda: self.done(self._detail_item()), ""),
                                     ("remove", "Remove", lambda: self.remove(self._detail_item()), ""),
                                     ("add", "Add to Today", self._add_detail, ""),  # a task off Today's (release 5.200, decision 888)
                                     ("edit", "Edit", self._edit_detail, ""),
                                     ("make", "Make it a task", self._make_task, ""), ("browse", "Open", self._open_detail_in_browse, OPEN_TIP)):
            b = QPushButton(label, objectName="tpLink")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, h=how: h())
            bar.addWidget(b)
            self.detail_buttons[key] = b
        bar.addStretch()
        dl.addLayout(bar)
        self.note_page = PageView()  # a note's words (a Today note with no task)
        self.note_page.setOpenLinks(False)
        self.note_page.setFrameShape(QFrame.Shape.NoFrame)
        self.note_page.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.note_page.document().setDefaultStyleSheet(page_css())
        self.note_page.document().setDocumentMargin(12)
        dl.addWidget(self.note_page, 1)
        self.detail_lay = dl
        #: A task's page (``panel_detail.PanelDetail``), built the first time a task's detail opens (release 5.230).
        self.side: PanelDetail | None = None
        #: The details Back returns to, after a link to a task was followed in one (release 5.230): newest last.
        self._back: list[tuple] = []
        self.stack.addWidget(detail)
        # Below the list: what a state picked from a row did (release 5.76, decision 363), or Done, Remove or Back on Today
        # (release 5.115, decision 420), with Undo, for ten seconds; then, when it's wide, the box.
        self.note_row = QWidget()
        nl = QHBoxLayout(self.note_row)
        nl.setContentsMargins(6, 2, 6, 2)
        nl.setSpacing(4)
        self.note_label = QLabel(objectName="tpSub")
        self.note_label.setWordWrap(True)
        nl.addWidget(self.note_label)
        self.note_undo = UndoButton()
        self.note_undo.setObjectName("tpLink")
        self.note_undo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        nl.addWidget(self.note_undo)
        nl.addStretch()  # Undo right after the words, as in the status line
        self._note_timer = QTimer(self, singleShot=True, interval=UNDO_MS, timeout=self.note_row.hide)
        self.note_row.hide()
        outer.addWidget(self.note_row)
        self.box_row = QWidget(objectName="tpBoxRow")
        self.box_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)  # its hairline
        self.box_row.setFixedHeight(42)
        bl = QHBoxLayout(self.box_row)
        bl.setContentsMargins(6, 6, 6, 6)
        bl.setSpacing(4)
        # "Add a task" (release 5.189, decision 864): a quiet row while the box is empty and hasn't the keyboard; a click on
        # it, or N, makes it the box.
        self.add_button = QPushButton("Add a task", objectName="tpAdd")
        self.add_button.setIcon(icon("add", tokens.colour("text3")))
        self.add_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.add_button.setToolTip("A quick task, or a note on Today (N, with no task selected)")
        self.add_button.clicked.connect(self.open_box)
        bl.addWidget(self.add_button, 1)
        self.box = QLineEdit()
        self.box.setPlaceholderText("A quick task")
        self.box.returnPressed.connect(self.add_from_box)
        self.box.installEventFilter(self)
        bl.addWidget(self.box, 1)
        self.kind_button = QPushButton("Task", objectName="tpLink")
        self.kind_button.setToolTip("The box makes a quick task, or a note on Today")
        self.kind_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.kind_button.clicked.connect(self._switch_kind)
        bl.addWidget(self.kind_button)
        self.box_row.hide()
        outer.addWidget(self.box_row)
        self._show_add(True)

    def _say_count(self) -> None:
        """The top line's words: "Thu 8 Oct · 6 tasks" while the panel is 220 px wide or more, "6" under that."""
        total = int(self.count.property("total") or 0)
        if self.width() >= 220:
            day = self._today()
            self.count.setText(f"{WEEKDAYS[day.weekday()]} {day.day} {day.strftime('%b')} · {total} task{'' if total == 1 else 's'}")
        else:
            self.count.setText(str(total))

    # ================= opening and closing =================
    def action(self, do: str) -> None:
        """"toggle", "open" or "close", from a wheel, the tray or the palette. "hotkey", its own hotkey: opens it and closes
        it, and a press while it's open but not active brings the keyboard to it, widened."""
        showing = self.isVisible() or self._hidden_for_full_screen
        if do == "close" or (do == "toggle" and showing):
            self.close_panel()
        elif do == "open" or (do == "toggle" and not showing):
            self.open_panel()
        elif not showing:
            self.open_panel()
        elif self.isActiveWindow():
            self.close_panel()
        else:
            self.take_keyboard()

    def open_panel(self) -> None:
        self.user_open = True
        self._hidden_for_full_screen = False
        self.ctx.keep_state(OPEN_KEY, "1")
        self.hover.enabled = self.settings.hover
        self.hover.contract_ms = self.settings.contract_ms
        self.hover.hover_ms = self.settings.hover_ms if self.settings.hover_ms is not None else windows_hover_ms()
        self.refresh()
        self.dock.dock()  # docked at its edge when the owner ticked it (release 5.178, decision 834)
        self.place_window()
        self._apply_capture_rule()
        self.show()
        self.raise_()
        self._full_screen_timer.start()
        self._day_timer.start()

    def close_panel(self) -> None:
        # Only a panel that has the keyboard gives it back (release 5.327): closed by its ✕ or a wheel while the owner works
        # in another window, nothing is brought in front of that one.
        came_from = self._came_from if self.isActiveWindow() or selection.foreground() == int(self.winId()) else 0
        self.user_open = False
        self._hidden_for_full_screen = False
        self.ctx.keep_state(OPEN_KEY, "0")
        self._full_screen_timer.stop()
        self._day_timer.stop()
        self._hover_timer.stop()
        self.hover.pointer_out(self.clock())
        self.hover.contract()
        self.close_detail()
        self.preview.hide()
        self.hide()
        self.dock.undock()  # the strip given back (release 5.178, decision 835); the tick stays for next time
        self._came_from = came_from  # hiding it took the keyboard from it, which forgot it
        self._give_back()

    def _set_no_activate(self, on: bool) -> None:
        """Whether clicks leave the keyboard where it is. Off only while the box or the hotkey has the keyboard."""
        if os.name != "nt":
            return
        hwnd = wintypes.HWND(int(self.winId()))
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE if on else style & ~WS_EX_NOACTIVATE)

    def take_keyboard(self) -> None:
        """The hotkey while it's open: widened, with the keyboard here, until Esc gives it back."""
        self._remember_window()
        self._held_by_hotkey = True
        self._set_no_activate(False)
        self.hover.open_wide()
        self._update_state()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        if self.picked_row() is None:
            self._step(1)

    def _remember_window(self) -> None:
        """The window the keyboard is taken from, for Esc to give it back to: never the panel itself, when it has it already."""
        window = selection.foreground()
        if window != int(self.winId()):
            self._came_from = window

    def _give_back(self) -> None:
        if self._came_from:
            selection.bring_forward(self._came_from)
            self._came_from = 0

    # ================= the rows: the same as the Today view's =================
    def _model(self) -> Model:
        return self.ctx.model()

    def _today(self) -> date:
        return self.ctx.now().date()

    def _today_changed(self) -> None:
        """The browse tool or the capture window changed Today. Nothing to draw while the panel is closed, or while a drop of
        its own is being made, as it draws itself once that's done (release 5.159, decision 730)."""
        if self.user_open and not self._own_drop:
            self.refresh()

    def refresh(self) -> None:
        """Read what's on Today and draw it again; and the detail, while it's open. A detail whose item left Today goes back
        to the one before it (release 5.230), or to the list."""
        if self._detail and self._detail[1] is not None and not any(a.id == self._detail[1] for a in self._model().today_items()):
            self._detail = self._pop_back()
            if self._detail is None:
                self._back = []
                if self.side is not None:
                    self.side.leave()
                self.stack.setCurrentIndex(0)
        m, today = self._model(), self._today()
        self._built_for = today
        self.preview.hide()  # its row is drawn again (release 5.200, decision 886)
        self._previewed = None
        self._mark_drop(None)
        self._cover_target = None
        # Rebuilt out of sight (release 5.306, decision 1488: the speed plan's fix H): every row made with the list hidden
        # and its painting off, then shown once, rather than each row shown and laid out as it's added.
        lw = self.list_widget
        hide = not lw.isHidden()
        if hide:
            lw.setUpdatesEnabled(False)
            lw.hide()
        try:
            self._build_rows(m, today)
        finally:
            if hide:
                lw.show()
                lw.setUpdatesEnabled(True)
        self.picked = panel_select.after_redraw(self, self.picked)
        self._mark_cursor()
        self._apply_wide()
        if self._detail:
            self._show_detail(keep_scroll=True)
        self.place_window()

    def _build_rows(self, m: Model, today: date) -> None:
        """The list's rows made again from the model: the old ones taken away, then the meeting line, Now, the bands,
        Overdue and Next 7 days, and Done today (``refresh``'s, release 5.306)."""
        while self.list_lay.count():
            w = self.list_lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.rows = []
        self.extras = []
        self.heads = []
        self.band_rows = {}
        # The first day's overdue tasks, one line about them until its × (release 5.335, decision 1647).
        first = today_bulk.first_line(self.browse, lambda: self.bulk_edit(late=True), self.hide_first_due)
        if first is not None:
            self._add(first)
        come = lists.key_dates_come(m, today)  # the key dates whose day has come, named on their task's row (decision 1652)
        self._add_meeting_line(m)  # first, the next meeting (release 5.127, decision 490)
        # Now: the current task (release 5.177, the current task plan's decision 828), and since release 5.219 every task on
        # Now in the owner's order (decision 951), each shown once, so its band leaves it out.
        self.now_row = None
        now = current_ui.add_now_panel(self, m, today)
        # In priority bands (release 5.154, decision 688), each named while widened, each band's urgent tasks first (release
        # 5.176, the urgency plan's decision 820): ``views.today_order``, as the Today view, the moves and the keyboard have it.
        workdays = self.browse._workdays()
        bands = today_bands(m, today, workdays, now)
        hot = urgency.urgent_ids(m, (a for _, _, g in bands for a in g), today, workdays)
        total = sum(len(items) for _, _, items in bands) + sum(1 for a in m.today_items() if a.subject in now)
        self.count.setProperty("total", total)
        self._say_count()
        shown = {band for band, _name, _items in bands}
        names = {band: name for band, name, _items in bands}
        for band in TODAY_BANDS:  # every band has a head; one with nothing on Today shows only while a task is dragged
            if band not in shown:
                empty = _GroupHead(band, TODAY_BAND_NAMES[band], 0)
                empty.hide()
                self.heads.append(empty)
                self.list_lay.addWidget(empty)  # hidden, in its place
                continue
            items = next(g for b, _n, g in bands if b == band)
            name = names[band]
            label = _GroupHead(band, name, len(items))
            label.setToolTip(f"{name}: drag a task onto a group to change its priority")
            self.heads.append(label)
            self._add(label)
            self.band_rows[band] = ([], [])
            first_rest = next((a.id for a in items if a.id not in hot), None) if any(a.id in hot for a in items) else None
            for a in items:
                t = m.tasks.get(a.subject) if a.subject else None
                since = f"since {since_text(a.added, today)} · " if a.added[:10] < today.isoformat() else ""
                where = project_text(m, t.id) if t else ""  # its project (the list rows review, decision L3)
                cell = due_cell(t, today) if t else None
                # The state is a button of its own (release 5.76), not words in the second line; the rest is joined as
                # the list rows review joins quiet words (release 5.78).
                state = "" if t is None or t.discarded else t.state
                put = reminder = "reminder" if a.added_by == edits.REMINDER else ""  # a reminder put it here (release 5.116, decision 415)
                # Its follow-up once the day has come (release 5.139, decisions 580 and 595); while it's waiting, its tile's
                # hourglass says so (release 5.138, decision 567).
                wait = waits.current(m, t.id) if t else None
                reminder = waits.today_words(m, wait, today, bool(put)) or reminder
                tile = (task_tile.tile(m, t.id, today, task_tile.marks(m, today), hide=("today",), flat=True)
                        if t is not None and not t.discarded else None)
                # A task first in its band by its date says why (decision 821).
                why = f"Urgent: {urgency.why(m, t, today, workdays)}" if t is not None and a.id in hot and not t.urgent else ""
                # A task's preview has its project and its wait (release 5.200, decision 887): under them, the row's own words.
                dates = come_words(come.get(t.id, []), today) if t is not None else ""
                note = " · ".join(x for x in (dates, f"On Today {since.rstrip(' ·')}" if since else "",
                                              "Put on Today by its reminder" if put else "") if x) + (f"\n{why}" if why else "")
                row = _Row(self, a.id, t.id if t else None, t.title if t else a.note,
                           " · ".join(x for x in (where, dates, reminder, since.rstrip(" ·")) if x) + (f"\n{why}" if why else ""),
                           cell, state, "", tile, note=note.strip())  # its group's head says its priority: no edge (release 5.189)
                if row.tile is not None:
                    row.tile.named = dates  # why it's here, if by a key date (release 5.335, decision 1652)
                row.band = band
                row.urgent = a.id in hot  # its half (decision 820)
                self.band_rows[band][0 if row.urgent else 1].append(row)
                if a.id == first_rest:  # the hairline between the halves (decision 821)
                    row.rule = today_bins.colour_of(band).name()
                    if row.preview_task:  # said in its preview, which takes its tooltip's place (release 5.200)
                        row.preview_note = "\n".join(x for x in (row.preview_note, RULE_TIP) if x)
                    else:
                        row.setToolTip(tip_with(row.toolTip(), RULE_TIP))
                self.rows.append(row)
                self._add(row)
        if not total:
            self._add(QLabel("Nothing on Today.", objectName="tpSub"))
        self._add_due_section(m, today)
        self._add_done_section(m, today)
        self.list_lay.addStretch()

    def _add(self, widget: QWidget) -> None:
        """A row in the list, shown at once, so the list's height counts it straight away."""
        self.list_lay.addWidget(widget)
        widget.show()

    def _fold(self, key: str, label: str, late: bool = False) -> bool:
        """A folded heading, which remembers whether it's open; ``late`` is Overdue's, in the late red. Returns whether it's
        open."""
        kept = db.get_state(self.ctx.conn, key)
        is_open = (db.get_state(self.ctx.conn, DUE_OPEN_KEY) if kept is None and late else kept) == "1"
        fold = QToolButton(objectName="tpFold")
        fold.setProperty("late", late)
        fold.setText(label)
        fold.setIcon(icon("chevron-down" if is_open else "chevron-right"))
        fold.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        fold.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)  # its ground across the list (release 5.225)
        fold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        fold.clicked.connect(lambda: (self.ctx.keep_state(key, "0" if is_open else "1"), self.refresh()))
        self.extras.append(fold)
        self._add(fold)
        return is_open

    def _add_line(self, text: str, when: DueCell | None, links: list[tuple[str, str, Callable[[], object]]],
                  task_id: str | None = None) -> _EdgeFrame:
        """A line of words: its words, its date, each link's name, tooltip and what it does, and its task, where a drop on
        it goes. Returns the row."""
        line = _EdgeFrame(objectName="tpRow")
        line.panel = self
        line.task_id, line.title = task_id, text
        lay = QHBoxLayout(line)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(4)
        lay.addWidget(_Elided(text, "tpSub"), 1)
        if when:  # short, as a Today row's (decision 443)
            lay.addWidget(due_label(when))
        for name, tip, do in links:
            link = QPushButton(name, objectName="tpLink")
            link.setToolTip(tip)
            link.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            link.clicked.connect(lambda _=False, do=do: do())
            lay.addWidget(link)
        self.extras.append(line)
        self._add(line)
        return line

    # ================= the next meeting (release 5.127, the cold-eyes plan's decision 490) =================
    def _add_meeting_line(self, m: Model) -> None:
        """The first line: the meeting under way, else the next one, its subject and its minutes ("in 20 min", "now"), with
        Agenda and Notes once it's linked, or Link…, which opens it on Today in the browse tool, and Notes (release 5.216).
        A short quiet line when the calendar couldn't be read; nothing when no meeting is left today, or with the switch off."""
        self.meeting_line: _EdgeFrame | None = None
        self.meeting_drawn: tuple = ()
        day, cal = today_meetings.day_of(self.ctx)
        if day is None:
            return
        self.meeting_drawn = self._meeting_state(day, cal)
        x = day.lead
        if x is None:
            if cal.kind:
                self._add(QLabel(f"Meetings: {meetings.PROBLEM_WORDS[cal.kind]}", objectName="tpSub"))
            return
        target = x.target
        if target:
            links = [("Agenda", "Its agenda, in the browse tool", lambda: self._agenda_in_browse(target)),
                     ("Notes", "Notes of a discussion or meeting, for today's meeting", lambda: today_meetings.open_notes(self.browse, x))]
        elif x.appointment.key and not x.appointment.private:  # Notes for an unlinked one too (release 5.216, decision 934)
            links = [("Link…", "Link it to a meeting task or a person, on Today in the browse tool", lambda: self._link_in_browse(x)),
                     ("Notes", f"Notes of a discussion or meeting: a new meeting, “{today_meetings.notes_name(x)}”, under the task you pick there",
                      lambda: today_meetings.open_notes(self.browse, x))]
        else:
            links = []
        line = self.meeting_line = self._add_line(x.appointment.title, today_meetings.time_cell(x, self._today()), links,
                                                  task_id=target if target and not is_person(target) else None)
        # The first line at rest too, unlike the folded sections' rows: its commands only once it's widened.
        self.extras.remove(line)
        self.extras += line.findChildren(QPushButton, "tpLink")
        mark = QLabel()
        mark.setPixmap(icon("person" if target and is_person(target) else "agenda" if target else "calendar",
                            tokens.colour("accent" if target else "text2"), size=14).pixmap(icon_size(14)))
        mark.setToolTip("The meeting under way, or your next one, from your Outlook calendar")
        line.layout().insertWidget(0, mark)
        line.setToolTip(plain_tip(meetings.context_words(m, x)))

    @staticmethod
    def _meeting_state(day: meetings.DayMeetings, cal: meetings.TodayCalendar) -> tuple:
        lead = day.lead
        return (lead.appointment, lead.when, lead.target) if lead else (cal.kind,)

    def _agenda_in_browse(self, target: str) -> None:
        self.browse.show_browse()
        today_meetings.open_agenda(self.browse, target)

    def _link_in_browse(self, x: meetings.Meeting) -> None:
        """Link… from the panel: the browse tool on Today, where Link…'s list takes the keyboard (the panel never does)."""
        self.browse.show_browse(view="today")
        today_meetings.pick_link(self.browse, x)

    def _tick_meeting(self) -> None:
        """Each minute while it's open: the line's minutes move on in place; a new lead, or a read that failed, draws it
        again."""
        day, cal = today_meetings.day_of(self.ctx)
        if day is None:
            if self.meeting_drawn or self.meeting_line is not None:
                self.refresh()
            return
        if self._meeting_state(day, cal) != self.meeting_drawn:
            self.refresh()
            return
        if self.meeting_line is not None and day.lead is not None:
            label = self.meeting_line.findChild(QLabel, "tpDue")
            if label is not None:
                fill_due(label, today_meetings.time_cell(day.lead, self._today()))

    def _add_due_section(self, m: Model, today: date) -> None:
        """Overdue and Next 7 days, each a fold (release 5.340, decision 1665; one, Due in the next 7 days, before), Overdue
        only when something is and open or shut as the other until it's clicked. Each row is a ``_DueRow``."""
        mine = db.get_state(self.ctx.conn, TODAY_MINE_KEY) == "1"
        marks = task_tile.marks(m, today)
        for name, entries in due_groups(today_due_entries(m, today, self.ctx.settings.me, mine), today):
            late = name == OVERDUE
            if not self._fold(OVERDUE_OPEN_KEY if late else DUE_OPEN_KEY, f"{name} · {len(entries)}", late=late):
                continue
            for t in entries:
                is_key_date = isinstance(t, key_dates.Due)
                task = t.task if is_key_date else t
                words = key_dates.label(t.key_date, today) if is_key_date else ""  # a key date's own, whole
                row = _DueRow(self, None, task.id, f"{words} · {task.title}" if is_key_date else task.title,
                              words or project_text(m, task.id), None, task.state, "",
                              None if is_key_date else task_tile.tile(m, task.id, today, marks, hide=("today",), flat=True), note=words)
                if is_key_date and self.cards_on():  # its task's card, its own words under it (decision 887)
                    row.preview_task, row.preview_note = task.id, words
                    row.title_label.setToolTip("")
                    row.setToolTip("")
                self.extras.append(row)
                self._add(row)

    def _add_done_section(self, m: Model, today: date) -> None:
        """Done today, each row with Back on Today (release 5.115, decision 420). Since release 5.235 (decision 1039) what
        was done before Clear finished, that day, is left out; with nothing left, the fold isn't drawn. Since release 5.228
        (row 8) each is a ``_DoneRow``: a task's has its double-click, its tile's menu and its card, "Done at 14:05" the
        card's note. No priority edge: it's done."""
        done = m.done_on(today, edits.cleared_at(self.ctx.conn, today))
        if not done or not self._fold(DONE_OPEN_KEY, f"Done today · {len(done)}"):
            return
        for a in done:
            t = m.tasks.get(a.subject) if a.subject else None
            at = (a.closed or "")[11:16]
            line = _DoneRow(objectName="tpRow")
            line.panel, line.item_id = self, a.id
            line.task_id, line.title = (t.id, t.title) if t else (None, a.note)
            lay = QHBoxLayout(line)
            lay.setContentsMargins(4, 2, 4, 2)
            lay.setSpacing(4)
            words = _Elided(f"{t.title if t else a.note}  ({at})", "tpDone")
            lay.addWidget(words, 1)
            back = QPushButton("Back on Today", objectName="tpLink")
            back.setToolTip("Put it back on Today, as it was")
            back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            back.clicked.connect(lambda _=False, i=a.id: self.put_back(i))
            lay.addWidget(back)
            if t is not None and self.cards_on():  # its card while widened, its title's tooltip the card's (decision 887)
                line.preview_task, line.preview_note = t.id, f"Done at {at}"
                words.setToolTip("")
            self.extras.append(line)
            self._add(line)

    # ================= a row's state (release 5.76, round 7's item 101) =================
    def state_clicked(self, row: _Row, at: QPoint | None = None) -> None:
        """A row's state: the browse tool's state menu, under its circle. The panel stays open while the menu is."""
        if row.task_id is None or row.tile is None:
            return
        if at is None:
            at = row.tile.mapToGlobal(row.tile.circle_rect().bottomLeft() + QPoint(0, 2))
        self._menu_open = True
        try:
            # Its ``after`` draws the panel, once, and only the work windows the task, or a branch under it, can reach are
            # drawn again (release 5.306, decision 1488).
            m = self._model()
            with self._drawn_once(), self.browse.work_touches([row.task_id, *m.descendants_of(row.task_id)]):
                self.browse.popup_state_menu(row.task_id, at, after=self.refresh, tell=self.tell_state)
        finally:
            self._menu_open = False

    def row_menu(self, row: _Row, at: QPoint) -> None:
        """A task's right-click menu (release 5.138, the task tile plan's decisions 573 and 576): the tile's, with Today's own
        on top, and Move to top and Move to bottom since release 5.148 (decision 646). A note's has Today's own lines alone.
        The panel stays open while it is."""
        task_id, item_id = row.task_id, row.item_id
        moves = self._move_lines(row)
        if getattr(row, "on_now", False):  # a row under Now moves among Now's (release 5.219, decision 952)
            moves = current_ui.now_moves(self.browse, task_id, [r.task_id for r in self.now_rows])
        if task_id is None:
            menu = QMenu(self)
            menu.setToolTipsVisible(True)
            for label, do, tip in (("Done for today\tSpace", lambda: self.done(item_id), "Off Today"),
                                   ("Remove from Today\tDelete", lambda: self.remove(item_id), "Off Today"), *moves):
                menu.addAction(label, do).setToolTip(tip)
        else:
            # Details (release 5.235, decision 1040): the panel's detail, as Enter on the row selected.
            came = lists.key_dates_come(self._model(), self._today()).get(task_id, [])  # its key dates come (release 5.335)
            asks = off_today.asks(self._model(), task_id)  # release 5.342
            own = [("Done for today\tSpace", lambda: self.done(item_id), off_today_ui.TIP if asks else DONE_TIP),  # release 5.199, decision 884
                   ("Later…", lambda: self.later(task_id, item_id), "Off Today until a later day, when its reminder puts it back"),
                   ("Remove from Today\tDelete", lambda: self.remove(item_id), off_today_ui.TIP if asks else "Off Today; the task stays as it is"),
                   *self.browse.key_dates_done_lines(came),
                   ("Details\tEnter", lambda: self.open_detail(item_id), DETAILS_TIP), *moves]
            menu = tile_ui.tile_menu(self.browse, task_id, self, own,
                                     state_pick=lambda to, branch: self.browse.set_state(task_id, to, branch, self.refresh, self.tell_state))
        if menu is None:
            return
        self._menu_open = True
        try:
            self.run_menu(menu, at)
        finally:
            self._menu_open = False
            menu.deleteLater()
        self.refresh()
        self._hover_timer.start()

    def done_menu(self, row: _DoneRow, at: QPoint) -> None:
        """A Done today row's right-click (release 5.228, row 8): the tile's menu for its task, with Back on Today and
        Details as its own lines, under the two that open it; a note's row, Back on Today alone. The panel stays open while it is."""
        item_id, task_id = row.item_id, row.task_id
        if item_id is None:
            return
        own = [("Back on Today\tD" if task_id else "Back on Today", lambda: self.put_back(item_id), "Put it back on Today, as it was")]
        if task_id:
            own.append(("Details\tEnter", lambda: self.open_detail(None, task_id), DETAILS_TIP))
            menu = tile_ui.tile_menu(self.browse, task_id, self, own,
                                     state_pick=lambda to, branch: self.browse.set_state(task_id, to, branch, self.refresh, self.tell_state))
        else:
            menu = QMenu(self)
            menu.setToolTipsVisible(True)
            for label, do, tip in own:
                menu.addAction(label, do).setToolTip(tip)
        if menu is None:
            return
        self._menu_open = True
        try:
            self.run_menu(menu, at)
        finally:
            self._menu_open = False
            menu.deleteLater()
        self.refresh()
        self._hover_timer.start()

    def due_menu(self, row: _EdgeFrame, at: QPoint) -> None:
        """A Due row's right-click (release 5.200, decision 888): the tile's menu for its task, as a Today row's is, with Add
        to Today and Later… on top, as its links are (Add to Today only while it's off Today: a key date's task may be on
        it), and since release 5.235 (decision 1040) **Details**, the panel's detail, which a click no longer opens. The
        panel stays open while it is."""
        task_id = row.task_id
        if not task_id:
            return
        on_today = any(a.subject == task_id for a in self._model().today_items())
        own = [] if on_today else [("Add to Today\tD", lambda: self.browse.add_to_today(task_id), "Put it on Today")]
        own.append(("Later…", lambda: self.later(task_id, None), "Off this list until a later day, when its reminder puts it on Today"))
        own.append(("Details\tEnter", lambda: self.open_detail(None, task_id), DETAILS_TIP))
        menu = tile_ui.tile_menu(self.browse, task_id, self, own,
                                 state_pick=lambda to, branch: self.browse.set_state(task_id, to, branch, self.refresh, self.tell_state))
        if menu is None:
            return
        self._menu_open = True
        try:
            self.run_menu(menu, at)
        finally:
            self._menu_open = False
            menu.deleteLater()
        self.refresh()
        self._hover_timer.start()

    def run_menu(self, menu: QMenu, at: QPoint) -> None:
        """Show a menu and wait for it. Tests replace it."""
        menu.exec(at)

    def open_in_browse(self, task_id: str) -> None:
        """A tile's double-click: the task as Settings' Open a task in says, its work window (to start) or its page, and the
        other with Shift (release 5.174, decision 815; the workspace since release 5.165's decision 756). Since release 5.227
        the work window opens on its own, the browse window left as it is, shown or hidden (decision 965). The panel's own
        detail stays on its buttons."""
        from docrepo.ui import task_open  # the browse window's, imported when it's used

        task_open.open_task(self.browse, task_id, other=task_open.shift_held())

    def tell_state(self, text: str, undo: Callable[[], None] | None) -> None:
        """What a pick did, under the list, with Undo for ten seconds (decision 363)."""
        self.note_label.setText(text)
        self.note_row.show()
        self._note_timer.start()
        if undo is not None:
            self.note_undo.offer(undo)
        else:
            self.note_undo.forget()

    # ================= what the buttons do: the browse tool's own methods =================
    def done(self, item_id: int | None) -> None:
        """The tick box, Done or Space. On an open task, since release 5.166 (decision 755), Log progress opens for it on
        Closed, and nothing changes until its Enter. On a note, or a task already closed, it's off Today at once, said under
        the list with Undo (decisions 420 and 421)."""
        self._close_item(item_id, "Done")

    def remove(self, item_id: int | None) -> None:
        self._close_item(item_id, "Removed")

    def work_on(self, task_id: str | None) -> None:
        """Work on it, from a task's row or W (release 5.199, decisions 880 and 884): the tile menu's line, so the task becomes
        the current one and its work window opens, in front; its Done for today shows while the task is on Today (release
        5.227, decision 1154). Redrawn, the task is under Now."""
        if task_id:
            current_ui.work_on(self.browse, task_id)

    def _close_item(self, item_id: int | None, how: str) -> None:
        if item_id is None:
            return
        subject = next((a.subject for a in self._model().today_items() if a.id == item_id), None)
        asks = off_today.asks(self._model(), subject)
        self._menu_open = self._menu_open or asks  # a project's Off Today keeps the panel open while it is (release 5.342)
        try:
            with self._drawn_once():  # drawn once, below (release 5.306, decision 1488)
                self.browse.close_today_item(item_id, how, tell=self.tell_state, log=how == "Done", check=True)  # a tick opens Log progress (5.166)
        finally:
            if asks:
                self._menu_open = False
                self._hover_timer.start()
        kept = asks and any(a.id == item_id for a in self._model().today_items())  # Keep on Today: its detail stays too
        if self._detail and self._detail[1] == item_id and not kept:
            self.back()  # the detail before it, after a task's link was followed (release 5.230); else the list
        self.refresh()
        self._update_state()

    def later(self, task_id: str | None, item_id: int | None) -> None:
        """Later (release 5.116, decision 417): the browse tool's menu, under the pointer, with what it did said here. The
        panel stays open while the menu is."""
        if not task_id:
            return
        self._menu_open = True
        try:
            with self._drawn_once():  # drawn once, below (release 5.306, decision 1488)
                self.browse.later_menu(task_id, item_id, QCursor.pos(), tell=self.tell_state)
        finally:
            self._menu_open = False
        self.refresh()
        self._hover_timer.start()

    def put_back(self, item_id: int) -> None:
        """Back on Today, on a row of Done today (decision 420), at the bottom since release 5.148 (decision 645)."""
        with self._drawn_once():  # drawn once, below (release 5.306, decision 1488)
            self.browse.put_back_today(item_id, tell=self.tell_state)
        self.refresh()

    # ================= the owner's order (release 5.148, decisions 643, 646 and 648) =================
    def move_item(self, item_id: int, *, to: str | None = None, beside: tuple[int, str] | None = None) -> None:
        """A move from the panel, the browse tool's own: to the top, the bottom, up or down, or beside another row as a drag
        drops it. The list is drawn again, once (release 5.159), with the keyboard still on the item."""
        with self._drawn_once():
            self.browse.move_today(item_id, to=to, beside=beside, follow=False)
        self.refresh()
        self.show_picked()

    def _move_lines(self, row: _Row) -> list[tuple[str, Callable[[], None], str]]:
        """Move to top and Move to bottom for a row's menu (decision 646), each only where it would move it: within its band
        since release 5.154 (decision 689), and since release 5.176 within its half (the urgency plan's decision 820)."""
        band = getattr(row, "band", "")
        in_band = [r for r in self.rows if getattr(r, "band", "") == band]
        same = [r for r in in_band if _half(r) == _half(row)]
        at = same.index(row) if row in same else -1
        where = f"in {today_bins.TODAY_BAND_NAMES[band]}" if len(in_band) < len(self.rows) else "on Today"
        if len(same) < len(in_band):
            where = f"among {'the urgent tasks' if getattr(row, 'urgent', False) else 'the tasks after the urgent ones'} {where}"
        item_id = row.item_id
        lines: list[tuple[str, Callable[[], None], str]] = []
        if at > 0:
            lines.append(("Move to top", lambda: self.move_item(item_id, to="top"), f"First {where}. Alt+Up moves it one place"))
        if 0 <= at < len(same) - 1:
            lines.append(("Move to bottom", lambda: self.move_item(item_id, to="bottom"), f"Last {where}. Alt+Down moves it one place"))
        return lines

    def can_drag_rows(self) -> bool:
        """Today's rows are dragged into order while the panel is widened, with its list showing (decision 643); since
        release 5.219 Now's too, within Now or between Now and the list (decision 952)."""
        return self.hover.wide and self._detail is None and self.stack.currentIndex() == 0 and len(self.rows) + len(self.now_rows) > 1

    def start_row_drag(self, row: _Row) -> None:
        """Drag a Today row to a new place. Its drag carries its item in a format of its own, so it's never taken for a file
        (decision 648); the move is made once the drag is over, as the rows are drawn again then. Since release 5.219 a row
        under Now is dragged the same way (decision 952): within Now, or out onto the list; and a Today row dropped on Now
        joins it there."""
        on_now = row in self.now_rows
        task_id, item_id = row.task_id, row.item_id
        mime = QMimeData()
        mime.setData(ROW_MIME, QByteArray(("" if item_id is None else str(item_id)).encode("ascii")))
        drag = QDrag(row)
        drag.setMimeData(mime)
        drag.setPixmap(row.grab())
        drag.setHotSpot(row.mapFromGlobal(QCursor.pos()))
        self.preview.hide()  # release 5.200, decision 886
        self._moving, self._moved, self._binned = (None if on_now else item_id), None, None
        self._now_moving, self._joined, self._now_dropped = (task_id if on_now else None), None, None
        self._open_bins(row)  # a task's drag makes the groups targets (release 5.154, decision 690; 5.189, 864)
        if on_now and self._dimmed is None:  # a row under Now whose task isn't on Today: no groups, but dimmed all the same
            effect = QGraphicsOpacityEffect(row)
            effect.setOpacity(0.35)
            row.setGraphicsEffect(effect)
            self._dimmed = row
        try:
            self.run_drag(drag)
        finally:
            self._moving = None
            self._now_moving = None
            self._show_row_line(None)
            self._close_groups()
        moved, self._moved = self._moved, None
        binned, self._binned = self._binned, None
        joined, self._joined = self._joined, None
        now_dropped, self._now_dropped = self._now_dropped, None
        if now_dropped is not None and task_id:
            self.now_dropped(task_id, item_id, now_dropped)
        elif joined is not None:
            self.join_now(*joined)
        elif binned is not None:
            self.bin_item(*binned)
        elif moved is not None:
            self.move_item(moved[0], beside=(moved[1], moved[2]))
        self._hover_timer.start()

    def _row_dragging(self) -> bool:
        """Whether one of the panel's own rows is being dragged: a Today row, or one under Now (release 5.219)."""
        return self._moving is not None or self._now_moving is not None

    # ================= Now's rows dragged (release 5.219, the design workspace's docs/mods/card-and-now-plan.md, 952) =================
    def now_slot(self, at: QPoint) -> int | None:
        """Where on Now a drag at ``at``, a point on the screen, would land: 0 (the top, on its heading too) to the number of
        tasks on Now (the bottom), by the halves of Now's rows; None away from Now."""
        if not self.now_rows or self.stack.currentIndex() != 0:
            return None
        viewport = self.scroll.viewport()
        if not viewport.rect().contains(viewport.mapFromGlobal(at)):
            return None
        box = self.now_rows[0].parentWidget()
        if box is None or not box.rect().contains(box.mapFromGlobal(at)):
            return None
        y = box.mapFromGlobal(at).y()
        return next((i for i, r in enumerate(self.now_rows) if y < r.geometry().center().y()), len(self.now_rows))

    def _show_now_line(self, slot: int) -> None:
        """The line where a drag will land on Now: over the ``slot``-th row, or under the last."""
        rows = self.now_rows
        self._show_row_line((rows[slot], "before") if slot < len(rows) else (rows[-1], "after"))

    def _unlight(self) -> None:
        """No band lit: the drag is over Now, not the groups."""
        if self.bins is not None and self.bins.hot is not None:
            self.bins.set_hot(None)
            self._light(None)

    def _join_over(self, moving: int, event) -> int | None | bool:
        """A Today row's drag over Now (decision 952): the place on Now it would join at, with its line shown; None over Now
        where it can't (a note, or a task that can't be on Now); False away from Now, where the list's own rules take it."""
        slot = self.now_slot(self.mapToGlobal(event.position().toPoint()))
        if slot is None:
            return False
        self._unlight()
        row = next((r for r in self.rows if r.item_id == moving), None)
        if row is None or not row.task_id or not now_list.can_be_on_now(self._model(), row.task_id):
            self._show_row_line(None)
            event.ignore()
            return None
        self._show_now_line(slot)
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        return slot

    def _now_drag_over(self, task_id: str, event) -> tuple | None:
        """A Now row's drag moved or dropped here (decision 952): what a drop would do, with its line shown. ("place", n): to
        the n-th place on Now; ("bin", target): off Now and onto a bin, which sets its priority as any row's drop does;
        ("off", beside): off Now, back into its band, beside a row of its own band and half (an item and "before" or
        "after") or at the place it kept (None). None where nothing would change, or away from the list. A task that isn't
        on Today moves only within Now."""
        at = self.mapToGlobal(event.position().toPoint())
        ids = [r.task_id for r in self.now_rows]
        row = next((r for r in self.now_rows if r.task_id == task_id), None)
        slot = self.now_slot(at)
        found: tuple | None = None
        line: tuple[_Row, str] | None = None
        if row is not None and slot is not None:
            self._unlight()
            if slot not in (ids.index(task_id), ids.index(task_id) + 1):  # where it is: nothing
                found = ("place", slot)
        elif row is not None and row.item_id is not None:
            viewport = self.scroll.viewport()
            on_bin = self._bin_under(event)
            if on_bin is not False:  # a bin, or its own band's head: off Now, into its band (and that bin's priority)
                found = ("bin", on_bin) if on_bin is not None else ("off", None)
            elif viewport.rect().contains(viewport.mapFromGlobal(at)):
                line = self.row_target(at)
                if line is not None and _half(line[0]) != _half(row):
                    line = None  # beside a row only of its own band and half, as any row's drag (decisions 689 and 820)
                found = ("off", (line[0].item_id, line[1]) if line is not None else None)
        if found is not None and found[0] == "place":
            self._show_now_line(found[1])
        else:
            self._show_row_line(line)
        if found is None:
            event.ignore()
        else:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        return found

    def join_now(self, item_id: int, slot: int) -> None:
        """A Today row dropped on Now (decision 952): its task joins Now at ``slot`` and stays on Today, said under the list."""
        m = self._model()
        a = next((x for x in m.today_items() if x.id == item_id), None)
        if a is None or not a.subject or not now_list.can_be_on_now(m, a.subject):
            return
        now_list.put(self.ctx.conn, a.subject, slot)
        ids = now_list.stored(self.ctx.conn)
        at = ids.index(a.subject) if a.subject in ids else 0
        self.tell_state(f"{m.task(a.subject).title}: on Now, "
                        + ("the task you're working on." if at == 0 else f"{at + 1} of {len(ids)}."), None)
        self._now_changed()

    def now_dropped(self, task_id: str, item_id: int | None, found: tuple) -> None:
        """A Now row dropped (decision 952): to a new place on Now (``current.place``), or off Now, back into its band beside
        the row it was dropped by, or onto a bin, whose priority it takes (``bin_item``)."""
        kind, what = found
        ids = [r.task_id for r in self.now_rows]
        if kind == "place" and task_id in ids:
            at = ids.index(task_id)
            new = [x for x in ids if x != task_id]
            new.insert(what if what <= at else what - 1, task_id)
            now_list.place(self.ctx.conn, new)
            self._now_changed()
            return
        if kind not in ("bin", "off") or item_id is None:
            return
        now_list.take(self.ctx.conn, task_id)
        if kind == "bin":
            self.bin_item(item_id, what)  # it says what the bin did, with Undo
            return
        t = self._model().tasks.get(task_id)
        self.tell_state(f"{t.title if t else 'It'}: off Now, back in its band.", None)
        if what is not None:
            self.move_item(item_id, beside=what)
        self._now_changed()

    def _now_changed(self) -> None:
        """Now changed from the panel: the browse window's Today drawn again, and the panel once."""
        with self._drawn_once():
            current_ui.redraw(self.browse)
        self.refresh()

    def add_to_now(self, task_id: str | None) -> None:
        """Shift+W on the keyboard's row (release 5.219, decision 949): Add to Now, the task at the bottom of Now."""
        if task_id:
            with self._drawn_once():
                current_ui.add_to_now(self.browse, task_id, tell=self.tell_state)
            self.refresh()

    # ================= the bins (release 5.154, decisions 690 and 691) =================
    def _open_bins(self, row: _Row) -> None:
        """While a task's row is dragged, each priority group is a target (release 5.189, decision 864, redrawing 690's bins):
        the empty bands' heads show as slim targets, every head shows its Urgent chip, the groups are outlined, and the
        dragged row is dimmed. None for a note (decision 692)."""
        if not row.task_id:
            return
        m = self._model()
        items = m.today_items()
        a = next((x for x in items if x.id == row.item_id), None)
        if a is None:
            return
        for head in self.heads:
            if not head.count:
                head.show()
            head.set_drop(None, False, False, True)
        # Laid out at once, the list as tall as its rows now, so the groups are measured where they'll be.
        self.list_widget.resize(self.list_widget.width(), max(self.list_widget.height(), self.list_lay.sizeHint().height()))
        self.list_lay.activate()
        if self.bins is None:
            self.bins = today_bins.DropGroups(self)
            self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._regroup())
        area, groups = self._groups()
        self.bins.open_for(m.today_band(a), today_bins.counts_of(m, items), area,
                           bool(getattr(row, "urgent", False)), groups)  # its own half isn't a target (release 5.176, decision 822)
        effect = QGraphicsOpacityEffect(row)
        effect.setOpacity(0.35)
        row.setGraphicsEffect(effect)
        self._dimmed = row

    def _groups(self) -> tuple[QRect, list[today_bins.Group]]:
        """The list's area in the panel, and each band as a target in it: its head, its chip and its halves' rows."""
        viewport = self.scroll.viewport()
        area = QRect(viewport.mapTo(self, QPoint(0, 0)), viewport.size())

        def box(w: QWidget) -> QRect:
            return QRect(w.mapTo(self, QPoint(0, 0)) - area.topLeft(), w.size())

        def head_box(w: _GroupHead) -> QRect:  # its zone's top, not the room over it (release 5.340)
            return w.ground_rect().translated(box(w).topLeft())

        groups = []
        for head in self.heads:
            if not head.isVisibleTo(self):
                continue
            urgent, rest = self.band_rows.get(head.band, ([], []))
            hb = head_box(head)
            chip = head.urgent_rect().translated(box(head).topLeft())
            groups.append(today_bins.make_group(head.band, hb, chip, [box(r) for r in urgent], [box(r) for r in rest], head.count))
        return area, groups

    def _regroup(self) -> None:
        """The groups again, as the list scrolled."""
        if self.bins is not None and self.bins.isVisible():
            self.bins.set_groups(*self._groups())

    def _close_groups(self) -> None:
        """The drag is over: the targets go, the empty heads hide, nothing is lit and the dragged row is itself again."""
        if self.bins is not None:
            self.bins.close_bins()
        self._light(None)
        for head in self.heads:
            head.set_drop(None, False, False, False)
            if not head.count:
                head.hide()
        if self._dimmed is not None:
            try:
                self._dimmed.setGraphicsEffect(None)
            except RuntimeError:  # the list was drawn again under it
                pass
            self._dimmed = None

    def _bin_under(self, event) -> tuple[str, bool] | None | bool:
        """Where a row's drag is over the groups: the target (a band, and whether its urgent half), None inside a group where
        a drop changes nothing, or False away from them and over the dragged task's own half, where the row drag reorders."""
        if self.bins is None or not self.bins.isVisible():
            return False
        self._regroup()
        found = self.bins.target(self.mapToGlobal(event.position().toPoint()))
        hot = found if isinstance(found, tuple) else None
        if hot != self.bins.hot:
            self.bins.set_hot(hot)
            self._light(hot)
        return found

    def _light(self, target: tuple[str, bool] | None) -> None:
        """Light the band a drop would go to (its head and rows, and the head's words), and take it off the one lit before."""
        was = getattr(self, "_lit_band", None)
        own = self.bins.own if self.bins is not None else None
        band = target[0] if target is not None else None
        for head in self.heads:
            if head.band == band and target is not None:
                head.set_drop(today_bins.drop_words(band, target[1], band == own), True, target[1], True)
            elif head.band == was and was != band:
                head.set_drop(None, False, False, self.bins is not None and self.bins.isVisible())
        for b in {was, band} - {None}:
            for half in self.band_rows.get(b, ([], [])):
                for r in half:
                    r.setProperty("lit", b == band)
                    r.style().unpolish(r)
                    r.style().polish(r)
        self._lit_band = band

    def bin_item(self, item_id: int, target: tuple[str, bool] | str) -> None:
        """A task dropped on a bin: its priority set by the browse tool's own (``bin_today``), said on the panel's line, and the
        list drawn again, with the keyboard still on the item. Drawn once (release 5.159, decision 730): the browse tool's
        word that Today changed doesn't draw it as well, and the browse tool's Today view keeps its own selection. ``target``
        is the bin's band and whether its urgent part (release 5.176, decision 822), or a band alone, which keeps the tick."""
        band, urgent = target if isinstance(target, tuple) else (target, None)
        with self._drawn_once():
            self.browse.bin_today(item_id, band, tell=self.tell_state, follow=False, urgent=urgent)
        self.refresh()
        at = next((i for i, r in enumerate(self.rows) if r.item_id == item_id), -1)
        if at >= 0:
            self._move_cursor(at)

    @contextmanager
    def _drawn_once(self) -> Iterator[None]:
        """While the panel's own drop is made: ``today_changed`` doesn't draw the panel, which draws itself once after."""
        self._own_drop = True
        try:
            yield
        finally:
            self._own_drop = False

    def run_drag(self, drag: QDrag) -> None:
        """Run a row's drag until it's dropped or let go. Tests replace it."""
        drag.exec(Qt.DropAction.MoveAction)

    def _row_drag(self, event) -> int | None:
        """The Today item a drag over the panel is moving, when it's one of the panel's own rows; None for a file, link or
        email (decision 648)."""
        return self._moving if self._moving is not None and event.mimeData().hasFormat(ROW_MIME) else None

    def _now_drag(self, event) -> str | None:
        """The task whose row under Now a drag over the panel is moving (release 5.219, decision 952); None for anything else."""
        return self._now_moving if self._now_moving is not None and event.mimeData().hasFormat(ROW_MIME) else None

    def row_target(self, at: QPoint) -> tuple[_Row, str] | None:
        """Where a dragged row would land, for a point on the screen: before or after the Today row under it, by its halves
        (the gap between two rows is the lower one's); None away from Today's rows."""
        viewport = self.scroll.viewport()
        if self.stack.currentIndex() != 0 or not viewport.rect().contains(viewport.mapFromGlobal(at)):
            return None
        spans = [(r, r.geometry()) for r in self.rows if r.isVisibleTo(self)]
        y = self.list_widget.mapFromGlobal(at).y()
        if not spans or y < spans[0][1].top() - 8 or y > spans[-1][1].bottom() + 8:
            return None
        row, box = next(((r, b) for r, b in spans if y <= b.bottom() + 1), spans[-1])
        return row, "before" if y < box.center().y() else "after"

    def _show_row_line(self, target: tuple[_Row, str] | None) -> None:
        """The line a dragged row will land on, in the gap before or after the row (decision 643); hidden with None."""
        if target is None:
            self.row_line.hide()
            return
        row, where = target
        box = QRect(row.mapTo(self.list_widget, QPoint(0, 0)), row.size())  # a row under Now is inside Now's box (5.219)
        self.row_line.setGeometry(box.left(), box.top() - 2 if where == "before" else box.bottom() + 1, box.width(), 2)
        self.row_line.show()
        self.row_line.raise_()

    def _row_drag_over(self, moving: int, event) -> tuple[_Row, str] | None:
        """A row's drag moved or dropped here: where it would land, with its line shown, or None (away, or where it is now)."""
        target = self.row_target(self.mapToGlobal(event.position().toPoint()))
        ids = [r.item_id for r in self.rows]
        half = next((_half(r) for r in self.rows if r.item_id == moving), ("", False))
        if target is not None and _half(target[0]) != half:
            target = None  # only within its band (release 5.154, decision 689) and half (5.176, 820): a bin changes either
        if target is not None and moving in ids:
            now, at = ids.index(moving), ids.index(target[0].item_id)
            if at == now or (target[1] == "after" and at == now - 1) or (target[1] == "before" and at == now + 1):
                target = None  # it would land where it is
        self._show_row_line(target)
        if target is None:
            event.ignore()
        else:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        return target

    def _show_add(self, on: bool) -> None:
        """"Add a task" in place of the box, or the box."""
        self.add_button.setVisible(on)
        self.box.setVisible(not on)
        self.kind_button.setVisible(not on)

    def open_box(self) -> None:
        """"Add a task" pressed, or N: the box, with the keyboard, as its hotkey's press gives it (release 5.189)."""
        self._show_add(False)
        self._remember_window()
        self._set_no_activate(False)
        self.activateWindow()
        self.box.setFocus()

    def _takes_keyboard(self, child: QWidget | None) -> bool:
        """A click that takes the keyboard: on a box, or on "Add a task", which becomes the box; or since release 5.230 on the
        detail's notes, to type in them."""
        return (isinstance(child, QLineEdit) or (child is not None and child is self.add_button)
                or (self.side is not None and self._detail is not None and self.side.takes_keyboard(child)))

    def add_from_box(self) -> None:
        text = self.box.text().strip()
        if not text:
            return
        with self._drawn_once():  # drawn once, below (release 5.306, decision 1488)
            added = self.browse.add_today_text(self._note_kind, text)
        if added:
            self.box.clear()
            self.refresh()

    def _switch_kind(self) -> None:
        self._note_kind = "note" if self._note_kind == "task" else "task"
        self.kind_button.setText(self._note_kind.capitalize())
        self.box.setPlaceholderText("A quick task" if self._note_kind == "task" else "A note on Today")

    # ================= the detail =================
    def detail_id(self) -> tuple | None:
        return self._detail

    def _detail_item(self) -> int | None:
        return self._detail[1] if self._detail else None

    def open_detail(self, item_id: int | None, task_id: str | None = None) -> None:
        """The detail: the panel widens to show the task's page. A note shows its text. Since release 5.200 (decision 888) a
        task with no Today item (``item_id`` None, from Overdue and Next 7 days) opens the same way, with Add to Today in place
        of Done and Remove; one that's on Today after all opens as its Today row does. Since release 5.235 (decision 1040) a
        task's is Enter's and its right-click menu's Details; only a note's row opens it on a click. Since release 5.230
        (the design workspace's ``docs/mods/views-standard-plan.md``, decision 1015) a task's is its task page, in the
        narrow form (``panel_detail``), with its notes to type in."""
        m = self._model()
        if item_id is None:
            if task_id not in m.tasks or m.tasks[task_id].discarded:
                return
            item_id = next((a.id for a in m.today_items() if a.subject == task_id), None)
            self._detail = ("task", item_id, task_id)
        else:
            item = next((a for a in m.today_items() if a.id == item_id), None)
            if item is None:
                return
            task = item.subject if item.subject in m.tasks else None
            self._detail = ("task" if task else "note", item_id, task)
        self._back = []
        self.stack.setCurrentIndex(1)
        self.hover.open_wide()
        self._update_state()  # the panel at its detail's width first, so the page is drawn for it
        self._show_detail()
        # Qt moves the keyboard onto a page a stack switches in, and onto the first box it finds when the panel is
        # activated with nowhere for it: the panel's keys stay the panel's (decision 1040) until a click in the notes.
        self._keys_home()

    def _show_detail(self, keep_scroll: bool = False) -> None:
        """The detail's bar and its page: a task's page (``panel_detail``), built the first time, or a note's words."""
        kind, item_id, task = self._detail
        on_today = item_id is not None
        for key, button in self.detail_buttons.items():
            button.setVisible(key in {"back", "edit"} or (key in {"done", "remove"} and on_today) or (key == "add" and not on_today)
                              or (key == "browse" and kind == "task") or (key == "make" and kind == "note"))
        if kind == "task":
            self.note_page.hide()
            if self.side is None:
                self.side = PanelDetail(self, self.detail_lay)
            self.side.show(task, keep_scroll)
        else:
            if self.side is not None:
                self.side.leave()
            note = next((a.note for a in self._model().today_items() if a.id == item_id), "")
            self.note_page.setHtml(f"<p>{esc(note)}</p>")
            self.note_page.show()

    def detail_text(self) -> str:
        """The detail's page in words: a task's page, or a note's words (what the tests read)."""
        if not self._detail:
            return ""
        if self._detail[0] == "task" and self.side is not None:
            return self.side.text()
        return self.note_page.toPlainText()

    def follow(self, task_id: str) -> None:
        """A task's link in the detail (release 5.230, decision 1015): that task's page here, with Done and Remove while it's
        on Today, else Add to Today; Back returns to the one before."""
        m = self._model()
        t = m.tasks.get(task_id)
        if not self._detail or t is None or t.discarded or self._detail[2] == task_id:
            return
        item = next((a.id for a in m.today_items() if a.subject == task_id), None)
        self._back.append(self._detail)
        self._detail = ("task", item, task_id)
        self._show_detail()

    def back(self) -> None:
        """Back (its button, or Esc): the detail before a task's link was followed in it; or, with none, the list."""
        before = self._pop_back()
        if before is None:
            self.close_detail()
            return
        self._detail = before
        self._show_detail()

    def _pop_back(self) -> tuple | None:
        """The newest detail on the Back stack that can still show, its item as Today has it now (a task's taken off Today
        since shows with Add to Today); None when there's none."""
        m = self._model()
        items = m.today_items()
        while self._back:
            kind, item_id, task = self._back.pop()
            if kind == "task" and task in m.tasks and not m.tasks[task].discarded:
                return kind, next((a.id for a in items if a.subject == task), None), task
            if kind == "note" and any(a.id == item_id for a in items):
                return kind, item_id, task
        return None

    def close_detail(self) -> None:
        """Back to the list: the detail's notes saved first, and the keyboard back to the panel's keys if the page had it."""
        self._keys_home()
        if self.side is not None:
            self.side.leave()
        self._detail, self._back = None, []
        self.stack.setCurrentIndex(0)
        self._update_state()

    def _keys_home(self) -> None:
        """The keyboard back on the panel, for its keys, if it was anywhere on the detail, or nowhere."""
        w, detail = self.focusWidget(), self.stack.widget(1)
        if w is None or w is detail or detail.isAncestorOf(w):
            self.setFocus()

    def page_has_keyboard(self) -> bool:
        """Whether the detail's page has the keyboard in the panel for typing (release 5.230): its notes, or a box on it.
        Its typing is its own then, and of the panel's keys only Esc acts."""
        return self._detail is not None and self.side is not None and self.side.has_keyboard()

    def card_side(self) -> str:
        """The side of the panel a task's card goes on: its inner side."""
        return "left" if self.place_.side == "right" else "right"

    def _edit_detail(self) -> None:
        if not self._detail:
            return
        kind, item_id, task = self._detail
        if kind == "task":
            self.browse.show_browse(None, task)
            self.browse.edit_task(task)
        else:
            self.browse.edit_today_note(item_id)
        self.refresh()

    def _add_detail(self) -> None:
        """Add to Today, on the detail of a task off Today (release 5.200, decision 888): the browse tool's own Add to Today,
        then the same detail as its new Today row's, with Done and Remove."""
        if not self._detail or self._detail[1] is not None or not self._detail[2]:
            return
        task = self._detail[2]
        with self._drawn_once():
            self.browse.add_to_today(task)
        item = next((a.id for a in self._model().today_items() if a.subject == task), None)
        self._detail = ("task", item, task)
        self.refresh()

    def _make_task(self) -> None:
        if self._detail and self._detail[1] is not None:
            self.browse.make_today_task(self._detail[1])
            self.close_detail()
            self.refresh()

    def _open_detail_in_browse(self) -> None:
        """The detail's Open (Open in the browse tool until release 5.230): the task as Settings' Open a task in says, its
        work window or its page, and the other with Shift (release 5.174, decision 815)."""
        if self._detail and self._detail[2]:
            from docrepo.ui import task_open

            task_open.open_task(self.browse, self._detail[2], other=task_open.shift_held())

    # ================= a task's preview on hover (release 5.200, decisions 886 and 887) =================
    def cards_on(self) -> bool:
        """Settings' "Show a card when the pointer rests on a task or a file" (release 5.218, decision 945), one switch for the
        panel and the browse window: off, the rows keep the tooltips they had before release 5.200 and show no card."""
        return bool(self.ctx.settings.task_cards)

    def can_preview(self) -> bool:
        """A row's preview shows while the panel is widened on its list, with nothing dragged over it: at rest the panel is
        about to widen, and a task's page or a drag has the room."""
        return (self.isVisible() and self.hover.wide and self._detail is None and not self._dragging and not self._row_dragging()
                and self.stack.currentIndex() == 0)

    def preview_rows(self) -> list[_EdgeFrame]:
        """The rows that preview a task: Today's tasks, Now's (release 5.219: each task on Now), and Overdue and Next 7 days,
        as shown."""
        rows = [*self.rows, *self.now_rows, *getattr(self, "extras", [])]
        return [w for w in rows if isinstance(w, _EdgeFrame) and w.preview_task and w.isVisibleTo(self)]

    def preview_row(self, row: _EdgeFrame) -> None:
        """The pointer came onto a row: its task's card is armed, to show beside the panel on its inner side, level with the
        row, after Windows' hover time."""
        if not row.preview_task or not self.can_preview():
            return
        self._previewed = row
        self.preview.show_for(lambda: self._beside(row), row.preview_task, "left" if self.place_.side == "right" else "right",
                              row.preview_note)

    def preview_off(self, row: _EdgeFrame) -> None:
        """The pointer left a row: its card goes."""
        if row is self._previewed:
            self._previewed = None
            self.preview.hide()

    def _beside(self, row: _EdgeFrame) -> QRect | None:
        """The row's line across the whole panel, on the screen, for the card to sit beside the panel: where the panel is
        going, should it still be widening. None once the row is gone or hidden."""
        if not row.isVisible():
            return None
        to = getattr(self, "_to", None) or self.geometry()
        return QRect(to.x(), to.y() + row.mapTo(self, QPoint(0, 0)).y(), to.width(), row.height())

    def _sync_preview(self) -> None:
        """After the panel widens, shrinks, shows a page or takes a drag: the card goes when it can't show, and a row the
        pointer already rests on is armed once it can (the pointer came onto it at rest). A card a task's link or tile on
        the detail's page armed (release 5.230) stays while the detail is open."""
        if not self.can_preview():
            self._previewed = None
            if not (self._detail is not None and self.side is not None and self.side.cards.source is not None):
                self.preview.hide()
        elif self.preview.task_id is None:
            row = next((w for w in self.preview_rows() if w.underMouse()), None)
            if row is not None:
                self.preview_row(row)

    # ================= hovering =================
    def _holding(self) -> bool:
        """What keeps it wide after the pointer leaves: the box has the cursor, a menu is open, a detail is showing, or its
        hotkey gave it the keyboard. A click on a row gives it the keyboard too (release 5.327), and doesn't: it narrows as
        it did when a click left the keyboard alone."""
        grip = getattr(self, "grip", None)
        return (self.box.hasFocus() or self._menu_open or self._detail is not None or (self._held_by_hotkey and self.isActiveWindow()) or self._dragging
                or self._row_dragging() or (grip is not None and grip.dragging() and self.hover.wide))

    def _hover_ms(self) -> int | None:
        return self.settings.inner_edge_hover_ms if self._on_inner_edge() else None

    def _on_inner_edge(self) -> bool:
        screens = QGuiApplication.screens()
        screen = self._screen()
        rect = _rect(screen.geometry())
        return panel_rules.is_inner_edge(self.place_.side, rect, [_rect(s.geometry()) for s in screens])

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        at = QCursor.pos()
        self.hover.pointer_in(self.clock(), (at.x(), at.y()))
        self._hover_timer.start()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.hover.pointer_out(self.clock())
        self._hover_timer.start()

    def _hover_tick(self) -> None:
        at = QCursor.pos()
        if self.hover.inside:
            self.hover.pointer_moved(self.clock(), (at.x(), at.y()))
        was = self.hover.wide
        self.hover.tick(self.clock(), self._holding(), self._hover_ms())
        if was != self.hover.wide:
            self._update_state()
        if not self.hover.waiting(self._holding()):
            self._hover_timer.stop()

    def _apply_wide(self) -> None:
        wide = self.hover.wide
        for row in self.rows:
            row.set_wide(wide)
        for row in self.now_rows:  # the rows under Now (release 5.177; each task on Now since release 5.219)
            row.set_wide(wide)
        for w in getattr(self, "extras", []):
            w.setVisible(wide)
        self.box_row.setVisible(wide and self._detail is None)
        self.close_button.setVisible(wide)
        self.bulk_button.setVisible(wide and any(r.task_id for r in (*self.rows, *self.now_rows)))
        self._mark_cursor()  # a row in Due or Done is selected only while it shows (release 5.327)

    def pin_wide(self, on: bool) -> None:
        """Docked with Stay wide while docked (release 5.241, decision 1072): wide and kept so, or let go, narrow at once.
        The full rows follow at once; the caller places the window (``Dock.set_wanted``, ``Dock.set_wide``, ``open_panel``)."""
        if self.hover.pinned != on:
            self.hover.pin(on)
            self._apply_wide()

    def target_width(self) -> int:
        """At rest, widened, or with a detail (a task's page) showing, at least as wide as it widens to (decision 694)."""
        s = self.settings
        return max(s.detail_width, self.wide_width()) if self._detail else self.wide_width() if self.hover.wide else self.rest_width()

    def _screen_width(self) -> int:
        """The whole screen's width, for the two-thirds cap on the width widened (release 5.241, decision 1072): not what's
        left of it beside the taskbar and app bars, since a strip docked wide would narrow its own cap, and change at every
        ``ABN_POSCHANGED``."""
        return self._screen().geometry().width()

    def wide_width(self) -> int:
        """The width it widens to: dragged and kept (release 5.154, decision 694), or else the wheels config's."""
        return panel_rules.wide_width(self._wide, self.settings.hover_width, self._screen_width())

    def rest_width(self) -> int:
        """The width at rest: dragged and kept (decision 406), or else the wheels config's; never past the width widened."""
        return panel_rules.rest_width(self._rest, self.settings.rest_width, self.wide_width())

    # ================= the widths at rest and widened (release 5.106, decision 406; release 5.154, decision 694) =================
    def on_grip(self, on: bool) -> None:
        """At rest the pointer on the grip counts as off the panel, so it doesn't widen while the edge is dragged; widened, it's
        on the panel, which stays wide."""
        at = QCursor.pos()
        if on and not self.hover.wide:
            self.hover.pointer_out(self.clock())
        elif self.rect().contains(self.mapFromGlobal(at)):
            self.hover.pointer_in(self.clock(), (at.x(), at.y()))
        self._hover_timer.start()

    def size_edge(self, start: int, dx: int) -> None:
        """The inner edge dragged: the width widened while it's widened, else the width at rest."""
        if self.hover.wide and self._detail is None:
            self.size_wide(start, dx)
        else:
            self.size_rest(start, dx)

    def keep_edge(self) -> None:
        if self.hover.wide and self._detail is None:
            self.keep_wide()
        else:
            self.keep_rest()

    def size_rest(self, start: int, dx: int) -> None:
        """The inner edge dragged ``dx`` pixels from where it was, at ``start`` wide: the panel follows at once."""
        self._rest = str(panel_rules.dragged_width(self.place_.side, start, dx, self.wide_width()))
        self.place_window(animate=False)

    def size_wide(self, start: int, dx: int) -> None:
        """The inner edge dragged while widened (decision 694): the width it widens to follows at once, from 80 px wider than
        the width at rest up to two thirds of the screen."""
        least, most = panel_rules.wide_limits(self.rest_width(), self._screen_width())
        self._wide = str(panel_rules.dragged_wide(self.place_.side, start, dx, least, most))
        self.place_window(animate=False)

    def keep_rest(self) -> None:
        self.ctx.keep_state(REST_WIDTH_KEY, self._rest or "")
        if self.dock.strip is not None:  # the strip follows the width at rest when the drag ends (release 5.178)
            self.dock.moved()
            self.place_window(animate=False)

    def keep_wide(self) -> None:
        self.ctx.keep_state(WIDE_WIDTH_KEY, self._wide or "")
        if self.dock.stays_wide():  # the strip is the width widened: it follows when the drag ends (release 5.241, 1072)
            self.dock.moved()
            self.place_window(animate=False)

    def reset_wide(self) -> None:
        """Back to the wheels config's width widened (``hover_width``); a strip docked to stay wide moves to it (release
        5.241, decision 1074)."""
        self._wide = None
        self.ctx.keep_state(WIDE_WIDTH_KEY, "")
        self.dock.moved()
        self.place_window()

    def reset_rest(self) -> None:
        """Back to the wheels config's width at rest; a docked strip moves to it (release 5.241, decision 1074: before it,
        the strip kept its old width until the next move)."""
        self._rest = None
        self.ctx.keep_state(REST_WIDTH_KEY, "")
        self.dock.moved()
        self.place_window()

    def _place_grip(self) -> None:
        """The grip on the inner edge, below the top line: at rest, and since release 5.154 widened too (decision 694), not
        while a task's page shows or something is dragged over the panel."""
        grip = getattr(self, "grip", None)
        if grip is None:
            return
        top = self.top.height()
        x = 0 if self.place_.side == "right" else self.width() - GRIP_WIDTH
        grip.setGeometry(x, top, GRIP_WIDTH, max(0, self.height() - top))
        shown = self._detail is None and not self._dragging and not self._row_dragging()
        grip.setToolTip("Drag to set its width. Right-click the top line to reset it" if self.hover.pinned  # release 5.241
                        else "Drag to set the width it widens to. Right-click the top line to reset it" if self.hover.wide
                        else "Drag to set its width at rest. Right-click the top line to reset it")
        grip.setVisible(shown or grip.dragging())
        grip.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._place_grip()
        self._say_count()
        cover = getattr(self, "drop_cover", None)
        if cover is not None and cover.isVisible():
            cover.setGeometry(self.rect())

    # ================= drops on a task (release 5.106, decisions 407 and 408) =================
    def drop_targets(self) -> list[_EdgeFrame]:
        """The rows a drop can go to: Today's tasks, and the tasks under Reminders and Overdue and Next 7 days, as shown; the
        meeting line's task, once it's linked to one (release 5.127); and the current task's row under Now, on Today or
        off it (release 5.197, decision 873), which stays out of ``rows`` and ``extras``: it isn't a keyboard row. Since release
        5.219 each task's row under Now (decision 951). Not Done today's, a row since release 5.228: it's done."""
        rows = [*self.rows, *self.now_rows, *getattr(self, "extras", []), getattr(self, "meeting_line", None)]
        return [w for w in rows if isinstance(w, _EdgeFrame) and not isinstance(w, _DoneRow) and w.task_id and w.isVisibleTo(self)]

    def target_at(self, at: QPoint) -> _EdgeFrame | None:
        """The task row under ``at``, a point on the screen, in the list as it shows. Now's heading is its first task's
        (release 5.219, decision 953, amending 5.197's drops)."""
        if self.stack.currentIndex() != 0:
            return None
        viewport = self.scroll.viewport()
        if not viewport.rect().contains(viewport.mapFromGlobal(at)):
            return None
        head = self.now_head
        if head is not None and self.now_row is not None and head.isVisibleTo(self) and head.rect().contains(head.mapFromGlobal(at)):
            return self.now_row
        return next((w for w in self.drop_targets() if w.rect().contains(w.mapFromGlobal(at))), None)

    def _mark_drop(self, target: _EdgeFrame | None) -> None:
        old, self._drop_at = self._drop_at, target
        if old is target:
            return
        for w, on in ((old, False), (target, True)):
            if w is not None:
                w.setProperty("drop", on)
                w.style().unpolish(w)
                w.style().polish(w)

    def drag_in(self) -> None:
        """A drag came over the panel: it widens and shows its list, so the tasks can be read, until the drag is over."""
        self._dragging = True
        self.preview.hide()  # release 5.200, decision 886
        if self._detail:
            self._detail = None
            self.stack.setCurrentIndex(0)
        self.hover.open_wide()
        self._apply_wide()
        self.place_window(animate=False)

    def drag_over(self) -> None:
        """The drag left, or dropped: the panel goes back to hovering's rules."""
        if not self._dragging:
            return
        self._dragging = False
        self._mark_drop(None)
        at = QCursor.pos()
        if self.rect().contains(self.mapFromGlobal(at)):
            self.hover.pointer_in(self.clock(), (at.x(), at.y()))
        else:
            self.hover.pointer_out(self.clock())
        self._update_state()
        self._hover_timer.start()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._row_drag(event) is not None or self._now_drag(event) is not None:  # one of its own rows, being moved (648)
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        kind = note_drag("enter", event.mimeData(), links=True)
        if not kind:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.drag_in()
        if kind in ("outlook", "virtual") and self.drop_cover.available:
            self.drop_cover.cover(email=kind == "outlook")

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        now_task = self._now_drag(event)
        if now_task is not None:  # a row under Now (release 5.219, decision 952)
            self._now_drag_over(now_task, event)
            return
        moving = self._row_drag(event)
        if moving is not None and self._join_over(moving, event) is not False:  # over Now: it joins Now there (952)
            return
        if moving is not None:
            on_bin = self._bin_under(event)
            if on_bin is not False:  # over the bins: no line, and a drop only on a bin (release 5.154)
                self._show_row_line(None)
                if on_bin is None:
                    event.ignore()
                else:
                    event.setDropAction(Qt.DropAction.MoveAction)
                    event.accept()
                return
            self._row_drag_over(moving, event)
            return
        target = self.target_at(self.mapToGlobal(event.position().toPoint())) if read_drop(event.mimeData(), links=True)[0] else None
        self._mark_drop(target)
        if target is not None:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - the cover taking the drag over isn't the drag leaving
        self._show_row_line(None)
        if not self.drop_cover.isVisible():
            self.drag_over()

    def dropEvent(self, event) -> None:  # noqa: N802
        now_task = self._now_drag(event)
        if now_task is not None:  # a row under Now (release 5.219, decision 952): made once the drag is over
            found = self._now_drag_over(now_task, event)
            self._show_row_line(None)
            self._now_dropped = found
            return
        moving = self._row_drag(event)
        if moving is not None and (slot := self._join_over(moving, event)) is not False:  # onto Now: it joins Now (952)
            self._show_row_line(None)
            self._joined = (moving, slot) if slot is not None else None
            return
        if moving is not None and (on_bin := self._bin_under(event)) is not False:  # a drop on a bin (release 5.154, decision 691)
            self._show_row_line(None)
            if on_bin is None:
                event.ignore()
            else:
                self._binned = (moving, on_bin)
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
            return
        if moving is not None:  # a row moved: kept until the drag is over, when it's made (``start_row_drag``)
            target = self._row_drag_over(moving, event)
            self._show_row_line(None)
            if target is not None:
                self._moved = (moving, target[0].item_id, target[1])
            return
        note_drag("drop", event.mimeData(), links=True)
        kind, paths = read_drop(event.mimeData(), links=True)
        target = self.target_at(self.mapToGlobal(event.position().toPoint())) if kind else None
        self.drag_over()
        if target is None or not target.task_id:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        task_id = target.task_id
        QTimer.singleShot(0, lambda: self.drop_on(task_id, kind, paths))  # after the drop, so the program dragging is let go

    def cover_allows(self) -> bool:
        """The cover's question while an email or a file is dragged over it: is the pointer on a task? Kept, for the drop."""
        target = self.target_at(QCursor.pos())
        if target is not self._cover_target:
            self._cover_target = target
            self.drop_cover.update()
        return target is not None

    def cover_dropped(self, found: DropRead) -> None:
        """What the cover took, after the drop, for the task it was dropped on."""
        target, self._cover_target = self._cover_target, None
        if target is not None and target.task_id and (found.items or found.problems):
            self.drop_on(target.task_id, found=found)

    def drop_on(self, task_id: str, kind: str = "", paths: list[str] | None = None, found: DropRead | None = None) -> None:
        """Decision 407: the capture window, opened as an Update on the task, with what was dropped in it, as if it had
        been dropped there. A capture window holding words stays as it is, and another opens for the drop, up to four
        (release 5.253, ``BrowseWindow.drop_on_task``), as any open for a task does."""
        self.browse.drop_on_task(task_id, kind, paths, found)

    def _update_state(self) -> None:
        self._apply_wide()
        self.place_window()
        self._place_grip()  # at once: a task's page or a drag hides it, widening shows it (release 5.154)
        self._sync_preview()  # the card goes as it shrinks or shows a page (release 5.200, decision 886)

    # ================= placing =================
    def _read_place(self) -> Place:
        try:
            return Place.from_json(json.loads(db.get_state(self.ctx.conn, PLACE_KEY) or "null"))
        except ValueError:
            return Place()

    def _save_place(self) -> None:
        self.ctx.keep_state(PLACE_KEY, json.dumps(self.place_.to_json()))

    def _screen(self):
        screens = QGuiApplication.screens()
        i = panel_rules.find_monitor(self.place_.monitor, self._monitors())
        return screens[i] if i is not None else QGuiApplication.primaryScreen()

    def _wanted_height(self, area: QRect) -> int:
        """Height follows the list, up to most of the monitor; a detail takes all of that."""
        most = int(area.height() * MAX_HEIGHT_SHARE)
        if self._detail:
            return most
        self.list_lay.invalidate()  # rows just hidden or shown count at once
        wanted =self.top.sizeHint().height() + self.list_lay.sizeHint().height() + 12
        for w in (self.note_row, self.box_row):
            if not w.isHidden():
                wanted += w.sizeHint().height()
        return max(120, min(most, wanted))

    def place_window(self, animate: bool = True) -> None:
        """On its side of its monitor, at its height, growing away from the edge. Docked (release 5.178, decision 834), it
        fills its strip's height, from the strip's outer edge, widening over the other windows."""
        screen = self._screen()
        area = screen.availableGeometry()
        width = self.target_width()
        strip = self.dock.rect()
        if strip is not None:
            self._to = QRect(panel_rules.edge_x(self.place_.side, _rect(strip), width), strip.y(), width, strip.height())
        else:
            height = self._wanted_height(area)
            top = min(self.place_.top, max(0, area.height() - height))
            self._to = QRect(panel_rules.edge_x(self.place_.side, _rect(area), width), area.y() + top, width, height)
        if not animate or not self.isVisible() or self.width() == width or self.wheels.config.timing.animation_ms <= 0 or not animations_on():
            self._grow.stop()
            self.setGeometry(self._to)
            self._place_grip()
            return
        self._grow.stop()
        self._grow.setDuration(min(100, self.wheels.config.timing.animation_ms))
        self._grow.setStartValue(self.width())
        self._grow.setEndValue(width)
        self._grow.start()

    def _grown(self, width: int) -> None:
        to = self._to
        x = to.x() if self.place_.side == "left" else to.x() + to.width() - int(width)
        self.setGeometry(x, to.y(), int(width), to.height())

    # ================= moving =================
    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.top:
            t = event.type()
            if t == event.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                self._press_at = event.globalPosition().toPoint()
                return True
            if t == event.Type.MouseMove and self._drag_from is not None:
                self.move(event.globalPosition().toPoint() - self._drag_from)
                return True
            if t == event.Type.MouseButtonRelease and self._drag_from is not None:
                moved = (event.globalPosition().toPoint() - self._press_at).manhattanLength() > 4
                self._drag_from = None
                if moved:
                    self.dropped(self.frameGeometry().center())
                else:  # a click on the top line widens it, for those with hover turned off; with hover off, a second
                    # click narrows it, as the pointer no longer does (release 5.241, decision 1073). With hover on it
                    # only widens, and docked to stay wide it stays wide (``Hover.contract`` does nothing then).
                    if not self.hover.enabled and self.hover.wide:
                        self.hover.contract()
                    else:
                        self.hover.open_wide()
                    self._hover_timer.start()
                    self._update_state()
                return True
        elif watched is self.box and event.type() == event.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.keyPressEvent(event)
            return True
        elif watched is self.box and event.type() == event.Type.FocusOut and not self.box.text():
            QTimer.singleShot(0, lambda: self._show_add(not self.box.hasFocus() and not self.box.text()))
        return super().eventFilter(watched, event)

    def dropped(self, centre: QPoint) -> None:
        """Released after a drag: it snaps to the nearer side edge of the monitor it's over, and remembers."""
        screen = QGuiApplication.screenAt(centre) or self._screen()
        area = screen.availableGeometry()
        side = panel_rules.snap_side(centre.x(), _rect(screen.geometry()))
        top = max(0, self.frameGeometry().y() - area.y())
        self.place_ = Place(side, top, Monitor(screen.name(), screen.serialNumber(), screen.size().width(), screen.size().height()))
        self._save_place()
        self.dock.moved()  # docked, the strip moves with it (release 5.178)
        self.place_window()

    def _top_menu(self, at: QPoint) -> None:
        menu = self.top_menu()
        self._menu_open = True
        menu.exec(self.top.mapToGlobal(at))
        self._menu_open = False
        self._hover_timer.start()

    def top_menu(self) -> QMenu:
        """The top line's menu (release 5.178: built here, shown by ``_top_menu``)."""
        menu = QMenu(self)
        menu.addAction("Move to next screen", self.move_to_next_screen)
        reset = menu.addAction("Reset the width at rest", self.reset_rest)
        reset.setEnabled(bool(self._rest))
        reset_wide = menu.addAction("Reset the width widened", self.reset_wide)  # release 5.154, decision 694
        reset_wide.setEnabled(bool(self._wide))
        # Dock at this edge (release 5.178, decision 833): ticked, the panel keeps its strip of the screen; greyed where
        # Windows can't be asked (not Windows, or offscreen).
        dock = menu.addAction(today_dock.LINE)
        dock.setCheckable(True)
        dock.setChecked(self.dock.wanted())
        dock.setEnabled(self.dock.can())
        dock.toggled.connect(self.dock.set_wanted)
        dock.setToolTip(today_dock.DOCK_TIP)
        self._dock_action = dock
        # Stay wide while docked (release 5.241, decision 1071): its tick kept even while it's greyed, which it is until
        # the panel is docked or can be.
        wide = menu.addAction(today_dock.WIDE_LINE)
        wide.setCheckable(True)
        wide.setChecked(self.dock.wide_wanted())
        wide.setEnabled(self.dock.can() and self.dock.wanted())
        wide.toggled.connect(self.dock.set_wide)
        wide.setToolTip(today_dock.WIDE_TIP)
        self._wide_action = wide
        menu.addAction("Hide", lambda: self.action("close"))
        menu.setToolTipsVisible(True)
        clear = menu.addAction("Clear finished", self.clear_finished)  # release 5.235, decision 1039
        clear.setToolTip(CLEAR_TIP)
        menu.addAction(today_bulk.NAME, self.bulk_edit).setToolTip(today_bulk.TIP)  # release 5.339, decision 1696
        menu.addSeparator()
        menu.addAction("Open wheels config", self.wheels.open_config)
        return menu

    def clear_finished(self) -> None:
        """Clear finished, on the top line's menu (release 5.235, the design workspace's ``docs/mods/fixes-2026-12-03-plan.md``,
        decision 1039): the browse tool's own (``TodayList.clear_finished``): closed tasks off Today, and today's done ones
        out of sight until tomorrow, in Done today here and in the Today view. What went is said under the list
        ("Cleared: 2 done, 1 closed." or "Nothing to clear.")."""
        with self._drawn_once():  # drawn once, below (release 5.306, decision 1488)
            self.browse.clear_finished(tell=self.tell_state)
        self.refresh()
        self._update_state()

    def bulk_edit(self, late: bool = False) -> None:
        """Bulk today edit… (release 5.339, decision 1696), on the top line's button and menu, and the line about the first
        day's overdue tasks (``late``: at the first of them): the browse tool's own window, what it did said under the list
        with Undo. The panel stays open while it is."""
        self._menu_open = True
        try:
            with self._drawn_once():
                today_bulk.run(self.browse, tell=self.tell_state, late=late)
        finally:
            self._menu_open = False
        self.refresh()
        self._update_state()
        self._hover_timer.start()

    def hide_first_due(self) -> None:
        self.browse.hide_first_due()
        self.refresh()

    def move_to_next_screen(self) -> None:
        screens = QGuiApplication.screens()
        now = screens.index(self._screen()) if self._screen() in screens else 0
        screen = screens[panel_rules.next_monitor(now, len(screens))]
        self.place_ = Place(self.place_.side, self.place_.top, Monitor(screen.name(), screen.serialNumber(), screen.size().width(), screen.size().height()))
        self._save_place()
        self.dock.moved()  # docked, the strip moves to that screen (release 5.178)
        self.place_window()

    # ================= the keyboard =================
    @property
    def cursor(self) -> int:
        """The selected row's place among Today's own rows (``rows``), or -1: none of them is selected."""
        row = self.picked_row()
        return next((i for i, r in enumerate(self.rows) if r is row), -1)

    @cursor.setter
    def cursor(self, at: int) -> None:
        self.picked = panel_select.picked_of(self.rows[at]) if 0 <= at < len(self.rows) else None

    def _move_cursor(self, row: int) -> None:
        """One of Today's own rows (``rows``) selected, by its place."""
        if self.rows:
            self.cursor = max(0, min(len(self.rows) - 1, row))
            self._mark_cursor()
            self.show_picked()

    def picked_row(self) -> _EdgeFrame | None:
        """The row selected, which the keys act on (release 5.327, decision 1612)."""
        return panel_select.row_of(self, self.picked)

    def select(self, row: _EdgeFrame) -> None:
        """A click on a task's row (decision 1612): selected, with the keyboard on the panel's keys. Nothing is drawn again
        or scrolled, so the same press can still begin a drag or a double-click."""
        self.picked = panel_select.picked_of(row)
        self._mark_cursor()
        self.setFocus()

    def _step(self, by: int) -> None:
        """Up or Down: the next row selected, the first with none."""
        rows = panel_select.rows(self)
        if rows:
            row = self.picked_row()
            at = next((i for i, r in enumerate(rows) if r is row), -1)
            self.picked = panel_select.picked_of(rows[max(0, min(len(rows) - 1, at + by))])
            self._mark_cursor()
            self.show_picked()

    def show_picked(self) -> None:
        """The list scrolled to the row selected."""
        row = self.picked_row()
        if row is not None:
            self.scroll.ensureWidgetVisible(row)

    def _mark_cursor(self) -> None:
        picked = self.picked_row()
        for r in (*self.now_rows, *self.rows, *(w for w in self.extras if getattr(w, "part", ""))):
            on = r is picked
            if bool(r.property("current")) != on:
                r.setProperty("current", on)
                r.style().unpolish(r)
                r.style().polish(r)
                r.update()
            if isinstance(r, _Row):
                r.set_wide(self.hover.wide)  # the current row's links show while it's widened (decision 772)

    def discuss(self, task_id: str | None) -> None:
        """M on the keyboard's row (release 5.241, decision 1069): the tile menu's Discussion or meeting… on its task, its
        meeting's notes, or a new discussion under it named by today's date. Nothing on a note's row."""
        if task_id:
            tile_ui.open_discussion(self.browse, task_id)

    def agent_action(self, task_id: str | None) -> None:
        """G on the keyboard's row (release 5.318, decision 1550): the tile menu's Agent action… on its task. Nothing on a
        note's row."""
        if task_id:
            from docrepo.ui import agent_action

            agent_action.for_task(self.browse, task_id, parent=self)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Up and Down move, Esc goes back; the rest act on the row selected (``panel_select.act``)
        key = event.key()
        if self.page_has_keyboard():
            # Typing on the detail's page is its own (release 5.230, decision 1015): a key its notes didn't take never acts
            # on Today's rows. Esc saves what's typed and gives the keyboard back to the panel's keys, the page staying;
            # the next Esc goes back.
            if key == Qt.Key.Key_Escape:
                self.side.pane.notes.save_now()
                self.setFocus()
            event.accept()
            return
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if key == Qt.Key.Key_Escape:
            if self._detail:
                self.back()
            else:
                self.box.clearFocus()
                self.hover.contract()
                self._update_state()
                self._give_back()
        elif self.focusWidget() is self.box and self.box.isVisibleTo(self):
            pass  # the Add a task box's keys are its own: one it didn't use never acts on the row selected (release 5.327)
        elif self._detail is not None and key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            pass  # the list is behind the detail
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and mods != Qt.KeyboardModifier.AltModifier:
            self._step(1 if key == Qt.Key.Key_Down else -1)
        elif self._act(key, mods):
            pass
        elif key == Qt.Key.Key_N and not mods and self.add_button.isVisible():
            self.open_box()  # "Add a task" from the keyboard, with no task selected (release 5.189; 5.327, decision 1613)
        elif key == Qt.Key.Key_F5:  # the calendar read again (release 5.127, decision 493)
            today_meetings.read_again(self.ctx)
            self.refresh()
        else:
            super().keyPressEvent(event)

    def _act(self, key: int, mods: Qt.KeyboardModifier) -> bool:
        """A key on the row selected, or, while a detail is open, on what it shows: a link followed there, or Details on
        another row, can make that another task than the row's. False when it isn't one of its keys."""
        row = self.picked_row()
        if self._detail is not None:
            _kind, item_id, task = self._detail
            if key in (Qt.Key.Key_Space, Qt.Key.Key_Delete) and not mods:
                (self.done if key == Qt.Key.Key_Space else self.remove)(item_id)
                return True
            if key == Qt.Key.Key_D and not mods and item_id is None and not panel_select.gone(self, task):
                self._add_detail()  # Add to Today, as its button: the detail is its Today row's then
                return True
            return bool(task) and panel_select.letter(self, task, key, mods)
        return row is not None and panel_select.act(self, row, key, mods)

    def changeEvent(self, event) -> None:  # noqa: N802 - losing the keyboard lets it contract again
        super().changeEvent(event)
        if event.type() == event.Type.ActivationChange and (row := self.picked_row()) is not None:
            row.update()  # its line says whether the keys act on it (release 5.327)
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow():
            self._set_no_activate(True)
            if not (self._menu_open or QApplication.activePopupWidget() or QApplication.activeModalWidget()):
                # The owner is in another window now, which nothing here may cover (release 5.327): Esc after one of the
                # panel's own menus or dialogs still gives the keyboard back to where it came from.
                self._came_from, self._held_by_hotkey = 0, False
            if not self.underMouse():
                self.hover.pointer_out(self.clock())
            self._hover_timer.start()

    # ================= Windows =================
    def nativeEvent(self, event_type, message):  # noqa: N802 - Qt's name
        """A click in the box, or since release 5.327 (decision 1612) a left click on a task's row, takes the keyboard, and Esc
        gives it back. A click on anything else leaves it where it is."""
        if os.name == "nt":
            try:
                msg = wintypes.MSG.from_address(int(message))
            except (TypeError, ValueError):
                return False, 0
            if msg.message == appbar.CALLBACK_MESSAGE and msg.wParam == appbar.ABN_POSCHANGED and self.dock.strip is not None:
                self.dock.moved()  # Windows' word that things moved: its place asked for again (release 5.178, decision 834)
                self.place_window(animate=False)
                return True, 0
            if msg.message == WM_MOUSEACTIVATE:
                at = QCursor.pos()
                child = self.childAt(self.mapFromGlobal(at))
                left = ((msg.lParam or 0) >> 16) & 0xFFFF == WM_LBUTTONDOWN
                if not (self._takes_keyboard(child) or (left and panel_select.takes_click(self, child, at))):
                    return True, MA_NOACTIVATE
                self._remember_window()
                self._set_no_activate(False)
                return True, MA_ACTIVATE
        return False, 0

    def _apply_capture_rule(self) -> None:
        """Decision 223's setting, off until the owner has checked with IT: it also hides the panel from screenshots and
        compliance recordings."""
        if os.name == "nt":
            ctypes.windll.user32.SetWindowDisplayAffinity(wintypes.HWND(int(self.winId())), WDA_EXCLUDEFROMCAPTURE if self.settings.exclude_from_capture else WDA_NONE)

    def _check_full_screen(self) -> None:
        """Windows sends no notice, so while it's showing: a full-screen app or slide show on its monitor hides it, until
        that ends. On that monitor only."""
        if not self.settings.hide_on_full_screen or not self.user_open:
            return
        covered = self.covered_now()
        if covered and self.isVisible():
            self._hidden_for_full_screen = True
            self.preview.hide()
            self.hide()
        elif not covered and self._hidden_for_full_screen:
            self._hidden_for_full_screen = False
            self.show()

    def covered_now(self) -> bool:
        monitor = _native_rect(self._screen())
        return any(panel_rules.covers(r, monitor) for r in _full_screen_candidates(int(self.winId())))

    def _new_day(self) -> None:
        if self._built_for != self._today():
            self.refresh()
        else:
            self._tick_meeting()


def _rect(r: QRect) -> Rect:
    return Rect(r.x(), r.y(), r.width(), r.height())


def _native_rect(screen) -> Rect:
    """A monitor in Windows' pixels: Qt keeps its top left, and scales its size."""
    g, ratio = screen.geometry(), screen.devicePixelRatio()
    return Rect(g.x(), g.y(), round(g.width() * ratio), round(g.height() * ratio))


def _full_screen_candidates(own: int) -> list[Rect]:
    """The window in front, and a slide show's window if there is one, with what Windows says their places are."""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    out = []
    user32.FindWindowW.restype = wintypes.HWND
    for hwnd in (selection.foreground(), int(user32.FindWindowW(SLIDE_SHOW_CLASS, None) or 0)):
        if not hwnd or hwnd == own or selection._class_name(hwnd) in selection.NOT_A_WINDOW or not user32.IsWindowVisible(wintypes.HWND(hwnd)):
            continue
        if user32.IsZoomed(wintypes.HWND(hwnd)):  # maximized, with the taskbar hidden, it fills the monitor but isn't full screen
            continue
        r = wintypes.RECT()
        if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
            out.append(Rect(r.left, r.top, r.right - r.left, r.bottom - r.top))
    return out
