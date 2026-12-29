"""The troubleshooting report: what DocRepo can tell about itself, Outlook and its recent problems.

The owner carries the report to the personal computer, where DocRepo is fixed,
so it holds versions, steps, counts and error codes, never captured content:
no email text, subjects, names or addresses. Paths are shortened (the data root,
the user's folder, server names) and email addresses are taken out. The
report is made by ``outlook-check`` on the command line and by Troubleshooting
report in the browse tool's Settings, and saved in ``System\\diagnostics``.
"""
from __future__ import annotations

import ctypes
import importlib.metadata
import logging
import os
import platform
import re
import sqlite3
import struct
import sys
import traceback
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter
from types import TracebackType

from docrepo import __version__, conversations, layer0, outlook
from docrepo.db import connect_read_only
from docrepo.safe_fs import SafeFS
from docrepo.save import EmailItem

log = logging.getLogger(__name__)

REPORT_DIR = Path("System") / "diagnostics"
LOG_DAYS = 7
LOG_LINES = 60
TRACEBACK_LINES = 15

#: Outlook's item classes (OlObjectClass), for the report's "kind of item".
ITEM_CLASSES = {43: "email", 26: "appointment", 53: "meeting request", 54: "meeting cancellation", 56: "meeting response",
                48: "task", 40: "contact", 46: "report (such as a delivery report)", 45: "post", 69: "distribution list"}

#: Outlook's programmatic access settings, read from the registry (read-only), and what their values mean.
SECURITY_VALUES = ("ObjectModelGuard", "PromptOOMAddressBookAccess", "PromptOOMAddressInformationAccess", "PromptOOMSaveAs",
                   "PromptOOMSend", "PromptOOMFormulaAccess", "PromptOOMMeetingTaskRequestResponse", "AdminSecurityMode",
                   "CheckAdminSettings")
GUARD_MEANING = {0: "warn when antivirus is off or out of date", 1: "always warn", 2: "never warn"}
PROMPT_MEANING = {0: "always refuse", 1: "ask", 2: "always allow", 3: "ask when antivirus is off or out of date"}


@dataclass(frozen=True)
class DragNote:
    """A drag onto the capture window, or a paste into its content text: the formats it carried (their names only)
    and what DocRepo took it as."""

    at: str
    stage: str  # "enter", "drop" or "paste"
    formats: tuple[str, ...]
    urls: int
    local_files: int
    taken_as: str  # files, outlook, virtual, or "" when DocRepo left it to the text box


#: This session's drags onto the capture window and pastes into it, newest last.
DRAGS: deque[DragNote] = deque(maxlen=12)
#: This session's uncaught errors, newest last: (when, what).
UNCAUGHT: deque[tuple[str, str]] = deque(maxlen=10)


@dataclass(frozen=True)
class DropNote:
    """A drop on DocRepo's own drop target (release 5.33): its formats' names, whether Outlook made it, how each file came
    (storage, stream or memory) and its size, and what couldn't be read. Never a name or content."""

    at: str
    formats: tuple[str, ...]
    outlook: bool
    forms: tuple[str, ...]
    sizes: tuple[int, ...]
    problems: tuple[str, ...]


#: This session's drops on DocRepo's own drop target, newest last.
DROPS: deque[DropNote] = deque(maxlen=12)


def note_drop(formats: Sequence[str], from_outlook: bool, forms: Sequence[str], sizes: Sequence[int], problems: Sequence[str]) -> None:
    """Remember a drop on the drop target for the troubleshooting report: its formats and sizes, never its content."""
    DROPS.append(DropNote(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), tuple(formats), from_outlook, tuple(forms), tuple(sizes), tuple(problems)))
    log.info("drop on DocRepo's drop target: %d formats, %d files (%s)%s", len(formats), len(sizes), ", ".join(forms) or "none",
             f"; {len(problems)} not read" if problems else "")


def note_drag(stage: str, formats: Sequence[str], urls: int, local_files: int, taken_as: str) -> None:
    """Remember a drag over the capture window for the troubleshooting report: its formats and what it was taken as."""
    DRAGS.append(DragNote(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), stage, tuple(formats), urls, local_files, taken_as))
    log.info("drag %s: %d formats, %d urls (%d local), taken as %s", stage, len(formats), urls, local_files, taken_as or "text")


#: This session's links the capture window didn't keep (release 5.66): when, and the address's shape, never the address.
REFUSED_LINKS: deque[tuple[str, str]] = deque(maxlen=12)


@dataclass
class ProgressTry:
    """One time Log progress looked for a draft (release 5.325, the design workspace's
    ``docs/mods/email-notes-2026-12-28-plan.md``, decision 1593), in codes: what it saw, whose the email was, whether who it
    goes to was read, and what came of each Enter. Never a subject, a name or an address."""

    at: str
    draft: str  # "own window", "reading pane", "none in front", "Outlook not open", or a failure's codes
    whose: str = ""  # "yours" or "DocRepo's"
    recipients: str = ""  # "read", "partly read" or "not read"
    came: list[str] = field(default_factory=list)  # each Enter's outcome, with its time


#: This session's last Log progress attempts from the hotkey, the wheel or an email DocRepo opened, newest last.
PROGRESS_TRIES: deque[ProgressTry] = deque(maxlen=10)


def note_progress(draft: str, whose: str = "", recipients: str = "") -> ProgressTry:
    """Remember that Log progress opened, for the troubleshooting report; ``note_enter`` adds what Enter did."""
    made = ProgressTry(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), draft, whose, recipients)
    PROGRESS_TRIES.append(made)
    log.info("Log progress opened: draft %s, %s, recipients %s", draft, whose or "no email", recipients or "none")
    return made


