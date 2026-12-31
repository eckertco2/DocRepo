"""Every meeting has a place (release 5.343, the design workspace's docs/mods/work-and-places-plan.md, decisions 1731, 1732,
1735, 1739 and 1740) in the windows, offscreen: Unfiled's group of meetings, File under… with its Undo, Save's question, the
Move follow-ups list, Discard's words, and every view drawn with a live meeting under a discarded task. ``test_meeting_place.py``
has the rest, without Qt. Every name is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from docrepo import drafts, edits, meeting_place, tasks  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, NewTaskFields, save_capture  # noqa: E402
from docrepo.ui import meeting_place as place_ui  # noqa: E402
from docrepo.ui import tidy_follow_ups  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.items_panel import ASKED_AT_SAVE  # noqa: E402
from docrepo.ui.tree_view import HTML_ROLE, KEY_ROLE  # noqa: E402
from docrepo.views import VIEWS  # noqa: E402
from notes_example import SETTINGS, build  # noqa: E402

NOW = datetime(2026, 11, 13, 9, 0)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    ex = build(conn, root, fs)
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.said = []
    w.say = lambda text, error=False: w.said.append((text, error))
    w.show_browse()
    yield w, capture, ex
    capture.deleteLater()


def new_task(w, title: str, parent: str | None = None, **fields) -> str:
    ctx = w.ctx
    made = save_capture(ctx.conn, ctx.data_root, ctx.fs, SETTINGS, CaptureDraft(content=title, task=parent, types={"new_task"},
                                                                              new_task=NewTaskFields(title=title, **fields)), NOW).created_task
    w.refresh()
    return made


def rows(w) -> list[tuple[object, str]]:
    tree = w.tree
    return [(tree.topLevelItem(i).data(0, KEY_ROLE), str(tree.topLevelItem(i).data(0, HTML_ROLE))) for i in range(tree.topLevelItemCount())]


def parents(conn, task_id: str) -> list[str]:
    m = Model(conn)
    return [m.task(p).title for p in m.parents_of(task_id)]


# ---- decision 1731 ----
def test_unfiled_looks_as_before_with_every_meeting_placed(setup):
    w, _capture, _ex = setup
    w.set_view("unfiled")
    assert [k[0] for k, _html in rows(w)] == ["capture"] * len(w.model().unfiled_captures()) and w.sel[0] == "capture"


def test_unfiled_lists_meetings_above_the_captures(setup):
    w, _capture, ex = setup
    old = new_task(w, "Vendor call", meeting=True, due="2026-11-04")
    new = new_task(w, "Site walk", meeting=True, due="2026-11-12")
    w.set_view("unfiled")
    got = rows(w)
    assert meeting_place.HEAD in got[0][1] and got[0][0] is None
    assert [k for k, _h in got[1:3]] == [("task", new), ("task", old)] and "Captures" in got[3][1] and got[4][0][0] == "capture"
    assert w.sel == ("task", new) and w.view == "unfiled"  # its page beside the list
    w.go_task(old)  # from its page or a double-click: still in Unfiled, which lists it
    assert w.view == "unfiled" and w.sel == ("task", old)
    w.go_task(ex.project)
    assert w.view == "tasks"


def test_unfiled_with_meetings_only(setup):
    w, _capture, ex = setup
    for c in w.model().unfiled_captures():
        edits.discard_capture(w.conn, w.ctx.data_root, w.ctx.fs, c.id, "Made by mistake", NOW, False)
    w.refresh()
    new_task(w, "Vendor call", meeting=True, due="2026-11-04")
    w.set_view("unfiled")
    assert len(rows(w)) == 2 and "Captures" not in rows(w)[0][1]


# ---- decision 1732 ----
def bar_buttons(w) -> list[QPushButton]:
    return [b for b in w.actions.findChildren(QPushButton) if meeting_place.FILE_UNDER in (b.text().strip(), b.accessibleName())]


def test_file_under_from_the_row_its_menu_and_the_bar(setup):
    w, _capture, ex = setup
    call = new_task(w, "Vendor call", meeting=True, due="2026-11-04")
    w.set_view("unfiled")
    offered = []
    w._pick_task = lambda anchor, picked, none, keep=None: offered.append((keep, picked))
    item = w.tree.topLevelItem(1)
    menu = w.tree.row_menu(item)
    line = [a for a in menu.actions() if a.text() == meeting_place.FILE_UNDER]
    assert len(line) == 1
    line[0].trigger()
    bar_buttons(w)[0].click()
    assert len(offered) == 2
    keep, picked = offered[0]
    assert keep(ex.project) and not keep(ex.kickoff) and not keep(call)
    picked(ex.project)
    assert parents(w.conn, call) == ["Cooling tower 2 rebuild"] and w.said[-1][0].startswith("Filed Vendor call under Cooling tower 2 rebuild")
    assert not any(meeting_place.HEAD in html for _k, html in rows(w))
    w._undo()
    assert parents(w.conn, call) == [] and any(meeting_place.HEAD in html for _k, html in rows(w))
    w.go_task(ex.kickoff)
    assert not bar_buttons(w)


# ---- decision 1735 ----
def ask(monkeypatch, answer) -> list:
    seen = []

    def run(dialog):
        seen.append(dialog)
        dialog.seen_go = dialog.go.toolTip()
        return answer(dialog)
    monkeypatch.setattr(place_ui, "run", run)
    return seen


def write_notes(capture, text: str, name: str = "Vendor call", task: str | None = None) -> None:
    capture.show_capture(task=task, meeting=True)
    capture.meet_name.setText(name)
    capture._meet_name_typed = True
    capture.content.setPlainText(text)
    capture.read_items()


def counts(conn) -> tuple[int, int]:
    return tuple(conn.execute("SELECT (SELECT COUNT(*) FROM tasks), (SELECT COUNT(*) FROM captures)").fetchone())


def test_save_asks_and_esc_saves_nothing(setup, monkeypatch):
    w, capture, ex = setup
    seen = ask(monkeypatch, lambda _d: False)
    write_notes(capture, "- Rigging plan @Tom\n- Crane survey @Mike")
    assert capture._follow_up_home_name() == ASKED_AT_SAVE == "asked at Save"
    before, files = counts(w.conn), sorted(p for p in w.ctx.data_root.rglob("*"))
    capture.save()
    assert len(seen) == 1 and [n.text() for n in seen[0].names] == ["Rigging plan", "Crane survey"]
    assert seen[0].seen_go == place_ui.QUICK and "Vendor call" in seen[0].text_label.text()
    assert counts(w.conn) == before and sorted(p for p in w.ctx.data_root.rglob("*")) == files
    assert capture.isVisible() and "Rigging plan" in capture.content.toPlainText()


def test_save_with_an_item_picked(setup, monkeypatch):
    w, capture, ex = setup

    def answer(d) -> bool:
        d.pick(ex.crane)
        assert d.go.toolTip() == "Put them under Crane for the fan lift" and d.file_too() and not d.tick.isHidden()
        return True
    ask(monkeypatch, answer)
    write_notes(capture, "- Rigging plan @Tom\n- Crane survey @Mike")
    capture.save()
    m = Model(w.conn)
    call = next(t.id for t in m.tasks.values() if t.title.endswith("Vendor call"))
    assert m.parents_of(call) == [ex.crane] and {m.task(x).title for x in m.children_of(ex.crane)} >= {"Rigging plan", "Crane survey"}
    assert m.unfiled_meetings() == []


def test_save_put_in_quick_tasks(setup, monkeypatch):
    w, capture, _ex = setup
    ask(monkeypatch, lambda _d: True)
    write_notes(capture, "- Rigging plan @Tom")
    capture.save()
    m = Model(w.conn)
    plan = max(t.id for t in m.tasks.values() if t.title == "Rigging plan")  # the sample has another
    assert parents(w.conn, plan) == ["Quick tasks"] and len(m.unfiled_meetings()) == 1


def test_save_with_a_home_asks_nothing(setup, monkeypatch):
    w, capture, ex = setup
    seen = ask(monkeypatch, lambda _d: False)
    write_notes(capture, "- Rigging plan @Tom", task=ex.project)
    capture.save()
    write_notes(capture, "Nothing to do.")
    capture.save()
    assert seen == [] and not capture.isVisible()


def dialog(w, n: int = 2) -> place_ui.WhereDialog:
    m = w.model()
    return place_ui.WhereDialog(w, m, "Vendor call", [meeting_place.Asked(f"Task {i + 1}") for i in range(n)],
                                lambda x: meeting_place.can_file_under(m, "", x))


def test_the_question_by_keys(setup):
    w, _capture, ex = setup
    d = dialog(w)
    d.show()
    assert d.list.isHidden() and d.go.isDefault() and d.go.isEnabled() and not d.file_too() and d.tick.isHidden()
    QTest.keyClicks(d.box, "crane")
    assert not d.list.isHidden() and not d.go.isEnabled()  # words that pick nothing yet say nowhere
    QTest.keyClick(d.box, Qt.Key.Key_Return)
    assert d.under == ex.crane and d.list.isHidden() and d.box.text() == "Crane for the fan lift" and d.go.isEnabled() and d.file_too()
    assert d.isVisible()  # the first Enter picked, it didn't save
    QTest.keyClick(d.box, Qt.Key.Key_Return)
    assert not d.isVisible() and d.result() == 1
    d.deleteLater()


def test_the_question_typed_over_and_words_that_find_nothing(setup):
    w, _capture, ex = setup
    d = dialog(w, 1)
    d.show()
    assert d.go.toolTip() == place_ui.QUICK_ONE and d.title_label.text() == "Where does this follow-up go?"
    d.pick(ex.crane)
    d.box.selectAll()
    QTest.keyClicks(d.box, "zzzz")
    QTest.keyClick(d.box, Qt.Key.Key_Return)
    assert d.under is None and d.isVisible() and not d.go.isEnabled()
    QTest.keyClick(d.box, Qt.Key.Key_Escape)  # the list
    assert d.isVisible() and d.list.isHidden()
    d.box.selectAll()
    QTest.keyClick(d.box, Qt.Key.Key_Backspace)
    assert d.go.isEnabled() and d.go.toolTip() == place_ui.QUICK_ONE
    QTest.keyClick(d.box, Qt.Key.Key_Escape)
    assert not d.isVisible() and d.result() == 0
    d.deleteLater()


def test_the_question_lists_no_one_off_meeting(setup):
    w, _capture, ex = setup
    d = dialog(w, 8)
    d.show()
    assert d.names[-1].text() == "and 3 more" and len(d.names) == 6
    QTest.keyClick(d.box, Qt.Key.Key_Down)
    d.box.setText("cooling tower")
    d.open_list()
    refs = [getattr(o, "ref", None) for o in d.list_rows()]
    assert ex.project in refs and ex.kickoff not in refs and ex.weekly not in refs
    d.deleteLater()


# ---- decision 1739 ----
def test_under_on_a_row_ticks_it_and_the_move_goes_there(setup):
    w, _capture, ex = setup
    call = new_task(w, "Vendor call", meeting=True, due="2026-11-04")
    hand = new_task(w, "Order the bolts", call)
    tasks.set_parents(w.conn, ex.fill, [ex.kickoff], at=NOW, via="test")
    w.refresh()

    def accept(d) -> bool:
        assert [i.text(0) for i in d.items] == ["Fill media order", "Order the bolts"]
        assert [i.text(2) for i in d.items] == ["Cooling tower 2 rebuild", "Quick tasks"]
        assert [i.checkState(0) for i in d.items] == [Qt.CheckState.Checked, Qt.CheckState.Unchecked]
        heads = [d.rows.topLevelItem(i).text(0) for i in range(d.rows.topLevelItemCount())]
        assert tidy_follow_ups.MADE_HEAD in heads and tidy_follow_ups.HAND_HEAD in heads
        assert not d.can_go_under(1, hand) and not d.can_go_under(1, ex.weekly) and d.can_go_under(1, ex.crane)
        assert d.move_button.text() == "Move 1"
        d.pick(1, ex.crane)
        assert d.items[1].checkState(0) == Qt.CheckState.Checked and d.move_button.text() == "Move 2"
        return True

    w.run_dialog = accept
    assert tidy_follow_ups.run(w, None)
    assert parents(w.conn, hand) == ["Crane for the fan lift"] and parents(w.conn, ex.fill) == ["Cooling tower 2 rebuild"]
    w._undo()
    assert parents(w.conn, hand) == ["Vendor call"] and parents(w.conn, ex.fill) == ["Cooling tower kickoff"]


# ---- decision 1740, and every reader ----
def test_discard_names_the_held_meetings_and_every_view_draws(setup):
    w, _capture, ex = setup
    job = new_task(w, "Crane survey")
    call = new_task(w, "Vendor call", job, meeting=True, due="2026-11-04")
    asked = []
    w.ask_reason = lambda title, text: asked.append(text) or "Made by mistake"
    w.go_task(job)
    w.discard_task(job)
    assert "One meeting under it was held and stays, listed in Unfiled" in asked[0] and "Vendor call" in asked[0]
    assert Model(w.conn).task(job).discarded and "Vendor call is in Unfiled now." in w.said[-1][0]
    for v in VIEWS:
        w.set_view(v.id)
        QApplication.processEvents()
    for task in (call, job):
        w.go_task(task)
        QApplication.processEvents()
        assert w.sel == ("task", task)
    w.set_view("tasks")
    w.go_task(call)
    w.search_box.setText("Vendor call")
    QApplication.processEvents()
    w.set_view("review")
    QApplication.processEvents()
    assert w.sel == ("task", call)  # the review's first step, Unfiled, on its first row
    w.bring_back_task(job)
    assert parents(w.conn, call) == ["Crane survey"]


def test_the_work_window_opens_on_a_meeting_with_no_place(setup):
    from docrepo.ui import workspace

    w, _capture, _ex = setup
    call = new_task(w, "Vendor call", meeting=True, due="2026-11-04")
    workspace.open_workspace(w, call)
    QApplication.processEvents()


# ---- the review of 5.343 ----
def press(d, *keys) -> None:
    for k in keys:
        QTest.keyClick(d.box, k)


def test_enter_takes_the_lit_row_and_only_that(setup):
    """What's lit is what Enter takes: Down lights a row at once, a click lights none until an arrow or typing."""
    w, _capture, _ex = setup
    d = dialog(w)
    d.show()
    press(d, Qt.Key.Key_Down)
    lit = d.list.current()
    assert d.list.currentRow() >= 0 and lit is not None
    press(d, Qt.Key.Key_Return)
    assert d.isVisible() and d.under == lit.ref and d.list.isHidden()
    d.pick(None)
    QTest.mouseClick(d.box, Qt.MouseButton.LeftButton)
    assert not d.list.isHidden() and d.list.currentRow() == -1
    press(d, Qt.Key.Key_Down)
    assert d.list.current().ref == lit.ref and d.list.currentRow() == d.list._first_from(0)
    press(d, Qt.Key.Key_Escape)
    QTest.mouseClick(d.box, Qt.MouseButton.LeftButton)
    press(d, Qt.Key.Key_Up)
    last = d.list.currentRow()
    assert last == max(i for i in range(d.list.count()) if d.list._first_from(i) == i)
    press(d, Qt.Key.Key_Escape)
    QTest.mouseClick(d.box, Qt.MouseButton.LeftButton)
    press(d, Qt.Key.Key_Return)  # nothing lit: the main button's, Quick tasks
    assert not d.isVisible() and d.result() == 1 and d.under is None
    d.deleteLater()


