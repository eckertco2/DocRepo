"""The progress report (release 5.294, the design workspace's ``docs/mods/reports-handover-plan.md``, section 3, decisions
1440 to 1445; the cold-eyes plan's decisions 504 to 508 as they amend them): what happened in a window, and what's next,
in blocks a reader can paste into an email. It reads only what docs.db holds, as the Activity view does, and writes one
file, the report kept in ``Reports`` in the data root when it's copied (``keep``). No Qt here: ``docrepo/ui/progress_report.py``
is its window.

- **Its blocks are Activity's groups** (decision 1441): by project (``Model.home_of``), in Activity's order, Not in a project
  last; by person, group or label, as Activity shows them; with No grouping, one block, Everything shown. Captures not
  filed yet aren't in a report: they're on no task. A report on one task (``scope``) is that task and every task under
  it, in blocks by the projects inside it, the task's own block first; a task whose project is above it is in the task's
  own block.
- **A block's sections** (decision 1442), each left out when empty: its state and latest update (a task's block only);
  What happened (Closed, New task, Update, Decision, Key date done, then a line counting the rest); What's next (open tasks
  due, and key dates not done, in the next 14 days); Waiting (each open wait, in its own words); Overdue. Routine tasks,
  meetings, plant events and collections are left out of the last three, as the weekly review leaves them out.
- **Written as headings and bullets, never tables** (``markdown``, ``html``), so it reads the same pasted, in an email and
  as Markdown.
- **Since the last report** (decision 1445): the day after the newest report kept, read from the files' names alone
  (``last_report``).

The words that name it are here, in one place (decision 1440 is the owner's to confirm): ``NAME`` and the commands'
words below.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from docrepo import decisions, key_dates, project_page, review, waits
from docrepo.activity import Activity, Filter, Line
from docrepo.dates import long_date, to_date
from docrepo.kinds import NOT_IN_A_PROJECT, is_work
from docrepo.model import Model, StatusEntry, Task
from docrepo.safe_fs import SafeFS
from docrepo.schedule import due_of
from docrepo.stories import is_none

# ---- the words (decision 1440): change them here ----
#: The feature's name: "Status" is a retired word, so it's a progress report (it reports what Log progress logs).
NAME = "Progress report"
#: The task page's and the work window's More item (decision 1443).
MENU = f"{NAME}…"
#: Activity's command, beside Copy as Markdown, and its tip.
MAKE = "Make report"
MAKE_TIP = f"A {NAME.lower()} of what's shown"
#: The weekly review's Done step's command.
WEEKLY = "Make this week's report"
#: The folder in the data root a report is kept in when it's copied (decision 1444).
REPORTS = "Reports"
#: The one block with No grouping.
EVERYTHING = "Everything shown"
#: How far ahead What's next looks, in days (decision 1442).
AHEAD_DAYS = 14
#: The report's title after its name, by Activity's grouping: "Progress report: by project".
BY = {"none": EVERYTHING.lower(), "top": "by project", "person": "by person", "group": "by group", "label": "by label"}
#: A block's sections, in order (decision 1442).
HAPPENED, NEXT, WAITING, OVERDUE = "What happened", "What's next", "Waiting", "Overdue"
#: The rest of what happened, counted in one line: each kind's word, as Activity's first kind names it.
REST_WORDS = (("note", "note", "notes"), ("email", "email", "emails"), ("doc", "document", "documents"),
              ("agenda", "agenda item", "agenda items"), ("change", "other change", "other changes"))
#: A status log field the report reads, as the history keeps it.
UPDATE, STATE, KEY_DATE_DONE = "Current status", "State", "Key date done"

_FILE_NAME = re.compile(rf"^(\d{{4}}-\d{{2}}-\d{{2}}) \d{{4}} {re.escape(NAME)}\b.*\.md$", re.I)
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass
class Block:
    """One block of a report: a project, a person, a group, a label, Not in a project, or Everything shown. ``task`` is its
    task, for a project's block or a report's own task; ``state`` and ``latest`` its first line (decision 1442's section 1);
    the rest are its sections' lines, each a short line, left out when empty."""

    title: str
    task: str | None = None
    state: str = ""
    latest: str = ""
    happened: list[str] = field(default_factory=list)
    next: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)
    overdue: list[str] = field(default_factory=list)

    @property
    def head(self) -> str:
        """Its first line: "In progress · “Vendor drawings back; review Tuesday” (Mon 14 Dec)"; nothing for a block that
        isn't a task's."""
        return " · ".join(x for x in (self.state, self.latest) if x)

    def sections(self) -> list[tuple[str, list[str]]]:
        """Its sections that have something in them, in order."""
        return [(name, lines) for name, lines in ((HAPPENED, self.happened), (NEXT, self.next), (WAITING, self.waiting),
                                                  (OVERDUE, self.overdue)) if lines]

    def empty(self) -> bool:
        return not self.head and not self.sections()


