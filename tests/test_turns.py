"""Turns numbered in every format (release 5.233; the design workspace's ``docs/mods/meeting-processing-plan.md``, stage A).
Every transcript here is made up."""
from __future__ import annotations

import re

import pytest

from docrepo import cli, turns
from docrepo.turns import Turn

TEAMS_VTT = """WEBVTT

0f3c1a2b-1/12-0
00:00:01.200 --> 00:00:04.800
<v Dana Reyes>Morning, everyone. Let's start with the pump.</v>

0f3c1a2b-2/15-0
00:00:05.000 --> 00:00:09.100
<v Sam Okafor>The seal was replaced on Tuesday.
We're waiting on the vendor's report.</v>

0f3c1a2b-3/9-0
00:00:09.500 --> 00:00:11.000
<v Dana Reyes>Thanks &amp; noted: &lt;draft&gt; by Friday.</v>
"""

ZOOM_VTT = """WEBVTT

1
00:00:01.000 --> 00:00:03.000
Dana Reyes: Can everyone hear me?

2
00:00:03.500 --> 00:00:05.000
Sam Okafor: Yes, loud and clear.
"""

NAMED_TIME = """Pump review-20261201
December 1, 2026, 3:00PM
45m 12s

Dana Reyes   0:03
Morning, everyone. Let's start with the pump.

Sam Okafor (Guest)   0:15
The seal was replaced on Tuesday.
We're waiting on the vendor's report.

Dana Reyes   1:02
Thanks, noted.
"""

BRACKETED = """[Dana Reyes] 10:02:15
Morning all.

[Sam Okafor] 10:02:40
Morning.

[Dana Reyes] 10:03:05
First item is the pump.
"""

LABELLED = """Speaker A: Morning all.
Speaker B: Hi there.
Speaker A: First item is the pump.
It carries on here.
Speaker B: I told Speaker A: not before Friday.
"""

LABELLED_TIMES = """[00:00:05] Speaker 1: Morning all.
[00:00:09] Speaker 2: Morning.
Speaker 1 (00:00:15): First item is the pump.
"""

PLAIN = """Morning all.

The pump is the first item.
It carries on here.

Agenda: pump, valves.
"""


def test_ids_count_from_t001_and_widen_past_999():
    assert [turns.turn_id(n) for n in (1, 9, 10, 999, 1000, 12345)] == ["T001", "T009", "T010", "T999", "T1000", "T12345"]


def test_a_teams_vtt_takes_each_cue_with_its_voice_and_start():
    reading = turns.read(TEAMS_VTT)
    assert reading.format == "vtt"
    assert [(t.id, t.speaker, t.time) for t in reading.turns] == [
        ("T001", "Dana Reyes", "00:00:01.200"), ("T002", "Sam Okafor", "00:00:05.000"), ("T003", "Dana Reyes", "00:00:09.500")]
    assert reading.turns[1].text == "The seal was replaced on Tuesday. We're waiting on the vendor's report."
    assert reading.turns[2].text == "Thanks & noted: <draft> by Friday."
    assert reading.speakers == 2 and reading.unplaced == 0


def test_a_zoom_vtt_takes_the_label_inside_the_cue():
    reading = turns.read(ZOOM_VTT)
    assert reading.format == "vtt"
    assert [(t.speaker, t.text) for t in reading.turns] == [("Dana Reyes", "Can everyone hear me?"), ("Sam Okafor", "Yes, loud and clear.")]
    assert reading.turns[0].line == 5  # the cue's words, after its number and timing


def test_a_vtt_skips_notes_and_styles_and_strips_inner_tags():
    text = ("WEBVTT - made up\n\nNOTE written by hand\nnot a cue\n\nSTYLE\n::cue { color: lime }\n\n"
            "00:00:01.000 --> 00:00:02.000 align:start\n<v.loud Dana Reyes><c.yellow>Hello</c> <00:00:01.500>there.\n")
    reading = turns.read(text)
    assert [(t.speaker, t.text) for t in reading.turns] == [("Dana Reyes", "Hello there.")]
    assert reading.unplaced == 0


def test_a_vtt_line_outside_any_cue_joins_the_turn_before_and_is_counted():
    text = TEAMS_VTT + "\nan orphaned line\n"
    reading = turns.read(text)
    assert len(reading.turns) == 3
    assert reading.turns[-1].text.endswith("by Friday. an orphaned line")
    assert reading.unplaced == 1


