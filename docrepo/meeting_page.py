"""A page for every meeting, and every meeting listed by project and by year (release 5.254; the design workspace's
``docs/mods/agent-map-plan.md``, decision 1188). No Qt.

A meeting is a task with Meeting ticked, so it has a Task.md like any task. An agent asked what happened at a meeting, or
which meetings there were, finds its way with more pages beside it, each printed from docs.db:

- **a meeting's page**, ``Tasks\\<ID>\\Meeting.md`` (``page``), for every task with Meeting ticked that isn't discarded or a
  collection: its kind (one-off, regular, or one time of a regular meeting), its day, where its follow-ups go, its
  project, its attendees, its notes captures, summary and transcripts, the pack ``kb meeting`` made of it, the summary
  itself, what its notes made on other tasks (``made_by``) and, for a regular meeting, each time it met. A task that's no
  longer a meeting has its page retired (``agent_pack.retire``), never deleted;
- **one line for a meeting** wherever meetings are listed (``line``): its day, its name, its kind, its attendees, what's
  recorded and what it did, and its meeting page;
- **a project's meetings**, ``Tasks\\<ID>\\Project meetings.md`` (``project_meetings``), written and retired with its
  Project.md, whose Meetings section (``section``) names it;
- **every meeting**, ``Views\\Meetings.md`` (``meetings_view``), on every write, and ``Views\\Meetings\\<YYYY>.md``
  (``year_page``) for each year a one-off or a time a regular meeting met falls in.

What the pages read is worked out once for a ``Pages`` (``index``): each task's captures, the items each meeting's notes
made, and which meetings have a pack, so a regular meeting's 156 times don't each go through every capture.
``meeting_pack``, ``transcripts`` and ``save`` import what ``pages`` imports, so they're imported inside the functions that
use them, as ``transcripts.add_later`` does; ``holders``, ``transcripts_of`` and ``day_of`` are theirs over the index. Lists
are sorted and split by each meeting's ``day`` alone, so a write works out the rest of a meeting's facts only for the
lines it prints.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import agent_pack, decisions, kinds, meeting_rows, notes_page
from docrepo.dates import minutes
from docrepo.file_cards import card_parts
from docrepo.model import Capture, Document, Model, Task
from docrepo.pages import TASK_FILE, _cell, _text, _write, capture_dir, cut, head_lines, rel_link, task_dir
from docrepo.project_page import PROJECT_FILE, state_words
from docrepo.safe_fs import SafeFS
from docrepo.schedule import due_of, held_on
from docrepo.task_tile import listed

if TYPE_CHECKING:
    from docrepo.pages import Pages

#: A meeting's page, in its task's folder.
MEETING_FILE = "Meeting.md"
#: A project's meetings, in its task's folder beside its Project.md.
PROJECT_MEETINGS = "Project meetings.md"
#: Every meeting's page, and the folder of a page for each year.
MEETINGS_PAGE = ("Views", "Meetings.md")
YEARS_DIR = ("Views", "Meetings")
#: How many meetings Project.md's Meetings shows; how far back Views\Meetings.md's last days go.
PROJECT_ROWS = 10
RECENT_DAYS = 30
#: How many attendees a meeting's line names; how much of a decision's words its page shows.
NAMED = 3
DECISION_CUT = 200
#: The three kinds of meeting a page and a line tell apart.
ONE_OFF, REGULAR, OCCURRENCE = "one-off", "regular", "occurrence"
#: The items a meeting's notes make (release 5.8).
ITEMS = ("task", "note", "update", "decision")
_ISO_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2}) ")  # meeting_pack's: a name that starts with its day (release 5.216)


def is_meeting(t: Task | None) -> bool:
    """Whether a task has a meeting's page: Meeting ticked, not discarded, and not a collection."""
    return bool(t is not None and t.meeting and not t.discarded and not t.collection)


def kind_of(m: Model, t: Task) -> str:
    """A meeting's kind: a regular meeting (Recurrence set), one time it met (``kinds.is_occurrence``), or a one-off."""
    return REGULAR if t.recurrence else OCCURRENCE if kinds.is_occurrence(m, t) else ONE_OFF


def series_of(m: Model, t: Task) -> str | None:
    """The regular meeting a time it met is under: its first parent that's a meeting with a recurrence, not a collection."""
    return next((p for p in m.parents_of(t.id) if p in m.tasks and m.tasks[p].meeting and m.tasks[p].recurrence
                 and not m.tasks[p].collection), None)


def occurrences(m: Model, series: str) -> list[str]:
    """The times a regular meeting met: the meetings under it that are its occurrences, not discarded."""
    return [x for x in m.children_of(series) if is_meeting(m.tasks.get(x)) and kinds.is_occurrence(m, m.tasks[x])]


