"""Prepare for Copilot (release 5.287, stage I of meeting processing; the design workspace's
``docs/mods/meeting-prepare-plan.md``, decisions 1258 to 1261), without Qt: the transcripts to pick from, the tiers, the
pack written as ``kb meeting`` writes it, the result's counts and next step, and Open in VS Code through ``opener``. The
made-up debrief in ``tests/fixtures/meetings/debrief`` only; the opener faked, so nothing is started."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest
import test_meeting_steps as steps

from docrepo import agent_files, cli, db, meeting_check, meeting_clean, meeting_pack, meeting_record, meeting_steps, opener, tagged, tasks, transcripts
from docrepo.captures import read_content
from docrepo.detail import PageState, Pages
from docrepo import meeting_prepare as mp
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, save_capture

DEBRIEF = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief"
VTT = (DEBRIEF / "transcript.vtt").read_text(encoding="utf-8")
NOTES = (DEBRIEF / "notes.md").read_text(encoding="utf-8")
NORMALIZE = (DEBRIEF / "normalize-good.json").read_text(encoding="utf-8")
#: The meeting the fixture's files name, replaced by the meeting a test makes.
MEETING = "T000123"
NAME = "2026-12-10 Pump trip debrief"
AT = datetime(2026, 12, 10, 11, 5)
LATER = datetime(2026, 12, 10, 16, 20)
WHEN = datetime(2026, 12, 18, 9, 0)
TODAY = date(2026, 12, 18)
SETTINGS = Settings(me="P001", copilot_folder="C:/Copilot")
#: A short second transcript, with no speakers.
SHORT = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nThe seal kit ships Friday.\n"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    yield conn, data_root, fs
    conn.close()


def debrief(env, notes: str = NOTES, transcript: str | None = VTT) -> str:
    conn, root, fs = env
    draft = CaptureDraft(content=notes, meeting=True, meeting_name=NAME, transcript=transcript or "")
    meeting = save_capture(conn, root, fs, SETTINGS, draft, AT).meeting
    for name in ("transcript.md",):
        path = transcripts.path_of(root, meeting, name)
        if path.exists():
            os.utime(path, (AT.timestamp(), AT.timestamp()))
    return meeting


def add_short(env, meeting: str) -> None:
    conn, root, fs = env
    transcripts.add_later(conn, root, fs, SETTINGS, meeting, SHORT, LATER)
    path = transcripts.path_of(root, meeting, "transcript-2.md")
    os.utime(path, (LATER.timestamp(), LATER.timestamp()))


def confirm(env, meeting: str) -> None:
    """The good normalize file confirmed as proposed for the meeting's first transcript, kept as the command keeps it."""
    _, root, fs = env
    conn = db.connect_read_only(root)
    conn.row_factory = sqlite3.Row
    try:
        model = Model(conn)
        said = meeting_pack.read_transcript(root, meeting, meeting_pack.choose_transcript(model, meeting, "transcript.md"))
        report = meeting_check.check_normalize(NORMALIZE.replace(MEETING, meeting), meeting, said.name, said.reading,
                                               model.people)
        choices = replace(meeting_clean.as_proposed(report), answers={})
        meeting_clean.write_confirmed(fs, root, meeting_clean.confirmed(report.normalize, choices, said.fingerprint, AT))
    finally:
        conn.close()


def normalize_waits(settings: Settings, meeting: str) -> None:
    """meeting-normalize's file for the meeting's first transcript, left in Copilot's folder, as it is after a confirmation."""
    path = meeting_check.normalize_path(settings.copilot_folder, meeting)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(NORMALIZE.replace(MEETING, meeting), encoding="utf-8")


def empty_meeting(env) -> str:
    """A meeting with no notes and no transcript."""
    conn = env[0]
    meeting = tasks.create_task(conn, SETTINGS, title="2026-12-11 Seal kit call", at=AT, created_by="test", meeting=True)
    conn.commit()
    m = Model(conn)
    assert m.tasks[meeting].meeting and not mp.has_notes(m, meeting) and not transcripts.meeting_transcripts(m, meeting)
    return meeting


