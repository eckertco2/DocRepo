"""Drafts asked for from a meeting's follow-up tasks, read back, checked, and followed to the end (release 5.300, the design
workspace's ``docs/mods/meeting-emails-plan.md``: RQ1 to RQ13, decisions 1461 to 1473, and PO4 and PO6; since release 5.315
its ``docs/mods/meeting-workspace-build-plan.md``, decisions 1523 to 1533). No Qt. ``meeting_runs`` holds the cards these are
asked from and what each run file says; nothing here writes but ``app_state`` and the record of an email opened in
``Imports``.

**A task's file** is ``<task ID>-email.json`` at the top of Copilot's folder, with exactly one thing in it:

- **a request** (RQ1), kind ``request``: an email with ``task``, ``attach`` (document IDs from the files offered),
  ``progress`` (the line the owner could log, and PO6's state: Waiting on a reply, or Closed for an email that only tells)
  and ``sources`` (what it drew on, shown to the owner and never sent; PO4);
- **a document** (release 5.315, decision 1524), kind ``document``: ``title``, ``words``, ``task`` and ``sources``. It goes to
  nobody, so it has no ``to``, ``cc``, ``attach`` or ``progress``.

**The check** (RQ3, PO4): ``check_request`` splits by kind. It stops a file on 5.299's codes, and on ``not-asked`` (a task no
run asked for, a file naming another task, or the other kind than was asked), ``task-gone`` (closed or discarded since) and
``not-offered`` (anyone in To or Cc but the task's owner, the meeting's attendees and, since release 5.321, whoever the owner
picked on the card when it was asked for). A path in what it used stops it too.
It warns of ``not-the-owner``, ``not-who-you-picked``, ``unknown-file`` (dropped) and ``progress-long`` (dropped), as well as
5.299's warnings. DocRepo can't enforce what Copilot reads; this is what it does enforce: who a draft can go to, that it
holds no address and no path, and that it answers what was asked.

**Where one stands** (``Request``) is read from the files and the database each time: waiting for its draft, its draft in,
opened in Outlook as a T-mail of kind ``new`` on its task, then sent and filed. That last is read back from the database: the
T-mail captured, or taken over by Log progress as kind ``progress`` (release 5.296), or an Update on the task since it was
opened, so a restart keeps it. Since release 5.311 (decision 1501) a request found later by the Log progress hotkey is
known by what was kept as it was opened (``found_request``), and Enter may send it under the same test (``may_send``). What
the owner did with a draft (opened, saved to the task, set aside), and the T-mail it was opened as, are kept in
``app_state`` by its task (``REQ_DONE_KEY``), each opened one in ``Imports`` too.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from docrepo import (mail_words, markup, meeting_email, meeting_file, meeting_pack, meeting_record, notes_page, opener, overview,
                     progress, tree_files)
from docrepo.config import Settings
from docrepo.dates import stamp
from docrepo.db import get_state, set_state
from docrepo.meeting_check import (ADDRESS, BAD_FIELD, MISSING_FIELD, NOT_JSON, UNKNOWN_FIELD, UNKNOWN_PERSON, WRONG_FORMAT,
                                   WRONG_MEETING, Finding)
from docrepo.meeting_email import (CITATION_LEFT, GAP_LEFT, ID_IN_WORDS, MARKUP, NO_ADDRESS, NO_RECIPIENT, NOT_ASKED,
                                   NOT_OFFERED, OLD_ASK, SPEAKER_LABEL, SUBJECT_BLANK, SUBJECT_LONG, WORDS_BLANK, WORDS_LONG,
                                   Ask, Done, Email, EmailReport, PackOut, Round, Written)
from docrepo.meeting_pack import PackError
from docrepo.model import Model, Person
from docrepo.sort_apply import _OPERATOR, _inert

log = logging.getLogger(__name__)

#: A request's kind, and its fields (RQ1, PO4, PO6): no ``parameters``, which are the summary's.
REQUEST = "request"
REQUEST_FIELDS = ("kind", "to", "cc", "subject", "words", "task", "attach", "progress", "sources")
PROGRESS_FIELDS = ("line", "state")
#: A document's (release 5.315, decision 1524): it goes to nobody.
DOCUMENT = "document"
DOCUMENT_FIELDS = ("kind", "title", "words", "task", "sources")
#: PO6's states, as the file writes them, and the Log progress state each opens on.
ASKS, TELLS = "Waiting on a reply", "Closed"
STATES = {ASKS: progress.WAITING, TELLS: progress.CLOSED}
#: Log progress's line at most (RQ1); the sources at most, and each at most.
MAX_LINE, MAX_SOURCES, MAX_SOURCE = 120, 20, 300
#: What a run file quotes at most (PO4): a turn's words, an email's newest words and a task's update, each in characters; the
#: turns a follow-up cites; the files offered.
QUOTE_CHARS, MAX_TURNS, MAX_FILES = 1500, 8, 30
#: Past this, in all, the window says Outlook or the mail server may refuse the email (RQ4): 20 MB.
TOO_BIG = 20 * 1024 * 1024
TOO_BIG_WORDS = "Outlook or the mail server may refuse an email this big."

#: The request's own codes (RQ3).
TASK_GONE, NOT_THE_OWNER, UNKNOWN_FILE, PROGRESS_LONG = "task-gone", "not-the-owner", "unknown-file", "progress-long"
NOT_PICKED, TITLE_BLANK, TITLE_LONG = "not-who-you-picked", "title-blank", "title-long"
WORDS = {
    **meeting_email.WORDS,
    NOT_ASKED: "The file isn't what was asked for this task, or holds more than one thing.",
    TASK_GONE: "Its task is closed or discarded since it was asked.",
    NOT_OFFERED: "Its To or Cc names someone who isn't the task's owner, wasn't at the meeting and isn't who you picked, so none of it "
                 "is shown.",
    NOT_THE_OWNER: "Its To doesn't hold the task's owner.",
    NOT_PICKED: "It isn't to the person you picked, and them alone.",
    TITLE_BLANK: "Its title is blank.",
    TITLE_LONG: "Its title is longer than one line of 200 characters.",
    UNKNOWN_FILE: "It names a file to attach that wasn't offered: left unticked.",
    PROGRESS_LONG: "Its line for Log progress is over 120 characters: left out.",
}

#: ``app_state``'s key for what the owner did with a request, by its task.
REQ_DONE_KEY = "meeting-request-done:"
#: What a request opened is kept as in ``Imports``: ``<date time> T000460 request opened.json``.
OPENED = "request opened"
OPENED_FORMAT = "docrepo-meeting-request-opened-1"
#: What Outlook's steps and the log call it.
WHAT = "Request"
#: A request's draft naming an ask DocRepo didn't make, on its card while it waits.
STALE_WORDS = "meeting-email's file names an ask DocRepo didn't make: waiting for one written for this run."
#: An agent action's answer file (release 5.318, ``docrepo/task_action.py``, decision 1556): its format, and why a request or a
#: card waits past one. A task with both shares the one file's name, and each reads only its own format.
ACTION_FORMAT = meeting_email.ACTION_FORMAT
#: Where an agent action is kept in ``app_state``, by its task (``task_action.STATE_KEY``).
ACTION_STATE_KEY = "task-action:"
ACTION_WORDS = "The file in Copilot's folder is this task's agent action's draft: waiting for one written for this run."

#: Where a request stands (RQ10): ticked and no run has asked for it yet; asked and waiting for its draft;
#: its draft can't be used; ready to read; opened in Outlook and not sent; sent and filed; a document saved to the task; set
#: aside; its task discarded or closed before any of these (finished: nothing to send).
TICKED, WAITING, STOPPED, READY, OPENED_STATE, LOGGED, SAVED, ASIDE = (
    "ticked", "waiting", "stopped", "ready", "opened", "logged", "saved", "aside")
GONE = TASK_GONE

_SAID_IN = re.compile(r"^Said in:\s*(.+)$", re.M)
_TURN = re.compile(r"\bT\d+\b", re.I)
#: A path inside the data root in a source ("Tasks/T000300/Task.md"), which ``agent_pack.ADDRESS`` doesn't know: folders and a
#: slash, then a file's name and extension. "and/or" is words.
_PATH = re.compile(r"[\w.-]+[\\/](?:[\w .-]+[\\/])*[\w .-]*\.[A-Za-z]\w{1,4}\b")


def _one(text: object) -> str:
    return " ".join(str(text or "").split())


def _cut(text: str, limit: int = QUOTE_CHARS) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _text(value: object) -> bool:
    return isinstance(value, str)


# ---- the follow-ups a settled file made (PO1) ----
@dataclass(frozen=True)
class FollowUp:
    """A follow-up task the settled file made: its task, title, owner (a People ID, or None), due, Under task, whether
    it's the owner's own (``settings.me``: "yours to do", unticked at the ask), whether it's open, its item capture (its
    From the meeting block's key), the settled rows it came from, their words as made, the turns they cite, and whether
    the owner added it at Settle (PO7)."""

    task: str
    title: str
    owner: str | None
    due: str
    under: str | None
    mine: bool
    open: bool
    capture: str
    rows: tuple[str, ...]
    words: str
    cites: tuple[str, ...]
    added: bool


def _row_cites(row: Mapping[str, Any]) -> list[str]:
    item = row.get("item") if isinstance(row.get("item"), dict) else {}
    changes = row.get("changes") if isinstance(row.get("changes"), dict) else {}
    cites = [str(c).upper() for c in item.get("cites") or () if isinstance(c, str)]
    for background in (changes.get("background"), item.get("background")):
        if isinstance(background, str):
            cites += meeting_file.cites_of(background)[1]
            break
    return cites


def follow_ups(model: Model, data: Mapping[str, Any], me: str | None) -> list[FollowUp]:
    """Every follow-up task the settled file made, in the file's order (a merge once, where its first row is), the
    owner's own among them; a task gone (discarded) left out, a closed one kept (``open`` False)."""
    rows = [r for r in data.get("rows") or () if isinstance(r, dict)]
    by_id = {r.get("id"): r for r in rows}
    merged = {g.get("id"): g for g in data.get("merges") or () if isinstance(g, dict) and g.get("choice") == meeting_file.ACCEPTED}
    out: list[FollowUp] = []
    seen: set[str] = set()

    def add(made: Mapping[str, Any], ids: list[str], words: str, cites: list[str], added: bool) -> None:
        task_id = str(made.get("task") or "")
        t = model.tasks.get(task_id)
        if t is None or t.discarded or task_id in seen:
            return
        seen.add(task_id)
        owner = t.assignees[0] if t.assignees else (t.leads[0] if t.leads else None)
        under = str(made.get("under") or "") or None
        out.append(FollowUp(task_id, _one(t.title), owner, t.due or "", under if under in model.tasks else None,
                            bool(me) and owner == me, t.state != "Closed", str(made.get("capture") or ""), tuple(ids), words,
                            tuple(dict.fromkeys(cites)), added))

    for r in rows:
        made = r.get("made") if isinstance(r.get("made"), dict) else {}
        if r.get("choice") == meeting_file.MERGED:
            g = merged.pop(r.get("into"), None)
            if g is not None and isinstance(g.get("made"), dict) and g["made"].get("task"):
                ids = [str(x) for x in g.get("rows") or () if isinstance(x, str)]
                cites = [c for x in ids if isinstance(by_id.get(x), dict) for c in _row_cites(by_id[x])]
                changes = g.get("changes") if isinstance(g.get("changes"), dict) else {}
                words = _one(changes.get("text")) or meeting_email._row_words(r)
                add(g["made"], ids, words, cites, False)
            continue
        if r.get("kind") == "follow-up" and r.get("choice") == meeting_file.ACCEPTED and made.get("task"):
            add(made, [str(r.get("id"))], meeting_email._row_words(r), _row_cites(r), r.get("added") == meeting_file.OWNER)
    return out


