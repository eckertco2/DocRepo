"""Items from operators (mods log round 2, M0048 phase 2, M0049, M0052, with M0023; release 5.8).

In any capture, a block of the content text with an operator becomes an item: a task, a note, an update or a
decision. A block is a line, with the list items under it that have no operator of their own; a list item under it
with an operator is a block of its own, inside it. Since release 5.120 (decisions 444 to 446, the owner's voice memo of
2026-11-11), a task in a sub-bullet goes under the # task its parent bullet names, in the capture's task's place, and
``bullet_tree`` finds the tree a sub-bullet is in, which is a sub-bullet task's notes on its page. Operators are read from the content text's words (never from an
added email), and only after a space, a "(" or the start of a line, so an address such as tom@example.com stays text.

- ``@Tom``, ``@Tom Becker``: a task, with Tom an assignee (several allowed). ``@L.Tom``: a task, with Tom its lead.
  ``@__``: a task with no one yet.
- ``#Rigging plan``, ``#T000012``: a link to that task, as a parent. With no ``@`` or ``**``, the block is a note on
  it. On a line of its own (a heading), it covers the lines under it, until the next heading. With no task picked, one
  ``#`` task fills the task picker, and several split a note into a capture per task (release 5.32: ``named_tasks``,
  ``sections``); a note naming only the capture's own task makes no item (``own``).
- ``**name,``, then the rest: a name from ``OPERATORS`` (release 5.38, round 5's item 67, decisions 200 to 209). Either it
  says what a line is, and takes its whole line and the list items under it (decision 203):
  ``**t,`` or ``**task,``, ``**n,`` or ``**note,``: a task, or a note, said outright. ``**closed,``, ``**done,``,
  ``**parked,``, ``**in progress,``, ``**started,``: an update to the ``#`` task with that state; the rest is its current
  status. ``**u,`` or ``**update,``: an update with no state change. ``**decision,``: a decision, on the ``#`` task, else
  on the capture's task or meeting. ``**event,``: a task with Plant event ticked (release 5.9, decision 22):
  ``**event, Spring outage, 3 to 14 Nov.`` With nothing to say, these need no comma: ``#Rigging plan **closed.``
- Or it fills a parameter, from one sentence up to its period or the line's end (decision 204): ``**due, 5 Nov.``,
  ``**lead, Tom.``, ``**key date, trial window from 1 Nov to 5 Nov 2027, plant activity.`` (``read_key_date``), or a
  reference field by the name Settings gives it. A filled field on an existing task stays, and a list adds (decision
  200). It goes on the nearest of: a ``#`` task in its sentence, the task item on its line, a ``#`` task on its line, the
  task item it's listed under, the new task it's listed under, a ``#`` above, the capture's task (decision 208). Release
  5.62 adds Duration, Runs through weekends, hours a day or a week, Involvement and ties (decisions 293 to 300), the last
  in the words of Edit task's tie line, ``**start, 3 workdays after #Line 2 outage ends.``, whose ``#`` names only its source.
- ``**agenda,`` (release 5.133, decisions 540 to 545, the owner's ask of 2026-11-11) names agendas, not a field: a person's
  (``@Tom``), a meeting's or another task's (``#Business team meeting``), or Today. The task it goes on, found as any
  parameter's, goes on each, so a task being written in the content text, or the New task itself, can go on an agenda.
  The line's other words are the agenda item's note, unless they made that task; with no task at all they go on the
  agenda as a note alone (``_read_agenda``, ``save._put_on_agendas``).
- ``**today`` (release 5.147, decisions 641 and 642, the owner's ask of 2026-11-13) is ``**agenda, today`` in one word,
  with no comma and no sentence (``Operator.alone``): ``- @Mike book the crane **today``. ``**today,`` reads the same, and
  the words after it stay the line's own.

A ``**`` kind wins; else an ``@`` makes a task; else a ``#`` alone makes a note; a block with none stays in the notes.
Parameters make their own cards beside whatever the rest of their line makes. ``**`` and a space is never an operator, and
``#`` is a link only when it names a task, so "Pump #3" stays text. A name not in the table, and an old form such as
``**Closed. Mike confirmed``, make a card that can't be ticked, saying what to write (decisions 205 and 206).

capture.md keeps each ``@`` and ``#`` with its ID (M0049): ``@[Tom Becker](P003)``, ``@L.[Priya Shah](P002)``,
``#[Rigging plan](T000012)``, so renaming a person or a task never breaks it (``store``, ``unstore``).

Ported from the mockup's ``items.js``; decisions 37 to 52 of the round 2 plan, and 200 to 209 of round 5's quick input plan.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from docrepo import kinds, markup, ties
from docrepo.db import RECURRENCES
from docrepo.model import PRIORITY_NAMES, TODAY, Tie, is_person
from docrepo.parse import (
    EVENT_WORDS, REF_SUFFIX, DateHit, ParseLabel, ParsePerson, Who, find_dates, find_hours, ok_day, one_decimal, parse_capture, quick_update,
)
from docrepo.text import first_sentence, sentences

#: Each kind of item, and what ``**agenda,`` lines make (release 5.133), as Save's message counts them.
KIND_NAMES = {"task": "Task", "note": "Note", "update": "Update", "decision": "Decision", "date": "Key date", "param": "Field", "agenda": "Agenda item"}
#: The kinds of item a parameter makes: they go on a task, with no capture of their own.
PARAM_KINDS = ("date", "param")
#: Why a ``**project,`` line makes nothing (release 5.220, decision 971): a collection, a routine task or a meeting can't be a
#: project, and only a task item can be one (a note, an update or a decision with ``**project,`` on its line can't).
PROJECT_CLASH = {"collection": "A collection can't be a project", "routine": "A routine task can't be a project",
                 "meeting": "A meeting can't be a project", "kind": "Only a new task can be a project"}
_NAME = re.compile(r"\*\*([A-Za-z][^,*\n]{0,40}),")
_UNKNOWN_NAME = re.compile(r"[a-z0-9][a-z0-9 '#&/-]*")
_NEXT_STAR = re.compile(r"(?:^|\s)\*\*[A-Za-z]")
# A key date's ticks and the words before its date (release 5.31).
_KD_PLANT = re.compile(r"\b(?:major\s+)?plant\s+(?:activity|event)\b", re.I)
_KD_DEADLINE = re.compile(r"\b(?:hard\s+)?deadline\b", re.I)
_KD_WORD = re.compile(r"\b(from|starting|starts?|by|due|until|till|before|ends?|on)\s*\Z", re.I)
_KD_FROM = re.compile(r"(?:from|starting|starts?)\Z", re.I)
_KD_BY = re.compile(r"(?:by|due|until|till|before|ends?)\Z", re.I)
_KD_JOIN = re.compile(r"\s*\.?\s*(?:-|–|—|to|until|till|through|thru)\s*", re.I)
_YEAR_TYPED = re.compile(r"\b\d{4}\b|\d/\d{2}\b")
LIST_RE = re.compile(r"^([ \t]*)([-*•]|\d+[.)])\s+")
#: An @ or # kept with its ID in capture.md.
STORED = re.compile(r"(@L\.|@|#)\[([^\]\n]+)\]\(([PT]\d+)\)", re.I)
_STORED_PERSON = re.compile(r"\[([^\]\n]+)\]\((P\d+)\)")
_STORED_TASK = re.compile(r"\[([^\]\n]+)\]\((T\d+)\)")
_SEP = re.compile(r"[\s,;:&–—-]*(?:and\s*)?\Z", re.I)
_TRAIL = re.compile(r"[\s,;:&.!?–—-]*(?:and\b[\s,;:&.!?–—-]*)?\Z", re.I)
# A name ending the line after "with", "for", "see" and so on is part of the sentence: "done with @Mike" keeps Mike.
_PREP = re.compile(r"\b(?:with|to|for|from|by|of|at|about|ask|tell|call|email|and|see|on|in|under)\s*\Z", re.I)
_LEAD_IN = re.compile(r"^(?:to|will|should|please|needs? to|has to|must)\s+", re.I)
_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.M)
# The @, @L. or # word being typed: up to 8 words, with a space after the last one (round 7's decision 324, release 5.74).
# A sigil with only a space after it isn't one: "# " starts a heading.
#: A ** being typed at a line's start or after a space, with the start of a name (release 5.92).
_STAR_TYPING = re.compile(r"(?:^|[\s(])(\*\*)([A-Za-z]+(?:[ -][A-Za-z]+|-){0,2})?\Z")  # a hyphen keeps it open (release 5.167)
_TYPING = re.compile(r"(?:^|[\s(])(@L\.|@|#)((?:[^\s@#*]+(?: [^\s@#*]+){0,7} ?)?)\Z", re.I)
TYPING_LIMIT = 60  # characters after the sigil


def _is_word(ch: str) -> bool:
    return bool(ch) and (ch.isascii() and (ch.isalnum() or ch == "_"))


# ---- the people and tasks operators can name ----
@dataclass(frozen=True)
class RefTask:
    id: str
    title: str
    open: bool = True  # not Closed: offered in the # list


class Names:
    """The people and tasks operators can name. ``prefer`` maps a name as written ("@tom becker", "#rigging plan", in
    lower case) to the ID it was picked as, or kept as in capture.md, ahead of the lists. ``model``: the Model it came
    from, for a tie's checks and key dates. ``week``: the workdays in a week, for a Duration given in weeks."""

    def __init__(self, people: Sequence[ParsePerson], tasks: Sequence[RefTask], prefer: Mapping[str, str] | None = None,
                 fields: Sequence[str] = (), records: Mapping[str, Any] | None = None, labels: Sequence[str] = (), model: Any = None, week: int = 5) -> None:
        self.field_ops = {key: op for op in map(_field_op, fields) for key in op.names}  # the reference fields, named in Settings
        self.records = records or {}  # the tasks themselves, for what a field already holds
        self.model = model
        self.week = week
        self.labels = list(labels)
        self.people = list(people)
        self.active = [p for p in self.people if p.status == "active"]
        self.person_by_id = {p.id: p for p in self.people}
        self.person_names = sorted(((n, p.id) for p in self.active for n in (p.name, *p.aliases) if n), key=lambda x: -len(x[0]))
        self.tasks = {t.id: t for t in tasks}
        self.task_names = sorted(((t.title, t.id) for t in tasks), key=lambda x: -len(x[0]))
        prefer = prefer or {}
        self.prefer_people = sorted(((k[1:], v) for k, v in prefer.items() if k.startswith("@")), key=lambda x: -len(x[0]))
        self.prefer_tasks = sorted(((k[1:], v) for k, v in prefer.items() if k.startswith("#")), key=lambda x: -len(x[0]))

    def person_name(self, person_id: str) -> str:
        p = self.person_by_id.get(person_id)
        return p.name if p else person_id

    def task_title(self, task_id: str) -> str:
        t = self.tasks.get(task_id)
        return t.title if t else task_id


def names_of(model, people: Sequence[ParsePerson], prefer: Mapping[str, str] | None = None, fields: Sequence[str] = (), week: int = 5) -> Names:
    """The Names for a Model: its people (as Parse and populate sees them) and its tasks, but discarded ones; ``fields``
    are the reference fields Settings names, and ``week`` the workdays in a week."""
    return Names(people, [RefTask(t.id, t.title, t.state != "Closed") for t in model.tasks.values() if not t.discarded], prefer, fields,
                 model.tasks, [x.name for x in model.labels], model, week)


# ---- reading operators ----
@dataclass(frozen=True)
class Token:
    kind: str  # "type", "person" or "task"
    start: int = 0
    end: int = 0
    typed: str = ""  # the name as written
    item_type: str = ""  # a ** type: task, note, update or decision
    state: str = ""  # a ** state word's state
    id: str | None = None  # the person or task
    name: str = ""  # the person's name (a new person's as written)
    lead: bool = False  # @L.
    none: bool = False  # @__
    event: bool = False  # **event,: a task that's a plant event
    collection: bool = False  # **collection,: a collection (release 5.167, decision 784)
    routine: bool = False  # **task-routine,: a task with Recurrence, Weekly unless **recurrence, says
    project: bool = False  # **project,: a task that's a project (release 5.220, decision 971)
    size: int = 0
    # A parameter: its entry in the table (none for a name it can't take), what its card says, its sentence and where that
    # ends, and what stops it. ``inside``: an @ or # inside a parameter's sentence, which is the sentence's own.
    op: Operator | None = None
    label: str = ""
    sentence: str = ""
    until: int = 0
    problem: str = ""
    inside: bool = False

    @property
    def is_new(self) -> bool:
        return self.kind == "person" and not self.id and not self.none

    def who(self) -> Who:
        return Who(self.id, self.name) if self.id else Who(None, self.name)


