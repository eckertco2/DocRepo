"""A project's notes (release 5.266; the design workspace's ``docs/mods/notes-tasks-plan.md``, release K: decisions 1104 to
1107, as the owner amended them once board 7 was seen, 2026-12-14), with no Qt: what the page draws beside its words.

- **The Add a heading line** (1104 as amended): on a project's page, one grey line at its top names the stock headings
  (release 5.169, ``docrepo.stock_headings``) the page doesn't have, in Settings' order (``missing_stock``). A click on a
  name writes that heading in its Settings place among the page's own stock headings (``stock_place``).
- **The Meetings heading** (1106 and 1107): a heading DocRepo draws and keeps current on a project's page, listing the
  project's meetings, newest first (``meetings``): what the task page's Meetings section lists (``meeting_rows.rows``), a
  regular meeting left out where the times it met are listed, each with its day, its name without that day and its home
  task when that isn't the project.

Nothing here is written to the page: the editor (``docrepo.ui.page_extras``) and All notes (``detail.Pages``) draw it.
"""
from __future__ import annotations

import re
import weakref
from collections.abc import Iterable
from dataclasses import dataclass

from docrepo import meeting_rows
from docrepo.meeting_rows import MeetingRow
from docrepo.meetings import name_without_day
from docrepo.markup import heading_words
from docrepo.model import Model
from docrepo.stock_headings import StockHeading, same

#: The key the Meetings heading is kept open by, among a page's folded headings (``notes_folds:<task>``): there while it's
#: open; with none, it's folded (1106 as amended: "fully folded by default").
MEETINGS_OPEN = "meetings:open"
#: How many meetings the Meetings heading lists before "Show all" (1107 as amended: "Show the newest 10").
SHOWN = 10
#: The Meetings heading's words, and the heading a page's own level 1 "Meetings" is matched by.
MEETINGS = "Meetings"

_HEADING = re.compile(r"^(#{1,3}) (.*)$")


@dataclass(frozen=True)
class MeetingLine:
    """One meeting on the Meetings heading: its task, its day (ISO, "" when it has none), its name without that day, its
    home task's title (and ID) when that isn't the project ("" otherwise), and its ``meeting_rows`` row, for its notes
    unfolded in All notes (``detail.Pages.meeting_unfold``)."""

    meeting: str
    day: str
    name: str
    home: str = ""
    home_id: str = ""
    row: MeetingRow | None = None


def headings(lines: Iterable[str]) -> list[tuple[int, str]]:
    """Each line's heading as (level, words), (0, "") for a line that isn't one: a page's lines as docs.db keeps them."""
    out = []
    for line in lines:
        m = _HEADING.match(line)
        out.append((len(m.group(1)), " ".join(heading_words(m.group(2)).split())) if m else (0, ""))
    return out


def missing_stock(lines: Iterable[str], settings) -> list[StockHeading]:
    """The stock headings a page's lines lack, in Settings' order (1104): each matched by its level and words, case and
    spacing aside, as the heading list matches them (``StockHeading.key``). ``settings``: a ``Settings``, or the stock
    headings themselves."""
    have = {(level, same(words)) for level, words in headings(lines) if level}
    return [h for h in _stock(settings) if h.key not in have]


def stock_place(lines: list[str], settings, heading: StockHeading) -> int:
    """The line a stock heading is written at when it's made real (1104 as amended, "each in its Settings place"): just
    before the first stock heading on the page that comes after it in Settings' order; else after the section of the last
    one that comes before it, that is before the next level 1 heading after that one, or at the page's end; with none of
    them on the page, at its top (0)."""
    order = [h.key for h in _stock(settings)]
    if heading.key not in order:
        return 0
    rank = order.index(heading.key)
    found = headings(lines)
    at: dict[tuple[int, str], int] = {}
    for n, (level, words) in enumerate(found):
        key = (level, same(words))
        if level and key in order and key not in at:
            at[key] = n
    later = [at[k] for k in order[rank + 1:] if k in at]
    if later:
        return min(later)
    earlier = [at[k] for k in order[:rank] if k in at]
    if not earlier:
        return 0
    last = max(earlier)
    for n in range(last + 1, len(found)):
        if found[n][0] == 1:
            return n
    end = len(found)
    while end > last + 1 and not lines[end - 1].strip():
        end -= 1  # after the section's words, not after the empty lines at the page's end
    return end


def is_meetings(level: int, words: str) -> bool:
    """Whether a heading is the page's own Meetings heading, typed: a level 1 "Meetings" (it takes the drawn list)."""
    return level == 1 and same(words) == same(MEETINGS)


def _stock(settings) -> list[StockHeading]:
    if hasattr(settings, "stock"):
        return list(settings.stock())
    return list(settings or ())


# ---- the meetings ----
_KEPT: "weakref.WeakKeyDictionary[Model, dict[tuple[str, bool], list[MeetingLine]]]" = weakref.WeakKeyDictionary()


def meetings(model: Model, project_id: str, stop_at_projects: bool = True) -> list[MeetingLine]:
    """A project's meetings for its Meetings heading (1107), newest first: ``meeting_rows.rows`` (its meetings at any
    depth, and meetings elsewhere whose notes made or changed something on its tasks; with ``stop_at_projects``, as the
    page's Include inner projects is off, not going into a project inside), with a regular meeting left out where any of
    the times it met are listed. Kept per model, so a page shown again doesn't read every capture again.

    5.254's ``meeting_page.section`` (Project.md's Meetings) starts from the same rows but keeps a regular meeting and
    orders by its own day, so the two aren't one list."""
    kept = _KEPT.get(model)
    if kept is None:
        kept = {}
        _KEPT[model] = kept
    key = (project_id, bool(stop_at_projects))
    if key not in kept:
        kept[key] = _meetings(model, project_id, stop_at_projects)
    return kept[key]


def forget(model: Model) -> None:
    """The kept lists for ``model`` dropped, for the timing (``docrepo.timings``), which times a page opened afresh."""
    _KEPT.pop(model, None)


def _series(model: Model, meeting_id: str) -> str | None:
    """The regular meeting a time it met is under (``meeting_page.series_of``'s rule): its first parent that's a meeting
    with a recurrence, not a collection."""
    return next((p for p in model.parents_of(meeting_id) if p in model.tasks and model.tasks[p].meeting
                 and model.tasks[p].recurrence and not model.tasks[p].collection), None)


def _meetings(model: Model, project_id: str, stop_at_projects: bool) -> list[MeetingLine]:
    from docrepo.save import follow_up_home  # save imports the pages, which import this

    if project_id not in model.tasks:
        return []
    found = meeting_rows.rows(model, project_id, stop_at_projects)
    series = {s for r in found if (s := _series(model, r.meeting)) is not None and s != r.meeting}
    out = []
    for r in found:
        if r.meeting in series:  # a regular meeting, one of whose times is listed
            continue
        t = model.tasks[r.meeting]
        home = follow_up_home(model, r.meeting)
        named = home if home and home != project_id and home != r.meeting and home in model.tasks else ""
        out.append(MeetingLine(r.meeting, r.day, name_without_day(t.title, r.day), model.tasks[named].title if named else "", named, r))
    return out


def last_day(found: list[MeetingLine]) -> str:
    """The newest meeting's day (ISO), "" when none has one."""
    return next((x.day for x in found if x.day), "")
