"""Rows of chips (release 5.330, decisions 1620 and 1621): what a click and a Ctrl+click leave ticked; Activity's What
and the Meetings view's Processing as rows, by the mouse and by keys, the keyboard kept on its chip as the view is drawn again; the words when they hide
everything; and wrapping, never cut, in a narrow pane."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from test_meeting_activity_ui import browse, meeting_rows, menus, qapp, w  # noqa: E402, F401 - fixtures

from docrepo import activity  # noqa: E402
from docrepo import meeting_state as ms  # noqa: E402
from docrepo.ui.pick_chips import EVERYTHING, PickChips, picked_after  # noqa: E402

ORDER = ["a", "b", "c"]
CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.mark.parametrize(("picked", "key", "add", "after"), [
    ([], "b", False, ["b"]), (["b"], "b", False, []), (["a", "b"], "b", False, ["b"]), (["a"], "b", False, ["b"]),
    ([], "b", True, ["b"]), (["b"], "a", True, ["a", "b"]), (["a", "b"], "a", True, ["b"]), (["b"], "b", True, []),
    (["a", "b"], EVERYTHING, False, []), (["a"], EVERYTHING, True, [])])
def test_what_a_click_leaves_ticked(picked, key, add, after):
    assert picked_after(picked, key, add, ORDER) == after


def row(b, name: str) -> PickChips:
    return next(r for r in b.head.pick_rows() if r.name == name)


def ticked(r: PickChips) -> list[str]:
    return [k for k, c in r.chips.items() if c.isChecked()]


def click(b, name: str, key: str, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.mouseClick(row(b, name).chips[key], Qt.MouseButton.LeftButton, mods)
    QApplication.processEvents()


def test_whats_chips_in_activity(browse):  # noqa: F811
    r = row(browse, "What")
    assert [c.text() for c in r.chips.values()] == ["All", *(words for _k, words in activity.KINDS)] and ticked(r) == [EVERYTHING]
    click(browse, "What", "note")
    assert browse.act["kinds"] == ["note"] and ticked(row(browse, "What")) == ["note"]
    click(browse, "What", "update", CTRL)
    assert browse.act["kinds"] == ["update", "note"]  # the kinds' own order
    click(browse, "What", "note", CTRL)
    assert browse.act["kinds"] == ["update"]
    click(browse, "What", "update")  # the only one ticked: everything
    assert browse.act["kinds"] == [] and ticked(row(browse, "What")) == [EVERYTHING]


def test_processing_is_a_menu_in_activity_and_goes_with_meetings(browse):  # noqa: F811
    """Its chips are the Meetings view's alone (decision 1621 as amended)."""
    wm = browse.w
    click(browse, "What", "meeting")
    assert [r.name for r in browse.head.pick_rows()] == ["What"] and any("Processing" in x for x in menus(browse))
    browse._set_act("processing", [ms.READY])
    assert set(meeting_rows(browse)) == {wm.meeting}
    click(browse, "What", "note")
    assert browse.act["processing"] == [] and not any("Processing" in x for x in menus(browse))


def test_the_meetings_views_processing_chips(browse):  # noqa: F811
    wm = browse.w
    browse.set_view("meetings")
    click(browse, "Processing", ms.READY)
    assert set(meeting_rows(browse)) == {wm.meeting}
    # its own picks don't change its numbers
    assert row(browse, "Processing").chips[ms.NO_TRANSCRIPT].text() == "No transcript 1"
    click(browse, "Processing", ms.NO_TRANSCRIPT, CTRL)
    assert set(meeting_rows(browse)) == {wm.meeting, wm.notes_only}


def test_filters_that_hide_everything_say_so_and_clear(browse):  # noqa: F811
    click(browse, "What", "meeting")
    browse._set_act("processing", [ms.PACKED_OUT])
    empty = browse.tree._empty.empty
    assert empty.words == "Nothing here matches the filters." and empty.button == "Clear filters"
    empty.action()
    assert browse.act["kinds"] == [] and browse.act["processing"] == []


def test_by_keys_and_the_keyboard_stays_on_its_chip(browse):  # noqa: F811
    browse.head.setFixedWidth(900)  # every chip in sight
    QApplication.processEvents()
    r = row(browse, "What")
    assert [k for k, c in r.chips.items() if c.focusPolicy() & Qt.FocusPolicy.TabFocus] == [EVERYTHING]  # one Tab stop
    r.chips[EVERYTHING].setFocus()
    QTest.keyClick(r.chips[EVERYTHING], Qt.Key.Key_Right)
    assert r.focused() == "capture"
    QTest.keyClick(r.chips["capture"], Qt.Key.Key_Space)
    QApplication.processEvents()
    now = row(browse, "What")
    assert now is not r and browse.act["kinds"] == ["capture"] and now.focused() == "capture"
    QTest.keyClick(now.chips["capture"], Qt.Key.Key_End)
    assert now.focused() == activity.KINDS[-1][0] == "meeting"
    QTest.keyClick(now.chips["meeting"], Qt.Key.Key_Space, CTRL)
    QApplication.processEvents()
    assert browse.act["kinds"] == ["capture", "meeting"] and row(browse, "What").focused() == "meeting"
    QTest.keyClick(row(browse, "What").chips["meeting"], Qt.Key.Key_Home)
    QTest.keyClick(row(browse, "What").chips[EVERYTHING], Qt.Key.Key_Return)
    assert browse.act["kinds"] == []


def test_a_click_leaves_the_keyboard_where_it_was(browse):  # noqa: F811
    browse.tree.setFocus()
    click(browse, "What", "note")
    assert row(browse, "What").focused() is None


def test_in_a_narrow_pane_the_chips_wrap_and_none_is_cut(browse):  # noqa: F811
    click(browse, "What", "meeting")
    browse.head.setFixedWidth(520)
    for _ in range(4):
        QApplication.processEvents()
    for r in browse.head.pick_rows():
        assert not r.folded()
        at = [c.geometry() for c in r.chips.values()]
        assert all(g.right() < r.width() and g.bottom() <= r.height() for g in at), r.name
        assert len({g.top() for g in at}) > 1 and all(c.width() >= c.sizeHint().width() for c in r.chips.values())
        assert r.mapTo(browse.head, QPoint(r.width(), 0)).x() <= browse.head.width()


def test_more_than_three_lines_fold_onto_more_which_says_whats_ticked(browse):  # noqa: F811
    click(browse, "What", "meeting")
    browse.head.setFixedWidth(230)
    for _ in range(4):
        QApplication.processEvents()
    r = row(browse, "What")
    folded = r.folded()
    assert folded and folded[-1] == "meeting" and EVERYTHING not in folded
    assert len({c.y() for k, c in r.chips.items() if k not in folded} | {r.more.y()}) <= 3
    assert r.more.text() == "Meetings" and r.more.isChecked() and r.more.geometry().bottom() <= r.height()
    r.chips[EVERYTHING].setFocus()
    QTest.keyClick(r.chips[EVERYTHING], Qt.Key.Key_End)
    assert r.more.hasFocus() or r.window().focusWidget() is r.more
    assert [a.text() for a in r.more.menu().actions()] == [r.chips[k].text() for k in folded]
    next(a for a in r.more.menu().actions() if a.text() == "Agendas").trigger()
    QApplication.processEvents()
    assert browse.act["kinds"] == ["agenda"]
