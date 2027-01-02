"""The normalize file's check (release 5.247, stage D of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decisions 1025 and 1032). No Qt, and nothing written.

The meeting-normalize agent writes ``<meeting ID>-normalize.json`` into Copilot's folder, which Libra only reads: the
speaker map (who each of the transcript's labels is), corrections (words the transcription got wrong, each in one turn)
and questions only the owner can settle. ``check_normalize`` reads it against the meeting's transcript, People and the
pack's vocabulary (decision 1025), before the owner sees any of it:

- **A problem stops** the item it's in, or the whole file when it's in the file's own fields (the wrong format, meeting or
  transcript, a list missing, a field the format hasn't got). A stopped item is never offered for confirming.
- **A warning** is shown beside its item, which is still offered.

The file is an LLM's: data, never instructions. Nothing in it is acted on but the choices the owner confirms
(``libra.meeting_clean``). A finding names its code, where it is (``speakers[2]``, ``corrections[0]``, ``Q2``) and a
turn's ID, and never the file's words, so the findings can be printed and logged.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from libra import agent_pack, formats, meeting_agents, turns
from libra.model import Person

#: The normalize file's format (decision 1022), as the agent's file gives it.
NORMALIZE_FORMAT = meeting_agents.NORMALIZE_FORMAT
CONFIDENCES = ("high", "medium", "low")
BASES = ("vocabulary", "notes", "inference")
#: The most options a question may offer, and the fewest it should.
MAX_OPTIONS, FEW_OPTIONS = 4, 2

TOP_FIELDS = ("format", "meeting", "transcript", "speakers", "corrections", "questions", "degraded_from")
SPEAKER_FIELDS = ("label", "person", "name", "basis", "confidence")
CORRECTION_FIELDS = ("turn", "original", "corrected", "basis")
QUESTION_FIELDS = ("id", "turn", "question", "options")

# The findings' codes. Problems, which stop an item or the file:
NOT_JSON, WRONG_FORMAT, WRONG_MEETING, WRONG_TRANSCRIPT = "not-json", "wrong-format", "wrong-meeting", "wrong-transcript"
MISSING_FIELD, UNKNOWN_FIELD, BAD_FIELD, ADDRESS = "missing-field", "unknown-field", "bad-field", "address"
UNKNOWN_LABEL, DUPLICATE, UNKNOWN_PERSON = "unknown-label", "duplicate", "unknown-person"
NO_SUCH_TURN, ORIGINAL_NOT_FOUND, NO_CHANGE = "no-such-turn", "original-not-found", "no-change"
# Warnings, shown beside their item:
NAME_DIFFERS, PERSON_NOT_GIVEN, NUMBER_CHANGED = "name-differs", "person-not-given", "number-changed"
NOT_IN_VOCABULARY, FEW, LABEL_UNMAPPED = "not-in-vocabulary", "few-options", "label-unmapped"
#: The word or two after a number change while its digits are kept ("9 psig" to "9 barg"; release 5.286, stage E's open item).
UNIT_CHANGED = "unit-changed"

#: Where a finding about the file's own fields is.
FILE = "file"
#: Where the finding about ``degraded_from`` is.
DEGRADED = "degraded_from"

_QUESTION_ID = re.compile(r"Q\d{1,3}", re.I)
_DIGITS = re.compile(r"\d")
#: A number: digits, with a ``.``, ``,``, ``:`` or ``/`` between digits kept in it.
_NUMBER = re.compile(r"\d+(?:[.,:/]\d+)*")
#: A word after a number, joined to it or after spaces: a degree sign and its letter, a per cent sign, or a word starting
#: with a letter (letters and digits, with ``/`` parts: "m3/h"). Anything else (a mark, another number) ends the words.
_UNIT_WORD = re.compile(r"(\s*)(°\s*[^\W\d_]|%|[^\W\d_][^\W_]*(?:/[^\W_]+)*)")
#: Spellings of one unit, folded to one (after a separate review of 5.286): these don't count as a change.
SAME_UNIT = {
    **dict.fromkeys(("min", "mins", "minute", "minutes"), "min"),
    **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), "h"),
    **dict.fromkeys(("ft", "feet", "foot"), "ft"),
    **dict.fromkeys(("%", "percent", "pct"), "%"),
    **dict.fromkeys(("s", "sec", "secs", "second", "seconds"), "s"),
    **dict.fromkeys(("kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"), "kg"),
    **dict.fromkeys(("m", "metre", "metres", "meter", "meters"), "m"),
    **dict.fromkeys(("°c", "degc", "celsius", "c"), "°c"),
    **dict.fromkeys(("°f", "degf", "fahrenheit", "f"), "°f"),
}
#: Two words that are one unit's spelling ("per cent", "degrees C", "psi gauge").
SAME_UNIT_PAIRS = {
    ("per", "cent"): "%",
    **{(d, u): SAME_UNIT[u] for d in ("deg", "degree", "degrees") for u in ("c", "f", "celsius", "fahrenheit")},
    ("psi", "gauge"): "psig", ("psi", "absolute"): "psia", ("bar", "gauge"): "barg", ("bar", "absolute"): "bara",
}
#: A single letter after a number that is a unit; any other ("204A", "2 x V-110") makes the number a tag's or a count's.
_LETTER_UNITS = frozenset(w for w in SAME_UNIT if len(w) == 1 and w.isalpha())


def _unit(word: str) -> str:
    """One word after a number as it's compared: case and spaces aside, one unit's spellings as one, a plural as its
    singular ("months" as "month"); a ``/`` word part by part ("m3/hr" as "m3/h")."""
    if "/" in word:
        return "/".join(_unit(w) for w in word.split("/"))
    w = "".join(word.split()).casefold()
    if w in SAME_UNIT:
        return SAME_UNIT[w]
    if len(w) >= 4 and w.endswith("s") and not w.endswith(("ss", "us")):
        w = w[:-1]
    return SAME_UNIT.get(w, w)


def _tagged(text: str, start: int, end: int) -> bool:
    """Whether the number at ``text[start:end]`` is part of a tag or a joined word: a letter straight before it ("V110"),
    a hyphen with a letter or digit before it ("P-204A"), or a hyphen and a letter or digit straight after it ("3-month")."""
    before = text[start - 1] if start else ""
    if before.isalpha():
        return True
    if before in "-\u2010\u2011\u2013" and start >= 2 and text[start - 2].isalnum():
        return True
    return text[end:end + 1] in ("-", "\u2010", "\u2011", "\u2013") and text[end + 1:end + 2].isalnum()


def units_of(text: str) -> list[tuple[str, ...] | None]:
    """The word or two straight after each number in ``text``, in order, as ``unit_changed`` compares them (after a
    separate review of 5.286): "about 9 psig before" gives [("psig", "before")], "40 cubic metres" [("cubic", "m")], "60
    degrees C" [("°c",)]. None for a number that's part of a tag ("P-204A", "V110") or is followed by a single letter that
    isn't a unit ("2 x V-110", "204A")."""
    out: list[tuple[str, ...] | None] = []
    for m in _NUMBER.finditer(text):
        if _tagged(text, m.start(), m.end()):
            out.append(None)
            continue
        words: list[str] = []
        at = m.end()
        while len(words) < 3:
            w = _UNIT_WORD.match(text, at)
            if w is None:
                break
            words.append(w.group(2))
            at = w.end()
        if words:
            first = "".join(words[0].split()).casefold()
            if len(first) == 1 and first.isalpha() and first not in _LETTER_UNITS:
                out.append(None)
                continue
        folded = ["".join(w.split()).casefold() for w in words]
        if len(folded) >= 2 and (folded[0], folded[1]) in SAME_UNIT_PAIRS:
            folded[:2] = [SAME_UNIT_PAIRS[(folded[0], folded[1])]]
        out.append(tuple(_unit(w) for w in folded[:2]))
    return out


