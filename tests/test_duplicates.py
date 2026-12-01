"""Versions of a file, caught at Save (release 5.206, the design workspace's docs/mods/workspace-files-plan.md, decisions
914 to 919), without Qt: what counts as the same file or likely a version of it, among the files of the capture's
project; and what Save does with each answer (Use the one there, Replace it, Keep both), with nothing deleted or
overwritten. The examples are made up."""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

from docrepo import capacity, captures, db, duplicates, safe_fs, save
from docrepo.config import Settings
from docrepo.duplicates import BOTH, REPLACE, SAME, USE, VERSION, Held, Incoming
from docrepo.model import Model
from docrepo.sample import load_sample, write_sample_files
from docrepo.save import Attachment, CaptureDraft, EmailItem, FileRow, SaveError, email_rows, save_capture
from docrepo.stories import Stories

FIRST = datetime(2026, 11, 2, 9, 30)
LATER = datetime(2026, 11, 9, 10, 0)
LATER2 = datetime(2026, 11, 12, 10, 0)
SETTINGS = Settings(me="P001")
INSTALLATION, RIGGING, WALKTHROUGH, OVERTIME = "T000008", "T000012", "T000002", "T000015"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    write_sample_files(conn, data_root, fs)
    capacity.rebuild_all(conn, FIRST.date(), SETTINGS)
    yield conn, data_root, fs
    conn.close()


def saved(env, draft: CaptureDraft, at: datetime = FIRST):
    conn, root, fs = env
    return save_capture(conn, root, fs, SETTINGS, draft, at)


def share(tmp_path: Path, name: str, text: str) -> Path:
    """A made-up file where it lives, as on a share."""
    path = tmp_path / "share" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def files_folder(root: Path, task: str) -> Path:
    return root / "Tasks" / task / "Files"


def everything(root: Path) -> set[str]:
    """Every file in the data root, by its path inside it."""
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def found_for(env, row: FileRow, task: str = INSTALLATION) -> duplicates.Match | None:
    m = Model(env[0])
    return duplicates.match(duplicates.incoming(row, env[1]), duplicates.held_files(m, task), m)


# ---- decision 914: what counts ----
@pytest.mark.parametrize("name", [
    "Rigging plan rev B.xlsx", "2026-11-02 Rigging plan.xlsx", "Rigging plan v2.xlsx", "Rigging plan_v1.2.xlsx", "Rigging plan ver 3.xlsx",
    "Rigging plan - Copy.xlsx", "Rigging plan (3).xlsx", "Rigging plan draft.xlsx", "Rigging plan FINAL.xls", "Rigging plan revB final.xlsx",
    "Rigging plan Rev. C (2).xlsx", "Rigging_plan_rev_A1.xlsx", "rigging plan version 4.xlsx", "2026-11-02 Rigging plan (2).xlsx",
])
def test_a_versions_name_is_its_name_without_day_number_copy_and_mark(name):
    assert duplicates.version_key(name) == ("rigging plan", "sheet")


def test_a_date_in_a_name_and_another_type_arent_versions():
    k = duplicates.version_key
    assert k("FEED review minutes 2026-11-10.docx") != k("FEED review minutes 2026-11-03.docx")
    assert k("2026-11-03 FEED review minutes 2026-11-03.docx") == k("FEED review minutes 2026-11-03.docx")
    assert k("Rigging plan.pdf") != k("Rigging plan.xlsx")
    assert k("Design review.docx") == ("design review", "doc")  # a word that starts with "rev" isn't a mark
    assert k("Notes.xyz") == ("notes", ".xyz") and k("Notes v2.xyz") == k("Notes.xyz")  # a type DocRepo has no kind for, by its extension
    assert k("v2.xlsx") == ("v2", "sheet")  # a mark is only ever taken off after a name


@pytest.mark.parametrize(("name", "key"), [
    ("Reactor R1.pdf", "reactor r1"), ("Reactor R-101 datasheet.pdf", "reactor r-101 datasheet"), ("Vessel V-110.pdf", "vessel v-110"),
    ("Vessel V110.pdf", "vessel v110"), ("Pump P-204A V2.pdf", "pump p-204a v2"), ("Rigging plan R2.pdf", "rigging plan r2"),
])
def test_an_equipment_tag_is_never_a_version_mark(name, key):
    """Review of 2026-11-30, ruling 6: a bare R or V with digits is a tag, not a mark; only a lowercase v takes digits as one."""
    assert duplicates.version_key(name) == (key, "pdf")
    assert duplicates.version_key("Vessel V-110 v2.pdf") == ("vessel v-110", "pdf")


