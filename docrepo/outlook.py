"""Outlook emails, from classic Outlook through COM (pywin32). Phase 3b: it can only be tested where Outlook runs.

DocRepo reads the email selected in Outlook (Add selected Outlook email, its
hotkey, and a drag that DocRepo's own drop target couldn't take). Since release
5.33.1 it copies the email whole first (``copy_whole``): attached to a new email
that's never saved or sent, and that attachment saved as a .msg file, which
Outlook's security guard allows, as it allows any attachment's. The .msg is read
without Outlook (``docrepo/msg.py``), as a dragged email or a dropped .msg file
is (release 5.33). Only when that fails is the email read field by field, as
before, which the guard can refuse; then, when the capture is saved, Outlook's
SaveAs writes its .msg file (email.msg, then email 2.msg and so on) and its
attachments into the capture's folder.

It never moves or deletes an email, and sends one only on the owner's Enter in
Log progress (below). With Settings' "Mark filed emails in
Outlook" on (release 5.33, the knowledge base's decisions 24 to 26), it adds the
task's name to each email it files as a category (``mark_filed``), and changes
nothing else on it. Since release 5.33.1 (decision 26 as the owner changed it),
it also adds that category to Outlook's list of categories, in the colour chosen
in Settings, when it isn't there yet, so it shows; a category already on the
list keeps its colour, and the colour None leaves the list alone.

On the owner's click (the knowledge base's stage K8, release B, as release
5.105) it makes a T-mail: a new email (``new_t_mail``), or a Reply all to an
email the owner filed (``reply_all``), and opens it for the owner to write and
send. A new email Outlook gives no conversation index is saved to Drafts first,
as Outlook's AutoSave would, and if it still has none, DocRepo gives it one in
MS-OXOMSG's shape (KB decision 39). It never sends one. Where Outlook's security
guard refuses that (it guards ``PropertyAccessor`` itself), release 5.141 keeps the
draft's place instead: ``draft_state`` looks at the draft again, reading only its
subject and index, and ``watch_send`` hears Outlook's ``ItemSend``, reading only
the email's EntryID, subject and index and never cancelling a send, so the email
is known when it's sent (``docrepo.sent_watch``). Since release 5.125
Ask for an update (``ask_t_mail``) makes a new T-mail with its To, Subject and
words filled in: it writes those fields, shows the email so Outlook adds the
owner's signature, puts the words before it; opening it never sends it. Since
release 5.299 (stage J of meeting processing, decision 1456) a meeting's summary
email opens the same way from DocRepo's email window, with Cc filled too, the
addresses People's; never sent.

From the Execution wheel (release 5.252, the group C plan's decisions 1148 and
1149), on the owner's command, it opens a new email for no task (``plain_email``):
nothing written on it, never saved, not a T-mail. And a new meeting request
(``new_invite``): only its meeting status and subject written, in memory before
it's shown, and never saved, sent or read back.

Log progress (release 5.139, the email progress plan's decisions 584 and 590)
finds the email being written in Outlook's active window (``front_draft``) and,
on the owner's Enter in its window, sends that draft (``send_draft``), setting
nothing on it first (release 5.164); since release 5.325 (decisions 1583 and
1592) an email DocRepo itself opened too, and only to the people the window
showed, read again at Enter and once more on the very item it sends
(``read_draft``). That's the one place the app sends an email: opening one, below or above, never sends it. Since release 5.198 (decision 878) a reply
in the reading pane, which Outlook won't let a program send there, is popped out
into a window of its own first (``pop_out``) and sent from it; a send Outlook
refuses, or a reply that won't pop out, is brought back to the front
(``show_draft``).

Outlook's windows come to the front (release 5.198, decisions 875 and 876): before
each ``Display`` or ``Activate``, DocRepo, in front after the owner's click, lets
Outlook's process take the foreground (``allow_outlook``); after it, DocRepo brings
the window forward itself, onto the monitor the pointer is on (``to_front``, through
``docrepo.foreground``). Neither is ever raised: a refusal is kept for the
troubleshooting report. ``try_out`` is ``python -m docrepo outlook-try`` (decision
879), for the corporate computer: a blank draft brought forward and measured, then,
only on its own yes on the command line, a reply in the reading pane popped out
and sent.

Since release 5.127 (the cold-eyes plan's decisions 488 to 495) it reads today's appointments from the default calendar
for Today's Meetings (``todays_appointments``): only their subject, start, end, location, whether all day, busy status,
meeting status, sensitivity and whether recurring, never attendees, the organizer or the body. It never starts Outlook
to do it, and writes nothing to the calendar itself; a meeting request it opens (``new_invite``, release 5.252) reaches it
only when the owner sends or saves it in Outlook. ``try_calendar`` is ``python -m docrepo calendar-try`` (release 5.224, the
calendar agendas plan's decision 979), for the corporate computer: the next 14 days read the same way, a day at a time and
then all at once (``read_range``), each twice, for its counts and times only.

Since release 5.251 (the design workspace's ``docs/mods/group-c-2026-12-03-plan.md``, decisions 1139 to 1145) it hears the
default Inbox's ``ItemAdd`` (``watch_inbox``), and only the default Inbox, reading each new email's kind, conversation
index, time received and place and nothing else, as the Inbox try-out reads them (``inbox_since``); ``docrepo.reply_watch``
decides which replies get their task's category, through ``mark_filed``.

Since release 5.262 (the design workspace's ``docs/mods/email-intake-plan.md``, release A, decisions 1189 to 1193) it finds
a folder of the default mailbox by its path under the mailbox (``folder_at``, from ``mailbox_root``), and reads any folder's
newest items as the Inbox is read (``items_since``: each one's kind and time, and each email's conversation index and
place, nothing else), for ``python -m docrepo email-intake --try`` (``docrepo/intake_try.py``), run by hand on the corporate
computer, which copies each email whole to the scratch file (``save_whole``, Outlook's half of ``copy_whole``) and reads it,
keeping counts, times and sizes only.

Each field is read on its own, so a field Outlook refuses (its security guard
can refuse the sender, the recipients or the body) leaves only that field out.
Every problem is logged and kept for the troubleshooting report
(``docrepo/diagnose.py``) as a step and an error code, never as email content.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
from collections import Counter, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from time import perf_counter, sleep
from typing import TYPE_CHECKING

from docrepo import foreground, recipients
from docrepo.layer0 import Part
from docrepo.save import Attachment, EmailItem, FileRow

if TYPE_CHECKING:
    from docrepo.meeting_log import Meeting
    from docrepo.meetings import Appointment
    from docrepo.model import Model
    from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

OL_MAIL = 43  # olMail: a mail item, not a meeting request or a report
OL_MAIL_ITEM, OL_EMBEDDED_ITEM, OL_DISCARD = 0, 5, 1  # CreateItem's olMailItem, an attached Outlook item, Close without saving
OL_MSG = 3  # olMSG: SaveAs as an Outlook .msg file
OL_BY_VALUE = 1  # an attached file, not a link or an embedded item
PR_ATTACHMENT_HIDDEN = "http://schemas.microsoft.com/mapi/proptag/0x7FFE000B"
PR_ATTACH_CONTENT_ID = "http://schemas.microsoft.com/mapi/proptag/0x3712001F"  # how the HTML body shows a picture (cid:)
#: An email's Message-ID, In-Reply-To and References, its transport headers, and its conversation index tracking flag,
#: through PropertyAccessor (the knowledge base's stage K8, release 5.101).
PR_INTERNET_MESSAGE_ID = "http://schemas.microsoft.com/mapi/proptag/0x1035001F"
PR_IN_REPLY_TO_ID = "http://schemas.microsoft.com/mapi/proptag/0x1042001F"
PR_INTERNET_REFERENCES = "http://schemas.microsoft.com/mapi/proptag/0x1039001F"
PR_TRANSPORT_MESSAGE_HEADERS = "http://schemas.microsoft.com/mapi/proptag/0x007D001F"
PR_CONVERSATION_INDEX_TRACKING = "http://schemas.microsoft.com/mapi/proptag/0x3016000B"
PR_CONVERSATION_INDEX = "http://schemas.microsoft.com/mapi/proptag/0x00710102"  # binary: written only on a new T-mail with none
OUTLOOK_WINDOW_CLASS = "rctrl_renwnd32"  # the class of Outlook's main window

#: The well-known COM error codes, in words, for messages and the troubleshooting report.
HRESULTS = {
    0x80004004: "operation aborted (often Outlook's security guard refusing access)",
    0x80004005: "unspecified failure",
    0x800401E3: "Outlook isn't registered as running (GetActiveObject can't see it)",
    0x800401F3: "classic Outlook isn't installed (no Outlook.Application)",
    0x80080005: "server execution failed (often DocRepo and Outlook running at different privilege levels)",
    0x80010001: "call rejected by Outlook (it was busy, such as with a dialog open)",
    0x8001010A: "Outlook is busy (a dialog or prompt is open)",
    0x80070005: "access denied",
    0x80020009: "Outlook raised an error",
    0x800706BA: "Outlook isn't reachable (the RPC server is unavailable)",
    0x80040154: "Outlook's COM class isn't registered",
}


class OutlookError(Exception):
    """Outlook isn't there, or didn't give DocRepo the email. ``step`` and ``detail`` are for the troubleshooting report."""

    def __init__(self, message: str, step: str = "", detail: str = "") -> None:
        super().__init__(message)
        self.step = step
        self.detail = detail


class NotChecked(OutlookError):
    """A draft DocRepo didn't send, because who it goes to wasn't the same, or couldn't be read, on the very item about to
    be sent (release 5.325, decision 1592). Outlook refused nothing: its words are DocRepo's own, whole sentences."""


@dataclass(frozen=True)
class Problem:
    """One thing Outlook refused or failed at, as the troubleshooting report shows it."""

    at: str
    step: str
    detail: str


#: This session's Outlook problems, newest last, for the troubleshooting report.
PROBLEMS: deque[Problem] = deque(maxlen=20)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def describe(error: BaseException) -> str:
    """An exception in words safe to share: its kind, its COM error code and Outlook's own message, with any email
    address taken out. Never the email's content."""
    args = getattr(error, "args", ())
    code = args[0] if args and isinstance(args[0], int) else None
    parts = [type(error).__name__]
    if code is not None:
        code &= 0xFFFFFFFF
        parts.append(f"0x{code:08X}" + (f" ({HRESULTS[code]})" if code in HRESULTS else ""))
    # pywintypes.com_error: (hresult, text, excepinfo, argerror); excepinfo's third item is the source's own description.
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) >= 3:
        inner = args[2]
        scode = inner[5] if len(inner) > 5 and isinstance(inner[5], int) else None
        if inner[2]:
            parts.append(f"Outlook says: {str(inner[2]).strip()[:200]}")
        if scode is not None and (scode & 0xFFFFFFFF) != code:
            s = scode & 0xFFFFFFFF
            parts.append(f"inner code 0x{s:08X}" + (f" ({HRESULTS[s]})" if s in HRESULTS else ""))
    elif len(args) >= 2 and isinstance(args[1], str):
        parts.append(args[1][:200])
    elif code is None and str(error):
        parts.append(str(error)[:200])
    return _EMAIL.sub("<email address>", parts[0] + (": " + "; ".join(parts[1:]) if parts[1:] else ""))


def record_problem(step: str, error: BaseException) -> str:
    """Log a problem and keep it for the troubleshooting report. Returns its description."""
    detail = describe(error)
    PROBLEMS.append(Problem(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), step, detail))
    log.warning("Outlook: %s failed: %s", step, detail)
    return detail


def outlook_window_open() -> bool:
    """Whether Outlook's main window is open, found by its window class without asking Outlook anything."""
    if os.name != "nt":
        return False
    return bool(ctypes.windll.user32.FindWindowW(OUTLOOK_WINDOW_CLASS, None))


def connect(quiet: bool = False) -> tuple[object, str]:
    """The running Outlook, and how it was found. GetActiveObject first; Office registers itself late, so when that
    fails but Outlook's window is open, Dispatch joins the running Outlook (it never starts one: the window check
    comes first). ``quiet`` (today's meetings, read every few minutes, release 5.127): Outlook simply not running isn't
    kept as a problem."""
    try:
        import pythoncom  # noqa: F401 - pywin32's COM support; importing it starts COM on this thread
        import win32com.client
    except ImportError as e:
        raise OutlookError("pywin32 isn't installed, so DocRepo can't talk to Outlook.", "loading pywin32", describe(e)) from e
    try:
        return win32com.client.GetActiveObject("Outlook.Application"), "GetActiveObject"
    except Exception as e:  # noqa: BLE001 - COM raises its own errors
        first = describe(e) if quiet else record_problem("finding Outlook (GetActiveObject)", e)
    if not outlook_window_open():
        raise OutlookError("Outlook isn't open. Open classic Outlook, select the email, and try again.", "finding Outlook", first)
    try:
        return win32com.client.Dispatch("Outlook.Application"), "Dispatch"
    except Exception as e:  # noqa: BLE001
        detail = record_problem("joining Outlook (Dispatch)", e)
        raise OutlookError(f"DocRepo couldn't reach Outlook ({detail}). Settings → Troubleshooting report collects the details.",
                           "joining Outlook", detail) from e


def _when(value: object) -> str:
    try:
        return datetime(value.year, value.month, value.day, value.hour, value.minute).strftime("%Y-%m-%d %H:%M")  # type: ignore[attr-defined]
    except (AttributeError, ValueError, TypeError):
        return ""


def is_hidden(attachment: object) -> bool:
    """Whether Outlook hides the attachment from the email's list of attachments, as it does pictures in the body."""
    try:
        return bool(attachment.PropertyAccessor.GetProperty(PR_ATTACHMENT_HIDDEN))  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - the property is often simply missing
        return False


def attachment_content_id(attachment: object) -> str:
    """The attachment's content ID, which a picture in the HTML body points to as cid:<ID>; "" when it has none."""
    try:
        value = attachment.PropertyAccessor.GetProperty(PR_ATTACH_CONTENT_ID)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - the property is missing on ordinary attachments
        return ""
    return value.strip() if isinstance(value, str) else ""


def attachment_size(attachment: object) -> int:
    try:
        return int(attachment.Size)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return 0


def read_field(item: object, name: str, refused: list[str]) -> object:
    """One property of an Outlook item, or None when Outlook refuses it; ``refused`` gains the field's name."""
    try:
        return getattr(item, name)
    except Exception as e:  # noqa: BLE001 - COM raises its own errors, and the security guard refuses with them
        record_problem(f"reading the email's {name}", e)
        refused.append(name)
        return None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def email_from_item(item: object) -> EmailItem:
    """An Outlook mail item as DocRepo's EmailItem. Saving it later calls Outlook's SaveAs and SaveAsFile.
    A field Outlook refuses is left empty and named in ``refused``.

    Every attached file is read with its size, content ID and hidden flag, and the HTML body too, so email layer 0
    (``docrepo/layer0.py``) can tell attachments from pictures in the body and find the body's links. Embedded items,
    such as an attached email, are left out."""
    i = item  # the COM object; attributes are Outlook's
    refused: list[str] = []
    attachments = []
    found = read_field(i, "Attachments", refused)
    try:
        for n in range(1, (found.Count if found is not None else 0) + 1):  # type: ignore[attr-defined]
            a = found.Item(n)  # type: ignore[attr-defined]
            if a.Type == OL_BY_VALUE:
                attachments.append(Attachment(a.FileName, lambda path, a=a: a.SaveAsFile(str(path)), size=attachment_size(a),
                                              content_id=attachment_content_id(a), hidden=is_hidden(a)))
    except Exception as e:  # noqa: BLE001
        record_problem("reading the email's attachments", e)
        refused.append("Attachments")
    sent = read_field(i, "SentOn", [])  # a received email's SentOn; a draft has only ReceivedTime or neither
    body = read_field(i, "Body", refused)
    html = read_field(i, "HTMLBody", refused)
    entry_id, store_id = where_kept(i)
    return EmailItem(
        subject=_text(read_field(i, "Subject", refused)) or "(no subject)",
        sender=_text(read_field(i, "SenderName", refused)),
        sent=_when(sent) or _when(read_field(i, "ReceivedTime", [])),
        to=_text(read_field(i, "To", refused)),
        body=body.replace("\r\n", "\n").strip() if isinstance(body, str) else "",
        attachments=attachments,
        save_msg=lambda path: i.SaveAs(str(path), OL_MSG),  # type: ignore[attr-defined]
        refused=tuple(refused),
        html=html if isinstance(html, str) else "",
        entry_id=entry_id,
        store_id=store_id,
        **item_identifiers(i)[0],
    )


