"""A made-up outage for the project as a hub (release 5.222, the design workspace's ``docs/mods/project-plan.md``,
decisions 986 and 987): a project with a project inside it, saved through DocRepo's own calls on the sample data root.
For the tests of the walks, the task page, All notes, the History and the workspace. Every name and line here is made up.

    Spring outage 2027 (a project)
    ├── Permits                      a note, an email, a due day, an update
    │   ├── Hot work permit          an update a week ago
    │   └── Scaffold plan            also under Fan lift
    └── Cooling tower rebuild (a project inside it)   a note, an update
        ├── Fan lift                 a note, an email, a decision, a due day, an update
        │   └── Scaffold plan
        └── Cooling tower weekly     a meeting, its notes
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from docrepo import msg, tasks
from docrepo.config import Settings
from docrepo.save import CaptureDraft, EmailItem, email_rows, save_capture
from msg_builder import FakeEmail, build

SETTINGS = Settings(me="P001")
#: The day the outage's work is read on, a Thursday.
TODAY = datetime(2026, 11, 26, 9, 0)
AT = TODAY - timedelta(days=24)
G_PERMITS, G_CRANE = "0F1E2D3C4B5A69788796A5B4C3D2E1F0", "11111111222222223333333344444444"
WEEKLY_NOTES = """Attendees: Priya, Tom.
Fan lift slips a week: the crane's ground study isn't back.
- **decision, lift the fan with the 90 t crane."""


@dataclass
class Outage:
    outage: str
    permits: str
    hot_work: str
    scaffold: str
    tower: str
    fan_lift: str
    weekly: str
    permits_email: str
    crane_email: str


def email(subject: str, guid: str, sent: datetime, body: str) -> EmailItem:
    index = b"\x01" + bytes.fromhex("D9A1B2C3D4") + bytes.fromhex(guid)
    return msg.read(build(FakeEmail(subject=subject, sender="Sam Kowalski", to="Me", body=body, sent=sent.astimezone(),
                                    conversation_index=index, message_id=f"<{guid[:8]}@example.com>")))


def make(conn, root, fs) -> Outage:
    """The outage, its work and the project inside it, each with notes, an email, a decision, dates and updates."""
    def new(title: str, parents: tuple[str, ...] = (), at: datetime = AT, **fields) -> str:
        return tasks.create_task(conn, SETTINGS, title=title, at=at, created_by="test", parents=parents, **fields)

    def save(draft: CaptureDraft, at: datetime):
        r = save_capture(conn, root, fs, SETTINGS, draft, at)
        assert not r.problems, r  # a note typed for a task goes on its page, with no capture of its own (release 5.69)
        return r

    def update(task: str, line: str, at: datetime) -> None:
        save(CaptureDraft(content=line, task=task, types={"update"}, update={"current_status": line}), at)

    outage = new("Spring outage 2027", project=True)
    permits = new("Permits", (outage,), due="2026-12-04")
    hot_work = new("Hot work permit", (permits,))
    tower = new("Cooling tower rebuild", (outage,), project=True)
    fan_lift = new("Fan lift", (tower,), due="2026-12-10")
    scaffold = new("Scaffold plan", (permits,))
    tasks.add_parent(conn, scaffold, fan_lift, at=AT, via="test")
    save(CaptureDraft(content="Outage window agreed: 8 to 26 March.", task=outage), AT + timedelta(hours=1))
    save(CaptureDraft(content="Permit office wants the scaffold drawings first.", task=permits), AT + timedelta(days=1))
    save(CaptureDraft(content="Fill media lead time is 10 weeks.", task=tower), AT + timedelta(days=2))
    save(CaptureDraft(content="Ground bearing study booked.", task=fan_lift), AT + timedelta(days=3))
    weekly = save(CaptureDraft(content=WEEKLY_NOTES, task=tower, meeting=True, meeting_name="Cooling tower weekly"),
                  AT + timedelta(days=4)).meeting
    sent = AT + timedelta(days=5)
    permits_email = save(CaptureDraft(content="", task=permits, files=email_rows(email(
        "Permit office hours", G_PERMITS, sent, "The permit office is open 7 to 3.\r\n"))[:1]), sent + timedelta(minutes=5)).capture_id
    crane_email = save(CaptureDraft(content="", task=fan_lift, files=email_rows(email(
        "Crane booking", G_CRANE, sent, "The crane is booked for the 9th.\r\n"))[:1]), sent + timedelta(minutes=6)).capture_id
    update(hot_work, "Hot work permit form sent to the office", TODAY - timedelta(days=7))
    update(tower, "Fill media ordered from vendor B", TODAY - timedelta(days=3))
    update(fan_lift, "Crane booked for 9 December", TODAY - timedelta(days=2))
    update(permits, "Scaffold drawings sent to the permit office", TODAY - timedelta(days=1))
    return Outage(outage, permits, hot_work, scaffold, tower, fan_lift, weekly or "", permits_email or "", crane_email or "")
