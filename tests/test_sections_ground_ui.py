"""Sections told apart (release 5.225, the design workspace's docs/mods/views-standard-plan.md, decisions 962 to 964 and
1003): a faint ground behind each section's head, in the heads' own colours, on Today (the side panel's bands, Now and the
folds; the browse window's Today view and the other lists' heads) and on the task page (its sections and the Notes heading,
in place of the hairline over Notes). Each head's ground is sampled from what's drawn: Medium's differs from a selected row's,
Now's heading stands 3 px off the current task's row, the band's dot keeps its colour, a lit head keeps its lit look, and a
head under the pointer shows the hover grey. Offscreen, over made-up sample data, in light and in dark."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame, QWidget  # noqa: E402

from docrepo import current, edits, priorities  # noqa: E402
from docrepo import wheels_config as wc  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import task_open, today_bins, today_panel, tokens  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import GROUND_ROLE, HEAD_ROLE, NOW_ROLE, ROW_INSET  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
#: Made-up priorities: two Medium tasks (so Medium's first row can be selected under its head), one Critical, one High.
RANKED = (("T000011", "medium"), ("T000019", "medium"), ("T000002", "critical"), ("T000008", "high"))
RIGGING = "T000012"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(params=["light", "dark"])
def theme(request, qapp):
    """Each test in both themes; the theme there was is put back after. The windows under test take the theme's sheet
    themselves (``browse``; the panel makes its own from the active theme): a sheet set on the application polishes every
    widget the run has left, which after a few hundred Qt tests takes minutes."""
    before = tokens.theme()
    tokens.use(request.param)
    yield request.param
    tokens.use(before)


@pytest.fixture
def browse(theme, sample_root, monkeypatch):
    conn, root, fs = sample_root
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    w = BrowseWindow(AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW), None)
    w.setStyleSheet(tokens.qss())  # the theme's sheet on this window alone (``theme``)
    w.menus = []
    w.show_browse()
    w.resize(1440, 900)
    yield w
    w.deleteLater()


@pytest.fixture
def panel(browse, monkeypatch):
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    p = today_panel.TodayPanel(browse.ctx, browse, SimpleNamespace(config=wc.WheelsConfig(wheels=())))
    p.open_panel()
    yield p
    p.close_panel()
    p.deleteLater()


def ranked_on_today(browse, now: tuple[str, ...] = ()) -> None:
    """The made-up priorities, each task on Today, and ``now`` on Now."""
    conn = browse.conn
    m = Model(conn)
    on = {a.subject for a in m.today_items() if a.subject}
    for k, (task_id, bucket) in enumerate(RANKED):
        priorities.place(conn, task_id, bucket, None, at=NOW, via="Test")
        if task_id not in on:
            edits.add_to_today(conn, browse.ctx.data_root, browse.ctx.fs, task_id, "", NOW.replace(minute=k))
    if now:
        if RIGGING not in on:
            edits.add_to_today(conn, browse.ctx.data_root, browse.ctx.fs, RIGGING, "", NOW.replace(minute=9))
        current.stop(conn)
        for task_id in now:
            current.put(conn, task_id, None)
    browse.refresh(render=False)


def wide(panel) -> None:
    panel.hover.open_wide()
    panel.refresh()
    panel._update_state()
    panel.list_lay.activate()
    panel.place_window(animate=False)
    QApplication.processEvents()


def picture(widget: QWidget) -> QImage:
    QApplication.processEvents()
    return widget.grab().toImage()


def at(image: QImage, x: int, y: int) -> str:
    return QColor(image.pixel(x, y)).name()


def colour(name: str) -> str:
    return QColor(tokens.colour(name)).name()


def run_between(image: QImage, x: int, top: int, first: str, second: str) -> int:
    """How many pixels down column ``x``, from ``top``, lie between the last of ``first`` and the first of ``second``."""
    y = top
    while at(image, x, y) != first:
        y += 1
    while at(image, x, y) == first:
        y += 1
    start = y
    while at(image, x, y) != second:
        y += 1
    return y - start


# ---- the side panel ----
def test_a_bands_head_lies_on_its_own_ground_its_dot_in_full(browse, panel):
    """Each band's head on a faint ground in its own hue (``head_critical``, ``head_high``, ``head_medium``), with the air above
    and below it the list's own white; the dot in the band's full colour."""
    ranked_on_today(browse)
    wide(panel)
    image = picture(panel)
    for band in ("critical", "high", "medium"):
        head = next(h for h in panel.heads if h.band == band and h.count)
        g = head.ground_rect()
        corner = head.mapTo(panel, QPoint(0, 0))
        right = corner.x() + g.right() - 20  # past the words, short of the round corner
        assert at(image, right, corner.y() + g.center().y()) == colour(today_bins.ground_of(band)) == colour(f"head_{band}")
        assert at(image, right, corner.y() + 1) == colour("content")  # the air above the ground
        assert at(image, right, corner.y() + head.height() - 2) == colour("content")  # and under it
        dot = corner + QPoint(10 + today_panel.DOT // 2, head.height() // 2)
        assert at(image, dot.x(), dot.y()) == today_bins.colour_of(band).name()


def test_a_lit_head_keeps_its_lit_look_over_the_ground(browse, panel):
    """In a drag the lit head has the drop's ground (``selected``) in place of its own; the others keep theirs."""
    ranked_on_today(browse)
    wide(panel)
    high = next(h for h in panel.heads if h.band == "high" and h.count)
    medium = next(h for h in panel.heads if h.band == "medium" and h.count)
    high.set_drop("Make it High", True, False, True)
    image = picture(panel)
    for head, ground in ((high, "selected"), (medium, "head_medium")):
        corner = head.mapTo(panel, QPoint(0, 0))
        x, y = corner.x() + head.width() // 2, corner.y() + head.height() // 2
        assert at(image, x, y) == colour(ground)


