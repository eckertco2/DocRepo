"""Filing what's accepted (release 5.284, stage G of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decisions 1251 to 1257). The owner's choices on a meeting's proposals
(``<meeting ID>-proposals.json``, checked by ``meeting_record.check_proposals``) are kept in ``app_state`` under the
file's digest as they're made; Settle makes every accepted row at once through DocRepo's own changes, keeps the settled
file in ``Imports`` and marks the meeting's kept record reviewed; its Undo takes back the tasks, decisions and agenda
items it made, and the spellings stay.

Nothing here runs from a command: the meeting workspace is the only way to it (decision 1251; H's Settle proposals
window until release 5.314), so nothing is made from an LLM's file without the owner's settle. The proposals' words reach
only what an accepted row makes (a follow-up task and its item capture, a decision's capture, an agenda item's note, a
person's or a tag's aliases, a vocabulary row), with any ``@``, ``#`` or ``**`` in them made inert; they're never acted on as instructions. No Qt.

Since release 5.289 (stage H's part 1, the design workspace's ``docs/mods/meeting-settle-plan.md``; decisions 1380 to
1400, AM1 to AM21) a follow-up may carry its **background** (why it was asked, decision 1380) and the owner's edit of it
(1382); several follow-ups may be made **one task** (a ``Merge``, kept in ``app_state`` beside the choices: 1383 to 1392),
its notes their words as a checklist (1393, 1395); every follow-up task's notes open with the **From the meeting**
block, written once at Settle and never again (``from_meeting``, 1394); and the settled file
(``docrepo-meeting-settled-2``, the first format still read) records each merge (1392).

Since release 5.299 (the design workspace's ``docs/mods/meeting-emails-plan.md``, section 7, PO7, decision 1480) the owner
may **add a follow-up** of their own in the workspace: a row they type (its words, owner, due and Under), kept in
``app_state`` beside the choices (``load_added``, ``save_added``), accepted like the others, made by Settle as any accepted
follow-up is, its From the meeting block with no turns cited, and kept in the settled file as the owner's (``"added":
"owner"``, no citations), so it reaches Pack out (``docrepo.meeting_email``).

Since release 5.313 (the design workspace's ``docs/mods/meeting-workspace-build-plan.md``, decisions 1507 and 1508) the Undo is
**kept on disk**: ``settle`` writes its ``Settled`` as JSON in ``app_state``, in the transaction that marks the settle,
again with the decisions' own, and once more when its files are written, so ``load_settled`` gives it back after DocRepo
has closed, or stopped partway. It's refused, nothing taken back, once a task it made has had work since
(``undo_blocked``): each is compared with what Settle left on it, never with what it made.

Since release 5.314 (the same plan's section 6, decisions 1510, 1519 and 1520) the **meeting workspace** is the way here, not
the Settle proposals window. A row starts approved when the owner's notes have it and left out when only the transcript has
(``_starts``). ``settle`` takes ``parents``, tasks to make that others go under (``Parent``), made top down in the same
transaction before any row; a choice's Under may name one, or ``TOP``, no parent at all; a merge may take in the owner's own
follow-ups; and a choice's ``notes``, when the owner edited them, stand in the From the meeting block in place of its Why and
its checklist. The settled file is ``docrepo-meeting-settled-3``, with its ``parents``; all three formats are read. The Undo
discards the tasks, then the parents from the bottom up, and gives the workspace's blocks back (``WORKSPACE_KEY``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import re

from docrepo import agenda, captures, edits, markup, notes_page, people, save, search, tagged, tasks, transcripts, tree_files
from docrepo import vocabulary
from docrepo.config import Settings
from docrepo.dates import stamp
from docrepo.db import get_state, next_id, set_state, transaction
from docrepo.meeting_check import fold
from docrepo.meeting_pack import TRANSCRIPT_ONLY
from docrepo.meeting_record import _CITE, RECORD_DESCRIPTION, Proposal, ProposalsReport, _is_date, _people_names, records_of
from docrepo.model import Model, Person, Task, load_tasks
from docrepo.safe_fs import SafeFS
from docrepo.sort_apply import _inert, _listed, _n, day_words

log = logging.getLogger(__name__)

#: The settled file's format (decision 1257); since release 5.289 the second, which records the merges (decision 1392).
#: Since release 5.314 the third, which records the parents made. All are read, so a meeting settled before stays settled.
FORMAT_1, FORMAT_2, FORMAT = "docrepo-meeting-settled-1", "docrepo-meeting-settled-2", "docrepo-meeting-settled-3"
FORMATS = (FORMAT_1, FORMAT_2, FORMAT)
#: ``app_state``'s keys: the owner's choices on a proposals file, and a settle of it undone, each by the file's digest.
CHOICES_KEY = "meeting-proposals:"
UNDONE_KEY = "meeting-proposals-undone:"
#: ``app_state``'s mark of a settle, written in docs.db's change with what it made, so a settle whose file couldn't be kept
#: in ``Imports`` still isn't offered again.
SETTLED_KEY = "meeting-proposals-settled:"
#: Where the merges on a proposals file are kept as they're made, under its digest (release 5.289, call H7).
MERGES_KEY = "meeting-proposals-merges:"
#: Where the owner's own follow-ups are kept as they're typed, under the file's digest (release 5.299, PO7).
ADDED_KEY = "meeting-proposals-added:"
#: What a settle made, kept for its Undo (release 5.313, decision 1507), under the file's digest: ``Settled`` as JSON, its
#: format first. Only this format is read: another, or one that can't be read, means no Undo is offered.
UNDO_KEY = "meeting-settle-undo:"
UNDO_FORMAT = "docrepo-settle-undo-1"
#: What the meeting workspace keeps on a proposals file (release 5.314, ``docrepo.meeting_groups``), under its digest: taken
#: out by the settle, which keeps it for its Undo to put back.
WORKSPACE_KEY = "meeting-workspace:"
#: A choice's Under for a task with no parent (release 5.314): "" is the meeting's home task.
TOP = "top"
#: An owner's row's source, and how the settled file marks it (PO7): ``"added": "owner"``.
OWNER = "owner"
#: What the settled file's name says after the meeting's ID: ``Imports\<date time> T000123 proposals settled.json``.
SETTLED = "proposals settled"
#: Where an agenda item Settle puts on comes from, as its history says.
VIA = "Meeting workspace"
#: What Settle's Undo discards with.
UNDONE_REASON = "Settled from a meeting record, undone"
#: A spelling's kinds (decision 1243).
TERM_KINDS = ("person", "tag", "term", "acronym")
#: The settled file's word for each row's choice.
ACCEPTED, REJECTED, NOT_OFFERED = "accepted", "rejected", "not offered"
#: A row taken into a merge, in the settled file (decision 1392).
MERGED = "merged"
#: The sources, the most cautious first: a merged row's is the most cautious of its rows' (call H8).
CAUTION = ("conflict", "transcript only", "notes only", "both")
_MERGE_ID = re.compile(r"M\d{1,4}")
_ADDED_ID = re.compile(r"O\d{1,4}")
_PARENT_ID = re.compile(r"N\d{1,4}")
#: An edited note's line: its indent, its list's mark or tick box, its words.
_NOTE_LINE = re.compile(r"^( *)(- \[[ xX]\] |- |\d+\. )?(.*)$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
#: How many steps a merged task's Asked line names, in words to nine (call H9).
_COUNTS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}


@dataclass
class Choice:
    """The owner's choice on one offered row: accepted (True), rejected (False, with a ``reason``) or not yet (None), and
    their edits, each None when unchanged: the row's words; a follow-up's ``owner`` (a People ID, or "" for no one),
    ``due`` (ISO, or "" for none), ``people`` (People IDs, for its notes), ``more_info`` and ``task`` (where it goes; ""
    for the meeting's home task); a question's ``person``; a spelling's ``term``, ``term_kind``, ``also_written`` and
    ``heard_as``; since release 5.289 a follow-up's ``background`` (decision 1382); since release 5.314 its ``notes``, the
    From the meeting block's own words in place of its Why and its checklist (decision 1520). ``task`` may name a parent to
    make ("N1") or ``TOP``."""

    id: str
    accepted: bool | None = None
    reason: str = ""
    text: str | None = None
    owner: str | None = None
    due: str | None = None
    people: list[str] | None = None
    more_info: str | None = None
    task: str | None = None
    person: str | None = None
    term: str | None = None
    term_kind: str | None = None
    also_written: list[str] | None = None
    heard_as: list[str] | None = None
    background: str | None = None
    notes: str | None = None

    def changes(self) -> dict[str, Any]:
        """The owner's edits, as the settled file keeps them."""
        return {f.name: getattr(self, f.name) for f in fields(self)
                if f.name not in ("id", "accepted", "reason") and getattr(self, f.name) is not None}


#: A choice's fields by kind of value, to read one back from ``app_state``.
_TEXTS = ("reason", "text", "owner", "due", "more_info", "task", "person", "term", "term_kind", "background", "notes")
_LISTS = ("people", "also_written", "heard_as")


@dataclass
class Merge:
    """One task from several follow-ups (release 5.289, decisions 1383 to 1392): ``id`` ("M1", "M2", in the order made),
    ``rows`` (the follow-ups taken in, in the window's order, the first the title row), ``before`` (each row's choice as
    it was, for Split back and the settled file) and ``choice`` (the merged row's own, its ``id`` the merge's: accepted
    when made, whatever its rows' were, 1389; its values set then, the first row's owner, due and Under, 1387). A value
    the choice leaves None is worked out at Settle as 1387 says (``_merged``)."""

    id: str
    rows: list[str]
    before: dict[str, Choice] = field(default_factory=dict)
    choice: Choice = field(default_factory=lambda: Choice(""))

    def __post_init__(self) -> None:
        if not self.choice.id:  # made now: accepted, with nothing edited yet
            self.choice = Choice(self.id, True)


@dataclass
class Parent:
    """A task to make that others go under (release 5.314, decision 1519): ``id`` ("N1", "N2"), its name, and what it goes
    ``under``: a task's ID, another parent's, or "" for the top level."""

    id: str
    name: str
    under: str = ""


@dataclass
class Settled:
    """What a settle made, for its Undo: the tasks and their item captures, the decisions' captures, the agenda items,
    how many spellings were added (they stay), the notes pages a decision changed (before, after), the record marked
    reviewed and its description before and after, and the choices, which go back in ``app_state``. Since release 5.313
    when it was settled (``at``, a stored time), and what it left on each task it made (``left``: its fields, the task it's
    under and its notes page's digest), which the Undo compares with what's there now (``undo_blocked``). Since release 5.314
    the ``parents`` made, each its own ID and its task's, top down, and ``blocks``, what the meeting workspace had kept, as
    it was kept, for the Undo to give back; a record from before has neither."""

    meeting: str
    digest: str
    choices: list[Choice]
    file: str = ""
    follow_ups: list[tuple[str, str]] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    agenda: list[int] = field(default_factory=list)
    spellings: int = 0
    pages: dict[str, tuple[str, str]] = field(default_factory=dict)
    record: str | None = None
    description: str | None = None
    reviewed: str | None = None
    merges: list[Merge] = field(default_factory=list)
    added: list[Choice] = field(default_factory=list)
    at: str = ""
    left: dict[str, dict[str, Any]] = field(default_factory=dict)
    parents: list[tuple[str, str]] = field(default_factory=list)
    blocks: str = ""


@dataclass
class _Row:
    """An accepted row as it will be made: the proposal, the owner's choice, and the values the two give."""

    p: Proposal
    c: Choice
    words: str = ""
    owner: str | None = None
    due: str | None = None
    people: list[str] = field(default_factory=list)
    more: str = ""
    under: str = ""
    person: str = ""
    term: str = ""
    term_kind: str = ""
    also_written: list[str] = field(default_factory=list)
    heard_as: list[str] = field(default_factory=list)
    background: str = ""
    notes: list[str] | None = None  # the owner's own words for the block, a line each (release 5.314)
    said: list[str] = field(default_factory=list)  # every turn it, its lines and its background cite, N last (1394)
    lines: list[str] = field(default_factory=list)  # a merge's rows' words, in order (1393)
    merge: Merge | None = None


# ---- the choices ----
def _starts(p: Proposal) -> bool:
    """Whether a row starts approved (release 5.314, decision 1510; ``None``, not yet, is no longer one of them): a follow-up
    in the owner's notes, one at odds with the transcript too; a decision, question or spelling from both or the notes.
    Any other is left out, as is a question for no one in People, which can't be made until someone is picked."""
    if p.kind == "follow-up":
        return p.notes_backed or "N" in p.cites
    if p.kind == "question" and not p.person_id:
        return False
    return p.source in ("both", "notes only")


def starting(report: ProposalsReport, mode: str) -> dict[str, Choice]:
    """Every offered row's first choice, by its ID; with a transcript only (``meeting_pack.TRANSCRIPT_ONLY``), every row
    left out."""
    return {p.id: Choice(p.id, mode != TRANSCRIPT_ONLY and _starts(p)) for p in report.offered()}


def digest(text: str) -> str:
    """A proposals file's digest: the SHA-256 of its text, a BOM, line endings and the space at its ends aside."""
    body = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _choice_of(d: object) -> Choice | None:
    """A choice as ``app_state`` keeps it; a value of the wrong kind is read as unchanged."""
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not d["id"]:
        return None
    accepted = d.get("accepted")
    c = Choice(d["id"], accepted if accepted in (True, False) else None)
    for name in _TEXTS:
        if isinstance(d.get(name), str):
            setattr(c, name, d[name])
    for name in _LISTS:
        value = d.get(name)
        if isinstance(value, list) and all(isinstance(x, str) for x in value):
            setattr(c, name, list(value))
    return c


def load_choices(conn: sqlite3.Connection, digest_: str) -> dict[str, Choice]:
    """The owner's choices on a proposals file so far, by row ID; none when nothing is kept or it can't be read."""
    raw = get_state(conn, CHOICES_KEY + digest_)
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return {}
    out: dict[str, Choice] = {}
    for d in data if isinstance(data, list) else []:
        c = _choice_of(d)
        if c is not None:
            out[c.id] = c
    return out


def save_choices(conn: sqlite3.Connection, digest_: str, choices: Mapping[str, Choice] | Iterable[Choice]) -> None:
    """Keep the owner's choices on a proposals file, as they're made, so the window can close and come back."""
    rows = list(choices.values()) if isinstance(choices, Mapping) else list(choices)
    set_state(conn, CHOICES_KEY + digest_, json.dumps([asdict(c) for c in rows], ensure_ascii=False))


def _merge_of(d: object) -> Merge | None:
    """A merge as ``app_state`` keeps it; one of the wrong shape, or whose own choice can't be read, is dropped, so its
    rows stand alone (after a separate review: read as none, it would be accepted, and make a task the owner may have
    rejected)."""
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not _MERGE_ID.fullmatch(d["id"]):
        return None
    rows = d.get("rows")
    if not isinstance(rows, list) or len(rows) < 2 or not all(isinstance(x, str) and x for x in rows):
        return None
    own = _choice_of(d.get("choice"))
    if own is None:
        return None
    kept = d.get("before")
    before = [c for x in (kept if isinstance(kept, list) else []) if (c := _choice_of(x)) is not None and c.id in rows]
    return Merge(d["id"], list(rows), {c.id: c for c in before}, replace(own, id=d["id"]))


def load_merges(conn: sqlite3.Connection, digest_: str) -> list[Merge]:
    """The merges made on a proposals file so far, in the order made; none when nothing is kept or it can't be read."""
    raw = get_state(conn, MERGES_KEY + digest_)
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [g for d in (data if isinstance(data, list) else []) if (g := _merge_of(d)) is not None]


def save_merges(conn: sqlite3.Connection, digest_: str, merges: Iterable[Merge]) -> None:
    """Keep the merges on a proposals file as they're made (release 5.289, call H7), beside its choices."""
    set_state(conn, MERGES_KEY + digest_, json.dumps([_merge_json(g) for g in merges], ensure_ascii=False))


def _merge_json(g: Merge) -> dict[str, Any]:
    return {"id": g.id, "rows": g.rows, "before": [asdict(c) for c in g.before.values()], "choice": asdict(g.choice)}


# ---- the owner's own follow-ups (release 5.299, PO7) ----
def added_proposal(c: Choice) -> Proposal:
    """An owner's follow-up as a row stands for it: a follow-up with no words of its own (they're the choice's), source
    ``owner``, citing nothing, its owner, due and Under all the owner's (the choice's)."""
    return Proposal(kind="follow-up", id=c.id, text="", source=OWNER, cites=[], notes_backed=False)


def is_added(row_id: str) -> bool:
    """Whether a row's ID is an owner's follow-up's ("O1", "O2")."""
    return _ADDED_ID.fullmatch(row_id) is not None


def next_added_id(added: Iterable[Choice]) -> str:
    """The next owner's row's ID: "O1", "O2", in the order typed."""
    numbers = [int(c.id[1:]) for c in added if is_added(c.id)]
    return f"O{max(numbers, default=0) + 1}"


def load_added(conn: sqlite3.Connection, digest_: str) -> list[Choice]:
    """The owner's follow-ups on a proposals file so far, in the order typed; none when nothing is kept or it can't be
    read. One whose ID isn't an owner's row's is dropped."""
    raw = get_state(conn, ADDED_KEY + digest_)
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    out = [c for d in (data if isinstance(data, list) else []) if (c := _choice_of(d)) is not None and is_added(c.id)]
    return list({c.id: c for c in out}.values())


def save_added(conn: sqlite3.Connection, digest_: str, added: Iterable[Choice]) -> None:
    """Keep the owner's follow-ups on a proposals file as they're typed (PO7), beside its choices."""
    set_state(conn, ADDED_KEY + digest_, json.dumps([asdict(c) for c in added], ensure_ascii=False))


def _settled_files(data_root: Path) -> list[Path]:
    try:
        return sorted((data_root / tree_files.IMPORTS).glob(f"*{SETTLED}*.json"))
    except OSError:
        return []


_COPY = re.compile(r" \((\d+)\)$")


def settled_records(data_root: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Every settled file in ``Imports`` that can be read, and what it holds, oldest first: by its ``settled`` stamp, then
    the ``(2)`` its name took when another was kept that minute, so a settle undone and made again in the same minute comes
    after the one it replaced (after a separate review of 5.299: by name, ``… settled (2).json`` came first)."""
    out: list[tuple[Path, dict[str, Any]]] = []
    for path in _settled_files(data_root):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError, RecursionError):
            continue
        if isinstance(data, dict) and data.get("format") in FORMATS and isinstance(data.get("digest"), str):
            out.append((path, data))

    def order(found: tuple[Path, dict[str, Any]]) -> tuple[str, int]:
        copy = _COPY.search(found[0].stem)
        return str(found[1].get("settled") or ""), int(copy.group(1)) if copy else 1

    return sorted(out, key=order)


def _settled_digest(path: Path) -> str | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("format") not in FORMATS or not isinstance(data.get("digest"), str):
        return None
    return data["digest"]


def is_settled(conn: sqlite3.Connection, data_root: Path, digest_: str) -> bool:
    """Whether a proposals file is settled, and so not offered again (decision 1257): a settled file in ``Imports``
    holds its digest, or ``app_state`` marks it settled, and its settle wasn't undone."""
    if get_state(conn, UNDONE_KEY + digest_) is not None:
        return False
    return get_state(conn, SETTLED_KEY + digest_) is not None or any(_settled_digest(p) == digest_ for p in _settled_files(data_root))


# ---- settling ----
def _one(text: str | None) -> str:
    return " ".join((text or "").split())


def _spellings(values: Iterable[str]) -> list[str]:
    """A spelling's values, each on one line, blanks and repeats (case aside) left out."""
    out: list[str] = []
    for v in values:
        v = _one(v)
        if v and fold(v) not in {fold(x) for x in out}:
            out.append(v)
    return out


def _open(m: Model, task_id: str | None) -> bool:
    """An open task, as the proposals' check counts one: there, not discarded, not Closed."""
    t = m.tasks.get(task_id or "")
    return t is not None and not t.discarded and t.state != "Closed"


def _row(m: Model, meeting_id: str, p: Proposal, c: Choice, making: Collection[str] = ()) -> tuple[_Row, list[str]]:
    """An accepted row's values, the owner's edits over the proposal's, and what's wrong with them. ``making`` is the
    parents this settle makes, by their IDs: one of them is as good to go under as an open task (release 5.314)."""
    r, wrong = _Row(p, c, words=_one(p.text if c.text is None else c.text)), []
    if p.kind == "follow-up":
        r.owner = p.owner_id if c.owner is None else (c.owner or None)
        r.due = p.due if c.due is None else (c.due or None)
        r.people = list(dict.fromkeys(c.people or []))
        r.more = (c.more_info or "").strip()
        r.background = _one(p.background if c.background is None else c.background)
        r.said = said_in([p.cites, cites_of(r.background)[1]])
        if c.task is None:
            r.under = p.task if _open(m, p.task) else save.follow_up_home(m, meeting_id) or ""
        else:
            r.under = "" if c.task == TOP else c.task or save.follow_up_home(m, meeting_id) or ""
        r.notes = _note_lines(c.notes)
        if not r.words:
            wrong.append(f"{p.id} needs its words.")
        if r.owner and r.owner not in m.people:
            wrong.append(f"{p.id}'s owner {r.owner} isn't in People.")
        if r.due and not _is_date(r.due):  # as the check reads one: date.fromisoformat takes 20261218, create_task doesn't
            wrong.append(f"{p.id}'s Due {r.due} isn't a date.")
        wrong += [f"{p.id} names {x}, who isn't in People." for x in r.people if x not in m.people]
        if c.task != TOP and r.under not in making and not _open(m, r.under):
            wrong.append(f"{p.id} can't go under {r.under or 'no task'}: it isn't an open task.")
    elif p.kind in ("decision", "question"):
        if not r.words:
            wrong.append(f"{p.id} needs its words.")
        if p.kind == "question":
            r.person = (p.person_id if c.person is None else c.person) or ""
            if r.person not in m.people:
                wrong.append(f"{p.id} needs someone in People to ask.")
    elif p.kind == "spelling":
        r.term = _one(p.term if c.term is None else c.term)
        r.term_kind = _one(p.term_kind if c.term_kind is None else c.term_kind)
        r.also_written = _spellings(p.also_written if c.also_written is None else c.also_written)
        r.heard_as = _spellings(p.heard_as if c.heard_as is None else c.heard_as)
        if not r.term:
            wrong.append(f"{p.id} needs its term.")
        if r.term_kind not in TERM_KINDS:
            wrong.append(f"{p.id}'s kind isn't person, tag, term or acronym.")
        if not r.also_written and not r.heard_as:
            wrong.append(f"{p.id} has nothing written or heard to add.")
    return r, wrong


def _note_lines(notes: str | None) -> list[str] | None:
    """Notes the owner edited, a line each, blank ones at the ends left off; None when they weren't edited."""
    if notes is None:
        return None
    lines = [x.rstrip().replace("\t", "  ") for x in notes.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0].strip():
        del lines[0]
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def cites_of(text: str) -> tuple[str, list[str]]:
    """A background's words with its citations taken out, and the turns (and ``N``) it cites, in its order (decision 1394:
    the block's Why line, and its Said in)."""
    cited = list(dict.fromkeys(m.group(1).upper() for m in _CITE.finditer(text or "")))
    words = _one(re.sub(r"\s*\[(?:T\d+|N)\]", "", text or "", flags=re.I))
    return re.sub(r"\s+([,.;:!?])", r"\1", words), cited


def said_in(cites: Iterable[Iterable[str]]) -> list[str]:
    """Every turn the lists cite, once each, in the transcript's order, and ``N`` last when any cites the notes."""
    seen = {c.strip().upper() for group in cites for c in group if c.strip()}
    turns = sorted((c for c in seen if re.fullmatch(r"T\d+", c)), key=lambda c: int(c[1:]))
    return [*turns, *(["N"] if "N" in seen else [])]


def background_words(backgrounds: Iterable[str]) -> str:
    """Backgrounds joined in their order, a sentence said twice kept once (decision 1387), citations and case aside."""
    out: list[str] = []
    seen: set[str] = set()
    for text in backgrounds:
        for sentence in _SENTENCE.split(_one(text)):
            key = fold(cites_of(sentence)[0])
            if sentence and key not in seen:
                seen.add(key)
                out.append(sentence)
    return " ".join(out)


def _cautious(sources: Iterable[str]) -> str:
    """The most cautious of the sources (call H8)."""
    found = set(sources)
    return next((x for x in CAUTION if x in found), "both")


def _count_words(n: int) -> str:
    return _COUNTS.get(n, f"{n:,}")


def _merged(m: Model, meeting_id: str, g: Merge, by_id: Mapping[str, Proposal],
            making: Collection[str] = ()) -> tuple[_Row, list[str]]:
    """A merge's row as it will be made (decisions 1386 to 1389, 1393, 1399): each of its rows as it was before (its
    choice in ``g.before``), the first giving the words, owner, due and Under, then the merge's own edits over them; its
    people every row's, its background theirs joined (``background_words``), its more info theirs; its lines the rows'
    words in order; its cites and Said in every row's. A first row's Under that isn't an open task is wrong with the
    merge, in that row's own words, as it is with the row alone, unless the merge's own Under stands for it (after a
    separate review: it went to the home task unsaid). Its words, owner and Due are checked as the merge's own."""
    made = [_row(m, meeting_id, by_id[x], g.before.get(x) or Choice(x), making) for x in g.rows]
    firsts = [r for r, _ in made]
    head, ps = firsts[0], [by_id[x] for x in g.rows]
    under = f"{g.rows[0]} can't go under "
    inherited = [w for w in made[0][1] if w.startswith(under)] if g.choice.task is None else []
    stand = replace(ps[0], id=g.id, text=head.words, source=_cautious(p.source for p in ps),
                    cites=list(dict.fromkeys(x for p in ps for x in p.cites)), owner_id=head.owner, due=head.due,
                    task=head.under or None, background=background_words(f.background for f in firsts))
    r, wrong = _row(m, meeting_id, stand, g.choice, making)
    if g.choice.task is None:  # the first row's own: a parent to make, or none, isn't an open task ``_row`` would keep
        r.under = head.under
        wrong = [w for w in wrong if not w.startswith(f"{g.id} can't go under ")]
    wrong = inherited + wrong
    if g.choice.people is None:
        r.people = list(dict.fromkeys(x for f in firsts for x in f.people))
        wrong += [f"{g.id} names {x}, who isn't in People." for x in r.people if x not in m.people]
    if g.choice.more_info is None:
        r.more = "\n".join(f.more for f in firsts if f.more)
    r.lines = [f.words for f in firsts]
    r.said = said_in([*(p.cites for p in ps), *(cites_of(f.background)[1] for f in firsts), cites_of(r.background)[1]])
    r.merge = g
    return r, wrong


def from_meeting(title: str, meeting_id: str, capture_id: str, at: datetime, r: _Row) -> list[str]:
    """A follow-up task's From the meeting block (decisions 1394 and 1395), as its notes page keeps it: a lead line, one
    link to the meeting with its item capture as its key ("From the meeting · 2026-12-10 Pump trip debrief · settled Tue
    15 Dec", and "· 3 follow-ups in one" for a merge); Asked, its words; Why, its background without its citations, when
    it has one; Said in, every turn it, its lines and its background cite, then Notes; and a merge's rows' words as a
    checklist. Every word made inert, then escaped as markup, so the page reads it as words. Notes the owner edited (release
    5.314, decision 1520) stand in place of Why and the checklist, their lists, ticks and indents kept."""
    head = f"From the meeting · {title} · settled {day_words(at.date())}" + (f" · {len(r.lines)} follow-ups in one" if r.lines else "")
    asked = r.words.rstrip()
    if r.lines and r.notes is None:
        steps = f"the {_count_words(len(r.lines))} steps below."
        asked = f"{asked} In {steps}" if asked.endswith(("?", "!")) else f"{asked.rstrip('.')}, in {steps}"
    elif asked and not asked.endswith((".", "?", "!")):
        asked += "."
    said = " ".join("Notes" if x == "N" else x for x in r.said)
    why = cites_of(r.background)[0] if r.notes is None else ""
    words = [f"Asked: {asked}", *([f"Why: {why}"] if why else []), *([f"Said in: {said}"] if said else [])]
    return [notes_page.lead_line(_inert(head), meeting_id, capture_id),
            *(notes_page.text_line(markup.escape(_inert(x))) for x in words),
            *([_note_markup(x) for x in r.notes] if r.notes is not None
              else [notes_page.text_line("- [ ] " + markup.escape_inline(_inert(x))) for x in r.lines])]


def _note_markup(line: str) -> str:
    """A line of the owner's edited notes as the page keeps it: its indent and its list's mark as they are, its words inert
    and escaped."""
    indent, mark, words = _NOTE_LINE.match(line).groups()  # type: ignore[union-attr] - it matches any line
    if mark:
        return notes_page.text_line(indent + mark + markup.escape_inline(_inert(words)))
    return notes_page.text_line(indent + markup.escape(_inert(words)))


def _source_line(title: str, meeting_id: str, at: datetime, cites: Iterable[str]) -> str:
    """"From the meeting record of 2026-12-10 Pump trip debrief (T000123), settled Tue 15 Dec: [T040] [N]" (MP14's
    history line)."""
    cited = " ".join(f"[{x}]" for x in cites)
    return f"From the meeting record of {title} ({meeting_id}), settled {day_words(at.date())}" + (f": {cited}" if cited else "")


def _follow_up_text(m: Model, r: _Row, source: str) -> str:
    """A follow-up's item capture text (decision 1253): its words, then a merge's rows' words as ``- `` lines (release
    5.289, decision 1399), "People: …" when it names people, its more info, and its source line, each made inert. The
    background isn't in it: it's the task's From the meeting block's."""
    lines = [_inert(r.words), *(_inert(f"- {x}") for x in r.lines)]  # a merge's rows after its words (decision 1399)
    if r.people:
        lines.append(_inert("People: " + ", ".join(m.people[x].name for x in r.people)))
    if r.more:
        lines += [_inert(x.rstrip()) for x in r.more.split("\n")]
    lines.append(_inert(source))
    return "\n".join(lines)


def _key(name: str) -> str:
    """How the tag list compares a name or alias (``tagged.check_aliases``): a tag-shaped one by its letters and digits,
    any other by its words, case aside."""
    return tagged.key_of(name) if tagged.tag_like(name) else " ".join(name.lower().split())


def _label_of(labels: Iterable[tagged.Label], term: str) -> tagged.Label | None:
    """The glossary label a tag's term is, by its name or an alias."""
    k = _key(term)
    return next((lb for lb in labels if lb.status == "glossary" and k in {_key(n) for n in (lb.label, *lb.aliases)}), None)


@dataclass
class SpellingPlace:
    """Where an accepted spelling's other ways of writing go (decision 1256), worked out once for Settle
    (``_file_spelling``) and for the window's words (``meeting_settle.spelling_goes``): ``person`` or ``label`` when its
    term is one person's name in People or a glossary label, ``new`` the aliases it adds there, ``had`` those it has
    already, and ``left`` those for the vocabulary file (all of them when it's neither, or someone else's name, or one the
    tag list refuses)."""

    person: Person | None = None
    label: tagged.Label | None = None
    new: list[str] = field(default_factory=list)
    had: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)

    @property
    def placed(self) -> bool:
        return self.person is not None or self.label is not None


def spelling_place(persons: Mapping[str, Person], labels: Iterable[tagged.Label], term: str, kind: str,
                   written: Iterable[str]) -> SpellingPlace:
    """See ``SpellingPlace``. A person's is found by a name or alias only they have (``_people_names``); a way of writing
    that's another person's name stays out of the aliases, as it would make that name match neither of them."""
    labels = list(labels)
    if kind == "person":
        pid = _people_names(persons).get(fold(term))
        if pid is not None:
            p = persons[pid]
            own = {fold(n) for n in (p.name, *p.aliases)}
            others = {fold(n) for q in persons.values() if q.id != pid for n in (q.name, *q.aliases)}
            out = SpellingPlace(person=p)
            for a in written:
                if fold(a) in own:
                    out.had.append(a)
                elif fold(a) in others:
                    out.left.append(a)
                else:
                    out.new.append(a)
                    own.add(fold(a))
            return out
    elif kind == "tag":
        lb = _label_of(labels, term)
        if lb is not None:
            own = {_key(n) for n in (lb.label, *lb.aliases)}
            out = SpellingPlace(label=lb)
            for a in written:
                if _key(a) in own:
                    out.had.append(a)
                elif tagged.check_aliases(labels, lb.id, [a]):  # only digits, or another glossary label's
                    out.left.append(a)
                else:
                    out.new.append(a)
                    own.add(_key(a))
            return out
    return SpellingPlace(left=list(written))


def _file_spelling(conn: sqlite3.Connection, persons: dict[str, Person], meeting_id: str, r: _Row,
                   problems: list[str]) -> tuple[dict[str, Any], vocabulary.Entry | None]:
    """A spelling where MP8 puts it (decision 1256, ``spelling_place``): a person's other spellings as their aliases, a
    tag's as its label's (an alias the tag list refuses going to the vocabulary file instead), and every Heard as, a tag
    not on the list, a term and an acronym to the vocabulary file, First seen the meeting. Mis-hearings never become
    aliases."""
    made: dict[str, Any] = {}
    term, written, heard = _inert(r.term), [_inert(x) for x in r.also_written], [_inert(x) for x in r.heard_as]
    # docs.db's part only (aliases); the vocabulary row is handed back, to be written once docs.db's change is in
    place = spelling_place(persons, tagged.read_labels(conn) if r.term_kind == "tag" else (), r.term, r.term_kind, written)
    row_term, left = term, list(place.left)
    if place.person is not None:
        p = place.person
        row_term = p.name
        if place.new:
            people.update_person(conn, p.id, aliases=[*p.aliases, *place.new])
            persons[p.id] = replace(p, aliases=[*p.aliases, *place.new])
            made.update(person=p.id, aliases=place.new)
    elif place.label is not None:
        lb = place.label
        row_term = lb.label
        if place.new:
            try:
                # matched again once, after every spelling (release 5.308, F7): ``settle`` calls ``tagged.rematch``
                tagged.edit_label_unmatched(conn, lb.id, lb.description, [*lb.aliases, *place.new])
                made.update(label=lb.label, aliases=place.new)
            except tagged.TaggedError as e:
                problems.append(f"{r.p.id}: {e}")
                left += place.new
        if left:
            made["refused"] = left
    entry = vocabulary.Entry(row_term, r.term_kind, left, heard, meeting_id) if not place.placed or left or heard else None
    return made, entry


def _write_vocabulary(fs: SafeFS, data_root: Path, row_id: str, entry: vocabulary.Entry, made: dict[str, Any],
                      problems: list[str]) -> None:
    """A spelling's vocabulary row, written after docs.db's change: "added", "merged" or "unchanged" in ``made``."""
    try:
        made["vocabulary"] = vocabulary.add(fs, data_root, entry)
        made["vocabulary_term"] = entry.term
    except vocabulary.VocabularyError as e:
        problems.append(f"{row_id}: {e}")
    except OSError as e:
        problems.append(f"{row_id}: {vocabulary.SHOWN} couldn't be written ({type(e).__name__}), so its spelling isn't in it.")


def _placed(made: dict[str, Any]) -> bool:
    """Whether a spelling landed somewhere: aliases added, or a vocabulary row added or merged (not one already there)."""
    return "aliases" in made or made.get("vocabulary") in ("added", "merged")


def _raw_items(text: str, report: ProposalsReport) -> list[Any]:
    """Every row as the file had it, for the settled file; the rows as read when the file's items can't be matched."""
    items = report.proposals.items if report.proposals else []
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        data = None
    raw = data.get("items") if isinstance(data, dict) else None
    if isinstance(raw, list) and len(raw) == len(items):
        return raw
    return [{k: v for k, v in asdict(p).items() if k not in ("ok", "owner_id", "person_id")} for p in items]


def settle(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str, report: ProposalsReport,
           text: str, choices: Mapping[str, Choice], at: datetime, merges: Sequence[Merge] = (),
           known: Collection[str] | None = None, added: Sequence[Choice] = (), parents: Sequence[Parent] = ()) -> edits.Outcome:
    """Settle a meeting's proposals (decisions 1252 to 1257). Every check first, naming the rows (``edits.EditError``,
    nothing made): a choice on every offered row, an accepted follow-up with its words, People for its owner and people,
    a date for its Due and an open task to go under; an accepted question with someone in People; an accepted spelling
    with its term, its kind and something written or heard; a file not settled already. Then each accepted row in the
    file's order, as one change: a follow-up as meeting notes make one (1253), a decision a ``**decision,`` capture on
    the meeting (1254), a question on its person's agenda with the meeting as its subject (1255), a spelling where MP8
    puts it (1256); rejected rows make nothing. Then the settled file kept in ``Imports``, the meeting's newest
    unreviewed record marked reviewed and the choices taken out of ``app_state`` (1257), and the pages written once.
    Its ``undo`` is a ``Settled``, kept in ``app_state`` too (``UNDO_KEY``, since release 5.313).

    Since release 5.289 (decisions 1383 to 1399) ``merges`` make several follow-ups one task: each of two or more offered
    follow-ups not rejected and in no other merge, the merge's choice standing for its rows' (call H16), the task made
    where its first row is, its notes a checklist of their words; every follow-up task's page is its From the meeting
    block (``from_meeting``, 1394), its item capture's block left off it (call H3); its source line names every turn
    its Said in does; and the settled file records each merge (1392).

    Since release 5.290 (stage H's part 2) ``known``, the turns the meeting's transcript has and ``N`` when it has notes
    (``meeting_steps.ProposalsRun.known_turns``), checks every accepted follow-up's background as it will be written, so
    one the owner edited can't put a turn the meeting hasn't got in a Said in line: refused, naming the row.

    Since release 5.299 (PO7, decision 1480) ``added`` are the owner's own follow-ups (``O1``, ``O2``), each with its
    choice: an accepted one is made after the file's rows, as any accepted follow-up is (checked by ``_row``: its words,
    People for its owner, a date for its Due, an open task to go under), and each is kept in the settled file with
    ``"added": "owner"`` and no citations.

    Since release 5.314 (decisions 1519 and 1520) ``parents`` are tasks to make that the follow-ups go under: those an
    accepted row's Under reaches are made first, top down, in the same transaction, with nothing on them but their names,
    and every row naming one goes under its task; one nothing reaches isn't made. Each is checked before anything is: its
    name, an open task or another of them to go under, and no loop. A merge may take in the owner's own follow-ups too."""
    if report.stopped or report.proposals is None:
        raise edits.EditError("The proposals can't be used, so nothing was made.")
    if report.proposals.meeting.upper() != meeting_id.upper():
        raise edits.EditError(f"The proposals aren't {meeting_id}'s, so nothing was made.")
    before = Model(conn)
    meeting = before.tasks.get(meeting_id)
    if meeting is None or meeting.discarded:
        raise edits.EditError(f"There's no task {meeting_id}.")
    key = digest(text)
    if is_settled(conn, data_root, key):
        raise edits.EditError("These proposals are settled already, so nothing was made.")
    offered = report.offered()
    by_id = {p.id: p for p in offered}
    for c in added:
        by_id.setdefault(c.id, added_proposal(c))
    taken: dict[str, str] = {}  # each row taken into a merge, and its merge's ID
    bad: list[str] = []
    for g in merges:
        if not _MERGE_ID.fullmatch(g.id) or any(x.id == g.id for x in merges if x is not g):
            bad.append(f"{g.id or 'A merge'} isn't a merge's own ID.")
        if len(g.rows) < 2:
            bad.append(f"{g.id} takes in fewer than two follow-ups.")
        for x in g.rows:
            p = by_id.get(x)
            if p is None or p.kind != "follow-up":
                bad.append(f"{g.id} takes in {x}, which isn't a follow-up offered.")
            elif x in taken:
                bad.append(f"{x} is in {taken[x]} and {g.id}.")
            elif (g.before.get(x) or Choice(x)).accepted is False:
                bad.append(f"{g.id} takes in {x}, which was rejected.")
            else:
                taken[x] = g.id
    for c in added:
        if not is_added(c.id) or sum(1 for x in added if x.id == c.id) > 1:
            bad.append(f"{c.id or 'A follow-up you added'} isn't an added row's own ID.")
    bad += [f"{x.id or 'A parent task'} isn't a parent's own ID." for x in parents
            if not _PARENT_ID.fullmatch(x.id) or sum(1 for y in parents if y.id == x.id) > 1]
    if bad:
        raise edits.EditError(" ".join(bad) + " Nothing was made.")
    undecided = [p.id for p in offered if p.id not in taken and (p.id not in choices or choices[p.id].accepted is None)]
    undecided += [g.id for g in merges if g.choice.accepted is None]
    undecided += [c.id for c in added if c.id not in taken and c.accepted is None]
    if undecided:
        raise edits.EditError(f"{_n(len(undecided), 'row')} {'has' if len(undecided) == 1 else 'have'} no choice yet: "
                              f"{', '.join(undecided)}.")
    rows: list[_Row] = []
    wrong: list[str] = []
    heads = {g.rows[0]: g for g in merges}
    making = {x.id: x for x in parents}
    for p in offered:
        if p.id in taken:  # made once, as its merge, where the merge's first row is
            g = heads.get(p.id)
            if g is not None and g.choice.accepted:
                r, w = _merged(before, meeting_id, g, by_id, making)
                rows.append(r)
                wrong += w
            continue
        if choices[p.id].accepted:
            r, w = _row(before, meeting_id, p, choices[p.id], making)
            rows.append(r)
            wrong += w
    for c in added:  # the owner's own, after the file's rows (PO7)
        g = heads.get(c.id)
        if g is not None and g.choice.accepted:  # one task from several, its first the owner's own (release 5.314)
            r, w = _merged(before, meeting_id, g, by_id, making)
            rows.append(r)
            wrong += w
        elif c.id not in taken and c.accepted:
            r, w = _row(before, meeting_id, added_proposal(c), c, making)
            rows.append(r)
            wrong += w
    if known is not None:  # an edited background's citations (release 5.290): the check read only the agent's
        for r in rows:
            bad = [x for x in cites_of(r.background)[1] if x not in known] if r.p.kind == "follow-up" else []
            if bad:
                wrong.append(f"{r.p.id}'s background cites {_listed(bad)}, which the meeting hasn't got.")
    holders = transcripts.holders(before, meeting_id)
    if not holders and any(r.p.kind == "follow-up" for r in rows):
        wrong.append(f"{meeting_id} has no notes and no transcript to file its follow-ups from.")
    used, w = _parents_in_use(before, making, [r.under for r in rows if r.p.kind == "follow-up"])
    wrong += w
    if wrong:
        raise edits.EditError(" ".join(wrong))

    done = Settled(meeting_id, key, [choices[p.id] for p in offered if p.id in choices], merges=list(merges),
                   added=[replace(c) for c in added], at=stamp(at))
    out = edits.Outcome("")
    made: dict[str, dict[str, Any]] = {}  # what each accepted row made, by its ID
    persons = dict(before.people)
    reviewed = f"Meeting record (AI, reviewed {day_words(at.date())})"
    page_was = notes_page.get(conn, meeting_id)
    follow_text: list[tuple[str, str]] = []
    rows_words: list[tuple[str, vocabulary.Entry]] = []  # the vocabulary rows to write, by the spelling's ID
    # docs.db first, as one change that writes no file, so a failure in it leaves nothing behind (a file can't be rolled
    # back with it); the settle marked in app_state there, so it isn't offered again whatever a file does after
    with transaction(conn):
        blocks = get_state(conn, WORKSPACE_KEY + key)
        done.blocks = blocks or ""
        parent_of: dict[str, str] = {}  # each parent made, by its own ID, top down, before any row (release 5.314)
        under_of: dict[str, str] = {}  # and the task each is under
        for x in used:
            up = parent_of.get(x.under, x.under)
            parent_of[x.id] = tasks.create_task(conn, settings, title=_inert(_one(x.name)), at=at, created_by=VIA,
                                                parents=[up] if up else [])
            under_of[parent_of[x.id]] = up
            done.parents.append((x.id, parent_of[x.id]))
        for r in rows:
            r.under = parent_of.get(r.under, r.under)
            if r.p.kind == "follow-up":
                cid = next_id(conn, "C")
                title = _inert(r.words)
                task_id = tasks.create_task(conn, settings, title=title, at=at, created_by=cid, parents=[r.under] if r.under else [], due=r.due,
                                            assignees=[r.owner] if r.owner else ())
                captures.add_capture(conn, capture_id=cid, saved=stamp(at), source="typed", types=["new_task"], title=title,
                                     task=meeting_id, created_task=task_id, from_notes=holders[0].id, item="task")
                follow_text.append((cid, _follow_up_text(before, r, _source_line(meeting.title, meeting_id, at, r.said))))
                # its page opens with the From the meeting block, written once, here (decision 1394)
                notes_page.put(conn, task_id, "\n".join(from_meeting(meeting.title, meeting_id, cid, at, r)), at)
                done.follow_ups.append((task_id, cid))
                made[r.p.id] = {"task": task_id, "capture": cid, "under": r.under}
            elif r.p.kind == "question":
                item = agenda.add_item(conn, subject=meeting_id, target=r.person, note=_inert(r.words), added=stamp(at),
                                       added_by=VIA)
                done.agenda.append(item)
                made[r.p.id] = {"agenda_item": item, "person": r.person}
            elif r.p.kind == "spelling":
                made[r.p.id], entry = _file_spelling(conn, persons, meeting_id, r, out.problems)
                if entry is not None:
                    rows_words.append((r.p.id, entry))
        if any("label" in made[r.p.id] for r in rows if r.p.kind == "spelling"):
            tagged.rematch(conn)  # once for every tag's new aliases, as each edit_label did after its own (F7)
        kept = records_of(before, meeting_id)
        target = next((d for d in reversed(kept) if d.description == RECORD_DESCRIPTION), None)
        done.record = target.id if target else (kept[-1].id if kept else None)
        if target is not None:
            conn.execute("UPDATE documents SET description = ? WHERE id = ?", (reviewed, target.id))
            done.description, done.reviewed = target.description, reviewed
            search.index_items(conn, data_root, documents=[target.id])
        conn.execute("DELETE FROM app_state WHERE key IN (?, ?, ?, ?, ?)", (CHOICES_KEY + key, UNDONE_KEY + key, MERGES_KEY + key,
                                                                             ADDED_KEY + key, WORKSPACE_KEY + key))
        set_state(conn, SETTLED_KEY + key, stamp(at))
        search.index_pages(conn, [t for t, _ in done.follow_ups])
        done.left = _left(conn, under_of | {t: made_row["under"] for made_row in made.values() if (t := made_row.get("task"))})
        done.spellings = sum(1 for r in rows if r.p.kind == "spelling" and _placed(made[r.p.id]))  # the aliases, so far
        _keep_settled(conn, done)  # with the mark, so a settle that stops from here on can still be undone (1507)
    # then what writes files, each on its own: one that can't be written is a problem said, and what's made stays made
    decided = [(r, save.CaptureDraft(content=f"**decision, {_inert(r.words)}\n- "
                                             f"{_inert(_source_line(meeting.title, meeting_id, at, r.p.cites))}",
                                     task=meeting_id, types={"note"})) for r in rows if r.p.kind == "decision"]

    def decided_now(ids: Iterable[str]) -> None:
        """The decisions made, and the meeting's page with them, kept for the Undo in the transaction that made them."""
        done.decisions += ids
        if page_was != (page := notes_page.get(conn, meeting_id)):
            done.pages[meeting_id] = (page_was, page)
        _keep_settled(conn, done)

    # all at once, as Save would make each in turn (release 5.308, decision 1491, F5): one whole read of docs.db for them all, not six
    at_once = _decisions_at_once(conn, data_root, fs, settings, meeting_id, [d for _, d in decided], at, decided_now) if decided else None
    read_after = at_once[1] if at_once is not None else None
    if at_once is not None:
        for (r, _), (cid, problems) in zip(decided, at_once[0], strict=True):
            out.problems += problems
            made[r.p.id] = {"capture": cid}
    else:  # one Save at a time, each on its own, as before (none to make, too)
        done.decisions, done.pages = [], {}  # nothing of a pass that couldn't be committed
        for r, draft in decided:
            try:
                with transaction(conn):  # the save and its place in what the Undo takes back, together (1507)
                    saved = save.save_capture(conn, data_root, fs, settings, draft, at)
                    cid = next(iter(saved.items), saved.capture_id or "")  # the decision's own capture (a page note keeps none)
                    decided_now([cid])
            except (save.SaveError, OSError) as e:
                out.problems.append(f"{r.p.id}: the decision couldn't be saved ({e}).")
                made[r.p.id] = {}
                continue
            out.problems += saved.problems
            made[r.p.id] = {"capture": cid}
    if follow_text:  # their capture.md files, then the index, once for them all; their pages are their blocks (H3)
        try:
            m = read_after or Model(conn)  # the decisions' read holds them (F5); their capture.md reads no page
            for cid, body in follow_text:
                fs.makedirs(captures.capture_folder(data_root, cid, m.captures[cid].saved))
                captures.write_capture_md(fs, data_root, m, cid, body)
            search.index_items(conn, data_root, captures=[cid for cid, _ in follow_text])
        except OSError as e:
            out.problems.append(f"The follow-ups are made, but their capture files couldn't all be written ({type(e).__name__}).")
    for row_id, entry in rows_words:
        _write_vocabulary(fs, data_root, row_id, entry, made[row_id], out.problems)
    done.spellings = sum(1 for r in rows if r.p.kind == "spelling" and _placed(made[r.p.id]))
    if page_was != (page_now := notes_page.get(conn, meeting_id)):
        done.pages[meeting_id] = (page_was, page_now)
    file_rows = []
    named = {g.id: g for g in merges}
    for p, raw in zip(report.proposals.items, _raw_items(text, report), strict=True):
        row: dict[str, Any] = {"id": p.id, "kind": p.kind, "item": raw}
        c = choices.get(p.id) if p.ok else None
        if p.ok and p.id in taken:  # taken into a merge: its merge, and its choice before (decision 1392)
            was = named[taken[p.id]].before.get(p.id) or Choice(p.id)
            row.update(choice=MERGED, into=taken[p.id], before={
                "choice": ACCEPTED if was.accepted else REJECTED if was.accepted is False else None, "reason": was.reason,
                "changes": was.changes()})
        elif c is None:
            row["choice"] = NOT_OFFERED
        else:
            row.update(choice=ACCEPTED if c.accepted else REJECTED, reason=c.reason, changes=c.changes(),
                       made=made.get(p.id, {}) if c.accepted else {})
        file_rows.append(row)
    for c in added:  # the owner's own (PO7): what they typed, no citations
        typed = {"text": _one(c.text), "owner": c.owner or None, "due": c.due or None, "task": c.task or None}
        row = {"id": c.id, "kind": "follow-up", "added": OWNER, "item": typed}
        if c.id in taken:
            was = named[taken[c.id]].before.get(c.id) or c
            row.update(choice=MERGED, into=taken[c.id], before={"choice": ACCEPTED, "reason": was.reason, "changes": was.changes()})
        else:
            row.update(choice=ACCEPTED if c.accepted else REJECTED, reason=c.reason,
                       changes={"notes": c.notes} if c.notes is not None else {},
                       made=made.get(c.id, {}) if c.accepted else {})
        file_rows.append(row)
    file_merges = [{"id": g.id, "rows": g.rows, "choice": ACCEPTED if g.choice.accepted else REJECTED, "reason": g.choice.reason,
                    "changes": g.choice.changes(), "made": made.get(g.id, {}) if g.choice.accepted else {}} for g in merges]
    settled_file = {"format": FORMAT, "meeting": meeting_id, "digest": key, "settled": stamp(at), "record": done.record,
                    "rows": file_rows, "merges": file_merges,
                    "parents": [{"id": x.id, "name": _one(x.name), "under": x.under, "made": {"task": parent_of[x.id]}} for x in used]}
    try:  # last, holding what each row made
        done.file = tree_files.save_record(fs, data_root, tree_files.IMPORTS, json.dumps(settled_file, ensure_ascii=False, indent=2),
                                           f"{meeting_id} {SETTLED}", at).name
    except OSError as e:
        out.problems.append(f"The settled file couldn't be kept in Imports ({type(e).__name__}); the proposals are settled "
                            "all the same, and aren't offered again.")
    _keep_settled(conn, done)  # whole now: its spellings and its settled file with it (1507)
    touched = [meeting_id, *(t for t, _ in done.follow_ups), *(t for _, t in done.parents), *(x for x in under_of.values() if x),
               *(r.under for r in rows if r.p.kind == "follow-up" and r.under)]
    edits.hand_back(out, edits.write_touched_pages(conn, data_root, fs, at, out.problems, list(dict.fromkeys(touched)), before))
    rejected = (sum(1 for p in offered if p.id not in taken and choices[p.id].accepted is False)
                + sum(1 for g in merges if g.choice.accepted is False) + sum(1 for c in added if c.accepted is False and c.id not in taken))
    said = _listed([_n(len(done.parents), "parent task") if done.parents else "",
                    _n(len(done.follow_ups), "follow-up") if done.follow_ups else "",
                    _n(len(done.decisions), "decision") if done.decisions else "",
                    _n(len(done.agenda), "agenda item") if done.agenda else ""])
    spelt = _n(done.spellings, "spelling") if done.spellings else ""
    out.message = (f"Made {said}, and added {spelt}." if said and spelt else f"Made {said}." if said
                   else f"Added {spelt}." if spelt else "Made nothing.") + (f" Left out {rejected:,}." if rejected else "")
    out.undo = done
    log.info("proposals for %s settled: %d follow-ups, %d decisions, %d agenda items, %d spellings, %d rejected",
             meeting_id, len(done.follow_ups), len(done.decisions), len(done.agenda), done.spellings, rejected)
    return out


def _parents_in_use(m: Model, making: Mapping[str, Parent], under: Iterable[str]) -> tuple[list[Parent], list[str]]:
    """The parents the rows' Unders reach, top down (release 5.314, decision 1519), and what's wrong with them: no name, a
    loop, or something to go under that's neither an open task nor another of them. One nothing reaches is left alone."""
    out: dict[str, Parent] = {}
    wrong: list[str] = []
    for start in under:
        chain: list[Parent] = []
        here = start
        while here in making and here not in out:
            if any(x.id == here for x in chain):
                wrong.append(f"{_one(making[here].name) or here} would be under itself.")
                break
            chain.append(making[here])
            here = making[here].under
        for x in reversed(chain):
            out[x.id] = x
    for x in out.values():
        if not _one(x.name):
            wrong.append(f"{x.id}, a parent task to make, needs a name.")
        if x.under and x.under not in making and not _open(m, x.under):
            wrong.append(f"{_one(x.name) or x.id} can't go under {x.under}: it isn't an open task.")
    return list(out.values()), list(dict.fromkeys(wrong))


def _decisions_at_once(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str,
                       drafts: Sequence[save.CaptureDraft], at: datetime,
                       kept: Callable[[list[str]], None] | None = None) -> tuple[list[tuple[str, list[str]]], Model] | None:
    """Settle's decisions (release 5.308, decision 1491, F5 (b)), each a note on the meeting's page with its ``**decision,`` item, made
    exactly as ``save.save_capture`` makes one, in turn, but in one transaction over one read of docs.db before the
    records and one after, rather than a whole Save each (6 to 9 s on a large data root). Each draft's decision capture
    and its problems, in order; ``capture.md`` written before the commit, as Save writes it, and the meeting's page and
    the search index once. None, with nothing made, when one can't be made so (a draft Save would read otherwise, or any
    failure): the caller then saves them one at a time, each failure its own, as before. The pages are left to the
    caller's one write. With them, the read made after the records, which holds every capture and task as they are now
    (only the pages it changed are newer). ``kept`` is given their captures in the same transaction, for the Undo's record
    (release 5.313)."""
    from docrepo import items, page_lines

    if any(d.formatted or d.files or d.meeting or d.chain or d.types != {"note"} or not d.words() or not d.task for d in drafts):
        return None  # not the page note Save would make of it
    try:
        with transaction(conn):
            first = Model(conn)
            names, labels = save.item_names(first, settings, {}), save._parse_labels(first)
            day, when = at.date().isoformat(), stamp(at)
            made: list[tuple[str, str, items.Reading, set[str], dict[str, str], list[tuple[str, str, bool]]]] = []

            def person(w: Any) -> str:  # as Save's, for a page note (no capture of its own)
                if w.id:
                    return w.id
                note = f"Added on {day} in the capture window. Aliases and hours aren't set yet."
                return people.find_or_add(conn, w.name, note)[0]

            for draft in drafts:
                words = draft.words()
                reading = items.read(draft.lines(), names, at.date(), labels=labels, events=settings.event_words, home=True,
                                     new_task=False, overrides=draft.item_overrides, own=draft.own_task())
                used: set[str] = set()
                item_made: dict[str, str] = {}
                files, _, _ = save._save_items(conn, settings, reading, names, words, False, "Capture window", None, str(draft.task),
                                               when, at, person, home_is_new=False, on_agendas=[], follow_home=None,
                                               used=used, made_tasks=item_made)
                made.append((str(draft.task), words, reading, used, item_made, files))
            model = Model(conn)
            for _, _, _, _, _, files in made:  # capture.md before the commit, as Save writes it
                for cid, block, block_formatted in files:
                    fs.makedirs(captures.capture_folder(data_root, cid, model.captures[cid].saved))
                    captures.write_capture_md(fs, data_root, model, cid, items.store(block, names, block_formatted))
            model, stories = edits.stories_for(conn, data_root, at, model=model, settings=settings)
            changed: list[str] = []
            out: list[tuple[str, list[str]]] = []
            for task_id, words, reading, used, item_made, files in made:  # each note, then its items' blocks (edits.add_note, add_to_pages)
                rewrite = page_lines.said_rewrite(page_lines.Said(reading, names, used, item_made, at.date(), False), task_id, model)
                lines = notes_page.note_markup(items.store(words, names, False), False, own=task_id, rewrite=rewrite)
                tasks_made = [(model.captures[cid].created_task, items.store(text, names, f), f) for cid, text, f in files
                              if cid in model.captures and model.captures[cid].created_task]
                if tasks_made and lines:
                    lines = notes_page.task_lines(lines, [(x[0], notes_page.note_markup(x[1], x[2], "", task_id)) for x in tasks_made],
                                                  model, at.date())
                if lines:
                    page, _ = notes_page.place_note(notes_page.get(conn, task_id), lines, at.date())
                    notes_page.put(conn, task_id, page, at, by_owner=True)
                    changed.append(task_id)
                for cid, _, _ in files:
                    changed += notes_page.add_capture(conn, model, stories, cid, at, None, None)
                out.append((files[0][0] if files else "", []))
            changed = list(dict.fromkeys(changed))  # indexed from the read above, with these pages as they are now
            search.index_pages(conn, changed, edits.model_after(model, conn, pages={x: notes_page.get(conn, x) for x in changed}, at=at))
            search.index_items(conn, data_root, captures=[cid for *_, files in made for cid, _, _ in files])
            if kept is not None:
                kept([cid for cid, _ in out])
            return out, model
    except (save.SaveError, sqlite3.Error, OSError, KeyError) as e:
        log.warning("settle's decisions not made at once (%s); made one at a time", type(e).__name__)
        return None


def _retire_ask(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settled: Settled, at: datetime,
                problems: list[str]) -> None:
    """Since release 5.299 (JE2): Pack out's ask made for this settle, its three files in the pack, retired with it,
    each as one line saying why; an ask for another settle is left alone. One that can't be written is a problem said,
    and the next Prepare retires it (``meeting_pack.build``)."""
    from docrepo import meeting_email  # it reads this module's files, so it's imported here, not at the top

    ask = meeting_email.load_ask(conn, settled.meeting)
    if ask is None or not settled.file or ask.settled != settled.file:
        return
    try:
        meeting_email.retire_ask(fs, meeting_email.pack_folder(data_root, settled.meeting), at)
    except OSError as e:
        problems.append(f"Pack out's files in the pack couldn't be retired ({type(e).__name__}): the next Prepare does it.")


def _discard_made(conn: sqlite3.Connection, data_root: Path, settings: Settings, settled: Settled, at: datetime,
                  problems: list[str]) -> tuple[int, int, int]:
    """Undo's discards (release 5.308, decision 1491, F6): the decisions' captures, then each follow-up task, the newest first, and its
    item capture once the task is gone, then the parents made for them from the bottom up (release 5.314), each as ``edits.discard_capture`` and ``edits.discard_task`` discard one (their
    checks, their words for what can't be, their records), in one transaction over one read of docs.db and its Stories,
    rather than a whole read each (two for every follow-up). How many decisions, follow-ups and parents were taken back; what
    couldn't be is a problem said. The pages are left to the caller's one write."""
    reason = " ".join(UNDONE_REASON.split()) or edits.DISCARD_REASON
    model, stories = edits.stories_for(conn, data_root, at)
    removed_from: list[str] = []

    def capture(cid: str) -> bool:
        c = model.captures.get(cid)
        if c is None:
            problems.append(f"There's no capture {cid}.")
            return False
        if c.discarded or conn.execute("SELECT discarded FROM captures WHERE id = ?", (cid,)).fetchone()[0]:
            problems.append(f"{cid} is already discarded.")
            return False
        pages = notes_page.remove_capture(conn, model, stories, cid, at)
        conn.execute("UPDATE captures SET discarded = ?, discard_reason = ? WHERE id = ?", (stamp(at), reason, cid))
        removed_from.extend(x for x, what in pages.items() if what == "removed")
        log.info("capture %s discarded", cid)
        return True

    decisions = follow_ups = parents = 0
    with transaction(conn):
        for cid in settled.decisions:
            decisions += capture(cid)
        gone: list[tuple[str, str | None]] = [*reversed(settled.follow_ups), *((t, None) for _, t in reversed(settled.parents))]
        for task_id, cid in gone:
            t = model.tasks.get(task_id)
            try:
                if t is None:
                    raise edits.EditError(f"There's no task {task_id}.")
                if any(not tasks.get_task(conn, k).discarded for k in model.children_of(task_id)):
                    raise edits.EditError(f"{t.title} has subtasks. Move them somewhere else, or discard them first.")
                if model.open_items_for(task_id):
                    raise edits.EditError(f"{t.title}'s agenda has open items. Mark them Discussed or Remove them first.")
                now = tasks.get_task(conn, task_id)
                if now.discarded:  # set_discarded's refusal, before anything of it is changed (discard_task's own transaction)
                    raise tasks.TaskError(f"{now.title} is already discarded.")
                for a in model.agendas_on(task_id):
                    agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=edits.BROWSE)
                tasks.set_discarded(conn, settings, task_id, reason, at=at, via=edits.BROWSE)
                follow_ups += cid is not None
                parents += cid is None
                log.info("task %s discarded", task_id)
            except (edits.EditError, tasks.TaskError) as e:  # discarded since
                problems.append(str(e))
            if cid is not None and tasks.get_task(conn, task_id).discarded:  # its item capture only once the task is gone, so a live task keeps its block
                capture(cid)
    if removed_from:
        changed = list(dict.fromkeys(removed_from))
        search.index_pages(conn, changed, edits.model_after(model, conn, pages={x: notes_page.get(conn, x) for x in changed}, at=at))
    return decisions, follow_ups, parents


