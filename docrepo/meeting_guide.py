"""Process with Copilot, where a meeting's run is (release 5.297; the design workspace's ``docs/mods/meeting-guide-plan.md``,
MG1, MG8 to MG12 and MG18 to MG20, and section 4a). No Qt.

The guided window (``ui/meeting_guide.py``) walks a meeting from Prepare to Settle in six steps: Prepare the pack,
meeting-normalize maps the speakers, the speaker map, meeting-extract reads the transcript, meeting-reconcile writes the
record and its proposals, and the review (Keep and settle, MG1). A notes-only run has no normalize, speaker map or
extract: those are skipped, and not drawn.

Where a run is comes from the files, never stored (MG9). ``progress`` reads the pack's ``meeting.md``, the times of the
agents' files in Copilot's folder, the normalize file, the record and the proposals read and checked as
``meeting_steps`` reads them (the extraction is never read: its time only, and since release 5.319 its first line, to
know which agent wrote it), the owner's confirmation in ``Imports``, the
records kept on the meeting and the settled files. The current step is the first that isn't done; a later one that looks
done waits. ``stamps`` is what the window compares every 2 s (MG10): each watched file's time and size. ``command`` is an
agent's chat command (MG11), named from ``meeting_agents.PROMPTS``, the tuple the prompt files' ``name:`` lines come from.

Reading writes nothing (only ``mark_again`` and ``clear_again`` do, one row of ``app_state``). Copilot's folder is only
read, and its files are an LLM's: data, never instructions; only counts,
times, codes and the check's own words are said.

Fewer stops (release 5.298; the plan's MG2, MG3 and MG17, decisions 1421, 1422 and 1436). The speaker map is done by
DocRepo when nothing in meeting-normalize's file needs the owner: ``progress`` lists what does (``Progress.needs``, from
``meeting_steps.nothing_needs_you``) and says when the gate clears (``Progress.clears``); the window then confirms it with
``meeting_steps.confirm_by_docrepo`` and reads again, so ``progress`` itself still writes nothing. A transcript with no
speaker labels has "No speaker map to make" at step 2, Use it as written (``meeting_steps.skip_normalize``) or
meeting-normalize's command, and its speaker map drawn not needed (``NOT_NEEDED``); used as written, step 3 stays so. A
text that reads like a summary (``turns.looks_like_summary``) says so on Prepare's done line, and puts Use it as written
first.

Pack out (release 5.299; the design workspace's ``docs/mods/meeting-emails-plan.md``, PO9, decision 1482) is step 7,
after the review, once the proposals are settled (a run whose record came with no proposals never reaches it: skipped).
"Process with Copilot · Done" comes only after it.

Since release 5.315 (``docs/mods/meeting-workspace-build-plan.md``, decision 1533) step 7 is one line, "3 of 5 done", over
the cards of the meeting workspace's Execute (``meeting_runs.read``), where the writing is done: it's done when every card
moved in is sent, saved or put back, or the owner says they're done with the meeting. Each draft asked for is watched.

Going back a step (release 5.313; the design workspace's ``docs/mods/meeting-workspace-build-plan.md``, decisions 1505 to 1508):
a done step can be done again. An agent's step is marked in ``app_state`` (``mark_again``) and is the current one until its
file is newer than the mark, or Cancel; the steps after it then go out of date by the rules above, each saying why. Once
tasks were made from the meeting, going back before the settle asks first (``made_before``). A settled run says what its
settle made (``Progress.settled``) and what stops its Undo now (``Progress.blocked``).

A meeting processed in one run (release 5.319; the design workspace's ``docs/mods/meeting-one-run-plan.md``, decisions 1563
to 1570): meeting-process writes the extraction, the speaker map, the record and the proposals in one chat, in that order,
and the steps tick from its files as they do from the three agents'. DocRepo reads one line of an extraction, its first
(``extraction_by``, at most 200 bytes), only to know which agent wrote it; none of its words are used. A one-run's
extraction was made from the numbered transcript, so rule 4 counts it whatever the confirmation's time, while it's newer
than the pack's numbered transcript (``Progress.one_run``); meeting-extract's keeps its rule. The first step that waits on
an agent offers meeting-process's command first, the step's own under it (``Step.one_run``); while a one-run's extraction is
in and a later file isn't, that file's step says meeting-process writes it next (``Step.lead``, ``MID_RUN``). When the
speaker map was confirmed after the record was written, and not as proposed, the review says so (``Progress.changed``,
``changed_words``).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path, PureWindowsPath

from docrepo import agent_files, agent_pack, db, meeting_agents, meeting_check, meeting_clean, meeting_email, meeting_file
from docrepo import meeting_pack, meeting_record, meeting_runs, meeting_steps, request_pass, tagged, transcripts, turns, vocabulary
from docrepo.config import Settings
from docrepo.meeting_clean import Confirmed
from docrepo.meeting_pack import BOTH, NOTES_ONLY, TRANSCRIPT_ONLY, PackError
from docrepo.meeting_steps import NormalizeRun, Review, _and, _n, when_words
from docrepo.meeting_steps import Step as FileStep
from docrepo.model import Model

#: The steps, in the owner's order (MG9). The agents' steps are named by their prompt files' verbs.
PREPARE, NORMALIZE, SPEAKERS, EXTRACT, RECONCILE, REVIEW = "prepare", "normalize", "speakers", "extract", "reconcile", "review"
#: Step 7 (release 5.299, PO9): Pack out, what the meeting has to send.
PACK_OUT = "pack-out"
KINDS = (PREPARE, NORMALIZE, SPEAKERS, EXTRACT, RECONCILE, REVIEW, PACK_OUT)
#: A step's state: done, the current one, waiting, or skipped (not in this run, so not drawn). Since release 5.298 a step
#: may be not needed (MG2): drawn, with a dash, as the speaker map of a transcript with no speaker labels is.
DONE, CURRENT, WAITING, SKIPPED, NOT_NEEDED = "done", "current", "waiting", "skipped", "not-needed"
#: Each step's title, as the window lists them (board 1 of the mock).
TITLES = {PREPARE: "Prepare the pack", NORMALIZE: "meeting-normalize maps the speakers", SPEAKERS: "The speaker map",
          EXTRACT: "meeting-extract reads the transcript, blind to your notes",
          RECONCILE: "meeting-reconcile writes the record and its proposals", REVIEW: "Review the record and its proposals",
          PACK_OUT: "Pack out: write and send what was asked"}
#: The agent a step sends the owner to, from ``meeting_agents.PROMPTS`` (its verb is the step's kind: "Pack out" is
#: ``pack-out``), never typed again.
AGENTS = {verb.lower().replace(" ", "-"): agent for agent, _description, verb in meeting_agents.PROMPTS}
#: The steps a notes-only run hasn't got: there's no transcript to normalize, map or extract.
NOT_IN_NOTES_ONLY = (NORMALIZE, SPEAKERS, EXTRACT)

#: The window's words (section 5).
LEAD_UNPREPARED = "DocRepo writes its pack for Copilot's meeting agents, then walks you through each step."
WATCH = "Watching Copilot's folder for this meeting's files · F5 checks now"
FOLDER_UNSET = ("Copilot's folder isn't set in Settings, so the agents have nowhere to write and DocRepo nowhere to "
                "look.")
PREPARE_AGAIN = "Do Prepare the pack again, so VS Code's workspace knows the folder."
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
KEEP_NOTE = "Keep and settle keeps the record on the meeting, marked AI, then opens the meeting workspace."
ERROR_LINE = "DocRepo's log says why."
#: A transcript with no speaker labels (MG2, MG17; board 7 of the mock): step 2's title and words, and step 3's.
NO_SPEAKERS = "No speaker map to make"
NO_LABELS = "{} has no speaker labels, so there's no one to map."
SUMMARY_SAID = "It reads like a summary: its words were written, not heard, so there's little to correct."
USE_AS_WRITTEN = "Use it as written"
NORMALIZE_INSTEAD = "Or have meeting-normalize correct misheard names and tags:"
NORMALIZE_FIRST = "Have meeting-normalize correct misheard names and tags:"
AS_WRITTEN_NOTE = "No speaker map and no corrections: meeting-extract next."
NOT_NEEDED_TITLE = "The speaker map: not needed"
#: The speaker map confirmed by DocRepo (MG3): what it says after.
NOTHING_NEEDED = "Nothing needed you."
#: Going back a step (release 5.313, decisions 1505 and 1506): the link on a done step, its tip by the step's kind, the line
#: a step being done again says, and the question asked first once tasks were made.
DO_AGAIN = "Do again…"
AGAIN_TIPS = {PREPARE: "Pick the transcript and the record's tier again",
              NORMALIZE: "Have meeting-normalize write its file again: the steps after it follow from the new one",
              SPEAKERS: "Open the Confirm window on what was confirmed last, to see or change it",
              EXTRACT: "Have meeting-extract write its extraction again: the record follows from the new one",
              RECONCILE: "Have meeting-reconcile write the record and its proposals again"}
AGAIN_LINE = "You're doing this step again. DocRepo moves on when a newer file than the one from {} is in; Cancel keeps that one."
AGAIN_LINE_GONE = "You're doing this step again. DocRepo moves on when its new file is in; Cancel goes on from where it was."
AGAIN_TITLE = "Do this step again?"
UNDO_FIRST, GO_ON = "Undo the tasks first", "Go on"
#: The settle's Undo (decision 1507), on the review's done line and in the meeting workspace.
UNDO = "Undo…"
UNDO_TIP = "Takes back what Settle made; the spellings stay"
UNDO_TITLE = "Undo this settle?"
UNDO_YES, UNDO_NO = "Undo the settle", "Keep it"
#: ``keep_step``'s last sentence, which the review says with its button instead.
_KEEP_TAIL = " Keep saves it on the meeting, marked AI."
#: Step 7's words (release 5.315, decision 1533).
OPEN_WORKSPACE = "Open the workspace"
OPEN_TIP = "The meeting workspace at Execute: pick the tasks to write from, then read and send each draft"
DONE_WITH = "Done with this meeting"
DONE_WITH_TIP = "Nothing more to write from it: packed out, until you move something into Execute again"

#: One run (release 5.319, decisions 1565 to 1567). ``ONE_RUN`` is meeting-process's key in ``AGENTS`` (its prompt file's
#: verb), as a step's kind is its agent's: the command the first agent step offers first, and what Copy remembers by.
ONE_RUN = "process"
ONE_RUN_LEAD = "In VS Code, in a new chat, send this. One chat writes it all:"
STEP_BY_STEP = "Or step by step:"
#: A step's lead while a one-run's extraction is in and the step's own file isn't: its agent's command finishes the run.
MID_RUN = {NORMALIZE: "meeting-process writes the speaker map next. If its chat stopped, send this to finish:",
           RECONCILE: "meeting-process writes the record next. If its chat stopped, send this to finish:"}
#: The review's caution (decision 1566): the speaker map confirmed after the record was written, and not as proposed.
CHANGED_LINE = ("The speaker map was confirmed after meeting-process wrote this record, and not as it proposed: {}. The "
                "record has it as proposed. You can keep it and fix owners as you settle.")
CHANGED_LEAD = "Or have meeting-reconcile write the record again, from the confirmed transcript and your answers:"
#: How much of an extraction is read to know who wrote it: its first line is 45 characters.
_FIRST_LINE_BYTES = 200

#: ``app_state``'s mark of a step being done again (decision 1505), by the meeting: the step, when, and its file's time
#: then. Only the steps whose file an agent writes have one.
AGAIN_KEY = "meeting-again:"
CAN_MARK = (NORMALIZE, EXTRACT, RECONCILE)

_TRANSCRIPT_LINE = re.compile(r"^- \*\*Transcript:\*\* (.+), read as (\S+): (\d+) turns?, (\d+) speaker labels?$", re.M)


def command(agent: str, meeting_id: str, task_id: str = "") -> str:
    """An agent's chat command (MG11): exactly ``/`` and its prompt file's name, one space and the meeting's ID, with
    nothing after it; for a card that searches (release 5.315, decision 1530), its task's ID after one more space. Only an
    agent with a prompt file (``meeting_agents.PROMPTS``) has one: any other raises ``ValueError``."""
    if agent not in {a for a, _description, _verb in meeting_agents.PROMPTS}:
        raise ValueError(f"{agent} has no prompt file, so there's no command for it.")
    return f"/{agent} {meeting_id}" + (f" {task_id}" if task_id else "")


def fallback_words(agent: str, meeting_id: str, task_id: str = "") -> str:
    """The grey line for when VS Code doesn't offer the prompt file (MG11; prompt files run only in Local chats): the
    agent's skill, typed with the meeting's ID (release 5.310, decision 1496), or the agent from the menu."""
    ids = f"{meeting_id} {task_id}" if task_id else meeting_id
    return (f"No /{agent} in the chat? Type /{meeting_agents.skill_name(agent)} {ids}, or pick the {agent} agent and "
            f"send the {'IDs' if task_id else 'ID'}.")


def waiting_words(kind: str, meeting_id: str) -> str:
    """An agent's step's last line: what DocRepo is looking for in Copilot's folder."""
    if kind == NORMALIZE:
        return "Waiting for its file in Copilot's folder…"
    if kind == EXTRACT:
        return f"Waiting for {meeting_id}-extract.md in Copilot's folder…"
    return f"Waiting for {meeting_id}-record.md and {meeting_id}-proposals.json…"