def db_digest(root: Path) -> str:
    h = hashlib.sha256()
    for name in ("docs.db", "docs.db-wal"):
        path = root / "System" / name if (root / "System" / name).exists() else root / name
        if path.exists():
            h.update(path.read_bytes())
    return h.hexdigest()


# ---- the picks ----
def test_the_transcripts_are_newest_first_with_their_counts_and_when_each_was_added(env):
    """Decision 1259: a card each, newest first, the newest marked; turns and speakers as the pack reads them."""
    conn, root, _ = env
    meeting = debrief(env)
    add_short(env, meeting)
    found = mp.choices(Model(conn), root, meeting)
    assert [c.name for c in found] == ["transcript-2.md", "transcript.md"]
    newest, first = found
    assert (newest.turns, newest.speakers, newest.newest, newest.marks()) == (1, 0, True, "· the newest")
    assert newest.line(TODAY) == "1 turn, no speakers · added Thu 10 Dec, 16:20"
    assert (first.turns, first.speakers, first.newest, first.marks()) == (40, 5, False, "")
    assert first.line(TODAY) == "40 turns, 5 speakers · added Thu 10 Dec, 11:05"


def test_a_transcript_that_cant_be_read_is_listed_and_one_confirmed_is_marked(env):
    conn, root, fs = env
    meeting = debrief(env)
    confirm(env, meeting)
    add_short(env, meeting)
    (root / "Tasks" / meeting / "Files" / "transcript-2.md").unlink()
    found = mp.choices(Model(conn), root, meeting)
    assert found[0].turns is None and found[0].line(TODAY).startswith("can't be read")
    assert found[1].confirmed and found[1].marks() == "· confirmed"


def test_a_transcript_edited_since_its_confirmation_isnt_marked_confirmed(env):
    """The mark is the confirmation's own check, the transcript's fingerprint, not its name alone."""
    conn, root, _ = env
    meeting = debrief(env)
    confirm(env, meeting)
    assert mp.choices(Model(conn), root, meeting)[0].confirmed
    path = transcripts.path_of(root, meeting, "transcript.md")
    path.write_text(path.read_text(encoding="utf-8") + "\n00:09:59.000 --> 00:10:01.000\nOne more line.\n", encoding="utf-8")
    edited = mp.choices(Model(conn), root, meeting)[0]
    assert edited.name == "transcript.md" and not edited.confirmed and edited.marks() == "· the newest"


def test_the_default_is_the_transcript_kb_meeting_reads(env):
    """Decision 1259 read with 1359: the transcript picked at first is the one a plain ``kb meeting`` reads
    (``meeting_pack.run_transcript``): the newest, or the one the owner confirmed while the meeting has it."""
    conn, root, _ = env
    meeting = debrief(env)
    add_short(env, meeting)
    found = mp.choices(Model(conn), root, meeting)
    assert [c.default for c in found] == [True, False]
    confirm(env, meeting)
    found = mp.choices(Model(conn), root, meeting)
    assert [c.name for c in found if c.default] == ["transcript.md"] == [c.name for c in found if c.confirmed]
    assert found[0].newest and not found[0].default
    assert meeting_pack.run_transcript(Model(conn), root, meeting).name == "transcript.md"


def test_the_tiers_say_what_the_record_holds_and_full_is_the_default_with_a_transcript():
    """Decision 1260, as ``build`` picks (1028)."""
    assert (mp.default_tier(True), mp.default_tier(False)) == ("full", "light")
    assert "Background" in mp.TIER_WORDS["full"] and "Findings" in mp.TIER_WORDS["full"]
    assert "Findings" not in mp.TIER_WORDS["light"] and mp.TIER_WORDS["light"].startswith("Abstract, Decisions and leanings")
    assert mp.TIER_DEFAULT == {"full": "the default with a transcript", "light": "the default without one"}


def test_notes_are_the_packs_notes(env):
    conn, _, _ = env
    with_notes, transcript_only = debrief(env), debrief(env, notes="")
    m = Model(conn)
    assert mp.has_notes(m, with_notes) and not mp.has_notes(m, transcript_only)


