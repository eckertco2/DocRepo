"""A made-up data root of meetings, for decision 1188's timing (release 5.254; the design workspace's
``docs/mods/agent-map-plan.md``): one project, a weekly meeting that met 156 times (three years), each time with notes
and two follow-ups, six of them with a made-up transcript of 300,000 characters, and 20 one-off meetings, each with
notes. The scale root has one meeting and no meeting notes, so it can't size meetings.

It's built with docs.db's own record calls (``tasks.create_task``, ``captures.add_capture``, ``notes_page.put``), with no
save, so no page is written while it's built and the build takes seconds; the same calls are in DocRepo before release
5.254, so a script can time that release's code on the same root. Every name and line here is made up.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from docrepo import captures, notes_page, tasks, transcripts
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.safe_fs import SafeFS

SETTINGS = Settings(me="P001")
WEEKS = 156
FOLLOW_UPS = 2
TRANSCRIPTS = 6
ONE_OFFS = 20
TRANSCRIPT_CHARS = 300_000
#: The first time the weekly meeting met, a Tuesday; the day the root is read on, the Thursday after its last.
FIRST = date(2023, 10, 3)
TODAY = datetime(2026, 9, 24, 8, 0)
NAMES = ("Dana", "Sam", "Priya", "Tom")


@dataclass
class Root:
    project: str
    series: str
    times: list[str] = field(default_factory=list)
    one_offs: list[str] = field(default_factory=list)
    transcripts: list[str] = field(default_factory=list)


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def _said(chars: int) -> str:
    """A made-up transcript of about ``chars`` characters, a turn a line."""
    turn = "Speaker {n}: The pump's seal is fine; we check the bearings next week and the vibration readings after that.\n"
    out, n = [], 0
    while sum(len(x) for x in out) < chars:
        n += 1
        out.append(turn.format(n=n % 4 + 1))
    return "".join(out)[:chars]


def _meeting(conn, root, fs, settings: Settings, title: str, parent: str, project: str, day: date, n: int,
             contents: dict[str, str]) -> tuple[str, str]:
    """One meeting with notes and its follow-ups under the project, as Meeting notes records them. Returns (meeting, notes
    capture)."""
    when = datetime.combine(day, time(9, 0))
    meeting = tasks.create_task(conn, settings, title=title, at=when, created_by="test", parents=[parent], meeting=True,
                                start=day.isoformat(), state="In progress")
    notes = captures.add_capture(conn, saved=_stamp(when), source="typed", types=["note"], title=f"Notes of {title}",
                                 task=meeting, item="notes", meeting=meeting)
    text = [f"Attendees: {', '.join(NAMES[: 2 + n % 3])}", f"Pump {n}: the seal was replaced and runs cool.",
            "Vibration on the motor end is within limits."]
    lines = [notes_page.heading_line(notes_page.day_title(day), 1), notes_page.caption_line(f"Notes of {title}", notes), *text]
    for k in range(FOLLOW_UPS):
        words = f"Check pump {n} bearing {k + 1}"
        item = captures.add_capture(conn, saved=_stamp(when), source="typed", types=["new_task"], title=words, task=project,
                                    from_notes=notes, item="task")
        made = tasks.create_task(conn, settings, title=words, at=when, created_by=item, parents=[project],
                                 due=(day + timedelta(days=14)).isoformat())
        conn.execute("UPDATE captures SET created_task = ? WHERE id = ?", (made, item))
        lines.append(notes_page.task_line(words, made))
        contents[item] = f"- {words}"
    notes_page.put(conn, meeting, "\n".join(lines), when)
    contents[notes] = "\n".join([*text, *(f"- Check pump {n} bearing {k + 1}" for k in range(FOLLOW_UPS))])
    return meeting, notes


def build(conn, root, fs: SafeFS, settings: Settings = SETTINGS) -> Root:
    """The meetings root's records and files, on a data root that holds the sample data."""
    at = datetime.combine(FIRST - timedelta(days=30), time(8, 0))
    project = tasks.create_task(conn, settings, title="Pump station upgrade", at=at, created_by="test")
    conn.execute("UPDATE tasks SET project = 1 WHERE id = ?", (project,))  # a project, as day one marks one
    series = tasks.create_task(conn, settings, title="Weekly pump sync", at=at, created_by="test", parents=[project],
                               meeting=True, recurrence="Weekly", start=FIRST.isoformat(), state="In progress",
                               leads=["P002"], assignees=["P003", "P004"])
    out = Root(project, series)
    contents: dict[str, str] = {}
    said = _said(TRANSCRIPT_CHARS)
    with_said = {WEEKS - 1 - 26 * k for k in range(TRANSCRIPTS)}  # every half year back from the last
    for i in range(WEEKS):
        day = FIRST + timedelta(weeks=i)
        meeting, notes = _meeting(conn, root, fs, settings, f"{day.isoformat()} Weekly pump sync", series, project, day, i, contents)
        out.times.append(meeting)
        if i in with_said:
            doc = transcripts.record(conn, meeting, notes, "transcript.md")
            path = transcripts.write(fs, root, meeting, "transcript.md", said)
            fs.write_text(root / "Documents" / doc / "extracted.txt", said)
            conn.execute("UPDATE documents SET text_status = 'ok', text_chars = ?, size = ? WHERE id = ?",
                         (len(said), path.stat().st_size, doc))
            out.transcripts.append(doc)
    for j in range(ONE_OFFS):
        day = FIRST + timedelta(days=11 + 53 * j)
        meeting, _notes = _meeting(conn, root, fs, settings, f"Vendor call {j + 1}", project, project, day, 1000 + j, contents)
        out.one_offs.append(meeting)
    conn.commit()
    model = Model(conn)
    for cid, text in contents.items():
        captures.write_capture_md(fs, root, model, cid, text)
    return out
