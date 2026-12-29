"""The sort, applied and reviewed (release 5.264, the email intake's release D; the design workspace's
``docs/mods/email-intake-plan.md``, decisions 1215 to 1226). No Qt.

The sorter agent writes a **sort file** in Copilot's folder (release 5.263, ``docrepo.sort_file``). Each minute DocRepo's
tick asks ``find_new`` for the ones it hasn't seen (by their text's digest, as the Import window knows tree files), oldest
name first; each is read, checked (``sort_file.check``), kept in ``Imports`` (``tree_files.save_record``) and recorded in
``sorts`` and ``sort_items`` in one transaction (``record``, schema 33). A file that fails the check is recorded with its
code, and nothing in it is acted on. **The sort** is a file DocRepo found, checked and applied, named by its time: "the
sort of Thu 10 Dec, 07:42" (``sort_name``).

- **At once** (decisions 1204, 1205 and 1216): each sure filing onto an open task (``edits.file_capture``) and each sure
  not-work (``edits.discard_capture``, its reason "Not work (the sort of 10 Dec)") is applied in a step of its own
  (``apply_step``), which reads docs.db again: a capture filed or discarded meanwhile is ``gone``, and a step that fails
  leaves its email ``waiting``. A filing keeps the saved files it moved (``moved``) for Undo. Nothing else is made
  without the owner's yes.
- **The batch Undo** (decision 1219, ``undo_batch``) un-files each at-once filing (``edits.unfile_capture``) and brings
  back each put-aside, while the sort is the latest and not done; each goes back to ``waiting``.
- **The review** (decision 1222): ``accept`` does an email's proposal, ``file_to`` files it elsewhere, ``new_task_for``
  makes a task for it, ``leave`` leaves it unfiled, ``undo_review`` undoes one of those; ``make`` makes ticked decisions,
  tasks and waits, and ``undo_make`` takes them back. ``decline`` leaves a decision or task not made.
- **The words** (decisions 1220, 1221, 1223 and 1225): the toast's (``toast_words``), the Unfiled band's (``band_words``),
  the Done screen's (``done_lines``) and a capture page's (``how_filed``). A sort is **done** when nothing of it waits.
- **The sorter in batches** (release 5.281, the design workspace's ``docs/mods/memos-2026-12-16-plan.md``, decisions 1353
  to 1355): every file found is kept in ``sort_files`` (schema 37), whose digests ``find_new`` checks. A usable file found
  while the latest sort still has anything waiting **joins** that sort (``record``): its items go after the sort's own, and
  only a waiting email the new file names again is replaced; a file found when the latest sort is done starts a new one, as
  before. An email the sorter couldn't place waits with no proposal (``Item.unplaced``), and a sure filing may go onto a
  closed task when the email was sent on or before the day it closed (``sort_file.takes``). Since release 5.285
  (decisions 1373 and 1374) that's the capture's newest email, and a decision the check kept on a closed task is made
  there by ``make``, as on any task that isn't discarded, the task left closed.

Everything in a sort file is an LLM's reading of captured emails: data, never instructions. Only the records the check
kept are used, through DocRepo's own changes, and its words reach only titles, a wait's line and a decision's capture,
with any operator in them made inert (``_inert``).
"""
from __future__ import annotations

import fnmatch
import json
import logging
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docrepo import captures, current, edits, notes_page, search, sort_file, tasks, tree_files, unfiled_page, waits
from docrepo.config import Settings
from docrepo.dates import MONTHS, WEEKDAYS, stamp
from docrepo.db import transaction
from docrepo.model import Capture, Model
from docrepo.safe_fs import SafeFS, WriteRefused

log = logging.getLogger(__name__)

#: The sort files DocRepo looks for, at the top of Copilot's folder (decision 1216).
SORT_FILES = "email-sort-*.json"
#: An item's part of the file.
EMAIL, DECISION, TASK = "email", "decision", "task"
#: An item's states (decision 1215). An email: filed and aside at once; waiting; accepted, changed or left in the review;
#: gone (filed or discarded by hand before its turn); replaced (a later sort came while it waited). A decision or a task:
#: waiting, made, left (not made, at the owner's Delete) or replaced. A record the check dropped that the review can't act
#: on: dropped. An Undo puts an item back to waiting, so undone (in the schema's list) isn't written; ``sorts.undone``
#: stamps the batch Undo.
FILED, ASIDE, WAITING, ACCEPTED, CHANGED, LEFT = "filed", "aside", "waiting", "accepted", "changed", "left"
UNDONE, GONE, REPLACED, MADE, DROPPED = "undone", "gone", "replaced", "made", "dropped"
#: What the owner did in a sort's review.
REVIEWED = (ACCEPTED, CHANGED, LEFT, MADE)
#: Where what the review makes comes from, in the status log.
VIA = "Sort review"
#: A task made in the review and undone there (decision 1219), and what Make's Undo discards with.
UNDONE_TASK = "Made in the sort's review, undone"
#: The review's words with no sort yet (decision 1225); since release 5.285 (decision 1378) the prompt file's command.
NO_SORT = "No sort yet. Type /sort-email in a VS Code chat."
_NAME_TIME = re.compile(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})")


# ---- the records ----
@dataclass(frozen=True)
class Sort:
    """A ``sorts`` row."""

    id: int
    file: str
    digest: str
    sorted_at: str
    found: str
    failed: str | None
    undone: str | None

    @property
    def when(self) -> datetime:
        """Its time sorted, or when DocRepo found it, when the file's can't be read."""
        for value in (self.sorted_at, self.found):
            try:
                return datetime.fromisoformat(value.strip())
            except ValueError:
                continue
        return datetime.min

    @property
    def timed(self) -> bool:
        """Whether its time sorted has a time of day."""
        return len(self.sorted_at.strip()) > 10


