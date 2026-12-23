"""Filing what's accepted (release 5.284, stage G of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decisions 1251 to 1257): the owner's choices on the made-up debrief's proposals
(``tests/fixtures/meetings/debrief/proposals-good.json``), kept in ``app_state``, then Settle and its Undo, in a sample
root with the debrief as a meeting and its record kept. Made-up people and words only."""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from docrepo import agenda, capacity, captures, conversations, db, decisions, edits, meeting_check, meeting_clean, meeting_file
from docrepo import meeting_pack, meeting_page, meeting_record, meeting_rows, notes_page, tagged, tasks, transcripts, tree_files
from docrepo import priorities, save, turns, vocabulary, waits
from docrepo.config import Settings
from docrepo.detail import Pages, PageState
from docrepo.meeting_file import TOP, Choice, Merge, Parent
from docrepo.meeting_record import Context, check_proposals
from docrepo.model import Model, Person
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, save_capture

DEBRIEF = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief"
MEETING = "T000123"
VTT = (DEBRIEF / "transcript.vtt").read_text(encoding="utf-8")
NORMALIZE = (DEBRIEF / "normalize-good.json").read_text(encoding="utf-8")
NOTES = (DEBRIEF / "notes.md").read_text(encoding="utf-8")
RECORD = (DEBRIEF / "record-good.md").read_text(encoding="utf-8")
PROPOSALS = (DEBRIEF / "proposals-good.json").read_text(encoding="utf-8")
AT = datetime(2026, 12, 10, 16, 0)
WHEN = datetime(2026, 12, 15, 9, 0)
LATER = datetime(2026, 12, 15, 9, 5)
SETTINGS = Settings(me="P001")
PEOPLE = {
    "P001": Person("P001", "Me", 40, "active", None, []),
    "P002": Person("P002", "Priya Shah", 40, "active", None, ["Priya", "PS"]),
    "P003": Person("P003", "Tom Becker", 40, "active", None, ["Tom", "Thomas"]),
    "P004": Person("P004", "Mike Ortiz", 32, "active", None, ["Mike", "Michael"]),
    "P005": Person("P005", "Tyler Nguyen", 40, "active", None, ["Tyler"]),
}
#: An operator's start left live: ``@``, ``#`` or ``**`` at a line's start, after a space or after "(".
LIVE = re.compile(r"(^|[\s(])(@|#|\*\*)", re.M)


# ---- the choices, on the file alone ----
def report_of(text: str = PROPOSALS, **kw: Any) -> meeting_record.ProposalsReport:
    """The proposals checked against the made-up debrief as a check reads it: notes and a transcript."""
    base: dict[str, Any] = dict(meeting=MEETING, tier="full", has_notes=True, numbered=turns.read(VTT).turns, people=PEOPLE,
                                open_tasks={MEETING})
    base.update(kw)
    return check_proposals(text, Context(**base))


def edited(*edits_: tuple[int, dict[str, Any]], text: str = PROPOSALS, add: list[dict[str, Any]] | None = None) -> str:
    """The good proposals with some items' fields changed, and any items added."""
    data = json.loads(text)
    for index, change in edits_:
        data["items"][index].update(change)
    data["items"] += add or []
    return json.dumps(data, ensure_ascii=False)


def test_starting_approves_what_the_notes_have_and_leaves_out_what_only_the_transcript_has():
    choices = meeting_file.starting(report_of(), meeting_pack.BOTH)
    assert list(choices) == [*(f"A{n}" for n in range(1, 10)), "D1", "D2", "Q1", "V1", "V2"]
    accepted = {k for k, c in choices.items() if c.accepted}
    assert accepted == {*(f"A{n}" for n in range(1, 9)), "D1", "V1", "V2"}
    assert all(c.accepted is False for k, c in choices.items() if k not in accepted)  # A9, D2 and Q1: transcript only
    assert all(c.changes() == {} and c.reason == "" for c in choices.values())


def test_with_a_transcript_only_every_row_starts_left_out():
    assert {c.accepted for c in meeting_file.starting(report_of(), meeting_pack.TRANSCRIPT_ONLY).values()} == {False}


def test_each_source_starts_as_the_owners_notes_have_it():
    """Decision 1510: a conflict is in the owner's notes, so it starts approved; a question for no one in People can't be."""
    text = edited((1, {"cites": ["T999"]}), (2, {"source": "conflict"}), (3, {"source": "notes only", "cites": ["N"]}),
                  (4, {"source": "conflict", "cites": ["T021"], "notes_backed": False}), (5, {"cites": ["T036"]}),
                  (6, {"notes_backed": False}), (9, {"source": "conflict"}), (10, {"source": "notes only", "cites": ["N"]}),
                  (11, {"source": "both", "person": "Someone Else"}))
    choices = meeting_file.starting(report_of(text), meeting_pack.BOTH)
    assert "A2" not in choices  # no-such-turn stops it
    assert {k: c.accepted for k, c in choices.items() if k in ("A3", "A4", "A5", "A6", "A7", "D1", "D2", "Q1")} == {
        "A3": True, "A4": True, "A5": False, "A6": True, "A7": True, "D1": False, "D2": True, "Q1": False}
    assert meeting_file.starting(report_of(edited((11, {"source": "both"}))), meeting_pack.BOTH)["Q1"].accepted is True


def test_the_digest_leaves_line_endings_and_a_bom_aside():
    d = meeting_file.digest(PROPOSALS)
    assert d == meeting_file.digest("\ufeff" + PROPOSALS.replace("\n", "\r\n") + "\n\n")
    assert d != meeting_file.digest(PROPOSALS.replace("Pull the pump", "Pull the motor"))
    assert re.fullmatch(r"[0-9a-f]{64}", d)


# ======== against a data root ========
@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    yield conn, data_root, fs
    conn.close()


def debrief(env, notes: str = NOTES, transcript: str | None = VTT) -> str:
    """The made-up debrief as a meeting, V-110 on the tag list."""
    conn, root, fs = env
    if not any(lb.label == "V-110" for lb in tagged.read_labels(conn)):
        tagged.add_label(conn, "V-110", AT, "Isolation valve", aliases=["V110"])
    draft = CaptureDraft(content=notes, meeting=True, meeting_name="2026-12-10 Pump trip debrief", transcript=transcript or "")
    return save_capture(conn, root, fs, SETTINGS, draft, AT).meeting


def confirm(env, meeting_id: str) -> None:
    """The good normalize file confirmed as proposed, as the command keeps it, so the record's quotes are found."""
    conn, root, fs = env
    model = Model(conn)
    said = meeting_pack.read_transcript(root, meeting_id, meeting_pack.choose_transcript(model, meeting_id))
    report = meeting_check.check_normalize(NORMALIZE.replace(MEETING, meeting_id), meeting_id, said.name, said.reading, model.people)
    meeting_clean.write_confirmed(fs, root, meeting_clean.confirmed(report.normalize, meeting_clean.as_proposed(report),
                                                                    said.fingerprint, WHEN))


def context(env, meeting_id: str) -> Context:
    return meeting_record.context(env[0], env[1], SETTINGS, meeting_id)


def kept_debrief(env) -> tuple[str, str]:
    """The debrief with its notes and transcript, confirmed, and its record kept: the meeting and the record's document."""
    m = debrief(env)
    confirm(env, m)
    text = RECORD.replace(MEETING, m)
    report = meeting_record.check_record(text, context(env, m))
    return m, meeting_record.keep(env[0], env[1], env[2], SETTINGS, m, text, report, WHEN).document


def proposals(env, m: str, text: str = PROPOSALS) -> tuple[str, meeting_record.ProposalsReport]:
    text = text.replace(MEETING, m)
    return text, check_proposals(text, context(env, m))


def choose(report: meeting_record.ProposalsReport, mode: str = meeting_pack.BOTH, **rows: dict[str, Any]) -> dict[str, Choice]:
    """Every row accepted, then each row named changed."""
    choices = {k: replace(c, accepted=True)
               for k, c in meeting_file.starting(report, mode).items()}
    for k, change in rows.items():
        choices[k] = replace(choices[k], **change)
    return choices


def settle(env, m: str, text: str, report: meeting_record.ProposalsReport, choices: dict[str, Choice],
           at: datetime = WHEN, merges: list[meeting_file.Merge] | None = None, added: list[Choice] | None = None,
           parents: list[Parent] | None = None) -> edits.Outcome:
    conn, root, fs = env
    return meeting_file.settle(conn, root, fs, SETTINGS, m, report, text, choices, at, merges or [], added=added or [], parents=parents or [])


def make_one(rows: list[str], choices: dict[str, Choice], report: meeting_record.ProposalsReport, number: int = 1) -> meeting_file.Merge:
    """Several follow-ups as one task, as the meeting workspace hands a block over."""
    assert set(rows) <= {p.id for p in report.offered("follow-up")}
    return meeting_file.Merge(f"M{number}", rows, {x: replace(choices[x]) for x in rows}, Choice(f"M{number}", True))


def content(env, capture_id: str) -> str:
    return captures.read_content(env[1], Model(env[0]).captures[capture_id]) or ""


def vocab(env) -> dict[str, vocabulary.Entry]:
    return {e.term: e for e in vocabulary.read(env[1]).entries}


def settled_files(root: Path) -> list[Path]:
    return sorted((root / tree_files.IMPORTS).glob("*proposals settled*.json"))


def test_the_choices_round_trip_through_app_state(env):
    conn = env[0]
    key = meeting_file.digest(PROPOSALS)
    assert meeting_file.load_choices(conn, key) == {}
    choices = choose(report_of(), A4={"accepted": False, "reason": "Done at the meeting"},
                     A2={"owner": "", "due": "2026-12-18", "people": ["P004"], "more_info": "Two lines\nof it", "task": "T000012"},
                     V1={"also_written": ["V110", "VLV-110"], "heard_as": []}, Q1={"person": "P005", "text": "Asked again?"})
    meeting_file.save_choices(conn, key, choices)
    assert meeting_file.load_choices(conn, key) == choices
    meeting_file.save_choices(conn, key, list(choices.values())[:2])  # a list does too, replacing what was kept
    assert list(meeting_file.load_choices(conn, key)) == ["A1", "A2"]
    db.set_state(conn, meeting_file.CHOICES_KEY + key, "not json")
    assert meeting_file.load_choices(conn, key) == {}
    db.set_state(conn, meeting_file.CHOICES_KEY + key, json.dumps([{"id": "A1", "accepted": "yes", "people": [3], "text": 7}]))
    assert meeting_file.load_choices(conn, key) == {"A1": Choice("A1")}  # values of the wrong kind read as unchanged


