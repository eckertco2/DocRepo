"""Several capture windows, up to four (release 5.253, the design workspace's ``docs/mods/group-c-2026-12-03-plan.md``,
decisions 1155 to 1160): which window a command takes, four at most with the fifth command filing the last-used window's
capture in Drafts, the same task's Update or meeting brought forward, the hotkeys on the last-used window, Drafts across
windows, quit, window 1 never deleted, a save heard by every window, where they open and the pinned windows stacked.
Offscreen, over the sample data, with made-up words."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QRect, QSize  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import drafts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import capture_host  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_host import CaptureHost, on_screen  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow, is_command  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.pin_window import HEIGHT, STACK_GAP  # noqa: E402

NOW = datetime(2026, 10, 8, 10, 40)
INSTALLATION, BUSINESS, RIGGING = "T000008", "T000010", "T000012"
FILED = "Your other capture is in Drafts."


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    told: list[tuple[str, str]] = []
    c = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: told.append((t, m)), now=lambda: NOW)
    c.told = told
    return c


@pytest.fixture
def browse(ctx):
    first = CaptureWindow(ctx)
    w = BrowseWindow(ctx, first)
    yield w
    QApplication.processEvents()
    w.meetings_timer.stop()
    for each in w.capture_host.windows:
        each._items_timer.stop()
        each._draft_timer.stop()
        each._saving = True  # the end of the test: nothing more goes to Drafts
        each.hide()
        if each.pin_window is not None:
            each.pin_window.hide()
            each.pin_window.deleteLater()
        each.deleteLater()
    w.deleteLater()


@pytest.fixture
def host(browse) -> CaptureHost:
    return browse.capture_host


def typed(w: CaptureWindow, text: str) -> CaptureWindow:
    w.content.setPlainText(text)
    return w


def words(w: CaptureWindow) -> str:
    return w.content.toPlainText()


def listed(ctx) -> list[str]:
    return [d.data["content"] for d in drafts.listed(ctx.data_root)]


def four_holding(host: CaptureHost) -> list[CaptureWindow]:
    """Four windows, each holding words: window 1's typed, then three commands for Rigging plan each opening another."""
    typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    for text in ("Call Dana about the crane", "Check V-110's gasket", "Ask Mike for the lift plan"):
        typed(host.open(task=RIGGING, mode="note"), text)
    assert len(host.windows) == 4
    return host.windows


# ---- window 1, and what a command is ----
def test_window_1_is_the_capture_window_there_always_was(browse, host):
    first = host.windows[0]
    assert host.windows == [first] and host.last is first and browse.capture is first and first.host is host
    assert first.windowTitle() == capture_host.TITLE == "Capture"


def test_what_starts_a_capture_afresh_is_a_command():
    assert is_command({"task": RIGGING}) and is_command({"meeting": True}) and is_command({"content": ""})
    assert is_command({"title": "Book the crane"}) and is_command({"from_capture": "C000001"})
    assert not is_command({}) and not is_command({"mode": "note"}) and not is_command({"task": RIGGING, "keep": True})


# ---- which window a command takes (decision 1156) ----
def test_a_command_takes_the_last_used_window_when_it_holds_nothing(host):
    first = host.windows[0]
    first.show_capture()
    first.set_task(INSTALLATION)  # a task picked alone holds nothing (decision 333)
    assert host.open(task=RIGGING, mode="note") is first and first.task == RIGGING and len(host.windows) == 1