def test_the_same_bytes_under_another_name_is_the_same_file(env, tmp_path):
    first = share(tmp_path, "Lift study.txt", "Crane 2 at 80 percent of its chart")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(first.name, str(first), save_a_copy=True)]))
    other = share(tmp_path, "Crane lift notes.txt", "Crane 2 at 80 percent of its chart")
    found = found_for(env, FileRow(other.name, str(other), save_a_copy=True))
    assert found is not None and found.kind == SAME
    assert (found.held.name, found.held.task, found.held.day, found.held.kind) == ("Lift study.txt", RIGGING, "2026-11-02", "Saved file")
    new = duplicates.incoming(FileRow(other.name, str(other), save_a_copy=True), env[1])
    assert duplicates.offers_replace(found, new) and duplicates.default_answer(found, env[1]) == USE


def test_a_rev_b_is_likely_a_version_of_the_saved_file(env, tmp_path):
    first = share(tmp_path, "Rigging plan.xlsx", "first bytes")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(first.name, str(first), save_a_copy=True)]))
    assert (files_folder(env[1], RIGGING) / "2026-11-02 Rigging plan.xlsx").exists()
    rev_b = share(tmp_path, "Rigging plan rev B.xlsx", "other bytes")
    found = found_for(env, FileRow(rev_b.name, str(rev_b), save_a_copy=True))
    assert found is not None and found.kind == VERSION and found.held.name == "Rigging plan.xlsx"
    assert found.held.saved is not None and found.held.saved.name == "2026-11-02 Rigging plan.xlsx"
    assert duplicates.default_answer(found, env[1]) == BOTH  # ruling 4: a likely version is Keep both on Enter
    assert duplicates.offers_replace(found, duplicates.incoming(FileRow(rev_b.name, str(rev_b), save_a_copy=True)))
    assert not duplicates.offers_replace(found, duplicates.incoming(FileRow(rev_b.name, str(rev_b))))  # a linked row can't replace


def test_a_dated_series_and_another_projects_file_are_nothing(env, tmp_path):
    minutes = share(tmp_path, "FEED review minutes 2026-11-03.docx", "Week one")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(minutes.name, str(minutes), save_a_copy=True)]))
    later = share(tmp_path, "FEED review minutes 2026-11-10.docx", "Week two")
    assert found_for(env, FileRow(later.name, str(later), save_a_copy=True)) is None
    # The walkthrough is a project of its own: its file is nothing to the impeller upgrade's tasks, and theirs to it.
    rails = share(tmp_path, "Rail paint spec.pdf", "Safety red")
    saved(env, CaptureDraft(task="T000017", types={"note"}, files=[FileRow(rails.name, str(rails), save_a_copy=True)]))
    again = share(tmp_path, "Rail paint spec rev B.pdf", "Safety red")
    assert found_for(env, FileRow(again.name, str(again), save_a_copy=True), INSTALLATION) is None
    assert found_for(env, FileRow(again.name, str(again), save_a_copy=True), WALKTHROUGH).kind == SAME


def test_a_task_under_two_projects_is_compared_with_both(env, tmp_path):
    rails = share(tmp_path, "Overtime rota.xlsx", "Week 46")
    saved(env, CaptureDraft(task="T000003", types={"note"}, files=[FileRow(rails.name, str(rails), save_a_copy=True)]))
    m = Model(env[0])
    assert duplicates.projects_of(m, OVERTIME) == ["T000003", "T000001"]
    held = {h.name for h in duplicates.held_files(m, OVERTIME)}
    assert {"Overtime rota.xlsx", "Impeller datasheet rev B.pdf", "Installation procedure.docx"} <= held
    assert "Overtime rota.xlsx" not in {h.name for h in duplicates.held_files(m, INSTALLATION)}


def test_the_samples_files_are_found_by_name(env):
    """The sample's documents have no hash recorded, so only their names can say a version: its old version isn't compared."""
    m = Model(env[0])
    held = {h.document: h for h in duplicates.held_files(m, INSTALLATION)}
    assert held["D000002"].saved is not None and not held["D000002"].saved.old and held["D000002"].name == "Installation procedure.docx"
    hit = duplicates.match(Incoming("Installation procedure v3.docx", "ab" * 32, 10), list(held.values()), m)
    assert hit is not None and (hit.kind, hit.held.document, hit.held.task) == (VERSION, "D000002", INSTALLATION)
    hit = duplicates.match(Incoming("Impeller datasheet rev C.pdf"), list(held.values()), m)
    assert (hit.held.document, hit.held.task, hit.held.day) == ("D000001", "T000001", "2026-09-10")
    assert duplicates.match(Incoming("Quote 4472.pdf"), list(held.values()), m) is None


