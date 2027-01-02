"""The visual overhaul's design tokens (``docs/ui-design`` in the parent workspace: the playbook and decisions 1 to 18).

One place holds every colour, size and spacing the new look uses. They generate the QPalette, the style sheet and the
pages' HTML styles, so no widget code needs a colour of its own. The colours answer from the active theme (release 5.180,
the redesign's decision 841): ``use("dark")`` before the look is set up (``style.apply_look``) and everything drawn after it
is dark. Light is the one offered; dark's values are filled in, for release 5.194 to settle (decision 14).
"""
from __future__ import annotations

from string import Template

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPalette

# ---- colour (decisions 8, 9, 11 to 13; contrast checked against WCAG 2.2 AA): the values are in ``libra.colours``, which
# pages made without Qt read too; ``use`` sets the active theme (release 5.180, decision 841), and every colour below and in
# the windows is read from it when it's drawn ----
from libra.colours import DARK, LIGHT, THEMES, C, LiveList, LiveMap, active, colour, theme, use  # noqa: F401 - re-exported: libra.ui reads them here


def on_windows(name: str) -> str:
    """A colour as Windows' title bar and taskbar have it (release 5.323, decision 1597): the light theme's in both themes,
    since what it's drawn on is Windows' and not the theme's. For a window's icon only."""
    return LIGHT[name]

GROUP_KEYS = ("g1", "g2", "g3", "g4")
#: A conversation's branches (release 5.277, lane C, the file navigation plan's decision 1329), in turn: ``branch_colour``.
BRANCH_KEYS = ("branch1", "branch2", "branch3", "branch4")

# ---- type (decisions 1 and 2): Windows 11's ramp, in points for Qt (1 pt is 1.333 px at 100%) ----
#: The type scale (release 5.181, the redesign's decision 849), still Segoe UI Variable: one large title a screen, smaller and
#: greyer facts. ``SUBTITLE`` and ``TITLE`` are Windows' ramp, kept for the dialogs' subtitles.
PAGE_TITLE = 19.0       # a page's title: the pages' h2 and the workspace's, semibold, in the Display cut where a widget draws it
VIEW_TITLE = 11.5       # a view's title over its list (paneTitle), semibold
SECTION = 10.0          # a section's head on a page, semibold
BODY = 10.5             # body text and rows
NOTES = 11.0            # the notes' words
#: The notes' words (release 5.282, the design workspace's notes-tasks-plan.md, release L, decision 1311): Georgia, a serif
#: made for reading on a screen, in every editor of the notes (``notes_font``); Cambria, then the default serif, if it's
#: missing. The window's own words, and what's painted over the text, stay Segoe UI.
NOTES_FAMILY = "Georgia"
NOTES_FALLBACKS = ("Cambria",)
#: A line of the notes' text is at least this many times the type's pixel size (decision 1312): 22 px at 11 pt and 100%.
NOTES_LINE_EM = 1.45
#: The room under each paragraph and list item of the notes, in px (decision 1312).
NOTES_GAP = 6
#: ``NOTES_LINE_EM`` in px at ``NOTES`` (11 pt is 15 px), for the pages' CSS: Qt's px are logical, so it holds at any scale.
NOTES_LINE_PX = round(round(NOTES * 4 / 3) * NOTES_LINE_EM)
CAPTION = 9.5           # facts and secondary lines, in the third grey
LABEL = 9.0             # a field's name, a group's label (semibold), a column's head
SUBTITLE, TITLE = 15.0, 21.0
#: Text sizes off the scale, each a name of its own (release 5.180).
TOPIC = 12              # All notes' topic bands, and their loose notes' heading (release 5.157, By topic)
INITIALS = 12           # a person's initials in the quick summary's face
ZONE_TITLE, ZONE_LINE = 16, 10        # Save or link's two zones: the title, and the line under it
ZONE_TITLE_S, ZONE_LINE_S = 11, 8     # the same, compact
SMALLEST = 7.0          # the least the Timeline's small words shrink to
MARK_PX, SMALLEST_PX = 10, 7          # words sized in pixels: an avatar's initials and the timing chart's ruler; the least a mark's
#: The classes Windows' theme gives their own font, so the application's font doesn't reach them (release 5.57).
BODY_FONT_CLASSES = ("QAbstractItemView", "QMenu", "QMenuBar", "QMessageBox", "QDockWidgetTitle")

# ---- sizes and spacing (decision 3): a 4 px grid, and WinUI's standard heights ----
SPACE = {"xs": 2, "s": 4, "m": 8, "l": 12, "xl": 16, "xxl": 24, "xxxl": 32}
CONTROL = 32      # buttons, and the type strip
FIELD = 34        # a field: one line of text, a combo box, a spin box, a date (release 5.181, decision 848)
ICON_BUTTON = 28  # toolbar icon buttons, with a 16 px icon
TREE_ROW = 30  # one row height for every one-line list since release 5.183 (lane B, decision 850)
LIST_ROW = 30
#: The air between a section's head's ground and the rows next to it (release 5.225, the design workspace's
#: docs/mods/views-standard-plan.md, decision 1003), so Now's heading never touches the current task's row, nor a band's head
#: the selected row. Off the 2 px grid SIZE keeps, as the decision has it.
HEAD_AIR = 3
#: The corner scale (release 5.181, the redesign's decision 845): four sizes for the nine before it, each rounder since
#: release 5.346 (decision 1798: 6, 8, 10 and 12 until then).
RADIUS_S = 8      # rows, chips and small controls: a row's tint, a chip, a tag, a subtask's row on a Priorities card
RADIUS = 10       # buttons and fields
RADIUS_L = 14     # cards and panels: the status card, a Priorities column, a settings card, a file's row, a Today bin
RADIUS_XL = 16    # what floats: a popover, the task picker, a drop's overlay (Windows rounds the floating windows themselves)
RADIUS_BOX = 5    # a tick box's corners and a key cap's, as the mock's Foundations board draws them
RADIUS_CHECK = 4  # a checklist line's box in the notes' text, 14 px (release 5.282, decision 1313: board E)
RADIUS_SELECTION_BAR = 9  # the bar over the words selected (release 5.282, decision 1314: board E)
#: The small marks' corners (release 5.180), each the half of a thin bar's width or a mark's own.
RADIUS_HAIR = 1     # a 2 px line's ends (the timing chart's), the Priorities board's drop line
RADIUS_TICK = 0.75  # a depth tick's ends, 1.5 px wide (the task tile)
RADIUS_EDGE = 1.5   # a 3 px edge bar's round ends: a selected row's, a priority's
RADIUS_BAR = 2      # thin bars and small marks: a progress bar, a swatch, a priority's box, the Timeline's thin bars
#: Sizes for new code, beside SPACE (release 5.102): row heights, icon sizes and control heights, as the code already uses
#: them. New code names these rather than writing a number; the literals already in ``ui/`` stay as they are.
SIZE = {
    # rows
    "row_tree": TREE_ROW,         # the task tree, and the lists drawn like it
    "row_head": 30,               # a group's heading in a painted list (the Task view's)
    "row_list": LIST_ROW,         # a one-line list row, such as an agenda's or a compact result
    "row_two_line": 48,           # a row of two lines: a title, then a line of facts
    # icons
    "icon_xs": 10,                # a mark inside a small control
    "icon_s": 14,                 # a chevron, a pin or a menu's mark
    "icon": 16,                   # a toolbar's, a button's or a row's icon
    "icon_l": 20,                 # an item's type in a two-line row
    # controls
    "control_s": 24,              # a small square button on a row or a card
    "icon_button": ICON_BUTTON,   # a toolbar's icon button, holding a 16 px icon
    "control": CONTROL,           # inputs and buttons
    # lane D, release 5.189: the Today panel's row, a band's head, and an empty band's slim target
    "row_today": 30,
    "today_head": 26,
    "today_head_empty": 30,
    # lane D, release 5.200: a task's preview on hover, its width and how far it stands off the row it's beside
    "preview_width": 280,
    "preview_gap": 6,
    # lane D, release 5.268: the capture window's top line (the design workspace's notes-tasks-plan.md, release E, decisions
    # 1300 to 1304): a switch's padding (the work window's pages', since release 5.337), the item box's height, a crumb's, and its list's width
    "switch_pad": 2,
    "task_box": 36,
    "crumb": 24,
    "crumb_max": 240,
    "task_box_list": 430,
    # lane C, release 5.275: the work window's pages (the design workspace's file-navigation-plan.md, release B, decisions
    # 1317 to 1325): a page's tab, a page's filter box, and At hand's width
    "page_tab": 28,
    "filter_box": 240,
    "at_hand": 270,
    # lane C, release 5.277: the Emails page (the file navigation plan's release C, decisions 1328 to 1330): the list's
    # width to start, a tree row's height, a level's step in, the rail's column, a dot and the rail's width
    "email_list": 410,
    "email_tree_row": 36,
    "email_level": 20,
    "email_rail": 18,
    "email_dot": 10,
    "email_rail_width": 2,
    # lane D, release 5.294: the progress report's window (the design workspace's reports-handover-plan.md, decision 1444):
    # its width and height to start, and the least it narrows to
    "report_width": 680,
    "report_height": 720,
    "report_min_width": 480,
    # lane D, release 5.314: the meeting workspace (the design workspace's meeting-workspace-build-plan.md, decisions 1509 to
    # 1521): a column as a strip and as a list, the list inside Group while the window's narrow, a column's head, a head's round
    # number, a row's tick, a block's least width, the speakers' column at its least and most, and the heights and gaps between
    "mw_strip": 54,
    "mw_list": 286,
    "mw_tray": 230,
    "mw_head": 48,
    "mw_badge": 24,
    "mw_tick": 20,
    "mw_block": 280,
    "mw_speaker": 52,
    "mw_speaker_max": 96,
    "mw_gap": 14,
    "mw_new": 120,
    # release 5.315: the place in Execute to drop another task, at its least
    "mw_drop": 76,
    # release 5.321 (the design workspace's email-notes-2026-12-28-plan.md, decisions 1584 and 1585): a glossary's table, a
    # column's width past which even one long word is broken, the width a column of sentences takes before it wraps, the air
    # beside and over a cell's words, and the table's least height; a row's names and values, the names' widest column, and the
    # most it stands on the page and in the lookup before it scrolls
    "gt_word_max": 320,
    "gt_column": 240,
    "gt_pad": 8,
    "gt_air": 6,
    "gt_least": 120,
    "gr_names": 200,
    "gr_page": 260,
    "gr_lookup": 200,
}


def group_colour(group: int) -> str:
    """A top-level task's colour: the four categories in turn, grey for none."""
    return colour("stroke_strong") if group < 0 else colour(GROUP_KEYS[group % len(GROUP_KEYS)])


def branch_colour(lane: int) -> str:
    """A conversation's branch's colour (release 5.277, decision 1329): the four in turn, the hairline's grey before the
    first fork (lane -1)."""
    return colour("stroke_strong") if lane < 0 else colour(BRANCH_KEYS[lane % len(BRANCH_KEYS)])


# ---- the gradient (release 5.346, decision 1799): on these and nothing else, never on words, a whole row or a chip ----
#: How far along a ticked box its first colour holds, so its white tick, which ends 0.56 of the way, never nears the mint.
TICK_HOLD = 0.35


def _run(a: QPointF, b: QPointF, *stops: tuple[float, str]) -> QBrush:
    run = QLinearGradient(a, b)
    for at, name in stops:
        run.setColorAt(at, QColor(colour(name)))
    return QBrush(run)


def mark_fill(rect: QRectF, down: bool = False) -> QBrush:
    """``mark_a`` to ``mark_b`` across ``rect``, or ``down`` it: a progress bar's filled part, a selected row's 3 px marker."""
    return _run(rect.topLeft(), rect.bottomLeft() if down else rect.topRight(), (0, "mark_a"), (1, "mark_b"))