@dataclass
class Item:
    """A ``sort_items`` row. ``proposal`` is the record the check kept, as JSON; for one it dropped, ``{"dropped": code,
    "task": id or null}``."""

    sort: int
    part: str
    pos: int
    capture: str | None
    proposal: dict[str, Any]
    state: str
    chosen: str | None = None
    made: str | None = None
    moved: list[list[str]] = field(default_factory=list)
    at: str | None = None

    @property
    def key(self) -> tuple[str, int]:
        return self.part, self.pos

    @property
    def dropped(self) -> str | None:
        """The check's code, for a record it dropped."""
        return self.proposal.get("dropped")

    @property
    def confidence(self) -> str:
        return self.proposal.get("confidence", "")

    @property
    def task(self) -> str | None:
        return self.proposal.get("task")

    @property
    def project(self) -> str | None:
        return self.proposal.get("project")

    @property
    def new_task(self) -> str | None:
        return self.proposal.get("new_task")

    @property
    def not_work(self) -> bool:
        return bool(self.proposal.get("not_work"))

    @property
    def unplaced(self) -> bool:
        """An email the sorter said it couldn't place (release 5.281, decision 1353): it waits with no proposal."""
        return bool(self.proposal.get("unplaced"))

    @property
    def proposed(self) -> bool:
        """Whether it has a proposal the owner can take: not dropped by the check, nor one the sorter couldn't place."""
        return not self.dropped and not self.unplaced

    @property
    def kind(self) -> str:
        """An email's place: "task", "new task", "not work", "not placed", or "" for one the check dropped."""
        if self.dropped:
            return ""
        if self.unplaced:
            return sort_file.NOT_PLACED
        return sort_file.NOT_WORK if self.not_work else sort_file.NEW_TASK if self.project else sort_file.TO_TASK

    @property
    def at_once(self) -> bool:
        """A sure filing onto a task (open, or since release 5.281 closed on or after the day its email was sent), or a sure
        not-work: applied when the file is found (decisions 1204, 1205 and 1355)."""
        return self.part == EMAIL and self.proposed and self.confidence == "sure" and self.kind in (sort_file.TO_TASK, sort_file.NOT_WORK)

    @property
    def filed_to(self) -> str | None:
        """The task a filed email went to: the one chosen, the task made for it, or the one proposed."""
        return self.chosen or self.made or self.task

    @property
    def put_aside(self) -> bool:
        """Whether it was put aside as not work, at once or in the review."""
        return self.state == ASIDE or (self.state == ACCEPTED and self.not_work and not self.chosen)

    @property
    def changes(self) -> dict[str, Any]:
        """A decision's or task's changes before Make (``chosen`` as JSON)."""
        if self.part == EMAIL or not self.chosen:
            return {}
        try:
            value = json.loads(self.chosen)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}


def _sort(r: sqlite3.Row | None) -> Sort | None:
    return None if r is None else Sort(r["id"], r["file"], r["digest"], r["sorted_at"], r["found"], r["failed"], r["undone"])


def _item(r: sqlite3.Row) -> Item:
    try:
        proposal = json.loads(r["proposal"] or "{}")
    except ValueError:
        proposal = {}
    try:
        moved = json.loads(r["moved"]) if r["moved"] else []
    except ValueError:
        moved = []
    return Item(r["sort"], r["part"], r["pos"], r["capture"], proposal if isinstance(proposal, dict) else {}, r["state"],
                r["chosen"], r["made"], moved if isinstance(moved, list) else [], r["at"])


def get_sort(conn: sqlite3.Connection, sort_id: int) -> Sort | None:
    return _sort(conn.execute("SELECT * FROM sorts WHERE id = ?", (sort_id,)).fetchone())


def latest(conn: sqlite3.Connection) -> Sort | None:
    """The latest sort: the last file found that could be used (one that failed the check isn't a sort)."""
    return _sort(conn.execute("SELECT * FROM sorts WHERE failed IS NULL ORDER BY id DESC LIMIT 1").fetchone())


def items_of(conn: sqlite3.Connection, sort_id: int) -> list[Item]:
    """A sort's items: its emails, decisions and tasks, each in the file's order."""
    order = "CASE part WHEN 'email' THEN 0 WHEN 'decision' THEN 1 ELSE 2 END"
    return [_item(r) for r in conn.execute(f"SELECT * FROM sort_items WHERE sort = ? ORDER BY {order}, pos", (sort_id,))]  # noqa: S608 - a fixed order


def get_item(conn: sqlite3.Connection, sort_id: int, part: str, pos: int) -> Item | None:
    r = conn.execute("SELECT * FROM sort_items WHERE sort = ? AND part = ? AND pos = ?", (sort_id, part, pos)).fetchone()
    return _item(r) if r is not None else None


def _set(conn: sqlite3.Connection, item: Item, state: str, at: datetime, *, chosen: str | None = None, made: str | None = None,
         moved: Sequence[Sequence[str]] = ()) -> None:
    with transaction(conn):
        conn.execute("UPDATE sort_items SET state = ?, chosen = ?, made = ?, moved = ?, at = ? WHERE sort = ? AND part = ? AND pos = ?",
                     (state, chosen, made, json.dumps([list(x) for x in moved]) if moved else None, stamp(at), item.sort, item.part, item.pos))
    item.state, item.chosen, item.made, item.moved, item.at = state, chosen, made, [list(x) for x in moved], stamp(at)


def is_done(items: Iterable[Item]) -> bool:
    """A sort is done when nothing of it waits (decision 1225)."""
    return all(x.state != WAITING for x in items)


def files_of(conn: sqlite3.Connection, sort_id: int) -> int:
    """How many usable sort files a sort holds: its own and those that joined it (release 5.281, decision 1354)."""
    return int(conn.execute("SELECT count(*) FROM sort_files WHERE sort = ? AND failed IS NULL", (sort_id,)).fetchone()[0])


# ---- the words ----
def day_words(day: date) -> str:
    """"Thu 10 Dec"."""
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"


def sort_name(sort: Sort) -> str:
    """"the sort of Thu 10 Dec, 07:42" (decision 1226), without the time when the file gave none."""
    when = sort.when
    return f"the sort of {day_words(when.date())}" + (f", {when:%H:%M}" if sort.timed else "")


def title_words(sort: Sort, files: int = 1) -> str:
    """The review's title: "The sort of Wed 16 Dec, 07:42", and since release 5.281 (decision 1354) the files that joined
    it, "…, and 4 more files"."""
    name = sort_name(sort)
    more = files - 1
    return name[:1].upper() + name[1:] + (f", and {more:,} more file{'s' if more != 1 else ''}" if more > 0 else "")


def not_work_reason(sort: Sort) -> str:
    """A put-aside's discard reason (decision 1216): "Not work (the sort of 10 Dec)"."""
    day = sort.when.date()
    return f"Not work (the sort of {day.day} {MONTHS[day.month - 1]})"


def file_time(name: str, found: str) -> str:
    """A sort file's time, "07:42", from its name ("email-sort-2026-12-10-0742.json"), else when it was found."""
    m = _NAME_TIME.search(name)
    if m:
        return f"{m.group(4)}:{m.group(5)}"
    return found[11:16] or found


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count:,} {word if count == 1 else plural or word + 's'}"


def _listed(parts: Sequence[str]) -> str:
    parts = [p for p in parts if p]
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


