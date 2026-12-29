"""The glossary lookup (release 5.172, the design workspace's glossaries plan, decisions 807 to 809), offscreen: the Browse
wheel's NE, the palettes and its hotkey; the popup on the list of glossaries, the last used first, or straight on the only
one; rows narrowing as words are typed, the tag first and bold, and how many places mention it; Enter copying the tag,
Ctrl+C the row and Ctrl+Enter opening the tag's page; Backspace back to the glossaries and Esc closing; and the Browse
wheel's NE added once to a file from before. Since release 5.215 (the design workspace's paths-glossaries-meetings plan,
decisions 928 to 931): typing searches every glossary, each row with its glossary's name, acting as its own glossary's
and remembering it; Down then Enter opens one glossary, and Backspace goes back to every glossary. Since release 5.239
(the design workspace's group-b-2026-12-03 plan, decisions 1052 to 1060): people searched too, drawn as people, "@" for
them alone and the People line that types it; it always opens over everything; Enter, Ctrl+E, Ctrl+Shift+C, Ctrl+C and
Ctrl+Enter on a person; the right-click menu of copies; a glossary searched only when named, and naming one first. The
glossaries are made up: P-204A, V-110 and Line 2 are nobody's plant; the people are the sample's."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QFontMetrics, QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import glossaries, hotkey, tagged  # noqa: E402
from docrepo import wheels_config as wc  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui import glossary_lookup as gl  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.palette import GLOSSARY_LOOKUP  # noqa: E402
from docrepo.ui.task_list import Words  # noqa: E402
from docrepo.ui.wheel_commands import REGISTRY, SPECS, icon_names  # noqa: E402

ICONS = icon_names()
NOW = datetime(2026, 11, 19, 9, 0)
COLUMNS = ("Line", "Tag No.", "Description", "Service")
ROWS = [
    ["Line 2", "P-204A", "Reactor feed pump A", "Feed"],
    ["Line 2", "P-204B", "Reactor feed pump B", "Feed"],
    ["Line 1", "V-110", "Knock-out drum", ""],
    ["Line 1", "E-301", "Overhead condenser", "Cooling"],
]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    settings = Settings(me="P001")
    settings.save(fs, root)
    return AppContext(conn, root, fs, settings, now=lambda: NOW)


def add(ctx, name: str, rows=ROWS, columns=COLUMNS, tag: int | None = 1) -> int:
    return glossaries.create(ctx.conn, name, columns, tag, rows, f"{name}.csv", NOW)


@pytest.fixture
def host(ctx):
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    given_back: list[bool] = []
    shown: list[tuple] = []
    app = types.SimpleNamespace(ctx=ctx, browse=browse, show_browse=lambda *a: shown.append(a),
                                wheels=types.SimpleNamespace(give_back=lambda: given_back.append(True)))
    h = gl.GlossaryLookup(app)
    h.given_back, h.shown = given_back, shown
    yield h
    QApplication.processEvents()
    for widget in (h.popup, h, browse, capture):
        widget.hide()
    for widget in (h, browse, capture):
        widget.deleteLater()
    QApplication.processEvents()


def open_it(h: gl.GlossaryLookup) -> gl.GlossaryPopup:
    h.open_it(QApplication.primaryScreen())
    return h.popup


def press(widget, key, text: str = "", mods=Qt.KeyboardModifier.NoModifier) -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, key, mods, text))


def type_in(p: gl.GlossaryPopup, text: str) -> None:
    p.search.setText(text)


def labels(p: gl.GlossaryPopup) -> list[str]:
    return [o.label for o in p.list.rows()]


def tags_listed(p: gl.GlossaryPopup) -> list[str]:
    return [o.value for o in p.list.rows() if not isinstance(o, Words)]


def open_one(p: gl.GlossaryPopup, name: str) -> None:
    """Down to the glossary called ``name`` in the empty box's list, then Enter: since release 5.239 the lookup always opens
    over everything, with People first, even with one glossary."""
    for _ in range(p.list.count()):
        press(p.search, Qt.Key.Key_Down)
        if p.list.current().label == name:
            break
    press(p.search, Qt.Key.Key_Return)
    assert p.glossary is not None and p.glossary.name == name


def ctrl(p: gl.GlossaryPopup, key, text: str = "", shift: bool = False) -> None:
    mods = Qt.KeyboardModifier.ControlModifier | (Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier)
    press(p.search, key, text, mods)


def said(label) -> str:
    """A line over or under the box, whole: one cut to the list's width keeps the whole in its tooltip (release 5.239). The
    offscreen platform's stand-in font is wider than Windows', so lines that fit there are cut here."""
    return label.toolTip() or label.text()


def test_a_line_wider_than_the_list_is_cut_and_whole_in_its_tooltip(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    whole = "Searched only when named: " + "A made-up glossary with a long name, " * 6
    p._say(p.note, whole)
    assert p.note.text() != whole and p.note.text().endswith("…") and p.note.toolTip() == whole
    assert QFontMetrics(p.note.font()).horizontalAdvance(p.note.text()) <= gl.LIST_MAX_W - 16
    p._say(p.note, "Short")
    assert p.note.text() == "Short" and p.note.toolTip() == ""


# ---- where it's reached (decision 808) ----
def test_the_browse_wheel_s_ne_the_palettes_and_its_hotkey_open_it(qapp, ctx, monkeypatch):
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    add(ctx, "Equipment")
    app = CaptureApp(qapp, ctx)
    try:
        slot = app.wheels.config.wheel("browse").slots["NE"]
        assert (slot.label, slot.icon, slot.command) == ("Glossary lookup", "tagged", "glossary.lookup")
        REGISTRY["glossary.lookup"].run(app, {})
        h = app.wheels._glossary_lookup
        assert h is not None and h.popup.isVisible() and h.popup.glossary is None  # over everything, even with one (5.239)
        h.popup.close()
        for window in (app.browse, app.window):
            names = [c.name for c in window.palette_commands()]
            assert GLOSSARY_LOOKUP in names and "Glossary lookup" in names, window  # its own row, and the wheel's slot
        app.wheels.snapshot = object()
        next(c for c in app.browse.palette_commands() if c.name == GLOSSARY_LOOKUP).run()
        assert app.wheels.snapshot is None and h.popup.isVisible()  # from Ctrl+K, Esc gives the keyboard to no other program
        h.popup.close()
        app.hotkey_actions[hotkey.HOTKEY_IDS["lookup_hotkey"]]()
        assert h.popup.isVisible()
        h.popup.close()
    finally:  # the app's minute timer would go on ticking into later tests
        app.timer.stop()
        for window in (app.wheels.window, app.window, app.browse, app.tray):
            window.hide()
        qapp.removeNativeEventFilter(app.filter)


# ---- the list of glossaries (decision 807) ----
def test_with_none_it_says_where_to_import_one(host, ctx):
    p = open_it(host)
    assert p.glossary is None and labels(p) == ["People", gl.NONE_YET]  # People first (release 5.239), then where to import
    p.close()
    ctx.conn.execute("UPDATE people SET status = 'retired'")  # no one active, and no glossary: nothing to look up
    p = open_it(host)
    assert labels(p) == [gl.NOTHING_YET] and said(p.note) == "" and p.search.placeholderText() == ""


def test_typing_searches_every_glossary_and_down_then_enter_opens_one(host, ctx):
    # Release 5.215 (decisions 928 and 929): typing searches every glossary; with the box empty, Down moves into the list
    # of glossaries, the last used first, and Enter or Tab opens one. Since release 5.239, People heads that list.
    add(ctx, "Acronyms", rows=[["HAZOP", "Hazard and operability study"]], columns=("Term", "Meaning"), tag=None)
    eq = add(ctx, "Equipment")
    add(ctx, "Instruments", rows=[["Line 1", "FT-101", "Feed flow", ""]])
    p = open_it(host)
    assert p.glossary is None and labels(p) == ["People", "Acronyms", "Equipment", "Instruments"]
    assert said(p.note) == gl.hint_list(p.listed, []) == ("Type to search · @ for people only · “Acronyms:” for one glossary · "
                                                           "Down, then Enter: pick one")
    assert p.search.placeholderText() == gl.SEARCH_ALL and p.list.currentRow() == -1  # none current until Down
    assert p.parts(p.list.rows()[0]) == ([("People", "text"), ("   ", "dot"), (gl.PEOPLE_WORDS, "grey")], "6 people")
    type_in(p, "line 1")
    assert p.glossary is None and tags_listed(p) == ["V-110", "E-301", "FT-101"] and said(p.note) == gl.HINT_ALL
    assert said(p.title) == "People and 3 glossaries · 3 rows"
    assert [p.parts(o)[1] for o in p.list.rows()] == ["Equipment", "Equipment", "Instruments"]  # each row's glossary
    type_in(p, "")
    assert labels(p) == ["People", "Acronyms", "Equipment", "Instruments"] and p.list.currentRow() == -1
    press(p.search, Qt.Key.Key_Return)  # none moved to: Enter waits for Down
    assert p.glossary is None and p.isVisible()
    for _ in range(3):  # People, Acronyms, Equipment
        press(p.search, Qt.Key.Key_Down)
    press(p.search, Qt.Key.Key_Return)
    assert p.glossary is not None and p.glossary.id == eq and p.search.text() == "" and said(p.note) == gl.HINT_ROWS
    assert p.search.placeholderText() == "Search Equipment: every word, any column"
    type_in(p, "line 1")
    assert tags_listed(p) == ["V-110", "E-301"]  # its rows alone
    assert ctx.settings.glossary_recent == [str(eq)]
    assert Settings.load(ctx.data_root).glossary_recent == [str(eq)]  # kept for the next time DocRepo starts
    p.close()
    p = open_it(host)
    assert labels(p) == ["People", "Equipment", "Acronyms", "Instruments"]
    press(p.search, Qt.Key.Key_Up)  # into the list from its end
    press(p.search, Qt.Key.Key_Tab)  # Tab opens one too
    assert p.glossary is not None and p.glossary.name == "Instruments"


def test_backspace_in_an_empty_box_goes_back_to_every_glossary_and_esc_closes(host, ctx):
    add(ctx, "Equipment")
    add(ctx, "Instruments", rows=[["Line 1", "FT-101", "Feed flow", ""]])
    p = open_it(host)
    press(p.search, Qt.Key.Key_Down)
    press(p.search, Qt.Key.Key_Down)  # past People (release 5.239)
    press(p.search, Qt.Key.Key_Return)
    assert p.glossary is not None and p.glossary.name == "Equipment"
    type_in(p, "p")
    press(p.search, Qt.Key.Key_Backspace)  # with words in the box, Backspace is the box's
    assert p.glossary is not None
    type_in(p, "")
    press(p.search, Qt.Key.Key_Backspace)
    assert p.glossary is None and labels(p)[:2] == ["People", "Equipment"] and p.search.placeholderText() == gl.SEARCH_ALL
    assert said(p.note) == gl.hint_list(p.listed, []) and p.list.currentRow() == -1
    type_in(p, "ft-101")
    assert tags_listed(p) == ["FT-101"]  # every glossary again
    press(p.search, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not p.isVisible() and host.given_back == [True]


# ---- every glossary at once (release 5.215, decisions 928 to 931) ----
INSTRUMENT_COLUMNS = ("Tag", "Instrument", "Area", "Range")
INSTRUMENTS = [["FT-101", "Flow transmitter on P-204A discharge", "Line 2", "0-50 m3/h"],
               ["PT-204", "Pressure transmitter", "Line 2", "0-16 bar"]]


def test_enter_on_a_row_of_another_glossary_copies_its_tag_and_remembers_it(host, ctx):
    add(ctx, "Equipment")
    ins = add(ctx, "Instruments", rows=INSTRUMENTS, columns=INSTRUMENT_COLUMNS, tag=0)
    p = open_it(host)
    type_in(p, "p-204a")
    assert [(o.value, p.parts(o)[1]) for o in p.list.rows()] == [("P-204A", "Equipment"), ("FT-101", "Instruments")]
    press(p.search, Qt.Key.Key_Down)
    press(p.search, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "FT-101"  # its own glossary's tag column, the first
    assert not p.isVisible() and host.given_back == [True]
    assert ctx.settings.glossary_recent == [str(ins)] and Settings.load(ctx.data_root).glossary_recent == [str(ins)]
    p = open_it(host)
    assert labels(p) == ["People", "Instruments", "Equipment"]  # People first, then the order follows use


def test_ctrl_c_and_a_click_over_every_glossary(host, ctx):
    eq = add(ctx, "Equipment")
    ins = add(ctx, "Instruments", rows=INSTRUMENTS, columns=INSTRUMENT_COLUMNS, tag=0)
    p = open_it(host)
    type_in(p, "pressure")
    press(p.search, Qt.Key.Key_C, "c", Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "PT-204\tPressure transmitter\tLine 2\t0-16 bar" and not p.isVisible()
    assert ctx.settings.glossary_recent == [str(ins)]
    p = open_it(host)
    type_in(p, "drum")
    p.list.picked.emit(p.list.rows()[0])  # a click
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "V-110" and ctx.settings.glossary_recent == [str(eq), str(ins)]


def test_every_glossary_s_rows_say_their_glossary_and_their_places(host, ctx):
    add(ctx, "Equipment")
    add(ctx, "Instruments", rows=INSTRUMENTS, columns=INSTRUMENT_COLUMNS, tag=0)
    tagged.add_label(ctx.conn, "P-204A", NOW, "Reactor feed pump A")
    save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(content="Seal faces for P-204A are late."), NOW)
    p = open_it(host)
    type_in(p, "p-204")
    rows = p.list.rows()
    assert [o.value for o in rows] == ["P-204A", "P-204B", "FT-101"]  # FT-101's row only mentions it, so it's last
    assert [p.parts(o)[1] for o in rows] == ["Equipment  ·  in 1 place", "Equipment", "Instruments"]
    assert p.parts(rows[2])[0][0] == ("FT-101", "bold")  # the instruments' tag, their first column, first and bold
    assert not p.grab().isNull()  # drawn
    press(p.search, Qt.Key.Key_Return, mods=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert not p.isVisible() and host.app.browse.sel == ("tagged", "P204A")


def test_every_glossary_lists_fifty_of_more_or_says_none_has_the_words(host, ctx):
    add(ctx, "Equipment")
    add(ctx, "Instruments", rows=[[f"FT-{n:03d}", "Flow transmitter", "Line 1", ""] for n in range(80)],
        columns=INSTRUMENT_COLUMNS, tag=0)
    p = open_it(host)
    type_in(p, "line 1")
    assert len(tags_listed(p)) == 50 and said(p.title) == "People and 2 glossaries · 50 of 82 rows"
    type_in(p, "nothing like it")
    assert isinstance(p.list.rows()[0], Words) and labels(p) == [gl.NO_MATCH.format(typed="nothing like it")]
    assert said(p.title) == "People and 2 glossaries · nothing found" and said(p.note) == gl.HINT_ALL
    press(p.search, Qt.Key.Key_Return)  # nothing to copy
    assert p.isVisible()


# ---- a glossary's rows (decision 807) ----
def test_the_rows_narrow_as_words_are_typed(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    open_one(p, "Equipment")  # the only one, opened from the list (release 5.239)
    assert tags_listed(p) == ["P-204A", "P-204B", "V-110", "E-301"] and said(p.title) == "Equipment · 4 rows"
    type_in(p, "feed pump")
    assert tags_listed(p) == ["P-204A", "P-204B"] and said(p.title) == "Equipment · 2 rows"
    type_in(p, "v110")
    assert tags_listed(p) == ["V-110"]
    parts, right = p.parts(p.list.rows()[0])
    assert parts[0] == ("V-110", "bold") and ("Knock-out drum", "text") in parts and right == ""
    type_in(p, "nothing like it")
    assert isinstance(p.list.rows()[0], Words) and "No row of Equipment" in labels(p)[0]


def test_a_tag_on_the_tag_list_says_how_often_it_is_mentioned(host, ctx):
    add(ctx, "Equipment")
    tagged.add_label(ctx.conn, "P-204A", NOW, "Reactor feed pump A")
    save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(content="Seal faces for P-204A are late."), NOW)
    p = open_it(host)
    open_one(p, "Equipment")
    type_in(p, "p-204")
    rows = p.list.rows()
    assert p.parts(rows[0])[1] == "in 1 place" and p.parts(rows[1])[1] == ""  # P-204B isn't on the tag list


def test_fifty_are_listed_of_more(host, ctx):
    add(ctx, "Instruments", rows=[["Line 1", f"FT-{n:03d}", "Flow transmitter", ""] for n in range(80)])
    p = open_it(host)
    open_one(p, "Instruments")
    type_in(p, "flow")
    assert len(tags_listed(p)) == 50 and said(p.title) == "Instruments · 50 of 80 rows"


# ---- Enter, Ctrl+C and Ctrl+Enter (decision 807) ----
def test_enter_copies_the_tag_and_closes_giving_the_keyboard_back(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    type_in(p, "drum")
    press(p.search, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "V-110" and not p.isVisible() and host.given_back == [True]


def test_with_no_tag_column_enter_copies_the_first_cell(host, ctx):
    add(ctx, "Acronyms", rows=[["HAZOP", "Hazard and operability study"], ["P&ID", "Piping and instrument diagram"]],
        columns=("Term", "Meaning"), tag=None)
    p = open_it(host)
    open_one(p, "Acronyms")
    assert said(p.note) == gl.HINT_NO_TAGS
    type_in(p, "piping")
    press(p.search, Qt.Key.Key_Enter)
    assert QGuiApplication.clipboard().text() == "P&ID"


def test_ctrl_c_copies_the_whole_row_tab_separated(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    type_in(p, "p-204b")
    press(p.search, Qt.Key.Key_C, "c", Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "Line 2\tP-204B\tReactor feed pump B\tFeed" and not p.isVisible()


def test_ctrl_enter_opens_the_tag_s_page_or_says_it_has_none(host, ctx):
    add(ctx, "Equipment")
    tagged.add_label(ctx.conn, "P-204A", NOW, "Reactor feed pump A")
    p = open_it(host)
    type_in(p, "p-204b")
    press(p.search, Qt.Key.Key_Return, mods=Qt.KeyboardModifier.ControlModifier)
    assert p.isVisible() and said(p.note) == "P-204B isn't on the tag list, so it has no page."
    type_in(p, "p-204a")
    press(p.search, Qt.Key.Key_Return, mods=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    browse = host.app.browse
    assert not p.isVisible() and browse.sel == ("tagged", "P204A") and host.shown == [()]
    assert host.given_back == []  # the browse tool has the keyboard now


def test_it_changes_nothing_in_docs_db(host, ctx):
    add(ctx, "Equipment")
    before = ctx.conn.total_changes
    p = open_it(host)
    for typed in ("p", "p-204", "feed pump", ""):
        type_in(p, typed)
    press(p.search, Qt.Key.Key_Return)
    QApplication.processEvents()
    add(ctx, "Instruments", rows=INSTRUMENTS, columns=INSTRUMENT_COLUMNS, tag=0)  # and over every glossary
    before = ctx.conn.total_changes
    p = open_it(host)
    for typed in ("p", "p-204", "feed pump", ""):
        type_in(p, typed)
    type_in(p, "pressure")
    press(p.search, Qt.Key.Key_Return)
    # Release 5.239: people, "@", a glossary named first, a right-click copy.
    p = open_it(host)
    for typed in ("@", "@to", "instruments: ft", "priya", ""):
        type_in(p, typed)
    type_in(p, "tom")
    menu = p.row_menu(p.list.rows()[0])
    next(a for a in menu.actions() if a.text().startswith("Copy role")).trigger()
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "Planner"
    assert ctx.conn.total_changes == before


# ---- people (release 5.239, decisions 1052 to 1055) ----
def test_a_first_name_lists_the_person_with_email_role_and_group(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    type_in(p, "mike")
    o = p.list.rows()[0]
    dot = gl.LookupDelegate.DOT
    assert o.value == "Mike Ortiz" and p.parts(o) == ([("Mike Ortiz", "bold"), (dot, "dot"), ("mike.ortiz@example.com", "text"),
                                                      (dot, "dot"), ("Millwright", "text"), (dot, "dot"), ("Maintenance", "text")], "People")
    assert said(p.title) == "People and Equipment · 1 person" and said(p.note) == gl.HINT_ALL
    assert not p.grab().isNull()  # drawn
    type_in(p, "todd")
    assert p.parts(p.list.rows()[0]) == ([("Todd", "bold")], "People")  # nothing empty drawn


def test_enter_copies_the_name_ctrl_e_the_email_ctrl_shift_c_both(host, ctx):
    for keys, want in ((lambda p: press(p.search, Qt.Key.Key_Return), "Priya Shah"),
                       (lambda p: ctrl(p, Qt.Key.Key_E, "e"), "priya.shah@example.com"),
                       (lambda p: ctrl(p, Qt.Key.Key_C, "C", shift=True), "Priya Shah <priya.shah@example.com>")):
        p = open_it(host)
        type_in(p, "priya")
        keys(p)
        QApplication.processEvents()
        assert QGuiApplication.clipboard().text() == want and not p.isVisible()
    assert host.given_back == [True] * 3 and ctx.settings.glossary_recent == []  # a person isn't a glossary


def test_a_person_with_no_email_says_so_and_stays(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    type_in(p, "todd")
    for shift in (False, True):
        ctrl(p, Qt.Key.Key_E if not shift else Qt.Key.Key_C, "", shift)
        assert p.isVisible() and said(p.note) == "Todd has no email in People."
    type_in(p, "drum")  # a glossary row: no email to copy
    ctrl(p, Qt.Key.Key_E, "e")
    assert p.isVisible() and said(p.note) == gl.EMAIL_ONLY
    ctrl(p, Qt.Key.Key_C, "C", shift=True)
    assert p.isVisible() and said(p.note) == gl.BOTH_ONLY


def test_ctrl_c_on_a_person_copies_their_row(host, ctx):
    p = open_it(host)
    type_in(p, "tom")
    ctrl(p, Qt.Key.Key_C, "c")
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "Tom Becker\ttom.becker@example.com\tPlanner\tMaintenance" and not p.isVisible()
    p = open_it(host)
    type_in(p, "todd")
    ctrl(p, Qt.Key.Key_C, "c")
    assert QGuiApplication.clipboard().text() == "Todd\t\t\t"  # empty cells kept, so a sheet keeps its columns


def test_ctrl_enter_on_a_person_opens_their_page(host, ctx):
    p = open_it(host)
    type_in(p, "mike")
    press(p.search, Qt.Key.Key_Return, mods=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    browse = host.app.browse
    assert not p.isVisible() and browse.view == "people" and browse.sel == ("person", "P004")
    assert host.shown == [()] and host.given_back == []


def test_at_lists_only_people_and_the_people_line_types_it(host, ctx):
    add(ctx, "Acronyms", rows=[["TO", "Turnover"]], columns=("Term", "Meaning"), tag=None)
    p = open_it(host)
    press(p.search, Qt.Key.Key_Down)  # onto People
    press(p.search, Qt.Key.Key_Return)
    assert p.search.text() == "@" and p.isVisible()
    assert tags_listed(p) == ["Me", "Mike Ortiz", "Priya Shah", "Todd", "Tom Becker", "Tyler Nguyen"]  # A to Z
    assert said(p.title) == "People · 6 people" and said(p.note) == gl.HINT_PEOPLE
    assert {p.parts(o)[1] for o in p.list.rows()} == {""}  # nothing after "@"
    type_in(p, "@to")
    assert tags_listed(p) == ["Todd", "Tom Becker"]  # and not the acronym TO
    type_in(p, "")
    p.list.picked.emit(p.list.rows()[0])  # a click on People
    assert p.search.text() == "@"


def test_backspace_goes_back_with_one_glossary_too(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    open_one(p, "Equipment")
    press(p.search, Qt.Key.Key_Backspace)
    assert p.glossary is None and labels(p) == ["People", "Equipment"]


def test_right_click_menu_copies_one_cell(host, ctx):
    long = "Reactor feed pump A, with its seal flush plan, its coupling guard and its baseplate grouted in 2025"
    add(ctx, "Equipment", rows=[["Line 2", "P-204A", long, "Feed"], *ROWS[1:]])
    add(ctx, "Acronyms", rows=[["P&ID", "Piping and instrument diagram"]], columns=("Term", "Meaning"), tag=None)
    p = open_it(host)
    type_in(p, "p-204a")
    menu = p.row_menu(p.list.rows()[0])
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts[0] == "Copy Tag No.: P-204A\tEnter"  # the tag first, Enter's
    assert texts[1:3] == ["Copy Line: Line 2", f"Copy Description: {long[:57]}…"]  # then the sheet's order, a long cell cut
    assert texts[3:] == ["Copy Service: Feed", "Copy the row\tCtrl+C"]  # P-204A isn't on the tag list: no page
    assert menu.actions()[4].isSeparator()
    next(a for a in menu.actions() if a.text().startswith("Copy Description")).trigger()
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == long and not p.isVisible()  # copied whole, and closed
    menu.deleteLater()
    p = open_it(host)
    type_in(p, "piping")
    menu = p.row_menu(p.list.rows()[0])
    assert menu.actions()[0].text() == "Copy Term: P&&ID\tEnter"  # "&" doubled, or Qt would underline the next letter
    menu.deleteLater()


def test_a_person_s_menu(host, ctx):
    p = open_it(host)
    type_in(p, "todd")
    todd = [a.text() for a in p.row_menu(p.list.rows()[0]).actions() if not a.isSeparator()]
    assert todd == ["Copy name: Todd\tEnter", "Copy the row\tCtrl+C", "Open their page\tCtrl+Enter"]  # no email lines
    type_in(p, "priya")
    priya = [a.text() for a in p.row_menu(p.list.rows()[0]).actions() if not a.isSeparator()]
    assert priya == ["Copy name: Priya Shah\tEnter", "Copy email: priya.shah@example.com\tCtrl+E",
                     "Copy name and email\tCtrl+Shift+C", "Copy role: Reliability engineer", "Copy group: Engineering",
                     "Copy the row\tCtrl+C", "Open their page\tCtrl+Enter"]
    type_in(p, "")
    assert p.row_menu(p.list.rows()[0]) is None and not p.has_menu(p.list.rows()[0])  # the People line has none


def test_the_menu_key_opens_it_on_the_current_row(host, ctx, monkeypatch):
    shown: list[str] = []
    p = open_it(host)
    monkeypatch.setattr(p, "show_menu", lambda o, at: shown.append(o.ref))
    press(p.search, Qt.Key.Key_Menu)  # over the list of people and glossaries: no menu
    assert shown == []
    type_in(p, "maintenance")
    press(p.search, Qt.Key.Key_Down)  # Mike Ortiz, then Tom Becker
    press(p.search, Qt.Key.Key_Menu)
    press(p.search, Qt.Key.Key_F10, mods=Qt.KeyboardModifier.ShiftModifier)
    assert shown == ["p:P003", "p:P003"]
    rect = p.list.visualItemRect(p.list.item(0))
    QApplication.sendEvent(p.list.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, rect.center(),
                                                                p.list.viewport().mapToGlobal(rect.center())))
    assert shown[-1] == "p:P004" and p.list.currentRow() == 0  # a right-click makes its row current


# ---- a glossary searched only when named (release 5.239, decisions 1056 to 1058) ----
def test_a_glossary_only_when_named_is_marked_and_left_out(host, ctx):
    add(ctx, "Equipment")
    ins = add(ctx, "Instruments", rows=INSTRUMENTS, columns=INSTRUMENT_COLUMNS, tag=0)
    ctx.settings.glossary_named_only = [str(ins)]
    p = open_it(host)
    line = next(o for o in p.list.rows() if o.label == "Instruments")
    assert p.parts(line)[1] == "2 rows · only when named" and "“Instruments:” for one glossary" in said(p.note)
    type_in(p, "ft-101")
    assert labels(p) == [gl.NO_MATCH.format(typed="ft-101")] and said(p.title) == "People and 1 of 2 glossaries · nothing found"
    assert said(p.note) == "Searched only when named: Instruments. Type “Instruments:” and the words to search it."
    type_in(p, "Instruments: ft-101")
    assert tags_listed(p) == ["FT-101"] and said(p.title) == "Instruments · 1 row" and said(p.note) == gl.HINT_NAMED
    assert p.parts(p.list.rows()[0])[1] == ""  # its places only, not its glossary's name
    type_in(p, "instr: pressure")
    assert tags_listed(p) == ["PT-204"]
    type_in(p, "valves: p-204")
    assert labels(p) == ["No glossary is called “valves”, and nothing has every word of “valves: p-204”."]
    type_in(p, "Instruments: nothing like it")
    assert labels(p) == ["No row of Instruments has every word of “nothing like it”."]


def test_a_copy_from_a_named_glossary_remembers_it(host, ctx):
    add(ctx, "Equipment")
    ins = add(ctx, "Instruments", rows=INSTRUMENTS, columns=INSTRUMENT_COLUMNS, tag=0)
    p = open_it(host)
    type_in(p, "instruments: pt-204")
    press(p.search, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert QGuiApplication.clipboard().text() == "PT-204" and ctx.settings.glossary_recent == [str(ins)]


# ---- the Browse wheel's NE (decision 808) ----
OLD_BROWSE = wc._OLD_BROWSE_END.replace("{nl}", "\n")
NEW_BROWSE = wc._LOOKUP_END.replace("{nl}", "\n")


def test_the_default_has_the_lookup_on_the_browse_wheel_s_ne():
    slot = wc.parse(wc.DEFAULT_TEXT, SPECS, ICONS).wheel("browse").slots["NE"]
    assert (slot.label, slot.icon, slot.command) == ("Glossary lookup", "tagged", "glossary.lookup")


def test_a_file_from_before_gets_the_lookup_once(data_root, fs):
    old = wc.DEFAULT_TEXT.replace(NEW_BROWSE, OLD_BROWSE)
    assert "glossary.lookup" not in old and wc.lookup_slot(old) == wc.DEFAULT_TEXT
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    path.write_bytes(("// mine\n" + old).encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == "// mine\n" + wc.DEFAULT_TEXT
    assert wc.load(data_root, SPECS, ICONS).wheel("browse").slots["NE"].command == "glossary.lookup"
    path.write_bytes(old.replace("\n", "\r\n").encode("utf-8"))  # Windows' line endings stay
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT.replace("\n", "\r\n")
    assert wc.lookup_slot(wc.DEFAULT_TEXT) == wc.DEFAULT_TEXT  # once is enough


def test_a_browse_wheel_you_changed_or_whose_ne_is_taken_stays(data_root, fs):
    old = wc.DEFAULT_TEXT.replace(NEW_BROWSE, OLD_BROWSE)
    taken = old.replace('"N": { "label": "Task tree"', '"NE": { "label": "Mine", "icon": "tasks", "command": "capture.pin" },\n        "N": { "label": "Task tree"')
    assert wc.parse(taken, SPECS, ICONS).wheel("browse").slots["NE"].label == "Mine"
    relabelled = old.replace('"label": "Search everything"', '"label": "Everything"')
    named = old.replace("// search.files:", "// glossary.lookup is on my Execution wheel. search.files:")
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    for mine in (taken, relabelled, named, "{ not json"):
        assert wc.lookup_slot(mine) == mine
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == mine


# ---- the current row, column by column (release 5.321, decision 1585) ----
def test_the_current_row_is_shown_column_by_column_and_follows_the_arrows(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    assert p.detail.isHidden()  # over the list of people and glossaries there's no row
    type_in(p, "pump")
    first = dict(p.detail.pairs)
    assert p.detail.isVisible() and first == dict(zip(COLUMNS, ROWS[[r[1] for r in ROWS].index(first["Tag No."])], strict=True))
    tall = p.detail.height()
    press(p.search, Qt.Key.Key_Down)
    second = dict(p.detail.pairs)
    assert {first["Tag No."], second["Tag No."]} == {"P-204A", "P-204B"} and p.detail.height() >= tall
    type_in(p, "v-110")
    assert p.detail.pairs == [("Line", "Line 1"), ("Tag No.", "V-110"), ("Description", "Knock-out drum")]  # no Service: blank
    assert p.detail.verticalScrollBar().maximum() == 0  # all of it there, with no scroll bar
    type_in(p, "nothing has this")
    assert p.detail.isHidden() and not p.detail.pairs
    type_in(p, "")
    assert p.detail.isHidden()


def test_a_person_is_shown_the_same_way_and_the_keys_do_what_they_did(host, ctx):
    add(ctx, "Equipment")
    p = open_it(host)
    type_in(p, "@")
    who = p.list.current()
    assert dict(p.detail.pairs)["Name"] == who.value and all(v for _n, v in p.detail.pairs)
    type_in(p, "v-110")
    ctrl(p, Qt.Key.Key_C)
    assert QGuiApplication.clipboard().text() == "Line 1\tV-110\tKnock-out drum\t" and not p.isVisible()
    p = open_it(host)
    type_in(p, "v-110")
    press(p.search, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == "V-110"


def test_a_long_row_scrolls_under_the_results(host, ctx):
    columns = ["Tag", *[f"Made-up column {n}" for n in range(30)]]
    add(ctx, "Wide", [["P-900", *[f"value {n}" for n in range(30)]]], columns, 0)
    p = open_it(host)
    type_in(p, "p-900")
    bar = p.detail.verticalScrollBar()
    assert p.detail.height() <= p.detail.most and bar.maximum() > 0 and bar.value() == 0
    press(p.search, Qt.Key.Key_PageDown)
    assert bar.value() > 0 and p.search.text() == "p-900"
    assert p.detail.focusPolicy() == Qt.FocusPolicy.NoFocus  # the box keeps the keyboard
