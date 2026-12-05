"""Remove from this task and Move to another task (release 5.242, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decisions 1076 to 1080), without Qt, on throwaway data roots: every file kept
(a removed saved file in its task's ``Files\\_removed``, a moved one in the other task's Files), the captures on the task
unlinked, the pages, pins and history following, ``capture.md`` and search untouched, files renamed last and back on any
failure, and Undo putting it all back. The names are made up."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from docrepo import capacity, captures, check, db, edits, file_edits, notes_page, pins, search, views
from docrepo.config import Settings
from docrepo.duplicates import REPLACE
from docrepo.file_edits import FileHeld, Target
from docrepo.model import Model
from docrepo.sample import load_sample, write_sample_files
from docrepo.save import CaptureDraft, FileRow, NewTaskFields, save_capture

FIRST = datetime(2026, 11, 2, 9, 30)
LATER = datetime(2026, 11, 9, 10, 0)
UNDONE = datetime(2026, 11, 9, 10, 0, 5)
SETTINGS = Settings(me="P001")
REACTOR, INSTALLATION, RIGGING = "T000001", "T000008", "T000012"


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    write_sample_files(conn, data_root, fs)
    capacity.rebuild_all(conn, FIRST.date(), SETTINGS)
    search.rebuild(conn, data_root)
    yield conn, data_root, fs
    conn.close()


@dataclass
class World:
    conn: sqlite3.Connection
    root: Path
    fs: object
    share: Path
    pump: str  # "P-204A pump replacement", under Reactor impeller upgrade
    valve: str  # "Valve V-110", under Installation


@pytest.fixture
def w(env, tmp_path) -> World:
    conn, root, fs = env
    share = tmp_path / "share"
    share.mkdir()
    made = []
    for parent, title in ((REACTOR, "P-204A pump replacement"), (INSTALLATION, "Valve V-110")):
        r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=parent, types={"new_task"}, new_task=NewTaskFields(title=title)), FIRST)
        made.append(r.created_task)
    return World(conn, root, fs, share, *made)


def a_file(w: World, name: str, text: str = "") -> Path:
    path = w.share / name
    path.write_text(text or f"Made-up text of {name}", encoding="utf-8")
    return path


def save(w: World, task: str, *rows: FileRow, at: datetime = FIRST, content: str = "", types=frozenset({"note"}), **draft) -> str:
    r = save_capture(w.conn, w.root, w.fs, SETTINGS, CaptureDraft(content=content, task=task, types=set(types), files=list(rows), **draft), at)
    return r.capture_id


def saved_row(w: World, name: str, description: str = "") -> FileRow:
    return FileRow(name, str(a_file(w, name)), description, save_a_copy=True)


def linked_row(w: World, name: str) -> FileRow:
    return FileRow(name, str(a_file(w, name)), "")


def doc_of(w: World, capture_id: str, n: int = 0) -> str:
    return Model(w.conn).captures[capture_id].documents[n].document


def target(w: World, task: str, doc: str) -> Target:
    (t,) = file_edits.targets(Model(w.conn), doc, [task])
    return t


def kinds(w: World, task: str) -> list[tuple[str, str]]:
    return [(f.kind, f.name) for f in Model(w.conn).files_of(task)]


def everything(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def files_folder(w: World, task: str) -> Path:
    return w.root / "Tasks" / task / "Files"


def history(w: World, task: str) -> list[tuple[str | None, str | None, str]]:
    return [(e.from_value, e.to_value, e.via) for e in Model(w.conn).status_log_of(task) if getattr(e, "field", None) == "File"]


def state(w: World) -> dict[str, list[tuple]]:
    """docs.db's rows a Remove or a Move changes."""
    q = w.conn.execute
    return {t: [tuple(r) for r in q(f"SELECT * FROM {t} ORDER BY rowid")]  # noqa: S608 - the table names are the test's own
            for t in ("saved_copies", "capture_documents", "task_pins", "status_log", "task_pages", "task_page_versions")}


# ---- the small helpers ----
def test_free_name():
    assert captures.free_name("2026-11-02 Pump curve.pdf", []) == "2026-11-02 Pump curve.pdf"
    assert captures.free_name("2026-11-02 Pump curve.pdf", ["2026-11-02 PUMP curve.pdf"]) == "2026-11-02 Pump curve (2).pdf"
    assert captures.free_name("a.pdf", ["a.pdf", "a (2).pdf"]) == "a (3).pdf"
    assert captures.free_name("Specs", ["specs"]) == "Specs (2)" and captures.free_name(".env", [".env"]) == ".env (2)"