def unit_changed(original: str, corrected: str) -> bool:
    """Whether a correction keeps a number but changes the word or two straight after it (``unit-changed``, after a
    separate review of 5.286): "3 months" to "3 years", "40 cubic metres" to "40 cubic feet", "9 psi gauge" to "9 psi
    absolute". One unit's spellings are the same ("5 min" and "5 minutes", ``SAME_UNIT``); a tag's number or one followed
    by a single letter isn't compared ("P-204A", "2 x V-110"). The numbers are paired in order; when there are more or
    fewer of them nothing is compared (``number-changed`` says whether the digits differ)."""
    a, b = units_of(original), units_of(corrected)
    if len(a) != len(b):
        return False
    return any(x is not None and y is not None and x != y for x, y in zip(a, b, strict=True))


def fold(text: str) -> str:
    """Text as it's compared: case aside, runs of spaces as one."""
    return " ".join(text.split()).casefold()


def words_pattern(words: str) -> re.Pattern[str] | None:
    """A pattern that finds ``words`` in a turn, case and runs of spaces aside, and only as whole words where they start
    or end with a letter or digit (so "ten" isn't found in "often"). None for blank words. ``meeting_clean`` makes a
    correction with the same pattern its check found."""
    parts = words.split()
    if not parts:
        return None
    body = r"\s+".join(re.escape(p) for p in parts)
    if re.match(r"\w", parts[0]):
        body = r"(?<!\w)" + body
    if re.search(r"\w$", parts[-1]):
        body += r"(?!\w)"
    return re.compile(body, re.IGNORECASE)