def _prop(item: object, tag: str) -> object:
    return item.PropertyAccessor.GetProperty(tag)  # type: ignore[attr-defined]


def item_identifiers(item: object) -> tuple[dict[str, object], dict[str, str]]:
    """An Outlook item's identifiers, as ``EmailItem`` holds them (release 5.101), and how each was got, for the
    troubleshooting report: "field", "PropertyAccessor", "transport headers", or "refused" or "none". Each is read on its
    own, and a refusal leaves only that one out; the guard doesn't cover the conversation's fields."""
    from docrepo import conversations, msg

    out: dict[str, object] = {}
    how: dict[str, str] = {}
    for name, field_name in (("conversation_index", "ConversationIndex"), ("conversation_id", "ConversationID"),
                             ("conversation_topic", "ConversationTopic")):
        try:
            value = getattr(item, field_name)
        except AttributeError:  # an item that has no such field: nothing to say
            out[name], how[name] = "", "none"
            continue
        except Exception as e:  # noqa: BLE001 - COM raises its own errors
            record_problem(f"reading the email's {field_name}", e)
            out[name], how[name] = "", "refused"
            continue
        text = value.strip() if isinstance(value, str) else ""
        out[name] = conversations.clean_hex(text) if name != "conversation_topic" else text
        how[name] = "field" if out[name] else "none"
    try:
        out["conversation_tracking"] = bool(_prop(item, PR_CONVERSATION_INDEX_TRACKING))
        how["conversation_tracking"] = "PropertyAccessor"
    except Exception:  # noqa: BLE001 - often simply not set
        out["conversation_tracking"], how["conversation_tracking"] = None, "none"
    headers: tuple[str, str, str] | None = None
    for n, (name, tag) in enumerate((("message_id", PR_INTERNET_MESSAGE_ID), ("in_reply_to", PR_IN_REPLY_TO_ID),
                                     ("refs", PR_INTERNET_REFERENCES))):
        try:
            value = _prop(item, tag)
            text = " ".join(value.split()) if isinstance(value, str) else ""
        except Exception:  # noqa: BLE001 - missing on many emails, or refused
            text = ""
        if text:
            out[name], how[name] = text, "PropertyAccessor"
            continue
        if headers is None:
            try:
                raw = _prop(item, PR_TRANSPORT_MESSAGE_HEADERS)
                headers = msg.header_ids(raw if isinstance(raw, str) else "")
            except Exception:  # noqa: BLE001 - a sent or draft email has no transport headers
                headers = ("", "", "")
        out[name] = headers[n]
        how[name] = "transport headers" if headers[n] else "none"
    return out, how


def where_kept(item: object) -> tuple[str, str]:
    """Where Outlook keeps an item: its EntryID and its folder's StoreID ("" for one Outlook won't give). The security
    guard doesn't cover them (release 5.33)."""
    out = []
    for read in (lambda: item.EntryID, lambda: item.Parent.StoreID):  # type: ignore[attr-defined]
        try:
            value = read()
        except Exception:  # noqa: BLE001
            value = ""
        out.append(value if isinstance(value, str) else "")
    return out[0], out[1]


#: DocRepo's one file for the email Outlook copies whole for Add selected Outlook email (release 5.33.1), in the data
#: root's System folder. Outlook replaces it each time.
COPY_FILE = Path("System") / "outlook-email.msg"


def copy_path(fs: SafeFS, data_root: Path) -> Path | None:
    """Where Outlook writes the email it copies whole, checked as inside the data root; None if it can't be."""
    try:
        target = fs.checked_path(data_root / COPY_FILE)
        fs.makedirs(target.parent)
        return target
    except OSError:
        return None


#: ``save_whole``'s steps in Outlook, as ``email-intake --try`` names the one a refusal came at (release 5.262).
COPY_STEPS = ("making a new email", "attaching the email to it", "saving that attachment as .msg")


def save_whole(app: object, item: object, scratch: Path, steps: list[str] | None = None) -> None:
    """Outlook's half of ``copy_whole`` (release 5.33.1; split out unchanged in release 5.262): the email attached to a new
    email that's never saved or sent, and that attachment saved at ``scratch`` (Attachment.SaveAsFile, which the guard
    allows). The new email is closed without saving. ``steps``, when given, gains each of ``COPY_STEPS`` as it starts, so a
    refusal can be told by the step it came at."""
    def at(n: int) -> None:
        if steps is not None:
            steps.append(COPY_STEPS[n])

    at(0)
    draft = app.CreateItem(OL_MAIL_ITEM)  # type: ignore[attr-defined]
    try:
        at(1)
        attached = draft.Attachments.Add(item, OL_EMBEDDED_ITEM)
        at(2)
        attached.SaveAsFile(str(scratch))
    finally:
        try:
            draft.Close(OL_DISCARD)
        except Exception:  # noqa: BLE001, S110 - never saved, so nothing is left behind either way
            pass


def copy_whole(app: object, item: object, scratch: Path) -> EmailItem:
    """The email, whole, as Outlook's own .msg copy (release 5.33.1): saved at ``scratch`` by Outlook (``save_whole``),
    then read without Outlook. ``scratch`` is DocRepo's one file for this, which Outlook replaces each time."""
    from docrepo import msg

    save_whole(app, item, scratch)
    email = msg.read(scratch.read_bytes())
    email.entry_id, email.store_id = where_kept(item)
    return email


def read_draft(item: object, scratch: Path | None) -> EmailItem | None:
    """A draft read back as Outlook holds it now (release 5.300, RQ8 (a), after a separate review; since release 5.325,
    decision 1592, any draft Log progress is to send, read at Enter): copied whole as Log progress copies any draft
    (``copy_whole``), for its recipients as Outlook resolved them. None when there's no item or scratch file, or Outlook won't copy it (kept for the troubleshooting report, never raised)."""
    if item is None or scratch is None:
        return None
    try:
        app, _how = connect()
        return copy_whole(app, item, scratch)
    except Exception as e:  # noqa: BLE001 - COM or the .msg reader: the caller says who it goes to couldn't be read
        record_problem("reading a draft back from Outlook (copied whole)", e)
        return None


# ---- Outlook's windows to the front (release 5.198, the design workspace's docs/mods/fixes-2026-11-20-plan.md, decisions 875 and 876) ----
def allow_outlook(step: str) -> None:
    """Just before Outlook shows a window (decision 875): DocRepo holds the foreground after the owner's click and Outlook
    doesn't, so Windows would refuse Outlook's own request to come forward. DocRepo lets Outlook's process take it
    (``AllowSetForegroundWindow``, its id from Outlook's window). Nothing offscreen; a refusal is kept for the
    troubleshooting report, never raised."""
    desk = foreground.desktop()
    if desk is None:
        return
    try:
        foreground.allow_window(OUTLOOK_WINDOW_CLASS, desk)
    except Exception as e:  # noqa: BLE001 - ctypes or Windows: the window may still come forward by DocRepo's own call after
        record_problem(f"letting Outlook come to the front ({step})", e)


def to_front(window: Callable[[], object], step: str, move: bool = True) -> foreground.Brought | None:
    """Just after Outlook shows a window (decisions 875 and 876): its handle found (``foreground.window_of``), then brought
    forward by DocRepo itself, and, with ``move``, onto the work area of the monitor the pointer is on when it opened on
    another. ``window`` gives the Inspector or Explorer; it's only asked for on Windows' own desktop. What happened, or
    None offscreen or when a step failed, which is kept for the troubleshooting report, never raised."""
    desk = foreground.desktop()
    if desk is None:
        return None
    try:
        hwnd, how = foreground.window_of(window(), OUTLOOK_WINDOW_CLASS, desk)
        if not hwnd:
            raise foreground.ForegroundError("Outlook's window has no handle DocRepo could find (IOleWindow, then its caption)")
        brought = foreground.bring_forward(hwnd, desk, desk.cursor_work_area() if move else None)
        if not brought.in_front:
            raise foreground.ForegroundError("Windows kept another window in front (SetForegroundWindow, then AttachThreadInput)")
    except Exception as e:  # noqa: BLE001 - COM, ctypes or Windows: the window is open either way
        record_problem(f"bringing Outlook's window to the front ({step})", e)
        return None
    log.info("Outlook: %s in front (%s; its window by %s%s%s)", step, brought.how, how, ", restored" if brought.restored else "",
             ", moved onto the pointer's monitor" if brought.moved else "")
    return brought


# ---- T-mails (the knowledge base's stage K8, release B, as release 5.105) ----
@dataclass(frozen=True)
class Opened:
    """A T-mail Outlook opened: its whole conversation index as hex ("" when Outlook gave none), and how DocRepo got it.
    A new email's: "made" (Outlook gave one at once), "saved" (once saved to Drafts) or "written" (DocRepo gave it one,
    KB decision 39). A reply's route to the original: "place" (where Outlook keeps it) or "msg" (its saved .msg).
    A new email's draft place (EntryID, StoreID) too, once it's saved to Drafts: where Outlook's guard refuses DocRepo's
    index (release 5.141), DocRepo knows the email by its draft until it's sent."""

    index: str
    how: str
    entry_id: str = ""
    store_id: str = ""


def index_of(item: object) -> str:
    """An item's conversation index as hex: its ConversationIndex field, else the property itself. "" for none."""
    from docrepo import conversations

    try:
        found = conversations.clean_hex(getattr(item, "ConversationIndex", ""))
    except Exception:  # noqa: BLE001 - COM raises its own errors
        found = ""
    if conversations.key(found):
        return found
    try:
        return conversations.clean_hex(_prop(item, PR_CONVERSATION_INDEX))
    except Exception:  # noqa: BLE001 - not there yet
        return found


def _close_unsaved(item: object) -> None:
    try:
        item.Close(OL_DISCARD)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001, S110 - never saved, so nothing is left behind either way
        pass


def give_index(item: object, now: datetime) -> str:
    """Write a new conversation's index on an email that has none (KB decision 39), with the conversation index tracking
    flag on so Outlook's ConversationID is the same GUID, and read it back. Returns the index the email now has."""
    from docrepo import conversations

    written = conversations.new_index(now)
    accessor = item.PropertyAccessor  # type: ignore[attr-defined]
    accessor.SetProperty(PR_CONVERSATION_INDEX, accessor.StringToBinary(written))
    try:
        accessor.SetProperty(PR_CONVERSATION_INDEX_TRACKING, True)
    except Exception as e:  # noqa: BLE001 - the index is what counts; the flag only makes Outlook's ID agree with it
        record_problem("setting the new email's conversation index tracking flag", e)
    back = index_of(item)
    return back if conversations.key(back) else written


