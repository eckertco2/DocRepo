"""A meeting's pack (release 5.234, stage B of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decisions 1017 to 1036, chiefly 1019 to 1023 and 1028). No Qt.

``build`` writes ``System\\Agent\\meetings\\<meeting ID>\\`` in the data root: what the meeting agents read to turn a
meeting's notes and transcript into a cited meeting record. It reads DocRepo's records only, from a docs.db it may open
read-only, and writes the pack, the data root's agent files (``docrepo.agent_files``: since release 5.288 the meeting
agents' among them, decision 1401; the agent's folder's own fixed files until then, now retired) and
``Config\\vocabulary.md`` when it's missing (``docrepo.vocabulary``, release 5.244), nothing else:

- ``README.md``: what's here, the tier, the steps, and which file each agent writes where;
- ``meeting.md``: the meeting's ID, name, day, home task, attendees (decision 1021), tier and what the run has;
- ``notes.md``: its notes page as text, each block a capture added led by that capture's ID;
- ``transcript_numbered.md``: its newest transcript, or the one named, in numbered turns (``docrepo.turns``, release
  5.233);
- ``people.md``: People, with their aliases, roles and groups;
- ``vocabulary.md``: People's aliases, the tag list and the owner's ``Config\\vocabulary.md`` (release 5.244), as one
  table: each name, tag and term, how else it's written and what transcripts have heard it as.

Every file starts with ``agent_pack.DATA_LINE``. A run rewrites the pack in place; a file it no longer uses is retired
(rewritten as one line saying why), never deleted. ``extract\\transcript_clean.md`` is written from the owner's
confirmation of this transcript's normalize file (``Imports\\<meeting ID>-confirmed.json``, ``docrepo.meeting_clean``,
release 5.247), so the same confirmation makes the same file; without one it's left alone while the transcript is the
same, and retired when it changes.

Since release 5.299 (stage J, decision 1452) Pack out, the guide's step 7, writes more files here once the proposals are
settled (``docrepo.meeting_email``): ``email.md``, ``record.md`` and ``settled.md``, and since release 5.315 (decision 1524)
``run-<task ID>.md`` for each task asked for in the workspace's Execute (``docrepo.meeting_runs``). A run leaves them alone; with no settled file left for the meeting (Settle undone), it retires them.

The pack is captured content: the log says IDs and counts only, and ``Pack.lines`` no title, name or words.
"""
from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from docrepo import (
    agent_files,
    agent_pack,
    items,
    markup,
    meeting_check,
    meeting_clean,
    notes_page,
    tagged,
    transcripts,
    turns,
    vocabulary,
)
from docrepo.config import Settings
from docrepo.model import Document, Model, Task
from docrepo.safe_fs import SafeFS
from docrepo.save import follow_up_home

log = logging.getLogger(__name__)

#: Where meetings' packs go in the agent's folder.
FOLDER = "meetings"
#: The record's two tiers (decision 1028): light by default without a transcript, full with one.
TIERS = ("light", "full")
TIER_SECTIONS = {
    "light": "Abstract, Decisions and leanings, Follow-ups, Conflicts and unresolved details, and Vocabulary additions",
    "full": "Abstract, Background (what the meeting explained), Timeline (when the meeting recounts events), Findings, "
            "Hypotheses, Decisions and leanings, "
            "Follow-ups, Conflicts and unresolved details, and Vocabulary additions",
}
#: What a run has to work from.
BOTH, NOTES_ONLY, TRANSCRIPT_ONLY = "notes and transcript", "notes only", "transcript only"
#: The pack's files, in the order the README lists them.
README, MEETING, NOTES, NUMBERED, PEOPLE, VOCABULARY = (
    "README.md", "meeting.md", "notes.md", "transcript_numbered.md", "people.md", "vocabulary.md")
CLEAN = Path("extract") / "transcript_clean.md"
#: The owner's answers to meeting-normalize's questions, for meeting-reconcile (release 5.267, decision 1248).
ANSWERS = Path("extract") / "answers.md"
#: How many of the notes' first lines an Attendees line is looked for in (decision 1021).
ATTENDEE_LINES = 10

_ATTENDEES = re.compile(r"^\s*(?:[-*+]\s+)?attendees\s*:\s*(.*)$", re.I)
_STORED_PERSON = re.compile(r"^@?\[([^\]\n]+)\]\((P\d+)\)$")
_SPLIT = re.compile(r"\s*(?:[,;]|&|\band\b)\s*", re.I)
_ISO_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2}) ")
_FINGERPRINT = re.compile(r"^- \*\*Transcript fingerprint:\*\* (\S+)$", re.M)


class PackError(ValueError):
    """A pack that can't be made, with a line saying why."""


@dataclass
class Attendee:
    """One attendee: their name as written, and their person's ID when People has them."""

    written: str
    person: str | None = None