#: A quote's words: runs of letters and digits, a number keeping each ``.``, ``,``, ``:`` or ``/`` between its digits.
_QUOTE_WORD = re.compile(r"[^\W_]+(?:(?<=\d)[.,:/]\d[^\W_]*)*")
#: A mark that's part of a number when it's between two digits.
_NUMBER_MARK = "[.,:/]"


def quote_pattern(quote: str) -> re.Pattern[str] | None:
    """A pattern that finds a quote in a turn or an email (release 5.276, decision 1358): its words in the same order,
    each whole, with case, spaces, line breaks and every other mark between them aside, curly or straight (an agent
    writes ’ for ', – or a non-breaking hyphen for -, and a full stop inside the closing quote mark). Only a number's own
    marks count: a ``.``, ``,``, ``:`` or ``/`` between two digits (3.5, 1,000, 10:30) is found only as written, so
    "3.5" isn't found in "3-5", "35" or "13.5". None when the quote has no letter or digit. Corrections keep
    ``words_pattern``, which ``meeting_clean`` makes them with."""
    words = _QUOTE_WORD.findall(quote)
    if not words:
        return None
    body = r"(?<![^\W_])"
    if words[0][0].isdecimal():
        body += rf"(?<!\d{_NUMBER_MARK})"
    for before, word in zip([None, *words], words, strict=False):
        if before is not None:
            # Between two numbers, a lone mark before a digit would make them one number: "3 5" isn't "3.5".
            body += (rf"(?!{_NUMBER_MARK}\d)" if before[-1].isdecimal() and word[0].isdecimal() else "") + r"[\W_]+"
        body += re.escape(word)
    body += r"(?![^\W_])"
    if words[-1][-1].isdecimal():
        body += rf"(?!{_NUMBER_MARK}\d)"
    return re.compile(body, re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    """One finding: its code, where it is (``file``, ``degraded_from``, ``speakers[2]``, ``corrections[0]``, ``Q2``), and
    the turn it's about when that's one of the transcript's. Never the file's words."""

    kind: str
    where: str
    turn: str | None = None


@dataclass
class Speaker:
    """One label of the speaker map, as the file maps it. ``label`` is the transcript's own spelling of it once found;
    ``known_name`` is People's name for ``person``, when the check found them."""

    label: str = ""
    person: str | None = None
    name: str = ""
    basis: str = ""
    confidence: str = ""
    ok: bool = True
    known_name: str | None = None

    @property
    def unknown(self) -> bool:
        """The file says it doesn't know who this is: no person, and its name blank or "unknown"."""
        return self.person is None and (not self.name.strip() or fold(self.name).startswith("unknown"))


@dataclass
class Correction:
    """One correction: in ``turn``, ``original`` (as that turn has them) becomes ``corrected``."""

    turn: str = ""
    original: str = ""
    corrected: str = ""
    basis: str = ""
    ok: bool = True


@dataclass
class Question:
    """One question for the owner, with its options."""

    id: str = ""
    turn: str | None = None
    question: str = ""
    options: list[str] = field(default_factory=list)
    ok: bool = True


@dataclass
class Normalize:
    """The file as read: every item, each with ``ok`` False when a problem stops it."""

    meeting: str
    transcript: str
    speakers: list[Speaker] = field(default_factory=list)
    corrections: list[Correction] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    degraded_from: str | None = None


@dataclass
class Report:
    """What the check found. ``normalize`` is None, and ``stopped`` True, when the file can't be used at all."""

    normalize: Normalize | None = None
    problems: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)
    stopped: bool = False

    def _offered(self, kind: str) -> list[Any]:
        return [x for x in getattr(self.normalize, kind) if x.ok] if self.normalize else []

    def _stopped(self, kind: str) -> int:
        return sum(1 for x in getattr(self.normalize, kind) if not x.ok) if self.normalize else 0

    @property
    def speakers(self) -> int:
        """The speakers offered: those no problem stopped."""
        return len(self._offered("speakers"))

    @property
    def in_people(self) -> int:
        """The speakers offered that the file maps to a person in People."""
        return sum(1 for s in self._offered("speakers") if s.person)

    @property
    def named_elsewhere(self) -> int:
        """The speakers offered that the file names, but not as anyone in People."""
        return sum(1 for s in self._offered("speakers") if not s.person and not s.unknown)

    @property
    def unknown(self) -> int:
        """The speakers offered that the file says it doesn't know."""
        return sum(1 for s in self._offered("speakers") if s.unknown)

    @property
    def corrections(self) -> int:
        return len(self._offered("corrections"))

    @property
    def questions(self) -> int:
        return len(self._offered("questions"))

    @property
    def stopped_speakers(self) -> int:
        return self._stopped("speakers")

    @property
    def stopped_corrections(self) -> int:
        return self._stopped("corrections")

    @property
    def stopped_questions(self) -> int:
        return self._stopped("questions")