def note_enter(tried: ProgressTry | None, came: str) -> None:
    """What an Enter in Log progress did, in a code of DocRepo's own ("sent", "refused 0x80004004")."""
    if tried is not None:
        tried.came.append(f"{datetime.now():%H:%M:%S} {came}")
        log.info("Log progress, Enter: %s", came)


def progress_lines(here: bool) -> list[str]:
    """The report's Log progress section; ``here`` False from the command line, which has no window."""
    lines = ["", "## Log progress: the last attempts", "",
             "Each time Log progress looked for an email to send (release 5.325): whether it saw the draft and where, whose it was, "
             "whether DocRepo could read who it goes to, and what each Enter did. Codes and times only.", ""]
    if not here:
        return [*lines, "Not available from the command line (they're kept by the running app)."]
    if not PROGRESS_TRIES:
        return [*lines, "None since DocRepo started. Press Log progress's hotkey with a draft in front, then make the report again."]
    return [*lines, "| Opened | Draft | Whose | Who it goes to | Enter |", "|---|---|---|---|---|",
            *[f"| {t.at} | {_cell(t.draft)} | {t.whose or 'none'} | {t.recipients or 'none'} | {_cell('; '.join(t.came)) or 'not pressed'} |"
              for t in PROGRESS_TRIES]]


def link_shape(text: str) -> str:
    """What an address looked like, without saying what it was: its scheme and what came with it ("mailto:",
    "https:, with spaces, in angle brackets", "no scheme, 2 lines")."""
    t = (text or "").strip()
    lines = [x for x in t.splitlines() if x.strip()]
    first = lines[0].strip() if lines else ""
    m = re.match(r"^[<\"'“]*([A-Za-z][A-Za-z0-9+.-]+):", first)
    bits = [f"{m.group(1).lower()}:" if m and len(m.group(1)) > 1 else "a drive or share path" if re.match(r"^[<\"']*(?:[A-Za-z]:|\\\\)", first)
            else "www." if first.lower().lstrip("<\"'").startswith("www.") else "no scheme"]
    bits += [w for w, on in (("with spaces", " " in first), ("in angle brackets", first.startswith("<")), ("in quotes", first[:1] in "\"'“"),
                             (f"{len(lines)} lines", len(lines) > 1)) if on]
    return ", ".join(bits)


def note_refused_link(text: str) -> None:
    """Remember a link that wasn't kept, by its shape only, for the troubleshooting report."""
    shape = link_shape(text)
    REFUSED_LINKS.append((datetime.now().strftime("%Y-%m-%d %H:%M:%S"), shape))
    log.info("link not kept: %s", shape)


def short_format(name: str) -> str:
    """A drag format's name: Qt names the Windows-only ones application/x-qt-windows-mime;value="…"."""
    m = re.fullmatch(r'application/x-qt-windows-mime;value="(.+)"', name)
    return f"{m.group(1)} (Windows)" if m else name


# ---- uncaught errors ----
def install_excepthook(notify: Callable[[str, str], None]) -> None:
    """Log errors nothing caught (under pythonw they'd vanish), keep them for the report, and say so once per kind."""
    told: set[str] = set()

    def hook(kind: type[BaseException], error: BaseException, tb: TracebackType | None) -> None:
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, error, tb)
            return
        log.error("uncaught %s", kind.__name__, exc_info=(kind, error, tb))
        where = traceback.extract_tb(tb)[-1] if tb else None
        UNCAUGHT.append((datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                         kind.__name__ + (f" in {Path(where.filename).name}, line {where.lineno} ({where.name})" if where else "")))
        if kind.__name__ not in told:
            told.add(kind.__name__)
            try:
                notify("DocRepo hit a problem", f"Something failed ({kind.__name__}). It's in DocRepo's log, and Settings → "
                                                "Troubleshooting report collects the details.")
            except Exception:  # noqa: BLE001, S110 - the hook itself must never fail
                pass

    sys.excepthook = hook


# ---- what the report shows ----
def _version(package: str) -> str:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def _is_admin() -> str:
    if os.name != "nt":
        return "not Windows"
    try:
        return "yes" if ctypes.windll.shell32.IsUserAnAdmin() else "no"
    except OSError:
        return "unknown"


def computer() -> list[tuple[str, str]]:
    """The report's facts about this computer: DocRepo's release, Python, Windows, PySide6, pywin32 and Outlook's window."""
    exe = Path(sys.executable).name.lower()
    return [
        ("DocRepo", __version__),
        ("Python", f"{platform.python_version()}, {struct.calcsize('P') * 8}-bit, run with {exe}"),
        ("Windows", f"{platform.release()} (build {platform.version()})" if os.name == "nt" else platform.platform()),
        ("PySide6", _version("PySide6")),
        ("pywin32", _version("pywin32")),
        ("Running as administrator", "yes (so Windows blocks drags from Outlook and File Explorer into DocRepo)" if (admin := _is_admin()) == "yes" else admin),
        ("Outlook's main window", "open" if outlook.outlook_window_open() else "not found"),
    ]


@dataclass(frozen=True)
class Step:
    name: str
    ok: bool
    result: str
    #: A finding, neither ok nor a fault (release 5.105): a flag that isn't set, a header Outlook doesn't give. The report
    #: shows its result alone, without "ok" or "FAILED".
    info: bool = False

    def line(self) -> str:
        return self.result if self.info else f"{'ok' if self.ok else 'FAILED'}: {self.result}"


def _length(value: object) -> str:
    return f"{len(value)} characters" if isinstance(value, str) else "empty" if value is None else type(value).__name__


