"""What a meeting's run waits on, and what the Confirm window's Confirm and Keep do (release 5.286, stage E of meeting
processing; the design workspace's ``docs/mods/meeting-processing-plan.md`` and ``docs/mods/meeting-confirm-plan.md``,
decisions 1262, 1263 and 1266 to 1282). No Qt.

- **The step waiting** (decision 1262): ``waiting`` asks each of ``STEPS`` in turn, the order the owner works in, and
  gives the first that waits: Confirm (meeting-normalize's file is in Copilot's folder and no confirmation of it is kept),
  then Keep (meeting-reconcile's record is there and isn't kept). Stage H appends Settle. Until release 5.297 the
  meeting's bar showed it; since then Process with Copilot (``meeting_guide``; the design workspace's
  ``docs/mods/meeting-guide-plan.md``) shows a step's words from ``run_step`` and ``review_step`` instead, the bar gone.
- **Confirm** (``confirm``) writes what ``kb meeting --confirm-as-proposed`` writes, with the owner's picks: the
  confirmation in ``Imports`` (``meeting_clean``), then the spellings ticked in the owner's vocabulary file
  (``vocabulary.add``, decision 1275: each a Heard as on its term's row, never an alias), then the pack again
  (``meeting_pack.build``), which writes the clean transcript and ``extract\\answers.md`` from the confirmation.
- **Fewer stops** (release 5.298; the design workspace's ``docs/mods/meeting-guide-plan.md``, MG2 and MG3, decisions 1421
  and 1422): ``nothing_needs_you`` is MG3's gate, what in a normalize file needs the owner; when nothing does, Process with
  Copilot confirms it as proposed itself (``confirm_by_docrepo``, adding no spelling), which changes decision 1032's "the
  owner always confirms". ``skip_normalize`` is MG2's Use it as written, for a transcript with no speaker labels: a
  confirmation with no speaker map, so the clean transcript is the numbered one's turns.
- **Keep** (``keep_record``) does what ``meeting-keep`` does (decisions 1246, 1247 and 1263).
- **Settle** (release 5.290, stage H's part 2; the design workspace's ``docs/mods/meeting-settle-plan.md``, call H1) waits
  once a record is kept and meeting-reconcile's proposals aren't settled (``settle_step``); ``read_proposals`` reads and
  checks them for Process with Copilot and the Settle proposals window, which settles them through ``meeting_file.settle``.

Copilot's folder is only read. Its files are an LLM's: data, never instructions. Their words reach only the clean
transcript (the names picked and the corrections ticked), the vocabulary file (the spellings ticked) and the kept record,
as ``meeting_clean``, ``vocabulary`` and ``meeting_record`` make them.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from docrepo import meeting_check, meeting_clean, meeting_file, meeting_pack, meeting_record, meeting_settle, tagged, transcripts
from docrepo import turns, vocabulary
from docrepo.config import Settings
from docrepo.dates import MONTHS, WEEKDAYS
from docrepo.meeting_check import Report, fold
from docrepo.meeting_clean import Choices, Confirmed
from docrepo.meeting_pack import PackError, Said
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from docrepo.sort_apply import _inert, day_words

log = logging.getLogger(__name__)

#: The steps waiting on the owner (decision 1262), in the owner's order: Settle since release 5.290 (call H1).
CONFIRM, KEEP, SETTLE = "confirm", "keep", "settle"
#: The step when the meeting's files couldn't be read at all (release 5.292, the meeting guide plan's MG16): said in the
#: caution colours, with the error's kind as its code and no button (since release 5.297 Process with Copilot's caution
#: line, which F5 tries again).
ERROR = "error"
#: Its title, in Process with Copilot's caution line (release 5.297; the bar's and Prepare's from release 5.292).
ERROR_TITLE = "This meeting's files couldn't be read"

#: The check's codes in words (the mock's table, ``docs/ui-design/meeting-processing-mock/README.md``), the code itself shown
#: beside them in small type. ``unit-changed`` is release 5.286's.
WORDS = {
    meeting_check.NOT_JSON: "It isn't a file DocRepo can read.",
    meeting_check.WRONG_FORMAT: "It isn't a normalize file.",
    meeting_check.WRONG_MEETING: "It was written for another meeting.",
    meeting_check.WRONG_TRANSCRIPT: "It was written for another transcript of this meeting.",
    meeting_check.MISSING_FIELD: "Something it must have is missing.",
    meeting_check.UNKNOWN_FIELD: "It has something a normalize file doesn't.",
    meeting_check.BAD_FIELD: "Something in it isn't the right kind.",
    meeting_check.ADDRESS: "It holds a web address or a path, so none of it is shown.",
    meeting_check.UNKNOWN_LABEL: "It maps a label no turn has.",
    meeting_check.DUPLICATE: "It says the same thing twice.",
    meeting_check.UNKNOWN_PERSON: "It names someone who isn't in People.",
    meeting_check.NO_SUCH_TURN: "It cites a turn the transcript hasn't got.",
    meeting_check.ORIGINAL_NOT_FOUND: "Its words aren't in that turn.",
    meeting_check.NO_CHANGE: "It changes nothing.",
    meeting_check.NAME_DIFFERS: "The name it gives isn't that person's name in People.",
    meeting_check.PERSON_NOT_GIVEN: "It gives a name in People but doesn't pick the person.",
    meeting_check.NUMBER_CHANGED: "The number changes.",
    meeting_check.UNIT_CHANGED: "The unit changes.",
    meeting_check.NOT_IN_VOCABULARY: "Its basis is the vocabulary, but the vocabulary hasn't got it.",
    meeting_check.FEW: "Fewer than two options.",
    meeting_check.LABEL_UNMAPPED: "No entry for this label: it stays as transcribed.",
}
#: The rule a held correction breaks (decision 1269), after what it changes.
RULE = "so it starts unticked: the rules say never change a number or a unit. Tick it only if the transcript misheard it."


def code_words(code: str) -> str:
    return WORDS.get(code, "The check found a fault in it.")


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else plural or word + 's'}"


def _and(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def when_words(at: datetime) -> str:
    """"Tue 15 Dec, 09:58"."""
    return f"{WEEKDAYS[at.weekday()]} {at.day} {MONTHS[at.month - 1]}, {at:%H:%M}"


# ---- meeting-normalize's file, read and checked ----
@dataclass
class NormalizeRun:
    """meeting-normalize's file for a meeting, read from Copilot's folder and checked (as ``kb meeting --check`` checks
    it) against the transcript it names, People and the pack's vocabulary: its text and digest, when it was written, the
    transcript read, the check's report, the vocabulary's rows and the confirmation kept for the meeting."""

    meeting: str
    text: str
    digest: str
    written: datetime | None
    said: Said
    report: Report
    rows: list[vocabulary.Row]
    kept: Confirmed | None
    kept_written: datetime | None = None

    @property
    def confirmed(self) -> bool:
        """A confirmation of this file is kept: of its transcript, and made from this file. One kept before release 5.286
        has no digest: it counts while its transcript is the same, as the pack's ``normalize_waiting`` has it. Used it as
        written (release 5.298, ``meeting_clean.NO_SPEAKER_MAP``) has no digest either, and counts only for a file written
        before it (``kept_written``): a normalize file written since is the owner's to confirm (after a separate review)."""
        k = self.kept
        if k is None or k.fingerprint != self.said.fingerprint:
            return False
        if k.how == meeting_clean.NO_SPEAKER_MAP:
            return self.written is not None and self.kept_written is not None and self.written <= self.kept_written
        return not k.source or k.source == self.digest

    @property
    def after_skip(self) -> bool:
        """The kept confirmation is Use it as written, of this file's transcript, and this file was written since it."""
        k = self.kept
        return (k is not None and k.how == meeting_clean.NO_SPEAKER_MAP and k.fingerprint == self.said.fingerprint
                and not self.confirmed)

    def turn_list(self) -> list[turns.Turn]:
        return self.said.reading.turns


