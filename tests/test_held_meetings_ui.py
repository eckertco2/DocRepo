"""Meetings already held, left out of the capture window's agenda box, the content text's ``**agenda,`` list and Activity's
Add to box until their name is typed (release 5.238, the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions
1048 to 1051). Offscreen, over the sample data, whose day is Thu 8 Oct 2026; ``test_held_meetings.py`` has the rule."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

from docrepo import capacity, db, prompts, tasks  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import TODAY, Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.items_panel import _OPTION  # noqa: E402
from docrepo.ui.widgets import Chip  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)  # a Thursday
SETTINGS = Settings(me="P001")
SERIES, RIGGING = "T000010", "T000012"
HELD_SAYS = "A meeting already held shows when you type its name."


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def make_meetings(conn) -> dict[str, str]:
    """A held one-off, an occurrence of the sample's regular meeting, today's one-off, and a task that isn't a meeting whose
    name the held one's words match too. Each one's ID by its title."""
    def make(title: str, **fields) -> str:
        return tasks.create_task(conn, SETTINGS, title=title, at=datetime(2026, 10, 8, 10, 0), created_by="test", **fields)

    return {"Pump 3 seal review": make("Pump 3 seal review", meeting=True, state="In progress", start="2026-10-07"),
            "2026-10-06 Business team meeting": make("2026-10-06 Business team meeting", meeting=True, parents=[SERIES],
                                                     state="In progress", start="2026-10-06"),
            "Crane lift briefing": make("Crane lift briefing", meeting=True, start="2026-10-08"),
            "Pump 3 seal kit": make("Pump 3 seal kit", parents=["T000008"])}


@pytest.fixture
def env(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    ids = make_meetings(conn)
    capacity.rebuild_all(conn, NOW.date(), SETTINGS)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, SETTINGS, notify=lambda t, m: None, now=lambda: NOW)
    w = CaptureWindow(ctx)
    w.resize(900, 700)
    w.show_capture()
    yield w, ids, conn
    QApplication.processEvents()
    w._items_timer.stop()  # a reading left waiting would run after the database is closed
    w.hide()
    w.deleteLater()
    conn.close()


def rows(options) -> list[tuple[str, str]]:
    return [(o.label, o.sub) for o in options]


def popup_rows(popup) -> list[tuple[str, str]]:
    return [(popup.item(i).data(_OPTION).label, popup.item(i).data(_OPTION).sub) for i in range(popup.count())]


def test_the_agenda_box_leaves_held_meetings_out_with_nothing_typed(env):
    window, _, _ = env
    names = [label for label, _ in rows(window._agenda_options("", []))]
    assert "Business team meeting" in names and "Crane lift briefing" in names
    assert "Pump 3 seal review" not in names and "2026-10-06 Business team meeting" not in names
    assert names[:2] == ["Business team meeting", "Crane lift briefing"] and names[2] == "Priya Shah"  # then the people, sooner


def test_typing_in_the_agenda_box_finds_a_held_meeting_last(env):
    window, _, _ = env
    found = rows(window._agenda_options("seal", []))
    assert found[-1] == ("Pump 3 seal review", "Held Wed 7 Oct")
    assert [label for label, _ in found] == ["Pump 3 seal kit", "Pump 3 seal review"]  # after a task that isn't a meeting
    business = rows(window._agenda_options("business", []))
    assert business[0] == ("Business team meeting", "Meeting, next Tue 13 Oct")
    assert business[-1] == ("2026-10-06 Business team meeting", "Held Tue 6 Oct")
    assert rows(window._agenda_options("2026-10-06", [])) == [("2026-10-06 Business team meeting", "Held Tue 6 Oct")]  # by its date


def test_a_held_meeting_picked_by_name_takes_the_item(env):
    window, ids, conn = env
    window.set_task(RIGGING)
    window.set_type("update", True)
    held = next(o for o in window._agenda_options("seal", []) if o.sub.startswith("Held"))
    window.agenda.add(Chip(held.value, held.label))
    window.content.setPlainText("Bring the seal drawings.")
    window.save()
    assert RIGGING in [a.subject for a in Model(conn).open_items_for(ids["Pump 3 seal review"])]


def test_the_content_texts_agenda_list_leaves_held_meetings_out(env):
    window, _, _ = env
    box, popup = window.content, window.ref_popup
    box.setFocus()
    QApplication.processEvents()
    box.insertPlainText("- @Mike book the crane **agenda, ")
    listed = [label for label, _ in popup_rows(popup)]
    assert popup.isVisible() and listed[:3] == ["Today", "Business team meeting", "Crane lift briefing"]
    assert "Pump 3 seal review" not in listed and "2026-10-06 Business team meeting" not in listed
    box.insertPlainText("seal")
    assert popup_rows(popup)[-1] == ("Pump 3 seal review", "Held Wed 7 Oct")  # its words, not its path


def test_the_agenda_box_tooltip_says_typing_finds_them(env):
    window, _, _ = env
    window.set_task(RIGGING)
    window.set_type("update", True)
    assert window.agenda.isEnabled() and window.agenda.toolTip().endswith(HELD_SAYS)
    assert window.agenda.toolTip().startswith("Put the picked task on a meeting's, a task's or a person's agenda (Alt+A).")
    window.set_type("update", False)  # a note on a picked task: greyed, with its own words, as before
    assert not window.agenda.isEnabled()
    assert window.agenda.toolTip() == "With a task picked, check New task or Update to put something on an agenda"


@pytest.fixture
def browse(qapp, sample_root):
    from docrepo.ui.browse_window import BrowseWindow

    conn, root, fs = sample_root
    ids = make_meetings(conn)
    w = BrowseWindow(AppContext(conn, root, fs, SETTINGS, now=lambda: NOW), None)
    w.show_browse("activity")
    yield w, ids
    w.hide()
    w.deleteLater()


def test_activitys_add_to_lists_only_meetings_to_come(browse):
    w, ids = browse
    w._set_act("group", "top")
    w._set_act_select(True)
    box = [b for b in w.findChildren(QComboBox) if b.accessibleName() == "Add to"][-1]
    entries = [box.itemData(i) for i in range(box.count())]
    assert ids["Pump 3 seal review"] not in entries and ids["2026-10-06 Business team meeting"] not in entries
    m = w.model()
    come = [t.id for t in m.meetings_to_come(NOW.date())]
    assert come == [SERIES, ids["Crane lift briefing"]]
    assert entries[:3] == [*come, TODAY]  # the meetings to come, then Today, then the people
    assert w.act["target"] == SERIES  # the first, picked when nothing was
