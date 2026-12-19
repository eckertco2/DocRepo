"""Process with Copilot's steps, without Qt (release 5.297; the design workspace's ``docs/mods/meeting-guide-plan.md``, MG9
to MG11, MG18 and MG19): where a run is, read from its files each time (``meeting_guide.progress``), the agents' chat
commands from their prompt files' names, and the check's stamps. The made-up debrief in ``tests/fixtures/meetings/debrief``
as a meeting on the sample root, its agents' files dropped in a made-up Copilot's folder. Made-up people and words only."""
from __future__ import annotations

import os
import re
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import test_meeting_steps as steps
from test_meeting_steps import MEETING, NORMALIZE, PROPOSALS, RECORD, WHEN

from docrepo import agent_files, meeting_agents, meeting_check, meeting_clean, meeting_file, meeting_record, meeting_steps
from docrepo import meeting_guide as mg
from docrepo import meeting_prepare as mp
from docrepo import db, tagged, transcripts
from docrepo.config import Settings
from docrepo.meeting_pack import PackError
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, save_capture

TODAY = WHEN.date()
SHORT = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nThe seal kit ships Friday.\n"


@pytest.fixture
def w(data_root, fs, tmp_path):
    """The made-up debrief as ``test_meeting_steps`` makes it (V-110 on the tag list), and a made-up Copilot's folder."""
    conn = db.connect(fs, data_root)
    load_sample(conn)
    folder = tmp_path / "Copilot"
    folder.mkdir()
    world = steps.World(conn, data_root, fs, folder)
    tagged.add_label(conn, "V-110", steps.AT, "Isolation valve", aliases=["V110"])
    world.meeting = steps.debrief(world)
    yield world
    conn.close()


def at(path: Path, when: datetime) -> Path:
    os.utime(path, (when.timestamp(), when.timestamp()))
    return path


def prepare(w, transcript: str | None = None, tier: str | None = None) -> mp.Prepared:
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, tier, transcript, WHEN)
    for name in ("meeting.md", "notes.md"):  # the pack's files the guide reads the time of, at the test's clock
        if (mg.pack_path(w.root, w.meeting).parent / name).is_file():
            at(mg.pack_path(w.root, w.meeting).parent / name, WHEN)
    return done


def progress(w, settings: Settings | None = None) -> mg.Progress:
    return mg.progress(w.conn, w.root, settings or w.settings, w.model(), w.meeting, TODAY)


def states(p: mg.Progress) -> list[tuple[str, str]]:
    return [(s.kind, s.state) for s in p.steps]


def drop(w, kind: str, text: str, when: datetime) -> Path:
    return at(w.drop(kind, text), when)


def confirm(w, when: datetime) -> None:
    w.confirm()
    at(meeting_clean.confirmed_path(w.root, w.meeting), when)


def settle(w) -> None:
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, w.model(), w.meeting)
    choices = {k: replace(c, accepted=True if c.accepted is None else c.accepted)
               for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, choices, WHEN, [], run.known_turns())


