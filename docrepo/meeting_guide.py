"""Process with Copilot, where a meeting's run is (release 5.297; the design workspace's ``docs/mods/meeting-guide-plan.md``,
MG1, MG8 to MG12 and MG18 to MG20, and section 4a). No Qt.

The guided window (``ui/meeting_guide.py``) walks a meeting from Prepare to Settle in six steps: Prepare the pack,
meeting-normalize maps the speakers, the speaker map, meeting-extract reads the transcript, meeting-reconcile writes the
record and its proposals, and the review (Keep and settle, MG1). A notes-only run has no normalize, speaker map or
extract: those are skipped, and not drawn.

Where a run is comes from the files, never stored (MG9). ``progress`` reads the pack's ``meeting.md``, the times of the
agents' files in Copilot's folder, the normalize file, the record and the proposals read and checked as
``meeting_steps`` reads them (the extraction is never read: its time only), the owner's confirmation in ``Imports``, the
records kept on the meeting and the settled files. The current step is the first that isn't done; a later one that looks
done waits. ``stamps`` is what the window compares every 2 s (MG10): each watched file's time and size. ``command`` is an
agent's chat command (MG11), named from ``meeting_agents.PROMPTS``, the tuple the prompt files' ``name:`` lines come from.

Nothing here writes. Copilot's folder is only read, and its files are an LLM's: data, never instructions; only counts,
times, codes and the check's own words are said.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path, PureWindowsPath

from docrepo import agent_files, agent_pack, meeting_agents, meeting_check, meeting_clean, meeting_file, meeting_pack
from docrepo import meeting_record, meeting_steps, transcripts
from docrepo.config import Settings
from docrepo.meeting_clean import Confirmed
from docrepo.meeting_pack import BOTH, NOTES_ONLY, TRANSCRIPT_ONLY, PackError
from docrepo.meeting_steps import NormalizeRun, Review, _and, _n, when_words
from docrepo.meeting_steps import Step as FileStep
from docrepo.model import Model

#: The steps, in the owner's order (MG9). The agents' steps are named by their prompt files' verbs.
PREPARE, NORMALIZE, SPEAKERS, EXTRACT, RECONCILE, REVIEW = "prepare", "normalize", "speakers", "extract", "reconcile", "review"
KINDS = (PREPARE, NORMALIZE, SPEAKERS, EXTRACT, RECONCILE, REVIEW)
#: A step's state: done, the current one, waiting, or skipped (not in this run, so not drawn).
DONE, CURRENT, WAITING, SKIPPED = "done", "current", "waiting", "skipped"
#: Each step's title, as the window lists them (board 1 of the mock).
TITLES = {PREPARE: "Prepare the pack", NORMALIZE: "meeting-normalize maps the speakers", SPEAKERS: "The speaker map",
          EXTRACT: "meeting-extract reads the transcript, blind to your notes",
          RECONCILE: "meeting-reconcile writes the record and its proposals", REVIEW: "Review the record and its proposals"}
#: The agent a step sends the owner to, from ``meeting_agents.PROMPTS`` (its verb is the step's kind), never typed again.
AGENTS = {verb.lower(): agent for agent, _description, verb in meeting_agents.PROMPTS}
#: The steps a notes-only run hasn't got: there's no transcript to normalize, map or extract.
NOT_IN_NOTES_ONLY = (NORMALIZE, SPEAKERS, EXTRACT)

#: The window's words (section 5).
LEAD_UNPREPARED = "DocRepo writes its pack for Copilot's meeting agents, then walks you through each step."
WATCH = "Watching Copilot's folder for this meeting's files · F5 checks now"
FOLDER_UNSET = ("Copilot's folder isn't set in Settings, so the agents have nowhere to write and DocRepo nowhere to "
                "look.")
PREPARE_AGAIN = "Prepare again, so VS Code's workspace knows the folder."
#: Copilot's folder set but not there (a share offline, a folder moved): the agents' files can't be seen, which isn't the
#: same as their being gone, so no step is read from it until it's back (after a separate review of 5.297).
FOLDER_GONE = ("Copilot's folder can't be reached, so DocRepo can't see the agents' files. It looks again every 2 s; "
               "F5 looks now.")
NOTES_ONLY_LINE = "Notes only: meeting-reconcile writes the record from your notes, citing [N]."
COPIED = "Copied. In VS Code, paste it into a new chat (Ctrl+V), then Enter."
LEADS = {NORMALIZE: "In VS Code, in a new chat, send this:",
         EXTRACT: "In VS Code, in a new chat (it mustn't see your notes), send this:",
         RECONCILE: "In VS Code, in a new chat, send this:"}
AGAIN = {NORMALIZE: "Have meeting-normalize write it again:", RECONCILE: "Have meeting-reconcile write it again:"}
KEEP_NOTE = "Keep and settle keeps the record on the meeting, marked AI, then opens Settle proposals."
ERROR_LINE = "DocRepo's log says why."
#: ``keep_step``'s last sentence, which the review says with its button instead.
_KEEP_TAIL = " Keep saves it on the meeting, marked AI."

_TRANSCRIPT_LINE = re.compile(r"^- \*\*Transcript:\*\* (.+), read as (\S+): (\d+) turns?, (\d+) speaker labels?$", re.M)


def command(agent: str, meeting_id: str) -> str:
    """An agent's chat command (MG11): exactly ``/`` and its prompt file's name, one space and the meeting's ID, with
    nothing after it. Only an agent with a prompt file (``meeting_agents.PROMPTS``) has one: any other raises
    ``ValueError``."""
    if agent not in {a for a, _description, _verb in meeting_agents.PROMPTS}:
        raise ValueError(f"{agent} has no prompt file, so there's no command for it.")
    return f"/{agent} {meeting_id}"


def fallback_words(agent: str) -> str:
    """The grey line for when VS Code doesn't offer the prompt file (MG11; prompt files run only in Local chats)."""
    return f"No /{agent} in the chat? Pick the {agent} agent and send the meeting's ID."