def test_a_second_voice_in_one_cue_starts_a_turn():
    text = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v Dana Reyes>Ready?</v>\n<v Sam Okafor>Ready.</v>\n"
    assert [(t.speaker, t.time, t.text) for t in turns.parse(text)] == [
        ("Dana Reyes", "00:00:01.000", "Ready?"), ("Sam Okafor", "00:00:01.000", "Ready.")]


def test_a_name_and_time_line_heads_a_turn_and_the_preamble_is_kept():
    reading = turns.read(NAMED_TIME)
    assert reading.format == "named-time"
    first, *rest = reading.turns
    assert (first.id, first.speaker, first.time) == ("T001", None, None)
    assert first.text == "Pump review-20261201 December 1, 2026, 3:00PM 45m 12s"
    assert [(t.id, t.speaker, t.time) for t in rest] == [
        ("T002", "Dana Reyes", "0:03"), ("T003", "Sam Okafor (Guest)", "0:15"), ("T004", "Dana Reyes", "1:02")]
    assert rest[1].text == "The seal was replaced on Tuesday. We're waiting on the vendor's report."
    assert reading.unplaced == 3 and reading.speakers == 2


def test_a_bracketed_name_before_a_time_heads_a_turn():
    reading = turns.read(BRACKETED)
    assert reading.format == "named-time"
    assert [(t.speaker, t.time, t.text) for t in reading.turns] == [
        ("Dana Reyes", "10:02:15", "Morning all."), ("Sam Okafor", "10:02:40", "Morning."), ("Dana Reyes", "10:03:05", "First item is the pump.")]


def test_a_time_before_the_name_heads_a_turn_too():
    text = "00:00:03 Dana Reyes\nMorning all.\n\n00:00:09 Sam Okafor\nMorning.\n"
    reading = turns.read(text)
    assert reading.format == "named-time"
    assert [(t.speaker, t.time) for t in reading.turns] == [("Dana Reyes", "00:00:03"), ("Sam Okafor", "00:00:09")]


def test_labelled_lines_and_their_continuations():
    reading = turns.read(LABELLED)
    assert reading.format == "labelled"
    assert [(t.id, t.speaker, t.text, t.line) for t in reading.turns] == [
        ("T001", "Speaker A", "Morning all.", 1),
        ("T002", "Speaker B", "Hi there.", 2),
        ("T003", "Speaker A", "First item is the pump. It carries on here.", 3),
        ("T004", "Speaker B", "I told Speaker A: not before Friday.", 5)]
    assert reading.unplaced == 0


def test_a_label_mid_line_is_not_a_turn():
    assert len(turns.parse(LABELLED)) == 4
    assert turns.parse(LABELLED)[-1].text == "I told Speaker A: not before Friday."


def test_a_sentence_with_a_colon_is_not_a_speaker():
    text = "Speaker A: Morning.\nSpeaker B: Morning.\nSpeaker A: So the plan is: pump first.\nwe agreed on this: valves next.\n"
    reading = turns.read(text)
    assert len(reading.turns) == 3
    assert reading.turns[-1].text == "So the plan is: pump first. we agreed on this: valves next."


def test_labelled_lines_with_times_either_side():
    reading = turns.read(LABELLED_TIMES)
    assert reading.format == "labelled"
    assert [(t.speaker, t.time, t.text) for t in reading.turns] == [
        ("Speaker 1", "00:00:05", "Morning all."), ("Speaker 2", "00:00:09", "Morning."), ("Speaker 1", "00:00:15", "First item is the pump.")]


def test_lines_before_the_first_label_become_a_turn_of_their_own():
    reading = turns.read("Weekly pump review\n\n" + LABELLED)
    assert (reading.turns[0].speaker, reading.turns[0].text) == (None, "Weekly pump review")
    assert [t.id for t in reading.turns] == ["T001", "T002", "T003", "T004", "T005"]
    assert reading.unplaced == 1


def test_names_as_labels_and_generic_labels_are_both_speakers():
    text = "Dana Reyes: Morning.\nSPEAKER_01: Morning.\nDana Reyes: Pump first.\nParticipant 3: Agreed.\n"
    reading = turns.read(text)
    assert reading.format == "labelled"
    assert [t.speaker for t in reading.turns] == ["Dana Reyes", "SPEAKER_01", "Dana Reyes", "Participant 3"]
    assert reading.speakers == 3


def test_plain_text_is_a_turn_a_paragraph():
    reading = turns.read(PLAIN)
    assert reading.format == "plain"
    assert [(t.id, t.speaker, t.time, t.text) for t in reading.turns] == [
        ("T001", None, None, "Morning all."),
        ("T002", None, None, "The pump is the first item. It carries on here."),
        ("T003", None, None, "Agenda: pump, valves.")]


