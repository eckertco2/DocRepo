"""Files on the workspace's made-up work (release 5.275, the work window's Files, At hand and a file's card): a saved tie-in
list and an older one kept by Replace it, a link to its newest revision on a team site, a linked pump curve, an email's
attachment on Rig the east cell first, a folder and a Teams channel on the project, and a reference field's link, beside
the link in Crane for the fan lift's notes. Recorded with DocRepo's own calls, no file written. Every name and address here
is made up."""
from __future__ import annotations

from dataclasses import dataclass

from docrepo import captures, tasks
from notes_example import SETTINGS
from workspace_example import AT, Work, make

SHEET_LINK = "https://example.sharepoint.com/sites/line2/Shared%20Documents/Tie-in%20list%20rev%20C.xlsx"
TEAMS = "https://teams.microsoft.com/l/channel/19%3aabc%40thread.tacv2/Piping?groupId=1"
REFS = {"Work order": "https://wo.example.com/{}"}


@dataclass
class Files:
    work: Work
    rev_b: int      # the saved tie-in list, rev B
    rev_b_doc: str
    rev_a: int      # its older one, kept by Replace it
    rev_c: str      # a link to rev C on the team site
    pump: str       # a linked pump curve
    weld: str       # an email's attachment, on Rig the east cell first
    drawings: str   # a folder, on the project
    teams: str      # a Teams channel, on the project


def note(conn, task: str, saved: str, title: str = "Files", source: str = "typed", page_made: bool = False) -> str:
    return captures.add_capture(conn, saved=saved, source=source, types=["note"], title=title, task=task, page_made=page_made)


def doc(conn, capture: str, name: str, original: str | None = None, description: str | None = None, held: bool = False) -> str:
    d = captures.add_document(conn, name=name, description=description, original=original, capture=None if original else capture)
    captures.link_document(conn, capture, d, save_a_copy=held, extract=False)
    return d


def make_files(conn, root, fs) -> Files:
    w = make(conn, root, fs)
    c1 = note(conn, w.crane, "2026-10-01 09:00:00", "The tie-in list")
    rev_b_doc = doc(conn, c1, "Tie-in list rev B.xlsx", "C:\\Work\\Tie-in list rev B.xlsx", held=True)
    rev_b = captures.add_saved_copy(conn, task=w.crane, name="2026-10-01 Tie-in list rev B.xlsx", document=rev_b_doc, from_capture=c1)
    c0 = note(conn, w.crane, "2026-08-03 10:00:00", "The first tie-in list")
    rev_a_doc = doc(conn, c0, "Tie-in list rev A.xlsx", "C:\\Work\\Tie-in list rev A.xlsx", held=True)
    rev_a = captures.add_saved_copy(conn, task=w.crane, name="2026-08-03 Tie-in list rev A.xlsx", document=rev_a_doc, from_capture=c0,
                                    replaced="2026-10-01", old=True)
    pump = doc(conn, c1, "Pump curve rev B.pdf", "\\\\fileserver\\eng\\Pump curve rev B.pdf", "The vendor's curve for the new pump")
    c3 = note(conn, w.crane, "2026-10-05 14:00:00", "The live list")
    rev_c = doc(conn, c3, "Tie-in list rev C.xlsx", SHEET_LINK, "The tie-in list the contractor marks up each week.")
    mail = note(conn, w.rig, "2026-10-02 11:00:00", "Weld map", source="outlook_email")
    captures.add_email(conn, mail, 0, file="Weld map.msg", subject="Weld map", sender="Dana Ortiz <dana@example.com>",
                       sent="2026-10-02 10:58:00", description=None)
    weld = doc(conn, mail, "Weld map.xlsx")
    c4 = note(conn, w.project, "2026-09-20 08:00:00", "Where things are")
    drawings = doc(conn, c4, "Drawings", "\\\\fileserver\\eng\\Drawings\\")
    teams = doc(conn, c4, "Piping channel", TEAMS)
    tasks.update_task(conn, SETTINGS, w.project, at=AT, via="test", references={"Work order": "WO-12"})
    return Files(w, rev_b, rev_b_doc, rev_a, rev_c, pump, weld, drawings, teams)
