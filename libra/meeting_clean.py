"""The owner's confirmation of a normalize file, and the clean transcript made from it (release 5.247, stage D of meeting
processing; the design workspace's ``docs/mods/meeting-processing-plan.md``, decision 1032). No Qt.

The owner confirms what meeting-normalize proposed (``libra.meeting_check`` has checked it first): who each speaker's
label is, which corrections to make, and the answers to its questions. Only items the check offered are taken. The
confirmation is kept in ``Imports\\<meeting ID>-confirmed.json`` in the data root (JSON, Libra's own), so a pack made
again makes the same clean transcript without asking again; a newer confirmation for the meeting replaces it.

``clean`` makes the pack's ``extract\\transcript_clean.md`` from the meeting's turns and a confirmation: each turn with
the same ID, its speaker's label replaced by the name confirmed (a label left unnamed, and every turn from where the
speakers can't be told apart, keep the transcript's label), and each ticked correction made in its own turn only. Nothing
else in any turn changes. The Confirm window (release 5.286, stage E) makes a confirmation from the owner's picks, starting
from ``starting``; ``kb meeting --confirm-as-proposed`` takes everything as the agent proposed it (``as_proposed``). Since
release 5.286 a confirmation keeps a digest of the normalize file it was made from (``source``), so the meeting's page
knows a file meeting-normalize wrote again waits to be confirmed. Since release 5.298 Process with Copilot confirms a file as
proposed itself when nothing in it needs the owner (``BY_APP``), and keeps a confirmation of a transcript with no
speaker labels used as written (``NO_SPEAKER_MAP``: no speakers, no corrections, no ``source``), whose clean transcript is
the numbered one's turns.

Since release 5.319 (a meeting processed in one run; the design workspace's ``docs/mods/meeting-one-run-plan.md``, decision
1566) ``changed_from`` says how a confirmation differs from what its normalize file proposed, and by how many of each:
meeting-process writes the record before the speaker map is confirmed, so Process with Copilot says so beside a record
written from the map as proposed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from libra import agent_pack, formats, turns
from libra.meeting_check import NUMBER_CHANGED, UNIT_CHANGED, Correction, Normalize, Report, fold, words_pattern
from libra.safe_fs import SafeFS
from libra.tree_files import IMPORTS, MAX_FILE

#: The confirmation's format.
CONFIRMED_FORMAT = "libra-meeting-confirmed-1"
#: How a confirmation was made: as proposed (``kb meeting --confirm-as-proposed``), in the Confirm window, and since
#: release 5.298 (the design workspace's ``docs/mods/meeting-guide-plan.md``) by Libra itself, as proposed, when nothing in
#: the file needed the owner (MG3's gate, ``meeting_steps.nothing_needs_you``), or without a speaker map, a transcript with
#: no speaker labels used as written (MG2, ``meeting_steps.skip_normalize``).
AS_PROPOSED, IN_THE_WINDOW = "as proposed", "in the Confirm window"
BY_APP, NO_SPEAKER_MAP = "as proposed, by Libra: nothing needed the owner", "without a speaker map"
#: ``BY_APP`` as it was kept until release 5.346, read as ``BY_APP``.
_BY_FORMER = BY_APP.replace("Libra", formats.FORMER)
#: The warnings that leave a correction unticked when the Confirm window opens (decisions 1268 and 1269; release 5.286):
#: a number or a unit changes.
HELD = (NUMBER_CHANGED, UNIT_CHANGED)


@dataclass(frozen=True)
class Named:
    """Who a speaker's label is: a person in People (their ID) or not (None), and the name the clean transcript gives."""

    person: str | None
    name: str


@dataclass
class Choices:
    """What the owner picked: for each label, who it is (None keeps the label); the corrections ticked, by their place in
    the file; the answers, by question ID; and the turn from which the speakers can't be told apart."""

    speakers: dict[str, Named | None] = field(default_factory=dict)
    corrections: list[int] = field(default_factory=list)
    answers: dict[str, str] = field(default_factory=dict)
    degraded_from: str | None = None