def test_the_question_fits_a_small_screen_with_its_list_open(setup, monkeypatch):
    """1920 by 1080 at Windows' 200% scaling is 960 by about 500."""
    from PySide6.QtCore import QRect

    class Small:
        def availableGeometry(self) -> QRect:  # noqa: N802 - Qt's name
            return QRect(0, 0, 960, 500)

    w, _capture, _ex = setup
    monkeypatch.setattr(place_ui.WhereDialog, "screen", lambda self: Small())
    d = dialog(w, 5)
    d.show()
    d.move(200, 100)
    press(d, Qt.Key.Key_Down)
    assert 3 <= d.list.max_rows < place_ui.LIST_ROWS and d.y() >= 0 and d.y() + d.height() <= 500 and d.list.current() is not None
    d.deleteLater()


def test_a_meeting_with_no_name_is_refused_before_anything_is_asked(setup, monkeypatch):
    w, capture, _ex = setup
    seen = ask(monkeypatch, lambda _d: True)
    write_notes(capture, "- Rigging plan @Tom", name="")
    before = counts(w.conn)
    capture.save()
    assert seen == [] and counts(w.conn) == before and "Name the meeting first" in capture.error.text() and not capture.error.isHidden()
    capture.meet_name.setText("Vendor call")
    capture.save()
    assert len(seen) == 1 and "Vendor call" in seen[0].text_label.text() and counts(w.conn) != before


