"""A discarded capture's saved files leave its tasks' files (release 5.242, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decision 1075), without Qt: a saved file whose capture is discarded, on one of that
capture's tasks, with no live capture on the task listing it and no old version of it there, is left out of ``Model.copies``
and so out of every list that reads it; its file stays in the task's Files folder, and Bring back lists it again. The
examples are made up."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from docrepo import capacity, db, edits, file_edits, overview, save, search
from docrepo.config import Settings
from docrepo.duplicates import REPLACE
from docrepo.model import Model
from docrepo.sample import load_sample, write_sample_files
from docrepo.save import CaptureDraft, FileRow, save_capture

FIRST = datetime(2026, 11, 2, 9, 30)
LATER = datetime(2026, 11, 9, 10, 0)
SETTINGS = Settings(me="P001")
INSTALLATION, RIGGING = "T000008", "T000012"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    write_sample_files(conn, data_root, fs)
    capacity.rebuild_all(conn, FIRST.date(), SETTINGS)
    yield conn, data_root, fs
    conn.close()


def share(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / "share" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def save_file(env, tmp_path, task: str = RIGGING, name: str = "Pump curve.txt", at: datetime = FIRST, saved: bool = True,
              **draft) -> tuple[save.SaveResult, str]:
    conn, root, fs = env
    path = share(tmp_path, name, f"Design point for {name}")
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=task, types={"note"}, files=[FileRow(path.name, str(path), "", save_a_copy=saved)], **draft), at)
    return r, Model(conn).captures[r.capture_id].documents[0].document


def discard(env, capture_id: str) -> None:
    conn, root, fs = env
    edits.discard_capture(conn, root, fs, capture_id, "Saved by mistake", LATER)


def test_a_discarded_captures_saved_file_leaves_the_task(env, tmp_path):
    conn, root, fs = env
    r, doc = save_file(env, tmp_path)
    on_disk = root / "Tasks" / RIGGING / "Files" / "2026-11-02 Pump curve.txt"
    assert on_disk.exists() and doc in [f.document for f in Model(conn).files_of(RIGGING)]
    discard(env, r.capture_id)
    m = Model(conn)
    assert doc not in [f.document for f in m.files_of(RIGGING)]
    assert m.saved_of(doc) == [] and m.copies_of(RIGGING) == [] and RIGGING not in m.document_holders(doc)
    assert [(f.task, f.document) for f in m.discarded_copies] == [(RIGGING, doc)]
    assert doc not in [x.id for x in overview.build(m, root, RIGGING, {}) if x.kind == "file"]  # Find files
    assert not [x for x in search.search(conn, m, "Pump curve") if x.group == "Saved file"]  # search's Saved file group
    assert m.only_in_discarded(doc)  # so it leaves the Documents view and the counts, as SPEC says a discard does
    assert on_disk.exists()  # nothing on disk moved


def test_bring_back_lists_it_again(env, tmp_path):
    conn, root, fs = env
    r, doc = save_file(env, tmp_path)
    discard(env, r.capture_id)
    edits.bring_back_capture(conn, root, fs, r.capture_id, LATER)
    m = Model(conn)
    assert [f.kind for f in m.files_of(RIGGING) if f.document == doc] == ["Saved file"] and m.discarded_copies == []


def test_saves_undo_leaves_nothing_behind(env, tmp_path):
    """Save's Undo discards the capture (release 5.91), whose promise is that nothing is left but the capture in Discarded."""
    conn, root, fs = env
    r, doc = save_file(env, tmp_path)
    assert save.can_undo(r)
    edits.discard_capture(conn, root, fs, r.capture_id, save.UNDONE, FIRST)
    assert doc not in [f.document for f in Model(conn).files_of(RIGGING)]


def test_a_live_capture_on_the_task_keeps_it(env, tmp_path):
    conn, root, fs = env
    r, doc = save_file(env, tmp_path)
    path = Path(Model(conn).documents[doc].original)
    # A second capture on the same task links the same file (Use the one there would; here, the same original).
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=RIGGING, types={"note"}, files=[FileRow(path.name, str(path), "")]), LATER)
    assert sum(doc in c.document_ids for c in Model(conn).live_captures()) == 2
    discard(env, r.capture_id)
    assert [f.kind for f in Model(conn).files_of(RIGGING) if f.document == doc] == ["Saved file"]


def test_an_old_version_keeps_the_pair(env, tmp_path):
    """Replace it (release 5.206) made an old version of the document on the task: the saved file it was replaced by stays,
    even when the capture that saved the new one is discarded (decision 917 keeps the pair together)."""
    conn, root, fs = env
    _, doc = save_file(env, tmp_path, name="Rigging plan.txt")
    rev = share(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")
    r2 = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=RIGGING, types={"note"}, files=[
        FileRow(rev.name, str(rev), "", save_a_copy=True, answer=REPLACE, match=doc)]), LATER)
    assert [f.kind for f in Model(conn).files_of(RIGGING) if f.document == doc] == ["Saved file", "Old version"]
    discard(env, r2.capture_id)
    assert [f.kind for f in Model(conn).files_of(RIGGING) if f.document == doc] == ["Saved file", "Old version"]


def test_a_moved_file_never_goes(env, tmp_path):
    """Move (decision 1078) keeps the record's capture: on a task that capture isn't on, its discard leaves the file."""
    conn, root, fs = env
    r, doc = save_file(env, tmp_path)
    copy = Model(conn).saved_of(doc)[0]
    file_edits.move(conn, root, fs, file_edits.Target(RIGGING, doc, "Saved file", copy.id), INSTALLATION, LATER)
    discard(env, r.capture_id)
    m = Model(conn)
    assert [(f.task, f.kind) for f in m.files_of(INSTALLATION) if f.document == doc] == [(INSTALLATION, "Saved file")]
    assert m.discarded_copies == []


def test_the_scale_roots_usual_case_reads_no_further(env):
    """No saved file's capture is discarded: nothing's left out, and nothing more is worked out."""
    m = Model(env[0])
    assert m.discarded_copies == [] and len(m.copies) == 3
