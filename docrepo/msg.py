"""Outlook .msg files, read without Outlook (the knowledge base's phase 0, decisions 22 and 23; release 5.33).

A .msg file is a compound file (Microsoft's MS-OXMSG): each of the email's properties is a stream named for its tag
(``__substg1.0_0037001F`` is the subject, in UTF-16), the fixed-size ones (times, flags, numbers) sit in the
``__properties_version1.0`` stream, and each attachment is a storage of its own (``__attach_version1.0_#00000000``).
DocRepo reads them with pywin32's structured storage calls, from the bytes Outlook hands over in a drag
(``docrepo/ui/drop_target.py``) or from a .msg file dropped from File Explorer. Outlook isn't asked, so its security
guard never refuses anything, and nothing is opened, run or written here: the bytes are read in memory, as data.

What's read: the subject, sender, recipients, the time it was sent, the plain text and the HTML body (when the file has
one), and each attached file with its name, size, content ID and whether Outlook hides it, for email layer 0. An
attached email or object is left out, as Outlook's own route leaves it out. A field the file lacks is left empty.

Since release 5.101 (the knowledge base's stage K8), its Outlook identifiers too: the conversation index, ConversationID,
topic and conversation index tracking flag, and the Message-ID, In-Reply-To and References headers. Those three come from
their own properties, or else from the email's transport headers (``PR_TRANSPORT_MESSAGE_HEADERS``), parsed with the
standard library's header parser.

Since release 5.207 (the knowledge base's decision 77), addresses: the sender's (its SMTP address by the first of four
routes that gives one, else an Exchange address), each recipient in the recipient table (a storage a recipient,
``__recip_version1.0_#00000000``, with its name, To, Cc or Bcc, and address), and whether Outlook flagged the email as
the owner's own. Nothing uses them yet but ``email-ids --dry-run``'s counts, which never print one.

Since release 5.334 (the design workspace's ``docs/mods/log-progress-outlook-plan.md``, decision 1637) its message class
and whether it's a draft (``is_draft``), so an email that has been sent, dropped on a Today task, is told from the rest.
"""
from __future__ import annotations

import codecs
import logging
import re
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from docrepo.save import Attachment, EmailItem, Recipient

log = logging.getLogger(__name__)

#: The first bytes of every compound file, a .msg among them.
SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")
PROPERTIES = "__properties_version1.0"
ATTACHMENT = "__attach_version1.0_#"
_STREAM = re.compile(r"__substg1\.0_([0-9A-Fa-f]{4})([0-9A-Fa-f]{4})\Z")

