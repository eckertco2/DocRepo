"""The sort, applied and reviewed (release 5.264, the email intake's release D; the design workspace's
``docs/mods/email-intake-plan.md``, decisions 1215 to 1226), without Qt: a sort file found in Copilot's folder, checked,
kept in Imports and recorded; its sure filings and sure not-work applied in steps; the batch Undo, with a saved file moved
back and a held file refusing; a capture filed by hand before its step; a file seen twice; a later sort replacing what
waits; the review's actions and Make, with their Undo; the words; and schema 32 upgraded to 33. Since release 5.281 (the
sorter in batches; ``docs/mods/memos-2026-12-16-plan.md``, decisions 1353 to 1355): a file found while the sort waits joins
it, every file kept in ``sort_files``, an email the sorter couldn't place waiting with no proposal, a sure filing onto a
closed task by the day its email was sent, and schema 36 upgraded to 37. Every email, name and ID here is made up."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from docrepo import captures, current, db, decisions, edits, notes_page, sort_apply, sort_file, tree_files, waits
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from msg_builder import FakeAttachment, FakeEmail, build
from unfiled_emails import G1, INSTALLATION, REACTOR, RIGGING, SEAL_ORDER, capture, email, index, make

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


# ---- files joining the sort (release 5.281, decision 1354) ----
def lift_email(world, sent: datetime = datetime(2026, 10, 7, 15, 0)) -> str:
    """One more unfiled email, about the lift."""
    return capture(world[:3], email("Lift plan", "Mike Ortiz", "The lift plan is ready for review.", sent=sent))


def test_a_file_found_while_the_sort_waits_joins_it(world):
    conn, root, fs, settings, folder, made = world
    [first] = found(world)
    [second] = found(world, sort_text(made, emails=[], decisions=[], tasks=[]), name="email-sort-2026-10-08-0800-b01.json", at=LATER)
    assert second.sort == first.sort and second.steps == ()
    assert states(conn, first.sort) == {("email", 0): "filed", ("email", 1): "aside", ("email", 2): "waiting",
                                        ("decision", 0): "waiting", ("task", 0): "waiting", ("task", 1): "waiting"}
    assert conn.execute("SELECT count(*) FROM sorts").fetchone()[0] == 1
    rows = conn.execute("SELECT sort, file, sorted_at, found, failed FROM sort_files ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [  # each file as it's kept in Imports
        (first.sort, "2026-10-08 0745 email-sort-2026-10-08-0742.json", "2026-10-08T07:42", "2026-10-08 07:45:00", None),
        (first.sort, "2026-10-08 0900 email-sort-2026-10-08-0800-b01.json", "2026-10-08T07:42", "2026-10-08 09:00:00", None)]
    assert all((root / "Imports" / r[1]).exists() for r in rows)
    sort = sort_apply.get_sort(conn, first.sort)
    assert sort_apply.files_of(conn, sort.id) == 2
    assert sort_apply.title_words(sort, 2) == "The sort of Thu 8 Oct, 07:42, and 1 more file"
    assert sort_apply.title_words(sort, 5) == "The sort of Thu 8 Oct, 07:42, and 4 more files"
    assert sort_apply.title_words(sort, 1) == "The sort of Thu 8 Oct, 07:42"
    c = sort_apply.counts(sort_apply.items_of(conn, sort.id))
    assert sort_apply.header_words(sort, c, 2) == "3 emails sorted. When they came in, DocRepo filed the 1 sure one and put aside 1 sure as not work."


def test_a_joining_file_goes_after_the_sort_and_replaces_the_same_email_whole(world):
    """Decision 1354, amended by release 5.281's fixes: its items are numbered after the sort's own in each part; the seals
    email it places again replaces everything of it still waiting (its email, its decision and its wait), and nothing of
    any other email; its own sure filing is its one step."""
    conn, root, fs, settings, folder, made = world
    lift = lift_email(world)
    [first] = found(world)
    text = sort_text(made, emails=[
        {"capture": made.seals, "task": REACTOR, "confidence": "likely", "reason": "The reactor work", "quote": "the replacement seals ship Thursday"},
        {"capture": lift, "task": RIGGING, "confidence": "sure", "reason": "The lift plan", "quote": "The lift plan is ready"}],
        decisions=[{"capture": lift, "task": RIGGING, "decision": "The lift plan is ready", "by": "", "quote": "lift plan is ready"}], tasks=[])
    [second] = found(world, text, name="email-sort-2026-10-08-0800-b02.json", at=LATER, apply=False)
    assert second.sort == first.sort and second.steps == (4,)
    got = states(conn, first.sort)
    assert got[("email", 2)] == "replaced" and got[("email", 3)] == "waiting" and got[("email", 4)] == "waiting"
    assert got[("decision", 0)] == "replaced" and got[("decision", 1)] == "waiting"  # the seals email's, and the lift's
    assert got[("task", 0)] == "waiting" and got[("task", 1)] == "replaced" and ("task", 2) not in got  # the crane's kept
    assert sort_apply.get_item(conn, first.sort, "email", 3).task == REACTOR
    sort_apply.apply_all(conn, root, fs, second, LATER)
    assert Model(conn).captures[lift].filed_to == RIGGING and states(conn, first.sort)[("email", 4)] == "filed"


def test_a_dropped_email_already_waiting_in_the_sort_isnt_listed_twice(world):
    conn, root, fs, settings, folder, made = world
    [first] = found(world)
    text = sort_text(made, emails=[{"capture": made.seals, "task": REACTOR, "confidence": "likely", "reason": "Seals", "quote": "never said"}],
                     decisions=[], tasks=[])
    found(world, text, name="email-sort-2026-10-08-0800-b02.json", at=LATER)
    got = states(conn, first.sort)
    assert got[("email", 2)] == "waiting" and got[("email", 3)] == "dropped"


def test_a_file_found_when_the_sort_is_done_starts_a_new_one(world):
    conn, root, fs, settings, folder, made = world
    text = sort_text(made, emails=[
        {"capture": made.crane, "task": RIGGING, "confidence": "sure", "reason": "A reply in the crane booking thread",
         "quote": "the crane is booked for Tuesday"}], decisions=[], tasks=[])
    [first] = found(world, text)
    assert sort_apply.is_done(sort_apply.items_of(conn, first.sort))
    [second] = found(world, sort_text(made, emails=[], decisions=[], tasks=[]), name="email-sort-2026-10-08-0800-b01.json", at=LATER)
    assert second.sort != first.sort and sort_apply.latest(conn).id == second.sort
    assert states(conn, first.sort) == {("email", 0): "filed"}
    assert sort_apply.can_undo_batch(conn, sort_apply.get_sort(conn, first.sort)) == 0  # no longer the latest
    assert [r[0] for r in conn.execute("SELECT sort FROM sort_files ORDER BY id")] == [first.sort, second.sort]


def test_a_file_that_fails_joins_nothing_and_is_kept_in_sort_files(world):
    conn, root, fs, settings, folder, made = world
    [first] = found(world)
    [bad] = found(world, "{oops", name="email-sort-2026-10-08-0800-b02.json", at=LATER)
    assert bad.failed == "not-json" and bad.sort != first.sort and sort_apply.latest(conn).id == first.sort
    assert states(conn, first.sort)[("email", 2)] == "waiting"
    assert conn.execute("SELECT sort, failed FROM sort_files ORDER BY id DESC LIMIT 1").fetchone()[:] == (bad.sort, "not-json")
    assert found(world, "{oops", name="email-sort-2026-10-08-0801-b02.json", at=LATER) == []  # its digest is known


def test_the_batch_undo_covers_every_file_of_the_joined_sort(world):
    conn, root, fs, settings, folder, made = world
    lift = lift_email(world)
    [first] = found(world)
    text = sort_text(made, emails=[{"capture": lift, "task": RIGGING, "confidence": "sure", "reason": "The lift plan",
                                    "quote": "The lift plan is ready"}], decisions=[], tasks=[])
    found(world, text, name="email-sort-2026-10-08-0800-b02.json", at=LATER)
    sort = sort_apply.get_sort(conn, first.sort)
    assert sort_apply.can_undo_batch(conn, sort) == 3  # the crane and the lift filed, the newsletter put aside
    out = sort_apply.undo_batch(conn, root, fs, first.sort, LATER)
    assert out.message == "Undid 3: they wait for you in the review."
    m = Model(conn)
    assert all(m.is_unfiled(m.captures[c]) for c in (made.crane, made.news, lift))


def test_the_unfiled_list_is_written_once_a_file_is_found(world):
    """The emails a file named leave the batches before the sorter reads its next one."""
    from docrepo import unfiled_page

    conn, root, fs, settings, folder, made = world
    found(world, apply=False)
    text = root.joinpath(*unfiled_page.UNFILED_PAGE).read_text(encoding="utf-8")
    assert "3 unfiled: 0 to sort, 3 waiting in the review, 0 left by you." in text

def test_an_email_two_files_name_is_proposed_once(world):
    """Release 5.281's fixes: two files naming one email (a batch sorted twice) leave one set of its decisions and waits,
    and the sort counts it as one email, on its header and its Done screen."""
    conn, root, fs, settings, folder, made = world
    seals = {"emails": [{"capture": made.seals, "project": REACTOR, "new_task": "Pump trial", "confidence": "likely",
                         "reason": "Seals", "quote": "keep running on the old seals until Thursday"}],
             "decisions": [{"capture": made.seals, "task": REACTOR, "decision": "Run on the old seals until Thursday", "by": "Priya",
                            "quote": "Let's keep running on the old seals until Thursday."}],
             "tasks": [{"capture": made.seals, "task": REACTOR, "title": "Confirm the pump trial date", "who": "Priya", "due": "2026-10-12",
                        "kind": "wait", "quote": "confirm the pump trial date"}]}
    [first] = found(world, sort_text(made, **seals), name="email-sort-2026-10-08-0742-b01.json")
    [second] = found(world, sort_text(made, sorted_at="2026-10-08T08:02", **seals), name="email-sort-2026-10-08-0802-b01.json", at=LATER)
    assert second.sort == first.sort
    items = sort_apply.items_of(conn, first.sort)
    waiting = [(x.part, x.pos) for x in items if x.state == "waiting"]
    assert waiting == [("email", 1), ("decision", 1), ("task", 1)]  # the second file's, once each
    c = sort_apply.counts(items)
    assert (c.emails, c.waiting_decisions, c.waiting_tasks, c.decisions_not, c.tasks_not) == (1, 1, 1, 0, 0)
    sort = sort_apply.get_sort(conn, first.sort)
    assert sort_apply.header_words(sort, c, 2) == "1 email sorted."
    sort_apply.leave(conn, first.sort, 1, LATER)
    for x in sort_apply.items_of(conn, first.sort):
        if x.part != "email" and x.state == "waiting":
            sort_apply.decline(conn, first.sort, x.part, x.pos, LATER)
    done = sort_apply.done_lines(sort, sort_apply.counts(sort_apply.items_of(conn, first.sort)))
    assert done[2] == "1 left unfiled, in the Unfiled view" and done[3] == "1 decision and 1 task not made"


def test_a_list_that_cant_be_written_loses_no_step(world, monkeypatch):
    """Release 5.281's fixes: anything that goes wrong writing the list after a file is found is logged, and the file's
    sure emails are still returned as its steps and applied."""
    from docrepo import unfiled_page

    conn, root, fs, settings, folder, made = world

    def broken(*args, **kwargs):
        raise RuntimeError("made up")

    monkeypatch.setattr(unfiled_page, "write_now", broken)
    [f] = found(world)
    assert f.steps == (0, 1)
    assert states(conn, f.sort)[("email", 0)] == "filed" and Model(conn).captures[made.crane].filed_to == RIGGING


def test_a_ticks_files_of_one_sort_run_as_one():
    """Release 5.281's fixes: one run, and one toast, for the usable files a tick found for one sort; a failed file apart."""
    got = sort_apply.merge([sort_apply.Found(4, None, (0, 1)), sort_apply.Found(5, "not-json"), sort_apply.Found(4, None, (3,))])
    assert got == [sort_apply.Found(4, None, (0, 1, 3)), sort_apply.Found(5, "not-json")]
    assert sort_apply.merge([]) == []