# ---- the window ----
def span_words(span: tuple[date, date], today: date) -> str:
    """The window as a report says it, with its days named, as it's read later: "Mon 5 Oct to Thu 8 Oct"."""
    a, b = span
    return long_date(a, today) if a == b else f"{long_date(a, today)} to {long_date(b, today)}"


def title_of(m: Model, how: str, scope: str | None = None) -> str:
    """What a report is of, after its name: the task's title, or the grouping, "by project"."""
    if scope is not None and scope in m.tasks:
        return m.task(scope).title
    return BY.get(how, BY["top"])


def heading(what: str) -> str:
    return f"{NAME}: {what}"


# ---- making it ----
class _Maker:
    """The reads one report shares: the status log by its line's key and by the capture that made it."""

    def __init__(self, m: Model, today: date, span: tuple[date, date], content_of: Callable[[str], str | None] | None) -> None:
        self.m, self.today, self.span, self.content_of = m, today, span, content_of
        self.by_capture: dict[str, list[StatusEntry]] = {}
        for e in m.status:
            if e.via:
                self.by_capture.setdefault(e.via, []).append(e)

    def in_window(self, stamp: str) -> bool:
        return self.span[0].isoformat() <= stamp[:10] <= self.span[1].isoformat()

    def entries(self, line: Line) -> list[StatusEntry] | None:
        """The history's entries a line stands for: a change's own, an update's (its capture's, on its task); None for a
        line that isn't a change or an update."""
        if line.kinds[0] == "change" and line.key.startswith("e:"):
            i = int(line.key[2:])
            return [self.m.status[i]] if i < len(self.m.status) else []
        if line.kinds[0] == "update":
            return [e for e in self.by_capture.get(line.open[1], []) if e.task == line.task]
        return None

    def name(self, task_id: str, own: str | None) -> str:
        """" on <title>" for a task that isn't the block's own; nothing for its own."""
        return "" if task_id == own or task_id not in self.m.tasks else f" on {self.m.task(task_id).title}"

    # ---- section 1 ----
    def latest(self, t: Task) -> tuple[str, str]:
        """Its latest update and the update's day, as ("“words” (Mon 14 Dec)", "YYYY-MM-DD"); ("", "") with none."""
        found = project_page.updates(self.m, t)
        if not found:
            return "", ""
        day, words = found[0]
        return f"“{words}” ({long_date(to_date(day), self.today)})", day

    # ---- section 2 ----
    def happened(self, lines: list[Line], own: str | None, latest: tuple[str, str], task_ids: list[str]) -> list[str]:
        """What happened (decision 1442's section 2): each task closed, each new task, each update with its words and day,
        each decision dated in the window, each key date done; then one line counting the rest."""
        m = self.m
        closed: dict[str, str] = {}
        new: list[str] = []
        updates: dict[tuple[str, str, str], str] = {}
        done: list[str] = []
        rest: dict[str, int] = {}
        # A capture lands on its task's notes page too: that day's "Notes edited" is counted only with no capture beside it.
        captured = {(x.task, x.at[:10]) for x in lines if "capture" in x.kinds}
        for line in lines:
            kind = line.kinds[0]
            if line.key.startswith("p:") and (line.task, line.at[:10]) in captured:
                continue
            if kind == "task":
                if line.about in m.tasks:
                    new.append(f"New task: {m.task(line.about).title}")
                continue
            found = self.entries(line)
            if found is None:
                rest[kind] = rest.get(kind, 0) + 1
                continue
            told = False
            for e in found:
                t = m.tasks.get(e.task)
                if t is None:
                    continue
                if e.field == UPDATE and not is_none(e.to_value) and (e.to_value or "").strip():
                    words = " ".join((e.to_value or "").split())
                    key = (e.task, e.at[:10], words)
                    told = True
                    # The block's own latest update is its first line already.
                    if not (e.task == own and latest[1] == e.at[:10] and latest[0].startswith(f"“{words}”")):
                        updates.setdefault(key, f"Update{self.name(e.task, own)}: “{words}” ({long_date(to_date(e.at), self.today)})")
                elif e.field == STATE and e.to_value == "Closed":
                    told = True
                    if t.state == "Closed":  # still closed: one reopened since isn't said closed
                        closed.setdefault(e.task, f"Closed: {t.title}")
                elif e.field == KEY_DATE_DONE and not is_none(e.to_value):
                    told = True
                    done.append(f"Key date done{self.name(e.task, own)}: {e.to_value} ({long_date(to_date(e.at), self.today)})")
            if not told:
                rest["change"] = rest.get("change", 0) + 1
        said: list[str] = []
        listed = set()
        for d in decisions.of_tasks(m, task_ids, self.content_of):
            if self.in_window(d.saved):
                listed.add(d.capture)
                where = ", ".join(x for x in (m.task(d.task).title if d.task != own and d.task in m.tasks else "",
                                              long_date(to_date(d.day), self.today)) if x)
                said.append(f"Decision: {d.words.rstrip('.')} ({where})")
        said.reverse()  # oldest first, as the rest of What happened
        # A decision's own capture is said as the decision, not counted again as a note.
        for line in lines:
            if line.open[0] == "capture" and line.open[1] in listed and line.kinds[0] in rest:
                rest[line.kinds[0]] -= 1
        counts = [f"{n} {one if n == 1 else many}" for kind, one, many in REST_WORDS if (n := rest.get(kind, 0)) > 0]
        return [*closed.values(), *new, *updates.values(), *said, *done, *([f"Also {', '.join(counts)}"] if counts else [])]

    # ---- sections 3 to 5 ----
    def work(self, task_ids: Iterable[str], parked: bool = False) -> list[Task]:
        """The open work among these: not a routine task, a meeting, a plant event or a collection (the review's
        ``standing``), nor closed or discarded; nor parked, but for Waiting (``parked``), since a parked task keeps its
        wait (release 5.155)."""
        m = self.m
        out = [m.task(x) for x in dict.fromkeys(task_ids) if x in m.tasks]
        return [t for t in out if (is_work(t) or (parked and t.state == "Parked" and not t.discarded and not t.collection))
                and not review.standing(t)]

    def ahead(self, tasks: list[Task]) -> list[str]:
        """What's next: open tasks due, and key dates not done, in the next 14 days, soonest first."""
        found: list[tuple[date, str, str]] = []
        last = self.today + timedelta(days=AHEAD_DAYS)
        for t in tasks:
            d = due_of(t, self.today)
            if d is not None and self.today <= d.date <= last:
                found.append((d.date, t.title.lower(), f"{t.title}, {d.label.lower()} {long_date(d.date, self.today)}"))
        for kd in key_dates.due(self.m, self.today, days=AHEAD_DAYS, task_ids={t.id for t in tasks}):
            if not kd.overdue and kd.day >= self.today:
                found.append((kd.day, kd.task.title.lower(), f"{kd.task.title}: {kd.text(self.today)}"))
        return [words for *_, words in sorted(found, key=lambda x: (x[0], x[1]))]

    def waiting(self, tasks: list[Task]) -> list[str]:
        """Each open wait on these, in its own words, with since when: "Installation: Asked Tom Becker for an update, since
        Mon 5 Oct"; once its follow-up day has come, "no reply since". One on a meeting says its day, and nothing of a reply
        (release 5.345, decision 1759)."""
        out = []
        for t in tasks:
            w = waits.current(self.m, t.id)
            if w is None:
                continue
            if w.on_meeting:
                typed = waits.typed_line(w)
                named = waits.words(self.m, w, self.today)
                out.append((w.since, f"{t.title}: {f'{typed}, ' if typed else ''}{named}"))
                continue
            words = w.line.strip().rstrip(".") if w.line.strip() else f"Waiting on {waits.who(self.m, w, full=True)}"
            since = long_date(to_date(w.since[:10]), self.today)
            out.append((w.since, f"{t.title}: {words}, {'no reply since' if w.late(self.today) else 'since'} {since}"))
        return [words for _, words in sorted(out)]

    def overdue(self, tasks: list[Task]) -> list[str]:
        """Open tasks past their due day, oldest first."""
        found = [(d.date, t.title.lower(), f"{t.title}, {d.label.lower()} {long_date(d.date, self.today)}")
                 for t in tasks if (d := due_of(t, self.today)) is not None and d.date < self.today]
        return [words for *_, words in sorted(found, key=lambda x: (x[0], x[1]))]

    def block(self, title: str, task: str | None, lines: list[Line], work: Iterable[str]) -> Block:
        """A block: its lines' tasks, and for a task's block every open task in its work, for What's next, Waiting and
        Overdue."""
        m = self.m
        b = Block(title, task)
        latest = ("", "")
        if task is not None and task in m.tasks:
            t = m.task(task)
            b.state = "Collection" if t.collection else t.state
            latest = self.latest(t)
            b.latest = latest[0]
        abouts = [x.about for x in lines if x.about]
        work = list(work)
        task_ids = list(dict.fromkeys([*([task] if task else []), *abouts]))
        # A decision is the block's when it's on one of its lines' tasks, or anywhere in a task block's work.
        b.happened = self.happened(lines, task, latest, list(dict.fromkeys([*task_ids, *work])))
        tasks = self.work([*task_ids, *work])
        b.next, b.waiting, b.overdue = self.ahead(tasks), self.waiting(self.work([*task_ids, *work], parked=True)), self.overdue(tasks)
        return b