def test_a_window_holding_words_keeps_them_and_the_command_opens_window_2(ctx, browse, host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = host.open(task=RIGGING, mode="note")
    assert second is not first and host.windows == [first, second] and second.windowTitle() == "Capture 2"
    assert first.isVisible() and words(first) == "Walkdown notes about the guards" and first.task == INSTALLATION
    assert second.isVisible() and second.task == RIGGING and words(second) == "" and second.draft_label.text() != FILED
    assert listed(ctx) == [] and host.last is second and browse.capture is second


def test_a_hidden_window_holding_nothing_comes_before_a_new_one(ctx, host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    second.hide()  # closed: its words go to Drafts, and the window is empty
    assert listed(ctx) == ["Call Dana about the crane"] and not second.holds_draft()
    first.show_capture(keep=True)  # window 1 used again, holding its words
    assert host.last is first
    assert host.open(task=RIGGING, mode="note") is second and len(host.windows) == 2 and second.isVisible()
    assert words(first) == "Walkdown notes about the guards"


def test_four_at_most_and_the_fifth_command_files_the_last_used_ones_capture(ctx, host):
    windows = four_holding(host)
    fourth = windows[3]
    assert host.last is fourth and [w.windowTitle() for w in windows][1:] == ["Capture 2", "Capture 3",
                                                                              "Capture 4"]
    assert host.open(task=INSTALLATION, mode="note") is fourth and len(host.windows) == 4
    assert fourth.task == INSTALLATION and words(fourth) == "" and fourth.draft_label.text() == FILED
    assert listed(ctx) == ["Ask Mike for the lift plan"]
    assert [words(w) for w in windows[:3]] == ["Walkdown notes about the guards", "Call Dana about the crane",
                                               "Check V-110's gasket"]


def test_the_wheels_blank_capture_at_four_files_the_last_used_ones_too(ctx, host):
    windows = four_holding(host)
    assert host.blank("note") is windows[3] and words(windows[3]) == "" and windows[3].draft_label.text() == FILED
    assert listed(ctx) == ["Ask Mike for the lift plan"] and len(host.windows) == 4


def test_the_wheels_blank_capture_below_four_is_another_window(ctx, host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = host.blank("note")
    assert second is not first and words(first) == "Walkdown notes about the guards" and second.types == {"note"}
    assert listed(ctx) == []


def test_an_open_that_isnt_a_command_is_the_last_used_windows_as_it_is(host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    assert host.open() is first and host.open(mode="new_task", keep=True) is first and len(host.windows) == 1
    assert words(first) == "Walkdown notes about the guards" and first.types == {"new_task"}


# ---- the same task's Update or meeting, brought forward (decision 1159) ----
def test_an_update_for_a_task_whose_update_is_open_brings_that_window_forward(host):
    update = typed(host.open(task=RIGGING, mode="update"), "Crane booked for Tuesday")
    other = typed(host.open(task=INSTALLATION, mode="update"), "Guards fitted")
    assert other is not update and host.last is other
    assert host.open(task=RIGGING, mode="update") is update and host.last is update and len(host.windows) == 2
    assert words(update) == "Crane booked for Tuesday" and update.types == {"update"} and update.isVisible()
    assert host.open(task=RIGGING, mode="note") not in (update, other)  # a Note isn't an Update: a window of its own


def test_a_meeting_for_a_task_whose_meeting_is_open_brings_that_window_forward(host):
    meeting = host.open(task=BUSINESS, meeting=True)
    assert meeting.meeting_on and meeting.holds_draft()
    typed(meeting, "Budget is approved")
    note = host.open(task=INSTALLATION, mode="note")
    assert note is not meeting
    assert host.open(task=BUSINESS, meeting=True) is meeting and words(meeting) == "Budget is approved"
    assert len(host.windows) == 2 and host.last is meeting


def test_a_pinned_update_comes_forward_pinned(host):
    update = typed(host.open(task=RIGGING, mode="update"), "Crane booked for Tuesday")
    update.pin()
    typed(host.open(task=INSTALLATION, mode="note"), "Guards fitted")
    assert host.open(task=RIGGING, mode="update") is update and update.pinned and update.pin_window.isVisible()
    assert host.last is update and words(update) == "Crane booked for Tuesday"


# ---- the hotkeys on the last-used window (decision 1157) ----
def activate(w) -> None:
    """``w`` activated, as Windows would: offscreen windows aren't, so its isActiveWindow is the test's."""
    w.isActiveWindow = lambda: True
    QApplication.sendEvent(w, QEvent(QEvent.Type.ActivationChange))


def test_the_hotkeys_act_on_the_last_used_window(host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    activate(first)
    assert host.last is first
    host.with_hotkey("new_task")
    assert "new_task" in first.types and second.types == {"note"} and words(first) == "Walkdown notes about the guards"
    activate(second)
    host.quick_task()
    assert second.quick_mode and second.today_on and not first.quick_mode
    assert words(second) == "Call Dana about the crane"


def test_the_main_hotkey_hides_the_last_used_window_when_its_active_and_shows_it_when_not(host):
    first = host.windows[0]
    host.toggle()
    assert first.isVisible() and len(host.windows) == 1
    activate(first)
    host.toggle()
    assert not first.isVisible()


def test_a_pinned_windows_activation_makes_its_capture_the_last_used(host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    first.pin()
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    assert host.last is second
    activate(first.pin_window)
    assert host.last is first


# ---- Drafts across windows (decision 1158) ----
def test_every_open_windows_draft_is_left_out_of_drafts(ctx, host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    assert first.keep_draft() and second.keep_draft()
    assert host.draft_ids() == {first.draft_id, second.draft_id}
    assert drafts.listed(ctx.data_root, but=host.draft_ids()) == [] and len(drafts.listed(ctx.data_root)) == 2
    assert [d.data["content"] for d in drafts.listed(ctx.data_root, but=first.draft_id)] == ["Call Dana about the crane"]
    host.drafts_changed()
    assert not first.drafts_button.isVisibleTo(first)  # none to open: both are open here
    second.hide()  # filed: its draft isn't open any more, and window 1's count follows
    assert first.drafts_button.isVisibleTo(first) and first.drafts_button.text() == "Drafts 1"


def test_a_draft_another_window_holds_is_brought_forward_there(ctx, host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    assert first.keep_draft()
    second.open_draft(first.draft_id)
    assert host.last is first and words(second) == "Call Dana about the crane" and second.draft_id != first.draft_id
    assert host.holding(first.draft_id) is first and words(first) == "Walkdown notes about the guards"


def test_quit_keeps_every_windows_capture(ctx, host):
    four_holding(host)
    host.keep_all()
    assert sorted(listed(ctx)) == sorted(["Walkdown notes about the guards", "Call Dana about the crane",
                                          "Check V-110's gasket", "Ask Mike for the lift plan"])


# ---- never deleted (decision 1157) ----
def test_window_1_keeps_its_title_and_handle_and_none_is_deleted(host):
    first = host.windows[0]
    handle = int(first.winId())
    windows = list(four_holding(host))
    for w in windows:
        w.close()  # the X hides it
    assert all(shiboken6.isValid(w) and not w.isVisible() for w in windows) and host.windows == windows
    assert int(first.winId()) == handle and first.windowTitle() == "Capture"


# ---- a save heard by every window (decision 1159) ----
def test_a_save_in_one_window_reaches_the_others_task_names(host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    first._items_timer.stop()  # its words read already: nothing reads the names again before the assert
    first._names = second._names = "read before the save"
    second.save()
    assert first._names is None and words(first) == "Walkdown notes about the guards"


def test_the_meeting_name_goes_to_save_only_when_typed(ctx, host):
    """Two discussions on one task in two windows: the name each window started with isn't sent, so Save numbers the
    second against the first (``save.meeting_name``)."""
    first = host.open(task=RIGGING, mode="note")
    first.toggle_meeting(focus=False)
    typed(first, "Crane booked for Tuesday")
    second = host.open(task=RIGGING, mode="note")
    second.toggle_meeting(focus=False)
    typed(second, "Slings ordered")
    assert second is not first and first.meet_name.text() == second.meet_name.text() == "2026-10-08 Discussion"
    assert first.draft().meeting_name == "" and second.draft().meeting_name == ""
    first.save()
    second.save()
    model = ctx.model()
    names = sorted(model.tasks[c].title for c in model.children_of(RIGGING))
    assert "2026-10-08 Discussion" in names and "2026-10-08 Discussion 2" in names
    third = host.open(task=RIGGING, mode="note")
    third.toggle_meeting(focus=False)
    third.meet_name.setText("Crane vendor call")
    third.meet_name.textEdited.emit("Crane vendor call")
    assert third.draft().meeting_name == "Crane vendor call"


# ---- where they open (decision 1160) ----
def test_a_window_opened_beside_another_cascades_32_px_within_the_screen(host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    at = first.pos()
    second = host.open(task=RIGGING, mode="note")
    assert first.pos() == at  # one already on screen stays where it is
    area = first.screen().availableGeometry()
    step = at + QPoint(capture_host.OFFSET, capture_host.OFFSET)
    expected = step if area.contains(QRect(step, second.size())) else area.topLeft() + QPoint(32, 32)
    assert second.pos() == expected
    third = CaptureWindow(host.ctx)
    try:
        assert host.where(third, QSize(200, 150)) == second.pos() + QPoint(32, 32)  # from the last one shown
    finally:
        third.deleteLater()
    second.hide()
    first.hide()
    assert host.where(second, second.size()) is None  # none on screen: the one window's place


def test_pinned_windows_stack_up_from_the_bottom_right(host):
    first = typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    first.pin()
    second = typed(host.open(task=RIGGING, mode="note"), "Call Dana about the crane")
    second.pin()
    a, b = first.pin_window.geometry(), second.pin_window.geometry()
    assert on_screen(first) and on_screen(second) and a.x() == b.x() and b.y() == a.y() - HEIGHT - STACK_GAP
    assert not a.intersects(b)


def test_four_pinned_on_a_short_screen_go_on_in_a_column_to_the_left(host, monkeypatch):
    """Offscreen's screen is 800 px tall: three fit one above another, the fourth starts a column to their left."""
    texts = ("Walkdown notes about the guards", "Call Dana about the crane", "Check V-110's gasket", "Ask Mike for the lift plan")
    for i, text in enumerate(texts):
        typed(host.open(task=RIGGING if i else INSTALLATION, mode="note"), text).pin()
    places = [w.pin_window.geometry() for w in host.windows]
    area = host.windows[0].screen().availableGeometry()
    assert all(area.contains(g) for g in places)
    assert not any(a.intersects(b) for i, a in enumerate(places) for b in places[i + 1:])
    rows = (area.height() - 16 + STACK_GAP) // (HEIGHT + STACK_GAP)  # how many fit one above another
    assert len({g.x() for g in places}) == (1 if rows >= 4 else 2)


def test_making_window_2_is_timed(host):
    typed(host.open(task=INSTALLATION, mode="note"), "Walkdown notes about the guards")
    host.open(task=RIGGING, mode="note")
    (took,) = host.made_ms
    assert 0 < took < 5000


def test_a_meeting_going_under_tasks_to_make_isnt_its_chains_tasks_meeting(host):
    """Release 5.328: the window whose meeting goes under a chain ending on a task isn't brought forward for that task's."""
    w = typed(host.open(task=INSTALLATION, meeting=True), "On the chain")
    w.task_box.set_chain([{"make": "order seals"}, {"task": INSTALLATION}], task_there=True)
    assert w.task == INSTALLATION and w.task_box.makes == ["order seals"] and w.meeting_on
    got = host.open(task=INSTALLATION, meeting=True)
    assert got is not w and got.meeting_task() == INSTALLATION
    typed(got, "Its own")
    assert host.open(task=INSTALLATION, meeting=True) is got  # its own is, as before