def test_a_linked_file_isnt_asked_about_against_its_own_document(env, tmp_path):
    curve = share(tmp_path, "Pump curve.txt", "Design point 38 kW")
    saved(env, CaptureDraft(task=INSTALLATION, types={"note"}, files=[FileRow(curve.name, str(curve))]))
    assert found_for(env, FileRow(curve.name, str(curve))) is None  # linking it again makes nothing new
    found = found_for(env, FileRow(curve.name, str(curve), save_a_copy=True))
    new = duplicates.incoming(FileRow(curve.name, str(curve), save_a_copy=True), env[1])
    assert found.kind == SAME and found.held.kind == "Linked file" and not duplicates.offers_replace(found, new)
    assert duplicates.default_answer(found, env[1]) == BOTH  # ruling 4: the same bytes, but no saved file there
    # A likely version of a file DocRepo only links can't be replaced: Keep both is the default.
    v2 = share(tmp_path, "Pump curve v2.txt", "Design point 41 kW")
    found = found_for(env, FileRow(v2.name, str(v2), save_a_copy=True))
    assert found.kind == VERSION and duplicates.default_answer(found, env[1]) == BOTH


def test_an_attachment_is_hashed_from_its_bytes_else_by_name_and_size(env):
    email = EmailItem("Seal drawing", "Norvane Pumps (vendor)", "2026-11-01 16:02", "Me", "Attached.",
                      attachments=[Attachment("Seal drawing.txt", data=b"Seal: 4 x M12")], msg_bytes=b"MSG")
    saved(env, CaptureDraft(task=INSTALLATION, types={"note"}, files=email_rows(email)))
    from docrepo.layer0 import Part
    in_hand = Attachment("Seal drawing.txt", data=b"Seal: 4 x M12")
    row = FileRow("Seal drawing.txt", part=Part("attachment", "Seal drawing.txt", attachment=in_hand, size=13))
    assert duplicates.incoming(row) == Incoming("Seal drawing.txt", duplicates.bytes_sha256(b"Seal: 4 x M12"), 13)
    assert found_for(env, row).kind == SAME
    # Outlook's size, with no bytes yet: the same name and size are the same file; another size, a version.
    by_size = FileRow("Seal drawing.txt", part=Part("attachment", "Seal drawing.txt", attachment=Attachment("Seal drawing.txt", size=13), size=13))
    assert duplicates.incoming(by_size) == Incoming("Seal drawing.txt", size=13) and found_for(env, by_size).kind == SAME
    bigger = FileRow("Seal drawing.txt", part=Part("attachment", "Seal drawing.txt", attachment=Attachment("Seal drawing.txt", size=900), size=900))
    assert found_for(env, bigger).kind == VERSION


def test_a_big_linked_file_on_the_lan_isnt_read_whole(env, tmp_path, monkeypatch):
    big = share(tmp_path, "Turnaround schedule.xlsx", "x" * 64)
    monkeypatch.setattr(duplicates, "LAN_HASH_LIMIT", 32)
    monkeypatch.setattr(duplicates, "on_lan", lambda path: True)
    assert duplicates.incoming(FileRow(big.name, str(big))) == Incoming(big.name, size=64, original=str(big), linked=True)
    assert duplicates.incoming(FileRow(big.name, str(big), save_a_copy=True)).sha256  # a saved one is copied whole anyway


def test_what_isnt_compared():
    from docrepo.layer0 import Part
    assert duplicates.incoming(FileRow("Pump datasheet", "https://example.com/pump.pdf")) is None
    assert duplicates.incoming(FileRow("Picture.png", part=Part("picture", "Picture.png", attachment=Attachment("Picture.png", data=b"png")))) is None
    assert duplicates.incoming(FileRow("Seal", part=Part("attachment", "Seal"), keep=False)) is None
    assert duplicates.incoming(FileRow("Crane booking", email=EmailItem("Crane booking", "Dana", "", "", ""))) is None