def make(m: Model, today: date, span: tuple[date, date], how: str = "top", f: Filter = Filter(),  # noqa: B008 - frozen
         scope: str | None = None, content_of: Callable[[str], str | None] | None = None) -> list[Block]:
    """A report's blocks (decision 1441): Activity's lines for ``span``, kept by Activity's People and Labels only (What
    doesn't narrow a report: it has sections of its own), and to ``scope`` (a task and everything under it) when given,
    grouped as Activity groups them by ``how``. ``content_of`` reads a decision's words from its capture."""
    act = Activity(m, today)
    keep = Filter(f.people, f.labels)
    lines = [x for x in act.lines(*span) if x.task and act.passes(x, keep)]  # a capture not filed yet is on no task
    maker = _Maker(m, today, span, content_of)
    if scope is not None:
        return _scoped(m, act, maker, lines, scope)
    if how == "none":
        b = maker.block(EVERYTHING, None, lines, ())
        return [] if b.empty() else [b]
    out = []
    for g in act.groups(lines, how, keep):
        if g.unfiled:
            continue
        work = m.work_of(g.task) if g.task else ()
        out.append(maker.block(g.name, g.task, g.lines, work))
    return [b for b in out if not b.empty()]


def _scoped(m: Model, act: Activity, maker: _Maker, lines: list[Line], scope: str) -> list[Block]:
    """A report on one task (decision 1443): the task and every task under it, in blocks by project inside it, its own
    block first; a line whose project is above the task, or that's in no project, is in the task's own block."""
    if scope not in m.tasks:
        return []
    ids = {scope, *m.descendants_of(scope)}
    homes: dict[str, list[Line]] = {scope: []}
    for line in lines:
        if line.task not in ids and line.about not in ids:
            continue
        home = m.home_of(line.about if line.task not in ids else line.task)
        homes.setdefault(home if home in ids else scope, []).append(line)
    order = act.tree_order()
    keys = [scope, *sorted((k for k in homes if k != scope), key=lambda k: order.get(k, 1 << 30))]
    out = [maker.block(m.task(k).title, k, homes[k], m.work_of(k)) for k in keys]
    return [b for i, b in enumerate(out) if i == 0 or not b.empty()]