def meetings_touching(m: Model, ids, items: dict[str, list[Capture]] | None = None) -> list[str]:
    """The meetings whose notes made an item (a follow-up, a note, an update or a decision) on any of these tasks, from the
    item captures' ``from_notes``: their pages say the item's state, so a follow-up closed elsewhere shows as Closed.
    ``items``: the index's items by meeting, when there is one, read in place of every capture."""
    wanted = set(ids)
    if items is not None:
        return [x for x, its in items.items() if any(meeting_rows.item_task(c) in wanted for c in its)]
    found: dict[str, None] = {}
    for c in m.captures.values():
        if c.discarded or not c.from_notes or c.item not in ITEMS or meeting_rows.item_task(c) not in wanted:
            continue
        meeting = meeting_rows.meeting_of(m, c.from_notes)
        if meeting is not None:
            found[meeting] = None
    return list(found)


# ---- what the pages read, once ----
@dataclass
class Made:
    """What a meeting's notes made (``made_by``): its follow-ups, decisions, notes and updates, each an item capture, and
    the lines moved from its page to other tasks, as (task, lines)."""

    follow_ups: list[Capture] = field(default_factory=list)
    decisions: list[Capture] = field(default_factory=list)
    notes: list[Capture] = field(default_factory=list)
    updates: list[Capture] = field(default_factory=list)
    moved: list[tuple[str, int]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.follow_ups or self.decisions or self.notes or self.updates or self.moved)


@dataclass
class Facts:
    """What one meeting's page and line say, worked out once: its day and kind, its attendees and where they came from,
    its notes captures (oldest first), its summaries (newest first, as (capture, summary)), its transcripts, its clean
    transcript and pack when they're there, and what it made."""

    id: str
    day: str
    kind: str
    series: str | None
    attendees: list[tuple[str, str | None]]
    attendees_from: str
    notes: list[Capture]
    has_words: bool
    summaries: list[tuple[str, str]]
    transcripts: list[Document]
    speakers: list[str] | None
    pack: list[str] | None
    made: Made


@dataclass
class Index:
    """What every meeting's page reads, worked out once for a ``Pages``: each task's live captures (by ``Capture.task``),
    the live items each meeting's notes made, the meetings with a pack in the agent's folder, and each meeting's day, facts
    and each project's meeting rows as they're asked for."""

    by_task: dict[str, list[Capture]]
    items: dict[str, list[Capture]]
    packs: frozenset[str]
    days: dict[str, str] = field(default_factory=dict)
    facts: dict[str, Facts] = field(default_factory=dict)
    rows: dict[str, dict[str, meeting_rows.MeetingRow]] = field(default_factory=dict)


def _pack_folder() -> Path:
    from docrepo import meeting_pack  # meeting_pack imports save, which imports pages

    return agent_pack.PACK_ROOT / meeting_pack.FOLDER


def index(pages: Pages) -> Index:
    """The meetings' index for these pages, built when first asked. ``pages.data_root``, when the writer set it, says
    where the agent's folder is; without it no meeting has a pack."""
    ix = getattr(pages, "meetings", None)
    if ix is None:
        packs: frozenset[str] = frozenset()
        root = getattr(pages, "data_root", None)
        if root is not None:
            folder = Path(root) / _pack_folder()
            if folder.is_dir():
                packs = frozenset(p.name for p in folder.iterdir() if p.is_dir())
        ix = index_of(pages.m, packs)
        pages.meetings = ix
    return ix


def index_of(m: Model, packs: frozenset[str] = frozenset()) -> Index:
    """The index from the Model alone (``index``'s, and since release 5.312 that of Activity's meetings, ``meeting_state``,
    which has no ``Pages``)."""
    by_task: dict[str, list[Capture]] = {}
    items: dict[str, list[Capture]] = {}
    for c in m.captures.values():
        if c.discarded:
            continue
        if c.task:
            by_task.setdefault(c.task, []).append(c)
        if c.from_notes and c.item in ITEMS:
            meeting = meeting_rows.meeting_of(m, c.from_notes)
            if meeting is not None:
                items.setdefault(meeting, []).append(c)
    return Index(by_task, items, packs)


def holders(ix: Index, m: Model, meeting_id: str) -> list[Capture]:
    """``transcripts.holders`` over the index: the meeting's notes captures, newest first, then any other capture on it with a
    summary or a transcript."""
    from docrepo import transcripts

    on = [c for c in ix.by_task.get(meeting_id, []) if not c.page_made and c.item in (None, "notes")]
    notes = sorted((c for c in on if c.item == "notes"), key=lambda c: (c.saved, c.id), reverse=True)
    rest = sorted((c for c in on if c.item is None and (c.summary or any(transcripts.is_transcript(m, d) for d in c.document_ids))),
                  key=lambda c: (c.saved, c.id), reverse=True)
    return [*notes, *rest]


