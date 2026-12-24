"""A document Copilot wrote for a meeting's task, saved on it as a Word file (release 5.315; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, decision 1532). No Qt.

The words are an LLM's: data. They reach the file only as ``mail_words`` reads them, plain runs of text with a bold and an
italic flag, in Word's own Title, Heading, List and Normal styles (``docx_bytes``). No link, field, picture, macro or
outside reference is ever made, and a tag or an address in them is only words.

``save`` writes the file into its task's ``Files`` folder through ``safe_fs.write_copy``, named from the title and never over
another file, then keeps it as a document on the task's own item capture, as ``meeting_record.keep`` keeps a record:
described as written by Copilot and not reviewed, its text read for search. It's written before anything is kept, so a file
that can't be written leaves nothing behind that names it.
"""
from __future__ import annotations

import io
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from docrepo import mail_words, transcripts
from docrepo import request_pass as rp
from docrepo.config import Settings
from docrepo.handover import safe_name
from docrepo.model import Model
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: How much of a title names the file.
NAME_CHARS = 80
#: How many names are tried when another file takes one while it's being saved.
TRIES = 5


class DocumentError(ValueError):
    """A document that can't be saved, with a sentence saying why; nothing was kept."""


@dataclass
class Saved:
    """A document saved: its file's name, its document's ID, what went wrong beside it, and docs.db as it is after."""

    name: str
    document: str
    problems: list[str] = field(default_factory=list)
    model: Model | None = None


def docx_bytes(title: str, words: str, at: datetime) -> bytes:
    """The Word file: the title, then the words as ``mail_words`` reads them, a list's items in Word's list styles to two
    levels, each numbered list starting at its own first number, and a small bold line as a heading."""
    import docx

    title = mail_words.one_line(title) or "Document"
    document = docx.Document()
    about = document.core_properties
    about.title, about.author, about.comments, about.created, about.modified = title, "Copilot, from DocRepo", "", at, at
    document.add_paragraph(title, style="Title")
    numbered: dict[int, Any] = {}  # the numbered lists open, by level
    for b in mail_words.read(words):
        if b.kind == mail_words.BLANK:
            continue  # Word's own spacing sits between paragraphs
        if b.kind not in mail_words.ITEMS:
            numbered.clear()
            _runs(document.add_paragraph(style="Heading 2" if b.kind == mail_words.HEAD else "Normal"), b)
            continue
        bullet = b.kind == mail_words.BULLET
        style = ("List Bullet" if bullet else "List Number") + (" 2" if b.level > 1 else "")
        p = document.add_paragraph(style=style)
        for level in [k for k in numbered if k > b.level or (bullet and k == b.level)]:
            del numbered[level]  # a list under an item above, or one a bullet ended, starts again
        if not bullet:
            if b.level not in numbered:
                numbered[b.level] = _new_list(document, style, b.number)
            p.paragraph_format.element.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = numbered[b.level]
        _runs(p, b)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _runs(paragraph: Any, block: mail_words.Block) -> None:
    head = block.kind == mail_words.HEAD
    for s in block.spans:
        run = paragraph.add_run(s.text)
        run.bold, run.italic = (None if head else s.bold or None), s.italic or None


def _new_list(document: Any, style: str, start: int) -> int:
    """A numbered list of its own in the file, starting at ``start``: Word would otherwise carry on from the last one."""
    numbering = document.part.numbering_part.numbering_definitions._numbering
    of_style = document.styles[style].element.pPr.numPr.numId.val
    abstract = numbering.num_having_numId(of_style).abstractNumId.val
    num = numbering.add_num(abstract)
    num.add_lvlOverride(ilvl=0).add_startOverride(max(1, start))
    return num.numId


def description(model: Model, meeting_id: str) -> str:
    """"Written by Copilot from <meeting>, not reviewed" (decision 1532)."""
    m = model.tasks.get(meeting_id)
    return f"Written by Copilot from {' '.join(m.title.split()) if m is not None else meeting_id}, not reviewed"


def _holder(model: Model, f: rp.FollowUp) -> str:
    """The capture the file is kept on: the task's own item capture, else its newest one."""
    c = model.captures.get(f.capture)
    if c is not None and not c.discarded:
        return c.id
    on = sorted((c for c in model.live_captures() if c.task == f.task), key=lambda c: (c.saved, c.id))
    if not on:
        raise DocumentError(f"{f.task} has no capture to keep a document on.")
    return on[-1].id


def save(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, model: Model, meeting_id: str, f: rp.FollowUp,
         asked: str, digest: str, draft: rp.DocumentDraft, at: datetime) -> Saved:
    """**Save to the task**: the draft as a Word file in its task's Files, kept as a document there, and the card marked saved.
    ``asked`` and ``digest`` are the run and the draft it is. Raises ``DocumentError`` with nothing kept."""
    from docrepo import captures, edits, search
    from docrepo import save as saving

    t = model.tasks.get(f.task)
    if t is None or t.discarded:
        raise DocumentError(f"There's no task {f.task}.")
    holder = _holder(model, f)
    data = docx_bytes(draft.subject, draft.words, at)
    wanted = f"{safe_name(mail_words.one_line(draft.subject) or "Document", NAME_CHARS)}.docx"
    taken = captures.files_taken(conn, data_root, f.task)
    for _ in range(TRIES):
        name = captures.free_name(wanted, taken)
        try:
            path = fs.write_copy(transcripts.path_of(data_root, f.task, name), data)
            break
        except FileExistsError:
            taken.add(name)
        except OSError as e:
            raise DocumentError(f"The document couldn't be saved ({type(e).__name__}).") from e
    else:
        raise DocumentError("The document couldn't be saved: its name is taken.")
    with saving.transaction(conn):
        doc = captures.add_document(conn, name=name, description=description(model, meeting_id), capture=holder)
        captures.link_document(conn, holder, doc, save_a_copy=True, extract=True)
        captures.add_saved_copy(conn, task=f.task, name=name, document=doc, from_capture=holder)
        rp.kept_saved(conn, meeting_id, f.task, asked, digest, doc, at)
    problems: list[str] = []
    result = saving.SaveResult(None, None, None, [], [], "")
    saving._record_text(conn, data_root, fs, settings, doc, path, result)
    problems += result.problems
    search.index_items(conn, data_root, documents=[doc])
    after = edits.write_touched_pages(conn, data_root, fs, at, problems, [f.task], model)
    log.info("document for %s saved as %s on %s", f.task, doc, holder)
    return Saved(name, doc, problems, after)
