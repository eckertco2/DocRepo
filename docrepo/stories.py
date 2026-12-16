"""The status log and the raw text log as stories: dated prose, oldest first.

A task's status log story opens with how the task began, then tells each update
in words ("Due date moved to Fri 23 Oct."), with its direct subtasks as one-line
milestones and, for an agenda target, its agenda items as they're added and
closed. Its raw text log reads like a journal: each capture and document version
with what it is, its title and its text. The browse tool shows each subtask's
story as a chapter of its own.

Ported from the mockup's ``model.js`` (``updatesOf``, ``storyOf``, ``fieldSentence``,
``stateWords``, ``gist``, ``initialOf``, ``joinedAt``, ``descTree``) and ``detail.js``
(``noteItem``, ``versionItem``).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date

from docrepo import items, markup
from docrepo.dates import long_date, short, to_date
from docrepo.links import document_lines
from docrepo.model import TODAY, AgendaItem, Capture, Model, StatusEntry, Version, is_person
from docrepo.text import is_file_line, plain_text, sentences

#: A capture's content text, by its ID ("" when its capture.md can't be read).
ContentOf = Callable[[str], str]

_DATE = re.compile(r"\d{4}-\d\d-\d\d\Z")
#: The fields a template can change on a task, as the status log names them (release 5.45).
TEMPLATE_FIELDS = ("Title", "Description", "Labels", "Inherit parent labels", "Lead", "Assignees", "Lead hours", "Assignee hours", "Urgent", "Meeting",
                   "Plant event", "Recurrence", "Duration", "Runs through weekends", "Lead hours a day", "Assignee hours a day", "Lead hours a week", "Assignee hours a week")


def is_none(value: str | None) -> bool:
    return value is None or value == "" or value == "None"


def list_of(value: str | None, sep: str = r",\s*") -> list[str]:
    return [] if is_none(value) else [x for x in re.split(sep, str(value)) if x]


def and_list(items: list[str]) -> str:
    return "".join(items) if len(items) < 2 else ", ".join(items[:-1]) + " and " + items[-1]


def clip(text: str, limit: int = 140) -> str:
    """Text cut at a word before ``limit`` characters, ending in …"""
    return text if len(text) <= limit else re.sub(r"\s+\S*\Z", "", text[:limit]) + "…"


def state_words(from_state: str, to_state: str) -> str:
    """What a state change means, in words. The story shows it as a chip."""
    if to_state in ("Closed", "Parked"):
        return to_state
    if to_state == "In progress":
        return "Picked back up" if from_state == "Parked" else "Reopened" if from_state == "Closed" else "Work started"
    return "Reopened" if from_state == "Closed" else "Set back to Not started"


@dataclass(frozen=True)
class Update:
    """One update to a task: the changes made together (same time, same source), and the state and status after it."""

    at: str
    via: str
    changes: list[StatusEntry]
    state: str
    status: str
    state_changed: bool
    status_changed: bool
    others: list[StatusEntry]


@dataclass
class Event:
    """One entry in a status log story.

    ``kind`` is "created" (how the task began), "update" (one update in words) or "sub" (a one-line milestone: a
    subtask, or an agenda item on this task's agenda). ``task`` is the subtask or the agenda item's subject; it's None
    for a note-only agenda item, whose note is ``text``.
    """

    at: str
    kind: str
    state: str = ""
    state_words: str = ""
    main: str = ""
    facts: list[str] = field(default_factory=list)
    via: str | None = None
    parents: list[str] = field(default_factory=list)
    how: str = ""  # created: new, import or unfiled
    text: str = ""
    status: str = ""
    task: str | None = None
    verb: str = ""
    note: str = ""
    #: An update in the owner's own words (release 5.203, the notes history plan's decision 901): a latest update typed, or
    #: an Update capture's words. The History shows it, and only it among the updates (``history``, decision 921).
    said: bool = False


def history(events: list[Event], every: bool = False) -> list[Event]:
    """What the History shows of a task's story (release 5.203, the notes history plan's decisions 901 to 903, with 921 of
    the memos of 2026-12-01): how the task began and each update in the owner's words, with its state chip when the same
    update changed the state. A change of state alone (the circle, Edit task), an update's other changes, its subtasks'
    milestones and its agenda items aren't in it. With ``every`` (Show every change, decision 902), the whole story.
    Applied only when the History is drawn: the story, the status log and every other reader of them keep every change
    (decision 903)."""
    if every:
        return list(events)
    out = []
    for e in events:
        if e.kind == "created":
            out.append(e)
        elif e.kind == "update" and e.said:
            out.append(replace(e, facts=[]) if e.facts else e)
    return out


@dataclass(frozen=True)
class RawItem:
    """One raw text log entry as a journal entry: what it is, its title, then its summary or text."""

    at: str
    lead: str  # "Note", "Update · Due date moved to Fri 23 Oct.", "Email from …", "Document version · …"
    title: str
    capture: str | None  # the capture it is (its title opens it)
    document: str | None  # for a document version, its document
    text: str  # the text shown; with a summary, the original behind a toggle
    summary: str | None
    summary_type: str | None
    original_label: str  # what the toggle for the original says
    documents: tuple[tuple[str, str, str], ...] = ()  # (id, name, description) of the capture's files
    formatted: bool = False  # ``text`` is markup (mods log round 2, M0045; ``docrepo.markup``)
    from_notes: str | None = None  # an item (release 5.8): the notes it came from, and the notes' task
    from_title: str = ""


class Stories:
    """Stories for the tasks in one Model, as of ``today``. ``me_name`` is the owner's name, told as "I"."""

    def __init__(self, model: Model, today: date, content_of: ContentOf, me_name: str | None = None) -> None:
        self.m = model
        self.today = today
        self.content_of = content_of
        self.me_name = me_name
        self._logs: dict[str, list[StatusEntry]] = {}
        #: What each capture did on each task (release 5.161, the busy page plan's decision 738): the status log's lines by
        #: (the capture that made them, their task), and the agenda items by (the capture that added them, their subject),
        #: each in docs.db's order. Built once, the first time a raw text log entry asks, as a Model doesn't change; a raw
        #: text log entry went through the whole status log and agenda for each capture before.
        self._said: dict[tuple[str, str], list[StatusEntry]] | None = None
        self._added: dict[tuple[str, str | None], list[AgendaItem]] | None = None
        #: The Update captures picked for each task, in ID order, and the agenda items on each target's agenda, in docs.db's
        #: order (decision 739), each built once as the two above are.
        self._updates: dict[str, list[Capture]] | None = None
        self._agendas: dict[str, list[AgendaItem]] | None = None
        #: The data root's Settings, when known: the reference fields a capture's operators can name, for its notes page's
        #: change lines (release 5.150, ``notes_page.rewrite_of``).
        self.settings = None

    # ---- values in words ----
    def as_date(self, value: str) -> str:
        return long_date(to_date(value), self.today) if _DATE.match(value or "") else value

    def names(self, person_ids: list[str]) -> str:
        return ", ".join(self.m.person_name(p) for p in person_ids) or "None"

    def _is_me(self, name: str) -> bool:
        return name == "Me" or (self.me_name is not None and name == self.me_name)

    def field_sentence(self, e: StatusEntry) -> str:
        """One changed field as a sentence. Only the new value is named; "moved" says it had one before."""
        f, before, after = e.field, e.from_value, e.to_value

        def dated(what: str) -> str:
            if is_none(after):
                return f"{what} cleared."
            return f"{what} {'set for' if is_none(before) else 'moved to'} {self.as_date(after)}."

        def diff(sep: str) -> tuple[list[str], list[str]]:
            a, b = list_of(before, sep), list_of(after, sep)
            return [x for x in b if x not in a], [x for x in a if x not in b]

        def who(xs: list[str]) -> str:
            return and_list(["I" if self._is_me(n) else n for n in xs])

        def many(xs: list[str]) -> bool:
            return len(xs) > 1 or self._is_me(xs[0])

        if f in ("Start tie", "Due tie"):  # release 5.50
            return f"{f} removed." if is_none(after) else f"{f}: {after}." if is_none(before) else f"{f}: {before} → {after}."
        if f in ("Start", "Due") and e.via.startswith("Follows "):
            return f"{f} {'None' if is_none(before) else self.as_date(before)} → {'None' if is_none(after) else self.as_date(after)} · {e.via}."
        if f in TEMPLATE_FIELDS and e.via.startswith("Template: "):  # release 5.45 (decision 187): a template's own change
            if f == "Description":
                return f"Description reworded · {e.via}."
            return f"{f} {'None' if is_none(before) else before} → {'None' if is_none(after) else after} · {e.via}."
        if f == "Agenda":
            if e.target == TODAY:  # mods log round 1, M0016
                return "Added to Today." if is_none(before) else "Done for today." if after == "Done" else "Taken off Today."
            person = is_person(e.target)
            name = self.m.person_name(e.target) if person else after if is_none(before) else before
            if is_none(before):
                return f"Added to {name}'s agenda." if person else f"Added to the agenda of {name}."
            if after == "Discussed":
                return f"Discussed with {name}." if person else f"Discussed at {name}."
            return f"Taken off {name}'s agenda." if person else f"Taken off the agenda of {name}."
        if f == "Due":
            return dated("Due date")
        if f in ("Deadline", "Start"):
            return dated(f)
        if f == "Reminder":
            return "Reminder cleared." if is_none(after) else f"Reminder set for {self.as_date(after)}."
        if f == "Repeat until":
            return "Repeats with no end date." if is_none(after) else f"Repeats until {self.as_date(after)}."
        if f == "Deadline description":
            return "Deadline description cleared." if is_none(after) else f"Deadline: {after}."
        if f == "Lead":
            add, rm = diff(r",\s*")
            return " ".join(x for x in (add and f"{who(add)} now lead{'' if many(add) else 's'}.",
                                        rm and f"{who(rm)} no longer lead{'' if many(rm) else 's'}.") if x)
        if f == "Assignees":
            add, rm = diff(r",\s*")
            return " ".join(x for x in (add and f"{who(add)} {'were' if len(add) > 1 else 'was'} assigned.",
                                        rm and f"{who(rm)} {'were' if len(rm) > 1 else 'was'} unassigned.") if x)
        if f.endswith("'s involvement"):  # release 5.47
            tail = f" · {e.via}" if e.via.startswith("Template: ") else ""
            return f"{f} {before} → {after}{tail}."
        if f == "Duration":  # release 5.46
            days = f"{after} day{'' if after == '1' else 's'}"
            return "Duration cleared." if is_none(after) else f"Duration set to {days}." if is_none(before) else f"Duration {before} → {days}."
        if f == "Runs through weekends":
            return "Runs through weekends." if after == "Yes" else "Counts workdays only."
        if f in ("Lead hours a day", "Assignee hours a day", "Lead hours a week", "Assignee hours a week"):
            return f"{f} cleared." if is_none(after) else f"{f} set to {after}." if is_none(before) else f"{f} {before} → {after}."
        if f in ("Lead hours", "Assignee hours"):
            if is_none(after):
                return f"{f} cleared."
            t = self.m.tasks.get(e.task)
            if t is not None and not is_none(before) and (t.duration is not None or t.rate_of("lead") or t.rate_of("assignee") or e.task in self.m.origins):
                return f"{f} {before} → {after}."  # the design's "Assignee hours 30 → 18", on tasks with a length to follow
            value = f"{after} h" if re.fullmatch(r"\d+(\.\d+)?", after or "") else after
            return f"{f} set to {value}."
        if f == "Urgent":
            return "Marked urgent." if after == "Yes" else "No longer urgent."
        if f == "Priority":  # release 5.23 (decision 76): a move to another bucket
            return "No longer ranked." if is_none(after) else f"Ranked {after}." if is_none(before) else f"Priority moved to {after}."
        if f == "Meeting":
            return "Made a meeting." if after == "Yes" else "No longer a meeting."
        if f == "Project":  # release 5.220 (decision 971)
            return "Made a project." if after == "Yes" else "No longer a project."
        if f == "Recurrence":
            return "No longer repeats." if is_none(after) else f"Now repeats {(after or '').lower()}."
        if f == "Parents":
            add, rm = diff(r";\s*")
            return " ".join(x for x in (add and f"Also put under {and_list(add)}.", rm and f"No longer under {and_list(rm)}.") if x)
        # Fields only the browse tool changes.
        if f == "Title":
            return f"Renamed “{after}”."
        if f == "Description":
            return "Description edited."
        if f == "Labels":
            add, rm = diff(r",\s*")
            return " ".join(x for x in (add and f"Label{'s' if len(add) > 1 else ''} {and_list(add)} added.",
                                        rm and f"Label{'s' if len(rm) > 1 else ''} {and_list(rm)} removed.") if x)
        if f == "Inherit parent labels":
            return "Inherits its parents' labels again." if after == "Yes" else "No longer inherits its parents' labels."
        if f == "Template link":  # release 5.44 (decision 187): the whole sentence is the value
            return f"{before if is_none(after) else after}."
        if f == "Key date":  # release 5.31: its description and dates, as key_dates.log_text writes them
            return (f"Key date added: {after}." if is_none(before) else f"Key date taken off: {before}." if is_none(after)
                    else f"Key date changed: {after}.")
        if f == "Key date done":
            return f"Key date done: {after}." if not is_none(after) else f"Key date not done after all: {before}."
        if f == "Discarded":  # mods log round 1, M0021: the value is the reason
            return "Brought back." if is_none(after) else f"Discarded: {(after or '').rstrip('.')}."
        return f"{f}: {'cleared' if is_none(after) else after}."

    # ---- the status log, as updates ----
    def log(self, task_id: str) -> list[StatusEntry]:
        """The task's status log, oldest first."""
        if task_id not in self._logs:
            self._logs[task_id] = sorted(self.m.status_log_of(task_id), key=lambda e: e.at)
        return self._logs[task_id]

    def update_captures(self, task_id: str) -> list[Capture]:
        """The Update captures picked for a task, discarded ones too, in ID order (release 5.161, decision 739: from one
        index of every capture, where each task's updates went through them all before)."""
        if self._updates is None:
            index: dict[str, list[Capture]] = {}
            for c in self.m.captures.values():
                if c.task and c.has("update"):
                    index.setdefault(c.task, []).append(c)
            self._updates = index
        return self._updates.get(task_id, [])

    def agenda_of(self, task_id: str) -> list[AgendaItem]:
        """The agenda items on a task's agenda, open and closed, in docs.db's order (decision 739: from one index of the
        agenda, where each task's story went through it all before)."""
        if self._agendas is None:
            index: dict[str, list[AgendaItem]] = {}
            for a in self.m.agenda:
                index.setdefault(a.target, []).append(a)
            self._agendas = index
        return self._agendas.get(task_id, [])

    def initial(self, task_id: str, field_name: str, now: str) -> str:
        """A field's value when the task was created: the "from" of its first change, or its value now if it never changed."""
        e = next((x for x in self.log(task_id) if x.field == field_name), None)
        if e is None:
            return now
        return "" if is_none(e.from_value) else e.from_value or ""

    def updates(self, task_id: str) -> list[Update]:
        """The task's updates, oldest first: one per capture or edit, with the state and status right after each.
        An update capture with no field changes still counts."""
        t = self.m.task(task_id)
        entries = self.log(task_id)
        groups: list[dict] = []
        for e in entries:
            g = next((x for x in groups if x["at"] == e.at and x["via"] == e.via), None)
            if g is None:
                g = {"at": e.at, "via": e.via, "changes": []}
                groups.append(g)
            g["changes"].append(e)
        for c in self.update_captures(task_id):
            if not any(g["via"] == c.id for g in groups):
                groups.append({"at": c.saved, "via": c.id, "changes": []})
        groups.sort(key=lambda g: g["at"])

        def first(name: str) -> StatusEntry | None:
            return next((e for e in entries if e.field == name), None)

        first_state, first_status = first("State"), first("Current status")
        state = first_state.from_value if first_state else t.state
        status = ("" if is_none(first_status.from_value) else first_status.from_value) if first_status else t.current_status or ""
        out = []
        for g in groups:
            for e in g["changes"]:
                if e.field == "State":
                    state = e.to_value or ""
                if e.field == "Current status":
                    status = "" if is_none(e.to_value) else e.to_value or ""
            out.append(Update(
                g["at"], g["via"], g["changes"], state or "", status,
                any(e.field == "State" for e in g["changes"]), any(e.field == "Current status" for e in g["changes"]),
                [e for e in g["changes"] if e.field not in ("State", "Current status")],
            ))
        return out

    def said_count(self, task_id: str) -> int:
        """How many updates in the owner's words a task has (release 5.222, the design workspace's
        docs/mods/project-plan.md, decision 987): the updates ``history`` keeps of its story, counted without telling it.
        One pass over its status log and its Update captures, with ``story``'s test for ``said``: an update that changed
        the latest update, or one an Update capture on this task made with words of its own."""
        groups: dict[tuple[str, str], bool] = {}
        for e in self.log(task_id):
            key = (e.at, e.via)
            groups[key] = groups.get(key, False) or e.field == "Current status"
        vias = {via for _at, via in groups}
        n = sum(1 for (_at, via), status in groups.items() if status or self._said_by(via, task_id))
        return n + sum(1 for c in self.update_captures(task_id) if c.id not in vias and self._said_by(c.id, task_id))

    def _said_by(self, via: str | None, task_id: str) -> bool:
        """Whether an update that didn't change the latest update is in the owner's words: an Update capture on this task
        that didn't make it, with words (``story``'s ``main``)."""
        c = self.capture_of(via)
        return bool(c and c.has("update") and c.task == task_id and c.created_task != task_id and self.gist(c))

    # ---- stories ----
    def capture_of(self, via: str | None) -> Capture | None:
        return self.m.captures.get(via) if via else None

    def created_at(self, task_id: str) -> str:
        t = self.m.task(task_id)
        c = self.capture_of(t.created_by)
        return c.saved if c else f"{t.created} 00:00:00"

    def gist(self, c: Capture, limit: int = 240) -> str:
        """A capture's own words: the first paragraph of typed text, cut at a sentence end; else its title."""
        if c.source != "typed":
            return c.title
        p = re.split(r"\n\s*\n", self.words_of(c))[0].strip()
        if len(p) <= limit:
            return p
        cut = p[:limit]
        end = cut.rfind(". ")
        return cut[:end + 1] if end > 60 else re.sub(r"\s+\S*\Z", "", cut) + "…"

    def joined_at(self, child: str, parent: str) -> str | None:
        """When ``parent`` became a parent of ``child`` through a Parents change; None if it was one from the start."""
        title = self.m.task(parent).title
        e = next((x for x in self.log(child) if x.field == "Parents" and title in list_of(x.to_value, r";\s*")
                  and title not in list_of(x.from_value, r";\s*")), None)
        return e.at if e else None

    def story(self, task_id: str) -> list[Event]:
        """The task's status log as a story, oldest first."""
        m, t = self.m, self.m.task(task_id)
        via = t.created_by if self.capture_of(t.created_by) else None
        parents = [p for p in m.parents_of(task_id) if not self.joined_at(task_id, p)]

        def init(name: str, now: str) -> str:
            return self.initial(task_id, name, now)

        recurrence = init("Recurrence", t.recurrence or "")
        deadline_desc = init("Deadline description", t.deadline_desc or "")
        facts = [
            recurrence and f"Repeats {recurrence.lower()}",
            init("Meeting", "Yes" if t.meeting else "") == "Yes" and "Meeting",
            not is_none(init("Lead", self.names(t.leads))) and f"Lead: {init('Lead', self.names(t.leads))}",
            not is_none(init("Assignees", self.names(t.assignees))) and f"Assignees: {init('Assignees', self.names(t.assignees))}",
            init("Due", t.due or "") and f"Due {self.as_date(init('Due', t.due or ''))}",
            init("Deadline", t.deadline or "") and f"Deadline {self.as_date(init('Deadline', t.deadline or ''))}"
            + (f", {deadline_desc}" if deadline_desc else ""),
        ]
        state = init("State", t.state) or t.state
        source = self.capture_of(via)
        how = "import" if t.created_by == "Excel import" else "unfiled" if source and source.filed_to == task_id and source.created_task != task_id else "new"
        events = [Event(self.created_at(task_id), "created", state=state, parents=parents, via=via, text=t.description or "",
                        status=init("Current status", (t.current_status or "") if how == "import" else ""),
                        facts=[x for x in facts if x], how=how)]
        for u in self.updates(task_id):
            before, state = state, u.state
            c = self.capture_of(u.via)
            main = (u.status or "Update cleared.") if u.status_changed else self.gist(c) if c and c.created_task != task_id else ""
            # The owner's own words (decision 901): the latest update typed, or the words of an Update capture on this task.
            said = u.status_changed or bool(main and c and c.has("update") and c.task == task_id)
            events.append(Event(u.at, "update", state=u.state, state_words=state_words(before, u.state) if u.state_changed else "",
                                main=main, facts=[s for s in (self.field_sentence(e) for e in u.others) if s], via=u.via, said=said))
        for k in m.children_of(task_id):
            s = m.task(k)
            joined = self.joined_at(k, task_id)
            verb = "New task under this one" if m.parents_of(k)[0] == task_id and not joined else "Also under this task"
            asg = self.initial(k, "Assignees", self.names(s.assignees))
            due = self.initial(k, "Due", s.due or "")
            who = ", ".join("me" if self._is_me(n) else n for n in list_of(asg))
            note = ", ".join(x for x in (who, not is_none(due) and f"due {short(to_date(due), self.today)}") if x)
            events.append(Event(joined or self.created_at(k), "sub", task=k, verb=verb, note=note))
            st = self.initial(k, "State", s.state) or s.state
            for u in self.updates(k):
                before, st = st, u.state
                if not u.state_changed or not any(x in (u.state, before) for x in ("Closed", "Parked")):
                    continue  # starting work isn't a milestone
                c = self.capture_of(u.via)
                word = "Subtask closed" if u.state == "Closed" else "Subtask parked" if u.state == "Parked" else "Subtask reopened"
                events.append(Event(u.at, "sub", task=k, verb=word,
                                    note=u.status if u.status_changed and u.status else self.gist(c, 140) if c else ""))
        for a in self.agenda_of(task_id):
            events.append(Event(a.added, "sub", task=a.subject, text=a.note, verb="Added to the agenda",
                                note=clip(a.note) if a.subject and a.note else ""))
            if a.closed:
                events.append(Event(a.closed, "sub", task=a.subject, text=a.note,
                                    verb="Taken off the agenda" if a.how == "Removed" else "Discussed"))
        return sorted(events, key=lambda e: (e.at, 0 if e.kind == "created" else 1))

    def subtask_tree(self, task_id: str) -> list[tuple[str, int]]:
        """Every subtask below a task, once each, in tree order, with its depth below the task (0 for a direct subtask)."""
        out: list[tuple[str, int]] = []
        seen: set[str] = set()

        def go(x: str, depth: int) -> None:
            for k in self.m.children_of(x):
                if k not in seen:
                    seen.add(k)
                    out.append((k, depth))
                    go(k, depth + 1)

        go(task_id, 0)
        return out

    # ---- the raw text log ----
    def words_of(self, c: Capture) -> str:
        """A capture's content text in words: a formatted capture's markup without its marks."""
        content = self.content_of(c.id)
        return items.unstore(markup.to_plain(content) if c.formatted else content)

    def capture_body(self, c: Capture) -> str:
        """The text under a capture's title: for typed text, what follows its first sentence; for an email, its body. A
        formatted capture's is markup: its lines but its file lines, and but its first when that's just its title.
        Release 5.8: meeting notes show all their text, and an item its block when it's more than its one line."""
        content = items.unstore(self.content_of(c.id))
        if c.from_notes or c.item == "notes":
            whole = content.strip("\n") if c.formatted else plain_text(content)
            return "" if c.from_notes and "\n" not in whole.strip() else whole
        if c.formatted:
            lines = [line for line in content.split("\n") if not is_file_line(markup.to_plain(line))]
            kept = "\n".join(lines).strip("\n")
            return kept if c.source == "outlook_email" else markup.without_title_line(kept, c.title)
        text = plain_text(content)
        if c.source == "outlook_email":
            return text
        found = sentences(text)
        first = found[0].text if found else ""
        return text[text.index(first) + len(first):].strip() if len(first) <= 100 else text

    def raw_items(self, task_id: str) -> list[RawItem]:
        """The task's raw text log as journal entries, oldest first."""
        out = []
        for e in self.m.raw_log_of(task_id):
            out.append(self.note_item(e.capture, task_id) if e.capture else self.version_item(e.version))
        return out

    def made_by(self, capture_id: str, task_id: str) -> tuple[list[StatusEntry], list[AgendaItem]]:
        """What a capture did on a task: the status log's lines it made there and the agenda items it put the task on, each
        in docs.db's order (release 5.161, decision 738: looked up, where each capture went through both lists before)."""
        if self._said is None or self._added is None:
            said: dict[tuple[str, str], list[StatusEntry]] = {}
            for e in self.m.status:
                said.setdefault((e.via, e.task), []).append(e)
            added: dict[tuple[str, str | None], list[AgendaItem]] = {}
            for a in self.m.agenda:
                added.setdefault((a.added_by, a.subject), []).append(a)
            self._said, self._added = said, added
        return self._said.get((capture_id, task_id), []), self._added.get((capture_id, task_id), [])

    def note_item(self, c: Capture, task_id: str) -> RawItem:
        content = self.words_of(c)
        sender = re.search(r"^From:\s*(.+)$", content, re.M) if c.source == "outlook_email" else None
        is_update = c.has("update") and c.task == task_id
        kind = (f"Email from {sender.group(1).strip()}" if sender else "Email") if c.source == "outlook_email" \
            else "File" if c.source == "file_path" else "Update" if is_update else "Decision" if c.item == "decision" else "Note"
        # What the capture did here, in the story's words: "Due date moved to Fri 23 Oct.", "Closed."
        said = []
        changes, added = self.made_by(c.id, task_id)
        for e in changes:
            said.append(state_words(e.from_value or "", e.to_value or "") + "." if e.field == "State"
                        else "New update." if e.field == "Current status" else self.field_sentence(e))
        for a in added:
            said.append(self.field_sentence(StatusEntry(task_id, a.added, "Agenda", None, self.m.target_name(a.target), c.id, a.target)))
        update = " ".join(s for s in said if s)
        did = ("Started this task" if c.created_task == task_id
               else ("" if c.source == "typed" else "Update: ") + update if is_update
               else f"Filed {short(to_date(c.filed), self.today)}" if c.filed_to == task_id and c.filed else "")
        # A link by the name it's listed by, its second line as its words (release 5.270, decision 1322).
        docs = tuple((d, *document_lines(self.m.documents[d])) for d in c.document_ids if d in self.m.documents)
        notes = self.m.captures.get(c.from_notes) if c.from_notes else None
        held = self.m.capture_tasks(notes) if notes else []
        return RawItem(c.saved, " · ".join(x for x in (kind, did) if x), c.title, c.id, None, self.capture_body(c), c.summary,
                       c.summary_type, "The email" if c.source == "outlook_email" else "The full text", docs, c.formatted,
                       notes.id if notes else None, (self.m.task(held[0]).title if held else notes.id) if notes else "")

    def version_item(self, v: Version) -> RawItem:
        d = self.m.documents[v.document]
        # Release 5.206 (decision 917): a version a capture's Replace it made says so; its new saved file came with that
        # capture, saved at the version's time.
        replaced = any(f.from_capture in self.m.captures and self.m.captures[f.from_capture].saved == v.at for f in self.m.saved_of(d.id))
        how = "replaced at Save" if replaced else "found by the document check"
        return RawItem(v.at, f"Document version · {how}", f"{d.name} changed", None, d.id, v.difference,
                       v.summary, v.summary_type, "What changed")