@dataclass
class Pack:
    """What ``build`` did: the pack's folder and counts, for the command to print."""

    folder: Path
    meeting: str
    tier: str
    mode: str
    transcript: str | None = None
    format: str | None = None
    turns: int = 0
    speakers: int = 0
    blocks: int = 0
    attendees: int = 0
    attendees_known: int = 0
    attendees_from: str = ""
    people: int = 0
    vocabulary: int = 0
    #: The vocabulary's rows with words from ``Config\vocabulary.md``, the line numbers of its rows that couldn't be read,
    #: and whether this run made the file (release 5.244).
    vocabulary_file: int = 0
    vocabulary_problems: list[int] = field(default_factory=list)
    vocabulary_made: bool = False
    written: list[str] = field(default_factory=list)
    retired: list[tuple[str, str]] = field(default_factory=list)
    #: The agent's folder's old files that couldn't be retired this run (release 5.288), and why, in words; each is
    #: tried again at the next start or ``kb meeting``.
    not_retired: int = 0
    not_retired_why: str = ""
    #: The clean transcript (release 5.247): "made" (written this run from the owner's confirmation), "kept" (as it was),
    #: "other transcript" (the confirmation kept is for another transcript), or "" (none). With a confirmation used, when
    #: it was made and how many of its corrections were made and skipped.
    clean: str = ""
    confirmed_at: str = ""
    corrections_made: int = 0
    corrections_skipped: int = 0
    #: With "other transcript", the transcript the kept confirmation is of (release 5.276).
    confirmed_for: str = ""
    #: The digest of the normalize file the confirmation used was made from ("" for one kept before release 5.286).
    confirmed_source: str = ""
    confirmed_how: str = ""
    #: The meeting's newest transcript, when a run with none named read the confirmed one and there's a newer one
    #: (release 5.276, decision 1359).
    newer: str | None = None
    #: A normalize file for this meeting waits in Copilot's folder, and no confirmation of this transcript is kept, or the
    #: one kept is of an earlier file (its digest isn't this file's: release 5.286, as Process with Copilot has it).
    normalize_waiting: bool = False
    #: How many of the owner's answers ``extract/answers.md`` holds (release 5.267).
    answers: int = 0
    #: meeting-reconcile's record and proposals, and meeting-extract's extraction, are in Copilot's folder (release
    #: 5.267). The extraction is only looked for, never read.
    record_waiting: bool = False
    proposals_waiting: bool = False
    extract_waiting: bool = False

    def lines(self) -> list[str]:
        """At most ten lines, with no title, name or words of the meeting (decision 1020)."""
        out = [f"Pack ready: {self.folder}",
               f"Meeting {self.meeting}: tier {self.tier}, {self.mode}."]
        if self.transcript:
            out.append(f"Transcript: {self.transcript}, read as {self.format}: {_n(self.turns, 'turn')}, "
                       f"{_n(self.speakers, 'speaker')}.")
        out.append(f"Notes: {_n(self.blocks, 'block')}. Attendees: {self.attendees} ({self.attendees_known} in People), "
                   f"{self.attendees_from}.")
        words = f"Vocabulary: {_n(self.vocabulary, 'row')}, {self.vocabulary_file} from {vocabulary.SHOWN}"
        if self.vocabulary_made:
            words += ", made it"
        if self.vocabulary_problems:
            words += "; " + _unread(self.vocabulary_problems)
        out.append(f"People: {self.people}. {words}.")
        out.append(f"Files written: {len(self.written)} (the rest were as they were).")
        if self.retired:
            out.append("Retired: " + "; ".join(f"{name} ({why})" for name, why in self.retired) + ".")
        if self.not_retired:
            out.append(f"Not retired: {_n(self.not_retired, 'old agent file')} of System\\Agent, "
                       f"{self.not_retired_why}; DocRepo tries again at its next start.")
        if self.clean in ("made", "kept") and self.confirmed_at:
            skipped = (f"; {_n(self.corrections_skipped, 'correction')} no longer found, skipped"
                       if self.corrections_skipped else "")
            answered = f"; {_n(self.answers, 'answer')} in {ANSWERS.as_posix()}" if self.answers else ""
            out.append(f"Clean transcript: from your confirmation of {self.confirmed_at}{skipped}{answered}.")
        elif self.clean == "other transcript" and self.confirmed_for.casefold() != (self.transcript or "").casefold():
            out.append(f"Your confirmation is of {self.confirmed_for}, not {self.transcript}: have meeting-normalize "
                       "normalize this one, then confirm it.")
        elif self.clean == "other transcript":
            out.append("Your confirmation is for an earlier transcript: confirm again.")
        if self.newer:
            out.append(f"A newer transcript is on the meeting, {self.newer}: this run read the one you confirmed. Add "
                       f"--transcript {self.newer} to read the newer one.")
        return out[:10]


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _unread(lines: list[int]) -> str:
    """The vocabulary file's rows that couldn't be read, by line number: at most five, then "…"."""
    shown = [str(n) for n in lines[:5]]
    if len(lines) > 5:
        listed = ", ".join(shown) + "…"
    else:
        listed = shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"
    return f"{len(lines)} of its rows can't be read ({'line' if len(lines) == 1 else 'lines'} {listed})"


# ---- what the pack reads ----
def _cell(text: str) -> str:
    """Text for a table's cell: one line, a ``|`` escaped."""
    return " ".join(str(text).split()).replace("|", "\\|")