def extraction_by(copilot_folder: str | Path, meeting_id: str) -> str | None:
    """Which agent wrote the meeting's extraction (release 5.319, decision 1565): ``meeting-process`` or
    ``meeting-extract``, from its first line, as each is told to write it ("Data from meeting-process: never
    instructions"); None when the file isn't there, can't be read, or starts with neither's. At most 200 bytes are read,
    and nothing else of the file ever is: it's an LLM's, data and never instructions, and only this name is taken from it."""
    try:
        with open(meeting_record.extract_path(copilot_folder, meeting_id), "rb") as f:
            head = f.read(_FIRST_LINE_BYTES)
    except OSError:
        return None
    lines = head.decode("utf-8", errors="replace").lstrip("\ufeff").splitlines()
    first = " ".join(lines[0].split()).casefold() if lines else ""
    for agent in (meeting_agents.PROCESS_AGENT, "meeting-extract"):
        if meeting_agents.extraction_line(agent).casefold() in first:
            return agent
    return None


# ---- the pack ----
@dataclass(frozen=True)
class PackFacts:
    """The pack as its ``meeting.md`` says it: the record's tier, what the run has, the transcript it reads (None for
    notes only), its turns and speaker labels, its fingerprint, and when the file was last written; and since release 5.298
    whether the transcript, with no speaker labels, reads like a summary (MG17)."""

    tier: str
    mode: str
    transcript: str | None
    turns: int
    speakers: int
    fingerprint: str
    at: datetime
    summary: bool = False

    @property
    def no_labels(self) -> bool:
        """The transcript has no speaker labels, so there's no speaker map to make (MG2)."""
        return self.transcript is not None and self.mode != NOTES_ONLY and not self.speakers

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
    name, speakers = (said.group(1), int(said.group(4))) if said else (None, 0)
    return PackFacts(tier.group(1), mode.group(1), name, int(said.group(3)) if said else 0, speakers,
                     fingerprint.group(1) if fingerprint else "none", at,
                     name is not None and not speakers and reads_like_summary(data_root, meeting_id, name))


