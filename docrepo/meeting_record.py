"""The meeting record's and the proposals' check, and Keep (release 5.267, stage F of meeting processing; the design
workspace's ``docs/mods/meeting-processing-plan.md``, decisions 1242 to 1250, carrying out 1025, 1027 and 1028). No Qt.

The meeting-reconcile agent writes two files into Copilot's folder, which DocRepo only reads:

- ``<meeting ID>-record.md``, the **meeting record** (format ``docrepo-meeting-record-1``, decision 1242): a front matter
  of ``key: value`` lines, then fixed sections of cited items;
- ``<meeting ID>-proposals.json``, the **proposals** (format ``docrepo-meeting-proposals-1``, decision 1243): the
  follow-ups, decisions, questions for people and spellings the owner settles (stage G and H; nothing here makes them).

``check_record`` and ``check_proposals`` read them against the meeting (``Context``: its transcript's turns as numbered
and as cleaned, whether it has notes, People, the tag list, the tag patterns, the pack's vocabulary and the open tasks),
before the owner sees any of it (decision 1244). A **problem** means the record can't be kept, or the proposal isn't
offered (or, in the proposals' own fields, the whole file can't be used); a **warning** is shown beside its item. A
finding names its code and where it is (``front matter``, ``tier``, ``Abstract``, ``F2``, ``line 31``, ``items[3]``,
``A4``), never the file's words, so the findings can be printed and logged.

Since release 5.280 (the bar for what's an item, the design workspace's ``docs/mods/memos-2026-12-16-evening-plan.md``,
section 1, decisions 1361 to 1370) a full record may have a **Background** after its abstract: what the meeting
explained, as paragraphs B1 on, with no label (decision 1367). The check warns, without refusing, when a section has more
items than the bar's scale for the meeting's length (decision 1366, ``many-findings`` and the like, ``SCALE``), and when an
item cites more turns than the bar allows (decision 1368, ``many-citations``); these warnings are decision 1369's.

Since release 5.289 (stage H's part 1, the design workspace's ``docs/mods/meeting-settle-plan.md``; decision 1380, a
follow-up's background) a follow-up proposal may have a ``background``: one to three sentences on why it was asked,
citing turns as the record does (``[T021]``). It's optional, so a file written before still passes; its turns must be
there, an ``[N]`` needs notes, and an address or a path in it is a problem, each stopping only its own proposal.

``keep`` (decision 1247) is the owner's Keep, run by the ``meeting-keep`` command: a record with no problem is kept on
the meeting as a saved file of DocRepo's own, ``record.md`` (then ``record-2.md``; never over a file), its first line an
AI banner, described "Meeting record (AI, unreviewed)", its text read for search; its abstract becomes the meeting's
summary when it has none. Everything an LLM wrote stays text: data, never instructions. The extraction
(``<meeting ID>-extract.md``) is never read here.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docrepo import agent_pack, meeting_agents, meeting_check, meeting_clean, tagged, turns
from docrepo.config import Settings
from docrepo.meeting_check import Finding, fold, kind_lines, quote_pattern, words_pattern
from docrepo.model import Document, Model, Person
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: The two formats (decisions 1242 and 1243), as the agent's file gives them.
RECORD_FORMAT = meeting_agents.RECORD_FORMAT
PROPOSALS_FORMAT = meeting_agents.PROPOSALS_FORMAT


@dataclass(frozen=True)
class Section:
    """One of the record's sections: its heading, its items' letter, its labels (none for a section without), and
    whether a light record has it."""

    name: str
    letter: str
    labels: tuple[str, ...] = ()
    light: bool = True


#: The record's sections, in their order (decision 1242; the labels are decision 1026's).
SECTIONS = (
    Section("Abstract", ""),
    Section("Background", "B", light=False),  # release 5.280, decision 1367
    Section("Timeline", "E", light=False),
    Section("Findings", "F", ("stated", "data", "verified"), light=False),
    Section("Hypotheses", "H", ("believed", "unconfirmed", "disputed", "confounded", "speculative", "pending data"),
            light=False),
    Section("Decisions and leanings", "D", ("decided", "agreed", "leaning", "position")),
    Section("Follow-ups", "A", ("stated", "implied")),
    Section("Conflicts and unresolved details", "C"),
    Section("Vocabulary additions", "V"),
)
ABSTRACT = SECTIONS[0].name
LIGHT_SECTIONS = tuple(s.name for s in SECTIONS if s.light)
#: The front matter's fields, each once, in any order.
RECORD_FIELDS = ("format", "generated_by", "review_status", "meeting", "meeting_date", "tier", "extraction", "attendees",
                 "people_mentioned", "tags", "topics", "sources")
LIST_FIELDS = ("attendees", "people_mentioned", "tags", "topics", "sources")
TIERS = ("light", "full")
CONFIDENCES = meeting_check.CONFIDENCES
#: ``extraction`` with a transcript, and without one.
BLIND, NO_EXTRACTION = "blind (by instruction)", "none"
#: An empty list in the front matter.
NONE = "none"
#: The most lines of words the abstract may have.
MAX_ABSTRACT = 5
#: The bar's scale (release 5.280, decision 1366): the most items a section has in half an hour of meeting before the
#: check warns, by section, and that warning's code. Background's five is for the whole meeting (decision 1362).
SCALE = {"Findings": (5, "many-findings"), "Hypotheses": (2, "many-hypotheses"),
         "Decisions and leanings": (5, "many-decisions"), "Conflicts and unresolved details": (3, "many-conflicts")}
MAX_BACKGROUND = 5
#: The most turns an item cites, and a Background paragraph (decision 1368), before the check warns.
MAX_CITED, MAX_CITED_BACKGROUND = 3, 5

#: The proposals: each kind's letter and its own fields, beside the five every item has.
COMMON_FIELDS = ("kind", "id", "text", "source", "cites")
KIND_FIELDS = {"follow-up": ("owner", "due", "explicit", "notes_backed", "task"), "decision": ("label",),
               "question": ("person",), "spelling": ("term", "term_kind", "also_written", "heard_as")}
#: The fields a kind may have and needn't (release 5.289, decision 1380: a follow-up's background; release 5.314, decision
#: 1512: on any kind, ``note``, the owner's line in the notes that backs it, word for word).
OPTIONAL_FIELDS = {"follow-up": ("background", "note"), "decision": ("note",), "question": ("note",), "spelling": ("note",)}
#: The most characters a ``note`` may have (decision 1512).
MAX_NOTE = 300
LETTERS = {"follow-up": "A", "decision": "D", "question": "Q", "spelling": "V"}
SOURCES = ("both", "transcript only", "notes only", "conflict")
EXPLICIT = ("stated", "implied")
PROPOSED_DECISIONS = ("decided", "agreed")
TERM_KINDS = ("person", "tag", "term", "acronym")
#: The kinds whose proposals are a record item's (a question has no section of its own in the record).
IN_RECORD = ("follow-up", "decision", "spelling")

# The findings' codes. The ones the normalize file's check has too:
NOT_JSON, WRONG_FORMAT, WRONG_MEETING = meeting_check.NOT_JSON, meeting_check.WRONG_FORMAT, meeting_check.WRONG_MEETING
MISSING_FIELD, UNKNOWN_FIELD, BAD_FIELD = meeting_check.MISSING_FIELD, meeting_check.UNKNOWN_FIELD, meeting_check.BAD_FIELD
ADDRESS, DUPLICATE, UNKNOWN_PERSON = meeting_check.ADDRESS, meeting_check.DUPLICATE, meeting_check.UNKNOWN_PERSON
NO_SUCH_TURN = meeting_check.NO_SUCH_TURN
# The record's problems:
NOT_A_RECORD, UNKNOWN_SECTION, OUT_OF_ORDER, NOT_IN_TIER = "not-a-record", "unknown-section", "out-of-order", "not-in-tier"
LONG_ABSTRACT, BAD_ITEM, BAD_ID, BAD_LABEL = "long-abstract", "bad-item", "bad-id", "bad-label"
NO_CITATION, NO_NOTES, QUOTE_NOT_FOUND = "no-citation", "no-notes", "quote-not-found"
# The record's warnings:
UNKNOWN_TAG = "unknown-tag"
MANY_BACKGROUND, MANY_CITATIONS = "many-background", "many-citations"  # release 5.280, with SCALE's
# The proposals' warnings:
OWNER_NOT_IN_PEOPLE, PERSON_NOT_IN_PEOPLE, UNKNOWN_TASK = "owner-not-in-people", "person-not-in-people", "unknown-task"
NOT_IN_RECORD, ALREADY_KNOWN = "not-in-record", "already-known"
NOTE_NOT_FOUND = "note-not-found"

#: Where a finding about the front matter as a whole is, and about the proposals file's own fields.
FRONT, FILE = "front matter", meeting_check.FILE

_FIELD = re.compile(r"^([A-Za-z_]+)\s*:\s*(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^- \*\*([A-Za-z]+)(\d+)(?: \(([^()]*)\))?\.\*\*(?:\s+(.*))?$")
_CONTINUED = re.compile(r"^ {2,}\S")
_CITE = re.compile(r"\[(T\d+|N)\]", re.I)
_QUOTE = re.compile(r"“([^”\n]+)”|\"([^\"\n]+)\"")
#: A link, an HTML tag, a code fence or a table's row: never in a record.
_MARKUP = re.compile(r"\]\(|<[A-Za-z/!][^>]*>|^\s*(?:```|~~~)|^\s*\|")
_ATTENDEE = re.compile(r"^(.+?)\s*\(\s*(P\d+|none)\s*,\s*([A-Za-z]+)\s*\)$", re.I)
_PERSON_ID = re.compile(r"P\d+", re.I)
_TURN_ID = re.compile(r"T\d+", re.I)
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_SHOWN_ID = re.compile(r"[A-Z]\d{1,4}")
_ID_PARTS = re.compile(r"([A-Za-z]+)(\d+)")
_TIER_LINE = re.compile(r"^- \*\*Tier:\*\* (light|full)$", re.M)
#: What a pack's run has, as ``meeting.md`` says it (release 5.297, Process with Copilot's ``progress``).
_MODE_LINE = re.compile(r"^- \*\*What this run has:\*\* (notes and transcript|notes only|transcript only)$", re.M)
_RECORD_NAME = re.compile(r"record(?:-(\d+))?\.md", re.I)
_SPACE_BEFORE = re.compile(r"\s+([.,;:!?])")
#: A turn's time as transcripts write it: 1:02:03, 01:02:03.500 or 12:34.
_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,]\d+)?")


def _nothing(_word: str) -> bool:
    return False


# ---- what a check reads against ----
@dataclass
class Context:
    """What the record and the proposals are checked against: the meeting's ID, the tier its pack was made with (None
    when there's no pack), whether the run has notes, the transcript's turns as numbered and as cleaned (either may be
    empty; the clean ones when the owner's confirmation is of this transcript), People, the tag list's glossary labels
    and aliases (folded, with a tag-shaped one's letters and digits too), whether a tag pattern finds a word, the pack's
    vocabulary (each row's term and Also written, folded, and its Heard as), the open tasks' IDs, and the notes' words."""

    meeting: str
    tier: str | None = None
    has_notes: bool = True
    numbered: Sequence[turns.Turn] = ()
    cleaned: Sequence[turns.Turn] = ()
    people: Mapping[str, Person] = field(default_factory=dict)
    glossary: set[str] = field(default_factory=set)
    pattern_finds: Callable[[str], bool] = _nothing
    known: set[str] = field(default_factory=set)
    heard: set[str] = field(default_factory=set)
    open_tasks: set[str] = field(default_factory=set)
    transcript: str | None = None
    notes: str = ""  # the meeting's notes page as the pack has it, where a proposal's ``note`` is looked for (5.314)

    @property
    def has_transcript(self) -> bool:
        return bool(self.numbered)


def glossary_spellings(labels: Iterable[tagged.Label]) -> set[str]:
    """The tag list's glossary labels and aliases as a record's tags are matched against them: each folded, and a
    tag-shaped one's letters and digits too (so V110 is V-110)."""
    out: set[str] = set()
    for lb in labels:
        if lb.status != "glossary":
            continue
        for name in (lb.label, *lb.aliases):
            if name.strip():
                out.add(fold(name))
                if tagged.tag_like(name):
                    out.add(tagged.key_of(name).casefold())
    return out


def pattern_finder(patterns: Iterable[Any], never: Iterable[str]) -> Callable[[str], bool]:
    """Whether one of the tag patterns (Settings' masks, release 5.80) finds a word, whole, and it isn't on Never a
    tag."""
    finder = tagged.Finder([], patterns, never)

    def finds(word: str) -> bool:
        w = word.strip()
        return bool(w) and any(h.start == 0 and h.end == len(w) and h.how != "never" for h in finder.find_patterns(w))

    return finds


def _pack_tier(data_root: Path, meeting_id: str) -> str | None:
    """The tier the meeting's pack was made with, from its ``meeting.md``; None when there's no pack."""
    from docrepo import meeting_pack

    path = agent_pack.root_of(data_root) / meeting_pack.FOLDER / meeting_id / meeting_pack.MEETING
    try:
        m = _TIER_LINE.search(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    return m.group(1) if m else None


def context(conn: sqlite3.Connection, data_root: Path, settings: Settings, meeting_id: str,
            transcript: str | None = None, model: Model | None = None) -> Context:
    """The meeting as the checks read it: from docs.db (which may be read-only: nothing is written), the transcript the
    pack reads (the one named, else the confirmed one, else the newest: release 5.276), the owner's kept confirmation (its clean turns, when it's of this
    transcript), the pack's tier, Settings' tag patterns and the pack's vocabulary. A task that isn't there, or a
    transcript that can't be read, raises ``meeting_pack.PackError``.

    Since release 5.308 (F3) a caller holding a Model of docs.db as it is now (the windows' shared one, ``ctx.model()``)
    passes it as ``model``, so it isn't read again; without one, as on a read-only connection, it's read here."""
    from docrepo import meeting_pack, vocabulary

    model = model if model is not None else Model(conn)
    t = model.tasks.get(meeting_id)
    page = model.pages.get(meeting_id, "")
    if t is None or t.discarded:
        raise meeting_pack.PackError(f"There's no task {meeting_id}.")
    doc = meeting_pack.run_transcript(model, data_root, meeting_id, transcript)
    numbered: list[turns.Turn] = []
    cleaned: list[turns.Turn] = []
    name = None
    if doc is not None:
        said = meeting_pack.read_transcript(data_root, meeting_id, doc)
        numbered, name = list(said.reading.turns), said.name
        kept = meeting_clean.read_confirmed(data_root, meeting_id)
        if kept is not None and kept.fingerprint == said.fingerprint:
            cleaned = meeting_clean.clean_turns(numbered, kept)[0]
    from docrepo import tagged_masks

    rows = meeting_pack.vocabulary_rows(model, conn, vocabulary.read(data_root))
    return Context(
        meeting=meeting_id, tier=_pack_tier(data_root, meeting_id),
        has_notes=meeting_pack.has_words(page), numbered=numbered, cleaned=cleaned,
        people=model.people, glossary=glossary_spellings(tagged.read_labels(conn)),
        pattern_finds=pattern_finder(tagged_masks.patterns_of(settings.tagged_patterns), settings.tagged_never),
        known=meeting_check.known_spellings(rows), heard={fold(h) for r in rows for h in r.heard_as if h.strip()},
        open_tasks={x.id for x in model.tasks.values() if not x.discarded and x.state != "Closed"}, transcript=name,
        notes=meeting_pack.notes_text(page)[0])


# ---- reading the files ----
def record_path(copilot_folder: str | Path, meeting_id: str) -> Path:
    """Where meeting-reconcile writes the record: ``<Copilot's folder>\\<meeting ID>-record.md``."""
    return Path(copilot_folder) / f"{meeting_id}-record.md"


def proposals_path(copilot_folder: str | Path, meeting_id: str) -> Path:
    """Where meeting-reconcile writes the proposals: ``<Copilot's folder>\\<meeting ID>-proposals.json``."""
    return Path(copilot_folder) / f"{meeting_id}-proposals.json"


def extract_path(copilot_folder: str | Path, meeting_id: str) -> Path:
    """Where meeting-extract writes its extraction. DocRepo only asks whether it's there: it never reads it."""
    return Path(copilot_folder) / f"{meeting_id}-extract.md"


def _read(path: Path) -> str | None:
    from docrepo import tree_files
    from docrepo.meeting_pack import PackError

    if not path.is_file():
        return None
    try:
        return tree_files.read_file(path)
    except ValueError:
        raise PackError(f"{path.name} in Copilot's folder is over {tree_files.MAX_FILE // 1_000_000} MB, so it wasn't "
                        "read.") from None
    except OSError as e:
        raise PackError(f"{path.name} in Copilot's folder can't be read ({e.strerror or type(e).__name__}).") from None


def read_record(copilot_folder: str | Path, meeting_id: str) -> str | None:
    """The record's text (UTF-8, a BOM aside), or None when it isn't there; too large or unreadable raises
    ``meeting_pack.PackError``, as ``meeting_check.read_normalize`` does."""
    return _read(record_path(copilot_folder, meeting_id))


def read_proposals(copilot_folder: str | Path, meeting_id: str) -> str | None:
    """The proposals' text, read as the record's is."""
    return _read(proposals_path(copilot_folder, meeting_id))


# ---- the record ----
@dataclass
class Item:
    """One item of the record: its section, its ID (as written), its label, its words (a continued line joined on), the
    turns and ``N`` it cites, and its line in the file."""

    section: str
    id: str
    label: str | None
    text: str
    cites: list[str] = field(default_factory=list)
    line: int = 0


@dataclass
class Record:
    """The record as read: its front matter's fields (as written), its sections in their order, its items and its
    abstract's lines."""

    fields: dict[str, str] = field(default_factory=dict)
    sections: list[str] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    abstract: list[str] = field(default_factory=list)

    @property
    def tier(self) -> str | None:
        value = self.fields.get("tier", "").strip().lower()
        return value if value in TIERS else None

    def ids(self) -> set[str]:
        """Its items' IDs, as a proposal names them."""
        return {i.id.upper() for i in self.items}

    def items_in(self, section: str) -> list[Item]:
        return [i for i in self.items if i.section == section]

    def listed(self, name: str) -> list[str]:
        """A list field's values: split at ";", ``none`` an empty list."""
        return split_list(self.fields.get(name, ""))

    def abstract_words(self) -> str:
        """The abstract as one paragraph, its citations taken off: what Keep makes the meeting's summary."""
        words = " ".join(" ".join(line.split()) for line in self.abstract if line.strip())
        words = " ".join(_CITE.sub(" ", words).split())
        return _SPACE_BEFORE.sub(r"\1", words)


@dataclass
class RecordReport:
    """What the record's check found. ``record`` is None when it can't be read as one (``not-a-record``)."""

    record: Record | None = None
    problems: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)

    @property
    def keepable(self) -> bool:
        """No problem: the owner may keep it."""
        return self.record is not None and not self.problems


def split_list(value: str) -> list[str]:
    """A front matter list: its values split at ";", each stripped, blanks dropped; the word ``none`` is empty."""
    if fold(value) == NONE:
        return []
    return [v.strip() for v in value.split(";") if v.strip()]


def _shown(letter: str, number: str, line: int) -> str:
    """Where an item's finding is: its ID when it's shaped like one (a capital and digits), else its line."""
    ident = f"{letter}{number}"
    return ident if _SHOWN_ID.fullmatch(ident) else f"line {line}"


class _RecordCheck:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.report = RecordReport()
        self.turns = {t.id.upper(): t for t in ctx.numbered}
        self.clean = {t.id.upper(): t for t in ctx.cleaned}

    def problem(self, kind: str, where: str) -> None:
        self.report.problems.append(Finding(kind, where))

    def warning(self, kind: str, where: str) -> None:
        self.report.warnings.append(Finding(kind, where))

    # -- the front matter --
    def front(self, lines: list[str], record: Record) -> None:
        for line in lines:
            if not line.strip():
                continue
            m = _FIELD.match(line)
            if m is None:
                self.problem(BAD_FIELD, FRONT)
                continue
            key = m.group(1).lower()
            if key not in RECORD_FIELDS:
                self.problem(UNKNOWN_FIELD, FRONT)
            elif key in record.fields:
                self.problem(DUPLICATE, key)
            else:
                record.fields[key] = m.group(2).strip()
        f = record.fields
        for key in RECORD_FIELDS:
            if key not in f:
                self.problem(MISSING_FIELD, key)
        if "format" in f and f["format"] != RECORD_FORMAT:
            self.problem(WRONG_FORMAT, "format")
        if "generated_by" in f and f["generated_by"] != "AI":
            self.problem(BAD_FIELD, "generated_by")
        if "review_status" in f and f["review_status"] != "unreviewed":
            self.problem(BAD_FIELD, "review_status")
        if "meeting" in f and f["meeting"].upper() != self.ctx.meeting.upper():
            self.problem(WRONG_MEETING, "meeting")
        if "meeting_date" in f and not _is_date(f["meeting_date"]):
            self.problem(BAD_FIELD, "meeting_date")
        if "tier" in f and f["tier"].lower() not in TIERS:
            self.problem(BAD_FIELD, "tier")
        if "extraction" in f and fold(f["extraction"]) != (BLIND if self.ctx.has_transcript else NO_EXTRACTION):
            self.problem(BAD_FIELD, "extraction")
        for key in LIST_FIELDS:
            if key in f and not f[key].strip():
                self.problem(BAD_FIELD, key)  # an empty list is the word none
        for i, entry in enumerate(record.listed("attendees")):
            m = _ATTENDEE.match(entry)
            if m is None or m.group(3).lower() not in CONFIDENCES:
                self.problem(BAD_FIELD, f"attendees[{i}]")
            elif m.group(2).lower() != NONE and m.group(2).upper() not in self.ctx.people:
                self.problem(UNKNOWN_PERSON, f"attendees[{i}]")
        for i, entry in enumerate(record.listed("people_mentioned")):
            if not _PERSON_ID.fullmatch(entry):
                self.problem(BAD_FIELD, f"people_mentioned[{i}]")
            elif entry.upper() not in self.ctx.people:
                self.problem(UNKNOWN_PERSON, f"people_mentioned[{i}]")

    # -- the body --
    def body(self, lines: list[str], first: int, record: Record) -> None:
        """The sections and their items. ``first`` is the file's line number of ``lines[0]``."""
        unknown = Section("", "")  # under a heading that isn't one: its lines aren't read
        section: Section | None = None
        last = -1
        current: Item | None = None
        tier = record.tier or self.ctx.tier
        for n, line in enumerate(lines, start=first):
            if not line.strip():
                current = None
                continue
            heading = _HEADING.match(line)
            if heading:
                current = None
                found = next((s for s in SECTIONS if fold(s.name) == fold(heading.group(2))), None)
                if len(heading.group(1)) != 2 or found is None:
                    self.problem(UNKNOWN_SECTION, f"line {n}")
                    section = unknown
                    continue
                index = SECTIONS.index(found)
                if found.name in record.sections:
                    self.problem(DUPLICATE, found.name)
                elif index < last:
                    self.problem(OUT_OF_ORDER, found.name)
                if tier == "light" and not found.light:
                    self.problem(NOT_IN_TIER, found.name)
                if found.name not in record.sections:
                    record.sections.append(found.name)
                last, section = max(last, index), found
                continue
            where = f"line {n}"
            if section is None:
                self.problem(BAD_ITEM, where)  # nothing goes before the first heading
            elif section is unknown:
                pass  # under a heading that isn't one: said once, at the heading
            elif section.name == ABSTRACT:
                where = ABSTRACT
                if _ITEM.match(line) or _MARKUP.search(line):
                    self.problem(BAD_ITEM, where)
                else:
                    record.abstract.append(line)
            elif (m := _ITEM.match(line)) is not None:
                letter, number, label, words = m.group(1), m.group(2), m.group(3), m.group(4) or ""
                current = Item(section.name, f"{letter}{number}", label, words, line=n)
                record.items.append(current)
                where = _shown(letter, number, n)
                if _MARKUP.search(words):
                    self.problem(BAD_ITEM, where)
            elif current is not None and _CONTINUED.match(line):
                current.text += " " + line.strip()
                where = _shown(*_ID_PARTS.fullmatch(current.id).groups(), current.line)  # type: ignore[union-attr]
                if _MARKUP.search(line):
                    self.problem(BAD_ITEM, where)
            else:
                self.problem(BAD_ITEM, where)
            if agent_pack.ADDRESS.search(line):
                self.problem(ADDRESS, where)

    def abstract(self, record: Record) -> None:
        if ABSTRACT not in record.sections or not any(line.strip() for line in record.abstract):
            self.problem(MISSING_FIELD, ABSTRACT)
            return
        if sum(1 for line in record.abstract if line.strip()) > MAX_ABSTRACT:
            self.problem(LONG_ABSTRACT, ABSTRACT)
        self.cited(" ".join(record.abstract), ABSTRACT, need=False)

    def items(self, record: Record) -> None:
        sections = {s.name: s for s in SECTIONS}
        next_number: dict[str, int] = {}
        used: set[str] = set()
        for item in record.items:
            s = sections[item.section]
            letter, number = _ID_PARTS.fullmatch(item.id).groups()  # type: ignore[union-attr]
            where = _shown(letter, number, item.line)
            key = item.id.upper()
            if letter != s.letter:
                self.problem(BAD_ID, where)
            elif key in used:
                self.problem(DUPLICATE, where)
            else:
                if int(number) != next_number.get(letter, 1):
                    self.problem(BAD_ID, where)
                next_number[letter] = max(next_number.get(letter, 1), int(number) + 1)
                used.add(key)
            label = item.label.strip().lower() if item.label is not None else None
            if (label is None and s.labels) or (label is not None and label not in s.labels):
                self.problem(BAD_LABEL, where)
            if not _CITE.sub("", item.text).strip():
                self.problem(BAD_ITEM, where)
            item.cites = self.cited(item.text, where, need=True)
            most = MAX_CITED_BACKGROUND if s.letter == "B" else MAX_CITED
            if sum(1 for c in item.cites if c != "N") > most:
                self.warning(MANY_CITATIONS, where)

    def scale(self, record: Record) -> None:
        """A section with more items than the bar's scale for the meeting's length, and a Background of more than five
        paragraphs: a warning each, naming the section (decisions 1362 and 1366)."""
        half_hours = half_hours_of(self.ctx.numbered)
        for name, (most, code) in SCALE.items():
            if len(record.items_in(name)) > most * half_hours:
                self.warning(code, name)
        if len(record.items_in("Background")) > MAX_BACKGROUND:
            self.warning(MANY_BACKGROUND, "Background")

    def cited(self, text: str, where: str, need: bool) -> list[str]:
        """The turns and ``N`` some words cite, each checked once: a turn that isn't one, ``N`` with no notes, none when
        one is needed, and a quote that isn't in a turn they cite, as numbered or as cleaned."""
        cites = list(dict.fromkeys(c.upper() for c in _CITE.findall(text)))
        if need and not cites:
            self.problem(NO_CITATION, where)
        if "N" in cites and not self.ctx.has_notes:
            self.problem(NO_NOTES, where)
        cited_turns = [c for c in cites if c != "N"]
        if any(c not in self.turns for c in cited_turns):
            self.problem(NO_SUCH_TURN, where)
        words = [t.text for c in cited_turns for t in (self.turns.get(c), self.clean.get(c)) if t is not None]
        for m in _QUOTE.finditer(text):
            pattern = quote_pattern(m.group(1) or m.group(2))
            if pattern is not None and not any(pattern.search(w) for w in words):
                self.problem(QUOTE_NOT_FOUND, where)
                break
        return cites

    def tags(self, record: Record) -> None:
        """A tag that's neither on the tag list (a glossary label or alias), a tag pattern's find, nor written in a
        Vocabulary additions item: a warning."""
        additions = [i.text for i in record.items_in("Vocabulary additions")]
        for i, tag in enumerate(record.listed("tags")):
            pattern = words_pattern(tag)
            known = (fold(tag) in self.ctx.glossary or tagged.key_of(tag).casefold() in self.ctx.glossary
                     or self.ctx.pattern_finds(tag)
                     or (pattern is not None and any(pattern.search(t) for t in additions)))
            if not known:
                self.warning(UNKNOWN_TAG, f"tags[{i}]")


def half_hours_of(numbered: Sequence[turns.Turn]) -> int:
    """How many half hours the meeting ran, from its last turn's time, at least one: the bar's scale is for half an hour
    (decision 1366). A meeting with no transcript, or no times in it, is taken as half an hour."""
    for turn in reversed(numbered):
        m = _TIME.fullmatch((turn.time or "").strip())
        if m is not None:
            minutes = int(m.group(1) or 0) * 60 + int(m.group(2)) + int(m.group(3)) / 60
            return max(1, -(-int(minutes) // 30))
    return 1


def _is_date(value: str) -> bool:
    if not _ISO.fullmatch(value.strip()):
        return False
    try:
        date.fromisoformat(value.strip())
    except ValueError:
        return False
    return True


def _lines(text: str) -> list[str]:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def check_record(text: str, ctx: Context) -> RecordReport:
    """Check a meeting record (decisions 1242 and 1244) against the meeting. Never raises on what the file holds: every
    fault is a finding, and any problem means it can't be kept."""
    check = _RecordCheck(ctx)
    lines = _lines(text)
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if not lines or lines[0].strip() != "---" or end is None:
        check.problem(NOT_A_RECORD, FRONT)
        return check.report
    record = Record()
    check.front(lines[1:end], record)
    if any(agent_pack.ADDRESS.search(line) for line in lines[1:end]):
        check.problem(ADDRESS, FRONT)
    check.body(lines[end + 1:], end + 2, record)
    check.abstract(record)
    check.items(record)
    check.scale(record)
    check.tags(record)
    check.report.record = record
    return check.report


# ---- the proposals ----
@dataclass
class Proposal:
    """One proposal, as read: the format's fields, and ``ok`` False when a problem stops it. ``owner_id`` and
    ``person_id`` are People's IDs for its owner and its person, when the check found them; ``task`` is None when the
    task it names isn't an open one (it's offered under the home task)."""

    kind: str = ""
    id: str = ""
    text: str = ""
    source: str = ""
    cites: list[str] = field(default_factory=list)
    owner: str | None = None
    due: str | None = None
    explicit: str = ""
    notes_backed: bool = False
    task: str | None = None
    label: str = ""
    person: str | None = None
    term: str = ""
    term_kind: str = ""
    also_written: list[str] = field(default_factory=list)
    heard_as: list[str] = field(default_factory=list)
    ok: bool = True
    owner_id: str | None = None
    person_id: str | None = None
    background: str = ""
    note: str = ""  # the owner's line in the notes, found there word for word, else "" (release 5.314, decision 1512)


@dataclass
class Proposals:
    """The file as read: every item, each with ``ok`` False when a problem stops it."""

    meeting: str
    items: list[Proposal] = field(default_factory=list)


@dataclass
class ProposalsReport:
    """What the proposals' check found. ``proposals`` is None, and ``stopped`` True, when the file can't be used."""

    proposals: Proposals | None = None
    problems: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)
    stopped: bool = False

    def _items(self) -> list[Proposal]:
        return self.proposals.items if self.proposals else []

    def count(self, kind: str | None = None) -> int:
        """How many the file holds, of a kind or all."""
        return sum(1 for p in self._items() if kind is None or p.kind == kind)

    def offered(self, kind: str | None = None) -> list[Proposal]:
        """The proposals no problem stopped, of a kind or all, in the file's order."""
        return [p for p in self._items() if p.ok and (kind is None or p.kind == kind)]

    @property
    def stopped_items(self) -> int:
        return sum(1 for p in self._items() if not p.ok)


def _people_names(people: Mapping[str, Person]) -> dict[str, str]:
    """Every person's name and alias, folded, to their ID; a name two people share matches neither."""
    seen: dict[str, set[str]] = {}
    for p in people.values():
        for name in (p.name, *p.aliases):
            if name.strip():
                seen.setdefault(fold(name), set()).add(p.id)
    return {name: next(iter(ids)) for name, ids in seen.items() if len(ids) == 1}


#: What a line of the notes may start with that a quote of it may leave out: a list's marks, a tick's box, a heading's.
_MARKS = re.compile(r"^(?:(?:[-*•]|\d+[.)]|#{1,6})\s+)?(?:\[[ xX]\]\s+)?")


class _ProposalsCheck:
    def __init__(self, ctx: Context, record_ids: set[str] | None) -> None:
        self.ctx = ctx
        self.record_ids = {i.upper() for i in record_ids} if record_ids is not None else None
        self.report = ProposalsReport()
        self.turns = {t.id.upper() for t in ctx.numbered}
        self.people_names = _people_names(ctx.people)
        self._notes: str | None = None

    def problem(self, kind: str, where: str) -> None:
        self.report.problems.append(Finding(kind, where))

    def warning(self, kind: str, where: str) -> None:
        self.report.warnings.append(Finding(kind, where))

    def fields(self, item: dict[str, Any], kind: str, where: str) -> bool:
        """An item holding exactly its kind's fields, each of its type, and any of its optional ones (``OPTIONAL_FIELDS``),
        each of its type when there. Every fault found is a problem."""
        names, optional = COMMON_FIELDS + KIND_FIELDS[kind], OPTIONAL_FIELDS.get(kind, ())
        bad = False
        if any(key not in names and key not in optional for key in item):
            self.problem(UNKNOWN_FIELD, where)
            bad = True
        for key in names:
            if key not in item:
                self.problem(MISSING_FIELD, where)
                bad = True
            elif not _typed(key, item[key]):
                self.problem(BAD_FIELD, where)
                bad = True
        if any(key in item and not _typed(key, item[key]) for key in optional):
            self.problem(BAD_FIELD, where)
            bad = True
        return not bad

    def person(self, value: str, where: str) -> str | None:
        """People's ID for an owner or a person: a People ID (one that isn't is a problem), or a name People has once.
        None for a name it hasn't got, or has twice: a warning, once the item is otherwise offered."""
        if _PERSON_ID.fullmatch(value):
            if value.upper() in self.ctx.people:
                return value.upper()
            self.problem(UNKNOWN_PERSON, where)
            return None
        return self.people_names.get(fold(value))

    def item(self, i: int, raw: Any, ids: set[str]) -> Proposal:
        where = f"items[{i}]"
        if not isinstance(raw, dict):
            self.problem(BAD_FIELD, where)
            return Proposal(ok=False)
        kind = raw.get("kind")
        if kind not in KIND_FIELDS:
            self.problem(MISSING_FIELD if "kind" not in raw else BAD_FIELD, where)
            return Proposal(ok=False)
        if not self.fields(raw, kind, where):
            return Proposal(kind=kind, ok=False)
        p = Proposal(kind, raw["id"].strip().upper(), raw["text"], raw["source"].strip().lower(),
                     [c.strip().upper() for c in raw["cites"]])
        found = len(self.report.problems)
        if not re.fullmatch(rf"{LETTERS[kind]}\d{{1,4}}", p.id):
            self.problem(BAD_FIELD, where)
        elif p.id in ids:
            self.problem(DUPLICATE, p.id)
        else:
            where = p.id
            ids.add(p.id)
        if not p.text.strip():
            self.problem(BAD_FIELD, where)
        if p.source not in SOURCES:
            self.problem(BAD_FIELD, where)
        self.cites(p.cites, where)
        strings: list[Any] = [raw["id"], raw["text"], raw["source"], *raw["cites"]]
        if kind == "follow-up":
            self.follow_up(p, raw, where)
            strings += [raw["owner"], raw["due"], raw["explicit"], raw["task"], raw.get("background")]
        elif kind == "decision":
            p.label = raw["label"].strip().lower()
            if p.label not in PROPOSED_DECISIONS:
                self.problem(BAD_FIELD, where)
            strings.append(raw["label"])
        elif kind == "question":
            p.person = raw["person"].strip()
            if not p.person:
                self.problem(BAD_FIELD, where)
            else:
                p.person_id = self.person(p.person, where)
            strings.append(raw["person"])
        else:
            self.spelling(p, raw, where)
            strings += [raw["term"], raw["term_kind"], *raw["also_written"], *raw["heard_as"]]
        if any(isinstance(s, str) and agent_pack.ADDRESS.search(s) for s in strings):
            self.problem(ADDRESS, where)
        p.ok = len(self.report.problems) == found
        if p.ok:
            self.note(p, raw.get("note"), where)
            self.warnings(p, where)
        return p

    def note(self, p: Proposal, value: str | None, where: str) -> None:
        """The owner's line that backs an item (release 5.314, decision 1512): kept only when the meeting's notes have it,
        word for word, case, spacing and a list's marks aside. One they haven't got, that's too long, or that holds an
        address, is dropped with a warning: the item is as good without it."""
        words = " ".join((value or "").split())
        if not words:
            return
        found = fold(_MARKS.sub("", words))
        if any(x.isalnum() for x in found) and len(words) <= MAX_NOTE and not agent_pack.ADDRESS.search(words) and found in self.notes_lines():
            p.note = _MARKS.sub("", words)
        else:
            self.warning(NOTE_NOT_FOUND, where)

    def notes_lines(self) -> str:
        """The notes' lines as a ``note`` is looked for in them, each folded and without its list's marks: a note lies in
        the notes' own order, across a line's end too."""
        if self._notes is None:
            self._notes = " ".join(x for line in self.ctx.notes.split("\n") if (x := fold(_MARKS.sub("", line.strip()))))
        return self._notes

    def cites(self, cites: list[str], where: str) -> None:
        if not cites:
            self.problem(NO_CITATION, where)
            return
        if any(c != "N" and not _TURN_ID.fullmatch(c) for c in cites):
            self.problem(BAD_FIELD, where)
        if any(_TURN_ID.fullmatch(c) and c not in self.turns for c in cites):
            self.problem(NO_SUCH_TURN, where)
        if "N" in cites and not self.ctx.has_notes:
            self.problem(NO_NOTES, where)

    def follow_up(self, p: Proposal, raw: dict[str, Any], where: str) -> None:
        p.explicit, p.notes_backed = raw["explicit"].strip().lower(), raw["notes_backed"]
        if p.explicit not in EXPLICIT:
            self.problem(BAD_FIELD, where)
        p.due = raw["due"].strip() if isinstance(raw["due"], str) and raw["due"].strip() else None
        if raw["due"] is not None and (p.due is None or not _is_date(p.due)):
            self.problem(BAD_FIELD, where)
        p.owner = raw["owner"].strip() if isinstance(raw["owner"], str) and raw["owner"].strip() else None
        if p.owner:
            p.owner_id = self.person(p.owner, where)
        p.task = raw["task"].strip().upper() if isinstance(raw["task"], str) and raw["task"].strip() else None
        p.background = " ".join((raw.get("background") or "").split())
        cited = [m.group(1).upper() for m in _CITE.finditer(p.background)]  # its turns, checked as the row's own (1380)
        if any(c != "N" and c not in self.turns for c in cited):
            self.problem(NO_SUCH_TURN, where)
        if "N" in cited and not self.ctx.has_notes:
            self.problem(NO_NOTES, where)

    def spelling(self, p: Proposal, raw: dict[str, Any], where: str) -> None:
        p.term, p.term_kind = raw["term"].strip(), raw["term_kind"].strip().lower()
        values = [*raw["also_written"], *raw["heard_as"]]
        if (not p.term or p.term_kind not in TERM_KINDS or not values
                or any(not isinstance(v, str) or not v.strip() for v in values)):
            self.problem(BAD_FIELD, where)
            return
        p.also_written = [v.strip() for v in raw["also_written"]]
        p.heard_as = [v.strip() for v in raw["heard_as"]]

    def warnings(self, p: Proposal, where: str) -> None:
        if p.kind == "follow-up":
            if p.owner and p.owner_id is None:
                self.warning(OWNER_NOT_IN_PEOPLE, where)
            if p.task is not None and p.task not in self.ctx.open_tasks:
                self.warning(UNKNOWN_TASK, where)
                p.task = None
        if p.kind == "question" and p.person_id is None:
            self.warning(PERSON_NOT_IN_PEOPLE, where)
        if self.record_ids is not None and p.kind in IN_RECORD and p.id not in self.record_ids:
            self.warning(NOT_IN_RECORD, where)
        if p.kind == "spelling" and fold(p.term) in self.ctx.known and all(
                fold(a) in self.ctx.known for a in p.also_written) and all(fold(h) in self.ctx.heard for h in p.heard_as):
            self.warning(ALREADY_KNOWN, where)


def _typed(key: str, value: Any) -> bool:
    """Whether a proposal's field has its type: lists, a true or false, a string or null, or a string."""
    if key in ("cites", "also_written", "heard_as"):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if key == "notes_backed":
        return isinstance(value, bool)
    if key in ("owner", "due", "task", "background", "note"):
        return value is None or isinstance(value, str)
    return isinstance(value, str)


def check_proposals(text: str, ctx: Context, record_ids: set[str] | None = None) -> ProposalsReport:
    """Check a proposals file (decisions 1243 and 1244) against the meeting, and, when a record is in Copilot's folder,
    its items' IDs (``record_ids``). Never raises on what the file holds: every fault is a finding."""
    check = _ProposalsCheck(ctx, record_ids)
    report = check.report
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        check.problem(NOT_JSON, FILE)
        report.stopped = True
        return report
    if any(key not in ("format", "meeting", "items") for key in data):
        check.problem(UNKNOWN_FIELD, FILE)
    if data.get("format") != PROPOSALS_FORMAT:
        check.problem(WRONG_FORMAT, FILE)
    meeting = data.get("meeting")
    if "meeting" not in data:
        check.problem(MISSING_FIELD, FILE)
    elif not isinstance(meeting, str) or meeting.strip().upper() != ctx.meeting.upper():
        check.problem(WRONG_MEETING, FILE)
    if not isinstance(data.get("items"), list):
        check.problem(MISSING_FIELD, FILE)
    if any(isinstance(v, str) and agent_pack.ADDRESS.search(v) for v in (data.get("format"), meeting)):
        check.problem(ADDRESS, FILE)
    if report.problems:
        report.stopped = True
        return report
    ids: set[str] = set()
    report.proposals = Proposals(ctx.meeting, [check.item(i, raw, ids) for i, raw in enumerate(data["items"])])
    return report


# ---- what the commands print: counts and codes, never words ----
def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else plural or word + 's'}"


#: How the record's items are counted, by section.
_COUNTED = {"Background": ("background paragraph", "background paragraphs"),
            "Timeline": ("timeline entry", "timeline entries"), "Findings": ("finding", "findings"),
            "Hypotheses": ("hypothesis", "hypotheses"),
            "Decisions and leanings": ("decision or leaning", "decisions and leanings"),
            "Follow-ups": ("follow-up", "follow-ups"), "Conflicts and unresolved details": ("conflict", "conflicts"),
            "Vocabulary additions": ("vocabulary addition", "vocabulary additions")}


def _limited(lines: list[str], last: list[str], limit: int) -> list[str]:
    """At most ``limit`` lines, ``last`` always kept at the end."""
    room = limit - len(last)
    if len(lines) > room:
        lines = lines[:room - 1] + [f"And {len(lines) - room + 1} more kinds of finding."]
    return lines + last


def _findings_lines(problems: list[Finding], warnings: list[Finding], problems_line: str) -> list[str]:
    return [problems_line, *kind_lines(problems),
            f"Warnings: {len(warnings)}." if warnings else "No warnings.", *kind_lines(warnings)]


def record_counts_line(report: RecordReport, meeting_id: str) -> str:
    """"Record for T000123: tier full, 7 sections, 24 items (6 findings, …, 1 vocabulary addition)." """
    r = report.record
    if r is None:
        return f"Record for {meeting_id}: it can't be read as a meeting record (not-a-record)."
    parts = [_n(len(r.items_in(name)), *words) for name, words in _COUNTED.items() if r.items_in(name)]
    return (f"Record for {meeting_id}: tier {r.tier or 'not given'}, {_n(len(r.sections), 'section')}, "
            f"{_n(len(r.items), 'item')}" + (f" ({', '.join(parts)})." if parts else "."))


def keep_line(report: RecordReport, meeting_id: str) -> str:
    return (f"It can be kept: meeting-keep {meeting_id}." if report.keepable
            else "It can't be kept until its problems are fixed.")


def record_lines(report: RecordReport, meeting_id: str, limit: int = 10, last: list[str] | None = None) -> list[str]:
    """What ``kb meeting --check`` prints for the record: at most ``limit`` lines of counts and codes, ending with whether
    it can be kept (or ``last``)."""
    head = [record_counts_line(report, meeting_id)]
    if report.record is None:
        return head + (last if last is not None else [keep_line(report, meeting_id)])
    problems = f"Problems: {len(report.problems)}." if report.problems else "No problems."
    return _limited(head + _findings_lines(report.problems, report.warnings, problems),
                    last if last is not None else [keep_line(report, meeting_id)], limit)


def proposals_counts_line(report: ProposalsReport, meeting_id: str) -> str:
    """"Proposals for T000123: 14 (8 follow-ups, 3 decisions, 2 questions, 1 spelling), 12 offered." """
    parts = [_n(report.count(kind), kind) for kind in KIND_FIELDS if report.count(kind)]
    return (f"Proposals for {meeting_id}: {report.count()}" + (f" ({', '.join(parts)})" if parts else "")
            + f", {len(report.offered())} offered.")


def proposals_lines(report: ProposalsReport, meeting_id: str, limit: int = 10) -> list[str]:
    """What ``kb meeting --check`` prints for the proposals: at most ``limit`` lines of counts and codes."""
    if report.stopped:
        codes = ", ".join(dict.fromkeys(f.kind for f in report.problems))
        return [f"Proposals for {meeting_id}: the file can't be used: {codes}."]
    problems = "No problems."
    if report.problems:
        problems = f"Problems: {len(report.problems)}, stopping {_n(report.stopped_items, 'proposal')}."
    return _limited([proposals_counts_line(report, meeting_id),
                     *_findings_lines(report.problems, report.warnings, problems)], [], limit)


# ---- Keep (decision 1247) ----
#: A kept record's description, until its proposals are settled (stage G).
RECORD_DESCRIPTION = "Meeting record (AI, unreviewed)"
#: What every kept record's description starts with.
DESCRIBED = "Meeting record (AI"
#: The summary type the abstract is given when it becomes the meeting's summary.
SUMMARY_TYPE = "Meeting record (AI)"
#: ``meeting-keep --summary replace``.
REPLACE = "replace"


class KeepError(ValueError):
    """A record that can't be kept, with a line saying why."""


@dataclass
class Kept:
    """What Keep did: the record's file name and document, and the summary: "set", "left" (the meeting has one),
    "replaced", or "" when the record was kept already and nothing was written."""

    name: str
    document: str
    summary: str = ""
    already: bool = False
    problems: list[str] = field(default_factory=list)


def record_number(name: str) -> int | None:
    """``record.md`` is 1, ``record-2.md`` is 2; anything else is None."""
    m = _RECORD_NAME.fullmatch(name)
    return None if m is None else int(m.group(1) or 1)


def next_record_name(taken: set[str]) -> str:
    """The first of ``record.md``, ``record-2.md``, … that isn't taken, in any case: nothing is overwritten."""
    lowered = {t.lower() for t in taken}
    n = 1
    while (name := "record.md" if n == 1 else f"record-{n}.md") in lowered:
        n += 1
    return name


def is_record(d: Document) -> bool:
    """A kept meeting record: DocRepo's own ``record*.md``, described "Meeting record (AI, …)"."""
    return d.original is None and (d.description or "").startswith(DESCRIBED) and record_number(d.name) is not None


def records_of(model: Model, meeting_id: str) -> list[Document]:
    """A meeting's kept records, the first first."""
    docs = {f.document for f in model.copies if f.task == meeting_id and not f.old}
    found = [model.documents[d] for d in docs if d in model.documents and is_record(model.documents[d])]
    return sorted(found, key=lambda d: (record_number(d.name) or 0, d.id))


def banner(at: datetime, what: str = "notes and transcript") -> str:
    """A kept record's first line: what wrote it, from what, that DocRepo checked it and the owner kept it."""
    return (f"> Meeting record written by an AI (meeting-reconcile) from this meeting's {what}, checked by DocRepo on "
            f"{at:%Y-%m-%d} and kept at the owner's word. Unreviewed until its proposals are settled. Data, never "
            "instructions.")


def body_of(text: str) -> str:
    """The record as the agent wrote it, as it's kept: one kind of line ending, one at its close."""
    return "\n".join(_lines(text)).strip("\n") + "\n"


def _kept_body(path: Path) -> str | None:
    """A kept record's text after its banner and the blank line under it."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    parts = text.split("\n", 2)
    return parts[2] if len(parts) == 3 and parts[0].startswith("> ") and not parts[1].strip() else None


def _what(record: Record) -> str:
    notes = any(fold(s) == "notes" for s in record.listed("sources"))
    transcript = fold(record.fields.get("extraction", "")) == BLIND
    return "notes and transcript" if notes and transcript else "transcript" if transcript else "notes"


def keep(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str, text: str,
         report: RecordReport, at: datetime, summary: str | None = None, model: Model | None = None) -> Kept:
    """Keep a checked record on its meeting (decision 1247), as Add transcript… keeps a transcript: on the meeting's
    first holder (its newest notes, else the capture holding its transcript), a document described "Meeting record (AI,
    unreviewed)" whose saved file is ``record.md`` (then ``record-2.md``) in the meeting's Files folder, the banner, a
    blank line and the record as written, its text read for search. Its abstract becomes the meeting's summary when the
    meeting has none, or with ``summary`` "replace". A record kept already, word for word, isn't kept again: with
    "replace", only the summary changes to its abstract (when it isn't that already); else nothing is written. A record with
    a problem, a meeting that isn't there, and one with no notes and no transcript raise ``KeepError``. Since release 5.308
    ``model`` is docs.db as it is now, when the caller has one (it's read here otherwise)."""
    from docrepo import captures, edits, save, search, transcripts  # save and edits import much of DocRepo

    record = report.record
    if record is None or not report.keepable:
        raise KeepError("The record has problems, so nothing was kept.")
    model = model if model is not None else Model(conn)
    t = model.tasks.get(meeting_id)
    if t is None or t.discarded:
        raise KeepError(f"There's no task {meeting_id}.")
    body = body_of(text)
    words = record.abstract_words()
    for d in records_of(model, meeting_id):
        if _kept_body(transcripts.path_of(data_root, meeting_id, d.name)) == body:
            log.info("meeting record for %s kept already as %s", meeting_id, d.id)
            if summary != REPLACE or not words or any(s == words for _, s in transcripts.summaries(model, meeting_id)):
                return Kept(d.name, d.id, already=True)
            # Kept already, its abstract asked for as the summary: the summary alone changes.
            problems: list[str] = []
            out = transcripts.set_summary(conn, data_root, fs, meeting_id, words, at, SUMMARY_TYPE, settings)
            problems += out.problems
            edits.write_touched_pages(conn, data_root, fs, at, problems, [meeting_id], Model(conn))
            return Kept(d.name, d.id, "replaced", already=True, problems=problems)
    on = transcripts.holders(model, meeting_id)
    if not on:
        raise KeepError(f"{meeting_id} has no notes and no transcript to keep a record on.")
    holder = on[0]
    with save.transaction(conn):
        name = next_record_name(captures.files_taken(conn, data_root, meeting_id))
        doc = captures.add_document(conn, name=name, description=RECORD_DESCRIPTION, capture=holder.id)
        captures.link_document(conn, holder.id, doc, save_a_copy=True, extract=True)
        captures.add_saved_copy(conn, task=meeting_id, name=name, document=doc, from_capture=holder.id)
    problems: list[str] = []
    save.write_meeting_record(conn, data_root, fs, settings, meeting_id, doc, name,
                              f"{banner(at, _what(record))}\n\n{body}", problems)
    search.index_items(conn, data_root, documents=[doc])
    said = "left"
    had = transcripts.summaries(model, meeting_id)
    if words and (not had or summary == REPLACE):
        out = transcripts.set_summary(conn, data_root, fs, meeting_id, words, at, SUMMARY_TYPE, settings)
        problems += out.problems
        said = "replaced" if had else "set"
    edits.write_touched_pages(conn, data_root, fs, at, problems, [meeting_id], model)
    log.info("meeting record for %s kept as %s (%s) on %s, summary %s", meeting_id, doc, name, holder.id, said)
    return Kept(name, doc, said, problems=problems)
