"""What a meeting's run waits on and what Confirm and Keep do, without Qt (release 5.286, stage E of meeting processing; the
design workspace's ``docs/mods/meeting-confirm-plan.md``, decisions 1262, 1263 and 1266 to 1282). The made-up debrief in
``tests/fixtures/meetings/debrief`` as a meeting on the sample root, its agents' files dropped in a made-up Copilot's
folder. Made-up people and words only."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from docrepo import db, meeting_check, meeting_clean, meeting_file, meeting_pack, meeting_record, meeting_steps, tagged, transcripts
from docrepo import vocabulary
from docrepo.cli import main
from docrepo.config import Settings, init_data_root
from docrepo.meeting_clean import Named
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, save_capture

DEBRIEF = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief"
MEETING = "T000123"
VTT = (DEBRIEF / "transcript.vtt").read_text(encoding="utf-8")
NORMALIZE = (DEBRIEF / "normalize-good.json").read_text(encoding="utf-8")
NOTES = (DEBRIEF / "notes.md").read_text(encoding="utf-8")
RECORD = (DEBRIEF / "record-good.md").read_text(encoding="utf-8")
AT = datetime(2026, 12, 10, 16, 0)
WHEN = datetime(2026, 12, 15, 9, 0)


class World:
    def __init__(self, conn, root: Path, fs, folder: Path) -> None:
        self.conn, self.root, self.fs, self.folder = conn, root, fs, folder
        self.settings = Settings(me="P001", copilot_folder=str(folder))
        self.meeting = ""

    def model(self) -> Model:
        return Model(self.conn)

    def drop(self, kind: str, text: str) -> Path:
        """An agent's file for the meeting, written into Copilot's folder (as the agent writes it)."""
        path = self.folder / f"{self.meeting}-{kind}"
        path.write_text(text.replace(MEETING, self.meeting), encoding="utf-8")
        return path

    def step(self) -> meeting_steps.Step | None:
        return meeting_steps.waiting(self.conn, self.root, self.settings, self.model(), self.meeting)

    def run(self) -> meeting_steps.NormalizeRun:
        run = meeting_steps.read_run(self.conn, self.root, self.settings, self.model(), self.meeting)
        assert run is not None
        return run

    def confirm(self, choices=None, spelled=None) -> meeting_steps.Confirmation:
        run = self.run()
        choices = choices if choices is not None else meeting_clean.starting(run.report)
        if spelled is None:
            spelled = meeting_steps.spellings(run, self.model(), tagged.read_labels(self.conn), choices.corrections,
                                              vocabulary.read(self.root))
        return meeting_steps.confirm(self.conn, self.root, self.fs, self.settings, run, choices, spelled, WHEN)


@pytest.fixture
def w(data_root, fs, tmp_path):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    folder = tmp_path / "Copilot"
    folder.mkdir()
    world = World(conn, data_root, fs, folder)
    tagged.add_label(conn, "V-110", AT, "Isolation valve", aliases=["V110"])
    world.meeting = debrief(world)
    yield world
    conn.close()


def debrief(w: World, summary: str = "") -> str:
    draft = CaptureDraft(content=NOTES, meeting=True, meeting_name="2026-12-10 Pump trip debrief", transcript=VTT,
                         summary=summary)
    return save_capture(w.conn, w.root, w.fs, w.settings, draft, AT).meeting


def edited(edit) -> str:
    data = json.loads(NORMALIZE)
    edit(data)
    return json.dumps(data, indent=2)


# ---- the bar's steps ----
def test_nothing_waiting_is_no_bar(w):
    assert w.step() is None
    assert meeting_steps.waiting(w.conn, w.root, Settings(me="P001"), w.model(), w.meeting) is None  # no Copilot's folder
    assert meeting_steps.waiting(w.conn, w.root, w.settings, w.model(), "T999999") is None


def test_a_normalize_file_waits_to_be_confirmed_and_the_bar_says_what_it_proposes(w):
    w.drop("normalize.json", NORMALIZE)
    step = w.step()
    assert (step.kind, step.usable, step.title) == ("confirm", True, "Speaker map ready")
    assert step.line == ("meeting-normalize proposes 5 speakers, 3 corrections and 2 questions for transcript.md. "
                         "The check found no problems.")


def test_a_file_refused_whole_says_it_cant_be_used_and_why(w):
    w.drop("normalize.json", NORMALIZE.replace(MEETING, "T000999"))
    path = w.folder / f"{w.meeting}-normalize.json"
    path.write_text(NORMALIZE.replace(MEETING, "T000999"), encoding="utf-8")
    step = w.step()
    assert (step.kind, step.usable, step.codes) == ("confirm", False, ("wrong-meeting",))
    assert step.title == "meeting-normalize's file can't be used"
    assert step.line.startswith("It was written for another meeting. Have meeting-normalize write it again")


def test_an_item_stopped_is_counted_and_the_file_can_still_be_confirmed(w):
    def edit(d):
        d["corrections"][0]["turn"] = "T031"
    w.drop("normalize.json", edited(edit))
    step = w.step()
    assert step.usable and step.line.endswith("2 corrections and 2 questions for transcript.md. The check stopped 1 item.")
    assert meeting_steps.check_words(w.run().report, window=True) == "The check stopped 1 item, listed last."


def test_confirm_then_keep_then_nothing(w):
    w.drop("normalize.json", NORMALIZE)
    w.drop("record.md", RECORD)
    assert w.step().kind == "confirm"  # the first step waiting (decision 1262)
    done = w.confirm()
    assert done.problems == [] and done.pack is not None and done.pack.clean == "made"
    step = w.step()
    assert (step.kind, step.usable, step.title) == ("keep", True, "Meeting record ready")
    assert step.line == ("Full, 9 sections, every item cited. The check found no problems. Keep saves it on the meeting, "
                         "marked AI.")
    out = meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN)
    assert not out.error and out.kept.summary == "set" and out.kept.name == "record.md"
    assert out.words == ("Kept record.md on the meeting, described Meeting record (AI, unreviewed). Its abstract is the "
                         "meeting's Summary now.")
    assert w.step() is None


def test_the_agents_last_words_name_process_with_copilot(w):
    """Release 5.297 (the guide plan's 4a): meeting-normalize's and meeting-reconcile's last words send the owner back to
    Process with Copilot, which moves on by itself, and name what's done there; neither names a terminal or a bar."""
    from docrepo import meeting_agents

    def last(text: str) -> str:
        return " ".join(text.rsplit("When you finish", 1)[1].split())
    for text in (meeting_agents.NORMALIZE, meeting_agents.RECONCILE):
        assert "back in DocRepo, Process with Copilot sees" in last(text) and "or press F5 there" in last(text)
    assert "Confirm the speaker map there" in last(meeting_agents.NORMALIZE)
    assert "Keep and settle them there" in last(meeting_agents.RECONCILE)
    assert "in a terminal" not in last(meeting_agents.NORMALIZE) + last(meeting_agents.RECONCILE)
    assert "bar" not in (last(meeting_agents.NORMALIZE) + " " + last(meeting_agents.RECONCILE)).split()


def test_a_file_written_again_waits_again_and_a_confirmation_before_5_286_counts_while_its_transcript_is_the_same(w):
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    assert w.step() is None
    w.drop("normalize.json", NORMALIZE.replace("Chairs the meeting", "Chairs it"))  # meeting-normalize ran again
    assert w.step().kind == "confirm"
    kept = meeting_clean.read_confirmed(w.root, w.meeting)
    meeting_clean.write_confirmed(w.fs, w.root, replace(kept, source=""))  # as --confirm-as-proposed kept it before 5.286
    assert w.step() is None


def test_a_record_with_a_problem_cant_be_kept_and_one_kept_already_doesnt_wait(w):
    w.drop("record.md", RECORD.replace("tier: full", "tier: huge"))
    step = w.step()
    assert (step.kind, step.usable, step.title) == ("keep", False, "Meeting record can't be kept")
    assert step.codes == ("bad-field", "quote-not-found") and "Have meeting-reconcile write it again" in step.line
    out = meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN)
    assert out.error and out.kept is None and "bad-field" in out.words
    w.drop("record.md", "Not a record at all.")
    assert w.step().codes == ("not-a-record",)