def test_the_difference_is_a_line_each():
    old = "1. Scope\n7.4 Align the coupling with a dial indicator.\n8. Run-in"
    new = "1. Scope\n7.4 Laser-align the coupling to 0.05 mm TIR.\n7.5 Hold for 4 hours.\n\n8. Run-in"
    assert duplicates.difference(old, new) == ("- 7.4 Align the coupling with a dial indicator.\n"
                                               "+ 7.4 Laser-align the coupling to 0.05 mm TIR.\n+ 7.5 Hold for 4 hours.")
    long = duplicates.difference("", "\n".join(f"line {n}" for n in range(10)), limit=4)
    assert long.splitlines()[-1] == "… and 6 more lines" and len(long.splitlines()) == 5


# ---- decisions 915 to 917: what Save does ----
def rigging_plan(env, tmp_path) -> tuple[str, Path]:
    """Rigging plan.txt saved on the rigging plan's task on 2 Nov: its document."""
    first = share(tmp_path, "Rigging plan.txt", "Lift 1: crane 2\nLift 2: crane 3\nTandem lift: no")
    r = saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(first.name, str(first), "Lifts for the fan deck.", save_a_copy=True)]))
    doc = Model(env[0]).captures[r.capture_id].documents[0].document
    return doc, first


def test_replace_keeps_the_old_one_as_an_old_version(env, tmp_path):
    conn, root, _ = env
    doc, first = rigging_plan(env, tmp_path)
    before = everything(root)
    first_capture = next(c.id for c in Model(conn).captures.values() if doc in c.document_ids)
    rev_b = share(tmp_path, "Rigging plan rev B.txt", "Lift 1: crane 2\nLift 2: crane 4\nTandem lift: no")
    row = FileRow(rev_b.name, str(rev_b), "", save_a_copy=True, answer=REPLACE, match=doc)
    r = saved(env, CaptureDraft(task=INSTALLATION, types={"note"}, files=[row]), LATER)
    m = Model(conn)
    folder = files_folder(root, RIGGING)
    old_name = "2026-11-02 Rigging plan (replaced 2026-11-09).txt"
    # The old file is in _old versions, as it was; the new one is the document's saved file, in the folder the old one was in.
    assert (folder / "_old versions" / old_name).read_text(encoding="utf-8").startswith("Lift 1: crane 2\nLift 2: crane 3")
    assert not (folder / "2026-11-02 Rigging plan.txt").exists()
    assert (folder / "2026-11-09 Rigging plan rev B.txt").read_text(encoding="utf-8").endswith("crane 4\nTandem lift: no")
    copies = [(f.name, f.document, f.old, f.replaced, f.from_capture) for f in m.copies_of(RIGGING)]
    assert copies == [(old_name, doc, True, "2026-11-09", first_capture), ("2026-11-09 Rigging plan rev B.txt", doc, False, None, r.capture_id)]
    d = m.documents[doc]
    assert (d.name, d.original, d.description) == ("Rigging plan rev B.txt", str(rev_b), "Lifts for the fan deck.")  # its words kept
    assert (root / "Documents" / doc / "extracted.txt").read_text(encoding="utf-8").endswith("crane 4\nTandem lift: no")
    # A version keeps the difference, and joins the raw text log of the document's tasks.
    (v,) = [v for v in m.versions if v.document == doc]
    assert (v.at, v.difference) == (m.captures[r.capture_id].saved, "- Lift 2: crane 3\n+ Lift 2: crane 4")
    assert Stories(m, LATER.date(), lambda _: "").version_item(v).lead == "Document version · replaced at Save"
    # The document's earlier capture is as it was, and now this one has it too; the task's Files lists the old one under it.
    assert doc in m.captures[first_capture].document_ids and m.captures[r.capture_id].document_ids == [doc]
    assert [f.kind for f in m.files_of(RIGGING) if f.document == doc] == ["Saved file", "Old version"]
    # Nothing was deleted: every file there before is there still, moved or not.
    after = everything(root)
    assert {p for p in before - after} == {f"Tasks/{RIGGING}/Files/2026-11-02 Rigging plan.txt"}
    assert f"Tasks/{RIGGING}/Files/_old versions/{old_name}" in after and first.exists() and rev_b.exists()
    assert r.replaced == [doc] and not save.can_undo(r) and r.problems == []
    assert r.message.endswith("Rigging plan rev B.txt replaced Rigging plan.txt, which is kept in _old versions.")


def test_a_typed_description_replaces_the_documents(env, tmp_path):
    doc, _ = rigging_plan(env, tmp_path)
    rev_c = share(tmp_path, "Rigging plan rev C.txt", "Lift 1: crane 3")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev_c.name, str(rev_c), "Rev C: one crane.", save_a_copy=True,
                                                                          answer=REPLACE, match=doc)]), LATER)
    assert Model(env[0]).documents[doc].description == "Rev C: one crane."