def new_t_mail(now: datetime) -> Opened:
    """Make a new email and open it for the owner (New T-mail, KB decisions 35, 36 and 39): empty, no subject and no To,
    tagged only by its conversation index. Outlook gives a new email none when it's made (check C1), so DocRepo saves it
    to Drafts, as AutoSave would, and reads it then; if it still has none, DocRepo writes one. Never sent."""
    from docrepo import conversations

    app, _how = connect()
    try:
        item = app.CreateItem(OL_MAIL_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("making a new email (CreateItem)", e)
        raise OutlookError(f"Outlook didn't make a new email ({detail}).", "making a new email", detail) from e
    index, how = index_of(item), "made"
    if not conversations.key(index):
        try:
            item.Save()
            index, how = index_of(item), "saved"
        except Exception as e:  # noqa: BLE001 - then DocRepo gives it one
            record_problem("saving the new email to Drafts", e)
    if not conversations.key(index):
        try:
            index, how = give_index(item, now), "written"
        except Exception as e:  # noqa: BLE001 - it's still opened, untagged, and the owner is told
            record_problem("giving the new email a conversation index", e)
            index, how = "", "none"
    allow_outlook("New T-mail")
    try:
        item.Display()
    except Exception as e:  # noqa: BLE001
        detail = record_problem("opening the new email (Display)", e)
        if how != "saved":
            _close_unsaved(item)
        raise OutlookError(f"Outlook didn't open the new email ({detail}).", "opening the new email", detail) from e
    to_front(lambda: item.GetInspector, "New T-mail")
    entry_id, store_id = where_kept(item) if how != "made" else ("", "")  # saved to Drafts: its place there (release 5.141)
    log.info("Outlook: opened a new T-mail, its conversation index %s", how)
    return Opened(index if conversations.key(index) else "", how, entry_id, store_id)


# ---- A new email and a meeting invite from the Execution wheel (release 5.252, the group C plan's decisions 1148 to 1151) ----
OL_APPOINTMENT_ITEM = 1  # CreateItem's olAppointmentItem: a new appointment
OL_MEETING = 1  # MeetingStatus olMeeting: the appointment made a meeting request, with attendees to invite


def plain_email() -> None:
    """A new email for no task (decision 1148): made, shown and brought forward, with nothing written on it, never saved,
    given no conversation index and kept nowhere, so it isn't a T-mail. A ``Display`` Outlook refuses closes it unsaved.
    It never starts Outlook, and DocRepo never sends it."""
    app, _how = connect()
    try:
        item = app.CreateItem(OL_MAIL_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("making a new email (CreateItem)", e)
        raise OutlookError(f"Outlook didn't make a new email ({detail}).", "making a new email", detail) from e
    allow_outlook("New email")
    try:
        item.Display()
    except Exception as e:  # noqa: BLE001
        detail = record_problem("opening the new email (Display)", e)
        _close_unsaved(item)
        raise OutlookError(f"Outlook didn't open the new email ({detail}).", "opening the new email", detail) from e
    to_front(lambda: item.GetInspector, "New email")
    log.info("Outlook: opened a new email, for no task")


def filled_email(subject: str, words: str) -> str:
    """A new email with its Subject and words filled, for no task (release 5.294, the design workspace's
    ``docs/mods/reports-handover-plan.md``, decision 1446: a progress report that isn't one task's): made, its Subject
    written, shown, and the words put before what Outlook wrote, its signature, as Ask for an update's are
    (``put_words_first``). Nothing else is written on it; it's never saved, given no conversation index and kept nowhere,
    so it isn't a T-mail. Returns how the words went in, or "" when Outlook took none, for the owner to paste. A
    ``Display`` Outlook refuses closes it unsaved. It never starts Outlook, and this never sends it."""
    app, _how = connect()
    try:
        item = app.CreateItem(OL_MAIL_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("making a new email (CreateItem)", e)
        raise OutlookError(f"Outlook didn't make a new email ({detail}).", "making a new email", detail) from e
    try:
        item.Subject = subject
    except Exception as e:  # noqa: BLE001 - the owner fills it in
        record_problem("filling the new email's Subject", e)
    allow_outlook("New email")
    try:
        item.Display()
    except Exception as e:  # noqa: BLE001
        detail = record_problem("opening the new email (Display)", e)
        _close_unsaved(item)
        raise OutlookError(f"Outlook didn't open the new email ({detail}).", "opening the new email", detail) from e
    placed = put_words_first(item, words)
    to_front(lambda: item.GetInspector, "New email")
    log.info("Outlook: opened a new email with its words, for no task, the words %s", f"in by the {placed}" if placed else "not in")
    return placed


def new_invite(subject: str) -> None:
    """A new Outlook meeting request for the owner to fill in and send (decisions 1149 and 1151): an appointment made a
    meeting (``MeetingStatus``, Microsoft's own way), its subject the task's title, or none for no task. DocRepo writes
    those two fields, in memory before it's shown, and nothing else: no body, no attendees, no time or place, which are
    Outlook's own. It never saves, sends or reads it back, and never starts Outlook; a ``Display`` Outlook refuses closes it
    unsaved. What reaches Drafts, the calendar or Sent Items afterwards is Outlook's doing, at the owner's Send or Save or
    Outlook's AutoSave. A field Outlook won't take is kept for the troubleshooting report, and the owner fills it in."""
    app, _how = connect()
    try:
        item = app.CreateItem(OL_APPOINTMENT_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("making a new meeting (CreateItem)", e)
        raise OutlookError(f"Outlook didn't make a new meeting ({detail}).", "making a new meeting", detail) from e
    try:
        item.MeetingStatus = OL_MEETING
        if subject:
            item.Subject = subject
    except Exception as e:  # noqa: BLE001 - it opens anyway, for the owner to fill in
        record_problem("filling the new meeting's status and subject", e)
    allow_outlook("Meeting invite")
    try:
        item.Display()
    except Exception as e:  # noqa: BLE001
        detail = record_problem("opening the new meeting (Display)", e)
        _close_unsaved(item)
        raise OutlookError(f"Outlook didn't open the new meeting invite ({detail}).", "opening the new meeting", detail) from e
    to_front(lambda: item.GetInspector, "Meeting invite")
    log.info("Outlook: opened a new meeting invite, %s", "its subject the task's title" if subject else "for no task")


# ---- Ask for an update (release 5.125, the cold-eyes plan's decisions 481 to 487) ----
OL_FORMAT_PLAIN = 1  # olFormatPlain: a plain-text email
_WORD_SECTION = re.compile(r"<div\b[^>]*\bclass=\"?WordSection1\"?[^>]*>", re.IGNORECASE)
_BODY_TAG = re.compile(r"<body\b[^>]*>", re.IGNORECASE)


@dataclass(frozen=True)
class AskOpened:
    """An ask Outlook opened: the T-mail (its conversation index and how it was had), whether To was filled, and how the
    words went in before the signature: "editor" (through Word, the email's editor), "html", "text", or "" when they
    couldn't be, for the owner to paste; since release 5.299 whether Cc was filled; since release 5.300 (RQ5) the names of
    the files attached and of those Outlook refused; since
    release 5.311 whether the words went in with their formatting (``formatted``: False too for words given none)."""

    opened: Opened
    to_filled: bool
    words: str
    cc_filled: bool = False
    attached: tuple[str, ...] = ()
    not_attached: tuple[str, ...] = ()
    formatted: bool = False


def words_first_html(html: str, words: str) -> str:
    """An HTML body with the words put first, a paragraph a line in Outlook's own paragraph style, before what was there
    (``html_first``)."""
    from html import escape

    return html_first(html, "".join(f"<p class=MsoNormal>{escape(line) if line else '&nbsp;'}</p>" for line in words.split("\n")))


def html_first(html: str, first: str) -> str:
    """An HTML body with DocRepo's own HTML ``first`` put before what was there (the signature): just inside Word's section
    when there is one, else just inside the body. ``email-try`` puts formatted words in here too (release 5.310)."""
    at = _WORD_SECTION.search(html) or _BODY_TAG.search(html)
    return html[:at.end()] + first + html[at.end():] if at else first + html


def put_words_first(item: object, words: str) -> str:
    """Put the words before what Outlook wrote in a new email it's showing, its signature (decision 483): through Word,
    the email's editor, at the very start; else into the HTML body, or the text of a plain-text email. Returns how, or ""
    when nothing worked; each failure is kept for the troubleshooting report. Either way the email is only changed, never
    sent."""
    try:
        doc = item.GetInspector.WordEditor  # type: ignore[attr-defined]
        doc.Range(0, 0).InsertBefore(words.replace("\n", "\r") + "\r")
        return "editor"
    except Exception as e:  # noqa: BLE001 - COM raises its own errors; the body is next
        record_problem("putting the words in through the editor (WordEditor)", e)
    try:
        if item.BodyFormat == OL_FORMAT_PLAIN:  # type: ignore[attr-defined]
            item.Body = words.replace("\n", "\r\n") + "\r\n" + (item.Body or "")  # type: ignore[attr-defined]
            return "text"
        item.HTMLBody = words_first_html(item.HTMLBody or "", words)  # type: ignore[attr-defined]
        return "html"
    except Exception as e:  # noqa: BLE001 - the email stays open, for the owner to paste the words
        record_problem("putting the words in the body (HTMLBody)", e)
    return ""


#: The ways formatted words go into a new email, tried in this order (release 5.311, decision 1500); the plain words
#: (``put_words_first``) are always last. To have Word's editor try first, swap these two.
FORMATTED_ROUTES = ("HTMLBody", "InsertFile")


def words_page(fs: SafeFS, data_root: Path) -> Callable[[str], Path]:
    """What ``InsertFile`` needs: a writer of formatted words as the one HTML file DocRepo keeps for Word to read
    (``SafeFS.write_words_page``), in the data root's ``System`` folder, replaced each time."""
    from docrepo.safe_fs import WORDS_PAGE

    return lambda html: fs.write_words_page(data_root.joinpath(*WORDS_PAGE), html_page(html))


def html_page(html: str) -> str:
    """Formatted words as a page of their own."""
    return f'<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"></head><body>{html}</body></html>\n'


def _through_html_body(item: object, html: str, _page: Callable[[str], Path] | None) -> None:
    """Formatted words through ``HTMLBody``, just inside the body, before the signature (``html_first``). What Outlook wrote
    is read first and kept whole; when it can't be read as a page with a body, nothing is written, since writing would put
    the words in the signature's place."""
    before = item.HTMLBody or ""  # type: ignore[attr-defined]
    if not _BODY_TAG.search(before):
        raise ValueError("the new email's HTML had no body to put the words in")
    item.HTMLBody = html_first(before, html)  # type: ignore[attr-defined]


def _through_file(item: object, html: str, page: Callable[[str], Path] | None) -> None:
    """Formatted words as a small HTML file Word, the email's editor, puts in at the very start (``InsertFile``)."""
    if page is None:
        raise ValueError("no place was given for the words' file")
    path = page(html)
    try:
        item.GetInspector.WordEditor.Range(0, 0).InsertFile(str(path))  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001 - Word names the file it couldn't put in, and its path has the owner's name in it
        raise OutlookError(describe(e).replace(str(path), "<the words' file>")) from None


_FORMATTED = {"HTMLBody": _through_html_body, "InsertFile": _through_file}


def put_formatted_first(item: object, html: str, plain: str, page: Callable[[str], Path] | None = None) -> tuple[str, bool]:
    """Put formatted words before what Outlook wrote in a new email it's showing, its signature (release 5.311, decision
    1500): by each of ``FORMATTED_ROUTES`` in turn, then as ``plain`` words (``put_words_first``). ``html`` is
    ``mail_words.outlook_html``'s, never anything else; ``page`` writes the file ``InsertFile`` reads (``words_page``). A
    plain-text email, the owner's own default, stays one: it takes the plain words. Returns how the words went in
    ("html", "editor", "text", or "" when nothing worked) and whether with their formatting; each failure is kept for the
    troubleshooting report. The email is only changed, never sent."""
    try:
        is_plain = item.BodyFormat == OL_FORMAT_PLAIN  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - only a detail: each way says for itself
        is_plain = False
    for name in () if is_plain else FORMATTED_ROUTES:
        try:
            _FORMATTED[name](item, html, page)
            return ("html" if name == "HTMLBody" else "editor"), True
        except Exception as e:  # noqa: BLE001 - COM raises its own errors; the next way is tried
            record_problem(f"putting the formatted words in ({name})", e)
    return put_words_first(item, plain), False


def ask_t_mail(now: datetime, to: Sequence[str], subject: str, words: str, what: str = "Ask for an update",
               cc: Sequence[str] = (), attach: Sequence[Path] = (), html: str = "",
               page: Callable[[str], Path] | None = None) -> AskOpened:
    """Ask for an update: a new email with To, Subject and the words filled in, opened for the owner to change and send
    (decisions 482 to 486). Outlook writes the owner's signature when it shows a new email, so DocRepo shows it first and
    then puts the words before what Outlook wrote. Then it's tagged by its conversation as New T-mail's is: the index
    Outlook gives, else the one it has once saved to Drafts, else one DocRepo writes (KB decision 39). Filling To,
    Subject and the body only writes fields; DocRepo reads no address, and this sends nothing.

    Since release 5.294 (decision 1446) a progress report on one task comes this way too, with no To and ``what`` its
    name for the log and the foreground: Subject and words only. Since release 5.299 (decision 1456) a meeting's summary
    email comes this way from the email window, ``cc`` filled with ``To`` (in the same try), both People's addresses;
    with no ``cc``, Cc is never written.

    Since release 5.300 (a request from a meeting's follow-up, RQ5 and RQ9, decision 1469, a rule change in the owner's
    words: "DocRepo may attach the files I tick") each path in ``attach`` is attached, by value, after Subject, To and Cc and
    before ``Display()``, so the signature still lands below the words: each in its own try, one Outlook refuses kept for the
    troubleshooting report and named in ``not_attached``. The paths are the files the owner ticked in the request window,
    each absolute and there; Outlook reads them, DocRepo reads nothing of them. With none, ``Attachments`` isn't touched.

    Since release 5.311 (decision 1500) ``html`` is a meeting email's words with their formatting (``mail_words``), put in
    by ``put_formatted_first``, and ``words`` the same words plain, for when it won't go in; ``page`` is ``words_page``'s.
    With no ``html``, as for every other email, the words go in as they always have."""
    from docrepo import conversations

    app, _how = connect()
    try:
        item = app.CreateItem(OL_MAIL_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("making a new email (CreateItem)", e)
        raise OutlookError(f"Outlook didn't make a new email ({detail}).", "making a new email", detail) from e
    to_filled = cc_filled = False
    try:
        item.Subject = subject
        if to:
            item.To = "; ".join(to)
            to_filled = True
        if cc:
            item.CC = "; ".join(cc)
            cc_filled = True
    except Exception as e:  # noqa: BLE001 - the owner fills what's missing
        record_problem("filling the new email's To, Cc and Subject", e)
    attached: list[str] = []
    refused: list[str] = []
    for path in attach:  # before Display, so the signature lands below the words (RQ5)
        try:
            item.Attachments.Add(str(path), OL_BY_VALUE)  # type: ignore[attr-defined]
            attached.append(Path(path).name)
        except Exception as e:  # noqa: BLE001 - COM: the window says which didn't attach, for the owner to add in Outlook
            record_problem("attaching a file to the new email", e)
            refused.append(Path(path).name)
    allow_outlook(what)
    try:
        item.Display()
    except Exception as e:  # noqa: BLE001
        detail = record_problem("opening the new email (Display)", e)
        _close_unsaved(item)
        raise OutlookError(f"Outlook didn't open the new email ({detail}).", "opening the new email", detail) from e
    placed, formatted = put_formatted_first(item, html, words, page) if html else (put_words_first(item, words), False)
    index, how = index_of(item), "made"
    if not conversations.key(index):
        try:
            item.Save()
            index, how = index_of(item), "saved"
        except Exception as e:  # noqa: BLE001 - then DocRepo gives it one
            record_problem("saving the new email to Drafts", e)
    if not conversations.key(index):
        try:
            index, how = give_index(item, now), "written"
        except Exception as e:  # noqa: BLE001 - it's still open, untagged, and the owner is told
            record_problem("giving the new email a conversation index", e)
            index, how = "", "none"
    to_front(lambda: item.GetInspector, what)  # after the words and the save: the owner lands in the finished email
    log.info("Outlook: opened %s, To %s, Cc %s, the words %s, its conversation index %s%s", what,
             "filled" if to_filled else "empty", "filled" if cc_filled else "empty", f"in by the {placed}{', formatted' if formatted else ''}" if placed else "not in",
             how, f", {len(attached)} files attached, {len(refused)} refused" if attach else "")
    entry_id, store_id = where_kept(item) if how != "made" else ("", "")  # its place in Drafts (release 5.141)
    return AskOpened(Opened(index if conversations.key(index) else "", how, entry_id, store_id), to_filled, placed, cc_filled,
                     tuple(attached), tuple(refused), formatted)


def reply_all(entry_id: str, store_id: str, saved: Path | None) -> Opened:
    """Reply all to a captured email and open the reply for the owner (KB decisions 37 and 38): found by its place in
    Outlook (EntryID and StoreID, kept since release 5.93), else from its saved .msg, which Outlook opens without changing
    it (C4 showed the reply keeps the conversation that way). The reply is Outlook's own, in the same conversation. Never
    sent."""
    app, _how = connect()
    session = app.Session  # type: ignore[attr-defined]
    original, route = None, ""
    if entry_id:
        try:
            original = session.GetItemFromID(entry_id, store_id) if store_id else session.GetItemFromID(entry_id)
            route = "place"
        except Exception as e:  # noqa: BLE001 - moved to another mailbox or deleted: the .msg route is next
            record_problem("finding the email in Outlook (GetItemFromID)", e)
    if original is None and saved is not None and saved.is_file():
        try:
            original, route = session.OpenSharedItem(str(saved)), "msg"
        except Exception as e:  # noqa: BLE001
            detail = record_problem("opening the saved email (OpenSharedItem)", e)
            raise OutlookError(f"Outlook couldn't open the saved email ({detail}).", "opening the saved email", detail) from e
    if original is None:
        raise OutlookError("DocRepo couldn't find the email in Outlook, and its saved .msg isn't there.", "finding the email", "no place, no .msg")
    reply = None
    try:
        reply = original.ReplyAll()  # type: ignore[attr-defined]
        index = index_of(reply)
        allow_outlook("Reply all")
        reply.Display()
    except Exception as e:  # noqa: BLE001
        if reply is not None:
            _close_unsaved(reply)
        detail = record_problem("making the reply (ReplyAll)", e)
        raise OutlookError(f"Outlook didn't make the reply ({detail}).", "making the reply", detail) from e
    finally:
        if route == "msg":
            _close_unsaved(original)  # the saved .msg, opened only to reply to it: closed without saving, so it's unchanged
    to_front(lambda: reply.GetInspector, "Reply all")
    log.info("Outlook: opened a Reply all T-mail, the original found by its %s", "place in Outlook" if route == "place" else "saved .msg")
    return Opened(index, route)


# ---- T-mails captured when sent (K8's release C, as release 5.123) ----
OL_FOLDER_DRAFTS = 16  # olFolderDrafts
#: How many drafts ``in_drafts`` looks at, the last changed first: the one it's asked about was being written minutes ago.
DRAFTS_LOOKED_AT = 500
OL_FOLDER_SENT_MAIL = 5  # olFolderSentMail: the default Sent Items folder


@dataclass(frozen=True)
class SentCopy:
    """An email in Sent Items, as the watch and the sweep see it before anything else is read: its whole conversation
    index (hex), where Outlook keeps it, and (release 5.141) its subject and when it was sent, which the guard allows,
    for a new T-mail Outlook wouldn't let DocRepo tag. Neither is ever logged."""

    index: str
    entry_id: str
    store_id: str
    subject: str = ""
    sent: datetime | None = None


def _subject(item: object) -> str:
    try:
        value = item.Subject  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - COM raises its own errors
        return ""
    return value if isinstance(value, str) else ""


def sent_items(app: object) -> object:
    """Outlook's default Sent Items folder."""
    return app.Session.GetDefaultFolder(OL_FOLDER_SENT_MAIL)  # type: ignore[attr-defined]


def _sent_on(item: object) -> datetime | None:
    try:
        v = item.SentOn  # type: ignore[attr-defined]
        return datetime(v.year, v.month, v.day, v.hour, v.minute, v.second)
    except Exception:  # noqa: BLE001 - COM, or a value that isn't a time
        return None


def sent_since(folder: object, since: datetime, limit: int) -> list[SentCopy]:
    """The emails in Sent Items sent since ``since``, newest first, at most ``limit``: each one's conversation index and
    place only. Nothing else of them is read."""
    items = folder.Items  # type: ignore[attr-defined]
    items.Sort("[SentOn]", True)
    out: list[SentCopy] = []
    item, seen = items.GetFirst(), 0
    while item is not None and seen < limit:
        seen += 1
        if getattr(item, "Class", None) == OL_MAIL:
            when = _sent_on(item)
            if when is not None and when < since - timedelta(minutes=5):  # Outlook's clock and DocRepo's may differ a little
                break
            out.append(SentCopy(index_of(item), *where_kept(item), _subject(item), when))
        item = items.GetNext()
    return out


# ---- the Inbox's conversation indexes (release 5.207, the knowledge base's decision 79) ----
OL_FOLDER_INBOX = 6  # olFolderInbox: the default Inbox
#: The only things read from an email in the Inbox, besides its kind (``Class``): its conversation index, when it was
#: received, and its place.
INBOX_FIELDS = ("ConversationIndex", "ReceivedTime", "EntryID", "StoreID")


@dataclass(frozen=True)
class InboxEmail:
    """An email in the default Inbox, as the try-out reads it: its whole conversation index (hex, "" for none), when it
    was received (None when Outlook didn't say), and where Outlook keeps it. Never its subject, sender, recipients or
    body, and never logged."""

    index: str
    received: datetime | None
    entry_id: str
    store_id: str


def inbox(app: object) -> object:
    """Outlook's default Inbox (the owner's limit of 2026-12-02: never another folder, nor the Inbox's subfolders)."""
    return app.Session.GetDefaultFolder(OL_FOLDER_INBOX)  # type: ignore[attr-defined]


def _inbox_field(item: object, name: str, refused: dict[str, str], whose: str = "an Inbox email's") -> object:
    """One field of an Inbox email; None when Outlook refused it, the first refusal of each field kept in ``refused``.
    ``whose`` words the problem's step (release 5.262: "an email's" for ``items_since``, which reads any folder)."""
    try:
        return item.Parent.StoreID if name == "StoreID" else getattr(item, name)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001 - COM raises its own errors
        if name not in refused:
            refused[name] = record_problem(f"reading {whose} {name}", e)
        return None


def _time_field(item: object, name: str, refused: dict[str, str], whose: str = "an Inbox email's") -> datetime | None:
    """An email's time field (``ReceivedTime`` or ``SentOn``), as the local time Outlook gives; None when Outlook refused it
    or didn't say."""
    raw = _inbox_field(item, name, refused, whose)
    try:
        return datetime(raw.year, raw.month, raw.day, raw.hour, raw.minute, raw.second) if raw is not None else None  # type: ignore[attr-defined]
    except (AttributeError, TypeError, ValueError):
        return None


def _received(item: object, refused: dict[str, str]) -> datetime | None:
    """When an Inbox email was received, as the local time Outlook gives; None when Outlook refused it or didn't say."""
    return _time_field(item, "ReceivedTime", refused)


def _inbox_email(item: object, refused: dict[str, str], received: datetime | None) -> InboxEmail:
    """One Inbox email's conversation index and place, with when it was received (read already, by ``_received``): the
    rest of ``INBOX_FIELDS``, and nothing else of it. The try-out (``inbox_since``) and the replies' watch (release 5.251,
    ``watch_inbox``) read an email this one way. A field Outlook refuses is left empty."""
    from docrepo import conversations

    index = _inbox_field(item, "ConversationIndex", refused)
    entry, store = _inbox_field(item, "EntryID", refused), _inbox_field(item, "StoreID", refused)
    return InboxEmail(conversations.clean_hex(index) if index is not None else "", received,
                      entry if isinstance(entry, str) else "", store if isinstance(store, str) else "")


def inbox_since(folder: object, since: datetime | None, limit: int, refused: dict[str, str] | None = None) -> list[InboxEmail]:
    """The emails in the Inbox received since ``since`` (or any, with None), newest first, at most ``limit`` items looked
    at: each one's conversation index, time received and place only (``INBOX_FIELDS``), as ``sent_since`` reads Sent
    Items. What isn't an email is skipped. A field Outlook refuses is left empty, and its first refusal kept in
    ``refused`` as a code. Nothing is opened, changed or kept."""
    refused = {} if refused is None else refused
    items = folder.Items  # type: ignore[attr-defined]
    items.Sort("[ReceivedTime]", True)
    out: list[InboxEmail] = []
    item, seen = items.GetFirst(), 0
    while item is not None and seen < limit:
        seen += 1
        if getattr(item, "Class", None) == OL_MAIL:
            when = _received(item, refused)
            if since is not None and when is not None and when < since:
                break
            out.append(_inbox_email(item, refused, when))
        item = items.GetNext()
    return out


class _InboxHandler:
    """pywin32's handler for the default Inbox's ``ItemAdd`` (release 5.251, the design workspace's
    ``docs/mods/group-c-2026-12-03-plan.md``, decision 1141). It reads only the new email's kind, conversation index, time
    received and place (``INBOX_FIELDS``), never its subject, sender, recipients, body or attachments, and hands them on;
    the work is done after the event has returned (``on_new``, set by ``watch_inbox``). It never raises into Outlook."""

    on_new = None  # set on the class watch_inbox makes

    def OnItemAdd(self, item: object) -> None:  # noqa: N802 - Outlook's event name
        try:
            if getattr(item, "Class", None) != OL_MAIL:
                return
            refused: dict[str, str] = {}
            email = _inbox_email(item, refused, _received(item, refused))
            if self.on_new is not None:
                self.on_new(email)
        except Exception as e:  # noqa: BLE001 - an event must never raise into Outlook
            record_problem("reading an email that arrived in the Inbox", e)


def watch_inbox(app: object, on_new) -> object:
    """Listen for emails arriving in the default Inbox, and only it: never another folder, nor the Inbox's subfolders
    (release 5.251, decision 1141). Returns the watch, which must be kept for the events to keep coming; its ``close``
    lets the Inbox go. ``on_new`` gets each one's ``InboxEmail``, inside the event: it should only schedule the work."""
    import win32com.client

    handler = type("InboxHandler", (_InboxHandler,), {"on_new": staticmethod(on_new)})
    return win32com.client.WithEvents(inbox(app).Items, handler)


# ---- the intake's folders (release 5.262, the design workspace's docs/mods/email-intake-plan.md, release A, decisions 1189 to 1193) ----
#: The times ``items_since`` sorts by and stops at: when an email was received (the Inbox and the owner's own folders), or
#: when it was sent (Sent Items).
TIME_FIELDS = ("ReceivedTime", "SentOn")
#: What ``items_since`` reads of an email besides its kind (``Class``) and its time: its conversation index and its place.
FOLDER_FIELDS = ("ConversationIndex", "EntryID", "StoreID")


@dataclass(frozen=True)
class FolderEmail:
    """An email in a folder, as ``items_since`` reads it: its whole conversation index (hex, "" for none), its time (None
    when Outlook didn't say), where Outlook keeps it, and the item itself, for Outlook to copy whole (``save_whole``).
    Never its subject, sender, recipients or body, and never logged."""

    index: str
    when: datetime | None
    entry_id: str
    store_id: str
    item: object = field(default=None, compare=False, repr=False)


def mailbox_root(app: object) -> object:
    """The default mailbox's top folder, which Outlook's folder pane shows the Inbox under: the default Inbox's ``Parent``."""
    return inbox(app).Parent  # type: ignore[attr-defined]


def folder_names(path: str) -> list[str]:
    """A folder's path as the owner types it (``Inbox\\Vendors``, ``Projects/Alpha``): its names, ``\\`` or ``/`` between them."""
    return [name.strip() for name in re.split(r"[\\/]", path) if name.strip()]


def _subfolder(folder: object, name: str) -> object | None:
    """The folder's subfolder of that name, any case: ``Folders(name)`` first, then each subfolder's name; None when none is."""
    folders = folder.Folders  # type: ignore[attr-defined]
    try:
        return folders.Item(name)
    except Exception:  # noqa: BLE001, S110 - COM raises its own error for a name it doesn't have; looked for by each name below
        pass
    wanted = name.casefold()
    for n in range(1, folders.Count + 1):
        sub = folders.Item(n)
        if isinstance(sub.Name, str) and sub.Name.casefold() == wanted:
            return sub
    return None


def folder_at(app: object, path: str) -> object | None:
    """The default mailbox's folder at ``path``, by its names under the mailbox as Outlook's folder pane shows them
    (decision 1189: ``Inbox\\Vendors``, ``Projects\\Alpha``; ``\\`` or ``/`` between them), each matched in any case. None
    when a name isn't found, or the path names none. Nothing is opened or changed."""
    names = folder_names(path)
    if not names:
        return None
    folder = mailbox_root(app)
    for name in names:
        folder = _subfolder(folder, name)
        if folder is None:
            return None
    return folder


def items_since(folder: object, time_field: str, since: datetime | None, limit: int, refused: dict[str, str] | None = None,
                other: Counter | None = None) -> list[FolderEmail]:
    """The emails in ``folder`` since ``since`` (or any, with None), newest first by ``time_field`` (``TIME_FIELDS``), at
    most ``limit`` items looked at (release 5.262, decisions 1192 and 1193), as ``inbox_since`` reads the Inbox: of each
    item only its kind (``Class``) and that time, and of each email its conversation index and place too
    (``FOLDER_FIELDS``), with the item itself for Outlook to copy whole. The walk ends at the first item older than
    ``since``. What isn't an email is counted in ``other`` by its class, and nothing more is read of it. A field Outlook
    refuses is left empty, its first refusal kept in ``refused`` as a code. Nothing is opened, changed or kept."""
    from docrepo import conversations

    if time_field not in TIME_FIELDS:
        raise ValueError(f"items_since sorts by {' or '.join(TIME_FIELDS)}, not {time_field}")
    refused = {} if refused is None else refused
    whose = "an email's"
    items = folder.Items  # type: ignore[attr-defined]
    items.Sort(f"[{time_field}]", True)
    out: list[FolderEmail] = []
    item, seen = items.GetFirst(), 0
    while item is not None and seen < limit:
        seen += 1
        kind = _inbox_field(item, "Class", refused, whose)
        when = _time_field(item, time_field, refused, whose)
        if since is not None and when is not None and when < since:
            break
        if kind == OL_MAIL:
            index = _inbox_field(item, "ConversationIndex", refused, whose)
            entry, store = _inbox_field(item, "EntryID", refused, whose), _inbox_field(item, "StoreID", refused, whose)
            out.append(FolderEmail(conversations.clean_hex(index) if index is not None else "", when,
                                   entry if isinstance(entry, str) else "", store if isinstance(store, str) else "", item))
        elif other is not None:
            other[kind if isinstance(kind, int) else None] += 1
        item = items.GetNext()
    return out


# ---- the intake's walk (release 5.265, the email intake's release B, decisions 1192, 1193 and 1234) ----
def items_before(folder: object, time_field: str, before: datetime | None) -> object:
    """A folder's items received (or sent) before ``before``'s next minute, newest first by ``time_field``, as
    ``Items.Restrict`` gives them (decision 1234): its filter is a time alone, in Windows' own format
    (``restrict_stamp``), as the calendar's is, so a slice of the intake goes straight to where the last one stopped. With
    None, every item. Nothing is opened, changed or kept."""
    if time_field not in TIME_FIELDS:
        raise ValueError(f"items_before sorts by {' or '.join(TIME_FIELDS)}, not {time_field}")
    items = folder.Items  # type: ignore[attr-defined]
    if before is not None:
        bound = before.replace(second=0, microsecond=0) + timedelta(minutes=1)
        items = items.Restrict(f"[{time_field}] < '{restrict_stamp(bound)}'")
    items.Sort(f"[{time_field}]", True)
    return items


def read_folder_item(item: object, time_field: str, refused: dict[str, str],
                     stop: datetime | None = None) -> tuple[object, datetime | None, FolderEmail | None]:
    """An item of a folder as the intake reads it (decisions 1190 and 1193): its kind (``Class``) and time, and, for an
    email, its conversation index and place (``FOLDER_FIELDS``) with the item, as ``items_since`` reads each. Never its
    subject, sender, recipients or body. An item older than ``stop`` is read no further than its kind and time."""
    from docrepo import conversations

    whose = "an email's"
    kind = _inbox_field(item, "Class", refused, whose)
    when = _time_field(item, time_field, refused, whose)
    if kind != OL_MAIL or (stop is not None and when is not None and when < stop):
        return kind, when, None
    index = _inbox_field(item, "ConversationIndex", refused, whose)
    entry, store = _inbox_field(item, "EntryID", refused, whose), _inbox_field(item, "StoreID", refused, whose)
    return kind, when, FolderEmail(conversations.clean_hex(index) if index is not None else "", when,
                                   entry if isinstance(entry, str) else "", store if isinstance(store, str) else "", item)


def item_time(item: object, time_field: str, refused: dict[str, str]) -> datetime | None:
    """An item's time received or sent alone, as ``read_folder_item`` reads it: where the intake's next slice starts, when
    a slice stops before the item (call 1234)."""
    return _time_field(item, time_field, refused, "an email's")


def item_at(app: object, entry_id: str, store_id: str) -> object:
    """The item Outlook keeps at this place (its EntryID and its store's ID), as Open in Outlook finds one; raises what
    Outlook raises when it isn't there (``NOT_FOUND`` among its codes when it was moved or deleted). Nothing is opened."""
    session = app.Session  # type: ignore[attr-defined]
    return session.GetItemFromID(entry_id, store_id) if store_id else session.GetItemFromID(entry_id)


def folder_path(folder: object) -> str | None:
    """A folder's whole path as Outlook has it (``FolderPath``), or None when it won't say. Compared only, never kept or
    logged (release 5.331): whether an email found again by its place is still in a folder the intake pulls."""
    try:
        path = folder.FolderPath  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - COM raises its own errors
        return None
    return path.casefold() if isinstance(path, str) and path else None


def item_folder_path(item: object) -> str | None:
    """The path of the folder an item is in now (its ``Parent``'s), or None when Outlook won't say (release 5.331)."""
    try:
        return folder_path(item.Parent)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - COM raises its own errors
        return None


def not_found(error: BaseException) -> bool:
    """Whether Outlook said the item isn't where its place said (``NOT_FOUND``): moved to another folder, or deleted."""
    return NOT_FOUND in _codes(error)


def copy_sent(app: object, copy: SentCopy, scratch: Path | None) -> EmailItem:
    """A T-mail's sent copy, whole (``copy_whole``), found again by its place; read field by field when it can't be
    copied. Called only for an email whose index matched a waiting T-mail."""
    session = app.Session  # type: ignore[attr-defined]
    try:
        item = session.GetItemFromID(copy.entry_id, copy.store_id) if copy.store_id else session.GetItemFromID(copy.entry_id)
    except Exception as e:  # noqa: BLE001
        detail = record_problem("finding the sent T-mail (GetItemFromID)", e)
        raise OutlookError(f"Outlook didn't give DocRepo the sent T-mail ({detail}).", "finding the sent T-mail", detail) from e
    if scratch is not None:
        try:
            return copy_whole(app, item, scratch)
        except Exception as e:  # noqa: BLE001 - read it field by field instead
            record_problem("copying the sent T-mail whole (attached to a new email, never saved)", e)
    try:
        email = email_from_item(item)
    except Exception as e:  # noqa: BLE001
        detail = record_problem("reading the sent T-mail", e)
        raise OutlookError(f"Outlook didn't give DocRepo the sent T-mail ({detail}).", "reading the sent T-mail", detail) from e
    email.entry_id, email.store_id = copy.entry_id, copy.store_id
    return email


class _SentHandler:
    """pywin32's handler for Sent Items' ``ItemAdd``. It reads only the new email's index and place, and hands them on;
    the work is done after the event has returned (``on_sent``, set by ``watch_sent``)."""

    on_sent = None  # set on the class watch_sent makes

    def OnItemAdd(self, item: object) -> None:  # noqa: N802 - Outlook's event name
        try:
            if getattr(item, "Class", None) != OL_MAIL:
                return
            copy = SentCopy(index_of(item), *where_kept(item), _subject(item), _sent_on(item))
        except Exception as e:  # noqa: BLE001 - an event must never raise into Outlook
            record_problem("reading an email that arrived in Sent Items", e)
            return
        if self.on_sent is not None:
            self.on_sent(copy)


def watch_sent(app: object, on_sent) -> object:
    """Listen for emails arriving in Sent Items (decision 43). Returns the watch, which must be kept for the events to
    keep coming. ``on_sent`` gets each one's ``SentCopy``, inside the event: it should only schedule the work."""
    import win32com.client

    handler = type("SentHandler", (_SentHandler,), {"on_sent": staticmethod(on_sent)})
    return win32com.client.WithEvents(sent_items(app).Items, handler)


def show_email(entry_id: str, store_id: str) -> bool:
    """Open a captured email in Outlook, in its own window, found by its place (EntryID and StoreID, kept since release
    5.93): a conversation page's Open in Outlook (release 5.122, the email section plan's decision 460). It only shows the
    email; nothing in it changes. False when Outlook can't find it there (moved to another mailbox, deleted, or captured
    before its place was kept), for the caller to open its saved .msg instead."""
    if not entry_id:
        return False
    app, _how = connect()
    session = app.Session  # type: ignore[attr-defined]
    try:
        item = session.GetItemFromID(entry_id, store_id) if store_id else session.GetItemFromID(entry_id)
    except Exception as e:  # noqa: BLE001 - COM raises its own errors; the .msg is next
        record_problem("finding the email in Outlook (GetItemFromID)", e)
        return False
    allow_outlook("Open in Outlook")
    try:
        item.Display()  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("showing the email (Display)", e)
        raise OutlookError(f"Outlook found the email but didn't show it ({detail}).", "showing the email", detail) from e
    to_front(lambda: item.GetInspector, "Open in Outlook")  # type: ignore[attr-defined]
    log.info("Outlook: showed a captured email, found by its place")
    return True


# ---- A new T-mail known by its draft (release 5.141, the design workspace's docs/mods/email-progress-plan.md, decision 582) ----
#: MAPI_E_NOT_FOUND: the item isn't where its EntryID said, because it was sent (it moved) or deleted.
NOT_FOUND = 0x8004010F


def _codes(error: BaseException) -> set[int]:
    """A COM error's code and its inner code, as unsigned numbers."""
    args = getattr(error, "args", ())
    out = {args[0] & 0xFFFFFFFF} if args and isinstance(args[0], int) else set()
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) > 5 and isinstance(args[2][5], int):
        out.add(args[2][5] & 0xFFFFFFFF)
    return out


@dataclass(frozen=True)
class DraftState:
    """A new T-mail's draft, looked at again: still a draft (its subject and its conversation index, both of which the
    guard allows), or gone (sent, waiting in the Outbox, or deleted)."""

    gone: bool
    subject: str = ""
    index: str = ""


def in_drafts(app: object, entry_id: str, store_id: str) -> bool:
    """Whether a draft is still in its mailbox's Drafts folder (release 5.325, decision 1593): a send heard and then
    refused or stopped leaves it there. Only EntryIDs in Drafts are read. The email isn't fetched by its place, which could
    open it in the Outbox and stop its send (decision 751). Raises when Outlook can't say."""
    session = app.Session  # type: ignore[attr-defined]
    try:
        folder = session.GetStoreFromID(store_id).GetDefaultFolder(OL_FOLDER_DRAFTS)
    except Exception:  # noqa: BLE001 - no such store any more, or one with no Drafts: the default mailbox's
        folder = session.GetDefaultFolder(OL_FOLDER_DRAFTS)
    items = folder.Items
    items.Sort("[LastModificationTime]", True)
    item, seen = items.GetFirst(), 0
    while item is not None and seen < DRAFTS_LOOKED_AT:
        if where_kept(item)[0] == entry_id:
            return True
        item, seen = items.GetNext(), seen + 1
    return False


def draft_state(app: object, entry_id: str, store_id: str) -> DraftState:
    """Find a new T-mail's draft by its place and read only its subject and index. Gone when Outlook can't find it there
    any more or it's been sent or handed to the Outbox. Any other failure (Outlook busy, closed) is raised, so the watch
    tries again later rather than taking a draft for gone."""
    session = app.Session  # type: ignore[attr-defined]
    try:
        item = session.GetItemFromID(entry_id, store_id) if store_id else session.GetItemFromID(entry_id)
    except Exception as e:  # noqa: BLE001 - COM raises its own errors
        if NOT_FOUND in _codes(e):
            return DraftState(True)
        raise
    subject, index = _subject(item), index_of(item)
    try:
        sent = bool(item.Sent) or bool(item.Submitted)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - a draft can't say: it's still one
        sent = False
    return DraftState(sent, subject, index)


@dataclass(frozen=True)
class SendSeen:
    """An email Outlook is sending, as its ``ItemSend`` event shows it, while it's still the draft: its EntryID (a saved
    draft's, which is how a new T-mail is known), its subject and its conversation index, if it has one yet."""

    entry_id: str
    subject: str
    index: str


class _SendHandler:
    """pywin32's handler for Outlook's ``ItemSend``. It reads only the email's EntryID, subject and index and hands them
    on; it never cancels a send, and the work is done after the event has returned (``on_send``, set by
    ``watch_send``)."""

    on_send = None  # set on the class watch_send makes

    def OnItemSend(self, item: object, cancel: object = None) -> None:  # noqa: N802 - Outlook's event name
        try:
            if getattr(item, "Class", None) != OL_MAIL:
                return
            seen = SendSeen(where_kept(item)[0], _subject(item), index_of(item))
        except Exception as e:  # noqa: BLE001 - an event must never raise into Outlook
            record_problem("reading an email being sent (ItemSend)", e)
            return
        if self.on_send is not None:
            self.on_send(seen)


def watch_send(app: object, on_send) -> object:
    """Listen for Outlook sending an email (``ItemSend``, which Outlook raises for its Send button and for a program's
    send alike). Returns the watch, to be kept for the events to keep coming. ``on_send`` gets each ``SendSeen`` inside
    the event: it should only schedule the work."""
    import win32com.client

    handler = type("SendHandler", (_SendHandler,), {"on_send": staticmethod(on_send)})
    return win32com.client.WithEvents(app, handler)


# ---- Log progress (release 5.139, the design workspace's docs/mods/email-progress-plan.md, decisions 584 and 590) ----
OL_INSPECTOR_CLASS = 35  # olInspector: a window of its own, such as a draft
OL_EXPLORER_CLASS = 34  # olExplorer: Outlook's main window


@dataclass
class FrontDraft:
    """The email the owner is writing, in front when the Log progress hotkey was pressed (decision 584): the item itself,
    kept for the send or to bring it back to the front; whether it's an inline reply in the reading pane, which a program
    can't send there (since release 5.198 it's popped out first, decision 878); and what DocRepo could read of it. ``copy``
    is the email read from its copy without Outlook, for To and what it answers, or None when it couldn't be copied.
    ``popped_out`` and ``window`` are the pop-out's: whether Outlook was asked to show the reply in its own window, and
    that window (its Inspector), once found, for ``show_draft``. ``shown`` (release 5.325, decision 1592) is who it goes to
    as the owner last saw it, and ``scratch`` where it's copied to be read again: ``send_draft`` sends only an item that
    still goes to the same people."""

    item: object
    inline: bool
    subject: str
    index: str
    entry_id: str
    store_id: str
    copy: EmailItem | None
    popped_out: bool = False
    window: object | None = None
    shown: recipients.Held = recipients.UNREAD
    scratch: Path | None = None


def _front_item(app: object) -> tuple[object | None, bool]:
    """The draft in Outlook's active window: a draft's own window (``ActiveInspector``) or the reading pane's inline reply
    (``ActiveInlineResponse``, empty when none is showing). (None, False) when neither is a mail being written."""
    try:
        window = app.ActiveWindow()  # type: ignore[attr-defined]
        kind = getattr(window, "Class", None)
    except Exception:  # noqa: BLE001 - no Outlook window has the focus
        window, kind = None, None
    candidates: list[tuple[object, bool]] = []
    if kind == OL_INSPECTOR_CLASS:
        candidates.append((lambda: window.CurrentItem, False))  # type: ignore[union-attr]
    if kind in (OL_EXPLORER_CLASS, None):
        candidates.append((lambda: app.ActiveExplorer().ActiveInlineResponse, True))  # type: ignore[attr-defined]
    if kind is None:
        candidates.append((lambda: app.ActiveInspector().CurrentItem, False))  # type: ignore[attr-defined]
    for read, inline in candidates:
        try:
            item = read()
        except Exception:  # noqa: BLE001, S112 - no such window, or no item in it: the next place is looked at
            continue
        if item is not None and getattr(item, "Class", None) == OL_MAIL and not getattr(item, "Sent", False):
            return item, inline
    return None, False


def front_draft(scratch: Path | None) -> FrontDraft | None:
    """The email being written in Outlook's active window, for Log progress (decision 584): None when Outlook isn't open
    or no email is being written there. A draft never saved is saved to Drafts first, as Outlook's AutoSave would, so it
    has a place; its subject and conversation index are read (the guard allows both), and with ``scratch`` it's copied
    whole and read without Outlook, for its To and what it answers (the guard refuses To itself). Nothing is sent."""
    if not outlook_window_open():
        return None
    app, _how = connect()
    item, inline = _front_item(app)
    if item is None:
        return None
    entry_id, store_id = where_kept(item)
    if not entry_id:
        try:
            item.Save()  # type: ignore[attr-defined]
            entry_id, store_id = where_kept(item)
        except Exception as e:  # noqa: BLE001 - it's still the owner's draft; only its place is missing
            record_problem("saving the draft for Log progress", e)
    copy = None
    if scratch is not None:
        try:
            copy = copy_whole(app, item, scratch)
        except Exception as e:  # noqa: BLE001 - To is then typed by the owner
            record_problem("copying the draft whole for Log progress (attached to a new email, never saved)", e)
    log.info("Outlook: a draft for Log progress, %s, its index %s, copied %s", "inline" if inline else "in its own window",
             "yes" if index_of(item) else "none", "yes" if copy else "no")
    return FrontDraft(item, inline, _subject(item), index_of(item), entry_id, store_id, copy, shown=recipients.of(copy), scratch=scratch)


def look_again(draft: FrontDraft) -> None:
    """The draft's subject, conversation index and place read again at Enter, just before it's logged (release 5.325, the
    design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decision 1593): the owner may have typed another
    subject in Outlook since the window opened, and the sent copy is known by its subject when nothing else says. Read as
    ``front_draft`` reads them, nothing written; one Outlook won't give stays as it was."""
    try:
        subject = draft.item.Subject  # type: ignore[attr-defined]
        if isinstance(subject, str):
            draft.subject = subject
    except Exception:  # noqa: BLE001, S110 - COM: what the window opened with
        pass
    draft.index = index_of(draft.item) or draft.index
    entry_id, store_id = where_kept(draft.item)
    if entry_id:
        draft.entry_id, draft.store_id = entry_id, store_id or draft.store_id


# ---- a meeting in front, for Log progress (release 5.345, the design workspace's docs/mods/log-invite-plan.md) ----
OL_APPOINTMENT = 26  # olAppointment: an appointment, or a meeting being written or received
OL_MEETING_REQUEST = 53  # olMeetingRequest: a received request, not yet the calendar's own item
OL_NOT_A_MEETING, OL_MEETING_RECEIVED = 0, 3  # MeetingStatus olNonMeeting and olMeetingReceived
REQUEST_CLASS = "ipm.schedule.meeting.request"  # an answer or a cancellation has another
#: What DocRepo reads of a meeting (decisions 1761, 1778 and 1779), and nothing else: never who it's to or from, or its words.
MEETING_FIELDS = ("Subject", "Start", "End", "AllDayEvent", "Location")
NOBODY_INVITED = "Log progress didn't open: this appointment has nobody invited yet. Invite someone in it, then press the hotkey again."
MEETING_CANCELLED = "Log progress didn't open: this meeting has been cancelled."


class NotToLog(OutlookError):
    """A meeting in front that Log progress doesn't open on (decision 1761): its words say why, on one line."""


@dataclass
class Invite:
    """The meeting in its own window in front when Log progress's hotkey was pressed (decision 1761): what was read of it, the
    item, and its window, kept to read it again at Enter and to bring it back to the front. It's never handed to
    anything that takes an email (1762). ``received`` (1779) is one the owner was sent; ``request`` its request in the
    Inbox, when that's what was open."""

    meeting: Meeting
    item: object | None
    window: object
    received: bool = False
    request: object | None = None


def _quiet(item: object, name: str) -> object:
    """One of a meeting's fields, or None when Outlook won't give it."""
    try:
        return getattr(item, name)
    except Exception:  # noqa: BLE001 - COM raises its own errors; the field is left out
        return None


def _meeting_of(item: object) -> Meeting:
    """What's read of a meeting: ``MEETING_FIELDS``, each on its own. Its times are local, as Outlook gives them."""
    from docrepo.meeting_log import Meeting

    got = {name: _quiet(item, name) for name in MEETING_FIELDS}
    return Meeting(" ".join(_text(got["Subject"]).split()), _minute(got["Start"]), _minute(got["End"]), bool(got["AllDayEvent"]),
                   " ".join(_text(got["Location"]).split()))


def front_invite() -> Invite | None:
    """The meeting invite the owner is writing, or has sent, open in its own window in front (decision 1761), or one they received
    (1779, ``_received_meeting``); None for anything else, the reading pane and a selection in a list among them. Reads its
    subject, time, place and meeting status, and nothing else; saves, copies, sends and writes nothing. Raises ``NotToLog``
    for an appointment with nobody invited, or a cancelled meeting."""
    if not outlook_window_open():
        return None
    app, _how = connect()
    try:
        window = app.ActiveWindow()  # type: ignore[attr-defined]
        if getattr(window, "Class", None) != OL_INSPECTOR_CLASS:
            return None
        item = window.CurrentItem
        kind = getattr(item, "Class", None)
    except Exception:  # noqa: BLE001 - no Outlook window has the focus, or no item in it
        return None
    if kind == OL_MEETING_REQUEST:
        return _received_request(window, item)
    if kind != OL_APPOINTMENT:
        return None
    status = _quiet(item, "MeetingStatus")
    if status == OL_NOT_A_MEETING:
        raise NotToLog(NOBODY_INVITED, "finding the invite", "nobody invited")
    if status in (OL_MEETING_CANCELED, OL_MEETING_RECEIVED_AND_CANCELED):
        raise NotToLog(MEETING_CANCELLED, "finding the invite", "cancelled")
    if status == OL_MEETING_RECEIVED:
        return _found(Invite(_meeting_of(item), item, window, received=True))
    if status != OL_MEETING:
        return None
    return _found(Invite(_meeting_of(item), item, window))


def _found(invite: Invite) -> Invite:
    log.info("Outlook: a meeting for Log progress, %s, its time %s", "received" if invite.received else "being written",
             "read" if invite.meeting.start is not None else "not read")
    return invite


def invite_now(invite: Invite) -> tuple[Meeting | None, str]:
    """The meeting read again at Enter (decision 1764), and what became of it: ("open"); None and "gone" when its window has
    been closed since, by the owner or by sending it, which Outlook doesn't tell; None and "cancelled" when it has been
    cancelled; None and "unread" when Outlook won't give its subject or time now."""
    try:
        invite.window.CurrentItem  # type: ignore[attr-defined]  # noqa: B018 - a closed window refuses
    except Exception:  # noqa: BLE001
        return None, "gone"
    item = invite.item
    if invite.request is not None:
        item = _appointment_in(invite.request)
    if item is not None and _quiet(item, "MeetingStatus") in (OL_MEETING_CANCELED, OL_MEETING_RECEIVED_AND_CANCELED):
        return None, "cancelled"
    if item is None or _quiet(item, "Subject") is None or (invite.meeting.start is not None and _minute(_quiet(item, "Start")) is None):
        return None, "unread"
    return _meeting_of(item), "open"


def show_invite(invite: Invite) -> bool:
    """Bring the invite being written back to the front for the owner to send (decision 1764), as ``show_draft`` brings a
    draft: its own window, never moved. False when Outlook won't. Nothing is saved or sent."""
    try:
        allow_outlook("bringing the invite back")
        invite.window.Activate()  # type: ignore[attr-defined]
        to_front(lambda: invite.window, "bringing the invite back", move=False)
        return True
    except Exception as e:  # noqa: BLE001
        record_problem("bringing the invite to the front", e)
        return False


# ---- a meeting the owner received, as a request in the Inbox (decision 1779) ----
def _appointment_in(request: object) -> object | None:
    """A request's appointment, read without adding it to the calendar: ``GetAssociatedAppointment(False)``, never True."""
    try:
        return request.GetAssociatedAppointment(False)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001 - its subject is still read, and the window says its time wasn't
        record_problem("reading a meeting request's time (GetAssociatedAppointment)", e)
        return None


def _received_request(window: object, request: object) -> Invite | None:
    """A request open in its own window (class 53): None for an answer, a cancellation or any other kind. With no appointment
    to be had, only its subject is known."""
    if _text(_quiet(request, "MessageClass")).strip().casefold() != REQUEST_CLASS:
        return None
    item = _appointment_in(request)
    if item is None:
        from docrepo.meeting_log import Meeting

        return _found(Invite(Meeting(" ".join(_text(_quiet(request, "Subject")).split())), None, window, received=True, request=request))
    if _quiet(item, "MeetingStatus") in (OL_MEETING_CANCELED, OL_MEETING_RECEIVED_AND_CANCELED):
        raise NotToLog(MEETING_CANCELLED, "finding the invite", "cancelled")
    return _found(Invite(_meeting_of(item), item, window, received=True, request=request))


def error_codes(error: BaseException) -> str:
    """A failure in codes only (release 5.325, decision 1593), for the troubleshooting report: the COM codes of the error
    and of what it came from ("0x80004004"), else its kind. Never Outlook's words, which can name someone."""
    seen: list[str] = []
    at: BaseException | None = error
    while at is not None and len(seen) < 4:
        seen += [x for x in (f"0x{c:08X}" for c in sorted(_codes(at))) if x not in seen]
        at = at.__cause__
    return " ".join(seen) or type(error.__cause__ or error).__name__


def _check_recipients(draft: FrontDraft, item: object) -> None:
    """Straight before ``Send``, on the very item about to be sent (release 5.325, decision 1592): it still goes to the
    people the owner was shown (``draft.shown``). A popped-out reply is fetched again by its place, so it can be another
    object than the one read at Enter, holding the draft as it was last stored. Raises ``NotChecked`` when they differ, or
    can't be read when they could be; one the owner was told couldn't be read, and still can't, goes on."""
    now = recipients.of(read_draft(item, draft.scratch))
    if now.same(draft.shown):
        return
    if not now.whole and (draft.shown.whole or now.blank):
        raise NotChecked("DocRepo didn't send it: it couldn't read who it goes to just before sending.", "checking who it goes to", "not read")
    raise NotChecked("DocRepo didn't send it: who it goes to wasn't what the window showed just before sending.", "checking who it goes to", "changed")


def send_draft(draft: FrontDraft, wait: Callable[[float], None] = sleep, say: Callable[[str], None] | None = None,
               kind: int = OL_MAIL) -> None:
    """Send the draft the Log progress window named, on the owner's Enter there (decision 590 A): since release 5.325
    (decision 1583) whoever filled it in, once who it goes to is the same as the window showed (1592). Nothing
    is set on it first (release 5.164, decision 750): its deferred delivery, a local time pywin32 handed Outlook as UTC,
    held it in the Outbox for hours, and the owner's own rule holds mail anyway. A reply in the reading pane, which
    Outlook won't let a program send there, is popped out into its own window and sent from it (``pop_out``, release
    5.198, decision 878). Raises OutlookError when Outlook refuses or the reply won't pop out; the caller then brings the
    draft to the front for the owner to send. Since release 5.325 who it goes to is read once more, on the item about to be
    sent (``_check_recipients``): a different answer raises ``NotChecked``, and nothing is sent. Since release 5.237 (the design workspace's
    ``docs/mods/group-b-2026-12-03-plan.md``, decision 1047) any failure on the way is an OutlookError, kept for the
    troubleshooting report, so the draft always comes back. ``wait`` and ``say`` are the pop-out's (its pause, and each
    step in words, for ``try_out``). Since release 5.345 (decision 1762) it refuses anything but an email; ``kind`` is
    ``invite-try``'s alone, for its one made-up invite to the owner (decision 1633)."""
    if draft.inline:
        try:
            item = pop_out(draft, wait, say)
        except OutlookError:
            raise
        except Exception as e:  # noqa: BLE001 - COM, or pywin32: whatever it was, the draft comes back to the owner
            detail = record_problem("popping the reply out of the reading pane", e)
            raise OutlookError(f"Outlook didn't pop the reply out of the reading pane ({detail}).", "popping the reply out", detail) from e
    else:
        item = draft.item
    if getattr(item, "Class", None) != kind:  # an email, never a meeting or anything else (release 5.345, decision 1762)
        raise OutlookError("DocRepo sends only emails, and this isn't one.", "sending the draft", "not an email")
    _check_recipients(draft, item)  # the last thing before the send, with nothing between
    try:
        item.Send()  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("sending the draft (Send)" + (", popped out of the reading pane" if draft.inline else ""), e)
        raise OutlookError(f"Outlook didn't send it ({detail}).", "sending the draft", detail) from e
    if say is not None:
        say("sent")
    log.info("Outlook: sent a draft for Log progress%s", ", popped out of the reading pane" if draft.inline else "")


#: How long the pop-out waits for the reading pane to let go of the reply (decision 878), and how often it looks.
POP_OUT_SECONDS, POP_OUT_STEP = 2.0, 0.1


def _inline_showing(app: object) -> bool:
    """Whether the reading pane still holds a reply. Not when Outlook can't say: the send decides then."""
    try:
        return app.ActiveExplorer().ActiveInlineResponse is not None  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - COM: no main window, or Outlook busy
        return False


def _window_for(app: object, entry_id: str) -> object | None:
    """The Inspector holding the email with ``entry_id``: the one in front, else any of Outlook's open ones."""
    if not entry_id:
        return None
    windows: list[object] = []
    try:
        windows.append(app.ActiveInspector())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001, S110 - none in front: the list is next
        pass
    try:
        open_ = app.Inspectors  # type: ignore[attr-defined]
        windows += [open_.Item(n) for n in range(1, open_.Count + 1)]
    except Exception:  # noqa: BLE001, S110 - COM
        pass
    for window in windows:
        try:
            if window is not None and where_kept(window.CurrentItem)[0] == entry_id:  # type: ignore[attr-defined]
                return window
        except Exception:  # noqa: BLE001, S112 - a window closing as it's looked at
            continue
    return None


def pop_out(draft: FrontDraft, wait: Callable[[float], None] = sleep, say: Callable[[str], None] | None = None) -> object:
    """A reply in the reading pane moved into a window of its own, and taken afresh, so it can be sent (decision 878):
    Microsoft lists ``Send`` among what can't be used on the item ``ActiveInlineResponse`` gives, but not ``Save`` or
    ``Display``. It's saved (so a fresh copy has its latest words and people; since release 5.325 a save that fails stops
    here, as the older stored draft would go), shown (``Display``, which pops it out), waited for until
    the reading pane holds no reply (at most two seconds, ``wait`` between looks), then found again by its place
    (``GetItemFromID``), else as the new window's email with the same EntryID. Raises OutlookError when a step fails; since
    release 5.237 (decision 1047) joining Outlook and reading its Session are inside the steps' ``try`` too."""
    tell = say or (lambda words: None)
    try:
        app, _how = connect()
    except OutlookError:
        raise
    except Exception as e:  # noqa: BLE001 - COM, or pywin32
        detail = record_problem("joining Outlook to pop the reply out", e)
        raise OutlookError(f"DocRepo couldn't reach Outlook ({detail}).", "popping the reply out", detail) from e
    try:
        draft.item.Save()  # type: ignore[attr-defined]
        tell("saved")
    except Exception as e:  # noqa: BLE001 - what's stored may be older than what's written: never sent
        detail = record_problem("saving the reply before popping it out", e)
        raise OutlookError(f"Outlook couldn't save the reply first, so an older version might have gone ({detail})", "saving the reply", detail) from e
    entry_id, store_id = where_kept(draft.item)
    entry_id, store_id = entry_id or draft.entry_id, store_id or draft.store_id
    try:
        draft.item.Display()  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("popping the reply out of the reading pane (Display)", e)
        raise OutlookError(f"Outlook didn't pop the reply out of the reading pane ({detail}).", "popping the reply out", detail) from e
    draft.popped_out = True
    tell("popped out (Display)")
    looks = round(POP_OUT_SECONDS / POP_OUT_STEP)
    for n in range(looks + 1):
        if not _inline_showing(app):
            tell(f"the reading pane let go of it after {n * POP_OUT_STEP:.1f} s")
            break
        if n == looks:
            draft.window = _window_for(app, entry_id)  # a window it may have after all, for show_draft
            detail = record_problem("popping the reply out of the reading pane", OutlookError(f"still in the reading pane after {POP_OUT_SECONDS:g} s"))
            raise OutlookError("Outlook didn't pop the reply out of the reading pane in time.", "popping the reply out", detail)
        wait(POP_OUT_STEP)
    draft.window = _window_for(app, entry_id)
    fresh = None
    if entry_id:
        try:
            session = app.Session  # type: ignore[attr-defined]
            fresh = session.GetItemFromID(entry_id, store_id) if store_id else session.GetItemFromID(entry_id)
            tell("found again by its place (GetItemFromID)")
        except Exception as e:  # noqa: BLE001 - its new window is next
            record_problem("finding the popped-out reply (GetItemFromID)", e)
    if fresh is None and draft.window is not None:
        try:
            fresh = draft.window.CurrentItem  # type: ignore[attr-defined]
            tell("found again as its new window's email")
        except Exception as e:  # noqa: BLE001
            record_problem("reading the popped-out reply's window", e)
    if fresh is None:
        raise OutlookError("DocRepo couldn't find the reply once it had popped out.", "popping the reply out", "not found again")
    return fresh


def show_draft(draft: FrontDraft) -> bool:
    """Bring the draft back to the front for the owner to send (decision 590 B, or A's fallback): its own window, or
    Outlook's main window for an inline reply; since release 5.198, a reply that popped out (decision 878) in its new
    window. Outlook's process is let take the foreground first, and DocRepo brings the window forward after (decision
    875), never moving it (876: it's where the owner was). False when Outlook won't."""
    try:
        allow_outlook("bringing the draft back")
        if draft.inline and not draft.popped_out:
            app, _how = connect()
            explorer = app.ActiveExplorer()  # type: ignore[attr-defined]
            explorer.Activate()
            to_front(lambda: explorer, "bringing the draft back", move=False)
        else:
            window = draft.window if draft.window is not None else draft.item.GetInspector  # type: ignore[attr-defined]
            window.Activate()
            to_front(lambda: window, "bringing the draft back", move=False)
        return True
    except Exception as e:  # noqa: BLE001
        record_problem("bringing the draft to the front", e)
        return False


# ---- the try-out (release 5.198, decision 879): python -m docrepo outlook-try ----
def _where(desk: foreground.Desktop, hwnd: int) -> str:
    front = "in front" if desk.foreground_window() == hwnd else "behind"
    area = desk.work_area_of(hwnd)
    return f"{front}, {'on the pointer’s monitor' if area is not None and area == desk.cursor_work_area() else 'on another monitor'}"


def try_out(desk: foreground.Desktop, click: Callable[[Callable[[], None]], bool], ask: Callable[[str], str],
            wait: Callable[[float], None], *, scratch: Path | None = None, me: str = "", seconds: float = 3) -> str:
    """``python -m docrepo outlook-try`` (decision 879), run on the corporate computer before decisions 875 to 878 are
    relied on. Two parts, each step with its time:

    1. On a click in the try-out's own window (``click`` runs ``blank`` inside it, as a click in DocRepo's window would),
       a blank new email, addressed to nobody and never saved, is shown as New T-mail shows one: Outlook let take the
       foreground, the email shown, its window found, then whether it's in front and on the pointer's monitor by itself,
       and again once DocRepo has brought it forward. It's closed without saving after ``seconds``.
    2. With a reply open in Outlook's reading pane, it's popped out and sent as Log progress sends one (``send_draft``),
       only when ``ask`` is answered yes on the command line, and never when its copy shows it's to anyone but ``me``
       (the owner's own address, from People). One that isn't sent is brought back for the owner, as Log progress does.

    Measurements only: what it returns names no subject and no address (the question asked shows the subject)."""
    from docrepo import __version__

    began = perf_counter()
    lines = ["# outlook-try", "", f"- DocRepo {__version__}", "", "## 1. A blank draft, as New T-mail opens one", ""]

    def note(words: str) -> None:
        lines.append(f"- {perf_counter() - began:5.2f} s: {words}")

    def blank() -> None:
        try:
            app, how = connect()
            note(f"Outlook found ({how})")
            try:
                foreground.allow_window(OUTLOOK_WINDOW_CLASS, desk)
                note("Outlook let take the foreground (AllowSetForegroundWindow)")
            except foreground.ForegroundError as e:
                note(f"Outlook not let take the foreground: {e}")
            item = app.CreateItem(OL_MAIL_ITEM)  # type: ignore[attr-defined]
            try:
                item.Display()
                note("the blank draft shown (Display)")
                hwnd, found = foreground.window_of(item.GetInspector, OUTLOOK_WINDOW_CLASS, desk)
                note(f"its window found by {found}" if hwnd else "its window not found (IOleWindow, then its caption)")
                if hwnd:
                    wait(0.5)
                    note(f"by itself: {_where(desk, hwnd)}")
                    brought = foreground.bring_forward(hwnd, desk, desk.cursor_work_area())
                    note(f"DocRepo brought it forward: {brought.how}" + (", restored" if brought.restored else "")
                         + (", moved onto the pointer’s monitor" if brought.moved else ""))
                    note(f"after: {_where(desk, hwnd)}")
                wait(seconds)
            finally:
                _close_unsaved(item)
                note("closed without saving")
        except Exception as e:  # noqa: BLE001 - said in the report, as each step is
            note(f"failed: {describe(e)}")

    if not click(blank):
        note("not tried: the try-out's window was closed without its button")
    lines += ["", "## 2. A reply in the reading pane, as Log progress sends one", ""]
    try:
        draft = front_draft(scratch)
    except Exception as e:  # noqa: BLE001 - said in the report
        note(f"Outlook couldn't be asked: {describe(e)}")
        return "\n".join([*lines, ""])
    if draft is None or not draft.inline:
        note("no reply is open in Outlook's reading pane: nothing sent" if draft is None else
             "the email in front is in its own window, not the reading pane: nothing sent")
        return "\n".join([*lines, ""])
    to = [a.casefold() for a in _EMAIL.findall(draft.copy.to)] if draft.copy is not None else []
    note(f"a reply found in the reading pane; copied whole: {'yes' if draft.copy is not None else 'no'}; "
         f"To from its copy: {len(to)} address(es)")
    if to and (not me or any(a != me.casefold() for a in to)):
        note("its To isn't you alone (or People has no address for you): not sent. Write a reply to yourself and run it again")
        return "\n".join([*lines, ""])
    if any(r.kind != "to" and r.address.lower() != me.lower() for r in recipients.of(draft.copy).rows):  # release 5.325
        note("someone else is in its Cc or Bcc: not sent. Write a reply to yourself and run it again")
        return "\n".join([*lines, ""])
    who = "to you alone" if to else "DocRepo couldn't read its To, so check it's to you alone"
    if ask(f"A reply is open in the reading pane, “{draft.subject or '(no subject)'}”, {who}. Pop it out and send it? "
           "Type yes to send it: ").strip().casefold() != "yes":
        note("not sent: the answer wasn't yes")
        return "\n".join([*lines, ""])
    note("yes, on the command line")
    try:
        send_draft(draft, wait, note)
    except OutlookError as e:
        note(f"not sent: {e}")
        note("brought back for you to press Send: " + ("yes" if show_draft(draft) else "no"))
    return "\n".join([*lines, ""])


@dataclass(frozen=True)
class Selected:
    """What's selected in Outlook's main window (release 5.334): its emails, and whether that's one email and nothing else (no
    meeting beside it, nor a conversation's header, whose newest email is the one read)."""

    emails: list[EmailItem]
    alone: bool


def selected_emails(scratch: Path | None = None) -> list[EmailItem]:
    """The emails selected in Outlook's main window. Other kinds of item (meetings, tasks) are left out. With ``scratch``
    (a path in the data root), each is copied whole first (``copy_whole``); one that can't be is read field by field."""
    return selected(scratch).emails


def selected(scratch: Path | None = None) -> Selected:
    """``selected_emails``, and whether the selection is one email alone. It asks Outlook nothing more."""
    outlook, _how = connect()
    step = "opening Outlook's main window (ActiveExplorer)"
    try:
        explorer = outlook.ActiveExplorer()  # type: ignore[attr-defined]
        if explorer is None:
            raise OutlookError("Outlook's main window isn't open. Open it, select the email, and try again.", step, "no explorer")
        step = "reading Outlook's selection"
        selection = explorer.Selection
        step = "reading the selected items"
        items = [selection.Item(n) for n in range(1, selection.Count + 1)]
        step = "reading the selected items' kinds"
        mails = [item for item in items if getattr(item, "Class", None) == OL_MAIL]
    except OutlookError:
        raise
    except Exception as e:  # noqa: BLE001
        detail = record_problem(step, e)
        raise OutlookError(f"Outlook didn't say which email is selected ({detail}). Click the email in Outlook and try again; "
                           "if it keeps failing, Settings → Troubleshooting report collects the details.", step, detail) from e
    alone = len(items) == len(mails) == 1
    if not mails:
        mails = _conversation_mails(selection)  # a conversation's header selected, rather than an email
    if not mails:
        raise OutlookError("No email is selected in Outlook." if not items else "The selected item in Outlook isn't an email.",
                           "reading Outlook's selection", f"{len(items)} selected, none an email")
    emails = []
    for item in mails:
        if scratch is not None:
            try:
                emails.append(copy_whole(outlook, item, scratch))
                continue
            except Exception as e:  # noqa: BLE001 - the guard, or a damaged copy: read it field by field instead
                record_problem("copying the email whole (attached to a new email, never saved)", e)
        try:
            emails.append(email_from_item(item))
        except Exception as e:  # noqa: BLE001 - anything not caught field by field
            detail = record_problem("reading the email", e)
            raise OutlookError(f"Outlook didn't give DocRepo the email ({detail}).", "reading the email", detail) from e
    log.info("Outlook: read %d selected email(s)%s", len(emails),
             "; refused " + ", ".join(sorted({f for e in emails for f in e.refused})) if any(e.refused for e in emails) else "")
    return Selected(emails, alone)


OL_INSPECTOR = 35  # olInspector: an email open in its own window
OL_CONVERSATION_HEADERS = 1  # olConversationHeaders: what Selection.GetSelection is asked for


def _conversation_mails(selection: object) -> list[object]:
    """The newest email of each conversation whose header is selected (release 5.42). None when there's none, or an older
    Outlook that can't say."""
    mails = []
    try:
        headers = selection.GetSelection(OL_CONVERSATION_HEADERS)  # type: ignore[attr-defined]
        for n in range(1, headers.Count + 1):
            items = headers.Item(n).GetItems()
            found = [items.Item(i) for i in range(1, items.Count + 1)]
            found = [item for item in found if getattr(item, "Class", None) == OL_MAIL]
            if found:
                mails.append(max(found, key=lambda item: str(getattr(item, "ReceivedTime", ""))))
    except Exception as e:  # noqa: BLE001 - the selection has no conversation headers to give
        log.info("Outlook: no conversation headers: %s", type(e).__name__)
    return mails


def front_emails(scratch: Path | None = None) -> list[EmailItem]:
    """The Capture wheel's "Email or file" (release 5.42): the email open in Outlook's window in front, or else what's
    selected in its main window."""
    outlook, _how = connect()
    try:
        window = outlook.ActiveWindow()  # type: ignore[attr-defined]
        item = window.CurrentItem if getattr(window, "Class", None) == OL_INSPECTOR else None
    except Exception as e:  # noqa: BLE001 - then read the main window's selection
        record_problem("asking Outlook which window is in front", e)
        item = None
    if item is None or getattr(item, "Class", None) != OL_MAIL:
        return selected_emails(scratch)
    if scratch is not None:
        try:
            return [copy_whole(outlook, item, scratch)]
        except Exception as e:  # noqa: BLE001 - the guard, or a damaged copy: read it field by field instead
            record_problem("copying the open email whole", e)
    return [email_from_item(item)]


def selected_attachment_row() -> FileRow | None:
    """The attachment selected in Outlook's reading pane, as a file row of its own (release 5.42): it arrives alone, as a
    dropped file does. None when no attachment is selected, or the window in front isn't the main one."""
    outlook, _how = connect()
    window = outlook.ActiveWindow()  # type: ignore[attr-defined]
    if getattr(window, "Class", None) == OL_INSPECTOR:
        return None
    selected = window.AttachmentSelection
    if not selected.Count:
        return None
    a = selected.Item(1)
    name = str(a.FileName)
    attachment = Attachment(name, lambda path, a=a: a.SaveAsFile(str(path)), size=attachment_size(a))
    return FileRow(name, None, part=Part("attachment", name, attachment=attachment, size=attachment.size))


def open_msg_file(path: Path) -> EmailItem:
    """A .msg file dropped from File Explorer, read through Outlook: only when DocRepo's own reader (``docrepo/msg.py``)
    can't read it."""
    outlook, _how = connect()
    try:
        item = outlook.Session.OpenSharedItem(str(path))  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("opening a .msg file (OpenSharedItem)", e)
        raise OutlookError(f"Outlook couldn't open {path.name} ({detail}).", "opening a .msg file", detail) from e
    try:
        return email_from_item(item)
    except Exception as e:  # noqa: BLE001
        detail = record_problem("reading a .msg file", e)
        raise OutlookError(f"Outlook didn't give DocRepo {path.name} ({detail}).", "reading a .msg file", detail) from e


def is_outlook_drop(formats: list[str]) -> bool:
    """True for what Outlook puts on a drag (its own RenPrivate formats): the email isn't a file yet, so it's read from
    Outlook's selection. FileGroupDescriptorW alone doesn't count: File Explorer puts it on every file it drags."""
    return any("RenPrivate" in f for f in formats)


# ---- where a dragged email is in Outlook, and its category (release 5.33) ----
def selected_places() -> list[tuple[str, str, str, str]]:
    """The EntryID, StoreID, subject and sent time (to the minute) of each email selected in Outlook, which are the emails
    being dragged. None of these is covered by the security guard. Raises OutlookError."""
    app, _how = connect()
    try:
        selection = app.ActiveExplorer().Selection  # type: ignore[attr-defined]
        items = [selection.Item(n) for n in range(1, selection.Count + 1)]
    except Exception as e:  # noqa: BLE001
        detail = record_problem("reading Outlook's selection, for where the dragged emails are", e)
        raise OutlookError(f"Outlook didn't say which emails are selected ({detail}).", "reading Outlook's selection", detail) from e
    out = []
    for item in items:
        if getattr(item, "Class", None) != OL_MAIL:
            continue
        entry_id, store_id = where_kept(item)
        out.append((entry_id, store_id, _text(read_field(item, "Subject", [])), _when(read_field(item, "SentOn", []))))
    return out


def match_places(emails: Sequence[EmailItem], places: Sequence[tuple[str, ...]]) -> int:
    """Give each dragged email its place in Outlook (release 5.93, the review's F14): the EntryID its own .msg carries,
    when it has one; else the selected email with the same subject and sent minute; else the one selected email with that
    subject, but never by subject when two selected share it (a reply chain), which is skipped and noted on the email for
    Save to say; else, with one email dragged and one selected, that one. Returns how many were placed. A place is
    (EntryID, StoreID, subject, sent minute), the sent minute "" when Outlook didn't give it."""
    left = [p for p in places if p[0]]
    placed = 0

    def same(a: str, b: str) -> bool:
        return a.strip().casefold() == b.strip().casefold()

    for email in emails:
        if email.entry_id:  # its .msg said where it is
            placed += 1
            continue
        sent = (email.sent or "")[:16]
        named = [p for p in left if same(p[2], email.subject)]
        timed = [p for p in named if sent and len(p) > 3 and p[3] == sent]
        match = timed[0] if len(timed) == 1 else None
        if match is None and len(named) == 1 and not timed:
            match = named[0]
        if match is None and len(named) > 1:
            email.place_note = (f"{len(named)} emails selected in Outlook have its subject, so DocRepo couldn't tell which it was, "
                                "and didn't guess")
            continue
        if match is None and not named and len(places) == len(emails) == 1 and left:
            match = left[0]
        if match is not None:
            left.remove(match)
            email.entry_id, email.store_id = match[0], match[1]
            placed += 1
    return placed


def list_separator() -> str:
    """The list separator Windows is set to, which Outlook puts between an email's categories: "," in most places."""
    if os.name == "nt":
        buffer = ctypes.create_unicode_buffer(8)
        if ctypes.windll.kernel32.GetLocaleInfoW(0x0400, 0x0C, buffer, 8):  # LOCALE_USER_DEFAULT, LOCALE_SLIST
            return buffer.value.strip() or ","
    return ","


def with_category(categories: str, name: str, separator: str | None = None) -> str:
    """An email's categories with ``name`` added at the end, unless it's there already (in any case)."""
    sep = separator or list_separator()
    have = [c.strip() for c in (categories or "").split(sep) if c.strip()]
    if name.casefold() not in {c.casefold() for c in have}:
        have.append(name)
    return f"{sep} ".join(have)


def category_name(model: Model, task_id: str) -> str:
    """The category an email filed on a task gets (decision 25): the task's name, with its top-level task's name in
    brackets when another open task has the same name ("Procurement (Pump trial)"). Commas and semicolons separate
    categories in Outlook, so they become spaces."""
    t = model.task(task_id)

    def clean(text: str) -> str:
        return " ".join(re.sub(r"[,;]", " ", text).split())

    name = clean(t.title)
    same = [x for x in model.tasks.values() if x.id != t.id and not x.discarded and x.state != "Closed" and clean(x.title).casefold() == name.casefold()]
    if same:
        top = t
        while model.parents_of(top.id):
            top = model.task(model.parents_of(top.id)[0])
        name = f"{name} ({clean(top.title) if top.id != t.id else t.id})"
    return name[:255]


#: Outlook's category colours (OlCategoryColor), in its own order: a colour's number is its place here. "None" leaves
#: Outlook's list of categories alone, as release 5.33 did.
COLOURS = ("None", "Red", "Orange", "Peach", "Yellow", "Green", "Teal", "Olive", "Blue", "Purple", "Maroon", "Steel", "Dark steel",
           "Gray", "Dark gray", "Black", "Dark red", "Dark orange", "Dark peach", "Dark yellow", "Dark green", "Dark teal",
           "Dark olive", "Dark blue", "Dark purple", "Dark maroon")


def colour_number(name: str) -> int:
    """A colour's number in Outlook (olCategoryColorTeal is 6), or 0 for None or a name it doesn't know."""
    return COLOURS.index(name) if name in COLOURS else 0


def listed(session: object, name: str, colour: str) -> str:
    """Put the category on Outlook's list, in ``colour``, when it isn't there yet, so it shows in that colour; one already
    there keeps its own (release 5.33.1). Returns a problem in words, or ""."""
    number = colour_number(colour)
    if not number:
        return ""
    try:
        categories = session.Categories  # type: ignore[attr-defined]
        if name.casefold() not in {categories.Item(n).Name.casefold() for n in range(1, categories.Count + 1)}:
            categories.Add(name, number)
        return ""
    except Exception as e:  # noqa: BLE001
        return f"The category {name} wasn't added to Outlook's list of categories ({record_problem('adding a category to Outlook’s list', e)})."


def mark_filed(filed: Sequence[tuple[EmailItem, str]], model: Model, colour: str = "None") -> tuple[int, list[str]]:
    """Add each filed email's task name to it in Outlook as a category, and save it (decisions 24 to 26). Nothing else
    on the email changes. The category goes on Outlook's list in ``colour`` when it isn't there yet (release 5.33.1).
    Returns how many were marked, and a problem for each that wasn't, in words safe for the notification."""
    if not filed:
        return 0, []
    noted = [e for e, _ in filed if not e.entry_id and e.place_note]
    unplaced = sum(not e.entry_id and not e.place_note for e, _ in filed)
    problems = [f"An email ({e.subject[:60]}) couldn't be marked in Outlook: {e.place_note}." for e in noted]
    problems += [f"{unplaced} email{'s' if unplaced != 1 else ''} couldn't be marked in Outlook: DocRepo didn't find "
                 f"{'them' if unplaced != 1 else 'it'} there."] if unplaced else []
    todo = [(e, task) for e, task in filed if e.entry_id]
    if not todo:
        return 0, problems
    try:
        app, _how = connect()
        session = app.Session  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        return 0, problems + [f"Emails weren't marked in Outlook ({e if isinstance(e, OutlookError) else record_problem('marking emails', e)})."]
    marked = 0
    separator = list_separator()
    for name in dict.fromkeys(category_name(model, task) for _, task in todo):
        if trouble := listed(session, name, colour):
            problems.append(trouble)
    for email, task in todo:
        try:
            item = session.GetItemFromID(email.entry_id, email.store_id) if email.store_id else session.GetItemFromID(email.entry_id)
            now = item.Categories or ""
            new = with_category(now, category_name(model, task), separator)
            if new != now:
                item.Categories = new
                item.Save()
            marked += 1
        except Exception as e:  # noqa: BLE001 - moved to another mailbox, deleted, or refused
            problems.append(f"An email wasn't marked in Outlook ({record_problem('marking an email with its task', e)}).")
    log.info("Outlook: marked %d of %d filed emails with their task's name", marked, len(filed))
    return marked, problems


#: An email's fields in words, for the line the capture window shows when Outlook holds them back.
FIELD_WORDS = {"Body": "text", "HTMLBody": "text", "SenderName": "sender", "To": "recipients", "Subject": "subject",
               "Attachments": "attachments"}


def refused_note(emails: list[EmailItem]) -> str:
    """A line for the capture window when Outlook held back some fields, or "": what's missing, why it usually is, and
    the way round it today (mods log round 3, M0063)."""
    fields = {f for e in emails for f in e.refused}
    if not fields:
        return ""
    words = list(dict.fromkeys(FIELD_WORDS.get(f, f) for f in sorted(fields, key=lambda f: list(FIELD_WORDS).index(f) if f in FIELD_WORDS else 99)))
    what = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    text_too = "text" in words
    return (f"Outlook didn't let DocRepo read the email's {what}, so {'it is' if len(words) == 1 else 'they are'} left out; the rest is kept. "
            "Outlook's security guard does this when it doesn't trust programs that ask. If Outlook asks whether to allow access, choose Allow. "
            + ("Otherwise, copy the email's text in Outlook (Ctrl+A, then Ctrl+C) and paste it into the content text. " if text_too else "")
            + "Settings → Troubleshooting report shows Outlook's security settings.")


# ---- Today's meetings (release 5.127, the cold-eyes plan's decisions 488 to 495) ----
OL_FOLDER_CALENDAR = 9  # olFolderCalendar: the default calendar
OL_PRIVATE, OL_CONFIDENTIAL = 2, 3  # Sensitivity: shown as "Private appointment", its subject and place not read
OL_MEETING_CANCELED, OL_MEETING_RECEIVED_AND_CANCELED = 5, 7  # MeetingStatus: left out
#: The only fields read from an appointment (decision 488). Never attendees, the organizer or the body: Outlook's security
#: guard protects those, and Today doesn't need them. ``tests/test_meetings.py`` checks no other is read.
CALENDAR_FIELDS = ("Subject", "Start", "End", "Location", "AllDayEvent", "BusyStatus", "MeetingStatus", "Sensitivity", "IsRecurring")
#: At most this many appointments are read in a day, so a calendar Outlook can't end (a recurrence it expands without end,
#: should Restrict misread its dates) can't hold DocRepo up.
CALENDAR_LIMIT = 300
#: At most this many in a read of several days at once (release 5.224, decision 979), for the same reason.
CALENDAR_RANGE_LIMIT = 2000
#: How many days ``calendar-try`` reads, today first (decision 979), unless it's told otherwise.
TRY_DAYS = 14
#: Decision 1000's lines, in milliseconds, for a warm read: the range is read at once under the first; under the
#: second, on the window's own thread.
RANGE_LINE_MS, WINDOW_THREAD_MS = 1000, 300
#: The COM error codes that mean Outlook is busy, and those that mean it refused.
BUSY_CODES = frozenset({0x80010001, 0x8001010A})
REFUSED_CODES = frozenset({0x80004004, 0x80070005})
LOCALE_USER_DEFAULT, DATE_SHORTDATE, TIME_NOSECONDS = 0x0400, 0x1, 0x2


class CalendarProblem(OutlookError):
    """Today's appointments couldn't be read. ``kind``: "closed" (Outlook isn't open), "busy", "refused" or "failed"."""

    def __init__(self, kind: str, message: str, step: str = "", detail: str = "") -> None:
        super().__init__(message, step, detail)
        self.kind = kind


@dataclass(frozen=True)
class CalendarRead:
    """One read of today's calendar, for the troubleshooting report: when, Restrict's filter (only dates, in Windows' own
    format, which is what the corporate test checks), how many items it gave and how many were kept, how long it took, and
    its problem. Never a subject or a place."""

    at: str
    filter: str
    items: int
    kept: int
    ms: int
    problem: str = ""


#: This session's last reads of the calendar, newest last.
CALENDAR_READS: deque[CalendarRead] = deque(maxlen=5)


class _SYSTEMTIME(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ushort) for name in ("wYear", "wMonth", "wDayOfWeek", "wDay", "wHour", "wMinute", "wSecond", "wMilliseconds")]


def restrict_stamp(when: datetime) -> str:
    """A time as Items.Restrict reads it: Windows' short date and its time without seconds, in the owner's own format
    (decision 488's note: "11/12/2026 12:00 AM" in the United States, "12/11/2026 00:00" in Britain), as Outlook's own
    examples build it. Off Windows, the United States' format."""
    if os.name == "nt":
        st = _SYSTEMTIME(when.year, when.month, 0, when.day, when.hour, when.minute, 0, 0)
        day_text, time_text = ctypes.create_unicode_buffer(80), ctypes.create_unicode_buffer(80)
        k32 = ctypes.windll.kernel32
        if (k32.GetDateFormatW(LOCALE_USER_DEFAULT, DATE_SHORTDATE, ctypes.byref(st), None, day_text, 80)
                and k32.GetTimeFormatW(LOCALE_USER_DEFAULT, TIME_NOSECONDS, ctypes.byref(st), None, time_text, 80)):
            return f"{day_text.value} {time_text.value}"
    return when.strftime("%m/%d/%Y %I:%M %p")


def calendar_filter(day: date) -> str:
    """Restrict's filter for what's on ``day``: whatever starts before the next midnight and ends after this one, so an
    all-day event and one that runs over midnight are in it, and yesterday's all-day event isn't."""
    return calendar_range_filter(day, 1)


def calendar_range_filter(start: date, days: int) -> str:
    """Restrict's filter for what's on any of the ``days`` days from ``start`` (release 5.224, decision 979): whatever
    starts before the midnight after the last of them and ends after the one before the first."""
    first = datetime.combine(start, time())
    return f"[Start] < '{restrict_stamp(first + timedelta(days=days))}' AND [End] > '{restrict_stamp(first)}'"


def problem_kind(error: BaseException) -> str:
    """A COM error's kind: "busy", "refused" or "failed"."""
    args = getattr(error, "args", ())
    codes = {args[0] & 0xFFFFFFFF} if args and isinstance(args[0], int) else set()
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) > 5 and isinstance(args[2][5], int):
        codes.add(args[2][5] & 0xFFFFFFFF)
    return "busy" if codes & BUSY_CODES else "refused" if codes & REFUSED_CODES else "failed"


def _minute(value: object) -> datetime | None:
    """An appointment's time as Outlook gives it, local, to the minute. pywin32 marks it as UTC though it's local, so only
    its parts are used."""
    try:
        return datetime(value.year, value.month, value.day, value.hour, value.minute)  # type: ignore[attr-defined]
    except (AttributeError, ValueError, TypeError):
        return None


def appointment_of(item: object, day: date, refused: set[str], days: int = 1) -> Appointment | None:
    """One appointment, from only decision 488's fields, each read on its own (``refused`` gains any Outlook won't give);
    None for a cancelled one, or one not on ``day`` (or the ``days`` days from it) after all. A private one's subject and
    place aren't read."""
    from docrepo.meetings import BUSY, Appointment

    def get(name: str) -> object:
        try:
            return getattr(item, name)
        except Exception:  # noqa: BLE001 - COM raises its own errors; the field is left out
            refused.add(name)
            return None

    sensitivity = get("Sensitivity")
    if get("MeetingStatus") in (OL_MEETING_CANCELED, OL_MEETING_RECEIVED_AND_CANCELED):
        return None
    start, end = _minute(get("Start")), _minute(get("End"))
    midnight = datetime.combine(day, time())
    if start is None or end is None or not (start < midnight + timedelta(days=days) and end > midnight):
        return None
    private = sensitivity in (OL_PRIVATE, OL_CONFIDENTIAL)
    busy = get("BusyStatus")
    return Appointment(subject="" if private else _text(get("Subject")), start=start, end=end, location="" if private else _text(get("Location")),
                       all_day=bool(get("AllDayEvent")), busy=busy if isinstance(busy, int) else BUSY, private=private,
                       recurring=bool(get("IsRecurring")))


def read_calendar(app: object, day: date, limit: int = CALENDAR_LIMIT) -> tuple[list[Appointment], int, set[str]]:
    """``day``'s appointments in the default calendar, in the order the plan gives: Items, then ``Sort("[Start]")``, then
    ``IncludeRecurrences``, then ``Restrict`` to the day, walked with GetFirst and GetNext (a collection that includes
    recurrences has no true Count). Returns them, how many items Restrict gave, and the fields Outlook refused."""
    return read_range(app, day, 1, limit)


def read_range(app: object, start: date, days: int, limit: int = CALENDAR_RANGE_LIMIT) -> tuple[list[Appointment], int, set[str]]:
    """The appointments on any of the ``days`` days from ``start`` in one ``Restrict`` (release 5.224, decision 979), read
    as ``read_calendar`` reads a day: the same order, the same nine fields, recurrences expanded, at most ``limit``. An
    event on several of the days is one item, so it's kept once. Returns them, how many items Restrict gave, and the fields
    Outlook refused."""
    folder = app.Session.GetDefaultFolder(OL_FOLDER_CALENDAR)  # type: ignore[attr-defined]
    items = folder.Items
    items.Sort("[Start]")
    items.IncludeRecurrences = True
    found = items.Restrict(calendar_range_filter(start, days))
    out: list[Appointment] = []
    refused: set[str] = set()
    seen = 0
    item = found.GetFirst()
    while item is not None and seen < limit:
        seen += 1
        appointment = appointment_of(item, start, refused, days)
        if appointment is not None:
            out.append(appointment)
        item = found.GetNext()
    return out, seen, refused


def _keep_once(step: str, detail: str) -> None:
    """A calendar problem for the troubleshooting report, unless it's the same as the last one kept (a read every few
    minutes would otherwise fill the list with one problem)."""
    if not PROBLEMS or (PROBLEMS[-1].step, PROBLEMS[-1].detail) != (step, detail):
        PROBLEMS.append(Problem(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), step, detail))
        log.warning("Outlook: %s failed: %s", step, detail)


def todays_appointments(day: date) -> list[Appointment]:
    """Today's appointments from the running Outlook (decisions 488 and 493). It never starts Outlook: with none running,
    or none whose window is open, it raises CalendarProblem "closed" and keeps nothing as a problem. Busy, refused and any
    other failure raise their kind, kept once for the troubleshooting report. Nothing is written to Outlook: the calendar
    itself is written to only by a meeting request DocRepo opens (``new_invite``, release 5.252), when the owner sends or
    saves it in Outlook."""
    return _appointments(day, 1, CALENDAR_LIMIT, "reading today's calendar", "today's")


def upcoming_appointments(start: date, days: int = 7) -> list[Appointment]:
    """The appointments of ``start`` (today) and the days after it, ``days`` in all, from the running Outlook, in one
    Restrict (release 5.272, the design workspace's docs/mods/meeting-pick-plan.md, decisions 1336 and 1340: ``read_range``,
    at most ``CALENDAR_RANGE_LIMIT``, the same nine fields, recurrences expanded), for a meeting's name picked in the
    capture window. It connects, fails and keeps its read for the troubleshooting report as ``todays_appointments`` does,
    never starting Outlook and writing nothing to it."""
    return _appointments(start, days, CALENDAR_RANGE_LIMIT, "reading the week's calendar", "the week's")


def day_appointments(day: date) -> list[Appointment]:
    """The appointments of one day the owner picked, any day (release 5.328, decision 1614), from the running Outlook: that day
    alone, read, failing and kept for the troubleshooting report as ``todays_appointments``'s is, with the same nine
    fields, never starting Outlook and writing nothing to it."""
    return _appointments(day, 1, CALENDAR_LIMIT, "reading a day's calendar", "a picked day's")


def _appointments(start: date, days: int, limit: int, step: str, whose: str) -> list[Appointment]:
    """The read they share: connect without starting Outlook, read the ``days`` from ``start`` in one Restrict (``read_range``;
    one day is ``read_calendar``'s read), and keep it in ``CALENDAR_READS`` with its filter, items, kept and milliseconds.
    Raises CalendarProblem with its kind, a problem other than "closed" kept once under ``step``."""
    began = perf_counter()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        app, _how = connect(quiet=True)
    except OutlookError as e:
        kind = "closed" if e.step == "finding Outlook" else "failed"
        if kind != "closed":
            _keep_once(f"{step} ({e.step})", e.detail)
        CALENDAR_READS.append(CalendarRead(stamp, "", 0, 0, 0, kind))
        raise CalendarProblem(kind, str(e), e.step, e.detail) from e
    filt = ""
    try:
        filt = calendar_range_filter(start, days)
        found, seen, refused = read_range(app, start, days, limit)
    except Exception as e:  # noqa: BLE001 - COM raises its own errors
        kind, detail = problem_kind(e), describe(e)
        _keep_once(step, detail)
        CALENDAR_READS.append(CalendarRead(stamp, filt, 0, 0, round((perf_counter() - began) * 1000), kind))
        raise CalendarProblem(kind, f"Outlook didn't give the calendar ({detail}).", step, detail) from e
    ms = round((perf_counter() - began) * 1000)
    if refused:
        _keep_once(step, "refused " + ", ".join(sorted(refused)))
    CALENDAR_READS.append(CalendarRead(stamp, filt, seen, len(found), ms, "refused " + ", ".join(sorted(refused)) if refused else ""))
    log.info("Outlook: read %d of %s appointments (%d items) in %d ms", len(found), whose, seen, ms)
    return found


# ---- the check of the read ahead (release 5.224, decisions 979 and 1000): python -m docrepo calendar-try ----
@dataclass(frozen=True)
class TriedRead:
    """One read in ``calendar-try``, all its Restricts together: the items Restrict gave, the appointments kept, how many
    of those recur and how many are private, the fields Outlook refused, its milliseconds and its slowest Restrict's,
    whether a Restrict reached its limit, and its problem in words when it failed. Counts and times only: never a subject,
    a place or a name."""

    seen: int = 0
    kept: int = 0
    recurring: int = 0
    private: int = 0
    refused: frozenset[str] = frozenset()
    ms: int = 0
    slowest_ms: int = 0
    limited: bool = False
    problem: str = ""


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def time_reads(reads: Sequence[Callable[[], tuple[list[Appointment], int, set[str]]]], limit: int,
               clock: Callable[[], float] = perf_counter) -> TriedRead:
    """Run ``reads`` (each a Restrict's read, at most ``limit`` items) one after another, and add up what they found and
    how long they took. A read that fails ends it there, its problem kept in words (``describe``)."""
    seen = kept = recurring = private = slowest = 0
    refused: set[str] = set()
    limited, problem = False, ""
    began = clock()
    for read in reads:
        at = clock()
        try:
            found, n, why = read()
        except Exception as e:  # noqa: BLE001 - COM raises its own errors; said in the report
            problem = f"{problem_kind(e)}: {describe(e)}"
            break
        slowest = max(slowest, _ms(clock() - at))
        seen, kept = seen + n, kept + len(found)
        recurring += sum(1 for a in found if a.recurring)
        private += sum(1 for a in found if a.private)
        refused |= why
        limited = limited or n >= limit
    return TriedRead(seen, kept, recurring, private, frozenset(refused), _ms(clock() - began), slowest, limited, problem)


def against_1000(days: int, by_day: TriedRead, whole: TriedRead) -> list[str]:
    """The warm reads (each way's second) set against decision 1000's lines: the one Restrict's time against 1 s (the
    range), the faster way (one read or many), and whether it's under 300 ms (the window's own thread). Facts, in words."""
    lines = [f"- The {days} day{'s' if days != 1 else ''} in one Restrict, warm: "
             + (f"{whole.ms} ms, {'under' if whole.ms < RANGE_LINE_MS else 'over'} 1 s" if not whole.problem else "not measured, as it failed")]
    measured = {name: r.ms for name, r in (("the whole range in one Restrict", whole), ("day by day", by_day)) if not r.problem}
    if not measured:
        return [*lines, "- The faster way warm: not measured, as both failed"]
    best = min(measured, key=lambda name: measured[name])
    others = "; ".join(f"{name}, {ms} ms" for name, ms in measured.items() if name != best)
    return [*lines, f"- The faster way warm: {best}, {measured[best]} ms" + (f" ({others})" if others else ""),
            f"- The faster way warm under 300 ms, for the window's own thread: {'yes' if measured[best] < WINDOW_THREAD_MS else 'no'}"]


def _day(d: date) -> str:
    return f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[d.weekday()]} {d.isoformat()}"