# ---- what the ask quotes for each request (RQ2, PO4) ----
@dataclass(frozen=True)
class Offered:
    """A file a request may attach (RQ4): its document ID, name, kind, size in bytes, and where it is."""

    doc: str
    name: str
    kind: str
    size: int
    path: str


def block_text(page: str, capture_id: str) -> str:
    """A follow-up's From the meeting block as its notes page holds it now, the owner's edits included, as plain text:
    its lines after the lead line. "" when it isn't there."""
    if not capture_id:
        return ""
    found = notes_page.moved_block(page, capture_id)
    if found is None:
        return ""
    lines = page.split("\n")[found[0] + 1:found[1]]
    return markup.to_plain("\n".join(lines)).strip()


def cited_turns(block: str, f: FollowUp) -> list[str]:
    """The turns a follow-up's background cites: its block's Said in line, else the settled rows' citations; ``N`` (the
    notes) left out, as the notes are the owner's."""
    m = _SAID_IN.search(block or "")
    found = [x.upper() for x in _TURN.findall(m.group(1))] if m else [c for c in f.cites if c != "N"]
    return list(dict.fromkeys(found))


def files_for(model: Model, data_root: Path, task_ids: Sequence[str], only: Collection[str] | None = None) -> list[Offered]:
    """The files a request may attach (RQ4): each task's own saved and linked files (not its subtasks'), each once, that
    are there and ``opener.openable`` allows: no folder, link or email. At most ``MAX_FILES``.
    ``only``: these documents, whichever are there."""
    out: list[Offered] = []
    seen: set[str] = set()
    for tid in dict.fromkeys(t for t in task_ids if t and t in model.tasks):
        for r in overview.build(model, data_root, tid, {}, kinds=("file",)):
            if r.kind != "file" or r.task != tid or r.id in seen or (only is not None and r.id not in only) or r.type in ("link", "folder") \
                    or r.source not in ("Saved file", "Linked file"):
                continue
            path = r.copy or r.path
            if not path or not opener.openable(path):
                continue
            try:
                p = Path(path)
                if not p.is_file():
                    continue
                size = p.stat().st_size
            except OSError:
                continue
            seen.add(r.id)
            out.append(Offered(r.id, r.title, r.type, size, str(p)))
            if len(out) >= MAX_FILES:
                return out
    return out