def test_an_attachment_can_replace_a_saved_file(env, tmp_path):
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    email = EmailItem("Rigging plan rev B", "Dana", "2026-11-09 08:00", "Me", "Rev B attached.",
                      attachments=[Attachment("Rigging plan rev B.txt", data=b"Lift 1: crane 2\nLift 2: crane 4")], msg_bytes=b"MSG")
    rows = email_rows(email)
    rows[1].answer, rows[1].match = REPLACE, doc
    r = saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=rows), LATER)
    d = Model(conn).documents[doc]
    assert (d.name, d.original, d.capture) == ("Rigging plan rev B.txt", None, r.capture_id)
    assert (files_folder(root, RIGGING) / "2026-11-09 Rigging plan rev B.txt").read_bytes() == b"Lift 1: crane 2\nLift 2: crane 4"
    assert (files_folder(root, RIGGING) / "_old versions" / "2026-11-02 Rigging plan (replaced 2026-11-09).txt").exists()


def test_use_the_one_there_links_the_capture_with_no_new_copy(env, tmp_path):
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    before = everything(root)
    docs_before = set(Model(conn).documents)
    copy = share(tmp_path, "Rigging plan from Dana.txt", "Lift 1: crane 2\nLift 2: crane 3\nTandem lift: no")
    r = saved(env, CaptureDraft(task=INSTALLATION, types={"note"}, files=[FileRow(copy.name, str(copy), "", save_a_copy=True, answer=USE, match=doc)]),
              LATER)
    m = Model(conn)
    assert set(m.documents) == docs_before  # no new document
    assert [(x.document, x.save_a_copy) for x in m.captures[r.capture_id].documents] == [(doc, False)]
    new_files = everything(root) - before
    assert not [p for p in new_files if "/Files/" in p]  # no new file in any Files folder: only the capture's own
    assert m.documents[doc].description == "Lifts for the fan deck." and save.can_undo(r)


def test_keep_both_and_a_save_with_no_window_save_as_before(env, tmp_path):
    conn, root, _ = env
    doc, first = rigging_plan(env, tmp_path)
    for answer in (BOTH, ""):
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(first.name, str(first), "", save_a_copy=True, answer=answer, match=doc)]),
              LATER)
    names = sorted(p.name for p in files_folder(root, RIGGING).iterdir())
    assert names == ["2026-11-02 Rigging plan.txt", "2026-11-09 Rigging plan (2).txt", "2026-11-09 Rigging plan.txt"]
    assert Model(conn).documents[doc].description == "Lifts for the fan deck."  # an empty row doesn't overwrite it (decision 917)


def test_a_move_that_fails_saves_nothing(env, tmp_path, monkeypatch):
    conn, root, fs = env
    doc, _ = rigging_plan(env, tmp_path)
    before, captures_before = everything(root), set(Model(conn).captures)
    copies_before = Model(conn).copies

    def refuse(src, dst):
        raise PermissionError("the file is open")

    monkeypatch.setattr(fs, "rename", refuse)  # old versions are renamed, never copied (ruling 7)
    rev_b = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    rows = [FileRow("Note.txt", str(share(tmp_path, "Note.txt", "x")), "A note."), FileRow(rev_b.name, str(rev_b), save_a_copy=True, answer=REPLACE, match=doc)]
    with pytest.raises(SaveError) as e:
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=rows), LATER)
    assert e.value.focus == "file:1" and "close it and Save again" in str(e.value)
    m = Model(conn)
    assert set(m.captures) == captures_before and m.copies == copies_before and m.documents[doc].name == "Rigging plan.txt"
    assert everything(root) == before


def test_a_capture_md_that_fails_puts_the_old_file_back(env, tmp_path, monkeypatch):
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    before = everything(root)

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(captures, "write_capture_md", broken)
    rev_b = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    with pytest.raises(SaveError):
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev_b.name, str(rev_b), save_a_copy=True, answer=REPLACE, match=doc)]), LATER)
    assert {p for p in everything(root) if "/Files/" in p} == {p for p in before if "/Files/" in p}
    assert not Model(conn).copies[-1].old


def test_an_answer_about_a_document_no_longer_there_keeps_both(env, tmp_path):
    conn, root, _ = env
    curve = share(tmp_path, "Pump curve.txt", "Design point 38 kW")
    r = saved(env, CaptureDraft(task=INSTALLATION, types={"note"}, files=[FileRow(curve.name, str(curve), save_a_copy=True, answer=REPLACE,
                                                                                  match="D999999")]))
    assert r.replaced == [] and (files_folder(root, INSTALLATION) / "2026-11-02 Pump curve.txt").exists()