def outlook_check(try_category: bool = False, scratch: Path | None = None, colour: str = "None", try_t_mail: bool = False,
                  reply_to: Path | None = None, try_inbox: bool = False) -> tuple[list[Step], str]:
    """Each step DocRepo takes to read the selected email, and how it went. Also returns Outlook's version ("" if it
    wasn't reached). Values are described by their length or count only. ``try_category`` also adds a test category
    to the email and puts its categories back as they were (release 5.33), and with a ``colour``, puts it on Outlook's
    list and takes it off again (release 5.33.1). With ``scratch``, the email is copied whole there, as Add selected
    Outlook email copies it (release 5.33.1). Its Outlook identifiers are said by their presence and layout only, and
    the conversation's key by its first 8 characters (release 5.101); ``try_t_mail`` also makes a new email and replies
    to the selected one and to ``reply_to`` (a saved .msg), reads each one's conversation index and closes it without
    saving, for the knowledge base's checks C1, C3 and C4. ``try_inbox`` (release 5.207, KB decision 79) also reads the
    default Inbox's newest emails' conversation index, time received and place, and nothing else of them
    (``inbox_steps``)."""
    steps: list[Step] = []
    try:
        import win32com.client
    except ImportError as e:
        return [Step("Load pywin32", False, outlook.describe(e))], ""
    steps.append(Step("Load pywin32", True, f"pywin32 {_version('pywin32')}"))
    window = outlook.outlook_window_open()
    steps.append(Step("Find Outlook's main window", window, "found" if window else "not found: is classic Outlook open?"))
    app = None
    try:
        app = win32com.client.GetActiveObject("Outlook.Application")
        steps.append(Step("Find Outlook (GetActiveObject)", True, "ok"))
    except Exception as e:  # noqa: BLE001 - COM raises its own errors
        steps.append(Step("Find Outlook (GetActiveObject)", False, outlook.describe(e)))
        if window:
            try:
                app = win32com.client.Dispatch("Outlook.Application")
                steps.append(Step("Join Outlook (Dispatch)", True, "ok"))
            except Exception as e2:  # noqa: BLE001
                steps.append(Step("Join Outlook (Dispatch)", False, outlook.describe(e2)))
    if app is None:
        return steps, ""
    version = ""
    try:
        version = str(app.Version)
        steps.append(Step("Outlook's version", True, version))
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Outlook's version", False, outlook.describe(e)))
    try:
        explorer = app.ActiveExplorer()
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Outlook's main window (ActiveExplorer)", False, outlook.describe(e)))
        return steps, version
    if explorer is None:
        steps.append(Step("Outlook's main window (ActiveExplorer)", False, "none open"))
        return steps, version
    steps.append(Step("Outlook's main window (ActiveExplorer)", True, "ok"))
    try:
        selection = explorer.Selection
        count = selection.Count
        steps.append(Step("Outlook's selection", count > 0, f"{count} item(s) selected" if count else "nothing selected: select an email and run this again"))
        items = [selection.Item(n) for n in range(1, min(count, 3) + 1)]
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Outlook's selection", False, outlook.describe(e)))
        return steps, version
    mail = None
    for n, item in enumerate(items, 1):
        try:
            cls = item.Class
            steps.append(Step(f"Selected item {n}: its kind", True, f"{cls} ({ITEM_CLASSES.get(cls, 'another kind')})"))
            if cls == outlook.OL_MAIL and mail is None:
                mail = item
        except Exception as e:  # noqa: BLE001
            steps.append(Step(f"Selected item {n}: its kind", False, outlook.describe(e)))
    if mail is None:
        return steps + (inbox_steps(app, None) if try_inbox else []), version
    html = ""
    for name in ("Subject", "SenderName", "To", "SentOn", "ReceivedTime", "Body", "HTMLBody"):
        try:
            value = getattr(mail, name)
            steps.append(Step(f"Read the email's {name}", True, "ok" if name in ("SentOn", "ReceivedTime") else f"ok, {_length(value)}"))
            if name == "HTMLBody" and isinstance(value, str):
                html = value
        except Exception as e:  # noqa: BLE001
            steps.append(Step(f"Read the email's {name}", False, outlook.describe(e)))
    try:
        found = mail.Attachments
        files = hidden = other = with_id = 0
        for n in range(1, found.Count + 1):
            a = found.Item(n)
            if a.Type != outlook.OL_BY_VALUE:
                other += 1
                continue
            with_id += bool(outlook.attachment_content_id(a))
            if outlook.is_hidden(a):
                hidden += 1
            else:
                files += 1
        steps.append(Step("Read the email's attachments", True,
                          f"{found.Count}: {files} files, {hidden} hidden, {other} other; {with_id} with a content ID (a picture the body can show)"))
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Read the email's attachments", False, outlook.describe(e)))
    # Email layer 0 (release 5.4): what it would find in the body, by counts only.
    hrefs, cids = layer0.read_body(html)
    mailto = sum(h.lower().startswith("mailto:") for h in hrefs)
    safe = sum(layer0.unwrap(h)[1] for h in hrefs)
    steps.append(Step("Email layer 0: the body's links and pictures", bool(html),
                      f"{len(hrefs)} links ({mailto} email addresses, {safe} in Safe Links), {len(cids)} pictures" if html else "no HTML body"))
    try:
        has_save = callable(getattr(mail, "SaveAs", None))
        steps.append(Step("SaveAs is there (used by Add selected Outlook email)", has_save,
                          "yes, not tried here, so no file is left behind" if has_save else "no"))
    except Exception as e:  # noqa: BLE001
        steps.append(Step("SaveAs is there (used by Add selected Outlook email)", False, outlook.describe(e)))
    # Where Outlook keeps it, for its category (release 5.33): the guard doesn't cover these.
    for name, read in (("Read the email's EntryID", lambda: mail.EntryID), ("Read its folder's StoreID", lambda: mail.Parent.StoreID)):
        try:
            steps.append(Step(name, True, f"ok, {_length(read())}"))
        except Exception as e:  # noqa: BLE001
            steps.append(Step(name, False, outlook.describe(e)))
    steps += identifier_steps(mail)
    if scratch is not None:
        try:
            whole = outlook.copy_whole(app, mail, scratch)
            steps.append(Step("Copy the email whole (attached to a new email, never saved)", True, copy_words(whole)))
        except Exception as e:  # noqa: BLE001
            steps.append(Step("Copy the email whole (attached to a new email, never saved)", False, outlook.describe(e)))
    if try_t_mail:
        steps += t_mail_steps(app, mail, reply_to)
    if try_inbox:
        steps += inbox_steps(app, mail)
    if try_category:
        steps += category_steps(mail, app.Session if colour != "None" else None, colour)
    return steps, version