def test_settle_makes_each_kind_where_it_belongs(env):
    conn, root, _ = env
    m, record = kept_debrief(env)
    text, report = proposals(env, m)
    assert len(report.offered()) == 14
    page_before = notes_page.get(conn, m)
    choices = choose(report, A2={"owner": "P001", "people": ["P004", "P002"], "more_info": "Ask for the grade sheet too.",
                                 "task": "T000012"},
                     A3={"owner": "P005", "due": "2026-12-19"}, A4={"accepted": False, "reason": "Done at the meeting"},
                     D2={"accepted": False, "reason": "Not a decision"}, V1={"accepted": False})
    out = settle(env, m, text, report, choices)
    assert out.message == "Made 8 follow-ups, 1 decision and 1 agenda item, and added 1 spelling. Left out 3."
    assert out.problems == []
    done = out.undo
    assert isinstance(done, meeting_file.Settled) and len(done.follow_ups) == 8 and done.record == record
    model = Model(conn)
    title = model.task(m).title
    holder = transcripts.holders(model, m)[0]
    assert holder.item == "notes"
    made = {model.captures[c].title: (t, c) for t, c in done.follow_ups}
    # A1: Tom as its owner, its Due, under the meeting (a one-off meeting is its own home), its item capture on the meeting
    t1, c1 = made["Pull the pump's work order history"]
    task = model.task(t1)
    assert (task.assignees, task.due, model.parents_of(t1), task.created_by) == (["P003"], "2026-12-17", [m], c1)
    c = model.captures[c1]
    assert (c.task, c.created_task, c.from_notes, c.item, list(c.types)) == (m, t1, holder.id, "task", ["new_task"])
    assert content(env, c1).split("\n") == [
        "Pull the pump's work order history",
        f"From the meeting record of {title} ({m}), settled Tue 15 Dec: [T010] [T011] [N]"]
    # A2: Me as its owner, people and more info in its notes, under the task picked
    t2, c2 = made["Ask the vendor about the seal kit's elastomer grade"]
    assert (model.task(t2).assignees, model.task(t2).due, model.parents_of(t2)) == (["P001"], None, ["T000012"])
    assert content(env, c2).split("\n") == [
        "Ask the vendor about the seal kit's elastomer grade", "People: Mike Ortiz, Priya Shah", "Ask for the grade sheet too.",
        f"From the meeting record of {title} ({m}), settled Tue 15 Dec: [T015] [T017] [N]"]
    # A3: someone else, and its Due changed; A5: no one as owner; A9 (transcript only): its owner found in People
    t3, _ = made["Replace the strainer's torn basket gasket"]
    assert (model.task(t3).assignees, model.task(t3).due) == (["P005"], "2026-12-19")
    assert model.task(made["Replace the V-110 packing at the next outage"][0]).assignees == []
    assert model.task(made["Run the pipe rating calculation at the new temperature and share it"][0]).assignees == ["P002"]
    assert "Check stores for packing" not in made  # A4 rejected
    # every one in the meeting's Follow-ups, the one under another task too
    ids = Pages(model, WHEN.date(), lambda cid: content(env, cid)).follow_up_ids(model.task(m))
    assert {t for t, _ in done.follow_ups} <= set(ids) and t2 in ids
    # D1 in the register on the meeting, its source line under it; D2 rejected
    found = decisions.of_tasks(model, [m], lambda cid: content(env, cid))
    assert [d.words for d in found] == ["Replace the packing at the next outage"]
    assert found[0].capture == done.decisions[0]
    assert f"From the meeting record of {title} ({m}), settled Tue 15 Dec: [T028] [T030] [N]" in found[0].more
    assert done.pages[m] == (page_before, notes_page.get(conn, m)) and page_before != notes_page.get(conn, m)
    # Q1 on Mike's agenda, the meeting its subject and the question its note
    [item] = [a for a in model.agenda if a.id in done.agenda]
    assert (item.target, item.subject, item.note, item.closed) == ("P004", m, "Do you know the pipe's rating at the new temperature?", None)
    # V2: a tag not on the list, a row of the vocabulary file, first seen at the meeting; V1 rejected, so nothing heard
    rows = vocab(env)
    assert (rows["P-204A"].kind, rows["P-204A"].heard_as, rows["P-204A"].first_seen) == ("tag", ["pea 204 eh"], m)
    assert "V-110" not in rows
    # the record marked reviewed, in docs.db only
    assert model.documents[record].description == "Meeting record (AI, reviewed Tue 15 Dec)"
    assert meeting_record.records_of(model, m)[0].id == record


def test_the_settled_file_keeps_every_row_its_choice_and_what_it_made(env):
    conn, root, _ = env
    m, record = kept_debrief(env)
    text, report = proposals(env, m, edited((1, {"cites": ["T999"]})))  # A2 stopped, so not offered
    choices = choose(report, A3={"owner": "", "more_info": "Gasket in stores"}, A4={"accepted": False, "reason": "Done at the meeting"})
    key = meeting_file.digest(text)
    meeting_file.save_choices(conn, key, choices)
    out = settle(env, m, text, report, choices)
    [path] = settled_files(root)
    assert path.name == f"2026-12-15 0900 {m} proposals settled.json" and path.name == out.undo.file
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["format"], data["meeting"], data["digest"], data["settled"], data["record"], data["merges"]) == (
        "docrepo-meeting-settled-3", m, key, "2026-12-15 09:00:00", record, [])  # the third format since 5.314
    rows = {r["id"]: r for r in data["rows"]}
    assert [r["id"] for r in data["rows"]] == [*(f"A{n}" for n in range(1, 10)), "D1", "D2", "Q1", "V1", "V2"]
    assert rows["A2"] == {"id": "A2", "kind": "follow-up", "item": json.loads(text)["items"][1], "choice": "not offered"}
    assert rows["A4"]["choice"] == "rejected" and rows["A4"]["reason"] == "Done at the meeting" and rows["A4"]["made"] == {}
    assert rows["A3"]["choice"] == "accepted" and rows["A3"]["changes"] == {"owner": "", "more_info": "Gasket in stores"}
    t, c = out.undo.follow_ups[1]
    assert rows["A3"]["made"] == {"task": t, "capture": c, "under": m}
    assert rows["A1"]["item"]["text"] == "Pull the pump's work order history"  # as the file had it
    assert rows["Q1"]["made"] == {"agenda_item": out.undo.agenda[0], "person": "P004"}
    assert rows["D1"]["made"] == {"capture": out.undo.decisions[0]}
    assert meeting_file.is_settled(conn, root, key) and meeting_file.load_choices(conn, key) == {}
    with pytest.raises(edits.EditError, match="settled already"):
        settle(env, m, text.replace("\n", "\r\n"), report, choices, LATER)  # the same file, line endings aside
    assert len(settled_files(root)) == 1


def test_spellings_go_where_each_belongs_and_heard_as_never_becomes_an_alias(env):
    conn, root, _ = env
    m = debrief(env)
    more = [{"kind": "spelling", "id": "V3", "text": "Tyler is Ty N.", "source": "both", "cites": ["T008", "N"], "term": "Tyler Nguyen",
             "term_kind": "person", "also_written": ["Ty N.", "Tom", "tyler"], "heard_as": ["tie ler"]},
            {"kind": "spelling", "id": "V4", "text": "NPSH", "source": "both", "cites": ["T012", "N"], "term": "NPSH",
             "term_kind": "acronym", "also_written": ["N.P.S.H."], "heard_as": ["en pea ess aitch"]},
            {"kind": "spelling", "id": "V5", "text": "Dana", "source": "both", "cites": ["T012", "N"], "term": "Dana Reyes",
             "term_kind": "person", "also_written": ["Dana R."], "heard_as": []}]
    text, report = proposals(env, m, edited(add=more))
    tyler = Model(conn).people["P005"].aliases
    choices = {k: replace(c, accepted=False) for k, c in choose(report).items()}
    choices.update(V1=Choice("V1", True, also_written=["V110", "VLV-110", "110"]), V2=Choice("V2", True), V3=Choice("V3", True),
                   V4=Choice("V4", True), V5=Choice("V5", True))
    out = settle(env, m, text, report, choices)
    assert out.message == "Added 5 spellings. Left out 12." and out.problems == []
    model = Model(conn)
    # a person's other spelling as their alias; someone else's name and their own left out of their aliases
    assert model.people["P005"].aliases == [*tyler, "Ty N."]
    v110 = next(lb for lb in tagged.read_labels(conn) if lb.label == "V-110")
    assert (v110.aliases, v110.description) == (("V110", "VLV-110"), "Isolation valve")  # V110 its own already
    rows = vocab(env)
    # the alias the tag list refuses (only digits), and what was heard, in the vocabulary file under the tag's name
    assert (rows["V-110"].kind, rows["V-110"].also_written, rows["V-110"].heard_as, rows["V-110"].first_seen) == (
        "tag", ["110"], ["vee one ten"], m)
    assert (rows["Tyler Nguyen"].kind, rows["Tyler Nguyen"].also_written, rows["Tyler Nguyen"].heard_as) == (
        "person", ["Tom"], ["tie ler"])
    assert (rows["NPSH"].kind, rows["NPSH"].also_written, rows["NPSH"].heard_as, rows["NPSH"].first_seen) == (
        "acronym", ["N.P.S.H."], ["en pea ess aitch"], m)
    assert (rows["Dana Reyes"].kind, rows["Dana Reyes"].also_written) == ("person", ["Dana R."])  # not in People
    assert rows["P-204A"].heard_as == ["pea 204 eh"]
    heard = {"vee one ten", "tie ler", "en pea ess aitch", "pea 204 eh"}
    assert not heard & {a for p in model.people.values() for a in p.aliases}
    assert not heard & {a for lb in tagged.read_labels(conn) for a in lb.aliases}


def test_a_vocabulary_file_that_cant_be_read_is_a_problem_and_the_rest_is_still_made(env):
    conn, root, fs = env
    m = debrief(env)
    text, report = proposals(env, m)
    path = root / vocabulary.VOCABULARY_FILE
    fs.makedirs(path.parent)
    path.write_bytes(b"\xff\xfe not text")
    out = settle(env, m, text, report, choose(report))
    assert out.message == "Made 9 follow-ups, 2 decisions and 1 agenda item."  # no spelling placed
    assert out.problems == [f"{v}: {vocabulary.SHOWN} can't be read, so nothing was added to it." for v in ("V1", "V2")]
    assert path.read_bytes() == b"\xff\xfe not text"


