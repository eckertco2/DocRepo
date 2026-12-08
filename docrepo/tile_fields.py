"""A tile's fields (release 5.248, the design workspace's ``docs/mods/notes-tasks-plan.md``, release B: decisions 1088 to
1091), with no Qt.

A tile (release 5.245's: a task drawn on a line, ``docrepo.ui.tile_edit``) has three bubbles after its name while the caret
is on it: **Who** (its assignees), **Due** (a day, typed in words, decision 1089) and **⋯**, the ``**`` list's other
fields: Lead, Today, an agenda, Urgent, labels, a key date and Start. Each of ⋯'s picks is a ``Pick``; the three together
are a tile's ``Fields``.

- **A tile to make** keeps its fields with its line, as its item line's operators (decision 1083), so the capture
  window's Save reads them as it reads any item (``items.read``) and a page's making reads them too
  (``edits.make_tiles``)::

      - **task, @[Tom Becker](P003) Book the crane **due, 2026-12-11. **today

  Its people are written in the stored form a picked name has (``items.STORED``), its days as docs.db keeps them, so a
  line kept for a day or a draft reads the same later. ``line_words`` writes them round the name; ``split`` reads them
  back off a line, leaving the name, and leaves the line as its name when what follows it isn't fields as written here.
- **A made tile**'s fields are its task's, read from the model and changed through ``edits`` (``docrepo.ui.tile_bubbles``).

``details`` is Task details' words (decision 1091), "Tom · Fri 11 Dec", which release J's copy will use too.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date

from docrepo import markup
from docrepo.due_words import read_due, shown_iso

#: ⋯'s kinds, in the order its list offers them (decision 1088).
KINDS = ("lead", "today", "agenda", "urgent", "label", "key date", "start")
#: Each kind as its list and its pill name it.
KIND_LABELS = {"lead": "Lead", "today": "Today", "agenda": "Agenda", "urgent": "Urgent", "label": "Label", "key date": "Key date",
               "start": "Start"}
#: What each kind does, under it in ⋯'s list.
KIND_TIPS = {"lead": "Who leads it: one of the people", "today": "Puts it on Today", "agenda": "Puts it on a person's, a meeting's or a task's agenda",
             "urgent": "Urgent within its priority", "label": "A label, as Edit task's", "key date": "A key date, such as 15 Dec crane lift",
             "start": "Its Start, in words"}
#: The other names a kind may be typed as.
_KIND_NAMES = {"leads": "lead", "agendas": "agenda", "labels": "label", "keydate": "key date", "start date": "start"}
#: Kinds a tile has once at most: a new pick replaces the one it had.
_ONCE = ("lead", "today", "urgent", "start")
#: What ⋯ says when its words name no kind.
NO_KIND = "Type a kind first: lead, today, agenda, urgent, label, key date or start"
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


@dataclass(frozen=True)
class Pick:
    """One of ⋯'s picks. ``words``: a lead's or a person agenda's name, a task agenda's title (or "" when it isn't known),
    a label, a key date's sentence (its days as docs.db keeps them) or Start's day ("2026-12-14"). ``ref``: a lead's or
    an agenda's person or task ID ("" for a person agenda read off a line, found by name when it's made)."""

    kind: str
    words: str = ""
    ref: str = ""


@dataclass(frozen=True)
class Fields:
    """A tile's fields: ``who``, its assignees as (person ID, name); ``due``, "2026-12-11" or ""; ``more``, ⋯'s picks in
    the order they were picked."""

    who: tuple[tuple[str, str], ...] = ()
    due: str = ""
    more: tuple[Pick, ...] = field(default_factory=tuple)

    def __bool__(self) -> bool:
        return bool(self.who or self.due or self.more)

    def of(self, kind: str) -> list[Pick]:
        return [p for p in self.more if p.kind == kind]

    @property
    def lead(self) -> Pick | None:
        return next(iter(self.of("lead")), None)

    @property
    def today(self) -> bool:
        return bool(self.of("today"))

    def with_pick(self, pick: Pick) -> Fields:
        """``pick`` added: a kind a tile has once replaces the one it had; the same agenda, label or key date isn't added twice."""
        if pick.kind in _ONCE:
            kept = [p for p in self.more if p.kind != pick.kind]
        else:
            kept = [p for p in self.more if p != pick and not (pick.ref and p.kind == pick.kind and p.ref == pick.ref)]
        return replace(self, more=(*kept, pick))

    def without(self, pick: Pick) -> Fields:
        return replace(self, more=tuple(p for p in self.more if p != pick))

    def with_today(self, on: bool) -> Fields:
        return self.with_pick(Pick("today")) if on else replace(self, more=tuple(p for p in self.more if p.kind != "today"))

    # -- kept on the tile's block, while it's typed --
    def dumps(self) -> str:
        return json.dumps({"who": [list(w) for w in self.who], "due": self.due,
                           "more": [[p.kind, p.words, p.ref] for p in self.more]}, ensure_ascii=False)

    @staticmethod
    def loads(text: str | None) -> Fields:
        """Fields as ``dumps`` kept them; empty ones for anything else."""
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            return Fields()
        if not isinstance(data, dict):
            return Fields()
        try:
            who = tuple((str(pid), str(name)) for pid, name in data.get("who") or ())
            more = tuple(Pick(str(k), str(w), str(r)) for k, w, r in data.get("more") or () if k in KINDS)
            due = str(data.get("due") or "")
        except (TypeError, ValueError):
            return Fields()
        return Fields(who, due if _ISO.match(due) else "", more)