def copy_words(whole: EmailItem) -> str:
    """The copy's line: its size, what reading it without Outlook found, by length or count, its conversation index in
    words, and whether it holds a Message-ID, an In-Reply-To and References (the last two since release 5.105: a reply
    whose subject was changed finds its task by them)."""
    return (f"ok, {len(whole.msg_bytes or b'')} bytes; read without Outlook: text {_length(whole.body)}, "
            f"sender {_length(whole.sender)}, {len(whole.attachments)} attachments; "
            f"conversation index {_index_words(whole.conversation_index)}; Message-ID {'yes' if whole.message_id else 'no'}; "
            f"In-Reply-To {'yes' if whole.in_reply_to else 'no'}; References {'yes' if whole.refs else 'no'}")


def _index_words(index: str) -> str:
    """A conversation index in words for the report: its layout and the key's first 8 characters, never more."""
    k = conversations.key(index)
    return f"{conversations.layout(index)}, key {k[:8]}…" if k else conversations.layout(index)


def identifier_steps(mail: object) -> list[Step]:
    """The email's Outlook identifiers (the knowledge base's stage K8, release 5.101), each by whether it came and how, for
    checks C1 and C2: the conversation index by its layout and its key's first 8 characters, so two emails can be compared
    by eye; the rest by their presence only, since a Message-ID names its sender's mail server."""
    try:
        found, how = outlook.item_identifiers(mail)
    except Exception as e:  # noqa: BLE001 - the report must still be made
        return [Step("Read the email's Outlook identifiers", False, outlook.describe(e))]
    index = str(found.get("conversation_index") or "")
    tracking = found.get("conversation_tracking")
    steps = [Step("Read the email's conversation index (ConversationIndex)", bool(conversations.key(index)),
                  f"{how['conversation_index']}: {_index_words(index)}"),
             Step("Read its ConversationID", bool(found.get("conversation_id")),
                  f"{how['conversation_id']}: " + ("the same GUID as the index's key" if found.get("conversation_id") == conversations.key(index) and index
                                                   else "another value (Outlook's subject fallback, or another layout)" if found.get("conversation_id")
                                                   else "none")),
             Step("Read its conversation index tracking flag", tracking is not None,
                  "not set" if tracking is None else "on" if tracking else "off", info=tracking is None)]
    # Outlook often gives none of these three (the corporate computer's first report, 2026-11-09): not a fault, since the
    # .msg copy is the route DocRepo reads them by, and its line says which it holds (release 5.105).
    for name, label in (("message_id", "Message-ID"), ("in_reply_to", "In-Reply-To"), ("refs", "References")):
        got = bool(found.get(name))
        steps.append(Step(f"Read its {label}", got, f"{how[name]}: yes" if got else "none through Outlook (the copy's line below says whether the .msg has it)",
                          info=not got))
    return steps


def _close(item: object) -> None:
    try:
        item.Close(outlook.OL_DISCARD)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001, S110 - never saved, so nothing is left behind either way
        pass


def _reply_step(name: str, original: object, make: Callable[[], object]) -> Step:
    """Reply to ``original`` (``make``), read the reply's conversation index, close it without saving, and say whether the
    reply's index carries the original's whole index, as a reply in the same conversation does."""
    try:
        parent = conversations.clean_hex(getattr(original, "ConversationIndex", ""))
        reply = make()
    except Exception as e:  # noqa: BLE001
        return Step(name, False, outlook.describe(e))
    try:
        index = conversations.clean_hex(getattr(reply, "ConversationIndex", ""))
        same = conversations.within(index, parent)
        return Step(name, same, f"the reply's index: {_index_words(index)}; "
                                + ("it carries the original's, so it's in the same conversation" if same else
                                   "it doesn't carry the original's" if index and parent else "an index is missing"))
    except Exception as e:  # noqa: BLE001
        return Step(name, False, outlook.describe(e))
    finally:
        _close(reply)


