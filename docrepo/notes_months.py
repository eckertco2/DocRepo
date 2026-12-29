"""A long task page's notes by month (release 5.254; the design workspace's ``docs/mods/agent-map-plan.md``, decision 1183,
which amends the knowledge base's decision 48). No Qt.

**What's long.** A task's page is long when the Notes section Task.md prints is over ``NOTES_LIMIT`` characters, or its
Captures section has over ``CAPTURES_LIMIT`` entries (``is_long``, from the printed lines, so the rule can't drift from the
page). Only a long page splits; every other Task.md is as it was, and an agent reads it whole in one call.

**Runs.** The notes page is cut into runs at each day heading (a heading at any level whose words
``notes_page.day_of`` reads as a day, as ``all_notes.blocks_of`` dates its blocks). Lines before the first day heading are
a run dated the day the task was made. A run whose first line under its day heading isn't a heading, with topic headings
above it on the page, gets an ``_Under: Background › Pumps_`` line after its day heading: the nearest topic heading at each
level above it, outermost first. Day headings neither join that path nor end it (the notes plan's decision 1096: dates
are landmarks, not levels), so a topic's name stays with a month's lines.

**The month files.** For a long page, ``Tasks\\<ID>\\Notes\\<YYYY-MM>.md`` for every month with a run or a raw text log
entry: the month's runs in page order, printed as Task.md prints notes, then the month's captures. Task.md's Notes then
names each month and shows the newest runs that fit in ``NOTES_LIMIT``; its Captures the newest ``CAPTURES_LIMIT``. A month
left with nothing has its file retired, and so has every month's of a page that's no longer long: rewritten as one line
saying why (``agent_pack.retire``), never deleted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import agent_pack, notes_page
from docrepo.model import RawEntry, Task
from docrepo.pages import TASK_FILE, _write, head_lines, rel_link, task_dir
from docrepo.safe_fs import SafeFS

if TYPE_CHECKING:
    from docrepo.pages import Pages

#: Over this many characters of printed notes, a task's page is long.
NOTES_LIMIT = 10_000
#: Over this many captures in its Captures section, a task's page is long.
CAPTURES_LIMIT = 40
#: The folder in a task's folder that holds a long page's month files.
NOTES_DIR = "Notes"
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")


@dataclass
class Run:
    """Lines of a notes page from one day heading to the next: the day, and the page's lines as they're kept (with an
    ``_Under:`` line after the day heading when the run needs one)."""

    day: date
    lines: list[str] = field(default_factory=list)

    @property
    def month(self) -> str:
        return f"{self.day.year:04d}-{self.day.month:02d}"

    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass
class Long:
    """A long page's notes by month: its months, newest first; each month's file; and Task.md's Notes section."""

    months: list[str]
    files: dict[str, str]
    head: list[str]


def is_long(notes: list[str], captures: int) -> bool:
    """Whether a task's page is long: its Notes section's printed lines over ``NOTES_LIMIT`` characters, or over
    ``CAPTURES_LIMIT`` captures."""
    return len("\n".join(notes)) > NOTES_LIMIT or captures > CAPTURES_LIMIT


def under_line(path: list[str]) -> str:
    """The line that keeps a topic's name with a run: "_Under: Background › Pumps_"."""
    return f"_Under: {' › '.join(path)}_"


def runs(page: str, made: date) -> list[Run]:
    """A notes page cut into runs at each day heading; the lines before the first are a run dated ``made``."""
    out: list[Run] = []
    cur = Run(made)
    topics: dict[int, str] = {}  # the topic headings above, by level: the nearest at each
    pending: list[str] | None = None  # the topic path a run just started may need, until its first line says
    for line in page.split("\n") if page else []:
        x = notes_page.read_line(line)
        if x.kind == "heading" and (day := notes_page.day_of(x.text)) is not None:
            out.append(cur)
            cur = Run(day, [line])
            pending = [topics[level] for level in sorted(topics)] or None
            continue
        if pending is not None and line.strip():
            if x.kind != "heading":
                cur.lines.append(under_line(pending))
            pending = None
        if x.kind == "heading":
            topics = {level: words for level, words in topics.items() if level < x.level}
            topics[x.level] = x.text
        cur.lines.append(line)
    out.append(cur)
    return [r for r in out if any(line.strip() for line in r.lines)]


def _made(t: Task) -> date:
    try:
        return date.fromisoformat((t.created or "")[:10])
    except ValueError:
        return date.min


def month_words(month: str) -> str:
    """"2026-10" as "October 2026"."""
    year, mm = month.split("-")
    return f"{_MONTH_NAMES[int(mm) - 1]} {year}"


def _printed(pages: Pages, t: Task, here: list[str], text: str) -> list[str]:
    return notes_page.task_md(text, *pages._note_links(t, here), t.id, pages.document_name)


def _size(lines: list[str]) -> int:
    return len("\n".join(lines))