# ---- Prepare ----
def test_prepare_writes_the_pack_as_kb_meeting_does_with_the_picks_and_leaves_docs_db_as_it_was(env):
    """Decision 1019: the transcript and the tier picked, docs.db read-only."""
    _, root, fs = env
    meeting = debrief(env)
    add_short(env, meeting)
    before = db_digest(root)
    done = mp.prepare(root, SETTINGS, fs, meeting, "light", "transcript.md", WHEN)
    assert db_digest(root) == before
    pack = done.pack
    assert pack.folder == root / "System" / "Agent" / "meetings" / meeting
    assert (pack.tier, pack.transcript, pack.mode) == ("light", "transcript.md", meeting_pack.BOTH)
    assert (pack.folder / "transcript_numbered.md").is_file() and agent_files.workspace_file(root).is_file()
    assert done.rows == [("Record", "Light, from notes and transcript"),
                         ("Transcript", "transcript.md, read as vtt: 40 turns, 5 speakers"),
                         ("Notes", "1 block. Attendees: 4, 3 in People, from the notes' Attendees line"),
                         ("Vocabulary", f"{pack.vocabulary} rows, 0 from Config\\vocabulary.md, made it. People: {pack.people}")]
    again = mp.prepare(root, SETTINGS, fs, meeting, "light", "transcript.md", WHEN)  # rewritten in place
    assert again.pack.written == [] and again.rows[3][1].endswith(f"from Config\\vocabulary.md. People: {pack.people}")


def test_the_transcript_named_is_read_even_when_another_is_confirmed(env):
    """The dialog always names the transcript, so the pack reads the one picked, not the confirmed one a plain run would
    read (decision 1359), and says the confirmation is of another."""
    _, root, fs = env
    meeting = debrief(env)
    confirm(env, meeting)
    add_short(env, meeting)
    done = mp.prepare(root, SETTINGS, fs, meeting, None, "transcript-2.md", WHEN)
    assert done.pack.transcript == "transcript-2.md" and done.pack.newer is None and done.pack.tier == "full"
    assert done.remarks == ["Your confirmation is of transcript.md, not transcript-2.md: have meeting-normalize normalize "
                            "this one, then confirm it."]
    kept = mp.prepare(root, SETTINGS, fs, meeting, None, "transcript.md", WHEN)
    assert [r for r in kept.remarks if r.startswith("Clean transcript: ")]


def test_after_a_confirmation_the_next_step_never_undoes_the_pick(env, tmp_path):
    """transcript.md confirmed, its normalize file still in Copilot's folder, then transcript-2.md added. The default pick
    is the confirmed one, whose next step goes on to meeting-extract; transcript-2.md picked, the next step is to normalize
    it, never to confirm the waiting file, which is transcript.md's and would move the pack back."""
    conn, root, fs = env
    settings = Settings(me="P001", copilot_folder=str(tmp_path / "Copilot"))
    meeting = debrief(env)
    normalize_waits(settings, meeting)
    confirm(env, meeting)
    add_short(env, meeting)
    default = next(c.name for c in mp.choices(Model(conn), root, meeting) if c.default)
    assert default == "transcript.md"
    kept = mp.prepare(root, settings, fs, meeting, None, default, WHEN)
    assert not kept.pack.normalize_waiting and kept.next_step.startswith(f"Next: in a new chat, /meeting-extract {meeting}")
    other = mp.prepare(root, settings, fs, meeting, None, "transcript-2.md", WHEN)
    assert other.pack.transcript == "transcript-2.md" and not other.pack.normalize_waiting
    assert "--confirm-as-proposed" not in other.next_step
    assert other.next_step == (f"Next: in VS Code, open {agent_files.workspace_file(root)}, and in a new chat, "
                               f"/meeting-normalize {meeting} (or pick the meeting-normalize agent).")
    assert cli._meeting_next(other.pack, settings) == other.next_step  # kb meeting --transcript transcript-2.md says it too