def test_words_an_llm_wrote_are_made_inert_in_every_record_made(env):
    conn, root, _ = env
    m = debrief(env)
    text, report = proposals(env, m, edited(
        (0, {"text": "Ask @Tom about #T000012 **urgent, and **due, tomorrow"}),
        (9, {"text": "Use **decision, twice @Mike #T000005"}),
        (11, {"text": "Is #T000005 done (@Priya)?"}),
        add=[{"kind": "spelling", "id": "V3", "text": "x", "source": "both", "cites": ["T012", "N"], "term": "**NPSH",
              "term_kind": "acronym", "also_written": [], "heard_as": ["@en pea"]}]))
    tasks_before, captures_before = len(Model(conn).tasks), len(Model(conn).captures)
    out = settle(env, m, text, report, choose(report, A1={"more_info": "See @Mike\n#T000005 too", "people": ["P004"]}))
    model = Model(conn)
    done = out.undo
    t1, c1 = done.follow_ups[0]
    for words in (model.task(t1).title, model.captures[c1].title, content(env, c1),
                  content(env, done.decisions[0]).split(", ", 1)[1], next(a.note for a in model.agenda if a.id == done.agenda[0]),
                  *vocab(env)["\u2060**NPSH"].heard_as):
        assert not LIVE.search(words), words
        assert "\u2060" in words
    assert model.task(t1).title == "Ask \u2060@Tom about \u2060#T000012 \u2060**urgent, and \u2060**due, tomorrow"
    # nothing more was made of them: no task, person, agenda item, field or decision of their own
    assert len(model.tasks) == tasks_before + 9 and len(model.captures) == captures_before + 9 + 2
    assert model.task(t1).due == "2026-12-17" and not model.task(t1).urgent  # the file's Due, not "tomorrow"
    assert [a.id for a in model.agenda if a.subject == m or a.added_by == meeting_file.VIA] == done.agenda
    assert sum(1 for c in model.captures.values() if c.item == "decision") == 2


def test_settle_refuses_and_makes_nothing(env):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    data = db.db_path(root).read_bytes()

    def refused(choices: dict[str, Choice], why: str) -> None:
        with pytest.raises(edits.EditError) as e:
            settle(env, m, text, report, choices)
        assert str(e.value) == why
        assert db.db_path(root).read_bytes() == data and settled_files(root) == []

    undecided = {k: replace(c, accepted=c.accepted or None) for k, c in meeting_file.starting(report, meeting_pack.BOTH).items()}
    refused(undecided, "3 rows have no choice yet: A9, D2, Q1.")
    refused({k: c for k, c in choose(report).items() if k != "A4"}, "1 row has no choice yet: A4.")
    refused(choose(report, A1={"task": "T000005"}), "A1 can't go under T000005: it isn't an open task.")  # Closed
    refused(choose(report, Q1={"person": ""}), "Q1 needs someone in People to ask.")
    refused(choose(report, A2={"text": "  "}, A3={"owner": "P999", "due": "soon"}, D1={"text": ""}, V2={"heard_as": []}),
            "A2 needs its words. A3's owner P999 isn't in People. A3's Due soon isn't a date. D1 needs its words. "
            "V2 has nothing written or heard to add.")
    refused(choose(report, A4={"people": ["P404"]}, V1={"term": "", "term_kind": "gadget"}),
            "A4 names P404, who isn't in People. V1 needs its term. V1's kind isn't person, tag, term or acronym.")
    with pytest.raises(edits.EditError, match="aren't T000999's"):
        meeting_file.settle(conn, root, env[2], SETTINGS, "T000999", report, text, choose(report), WHEN)
    # a rejected row needs nothing of that, and makes nothing
    out = settle(env, m, text, report, {k: replace(c, accepted=False, reason="No") for k, c in choose(report, Q1={"person": ""}).items()})
    assert out.message == "Made nothing. Left out 14." and out.undo.follow_ups == []


def test_a_task_the_proposal_names_is_used_while_its_open_else_the_home_task(env):
    conn, root, fs = env
    m = debrief(env)
    text, report = proposals(env, m, edited((0, {"task": "T000012"}), (1, {"task": "T000019"}), (2, {"task": "T000018"})))
    assert [p.task for p in report.offered()[:3]] == ["T000012", "T000019", "T000018"]
    tasks.update_task(conn, SETTINGS, "T000019", at=AT, via="Test", state="Closed")  # closed after the check: A2 goes home
    out = settle(env, m, text, report, choose(report, A3={"task": ""}))  # A3: the home task picked
    model = Model(conn)
    assert [model.parents_of(t) for t, _ in out.undo.follow_ups[:4]] == [["T000012"], [m], [m], [m]]


def test_undo_takes_back_what_was_made_and_the_file_is_offered_again_with_its_choices(env):
    conn, root, fs = env
    m, record = kept_debrief(env)
    text, report = proposals(env, m)
    key = meeting_file.digest(text)
    page_before = notes_page.get(conn, m)
    choices = choose(report, A4={"accepted": False, "reason": "Done at the meeting"}, A2={"task": "T000012"})
    out = settle(env, m, text, report, choices)
    done = out.undo
    vocabulary_after = (root / vocabulary.VOCABULARY_FILE).read_bytes()
    back = meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
    assert back.message == ("Undid the settle: 8 follow-ups, 2 decisions and 1 agenda item taken back. The 2 spellings stay: "
                            "change them in People, the tag list or Config\\vocabulary.md.")
    assert back.problems == []
    model = Model(conn)
    for t, c in done.follow_ups:
        assert model.tasks[t].discarded and model.captures[c].discarded
        assert model.captures[c].discard_reason == "Settled from a meeting record, undone"
    assert all(model.captures[c].discarded for c in done.decisions) and decisions.of_tasks(model, [m]) == []
    assert notes_page.get(conn, m) == page_before
    [item] = [a for a in model.agenda if a.id in done.agenda]
    assert (item.how, item.closed_by) == ("Removed", meeting_file.VIA)
    assert model.documents[record].description == meeting_record.RECORD_DESCRIPTION
    [t2] = [t for t, _ in done.follow_ups if model.parents_of(t) == ["T000012"]]  # A2, listed only as made from the notes
    assert t2 not in Pages(model, LATER.date(), lambda cid: content(env, cid)).follow_up_ids(model.task(m))
    # the spellings stay; the file is offered again, with the choices it was settled with
    assert (root / vocabulary.VOCABULARY_FILE).read_bytes() == vocabulary_after
    assert not meeting_file.is_settled(conn, root, key)
    assert meeting_file.load_choices(conn, key) == choices
    again = settle(env, m, text, report, meeting_file.load_choices(conn, key), LATER)
    # the spellings' rows are in the vocabulary already, so this settle adds none, and says none
    assert again.message == "Made 8 follow-ups, 2 decisions and 1 agenda item. Left out 1." and again.undo.spellings == 0
    assert meeting_file.is_settled(conn, root, key)
    assert Model(conn).documents[record].description == "Meeting record (AI, reviewed Tue 15 Dec)"
    assert len(settled_files(root)) == 2


def test_undo_says_what_it_cant_take_back_and_takes_back_the_rest(env):
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    done = settle(env, m, text, report, choose(report)).undo
    notes_page.put(conn, m, notes_page.get(conn, m) + "\nAn edit of the owner's.", LATER, by_owner=True)
    t, _ = done.follow_ups[0]
    edits.discard_task(conn, root, fs, SETTINGS, t, "By hand", LATER)
    agenda.close_item(conn, done.agenda[0], how="Discussed", closed="2026-12-15 09:04:00", closed_by="P001")
    back = meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
    assert back.message.startswith("Undid the settle: 8 follow-ups and 2 decisions taken back. The 2 spellings stay")
    assert back.problems == [f"{m}'s notes page changed since, so its decision lines stay on it.",
                             f"{Model(conn).task(t).title} is already discarded.", f"Agenda item {done.agenda[0]} is already closed."]
    assert "An edit of the owner's." in notes_page.get(conn, m)
    assert all(Model(conn).tasks[x].discarded for x, _ in done.follow_ups)


def everything(env) -> tuple[str, str, meeting_record.ProposalsReport, dict[str, Choice], dict[str, Any]]:
    """A settle with every kind of row: owners and dues, a background, a merge, a follow-up of the owner's, a question to
    someone, decisions, spellings and a rejected row. The meeting, the file, its check, the choices and the rest."""
    m, _ = kept_debrief(env)
    text, report = proposals(env, m, edited((0, {"background": "The seal has leaked twice. [T010]"})))
    choices = choose(report, A2={"owner": "P004", "due": "2026-12-18", "people": ["P005"], "more_info": "Two lines\nof it"},
                     A3={"task": "T000012"}, A4={"accepted": False, "reason": "Done at the meeting"},
                     V1={"also_written": ["V110", "VLV-110"]})
    before = {x: choices[x] for x in ("A5", "A6")}
    rest = {"merges": [meeting_file.Merge("M1", ["A5", "A6"], before)],
            "added": [Choice("O1", True, text="Order spare seals", owner="P002", due="2026-12-21")]}
    return m, text, report, choices, rest


def reopened(env) -> sqlite3.Connection:
    """docs.db on a connection of its own, as DocRepo opens it at its next start."""
    return db.connect(env[2], env[1])