def read_run(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model,
             meeting_id: str) -> NormalizeRun | None:
    """The meeting's normalize file, read and checked; None when Copilot's folder isn't set, the meeting has no
    transcript, or the file isn't there. ``PackError`` when it or the transcript can't be read."""
    if not settings.copilot_folder or not meeting_check.normalize_path(settings.copilot_folder, meeting_id).is_file():
        return None
    newest = meeting_pack.choose_transcript(model, meeting_id)
    if newest is None:
        return None
    text = meeting_check.read_normalize(settings.copilot_folder, meeting_id)
    if text is None:
        return None
    # The transcript the file names, among the meeting's own; when it names none of them, the newest, and the check says
    # the file was written for another (as ``cli._normalize_report``).
    named = meeting_check.transcript_named(text)
    doc = next((d for d in transcripts.meeting_transcripts(model, meeting_id)
                if named and d.name.casefold() == named.casefold()), newest)
    said = meeting_pack.read_transcript(data_root, meeting_id, doc)
    rows = meeting_pack.vocabulary_rows(model, conn, vocabulary.read(data_root))
    report = meeting_check.check_normalize(text, meeting_id, said.name, said.reading, model.people,
                                           meeting_check.known_spellings(rows))
    try:
        written: datetime | None = datetime.fromtimestamp(
            meeting_check.normalize_path(settings.copilot_folder, meeting_id).stat().st_mtime)
    except OSError:
        written = None
    log.info("normalize file %s read for the page: %d problems, %d warnings%s", meeting_id, len(report.problems),
             len(report.warnings), ", stopped" if report.stopped else "")
    try:
        kept_written: datetime | None = datetime.fromtimestamp(
            meeting_clean.confirmed_path(data_root, meeting_id).stat().st_mtime)
    except OSError:
        kept_written = None
    return NormalizeRun(meeting_id, text, meeting_clean.digest(text), written, said, report, rows,
                        meeting_clean.read_confirmed(data_root, meeting_id), kept_written)


def stopped_items(report: Report) -> int:
    return report.stopped_speakers + report.stopped_corrections + report.stopped_questions


def check_words(report: Report, window: bool = False) -> str:
    """What the check found, in a sentence: Process with Copilot's, or the window's (which says where they're shown)."""
    stopped, warned = stopped_items(report), len(report.warnings)
    if not stopped:
        if not warned:
            return "The check found no problems."
        return f"The check found no problems, and warned of {warned}" + (", shown beside their items." if window else ".")
    out = f"The check stopped {_n(stopped, 'item')}" + (", listed last" if window else "")
    if warned:
        out += f", and warned of {warned}" + (", shown beside their items" if window else "")
    return out + "."


def proposes_words(run: NormalizeRun) -> str:
    """The speaker map's line: "meeting-normalize proposes 5 speakers, 3 corrections and 2 questions for transcript.md.
    The check found no problems." """
    r = run.report
    parts = [_n(x, word) for x, word in ((r.speakers, "speaker"), (r.corrections, "correction"), (r.questions, "question"))
             if x]
    said = f"meeting-normalize proposes {_and(parts)}" if parts else "meeting-normalize proposes no changes"
    return f"{said} for {run.said.name}. {check_words(r)}"


def degraded_words(turn_list: Sequence[turns.Turn], degraded_from: str | None) -> str | None:
    """The degraded band's line (decision 1270): "From T037 on, the speakers can't be told apart: the last 4 turns, all
    under Speaker 2, keep that label whatever is picked here." None when there's no such turn."""
    ids = [t.id for t in turn_list]
    if degraded_from not in ids:
        return None
    after = turn_list[ids.index(degraded_from):]
    labels = list(dict.fromkeys(t.speaker for t in after if t.speaker))
    count = "the last turn" if len(after) == 1 else f"the last {len(after)} turns"
    if len(labels) == 1:
        under = f", all under {labels[0]}, keep that label" if len(after) > 1 else f", under {labels[0]}, keeps that label"
    else:
        under = (", under their labels as transcribed, keep them" if len(after) > 1 else ", with no label, stays as it is")
    return f"From {degraded_from} on, the speakers can't be told apart: {count}{under} whatever is picked here."