def test_keep_with_a_summary_already_leaves_it_and_replace_changes_only_the_summary(w):
    w.meeting = debrief(w, summary="A pasted summary of the debrief.")
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("record.md", RECORD)
    out = meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN)
    assert out.kept.summary == "left" and not out.error
    again = meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN, meeting_record.REPLACE)
    assert (again.kept.already, again.kept.summary) == (True, "replaced")
    assert again.words.startswith("That record is kept already, as record.md. Its abstract is the meeting's Summary now")
    assert [x.name for x in meeting_record.records_of(w.model(), w.meeting)] == ["record.md"]


# ---- what Confirm starts with and writes ----
def test_the_window_starts_as_proposed_with_a_changed_number_or_unit_unticked(w):
    def edit(d):
        d["corrections"].append({"turn": "T009", "original": "9 psig", "corrected": "9 barg", "basis": "notes"})
        d["corrections"].append({"turn": "T009", "original": "about 9", "corrected": "about 0.6", "basis": "inference"})
    w.drop("normalize.json", edited(edit))
    report = w.run().report
    assert [(f.kind, f.where) for f in report.warnings] == [("unit-changed", "corrections[3]"),
                                                              ("number-changed", "corrections[4]")]
    start = meeting_clean.starting(report)
    assert start.corrections == [0, 1, 2] and meeting_clean.as_proposed(report).corrections == [0, 1, 2, 3, 4]
    assert start.speakers == meeting_clean.as_proposed(report).speakers and start.degraded_from == "T037"