def offered_people(model: Model, meeting_id: str, f: FollowUp) -> list[str]:
    """Whom a request may go to with nobody picked (PO4): the task's owner and the meeting's attendees People has. A card's may
    go to whoever the owner picked on it too (``meeting_runs.may_go_to``, decision 1581)."""
    t = model.tasks.get(meeting_id)
    who: list[str] = [f.owner] if f.owner else []
    if t is not None:
        found, _ = meeting_pack.attendees(model, t, model.pages.get(meeting_id, ""))
        who += [a.person for a in found if a.person]
    return [p for p in dict.fromkeys(who) if p in model.people]


# ---- the agent's file (RQ1, RQ3) ----
def request_path(copilot_folder: str | Path, task_id: str) -> Path:
    """Where meeting-email writes a request: ``<Copilot's folder>\\<task ID>-email.json``."""
    return Path(copilot_folder) / f"{task_id}-email.json"


@dataclass
class RequestEmail(Email):
    """A request as read (RQ1): 5.299's fields, and its task, the files it would attach, Log progress's line and state,
    and its sources."""

    task: str = ""
    attach: list[str] = field(default_factory=list)
    line: str = ""
    state: str = ASKS
    sources: list[str] = field(default_factory=list)


@dataclass
class DocumentDraft(Email):
    """A document as read (release 5.315, decision 1524): its title is ``subject``, its words the few marks' too, and what it
    drew on."""

    task: str = ""
    sources: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RequestContext:
    """What a task's file is checked against: the meeting, the task it's for, People, whether the task is open, its owner,
    whom it may go to, and the files it may attach; since release 5.315 the kind asked for, and who the owner picked to send
    it to (None for one asked for before then: the task's owner)."""

    meeting: str
    task: str
    people: Mapping[str, Person]
    open: bool
    owner: str | None
    offered: frozenset[str]
    files: frozenset[str]
    kind: str = REQUEST
    picked: str | None = None


def context(model: Model, data_root: Path, meeting_id: str, f: FollowUp) -> RequestContext:
    files = files_for(model, data_root, [f.task, f.under or "", meeting_id])
    t = model.tasks.get(f.task)
    return RequestContext(meeting_id, f.task, model.people, t is not None and not t.discarded and t.state != "Closed",
                          f.owner, frozenset(offered_people(model, meeting_id, f)), frozenset(x.doc for x in files))


def check_request(text: str, ctx: RequestContext, rnd: Round | None) -> EmailReport:
    """A task's file checked (RQ3), a request or a document by its kind: against its format, the run that asked for its task,
    People, whom it may go to and the files offered; counts and codes only, never its words."""
    r = EmailReport(ctx.meeting)

    def stop(kind: str, where: str = "file") -> EmailReport:
        r.problems.append(Finding(kind, where))
        r.stopped = True
        return r

    try:
        data = json.loads(text.lstrip("﻿"))
    except (ValueError, RecursionError):
        return stop(NOT_JSON)
    if not isinstance(data, dict):
        return stop(NOT_JSON)
    if data.get("format") not in meeting_email.FORMATS:
        return stop(WRONG_FORMAT)
    for k in meeting_email.TOP_FIELDS:
        if k not in data:
            r.problems.append(Finding(MISSING_FIELD, f"file.{k}"))
    for k in data:
        if k not in meeting_email.TOP_FIELDS:
            r.problems.append(Finding(UNKNOWN_FIELD, f"file.{k}"))
    if r.problems:
        r.stopped = True
        return r
    if not _text(data["meeting"]) or data["meeting"].strip().upper() != ctx.meeting.upper():
        return stop(WRONG_MEETING)
    r.asked = data["asked"] if _text(data["asked"]) else ""
    emails = data["emails"]
    if not isinstance(emails, list) or not emails or not all(isinstance(e, dict) for e in emails):
        return stop(BAD_FIELD, "file.emails")
    if len(emails) > 1:
        return stop(NOT_ASKED)
    e = emails[0]
    where = "emails[0]"
    fields = DOCUMENT_FIELDS if e.get("kind") == DOCUMENT and data["format"] == meeting_email.FORMAT else REQUEST_FIELDS
    for k in fields:
        if k not in e:
            r.problems.append(Finding(MISSING_FIELD, f"{where}.{k}"))
    for k in e:
        if k not in fields:
            r.problems.append(Finding(UNKNOWN_FIELD, f"{where}.{k}"))
    prog = e.get("progress")
    if isinstance(prog, dict) and fields is REQUEST_FIELDS:
        r.problems += [Finding(MISSING_FIELD, f"{where}.progress.{k}") for k in PROGRESS_FIELDS if k not in prog]
        r.problems += [Finding(UNKNOWN_FIELD, f"{where}.progress.{k}") for k in prog if k not in PROGRESS_FIELDS]
    if r.problems:
        r.stopped = True
        return r
    if e.get("kind") != ctx.kind or rnd is None or not _text(e.get("task")) or e["task"].strip().upper() != ctx.task.upper():
        return stop(NOT_ASKED)
    if r.asked != rnd.digest:
        r.warnings.append(Finding(OLD_ASK, "file"))
    formatted = data["format"] in meeting_email.FORMATTED
    r.emails.append(_check_document(r, e, ctx) if ctx.kind == DOCUMENT else _check_one(r, e, ctx, formatted))
    return r


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def _sources_ok(value: object) -> bool:
    return _strings(value) and len(value) <= MAX_SOURCES and all(len(s) <= MAX_SOURCE for s in value)