@dataclass
class Counts:
    """A sort's counts, for its words."""

    emails: int = 0              # emails in the file, kept and dropped
    filed_at_once: int = 0
    aside_at_once: int = 0
    waiting_emails: int = 0
    waiting_decisions: int = 0
    waiting_tasks: int = 0
    filed_by_you: int = 0
    to_new_task: int = 0
    aside_by_you: int = 0
    left: int = 0
    gone: int = 0
    kept: int = 0                # proposals reviewed and kept as proposed
    changed: int = 0
    left_proposals: int = 0
    decisions_made: int = 0
    tasks_made: int = 0
    waits_made: int = 0
    decisions_not: int = 0
    tasks_not: int = 0
    dropped_decisions: int = 0
    dropped_tasks: int = 0

    @property
    def at_once(self) -> int:
        return self.filed_at_once + self.aside_at_once

    @property
    def waiting(self) -> int:
        return self.waiting_emails + self.waiting_decisions + self.waiting_tasks


def counts(items: Iterable[Item]) -> Counts:
    """A sort's counts. An item a later file replaced is left out (release 5.281): its email, decision or task is counted
    once, as the newer file has it."""
    out = Counts()
    for x in items:
        if x.state == REPLACED:
            continue
        if x.part == EMAIL:
            out.emails += 1
            if x.state == FILED:
                out.filed_at_once += 1
            elif x.state == ASIDE:
                out.aside_at_once += 1
            elif x.state == WAITING:
                out.waiting_emails += 1
            elif x.state == GONE:
                out.gone += 1
            elif x.state in (ACCEPTED, CHANGED):
                if x.put_aside:
                    out.aside_by_you += 1
                else:
                    out.filed_by_you += 1
                    out.to_new_task += bool(x.made)
            elif x.state == LEFT:
                out.left += 1
            if x.proposed:
                out.kept += x.state == ACCEPTED
                out.changed += x.state == CHANGED
                out.left_proposals += x.state == LEFT
            continue
        made = x.state == MADE
        kind = x.changes.get("kind") or x.proposal.get("kind", "task")
        if x.state == DROPPED:
            if x.part == DECISION:
                out.dropped_decisions += 1
            else:
                out.dropped_tasks += 1
        elif x.state == WAITING:
            if x.part == DECISION:
                out.waiting_decisions += 1
            else:
                out.waiting_tasks += 1
        elif x.part == DECISION:
            out.decisions_made += made
            out.decisions_not += not made
        elif kind == "wait":
            out.waits_made += made
            out.tasks_not += not made
        else:
            out.tasks_made += made
            out.tasks_not += not made
    return out


def toast_words(c: Counts) -> str | None:
    """The toast once a sort's steps are done (decision 1220); None when nothing was done and nothing waits."""
    if not c.at_once and not c.waiting:
        return None
    if not c.at_once:
        return f"The sort filed nothing; {c.waiting:,} wait{'s' if c.waiting == 1 else ''} for you."
    did = _listed([f"filed {_n(c.filed_at_once, 'email')}" if c.filed_at_once else "",
                   f"put aside {c.aside_at_once:,}" if c.aside_at_once else ""])
    return f"The sort {did}. " + ("The rest wait for you." if c.waiting else "Nothing else waits for you.")


def failed_words(sort: Sort) -> str:
    """A file that failed the check (decision 1220)."""
    reason = sort_file.reason_words(sort.failed or "")
    reason = reason[:1].lower() + reason[1:]
    return f"The sort file of {file_time(sort.file, sort.found)} couldn't be used: {reason.rstrip('.')}. Nothing in it was acted on."


def band_words(sort: Sort, c: Counts, today: date) -> tuple[str, str]:
    """The Unfiled band's two lines (decision 1221): its head and what it did and what waits."""
    when = sort.when
    head = f"The sort of {when:%H:%M} is in" if sort.timed and when.date() == today else f"{sort_name(sort)[:1].upper()}{sort_name(sort)[1:]} is in"
    said = []
    if c.at_once:
        did = _listed([f"filed {_n(c.filed_at_once, 'email')} it was sure of" if c.filed_at_once else "",
                       f"put aside {c.aside_at_once:,} as not work" if c.aside_at_once else ""])
        said.append(f"It {did}.")
    waiting = _listed([_n(c.waiting_emails, "email") if c.waiting_emails else "", _n(c.waiting_decisions, "decision") if c.waiting_decisions else "",
                       _n(c.waiting_tasks, "task") if c.waiting_tasks else ""])
    if waiting:
        said.append(f"{waiting} wait{'s' if c.waiting == 1 else ''} for your yes.")
    return head, " ".join(said)


def header_words(sort: Sort, c: Counts, files: int = 1) -> str:
    """The review's line under its title (boards 1 to 5): how many emails, and what was done when it came in; "when they
    came in" for a sort several files joined (release 5.281)."""
    out = f"{_n(c.emails, 'email')} sorted."
    came = "they came" if files > 1 else "it came"
    if c.at_once:
        did = _listed([f"filed the {c.filed_at_once:,} sure one{'s' if c.filed_at_once != 1 else ''}" if c.filed_at_once else "",
                       f"put aside {c.aside_at_once:,} sure as not work" if c.aside_at_once else ""])
        out += f" When {came} in, DocRepo {did}."
    elif sort.undone:
        out += f" What DocRepo did when {came} in was undone; those wait below."
    return out


def done_lines(sort: Sort, c: Counts) -> list[str]:
    """The Done screen (board 6, decision 1222): its title, then a line each."""
    day = day_words(sort.when.date())
    filed = c.filed_at_once + c.filed_by_you
    how = ", ".join(x for x in (f"{c.filed_at_once:,} as the sort came in" if c.filed_at_once else "",
                                f"{c.filed_by_you:,} by you" if c.filed_by_you else "") if x)
    line1 = f"{_n(filed, 'email')} filed" + (f": {how}" if how else "") + (
        f", {c.to_new_task:,} of them to a new task" if c.to_new_task > 1 else ", 1 of them to a new task" if c.to_new_task else "")
    line2 = " · ".join(x for x in (f"{c.aside_at_once + c.aside_by_you:,} put aside as not work" if c.aside_at_once + c.aside_by_you else "",
                                   f"{c.left:,} left unfiled, in the Unfiled view" if c.left else "",
                                   f"{c.gone:,} filed or discarded by hand first" if c.gone else "") if x)
    made = _listed([_n(c.decisions_made, "decision") if c.decisions_made else "", _n(c.tasks_made, "task") if c.tasks_made else "",
                    _n(c.waits_made, "wait") if c.waits_made else ""])
    not_made = _listed([_n(c.decisions_not, "decision") if c.decisions_not else "", _n(c.tasks_not, "task") if c.tasks_not else ""])
    line3 = "; ".join(x for x in (f"{made} made" if made else "", f"{not_made} not made" if not_made else "") if x)
    reviewed = c.kept + c.changed + c.left_proposals
    line4 = (f"Of the {_n(reviewed, 'proposal')} you reviewed, you kept {c.kept:,} as proposed, changed {c.changed:,} and left {c.left_proposals:,}. "
             if reviewed else "") + "The sort file is kept in Imports."
    return [f"The sort of {day} is done", *(x for x in (line1, line2, line3) if x), line4]


