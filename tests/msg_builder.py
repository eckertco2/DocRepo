"""Made-up Outlook .msg files for the tests (release 5.33), laid out as MS-OXMSG says: a stream per variable-length
property, a properties stream for the fixed-size ones, and a storage per attachment. Classic Outlook isn't installed
on the personal computer, so these stand in for the emails it hands over in a drag. Since release 5.102 an attachment
can be a forwarded email of its own, an embedded message, as Outlook writes one attached as an item. Since release 5.207
it can carry each kind of sender address, the message flags and a recipient table (a storage a recipient)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pythoncom
from win32com import storagecon as sc

from docrepo import msg

_NEW = sc.STGM_READWRITE | sc.STGM_SHARE_EXCLUSIVE | sc.STGM_CREATE
#: An attachment that's an email of its own (afEmbeddedMessage, MS-OXCMSG): a forwarded email Outlook attached as an item.
EMBEDDED_MESSAGE = 5
#: The fixed-size properties stream's header in an embedded message's storage (MS-OXMSG): 24 bytes.
EMBEDDED_HEADER = 24


@dataclass
class FakeAttachment:
    name: str
    data: bytes
    content_id: str = ""
    hidden: bool = False
    method: int = msg.ATTACH_BY_VALUE
    # A forwarded email attached as an item (release 5.102): written as a storage of its own, the attachment's
    # PR_ATTACH_DATA_OBJ. Give it EMBEDDED_MESSAGE as its method.
    email: FakeEmail | None = None


@dataclass
class FakeRecipient:
    """A row of the recipient table (release 5.207): a storage of its own. ``kind`` is PR_RECIPIENT_TYPE (1 To, 2 Cc,
    3 Bcc); a field left None isn't written."""

    name: str = "Sam Example"
    kind: int | None = 1
    smtp: str | None = "sam@example.com"
    address: str | None = None
    addrtype: str | None = None


@dataclass
class FakeEmail:
    subject: str = "Crane booking"
    sender: str = "Ann Example"
    to: str = "Owner Example; Sam Example"
    body: str = "The crane is booked for Tuesday.\r\nThe lift plan is at https://example.com/lift-plan."
    html: str | None = None
    sent: datetime = datetime(2026, 10, 7, 9, 15, tzinfo=timezone.utc)
    attachments: list[FakeAttachment] = field(default_factory=list)
    entry_id: bytes | None = None  # PR_ENTRYID, which a dragged .msg rarely carries (release 5.93)
    # Outlook's identifiers (stage K8, release 5.101): the conversation index and ID, topic, tracking flag, the three
    # headers as properties of their own, and the transport headers they can also come from.
    conversation_index: bytes | None = None
    conversation_id: bytes | None = None
    conversation_topic: str | None = None
    tracking: bool | None = None
    message_id: str | None = None
    in_reply_to: str | None = None
    refs: str | None = None
    headers: str | None = None
    # Addresses (release 5.207): each sender property, the message flags, and the recipient table (None writes none).
    sender_smtp: str | None = None
    representing_smtp: str | None = None
    sender_email: str | None = None
    sender_addrtype: str | None = None
    flags: int | None = None
    message_class: str | None = None  # PR_MESSAGE_CLASS (release 5.332)
    # Release 5.334: whether it has a time sent (``sent``), and a time received of its own.
    submitted: bool = True
    delivered: datetime | None = None
    recipients: list[FakeRecipient] | None = None


def _filetime(moment: datetime) -> int:
    return int((moment - datetime(1601, 1, 1, tzinfo=timezone.utc)).total_seconds() * 10_000_000)


def _write(storage, pid: int, ptype: int, value: bytes) -> None:
    s = storage.CreateStream(f"__substg1.0_{pid:04X}{ptype:04X}", _NEW, 0, 0)
    s.Write(value)


def _properties(storage, header: int, fixed: list[tuple[int, int, bytes]]) -> None:
    table = b"\0" * header + b"".join(struct.pack("<II", (pid << 16) | ptype, 6) + value.ljust(8, b"\0") for pid, ptype, value in fixed)
    s = storage.CreateStream(msg.PROPERTIES, _NEW, 0, 0)
    s.Write(table)


def build(email: FakeEmail) -> bytes:
    """The email as a .msg's bytes."""
    lock = pythoncom.CreateILockBytesOnHGlobal(None, True)
    root = pythoncom.StgCreateDocfileOnILockBytes(lock, _NEW, 0)
    _message(root, email, msg.TOP_HEADER)
    root.Commit(0)
    del root
    return lock.ReadAt(0, lock.Stat(0)[2])