def waiting_words(kind: str, meeting_id: str) -> str:
    """An agent's step's last line: what DocRepo is looking for in Copilot's folder."""
    if kind == NORMALIZE:
        return "Waiting for its file in Copilot's folder…"
    if kind == EXTRACT:
        return f"Waiting for {meeting_id}-extract.md in Copilot's folder…"
    return f"Waiting for {meeting_id}-record.md and {meeting_id}-proposals.json…"


# ---- the pack ----
@dataclass(frozen=True)
class PackFacts:
    """The pack as its ``meeting.md`` says it: the record's tier, what the run has, the transcript it reads (None for
    notes only), its turns and speaker labels, its fingerprint, and when the file was last written."""

    tier: str
    mode: str
    transcript: str | None
    turns: int
    speakers: int
    fingerprint: str
    at: datetime

    def source_words(self) -> str:
        """Under the window's title: "Full record, from notes and transcript.md"."""
        source = {BOTH: f"from notes and {self.transcript}", NOTES_ONLY: "from the notes only",
                  TRANSCRIPT_ONLY: f"from {self.transcript} only"}.get(self.mode, self.mode)
        return f"{self.tier.capitalize()} record, {source}"


def pack_path(data_root: Path, meeting_id: str) -> Path:
    """The pack's ``meeting.md``: ``System\\Agent\\meetings\\<meeting ID>\\meeting.md`` in the data root."""
    return agent_pack.root_of(data_root) / meeting_pack.FOLDER / meeting_id / meeting_pack.MEETING


def read_pack(data_root: Path, meeting_id: str) -> PackFacts | None:
    """The pack's facts from its ``meeting.md`` (read once, as ``meeting_record._pack_tier`` reads the tier); None when
    it isn't there, is retired, or doesn't say its tier and what its run has."""
    path = pack_path(data_root, meeting_id)
    try:
        text = path.read_text(encoding="utf-8")
        at = datetime.fromtimestamp(path.stat().st_mtime)
    except (OSError, UnicodeDecodeError, ValueError, OverflowError):
        return None
    if agent_pack.is_retired(path):
        return None
    tier, mode = meeting_record._TIER_LINE.search(text), meeting_record._MODE_LINE.search(text)
    if tier is None or mode is None:
        return None
    said, fingerprint = _TRANSCRIPT_LINE.search(text), meeting_pack._FINGERPRINT.search(text)
    return PackFacts(tier.group(1), mode.group(1), said.group(1) if said else None, int(said.group(3)) if said else 0,
                     int(said.group(4)) if said else 0, fingerprint.group(1) if fingerprint else "none", at)


#: The facts of ``meeting.md`` What's in it shows when the guide didn't prepare the pack itself: counts and names of files
#: only, as Prepare's rows (decision 1020).
PACK_ROWS = (("Tier", "Record"), ("What this run has", "Run"), ("Transcript", "Transcript"), ("Notes", "Notes"))


