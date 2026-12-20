"""The redesign's lane C, the pages (the design workspace's ``docs/mods/redesign-lane-c-plan.md``), driven offscreen over the
sample data and the workspace's made-up work. Release 5.185 (the task page and the workspace, decision 859): the status
card's commands as buttons, flat subtask rows, one left edge, and the workspace with no style sheet of its own, its labels
in sentence case, Dates in a panel of its own and the task page's card."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from docrepo import detail, edits  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import tokens  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_pane import PAGE_EDGE  # noqa: E402
from workspace_example import AT, make  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    """The browse window over the sample, with the workspace's made-up work: its crane task waits on Mike, and is on Today."""
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    edits.add_to_today(conn, root, fs, work.crane, "", AT)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    yield w, work
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def task_page(w, task_id: str):
    w.set_view("tasks")
    w.go_task(task_id)
    settle()
    return w.task_pane


def rule(sheet: str, selector: str) -> str:
    """The body of the last rule in ``sheet`` that begins with ``selector``."""
    found = re.findall(re.escape(selector) + r"\s*\{([^}]*)\}", sheet)
    assert found, selector
    return found[-1]


# ---- the task page ----
def test_the_status_cards_commands_are_buttons(setup):
    w, work = setup
    header = task_page(w, "T000008").header
    assert [b.text() for b in header.card.actions.buttons] == ["Log progress…"] and header.card.actions.isVisibleTo(header)
    assert "Log progress…" in header.text() and "Log progress…" not in header.card.body.toPlainText()
    asked: list[str] = []
    header.card.link.connect(asked.append)  # the status block's one signal (release 5.229, decision 1014)
    w.ctx.log_progress = lambda task_id, *a, **k: None  # what the address opens is test_log_progress_ui's
    header.card.actions.buttons[0].click()
    assert asked == ["progress:T000008"]
    waiting = task_page(w, work.crane).header  # it waits on Mike: Got it first
    assert [b.text() for b in waiting.card.actions.buttons] == ["Got it", "Log progress…"]


def test_subtask_rows_are_flat(setup):
    w, _ = setup
    parts = w.pages().task_parts("T000008", detail.PageState())
    assert parts["subtasks"].startswith(detail.ROWS)
    tile = rule(tokens.css(), ".tile")
    assert "border-top" in tile and "background-color" not in tile


def test_the_page_keeps_one_left_edge(setup):
    w, _ = setup
    pane = task_page(w, "T000008")
    w.split.setSizes([248, 900, 0])
    settle()
    inner = pane.widget()
    head = pane.header.head
    head_x = head.mapTo(inner, QPoint(round(head.document().documentMargin()), 0)).x() + head.viewportMargins().left()
    section = next(g for g in pane.header.groups.values() if g.isVisible())
    b = section.button
    words_x = b.mapTo(inner, QPoint(0, 0)).x() + b.iconSize().width() + 2 + 4  # the chevron, then the icon's gap and padding
    notes_x = pane.title.mapTo(inner, QPoint(0, 0)).x()
    assert pane._margin == PAGE_EDGE
    assert abs(notes_x - PAGE_EDGE) <= 1 and abs(head_x - PAGE_EDGE) <= 1, (head_x, notes_x)
    assert abs(words_x - PAGE_EDGE) <= 4, words_x  # the chevron hangs in the margin (HANG)


# ---- the workspace ----
def opened(w, task_id: str):
    workspace_ui.open_workspace(w, task_id)
    settle()
    return workspace_ui.opened(w)


def test_the_workspace_has_no_style_sheet_of_its_own(setup):
    w, work = setup
    ws = opened(w, work.crane)
    assert ws.styleSheet() == "" and "QFrame#wsChainCard" in tokens.qss()


def test_the_workspaces_labels_are_in_sentence_case(setup):
    w, work = setup
    ws = opened(w, work.crane)
    shouting = [lb.text() for lb in ws.findChildren(QLabel)
                if len(re.sub(r"[^A-Za-z]", "", lb.text())) > 3 and lb.text() == lb.text().upper() and "<" not in lb.text()]
    assert shouting == []
    assert "This task" in ws.chain.text() and "Up the chain" in ws.chain.captions() and "Subtasks" in ws.chain.captions()