def _message(root, email: FakeEmail, header: int) -> None:
    """The email's properties and attachments, in ``root``: the .msg itself, or an embedded message's storage."""
    for pid, text in ((msg.SUBJECT, email.subject), (msg.SENDER_NAME, email.sender), (msg.DISPLAY_TO, email.to), (msg.BODY, email.body)):
        _write(root, pid, msg.PT_UNICODE, (text + "\0").encode("utf-16-le"))
    fixed = [(msg.CLIENT_SUBMIT_TIME, msg.PT_SYSTIME, struct.pack("<q", _filetime(email.sent)))] if email.submitted else []
    if email.delivered is not None:
        fixed.append((msg.MESSAGE_DELIVERY_TIME, msg.PT_SYSTIME, struct.pack("<q", _filetime(email.delivered))))
    if email.entry_id:
        _write(root, msg.ENTRY_ID, msg.PT_BINARY, email.entry_id)
    for pid, data in ((msg.CONVERSATION_INDEX, email.conversation_index), (msg.CONVERSATION_ID, email.conversation_id)):
        if data:
            _write(root, pid, msg.PT_BINARY, data)
    for pid, text in ((msg.CONVERSATION_TOPIC, email.conversation_topic), (msg.MESSAGE_ID, email.message_id),
                      (msg.IN_REPLY_TO, email.in_reply_to), (msg.REFERENCES, email.refs), (msg.TRANSPORT_HEADERS, email.headers), (msg.MESSAGE_CLASS, email.message_class)):
        if text is not None:
            _write(root, pid, msg.PT_UNICODE, (text + "\0").encode("utf-16-le"))
    for pid, text in ((msg.SENDER_SMTP, email.sender_smtp), (msg.SENT_REPRESENTING_SMTP, email.representing_smtp),
                      (msg.SENDER_EMAIL, email.sender_email), (msg.SENDER_ADDRTYPE, email.sender_addrtype)):
        if text is not None:
            _write(root, pid, msg.PT_UNICODE, (text + "\0").encode("utf-16-le"))
    if email.flags is not None:
        fixed.append((msg.MESSAGE_FLAGS, msg.PT_LONG, struct.pack("<i", email.flags)))
    if email.tracking is not None:
        fixed.append((msg.CONVERSATION_TRACKING, msg.PT_BOOLEAN, struct.pack("<H", int(email.tracking))))
    if email.html is not None:
        _write(root, msg.HTML, msg.PT_BINARY, email.html.encode("utf-8"))
        fixed.append((msg.INTERNET_CPID, msg.PT_LONG, struct.pack("<i", 65001)))
    _properties(root, header, fixed)
    for n, r in enumerate(email.recipients or []):
        sub = root.CreateStorage(f"{msg.RECIPIENT}{n:08X}", _NEW, 0, 0)
        for pid, text in ((msg.DISPLAY_NAME, r.name), (msg.SMTP_ADDRESS, r.smtp), (msg.EMAIL_ADDRESS, r.address), (msg.ADDRTYPE, r.addrtype)):
            if text is not None:
                _write(sub, pid, msg.PT_UNICODE, (text + "\0").encode("utf-16-le"))
        _properties(sub, msg.RECIPIENT_HEADER, [] if r.kind is None else [(msg.RECIPIENT_TYPE, msg.PT_LONG, struct.pack("<i", r.kind))])
        sub.Commit(0)
        del sub
    for n, a in enumerate(email.attachments):
        sub = root.CreateStorage(f"{msg.ATTACHMENT}{n:08X}", _NEW, 0, 0)
        _write(sub, msg.ATTACH_LONG_FILENAME, msg.PT_UNICODE, (a.name + "\0").encode("utf-16-le"))
        if a.method == msg.ATTACH_BY_VALUE:
            _write(sub, msg.ATTACH_DATA, msg.PT_BINARY, a.data)
        if a.email is not None:
            inner = sub.CreateStorage(f"__substg1.0_{msg.ATTACH_DATA:04X}000D", _NEW, 0, 0)  # PT_OBJECT
            _message(inner, a.email, EMBEDDED_HEADER)
            inner.Commit(0)
            del inner
        if a.content_id:
            _write(sub, msg.ATTACH_CONTENT_ID, msg.PT_UNICODE, (a.content_id + "\0").encode("utf-16-le"))
        _properties(sub, msg.ATTACH_HEADER, [(msg.ATTACH_METHOD, msg.PT_LONG, struct.pack("<i", a.method)),
                                             (msg.ATTACHMENT_HIDDEN, msg.PT_BOOLEAN, struct.pack("<H", int(a.hidden)))])
        sub.Commit(0)
        del sub
