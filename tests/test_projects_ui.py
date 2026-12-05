"""Projects in the browse window and the capture window (release 5.220, the design workspace's docs/mods/project-plan.md,
decisions 971, 972 and 974): Make it a project and Not a project on a tile's menu and a row's, Edit task's Project box,
``**project,``'s card and what it saves, and "Project" under a project's own title on its card. Offscreen, over the
made-up sample data, whose projects are its top-level work."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from docrepo import edits, preview, project_edits, quick  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import save_capture  # noqa: E402
from docrepo.ui import collections_ui, task_menus, task_preview  # noqa: E402
from docrepo.ui import task_tile as tile_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_forms import TaskEditDialog  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")
REACTOR, SAFETY, MEETING, RIGGING = "T000001", "T000006", "T000010", "T000012"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root):
    conn, root, fs = sample_root
    w = BrowseWindow(AppContext(conn, root, fs, SETTINGS, now=lambda: NOW), None)
    w.menus = []
    w.show_browse()
    QApplication.processEvents()
    yield w
    w.deleteLater()


def labels(menu: QMenu) -> list[str]:
    out = []
    for a in menu.actions():
        if a.isSeparator():
            continue
        out.append(a.text())
        if a.menu() is not None:
            out += labels(a.menu())
    return out


def enabled(menu: QMenu, text: str) -> bool:
    return next(a.isEnabled() for a in menu.actions() if a.text() == text)


# ---- the menus' lines (decision 971) ----
def test_a_tasks_menus_offer_make_it_a_project_and_a_projects_not_a_project(browse):
    menu = QMenu()
    tile_ui.fill_menu(browse, RIGGING, menu)
    assert project_edits.MAKE in labels(menu) and project_edits.UNMAKE not in labels(menu)
    menu = QMenu()
    tile_ui.fill_menu(browse, REACTOR, menu)
    assert project_edits.UNMAKE in labels(menu) and project_edits.MAKE not in labels(menu)
    menu = QMenu()
    task_menus.add_row_menus(browse, RIGGING, menu)
    assert project_edits.MAKE in labels(menu)


@pytest.mark.parametrize("task_id", [SAFETY, MEETING])
def test_a_routine_task_or_a_meeting_has_no_project_line(browse, task_id):
    menu = QMenu()
    tile_ui.fill_menu(browse, task_id, menu)
    assert project_edits.MAKE not in labels(menu) and project_edits.UNMAKE not in labels(menu)


def test_quick_tasks_line_is_greyed(browse):
    q = quick.ensure_parent(browse.conn, SETTINGS, NOW)
    menu = QMenu()
    collections_ui.add_kind_lines(browse, q, menu)
    assert labels(menu)[0] == project_edits.MAKE and not enabled(menu, project_edits.MAKE)


def test_make_it_a_project_and_back_from_the_menu(browse):
    assert collections_ui.run(browse, RIGGING, "project")
    assert browse.model().is_project(RIGGING) and "Rigging plan is a project." in browse.status.text()
    assert collections_ui.run(browse, RIGGING, "not_project")
    assert not browse.model().is_project(RIGGING) and "no longer a project" in browse.status.text()


# ---- Edit task's Project box (decisions 971 and 972) ----
def test_edit_task_sets_and_clears_it(browse):
    conn, root, fs = browse.conn, browse.ctx.data_root, browse.ctx.fs
    d = TaskEditDialog(None, Model(conn), RIGGING, [], [])
    try:
        assert not d.project.isChecked() and d.project.isEnabled() and d.project.toolTip() == TaskEditDialog.PROJECT_TIP
        assert "Will it finish?" in d.project.toolTip()
        d.project.setChecked(True)
        assert d.changed() and d.values()["project"] is True
        edits.edit_task(conn, root, fs, SETTINGS, RIGGING, NOW, **d.values())
    finally:
        d.deleteLater()
    m = Model(conn)
    assert m.is_project(RIGGING)
    d = TaskEditDialog(None, m, RIGGING, [], [])
    try:
        assert d.project.isChecked()
        d.project.setChecked(False)
        edits.edit_task(conn, root, fs, SETTINGS, RIGGING, NOW, **d.values())
    finally:
        d.deleteLater()
    assert not Model(conn).is_project(RIGGING)


def test_edit_tasks_box_is_off_for_a_meeting_or_a_routine_task(browse):
    m = Model(browse.conn)
    for task_id, why in ((MEETING, "A meeting can't be a project"), (SAFETY, "A routine task can't be a project")):
        d = TaskEditDialog(None, m, task_id, [], [])
        try:
            assert not d.project.isEnabled() and d.project.toolTip().startswith(why) and "project" not in d.values()
        finally:
            d.deleteLater()
    d = TaskEditDialog(None, m, MEETING, [], [])
    try:
        d.meeting.setChecked(False)
        d.recurrence.setCurrentIndex(0)
        assert d.project.isEnabled() and d.project.toolTip() == TaskEditDialog.PROJECT_TIP
        d.meeting.setChecked(True)
        assert not d.project.isEnabled()
    finally:
        d.deleteLater()


def test_a_projects_review_every_follows_settings(browse):
    m = Model(browse.conn)
    d = TaskEditDialog(None, m, REACTOR, [], [])
    try:
        assert d.review_every.itemText(0).startswith("As Settings has it") and "A project follows Settings" in d.review_every.toolTip()
    finally:
        d.deleteLater()
    d = TaskEditDialog(None, m, RIGGING, [], [])
    try:
        assert d.review_every.itemText(0) == "Not on its own"
    finally:
        d.deleteLater()


# ---- **project, (decision 971) ----
@pytest.fixture
def window(qapp, sample_root):
    conn, root, fs = sample_root
    w = CaptureWindow(AppContext(conn, root, fs, SETTINGS, notify=lambda t, m: None, now=lambda: NOW))
    w.show_capture()
    yield w
    QApplication.processEvents()
    w.hide()
    w.deleteLater()


def test_a_capture_with_the_operator_makes_a_project(window, sample_root):
    conn, root, fs = sample_root
    window.set_task(REACTOR)
    window.content.setPlainText("Scope agreed.\n**project, Fan gearbox replacement\n**project, **collection, Job aids")
    window.read_items()
    rows = window.item_cards.task_rows  # tasks are rows of the Tasks list (release 5.246), a project's with its mark
    assert [r.project for r in rows] == [True, True] and all(r.facts.startswith("Project") for r in rows)
    assert not rows[0].off and rows[1].off and rows[1].problem  # a collection can't be a project: Save skips it
    r = save_capture(conn, root, fs, SETTINGS, window.draft(), NOW)
    m = Model(conn)
    made = [m.task(m.captures[c].created_task) for c in r.items if m.captures[c].created_task]
    assert [(t.title, m.is_project(t.id), m.projects_of(t.id)) for t in made] == [("Fan gearbox replacement", True, [REACTOR])]


# ---- the card (decision 974) ----
def test_a_projects_own_card_says_project_under_its_title(qapp, sample_root):
    m = Model(sample_root[0])
    card = task_preview.PreviewCard()
    try:
        card.fill(preview.facts(m, REACTOR, NOW.date()), NOW.date())
        assert card.kind.isVisibleTo(card) and card.kind.text() == "Project" and card.kind.objectName() == "previewKind"
        assert "Project" not in [name for name, _w, _t in card.lines]  # nothing above it
        card.fill(preview.facts(m, RIGGING, NOW.date()), NOW.date())
        assert not card.kind.isVisibleTo(card) and ("Project", "Reactor impeller upgrade", "") in card.lines
    finally:
        card.deleteLater()