def how_filed(conn: sqlite3.Connection, m: Model, capture_id: str) -> list[tuple[str, str]]:
    """A filed capture's lines on its page (decision 1223), as (field, words): how a sort filed it, and the words that
    decided it; nothing for a capture no sort filed, or one filed elsewhere since."""
    c = m.captures.get(capture_id)
    if c is None or not c.filed_to:
        return []
    rows = conn.execute("SELECT * FROM sort_items WHERE capture = ? AND part = 'email' AND state IN ('filed', 'accepted', 'changed') "
                        "ORDER BY sort DESC", (capture_id,)).fetchall()
    for r in rows:
        x = _item(r)
        if x.put_aside or x.filed_to != c.filed_to:
            continue
        sort = get_sort(conn, x.sort)
        if sort is None:
            continue
        quote = x.proposal.get("quote", "")
        if x.state == FILED:
            out = [("Filed", f"By {sort_name(sort)}, as sure: {x.proposal.get('reason', '')}")]
        else:
            review = f"In the sort's review of {day_words(sort.when.date())}"
            if x.state == ACCEPTED:
                out = [("Filed", f"{review}: as proposed")]
            else:
                out = [("Filed", f"{review}: {proposed_words(m, x)}, you chose {_title(m, x.filed_to)}")]
        return out + ([("Its words", f"“{quote}”")] if quote else [])
    return []


def _title(m: Model, task_id: str | None) -> str:
    return m.tasks[task_id].title if task_id and task_id in m.tasks else (task_id or "")


def proposed_words(m: Model, x: Item) -> str:
    """What the sort proposed for an email, in words: "proposed Order the coating", "proposed a new task, Fan 2 vibration",
    "proposed putting it aside", or "no proposal" (dropped by the check, or one the sorter couldn't place)."""
    if not x.proposed:
        return "no proposal"
    if x.not_work:
        return "proposed putting it aside"
    if x.project:
        return f"proposed a new task, {x.new_task}"
    return f"proposed {_title(m, x.task)}"


# ---- finding and recording a sort file (decision 1216) ----
def sort_files(folder: str | None) -> list[Path]:
    """The sort files at the top of Copilot's folder, oldest name first. Only ever read."""
    if not folder:
        return []
    try:
        where = Path(folder)
        return sorted((p for p in where.glob("*.json") if fnmatch.fnmatch(p.name.lower(), SORT_FILES) and p.is_file()),
                      key=lambda p: p.name.lower()) if where.is_dir() else []
    except OSError as e:
        log.warning("Couldn't read Copilot's folder for sort files: %s", type(e).__name__)
        return []


@dataclass(frozen=True)
class Found:
    """A sort file found and recorded: its sort, and the emails to apply at once, by their place in its list."""

    sort: int
    failed: str | None
    steps: tuple[int, ...] = ()


def find_new(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, at: datetime) -> list[Found]:
    """Each sort file in Copilot's folder whose digest isn't in ``sort_files`` (since release 5.281; ``sorts`` before),
    oldest name first: read, checked, kept in ``Imports`` and recorded (decisions 1216 and 1354). Returns them, each with
    its sort (a new one, or the one it joined) and its own at-once steps, for ``apply_step``."""
    out: list[Found] = []
    files = sort_files(settings.copilot_folder)
    if not files:
        return out
    known = {r["digest"] for r in conn.execute("SELECT digest FROM sort_files")}
    for path in files:
        try:
            text = tree_files.read_file(path)
        except (OSError, ValueError) as e:
            log.warning("a sort file couldn't be read: %s", type(e).__name__)
            continue
        digest = tree_files._digest(text)
        if digest in known:
            continue
        known.add(digest)
        result = sort_file.check(Model(conn), data_root, text, found_at=at)
        try:
            kept = tree_files.save_record(fs, data_root, tree_files.IMPORTS, text, path.name, at).name
        except (OSError, WriteRefused) as e:
            log.warning("a sort file couldn't be kept in Imports: %s", type(e).__name__)
            kept = path.name
        sort_id, first = record(conn, kept, digest, result, at)
        steps = tuple(x.pos for x in items_of(conn, sort_id) if x.part == EMAIL and x.pos >= first and x.at_once and x.state == WAITING)
        log.info("sort %s found: %s, %d at once", sort_id, result.failed or "checked", len(steps))
        out.append(Found(sort_id, result.failed, steps))
    if any(f.failed is None for f in out):
        # The emails a file named leave the list and their batches now (release 5.281). Nothing here may lose the files
        # just recorded: a failure is logged, and their steps are still returned.
        try:
            unfiled_page.write_now(conn, data_root, fs, at)
        except Exception as e:  # noqa: BLE001 - the at-once steps of the files recorded must still run
            log.warning("the unfiled list couldn't be written after a sort file: %s", type(e).__name__)
    return out


def merge(found: list[Found]) -> list[Found]:
    """A tick's files as runs (release 5.281's fixes): the usable files that went to one sort as one, their steps in
    order, so one toast says what they did and its Undo comes after all of their steps; each failed file as it is."""
    out: list[Found] = []
    at: dict[int, int] = {}
    for f in found:
        if f.failed is not None:
            out.append(f)
        elif f.sort in at:
            i = at[f.sort]
            out[i] = Found(f.sort, None, out[i].steps + f.steps)
        else:
            at[f.sort] = len(out)
            out.append(f)
    return out


def _dropped_rows(m: Model, result: sort_file.SortCheck, waiting: Iterable[str] = ()) -> list[tuple[str, int, str | None, dict[str, Any], str]]:
    """The check's dropped records as rows: a dropped email the review can list (an unfiled email no kept record places,
    once, and not already ``waiting`` in the sort it joins) waits; the rest are kept as ``dropped``, counted only."""
    kept = {e.capture for e in result.emails}
    listed: set[str] = set(waiting)
    out = []
    for d in result.dropped:
        part = {"emails": EMAIL, "decisions": DECISION, "tasks": TASK}[d.part]
        state = DROPPED
        c = m.captures.get(d.capture) if d.capture else None
        if part == EMAIL and c is not None and unfiled_page.is_unfiled_email(m, c) and c.id not in kept and c.id not in listed:
            state = WAITING
            listed.add(c.id)
        out.append((part, d.index, d.capture, {"dropped": d.reason, "task": d.task}, state))
    return out