def build(pages: Pages, t: Task, page: str, entries: list[RawEntry], on_page: set[str]) -> Long:
    """A long page's notes by month: each month's file, and Task.md's Notes section. ``entries`` is its raw text log,
    oldest first; ``on_page`` the captures whose blocks are on its notes page, for the Captures lines."""
    at_task = task_dir(t.id)
    at_notes = [*at_task, NOTES_DIR]
    found = runs(page, _made(t))
    by_month: dict[str, list[Run]] = {}
    for r in found:
        by_month.setdefault(r.month, []).append(r)
    captures: dict[str, list[RawEntry]] = {}
    for e in entries:
        captures.setdefault(e.at[:7], []).append(e)
    months = sorted(set(by_month) | set(captures), reverse=True)
    notes = {mo: _printed(pages, t, at_notes, "\n".join(r.text() for r in rs)) for mo, rs in by_month.items()}
    files = {mo: month_page(pages, t, mo, months, notes.get(mo, []), captures.get(mo, []), on_page) for mo in months}
    return Long(months, files, _task_notes(pages, t, found, months, {mo: _size(lines) for mo, lines in notes.items()}))


def month_page(pages: Pages, t: Task, month: str, months: list[str], notes: list[str], entries: list[RawEntry],
               on_page: set[str]) -> str:
    """``Tasks\\<ID>\\Notes\\<YYYY-MM>.md``: the month's notes as printed for its folder, then its captures, newest first."""
    here = [*task_dir(t.id), NOTES_DIR]
    named = " · ".join(mo if mo == month else f"[{mo}]({rel_link(here, [*here, f'{mo}.md'])})" for mo in months)
    out = [f"# {t.title}: notes, {month_words(month)}", "", *head_lines(pages.generated, "Change the task in the browse tool."),
           f"From [Task.md]({rel_link(here, [*task_dir(t.id), TASK_FILE])}). Months: {named}", ""]
    out += [*(notes or ["_No notes this month._"]), ""]
    out += ["## Captures this month", "", *([pages._raw_line(here, e, on_page) for e in reversed(entries)] or ["_None._"]), ""]
    return "\n".join(out)


def _task_notes(pages: Pages, t: Task, found: list[Run], months: list[str], sizes: dict[str, int]) -> list[str]:
    """Task.md's Notes section for a long page: a line naming each month's file, newest first, with its notes' size, then
    the page's last runs whose printed lines fit in ``NOTES_LIMIT``, at least one; a last run over the limit alone is cut
    at a line, and the rest of it named."""
    here = task_dir(t.id)

    def link(month: str) -> str:
        return f"[{month}]({rel_link(here, [*here, NOTES_DIR, f'{month}.md'])})"

    named = " · ".join(f"{link(mo)} ({sizes[mo]:,} characters)" if mo in sizes else f"{link(mo)} (captures only)" for mo in months)
    if not found:
        return ["_No notes yet._"]
    first = f"_The notes are long. These are the newest; all of them are by month: {named}_"
    lengths = [_size(_printed(pages, t, here, r.text())) for r in found]
    chosen: list[int] = []
    total = 0
    for i in reversed(range(len(found))):
        more = lengths[i] + (2 if chosen else 0)  # a blank line between two runs
        if chosen and total + more > NOTES_LIMIT:
            break
        chosen.insert(0, i)
        total += more
        if total > NOTES_LIMIT:
            break
    shown = _printed(pages, t, here, "\n".join(found[i].text() for i in chosen))
    while len(chosen) > 1 and _size(shown) > NOTES_LIMIT:  # the page's own spacing or checklist made it longer
        chosen.pop(0)
        shown = _printed(pages, t, here, "\n".join(found[i].text() for i in chosen))
    if _size(shown) <= NOTES_LIMIT:
        return [first, "", *shown]
    kept: list[str] = []
    size = -1  # the lines' characters, with a line break between each two
    for line in shown:
        if kept and size + 1 + len(line) > NOTES_LIMIT:
            break
        kept.append(line)
        size += 1 + len(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return [first, "", *kept, "", f"_The rest of this day is in {link(found[chosen[-1]].month)}._"]


def _note_files(folder: Path) -> list[Path]:
    """The month files in a task's Notes folder, read only (none when it isn't there)."""
    return sorted(folder.glob("*.md")) if folder.is_dir() else []


def retire_unused(fs: SafeFS, folder: Path, keep: set[str], why: str, at: datetime) -> int:
    """Retire each month file in ``folder`` whose month isn't in ``keep``: rewritten as one line saying ``why`` ("{month}"
    in it is the file's month), never deleted. Returns how many were retired."""
    return sum(agent_pack.retire(fs, p, why.format(month=p.stem), at) for p in _note_files(folder) if p.stem not in keep)


def write(pages: Pages, data_root: Path, fs: SafeFS, t: Task, long: Long | None) -> int:
    """Write a long page's month files (``long``), retiring a month left with nothing; or, for a page that isn't long,
    retire every month file it had. Returns how many files were written."""
    folder = data_root.joinpath(*task_dir(t.id), NOTES_DIR)
    if long is None:
        return retire_unused(fs, folder, set(), f"{t.id}'s notes fit on its Task.md again", pages.generated_at)
    written = sum(_write(fs, folder / f"{mo}.md", text) for mo, text in long.files.items())
    return written + retire_unused(fs, folder, set(long.files), "{month} has no notes or captures on " + t.id + " any more",
                                   pages.generated_at)
