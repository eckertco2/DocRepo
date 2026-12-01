"""Asking at Save about a file DocRepo holds already, or likely a version of one (release 5.206, the design workspace's
docs/mods/workspace-files-plan.md, decisions 915 and 916, as the data-safety review of 2026-11-30 ruled).

``check`` runs in ``CaptureWindow.save``, after the fields are checked and before anything is written, so every window that
saves through it asks: the full window, the pinned window's Ctrl+Enter, drops on Today and Find files, and the workspace's
drop box (release 5.205). For each row that matches (``docrepo.duplicates``: the same file first, then the newest likely
version), DocRepo's own dialog names the new file and the one it matches, with its task and day, and offers three answers:
**Use the one there**, **Replace it** (only for a row being saved whose match is a saved file DocRepo holds) and **Keep
both**. Enter gives Use the one there only for the same bytes in a saved file that's there on disk, and Keep both for any
other match. Esc stops the save, and the window keeps the capture.

An answer is good for the Save it was given in: every Save that still matches asks again. One kept on a row (a refused
save, or a draft brought back by Save's Undo) is only the next question's default, and a kept Use the one there only when
the file is still the same bytes in a saved file that's there. With no task picked nothing is asked,
and nothing a row carries is applied. A path DocRepo couldn't reach when it was added is passed over, as a link is: it's
only linked, and there's nothing to compare (``duplicates.incoming``, release 5.214, decision 925). Saves with no window (Log progress's email, a T-mail's sent copy, filing, Make it a
task) never ask: they keep both, as before.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import TYPE_CHECKING

from docrepo import duplicates
from docrepo.dates import short
from docrepo.duplicates import BOTH, REPLACE, SAME, USE, Incoming, Match
from docrepo.model import Model
from docrepo.save import CaptureDraft
from docrepo.ui import confirm

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from docrepo.ui.capture_window import CaptureWindow

log = logging.getLogger(__name__)

#: The dialog's three buttons (decision 916), as ``confirm`` lays them out: Keep both, Replace it, Use the one there.
VERBS = confirm.Verbs("Use the one there", "Keep both", other="Replace it")
#: Each button's answer, and back.
_ANSWER = {confirm.YES: USE, confirm.OTHER: REPLACE, confirm.NO: BOTH}
_BUTTON = {v: k for k, v in _ANSWER.items()}
#: How a held file came to be there, in the dialog's words.
_HOW = {"Saved file": "saved", "Linked file": "linked", "Email attachment": "an email's attachment from"}


def words(found: Match, new: Incoming, m: Model, today: date, replace: bool = True) -> tuple[str, str]:
    """The dialog's title and sentence: the new file and the one it matches, by name, task and day, and what each answer
    does. Replace it is said only when it's offered."""
    h = found.held
    task = m.task(h.task).title if h.task in m.tasks else "a task"
    day = f", {_HOW.get(h.kind, 'added')} {short(date.fromisoformat(h.day), today)}" if h.day else ""
    where = f"{h.name}, on {task}{day}"
    if found.kind == SAME:
        title = f"DocRepo has {new.name} already"
        said = f"It's the same file as {where}." if found.by_hash else f"It has the same name and size as {where}."
    else:
        title = f"Is {new.name} a new version?"
        said = f"It looks like a version of {where}."
    what = ["Use the one there links this capture to that file, with no new copy."]
    if replace:
        what.append("Replace it puts this one in its place and keeps that one in _old versions.")
    what.append("Keep both keeps the two.")
    return title, f"{said}\n\n{' '.join(what)}"


def ask(parent: QWidget | None, found: Match, new: Incoming, m: Model, today: date, replace: bool = True, default: str = BOTH) -> str:
    """Ask about one row: ``USE``, ``REPLACE`` or ``BOTH``, or "" when the owner closed the question with Esc. ``default`` is
    filled and on Enter (Keep both when it's Replace it and that isn't offered)."""
    title, text = words(found, new, m, today, replace)
    verbs = VERBS if replace else confirm.Verbs(VERBS.yes, VERBS.no)
    if default == REPLACE and not replace or default not in _BUTTON:
        default = BOTH
    return _ANSWER.get(confirm.choose(parent, title, text, verbs, _BUTTON[default]), "")


def check(window: CaptureWindow, draft: CaptureDraft) -> bool:
    """Ask, once for each of the draft's rows that matches a file of its project, and keep each answer on its row for this
    Save. Every row's answer is cleared first: one it carried (a refused save, a draft) is only its question's default, when
    the question is about the same document. False when a question was closed with Esc: the save stops, and the rows keep
    what they carried. Then the rows' descriptions are read again, so a row answered Use the one there or Replace it keeps
    its own rather than the first file's (the review's ruling 9)."""
    before = [(row, row.answer, row.match) for row in draft.files]
    for row in draft.files:
        row.answer, row.match = "", None
    if not draft.task or draft.from_capture:
        return True  # no project: nothing is asked, and nothing a row carried applies
    m = window.ctx.model()
    root = window.ctx.data_root
    today = window.ctx.now().date()
    parent = window.pin_window if window.pinned and window.pin_window is not None else window
    held: list[duplicates.Held] | None = None
    asked = []
    replaced: set[str] = set()  # documents a row answered Replace it for: another row can't replace them too
    for row, was, was_about in before:
        new = duplicates.incoming(row, root)
        if new is None:
            continue
        if held is None:
            held = duplicates.held_files(m, draft.task)
        found = duplicates.match(new, held, m) if held else None
        if found is None:
            continue
        doc = found.held.document
        replace = duplicates.offers_replace(found, new) and doc not in replaced
        now = duplicates.default_answer(found, root)
        # A carried answer about the same document is Enter's, but a carried Use the one there only when it would be anyway:
        # the file may have changed since, and Use the one there would leave it unsaved (the second review of 2026-11-30, 3).
        default = was if was and was_about == doc and (was != USE or now == USE) else now
        answer = ask(parent, found, new, m, today, replace, default)
        if not answer:
            for r, a, about in before:
                r.answer, r.match = a, about
            log.info("save stopped at the question about a file DocRepo holds already")
            return False
        row.answer, row.match = answer, doc
        asked.append(row)
        if answer == REPLACE:
            replaced.add(doc)
    if asked:
        log.info("files DocRepo holds already: %s", ", ".join(f"{r.match} {r.answer}" for r in asked))
        window._file_rows()  # the descriptions again: a row answered Use the one there or Replace it keeps its own
    return True
