"""Filing what's accepted (release 5.284, stage G of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decisions 1251 to 1257). The owner's choices on a meeting's proposals
(``<meeting ID>-proposals.json``, checked by ``meeting_record.check_proposals``) are kept in ``app_state`` under the
file's digest as they're made; Settle makes every accepted row at once through DocRepo's own changes, keeps the settled
file in ``Imports`` and marks the meeting's kept record reviewed; its Undo takes back the tasks, decisions and agenda
items it made, and the spellings stay.

Nothing here runs from a command: H's Settle proposals window is the only way to it (decision 1251), so nothing is made
from an LLM's file without the owner's settle. The proposals' words reach only what an accepted row makes (a follow-up
task and its item capture, a decision's capture, an agenda item's note, a person's or a tag's aliases, a vocabulary
row), with any ``@``, ``#`` or ``**`` in them made inert; they're never acted on as instructions. No Qt.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from docrepo import agenda, captures, edits, notes_page, people, save, search, tagged, tasks, transcripts, tree_files, vocabulary
from docrepo.config import Settings
from docrepo.dates import stamp
from docrepo.db import get_state, next_id, set_state, transaction
from docrepo.meeting_check import fold
from docrepo.meeting_pack import TRANSCRIPT_ONLY
from docrepo.meeting_record import RECORD_DESCRIPTION, Proposal, ProposalsReport, _is_date, _people_names, records_of
from docrepo.model import Model, Person
from docrepo.safe_fs import SafeFS
from docrepo.sort_apply import _inert, _listed, _n, day_words

log = logging.getLogger(__name__)

#: The settled file's format (decision 1257).
FORMAT = "docrepo-meeting-settled-1"
#: ``app_state``'s keys: the owner's choices on a proposals file, and a settle of it undone, each by the file's digest.
CHOICES_KEY = "meeting-proposals:"
UNDONE_KEY = "meeting-proposals-undone:"
#: ``app_state``'s mark of a settle, written in docs.db's change with what it made, so a settle whose file couldn't be kept
#: in ``Imports`` still isn't offered again.
SETTLED_KEY = "meeting-proposals-settled:"
#: What the settled file's name says after the meeting's ID: ``Imports\<date time> T000123 proposals settled.json``.
SETTLED = "proposals settled"
#: Where an agenda item Settle puts on comes from, as its history says.
VIA = "Settle proposals"
#: What Settle's Undo discards with.
UNDONE_REASON = "Settled from a meeting record, undone"
#: A spelling's kinds (decision 1243).
TERM_KINDS = ("person", "tag", "term", "acronym")
#: The settled file's word for each row's choice.
ACCEPTED, REJECTED, NOT_OFFERED = "accepted", "rejected", "not offered"


@dataclass
class Choice:
    """The owner's choice on one offered row: accepted (True), rejected (False, with a ``reason``) or not yet (None), and
    their edits, each None when unchanged: the row's words; a follow-up's ``owner`` (a People ID, or "" for no one),
    ``due`` (ISO, or "" for none), ``people`` (People IDs, for its notes), ``more_info`` and ``task`` (where it goes; ""
    for the meeting's home task); a question's ``person``; a spelling's ``term``, ``term_kind``, ``also_written`` and
    ``heard_as``."""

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

    def changes(self) -> dict[str, Any]:
        """The owner's edits, as the settled file keeps them."""
        return {f.name: getattr(self, f.name) for f in fields(self)
                if f.name not in ("id", "accepted", "reason") and getattr(self, f.name) is not None}


#: A choice's fields by kind of value, to read one back from ``app_state``.
_TEXTS = ("reason", "text", "owner", "due", "more_info", "task", "person", "term", "term_kind")
_LISTS = ("people", "also_written", "heard_as")


@dataclass
class Settled:
    """What a settle made, for its Undo: the tasks and their item captures, the decisions' captures, the agenda items,
    how many spellings were added (they stay), the notes pages a decision changed (before, after), the record marked
    reviewed and its description before and after, and the choices, which go back in ``app_state``."""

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


# ---- the choices ----
def _starts(p: Proposal) -> bool | None:
    """A row's choice when it's first offered (MP12, MP13): a notes-backed follow-up accepted, any other not yet; a
    decision, question or spelling from both sources or the notes only accepted, the rest not yet; a row whose sources
    conflict not yet; a question for no one in People not yet, since it can't be made until someone is picked."""
    if p.source == "conflict":
        return None
    if p.kind == "follow-up":
        return True if p.notes_backed else None
    if p.kind == "question" and not p.person_id:
        return None
    return True if p.source in ("both", "notes only") else None


def starting(report: ProposalsReport, mode: str) -> dict[str, Choice]:
    """Every offered row's first choice, by its ID; with a transcript only (``meeting_pack.TRANSCRIPT_ONLY``), every
    row not yet."""
    return {p.id: Choice(p.id, None if mode == TRANSCRIPT_ONLY else _starts(p)) for p in report.offered()}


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


def _settled_files(data_root: Path) -> list[Path]:
    try:
        return sorted((data_root / tree_files.IMPORTS).glob(f"*{SETTLED}*.json"))
    except OSError:
        return []


def _settled_digest(path: Path) -> str | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("digest"), str):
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


