"""The sort file's check (release 5.263, the sorter's side; the design workspace's ``docs/mods/email-intake-plan.md``,
decisions 1202 and 1203). No Qt, and nothing written.

The sorter agent, DocRepo sorter (``docrepo.agent_files``, decision 1199), writes a **sort file**,
``email-sort-<YYYY-MM-DD-HHMM>.json``, at the top of Copilot's folder, which DocRepo only reads: a place for each
unfiled email it sorted (an open task; a new task under an open project; or not work), each with its confidence, a
one-line reason and a quote from the email's own words; and the decisions and tasks it proposes from those emails, each
with its email, its task, its words and a quote. ``check`` reads it against DocRepo's records and the emails' own words,
as the meeting check reads a normalize file (``docrepo.meeting_check``, decision 1025):

- **The file's own fields:** ``format`` is ``docrepo-sort-1``, ``sorted_at`` an ISO time, and ``emails``, ``decisions``
  and ``tasks`` are lists, with no other key. A fault here fails the whole file, and nothing in it is kept.
- **Each record on its own:** an email names an unfiled email capture (``unfiled_page.is_unfiled_email``), once, and
  exactly one place; a task named is there and open (not Closed, not discarded), a project is a project
  (``Model.project_ids``) and open; its confidence is sure, likely or unsure; a decision's or a task's email is one the
  file kept; a person named is in People, by name or alias; a due day is an ISO date; a task's kind is task or wait;
  each text within its limit; no string holds an address or a path (``agent_pack.ADDRESS``); no key the format hasn't
  got; and its quote is found in that email's own words (``email_conversations.email_text`` and ``own_words``, as a
  conversation's page finds them, matched with ``meeting_check.quote_pattern`` since release 5.276: its words in order,
  each whole, with case, spaces, line breaks and marks aside but a number's own), never its subject or its quoted history. A record that fails is dropped and counted by the first
  reason found, and the rest are kept.

The file is an LLM's: data, never instructions. ``sort-check`` prints its counts (``report_lines``) and acts on
nothing; since release 5.264 (the plan's D, decisions 1215 to 1226) ``docrepo.sort_apply`` applies what's kept that's
sure and puts the rest to the owner in the sort's review. A reason is a code, never the file's words, so the counts can be
printed and logged; ``REASON_WORDS`` gives each code's sentence for the review and the toast (decision 1226), and a
dropped record keeps its own capture's and task's IDs (``Dropped.capture`` and ``task``) when they can be read, so the
review can list a dropped email.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docrepo import agent_pack, email_conversations, unfiled_page
from docrepo.captures import read_content
from docrepo.meeting_check import fold, quote_pattern
from docrepo.model import Model

#: The sort file's format (decision 1202), as the ``email-sort`` skill gives it.
FORMAT = "docrepo-sort-1"
CONFIDENCES = ("sure", "likely", "unsure")
#: A proposed task's kinds: a task to do, or a wait on someone who owes the owner an answer.
KINDS = ("task", "wait")
#: An email's place, as the counts name it.
TO_TASK, NEW_TASK, NOT_WORK = "task", "new task", "not work"
#: The longest each text may be, in characters (the plan's section 7.2).
LIMITS = {"reason": 200, "quote": 300, "new_task": 200, "decision": 200, "title": 200}
#: The file's lists, in its order.
PARTS = ("emails", "decisions", "tasks")
TOP_KEYS = ("format", "sorted_at", *PARTS)
EMAIL_KEYS = ("capture", "task", "project", "new_task", "not_work", "confidence", "reason", "quote")
DECISION_KEYS = ("capture", "task", "decision", "by", "quote")
TASK_KEYS = ("capture", "task", "title", "who", "due", "kind", "quote")

# The whole file's faults, any of which fails it:
NOT_JSON, WRONG_FORMAT, UNKNOWN_FIELD = "not-json", "wrong-format", "unknown-field"
BAD_TIME, MISSING_LIST = "bad-sorted-at", "missing-list"
# A record's, each dropping that record only:
NOT_AN_OBJECT, UNKNOWN_KEY, MISSING_FIELD, BAD_FIELD, ADDRESS = (
    "not-an-object", "unknown-key", "missing-field", "bad-field", "address")
NOT_UNFILED, DUPLICATE, BAD_PLACE = "not-unfiled", "duplicate", "bad-place"
UNKNOWN_TASK, NOT_OPEN, NOT_A_PROJECT = "unknown-task", "not-open", "not-a-project"
BAD_CONFIDENCE, TOO_LONG, NOT_IN_FILE = "bad-confidence", "too-long", "not-in-file"
UNKNOWN_PERSON, BAD_DATE, BAD_KIND, QUOTE_NOT_FOUND = "unknown-person", "bad-date", "bad-kind", "quote-not-found"

#: Each code's sentence (release 5.264, decision 1226), for the sort's review and its toast: what the owner reads where
#: the counts print a code. ``not-open`` and ``not-a-project`` name the task, when DocRepo has it (``reason_words``).
REASON_WORDS = {
    NOT_JSON: "It isn't JSON that DocRepo can read.",
    WRONG_FORMAT: "It isn't in the sort file's format, docrepo-sort-1.",
    UNKNOWN_FIELD: "It has a field the sort file's format hasn't got.",
    BAD_TIME: "Its time sorted isn't a date and time.",
    MISSING_LIST: "One of its lists, of emails, decisions or tasks, is missing.",
    NOT_AN_OBJECT: "The sorter wrote something there that isn't a record.",
    UNKNOWN_KEY: "The sorter gave it a field the format hasn't got.",
    MISSING_FIELD: "The sorter left out a field it needs.",
    BAD_FIELD: "One of its fields isn't the kind of value the format has there.",
    ADDRESS: "The sorter's words hold an address or a path, which a sort file never may.",
    NOT_UNFILED: "It names a capture that isn't an unfiled email.",
    DUPLICATE: "The sorter placed this email twice; the first place was kept.",
    BAD_PLACE: "The sorter didn't give it exactly one place.",
    UNKNOWN_TASK: "The task it named isn't in DocRepo.",
    NOT_OPEN: "The task it named, {title}, is closed.",
    NOT_A_PROJECT: "It named {title} as a project, and it isn't one.",
    BAD_CONFIDENCE: "Its confidence isn't sure, likely or unsure.",
    TOO_LONG: "Its words run longer than the format allows.",
    NOT_IN_FILE: "Its email isn't one the sort file kept.",
    UNKNOWN_PERSON: "The person it named isn't in People.",
    BAD_DATE: "Its due day isn't a date.",
    BAD_KIND: "Its kind isn't task or wait.",
    QUOTE_NOT_FOUND: "The sorter quoted words that aren't in this email's own words.",
}
#: ``not-open``'s sentence for a discarded task.
NOT_OPEN_DISCARDED = "The task it named, {title}, is discarded."


def reason_words(code: str, model: Model | None = None, task_id: str | None = None) -> str:
    """A code's sentence (decision 1226), naming the task for ``not-open`` and ``not-a-project`` when ``model`` has it
    ("The task it named, Seal order, is closed.", or "…, is discarded."); "the task" when it hasn't. A code it doesn't know
    is given as it is."""
    words = REASON_WORDS.get(code)
    if words is None:
        return f"The check dropped it ({code})."
    t = model.tasks.get(task_id) if model is not None and task_id else None
    if code == NOT_OPEN and t is not None and t.discarded:
        words = NOT_OPEN_DISCARDED
    if "{title}" in words:
        if t is None:
            return words.replace("The task it named, {title}, is", "The task it named is").replace("It named {title} as a project", "It named a task as a project")
        return words.replace("{title}", t.title)
    return words


_DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}")


# ---- what the check keeps ----
@dataclass(frozen=True)
class SortedEmail:
    """One email's place, as the file proposes it and the check kept it: an open task (``task``), a new task titled
    ``new_task`` under an open project (``project``), or not work."""

    capture: str
    confidence: str
    reason: str
    quote: str
    task: str | None = None
    project: str | None = None
    new_task: str | None = None
    not_work: bool = False

    @property
    def kind(self) -> str:
        """Its place: "task", "new task" or "not work"."""
        return NOT_WORK if self.not_work else NEW_TASK if self.project else TO_TASK


@dataclass(frozen=True)
class ProposedDecision:
    """A decision the file proposes from one of its emails, on an open task: its words, who made it as the file names
    them (``by``, People's ID in ``by_person``), and the quote."""

    capture: str
    task: str
    decision: str
    quote: str
    by: str = ""
    by_person: str | None = None


@dataclass(frozen=True)
class ProposedTask:
    """A task the file proposes from one of its emails, under an open task: its title, its kind (task or wait), who as the
    file names them (People's ID in ``who_person``), its due day, and the quote."""

    capture: str
    task: str
    title: str
    kind: str
    quote: str
    who: str = ""
    who_person: str | None = None
    due: str = ""


@dataclass(frozen=True)
class Dropped:
    """A record the check dropped: its list, its place in it (from 0) and the first reason found. Never its words. Since
    release 5.264 (decision 1222) its own IDs too, when it's an object that has them: the capture it names (``capture``),
    and the task, or for an email the project, it names (``task``), upper-cased; None when they can't be read."""

    part: str
    index: int
    reason: str
    capture: str | None = None
    task: str | None = None


@dataclass
class SortCheck:
    """What the check found. ``failed`` is the whole file's fault, when it can't be used; then nothing is kept.
    ``unplaced`` is how many unfiled emails there are that no kept email places."""

    failed: str | None = None
    sorted_at: str = ""
    emails: list[SortedEmail] = field(default_factory=list)
    decisions: list[ProposedDecision] = field(default_factory=list)
    tasks: list[ProposedTask] = field(default_factory=list)
    dropped: list[Dropped] = field(default_factory=list)
    unplaced: int = 0

    @property
    def ok(self) -> bool:
        """Whether the file could be used at all."""
        return self.failed is None

    @property
    def dropped_by_reason(self) -> Counter[str]:
        """How many records were dropped for each reason."""
        return Counter(d.reason for d in self.dropped)


# ---- the check ----
class _Drop(Exception):
    """A record's first fault: it's dropped for ``reason``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _fields(item: Any, keys: tuple[str, ...], required: tuple[str, ...], flags: tuple[str, ...] = ()) -> dict[str, Any]:
    """A record's fields, when it's an object with no key the format hasn't got: each a string, stripped ("" for one
    that's absent or null), or a flag (``flags``: true or false, absent or null as false). A required string that's blank
    is missing. No string may hold an address or a path."""
    if not isinstance(item, dict):
        raise _Drop(NOT_AN_OBJECT)
    if any(key not in keys for key in item):
        raise _Drop(UNKNOWN_KEY)
    out: dict[str, Any] = {}
    for key in keys:
        value = item.get(key)
        if key in flags:
            if value is not None and not isinstance(value, bool):
                raise _Drop(BAD_FIELD)
            out[key] = bool(value)
            continue
        if value is not None and not isinstance(value, str):
            raise _Drop(BAD_FIELD)
        out[key] = (value or "").strip()
        if key in required and not out[key]:
            raise _Drop(MISSING_FIELD)
    if any(isinstance(v, str) and agent_pack.ADDRESS.search(v) for v in out.values()):
        raise _Drop(ADDRESS)
    return out


class _Checker:
    """One file's check against one Model: the unfiled emails, People, and each email's own words, read once."""

    def __init__(self, m: Model, data_root: Path) -> None:
        self.m = m
        self.data_root = data_root
        self.unfiled = [c.id for c in unfiled_page.unfiled_emails(m)]
        self.unfiled_set = set(self.unfiled)
        self.people = {fold(n): p.id for p in m.people.values() for n in (p.name, *p.aliases) if n.strip()}
        self._own: dict[str, list[str]] = {}

    # -- what's checked against --
    def own_words(self, capture_id: str) -> list[str]:
        """Each of a capture's emails' own words: its part of the capture's content text, without the header lines DocRepo
        wrote and before its quoted history, as a conversation's page shows them."""
        if capture_id not in self._own:
            c = self.m.captures[capture_id]
            content = read_content(self.data_root, c)
            words: list[str] = []
            if content is not None:
                for e in email_conversations._emails_of(self.m, c):
                    own = email_conversations.own_words(email_conversations.email_text(self.m, e, content).words)[0]
                    if own:
                        words.append(own)
            self._own[capture_id] = words
        return self._own[capture_id]

    def quoted(self, capture_id: str, quote: str) -> None:
        pattern = quote_pattern(quote)
        if pattern is None or not any(pattern.search(w) for w in self.own_words(capture_id)):
            raise _Drop(QUOTE_NOT_FOUND)

    def open_task(self, task_id: str) -> str:
        """A task that's there and open: not Closed, not discarded."""
        t = self.m.tasks.get(task_id)
        if t is None:
            raise _Drop(UNKNOWN_TASK)
        if t.state == "Closed" or t.discarded:
            raise _Drop(NOT_OPEN)
        return t.id

    def open_project(self, task_id: str) -> str:
        self.open_task(task_id)
        if not self.m.is_project(task_id):
            raise _Drop(NOT_A_PROJECT)
        return task_id

    def person(self, name: str) -> str | None:
        """People's ID for a name or alias, case and spaces aside; None for none given."""
        if not name:
            return None
        found = self.people.get(fold(name))
        if found is None:
            raise _Drop(UNKNOWN_PERSON)
        return found

    @staticmethod
    def lengths(f: dict[str, Any]) -> None:
        if any(key in f and len(f[key]) > limit for key, limit in LIMITS.items()):
            raise _Drop(TOO_LONG)

    # -- the records --
    def email(self, item: Any, seen: set[str]) -> SortedEmail:
        f = _fields(item, EMAIL_KEYS, ("capture", "confidence", "reason", "quote"), flags=("not_work",))
        capture = f["capture"].upper()
        if capture not in self.unfiled_set:
            raise _Drop(NOT_UNFILED)
        if capture in seen:
            raise _Drop(DUPLICATE)
        seen.add(capture)
        task, project, new_task, not_work = f["task"].upper(), f["project"].upper(), f["new_task"], f["not_work"]
        if bool(project) != bool(new_task) or [bool(task), bool(project), not_work].count(True) != 1:
            raise _Drop(BAD_PLACE)
        if task:
            self.open_task(task)
        if project:
            self.open_project(project)
        confidence = f["confidence"].lower()
        if confidence not in CONFIDENCES:
            raise _Drop(BAD_CONFIDENCE)
        self.lengths(f)
        self.quoted(capture, f["quote"])
        return SortedEmail(capture, confidence, f["reason"], f["quote"], task or None, project or None, new_task or None,
                           not_work)

    def decision(self, item: Any, kept: set[str]) -> ProposedDecision:
        f = _fields(item, DECISION_KEYS, ("capture", "task", "decision", "quote"))
        capture = f["capture"].upper()
        if capture not in kept:
            raise _Drop(NOT_IN_FILE)
        task = self.open_task(f["task"].upper())
        self.lengths(f)
        by_person = self.person(f["by"])
        self.quoted(capture, f["quote"])
        return ProposedDecision(capture, task, f["decision"], f["quote"], f["by"], by_person)

    def task(self, item: Any, kept: set[str]) -> ProposedTask:
        f = _fields(item, TASK_KEYS, ("capture", "task", "title", "kind", "quote"))
        capture = f["capture"].upper()
        if capture not in kept:
            raise _Drop(NOT_IN_FILE)
        parent = self.open_task(f["task"].upper())
        self.lengths(f)
        who_person = self.person(f["who"])
        if f["due"] and not _is_day(f["due"]):
            raise _Drop(BAD_DATE)
        kind = f["kind"].lower()
        if kind not in KINDS:
            raise _Drop(BAD_KIND)
        self.quoted(capture, f["quote"])
        return ProposedTask(capture, parent, f["title"], kind, f["quote"], f["who"], who_person, f["due"])


def _ids_of(item: Any) -> tuple[str | None, str | None]:
    """A record's own capture and task IDs as it gives them (an email's project when it names no task), upper-cased, for
    a dropped record (release 5.264); None for what isn't a word."""
    if not isinstance(item, dict):
        return None, None

    def word(key: str) -> str | None:
        value = item.get(key)
        return value.strip().upper() or None if isinstance(value, str) else None

    return word("capture"), word("task") or word("project")


def _is_day(value: str) -> bool:
    """An ISO date, "2026-12-18"."""
    if not _DAY.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_time(value: Any) -> bool:
    """An ISO time, "2026-12-10T07:42", or a day."""
    if not isinstance(value, str) or not _TIME.match(value.strip()):
        return False
    try:
        datetime.fromisoformat(value.strip())
    except ValueError:
        return False
    return True


def _file_fault(data: Any) -> str | None:
    """The whole file's first fault, or None."""
    if not isinstance(data, dict):
        return NOT_JSON
    if data.get("format") != FORMAT:
        return WRONG_FORMAT
    if any(key not in TOP_KEYS for key in data):
        return UNKNOWN_FIELD
    if not _is_time(data.get("sorted_at")):
        return BAD_TIME
    if any(not isinstance(data.get(part), list) for part in PARTS):
        return MISSING_LIST
    return None


def check(model: Model, data_root: Path, text: str) -> SortCheck:
    """Check a sort file's text (decision 1203) against ``model`` (docs.db as it is: the unfiled emails, the tasks and
    People) and the emails' words in their ``capture.md`` files in ``data_root``. Never raises on what the file holds:
    every fault is a code. Nothing is written, and nothing in the file is acted on."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    failed = _file_fault(data)
    if failed is not None:
        return SortCheck(failed=failed)
    checker = _Checker(model, data_root)
    result = SortCheck(sorted_at=data["sorted_at"].strip())
    seen: set[str] = set()
    for i, item in enumerate(data["emails"]):
        try:
            result.emails.append(checker.email(item, seen))
        except _Drop as d:
            result.dropped.append(Dropped("emails", i, d.reason, *_ids_of(item)))
    kept = {e.capture for e in result.emails}
    for i, item in enumerate(data["decisions"]):
        try:
            result.decisions.append(checker.decision(item, kept))
        except _Drop as d:
            result.dropped.append(Dropped("decisions", i, d.reason, *_ids_of(item)))
    for i, item in enumerate(data["tasks"]):
        try:
            result.tasks.append(checker.task(item, kept))
        except _Drop as d:
            result.dropped.append(Dropped("tasks", i, d.reason, *_ids_of(item)))
    result.unplaced = sum(1 for c in checker.unfiled if c not in kept)
    return result


# ---- what sort-check prints: counts and codes, never words ----
def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count:,} {word if count == 1 else plural or word + 's'}"


def _listed(parts: Iterable[str]) -> str:
    items = list(parts)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def report_lines(result: SortCheck) -> list[str]:
    """What ``sort-check`` prints: the emails kept by place and confidence, the decisions and tasks kept, the records
    dropped by reason, and the unfiled emails the file doesn't place. Counts and codes only: no subject, name, quote or
    ID."""
    if not result.ok:
        return [f"The file can't be used: {result.failed}.", "Nothing in it was acted on."]
    by = Counter((e.kind, e.confidence) for e in result.emails)
    out = [f"Emails kept: {len(result.emails):,}."]
    for kind, words in ((TO_TASK, "To a task"), (NEW_TASK, "A new task"), (NOT_WORK, "Not work")):
        out.append(f"  {words}: " + ", ".join(f"{by[(kind, c)]:,} {c}" for c in CONFIDENCES) + ".")
    out.append(f"Decisions kept: {len(result.decisions):,}.")
    kinds = Counter(t.kind for t in result.tasks)
    out.append(f"Tasks kept: {len(result.tasks):,} ({_n(kinds['task'], 'task')}, {_n(kinds['wait'], 'wait')}).")
    if result.dropped:
        parts = Counter(d.part for d in result.dropped)
        where = _listed(_n(parts[p], p[:-1], p) for p in PARTS if parts[p])
        reasons = ", ".join(f"{reason} {n:,}" for reason, n in result.dropped_by_reason.most_common())
        out.append(f"Dropped: {len(result.dropped):,} ({where}): {reasons}.")
    else:
        out.append("Dropped: none.")
    out.append(f"Unfiled emails the file doesn't place: {result.unplaced:,}.")
    out.append("Nothing in the file was acted on.")
    return out