# Property IDs (MS-OXPROPS) and types.
SUBJECT, SENDER_NAME, SENT_REPRESENTING_NAME, DISPLAY_TO = 0x0037, 0x0C1A, 0x0042, 0x0E04
CLIENT_SUBMIT_TIME, MESSAGE_DELIVERY_TIME, CREATION_TIME = 0x0039, 0x0E06, 0x3007
BODY, HTML, INTERNET_CPID, MESSAGE_CODEPAGE = 0x1000, 0x1013, 0x3FDE, 0x3FFD
MESSAGE_CLASS = 0x001A
ATTACH_DATA, ATTACH_LONG_FILENAME, ATTACH_FILENAME, DISPLAY_NAME = 0x3701, 0x3707, 0x3704, 0x3001
ATTACH_METHOD, ATTACH_SIZE, ATTACH_CONTENT_ID, ATTACHMENT_HIDDEN = 0x3705, 0x0E20, 0x3712, 0x7FFE
#: PR_ENTRYID and PR_STORE_ENTRYID: where Outlook keeps the email, when the .msg carries them (release 5.93).
ENTRY_ID, STORE_ENTRY_ID = 0x0FFF, 0x0FFB
#: Outlook's identifiers (release 5.101, stage K8): PR_CONVERSATION_INDEX, PR_CONVERSATION_TOPIC, PR_CONVERSATION_ID,
#: PR_CONVERSATION_INDEX_TRACKING, PR_INTERNET_MESSAGE_ID, PR_IN_REPLY_TO_ID, PR_INTERNET_REFERENCES, and the transport headers.
CONVERSATION_INDEX, CONVERSATION_TOPIC, CONVERSATION_ID, CONVERSATION_TRACKING = 0x0071, 0x0070, 0x3013, 0x3016
MESSAGE_ID, IN_REPLY_TO, REFERENCES, TRANSPORT_HEADERS = 0x1035, 0x1042, 0x1039, 0x007D
#: Addresses (release 5.207, the knowledge base's decision 77, from MS-OXPROPS): PR_SENDER_SMTP_ADDRESS,
#: PR_SENT_REPRESENTING_SMTP_ADDRESS, PR_SENDER_EMAIL_ADDRESS with PR_SENDER_ADDRTYPE, and PR_MESSAGE_FLAGS with its
#: MSGFLAG_FROMME bit. A recipient's: PR_RECIPIENT_TYPE (1 To, 2 Cc, 3 Bcc), PR_SMTP_ADDRESS, PR_EMAIL_ADDRESS and
#: PR_ADDRTYPE, with its name in PR_DISPLAY_NAME (``DISPLAY_NAME``).
SENDER_SMTP, SENT_REPRESENTING_SMTP, SENDER_EMAIL, SENDER_ADDRTYPE = 0x5D01, 0x5D02, 0x0C1F, 0x0C1E
MESSAGE_FLAGS, FLAG_FROM_ME = 0x0E07, 0x20
#: PR_MESSAGE_FLAGS' MSGFLAG_UNSENT bit: an email still being written (release 5.334).
FLAG_UNSENT = 0x08
RECIPIENT_TYPE, SMTP_ADDRESS, EMAIL_ADDRESS, ADDRTYPE = 0x0C15, 0x39FE, 0x3003, 0x3002
PT_LONG, PT_BOOLEAN, PT_I8, PT_STRING8, PT_UNICODE, PT_SYSTIME, PT_BINARY = 0x0003, 0x000B, 0x0014, 0x001E, 0x001F, 0x0040, 0x0102
ATTACH_BY_VALUE = 1
#: The fixed-size properties stream's header: 32 bytes for the email itself, 8 for an attachment or a recipient.
TOP_HEADER, ATTACH_HEADER, RECIPIENT_HEADER = 32, 8, 8
RECIPIENT = "__recip_version1.0_#"
RECIPIENT_KINDS = {1: "to", 2: "cc", 3: "bcc"}
#: The ways a sender's SMTP address is found, in the order they're tried, in words for ``email-ids --dry-run``.
SENDER_ROUTES = {
    "sender smtp": "the sender's SMTP address (0x5D01)",
    "representing smtp": "the sent-representing SMTP address (0x5D02)",
    "sender address": "the sender's address of type SMTP (0x0C1F)",
    "headers": "the transport headers' From line (0x007D)",
}


class MsgError(Exception):
    """The bytes aren't a .msg DocRepo can read."""


def is_msg(data: bytes) -> bool:
    """Whether the bytes are a compound file, as a .msg is."""
    return data[:8] == SIGNATURE


@dataclass
class _Props:
    """One storage's properties: variable-length ones by ID, as text or bytes, and fixed-size ones by ID."""

    streams: dict[int, str | bytes]
    fixed: dict[int, int]


def _modes():
    from win32com import storagecon as sc
    return sc.STGM_READ | sc.STGM_SHARE_EXCLUSIVE, sc.STGTY_STREAM, sc.STGTY_STORAGE


def _open(data: bytes):
    """The bytes as a storage, in memory."""
    import pythoncom
    read, _, _ = _modes()
    lock = pythoncom.CreateILockBytesOnHGlobal(None, True)
    lock.WriteAt(0, data)
    return pythoncom.StgOpenStorageOnILockBytes(lock, None, read)


def _stream(storage, name: str) -> bytes:
    read, _, _ = _modes()
    s = storage.OpenStream(name, None, read, 0)
    size = s.Stat()[2]
    out = b""
    while len(out) < size:
        chunk = s.Read(min(1 << 20, size - len(out)))
        if not chunk:
            break
        out += chunk
    return out


def _text(raw: bytes, kind: int, codepage: int | None) -> str:
    if kind == PT_UNICODE:
        return raw.decode("utf-16-le", errors="replace").split("\0", 1)[0]
    return raw.decode(_codec(codepage) or "cp1252", errors="replace").split("\0", 1)[0]