def _places(result: sort_file.SortCheck, part: str, kept: Sequence[Any]) -> list[int]:
    """The kept records' places in their list: the places the dropped ones didn't take, in order."""
    gone = {d.index for d in result.dropped if d.part == part}
    out, i = [], 0
    while len(out) < len(kept):
        if i not in gone:
            out.append(i)
        i += 1
    return out


def _joining(conn: sqlite3.Connection) -> int | None:
    """The sort a usable file found now joins (decision 1354): the latest, while anything of it waits; None when there's
    none, or it's done."""
    last = latest(conn)
    if last is None:
        return None
    waits = conn.execute("SELECT 1 FROM sort_items WHERE sort = ? AND state = ? LIMIT 1", (last.id, WAITING)).fetchone()
    return last.id if waits is not None else None


def record(conn: sqlite3.Connection, file: str, digest: str, result: sort_file.SortCheck, at: datetime) -> tuple[int, int]:
    """Record a sort file and its items in one transaction (decision 1215), and the file in ``sort_files`` (release 5.281,
    decision 1354). A usable file found while the latest sort still has anything waiting joins it: its items are numbered
    after the sort's own in each part; when this file names an email again, everything of the sort still waiting for that
    capture (its email item, and the decisions and tasks proposed from it) is ``replaced``, as this file's records are the
    newer reading; and a dropped email already waiting there isn't listed twice.
    Otherwise a usable file starts a new sort and marks every item still waiting from earlier sorts ``replaced`` (decision
    1216); a file that failed is a sort of its own, with its code, and replaces nothing. Returns the sort's ID and the
    place of the first email this file added."""
    now = stamp(at)
    m = Model(conn) if result.ok else None
    with transaction(conn):
        joined = _joining(conn) if result.ok else None
        start = {EMAIL: 0, DECISION: 0, TASK: 0}
        waiting: set[str] = set()
        if joined is not None:
            sort_id = joined
            for r in conn.execute("SELECT part, max(pos) AS top FROM sort_items WHERE sort = ? GROUP BY part", (sort_id,)):
                start[r["part"]] = int(r["top"]) + 1
            # The newer reading of an email replaces the earlier one whole: its waiting email item, and the decisions and
            # tasks proposed from it (release 5.281's fixes, amending 1354), so nothing is proposed twice.
            again = sorted({e.capture for e in result.emails})
            conn.executemany("UPDATE sort_items SET state = ?, at = ? WHERE sort = ? AND state = ? AND capture = ?",
                             [(REPLACED, now, sort_id, WAITING, c) for c in again])
            waiting = {r["capture"] for r in conn.execute("SELECT capture FROM sort_items WHERE sort = ? AND part = ? AND state = ? "
                                                          "AND capture IS NOT NULL", (sort_id, EMAIL, WAITING))}
        else:
            if result.ok:
                conn.execute("UPDATE sort_items SET state = ?, at = ? WHERE state = ?", (REPLACED, now, WAITING))
            cur = conn.execute("INSERT INTO sorts (file, digest, sorted_at, found, failed) VALUES (?, ?, ?, ?, ?)",
                               (file, digest, result.sorted_at, now, result.failed))
            sort_id = int(cur.lastrowid)
        conn.execute("INSERT INTO sort_files (sort, file, digest, sorted_at, found, failed) VALUES (?, ?, ?, ?, ?, ?)",
                     (sort_id, file, digest, result.sorted_at, now, result.failed))
        if m is not None:
            rows: list[tuple[str, int, str | None, dict[str, Any], str]] = []
            for part, name, kept in ((EMAIL, "emails", result.emails), (DECISION, "decisions", result.decisions), (TASK, "tasks", result.tasks)):
                rows += [(part, pos, x.capture, asdict(x), WAITING) for pos, x in zip(_places(result, name, kept), kept, strict=True)]
            rows += _dropped_rows(m, result, waiting)
            conn.executemany("INSERT INTO sort_items (sort, part, pos, capture, proposal, state, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             [(sort_id, part, start[part] + pos, capture, json.dumps(proposal, ensure_ascii=False), state, now)
                              for part, pos, capture, proposal, state in rows])
    return sort_id, start[EMAIL]


# ---- filing, with the files it moved (decision 1218) ----
def _rel(data_root: Path, path: Path) -> str:
    return path.relative_to(data_root).as_posix()


def file_with_moves(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, capture_id: str, task_id: str, at: datetime,
                    model: Model | None = None) -> tuple[edits.Outcome, list[list[str]]]:
    """``edits.file_capture``, and the saved files it moved from the capture's folder into the task's Files folder, as
    pairs of paths relative to the data root (the task's file, then where it was), for ``edits.unfile_capture``. Where
    each saved file was is read before the filing (``captures.file_of``: a file dropped on Save in its ``Files``, or an
    email's attachment in its ``attachments``)."""
    before = edits.model_now(conn, model)
    c = before.captures.get(capture_id)
    sources: dict[str, Path] = {}
    for d in c.documents if c is not None else []:
        if not d.save_a_copy or d.document not in before.documents:
            continue
        src = captures.file_of(data_root, before, d.document)
        if src is not None and src.is_relative_to(data_root / "Captures") and src.exists():
            sources[d.document] = src
    out = edits.file_capture(conn, data_root, fs, capture_id, task_id, at, before)
    after = out.model or Model(conn)
    moved: list[list[str]] = []
    for f in after.copies_of(task_id):
        src = sources.get(f.document)
        target = data_root / "Tasks" / task_id / "Files" / f.name
        if f.from_capture == capture_id and not f.old and src is not None and not src.exists() and target.exists():
            moved.append([_rel(data_root, target), _rel(data_root, src)])
    return out, moved


def _live(m: Model, item: Item) -> Capture | None:
    """The item's capture while it's still an unfiled email; None once it's filed or discarded."""
    c = m.captures.get(item.capture or "")
    return c if c is not None and unfiled_page.is_unfiled_email(m, c) else None


def _open(m: Model, task_id: str | None) -> bool:
    t = m.tasks.get(task_id or "")
    return t is not None and t.state != "Closed" and not t.discarded