# ---- the batches keep their numbers through a run (release 5.281's fixes) ----
def batch_ids(root, n: int) -> list[str]:
    from docrepo import unfiled_page

    text = root.joinpath(*unfiled_page.BATCH_DIR, unfiled_page.BATCH_NAME.format(n=n)).read_text(encoding="utf-8")
    return [line.split(". ", 1)[1] for line in text.split("\n") if line.startswith("## ")]


def test_a_run_keeps_each_batch_and_new_email_goes_after_the_last(world, monkeypatch):
    """The batches cut newest first; the sorter's Batch 01 found and its sure email filed; the intake saving three new
    emails, each save writing the pages: Batch 02 and 03 still hold their own emails, the new ones are in batches after
    the last, and the count line names the batches there are. A second file, for Batch 02, joins the sort and moves
    nothing. A write more than an hour after the last file numbers them again from Batch 01, newest first."""
    from docrepo import unfiled_page
    from docrepo.pages import Pages

    conn, root, fs, settings, folder, made = world
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    b, c, d = (capture(world[:3], email(f"Lift plan part {n}", "Mike Ortiz", f"Part {n} of the lift plan is ready.",
                                         sent=datetime(2026, 10, n + 1, 8, 0))) for n in (1, 2, 3))
    start = datetime(2026, 10, 8, 7, 0)
    unfiled_page.write(Pages(Model(conn), start.date(), start), root, fs)
    assert [batch_ids(root, n) for n in (1, 2, 3)] == [[made.crane, made.news], [made.seals, d], [c, b]]
    text = sort_text(made, emails=[
        {"capture": made.crane, "task": RIGGING, "confidence": "sure", "reason": "The crane booking", "quote": "the crane is booked for Tuesday"},
        {"capture": made.news, "not_work": True, "confidence": "likely", "reason": "Site newsletter", "quote": "the canteen menu"}],
        decisions=[], tasks=[])
    first = datetime(2026, 10, 8, 7, 5)
    found(world, text, name="email-sort-2026-10-08-0704-b01.json", at=first)  # the crane filed at once, the news waits
    new = [capture(world[:3], email(f"Crane lift {n}", "Dana Kim", f"Lift {n} is set.", sent=datetime(2026, 10, 8, 7, 5 + n)))
           for n in (1, 2, 3)]  # the intake's, each saved (and the pages written) 5 minutes after it was sent
    assert batch_ids(root, 2) == [made.seals, d] and batch_ids(root, 3) == [c, b]
    assert batch_ids(root, 4) == [new[1], new[0]] and batch_ids(root, 5) == [new[2]]
    assert "has no emails to sort now" in root.joinpath(*unfiled_page.BATCH_DIR, "Batch 01.md").read_text(encoding="utf-8")
    listed = root.joinpath(*unfiled_page.UNFILED_PAGE).read_text(encoding="utf-8")
    assert "\n8 unfiled: 7 to sort in 4 batches (02 to 05), 1 waiting in the review, 0 left by you.\n" in listed
    second = sort_text(made, emails=[
        {"capture": made.seals, "task": REACTOR, "confidence": "likely", "reason": "The reactor work", "quote": "the replacement seals ship Thursday"},
        {"capture": d, "unplaced": True, "reason": "No thread or task it fits"}], decisions=[], tasks=[])
    found(world, second, name="email-sort-2026-10-08-0718-b02.json", at=datetime(2026, 10, 8, 7, 20))
    assert batch_ids(root, 3) == [c, b] and batch_ids(root, 4) == [new[1], new[0]]
    assert unfiled_page.batch_captures(conn, 2) == sorted([made.seals, d])  # given to Batch 02, kept while they wait
    later = datetime(2026, 10, 8, 8, 21)  # more than an hour after the last file
    unfiled_page.write(Pages(Model(conn), later.date(), later), root, fs)
    assert [batch_ids(root, n) for n in (1, 2, 3)] == [[new[2], new[1]], [new[0], c], [b]]
    assert all("has no emails to sort now" in root.joinpath(*unfiled_page.BATCH_DIR, f"Batch 0{n}.md").read_text(encoding="utf-8")
               for n in (4, 5))
    assert unfiled_page.batch_captures(conn, 2) == sorted([new[0], c])  # numbered afresh, those to sort only



