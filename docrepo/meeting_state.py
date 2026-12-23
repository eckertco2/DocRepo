"""Where each meeting's processing stands, for Activity's Meetings (release 5.312; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, decisions 1502 to 1504). No Qt.

``meeting_guide.progress`` says exactly where one meeting's run is, by reading and checking its files: too slow for a list.
``states`` says roughly the same for many at once, without opening a file: from the Model, one query of ``app_state``, and
the names and times of the files in three folders, each listed once (the packs in the agent's folder, ``Imports``, and
Copilot's folder). For a meeting in progress alone it looks at the times of a few files of its own pack. The first that's
true is its state:

- **Packed out:** processed, and Pack out was set aside with no draft, or everything asked is done as the guide's step 7
  counts it (``request_pass.Pass.finished``): the summary's emails opened in Outlook or set aside; each request sent and
  logged, set aside, or its task closed or discarded; none ticked still waiting to be asked.
- **Processed:** its newest kept record is described as reviewed (its proposals were settled), or it's kept and no proposals
  file came with it. With Copilot's folder unset or out of reach nobody can say none came, so it's in progress.
- **In progress:** it has a pack, a confirmed speaker map, or a record, kept or in Copilot's folder. ``State.next`` is the
  guide's current step, by the files' times alone, so it can't say a file is refused by its check, or is of another
  transcript.
- **Ready to process:** a transcript, and nothing else.
- **No transcript:** none of these. Its notes alone can still be processed.

A settle undone puts the record's description back, so the meeting is in progress again. So is a processed one the owner
has gone back a step on (release 5.313): a step marked to be done again, or a file of the run, or the speaker map, newer
than the record kept.

``lines`` makes Activity's rows: one for each meeting held in the window (``held``), whether or not anything was captured.
Nothing here writes.
"""
from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from docrepo import agent_pack, decisions, meeting_email, meeting_file, meeting_guide, meeting_pack, meeting_page, meeting_record
from docrepo import meeting_rows, progress, request_pass, transcripts, tree_files
from docrepo.activity import Line
from docrepo.config import Settings
from docrepo.model import Model

#: The states, in the order a meeting goes through them, with their words (the Processing filter's choices).
NO_TRANSCRIPT, READY, IN_PROGRESS, PROCESSED, PACKED_OUT = "none", "ready", "progress", "processed", "packed"
STATES = ((NO_TRANSCRIPT, "No transcript"), (READY, "Ready to process"), (IN_PROGRESS, "In progress"),
          (PROCESSED, "Processed"), (PACKED_OUT, "Packed out"))
WORDS = dict(STATES)
#: What an in-progress meeting waits on, by the guide's step.
NEXT = {meeting_guide.PREPARE: "prepare the pack", meeting_guide.NORMALIZE: "meeting-normalize",
        meeting_guide.SPEAKERS: "the speaker map", meeting_guide.EXTRACT: "meeting-extract",
        meeting_guide.RECONCILE: "meeting-reconcile", meeting_guide.REVIEW: "review the record and its proposals"}
#: In place of the step, when Copilot's folder can't be seen, as the guide names none then.
FOLDER_UNSET = "Copilot's folder isn't set"
FOLDER_GONE = "Copilot's folder can't be reached"

#: What a settled record's description starts with ("… unreviewed)" until then).
REVIEWED = f"{meeting_record.DESCRIBED}, reviewed"
#: A settled file's name in ``Imports``, as ``tree_files.save_record`` names it: its minute, the meeting, and the copy it
#: is of others kept that minute.
_SETTLED = re.compile(rf"(\d{{4}}-\d{{2}}-\d{{2}} \d{{4}}) (T\d+) {re.escape(meeting_file.SETTLED)}(?: \((\d+)\))?\.json")
_CONFIRMED = "-confirmed.json"
#: ``app_state``'s keys read here, all in one query.
_KEYS = (meeting_email.ASK_KEY, meeting_email.DONE_KEY, meeting_email.SKIP_KEY, request_pass.REQ_DONE_KEY, meeting_guide.AGAIN_KEY)
#: The file each agent's step writes in Copilot's folder, after the meeting's ID.
_WRITES = {meeting_guide.NORMALIZE: "normalize.json", meeting_guide.EXTRACT: "extract.md", meeting_guide.RECONCILE: "record.md"}
#: The size of a pack's numbered transcript once it's retired: the pack is of the notes only. Its stamp's length never changes.
_RETIRED_TURNS = len(agent_pack.retired_line("this run has no transcript", datetime(2026, 1, 1)).encode("utf-8"))