def test_held_files_are_found_once_each(env, tmp_path):
    doc, _ = rigging_plan(env, tmp_path)
    m = Model(env[0])
    held = duplicates.held_files(m, RIGGING)
    assert len(held) == len({h.document for h in held})
    assert next(h for h in held if h.document == doc) == Held(doc, "Rigging plan.txt", RIGGING, "2026-11-02", m.documents[doc].sha256,
                                                              m.documents[doc].size, "Saved file", m.saved_of(doc)[0])
    assert duplicates.held_files(m, None) == [] and duplicates.held_files(m, "T999999") == []


# ---- fixed after the data-safety review of 2026-11-30 (the planning session's rulings 1 to 10) ----
def test_the_replace_row_alone_touches_its_document(env, tmp_path):
    """Ruling 1: a linked row on the document's own original, and a row answered Replace for it, in one capture: the
    saved file holds the new file's bytes, and the old one's are in _old versions."""
    conn, root, _ = env
    old = share(tmp_path, "Rigging plan.txt", "OLD: crane 2")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(old.name, str(old), "Lifts.", save_a_copy=True)]))
    doc = next(d.id for d in Model(conn).documents.values() if d.original == str(old))
    rev = share(tmp_path, "Rigging plan rev B.txt", "NEW: crane 4")
    rows = [FileRow(old.name, str(old), "", save_a_copy=False), FileRow(rev.name, str(rev), "", save_a_copy=True, answer=REPLACE, match=doc)]
    r = saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=rows), LATER)
    folder = files_folder(root, RIGGING)
    assert (folder / "2026-11-09 Rigging plan rev B.txt").read_text(encoding="utf-8") == "NEW: crane 4"
    assert (folder / "_old versions" / "2026-11-02 Rigging plan (replaced 2026-11-09).txt").read_text(encoding="utf-8") == "OLD: crane 2"
    assert (root / "Documents" / doc / "extracted.txt").read_text(encoding="utf-8") == "NEW: crane 4"
    m = Model(conn)
    assert [(d.document, d.save_a_copy) for d in m.captures[r.capture_id].documents] == [(doc, True)]  # ruling 10
    # The row left out is named, so the owner sees it (the second review, 1).
    assert r.problems == ["Rigging plan.txt wasn't added: Rigging plan rev B.txt replaces it in this capture."]


def test_a_file_inside_the_data_root_is_never_matched_or_replaced(env, tmp_path):
    """Ruling 2: a saved file edited in place and dropped again isn't matched, and an answer given for it moves nothing."""
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    held = files_folder(root, RIGGING) / "2026-11-02 Rigging plan.txt"
    held.write_text("Lift 2: crane 9, edited in place", encoding="utf-8")
    row = FileRow(held.name, str(held), "", save_a_copy=True)
    assert duplicates.incoming(row, root) is None
    row.answer, row.match = REPLACE, doc
    r = saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[row]), LATER)
    assert r.replaced == [] and held.read_text(encoding="utf-8") == "Lift 2: crane 9, edited in place"
    assert not (files_folder(root, RIGGING) / "_old versions").exists()


def test_no_answer_is_applied_without_a_task(env, tmp_path):
    """Ruling 3: an unfiled capture has no project, so an answer it carries (from a draft) does nothing."""
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    for answer in (USE, REPLACE):
        r = saved(env, CaptureDraft(task=None, types={"note"}, files=[FileRow(rev.name, str(rev), "", save_a_copy=True, answer=answer, match=doc)]),
                  LATER)
        assert r.replaced == [] and Model(conn).captures[r.capture_id].documents[0].document != doc
    assert (files_folder(root, RIGGING) / "2026-11-02 Rigging plan.txt").exists()


def test_use_the_one_there_is_the_default_only_for_the_same_bytes_in_a_saved_file_on_disk(env, tmp_path):
    """Ruling 4: by SHA-256 and a saved file that's there, Use the one there; by name and size, or the file gone, Keep both."""
    conn, root, _ = env
    doc, first = rigging_plan(env, tmp_path)
    copy = share(tmp_path, "Rigging plan from Dana.txt", first.read_text(encoding="utf-8"))
    found = found_for(env, FileRow(copy.name, str(copy), save_a_copy=True), RIGGING)
    assert found.kind == SAME and found.by_hash and duplicates.default_answer(found, root) == USE
    by_size = duplicates.match(Incoming("Rigging plan.txt", size=first.stat().st_size), duplicates.held_files(Model(conn), RIGGING), Model(conn))
    assert by_size.kind == SAME and not by_size.by_hash and duplicates.default_answer(by_size, root) == BOTH
    (files_folder(root, RIGGING) / "2026-11-02 Rigging plan.txt").rename(tmp_path / "gone.txt")
    assert duplicates.default_answer(found, root) == BOTH