def _placed(text: str) -> bool:
    """An address of any kind, or a path in the data root."""
    return bool(meeting_email._address(text) or _PATH.search(text))


def _names_an_id(text: str, people: Mapping[str, Person]) -> bool:
    return bool(meeting_email._TASK_OR_TURN.search(text) or meeting_email._ITEM.search(text)
                or any(m.group(0) in people for m in meeting_email._PERSON.finditer(text)))


def _check_document(r: EmailReport, e: Mapping[str, Any], ctx: RequestContext) -> DocumentDraft:
    """A document's title, words and sources, as a request's are checked."""
    where = "emails[0]"
    if not (_text(e.get("title")) and _text(e.get("words")) and _sources_ok(e.get("sources"))):
        r.problems.append(Finding(BAD_FIELD, where))
        return DocumentDraft(DOCUMENT, ok=False, task=ctx.task)
    title, words, sources = e["title"], e["words"], [_one(s) for s in e["sources"]]
    seen = meeting_email.read_as(words, True)
    problems: list[str] = []
    if not ctx.open:
        problems.append(TASK_GONE)
    if any(meeting_email._address(x) for x in (title, seen)) or any(_placed(x) for x in sources):
        problems.append(ADDRESS)
    if not title.strip():
        problems.append(TITLE_BLANK)
    elif len(title) > meeting_email.MAX_SUBJECT or len(title.strip().splitlines()) > 1:
        problems.append(TITLE_LONG)
    if not mail_words.plain(words).strip():
        problems.append(WORDS_BLANK)
    elif len(words) > meeting_email.MAX_WORDS:
        problems.append(WORDS_LONG)
    if meeting_email._CITATION.search(seen) or meeting_email._CITATION.search(title):
        problems.append(CITATION_LEFT)
    for kind in problems:
        r.problems.append(Finding(kind, where))
    if problems:  # kept with none of its words
        return DocumentDraft(DOCUMENT, ok=False, task=ctx.task)
    both = f"{title}\n{seen}"
    found = ((ID_IN_WORDS, _names_an_id(both, ctx.people)), (SPEAKER_LABEL, meeting_email._SPEAKER.search(both)),
             (MARKUP, meeting_email._MARKUP.search(words)), (GAP_LEFT, meeting_email._GAP.search(both)))
    r.warnings += [Finding(kind, where) for kind, on in found if on]
    return DocumentDraft(DOCUMENT, subject=title.strip(), words=words, task=ctx.task, sources=sources, formatted=True)


def _check_one(r: EmailReport, e: Mapping[str, Any], ctx: RequestContext, formatted: bool) -> RequestEmail:
    where = "emails[0]"
    prog = e.get("progress")
    typed = (_strings(e.get("to")) and _strings(e.get("cc")) and _text(e.get("subject")) and _text(e.get("words"))
             and _strings(e.get("attach")) and _sources_ok(e.get("sources")) and isinstance(prog, dict)
             and _text(prog.get("line")) and _text(prog.get("state")) and prog["state"] in STATES)
    if not typed:
        r.problems.append(Finding(BAD_FIELD, where))
        return RequestEmail(REQUEST, ok=False, task=ctx.task)
    raw_line = _one(prog["line"])
    # The line is an LLM's words bound for a capture's text: made inert, so it makes no item, person or field (after a
    # separate review of 5.300, as ``meeting_file`` does with the proposals' words).
    email = RequestEmail(REQUEST, list(e["to"]), list(e["cc"]), e["subject"], e["words"], {}, True, ctx.task,
                         list(dict.fromkeys(e["attach"])), _inert(raw_line), prog["state"], [_one(s) for s in e["sources"]],
                         formatted=formatted)
    problems: list[str] = []
    warnings: list[str] = []
    if not ctx.open:
        problems.append(TASK_GONE)
    if any(x not in ctx.people for x in (*email.to, *email.cc)):
        problems.append(UNKNOWN_PERSON)
    elif any(x not in ctx.offered for x in (*email.to, *email.cc)):
        problems.append(NOT_OFFERED)  # PO4 (decision 1477): the owner, the attendees and whom the card was asked for (1581)
    subject, words = email.subject, email.words
    seen = meeting_email.read_as(words, formatted)
    if any(meeting_email._address(x) for x in (subject, seen, email.line)) or any(_placed(x) for x in email.sources):
        problems.append(ADDRESS)
    if not subject.strip():
        problems.append(SUBJECT_BLANK)
    elif len(subject) > meeting_email.MAX_SUBJECT or len(subject.strip().splitlines()) > 1:
        problems.append(SUBJECT_LONG)
    if not (mail_words.plain(words) if formatted else words).strip():
        problems.append(WORDS_BLANK)
    elif len(words) > meeting_email.MAX_WORDS:
        problems.append(WORDS_LONG)
    cite = meeting_email._CITATION
    if cite.search(seen) or cite.search(subject) or cite.search(email.line):
        problems.append(CITATION_LEFT)
    for kind in problems:
        r.problems.append(Finding(kind, where))
    if problems:  # kept with none of its words
        return RequestEmail(REQUEST, ok=False, task=ctx.task)
    no_address = [x for x in (*email.to, *email.cc) if not (ctx.people[x].email or "").strip()]
    warnings += [NO_ADDRESS] * len(no_address)
    if not email.to:
        warnings.append(NO_RECIPIENT)
    if ctx.picked is not None:
        if email.to != [ctx.picked] or email.cc:
            warnings.append(NOT_PICKED)
    elif ctx.owner and ctx.owner not in email.to:
        warnings.append(NOT_THE_OWNER)
    unknown = [d for d in email.attach if d not in ctx.files]
    if unknown:
        warnings.append(UNKNOWN_FILE)
        email.attach = [d for d in email.attach if d in ctx.files]
    if len(raw_line) > MAX_LINE:
        warnings.append(PROGRESS_LONG)
        email.line = ""
    both = f"{subject}\n{seen}\n{raw_line}"
    if _names_an_id(both, ctx.people) or _OPERATOR.search(raw_line):
        warnings.append(ID_IN_WORDS)
    both = f"{subject}\n{seen}"
    if meeting_email._SPEAKER.search(both):
        warnings.append(SPEAKER_LABEL)
    if meeting_email._MARKUP.search(words):
        warnings.append(MARKUP)
    if meeting_email._GAP.search(both):
        warnings.append(GAP_LEFT)
    for kind in warnings:
        r.warnings.append(Finding(kind, where))
    return email


