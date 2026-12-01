"""Release 5.201's example (the design workspace's notes history plan, decisions 890 to 896): ``notes_example``'s made-up
project with what DocRepo adds to a page besides the notes, saved through DocRepo's own save: an update and nothing else,
a note that's an update too, a note with two links (one described, one with the description DocRepo makes up), and a
picture put on the page. Every name and line here is made up."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from docrepo import edits, notes_page
from docrepo.save import CaptureDraft, FileRow, save_capture
from notes_example import SETTINGS, Example, build

#: A one-pixel PNG, for the picture put on the page.
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5d2fa2c0000000049454e44ae426082")
UPDATE_WORDS = "Crane booked for the 9th; the rigging plan is next."
NOTE_UPDATE_WORDS = "Tyler confirmed vendor B's delivery slot."
FILES_WORDS = "Two drawings for the fan deck."


@dataclass
class Quiet:
    ex: Example
    update_only: str      # an Update capture and nothing else, with words
    note_update: str      # a Note that's an Update too
    with_files: str       # a Note with two links: "Fan deck GA" described, "Panel detail" with a made-up description
    picture: str          # a picture pasted on the project's page


def make(conn, data_root, fs) -> Quiet:
    """``notes_example.build``, then on the project (Thu 12 Nov): the update, the note that's an update, the note with links
    and a picture pasted on its page."""
    ex = build(conn, data_root, fs)

    def save(draft: CaptureDraft, at: datetime) -> str:
        return save_capture(conn, data_root, fs, SETTINGS, draft, at).capture_id

    update_only = save(CaptureDraft(content=UPDATE_WORDS, task=ex.project, types={"update"}, update={"state": "In progress"}),
                       datetime(2026, 11, 12, 8, 30))
    note_update = save(CaptureDraft(content=NOTE_UPDATE_WORDS, task=ex.project, types={"note", "update"}), datetime(2026, 11, 12, 9, 0))
    with_files = save(CaptureDraft(content=FILES_WORDS, task=ex.project,
                                   files=[FileRow("Fan deck GA", "https://example.com/fan-deck-ga", "the general arrangement"),
                                          FileRow("Panel detail", "https://example.com/panel-detail", "")]),
                      datetime(2026, 11, 12, 9, 30))
    at = datetime(2026, 11, 12, 10, 0)
    picture, doc, name = edits.add_page_picture(conn, data_root, fs, SETTINGS, ex.project, PNG, at)
    body = notes_page.get(conn, ex.project) + "\n" + notes_page.item_line("picture", name, doc) + "\n  - The east cell's cracked panel"
    edits.save_page(conn, data_root, fs, ex.project, body, at)  # as the page's editor puts a pasted picture at the caret
    return Quiet(ex, update_only, note_update, with_files, picture)
