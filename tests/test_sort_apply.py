"""The sort, applied and reviewed (release 5.264, the email intake's release D; the design workspace's
``docs/mods/email-intake-plan.md``, decisions 1215 to 1226), without Qt: a sort file found in Copilot's folder, checked,
kept in Imports and recorded; its sure filings and sure not-work applied in steps; the batch Undo, with a saved file moved
back and a held file refusing; a capture filed by hand before its step; a file seen twice; a later sort replacing what
waits; the review's actions and Make, with their Undo; the words; and schema 32 upgraded to 33. Every email, name and ID
here is made up."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from docrepo import captures, db, decisions, edits, notes_page, sort_apply, sort_file, tree_files, waits
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from msg_builder import FakeAttachment, FakeEmail, build
from unfiled_emails import G1, INSTALLATION, REACTOR, RIGGING, SEAL_ORDER, capture, index, make

AT = datetime(2026, 10, 8, 7, 45)
LATER = datetime(2026, 10, 8, 9, 0)
ROOTS = Path(__file__).resolve().parent / "fixtures" / "roots"


@pytest.fixture
def world(sample_root, tmp_path):
    conn, root, fs = sample_root
    folder = tmp_path / "Copilot"
    folder.mkdir()
    made = make(sample_root)
    settings = Settings(me="P001", copilot_folder=str(folder))
    return conn, root, fs, settings, folder, made


def sort_text(made, **parts) -> str:
    """A sort file: the crane email sure to the rigging plan, the newsletter sure not work, and the seals email likely to
    a new task under the reactor project; a decision and a task and a wait. ``parts`` replaces any list."""
    data = {
        "format": "docrepo-sort-1", "sorted_at": "2026-10-08T07:42",
        "emails": [
            {"capture": made.crane, "task": RIGGING, "confidence": "sure", "reason": "A reply in the crane booking thread",
             "quote": "the crane is booked for Tuesday"},
            {"capture": made.news, "not_work": True, "confidence": "sure", "reason": "Site newsletter", "quote": "the canteen menu"},
            {"capture": made.seals, "project": REACTOR, "new_task": "Pump trial on the old seals", "confidence": "likely",
             "reason": "Seals for the pump trial", "quote": "keep running on the old seals until Thursday"},
        ],
        "decisions": [
            {"capture": made.seals, "task": REACTOR, "decision": "Run on the old seals until Thursday", "by": "Priya",
             "quote": "Let's keep running on the old seals until Thursday."},
        ],
        "tasks": [
            {"capture": made.crane, "task": RIGGING, "title": "Check the sling ratings", "who": "Mike Ortiz", "due": "2026-10-09",
             "kind": "task", "quote": "Can someone check the sling ratings by Friday?"},
            {"capture": made.seals, "task": REACTOR, "title": "Confirm the pump trial date", "who": "Priya", "due": "2026-10-12",
             "kind": "wait", "quote": "confirm the pump trial date"},
        ],
    }
    data.update(parts)
    return json.dumps(data)


def drop(folder: Path, text: str, name: str = "email-sort-2026-10-08-0742.json") -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def found(world, text: str | None = None, name: str = "email-sort-2026-10-08-0742.json", at: datetime = AT, apply: bool = True):
    conn, root, fs, settings, folder, made = world
    drop(folder, text if text is not None else sort_text(made), name)
    out = sort_apply.find_new(conn, root, fs, settings, at)
    if apply:
        for f in out:
            sort_apply.apply_all(conn, root, fs, f, at)
    return out


def states(conn, sort_id: int) -> dict[tuple[str, int], str]:
    return {x.key: x.state for x in sort_apply.items_of(conn, sort_id)}


# ---- finding and recording (decisions 1215 and 1216) ----
def test_a_sort_file_is_found_checked_kept_and_recorded(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world, apply=False)
    assert f.failed is None and f.steps == (0, 1)  # the sure filing and the sure not-work
    sort = sort_apply.get_sort(conn, f.sort)
    kept = root / "Imports" / sort.file
    assert kept.exists() and json.loads(kept.read_text(encoding="utf-8"))["format"] == "docrepo-sort-1"
    assert (sort.sorted_at, sort.found, sort.failed, sort.undone) == ("2026-10-08T07:42", "2026-10-08 07:45:00", None, None)
    assert sort.digest == tree_files._digest(sort_text(made))
    items = {x.key: x for x in sort_apply.items_of(conn, f.sort)}
    assert set(items) == {("email", 0), ("email", 1), ("email", 2), ("decision", 0), ("task", 0), ("task", 1)}
    assert all(x.state == "waiting" for x in items.values())
    crane = items[("email", 0)]
    assert (crane.capture, crane.task, crane.confidence, crane.kind, crane.at_once) == (made.crane, RIGGING, "sure", "task", True)
    seals = items[("email", 2)]
    assert (seals.kind, seals.project, seals.new_task, seals.at_once) == ("new task", REACTOR, "Pump trial on the old seals", False)
    assert items[("decision", 0)].proposal["by_person"] == "P002" and items[("task", 1)].proposal["kind"] == "wait"
    assert sort_apply.sort_name(sort) == "the sort of Thu 8 Oct, 07:42"
    assert [p.name for p in folder.iterdir()] == ["email-sort-2026-10-08-0742.json"]  # Copilot's folder only read


def test_dropped_records_keep_their_places_and_a_dropped_unfiled_email_waits(world):
    conn, root, fs, settings, folder, made = world
    text = sort_text(made, emails=[
        {"capture": made.crane, "task": SEAL_ORDER, "confidence": "sure", "reason": "Closed task", "quote": "the crane is booked for Tuesday"},
        {"capture": made.news, "not_work": True, "confidence": "sure", "reason": "Site newsletter", "quote": "the canteen menu"},
        {"capture": made.seals, "task": REACTOR, "confidence": "likely", "reason": "Seals", "quote": "words it never said"},
        {"capture": made.filed, "task": RIGGING, "confidence": "sure", "reason": "Filed already", "quote": "book the crane"},
        "not a record",
    ], decisions=[{"capture": made.crane, "task": REACTOR, "decision": "x", "quote": "y"}],
       tasks=[{"capture": made.news, "task": REACTOR, "title": "Read it", "who": "Nobody Known", "kind": "task", "quote": "the canteen menu"}])
    [f] = found(world, text, apply=False)
    items = {x.key: x for x in sort_apply.items_of(conn, f.sort)}
    crane, seals = items[("email", 0)], items[("email", 2)]
    assert (crane.dropped, crane.proposal["task"], crane.state, crane.capture) == ("not-open", SEAL_ORDER, "waiting", made.crane)
    assert (seals.dropped, seals.state) == ("quote-not-found", "waiting")
    assert items[("email", 1)].kind == "not work" and items[("email", 1)].state == "waiting"
    assert (items[("email", 3)].dropped, items[("email", 3)].state) == ("not-unfiled", "dropped")  # filed: the review can't list it
    assert (items[("email", 4)].dropped, items[("email", 4)].capture, items[("email", 4)].state) == ("not-an-object", None, "dropped")
    assert (items[("decision", 0)].dropped, items[("decision", 0)].state) == ("not-in-file", "dropped")
    assert (items[("task", 0)].dropped, items[("task", 0)].state) == ("unknown-person", "dropped")
    m = Model(conn)
    assert sort_file.reason_words(crane.dropped, m, crane.proposal["task"]) == f"The task it named, {m.task(SEAL_ORDER).title}, is closed."
    assert sort_file.reason_words("quote-not-found") == "The sorter quoted words that aren't in this email's own words."
    c = sort_apply.counts(sort_apply.items_of(conn, f.sort))
    assert (c.emails, c.dropped_decisions, c.dropped_tasks) == (5, 1, 1)


def test_every_code_has_its_sentence():
    codes = {v for k, v in vars(sort_file).items() if k.isupper() and isinstance(v, str) and "-" in v and k not in ("FORMAT", "NEW_TASK", "TO_TASK", "NOT_WORK")}
    assert codes and codes <= set(sort_file.REASON_WORDS)
    assert all(w.endswith(".") for w in sort_file.REASON_WORDS.values())
    assert sort_file.reason_words("not-open", None, "T999999") == "The task it named is closed."


def test_a_file_that_fails_the_check_is_recorded_with_its_code_and_nothing_else(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world, "this isn't JSON", name="email-sort-2026-10-08-0650.json")
    sort = sort_apply.get_sort(conn, f.sort)
    assert (f.failed, sort.failed, sort_apply.items_of(conn, f.sort), f.steps) == ("not-json", "not-json", [], ())
    assert sort_apply.latest(conn) is None  # a file that failed isn't a sort
    assert sort_apply.failed_words(sort) == ("The sort file of 06:50 couldn't be used: it isn't JSON that DocRepo can read. "
                                            "Nothing in it was acted on.")
    assert Model(conn).is_unfiled(Model(conn).captures[made.crane])


def test_a_file_seen_twice_is_applied_once(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    assert found(world) == []  # the same text, by its digest
    assert found(world, name="email-sort-2026-10-08-0743.json") == []  # under another name too
    assert conn.execute("SELECT count(*) FROM sorts").fetchone()[0] == 1
    assert states(conn, f.sort)[("email", 0)] == "filed"


def test_oldest_name_first_and_only_the_sorters_files(world):
    conn, root, fs, settings, folder, made = world
    drop(folder, "{}", "tree.json")
    drop(folder, "{}", "shift-log-2026-10-08.json")
    drop(folder, sort_text(made, emails=[], decisions=[], tasks=[]), "email-sort-2026-10-07-1800.json")
    out = found(world)
    assert len(out) == 2 and out[0].sort < out[1].sort
    assert [sort_apply.get_sort(conn, f.sort).sorted_at for f in out] == ["2026-10-08T07:42", "2026-10-08T07:42"]
    assert sort_apply.latest(conn).id == out[1].sort


def test_the_import_window_doesnt_list_the_sorters_files(world):
    conn, root, fs, settings, folder, made = world
    for name in ("email-sort-2026-10-08-0742.json", "EMAIL-SORT-x.json", "shift-log-2026-10-08.json", "tree file.json"):
        drop(folder, json.dumps({"format": "docrepo-tree-1", "name": name}), name)
    assert [w.name for w in tree_files.waiting_files(str(folder), root)] == ["tree file.json"]
    assert tree_files.is_sorters("Email-Sort-2026.JSON") and not tree_files.is_sorters("email-sorted.json")


# ---- the at-once steps (decision 1216) ----
def test_the_sure_ones_are_applied_and_the_rest_wait(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    assert states(conn, f.sort) == {("email", 0): "filed", ("email", 1): "aside", ("email", 2): "waiting",
                                    ("decision", 0): "waiting", ("task", 0): "waiting", ("task", 1): "waiting"}
    m = Model(conn)
    assert m.captures[made.crane].filed_to == RIGGING
    news = m.captures[made.news]
    assert news.discarded and news.discard_reason == "Not work (the sort of 8 Oct)"
    assert not m.captures[made.seals].filed_to and not any(t.title == "Pump trial on the old seals" for t in m.tasks.values())
    assert f"capture:{made.crane}" in notes_page.get(conn, RIGGING)
    c = sort_apply.counts(sort_apply.items_of(conn, f.sort))
    assert sort_apply.toast_words(c) == "The sort filed 1 email and put aside 1. The rest wait for you."
    sort = sort_apply.get_sort(conn, f.sort)
    assert sort_apply.band_words(sort, c, AT.date()) == (
        "The sort of 07:42 is in", "It filed 1 email it was sure of and put aside 1 as not work. 1 email, 1 decision and 2 tasks wait for your yes.")
    assert sort_apply.header_words(sort, c) == "3 emails sorted. When it came in, DocRepo filed the 1 sure one and put aside 1 sure as not work."
    assert sort_apply.how_filed(conn, m, made.crane) == [("Filed", "By the sort of Thu 8 Oct, 07:42, as sure: A reply in the crane booking thread"),
                                                       ("Its words", "“the crane is booked for Tuesday”")]
    assert sort_apply.how_filed(conn, m, made.filed) == []  # filed by hand, before any sort


def test_a_capture_filed_by_hand_before_its_step_is_gone(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world, apply=False)
    edits.file_capture(conn, root, fs, made.crane, INSTALLATION, AT)
    edits.discard_capture(conn, root, fs, made.news, "Made by mistake", AT)
    sort_apply.apply_all(conn, root, fs, f, AT)
    assert states(conn, f.sort)[("email", 0)] == "gone" and states(conn, f.sort)[("email", 1)] == "gone"
    m = Model(conn)
    assert m.captures[made.crane].filed_to == INSTALLATION and m.captures[made.news].discard_reason == "Made by mistake"
    c = sort_apply.counts(sort_apply.items_of(conn, f.sort))
    assert (c.gone, sort_apply.toast_words(c)) == (2, "The sort filed nothing; 4 wait for you.")


def test_a_step_that_fails_leaves_its_email_waiting(world, monkeypatch):
    conn, root, fs, settings, folder, made = world
    [f] = found(world, apply=False)

    def refused(*a, **k):
        raise edits.EditError("refused")

    monkeypatch.setattr(edits, "file_capture", refused)
    sort_apply.apply_all(conn, root, fs, f, AT)
    assert states(conn, f.sort)[("email", 0)] == "waiting" and states(conn, f.sort)[("email", 1)] == "aside"


def test_a_later_sort_replaces_what_waits(world):
    conn, root, fs, settings, folder, made = world
    [first] = found(world)
    [second] = found(world, sort_text(made, emails=[], decisions=[], tasks=[]), name="email-sort-2026-10-09-0700.json", at=LATER)
    assert states(conn, first.sort) == {("email", 0): "filed", ("email", 1): "aside", ("email", 2): "replaced",
                                        ("decision", 0): "replaced", ("task", 0): "replaced", ("task", 1): "replaced"}
    assert sort_apply.latest(conn).id == second.sort
    assert sort_apply.can_undo_batch(conn, sort_apply.get_sort(conn, first.sort)) == 0  # no longer the latest


# ---- the batch Undo (decisions 1218 and 1219) ----
def attachment_email(sample_root) -> str:
    """An unfiled email with an attachment, saved as a capture: its attachment kept in the capture's folder."""
    from docrepo import msg

    e = msg.read(build(FakeEmail(subject="RE: Crane booking", sender="Sam Example", to="Me", sent=datetime(2026, 10, 7, 11, 0).astimezone(),
                                 body="The crane is booked for Tuesday.\r\nThe lift plan is attached.",
                                 conversation_index=index(G1, 2), message_id="<c3@example.com>",
                                 attachments=[FakeAttachment("Lift plan.pdf", b"%PDF-1.4 a made-up lift plan")])))
    return capture(sample_root, e)


