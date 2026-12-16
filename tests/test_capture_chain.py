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