def tick_fill(rect: QRectF) -> QBrush:
    """A ticked box's ground, and a switch's that's on: corner to corner, ``primary_a`` to ``mark_b``."""
    return _run(rect.topLeft(), rect.bottomRight(), (0, "primary_a"), (TICK_HOLD, "primary_a"), (1, "mark_b"))


def gradients() -> dict[str, str]:
    """The same, and the primary button's, as the style sheets write them. A step darker under the pointer."""
    t = active()
    across = "qlineargradient(x1: 0, y1: 0, x2: 1, y2: 0, stop: 0 {}, stop: 1 {})"
    return {"fill_primary": across.format(t["primary_a"], t["primary_b"]),
            "fill_primary_hover": across.format(t["accent_pressed"], t["primary_a"]),
            "fill_tick": f"qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 {t['primary_a']}, stop: {TICK_HOLD} {t['primary_a']}, "
                         f"stop: 1 {t['mark_b']})"}


# ---- fonts (decision 1): Segoe UI Variable where Windows has it, Segoe UI otherwise; numbers in Segoe UI ----
def _has_variable() -> bool:
    try:
        return "Segoe UI Variable" in QFontDatabase.families()
    except Exception:  # noqa: BLE001 - no font database yet (no application)
        return False


def ui_font(size: float = BODY, semibold: bool = False, role: str = "Text") -> QFont:
    """The UI font at ``size`` points. ``role`` is Segoe UI Variable's optical size: Small, Text or Display."""
    if _has_variable():
        f = QFont("Segoe UI Variable")
        f.setStyleName(f"{role} Semibold" if semibold else role)
    else:
        f = QFont("Segoe UI")
        f.setWeight(QFont.Weight.DemiBold if semibold else QFont.Weight.Normal)
    f.setPointSizeF(size)
    return f


def numeric_font(size: float = BODY) -> QFont:
    """Dates, times, hours and counts: Segoe UI Regular, whose digits all have the same width, so columns line up."""
    f = QFont("Segoe UI")
    f.setPointSizeF(size)
    return f


def notes_font(size: float = NOTES, semibold: bool = False) -> QFont:
    """The notes' words (release 5.282, decision 1311): Georgia at ``size`` points, else Cambria, else the default serif.
    No font goes into what's saved or copied: this is only how the words look here."""
    f = QFont(NOTES_FAMILY)
    f.setFamilies([NOTES_FAMILY, *NOTES_FALLBACKS])
    f.setStyleHint(QFont.StyleHint.Serif)
    f.setPointSizeF(size)
    if semibold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def palette() -> QPalette:
    """The full QPalette for the Fusion style, from the active theme's tokens. Every role is set, so nothing falls back to the
    system's colours (which, in Windows' dark mode, would mix dark controls into a light window)."""
    t = active()
    roles = {
        QPalette.ColorRole.Window: t["base"], QPalette.ColorRole.WindowText: t["text"], QPalette.ColorRole.Base: t["content"],
        QPalette.ColorRole.AlternateBase: t["base"], QPalette.ColorRole.Text: t["text"], QPalette.ColorRole.Button: t["content"],
        QPalette.ColorRole.ButtonText: t["text"], QPalette.ColorRole.BrightText: t["on_accent"], QPalette.ColorRole.Highlight: t["selected"],
        QPalette.ColorRole.HighlightedText: t["text"], QPalette.ColorRole.ToolTipBase: t["content"], QPalette.ColorRole.ToolTipText: t["text"],
        QPalette.ColorRole.PlaceholderText: t["text2"], QPalette.ColorRole.Link: t["accent"], QPalette.ColorRole.LinkVisited: t["accent"],
        QPalette.ColorRole.Light: t["content"], QPalette.ColorRole.Midlight: t["hover"], QPalette.ColorRole.Mid: t["stroke_strong"],
        QPalette.ColorRole.Dark: t["control"], QPalette.ColorRole.Shadow: t["text2"], QPalette.ColorRole.Accent: t["accent"],
    }
    p = QPalette()
    for role, value in roles.items():
        p.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["disabled"]))
    return p