def test_the_batch_undo_puts_them_back_with_a_saved_file_moved_back(world, sample_root):
    conn, root, fs, settings, folder, made = world
    lift = attachment_email(sample_root)
    held = captures.file_of(root, Model(conn), next(d.document for d in Model(conn).captures[lift].documents if d.save_a_copy))
    assert held is not None and held.is_relative_to(root / "Captures") and held.exists()
    text = sort_text(made, emails=[
        {"capture": lift, "task": RIGGING, "confidence": "sure", "reason": "The lift plan", "quote": "The lift plan is attached"},
        {"capture": made.news, "not_work": True, "confidence": "sure", "reason": "Site newsletter", "quote": "the canteen menu"}],
        decisions=[], tasks=[])
    [f] = found(world, text)
    item = sort_apply.get_item(conn, f.sort, "email", 0)
    assert item.state == "filed" and len(item.moved) == 1
    target = root / item.moved[0][0]
    assert target.exists() and not held.exists() and root / item.moved[0][1] == held
    sort = sort_apply.get_sort(conn, f.sort)
    assert sort_apply.can_undo_batch(conn, sort) == 2
    out = sort_apply.undo_batch(conn, root, fs, f.sort, LATER)
    assert out.message == "Undid 2: they wait for you in the review."
    assert held.exists() and not target.exists()
    m = Model(conn)
    assert m.is_unfiled(m.captures[lift]) and m.is_unfiled(m.captures[made.news])
    assert not [x for x in m.copies if x.from_capture == lift]
    assert f"capture:{lift}" not in notes_page.get(conn, RIGGING)
    front = (captures.capture_folder(root, lift, m.captures[lift].saved) / "capture.md").read_text(encoding="utf-8").split("---")[1]
    assert RIGGING not in front and "filed:" not in front  # capture.md written again, unfiled
    assert states(conn, f.sort) == {("email", 0): "waiting", ("email", 1): "waiting"}
    assert sort_apply.get_sort(conn, f.sort).undone == "2026-10-08 09:00:00"
    c = sort_apply.counts(sort_apply.items_of(conn, f.sort))
    assert sort_apply.header_words(sort_apply.get_sort(conn, f.sort), c) == "2 emails sorted. What DocRepo did when it came in was undone; those wait below."
    # Filed again in the review, it moves again, and Undo moves it back again.
    sort_apply.accept(conn, root, fs, settings, f.sort, 0, LATER)
    assert not held.exists() and sort_apply.get_item(conn, f.sort, "email", 0).moved


