"""``python -m docrepo email-try``: formatted words in Outlook, two ways (release 5.310; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, decision 1497). No Qt.

Run by hand on the corporate computer before release 5.311 puts a meeting email's bold, bullets and headings into Outlook,
to see which way keeps the words' look and the owner's signature. It opens two new emails, addressed to nobody, "DocRepo
try-out: A" and "B", with the same made-up words, and leaves both open for the owner to look at and close:

- **A** puts them in through ``HTMLBody``, just inside the body, before the signature (``outlook.html_first``).
- **B** writes them as a small HTML file in DocRepo's own folder (``FILE``) and has Word, the email's editor, put that in at
  the very start (``Range(0, 0).InsertFile``).

It never sends or saves either (Outlook's own AutoSave may put one in Drafts while it's open), and never starts Outlook.

The report says for each: whether it worked, or its error; how long it took; whether the words are there; and whether what
Outlook wrote before them, the signature, is still there below. The signature is read only to compare it with itself
afterwards, and none of its words are printed, kept or logged; an error's own message has any address or path taken out.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

from docrepo import outlook
from docrepo.config import app_dir
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: The HTML file B gives Word, in DocRepo's own folder (``%LOCALAPPDATA%\\DocRepo``), written when it isn't there yet.
FILE = "email-try.htm"
#: The first words of the try-out's own text, to find it in the email again.
MARK = "Made-up words from DocRepo's try-out."
#: The words, as release 5.311's emails would have them: paragraphs, bold and italic, a small bold head, bullets on two
#: levels and a numbered list, in Outlook's own paragraph style with no font or size of its own.
WORDS = (
    f"<p class=MsoNormal>{MARK}</p>"
    "<p class=MsoNormal>&nbsp;</p>"
    "<p class=MsoNormal>The seal on <b>P-204A</b> was weeping at the gland, and its flush line was <i>partly</i> blocked.</p>"
    "<p class=MsoNormal>&nbsp;</p>"
    "<p class=MsoNormal><b>Follow-ups</b></p>"
    "<ul><li class=MsoNormal>Dana: the rigging plan<ul><li class=MsoNormal>the crane's reach</li>"
    "<li class=MsoNormal>the lift's date</li></ul></li><li class=MsoNormal>Mike: the V-110 packing</li></ul>"
    "<ol><li class=MsoNormal>Drain the line.</li><li class=MsoNormal>Change the seal.</li></ol>"
    "<p class=MsoNormal>Thanks,</p>"
    "<p class=MsoNormal>&nbsp;</p>"
)
#: The same words as a file of their own: plain ASCII, so no reader can take its letters for others.
PAGE = f'<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"></head><body>{WORDS}</body></html>\n'
#: What each way is called in the report.
WAYS = {"A": "through HTMLBody", "B": "through Word's InsertFile"}
FORMATS = {1: "plain text", 2: "HTML", 3: "rich text"}
#: A path in an error's message: a drive's or a share's, to its end or its quote.
_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\"'<>|\r\n]*")


def html_file(fs: SafeFS) -> Path:
    """B's HTML file, in DocRepo's own folder, through ``SafeFS.write_copy``, which writes bytes and never over a file: the
    one there is used when it holds these words, else the next free name is written."""
    n = 1
    while True:
        path = app_dir() / (FILE if n == 1 else f"{Path(FILE).stem} ({n}){Path(FILE).suffix}")
        if not path.exists():
            return fs.write_copy(path, PAGE.encode("ascii"))
        if path.read_bytes() == PAGE.encode("ascii"):
            return path
        n += 1


def _said(error: BaseException) -> str:
    """An error in words safe to carry: ``outlook.describe``'s, with any path taken out (Word names the file it couldn't
    put in, and a path here has the owner's Windows name in it)."""
    return _PATH.sub("<a path>", outlook.describe(error))


def _texts(item: object) -> dict[str, str]:
    """The email's text as Word, its editor, has it and as Outlook gives its body, each with its spacing evened out; one
    that can't be read is left out. Never printed, kept or logged."""
    reads: dict[str, Callable[[], object]] = {
        "editor": lambda: item.GetInspector.WordEditor.Content.Text,  # type: ignore[attr-defined]
        "body": lambda: item.Body,  # type: ignore[attr-defined]
    }
    out: dict[str, str] = {}
    for name, read in reads.items():
        try:
            out[name] = "\n".join(" ".join(line.split()) for line in str(read() or "").splitlines() if line.strip())
        except Exception as e:  # noqa: BLE001 - COM raises its own errors; the other way may still read it
            log.info("Outlook: email-try couldn't read the email's text (%s)", type(e).__name__)
    return out