def test_the_spellings_to_add_are_the_ticked_corrections_the_vocabulary_hasnt_got(w):
    w.drop("normalize.json", NORMALIZE)
    run, labels = w.run(), tagged.read_labels(w.conn)
    found = meeting_steps.spellings(run, w.model(), labels, [0, 1, 2], vocabulary.read(w.root))
    assert [(s.index, s.term, s.kind, s.heard, s.on_row) for s in found] == [
        (0, "V-110", "tag", "vee one ten", False), (1, "P-204A", "tag", "pea 204 eh", False),
        (2, "packing", "", "backing", False)]
    assert [s.index for s in meeting_steps.spellings(run, w.model(), labels, [1], vocabulary.read(w.root))] == [1]
    vocabulary.add(w.fs, w.root, vocabulary.Entry("V-110", "tag", [], ["vee one ten"]))  # heard so already
    vocabulary.add(w.fs, w.root, vocabulary.Entry("P-204A", "tag"))
    run = w.run()
    found = meeting_steps.spellings(run, w.model(), labels, [0, 1, 2], vocabulary.read(w.root))
    assert [(s.index, s.on_row) for s in found] == [(1, True), (2, False)]
    assert meeting_steps.term_of(w.model(), labels, "priya") == ("Priya Shah", "person")


def test_confirm_writes_the_confirmation_the_clean_transcript_the_answers_and_the_heard_as_never_an_alias(w):
    w.drop("normalize.json", NORMALIZE)
    run = w.run()
    choices = meeting_clean.starting(run.report)
    choices.speakers["Speaker 4"] = Named("P005", "Tyler Nguyen")  # the owner's pick
    choices.speakers["Speaker 5"] = Named(None, "Dana")  # a name not in People
    choices.corrections = [0, 2]  # P-204A left unticked
    choices.answers = {"Q1": "Tyler Nguyen", "Q2": ""}
    choices.degraded_from = "T038"
    done = w.confirm(choices)
    assert done.problems == [] and done.spellings == 2
    assert done.words(w.meeting) == (f"Confirmed: 4 speakers named, 2 corrections ticked, 2 spellings added to the "
                                     f"vocabulary file and 1 answer kept. The clean transcript is in the pack. Next, in a "
                                     f"new chat: /meeting-extract {w.meeting}.")
    kept = meeting_clean.read_confirmed(w.root, w.meeting)
    assert (kept.how, kept.source, kept.answers, kept.degraded_from) == (
        "in the Confirm window", meeting_clean.digest(run.text), {"Q1": "Tyler Nguyen"}, "T038")
    assert kept.speakers["Speaker 4"] == Named("P005", "Tyler Nguyen") and kept.speakers["Speaker 5"] == Named(None, "Dana")
    assert [c.corrected for c in kept.corrections] == ["V-110", "gland packing"]
    pack = meeting_pack.FOLDER
    folder = w.root / "System" / "Agent" / pack / w.meeting
    clean = (folder / meeting_pack.CLEAN).read_text(encoding="utf-8")
    assert "**T030** · Tyler Nguyen ·" in clean and "**T040** · Speaker 2 ·" in clean  # named, but not past T038
    assert "We isolated at V-110 before anyone touched it." in clean and "pea 204 eh" in clean
    assert "Tyler Nguyen" in (folder / meeting_pack.ANSWERS).read_text(encoding="utf-8")
    rows = {e.term: e for e in vocabulary.read(w.root).entries}
    assert rows["V-110"].heard_as == ["vee one ten"] and rows["V-110"].kind == "tag" and rows["V-110"].also_written == []
    assert rows["packing"].heard_as == ["backing"] and rows["packing"].first_seen == w.meeting
    assert "P-204A" not in rows
    label = next(lb for lb in tagged.read_labels(w.conn) if lb.label == "V-110")
    assert list(label.aliases) == ["V110"]  # never an alias (decision 1275)
    assert "vee one ten" in (folder / meeting_pack.VOCABULARY).read_text(encoding="utf-8")  # the pack's, made after
    assert w.step() is None