def footer_words(named: int, corrections: int, spellings: int, answers: int, stopped: int = 0) -> str:
    """The Confirm window's footer (decision 1278): what pressing Confirm makes, in one sentence. "Confirm writes the clean
    transcript, 3 speakers named and 4 corrections made, adds 3 heard-as spellings to the vocabulary file, and keeps 1
    answer." """
    made = [x for x in (_n(named, "speaker") + " named" if named else "",
                        _n(corrections, "correction") + " made" if corrections else "") if x]
    out = "Confirm writes the clean transcript" + (f", {_and(made)}" if made else ", as transcribed")
    more = []
    if spellings:
        more.append(f"adds {_n(spellings, 'heard-as spelling')} to the vocabulary file")
    if answers:
        more.append(f"keeps {_n(answers, 'answer')}")
    if len(more) == 2:
        out += f", {more[0]}, and {more[1]}"
    elif more:
        out += f", and {more[0]}"
    out += "."
    if stopped:
        out += " What the check stopped isn't used."
    return out


# ---- the spellings to add (decision 1275) ----
@dataclass(frozen=True)
class Spelling:
    """A spelling to add: a ticked correction's mis-hearing (``heard``, its original words) as a Heard as on its term's
    row: People's name for a person, the tag list's label for a glossary tag, else the corrected words. ``kind`` is the
    row's (person, tag, or "" for a term); ``on_row`` says the vocabulary file has a row for the term already."""

    index: int
    term: str
    kind: str
    heard: str
    on_row: bool


def _tag_key(name: str) -> str:
    return tagged.key_of(name) if tagged.tag_like(name) else fold(name)


def term_of(model: Model, labels: Iterable[tagged.Label], words: str) -> tuple[str, str]:
    """The row a correction's corrected words go on, and its kind: a person in People by name or alias, a glossary tag by
    its label or an alias, a tag-shaped term, or a term."""
    key = fold(words)
    for p in sorted(model.people.values(), key=lambda p: p.id):
        if key in {fold(n) for n in (p.name, *p.aliases) if n.strip()}:
            return p.name, "person"
    k = _tag_key(words)
    for lb in labels:
        if lb.status == "glossary" and k in {_tag_key(n) for n in (lb.label, *lb.aliases)}:
            return lb.label, "tag"
    return " ".join(words.split()), "tag" if tagged.tag_like(words) else ""


def _row_of(rows: Iterable[vocabulary.Row | vocabulary.Entry], term: str):
    key = fold(term)
    return (next((r for r in rows if fold(r.term) == key), None)
            or next((r for r in rows if any(fold(a) == key for a in r.also_written)), None))


def known(rows: Iterable[vocabulary.Row], term: str, heard: str) -> bool:
    """The vocabulary has ``heard`` for ``term`` already: as its Heard as, its term or one of its Also written."""
    row = _row_of(rows, term)
    return row is not None and fold(heard) in {fold(x) for x in (row.term, *row.also_written, *row.heard_as)}


#: The marks taken off a word's ends when words are compared, and off the middle that differs ("ten," as "ten").
_MARKS = ".,;:!?\"'()[]{}\u2018\u2019\u201c\u201d"


def differing(original: str, corrected: str) -> tuple[str, str]:
    """The words of a correction that differ (after a separate review of 5.286): the words the original and the corrected
    words share at their start and at their end taken off, whole words only, case and a mark beside a word aside, so "the
    vee one ten valve" to "the V-110 valve" is "vee one ten" to "V-110". When nothing would be left of one of them (words
    only added or only taken away), both whole."""
    a, b = original.split(), corrected.split()

    def same(x: str, y: str) -> bool:
        return fold(x.strip(_MARKS)) == fold(y.strip(_MARKS))

    start = 0
    while start < min(len(a), len(b)) and same(a[start], b[start]):
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and same(a[-1 - end], b[-1 - end]):
        end += 1
    left, right = a[start:len(a) - end], b[start:len(b) - end]
    left_words, right_words = " ".join(left).strip(_MARKS), " ".join(right).strip(_MARKS)
    if not left_words or not right_words:
        return " ".join(a), " ".join(b)
    return left_words, right_words


def spellings(run: NormalizeRun, model: Model, labels: Iterable[tagged.Label], ticked: Iterable[int],
              file: vocabulary.Vocabulary) -> list[Spelling]:
    """The spellings to add (decision 1275): the ticked corrections the vocabulary hasn't got, in the file's order, one a
    term and mis-hearing, each the words that differ (``differing``), so the words around a tag don't make a term."""
    n = run.report.normalize
    if n is None:
        return []
    labels = list(labels)
    out: list[Spelling] = []
    seen: set[tuple[str, str]] = set()
    for i in sorted(set(ticked)):
        if not (0 <= i < len(n.corrections)) or not n.corrections[i].ok:
            continue
        c = n.corrections[i]
        heard, corrected = differing(c.original, c.corrected)
        term, kind = term_of(model, labels, corrected)
        if known(run.rows, term, heard) or known(run.rows, corrected, heard) or (fold(term), fold(heard)) in seen:
            continue
        seen.add((fold(term), fold(heard)))
        out.append(Spelling(i, term, kind, heard, _row_of(file.entries, term) is not None))
    return out


def spelling_entry(s: Spelling, meeting_id: str) -> vocabulary.Entry:
    """A spelling as the vocabulary file's entry: its term, its kind (blank for a term, which ``add`` reads as one), the
    mis-hearing as its Heard as and the meeting as First seen. Never an Also written: a mis-hearing isn't a spelling of the
    term. The words made inert, as stage G makes them."""
    return vocabulary.Entry(_inert(s.term), s.kind, [], [_inert(s.heard)], meeting_id)