# ---- the at-once steps (decision 1216) ----
def apply_step(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, sort_id: int, pos: int, at: datetime) -> str:
    """One at-once email: a sure filing or a sure not-work, reading docs.db again first. Returns its state after: ``filed``,
    ``aside``, ``gone`` (filed or discarded meanwhile), or ``waiting`` (the step failed, or its task closed meanwhile)."""
    item = get_item(conn, sort_id, EMAIL, pos)
    if item is None or item.state != WAITING or not item.at_once:
        return item.state if item is not None else GONE
    sort = get_sort(conn, sort_id)
    m = Model(conn)
    c = _live(m, item)
    if c is None or sort is None:
        _set(conn, item, GONE, at)
        return GONE
    try:
        if item.not_work:
            edits.discard_capture(conn, data_root, fs, c.id, not_work_reason(sort), at)
            _set(conn, item, ASIDE, at)
        else:
            if not sort_file.takes(m, item.task, c.id):
                return WAITING  # its task closed (before the email was sent) or was discarded meanwhile: the review holds it
            _, moved = file_with_moves(conn, data_root, fs, c.id, item.task or "", at, m)
            _set(conn, item, FILED, at, moved=moved)
    except (edits.EditError, OSError) as e:
        log.warning("sort %s's step for an email failed: %s", sort_id, type(e).__name__)
        after = Model(conn).captures.get(c.id)
        if after is not None and after.filed_to == item.task:  # filed, with a write that failed after
            _set(conn, item, FILED, at)
        elif after is not None and after.discarded and item.not_work:
            _set(conn, item, ASIDE, at)
    return item.state


def apply_all(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, found: Found, at: datetime) -> None:
    """Every at-once step of a sort, one after the other, for a caller with no event loop (``sort-apply`` and the tests)."""
    for pos in found.steps:
        apply_step(conn, data_root, fs, found.sort, pos, at)


# ---- the batch Undo (decision 1219) ----
def can_undo_batch(conn: sqlite3.Connection, sort: Sort | None) -> int:
    """How many the batch Undo would undo: the sort's at-once filings and put-asides still standing, while it's the latest
    sort and not done; 0 otherwise. A sort that left nothing waiting when it came in isn't done until the owner has
    reviewed something of it, so its toast's Undo still works."""
    if sort is None or sort.failed:
        return 0
    last = latest(conn)
    if last is None or last.id != sort.id:
        return 0
    found = items_of(conn, sort.id)
    if is_done(found) and any(x.state in REVIEWED for x in found):
        return 0
    return sum(1 for x in found if x.state in (FILED, ASIDE))


def _refusal(e: Exception) -> str:
    from docrepo.file_edits import FileHeld

    return "its file is open in another program" if isinstance(e, FileHeld) and "open in another program" in str(e) else (
        "its file isn't where it was" if isinstance(e, FileHeld) else "it was changed since")


def undo_batch(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, sort_id: int, at: datetime) -> edits.Outcome:
    """Undo a sort's at-once filings and put-asides (decision 1219): each un-filed (``edits.unfile_capture``) or brought
    back, then ``waiting`` with its proposal, for the review. One refused stays as it was, and is counted."""
    sort = get_sort(conn, sort_id)
    if not can_undo_batch(conn, sort):
        raise edits.EditError("There's nothing of this sort to undo now.")
    undone, refused, problems = 0, [], []
    for x in items_of(conn, sort_id):
        if x.state not in (FILED, ASIDE) or not x.capture:
            continue
        try:
            if x.state == FILED:
                out = edits.unfile_capture(conn, data_root, fs, x.capture, x.filed_to or "", x.moved, at)
            else:
                out = edits.bring_back_capture(conn, data_root, fs, x.capture, at)
        except edits.EditError as e:
            refused.append(_refusal(e))
            log.info("sort %s: an email's undo was refused: %s", sort_id, type(e).__name__)
            continue
        problems += out.problems
        _set(conn, x, WAITING, at)
        undone += 1
    with transaction(conn):
        conn.execute("UPDATE sorts SET undone = ? WHERE id = ?", (stamp(at), sort_id))
    message = f"Undid {undone:,}: {'it waits' if undone == 1 else 'they wait'} for you in the review." if undone else "Nothing was undone."
    if refused:
        message += f" {len(refused):,} couldn't be undone: {'; '.join(dict.fromkeys(refused))}."
    return edits.Outcome(message, problems)


# ---- the review's emails (decision 1222) ----
def _waiting(conn: sqlite3.Connection, sort_id: int, pos: int, m: Model, at: datetime) -> tuple[Item, Capture]:
    """An email still waiting in the review, and its capture; one filed or discarded since is ``gone``, and refused."""
    item = get_item(conn, sort_id, EMAIL, pos)
    if item is None or item.state != WAITING:
        raise edits.EditError("That email isn't waiting any more.")
    c = _live(m, item)
    if c is None:
        _set(conn, item, GONE, at)
        raise edits.EditError(f"{item.capture} was filed or discarded since, so it's off the list.")
    return item, c


def accept(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, sort_id: int, pos: int, at: datetime) -> edits.Outcome:
    """Enter: the email's proposal, done (``accepted``): filed to its task; a new task made under its project and the email
    filed there; or put aside as not work."""
    m = Model(conn)
    item, c = _waiting(conn, sort_id, pos, m, at)
    if item.dropped:
        raise edits.EditError("The check dropped this one, so it has no proposal: type a task's name, or Delete to leave it.")
    if item.unplaced:
        raise edits.EditError("The sorter couldn't place this one, so it has no proposal: type a task's name, or Delete to leave it.")
    sort = get_sort(conn, sort_id)
    if item.not_work and sort is not None:
        out = edits.discard_capture(conn, data_root, fs, c.id, not_work_reason(sort), at)
        _set(conn, item, ACCEPTED, at)
        out.message = f"Put {c.id} aside as not work."
        return out
    if item.project:
        if not _open(m, item.project):
            raise edits.EditError(f"{_title(m, item.project)} isn't open any more: type a task's name instead.")
        made = tasks.create_task(conn, settings, title=_inert(item.new_task or "").strip() or "New task", at=at, created_by=c.id, parents=[item.project])
        out, moved = file_with_moves(conn, data_root, fs, c.id, made, at)
        _set(conn, item, ACCEPTED, at, made=made, moved=moved)
        return out
    if not sort_file.takes(m, item.task, c.id):
        raise edits.EditError(f"{_title(m, item.task)} isn't open any more: type a task's name instead.")
    out, moved = file_with_moves(conn, data_root, fs, c.id, item.task or "", at, m)
    _set(conn, item, ACCEPTED, at, moved=moved)
    return out


def file_to(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, sort_id: int, pos: int, task_id: str, at: datetime) -> edits.Outcome:
    """A task picked from the ``#`` list: the email filed there, ``changed`` (``accepted`` when it's the task proposed)."""
    m = Model(conn)
    item, c = _waiting(conn, sort_id, pos, m, at)
    if task_id not in m.tasks or m.task(task_id).discarded:
        raise edits.EditError(f"There's no task {task_id}.")
    out, moved = file_with_moves(conn, data_root, fs, c.id, task_id, at, m)
    same = item.proposed and not item.not_work and not item.project and item.task == task_id
    _set(conn, item, ACCEPTED if same else CHANGED, at, chosen=None if same else task_id, moved=moved)
    return out