def test_undo_at_once_counts_nothing_settle_wrote_as_the_owners_work_and_works_after_a_restart(env):
    conn, root, fs = env
    m, text, report, choices, rest = everything(env)
    key, page_before = meeting_file.digest(text), notes_page.get(conn, m)
    done = settle(env, m, text, report, choices, **rest).undo
    assert len(done.follow_ups) == 8 and done.decisions and done.agenda and done.spellings and done.pages and done.file
    assert meeting_file.undo_blocked(conn, Model(conn), done) == []
    again = reopened(env)
    try:
        kept = meeting_file.load_settled(again, key)
        assert kept == done  # all of it, read back from docs.db alone
        later = datetime(2026, 12, 17, 8, 0)
        # DocRepo's own daily work, two days on: every page and the calendar written again
        edits.tidy_today(again, root, fs, later, Model(again))
        capacity.rebuild_all(again, later.date(), SETTINGS)
        edits.write_all_pages(again, root, fs, later, [])
        assert meeting_file.undo_blocked(again, Model(again), kept) == []
        back = meeting_file.undo_settle(again, root, fs, SETTINGS, kept, later)
        assert back.problems == []
        model = Model(again)
        assert all(model.tasks[t].discarded and model.captures[c].discarded for t, c in done.follow_ups)
        assert all(model.captures[c].discarded for c in done.decisions) and notes_page.get(again, m) == page_before
        assert meeting_file.load_choices(again, key) == choices and meeting_file.load_added(again, key) == rest["added"]
        assert meeting_file.load_merges(again, key) == rest["merges"]
        # undone, there's no Undo of it any more, and the one held from before takes nothing back
        assert meeting_file.load_settled(again, key) is None and db.get_state(again, meeting_file.UNDO_KEY + key) is None
        with pytest.raises(edits.EditError, match="undone already"):
            meeting_file.undo_settle(again, root, fs, SETTINGS, done, later)
        assert meeting_file.kept_settles(again, root, m) == [] and meeting_file.live_tasks(again, root, model, m) == []
    finally:
        again.close()


def _wait(conn, t: str) -> None:
    waits.start(conn, Model(conn), t, at="2026-12-15 09:04:00", line="Asked", on=["P003"], follow_up=None, via="test")


def _file(conn, t: str) -> None:
    d = conn.execute("SELECT id FROM documents LIMIT 1").fetchone()[0]
    conn.execute("INSERT INTO saved_copies (task, name, document) VALUES (?, 'curve.pdf', ?)", (t, d))


def _change(**changes: Any) -> Callable[[tuple, str], object]:
    return lambda env, t: tasks.update_task(env[0], SETTINGS, t, at=LATER, via="test", **changes)


WORK: dict[str, Callable[[Any, str], object]] = {
    "something was captured on it": lambda env, t: save_capture(*env, SETTINGS, CaptureDraft(
        content="Rang the vendor", task=t, types={"update"}), LATER),
    "its title changed": _change(title="Another title"),
    "its state changed": _change(state="In progress"),
    "its owner changed": _change(assignees=["P005"]),
    "its dates changed": _change(due="2027-01-08"),
    "its priority changed": lambda env, t: priorities.place(env[0], t, next(iter(priorities.ORDER)), at=LATER, via="test"),
    "its other fields changed": _change(description="What the vendor said"),
    "it was moved": lambda env, t: tasks.set_parents(env[0], t, ["T000001"], at=LATER, via="test"),
    "its notes changed": lambda env, t: notes_page.put(env[0], t, notes_page.get(env[0], t) + "\nA line of mine", LATER, True),
    "an email was opened from it": lambda env, t: conversations.record_t_mail(env[0], t, "ask", "2026-12-15 09:04", "", untagged=True),
    "a wait was logged on it": lambda env, t: _wait(env[0], t),
    "a file was saved to it": lambda env, t: _file(env[0], t),
    "a date was added to it": lambda env, t: env[0].execute(
        "INSERT INTO task_dates (task, start_day, description, pos) VALUES (?, '2027-01-04', 'Vendor visit', 1)", (t,)),
    "it has subtasks": lambda env, t: tasks.create_task(env[0], SETTINGS, title="A step of its own", at=LATER, created_by="P001",
                                                        parents=[t]),
    "its agenda has open items": lambda env, t: agenda.add_item(env[0], subject=None, target=t, note="Ask", added="2026-12-15 09:04:00",
                                                                added_by="P001"),
}


@pytest.mark.parametrize("why", list(WORK))
def test_undo_is_refused_naming_the_task_that_had_work_since_and_nothing_changes(env, why):
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    done = settle(env, m, text, report, choose(report)).undo
    t, _ = done.follow_ups[1]
    WORK[why](env, t)
    model = Model(conn)
    blocked = meeting_file.undo_blocked(conn, model, meeting_file.load_settled(conn, done.digest))
    assert len(blocked) == 1 and blocked[0].startswith(f"{model.task(t).title} ({t}): ") and why in blocked[0]
    before = _state(env)
    with pytest.raises(edits.EditError) as e:
        meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
    assert str(e.value) == f"Nothing was taken back, because of work done since. {blocked[0]}"
    assert _state(env) == before
    assert meeting_file.is_settled(conn, root, done.digest) and meeting_file.load_settled(conn, done.digest) == done


def test_a_refusal_names_five_tasks_and_counts_the_rest(env):
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    done = settle(env, m, text, report, choose(report)).undo
    for t, _ in done.follow_ups[:7]:
        tasks.update_task(conn, SETTINGS, t, at=LATER, via="test", state="In progress")
    with pytest.raises(edits.EditError) as e:
        meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
    assert str(e.value).count("its state changed") == 5 and str(e.value).endswith(" And 2 more tasks.")


def test_a_kept_settle_that_cant_be_read_or_is_another_settles_offers_no_undo(env):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    done = settle(env, m, text, report, choose(report)).undo
    key = meeting_file.UNDO_KEY + done.digest
    good = json.loads(db.get_state(conn, key))
    bad = ["not json", "[]", "{}", "[" * 100_000, json.dumps(good | {"format": "docrepo-settle-undo-9"}),
           json.dumps(good | {"at": "2026-12-14 09:00:00"}), json.dumps(good | {"left": {}}), json.dumps(good | {"follow_ups": [["T1"]]}),
           json.dumps(good | {"choices": [7]}), json.dumps(good | {"agenda": ["1"]}), json.dumps(good | {"pages": {m: [1, 2]}}),
           json.dumps({k: v for k, v in good.items() if k != "decisions"})]
    for raw in bad:
        db.set_state(conn, key, raw)
        assert meeting_file.load_settled(conn, done.digest, root) is None, raw[:60]
        assert meeting_file.kept_settles(conn, root, m) == []
    db.set_state(conn, key, json.dumps(good | {"parents": [], "blocks": {}}))  # a later release's keys are let be
    assert meeting_file.load_settled(conn, done.digest, root) == done
    conn.execute("DELETE FROM app_state WHERE key = ?", (key,))  # settled before release 5.313: none kept
    assert meeting_file.load_settled(conn, done.digest, root) is None
    assert len(meeting_file.live_tasks(conn, root, Model(conn), m)) == 9  # its tasks are still counted, from the settled file


@pytest.mark.parametrize(("stop", "one_at_a_time"), [
    (stop, slow) for stop in ("_decisions_at_once", "write_capture_md", "save_record", "write_touched_pages")
    for slow in (False, True) if not (slow and stop == "write_touched_pages")])  # each decision's own save writes pages
def test_a_settle_that_stops_partway_can_still_be_undone(env, monkeypatch, stop, one_at_a_time):
    """DocRepo stopped after the settle's transaction: before its decisions, after them, before its settled file, and after
    it. What was made by then is taken back from a new connection, and nothing is left behind."""
    conn, root, fs = env
    m, text, report, choices, rest = everything(env)
    page_before = notes_page.get(conn, m)

    class Stopped(BaseException):
        pass

    def stopped(*a: Any, **k: Any) -> Any:
        raise Stopped

    with monkeypatch.context() as mp:
        if one_at_a_time:
            mp.setattr(meeting_file, "_decisions_at_once", lambda *a, **k: None)
        if stop == "_decisions_at_once":
            mp.setattr(meeting_file, stop, stopped)
        elif stop == "write_capture_md":
            real = captures.write_capture_md

            def follow_ups_only(fs_, root_, model, cid, body, **kw):
                if model.captures[cid].created_task:
                    raise Stopped
                return real(fs_, root_, model, cid, body, **kw)
            mp.setattr(captures, stop, follow_ups_only)
        else:
            mp.setattr(tree_files if stop == "save_record" else edits, stop, stopped)
        with pytest.raises(Stopped):
            settle(env, m, text, report, choices, **rest)
    again = reopened(env)
    try:
        kept = meeting_file.load_settled(again, meeting_file.digest(text), root)
        assert kept is not None and len(kept.follow_ups) == 8
        assert len(kept.decisions) == (0 if stop == "_decisions_at_once" else 2)
        assert bool(kept.file) == (stop == "write_touched_pages")
        assert meeting_file.undo_blocked(again, Model(again), kept) == []
        back = meeting_file.undo_settle(again, root, fs, SETTINGS, kept, LATER)
        assert back.problems == []
        model = Model(again)
        assert [t for t in model.tasks.values() if t.created == "2026-12-15 09:00:00" and not t.discarded] == []
        assert [c for c in model.live_captures() if c.saved == "2026-12-15 09:00:00" and c.source == "typed"] == []
        assert decisions.of_tasks(model, [m]) == [] and notes_page.get(again, m) == page_before
        assert not meeting_file.is_settled(again, root, kept.digest)
    finally:
        again.close()


