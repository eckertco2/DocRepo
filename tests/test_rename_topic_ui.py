"""Rename topic… offscreen (release 5.260; the design workspace's notes topics plan, decision 718): the menu on a topic's row
in All notes' outline By topic, its preview, the rename with Undo on the task page, and the same from a work window and the
Today side panel's detail. ``test_topic_rename.py`` has the rest, without Qt. Over the made-up cooling tower project with
its topic headings (``topics_example``)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import db, edits, hotkey, notes_page, quiet_notes  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.ui import rename_topic, task_open, today_panel  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_outline import NUMBER  # noqa: E402
from notes_example import SETTINGS, build  # noqa: E402
from topics_example import give_topics  # noqa: E402

NOW = datetime(2026, 11, 17, 9, 0)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    ex = build(conn, root, fs)
    give_topics(conn, ex, NOW)
    db.set_state(conn, quiet_notes.SETTING, "1")  # Show what DocRepo added on, as the grouped notes' tests have it
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.said = []
    w.say = lambda text, error=False: w.said.append((text, error))
    w.show_browse()
    w.resize(1440, 900)
    yield w, ex
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()


def by_topic(w, pane, task_id: str):
    """``pane`` showing ``task_id``'s All notes By topic."""
    if pane is w.task_pane:
        w.go_task(task_id)
        QApplication.processEvents()
    pane.mode_buttons["all"].click()
    QApplication.processEvents()
    pane.group_buttons["topic"].click()
    QApplication.processEvents()
    return pane


def row_of(pane, words: str, band: str | None = None) -> int:
    """The outline row of the topic with these words (under ``band``'s row, else the first)."""
    seen_band = band is None
    for n, _level, _day, text in pane.all_outline.entries():
        target = pane._all_targets[n]
        if target[:1] == ("band",):
            seen_band = band is None or target[1] == band
        elif seen_band and text == words and str(target[1]).startswith("topic:"):
            return n
    raise AssertionError(words)


def accept_as(words: str | None, shown: list):
    """A run_dialog that keeps what the preview showed, types ``words`` (None: leaves them) and clicks Rename."""
    def run(dialog) -> bool:
        if words is not None:
            dialog.box.setEditText(words)
        shown.append({"title": dialog.windowTitle(), "rows": [dialog.rows.item(i).text() for i in range(dialog.rows.count())],
                      "offered": [dialog.box.itemText(i) for i in range(dialog.box.count())],
                      "enabled": dialog.rename_button.isEnabled()})
        return dialog.rename_button.isEnabled()
    return run


def test_a_topic_s_row_has_rename_topic_and_no_other_row_has(setup):
    w, ex = setup
    pane = by_topic(w, w.task_pane, ex.project)
    menu = pane.topic_menu(row_of(pane, "Vendors"))
    assert [a.text() for a in menu.actions()] == ["Rename topic…"]
    band = next(n for n, t in enumerate(pane._all_targets) if t == ("band", ex.fill))
    assert pane.topic_menu(band) is None and pane.topic_menu(999) is None
    loose = next((n for n, t in enumerate(pane._all_targets) if str(t[1]).startswith("loose:")), None)
    assert loose is None or pane.topic_menu(loose) is None
    hook, pane.rename_topic = pane.rename_topic, None
    assert pane.topic_menu(row_of(pane, "Vendors")) is None  # a window that can't rename gives it no menu
    pane.rename_topic = hook


def test_the_drift_renamed_from_the_task_page_with_its_preview_and_undo(setup):
    w, ex = setup
    pane = by_topic(w, w.task_pane, ex.project)
    before = notes_page.get(w.conn, ex.fill)
    shown: list = []
    w.run_dialog = accept_as("vendor", shown)
    pane.topic_menu(row_of(pane, "Vendors")).actions()[0].trigger()
    QApplication.processEvents()
    assert shown[0]["title"] == "Rename topic" and shown[0]["rows"] == ["Fill media order · Tue 3 Nov    Vendors  →  vendor"]
    assert "vendor" in shown[0]["offered"] and "Vendors" not in shown[0]["offered"]  # the other topics beside it
    after = notes_page.get(w.conn, ex.fill)
    assert "# vendor\nAsk Tyler" in after and "# Vendors" not in after
    assert w.said[-1] == ("Renamed 1 heading on Fill media order's notes to vendor.", False)
    # All notes is drawn again: one Vendor topic on Fill media order.
    assert pane.all_mode and "Vendors" not in [text for _n, _lv, _d, text in pane.all_outline.entries()]
    w._undo()
    QApplication.processEvents()
    assert notes_page.get(w.conn, ex.fill) == before
    # Cancelled, nothing changes.
    w.run_dialog = lambda dialog: False
    assert not w.rename_topic_in(pane._all_targets[row_of(pane, "Vendors")][1])
    assert notes_page.get(w.conn, ex.fill) == before