# ---- what a settle made, kept for its Undo (release 5.313, decisions 1507 and 1508) ----
#: A task's fields the Undo compares, by what the owner calls them. Its place among its priority's tasks isn't one: DocRepo
#: numbers those again itself.
_FIELDS: dict[str, tuple[str, ...]] = {
    "its title changed": ("title",),
    "its state changed": ("state",),
    "its owner changed": ("leads", "assignees"),
    "its dates changed": ("start", "due", "deadline", "deadline_desc", "reminder", "reminder_repeat", "reminder_until",
                          "duration", "recurrence", "repeat_until"),
    "its priority changed": ("priority", "urgent"),
    "its other fields changed": ("description", "current_status", "labels", "references", "lead_hours", "assignee_hours",
                                 "lead_per_day", "assignee_per_day", "lead_per_week", "assignee_per_week", "meeting",
                                 "plant_event", "collection", "project"),
}


#: How many of the tasks that stop an Undo its refusal names, before "And 4 more tasks."
SAID_BLOCKED = 5


def _page_digest(body: str) -> str:
    """A notes page's words as a digest: the space at its lines' ends, and its blank lines, aside."""
    lines = [line.rstrip() for line in body.replace("\r\n", "\n").split("\n")]
    return hashlib.sha256("\n".join(x for x in lines if x).encode("utf-8")).hexdigest()