def test_an_undo_that_stops_partway_took_nothing_back_and_can_be_pressed_again(env, monkeypatch):
    conn, root, fs = env
    m, text, report, choices, rest = everything(env)
    done = settle(env, m, text, report, choices, **rest).undo
    before = _state(env)
    with monkeypatch.context() as mp:
        mp.setattr(agenda, "close_item", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Made up.")))
        with pytest.raises(RuntimeError):
            meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
    assert _state(env) == before
    assert meeting_file.undo_settle(conn, root, fs, SETTINGS, meeting_file.load_settled(conn, done.digest), LATER).problems == []


def test_a_due_not_written_as_yyyy_mm_dd_is_refused_before_anything_is_made(env):
    _, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    data = db.db_path(root).read_bytes()
    with pytest.raises(edits.EditError) as e:  # date.fromisoformat would take it; the task's Due doesn't
        settle(env, m, text, report, choose(report, A3={"due": "20261218"}))
    assert str(e.value) == "A3's Due 20261218 isn't a date."
    assert db.db_path(root).read_bytes() == data


def test_a_failure_inside_docs_dbs_change_leaves_no_file_behind(env, monkeypatch):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    data = db.db_path(root).read_bytes()
    folders = sorted(root.rglob("capture.md"))
    words = root / vocabulary.VOCABULARY_FILE
    words_before = words.read_bytes() if words.exists() else None

    def broken(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("Made up.")

    monkeypatch.setattr(agenda, "add_item", broken)  # Q1, after the follow-ups, in docs.db's change
    with pytest.raises(RuntimeError):
        settle(env, m, text, report, choose(report))
    assert db.db_path(root).read_bytes() == data
    assert sorted(root.rglob("capture.md")) == folders  # no capture.md for a follow-up rolled back
    assert (words.read_bytes() if words.exists() else None) == words_before
    assert settled_files(root) == [] and not meeting_file.is_settled(conn, root, meeting_file.digest(text))


def test_a_settled_file_that_cant_be_kept_is_a_problem_and_the_settle_still_isnt_offered_again(env, monkeypatch):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)

    def refused(*args: Any, **kwargs: Any) -> Path:
        raise PermissionError("Made up.")

    monkeypatch.setattr(tree_files, "save_record", refused)
    out = settle(env, m, text, report, choose(report))
    assert out.message.startswith("Made 9 follow-ups, 2 decisions and 1 agenda item")
    assert out.problems == ["The settled file couldn't be kept in Imports (PermissionError); the proposals are settled all "
                            "the same, and aren't offered again."]
    assert settled_files(root) == [] and meeting_file.is_settled(conn, root, meeting_file.digest(text))
    monkeypatch.undo()
    with pytest.raises(edits.EditError, match="settled already"):
        settle(env, m, text, report, choose(report))


def transcript_only(env) -> str:
    """A meeting with no notes, its transcript added later (Add transcript…), so on a capture of its own."""
    conn, root, fs = env
    m = tasks.create_task(conn, SETTINGS, title="2026-12-10 Pump trip debrief", at=AT, created_by="P001", meeting=True)
    transcripts.add_later(conn, root, fs, SETTINGS, m, VTT, AT)
    return m


def test_a_meeting_with_only_a_transcript_settles_and_lists_its_follow_ups(env):
    conn, root, _ = env
    m = transcript_only(env)
    text, report = proposals(env, m, PROPOSALS.replace(', "N"]', "]"))
    assert len(report.offered()) == 14
    assert {c.accepted for c in meeting_file.starting(report, meeting_pack.TRANSCRIPT_ONLY).values()} == {False}
    out = settle(env, m, text, report, choose(report, meeting_pack.TRANSCRIPT_ONLY, A1={"task": "T000012"}))
    assert out.message == "Made 9 follow-ups, 2 decisions and 1 agenda item, and added 2 spellings."
    model = Model(conn)
    [holder] = transcripts.holders(model, m)
    assert holder.item is None and any(transcripts.is_transcript(model, d) for d in holder.document_ids)
    t1, c1 = out.undo.follow_ups[0]
    assert model.captures[c1].from_notes == holder.id and model.parents_of(t1) == ["T000012"]
    assert t1 in Pages(model, WHEN.date(), lambda cid: content(env, cid)).follow_up_ids(model.task(m))
    data = json.loads(settled_files(root)[0].read_text(encoding="utf-8"))
    assert data["record"] is None and out.undo.record is None  # no record kept: nothing is marked


def test_the_follow_ups_section_counts_a_task_made_from_any_of_the_meetings_holders(env):
    """``Pages.follow_up_ids`` (decision 1253): a task made from the capture holding a meeting's transcript is listed, as
    one made from its notes always was."""
    conn, _, _ = env
    m = transcript_only(env)
    holder = transcripts.holders(Model(conn), m)[0]
    cid = db.next_id(conn, "C")
    t = tasks.create_task(conn, SETTINGS, title="Made from the transcript", at=WHEN, created_by=cid, parents=["T000012"])
    captures.add_capture(conn, capture_id=cid, saved="2026-12-15 09:00:00", source="typed", types=["new_task"], title="x", task=m,
                         created_task=t, from_notes=holder.id, item="task")
    model = Model(conn)
    assert holder.item is None
    assert Pages(model, date(2026, 12, 15), lambda cid: "").follow_up_ids(model.task(m)) == [t]


# ======== release 5.289: backgrounds, one task from several, the From the meeting block ========
def page_of(env, task_id: str) -> list[str]:
    return notes_page.get(env[0], task_id).split("\n")


def test_each_follow_ups_page_opens_with_its_from_the_meeting_block_and_its_history_names_its_item(env):
    """Decisions 1394, 1398 and the plan's calls H2, H3 and H13: the page is the block alone, written once at Settle;
    the item capture's block isn't on it, but counts as on it; the History's created line names the item."""
    conn = env[0]
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    out = settle(env, m, text, report, choose(report, A2={"background": "Asked of the vendor [T015]."}))
    model = Model(conn)
    title = model.task(m).title
    made = {model.captures[c].title: (t, c) for t, c in out.undo.follow_ups}
    t1, c1 = made["Pull the pump's work order history"]
    assert page_of(env, t1) == [
        f"[From the meeting · {title} · settled Tue 15 Dec](from:{m}/{c1})",
        "Asked: Pull the pump's work order history.",
        "Why: The pump has tripped twice since its seal was changed, and its history may show why.",
        "Said in: T010 T011 Notes"]
    # the owner's background over the proposal's (decision 1382); a follow-up with none has no Why line
    t2, c2 = made["Ask the vendor about the seal kit's elastomer grade"]
    assert page_of(env, t2)[1:] == ["Asked: Ask the vendor about the seal kit's elastomer grade.", "Why: Asked of the vendor.",
                                    "Said in: T015 T017 Notes"]
    t3, _ = made["Replace the strainer's torn basket gasket"]
    assert [x.split(":")[0] for x in page_of(env, t3)[1:]] == ["Asked", "Said in"]
    # its item capture: its block not on the page, yet on it for the captures' list (no "Add it again")
    page = notes_page.get(conn, t1)
    assert notes_page.capture_ids(page) == [] and c1 in notes_page.on_page(model, t1, page)
    assert "From the meeting" not in notes_page.words(page) and "tripped twice" in notes_page.words(page)
    # the History: "Created under …, from C…." with the capture's ID its link, and no note mark
    history = Pages(model, WHEN.date(), lambda cid: content(env, cid)).story_body(t1, "log", PageState())
    assert f', from <a href="capture:{c1}" title="Open the capture, {c1}">{c1}</a>.' in history
    assert ">note<" not in history


def test_several_follow_ups_are_made_one_task_with_their_words_as_its_checklist(env):
    """Decisions 1386 to 1395 and 1399: the first row's words, owner, due and Under; every row's people; the backgrounds
    joined; one item capture with the rows' words after its own; one block with every turn; Undo puts the merge back."""
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    key = meeting_file.digest(text)
    choices = choose(report, A4={"owner": "P005", "due": "2026-12-18", "people": ["P005"]}, A5={"people": ["P004"]})
    merge = make_one(["A4", "A5", "A8"], choices, report)
    meeting_file.save_merges(conn, key, [merge])
    out = settle(env, m, text, report, choices, merges=meeting_file.load_merges(conn, key))
    assert out.message == "Made 7 follow-ups, 2 decisions and 1 agenda item, and added 2 spellings."  # a merge is one (1391)
    model = Model(conn)
    title = model.task(m).title
    [(t, c)] = [(t, c) for t, c in out.undo.follow_ups if model.captures[c].title == "Check stores for packing"]
    task = model.task(t)
    assert (task.assignees, task.due, model.parents_of(t), task.created_by) == (["P005"], "2026-12-18", [m], c)
    said = "[T005] [T007] [T021] [T022] [T023] [T025] [T028] [T030] [N]"
    assert content(env, c).split("\n") == [
        "Check stores for packing", "- Check stores for packing", "- Replace the V-110 packing at the next outage",
        "- Clear the seal's partly blocked flush line", "People: Tyler Nguyen, Mike Ortiz",
        f"From the meeting record of {title} ({m}), settled Tue 15 Dec: {said}"]
    assert page_of(env, t) == [
        f"[From the meeting · {title} · settled Tue 15 Dec · 3 follow-ups in one](from:{m}/{c})",
        "Asked: Check stores for packing, in the three steps below.",
        "Why: V-110's gland packing is original and worn, so it needs a new set before the outage. Agreed at the meeting: "
        "replaced at the next outage, late January if the schedule holds. The flush line was partly blocked and the seal was "
        "weeping at the gland.",
        "Said in: T005 T007 T021 T022 T023 T025 T028 T030 Notes",
        "- [ ] Check stores for packing", "- [ ] Replace the V-110 packing at the next outage",
        "- [ ] Clear the seal's partly blocked flush line"]
    assert [x for x in model.captures.values() if x.title == "Replace the V-110 packing at the next outage" and x.item == "task"] == []
    ids = Pages(model, WHEN.date(), lambda cid: content(env, cid)).follow_up_ids(model.task(m))
    assert ids.count(t) == 1 and len(ids) == 7  # listed once (1400)
    # the settled file records the merge: its rows, each with its choice before, and what it made (1392)
    data = json.loads(settled_files(root)[0].read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in data["rows"]}
    assert rows["A4"]["choice"] == "merged" and rows["A4"]["into"] == "M1" and "made" not in rows["A4"]
    assert rows["A4"]["before"] == {"choice": "accepted", "reason": "",
                                    "changes": {"owner": "P005", "due": "2026-12-18", "people": ["P005"]}}
    assert rows["A5"]["before"]["changes"] == {"people": ["P004"]} and rows["A8"]["before"]["changes"] == {}
    assert data["merges"] == [{"id": "M1", "rows": ["A4", "A5", "A8"], "choice": "accepted", "reason": "", "changes": {},
                               "made": {"task": t, "capture": c, "under": m}}]
    assert meeting_file.load_merges(conn, key) == []  # taken out of app_state with the choices
    # Undo: the task gone, and the file offered again with its choices and its merge
    meeting_file.undo_settle(conn, root, fs, SETTINGS, out.undo, LATER)
    assert Model(conn).tasks[t].discarded
    assert meeting_file.load_merges(conn, key) == [merge] and meeting_file.load_choices(conn, key) == choices


def test_a_merges_own_edits_win_and_a_rejected_merge_makes_nothing(env):
    """Decisions 1387 and 1389, and the plan's call H16: rows in a merge need no choice of their own."""
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    choices = choose(report)
    merge = make_one(["A1", "A2"], choices, report)
    for x in ("A1", "A2"):
        del choices[x]
    merge.choice = replace(merge.choice, text="Pull the history and ask the vendor", owner="", due="", task="T000012",
                           people=["P002"], background="Both came up at the trip [T010].", more_info="One task")
    out = settle(env, m, text, report, choices, merges=[merge])
    model = Model(conn)
    [(t, c)] = [(t, c) for t, c in out.undo.follow_ups if model.task(t).title.startswith("Pull the history")]
    assert (model.task(t).assignees, model.task(t).due, model.parents_of(t)) == ([], None, ["T000012"])
    assert content(env, c).split("\n")[3:5] == ["People: Priya Shah", "One task"]
    assert page_of(env, t)[2:4] == ["Why: Both came up at the trip.", "Said in: T010 T011 T015 T017 Notes"]
    # rejected: nothing made of its rows, its reason kept
    m2, _ = kept_debrief(env)
    text2, report2 = proposals(env, m2)
    rejected = make_one(["A1", "A2"], choose(report2), report2)
    rejected.choice = replace(rejected.choice, accepted=False, reason="Done already")
    out = settle(env, m2, text2, report2, choose(report2), merges=[rejected])
    assert out.message == "Made 7 follow-ups, 2 decisions and 1 agenda item. Left out 1."
    data = json.loads(settled_files(root)[-1].read_text(encoding="utf-8"))
    assert data["merges"] == [{"id": "M1", "rows": ["A1", "A2"], "choice": "rejected", "reason": "Done already", "changes": {},
                               "made": {}}]  # nothing made, said so (a separate review of 5.289)


def test_a_merge_whose_first_row_cant_go_under_its_task_is_refused_as_that_row_alone_is(env):
    """A separate review of 5.289: a merge takes its Under from its first row, so an Under that's no longer an open task
    refuses it in that row's own words, as it refuses the row alone, rather than going under the home task unsaid. The
    merge's own Under stands for its first row's."""
    conn = env[0]
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    choices = choose(report, A4={"task": "T000012"})
    tasks.update_task(conn, SETTINGS, "T000012", at=WHEN, via="T000012", state="Closed")
    said = "A4 can't go under T000012: it isn't an open task."
    with pytest.raises(edits.EditError, match=said):
        settle(env, m, text, report, choices)
    merge = make_one(["A4", "A5"], choices, report)
    with pytest.raises(edits.EditError, match=said):
        settle(env, m, text, report, choices, merges=[merge])
    assert not meeting_file.is_settled(conn, env[1], meeting_file.digest(text))
    merge.choice = replace(merge.choice, task="")  # the merge's own: the meeting's home task
    out = settle(env, m, text, report, choices, merges=[merge])
    model = Model(conn)
    [t] = [t for t, c in out.undo.follow_ups if model.task(t).title == "Check stores for packing"]
    assert model.parents_of(t) == [save.follow_up_home(model, m)]


def test_an_item_capture_brought_back_isnt_put_under_its_from_the_meeting_block(env):
    """A separate review of 5.289: the item capture's block goes back on no page that holds its From the meeting block
    (``notes_page.add_capture`` reads ``lead_captures``, as Add it again does)."""
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    out = settle(env, m, text, report, choose(report))
    t, c = out.undo.follow_ups[0]
    page = notes_page.get(conn, t)
    problems: list[str] = []
    assert edits.add_to_pages(conn, root, LATER, [(c, None)], problems) == [] and problems == []
    assert notes_page.get(conn, t) == page


@pytest.mark.parametrize("merge, said", [
    (meeting_file.Merge("M1", ["A1"]), "M1 takes in fewer than two follow-ups."),
    (meeting_file.Merge("M1", ["A1", "D1"]), "M1 takes in D1, which isn't a follow-up offered."),
    (meeting_file.Merge("M1", ["A1", "A2"], {"A2": Choice("A2", False, "No")}), "M1 takes in A2, which was rejected."),
    (meeting_file.Merge("X1", ["A1", "A2"]), "X1 isn't a merge's own ID."),
    (meeting_file.Merge("M1", ["A1", "A2"], choice=Choice("M1")), "1 row has no choice yet: M1."),
])
def test_a_merge_that_cant_be_one_task_is_refused_and_nothing_is_made(env, merge, said):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    before = len(Model(conn).tasks)
    with pytest.raises(edits.EditError) as e:
        settle(env, m, text, report, choose(report), merges=[merge])
    assert said in str(e.value)
    assert len(Model(conn).tasks) == before and not meeting_file.is_settled(conn, root, meeting_file.digest(text))
    with pytest.raises(edits.EditError, match="A2 is in M1 and M2"):
        settle(env, m, text, report, choose(report), merges=[meeting_file.Merge("M1", ["A1", "A2"]),
                                                             meeting_file.Merge("M2", ["A2", "A3"])])


def test_merges_round_trip_through_app_state_and_a_malformed_one_is_dropped(env):
    conn = env[0]
    report = report_of()
    merge = make_one(["A3", "A1"], meeting_file.starting(report, meeting_pack.BOTH), report)
    meeting_file.save_merges(conn, "abc", [merge])
    assert meeting_file.load_merges(conn, "abc") == [merge] and merge.rows == ["A3", "A1"]
    # a merge with a choice that can't be read is dropped, so its rows stand alone (a separate review of 5.289: read as
    # none it would be accepted, and make a task the owner may have rejected)
    db.set_state(conn, meeting_file.MERGES_KEY + "abc", json.dumps([
        {"id": "M1", "rows": ["A1"]}, {"id": "Q", "rows": ["A1", "A2"]}, {"id": "M2", "rows": ["A1", "A2"], "choice": 3},
        {"id": "M4", "rows": ["A3", "A5"]}, {"id": "M5", "rows": ["A3", "A5"], "choice": {"accepted": False}}, 7,
        {"id": "M3", "rows": ["A1", "A2"], "choice": {"id": "M3", "accepted": False, "reason": "Not ours"}}]))
    assert meeting_file.load_merges(conn, "abc") == [meeting_file.Merge("M3", ["A1", "A2"], {}, Choice("M3", False, "Not ours"))]
    db.set_state(conn, meeting_file.MERGES_KEY + "abc", "not json")
    assert meeting_file.load_merges(conn, "abc") == []


def test_a_meeting_settled_in_the_first_format_stays_settled(env):
    """``docrepo-meeting-settled-1`` (release 5.284) is read as the second is (call H7)."""
    conn, root, fs = env
    for name, fmt in (("a", meeting_file.FORMAT_1), ("b", meeting_file.FORMAT), ("c", "docrepo-meeting-settled-9")):
        fs.makedirs(root / tree_files.IMPORTS)
        fs.write_text(root / tree_files.IMPORTS / f"2026-12-15 0900 T000123 proposals settled {name}.json",
                      json.dumps({"format": fmt, "digest": name}))
    assert [meeting_file.is_settled(conn, root, x) for x in "abc"] == [True, True, False]


def test_a_follow_up_settled_from_a_transcript_alone_is_credited_to_its_meeting(env):
    """Stage G's item left for H (call H14): ``meeting_rows.meeting_of`` credits a capture holding only the transcript,
    so the follow-up is in the meeting's Meeting.md list and in its task's Meetings section."""
    conn, _, _ = env
    m = transcript_only(env)
    text, report = proposals(env, m, PROPOSALS.replace(', "N"]', "]"))
    out = settle(env, m, text, report, choose(report, meeting_pack.TRANSCRIPT_ONLY, A1={"task": "T000012"}))
    model = Model(conn)
    [holder] = transcripts.holders(model, m)
    t1, c1 = out.undo.follow_ups[0]
    assert meeting_rows.meeting_of(model, holder.id) == m
    assert c1 in [x.id for x in meeting_page.made_by(model, m).follow_ups]
    [row] = [r for r in meeting_rows.rows(model, "T000012") if r.meeting == m]
    assert [(x.task, x.kind) for x in row.touches] == [(t1, "made")]
    # a capture that doesn't hold what was said isn't credited
    assert not transcripts.holds(model, replace(holder, discarded=True))
    assert not transcripts.holds(model, replace(holder, page_made=True))
    assert not transcripts.holds(model, replace(holder, documents=[], summary=""))


# ======== release 5.290: an edited background's citations checked at Settle ========
def test_an_edited_background_citing_a_turn_the_meeting_hasnt_got_is_refused_naming_the_row(env):
    """The check reads only the agent's background; the window's Settle passes the turns the meeting has (``known``), so
    one the owner typed is checked too, and the whole settle is refused, nothing written."""
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    known = {t.id.upper() for t in context(env, m).numbered} | {"N"}
    data = db.db_path(root).read_bytes()
    choices = choose(report, A2={"background": "Asked of the vendor [T015] [T999]."}, A3={"background": "From [N]."})
    with pytest.raises(edits.EditError) as e:
        meeting_file.settle(conn, root, fs, SETTINGS, m, report, text, choices, WHEN, [], known)
    assert str(e.value) == "A2's background cites T999, which the meeting hasn't got."
    assert db.db_path(root).read_bytes() == data and settled_files(root) == []
    # without ``known`` (part 1's callers) nothing changes: the same choices settle, T999 and all
    out = meeting_file.settle(conn, root, fs, SETTINGS, m, report, text, choices, WHEN, [])
    assert not out.problems and len(settled_files(root)) == 1
    a2 = next(t for t in Model(conn).tasks.values() if t.title.startswith("Ask the vendor") and not t.discarded)
    assert "Said in: T015 T017 T999 Notes" in notes_page.get(conn, a2.id)
    meeting_file.undo_settle(conn, root, fs, SETTINGS, out.undo, LATER)
    # a rejected row's background isn't made, so isn't checked
    choices["A2"] = replace(choices["A2"], accepted=False, reason="Asked already")
    out = meeting_file.settle(conn, root, fs, SETTINGS, m, report, text, choices, WHEN, [], known)
    assert not out.problems


# ======== release 5.299: a follow-up the owner adds at Settle (PO7, decision 1480) ========
def test_the_owners_own_follow_up_is_made_kept_in_the_settled_file_and_comes_back_after_undo(env):
    """PO7: a row the owner types in Settle (its words, owner, due and Under) is made as any accepted follow-up is, after
    the file's rows; its From the meeting block cites no turn; the settled file keeps it as the owner's, with no
    citations; Undo takes it back and offers it again, typed as it was."""
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    key = meeting_file.digest(text)
    o1 = Choice("O1", accepted=True, text="Order a spare seal kit", owner="P004", due="2026-12-22", task="T000012")
    o2 = Choice("O2", accepted=False, reason="Not this time", text="Walk the line with the vendor")
    assert meeting_file.next_added_id([]) == "O1" and meeting_file.next_added_id([o1, o2]) == "O3"
    meeting_file.save_added(conn, key, [o1, o2])
    assert meeting_file.load_added(conn, key) == [o1, o2]
    out = settle(env, m, text, report, choose(report), added=[o1, o2])
    assert out.message.startswith("Made 10 follow-ups") and "Left out 1." in out.message
    assert meeting_file.load_added(conn, key) == []  # settled: no longer kept as typed
    model = Model(conn)
    t, c = out.undo.follow_ups[-1]
    assert model.task(t).title == "Order a spare seal kit" and model.parents_of(t) == ["T000012"]
    assert model.task(t).due == "2026-12-22" and model.task(t).leads + model.task(t).assignees == ["P004"]
    page = page_of(env, t)
    assert page[1] == "Asked: Order a spare seal kit." and not any(x.startswith("Said in") for x in page)
    [path] = settled_files(root)
    rows = {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))["rows"]}
    assert rows["O1"] == {"id": "O1", "kind": "follow-up", "added": "owner",
                          "item": {"text": "Order a spare seal kit", "owner": "P004", "due": "2026-12-22", "task": "T000012"},
                          "choice": "accepted", "reason": "", "changes": {}, "made": {"task": t, "capture": c, "under": "T000012"}}
    assert rows["O2"]["choice"] == "rejected" and rows["O2"]["made"] == {} and rows["O2"]["item"]["owner"] is None
    assert "cites" not in rows["O1"]["item"]
    meeting_file.undo_settle(conn, root, fs, SETTINGS, out.undo, LATER)
    assert Model(conn).tasks[t].discarded
    assert meeting_file.load_added(conn, key) == [o1, o2]