# ---- what each pill says ----
def who_words(f: Fields) -> str:
    """Who's pill: the assignees' names, "Tom Becker, Priya Shah"; "" for no one."""
    return ", ".join(name for _pid, name in f.who)


def due_words(f: Fields, today: date) -> str:
    """Due's pill: "Fri 11 Dec"; "" for none."""
    return shown_iso(f.due, today)


def pick_words(p: Pick, today: date, title: Callable[[str], str] | None = None) -> str:
    """A pick's pill: "Lead: Tom Becker", "Today", "Agenda: Rigging plan", "Urgent", "Label: rigging", "Key date: Fri 18
    Dec crane lift", "Start: Mon 14 Dec". ``title``: a task's title, by its ID, for an agenda read off a line."""
    name = KIND_LABELS.get(p.kind, p.kind)
    if p.kind in ("today", "urgent"):
        return name
    if p.kind == "start":
        return f"{name}: {shown_iso(p.words, today)}"
    if p.kind == "key date":
        return f"{name}: {key_date_shown(p.words, today)}"
    words = p.words or (title(p.ref) if title and p.ref else p.ref)
    return f"{name}: {words}"


def key_date_shown(sentence: str, today: date) -> str:
    """A key date's sentence with its days as the task page writes them: "Fri 18 Dec crane lift"."""
    return re.sub(r"\d{4}-\d{2}-\d{2}", lambda m: shown_iso(m.group(0), today), sentence)


def first_name(name: str) -> str:
    return name.split()[0] if name.split() else name


def details(people: Sequence[str], due: str, today: date, closed: bool = False) -> tuple[str, bool]:
    """Task details' words for a tile (decision 1091): its people's first names, then its Due, "Tom · Fri 11 Dec"; and
    whether it's overdue (a Due before today on a task that isn't closed). "" when there's nothing to say."""
    names = list(dict.fromkeys(first_name(n) for n in people if n.strip()))
    shown = shown_iso(due, today) if due else ""
    text = " · ".join(x for x in (", ".join(names), shown) if x)
    try:
        overdue = bool(due) and not closed and date.fromisoformat(due) < today
    except ValueError:
        overdue = False
    return text, overdue


def field_people(f: Fields) -> list[str]:
    """A tile to make's people, for Task details: its lead first, then its assignees."""
    lead = f.lead
    return [*([lead.words] if lead and lead.words else []), *(name for _pid, name in f.who)]


# ---- ⋯'s words ----
def kind_of(words: str) -> str:
    """The kind ⋯'s words start with ("lead, Tom": "lead"), or ""."""
    head = words.split(",", 1)[0].strip().lstrip("*").strip().lower()
    head = _KIND_NAMES.get(head, head)
    return head if head in KINDS else ""


def _person(name: str, people: Sequence[tuple[str, str]]) -> tuple[str, str] | None:
    """A person on ``people`` ((name, ID), names and aliases) by name, in any case, or by the start of one name alone."""
    low = name.strip().lstrip("@").strip().lower()
    if not low:
        return None
    exact = [(n, pid) for n, pid in people if n.lower() == low]
    if exact:
        return exact[0]
    starts = {pid: n for n, pid in people if n.lower().startswith(low)}
    return next(iter(starts.items()))[::-1] if len(starts) == 1 else None


