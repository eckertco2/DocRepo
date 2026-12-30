"""Projects seen and found, drawn (release 5.221, the design workspace's docs/mods/project-plan.md, decisions 976, 977 and 988
to 992): a project's mark and its Semibold title in trees only, Choose projects with Space, Done and a hint, Projects only,
Ctrl+Down and Ctrl+Up, the Timeline's Not in a project row and its Focus on, and the workspace's chain. Offscreen, over
the made-up sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QStyleOptionViewItem  # noqa: E402

from docrepo import edits, project_lists, tasks, timeline  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import tokens  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import choose_projects  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE, LINE_ROLE, HtmlDelegate, Line  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
REACTOR, WALKTHROUGH, INSTALLATION, VENDOR, RIGGING, HOLIDAY = "T000001", "T000002", "T000008", "T000009", "T000012", "T000016"
BOOK = "T000019"  # Book the alignment contractor, under Installation


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root):
    conn, root, fs = sample_root
    w = BrowseWindow(AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW), None)
    w.menus = []
    w.said = []
    w.say = lambda text, error=False: w.said.append(text)
    w.show_browse()
    w.resize(1440, 900)
    w.set_view("tasks")
    QApplication.processEvents()
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    w.deleteLater()


def item(browse, task_id: str):
    return next(i for i in browse.tree.items() if i.data(0, KEY_ROLE) == ("task", task_id))


def line(browse, task_id: str) -> Line:
    return item(browse, task_id).data(0, LINE_ROLE)


def mark(browse, task_id: str, on: bool = True) -> None:
    tasks.set_project(browse.conn, task_id, on, at=NOW, via="test")
    browse.read_again()
    QApplication.processEvents()


def level(browse, name: str) -> QPushButton:
    """Collapse a level or Expand a level, as drawn now."""
    QApplication.processEvents()
    return next(b for b in browse.findChildren(QPushButton) if b.accessibleName() == name and b.isVisibleTo(browse))


def ticked(browse, task_id: str) -> bool | None:
    state = item(browse, task_id).data(0, Qt.ItemDataRole.CheckStateRole)
    return None if state is None else Qt.CheckState(state) == Qt.CheckState.Checked


# ---- the look (decision 977) ----
def test_a_projects_row_has_the_layers_and_a_semibold_title_everywhere(browse):
    reactor, installation = line(browse, REACTOR), line(browse, INSTALLATION)
    assert reactor.icon == "kind-project" and reactor.kind == "" and reactor.strong
    assert installation.kind == "kind-parent" and not installation.strong  # a parent: its branches, regular weight
    assert not line(browse, "T000006").strong  # a top-level task that isn't a project is regular too, as L2 had it
    delegate = browse.tree.itemDelegate()
    assert isinstance(delegate, HtmlDelegate)
    base = QFont(browse.tree.font())
    semibold = delegate._title_font(base, reactor)
    assert semibold.styleName().endswith("Semibold") or semibold.weight() == QFont.Weight.DemiBold
    assert delegate._title_font(base, installation) is base
    # On Today, a flat list, the same (release 5.340, decision 1660, amending 977's regular weight there).
    edits.add_to_today(browse.conn, browse.ctx.data_root, browse.ctx.fs, REACTOR, "", NOW)
    browse.read_again()
    browse.set_view("today")
    QApplication.processEvents()
    today = line(browse, REACTOR)
    assert today.icon == "kind-project" and today.strong and today.tint == "project"


# ---- Choose projects (decisions 988 and 989) ----
def test_choose_projects_boxes_space_and_done(browse):
    choose = next(b for b in browse.head.findChildren(QCheckBox) if b.text() == "Choose projects")
    choose.setChecked(True)
    QApplication.processEvents()
    assert browse.choosing and not browse.selecting
    assert ticked(browse, REACTOR) is True and ticked(browse, HOLIDAY) is True  # projects, with or without subtasks
    assert ticked(browse, INSTALLATION) is False  # a parent that could be one
    assert ticked(browse, RIGGING) is None and ticked(browse, "T000006") is None  # a single task, a routine one: no box
    assert any(isinstance(w, QPushButton) and w.text() == "Done" for w in browse.head.findChildren(QPushButton))
    # Space on the current row ticks it: the mark at once, and said.
    browse.tree.setFocus()
    browse.tree.setCurrentItem(item(browse, INSTALLATION))
    QTest.keyClick(browse.tree, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert browse.model().is_project(INSTALLATION) and ticked(browse, INSTALLATION) is True
    assert browse.said[-1] == "Made a project: Installation."
    browse.tree.setCurrentItem(item(browse, INSTALLATION))
    QTest.keyClick(browse.tree, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert not browse.model().is_project(INSTALLATION) and browse.said[-1] == "No longer a project: Installation."
    # Select turns it off; and Done leaves it.
    browse.set_selecting(True)
    assert not browse.choosing
    browse.set_selecting(False)
    choose_projects.set_choosing(browse, True)
    next(w for w in browse.head.findChildren(QPushButton) if w.text() == "Done").click()
    QApplication.processEvents()
    assert not browse.choosing and ticked(browse, REACTOR) is None


def test_a_tick_is_tied_to_its_window(qapp, monkeypatch):
    """The review of 5.221: the mark set just after a tick has the window as its context, so it can't come once the
    window has gone."""
    import shiboken6
    from PySide6.QtCore import QObject

    done = []
    monkeypatch.setattr(choose_projects, "_set_mark", lambda *args: done.append(args))
    gone = QObject()
    choose_projects.tick(gone, REACTOR, True)
    shiboken6.delete(gone)
    QApplication.processEvents()
    assert done == []
    kept = QObject()
    choose_projects.tick(kept, REACTOR, True)
    QApplication.processEvents()
    assert [args[1:] for args in done] == [(REACTOR, True)]


def test_a_hint_and_its_tooltip(browse):
    tasks.record(browse.conn, VENDOR, datetime(2026, 9, 1, 9, 0), "test", [tasks.Change("Current status", None, "Drawings asked for")])
    mark(browse, REACTOR, False)
    assert line(browse, REACTOR).hint == ""  # never in the plain tree
    choose_projects.set_choosing(browse, True)
    QApplication.processEvents()
    reactor = line(browse, REACTOR)
    assert reactor.hint == project_lists.HINT and not ticked(browse, REACTOR)
    assert reactor.hint_tip.startswith("Looks like a project: ") and "updates over 5 weeks" in reactor.hint_tip
    assert line(browse, WALKTHROUGH).hint == ""  # a project: its box ticked, no hint
    # Over the words, the tooltip is the reasons.
    delegate = browse.tree.itemDelegate()
    index = browse.tree.indexFromItem(item(browse, REACTOR), 0)
    option = QStyleOptionViewItem()
    row = browse.tree.visualRect(index)
    option.rect = QRect(row.left(), row.top(), 900, row.height())  # room for the words, as a wider pane has
    option.font = browse.tree.font()
    pad = browse.tree.cell_pad
    rect = QRect(option.rect.left() + pad, option.rect.top(), option.rect.width() - pad - 3, option.rect.height())
    _first, _two, _ticks, _icon, parts, _marks = delegate._layout(reactor, rect, option, index)
    box = next(b for part, _text, b in parts if part == "hint")
    assert delegate.line_tip(reactor, option, index, box.center()) == reactor.hint_tip


# ---- Projects only (decision 990) ----
def test_projects_only_nests_an_inner_project_under_its_outer_one(browse):
    mark(browse, INSTALLATION)
    only = next(b for b in browse.head.findChildren(QCheckBox) if b.text() == "Projects only")
    only.setChecked(True)
    QApplication.processEvents()
    keys = [k[1] for k in browse.tree.keys() if k and k[0] == "task"]
    assert keys == [REACTOR, INSTALLATION, WALKTHROUGH, HOLIDAY]  # parked and closed ones hidden, as the filters have it
    assert item(browse, INSTALLATION).parent() is item(browse, REACTOR)
    assert browse.head.count.text() == "4 projects"
    choose_projects.set_choosing(browse, True)  # off while choosing: every row back
    assert RIGGING in [k[1] for k in browse.tree.keys() if k and k[0] == "task"]


def test_projects_only_keeps_its_own_folds(browse):
    """The review of 5.221: Projects only folds by hand and by Collapse a level and Expand a level, open to start with,
    and the plain tree's folds stay as they were."""
    mark(browse, INSTALLATION)
    plain = set(browse.open)
    choose_projects.set_projects_only(browse, True)
    QApplication.processEvents()
    assert item(browse, REACTOR).isExpanded()  # open to start with
    item(browse, REACTOR).setExpanded(False)  # folded by hand: still folded when it's drawn again
    browse.render_list()
    assert not item(browse, REACTOR).isExpanded() and browse.open == plain
    level(browse, "Expand a level").click()
    assert item(browse, REACTOR).isExpanded() and browse.open == plain
    level(browse, "Collapse a level").click()
    assert not item(browse, REACTOR).isExpanded() and browse.open == plain
    choose_projects.set_projects_only(browse, False)  # the plain tree, as it was
    assert item(browse, REACTOR).isExpanded() == (REACTOR in plain)