def test_replace_retires_every_current_saved_file_of_the_document(env, tmp_path):
    """Ruling 5: two current saved files of one document (Keep both of the same path) are both kept as old versions."""
    conn, root, _ = env
    first = share(tmp_path, "Rigging plan.txt", "Lift 1: crane 2")
    for at, answer in ((FIRST, ""), (LATER, BOTH)):
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(first.name, str(first), "Lifts.", save_a_copy=True, answer=answer)]), at)
    doc = next(d.id for d in Model(conn).documents.values() if d.original == str(first))
    assert len(Model(conn).saved_of(doc)) == 2
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 1: crane 4")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), "", save_a_copy=True, answer=REPLACE, match=doc)]), LATER2)
    m = Model(conn)
    assert [c.name for c in m.saved_of(doc)] == ["2026-11-12 Rigging plan rev B.txt"]
    assert sorted(c.name for c in m.copies_of(RIGGING) if c.old) == ["2026-11-02 Rigging plan (replaced 2026-11-12).txt",
                                                                     "2026-11-09 Rigging plan (replaced 2026-11-12).txt"]
    assert sorted(p.name for p in (files_folder(root, RIGGING) / "_old versions").iterdir()) == [
        "2026-11-02 Rigging plan (replaced 2026-11-12).txt", "2026-11-09 Rigging plan (replaced 2026-11-12).txt"]
    assert [p.name for p in files_folder(root, RIGGING).iterdir() if p.is_file()] == ["2026-11-12 Rigging plan rev B.txt"]


def test_the_new_file_goes_to_the_captures_own_projects_folder(env, tmp_path):
    """Ruling 5: a document saved under two projects: the match and the new file are the capture's project's."""
    conn, root, _ = env
    first = share(tmp_path, "Rigging plan.txt", "Lift 1: crane 2")
    saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(first.name, str(first), "Lifts.", save_a_copy=True)]))
    saved(env, CaptureDraft(task="T000017", types={"note"}, files=[FileRow(first.name, str(first), "Lifts.", save_a_copy=True)]), LATER)
    doc = next(d.id for d in Model(conn).documents.values() if d.original == str(first))
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 1: crane 4")
    found = found_for(env, FileRow(rev.name, str(rev), save_a_copy=True), RIGGING)
    assert (found.held.task, found.held.saved.task) == (RIGGING, RIGGING)
    r = saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), "", save_a_copy=True, answer=REPLACE, match=doc)]),
              LATER2)
    m = Model(conn)
    assert [(c.task, c.name) for c in m.saved_of(doc)] == [(RIGGING, "2026-11-12 Rigging plan rev B.txt")]
    assert (files_folder(root, "T000017") / "_old versions" / "2026-11-09 Rigging plan (replaced 2026-11-12).txt").exists()
    # The second review, 4: the other task's saved file is said in the message, and its page is written again.
    assert r.message.endswith("Its saved file on Rails need to be painted red is kept in _old versions too.")
    assert "(replaced 2026-11-12)" in (root / "Tasks" / "T000017" / "Task.md").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name != "nt", reason="Windows holds an open file where it is")
def test_a_file_held_open_isnt_moved_or_copied(env, tmp_path):
    """Ruling 7: with the old file open in another program, the save stops, and nothing is left in _old versions."""
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    before, copies = everything(root), Model(conn).copies
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    with open(files_folder(root, RIGGING) / "2026-11-02 Rigging plan.txt", "rb"), pytest.raises(SaveError) as e:
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), save_a_copy=True, answer=REPLACE, match=doc)]), LATER)
    assert e.value.focus == "file:0"
    assert everything(root) == before and Model(conn).copies == copies