def test_confirm_keeps_the_packs_tier_and_says_a_vocabulary_file_it_cant_read(w):
    w.drop("normalize.json", NORMALIZE)
    meeting_pack.build(w.conn, w.root, w.settings, w.fs, w.meeting, "light")
    bad = w.root / vocabulary.VOCABULARY_FILE
    bad.write_bytes(b"\xff\xfe\x00not text")
    done = w.confirm()
    assert done.pack is not None and done.pack.tier == "light"
    assert done.spellings == 0 and len(done.problems) == 1 and "can't be read" in done.problems[0]
    assert meeting_clean.read_confirmed(w.root, w.meeting) is not None


def test_a_refused_file_cant_be_confirmed(w):
    w.drop("normalize.json", "not json")
    run = w.run()
    with pytest.raises(ValueError):
        meeting_steps.confirm(w.conn, w.root, w.fs, w.settings, run, meeting_clean.Choices(), [], WHEN)
    assert not meeting_clean.confirmed_path(w.root, w.meeting).exists()


def test_copilots_folder_is_only_read(w):
    w.drop("normalize.json", NORMALIZE)
    w.drop("record.md", RECORD)
    before = {p.name: (p.read_bytes(), os.stat(p).st_mtime_ns) for p in w.folder.iterdir()}
    w.confirm()
    meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN)
    assert {p.name: (p.read_bytes(), os.stat(p).st_mtime_ns) for p in w.folder.iterdir()} == before


# ---- the words ----
def test_the_footer_says_what_confirm_makes():
    f = meeting_steps.footer_words
    assert f(3, 4, 3, 1) == ("Confirm writes the clean transcript, 3 speakers named and 4 corrections made, adds 3 heard-as "
                             "spellings to the vocabulary file, and keeps 1 answer.")
    assert f(1, 0, 0, 0) == "Confirm writes the clean transcript, 1 speaker named."
    assert f(0, 0, 0, 2) == "Confirm writes the clean transcript, as transcribed, and keeps 2 answers."
    assert f(0, 2, 1, 0, stopped=3) == ("Confirm writes the clean transcript, 2 corrections made, and adds 1 heard-as spelling "
                                         "to the vocabulary file. What the check stopped isn't used.")


def test_the_degraded_band_says_from_where_and_under_which_label():
    from docrepo import turns
    said = turns.read(VTT).turns
    assert meeting_steps.degraded_words(said, "T037") == (
        "From T037 on, the speakers can't be told apart: the last 4 turns, all under Speaker 2, keep that label whatever "
        "is picked here.")
    assert meeting_steps.degraded_words(said, "T040").startswith("From T040 on, the speakers can't be told apart: the "
                                                                 "last turn, under Speaker 2, keeps that label")
    assert meeting_steps.degraded_words(said, None) is None and meeting_steps.degraded_words(said, "T099") is None


def test_every_code_has_words():
    codes = {v for k, v in vars(meeting_check).items() if k.isupper() and isinstance(v, str) and "-" in v
             and k not in ("NORMALIZE_FORMAT",)}
    assert codes <= set(meeting_steps.WORDS), codes - set(meeting_steps.WORDS)


