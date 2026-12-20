"""File search's records (release 5.42, decision 214): each file and saved email of every task, built with the Task view's
own functions (``docrepo/overview.py``), and each file once. No Qt. Searching them is ``docrepo/finder.py``'s.

Nothing here is vector-based; that's the knowledge base's, later.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from docrepo import overview
from docrepo.model import Model
from docrepo.overview import Record


#: The kinds of record File search lists: ``overview.build`` builds only these for it (release 5.309).
KINDS = ("file", "email")


def records(conn: sqlite3.Connection, model: Model, data_root: Path) -> list[Record]:
    """Every task's files and emails, newest first, and the files and links of unfiled captures (release 5.165). A file on
    several tasks is one row, on the first task that has it. Built once for a Model and kept with it (``Model.memo``,
    release 5.309, decision 1492), so opening File search again with nothing changed builds nothing: a new list each
    time, of the same records, which no one changes."""
    return list(model.memo(f"file_search.records {data_root}", lambda: _build(conn, model, data_root)))


def _build(conn: sqlite3.Connection, model: Model, data_root: Path) -> list[Record]:
    texts = overview.capture_texts(conn, [c.id for c in model.live_captures()])
    seen: set[tuple[str, str]] = set()
    out: list[Record] = []
    for top in model.top_level():
        if top.discarded:
            continue
        for r in overview.build(model, data_root, top.id, texts, kinds=KINDS):
            key = (r.kind, r.id)
            if r.kind in KINDS and key not in seen:
                seen.add(key)
                out.append(r)
    # The files and links of captures with no task (release 5.165, decision 768): what a capture left unfiled is found too.
    out.extend(r for r in overview.unfiled_files(model, data_root, texts) if ("file", r.id) not in seen)
    out.sort(key=lambda r: r.at, reverse=True)
    return out


def task_title(model: Model, r: Record) -> str:
    """Which task a row is on, as each row says: "Unfiled" for a file of a capture with no task (release 5.165)."""
    t = model.tasks.get(r.task)
    return t.title if t else "Unfiled" if not r.task and r.capture else ""