def test_any_failure_after_the_moves_puts_the_old_file_back(env, tmp_path, monkeypatch):
    """Ruling 8: not only a SaveError: any exception after the moves, the commit's included, moves them back first."""
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    before = {p for p in everything(root) if "/Files/" in p}
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")

    def broken(*args, **kwargs):
        raise RuntimeError("something else")

    monkeypatch.setattr(captures, "write_capture_md", broken)
    with pytest.raises(RuntimeError):
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), save_a_copy=True, answer=REPLACE, match=doc)]), LATER)
    assert {p for p in everything(root) if "/Files/" in p} == before
    monkeypatch.undo()
    real = save.transaction

    @contextmanager
    def commit_fails(c):
        if c.in_transaction:
            yield c
            return
        with real(c):
            yield c
            raise sqlite3.OperationalError("database is locked")  # where the COMMIT would fail

    monkeypatch.setattr(save, "transaction", commit_fails)
    with pytest.raises(sqlite3.OperationalError):
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), save_a_copy=True, answer=REPLACE, match=doc)]), LATER)
    assert {p for p in everything(root) if "/Files/" in p} == before and not Model(conn).copies[-1].old


# ---- fixed after the second review of 2026-11-30 ----
def test_a_keep_both_row_on_a_replaced_documents_original_is_a_document_of_its_own(env, tmp_path):
    """Second review, 1: a row answered Keep both that reaches the document another row replaces (its original, edited
    since) is a real Keep both: a document of its own, saved as the row says, so its content is in DocRepo."""
    conn, root, _ = env
    doc, first = rigging_plan(env, tmp_path)
    first.write_text("EDITED ORIGINAL: crane 3", encoding="utf-8")
    rev = share(tmp_path, "Rigging plan rev B.txt", "NEW: crane 4")
    rows = [FileRow(first.name, str(first), "", save_a_copy=True, answer=BOTH, match=doc),
            FileRow(rev.name, str(rev), "", save_a_copy=True, answer=REPLACE, match=doc)]
    r = saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=rows), LATER)
    m = Model(conn)
    kept = [d for d in m.captures[r.capture_id].documents if d.document != doc]
    assert len(kept) == 1 and kept[0].save_a_copy and m.documents[kept[0].document].original == str(first)
    assert (files_folder(root, RIGGING) / "2026-11-09 Rigging plan.txt").read_text(encoding="utf-8") == "EDITED ORIGINAL: crane 3"
    assert (files_folder(root, RIGGING) / "2026-11-09 Rigging plan rev B.txt").read_text(encoding="utf-8") == "NEW: crane 4"
    assert r.problems == [] and r.replaced == [doc]


def test_a_put_back_refused_is_named_with_where_it_is_and_where_it_belongs(env, tmp_path, monkeypatch):
    """Second review, 2: an old file that can't go back to Files (held open past the wait) is named in the SaveError."""
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    monkeypatch.setattr(safe_fs, "REPLACE_PATIENCE", 0.05)
    old_versions = files_folder(root, RIGGING) / "_old versions"
    held = []

    def broken(*args, **kwargs):
        held.extend(open(q, "rb") for q in old_versions.iterdir())
        raise OSError("disk full")

    monkeypatch.setattr(captures, "write_capture_md", broken)
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    try:
        with pytest.raises(SaveError) as e:
            saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), save_a_copy=True, answer=REPLACE, match=doc)]),
                  LATER)
    finally:
        for h in held:
            h.close()
    words = str(e.value)
    assert "capture.md couldn't be written" in words
    assert "Tasks\\T000012\\Files\\_old versions\\2026-11-02 Rigging plan (replaced 2026-11-09).txt" in words
    assert "Tasks\\T000012\\Files\\2026-11-02 Rigging plan.txt" in words
    assert (old_versions / "2026-11-02 Rigging plan (replaced 2026-11-09).txt").exists()  # where the words say it is


@pytest.mark.skipif(os.name != "nt", reason="Windows holds an open file where it is")
def test_a_put_back_waits_out_a_short_hold(env, tmp_path, monkeypatch):
    """Second review, 2: a put-back refused for a moment (an indexer, a preview) is tried again, as ``_replace`` does."""
    conn, root, _ = env
    doc, _ = rigging_plan(env, tmp_path)
    old_versions = files_folder(root, RIGGING) / "_old versions"

    def broken(*args, **kwargs):
        for q in old_versions.iterdir():
            h = open(q, "rb")
            threading.Timer(0.2, h.close).start()
        raise OSError("disk full")

    monkeypatch.setattr(captures, "write_capture_md", broken)
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    with pytest.raises(SaveError) as e:
        saved(env, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(rev.name, str(rev), save_a_copy=True, answer=REPLACE, match=doc)]), LATER)
    assert "_old versions" not in str(e.value)
    assert (files_folder(root, RIGGING) / "2026-11-02 Rigging plan.txt").exists() and not any(old_versions.iterdir())
