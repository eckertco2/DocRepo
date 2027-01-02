"""Made-up meetings as .msg files (release 5.345), laid out as MS-OXMSG says: a request or an appointment, its times and
place named properties found through the file's own name table. Every meeting, name and address here is made up; each file
holds an organizer and words that nothing of DocRepo's may read."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pythoncom

from docrepo import msg, msg_meeting
from msg_builder import _NEW, _filetime, _properties, _write

REQUEST, APPOINTMENT = "IPM.Schedule.Meeting.Request", "IPM.Appointment"
OTHER_SET = bytes.fromhex("0820060000000000C000000000000046")  # PSETID_Common, which files hold too
#: What must never be read, or kept.
ORGANIZER, WORDS = "Priya Example", "Bring the crane permit."


@dataclass
class FakeMeeting:
    subject: str = "Lift plan review"
    message_class: str = REQUEST
    start: datetime | None = datetime(2026, 10, 15, 15, 0, tzinfo=timezone.utc)
    end: datetime | None = datetime(2026, 10, 15, 16, 0, tzinfo=timezone.utc)
    place: str | None = "Control room"
    all_day: bool = False
    state: int | None = None
    named: bool = True  # the times as named properties
    fallback: tuple[datetime, datetime] | None = None  # PR_START_DATE and PR_END_DATE
    #: The name table's order, so the same property has another ID in each file, and how many of another set come first.
    order: tuple[str, ...] = ("start", "end", "place", "all_day", "state")
    before: int = 0
    zone: bytes | None = None  # the time zone it was made in, as ``zone_of`` writes one
    guids: list[bytes] = field(default_factory=lambda: [msg_meeting.APPOINTMENT_SET])


NUMBERS = {"start": msg_meeting.START, "end": msg_meeting.END, "place": msg_meeting.PLACE, "all_day": msg_meeting.ALL_DAY,
           "state": msg_meeting.STATE, "zone": msg_meeting.ZONE}


def zone_of(*rules: tuple[int, int, int, int]) -> bytes:
    """A time zone's definition as MS-OXOCAL lays it out: a rule for each (flags, bias, winter's, summer's)."""
    name = "Made Up Time".encode("utf-16-le")
    return (struct.pack("<BBHHH", 2, 1, 6 + len(name), 2, len(name) // 2) + name + struct.pack("<H", len(rules))
            + b"".join(struct.pack("<BBHHH14xiii32x", 2, 1, 0x3E, flags, 2026, *biases) for flags, *biases in rules))


def build_meeting(m: FakeMeeting) -> bytes:
    lock = pythoncom.CreateILockBytesOnHGlobal(None, True)
    root = pythoncom.StgCreateDocfileOnILockBytes(lock, _NEW, 0)
    for pid, text in ((msg.SUBJECT, m.subject), (msg.MESSAGE_CLASS, m.message_class), (msg.SENDER_NAME, ORGANIZER),
                      (msg.DISPLAY_TO, "Dana Example; Mike Example"), (msg.BODY, WORDS)):
        if text:
            _write(root, pid, msg.PT_UNICODE, (text + "\0").encode("utf-16-le"))
    guids = [OTHER_SET, *m.guids] if m.before else list(m.guids)
    which = guids.index(msg_meeting.APPOINTMENT_SET) + 3 if msg_meeting.APPOINTMENT_SET in guids else 3
    order = (*m.order, "zone") if m.zone is not None else m.order
    entries = [(0x8500 + n, 3) for n in range(m.before)] + [(NUMBERS[key], which) for key in order]
    ids = {key: 0x8000 + m.before + n for n, key in enumerate(order)}
    names = root.CreateStorage(msg_meeting.NAME_TABLE, _NEW, 0, 0)
    names.CreateStream(msg_meeting.GUIDS, _NEW, 0, 0).Write(b"".join(guids))
    names.CreateStream(msg_meeting.NAMES, _NEW, 0, 0).Write(
        b"".join(struct.pack("<IHH", number, guid << 1, n) for n, (number, guid) in enumerate(entries)))
    names.Commit(0)
    del names
    fixed = []
    for key, moment in (("start", m.start), ("end", m.end)):
        if m.named and moment is not None:
            fixed.append((ids[key], msg.PT_SYSTIME, struct.pack("<q", _filetime(moment))))
    if m.fallback is not None:
        for pid, moment in zip((msg_meeting.START_DATE, msg_meeting.END_DATE), m.fallback, strict=True):
            fixed.append((pid, msg.PT_SYSTIME, struct.pack("<q", _filetime(moment))))
    if m.place is not None:
        _write(root, ids["place"], msg.PT_UNICODE, (m.place + "\0").encode("utf-16-le"))
    if m.zone is not None:
        _write(root, ids["zone"], msg.PT_BINARY, m.zone)
    fixed.append((ids["all_day"], msg.PT_BOOLEAN, struct.pack("<H", int(m.all_day))))
    if m.state is not None:
        fixed.append((ids["state"], msg.PT_LONG, struct.pack("<i", m.state)))
    _properties(root, msg.TOP_HEADER, fixed)
    root.Commit(0)
    del root
    return lock.ReadAt(0, lock.Stat(0)[2])