def test_a_held_file_refuses_its_captures_undo_with_nothing_changed(world, sample_root, monkeypatch):
    conn, root, fs, settings, folder, made = world
    lift = attachment_email(sample_root)
    text = sort_text(made, emails=[
        {"capture": lift, "task": RIGGING, "confidence": "sure", "reason": "The lift plan", "quote": "The lift plan is attached"},
        {"capture": made.news, "not_work": True, "confidence": "sure", "reason": "Site newsletter", "quote": "the canteen menu"}],
        decisions=[], tasks=[])
    [f] = found(world, text)
    item = sort_apply.get_item(conn, f.sort, "email", 0)
    target = root / item.moved[0][0]
    page = notes_page.get(conn, RIGGING)
    copies = [(x.task, x.name) for x in Model(conn).copies if x.from_capture == lift]

    def held(src, dst):
        raise PermissionError("held by another program")

    monkeypatch.setattr(fs, "rename", held)
    out = sort_apply.undo_batch(conn, root, fs, f.sort, LATER)
    assert out.message == "Undid 1: it waits for you in the review. 1 couldn't be undone: its file is open in another program."
    m = Model(conn)
    assert m.captures[lift].filed_to == RIGGING and target.exists() and notes_page.get(conn, RIGGING) == page
    assert [(x.task, x.name) for x in m.copies if x.from_capture == lift] == copies
    assert states(conn, f.sort) == {("email", 0): "filed", ("email", 1): "waiting"}
    with pytest.raises(edits.EditError, match="is open in another program, so nothing changed"):
        edits.unfile_capture(conn, root, fs, lift, RIGGING, item.moved, LATER)