# ---- what it says, as Markdown and as HTML ----
def parts(blocks: list[Block], span: tuple[date, date], today: date, what: str) -> list[tuple[str, str]]:
    """The report as a list of (kind, words): "h2" its title, "p" a line, "h3" a block's title, "b" a section's name and
    "li" an item, so ``markdown`` and ``html`` say the same."""
    out = [("h2", heading(what)), ("p", span_words(span, today))]
    if not blocks:
        out.append(("p", f"Nothing happened from {span_words(span, today)}."))
    for b in blocks:
        out.append(("h3", b.title))
        if b.head:
            out.append(("p", b.head))
        for name, lines in b.sections():
            out.append(("b", name))
            out += [("li", x) for x in lines]
    return out


def markdown(blocks: list[Block], span: tuple[date, date], today: date, what: str) -> str:
    """The report as Markdown: headings, lines and bullets, never a table."""
    out: list[str] = []
    for kind, words in parts(blocks, span, today, what):
        if kind == "li":
            out.append(f"- {words}")
            continue
        if out and out[-1] != "":
            out.append("")
        out.append({"h2": "## ", "h3": "### ", "b": "**"}.get(kind, "") + words + ("**" if kind == "b" else ""))
        out.append("")
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def html(blocks: list[Block], span: tuple[date, date], today: date, what: str) -> str:
    """The report as HTML, its words escaped: ``<h2>``, ``<h3>``, a paragraph a line, a section's name in bold and its
    items a ``<ul>``. No style of its own, so it pastes as the program it goes into writes."""
    out: list[str] = []
    in_list = False
    for kind, words in parts(blocks, span, today, what):
        if kind == "li":
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{escape(words)}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        out.append({"h2": f"<h2>{escape(words)}</h2>", "h3": f"<h3>{escape(words)}</h3>",
                    "b": f"<p><b>{escape(words)}</b></p>"}.get(kind, f"<p>{escape(words)}</p>"))
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