# ---- reading the file ----
def normalize_path(copilot_folder: str | Path, meeting_id: str) -> Path:
    """Where meeting-normalize writes its file for a meeting: ``<Copilot's folder>\\<meeting ID>-normalize.json``."""
    return Path(copilot_folder) / f"{meeting_id}-normalize.json"


def read_normalize(copilot_folder: str | Path, meeting_id: str) -> str | None:
    """The normalize file's text, read through ``tree_files.read_file`` (as UTF-8, a BOM aside); None when it isn't
    there. One that's too large or can't be read raises ``meeting_pack.PackError`` with a line saying which."""
    from libra import tree_files
    from libra.meeting_pack import PackError  # the pack imports this module

    path = normalize_path(copilot_folder, meeting_id)
    if not path.is_file():
        return None
    try:
        return tree_files.read_file(path)
    except ValueError:
        raise PackError(f"{path.name} in Copilot's folder is over {tree_files.MAX_FILE // 1_000_000} MB, so it wasn't "
                        "read.") from None
    except OSError as e:
        raise PackError(f"{path.name} in Copilot's folder can't be read ({e.strerror or type(e).__name__}).") from None


def transcript_named(text: str) -> str | None:
    """The transcript a normalize file says it was written for, when it says one; nothing else is read."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    named = data.get("transcript") if isinstance(data, dict) else None
    return named.strip() if isinstance(named, str) and named.strip() else None


def known_spellings(rows: Iterable[Any]) -> set[str]:
    """The pack's vocabulary as a correction's ``corrected`` is matched against it: each row's term and Also written,
    folded. ``rows`` are ``vocabulary.Row``s, as ``meeting_pack.vocabulary_rows`` gives them."""
    return {fold(s) for r in rows for s in (r.term, *r.also_written) if s.strip()}


# ---- the check ----
class _Checker:
    """One file's check: the findings as they're found, and the transcript's turns and labels to check against."""

    def __init__(self, turn_list: Sequence[turns.Turn], people: Mapping[str, Person], known: set[str] | None) -> None:
        self.report = Report()
        self.turn_ids = {t.id.upper(): t for t in turn_list}
        self.labels: dict[str, str] = {}
        self.first_turn: dict[str, str] = {}
        for t in turn_list:
            if t.speaker:
                self.labels.setdefault(fold(t.speaker), t.speaker)
                self.first_turn.setdefault(fold(t.speaker), t.id)
        self.people = people
        self.people_names = {fold(n) for p in people.values() for n in (p.name, *p.aliases) if n.strip()}
        self.known = known

    def problem(self, kind: str, where: str, turn: str | None = None) -> None:
        self.report.problems.append(Finding(kind, where, turn))

    def warning(self, kind: str, where: str, turn: str | None = None) -> None:
        self.report.warnings.append(Finding(kind, where, turn))

    def turn_of(self, value: Any) -> turns.Turn | None:
        """The transcript's turn a field names, by its ID (case and spaces aside), or None."""
        return self.turn_ids.get(value.strip().upper()) if isinstance(value, str) else None

    def fields(self, item: Any, names: tuple[str, ...], where: str, nullable: tuple[str, ...] = (),
               lists: tuple[str, ...] = ()) -> dict[str, Any] | None:
        """An item's fields, when it's an object holding exactly the format's: each a string (or null where it may be,
        or a list where it is one). Every fault found is a problem; None when there's any."""
        if not isinstance(item, dict):
            self.problem(BAD_FIELD, where)
            return None
        bad = False
        for key in item:
            if key not in names:
                self.problem(UNKNOWN_FIELD, where)
                bad = True
                break  # one finding however many: the file's own names aren't shown
        for key in names:
            if key not in item:
                self.problem(MISSING_FIELD, where)
                bad = True
                continue
            value = item[key]
            if key in lists:
                ok = isinstance(value, list)
            else:
                ok = isinstance(value, str) or (value is None and key in nullable)
            if not ok:
                self.problem(BAD_FIELD, where)
                bad = True
        return None if bad else item

    def address(self, values: Iterable[Any], where: str, turn: str | None = None) -> bool:
        """An address or a path in any of the strings (decision 1025, as a tree file's rule): a problem."""
        if any(isinstance(v, str) and agent_pack.ADDRESS.search(v) for v in values):
            self.problem(ADDRESS, where, turn)
            return True
        return False

    # -- the speaker map --
    def speaker(self, i: int, item: Any, mapped: set[str]) -> Speaker:
        where = f"speakers[{i}]"
        got = self.fields(item, SPEAKER_FIELDS, where, nullable=("person",))
        if got is None:
            return Speaker(ok=False)
        s = Speaker(got["label"].strip(), got["person"].strip() if got["person"] is not None else None, got["name"],
                    got["basis"], got["confidence"].strip().lower())
        found = len(self.report.problems)
        if s.confidence not in CONFIDENCES:
            self.problem(BAD_FIELD, where)
        key = fold(s.label)
        if key not in self.labels:
            self.problem(UNKNOWN_LABEL, where)
        elif key in mapped:
            self.problem(DUPLICATE, where)
        else:
            s.label = self.labels[key]
        mapped.add(key)
        if s.person is not None and s.person not in self.people:
            self.problem(UNKNOWN_PERSON, where)
        self.address((s.label, s.person, s.name, s.basis, s.confidence), where)
        s.ok = len(self.report.problems) == found
        if not s.ok:
            return s
        if s.person is not None:
            p = self.people[s.person]
            s.known_name = p.name
            if fold(s.name) not in {fold(n) for n in (p.name, *p.aliases) if n.strip()}:
                self.warning(NAME_DIFFERS, where)
        elif s.name.strip() and fold(s.name) in self.people_names:
            self.warning(PERSON_NOT_GIVEN, where)
        return s

    # -- the corrections --
    def correction(self, i: int, item: Any) -> Correction:
        where = f"corrections[{i}]"
        got = self.fields(item, CORRECTION_FIELDS, where)
        if got is None:
            return Correction(ok=False)
        t = self.turn_of(got["turn"])
        c = Correction(t.id if t else got["turn"].strip(), got["original"], got["corrected"], got["basis"].strip().lower())
        turn = t.id if t else None
        found = len(self.report.problems)
        if c.basis not in BASES:
            self.problem(BAD_FIELD, where, turn)
        pattern = words_pattern(c.original)
        if pattern is None:
            self.problem(BAD_FIELD, where, turn)
        elif t is None:
            self.problem(NO_SUCH_TURN, where)
        elif not pattern.search(t.text):
            self.problem(ORIGINAL_NOT_FOUND, where, turn)
        if c.original.strip() and fold(c.corrected) in ("", fold(c.original)):
            self.problem(NO_CHANGE, where, turn)
        self.address((c.turn, c.original, c.corrected, c.basis), where, turn)
        c.ok = len(self.report.problems) == found
        if not c.ok:
            return c
        digits = _DIGITS.findall(c.original)
        if digits and _DIGITS.findall(c.corrected) != digits:
            self.warning(NUMBER_CHANGED, where, turn)
        elif digits and unit_changed(c.original, c.corrected):  # the digits kept, a unit changed (release 5.286)
            self.warning(UNIT_CHANGED, where, turn)
        if c.basis == "vocabulary" and self.known is not None and fold(c.corrected) not in self.known:
            self.warning(NOT_IN_VOCABULARY, where, turn)
        return c

    # -- the questions --
    def question(self, i: int, item: Any, ids: set[str]) -> Question:
        where = f"questions[{i}]"
        got = self.fields(item, QUESTION_FIELDS, where, nullable=("turn",), lists=("options",))
        if got is None:
            return Question(ok=False)
        qid = got["id"].strip().upper()
        t = self.turn_of(got["turn"])
        q = Question(qid, t.id if t else (got["turn"].strip() if got["turn"] is not None else None), got["question"],
                     list(got["options"]))
        turn = t.id if t else None
        found = len(self.report.problems)
        if not _QUESTION_ID.fullmatch(qid):
            self.problem(BAD_FIELD, where, turn)
        elif qid in ids:
            self.problem(DUPLICATE, where, turn)
        else:
            where = qid
            ids.add(qid)
        if got["turn"] is not None and t is None:
            self.problem(NO_SUCH_TURN, where)
        if not q.question.strip():
            self.problem(BAD_FIELD, where, turn)
        if len(q.options) > MAX_OPTIONS or any(not isinstance(o, str) or not o.strip() for o in q.options):
            self.problem(BAD_FIELD, where, turn)
        self.address((q.id, q.question, *q.options), where, turn)
        q.ok = len(self.report.problems) == found
        if q.ok and len(q.options) < FEW_OPTIONS:
            self.warning(FEW, where, turn)
        return q