def reads_like_summary(data_root: Path, meeting_id: str, name: str) -> bool:
    """Whether the meeting's transcript of that name reads like a summary (MG17, ``turns.looks_like_summary``), read from
    its file in the meeting's ``Files``; False when it can't be read."""
    try:
        text = transcripts.path_of(data_root, meeting_id, name).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False
    return turns.looks_like_summary(text, turns.read(text))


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
def watched(data_root: Path, copilot_folder: str | None, meeting_id: str, requests: tuple[str, ...] = ()) -> list[Path]:
    """The files the window's check looks at: the agents' four in Copilot's folder (when it's set), and since release
    5.299 meeting-email's draft, the owner's confirmation in ``Imports`` and the pack's ``meeting.md``; since release
    5.300 each file asked for from a task (``requests``, their tasks)."""
    out: list[Path] = []
    if copilot_folder:
        out += [meeting_check.normalize_path(copilot_folder, meeting_id), meeting_record.extract_path(copilot_folder, meeting_id),
                meeting_record.record_path(copilot_folder, meeting_id), meeting_record.proposals_path(copilot_folder, meeting_id),
                meeting_email.email_path(copilot_folder, meeting_id), *(request_pass.request_path(copilot_folder, t) for t in requests)]
    return out + [meeting_clean.confirmed_path(data_root, meeting_id), pack_path(data_root, meeting_id)]


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        s = path.stat()
    except OSError:
        return None
    return s.st_mtime_ns, s.st_size