def code_words(code: str) -> str:
    return WORDS.get(code, code)


# ---- what the owner did with a request (RQ6) ----
@dataclass
class RequestDone:
    """What the owner did with a request's draft (by its digest, for the run that asked for it): when it was opened in
    Outlook, the T-mail it was opened as and its To (People IDs); or when it was set aside. Since release 5.311 the line
    and state it was opened with (PO6) too, for Log progress from its hotkey (``found_request``); since release 5.315 when a
    document was saved to its task, and as what."""

    meeting: str
    asked: str
    email: str
    opened: str | None = None
    aside: str | None = None
    t_mail: int | None = None
    to: list[str] = field(default_factory=list)
    line: str = ""
    state: str = ""
    saved: str | None = None
    document: str = ""


def load_done(conn: sqlite3.Connection, task_id: str) -> RequestDone | None:
    return done_of(get_state(conn, REQ_DONE_KEY + task_id))


def done_of(raw: str | None) -> RequestDone | None:
    """What the owner did with a request, from its words in ``app_state``."""
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(_text(data.get(k)) for k in ("meeting", "asked", "email")):
        return None
    return RequestDone(data["meeting"], data["asked"], data["email"], data.get("opened") if _text(data.get("opened")) else None,
                       data.get("aside") if _text(data.get("aside")) else None,
                       data.get("t_mail") if isinstance(data.get("t_mail"), int) else None,
                       [x for x in data.get("to") or () if isinstance(x, str)],
                       data["line"] if _text(data.get("line")) else "", data["state"] if data.get("state") in STATES else "",
                       data["saved"] if _text(data.get("saved")) else None, data["document"] if _text(data.get("document")) else "")


def _save_done(conn: sqlite3.Connection, task_id: str, done: RequestDone) -> None:
    set_state(conn, REQ_DONE_KEY + task_id, json.dumps(asdict(done)))


def _done_for(conn: sqlite3.Connection, task_id: str, meeting_id: str, asked: str, email: str) -> RequestDone:
    done = load_done(conn, task_id)
    if done is not None and done.email == email and done.meeting == meeting_id and done.asked == asked:
        return done
    return RequestDone(meeting_id, asked, email)


def set_aside(conn: sqlite3.Connection, meeting_id: str, task_id: str, asked: str, email: str, at: datetime) -> RequestDone:
    """Set aside (RQ10): this draft isn't offered again; the task's card is put back, and can be brought in again."""
    done = _done_for(conn, task_id, meeting_id, asked, email)
    done.aside = stamp(at)
    _save_done(conn, task_id, done)
    log.info("request for %s set aside", task_id)
    return done


def kept_saved(conn: sqlite3.Connection, meeting_id: str, task_id: str, asked: str, draft: str, document: str, at: datetime) -> RequestDone:
    """A document saved to its task (release 5.315, decision 1532): as what, and when."""
    done = _done_for(conn, task_id, meeting_id, asked, draft)
    done.saved, done.document, done.aside = stamp(at), document, None
    _save_done(conn, task_id, done)
    log.info("document for %s saved as %s", task_id, document)
    return done


def kept_opened(conn: sqlite3.Connection, data_root: Path, fs: Any, meeting_id: str, task_id: str, asked: str, email: str,
                agent: Written, owner: Written, extra: Mapping[str, Any], t_mail: int | None, at: datetime,
                problems: list[str], index: str = "", entry_id: str = "", store_id: str = "") -> RequestDone:
    """A request opened in Outlook (RQ6): marked opened with the T-mail it was opened as, kept for good among the requests
    opened (``remember_mail``: its index and place, and who it goes to, so the hotkey sends it only to them), and kept in ``Imports`` as
    ``<task ID> request opened``: the agent's email and the owner's as opened, with the files attached, the line and the
    state, by names and IDs only. A file that can't be kept is a problem said; it's marked opened all the same."""
    done = _done_for(conn, task_id, meeting_id, asked, email)
    done.opened, done.aside, done.t_mail, done.to = stamp(at), None, t_mail, list(owner.to)
    done.line, done.state = (str(extra.get(k) or "") for k in ("line", "state"))
    _save_done(conn, task_id, done)
    remember_mail(conn, meeting_id, task_id, t_mail, index, entry_id, store_id, owner.subject, owner.to, owner.cc)
    record = {"format": OPENED_FORMAT, "meeting": meeting_id, "task": task_id, "asked": asked, "email": email,
              "opened": stamp(at), "changed": agent != owner, "as_written": asdict(agent), "as_opened": asdict(owner),
              **dict(extra)}
    try:
        tree_files.save_record(fs, data_root, tree_files.IMPORTS, json.dumps(record, ensure_ascii=False, indent=2),
                               f"{task_id} {OPENED}", at)
    except OSError as e:
        problems.append(f"What was opened couldn't be kept in Imports ({type(e).__name__}).")
    log.info("request for %s opened: %s", task_id, "changed" if agent != owner else "as written")
    return done