def test_nows_heading_stands_three_pixels_off_the_current_tasks_row(browse, panel):
    """Now's heading on the ``head`` ground, never ``now`` or ``selected``, and 3 px of the list's white between it and the
    current task's row under it (decision 1003's air), so the two never meet."""
    ranked_on_today(browse, now=(RIGGING,))
    wide(panel)
    head, row = panel.now_head, panel.now_row
    image = picture(panel)
    x = head.mapTo(panel, QPoint(head.width() - 20, 0)).x()
    top = head.mapTo(panel, QPoint(0, 0)).y()
    assert at(image, x, top + head.height() // 2) == colour("head") not in (colour("now"), colour("selected"))
    row_colour = at(image, x, row.mapTo(panel, QPoint(0, row.height() // 2)).y())
    assert row_colour != colour("head")
    assert run_between(image, x, top, colour("head"), row_colour) == tokens.HEAD_AIR


def test_a_fold_spans_the_list_on_the_ground_and_shows_the_hover_grey(browse, panel):
    """Due in the next 7 days' fold lies on the ``head`` ground across the list, and under the pointer has the hover grey."""
    ranked_on_today(browse)
    wide(panel)
    fold = next(w for w in panel.extras if w.objectName() == "tpFold")
    assert fold.width() >= panel.list_widget.width() - 12
    image = picture(fold)
    assert at(image, fold.width() - 20, fold.height() // 2) == colour("head")
    fold.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    fold.update()
    assert at(picture(fold), fold.width() - 20, fold.height() // 2) == colour("hover")


# ---- the browse window's Today view and lists ----
def test_in_the_today_view_medium_differs_from_a_selected_row_three_pixels_off_it(browse):
    """The Today view: each band's head on its own ground, inside the head's own row (every row the view's one height), and
    3 px of white between Medium's ground and its first row, selected, whose ground is the accent's tint."""
    ranked_on_today(browse)
    browse.set_view("today")
    browse.render_list()
    tree = browse.tree
    items = list(tree.items())
    i = next(k for k, it in enumerate(items) if (h := it.data(0, HEAD_ROLE)) is not None and h.tag == "medium")
    head, first = items[i], items[i + 1]
    tree.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    QApplication.processEvents()
    head_rect, row_rect = tree.visualItemRect(head), tree.visualItemRect(first)
    assert head_rect.height() == row_rect.height() == tokens.LIST_ROW and tree.uniformRowHeights()
    image = picture(tree.viewport())
    x = tree.viewport().width() - ROW_INSET - tokens.RADIUS_S - 1  # the grounds' straight part, past every row's words
    assert at(image, x, head_rect.center().y()) == colour("head_medium")
    assert at(image, x, row_rect.center().y()) == colour("selected") != colour("head_medium")
    assert run_between(image, x, head_rect.top(), colour("head_medium"), colour("selected")) == tokens.HEAD_AIR
    for band in ("critical", "high"):  # the others' in their own hue
        h = next(it for it in items if (hd := it.data(0, HEAD_ROLE)) is not None and hd.tag == band)
        assert at(image, x, tree.visualItemRect(h).center().y()) == colour(f"head_{band}")


def test_in_the_today_view_nows_heading_is_on_the_head_ground_off_the_current_row(browse):
    """Now's heading (its own HTML, in the accent) on the ``head`` ground, 3 px from the current task's ``now`` row."""
    ranked_on_today(browse, now=(RIGGING,))
    browse.set_view("today")
    browse.render_list()
    tree = browse.tree
    tree.setCurrentItem(None)
    QApplication.processEvents()
    head = next(it for it in tree.items() if it.data(0, GROUND_ROLE))
    row = next(it for it in tree.items() if it.data(0, NOW_ROLE))
    assert head.data(0, GROUND_ROLE) == "head" and row.parent() is head
    image = picture(tree.viewport())
    x = tree.viewport().width() - ROW_INSET - tokens.RADIUS_S - 1  # the grounds' straight part, past every row's words
    head_rect = tree.visualItemRect(head)
    assert at(image, x, head_rect.center().y()) == colour("head")
    assert at(image, x, tree.visualItemRect(row).center().y()) == colour("now")
    assert run_between(image, x, head_rect.top(), colour("head"), colour("now")) == tokens.HEAD_AIR


def test_a_lists_group_head_lies_on_the_head_ground(browse):
    """Every list's group heads (here Today's own "Today" and Due in the next 7 days) on the ``head`` ground, as one look."""
    ranked_on_today(browse)
    browse.set_view("today")
    browse.render_list()
    tree = browse.tree
    tree.setCurrentItem(None)
    QApplication.processEvents()
    image = picture(tree.viewport())
    x = tree.viewport().width() - ROW_INSET - tokens.RADIUS_S - 1  # the grounds' straight part, past every row's words
    plain = [it for it in tree.items() if (h := it.data(0, HEAD_ROLE)) is not None and not h.dot and not it.isHidden()]
    assert plain
    for it in plain:
        assert at(image, x, tree.visualItemRect(it).center().y()) == colour("head"), it.data(0, HEAD_ROLE).name


# ---- the task page ----
def test_the_task_pages_sections_and_notes_heading_lie_on_the_ground_with_no_hairline(browse):
    """Each section's head and the Notes heading on the ``head`` ground, from the pane's edge to the page's margin; no
    hairline over Notes (decision 963 amends 860), nor its rule in the style sheet."""
    browse.go_task("T000001")
    pane = browse.task_pane
    QApplication.processEvents()
    sections = [g for g in pane.header.groups.values() if g.isVisibleTo(pane)]
    assert sections
    for head in [*(g.head for g in sections), pane.head_ground]:
        image = picture(head)
        assert at(image, head.width() - 3, head.height() // 2) == colour("head"), head.objectName()
    assert pane.findChildren(QFrame, "notesRule") == [] and "notesRule" not in tokens.qss()
    margin = pane._margin
    assert pane.title.mapTo(pane.widget(), QPoint(0, 0)).x() == margin  # the heading's words on the page's edge, as before
    assert pane.head_ground.mapTo(pane.widget(), QPoint(0, 0)).x() == sections[0].head.mapTo(pane.widget(), QPoint(0, 0)).x()


def test_a_sections_head_under_the_pointer_shows_the_hover_grey(browse):
    """The head's own hover still shows on its ground: the section's button under the pointer is ``hover``."""
    browse.go_task("T000001")
    pane = browse.task_pane
    QApplication.processEvents()
    button = next(g for g in pane.header.groups.values() if g.isVisibleTo(pane)).button
    before = at(picture(button), button.width() - 3, button.height() // 2)
    button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    button.update()
    after = at(picture(button), button.width() - 3, button.height() // 2)
    assert after == colour("hover") != before