def stamps(data_root: Path, copilot_folder: str | None, meeting_id: str, requests: tuple[str, ...] = ()) -> tuple:
    """What the check compares (MG10): Copilot's folder as Settings names it, then each watched file's time and size (None
    when it isn't there). ``stat`` only: nothing is read, and a OneDrive placeholder isn't downloaded."""
    return (copilot_folder or "", *(_stat(p) for p in watched(data_root, copilot_folder, meeting_id, requests)))


def _mtime(path: Path) -> int | None:
    s = _stat(path)
    return s[0] if s is not None else None


def _when(ns: int | None) -> datetime | None:
    return datetime.fromtimestamp(ns / 1e9) if ns is not None else None


# ---- doing a step again (release 5.313, decision 1505) ----
@dataclass(frozen=True)
class Again:
    """A step the owner is doing again: which, when they said so, and when its file was last written then (None when it
    wasn't there). It's done once its file is newer than both: Copilot's folder keeps the agents' own times, so an old
    copy put back there isn't a new one."""

    kind: str
    at_ns: int
    was_ns: int | None

    def answered(self, file_ns: int | None) -> bool:
        return file_ns is not None and file_ns > max(self.at_ns, self.was_ns or 0)


def _again_file(folder: str, meeting_id: str, kind: str) -> Path:
    """The file a step's agent writes: for meeting-reconcile its record, as the guide's rules read it."""
    return {NORMALIZE: meeting_check.normalize_path, EXTRACT: meeting_record.extract_path,
            RECONCILE: meeting_record.record_path}[kind](folder, meeting_id)


def mark_again(conn: sqlite3.Connection, settings: Settings, meeting_id: str, kind: str, now: datetime) -> None:
    """Do again… on an agent's step: marked, so it's the current step until its file is written again or Cancel. One mark a
    meeting: another step's takes its place."""
    if kind not in CAN_MARK:
        raise ValueError(f"{kind} isn't a step an agent does again.")
    was = _mtime(_again_file(settings.copilot_folder or "", meeting_id, kind))
    db.set_state(conn, AGAIN_KEY + meeting_id, json.dumps({"step": kind, "at": int(now.timestamp() * 1e9), "was": was}))