# ---- an email not placed, and a closed task by date (decisions 1353 and 1355) ----
def test_an_email_not_placed_waits_with_no_proposal(world):
    conn, root, fs, settings, folder, made = world
    text = sort_text(made, emails=[{"capture": made.news, "unplaced": True, "reason": "No thread or task it fits"}], decisions=[], tasks=[])
    [f] = found(world, text, apply=False)
    [x] = sort_apply.items_of(conn, f.sort)
    assert (x.state, x.unplaced, x.proposed, x.kind, x.at_once, f.steps) == ("waiting", True, False, "not placed", False, ())
    assert sort_apply.proposed_words(Model(conn), x) == "no proposal"
    with pytest.raises(edits.EditError, match="couldn't place this one"):
        sort_apply.accept(conn, root, fs, settings, f.sort, 0, LATER)
    sort_apply.file_to(conn, root, fs, f.sort, 0, RIGGING, LATER)
    x = sort_apply.get_item(conn, f.sort, "email", 0)
    c = sort_apply.counts([x])
    assert x.state == "changed" and (c.filed_by_you, c.kept, c.changed, c.left_proposals) == (1, 0, 0, 0)  # no proposal reviewed


def test_a_sure_filing_onto_a_task_closed_after_the_email_is_made_at_once(world):
    """Decision 1355: a sure filing onto a closed task, its email sent before it closed, is filed at once and the task
    stays closed; Enter on a likely one files it too."""
    conn, root, fs, settings, folder, made = world
    early = lift_email(world, datetime(2026, 9, 25, 10, 0))
    other = capture(world[:3], email("Seal PO", "Tyler Nguyen", "The seal PO number is in the system.", sent=datetime(2026, 9, 26, 9, 0)))
    text = sort_text(made, emails=[
        {"capture": early, "task": SEAL_ORDER, "confidence": "sure", "reason": "The seal order", "quote": "The lift plan is ready"},
        {"capture": other, "task": SEAL_ORDER, "confidence": "likely", "reason": "The seal order", "quote": "seal PO number"}],
        decisions=[], tasks=[])
    [f] = found(world, text)
    assert f.steps == (0,)
    m = Model(conn)
    assert m.captures[early].filed_to == SEAL_ORDER and m.task(SEAL_ORDER).state == "Closed"
    sort_apply.accept(conn, root, fs, settings, f.sort, 1, LATER)
    assert Model(conn).captures[other].filed_to == SEAL_ORDER