def test_an_answer_is_kept_for_the_next_save_when_this_one_fails(setup, monkeypatch):
    from docrepo.save import SaveError
    from docrepo.ui import capture_window as cw

    w, capture, ex = setup
    seen = ask(monkeypatch, lambda d: d.pick(ex.crane) or True)
    write_notes(capture, "- Rigging plan @Tom\n- Crane survey @Mike")
    line = capture.item_cards.where_line
    assert line.text() == "Save asks where these follow-ups go" and not line.isHidden()
    real = cw.save_capture

    def fails(*a, **k):
        raise SaveError("capture.md couldn't be written.", "content")
    monkeypatch.setattr(cw, "save_capture", fails)
    capture.save()
    assert len(seen) == 1 and capture.isVisible() and line.text() == "Save puts them under Crane for the fan lift, as you answered"
    assert capture._follow_up_home_name() == "Crane for the fan lift"
    capture.meet_name.setText("Site walk")  # another meeting: asked again
    capture.save()
    assert len(seen) == 2
    monkeypatch.setattr(cw, "save_capture", real)
    capture.save()
    m = Model(w.conn)
    assert len(seen) == 2 and not capture.isVisible() and capture.where_answer is None
    assert {m.task(x).title for x in m.children_of(ex.crane)} >= {"Rigging plan", "Crane survey"} and m.unfiled_meetings() == []