def read_more(words: str, today: date, *, people: Sequence[tuple[str, str]] = (), person_name: Callable[[str], str] = str,
              me: str = "", tasks: Sequence[tuple[str, str]] = (), labels: Sequence[str] = ()) -> tuple[Pick | None, str]:
    """⋯'s words as a pick, and what to say: "lead, Tom", "today", "agenda, Rigging plan", "urgent", "label, rigging",
    "key date, 15 Dec crane lift", "start, mon". ``people``: (name or alias, ID), as ``items.Names.person_names`` has
    them; ``person_name`` a person's name by ID; ``me`` your own ID (your agenda is Today); ``tasks`` (title, ID) of the
    open tasks; ``labels`` the labels there are. None and the reason when they can't be read; None and "" for no words."""
    from docrepo import items

    said = " ".join(words.split())
    if not said:
        return None, ""
    kind = kind_of(said)
    if not kind:
        return None, NO_KIND
    value = said.split(",", 1)[1].strip().rstrip(".").strip() if "," in said else ""
    if kind in ("today", "urgent"):
        return Pick(kind), KIND_LABELS[kind]
    if not value:
        return None, f"Then a comma and the {KIND_LABELS[kind].lower()}"
    if kind == "lead":
        hit = _person(value, people)
        if hit is None:
            return None, f"Not on the people list: {value}"
        p = Pick("lead", person_name(hit[1]), hit[1])
        return p, pick_words(p, today)
    if kind == "agenda":
        if value.lower() == "today":
            return Pick("today"), "Today"
        title = value.lstrip("#").strip()
        task = next((tid for t, tid in tasks if t.lower() == title.lower() or tid.lower() == title.lower()), None)
        hit = None if value.startswith("#") or task else _person(value, people)
        if hit is not None:
            if hit[1] == me:
                return None, "Your own agenda is Today: pick today"
            p = Pick("agenda", person_name(hit[1]), hit[1])
        elif task:
            p = Pick("agenda", next(t for t, tid in tasks if tid == task), task)
        else:
            return None, f"No person, meeting or task called {title}"
        return p, pick_words(p, today)
    if kind == "label":
        known = next((x for x in labels if x.lower() == value.lower()), None)
        p = Pick("label", known or value)
        return p, pick_words(p, today) + ("" if known else " (new)")
    if kind == "start":
        r = read_due(value, today)
        if not r.ok or not r.day:
            return None, r.problem or "Can't read that as a date"
        p = Pick("start", r.iso)
        return p, pick_words(p, today)
    kd = items.read_key_date(value, today)  # "key date"
    if kd.problem:
        return None, kd.problem
    p = Pick("key date", key_date_sentence(kd))
    return p, pick_words(p, today)


def key_date_sentence(kd) -> str:
    """A key date (``items.KeyDateText``) as a sentence that reads back as it ("2026-12-14 to 2026-12-18 Crane lift plant
    activity"), its days as docs.db keeps them, so it means the same day whenever it's read."""
    if kd.start and kd.end and kd.start == kd.end:
        when = kd.start
    elif kd.start and kd.end:
        when = f"{kd.start} to {kd.end}"
    elif kd.start:
        when = f"from {kd.start}"
    else:
        when = f"by {kd.end}"
    return " ".join(x for x in (when, kd.description, "plant activity" if kd.plant else "", "deadline" if kd.deadline else "") if x)


# ---- the item line ----
def line_words(name: str, f: Fields, *, escaped: bool = True) -> str:
    """A tile to make's words on its item line (decision 1083): its people before its name, in the stored form, and its
    other fields after it as operators. ``name`` is markup when ``escaped`` (the box's markup), else plain words."""
    if not f:
        return name
    star = r"\*\*" if escaped else "**"
    e = markup.escape_inline if escaped else (lambda s: s)
    head = [f"@[{e(n)}]({pid})" for pid, n in f.who if pid and n]
    tail = [f"{star}due, {f.due}."] if f.due else []
    for p in f.more:
        if p.kind == "lead" and p.words:  # an operator of its own, so the capture window gives it a card
            tail.append(f"{star}lead, @{e(p.words)}.")
        elif p.kind == "today":
            tail.append(f"{star}today")
        elif p.kind == "urgent":
            tail.append(f"{star}urgent, yes.")
        elif p.kind == "label" and p.words:
            tail.append(f"{star}label, {e(p.words)}.")
        elif p.kind == "agenda" and (p.ref or p.words):
            target = f"#{p.ref}" if p.ref.startswith("T") else f"@{e(p.words)}"
            tail.append(f"{star}agenda, {target}.")
        elif p.kind == "key date" and p.words:
            tail.append(f"{star}key date, {e(p.words)}.")
        elif p.kind == "start" and p.words:
            tail.append(f"{star}start, {p.words}.")
    return " ".join(x for x in (" ".join(head), name, " ".join(tail)) if x)