# ---- the style sheet: every widget's look in one place ----
_QSS = Template("""
QWidget#capture, QWidget#browse, QDialog { background: $content; color: $text; }
QToolTip { background: $content; color: $text; border: 1px solid $stroke_strong; padding: 4px 8px; }

/* text fields (release 5.181, decision 848): one even 1 px edge, 10 px corners since 5.346, 34 px high; focus the accent edge, 2 px, with a
   pixel of padding off so a field keeps its size */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit {
  background: $content; color: $text; border: 1px solid $stroke_strong; border-radius: ${radius}px;
  selection-background-color: $selected; selection-color: $text; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit { padding: 6px 8px; min-height: 20px; max-height: 20px; }
QPlainTextEdit, QTextEdit { padding: 5px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QDateEdit:focus { border: 2px solid $accent; padding: 5px 7px; }
QPlainTextEdit:focus, QTextEdit:focus { border: 2px solid $accent; padding: 4px; }
/* the text box inside a combo box or a spin box: its parent has the outline and the height */
QComboBox QLineEdit, QComboBox QLineEdit:focus, QAbstractSpinBox QLineEdit, QAbstractSpinBox QLineEdit:focus {
  background: transparent; border: none; padding: 0; min-height: 0; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled { background: $sunken; color: $disabled; border-color: $stroke; }
QLineEdit[readOnly="true"] { background: $sunken; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url("$arrow"); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background: $content; border: 1px solid $stroke_strong; selection-background-color: $hover;
  selection-color: $text; outline: 0; padding: 5px; }
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QTimeEdit::up-button,
QTimeEdit::down-button { width: 0; border: none; }
/* filled from the capture text (decision 8): a soft caution tint and a marker, until it's edited */
QLineEdit[filled="true"], QPlainTextEdit[filled="true"], QComboBox[filled="true"] {
  background: $caution_bg; border-color: $caution_line; }
QLineEdit[filled="true"] { background-image: url("$marker"); background-repeat: no-repeat; background-position: right center;
  padding-right: 26px; }
QCheckBox[filled="true"] { background: $caution_bg; border-radius: ${radius_s}px; }
QLineEdit#dateLine[filled="true"], QLineEdit#dateLine[filled="dot"] { background-position: left center; padding-left: 24px; padding-right: 10px; }  /* its calendar button has the right */
/* when Parse and populate filled most of a window, each field has only its dot: a tint on all of them says nothing */
QLineEdit[filled="dot"] { background-image: url("$marker"); background-repeat: no-repeat; background-position: right center;
  padding-right: 26px; }

/* keyboard focus is look.FocusRing's, over these: no focus frame of Fusion's under it */
QPushButton, QToolButton, QCheckBox, QRadioButton { outline: none; }

/* buttons (release 5.181, decision 847), 32 px high: the secondary a soft fill and no edge; one primary a window, filled with the
   accent's gradient since release 5.346 (the objectName "primary"); the quiet one words and an icon, a fill only under the pointer ("subtle") */
QPushButton { background: $hover; color: $text; border: 1px solid transparent; border-radius: ${radius}px; padding: 5px 12px;
  min-height: 20px; }
QPushButton:hover { background: $pressed; }
QPushButton:pressed { background: $stroke_strong; }
QPushButton:checked { background: $selected; border-color: transparent; color: $accent; }
QPushButton:disabled { color: $disabled; background: $sunken; border-color: transparent; }
QPushButton#primary { background: $fill_primary; color: $on_accent; border-color: transparent; font-weight: 600; padding: 5px 16px; }
QPushButton#primary:hover { background: $fill_primary_hover; border-color: transparent; }
QPushButton#primary:pressed { background: $accent_pressed; border-color: transparent; }
QPushButton#primary:disabled { color: $disabled; background: $sunken; border-color: transparent; }
QPushButton#subtle, QToolButton#subtle { background: transparent; border: 1px solid transparent; color: $text2; }
QPushButton#subtle { padding: 5px 8px; }  /* a command bar's: tighter, so the bar keeps to one row */
QPushButton#subtle[menu="true"] { padding-right: 8px; text-align: left; }  /* its chevron close after its words */
QPushButton#subtle:hover, QToolButton#subtle:hover { background: $hover; color: $text2; }
QPushButton#subtle:pressed, QToolButton#subtle:pressed { background: $pressed; }
QPushButton#subtle:disabled, QToolButton#subtle:disabled { background: transparent; color: $disabled; }
QPushButton#subtle:checked, QToolButton#subtle:checked { background: $selected; color: $accent; }
/* links that are commands (release 5.181, decision 844, the accent's six jobs): grey, underlined under the pointer */
QPushButton#link, QPushButton#moreLink, QPushButton#rowLink { background: transparent; border: none; color: $text2; padding: 0 2px;
  min-height: 0; text-align: left; }
QPushButton#link:hover, QPushButton#moreLink:hover, QPushButton#rowLink:hover { text-decoration: underline; }
/* a row's actions, over the row: its colour, so what's under them doesn't show through */
QWidget#rowActions { background: $hover; }
QWidget#rowActions[sel="true"] { background: $selected; }
/* their icon buttons (release 5.78, decision L5): no frame, a tint under the pointer */
QPushButton#rowIcon { background: transparent; border: none; border-radius: ${radius_s}px; padding: 0; min-height: 0; min-width: 0; }
QPushButton#rowIcon:hover { background: $pressed; }
QPushButton::menu-indicator { image: url("$arrow"); width: 12px; height: 12px; subcontrol-origin: padding; subcontrol-position: right center;
  right: 6px; }
QPushButton[menu="true"] { padding-right: 8px; text-align: left; }
/* an icon-only button at the end of a command bar, such as the task page's More (release 5.21) */
QPushButton#iconOnly { background: transparent; border: 1px solid transparent; border-radius: ${radius}px; padding: 0; min-width: 26px; max-width: 26px;
  min-height: 26px; max-height: 26px; }
QPushButton#iconOnly:hover { background: $hover; }
QPushButton#iconOnly::menu-indicator { image: none; width: 0; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: ${radius}px; padding: 4px; color: $text; }
QToolButton:hover { background: $hover; }
QToolButton:pressed { background: $pressed; }
QToolButton:checked { background: $selected; color: $accent; }
QToolButton::menu-indicator { image: none; width: 0; }
QToolButton[popupMode="1"] { padding-right: 14px; }
QToolButton::menu-button { border: none; background: transparent; width: 12px; }
QToolButton::menu-arrow { image: url("$arrow"); width: 10px; height: 10px; }
/* 18 + 8 of padding + 2 of border: the token's 28 px, since a style sheet's sizes beat setFixedSize */
QToolButton#iconButton { min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }
QToolButton#iconButton:checked { background: transparent; }  /* the icon says it, in the accent: no tile */
QToolButton#iconButton:checked:hover { background: $hover; }

/* the capture types: toggles that combine, in one segmented strip, the height of the controls beside it */
QWidget#typeStrip { background: $sunken; border: 1px solid transparent; border-radius: ${radius}px; min-height: 30px; max-height: 30px; }

/* tick boxes and radio buttons */
QCheckBox, QRadioButton { spacing: 8px; color: $text; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid $control; border-radius: ${radius_box}px; background: $content; }
QCheckBox::indicator:hover { border-color: $text2; }
QCheckBox::indicator:checked { background: $fill_tick; border-color: transparent; image: url("$tick"); }
QCheckBox::indicator:disabled { border-color: $stroke_strong; background: $sunken; }
/* always on, as a card's own notes are (release 5.315): its tick is read, so it's on grey, never on the sunken ground */
QCheckBox::indicator:checked:disabled { border-color: $disabled; background: $disabled; }

/* menus */
QMenu { background: $content; border: 1px solid $stroke_strong; padding: 5px; }
QMenu::item { padding: 7px 28px 7px 12px; border-radius: ${radius_s}px; color: $text; }
QMenu::item:selected { background: $hover; }
QMenu::item:disabled { color: $disabled; }
QMenu::separator { height: 1px; background: $stroke; margin: 5px 8px; }
QMenu::indicator { width: 14px; height: 14px; left: 6px; }

/* tabs: an underline strip */
QTabWidget::pane { border: none; border-top: 1px solid $stroke; }
QTabBar::tab { background: transparent; color: $text2; padding: 6px 12px; border: none; border-bottom: 2px solid transparent; }
QTabBar::tab:hover { color: $text; }
QTabBar::tab:selected { color: $text; font-weight: 600; border-bottom-color: $accent; }

/* lists, trees and tables */
QTreeView, QListView, QTableView { background: $content; border: none; outline: 0; selection-background-color: $selected;
  selection-color: $text; alternate-background-color: $content; }
QTreeView::item, QListView::item { padding: 2px 4px; }
QTreeView::item:hover, QListView::item:hover { background: $hover; }
QTreeView::item:selected, QListView::item:selected, QTableView::item:selected { background: $selected; color: $text; }
QTreeView::indicator { width: 16px; height: 16px; border: 1px solid $control; border-radius: ${radius_box}px; background: $content; }
QTreeView::indicator:hover { border-color: $text2; }
QTreeView::indicator:checked { background: $fill_tick; border-color: transparent; image: url("$tick"); }
QTreeView::branch { background: transparent; }
QTreeView::branch:has-children:closed { image: url("$branch_closed"); }
QTreeView::branch:has-children:open { image: url("$branch_open"); }
QHeaderView { background: $content; border: none; }
QHeaderView::section { background: $content; color: $text3; border: none; border-bottom: 1px solid $stroke; padding: 6px 8px;
  font-size: ${label}pt; font-weight: 600; }
QTableView { gridline-color: $stroke; }
QTableCornerButton::section { background: $content; border: none; }

/* scroll bars: thin, no arrows */
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 3px; min-height: 28px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 3px; min-width: 28px; margin: 2px; }
QScrollBar::handle:hover { background: $scroll_hover; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QAbstractScrollArea::corner { background: transparent; }
QWidget#emptyState { background: transparent; }
QLabel#emptyWords { color: $text2; font-size: ${body}pt; }  /* an empty view's one sentence (release 5.196) */
/* the date fields' calendar: the icons' chevrons, and no blue bar across its top */
QCalendarWidget QWidget#qt_calendar_navigationbar { background: $base; }
QCalendarWidget QToolButton { color: $text; background: transparent; font-weight: 600; }
QCalendarWidget QToolButton#qt_calendar_prevmonth { qproperty-icon: url("$chev_left"); }
QCalendarWidget QToolButton#qt_calendar_nextmonth { qproperty-icon: url("$chev_right"); }
QCalendarWidget QAbstractItemView { selection-background-color: $selected; selection-color: $text; outline: 0; }
QScrollArea { border: none; background: transparent; }
QSplitter::handle { background: $stroke; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }

/* groups become headings with space around them, not boxes */
QGroupBox { border: none; margin-top: 0; padding: 0; background: transparent; }
QGroupBox[title=""] { margin-top: 0; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 0; padding: 0; color: $text; }
QLabel#heading { font-weight: 600; color: $text; }

/* text roles */
QLabel#fieldLabel { color: $text3; font-size: ${label}pt; }
QLabel#hint, QLabel#help, QLabel#paneNote { color: $text3; font-size: ${caption}pt; }
QLabel#does { color: $text3; font-size: ${caption}pt; }
QLabel#error { color: $critical; font-size: ${caption}pt; font-weight: 600; background: transparent; padding: 0; }
QLabel#tip { color: $text; background: $selected; border-radius: ${radius}px; padding: 6px 9px; font-size: ${caption}pt; }
QLabel#hotkey { color: $text2; font-family: Consolas; font-size: ${caption}pt; border: 1px solid $stroke_strong; border-radius: ${radius_box}px; padding: 1px 6px; }
QLabel#paneTitle { font-family: "Segoe UI"; font-size: ${view_title}pt; font-weight: 600; color: $text; }
/* a page's own title in a widget (the workspace's, a capture's edit form), as the pages' h2 (release 5.181) */
QLabel#pageTitle { font-family: "Segoe UI"; font-size: ${page_title}pt; font-weight: 600; color: $text; }
QLabel#count { color: $text3; font-size: ${caption}pt; }
QToolButton#info { min-width: 16px; max-width: 16px; min-height: 16px; max-height: 16px; border: 1px solid $control; border-radius: 8px;
  color: $text2; font-size: ${caption}pt; font-weight: 600; padding: 0; }
QToolButton#info:checked, QToolButton#info:hover { background: $accent_fill; border-color: $accent_fill; color: $on_accent; }
QLabel#keyTip { background: $text; color: $content; border-radius: ${radius_box}px; padding: 0 5px; font-size: ${caption}pt; font-weight: 600; }

/* the task page with its notes page (release 5.25): one white page; the notes are part of it, not a box on it */
QWidget#taskPaneInner, QWidget#notesWrap { background: $content; }
/* the notes' frame (release 5.27, decision 130): the capture window's editor frame, its header band on the base colour */
QFrame#notesCard { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_l}px; }
QFrame#notesCard[typing="true"] { border: 1px solid $stroke_strong; border-bottom: 2px solid $accent; }
/* release 5.113 (the task panel plan): the Notes heading is a section's head over its frame, not a band inside it */
QWidget#notesHead { background: transparent; border: none; }
/* the outline at the notes' left (release 5.113, decision 349): a column with a divider, its rows painted from the tokens */
QFrame#outlineSlot { background: transparent; border: none; border-right: 1px solid $stroke; }
QListWidget#notesOutline { background: transparent; border: none; padding: 0; }
/* the task page's parts (release 5.113): no padding or white of their own, so their words start on the page's left edge
   and the status card's tint shows behind its words */
QTextBrowser#fitView { background: transparent; border: none; padding: 0; }
/* the task page's header (release 5.113): the status card with a bar down its left side, and every section's head alike */
QFrame#statusCard { background: $sunken; border: none; border-radius: ${radius_l}px; }
QFrame#statusCard[empty="true"] { background: $sunken; }
QLabel#statusName, QLabel#statusWhen, QLabel#groupSummaryLabel { color: $text2; }
QToolButton#statusLog { border: none; border-radius: ${radius_s}px; background: transparent; padding: 2px 4px 2px 6px; color: $text2; }
QToolButton#statusLog:hover { background: $hover; color: $text2; text-decoration: underline; }
QToolButton#groupHead { border: none; border-radius: ${radius_s}px; background: transparent; padding: 2px 6px 2px 2px; color: $text; }
QToolButton#groupHead:hover { background: $hover; }
QTextEdit#notesPage, QTextEdit#notesPage:focus { border: none; border-radius: 0; background: transparent; padding: 0; }  /* its size: NotesEdit's font */
QLabel#notesSaved { color: $text2; }
/* the Checklist summary (release 5.26): rows bound to the page's checklist lines */
QWidget#summaryBox { background: transparent; }
QWidget#checkRow { border-radius: ${radius_s}px; }
QWidget#checkRow:hover { background: $hover; }
QTextEdit#checkText, QTextEdit#checkText:focus { border: none; border-radius: 0; background: transparent; padding: 0; }
QLabel#checkCount, QLabel#checkHeading { color: $text2; }
QLabel#checkHeading { padding-top: 6px; padding-left: 4px; }
/* the sticky title line (release 5.86): the task's title once the header has scrolled off; opaque, over the page */
QWidget#stickyTitle { background: $content; border-bottom: 1px solid $stroke_strong; }
QToolButton#stickyButton { border: none; border-radius: ${radius_s}px; background: transparent; padding: 1px 8px; color: $text2; }
QToolButton#stickyButton:hover { background: $hover; text-decoration: underline; }
QLabel#stickyHint { color: $text2; padding: 0 8px; }  /* a zoom's way back (release 5.260): "Ctrl+[ or Esc" */
QToolButton#checkFold, QToolButton#rowAction { border: none; background: transparent; padding: 0 2px; }
QFrame#popover, QFrame#capCard { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_xl}px; }
QPushButton#filterChip { background: $info_bg; border: none; border-radius: ${radius_s}px; padding: 2px 10px; min-height: 18px; max-height: 22px; }
QPushButton#filterChip:hover { background: $pressed; }
QFrame#timelineFoot { background: $content; border-top: 1px solid $stroke; }
QSplitter#timelineSplit::handle:vertical { height: 7px; background: $base; border-top: 1px solid $stroke_strong; border-bottom: 1px solid $stroke_strong; }
QSplitter#timelineSplit::handle:vertical:hover { background: $hover; }
QToolButton#linkMark { border: none; background: transparent; padding: 0 3px; color: $text2; font-size: ${caption}pt; }
QToolButton#linkMark:hover { background: $hover; color: $accent; }
QLabel#linkLeaving { color: $caution; font-size: ${caption}pt; }
QLabel#progressProblem { color: $caution; font-size: ${caption}pt; }
QLabel#reminderLate { color: $caution; font-size: ${caption}pt; }  /* release 5.335, decision 1643 */
/* release 5.339: Bulk today edit (decision 1707), and Today's line about the first day's overdue tasks (1647) */
QWidget#bulkBody { background: transparent; }
QLabel#bulkHow, QLabel#bulkSaid, QLabel#bulkFoot { color: $text2; }
QLabel#bulkTicked { font-weight: 600; }
QLineEdit#dateCellBox { min-height: 24px; max-height: 24px; padding: 1px 7px; border-radius: ${radius_s}px; }
QLineEdit#dateCellBox:focus { padding: 0 6px; }
/* release 5.342: Off Today (decision 1718) */
QLabel#offTitle { font-size: 13pt; font-weight: 600; }
QLabel#offUpdate { color: $text2; font-size: ${caption}pt; }
QLabel#offAgain { color: $text; padding-left: 6px; }
QLineEdit#offStep { min-height: 24px; max-height: 24px; padding: 1px 7px; border-radius: ${radius_s}px; }
QLineEdit#offStep:focus { padding: 0 6px; }
QWidget#firstDue { background: $sunken; border-radius: ${radius}px; }
QLabel#firstDueWords { background: transparent; color: $text; }
QPushButton#firstDueHide { background: transparent; border: none; padding: 0; min-height: 0; border-radius: ${radius_s}px; }
QPushButton#firstDueHide:hover { background: $hover; }
QScrollArea#progressToBox, QScrollArea#progressToBox > QWidget > QWidget { background: transparent; border: none; }
QLineEdit[worked="true"] { color: $text2; font-style: italic; }
QWidget#checkRow QCheckBox { spacing: 0; padding-top: 3px; }
QWidget#checkRow QCheckBox::indicator { width: 13px; height: 13px; }
QLineEdit#addItem { margin-top: 4px; }
/* the capture window */
QWidget#capture QScrollArea, QWidget#capture QScrollArea > QWidget > QWidget { background: $content; }
QWidget#footer { background: $base; border-top: 1px solid $stroke; }
QFrame#editor { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius}px; }
QFrame#editor QTextEdit, QFrame#editor QPlainTextEdit { border: none; border-radius: 0; background: transparent; padding: 6px 8px; }
/* the pinned capture window (mods log round 3, M0053): a drop zone that lights up while something is dragged over it */
QWidget#pinWindow { background: $content; border: 1px solid $stroke_strong; }
QWidget#pinWindow QTextEdit { padding: 4px 6px; }
QPushButton#pinTask { text-align: left; padding: 2px 6px; font-weight: 600; background: transparent; border: 1px solid transparent; }
QPushButton#pinTask:hover { background: $hover; border-color: $stroke; }
QFrame#dropZone QLineEdit { border: none; background: transparent; padding: 0 2px; min-height: 0; }
QWidget#pinWindow QLineEdit { min-height: 0; padding: 1px 6px; }
QFrame#dropZone { background: $sunken; border: 1px dashed $stroke_strong; border-radius: ${radius_l}px; }
QFrame#dropZone[over="true"] { background: $selected; border: 1px solid $accent; }
QWidget#formatBar { border-bottom: 1px solid $stroke; }
QWidget#formatBar QToolButton { color: $text2; padding: 3px 6px; min-width: 16px; }
QWidget#formatBar QToolButton:hover { color: $text; background: $hover; border-color: $stroke; }
QWidget#formatBar QToolButton:checked { color: $accent; background: $selected; }
QFrame#found { background: $caution_bg; border: none; border-radius: ${radius}px; }
QFrame#found[empty="true"] { background: $base; }
QFrame#items, QFrame#agendaPanel { background: $sunken; border: none; border-radius: ${radius_l}px; }
QFrame#items[empty="true"] { background: transparent; }
QFrame#itemCard { background: $content; border: 1px solid $stroke; border-left: 3px solid $stroke_strong; border-radius: 0; }
QFrame#itemCard QLabel { background: transparent; border: none; }
QFrame#itemCard QLabel#itemValue { background: $sunken; border: 1px solid $stroke; border-radius: ${radius}px; padding: 5px 8px; }
QFrame#itemCard QLabel#itemValue:disabled { color: $disabled; }
QListWidget#refPopup, QListWidget#headingList, QListWidget#suggestions { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius}px; padding: 2px; }
QListWidget#refPopup::item:selected, QListWidget#headingList::item:selected, QListWidget#suggestions::item:selected { background: $hover; color: $text; }
QFrame#taskPicker { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_xl}px; }
QFrame#eventAsk, QFrame#dayPopover { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_l}px; }  /* release 5.231; Another date…, 5.328 */
/* A glossary's row, column by column (release 5.321): a line over it, no box and no padding, so its height is its words'. */
QTextBrowser#glossaryRow, QTextBrowser#glossaryRow:focus { background: $content; border: none; border-top: 1px solid $stroke; border-radius: 0; padding: 0; }
QListWidget#taskPickerList { background: $content; border: none; padding: 0; }
QListWidget#taskPickerList::item:selected { background: $hover; color: $text; }
QFrame#divider { color: $stroke; }
QPushButton#today { background: transparent; border: 1px solid transparent; }
QPushButton#today:hover { background: $hover; }
QPushButton#today:checked { background: $selected; color: $accent; border-color: $selected; }
QFrame#fileRow { border: 1px solid $stroke; border-radius: ${radius_l}px; background: $content; }
QToolButton#chip { border: 1px solid transparent; border-radius: ${radius_s}px; background: $sunken; padding: 1px 8px; font-size: ${caption}pt; }
QToolButton#chip[filled="true"] { background: $caution_bg; border-color: $caution_line; color: $text; }
/* a chip picker's scope, its tag in the accent's tint (release 5.231: the agenda box's Outlook events) */
QToolButton#chip[scope="true"] { background: $selected; border-color: $info_line; color: $accent; padding: 1px 6px; }
QWidget#chips QToolButton#iconButton { padding: 2px; }  /* its scope's button, 22 px, inside the box */
QFrame#personChip { border: 1px solid transparent; border-radius: ${radius_s}px; background: $sunken; }
QFrame#personChip:focus { border: 1px solid $accent; }
QFrame#personChip QLabel { font-size: ${caption}pt; background: transparent; }
QFrame#personChip QLabel#personShare { color: $accent; font-weight: 600; }
QFrame#personChip QToolButton { border: none; background: transparent; padding: 0 2px; font-size: ${caption}pt; }
QFrame#involvementBox { border: 1px solid $stroke_strong; background: $content; }
QFrame#tieBox { border: 1px solid $stroke; border-radius: ${radius}px; background: $content; }
QFrame#timingHead { border-bottom: 1px solid $stroke_strong; }
QFrame#timingRow { border-bottom: 1px solid $stroke; }
QFrame#timingRow[anchor="true"] { background: $selected; }
QLabel#anchorPill { color: $accent; background: $info_bg; border: 1px solid $info_line; border-radius: ${radius_s}px; padding: 0 6px; font-size: ${caption}pt; }
QWidget#chips { border: 1px solid $stroke_strong; border-radius: ${radius}px; background: $content; }
/* with the chip field's margins, 34 px high as a field is, and its text where a text box's starts */
QWidget#chips QLineEdit, QWidget#chips QLineEdit:focus { background: transparent; border: none; padding: 4px 7px; min-height: 24px; max-height: 24px; }

/* the browse tool */
QWidget#toolbar { background: $base; border-bottom: 1px solid $stroke; }
QWidget#paneHead { background: $content; border-bottom: 1px solid $stroke; }
QWidget#actions { background: $content; }
/* the Priorities board (release 5.23): a column per bucket, a card per task; the card's left edge is painted in its colour */
QFrame#prCol { background: $sunken; border: 1px solid transparent; border-radius: ${radius_l}px; }
QFrame#prCol[over="true"] { background: $selected; border-color: $info_line; }
QWidget#prCards { background: transparent; }
QFrame#prCard { background: $content; border: 1px solid $stroke; border-radius: ${radius}px; }
QFrame#prCard:hover { border-color: $stroke_strong; }
QFrame#prCard[sel="true"] { background: $selected; border-color: $accent; }
QFrame#prDrop { background: $accent; border: none; border-radius: ${radius_hair}px; }
QLabel#prTitle { font-weight: 600; color: $text; }
/* a parent shown only for the subtasks folded into it (release 5.136): dimmed, as the task tree's parents are */
QFrame#prCard[context="true"] QLabel#prTitle { font-weight: 400; color: $text2; }
/* the subtasks inside a parent's card in Parents, and its opener (release 5.137, decisions 552 and 553) */
QFrame#prRows { border: none; border-top: 1px solid $stroke; background: transparent; }
QFrame#prRow { background: transparent; border: 1px solid transparent; border-radius: ${radius_s}px; }
QFrame#prRow:hover { background: $hover; }
QFrame#prRow[sel="true"] { background: $selected; border-color: $accent; }
QPushButton#prOpener { border: none; background: transparent; color: $text2; padding: 0; border-radius: ${radius_s}px; }
QPushButton#prOpener:hover { background: $hover; color: $text; }
QTextBrowser { border: none; background: $content; }
QTextBrowser#meWords { border: 1px solid $stroke; }  /* a drafted email's words, read only (release 5.311) */
QTextBrowser#meWords:focus { border: 2px solid $accent; }
QWidget#settingsCard { background: $content; border: 1px solid $stroke; border-radius: ${radius_l}px; }
QDialog#palette { background: $content; border: 1px solid $stroke_strong; }

/* The lanes' rules (the redesign plan's section 5a): one section a lane, each written only between its own two lines. */
/* ---- lane A (the shell) ---- */
/* release 5.182 (one content surface, the sidebar, the toast): the browse window's grey frame, its one white card
   (libra/ui/content_card.py paints it), the top bar with no line, the sidebar on the frame, and the message at the bottom
   (libra/ui/toast.py) where the status strip was */
QWidget#browse[frame="true"] { background: $base; }
/* scoped to this window: the quick summary and File search have a bar named toolbar too */
QWidget#browse[frame="true"] QWidget#toolbar { background: transparent; border-bottom: none; }
QWidget#browse[frame="true"] QWidget#toolbar QToolButton#iconButton { min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px; border-radius: ${radius}px; }
QLineEdit#topSearch { background: $field; border: 1px solid transparent; border-radius: ${radius}px; padding: 5px 8px; min-height: 20px; max-height: 20px; }
QLineEdit#topSearch:focus { background: $content; border: 2px solid $accent; padding: 4px 7px; }
QPushButton#problemsLine { background: $caution_bg; color: $caution; border: none; border-radius: ${radius}px; padding: 6px 12px; min-height: 20px; text-align: left; }
QPushButton#problemsLine:hover { text-decoration: underline; }
QSplitter#browseSplit::handle { background: transparent; }
/* the files and the picture beside them (release 5.330): a line, wide enough to drag */
QSplitter#pictureSplit::handle:horizontal { width: 7px; background: transparent; border-left: 1px solid $stroke; }
QSplitter#pictureSplit::handle:horizontal:hover { background: $hover; }
QWidget#browse[frame="true"] QWidget#paneHead { background: transparent; border-bottom: none; }
QWidget#navPane, QWidget#navBody { background: transparent; }
QFrame#navFoot { background: transparent; border: none; }
QFrame#toast { background: $text; border: none; border-radius: ${radius_l}px; }
QFrame#toast[error="true"] { background: $critical_bg; border: 1px solid $critical; }
QLabel#toastText { background: transparent; color: $content; }
QLabel#toastText[error="true"] { color: $critical; }
QPushButton#toastUndo { background: $text2; color: $content; border: none; border-radius: ${radius_s}px; padding: 0 10px; min-height: 28px; max-height: 28px; font-weight: 600; }
QPushButton#toastUndo:hover { background: $text3; }
QToolButton#toastClose { background: transparent; border: none; border-radius: ${radius_s}px; padding: 4px; }
QToolButton#toastClose:hover { background: $content; }
/* ---- end lane A ---- */

/* ---- lane B (the lists) ---- */
/* ---- release 5.183 (rows and group heads) ---- */
/* rows: the tree paints its own rounded ground (RowTree.drawRow), so the style sheet paints none, and no tiles */
QTreeView#rowTree { background: $content; }
QTreeView#rowTree::item { padding: 2px 4px; }
QTreeView#rowTree::item:hover, QTreeView#rowTree::item:selected { background: transparent; color: $text; }
QTreeView#rowTree { show-decoration-selected: 0; selection-background-color: transparent; }
QTreeView#rowTree::branch:selected, QTreeView#rowTree::branch:hover { background: transparent; }
/* a row's actions sit inside its ground, at its end */
QWidget#rowActions { background: $hover; border-top-right-radius: ${radius_s}px; border-bottom-right-radius: ${radius_s}px; }
QWidget#rowActions[tint="project"] { background: $project_hover; }
QWidget#rowActions[tint="collection"] { background: $collection_hover; }
QWidget#rowActions[sel="true"] { background: $selected; }
/* column heads, on the three real tables only */
QTreeView#rowTree QHeaderView::section { background: $content; color: $text3; border: none; border-bottom: 1px solid $stroke;
  padding: 6px 8px; font-size: ${label}pt; font-weight: 600; }
/* the # list and its like: TaskRowDelegate paints its rows' rounded ground itself and draws no item from the style, so
   no rule here; the recent captures' and glossary lookup's lists keep the style's ground, under their own delegates */

/* ---- release 5.184 (Filter and Display) ---- */
/* the list pane's head: one 48 px row, no hairline under it (lane A's framed window keeps it transparent) */
QWidget#paneHead { background: $content; border: none; }
QLabel#paneCount { color: $text3; font-size: ${caption}pt; }
/* a filter that's on, as a chip under the row, and File search's and the Task view's chips */
QPushButton#filterChip { background: $selected; color: $accent; border: none; border-radius: ${radius_s}px; padding: 3px 8px;
  min-height: 18px; max-height: 22px; font-size: ${caption}pt; }
QPushButton#filterChip:hover { background: $pressed; }
/* the Filter and Display panels' controls at the panel's width (only theirs: the Timeline's popover is lane E's) */
QFrame#popover[options="true"] QCheckBox, QFrame#popover[options="true"] QComboBox, QFrame#popover[options="true"] QPushButton { min-width: 216px; }
QFrame#popover[options="true"] QPushButton { text-align: left; }  /* a menu's words where the tick boxes' are */

/* ---- end lane B ---- */

/* ---- lane C (the pages) ---- */
/* release 5.185 (lane C): the task page and the workspace (the redesign's decision 859). The rules above these that name the same
   widgets are overridden here; 5.194 tidies them. */
QFrame#statusCard, QFrame#statusCard[empty="true"] { background: $sunken; border: none; border-radius: ${radius_l}px; }
QLabel#statusName { color: $text2; }
QLabel#statusWhen, QLabel#statusWait { color: $text3; }  /* the waiting mark, one label on the page and in the work window (5.229) */
QLabel#statusWhen[late="true"], QLabel#statusWait[late="true"] { color: $caution; font-weight: 600; }
QToolButton#statusLog { border: none; border-radius: ${radius_s}px; background: transparent; padding: 2px 4px 2px 6px; color: $text3; }
QToolButton#statusLog:hover { background: $hover; color: $text; text-decoration: none; }
QPushButton#cardAction, QPushButton#wsState, QPushButton#wsLater, QPushButton#wsAdd { background: $content; color: $text;
  border: 1px solid $stroke_strong; border-radius: ${radius_s}px; padding: 0 10px; min-height: 24px; max-height: 24px; font-weight: 400; }
QPushButton#cardAction:hover, QPushButton#wsState:hover, QPushButton#wsLater:hover, QPushButton#wsAdd:hover { background: $hover; }
QPushButton#cardAction:pressed, QPushButton#wsState:pressed, QPushButton#wsLater:pressed, QPushButton#wsAdd:pressed { background: $pressed; }
QToolButton#groupHead { border: none; border-radius: ${radius_s}px; background: transparent; padding: 2px 6px 2px 2px; color: $text; }
QToolButton#groupHead:hover { background: $hover; }

QWidget#workspace, QWidget#wsHead, QWidget#wsBar { background: $content; }
QWidget#wsBar { border-bottom: 1px solid $stroke; }
QScrollArea#wsChain { background: $sunken; border: none; border-radius: ${radius_l}px; }
QWidget#wsChainInner { background: transparent; }
QLabel#wsCaption, QLabel#wsKicker, QLabel#wsThis, QLabel#wsStatus, QLabel#wsCount { color: $text3; }
QLabel#wsCaption { padding-top: 6px; }
QLabel#wsNote { color: $text2; }
QFrame#wsChainCard { background: transparent; border: none; border-radius: ${radius_s}px; }
QFrame#wsChainCard:hover { background: $hover; }
/* a project's teal and a collection's grey (release 5.340, decision 1660), under the selection's */
QFrame#wsChainCard[tint="project"] { background: $project_bg; }
QFrame#wsChainCard[tint="project"]:hover { background: $project_hover; }
QFrame#wsChainCard[tint="collection"] { background: $collection_bg; }
QFrame#wsChainCard[tint="collection"]:hover { background: $collection_hover; }
QFrame#wsChainCard[picked="true"]:hover { background: $selected; }
QFrame#wsChainCard[picked="true"] { background: $selected; }
QLabel#wsBanner { background: $sunken; border-radius: ${radius}px; padding: 7px 10px; margin-bottom: 6px; }
QLabel#wsOn { color: $text2; background: $sunken; border-radius: ${radius_s}px; padding: 2px 9px; }
QFrame#wsAgents { border: none; }  /* its one button, Agent action (release 5.318): the bar's own look */
QPushButton#wsLink { color: $text2; border: none; background: transparent; padding: 0; text-align: left; min-height: 0; }
QPushButton#wsLink:hover { color: $text; text-decoration: underline; }
QPushButton#wsDay { color: $text; border: none; background: transparent; padding: 2px 0; text-align: left; min-height: 0; }
QPushButton#wsDay:hover { text-decoration: underline; }
QFrame#wsDatesFrame { background: $sunken; border: none; border-radius: ${radius_l}px; }
QLabel#wsTodayLine { color: $text2; border-bottom: 1px solid $stroke_strong; padding-bottom: 2px; }
QLabel#wsWhen { color: $text3; }
QLabel#wsWhen[tone="soon"] { color: $caution; font-weight: 600; }
QLabel#wsWhen[tone="late"] { color: $critical; font-weight: 600; }
QLabel#wsKind { color: $text2; background: $hover; border-radius: ${radius_s}px; padding: 1px 8px; font-size: ${caption}pt; }
QLabel#wsKind[kind="deadline"] { color: $critical; background: $critical_bg; }
QLabel#wsKind[kind="reminder"] { color: $caution; background: $caution_bg; }
QLabel#wsKind[kind="meeting"], QLabel#wsKind[kind="follow_up"] { color: $parked; background: $parked_bg; }
/* release 5.186 (lane C): the notes without a frame (the redesign's decision 860, which retires decision 130's frame) */
QFrame#notesCard { background: transparent; border: none; }
QFrame#notesCard[typing="true"] { background: transparent; border: none; }
QWidget#notesHead { background: transparent; border: none; }
QWidget#notesHead QWidget#formatBar { border: none; }
QWidget#notesHead QWidget#formatBar QToolButton { padding: 3px 4px; }
QFrame#outlineSlot { background: transparent; border: none; }
QWidget#checkRow { border-radius: ${radius_s}px; }
QLabel#checkCount, QLabel#checkHeading { color: $text3; }
/* release 5.205 (lane C): the workspace's drop box above Resources (decision 910), dashed at rest and lit in the accent while
   something it takes is dragged over it, its dashes in the zones' grey */
QFrame#wsDrop { background: $sunken; border: 1px dashed $control; border-radius: ${radius}px; }
QFrame#wsDrop[over="true"] { background: $info_bg; border: 1px solid $accent; }
QLabel#wsDropWords, QLabel#wsDropMark { background: transparent; border: none; color: $text2; }
QFrame#wsDrop[over="true"] QLabel#wsDropWords { color: $accent; }
/* release 5.225 (lane C, decisions 962 and 1003): a faint ground behind each section's head and the Notes heading, in place of
   the hairline over Notes (which amends 859 and 860); the words on it in the second grey, which keeps 4.5:1 there */
QWidget#groupHeadRow, QWidget#notesHeadRow { background: $head; border: none; border-radius: ${radius_s}px; }
QTextBrowser#groupSummary { background: transparent; border: none; padding: 0; }
QLabel#groupSummaryLabel { color: $text2; }
/* release 5.275 (lane C, the file navigation plan's release B, decisions 1317 to 1325): the work window's pages. At hand in
   Resources' place, the pages' strip and the scope at its end, a page's filter box, the kind chips (A's grey controls, the
   one picked in the accent) and Files' header */
QWidget#wsAtHand, QWidget#wsPages, QWidget#wsStrip, QWidget#wsFiles, QWidget#wsEmails, QWidget#wsMeetings, QWidget#wsDecisions
    { background: $content; }
QWidget#wsAtHand { border-left: 1px solid $stroke; }
QWidget#wsStrip { border-bottom: 1px solid $stroke; }
QLineEdit#wsFilter { background: $field; border: 1px solid transparent; border-radius: ${radius}px; padding: 3px 6px; }
QLineEdit#wsFilter:focus { background: $content; border: 1px solid $accent; }
QToolButton#kindChip { border: none; border-radius: ${radius_s}px; background: $sunken; color: $text2; padding: 2px 9px; }
QToolButton#kindChip:hover { background: $hover; color: $text; }
QToolButton#kindChip:checked { background: $accent_fill; color: $on_accent; font-weight: 600; }
QToolButton#kindChip::menu-indicator { image: none; width: 0; }
QToolButton#kindChip[more="true"] { padding-right: 22px; }
QWidget#rowButton { background: transparent; }  /* the Meetings view's Process… (release 5.330) */
QPushButton#rowProcess { padding: 3px 9px; }
QToolButton#kindChip[more="true"]::menu-indicator { image: url("$arrow"); width: 12px; height: 12px; subcontrol-origin: padding;
  subcontrol-position: right center; right: 6px; }
QToolButton#kindChip[more="true"][ticked="true"]::menu-indicator { image: url("$arrow_white"); width: 12px; height: 12px;
  subcontrol-origin: padding; subcontrol-position: right center; right: 6px; }
QWidget#wsFiles QTreeView#rowTree QHeaderView::section { color: $text3; font-weight: 600; }
QTextBrowser#wsAtHandPage { background: transparent; border: none; }
/* ---- end lane C ---- */

/* ---- lane D (the floating windows) ---- */
/* release 5.187: floating surfaces and confirmations (decisions 862, 863). A top-level window keeps a square edge: Windows
   rounds it and clips the corners. */
QDialog#palette, QFrame#taskPicker, QWidget#pinWindow, QFrame#draftsList, QDialog#confirm
    { background: $content; border: 1px solid $stroke_strong; border-radius: 0; }
QLineEdit#paletteBox { border: none; border-bottom: 1px solid $stroke; border-radius: 0; background: transparent;
    min-height: 43px; max-height: 43px; padding: 0 12px 0 8px; }
QLineEdit#paletteBox:focus { border: none; border-bottom: 1px solid $stroke; padding: 0 12px 0 8px; }
QTreeWidget#paletteList { border: none; background: transparent; }
QListWidget#taskPickerList::item:selected, QListWidget#refPopup::item:selected { background: $hover; color: $text; border-radius: ${radius_s}px; }
QLabel#confirmTitle { color: $text; font-size: ${section}pt; font-weight: 600; }
QLabel#confirmText { color: $text2; }
QPushButton#danger { background: $critical_fill; color: $on_accent; border: 1px solid $critical_fill; font-weight: 600; padding: 5px 16px; }
QPushButton#danger:hover { background: $critical_hover; border-color: $critical_hover; }
QPushButton#danger:pressed { background: $critical_pressed; border-color: $critical_pressed; }
QWidget#summaryTop { background: $content; border-bottom: 1px solid $stroke; }
QWidget#summaryFoot { background: $content; border-top: 1px solid $stroke; }
/* release 5.188: the capture window's chips (decision 861). The understood words are tinted in the text, so the found box
   loses its yellow and a filled field its tint and marker; Save shows its key. */
QWidget#footer { background: $content; border-top: 1px solid $stroke; }
QFrame#found, QFrame#found[empty="true"] { background: transparent; border: none; }
QToolButton#fact { border: 1px solid $stroke; border-radius: ${radius_s}px; background: transparent; color: $text;
    padding: 0 8px; min-height: 22px; max-height: 22px; font-size: ${caption}pt; }
QToolButton#fact:hover, QToolButton#factMore:hover { background: $hover; }
QToolButton#factMore { border: none; border-radius: ${radius_s}px; background: transparent; color: $text3;
    padding: 0 8px; min-height: 24px; max-height: 24px; font-size: ${caption}pt; }
QToolButton#factMore:checked { background: $sunken; color: $text; }
/* release 5.337 (capture-two-parts-plan.md, decision 1683): an item to make's bubble, its Kind as pills. */
QWidget#kindPills { border: 1px solid transparent; border-radius: ${radius}px; }
QWidget#kindPills:focus { border-color: $accent; }
QToolButton#kindPill { background: $content; color: $text2; border: 1px solid $stroke_strong; border-radius: 10px; padding: 0 8px;
    min-height: 18px; max-height: 18px; font-size: ${caption}pt; }
QToolButton#kindPill:hover { background: $hover; }
QToolButton#kindPill[lit="true"] { background: $accent_fill; color: $on_accent; border-color: $accent_fill; }
QToolButton#kindPill:disabled { color: $disabled; }
QFrame#factPopover, QFrame#itemBubble { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_l}px; }
QPushButton#primary[keyed="true"] { padding: 5px 86px 5px 16px; text-align: left; }
QLabel#saveKey { background: rgba(0, 0, 0, 0.16); color: $on_accent; border-radius: ${radius_box}px; padding: 1px 6px;
    font-size: ${caption}pt; font-weight: 400; }
QWidget#capture QLineEdit[filled="true"], QWidget#capture QLineEdit[filled="dot"], QWidget#capture QPlainTextEdit[filled="true"],
QWidget#capture QComboBox[filled="true"] { background: $content; border-color: $stroke_strong; }
QWidget#capture QLineEdit[filled="true"], QWidget#capture QLineEdit[filled="dot"] { padding-right: 8px; }
QWidget#capture QLineEdit#dateLine[filled="true"], QWidget#capture QLineEdit#dateLine[filled="dot"] { padding-left: 8px; }
QWidget#capture QLineEdit[filled="true"]:focus, QWidget#capture QLineEdit[filled="dot"]:focus,
QWidget#capture QPlainTextEdit[filled="true"]:focus, QWidget#capture QComboBox[filled="true"]:focus { border-color: $accent; }
QWidget#capture QLineEdit[filled="true"]:focus, QWidget#capture QLineEdit[filled="dot"]:focus { padding-right: 7px; }
QWidget#capture QLineEdit#dateLine[filled="true"]:focus, QWidget#capture QLineEdit#dateLine[filled="dot"]:focus { padding-left: 7px; }
QWidget#capture QCheckBox[filled="true"] { background: transparent; }
QWidget#capture QToolButton#chip[filled="true"] { background: $sunken; border-color: transparent; }
/* release 5.200: a task's preview on hover (the design workspace's today-work-preview-plan.md, decision 886), a floating
   surface: its title, a grey name and its words per fact, the place's own words under them. */
QFrame#taskPreview { background: $content; border: 1px solid $stroke_strong; border-radius: 0; }
QLabel#previewTitle { color: $text; font-size: ${body}pt; font-weight: 600; }
QLabel#previewName { color: $text3; font-size: ${caption}pt; }
QLabel#previewFact { color: $text; font-size: ${caption}pt; }
QLabel#previewFact[tone="quiet"] { color: $text3; }
QLabel#previewFact[tone="late"] { color: $critical; }
QLabel#previewNote { color: $text3; font-size: ${caption}pt; }
/* release 5.220 (the design workspace's project-plan.md, decision 974): "Project" under a project's own title. */
QLabel#previewKind { color: $text3; font-size: ${caption}pt; }
/* release 5.264 (the sort's review, decisions 1221 and 1222), lane D: the Unfiled band on a section head's ground (5.225), and the
   review's rows, chips and groups */
QFrame#sortBand { background: $head; border: none; border-radius: ${radius}px; }
QLabel#sortBandHead { color: $text; font-weight: 600; background: transparent; }
QLabel#sortBandLine, QLabel#filedLine { color: $text2; background: transparent; }
QLabel#sortGroup { color: $text3; font-size: ${caption}pt; font-weight: 600; }
QLabel#sortTitle { color: $text; font-size: ${view_title}pt; font-weight: 600; }
QLabel#sortLine, QLabel#sortReason, QLabel#sortKeys, QLabel#sortFooter { color: $text2; }
QLabel#sortKeys, QLabel#sortFooter, QLabel#sortReason { font-size: ${caption}pt; }
QLabel#sortQuote { color: $text2; font-style: italic; }
QLabel#sortFrom { color: $text; font-weight: 600; }
QLabel#sortWhen { color: $text3; font-size: ${caption}pt; }
QLabel#sortChip { background: $sunken; color: $text2; border-radius: ${radius_s}px; padding: 0 6px; font-size: ${caption}pt; }
QLabel#sortChip[sure="true"] { background: $info_bg; color: $accent; }
QFrame#sortRow { background: transparent; border: 1px solid transparent; border-radius: ${radius_s}px; }
QFrame#sortRow[sel="true"] { background: $selected; border-color: $info_line; }
QFrame#sortRow[done="true"] QLabel { color: $text3; }
QFrame#sortDone { background: $head; border: none; border-radius: ${radius_s}px; }
QWidget#sortList { background: $content; }
QScrollArea#sortScroll { background: $content; border: none; }
/* release 5.287 (the design workspace's meeting-prepare-plan.md, decisions 1258 to 1261), lane D: Prepare's radio cards (a
   transcript, the record's tier), the one picked on the accent's tint with an accent edge, and What's in it's rows; since
   release 5.297 inside Process with Copilot's first step. A radio's ring is 16 px, round. */
QLabel#prepUnder { color: $text2; }
QLabel#prepGroup { color: $text2; font-size: ${caption}pt; font-weight: 600; }
QFrame#prepOption { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius}px; }
QFrame#prepOption[picked="true"] { background: $selected; border-color: $accent; }
QFrame#prepOption QLabel, QFrame#prepOption QRadioButton { background: transparent; }
QLabel#prepName { color: $text; }
QFrame#prepOption[picked="true"] QLabel#prepName { font-weight: 600; }
QLabel#prepWhat { color: $text2; font-size: ${caption}pt; }
QRadioButton#prepRadio { spacing: 0; }
QRadioButton#prepRadio::indicator { width: 14px; height: 14px; border: 1px solid $control; border-radius: 8px; background: $content; }
QRadioButton#prepRadio::indicator:hover { border-color: $text2; }
QRadioButton#prepRadio::indicator:checked { border: 1px solid $accent_fill;
    background: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5, fx: 0.5, fy: 0.5, stop: 0 $on_accent, stop: 0.36 $on_accent,
        stop: 0.44 $accent_fill, stop: 1 $accent_fill); }
QFrame#prepOption[focused="true"] { border: 2px solid $accent; }  /* reached by Tab or an arrow key */
QLabel#prepKey { color: $text3; font-size: ${caption}pt; }
QLabel#prepValue { color: $text2; font-size: ${caption}pt; }
QLabel#prepRemark { color: $text2; font-size: ${caption}pt; }
QLabel#prepRemark[tone="caution"] { color: $caution; }  /* "Your confirmation is for an earlier transcript" */
/* release 5.297 (the design workspace's meeting-guide-plan.md, MG8 to MG12 and MG18 to MG20, and its mock), lane D: Process
   with Copilot, the meeting's guided window. Its head; the watch line, or a caution line on the caution ground; the steps
   down a 2 px rail, each a 20 px round marker (a tick on the success colour when done, its number on the accent when it's
   the current step, grey on an edge while it waits); a done step's line in grey; the current step's card on the accent's
   ground (the caution ground for a file that can't be used); the command box, a field's height, in the mono face; and the
   foot with its keys. Since release 5.298 (MG2) a step not needed is a dash on a dashed edge, its title grey as a waiting
   one's. No colour of its own: both themes from the tokens. */
QScrollArea#mgScroll, QWidget#mgBody { background: $content; border: none; }
QWidget#mgFoot { background: $content; border: none; border-top: 1px solid $stroke; }
QLabel#mgTitle { color: $text; font-size: ${subtitle}pt; font-weight: 600; }
QLabel#mgLead { color: $text2; }
QLabel#mgWatch, QLabel#mgKeys { color: $text3; font-size: ${caption}pt; }
QFrame#mgCaution { background: $caution_bg; border: 1px solid $caution_line; border-radius: ${radius}px; }
QFrame#mgCaution QLabel, QFrame#mgCaution QPushButton#link { background: transparent; }
QLabel#mgCautionHead { color: $caution; font-weight: 600; }
QLabel#mgMarker { border-radius: 10px; font-size: ${caption}pt; font-weight: 600; }
QLabel#mgMarker[state="done"] { background: $success; color: $content; }
QLabel#mgMarker[state="current"] { background: $accent_fill; color: $on_accent; }
QLabel#mgMarker[state="waiting"] { background: $content; color: $text3; border: 1px solid $stroke_strong; }
QLabel#mgMarker[state="not-needed"] { background: $content; color: $text3; border: 1px dashed $stroke_strong; }
QFrame#mgRail { background: $stroke; border: none; }
QLabel#mgStepTitle { color: $text; font-weight: 600; }
QLabel#mgStepTitle[state="done"] { font-weight: 400; }
QLabel#mgStepTitle[state="waiting"], QLabel#mgStepTitle[state="not-needed"] { color: $text3; font-weight: 400; }
QLabel#mgDone, QLabel#mgNote, QLabel#mgSaid { color: $text2; font-size: ${caption}pt; }
QLabel#mgSaid[error="true"] { color: $critical; }
QFrame#mgCard { background: $info_bg; border: 1px solid $info_line; border-radius: ${radius}px; }
QFrame#mgCard[tone="caution"] { background: $caution_bg; border-color: $caution_line; }
QFrame#mgCard QLabel, QFrame#mgCard QPushButton#link, QFrame#mgCard QWidget#mgPicks { background: transparent; }
QFrame#mgCard QCheckBox { background: transparent; }
QLabel#mgCardHead { color: $text2; font-size: ${caption}pt; font-weight: 600; }
QLabel#mgLine { color: $text; }
QLabel#mgCode { color: $text3; font-family: 'Cascadia Mono', 'Consolas'; font-size: ${caption}pt; }
QFrame#mgCommand { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius}px; }
QLabel#mgCommandText { background: transparent; color: $text; font-family: 'Cascadia Mono', 'Consolas'; }
/* release 5.319 (a meeting processed in one run, decision 1567): the step's own command, smaller, under the one-run's. */
QLabel#mgCommandSmall { background: transparent; color: $text2; font-family: 'Cascadia Mono', 'Consolas'; font-size: ${caption}pt; }
/* release 5.299 (stage J of meeting processing, the design workspace's meeting-emails-plan.md, JE5): the meeting email
   window, on the guide's names (its title, lines, notes, caution box and foot), and each of an email's warnings in words in
   the caution colour. */
QLabel#meWarn { color: $caution; font-size: ${caption}pt; }
/* release 5.268 (the design workspace's notes-tasks-plan.md, release E, decisions 1300 to 1305), lane D: the capture window's
   top line. The item box is a field, its accent edge
   when it has the cursor, with the chain picked as crumbs in it, a task to make dashed; its list is the # list's. */
QFrame#taskBox { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius}px; }
QFrame#taskBox[focused="true"] { border: 2px solid $accent; }
QLineEdit#taskBoxEdit, QLineEdit#taskBoxEdit:focus { border: none; background: transparent; padding: 0; min-height: 24px; max-height: 24px; }
QLabel#crumb { background: $sunken; color: $text; border: 1px solid transparent; border-radius: ${radius_s}px; padding: 0 8px; }
QLabel#crumb[make="true"] { background: $info_bg; color: $accent; border: 1px dashed $stroke_strong; }
/* release 5.337 (the design workspace's capture-two-parts-plan.md, decision 1670): a chip says its kind. An item that's there has
   its row's ground (5.340); one to make a dashed edge too, a project's teal, a collection's grey. The room at the left is for
   its symbol (ui/task_box.py's Crumb). */
QLabel#crumb[kind="project"] { background: $project_bg; color: $text; padding-left: 26px; }
QLabel#crumb[kind="collection"] { background: $collection_bg; color: $text; padding-left: 26px; }
QLabel#crumb[make="true"][kind="project"] { color: $project_ink; border: 1px dashed $project_line; }
QLabel#crumb[make="true"][kind="collection"] { color: $text2; border: 1px dashed $collection_line; }
QLabel#crumb[ghost="true"] { background: transparent; color: $text3; border: 1px dashed $stroke_strong; }
QLabel#crumbSep, QLabel#crumbNote { color: $text3; }
QFrame#chainCard { background: $content; border: 1px solid $stroke; border-radius: ${radius}px; }
QLineEdit#chainName { border: 1px solid transparent; background: transparent; padding: 0 2px; min-height: 22px; max-height: 22px; }
QLineEdit#chainName:focus { border: 1px solid $accent; background: $content; padding: 0 2px; }
QLabel#chainUnder { color: $text3; font-size: ${caption}pt; }
/* release 5.282 (the design workspace's notes-tasks-plan.md, release L, decisions 1314 to 1316), lane D: the bar over the
   words selected, a child of the text's window drawn as a floating surface (its shadow is ui/selection_bar.py's); and the capture
   window's text with no frame (1315), its new task's title a line of the notes' type with no box. */
QFrame#selectionBar { background: $content; border: 1px solid $stroke; border-radius: ${radius_selection_bar}px; }
QFrame#selectionBar QToolButton { color: $text2; background: transparent; border: none; border-radius: ${radius_s}px; padding: 0;
    font-size: ${body}pt; }
QFrame#selectionBar QToolButton:hover { color: $text; background: $hover; }
QFrame#selectionBar QToolButton:checked { color: $accent; background: $selected; }
QFrame#selectionBar QToolButton::menu-indicator { image: none; width: 0; }
QFrame#selectionBarRule { background: $stroke; border: none; }
QFrame#editor[bare="true"] { background: transparent; border: none; border-radius: 0; }
QFrame#editor[bare="true"] QTextEdit, QFrame#editor[bare="true"] QTextEdit:focus { border: none; background: transparent; padding: 0; }
QLineEdit#newTitle, QLineEdit#newTitle:focus { border: none; background: transparent; padding: 0 0 0 2px; min-height: 30px; }  /* 2 px: its words start under the text's */
/* release 5.286 (stage E of meeting processing, the design workspace's meeting-confirm-plan.md, decisions 1262 and 1266 to
   1282), lane D: the Confirm window: its title, the strip of counts, the parts' small-caps heads, a row a card, a held
   correction on the caution ground, the confidence pill, the turn chips, a question's options, and the footer (the
   meeting's bar it opened from went in release 5.297). */
QLabel#mcCode { color: $text3; font-family: Consolas; font-size: ${caption}pt; }
QWidget#mcHead { background: $content; border-bottom: 1px solid $stroke; }
QLabel#mcTitle { color: $text; font-size: ${view_title}pt; font-weight: 600; }
QLabel#mcLine { color: $text2; }
QPushButton#mcJump { background: $sunken; color: $text2; border: none; border-radius: ${radius_s}px; padding: 2px 10px; min-height: 20px; }
QPushButton#mcJump:hover { background: $hover; color: $text; }
QScrollArea#mcScroll, QWidget#mcBody { background: $base; border: none; }
QLabel#mcPartHead { color: $text3; font-size: ${label}pt; font-weight: 600; }
QLabel#mcPartNote, QLabel#mcGrey, QLabel#mcTurns { color: $text3; font-size: ${caption}pt; }
QFrame#mcRow { background: $content; border: 1px solid $stroke; border-radius: ${radius_l}px; }
QFrame#mcRow[held="true"] { background: $caution_bg; border-color: $caution_line; }
QFrame#mcBand { background: $sunken; border: none; border-radius: ${radius}px; }
QFrame#mcBand[tone="caution"] { background: $caution_bg; border: 1px solid $caution_line; }
QLabel#mcBandWords { color: $text; background: transparent; }
QLabel#mcLabel { color: $text; font-weight: 600; }
QPushButton#mcPick { background: $content; border: 1px solid $stroke_strong; text-align: left; padding: 3px 10px; min-width: 170px; min-height: 22px; }
QPushButton#mcPick:hover { border-color: $control; background: $hover; }
QLabel#mcPill { background: $sunken; color: $text2; border-radius: ${radius_s}px; padding: 1px 8px; font-size: ${caption}pt; }
QLabel#mcPill[level="high"] { background: $success_bg; color: $success; }
QLabel#mcPill[level="low"], QLabel#mcPill[level="held"] { background: $caution_bg; color: $caution; border: 1px solid $caution_line; }
QLabel#mcNote { color: $accent; font-size: ${caption}pt; }
QLabel#mcBasis, QLabel#mcWords { color: $text2; }
QLabel#mcWarn { color: $caution; font-size: ${caption}pt; }
QLabel#mcQuote { color: $text2; background: $sunken; border-radius: ${radius_s}px; padding: 4px 8px; }
QFrame#mcRow[held="true"] QLabel#mcQuote { background: $content; }
QLabel#mcChip { background: $sunken; color: $text2; border-radius: ${radius_s}px; padding: 1px 6px; font-family: Consolas; font-size: ${caption}pt; }
QLabel#mcQuestion { color: $text; font-weight: 600; }
QLabel#mcStop { color: $text3; font-size: ${body}pt; }
QPushButton#mcLink { background: transparent; border: none; color: $accent; padding: 0 2px; min-height: 0; text-align: left; }
QPushButton#mcLink:hover { text-decoration: underline; }
QPushButton#mcOption { background: $content; border: 1px solid $stroke_strong; padding: 2px 12px; min-height: 22px; }
QPushButton#mcOption:hover { background: $hover; }
QPushButton#mcOption:checked { background: $selected; border-color: $accent; color: $accent; }
QFrame#mcFoot { background: $content; border: none; border-top: 1px solid $stroke; }
QWidget#mcEmpty { background: $content; }
/* release 5.290 (stage H's part 2, the design workspace's meeting-settle-plan.md), lane D: the transcript view's words on
   the content's white. The Settle proposals window's own styles went with it (release 5.314), but for a card's labels, which the Confirm window has. */
QFrame#mcRow QLabel, QFrame#mcRow QCheckBox { background: transparent; }
QWidget#mcPage { background: $base; }
QTextBrowser#transcriptView { background: $content; border: 1px solid $stroke; border-radius: ${radius_l}px; padding: 8px; }
/* release 5.314 (the design workspace's meeting-workspace-build-plan.md, decisions 1509 to 1521, and its mock), lane D: the
   meeting workspace. Its title on the base; three columns with a hairline between, the open one the content's white, a list
   or a strip the base; a foot on the base with its keys; Group's blocks as cards, edged in the accent, dashed, while a
   follow-up is over one; a block's number, its name as a heading that shows its field under the pointer, its fields' names,
   and its notes. The rows, the cards and the heads are painted (ui/meeting_workspace_parts.py), from the same tokens. */
QWidget#mwTop { background: $base; border-bottom: 1px solid $stroke; }
QLabel#mwTitle { color: $text; font-size: ${view_title}pt; font-weight: 600; }
QLabel#mwWho { color: $text2; }
QFrame#mwColumn { background: $content; border: none; border-right: 1px solid $stroke; }
QFrame#mwColumn[mode="list"], QFrame#mwColumn[mode="strip"] { background: $base; }
QFrame#mwColumn[last="true"] { border-right: none; }
QScrollArea#mwScroll, QWidget#mwStack { background: transparent; border: none; }
QFrame#mwTray { background: $base; border: none; border-right: 1px solid $stroke; }
QFrame#mwFoot { background: $base; border: none; border-top: 1px solid $stroke; }
QLabel#mwKeys { color: $text2; font-size: ${caption}pt; }
QFrame#mwBlock { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_l}px; }
QFrame#mwBlock[over="true"] { background: $selected; border: 2px dashed $accent; }
QFrame#mwBlock QLabel { background: transparent; }
QLabel#mwNumber { background: $sunken; color: $text; border-radius: ${radius_s}px; padding: 1px 8px; font-weight: 600; }
QFrame#mwBlock QLabel#mwNumber { background: $sunken; }
QLineEdit#mwName { background: transparent; border: 1px solid transparent; padding: 2px 6px; min-height: 24px; font-size: ${body}pt; font-weight: 600; }
QLineEdit#mwName:hover { border-color: $stroke_strong; }
QLineEdit#mwName:focus { background: $content; border: 2px solid $accent; padding: 1px 5px; }
QLabel#mwField, QLabel#mwSuggested { color: $text2; font-size: ${caption}pt; }
QLabel#mwSuggested { color: $accent; }
QPushButton#mwText { background: transparent; border: none; color: $accent; padding: 4px 8px; min-height: 20px; }
QPushButton#mwText:hover { background: $hover; }
QPushButton#mwText:disabled { color: $disabled; }
QPushButton#mwFold { background: transparent; border: none; color: $text2; padding: 2px 0; min-height: 20px; text-align: left; font-size: ${caption}pt; }
QPushButton#mwFold:hover { color: $text; }
QPlainTextEdit#mwNotes { font-size: ${caption}pt; }
QLineEdit#mwAdd { background: transparent; border: 1px dashed $stroke_strong; }
QLineEdit#mwAdd:focus { background: $content; border: 2px solid $accent; }
/* release 5.315, Execute's cards: a bordered card, its prompt, the × that takes it out, a document's title, and what's done in
   green. The rest of what a card holds is Process with Copilot's and the email window's (mgCommand, mgCaution, meWarn). */
QFrame#mwCard { background: $content; border: 1px solid $stroke_strong; border-radius: ${radius_l}px; }
QWidget#mwCardBody, QFrame#mwCard QLabel, QFrame#mwCard QPushButton#link, QFrame#mwCard QWidget#mgPicks { background: transparent; }
QFrame#mwCard QLabel#mgCommandText { background: transparent; }
QPlainTextEdit#mwPrompt { font-size: ${body}pt; }
QToolButton#mwOut { background: transparent; border: none; border-radius: ${radius_s}px; padding: 0; }
QToolButton#mwOut:hover { background: $hover; }
QToolButton#mwOut:focus { border: 2px solid $accent; }
QLabel#mwDraftTitle { color: $text; font-size: ${body}pt; font-weight: 600; }
QLabel#mwGood { color: $success; font-weight: 600; }
/* release 5.294 (the design workspace's reports-handover-plan.md, decisions 1443 to 1446), lane D: the progress report's
   window. Its head on the content's white with its title and Show; the report on the base, as a page reads, its words in the
   text colour; the footer's line, red when the report couldn't be kept; Copy the one primary, Email to come beside it. */
QDialog#progressReport { background: $base; }
QFrame#reportHead { background: $content; border-bottom: 1px solid $stroke; }
QLabel#reportTitle { color: $text; font-size: ${view_title}pt; font-weight: 600; }
QTextBrowser#reportView { background: $content; color: $text; border: none; padding: 12px 20px; }
QFrame#reportFoot { background: $content; border-top: 1px solid $stroke; }
QLabel#reportSaid { color: $text2; font-size: ${caption}pt; }
QLabel#reportSaid[error="true"] { color: $critical; }
/* ---- end lane D ---- */

/* ---- lane E (planning views and forms) ---- */
/* release 5.191 (Priorities), lane E: columns as panels set apart on the content's white, an empty column a rail, the card */
QScrollArea#prBoardScroll, QWidget#prBoard { background: $content; }
QFrame#prCol { background: $sunken; border: none; border-radius: ${radius_l}px; }
QFrame#prCol[over="true"] { background: $selected; border: none; }
QWidget#prColBody, QWidget#prRail { background: transparent; }
QLabel#prColName { color: $text; font-size: ${section}pt; font-weight: 600; }
QFrame#prCard { background: $content; border: 1px solid $stroke; border-radius: ${radius}px; }
QFrame#prCard:hover { border-color: $stroke_strong; }
QFrame#prCard[tint="project"] { background: $project_bg; }
QFrame#prCard[tint="collection"] { background: $collection_bg; }
QFrame#prCard[sel="true"] { background: $selected; border-color: $info_line; }
QLabel#prFacts { color: $text3; font-size: ${caption}pt; }
QFrame#prRow { border-radius: ${radius_s}px; }
QFrame#prRow[tint="project"] { background: $project_bg; }
QFrame#prRow[tint="project"]:hover { background: $project_hover; }
QFrame#prRow[sel="true"], QFrame#prRow[sel="true"]:hover { background: $selected; border-color: $info_line; }
QPushButton#prOpener { border-radius: ${radius_s}px; }
QFrame#prDrop { background: $accent; border: none; border-radius: ${radius_hair}px; }
QFrame#prStrip { background: $sunken; border: none; border-radius: ${radius_l}px; }
/* release 5.192 (the Timeline and Capacity), lane E: the mode strips (the line under the chart already has its rule above) */
QFrame#modeStrip { background: $selected; border: none; border-radius: ${radius_l}px; }
QFrame#modeStrip QLineEdit { background: $content; }
/* release 5.193 (forms and Settings), lane E: the form design, Quick edit, Log progress (decision 868) */
QLabel#heading { font-size: ${section}pt; font-weight: 600; color: $text; }
QLabel#fieldLabel, QLabel#qeField { color: $text2; font-size: ${caption}pt; }
QPushButton#progressTask { background: $content; color: $text; border: 1px solid $stroke_strong; border-radius: ${radius}px;
  padding: 0 10px; min-height: 32px; max-height: 32px; text-align: left; }
QPushButton#progressTask:hover { background: $hover; }
QPushButton#progressTask:focus { border: 2px solid $accent; padding: 0 9px; }
QWidget#quickEdit { background: $content; border: 1px solid $stroke_strong; }
QWidget#qeHead { background: $content; border: none; }
QLabel#qeKind { color: $text3; font-size: ${caption}pt; }
QLabel#qeTitle { font-weight: 600; color: $text; }
QWidget#quickEdit QLineEdit, QWidget#quickEdit QComboBox, QWidget#quickEdit QAbstractSpinBox { min-height: 26px; max-height: 26px; padding: 0 8px; }
QWidget#quickEdit QLineEdit:focus, QWidget#quickEdit QComboBox:focus, QWidget#quickEdit QAbstractSpinBox:focus { padding: 0 7px; }
QWidget#quickEdit QComboBox QLineEdit, QWidget#quickEdit QAbstractSpinBox QLineEdit { padding: 0; min-height: 0; }
QWidget#quickEdit QPushButton { min-height: 26px; max-height: 26px; padding: 0 12px; }  /* 28 with its edge */
QWidget#quickEdit QPushButton#link { min-height: 0; padding: 0 2px; }
QWidget#quickEdit QToolButton#chip { min-height: 20px; max-height: 20px; padding: 0 6px; border-radius: ${radius_s}px; }
QWidget#quickEdit QToolButton#chip[person="true"] { padding: 0 2px; }
QWidget#quickEdit QToolButton#chip::menu-indicator { image: none; width: 0; }
QWidget#quickEdit QToolButton#chip[off="true"] { color: $text2; background: $content; text-decoration: line-through; }
QWidget#quickEdit QToolButton#chip[why="true"] { color: $text2; background: $content; border-style: dashed; }
QScrollArea#settingsScroll, QScrollArea#settingsScroll > QWidget > QWidget { background: $content; }  /* Settings on the content card's white, not a grey of its own */
/* ---- end lane E ---- */
""")