def test_the_line_over_the_follow_ups_says_when_save_asks(setup):
    w, capture, ex = setup
    line = capture.item_cards.where_line
    for text, task, said in (("- Rigging plan @Tom", None, "Save asks where this follow-up goes"),
                             ("- Rigging plan @Tom\n- **t, Fix the pump **parent, Crane for the fan lift", None, "Save asks where 1 of them goes"),
                             ("- Rigging plan @Tom", ex.project, ""), ("Nothing to do.", None, ""),
                             ("**parent, Crane for the fan lift\n- Rigging plan @Tom", None, "")):
        write_notes(capture, text, task=task)
        assert (line.text(), line.isHidden()) == (said, not said), text
        capture.reset_draft()
        capture.hide()
    write_notes(capture, "- **t, Fix the pump **parent, Crane for the fan lift")
    assert "Crane for the fan lift" in capture.item_cards.task_rows[0].facts and ASKED_AT_SAVE not in capture.item_cards.task_rows[0].facts


def test_the_next_row_is_shown_once_a_meeting_is_filed(setup):
    w, _capture, ex = setup
    calls = [new_task(w, f"Vendor call {i}", meeting=True, due=f"2026-11-0{i}") for i in (1, 2, 3)]  # listed 3, 2, 1
    w.set_view("unfiled")
    w.select("task", calls[2], update_list=True)
    assert place_ui.do_file(w, calls[2], ex.project) and w.sel == ("task", calls[1])
    w._undo()
    assert w.sel == ("task", calls[2])
    w.select("task", calls[0], update_list=True)
    assert place_ui.do_file(w, calls[1], ex.project) and w.sel == ("task", calls[0])  # another row's: the page stays
    assert place_ui.do_file(w, calls[0], ex.project) and w.sel[0] == "capture"  # then the captures
    w.go_task(calls[2])
    w.view = "tasks"
    assert place_ui.do_file(w, calls[2], ex.project) and w.sel == ("task", calls[2])


