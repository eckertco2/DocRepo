"""A chain of tasks to make, saved (release 5.268, the design workspace's docs/mods/notes-tasks-plan.md, decision 1305): the
capture window's task box names tasks that don't exist yet, and Save makes them top down in its one transaction before the
capture's own work, which then acts on the lowest as the picked task."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import capacity, db, items, tasks
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, NewTaskFields, SaveError, can_undo, save_capture, split_parts

AT = datetime(2026, 10, 16, 9, 30)
SETTINGS = Settings(me="P001")
REACTOR = "T000001"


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


def by_title(conn, title: str):
    found = [t for t in Model(conn).tasks.values() if t.title == title]
    assert len(found) == 1, title
    return found[0]


def test_a_note_on_a_chain_of_two_makes_both_top_down(env):
    conn, _root, _fs = env
    r = save(env, CaptureDraft(content="Seal kit P-204A is two weeks out.", task=REACTOR, types={"note"},
                               chain=["pump trials", "order seals"]))
    m = Model(conn)
    trials, seals = by_title(conn, "pump trials"), by_title(conn, "order seals")
    assert r.chain_made == [trials.id, seals.id]  # top down
    assert m.parents_of(trials.id) == [REACTOR] and m.parents_of(seals.id) == [trials.id]
    assert (trials.description, seals.description) == ("", "")  # each with its title only
    assert r.noted_on == seals.id and r.picked_task == seals.id  # the note goes on the lowest
    assert r.message.startswith(f"Made pump trials ({trials.id}), under Reactor impeller upgrade, and order seals ({seals.id}), "
                                "under pump trials. ")
    assert not can_undo(r)  # a save that makes tasks offers no Undo, as now


def test_a_capture_with_a_file_on_a_chain_is_on_the_lowest(env, tmp_path):
    from docrepo.save import FileRow

    conn, _root, _fs = env
    doc = tmp_path / "Seal inventory.txt"
    doc.write_text("Seal inventory", encoding="utf-8")
    r = save(env, CaptureDraft(content="Inventory as of today.", task=REACTOR, types={"note"}, chain=["order seals"],
                               files=[FileRow(path=str(doc), name=doc.name)]))
    seals = by_title(conn, "order seals")
    m = Model(conn)
    assert r.capture_id and m.capture_tasks(m.captures[r.capture_id]) == [seals.id]
    assert r.chain_made == [seals.id] and not can_undo(r)


def test_a_new_task_on_a_chain_goes_under_the_lowest(env):
    conn, _root, _fs = env
    r = save(env, CaptureDraft(content="", task=REACTOR, types={"new_task"}, chain=["pump trials"],
                               new_task=NewTaskFields(title="Pump datasheet")))
    trials = by_title(conn, "pump trials")
    assert r.chain_made == [trials.id] and Model(conn).parents_of(r.created_task) == [trials.id]
    assert r.message.startswith(f"Made pump trials ({trials.id}), under Reactor impeller upgrade. ")


def test_no_parent_makes_the_top_one_top_level(env):
    conn, _root, _fs = env
    r = save(env, CaptureDraft(content="Kick-off on Monday.", task=None, types={"note"}, chain=["Seal inventory", "order seals"]))
    inventory, seals = by_title(conn, "Seal inventory"), by_title(conn, "order seals")
    m = Model(conn)
    assert m.parents_of(inventory.id) == [] and m.parents_of(seals.id) == [inventory.id]
    assert r.message.startswith(f"Made Seal inventory ({inventory.id}), at the top level, and order seals ({seals.id}), "
                                "under Seal inventory. ")


def test_a_failure_part_way_makes_none(env, monkeypatch):
    conn, _root, _fs = env
    before = set(Model(conn).tasks)
    # Save's own check fails after the tasks are made: nothing to save.
    with pytest.raises(SaveError, match="nothing to save"):
        save(env, CaptureDraft(content="", task=REACTOR, types={"note"}, chain=["pump trials", "order seals"]))
    assert set(Model(conn).tasks) == before
    # The second task's making fails: the first isn't kept either.
    made = []
    real = tasks.create_task

    def fails_second(*args, **kwargs):
        made.append(kwargs["title"])
        if len(made) == 2:
            raise RuntimeError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(tasks, "create_task", fails_second)
    with pytest.raises(RuntimeError):
        save(env, CaptureDraft(content="A note.", task=REACTOR, types={"note"}, chain=["pump trials", "order seals"]))
    assert set(Model(conn).tasks) == before and not conn.in_transaction


def test_an_update_has_no_chain_and_a_gone_task_stops_it(env):
    conn, _root, _fs = env
    before = set(Model(conn).tasks)
    with pytest.raises(SaveError) as e:
        save(env, CaptureDraft(content="Closed.", task=REACTOR, types={"update"}, chain=["pump trials"]))
    assert e.value.focus == "task"
    with pytest.raises(SaveError, match="There's no task T009999"):
        save(env, CaptureDraft(content="A note.", task="T009999", types={"note"}, chain=["pump trials"]))
    assert set(Model(conn).tasks) == before


def test_a_chain_draft_has_no_own_task_no_agenda_and_no_split(env):
    conn, _root, _fs = env
    draft = CaptureDraft(content="#Installation one\n#Rigging plan two", task=None, types={"note"}, chain=["order seals"])
    assert draft.own_task() is None and not draft.agenda_shown()
    reading = items.read(draft.lines(), items.Names([], []), AT.date())
    assert split_parts(draft, reading, lambda p: reading) is None  # a chain is never split, as a picked task isn't


def test_a_draft_with_only_a_chain_or_words_in_the_task_box_holds_something():
    from docrepo import drafts

    assert drafts.holds_anything({"chain": [{"make": "order seals"}, {"task": None}]})
    assert drafts.holds_anything({"task_words": "pump"})
    assert not drafts.holds_anything({"chain": [{"task": "T000001"}], "task_words": " "})  # a task picked alone isn't


# ---- meeting notes on a chain (release 5.328, the design workspace's docs/mods/email-notes-2026-12-29-plan.md, decision 1616) ----
def test_meeting_notes_on_a_chain_make_the_tasks_then_the_meeting_under_the_lowest(env, tmp_path):
    from docrepo.save import FileRow

    conn, root, _fs = env
    doc = tmp_path / "Seal inventory.txt"
    doc.write_text("Seal inventory", encoding="utf-8")
    r = save(env, CaptureDraft(content="Kit P-204A is two weeks out.\n@Tom Becker call the seal supplier", task=REACTOR, types={"note"},
                               chain=["pump trials", "order seals"], meeting=True, files=[FileRow(path=str(doc), name=doc.name, save_a_copy=True)]))
    m = Model(conn)
    trials, seals = by_title(conn, "pump trials"), by_title(conn, "order seals")
    meeting = by_title(conn, "2026-10-16 Discussion")  # named as under a task that was there
    assert m.parents_of(trials.id) == [REACTOR] and m.parents_of(seals.id) == [trials.id]
    assert meeting.meeting and meeting.state == "In progress" and m.parents_of(meeting.id) == [seals.id]
    assert m.capture_tasks(m.captures[r.capture_id]) == [meeting.id]  # the notes and the file are the meeting's
    assert list((root / "Tasks" / meeting.id).rglob("*Seal inventory*.txt"))
    follow = next(t for t in m.tasks.values() if "call the seal supplier" in t.title.lower())
    assert m.parents_of(follow.id) == [seals.id]  # a follow-up goes under the work, not under the meeting
    assert r.message.startswith(f"Made pump trials ({trials.id}), under Reactor impeller upgrade, and order seals ({seals.id}), under pump trials. ")
    assert "Made the meeting 2026-10-16 Discussion, under order seals." in r.message
    assert r.chain_made == [trials.id, seals.id] and not can_undo(r)


def test_a_named_meeting_on_a_chain_works_through_the_agenda_it_was_given(env):
    from docrepo import agenda

    conn, _root, _fs = env
    item = agenda.add_item(conn, subject=REACTOR, target="P003", note="", added="2026-10-16 09:00:00", added_by="test")
    save(env, CaptureDraft(content="Agreed.", task=None, types={"note"}, chain=["order seals"], meeting=True, meeting_name="Tom, on seals",
                           agenda_from="P003", agenda_ticks={item: True}))
    m = Model(conn)
    seals, meeting = by_title(conn, "order seals"), by_title(conn, "Tom, on seals")
    assert m.parents_of(seals.id) == [] and m.parents_of(meeting.id) == [seals.id]
    assert item not in [a.id for a in m.open_items_for("P003")]


def test_a_chain_over_a_regular_meeting_makes_a_new_meeting(env):
    conn, _root, _fs = env
    save(env, CaptureDraft(content="Agreed.", task="T000010", types={"note"}, chain=["order seals"], meeting=True))
    m = Model(conn)
    assert m.parents_of(by_title(conn, "2026-10-16 Discussion").id) == [by_title(conn, "order seals").id]


@pytest.mark.parametrize("where", ["meeting", "record", "capture"])
def test_a_meeting_that_fails_to_save_leaves_no_task_of_its_chain(env, monkeypatch, where):
    """All or nothing: the meeting's making, the capture's record or its capture.md failing leaves no half-made tasks."""
    from docrepo import captures

    conn, _root, _fs = env
    m = Model(conn)
    before, had = set(m.tasks), set(m.captures)

    def broken(*_args, **_kwargs):
        raise OSError("disk full")

    if where == "meeting":
        real = tasks.create_task
        monkeypatch.setattr(tasks, "create_task", lambda *a, **k: broken() if k.get("meeting") else real(*a, **k))
    elif where == "record":
        monkeypatch.setattr(captures, "add_capture", broken)
    else:
        monkeypatch.setattr(type(_fs), "write_text", broken)
    draft = CaptureDraft(content="A note.", task=REACTOR, types={"note"}, chain=["pump trials", "order seals"], meeting=True)
    with pytest.raises((OSError, SaveError)):
        save(env, draft)
    m = Model(conn)
    assert set(m.tasks) == before and set(m.captures) == had and not conn.in_transaction
    assert draft.chain == ["pump trials", "order seals"] and draft.task == REACTOR  # still as it was, to save again

def test_a_meetings_save_isnt_refused_for_a_type_it_ignores(env):
    conn, _root, _fs = env
    save(env, CaptureDraft(content="Agreed.", types={"update"}, chain=["order seals"], meeting=True))
    assert by_title(conn, "2026-10-16 Discussion").meeting
    with pytest.raises(SaveError):  # a note's chain still takes no update
        save(env, CaptureDraft(content="Agreed.", types={"update"}, chain=["order valves"]))


@pytest.mark.parametrize("day, start, said", [
    ("2026-10-02", "2026-10-02", "Fri 2 Oct"),
    ("2026-10-16", "2026-10-16", "Fri 16 Oct"), ("2027-01-14", "2026-10-16", "Fri 16 Oct"),  # today and to come: made today
    ("", "2026-10-16", "Fri 16 Oct"), ("soon", "2026-10-16", "Fri 16 Oct"),
])
@pytest.mark.parametrize("chain", [[], ["order seals"]])
def test_a_meeting_picked_from_a_past_day_starts_on_it(env, day, start, said, chain):
    conn, _root, _fs = env
    save(env, CaptureDraft(content="Late notes.", task=REACTOR, types={"note"}, chain=chain, meeting=True, meeting_name="Lift debrief", meeting_day=day))
    t = by_title(conn, "Lift debrief")
    assert t.start == start and f"{said}. Its notes" in t.description and t.due is None
    if chain:
        assert by_title(conn, "order seals").start is None