def logged(conn: sqlite3.Connection, model: Model, task_id: str, done: RequestDone | None) -> bool:
    """Whether a request opened was sent and filed (RQ6; decision 1531), read back from the database, so a restart keeps it:
    the T-mail it was opened as captured, or taken over by Log progress as kind ``progress`` (release 5.296), or an Update on
    its task since it was opened."""
    if done is None or done.opened is None:
        return False
    if done.t_mail is not None:
        row = conn.execute("SELECT kind, capture FROM t_mails WHERE id = ? AND task = ?", (done.t_mail, task_id)).fetchone()
        if row is not None and (row["kind"] == "progress" or row["capture"] is not None):  # on the request's own task only
            return True
    return any(c.task == task_id and c.has("update") and c.saved >= done.opened for c in model.live_captures())


# ---- where one stands (RQ10, decision 1531) ----
@dataclass
class Request:
    """A draft asked for from a task: its follow-up, the run that asked for it (None while none has), its draft (time, digest,
    check), and what the owner did."""

    task: str
    follow: FollowUp | None
    round: Round | None = None
    path: Path | None = None
    written: datetime | None = None
    digest: str = ""
    report: EmailReport | None = None
    problem: str = ""
    done: RequestDone | None = None
    logged: bool = False
    context: RequestContext | None = None
    gone: bool = False

    @property
    def state(self) -> str:
        d = self.done
        if d is not None and d.aside:
            return ASIDE
        if d is not None and d.saved:
            return SAVED
        if d is not None and d.opened and self.logged:
            return LOGGED
        if self.gone:  # discarded or closed and not logged (after a separate review of 5.300): nothing to send
            return GONE
        if d is not None and d.opened:
            return OPENED_STATE
        if self.round is None:
            return TICKED
        if self.report is None:
            return WAITING
        return READY if self.report.usable() else STOPPED

    @property
    def finished(self) -> bool:
        return self.state in (LOGGED, SAVED, ASIDE, GONE)

    def email(self) -> RequestEmail | None:
        if self.report is None or not self.report.usable():
            return None
        e = self.report.emails[0]
        return e if isinstance(e, RequestEmail) else None

    def document(self) -> DocumentDraft | None:
        if self.report is None or not self.report.usable():
            return None
        e = self.report.emails[0]
        return e if isinstance(e, DocumentDraft) else None


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


_is_action = meeting_email.is_action


def action_asked_ns(raw: str | None) -> int | None:
    """When a task's agent action was last asked, from its ``app_state`` row; None with none asked, or an answer in the
    chat (it writes no file). For ``meeting_state``, which opens no file: a file of the shared name written since then is
    taken as the action's, not a new draft for the task's card or the meeting's summary."""
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    run = data.get("run") if isinstance(data, dict) else None
    at = run.get("asked_ns") if isinstance(run, dict) and run.get("kind") in ("email", "document") else None
    return at if isinstance(at, int) and not isinstance(at, bool) else None


def read_request(conn: sqlite3.Connection, data_root: Path, settings: Settings, model: Model, meeting_id: str,
                 ask: Ask | None, f: FollowUp | None, task_id: str,
                 against: Callable[[FollowUp], RequestContext] | None = None) -> Request:
    """One request as it stands: its run, its draft read and checked when it's newer than its run's ask, and what the
    owner did. What the owner did applies first, whatever else is missing (Copilot's folder unset, the draft gone, its task
    gone; after a separate review of 5.300); a newer draft read since replaces it, as 5.299's does. A follow-up discarded
    or closed before its request was opened or set aside is ``gone``, finished with nothing to send. A draft whose
    ``asked`` names no run of this ask is waited past, as an older one is. ``against`` gives what a card's draft is checked
    against (``meeting_runs``), read only once there's one; without it, a request's as release 5.300 asked for it."""
    rnd = ask.round_of(task_id) if ask is not None else None
    out = Request(task_id, f, rnd)
    done = load_done(conn, task_id)
    if done is not None and (rnd is None or done.meeting != meeting_id or done.asked != rnd.digest):
        done = None  # another meeting's request on the same task, or a run before this one: asked afresh
    if done is not None and (done.aside or done.opened or done.saved):
        out.done = done
        out.logged = logged(conn, model, task_id, done)
    t = model.tasks.get(task_id)
    out.gone = f is None or not f.open or t is None or t.discarded or t.state == "Closed"
    folder = (settings.copilot_folder or "").strip()
    if rnd is None or not folder or f is None:
        return out
    out.path = request_path(folder, task_id)
    written = _mtime(out.path)
    asked_at = rnd.asked_ns / 1e9 if rnd.asked_ns is not None else None
    if written is None or (asked_at is not None and written < asked_at):
        return out  # none yet, or older than its run's ask: waited past
    try:
        text = meeting_record._read(out.path)
    except PackError as e:
        out.problem = str(e)
        return out
    if text is None:
        return out
    if _is_action(text):
        out.problem = ACTION_WORDS  # its task's agent action's, the same file's name: waited past, never stopped
        return out
    digest = meeting_email.digest(text)
    out.context = against(f) if against is not None else context(model, data_root, meeting_id, f)
    report = check_request(text, out.context, rnd)
    known = {x.digest for x in ask.rounds} | {ask.digest} if ask is not None else set()
    if report.asked and report.asked not in known:
        out.problem = STALE_WORDS  # an ask DocRepo didn't make (or one since undone): waited past, never used
        return out
    out.written, out.digest, out.report = datetime.fromtimestamp(written), digest, report
    if out.done is not None and out.done.email != digest:
        out.done, out.logged = None, False  # a newer draft since it was opened or set aside: offered again (as 5.299)
    return out


