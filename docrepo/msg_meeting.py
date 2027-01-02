"""A meeting's .msg, read without Outlook (release 5.345, the design workspace's ``docs/mods/log-invite-plan.md``, decisions
1766 and 1767): a meeting request, or an appointment from the calendar, dropped on an item on Today.

Only its subject, start, end, whether it's all day, its place and whether it was cancelled are read, each stream by its own
name: never who it's from or to, and never its text. Its times and place are named properties (MS-OXPROPS'
PSETID_Appointment), whose IDs differ from file to file, so they're found through the file's own name table
(``__nameid_version1.0``, MS-OXMSG); PR_START_DATE and PR_END_DATE stand in for times that aren't there. Times are kept in
UTC and given local.

What's kept of one is a saved file on its task (``file_row``), never an email: no row in ``capture_emails``, so nothing that reads
emails sees it. A meeting an older way in captured as an email (the capture window, several at once) is known by its message
class alone, ``holds_meeting``, which everything that opens a kept .msg again asks first.

Every read is bounded, and a file that isn't a meeting, was cancelled, is an answer to one, or can't be read gives None: the
drop is then filed as any other. Its words are data, never instructions.
"""
from __future__ import annotations

import logging
import re
import struct
from datetime import datetime, time, timedelta, timezone, tzinfo

from docrepo import msg
from docrepo.meeting_log import Meeting
from docrepo.layer0 import Part
from docrepo.save import Attachment, EmailItem, FileRow

log = logging.getLogger(__name__)

#: What opens Log progress (decision 1766): an appointment, or a kind under it, and a meeting request. An answer
#: ("IPM.Schedule.Meeting.Resp.Pos") and a cancellation ("IPM.Schedule.Meeting.Canceled") don't.
APPOINTMENT_CLASS, REQUEST_CLASS = "ipm.appointment", "ipm.schedule.meeting.request"
#: Every kind under a meeting's messages: requests, answers, cancellations.
MEETING_CLASSES = "ipm.schedule.meeting"
NAME_TABLE = "__nameid_version1.0"
GUIDS, NAMES = "__substg1.0_00020102", "__substg1.0_00030102"
#: PSETID_Appointment, {00062002-0000-0000-C000-000000000046}, as a file holds it.
APPOINTMENT_SET = bytes.fromhex("0220060000000000C000000000000046")
#: The named properties read: PidLidAppointmentStartWhole and EndWhole, PidLidLocation, PidLidAppointmentSubType (all day) and
#: PidLidAppointmentStateFlags, with its cancelled bit.
START, END, PLACE, ALL_DAY, STATE = 0x820D, 0x820E, 0x8208, 0x8215, 0x8217
CANCELLED = 0x04
#: PidLidAppointmentTimeZoneDefinitionStartDisplay: the time zone it was made in (MS-OXOCAL). Read for an all-day one only.
ZONE = 0x825E
#: One of a zone's rules in it: its length, and the most looked at.
RULE_SIZE, MOST_RULES = 66, 200
#: PR_START_DATE and PR_END_DATE, when the named ones aren't there.
START_DATE, END_DATE = 0x0060, 0x0061
#: The most read of a table of the file's, and of a line of words.
MOST_TABLE, MOST_WORDS = 1 << 20, 1 << 16
#: The most characters kept of its subject or place.
MOST_CHARACTERS = 500
#: The most of its subject in its file's name.
MOST_NAME = 80


def _bounded(storage: object, name: str, most: int) -> bytes:
    """A stream's bytes, or b"" when it isn't there or is longer than a meeting's could be."""
    read, _stream, _storage = msg._modes()
    try:
        s = storage.OpenStream(name, None, read, 0)  # type: ignore[attr-defined]
        size = s.Stat()[2]
        if not 0 < size <= most:
            return b""
        data = s.Read(size)
    except Exception:  # noqa: BLE001 - structured storage raises pywin32's own errors
        return b""
    return data if len(data) == size else b""