def transcripts_of(m: Model, meeting_id: str) -> list[Document]:
    """``transcripts.meeting_transcripts`` from the Model's index of saved files: the meeting's transcripts, the first first."""
    from docrepo import transcripts

    docs = {f.document for f in m.copies_of(meeting_id) if not f.old}
    found = [m.documents[d] for d in docs if d in m.documents and transcripts.is_transcript(m, d)]
    return sorted(found, key=lambda d: (transcripts.number_of(d.name) or 0, d.id))


def day_of(ix: Index, m: Model, t: Task, held: list[Capture] | None = None) -> str:
    """``meeting_pack.meeting_day`` over the index: the day the meeting's name starts with, else the day its first notes
    were saved, else its Start, Due or the day it was made. ``held``: its ``holders``, when the caller has them."""
    found = _ISO_DAY.match(t.title)
    if found:
        return found.group(1)
    held = holders(ix, m, t.id) if held is None else held
    if held:
        return min(c.saved for c in held)[:10]
    return (t.start or t.due or t.created or "")[:10]


def day(pages: Pages, meeting_id: str) -> str:
    """A meeting's day (``day_of``), worked out once for these pages: what lists are sorted and split by, without the rest
    of its facts, so a write prints only the lines it lists."""
    ix = index(pages)
    if meeting_id not in ix.days:
        f = ix.facts.get(meeting_id)
        ix.days[meeting_id] = f.day if f else day_of(ix, pages.m, pages.m.task(meeting_id))
    return ix.days[meeting_id]


def made_by(m: Model, meeting_id: str, items: list[Capture] | None = None) -> Made:
    """What a meeting's notes made: every live item capture whose ``from_notes`` is one of its notes captures, on a task
    that's there and not discarded (a follow-up made under the meeting itself counts, as ``meeting_rows.rows`` doesn't
    count it), oldest first; and the lines moved from its page, by its pointer lines, as ``meeting_rows.rows`` reads them.
    ``items`` is the index's list of its items, when there is one."""
    if items is None:
        items = [c for c in m.captures.values() if not c.discarded and c.from_notes and c.item in ITEMS
                 and meeting_rows.meeting_of(m, c.from_notes) == meeting_id]
    out = Made()
    groups = {"task": out.follow_ups, "decision": out.decisions, "note": out.notes, "update": out.updates}
    for c in sorted(items, key=lambda c: (c.saved, c.id)):
        task = meeting_rows.item_task(c)
        if task in m.tasks and not m.tasks[task].discarded:
            groups[c.item].append(c)
    moved: dict[str, int] = {}
    for x in notes_page.lines_of(m.pages.get(meeting_id, "")):
        pair = notes_page.pair_of(x.ref) if x.kind == "pointer" else None
        if pair and pair[0] in m.tasks and not m.tasks[pair[0]].discarded and pair[1].startswith("M"):
            page = m.pages.get(pair[0], "")
            span = notes_page.moved_block(page, pair[1])
            lines = page.split("\n")[span[0] + 1:span[1]] if span else []
            moved[pair[0]] = moved.get(pair[0], 0) + sum(1 for y in lines if y.strip())
    out.moved = list(moved.items())
    return out


def facts(pages: Pages, meeting_id: str) -> Facts:
    """One meeting's facts, worked out once for these pages."""
    ix = index(pages)
    if meeting_id not in ix.facts:
        from docrepo import meeting_pack

        m = pages.m
        t = m.task(meeting_id)
        kind = kind_of(m, t)
        found, where = meeting_pack.attendees(m, t, m.pages.get(t.id, ""))
        people = [(m.people[a.person].name if a.person in m.people else a.written, a.person) for a in found]
        held = holders(ix, m, meeting_id)
        notes = sorted((c for c in held if c.item == "notes"), key=lambda c: (c.saved, c.id))
        speakers = pack = None
        if meeting_id in ix.packs and getattr(pages, "data_root", None) is not None:
            folder = [*_pack_folder().parts, meeting_id]
            clean = Path(pages.data_root).joinpath(*folder, *meeting_pack.CLEAN.parts)
            if clean.exists() and not agent_pack.is_retired(clean):
                speakers = [*folder, *meeting_pack.CLEAN.parts]
            if Path(pages.data_root).joinpath(*folder, meeting_pack.README).exists():
                pack = [*folder, meeting_pack.README]
        ix.facts[meeting_id] = Facts(
            meeting_id, day_of(ix, m, t, held), kind, series_of(m, t) if kind == OCCURRENCE else None, people, where, notes,
            meeting_pack.has_words(m.pages.get(t.id, "")), [(c.id, c.summary) for c in held if c.summary],
            transcripts_of(m, meeting_id), speakers, pack, made_by(m, meeting_id, ix.items.get(meeting_id, [])))
    return ix.facts[meeting_id]


