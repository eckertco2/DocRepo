"""Made-up work for showing DocRepo (release 5.317, the design workspace's ``docs/mods/demo-sandbox-plan.md``, decisions 1539
to 1547): ``load-demo`` fills a new, empty data root with a **set**, a folder in ``sample/demo``.

- **The set holds the story, this module none of it** (1547). ``set.json`` has the people, the tag list, glossaries, tasks,
  Today and Now; ``events.json`` what happened, in order: notes, updates, files, emails, agenda items and meetings;
  ``files`` and ``meetings`` what they name. Each set's own README says what's where.
- **Dates follow the day it's loaded** (1541). A date is a number of days from it. A past one that lands on a weekend moves
  to the Friday before, a coming one to the Monday after (``Days``), so nothing is saved or due on a weekend and what's
  overdue stays overdue. ``{+7}`` in a text is that day, written out.
- **Everything is made by the functions the windows call** (``save.save_capture``, ``tasks``, ``agenda``, the meeting steps),
  at the time each thing happened, so the root is what use would have made and ``check`` finds nothing.
- **Files** (1542): a saved one is copied from the set into its task's ``Files`` folder by the save; a linked one is linked
  where it ships. **Emails** (1544) have their words, people and conversation, and no ``.msg``.
- **A processed meeting** (1545) goes through Prepare, the speaker map's confirmation, Keep and Settle, reading the agents'
  files from where they ship in place of Copilot's folder; only its record's date is put right for the day. A meeting's ID
  is fixed by the set, since the agents' files name it.

Nothing here touches Qt, Outlook or Copilot's folder, and it writes only through SafeFS into the data root it's given.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from docrepo import (agenda, conversations, current, glossaries, markup, meeting_clean, meeting_file, meeting_prepare, meeting_record,
                     meeting_steps, meetings, people, priorities, tagged, tasks, vocabulary, waits)
from docrepo.config import Settings
from docrepo.db import connect_read_only, db_path, note_used_id
from docrepo.edits import BROWSE
from docrepo.links import link_name
from docrepo.model import TODAY, Model, Tie, is_person
from docrepo.safe_fs import SafeFS
from docrepo.sample import SampleError, is_empty
from docrepo.save import Attachment, CaptureDraft, EmailItem, FileRow, Recipient, email_rows, quick_task_draft, save_capture

log = logging.getLogger(__name__)

SETS_DIR = Path(__file__).resolve().parent / "sample" / "demo"
#: Settings' switches for what reads or changes Outlook, each off in a demo's data root (decision 1546), so it never shows or
#: touches the real mailbox or calendar by itself.
OUTLOOK_SWITCHES = ("email_intake", "outlook_categories", "progress_sends", "progress_category", "reply_category", "today_meetings")
#: The settings a set may give.
SET_SETTINGS = ("tagged_patterns", "tagged_never")

_DAY_IN_TEXT = re.compile(r"\{([+-]\d+)\}")
_RECORD_DATE = re.compile(r"^meeting_date: .*$", re.M)
_LIST_LINE = re.compile(r"^\s*- ", re.M)
_ID_NUMBER = re.compile(r"T(\d{6})")


# ---- the sets ----
def set_names() -> list[str]:
    """The sets that ship: each folder in ``sample/demo`` with a ``set.json``."""
    return sorted(p.parent.name for p in SETS_DIR.glob("*/set.json"))


@dataclass
class DemoSet:
    """A set, read: its folder, ``set.json`` and ``events.json``."""

    folder: Path
    data: dict[str, Any]
    events: list[dict[str, Any]]

    @property
    def downloads(self) -> Path:
        return self.folder / "files" / "downloads"

    def meetings(self) -> list[dict[str, Any]]:
        """Its meetings that have a transcript, each as its event has it ("folder", "id", "name", "process")."""
        return [e["meeting"] for e in self.events if e.get("meeting", {}).get("folder")]

    def answers(self, meeting: Mapping[str, Any]) -> Path:
        return self.folder / "meetings" / meeting["folder"] / "answers"

    def settle(self, meeting: Mapping[str, Any]) -> dict[str, Any]:
        return json.loads((self.folder / "meetings" / meeting["folder"] / "settle.json").read_text(encoding="utf-8"))


def read_set(name: str) -> DemoSet:
    if name not in set_names():
        raise SampleError(f"There's no demo set {name!r}. The sets are: {', '.join(set_names())}.")
    folder = SETS_DIR / name
    data, events = (json.loads((folder / f).read_text(encoding="utf-8")) for f in ("set.json", "events.json"))
    return DemoSet(folder, data, events)


# ---- the days ----
class Days:
    """The set's dates as real ones, from the day it's loaded."""

    def __init__(self, today: date) -> None:
        self.today = today

    def day(self, offset: int) -> date:
        """The day ``offset`` days from the load's: off a weekend, back to Friday when it's past, on to Monday when it isn't."""
        day = self.today + timedelta(days=offset)
        if day.weekday() < 5:
            return day
        return day - timedelta(days=day.weekday() - 4) if offset < 0 else day + timedelta(days=7 - day.weekday())

    def iso(self, value: int | str | None) -> str | None:
        """A date in ``set.json``: days from the load's, "month-end" (the last workday of this month, or of the next once
        it's past), or none."""
        if value is None:
            return None
        if value == "month-end":
            end = self._month_end(self.today)
            return (end if end >= self.today else self._month_end(self.today.replace(day=28) + timedelta(days=7))).isoformat()
        return self.day(int(value)).isoformat()

    @staticmethod
    def _month_end(day: date) -> date:
        end = (day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return end - timedelta(days=max(0, end.weekday() - 4))

    def text(self, words: str) -> str:
        """A text with each ``{+7}`` written out: "Monday 4 January"."""
        def said(m: re.Match[str]) -> str:
            day = self.day(int(m.group(1)))
            return f"{day:%A} {day.day} {day:%B}"

        return _DAY_IN_TEXT.sub(said, words)


def _offset(at: str) -> tuple[int, time]:
    day, clock = at.split(" ")
    return int(day), time.fromisoformat(clock)


# ---- loading ----
@dataclass
class Loaded:
    """What a load made, for the command to say. ``tasks`` is each of the set's keys and its task's ID."""

    tasks: dict[str, str] = field(default_factory=dict)
    meetings: dict[str, str] = field(default_factory=dict)  # a folder in ``meetings``, and its meeting's ID
    problems: list[str] = field(default_factory=list)
    saves: int = 0


def is_blank(data_root: Path) -> bool:
    """Whether docs.db holds nothing, or isn't there yet; read-only, so a data root that's refused isn't touched."""
    if not db_path(data_root).exists():
        return True
    conn = connect_read_only(data_root)
    try:
        return is_empty(conn)
    finally:
        conn.close()


def quiet_settings(settings: Settings, demo: DemoSet, copilot_folder: str | None = None) -> None:
    """The demo root's own settings (decision 1546): who the owner is, the set's tag patterns, and everything Settings can
    turn off that reads or changes Outlook, off. The caller saves them."""
    settings.me = demo.data["me"]
    for name in SET_SETTINGS:
        if name in demo.data.get("settings", {}):
            setattr(settings, name, demo.data["settings"][name])
    for name in OUTLOOK_SWITCHES:
        setattr(settings, name, False)
    if copilot_folder:
        settings.copilot_folder = copilot_folder


def load(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, demo: DemoSet, when: datetime) -> Loaded:
    """Fill an empty docs.db and data root with the set, as of ``when``. ``settings`` are the demo root's own
    (``quiet_settings``). The caller rebuilds the calendar, the pages and the search index after."""
    if not is_empty(conn):
        raise SampleError("docs.db already holds data. Load the demo only into a new, empty data root.")
    return _Loader(conn, data_root, fs, settings, demo, when).run()


class _Loader:
    def __init__(self, conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, demo: DemoSet, when: datetime) -> None:
        self.conn, self.root, self.fs, self.settings, self.demo, self.when = conn, data_root, fs, settings, demo, when
        self.days = Days(when.date())
        self.out = Loaded()
        self.last: datetime | None = None  # when the last thing happened
        self.items: dict[str, int] = {}  # an agenda item's key, and its number
        self.threads: dict[str, list[EmailItem]] = {}
        self.people = {p["id"]: p for p in demo.data["people"]}

    def run(self) -> Loaded:
        data = self.demo.data
        self._people_and_tags()
        steps: list[tuple[tuple[int, time], Callable[[dict[str, Any], datetime], None], dict[str, Any]]] = []
        steps += [(_offset(t["created"]), self._task, t) for t in data["tasks"]]
        steps += [(_offset(e["at"]), self._event, e) for e in self.demo.events]
        steps += [(_offset(g["created"]), self._glossary, g) for g in data.get("glossaries", [])]
        steps.sort(key=lambda s: s[0])  # stable: a task comes before what happens to it at the same time
        for (offset, clock), make, what in steps:
            # A weekend's steps move to its Friday, after what's there already, so times only go forward.
            at = max(datetime.combine(self.days.day(offset), clock), self.last + timedelta(minutes=3) if self.last else datetime.min)
            self.last = at
            make(what, at)
        self._today_and_now(self.last + timedelta(minutes=3))
        log.info("demo set %s loaded: %d tasks named, %d saves, %d problems", self.demo.folder.name, len(self.out.tasks),
                 self.out.saves, len(self.out.problems))
        return self.out

    # ---- what set.json has ----
    def _people_and_tags(self) -> None:
        for p in self.demo.data["people"]:
            people.add_person(self.conn, p["name"], aliases=p.get("aliases", []), hours=p.get("hours"), person_id=p["id"],
                              email=p.get("email"), group=p.get("group"), role=p.get("role"))
        tagged.use_settings(self.conn, self.settings, match=False)
        first = min(_offset(t["created"])[0] for t in self.demo.data["tasks"])
        for tag in self.demo.data.get("tags", []):
            tagged.add_label(self.conn, tag["label"], datetime.combine(self.days.day(first), time(8)), tag.get("description", ""))

    def _glossary(self, g: dict[str, Any], at: datetime) -> None:
        glossaries.create(self.conn, g["name"], g["columns"], g.get("tag_column"), g["rows"], g["source"], at)

    def _task(self, t: dict[str, Any], at: datetime) -> None:
        task_id = tasks.create_task(
            self.conn, self.settings, title=t["title"], at=at, created_by=BROWSE, parents=[self.out.tasks[t["parent"]]] if t.get("parent") else [],
            description=self.days.text(t.get("description", "")), state=t.get("state", "Not started"), start=self.days.iso(t.get("start")),
            due=self.days.iso(t.get("due")), recurrence=t.get("recurrence"), urgent=t.get("urgent", False), meeting=t.get("meeting", False),
            leads=t.get("leads", []), assignees=t.get("assignees", []), plant_event=t.get("plant_event", False), duration=t.get("duration"),
            calendar_days=t.get("calendar_days", False), collection=t.get("collection", False), project=t.get("project", False))
        self.out.tasks[t["key"]] = task_id
        if t.get("key_dates"):
            tasks.add_key_dates(self.conn, task_id, [
                tasks.KeyDateRow(self.days.iso(k.get("start")), self.days.iso(k["end"]), k["description"], deadline=k.get("deadline", False))
                for k in t["key_dates"]], at=at, via=BROWSE)
        if t.get("after"):
            tie = Tie(self.out.tasks[t["after"]["of"]], "end", t["after"]["days"])
            tasks.update_task(self.conn, self.settings, task_id, at=at, via=BROWSE, ties={"start": tie})
        if t.get("priority"):
            priorities.place(self.conn, task_id, t["priority"], at=at, via=priorities.VIA)

    def _today_and_now(self, at: datetime) -> None:
        on = {self.out.tasks[k]: agenda.add_item(self.conn, subject=self.out.tasks[k], target=TODAY, note="", added=waits.stamp_of(at),
                                                 added_by=BROWSE) for k in self.demo.data.get("today", [])}
        rest = [a.id for a in Model(self.conn).today_items() if a.id not in on.values()]
        agenda.place_items(self.conn, [*on.values(), *rest])
        for key in self.demo.data.get("now", []):
            current.put(self.conn, self.out.tasks[key], None)

    # ---- what events.json has ----
    def _event(self, e: dict[str, Any], at: datetime) -> None:
        if "agenda" in e:
            self._agenda(e["agenda"], at)
        elif "meeting" in e:
            self._meeting(e, at)
        elif "quick" in e:
            draft = quick_task_draft(Model(self.conn), self.settings, e["quick"], at.date())
            draft.new_task.due = self.days.iso(e.get("due"))
            self.out.tasks[e["key"]] = self._save(draft, at).created_task
        else:
            self._capture(e, at)

    def _save(self, draft: CaptureDraft, at: datetime):
        result = save_capture(self.conn, self.root, self.fs, self.settings, draft, at)
        self.out.saves += 1
        self.out.problems += result.problems
        return result

    def _words(self, text: str) -> tuple[str, bool]:
        """A text as it's typed, and whether it's formatted: one with a list has bullets."""
        words = self.days.text(text)
        has_list = _LIST_LINE.search(words) is not None
        return (markup.from_list_lines(words) if has_list else words), has_list

    def _capture(self, e: dict[str, Any], at: datetime) -> None:
        """A note, an update or an email, with its files and links."""
        words, has_list = self._words(e.get("text", ""))
        draft = CaptureDraft(content=words, formatted=has_list, task=self.out.tasks[e["task"]] if e.get("task") else None)
        for f in e.get("files", []):
            path = self.demo.folder / "files" / f["file"]
            draft.files.append(FileRow(path.name, str(path), f.get("description", ""), save_a_copy=f["how"] == "save"))
        for x in e.get("links", []):
            draft.files.append(FileRow(link_name(x["url"]), x["url"], x["description"]))
        if e.get("email"):
            draft.files += self._email(e["email"], at - timedelta(minutes=12))
        if e.get("update"):
            up = e["update"]
            draft.types = {"update"}
            draft.update = {"current_status": self.days.text(up["status"])}
            if up.get("state"):
                draft.update["state"] = up["state"]
        if e.get("waiting"):
            draft.waiting_on = list(e["waiting"])
            day = date.fromisoformat(self.days.iso(e["follow_up"]))
            draft.update["reminder"] = waits.reminder_for(Model(self.conn), draft.task, day)
        self._save(draft, at)

    def _who(self, person: str) -> str:
        p = self.people.get(person)
        return f"{p['name']} <{p['email']}>" if p else person

    def _email(self, x: dict[str, Any], sent: datetime) -> list[FileRow]:
        """An email's rows, as adding one from Outlook gives them. ``answers`` is the email of its thread it answers, from
        1; its conversation index goes a level deeper than that one's."""
        thread = self.threads.setdefault(x["thread"], [])
        guid = uuid.uuid5(uuid.NAMESPACE_URL, f"docrepo-demo/{self.demo.folder.name}/{x['thread']}").bytes
        parent = thread[x["answers"] - 1] if x.get("answers") else None
        index = _answer_index(parent.conversation_index, sent, len(thread)) if parent else conversations.new_index(sent, guid)
        email = EmailItem(
            subject=x["subject"], sender=self._who(x["from"]), sent=f"{sent:%Y-%m-%d %H:%M}", to="; ".join(self._who(p) for p in x["to"]),
            body=self.days.text(x["body"]), conversation_index=index, conversation_topic=re.sub(r"^RE: ", "", x["subject"]),
            message_id=f"<{x['thread']}-{len(thread) + 1}@example.com>", in_reply_to=parent.message_id if parent else "",
            refs=f"{parent.refs} {parent.message_id}".strip() if parent else "",
            recipients=[Recipient(self.people[p]["name"], kind, self.people[p]["email"], "smtp") for kind in ("to", "cc") for p in x.get(kind, [])],
            from_me=x["from"] == self.settings.me)
        described = {}
        for a in x.get("attachments", []):
            path = self.demo.folder / "files" / a["file"]
            data = path.read_bytes()
            email.attachments.append(Attachment(path.name, size=len(data), data=data))
            described[path.name] = a["description"]
        thread.append(email)
        rows = email_rows(email)
        for row in rows:
            row.description = described.get(row.name, row.description) if row.part else row.description
        return rows

    def _agenda(self, a: dict[str, Any], at: datetime) -> None:
        target = a["target"] if is_person(a["target"]) else self.out.tasks[a["target"]]
        item = agenda.add_item(self.conn, subject=self.out.tasks[a["subject"]] if a.get("subject") else None, target=target,
                               note=self.days.text(a.get("note", "")), added=waits.stamp_of(at), added_by=BROWSE)
        if a.get("key"):
            self.items[a["key"]] = item

    # ---- meetings ----
    def _meeting(self, e: dict[str, Any], at: datetime) -> None:
        """A meeting's notes, with its transcript when it has one; ``id`` keeps the ID its agents' files are named with."""
        x = e["meeting"]
        folder = self.demo.folder / "meetings" / x["folder"] if x.get("folder") else None
        notes = (folder / "notes.md").read_text(encoding="utf-8") if folder else x["notes"]
        words, has_list = self._words(notes.strip())
        draft = CaptureDraft(content=words, formatted=has_list, task=self.out.tasks[e["task"]], meeting=True,
                             transcript=(folder / "transcript.vtt").read_text(encoding="utf-8") if folder else "")
        if x.get("name"):
            draft.meeting_name = meetings.name_with_day(at.date(), x["name"])
        ticked = {self.items[k] for k in x.get("discussed", [])}
        draft.agenda_ticks = {a.id: a.id in ticked for a in Model(self.conn).open_items_for(draft.task)}
        if x.get("id"):
            note_used_id(self.conn, f"T{int(_ID_NUMBER.fullmatch(x['id']).group(1)) - 1:06}")
        made = self._save(draft, at).meeting
        if x.get("id") and made != x["id"]:
            raise SampleError(f"The meeting {x['name']} is {made}, not {x['id']} as its agents' files name it.")
        self.out.tasks[x["key"]] = made
        if folder:
            self.out.meetings[x["folder"]] = made
        if x.get("process"):
            self.last = at + timedelta(minutes=45)
            self._process(x, made, self.last)

    def _process(self, x: dict[str, Any], meeting_id: str, at: datetime) -> None:
        """Take a meeting through its steps, as Process with Copilot and the meeting workspace do, on the agents' files that
        ship with the set."""
        settings = replace(self.settings, copilot_folder=str(self.demo.answers(x)))
        meeting_prepare.prepare(self.root, settings, self.fs, meeting_id, when=at)
        confirm_as_proposed(self.conn, self.root, self.fs, settings, meeting_id, at)
        text = _RECORD_DATE.sub(f"meeting_date: {at:%Y-%m-%d}", meeting_record.read_record(settings.copilot_folder, meeting_id) or "", count=1)
        report = meeting_record.check_record(text, meeting_record.context(self.conn, self.root, settings, meeting_id))
        kept = meeting_record.keep(self.conn, self.root, self.fs, settings, meeting_id, text, report, at)
        self.out.problems += kept.problems
        made, problems = settle(self.conn, self.root, self.fs, settings, meeting_id, self.demo.settle(x), self.out.tasks, self.days, at)
        self.out.tasks.update(made)
        self.out.problems += problems


def _answer_index(parent: str, sent: datetime, number: int) -> str:
    """The conversation index of an email answering the one with ``parent``'s (MS-OXOMSG 2.2.1.3): the parent's, then a level
    of 5 bytes: the time since the conversation began, in units of 2^18 FILETIME ticks (a code bit of 0, for under 1.7
    years), and a byte that keeps two answers sent at once apart."""
    began = conversations.level_times(parent)[0]
    ticks = int((sent.astimezone() - began).total_seconds() * 10_000_000)
    return parent + ((max(0, ticks) >> 18) & 0x7FFFFFFF).to_bytes(4, "big").hex().upper() + f"{number & 0xFF:02X}"


# ---- a meeting's steps, on files that ship (the tests take the live meeting through them too) ----
def confirm_as_proposed(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str, at: datetime) -> None:
    """The Confirm window's yes to meeting-normalize's file as it's proposed, with the spellings it offers."""
    model = Model(conn)
    run = meeting_steps.read_run(conn, data_root, settings, model, meeting_id)
    if run is None:
        raise SampleError(f"There's no speaker map for {meeting_id} in {settings.copilot_folder}.")
    picks = meeting_clean.starting(run.report)
    spelled = meeting_steps.spellings(run, model, tagged.read_labels(conn), picks.corrections, vocabulary.read(data_root))
    done = meeting_steps.confirm(conn, data_root, fs, settings, run, picks, spelled, at)
    if done.problems:
        raise SampleError(" ".join(done.problems))


def settle(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, meeting_id: str, how: Mapping[str, Any],
           ids: Mapping[str, str], days: Days, at: datetime) -> tuple[dict[str, str], list[str]]:
    """Settle a meeting's proposals with a set's choices (its ``settle.json``): every row accepted but those ``rejected``, the
    follow-ups in ``merges`` made one task, and ``choices``' edits. Returns each named task made and its ID, and problems."""
    run = meeting_steps.read_proposals(conn, data_root, settings, Model(conn), meeting_id)
    if run is None:
        raise SampleError(f"There are no proposals for {meeting_id} in {settings.copilot_folder}.")

    def edited(choice: meeting_file.Choice, x: Mapping[str, Any]) -> meeting_file.Choice:
        if "text" in x:
            choice.text = x["text"]
        if "task" in x:
            choice.task = ids[x["task"]]
        if "due" in x:
            choice.due = days.iso(x["due"])
        return choice

    rejected = set(how.get("rejected", []))
    choices = {p.id: edited(meeting_file.Choice(p.id, p.id not in rejected), how.get("choices", {}).get(p.id, {})) for p in run.report.offered()}
    merges, first = [], {}
    for n, x in enumerate(how.get("merges", []), 1):
        choice = edited(meeting_file.Choice(f"M{n}", True), x)
        merges.append(meeting_file.Merge(f"M{n}", list(x["rows"]), {r: choices[r] for r in x["rows"]}, choice))
        first[x["rows"][0]] = x["key"]
    joined = {r for m in merges for r in m.rows}
    # The tasks are made in the file's order, a merge's where its first row is.
    keys = [first.get(p.id) or how.get("choices", {}).get(p.id, {}).get("key", "") for p in run.report.offered()
            if p.kind == "follow-up" and choices[p.id].accepted and (p.id in first or p.id not in joined)]
    out = meeting_file.settle(conn, data_root, fs, settings, meeting_id, run.report, run.text, choices, at, merges, run.known_turns())
    made = [t for t, _ in out.undo.follow_ups]
    if len(made) != len(keys):
        raise SampleError(f"Settling {meeting_id} made {len(made)} tasks where its set names {len(keys)}.")
    return {k: t for k, t in zip(keys, made) if k}, list(out.problems)