def test_dates_has_a_frame_of_its_own(setup):
    w, work = setup
    ws = opened(w, work.crane)
    assert ws.dates.frame.objectName() == "wsDatesFrame"
    kinds = {r.kind: parts["kind"].property("kind") for r, parts in ws.dates.shown.values()}
    assert kinds.get("Key date", "") == "" and all(not p["when"].styleSheet() and not p["kind"].styleSheet() for _, p in ws.dates.shown.values())


def test_the_workspaces_card_has_the_task_pages_commands(setup):
    w, work = setup
    ws = opened(w, work.crane)
    assert [b.text() for b in ws.card.actions.buttons] == ["Got it", "Log progress…"]
    assert "Log progress…" in ws.text() and "Log progress…" not in ws.card.body.toPlainText()
    asked: list[str] = []
    ws.card.link.disconnect()
    ws.card.link.connect(asked.append)
    ws.card.actions.buttons[-1].click()
    assert asked == [f"progress:{work.crane}"]
    ws.card.link.disconnect()
    ws.card.link.connect(ws.on_link)
    ws.pick(work.project)  # a parent picked in the chain is read only: no commands
    settle()
    assert ws.card.actions.buttons == [] and not ws.card.actions.isVisibleTo(ws.card)


# ---- release 5.186 (the notes without a frame, decision 860) ----
def test_the_notes_have_no_frame(setup):
    w, _ = setup
    pane = task_page(w, "T000008")
    q = tokens.qss()
    assert "border: none" in rule(q, "QFrame#notesCard") and "accent" not in rule(q, 'QFrame#notesCard[typing="true"]')
    assert rule(q, 'QFrame#notesCard[typing="true"]') == rule(q, "QFrame#notesCard")  # the last rule for both: no edge either way
    assert pane.card.objectName() == "notesCard"
    pane.notes.focus_changed.emit(True)
    assert pane.card.property("typing") is True
    pane.notes.focus_changed.emit(False)


def notes_y(pane) -> int:
    return pane.notes.mapTo(pane.widget(), QPoint(0, 0)).y()


@pytest.mark.parametrize("narrow", [False, True])
def test_the_format_bar_keeps_its_room(setup, narrow):
    from PySide6.QtTest import QTest

    from docrepo.ui.task_pane import BAR_LINGER_MS

    from docrepo.ui import selection_bar

    w, _ = setup
    pane = task_page(w, "T000008")
    if narrow:
        w.resize(960, 700)
        w.split.setSizes([248, 2000, 0])  # the detail pane as narrow as it goes (test_real_look's)
    selection_bar.set_fixed_bars(True)  # Show the format bar (release 5.282, decision 1314): the bar as it was
    try:
        settle()
        assert pane.format_bar.sizePolicy().retainSizeWhenHidden() and pane.table_button.sizePolicy().retainSizeWhenHidden()
        assert pane.format_bar.isHidden()
        at_rest = notes_y(pane)
        pane.notes.focus_changed.emit(True)
        settle()
        assert not pane.format_bar.isHidden() and notes_y(pane) == at_rest
        pane.notes.focus_changed.emit(False)
        QTest.qWait(BAR_LINGER_MS + 100)
        settle()
        assert pane.format_bar.isHidden() and notes_y(pane) == at_rest
    finally:
        selection_bar.set_fixed_bars(False)


@pytest.mark.parametrize("narrow", [False, True])
def test_without_the_format_bar_only_the_table_button_keeps_its_room(setup, narrow):
    """Release 5.282 (decision 1314): Show the format bar off, as it starts, the format bar never shows and keeps no room;
    the table button still comes with the caret, its room kept, so the notes don't move."""
    from docrepo.ui import selection_bar

    w, _ = setup
    pane = task_page(w, "T000008")
    if narrow:
        w.resize(960, 700)
        w.split.setSizes([248, 2000, 0])
    settle()
    assert not selection_bar.fixed_bars() and not pane.fixed_bar and not pane.format_bar_action.isChecked()
    assert not pane.format_bar.sizePolicy().retainSizeWhenHidden() and pane.table_button.sizePolicy().retainSizeWhenHidden()
    at_rest = notes_y(pane)
    pane.notes.focus_changed.emit(True)
    settle()
    assert pane.format_bar.isHidden() and not pane.table_button.isHidden() and notes_y(pane) == at_rest
    assert pane.format_bar not in pane.bar_lines()