def pack_rows(data_root: Path, meeting_id: str) -> list[tuple[str, str]]:
    """What's in the pack, from its ``meeting.md``: its tier, what the run has, the transcript and the notes' blocks."""
    try:
        text = pack_path(data_root, meeting_id).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for key, name in PACK_ROWS:
        found = re.search(rf"^- \*\*{re.escape(key)}:\*\* (.+)$", text, re.M)
        if found:
            out.append((name, found.group(1).strip()))
    return out


def workspace_knows(data_root: Path, copilot_folder: str) -> bool:
    """Whether the data root's ``DocRepo.code-workspace`` lists Copilot's folder (MG19): it's written at DocRepo's start
    and at each Prepare, so a folder set since then needs Prepare again before VS Code's agents can write there."""
    try:
        data = json.loads(agent_files.workspace_file(data_root).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    want = PureWindowsPath(copilot_folder.strip()).as_posix().rstrip("/").casefold()
    folders = data.get("folders") if isinstance(data, dict) else None
    return any(isinstance(f, dict) and str(f.get("path", "")).rstrip("/").casefold() == want for f in folders or ())


# ---- the check (MG10) ----
def watched(data_root: Path, copilot_folder: str | None, meeting_id: str) -> list[Path]:
    """The files the window's check looks at: the agents' four in Copilot's folder (when it's set), the owner's
    confirmation in ``Imports`` and the pack's ``meeting.md``."""
    out: list[Path] = []
    if copilot_folder:
        out += [meeting_check.normalize_path(copilot_folder, meeting_id), meeting_record.extract_path(copilot_folder, meeting_id),
                meeting_record.record_path(copilot_folder, meeting_id), meeting_record.proposals_path(copilot_folder, meeting_id)]
    return out + [meeting_clean.confirmed_path(data_root, meeting_id), pack_path(data_root, meeting_id)]


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        s = path.stat()
    except OSError:
        return None
    return s.st_mtime_ns, s.st_size


def stamps(data_root: Path, copilot_folder: str | None, meeting_id: str) -> tuple:
    """What the check compares (MG10): Copilot's folder as Settings names it, then each watched file's time and size (None
    when it isn't there). ``stat`` only: nothing is read, and a OneDrive placeholder isn't downloaded."""
    return (copilot_folder or "", *(_stat(p) for p in watched(data_root, copilot_folder, meeting_id)))


def _mtime(path: Path) -> int | None:
    s = _stat(path)
    return s[0] if s is not None else None


def _when(ns: int | None) -> datetime | None:
    return datetime.fromtimestamp(ns / 1e9) if ns is not None else None


# ---- the words ----
def at_words(at: datetime | None, today: date) -> str:
    """A time as a done line says it: "09:12" today, else "Thu 10 Dec, 09:12"."""
    if at is None:
        return ""
    return f"{at:%H:%M}" if at.date() == today else when_words(at)


def day_at_words(at: datetime, today: date) -> str:
    """"today, 09:05", else "Thu 10 Dec, 09:05"."""
    return f"today, {at:%H:%M}" if at.date() == today else when_words(at)


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"no {many or one + 's'}" if not n else _n(n, one, many)


def prepared_words(pack: PackFacts, today: date) -> str:
    """Prepare's done line: "Prepared today, 09:05 · Full · transcript.md, 40 turns, 5 speakers"."""
    if pack.transcript:
        said = f"{pack.transcript}, {_n(pack.turns, 'turn')}, {_count(pack.speakers, 'speaker')}"
    else:
        said = "notes only"
    return f"Prepared {day_at_words(pack.at, today)} · {pack.tier.capitalize()} · {said}"


def normalize_words(run: NormalizeRun | None, today: date) -> str:
    """meeting-normalize's done line: "Its file is in, 09:12: 5 speakers, 3 corrections, no questions."."""
    if run is None:
        return "Its file was used for the speaker map."
    r = run.report
    counts = ", ".join([_count(r.speakers, "speaker"), _count(r.corrections, "correction"), _count(r.questions, "question")])
    when = at_words(run.written, today)
    return f"Its file is in{', ' + when if when else ''}: {counts}."


def confirmed_words(kept: Confirmed, today: date) -> str:
    """The speaker map's done line: "Confirmed in the Confirm window, 09:20: 5 speakers named, 4 corrections."."""
    how = {meeting_clean.IN_THE_WINDOW: "Confirmed in the Confirm window",
           meeting_clean.AS_PROPOSED: "Confirmed as proposed"}.get(kept.how, "Confirmed")
    try:
        at: datetime | None = datetime.fromisoformat(kept.confirmed_at) if kept.confirmed_at else None
    except ValueError:
        at = None
    parts = [f"{_count(len(kept.speakers), 'speaker')} named", _count(len(kept.corrections), "correction")]
    if kept.answers:
        parts.append(_n(len(kept.answers), "answer"))
    when = at_words(at, today)
    return f"{how}{', ' + when if when else ''}: {', '.join(parts)}."


def extract_words(at: datetime | None, today: date) -> str:
    """meeting-extract's done line: "Its extraction is in, 09:31. DocRepo doesn't read it: it's for meeting-reconcile."."""
    if at is None:
        return "Its extraction was in, for meeting-reconcile. DocRepo doesn't read it."
    return f"Its extraction is in, {at_words(at, today)}. DocRepo doesn't read it: it's for meeting-reconcile."


def record_words(at: datetime | None, review: Review, today: date) -> str:
    """meeting-reconcile's done line: "The record and 18 proposals are in, 09:44."."""
    if at is None:
        return "The record is kept on the meeting."
    offered = len(review.run.report.offered()) if review.run is not None and review.proposals is not None and review.proposals.usable else 0
    said = f"The record and {_n(offered, 'proposal')} are" if offered else "The record is"
    return f"{said} in, {at_words(at, today)}."


def settled_words(data_root: Path, digest: str, today: date) -> str:
    """The review's done line, from the settled file in ``Imports`` for these proposals (the newest when there are
    several): "Settled today, 10:12: 8 follow-ups, 2 decisions and 2 agenda items made, 3 spellings added. The record is
    marked reviewed." Just "Settled." when no such file can be read (``app_state`` marks it settled)."""
    data = None
    for path in reversed(meeting_file._settled_files(data_root)):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if isinstance(found, dict) and found.get("digest") == digest:
            data = found
            break
    if data is None:
        return "Settled."
    rows = [r for r in data.get("rows") or () if isinstance(r, dict) and r.get("choice") == meeting_file.ACCEPTED]
    made = [r.get("made") if isinstance(r.get("made"), dict) else {} for r in rows]
    merges = [g for g in data.get("merges") or () if isinstance(g, dict) and g.get("choice") == meeting_file.ACCEPTED]

    def of(kind: str, key: str) -> int:
        return sum(1 for r, m in zip(rows, made, strict=True) if r.get("kind") == kind and key in m)

    follow_ups = of("follow-up", "task") + sum(1 for g in merges if isinstance(g.get("made"), dict) and "task" in g["made"])
    spellings = sum(1 for r, m in zip(rows, made, strict=True) if r.get("kind") == "spelling" and meeting_file._placed(m))
    things = [x for x in (_n(follow_ups, "follow-up") if follow_ups else "",
                          _n(of("decision", "capture"), "decision") if of("decision", "capture") else "",
                          _n(of("question", "agenda_item"), "agenda item") if of("question", "agenda_item") else "") if x]
    said = [f"{_and(things)} made"] if things else []
    if spellings:
        said.append(f"{_n(spellings, 'spelling')} added")
    try:
        when = f" {day_at_words(datetime.fromisoformat(str(data.get('settled'))), today)}"
    except ValueError:
        when = ""
    out = f"Settled{when}: {', '.join(said) if said else 'nothing made'}."
    if data.get("record"):
        out += " The record is marked reviewed."
    return out


def kept_words(at: datetime | None, today: date) -> str:
    """"Kept today, 09:46." """
    return f"Kept {day_at_words(at, today)}." if at is not None else "Kept on the meeting."


def review_lines(p: Progress, today: date) -> list[str]:
    """The review's words while it's the current step (MG1): the record's line (``keep_step``'s, without its last
    sentence, which the button says) or when it was kept, then the proposals' counts, or why they can't be used."""
    r = p.review
    if r is None:
        return []
    out = [r.record.line.removesuffix(_KEEP_TAIL)] if r.record is not None else [kept_words(p.kept_at, today)]
    if r.proposals is not None:
        out.append(r.proposals.line if r.proposals.usable else f"{r.proposals.title}: {r.proposals.line}")
    return out


# ---- progress (MG9) ----
@dataclass(frozen=True)
class Step:
    """One of the guide's steps: its kind, its state, its title (for the current step, what it waits on: "Speaker map
    ready"), its done line, a line more while it's current (another transcript, an extraction older than the speaker map)
    and, for the speaker map and the record, ``meeting_steps``' step for the file (usable, or why it can't be used)."""

    kind: str
    state: str
    title: str
    done: str = ""
    line: str = ""
    file: FileStep | None = None


@dataclass
class Progress:
    """Where a meeting's run is: its steps, and what they were read from (the pack, whether Copilot's folder is set and
    VS Code's workspace knows it, the normalize file, the review, the owner's confirmation, when the record was kept)."""

    meeting: str
    steps: list[Step] = field(default_factory=list)
    pack: PackFacts | None = None
    folder: bool = True
    reachable: bool = True
    workspace_knows: bool = True
    run: NormalizeRun | None = None
    review: Review | None = None
    confirmed: Confirmed | None = None
    kept_at: datetime | None = None

    def step(self, kind: str) -> Step:
        return next(s for s in self.steps if s.kind == kind)

    def shown(self) -> list[Step]:
        """The steps drawn: those in this run."""
        return [s for s in self.steps if s.state != SKIPPED]

    @property
    def current(self) -> Step | None:
        return next((s for s in self.steps if s.state == CURRENT), None)

    @property
    def finished(self) -> bool:
        """Every step in the run done: the proposals settled, or the record kept with none."""
        return all(s.state == DONE for s in self.shown())


def _kept_at(model: Model, data_root: Path, meeting_id: str) -> int | None:
    """When the newest record kept on the meeting was kept: its file's time (it's written once, never over)."""
    times = [_mtime(transcripts.path_of(data_root, meeting_id, d.name)) for d in meeting_record.records_of(model, meeting_id)]
    return max((t for t in times if t is not None), default=None)


def progress(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str,
             today: date | None = None) -> Progress:
    """Where the meeting's run is (MG9), read from the files each time. ``today`` is the app's (``ctx.now()``), for the
    done lines' "today". Raises what it can't read but the agents' files, which a step says it can't use (the caller
    shows the rest as its caution line, and the next check tries again)."""
    today = today or date.today()
    folder = (settings.copilot_folder or "").strip() or None
    pack = read_pack(data_root, meeting_id)
    p = Progress(meeting_id, pack=pack, folder=folder is not None)
    done: list[Step] = []
    current: Step | None = None
    if pack is None:
        current = Step(PREPARE, CURRENT, TITLES[PREPARE])
    else:
        done.append(Step(PREPARE, DONE, TITLES[PREPARE], prepared_words(pack, today)))
        if folder is not None:
            p.reachable = Path(folder).is_dir()
            p.workspace_knows = workspace_knows(data_root, folder)
            if p.reachable:  # a folder that can't be reached reads as no step, not as every file gone
                current = _agents(conn, data_root, settings, model, meeting_id, pack, today, p, done)
    notes_only = pack is not None and pack.mode == NOTES_ONLY
    finished = {s.kind: s for s in done}
    for kind in KINDS:
        if notes_only and kind in NOT_IN_NOTES_ONLY:
            p.steps.append(Step(kind, SKIPPED, TITLES[kind]))
        elif kind in finished:
            p.steps.append(finished[kind])
        elif current is not None and kind == current.kind:
            p.steps.append(current)
        else:
            p.steps.append(Step(kind, WAITING, TITLES[kind]))
    return p


def _agents(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str, pack: PackFacts,
            today: date, p: Progress, done: list[Step]) -> Step | None:
    """The agents' steps and the review, in order (section 5's rules 2 to 6): each done one appended to ``done``; the
    first that isn't is returned as the current step, None when the run is reviewed."""
    folder = settings.copilot_folder or ""
    kept_at = _kept_at(model, data_root, meeting_id)
    p.kept_at = _when(kept_at)
    if pack.mode != NOTES_ONLY:
        kept = meeting_clean.read_confirmed(data_root, meeting_id)
        p.confirmed = kept
        run: NormalizeRun | None = None
        problem: FileStep | None = None
        try:
            run = meeting_steps.read_run(conn, data_root, settings, model, meeting_id)
        except PackError as e:
            problem = FileStep(meeting_steps.CONFIRM, meeting_id, False, "meeting-normalize's file can't be read", str(e))
        p.run = run
        # Rule 2: the file names the transcript the pack reads; rule 3: a confirmation of that transcript is kept, of
        # this file when it's there. A file for another transcript belongs to another run.
        for_pack = run is not None and pack.transcript is not None and run.said.name.casefold() == pack.transcript.casefold()
        of_pack = kept is not None and kept.fingerprint == pack.fingerprint
        mapped = of_pack and problem is None and (not for_pack or run is None or run.confirmed)
        if not (mapped or for_pack or problem is not None):
            line = ""
            if kept is not None and not of_pack:  # prepared again with another transcript (MG18)
                line = f"The pack now reads {pack.transcript}: meeting-normalize's turn again."
            elif run is not None:
                line = (f"meeting-normalize's file is for {run.said.name}; this run reads {pack.transcript}. Have it "
                        "normalize this one.")
            return Step(NORMALIZE, CURRENT, TITLES[NORMALIZE], line=line)
        words = "Its file is in." if problem is not None else normalize_words(run if for_pack else None, today)
        done.append(Step(NORMALIZE, DONE, TITLES[NORMALIZE], words))
        if not mapped:
            file = problem or meeting_steps.run_step(run)  # type: ignore[arg-type] - for_pack, so run is there
            return Step(SPEAKERS, CURRENT, file.title, file=file)
        assert kept is not None
        done.append(Step(SPEAKERS, DONE, TITLES[SPEAKERS], confirmed_words(kept, today)))
        # Rule 4: the extraction is newer than the confirmation. One gone from Copilot's folder counts when a record has
        # been written, or kept, since the speaker map.
        since = _mtime(meeting_clean.confirmed_path(data_root, meeting_id))
        ext = _mtime(meeting_record.extract_path(folder, meeting_id))
        rec = _mtime(meeting_record.record_path(folder, meeting_id))
        later = since is not None and any(t is not None and t >= since for t in (rec, kept_at))
        extracted = since is not None and ext is not None and ext >= since
        if not extracted and not (ext is None and later):
            line = "The speaker map changed after meeting-extract read it: send it again." if ext is not None else ""
            return Step(EXTRACT, CURRENT, TITLES[EXTRACT], line=line)
        done.append(Step(EXTRACT, DONE, TITLES[EXTRACT], extract_words(_when(ext), today)))
        base, base_name = (ext if ext is not None else since), "the extraction"
    else:
        # The pack's newest file: ``write_pack_file`` writes only what changed, so notes edited since show in
        # ``notes.md`` while ``meeting.md`` stays as it was (after a separate review of 5.297).
        here = pack_path(data_root, meeting_id).parent
        times = [t for t in (_mtime(here / meeting_pack.MEETING), _mtime(here / meeting_pack.NOTES)) if t is not None]
        base, base_name = (max(times) if times else None), "the pack"
    # Rule 5: the record is newer than the extraction (than the pack, for notes only), and can be kept. One gone from
    # Copilot's folder counts when a record has been kept since.
    rec = _mtime(meeting_record.record_path(folder, meeting_id))
    written = rec is not None and base is not None and rec >= base
    kept_since = rec is None and kept_at is not None and base is not None and kept_at >= base
    if not (written or kept_since):
        line = f"The record in Copilot's folder is older than {base_name}: send it again." if rec is not None else ""
        return Step(RECONCILE, CURRENT, TITLES[RECONCILE], line=line)
    review = meeting_steps.review_step(conn, data_root, settings, model, meeting_id)
    p.review = review
    if review.record is not None and not review.record.usable:
        return Step(RECONCILE, CURRENT, review.record.title, file=review.record)
    done.append(Step(RECONCILE, DONE, TITLES[RECONCILE], record_words(_when(rec), review, today)))
    # Rule 6: the proposals are settled, or the record is kept and there are none; never while a record waits to be kept,
    # as one from a later run does beside proposals settled before it (after a separate review of 5.297).
    if review.settled and review.run is not None and review.record is None:
        done.append(Step(REVIEW, DONE, TITLES[REVIEW], settled_words(data_root, review.run.digest, today)))
        return None
    if review.kept and review.record is None and review.proposals is None:
        done.append(Step(REVIEW, DONE, TITLES[REVIEW], f"{kept_words(p.kept_at, today)} No proposals came with it."))
        return None
    return Step(REVIEW, CURRENT, TITLES[REVIEW])
