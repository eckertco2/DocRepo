"""Made-up unfiled emails for the sorter's tests (release 5.263: ``test_unfiled_page.py`` and ``test_sort_file.py``).

On the sample data root (``sample_root``): an email about a crane booking filed to the rigging plan (T000012), then
three emails saved with no task, as Add selected Outlook email saves one: a seal delivery note, a reply in the crane
conversation with the email it answers quoted below it, and a site newsletter. Every name, subject and address here is
made up."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from docrepo import msg
from docrepo.config import Settings
from docrepo.save import CaptureDraft, EmailItem, email_rows, save_capture
from msg_builder import FakeEmail, build

SETTINGS = Settings(me="P001")  # the sample's owner, named "Me"
RIGGING, REACTOR, INSTALLATION, SEAL_ORDER, FAN_GEARBOX = "T000012", "T000001", "T000008", "T000007", "T000005"
G1, G2, G3 = "0F1E2D3C4B5A69788796A5B4C3D2E1F0", "11111111222222223333333344444444", "AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD"

CRANE_BODY = ("Thanks, the crane is booked\nfor Tuesday.\nCan someone check the sling ratings by Friday?\n\n"
              "-----Original Message-----\nFrom: Me\nSent: Monday\nWe agreed to use the old slings.")
SEALS_BODY = ("Let's keep running on the old seals until Thursday.\nThe replacement seals ship Thursday.\n"
              "Can you confirm the pump trial date?")
NEWS_BODY = "This week at the site: the canteen menu and the car park works."


def index(guid: str, replies: int = 0) -> bytes:
    return b"\x01" + bytes.fromhex("D9A1B2C3D4") + bytes.fromhex(guid) + b"".join(bytes([0x80, 0, 0, 0, n]) for n in range(1, replies + 1))


def email(subject: str, sender: str, body: str, guid: str | None = None, replies: int = 0, mid: str | None = None,
          sent: datetime = datetime(2026, 10, 7, 9, 30), to: str = "Me") -> EmailItem:
    """A made-up email as DocRepo reads it from its .msg."""
    return msg.read(build(FakeEmail(subject=subject, sender=sender, to=to, body=body.replace("\n", "\r\n"), sent=sent.astimezone(),
                                    conversation_index=index(guid, replies) if guid else None, message_id=mid)))


def capture(sample_root, *emails: EmailItem, task: str | None = None) -> str:
    """Save the emails as one capture, as a drag from Outlook does, on ``task`` or unfiled."""
    conn, root, fs = sample_root
    files = [row for e in emails for row in email_rows(e)]
    when = max(datetime.strptime(e.sent, "%Y-%m-%d %H:%M") for e in emails) + timedelta(minutes=5)
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=task, files=files), when)
    assert r.capture_id, r
    return r.capture_id


@dataclass(frozen=True)
class Unfiled:
    """The captures made: the filed one, and the three unfiled ones."""

    filed: str
    crane: str
    seals: str
    news: str


def make(sample_root) -> Unfiled:
    """The filed crane email, then the three unfiled ones, saved out of the order they were sent."""
    filed = capture(sample_root, email("Crane booking", "Sam Example", "Can we book the crane for Tuesday?", G1,
                                       mid="<c1@example.com>", sent=datetime(2026, 10, 5, 8, 0)), task=RIGGING)
    crane = capture(sample_root, email("RE: Crane booking", "Sam Example", CRANE_BODY, G1, replies=1, mid="<c2@example.com>",
                                       sent=datetime(2026, 10, 7, 9, 30)))
    seals = capture(sample_root, email("Seal delivery", "Priya Shah", SEALS_BODY, G2, mid="<s1@example.com>",
                                       sent=datetime(2026, 10, 6, 14, 10)))
    news = capture(sample_root, email("This week at the site", "Site News", NEWS_BODY, G3, mid="<n1@example.com>",
                                      sent=datetime(2026, 10, 7, 7, 0)))
    return Unfiled(filed, crane, seals, news)