def test_projects_only_with_none_to_show_says_how_to_make_one(browse):
    """The review of 5.221: not "every task is closed", but what makes a project, with Choose projects."""
    for x in (REACTOR, WALKTHROUGH, HOLIDAY):  # the open projects; the parked and closed ones are hidden
        tasks.set_project(browse.conn, x, False, at=NOW, via="test")
    browse.read_again()
    choose_projects.set_projects_only(browse, True)
    QApplication.processEvents()
    e = browse.tree._empty
    assert e is not None and not e.isHidden() and e.words.text() == choose_projects.NONE_WORDS
    assert e.button.text() == "Choose projects"
    e.button.click()
    QApplication.processEvents()
    assert browse.choosing and RIGGING in [k[1] for k in browse.tree.keys() if k and k[0] == "task"]


# ---- Ctrl+Down and Ctrl+Up (decision 991) ----
def test_ctrl_down_and_up_go_from_project_to_project(browse):
    mark(browse, INSTALLATION)
    browse.open.add(REACTOR)
    browse.render_list()
    browse.tree.setFocus()
    browse.tree.setCurrentItem(item(browse, REACTOR))

    def at() -> str:
        return browse.tree.currentItem().data(0, KEY_ROLE)[1]

    for want in (INSTALLATION, WALKTHROUGH, HOLIDAY, HOLIDAY):  # past the last, nothing moves
        QTest.keyClick(browse.tree, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
        assert at() == want
    assert browse.sel == ("task", HOLIDAY)  # as a click on it: its page beside
    for want in (WALKTHROUGH, INSTALLATION, REACTOR, REACTOR):
        QTest.keyClick(browse.tree, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
        assert at() == want
    # The number pad's arrows too, with NumLock off (the review of 5.221): past the routine rows a plain arrow stops on.
    pad = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.KeypadModifier
    browse.tree.setCurrentItem(item(browse, WALKTHROUGH))
    QTest.keyClick(browse.tree, Qt.Key.Key_Down, pad)
    assert at() == HOLIDAY
    QTest.keyClick(browse.tree, Qt.Key.Key_Up, pad)
    assert at() == WALKTHROUGH


# ---- the Timeline (decision 976) ----
def test_the_timelines_not_in_a_project_row(browse):
    browse.set_view("timeline")
    QApplication.processEvents()
    view = browse.timeline
    view._set("routine", True)
    rows = view.chart.rows
    assert [r.task for r in rows] == [REACTOR, WALKTHROUGH, timeline.NOT_IN_PROJECT]
    assert not view.chart.grab().isNull()  # it paints
    view._pick(timeline.NOT_IN_PROJECT)
    QTest.keyClick(view.chart, Qt.Key.Key_Return)  # Enter folds it open, as it has no task to open
    QApplication.processEvents()
    assert [r.task for r in view.chart.rows][-2:] == ["T000006", "T000010"]
    assert view.sel == timeline.NOT_IN_PROJECT and view.card_text is not None
    assert not view.chart.grab().isNull()
    # Focus on lists the projects first.
    assert [x for x, _ in view._focus_choices()][:3] == [REACTOR, WALKTHROUGH, HOLIDAY]


def test_the_capacity_cards_link_opens_not_in_a_project_by_the_first_chain(browse):
    """The review of 5.221: a task under a plain top-level task first and under a project second has its row in Not in
    a project, as the chart places it, so the card's link opens that fold, though the task has a project."""
    mark(browse, HOLIDAY, False)
    tasks.set_parents(browse.conn, BOOK, [HOLIDAY, INSTALLATION], at=NOW, via="test")
    browse.read_again()
    browse.set_view("timeline")
    QApplication.processEvents()
    view = browse.timeline
    assert view.model.home_of(BOOK) == REACTOR and timeline.NOT_IN_PROJECT not in view.open_ids
    view._card_task(BOOK)
    assert {timeline.NOT_IN_PROJECT, HOLIDAY} <= view.open_ids
    assert BOOK in [r.task for r in view.chart.rows] and view.sel == BOOK


# ---- the workspace's chain (decision 977) ----
def test_the_workspaces_chain_card_of_a_project_is_semibold(browse):
    workspace_ui.open_workspace(browse, RIGGING)
    QApplication.processEvents()
    cards = workspace_ui.opened(browse).chain.cards
    project, parent = cards[REACTOR].tile._font, cards[INSTALLATION].tile._font
    semibold = tokens.ui_font(semibold=True)
    assert (project.styleName(), project.weight()) == (semibold.styleName(), semibold.weight())
    assert (parent.styleName(), parent.weight()) != (semibold.styleName(), semibold.weight())