def _codec(codepage: int | None) -> str | None:
    """A Windows code page as a Python codec name, or None for one Python doesn't know."""
    if not codepage:
        return None
    name = "utf-8" if codepage == 65001 else f"cp{codepage}"
    try:
        return codecs.lookup(name).name
    except LookupError:
        return None


def _props(storage, header: int) -> _Props:
    """A storage's properties. Strings are text; binary stays bytes; fixed-size values are numbers."""
    _, is_stream, _ = _modes()
    raw: dict[int, tuple[int, bytes]] = {}
    fixed: dict[int, int] = {}
    for element in storage.EnumElements(0, None, 0):
        name, kind = element[0], element[1]
        if kind != is_stream:
            continue
        if name == PROPERTIES:
            table = _stream(storage, name)
            for at in range(header, len(table) - 15, 16):
                tag, _flags, value = struct.unpack_from("<II8s", table, at)
                pid, ptype = tag >> 16, tag & 0xFFFF
                if ptype == PT_LONG:
                    fixed[pid] = struct.unpack_from("<i", value)[0]
                elif ptype == PT_BOOLEAN:
                    fixed[pid] = int(struct.unpack_from("<H", value)[0] != 0)
                elif ptype in (PT_I8, PT_SYSTIME):
                    fixed[pid] = struct.unpack_from("<q", value)[0]
            continue
        m = _STREAM.match(name)
        if m:
            pid, ptype = int(m.group(1), 16), int(m.group(2), 16)
            if ptype in (PT_UNICODE, PT_STRING8, PT_BINARY):
                raw[pid] = (ptype, _stream(storage, name))
    codepage = fixed.get(MESSAGE_CODEPAGE)
    streams = {pid: _text(data, ptype, codepage) if ptype != PT_BINARY else data for pid, (ptype, data) in raw.items()}
    return _Props(streams, fixed)


def when(filetime: int | None) -> str:
    """A Windows FILETIME (100-nanosecond steps since 1601, in UTC) as this computer's local time, as DocRepo writes
    an email's time ("2026-10-07 09:15"), or "" for none."""
    if not filetime or filetime <= 0:
        return ""
    try:
        moment = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=filetime // 10)
        return moment.astimezone().strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _html(props: _Props) -> str:
    value = props.streams.get(HTML)
    if isinstance(value, str):
        return value
    if not value:
        return ""
    for name in (_codec(props.fixed.get(INTERNET_CPID)), "utf-8"):
        if name:
            try:
                return value.decode(name)
            except UnicodeDecodeError:
                continue
    return value.decode("cp1252", errors="replace")


def _string(props: _Props, *pids: int) -> str:
    for pid in pids:
        value = props.streams.get(pid)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _attachments(storage) -> list[Attachment]:
    """The email's attached files, each with its bytes. An attached email or object (no binary data) is left out."""
    read, _, is_storage = _modes()
    out = []
    names = sorted(e[0] for e in storage.EnumElements(0, None, 0) if e[1] == is_storage and e[0].startswith(ATTACHMENT))
    for name in names:
        try:
            props = _props(storage.OpenStorage(name, None, read, None, 0), ATTACH_HEADER)
        except Exception as e:  # noqa: BLE001 - one unreadable attachment leaves the others
            log.warning("a .msg attachment couldn't be read: %s", type(e).__name__)
            continue
        data = props.streams.get(ATTACH_DATA)
        method = props.fixed.get(ATTACH_METHOD, ATTACH_BY_VALUE)
        if not isinstance(data, bytes) or method != ATTACH_BY_VALUE:
            continue
        filename = _string(props, ATTACH_LONG_FILENAME, ATTACH_FILENAME, DISPLAY_NAME) or f"attachment {len(out) + 1}"
        out.append(Attachment(filename, size=len(data), content_id=_string(props, ATTACH_CONTENT_ID),
                              hidden=bool(props.fixed.get(ATTACHMENT_HIDDEN)), data=data))
    return out


def address_kind(address: str, addrtype: str = "") -> str:
    """An address's kind: "smtp" or "exchange" by its address type, else by its shape (an @, or an Exchange name's
    leading /), else ""."""
    kind = addrtype.strip().upper()
    if kind == "SMTP":
        return "smtp"
    if kind == "EX":
        return "exchange"
    if not address:
        return ""
    if address.startswith("/"):
        return "exchange"
    return "smtp" if "@" in address else ""