def test_pin_at_puts_a_pin_back_in_its_place(w):
    for d in ("D000001", "D000002", "D000003"):
        pins.set_pinned(w.conn, RIGGING, d, True)
    pins.set_pinned(w.conn, RIGGING, "D000002", False)
    pins.pin_at(w.conn, RIGGING, "D000002", 1)
    assert pins.pins_of(w.conn, RIGGING) == ["D000001", "D000002", "D000003"]
    pins.pin_at(w.conn, RIGGING, "D000004", 99)
    assert pins.pins_of(w.conn, RIGGING)[-1] == "D000004"


def test_targets_for_a_pages_links(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"), linked_row(w, "Pump spec.txt"))
    pc, spec = doc_of(w, c), doc_of(w, c, 1)
    m = Model(w.conn)
    copy = m.saved_of(pc)[0]
    scope = m.scope_ids(REACTOR, "descendants")
    assert file_edits.targets_for_href(m, f"show:copy:{copy.id}", scope) == [Target(w.pump, pc, "Saved file", copy.id)]
    assert file_edits.targets_for_href(m, f"show:doc:{spec}", scope) == [Target(w.pump, spec, "Linked file")]
    assert file_edits.targets_for_href(m, f"opendoc:{spec}", scope) == file_edits.targets_for_href(m, f"doc:{spec}", scope)
    assert file_edits.targets_for_href(m, f"show:copy:{copy.id}", [RIGGING]) == []  # not in the page's scope
    for href in (f"task:{w.pump}", "openurl:https%3A%2F%2Fexample.com", "show:doc:D999999", "show:capture:C000001", "person:P001"):
        assert file_edits.targets_for_href(m, href, scope) == []


# ---- Remove (decision 1077) ----
def test_remove_a_saved_file_keeps_its_file_in_removed(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    doc = doc_of(w, c)
    before = everything(w.root)
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    assert out.message == "Removed Pump curve.txt from P-204A pump replacement. Its file is in Files\\_removed." and out.problems == []
    m = Model(w.conn)
    assert m.copies_of(w.pump) == [] and m.files_of(w.pump) == []
    assert (files_folder(w, w.pump) / "_removed" / "2026-11-02 Pump curve.txt").read_text(encoding="utf-8") == "Made-up text of Pump curve.txt"
    after = everything(w.root)
    gone, came = before - after, after - before
    assert gone == {f"Tasks/{w.pump}/Files/2026-11-02 Pump curve.txt"}  # nothing deleted: the one file moved
    assert f"Tasks/{w.pump}/Files/_removed/2026-11-02 Pump curve.txt" in came
    assert {p for p in came if "/Files/" in p} == {f"Tasks/{w.pump}/Files/_removed/2026-11-02 Pump curve.txt"}
    assert isinstance(out.undo, file_edits.Done) and out.model is not None


def test_a_name_taken_in_removed_gets_a_number(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    w.fs.write_text(files_folder(w, w.pump) / "_removed" / "2026-11-02 Pump curve.txt", "removed before")
    file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc_of(w, c)), LATER)
    assert sorted(p.name for p in (files_folder(w, w.pump) / "_removed").iterdir()) == ["2026-11-02 Pump curve (2).txt", "2026-11-02 Pump curve.txt"]
    assert (files_folder(w, w.pump) / "_removed" / "2026-11-02 Pump curve.txt").read_text(encoding="utf-8") == "removed before"


def replaced(w: World) -> tuple[str, str]:
    """Rigging plan.txt saved on the pump task, then replaced by rev B: its document and the replacing capture."""
    c = save(w, w.pump, saved_row(w, "Rigging plan.txt"))
    doc = doc_of(w, c)
    rev = a_file(w, "Rigging plan rev B.txt", "Lift 2: crane 4")
    c2 = save(w, w.pump, FileRow(rev.name, str(rev), "", save_a_copy=True, answer=REPLACE, match=doc), at=LATER)
    return doc, c2


def test_remove_takes_the_old_versions_with_the_saved_file(w):
    doc, _ = replaced(w)
    assert [k for k, _ in kinds(w, w.pump)] == ["Saved file", "Old version"]
    t = target(w, w.pump, doc)
    m = Model(w.conn)
    title, text, yes = file_edits.words(m, file_edits.plan_remove(m, t), w.pump)
    assert "Its old version goes with it." in text and yes == "Remove"
    file_edits.remove(w.conn, w.root, w.fs, t, LATER)
    assert kinds(w, w.pump) == [] and Model(w.conn).copies_of(w.pump) == []
    assert sorted(p.name for p in (files_folder(w, w.pump) / "_removed").iterdir()) == [
        "2026-11-02 Rigging plan (replaced 2026-11-09).txt", "2026-11-09 Rigging plan rev B.txt"]
    assert not any((files_folder(w, w.pump) / "_old versions").iterdir())


def test_remove_an_old_version_alone(w):
    doc, _ = replaced(w)
    m = Model(w.conn)
    old = next(f for f in m.copies_of(w.pump) if f.old)
    (t,) = file_edits.targets(m, doc, [w.pump], old.id)
    assert t.kind == "Old version"
    plan = file_edits.plan_remove(m, t)
    assert plan.links == [] and plan.leaves == [] and [f.id for f in plan.copies] == [old.id]
    page = notes_page.get(w.conn, w.pump)
    file_edits.remove(w.conn, w.root, w.fs, t, LATER)
    assert kinds(w, w.pump) == [("Saved file", "2026-11-09 Rigging plan rev B.txt")]
    assert (files_folder(w, w.pump) / "_removed" / old.name).exists() and not (files_folder(w, w.pump) / "_old versions" / old.name).exists()
    assert notes_page.get(w.conn, w.pump) == page  # the document is still on the task: its lines stay
    assert history(w, w.pump) == [("Rigging plan (replaced 2026-11-09).txt", "Removed", "Browse tool")]


def test_remove_a_saved_file_unlinks_the_captures_that_brought_it(w):
    """A capture on two tasks: it made Valve's subtask and updated Valve. Its file is saved on one of them, and only linked
    on the other; a third task of another capture has a saved file of its own of the same document."""
    c = save(w, w.valve, saved_row(w, "Valve datasheet.txt"), types={"new_task", "update"}, new_task=NewTaskFields(title="Order the valve"))
    m = Model(w.conn)
    on = m.capture_tasks(m.captures[c])
    doc = doc_of(w, c)
    holder = m.saved_of(doc)[0].task
    other = next(t for t in on if t != holder)
    assert [k for k, _ in kinds(w, other)] == ["Linked file"]
    # Rigging plan holds the same document saved, with a file of its own.
    captures.add_saved_copy(w.conn, task=RIGGING, name="2026-11-02 Valve datasheet.txt", document=doc)
    w.fs.write_text(files_folder(w, RIGGING) / "2026-11-02 Valve datasheet.txt", "kept")
    t = target(w, holder, doc)
    plan = file_edits.plan_remove(Model(w.conn), t)
    assert plan.leaves == [holder, other]
    file_edits.remove(w.conn, w.root, w.fs, t, LATER)
    m = Model(w.conn)
    assert doc not in m.captures[c].document_ids  # unlinked, so it doesn't come back as a linked file
    assert kinds(w, holder) == [] and kinds(w, other) == []
    assert [k for k, _ in kinds(w, RIGGING)] == ["Saved file"]  # its own saved file keeps it


def test_remove_a_linked_file_touches_no_file(w):
    path = a_file(w, "Pump spec.txt")
    c = save(w, w.pump, FileRow(path.name, str(path), ""))
    doc = doc_of(w, c)
    before = everything(w.root)
    m = Model(w.conn)
    title, text, yes = file_edits.words(m, file_edits.plan_remove(m, target(w, w.pump, doc)), w.pump)
    assert text == "Pump spec.txt comes off P-204A pump replacement. The file stays where it is."
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    assert out.message == "Removed Pump spec.txt from P-204A pump replacement."
    assert kinds(w, w.pump) == [] and path.read_text(encoding="utf-8") == "Made-up text of Pump spec.txt"
    assert {p for p in everything(w.root) ^ before if "/Files/" in p or "share" in p} == set()


def test_remove_a_link(w):
    c = save(w, w.pump, FileRow("https://example.com/pumps/p-204a", "https://example.com/pumps/p-204a", ""))
    doc = doc_of(w, c)
    t = target(w, w.pump, doc)
    assert t.kind == "Link"
    m = Model(w.conn)
    assert file_edits.words(m, file_edits.plan_remove(m, t), w.pump)[1] == "The link comes off P-204A pump replacement."
    file_edits.remove(w.conn, w.root, w.fs, t, LATER)
    assert kinds(w, w.pump) == []


def test_remove_a_folder(w):
    folder = w.share / "Specs"
    folder.mkdir()
    c = save(w, w.pump, FileRow("Specs", str(folder) + "\\", ""))
    doc = doc_of(w, c)
    t = target(w, w.pump, doc)
    assert t.kind == "Folder"
    m = Model(w.conn)
    assert file_edits.words(m, file_edits.plan_remove(m, t), w.pump)[1] == "Specs comes off P-204A pump replacement. The folder stays where it is."
    file_edits.remove(w.conn, w.root, w.fs, t, LATER)
    assert kinds(w, w.pump) == [] and folder.is_dir()


def attachment(w: World, task: str) -> tuple[str, str, Path]:
    """An email attachment kept in its capture's folder, as before release 5.145: its capture, its document and its file."""
    c = save(w, task, linked_row(w, "Quote request.txt"), content="The vendor's quote came in.")
    m = Model(w.conn)
    cap = m.captures[c]
    w.conn.execute("INSERT INTO documents (id, name, capture) VALUES ('D000900', 'Quote 4471.txt', ?)", (c,))
    w.conn.execute("INSERT INTO capture_documents (capture, document, pos, save_a_copy, extract) VALUES (?, 'D000900', 2, 0, 0)", (c,))
    w.conn.commit()
    path = w.fs.write_text(captures.capture_folder(w.root, c, cap.saved) / "attachments" / "Quote 4471.txt", "quote")
    return c, "D000900", path


def test_remove_an_email_attachment_leaves_it_in_its_capture_folder(w):
    c, doc, path = attachment(w, w.pump)
    t = target(w, w.pump, doc)
    assert t.kind == "Email attachment"
    m = Model(w.conn)
    assert file_edits.words(m, file_edits.plan_remove(m, t), w.pump)[1] == (
        "Quote 4471.txt comes off P-204A pump replacement. It stays with its email, in the email's capture.")
    file_edits.remove(w.conn, w.root, w.fs, t, LATER)
    assert kinds(w, w.pump) == [("Linked file", "Quote request.txt")] and path.read_text(encoding="utf-8") == "quote"


# ---- what follows (decision 1079) ----
def test_remove_takes_the_file_lines_off_the_page(w):
    sketch = w.share / "Sketch.png"
    sketch.write_bytes(b"\x89PNG made up")
    c = save(w, w.pump, saved_row(w, "Pump curve.txt", "Design point"), FileRow(sketch.name, str(sketch), "A sketch", save_a_copy=True),
             content="Notes on the pump.")
    c2 = save(w, w.pump, linked_row(w, "Pump spec.txt"), at=datetime(2026, 11, 3, 9, 0))  # a block of its file alone, on its own day
    page = notes_page.get(w.conn, w.pump)
    edits.save_page(w.conn, w.root, w.fs, w.pump, page.replace("Notes on the pump.", "Notes on the pump.\nMy own line about the pump."), FIRST)
    assert "- ![Sketch.png](document:" in page and "  - A sketch" in page and "# Tue 3 Nov 2026" in page
    pc, pic, spec = doc_of(w, c), doc_of(w, c, 1), doc_of(w, c2)
    for doc in (pic, spec):
        file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    page = notes_page.get(w.conn, w.pump)
    assert f"(document:{pic})" not in page and "A sketch" not in page and f"(document:{spec})" not in page
    assert "# Tue 3 Nov 2026" not in page  # the day heading left with nothing under it went too
    assert f"[File: Pump curve.txt, Design point](document:{pc})" in page and "Notes on the pump." in page
    assert "My own line about the pump." in page
    assert f"(document:{pic})" in notes_page.version(w.conn, w.pump, FIRST.date().isoformat())  # the earlier day's version keeps it


def test_without_file_leaves_a_page_without_it_alone():
    page = "# Mon 2 Nov 2026\nWords.\n[File: a.pdf](document:D000001)"
    assert file_edits.without_file(page, "D000009") == page
    assert file_edits.without_file(page, "D000001") == "# Mon 2 Nov 2026\nWords."
    assert file_edits.without_file("", "D000001") == ""


def test_remove_takes_the_pin_off_and_writes_task_md(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"), linked_row(w, "Pump spec.txt"))
    pc, spec = doc_of(w, c), doc_of(w, c, 1)
    for d in (spec, pc):
        pins.set_pinned(w.conn, w.pump, d, True)
    edits.write_touched_pages(w.conn, w.root, w.fs, FIRST, [], [w.pump], None)
    task_md = w.root / "Tasks" / w.pump / "Task.md"

    def key_documents() -> str:
        return next(x for x in task_md.read_text(encoding="utf-8").splitlines() if x.startswith("Key documents:"))

    assert "Pump curve.txt" in key_documents() and "Pump spec.txt" in key_documents()
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, pc), LATER)
    assert pins.pins_of(w.conn, w.pump) == [spec] and out.undo.plan.pins == [(w.pump, 1)]
    assert "Pump curve.txt" not in key_documents() and "Pump spec.txt" in key_documents()