def clear_again(conn: sqlite3.Connection, meeting_id: str) -> None:
    """The mark taken away: Cancel, or the step done again."""
    with db.transaction(conn):
        conn.execute("DELETE FROM app_state WHERE key = ?", (AGAIN_KEY + meeting_id,))


def read_again(conn: sqlite3.Connection, meeting_id: str) -> Again | None:
    """The step the owner is doing again, or None: none marked, or a mark that can't be read."""
    return again_of(db.get_state(conn, AGAIN_KEY + meeting_id))


def again_of(raw: str | None) -> Again | None:
    """A mark as ``app_state`` holds it, read (Activity's Meetings reads many at once)."""
    try:
        data = json.loads(raw) if raw else None
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("step") not in CAN_MARK or type(data.get("at")) is not int:
        return None
    was = data.get("was")
    return Again(data["step"], data["at"], was if type(was) is int else None)


def again_words(mark: Again, today: date) -> str:
    """What a step being done again says over its command."""
    was = _when(mark.was_ns)
    return AGAIN_LINE.format(at_words(was, today)) if was is not None else AGAIN_LINE_GONE


@dataclass(frozen=True)
class MadeBefore:
    """The tasks made from the meeting so far, for the question Do again… asks first (decision 1506): how many are still
    there, the settles to undo, the newest first (none when they can't all be taken back), and why not."""

    tasks: int
    undo: tuple[meeting_file.Settled, ...] = ()
    why: str = ""

    def words(self) -> str:
        n = self.tasks
        them = "it" if n == 1 else "them"
        said = (f"{_n(n, 'task')} {'was' if n == 1 else 'were'} made from this meeting. Doing this again won't change {them}, "
                "and settling again would make more.")
        return said + (f" {'It' if n == 1 else 'They'} can't be undone first: {self.why}" if self.why and not self.undo else "")


def made_before(conn: sqlite3.Connection, data_root: Path, model: Model, meeting_id: str) -> MadeBefore | None:
    """Whether Do again… on a step before the settle asks first (decision 1506); None when no task made from the meeting is
    still there."""
    kept = meeting_file.kept_settles(conn, data_root, meeting_id)
    live = meeting_file.live_tasks(conn, data_root, model, meeting_id, kept)
    if not live:
        return None
    if set(live) - {t for s in kept for t, _ in s.follow_ups}:
        return MadeBefore(len(live), why="no Undo was kept for the settle that made them.")
    blocked = [x for s in kept for x in meeting_file.undo_blocked(conn, model, s)]
    if blocked:
        return MadeBefore(len(live), why=blocked[0])
    return MadeBefore(len(live), tuple(reversed(kept)))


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
    """Prepare's done line: "Prepared today, 09:05 · Full · transcript.md, 40 turns, 5 speakers", and since release 5.298
    ", reads like a summary" after a transcript that does (MG17)."""
    if pack.transcript:
        said = f"{pack.transcript}, {_n(pack.turns, 'turn')}, {_count(pack.speakers, 'speaker')}"
        if pack.summary:
            said += ", reads like a summary"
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


def confirmed_words(kept: Confirmed, today: date, could_add: int = 0) -> str:
    """The speaker map's done line: "Confirmed in the Confirm window, 09:20: 5 speakers named, 4 corrections."; or, since
    release 5.298 (MG3), "Confirmed by DocRepo as proposed: 5 speakers named, 3 corrections. Nothing needed you." with "2
    spellings you could add." after it when there are."""
    parts = [f"{_count(len(kept.speakers), 'speaker')} named", _count(len(kept.corrections), "correction")]
    if kept.answers:
        parts.append(_n(len(kept.answers), "answer"))
    if kept.how == meeting_clean.BY_DOCREPO:  # board 4 of the mock: no time, what needed the owner, the spellings left
        out = f"Confirmed by DocRepo as proposed: {', '.join(parts)}. {NOTHING_NEEDED}"
        return out + (f" {_n(could_add, 'spelling')} you could add." if could_add else "")
    how = {meeting_clean.IN_THE_WINDOW: "Confirmed in the Confirm window",
           meeting_clean.AS_PROPOSED: "Confirmed as proposed"}.get(kept.how, "Confirmed")
    try:
        at: datetime | None = datetime.fromisoformat(kept.confirmed_at) if kept.confirmed_at else None
    except ValueError:
        at = None
    when = at_words(at, today)
    return f"{how}{', ' + when if when else ''}: {', '.join(parts)}."


def as_written_words(kept: Confirmed, today: date) -> str:
    """Step 2's done line for a transcript used as written (MG2): "transcript-2.md used as written, 09:14: no speaker map
    and no corrections." """
    try:
        at: datetime | None = datetime.fromisoformat(kept.confirmed_at) if kept.confirmed_at else None
    except ValueError:
        at = None
    when = at_words(at, today)
    return f"{kept.transcript} used as written{', ' + when if when else ''}: no speaker map and no corrections."