def try_calendar(days: int = TRY_DAYS, start: date | None = None, *, clock: Callable[[], float] = perf_counter) -> list[str]:
    """``python -m docrepo calendar-try`` (release 5.224, the calendar agendas plan's decision 979), run on the corporate
    computer before the agenda box reads the calendar ahead (release 5.231). It connects as ``todays_appointments`` does,
    never starting Outlook, then reads each of the ``days`` days from ``start`` (today) in a Restrict of its own
    (``read_calendar``), once and again straight after, then the whole range in one Restrict (``read_range``, at most
    ``CALENDAR_RANGE_LIMIT``), once and again: the same nine fields, recurrences expanded. Returns the report's lines: per
    read the items seen, the appointments kept, the recurring and private ones, the fields refused and the milliseconds,
    then the warm reads against decision 1000's lines (``against_1000``). Counts and times only, never a subject, a place
    or a name; nothing is written to Outlook. Raises CalendarProblem when Outlook can't be reached, so the command says so
    and ends: "closed" when it isn't running, "failed" for anything else (pywin32 missing, say)."""
    from docrepo import __version__

    if days < 1:
        raise ValueError(f"calendar-try reads 1 day or more, not {days}")
    first = start or date.today()
    try:
        app, how = connect(quiet=True)
    except OutlookError as e:
        if e.step == "finding Outlook":
            raise CalendarProblem("closed", "Outlook isn't open. Open classic Outlook, then run calendar-try again.", e.step, e.detail) from e
        raise CalendarProblem("failed", str(e), e.step, e.detail) from e
    each = [first + timedelta(days=n) for n in range(days)]

    def by_day() -> TriedRead:
        return time_reads([partial(read_calendar, app, day, CALENDAR_LIMIT) for day in each], CALENDAR_LIMIT, clock)

    def whole() -> TriedRead:
        return time_reads([partial(read_range, app, first, days, CALENDAR_RANGE_LIMIT)], CALENDAR_RANGE_LIMIT, clock)

    tried = [(way, which, run()) for way, run in (("Day by day", by_day), ("The whole range", whole)) for which in ("first", "second")]
    lines = ["# calendar-try", "", f"- DocRepo {__version__}", f"- Outlook found ({how}); nothing is written to it",
             f"- {days} day{'s' if days != 1 else ''}, {_day(first)} to {_day(each[-1])}: each day in a Restrict of its own "
             f"(at most {CALENDAR_LIMIT} items each), then all of them in one (at most {CALENDAR_RANGE_LIMIT}); each way read "
             "twice, the second straight after the first",
             f"- The one Restrict's dates: {calendar_range_filter(first, days)}",
             "- Items seen: what Restrict gave. Kept: those not cancelled and on the days; day by day, an event on several "
             "days is kept once on each, and once in the whole range",
             "- Counts and times only: no subject, place or name", "",
             "| Way | Read | Items seen | Kept | Recurring | Private | Fields refused | ms | Slowest Restrict, ms |",
             "|---|---|---:|---:|---:|---:|---|---:|---:|"]
    lines += [f"| {way} | {which} | {r.seen}{' (the limit)' if r.limited else ''} | {r.kept} | {r.recurring} | {r.private} | "
              f"{', '.join(sorted(r.refused)) or 'none'} | {r.ms} | {r.slowest_ms} |" for way, which, r in tried]
    problems = [f"- {way}, {which} read: failed after {r.ms} ms: {r.problem}" for way, which, r in tried if r.problem]
    lines += ["", *problems] if problems else []
    lines += ["", "## Against decision 1000", "", *against_1000(days, tried[1][2], tried[3][2]), ""]
    log.info("Outlook: calendar-try read %d days, %s", days, ", ".join(f"{way.lower()} {which} {r.ms} ms" for way, which, r in tried))
    return lines