def _match_name(after: str, entries: list[tuple[str, str]]) -> tuple[str, str] | None:
    low = after.lower()
    for name, ref in entries:
        if low[:len(name)] == name.lower() and not _is_word(after[len(name):len(name) + 1]):
            return after[:len(name)], ref
    return None


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def _one_word(held: str, names: Names | None) -> str:
    """The text with the periods in a task's title out of the way: a # task is one word, so "Ver. Two" ends no sentence.
    Every character keeps its place."""
    if names is None or "#" not in held:
        return held
    out = list(held)
    for m in re.finditer(r"(?:^|(?<=[\s(]))#", held):
        tok = _task(held[m.start():], names)
        if tok:
            for i in range(m.start(), m.start() + tok.size):
                out[i] = "_" if out[i] in ".!?" else out[i]
    return "".join(out)


def _value_token(rest: str, head: int, *, op: Operator | None = None, label: str, problem: str = "", sentenced: bool = True, names: Names | None = None) -> Token:
    """A parameter's token: what its value is read from runs up to the next ** word, and a value is one sentence, up to its
    end by ``text.sentences`` or the line's (decision 204). ``sentenced`` False takes all of it: an old form's words."""
    after = rest[head:]
    cut = _NEXT_STAR.search(after)
    held = after[:cut.start()] if cut else after
    if not sentenced:
        return Token("param", op=op, label=label, problem=problem, size=head, until=head + len(held), sentence=re.sub(r"^[.:]\s*", "", held).strip())
    found = sentences(_one_word(held, names))
    first = found[0] if found else None
    return Token("param", op=op, label=label, problem=problem, size=head, until=head + (first.end if first else 0),
                 sentence=re.sub(r"[.!?]+\Z", "", held[:first.end]).strip() if first else "")


def _kind_token(op: Operator, size: int) -> Token:
    return Token("type", item_type=op.item, state=op.state, event=op.event, collection=op.collection, routine=op.routine, project=op.project,
                 size=size)


def _nothing_after(after: str, names: Names) -> bool:
    """Whether a kind has nothing to say: the line's end, or only # tasks and other operators."""
    t = re.sub(r"^[.:]", "", after)
    return not re.sub(r"[\s.:;,]", "", clean(t, scan(t, names), names))


def _alone_token(op: Operator, size: int) -> Token:
    """A parameter with no sentence (release 5.147): it holds only its name, and its comma when it has one."""
    return Token("param", op=op, label=op.label, size=size, until=size)


def _bare_name(rest: str, names: Names) -> str | None:
    """The ** name at the start of ``rest`` written with no comma: a whole name, not part of a word nor of a **bold**."""
    return next((n for n in _names_longest(names) if rest[2:2 + len(n)].lower() == n and not _is_word(rest[2 + len(n):3 + len(n)])
                 and rest[2 + len(n):3 + len(n)] != "*"), None)


def _star(rest: str, names: Names) -> Token | None:
    """A ** at the start of ``rest``: a name from the table and its comma; a kind with nothing to say; a name with no
    sentence (``**today``), with or without its comma; or a name written the old way, or not in the table, which makes a
    card saying so (decisions 205 and 206)."""
    m = _NAME.match(rest)
    if m:
        name = _norm(m.group(1))
        op = _op_of(name, names)
        label = f"**{name}"
        if op and op.item:
            return _kind_token(op, m.end())
        if op and op.gone:
            return _value_token(rest, m.end(), label=label, problem=op.gone)
        if op and op.alone:
            return _alone_token(op, m.end())
        if op:
            return _value_token(rest, m.end(), op=op, label=op.label, names=names)
        # "**today and ask Tom, then …": a name with no sentence, and the line's words after it up to a comma.
        first = _bare_name(rest, names)
        if not (first and _op_of(first, names).alone) and _UNKNOWN_NAME.fullmatch(name) and len(name.split(" ")) <= 4:
            return _value_token(rest, m.end(), label=label, problem=f"No field called {name}")
    bare = _bare_name(rest, names)
    if not bare:
        return None
    op = _op_of(bare, names)
    head = 2 + len(bare)
    after = rest[head:]
    if op.alone:  # its full stop is its own at the line's end or before the next **, as **agenda, today.'s is
        return _alone_token(op, head + (1 if re.match(r"[.:]\s*(?:\Z|\*\*[A-Za-z])", after) else 0))
    mark = 1 if after[:1] in (".", ":") else 0
    if op.item and _nothing_after(after, names):
        return _kind_token(op, head + mark)
    return _value_token(rest, head + mark, label=f"**{bare}", problem=op.gone or f"Now written **{bare}, then your sentence", sentenced=False)


def _person(rest: str, names: Names) -> Token | None:
    lead = rest[:3].lower() == "@l."
    off = 3 if lead else 1
    after = rest[off:]
    stored = _STORED_PERSON.match(after)
    if stored:
        pid = stored.group(2)
        return Token("person", typed=stored.group(1), id=pid, name=names.person_name(pid) if pid in names.person_by_id else stored.group(1),
                     lead=lead, size=off + stored.end())
    none = re.match(r"_{2,}", after)
    if none:
        return Token("person", none=True, lead=lead, size=off + none.end())
    hit = _match_name(after, [(n.lower(), v) for n, v in names.prefer_people]) or _match_name(after, names.person_names)
    if hit:
        typed, pid = hit
        return Token("person", typed=typed, id=pid, name=names.person_name(pid), lead=lead, size=off + len(typed))
    word = re.match(r"[A-Za-z][A-Za-z'-]*", after)
    return Token("person", typed=word.group(0), name=word.group(0), lead=lead, size=off + word.end()) if word else None


def _task(rest: str, names: Names) -> Token | None:
    after = rest[1:]
    stored = _STORED_TASK.match(after)
    if stored:
        return Token("task", typed=stored.group(1), id=stored.group(2), size=1 + stored.end())
    tid = re.match(r"T\d{6}(?![0-9])", after, re.I)
    if tid and tid.group(0).upper() in names.tasks:
        return Token("task", typed=tid.group(0), id=tid.group(0).upper(), size=1 + tid.end())
    hit = _match_name(after, names.prefer_tasks) or _match_name(after, names.task_names)
    if hit:
        typed, task_id = hit
        return Token("task", typed=typed, id=task_id, size=1 + len(typed))
    return None


def scan(text: str, names: Names) -> list[Token]:
    """The operators in one line's text, in order. A parameter's ``end`` is its name and comma's and its ``until`` its
    sentence's; the @ and # inside that sentence are marked ``inside``, except that a parent's sentence is all value."""
    out: list[Token] = []
    i = held = 0
    while i < len(text):
        ch = text[i]
        if ch not in "@#*" or (i > 0 and not (text[i - 1].isspace() or text[i - 1] == "(")):
            i += 1
            continue
        rest = text[i:]
        tok = _star(rest, names) if ch == "*" else _person(rest, names) if ch == "@" else _task(rest, names)
        if not tok:
            i += 1
            continue
        until = i + tok.until if tok.kind == "param" else 0
        out.append(replace(tok, start=i, end=i + tok.size, until=until, inside=i < held))
        if tok.kind == "param":
            held = until
            if tok.op and tok.op.whole:
                i = max(until, i + tok.size)
                continue
        i += tok.size
    return out


def clean(text: str, toks: list[Token], names: Names) -> str:
    """A line's text without its operators, for a title or a description. An operator at the start or the end of the
    line goes; one inside a sentence keeps its name, without the @ or # ("Ask @Tom about it" reads "Ask Tom about it"). A
    parameter goes with its sentence."""
    if any(x.kind == "param" for x in toks):
        left, at = [], 0
        for x in toks:
            if x.kind == "param":
                left.append(text[at:x.start])
                at = x.until
        text = "".join(left) + text[at:]
        toks = [x for x in scan(text, names) if x.kind != "param"]
    out, at, named = [], 0, False  # named: a person's operator at the start went, so "to" or "will" after it goes too
    for i, x in enumerate(toks):
        before = text[toks[i - 1].end if i else 0:x.start]
        after = text[x.end:toks[i + 1].start if i + 1 < len(toks) else len(text)]
        leading = all(_SEP.match(text[toks[j - 1].end if j else 0:toks[j].start]) for j in range(i)) and bool(_SEP.match(before))
        trailing = (bool(_TRAIL.match(after))
                    and all(_TRAIL.match(text[toks[j].end:toks[j + 1].start if j + 1 < len(toks) else len(text)]) for j in range(i + 1, len(toks)))
                    and not (x.kind != "type" and _PREP.search(before)))
        out.append(text[at:x.start])
        if x.kind != "type" and not leading and not trailing and not x.none:
            out.append(names.task_title(x.id) if x.kind == "task" else x.typed)  # a task by its title, even when written as its ID
        if x.kind == "person" and leading:
            named = True
        at = x.end
    out.append(text[at:])
    s = re.sub(r"\s+", " ", "".join(out))
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = re.sub(r"^[\s,;:&–—-]+", "", s)
    s = re.sub(r"^and\s+", "", s, flags=re.I).strip()
    if named:
        s = _LEAD_IN.sub("", s, count=1)
    if not re.search(r"[^\s.,;:!?&–—-]", s):
        return ""
    return s[:1].upper() + s[1:] if s else ""


# ---- a key date's sentence (release 5.31, the key dates plan, item 60; decision 209) ----
@dataclass(frozen=True)
class KeyDateText:
    """What a key date's sentence says: its dates (YYYY-MM-DD, or None), description, ticks, and what stops it, if anything."""

    start: str | None
    end: str | None
    description: str
    plant: bool = False
    deadline: bool = False
    problem: str = ""


def _window_start(a: DateHit, b: DateHit) -> date:
    """A window's start takes its end's year when only the end has one: "1 Nov to 5 Nov 2027", "28 Dec to 3 Jan 2028"."""
    if not _YEAR_TYPED.search(b.text) or _YEAR_TYPED.search(a.text):
        return a.date

    def on(year: int) -> date | None:
        return date(year, a.date.month, a.date.day) if ok_day(year, a.date.month - 1, a.date.day) else None

    same = on(b.date.year)
    return same if same and same <= b.date else on(b.date.year - 1) or a.date


def read_key_date(text: str, today: date) -> KeyDateText:
    """A ``**key date,`` sentence as a key date: its first date phrase, read with Parse and populate's
    date rules ("from" makes it a start, "by" or "due" an end, a range or two dates joined by "to" or a dash a window, "on"
    or a bare date one day); "plant activity" (or "plant event") and "deadline" as its ticks; the rest its description.
    Ported from the mockup's ``keyDate``."""
    plant, deadline = bool(_KD_PLANT.search(text)), bool(_KD_DEADLINE.search(text))
    hits = find_dates(text, today)
    start = end = None
    problem = ""
    rest = text
    if hits:
        h = hits[0]
        w = _KD_WORD.search(text[:h.start])
        nxt = hits[1] if len(hits) > 1 else None
        joined = bool(nxt and _KD_JOIN.fullmatch(text[h.end:nxt.start]))
        stop = nxt.end if joined and nxt else h.end
        cut_from, cut_to = (h.start - len(w.group(0))) if w else h.start, stop + (text[stop:stop + 1] == ".")
        if h.from_:
            start, end = h.from_.isoformat(), h.date.isoformat()
        elif joined and nxt:
            start, end = _window_start(h, nxt).isoformat(), nxt.date.isoformat()
        elif w and _KD_FROM.match(w.group(1)):
            start = h.date.isoformat()
        elif w and _KD_BY.match(w.group(1)):
            end = h.date.isoformat()
        else:
            start = end = h.date.isoformat()
        if start and end and end < start:
            problem = "Its end is before its start"
        rest = text[:cut_from] + " " + text[cut_to:]
    else:
        problem = "No date: add one, such as by 25 Nov"
    rest = _KD_DEADLINE.sub(" ", _KD_PLANT.sub(" ", rest))
    rest = re.sub(r"\s+", " ", rest)
    rest = re.sub(r"\s+([,.;:!?])", r"\1", rest)
    rest = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", rest)
    rest = re.sub(r"^[\s,;:.–—-]+", "", rest)
    rest = re.sub(r"[\s,;:–—-]+\Z", "", rest).strip()
    return KeyDateText(start, end, rest[:1].upper() + rest[1:], plant, deadline, problem)


def key_date_text(kd: KeyDateText) -> str:
    """A key date in words, as the test vectors list it: ``Start 2026-12-01. End 2026-12-05. Description "…". Plant
    activity.``"""
    parts = [kd.start and f"Start {kd.start}", kd.end and f"End {kd.end}", kd.description and f'Description "{kd.description}"',
             kd.plant and "Plant activity", kd.deadline and "Deadline", kd.problem]
    return ". ".join(p for p in parts if p) + "."


# ---- reading a parameter's sentence ----
@dataclass(frozen=True)
class Value:
    """What a parameter's sentence says: the changes it makes (``tasks.update_task``'s names, with "parents" and "priority"
    beside them), how it reads, and what stops it, if anything."""

    changes: Mapping[str, Any] = field(default_factory=dict)
    shown: str = ""
    problem: str = ""
    key_date: KeyDateText | None = None


@dataclass(frozen=True)
class ReadWith:
    today: date
    names: Names
    events: Sequence[str] = EVENT_WORDS


_NOTHING = Value(problem="Nothing after the comma")
_NO_DATE = Value(problem="No date: add one, such as 25 Nov")
_CHUNK = re.compile(r"\s*(?:,|;|&|\band\b)\s*", re.I)