@dataclass
class Confirmed:
    """A confirmation, as kept: the transcript it's for (its name and the pack's fingerprint of it), the labels named,
    the corrections ticked (in the file's order), the answers, where separation breaks down, when and how; and since release
    5.286 the digest of the normalize file it was made from (``digest``), "" in one kept before."""

    meeting: str
    transcript: str
    fingerprint: str
    speakers: dict[str, Named] = field(default_factory=dict)
    corrections: list[Correction] = field(default_factory=list)
    answers: dict[str, str] = field(default_factory=dict)
    degraded_from: str | None = None
    confirmed_at: str = ""
    how: str = AS_PROPOSED
    source: str = ""


@dataclass(frozen=True)
class Cleaned:
    """The clean transcript's text, and how many of the confirmation's corrections were made and how many skipped (their
    words no longer found in their turn)."""

    text: str
    made: int
    skipped: int


def confirmed_path(data_root: Path, meeting_id: str) -> Path:
    """Where a meeting's confirmation is kept: ``Imports\\<meeting ID>-confirmed.json`` in the data root."""
    return data_root / IMPORTS / f"{meeting_id}-confirmed.json"


def digest(text: str) -> str:
    """A normalize file's digest, as a confirmation keeps it (``source``): the SHA-256 of its text, in hex."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _one_line(text: str) -> str:
    return " ".join(text.split())


# ---- what the owner confirms ----
def as_proposed(report: Report) -> Choices:
    """Everything as the file proposes it, for ``--confirm-as-proposed``: each speaker offered as the file maps it (a
    person by People's name), except one it calls unknown, which keeps its label; every correction offered, ticked; no
    answers; ``degraded_from`` as the file has it. Stopped items are left out. The Confirm window starts from
    ``starting``."""
    n = report.normalize
    if n is None:
        return Choices()
    speakers: dict[str, Named | None] = {
        s.label: None if s.unknown else Named(s.person, s.known_name or s.name) for s in n.speakers if s.ok}
    return Choices(speakers, [i for i, c in enumerate(n.corrections) if c.ok], {}, n.degraded_from)


def starting(report: Report) -> Choices:
    """What the Confirm window starts with (release 5.286, decisions 1268 and 1269): everything as proposed, but a
    correction the check warns changes a number or a unit (``HELD``) is unticked."""
    choices = as_proposed(report)
    held = {f.where for f in report.warnings if f.kind in HELD}
    choices.corrections = [i for i in choices.corrections if f"corrections[{i}]" not in held]
    return choices


def from_confirmed(report: Report, kept: Confirmed) -> Choices:
    """What was confirmed last, as the Confirm window's choices again (release 5.313, decision 1505), for the file the
    confirmation was made from: a label offered and not named in it kept its label, a correction offered and not in it was
    unticked."""
    n = report.normalize
    if n is None:
        return Choices()
    made = {(c.turn, c.original, c.corrected) for c in kept.corrections}
    return Choices({s.label: kept.speakers.get(s.label) for s in n.speakers if s.ok},
                   [i for i, c in enumerate(n.corrections) if c.ok and (c.turn, c.original, c.corrected) in made],
                   dict(kept.answers), kept.degraded_from)


def confirmed(normalize: Normalize, choices: Choices, fingerprint: str, at: datetime, how: str = AS_PROPOSED,
              source: str = "") -> Confirmed:
    """The confirmation to keep, from the owner's choices. Only items the check offered are taken: a choice for a stopped
    item, or for a label, correction or question the file hasn't got, is ignored, as is a blank name or answer.
    ``source`` is the normalize file's ``digest`` (release 5.286)."""
    labels = {s.label for s in normalize.speakers if s.ok}
    speakers = {label: Named(n.person, _one_line(n.name)) for label, n in choices.speakers.items()
                if label in labels and n is not None and n.name.strip()}
    ticked = sorted({i for i in choices.corrections if 0 <= i < len(normalize.corrections) and normalize.corrections[i].ok})
    corrections = [Correction(c.turn, c.original, c.corrected, c.basis) for c in (normalize.corrections[i] for i in ticked)]
    asked = {q.id for q in normalize.questions if q.ok}
    answers = {qid: a.strip() for qid, a in choices.answers.items() if qid in asked and a.strip()}
    return Confirmed(normalize.meeting, normalize.transcript, fingerprint, speakers, corrections, answers,
                     choices.degraded_from, f"{at:%Y-%m-%d %H:%M}", how, source)


# ---- a confirmation beside what was proposed (release 5.319, decision 1566) ----
@dataclass(frozen=True)
class Changed:
    """How a confirmation differs from what its normalize file proposed (``as_proposed``): the labels named differently
    (another person, another name, or a label kept or named that wasn't), the corrections proposed and left unticked,
    those made that weren't proposed, and the answers given. All zero when it's as proposed."""

    names: int = 0
    unticked: int = 0
    ticked: int = 0
    answers: int = 0

    def __bool__(self) -> bool:
        return bool(self.names or self.unticked or self.ticked or self.answers)

    def words(self) -> str:
        """"1 name picked differently, 2 corrections unticked and 1 answer given"; "" when nothing differs."""
        parts = [(self.names, "name", "picked differently"), (self.unticked, "correction", "unticked"),
                 (self.ticked, "correction", "ticked"), (self.answers, "answer", "given")]
        said = [f"{n} {word}{'' if n == 1 else 's'} {what}" for n, word, what in parts if n]
        if len(said) < 2:
            return "".join(said)
        return ", ".join(said[:-1]) + " and " + said[-1]


def changed_from(report: Report, kept: Confirmed) -> Changed:
    """How ``kept`` differs from what the normalize file it was made from proposed (decision 1566), ``report`` being that
    file's check: nothing when the file can't be used. A label is counted when who it is, or the name given, isn't as
    proposed; a correction by its turn and its words; every answer, since none is proposed."""
    n = report.normalize
    if n is None:
        return Changed()
    proposed = confirmed(n, as_proposed(report), kept.fingerprint, datetime(2000, 1, 1))
    labels = {s.label for s in n.speakers if s.ok}
    names = sum(1 for label in labels if proposed.speakers.get(label) != kept.speakers.get(label))
    was = {(c.turn, c.original, c.corrected) for c in proposed.corrections}
    now = {(c.turn, c.original, c.corrected) for c in kept.corrections}
    return Changed(names, len(was - now), len(now - was), len(kept.answers))


# ---- kept in Imports ----
def to_json(c: Confirmed) -> str:
    """The confirmation as kept: its format first, then its fields."""
    data = {"format": CONFIRMED_FORMAT, "meeting": c.meeting, "transcript": c.transcript, "fingerprint": c.fingerprint,
            "confirmed_at": c.confirmed_at, "how": c.how,
            "speakers": {label: {"person": n.person, "name": n.name} for label, n in c.speakers.items()},
            "corrections": [{"turn": x.turn, "original": x.original, "corrected": x.corrected, "basis": x.basis}
                            for x in c.corrections],
            "answers": c.answers, "degraded_from": c.degraded_from}
    if c.source:
        data["source"] = c.source
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def write_confirmed(fs: SafeFS, data_root: Path, c: Confirmed) -> Path:
    """Keep a confirmation, through SafeFS, replacing an earlier one for the meeting: the newest is the one kept."""
    return fs.write_text(confirmed_path(data_root, c.meeting), to_json(c))


def _texts(data: dict[str, Any], keys: tuple[str, ...]) -> list[str] | None:
    """The fields' values, when every one is a string."""
    values = [data.get(k) for k in keys]
    return [v for v in values if isinstance(v, str)] if all(isinstance(v, str) for v in values) else None


def from_json(data: Any, meeting_id: str) -> Confirmed | None:
    """A confirmation from its JSON, or None when it isn't one for this meeting in this format, whole."""
    if not isinstance(data, dict) or formats.format_of(data) != CONFIRMED_FORMAT or data.get("meeting") != meeting_id:
        return None
    fields = _texts(data, ("transcript", "fingerprint", "confirmed_at", "how"))
    speakers, corrections, answers = data.get("speakers"), data.get("corrections"), data.get("answers")
    degraded = data.get("degraded_from")
    if (fields is None or not isinstance(speakers, dict) or not isinstance(corrections, list)
            or not isinstance(answers, dict) or not (degraded is None or isinstance(degraded, str))):
        return None
    named: dict[str, Named] = {}
    for label, n in speakers.items():
        person = n.get("person") if isinstance(n, dict) else None
        if not (isinstance(n, dict) and isinstance(n.get("name"), str) and (person is None or isinstance(person, str))):
            return None
        named[label] = Named(person, n["name"])
    fixes = []
    for x in corrections:
        values = _texts(x, ("turn", "original", "corrected", "basis")) if isinstance(x, dict) else None
        if values is None:
            return None
        fixes.append(Correction(*values))
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in answers.items()):
        return None
    transcript, fingerprint, at, how = fields
    how = BY_APP if how == _BY_FORMER else how
    source = data.get("source")
    return Confirmed(meeting_id, transcript, fingerprint, named, fixes, dict(answers), degraded, at, how,
                     source if isinstance(source, str) else "")