@dataclass(frozen=True)
class State:
    """Where a meeting stands: its key (``STATES``), and in progress, the guide's step it's at (``NEXT``) or, with none,
    why (``note``)."""

    key: str
    next: str = ""
    note: str = ""

    @property
    def words(self) -> str:
        return WORDS[self.key]

    @property
    def waits(self) -> str:
        """"Next: the speaker map", or why no step can be named; "" when it isn't in progress."""
        return f"Next: {NEXT[self.next]}" if self.next else self.note


@dataclass
class _Files:
    """The three folders' listings, each made once: the packs' names, ``Imports``' confirmations by meeting (their times)
    and its newest settled file's name by meeting, and Copilot's folder's files (their times), None when it's unset or
    can't be listed."""

    packs: set[str] = field(default_factory=set)
    confirmed: dict[str, int] = field(default_factory=dict)
    settled: dict[str, str] = field(default_factory=dict)
    copilot: dict[str, int] | None = None
    note: str = ""


def _listed(folder: Path) -> dict[str, int]:
    """A folder's names and times (ns), without opening anything in it. Raises ``OSError`` when it can't be listed."""
    out = {}
    with os.scandir(folder) as found:
        for x in found:
            try:
                out[x.name] = x.stat().st_mtime_ns
            except OSError:
                continue  # gone since it was listed
    return out


def _files(data_root: Path, settings: Settings) -> _Files:
    out = _Files()
    try:
        out.packs = set(_listed(agent_pack.root_of(data_root) / meeting_pack.FOLDER))
    except OSError:
        pass  # no pack yet
    try:
        imports = _listed(data_root / tree_files.IMPORTS)
    except OSError:
        imports = {}
    newest: dict[str, tuple[str, int]] = {}
    for name, at in imports.items():
        if name.endswith(_CONFIRMED):
            out.confirmed[name.removesuffix(_CONFIRMED)] = at
        elif (m := _SETTLED.fullmatch(name)) is not None:
            order = (m.group(1), int(m.group(3) or 1))
            if m.group(2) not in newest or order > newest[m.group(2)]:
                newest[m.group(2)] = order
                out.settled[m.group(2)] = name
    folder = (settings.copilot_folder or "").strip()
    if not folder:
        out.note = FOLDER_UNSET
        return out
    try:
        out.copilot = _listed(Path(folder))
    except OSError:
        out.note = FOLDER_GONE
    return out


def _kept_state(conn: sqlite3.Connection) -> dict[str, str]:
    """``app_state``'s rows of Pack out and of a step being done again, by their whole key."""
    where = " OR ".join("key GLOB ?" for _ in _KEYS)
    rows = conn.execute(f"SELECT key, value FROM app_state WHERE {where}", [f"{k}*" for k in _KEYS])  # noqa: S608 - only its own placeholders
    return {r[0]: r[1] for r in rows}


def _stat(path: Path) -> os.stat_result | None:
    try:
        return path.stat()
    except OSError:
        return None


# ---- one meeting ----
def states(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, ids: Iterable[str]) -> dict[str, State]:
    """Where each of these meetings stands, by its ID: worked out once a drawing, no file opened."""
    ids = [x for x in ids if x in model.tasks]
    if not ids:
        return {}
    files = _files(data_root, settings)
    rows = _kept_state(conn)
    out: dict[str, State] = {}
    for x in ids:
        records, said = [], False
        for f in model.copies_of(x):
            d = None if f.old else model.documents.get(f.document)
            if d is not None and meeting_record.is_record(d):
                records.append(d)
            elif d is not None and transcripts.is_transcript(model, d.id):
                said = True
        newest = max(records, key=lambda d: (meeting_record.record_number(d.name) or 0, d.id), default=None)
        if newest is not None and ((newest.description or "").startswith(REVIEWED)
                                   or (files.copilot is not None and f"{x}-proposals.json" not in files.copilot)):
            back = _gone_back(data_root, x, newest.name, files, rows)
            out[x] = back or State(PACKED_OUT if _packed_out(conn, model, x, files, rows) else PROCESSED)
        elif newest is not None or x in files.packs or x in files.confirmed or f"{x}-record.md" in (files.copilot or ()):
            out[x] = _in_progress(data_root, x, newest.name if newest is not None else None, files, rows)
        else:
            out[x] = State(READY if said else NO_TRANSCRIPT)
    return out