# ---- Confirm ----
@dataclass
class Confirmation:
    """What Confirm did: the confirmation kept, the pack made again (None when it couldn't be), how many spellings went
    into the vocabulary file, and any problem."""

    confirmed: Confirmed
    pack: meeting_pack.Pack | None = None
    spellings: int = 0
    problems: list[str] = field(default_factory=list)

    def words(self, meeting_id: str) -> str:
        """What the toast says."""
        c = self.confirmed
        parts = [_n(len(c.speakers), "speaker") + " named", _n(len(c.corrections), "correction") + " ticked"]
        if self.spellings:
            parts.append(_n(self.spellings, "spelling") + " added to the vocabulary file")
        if c.answers:
            parts.append(_n(len(c.answers), "answer") + " kept")
        out = f"Confirmed: {_and(parts)}."
        if self.pack is not None and self.pack.clean in ("made", "kept"):
            out += f" The clean transcript is in the pack. Next, in a new chat: /meeting-extract {meeting_id}."
        return out


def confirm(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, run: NormalizeRun, choices: Choices,
            spelled: Sequence[Spelling], at: datetime, how: str = meeting_clean.IN_THE_WINDOW) -> Confirmation:
    """Keep the owner's confirmation (decisions 1032 and 1276), add the spellings ticked to the vocabulary file (1275), and
    make the meeting's pack again with its tier, so its clean transcript and answers are from this confirmation. Raises
    ``ValueError`` for a file the check refused whole, and ``OSError`` when the confirmation itself can't be written (then
    nothing is). A vocabulary file that can't be read or written, and a pack that can't be made or written (a file in
    use), are problems: what came before them is kept, and the words say so. ``how`` is the Confirm window's, or since
    release 5.298 DocRepo's own (``confirm_by_docrepo``)."""
    n = run.report.normalize
    if n is None:
        raise ValueError("A file the check refused can't be confirmed.")
    c = meeting_clean.confirmed(n, choices, run.said.fingerprint, at, how, run.digest)
    meeting_clean.write_confirmed(fs, data_root, c)
    out = Confirmation(c)
    for s in spelled:
        try:
            if vocabulary.add(fs, data_root, spelling_entry(s, run.meeting)) in ("added", "merged"):
                out.spellings += 1
        except vocabulary.VocabularyError as e:
            out.problems.append(str(e))
            break
        except OSError as e:
            out.problems.append(f"{vocabulary.SHOWN} couldn't be written ({type(e).__name__}), so the spellings aren't in it.")
            break
    try:
        out.pack = meeting_pack.build(conn, data_root, settings, fs, run.meeting,
                                      meeting_record._pack_tier(data_root, run.meeting), run.said.name)
    except PackError as e:
        out.problems.append(str(e))
    except (OSError, ValueError) as e:  # a pack file in use: the confirmation and spellings are kept all the same
        log.warning("the pack of %s couldn't be made again after confirming: %s", run.meeting, type(e).__name__)
        why = "the file is in use" if isinstance(e, PermissionError) else type(e).__name__
        out.problems.append(f"The clean transcript couldn't be written ({why}): run kb meeting {run.meeting} to write it "
                            "from this confirmation.")
    log.info("normalize file %s confirmed %s: %d speakers named, %d corrections, %d answers, %d spellings, %d problems",
             run.meeting, "by DocRepo" if how == meeting_clean.BY_DOCREPO else "in the window", len(c.speakers),
             len(c.corrections), len(c.answers), out.spellings, len(out.problems))
    return out


# ---- fewer stops (release 5.298; the design workspace's docs/mods/meeting-guide-plan.md, MG2 and MG3) ----
def _labels(labels: Sequence[str], said: str) -> str:
    return f"{_and(list(labels))} {said}"


def _count(n: int, one: str, many: str) -> str:
    return one if n == 1 else f"{n} {many}"


#: Numbers written in words (after a separate review of 5.298): a correction with one on either side always needs the owner.
NUMBER_WORDS = re.compile(
    r"(?<![^\W\d_])(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|"
    r"millions?|half|halves|quarters?|dozens?)(?![^\W\d_])", re.IGNORECASE)
#: Words that are units without a number in digits before them (``meeting_check.units_of`` has those): a correction that
#: changes which of them it has needs the owner. Single letters aren't among them ("a", "m"): they're words too.
UNIT_WORDS = frozenset(
    {w for w in meeting_check.SAME_UNIT if len(w) > 1}
    | {"psi", "psig", "psia", "bar", "barg", "bara", "kpa", "mpa", "pa", "gpm", "mph", "rpm", "ppm", "hz", "mm", "cm", "km",
       "inch", "inches", "litre", "litres", "liter", "liters", "gallon", "gallons", "kw", "mw", "kv", "amp", "amps", "ton",
       "tons", "tonne", "tonnes", "lb", "lbs", "pound", "pounds", "degree", "degrees", "deg", "cubic", "day", "days", "week",
       "weeks", "month", "months", "year", "years", "cent"})
_WORD = re.compile(r"%|[^\W\d_]+")


def _units(text: str) -> list[str]:
    """The unit words in ``text``, each as ``meeting_check`` compares it ("months" as "month", "percent" as "%")."""
    return sorted(meeting_check._unit(w) for w in _WORD.findall(text) if w.casefold() in UNIT_WORDS or w == "%")


def changes_a_number(original: str, corrected: str) -> bool:
    """Whether a correction may change a number, as the gate counts it (after a separate review of 5.298; the plan's 1.4, a
    changed number or unit always needs the owner): its corrected words gain digits the original lacks ("fifty psi" to
    "15 psi"), its digits change (``number-changed``), or either side has a number in words ("three months")."""
    were, are = meeting_check._DIGITS.findall(original), meeting_check._DIGITS.findall(corrected)
    return bool(set(are) - set(were)) or are != were or bool(NUMBER_WORDS.search(original) or NUMBER_WORDS.search(corrected))


def changes_a_unit(original: str, corrected: str) -> bool:
    """Whether a correction changes a unit, as the gate counts it: the word after a number (``unit-changed``), or which unit
    words it has ("psi" to "barg")."""
    return meeting_check.unit_changed(original, corrected) or _units(original) != _units(corrected)


