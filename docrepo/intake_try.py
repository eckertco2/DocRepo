"""``python -m docrepo email-intake --try`` (release 5.262, the design workspace's ``docs/mods/email-intake-plan.md``,
release A, decisions 1189 to 1193): the email intake tried by hand on the corporate computer, with Outlook open, before
release B pulls email on its own. Its numbers set B's slice and whether B's copies need a thread of their own (1192).

For the default Inbox, Sent Items and each folder named on the command line, in that order, it reads up to its count of
the folder's newest items (``outlook.items_since``: each one's kind and time, and each email's conversation index and
place, nothing else), copies each email whole to DocRepo's scratch file with Outlook's own copy (``outlook.save_whole``,
as Add selected Outlook email copies one), and reads that file back (``msg.read``), as ``outlook.copy_whole`` does. Then
it times saving one of those emails as a capture (``save.save_capture``), on a copy of docs.db in memory with a stand-in for
SafeFS that counts the files it would write and writes none, as ``timings`` times a save: nothing is left in the data root
but the scratch file, which Outlook rewrites each time.

Its report holds counts, times and sizes only (decision 1191). The folders are "Inbox", "Sent Items", "folder 1",
"folder 2" and so on, in the order named, never by their names, since it's brought back from the corporate computer; no
subject, sender, address, name or word of an email is printed, kept or logged, and a refusal is kept as its step and its
code, never Outlook's own message about it, which can name the email. The command connects as ``calendar-try`` does, so it
never starts Outlook; and it changes nothing there: each copy's new email is closed without saving, and nothing is moved,
marked read or given a category. ``outlook.email_from_item``, which reads the body through Outlook, is never used.
"""
from __future__ import annotations

import logging
import os
import statistics
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING

from docrepo import outlook

if TYPE_CHECKING:
    from docrepo.config import Settings
    from docrepo.save import EmailItem

log = logging.getLogger(__name__)

#: How many of each folder's newest items are read unless the command says otherwise, and the most it may say: each
#: email's item is held until it's copied, and Outlook limits how many a program holds open at once.
TRY_COUNT = 20
MOST = 100
#: The step a copy that can't be read back is kept under, after Outlook's own (``outlook.COPY_STEPS``).
READ_STEP = "reading the .msg back"
#: Outlook's kinds of item that aren't an email (its OlObjectClass), in words for the report; any other is its number.
KINDS = {45: "post", 46: "report (a read receipt or a delivery report)", 49: "task request", 50: "task update",
         51: "task accepted", 52: "task declined", 53: "meeting request", 54: "meeting cancellation",
         55: "meeting response, declined", 56: "meeting response, accepted", 57: "meeting response, tentative"}
#: How many times each save is timed, after one untimed, as ``timings`` times a save.
SAVE_RUNS = 3


@dataclass
class Folder:
    """One folder, as the try-out found it: counts, times in seconds and sizes in bytes. Never its name, nor anything of
    an email in it."""

    label: str
    found: bool = False
    problem: str = ""  # the step and code it failed at, when it couldn't be read
    held: int | None = None  # its item count, as Outlook gives it
    emails: int = 0
    other: Counter = field(default_factory=Counter)  # what isn't an email, by its class (None when Outlook didn't say)
    refused: list[str] = field(default_factory=list)  # the fields Outlook refused while the items were read
    walk: float = 0.0
    oldest_days: float | None = None
    copied: int = 0
    refusals: Counter = field(default_factory=Counter)  # (step, code): how many
    copies: list[float] = field(default_factory=list)
    reads: list[float] = field(default_factory=list)
    sizes: list[int] = field(default_factory=list)

    @property
    def read(self) -> int:
        """How many items were looked at."""
        return self.emails + sum(self.other.values())


@dataclass(frozen=True)
class SaveTiming:
    """A save of one copied email, timed (milliseconds, the median of ``SAVE_RUNS``): unfiled, and on the task with the
    most captures (None when there's no task with one); or why it wasn't."""

    unfiled_ms: int | None = None
    filed_ms: int | None = None
    captures: int = 0
    problem: str = ""