def test_a_discard_that_can_t_be_says_so_without_asking(setup):
    w, _capture, _ex = setup
    job = new_task(w, "Crane survey")
    new_task(w, "Crane briefing", job, meeting=True, due="2026-11-20")
    asked = []
    w.ask_reason = lambda title, text: asked.append(text) or "Made by mistake"
    w.discard_task(job)
    assert asked == [] and "not held yet: Crane briefing" in w.said[-1][0] and w.said[-1][1] and not Model(w.conn).task(job).discarded


def test_a_draft_reopened_with_the_question_pending_asks_again(setup, monkeypatch):
    w, capture, ex = setup
    answers = [False, True]
    seen = ask(monkeypatch, lambda d: answers.pop(0))
    write_notes(capture, "- Rigging plan @Tom")
    before = counts(w.conn)
    capture.save()
    assert capture.where_answer is None and capture.file_draft() and not capture.content.toPlainText().strip()
    capture.open_draft(drafts.listed(w.ctx.data_root)[0].id)
    assert capture.item_cards.where_line.text() == "Save asks where this follow-up goes" and counts(w.conn) == before
    capture.save()
    m = Model(w.conn)
    assert len(seen) == 2 and [t.title for t in m.unfiled_meetings()] == [seen[1].text_label.text().split(" isn’t")[0]]


