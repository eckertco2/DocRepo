"""Prepare for Copilot (release 5.287, stage I of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md`` and ``docs/mods/meeting-prepare-plan.md``, decisions 1258 to 1261). No Qt.

What the dialog on a meeting's page and in its work window shows and does. Its first state picks the meeting's transcript,
newest first and the newest picked (decision 1259), and the record's tier, Full by default with a transcript and Light
without one, each saying what the record holds (decision 1260). Prepare writes the meeting's pack exactly as ``kb meeting``
does (``meeting_pack.build`` with the transcript and tier picked, docs.db opened read-only), and its result, the dialog's
second state (decision 1261), is the pack's folder, counts only, and the next step in the command's own words
(``cli._meeting_next``). Nothing here holds a word of the meeting's notes or transcript but the transcript's file name.

Since release 5.292 (the small fixes; the design workspace's ``docs/mods/meeting-guide-plan.md``, section 7, MG15) the
next step is DocRepo's own when a step waits on the owner (``meeting_steps.waiting``, read on the same read-only
connection): press Confirm, Keep or Settle on the meeting's bar, as the bar has it. Otherwise it's the command's words, as
before; ``kb meeting`` prints its own line, unchanged, in a terminal.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from docrepo import db, meeting_clean, meeting_pack, meeting_steps, transcripts, vocabulary
from docrepo.config import Settings
from docrepo.dates import long_date, stamp, to_date
from docrepo.meeting_steps import Step
from docrepo.model import Document, Model
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: What each tier's record holds, for its option (decision 1260): the pack's README's words.
TIER_WORDS = {tier: f"{meeting_pack.TIER_SECTIONS[tier]}." for tier in meeting_pack.TIERS}
#: Each tier's default, after its name.
TIER_DEFAULT = {"full": "the default with a transcript", "light": "the default without one"}
#: The line under the picks for a meeting with a transcript and no notes (board 2's card).
TRANSCRIPT_ONLY = ("Only a transcript: there are no notes to reconcile it with, so every follow-up comes to you "
                   "unaccepted.")
#: The pack's own lines the result shows under its counts (``Pack.lines``): a file retired, the clean transcript, a
#: confirmation of another transcript.
REMARKS = ("Retired: ", "Clean transcript: ", "Your confirmation ")
#: A task that isn't a meeting, refused (decision 1258).
NOT_A_MEETING = "{} isn't a meeting: Prepare for Copilot is for a meeting's notes and transcripts."
#: Where the record comes from, by what the run has.
FROM = {meeting_pack.BOTH: "from notes and transcript", meeting_pack.NOTES_ONLY: "from the notes only",
        meeting_pack.TRANSCRIPT_ONLY: "from the transcript only"}
#: The next step when meeting-reconcile's files are still in Copilot's folder but nothing waits on the owner: the record is
#: kept and no proposals wait (release 5.292), so no command is named.
NOTHING_WAITS = "Nothing waits on you: this meeting's record is kept, and it has no proposals left to settle."
#: The next step when a step waits on the owner (release 5.292, MG15): the button on the meeting's bar, as the bar words it
#: (``ui/meeting_bar.py``), not the command.
ON_THE_BAR = {
    meeting_steps.CONFIRM: "Next: press Confirm on the meeting's bar, on its page or in its work window. It checks the file "
                           "first.",
    meeting_steps.KEEP: "Next: press Keep on the meeting's bar, then Settle.",
    meeting_steps.SETTLE: "Next: press Settle on the meeting's bar.",
}


@dataclass(frozen=True)
class Choice:
    """One of the meeting's transcripts, as its radio card says it: its file's name, its turns and speakers as the pack
    reads them (None when it can't be read), when it was added, whether it's the newest, whether the owner's kept
    confirmation is of it as it is now (by the transcript's fingerprint, as the confirmation's own check), and whether
    it's the one picked at first: the one a plain ``kb meeting`` reads (decision 1259 read with 1359)."""

    name: str
    turns: int | None
    speakers: int | None
    added: str
    newest: bool = False
    confirmed: bool = False
    default: bool = False

    def line(self, today: date) -> str:
        """Its second line: "40 turns, 5 speakers · added Thu 10 Dec, 16:20"."""
        if self.turns is None:
            said = "can't be read"
        else:
            speakers = "no speakers" if not self.speakers else _n(self.speakers, "speaker")
            said = f"{_n(self.turns, 'turn')}, {speakers}"
        return f"{said} · added {added_words(self.added, today)}" if self.added else said

    def marks(self) -> str:
        """What follows its name: "· the newest", "· confirmed", or both."""
        return " ".join(["· the newest"] * self.newest + ["· confirmed"] * self.confirmed)


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def added_words(stored: str, today: date) -> str:
    """When a transcript was added, as its card says it: "Thu 10 Dec, 16:20"."""
    try:
        return f"{long_date(to_date(stored), today)}, {stored[11:16]}" if len(stored) >= 16 else long_date(to_date(stored), today)
    except ValueError:
        return stored


def has_notes(model: Model, meeting_id: str) -> bool:
    """Whether the meeting's page has notes of its own, as the pack counts them (``meeting_pack.has_words``)."""
    return meeting_pack.has_words(model.pages.get(meeting_id, ""))


def choices(model: Model, data_root: Path, meeting_id: str) -> list[Choice]:
    """The meeting's transcripts, newest first (decision 1259), each read and numbered as the pack reads it, so its
    counts are the pack's. One that can't be read is listed, its counts None. The one picked at first is the one a plain
    ``kb meeting`` reads (``meeting_pack.run_transcript``, decision 1359): the confirmed one while the meeting has it, else
    the newest; so a transcript added after confirming doesn't move the pack off the confirmed one unless it's picked."""
    found = transcripts.meeting_transcripts(model, meeting_id)
    kept = meeting_clean.read_confirmed(data_root, meeting_id)
    first = meeting_pack.run_transcript(model, data_root, meeting_id)
    out = []
    for i, doc in enumerate(reversed(found)):
        try:
            said = meeting_pack.read_transcript(data_root, meeting_id, doc)
            turns, speakers = len(said.reading.turns), said.reading.speakers
            confirmed = kept is not None and kept.fingerprint == said.fingerprint
        except meeting_pack.PackError:
            turns = speakers = None
            confirmed = False
        out.append(Choice(doc.name, turns, speakers, added_at(model, data_root, meeting_id, doc), i == 0, confirmed,
                          first is not None and doc.name == first.name))
    return out


def added_at(model: Model, data_root: Path, meeting_id: str, doc: Document) -> str:
    """When a transcript was added, as a stored time: its file's time (a transcript's file is written once, when it's
    added, and never over), else its capture's, as docs.db keeps no time of its own for it (Add transcript… files a later
    one on the meeting's notes capture)."""
    try:
        return stamp(datetime.fromtimestamp(transcripts.path_of(data_root, meeting_id, doc.name).stat().st_mtime))
    except (OSError, ValueError, OverflowError):
        c = model.captures.get(doc.capture) if doc.capture else None
        return c.saved if c is not None else ""


def default_tier(has_transcript: bool) -> str:
    """Full with a transcript, Light without one (decisions 1028 and 1260), as ``build`` picks."""
    return "full" if has_transcript else "light"


@dataclass
class Prepared:
    """What Prepare did: the pack, the next step, the result's rows (a name and its words) and the pack's remarks."""

    pack: meeting_pack.Pack
    next_step: str
    rows: list[tuple[str, str]] = field(default_factory=list)
    remarks: list[str] = field(default_factory=list)


def prepare(data_root: Path, settings: Settings, fs: SafeFS, meeting_id: str, tier: str | None = None,
            transcript: str | None = None, when: datetime | None = None) -> Prepared:
    """Write the meeting's pack as ``kb meeting MEETING --tier TIER --transcript NAME`` does (decision 1019): docs.db
    opened read-only and closed after, nothing written to it. ``meeting_pack.PackError`` when it can't be made, and
    ``WriteRefused`` or ``OSError`` when a file can't be written, are the caller's to say. A task that isn't a meeting is
    refused with ``PackError`` (decision 1258), as the dialog refuses it."""
    conn = db.connect_read_only(data_root)
    conn.row_factory = sqlite3.Row
    with closing(conn):
        row = conn.execute("SELECT meeting FROM tasks WHERE id = ?", (meeting_id,)).fetchone()
        if row is not None and not row["meeting"]:
            raise meeting_pack.PackError(NOT_A_MEETING.format(meeting_id))
        pack = meeting_pack.build(conn, data_root, settings, fs, meeting_id, tier, transcript, when)
        step = waiting_step(conn, data_root, settings, pack, when)
    return Prepared(pack, next_step(pack, settings, step, looked=True), rows(pack), remarks(pack))


def waiting_step(conn: sqlite3.Connection, data_root: Path, settings: Settings, pack: meeting_pack.Pack,
                 when: datetime | None = None) -> Step | None:
    """The step waiting on the owner for the meeting just prepared, as its bar finds it (``meeting_steps.waiting``, release
    5.292), on Prepare's read-only connection; None when nothing waits. docs.db is read for it only when one of the
    agents' files the bar acts on is in Copilot's folder (a normalize file for this transcript, a record or proposals).
    A step that can't be found is logged and is the bar's caution step (``meeting_steps.ERROR``), as the bar shows it:
    Prepare never fails for it."""
    if not settings.copilot_folder or not (pack.normalize_waiting or pack.record_waiting or pack.proposals_waiting):
        return None
    try:
        return meeting_steps.waiting(conn, data_root, settings, Model(conn), pack.meeting, (when or datetime.now()).date())
    except Exception as e:  # noqa: BLE001 - the next step's words never stop Prepare, as the bar never stops a page
        log.exception("Prepare: the step waiting for %s couldn't be found", pack.meeting)
        return Step(meeting_steps.ERROR, pack.meeting, False, meeting_steps.ERROR_TITLE, "DocRepo's log says why.",
                    (type(e).__name__,))


def next_step(pack: meeting_pack.Pack, settings: Settings, step: Step | None = None, looked: bool = False) -> str:
    """The next step. With a step waiting on the owner (``waiting_step``, release 5.292, MG15), DocRepo's own: the button to
    press on the meeting's bar (``ON_THE_BAR``), or, for a file the bar can't use or a step it couldn't find, the bar's own
    title and line. A normalize file written for another transcript isn't offered for Confirm, as confirming it would
    move the pack back to that one (release 5.287): the step is the transcript just read's, whatever else waits. With the
    step looked for (``looked``) and none waiting while meeting-reconcile's files are still in Copilot's folder, the record
    is kept and no proposals wait: ``NOTHING_WAITS``, no command. Otherwise ``kb meeting``'s own words (release 5.283's
    ``cli._meeting_next``, decision 1371), shared so the two never differ."""
    from docrepo.cli import _meeting_next  # the command's words; cli is the larger module, so it's read only here

    if step is not None and step.kind == meeting_steps.CONFIRM and not pack.normalize_waiting:
        return _meeting_next(replace(pack, record_waiting=False, proposals_waiting=False), settings)
    if step is not None:
        if step.usable and step.kind in ON_THE_BAR:
            return ON_THE_BAR[step.kind]
        return f"{step.title}. {step.line}"
    if looked and settings.copilot_folder and (pack.record_waiting or pack.proposals_waiting):
        return NOTHING_WAITS
    return _meeting_next(pack, settings)


def rows(pack: meeting_pack.Pack) -> list[tuple[str, str]]:
    """What's in the pack, as the result says it: counts only, as ``kb meeting`` prints them (decision 1020)."""
    said = (f"{pack.transcript}, read as {pack.format}: {_n(pack.turns, 'turn')}, {_n(pack.speakers, 'speaker')}"
            if pack.transcript else "None")
    notes = _n(pack.blocks, "block") if pack.blocks else "None"
    vocab = f"{_n(pack.vocabulary, 'row')}, {pack.vocabulary_file} from {vocabulary.SHOWN}"
    if pack.vocabulary_made:
        vocab += ", made it"
    if pack.vocabulary_problems:
        vocab += "; " + meeting_pack._unread(pack.vocabulary_problems)
    return [("Record", f"{pack.tier.capitalize()}, {FROM.get(pack.mode, pack.mode)}"),
            ("Transcript", said),
            ("Notes", f"{notes}. Attendees: {pack.attendees}, {pack.attendees_known} in People, {pack.attendees_from}"),
            ("Vocabulary", f"{vocab}. People: {pack.people}")]


def remarks(pack: meeting_pack.Pack) -> list[str]:
    """The pack's own lines about a file retired, the clean transcript, or a confirmation of another transcript ("Your
    confirmation is for an earlier transcript: confirm again."), as ``Pack.lines`` words them."""
    return [line for line in pack.lines() if line.startswith(REMARKS)]