def test_an_added_row_with_a_files_id_or_no_choice_is_refused_and_nothing_is_made(env):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    with pytest.raises(edits.EditError, match="A1 isn't an added row's own ID"):
        settle(env, m, text, report, choose(report), added=[Choice("A1", accepted=True, text="x")])
    with pytest.raises(edits.EditError, match="no choice yet: O1"):
        settle(env, m, text, report, choose(report), added=[Choice("O1", text="Order a spare seal kit")])
    with pytest.raises(edits.EditError, match="O1"):  # accepted with no words: refused as any follow-up's would be
        settle(env, m, text, report, choose(report), added=[Choice("O1", accepted=True, text="")])
    assert settled_files(root) == []


# ---- release 5.308 (settling a meeting, the design workspace's docs/mods/speed-plan.md): the same, sooner ----
def _twin(env, tmp_path: Path):
    """A copy of the data root as it is now, docs.db through sqlite's backup, with a connection of its own."""
    import shutil
    import sqlite3

    from docrepo.safe_fs import SafeFS

    conn, root, _ = env
    other = tmp_path / "twin" / "DocRepoData"
    shutil.copytree(root, other, ignore=shutil.ignore_patterns("docs.db", "docs.db-*"))
    path = next(root.rglob("docs.db"))
    copy = sqlite3.connect(other / path.relative_to(root))
    conn.commit()
    conn.backup(copy)
    copy.close()
    fs = SafeFS([other])
    return db.connect(fs, other), other, fs