def t_mail_steps(app: object, mail: object | None, reply_to: Path | None, now: datetime | None = None) -> list[Step]:
    """The try-outs for T-mails (the knowledge base's checks C1, C3 and C4, release 5.101). Each email is made, read and
    closed without saving, never shown, saved or sent, so nothing is left behind. Since release 5.105 a second new email
    is given a conversation index by DocRepo, as New T-mail gives one when saving to Drafts doesn't (KB decision 39), and
    read back."""
    steps: list[Step] = []
    try:
        new = app.CreateItem(outlook.OL_MAIL_ITEM)  # type: ignore[attr-defined]
        try:
            index = conversations.clean_hex(getattr(new, "ConversationIndex", ""))
            has = bool(conversations.key(index))
            # None is what Outlook does (the first corporate report): not a fault, New T-mail saves it or gives it one.
            steps.append(Step("Try a new email: its conversation index as soon as it's made (C1)", has,
                              _index_words(index) + ("" if has else ": New T-mail saves it to Drafts, or gives it one (decision 39)"),
                              info=not has))
        finally:
            _close(new)
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Try a new email: its conversation index as soon as it's made (C1)", False, outlook.describe(e)))
    steps.append(_written_step(app, now or datetime.now()))
    if mail is not None:
        steps.append(_reply_step("Try Reply all to the selected email (C1, C3)", mail, lambda: mail.ReplyAll()))  # type: ignore[attr-defined]
        steps.append(filled_reply_step(mail))
    if reply_to is None:
        steps.append(Step("Try Reply all to a saved email (C4)", False, "no saved email to try it on: capture an email first"))
        return steps
    try:
        saved = app.Session.OpenSharedItem(str(reply_to))  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Try Reply all to a saved email (C4)", False, outlook.describe(e)))
        return steps
    try:
        steps.append(_reply_step("Try Reply all to a saved email (C4)", saved, lambda: saved.ReplyAll()))  # type: ignore[attr-defined]
    finally:
        _close(saved)
    return steps


#: The filled-reply try-out's words (release 5.207, KB decision 80): made up, and never sent.
TRY_WORDS = "DocRepo try-out: a reply filled with words.\nThese three lines are made up.\nThe reply is closed without saving."
FILLED_REPLY = "Try a reply filled with words (decision 80)"


def _problems_since(before: list[outlook.Problem]) -> str:
    """The Outlook problems kept since ``before`` (``outlook.PROBLEMS`` as it was), each as its step and code."""
    seen = {id(p) for p in before}
    return "; ".join(f"{p.step}: {p.detail}" for p in outlook.PROBLEMS if id(p) not in seen)


def filled_reply_step(mail: object) -> Step:
    """A Reply all to the selected email, three made-up lines put first as Ask for an update puts its words
    (``outlook.put_words_first``), then closed without saving (the knowledge base's decision 80): how the words went in,
    "editor", "html", "text" or not at all, with each refusal by its step and code. Nothing is shown, saved or sent."""
    mark = list(outlook.PROBLEMS)
    try:
        reply = mail.ReplyAll()  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        return Step(FILLED_REPLY, False, f"no reply was made: {outlook.describe(e)}")
    try:
        how = outlook.put_words_first(reply, TRY_WORDS)
    except Exception as e:  # noqa: BLE001 - put_words_first keeps its own; anything else is said here
        how = ""
        outlook.record_problem("putting the words in the reply", e)
    finally:
        _close(reply)
    refused = _problems_since(mark)
    if how:
        return Step(FILLED_REPLY, True, f"the words went in by the {how}" + (f" (after: {refused})" if refused else "")
                    + "; closed without saving")
    return Step(FILLED_REPLY, False, "the words didn't go in" + (f": {refused}" if refused else "") + "; closed without saving")


#: How many of the Inbox's newest emails the try-out reads (KB decision 79).
INBOX_TRY = 500


def inbox_steps(app: object, mail: object | None, limit: int = INBOX_TRY) -> list[Step]:
    """The Inbox try-out (release 5.207, the knowledge base's decision 79), the default Inbox only (the owner's limit of
    2026-12-02): its item count; the time to read the newest ``limit`` emails' conversation index, time received and place,
    and how many gave each; each read Outlook refused, as a step and a code; and for the selected email, its key's first 8
    characters and how many of those emails share it. Nothing is opened, changed or kept, and no subject, sender,
    recipient or body is read."""
    steps: list[Step] = []
    try:
        folder = outlook.inbox(app)
        steps.append(Step("Find the default Inbox (GetDefaultFolder)", True, "ok"))
    except Exception as e:  # noqa: BLE001
        return [Step("Find the default Inbox (GetDefaultFolder)", False, outlook.describe(e))]
    try:
        steps.append(Step("The Inbox's item count", True, str(int(folder.Items.Count))))  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        steps.append(Step("The Inbox's item count", False, outlook.describe(e)))
    refused: dict[str, str] = {}
    name = f"Read the newest {limit} emails' conversation index, time received and place"
    started = perf_counter()
    try:
        found = outlook.inbox_since(folder, None, limit, refused)
    except Exception as e:  # noqa: BLE001
        steps.append(Step(name, False, outlook.describe(e)))
        return steps
    took = perf_counter() - started
    gave = {"conversation index": sum(bool(conversations.key(f.index)) for f in found),
            "time received": sum(f.received is not None for f in found),
            "EntryID": sum(bool(f.entry_id) for f in found), "store's ID": sum(bool(f.store_id) for f in found)}
    steps.append(Step(name, bool(found) and not refused,
                      f"{len(found)} emails in {took:.2f} s; " + ", ".join(f"{n} gave the {what}" for what, n in gave.items())))
    for field_name, detail in refused.items():
        steps.append(Step(f"Outlook refused an Inbox email's {field_name}", False, detail))
    if mail is None:
        return steps
    try:
        k = conversations.key(outlook.index_of(mail))
        entry = getattr(mail, "EntryID", "")
    except Exception as e:  # noqa: BLE001
        steps.append(Step("The selected email's conversation in the Inbox", False, outlook.describe(e)))
        return steps
    if not k:
        steps.append(Step("The selected email's conversation in the Inbox", False, "the selected email has no conversation key"))
        return steps
    same = sum(conversations.key(f.index) == k for f in found)
    itself = any(f.entry_id and f.entry_id == entry for f in found)
    steps.append(Step("The selected email's conversation in the Inbox", same > 0,
                      f"key {k[:8]}…; {same} of the {len(found)} share it; the selected email itself among them: {'yes' if itself else 'no'}"))
    return steps


