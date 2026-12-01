"""Release 5.214 (the design workspace's docs/mods/paths-glossaries-meetings-plan.md, decisions 923 to 927): a path DocRepo
can't reach when it's added is kept as a linked file, and Save links it without reading it. These are Save's side; the
window's are in ``test_unfound_paths_ui.py``."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import capacity, db, duplicates
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import UNFOUND_TEXT, CaptureDraft, FileRow, save_capture

AT = datetime(2026, 10, 16, 9, 30)
SETTINGS = Settings(me="P001")


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, AT.date(), SETTINGS)
    yield conn, data_root, fs
    conn.close()


def save(env, draft: CaptureDraft):
    conn, root, fs = env
    return save_capture(conn, root, fs, SETTINGS, draft, AT)


def doc_of(conn, original: str):
    return next(d for d in Model(conn).documents.values() if (d.original or "").lower() == original.lower())


def saved_copies(conn, doc: str) -> list:
    return conn.execute("SELECT task, name FROM saved_copies WHERE document = ?", (doc,)).fetchall()


def link_of(conn, capture: str, doc: str):
    return conn.execute("SELECT save_a_copy, extract FROM capture_documents WHERE capture = ? AND document = ?", (capture, doc)).fetchone()


def test_an_unfound_path_is_linked_and_not_read(env):
    """Decision 925: no problem at Save, no saved file, and its page says it wasn't found."""
    conn, root, _ = env
    typed = "\\\\server\\share\\P-204A\\Seal kit list.xlsx"  # as typed: nothing there
    row = FileRow("Seal kit list.xlsx", typed, "Seal kits for P-204A.", save_a_copy=True, extract=True, found=False)
    r = save(env, CaptureDraft(content="The seal kits.", task="T000008", types={"note"}, files=[row]))
    assert r.capture_id and r.problems == []
    d = doc_of(conn, typed)
    assert (d.original, d.text_status, d.text_note, d.description) == (typed, "error", UNFOUND_TEXT, "Seal kits for P-204A.")
    assert tuple(link_of(conn, r.capture_id, d.id)) == (0, 0)  # linked, whatever the row said
    assert saved_copies(conn, d.id) == []
    assert not (root / "Documents" / d.id / "extracted.txt").exists()
    assert not (root / "Tasks" / "T000008" / "Files").exists() or not any((root / "Tasks" / "T000008" / "Files").iterdir())


def test_an_unfound_path_is_never_compared(tmp_path):
    """No versions question about a file DocRepo can't read (decision 925)."""
    gone = tmp_path / "Rigging plan.docx"
    assert duplicates.incoming(FileRow("Rigging plan.docx", str(gone), found=False)) is None
    assert duplicates.incoming(FileRow("Rigging plan.docx", str(gone))) is not None  # as before for a row that was found


def test_an_unfound_path_of_a_tracked_document_leaves_it_as_it_is(env, tmp_path):
    conn, root, _ = env
    original = tmp_path / "share" / "Pump curve.txt"
    original.parent.mkdir()
    original.write_text("Design point 38 kW", encoding="utf-8")
    save(env, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("Pump curve.txt", str(original), "Pump curve.")]))
    d = doc_of(conn, str(original))
    assert (d.text_status, d.text_chars) == ("ok", 18)
    original.unlink()  # the drive isn't there now
    r = save(env, CaptureDraft(task="T000008", types={"note"},
                               files=[FileRow("Pump curve.txt", str(original).upper(), "", found=False)]))
    assert r.problems == []
    again = Model(conn).documents[d.id]
    assert (again.text_status, again.text_chars, again.text_note, again.description) == ("ok", 18, d.text_note, "Pump curve.")
    assert (root / "Documents" / d.id / "extracted.txt").read_text(encoding="utf-8") == "Design point 38 kW"
    assert link_of(conn, r.capture_id, d.id) is not None  # the capture lists it


def test_a_failed_read_keeps_a_documents_text(env, tmp_path):
    """Decision 925, for every row: a reused document that has text keeps it when its file can't be opened now."""
    conn, root, _ = env
    original = tmp_path / "Lift plan.txt"
    original.write_text("Crane at 40 t", encoding="utf-8")
    save(env, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("Lift plan.txt", str(original), "Lift plan.")]))
    d = doc_of(conn, str(original))
    original.unlink()
    r = save(env, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("Lift plan.txt", str(original), "")]))
    assert any("Lift plan.txt couldn't be opened" in p for p in r.problems)  # said, as before
    again = Model(conn).documents[d.id]
    assert (again.text_status, again.text_chars) == ("ok", 13)
    assert (root / "Documents" / d.id / "extracted.txt").read_text(encoding="utf-8") == "Crane at 40 t"


def test_a_saved_file_that_couldnt_be_made_is_linked(env, tmp_path):
    """Decision 926: no saved file's record names a file that isn't there, and the capture says it linked it."""
    conn, root, _ = env
    gone = tmp_path / "Valve list.txt"
    r = save(env, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("Valve list.txt", str(gone), "V-110 list.", save_a_copy=True)]))
    d = doc_of(conn, str(gone))
    assert any("Valve list.txt couldn't be saved in DocRepo" in p for p in r.problems)
    assert saved_copies(conn, d.id) == [] and link_of(conn, r.capture_id, d.id)["save_a_copy"] == 0
    assert d.text_status == "error"  # a new document with no text: as before


def test_a_copy_that_fails_reads_the_file_where_it_is(env, tmp_path, monkeypatch):
    conn, root, fs = env
    original = tmp_path / "Rigging plan.txt"
    original.write_text("Two slings", encoding="utf-8")

    def refuse(src, dst):
        raise PermissionError(dst)

    monkeypatch.setattr(fs, "copy_file", refuse)
    r = save(env, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("Rigging plan.txt", str(original), "", save_a_copy=True)]))
    d = doc_of(conn, str(original))
    assert any("so it's read where it is for now" in p for p in r.problems)
    assert saved_copies(conn, d.id) == [] and link_of(conn, r.capture_id, d.id)["save_a_copy"] == 0
    assert (Model(conn).documents[d.id].text_status, Model(conn).documents[d.id].text_chars) == ("ok", 10)


def test_an_unfiled_capture_whose_copy_failed_holds_no_file(env, tmp_path):
    from docrepo import captures

    conn, root, _ = env
    gone = tmp_path / "Gasket sizes.txt"
    r = save(env, CaptureDraft(content="Gaskets.", files=[FileRow("Gasket sizes.txt", str(gone), "", save_a_copy=True)]))
    m = Model(conn)
    d = doc_of(conn, str(gone))
    assert link_of(conn, r.capture_id, d.id)["save_a_copy"] == 0
    assert captures.held_files(root, m, m.captures[r.capture_id]) == {}
    assert captures.file_of(root, m, d.id) == gone  # where it was linked