#: The sizes the style sheets name, beside the colours.
_SIZES = {"page_title": PAGE_TITLE, "view_title": VIEW_TITLE, "section": SECTION, "body": BODY, "notes": NOTES, "caption": CAPTION,
          "label": LABEL, "subtitle": SUBTITLE, "topic": TOPIC,
          "radius_s": RADIUS_S, "radius": RADIUS, "radius_l": RADIUS_L, "radius_xl": RADIUS_XL, "radius_box": RADIUS_BOX,
          "radius_hair": RADIUS_HAIR, "radius_edge": RADIUS_EDGE, "radius_bar": RADIUS_BAR,
          "notes_line": NOTES_LINE_PX, "notes_gap": NOTES_GAP, "radius_selection_bar": RADIUS_SELECTION_BAR}


def qss() -> str:
    """The look's style sheet, from the active theme's tokens."""
    from libra.ui.icons import file_url  # the icons module reads the tokens too

    return _QSS.substitute(active(), **gradients(), **_SIZES, arrow=file_url("arrow-down-grey"), arrow_white=file_url("arrow-down-white"), tick=file_url("tick-white"),
                           marker=file_url("filled-marker"), branch_closed=file_url("chevron-right"), branch_open=file_url("chevron-down"),
                           chev_left=file_url("chevron-left"), chev_right=file_url("chevron-right"))