def nothing_needs_you(report: Report, transcript: str | None = None) -> list[str]:
    """What in a normalize file needs the owner before its speaker map is confirmed (MG3's gate, decision 1422): empty when
    nothing does, and DocRepo may confirm it as proposed. The gate: the check stopped nothing and warned of nothing; the
    file asks no questions; no correction may change a number or a unit (``changes_a_number``, ``changes_a_unit``), but one
    by ``vocabulary`` to a term in the vocabulary ("pee two oh four" to "P-204A"); every speaker is a person in People at
    high confidence, each on one label only, or there are none; ``degraded_from`` is null; no correction's basis is
    ``inference``; and, when ``transcript`` is given, the file names it (the one the pack reads). Each reason in the
    guide's words ("2 questions", "a correction that changes a number", "Speaker 4 unknown"): counts, codes and the
    transcript's own labels, never the file's words."""
    n = report.normalize
    if report.stopped or n is None:
        return ["the check refused the file"]
    out: list[str] = []
    if transcript is not None and fold(n.transcript) != fold(transcript):
        out.append(f"it's for {n.transcript}, not {transcript}")
    stopped = stopped_items(report)
    if stopped:
        out.append(f"the check stopped {_n(stopped, 'item')}")
    if report.questions:
        out.append(_count(report.questions, "a question", "questions"))
    warned: dict[str, set[str]] = {}
    for f in report.warnings:
        warned.setdefault(f.where, set()).add(f.kind)
    number = unit = 0
    for i, c in enumerate(n.corrections):
        kinds = warned.get(f"corrections[{i}]", set())
        if not c.ok:
            continue
        if meeting_check.NUMBER_CHANGED in kinds:
            number += 1
        elif meeting_check.UNIT_CHANGED in kinds:
            unit += 1
        elif c.basis == "vocabulary" and meeting_check.NOT_IN_VOCABULARY not in kinds:
            continue  # a term in the vocabulary: a tag's or a name's spelling, numbers and all
        elif changes_a_number(c.original, c.corrected):
            number += 1
        elif changes_a_unit(c.original, c.corrected):
            unit += 1
    if number:
        out.append(_count(number, "a correction that changes a number", "corrections that change a number"))
    if unit:
        out.append(_count(unit, "a correction that changes a unit", "corrections that change a unit"))
    kinds = [f.kind for f in report.warnings]
    other = len(kinds) - kinds.count(meeting_check.NUMBER_CHANGED) - kinds.count(meeting_check.UNIT_CHANGED)
    if other:
        out.append(f"{_n(other, 'other warning' if number or unit else 'warning')} from the check")
    guessed = sum(1 for c in n.corrections if c.ok and c.basis == "inference")
    if guessed:
        out.append(_count(guessed, "a correction by inference", "corrections by inference"))
    offered = [s for s in n.speakers if s.ok]
    unknown = [s.label for s in offered if s.unknown]
    elsewhere = [s.label for s in offered if not s.unknown and not s.person]
    unsure = [s for s in offered if s.person and s.confidence != "high"]
    if unknown:
        out.append(_labels(unknown, "unknown"))
    if elsewhere:
        out.append(_labels(elsewhere, "not in People"))
    for level in ("medium", "low"):
        at = [s.label for s in unsure if s.confidence == level]
        if at:
            out.append(_labels(at, f"at {level} confidence"))
    people: dict[str, list[str]] = {}
    for s in offered:
        if s.person:
            people.setdefault(s.person, []).append(s.label)
    for labels in people.values():
        if len(labels) > 1:  # two voices made one person: the owner says whether they are (after a separate review)
            out.append(_labels(labels, "the same person"))
    if n.degraded_from:
        out.append(f"the speakers can't be told apart from {n.degraded_from}")
    return out


def needs_words(needs: Sequence[str]) -> str:
    """The speaker map's line of what needs the owner: "What needs you: 2 questions, a correction that changes a number,
    Speaker 4 unknown." """
    return f"What needs you: {', '.join(needs)}." if needs else ""


def confirm_by_docrepo(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, run: NormalizeRun,
                       at: datetime) -> Confirmation:
    """DocRepo confirms meeting-normalize's file as proposed (MG3, decision 1422), when nothing in it needs the owner: exactly
    what ``kb meeting --confirm-as-proposed`` keeps (``meeting_clean.as_proposed``, which ``starting`` equals once nothing is
    warned), its ``how`` ``meeting_clean.BY_DOCREPO``, and the pack made again with its own tier. No spelling goes into the
    vocabulary file: those wait for the owner's Do again… on the speaker map. Process with Copilot calls it, only while it's open on the meeting.
    Raises ``ValueError`` when something needs the owner, as ``confirm`` raises for the rest."""
    needs = nothing_needs_you(run.report, run.said.name)
    if needs:
        raise ValueError(needs_words(needs))
    return confirm(conn, data_root, fs, settings, run, meeting_clean.as_proposed(run.report), [], at, meeting_clean.BY_DOCREPO)


def could_add(run: NormalizeRun, model: Model, labels: Iterable[tagged.Label], file: vocabulary.Vocabulary) -> int:
    """How many spellings the owner could add from a file confirmed as proposed: those its corrections would add, ticked in
    the Confirm window (``spellings``), which DocRepo's own confirmation never adds (MG3)."""
    return len(spellings(run, model, labels, meeting_clean.as_proposed(run.report).corrections, file))