def _fixed(storage: object) -> dict[int, tuple[int, bytes]]:
    """The fixed-size properties: each ID with its type and 8 bytes."""
    raw = _bounded(storage, msg.PROPERTIES, MOST_TABLE)
    out: dict[int, tuple[int, bytes]] = {}
    for at in range(msg.TOP_HEADER, len(raw) - 15, 16):
        tag = struct.unpack_from("<I", raw, at)[0]
        out.setdefault(tag >> 16, (tag & 0xFFFF, raw[at + 8:at + 16]))
    return out


def _names(storage: object) -> dict[int, int]:
    """The appointment set's named properties: each one's number, and the ID this file gives it."""
    mode, _stream, _storage = msg._modes()
    try:
        table = storage.OpenStorage(NAME_TABLE, None, mode, None, 0)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - no name table: the times that aren't named are looked at
        return {}
    guids, entries = _bounded(table, GUIDS, MOST_TABLE), _bounded(table, NAMES, MOST_TABLE)
    out: dict[int, int] = {}
    for at in range(0, len(entries) - 7, 8):
        number, kind, index = struct.unpack_from("<IHH", entries, at)
        which = (kind >> 1) - 3  # 1 and 2 are sets every file knows; from 3 on they're the GUID stream's
        if kind & 1 or which < 0 or guids[which * 16:which * 16 + 16] != APPOINTMENT_SET:
            continue
        out.setdefault(number, 0x8000 + index)
    return out


def _words(storage: object, pid: int) -> str:
    """A property's words, on one line."""
    for kind in (msg.PT_UNICODE, msg.PT_STRING8):
        raw = _bounded(storage, f"__substg1.0_{pid:04X}{kind:04X}", MOST_WORDS)
        if raw:
            return " ".join(msg._text(raw, kind, None).split())[:MOST_CHARACTERS]
    return ""


def _moment(fixed: dict[int, tuple[int, bytes]], *pids: int | None) -> datetime | None:
    """The first of these times that's there and can be a time, in UTC."""
    for pid in pids:
        kind, raw = fixed.get(pid or 0, (0, b""))
        if kind != msg.PT_SYSTIME:
            continue
        ticks = struct.unpack("<Q", raw)[0]
        try:
            moment = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
        except OverflowError:
            continue
        if 1980 <= moment.year <= 2200:  # nought, and "never", aren't times
            return moment
    return None


def _offsets(raw: bytes) -> list[int]:
    """The minutes a zone's clocks are ahead of UTC, in winter and in summer, from its definition: its rule in use, or every
    rule when none is marked. [] for one that can't be read."""
    if len(raw) < 8:
        return []
    at = 8 + 2 * struct.unpack_from("<H", raw, 6)[0]  # past its name, which isn't looked at
    if len(raw) < at + 2:
        return []
    rules = []
    for n in range(min(struct.unpack_from("<H", raw, at)[0], MOST_RULES)):
        rule = raw[at + 2 + n * RULE_SIZE:at + 2 + (n + 1) * RULE_SIZE]
        if len(rule) < RULE_SIZE:
            break
        bias, winter, summer = struct.unpack_from("<iii", rule, 22)
        rules.append((bool(struct.unpack_from("<H", rule, 4)[0] & 2), [-(bias + winter), -(bias + summer)]))
    used = [r for r in rules if r[0]] or rules
    return [m for _, both in used for m in both if abs(m) <= 24 * 60]


def _local(moment: datetime | None, all_day: bool, zone: tzinfo | None, made: list[int] | None = None) -> datetime | None:
    """A time as this computer's clock has it, to the minute. An all-day one is a midnight where it was made: its day is the
    one it's midnight of by that zone's clocks (``made``, ``_offsets``). With no zone in the file, it's the one whose midnight
    is nearest here, a day off for one made more than 12 hours away."""
    if moment is None:
        return None
    if all_day:
        days = {there.date() for m in made or () if (there := moment + timedelta(minutes=m)).time().replace(second=0, microsecond=0) == time()}
        if len(days) == 1:
            return datetime.combine(days.pop(), time())
    try:
        here = moment.astimezone(zone).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None
    if all_day:
        near = here + timedelta(hours=12)
        return near.replace(hour=0, minute=0, second=0, microsecond=0)
    return here.replace(second=0, microsecond=0)