#: The pages' and the list cells' HTML styles (Qt's rich text), from the same tokens. Numbers use Segoe UI so they line up.
_CSS = Template("""
body { color: $text; }
a { color: $accent; text-decoration: none; }
h2 { font-family: 'Segoe UI'; font-size: ${page_title}pt; font-weight: 600; margin-top: 2px; margin-bottom: 4px; }
.ptitle { font-family: 'Segoe UI'; font-size: ${page_title}pt; font-weight: 600; }
.sub { color: $text3; font-size: ${caption}pt; font-weight: 400; }
.faint { color: $text2; }
.k { color: $text3; padding-right: 12px; }
.fk { color: $text3; font-size: ${caption}pt; }
.note { color: $text3; font-size: ${caption}pt; }
.info { background-color: $info_bg; }
.caution { color: $caution; }
.critical { color: $critical; }
.warn { background-color: $caution_bg; }
.tab { color: $text2; }
.tabon { color: $text; font-weight: 600; border-bottom: 2px solid $accent; }
.day { color: $text3; font-size: ${caption}pt; font-family: 'Segoe UI'; }
.month { color: $text3; font-size: ${label}pt; font-weight: 600; }
.lead { color: $text3; font-size: ${caption}pt; }
.facts { color: $text3; font-size: ${caption}pt; }
.text { white-space: pre-wrap; }
.chs { color: $text; font-weight: 600; margin-top: 12px; }
.ch { background-color: $base; }
.num { font-family: 'Segoe UI'; }
.st-ns { color: $text2; background-color: $hover; }
.st-ip { color: $accent; background-color: $info_bg; }
.st-pk { color: $parked; background-color: $parked_bg; }
.st-cl { color: $success; background-color: $success_bg; }
.urgent { color: $critical; background-color: $critical_bg; font-weight: 600; }
.pri-critical { color: $on_accent; background-color: $critical; font-weight: 600; }
.pri-high { color: $caution; background-color: $caution_bg; font-weight: 600; }
.pri-medium { color: $ink_medium; background-color: $head_medium; }
.pri-parking { color: $text2; background-color: $hover; }
.routine { color: $text; background-color: $hover; }
.multi { color: $accent; background-color: $info_bg; }
.lbl { color: $text; background-color: $hover; }
.tg { font-family: 'Cascadia Mono', 'Consolas'; color: $text; background-color: $base; }
.tgn { font-family: 'Cascadia Mono', 'Consolas'; color: $caution; background-color: $caution_bg; }
.tgw { color: $caution; font-size: ${caption}pt; }
.anchor { color: $accent; background-color: $info_bg; }
.inh { color: $text2; font-style: italic; }
.sec { font-size: ${section}pt; font-weight: 600; margin-top: 18px; margin-bottom: 4px; }
.secx { font-weight: 400; }
.factline { margin-top: 6px; margin-bottom: 0px; }
.ttl { font-weight: 600; }
.foldword { color: $text; }
.dt { color: $text3; font-size: ${caption}pt; padding-right: 14px; }
.rel { color: $text3; font-size: ${caption}pt; font-weight: 400; }
.over { color: $critical; }
.stat { background-color: $base; }
.sk { color: $text3; font-size: ${caption}pt; }
.desc { color: $text2; margin-top: 4px; }
.lbli { color: $text2; }
.rule { background-color: $stroke; }
.tl { color: $text; }
.tq { color: $text2; }
.new { color: $caution; background-color: $caution_bg; }
.u1 { }
.u2 { background-color: $caution_bg; }
.u3 { color: $critical; background-color: $critical_bg; font-weight: 600; }
.away { color: $text2; background-color: $hover; }
.mark { background-color: $caution_bg; font-weight: 600; }
.line { margin: 0; }
.hitline { margin: 0; background-color: $caution_bg; }
.gap { margin: 0; color: $text2; }
.stext { margin-top: 4px; margin-bottom: 0; }
.src { color: $text3; font-size: ${caption}pt; font-weight: 400; margin-top: 8px; margin-bottom: 2px; }
.also { color: $text3; font-size: ${caption}pt; }
.occ { font-weight: 600; }
.topic { font-size: ${topic}pt; font-weight: 600; }
.sub2 { font-weight: 600; }
.loose { color: $text2; font-size: ${topic}pt; font-weight: 600; }
.tag { color: $text3; font-size: ${caption}pt; }

/* The lanes' rules (the redesign plan's section 5a): one section a lane, each written only between its own two lines. In this
   CSS a rule a lane replaces is deleted where it stands, as Qt's rich text can't be trusted to let the later one win. */
/* ---- lane A (the shell) ---- */

/* ---- end lane A ---- */

/* ---- lane B (the lists) ---- */

/* ---- end lane B ---- */

/* ---- lane C (the pages) ---- */
/* release 5.185 (lane C): the task page (the redesign's decision 859) */
.crumbs { color: $text3; font-size: ${caption}pt; margin: 0; }
.gk { color: $text3; font-size: ${caption}pt; padding-right: 10px; }
.relb { color: $text3; font-size: ${caption}pt; font-weight: 400; }
.grid { margin-top: 16px; }
.pill { background-color: $sunken; }
.cmd { color: $text2; font-size: ${caption}pt; }
.cmdgo { color: $accent; font-size: ${caption}pt; font-weight: 600; }  /* release 5.287: Prepare for Copilot…, a head's lead command */
.tile { border-top: 1px solid $stroke; padding-top: 6px; padding-bottom: 6px; }
/* release 5.186 (lane C): the notes' days, and the other pages' soft panels */
.anday { color: $text3; font-size: ${label}pt; font-weight: 600; margin-top: 16px; margin-bottom: 4px; }
.box { background-color: $sunken; }
/* release 5.202 (lane C): the soft edge down the workspace's own blocks in All notes (the notes history plan's decision 899) */
.ownedge { background-color: $own_edge; }
/* release 5.293 (lane C): a task line's words in All notes, a faint tint of the accent (the task lines plan's decision 1419) */
.tw { color: $task_words; }
/* release 5.282 (lane C): All notes' lines take the notes' line and the room under it (the notes plan's decision 1312) */
.nl { margin: 0; margin-bottom: ${notes_gap}px; line-height: ${notes_line}px; }
/* ---- end lane C ---- */

/* ---- lane D (the floating windows) ---- */
/* release 5.187: the command palette's group heads and keys (decision 862) */
.pgroup { color: $text3; font-size: ${label}pt; font-weight: 600; }
.pkey { color: $text3; font-size: ${caption}pt; }
/* ---- end lane D ---- */

/* ---- lane E (planning views and forms) ---- */

/* ---- end lane E ---- */
""")
_CSS_CACHE: dict[str, str] = {}


def css() -> str:
    """The pages' HTML styles in the active theme (made once a theme)."""
    name = theme()
    if name not in _CSS_CACHE:
        _CSS_CACHE[name] = _CSS.substitute(active(), **_SIZES)
    return _CSS_CACHE[name]
