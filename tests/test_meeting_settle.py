"""The Settle proposals window's rules without Qt (release 5.289, stage H's part 1 of meeting processing; the design
workspace's ``docs/mods/meeting-settle-plan.md``, decisions 1380 to 1400): its parts, one task from several and Split
back, its counts and sentences, and every code of the proposals' check in words. The made-up debrief's proposals
(``tests/fixtures/meetings/debrief/proposals-good.json``) only."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from docrepo import meeting_check, meeting_file, meeting_pack, meeting_record, meeting_settle, turns, vocabulary
from docrepo.meeting_file import Choice, Merge, Settled
from docrepo.meeting_record import Context, check_proposals
from docrepo.meeting_settle import DECISIONS, IN_NOTES, QUESTIONS, SPELLINGS, STOPPED, TO_JUDGE
from docrepo.model import Person

DEBRIEF = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief"
MEETING = "T000123"
VTT = (DEBRIEF / "transcript.vtt").read_text(encoding="utf-8")
PROPOSALS = (DEBRIEF / "proposals-good.json").read_text(encoding="utf-8")
PEOPLE = {
    "P001": Person("P001", "Me", 40, "active", None, []),
    "P002": Person("P002", "Priya Shah", 40, "active", None, ["Priya", "PS"]),
    "P003": Person("P003", "Tom Becker", 40, "active", None, ["Tom", "Thomas"]),
    "P004": Person("P004", "Mike Ortiz", 32, "active", None, ["Mike", "Michael"]),
    "P005": Person("P005", "Tyler Nguyen", 40, "active", None, ["Tyler"]),
}
FOLLOW_UPS = [f"A{n}" for n in range(1, 10)]


def report_of(text: str = PROPOSALS, record_ids: set[str] | None = None, **kw: Any) -> meeting_record.ProposalsReport:
    base: dict[str, Any] = dict(meeting=MEETING, tier="full", has_notes=True, numbered=turns.read(VTT).turns, people=PEOPLE,
                                open_tasks={MEETING})
    base.update(kw)
    return check_proposals(text, Context(**base), record_ids)


def edited(*changes: tuple[int, dict[str, Any]], text: str = PROPOSALS) -> str:
    data = json.loads(text)
    for index, change in changes:
        data["items"][index].update(change)
    return json.dumps(data)


def starting(report: meeting_record.ProposalsReport) -> dict[str, Choice]:
    return meeting_file.starting(report, meeting_pack.BOTH)


def every(report: meeting_record.ProposalsReport, **rows: dict[str, Any]) -> dict[str, Choice]:
    """Every row accepted, then each named changed."""
    out = {k: replace(c, accepted=True) for k, c in starting(report).items()}
    for k, change in rows.items():
        out[k] = replace(out[k], **change)
    return out


# ---- the parts ----
def test_the_parts_put_the_follow_ups_to_judge_first_and_whats_stopped_last():
    """Decisions 1267, 1281 and 1283: to judge (a conflict, or one the notes don't back), then the notes-backed ones;
    decisions, questions and spellings; the stopped rows by their IDs."""
    parts = meeting_settle.parts(report_of())
    assert [(p.key, p.rows) for p in parts] == [
        (TO_JUDGE, ["A9"]), (IN_NOTES, FOLLOW_UPS[:8]), (DECISIONS, ["D1", "D2"]), (QUESTIONS, ["Q1"]), (SPELLINGS, ["V1", "V2"])]
    assert [p.head for p in parts] == ["To judge", "In your notes too", "Decisions", "Questions", "Spellings"]
    assert parts[0].note == "1 from the transcript alone, or at odds with your notes"
    assert parts[1].note == "8 accepted to start with"
    report = report_of(edited((1, {"source": "conflict"}), (2, {"cites": ["T999"]}), (9, {"label": "leaning"})))
    parts = {p.key: p.rows for p in meeting_settle.parts(report)}
    assert parts[TO_JUDGE] == ["A2", "A9"] and parts[STOPPED] == ["A3", "D1"] and "A3" not in parts[IN_NOTES]


def test_a_merge_stands_in_its_first_rows_place():
    report = report_of()
    merge = meeting_settle.make_one(["A5", "A4", "A8"], starting(report), report)
    parts = {p.key: p.rows for p in meeting_settle.parts(report, [merge])}
    assert parts[IN_NOTES] == ["A1", "A2", "A3", "M1", "A6", "A7"]  # where A5, the first picked, was in the file's order


# ---- one task from several ----
def test_make_one_keeps_each_rows_choice_and_starts_accepted():
    """Decisions 1386 to 1389: the rows in the window's order, each choice kept as it was for Split back; the merged row
    accepted whatever theirs were, its values left to Settle; IDs M1, M2 in the order made."""
    report = report_of()
    choices = starting(report)
    choices["A9"] = replace(choices["A9"], owner="P002")  # no choice yet, and edited: it can still be picked (1384)
    first = meeting_settle.make_one(["A9", "A1"], choices, report)
    assert (first.id, first.rows, first.choice) == ("M1", ["A9", "A1"], Choice("M1", True))
    assert first.before == {"A9": choices["A9"], "A1": choices["A1"]} and first.before["A9"] is not choices["A9"]
    second = meeting_settle.make_one(["A2", "A3"], choices, report, [first])
    assert second.id == "M2"
    assert meeting_settle.split(first) == {"A9": choices["A9"], "A1": choices["A1"]}  # 1390


@pytest.mark.parametrize("rows, said", [
    (["A1"], "two or more"),
    (["A1", "D1"], "Only follow-ups offered can be one task: D1."),
    (["A1", "A99"], "Only follow-ups offered can be one task: A99."),
    (["A1", "A4"], "A rejected follow-up can't be picked: A4."),
    (["A2", "A3"], "A2 is in one task already."),
])
def test_make_one_refuses_what_cant_be_one_task(rows, said):
    report = report_of()
    choices = starting(report)
    choices["A4"] = replace(choices["A4"], accepted=False, reason="Done")
    held = Merge("M1", ["A2", "A5"])
    with pytest.raises(ValueError, match=said):
        meeting_settle.make_one(rows, choices, report, [held])


# ---- the counts and the footer ----
def test_the_counts_count_a_merge_once():
    report = report_of()
    merge = meeting_settle.make_one(["A4", "A5", "A8"], starting(report), report)
    counts = meeting_settle.counts(report, starting(report), [merge])
    assert (counts["follow-up"].accepted, counts["follow-up"].undecided) == (6, 1)  # A1 to A3, A6, A7 and M1; A9
    assert (counts["decision"].accepted, counts["decision"].undecided, counts["question"].undecided) == (1, 1, 1)


def test_the_footer_names_the_first_part_with_a_row_unchosen_then_what_settle_makes():
    """Decisions 1278 and 1285 and the plan's call H10: board 6's sentence, then board 7's."""
    report = report_of()
    choices = starting(report)
    choices["A2"] = replace(choices["A2"], accepted=False, reason="Not ours")
    assert meeting_settle.footer_words(report, choices) == (
        "Follow-ups: 7 accepted, 1 rejected, 1 with no choice yet. Settle needs a choice on every row.")
    choices["A9"] = replace(choices["A9"], accepted=True)
    assert meeting_settle.footer_words(report, choices) == "Decisions: 1 accepted, 1 with no choice yet. Settle needs a choice on every row."
    choices = every(report, A4={"accepted": False, "reason": "Done at the meeting"})
    merge = meeting_settle.make_one(["A1", "A2", "A3"], choices, report)
    assert meeting_settle.footer_words(report, choices, [merge]) == (
        "Every row has a choice. Settle makes 6 follow-ups, 2 decisions, 1 agenda item and 2 spellings, and keeps 1 rejection "
        "with its reason.")
    nothing = {k: replace(c, accepted=False) for k, c in choices.items()}
    assert meeting_settle.footer_words(report, nothing) == "Every row has a choice. Settle makes nothing, and keeps 14 rejections with their reasons."
    assert meeting_settle.footer_words(report, every(report)).endswith("and 2 spellings.")


def test_the_owners_own_follow_ups_are_a_part_after_the_files_and_counted_by_their_choice():
    """Release 5.299 (PO7): "Added by you" after the follow-ups the notes back, typed here with no citations; counted and
    said in the footer as any follow-up is."""
    report = report_of()
    added = [Choice("O1", accepted=True, text="Order a spare seal kit"), Choice("O2", text="Walk the line")]
    parts = meeting_settle.parts(report, [], added)
    assert [p.key for p in parts][:3] == [TO_JUDGE, IN_NOTES, meeting_settle.ADDED]
    [mine] = [p for p in parts if p.key == meeting_settle.ADDED]
    assert (mine.head, mine.rows, mine.note) == ("Added by you", ["O1", "O2"], "typed here: no citations")
    counts = meeting_settle.counts(report, every(report), [], added)
    assert (counts["follow-up"].accepted, counts["follow-up"].undecided) == (10, 1)
    assert meeting_settle.footer_words(report, every(report), added=added) == (
        "Follow-ups: 10 accepted, 1 with no choice yet. Settle needs a choice on every row.")
    assert meeting_settle.ADDED not in [p.key for p in meeting_settle.parts(report)]  # none added: no part


def test_the_footer_says_whose_the_picked_follow_ups_are():
    """Decision 1385 (board 9): the pick's own footer."""
    report = report_of()
    choices = every(report, A4={"owner": "P005"}, A5={"owner": "P005"})
    words = meeting_settle.footer_words(report, choices, picked=["A4", "A5", "A8"][:2], people=PEOPLE)
    assert words == "2 follow-ups picked, all Tyler Nguyen's. One task takes their place; Split puts them back."
    assert "for 1 person, some with no one yet" in meeting_settle.footer_words(report, choices, picked=["A1", "A2"], people=PEOPLE)
    assert "for 2 people." in meeting_settle.footer_words(report, choices, picked=["A1", "A4", "A5"], people=PEOPLE)
    assert "3 follow-ups picked, with no one yet." in meeting_settle.footer_words(report, choices, picked=["A2", "A3", "A6"])
    assert meeting_settle.footer_words(report, choices, picked=["A2"]).startswith("Follow-ups:") is False  # one picked isn't a pick


def test_the_settled_panel_says_whose_the_follow_ups_are_and_whats_kept():
    """Decision 1294 (board 7's panel)."""
    tasks = {"T1": SimpleNamespace(assignees=["P001"]), "T2": SimpleNamespace(assignees=["P004"]),
             "T3": SimpleNamespace(assignees=["P004", "P001"]), "T4": SimpleNamespace(assignees=[])}
    model = SimpleNamespace(tasks=tasks)
    settled = Settled(MEETING, "x", [Choice("A1", True), Choice("A2", False, "No"), Choice("A3", False, "Merged away")],
                      follow_ups=[(t, "C1") for t in tasks], merges=[Merge("M1", ["A3", "A4"])])
    at = datetime(2026, 12, 15, 11, 20)
    assert meeting_settle.settled_words(settled, "Made 4 follow-ups.", model, "P001", at) == [  # type: ignore[arg-type]
        "Settled, Tue 15 Dec, 11:20", "Made 4 follow-ups.",
        "2 follow-ups yours, 1 on Waiting on others, 1 with no one yet. The settled file and the rejection's reason are kept in Imports."]
    settled.follow_ups = [("T2", "C1"), ("T4", "C2")]
    settled.choices = [Choice("A1", True)]
    assert meeting_settle.settled_words(settled, "", model, "P001", at)[2] == (  # type: ignore[arg-type]
        "1 follow-up on Waiting on others, 1 with no one yet. The settled file is kept in Imports.")


# ---- the codes in words ----
def test_every_code_the_proposals_check_gives_has_words():
    """The check's codes are said in words in the window (decision 1280), never as codes alone."""
    known = meeting_check.known_spellings([vocabulary.Row("V-110", "tag", ["V110"]), vocabulary.Row("P-204A", "tag", [])])
    files = [
        "not json", json.dumps({"format": "x", "meeting": "T000999", "items": [], "more": 1}),
        json.dumps({"format": meeting_record.PROPOSALS_FORMAT, "meeting": "www.example.com", "items": []}),
        json.dumps({"format": meeting_record.PROPOSALS_FORMAT, "meeting": MEETING}),
        edited((0, {"colour": "red"}), (1, {"source": "maybe"}), (2, {"id": "A2"}), (3, {"cites": []}), (4, {"cites": ["T999"]}),
               (5, {"owner": "P099"}), (6, {"text": "See C:\\Records"}), (7, {"owner": "Sam"}), (8, {"task": "T099999"}),
               (11, {"person": "Sam"})),
        edited((0, {"cites": ["N"]})),
    ]
    found: set[str] = set()
    for text in files:
        report = report_of(text, record_ids={"A1"}, known=known, heard={"vee one ten", "pea 204 eh"})
        found |= {f.kind for f in report.problems + report.warnings}
    data = json.loads(PROPOSALS)
    del data["items"][0]["owner"]
    found |= {f.kind for f in report_of(json.dumps(data)).problems}
    found |= {f.kind for f in report_of(has_notes=False).problems}
    assert found == set(meeting_settle.WORDS), set(meeting_settle.WORDS) ^ found
    assert all(meeting_settle.code_words(c).endswith(".") for c in found)
    assert meeting_settle.code_words("never-heard-of") == "never-heard-of"


# ======== release 5.290: a cited turn's hover, and where a spelling goes ========
def test_a_turns_tip_says_whose_and_when_and_the_turn_before_when_it_answers_someone_else():
    said = turns.read(VTT).turns
    tip = meeting_settle.turn_tip(said, "t030", confirmed=False)
    assert tip is not None and tip.head.startswith("T030 · ") and tip.head.endswith(" · as transcribed")
    assert ".000" not in tip.head and tip.words == " ".join(said[29].text.split())
    if said[28].speaker != said[29].speaker:
        assert tip.before.startswith(f"Before, T029 ({said[28].speaker}): ")
    assert meeting_settle.turn_tip(said, "T030", confirmed=True).head.endswith(" · as confirmed")
    assert meeting_settle.turn_tip(said, "T999", confirmed=True) is None
    # a turn's own speaker again is no "before"; a long turn is cut
    same = [turns.Turn(id="T001", speaker="Speaker 1", time="00:00:01.000", text="One.", line=1),
            turns.Turn(id="T002", speaker="Speaker 1", time="00:00:02,500", text="Two " * 200, line=2)]
    tip = meeting_settle.turn_tip(same, "T002", confirmed=False, limit=40)
    assert tip.before == "" and tip.head == "T002 · Speaker 1 · 00:00:02 · as transcribed"
    assert tip.words.endswith("…") and len(tip.words) <= 41


def test_where_a_spelling_goes_as_settle_files_it():
    report = report_of()
    by_id = {p.id: p for p in report.offered("spelling")}
    labels = [SimpleNamespace(id=1, label="V-110", aliases=[], description="Isolation valve", status="glossary")]
    v1 = by_id["V1"]
    # the tag list knows V110 as V-110 already (a tag-shaped name by its letters and digits): nothing to add
    assert meeting_settle.spelling_goes(v1, None, PEOPLE, labels) == [
        "“V110” is V-110's already", f"heard as “vee one ten” → {vocabulary.SHOWN}, never an alias"]
    c = Choice("V1", True, also_written=["iso valve", "V110"])
    assert meeting_settle.spelling_goes(v1, c, PEOPLE, labels)[:2] == [
        "“iso valve” → V-110's aliases in the tag list", "“V110” is V-110's already"]
    # a tag not on the list, and a term: the vocabulary file
    assert meeting_settle.spelling_goes(v1, None, PEOPLE, [])[0] == f"“V110” → {vocabulary.SHOWN}, another way of writing V-110"
    # the owner's edits are what goes: a person's other way of writing to their aliases
    c = Choice("V1", True, term="Tyler Nguyen", term_kind="person", also_written=["Ty"], heard_as=[])
    assert meeting_settle.spelling_goes(v1, c, PEOPLE, labels) == ["“Ty” → Tyler Nguyen's aliases in People"]
    # where Settle puts them too (``meeting_file.spelling_place``): someone else's name, and a name two people share, go
    # to the vocabulary file, never to an alias
    c = replace(c, also_written=["Ty", "Tom"])
    assert meeting_settle.spelling_goes(v1, c, PEOPLE, labels) == [
        "“Ty” → Tyler Nguyen's aliases in People", f"“Tom” → {vocabulary.SHOWN}, another way of writing Tyler Nguyen"]
    shared = {**PEOPLE, "P006": Person("P006", "Sam Park", 40, "active", None, ["Sam"]),
              "P007": Person("P007", "Sam Lee", 40, "active", None, ["Sam"])}
    c = Choice("V1", True, term="Sam", term_kind="person", also_written=["Sammy"], heard_as=[])
    assert meeting_settle.spelling_goes(v1, c, shared, labels) == [f"“Sammy” → {vocabulary.SHOWN}, another way of writing Sam"]
    assert meeting_settle.spelling_goes(by_id["V2"], None, PEOPLE, labels) == [
        f"heard as “pea 204 eh” → {vocabulary.SHOWN}, never an alias"]