def _again(meeting_id: str, files: _Files, rows: Mapping[str, str]) -> str:
    """The step the owner is doing again (release 5.313) whose new file isn't in yet; "" for none."""
    mark = meeting_guide.again_of(rows.get(meeting_guide.AGAIN_KEY + meeting_id))
    if mark is None:
        return ""
    written = (files.copilot or {}).get(f"{meeting_id}-{_WRITES[mark.kind]}")
    return "" if mark.answered(written) else mark.kind


def _gone_back(data_root: Path, meeting_id: str, kept: str, files: _Files, rows: Mapping[str, str]) -> State | None:
    """Where a processed meeting stands once the owner went back a step on it, as the guide says it then; None when they
    didn't."""
    if files.copilot is None or meeting_id not in files.packs:
        return None
    held = _stat(transcripts.path_of(data_root, meeting_id, kept))
    since = held.st_mtime_ns if held is not None else None
    record = files.copilot.get(f"{meeting_id}-{_WRITES[meeting_guide.RECONCILE]}")
    times = [files.confirmed.get(meeting_id), *(files.copilot.get(f"{meeting_id}-{name}") for name in _WRITES.values())]
    if not _again(meeting_id, files, rows) and (since is None or not any(t is not None and t > since for t in times)):
        return None
    now = _in_progress(data_root, meeting_id, kept, files, rows)
    new_record = record is not None and since is not None and record > since
    return now if now.next != meeting_guide.REVIEW or new_record else None


def _in_progress(data_root: Path, meeting_id: str, kept: str | None, files: _Files, rows: Mapping[str, str]) -> State:
    """The guide's current step (``meeting_guide._agents``' rules 2 to 6), from the files' times alone, and a step the owner
    is doing again."""
    pack = agent_pack.root_of(data_root) / meeting_pack.FOLDER / meeting_id
    made = _stat(pack / meeting_pack.MEETING) if meeting_id in files.packs else None
    if made is None:
        return State(IN_PROGRESS, meeting_guide.PREPARE)
    if files.copilot is None:
        return State(IN_PROGRESS, note=files.note)
    again = _again(meeting_id, files, rows)
    at = {kind: files.copilot.get(f"{meeting_id}-{kind}") for kind in ("normalize.json", "extract.md", "record.md")}
    ext, rec = at["extract.md"], at["record.md"]
    held = _stat(transcripts.path_of(data_root, meeting_id, kept)) if kept else None
    kept_at = held.st_mtime_ns if held is not None else None
    turns = _stat(pack / meeting_pack.NUMBERED)
    if turns is not None and turns.st_size > _RETIRED_TURNS + 1:  # + 1: a line end of two characters
        if again == meeting_guide.NORMALIZE:
            return State(IN_PROGRESS, again)
        since, norm = files.confirmed.get(meeting_id), at["normalize.json"]
        if since is None or (norm is not None and norm > since):
            return State(IN_PROGRESS, meeting_guide.NORMALIZE if norm is None else meeting_guide.SPEAKERS)
        if again == meeting_guide.EXTRACT:
            return State(IN_PROGRESS, again)
        later = any(t is not None and t >= since for t in (rec, kept_at))
        if not (ext is not None and ext >= since) and not (ext is None and later):
            return State(IN_PROGRESS, meeting_guide.EXTRACT)
        base = ext if ext is not None else since
    else:
        notes = _stat(pack / meeting_pack.NOTES)
        base = max(made.st_mtime_ns, notes.st_mtime_ns if notes is not None else 0)
    if again == meeting_guide.RECONCILE:
        return State(IN_PROGRESS, again)
    written = rec >= base if rec is not None else kept_at is not None and kept_at >= base
    return State(IN_PROGRESS, meeting_guide.REVIEW if written else meeting_guide.RECONCILE)


# ---- packed out ----
def _newer(at: int | None, done: str | None) -> bool:
    """Whether a draft was written after the owner opened or set aside the one before it, so it's offered again."""
    if at is None or not done:
        return False
    try:
        return at // 1_000_000_000 > datetime.fromisoformat(done).timestamp() + 1
    except ValueError:
        return False


