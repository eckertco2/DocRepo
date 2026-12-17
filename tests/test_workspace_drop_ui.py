"""The workspace's drop box and Add a date (release 5.205, the design workspace's ``docs/mods/workspace-files-plan.md``,
decisions 910 to 913), driven offscreen over the sample data with the made-up work of ``workspace_example``: a file
dropped on the box's Save or Link zone, a link from a browser and an email from Outlook (a fake, read through its
selection) each open the small capture window as a Note on the task the workspace acts on; and Dates' Add a date menu,
its key date and plant event typed as a ``**key date,`` line is, with Undo. The files and addresses are made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from docrepo import outlook  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.save import EmailItem  # noqa: E402
from docrepo.ui import tokens  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui import workspace_drop  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.save_link import LINK, SAVE  # noqa: E402
from workspace_example import AT, make  # noqa: E402

ACTIONS = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
BOOKING = "https://crane.example.com/booking"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda *_: None, now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    w.set_view("today")
    yield w, work
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    for each in w.capture_host.windows:  # window 1 and any the host made (release 5.253)
        each._items_timer.stop()
        each.hide()
        if each.pin_window is not None:
            each.pin_window.hide()
            each.pin_window.deleteLater()
        each.deleteLater()
    if getattr(w, "quick_window", None) is not None:
        w.quick_window.hide()
    w.deleteLater()


def settle() -> None:
    for _ in range(6):
        QApplication.processEvents()


def opened(browse, task_id: str):
    workspace_ui.open_workspace(browse, task_id)
    settle()
    return workspace_ui.opened(browse)


def send(widget, mime: QMimeData, at: QPoint, drop: bool = True) -> QDropEvent | QDragEnterEvent:
    """A drag coming onto ``widget`` at ``at``, moved there, and dropped when ``drop``."""
    enter = QDragEnterEvent(at, ACTIONS, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, enter)
    QApplication.sendEvent(widget, QDragMoveEvent(at, ACTIONS, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    if not drop:
        return enter
    event = QDropEvent(QPointF(at), ACTIONS, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)
    settle()
    return event


def files_mime(*paths) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def a_file(tmp_path, name: str = "Lift plan.txt"):
    path = tmp_path / name
    path.write_text("Lift plan for the fan deck, made up", encoding="utf-8")
    return path


def drop_files(w, mime: QMimeData, zone: str) -> None:
    """Files dragged onto the box: the zones come up over At hand, and the drop lands on one of them."""
    box = w.drop_box
    send(box, mime, box.rect().center(), drop=False)
    zones = box.zones
    assert zones.isVisible() and zones.y() == box.y() and zones.parentWidget() is box.parentWidget()
    at = QPoint(zones.width() // 4 if zone == SAVE else zones.width() * 3 // 4, zones.height() // 2)
    send(zones, mime, at)
    assert not zones.isVisible()


def pinned(browse):
    capture = browse.capture
    return capture.pinned and capture.pin_window is not None and capture.pin_window.isVisible() and not capture.isVisible()


# ---- the box (decisions 910 and 911) ----
def test_the_box_is_at_the_top_of_at_hand_in_lane_cs_rules(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    box = w.drop_box
    assert box.words.text() == workspace_drop.WORDS == "Drop a file, link or email here"
    column = box.parentWidget()
    assert column.objectName() == "wsAtHand" and column.layout().indexOf(box) == 0  # above At hand's caption (release 5.275)
    assert box.height() == workspace_drop.HEIGHT and box.isVisibleTo(w)
    sheet = tokens.qss()
    lane_c = sheet[sheet.index("/* ---- lane C (the pages) ---- */"):sheet.index("/* ---- end lane C ---- */")]
    assert 'QFrame#wsDrop[over="true"]' in lane_c
    template = tokens._QSS.template  # its colours are tokens, so the dark theme has its own
    assert "QFrame#wsDrop { background: $sunken; border: 1px dashed $control; border-radius: ${radius}px; }" in template


def test_a_file_on_save_opens_the_small_window_as_a_note_with_it_saved(setup, tmp_path):
    browse, work = setup
    w = opened(browse, work.crane)
    drop_files(w, files_mime(a_file(tmp_path)), SAVE)
    capture = browse.capture
    assert pinned(browse) and capture.task == work.crane and capture.types == {"note"}
    assert [(e.row.name, e.switch.saved()) for e in capture.files] == [("Lift plan.txt", True)]
    pin = capture.pin_window
    assert pin.desc.hasFocus() or pin.desc.isVisibleTo(pin)  # its description, one at a time, ready to type
    assert "as a note on Crane for the fan lift" in w.window().status.text()
    assert workspace_ui.opened(browse) is not None
    pin.desc.setText("Lift plan, rev A")
    pin._described("Lift plan, rev A")
    capture.save()  # Ctrl+Enter
    settle()
    assert (browse.ctx.data_root / "Tasks" / work.crane / "Files" / "2026-11-12 Lift plan.txt").exists()
    assert workspace_ui.opened(browse) is not None and not capture.pin_window.isVisible()


def test_a_file_on_link_is_linked(setup, tmp_path):
    browse, work = setup
    w = opened(browse, work.crane)
    path = a_file(tmp_path)
    drop_files(w, files_mime(path), LINK)
    assert pinned(browse)
    assert [(e.row.path, e.switch.saved()) for e in browse.capture.files] == [(str(path), False)]


def test_a_parent_picked_in_the_chain_doesnt_take_it_and_a_subtask_does(setup, tmp_path):
    browse, work = setup
    w = opened(browse, work.crane)
    w.chain.cards[work.project].clicked.emit(work.project)
    assert w.picked == work.project and w.acting == work.crane
    drop_files(w, files_mime(a_file(tmp_path)), SAVE)
    assert browse.capture.task == work.crane  # a parent picked is read only (668): the task itself takes it
    browse.capture.hide_pinned()
    w.chain.cards[work.rig].clicked.emit(work.rig)
    drop_files(w, files_mime(a_file(tmp_path, "Sling list.txt")), LINK)
    assert browse.capture.task == work.rig and [e.row.name for e in browse.capture.files] == ["Sling list.txt"]


def test_a_link_from_a_browser_is_a_link_row_with_its_title(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    mime = QMimeData()
    mime.setUrls([QUrl(BOOKING)])
    mime.setData('application/x-qt-windows-mime;value="text/x-moz-url"', f"{BOOKING}\nCrane booking form\x00".encode("utf-16-le"))
    mime.setData('application/x-qt-windows-mime;value="FileGroupDescriptorW"', b"\x01\x00\x00\x00")  # its .url shortcut
    enter = send(w.drop_box, mime, w.drop_box.rect().center(), drop=False)
    assert enter.isAccepted() and w.drop_box.property("over") and not w.drop_box.zones.isVisible()  # a link gets no zones
    send(w.drop_box, mime, w.drop_box.rect().center())
    assert not w.drop_box.property("over")
    capture = browse.capture
    assert pinned(browse) and capture.task == work.crane and capture.types == {"note"}
    assert [(e.row.name, e.row.path) for e in capture.files] == [("Crane booking form", BOOKING)]


def test_an_email_from_outlook_is_read_through_its_selection(setup, monkeypatch):
    browse, work = setup
    w = opened(browse, work.crane)
    asked: list[bool] = []
    email = EmailItem("Crane booking confirmed", "Dana Example", "2026-11-12 08:40", "Me", "The 90 t crane is booked for 24 Nov.")
    monkeypatch.setattr(outlook, "selected_emails", lambda scratch=None: asked.append(True) or [email])
    mime = QMimeData()
    for f in ("RenPrivateSourceFolder", "RenPrivateMessages", "FileGroupDescriptorW", "FileContents"):
        mime.setData(f'application/x-qt-windows-mime;value="{f}"', b"")
    send(w.drop_box, mime, w.drop_box.rect().center())
    capture = browse.capture
    assert asked == [True] and pinned(browse) and capture.task == work.crane
    assert [e.row.name for e in capture.files if e.src == "outlook"] == ["Crane booking confirmed"]
    assert not hasattr(browse, "drop_overlay")  # the browse window has no DropOverlay (decision 910)


def test_a_file_only_a_program_holds_says_why_and_opens_nothing(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    mime = QMimeData()
    mime.setData('application/x-qt-windows-mime;value="FileGroupDescriptorW"', b"\x01\x00\x00\x00")  # a zip folder's file
    send(w.drop_box, mime, w.drop_box.rect().center())
    assert not browse.capture.isVisible() and not (browse.capture.pin_window and browse.capture.pin_window.isVisible())
    assert w.window().status.text() == workspace_drop.HELD


def test_a_capture_it_was_holding_stays_and_the_drop_opens_another_window(setup, tmp_path):
    """Since release 5.253 (decision 1155) a capture holding words keeps them: the drop opens window 2, pinned."""
    browse, work = setup
    w = opened(browse, work.crane)
    first = browse.capture
    first.show_capture(task=work.rig, mode="note")
    first.content.setPlainText("Ask Priya about the sling list")
    drop_files(w, files_mime(a_file(tmp_path)), SAVE)
    second = browse.capture  # the last-used window now
    assert second is not first and len(browse.capture_host.windows) == 2
    assert pinned(browse) and second.task == work.crane and [e.row.name for e in second.files] == ["Lift plan.txt"]
    assert first.isVisible() and first.task == work.rig and "sling" in first.content.toPlainText()
    assert second.pin_window.message.toolTip() != "Your other capture is in Drafts."


def test_at_four_windows_the_last_used_ones_capture_goes_to_drafts_first(setup, tmp_path):
    browse, work = setup
    w = opened(browse, work.crane)
    host = browse.capture_host
    browse.capture.show_capture(task=work.rig, mode="note")
    browse.capture.content.setPlainText("Ask Priya about the sling list")
    for words in ("Call Dana about the crane", "Check V-110's gasket", "Ask Mike for the lift plan"):  # windows 2 to 4
        host.open(task=work.rig, mode="note").content.setPlainText(words)
    drop_files(w, files_mime(a_file(tmp_path, "Sling list.txt")), SAVE)
    assert len(host.windows) == 4 and [x.task for x in host.windows].count(work.crane) == 1
    fourth = browse.capture
    assert pinned(browse) and fourth.task == work.crane and fourth.content.toPlainText().strip() == ""
    assert fourth.pin_window.message.toolTip() == "Your other capture is in Drafts."
    drop_files(w, files_mime(a_file(tmp_path, "Lift plan.txt")), SAVE)  # a fifth: the last-used one again, filed first
    assert len(host.windows) == 4 and browse.capture is fourth and [e.row.name for e in fourth.files] == ["Lift plan.txt"]


def test_show_capture_pinned_opens_the_small_window_alone(setup):
    browse, work = setup
    capture = browse.capture
    capture.show_capture(task=work.crane, mode="update", pinned=True)
    assert pinned(browse) and capture.types == {"update"}
    capture.show_capture(task=work.crane, mode="note")  # without it, the full window as before
    assert capture.isVisible() and not capture.pinned


# ---- Add a date (decisions 912 and 913) ----
def menu_of(browse, w) -> QMenu:
    shown: list[QMenu] = []
    browse.run_menu = lambda menu, at: shown.append(menu)
    w.dates.add_button.click()
    return shown[0]


def pick(menu: QMenu, words: str) -> None:
    next(a for a in menu.actions() if a.text() == words).trigger()
    settle()


def test_add_a_date_is_a_menu_of_four(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    assert w.dates.add_button.text() == "Add a date"
    assert [a.text() for a in menu_of(browse, w).actions() if not a.isSeparator()] == ["Key date…", "Plant event…", "Due…", "Reminder…"]


def test_a_key_date_by_fri_ends_friday_with_undo(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    asked: list[str] = []
    w.window().ask_text = lambda title, label, text: asked.append(title) or "Vendor visit by fri"
    pick(menu_of(browse, w), "Key date…")
    kd = browse.model().key_dates_of(work.crane)[-1]
    assert asked == ["Add a key date"] and (kd.start, kd.end, kd.description, kd.plant) == (None, "2026-11-13", "Vendor visit", False)
    assert any(r.kind == "Key date" and r.words == "Vendor visit" for r, _ in w.dates.shown.values())
    assert w.window().status.text().startswith("Key date on Crane for the fan lift: Vendor visit, by Fri 13 Nov")
    w.window()._undo()
    assert [k.description for k in browse.model().key_dates_of(work.crane)] == ["Crane on site"]
    assert workspace_ui.opened(browse) is not None


def test_a_plant_event_with_its_window(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    asked: list[str] = []
    w.window().ask_text = lambda title, label, text: asked.append(title) or "Turnaround plant activity from 7 dec to 18 dec"
    pick(menu_of(browse, w), "Plant event…")
    kd = browse.model().key_dates_of(work.crane)[-1]
    assert asked == ["Add a plant event"] and (kd.start, kd.end, kd.description, kd.plant) == ("2026-12-07", "2026-12-18", "Turnaround", True)
    row = next(r for r, _ in w.dates.shown.values() if r.words == "Turnaround")
    assert row.kind == "Plant event" and row.end is not None
    w.window().ask_text = lambda title, label, text: "Line 2 outage 30 nov"  # no "plant activity" typed: Plant event… ticks it
    pick(menu_of(browse, w), "Plant event…")
    assert browse.model().key_dates_of(work.crane)[-1].plant


def test_a_key_date_with_no_day_says_so_and_adds_nothing(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    w.window().ask_text = lambda title, label, text: "Vendor visit"
    pick(menu_of(browse, w), "Key date…")
    assert [k.description for k in browse.model().key_dates_of(work.crane)] == ["Crane on site"]
    assert '"Vendor visit" has no day in it' in w.window().status.text()


def test_due_opens_quick_edit_at_due_and_reminder_edit_task_at_more_options(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    pick(menu_of(browse, w), "Due…")
    q = browse.quick_window
    assert q is not None and q.isVisible() and q.task_id == work.crane
    assert QApplication.focusWidget() is q.dates["due"].line or q.dates["due"].line.hasFocus() or q.focusWidget() is q.dates["due"].line
    q.hide()
    shown = []
    browse.run_dialog = lambda dialog: shown.append(dialog) or False
    pick(menu_of(browse, w), "Reminder…")
    dialog = shown[0]
    assert dialog.more.isVisibleTo(dialog) and dialog.reminder.isVisibleTo(dialog)
    assert browse.model().task(work.crane).reminder == "2026-11-17"