def _hex(code: int) -> str:
    return f"0x{code:08X}" + (f" ({outlook.HRESULTS[code]})" if code in outlook.HRESULTS else "")


def code_of(error: BaseException) -> str:
    """A refusal as its COM code and inner code, with DocRepo's own words for a code it knows; else the error's kind, and
    for a .msg DocRepo can't read, its own fixed words. Never Outlook's message, which can name the email."""
    from docrepo import msg

    if isinstance(error, msg.MsgError):
        return f"MsgError: {error}"
    args = getattr(error, "args", ())
    if isinstance(error, OSError) or not (args and isinstance(args[0], int)):
        return type(error).__name__
    code = args[0] & 0xFFFFFFFF
    out = _hex(code)
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) > 5 and isinstance(args[2][5], int):
        inner = args[2][5] & 0xFFFFFFFF
        if inner != code:
            out += f", inner {_hex(inner)}"
    return out


def folders(app: object, paths: Sequence[str]) -> list[tuple[str, Callable[[], object | None], str]]:
    """The folders tried, in order, each as its label, how it's found and the time its items are sorted by: the default
    Inbox, Sent Items (by the time sent), then each path named (``outlook.folder_at``), as "folder 1", "folder 2"."""
    return [("Inbox", partial(outlook.inbox, app), "ReceivedTime"), ("Sent Items", partial(outlook.sent_items, app), "SentOn"),
            *((f"folder {n}", partial(outlook.folder_at, app, path), "ReceivedTime") for n, path in enumerate(paths, 1))]


def try_folder(app: object, label: str, find: Callable[[], object | None], time_field: str, count: int, scratch: Path | None,
               now: datetime, clock: Callable[[], float] = perf_counter) -> tuple[Folder, EmailItem | None]:
    """One folder tried: found, its newest ``count`` items read, and each email in them copied whole to ``scratch`` and
    read back, each step timed. Returns what was found, and the first email that copied and read, for the save's timing.
    Every failure is kept as its step and code, and the rest go on."""
    from docrepo import msg

    f = Folder(label)
    try:
        folder = find()
    except Exception as e:  # noqa: BLE001 - COM raises its own errors; kept as a code
        f.problem = f"finding it: {code_of(e)}"
        return f, None
    if folder is None:
        return f, None
    f.found = True
    try:
        f.held = int(folder.Items.Count)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - only a number for the report
        f.held = None
    refused: dict[str, str] = {}
    began = clock()
    try:
        emails = outlook.items_since(folder, time_field, None, count, refused, f.other)
    except Exception as e:  # noqa: BLE001
        f.problem = f"reading its items: {code_of(e)}"
        return f, None
    f.walk = clock() - began
    f.refused, f.emails = sorted(refused), len(emails)
    times = [e.when for e in emails if e.when is not None]
    f.oldest_days = round((now - min(times)).total_seconds() / 86400, 1) if times else None
    first: EmailItem | None = None
    if scratch is None:
        return f, None
    while emails:
        email = emails.pop(0)  # its item let go once it's tried
        steps: list[str] = []
        at = clock()
        try:
            outlook.save_whole(app, email.item, scratch, steps)
        except Exception as e:  # noqa: BLE001 - a refusal: counted by its step and code
            f.refusals[(steps[-1] if steps else outlook.COPY_STEPS[0], code_of(e))] += 1
            continue
        f.copies.append(clock() - at)
        at = clock()
        try:
            data = scratch.read_bytes()
            read = msg.read(data)
        except Exception as e:  # noqa: BLE001
            f.refusals[(READ_STEP, code_of(e))] += 1
            continue
        f.reads.append(clock() - at)
        f.sizes.append(len(data))
        f.copied += 1
        if first is None:
            first = read
    return f, first