def new_task_for(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, sort_id: int, pos: int, title: str,
                 parent: str, at: datetime) -> edits.Outcome:
    """The ``#`` list's last line, or a proposed new task's title retyped: a task named ``title`` made under ``parent`` and
    the email filed there, ``changed`` (``accepted`` when it's the new task as proposed)."""
    m = Model(conn)
    item, c = _waiting(conn, sort_id, pos, m, at)
    title = " ".join(title.split())
    if not title:
        raise edits.EditError("A new task needs a name.")
    if parent not in m.tasks or m.task(parent).discarded:
        raise edits.EditError(f"There's no task {parent}.")
    made = tasks.create_task(conn, settings, title=title, at=at, created_by=c.id, parents=[parent])
    out, moved = file_with_moves(conn, data_root, fs, c.id, made, at)
    same = bool(item.project) and item.project == parent and (item.new_task or "") == title
    _set(conn, item, ACCEPTED if same else CHANGED, at, chosen=None if same else made, made=made, moved=moved)
    return out


def leave(conn: sqlite3.Connection, sort_id: int, pos: int, at: datetime) -> edits.Outcome:
    """Delete: left unfiled, in the Unfiled view as now (``left``)."""
    item, c = _waiting(conn, sort_id, pos, Model(conn), at)
    _set(conn, item, LEFT, at)
    return edits.Outcome(f"Left {c.id} unfiled.")


def undo_review(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, sort_id: int, pos: int,
                at: datetime) -> edits.Outcome:
    """Ctrl+Z, or a done row's Undo (decision 1219): a filing un-filed, a put-aside brought back, a new task made for it
    discarded after its email's un-filed, a leave waiting again. The email waits again with its proposal."""
    item = get_item(conn, sort_id, EMAIL, pos)
    if item is None or item.state not in (ACCEPTED, CHANGED, LEFT):
        raise edits.EditError("There's nothing of that email's to undo.")
    out = edits.Outcome("")
    if item.state == LEFT:
        out.message = f"{item.capture} waits for you again."
    elif item.put_aside:
        out = edits.bring_back_capture(conn, data_root, fs, item.capture or "", at)
    else:
        out = edits.unfile_capture(conn, data_root, fs, item.capture or "", item.filed_to or "", item.moved, at)
        if item.made:
            gone = edits.discard_task(conn, data_root, fs, settings, item.made, UNDONE_TASK, at)
            out.problems += gone.problems
            out.model = None
    _set(conn, item, WAITING, at)
    return out


# ---- the review's decisions and tasks (decision 1222) ----
@dataclass(frozen=True)
class Choice:
    """A decision or task ticked to make, as the review has it: its words, its task, and for a task its Who (People's
    ID), its Due (ISO) and its kind, task or wait."""

    part: str
    pos: int
    words: str
    task: str
    who: str | None = None
    due: str = ""
    kind: str = "task"


@dataclass
class Made:
    """What Make made, for its Undo: each item's key, and what was made ("C…", "T…" or "W:41"); and each notes page a
    decision went on, as it was before and after, put back only while it's as Make left it (as release 5.242's Undo)."""

    made: list[tuple[str, int, str]] = field(default_factory=list)
    pages: dict[str, tuple[str, str]] = field(default_factory=dict)
    now: list[str] = field(default_factory=list)  # Now before a wait took its task off it (release 5.327, decision 1610)


#: An operator's start: ``@``, ``#`` or ``**`` at a line's start, after a space or after "(" (``items.scan``).
_OPERATOR = re.compile(r"(^|[\s(])(@|#|\*\*)")


def _inert(text: str) -> str:
    """A sorter's words made inert before they're saved as a capture's text: a word joiner (U+2060, unseen) before each
    ``@``, ``#`` or ``**`` that could start an operator, so the words make no item, person or field."""
    return _OPERATOR.sub(lambda m: m.group(1) + "\u2060" + m.group(2), text)


def sender_of(c: Capture) -> str:
    """A capture's first email's sender, by name ("Dana Reyes"), its address left out."""
    if not c.emails:
        return ""
    first = min(c.emails, key=lambda e: e.pos)
    return (first.sender or "").split("<")[0].strip().strip('"').strip()


def decision_text(m: Model, d: Choice, item: Item) -> str:
    """A decision's capture text (decision 1222): its ``**decision,`` line, then where it came from and the quote, as a
    list item under it, so it's part of the decision's own capture (the register's tooltip shows it). Read as one decision
    item, on its task."""
    c = m.captures.get(item.capture or "")
    sent = unfiled_page.sent_of(c) if c is not None and c.emails else ""
    try:
        day = day_words(datetime.fromisoformat(sent).date()) if sent else ""
    except ValueError:
        day = ""
    who = sender_of(c) if c is not None else ""
    by = item.proposal.get("by", "")
    by_person = item.proposal.get("by_person")
    if by_person and by_person in m.people:
        by = m.people[by_person].name
    source = f"From {who}'s email" if who else "From an email"
    source += f" of {day}" if day else ""
    source += f" ({item.capture})"
    source += f", by {by}" if by else ""
    quote = item.proposal.get("quote", "")
    words = " ".join(d.words.split())
    return f"**decision, {_inert(words)}\n- {_inert(source)}: “{_inert(quote)}”"