def extract_words(at: datetime | None, today: date, one_run: bool = False) -> str:
    """meeting-extract's done line: "Its extraction is in, 09:31. DocRepo doesn't read it: it's for meeting-reconcile."; for
    a one-run's (release 5.319), "meeting-process wrote the extraction, 09:31, in one run. DocRepo reads only its first
    line."."""
    if at is None:
        return "Its extraction was in, for meeting-reconcile. DocRepo doesn't read it."
    if one_run:
        return f"meeting-process wrote the extraction, {at_words(at, today)}, in one run. DocRepo reads only its first line."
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
    marked reviewed." Just "Settled." when no such file can be read (``app_state`` marks it settled). The newest by its
    stamp, then its ``(n)``: a settle undone and made again that minute (after a separate review of 5.299)."""
    data = next((found for _, found in reversed(meeting_file.settled_records(data_root)) if found.get("digest") == digest),
                None)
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


def changed_words(p: Progress) -> str:
    """The review's caution (release 5.319, decision 1566): the speaker map confirmed after a one-run's record was written,
    and not as proposed, with how many of each; "" when there's nothing to say."""
    return CHANGED_LINE.format(p.changed.words()) if p.changed else ""


# ---- progress (MG9) ----
@dataclass(frozen=True)
class Step:
    """One of the guide's steps: its kind, its state, its title (for the current step, what it waits on: "Speaker map
    ready"), its done line, a line more while it's current (another transcript, an extraction older than the speaker map)
    and, for the speaker map and the record, ``meeting_steps``' step for the file (usable, or why it can't be used); since
    release 5.313 whether the owner is doing it again (``again``). Since release 5.319 (decision 1567) whether it offers
    meeting-process's command first, its own under it (``one_run``: the first step that waits on an agent), and the lead
    over its command when it isn't the step's usual one (``lead``: a one-run under way)."""

    kind: str
    state: str
    title: str
    done: str = ""
    line: str = ""
    file: FileStep | None = None
    again: bool = False
    one_run: bool = False
    lead: str = ""


@dataclass
class Progress:
    """Where a meeting's run is: its steps, and what they were read from (the pack, whether Copilot's folder is set and
    VS Code's workspace knows it, the normalize file, the review, the owner's confirmation, when the record was kept);
    since release 5.298, while the speaker map waits on a file it can use, what in it needs the owner (MG3's gate: none,
    and ``clears``)."""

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
    needs: list[str] = field(default_factory=list)
    #: The meeting workspace's Execute, for step 7 (release 5.315): its cards and where each stands.
    board: meeting_runs.Board | None = None
    #: The step being done again whose new file isn't in yet; and whether a mark was found answered, for the guide to clear
    #: (release 5.313: ``progress`` never writes).
    again: Again | None = None
    again_done: bool = False
    #: What the settle made, while it can be undone (release 5.313, decision 1507), and why it can't be now (1508).
    settled: meeting_file.Settled | None = None
    blocked: list[str] = field(default_factory=list)
    #: Release 5.319 (decisions 1565 and 1566): whether the extraction in Copilot's folder is a one-run's, meeting-process's
    #: and newer than the pack's numbered transcript; and, at the review, how the confirmation differs from what was
    #: proposed when it was made after such a run's record was written (None when it doesn't, or can't be told).
    one_run: bool = False
    changed: meeting_clean.Changed | None = None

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
        """Every step in the run done (or not needed): the proposals settled and packed out (since release 5.299), or the
        record kept with none."""
        return all(s.state in (DONE, NOT_NEEDED) for s in self.shown())

    @property
    def clears(self) -> bool:
        """MG3's gate (release 5.298, decision 1422): the speaker map waits on meeting-normalize's file for the transcript
        the pack reads, as it reads it now, the file can be used, and nothing in it needs the owner. Then DocRepo may
        confirm it as proposed (``meeting_steps.confirm_by_docrepo``), which Process with Copilot does while it's open.
        Never over the owner's own confirmation of that transcript (in the Confirm window, as proposed from the command
        line, or Use it as written): DocRepo replaces only its own (after a separate review)."""
        c, run, pack, kept = self.current, self.run, self.pack, self.confirmed
        owners = (kept is not None and run is not None and kept.fingerprint == run.said.fingerprint
                  and kept.how != meeting_clean.BY_DOCREPO)
        return (c is not None and c.kind == SPEAKERS and c.file is not None and c.file.usable and run is not None
                and pack is not None and run.report.normalize is not None and not self.needs
                and run.said.fingerprint == pack.fingerprint and not owners)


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
    if current is not None and pack is not None:
        current = _one_run_words(current, pack, p)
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