def test_remove_writes_a_file_line_in_each_history(w):
    c = save(w, w.valve, linked_row(w, "Valve datasheet.txt"), types={"new_task", "update"}, new_task=NewTaskFields(title="Order the valve"))
    m = Model(w.conn)
    on = m.capture_tasks(m.captures[c])
    file_edits.remove(w.conn, w.root, w.fs, target(w, w.valve, doc_of(w, c)), LATER)
    for t in on:
        assert history(w, t) == [("Valve datasheet.txt", "Removed", "Browse tool")]


def test_capture_md_and_the_search_entries_are_untouched(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"), linked_row(w, "Pump spec.txt"), content="The pump's notes.")
    search.rebuild(w.conn, w.root)
    cap = Model(w.conn).captures[c]
    md = captures.capture_md_path(w.root, cap)
    before = md.read_bytes()
    for doc in (doc_of(w, c), doc_of(w, c, 1)):
        file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    assert md.read_bytes() == before
    assert check.run_check(w.conn, w.root, LATER).sections["The search index"] == []


def test_a_document_no_task_holds_is_not_filed_yet(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    doc = doc_of(w, c)
    file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    m = Model(w.conn)
    group = next(n for n in views.documents_tree(m) if n.kind == "group" and n.label == "Not filed yet")
    assert doc in [x.id for x in group.children]
    assert doc in [r.id for r in search.search(w.conn, m, "Pump curve") if r.group == "Document"]


def test_remove_a_saved_file_not_in_its_folder(w):
    """Not a refusal for Remove (1079): the record goes all the same, and the message says nothing was moved."""
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    doc = doc_of(w, c)
    w.fs.rename(files_folder(w, w.pump) / "2026-11-02 Pump curve.txt", w.root / "elsewhere.txt")
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    assert out.message == "Removed Pump curve.txt from P-204A pump replacement."
    assert out.problems == ["Pump curve.txt wasn't in its Files folder, so nothing was moved."]
    assert kinds(w, w.pump) == [] and (w.root / "elsewhere.txt").exists()
    file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)  # the record comes back; there was no file to move
    assert kinds(w, w.pump) == [("Saved file", "2026-11-02 Pump curve.txt")]


# ---- Move (decision 1078) ----
def test_move_a_saved_file(w):
    doc, _ = replaced(w)
    m = Model(w.conn)
    copies = {f.id: f for f in m.copies_of(w.pump)}
    t = target(w, w.pump, doc)
    title, text, yes = file_edits.words(m, file_edits.plan_move(m, t, RIGGING), w.pump)
    assert (title, yes) == ("Move to Rigging plan?", "Move")
    assert text == "Rigging plan rev B.txt moves from P-204A pump replacement's Files folder to Rigging plan's. Its old version goes with it."
    out = file_edits.move(w.conn, w.root, w.fs, t, RIGGING, LATER)
    assert out.message == "Moved Rigging plan rev B.txt to Rigging plan."
    m = Model(w.conn)
    assert m.copies_of(w.pump) == [] and kinds(w, w.pump) == []
    moved = {f.id: f for f in m.copies_of(RIGGING)}
    assert set(moved) == set(copies)  # the same records
    for i, f in moved.items():
        assert (f.task, f.name, f.from_capture, f.replaced, f.old) == (RIGGING, copies[i].name, copies[i].from_capture, copies[i].replaced, copies[i].old)
    assert (files_folder(w, RIGGING) / "2026-11-09 Rigging plan rev B.txt").exists()
    assert (files_folder(w, RIGGING) / "_old versions" / "2026-11-02 Rigging plan (replaced 2026-11-09).txt").exists()
    page = notes_page.get(w.conn, RIGGING)
    description = Model(w.conn).documents[doc].description  # the line as a capture's block writes it, with its description
    assert page.endswith(f"# Mon 9 Nov 2026\n[File: Rigging plan rev B.txt, {description}](document:{doc})")
    assert f"(document:{doc})" not in notes_page.get(w.conn, w.pump)
    assert history(w, w.pump) == [("Rigging plan rev B.txt", "Moved to Rigging plan", "Browse tool")]
    assert history(w, RIGGING) == [(None, "Rigging plan rev B.txt, moved from P-204A pump replacement", "Browse tool")]


def test_a_name_taken_in_the_other_tasks_files_gets_a_number(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    w.fs.write_text(files_folder(w, RIGGING) / "2026-11-02 Pump curve.txt", "another file of that name")
    out = file_edits.move(w.conn, w.root, w.fs, target(w, w.pump, doc_of(w, c)), RIGGING, LATER)
    assert kinds(w, RIGGING) == [("Saved file", "2026-11-02 Pump curve (2).txt")]
    assert (files_folder(w, RIGGING) / "2026-11-02 Pump curve.txt").read_text(encoding="utf-8") == "another file of that name"
    file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert kinds(w, w.pump) == [("Saved file", "2026-11-02 Pump curve.txt")]


def test_move_refuses_a_linked_file_the_same_task_a_discarded_task_and_a_task_that_has_it(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"), linked_row(w, "Pump spec.txt"))
    pc, spec = doc_of(w, c), doc_of(w, c, 1)
    m = Model(w.conn)
    with pytest.raises(edits.EditError, match="Only a saved file moves"):
        file_edits.plan_move(m, target(w, w.pump, spec), RIGGING)
    with pytest.raises(edits.EditError, match="already"):
        file_edits.plan_move(m, target(w, w.pump, pc), w.pump)
    w.conn.execute("UPDATE tasks SET discarded = '2026-11-08 10:00:00', discard_reason = 'Typed twice' WHERE id = ?", (w.valve,))
    w.conn.commit()
    with pytest.raises(edits.EditError, match="Valve V-110 is discarded"):
        file_edits.plan_move(Model(w.conn), target(w, w.pump, pc), w.valve)
    captures.add_saved_copy(w.conn, task=RIGGING, name="2026-11-02 Pump curve.txt", document=pc)
    with pytest.raises(edits.EditError, match="Rigging plan has this file already. Remove it here instead."):
        file_edits.move(w.conn, w.root, w.fs, target(w, w.pump, pc), RIGGING, LATER)
    assert kinds(w, w.pump)[0] == ("Saved file", "2026-11-02 Pump curve.txt")


def test_move_refuses_a_file_not_in_its_folder(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    w.fs.rename(files_folder(w, w.pump) / "2026-11-02 Pump curve.txt", w.root / "elsewhere.txt")
    before = state(w)
    with pytest.raises(edits.EditError, match="Pump curve.txt isn't in its Files folder, so it wasn't moved."):
        file_edits.move(w.conn, w.root, w.fs, target(w, w.pump, doc_of(w, c)), RIGGING, LATER)
    assert state(w) == before


def test_move_keeps_the_documents_versions_with_it(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    doc = doc_of(w, c)
    w.conn.execute("INSERT INTO document_versions (document, at, difference) VALUES (?, '2026-11-05 10:00:00', 'Lift 2 changed')", (doc,))
    w.conn.commit()
    assert [v.document for v in Model(w.conn).versions_of(w.pump)] == [doc]
    file_edits.move(w.conn, w.root, w.fs, target(w, w.pump, doc), RIGGING, LATER)
    m = Model(w.conn)
    assert [v.document for v in m.versions_of(RIGGING)] == [doc] and m.versions_of(w.pump) == []


# ---- one change, files last (decision 1079) ----
def test_a_held_file_changes_nothing(w, monkeypatch):
    doc, _ = replaced(w)
    files_before, rows_before = everything(w.root), state(w)
    real = w.fs.rename
    calls: list[Path] = []

    def rename(src, dst):
        calls.append(Path(src))
        if len(calls) == 2:  # the second file is open in another program
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(src, dst)

    monkeypatch.setattr(w.fs, "rename", rename)
    with pytest.raises(FileHeld, match="is open in another program, so nothing changed. Close it and try again."):
        file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    assert everything(w.root) == files_before and state(w) == rows_before  # the first file back, docs.db as it was
    assert len(calls) == 3  # the first, the held second, and the first moved back


def test_a_failed_commit_moves_the_files_back(w, monkeypatch):
    doc, _ = replaced(w)
    files_before, rows_before = everything(w.root), state(w)
    real = file_edits.transaction

    @contextmanager
    def commit_fails(c):
        if c.in_transaction:
            yield c
            return
        with real(c):
            yield c
            raise sqlite3.OperationalError("database is locked")  # where the COMMIT would fail

    monkeypatch.setattr(file_edits, "transaction", commit_fails)
    with pytest.raises(sqlite3.OperationalError):
        file_edits.move(w.conn, w.root, w.fs, target(w, w.pump, doc), RIGGING, LATER)
    assert everything(w.root) == files_before and state(w) == rows_before


# ---- Undo (decision 1080) ----
def test_undo_a_remove(w):
    c = save(w, w.valve, saved_row(w, "Valve datasheet.txt"), linked_row(w, "Valve spec.txt"), types={"new_task", "update"},
             new_task=NewTaskFields(title="Order the valve"))
    doc = doc_of(w, c)
    m = Model(w.conn)
    holder = m.saved_of(doc)[0].task
    for t in m.capture_tasks(m.captures[c]):
        pins.set_pinned(w.conn, t, doc_of(w, c, 1), True)
        pins.set_pinned(w.conn, t, doc, True)
        pins.set_pinned(w.conn, t, "D000001", True)
    files_before, rows_before = everything(w.root), state(w)
    links_before = [tuple(r) for r in w.conn.execute("SELECT * FROM capture_documents WHERE capture = ? ORDER BY pos", (c,))]
    pages_before = {t: notes_page.get(w.conn, t) for t in m.capture_tasks(m.captures[c])}
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, holder, doc), LATER)
    back = file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert back.message == f"Put back: Valve datasheet.txt is on {Model(w.conn).task(holder).title} again."
    assert everything(w.root) == files_before
    assert [tuple(r) for r in w.conn.execute("SELECT * FROM capture_documents WHERE capture = ? ORDER BY pos", (c,))] == links_before
    after = state(w)
    for table in ("saved_copies", "capture_documents", "task_pins"):  # the pages by their words, below
        assert sorted(after[table]) == sorted(rows_before[table]), table
    assert {t: notes_page.get(w.conn, t) for t in pages_before} == pages_before
    for t in pages_before:
        assert pins.pins_of(w.conn, t)[1] == doc  # in its place
        assert history(w, t) == [("Valve datasheet.txt", "Removed", "Browse tool"), ("Removed", "Valve datasheet.txt", "Browse tool")]


def test_undo_a_move(w):
    doc, _ = replaced(w)
    files_before, rows_before = everything(w.root), state(w)
    pages = {t: notes_page.get(w.conn, t) for t in (w.pump, RIGGING)}
    out = file_edits.move(w.conn, w.root, w.fs, target(w, w.pump, doc), RIGGING, LATER)
    back = file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert back.message == "Moved back: Rigging plan rev B.txt is on P-204A pump replacement again."
    assert everything(w.root) == files_before
    after = state(w)
    for table in ("saved_copies", "capture_documents", "task_pins"):  # the pages by their words, below
        assert sorted(after[table]) == sorted(rows_before[table]), table
    assert {t: notes_page.get(w.conn, t) for t in pages} == pages
    assert history(w, w.pump) == [("Rigging plan rev B.txt", "Moved to Rigging plan", "Browse tool"),
                                  ("Moved to Rigging plan", "Rigging plan rev B.txt", "Browse tool")]
    assert history(w, RIGGING)[-1] == ("Rigging plan rev B.txt", "Moved back to P-204A pump replacement", "Browse tool")


def test_undo_keeps_a_page_changed_since(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"), content="Notes on the pump.")
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc_of(w, c)), LATER)
    edits.save_page(w.conn, w.root, w.fs, w.pump, notes_page.get(w.conn, w.pump) + "\nA line typed since.", LATER)
    page = notes_page.get(w.conn, w.pump)
    back = file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert back.message.endswith("P-204A pump replacement's notes page has changed since, so its File line wasn't put back.")
    assert notes_page.get(w.conn, w.pump) == page and kinds(w, w.pump) == [("Saved file", "2026-11-02 Pump curve.txt")]


def test_undo_names_a_file_whose_name_was_taken(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc_of(w, c)), LATER)
    w.fs.write_text(files_folder(w, w.pump) / "2026-11-02 Pump curve.txt", "a new file of that name")
    back = file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert "Pump curve.txt came back as 2026-11-02 Pump curve (2).txt" in back.message
    assert kinds(w, w.pump) == [("Saved file", "2026-11-02 Pump curve (2).txt")]
    assert (files_folder(w, w.pump) / "2026-11-02 Pump curve.txt").read_text(encoding="utf-8") == "a new file of that name"


def test_undo_refuses_when_the_file_has_gone(w):
    c = save(w, w.pump, saved_row(w, "Pump curve.txt"))
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc_of(w, c)), LATER)
    w.fs.rename(files_folder(w, w.pump) / "_removed" / "2026-11-02 Pump curve.txt", w.root / "elsewhere.txt")
    before = state(w)
    with pytest.raises(edits.EditError, match="Pump curve.txt isn't in Files\\\\_removed any more, so Undo can't put it back."):
        file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert state(w) == before