def _chunks(x: str) -> list[str]:
    return [c.strip() for c in _CHUNK.split(x) if c.strip()]


def _read_date(x: str, c: ReadWith, op: Operator) -> Value:
    hits = find_dates(x, c.today)
    return Value({op.task_field: hits[0].date.isoformat()}, hits[0].date.isoformat()) if hits else _NO_DATE if x else _NOTHING


_TIE_HEAD = re.compile(r"(?:the\s+day|(\d+)\s+(workdays?|days?|weeks?)\s+(before|after))\s+", re.I)
_TIE_TAIL = re.compile(r"\s*(?::\s*(.*?))?(?:\s*\b(starts?|ends?))?\s*", re.I | re.S)
_NO_SOURCE = Value(problem="Name the task with #, such as 3 workdays after #Rigging plan ends")


def is_tie(sentence: str) -> bool:
    """Whether a date's sentence is a tie: the shape of Edit task's tie line, its source named with # (decision 294)."""
    head = _TIE_HEAD.match(sentence)
    return bool(head and sentence[head.end():head.end() + 1] == "#")


def _read_tie(x: str, c: ReadWith, op: Operator) -> Value | None:
    """A date set from another date, in the words Edit task's tie line shows (decision 293), or None when the sentence is no
    tie and is read as a date. "Days" are workdays, and with no "starts" or "ends", after is after it ends and before is
    before it starts. A key date is named as the task page names it: ``#Line 2 outage: trial window``."""
    head = _TIE_HEAD.match(x)
    if not head:
        return None
    if not is_tie(x):
        return None if find_dates(x, c.today) else _NO_SOURCE
    after = x[head.end():]
    tok = _task(after, c.names)
    if not tok:
        missing = re.sub(r"(?::.*)?(?:\s+(?:starts?|ends?))?\Z", "", after[1:], flags=re.I | re.S).strip()
        return Value(problem=f"No task called {missing}")
    tail = _TIE_TAIL.fullmatch(after[tok.size:])
    if tail is None:
        return Value(problem="Say whether it starts or ends")
    said, verb = (tail.group(1) or "").strip(), (tail.group(2) or "").lower()
    source, title = tok.id, c.names.task_title(tok.id)
    key_date = name = None
    if said:
        kept = c.names.model.key_dates_of(source) if c.names.model is not None else []
        kd = next((k for k in kept if k.description.lower() == said.lower()), None)
        if kd is None and verb:  # "starts" or "ends" may be the end of its description
            kd = next((k for k in kept if k.description.lower() == f"{said} {verb}".lower()), None)
            verb = "" if kd else verb
        if kd is None:
            return Value(problem=f"No key date called {said} on {title}")
        key_date, name = kd.id, f"{title}: {kd.description}"
    amount, unit, direction = head.group(1), (head.group(2) or "").lower(), (head.group(3) or "after").lower()
    if amount is None and not verb:
        return Value(problem="Say whether it starts or ends")
    point = "start" if (verb or ("ends" if direction == "after" else "starts")).startswith("start") else "end"
    tie = Tie(source, point, int(amount or 0), "weeks" if unit.startswith("week") else "workdays", direction, key_date)
    return Value({"ties": {op.task_field: tie}}, ties.words(tie, name or title))


def _read_due(x: str, c: ReadWith, op: Operator) -> Value:
    return _read_tie(x, c, op) or _read_date(x, c, op)


def _read_start(x: str, c: ReadWith, op: Operator) -> Value:
    tied = _read_tie(x, c, op)
    if tied:
        return tied
    hits = find_dates(x, c.today)
    if not hits:
        return _NO_DATE if x else _NOTHING
    day = (hits[0].from_ or hits[0].date).isoformat()
    return Value({op.task_field: day}, day)


def _read_deadline(x: str, c: ReadWith, op: Operator) -> Value:
    k = read_key_date(x, c.today)
    day = k.end or k.start
    if not day:
        return _NO_DATE if x else _NOTHING
    return Value({op.task_field: day, **({"deadline_desc": k.description} if k.description else {})}, day + (f": {k.description}" if k.description else ""))


def _read_key_date(x: str, c: ReadWith, op: Operator) -> Value:
    if not x:
        return _NOTHING
    kd = read_key_date(clean(x, scan(x, c.names), c.names), c.today)
    return Value(problem=kd.problem, key_date=kd)


def _read_text(x: str, c: ReadWith, op: Operator) -> Value:
    t = clean(x, scan(x, c.names), c.names)
    return Value({op.task_field: t}, t) if t else _NOTHING


def _person_id(name: str, c: ReadWith) -> str | None:
    low = name.lower()
    if low in ("me", "i"):
        return next((p.id for p in c.names.active if p.me), None)
    return next((v for n, v in (*c.names.prefer_people, *c.names.person_names) if n.lower() == low), None)


def _read_people(x: str, c: ReadWith, op: Operator) -> Value:
    who, shown = [], []
    for chunk in _chunks(x):
        after = re.sub(r"^@(?:L\.)?", "", chunk, flags=re.I)
        pid = _person_id(after, c)
        if pid:
            who.append(Who(pid, c.names.person_name(pid)))
            shown.append(c.names.person_name(pid))
        elif re.fullmatch(r"[A-Za-z][A-Za-z'-]*(?: [A-Za-z][A-Za-z'-]*)?", after):
            who.append(Who(None, after))
            shown.append(f"{after} (new)")
        else:
            return Value(problem=f"Can't read a name in: {chunk}")
    return Value({op.task_field: who}, ", ".join(shown)) if who else _NOTHING


def _read_hours(x: str, c: ReadWith, op: Operator) -> Value:
    if re.fullmatch(r"\d+(?:\.\d+)?|\.\d+", x):
        return Value({op.task_field: float(x)}, one_decimal(float(x)))
    if not x:
        return _NOTHING
    bare = _BARE_RATE.fullmatch(x)  # "6 a day" says hours by its name: a rate is one of a role's hours (decision 298)
    hits = [] if bare else find_hours(x)
    if not bare and not hits:
        return Value(problem="No hours: add a number, such as 12")
    per = ("day" if bare.group(2).lower() == "day" else "week") if bare else hits[0].per
    hours = float(bare.group(1)) if bare else hits[0].hours
    if not per:
        return Value({op.task_field: hours}, one_decimal(hours))
    if per not in ("day", "week"):
        return Value(problem="Give a total, or hours a day or a week, such as 6 h a day")
    if not hours:
        return Value(problem="Give a number above zero")
    return Value({f"{op.task_field.removesuffix('_hours')}_per_{per}": hours}, f"{one_decimal(hours)} h a {per}")


_BARE_RATE = re.compile(r"(\d+(?:\.\d+)?|\.\d+)\s+(?:a|per|each|every)\s+(day|week|wk)", re.I)
_DURATION = re.compile(r"(\d+)(?:\s*(?:work\s*)?(days?|weeks?|wks?))?", re.I)
_SHARE = re.compile(r"@?(?:L\.)?(.+?)\s+(\d+)\s*%", re.I)


def _read_duration(x: str, c: ReadWith, op: Operator) -> Value:
    """A number of days, or of weeks, which ``_settle`` turns into days once it knows the task's calendar (decision 297)."""
    m = _DURATION.fullmatch(x)
    n = int(m.group(1)) if m else 0
    if not x:
        return _NOTHING
    if not n:
        return Value(problem="Say how many days, such as 5")
    if (m.group(2) or "").lower().startswith("w"):
        return Value({"weeks": n}, f"{n} week{'' if n == 1 else 's'}")
    return Value({op.task_field: n}, f"{n} day{'' if n == 1 else 's'}")


def _read_involvement(x: str, c: ReadWith, op: Operator) -> Value:
    """Each person's share, ``{person: percent}``: ``save`` gives it the roles they hold on the task (decision 299)."""
    shares: dict[str, int] = {}
    for chunk in _chunks(x):
        m = _SHARE.fullmatch(chunk)
        if not m:
            return Value(problem="Say who and how much, such as Tom 25%")
        pid = _person_id(m.group(1).strip(), c)
        if not pid:
            return Value(problem=f"{m.group(1).strip()} isn't on the people list")
        if int(m.group(2)) > 100:
            return Value(problem="Involvement is a whole number from 0 to 100")
        shares[pid] = int(m.group(2))
    return Value({op.task_field: shares}, ", ".join(f"{c.names.person_name(p)} {n}%" for p, n in shares.items())) if shares else _NOTHING


def _read_state(x: str, c: ReadWith, op: Operator) -> Value:
    q = quick_update(x + ".")
    return Value({op.task_field: q.state}, q.state) if q and not q.rest else Value(problem="Say Not started, In progress, Parked or Closed")


def _read_priority(x: str, c: ReadWith, op: Operator) -> Value:
    low = _norm(x)
    key = next((k for k, name in PRIORITY_NAMES.items() if low in (k, name.lower())), None)
    return Value({op.task_field: key}, PRIORITY_NAMES[key]) if key else Value(problem="Say Critical, High, Medium or Parking lot")


def _read_recurrence(x: str, c: ReadWith, op: Operator) -> Value:
    low = _norm(x)
    hit = next((r for r in RECURRENCES if r.lower() == low), "") or (parse_capture(x, "new_task", c.today, (), (), c.events).recurrence if x else "")
    return Value({op.task_field: hit}, hit) if hit else Value(problem="Say Daily, Weekly, Bi-weekly, Monthly, Quarterly or Yearly")


def _read_yes_no(x: str, c: ReadWith, op: Operator) -> Value:
    if re.fullmatch(r"y(?:es)?", x, re.I):
        return Value({op.task_field: True}, "Yes")
    if re.fullmatch(r"no?", x, re.I):
        return Value({op.task_field: False}, "No")
    return Value(problem="Say yes or no")


#: Where a sentence of names splits, the split kept (release 5.144): ``_CHUNK``'s commas, semicolons, & and "and".
_NAME_SEP = re.compile(r"(\s*(?:,|;|&|\band\b)\s*)", re.I)


def _runs(x: str, known: Callable[[str], Any]) -> list[tuple[str, Any]]:
    """A sentence's names, split as ``_chunks`` splits them, but with the longest run of parts that ``known`` finds taken
    whole first, from the left: a label or a title may hold "and" or a comma. Each is (its words, what ``known`` gave or
    None). Release 5.144 (decision 623) carries 5.133's decision 541, the whole sentence tried first, to each part, since
    the value lists put in whole names: ``**agenda, @Tom and #Rigging and lifting`` is two agendas."""
    bits = _NAME_SEP.split(x)
    n = len(bits) // 2 + 1

    def span(i: int, j: int) -> str:
        return "".join(bits[2 * i:2 * j + 1]).strip()

    out: list[tuple[str, Any]] = []
    i = 0
    while i < n:
        j = next((j for j in range(n - 1, i, -1) if span(i, j) and known(span(i, j)) is not None), i)
        words = span(i, j)
        if words:
            out.append((words, known(words)))
        i = j + 1
    return out


def _read_labels(x: str, c: ReadWith, op: Operator) -> Value:
    known = {n.lower(): n for n in c.names.labels}
    runs = _runs(x, lambda w: known.get(w.lower()))
    return (Value({op.task_field: [hit or words for words, hit in runs]}, ", ".join(hit or f"{words} (new)" for words, hit in runs))
            if runs else _NOTHING)


def _read_parents(x: str, c: ReadWith, op: Operator) -> Value:
    def found(chunk: str) -> str | None:
        low = chunk.removeprefix("#").strip().lower()
        if re.fullmatch(r"t\d{6}", low) and low.upper() in c.names.tasks:
            return low.upper()
        return next((v for n, v in c.names.task_names if n.lower() == low), None)

    whole = found(x)
    if whole:
        return Value({op.task_field: [whole]}, c.names.task_title(whole))
    chunks = _chunks(x)
    miss = next((k for k in chunks if not found(k)), None)
    if not chunks:
        return _NOTHING
    if miss:
        return Value(problem=f"No task called {miss.removeprefix('#')}")
    ids = [found(k) for k in chunks]
    return Value({op.task_field: ids}, ", ".join(c.names.task_title(i) for i in ids))


def _agenda_target(chunk: str, c: ReadWith) -> str | None:
    """One agenda a ``**agenda,`` sentence names (release 5.133, decision 541): Today; a person by name or alias, which an @
    says it is; or a meeting or another task by its title or ID, which a # says it is. A bare name is a person's first."""
    name = chunk.strip()
    if name.lower() == "today":
        return TODAY
    sigil = name[0] if name.startswith(("@", "#")) else ""
    name = name[1:].strip() if sigil else name
    if sigil != "#":
        pid = _person_id(name, c)
        if pid:
            return pid
    if sigil == "@":
        return None
    low = name.lower()
    if re.fullmatch(r"t\d{6}", low) and low.upper() in c.names.tasks:
        return low.upper()
    return next((v for n, v in (*c.names.prefer_tasks, *c.names.task_names) if n.lower() == low), None)


def _target_name(target: str, names: Names) -> str:
    return "Today" if target == TODAY else names.person_name(target) if is_person(target) else names.task_title(target)