def as_pack_out(r: Request, ask: Ask | None) -> PackOut:
    """A request in 5.299's shape, for the email window: its draft as the only email, opened or set aside as ``Done``."""
    done = None
    if r.done is not None:
        done = Done(r.done.asked, r.done.email, {0: r.done.opened} if r.done.opened else {}, r.done.aside)
    return PackOut(None, ask, r.path, r.written, r.digest, r.report, r.problem, done)


# ---- the words ----
def task_line(model: Model, f: FollowUp, today: Any = None) -> str:
    """The request window's task line (RQ4): "Request · T000460 Run the pipe rating calculation · Priya Shah · due Fri 18
    Dec"."""
    from docrepo.sort_apply import day_words

    due = ""
    if f.due:
        try:
            due = f"due {day_words(datetime.fromisoformat(f.due).date())}"
        except ValueError:
            due = f"due {f.due}"
    owner = model.person_name(f.owner) if f.owner and f.owner in model.people else "no owner"
    return " · ".join(x for x in ("Request", f"{f.task} {f.title}", owner, due) if x)


# ---- Log progress on a request (RQ6, RQ8) ----
@dataclass
class LogRequest:
    """Log progress opened on the request DocRepo just opened from its card (RQ6): the draft (``outlook.FrontDraft``, its
    ``copy`` the email as Outlook held it once opened), its task, the line and state to start on, the T-mail it was opened
    as, To as People IDs, the subject, and what Enter's send is checked against (RQ8 (a), decision 1468, after a
    separate review of 5.300): People's addresses for its To and Cc, whether Outlook took To, and whether everyone in To
    and Cc had an address. ``used`` once Log progress kept a log on it: the card's Log progress… never offers it again.
    Since release 5.311 (decision 1501) one ``found`` by the Log progress hotkey is built from what was kept of it."""

    draft: Any
    task: str
    line: str
    state: str
    t_mail: int | None
    to: list[str]
    to_line: str
    subject: str
    to_addresses: frozenset[str] = frozenset()
    cc_addresses: frozenset[str] = frozenset()
    to_filled: bool = False
    complete: bool = False
    used: bool = False
    found: bool = False


#: What Log progress says when it won't send a request (RQ8 (a)).
CHANGED_WORDS = "You changed who it goes to in Outlook: press Send there."
UNREAD_WORDS = "DocRepo couldn't read who it goes to in Outlook: press Send there."
UNFILLED_WORDS = "Outlook didn't take everyone DocRepo wrote in To and Cc: press Send there."
NO_ADDRESS_WORDS = "Someone it was opened to has no email address in People now: press Send there."


def addresses(model: Model, people: Sequence[str]) -> tuple[frozenset[str], bool]:
    """People's addresses for these IDs, casefolded, and whether every one had one."""
    found = [(model.people[p].email or "").strip().casefold() if p in model.people else "" for p in people]
    return frozenset(x for x in found if x), all(found)


def recipients_of(copy: Any) -> tuple[frozenset[str], frozenset[str], frozenset[str]] | None:
    """An email's To, Cc and Bcc as Outlook holds them, each a set of addresses casefolded, from its copy read without
    Outlook (its .msg's recipient table, ``save.Recipient``); None when there's no copy to read, or a row of its table
    couldn't be read (so a recipient added in Outlook can't hide by being unreadable)."""
    if copy is None or getattr(copy, "recipients_unread", 0):
        return None
    kinds: dict[str, set[str]] = {"to": set(), "cc": set(), "bcc": set()}
    for r in getattr(copy, "recipients", None) or ():
        address = (getattr(r, "address", "") or "").strip().casefold()
        kinds.setdefault(getattr(r, "kind", "") or "", set()).add(address)
    unknown = kinds.get("", set())
    return frozenset(kinds["to"] | unknown), frozenset(kinds["cc"]), frozenset(kinds["bcc"])


def may_send(on: bool, request: LogRequest | None, draft: Any, copy: Any) -> bool:
    """Whether Log progress's Enter sends a request (RQ8 (a), decision 1468, the owner's "yes, Enter may send requests"):
    only with Settings' Log progress sends on, the window opened on the request DocRepo had just opened, or
    since release 5.311 by the hotkey on one it opened before and kept (``found_request``; decision 1501, the owner's "if I
    edit a request in Outlook, yes, enter in log progress still should send it"), ``draft`` that very email, Outlook having taken To and everyone in To and Cc having an address, and the email's
    recipients as Outlook holds them (``copy``, read from the item) exactly People's addresses for the request's To and
    Cc, with no Bcc. Anything else: Enter logs, and the email comes to the front for the owner to send."""
    if not on or request is None or draft is None or draft is not request.draft or request.used:
        return False
    if not request.to_filled or not request.complete or not request.to_addresses:
        return False
    held = recipients_of(copy)
    return held is not None and held == (request.to_addresses, request.cc_addresses, frozenset())


def send_note(request: LogRequest, copy: Any) -> str:
    """Why Enter won't send this request, in a sentence for Log progress's foot."""
    if request.found and not (request.complete and request.to_addresses):
        return NO_ADDRESS_WORDS
    if not request.to_filled or not request.complete:
        return UNFILLED_WORDS
    return UNREAD_WORDS if recipients_of(copy) is None else CHANGED_WORDS


def recipient_line(copy: Any) -> str:
    """To and Cc as Outlook holds them, by name, for Log progress's email line: "To Tom Becker · Cc Priya Shah"."""
    if copy is None:
        return ""
    names: dict[str, list[str]] = {"to": [], "cc": []}
    for r in getattr(copy, "recipients", None) or ():
        kind = getattr(r, "kind", "") or "to"
        if kind in names:
            names[kind].append((getattr(r, "name", "") or getattr(r, "address", "") or "").strip())
    return " · ".join(f"{head} {', '.join(x for x in names[k] if x)}" for k, head in (("to", "To"), ("cc", "Cc")) if names[k])


#: ``app_state``'s key for every request DocRepo opened, kept for good (after a separate review of 5.300): an
#: append-only list, so a request's draft found by the hotkey is known however old, and however often it was asked again.
MAILS_KEY = "meeting-request-mails"


