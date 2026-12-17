"""Files: a card for every file, ``Documents\\<ID>\\card.md``, a project's every file, ``Project files.md``, and Project.md's
Files (release 5.254; the design workspace's ``docs/mods/agent-map-plan.md``, decision 1187), without Qt. Over the sample
root and files made in the test: an email's attachment kept with its capture and one saved on a task, a linked file, a
folder, a link and a picture pasted on a notes page. Every name and address here is made up."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

from docrepo import agent_pack, captures, edits, file_cards, meeting_page, msg, pins, project_page, tasks
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.pages import capture_dir, write_pages
from docrepo.save import CaptureDraft, FileRow, email_rows, save_capture
from hub_example import make
from msg_builder import FakeAttachment, FakeEmail, build

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 9, 9, 0)
TODAY = AT.date()
RIGGING, INSTALLATION, REACTOR = "T000012", "T000008", "T000001"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000154a24f5d"
                    "0000000049454e44ae426082")
LINK = re.compile(r"\]\(([^)\s]+)\)")
LONG_SUBJECT = "Seal kit quote for the reactor agitator, with the spares and the fitting day"  # 77 characters
LONG_WORDS = ("Calder's quote for the seal kit, with two spare sets, the fitter's day rate and the travel, valid to the end "
              "of the year, which the planner asked for.")  # over 120


@dataclass
class Made:
    kept: str      # an attachment of an unfiled email, kept with its capture
    saved: str     # an attachment of an email saved on Rigging plan
    linked: str
    folder: str
    link: str
    picture: str


def email(subject: str, sender: str, sent: datetime, attachment: str, mid: str):
    return msg.read(build(FakeEmail(subject=subject, sender=sender, to="Me", body="Attached.\r\n", sent=sent.astimezone(),
                                    message_id=f"<{mid}@example.com>", attachments=[FakeAttachment(attachment, b"Made up text.")])))


def docs_of(conn, capture_id: str) -> list[str]:
    return Model(conn).captures[capture_id].document_ids


def make_files(conn, root, fs) -> Made:
    def save(draft: CaptureDraft, at: datetime) -> str:
        r = save_capture(conn, root, fs, SETTINGS, draft, at)
        assert r.capture_id, r
        return r.capture_id

    kept = save(CaptureDraft(content="", task=None, files=email_rows(email(
        "Pump curve for the trial", "Norvane Pumps", datetime(2026, 10, 8, 16, 20), "Pump curve.txt", "pc1"))), AT)
    rows = email_rows(email(LONG_SUBJECT, "Calder Seals", datetime(2026, 10, 8, 11, 5), "Seal kit quote.txt", "sq1"))
    rows[1].description = LONG_WORDS
    saved = save(CaptureDraft(content="", task=RIGGING, files=rows), AT + timedelta(minutes=1))
    where = save(CaptureDraft(content="Where things are.", task=RIGGING, files=[
        FileRow("Lift study.pdf", "\\\\fileserver\\eng\\Lift study.pdf", "The lift study."),
        FileRow("Drawings", "\\\\fileserver\\eng\\Drawings\\", ""),
        FileRow("Vendor portal", "https://portal.example.com/pumps", "The vendor's portal.")]), AT + timedelta(minutes=2))
    linked, folder, link = docs_of(conn, where)
    _c, picture, _name = edits.add_page_picture(conn, root, fs, SETTINGS, RIGGING, PNG, AT + timedelta(minutes=3))
    return Made(docs_of(conn, kept)[0], docs_of(conn, saved)[0], linked, folder, link, picture)


@pytest.fixture
def env(sample_root):
    conn, root, fs = sample_root
    return conn, root, fs, make_files(conn, root, fs)


def write_all(conn, root, fs, at: datetime = AT + timedelta(minutes=5), ids: list[str] | None = None, all_cards: bool = True) -> int:
    """A write, whole by default with every card, as ``rebuild`` does; ``all_cards`` False as the daily work does."""
    return write_pages(Model(conn), root, fs, at.date(), at, ids, all_cards=all_cards)


def card_of(root: Path, document_id: str) -> str:
    return root.joinpath(*file_cards.card_parts(document_id)).read_text(encoding="utf-8")


def field(card: str, name: str) -> str:
    return next(line for line in card.split("\n") if line.startswith(f"| {name} | "))[len(name) + 5:-2]


def files_md(root: Path, project: str) -> str:
    return (root / "Tasks" / project / file_cards.PROJECT_FILES).read_text(encoding="utf-8")


def broken_links(page: Path) -> list[str]:
    return [t for t in LINK.findall(page.read_text(encoding="utf-8"))
            if "://" not in t and not (page.parent / unquote(t)).resolve().exists()]


def place_sample_files(conn, root: Path) -> None:
    """The sample's saved files and attachments, which its records name and ``write_sample_files`` doesn't write, made up
    by the test."""
    m = Model(conn)
    paths = [root.joinpath("Tasks", f.task, "Files", *(["_old versions"] if f.old else []), f.name) for f in m.copies]
    paths += [root.joinpath(*capture_dir(m.captures[d.capture]), "attachments", d.name) for d in m.documents.values()
              if d.capture in m.captures and not d.original]
    for path in paths:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"Made up.")


# ---- a card for each kind ----
def test_an_email_attachment_kept_with_its_capture(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    card = card_of(root, made.kept)
    assert card.startswith("# Pump curve.txt\n\n> Generated from docs.db on 2026-10-09 09:05.")
    assert f"\n> {agent_pack.DATA_LINE}. The words below are what people wrote.\n" in card
    assert field(card, "Kind") == "Email attachment"
    assert re.fullmatch(r'an email from Norvane Pumps, "Pump curve for the trial", sent 2026-10-08 16:20 '
                        r'\(\[C\d{6}\]\(\.\./\.\./Captures/2026/10/C\d{6}/capture\.md\)\)', field(card, "Came from"))
    assert field(card, "On tasks") == "Not filed yet"
    assert re.fullmatch(r"\[Captures/2026/10/C\d{6}/attachments/Pump curve\.txt\]\(\.\./\.\./Captures/2026/10/C\d{6}/attachments/"
                        r"Pump%20curve\.txt\)", field(card, "Where it is"))
    assert field(card, "Text").startswith("[extracted.txt](extracted.txt), ")


def test_an_attachment_saved_on_a_task(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    card = card_of(root, made.saved)
    assert field(card, "Kind") == "Saved file"
    assert field(card, "Description") == LONG_WORDS
    assert field(card, "Came from").startswith(f'an email from Calder Seals, "{LONG_SUBJECT}", sent 2026-10-08 11:05 ([C')
    assert field(card, "On tasks") == f"[Rigging plan](../../Tasks/{RIGGING}/Task.md) (project: [Reactor impeller upgrade](../../Tasks/{REACTOR}/Project.md))"
    assert field(card, "Where it is") == (f"[Tasks/{RIGGING}/Files/2026-10-09 Seal kit quote.txt](../../Tasks/{RIGGING}/Files/"
                                          "2026-10-09%20Seal%20kit%20quote.txt)")
    assert field(card, "Came in") == "2026-10-09 09:01"


def test_a_saved_file_with_an_old_version_and_a_pasted_summary(env):
    conn, root, fs, _made = env
    write_all(conn, root, fs)
    card = card_of(root, "D000002")
    assert field(card, "Where it is").endswith("(an old version, replaced 2026-10-05)")
    assert "_old%20versions/" in field(card, "Where it is")
    versions = card.split("\n## Versions\n", 1)[1]
    assert f"· an AI's summary was pasted: see [Reactor impeller upgrade](../../Tasks/{REACTOR}/Task.md)'s Summary log" in versions


def test_versions_newest_first_with_and_without_a_summary(env):
    conn, root, fs, made = env
    captures.add_version(conn, made.linked, at="2026-10-09 10:00:00", difference="Section 4 added")
    captures.add_version(conn, made.linked, at="2026-10-09 11:00:00", difference="Section 5 added", summary="Made-up summary.",
                         summary_type="ai")
    write_all(conn, root, fs, AT + timedelta(hours=3))
    lines = [x for x in card_of(root, made.linked).split("\n## Versions\n", 1)[1].split("\n") if x.startswith("- ")]
    assert lines == [f"- 2026-10-09 11:00 · Section 5 added · an AI's summary was pasted: see [Rigging plan](../../Tasks/{RIGGING}/Task.md)'s "
                     "Summary log", "- 2026-10-09 10:00 · Section 4 added"]
    assert "## Versions" not in card_of(root, made.folder)  # left out when none


def test_a_linked_file_a_folder_and_a_link_as_code(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    linked, folder, link = (card_of(root, x) for x in (made.linked, made.folder, made.link))
    assert (field(linked, "Kind"), field(linked, "Where it is")) == ("Linked file", "`\\\\fileserver\\eng\\Lift study.pdf`")
    assert (field(folder, "Kind"), field(folder, "Where it is")) == ("Folder", "`\\\\fileserver\\eng\\Drawings\\`")
    assert (field(link, "Kind"), field(link, "Where it is")) == ("Link", "`https://portal.example.com/pumps`")
    assert link.startswith("# The vendor's portal.\n") and field(link, "Its title") == "Vendor portal"  # release 5.270
    assert "](https://" not in link  # never a link to follow
    assert re.fullmatch(r"a Note capture, 2026-10-09 \(\[C\d{6}\]\(\.\./\.\./Captures/2026/10/C\d{6}/capture\.md\)\)", field(linked, "Came from"))
    assert field(folder, "Description") == "None"  # made up by DocRepo: "Rigging plan – Attached folder – Drawings"
    assert field(link, "Text").startswith("none: ")


def test_a_pasted_picture(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    card = card_of(root, made.picture)
    name = Model(conn).documents[made.picture].name
    assert field(card, "Came from") == f"pasted or dropped on [Rigging plan](../../Tasks/{RIGGING}/Task.md)'s notes, 2026-10-09"
    assert field(card, "Where it is") == f"[Tasks/{RIGGING}/Files/{name}](../../Tasks/{RIGGING}/Files/{name.replace(' ', '%20')})"
    assert field(card, "Description") == "None"  # made up: "Rigging plan – Pasted picture – …"
    assert ":\\" not in card  # no path outside the data root


def test_each_text_status(env):
    conn, root, fs, made = env
    for status, chars, note in (("ok", 18240, None), ("partial", 200000, "cut at 200,000 characters"), ("none", None, "a scan"),
                                ("error", None, "couldn't open it"), (None, None, None)):
        conn.execute("UPDATE documents SET text_status = ?, text_chars = ?, text_note = ? WHERE id = ?", (status, chars, note, made.linked))
        write_all(conn, root, fs)
        assert field(card_of(root, made.linked), "Text") == {
            "ok": "[extracted.txt](extracted.txt), 18,240 characters",
            "partial": "[extracted.txt](extracted.txt), 200,000 characters; partial: cut at 200,000 characters",
            "none": "none: a scan", "error": "error: couldn't open it", None: "not read"}[status]


def test_key_document_on(env):
    conn, root, fs, made = env
    pins.set_pinned(conn, INSTALLATION, "D000002", True)
    write_all(conn, root, fs)
    assert field(card_of(root, "D000002"), "Key document on") == f"[Installation](../../Tasks/{INSTALLATION}/Task.md)"
    assert "| Key document on |" not in card_of(root, made.linked)


# ---- writing and retiring ----
def test_a_card_whose_file_lost_its_place_is_retired_never_deleted(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    capture = Model(conn).documents[made.kept].capture or next(
        c.id for c in Model(conn).captures.values() if made.kept in c.document_ids)
    edits.discard_capture(conn, root, fs, capture, "Sent to the wrong person", AT + timedelta(minutes=6))
    write_all(conn, root, fs, AT + timedelta(minutes=7))
    path = root.joinpath(*file_cards.card_parts(made.kept))
    assert agent_pack.is_retired(path) and f"{made.kept} is on no task or capture any more" in path.read_text(encoding="utf-8")
    assert write_all(conn, root, fs, AT + timedelta(minutes=8)) == 0 and path.exists()


def test_a_write_with_ids_writes_only_the_cards_of_those_tasks_files(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    for d in ("D000002", made.linked, "D000004"):
        conn.execute("UPDATE documents SET description = ? WHERE id = ?", (f"Changed words for {d}.", d))
    write_all(conn, root, fs, AT + timedelta(minutes=6), [INSTALLATION])
    assert field(card_of(root, "D000002"), "Description") == "Changed words for D000002."  # a file of Installation
    assert field(card_of(root, made.linked), "Description") == "The lift study."  # Rigging plan's: not yet
    assert field(card_of(root, "D000004"), "Description") != "Changed words for D000004."  # unfiled: not yet
    write_all(conn, root, fs, AT + timedelta(minutes=7))
    assert field(card_of(root, made.linked), "Description") == f"Changed words for {made.linked}."
    assert field(card_of(root, "D000004"), "Description") == "Changed words for D000004."


# ---- the cards on a whole write: every one on rebuild, the missing ones in the daily work (1187's timings, amended) ----
def test_the_daily_work_writes_only_the_cards_not_there_yet_and_retires_none(env, monkeypatch):
    conn, root, fs, made = env
    write_all(conn, root, fs, all_cards=False)  # a first start: every card, as none is there
    every = [d for d in Model(conn).documents if root.joinpath(*file_cards.card_parts(d)).exists()]
    assert len(every) >= 8 and made.linked in every
    printed: list[str] = []
    card = file_cards.card
    monkeypatch.setattr(file_cards, "card", lambda pages, d: printed.append(d.id) or card(pages, d))
    conn.execute("UPDATE documents SET description = 'Changed words.' WHERE id = ?", (made.linked,))
    write_all(conn, root, fs, AT + timedelta(minutes=6), all_cards=False)
    assert printed == []  # no card printed, so none read to compare
    assert field(card_of(root, made.linked), "Description") == "The lift study."
    root.joinpath(*file_cards.card_parts("D000002")).unlink()  # a card gone, as on a root from before release 5.254
    write_all(conn, root, fs, AT + timedelta(minutes=7), all_cards=False)
    assert printed == ["D000002"] and root.joinpath(*file_cards.card_parts("D000002")).exists()
    capture = Model(conn).documents[made.kept].capture or next(
        c.id for c in Model(conn).captures.values() if made.kept in c.document_ids)
    edits.discard_capture(conn, root, fs, capture, "Sent to the wrong person", AT + timedelta(minutes=8))
    write_all(conn, root, fs, AT + timedelta(minutes=9), all_cards=False)
    assert not agent_pack.is_retired(root.joinpath(*file_cards.card_parts(made.kept)))  # retired only on rebuild
    write_all(conn, root, fs, AT + timedelta(minutes=10))  # all_cards, as rebuild
    assert agent_pack.is_retired(root.joinpath(*file_cards.card_parts(made.kept)))
    assert field(card_of(root, made.linked), "Description") == "Changed words."


def test_rebuild_writes_every_card(env):
    from docrepo import cli

    conn, root, fs, made = env
    write_all(conn, root, fs, all_cards=False)
    conn.execute("UPDATE documents SET description = 'Changed words.' WHERE id = ?", (made.linked,))
    cli._rebuild(conn, root, SETTINGS, fs, AT + timedelta(minutes=6))
    assert field(card_of(root, made.linked), "Description") == "Changed words."


def test_a_saves_card_says_its_text_was_read(env):
    """A save reads a file's text before its pages are written (``save._write_files``, then ``search.index_items``, then
    ``write_pages``), so its card says what was read the first time; no save reads text after its pages."""
    conn, root, fs, made = env
    src = root.parent / "Weld map.txt"
    src.write_bytes(b"Weld map for the agitator's seal housing.\n" * 20)
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="", task=INSTALLATION, files=[
        FileRow("Weld map.txt", str(src), "The weld map.", save_a_copy=True, extract=True)]), AT + timedelta(minutes=6))
    doc = Model(conn).captures[r.capture_id].document_ids[0]
    d = Model(conn).documents[doc]
    assert d.text_status == "ok" and d.text_chars
    assert field(card_of(root, doc), "Text") == f"[extracted.txt](extracted.txt), {d.text_chars:,} characters"


def test_pages_saved_together_write_cards_with_the_words_just_typed(env):
    """``edits._save_pages`` (Move to task's two pages) keeps the pages' file words (``sync_descriptions``) before it reads
    docs.db for the pages, so a card written with them says the words just typed, not those before."""
    from docrepo import notes_page

    conn, root, fs, made = env
    write_all(conn, root, fs)
    name = Model(conn).documents[made.picture].name
    body = "\n".join([notes_page.get(conn, RIGGING), notes_page.item_line("picture", name, made.picture),
                      "  - The crane's footprint on the east pad."])
    assert notes_page.descriptions(body) == {made.picture: "The crane's footprint on the east pad."}
    out = edits.Outcome("")
    edits._save_pages(conn, root, fs, {RIGGING: body}, AT + timedelta(minutes=6), out)
    assert not out.problems
    assert field(card_of(root, made.picture), "Description") == "The crane's footprint on the east pad."


# ---- a file's line ----
def test_a_files_line_its_parts_in_order(env):
    conn, root, fs, made = env
    captures.add_saved_copy(conn, task=RIGGING, name="2026-09-22 Installation procedure.docx", document="D000002")
    write_all(conn, root, fs)
    lines = {line.rsplit("/Documents/", 1)[1][:7]: line for line in files_md(root, REACTOR).split("\n") if line.startswith("- ")}
    quote = lines[made.saved]
    assert quote.startswith(f"- 2026-10-09 · Saved file · [2026-10-09 Seal kit quote.txt](../{RIGGING}/Files/2026-10-09%20Seal%20kit%20quote.txt) · ")
    words = quote.split(" · ")[3]
    assert len(words) == 120 and words.endswith("…") and LONG_WORDS.startswith(words[:-1].rstrip())  # cut at 120
    subject = re.search(r'from Calder Seals\'s email "([^"]+)"', quote).group(1)
    assert len(subject) <= 60 and subject.endswith("…")  # cut at 60
    assert quote.endswith(f" · on [Rigging plan](../{RIGGING}/Task.md) · [card](../../Documents/{made.saved}/card.md)")
    assert " · on [Installation](../T000008/Task.md) and 2 more · " in lines["D000002"]  # on three tasks
    # A link by the name it's listed by, its second line after (release 5.270): its address names nothing, so the owner's
    # words name it, and the title it came with follows.
    assert f"- 2026-10-09 · Link · The vendor's portal. · Vendor portal · on [Rigging plan](../{RIGGING}/Task.md) · " in lines[made.link]
    assert " · pasted on the notes · " in lines[made.picture]
    assert " · Rigging plan – Attached folder" not in lines[made.folder]  # a made-up description left out
    assert " · from an email · " in lines["D000001"]  # an email captured before its emails were kept


# ---- Project files.md, and Project.md's Files ----
def test_project_files_every_file_once_by_month_newest_first(env):
    conn, root, fs, made = env
    write_all(conn, root, fs)
    page = files_md(root, REACTOR)
    assert page.startswith("# Reactor impeller upgrade: files\n\n> Generated from docs.db on ")
    assert "From [Project.md](Project.md). 7 files across the work, newest first. Each line ends with the file's card." in page
    assert re.findall(r"^## (\S+)$", page, re.M) == ["2026-10", "2026-09"]
    cards = re.findall(r"/Documents/(D\d{6})/card\.md", page)
    assert len(cards) == len(set(cards)) == 7 and made.kept not in cards  # unfiled: on no task of the work
    days = re.findall(r"^- (\d{4}-\d{2}-\d{2}) ", page, re.M)
    assert days == sorted(days, reverse=True)


def test_project_files_leaves_out_an_inner_projects_files(sample_root):
    conn, root, fs = sample_root
    o = make(conn, root, fs)
    for task, name in ((o.permits, "Permit form.pdf"), (o.fan_lift, "Fan drawing.pdf")):
        r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="", task=task, files=[
            FileRow(name, f"\\\\fileserver\\outage\\{name}", f"The {name[:-4].lower()}.")]), datetime(2026, 11, 20, 9, 0))
        assert r.capture_id
    write_pages(Model(conn), root, fs, date(2026, 11, 26), datetime(2026, 11, 26, 9, 0))
    outage = files_md(root, o.outage)
    assert "Permit form.pdf" in outage and "Fan drawing.pdf" not in outage
    assert f"Projects inside have their own: [Cooling tower rebuild](../{o.tower}/Project%20files.md)" in outage
    assert "Fan drawing.pdf" in files_md(root, o.tower)
    tasks.set_project(conn, o.tower, False, at=datetime(2026, 11, 26, 9, 5), via="test")
    write_pages(Model(conn), root, fs, date(2026, 11, 26), datetime(2026, 11, 26, 9, 5))
    path = root / "Tasks" / o.tower / file_cards.PROJECT_FILES
    assert agent_pack.is_retired(path) and agent_pack.is_retired(root / "Tasks" / o.tower / project_page.PROJECT_FILE)
    assert agent_pack.is_retired(root / "Tasks" / o.tower / meeting_page.PROJECT_MEETINGS)  # decision 1188's, with them
    assert "Fan drawing.pdf" in files_md(root, o.outage)  # its work is the outage's now


def test_project_mds_files_counts_key_documents_and_the_newest_15(env):
    conn, root, fs, made = env
    for i in range(10):
        save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="", task=INSTALLATION, files=[
            FileRow(f"Sheet {i}.xlsx", f"\\\\fileserver\\eng\\Sheet {i}.xlsx", f"Sheet {i}.")]), AT + timedelta(minutes=10 + i))
    pins.set_pinned(conn, INSTALLATION, "D000002", True)
    write_all(conn, root, fs, AT + timedelta(hours=1))
    files = (root / "Tasks" / REACTOR / project_page.PROJECT_FILE).read_text(encoding="utf-8").split("\n## Files\n", 1)[1].split("\n## ", 1)[0]
    assert ("17 files across the work: 3 saved files, 12 linked files, 1 link, 1 folder. Every one is in "
            "[Project files.md](Project%20files.md), newest first by month; each one's card says what it is and where it came from.") in files
    key = files.split("### Key documents\n", 1)[1].split("###", 1)[0]
    assert [x for x in key.split("\n") if x.startswith("- ")] == [x for x in key.split("\n") if "/D000002/card.md" in x]
    newest = [x for x in files.split("### Newest\n", 1)[1].split("\n") if x.startswith("- ")]
    assert len(newest) == 15 and "Sheet 9.xlsx" in newest[0]


# ---- links ----
def test_every_relative_link_in_a_card_and_project_files_resolves(env):
    conn, root, fs, _made = env
    place_sample_files(conn, root)
    write_all(conn, root, fs)
    for page in [*(root / "Documents").glob("*/card.md"), *(root / "Tasks").glob(f"*/{file_cards.PROJECT_FILES}")]:
        if not agent_pack.is_retired(page):
            assert broken_links(page) == [], page