# ---- progress through a run (MG9) ----
def test_a_run_from_nothing_to_settled(w):
    p = progress(w)
    assert p.pack is None and p.current.kind == mg.PREPARE
    assert states(p)[1:] == [(k, mg.WAITING) for k in mg.KINDS[1:]]

    prepare(w)
    p = progress(w)
    assert p.step(mg.PREPARE).done == "Prepared today, 09:00 · Full · transcript.md, 40 turns, 5 speakers"
    assert p.pack.source_words() == "Full record, from notes and transcript.md"
    assert p.current.kind == mg.NORMALIZE and p.current.line == "" and p.workspace_knows

    drop(w, "normalize.json", NORMALIZE, WHEN + timedelta(minutes=12))
    p = progress(w)
    assert p.step(mg.NORMALIZE).done == "Its file is in, 09:12: 5 speakers, 3 corrections, 2 questions."
    assert (p.current.kind, p.current.title) == (mg.SPEAKERS, "Speaker map ready")  # the owner's Confirm… (MG3 is 5.298's)
    assert p.current.file.usable and p.current.file.line.startswith("meeting-normalize proposes 5 speakers")

    confirm(w, WHEN + timedelta(minutes=20))
    p = progress(w)
    assert p.step(mg.SPEAKERS).done == "Confirmed in the Confirm window, 09:00: 2 speakers named, 3 corrections."
    assert p.current.kind == mg.EXTRACT and p.current.line == ""

    drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=31))
    p = progress(w)
    assert p.step(mg.EXTRACT).done == "Its extraction is in, 09:31. DocRepo doesn't read it: it's for meeting-reconcile."
    assert p.current.kind == mg.RECONCILE and p.current.file is None

    drop(w, "record.md", RECORD, WHEN + timedelta(minutes=44))
    drop(w, "proposals.json", PROPOSALS, WHEN + timedelta(minutes=44))
    p = progress(w)
    assert p.step(mg.RECONCILE).done == "The record and 14 proposals are in, 09:44."
    assert p.current.kind == mg.REVIEW and p.review.record.usable and p.review.proposals.usable and not p.review.kept
    assert mg.review_lines(p, TODAY) == [
        "Full, 9 sections, every item cited. The check found no problems.",
        "14 proposals: " + p.review.proposals.line.split(": ", 1)[1]]
    assert p.review.proposals.line.endswith(". Follow-ups your notes back start accepted.")

    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error
    p = progress(w)
    assert p.current.kind == mg.REVIEW and p.review.kept and p.review.record is None
    assert mg.review_lines(p, TODAY)[0].startswith("Kept ")

    settle(w)
    p = progress(w)
    assert p.current is None and p.finished
    done = p.step(mg.REVIEW).done
    assert re.fullmatch(r"Settled today, 09:00: .+ made(, \d+ spellings? added)?\. The record is marked reviewed\.", done)

    # A later run's record, beside the proposals settled before it: the review waits on Keep again, never Done (after a
    # separate review of 5.297), and Keep alone, as those proposals are settled.
    later = RECORD.replace("its flush line partly blocked", "its flush line half blocked")
    assert later != RECORD
    drop(w, "record.md", later, WHEN + timedelta(hours=2))
    p = progress(w)
    assert p.current.kind == mg.REVIEW and p.review.record is not None and p.review.settled and not p.finished


def test_copilots_folder_out_of_reach_reads_as_no_step_never_as_every_file_gone(w):
    """A share offline after Keep, the proposals not settled: not "Done" with "No proposals came with it" (after a
    separate review of 5.297)."""
    prepare(w)
    drop(w, "normalize.json", NORMALIZE, WHEN + timedelta(minutes=12))
    confirm(w, WHEN + timedelta(minutes=20))
    drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=31))
    drop(w, "record.md", RECORD, WHEN + timedelta(minutes=44))
    drop(w, "proposals.json", PROPOSALS, WHEN + timedelta(minutes=44))
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error
    gone = Settings(me="P001", copilot_folder=str(w.folder.parent / "Offline share"))
    p = progress(w, gone)
    assert p.folder and not p.reachable and p.current is None and not p.finished
    assert states(p) == [(mg.PREPARE, mg.DONE)] + [(k, mg.WAITING) for k in mg.KINDS[1:]]
    assert progress(w).current.kind == mg.REVIEW  # back again: where it was


def test_the_order_holds_an_extraction_or_record_older_than_what_it_read_waits_again(w):
    prepare(w)
    drop(w, "normalize.json", NORMALIZE, WHEN)
    confirm(w, WHEN + timedelta(minutes=20))
    drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=10))  # read the speaker map before it changed
    p = progress(w)
    assert p.current.kind == mg.EXTRACT
    assert p.current.line == "The speaker map changed after meeting-extract read it: send it again."
    drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=30))
    drop(w, "record.md", RECORD, WHEN + timedelta(minutes=25))  # older than the extraction
    p = progress(w)
    assert p.current.kind == mg.RECONCILE
    assert p.current.line == "The record in Copilot's folder is older than the extraction: send it again."
    assert [s.kind for s in p.shown()] == list(mg.KINDS)


