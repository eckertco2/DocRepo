"""Activity's Meetings in the browse window (release 5.312, decisions 1502 to 1504), offscreen over the sample data with the
made-up debrief: unticked, the view as it was; ticked, a row for each meeting with its state as a chip; the Processing
filter; a click opening the meeting; Process with Copilot… on its right-click menu. Made-up people and words only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import test_meeting_guide as g  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from test_meeting_steps import WHEN  # noqa: E402

from docrepo import meeting_state as ms  # noqa: E402
from docrepo.detail import PREPARE  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui.tree_view import HTML_ROLE, KEY_ROLE, LINE_ROLE  # noqa: E402
from docrepo.ui.widgets import CheckMenuButton  # noqa: E402

w = g.w


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, w):
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.context import AppContext

    w.notes_only = save_capture(w.conn, w.root, w.fs, w.settings, CaptureDraft(
        content="The seal kit is on site.", meeting=True, meeting_name="2026-12-14 Seal kit check"), WHEN).meeting
    b = BrowseWindow(AppContext(w.conn, w.root, w.fs, w.settings, now=lambda: WHEN), None)
    b.w = w
    b.show_browse("activity")
    b._set_act_window("7d")
    yield b
    b.hide()
    b.deleteLater()


def drawn(b) -> list:
    return [(i.data(0, KEY_ROLE), i.data(0, LINE_ROLE)) for i in b.tree.items()]


def meeting_rows(b) -> dict:
    return {i.data(0, KEY_ROLE)[1][2:]: i for i in b.tree.items()
            if (k := i.data(0, KEY_ROLE)) and k[0] == "actline" and k[1].startswith("m:")}


def menus(b) -> list[str]:
    return [x.accessibleName() or x.text() for x in b.findChildren(CheckMenuButton) if x.parent() is not None]


def what(b, values) -> None:
    """What's choices, as its menu sends them."""
    from docrepo.ui import meeting_activity

    meeting_activity.set_kinds(b, values)


def test_unticked_the_view_is_as_it_was(browse, monkeypatch):
    monkeypatch.setattr(ms, "lines", lambda *a: pytest.fail("a meeting's line was made"))
    browse.render_list()
    assert not meeting_rows(browse) and browse.act["kinds"] == [] and browse.act["processing"] == []
    assert not any("Processing" in x for x in menus(browse))
    assert "meeting" not in next(iter(browse.tree.items())).data(0, HTML_ROLE).lower()  # the summary of what happened
    what(browse, ["note", "update"])  # another kind ticked: still none
    assert not meeting_rows(browse)


def test_ticked_each_meeting_has_a_row_its_state_a_chip(browse):
    w = browse.w
    before = drawn(browse)
    what(browse, ["meeting"])
    rows = meeting_rows(browse)
    assert set(rows) == {w.meeting, w.notes_only}
    line = rows[w.meeting].data(0, LINE_ROLE)
    assert line.title == "2026-12-10 Pump trip debrief" and line.chips == (("Ready to process", "new"),) and line.second == "Meeting"
    assert rows[w.notes_only].data(0, LINE_ROLE).chips == (("No transcript", "st-ns"),)
    assert "10 Dec" in rows[w.meeting].data(1, HTML_ROLE) and ":" not in rows[w.meeting].toolTip(0)
    assert any("Processing" in x for x in menus(browse))
    # A meeting's row is straight under its group: no row for the task over it, saying its title again.
    keys = [i.data(0, KEY_ROLE) for i in browse.tree.items()]
    assert ("task", w.meeting) not in keys and rows[w.meeting].parent() is not None
    what(browse, ["meeting", "note"])  # with its notes' line beside it, the task's row holds both
    assert meeting_rows(browse)[w.meeting].parent().data(0, KEY_ROLE) == ("task", w.meeting)
    what(browse, ["meeting"])
    g.prepare(w)
    browse.render_list()
    line = meeting_rows(browse)[w.meeting].data(0, LINE_ROLE)
    assert line.chips == (("In progress", "st-ip"),) and line.second == "Meeting · Next: meeting-normalize"
    what(browse, [])
    assert drawn(browse) == before


def test_processing_gives_the_to_do_list_and_goes_with_meetings(browse):
    w = browse.w
    what(browse, ["meeting"])
    browse._set_act("processing", [ms.READY])
    assert set(meeting_rows(browse)) == {w.meeting}
    browse._set_act("group", "none")
    assert set(meeting_rows(browse)) == {w.meeting}
    browse.copy_activity()
    assert "meeting: 2026-12-10 Pump trip debrief. Ready to process." in QGuiApplication.clipboard().text()
    what(browse, [])
    assert browse.act["processing"] == [] and not meeting_rows(browse)
    what(browse, ["meeting"])
    assert set(meeting_rows(browse)) == {w.meeting, w.notes_only}


def test_beside_other_kinds_with_no_grouping_the_days_stay_newest_first(browse):
    what(browse, ["meeting", "note"])
    browse._set_act("group", "none")
    days = [browse._act_lines[i.data(0, KEY_ROLE)[1]].at for i in browse.tree.items() if (i.data(0, KEY_ROLE) or "")[:1] == ("actline",)]
    assert len(days) > 2 and days == sorted(days, reverse=True)


def test_a_click_opens_the_meeting_and_the_menu_has_process_with_copilot(browse, monkeypatch):
    from docrepo.ui import meeting_prepare

    w = browse.w
    what(browse, ["meeting"])
    row = meeting_rows(browse)[w.meeting]
    browse.tree.setCurrentItem(row)
    assert browse.sel == ("task", w.meeting) and browse.tree.currentItem() is row
    asked = []
    monkeypatch.setattr(meeting_prepare, "prepare", lambda b, meeting: asked.append((b, meeting)))
    menu = browse.tree.row_menu(row)
    [action] = [a for a in menu.actions() if a.text() == PREPARE]
    action.trigger()
    assert asked == [(browse, w.meeting)]
    menu.deleteLater()


def test_a_ticked_meeting_goes_on_an_agenda_by_its_state(browse):
    w = browse.w
    what(browse, ["meeting"])
    browse._set_act_select(True)
    browse.act["picked"] = {f"l:m:{w.meeting}"}
    act = browse._act_shown[0]
    assert act.agenda_items(list(browse._act_lines.values()), browse.act["picked"]) == [(w.meeting, "Held on 10 Dec: Ready to process.")]
