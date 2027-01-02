"""The new skin (release 5.181, the redesign's decisions 842 to 849 and 858): the values, the scales, and what the five lanes
after it rely on in the token file (the redesign plan's section 5a)."""
from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from libra.ui import tokens  # noqa: E402

LANES = (("A", "the shell"), ("B", "the lists"), ("C", "the pages"), ("D", "the floating windows"), ("E", "planning views and forms"))
#: Every scale the lanes name in a template (section 5a).
SCALES = ("radius_s", "radius", "radius_l", "radius_xl", "page_title", "view_title", "section", "body", "notes", "caption", "label")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_the_scales_have_the_plans_numbers():
    """Section 3's sizes: four corners (decision 845; rounder since release 5.346, decision 1798) and the type range (decision 849)."""
    assert (tokens.RADIUS_S, tokens.RADIUS, tokens.RADIUS_L, tokens.RADIUS_XL) == (8, 10, 14, 16)
    assert (tokens.PAGE_TITLE, tokens.VIEW_TITLE, tokens.SECTION, tokens.BODY, tokens.NOTES, tokens.CAPTION, tokens.LABEL) == (
        19, 11.5, 10, 10.5, 11, 9.5, 9)
    assert (tokens.CONTROL, tokens.FIELD, tokens.TREE_ROW, tokens.LIST_ROW) == (32, 34, 30, 30)  # rows: lane B's 5.183 (decision 850)
    # The notes' text (release 5.282, decisions 1311 to 1316): Georgia, falling back to Cambria; lines 1.45 times the type, 22 px
    # at 11 pt and 100%; 6 px under a paragraph; a checkbox's corners 4 px; the bar over a selection's 9 px.
    assert (tokens.NOTES_FAMILY, tokens.NOTES_FALLBACKS, tokens.NOTES_LINE_EM, tokens.NOTES_GAP, tokens.NOTES_LINE_PX) == (
        "Georgia", ("Cambria",), 1.45, 6, 22)
    assert (tokens.RADIUS_CHECK, tokens.RADIUS_SELECTION_BAR) == (4, 9)
    assert tokens._SIZES["notes_line"] == 22 and tokens._SIZES["notes_gap"] == 6 and tokens._SIZES["radius_selection_bar"] == 9


def test_the_new_colours_are_in_both_themes():
    for name in ("sunken", "field", "nav_selected", "text3", "accent_fill", "shadow"):  # the bar over a selection's (5.282)
        assert re.fullmatch(r"#[0-9a-f]{6}", tokens.LIGHT[name]) and re.fullmatch(r"#[0-9a-f]{6}", tokens.DARK[name]), name
    assert (tokens.LIGHT["base"], tokens.LIGHT["accent"], tokens.DARK["content"]) == ("#f6f6f7", "#0a7a70", "#1b1b1e")


def test_both_templates_take_every_scale_by_name_and_end_with_the_lanes_sections():
    """Five lane builders each write only between their own two lines, in the style sheet and in the pages' CSS, and name a size
    by its scale, never as a number (section 5a)."""
    for template in (tokens._QSS.template, tokens._CSS.template):
        tail = template[template.index("/* ---- lane A"):]
        # a lane's rules (5.183 on) are between its own two lines: with them taken out, the sections are as 5.181 left them
        for k, _name in LANES:
            start, end = tail.index(f"/* ---- lane {k} ("), tail.index(f"/* ---- end lane {k} ---- */")
            tail = tail[:tail.index("\n", start) + 1] + "\n" + tail[end:]
        want = "\n".join(f"/* ---- lane {k} ({name}) ---- */\n\n/* ---- end lane {k} ---- */\n" for k, name in LANES)
        assert tail == want
    for name in SCALES:
        assert name in tokens._SIZES, name
    for out in (tokens.qss(), tokens.css()):
        assert "$" not in out
    # a lane's rule naming a scale comes out as the number
    lane = tokens._QSS.template.replace("/* ---- end lane B ---- */", "QFrame#x { border-radius: ${radius_s}px; font-size: ${label}pt; }\n/* ---- end lane B ---- */")
    from string import Template
    out = Template(lane).substitute(tokens.active(), **tokens.gradients(), **tokens._SIZES, arrow="", tick="", marker="", branch_closed="", branch_open="",
                                    chev_left="", chev_right="", arrow_white="")
    assert f"QFrame#x {{ border-radius: {tokens.RADIUS_S}px; font-size: {tokens.LABEL}pt; }}" in out


def test_the_controls_rules(qapp):
    """Decisions 847 and 848: the secondary button a soft fill with no edge, the primary the accent's gradient, the quiet one grey
    words; a field one even edge and the accent's edge with the keyboard in it."""
    q = tokens.qss()
    c = tokens.colour
    assert f"QPushButton {{ background: {c('hover')}; color: {c('text')}; border: 1px solid transparent; border-radius: {tokens.RADIUS}px;" in q
    assert f"QPushButton#primary {{ background: {tokens.gradients()['fill_primary']}; color: {c('on_accent')};" in q
    assert f"QPushButton#subtle, QToolButton#subtle {{ background: transparent; border: 1px solid transparent; color: {c('text2')}; }}" in q
    assert f"border: 1px solid {c('stroke_strong')}; border-radius: {tokens.RADIUS}px;" in q
    assert f"QDateEdit:focus {{ border: 2px solid {c('accent')};" in q
    assert f"QCheckBox::indicator:checked {{ background: {tokens.gradients()['fill_tick']};" in q
    assert f"QFrame#statusCard {{ background: {c('sunken')}; border: none; border-radius: {tokens.RADIUS_L}px; }}" in q
    assert f"QFrame#prCol {{ background: {c('sunken')};" in q
    # links that are commands are grey (decision 844); the pages' links stay the accent
    assert f"QPushButton#link, QPushButton#moreLink, QPushButton#rowLink {{ background: transparent; border: none; color: {c('text2')};" in q
    assert f"a {{ color: {c('accent')}; text-decoration: none; }}" in tokens.css()


def test_a_state_is_coloured_as_well_as_shaped(qapp):
    """Decision 858: not started grey, in progress the accent, parked violet, closed green, in every recipe for a state's mark."""
    from libra.ui import state_menu, task_tile

    want = {"Not started": "text3", "In progress": "accent", "Parked": "parked", "Closed": "success"}
    for state, colour in want.items():
        assert task_tile.STATE_ICONS[state][1] == colour
        assert state_menu.MARKS[state][1] == colour
    assert f".st-cl {{ color: {tokens.colour('success')}; background-color: {tokens.colour('success_bg')}; }}" in tokens.css()


def test_popups_ask_windows_for_its_full_round_corners():
    from libra.ui import look

    assert (look.DWMWCP_ROUND, look.DWMWCP_ROUNDSMALL) == (2, 3)
