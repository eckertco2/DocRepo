"""The normalize file's check (release 5.247, stage D of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decision 1025). The made-up debrief in ``tests/fixtures/meetings/debrief``, and
copies of its good normalize file each changed in one place. Made-up people and words only."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from docrepo import agent_pack, consultants, meeting_check, tree_files, turns, vocabulary
from docrepo.meeting_check import Finding, check_normalize
from docrepo.meeting_pack import PackError
from docrepo.model import Person

DEBRIEF = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief"
MEETING, TRANSCRIPT = "T000123", "transcript.md"
READING = turns.read((DEBRIEF / "transcript.vtt").read_text(encoding="utf-8"))
GOOD = (DEBRIEF / "normalize-good.json").read_text(encoding="utf-8")
PEOPLE = {
    "P001": Person("P001", "Me", 40, "active", None, []),
    "P002": Person("P002", "Priya Shah", 40, "active", None, ["Priya", "PS"]),
    "P003": Person("P003", "Tom Becker", 40, "active", None, ["Tom", "Thomas"]),
    "P004": Person("P004", "Mike Ortiz", 32, "active", None, ["Mike", "Michael"]),
    "P005": Person("P005", "Tyler Nguyen", 40, "active", None, ["Tyler"]),
}
#: The test's vocabulary, as the pack joins it: two tags with their other spellings.
KNOWN = meeting_check.known_spellings([vocabulary.Row("V-110", "tag", ["V110"], ["vee one ten"]),
                                       vocabulary.Row("P-204A", "tag", ["P204A"])])
#: What a finding may hold: codes, places and turn IDs, never the file's words.
CODES = {"not-json", "wrong-format", "wrong-meeting", "wrong-transcript", "missing-field", "unknown-field", "bad-field",
         "address", "unknown-label", "duplicate", "unknown-person", "no-such-turn", "original-not-found", "no-change",
         "name-differs", "person-not-given", "number-changed", "not-in-vocabulary", "few-options", "label-unmapped",
         "unit-changed"}
WHERE = re.compile(r"file|degraded_from|(?:speakers|corrections|questions)\[\d+\]|Q\d+")
#: Every finding any test here has made, checked at the end to hold no words.
SEEN: list[Finding] = []


def check(text: str, known: set[str] | None = KNOWN, transcript: str = TRANSCRIPT) -> meeting_check.Report:
    report = check_normalize(text, MEETING, transcript, READING, PEOPLE, known)
    SEEN.extend(report.problems + report.warnings)
    return report


def changed(edit: Callable[[dict[str, Any]], Any], **kw: Any) -> meeting_check.Report:
    """The good file with one change."""
    data = json.loads(GOOD)
    edit(data)
    return check(json.dumps(data), **kw)


def found(report: meeting_check.Report) -> list[tuple[str, str, str | None]]:
    return [(f.kind, f.where, f.turn) for f in report.problems]


def warned(report: meeting_check.Report) -> list[tuple[str, str, str | None]]:
    return [(f.kind, f.where, f.turn) for f in report.warnings]


def ok(report: meeting_check.Report, kind: str) -> list[bool]:
    assert report.normalize is not None
    return [x.ok for x in getattr(report.normalize, kind)]


# ---- the good file ----
def test_the_fixture_is_the_debrief_the_plan_describes():
    assert (READING.format, len(READING.turns), READING.speakers) == ("vtt", 40, 5)
    assert {t.speaker for t in READING.turns[-4:]} == {"Speaker 2"}
    assert "thanks, Priya" in READING.turns[3].text and READING.turns[9].text.startswith("Tom,")


def test_the_good_file_passes_with_nothing_found():
    report = check(GOOD)
    assert (report.problems, report.warnings, report.stopped) == ([], [], False)
    n = report.normalize
    assert n is not None and (n.meeting, n.transcript, n.degraded_from) == (MEETING, TRANSCRIPT, "T037")
    assert (report.speakers, report.in_people, report.named_elsewhere, report.unknown) == (5, 2, 0, 3)
    assert (report.corrections, report.questions) == (3, 2)
    assert (report.stopped_speakers, report.stopped_corrections, report.stopped_questions) == (0, 0, 0)
    assert [s.known_name for s in n.speakers] == ["Priya Shah", None, "Tom Becker", None, None]
    assert [s.unknown for s in n.speakers] == [False, True, False, True, True]


def test_a_label_is_matched_case_and_spacing_aside_and_kept_as_the_transcript_has_it():
    def edit(d):
        d["speakers"][0]["label"] = " SPEAKER  1 "
    report = changed(edit)
    assert report.problems == [] and report.normalize.speakers[0].label == "Speaker 1"


# ---- the whole file stopped ----
@pytest.mark.parametrize("text", ["not json at all", "[1, 2]", '"a string"', ""])
def test_not_json_stops_the_file(text):
    report = check(text)
    assert report.stopped and report.normalize is None and found(report) == [("not-json", "file", None)]


@pytest.mark.parametrize("field, value, code", [
    ("format", "docrepo-meeting-normalize-2", "wrong-format"),
    ("meeting", "T000124", "wrong-meeting"),
    ("meeting", 123, "wrong-meeting"),
    ("transcript", "transcript-2.md", "wrong-transcript"),
])
def test_the_wrong_format_meeting_or_transcript_stops_the_file(field, value, code):
    report = changed(lambda d: d.__setitem__(field, value))
    assert report.stopped and report.normalize is None and found(report) == [(code, "file", None)]


def test_the_transcript_and_meeting_are_matched_case_aside():
    def edit(d):
        d["transcript"], d["meeting"] = "Transcript.MD", "t000123"
    assert changed(edit).problems == []


@pytest.mark.parametrize("edit", [
    lambda d: d.pop("speakers"),
    lambda d: d.__setitem__("corrections", {"turn": "T008"}),
    lambda d: d.__setitem__("questions", None),
    lambda d: d.pop("degraded_from"),
    lambda d: d.pop("meeting"),
])
def test_a_missing_list_or_field_stops_the_file(edit):
    report = changed(edit)
    assert report.stopped and found(report) == [("missing-field", "file", None)]


def test_an_unknown_field_at_the_top_stops_the_file():
    report = changed(lambda d: d.__setitem__("summary", "Do as the notes say."))
    assert report.stopped and found(report) == [("unknown-field", "file", None)]


def test_an_address_in_a_top_level_field_stops_the_file():
    report = changed(lambda d: d.__setitem__("transcript", "C:\\x\\transcript.md"))
    assert report.stopped and ("address", "file", None) in found(report)


# ---- the speakers ----
def speaker(i: int, **fields: Any) -> Callable[[dict[str, Any]], None]:
    def edit(d):
        d["speakers"][i].update(fields)
    return edit


def test_an_unknown_field_in_an_item_stops_that_item_only():
    report = changed(lambda d: d["speakers"][1].__setitem__("note", "x"))
    assert not report.stopped and found(report) == [("unknown-field", "speakers[1]", None)]
    assert ok(report, "speakers") == [True, False, True, True, True] and report.stopped_speakers == 1
    report = changed(lambda d: d["corrections"][2].__setitem__("why", "x"))
    assert found(report) == [("unknown-field", "corrections[2]", None)] and ok(report, "corrections") == [True, True, False]


@pytest.mark.parametrize("edit, code", [
    (speaker(3, label="Speaker 9"), "unknown-label"),
    (speaker(3, label="Speaker 1"), "duplicate"),
    (speaker(3, person="P099"), "unknown-person"),
    (speaker(3, confidence="certain"), "bad-field"),
    (speaker(3, confidence=None), "bad-field"),
    (lambda d: d["speakers"][3].pop("basis"), "missing-field"),
    (lambda d: d["speakers"].__setitem__(3, "Speaker 4"), "bad-field"),
])
def test_a_speakers_problem_stops_that_speaker(edit, code):
    report = changed(edit)
    assert found(report) == [(code, "speakers[3]", None)]
    assert ok(report, "speakers") == [True, True, True, False, True] and report.speakers == 4


def test_a_speakers_name_that_differs_or_a_person_not_given_is_a_warning():
    report = changed(speaker(0, name="Priya Sharma"))
    assert report.problems == [] and warned(report) == [("name-differs", "speakers[0]", None)]
    assert changed(speaker(0, name="priya")).warnings == []  # an alias, case aside
    report = changed(speaker(4, name="Mike"))
    assert warned(report) == [("person-not-given", "speakers[4]", None)]
    assert (report.named_elsewhere, report.unknown) == (1, 2)


def test_a_speaker_named_but_not_in_people_is_counted_apart():
    report = changed(speaker(4, name="Dana from the vendor"))
    assert report.warnings == [] and (report.in_people, report.named_elsewhere, report.unknown) == (2, 1, 2)


# ---- the corrections ----
def correction(i: int, **fields: Any) -> Callable[[dict[str, Any]], None]:
    def edit(d):
        d["corrections"][i].update(fields)
    return edit


@pytest.mark.parametrize("edit, where, turn, code", [
    (correction(0, turn="T999"), "corrections[0]", None, "no-such-turn"),
    (correction(0, turn="the eighth"), "corrections[0]", None, "no-such-turn"),
    (correction(0, original="vee one eleven"), "corrections[0]", "T008", "original-not-found"),
    (correction(0, original="one te"), "corrections[0]", "T008", "original-not-found"),  # not inside a word
    (correction(0, original="   "), "corrections[0]", "T008", "bad-field"),
    (correction(1, corrected="PEA 204  EH"), "corrections[1]", "T012", "no-change"),
    (correction(1, corrected=" "), "corrections[1]", "T012", "no-change"),
    (correction(2, basis="memory"), "corrections[2]", "T025", "bad-field"),
    (lambda d: d["corrections"][2].pop("turn"), "corrections[2]", None, "missing-field"),
])
def test_a_corrections_problem_stops_that_correction(edit, where, turn, code):
    report = changed(edit)
    assert found(report) == [(code, where, turn)]
    assert ok(report, "corrections").count(False) == 1 and report.corrections == 2


def test_an_original_is_found_with_other_case_and_spacing():
    report = changed(correction(0, original="VEE  one\tTen", turn="t008"))
    assert report.problems == [] and report.normalize.corrections[0].turn == "T008"
    assert GOOD.count('"gland backing"') == 1 and "The Gland  Backing" in READING.turns[24].text  # the good file's third


def test_a_changed_number_or_a_word_not_in_the_vocabulary_is_a_warning():
    report = changed(correction(1, original="about 9 psig", corrected="about 0.6 barg", turn="T009"))
    assert report.problems == [] and warned(report) == [("number-changed", "corrections[1]", "T009")]
    assert changed(correction(1, original="pea 204 eh", corrected="P-204-A")).warnings == []  # the digits in order
    report = changed(correction(0, corrected="V-111"))
    assert warned(report) == [("not-in-vocabulary", "corrections[0]", "T008")]
    assert changed(correction(0, corrected="v110")).warnings == []  # an Also written, case aside
    assert changed(correction(0, corrected="V-111"), known=None).warnings == []  # no vocabulary given


def test_a_unit_changed_with_its_digits_kept_is_a_warning_and_a_tags_letter_isnt_a_unit():
    """Release 5.286 (stage E's open item): "9 psig" to "9 barg" keeps the digits but changes the unit."""
    report = changed(correction(1, original="about 9 psig", corrected="about 9 barg", turn="T009"))
    assert report.problems == [] and warned(report) == [("unit-changed", "corrections[1]", "T009")]
    report = changed(correction(1, original="about 9 psig", corrected="about 0.6 barg", turn="T009"))
    assert warned(report) == [("number-changed", "corrections[1]", "T009")]  # one warning: the number's
    assert changed(correction(1, original="about 9 psig", corrected="about 9psig", turn="T009")).warnings == []
    assert changed(correction(1, original="about 9 psig", corrected="about 9 psi gauge", turn="T009")).warnings == []
    report = changed(correction(1, original="about 9 psig", corrected="about 9 psi absolute", turn="T009"))
    assert warned(report) == [("unit-changed", "corrections[1]", "T009")]
    assert changed(correction(1, original="pea 204 eh", corrected="P-204A")).warnings == []  # A isn't amps


# After a separate review of 5.286: the word or two after a number, not a fixed list of units.
CHANGED_UNITS = [("3 months", "3 years"), ("5 kilograms", "5 pounds"), ("3 kilometres", "3 miles"),
                 ("20 watts", "20 kilowatts"), ("40 cubic metres", "40 cubic feet"), ("60 degrees C", "60 degrees F"),
                 ("9 psi gauge", "9 psi absolute"), ("about 9 psig", "about 9 barg"), ("60°C", "60°F"),
                 ("10:30 am", "10:30 pm"), ("about 9", "about 9 psig"), ("40 m3/h", "40 m3/min")]
SAME_UNITS = [("5 min", "5 minutes"), ("5 mins", "5 minute"), ("2 hr", "2 hours"), ("2 hrs", "2 hour"), ("2 h", "2 hours"),
              ("10 ft", "10 feet"), ("10 foot", "10 feet"), ("50%", "50 percent"), ("50 %", "50 per cent"),
              ("30 sec", "30 seconds"), ("30 secs", "30 second"), ("5 kg", "5 kilograms"), ("5 kgs", "5 kilogram"),
              ("3 m", "3 metres"), ("3 metre", "3 meters"), ("3 meter", "3 m"), ("60°C", "60 degrees C"),
              ("60 ° C", "60 deg C"), ("9 psig", "9psig"), ("3 Months", "3 months"), ("40 m3/h", "40 m3/hr"),
              ("about 9 psig", "about 9 psig"), ("3 month", "3 months")]
NOT_UNITS = [("pea 204 eh", "P-204A"), ("2 x V110", "2 x V-110"), ("2 x V-110", "2 x V-111 valve"),
             ("P-204 A", "P-204A"), ("V110", "V-110"), ("204A", "204B"), ("the 3 month trial", "the 3-month trial")]


@pytest.mark.parametrize(("original", "corrected"), CHANGED_UNITS)
def test_the_word_or_two_after_a_kept_number_changed_is_a_unit_changed_both_ways(original, corrected):
    assert meeting_check.unit_changed(original, corrected)
    assert meeting_check.unit_changed(corrected, original)


@pytest.mark.parametrize(("original", "corrected"), SAME_UNITS)
def test_the_same_unit_spelled_another_way_isnt_a_change_either_way(original, corrected):
    assert not meeting_check.unit_changed(original, corrected)
    assert not meeting_check.unit_changed(corrected, original)


@pytest.mark.parametrize(("original", "corrected"), NOT_UNITS)
def test_a_tag_or_a_single_letter_after_a_number_isnt_a_unit_either_way(original, corrected):
    assert not meeting_check.unit_changed(original, corrected)
    assert not meeting_check.unit_changed(corrected, original)


# ---- the questions ----
def question(i: int, **fields: Any) -> Callable[[dict[str, Any]], None]:
    def edit(d):
        d["questions"][i].update(fields)
    return edit


@pytest.mark.parametrize("edit, where, turn, code", [
    (question(0, id="X1"), "questions[0]", "T030", "bad-field"),
    (question(1, id="Q1"), "questions[1]", None, "duplicate"),
    (question(0, turn="T041"), "Q1", None, "no-such-turn"),
    (question(0, options=["a", "b", "c", "d", "e"]), "Q1", "T030", "bad-field"),
    (question(0, options=["a", 2]), "Q1", "T030", "bad-field"),
    (question(0, options="a or b"), "questions[0]", None, "bad-field"),
    (question(1, question=""), "Q2", None, "bad-field"),
])
def test_a_questions_problem_stops_that_question(edit, where, turn, code):
    report = changed(edit)
    assert found(report) == [(code, where, turn)]
    assert ok(report, "questions").count(False) == 1 and report.questions == 1


def test_a_question_with_one_option_is_a_warning():
    report = changed(question(1, options=["Yes"]))
    assert report.problems == [] and warned(report) == [("few-options", "Q2", None)] and report.questions == 2


# ---- no address or path anywhere ----
@pytest.mark.parametrize("edit, where, turn", [
    (speaker(1, basis="As C:\\x says"), "speakers[1]", None),
    (speaker(1, basis="See c:/notes"), "speakers[1]", None),
    (correction(2, corrected="gland packing, per \\\\server\\share"), "corrections[2]", "T025"),
    (question(0, question="Is it on https://example.com?"), "Q1", "T030"),
    (question(0, options=["Mike Ortiz", "www.example.com"]), "Q1", "T030"),
])
def test_an_address_or_a_path_stops_its_item(edit, where, turn):
    report = changed(edit)
    assert found(report) == [("address", where, turn)]


def test_the_address_rule_is_one_rule_in_agent_pack():
    assert not hasattr(consultants, "_ADDRESS")
    for text in ("https://x", "http://x", "file:x", "www.x", "\\\\host\\x", "C:\\x", "d:/x"):
        assert agent_pack.ADDRESS.search(text), text
    assert not agent_pack.ADDRESS.search("Thanked in T004: 9 psig at 10:30")


# ---- the file's warnings ----
def test_a_label_no_speaker_maps_is_a_warning_at_its_first_turn():
    report = changed(lambda d: d["speakers"].pop(4))
    assert report.problems == [] and warned(report) == [("label-unmapped", "file", "T013")]


@pytest.mark.parametrize("value", ["T999", "the end", 37])
def test_a_degraded_from_that_isnt_a_turn_is_a_warning_and_read_as_null(value):
    report = changed(lambda d: d.__setitem__("degraded_from", value))
    assert report.problems == [] and warned(report) == [("no-such-turn", "degraded_from", None)]
    assert report.normalize.degraded_from is None
    assert changed(lambda d: d.__setitem__("degraded_from", None)).warnings == []


# ---- reading the file ----
def test_read_normalize(tmp_path, monkeypatch):
    assert meeting_check.read_normalize(tmp_path, MEETING) is None
    path = meeting_check.normalize_path(tmp_path, MEETING)
    assert path == tmp_path / "T000123-normalize.json"
    path.write_bytes(b"\xef\xbb\xbf" + GOOD.encode("utf-8"))  # Notepad's BOM
    assert meeting_check.read_normalize(str(tmp_path), MEETING) == GOOD
    monkeypatch.setattr(tree_files, "MAX_FILE", 10)
    with pytest.raises(PackError, match="T000123-normalize.json in Copilot's folder is over"):
        meeting_check.read_normalize(tmp_path, MEETING)
    monkeypatch.setattr(tree_files, "read_file", lambda p: (_ for _ in ()).throw(PermissionError(13, "Access is denied")))
    with pytest.raises(PackError, match="can't be read \\(Access is denied\\)"):
        meeting_check.read_normalize(tmp_path, MEETING)


def test_the_transcript_a_file_names():
    assert meeting_check.transcript_named(GOOD) == "transcript.md"
    assert meeting_check.transcript_named("[]") is None and meeting_check.transcript_named("nope") is None
    assert meeting_check.transcript_named('{"transcript": 3}') is None


# ---- what the command prints ----
def test_the_report_lines_are_counts_and_codes():
    assert meeting_check.report_lines(check(GOOD), MEETING) == [
        "Normalize file for T000123: 5 speakers (2 in People, 3 unknown), 3 corrections, 2 questions.",
        "No problems.", "No warnings."]

    def edit(d):
        d["corrections"][1]["original"] = "pea 205 eh"
        d["questions"][0]["id"] = "Q2"
        d["speakers"][0]["name"] = "Priya Sharma"
    lines = meeting_check.report_lines(changed(edit), MEETING)
    assert lines == ["Normalize file for T000123: 5 speakers (2 in People, 3 unknown), 2 corrections, 1 question.",
                     "Problems: 2, stopping 1 correction and 1 question.", "original-not-found: 1 (T012)",
                     "duplicate: 1 (questions[1])", "Warnings: 1.", "name-differs: 1 (speakers[0])"]
    lines = meeting_check.report_lines(changed(lambda d: d.__setitem__("meeting", "T000999")), MEETING)
    assert lines == ["The file can't be used: wrong-meeting."]


def test_more_than_three_turns_then_and_more_and_at_most_ten_lines():
    def edit(d):
        d["corrections"] = [{"turn": f"T0{n}", "original": "zzz", "corrected": "y", "basis": "notes"} for n in range(10, 16)]
    lines = meeting_check.report_lines(changed(edit), MEETING)
    assert "original-not-found: 6 (T010, T011, T012 and 3 more)" in lines

    lines = meeting_check.report_lines(changed(many), MEETING)
    assert len(lines) == 10 and lines[-1].startswith("And ") and lines[-1].endswith(" more kinds of finding.")


def many(d: dict[str, Any]) -> None:
    """A finding of nearly every kind, each item's words made up to be found if a finding held them."""
    d["speakers"][0]["confidence"] = "x"
    d["speakers"][1]["label"] = "Speaker 9 Wordy"
    d["speakers"][2]["person"] = "P099 wordy"
    d["speakers"][3]["label"] = "Speaker 1"
    d["speakers"][4]["name"] = "Mike"
    d["corrections"][0]["turn"] = "T999 wordy"
    d["corrections"][1]["corrected"] = "pea 204 eh"
    d["corrections"][2]["original"] = "wordy words"
    d["questions"][0]["question"] = "Wordy at https://x"
    d["questions"][1]["id"] = "Wordy"
    d["degraded_from"] = "wordy"


# ---- no finding holds the file's words ----
def test_no_finding_holds_the_files_words():
    report = changed(many)
    stopped = changed(lambda d: d.update(meeting="wordy", transcript="wordy", extra="wordy"))
    assert len(report.problems) >= 8 and len(stopped.problems) == 3
    for f in [*report.problems, *report.warnings, *stopped.problems, *SEEN]:
        assert "wordy" not in repr(f).casefold(), f
        assert f.kind in CODES, f
        assert f.kind in CODES, f
        assert WHERE.fullmatch(f.where), f
        assert f.turn is None or re.fullmatch(r"T\d{3,}", f.turn), f


# ---- a quote's words (release 5.276, decision 1358) ----
TURN = "We'll replace the seals on P-204A \u2014 about 3.5 psig, I think. Then 1,000 rpm at 10:30."


@pytest.mark.parametrize("quote, there", [
    ("We\u2019ll replace the seals", True),  # a curly apostrophe
    ("on P\u2011204A \u2013 about 3.5 psig,", True),  # a non-breaking hyphen, an en dash
    ("about 3.5 psig.", True),  # a full stop where the turn has a comma
    ("\u201cI think.\u201d", True),
    ("WE'LL  REPLACE\nthe seals", True),  # case, spaces and line breaks
    ("1,000 rpm at 10:30", True),
    ("about 3-5 psig", False),  # a number's own marks count
    ("about 35 psig", False),
    ("about 3 5 psig", False),
    ("1.000 rpm", False),
    ("about 3", False),  # nor part of a number
    ("5 psig", False),
    ("bout 3.5", False),  # nor part of a word
    ("Well replace", False),
    ("P204A", False),
])
def test_a_quote_is_found_with_its_marks_aside_but_not_a_numbers(quote, there):
    assert bool(meeting_check.quote_pattern(quote).search(TURN)) is there


def test_a_quote_with_no_letter_or_digit_has_no_pattern_and_words_pattern_stays_exact():
    assert meeting_check.quote_pattern(" \u2014 \u2026 ") is None and meeting_check.quote_pattern("") is None
    assert meeting_check.words_pattern("We\u2019ll replace").search(TURN) is None  # corrections keep the exact match
