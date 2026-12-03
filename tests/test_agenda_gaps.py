"""Release 5.223, the two agenda gaps closed (the design workspace's ``docs/mods/calendar-agendas-plan.md``, decision 984):
the notes of a new meeting work through the agenda its row on Today brought (``CaptureDraft.agenda_from``), a one-to-one's
person's or the task a meeting under it is about, and Save closes its ticked items as Discussed, as a meeting task's own.
Every name, task and note here is made up."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import agenda, capacity, db, tasks
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, meeting_agenda, save_capture

AT = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")
TOM, RIGGING, BUSINESS = "P003", "T000012", "T000010"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, AT.date(), SETTINGS)
    yield conn, data_root, fs
    conn.close()


def save(env, draft: CaptureDraft):
    conn, root, fs = env
    return save_capture(conn, root, fs, SETTINGS, draft, AT)


def add(conn, target: str, note: str, subject: str | None = None) -> int:
    return agenda.add_item(conn, subject=subject, target=target, note=note, added="2026-10-08 09:00:00", added_by="test")


def item(conn, item_id: int):
    return next(a for a in Model(conn).agenda if a.id == item_id)


def test_a_one_to_ones_notes_close_the_persons_ticked_items(env):
    """A one-to-one's row linked to a person: the new meeting's notes work through the person's agenda. Ticked items close
    as Discussed, closed by the notes; the rest stay open."""
    conn = env[0]
    monitoring = next(a.id for a in Model(conn).open_items_for(TOM))  # "Draft monitoring plan", on Tom's agenda in the sample
    seals = add(conn, TOM, "Ask about the spare seals for P-204A.")
    r = save(env, CaptureDraft(content="Gearbox stays out of the monitoring plan.", meeting=True,
                               meeting_name="2026-10-08 Tom / Me: weekly 1:1", agenda_from=TOM, agenda_ticks={monitoring: True}))
    assert r.discussed == 1 and "1 agenda item closed as Discussed." in r.message
    closed = item(conn, monitoring)
    assert (closed.how, closed.closed_by) == ("Discussed", r.capture_id)
    assert item(conn, seals).closed is None  # not ticked: still on Tom's agenda
    assert Model(conn).parents_of(r.meeting) == []  # the one-to-one is a new top-level meeting, as before


def test_a_heading_with_notes_under_it_closes_a_persons_item_too(env):
    """As on a meeting task's agenda, an item is discussed once its task's heading has notes under it."""
    conn = env[0]
    monitoring = next(a.id for a in Model(conn).open_items_for(TOM))
    r = save(env, CaptureDraft(content="#Draft monitoring plan\nGearbox too, Tom says.", meeting=True,
                               meeting_name="2026-10-08 Tom / Me: weekly 1:1", agenda_from=TOM))
    assert r.discussed == 1 and item(conn, monitoring).how == "Discussed"


def test_a_meeting_under_an_ordinary_task_closes_that_tasks_ticked_items(env):
    """A row linked to a task that isn't a meeting: a new meeting under it, working through the task's own agenda."""
    conn = env[0]
    sling, crane = add(conn, RIGGING, "Sling drawing sign-off."), add(conn, RIGGING, "Crane booking for 20 Oct.")
    r = save(env, CaptureDraft(content="Sling drawing signed off by Mike.", task=RIGGING, meeting=True,
                               meeting_name="2026-10-08 Rigging plan review", agenda_from=RIGGING, agenda_ticks={sling: True, crane: False}))
    m = Model(conn)
    assert m.parents_of(r.meeting) == [RIGGING] and r.discussed == 1
    assert (item(conn, sling).how, item(conn, sling).closed_by) == ("Discussed", r.capture_id)
    assert [a.id for a in m.open_items_for(RIGGING)] == [crane]


def test_agenda_from_is_ignored_when_the_picked_task_is_a_meeting(env):
    """A meeting task picked at the top wins: its own agenda is the one worked through."""
    conn = env[0]
    tom_item = next(a.id for a in Model(conn).open_items_for(TOM))
    note = next(a.id for a in Model(conn).open_items_for(BUSINESS) if not a.subject)
    r = save(env, CaptureDraft(content="Shutdown dates confirmed.", task=BUSINESS, meeting=True, agenda_from=TOM,
                               agenda_ticks={tom_item: True, note: True}))
    assert r.discussed == 1 and item(conn, note).how == "Discussed"
    assert item(conn, tom_item).closed is None  # Tom's item isn't this meeting's


def test_without_agenda_from_a_new_meeting_closes_nothing(env):
    """A new meeting with no agenda brought (a row not linked, Alt+M with no meeting picked) has none, as before."""
    conn = env[0]
    tom_item = next(a.id for a in Model(conn).open_items_for(TOM))
    r = save(env, CaptureDraft(content="Pump vendor call.", meeting=True, meeting_name="Pump vendor call", agenda_ticks={tom_item: True}))
    assert r.discussed == 0 and item(conn, tom_item).closed is None


def test_meeting_agenda_says_which_agenda_the_notes_work_through(env):
    conn = env[0]
    one_off = tasks.create_task(conn, SETTINGS, title="Pump vendor call", at=AT, created_by="test", meeting=True)
    m = Model(conn)
    assert meeting_agenda(m, BUSINESS, TOM) == BUSINESS  # a regular meeting's own
    assert meeting_agenda(m, one_off, TOM) == one_off  # a one-off's own
    assert meeting_agenda(m, None, TOM) == TOM and meeting_agenda(m, RIGGING, TOM) == TOM  # a new meeting: the one brought
    assert meeting_agenda(m, RIGGING, RIGGING) == RIGGING
    assert meeting_agenda(m, None, None) is None and meeting_agenda(m, RIGGING, None) is None
    assert meeting_agenda(m, None, "P099") is None and meeting_agenda(m, None, "T009999") is None  # gone since: none