def test_notes_only_has_prepare_reconcile_and_review(w):
    w.meeting = save_capture(w.conn, w.root, w.fs, w.settings, CaptureDraft(content=steps.NOTES, meeting=True,
                                                                             meeting_name="2026-12-11 Notes only"),
                             steps.AT).meeting
    prepare(w)
    p = progress(w)
    assert [s.kind for s in p.shown()] == [mg.PREPARE, mg.RECONCILE, mg.REVIEW]
    assert p.pack.mode == mg.NOTES_ONLY and p.step(mg.PREPARE).done.endswith("· Light · notes only")
    assert p.current.kind == mg.RECONCILE
    drop(w, "record.md", RECORD, WHEN - timedelta(hours=1))
    assert progress(w).current.line == "The record in Copilot's folder is older than the pack: send it again."
    drop(w, "record.md", RECORD, WHEN + timedelta(minutes=5))
    p = progress(w)
    # Newer than the pack, so read and checked: the debrief's record cites transcript turns a notes-only run hasn't got,
    # so the check refuses it, which is reconcile's caution (a record the check passes is the review, as in the run above).
    assert p.current.kind == mg.RECONCILE and p.current.file is not None and not p.current.file.usable
    # Notes edited and prepared again: ``write_pack_file`` writes only ``notes.md``, which is newer than the record.
    at(mg.pack_path(w.root, w.meeting).parent / "notes.md", WHEN + timedelta(minutes=10))
    assert progress(w).current.line == "The record in Copilot's folder is older than the pack: send it again."


def test_a_normalize_file_for_another_transcript_sends_the_run_back_to_normalize(w):
    transcripts.add_later(w.conn, w.root, w.fs, w.settings, w.meeting, SHORT, steps.AT + timedelta(hours=1))
    prepare(w, "transcript-2.md")
    drop(w, "normalize.json", NORMALIZE, WHEN)  # meeting-normalize's file names transcript.md
    p = progress(w)
    assert p.current.kind == mg.NORMALIZE
    assert p.current.line == ("meeting-normalize's file is for transcript.md; this run reads transcript-2.md. Have it "
                              "normalize this one.")


def test_preparing_again_with_another_transcript_waits_on_normalize_again(w):
    """MG18: the confirmation kept is of another transcript, so the steps from meeting-normalize wait again; the same
    transcript prepared again leaves the later steps as they were."""
    prepare(w)
    drop(w, "normalize.json", NORMALIZE, WHEN)
    confirm(w, WHEN + timedelta(minutes=20))
    prepare(w)
    assert progress(w).current.kind == mg.EXTRACT
    transcripts.add_later(w.conn, w.root, w.fs, w.settings, w.meeting, SHORT, steps.AT + timedelta(hours=1))
    prepare(w, "transcript-2.md")
    p = progress(w)
    assert p.current.kind == mg.NORMALIZE
    assert p.current.line == "The pack now reads transcript-2.md: meeting-normalize's turn again."


def test_copilots_folder_unset_leaves_the_agent_steps_waiting(w):
    prepare(w)
    unset = Settings(me="P001")
    p = progress(w, unset)
    assert not p.folder and p.current is None and not p.finished
    assert states(p) == [(mg.PREPARE, mg.DONE)] + [(k, mg.WAITING) for k in mg.KINDS[1:]]
    elsewhere = Settings(me="P001", copilot_folder=str(w.folder.parent / "Elsewhere"))
    assert not progress(w, elsewhere).workspace_knows  # set since the workspace was written: Prepare again (MG19)
    assert progress(w).workspace_knows


def test_a_normalize_file_that_cant_be_used_is_the_speaker_steps_caution(w):
    prepare(w)
    (w.folder / f"{w.meeting}-normalize.json").write_text(NORMALIZE.replace(MEETING, "T000999"), encoding="utf-8")
    p = progress(w)
    assert p.current.kind == mg.SPEAKERS and not p.current.file.usable
    assert p.current.title == "meeting-normalize's file can't be used" and p.current.file.codes == ("wrong-meeting",)
    assert p.step(mg.NORMALIZE).state == mg.DONE


def test_a_normalize_file_that_cant_be_read_is_the_speaker_steps_caution_too(w, monkeypatch):
    prepare(w)
    drop(w, "normalize.json", NORMALIZE, WHEN)

    def unread(*_a, **_k):
        raise PackError(f"{w.meeting}-normalize.json in Copilot's folder can't be read (Permission denied).")

    monkeypatch.setattr(meeting_check, "read_normalize", unread)
    p = progress(w)
    assert p.current.kind == mg.SPEAKERS and p.current.title == "meeting-normalize's file can't be read"
    assert not p.current.file.usable and "Permission denied" in p.current.file.line
    assert p.step(mg.NORMALIZE).done == "Its file is in."