def time_save(data_root: Path, settings: Settings, email: EmailItem, now: datetime) -> SaveTiming:
    """How long ``save_capture`` takes to save ``email`` as a capture, as the intake would (``sent_watch.save_sent``'s
    draft): unfiled, then on the task with the most captures. Timed as ``timings`` times a save, so nothing is left in the
    data root: on a copy of docs.db in memory, with ``timings.CountingFS``, which counts the files it would write and writes
    none, and with the log quiet, so it names no capture that was never kept."""
    from docrepo import timings
    from docrepo.layer0 import LinkRules
    from docrepo.model import Model
    from docrepo.save import CaptureDraft, email_rows, save_capture

    data_root = Path(os.path.abspath(data_root))  # SafeFS takes a full path
    try:
        conn = timings.open_read_only(data_root)
    except timings.TimingsError:  # its words name the data root, so they aren't said
        return SaveTiming(problem="docs.db is missing, or at another schema version: start DocRepo once, then try again")
    logging.disable(logging.WARNING)
    try:
        mem = timings.copy_in_memory(conn)
        fs = timings.CountingFS([data_root])
        try:
            busiest, captures = timings.busiest_task(Model(mem))

            def save(task: str | None) -> object:
                draft = CaptureDraft(task=task, types={"note"}, files=email_rows(email, LinkRules.of(settings)))
                return save_capture(mem, data_root, fs, settings, draft, now)

            unfiled, _ = timings._clock(partial(save, None), SAVE_RUNS)
            filed = timings._clock(partial(save, busiest), SAVE_RUNS)[0] if busiest else None
        finally:
            mem.close()
    except Exception as e:  # noqa: BLE001 - said in the report by its kind only
        return SaveTiming(problem=f"the save failed ({type(e).__name__})")
    finally:
        conn.close()
        logging.disable(logging.NOTSET)
    return SaveTiming(_ms(unfiled), _ms(filed) if filed is not None else None, captures)


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _median_ms(values: list[float]) -> str:
    return str(_ms(statistics.median(values))) if values else "–"


def _slowest_ms(values: list[float]) -> str:
    return str(_ms(max(values))) if values else "–"


def _kb(size: float) -> str:
    return f"{size / 1024:,.1f}"


def _kind(kind: int | None) -> str:
    return "class not read" if kind is None else f"{KINDS[kind]} (class {kind})" if kind in KINDS else f"class {kind}"


def _found(f: Folder) -> str:
    return "yes" if f.found and not f.problem else "yes, then failed" if f.found else "failed" if f.problem else "no"