# ---- after a separate review of 5.286 ----
def test_a_pack_that_cant_be_written_after_confirming_says_the_confirmation_was_kept(w, monkeypatch):
    w.drop("normalize.json", NORMALIZE)

    def locked(*args, **kwargs):
        raise PermissionError(13, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(meeting_pack, "build", locked)
    done = w.confirm()
    assert done.pack is None and done.spellings == 3
    assert meeting_clean.read_confirmed(w.root, w.meeting) is not None and w.step() is None  # kept, so nothing waits
    assert done.problems == [f"The clean transcript couldn't be written (the file is in use): run kb meeting {w.meeting} "
                             "to write it from this confirmation."]
    assert done.words(w.meeting) == ("Confirmed: 2 speakers named, 3 corrections ticked and 3 spellings added to the "
                                     "vocabulary file.")  # nothing said of a clean transcript in the pack


def test_a_task_that_isnt_a_meeting_has_no_bar_whatever_is_in_copilots_folder(w):
    other = next(t for t in w.model().tasks.values() if not t.meeting and not t.discarded)
    (w.folder / f"{other.id}-record.md").write_text(RECORD.replace(MEETING, other.id), encoding="utf-8")
    (w.folder / f"{other.id}-normalize.json").write_text(NORMALIZE.replace(MEETING, other.id), encoding="utf-8")
    assert meeting_steps.waiting(w.conn, w.root, w.settings, w.model(), other.id) is None


def test_the_summary_question_uses_the_record_just_kept_and_never_keeps_a_second_copy(w):
    w.meeting = debrief(w, summary="A pasted summary of the debrief.")
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("record.md", RECORD)
    out = meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN)
    assert out.kept.summary == "left"
    w.drop("record.md", RECORD.replace("is left as a conflict", "is settled as psig"))  # written again meanwhile
    yes = meeting_steps.use_abstract(w.conn, w.root, w.fs, w.settings, w.meeting, out.kept, WHEN)
    assert not yes.error and yes.kept.summary == "replaced"
    assert yes.words == "Its abstract is the meeting's Summary now, in place of the one it had."
    assert [x.name for x in meeting_record.records_of(w.model(), w.meeting)] == ["record.md"]
    said = [s for _, s in transcripts.summaries(w.model(), w.meeting)]
    assert any("is left as a conflict" in s for s in said) and not any("settled as psig" in s for s in said)


def test_a_correction_with_words_around_it_spells_only_the_words_that_differ(w):
    def edit(d):
        d["corrections"][0].update(original="at vee one ten before", corrected="at V-110 before")
    w.drop("normalize.json", edited(edit))
    run, labels = w.run(), tagged.read_labels(w.conn)
    found = meeting_steps.spellings(run, w.model(), labels, [0], vocabulary.read(w.root))
    assert [(s.term, s.kind, s.heard) for s in found] == [("V-110", "tag", "vee one ten")]
    d = meeting_steps.differing
    assert d("the vee one ten valve", "the V-110 valve") == ("vee one ten", "V-110")
    assert d("vee one ten", "V-110") == ("vee one ten", "V-110")
    assert d("at vee one ten, before", "at V-110, before") == ("vee one ten", "V-110")  # a mark beside a word aside
    assert d("the valve", "the V-110 valve") == ("the valve", "the V-110 valve")  # nothing left on one side: both whole
    assert d("pea 204 eh", "P-204A") == ("pea 204 eh", "P-204A")
    assert d("The Pump", "the pumps") == ("Pump", "pumps")  # case aside, never inside a word


def test_kb_meeting_says_a_file_written_again_waits_as_the_bar_does(w):
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    assert not meeting_pack.build(w.conn, w.root, w.settings, w.fs, w.meeting).normalize_waiting
    w.drop("normalize.json", NORMALIZE.replace("Chairs the meeting", "Chairs it"))  # meeting-normalize ran again
    assert w.step().kind == "confirm"
    assert meeting_pack.build(w.conn, w.root, w.settings, w.fs, w.meeting).normalize_waiting
    kept = meeting_clean.read_confirmed(w.root, w.meeting)
    meeting_clean.write_confirmed(w.fs, w.root, replace(kept, source=""))  # one kept before 5.286 counts, as on the bar
    assert w.step() is None
    assert not meeting_pack.build(w.conn, w.root, w.settings, w.fs, w.meeting).normalize_waiting


