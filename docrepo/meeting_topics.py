"""A regular meeting's notes start from its topics (release 5.260; the design workspace's ``docs/mods/notes-tasks-plan.md``,
release F, decisions 1095 and 1099: "a regular meeting's new notes start with last time's topic headings and the agenda's
items as headings, empty, ready to type under").

**A regular meeting** is a meeting task with Recurrence set: Meeting notes on it make this time's meeting as its subtask
(``save.meeting_case`` "regular", release 5.8), and each time it met is one of those subtasks (``meeting_page.occurrences``).

**Last time** is the newest time it met, by its Start, up to today, whose notes page has a level 1 topic heading
(``topics.sections``: never a day heading). A time with notes but no topic heading is passed over, so a week typed in a
hurry doesn't lose the meeting's topics; a time dated after today isn't last time.

**The start** (``start``), only while the notes are empty:

- last time's level 1 topic headings, in their order, each once, each with an empty line under it to type in. Its level 2
  headings stay with last time: they're what was said under a topic that day, and its recurring topics are its level 1s
  (1095: "a meeting's topics are its headings");
- then the meeting's open agenda items, as Start from the agenda writes them (``agenda_lines``): a note on its own as an
  "Agenda:" line, then each task as a ``#`` heading, which takes what's written under it to that task and ticks it as
  discussed. They come after the topics, since a ``#`` heading reaches to the next ``#`` heading. An item whose words a
  topic heading has already, case and spacing aside (a note's words, a task's title), is left out: its heading is there.

Nothing when the meeting never met with a topic heading and has no open item, and nothing for any other meeting. The
words are the notes' own once they're in: a topic dropped is a heading deleted, and the next time starts without it.

Nothing here touches Qt; ``docrepo.ui.meeting_start`` puts the start in the capture window.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from docrepo import markup, meeting_page, topics
from docrepo.dates import to_date
from docrepo.model import Model
from docrepo.save import meeting_case

#: What a note on its own is written as among the notes (release 5.8's Start from the agenda).
AGENDA_LEAD = "Agenda: "


@dataclass(frozen=True)
class Start:
    """A regular meeting's start: its markup (headings and lines, an empty line to type in under each), last time's topic
    headings' words and the time they're from (None with none), the agenda's lines, and each ``#`` heading's task by the
    ``#`` words in lower case, as the capture window's ``ref_ids`` keeps them, so each names that very task."""

    markup: str
    topics: list[str] = field(default_factory=list)
    last: str | None = None
    agenda: list[str] = field(default_factory=list)
    refs: dict[str, str] = field(default_factory=dict)


def day_of(m: Model, task_id: str) -> date | None:
    """The day a time a meeting met is dated by: its Start (Meeting notes gives it the day), else the day it was made."""
    t = m.tasks.get(task_id)
    if t is None:
        return None
    for when in (t.start, t.created):
        if when:
            try:
                return to_date(str(when)[:10])
            except ValueError:
                continue
    return None


def times(m: Model, series: str, today: date) -> list[str]:
    """The times a regular meeting met up to today, newest first: by their day, then the later made first."""
    found = [(d, x) for x in meeting_page.occurrences(m, series) if (d := day_of(m, x)) is not None and d <= today]
    found.sort(key=lambda p: (p[0], m.tasks[p[1]].created or "", p[1]), reverse=True)
    return [x for _d, x in found]


def level_one(page: str, page_id: str = "") -> list[str]:
    """A page's level 1 topic headings' words, in order, each once (case and spacing aside, the first spelling kept)."""
    seen: set[str] = set()
    out: list[str] = []
    for h in topics.sections(page, page_id):
        key = topics.same(h.words)
        if h.level == 1 and key not in seen:
            seen.add(key)
            out.append(h.words)
    return out


def last_topics(m: Model, series: str, today: date) -> tuple[str | None, list[str]]:
    """Last time (the newest time it met with a level 1 topic heading) and its level 1 topic headings; (None, []) for none."""
    for x in times(m, series, today):
        words = level_one(m.pages.get(x, ""), x)
        if words:
            return x, words
    return None, []


def agenda_lines(m: Model, target: str, leave_out: Iterable[str] = ()) -> tuple[list[str], dict[str, str]]:
    """An agenda's open items as Start from the agenda writes them into the notes (release 5.8): each note on its own as an
    "Agenda:" line, then each task as a ``#`` heading; with each ``#`` heading's task by its words in lower case. An item
    whose words (a note's, or a task's title) are among ``leave_out``, case and spacing aside, is left out."""
    skip = {topics.same(w) for w in leave_out}
    open_items = m.open_items_for(target)
    notes = [f"{AGENDA_LEAD}{a.note}" for a in open_items if not a.subject and topics.same(a.note or "") not in skip]
    lines, refs = list(notes), {}
    for a in open_items:
        if not a.subject or a.subject not in m.tasks:
            continue
        title = m.task(a.subject).title
        if topics.same(title) in skip:
            continue
        lines.append(f"#{title}")
        refs["#" + title.lower()] = a.subject  # the heading names that very task, as Start from the agenda's does
    return lines, refs


def start_markup(topic_words: Iterable[str], lines: Iterable[str]) -> str:
    """The start as markup: each topic heading at level 1, then each line as text, each followed by an empty line."""
    out: list[str] = []
    for w in topic_words:
        out += [markup.heading_line(markup.escape_inline(w), 1), ""]  # its words read back as typed
    for line in lines:
        out += [markup.escape(line), ""]
    return "\n".join(out)


def start(m: Model, task_id: str | None, today: date) -> Start | None:
    """What Meeting notes on ``task_id`` start with (decision 1099): for a regular meeting, last time's topic headings and
    its open agenda items; None for any other task, or when there's neither."""
    if not task_id or task_id not in m.tasks or meeting_case(m, task_id) != "regular":
        return None
    last, words = last_topics(m, task_id, today)
    lines, refs = agenda_lines(m, task_id, words)
    if not words and not lines:
        return None
    return Start(start_markup(words, lines), words, last, lines, refs)