def _header_from(headers: str) -> str:
    """The address on the From line of an email's transport headers, or ""."""
    if not headers:
        return ""
    from email.parser import HeaderParser
    from email.utils import parseaddr

    address = parseaddr(str(HeaderParser().parsestr(headers, headersonly=True).get("From") or ""))[1].strip()
    return address if "@" in address else ""


def sender(props: _Props) -> tuple[str, str, str]:
    """The sender's address, its kind and the route it came by (a key of ``SENDER_ROUTES``), from the .msg's own
    properties (KB decision 77): an SMTP address first, by each route in its order; an Exchange address only when none of
    them gives one. ("", "", "") when there's none."""
    exchange = ""
    for route, pid in (("sender smtp", SENDER_SMTP), ("representing smtp", SENT_REPRESENTING_SMTP)):
        found = _string(props, pid)
        if found:
            return found, "smtp", route
    found = _string(props, SENDER_EMAIL)
    kind = address_kind(found, _string(props, SENDER_ADDRTYPE))
    if kind == "smtp":
        return found, "smtp", "sender address"
    if kind == "exchange":
        exchange = found
    found = _header_from(_string(props, TRANSPORT_HEADERS))
    if found:
        return found, "smtp", "headers"
    return (exchange, "exchange", "sender address") if exchange else ("", "", "")


def from_me(props: _Props) -> bool | None:
    """Whether Outlook flagged the email as sent by its mailbox's owner (MSGFLAG_FROMME), or None without the flags."""
    flags = props.fixed.get(MESSAGE_FLAGS)
    return None if flags is None else bool(flags & FLAG_FROM_ME)


def is_draft(props: _Props) -> bool | None:
    """Whether it's an email not sent yet (release 5.334, decision 1637), by either of two signs: Outlook's unsent flag, or
    neither a time sent nor one received. When the two disagree it's a draft. None, not known, when it has a time and no
    flags to say. Never by ``EmailItem.sent``, which falls back to when the file was made."""
    if not (props.fixed.get(CLIENT_SUBMIT_TIME) or props.fixed.get(MESSAGE_DELIVERY_TIME)):
        return True
    flags = props.fixed.get(MESSAGE_FLAGS)
    return None if flags is None else bool(flags & FLAG_UNSENT)


def _recipient(props: _Props) -> Recipient:
    smtp = _string(props, SMTP_ADDRESS)
    other = _string(props, EMAIL_ADDRESS)
    kind = RECIPIENT_KINDS.get((props.fixed.get(RECIPIENT_TYPE) or 0) & 0x0F, "")
    if smtp:
        return Recipient(_string(props, DISPLAY_NAME), kind, smtp, "smtp")
    return Recipient(_string(props, DISPLAY_NAME), kind, other, address_kind(other, _string(props, ADDRTYPE)))


def _recipients(storage) -> tuple[list[Recipient], int]:
    """The email's recipient table: a storage a recipient (``__recip_version1.0_#00000000`` and on), read as an
    attachment's is. A recipient whose storage can't be read is left out, and the rest kept; how many were left out is
    said too (release 5.300), so a request's send can tell its recipients aren't known whole."""
    read, _, is_storage = _modes()
    out, unread = [], 0
    names = sorted(e[0] for e in storage.EnumElements(0, None, 0) if e[1] == is_storage and e[0].startswith(RECIPIENT))
    for name in names:
        try:
            out.append(_recipient(_props(storage.OpenStorage(name, None, read, None, 0), RECIPIENT_HEADER)))
        except Exception as e:  # noqa: BLE001 - one unreadable recipient leaves the others
            unread += 1
            log.warning("a .msg recipient couldn't be read: %s", type(e).__name__)
    return out, unread