def read_confirmed(data_root: Path, meeting_id: str) -> Confirmed | None:
    """The meeting's kept confirmation, or None when it's missing, can't be read, is of another format or is malformed.
    Never raises."""
    path = confirmed_path(data_root, meeting_id)
    try:
        if not path.is_file() or path.stat().st_size > MAX_FILE:
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    return from_json(data, meeting_id)


# ---- the clean transcript ----
def clean_turns(turn_list: list[turns.Turn], c: Confirmed) -> tuple[list[turns.Turn], int, int]:
    """The clean turns themselves (release 5.267, so the record's check can find a quote in a turn as cleaned), and how
    many of the confirmation's corrections were made and how many skipped.

    A label is replaced by the name confirmed for it, except a label left unnamed and every turn from ``degraded_from``
    on, which keep the transcript's label; a turn with no speaker is as it is. A ticked correction changes only its own
    turn: every match of its words there, case and runs of spaces aside, becomes the corrected words; corrections in
    one turn are made in the file's order. One whose words aren't found any more is skipped, and counted."""
    names = {fold(label): n.name for label, n in c.speakers.items() if n.name.strip()}
    ids = [t.id for t in turn_list]
    cut = ids.index(c.degraded_from) if c.degraded_from in ids else None
    fixes: dict[str, list[Correction]] = {}
    for x in c.corrections:
        fixes.setdefault(x.turn, []).append(x)
    made, skipped = 0, sum(len(v) for k, v in fixes.items() if k not in ids)  # a turn the transcript hasn't got
    out = []
    for i, t in enumerate(turn_list):
        text = t.text
        for x in fixes.get(t.id, []):
            pattern = words_pattern(x.original)
            corrected = _one_line(x.corrected)
            changed, count = pattern.subn(lambda _m, words=corrected: words, text) if pattern else (text, 0)
            if count:
                made, text = made + 1, changed
            else:
                skipped += 1
        speaker = t.speaker
        if speaker and (cut is None or i < cut):
            speaker = _one_line(names.get(fold(speaker), speaker))
        out.append(turns.Turn(t.id, speaker, t.time, text, t.line))
    return out, made, skipped


