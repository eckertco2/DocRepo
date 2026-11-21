"""Notes that are only the notes (release 5.201; the design workspace's ``docs/mods/notes-history-plan.md``, decisions 890 to
896): a notes page is a log of what's known about the task, not a log of everything done to it in DocRepo.

**Display only** (decision 890). Nothing written to a notes page changes: its day headings, captions, file lines and
update blocks are still written and kept, and Task.md, search and the agent layer read them as before. What changes is
what the notes page, All notes and a page read in place *draw* while Notes ⋯ → Show what DocRepo added is off (decision
895: one setting for every page and All notes, kept in docs.db's ``app_state``, off until the owner turns it on):

- no day labels and no captions (decisions 892 and 893);
- a run of file and attachment lines is one paperclip mark, its files named in its tooltip (891);
- an update-only capture's block, as DocRepo added it, isn't drawn: its words are the task's History (894). A capture
  that's a Note and an Update is drawn. A block the owner has changed on the page is the owner's words, and is drawn,
  and so are the lines typed after it;
- a change line without what it did, and no set lines or lead lines (894);
- in All notes, no email lines and no grey tags or counts (896).

This module is the part that doesn't touch Qt: the setting, which captures are update-only, and how many of the lines after
a caption are its block as DocRepo added it (``Added``), which the editor and All notes both ask.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import replace

from docrepo import db, notes_page
from docrepo.all_notes import Block
from docrepo.model import Capture, Model
from docrepo.notes_page import Line

#: The ``app_state`` key of Notes ⋯ → Show what DocRepo added: "1" while it's on; off (no row, or "0") by default.
SETTING = "notes_show_added"


def shows_added(conn: sqlite3.Connection) -> bool:
    """Whether Show what DocRepo added is on (decision 895): the pages draw everything, as before release 5.201."""
    return db.get_state(conn, SETTING) == "1"


def update_only(c: Capture | None) -> bool:
    """Whether a capture is an Update and nothing else (decision 894): its types are {"update"}."""
    return c is not None and set(c.types) == {"update"}


def _same(words: str) -> str:
    return " ".join(words.split())


def key(line: Line) -> tuple[str, str, int, str, str]:
    """A page line as two of them are matched: what it is and what it says, spacing aside."""
    return line.kind, _same(line.text), line.level, line.ref, _same(line.did)


def matches(added: Sequence[Line], lines: Sequence[Line]) -> bool:
    """Whether ``lines`` start with ``added``, line for line."""
    return len(lines) >= len(added) and all(key(a) == key(b) for a, b in zip(added, lines, strict=False))


class Added:
    """The blocks DocRepo added to pages for update-only captures, as it added them (``notes_page.block``), each read once:
    in today's words and, for a block written before release 5.150, in its old words, as discarding reads them
    (``notes_page.remove_capture``). Only the lines after its caption are kept: a block with no caption isn't one a
    caption leads, so it's never looked for. ``stories`` reads each capture's words (``content_of``)."""

    def __init__(self, model: Model, stories) -> None:
        self.m, self.stories = model, stories
        self._made: dict[str, list[Capture]] | None = None
        self._blocks: dict[tuple[str, str, bool], list[Line] | None] = {}

    def _made_from(self) -> dict[str, list[Capture]]:
        """The captures made from each capture's words (``from_notes``), so a block is built without reading them all."""
        if self._made is None:
            index: dict[str, list[Capture]] = {}
            for x in self.m.captures.values():
                if x.from_notes:
                    index.setdefault(x.from_notes, []).append(x)
            self._made = index
        return self._made

    def _block(self, capture_id: str, task_id: str, rewrite: bool) -> list[Line] | None:
        """One of an update-only capture's blocks, the lines after its caption: in today's words, or (``rewrite`` False)
        those before release 5.150. None for any other capture, or a block with no caption."""
        k = (capture_id, task_id, rewrite)
        if k not in self._blocks:
            c = self.m.captures.get(capture_id)
            found = None
            if update_only(c) and not c.discarded:
                content = notes_page.typed_content(c, self.stories.content_of(c.id))
                lines = notes_page.lines_of("\n".join(notes_page.block(self.m, self.stories, c, task_id, content, rewrite=rewrite,
                                                                        made_from=self._made_from())))
                while lines and lines[-1].kind == "text" and not lines[-1].text.strip():
                    lines.pop()
                if lines and lines[0].kind == "caption" and lines[0].ref == capture_id:
                    found = lines[1:]
            self._blocks[k] = found
        return self._blocks[k]

    def candidates(self, capture_id: str, task_id: str) -> Iterator[list[Line]]:
        """An update-only capture's block on ``task_id``'s page as DocRepo added it, the lines after its caption: in
        today's words first, then, only if asked for (a page that doesn't match those), in the words before release 5.150."""
        seen: list[list[Line]] = []
        for rewrite in (True, False):
            lines = self._block(capture_id, task_id, rewrite)
            if lines is not None and lines not in seen:
                seen.append(lines)
                yield lines

    def blocks(self, capture_id: str, task_id: str) -> list[list[Line]]:
        """Each of an update-only capture's blocks as DocRepo added it (``candidates``); [] for any other capture."""
        return list(self.candidates(capture_id, task_id))

    def own(self, capture_id: str, task_id: str, after: Sequence[Line]) -> int:
        """How many of the lines after a capture's caption on ``task_id``'s page (``after``) are its block as DocRepo added
        it: all of one of its ``candidates``, matched line for line, spacing aside. 0 for a block the owner has changed, and
        for a capture that isn't update-only."""
        return next((len(a) for a in self.candidates(capture_id, task_id) if matches(a, after)), 0)


def quiet_blocks(model: Model, blocks: list[Block], added: Added) -> list[Block]:
    """All notes' blocks as the quiet page draws them (decisions 894 and 896): an email's block left out; an update-only
    capture's block as DocRepo added it taken off (what was typed after it stays, as a block of its own); a block left with
    no lines left out. The blocks given aren't changed."""
    out: list[Block] = []
    for b in blocks:
        c = model.captures.get(b.capture or "")
        if c is not None and c.source == "outlook_email":
            continue
        if update_only(c):
            n = added.own(c.id, b.page, b.lines)
            if n:
                rest = list(b.lines[n:])
                while rest and rest[0].kind == "text" and not rest[0].text.strip():
                    rest.pop(0)
                if not rest:
                    continue
                b = replace(b, lines=rest)
        out.append(b)
    return out
