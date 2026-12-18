"""The sort's review, offscreen (release 5.264, the email intake's release D; the design workspace's
``docs/mods/email-intake-plan.md``, decisions 1219 to 1225): the steps a found sort runs and the toast after them, with
Undo and Review; the Unfiled band; the review window's emails (Enter, typing and picking, a new task, Delete, Space, F2,
Ctrl+Z), its decisions and tasks (ticks, a wait with no Who, Make and its Undo), its Done screen and No sort yet; a filed
email's page; and the Execution wheel's Review the sort. Since release 5.281 (the sorter in batches; the design workspace's
``docs/mods/memos-2026-12-16-plan.md``, decisions 1353 and 1354): NOT PLACED, a joined sort's title counting its files,
and the unfiled list written when the window closes after a leave. Every email, name and ID here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton  # noqa: E402

from docrepo import sort_apply  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import sort_review  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_sort_apply import sort_text  # noqa: E402
from unfiled_emails import FAN_GEARBOX, INSTALLATION, REACTOR, RIGGING, SEAL_ORDER, make  # noqa: E402

NOW = datetime(2026, 10, 8, 7, 45)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def world(qapp, sample_root, tmp_path):
    conn, root, fs = sample_root
    made = make(sample_root)
    folder = tmp_path / "Copilot"
    folder.mkdir()
    settings = Settings(me="P001", copilot_folder=str(folder))
    ctx = AppContext(conn, root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.show_browse("unfiled")
    yield SimpleNamespace(conn=conn, root=root, fs=fs, folder=folder, made=made, ctx=ctx, browse=browse)
    review = sort_review.review_of(browse)
    if review is not None:
        review.close()
        review.deleteLater()
    browse.meetings_timer.stop()
    capture._draft_timer.stop()
    capture.hide()
    capture.deleteLater()
    browse.hide()
    browse.deleteLater()


def found(w, text: str | None = None, name: str = "email-sort-2026-10-08-0742.json") -> sort_apply.Found:
    """A sort file dropped in Copilot's folder, found as the tick finds it, and its steps run (each at once here)."""
    (w.folder / name).write_text(text if text is not None else sort_text(w.made), encoding="utf-8")
    [f] = sort_apply.find_new(w.conn, w.root, w.fs, w.ctx.settings, NOW)
    sort_review.run_found(w.browse, f, lambda work: work())
    return f


def states(w, sort_id: int) -> dict[tuple[str, int], str]:
    return {x.key: x.state for x in sort_apply.items_of(w.conn, sort_id)}


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier, text: str = "") -> None:
    QTest.keyClick(widget, k, mods) if not text else QTest.keyClicks(widget, text)


def texts(widget) -> list[str]:
    QApplication.processEvents()  # a widget added to a showing one is shown by a posted event
    return [lb.text() for lb in widget.findChildren(QLabel) if lb.isVisibleTo(widget) and lb.text()]


def bands(w) -> list[QFrame]:
    QApplication.processEvents()
    return [b for b in w.browse.findChildren(QFrame, "sortBand") if b.isVisibleTo(w.browse)]


# ---- the steps, the toast and the band (decisions 1216, 1220 and 1221) ----
def test_the_toast_says_what_the_sort_did_with_undo_and_review(world):
    f = found(world)
    toast = world.browse.toast
    assert toast.label.text() == "The sort filed 1 email and put aside 1. The rest wait for you."
    assert toast.offers_undo() and toast.extra.isVisibleTo(world.browse) and toast.extra.text() == "Review"
    toast.extra.click()
    review = sort_review.review_of(world.browse)
    assert review is not None and review.isVisible() and review.title.text() == "The sort of Thu 8 Oct, 07:42"
    assert states(world, f.sort)[("email", 0)] == "filed"


def test_the_toast_s_undo_undoes_the_lot(world):
    f = found(world)
    world.browse.toast.undo.click()
    assert states(world, f.sort)[("email", 0)] == "waiting" and states(world, f.sort)[("email", 1)] == "waiting"
    assert world.browse.toast.label.text() == "Undid 2: they wait for you in the review."


def test_a_file_that_fails_says_so_as_an_error(world):
    found(world, "not JSON at all", name="email-sort-2026-10-08-0650.json")
    toast = world.browse.toast
    assert toast.error and toast.label.text().startswith("The sort file of 06:50 couldn't be used:")
    assert not toast.extra.isVisibleTo(world.browse)