def test_a_normalize_file_for_the_transcript_picked_still_waits(env, tmp_path):
    """The waiting file names the transcript read, with no confirmation kept: the next step is to confirm it, as before,
    on the meeting's bar since release 5.292 (MG15). One for another transcript still isn't offered."""
    _, root, fs = env
    settings = Settings(me="P001", copilot_folder=str(tmp_path / "Copilot"))
    meeting = debrief(env)
    normalize_waits(settings, meeting)
    add_short(env, meeting)
    done = mp.prepare(root, settings, fs, meeting, None, "transcript.md", WHEN)
    assert done.pack.normalize_waiting and done.next_step == mp.ON_THE_BAR["confirm"]
    other = mp.prepare(root, settings, fs, meeting, None, "transcript-2.md", WHEN)
    assert not other.pack.normalize_waiting and f"/meeting-normalize {meeting}" in other.next_step
    assert "Confirm" not in other.next_step and other.next_step == cli._meeting_next(other.pack, settings)


def test_notes_only_and_transcript_only(env):
    _, root, fs = env
    notes_only = mp.prepare(root, SETTINGS, fs, debrief(env, transcript=None), None, None, WHEN)
    assert notes_only.pack.tier == "light" and notes_only.rows[:2] == [("Record", "Light, from the notes only"), ("Transcript", "None")]
    assert "/meeting-reconcile" in notes_only.next_step
    said_only = mp.prepare(root, SETTINGS, fs, debrief(env, notes=""), None, "transcript.md", WHEN)
    assert said_only.pack.tier == "full" and said_only.rows[0] == ("Record", "Full, from the transcript only")
    assert said_only.rows[2][1].startswith("None. Attendees: ")


def test_a_meeting_with_nothing_and_a_transcript_it_hasnt_got_are_refused(env):
    conn, root, fs = env
    meeting = debrief(env)
    with pytest.raises(meeting_pack.PackError, match="has no transcript named transcript-9.md"):
        mp.prepare(root, SETTINGS, fs, meeting, None, "transcript-9.md", WHEN)
    empty = empty_meeting(env)
    with pytest.raises(meeting_pack.PackError, match="has no notes and no transcript: there's nothing to prepare"):
        mp.prepare(root, SETTINGS, fs, empty, None, None, WHEN)
    assert not (root / "System" / "Agent" / "meetings" / empty).exists()


def test_only_a_meeting_has_the_link_and_is_prepared(sample_root):
    """Decision 1258, "nowhere else": the Summary section shows on any task with a summary or transcript (the sample's
    T000001 has a summary), but Prepare for Copilot… only on a meeting's; and a task that isn't a meeting is refused."""
    conn, root, fs = env = sample_root
    meeting = debrief(env)
    m = Model(conn)
    pages = Pages(m, TODAY, lambda cid: read_content(root, m.captures[cid]))
    shown = {tid for tid in m.tasks if "prepare:" in pages.task_parts(tid, PageState()).get("summary_summary", "")}
    assert not m.tasks["T000001"].meeting and "summary_summary" in pages.task_parts("T000001", PageState())
    assert meeting in shown and all(m.tasks[tid].meeting for tid in shown), shown
    with pytest.raises(meeting_pack.PackError, match="^T000001 isn't a meeting: Prepare for Copilot is for a meeting's notes"):
        mp.prepare(root, SETTINGS, fs, "T000001", None, None, WHEN)
    assert not (root / "System" / "Agent" / "meetings" / "T000001").exists()


# ---- the next step: the command's own words ----
def test_the_next_step_is_kb_meetings_own(env):
    """Decision 1261: ``cli._meeting_next``, shared, not copied; with no Copilot's folder, its words saying to set it."""
    _, root, fs = env
    meeting = debrief(env)
    done = mp.prepare(root, SETTINGS, fs, meeting, None, None, WHEN)
    assert done.next_step == cli._meeting_next(done.pack, SETTINGS)
    assert done.next_step.startswith(f"Next: in VS Code, open {agent_files.workspace_file(root)}, and in a new chat, "
                                      f"/meeting-normalize {meeting}")
    unset = mp.prepare(root, Settings(me="P001"), fs, meeting, None, None, WHEN)
    assert unset.next_step.startswith("Copilot's folder isn't set in Settings") and unset.pack.folder.is_dir()