def test_clicking_the_bar_keeps_the_caret_in_the_notes(setup):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolButton

    from docrepo.ui import selection_bar

    w, _ = setup
    pane = task_page(w, "T000008")
    selection_bar.set_fixed_bars(True)  # the fixed bar, with Show the format bar (release 5.282)
    pane.notes.focus_changed.emit(True)
    settle()
    for b in pane.format_bar.findChildren(QToolButton):
        assert b.focusPolicy() == Qt.FocusPolicy.NoFocus, b.toolTip()
    assert pane.format_bar.focusProxy() is pane.notes and pane.table_button.focusProxy() is pane.notes
    w.activateWindow()
    pane.notes.setFocus()
    settle()
    if pane.notes.hasFocus():  # the offscreen platform gives a window the keyboard only sometimes
        bold = next(b for b in pane.format_bar.findChildren(QToolButton) if b.toolTip().startswith("Bold"))
        QTest.mouseClick(bold, Qt.MouseButton.LeftButton)
        assert pane.notes.hasFocus(), QApplication.focusWidget()
    selection_bar.set_fixed_bars(False)


def test_the_notes_words_start_on_the_pages_left_edge(setup):
    w, _ = setup
    pane = task_page(w, "T000008")
    w.split.setSizes([248, 900, 0])
    pane.set_outline_on(False)
    settle()
    inner = pane.widget()
    words = pane.notes.mapTo(inner, QPoint(pane.gutter(pane.notes), 0)).x()
    assert abs(words - pane.title.mapTo(inner, QPoint(0, 0)).x()) <= 1, words
    w.split.setSizes([248, 2000, 0])
    pane.set_outline_on(True)
    settle()
    if pane.outline_shown():
        assert abs(pane.outline_slot.mapTo(inner, QPoint(0, 0)).x() - PAGE_EDGE) <= 1


def test_a_day_is_a_small_grey_label(setup):
    from PySide6.QtGui import QFont

    from docrepo import notes_page

    w, _ = setup
    notes = task_page(w, "T000008").notes
    b, day, own = notes.document().begin(), None, None
    while b.isValid():
        if notes.kind(b) == "heading":
            if notes_page.day_of(b.text()) is not None:
                day = day or b
            else:
                own = own or b
        b = b.next()
    assert day is not None
    f = day.begin().fragment().charFormat()
    assert f.fontPointSize() == tokens.LABEL and f.fontWeight() == QFont.Weight.DemiBold
    assert f.foreground().color().name() == tokens.colour("text3")
    if own is not None:
        assert own.begin().fragment().charFormat().fontPointSize() != tokens.LABEL


def test_the_outline_is_a_gutter(setup):
    from PySide6.QtGui import QColor

    w, _ = setup
    w.apply_show_added(True)  # the sample's page has days for headings, which the quiet page doesn't list (release 5.201)
    pane = task_page(w, "T000008")
    assert "border-right" not in rule(tokens.qss(), "QFrame#outlineSlot")
    outline = pane.outline
    outline.rebuild()
    assert outline.count() > 0
    outline.set_current(outline.item(0).data(Qt_NUMBER()))
    outline.resize(200, 26 * outline.count())
    image = outline.grab().toImage()
    accent = QColor(tokens.colour("accent"))
    near = [(x, y) for y in range(0, image.height(), 2) for x in range(0, image.width(), 2)
            if abs(QColor(image.pixel(x, y)).red() - accent.red()) + abs(QColor(image.pixel(x, y)).green() - accent.green())
            + abs(QColor(image.pixel(x, y)).blue() - accent.blue()) < 30]
    assert near == []


def Qt_NUMBER():  # noqa: N802 - the outline's role for an entry's number
    from docrepo.ui.notes_outline import NUMBER

    return NUMBER


def test_the_task_pages_bar_leaves_no_menus_behind_when_drawn_again(setup):
    """Release 5.309 (decision 1492): the menus the bar's buttons open (More, Add to, Edit's and New T-mail's arrows) are
    their buttons', so drawing the page again ten times leaves as many menus and actions as one draw; each still opens
    from its button."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QMenu, QPushButton

    w, work = setup

    def count() -> tuple[int, int]:
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            settle()
        return len(w.findChildren(QMenu)), len(w.findChildren(QAction))

    task_page(w, work.crane)
    w.render_detail()
    before = count()
    for _ in range(10):
        w.render_detail()
    assert count() == before
    menus = [b.menu() for b in w.actions.findChildren(QPushButton) if b.menu() is not None]
    assert len(menus) >= 4 and all(m.parent() is not w and m.isWindow() for m in menus)
