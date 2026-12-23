"""A meeting's proposals said in words (release 5.289, stage H's part 1 of meeting processing; the design workspace's
``docs/mods/meeting-settle-plan.md``): a cited turn's hover, where a spelling goes, and every code of the proposals' check.
The made-up debrief's proposals (``tests/fixtures/meetings/debrief/proposals-good.json``) only. The Settle proposals
window's parts, merges, counts and sentences went with it (release 5.314): the meeting workspace's are in
``test_meeting_groups.py``."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any


from docrepo import meeting_check, meeting_record, meeting_settle, turns, vocabulary
from docrepo.meeting_file import Choice
from docrepo.meeting_record import Context, check_proposals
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
        edited((0, {"cites": ["N"], "note": "Not a line of theirs"})),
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