def _read_agenda(x: str, c: ReadWith, op: Operator) -> Value:
    """``**agenda,`` (release 5.133, decisions 540 and 541): the agendas its sentence names, the whole sentence first, since a
    title may hold "and" or a comma, then each part, the longest run of parts that names one first (release 5.144,
    decision 623). Your own agenda is Today, so you aren't one (decision 542)."""
    runs = _runs(x, lambda w: _agenda_target(w, c))
    if not runs:
        return _NOTHING
    found: list[str] = []
    for chunk, target in runs:
        if target is None:
            return Value(problem=f"No person, meeting or task called {chunk.strip().lstrip('@#').strip()}")
        if is_person(target) and target in c.names.person_by_id and c.names.person_by_id[target].me:
            return Value(problem="Your own agenda is Today: write **agenda, today")
        if target not in found:
            found.append(target)
    return Value({op.task_field: found}, ", ".join(_target_name(t, c.names) for t in found))


def _read_today(x: str, c: ReadWith, op: Operator) -> Value:
    """``**today`` (release 5.147, decision 641): ``**agenda, today`` in one word. It has no sentence, so it reads nothing."""
    return Value({op.task_field: [TODAY]}, "Today")


def _read_reference(x: str, c: ReadWith, op: Operator) -> Value:
    v = re.sub(r"^(?:#|no\.?(?=\s|\d|\Z)|number)\s*[:#-]?\s*", "", x, flags=re.I).strip()
    return Value({"references": {op.label: v}}, v) if v else _NOTHING


# ---- the ** names: one entry each (decisions 202, 206 and 207) ----
@dataclass(frozen=True)
class Operator:
    """A ** name. A kind says what a line is: ``item``, with an update's ``state`` or an event's tick. A parameter has its
    card's ``label``, how its sentence is read, and the task's field: a filled field stays (decision 200), and ``adds``
    marks a list, which never fills. ``whole``: its sentence is all value, so a # in it is no link. ``gone``: no longer an
    operator, and what to say instead (decision 206). A new parameter that's a field ``tasks.update_task`` knows needs
    only an entry here, and its match in the mockup's ``items.js``."""

    names: tuple[str, ...]
    item: str = ""
    state: str = ""
    event: bool = False
    label: str = ""
    task_field: str = ""
    read: Callable[[str, ReadWith, Operator], Value] | None = None
    kind: str = "param"
    adds: bool = False
    whole: bool = False
    gone: str = ""
    reference: bool = False  # a reference field, whose label is its name in Settings
    what: str = ""  # what it does, for the Syntax tab and the README, when its label doesn't say (release 5.133)
    lists: str = ""  # the list its names are picked from as they're typed, "labels" or "agendas" (release 5.144)
    # A parameter with no sentence (release 5.147, decision 641): its name says it all, with or without its comma, and the
    # words after it stay the line's.
    alone: bool = False
    # Release 5.167 (decision 784): a kind that makes a collection, or a routine task; and names read as this one's that the
    # ** list and the Syntax tab don't offer.
    collection: bool = False
    routine: bool = False
    quiet: tuple[str, ...] = ()
    # Release 5.220 (decision 971): a kind that makes a project. It goes with **task, or **event, on the same line, never
    # with **collection, or a routine task (``PROJECT_CLASH``).
    project: bool = False


OPERATORS: tuple[Operator, ...] = (
    # **task-single, **task-group, and **task-parent, are read as **task, (decision 784): a task becomes a parent when one's
    # made under it, so neither is declared, but nothing typed so fails.
    Operator(("t", "task", "task-single", "task-group", "task-parent"), item="task", quiet=("task-single", "task-group", "task-parent")),
    Operator(("n", "note"), item="note"),
    Operator(("u", "update"), item="update"),
    Operator(("decision",), item="decision"),
    Operator(("event",), item="task", event=True),
    Operator(("collection",), item="task", collection=True, what="A collection: a place for notes, files and tasks that isn't work"),
    Operator(("task-routine",), item="task", routine=True, what="A routine task: Recurrence Weekly, unless **recurrence, says another"),
    Operator(("project",), item="task", project=True, what="A project: the hub for the work under it, which every view names as their project"),
    Operator(("closed", "done", "complete", "completed", "finished"), item="update", state="Closed"),
    Operator(("in progress", "started", "under way", "underway", "reopened", "re-opened"), item="update", state="In progress"),
    Operator(("parked", "on hold"), item="update", state="Parked"),
    Operator(("not started",), item="update", state="Not started"),
    Operator(("start", "start date"), label="Start", task_field="start", read=_read_start),
    Operator(("due", "due date"), label="Due", task_field="due", read=_read_due),
    Operator(("deadline",), label="Deadline", task_field="deadline", read=_read_deadline),
    Operator(("deadline description",), label="Deadline description", task_field="deadline_desc", read=_read_text),
    Operator(("reminder", "remind"), label="Reminder", task_field="reminder", read=_read_date),
    Operator(("repeat until",), label="Repeat until", task_field="repeat_until", read=_read_date),
    Operator(("key date", "keydate"), label="Key date", kind="date", adds=True, read=_read_key_date),
    Operator(("lead", "leads"), label="Lead", task_field="leads", adds=True, read=_read_people),
    Operator(("assignee", "assignees"), label="Assignees", task_field="assignees", adds=True, read=_read_people),
    Operator(("lead hours",), label="Lead hours", task_field="lead_hours", read=_read_hours),
    Operator(("assignee hours", "hours"), label="Assignee hours", task_field="assignee_hours", read=_read_hours),
    Operator(("duration",), label="Duration", task_field="duration", read=_read_duration),
    Operator(("weekends", "runs through weekends"), label="Runs through weekends", task_field="calendar_days", read=_read_yes_no),
    Operator(("involvement",), label="Involvement", task_field="involvement", adds=True, read=_read_involvement),
    Operator(("title",), label="Title", task_field="title", read=_read_text),
    Operator(("description",), label="Description", task_field="description", read=_read_text),
    Operator(("latest update", "status", "current status"), label="Latest update", task_field="current_status", read=_read_text),
    Operator(("state",), label="State", task_field="state", read=_read_state),
    Operator(("priority",), label="Priority", task_field="priority", read=_read_priority),
    Operator(("recurrence", "repeat"), label="Recurrence", task_field="recurrence", read=_read_recurrence),
    Operator(("urgent",), label="Urgent", task_field="urgent", read=_read_yes_no),
    Operator(("plant event",), label="Plant event", task_field="plant_event", read=_read_yes_no),
    Operator(("meeting",), label="Meeting", task_field="meeting", read=_read_yes_no),
    Operator(("label", "labels"), label="Labels", task_field="labels", adds=True, read=_read_labels, lists="labels"),
    Operator(("parent", "parents"), label="Parents", task_field="parents", adds=True, whole=True, read=_read_parents),
    # Not a field (release 5.133): the task goes on each agenda named. Its sentence is all value, so a # names an agenda.
    Operator(("agenda", "agendas"), label="Agenda", task_field="agenda", adds=True, whole=True, read=_read_agenda,
             what="Puts the task on each agenda named: a person's, a meeting's, a task's or Today", lists="agendas"),
    # **agenda, today in one word (release 5.147, decisions 641 and 642): the same card, read the same way, with no sentence.
    Operator(("today",), label="Agenda", task_field="agenda", adds=True, read=_read_today, alone=True,
             what="Puts the task on Today, with no comma or sentence"),
    # An old form still in the hands (decision 206): this entry comes out once the habit has gone.
    Operator(("date",), gone="Say which date: **start, **due, **deadline or **key date"),
)
_BY_NAME = {name: op for op in OPERATORS for name in op.names}


def _field_op(name: str) -> Operator:
    """A reference field's entry: named in Settings, with or without its "#" or "no."."""
    return Operator(tuple(dict.fromkeys((_norm(name), _norm(REF_SUFFIX.sub("", name))))), label=name, read=_read_reference, reference=True)


def _op_of(name: str, names: Names) -> Operator | None:
    return _BY_NAME.get(name) or names.field_ops.get(name)


def _names_longest(names: Names) -> list[str]:
    return sorted((*_BY_NAME, *names.field_ops), key=lambda n: -len(n))


def value_now(task: Any, op: Operator) -> str:
    """What a task already has in a parameter's field, in words, or "" when it's empty (decision 200). A date that's tied has
    its tie, even while it waits for its source, and a role with a rate has its rate, even with no total yet (decision 295)."""
    v = task.references.get(op.label, "") if op.reference else getattr(task, op.task_field, None)
    if op.task_field in ties.FIELDS and not v and op.task_field in task.ties:
        return "tied"
    if op.task_field in _ROLE_OF_HOURS and task.rate_of(_ROLE_OF_HOURS[op.task_field]):
        hours, per = task.rate_of(_ROLE_OF_HOURS[op.task_field])
        return f"{one_decimal(hours)} h a {per}"
    if op.adds or v is None or v is False or v == "" or (op.task_field == "state" and v == "Not started"):
        return ""
    if v is True:
        return "Yes"
    if op.task_field == "priority":
        return PRIORITY_NAMES.get(v, v)
    if op.task_field == "duration":
        return f"{v} day{'' if v == 1 else 's'}"
    return one_decimal(v) if isinstance(v, float) else str(v)


_ROLE_OF_HOURS = {"lead_hours": "lead", "assignee_hours": "assignee"}


@dataclass(frozen=True)
class Known:
    """What a parameter has to fit on a task: whether it has each date or a tie on it, whether it repeats, whether a Duration
    holds its dates, who's on it (None when that can't be known, as with a new task's form), and any shares of its own."""

    start: bool = False
    due: bool = False
    routine: bool = False
    held: bool = False
    people: frozenset[str] | None = None
    shares: Mapping[tuple[str, str], int] = field(default_factory=dict)
    #: A project that's already there (release 5.344, decision 1752): a line can't make it a routine task or a meeting.
    project: bool = False


#: Why a line can't make a project that's already there a routine task or a meeting (release 5.344, decisions 1752 and
#: 1753): it can't be one (decision 971). Edit task still can, where the owner sees Project go grey (decision 994).
PROJECT_KEEPS = {"recurrence": "A project can't be a routine task: change it in Edit task if you mean to",
                 "meeting": "A project can't be a meeting: change it in Edit task if you mean to"}


def _project_keeps(op: Operator, value: Value, k: Known) -> str:
    """Why this line can't go on a project that's already there, or ""."""
    return PROJECT_KEEPS[op.task_field] if k.project and op.task_field in PROJECT_KEEPS and value.changes.get(op.task_field) else ""


def known_of(task: Any, made_here: bool = False) -> Known:
    """A task's Known. One being made in this capture has nothing to protect yet (decision 200): only what it is counts."""
    who = frozenset((*task.leads, *task.assignees))
    if made_here:
        return Known(routine=bool(task.recurrence), people=who)
    return Known(bool(task.start or "start" in task.ties), bool(task.due or "due" in task.ties), bool(task.recurrence),
                 bool(task.duration and (task.start or task.due)), who, task.involvement, kinds.is_project(task))


def stopped(op: Operator, value: Value, k: Known, name: Callable[[str], str] = str) -> str:
    """Why a parameter can't go on a task with these facts, or "" (decisions 297 to 299). These would otherwise change or drop
    something with nobody asked: a Duration moves a date, and a routine task keeps no Duration, rate or tie. Since release
    5.344 (decisions 1752 and 1753) a Recurrence or Meeting yes on a project too, which took its mark out of sight."""
    changes = value.changes
    if kept := _project_keeps(op, value, k):
        return kept
    if k.routine and "ties" in changes:
        return "A routine task has no one date to tie"
    if k.routine and (op.task_field in ("duration", "calendar_days") or any(x.endswith(("_per_day", "_per_week")) for x in changes)):
        return "A routine task has no Duration or rate: its hours are for each time"
    if op.task_field == "duration" and k.start and k.due:
        return "Start and Due already set its length: change it in Edit task"
    if op.task_field == "calendar_days" and changes.get(op.task_field) and k.held:
        return "That would move its dates: change it in Edit task"
    if op.task_field == "involvement":
        for person, percent in changes[op.task_field].items():
            if k.people is not None and person not in k.people:
                return f"{name(person)} isn't on this task: add them first"
            now = next((n for (_, p), n in k.shares.items() if p == person and n != percent), None)
            if now is not None:
                return f"{name(person)}'s involvement is already {now}%: change it in Edit task"
    return ""


# ---- blocks and items ----
@dataclass
class Heading:
    line: int
    tasks: list[str]
    block: int | None = None


@dataclass
class Line:
    n: int
    raw: str
    is_list: bool
    level: int  # -1 for a line that isn't a list item
    off: int  # where its text starts, after any list marker
    text: str
    toks: list[Token]
    block: int | None = None
    heading: Heading | None = None


@dataclass
class Block:
    i: int
    owner: int | None  # the line with its operators; None for the lines under a heading
    lines: list[int]
    parent: int | None
    heading: Heading | None
    is_self: bool = False  # New task's own first line