def test_the_window_as_proposed_writes_what_confirm_as_proposed_writes(w, capsys):
    init_data_root(w.root)
    w.settings.save(w.fs, w.root)
    w.drop("normalize.json", NORMALIZE)
    assert main(["--data-root", str(w.root), "kb", "meeting", w.meeting, "--confirm-as-proposed"]) == 0
    capsys.readouterr()
    folder = w.root / "System" / "Agent" / meeting_pack.FOLDER / w.meeting
    by_cli = json.loads(meeting_clean.confirmed_path(w.root, w.meeting).read_text(encoding="utf-8"))
    clean_by_cli = (folder / meeting_pack.CLEAN).read_text(encoding="utf-8")
    run = w.run()
    done = meeting_steps.confirm(w.conn, w.root, w.fs, w.settings, run, meeting_clean.as_proposed(run.report), [], WHEN)
    assert done.problems == []
    by_window = json.loads(meeting_clean.confirmed_path(w.root, w.meeting).read_text(encoding="utf-8"))
    for k in ("confirmed_at", "how"):
        by_cli.pop(k), by_window.pop(k)
    assert by_window == by_cli
    lines = zip(clean_by_cli.splitlines(), (folder / meeting_pack.CLEAN).read_text(encoding="utf-8").splitlines(), strict=True)
    differ = [(a, b) for a, b in lines if a != b]  # only the line saying when and how it was confirmed
    assert len(differ) == 1 and "(as proposed)" in differ[0][0] and "(in the Confirm window)" in differ[0][1]


# ---- Settle (release 5.290, stage H's part 2 of meeting processing, call H1) ----
PROPOSALS = (DEBRIEF / "proposals-good.json").read_text(encoding="utf-8")


def keep(w: World) -> None:
    w.drop("normalize.json", NORMALIZE)
    w.drop("record.md", RECORD)
    w.confirm()
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error


def settle_step(w: World, today=None) -> meeting_steps.Step | None:
    return meeting_steps.settle_step(w.conn, w.root, w.settings, w.model(), w.meeting, today or WHEN.date())


def test_settle_waits_after_keep_and_says_how_many_and_when_the_record_was_kept(w):
    w.drop("proposals.json", PROPOSALS)
    w.drop("normalize.json", NORMALIZE)
    w.drop("record.md", RECORD)
    assert w.step().kind == "confirm"
    assert settle_step(w) is None  # no record kept on the meeting yet
    w.confirm()
    assert w.step().kind == "keep"
    keep(w)
    step = w.step()
    assert (step.kind, step.usable, step.title) == ("settle", True, "14 proposals from this meeting")
    assert settle_step(w).line == "From its meeting record, kept today. Follow-ups your notes back start accepted."
    assert settle_step(w, date(2026, 12, 17)).line.startswith("From its meeting record, kept Tue 15 Dec. ")
    assert meeting_steps.STEPS[-1] is meeting_steps.settle_step


def test_proposals_settled_wait_no_more(w):
    w.drop("proposals.json", PROPOSALS)
    keep(w)
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, w.model(), w.meeting)
    assert run is not None and run.mode == meeting_pack.BOTH and run.kept == WHEN.date() and run.confirmed
    assert "T030" in run.known_turns() and "N" in run.known_turns()
    choices = {k: replace(c, accepted=True if c.accepted is None else c.accepted)
               for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, choices, WHEN, [], run.known_turns())
    assert settle_step(w) is None and w.step() is None


def test_proposals_refused_whole_cant_be_used_and_say_why(w):
    keep(w)
    (w.folder / f"{w.meeting}-proposals.json").write_text(PROPOSALS.replace(MEETING, "T000999"), encoding="utf-8")
    step = w.step()
    assert (step.kind, step.usable, step.title, step.codes) == ("settle", False, "The proposals can't be used", ("wrong-meeting",))
    assert step.line.endswith("Have meeting-reconcile write it again; DocRepo checks the new one when it lands.")
    data = json.loads(PROPOSALS.replace(MEETING, w.meeting))
    data["items"] = []
    (w.folder / f"{w.meeting}-proposals.json").write_text(json.dumps(data), encoding="utf-8")
    step = w.step()
    assert not step.usable and step.line.startswith("It proposes nothing.")


def test_the_record_kept_day_and_the_turns_a_citation_shows(w):
    assert meeting_steps.kept_words(None, WHEN.date()) == "From its meeting record."
    assert meeting_steps.kept_words(date(2026, 12, 14), WHEN.date()) == "From its meeting record, kept Mon 14 Dec."
    found = meeting_steps.meeting_turns(w.model(), w.root, w.meeting)
    assert found is not None and found[1] is False and len(found[0]) == 40
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    cleaned, confirmed = meeting_steps.meeting_turns(w.model(), w.root, w.meeting)
    assert confirmed and [t.id for t in cleaned] == [t.id for t in found[0]]
    assert cleaned != found[0]  # the speakers named, the corrections made
    assert meeting_steps.meeting_turns(w.model(), w.root, "T000001") is None  # no transcript