def check_normalize(text: str, meeting_id: str, transcript_name: str, transcript: Sequence[turns.Turn] | turns.Reading,
                    people: Mapping[str, Person], known: set[str] | None = None) -> Report:
    """Check a normalize file (decision 1025) against the meeting's transcript (its turns, as ``turns.read`` gives
    them), People (``Model.people``) and, when given, the pack's vocabulary (``known``, as ``known_spellings`` makes
    it). Never raises on what the file holds: every fault is a finding."""
    turn_list = transcript.turns if isinstance(transcript, turns.Reading) else list(transcript)
    check = _Checker(turn_list, people, known)
    report = check.report
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        check.problem(NOT_JSON, FILE)
        report.stopped = True
        return report

    # The file's own fields: any fault here stops the whole file.
    if any(key not in TOP_FIELDS for key in data):
        check.problem(UNKNOWN_FIELD, FILE)
    if formats.format_of(data) != NORMALIZE_FORMAT:
        check.problem(WRONG_FORMAT, FILE)
    meeting, named = data.get("meeting"), data.get("transcript")
    if "meeting" not in data:
        check.problem(MISSING_FIELD, FILE)
    elif not isinstance(meeting, str) or meeting.strip().upper() != meeting_id.upper():
        check.problem(WRONG_MEETING, FILE)
    if "transcript" not in data:
        check.problem(MISSING_FIELD, FILE)
    elif not isinstance(named, str) or named.strip().casefold() != transcript_name.casefold():
        check.problem(WRONG_TRANSCRIPT, FILE)
    if (any(not isinstance(data.get(key), list) for key in ("speakers", "corrections", "questions"))
            or "degraded_from" not in data):
        check.problem(MISSING_FIELD, FILE)
    check.address((data.get("format"), meeting, named), FILE)
    if report.problems:
        report.stopped = True
        return report

    normalize = Normalize(meeting_id, transcript_name)
    mapped: set[str] = set()
    normalize.speakers = [check.speaker(i, item, mapped) for i, item in enumerate(data["speakers"])]
    normalize.corrections = [check.correction(i, item) for i, item in enumerate(data["corrections"])]
    ids: set[str] = set()
    normalize.questions = [check.question(i, item, ids) for i, item in enumerate(data["questions"])]

    for key in check.labels:
        if key not in mapped:
            check.warning(LABEL_UNMAPPED, FILE, check.first_turn[key])
    degraded = data["degraded_from"]
    if degraded is not None:
        t = check.turn_of(degraded)
        if t is None:
            check.warning(NO_SUCH_TURN, DEGRADED)  # read as null
        else:
            normalize.degraded_from = t.id
    report.normalize = normalize
    return report