def remember_mail(conn: sqlite3.Connection, meeting_id: str, task_id: str, t_mail: int | None, index: str, entry_id: str,
                  store_id: str, subject: str = "", to: Sequence[str] = (), cc: Sequence[str] = ()) -> None:
    """Keep a request opened, by its T-mail, its whole conversation index and its place in Drafts: added, never removed.
    Its subject is kept too, for one Outlook gave neither an index nor a place (``is_request_email``), and since release
    5.311 (decision 1501) its To and Cc as People IDs, never an address, for the hotkey to send it only to them."""
    from docrepo import conversations

    kept = request_mails(conn)
    kept.append({"meeting": meeting_id, "task": task_id, "t_mail": t_mail, "index": conversations.clean_hex(index or ""),
                 "entry_id": entry_id or "", "store_id": store_id or "", "subject": (subject or "").strip(),
                 "to": list(to), "cc": list(cc)})
    set_state(conn, MAILS_KEY, json.dumps(kept))


def request_mails(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    raw = get_state(conn, MAILS_KEY)
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def is_request_email(conn: sqlite3.Connection, email: progress.Email) -> bool:
    """Whether a draft found by the Log progress hotkey is a request DocRepo opened: its whole conversation index, or its
    place in Drafts (EntryID, and StoreID when both have one), is one kept by ``remember_mail``, however long ago. Log
    progress sends one found that way only as ``found_request`` and ``may_send`` allow (decision 1501). A reply in a
    request's conversation has a longer index of its own, so it's not one, and sends as any reply does. A request Outlook
    gave neither an index nor a place is known by its subject instead (after a separate review): a draft of that subject
    then logs and comes to the front, never sent by Enter."""
    placed, by_subject = _kept_as(conn, email)
    return bool(placed) or by_subject


def _kept_as(conn: sqlite3.Connection, email: progress.Email) -> tuple[list[dict[str, Any]], bool]:
    """The requests kept that this draft is, by its whole index or its place; and whether one known only by its subject
    has this draft's."""
    from docrepo import conversations

    index = conversations.clean_hex(email.index or "")
    subject = (email.subject or "").strip().casefold()
    placed, by_subject = [], False
    for x in request_mails(conn):
        kept = {k: (x.get(k) if _text(x.get(k)) else "") for k in ("index", "entry_id", "store_id", "subject")}
        if not kept["index"] and not kept["entry_id"]:
            by_subject = by_subject or bool(kept["subject"]) and kept["subject"].casefold() == subject
        elif (index and kept["index"] == index) or (
                email.entry_id and kept["entry_id"] == email.entry_id
                and (not email.store_id or not kept["store_id"] or kept["store_id"] == email.store_id)):
            placed.append(x)
    return placed, by_subject


def found_request(conn: sqlite3.Connection, model: Model, draft: Any, email: progress.Email) -> LogRequest | None:
    """The request the Log progress hotkey found (decision 1501), as its card would open Log progress on it: known by its
    whole index or its place, its To and Cc the People kept when it was opened, their addresses People's as they are now, its
    line and state the ones kept with it, unless it's been logged since. ``may_send`` then decides by what Outlook holds, as
    it does from its card. None, so it's logged and never sent, for one known only by its subject, one opened before release
    5.311 (no To or Cc kept), and one that matches two requests kept that differ in who they go to or the task they're on:
    any doubt, and the owner sends it."""
    placed, _by_subject = _kept_as(conn, email)
    if not placed:
        return None
    x = placed[-1]
    if not _strings(x.get("to")) or not _strings(x.get("cc")) or not x["to"] or not _text(x.get("task")):
        return None
    if any(y.get(k) != x.get(k) for y in placed for k in ("to", "cc", "task", "t_mail")):
        return None
    t_mail = x.get("t_mail") if isinstance(x.get("t_mail"), int) else None
    done = load_done(conn, x["task"])
    if done is None or done.t_mail != t_mail or done.meeting != x.get("meeting") or logged(conn, model, x["task"], done):
        done = None
    to, to_all = addresses(model, x["to"])
    cc, cc_all = addresses(model, x["cc"])
    names = "; ".join(model.person_name(p) for p in x["to"] if p in model.people)
    # What Outlook took when it was opened isn't asked: what it holds now, read twice, is what's checked.
    return LogRequest(draft, x["task"], done.line if done is not None else "",
                      STATES.get(done.state, "") if done is not None else "", t_mail, list(x["to"]), names,
                      (email.subject or "").strip(), to, cc, True, to_all and cc_all, found=True)


def fresh(conn: sqlite3.Connection, last: LogRequest | None, r: Request) -> bool:
    """Whether the request Log progress was opened on this session is still the one to log (its card's Log progress…):
    the same task and T-mail as the request opened, not logged yet, and its T-mail not sent nor taken over."""
    if last is None or last.used or last.task != r.task or r.done is None or r.done.t_mail != last.t_mail \
            or last.t_mail is None:
        return False
    row = conn.execute("SELECT kind, capture FROM t_mails WHERE id = ?", (last.t_mail,)).fetchone()
    return row is not None and row["kind"] == "new" and row["capture"] is None


# ---- Draft the request… on one task (RQ11) ----
def made_by(conn: sqlite3.Connection, data_root: Path, model: Model, task_id: str) -> str | None:
    """The meeting whose live settled file made this open task, read from its From the meeting block's lead line; None
    for any other task (it has the email-draft skill in a chat, as before)."""
    t = model.tasks.get(task_id)
    if t is None or t.discarded or t.state == "Closed":
        return None
    page = model.pages.get(task_id, "")
    meetings = [pair[0] for x in notes_page.lines_of(page) if x.kind == "lead" and (pair := notes_page.pair_of(x.ref))
                and re.fullmatch(r"C\d+", pair[1])]
    for meeting_id in dict.fromkeys(meetings):
        found = meeting_email.settled_file(conn, data_root, meeting_id)
        if found is not None and any(f.task == task_id for f in follow_ups(model, found[1], None)):
            return meeting_id
    return None