def is_meeting_class(message_class: str) -> bool:
    kind = message_class.strip().casefold()
    return kind == APPOINTMENT_CLASS or kind.startswith(APPOINTMENT_CLASS + ".") or kind == REQUEST_CLASS


def holds_meeting(data: bytes) -> bool:
    """Whether a kept .msg is a meeting's: an appointment, a request, an answer to one or a cancellation. Its message class
    is all that's read. Everything that opens a captured email's .msg again asks this first, and reads nobody and nothing more
    from one (the email people, the Outlook identifiers and their counts)."""
    if not msg.is_msg(data):
        return False
    try:
        kind = _words(msg._open(data), msg.MESSAGE_CLASS).strip().casefold()
    except Exception:  # noqa: BLE001 - a bad file: whoever asked says so when it's read
        return False
    return is_meeting_class(kind) or kind == MEETING_CLASSES or kind.startswith(MEETING_CLASSES + ".")


def read(data: bytes, zone: tzinfo | None = None) -> Meeting | None:
    """The meeting in a .msg's bytes, or None (above). One whose time isn't there has no ``start``. ``zone`` is the clock's,
    this computer's when None."""
    if not msg.is_msg(data):
        return None
    try:
        return _read(msg._open(data), zone)
    except Exception as e:  # noqa: BLE001 - a bad file is filed as any other
        log.warning("a dropped .msg couldn't be read as a meeting: %s", type(e).__name__)
        return None


def _read(storage: object, zone: tzinfo | None) -> Meeting | None:
    if not is_meeting_class(_words(storage, msg.MESSAGE_CLASS)):
        return None
    fixed, named = _fixed(storage), _names(storage)
    kind, state = fixed.get(named.get(STATE, 0), (0, b""))
    if kind == msg.PT_LONG and struct.unpack_from("<I", state)[0] & CANCELLED:
        return None
    kind, flag = fixed.get(named.get(ALL_DAY, 0), (0, b""))
    all_day = kind == msg.PT_BOOLEAN and struct.unpack_from("<H", flag)[0] != 0
    made = _offsets(_bounded(storage, f"__substg1.0_{named[ZONE]:04X}{msg.PT_BINARY:04X}", MOST_WORDS)) if all_day and ZONE in named else []
    start = _local(_moment(fixed, named.get(START), START_DATE), all_day, zone, made)
    end = _local(_moment(fixed, named.get(END), END_DATE), all_day, zone, made)
    return Meeting(_words(storage, msg.SUBJECT), start, end, all_day, _words(storage, named[PLACE]) if PLACE in named else "")


def as_kept(meeting: Meeting, data: bytes) -> EmailItem:
    """A dropped meeting as Log progress holds it until Enter: its subject and its .msg as it was handed over. Who it's from and
    to and its own words aren't read, so they're left empty."""
    return EmailItem(meeting.subject or "Meeting", "", "", "", "", msg_bytes=data)


def file_row(meeting: Meeting, data: bytes) -> FileRow:
    """What the Update keeps of a dropped meeting (decision 1768): its .msg as it was handed over, a saved file on the task under
    its subject, its time and place its description. Never an email's row, so no list, search or background work takes
    it for one."""
    when = ""
    if meeting.start is not None:
        when = f"{meeting.start:%Y-%m-%d}, all day" if meeting.all_day else f"{meeting.start:%Y-%m-%d %H:%M}"
        if meeting.end is not None and not meeting.all_day:
            when += f" to {meeting.end:%H:%M}" if meeting.end.date() == meeting.start.date() else f" to {meeting.end:%Y-%m-%d %H:%M}"
    where = Meeting(meeting.place).words()  # made inert, as its subject is in the line
    stem = re.sub(r"[\x00-\x1f]", "", meeting.subject)[:MOST_NAME].strip(" .") or "Meeting"
    name = f"{stem}.msg"
    return FileRow(name, description=" · ".join(x for x in (f"Meeting, {when}" if when else "Meeting", where) if x),
                   part=Part("attachment", name, Attachment(name, size=len(data), data=data), size=len(data)))