def test_a_sure_filing_onto_a_closed_task_goes_by_the_newest_email(world):
    """Release 5.285 (decision 1373): a capture whose first email came before the spare seal order closed (28 Sep) and
    its newest after isn't filed there, sure or not: it waits, dropped as not-open; with both before, it's filed at once."""
    conn, root, fs, settings, folder, made = world
    after = capture(world[:3], email("Seal PO", "Tyler Nguyen", "The seal PO number is in the system.", sent=datetime(2026, 9, 26, 9, 0)),
                    email("RE: Seal PO", "Tyler Nguyen", "The seal invoice is paid.", sent=datetime(2026, 10, 2, 9, 0)))
    both = capture(world[:3], email("Seal PO", "Tyler Nguyen", "The seal PO number is in the system.", sent=datetime(2026, 9, 25, 9, 0)),
                   email("RE: Seal PO", "Tyler Nguyen", "The seal came in this morning.", sent=datetime(2026, 9, 28, 8, 0)))
    text = sort_text(made, emails=[
        {"capture": after, "task": SEAL_ORDER, "confidence": "sure", "reason": "The seal order", "quote": "seal PO number"},
        {"capture": both, "task": SEAL_ORDER, "confidence": "sure", "reason": "The seal order", "quote": "seal PO number"}],
        decisions=[], tasks=[])
    [f] = found(world, text)
    items = {x.key: x for x in sort_apply.items_of(conn, f.sort)}
    assert (items[("email", 0)].dropped, items[("email", 0)].state) == ("not-open", "waiting")
    m = Model(conn)
    assert m.captures[after].filed_to is None and m.captures[both].filed_to == SEAL_ORDER and m.task(SEAL_ORDER).state == "Closed"