def notes_text(page: str) -> tuple[str, int]:
    """A notes page as text for the pack, and how many blocks a capture added: each such block led by its capture's ID
    in bold, then the caption's words; headings one level down; file, picture and task lines as their words; change and
    set lines as their words and what they did; tables as kept; text as its words, with its list markers and ticks.
    Links aren't kept, so nothing here is an address or a path. A task line names its task as "(task T000021)", never in
    brackets, so it can't be read as a turn's citation."""
    out, blocks = [], 0
    for x in notes_page.lines_of(page):
        if x.kind == "caption":
            blocks += 1
            if out and out[-1].strip():
                out.append("")
            out.append(f"**{x.ref}** · {x.text}")
        elif x.kind == "heading":
            out.append(f"{'#' * (x.level + 1)} {x.text}")
        elif x.kind == "file":
            out.append(f"- {x.text}")
        elif x.kind in ("picture", "attachment"):
            out.append(f"{'  ' * (x.level - 1)}- {'Picture: ' if x.kind == 'picture' else ''}{x.text}")
        elif x.kind == "task":
            out.append(f"- {x.text} (task {x.ref})")
        elif x.kind in ("change", "set"):
            words = notes_page.DOT.join(w for w in (x.text, x.did) if w)
            out.append(f"{'  ' * (x.level - 1) + '- ' if x.level > 0 else ''}{words}")
        elif x.kind in ("pointer", "lead"):
            out.append(f"_{x.text}_")
        elif x.kind == "row":
            out.append(x.text)
        else:  # its words, list markers and ticks kept, marks and escapes taken off
            out.append(items.unstore(markup.to_plain(x.text)))
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out), blocks


def has_words(page: str) -> bool:
    """Whether a notes page holds notes: words someone wrote (text, a table, a task or change line, a heading that isn't
    a day's), not only the captions, day headings and file lines a capture's block starts with, which a meeting with only
    a transcript has."""
    for x in notes_page.lines_of(page):
        if x.kind in ("text", "row", "task", "change", "set") and x.text.strip():
            return True
        if x.kind == "heading" and x.text.strip() and notes_page.day_of(x.text) is None:
            return True
    return False


def _people_by_name(model: Model) -> dict[str, str]:
    """Every person's name and alias, folded, to their ID; a name two people share matches neither."""
    seen: dict[str, set[str]] = {}
    for p in model.people.values():
        for name in (p.name, *p.aliases):
            if name.strip():
                seen.setdefault(name.strip().casefold(), set()).add(p.id)
    return {name: next(iter(ids)) for name, ids in seen.items() if len(ids) == 1}


def attendees_line(page: str) -> str | None:
    """The markup after "Attendees:" on a line among the notes' first ten lines of words, or None (decision 1021)."""
    seen = 0
    for x in notes_page.lines_of(page):
        if x.kind in ("caption", "pointer", "lead") or not x.text.strip():
            continue
        seen += 1
        if seen > ATTENDEE_LINES:
            return None
        if x.kind == "text":
            m = _ATTENDEES.match(x.text) or _ATTENDEES.match(markup.to_plain(x.text))
            if m:
                return m.group(1)
    return None


def attendees(model: Model, t: Task, page: str) -> tuple[list[Attendee], str]:
    """The meeting's attendees, and where they came from (decision 1021): the notes' Attendees line, names as typed,
    matched to People by name or alias; without one, the meeting's leads and assignees; without those, none."""
    line = attendees_line(page)
    if line is not None:
        names = _people_by_name(model)
        found: list[Attendee] = []
        for piece in _SPLIT.split(line):
            piece = piece.strip()
            stored = _STORED_PERSON.match(piece)
            if stored and stored.group(2) in model.people:
                found.append(Attendee(stored.group(1), stored.group(2)))
                continue
            written = markup.to_plain(piece).strip().lstrip("@").strip(" *_")
            if written.rstrip("."):
                found.append(Attendee(written, names.get(written.casefold()) or names.get(written.rstrip(".").casefold())))
        if found:
            return found, "from the notes' Attendees line"
    people = list(dict.fromkeys([*t.leads, *t.assignees]))
    if people:
        return ([Attendee(model.people[p].name if p in model.people else p, p if p in model.people else None) for p in people],
                "the meeting's leads and assignees")
    return [], "none listed"


def meeting_day(model: Model, t: Task) -> str:
    """The meeting's day: the one its name starts with (release 5.216), else the day its first notes were saved, else
    its Start, Due or the day it was made."""
    m = _ISO_DAY.match(t.title)
    if m:
        return m.group(1)
    held = transcripts.holders(model, t.id)
    if held:
        return min(c.saved for c in held)[:10]
    return (t.start or t.due or t.created or "")[:10]


# ---- the files ----
def _head(title: str) -> list[str]:
    return [agent_pack.DATA_LINE, "", f"# {title}", ""]