def test_nothing_pops_up_while_the_browse_window_is_hidden(world):
    world.browse.hide()
    world.browse.toast.dismiss()
    found(world)
    assert world.browse.toast.isHidden() and world.browse.dirty


def test_the_unfiled_band_while_something_waits(world):
    f = found(world)
    world.browse.refresh()
    [band] = bands(world)
    assert texts(band) == ["The sort of 07:42 is in",
                           "It filed 1 email it was sure of and put aside 1 as not work. 1 email, 1 decision and 2 tasks wait for your yes."]
    buttons = {b.text(): b for b in band.findChildren(QPushButton)}
    assert set(buttons) == {"Undo the 2", "Review"}
    buttons["Undo the 2"].click()
    assert states(world, f.sort)[("email", 0)] == "waiting"
    world.browse.refresh()
    [band] = bands(world)
    assert {b.text() for b in band.findChildren(QPushButton)} == {"Review"}  # nothing left to undo at once
    # With nothing waiting, no band.
    sort_apply.leave(world.conn, f.sort, 0, NOW)
    sort_apply.leave(world.conn, f.sort, 1, NOW)
    sort_apply.leave(world.conn, f.sort, 2, NOW)
    for part, pos in (("decision", 0), ("task", 0), ("task", 1)):
        sort_apply.decline(world.conn, f.sort, part, pos, NOW)
    world.browse.refresh()
    assert not bands(world)


# ---- the review's emails (decision 1222) ----
def review_open(w) -> sort_review.SortReview:
    return sort_review.open_review(w.browse)


def test_the_emails_tab_groups_and_the_selected_row_shows_its_keys(world):
    found(world)
    review = review_open(world)
    assert review.tabs.tabText(0) == "Emails 1" and review.tabs.tabText(1) == "Decisions and tasks 3"
    assert review.line.text() == "3 emails sorted. When it came in, DocRepo filed the 1 sure one and put aside 1 sure as not work."
    assert review.undo_button.text() == "Undo those 2" and review.undo_button.isVisibleTo(review)
    words = texts(review.body)
    assert "LIKELY · 1" in words and "New task" in words and "Pump trial on the old seals" in words and "Likely" in words
    assert "“keep running on the old seals until Thursday”" in words
    assert any(t.startswith("Enter  Make it and file it there") for t in words)  # the selected row's keys
    assert review.footer.text() == "1 email to review."