def test_unfile_refuses_a_capture_changed_since(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    item = sort_apply.get_item(conn, f.sort, "email", 0)
    with pytest.raises(edits.EditError, match="filed somewhere else since"):
        edits.unfile_capture(conn, root, fs, made.crane, INSTALLATION, [], LATER)
    edits.discard_capture(conn, root, fs, made.crane, "Made by mistake", LATER)
    with pytest.raises(edits.EditError, match="discarded since"):
        edits.unfile_capture(conn, root, fs, made.crane, RIGGING, item.moved, LATER)
    out = sort_apply.undo_batch(conn, root, fs, f.sort, LATER)
    assert out.message == "Undid 1: it waits for you in the review. 1 couldn't be undone: it was changed since."


def test_an_edited_block_stays_and_says_so(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    body = notes_page.get(conn, RIGGING)
    edited = body.replace(f"Email from Sam Example: RE: Crane booking](capture:{made.crane})", f"Sam's reply: crane booked](capture:{made.crane})")
    assert edited != body
    notes_page.put(conn, RIGGING, edited, LATER, by_owner=True)
    out = edits.unfile_capture(conn, root, fs, made.crane, RIGGING, [], LATER)
    assert out.message.endswith("Its block stays on the notes page, as you'd edited it there.")
    assert Model(conn).is_unfiled(Model(conn).captures[made.crane])


# ---- the review's emails (decision 1222) ----
def test_enter_makes_the_proposed_new_task_and_files_the_email_there(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort_apply.accept(conn, root, fs, settings, f.sort, 2, LATER)
    item = sort_apply.get_item(conn, f.sort, "email", 2)
    m = Model(conn)
    new = m.task(item.made)
    assert (item.state, item.chosen, new.title, m.parents_of(new.id), m.captures[made.seals].filed_to) == (
        "accepted", None, "Pump trial on the old seals", [REACTOR], new.id)
    assert sort_apply.how_filed(conn, m, made.seals)[0] == ("Filed", "In the sort's review of Thu 8 Oct: as proposed")
    out = sort_apply.undo_review(conn, root, fs, settings, f.sort, 2, LATER)
    m = Model(conn)
    assert m.is_unfiled(m.captures[made.seals]) and m.task(new.id).discarded == "2026-10-08 09:00:00"
    assert m.task(new.id).discard_reason == "Made in the sort's review, undone"
    assert sort_apply.get_item(conn, f.sort, "email", 2).state == "waiting" and "Un-filed" in out.message


def test_a_task_picked_files_it_there_as_changed(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort_apply.file_to(conn, root, fs, f.sort, 2, INSTALLATION, LATER)
    item = sort_apply.get_item(conn, f.sort, "email", 2)
    m = Model(conn)
    assert (item.state, item.chosen, m.captures[made.seals].filed_to) == ("changed", INSTALLATION, INSTALLATION)
    assert sort_apply.how_filed(conn, m, made.seals)[0] == (
        "Filed", f"In the sort's review of Thu 8 Oct: proposed a new task, Pump trial on the old seals, you chose {m.task(INSTALLATION).title}")
    sort_apply.undo_review(conn, root, fs, settings, f.sort, 2, LATER)
    assert Model(conn).is_unfiled(Model(conn).captures[made.seals])


def test_a_new_task_typed_is_made_under_the_parent_picked(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort_apply.new_task_for(conn, root, fs, settings, f.sort, 2, "Order new seals", INSTALLATION, LATER)
    item = sort_apply.get_item(conn, f.sort, "email", 2)
    m = Model(conn)
    assert item.state == "changed" and item.chosen == item.made and m.task(item.made).title == "Order new seals"
    assert m.parents_of(item.made) == [INSTALLATION] and m.captures[made.seals].filed_to == item.made
    with pytest.raises(edits.EditError, match="isn't waiting any more"):
        sort_apply.leave(conn, f.sort, 2, LATER)


def test_delete_leaves_it_unfiled_and_ctrl_z_brings_it_back(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort_apply.leave(conn, f.sort, 2, LATER)
    assert sort_apply.get_item(conn, f.sort, "email", 2).state == "left"
    assert Model(conn).is_unfiled(Model(conn).captures[made.seals])
    sort_apply.undo_review(conn, root, fs, settings, f.sort, 2, LATER)
    assert sort_apply.get_item(conn, f.sort, "email", 2).state == "waiting"


def test_not_work_put_aside_in_the_review_and_brought_back(world):
    conn, root, fs, settings, folder, made = world
    text = sort_text(made, emails=[{"capture": made.news, "not_work": True, "confidence": "likely", "reason": "Site newsletter",
                                    "quote": "the canteen menu"}], decisions=[], tasks=[])
    [f] = found(world, text)
    assert f.steps == () and states(conn, f.sort)[("email", 0)] == "waiting"
    sort_apply.accept(conn, root, fs, settings, f.sort, 0, LATER)
    assert Model(conn).captures[made.news].discard_reason == "Not work (the sort of 8 Oct)"
    assert sort_apply.get_item(conn, f.sort, "email", 0).put_aside
    sort_apply.undo_review(conn, root, fs, settings, f.sort, 0, LATER)
    assert not Model(conn).captures[made.news].discarded


def test_an_email_filed_by_hand_while_the_review_is_open_is_gone(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    edits.file_capture(conn, root, fs, made.seals, INSTALLATION, LATER)
    with pytest.raises(edits.EditError, match="filed or discarded since"):
        sort_apply.accept(conn, root, fs, settings, f.sort, 2, LATER)
    assert sort_apply.get_item(conn, f.sort, "email", 2).state == "gone"


def test_a_dropped_email_has_no_proposal_but_can_be_filed(world):
    conn, root, fs, settings, folder, made = world
    text = sort_text(made, emails=[{"capture": made.seals, "task": REACTOR, "confidence": "likely", "reason": "Seals", "quote": "never said"}],
                     decisions=[], tasks=[])
    [f] = found(world, text)
    with pytest.raises(edits.EditError, match="no proposal"):
        sort_apply.accept(conn, root, fs, settings, f.sort, 0, LATER)
    sort_apply.file_to(conn, root, fs, f.sort, 0, REACTOR, LATER)
    item = sort_apply.get_item(conn, f.sort, "email", 0)
    assert item.state == "changed" and item.chosen == REACTOR
    assert sort_apply.how_filed(conn, Model(conn), made.seals)[0] == (
        "Filed", f"In the sort's review of Thu 8 Oct: no proposal, you chose {Model(conn).task(REACTOR).title}")


# ---- the review's decisions and tasks (decision 1222) ----
def choices(conn, sort_id: int, **who) -> list[sort_apply.Choice]:
    out = []
    for x in sort_apply.items_of(conn, sort_id):
        if x.part == "decision" and x.state == "waiting":
            out.append(sort_apply.Choice("decision", x.pos, x.proposal["decision"], x.proposal["task"]))
        elif x.part == "task" and x.state == "waiting":
            out.append(sort_apply.Choice("task", x.pos, x.proposal["title"], x.proposal["task"], who.get(str(x.pos), x.proposal["who_person"]),
                                         x.proposal["due"], x.proposal["kind"]))
    return out


def test_make_makes_a_decision_a_task_and_a_wait_and_undo_takes_them_back(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    page = notes_page.get(conn, REACTOR)
    out = sort_apply.make(conn, root, fs, settings, f.sort, choices(conn, f.sort), LATER)
    assert out.message == "Made 1 decision, 1 task and 1 wait."
    items = {x.key: x for x in sort_apply.items_of(conn, f.sort)}
    assert all(items[k].state == "made" for k in (("decision", 0), ("task", 0), ("task", 1)))
    m = Model(conn)
    dec = m.captures[items[("decision", 0)].made]
    assert dec.item == "decision" and REACTOR in m.capture_tasks(dec)
    text = captures.read_content(root, dec)
    assert text.startswith("**decision, Run on the old seals until Thursday\n- From Priya Shah's email of Tue 6 Oct (")
    assert text.endswith(", by Priya Shah: “Let's keep running on the old seals until Thursday.”")
    [listed] = [d for d in decisions.of_tasks(m, [REACTOR], lambda cid: captures.read_content(root, m.captures[cid])) if d.capture == dec.id]
    assert listed.words == "Run on the old seals until Thursday"
    sling = m.task(items[("task", 0)].made)
    assert (sling.title, sling.due, m.parents_of(sling.id), sling.created_by) == ("Check the sling ratings", "2026-10-09", [RIGGING], made.crane)
    assert sling.assignees == ["P004"]
    w = waits.current(m, REACTOR)
    assert w is not None and items[("task", 1)].made == f"W:{w.id}" and w.on == ("P002",) and w.follow_up == "2026-10-12"
    assert (w.line, w.capture) == ("Confirm the pump trial date", made.seals)
    undone = sort_apply.undo_make(conn, root, fs, settings, f.sort, out.undo, LATER)
    assert undone.message == "Undid what was made: 3 proposals wait again."
    m = Model(conn)
    assert m.captures[dec.id].discarded and m.task(sling.id).discarded and waits.current(m, REACTOR) is None
    assert notes_page.get(conn, REACTOR) == page
    assert all(x.state == "waiting" for x in sort_apply.items_of(conn, f.sort) if x.part != "email" and x.key != ("email", 2))


def test_a_wait_needs_its_who_and_changes_are_kept(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    chosen = choices(conn, f.sort, **{"1": None})
    with pytest.raises(edits.EditError, match="A wait needs someone it waits on"):
        sort_apply.make(conn, root, fs, settings, f.sort, chosen, LATER)
    assert all(x.state == "waiting" for x in sort_apply.items_of(conn, f.sort) if x.part != "email" and x.key != ("email", 0))  # nothing made
    [sling] = [c for c in choices(conn, f.sort) if c.part == "task" and c.pos == 0]
    sort_apply.make(conn, root, fs, settings, f.sort, [sort_apply.Choice("task", 0, "Check the new slings", INSTALLATION, None, "", "task")], LATER)
    item = sort_apply.get_item(conn, f.sort, "task", 0)
    assert json.loads(item.chosen) == {"words": "Check the new slings", "task": INSTALLATION, "who": None, "due": ""}
    assert sling.words == "Check the sling ratings"


def test_operators_in_the_sorters_words_make_nothing(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort_apply.make(conn, root, fs, settings, f.sort, [sort_apply.Choice("decision", 0, "Ask @Dana about pump #2 **due, fri", REACTOR)], LATER)
    m = Model(conn)
    dec = m.captures[sort_apply.get_item(conn, f.sort, "decision", 0).made]
    assert dec.item == "decision" and "Dana" not in {p.name for p in m.people.values()}
    assert m.task(REACTOR).due == Model(conn).task(REACTOR).due and not [c for c in m.captures.values() if c.item == "param"]


def test_delete_on_a_proposal_leaves_it_not_made(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort_apply.decline(conn, f.sort, "decision", 0, LATER)
    assert sort_apply.get_item(conn, f.sort, "decision", 0).state == "left"
    sort_apply.undecline(conn, f.sort, "decision", 0, LATER)
    assert sort_apply.get_item(conn, f.sort, "decision", 0).state == "waiting"


# ---- done (decisions 1222 and 1225) ----
def test_the_done_counts(world):
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    sort = sort_apply.get_sort(conn, f.sort)
    assert not sort_apply.is_done(sort_apply.items_of(conn, f.sort))
    sort_apply.accept(conn, root, fs, settings, f.sort, 2, LATER)
    made_ = [c for c in choices(conn, f.sort) if c.part == "task"]
    sort_apply.make(conn, root, fs, settings, f.sort, made_, LATER)
    sort_apply.decline(conn, f.sort, "decision", 0, LATER)
    items = sort_apply.items_of(conn, f.sort)
    assert sort_apply.is_done(items) and sort_apply.can_undo_batch(conn, sort) == 0
    c = sort_apply.counts(items)
    assert sort_apply.toast_words(c) == "The sort filed 1 email and put aside 1. Nothing else waits for you."
    assert sort_apply.done_lines(sort, c) == [
        "The sort of Thu 8 Oct is done",
        "2 emails filed: 1 as the sort came in, 1 by you, 1 of them to a new task",
        "1 put aside as not work",
        "1 task and 1 wait made; 1 decision not made",
        "Of the 1 proposal you reviewed, you kept 1 as proposed, changed 0 and left 0. The sort file is kept in Imports.",
    ]
    assert sort_apply.band_words(sort, c, AT.date())[1] == "It filed 1 email it was sure of and put aside 1 as not work."


def test_nothing_done_and_nothing_waiting_says_nothing():
    assert sort_apply.toast_words(sort_apply.Counts()) is None


# ---- schema 33 (decision 1215) ----
def test_schema_32_comes_up_to_33_after_a_copy_to_the_backup_folder(tmp_path):
    import zipfile

    root = tmp_path / "DocRepoData-v32"
    with zipfile.ZipFile(ROOTS / "v32.zip") as z:
        z.extractall(root)
    fs = SafeFS([root])
    settings = Settings.load(root)
    settings.backup_dir = str(tmp_path / "Backups")
    settings.save(fs, root)
    conn = db.connect(fs, root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION  # 35 since release 5.270
        assert conn.execute("SELECT count(*) FROM sorts").fetchone()[0] == 0
        cols = [r[1] for r in conn.execute("PRAGMA table_info(sort_items)")]
        assert cols == ["sort", "part", "pos", "capture", "proposal", "state", "chosen", "made", "moved", "at"]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO sort_items (sort, part, pos, state) VALUES (1, 'email', 0, 'maybe')")
    finally:
        conn.close()
    copy = tmp_path / "Backups" / "Database" / "docs-before-v32.db"
    old = sqlite3.connect(copy)
    try:
        assert old.execute("PRAGMA user_version").fetchone()[0] == 32
    finally:
        old.close()