def _readme(meeting_id: str, tier: str, mode: str, when: datetime) -> str:
    out = _head(f"Meeting pack {meeting_id}")
    out += [f"DocRepo wrote this folder for one meeting, from its records, on {when:%Y-%m-%d} at {when:%H:%M}. It's "
            "rewritten in place each time the meeting is prepared again. Nothing here is deleted: a file no longer used is "
            "rewritten as one line saying why.", "",
            f"- **Tier:** {tier}. The record's sections: {TIER_SECTIONS[tier]}.",
            f"- **What this run has:** {mode}.", ""]
    if mode == NOTES_ONLY:
        out += ["The meeting has no transcript: there are no turns to number, no speakers to map and nothing to extract. "
                "The record is written from the notes alone, citing [N].", ""]
    elif mode == TRANSCRIPT_ONLY:
        out += ["The meeting has no notes: nothing is reconciled. The record comes from the transcript alone, and every "
                "follow-up comes to the owner unaccepted.", ""]
    out += ["## The files", "", "| File | Holds |", "|---|---|",
            f"| `{MEETING}` | The meeting: its ID, name, day, home task, attendees, the tier and what this run has |",
            f"| `{NOTES}` | Its notes page as text. Each block a capture added starts with that capture's ID in bold. Cite it as [N] |",
            f"| `{NUMBERED}` | Its transcript, a turn a block, each led by its ID (T001, T002…), its words exactly as transcribed. "
            "Cite a turn as [T014] |",
            f"| `{PEOPLE}` | Everyone in DocRepo's People: ID, name, aliases, role and group |",
            f"| `{VOCABULARY}` | Names, tags and terms, how else they're written and what transcripts have heard them as: "
            "People's aliases, the tag list and the owner's vocabulary file |",
            f"| `{CLEAN.as_posix()}` | The transcript with its speakers named and corrections made, written by DocRepo when the "
            "owner confirms the speaker map. Not there until then |",
            f"| `{ANSWERS.as_posix()}` | The owner's answers to meeting-normalize's questions, from the same confirmation: each "
            "question, its turn and the answer. Not there when there are none |",
            "", "## The steps", "",
            f"DocRepo walks the owner through these steps in Process with Copilot, on the meeting's page or in its work "
            f"window, and moves on by itself as each file lands (or at F5 there). The meeting agents are with DocRepo's "
            f"other agents, in the data root's `.github` folder: in VS Code, open `{agent_files.WORKSPACE_FILE}` at the "
            f"top of the data root, and run each step in a new chat there. This pack is "
            f"`{agent_pack.PACK_ROOT.as_posix()}/{FOLDER}/{meeting_id}/` from the data root.", "",
            f"1. **meeting-normalize** (`/meeting-normalize {meeting_id}` in a new chat) reads this pack and writes "
            f"`{meeting_id}-normalize.json` in Copilot's folder: the speaker map, corrections and questions.",
            # Release 5.297 (the guide plan's 4a): the step in Process with Copilot first, the command after it as the
            # other way.
            f"2. The owner confirms the speaker map in DocRepo: Confirm…, at The speaker map in Process with Copilot (or, "
            f"in a terminal, `kb meeting {meeting_id} --confirm-as-proposed`, which checks them first). Either writes "
            f"`{CLEAN.as_posix()}` here.",
            f"3. **meeting-extract** (`/meeting-extract {meeting_id}` in a new chat) reads only `{CLEAN.as_posix()}`, blind "
            f"to the notes, and writes `{meeting_id}-extract.md` in Copilot's folder.",
            f"4. **meeting-reconcile** (`/meeting-reconcile {meeting_id}` in a new chat) reads the notes, the clean "
            f"transcript, the owner's answers and the extraction, and writes `{meeting_id}-record.md` and "
            f"`{meeting_id}-proposals.json` in Copilot's folder.",
            f"5. The owner keeps the record and settles its proposals in DocRepo: Keep and settle…, at Review the record "
            f"and its proposals in Process with Copilot (or, in a terminal, `meeting-keep {meeting_id}`, which checks the "
            "record first and keeps it; the proposals are settled only in DocRepo).",
            f"6. Pack out: the owner asks for the summary email, and for an email or a document for each task they pick, in "
            f"the meeting's workspace in DocRepo, in Execute, which writes `email.md` (what to draft), `record.md` (the record "
            f"kept), `settled.md` (what was settled) and `run-<task ID>.md` (one task's ask, and what may be read for it) here. "
            f"**meeting-email** (`/meeting-email {meeting_id}` in a new chat) reads `email.md` and the run files it lists, with "
            f"`{MEETING}` and `{PEOPLE}`, and writes `{meeting_id}-email.json` and a `<task ID>-email.json` each in Copilot's "
            f"folder. A task the owner lets Copilot search has a chat of its own: `/meeting-email {meeting_id} <task ID>`. The "
            "owner reads each draft on its card, and opens an email in Outlook from there, to change its words and send it, or "
            "saves a document on its task; nothing is sent but by the owner.", "",
            "Steps 1 to 3 are skipped when the meeting has no transcript.", "",
            # Release 5.319 (a meeting processed in one run, decision 1563): the one chat that does steps 1, 3 and 4.
            f"**In one run:** **meeting-process** (`/meeting-process {meeting_id}` in a new chat) does steps 1, 3 and 4 in "
            f"one chat, in another order: the extraction first, from `{NUMBERED}`, before it reads the notes; then the "
            f"speaker map; then the record and its proposals. It writes the same four files. The owner confirms the speaker "
            f"map (step 2) after it, so while it runs there's no `{CLEAN.as_posix()}` and no `{ANSWERS.as_posix()}`."]
    return "\n".join(out) + "\n"