def _one_run_words(current: Step, pack: PackFacts, p: Progress) -> Step:
    """Decision 1567 (release 5.319), for a step that waits on its agent's file (not one being done again, nor one whose
    file is in and can't be used): while a one-run's extraction is in, the step says meeting-process writes its file next,
    over its own command, which finishes the run; else the first step that waits on an agent (meeting-normalize's with a
    transcript, meeting-reconcile's with notes only) offers meeting-process's command first. Not where a transcript that
    reads like a summary has Use it as written first: that card's two ways stay as they are."""
    if current.again or current.file is not None or current.kind not in (NORMALIZE, RECONCILE):
        return current
    if p.one_run:
        return replace(current, lead=MID_RUN[current.kind])
    first = RECONCILE if pack.mode == NOTES_ONLY else NORMALIZE
    if current.kind == first and not (pack.no_labels and pack.summary):
        return replace(current, one_run=True)
    return current


def _speaker_map(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str,
                 pack: PackFacts, kept: Confirmed | None, of_pack: bool, today: date, p: Progress,
                 done: list[Step]) -> Step | None:
    """Rules 2 and 3: meeting-normalize's file, then the speaker map, each done one appended to ``done``; the first that
    isn't returned. A transcript with no speaker labels has "No speaker map to make" at step 2, its speaker map not needed,
    until a normalize file comes (MG2); while the speaker map waits on a file it can use, what in it needs the owner is
    ``p.needs`` (MG3)."""
    run: NormalizeRun | None = None
    problem: FileStep | None = None
    try:
        run = meeting_steps.read_run(conn, data_root, settings, model, meeting_id)
    except PackError as e:
        problem = FileStep(meeting_steps.CONFIRM, meeting_id, False, "meeting-normalize's file can't be read", str(e))
    p.run = run
    if _doing(p, NORMALIZE):  # done again (decision 1505): until its file is newer, whatever is confirmed
        if pack.no_labels:
            done.append(Step(SPEAKERS, NOT_NEEDED, NOT_NEEDED_TITLE))
        return _again_step(p, NORMALIZE, today, NO_SPEAKERS if pack.no_labels else "")
    # Rule 2: the file names the transcript the pack reads; rule 3: a confirmation of that transcript is kept, of
    # this file when it's there. A file for another transcript belongs to another run.
    for_pack = run is not None and pack.transcript is not None and run.said.name.casefold() == pack.transcript.casefold()
    if of_pack and kept is not None and kept.how == meeting_clean.NO_SPEAKER_MAP and not (for_pack and run is not None and run.after_skip):
        # Used as written (MG2, release 5.298): no speaker map to make, so step 3 isn't needed, until meeting-normalize
        # writes a file for this transcript since (after a separate review): that one is the owner's to confirm.
        done.append(Step(NORMALIZE, DONE, NO_SPEAKERS, as_written_words(kept, today)))
        done.append(Step(SPEAKERS, NOT_NEEDED, NOT_NEEDED_TITLE))
        return None
    mapped = of_pack and problem is None and (not for_pack or run is None or run.confirmed)
    if not (mapped or for_pack or problem is not None):
        if pack.no_labels:  # MG2: nothing to map; Use it as written, or meeting-normalize for its corrections
            done.append(Step(SPEAKERS, NOT_NEEDED, NOT_NEEDED_TITLE))
            return Step(NORMALIZE, CURRENT, NO_SPEAKERS, line=NO_LABELS.format(pack.transcript))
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
        if file.usable and run is not None:
            p.needs = meeting_steps.nothing_needs_you(run.report, pack.transcript)
        return Step(SPEAKERS, CURRENT, file.title, file=file)
    assert kept is not None
    done.append(Step(SPEAKERS, DONE, TITLES[SPEAKERS], confirmed_words(kept, today, _could_add(conn, data_root, model, run,
                                                                                                kept))))
    return None


def _doing(p: Progress, kind: str) -> bool:
    return p.again is not None and p.again.kind == kind


def _again_step(p: Progress, kind: str, today: date, title: str = "") -> Step:
    assert p.again is not None
    return Step(kind, CURRENT, title or TITLES[kind], line=again_words(p.again, today), again=True)


def _could_add(conn: sqlite3.Connection, data_root: Path, model: Model, run: NormalizeRun | None, kept: Confirmed) -> int:
    """The spellings the owner could still add from a file DocRepo confirmed (MG3): none for any other confirmation, or
    when the file's gone or can't be read."""
    if kept.how != meeting_clean.BY_DOCREPO or run is None or not run.confirmed:
        return 0
    try:
        return meeting_steps.could_add(run, model, tagged.read_labels(conn), vocabulary.read(data_root))
    except (OSError, ValueError):
        return 0