def test_undo_of_a_held_file_raises_file_held(w, monkeypatch):
    doc, _ = replaced(w)
    out = file_edits.remove(w.conn, w.root, w.fs, target(w, w.pump, doc), LATER)
    files_before, rows_before = everything(w.root), state(w)
    real = w.fs.rename

    def held(src, dst):
        if Path(src).parent.name == "_removed" and "rev B" in Path(src).name:
            raise PermissionError(13, "in use")
        return real(src, dst)

    monkeypatch.setattr(w.fs, "rename", held)
    with pytest.raises(FileHeld, match="Rigging plan rev B.txt is open in another program. Close it, then Undo."):
        file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)
    assert everything(w.root) == files_before and state(w) == rows_before
    monkeypatch.undo()
    file_edits.undo(w.conn, w.root, w.fs, out.undo, UNDONE)  # once it's closed, Undo works
    assert [k for k, _ in kinds(w, w.pump)] == ["Saved file", "Old version"]


# ---- the words ----
def test_words(w):
    pdf = w.share / "Pump curve.pdf"
    pdf.write_text("not really a pdf", encoding="utf-8")
    c = save(w, w.pump, FileRow(pdf.name, str(pdf), "", save_a_copy=True))
    doc = doc_of(w, c)
    m = Model(w.conn)
    assert file_edits.words(m, file_edits.plan_remove(m, target(w, w.pump, doc)), w.pump) == (
        "Remove from P-204A pump replacement?",
        "Pump curve.pdf comes off P-204A pump replacement. Its file is kept in the task's Files\\_removed folder, never deleted.",
        "Remove")
    # Three tasks: a capture on Valve and its new subtask, then filed to Rigging plan too, links the spec.
    c2 = save(w, w.valve, linked_row(w, "Valve spec.txt"), types={"new_task", "update"}, new_task=NewTaskFields(title="Order the valve"))
    w.conn.execute("UPDATE captures SET filed_to = ? WHERE id = ?", (RIGGING, c2))
    w.conn.commit()
    m = Model(w.conn)
    (t,) = file_edits.targets(m, doc_of(w, c2), [w.valve])
    plan = file_edits.plan_remove(m, t)
    assert len(plan.leaves) == 3
    title, text, _ = file_edits.words(m, plan, w.valve)
    assert title == "Remove from Valve V-110?"
    assert text == ("Valve spec.txt comes off Valve V-110. The file stays where it is. "
                    "It comes off Order the valve and Rigging plan too: the same capture brought it there.")