# ---- what the command prints: counts and codes, never words ----
def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def counts_line(report: Report, meeting_id: str) -> str:
    """"Normalize file for T000123: 4 speakers (3 in People, 1 unknown), 3 corrections, 3 questions." """
    parts = [f"{report.in_people} in People"]
    if report.named_elsewhere:
        parts.append(f"{report.named_elsewhere} not in People")
    parts.append(f"{report.unknown} unknown")
    return (f"Normalize file for {meeting_id}: {_n(report.speakers, 'speaker')} ({', '.join(parts)}), "
            f"{_n(report.corrections, 'correction')}, {_n(report.questions, 'question')}.")


def problems_line(report: Report) -> str:
    """"No problems." or "Problems: 2, stopping 1 correction and 1 question." """
    if not report.problems:
        return "No problems."
    stopping = [_n(n, word) for n, word in ((report.stopped_speakers, "speaker"),
                                            (report.stopped_corrections, "correction"),
                                            (report.stopped_questions, "question")) if n]
    return f"Problems: {len(report.problems)}" + (f", stopping {_and(stopping)}." if stopping else ".")


def warnings_line(report: Report) -> str:
    return f"Warnings: {len(report.warnings)}." if report.warnings else "No warnings."


def kind_lines(findings: list[Finding]) -> list[str]:
    """A line a kind, in the order first found: its code, how many, and where (a turn's ID, else the item), at most
    three then "and 2 more"."""
    groups: dict[str, list[Finding]] = {}
    for f in findings:
        groups.setdefault(f.kind, []).append(f)
    out = []
    for kind, found in groups.items():
        refs = list(dict.fromkeys(f.turn or f.where for f in found))
        shown = ", ".join(refs[:3]) + (f" and {len(refs) - 3} more" if len(refs) > 3 else "")
        out.append(f"{kind}: {len(found)} ({shown})")
    return out


def stopped_line(report: Report) -> str:
    """"The file can't be used: wrong-transcript." """
    return f"The file can't be used: {', '.join(dict.fromkeys(f.kind for f in report.problems))}."


def report_lines(report: Report, meeting_id: str, limit: int = 10) -> list[str]:
    """What ``kb meeting --check`` prints: at most ``limit`` lines of counts and codes."""
    if report.stopped:
        return [stopped_line(report)]
    out = [counts_line(report, meeting_id), problems_line(report), *kind_lines(report.problems),
           warnings_line(report), *kind_lines(report.warnings)]
    if len(out) > limit:
        out = out[:limit - 1] + [f"And {len(out) - limit + 1} more kinds of finding."]
    return out