def _row(m: Model, meeting_id: str, p: Proposal, c: Choice) -> tuple[_Row, list[str]]:
    """An accepted row's values, the owner's edits over the proposal's, and what's wrong with them."""
    r, wrong = _Row(p, c, words=_one(p.text if c.text is None else c.text)), []
    if p.kind == "follow-up":
        r.owner = p.owner_id if c.owner is None else (c.owner or None)
        r.due = p.due if c.due is None else (c.due or None)
        r.people = list(dict.fromkeys(c.people or []))
        r.more = (c.more_info or "").strip()
        if c.task is None:
            r.under = p.task if _open(m, p.task) else save.follow_up_home(m, meeting_id) or ""
        else:
            r.under = c.task or save.follow_up_home(m, meeting_id) or ""
        if not r.words:
            wrong.append(f"{p.id} needs its words.")
        if r.owner and r.owner not in m.people:
            wrong.append(f"{p.id}'s owner {r.owner} isn't in People.")
        if r.due and not _is_date(r.due):  # as the check reads one: date.fromisoformat takes 20261218, create_task doesn't
            wrong.append(f"{p.id}'s Due {r.due} isn't a date.")
        wrong += [f"{p.id} names {x}, who isn't in People." for x in r.people if x not in m.people]
        if not _open(m, r.under):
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


def _source_line(title: str, meeting_id: str, at: datetime, cites: Iterable[str]) -> str:
    """"From the meeting record of 2026-12-10 Pump trip debrief (T000123), settled Tue 15 Dec: [T040] [N]" (MP14's
    history line)."""
    cited = " ".join(f"[{x}]" for x in cites)
    return f"From the meeting record of {title} ({meeting_id}), settled {day_words(at.date())}" + (f": {cited}" if cited else "")


def _follow_up_text(m: Model, r: _Row, source: str) -> str:
    """A follow-up's item capture text (decision 1253): its words, then "People: …" when it names people, its more info,
    and its source line, each made inert."""
    lines = [_inert(r.words)]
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