@dataclass(frozen=True)
class Where:
    """Where an item goes: the capture's task, meeting or new task ("home"), the task item it's listed under ("item"),
    a # task ("task"), or Quick tasks ("quick")."""

    kind: str
    ref: str | None = None


@dataclass
class Item:
    key: str
    block: int
    kind: str  # task, note, update or decision
    text: str  # its block, without the operators of its own line
    raw: str  # its block, as written
    line: int
    lines: list[int]
    heading: bool  # the lines under a heading
    state: str = ""
    assignees: list[Token] = field(default_factory=list)
    leads: list[Token] = field(default_factory=list)
    none: bool = False
    tasks: list[str] = field(default_factory=list)
    parent_item: str | None = None
    parent_self: bool = False
    title: str = ""
    due: str | None = None
    deadline: str | None = None
    deadline_desc: str = ""
    urgent: bool = False
    labels: list[str] = field(default_factory=list)
    lead_hours: str = ""
    assignee_hours: str = ""
    recurrence: str = ""
    reminder: str | None = None
    start: str | None = None
    plant_event: bool = False  # made by **event, (release 5.9)
    collection: bool = False  # made by **collection, (release 5.167, decision 784)
    project: bool = False  # made by **project, (release 5.220, decision 971)
    key_date: KeyDateText | None = None  # made by **key date, (release 5.31)
    # A parameter (release 5.38): what its card is called, its entry in the table, and what its sentence says.
    label: str = ""
    op: Operator | None = None
    value: Value | None = None
    where: list[Where] = field(default_factory=list)
    #: An ``**agenda,`` line's other words (release 5.133, decision 543): its agenda items' note.
    note: str = ""
    on: bool = True
    changed: bool = False
    problem: str = ""


@dataclass
class Reading:
    lines: list[Line]
    blocks: list[Block]
    items: list[Item]
    headings: list[Heading]
    self_block: Block | None
    #: Lines with a ** that read as nothing, by line number with their text (release 5.92): each gets an Unread line card.
    unread: list[tuple[int, str]] = field(default_factory=list)
    #: The names an @ makes a new person of, as typed, each with whether it's still ticked to be added (release 5.92).
    new_people: list[tuple[str, bool]] = field(default_factory=list)
    #: The first line with words of its own (not a line of parameters only), or None (release 5.337).
    first: int | None = None

    def first_is_entry(self) -> bool:
        """Whether the text's first line belongs to an entry (a task, note, update or decision its operators make), so it isn't
        the description of an item the capture window's item box named (release 5.337, decision 1682)."""
        return self.first is not None and any(self.first in x.lines for x in self.items if x.kind not in PARAM_KINDS)


@dataclass
class SelfFields:
    leads: list[Token]
    assignees: list[Token]
    tasks: list[str]
    text: str
    any: bool
    plant_event: bool = False  # **event, on the new task's own line (mods log round 3, M0059)


def _tasks_of(toks: list[Token]) -> list[str]:
    return list(dict.fromkeys(x.id for x in toks if x.kind == "task" and x.id))