def report(how: str, count: int, tried: list[Folder], email_from: str, email: EmailItem | None, saved: SaveTiming | None,
           scratch_ok: bool = True) -> list[str]:
    """The report's lines: counts, times and sizes, each folder by its label only."""
    from docrepo import __version__

    named = len(tried) - 2
    lines = ["# email-intake --try", "", f"- DocRepo {__version__}",
             f"- Outlook found ({how}); nothing in it is changed: each copy's new email is closed without saving, and nothing "
             "is moved, marked read or given a category",
             f"- Up to {count} of each folder's newest items read; each email copied whole to DocRepo's scratch file with "
             "Outlook's own copy, then read back as Add selected Outlook email reads it",
             "- The folders: the Inbox, Sent Items" + (f", and {named} named on the command line, as folder 1 to folder {named}, "
                                                       "in the order named" if named > 1 else
                                                       ", and 1 named on the command line, as folder 1" if named == 1 else ""),
             "- Counts, times and sizes only: no folder's name, and no subject, sender, address, name or words of an email", ""]
    if not scratch_ok:
        lines += ["- Nothing was copied: DocRepo's scratch file can't be written in the data root", ""]
    lines += ["| Folder | Found | Items in it | Items read | Emails | Not email | Oldest email read, days | Copied | Refused |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for f in tried:
        if not f.found or f.problem and not f.read:
            lines.append(f"| {f.label} | {_found(f)} | {f.held if f.held is not None else '–'} | – | – | – | – | – | – |")
            continue
        lines.append(f"| {f.label} | {_found(f)} | {f.held if f.held is not None else 'not given'} | {f.read} | {f.emails} | "
                     f"{sum(f.other.values())} | {f.oldest_days if f.oldest_days is not None else '–'} | {f.copied} | "
                     f"{sum(f.refusals.values())} |")
    lines += ["", "## Times and sizes", "",
              "| Folder | Reading the items, ms | Copy, median ms | Copy, slowest ms | Read back, median ms | Read back, slowest ms "
              "| .msg, median KB | .msg, largest KB |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    lines += [f"| {f.label} | {_ms(f.walk)} | {_median_ms(f.copies)} | {_slowest_ms(f.copies)} | {_median_ms(f.reads)} | "
              f"{_slowest_ms(f.reads)} | {_kb(statistics.median(f.sizes)) if f.sizes else '–'} | "
              f"{_kb(max(f.sizes)) if f.sizes else '–'} |" for f in tried if f.found and not f.problem]
    others = [f"- {f.label}: " + "; ".join(f"{_kind(k)}: {n}" for k, n in sorted(f.other.items(), key=lambda x: (x[0] is None, x[0] or 0)))
              for f in tried if f.other]
    lines += ["", "## Not email, by kind", "", *(others or ["- none"])]
    refusals = [f"| {f.label} | {step} | {code} | {n} |" for f in tried for (step, code), n in sorted(f.refusals.items())]
    lines += ["", "## Copies refused, by step and code", ""]
    lines += ["| Folder | Step | Code | How many |", "|---|---|---|---:|", *refusals] if refusals else ["- none"]
    fields = [f"- {f.label}: {', '.join(f.refused)}" for f in tried if f.refused]
    lines += ["", "## Fields Outlook refused while the items were read", "", *(fields or ["- none"])]
    problems = [f"- {f.label}: {f.problem}" for f in tried if f.problem]
    lines += ["", "## Folders that failed", "", *problems] if problems else []
    lines += ["", "## Saving one of them as a capture", ""]
    if email is None or saved is None:
        lines.append("- Not measured: no email was copied and read back")
    else:
        lines += ["- On a copy of docs.db in memory, with a stand-in for its file writes that counts them and writes none, as "
                  "`timings` times a save: nothing is left in the data root",
                  f"- The email: the newest that copied from {email_from}; its .msg {_kb(len(email.msg_bytes or b''))} KB, "
                  f"{len(email.attachments)} attachment{'' if len(email.attachments) == 1 else 's'}"
                  + (f" ({'its' if len(email.attachments) == 1 else 'their'} text isn't read in this timing, as "
                     f"{'its file isn' if len(email.attachments) == 1 else 'their files aren'}'t written)" if email.attachments else "")]
        if saved.problem:
            lines.append(f"- Not measured: {saved.problem}")
        else:
            lines.append(f"- Unfiled, as the intake would save one no open task's conversation holds: {saved.unfiled_ms} ms "
                         f"(the median of {SAVE_RUNS}, after one untimed)")
            lines.append(f"- On the task with the most captures ({saved.captures:,}), as one filed by its conversation would be: "
                         + (f"{saved.filed_ms} ms" if saved.filed_ms is not None else "not measured, as no task has a capture"))
    return [*lines, ""]


def run(app: object, how: str, paths: Sequence[str], count: int, scratch: Path | None, data_root: Path, settings: Settings,
        now: datetime | None = None, clock: Callable[[], float] = perf_counter) -> list[str]:
    """The try-out on the running Outlook ``app`` (found ``how``): each folder in turn (``try_folder``), then one copied
    email's save timed (``time_save``). Returns the report's lines (``report``); one line in DocRepo's log, counts only."""
    now = now or datetime.now()
    tried: list[Folder] = []
    first: tuple[str, EmailItem] | None = None
    for label, find, time_field in folders(app, paths):
        f, email = try_folder(app, label, find, time_field, count, scratch, now, clock)
        tried.append(f)
        if first is None and email is not None:
            first = (label, email)
    saved = time_save(data_root, settings, first[1], now) if first else None
    log.info("email-intake --try: %d folders, %d found, %d items read, %d emails, %d copied, %d refused", len(tried),
             sum(f.found for f in tried), sum(f.read for f in tried), sum(f.emails for f in tried),
             sum(f.copied for f in tried), sum(sum(f.refusals.values()) for f in tried))
    return report(how, count, tried, first[0] if first else "", first[1] if first else None, saved, scratch is not None)