def test_a_record_that_cant_be_kept_is_reconciles_caution(w):
    prepare(w)
    drop(w, "normalize.json", NORMALIZE, WHEN)
    confirm(w, WHEN + timedelta(minutes=20))
    drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=30))
    drop(w, "record.md", RECORD.replace("tier: full", "tier: huge"), WHEN + timedelta(minutes=40))
    p = progress(w)
    assert p.current.kind == mg.RECONCILE and p.current.title == "Meeting record can't be kept"
    assert p.current.file.codes == ("bad-field",)  # its quotes found in the clean transcript


def test_a_record_kept_with_the_agents_files_gone_counts_extract_and_reconcile_done(w):
    prepare(w)
    drop(w, "normalize.json", NORMALIZE, WHEN)
    confirm(w, WHEN + timedelta(minutes=20))
    drop(w, "record.md", RECORD, WHEN + timedelta(minutes=40))
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error
    (w.folder / f"{w.meeting}-record.md").unlink()
    for doc in meeting_record.records_of(w.model(), w.meeting):
        at(transcripts.path_of(w.root, w.meeting, doc.name), WHEN + timedelta(minutes=45))
    p = progress(w)
    assert p.finished and p.step(mg.REVIEW).done.startswith("Kept ") and p.step(mg.REVIEW).done.endswith(
        "No proposals came with it.")


# ---- the commands (MG11) ----
def test_each_command_is_its_prompt_files_name_and_the_meeting(w):
    agent_files.write(w.fs, w.root, str(w.folder))
    for agent, _description, _verb in meeting_agents.PROMPTS:
        text = (w.root / ".github" / "prompts" / f"{agent}.prompt.md").read_text(encoding="utf-8")
        name = re.search(r"^name: (.+)$", text, re.M).group(1).strip().strip("'\"")
        assert mg.command(agent, "T000123") == f"/{name} T000123"
    assert mg.AGENTS == {"normalize": "meeting-normalize", "extract": "meeting-extract", "reconcile": "meeting-reconcile"}
    with pytest.raises(ValueError):
        mg.command("meeting-email", "T000123")
    assert mg.fallback_words("meeting-normalize") == ("No /meeting-normalize in the chat? Pick the meeting-normalize agent "
                                                       "and send the meeting's ID.")


# ---- the check (MG10) ----
def test_stamps_change_when_a_files_size_or_time_does_and_only_then(w):
    prepare(w)
    first = mg.stamps(w.root, w.settings.copilot_folder, w.meeting)
    assert first == mg.stamps(w.root, w.settings.copilot_folder, w.meeting)
    assert first[0] == w.settings.copilot_folder and first[1] is None  # no normalize file yet
    path = drop(w, "normalize.json", NORMALIZE, WHEN)
    second = mg.stamps(w.root, w.settings.copilot_folder, w.meeting)
    assert second != first
    at(path, WHEN + timedelta(minutes=1))
    third = mg.stamps(w.root, w.settings.copilot_folder, w.meeting)
    assert third != second and third[1][1] == second[1][1]  # the time alone
    path.write_text(NORMALIZE.replace(MEETING, w.meeting) + " ", encoding="utf-8")
    at(path, WHEN + timedelta(minutes=1))
    assert mg.stamps(w.root, w.settings.copilot_folder, w.meeting)[1][1] == third[1][1] + 1  # the size alone
    assert mg.stamps(w.root, None, w.meeting)[0] == "" and len(mg.stamps(w.root, None, w.meeting)) == 3
    assert meeting_check.normalize_path(w.settings.copilot_folder, w.meeting) in mg.watched(w.root, w.settings.copilot_folder,
                                                                                            w.meeting)


def test_the_pack_read_from_meeting_md(w):
    assert mg.read_pack(w.root, w.meeting) is None and mg.pack_rows(w.root, w.meeting) == []
    prepare(w, tier="light")
    pack = mg.read_pack(w.root, w.meeting)
    assert (pack.tier, pack.mode, pack.transcript, pack.turns, pack.speakers) == ("light", "notes and transcript",
                                                                                  "transcript.md", 40, 5)
    assert pack.at == WHEN and pack.fingerprint != "none"
    assert [name for name, _ in mg.pack_rows(w.root, w.meeting)] == ["Record", "Run", "Transcript", "Notes"]