# ---- the words ----
def _a(n: int, one: str, many: str) -> str:
    return one if n == 1 else f"{n:,} {many}"


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def characters(d: Document) -> int | None:
    """A transcript's size in characters: its text's, else its file's size, else None."""
    return d.text_chars if d.text_chars is not None else d.size


def _capture_link(m: Model, here: list[str], capture_id: str) -> str:
    c = m.captures.get(capture_id)
    return f"[{capture_id}]({rel_link(here, [*capture_dir(c), 'capture.md'])})" if c else capture_id


def _meeting_link(here: list[str], meeting_id: str, words: str = "meeting page") -> str:
    return f"[{_text(words)}]({rel_link(here, [*task_dir(meeting_id), MEETING_FILE])})"


def _recorded(f: Facts) -> str:
    """What's recorded: notes, summary, transcript (with its characters), speakers named; "no notes yet" when none is."""
    out = ["notes"] if f.notes or f.has_words else []
    if f.summaries:
        out.append("summary")
    if len(f.transcripts) == 1:
        n = characters(f.transcripts[0])
        out.append(f"transcript ({n:,} characters)" if n is not None else "transcript")
    elif f.transcripts:
        out.append(f"{len(f.transcripts)} transcripts")
    if f.speakers:
        out.append("speakers named")
    return ", ".join(out) or "no notes yet"


def _counts(made: Made) -> list[str]:
    """What a meeting made, counted: "made 3 follow-ups", "a decision", "2 notes", "an update", "5 lines moved"."""
    out = []
    if made.follow_ups:
        out.append("made " + _a(len(made.follow_ups), "a follow-up", "follow-ups"))
    if made.decisions:
        out.append(_a(len(made.decisions), "a decision", "decisions"))
    if made.notes:
        out.append(_a(len(made.notes), "a note", "notes"))
    if made.updates:
        out.append(_a(len(made.updates), "an update", "updates"))
    lines = sum(n for _t, n in made.moved)
    if lines:
        out.append(f"{lines:,} line{'s' if lines != 1 else ''} moved")
    return out


def _rows_of(pages: Pages, about: str) -> dict[str, meeting_rows.MeetingRow]:
    """A project's meeting rows (``meeting_rows.rows`` over its work), worked out once for these pages."""
    ix = index(pages)
    if about not in ix.rows:
        ix.rows[about] = {r.meeting: r for r in meeting_rows.rows(pages.m, about, stop_at_projects=True)}
    return ix.rows[about]


def _for(pages: Pages, here: list[str], f: Facts) -> list[str]:
    """Where a meeting belongs, on a line without ``about``: each of its projects' pages, else its home task when that's
    neither the meeting nor the regular meeting it's one time of (its kind names that one already)."""
    from docrepo.save import follow_up_home  # save imports pages

    m = pages.m
    projects = m.projects_of(f.id)
    if projects:
        return [f"for [{_text(m.task(p).title)}]({rel_link(here, [*task_dir(p), PROJECT_FILE])})" for p in projects]
    home = follow_up_home(m, f.id)
    if home and home != f.id and home != f.series and home in m.tasks:
        return [f"for {pages._task_link(here, home)}"]
    return []


def attendee_words(f: Facts) -> str:
    """"4 attendees: Dana Ortiz, Sam Lee, Priya Shah and 1 more"; "" when none are listed."""
    names = [name for name, _p in f.attendees]
    if not names:
        return ""
    shown = listed(names) if len(names) <= NAMED else f"{', '.join(names[:NAMED])} and {len(names) - NAMED} more"
    return f"{_a(len(names), '1 attendee', 'attendees')}: {shown}"