def test_the_workspace_is_named_in_one_place(env, monkeypatch):
    """5.288 moves the agents to the data root's workspace (decision 1406): ``agent_files.workspace_file`` names it for
    the command's next step and Open in VS Code alike, and Prepare writes it, as ``kb meeting`` does."""
    _, root, fs = env
    assert agent_files.workspace_file(root) == root / "DocRepo.code-workspace"
    done = mp.prepare(root, SETTINGS, fs, debrief(env), None, None, WHEN)
    monkeypatch.setattr(agent_files, "workspace_file", lambda data_root: data_root / "Elsewhere.code-workspace")
    assert f"open {root / 'Elsewhere.code-workspace'}," in mp.next_step(done.pack, SETTINGS)


# ---- the next step on the meeting's bar (release 5.292, the small fixes, MG15) ----
@pytest.fixture
def world(data_root, fs, tmp_path):
    """The made-up debrief as ``test_meeting_steps`` makes it (V-110 on the tag list), its agents' files dropped in a
    made-up Copilot's folder."""
    conn = db.connect(fs, data_root)
    load_sample(conn)
    folder = tmp_path / "Copilot"
    folder.mkdir()
    w = steps.World(conn, data_root, fs, folder)
    tagged.add_label(conn, "V-110", steps.AT, "Isolation valve", aliases=["V110"])
    w.meeting = steps.debrief(w)
    yield w
    conn.close()


def test_a_step_waiting_is_named_by_the_bars_button_and_kb_meetings_own_line_is_unchanged(world):
    """With a normalize file waiting, the next step is Confirm on the meeting's bar, not ``kb meeting``; with a record
    waiting, Keep; once it's kept, Settle. Each is the step the bar shows (``meeting_steps.waiting``). The line
    ``kb meeting`` prints in a terminal (``cli._meeting_next``) is as it was."""
    w = world
    w.drop("normalize.json", steps.NORMALIZE)
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    assert (w.step().kind, w.step().title) == ("confirm", "Speaker map ready")
    assert done.next_step == ("Next: press Confirm on the meeting's bar, on its page or in its work window. It checks the "
                              "file first.")
    assert "kb meeting" not in done.next_step and "--confirm-as-proposed" not in done.next_step
    assert cli._meeting_next(done.pack, w.settings) == (
        f"Next: confirm meeting-normalize's file with kb meeting {w.meeting} --confirm-as-proposed, which checks it first.")

    w.drop("record.md", steps.RECORD)
    w.confirm()
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    assert (w.step().kind, w.step().usable, w.step().title) == ("keep", True, "Meeting record ready")
    assert done.next_step == "Next: press Keep on the meeting's bar, then Settle."
    assert "meeting-keep" not in done.next_step
    assert cli._meeting_next(done.pack, w.settings) == f"Next: keep the record with meeting-keep {w.meeting}, which checks it first."

    w.drop("proposals.json", steps.PROPOSALS)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, steps.WHEN).error
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    assert (w.step().kind, w.step().usable) == ("settle", True)
    assert done.next_step == "Next: press Settle on the meeting's bar."
    assert cli._meeting_next(done.pack, w.settings) == f"Next: keep the record with meeting-keep {w.meeting}, which checks it first."


def test_a_file_the_bar_cant_use_is_said_in_the_bars_words(world):
    """A normalize file the check refuses whole: the bar's title and line, which say to have the agent write it again,
    never a command that would refuse it too."""
    w = world
    w.drop("normalize.json", "not json at all")
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    step = w.step()
    assert not step.usable and done.next_step == f"{step.title}. {step.line}"
    assert done.next_step.startswith("meeting-normalize's file can't be used. It isn't a file DocRepo can read. Have "
                                     "meeting-normalize write it again")
    assert "kb meeting" not in done.next_step