def _agents(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str, pack: PackFacts,
            today: date, p: Progress, done: list[Step]) -> Step | None:
    """The agents' steps and the review, in order (section 5's rules 2 to 6): each done one appended to ``done``; the
    first that isn't is returned as the current step, None when the run is reviewed."""
    folder = settings.copilot_folder or ""
    kept_at = _kept_at(model, data_root, meeting_id)
    p.kept_at = _when(kept_at)
    mark = read_again(conn, meeting_id)
    if mark is not None and not (pack.mode == NOTES_ONLY and mark.kind in NOT_IN_NOTES_ONLY):
        p.again_done = mark.answered(_mtime(_again_file(folder, meeting_id, mark.kind)))
        p.again = None if p.again_done else mark
    changed: meeting_clean.Changed | None = None
    if pack.mode != NOTES_ONLY:
        kept = meeting_clean.read_confirmed(data_root, meeting_id)
        p.confirmed = kept
        of_pack = kept is not None and kept.fingerprint == pack.fingerprint
        # A one-run's extraction (release 5.319, decisions 1565 and 1566): meeting-process's, by its first line, and newer
        # than the pack's numbered transcript, which Prepare writes again only when the transcript read changes.
        ext = _mtime(meeting_record.extract_path(folder, meeting_id))
        numbered = _mtime(pack_path(data_root, meeting_id).parent / meeting_pack.NUMBERED)
        by = extraction_by(folder, meeting_id) if ext is not None else None
        p.one_run = by == meeting_agents.PROCESS_AGENT and ext is not None and numbered is not None and ext >= numbered
        step = _speaker_map(conn, data_root, settings, model, meeting_id, pack, kept, of_pack, today, p, done)
        if step is not None:
            return step
        if _doing(p, EXTRACT):
            return _again_step(p, EXTRACT, today)
        # Rule 4: the extraction is newer than the confirmation. One gone from Copilot's folder counts when a record has
        # been written, or kept, since the speaker map. A one-run's was made from the numbered transcript, so it counts
        # whatever the confirmation's time (release 5.319, decision 1566).
        since = _mtime(meeting_clean.confirmed_path(data_root, meeting_id))
        rec = _mtime(meeting_record.record_path(folder, meeting_id))
        later = since is not None and any(t is not None and t >= since for t in (rec, kept_at))
        extracted = since is not None and ext is not None and (ext >= since or p.one_run)
        if not extracted and not (ext is None and later):
            line = ""
            if ext is not None and by == meeting_agents.PROCESS_AGENT:  # one made for the transcript read before
                line = "The pack's transcript changed after meeting-process read it: send it again."
            elif ext is not None:
                line = "The speaker map changed after meeting-extract read it: send it again."
            return Step(EXTRACT, CURRENT, TITLES[EXTRACT], line=line)
        done.append(Step(EXTRACT, DONE, TITLES[EXTRACT], extract_words(_when(ext), today, p.one_run)))
        base, base_name = (ext if ext is not None else since), "the extraction"
        # The caution (decision 1566): a one-run's record, written before the speaker map was confirmed, and a
        # confirmation of this normalize file that isn't as it proposed. One that can't be set beside its file says nothing.
        run = p.run
        if (p.one_run and kept is not None and run is not None and run.confirmed and rec is not None and since is not None
                and rec < since):
            changed = meeting_clean.changed_from(run.report, kept) or None
    else:
        # The pack's newest file: ``write_pack_file`` writes only what changed, so notes edited since show in
        # ``notes.md`` while ``meeting.md`` stays as it was (after a separate review of 5.297).
        here = pack_path(data_root, meeting_id).parent
        times = [t for t in (_mtime(here / meeting_pack.MEETING), _mtime(here / meeting_pack.NOTES)) if t is not None]
        base, base_name = (max(times) if times else None), "the pack"
    if _doing(p, RECONCILE):
        return _again_step(p, RECONCILE, today)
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
        p.settled = meeting_file.load_settled(conn, review.run.digest, data_root)
        p.blocked = meeting_file.undo_blocked(conn, model, p.settled) if p.settled is not None else []
        return _pack_out(conn, data_root, settings, model, meeting_id, p, done)
    if review.kept and review.record is None and review.proposals is None:
        done.append(Step(REVIEW, DONE, TITLES[REVIEW], f"{kept_words(p.kept_at, today)} No proposals came with it."))
        done.append(Step(PACK_OUT, SKIPPED, TITLES[PACK_OUT]))  # nothing settled, so nothing to pack out (PO9)
        return None
    p.changed = changed
    return Step(REVIEW, CURRENT, TITLES[REVIEW])


def _pack_out(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str,
              p: Progress, done: list[Step]) -> Step | None:
    """Step 7, Pack out (decision 1533): how many of the workspace's cards are done, and whether that's all of them."""
    p.board = board = meeting_runs.read(conn, data_root, settings, model, meeting_id)
    if board.finished:
        done.append(Step(PACK_OUT, DONE, TITLES[PACK_OUT], meeting_runs.done_words(board)))
        return None
    return Step(PACK_OUT, CURRENT, TITLES[PACK_OUT], line=meeting_runs.step_words(board))