def line(pages: Pages, here: list[str], meeting_id: str, about: str | None = None, kind: bool = True) -> str:
    """One meeting as a list shows it, from the folder ``here``: its day, its name (a link to its Task.md), its kind (left
    out for a one-off, and with ``kind`` False), its attendees, what's recorded, what it did (with ``about``, a project, as
    that project's Meetings says it, ``meeting_rows.words``; without, counted, then the project or home it's for), and its
    meeting page."""
    m = pages.m
    f = facts(pages, meeting_id)
    t = m.task(meeting_id)
    parts = [f.day or "undated", pages._task_link(here, meeting_id)]
    if kind and f.kind == REGULAR:
        parts.append(f"regular, {_lower_first(' '.join(t.recurrence.split()))}")
    elif kind and f.kind == OCCURRENCE and f.series:
        parts.append(f"one time of {m.task(f.series).title}")
    who = attendee_words(f)
    if who:
        parts.append(who)
    parts.append(_recorded(f))
    row = _rows_of(pages, about).get(meeting_id) if about else None
    if row is not None:
        did = meeting_rows.words(m, row, about, pages.content_of)
        if did:
            parts.append(did)
    else:
        parts += _counts(f.made)
        if about is None:
            parts += _for(pages, here, f)
    parts.append(_meeting_link(here, meeting_id))
    return "- " + " · ".join(parts)


def _newest(pages: Pages, ids) -> list[str]:
    """Meetings by their day, newest first, then by name."""
    return sorted(ids, key=lambda x: (day(pages, x), pages.m.task(x).title.lower(), x), reverse=True)


# ---- Meeting.md ----
def _kind_words(pages: Pages, here: list[str], f: Facts) -> str:
    m = pages.m
    t = m.task(f.id)
    if f.kind == REGULAR:
        n = len(occurrences(m, f.id))
        met = "not met yet" if n == 0 else f"met {_a(n, 'once', 'times')}"
        return f"Regular meeting, {' '.join(t.recurrence.split())}, {met}"
    if f.kind == OCCURRENCE and f.series:
        return f"One time of {_meeting_link(here, f.series, m.task(f.series).title)}"
    return "One-off meeting"


def _day_words(pages: Pages, f: Facts) -> str:
    """Its day, then the held words lists show ("Held Tue 6 Oct"); a regular meeting's next time, or when it last met."""
    m = pages.m
    t = m.task(f.id)
    held = m.meeting_held(t, pages.today)
    if f.kind == REGULAR and not held:
        when = m.meeting_when(t.id, pages.today)
        held = f"next {when}" if when and when != "no date set" else ""
    return " · ".join(x for x in (f.day, held) if x) or "Not known"


def _home_words(pages: Pages, here: list[str], f: Facts) -> str:
    from docrepo.save import follow_up_home  # save imports pages

    home = follow_up_home(pages.m, f.id)
    return pages._task_link(here, home) if home and home != f.id and home in pages.m.tasks else "the meeting itself"


def _attendees_cell(f: Facts) -> str:
    if not f.attendees:
        return "None listed"
    names = ", ".join(f"{name} ({p})" if p else f"{name} (not in People)" for name, p in f.attendees)
    where = f.attendees_from if f.attendees_from.startswith("from ") else "from its leads and assignees"
    return f"{names} · {where}"


def _transcript_cell(pages: Pages, here: list[str], f: Facts) -> str:
    m = pages.m
    out = []
    for d in f.transcripts:
        copy = next((x for x in m.copies_of(f.id) if x.document == d.id and not x.old), None)
        name = copy.name if copy else d.name
        parts = [f"[{_text(name)}]({rel_link(here, [*task_dir(f.id), 'Files', name])})"]
        c = m.captures.get(d.capture or "")
        if c is not None:
            parts.append(f"pasted {c.saved[:10]} with {c.id}")
        n = characters(d)
        if n is not None:
            parts.append(f"{n:,} characters")
        parts.append(f"[card]({rel_link(here, card_parts(d.id))})")
        out.append(" · ".join(parts))
    return "; ".join(out) or "None"


def _fields(pages: Pages, t: Task, here: list[str], f: Facts) -> list[str]:
    m = pages.m
    rows = [("ID", t.id), ("Kind", _kind_words(pages, here, f)), ("Day", _day_words(pages, f)),
            ("Follow-ups go under", _home_words(pages, here, f))]
    projects = m.projects_of(t.id)
    if projects:
        rows.append(("Project", listed(pages._task_link(here, p) for p in projects)))
    rows.append(("Attendees", _attendees_cell(f)))
    notes = "; ".join(f"{_capture_link(m, here, c.id)} {minutes(c.saved)}" for c in f.notes)
    rows.append(("Notes", f"{notes} · its notes are under [Task.md]({rel_link(here, [*here, TASK_FILE])})'s Notes" if notes else "None yet"))
    if f.summaries:
        c = m.captures[f.summaries[0][0]]
        rows.append(("Summary", f"Below, from {_capture_link(m, here, c.id)}, {c.summary_type or 'Summary'}"))
    else:
        rows.append(("Summary", "None"))
    rows.append(("Transcript", _transcript_cell(pages, here, f)))
    if f.speakers:
        rows.append(("Speakers named", f"[{f.speakers[-1]}]({rel_link(here, f.speakers)}), from the owner's confirmation"))
    if f.pack:
        rows.append(("Pack", f"[{f.pack[-1]}]({rel_link(here, f.pack)}), made by kb meeting"))
    return ["| Field | Value |", "|---|---|", *[f"| {a} | {_cell(b)} |" for a, b in rows], ""]