def skip_normalize(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str,
                   transcript: str | None, at: datetime) -> Confirmation:
    """Use it as written (MG2 and MG17, decision 1421): a transcript with no speaker labels, such as a Zoom AI summary,
    confirmed as it is, with no speaker map: an empty ``meeting_check.Normalize`` through ``meeting_clean.confirmed``, its
    ``how`` ``meeting_clean.NO_SPEAKER_MAP``, kept in ``Imports``, then the pack made again with its own tier
    (``meeting_pack.build``), so the clean transcript is the numbered one's turns and meeting-extract is next. ``transcript``
    is the one the pack reads (the newest, when None). Raises ``PackError`` when there's no such transcript or it can't be
    read, ``ValueError`` when it has speaker labels (meeting-normalize maps those), and ``OSError`` when the confirmation
    can't be written; a pack that can't be made again is a problem, as ``confirm`` has it."""
    model = Model(conn)
    doc = meeting_pack.choose_transcript(model, meeting_id, transcript)
    if doc is None:
        raise PackError(f"{meeting_id} has no transcript to use as written.")
    said = meeting_pack.read_transcript(data_root, meeting_id, doc)
    if said.reading.speakers:
        raise ValueError(f"{said.name} has speaker labels: meeting-normalize maps them.")
    c = meeting_clean.confirmed(meeting_check.Normalize(meeting_id, said.name), Choices(), said.fingerprint, at,
                                meeting_clean.NO_SPEAKER_MAP)
    meeting_clean.write_confirmed(fs, data_root, c)
    out = Confirmation(c)
    try:
        out.pack = meeting_pack.build(conn, data_root, settings, fs, meeting_id, meeting_record._pack_tier(data_root, meeting_id),
                                      said.name)
    except PackError as e:
        out.problems.append(str(e))
    except (OSError, ValueError) as e:  # a pack file in use: the confirmation is kept all the same
        log.warning("the pack of %s couldn't be made again after using it as written: %s", meeting_id, type(e).__name__)
        why = "the file is in use" if isinstance(e, PermissionError) else type(e).__name__
        out.problems.append(f"The clean transcript couldn't be written ({why}): run kb meeting {meeting_id} to write it "
                            "from this confirmation.")
    log.info("transcript of %s used as written, with no speaker map: %d problems", meeting_id, len(out.problems))
    return out


# ---- Keep ----
def kept_already(model: Model, data_root: Path, meeting_id: str, text: str) -> bool:
    """The record is kept on the meeting already, word for word (as ``meeting_record.keep`` tells)."""
    body = meeting_record.body_of(text)
    return any(meeting_record._kept_body(transcripts.path_of(data_root, meeting_id, d.name)) == body
               for d in meeting_record.records_of(model, meeting_id))


@dataclass
class KeepOutcome:
    """What Keep did: the record kept (None when it wasn't), the words to say, and whether they're an error."""

    kept: meeting_record.Kept | None
    words: str
    error: bool = False


def _codes(findings: Sequence[meeting_check.Finding], limit: int = 3) -> list[str]:
    return list(dict.fromkeys(f.kind for f in findings))[:limit]


def keep_record(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str, at: datetime,
                summary: str | None = None, model: Model | None = None) -> KeepOutcome:
    """Keep (decisions 1246, 1247 and 1263), as ``meeting-keep``: read meeting-reconcile's record from Copilot's folder,
    check it, and keep it on the meeting; with ``summary`` "replace", its abstract replaces the meeting's summary. Since
    release 5.308 ``model``, docs.db as it is now (read before anything is written here), is what the check reads."""
    if not settings.copilot_folder:
        return KeepOutcome(None, "Copilot's folder isn't set in Settings, so there's no record to keep.", True)
    try:
        text = meeting_record.read_record(settings.copilot_folder, meeting_id)
        if text is None:
            return KeepOutcome(None, "meeting-reconcile's record isn't in Copilot's folder any more.", True)
        report = meeting_record.check_record(text, meeting_record.context(conn, data_root, settings, meeting_id, model=model))
    except PackError as e:
        return KeepOutcome(None, str(e), True)
    if not report.keepable:
        codes = ", ".join(_codes(report.problems)) or "not-a-record"
        return KeepOutcome(None, f"The record can't be kept: the check found problems ({codes}). Nothing was kept.", True)
    try:
        kept = meeting_record.keep(conn, data_root, fs, settings, meeting_id, text, report, at, summary, model=model)
    except meeting_record.KeepError as e:
        return KeepOutcome(None, str(e), True)
    if kept.already:
        words = f"That record is kept already, as {kept.name}."
    else:
        words = f"Kept {kept.name} on the meeting, described {meeting_record.RECORD_DESCRIPTION}."
    if kept.summary == "set":
        words += " Its abstract is the meeting's Summary now."
    elif kept.summary == "replaced":
        words += " Its abstract is the meeting's Summary now, in place of the one it had."
    words += "".join(f" Problem: {p}" for p in kept.problems)
    return KeepOutcome(kept, words, bool(kept.problems))


def use_abstract(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str,
                 kept: meeting_record.Kept, at: datetime) -> KeepOutcome:
    """The Summary question's yes (decision 1263, after a separate review of 5.286): the abstract of the record just kept
    replaces the meeting's Summary, read from the meeting's own copy (``kept.name``), never from Copilot's folder again,
    so a record meeting-reconcile writes again while the question is open is neither kept nor used."""
    from docrepo import edits

    body = meeting_record._kept_body(transcripts.path_of(data_root, meeting_id, kept.name))
    record = meeting_record.check_record(body, meeting_record.Context(meeting_id)).record if body is not None else None
    words = record.abstract_words() if record is not None else ""
    if not words:
        return KeepOutcome(kept, f"{kept.name} on the meeting has no abstract to use, so the Summary is as it was.", True)
    out = transcripts.set_summary(conn, data_root, fs, meeting_id, words, at, meeting_record.SUMMARY_TYPE, settings)
    problems = list(out.problems)
    edits.write_touched_pages(conn, data_root, fs, at, problems, [meeting_id], Model(conn))
    log.info("meeting %s's summary replaced by the abstract of %s", meeting_id, kept.name)
    words = "Its abstract is the meeting's Summary now, in place of the one it had." + "".join(
        f" Problem: {p}" for p in problems)
    return KeepOutcome(replace(kept, summary="replaced", problems=[*kept.problems, *problems]), words, bool(problems))


# ---- the steps ----
@dataclass(frozen=True)
class Step:
    """A step waiting on the owner, as Process with Copilot words it: its kind (``CONFIRM``, ``KEEP`` or ``SETTLE``, or
    ``ERROR`` when the meeting's files couldn't be read), the meeting, whether its file can be used, its title and line,
    and the codes of what stops it."""

    kind: str
    meeting: str
    usable: bool
    title: str
    line: str
    codes: tuple[str, ...] = ()


#: The words for a file that can't be used, and what to do.
AGAIN = "Have {agent} write it again; DocRepo checks the new one when it lands."