def read(data: bytes) -> EmailItem:
    """A .msg's bytes as DocRepo's EmailItem, keeping the bytes to save as the capture's .msg file. Raises MsgError."""
    if not is_msg(data):
        raise MsgError("It isn't an Outlook .msg file.")
    try:
        storage = _open(data)
        props = _props(storage, TOP_HEADER)
        attachments = _attachments(storage)
    except Exception as e:  # noqa: BLE001 - pywin32 raises its own errors for a damaged file
        raise MsgError(f"The .msg file couldn't be read ({type(e).__name__}).") from e
    try:
        recipients, unread = _recipients(storage)
    except Exception as e:  # noqa: BLE001 - a table that can't be listed leaves the email as it was before release 5.207
        log.warning("a .msg's recipients couldn't be listed: %s", type(e).__name__)
        recipients, unread = [], 1
    address, kind, route = sender(props)
    body = _string(props, BODY)
    entry, store = props.streams.get(ENTRY_ID), props.streams.get(STORE_ENTRY_ID)  # rarely in a dragged .msg (release 5.93)
    return EmailItem(
        subject=_string(props, SUBJECT) or "(no subject)",
        sender=_string(props, SENDER_NAME, SENT_REPRESENTING_NAME),
        sent=when(props.fixed.get(CLIENT_SUBMIT_TIME) or props.fixed.get(MESSAGE_DELIVERY_TIME) or props.fixed.get(CREATION_TIME)),
        to=_string(props, DISPLAY_TO),
        body=body.replace("\r\n", "\n").strip(),
        attachments=attachments,
        html=_html(props),
        msg_bytes=data,
        entry_id=entry.hex().upper() if isinstance(entry, bytes) and entry else "",
        store_id=store.hex().upper() if isinstance(store, bytes) and store else "",
        sender_address=address,
        sender_kind=kind,
        sender_route=route,
        recipients=recipients,
        recipients_unread=unread,
        from_me=from_me(props),
        message_class=_string(props, MESSAGE_CLASS),
        draft=is_draft(props),
        **identifiers(props),
    )


@dataclass(frozen=True)
class Marks:
    """What kind of item a .msg holds, and nothing of its words (release 5.332, for ``invite-try``): its message class
    (PR_MESSAGE_CLASS), its flags, whether they say it's the owner's own, and whether it has a time sent and one received."""

    message_class: str
    flags: int | None
    from_me: bool | None
    submitted: bool
    delivered: bool


def marks(data: bytes) -> Marks:
    """A .msg's kind (``Marks``). Raises MsgError."""
    if not is_msg(data):
        raise MsgError("It isn't an Outlook .msg file.")
    try:
        props = _props(_open(data), TOP_HEADER)
    except Exception as e:  # noqa: BLE001 - pywin32 raises its own errors for a damaged file
        raise MsgError(f"The .msg file couldn't be read ({type(e).__name__}).") from e
    return Marks(_string(props, MESSAGE_CLASS), props.fixed.get(MESSAGE_FLAGS), from_me(props),
                 bool(props.fixed.get(CLIENT_SUBMIT_TIME)), bool(props.fixed.get(MESSAGE_DELIVERY_TIME)))


def header_ids(headers: str) -> tuple[str, str, str]:
    """The Message-ID, In-Reply-To and References in an email's transport headers, each on one line ("" when missing)."""
    if not headers:
        return "", "", ""
    from email.parser import HeaderParser

    parsed = HeaderParser().parsestr(headers, headersonly=True)
    return tuple(" ".join(str(parsed.get(name) or "").split()) for name in ("Message-ID", "In-Reply-To", "References"))  # type: ignore[return-value]


def identifiers(props: _Props) -> dict[str, object]:
    """The email's Outlook identifiers, as ``EmailItem`` holds them (release 5.101)."""
    index, conv_id = props.streams.get(CONVERSATION_INDEX), props.streams.get(CONVERSATION_ID)
    own = [_string(props, pid) for pid in (MESSAGE_ID, IN_REPLY_TO, REFERENCES)]
    if not all(own):
        found = header_ids(_string(props, TRANSPORT_HEADERS))
        own = [mine or theirs for mine, theirs in zip(own, found)]
    tracking = props.fixed.get(CONVERSATION_TRACKING)
    return {
        "conversation_index": index.hex().upper() if isinstance(index, bytes) else "",
        "conversation_id": conv_id.hex().upper() if isinstance(conv_id, bytes) else "",
        "conversation_topic": _string(props, CONVERSATION_TOPIC),
        "conversation_tracking": None if tracking is None else bool(tracking),
        "message_id": " ".join(own[0].split()),
        "in_reply_to": " ".join(own[1].split()),
        "refs": " ".join(own[2].split()),
    }