def _summary(pages: Pages, here: list[str], f: Facts) -> list[str]:
    """The newest summary, whole, after a line saying where it came from; the earlier ones are in Task.md's Summary log."""
    if not f.summaries:
        return []
    m = pages.m
    cid, text = f.summaries[0]
    c = m.captures[cid]
    out = ["## Summary", "",
           f"_{c.summary_type or 'Summary'}, from {_capture_link(m, here, cid)}, {c.saved[:10]}. Pasted in by the owner, often "
           "from an AI or a meeting app: open its source before quoting it._", "", text.strip("\n"), ""]
    more = len(f.summaries) - 1
    if more:
        out += [f"_{_a(more, '1 earlier summary is', 'earlier summaries are')} in [Task.md]({rel_link(here, [*here, TASK_FILE])})'s "
                "Summary log._", ""]
    return out


def _made(pages: Pages, here: list[str], f: Facts) -> list[str]:
    """What its notes made, in four groups, each left out when empty; nothing when it made nothing."""
    m, made = pages.m, f.made
    if not made:
        return []
    out = ["## What it made", ""]
    if made.follow_ups:
        out += ["### Follow-ups", ""]
        for c in made.follow_ups:
            task = m.task(c.created_task)
            parts = [pages._task_link(here, task.id), state_words(task)]
            if task.due:
                parts.append(f"due {task.due}")
            parents = m.parents_of(task.id)
            if parents and parents[0] in m.tasks:
                parts.append(f"under {pages._task_link(here, parents[0])}")
            out.append("- " + " · ".join(parts))
        out.append("")
    if made.decisions:
        out += ["### Decisions", ""]
        for c in made.decisions:
            on = next((x for x in m.capture_tasks(c) if x in m.tasks and not m.tasks[x].discarded), c.task or "")
            words = decisions.decision(m, c, on, pages.content_of).words  # its words as the register gives them
            out.append(f"- {cut(words, DECISION_CUT)} · on {pages._task_link(here, on)} · {_capture_link(m, here, c.id)}")
        out.append("")
    if made.notes or made.updates:
        out += ["### Notes and updates", ""]
        for c in sorted([*made.notes, *made.updates], key=lambda c: (c.saved, c.id)):
            what = "a note on" if c.item == "note" else "an update to"
            out.append(f"- {what} {pages._task_link(here, c.task)} · {_capture_link(m, here, c.id)}")
        out.append("")
    if made.moved:
        out += ["### Lines moved", ""]
        out += [f"- {n:,} line{'s' if n != 1 else ''} moved to {pages._task_link(here, x)}" for x, n in made.moved]
        out.append("")
    return out


def _each_time(pages: Pages, here: list[str], f: Facts) -> list[str]:
    """A regular meeting's times, newest first, each as a line without its kind."""
    found = _newest(pages, occurrences(pages.m, f.id))
    return ["## Each time", "", *([line(pages, here, x, kind=False) for x in found] or ["_None yet._"]), ""]


def page(pages: Pages, t: Task) -> str:
    """``Tasks\\<ID>\\Meeting.md``: what DocRepo knows of one meeting, beside its Task.md."""
    here = task_dir(t.id)
    f = facts(pages, t.id)
    out = [f"# {t.title}: meeting", "", *head_lines(pages.generated, "Change the meeting in the browse tool."),
           f"From [Task.md]({rel_link(here, [*here, TASK_FILE])}), which has its notes, agenda and history.", ""]
    out += _fields(pages, t, here, f)
    out += _summary(pages, here, f)
    out += _made(pages, here, f)
    if f.kind == REGULAR:
        out += _each_time(pages, here, f)
    return "\n".join(out)


# ---- a project's meetings ----
def project_meeting_ids(pages: Pages, project: str) -> list[str]:
    """Every meeting of a project's work (``meeting_rows.rows`` over it, going into no project inside), newest first."""
    return _newest(pages, [x for x in _rows_of(pages, project) if is_meeting(pages.m.tasks.get(x))])


def _with_transcript(pages: Pages, ids: list[str]) -> int:
    return sum(1 for x in ids if transcripts_of(pages.m, x))