def test_nothing_waiting_keeps_the_commands_words_and_a_step_that_cant_be_found_is_the_bars_caution(world, monkeypatch,
                                                                                                    caplog):
    """No agent's file in Copilot's folder: docs.db isn't read for a step, and the next step is ``kb meeting``'s. A step
    that can't be found is logged, and Prepare says what the bar says, never a command that may fail as it did."""
    w = world
    looked: list[str] = []
    real = meeting_steps.waiting
    monkeypatch.setattr(meeting_steps, "waiting", lambda *a, **k: looked.append(a[4]) or real(*a, **k))
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    assert looked == [] and done.next_step == cli._meeting_next(done.pack, w.settings)
    assert done.next_step.startswith("Next: in VS Code, open ")

    def broken(*_a, **_k):
        raise KeyError("made up")
    monkeypatch.setattr(meeting_steps, "waiting", broken)
    w.drop("normalize.json", steps.NORMALIZE)
    with caplog.at_level("ERROR", logger="docrepo.meeting_prepare"):
        done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    assert done.next_step == "This meeting's files couldn't be read. DocRepo's log says why."
    assert "kb meeting" not in done.next_step
    assert f"the step waiting for {w.meeting} couldn't be found" in caplog.text


def test_a_record_kept_with_no_proposals_waiting_names_no_command(world):
    """meeting-reconcile's record still in Copilot's folder but kept, and no proposals to settle: nothing waits on the
    owner, so the next step names no command (``kb meeting`` would say meeting-keep, which has nothing left to do)."""
    w = world
    w.drop("normalize.json", steps.NORMALIZE)
    w.drop("record.md", steps.RECORD)
    w.confirm()
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, steps.WHEN).error
    assert w.step() is None
    done = mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, WHEN)
    assert done.pack.record_waiting and done.next_step == mp.NOTHING_WAITS
    assert done.next_step == "Nothing waits on you: this meeting's record is kept, and it has no proposals left to settle."
    assert "meeting-keep" in cli._meeting_next(done.pack, w.settings)  # the command's own line, as it was


def test_a_speaker_map_for_another_transcript_gives_the_transcript_reads_step_whatever_else_waits(env, tmp_path):
    """A normalize file for the meeting's first transcript and a record waiting, the second transcript prepared: the step
    is to normalize the one read, not Confirm (which would move the pack back) and not meeting-keep."""
    _, root, fs = env
    settings = Settings(me="P001", copilot_folder=str(tmp_path / "Copilot"))
    meeting = debrief(env)
    normalize_waits(settings, meeting)
    meeting_record.record_path(settings.copilot_folder, meeting).write_text(
        steps.RECORD.replace(steps.MEETING, meeting), encoding="utf-8")
    add_short(env, meeting)
    done = mp.prepare(root, settings, fs, meeting, None, "transcript-2.md", WHEN)
    assert not done.pack.normalize_waiting and done.pack.record_waiting
    assert f"/meeting-normalize {meeting}" in done.next_step
    assert "Confirm" not in done.next_step and "meeting-keep" not in done.next_step


# ---- Open in VS Code ----
def test_open_in_vs_code_hands_windows_the_workspace_and_only_that(env):
    """Decision 1261, through ``opener.start_workspace``: DocRepo's own generated file, when it's there."""
    _, root, fs = env
    started: list[str] = []
    assert opener.start_workspace(root, started.append) == f"DocRepo.code-workspace isn't in {root}: prepare the meeting first."
    assert started == []
    mp.prepare(root, SETTINGS, fs, debrief(env), None, None, WHEN)
    assert opener.start_workspace(root, started.append) is None
    assert started == [str(root / "DocRepo.code-workspace")]


def test_open_in_vs_code_says_what_windows_refused(env):
    _, root, fs = env
    mp.prepare(root, SETTINGS, fs, debrief(env), None, None, WHEN)

    def refuse(path: str) -> None:
        raise OSError("no association")

    assert opener.start_workspace(root, refuse) == ("Windows has no program for DocRepo.code-workspace (OSError). Open it "
                                                    "from VS Code: File, Open Workspace from File….")


def test_open_in_vs_code_opens_nothing_that_isnt_a_workspace(env, monkeypatch):
    _, root, fs = env
    mp.prepare(root, SETTINGS, fs, debrief(env), None, None, WHEN)
    monkeypatch.setattr(agent_files, "workspace_file", lambda data_root: data_root / "Config" / "settings.json")
    started: list[str] = []
    assert opener.start_workspace(root, started.append) == "settings.json isn't a VS Code workspace."
    assert started == []