def _file_spelling(conn: sqlite3.Connection, persons: dict[str, Person], meeting_id: str, r: _Row,
                   problems: list[str]) -> tuple[dict[str, Any], vocabulary.Entry | None]:
    """A spelling where MP8 puts it (decision 1256): a person's other spellings as their aliases, a tag's as its label's
    (an alias the tag list refuses going to the vocabulary file instead), and every Heard as, a tag not on the list, a
    term and an acronym to the vocabulary file, First seen the meeting. Mis-hearings never become aliases."""
    made: dict[str, Any] = {}
    term, written, heard = _inert(r.term), [_inert(x) for x in r.also_written], [_inert(x) for x in r.heard_as]
    # docs.db's part only (aliases); the vocabulary row is handed back, to be written once docs.db's change is in
    row_term, left, placed = term, written, False
    if r.term_kind == "person":
        pid = _people_names(persons).get(fold(r.term))
        if pid is not None:
            p, placed, row_term = persons[pid], True, persons[pid].name
            own = {fold(n) for n in (p.name, *p.aliases)}
            others = {fold(n) for q in persons.values() if q.id != pid for n in (q.name, *q.aliases)}
            new: list[str] = []
            left = []
            for a in written:
                if fold(a) in own:
                    continue
                if fold(a) in others:  # someone else's: as an alias it would make that name match neither of them
                    left.append(a)
                else:
                    new.append(a)
                    own.add(fold(a))
            if new:
                people.update_person(conn, pid, aliases=[*p.aliases, *new])
                persons[pid] = replace(p, aliases=[*p.aliases, *new])
                made.update(person=pid, aliases=new)
    elif r.term_kind == "tag":
        labels = tagged.read_labels(conn)
        lb = _label_of(labels, r.term)
        if lb is not None:
            placed, row_term, left = True, lb.label, []
            own = {_key(n) for n in (lb.label, *lb.aliases)}
            new = []
            for a in written:
                if _key(a) in own:
                    continue
                if tagged.check_aliases(labels, lb.id, [a]):  # only digits, or another glossary label's
                    left.append(a)
                else:
                    new.append(a)
                    own.add(_key(a))
            if new:
                try:
                    tagged.edit_label(conn, lb.id, lb.description, [*lb.aliases, *new])
                    made.update(label=lb.label, aliases=new)
                except tagged.TaggedError as e:
                    problems.append(f"{r.p.id}: {e}")
                    left += new
            if left:
                made["refused"] = left
    entry = vocabulary.Entry(row_term, r.term_kind, left, heard, meeting_id) if not placed or left or heard else None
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
           text: str, choices: Mapping[str, Choice], at: datetime) -> edits.Outcome:
    """Settle a meeting's proposals (decisions 1252 to 1257). Every check first, naming the rows (``edits.EditError``,
    nothing made): a choice on every offered row, an accepted follow-up with its words, People for its owner and people,
    a date for its Due and an open task to go under; an accepted question with someone in People; an accepted spelling
    with its term, its kind and something written or heard; a file not settled already. Then each accepted row in the
    file's order, as one change: a follow-up as meeting notes make one (1253), a decision a ``**decision,`` capture on
    the meeting (1254), a question on its person's agenda with the meeting as its subject (1255), a spelling where MP8
    puts it (1256); rejected rows make nothing. Then the settled file kept in ``Imports``, the meeting's newest
    unreviewed record marked reviewed and the choices taken out of ``app_state`` (1257), and the pages written once.
    Its ``undo`` is a ``Settled``."""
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
    undecided = [p.id for p in offered if p.id not in choices or choices[p.id].accepted is None]
    if undecided:
        raise edits.EditError(f"{_n(len(undecided), 'row')} {'has' if len(undecided) == 1 else 'have'} no choice yet: "
                              f"{', '.join(undecided)}.")
    rows: list[_Row] = []
    wrong: list[str] = []
    for p in offered:
        if choices[p.id].accepted:
            r, w = _row(before, meeting_id, p, choices[p.id])
            rows.append(r)
            wrong += w
    holders = transcripts.holders(before, meeting_id)
    if not holders and any(r.p.kind == "follow-up" for r in rows):
        wrong.append(f"{meeting_id} has no notes and no transcript to file its follow-ups from.")
    if wrong:
        raise edits.EditError(" ".join(wrong))

    done = Settled(meeting_id, key, [choices[p.id] for p in offered])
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
        for r in rows:
            if r.p.kind == "follow-up":
                cid = next_id(conn, "C")
                title = _inert(r.words)
                task_id = tasks.create_task(conn, settings, title=title, at=at, created_by=cid, parents=[r.under], due=r.due,
                                            assignees=[r.owner] if r.owner else ())
                captures.add_capture(conn, capture_id=cid, saved=stamp(at), source="typed", types=["new_task"], title=title,
                                     task=meeting_id, created_task=task_id, from_notes=holders[0].id, item="task")
                follow_text.append((cid, _follow_up_text(before, r, _source_line(meeting.title, meeting_id, at, r.p.cites))))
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
        kept = records_of(before, meeting_id)
        target = next((d for d in reversed(kept) if d.description == RECORD_DESCRIPTION), None)
        done.record = target.id if target else (kept[-1].id if kept else None)
        if target is not None:
            conn.execute("UPDATE documents SET description = ? WHERE id = ?", (reviewed, target.id))
            done.description, done.reviewed = target.description, reviewed
            search.index_items(conn, data_root, documents=[target.id])
        conn.execute("DELETE FROM app_state WHERE key IN (?, ?)", (CHOICES_KEY + key, UNDONE_KEY + key))
        set_state(conn, SETTLED_KEY + key, stamp(at))
    # then what writes files, each on its own: one that can't be written is a problem said, and what's made stays made
    for r in rows:
        if r.p.kind == "decision":
            source = _source_line(meeting.title, meeting_id, at, r.p.cites)
            draft = save.CaptureDraft(content=f"**decision, {_inert(r.words)}\n- {_inert(source)}", task=meeting_id,
                                      types={"note"})
            try:
                saved = save.save_capture(conn, data_root, fs, settings, draft, at)
            except (save.SaveError, OSError) as e:
                out.problems.append(f"{r.p.id}: the decision couldn't be saved ({e}).")
                made[r.p.id] = {}
                continue
            out.problems += saved.problems
            cid = next(iter(saved.items), saved.capture_id or "")  # the decision's own capture (a page note keeps none)
            done.decisions.append(cid)
            made[r.p.id] = {"capture": cid}
    if follow_text:  # their capture.md files, then the index and their blocks on their pages, once for them all
        try:
            m = Model(conn)
            for cid, body in follow_text:
                fs.makedirs(captures.capture_folder(data_root, cid, m.captures[cid].saved))
                captures.write_capture_md(fs, data_root, m, cid, body)
            search.index_items(conn, data_root, captures=[cid for cid, _ in follow_text])
            edits.add_to_pages(conn, data_root, at, [(cid, None) for cid, _ in follow_text], out.problems, settings=settings)
        except OSError as e:
            out.problems.append(f"The follow-ups are made, but their capture files couldn't all be written ({type(e).__name__}).")
    for row_id, entry in rows_words:
        _write_vocabulary(fs, data_root, row_id, entry, made[row_id], out.problems)
    done.spellings = sum(1 for r in rows if r.p.kind == "spelling" and _placed(made[r.p.id]))
    if page_was != (page_now := notes_page.get(conn, meeting_id)):
        done.pages[meeting_id] = (page_was, page_now)
    file_rows = []
    for p, raw in zip(report.proposals.items, _raw_items(text, report), strict=True):
        row: dict[str, Any] = {"id": p.id, "kind": p.kind, "item": raw}
        c = choices.get(p.id) if p.ok else None
        if c is None:
            row["choice"] = NOT_OFFERED
        else:
            row.update(choice=ACCEPTED if c.accepted else REJECTED, reason=c.reason, changes=c.changes(),
                       made=made.get(p.id, {}) if c.accepted else {})
        file_rows.append(row)
    settled_file = {"format": FORMAT, "meeting": meeting_id, "digest": key, "settled": stamp(at), "record": done.record,
                    "rows": file_rows}
    try:  # last, holding what each row made
        done.file = tree_files.save_record(fs, data_root, tree_files.IMPORTS, json.dumps(settled_file, ensure_ascii=False, indent=2),
                                           f"{meeting_id} {SETTLED}", at).name
    except OSError as e:
        out.problems.append(f"The settled file couldn't be kept in Imports ({type(e).__name__}); the proposals are settled "
                            "all the same, and aren't offered again.")
    touched = [meeting_id, *(t for t, _ in done.follow_ups), *(r.under for r in rows if r.p.kind == "follow-up")]
    edits.hand_back(out, edits.write_touched_pages(conn, data_root, fs, at, out.problems, list(dict.fromkeys(touched)), before))
    rejected = sum(1 for p in offered if choices[p.id].accepted is False)
    said = _listed([_n(len(done.follow_ups), "follow-up") if done.follow_ups else "",
                    _n(len(done.decisions), "decision") if done.decisions else "",
                    _n(len(done.agenda), "agenda item") if done.agenda else ""])
    spelt = _n(done.spellings, "spelling") if done.spellings else ""
    out.message = (f"Made {said}, and added {spelt}." if said and spelt else f"Made {said}." if said
                   else f"Added {spelt}." if spelt else "Made nothing.") + (f" Rejected {rejected:,}." if rejected else "")
    out.undo = done
    log.info("proposals for %s settled: %d follow-ups, %d decisions, %d agenda items, %d spellings, %d rejected",
             meeting_id, len(done.follow_ups), len(done.decisions), len(done.agenda), done.spellings, rejected)
    return out