def _written_step(app: object, now: datetime) -> Step:
    """A new email given a conversation index by DocRepo (``outlook.give_index``, KB decision 39), read back, and closed
    without saving: whether Outlook takes the index DocRepo writes."""
    name = "Try a new email with an index DocRepo writes (decision 39)"
    try:
        new = app.CreateItem(outlook.OL_MAIL_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        return Step(name, False, outlook.describe(e))
    try:
        back = outlook.give_index(new, now)
        read = conversations.clean_hex(getattr(new, "ConversationIndex", ""))
        ok = bool(conversations.key(read)) and conversations.key(read) == conversations.key(back)
        return Step(name, ok, f"written; Outlook reads back {_index_words(read)}" if read else
                    "written, but Outlook's ConversationIndex reads back none until it's saved")
    except Exception as e:  # noqa: BLE001
        return Step(name, False, outlook.describe(e))
    finally:
        _close(new)


def newest_saved_email(data_root: Path) -> Path | None:
    """The newest capture's saved .msg, for the reply try-out (C4), or None. Read only: Outlook opens it and nothing is
    written to it."""
    from docrepo.captures import capture_folder

    try:
        conn = connect_read_only(data_root)
    except sqlite3.Error:
        return None
    try:
        rows = conn.execute("SELECT c.id, c.saved, e.file FROM capture_emails e JOIN captures c ON c.id = e.capture "
                            "WHERE e.file IS NOT NULL AND c.discarded IS NULL ORDER BY c.saved DESC, e.pos LIMIT 20").fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    for cid, saved, file in rows:
        path = capture_folder(data_root, cid, saved) / file
        if path.is_file():
            return path
    return None


TEST_CATEGORY = "DocRepo test"


def category_steps(mail: object, session: object | None = None, colour: str = "None") -> list[Step]:
    """Add a test category to the email, save it, then put its categories back as they were and save again (release
    5.33). With a ``session`` and a colour, the test category also goes on Outlook's list in that colour, and comes off
    again if it wasn't there before (release 5.33.1). Run only when asked for."""
    steps = []
    if session is not None:
        try:
            categories = session.Categories  # type: ignore[attr-defined]
            had = TEST_CATEGORY.casefold() in {categories.Item(n).Name.casefold() for n in range(1, categories.Count + 1)}
            if not had:
                categories.Add(TEST_CATEGORY, outlook.colour_number(colour))
            steps.append(Step(f"Put {TEST_CATEGORY} on Outlook's list of categories, in {colour}", True, "ok" if not had else "ok, it was there"))
        except Exception as e:  # noqa: BLE001
            had = True  # nothing to take off
            steps.append(Step(f"Put {TEST_CATEGORY} on Outlook's list of categories, in {colour}", False, outlook.describe(e)))
    try:
        was = mail.Categories or ""  # type: ignore[attr-defined]
        steps.append(Step("Read the email's categories", True, f"ok, {len([c for c in was.split(outlook.list_separator()) if c.strip()])} set"))
    except Exception as e:  # noqa: BLE001
        return [Step("Read the email's categories", False, outlook.describe(e))]
    try:
        mail.Categories = outlook.with_category(was, TEST_CATEGORY)  # type: ignore[attr-defined]
        mail.Save()  # type: ignore[attr-defined]
        steps.append(Step(f"Add the category {TEST_CATEGORY} and save", True, "ok"))
    except Exception as e:  # noqa: BLE001
        steps.append(Step(f"Add the category {TEST_CATEGORY} and save", False, outlook.describe(e)))
    try:
        mail.Categories = was  # type: ignore[attr-defined]
        mail.Save()  # type: ignore[attr-defined]
        steps.append(Step("Put the categories back and save", True, "ok"))
    except Exception as e:  # noqa: BLE001
        steps.append(Step("Put the categories back and save", False, outlook.describe(e)))
    if session is not None and not had:
        try:
            session.Categories.Remove(TEST_CATEGORY)  # type: ignore[attr-defined]
            steps.append(Step(f"Take {TEST_CATEGORY} off Outlook's list again", True, "ok"))
        except Exception as e:  # noqa: BLE001
            steps.append(Step(f"Take {TEST_CATEGORY} off Outlook's list again", False, outlook.describe(e)))
    return steps


def security_settings(version: str) -> list[tuple[str, str]]:
    """Outlook's programmatic access settings from the registry, read-only. Only the values that are set are listed."""
    if os.name != "nt":
        return []
    import winreg

    major = ".".join(version.split(".")[:2]) if version else "16.0"
    out = []
    keys = [(rf"Software\Policies\Microsoft\Office\{major}\Outlook\Security", "policy"), (rf"Software\Microsoft\Office\{major}\Outlook\Security", "setting"),
            # Click-to-Run Office (Microsoft 365) keeps the Trust Center's own setting here (mods log round 3, M0063)
            (rf"Software\Microsoft\Office\ClickToRun\REGISTRY\MACHINE\Software\Microsoft\Office\{major}\Outlook\Security", "Click-to-Run setting")]
    for hive_name, hive in (("HKCU", winreg.HKEY_CURRENT_USER), ("HKLM", winreg.HKEY_LOCAL_MACHINE)):
        for path, kind in keys:
            try:
                with winreg.OpenKey(hive, path, 0, winreg.KEY_READ) as key:
                    for name in SECURITY_VALUES:
                        try:
                            value, vtype = winreg.QueryValueEx(key, name)
                        except OSError:
                            continue
                        if vtype != winreg.REG_DWORD:
                            continue
                        meaning = GUARD_MEANING.get(value, "") if name == "ObjectModelGuard" else PROMPT_MEANING.get(value, "") if name.startswith("PromptOOM") else ""
                        out.append((f"{hive_name} {kind}: {name}", f"{value}" + (f" ({meaning})" if meaning else "")))
            except OSError:
                continue
    return out


def log_problems(data_root: Path, now: datetime, days: int = LOG_DAYS, limit: int = LOG_LINES) -> list[str]:
    """Warnings and errors from DocRepo's log in the last ``days``, with the start of each error's traceback, oldest first.
    The log is only read."""
    folder = data_root / "System" / "logs"
    files = sorted(folder.glob("docrepo.log*"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    since = now - timedelta(days=days)
    stamp = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (\w+)\s")
    out: list[str] = []
    keep = False
    tb_lines = 0
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            m = stamp.match(line)
            if m:
                try:
                    when = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    keep = False
                    continue
                keep = when >= since and m.group(2) in ("WARNING", "ERROR", "CRITICAL")
                tb_lines = 0
                if keep:
                    out.append(line)
            elif keep and tb_lines < TRACEBACK_LINES:
                out.append(line)
                tb_lines += 1
    return out[-limit:]


def scrub(text: str, data_root: Path | None) -> str:
    """Shorten paths and take out what names a person or a computer: the data root, the user's folder, the user and
    computer names, servers and shares, and email addresses."""
    swaps = []
    if data_root is not None:
        swaps.append((str(data_root), "<data root>"))
    home = os.path.expanduser("~")
    if home and home != "~":
        swaps.append((home, "%USERPROFILE%"))
    for var, label in (("USERNAME", "<user>"), ("COMPUTERNAME", "<computer>"), ("USERDOMAIN", "<domain>")):
        value = os.environ.get(var, "")
        if len(value) >= 3:
            swaps.append((value, label))
    for old, new in swaps:
        text = re.sub(re.escape(old), new.replace("\\", "\\\\"), text, flags=re.IGNORECASE)
    text = re.sub(r"\\\\[\w.$-]+\\[\w.$ -]+", r"\\\\<server>\\<share>", text)
    return re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "<email address>", text)


def _cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def antivirus_text(name: str, state: int) -> str:
    """One antivirus product as Windows Security Center reports it: its name, on or off, and whether it's up to date.
    ``state`` is Security Center's productState, read by its middle byte (on: 0x10 or 0x11) and low byte (up to date: 0)."""
    on = ((state >> 8) & 0xFF) in (0x10, 0x11)
    current = (state & 0xFF) == 0
    return f"{name}: {'on' if on else 'off'}, {'up to date' if current else 'out of date'}"


def antivirus_status() -> list[str]:
    """The antivirus products Windows Security Center knows of, read-only through WMI on this computer. Outlook's default
    guard asks, or refuses, when none is on and up to date (mods log round 3, M0063). Empty where it can't be read."""
    if os.name != "nt":
        return []
    try:
        import win32com.client  # approved: pywin32

        center = win32com.client.GetObject(r"winmgmts:\\.\root\SecurityCenter2")
        return [antivirus_text(str(p.displayName), int(p.productState)) for p in center.ExecQuery("SELECT displayName, productState FROM AntiVirusProduct")]
    except Exception as e:  # noqa: BLE001 - a server has no Security Center, and WMI can refuse
        log.info("Windows Security Center couldn't be read: %s", type(e).__name__)
        return []


def build_report(data_root: Path | None, now: datetime, drags: Sequence[DragNote] | None,
                 check_outlook: Callable[[], tuple[list[Step], str]] | None = None, drops: Sequence[DropNote] | None = None,
                 t_mails: Sequence[str] | None = None, replies: Sequence[str] | None = None, intake: Sequence[str] | None = None) -> str:
    """The report as Markdown. ``drags`` and ``drops`` are None from the command line, where there's no capture window;
    ``t_mails`` is the running app's watch on Sent Items (release 5.123), None without it; ``replies`` the Replies line
    (release 5.251, decision 1145: ``reply_watch.report``), from the running app or the command line; ``intake`` the email
    intake's lines (release 5.265: ``intake.report``), the same."""
    check_outlook = check_outlook or outlook_check
    lines = ["# DocRepo troubleshooting report", "",
             f"Made {now:%Y-%m-%d %H:%M}. To bring it to the personal computer, copy it (Copy report) or take the file from "
             "System\\diagnostics in the data root. It holds versions, steps, counts and error codes, not email text, names or "
             "addresses, and paths are shortened. Read it through before you send it on.", "",
             "## Computer", "", "| What | Value |", "|---|---|"]
    lines += [f"| {a} | {_cell(b)} |" for a, b in computer()]
    lines += ["", "## Outlook check", "",
              "Each step DocRepo takes to read the email selected in Outlook. Select an email in Outlook before making the report. "
              "If Outlook asks whether to allow access, answer as you would when adding an email.", "",
              "| Step | Result |", "|---|---|"]
    try:
        steps, version = check_outlook()
    except Exception as e:  # noqa: BLE001 - the report must still be made
        steps, version = [Step("The check itself", False, outlook.describe(e))], ""
    lines += [f"| {s.name} | {_cell(s.line())} |" for s in steps]
    settings = security_settings(version)
    lines += ["", "## Outlook's programmatic access settings", ""]
    lines += (["| Where | Value |", "|---|---|", *[f"| {a} | {_cell(b)} |" for a, b in settings]] if settings
              else ["None set in the registry, so Outlook's defaults apply (warn when antivirus is off or out of date)."])
    av = antivirus_status()
    lines += ["", "Antivirus, as Windows Security Center reports it (Outlook's default guard asks, or refuses, when none is on and up to date):",
              "", *([f"- {_cell(a)}" for a in av] or ["- None reported, or Security Center couldn't be read."])]
    lines += ["", "## Drags and pastes in the capture window", ""]
    if drags is None:
        lines.append("Not available from the command line. Use Troubleshooting report in the browse tool's Settings, after dragging an "
                     "email onto the capture window or pasting into it.")
    elif not drags:
        lines.append("None yet since DocRepo started. Drag an email from Outlook onto the capture window, or paste into it, then make "
                     "the report again. If a drag never shows here, Windows didn't let it reach DocRepo.")
    else:
        lines += ["| When | Stage | Taken as | URLs (local files) | Formats |", "|---|---|---|---|---|"]
        lines += [f"| {d.at} | {d.stage} | {d.taken_as or 'text, or nothing'} | {d.urls} ({d.local_files}) | {_cell(', '.join(short_format(f) for f in d.formats)) or 'none'} |"
                  for d in drags]
    lines += ["", "## Links the capture window didn't keep", "",
              "Each one's shape only: its scheme and what came with it, never the address (release 5.66)."]
    if drags is None:
        lines += ["", "Not available from the command line."]
    elif not REFUSED_LINKS:
        lines += ["", "None since DocRepo started."]
    else:
        lines += ["", *[f"- {at} · {shape}" for at, shape in REFUSED_LINKS]]
    lines += ["", "## Drops on DocRepo's own drop target", "",
              "Emails dragged from Outlook (and attachments, and files in zip folders) are taken from the copy the drag carries, "
              "without asking Outlook (release 5.33). Each drop's formats, how each file came, and its size."]
    if drops is None:
        lines += ["", "Not available from the command line."]
    elif not drops:
        lines += ["", "None yet since DocRepo started. Drag an email from Outlook onto the capture window or the pinned window: "
                      "a dashed box appears, and the drop lands there."]
    else:
        lines += ["", "| When | From Outlook | Files (how, bytes) | Not read | Formats |", "|---|---|---|---|---|"]
        lines += [f"| {d.at} | {'yes' if d.outlook else 'no'} | {_cell(', '.join(f'{f} {n}' for f, n in zip(d.forms, d.sizes))) or 'none'} | "
                  f"{_cell('; '.join(d.problems)) or 'none'} | {_cell(', '.join(d.formats)) or 'none'} |" for d in drops]
    lines += ["", "## T-mails waiting to be sent", "",
              "Each T-mail DocRepo opened that it hasn't captured yet, by ID and age, whether DocRepo is watching Outlook's Sent "
              "Items for them, and the last sweep (release 5.123). A T-mail is looked for 14 days.", ""]
    lines += [f"- {_cell(x)}" for x in t_mails] if t_mails is not None else ["Not available from the command line (the running app watches)."]
    lines += progress_lines(drags is not None)
    lines += ["", "## Replies categorised as they arrive", "",
              "Replies to an email Log progress sent, given its task's name as a category as they arrive in the Inbox (release "
              "5.251): the switch, the watch on the default Inbox, the conversations, and the last mark and problem. Counts, "
              "times and codes only.", ""]
    lines += [f"- {_cell(x)}" for x in replies] if replies is not None else ["Not available."]
    lines += ["", "## Email intake", "",
              "Emails pulled from Outlook into captures (release 5.265): the switch, each folder by its place in the list (never "
              "its name), how far each has come, what came of each email, and how long each slice took. Counts, times and "
              "codes only.", ""]
    lines += [f"- {_cell(x)}" for x in intake] if intake is not None else ["Not available."]
    lines += ["", "## Outlook problems since DocRepo started", ""]
    lines += ([f"- {p.at} · {p.step}: {p.detail}" for p in outlook.PROBLEMS] if outlook.PROBLEMS
              else ["None." if drags is not None else "Not available from the command line (they're kept by the running app)."])
    # Today's meetings (release 5.127): each read's filter is only dates, in Windows' own format, which the corporate test checks.
    lines += ["", "## Today's calendar: the last reads", "",
              f"Restrict's date strings for this computer: {outlook.calendar_filter(now.date())}", ""]
    reads = list(outlook.CALENDAR_READS)
    lines += (["| When | Filter | Items | Kept | ms | Problem |", "|---|---|---|---|---|---|"]
              + [f"| {r.at} | {_cell(r.filter) or 'none'} | {r.items} | {r.kept} | {r.ms} | {_cell(r.problem) or 'none'} |" for r in reads]
              if reads else ["None yet." if drags is not None else "Not available from the command line (they're kept by the running app)."])
    if UNCAUGHT:
        lines += ["", "## Errors nothing caught since DocRepo started", "", *[f"- {at} · {what}" for at, what in UNCAUGHT]]
    lines += ["", f"## DocRepo's log: warnings and errors in the last {LOG_DAYS} days", ""]
    found = log_problems(data_root, now) if data_root is not None else []
    lines += (["```", *found, "```"] if found else ["None."])
    return scrub("\n".join(lines) + "\n", data_root)


def save_report(fs: SafeFS, data_root: Path, text: str, now: datetime) -> Path:
    """Save the report as System\\diagnostics\\troubleshooting YYYY-MM-DD HHMM.md, never over an earlier one."""
    folder = data_root / REPORT_DIR
    name = f"troubleshooting {now:%Y-%m-%d %H%M}"
    path, n = folder / f"{name}.md", 2
    while path.exists():
        path, n = folder / f"{name} ({n}).md", n + 1
    return fs.write_text(path, text)