# ---- its email (decision 1446) ----
#: Its command in the report window, beside Copy.
EMAIL = "Email"
#: The kind a report's T-mail is kept as in ``t_mails`` (decision 1446; schema 25 kept it for decision 507).
T_MAIL_KIND = "report"


def subject(what: str, span: tuple[date, date], today: date, task_title: str | None = None) -> str:
    """An emailed report's Subject (decision 1446): "<title>: progress report, <window>" for one task's, else its heading
    and window, "Progress report: by project, Mon 5 Oct to Thu 8 Oct"."""
    window = span_words(span, today)
    if task_title is not None:
        return f"{task_title}: {NAME.lower()}, {window}"
    return f"{heading(what)}, {window}"


def plain(blocks: list[Block], span: tuple[date, date], today: date, what: str) -> str:
    """The report as plain lines, for an email's words (decision 1446; the HTML is Copy's): its window, then each block's
    title, its first line, each section's name and its items as "- " lines, a blank line before each title and section.
    The heading is the email's Subject, so it isn't said again."""
    out: list[str] = []
    for kind, words in parts(blocks, span, today, what)[1:]:
        if kind in ("h3", "b") and out:
            out.append("")
        out.append(f"- {words}" if kind == "li" else words)
    return "\n".join(out)


# ---- kept in Reports (decisions 1444 and 1445) ----
def file_part(words: str) -> str:
    """Words as part of a file's name: what Windows won't have in one made a dash, at most 80 characters."""
    return _UNSAFE.sub("-", words).strip(" .")[:80].strip(" .") or "report"


def last_report(data_root: Path) -> date | None:
    """The day of the newest report kept in ``Reports``, read from the files' names alone; None with none."""
    folder = data_root / REPORTS
    try:
        names = [p.name for p in folder.iterdir() if p.is_file()]
    except OSError:
        return None
    days = [x.group(1) for x in map(_FILE_NAME.match, names) if x]
    try:
        return date.fromisoformat(max(days)) if days else None
    except ValueError:
        return None


def keep(fs: SafeFS, data_root: Path, text: str, at: datetime, what: str) -> Path:
    """Keep a report in ``Reports`` in the data root, as ``<YYYY-MM-DD HHMM> Progress report <what>.md``, never over
    another: `` (2)`` and on, after checking the name is free."""
    base, n = f"{at:%Y-%m-%d %H%M} {NAME} {file_part(what)}", 2
    path = data_root / REPORTS / f"{base}.md"
    while path.exists():
        path, n = data_root / REPORTS / f"{base} ({n}).md", n + 1
    return fs.write_text(path, text if text.endswith("\n") else text + "\n")


__all__ = ["AHEAD_DAYS", "BY", "Block", "EMAIL", "EVERYTHING", "MAKE", "MENU", "NAME", "NOT_IN_A_PROJECT", "REPORTS", "T_MAIL_KIND",
           "WEEKLY", "heading", "html", "keep", "last_report", "make", "markdown", "parts", "plain", "span_words", "subject", "title_of"]