def test_one_label_used_once_is_read_as_plain():
    assert turns.detect("Agenda: pump, valves.\n\nWe started late.\n\nThe seal is in.\n") == "plain"


def test_two_labels_never_repeated_are_read_as_plain():
    assert turns.detect("Agenda: pump.\nOutcome: valves next.\nthen a long run of words\nand more words\n") == "plain"


@pytest.mark.parametrize("text", ["", "   ", "\n\n\n", "﻿"])
def test_an_empty_transcript_has_no_turns(text):
    reading = turns.read(text)
    assert (reading.format, reading.turns, reading.unplaced, reading.speakers, reading.longest) == ("plain", [], 0, 0, 0)
    assert turns.numbered(reading.turns) == ""


def test_a_bom_and_windows_line_ends_change_nothing():
    unix = turns.parse(LABELLED)
    windows = turns.parse("﻿" + LABELLED.replace("\n", "\r\n"))
    assert windows == unix


@pytest.mark.parametrize("text", [TEAMS_VTT, ZOOM_VTT, NAMED_TIME, BRACKETED, LABELLED, LABELLED_TIMES, PLAIN])
def test_every_word_is_kept(text):
    """The turns' words, with their speakers and times put back, are the transcript's words: none lost, none changed, none
    added. (Their order is checked by the tests above, turn by turn.)"""
    reading = turns.read(text)
    times = reading.format != "vtt"  # a cue's timing line is dropped, its start kept as the turn's time
    got = " ".join(" ".join(x for x in (t.time if times else None, t.speaker, t.text) if x) for t in reading.turns)
    if reading.format == "vtt":
        text = re.sub(r"<v ([^>]+)>", lambda m: m.group(1) + " ", text)
        text = re.sub(r"<[^>]*>", "", text).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
        text = "\n".join(s for s in text.split("\n") if "-->" not in s and not re.fullmatch(r"WEBVTT|\d+|[\w-]+/\d+-\d+", s.strip()))

    def words(s: str) -> list[str]:
        return re.findall(r"[\w'’&<>.,?-]+", s.replace("[", " ").replace("]", " ").replace("(", " ").replace(")", " ")
                          .replace(":", " "))

    assert sorted(words(got)) == sorted(words(text))
    assert [w for w in words(got) if not re.fullmatch(r"[\d.:,]+", w)] != []


def test_reading_again_gives_the_same_ids_and_adding_a_turn_keeps_the_ones_before():
    once, again = turns.parse(LABELLED), turns.parse(LABELLED)
    assert once == again
    longer = turns.parse(LABELLED + "Speaker A: One more.\n")
    assert longer[:4] == once and longer[4].id == "T005"


def test_a_thousand_turns_number_past_999():
    reading = turns.read("\n\n".join(f"Line {n}." for n in range(1, 1001)))
    assert reading.format == "plain"
    assert [t.id for t in reading.turns[997:]] == ["T998", "T999", "T1000"]
    assert reading.turns[-1].text == "Line 1000."


def test_numbered_writes_a_block_a_turn():
    out = turns.numbered(turns.parse(LABELLED_TIMES))
    assert out == ("**T001** · Speaker 1 · 00:00:05\nMorning all.\n\n"
                   "**T002** · Speaker 2 · 00:00:09\nMorning.\n\n"
                   "**T003** · Speaker 1 · 00:00:15\nFirst item is the pump.\n")


def test_numbered_leaves_out_what_a_turn_has_not():
    out = turns.numbered([Turn("T001", None, None, "Morning all.", 1), Turn("T002", "Speaker A", None, "", 3)])
    assert out == "**T001**\nMorning all.\n\n**T002** · Speaker A\n"


def test_the_longest_turn_is_counted_in_characters():
    assert turns.read(LABELLED).longest == len("First item is the pump. It carries on here.")


