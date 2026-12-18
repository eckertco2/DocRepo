"""Release 5.223, the two agenda gaps closed, offscreen with a made-up calendar (the design workspace's
``docs/mods/calendar-agendas-plan.md``, decision 984): Discussion or meeting on a Today meeting's row linked to a person (a
one-to-one) or to a task that isn't a meeting brings that agenda into the capture window's notes: its panel, Start from the
agenda, the ticks, Save and the draft. Every subject, place and name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import agenda, drafts, meetings  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.meetings import Appointment, TodayCalendar  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import ACTIONS_ROLE, LINE_ROLE  # noqa: E402

NOW = datetime(2026, 10, 8, 10, 40)
TOM, RIGGING, BUSINESS = "P003", "T000012", "T000010"
ONE_TO_ONE, REVIEW, WEEKLY, WALKDOWN = "Tom / Me: weekly 1:1", "Rigging plan review", "Business team meeting", "Basin walkdown"


def at(h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, 8, h, m)


APPTS = [
    Appointment(REVIEW, at(11), at(11, 30), "Teams"),
    Appointment(WEEKLY, at(12), at(13), "Conf room B", recurring=True),
    Appointment(ONE_TO_ONE, at(13, 30), at(14), "Tom's office", recurring=True),
    Appointment(WALKDOWN, at(15), at(16), "Basin 2"),
]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    c = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: None, now=lambda: NOW)
    c.calendar = TodayCalendar(read=lambda day: list(APPTS))
    meetings.set_link(conn, ONE_TO_ONE, TOM, NOW)
    meetings.set_link(conn, REVIEW, RIGGING, NOW)  # Rigging plan isn't a meeting
    meetings.set_link(conn, WEEKLY, BUSINESS, NOW)
    return c


@pytest.fixture
def browse(ctx):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse("today")
    yield w
    w.meetings_timer.stop()
    capture._draft_timer.stop()
    capture.hide()
    capture.deleteLater()
    w.deleteLater()


def notes(browse, subject: str) -> None:
    """Discussion or meeting on the row of that subject."""
    row = next(i for i in browse.tree.items() if (line := i.data(0, LINE_ROLE)) is not None and line.title == subject)
    dict((a[0], a[1]) for a in row.data(0, ACTIONS_ROLE).actions)["Discussion or meeting"]()


def add(conn, target: str, note: str) -> int:
    return agenda.add_item(conn, subject=None, target=target, note=note, added="2026-10-08 09:00:00", added_by="test")


def boxes(cap) -> dict[str, object]:
    return {b.text(): b for b in cap.agenda_panel.boxes.values()}


# ---- what each row passes (the pinned options) ----
def test_each_rows_notes_pass_the_agenda_it_brings(browse, monkeypatch):
    opened = []
    monkeypatch.setattr(browse, "open_capture", lambda **options: opened.append(options))
    for subject in (ONE_TO_ONE, REVIEW, WEEKLY):
        notes(browse, subject)
    meetings.remove_link(browse.conn, meetings.subject_key(ONE_TO_ONE))
    browse.render_list()
    notes(browse, ONE_TO_ONE)  # not linked any more: no agenda
    # since release 5.232 (decision 983) each with an agenda starts its notes from it (``start_agenda``)
    assert opened == [
        {"meeting": True, "meeting_name": "2026-10-08 Tom / Me: weekly 1:1", "agenda_from": TOM, "start_agenda": True},  # a one-to-one: the person
        {"task": RIGGING, "meeting": True, "meeting_name": "2026-10-08 Rigging plan review", "agenda_from": RIGGING,
         "start_agenda": True},  # a task, no meeting
        {"task": BUSINESS, "meeting": True, "start_agenda": True},  # a meeting task: its own agenda, as before
        {"meeting": True, "meeting_name": "2026-10-08 Tom / Me: weekly 1:1"},
    ]


# ---- the one-to-one (decision 984) ----
def test_a_one_to_ones_notes_show_the_persons_agenda_and_close_its_ticked_items(browse):
    conn = browse.conn
    seals = add(conn, TOM, "Ask about the spare seals for P-204A.")
    notes(browse, ONE_TO_ONE)
    cap = browse.capture
    assert cap.meeting_on and cap.task is None and cap.agenda_from == TOM
    panel = cap.agenda_panel
    assert panel.isVisibleTo(cap) and panel.title.text() == "Agenda of Tom Becker"
    assert list(boxes(cap)) == ["Draft monitoring plan  ·  Ask Tom whether the monitoring plan should cover the gearbox too.",
                                "Ask about the spare seals for P-204A."]
    assert panel.start_button.isVisibleTo(cap) and panel.count.text() == "0 of 2 discussed"
    cap.start_from_agenda()
    assert cap.content.toPlainText().startswith("Agenda: Ask about the spare seals for P-204A.\n\n#Draft monitoring plan")
    cap.content.setPlainText(cap.content.toPlainText().replace("#Draft monitoring plan", "#Draft monitoring plan\nGearbox too."))
    cap.read_items()
    ticked = [text for text, b in boxes(cap).items() if b.isChecked()]
    assert ticked == ["Draft monitoring plan  ·  Ask Tom whether the monitoring plan should cover the gearbox too."]
    assert "1 agenda item closes as Discussed." in cap.does.text()
    cap.save()
    m = Model(conn)
    assert [a.id for a in m.open_items_for(TOM)] == [seals]  # the one left unticked stays on Tom's agenda
    closed = next(a for a in m.agenda if a.target == TOM and a.subject == "T000011")
    assert closed.how == "Discussed" and m.captures[closed.closed_by].item == "notes"


def test_a_meeting_under_an_ordinary_task_shows_that_tasks_agenda(browse):
    conn = browse.conn
    sling, crane = add(conn, RIGGING, "Sling drawing sign-off."), add(conn, RIGGING, "Crane booking for 20 Oct.")
    notes(browse, REVIEW)
    cap = browse.capture
    assert cap.task == RIGGING and cap.agenda_from == RIGGING
    assert cap.agenda_panel.title.text() == "Agenda of Rigging plan" and list(boxes(cap)) == ["Sling drawing sign-off.", "Crane booking for 20 Oct."]
    cap.start_from_agenda()
    assert cap.content.toPlainText() == "Agenda: Sling drawing sign-off.\n\nAgenda: Crane booking for 20 Oct.\n"
    boxes(cap)["Sling drawing sign-off."].setChecked(True)
    cap.save()
    m = Model(conn)
    assert [a.id for a in m.open_items_for(RIGGING)] == [crane] and next(a for a in m.agenda if a.id == sling).how == "Discussed"


def test_a_meeting_task_picked_wins_and_another_task_keeps_the_agenda(browse):
    notes(browse, ONE_TO_ONE)
    cap = browse.capture
    tom_item = next(iter(cap.agenda_panel.boxes))
    cap.agenda_panel.boxes[tom_item].setChecked(True)
    cap.set_task(RIGGING)  # put under an ordinary task: still Tom's agenda, the tick kept
    assert cap.agenda_from == TOM and cap.agenda_panel.title.text() == "Agenda of Tom Becker"
    assert cap.agenda_panel.boxes[tom_item].isChecked()
    cap.set_task(BUSINESS)  # a meeting task: its own agenda, as before
    assert cap.agenda_panel.title.text() == "Agenda of Business team meeting" and len(cap.agenda_panel.boxes) == 4
    cap.set_task(None)
    assert cap.agenda_panel.title.text() == "Agenda of Tom Becker" and not cap.agenda_panel.boxes[tom_item].isChecked()
    cap.toggle_meeting()  # unticking Meeting keeps it, for ticking it again
    assert not cap.meeting_on and cap.agenda_from == TOM
    cap.toggle_meeting()
    assert cap.agenda_panel.title.text() == "Agenda of Tom Becker"
    cap.clear()  # clearing the window drops it
    assert cap.agenda_from is None


def test_with_no_agenda_brought_a_new_meeting_has_none(browse):
    cap = browse.capture
    cap.show_capture(meeting=True)
    assert cap.agenda_from is None and not cap.agenda_panel.isVisibleTo(cap)
    cap.start_from_agenda()
    assert cap.content.toPlainText() == ""


# ---- the draft keeps it ----
def test_the_draft_keeps_agenda_from_and_brings_it_back(browse, ctx):
    notes(browse, ONE_TO_ONE)
    cap = browse.capture
    tom_item = next(iter(cap.agenda_panel.boxes))
    cap.agenda_panel.boxes[tom_item].setChecked(True)
    cap.content.setPlainText("Gearbox stays out.")
    assert cap.keep_draft()
    data = json.loads((drafts.folder(ctx.data_root, cap.draft_id) / drafts.DRAFT_JSON).read_text(encoding="utf-8"))
    assert data["agenda_from"] == TOM and data["agenda_ticks"] == {str(tom_item): True}
    again = CaptureWindow(ctx)  # as after a restart
    try:
        (kept,) = drafts.listed(ctx.data_root)
        again.open_draft(kept.id)
        assert again.meeting_on and again.agenda_from == TOM and again.agenda_panel.title.text() == "Agenda of Tom Becker"
        assert again.agenda_panel.boxes[tom_item].isChecked()
        assert again.draft().agenda_from == TOM
    finally:
        again._draft_timer.stop()
        again.hide()
        again.deleteLater()


def test_clears_undo_brings_agenda_from_back(browse):
    notes(browse, ONE_TO_ONE)
    cap = browse.capture
    cap.content.setPlainText("Gearbox stays out.")
    cap.clear()
    assert cap.agenda_from is None
    cap._undo()
    assert cap.agenda_from == TOM and cap.agenda_panel.title.text() == "Agenda of Tom Becker"


def test_another_command_starts_without_the_last_rows_agenda(browse):
    notes(browse, ONE_TO_ONE)
    cap = browse.capture
    cap.file_draft()
    cap.show_capture(task="T000008", mode="note")  # a command: the window starts afresh
    assert cap.agenda_from is None