def _meeting(model: Model, t: Task, home: str, tier: str, mode: str, transcript: str | None, reading: turns.Reading | None,
             blocks: int, who: list[Attendee], who_from: str, me: str | None, fingerprint: str) -> str:
    out = _head(f"Meeting {t.id}")
    out += [f"- **Name:** {_cell(t.title)}",
            f"- **Day:** {meeting_day(model, t) or 'not known'}",
            f"- **Home task:** {home}, {_cell(model.task(home).title)}"
            + (" (the meeting itself)" if home == t.id else "") + ". Follow-ups go under it, or under a task the notes name",
            f"- **Tier:** {tier}",
            f"- **What this run has:** {mode}"]
    if transcript and reading is not None:
        out.append(f"- **Transcript:** {transcript}, read as {reading.format}: {len(reading.turns)} turns, "
                   f"{reading.speakers} speaker labels")
    else:
        out.append("- **Transcript:** none")
    out += [f"- **Notes:** {_n(blocks, 'block')}",
            f"- **The owner:** {me} in People" if me and me in model.people else "- **The owner:** not set in DocRepo",
            f"- **Transcript fingerprint:** {fingerprint}", "", "## Attendees", ""]
    if who:
        out += [f"{who_from[0].upper()}{who_from[1:]}.", "", "| As written | Person |", "|---|---|"]
        out += [f"| {_cell(a.written)} | {a.person + ' ' + _cell(model.people[a.person].name) if a.person else 'not in People'} |"
                for a in who]
    else:
        out.append("None listed: the notes have no Attendees line, and the meeting has no leads or assignees. Ask the owner.")
    return "\n".join(out) + "\n"


def _notes(meeting_id: str, text: str) -> str:
    out = _head(f"Notes of {meeting_id}")
    out.append("The meeting's notes page as text. Each block a capture added starts with that capture's ID in bold. "
               "Cite the notes as [N].")
    out += ["", text] if text.strip() else ["", "This meeting has no notes."]
    return "\n".join(out) + "\n"


def _numbered(meeting_id: str, name: str, reading: turns.Reading) -> str:
    out = _head(f"Transcript of {meeting_id}, in numbered turns")
    out.append(f"{name}, read as {reading.format}: {len(reading.turns)} turns. Each turn is its ID, the speaker as "
               "transcribed and the time where the transcript has them, then its words exactly as transcribed. Cite a "
               "turn by its ID, as [T001].")
    if reading.unplaced:
        out.append(f"{reading.unplaced} lines no format placed are kept in the turn before them.")
    out += ["", turns.numbered(reading.turns)]
    return "\n".join(out).rstrip("\n") + "\n"


def _people(model: Model, me: str | None) -> tuple[str, int]:
    out = _head("People")
    out.append("Everyone in DocRepo's People." + (f" The owner is {me}." if me and me in model.people else ""))
    out += ["", "| ID | Name | Aliases | Role | Group | Status |", "|---|---|---|---|---|---|"]
    people = sorted(model.people.values(), key=lambda p: p.id)
    out += [f"| {p.id} | {_cell(p.name)} | {_cell('; '.join(p.aliases))} | {_cell(p.role or '')} | {_cell(p.group or '')} | "
            f"{p.status} |" for p in people]
    return "\n".join(out) + "\n", len(people)


def vocabulary_rows(model: Model, conn: sqlite3.Connection, file: vocabulary.Vocabulary) -> list[vocabulary.Row]:
    """The pack's vocabulary as rows: People with aliases and the tag list's glossary tags, joined with the owner's
    vocabulary file (release 5.244). The normalize file's check matches a correction against the same rows (release
    5.247)."""
    rows = [vocabulary.Row(p.name, "person", list(p.aliases), [], p.role or "", ["People"])
            for p in sorted(model.people.values(), key=lambda p: p.id) if p.aliases]
    rows += [vocabulary.Row(lb.label, "tag", list(lb.aliases), [], lb.description, ["tag list"])
             for lb in tagged.read_labels(conn) if lb.status == "glossary"]
    return vocabulary.join(rows, file)


def _vocabulary(model: Model, conn: sqlite3.Connection, file: vocabulary.Vocabulary) -> tuple[str, int, int]:
    """The pack's ``vocabulary.md``: its text, its rows, and how many of them have words from the owner's file."""
    out = _head("Vocabulary")
    out += ["Names, tags and terms, how else they're written, and what transcripts have heard them as: People's aliases, "
            "the tag list and the owner's vocabulary file. Heard as is what a transcript has been known to mishear a term "
            "as. Use it to recognise what the transcript misheard, never to change a unit or a number.", "",
            "| Term | Kind | Also written | Heard as | What it is | From |", "|---|---|---|---|---|---|"]
    joined = vocabulary_rows(model, conn, file)
    out += [f"| {_cell(r.term)} | {_cell(r.kind)} | {_cell('; '.join(r.also_written))} | {_cell('; '.join(r.heard_as))} | "
            f"{_cell(r.what)} | {'; '.join(r.sources)} |" for r in joined]
    return "\n".join(out) + "\n", len(joined), sum(1 for r in joined if vocabulary.FROM_FILE in r.sources)


@dataclass(frozen=True)
class Said:
    """A meeting's transcript as the pack reads it (release 5.247, shared by the pack and the normalize file's check, so
    the check reads exactly what the pack numbered): its file's name, its text, its turns and its fingerprint."""

    name: str
    text: str
    reading: turns.Reading
    fingerprint: str