def section(pages: Pages, t: Task, here: list[str]) -> list[str]:
    """Project.md's Meetings (its section 9): how many, with a link to ``Project meetings.md``, then the newest 10 as lines;
    nothing when there are none."""
    found = project_meeting_ids(pages, t.id)
    if not found:
        return []
    n = len(found)
    listing = rel_link(here, [*here, PROJECT_MEETINGS])
    return ["## Meetings", "",
            f"{n:,} meeting{'s' if n != 1 else ''} across the work, {_with_transcript(pages, found):,} with a transcript. Every "
            f"one is in [{PROJECT_MEETINGS}]({listing}), newest first by month.", "",
            *[line(pages, here, x, about=t.id) for x in found[:PROJECT_ROWS]], ""]


def _by_month(pages: Pages, here: list[str], ids: list[str], about: str | None = None) -> list[str]:
    """Meetings under a heading for each month of their day, newest first, each as a line."""
    out: list[str] = []
    month = None
    for x in ids:
        mo = day(pages, x)[:7] or "Undated"
        if mo != month:
            if month is not None:
                out.append("")
            out += [f"## {mo}", ""]
            month = mo
        out.append(line(pages, here, x, about=about))
    return [*out, ""] if out else []


def project_meetings(pages: Pages, t: Task, whole: bool = False) -> str:
    """``Tasks\\<ID>\\Project meetings.md``: every meeting of a project and its work once, the regular ones first, then the
    rest by month of their day, newest first; then the projects inside, which have their own. With ``whole`` (release
    5.295, a handover folder's Meetings.md, decision 1448) the meetings of everything under it, the projects inside too,
    none named apart; these Pages then give the whole tree's wherever the task's meetings are asked for."""
    m = pages.m
    here = task_dir(t.id)
    if whole:
        index(pages).rows[t.id] = {r.meeting: r for r in meeting_rows.rows(m, t.id)}
    found = project_meeting_ids(pages, t.id)
    n = len(found)
    out = [f"# {t.title}: meetings", "", *head_lines(pages.generated, "Change the project in the browse tool."),
           f"From [Project.md]({rel_link(here, [*here, PROJECT_FILE])}). {n:,} meeting{'s' if n != 1 else ''} across the work, "
           "newest first. Each line ends with its meeting page.", ""]
    if not found:
        out += ["_No meetings yet._", ""]
    regular = [x for x in found if m.task(x).recurrence]
    if regular:
        out += ["## Regular meetings", "", *[line(pages, here, x, about=t.id) for x in regular], ""]
    out += _by_month(pages, here, [x for x in found if not m.task(x).recurrence], about=t.id)
    inner = [] if whole else m.inner_projects(t.id)
    if inner:
        named = " · ".join(f"[{_text(m.task(x).title)}]({rel_link(here, [*task_dir(x), PROJECT_MEETINGS])})" for x in inner)
        out += [f"Projects inside have their own: {named}", ""]
    return "\n".join(out)


# ---- Views\Meetings.md and the years ----
def every_meeting(pages: Pages) -> list[str]:
    """Every meeting, newest first."""
    return _newest(pages, [x for x, t in pages.m.tasks.items() if is_meeting(t)])


def _next_day(m: Model, t: Task, today: date) -> date:
    due = due_of(t, today)
    return due.date if due else held_on(t) or date.max


def _coming(pages: Pages, here: list[str], t: Task) -> str:
    m = pages.m
    when = m.meeting_when(t.id, pages.today)
    parts = [when[:1].upper() + when[1:] if when else "No date set", pages._task_link(here, t.id)]
    if t.recurrence:
        parts.append(f"regular, {_lower_first(' '.join(t.recurrence.split()))}")
    n = len(m.open_items_for(t.id))
    if n:
        parts.append(f"{n:,} open agenda item{'s' if n != 1 else ''}")
    parts.append(_meeting_link(here, t.id))
    return "- " + " · ".join(parts)


def _years(pages: Pages, ids: list[str]) -> dict[str, list[str]]:
    """The one-offs and the times regular meetings met, by the year of their day, newest first."""
    out: dict[str, list[str]] = {}
    for x in ids:
        year = day(pages, x)[:4]
        if not pages.m.task(x).recurrence and year.isdigit():
            out.setdefault(year, []).append(x)
    return dict(sorted(out.items(), reverse=True))