def _signature(before: dict[str, str], after: dict[str, str]) -> str:
    """Whether what Outlook had written, the signature, is still there below the words: said in counts, never its words."""
    how = next((k for k in before if k in after), None)
    if how is None:
        return "couldn't be read, so look at it yourself"
    lines = before[how].split("\n") if before[how] else []
    if not lines:
        return "none was there to keep"
    now = after[how].split("\n")
    kept = [now.index(line) for line in lines if line in now]
    if len(kept) < len(lines):
        return f"not all there: {len(kept)} of its {len(lines)} lines"
    words = next((i for i, line in enumerate(now) if MARK in line), None)
    if words is None:
        return "still there"
    return "still there, below the words" if words < min(kept) else "still there, but not below the words"


def _through_html(item: object) -> None:
    item.HTMLBody = outlook.html_first(item.HTMLBody or "", WORDS)  # type: ignore[attr-defined]


def _try_one(app: object, name: str, put: Callable[[object], None], clock: Callable[[], float]) -> list[str]:
    """One email: made, shown so Outlook writes its signature, and the words put in. Its lines for the report. It's left open
    whether or not the words went in; only one Outlook couldn't show is closed, unsaved."""
    lines = [f"## {name}. {WAYS[name][0].upper()}{WAYS[name][1:]}", ""]
    try:
        item = app.CreateItem(outlook.OL_MAIL_ITEM)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001 - COM raises its own errors; said in the report
        return [*lines, f"- Not tried: Outlook didn't make a new email. {_said(e)}", ""]
    try:
        item.Subject = f"DocRepo try-out: {name}"
        item.Display()
    except Exception as e:  # noqa: BLE001
        outlook._close_unsaved(item)
        return [*lines, f"- Not tried: Outlook didn't open the new email. {_said(e)}", ""]
    before = _texts(item)
    began = clock()
    problem = ""
    try:
        put(item)
    except Exception as e:  # noqa: BLE001 - what the try-out is for
        problem = _said(e)
    ms = round((clock() - began) * 1000)
    after = _texts(item)
    there = any(MARK in text for text in after.values())
    try:
        kind = FORMATS.get(item.BodyFormat, "not known")
    except Exception:  # noqa: BLE001 - only a detail
        kind = "not known"
    log.info("Outlook: email-try %s %s, %d ms", name, "failed" if problem else "worked", ms)
    return [*lines,
            f"- {f'Failed: {problem}' if problem else 'Worked'}, in {ms} ms",
            f"- The words: {'there' if there else 'not found in the email' if after else 'couldn’t be read, so look yourself'}",
            f"- Your signature: {_signature(before, after)}",
            f"- The email's format: {kind}", ""]


def run(fs: SafeFS, clock: Callable[[], float] = perf_counter) -> str:
    """The try-out (see the module's notes): both emails opened and left open; the report's text. Raises ``OutlookError``
    when Outlook can't be reached, so the command says so and ends."""
    from docrepo import __version__

    try:
        app, how = outlook.connect(quiet=True)
    except outlook.OutlookError as e:
        if e.step == "finding Outlook":
            raise outlook.OutlookError("Outlook isn't open. Open classic Outlook, then run email-try again.", e.step, e.detail) from e
        raise
    try:
        version = str(app.Version)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - only a detail
        version = "not given"

    page: Path | OSError
    try:
        page = html_file(fs)  # written before B's clock starts
    except OSError as e:  # B says so; A doesn't need it
        page = e

    def through_file(item: object) -> None:
        if isinstance(page, OSError):
            raise page
        item.GetInspector.WordEditor.Range(0, 0).InsertFile(str(page))  # type: ignore[attr-defined]

    lines = ["# email-try", "", f"- DocRepo {__version__}", f"- Outlook {version}, found ({how}); nothing is sent or saved", ""]
    lines += _try_one(app, "A", _through_html, clock)
    lines += _try_one(app, "B", through_file, clock)
    return "\n".join(lines)