def _fields_of(t: Task) -> dict[str, Any]:
    return {name: getattr(t, name) for names in _FIELDS.values() for name in names}


def _left(conn: sqlite3.Connection, under: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """What Settle left on each task it made, by its ID and the task it's under, read back from docs.db in the settle's
    transaction, so nothing of Settle's own counts as the owner's."""
    made = load_tasks(conn, list(under)) if under else {}
    return {t: {"fields": _fields_of(made[t]), "under": [up] if up else [], "page": _page_digest(notes_page.get(conn, t))}
            for t, up in under.items()}


def _keep_settled(conn: sqlite3.Connection, settled: Settled) -> None:
    """Keep what a settle made, for its Undo, in the transaction open now or one of its own. A key a later release adds (as
    5.314 did ``parents`` and ``blocks``) is one more here, and one more read in ``_settled_of`` with what stands when it's
    missing."""
    data: dict[str, Any] = {"format": UNDO_FORMAT}
    data |= {f.name: getattr(settled, f.name) for f in fields(settled)}
    data["choices"] = [asdict(c) for c in settled.choices]
    data["added"] = [asdict(c) for c in settled.added]
    data["merges"] = [_merge_json(g) for g in settled.merges]
    set_state(conn, UNDO_KEY + settled.digest, json.dumps(data, ensure_ascii=False))


def _settled_of(data: Any, digest_: str) -> Settled:
    """``Settled`` from its JSON; ``ValueError`` when any of it isn't what ``_keep_settled`` writes: half of what a settle
    made read as all of it would leave the rest behind."""
    def need(ok: bool) -> None:
        if not ok:
            raise ValueError("not a settle's record")

    def texts(value: Any) -> list[str]:
        need(isinstance(value, list) and all(isinstance(x, str) for x in value))
        return list(value)

    def rows(value: Any) -> list[Any]:
        need(isinstance(value, list))
        return value

    need(isinstance(data, dict) and data.get("format") == UNDO_FORMAT and data.get("digest") == digest_)
    for name in ("meeting", "file", "at"):
        need(isinstance(data.get(name), str))
    need(bool(data["meeting"]))
    for name in ("record", "description", "reviewed"):
        need(data.get(name) is None or isinstance(data[name], str))
    follow_ups = [texts(x) for x in rows(data.get("follow_ups"))]
    need(all(len(x) == 2 for x in follow_ups))
    agenda_items = rows(data.get("agenda"))
    need(all(isinstance(x, int) and not isinstance(x, bool) for x in agenda_items))
    need(isinstance(data.get("spellings"), int))
    pages, left = data.get("pages"), data.get("left")
    need(isinstance(pages, dict) and isinstance(left, dict))
    pages = {t: texts(x) for t, x in pages.items()}
    need(all(len(x) == 2 for x in pages.values()))
    need(all(isinstance(x, dict) and isinstance(x.get("fields"), dict) and isinstance(x.get("page"), str)
             and texts(x.get("under")) is not None for x in left.values()) and {t for t, _ in follow_ups} <= set(left))
    parents = [texts(x) for x in rows(data.get("parents", []))]  # neither they nor the blocks before release 5.314
    need(all(len(x) == 2 for x in parents) and {t for _, t in parents} <= set(left))
    blocks = data["blocks"] if isinstance(data.get("blocks"), str) else ""  # only what the workspace gets back
    choices, added = ([_choice_of(x) for x in rows(data.get(name))] for name in ("choices", "added"))
    merges = [_merge_of(x) for x in rows(data.get("merges"))]
    need(None not in choices and None not in added and None not in merges)
    return Settled(data["meeting"], digest_, [c for c in choices if c], data["file"], [(t, c) for t, c in follow_ups],
                   texts(data.get("decisions")), list(agenda_items), data["spellings"], {t: (a, b) for t, (a, b) in pages.items()},
                   data["record"], data["description"], data["reviewed"], [g for g in merges if g], [c for c in added if c],
                   data["at"], left, [(n, t) for n, t in parents], blocks)


def load_settled(conn: sqlite3.Connection, digest_: str, data_root: Path | None = None) -> Settled | None:
    """What the live settle of a proposals file made, for its Undo (decision 1507), whenever DocRepo was closed since. None
    when it isn't settled, was undone, was settled before release 5.313, or its record can't be read: then no Undo is
    offered. With ``data_root``, a settle that stopped before it noted its settled file has it found in ``Imports``."""
    raw = get_state(conn, UNDO_KEY + digest_)
    settled_at = get_state(conn, SETTLED_KEY + digest_)
    if raw is None or settled_at is None or get_state(conn, UNDONE_KEY + digest_) is not None:
        return None
    try:
        out = _settled_of(json.loads(raw), digest_)
    except (ValueError, TypeError, KeyError, RecursionError):
        log.warning("a settle's kept Undo can't be read, so none is offered")
        return None
    if out.at != settled_at:
        return None  # another settle's
    if not out.file and data_root is not None:
        out.file = next((path.name for path, data in reversed(settled_records(data_root))
                         if data["digest"] == digest_ and data.get("settled") == out.at), "")
    return out


def kept_settles(conn: sqlite3.Connection, data_root: Path, meeting_id: str) -> list[Settled]:
    """The meeting's live settles whose Undo is kept, the oldest first: more than one when a run was gone through again
    without undoing the one before."""
    keys = [r["key"] for r in conn.execute("SELECT key FROM app_state WHERE key LIKE ?", (UNDO_KEY + "%",))]
    found = [s for k in keys if (s := load_settled(conn, k.removeprefix(UNDO_KEY), data_root)) is not None]
    return sorted((s for s in found if s.meeting.upper() == meeting_id.upper()), key=lambda s: s.at)


def live_tasks(conn: sqlite3.Connection, data_root: Path, model: Model, meeting_id: str,
               kept: Sequence[Settled] | None = None) -> list[str]:
    """The tasks made from the meeting's proposals that are still there: by its settles not undone, from their settled files
    (the ones before release 5.313 too) and the records kept for the Undo (``kept_settles``)."""
    settles = kept_settles(conn, data_root, meeting_id) if kept is None else kept
    out = [t for s in settles for t in (*(t for _, t in s.parents), *(t for t, _ in s.follow_ups))]
    for _, data in settled_records(data_root):
        if (str(data.get("meeting", "")).upper() != meeting_id.upper()
                or get_state(conn, UNDONE_KEY + data["digest"]) is not None):
            continue
        for part in ("parents", "rows", "merges"):
            for row in data[part] if isinstance(data.get(part), list) else []:
                made = row.get("made") if isinstance(row, dict) else None
                if isinstance(made, dict) and isinstance(made.get("task"), str):
                    out.append(made["task"])
    return [t for t in dict.fromkeys(out) if t in model.tasks and not model.tasks[t].discarded]


def refused_words(blocked: Sequence[str]) -> str:
    """An Undo refused (decision 1508), naming the first few of the tasks that stop it."""
    more = f" And {_n(len(blocked) - SAID_BLOCKED, 'more task')}." if len(blocked) > SAID_BLOCKED else ""
    return "Nothing was taken back, because of work done since. " + " ".join(blocked[:SAID_BLOCKED]) + more


def made_words(settled: Settled) -> str:
    """What a settle made, counted: "2 parent tasks, 8 follow-ups, 2 decisions and 1 agenda item"; "" for nothing."""
    return _listed([_n(len(x), word) if x else "" for x, word in (
        (settled.parents, "parent task"), (settled.follow_ups, "follow-up"), (settled.decisions, "decision"), (settled.agenda, "agenda item"))])


def undo_blocked(conn: sqlite3.Connection, model: Model, settled: Settled) -> list[str]:
    """Why a settle can't be undone now (decision 1508): a sentence for each task it made that has had work since, naming
    it and what happened, in the order made; none when it can be. Undo discards the tasks, so any work on one, or anything
    hung on it, stops the whole Undo. A task discarded since doesn't: there's nothing of it left to take back. A parent made
    with them (release 5.314) is one of them, and its own follow-ups under it don't stop it: another task there does."""
    emails = {m.task for m in model.t_mails}
    waiting = {w.task for w in model.waits}
    out = []
    ours = {t for t, _ in settled.follow_ups} | {t for _, t in settled.parents}
    for task_id, cid in [*settled.follow_ups, *((t, None) for _, t in settled.parents)]:
        t = model.tasks.get(task_id)
        if t is None or t.discarded:
            continue
        was = settled.left.get(task_id)
        why = []
        if any(c.id != cid for c in model.notes_of(task_id)):
            why.append("something was captured on it")
        if was is not None:
            now = json.loads(json.dumps(_fields_of(t)))  # as the record's fields are, read back from JSON
            kept = json.loads(json.dumps(was["fields"]))
            why += [words for words, names in _FIELDS.items() if any(n in kept and now[n] != kept[n] for n in names)]
            if set(model.parents_of(task_id)) != set(was["under"]):
                why.append("it was moved")
            if _page_digest(notes_page.get(conn, task_id)) != was["page"]:
                why.append("its notes changed")
        if task_id in emails:
            why.append("an email was opened from it")
        if task_id in waiting:
            why.append("a wait was logged on it")
        if model.copies_of(task_id) or model.pins.get(task_id):
            why.append("a file was saved to it")
        if model.key_dates_of(task_id):
            why.append("a date was added to it")
        if any(k in model.tasks and not model.tasks[k].discarded and k not in ours for k in model.children_of(task_id)):
            why.append("it has subtasks" if cid is not None else "another task was put under it")
        if model.open_items_for(task_id):
            why.append("its agenda has open items")
        if why:
            out.append(f"{t.title} ({task_id}): {_listed(why)}.")
    return out


def undo_settle(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, settled: Settled,
                at: datetime) -> edits.Outcome:
    """Settle's Undo (decision 1252): the meeting's notes page as it was while it's as Settle left it, the decisions'
    and the follow-ups' item captures discarded, the follow-up tasks discarded ("Settled from a meeting record, undone"),
    the agenda items closed as Removed, the record's description as it was, the choices back in ``app_state`` and the
    settle marked undone, so the file is offered again (since release 5.289 its merges too). The spellings stay. Anything
    else changed since is a problem said; the rest is still taken back. A follow-up's item capture is discarded only once
    its task is. The pages are written once, at the end. Since release 5.299 Pack out's ask for this settle is retired with
    it (``_retire_ask``).

    Since release 5.313 (decisions 1507 and 1508) nothing is taken back once any task it made has had work since
    (``undo_blocked``), nor twice (``edits.EditError``, naming them); docs.db's part is one transaction, so an Undo that
    stops partway took nothing back and can be pressed again; and the record kept of the settle goes with it."""
    if get_state(conn, UNDONE_KEY + settled.digest) is not None:
        raise edits.EditError("This settle was undone already, so nothing was taken back.")
    if settled.at and get_state(conn, SETTLED_KEY + settled.digest) != settled.at:
        raise edits.EditError("These proposals were settled again since, so nothing was taken back.")
    m = Model(conn)
    blocked = undo_blocked(conn, m, settled)
    if blocked:  # the tasks would go, and the owner's work with them
        raise edits.EditError(refused_words(blocked))
    out = edits.Outcome("")
    items = 0
    with transaction(conn):
        back = []
        for task_id, (was, now) in settled.pages.items():
            if notes_page.get(conn, task_id) == now:
                notes_page.put(conn, task_id, was, at, by_owner=True)
                back.append(task_id)
            else:
                out.problems.append(f"{task_id}'s notes page changed since, so its decision lines stay on it.")
        search.index_pages(conn, back)
        decisions, follow_ups, parents = _discard_made(conn, data_root, settings, settled, at, out.problems)
        for item in settled.agenda:
            try:
                agenda.close_item(conn, item, how="Removed", closed=stamp(at), closed_by=VIA)
                items += 1
            except agenda.AgendaError as e:
                out.problems.append(str(e))
        if settled.record and settled.description is not None:
            row = conn.execute("SELECT description FROM documents WHERE id = ?", (settled.record,)).fetchone()
            if row is not None and row["description"] == settled.reviewed:
                conn.execute("UPDATE documents SET description = ? WHERE id = ?", (settled.description, settled.record))
            search.index_items(conn, data_root, documents=[settled.record])
        save_choices(conn, settled.digest, settled.choices)
        if settled.merges:  # release 5.289: offered again with its merges as they were
            save_merges(conn, settled.digest, settled.merges)
        if settled.added:  # release 5.299 (PO7): and the follow-ups the owner added
            save_added(conn, settled.digest, settled.added)
        if settled.blocks:  # release 5.314: and the workspace's blocks and parents to make, as they were
            set_state(conn, WORKSPACE_KEY + settled.digest, settled.blocks)
        conn.execute("DELETE FROM app_state WHERE key IN (?, ?)", (SETTLED_KEY + settled.digest, UNDO_KEY + settled.digest))
        set_state(conn, UNDONE_KEY + settled.digest, stamp(at))
    # the pages the undo can reach, against the Model from before it (release 5.308, decision 1491, F4), not every page
    made_tasks = [*(t for t, _ in settled.follow_ups), *(t for _, t in settled.parents)]
    touched = [settled.meeting, *made_tasks, *(x for t in made_tasks for x in settled.left.get(t, {}).get("under", ()))]
    for cid in [*settled.decisions, *(c for _, c in settled.follow_ups)]:
        if cid in m.captures:
            touched += m.capture_tasks(m.captures[cid])
    for a in m.agenda:
        if a.id in settled.agenda:
            touched += [x for x in (a.subject, a.target) if x]
    edits.hand_back(out, edits.write_touched_pages(conn, data_root, fs, at, out.problems, list(dict.fromkeys(touched)), m))
    _retire_ask(conn, data_root, fs, settled, at, out.problems)
    said = _listed([_n(parents, "parent task") if parents else "", _n(follow_ups, "follow-up") if follow_ups else "", _n(decisions, "decision") if decisions else "",
                    _n(items, "agenda item") if items else ""])
    out.message = f"Undid the settle: {said} taken back." if said else "Undid the settle: nothing was made to take back."
    if settled.spellings == 1:
        out.message += f" The spelling stays: change it in People, the tag list or {vocabulary.SHOWN}."
    elif settled.spellings:
        out.message += f" The {settled.spellings:,} spellings stay: change them in People, the tag list or {vocabulary.SHOWN}."
    log.info("settle of proposals for %s undone: %d follow-ups, %d decisions, %d agenda items", settled.meeting, follow_ups,
             decisions, items)
    return out