def test_enter_does_the_proposal_and_ctrl_z_undoes_it(world):
    f = found(world)
    review = review_open(world)
    key(review.body, Qt.Key.Key_Return)
    item = sort_apply.get_item(world.conn, f.sort, "email", 2)
    assert item.state == "accepted" and world.ctx.model().task(item.made).title == "Pump trial on the old seals"
    assert any(t.startswith("New task Pump trial on the old seals, filed there") for t in texts(review.body))
    assert review.footer.text() == "0 emails to review, 1 done here. Ctrl+Z undoes the last."
    key(review.body, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert sort_apply.get_item(world.conn, f.sort, "email", 2).state == "waiting"
    assert world.ctx.model().task(item.made).discarded


def test_f2_retypes_the_new_task_s_title(world):
    f = found(world)
    review = review_open(world)
    key(review.body, Qt.Key.Key_F2)
    assert review.editing is not None
    review.editing.setText("Pump trial, old seals")
    key(review.editing, Qt.Key.Key_Return)
    assert "Pump trial, old seals" in texts(review.body)
    key(review.body, Qt.Key.Key_Return)
    item = sort_apply.get_item(world.conn, f.sort, "email", 2)
    assert item.state == "changed" and world.ctx.model().task(item.made).title == "Pump trial, old seals"


def test_a_redraw_builds_again_only_the_rows_that_change(world):
    """Release 5.281's fixes: after Enter, the email rows still waiting are the same rows, left where they were; a row that
    held F2's editor is built afresh; Ctrl+Z brings the email's row back."""
    m = world.made
    text = sort_text(m, emails=[
        {"capture": m.crane, "task": RIGGING, "confidence": "likely", "reason": "The crane booking", "quote": "the crane is booked for Tuesday"},
        {"capture": m.seals, "project": REACTOR, "new_task": "Pump trial on the old seals", "confidence": "likely", "reason": "Seals",
         "quote": "keep running on the old seals until Thursday"}], decisions=[], tasks=[])
    f = found(world, text)
    review = review_open(world)
    crane, seals = review.rows
    key(review.body, Qt.Key.Key_Return)  # the crane email filed on the rigging plan
    assert sort_apply.get_item(world.conn, f.sort, "email", 0).state == "accepted"
    assert review.rows == [seals] and review.body_lay.indexOf(seals) > 0
    key(review.body, Qt.Key.Key_F2)
    key(review.editing, Qt.Key.Key_Escape)
    [again] = review.rows
    assert again is not seals and review.editing is None and "Pump trial on the old seals" in texts(review.body)
    key(review.body, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert [r.key for r in review.rows] == [("email", 0), ("email", 1)] and review.rows[1] is again
    QApplication.processEvents()  # a row put in the list is shown by a posted event
    assert not any(isinstance(w, sort_review._Row) and w.isHidden() for w in review.body.findChildren(QFrame)
                   if review.body_lay.indexOf(w) >= 0)


def test_typing_opens_the_hash_list_and_a_pick_files_it_there(world):
    f = found(world)
    review = review_open(world)
    key(review.body, None, text="i")
    picker = review.picker
    assert isinstance(picker, sort_review.EmailPicker) and picker.isVisible() and picker.search.text() == "i"
    picker.search.setText("Installation")
    rows = picker.rows()
    assert rows[-1].label == "New task “Installation” under a task or project…"
    picker.pick(INSTALLATION)
    item = sort_apply.get_item(world.conn, f.sort, "email", 2)
    assert (item.state, item.chosen) == ("changed", INSTALLATION)


def test_the_last_line_makes_a_new_task_under_the_one_picked_next(world):
    f = found(world)
    review = review_open(world)
    key(review.body, None, text="O")
    picker = review.picker
    picker.search.setText("Order new seals")
    picker._chosen(picker.rows()[-1])
    second = review.picker
    assert second is not picker and second.isVisible() and "Order new seals" in second.hint
    second.pick(REACTOR)
    item = sort_apply.get_item(world.conn, f.sort, "email", 2)
    m = world.ctx.model()
    assert item.state == "changed" and m.task(item.made).title == "Order new seals" and m.parents_of(item.made) == [REACTOR]


def test_delete_leaves_it_and_space_shows_its_capture(world):
    f = found(world)
    review = review_open(world)
    key(review.body, Qt.Key.Key_Space)
    assert world.browse.sel == ("capture", world.made.seals)
    key(review.body, Qt.Key.Key_Delete)
    assert sort_apply.get_item(world.conn, f.sort, "email", 2).state == "left"
    assert any(t == "Left unfiled" for t in texts(review.body))


def test_the_header_s_undo(world):
    f = found(world)
    review = review_open(world)
    review.undo_button.click()
    assert states(world, f.sort)[("email", 0)] == "waiting"
    assert review.tabs.tabText(0) == "Emails 3" and not review.undo_button.isVisibleTo(review)
    assert review.line.text() == "3 emails sorted. What DocRepo did when it came in was undone; those wait below."


# ---- the review's decisions and tasks (decision 1222) ----
def test_space_ticks_a_wait_needs_its_who_and_make_makes_them(world):
    f = found(world)
    review = review_open(world)
    review.tabs.setCurrentIndex(1)
    assert "DECISIONS · 1" in texts(review.body) and "TASKS · 2" in texts(review.body)
    assert review.make_button.text() == "Make the 0 ticked" and not review.make_button.isEnabled()
    for _ in range(3):
        key(review.body, Qt.Key.Key_Space)
        key(review.body, Qt.Key.Key_Down)
    assert review.make_button.text() == "Make the 3 ticked"
    # Who taken off the wait: it can't be ticked.
    review.who[("task", 1)] = None
    assert not review.set_tick(("task", 1), True)
    assert review.toast.error and review.toast.label.text() == sort_review.NO_WHO
    review.who.pop(("task", 1))
    review.set_tick(("task", 1), True)
    key(review.body, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert {k: v for k, v in states(world, f.sort).items() if k[0] != "email"} == {("decision", 0): "made", ("task", 0): "made", ("task", 1): "made"}
    assert review.toast.label.text() == "Made 1 decision, 1 task and 1 wait." and review.toast.offers_undo()
    review.toast.undo.click()
    assert {k: v for k, v in states(world, f.sort).items() if k[0] != "email"} == {("decision", 0): "waiting", ("task", 0): "waiting", ("task", 1): "waiting"}


def test_f2_edits_the_words_and_typing_moves_it_to_another_task(world):
    f = found(world)
    review = review_open(world)
    review.tabs.setCurrentIndex(1)
    key(review.body, Qt.Key.Key_F2)
    review.editing.setText("Run on the old seals to Thursday")
    key(review.editing, Qt.Key.Key_Return)
    key(review.body, None, text="r")
    review.picker.pick(RIGGING)
    assert "on Rigging plan" in " ".join(texts(review.body))
    key(review.body, Qt.Key.Key_Space)
    review.make_ticked()
    item = sort_apply.get_item(world.conn, f.sort, "decision", 0)
    assert item.state == "made" and item.changes == {"words": "Run on the old seals to Thursday", "task": RIGGING}


def test_delete_leaves_a_proposal_and_ctrl_z_brings_it_back(world):
    f = found(world)
    review = review_open(world)
    review.tabs.setCurrentIndex(1)
    key(review.body, Qt.Key.Key_Delete)
    assert sort_apply.get_item(world.conn, f.sort, "decision", 0).state == "left"
    key(review.body, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert sort_apply.get_item(world.conn, f.sort, "decision", 0).state == "waiting"


# ---- done, no sort, the page and the wheel (decisions 1222, 1223 and 1225) ----
def test_the_done_screen_and_no_sort_yet(world):
    review = review_open(world)
    assert review.title.text() == "Review the sort" and sort_apply.NO_SORT in texts(review.body)
    f = found(world)
    for pos in (2,):
        sort_apply.leave(world.conn, f.sort, pos, NOW)
    for part, pos in (("decision", 0), ("task", 0), ("task", 1)):
        sort_apply.decline(world.conn, f.sort, part, pos, NOW)
    review.redraw()
    assert review.title.text() == "The sort of Thu 8 Oct is done" and not review.tabs.isVisibleTo(review)
    assert "1 email filed: 1 as the sort came in" in texts(review.body)


def test_esc_closes_it(world):
    found(world)
    review = review_open(world)
    key(review.body, Qt.Key.Key_Escape)
    assert not review.isVisible()


def test_a_filed_email_s_page_says_how_it_was_filed(world):
    found(world)
    html = world.browse.pages().capture_page(world.made.crane, "")
    assert "By the sort of Thu 8 Oct, 07:42, as sure: A reply in the crane booking thread" in html
    assert "Its words" in html and "the crane is booked for Tuesday" in html
    assert "By the sort" not in world.browse.pages().capture_page(world.made.filed, "")


def test_the_wheel_s_review_the_sort_opens_it(world):
    from docrepo.ui.wheel_commands import REGISTRY

    found(world)
    REGISTRY["sort.review"].run(SimpleNamespace(browse=world.browse), {})
    review = sort_review.review_of(world.browse)
    assert review is not None and review.isVisible()
    assert sort_review.open_review(world.browse) is review  # one at a time: a second open raises it


# ---- closed tasks in the review's pickers (release 5.271, decisions 1334 and 1335) ----
def labels(picker) -> list[str]:
    return [r.label for r in picker.rows()]


def test_an_email_s_picker_finds_a_closed_task_and_files_it_there(world):
    f = found(world)
    review = review_open(world)
    key(review.body, None, text="o")
    picker = review.picker
    assert isinstance(picker, sort_review.ReviewPicker) and picker.closed_too
    picker.search.setText("Order spare")
    assert "Order spare mechanical seal (closed)" in labels(picker)
    picker.pick(SEAL_ORDER)
    item = sort_apply.get_item(world.conn, f.sort, "email", 2)
    m = world.ctx.model()
    assert (item.state, item.chosen) == ("changed", SEAL_ORDER)
    assert m.captures[world.made.seals].filed_to == SEAL_ORDER and m.task(SEAL_ORDER).state == "Closed"  # filing reopens nothing
    assert "Filed to Order spare mechanical seal (closed)" in texts(review.body)


def test_a_closed_top_level_task_is_found_and_right_lists_closed_subtasks(world):
    found(world)
    review = review_open(world)
    key(review.body, None, text="c")
    picker = review.picker
    picker.search.setText("Cooling tower")
    assert labels(picker) == ["Cooling tower fan gearbox (closed)", "New task “Cooling tower” under a task or project…"]
    picker.search.setText("Reactor impeller")
    assert picker.list.current().ref == REACTOR
    QTest.keyClick(picker.search, Qt.Key.Key_Right)
    assert picker.list.depth == 1
    assert labels(picker)[1:] == ["Order spare mechanical seal (closed)", "Installation", "Vendor drawing package", "Draft monitoring plan"]


def test_other_pickers_still_leave_closed_tasks_out(world):
    from docrepo.ui.task_picker import NO_MATCH, TaskPicker

    picker = TaskPicker(world.browse, world.ctx.model, none_entry=None)
    picker._opening()
    picker.search.setText("Order spare")
    assert labels(picker) == [NO_MATCH]
    picker.search.setText("Reactor impeller")
    QTest.keyClick(picker.search, Qt.Key.Key_Right)
    assert "Order spare mechanical seal (closed)" not in labels(picker) and "Installation" in labels(picker)
    picker.close()
    picker.deleteLater()


def test_a_new_task_s_parent_may_be_closed(world):
    f = found(world)
    review = review_open(world)
    key(review.body, None, text="O")
    review.picker.search.setText("Old seal returns")
    review.picker._chosen(review.picker.rows()[-1])
    second = review.picker
    assert isinstance(second, sort_review.ReviewPicker) and not isinstance(second, sort_review.EmailPicker)
    second.search.setText("Cooling tower")
    assert labels(second) == ["Cooling tower fan gearbox (closed)"]
    second.pick(FAN_GEARBOX)
    item = sort_apply.get_item(world.conn, f.sort, "email", 2)
    m = world.ctx.model()
    assert m.task(item.made).title == "Old seal returns" and m.parents_of(item.made) == [FAN_GEARBOX]


def test_a_proposal_moves_onto_a_closed_task(world):
    f = found(world)
    review = review_open(world)
    review.tabs.setCurrentIndex(1)
    key(review.body, None, text="c")
    picker = review.picker
    assert isinstance(picker, sort_review.ReviewPicker) and not isinstance(picker, sort_review.EmailPicker)
    picker.search.setText("Cooling tower")
    picker.pick(FAN_GEARBOX)
    assert "on Cooling tower fan gearbox" in " ".join(texts(review.body))
    key(review.body, Qt.Key.Key_Space)
    review.make_ticked()
    item = sort_apply.get_item(world.conn, f.sort, "decision", 0)
    assert item.state == "made" and item.changes["task"] == FAN_GEARBOX


# ---- the sorter in batches (release 5.281) ----
def test_an_email_not_placed_is_listed_before_the_check_dropped(world):
    """Decision 1353: NOT PLACED, before THE CHECK DROPPED, "No proposal" and the sorter's reason; Enter says to type."""
    text = sort_text(world.made, emails=[
        {"capture": world.made.news, "unplaced": True, "reason": "No thread or task it fits"},
        {"capture": world.made.seals, "task": REACTOR, "confidence": "likely", "reason": "Seals", "quote": "words it never said"}],
        decisions=[], tasks=[])
    f = found(world, text)
    review = review_open(world)
    words = texts(review.body)
    assert "NOT PLACED · 1" in words and "THE CHECK DROPPED · 1" in words
    assert words.index("NOT PLACED · 1") < words.index("THE CHECK DROPPED · 1")
    assert "The sorter couldn't place it: No thread or task it fits" in words and words.count("No proposal") == 2
    key(review.body, Qt.Key.Key_Return)
    assert review.toast.label.text().startswith("The sorter couldn't place this one, so it has no proposal")
    assert sort_apply.get_item(world.conn, f.sort, "email", 0).state == "waiting"
    key(review.body, None, text="i")
    review.picker.search.setText("Installation")
    review.picker.pick(INSTALLATION)
    assert sort_apply.get_item(world.conn, f.sort, "email", 0).state == "changed"
    assert world.ctx.model().captures[world.made.news].filed_to == INSTALLATION


def test_a_joined_sort_s_title_counts_its_files(world):
    """Decision 1354: a second file found while the sort waits joins it, and the title says so."""
    first = found(world)
    second = found(world, sort_text(world.made, emails=[], decisions=[], tasks=[]), name="email-sort-2026-10-08-0800-b02.json")
    assert second.sort == first.sort
    review = review_open(world)
    assert review.title.text() == "The sort of Thu 8 Oct, 07:42, and 1 more file"
    assert review.line.text() == "3 emails sorted. When they came in, DocRepo filed the 1 sure one and put aside 1 sure as not work."


def test_the_unfiled_list_is_written_when_the_review_closes_after_a_leave(world):
    from docrepo import unfiled_page

    f = found(world)
    page = world.root.joinpath(*unfiled_page.UNFILED_PAGE)
    assert "1 waiting in the review, 0 left by you." in page.read_text(encoding="utf-8")
    review = review_open(world)
    key(review.body, Qt.Key.Key_Delete)
    assert sort_apply.get_item(world.conn, f.sort, "email", 2).state == "left"
    review.close()
    assert "0 waiting in the review, 1 left by you." in page.read_text(encoding="utf-8")


def test_a_proposal_onto_a_closed_task_says_so_and_enter_files_it(world):
    """Decision 1355: the seals email was sent 2026-10-06, so a task closed on 2026-10-07 may take it."""
    world.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-07' WHERE id = ?", (INSTALLATION,))
    world.conn.commit()
    text = sort_text(world.made, emails=[{"capture": world.made.seals, "task": INSTALLATION, "confidence": "likely",
                                          "reason": "The install", "quote": "the replacement seals ship Thursday"}],
                     decisions=[], tasks=[])
    f = found(world, text)
    review = review_open(world)
    title = world.ctx.model().task(INSTALLATION).title
    assert f"{title} (closed)" in texts(review.body)
    key(review.body, Qt.Key.Key_Return)
    assert sort_apply.get_item(world.conn, f.sort, "email", 0).state == "accepted"
    m = world.ctx.model()
    assert m.captures[world.made.seals].filed_to == INSTALLATION and m.task(INSTALLATION).state == "Closed"


def test_a_decision_on_a_closed_task_says_so_and_one_dropped_says_why(world):
    """Release 5.285 (decision 1374): a decision kept on a closed task, its email sent before the task closed, has
    "(closed)" after the task's title in its grey line, as an email's proposal has; one dropped because the task closed
    before its email was sent says that under THE CHECK DROPPED."""
    world.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-07' WHERE id = ?", (INSTALLATION,))
    world.conn.commit()
    text = sort_text(world.made, emails=[
        {"capture": world.made.seals, "task": INSTALLATION, "confidence": "likely", "reason": "The install",
         "quote": "the replacement seals ship Thursday"},
        {"capture": world.made.crane, "task": RIGGING, "confidence": "likely", "reason": "The crane", "quote": "the crane is booked for Tuesday"}],
        decisions=[{"capture": world.made.seals, "task": INSTALLATION, "decision": "Run on the old seals until Thursday", "by": "Priya",
                    "quote": "Let's keep running on the old seals until Thursday."},
                   {"capture": world.made.crane, "task": SEAL_ORDER, "decision": "Crane booked for Tuesday", "by": "",
                    "quote": "the crane is booked for Tuesday"}], tasks=[])
    f = found(world, text)
    m = world.ctx.model()
    kept = sort_apply.get_item(world.conn, f.sort, "decision", 0)
    title = m.task(INSTALLATION).title
    assert (kept.state, kept.dropped) == ("waiting", None)
    line = sort_review.decision_line(m, kept, INSTALLATION, True)
    assert line.startswith(f"by Priya Shah · on {title} (closed) · from ")
    assert f"on {m.task(RIGGING).title} ·" in sort_review.decision_line(m, kept, RIGGING, False)  # an open task: no mark
    review = review_open(world)
    review.tabs.setCurrentIndex(1)
    assert any(f"on {title} (closed)" in t for t in texts(review.body))
    gone = sort_apply.get_item(world.conn, f.sort, "decision", 1)
    assert (gone.state, gone.dropped) == ("dropped", "not-open")
    found_items = sort_apply.items_of(world.conn, f.sort)
    assert sort_review.dropped_line(m, found_items) == (
        f"The check dropped 1 decision on the other tab too: the task it named, {m.task(SEAL_ORDER).title}, closed before the "
        "email was sent.")