def test_the_question_from_a_pinned_window(setup, monkeypatch):
    w, capture, ex = setup
    seen = ask(monkeypatch, lambda _d: False)
    write_notes(capture, "- Rigging plan @Tom")
    capture.pin()
    before = counts(w.conn)
    capture.save()
    assert len(seen) == 1 and seen[0].parent() is capture.pin_window and capture.pinned and counts(w.conn) == before
    seen[:] = ask(monkeypatch, lambda d: d.pick(ex.crane) or True)
    capture.save()
    assert counts(w.conn) != before and Model(w.conn).unfiled_meetings() == []


def test_notes_that_aren_t_a_meetings_are_never_asked_about(setup, monkeypatch):
    """A note split by its # tasks, and one whose Outlook event is made a meeting at Save: its tasks go where they always did."""
    from datetime import date

    from docrepo import meetings
    from docrepo.save import CaptureDraft

    w, _capture, ex = setup
    conn, ctx = w.conn, w.ctx
    m = Model(conn)
    split = CaptureDraft(content="#Fill media order\n- Rigging plan @Tom\n\n#Crane for the fan lift\n- Crane survey @Mike",
                         refs={"#fill media order": ex.fill, "#crane for the fan lift": ex.crane})
    assert meeting_place.asked(m, SETTINGS, split, NOW.date()) == []
    r = save_capture(conn, ctx.data_root, ctx.fs, SETTINGS, split, NOW)
    m = Model(conn)
    made = {m.task(m.captures[c].created_task).title: m.parents_of(m.captures[c].created_task) for c in r.items if m.captures[c].created_task}
    assert made == {"Rigging plan": [ex.fill], "Crane survey": [ex.crane]}
    event = meetings.NewMeeting(date(2026, 11, 20), "Vendor call").value
    draft = CaptureDraft(content="Ask about the hook.\n- Rigging plan @Tom", agenda=[event])
    assert meeting_place.asked(m, SETTINGS, draft, NOW.date()) == []
    r = save_capture(conn, ctx.data_root, ctx.fs, SETTINGS, draft, NOW)
    m = Model(conn)
    assert len(m.unfiled_meetings()) == 1 and "Vendor call" in m.unfiled_meetings()[0].title
    assert [parents(conn, m.captures[c].created_task) for c in r.items if m.captures[c].created_task] == [["Quick tasks"]]