def _holds_bullets(L: Line, names: Names) -> bool:
    """Whether a line that isn't a list item makes an item (a task, a note, an update or a decision) and so holds the list
    items under it (release 5.165, decision 766). A line of parameters alone makes only their cards, and holds nothing."""
    params = [x for x in L.toks if x.kind == "param"]
    toks = [x for x in L.toks if x.kind != "param" and not x.inside]
    return not params or any(x.kind in ("type", "person") for x in toks) or bool(toks and clean(L.text, L.toks, names))


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def read(content: str, names: Names, today: date, *, labels: Sequence[ParseLabel] = (), events: Sequence[str] = EVENT_WORDS,
         home: bool = False, new_task: bool = False, overrides: Mapping[str, Mapping[str, object]] | None = None,
         own: str | None = None) -> Reading:
    """The content text's lines, blocks and items. ``home``: there's a task the items go under (the picked task, the
    meeting or the new task). ``new_task``: the first line is the new task itself. ``overrides``: the cards' changes,
    by item key ({"off": True, "title": …, "due": …}). ``own``: the capture's own task, a note's or an update's picked
    task: a note naming only it makes no item, since its lines are already the capture's note on it (the knowledge
    base's decision 28, release 5.32)."""
    lines = []
    for n, raw in enumerate(content.split("\n")):
        m = LIST_RE.match(raw)
        text = raw[m.end():] if m else raw
        toks = scan(text, names)
        if m and markup.CHECK.match(text):  # a checklist line (decision 87): its @ names stay names; it never makes a task
            toks = [x for x in toks if x.kind == "task"]
        lines.append(Line(n, raw, bool(m), len(m.group(1).replace("\t", "  ")) // 2 if m else -1, m.end() if m else 0, text, toks))
    # The new task's own line (New task ticked): the first line, whatever it holds.
    first = next((L for L in lines if L.raw.strip() and not (any(x.kind == "param" for x in L.toks) and not clean(L.text, L.toks, names))), None)
    blocks: list[Block] = []
    headings: list[Heading] = []
    heading: Heading | None = None
    stack: list[tuple[int, int]] = []  # open list items: (level, block)
    for L in lines:
        if not L.raw.strip():
            stack = []
            continue
        if L.is_list:
            while stack and stack[-1][0] >= L.level:
                stack.pop()
        else:
            stack = []
        parent = blocks[stack[-1][1]] if stack else None
        only_tasks = bool(L.toks) and all(x.kind == "task" for x in L.toks) and not re.sub(r"[:.\s]", "", clean(L.text, L.toks, names))
        if not L.is_list and only_tasks:  # a heading: it covers the lines under it, until the next heading
            heading = Heading(L.n, _tasks_of(L.toks))
            headings.append(heading)
            L.heading = heading
            continue
        b: Block | None = None
        if L.toks:
            b = Block(len(blocks), L.n, [L.n], parent.i if parent else None, None if parent else heading)
            blocks.append(b)
        elif parent:
            b = parent
            b.lines.append(L.n)
        elif heading:
            if heading.block is None:
                heading.block = len(blocks)
                blocks.append(Block(len(blocks), None, [], None, heading))
            b = blocks[heading.block]
            b.lines.append(L.n)
        L.block = b.i if b else None
        if L.is_list and b:  # a plain list item outside any block stays in the notes, and holds nothing under it
            stack.append((L.level, b.i))
        elif b and b.owner == L.n and _holds_bullets(L, names) and not (new_task and L is first):
            # A task line written as a sentence holds the list items straight after it, at any depth, as a bullet parent
            # does (release 5.165, decision 766): a level under the top bullets'. A blank line or a line of text ends it.
            # The new task's own line is the capture's task already: the lines under it go under the new task, as before.
            stack = [(-1, b.i)]
    self_block = None
    if new_task and first:
        self_block = blocks[first.block] if first.block is not None else Block(-1, first.n, [first.n], None, None)
        self_block.is_self = True

    def ctx_tasks(b: Block) -> list[str]:
        own = _tasks_of([x for x in lines[b.owner].toks if not x.inside]) if b.owner is not None else []
        return own or (ctx_tasks(blocks[b.parent]) if b.parent is not None else b.heading.tasks if b.heading else [])

    def text_of(b: Block) -> str:
        base = lines[b.owner].level + 1 if b.owner is not None else 0
        parts = []
        for n in b.lines:
            L = lines[n]
            if n == b.owner:
                parts.append(clean(L.text, L.toks, names))
            else:
                parts.append("  " * max(0, L.level - base) + L.raw.strip() if L.is_list else L.raw.strip())
        return "\n".join(p for p in parts if p)

    reading_with = ReadWith(today, names, events)
    home_task = None if new_task else own

    def param_item(p: Token, b: Block, mine: Item | None, parent_item: Item | None) -> Item:
        """A parameter's card (decision 208): nearest first, a # in its sentence, the task item on its line, a # on its
        line, the task item it's listed under, the new task it's listed under, a # above, the capture's task."""
        L = lines[b.owner]
        up_block = blocks[b.parent] if b.parent is not None else None
        # A tie's # names its source: it isn't where the value goes, and it files nothing (decision 294).
        tied_line = p.op is not None and p.op.task_field in ties.FIELDS and is_tie(p.sentence)
        inner = [] if tied_line else _tasks_of([x for x in L.toks if x.inside and p.start <= x.start < p.until])
        on_line = _tasks_of([x for x in L.toks if not x.inside])
        above = ctx_tasks(b)
        if inner:
            where = [Where("task", t) for t in inner]
        elif mine and mine.kind == "task":
            where = [Where("item", mine.key)]
        elif not b.is_self and on_line:
            where = [Where("task", t) for t in on_line]
        elif parent_item and parent_item.kind == "task":
            where = [Where("item", parent_item.key)]
        elif b.is_self or (up_block and up_block.is_self):
            where = [Where("home")]
        else:
            where = [Where("task", t) for t in above] if above else [Where("home")] if home else []
        op = p.op
        v = Value() if p.problem else op.read(p.sentence, reading_with, op)
        it = Item(str(len(items)), b.i, op.kind if op else "param", p.sentence, L.raw, b.owner, [b.owner], False, tasks=inner or above, where=where,
                  label=p.label, op=op, value=v, key_date=v.key_date)
        it.title = (v.key_date.description or KIND_NAMES["date"]) if v.key_date else v.shown or p.sentence
        ov = (overrides or {}).get(it.key, {})
        it.on = not ov.get("off")
        if v.key_date and ov.get("title") is not None:
            it.title, it.changed = str(ov["title"]), True
        ids = [w.ref if w.kind == "task" else home_task if w.kind == "home" else None for w in where]
        # **agenda, (release 5.133, decision 543): the line's other words are its note, unless they're the task going on it.
        agendas = list(v.changes.get("agenda", ())) if op and op.task_field == "agenda" else []
        if op and op.task_field == "agenda" and not b.is_self and not (mine and mine.kind == "task"):
            it.note = clean(L.text, L.toks, names)
        own_agenda = bool(agendas and where) and all(i and set(agendas) <= {i} for i in ids)  # a task can't be on its own agenda
        filled = [value_now(names.records[i], op) if i in names.records else "" for i in ids] if op and not p.problem and not v.problem else []
        tie = (v.changes.get("ties") or {}).get(op.task_field) if op else None
        refused = [ties.problem_in(names.model, i or "", tie) for i in ids] if tie and names.model is not None else []
        it.problem = (p.problem or v.problem or ("" if where or it.note else "No task to put it on: it stays in the notes")
                      or ("A task can't be on its own agenda" if own_agenda else "")
                      or (f"{p.label} is already {filled[0]}: {'tie it in Edit task' if tie else 'change it with Update or Edit task'}" if filled and all(filled) else "")
                      or (refused[0] if refused and all(refused) else ""))
        if it.problem:
            it.on = False
        return it

    items: list[Item] = []
    for b in blocks:
        all_toks = lines[b.owner].toks if b.owner is not None else []
        params = [x for x in all_toks if x.kind == "param"]
        toks = [x for x in all_toks if x.kind != "param" and not x.inside]
        typ = next((x for x in toks if x.kind == "type"), None)
        # **project, beside another kind (release 5.220, decision 971): with **event, in either order, it's a plant event
        # that's a project; with **collection, or **task-routine, in either order, or after a note, an update or a decision,
        # its card says why it makes nothing.
        project = any(x.kind == "type" and x.project for x in toks)
        event = bool(typ and typ.event) or (project and any(x.kind == "type" and x.event for x in toks))
        clash = ("collection" if any(x.kind == "type" and x.collection for x in toks)
                 else "routine" if any(x.kind == "type" and x.routine for x in toks) else "")
        people = [x for x in toks if x.kind == "person"]
        parent_item = next((x for x in items if x.block == b.parent), None) if b.parent is not None else None
        text = text_of(b)
        mine = None
        # A line of parameters makes only their cards, unless the rest of it says more.
        if not b.is_self and (not params or typ or people or (toks and text)):
            kind = typ.item_type if typ else "task" if people else "note"
            it = Item(str(len(items)), b.i, kind, text, "\n".join(lines[n].raw for n in b.lines), b.owner if b.owner is not None else b.lines[0],
                      list(b.lines), b.owner is None, state=typ.state if typ else "", assignees=[x for x in people if not x.lead and not x.none],
                      leads=[x for x in people if x.lead and not x.none], none=any(x.none for x in people), tasks=ctx_tasks(b),
                      parent_item=parent_item.key if parent_item and parent_item.kind == "task" else None,
                      parent_self=b.parent is not None and blocks[b.parent].is_self, plant_event=event and kind == "task",
                      collection=bool(typ and typ.collection), project=project and kind == "task")
            if kind == "task":
                r = parse_capture(it.text, "new_task", today, names.people, labels, events)
                it.title = r.title or first_sentence(it.text) or "Untitled task"
                it.due, it.deadline, it.deadline_desc, it.urgent = _iso(r.due), _iso(r.deadline), r.deadline_desc, r.urgent
                it.labels, it.lead_hours, it.assignee_hours = list(r.labels), r.lead_hours, r.assignee_hours
                it.recurrence, it.reminder, it.start = r.recurrence, _iso(r.reminder), _iso(r.start)
                if typ and typ.routine and not it.recurrence:  # **task-routine, (release 5.167, decision 784)
                    it.recurrence = "Weekly"
                it.plant_event = it.plant_event or r.plant_event  # "plant event" in its block, as for the new task (M0059)
                # A plant event runs from its Start to its Due: the end date its own name made a Deadline ("Spring outage,
                # 3 to 14 Nov") is its Due.
                if it.plant_event and it.deadline and not it.due:
                    it.due, it.deadline, it.deadline_desc = it.deadline, None, ""
            else:
                it.title = first_sentence(_MARKER.sub("", it.text)) or (it.state if kind == "update" and it.state else "")
            # Where it goes. A task: under the item it's listed under, else the capture's task (or meeting, or new task),
            # and under each # task; with none, under Quick tasks. A note, update or decision: on each # task, else on the
            # task item it's listed under, else on the capture's task. A task in a sub-bullet with no # of its own goes
            # under the # task its parent bullet names, in the capture's task's place (release 5.120, decision 445).
            up = [Where("item", it.parent_item)] if it.parent_item else [Where("home")] if it.parent_self or home else []
            if kind == "task" and up and not it.parent_item and not it.parent_self and b.parent is not None and it.tasks and \
                    not _tasks_of([x for x in lines[b.owner].toks if not x.inside]):
                up = []
            if kind == "task":
                it.where = [*up, *(Where("task", t) for t in it.tasks)] or [Where("quick")]
            else:
                it.where = [Where("task", t) for t in it.tasks] if it.tasks else up
            # A note naming only the capture's own task is its own note, with no item of its own.
            if kind == "note" and own and it.tasks:
                it.where = [w for w in it.where if w.ref != own]
            if not (kind == "note" and own and it.tasks and not it.where):
                # A card's changes stay, even when the block is edited later.
                ov = (overrides or {}).get(it.key, {})
                it.on = not ov.get("off")
                if ov.get("title") is not None:
                    it.title = str(ov["title"])
                if ov.get("due") is not None:
                    it.due = str(ov["due"]) or None
                it.changed = ov.get("title") is not None or ov.get("due") is not None
                if kind != "task" and project:  # release 5.220 (decision 971): **closed, **project, makes no project
                    it.problem = PROJECT_CLASH["kind"]
                elif kind != "task" and not it.where:
                    it.problem = "Needs a #task to update" if kind == "update" else "No task to put it on: it stays in the notes"
                elif kind == "update" and not it.state and not it.text:
                    it.problem = "Nothing to update: add a state or some text"
                elif kind == "note" and not it.text:
                    it.problem = "Nothing under it yet"
                elif kind == "task" and it.project and (clash or it.recurrence):  # release 5.220 (decision 971)
                    it.problem = PROJECT_CLASH[clash or "routine"]
                if it.problem:
                    it.on = False
                items.append(it)
                mine = it
        for p in params:
            items.append(param_item(p, b, mine, parent_item))
    for it in items:  # a project with a **recurrence, or a **meeting, of its own (release 5.220, decision 971)
        why = _project_fields_clash(it, items) if it.kind == "task" and it.project and not it.problem else ""
        if why:
            it.problem, it.on = PROJECT_CLASH[why], False
    _settle(items, names, home_task)
    off = {k.lower() for k, v in ((overrides or {}).get(PEOPLE_KEY) or {}).items() if v is False}
    if off:  # an unticked new person (release 5.92): their @ makes no one, and the item is for no one yet
        for it in items:
            it.assignees = [x for x in it.assignees if x.id or x.name.lower() not in off]
            it.leads = [x for x in it.leads if x.id or x.name.lower() not in off]
    return Reading(lines, blocks, items, headings, self_block, unread_lines(lines), _new_people(lines, off),
                   first.n if first else None)


def _settle(found: list[Item], names: Names, own: str | None) -> None:
    """What the cards on one task come to together, with what it already has (decisions 297 and 299): all three of Start, Due
    and Duration, a routine task's Duration, someone with a share who isn't on it, and how many days a Duration's weeks are."""
    live = [x for x in found if x.kind == "param" and x.op and x.value and x.on and not x.problem]

    def known(it: Item, w: Where) -> tuple[Known, bool]:
        record = names.records.get(own if w.kind == "home" else w.ref) if w.kind != "item" else None
        mine = next((x for x in found if x.key == w.ref), None) if w.kind == "item" else None
        base = known_of(record) if record else Known()
        # A card this task stops for being a project changes nothing on it, so it counts for nothing beside it (5.344).
        near = [x for x in live if x is not it and w in x.where and not _project_keeps(x.op, x.value, base)]
        fields = {x.op.task_field for x in near}
        on_line = [p.id for p in (*mine.leads, *mine.assignees) if p.id] if mine else []
        added = [who.id for x in near for key in ("leads", "assignees") for who in x.value.changes.get(key, ()) if who.id]
        people = frozenset((*(base.people or ()), *on_line, *added)) if record or mine else None
        every = bool(record and record.calendar_days) or any(x.value.changes.get("calendar_days") for x in near)
        return replace(base, start=base.start or "start" in fields or bool(mine and mine.start), due=base.due or "due" in fields or bool(mine and mine.due),
                       routine=base.routine or "recurrence" in fields or bool(mine and mine.recurrence), people=people), every

    for it in live:
        facts = [known(it, w) for w in it.where]
        said = [stopped(it.op, it.value, k, names.person_name) for k, _ in facts]
        if said and all(said):
            it.problem, it.on = said[0], False
        elif "weeks" in it.value.changes:
            n = it.value.changes["weeks"]
            it.value = replace(it.value, shown=f"{it.value.shown} ({n * (7 if facts and facts[0][1] else names.week)} days)")
            it.title = it.value.shown


def self_fields(r: Reading, names: Names) -> SelfFields | None:
    """The new task's own first line: what its operators add to the new task's fields."""
    if not r.self_block or r.self_block.owner is None:
        return None
    L = r.lines[r.self_block.owner]
    off = {name.lower() for name, on in r.new_people if not on}
    people = [x for x in L.toks if x.kind == "person" and not x.none and not x.inside and (x.id or x.name.lower() not in off)]
    return SelfFields([x for x in people if x.lead], [x for x in people if not x.lead], _tasks_of([x for x in L.toks if not x.inside]), clean(L.text, L.toks, names), bool(L.toks),
                      any(x.kind == "type" and x.event for x in L.toks))


def list_level(line: str) -> int:
    """A line's list level, 0 for a top bullet, as ``read`` counts it (two spaces or a tab a level); -1 for a line that
    isn't a list item."""
    m = LIST_RE.match(line)
    return len(m.group(1).replace("\t", "  ")) // 2 if m else -1


def bullet_tree(lines: Sequence[str], at: int) -> tuple[int, int] | None:
    """The bullet tree a sub-bullet is in (release 5.120, decision 446): from its top bullet to the last line under that
    bullet, as (first line, line after the last), or None when line ``at`` isn't a sub-bullet. A line that isn't a list
    item, or is empty, ends the tree above and below, as it ends a block in ``read``."""
    if not 0 <= at < len(lines) or list_level(lines[at]) < 1:
        return None
    start = at
    while start > 0 and list_level(lines[start]) > 0 and list_level(lines[start - 1]) >= 0:
        start -= 1
    end = at + 1
    while end < len(lines) and list_level(lines[end]) > 0:
        end += 1
    return start, end


def line_kinds(r: Reading) -> dict[int, str]:
    """Each line's part, for the colours: "task", "note", "update" or "decision" (its item's kind), "date" or "param" (a
    parameter's own line), "self", "heading", or "off" (an item that's unticked or can't be made). Lines that stay in the
    notes aren't listed."""
    out: dict[int, str] = {}
    by_block: dict[int, Item] = {}
    for it in r.items:
        by_block.setdefault(it.block, it)
    for L in r.lines:
        if L.heading:
            out[L.n] = "heading"
        elif L.block is not None:
            b = r.blocks[L.block]
            it = by_block.get(L.block)
            out[L.n] = "self" if b.is_self else ("off" if not it.on else it.kind) if it and L.n in it.lines else ""
    if r.self_block and r.self_block.i == -1:
        out[r.self_block.owner] = "self"
    return {k: v for k, v in out.items() if v}


def parse_text(r: Reading, names: Names) -> str:
    """What Parse and populate reads for the capture's own fields: the lines that aren't items, with the new task's
    own operators taken out (its @ and # fill its fields when it's saved)."""
    item_blocks = {it.block for it in r.items if it.kind not in PARAM_KINDS}
    out = []
    for L in r.lines:
        if L.block is not None and L.block in item_blocks or L.heading:
            continue
        if r.self_block and L.n == r.self_block.owner:
            out.append(L.raw[:L.off] + clean(L.text, L.toks, names))
        elif any(x.kind == "param" for x in L.toks):  # a parameter's sentence is its own; the rest of its line isn't
            words_left = clean(L.text, L.toks, names)
            if words_left:
                out.append(L.raw[:L.off] + words_left)
        else:
            out.append(L.raw)
    return "\n".join(out)


# ---- # choosing the task (the knowledge base's phase 0, decisions 28 to 30; release 5.32) ----
@dataclass
class Section:
    """A task's part of the content text, when several # tasks split a note (decision 29): a # heading with the lines
    under it, or a note whose own line names a # task, outside any heading. ``task`` is the first task it names; the
    parts of one task are joined, in the order written. ``tasks`` is every task its lines' heading or note names, the
    first among them: a file added in it goes to each (release 5.165, decision 767)."""

    task: str
    lines: list[int]
    tasks: list[str] = field(default_factory=list)


#: A file's ``section`` when it's moved by hand to the capture of the lines under no # task (release 5.165, decision 767).
#: None, a file added outside any section, goes to every task the capture names.
UNFILED = ""


def named_tasks(r: Reading) -> list[str]:
    """The tasks the content text names with #, on a heading or on a line, each once, in the order they first appear.
    One fills the task picker (decision 28); two or more split a note (decision 29)."""
    return list(dict.fromkeys(x.id for L in r.lines for x in L.toks if x.kind == "task" and x.id))


def _line_tasks(r: Reading) -> list[list[str]]:
    """Each line's section's tasks, by line: its heading's, or the note's its block is in, before any heading; [] for a
    line under no # task."""
    by_block = {it.block: it for it in r.items if it.kind not in PARAM_KINDS}
    out: list[list[str]] = []
    heading: Heading | None = None
    for L in r.lines:
        heading = L.heading or heading
        tasks = list(heading.tasks) if heading and heading.tasks else []
        if not tasks and L.block is not None:
            b = r.blocks[L.block]
            while b.parent is not None:
                b = r.blocks[b.parent]
            it = by_block.get(b.i)
            if it and it.on and it.kind == "note" and it.tasks:
                tasks = list(it.tasks)
        out.append(tasks)
    return out


def sections(r: Reading) -> tuple[list[Section], list[int]]:
    """The content text by # task (decision 29): each task's section, and the lines under no # task. A line under a
    heading is its heading's first task's; before the first heading, a note block naming a # task (with the list items
    under it) is that task's, and anything else is under no task."""
    parts: dict[str, Section] = {}
    rest: list[int] = []
    for L, tasks in zip(r.lines, _line_tasks(r)):
        if tasks:
            sec = parts.setdefault(tasks[0], Section(tasks[0], [], []))
            sec.lines.append(L.n)
            sec.tasks.extend(t for t in tasks if t not in sec.tasks)
        else:
            rest.append(L.n)
    return list(parts.values()), rest


def section_tasks_at(r: Reading, line: int) -> list[str]:
    """The tasks of the section holding ``line`` (the text cursor's), every one its heading or note names: where a file
    added there goes in a split (decision 30, as release 5.165's decision 767 has it). [] outside any section."""
    per = _line_tasks(r)
    return list(per[line]) if 0 <= line < len(per) else []


def section_at(r: Reading, line: int) -> str | None:
    """The task whose section holds ``line`` (the text cursor's): where a file added there goes in a split (decision 30)."""
    return next((s.task for s in sections(r)[0] if line in s.lines), None)


def discussed(r: Reading, subject: str | None) -> bool:
    """Whether the notes discussed an agenda item's task: its heading has lines under it, or a ticked item names it."""
    return bool(subject) and (any(subject in h.tasks and h.block is not None for h in r.headings)
                              or any(it.on and subject in it.tasks for it in r.items))


# ---- typing aids: @ and # open a list that narrows as you type ----
@dataclass(frozen=True)
class Typing:
    sigil: str  # "@", "@L.", "#" or "**"; "" for a value list
    q: str
    start: int  # where the sigil starts, in the text before the cursor (a value list's name, where it has none)
    of: str = ""  # a value list's: the operator's ``lists``, "labels" or "agendas" (release 5.144)
    lead: str = ""  # a value list's: the space a pick puts in first, when none follows the operator's comma


@dataclass(frozen=True)
class Option:
    value: str  # what goes in after the sigil
    label: str
    sub: str = ""
    ref: str | None = None  # the person's or task's ID
    add: bool = False  # a new person, or a new label


#: A ``**name,`` sentence being typed, up to the cursor, with no ** after it (release 5.144): the name, the spaces after its
#: comma, and its words so far. ``_value_typing`` says whether the name has a value list.
_VALUE_TYPING = re.compile(r"(?:^|[\s(])\*\*([A-Za-z][^,*\n]{0,40}),( *)((?:(?!\*\*[A-Za-z])[^\n])*)\Z")


def typing(before: str, names: Names | None = None) -> Typing | None:
    """The @, @L., # or ** word being typed, from the text before the cursor in its line. A ** list (release 5.92) is for
    a name and its comma: once the comma's typed, the list goes. With ``names``, a ``**label,`` or ``**agenda,`` sentence
    has a list too, of the names it takes (release 5.144, ``_value_typing``); an @ or # word in it keeps its own list,
    unless it ran on past a comma or an "and" to words its list doesn't find."""
    s = _STAR_TYPING.search(before)
    if s:
        return Typing("**", s.group(2) or "", len(before) - len(s.group(1)) - len(s.group(2) or ""))
    m = _TYPING.search(before)
    sig = Typing(m.group(1), m.group(2), len(before) - len(m.group(1)) - len(m.group(2))) if m and len(m.group(2)) <= TYPING_LIMIT else None
    v = _value_typing(before, names) if names is not None else None
    if v is not None and (sig is None or (sig.start < v.start and not options(sig, names))):
        return v
    return sig


def _value_typing(before: str, names: Names) -> Typing | None:
    """The name being typed in a ``**label,`` or ``**agenda,`` sentence (release 5.144, decisions 620 and 623): the words
    after its comma, or after the last comma, ";", "&" or "and" in them, unless the whole of them starts a name on its
    list, since a label or a title may hold "and" or a comma. None once the sentence has ended (a parameter's value is one
    sentence, decision 204), when the operator has no list, or when the name starts with @ or #, whose lists are their own."""
    m = _VALUE_TYPING.search(before)
    op = _op_of(_norm(m.group(1)), names) if m else None
    if op is None or not op.lists:
        return None
    rest, start = m.group(3), m.start(3)
    if len(sentences(_one_word(rest, names) + " x")) > 1:  # "x": a full stop at the cursor ends it too
        return None
    lead = "" if m.group(2) or rest else " "
    if _NAME_SEP.search(rest) and not re.search(r"(?:^|\s)[@#]", rest) and _starts_one(rest, op.lists, names):
        return Typing("", rest, start, op.lists, lead)
    q = _NAME_SEP.split(rest)[-1]
    if q[:1] in ("@", "#") or len(q) > TYPING_LIMIT:
        return None
    return Typing("", q, start + len(rest) - len(q), op.lists, lead)


def _starts_one(q: str, lists: str, names: Names) -> bool:
    """Whether ``q`` starts a name on the list, which may hold "and" or a comma."""
    low = q.lower()
    if lists == "labels":
        every: Iterable[str] = names.labels
    else:
        every = ("Today", *(n for p in names.active for n in (p.name, *p.aliases)), *(x.title for x in names.tasks.values() if x.open))
    return any(n.lower().startswith(low) for n in every)


def _label_list(q: str, names: Names) -> list[Option]:
    """The ``**label,`` list (release 5.144, decision 621): the labels a label picker offers (active ones, a sublabel
    shown under its parent, "Production line › Line 1", and a parent never on its own), matched as the @ list matches
    names, by a label's words and its parent's. A name that isn't a label offers to make it, as Save will."""
    m = names.model
    if m is not None:
        known = [(lb.name, m.parent_label(lb.name) or "", ", ".join(k for k in lb.keywords if k.lower() != lb.name.lower()))
                 for lb in m.active_labels() if not m.is_parent_label(lb.name)]
    else:
        known = [(n, "", "") for n in names.labels]
    found = _ranked(q, [(x, (x[0], f"{x[1]} {x[0]}") if x[1] else (x[0],), ()) for x in known])  # "prod" finds Line 1, as the picker does
    out = [Option(name, f"{parent} › {name}" if parent else name, keywords) for name, parent, keywords in found][:8]
    typed = q.strip()
    if typed and not any(typed.lower() == n.lower() for n in names.labels):
        out.append(Option(typed, f"Create label “{typed}”", "Made when you save", add=True))
    return out


def _agenda_list(q: str, names: Names, today: date | None = None) -> list[Option]:
    """The ``**agenda,`` list (release 5.144, decision 621): what the agenda picker offers. Before typing: Today, the open
    meetings, then people, as the @ list has them. Typing: Today, people and any open task, matched as the @ and # lists
    match them, the names that start with what's typed first, then a person ahead of a task, as a bare name is read
    (decision 541). You aren't on it: your own agenda is Today (decision 542). A name that's on no list finds nothing, as
    in the # list: an agenda is never a new person.

    With ``today`` (release 5.238, decision 1050), a meeting already held (``Model.meeting_held``) isn't listed before
    typing: only the meetings to come are. Typing finds it after the rest, in its rank order, with when it was held as its
    grey part, and the cut at eight comes after that, so it never pushes out a live one. With no day, the list is as before."""
    people = [p for p in names.active if not p.me]
    m = names.model
    dated = m is not None and today is not None
    if not q.strip():
        meetings = [t for t in (m.meetings_to_come(today) if dated else m.open_meetings()) if t.id in names.tasks] if m is not None else []
        return ([Option("Today", "Today", "Your own agenda")] + [Option(t.title, t.title, "Meeting", t.id) for t in meetings]
                + [Option(p.name, p.name, " · ".join(["Person", *p.aliases]), p.id) for p in people][:7])
    tasks = [x for x in names.tasks.values() if x.open]
    found = _ranked(q, [("today", ("Today",), ()), *((p, (p.name, *p.aliases), ()) for p in people),
                        *((x, (x.title, x.id), ancestor_titles(m, x.id)) for x in tasks)])
    held: dict[str, str] = {}
    if dated:
        held = {x.id: words for x in found if isinstance(x, RefTask) and x.id in m.tasks and (words := m.meeting_held(m.tasks[x.id], today))}
        found = [x for x in found if not (isinstance(x, RefTask) and x.id in held)] + [x for x in found if isinstance(x, RefTask) and x.id in held]
    out = []
    for x in found[:8]:
        if x == "today":
            out.append(Option("Today", "Today", "Your own agenda"))
        elif isinstance(x, RefTask):
            meeting = m is not None and x.id in m.tasks and m.tasks[x.id].meeting
            out.append(Option(x.title, x.title, held.get(x.id) or ("Meeting" if meeting else ""), x.id))
        else:
            out.append(Option(x.name, x.name, " · ".join(["Person", *x.aliases]), x.id))
    return out


def inserted(t: Typing, option: Option) -> str:
    """What a pick puts in for what's typed: the sigil, the name and a space. A value list's pick is what the @ or # list
    would put in, @ for a person and # for a task, so the line reads as if typed so (release 5.144, decision 622); a label,
    a new one or Today goes in as it is."""
    return t.lead + _sigil(t, option) + option.value + " "


def remembered(t: Typing, option: Option) -> str | None:
    """The key a pick's ID is kept under, ahead of names alike ("@tom becker", "#rigging plan"), or None for a pick with
    no ID."""
    if not option.ref:
        return None
    return (_sigil(t, option) if t.of else "#" if t.sigil == "#" else "@") + option.value.lower()


def _sigil(t: Typing, option: Option) -> str:
    if t.of == "agendas" and option.ref:
        return "@" if is_person(option.ref) else "#"
    return t.sigil


def _words(name: str) -> set[str]:
    """A name's words, in lower case: split at spaces, and at anything that isn't a letter or a digit ("pump-seal" gives
    "pump-seal", "pump" and "seal")."""
    low = name.lower()
    return {w for w in (*low.split(), *re.split(r"[\W_]+", low)) if w}


def _rank(q: str, own: Sequence[str], path: Sequence[str] = ()) -> int | None:
    """Where a name comes in the list for what's typed, or None when it doesn't match (round 7's decisions 325 and 326):
    0, one of ``own`` is what's typed; 1, one starts with it, its space too; 2, every word typed starts a word of ``own``,
    in any order; 3, the same with the words of the names on its ``path``, one of them at least in ``own``."""
    ql = q.lower()
    s = ql.strip()
    if not s:
        return 1
    names = [n.lower() for n in own if n]
    if s in names:
        return 0
    if any(n.startswith(ql) for n in names):
        return 1
    typed = s.split()
    mine = set().union(*map(_words, names)) if names else set()
    if _each_its_own(typed, mine):
        return 2
    above = set().union(*(_words(n) for n in path if n)) if path else set()
    if above and any(w.startswith(t) for t in typed for w in mine) and _each_its_own(typed, mine | above):
        return 3
    return None


def _each_its_own(typed: Sequence[str], words: set[str]) -> bool:
    """Whether each word typed starts a different one of ``words``: "rigging plan r" doesn't match "Rigging plan", whose
    two words the first two took. The longest typed words choose first, and each takes the shortest word it starts."""
    free = sorted(words, key=lambda w: (len(w), w))
    for t in sorted(typed, key=len, reverse=True):
        w = next((w for w in free if w.startswith(t)), None)
        if w is None:
            return False
        free.remove(w)
    return True


def _ranked(q: str, candidates: Sequence[tuple[Any, Sequence[str], Sequence[str]]]) -> list[Any]:
    """The candidates that match ``q``, best first and in their own order within a rank, or none when a space follows a
    whole name that no other name goes on from: the name is finished (decision 326)."""
    if q.endswith(" "):
        ql = q.lower()
        every = [n.lower() for _, own, _ in candidates for n in own if n]
        if ql.strip() in every and not any(n.startswith(ql) for n in every):
            return []
    ranks = [(r, i, c) for i, (c, own, path) in enumerate(candidates) if (r := _rank(q, own, path)) is not None]
    return [c for _, _, c in sorted(ranks, key=lambda x: (x[0], x[1]))]


def ancestor_titles(m: Any, task_id: str) -> list[str]:
    """The names on a task's path, every parent's and theirs, which its words may match too (decision 325)."""
    if m is None or task_id not in m.tasks:
        return []
    return [m.tasks[a].title for a in m.ancestors_of(task_id) if a in m.tasks]


def task_matches(q: str, tasks: Iterable[tuple[str, str]], path: Callable[[str], Sequence[str]]) -> list[str]:
    """The IDs of ``tasks`` (each its ID and title, in their own order) that match what's typed, best first: the # list's
    matching (round 7's item 91, decisions 325 and 326), which every list a task is picked from shares since release 5.103.
    Each word typed starts a word of the task's name or ID, in any order, or of a name on its ``path``; names that start
    with what's typed come first, then names with every word, then those found through their path. A space after a whole
    name that no other name goes on from finds nothing: in the content text, the name is finished. A search box strips
    what's typed first, so that never happens there."""
    typed = q.strip()
    return _ranked(q, [(task_id, (title, task_id), path(task_id) if typed else ()) for task_id, title in tasks])


def options(t: Typing, names: Names, today: date | None = None) -> list[Option]:
    """The list for what's being typed: open tasks for #; people for @ and @L., then @__ and "Add … to people". Words
    after a space go on narrowing it, matching the start of any word of a name, in any order; a task's words also match
    the names on its path (round 7's item 91, release 5.74). ``today``, the computer's day, goes only to the ``**agenda,``
    list, which leaves out a meeting already held until it's typed (release 5.238, decision 1050); with none it's as before."""
    q = t.q.lower()
    if t.of == "labels":
        return _label_list(t.q, names)
    if t.of == "agendas":
        return _agenda_list(t.q, names, today)
    if t.sigil == "**":
        return star_options(t.q, names)
    if t.sigil == "#":
        if not q and names.model is not None:  # "#" alone: the top-level tasks, in the tree's order, to walk down from (decision 313)
            # Since release 5.221 (decision 992) the open projects first, at any depth, then the other top-level tasks.
            from docrepo.project_lists import projects_then_tops

            projects, tops = projects_then_tops(names.model)
            shown = [names.tasks[x] for x in (*projects, *tops) if x in names.tasks]
            return [Option(x.title, x.title, ref=x.id) for x in shown if x.open]
        found = task_matches(t.q, [(x.id, x.title) for x in names.tasks.values() if x.open], lambda i: ancestor_titles(names.model, i))
        return [Option(names.tasks[i].title, names.tasks[i].title, ref=i) for i in found][:8]
    found = _ranked(t.q, [(p, (p.name, *p.aliases), ()) for p in names.active])
    out = [Option(p.name, p.name + (" (me)" if p.me else ""), ", ".join(p.aliases), p.id) for p in found][:7]
    if t.sigil == "@" and "__".startswith(q or "_"):
        out.append(Option("__", "@__  no one yet", "A task to assign later"))
    if q and re.fullmatch(r"[a-z][a-z'-]*", q) and not any(n.lower() == q for p in names.people for n in (p.name, *p.aliases)):
        out.append(Option(t.q, f"Add “{t.q}” to people", "Added when you save", add=True))
    return out


#: The overrides' key for the new people's ticks (release 5.92): {name: False} for each one unticked.
PEOPLE_KEY = "people"
#: A ** with a word after it: the start of an operator, read or not. ``**bold**`` closes, and isn't one.
_STAR_WORD = re.compile(r"(?:^|(?<=[\s(]))\*\*(?=[A-Za-z])")
_BOLD = re.compile(r"\*\*[^*\n]+\*\*")


def unread_lines(lines: Sequence[Line]) -> list[tuple[int, str]]:
    """The lines with a ** that started no operator (release 5.92, the review's F6): ``**Tom to book the crane`` reads as
    plain text, so its card says so. A ``**bold**`` pair isn't one, and a ** whose name isn't a field already has a card."""
    out = []
    for L in lines:
        text = _BOLD.sub(lambda m: " " * len(m.group(0)), L.text)
        starts = {x.start for x in L.toks if x.kind in ("param", "type")}
        if any(m.start() not in starts for m in _STAR_WORD.finditer(text)):
            out.append((L.n, L.raw.strip()))
    return out


def _new_people(lines: Sequence[Line], off: set[str]) -> list[tuple[str, bool]]:
    """Each name an @ makes a new person of, once, as first typed, with whether it's still ticked (release 5.92)."""
    seen: dict[str, str] = {}
    for L in lines:
        for x in L.toks:
            if x.kind == "person" and not x.id and not x.none and x.name and x.name.lower() not in seen:
                seen[x.name.lower()] = x.name
    return [(name, low not in off) for low, name in seen.items()]


#: What each ** kind and field looks like in use (release 5.92): the ** list's second line, the Keys dialog's Syntax tab
#: and the README's table. Each one reads with no problem (``tests/test_star_syntax.py``).
STAR_EXAMPLES = {
    "task": "**task, Book the crane for Tuesday",
    "note": "**note, The crane vendor called back",
    "update": "**update, Crane booked for Tuesday",
    "decision": "**decision, We hire the bigger crane",
    "event": "**event, Turnaround from 3 to 21 Nov",
    "collection": "**collection, Job aids",
    "project": "**project, Fan gearbox replacement",
    "task-routine": "**task-routine, Check the seals",
    "closed": "**closed, The seals are fitted",
    "in progress": "**in progress, Drawings started",
    "parked": "**parked, Waiting for the vendor",
    "not started": "**not started, Back to the start",
    "start": "**start, 2 Nov",
    "due": "**due, 5 Nov",
    "deadline": "**deadline, 20 Nov",
    "deadline description": "**deadline description, The audit",
    "reminder": "**reminder, 4 Nov",
    "repeat until": "**repeat until, 31 Dec",
    "key date": "**key date, trial run 1 to 5 Dec, plant activity",
    "lead": "**lead, @Tom",
    "assignee": "**assignee, @Mike",
    "lead hours": "**lead hours, 8",
    "assignee hours": "**assignee hours, 2 h a day",
    "duration": "**duration, 10 days",
    "weekends": "**weekends, yes",
    "involvement": "**involvement, Mike 50%",
    "title": "**title, Crane booking",
    "description": "**description, The crane for the impeller lift",
    "latest update": "**latest update, Waiting on the vendor's quote",
    "state": "**state, parked",
    "priority": "**priority, high",
    "recurrence": "**recurrence, weekly",
    "urgent": "**urgent, yes",
    "plant event": "**plant event, yes",
    "meeting": "**meeting, yes",
    "label": "**label, Safety",
    "parent": "**parent, #Installation",
    "agenda": "**agenda, @Tom and #Business team meeting",
    "today": "@Mike book the crane **today",
}


def star_name(op: Operator) -> str:
    """An operator's name in the ** list: its first full name ("task", not "t")."""
    return next((n for n in op.names if len(n) > 1), op.names[0])


def star_options(q: str, names: Names) -> list[Option]:
    """The ** list (release 5.92): the kinds first, then the fields (with the reference fields from Settings), each with
    its example; what's typed narrows it by any of its names. Choosing one puts in "**name, ", or "**today " for a name
    with no sentence (release 5.147)."""
    kinds = [op for op in OPERATORS if op.item and not op.gone]
    fields = [op for op in OPERATORS if not op.item and not op.gone]
    every = [*kinds, *fields, *names.field_ops.values()]
    found = _ranked(q, [(op, op.names, ()) for op in every]) if q.strip() else every
    out = []
    for op in found:
        name = star_name(op) if not op.reference else op.label.lower()
        kind = KIND_NAMES.get(op.item, "Update") if op.item else "Field"
        example = STAR_EXAMPLES.get(name) or (f"**{name}, 4471" if op.reference else "")
        comma = "" if op.alone else ","
        out.append(Option(f"{name}{comma}", f"**{name}{comma}", f"{kind}: {example}" if example else kind))
    return out


def syntax_rows(names: Names | None = None) -> list[tuple[str, str, str, str]]:
    """Every ** name, for the Keys dialog's Syntax tab and the README (release 5.92): (its name, its other names, what it
    makes or fills, its example). Kinds first, then fields, then the reference fields named in Settings."""
    rows = []
    for op in OPERATORS:
        if op.gone:
            continue
        name = star_name(op)
        others = ", ".join(f"**{n}," for n in op.names if n != name and n not in op.quiet)
        what = (op.what or f"{KIND_NAMES.get(op.item, 'Item')}" + (f", {op.state}" if op.state else "") + (", a plant event" if op.event else "")
                if op.item else op.what or op.label + (" (adds to the list)" if op.adds else ""))
        rows.append((f"**{name}{'' if op.alone else ','}", others, what, STAR_EXAMPLES.get(name, "")))
    for op in (names.field_ops.values() if names else ()):
        rows.append((f"**{op.label.lower()},", "", f"{op.label} (a reference field, from Settings)", f"**{op.label.lower()}, 4471"))
    return rows


def readme_table() -> str:
    """The README's table of ** names (release 5.92): ``tests/test_star_syntax.py`` fails when the README's isn't this."""
    out = ["| Name | Also | Makes or fills | Example |", "|---|---|---|---|"]
    for name, others, what, example in syntax_rows():
        out.append(f"| `{name}` | {' '.join(f'`{x.strip()}`' for x in others.split(', ')) if others else ''} | {what} | `{example}` |")
    return "\n".join(out)


# ---- capture.md: each @ and # with its ID ----
def _stored(x: Token, names: Names) -> str | None:
    if x.kind == "person" and x.id:
        return f"@{'L.' if x.lead else ''}[{names.person_name(x.id)}]({x.id})"
    if x.kind == "task" and x.id:
        return f"#[{names.task_title(x.id)}]({x.id})"
    return None


def store(text: str, names: Names, formatted: bool = False) -> str:
    """The content text as capture.md keeps it: each @ and # as its name and ID. ``formatted``: the text is markup, and
    its marks stay as they are around each name."""
    out = []
    for line in text.split("\n"):
        h = markup.heading_of(line) if formatted else None
        if h and markup.has_file_links(line):  # a heading that links to a file (release 5.324): its links are kept
            segs = []
            for words, target in markup.heading_segments(line[h[0] + 1:]):
                for x in reversed(scan(words, names)):
                    words = words[:x.start] + (_stored(x, names) or words[x.start:x.end]) + words[x.end:]
                segs.append((words, target))
            out.append(f"{'#' * h[0]} {markup.heading_marked(segs)}")
            continue
        if h:  # a heading's words are kept as typed, without marks (release 5.28)
            level, words = h
            parts, at = [], 0
            for x in scan(words, names):
                parts.append(words[at:x.start])
                parts.append(_stored(x, names) or words[x.start:x.end])
                at = x.end
            out.append(f"{'#' * level} {''.join(parts)}{words[at:]}")
            continue
        if formatted and markup.placed_of(line):  # a picture or a file among the words (release 5.255): as it is
            out.append(line)
            continue
        if formatted:
            m = markup.LIST_LINE.match(line)
            head, rest = (line[:m.end()], line[m.end():]) if m else ("", markup.text_of(line))
            words = "".join(t for t, _, _ in markup._segments(rest))
            spans = [(x.start, x.end, s) for x in scan(words, names) if (s := _stored(x, names))]
            if not spans:
                out.append(line)
            else:
                new = markup.replace_spans(rest, spans)
                out.append(head + new if m else markup.escape_heading(markup.escape_line_start(new)))
        else:
            m = LIST_RE.match(line)
            head, rest = (line[:m.end()], line[m.end():]) if m else ("", line)
            parts, at = [head], 0
            for x in scan(rest, names):
                parts.append(rest[at:x.start])
                parts.append(_stored(x, names) or rest[x.start:x.end])
                at = x.end
            out.append("".join(parts) + rest[at:])
    return "\n".join(out)


def unstore(text: str) -> str:
    """The content text as it's shown and edited: ``@[Tom Becker](P003)`` reads ``@Tom Becker``."""
    return STORED.sub(lambda m: m.group(1) + m.group(2), text)


def refs_of(text: str) -> dict[str, str]:
    """The names and IDs kept in a capture's text, to keep its links when it's edited: {"@tom becker": "P003", …}."""
    return {("#" if m.group(1) == "#" else "@") + m.group(2).lower(): m.group(3) for m in STORED.finditer(text)}


def words(text: str, names: Names) -> str:
    """The content text without its operators, for a capture's title. A line of parameters only gives its name and
    sentence: a capture of nothing else is still called something."""
    out = []
    for line in text.split("\n"):
        m = LIST_RE.match(line)
        head, rest = (line[:m.end()], line[m.end():]) if m else ("", line)
        toks = scan(rest, names)
        left = clean(rest, toks, names) if toks else line
        p = next((x for x in toks if x.kind == "param"), None)
        if p and not left:
            said = rest[p.start + 2:p.until]
            left = said[:1].upper() + said[1:]
        out.append(head + left if toks else line)
    return "\n".join(out)


def without_params(text: str, names: Names) -> str:
    """The content text without its parameters and their sentences, for a new task's title and description: a line of
    parameters only goes, and any other line stays as it is."""
    out = []
    for line in text.split("\n"):
        m = LIST_RE.match(line)
        head, rest = (line[:m.end()], line[m.end():]) if m else ("", line)
        toks = scan(rest, names)
        if not any(x.kind == "param" for x in toks):
            out.append(line)
            continue
        left, at = [], 0
        for x in toks:
            if x.kind == "param":
                left.append(rest[at:x.start])
                at = x.until
        kept = re.sub(r"\s+", " ", "".join(left) + rest[at:]).strip()
        if kept:
            out.append(head + kept)
    return "\n".join(out)


def _project_fields_clash(it: Item, items: Sequence[Item]) -> str:
    """Why a ``**project,`` task item can't be one for the fields its own parameters give it (release 5.220, decision
    971): "routine" for a Recurrence, "meeting" for Meeting yes; "" when neither. A parameter unticked, or with a problem
    of its own, gives it nothing."""
    for p in items:
        if p.kind not in PARAM_KINDS or p.op is None or p.value is None or p.problem or not p.on or Where("item", it.key) not in p.where:
            continue
        given = p.value.changes.get(p.op.task_field)
        if p.op.task_field == "recurrence" and given:
            return "routine"
        if p.op.task_field == "meeting" and given:
            return "meeting"
    return ""


def card_name(it: Item) -> str:
    """What an item's card is called: Plant event, Collection or Project for those kinds (a plant event that's a project
    is both), else its kind, with an update's state."""
    if it.plant_event:
        return "Plant event and project" if it.project else "Plant event"
    if it.collection:
        return "Collection"
    if it.project:
        return "Project"
    return KIND_NAMES[it.kind] + (f" {it.state}" if it.state else "")


def item_text(it: Item, names: Names) -> str:
    """An item in words, as the test vectors list it (the mockup's ``itemText``)."""
    where = ", ".join("quick" if w.kind == "quick" else "home" if w.kind == "home" else f"item {w.ref}" if w.kind == "item" else w.ref or "" for w in it.where)
    on = f" [{where}]" if where else ""
    if it.kind in PARAM_KINDS:
        kd = it.key_date
        said = key_date_text(kd) if kd else f"{it.value.shown}." if it.value and it.value.shown else ""
        more = f"{it.problem}." if it.problem and not (kd and kd.problem == it.problem) else ""
        return f"{it.label}: {' '.join(x for x in (said, more) if x)}{on}"
    name = card_name(it)
    who = lambda xs: ", ".join(names.person_name(x.id) if x.id else x.name for x in xs)  # noqa: E731
    facts = [] if it.kind != "task" else [it.start and f"start {it.start}", it.due and f"due {it.due}", it.deadline and f"deadline {it.deadline}",
                                          it.recurrence and f"recurrence {it.recurrence}",
                                          it.assignees and f"for {who(it.assignees)}", it.leads and f"lead {who(it.leads)}"]
    tail = "".join(f" {f}" for f in facts if f)
    return f'{name} "{it.title if it.kind == "task" else it.text}"{tail}{f" {it.problem}." if it.problem else ""}{on}'
