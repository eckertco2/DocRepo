"""Activity with No grouping in the browse window (release 5.273, the design workspace's ``docs/mods/activity-flat-plan.md``,
decisions 1342 to 1346), offscreen over the sample data: no group rows, newest first, a click opening its capture, a
merged row's tick, Add to agenda from it, and Copy as Markdown."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

from docrepo import activity  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE, LINE_ROLE  # noqa: E402

AT = datetime(2026, 10, 8, 14, 10)
INSTALLATION, RIGGING = "T000008", "T000012"
NOTE = "c:C000022:T000008"  # a note on Installation, filed on Rigging plan too: one row


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root):
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.context import AppContext

    conn, root, fs = sample_root
    conn.execute("UPDATE captures SET task = ?, filed_to = ?, filed = '2026-10-08 12:00:00' WHERE id = 'C000022'", (INSTALLATION, RIGGING))
    conn.commit()
    w = BrowseWindow(AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT), None)
    w.show_browse("activity")
    yield w
    w.hide()
    w.deleteLater()


def act_rows(w) -> list:
    return [i for i in w.tree.items() if (k := i.data(0, KEY_ROLE)) and k[0] == "actline"]


def test_no_grouping_draws_rows_newest_first(browse):
    assert browse.act["group"] == "top"  # Group by project stays the default
    boxes = [b for b in browse.findChildren(QComboBox) if b.accessibleName() == "Group by"]
    assert boxes and boxes[-1].itemText(0) == "No grouping" and boxes[-1].itemData(0) == "none"
    assert boxes[-1].currentText() == "Group by project"
    browse._set_act("group", "none")
    rows = act_rows(browse)
    assert rows and all(i.parent() is None and i.childCount() == 0 for i in browse.tree.items())  # no group or task rows
    assert not any(k and k[0] == "person" for k in browse.tree.keys())
    lines = sorted(browse._act_lines.values(), key=lambda x: x.at)
    assert rows[0].data(0, KEY_ROLE) == ("actline", lines[-1].key)  # the newest first
    # The note on two tasks is one row, naming both, its keys both lines'.
    keys = [i.data(0, KEY_ROLE)[1] for i in rows]
    assert NOTE in keys and "c:C000022:T000012" not in keys
    assert browse._act_rows[NOTE] == [NOTE, "c:C000022:T000012"]
    note = next(i for i in rows if i.data(0, KEY_ROLE)[1] == NOTE)
    assert note.data(0, LINE_ROLE).second == "Note · Installation, Rigging plan · Filed here on 8 Oct"
    rigging = next(i for i in rows if i.data(0, KEY_ROLE)[1] == "c:C000012:new")
    assert rigging.data(0, LINE_ROLE).second.startswith("New task · under Installation")
    # A click opens its capture, and the row stays selected.
    browse.tree.setCurrentItem(note)
    assert browse.sel == ("capture", "C000022") and browse.tree.currentItem() is note
    browse.render_list()
    assert browse.tree.currentItem().data(0, KEY_ROLE) == ("actline", NOTE)


def test_the_line_clicked_under_the_groups_stays_selected(browse):
    """The note's line under Rigging plan clicked under the groups: with No grouping, its row is the one selected."""
    filed = "c:C000022:T000012"
    item = next(i for i in act_rows(browse) if i.data(0, KEY_ROLE)[1] == filed)
    browse.tree.setCurrentItem(item)
    assert browse.sel == ("capture", "C000022")
    browse._set_act("group", "none")
    assert browse.tree.currentItem().data(0, KEY_ROLE) == ("actline", NOTE)
    browse._set_act("group", "top")
    assert browse.tree.currentItem().data(0, KEY_ROLE) == ("actline", filed)


def test_captures_only(browse):
    browse._set_act("group", "none")
    browse._set_act("kinds", ["capture"])
    shown = [browse._act_lines[i.data(0, KEY_ROLE)[1]] for i in act_rows(browse)]
    assert shown and all("capture" in x.kinds for x in shown) and all(x.key.startswith("c:") for x in shown)
    assert "thing" in browse.pane_count.text()


def test_a_merged_rows_tick_and_add_to_agenda(browse):
    browse._set_act("group", "top")
    browse._set_act_select(True)
    browse._tick(("actline", NOTE), True)  # under the groups, one line alone
    assert browse.act["picked"] == {f"l:{NOTE}"}
    browse._set_act("group", "none")
    note = next(i for i in act_rows(browse) if i.data(0, KEY_ROLE)[1] == NOTE)
    assert note.checkState(0) == Qt.CheckState.Unchecked  # ticked only when all its lines are
    browse._tick(("actline", NOTE), True)
    assert browse.act["picked"] == {f"l:{NOTE}", "l:c:C000022:T000012"} and "2 ticked" in browse._act_count.text()
    browse.render_list()
    note = next(i for i in act_rows(browse) if i.data(0, KEY_ROLE)[1] == NOTE)
    assert note.checkState(0) == Qt.CheckState.Checked
    browse._tick(("actline", NOTE), False)
    assert not browse.act["picked"]
    browse._tick(("actline", NOTE), True)
    target = browse.act["target"]
    browse.add_activity_to_agenda()
    assert "Added 2 to the agenda of" in browse.status.text()
    added = [a for a in browse.model().open_items_for(target) if a.added_by == activity.VIA]
    assert sorted(a.subject for a in added) == [INSTALLATION, RIGGING]  # one item per task


def test_copy_as_markdown(browse):
    browse._set_act("group", "none")
    browse.copy_activity()
    text = QGuiApplication.clipboard().text()
    assert text.startswith("## Activity, Mon 5 Oct to today\n\n- 8 Oct 13:52, update: ")
    assert ("- 8 Oct 11:30, note: Check whether the new guard drawings need to show the area 3 lockout points (Installation, Rigging plan). "
            "Filed here on 8 Oct.") in text.splitlines()
    assert "###" not in text
    browse._set_act("group", "top")  # under the groups, as before
    browse.copy_activity()
    assert "### Reactor impeller upgrade" in QGuiApplication.clipboard().text()