def _state(env) -> tuple[dict[str, list], dict[str, bytes]]:
    """Every table's rows (the glossary's version token aside: a new uuid at each change) and every file's bytes."""
    conn, root, _ = env
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    virtual = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE 'CREATE VIRTUAL%'")]
    rows = {}
    for n in names:
        if n.startswith("sqlite_") or any(n.startswith(v + "_") for v in virtual):
            continue
        got = [tuple(r) for r in conn.execute(f'SELECT * FROM "{n}"')]  # noqa: S608 - the database's own table names
        rows[n] = sorted((r for r in got if not (n == "app_state" and r[0] == tagged.VERSION_KEY)), key=repr)
    files = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file() and not p.name.startswith("docs.db")}
    return rows, files


def test_decisions_made_at_once_are_what_one_save_each_made(env, tmp_path, monkeypatch):
    """F5 (b): Settle's decisions in one pass store and write exactly what a whole Save each did; and F7: the tags'
    new aliases matched again once, as each edit_label's own match left them."""
    m, _ = kept_debrief(env)
    tagged.add_label(env[0], "P-204A", AT, "Feed pump")
    data = json.loads(PROPOSALS.replace(MEETING, m))
    d = next(x for x in data["items"] if x["kind"] == "decision")
    data["items"] += [dict(d, id="D3", text="Keep the spare seal kit in stores"), dict(d, id="D4", text="Trend the vibration weekly")]
    text, report = proposals(env, m, json.dumps(data, indent=2))
    choices = choose(report, V1={"also_written": ["V110", "VLV-110"]}, V2={"also_written": ["P204A-1"]})
    twin = _twin(env, tmp_path)
    try:
        matched = []
        real = tagged.rematch
        monkeypatch.setattr(tagged, "rematch", lambda conn: matched.append(1) or real(conn))
        fast = settle(env, m, text, report, choices)
        assert len(matched) == 1 and len(fast.undo.decisions) == 4
        monkeypatch.setattr(meeting_file, "_decisions_at_once", lambda *a, **k: None)  # one Save each, as before
        monkeypatch.setattr(tagged, "edit_label_unmatched", tagged.edit_label)  # each alias matched on its own
        slow = settle(twin, m, text, report, choices)
        assert (fast.message, fast.problems, fast.undo.decisions) == (slow.message, slow.problems, slow.undo.decisions)
        a, b = _state(env), _state(twin)
        assert [n for n in a[0] if a[0][n] != b[0].get(n)] == []
        assert sorted(a[1]) == sorted(b[1]) and [p for p in a[1] if a[1][p] != b[1][p]] == []
        labels = {lb.label: lb.aliases for lb in tagged.read_labels(env[0])}
        assert labels["V-110"] == ("V110", "VLV-110") and labels["P-204A"] == ("P204A-1",)
    finally:
        twin[0].close()


def _discard_one_at_a_time(conn, data_root, settings, settled, at, problems):
    """Undo's discards as they were before release 5.308: a whole discard each."""
    from docrepo.safe_fs import SafeFS

    fs = SafeFS([data_root])
    decisions = follow_ups = 0
    for cid in settled.decisions:
        try:
            edits.discard_capture(conn, data_root, fs, cid, meeting_file.UNDONE_REASON, at, all_pages=False)
            decisions += 1
        except edits.EditError as e:
            problems.append(str(e))
    for task_id, cid in reversed(settled.follow_ups):
        try:
            edits.discard_task(conn, data_root, fs, settings, task_id, meeting_file.UNDONE_REASON, at, all_pages=False)
            follow_ups += 1
        except (edits.EditError, tasks.TaskError) as e:
            problems.append(str(e))
        if tasks.get_task(conn, task_id).discarded:
            try:
                edits.discard_capture(conn, data_root, fs, cid, meeting_file.UNDONE_REASON, at, all_pages=False)
            except edits.EditError as e:
                problems.append(str(e))
    return decisions, follow_ups, 0


def test_undo_over_one_read_takes_back_what_a_discard_each_did(env, tmp_path, monkeypatch):
    """F4 and F6: Undo's discards in one pass, and only the pages it can reach written, store and write exactly what a
    whole discard each and every page written did; a capture discarded since is said as before."""
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    out = settle(env, m, text, report, choose(report))
    conn, root, fs = env
    edits.write_all_pages(conn, root, fs, WHEN, [])  # every page as docs.db has it, so only what the undo changes differs
    twin = _twin(env, tmp_path)
    try:
        done = out.undo
        edits.discard_capture(conn, root, fs, done.decisions[0], "gone", LATER, all_pages=False)  # discarded since
        edits.discard_capture(twin[0], twin[1], twin[2], done.decisions[0], "gone", LATER, all_pages=False)
        fast = meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
        monkeypatch.setattr(meeting_file, "_discard_made", _discard_one_at_a_time)
        real = edits.write_touched_pages
        monkeypatch.setattr(edits, "write_touched_pages", lambda c, r, f, at, problems, ids, before: (
            edits.write_all_pages(c, r, f, at, problems), real(c, r, f, at, problems, [], before))[1])
        slow = meeting_file.undo_settle(twin[0], twin[1], twin[2], SETTINGS, done, LATER)
        assert (fast.message, fast.problems) == (slow.message, slow.problems)
        assert any("already discarded" in p for p in fast.problems)
        a, b = _state(env), _state(twin)
        assert [n for n in a[0] if a[0][n] != b[0].get(n)] == []
        # every file the same, but the record's card: written again now, as Settle writes it, with its description back
        # (every page written leaves a card that's there already as it was, so it still said "reviewed")
        card = str(Path("Documents") / done.record / "card.md")
        assert sorted(a[1]) == sorted(b[1]) and [p for p in a[1] if a[1][p] != b[1][p]] == [card]
        assert b"AI, reviewed" in b[1][card] and b"AI, reviewed" not in a[1][card]
        assert b"AI, unreviewed" in a[1][card]
    finally:
        twin[0].close()


# ---- parents, notes and the third format (release 5.314, decisions 1519 and 1520) ----
def parented(env) -> tuple[str, str, meeting_record.ProposalsReport, dict[str, Choice], dict[str, Any]]:
    """A settle with a chain of two parents under an open task, one shared by two rows, one nothing uses, a row at the top
    level, and a merge taking in a follow-up of the owner's own, its notes edited."""
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    choices = choose(report, A1={"task": "N1"}, A2={"task": "N1"}, A3={"task": TOP}, A9={"accepted": False})
    added = [Choice("O1", True, text="Order **spare seals", owner="P002")]
    notes = "- Order the seals\n  - two of each, @today\n- [ ] ask *Tom*\nA line\n\n"
    merge = Merge("M1", ["O1", "A4"], {"O1": replace(added[0]), "A4": replace(choices["A4"])},
                  Choice("M1", True, text="Seals and packing", owner="P004", due="", task="N2", notes=notes))
    parents = [Parent("N1", "Outage work", "N2"), Parent("N2", "January #outage", "T000012"), Parent("N3", "Never used")]
    return m, text, report, choices, {"merges": [merge], "added": added, "parents": parents}