# ---- turns-check ----
def test_turns_check_prints_counts_only_and_changes_nothing(tmp_path, capsys):
    file = tmp_path / "pump review.vtt"
    file.write_text(TEAMS_VTT, encoding="utf-8")
    before = sorted(p.name for p in tmp_path.iterdir())
    assert cli.main(["turns-check", str(file)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == ["Format: vtt", "Turns: 3", "Speakers: 2", "Lines outside any turn, kept: 0",
                                f"Longest turn: {len(turns.parse(TEAMS_VTT)[1].text)} characters"]
    for said in ("Dana", "Okafor", "pump", "seal", "00:00"):
        assert said not in out
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_turns_check_needs_no_data_root(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "resolve_data_root", lambda *_a: pytest.fail("turns-check looked for a data root"))
    file = tmp_path / "t.txt"
    file.write_bytes(("﻿" + NAMED_TIME).encode("utf-8"))
    assert cli.main(["turns-check", str(file)]) == 0
    assert "Format: named-time" in capsys.readouterr().out


def test_turns_check_reads_bad_bytes_without_failing(tmp_path, capsys):
    file = tmp_path / "t.txt"
    file.write_bytes(b"Speaker A: caf\xe9 at ten.\nSpeaker B: Fine.\nSpeaker A: Good.\n")
    assert cli.main(["turns-check", str(file)]) == 0
    assert "Format: labelled" in capsys.readouterr().out


def test_turns_check_says_when_it_cannot_read_the_file(tmp_path, capsys):
    assert cli.main(["turns-check", str(tmp_path / "missing.txt")]) == 1
    assert "Can't read" in capsys.readouterr().err


# ---- a summary noticed (release 5.298; the design workspace's meeting-guide-plan.md, MG17) ----
#: A made-up summary as a meeting tool's AI writes one: headings and their points, no one's turns.
ZOOM_SUMMARY = """Quick recap

The team went through the pump trip on line 2 and agreed on the seal kit.

Next steps

- Dana to send the seal findings by Friday.
- Sam to pull the work order history for P-204A.
- Isolate V-110 before the seal change.

Summary

Pump trip review
- The trip came after the strainer clogged.
- The seal kit ships Friday.
"""


def summary(text: str) -> bool:
    return turns.looks_like_summary(text, turns.read(text))


def test_a_summary_of_points_and_headings_reads_like_one():
    assert turns.read(ZOOM_SUMMARY).format == "plain" and turns.read(ZOOM_SUMMARY).speakers == 0
    assert summary(ZOOM_SUMMARY)
    assert summary("Actions\n1. The seal kit ships Friday.\n2) Sam pulls the history.\nA line of prose after them, long enough.\n")
    assert summary("## Decisions\n- The kit ships Friday, as agreed with the vendor.\n- Sam pulls the history today.\n")


#: Texts that a looser reading took for summaries (a separate review of 5.298): made-up words, no one's labels.
NAMES_OVER_TIMES = ("Dana Shore\n0:03\nMorning all, shall we start with the pump?\nSam Patel\n0:09\n"
                    "The seal went on Tuesday and held overnight.\nDana Shore\n0:15\nGood, then the strainer next.\n")
DICTATION = ("checked the pump this morning\nseal looks worn on the drive end\nSam to pull the work order history\n"
             "Vendor says Friday for the kit\ncall back after lunch\n")
SHORT_REPLIES = ("Did the seal hold overnight?\nYeah\nAnd the strainer was clean when you looked at it this morning?\n"
                 "Right\nGood, then we can close it out on Friday.\nOkay\nThanks\n")
DASHES = ("Did the seal hold overnight\n- Yeah it held\nAnd the strainer this morning\n- Clean when I looked\n"
          "Then we can close it out\n- Okay\n- Did the vendor call back?\n- Not yet\n")


def test_a_transcript_or_prose_doesnt_read_like_a_summary():
    from pathlib import Path

    debrief = (Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief" / "transcript.vtt").read_text(
        encoding="utf-8")
    for text in (debrief, TEAMS_VTT, ZOOM_VTT, LABELLED, LABELLED_TIMES, NAMED_TIME, BRACKETED, PLAIN, ""):
        assert not summary(text), text[:30]
    assert not summary("- a point\n- another\nSpeaker A: Morning all.\nSpeaker B: Morning.\nSpeaker A: Good.\n")  # labels
    for text in (NAMES_OVER_TIMES, DICTATION, SHORT_REPLIES, DASHES):  # each read as plain, with no speakers
        assert turns.read(text).speakers == 0 and not summary(text), text[:30]
    assert not summary("Decisions\nActions\nRisks\nNotes\n")  # headings alone
    assert not summary("- The kit ships Friday.\n- Sam pulls the history.\n- The vendor's report may slip.\n")  # points alone
    assert not summary(ZOOM_SUMMARY + "0:01\n0:02\n0:03\n")  # many time stamps: a transcript, whatever else it holds
    prose = "The seal was replaced on Tuesday, and the pump ran clean.\n\nWe're waiting on the vendor's report.\n"
    assert not summary(prose)