def test_the_preview_s_rows_follow_the_words_and_refuse_what_can_t_be(setup):
    w, ex = setup
    pane = by_topic(w, w.task_pane, ex.project)
    m = w.model()
    from docrepo import topic_rename, topics
    g = topics.by_topic(m, ex.project, w.pages().trim())
    topic, _level = topic_rename.topic_at(g, pane._all_targets[row_of(pane, "vendor", ex.fill)][1])
    found = topic_rename.headings(m, topic_rename.scope(m, ex.project), topic.key)
    dialog = rename_topic.RenameTopicDialog(w, m, topic, found, rename_topic.others(g, topic), w.today())
    rows = lambda: [dialog.rows.item(i).text() for i in range(dialog.rows.count())]  # noqa: E731
    assert rows() == ["Fill media order · Tue 10 Nov    Vendor  →  vendor", "Fill media order · Thu 12 Nov    vendor  (as it is)"]
    dialog.box.setEditText("Vendor")
    assert rows()[1].endswith("vendor  →  Vendor") and dialog.rename_button.isEnabled()
    dialog.box.setEditText("Thu 12 Nov 2026")  # a day's words would read as a day heading
    assert not dialog.rename_button.isEnabled() and not dialog.problem.isHidden()
    dialog.box.setEditText("Suppliers")
    for i in range(dialog.rows.count()):
        dialog.rows.item(i).setCheckState(Qt.CheckState.Unchecked)
    assert not dialog.rename_button.isEnabled() and dialog.chosen() == []
    dialog.rows.item(1).setCheckState(Qt.CheckState.Checked)
    assert dialog.rename_button.isEnabled() and dialog.chosen() == [found[1]] and dialog.words() == "Suppliers"
    dialog.deleteLater()


def test_a_work_window_renames_in_the_all_notes_it_shows(setup):
    w, ex = setup
    workspace_ui.open_workspace(w, ex.project)
    QApplication.processEvents()
    ws = workspace_ui.opened(w)
    pane = by_topic(w, ws.pane, ex.project)
    assert pane.rename_topic == ws.rename_topic
    shown: list = []
    w.run_dialog = accept_as("Timeline", shown)
    pane.topic_menu(row_of(pane, "Schedule")).actions()[0].trigger()
    QApplication.processEvents()
    assert len(shown[0]["rows"]) == 2  # Schedule on the kickoff's and the weekly's pages
    assert "# Timeline" in notes_page.get(w.conn, ex.kickoff) and "# Timeline\n## Tie-in" in notes_page.get(w.conn, ex.weekly)
    assert "Timeline" in [text for _n, _lv, _d, text in pane.all_outline.entries()]


@pytest.fixture
def app(qapp, sample_root, monkeypatch):
    conn, root, fs = sample_root
    ex = build(conn, root, fs)
    give_topics(conn, ex, NOW)
    db.set_state(conn, quiet_notes.SETTING, "1")
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    a = CaptureApp(qapp, ctx)
    yield a, ex
    for win in list(a.browse.work_windows.values()):
        win.close()
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.preview.hide()
        a.panel.deleteLater()
    for win in (a.wheels.window, a.window, a.browse):
        win.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)


def test_the_side_panel_renames_in_its_detail_s_all_notes_and_says_so_there(app):
    a, ex = app
    edits.add_to_today(a.ctx.conn, a.ctx.data_root, a.ctx.fs, ex.fill, "", NOW)
    a.browse.refresh(render=False)
    a.today_panel_action("open")
    panel = a.panel
    panel.refresh()
    panel.open_detail(next(r for r in panel.rows if r.task_id == ex.fill).item_id)
    QApplication.processEvents()
    pane = panel.side.pane
    assert pane.rename_topic == panel.side.rename_topic
    by_topic(a.browse, pane, ex.fill)
    told: list = []
    panel.tell_state = lambda text, undo: told.append((text, undo))
    shown: list = []
    rename = accept_as("Vendor", shown)
    held: dict[str, bool] = {}

    def run_dialog(dialog) -> bool:
        held["preview"] = panel._menu_open  # kept wide while the preview is open
        return rename(dialog)

    def run_menu(menu, at) -> None:  # the panel's own: what keeps it wide while a menu is open
        held["menu"] = panel._menu_open
        held["lines"] = [x.text() for x in menu.actions()]
        menu.actions()[0].trigger()

    a.browse.run_dialog = run_dialog
    panel.run_menu = run_menu
    n = row_of(pane, "Vendors")
    item = next(pane.all_outline.item(i) for i in range(pane.all_outline.count()) if pane.all_outline.item(i).data(NUMBER) == n)
    pane._all_menu(pane.all_outline.visualItemRect(item).center())  # a right-click on the topic's row
    QApplication.processEvents()
    assert held == {"menu": True, "lines": ["Rename topic…"], "preview": True} and not panel._menu_open
    assert "# Vendor\nAsk Tyler" in notes_page.get(a.ctx.conn, ex.fill)
    assert told[-1][0] == "Renamed 1 heading on Fill media order's notes to Vendor." and callable(told[-1][1])
    told[-1][1]()  # its Undo
    assert "# Vendors\nAsk Tyler" in notes_page.get(a.ctx.conn, ex.fill)