def test_parents_are_made_top_down_once_each_and_only_those_used(env):
    conn, root, _ = env
    m, text, report, choices, rest = parented(env)
    conn.execute("INSERT INTO app_state (key, value) VALUES (?, ?)", (meeting_file.WORKSPACE_KEY + meeting_file.digest(text), "kept"))
    out = settle(env, m, text, report, choices, **rest)
    done, model = out.undo, Model(conn)
    assert out.problems == [] and out.message.startswith("Made 2 parent tasks, 8 follow-ups, 2 decisions and 1 agenda item")
    made = dict(done.parents)
    assert list(made) == ["N2", "N1"] and model.parents_of(made["N1"]) == [made["N2"]] and model.parents_of(made["N2"]) == ["T000012"]
    assert model.tasks[made["N1"]].title == "Outage work" and model.tasks[made["N2"]].title == "January \u2060#outage"  # inert
    assert "Never used" not in {t.title for t in model.tasks.values()}
    by_title = {model.tasks[t].title: t for t, _ in done.follow_ups}
    assert model.parents_of(by_title["Pull the pump's work order history"]) == model.parents_of(
        by_title["Ask the vendor about the seal kit's elastomer grade"]) == [made["N1"]]
    assert model.parents_of(by_title["Replace the strainer's torn basket gasket"]) == []  # no parent at all
    one = by_title["Seals and packing"]
    assert model.parents_of(one) == [made["N2"]] and model.tasks[one].assignees == ["P004"] and model.tasks[one].due is None
    # the third format, its parents and what each made; the workspace's key gone, kept for the Undo
    data = json.loads(settled_files(root)[0].read_text(encoding="utf-8"))
    assert data["format"] == "docrepo-meeting-settled-3" and data["parents"] == [
        {"id": "N2", "name": "January #outage", "under": "T000012", "made": {"task": made["N2"]}},
        {"id": "N1", "name": "Outage work", "under": "N2", "made": {"task": made["N1"]}}]
    [mine] = [r for r in data["rows"] if r["id"] == "O1"]
    assert (mine["choice"], mine["into"], mine["added"]) == ("merged", "M1", "owner")
    assert db.get_state(conn, meeting_file.WORKSPACE_KEY + done.digest) is None and done.blocks == "kept"
    assert (root / "Tasks" / made["N1"]).exists() or any(root.rglob(f"*{made['N1']}*"))  # its page is written too


def test_edited_notes_stand_in_the_block_for_its_why_and_checklist_and_are_inert(env):
    m, text, report, choices, rest = parented(env)
    done = settle(env, m, text, report, choices, **rest).undo
    [one] = [t for t in done.follow_ups if Model(env[0]).tasks[t[0]].title == "Seals and packing"]
    lead, *lines = page_of(env, one[0])
    assert "2 follow-ups in one" in lead
    assert lines == ["Asked: Seals and packing.", "Said in: T021 T022 T023 T025 Notes", "- Order the seals",
                     "  - two of each, \u2060@today", "- [ ] ask \\*Tom\\*", "A line"]
    # with none, Why and the checklist as before
    [first] = [t for t in done.follow_ups if Model(env[0]).tasks[t[0]].title.startswith("Pull")]
    assert any(x.startswith("Why: ") for x in page_of(env, first[0]))


def test_undo_discards_the_tasks_then_the_parents_and_gives_the_blocks_back(env):
    conn, root, fs = env
    m, text, report, choices, rest = parented(env)
    key = meeting_file.digest(text)
    db.set_state(conn, meeting_file.WORKSPACE_KEY + key, "the blocks as kept")
    done = settle(env, m, text, report, choices, **rest).undo
    kept = meeting_file.load_settled(reopened(env), key, root)  # after a restart
    assert kept == done and meeting_file.undo_blocked(conn, Model(conn), kept) == []
    assert set(meeting_file.live_tasks(conn, root, Model(conn), m)) == {t for t, _ in done.follow_ups} | {t for _, t in done.parents}
    assert meeting_file.made_words(done).startswith("2 parent tasks, 8 follow-ups")
    back = meeting_file.undo_settle(conn, root, fs, SETTINGS, kept, LATER)
    assert back.problems == [] and back.message.startswith("Undid the settle: 2 parent tasks, 8 follow-ups, 2 decisions")
    model = Model(conn)
    assert all(model.tasks[t].discarded for t in [*(t for t, _ in done.follow_ups), *(t for _, t in done.parents)])
    assert not model.tasks["T000012"].discarded and db.get_state(conn, meeting_file.WORKSPACE_KEY + key) == "the blocks as kept"
    again = settle(env, m, text, report, choices, LATER, **rest)  # and it can be made again
    assert again.problems == [] and len(again.undo.parents) == 2


@pytest.mark.parametrize(("work", "said"), [
    ("child", "another task was put under it"), ("renamed", "its title changed"), ("moved", "it was moved"), ("notes", "its notes changed")])
def test_undo_is_refused_when_a_parent_had_work_since_and_nothing_changes(env, work, said):
    conn, root, fs = env
    m, text, report, choices, rest = parented(env)
    done = settle(env, m, text, report, choices, **rest).undo
    parent = dict(done.parents)["N1"]
    if work == "child":
        tasks.create_task(conn, SETTINGS, title="Of the owner's own", at=LATER, created_by="Browse tool", parents=[parent])
    elif work == "renamed":
        conn.execute("UPDATE tasks SET title = 'Another name' WHERE id = ?", (parent,))
    elif work == "moved":
        conn.execute("UPDATE task_parents SET parent = 'T000011' WHERE child = ?", (parent,))
    else:
        notes_page.put(conn, parent, "A line of the owner's.", LATER, by_owner=True)
    data = db.db_path(root).read_bytes()
    title = Model(conn).tasks[parent].title
    with pytest.raises(edits.EditError) as e:
        meeting_file.undo_settle(conn, root, fs, SETTINGS, done, LATER)
    assert f"{title} ({parent}): {said}." in str(e.value) and str(e.value).startswith("Nothing was taken back")
    assert db.db_path(root).read_bytes() == data


@pytest.mark.parametrize("stop", ["third task", "agenda"])
def test_a_failure_partway_leaves_no_parent_behind(env, monkeypatch, stop):
    """A failure on the third task, or after every task, rolls back the parents with them: nothing is made or marked."""
    conn, root, _ = env
    m, text, report, choices, rest = parented(env)
    db.set_state(conn, meeting_file.WORKSPACE_KEY + meeting_file.digest(text), "kept")
    data, files = db.db_path(root).read_bytes(), sorted(p for p in root.rglob("*") if p.is_file())
    real, calls = tasks.create_task, []

    def create(*args: Any, **kwargs: Any) -> str:
        calls.append(kwargs["title"])
        if len(calls) == 5:  # two parents, then the third follow-up
            raise RuntimeError("Made up.")
        return real(*args, **kwargs)

    def broken(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("Made up.")

    monkeypatch.setattr(*((tasks, "create_task", create) if stop == "third task" else (agenda, "add_item", broken)))
    with pytest.raises(RuntimeError):
        settle(env, m, text, report, choices, **rest)
    assert stop != "third task" or calls[:2] == ["January \u2060#outage", "Outage work"]
    assert db.db_path(root).read_bytes() == data and sorted(p for p in root.rglob("*") if p.is_file()) == files
    assert db.get_state(conn, meeting_file.WORKSPACE_KEY + meeting_file.digest(text)) == "kept"
    assert meeting_file.load_settled(conn, meeting_file.digest(text), root) is None


@pytest.mark.parametrize(("parents", "said"), [
    ([Parent("N1", "Outage work", "T000005")], "Outage work can't go under T000005: it isn't an open task."),  # closed since
    ([Parent("N1", "Outage work", "N2"), Parent("N2", "January", "N1")], "Outage work would be under itself."),
    ([Parent("N1", "  ", "T000012")], "N1, a parent task to make, needs a name."),
    ([Parent("N1", "Outage work", "N9")], "Outage work can't go under N9: it isn't an open task."),
    ([], "A1 can't go under N1: it isn't an open task."),
    ([Parent("X1", "Outage work")], "X1 isn't a parent's own ID. Nothing was made."),
    ([Parent("N1", "One"), Parent("N1", "Two")], "N1 isn't a parent's own ID. N1 isn't a parent's own ID. Nothing was made."),
])
def test_a_parent_that_cant_be_made_is_refused_before_anything_is(env, parents, said):
    conn, root, _ = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    data = db.db_path(root).read_bytes()
    with pytest.raises(edits.EditError) as e:
        settle(env, m, text, report, choose(report, A1={"task": "N1"}), parents=parents)
    assert str(e.value) == said and db.db_path(root).read_bytes() == data


def test_a_settle_kept_by_release_5_313_is_read_without_parents_or_blocks(env):
    conn, root, fs = env
    m, _ = kept_debrief(env)
    text, report = proposals(env, m)
    done = settle(env, m, text, report, choose(report)).undo
    key = meeting_file.UNDO_KEY + done.digest
    data = json.loads(db.get_state(conn, key))
    del data["parents"], data["blocks"]
    for c in data["choices"]:
        del c["notes"]
    db.set_state(conn, key, json.dumps(data))
    kept = meeting_file.load_settled(conn, done.digest, root)
    assert kept == done and kept.parents == [] and kept.blocks == ""
    assert meeting_file.undo_settle(conn, root, fs, SETTINGS, kept, LATER).problems == []
    for bad in ({"parents": [["N1"]]}, {"parents": [["N1", "T999999"]]}, {"parents": "N1"}):
        db.set_state(conn, key, json.dumps(data | bad))
        with pytest.raises(ValueError):
            meeting_file._settled_of(json.loads(db.get_state(conn, key)), done.digest)


def test_every_format_of_the_settled_file_is_read(env):
    """Formats 1 to 3, by ``settled_records`` and Pack out's ``request_pass.follow_ups``."""
    from docrepo import request_pass

    conn, root, fs = env
    m, text, report, choices, rest = parented(env)
    done = settle(env, m, text, report, choices, **rest).undo
    path = root / tree_files.IMPORTS / done.file
    third = json.loads(path.read_text(encoding="utf-8"))
    second = {k: v for k, v in third.items() if k != "parents"} | {"format": "docrepo-meeting-settled-2"}
    first = {k: v for k, v in second.items() if k != "merges"} | {"format": "docrepo-meeting-settled-1"}
    model = Model(conn)
    for data, count in ((third, 8), (second, 8), (first, 7)):  # the first had no merges
        fs.write_text(path, json.dumps(data))
        [(_, read)] = meeting_file.settled_records(root)
        assert read["format"] == data["format"] and meeting_file.is_settled(conn, root, done.digest)
        found = request_pass.follow_ups(model, read, "P001")
        assert len(found) == count
    one = next(f for f in request_pass.follow_ups(model, third, "P001") if f.title == "Seals and packing")
    assert one.rows == ("O1", "A4") and one.under == dict(done.parents)["N2"]