def meetings_view(pages: Pages) -> str:
    """``Views\\Meetings.md``: how many meetings there are, those coming up, the regular ones, those of the last 30 days,
    and a page for each year."""
    m = pages.m
    here = list(MEETINGS_PAGE[:-1])
    found = every_meeting(pages)
    kinds_ = [kind_of(m, m.task(x)) for x in found]
    n = len(found)
    out = ["# Meetings", "", *head_lines(pages.generated, "Change the meetings in the browse tool.")]
    if n:
        regular, met, one_off = kinds_.count(REGULAR), kinds_.count(OCCURRENCE), kinds_.count(ONE_OFF)
        out += [f"{n:,} meeting{'s' if n != 1 else ''}: {regular:,} regular, {_a(met, '1 time they met', 'times they met')}, "
                f"{one_off:,} one-off; {_with_transcript(pages, found):,} with a transcript. Each line ends with its meeting page.", ""]
    else:
        out += ["No meetings yet: a task with Meeting ticked has a page of its own.", ""]
    coming = sorted(m.meetings_to_come(pages.today), key=lambda t: (_next_day(m, t, pages.today), t.title.lower(), t.id))
    out += ["## Coming up", "", *([_coming(pages, here, t) for t in coming if is_meeting(t)] or ["_None._"]), ""]
    regular_ids = [x for x in found if m.task(x).recurrence]
    out += ["## Regular meetings", "", *([line(pages, here, x) for x in regular_ids] or ["_None._"]), ""]
    since, today = (pages.today - timedelta(days=RECENT_DAYS)).isoformat(), pages.today.isoformat()
    recent = [x for x in found if not m.task(x).recurrence and since <= day(pages, x) <= today]
    out += [f"## The last {RECENT_DAYS} days", "", *([line(pages, here, x) for x in recent] or ["_None._"]), ""]
    years = _years(pages, found)
    named = " · ".join(f"[{y}]({rel_link(here, [*YEARS_DIR, f'{y}.md'])}) ({_a(len(ids), '1 meeting', 'meetings')})"
                       for y, ids in years.items())
    out += ["## By year", "", named or "_None._", ""]
    return "\n".join(out)


def year_page(pages: Pages, year: str, ids: list[str]) -> str:
    """``Views\\Meetings\\<YYYY>.md``: a year's one-offs and the times regular meetings met, by month, newest first."""
    here = list(YEARS_DIR)
    out = [f"# Meetings in {year}", "", *head_lines(pages.generated, "Change the meetings in the browse tool."),
           f"From [Meetings.md]({rel_link(here, list(MEETINGS_PAGE))}).", ""]
    return "\n".join([*out, *_by_month(pages, here, _newest(pages, ids))])


# ---- writing ----
def write(pages: Pages, data_root: Path, fs: SafeFS, t: Task) -> int:
    """Write a meeting's page; or, for a task that's no longer a meeting (unticked, discarded or made a collection), retire
    it when it's there, never deleting it. Returns how many files were written."""
    path = data_root.joinpath(*task_dir(t.id), MEETING_FILE)
    if is_meeting(t):
        return int(_write(fs, path, page(pages, t)))
    return int(agent_pack.retire(fs, path, f"{t.id} is no longer a meeting", pages.generated_at))


def write_more(pages: Pages, data_root: Path, fs: SafeFS, ids: list[str] | None) -> int:
    """After the task pages: on a write with ``ids``, the page of each regular meeting above a time it met that was written,
    and of each meeting whose notes made an item on one (``meetings_touching``), that wasn't written with its own task;
    then ``Views\\Meetings.md``, on every write; then the year pages: every year's on a whole write (``ids`` None), a year
    with none left retired, else the years of the meetings whose pages were written. Returns how many files were written."""
    m = pages.m
    written = 0
    if ids is None:
        wrote = [x for x, t in m.tasks.items() if is_meeting(t)]
    else:
        done = set(ids)
        more = [series_of(m, m.tasks[x]) for x in ids if is_meeting(m.tasks.get(x)) and kind_of(m, m.tasks[x]) == OCCURRENCE]
        more += meetings_touching(m, ids, index(pages).items)
        extra = [x for x in dict.fromkeys(more) if x and x not in done and is_meeting(m.tasks.get(x))]
        for x in extra:
            written += write(pages, data_root, fs, m.task(x))
        wrote = [x for x in [*ids, *extra] if is_meeting(m.tasks.get(x))]
    written += _write(fs, data_root.joinpath(*MEETINGS_PAGE), meetings_view(pages))
    years = _years(pages, every_meeting(pages))
    wanted = list(years) if ids is None else list(dict.fromkeys(day(pages, x)[:4] for x in wrote if day(pages, x)[:4] in years))
    folder = data_root.joinpath(*YEARS_DIR)
    for y in wanted:
        written += _write(fs, folder / f"{y}.md", year_page(pages, y, years[y]))
    if ids is None and folder.is_dir():
        for p in sorted(folder.glob("*.md")):
            if p.stem not in years:
                written += agent_pack.retire(fs, p, f"no meeting falls in {p.stem} any more", pages.generated_at)
    return written