def confirm_step(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str) -> Step | None:
    """Confirm waits: meeting-normalize's file is in Copilot's folder and no confirmation of it is kept."""
    try:
        run = read_run(conn, data_root, settings, model, meeting_id)
    except PackError as e:
        return Step(CONFIRM, meeting_id, False, "meeting-normalize's file can't be read", str(e))
    if run is None or run.confirmed:
        return None
    return run_step(run)


def run_step(run: NormalizeRun) -> Step:
    """Confirm's step for a normalize file read: "Speaker map ready", or, for a file the check refused whole, why it can't
    be used, with its codes (Process with Copilot's speaker step too, release 5.297)."""
    if run.report.stopped:
        codes = tuple(_codes(run.report.problems))
        return Step(CONFIRM, run.meeting, False, "meeting-normalize's file can't be used",
                    f"{code_words(codes[0])} {AGAIN.format(agent='meeting-normalize')}", codes)
    return Step(CONFIRM, run.meeting, True, "Speaker map ready", proposes_words(run))


def keep_step(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str) -> Step | None:
    """Keep waits: meeting-reconcile's record is in Copilot's folder, and it isn't kept on the meeting word for word."""
    if not settings.copilot_folder:
        return None
    try:
        text = meeting_record.read_record(settings.copilot_folder, meeting_id)
        if text is None or kept_already(model, data_root, meeting_id, text):
            return None
        report = meeting_record.check_record(text, meeting_record.context(conn, data_root, settings, meeting_id, model=model))
    except PackError as e:
        return Step(KEEP, meeting_id, False, "Meeting record can't be checked", str(e))
    r = report.record
    again = AGAIN.format(agent="meeting-reconcile")
    if r is None:
        return Step(KEEP, meeting_id, False, "Meeting record can't be kept",
                    f"It can't be read as a meeting record. {again}", ("not-a-record",))
    if not report.keepable:
        codes = tuple(_codes(report.problems))
        return Step(KEEP, meeting_id, False, "Meeting record can't be kept",
                    f"The check found {_n(len(report.problems), 'problem')} in it. {again}", codes)
    found = "The check found no problems."
    if report.warnings:
        found = f"The check found no problems, and warned of {len(report.warnings)} ({', '.join(_codes(report.warnings))})."
    tier = (r.tier or "no tier").capitalize()
    return Step(KEEP, meeting_id, True, "Meeting record ready",
                f"{tier}, {_n(len(r.sections), 'section')}, every item cited. {found} Keep saves it on the meeting, "
                "marked AI.")


# ---- Settle (release 5.290, stage H's part 2; the design workspace's docs/mods/meeting-settle-plan.md) ----
@dataclass
class ProposalsRun:
    """meeting-reconcile's proposals for a meeting, read from Copilot's folder and checked as ``kb meeting --check``
    checks them (against the record's item IDs when the record is there too): their text and digest, the check's report,
    what they were checked against (the turns, as cleaned when the owner's confirmation is of this transcript), the
    run's mode (``meeting_pack.BOTH``, ``NOTES_ONLY`` or ``TRANSCRIPT_ONLY``, which ``meeting_file.starting`` reads) and
    the day the meeting's record was kept (None when none is)."""

    meeting: str
    text: str
    digest: str
    report: meeting_record.ProposalsReport
    context: meeting_record.Context
    mode: str
    kept: date | None

    def turn_list(self) -> list[turns.Turn]:
        """The turns a citation shows: the clean ones when there are, else as numbered."""
        return list(self.context.cleaned or self.context.numbered)

    @property
    def confirmed(self) -> bool:
        return bool(self.context.cleaned)

    def known_turns(self) -> set[str]:
        """What a citation may name: the transcript's turns, and ``N`` when the meeting has notes."""
        return {t.id.upper() for t in self.context.numbered} | ({"N"} if self.context.has_notes else set())


#: A kept record's banner says the day it was checked and kept (``meeting_record.banner``).
_KEPT_ON = re.compile(r"checked by DocRepo on (\d{4}-\d{2}-\d{2})")


def kept_on(model: Model, data_root: Path, meeting_id: str) -> date | None:
    """The day the meeting's newest kept record was kept, read from its banner; None when it has none."""
    for d in reversed(meeting_record.records_of(model, meeting_id)):
        try:
            with transcripts.path_of(data_root, meeting_id, d.name).open(encoding="utf-8") as f:
                first = f.readline()
        except (OSError, UnicodeDecodeError):
            continue
        m = _KEPT_ON.search(first)
        if m:
            try:
                return date.fromisoformat(m.group(1))
            except ValueError:
                continue
    return None


def run_mode(ctx: meeting_record.Context) -> str:
    """The run's mode as the pack has it: notes and transcript, notes only, or transcript only."""
    if ctx.has_notes:
        return meeting_pack.BOTH if ctx.has_transcript else meeting_pack.NOTES_ONLY
    return meeting_pack.TRANSCRIPT_ONLY


def read_proposals(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model,
                   meeting_id: str) -> ProposalsRun | None:
    """The meeting's proposals, read and checked; None when Copilot's folder isn't set or the file isn't there.
    ``PackError`` when it, the record or the transcript can't be read."""
    if not settings.copilot_folder:
        return None
    text = meeting_record.read_proposals(settings.copilot_folder, meeting_id)
    if text is None:
        return None
    ctx = meeting_record.context(conn, data_root, settings, meeting_id, model=model)  # the caller's Model (release 5.308)
    record_ids = None
    record_text = meeting_record.read_record(settings.copilot_folder, meeting_id)
    if record_text is not None:
        record = meeting_record.check_record(record_text, ctx).record
        record_ids = record.ids() if record is not None else None
    report = meeting_record.check_proposals(text, ctx, record_ids)
    log.info("proposals %s read for the page: %d problems, %d warnings%s", meeting_id, len(report.problems),
             len(report.warnings), ", stopped" if report.stopped else "")
    return ProposalsRun(meeting_id, text, meeting_file.digest(text), report, ctx, run_mode(ctx),
                        kept_on(model, data_root, meeting_id))