def test_a_decision_on_a_closed_task_is_made_there_and_the_task_stays_closed(world):
    """Release 5.285 (decision 1374): a decision the check kept on a closed task, its email sent before the task closed,
    waits for the owner's yes; Make makes it on that task, which stays Closed, and the decision register lists it."""
    conn, root, fs, settings, folder, made = world
    early = capture(world[:3], email("Seal PO", "Tyler Nguyen", "We agreed to order the spare seal from the usual supplier.",
                                     sent=datetime(2026, 9, 25, 9, 0)))
    text = sort_text(made, emails=[
        {"capture": early, "task": SEAL_ORDER, "confidence": "sure", "reason": "The seal order", "quote": "order the spare seal"}],
        decisions=[{"capture": early, "task": SEAL_ORDER, "decision": "Order the spare seal from the usual supplier", "by": "",
                    "quote": "We agreed to order the spare seal from the usual supplier."}], tasks=[])
    [f] = found(world, text)
    items = {x.key: x for x in sort_apply.items_of(conn, f.sort)}
    assert items[("decision", 0)].state == "waiting" and items[("decision", 0)].dropped is None
    closed = Model(conn).task(SEAL_ORDER).closed
    out = sort_apply.make(conn, root, fs, settings, f.sort, choices(conn, f.sort), LATER)
    assert out.message == "Made 1 decision."
    m = Model(conn)
    assert (m.task(SEAL_ORDER).state, m.task(SEAL_ORDER).closed) == ("Closed", closed)
    dec = m.captures[sort_apply.get_item(conn, f.sort, "decision", 0).made]
    assert dec.item == "decision" and SEAL_ORDER in m.capture_tasks(dec)
    [listed] = [d for d in decisions.of_tasks(m, [SEAL_ORDER], lambda cid: captures.read_content(root, m.captures[cid])) if d.capture == dec.id]
    assert listed.words == "Order the spare seal from the usual supplier"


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
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION  # 37 since release 5.281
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