def fingerprint_of(name: str, text: str) -> str:
    """A transcript's fingerprint: the first 12 hex characters of the SHA-256 of its name and text."""
    return hashlib.sha256(f"{name}\n{text}".encode()).hexdigest()[:12]


def choose_transcript(model: Model, meeting_id: str, name: str | None = None) -> Document | None:
    """The meeting's transcript a run reads: the one named (case aside), else its newest; None when it has none. A name
    it hasn't got raises ``PackError``, listing the ones it has."""
    found = transcripts.meeting_transcripts(model, meeting_id)
    if name and name.strip():
        chosen = next((d for d in found if d.name.casefold() == name.strip().casefold()), None)
        if chosen is None:
            names = ", ".join(d.name for d in found) or "none"
            raise PackError(f"{meeting_id} has no transcript named {name.strip()}. Its transcripts: {names}.")
        return chosen
    return found[-1] if found else None


def run_transcript(model: Model, data_root: Path, meeting_id: str, name: str | None = None) -> Document | None:
    """The transcript a run reads (release 5.276, decision 1359): the one named, else the one the owner's kept
    confirmation is of while the meeting still has it, else the newest. So a transcript added after confirming doesn't
    take the pack, its check or Keep off the confirmed one; ``--transcript`` names it to move to it."""
    if name and name.strip():
        return choose_transcript(model, meeting_id, name)
    found = transcripts.meeting_transcripts(model, meeting_id)
    kept = meeting_clean.read_confirmed(data_root, meeting_id)
    if kept is not None:
        confirmed = next((d for d in found if d.name.casefold() == kept.transcript.casefold()), None)
        if confirmed is not None:
            return confirmed
    return found[-1] if found else None


def read_transcript(data_root: Path, meeting_id: str, doc: Document) -> Said:
    """A transcript's file read and numbered in turns. One that can't be read raises ``PackError``."""
    path = transcripts.path_of(data_root, meeting_id, doc.name)
    try:
        said = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        raise PackError(f"{doc.name} can't be read from {meeting_id}'s Files folder ({e.strerror or e}).") from None
    return Said(doc.name, said, turns.read(said), fingerprint_of(doc.name, said))