def _packed_out(conn: sqlite3.Connection, model: Model, meeting_id: str, files: _Files, rows: Mapping[str, str]) -> bool:
    """Whether Pack out is done for the meeting's settle, as ``request_pass.Pass.finished`` says it of files read."""
    settled = files.settled.get(meeting_id)
    if settled is None:  # nothing settled, so there was nothing to pack out
        return False
    skipped = meeting_email.skip_of(rows.get(meeting_email.SKIP_KEY + meeting_id), settled) is not None
    ask = meeting_email.ask_of(meeting_id, rows.get(meeting_email.ASK_KEY + meeting_id))
    if ask is None or ask.settled != settled:
        return skipped
    copilot = files.copilot or {}
    emails = ask.emails()
    if emails:
        drafted = copilot.get(f"{meeting_id}-email.json")
        if drafted is not None and ask.asked_ns is not None and drafted < ask.asked_ns:
            drafted = None  # older than the ask: waited past
        done = meeting_email.done_of(rows.get(meeting_email.DONE_KEY + meeting_id))
        mine = done is not None and done.asked == ask.digest and not _newer(drafted, done.last())
        opened = mine and bool(done.opened) and (drafted is None or len(done.opened) >= len(emails))
        if not (opened or (mine and done.aside is not None) or (skipped and drafted is None)):
            return False
    gone = {t for t in {*ask.ticked, *ask.asked_tasks()}
            if t not in model.tasks or model.tasks[t].discarded or model.tasks[t].state == progress.CLOSED}
    if any(t not in gone for t in ask.waiting_tasks()):
        return False
    return all(_request_done(conn, model, meeting_id, t, ask, copilot, rows, t in gone) for t in ask.asked_tasks())


def _request_done(conn: sqlite3.Connection, model: Model, meeting_id: str, task: str, ask: meeting_email.Ask,
                  copilot: Mapping[str, int], rows: Mapping[str, str], gone: bool) -> bool:
    """Whether a request asked for is finished: set aside, opened and logged, or its task closed or discarded."""
    if gone:
        return True
    done, asked = request_pass.done_of(rows.get(request_pass.REQ_DONE_KEY + task)), ask.round_of(task)
    if done is None or asked is None or done.meeting != meeting_id or done.asked != asked.digest \
            or _newer(copilot.get(f"{task}-email.json"), done.aside or done.opened):
        return False
    return done.aside is not None or request_pass.logged(conn, model, task, done)


# ---- Activity's rows (decision 1502) ----
def _index(model: Model) -> meeting_page.Index:
    return model.memo("meeting_state.index", lambda: meeting_page.index_of(model))


def held(model: Model, start: date, end: date, today: date) -> dict[str, str]:
    """The meetings held in the window, by ID, each with its day (``meeting_page.day_of``: the one its name starts with,
    else its first notes', else its Start, Due or the day it was made), up to today: a later one hasn't been held. A
    regular meeting's own task isn't one; each time it met is."""
    first, last = start.isoformat(), min(end, today).isoformat()
    ix = _index(model)
    out = {}
    for t in model.tasks.values():
        if t.meeting and not t.recurrence and meeting_page.is_meeting(t):
            day = meeting_page.day_of(ix, model, t)
            if first <= day <= last:
                out[t.id] = day
    return out


def made_words(model: Model, meeting_id: str) -> str:
    """What a meeting made: "6 tasks, 2 decisions", from its notes' live items on tasks still there, and the decisions kept
    on the meeting itself, as its settled proposals' are; "" when it made neither."""
    ix = _index(model)
    tasks, decided = set(), set()
    for c in ix.items.get(meeting_id, ()):
        t = meeting_rows.item_task(c)
        if t in model.tasks and not model.tasks[t].discarded:
            if c.item == "task":
                tasks.add(t)
            elif c.item == "decision":
                decided.add(c.id)
    decided.update(c.id for c in ix.by_task.get(meeting_id, ()) if decisions.is_decision(c))
    counted = ((len(tasks), "task"), (len(decided), "decision"))
    return ", ".join(f"{n:,} {word}{'s' if n != 1 else ''}" for n, word in counted if n)


def lines(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, start: date, end: date,
          today: date) -> list[Line]:
    """A line for each meeting held in the window, by day: its title, then its state, what it waits on and what it made."""
    days = held(model, start, end, today)
    found = states(conn, data_root, settings, model, days)
    out = []
    for x, day in days.items():
        s = found[x]
        facts = [w for w in (s.words, s.waits, made_words(model, x)) if w]
        out.append(Line(f"m:{x}", day, x, x, ["meeting"], "Meeting", model.task(x).title, facts, ("task", x), s.key))
    return sorted(out, key=lambda line: line.at)