def make(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, sort_id: int, choices: Sequence[Choice],
         at: datetime) -> edits.Outcome:
    """Ctrl+Enter, or Make the N ticked (decision 1222): each decision a capture on its task (``save.save_capture``), each
    task a subtask (``tasks.create_task``), each wait a wait on its task (``waits.start``, with its follow-up the Due day
    as the task's Reminder, as Ask for an update sets one). Then the pages they touched are written once. ``made``."""
    from docrepo import save

    before = Model(conn)
    done = Made(now=current.stored(conn))
    touched: list[str] = []
    problems: list[str] = []
    todo: list[tuple[Choice, Item]] = []
    for ch in choices:  # every one checked before anything is made
        item = get_item(conn, sort_id, ch.part, ch.pos)
        if item is None or item.state != WAITING or item.part == EMAIL:
            continue
        if ch.task not in before.tasks or before.task(ch.task).discarded:
            raise edits.EditError(f"There's no task {ch.task}.")
        if not " ".join(ch.words.split()):
            raise edits.EditError("A decision or a task needs its words.")
        if ch.part == TASK and ch.kind == "wait" and not ch.who:
            raise edits.EditError(f"A wait needs someone it waits on: “{' '.join(ch.words.split())}” has no Who.")
        todo.append((ch, item))
    for ch, _ in todo:
        if ch.part == DECISION and ch.task not in done.pages:
            done.pages[ch.task] = (notes_page.get(conn, ch.task), "")
    for ch, item in todo:
        m = Model(conn)
        words = " ".join(ch.words.split())
        if ch.part == DECISION:
            draft = save.CaptureDraft(content=decision_text(m, ch, item), task=ch.task, types={"note"})
            r = save.save_capture(conn, data_root, fs, settings, draft, at)
            problems += r.problems
            made = next(iter(r.items), r.capture_id or "")  # the decision's own capture (a note on a task keeps none)
        elif ch.kind == "wait":
            day = date.fromisoformat(ch.due) if ch.due else None
            reminder = waits.reminder_for(m, ch.task, day)
            if reminder != m.task(ch.task).reminder:
                tasks.update_task(conn, settings, ch.task, at=at, via=VIA, reminder=reminder)
            wait = waits.start(conn, m, ch.task, at=waits.stamp_of(at), line=words, on=[ch.who], follow_up=day, via=VIA, capture=item.capture)
            made = f"W:{wait}"
        else:
            made = tasks.create_task(conn, settings, title=words, at=at, created_by=item.capture or VIA, parents=[ch.task],
                                     assignees=[ch.who] if ch.who else (), due=ch.due or None)
        changes = _changes(item, ch)
        _set(conn, item, MADE, at, chosen=json.dumps(changes, ensure_ascii=False) if changes else None, made=made)
        done.made.append((ch.part, ch.pos, made))
        touched += [ch.task, *([made] if made.startswith("T") else [])]
    done.pages = {t: (was, notes_page.get(conn, t)) for t, (was, _) in done.pages.items()}
    out = edits.Outcome("", problems)
    if done.made:
        edits.hand_back(out, edits.write_touched_pages(conn, data_root, fs, at, out.problems, list(dict.fromkeys(touched)), before))
    kinds = list(done.made)
    n_dec = sum(1 for p, _, _ in kinds if p == DECISION)
    n_wait = sum(1 for _, _, x in kinds if x.startswith("W:"))
    n_task = len(kinds) - n_dec - n_wait
    said = _listed([_n(n_dec, "decision") if n_dec else "", _n(n_task, "task") if n_task else "", _n(n_wait, "wait") if n_wait else ""])
    out.message = f"Made {said}." if said else "Nothing was made."
    out.undo = done
    log.info("sort %s: made %d", sort_id, len(done.made))
    return out


def _changes(item: Item, ch: Choice) -> dict[str, Any]:
    """What the owner changed before Make, against the proposal: its words, task, Who, Due and kind."""
    p = item.proposal
    words_key = "decision" if item.part == DECISION else "title"
    out: dict[str, Any] = {}
    if " ".join(ch.words.split()) != " ".join(str(p.get(words_key, "")).split()):
        out["words"] = ch.words
    if ch.task != p.get("task"):
        out["task"] = ch.task
    if item.part == TASK:
        if (ch.who or None) != (p.get("who_person") or None):
            out["who"] = ch.who
        if (ch.due or "") != (p.get("due") or ""):
            out["due"] = ch.due
        if ch.kind != p.get("kind", "task"):
            out["kind"] = ch.kind
    return out


def undo_make(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, sort_id: int, done: Made, at: datetime) -> edits.Outcome:
    """Make's Undo (decision 1219): decision captures discarded, tasks discarded, waits ended ("undone"); each waits again."""
    out = edits.Outcome("")
    back = []
    for task_id, (was, now) in done.pages.items():  # a decision's lines off its page, while it's as Make left it
        if was != now and notes_page.get(conn, task_id) == now:
            notes_page.put(conn, task_id, was, at, by_owner=True)
            back.append(task_id)
    search.index_pages(conn, back)
    for part, pos, made in reversed(done.made):
        item = get_item(conn, sort_id, part, pos)
        if made.startswith("W:"):
            _take_wait_back(conn, settings, int(made[2:]), at, done.now)
        elif made.startswith("C"):
            got = edits.discard_capture(conn, data_root, fs, made, UNDONE_TASK, at)
            out.problems += got.problems
        elif made.startswith("T"):
            got = edits.discard_task(conn, data_root, fs, settings, made, UNDONE_TASK, at)
            out.problems += got.problems
        if item is not None and item.state == MADE:
            _set(conn, item, WAITING, at)
    out.message = f"Undid what was made: {_n(len(done.made), 'proposal')} wait{'s' if len(done.made) == 1 else ''} again."
    return out


def _take_wait_back(conn: sqlite3.Connection, settings: Settings, wait_id: int, at: datetime, now: Sequence[str] = ()) -> None:
    """A wait Make made, taken back by its Undo: its rows go, the status log says it ended, and the task's Reminder is as
    the wait found it (``waits.end``'s rule). ``waits.ended_by`` has no "undone" to end it with, so it isn't kept."""
    m = Model(conn)
    w = next((x for x in m.waits if x.id == wait_id), None)
    if w is None or w.ended:
        return
    t = m.tasks.get(w.task)
    with transaction(conn):
        conn.execute("DELETE FROM wait_people WHERE wait = ?", (wait_id,))
        conn.execute("DELETE FROM waits WHERE id = ?", (wait_id,))
        current.restore(conn, now, [w.task])
        conn.execute("INSERT INTO status_log (task, at, field, from_value, to_value, via) VALUES (?, ?, ?, ?, ?, ?)",
                     (w.task, waits.stamp_of(at), waits.FIELD, ", ".join(m.person_name(p) for p in w.on), None, VIA))
    if t is not None and w.follow_up and t.reminder == w.follow_up:
        back = w.reminder_before if w.reminder_before and w.reminder_before > waits.stamp_of(at)[:10] else None
        tasks.update_task(conn, settings, w.task, at=at, via=VIA, reminder=back)


def decline(conn: sqlite3.Connection, sort_id: int, part: str, pos: int, at: datetime) -> edits.Outcome:
    """Delete on a decision or task: left, not made (counted on the Done screen as not made)."""
    item = get_item(conn, sort_id, part, pos)
    if item is None or item.state != WAITING or part == EMAIL:
        raise edits.EditError("That one isn't waiting any more.")
    _set(conn, item, LEFT, at)
    return edits.Outcome("Left it, not made.")


def undecline(conn: sqlite3.Connection, sort_id: int, part: str, pos: int, at: datetime) -> edits.Outcome:
    """Ctrl+Z after Delete on a decision or task: it waits again."""
    item = get_item(conn, sort_id, part, pos)
    if item is None or item.state != LEFT or part == EMAIL:
        raise edits.EditError("There's nothing of that one's to undo.")
    _set(conn, item, WAITING, at)
    return edits.Outcome("It waits again.")