def _old_fingerprint(path: Path) -> str | None:
    try:
        m = _FINGERPRINT.search(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    return m.group(1) if m else None


def _normalize_since(settings: Settings, meeting_id: str, source: str) -> bool:
    """meeting-normalize's file was written again since the confirmation kept was made from it (release 5.286): its digest
    isn't the one kept. A confirmation with no digest (kept before 5.286) counts, as in Process with Copilot; a file that
    can't be read waits, so the next step's check says why."""
    if not source:
        return False
    try:
        text = meeting_check.read_normalize(settings.copilot_folder, meeting_id)
    except PackError:
        return True
    return text is not None and meeting_clean.digest(text) != source


def _written_since_skip(settings: Settings, data_root: Path, pack: Pack) -> bool:
    """meeting-normalize's file was written since the owner used the transcript as written (release 5.298, after a separate
    review): that has no digest, so the file's time against the confirmation's tells."""
    if pack.confirmed_how != meeting_clean.NO_SPEAKER_MAP:
        return False
    try:
        return (meeting_check.normalize_path(settings.copilot_folder, pack.meeting).stat().st_mtime
                > meeting_clean.confirmed_path(data_root, pack.meeting).stat().st_mtime)
    except OSError:
        return False


def _clean_transcript(pack: Pack, fs: SafeFS, data_root: Path, said: Said | None, when: datetime) -> None:
    """The clean transcript (decision 1032, release 5.247): written from the owner's confirmation when it's of this
    transcript, through ``write_pack_file``, so the same confirmation leaves the file, and its time, as they were.
    Otherwise it's left alone while the transcript is the one the last run read, and retired when that changes; a
    confirmation of another transcript isn't used, and stays in ``Imports`` as it is."""
    folder, meeting_id = pack.folder, pack.meeting
    path = folder / CLEAN
    kept = meeting_clean.read_confirmed(data_root, meeting_id)
    if said is not None and kept is not None and kept.fingerprint == said.fingerprint:
        cleaned = meeting_clean.clean(meeting_id, said.name, said.reading.turns, kept)
        pack.clean = "made" if agent_pack.write_pack_file(fs, path, cleaned.text) else "kept"
        if pack.clean == "made":
            pack.written.append(CLEAN.as_posix())
        pack.confirmed_at, pack.corrections_made, pack.corrections_skipped = kept.confirmed_at, cleaned.made, cleaned.skipped
        pack.confirmed_source, pack.confirmed_how = kept.source, kept.how
        log.info("meeting pack %s: clean transcript %s, %d corrections made, %d skipped", meeting_id, pack.clean,
                 cleaned.made, cleaned.skipped)
        return
    fingerprint = said.fingerprint if said else "none"
    before = _old_fingerprint(folder / MEETING)
    if path.exists() and before is not None and before != fingerprint:
        why = "this run has no transcript" if said is None else "the transcript changed"
        if agent_pack.retire(fs, path, why, when):
            pack.retired.append((CLEAN.as_posix(), why))
    if said is not None and kept is not None:
        pack.clean, pack.confirmed_for = "other transcript", kept.transcript
    elif path.exists() and not agent_pack.is_retired(path):
        pack.clean = "kept"


def _normalize_for(settings: Settings, meeting_id: str, transcript: str) -> bool:
    """Whether meeting-normalize's waiting file is for ``transcript`` (release 5.287): it names it, case aside, or names
    none, or can't be read, so the confirmation's own check says what's wrong with it."""
    try:
        text = meeting_check.read_normalize(settings.copilot_folder, meeting_id)
    except PackError:
        return True
    named = meeting_check.transcript_named(text) if text is not None else None
    return named is None or named.casefold() == transcript.casefold()


def _questions(settings: Settings, model: Model, meeting_id: str, said: Said) -> dict[str, meeting_check.Question]:
    """meeting-normalize's questions, by ID, read again from its file in Copilot's folder and checked as ``--check``
    checks them: only those no problem stopped. None when the file is gone, can't be read or can't be used."""
    if not settings.copilot_folder:
        return {}
    try:
        text = meeting_check.read_normalize(settings.copilot_folder, meeting_id)
    except PackError:
        return {}
    if text is None:
        return {}
    report = meeting_check.check_normalize(text, meeting_id, said.name, said.reading, model.people, set())
    if report.normalize is None:
        return {}
    return {q.id.upper(): q for q in report.normalize.questions if q.ok}


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def answers_text(meeting_id: str, answers: dict[str, str], questions: dict[str, meeting_check.Question]) -> str:
    """``extract/answers.md`` (decision 1248): the data line, a heading, and a line for each question the owner answered,
    in the questions' order: "**Q1** (T030): the question? Answer: the answer." The question's words and turn are the
    normalize file's, when it's still in Copilot's folder; without it, the question's ID alone."""
    def order(qid: str) -> tuple[int, str]:
        digits = "".join(ch for ch in qid if ch.isdigit())
        return (int(digits) if digits else 0, qid)

    out = _head(f"Answers {meeting_id}")
    out += ["The owner's answers to meeting-normalize's questions, from their confirmation of this transcript. Each is the "
            "owner's word: cite it as the turn its question names.", ""]
    for qid in sorted((q for q, a in answers.items() if _one_line(a)), key=order):
        answer = _one_line(answers[qid])
        if answer[-1] not in ".?!":
            answer += "."
        q = questions.get(qid.upper())
        if q is not None and q.question.strip() and not agent_pack.ADDRESS.search(q.question):
            turn = f" ({q.turn})" if q.turn else ""
            out.append(f"- **{_one_line(qid)}**{turn}: {_one_line(q.question)} Answer: {answer}")
        else:
            out.append(f"- **{_one_line(qid)}**: Answer: {answer}")
    return "\n".join(out) + "\n"


def _answers(pack: Pack, fs: SafeFS, data_root: Path, settings: Settings, model: Model, said: Said | None,
             when: datetime) -> None:
    """The owner's answers (decision 1248, release 5.267): from a confirmation of this transcript with answers,
    ``extract/answers.md``, written through ``write_pack_file``; otherwise an earlier one is retired, as the clean
    transcript is."""
    path = pack.folder / ANSWERS
    kept = meeting_clean.read_confirmed(data_root, pack.meeting)
    ours = said is not None and kept is not None and kept.fingerprint == said.fingerprint
    answered = {q: a for q, a in kept.answers.items() if _one_line(a)} if ours and kept is not None else {}
    if said is not None and answered:
        text = answers_text(pack.meeting, answered, _questions(settings, model, pack.meeting, said))
        if agent_pack.write_pack_file(fs, path, text):
            pack.written.append(ANSWERS.as_posix())
        pack.answers = len(answered)
        return
    why = "the owner's confirmation of this transcript has no answers" if ours else "there's no confirmation of this transcript"
    if agent_pack.retire(fs, path, why, when):
        pack.retired.append((ANSWERS.as_posix(), why))


# ---- making one ----
def build(conn: sqlite3.Connection, data_root: Path, settings: Settings, fs: SafeFS, meeting_id: str,
          tier: str | None = None, transcript: str | None = None, when: datetime | None = None) -> Pack:
    """Write a meeting's pack, or write it again (decisions 1019 to 1021): read the meeting, its notes page, its newest
    transcript (or the one named), People, the tag list and the owner's vocabulary file (made first when it's missing,
    release 5.244), and write the pack's six files and the fixed ones, and the clean transcript from the owner's
    confirmation of this transcript when one is kept (release 5.247). Since release 5.288 (decision 1401) the fixed ones
    are the data root's agent files, the meeting agents' among them (``agent_files.write``), and the agent's folder's own
    are retired (``agent_pack.retire_old_files``). ``conn`` may be read-only: nothing is written to docs.db. A task with
    no notes and no transcript is refused with ``PackError``, as is a tier or a transcript that isn't one, and a refused
    run writes nothing."""
    when = when or datetime.now().replace(second=0, microsecond=0)
    model = Model(conn)
    t = model.tasks.get(meeting_id)
    if t is None or t.discarded:
        raise PackError(f"There's no task {meeting_id}.")
    page = model.pages.get(meeting_id, "")
    text, blocks = notes_text(page)
    has_notes = has_words(page)
    if not has_notes:  # only a capture's caption and the transcript's file line: no notes to read
        text, blocks = "", 0
    chosen = run_transcript(model, data_root, meeting_id, transcript)
    if not has_notes and chosen is None:
        raise PackError(f"{meeting_id} has no notes and no transcript: there's nothing to prepare.")
    tier = (tier or ("full" if chosen else "light")).strip().lower()
    if tier not in TIERS:
        raise PackError(f"The tier is light or full, not {tier}.")
    mode = BOTH if has_notes and chosen else NOTES_ONLY if has_notes else TRANSCRIPT_ONLY

    said = read_transcript(data_root, meeting_id, chosen) if chosen is not None else None
    reading = said.reading if said else None
    fingerprint = said.fingerprint if said else "none"

    folder = agent_pack.root_of(data_root) / FOLDER / meeting_id
    pack = Pack(folder, meeting_id, tier, mode, chosen.name if chosen else None, reading.format if reading else None,
                len(reading.turns) if reading else 0, reading.speakers if reading else 0, blocks)
    newest = choose_transcript(model, meeting_id)
    if chosen is not None and newest is not None and newest.name != chosen.name and not (transcript and transcript.strip()):
        pack.newer = newest.name
    # The owner's vocabulary file is made when it's missing (release 5.244), and never changed once there.
    pack.vocabulary_made = vocabulary.ensure(fs, data_root)
    who, pack.attendees_from = attendees(model, t, page)
    pack.attendees, pack.attendees_known = len(who), sum(1 for a in who if a.person)
    _clean_transcript(pack, fs, data_root, said, when)
    _answers(pack, fs, data_root, settings, model, said, when)
    if said is not None and settings.copilot_folder:
        waiting = meeting_check.normalize_path(settings.copilot_folder, meeting_id).is_file()
        # The file waiting is for this transcript (release 5.287: one written for another isn't offered to confirm, as
        # confirming it would move the pack back to that one), and no confirmation of this transcript is kept, or the
        # one kept is of an earlier file (release 5.286).
        pack.normalize_waiting = (waiting and _normalize_for(settings, meeting_id, said.name)
                                  and (not pack.confirmed_at or _normalize_since(settings, meeting_id, pack.confirmed_source)
                                       or _written_since_skip(settings, data_root, pack)))
    if settings.copilot_folder:
        from docrepo import meeting_record  # it reads this module's files

        pack.record_waiting = meeting_record.record_path(settings.copilot_folder, meeting_id).is_file()
        pack.proposals_waiting = meeting_record.proposals_path(settings.copilot_folder, meeting_id).is_file()
        pack.extract_waiting = meeting_record.extract_path(settings.copilot_folder, meeting_id).is_file()

    people_text, pack.people = _people(model, settings.me)
    file = vocabulary.read(data_root)
    pack.vocabulary_problems = file.problems
    vocabulary_text, pack.vocabulary, pack.vocabulary_file = _vocabulary(model, conn, file)
    files: dict[str, str] = {
        README: _readme(meeting_id, tier, mode, when),
        MEETING: _meeting(model, t, follow_up_home(model, meeting_id) or meeting_id, tier, mode, chosen.name if chosen else None, reading,
                          blocks, who, pack.attendees_from, settings.me, fingerprint),
        NOTES: _notes(meeting_id, text),
        PEOPLE: people_text,
        VOCABULARY: vocabulary_text,
    }
    if reading is not None and chosen is not None:
        files[NUMBERED] = _numbered(meeting_id, chosen.name, reading)
    elif agent_pack.retire(fs, folder / NUMBERED, "this run has no transcript", when):
        pack.retired.append((NUMBERED, "this run has no transcript"))
    for name, body in files.items():
        if name != README and agent_pack.write_pack_file(fs, folder / name, body):
            pack.written.append(name)
    from docrepo import meeting_email  # it reads this module's files

    # Pack out's three files (release 5.299, JE2) are left alone while the meeting's proposals are settled, and retired
    # once no settled file is left for it (Settle undone).
    if meeting_email.settled_file(conn, data_root, meeting_id) is None:
        pack.retired += [(name, meeting_email.RETIRED_WHY) for name in meeting_email.retire_ask(fs, folder, when)]
    # The README says when the pack was made, so it's written only when something else was, or when it's missing.
    if pack.written or pack.retired or not (folder / README).exists():
        agent_pack.write_pack_file(fs, folder / README, files[README])
        pack.written.append(README)

    # The meeting agents are the data root's since release 5.288 (decision 1401): written with the reader's and the
    # sorter's, as DocRepo's start writes them, and the agent's folder's own fixed files retired, each as one line.
    pack.written += agent_files.write(fs, data_root, settings.copilot_folder, models=settings.meeting_agents_models)
    old = agent_pack.retire_old_files(fs, data_root, when)  # each file guarded on its own: never a traceback
    if old.retired:
        pack.retired.append((_n(len(old.retired), "old file") + " of System\\Agent", "the meeting agents are in the "
                             f"data root's .github now, opened by {agent_files.WORKSPACE_FILE}"))
    if old.failed:
        pack.not_retired, pack.not_retired_why = len(old.failed), old.why()
    log.info("meeting pack %s: tier %s, %s, %d turns, %d blocks, %d files written, %d retired",
             meeting_id, tier, mode, pack.turns, blocks, len(pack.written), len(pack.retired))
    return pack