def meeting_turns(model: Model, data_root: Path, meeting_id: str) -> tuple[list[turns.Turn], bool] | None:
    """The turns a cited turn is shown from (decisions 1273 and 1396): the transcript the run reads (``run_transcript``),
    cleaned when the owner's confirmation is of it, with whether they are; None when the meeting has no transcript.
    ``PackError`` when it can't be read."""
    doc = meeting_pack.run_transcript(model, data_root, meeting_id)
    if doc is None:
        return None
    said = meeting_pack.read_transcript(data_root, meeting_id, doc)
    numbered = list(said.reading.turns)
    kept = meeting_clean.read_confirmed(data_root, meeting_id)
    if kept is not None and kept.fingerprint == said.fingerprint:
        return meeting_clean.clean_turns(numbered, kept)[0], True
    return numbered, False


def kept_words(kept: date | None, today: date) -> str:
    """"From its meeting record, kept today." or "…, kept Tue 15 Dec."."""
    if kept is None:
        return "From its meeting record."
    return f"From its meeting record, kept {'today' if kept == today else day_words(kept)}."


def settle_step(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str,
                today: date | None = None) -> Step | None:
    """Settle waits (call H1): meeting-reconcile's proposals are in Copilot's folder, a record is kept on the meeting,
    and the file isn't settled. A file the check refuses whole, or with nothing in it offered, can't be used: its codes,
    and what to do."""
    if not settings.copilot_folder or not meeting_record.proposals_path(settings.copilot_folder, meeting_id).is_file():
        return None
    if not meeting_record.records_of(model, meeting_id):
        return None
    try:
        run = read_proposals(conn, data_root, settings, model, meeting_id)
    except PackError as e:
        return Step(SETTLE, meeting_id, False, "The proposals can't be checked", str(e))
    if run is None or meeting_file.is_settled(conn, data_root, run.digest):
        return None
    step = proposals_step(run)
    if not step.usable:
        return step
    return replace(step, line=kept_words(run.kept, today or date.today()) + _backed(run))


def _backed(run: ProposalsRun) -> str:
    """" Follow-ups your notes back start accepted." when one does and the run has notes, else ""."""
    if run.mode != meeting_pack.TRANSCRIPT_ONLY and any(p.kind == "follow-up" and p.notes_backed for p in run.report.offered()):
        return " Follow-ups your notes back start accepted."
    return ""


#: The proposals' kinds, in the order their counts are said, with their plurals.
KINDS = (("follow-up", "follow-ups"), ("decision", "decisions"), ("question", "questions"), ("spelling", "spellings"))


def proposals_words(run: ProposalsRun) -> str:
    """The proposals counted by kind (release 5.297, MG1): "18 proposals: 10 follow-ups, 3 decisions, 2 questions, 3
    spellings. Follow-ups your notes back start accepted." """
    offered = run.report.offered()
    kinds = [_n(n, one, many) for one, many in KINDS if (n := sum(1 for p in offered if p.kind == one))]
    return f"{_n(len(offered), 'proposal')}: {', '.join(kinds)}.{_backed(run)}"


def proposals_step(run: ProposalsRun) -> Step:
    """The proposals as a step: "18 proposals from this meeting" with their counts by kind, or, refused whole or with
    nothing offered, why they can't be used and what to do, with their codes."""
    offered = run.report.offered()
    if run.report.stopped or not offered:
        codes = tuple(_codes(run.report.problems))
        said = meeting_settle.code_words(codes[0]) if codes else "It proposes nothing."
        return Step(SETTLE, run.meeting, False, "The proposals can't be used",
                    f"{said} {AGAIN.format(agent='meeting-reconcile')}", codes)
    return Step(SETTLE, run.meeting, True, f"{_n(len(offered), 'proposal')} from this meeting", proposals_words(run))


@dataclass(frozen=True)
class Review:
    """Process with Copilot's last step (release 5.297, MG1: Keep and settle as one review): the record's step
    (``keep_step``: None when it's kept already or isn't there), whether a record is kept on the meeting, the proposals'
    step (``proposals_step``, or one that says they can't be read; None when there's no proposals file) and the file read,
    and whether they're settled."""

    record: Step | None
    kept: bool
    proposals: Step | None
    run: ProposalsRun | None
    settled: bool


def review_step(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str) -> Review:
    """The record and its proposals, as the guide's review reads them: what Keep would do, and what Settle would."""
    record = keep_step(conn, data_root, settings, model, meeting_id)
    kept = bool(meeting_record.records_of(model, meeting_id))
    if not settings.copilot_folder or not meeting_record.proposals_path(settings.copilot_folder, meeting_id).is_file():
        return Review(record, kept, None, None, False)
    try:
        run = read_proposals(conn, data_root, settings, model, meeting_id)
    except PackError as e:
        return Review(record, kept, Step(SETTLE, meeting_id, False, "The proposals can't be checked", str(e)), None, False)
    if run is None:
        return Review(record, kept, None, None, False)
    return Review(record, kept, proposals_step(run), run, meeting_file.is_settled(conn, data_root, run.digest))


#: The steps in the order the owner works (decision 1262): the first that waits is ``waiting``'s; Settle last (release
#: 5.290, call H1).
STEPS: list[Callable[[sqlite3.Connection, Path, Settings, Model, str], Step | None]] = [confirm_step, keep_step, settle_step]


def waiting(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str,
            today: date | None = None) -> Step | None:
    """The first step waiting on the owner for a meeting (decision 1262), or None: nothing waiting. A task that
    isn't a meeting has none, whatever is in Copilot's folder under its ID (after a separate review of 5.286). ``today``
    is the app's (``ctx.now()``), for Settle's "kept today"; the computer's date when not given."""
    t = model.tasks.get(meeting_id)
    if t is None or t.discarded or not t.meeting or not settings.copilot_folder:
        return None
    for find in STEPS:
        if find is settle_step:
            step = settle_step(conn, data_root, settings, model, meeting_id, today)
        else:
            step = find(conn, data_root, settings, model, meeting_id)
        if step is not None:
            return step
    return None