# ---- schema 37 (release 5.281, decision 1354) ----
def test_schema_36_comes_up_to_37_with_each_sort_as_its_files_first_row(tmp_path):
    """The v36 root's docs.db, given two sorts (one failed) before the upgrade: each is copied into sort_files; and
    sort_batches is there, empty, so the first write numbers the batches from Batch 01."""
    import zipfile

    root = tmp_path / "DocRepoData-v36"
    with zipfile.ZipFile(ROOTS / "v36.zip") as z:
        z.extractall(root)
    old = sqlite3.connect(root / "System" / "docs.db")
    try:
        assert old.execute("PRAGMA user_version").fetchone()[0] == 36
        old.execute("INSERT INTO sorts (file, digest, sorted_at, found, failed) VALUES ('email-sort-2026-10-08-0742.json', 'aa', "
                    "'2026-10-08T07:42', '2026-10-08 07:45:00', NULL)")
        old.execute("INSERT INTO sorts (file, digest, sorted_at, found, failed) VALUES ('email-sort-2026-10-08-0650.json', 'bb', '', "
                    "'2026-10-08 07:46:00', 'not-json')")
        old.commit()
    finally:
        old.close()
    conn = db.connect(SafeFS([root]), root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 39
        rows = [tuple(r) for r in conn.execute("SELECT id, sort, file, digest, sorted_at, found, failed FROM sort_files ORDER BY id")]
        assert rows == [(1, 1, "email-sort-2026-10-08-0742.json", "aa", "2026-10-08T07:42", "2026-10-08 07:45:00", None),
                        (2, 2, "email-sort-2026-10-08-0650.json", "bb", "", "2026-10-08 07:46:00", "not-json")]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO sort_files (sort, file, digest) VALUES (1, 'x', 'aa')")  # a digest once
        assert conn.execute("SELECT count(*) FROM sort_batches").fetchone()[0] == 0
        assert [r[1] for r in conn.execute("PRAGMA table_info(sort_batches)")] == ["capture", "batch", "given"]
    finally:
        conn.close()


def test_a_wait_the_sort_makes_takes_its_task_off_now_and_undo_puts_it_back(world):
    """Release 5.327 (docs/mods/email-notes-2026-12-29-plan.md, decision 1610)."""
    conn, root, fs, settings, folder, made = world
    [f] = found(world)
    for task in (RIGGING, REACTOR, INSTALLATION):
        current.put(conn, task, None)
    out = sort_apply.make(conn, root, fs, settings, f.sort, choices(conn, f.sort), LATER)
    assert waits.current(Model(conn), REACTOR) is not None and current.stored(conn) == [RIGGING, INSTALLATION]
    sort_apply.undo_make(conn, root, fs, settings, f.sort, out.undo, LATER)
    assert current.stored(conn) == [RIGGING, REACTOR, INSTALLATION]