_PERSON = re.compile(r"@(L\.)?\[((?:[^\]\\\n]|\\.)+)\]\((P\d+)\)[ \t]+")
_UNESCAPE = re.compile(r"\\(.)")


def _tail(escaped: bool) -> tuple[re.Pattern, re.Pattern]:
    """Where a line's operators start after a tile's name, and one of them, as ``line_words`` writes them."""
    star = r"\\\*\\\*" if escaped else r"\*\*"
    first = re.compile(rf"[ \t]+{star}(?:today(?=[ \t]|\Z)|(?:due|start|urgent|label|agenda|key date|lead), )")
    seg = re.compile(rf"[ \t]*{star}(?:(today)(?=[ \t]|\Z)|(due|start|urgent|label|agenda|key date|lead), (.+?)\.(?=[ \t]+{star}|[ \t]*\Z))")
    return first, seg


_TAILS = {True: _tail(True), False: _tail(False)}


def _day(value: str, today: date | None) -> str:
    """A Due's or Start's words as a day, "2026-12-11"; "" when they aren't one."""
    if _ISO.match(value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            return ""
    if today is None:
        return ""
    r = read_due(value, today)
    return r.iso if r.ok else ""


def _read_tail(words: str, at: int, seg: re.Pattern, escaped: bool, today: date | None,
               person: Callable[[str], str | None] | None) -> tuple[str, list[Pick]] | None:
    """The operators from ``at`` to the line's end: its Due and its picks; None unless every one of them is a field as
    ``line_words`` writes it."""
    due, picks = "", []
    while words[at:].strip():
        s = seg.match(words, at)
        if s is None:
            return None
        at = s.end()
        kind = s.group(1) or s.group(2)
        raw = s.group(3) or ""
        value = (_UNESCAPE.sub(r"\1", raw) if escaped else raw).strip()
        if kind == "today":
            picks.append(Pick("today"))
        elif kind in ("due", "start"):
            day = _day(value, today)
            if not day:
                return None
            if kind == "due":
                due = day
            else:
                picks.append(Pick("start", day))
        elif kind == "urgent":
            if value.lower() not in ("yes", "y"):
                return None
            picks.append(Pick("urgent"))
        elif kind == "label":
            picks.append(Pick("label", value))
        elif kind == "key date":
            picks.append(Pick("key date", value))
        elif kind == "lead":  # "@Mike Ortiz", found by name (its ID isn't on the line)
            name = value[1:].strip() if value.startswith("@") else ""
            if not name:
                return None
            picks.append(Pick("lead", name, (person(name) if person else None) or ""))
        elif re.fullmatch(r"#T\d{6}", value):  # an agenda
            picks.append(Pick("agenda", "", value[1:]))
        elif value.lower() == "today":
            picks.append(Pick("today"))
        elif value.startswith("@") and value[1:].strip():
            name = value[1:].strip()
            picks.append(Pick("agenda", name, (person(name) if person else None) or ""))
        else:
            return None
    return due, picks


@dataclass(frozen=True)
class Split:
    """A tile's words read off its line: its name (as written: markup when it was), its fields, and where its name is in
    the words (``start``, ``end``), so a box can take the rest off its line."""

    name: str
    fields: Fields
    start: int
    end: int


def split(words: str, *, escaped: bool = True, today: date | None = None,
          person: Callable[[str], str | None] | None = None) -> Split:
    """A tile to make's words (after ``**task, ``) as its name and fields, as ``line_words`` writes them. The people before
    the name are read in their stored form, the operators after it each as written there; when what follows the name
    isn't fields alone, it stays in the name. ``today``: a Due or Start in words (an older line's ``**due, fri.``) is read
    from it; without it, only days as docs.db keeps them are. ``person``: a person agenda's ID, by name."""
    who: list[tuple[str, str]] = []
    lead: list[Pick] = []
    pos = 0
    while (m := _PERSON.match(words, pos)) is not None:
        name, pid = (_UNESCAPE.sub(r"\1", m.group(2)) if escaped else m.group(2)), m.group(3)
        if m.group(1):
            lead = [Pick("lead", name, pid)]
        elif pid not in (w[0] for w in who):
            who.append((pid, name))
        pos = m.end()
    first, seg = _TAILS[escaped]
    end, due, picks = len(words.rstrip()), "", []
    t = first.search(words, pos)
    if t is not None and (read := _read_tail(words, t.start(), seg, escaped, today, person)) is not None:
        (due, picks), end = read, t.start()
    body = words[pos:end]
    name = body.strip()
    if not name:  # nothing left for a name: the line is its words as they were
        return Split(words.strip(), Fields(), len(words) - len(words.lstrip()), len(words.rstrip()))
    start = pos + len(body) - len(body.lstrip())
    return Split(name, Fields(tuple(who), due, (*lead, *picks)), start, start + len(name))


def line_fields(line: str, *, today: date | None = None) -> Split | None:
    """A plain item line's tile part (``**task, `` then its words, as ``items.Line.text`` has it): its name and fields, with
    the name's place in ``line``. None for a line that isn't a tile to make's."""
    head = "**task, "
    if not line.startswith(head):
        return None
    s = split(line[len(head):], escaped=False, today=today)
    return Split(s.name, s.fields, s.start + len(head), s.end + len(head))


# ---- making ----
@dataclass(frozen=True)
class Making:
    """What a tile's fields make with its task: ``create_task``'s values, then its agendas (IDs, Today as ``model.TODAY``,
    and person agendas by name to find), and its key dates (``items.KeyDateText``)."""

    values: dict
    agendas: list[str]
    agenda_names: list[str]
    key_dates: list
    lead_name: str = ""  # a lead read off a line by name, its ID not yet found


def making(f: Fields, today: date) -> Making:
    """A tile's fields as what its making sets (decision 1088): its assignees, its lead, Due, Start, Urgent and labels on
    the task; Today and the agendas as agenda items; key dates after."""
    from docrepo import items
    from docrepo.model import TODAY

    values: dict = {}
    if f.who:
        values["assignees"] = [pid for pid, _n in f.who if pid]
    lead = f.lead
    if lead is not None and lead.ref:
        values["leads"] = [lead.ref]
    lead_name = lead.words if lead is not None and not lead.ref else ""
    if f.due:
        values["due"] = f.due
    start = next((p.words for p in f.of("start") if p.words), "")
    if start:
        values["start"] = start
    if f.of("urgent"):
        values["urgent"] = True
    labels = [p.words for p in f.of("label") if p.words]
    if labels:
        values["labels"] = list(dict.fromkeys(labels))
    agendas = [TODAY] if f.today else []
    agendas += [p.ref for p in f.of("agenda") if p.ref and p.ref not in agendas]
    names = [p.words for p in f.of("agenda") if not p.ref and p.words]
    key_dates = [kd for kd in (items.read_key_date(p.words, today) for p in f.of("key date") if p.words) if not kd.problem]
    return Making(values, agendas, names, key_dates, lead_name)


def made(m, task_id: str) -> Fields:
    """A made tile's fields, its task's as the model has them (``m``, a ``model.Model``): its assignees, its Due, then its
    lead, Today, its other agendas, Urgent, its labels and its Start. Its key dates are its page's, so aren't pills here."""
    from docrepo.model import TODAY

    t = m.tasks.get(task_id)
    if t is None:
        return Fields()
    more: list[Pick] = []
    if t.leads:
        more.append(Pick("lead", m.person_name(t.leads[0]), t.leads[0]))
    on = m.agendas_on(task_id)
    if any(a.target == TODAY for a in on):
        more.append(Pick("today"))
    more += [Pick("agenda", m.target_name(a.target), a.target) for a in on if a.target != TODAY]
    if t.urgent:
        more.append(Pick("urgent"))
    more += [Pick("label", x) for x in t.labels]
    if t.start:
        more.append(Pick("start", t.start))
    return Fields(tuple((p, m.person_name(p)) for p in t.assignees), t.due or "", tuple(more))


def made_people(m, task_id: str) -> tuple[list[str], str, bool]:
    """A made tile's people (its leads, then its assignees), its Due and whether it's closed, for Task details."""
    t = m.tasks.get(task_id)
    if t is None:
        return [], "", False
    return [m.person_name(p) for p in dict.fromkeys([*t.leads, *t.assignees])], t.due or "", bool(t.closed)