def clean(meeting_id: str, transcript_name: str, turn_list: list[turns.Turn], c: Confirmed) -> Cleaned:
    """The clean transcript (decision 1032): the turns as ``transcript_numbered.md`` has them, with the same IDs, the
    speakers named and the ticked corrections made (``clean_turns``), under a line saying it's from the owner's
    confirmation."""
    out, made, skipped = clean_turns(turn_list, c)
    ids = [t.id for t in turn_list]
    cut = ids.index(c.degraded_from) if c.degraded_from in ids else None
    if c.how == NO_SPEAKER_MAP:  # release 5.298 (MG2): the turns as they are
        line = (f"The turns of {transcript_name} as in transcript_numbered.md, with the same IDs and words: it has no "
                f"speaker labels, and the owner used it as written on {c.confirmed_at}, with no speaker map and no "
                "corrections.")
    else:
        line = (f"The turns of {transcript_name} as in transcript_numbered.md, with the same IDs: the speakers named and "
                f"the ticked corrections made, from the owner's confirmation of {c.confirmed_at} ({c.how}).")
    if cut is not None:
        line += (f" From {c.degraded_from} on, the speakers can't be told apart, so their labels are kept as "
                 "transcribed.")
    line += " Cite a turn by its ID, as [T001]."
    head = [agent_pack.DATA_LINE, "", f"# Clean transcript {meeting_id}", "", line]
    text = "\n".join(head) + "\n"
    if out:
        text += "\n" + turns.numbered(out)
    return Cleaned(text, made, skipped)
