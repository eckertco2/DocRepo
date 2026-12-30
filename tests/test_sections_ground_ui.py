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
from docrepo.ui.tree_view import GROUND_ROLE, HEAD_ROLE, NOW_ROLE, ROW_INSET, ZONE_AIR, ZONE_INSET  # noqa: E402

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
def test_a_band_is_one_zone_its_head_and_rows_on_its_ground(browse, panel):
    """Release 5.340 (decision 1662, amending 1003): each band's head and rows lie on one faint ground in its own hue, with the
    list's own white between two zones; the dot keeps the band's full colour, and the name is in the band's ink."""
    ranked_on_today(browse)
    wide(panel)
    image = picture(panel.list_widget)
    zones = panel.list_widget.zones()
    assert [h.band for h, _ in zones][:3] == ["critical", "high", "medium"]
    for (head, box), (_, below) in zip(zones, zones[1:], strict=False):
        ground = colour(today_bins.ground_of(head.band))
        x = box.right() - 1  # past the rows' own right edge
        assert at(image, x, box.center().y()) == ground and at(image, box.center().x(), box.bottom() - 1) == ground
        rows = [r for half in panel.band_rows[head.band] for r in half]
        assert rows and all(box.contains(r.geometry()) for r in rows)
        assert below.top() - box.bottom() - 1 >= 6 and at(image, x, box.bottom() + 3) == colour("content")
        dot = head.pos() + QPoint(10 + today_panel.DOT // 2, head.ground_rect().center().y())
        assert at(image, dot.x(), dot.y()) == today_bins.colour_of(head.band).name()


def test_a_lit_zone_has_the_drops_ground(browse, panel):
    """In a drag the lit band's zone has the drop's ground (``selected``) in place of its own; the others keep theirs."""
    ranked_on_today(browse)
    wide(panel)
    high = next(h for h in panel.heads if h.band == "high" and h.count)
    high.set_drop("Make it High", True, False, True)
    image = picture(panel.list_widget)
    for head, box in panel.list_widget.zones():
        assert at(image, box.right() - 1, box.center().y()) == colour("selected" if head is high else today_bins.ground_of(head.band))


def test_a_project_on_today_is_teal_and_the_selection_wins(browse, panel):
    """Release 5.340 (decision 1660): a project's row has its tint, on its zone; selected, the selection's ground."""
    ranked_on_today(browse)
    browse.conn.execute("UPDATE tasks SET project = 1 WHERE id = 'T000008'")
    browse.conn.commit()
    browse.read_again()
    wide(panel)
    row = next(r for r in panel.rows if r.task_id == "T000008")
    assert row.property("tint") == "project"
    assert at(picture(row), row.width() - 3, row.height() // 2) == colour("project_bg")
    panel.select(row)
    assert at(picture(row), row.width() - 3, row.height() // 2) == colour("selected")


def test_nows_heading_and_the_folds_have_no_ground_of_their_own(browse, panel):
    """Release 5.340 (decision 1662): the grounds are the zones'; a fold still shows the hover grey under the pointer."""
    ranked_on_today(browse, now=(RIGGING,))
    wide(panel)
    head = panel.now_head
    where = head.mapTo(panel, QPoint(head.width() - 20, head.height() // 2))
    assert at(picture(panel), where.x(), where.y()) == colour("content")
    fold = next(w for w in panel.extras if w.objectName() == "tpFold")
    assert fold.width() >= panel.list_widget.width() - 12
    fold.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    fold.update()
    assert at(picture(fold), fold.width() - 20, fold.height() // 2) == colour("hover")


# ---- the browse window's Today view and lists ----
def test_in_the_today_view_a_band_is_one_zone(browse):
    """The Today view: each band's head and rows on one ground, every row the view's one height, white between two zones; a
    selected row keeps its own ground, off Medium's."""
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
    edge = tree.viewport().width() - ZONE_INSET - 2  # the zone's own edge, past every row's ground
    x = tree.viewport().width() - ROW_INSET - tokens.RADIUS_S - 1  # the grounds' straight part, past every row's words
    assert at(image, x, head_rect.bottom() - 4) == at(image, edge, row_rect.center().y()) == colour("head_medium")
    assert at(image, x, row_rect.center().y()) == colour("selected") != colour("head_medium")
    assert at(image, x, head_rect.top() + ZONE_AIR // 2) == colour("content")  # the white between it and the zone over it
    last = items[i + 2]  # the zone's last row is drawn whole: its bottom, in the next row, isn't painted over it
    tree.setCurrentItem(last, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    after = picture(tree.viewport())
    assert at(after, x, tree.visualItemRect(last).center().y()) == colour("selected")
    for band in ("critical", "high"):  # the others' in their own hue
        h = next(it for it in items if (hd := it.data(0, HEAD_ROLE)) is not None and hd.tag == band)
        assert at(image, x, tree.visualItemRect(h).bottom() - 4) == colour(f"head_{band}")


def test_lines_run_down_the_tree_from_a_project_to_its_rows(browse):
    """Release 5.340 (decision 1663): one thin line from a row's symbol down to the middle of its last row, a project's in its
    teal, and none on a row with nothing open under it."""
    browse.conn.execute("UPDATE tasks SET project = 1 WHERE id = 'T000001'")
    browse.conn.commit()
    browse.read_again()
    browse.set_view("tasks")
    browse.tree.expandAll()
    QApplication.processEvents()
    tree = browse.tree
    top = next(i for i in tree.items() if tree.row_tint(i) == "project" and i.childCount())
    index = tree.indexFromItem(top)
    own = tree.tree_lines(tree.visualRect(index), index)
    assert len(own) == 1 and own[0][3] == "project_line"
    last = next(top.child(n) for n in reversed(range(top.childCount())) if not top.child(n).isHidden())
    for child in (top.child(0), last):
        rect = tree.visualItemRect(child)
        up = next(g for g in tree.tree_lines(rect, tree.indexFromItem(child)) if g[3] == "project_line")
        assert up[0] == own[0][0] and up[1] == rect.top()
        assert up[2] == (rect.center().y() if child is last else rect.bottom())
    image = picture(tree.viewport())
    rect = tree.visualItemRect(top.child(0))
    assert at(image, own[0][0], rect.top() + 4) == colour("project_line")
    top.setCheckState(0, Qt.CheckState.Unchecked)  # with a tick box the line stays, clear of the circles of the rows below
    assert tree.tree_lines(tree.visualRect(index), index)[0][0] == own[0][0]
    top.setData(0, Qt.ItemDataRole.CheckStateRole, None)
    tree.collapseItem(top)
    assert tree.tree_lines(tree.visualRect(index), index) == []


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
    """Every list's group heads (here Today's own "Today" and Next 7 days) on the ``head`` ground, as one look."""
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