def undo_settle(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, settled: Settled,
                at: datetime) -> edits.Outcome:
    """Settle's Undo (decision 1252): the meeting's notes page as it was while it's as Settle left it, the decisions'
    and the follow-ups' item captures discarded, the follow-up tasks discarded ("Settled from a meeting record, undone"),
    the agenda items closed as Removed, the record's description as it was, the choices back in ``app_state`` and the
    settle marked undone, so the file is offered again. The spellings stay. Nothing is taken back while a follow-up has
    subtasks or open agenda items of its own (``edits.EditError``), as it couldn't be discarded and the file would be
    offered again with it still made. Anything else changed since is a problem said; the rest is still taken back. A
    follow-up's item capture is discarded only once its task is. The pages are written once, at the end."""
    m = Model(conn)
    held = [m.tasks[t] for t, _ in settled.follow_ups if t in m.tasks and not m.tasks[t].discarded
            and (any(not m.task(k).discarded for k in m.children_of(t)) or m.open_items_for(t))]
    if held:  # discard_task would refuse them, and a settle half undone would be offered again and make them twice
        names = _listed([f"{t.title} ({t.id})" for t in held])
        raise edits.EditError(f"Nothing was taken back: {names} {'has' if len(held) == 1 else 'have'} subtasks or open "
                              "agenda items now. Move or discard them first, then Undo again.")
    out = edits.Outcome("")
    back = []
    for task_id, (was, now) in settled.pages.items():
        if notes_page.get(conn, task_id) == now:
            notes_page.put(conn, task_id, was, at, by_owner=True)
            back.append(task_id)
        else:
            out.problems.append(f"{task_id}'s notes page changed since, so its decision lines stay on it.")
    search.index_pages(conn, back)
    decisions = follow_ups = items = 0
    for cid in settled.decisions:
        try:
            edits.discard_capture(conn, data_root, fs, cid, UNDONE_REASON, at, all_pages=False)
            decisions += 1
        except edits.EditError as e:  # discarded since
            out.problems.append(str(e))
    for task_id, cid in reversed(settled.follow_ups):
        try:
            edits.discard_task(conn, data_root, fs, settings, task_id, UNDONE_REASON, at, all_pages=False)
            follow_ups += 1
        except (edits.EditError, tasks.TaskError) as e:  # discarded since
            out.problems.append(str(e))
        if tasks.get_task(conn, task_id).discarded:  # its item capture only once the task is gone, so a live task keeps its block
            try:
                edits.discard_capture(conn, data_root, fs, cid, UNDONE_REASON, at, all_pages=False)
            except edits.EditError as e:
                out.problems.append(str(e))
    for item in settled.agenda:
        try:
            agenda.close_item(conn, item, how="Removed", closed=stamp(at), closed_by=VIA)
            items += 1
        except agenda.AgendaError as e:
            out.problems.append(str(e))
    if settled.record and settled.description is not None:
        with transaction(conn):
            row = conn.execute("SELECT description FROM documents WHERE id = ?", (settled.record,)).fetchone()
            if row is not None and row["description"] == settled.reviewed:
                conn.execute("UPDATE documents SET description = ? WHERE id = ?", (settled.description, settled.record))
        search.index_items(conn, data_root, documents=[settled.record])
    with transaction(conn):
        save_choices(conn, settled.digest, settled.choices)
        conn.execute("DELETE FROM app_state WHERE key = ?", (SETTLED_KEY + settled.digest,))
        set_state(conn, UNDONE_KEY + settled.digest, stamp(at))
    edits.write_all_pages(conn, data_root, fs, at, out.problems)
    said = _listed([_n(follow_ups, "follow-up") if follow_ups else "", _n(decisions, "decision") if decisions else "",
                    _n(items, "agenda item") if items else ""])
    out.message = f"Undid the settle: {said} taken back." if said else "Undid the settle: nothing was made to take back."
    if settled.spellings == 1:
        out.message += f" The spelling stays: change it in People, the tag list or {vocabulary.SHOWN}."
    elif settled.spellings:
        out.message += f" The {settled.spellings:,} spellings stay: change them in People, the tag list or {vocabulary.SHOWN}."
    log.info("settle of proposals for %s undone: %d follow-ups, %d decisions, %d agenda items", settled.meeting, follow_ups,
             decisions, items)
    return out
