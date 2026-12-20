"""One read per save (release 5.303, the design workspace's ``docs/mods/speed-plan.md``, decision 1485), without Qt: a
save, a filing and a quick task each read docs.db whole (a ``Model``) once before and once after, where they read it 5 to
11 times; every Model they share or bring up to date is the same as a whole read at that moment; and what they write,
files and docs.db alike, is the same as when each step reads its own.

Over the sample data. Every name, address and line here is made up."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from docrepo import capacity, db, edits, model as model_module, progress, prompts, save, search, waits
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.pages import write_pages
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample, write_sample_files
from docrepo.save import Attachment, CaptureDraft, EmailItem, FileRow, NewTaskFields, add_quick_task, email_rows, save_capture
from msg_builder import FakeEmail, build

AT = datetime(2026, 10, 8, 9, 30)
SETTINGS = Settings(me="P001")
INSTALLATION, RIGGING = "T000008", "T000012"
MIKE = "P004"


def make_root(folder: Path) -> tuple:
    """A data root holding the sample data with its files, its calendar, its search index and its pages."""
    folder.mkdir()
    fs = SafeFS([folder])
    conn = db.connect(fs, folder)
    load_sample(conn)
    write_sample_files(conn, folder, fs)
    capacity.rebuild_all(conn, AT.date(), SETTINGS)
    prompts.write_defaults(fs, folder)
    search.rebuild(conn, folder)
    write_pages(Model(conn), folder, fs, AT.date(), AT)
    return conn, folder, fs


@pytest.fixture
def root(tmp_path: Path):
    env = make_root(tmp_path / "DocRepoData")
    yield env
    env[0].close()


@pytest.fixture
def reads(monkeypatch) -> list[int]:
    """How many whole reads of docs.db (``Model(conn)``) have been made, whoever made them."""
    count = [0]
    real = model_module.Model.__init__

    def counted(self, conn):
        count[0] += 1
        real(self, conn)

    monkeypatch.setattr(model_module.Model, "__init__", counted)
    return count


def counted(reads: list[int], work: Callable[[], object]) -> tuple[int, object]:
    before = reads[0]
    out = work()
    return reads[0] - before, out


def email(subject: str = "Made-up seal delivery", attach: bool = False, sender: str = "Vendor Example <sales@example.com>") -> EmailItem:
    return EmailItem(subject=subject, sender=sender, sent="2026-10-08 09:02", to="Me", body="The made-up seals ship on 14 Oct.",
                     attachments=[Attachment("Delivery note.txt", data=b"Made-up delivery note: four seals.")] if attach else [],
                     save_msg=lambda path: Path(path).write_bytes(b"MSG"))


def note(env, task: str | None = INSTALLATION, **kw) -> CaptureDraft:
    return CaptureDraft(task=task, types={"note"}, **kw)


# ================= how many whole reads =================
@pytest.mark.parametrize(("what", "draft", "most"), [
    ("a page note", lambda env: note(env, content="A made-up note on the pump seal."), 2),
    ("an update", lambda env: CaptureDraft(content="Vendor drawings came in late.", task=INSTALLATION, types={"update"}), 2),
    ("a new task", lambda env: CaptureDraft(content="Order the seals.", task=INSTALLATION, types={"new_task"},
                                            new_task=NewTaskFields(title="Order the made-up seals")), 2),
    ("an email filed", lambda env: note(env, files=email_rows(email())), 2),
    ("an email unfiled", lambda env: note(env, task=None, files=email_rows(email())), 2),
    # A file's text read at the save changes its document's record, so the Model is read once more after it.
    ("an email with an attachment", lambda env: note(env, files=email_rows(email(attach=True))), 3),
])
def test_a_save_reads_docs_db_once_before_and_once_after(root, reads, what, draft, most):
    conn, folder, fs = root
    n, result = counted(reads, lambda: save_capture(conn, folder, fs, SETTINGS, draft(root), AT))
    assert n == most, f"{what}: {n} whole reads"
    assert result.model is not None
    _same(result.model, Model(conn))  # handed back, as docs.db is


def test_a_save_handed_the_model_as_docs_db_is_reads_it_once(root, reads):
    conn, folder, fs = root
    m = Model(conn)
    n, _ = counted(reads, lambda: save_capture(conn, folder, fs, SETTINGS, note(root, content="Another made-up note."), AT, model=m))
    assert n == 1


def test_a_save_handed_a_stale_model_reads_its_own(root, reads):
    conn, folder, fs = root
    stale = Model(conn)
    save_capture(conn, folder, fs, SETTINGS, note(root, content="First made-up note."), AT)
    n, result = counted(reads, lambda: save_capture(conn, folder, fs, SETTINGS, note(root, content="Second made-up note."), AT, model=stale))
    assert n == 2 and result.noted_on == INSTALLATION


def test_a_quick_task_reads_docs_db_twice(root, reads):
    conn, folder, fs = root
    n, result = counted(reads, lambda: add_quick_task(conn, folder, fs, SETTINGS, "Call the made-up vendor about seals by Fri", AT))
    assert n == 2 and result.created_task


def test_filing_reads_docs_db_once_after_and_not_before_when_handed_the_model(root, reads):
    conn, folder, fs = root
    unfiled = save_capture(conn, folder, fs, SETTINGS, note(root, task=None, files=email_rows(email(attach=True))), AT).capture_id
    n, out = counted(reads, lambda: edits.file_capture(conn, folder, fs, unfiled, INSTALLATION, AT, Model(conn)))
    assert n == 2  # the one handed in, and the one after the filing's records
    _same(out.model, Model(conn))
    unfiled = save_capture(conn, folder, fs, SETTINGS, note(root, task=None, files=email_rows(email("Another made-up email"))), AT).capture_id
    n, _ = counted(reads, lambda: edits.file_capture(conn, folder, fs, unfiled, RIGGING, AT))
    assert n == 2


def test_an_email_with_no_wait_open_reads_nothing_for_waits(root, reads):
    conn, folder, fs = root
    cid = save_capture(conn, folder, fs, SETTINGS, note(root, files=email_rows(email())), AT).capture_id
    n, ended = counted(reads, lambda: waits.ended_by_captures(conn, [cid], "2026-10-08 09:30:00", cid))
    assert (n, ended) == (0, [])


def test_a_reply_still_ends_the_wait_it_answers(root):
    conn, folder, fs = root
    progress.log_progress(conn, folder, fs, SETTINGS, task_id=RIGGING, line="Asked Mike for the crane vendor's quote", on=[MIKE],
                          follow_up=progress.follow_up_day("3d", AT.date(), range(5)), at=AT, choice="3d")
    assert waits.current(Model(conn), RIGGING) is not None
    from docrepo import msg

    reply = msg.read(build(FakeEmail(subject="RE: Crane quote", sender="Mike Ortiz <mike.ortiz@example.com>", message_id="<1@example.com>",
                                     sent=(AT + timedelta(hours=1)).replace(tzinfo=timezone.utc))))
    result = save_capture(conn, folder, fs, SETTINGS, note(root, task=RIGGING, files=email_rows(reply)), AT + timedelta(hours=1))
    m = Model(conn)
    assert waits.current(m, RIGGING) is None and m.waits[-1].ended_by == "reply"
    _same(result.model, m)  # read again after the wait ended


# ================= every Model shared is a whole read =================
def _same(m: Model, whole: Model) -> None:
    """Assert ``m`` holds what ``whole``, a whole read, does: every table's rows, in order, and the tagged labels."""
    for key, value in vars(whole).items():
        if key.startswith("_") or key in ("read_at", "tagged"):
            continue
        assert getattr(m, key) == value, key
    assert (m.tagged.labels, m.tagged.choices) == (whole.tagged.labels, whole.tagged.choices)


@pytest.fixture
def checked(monkeypatch):
    """Every Model a save brings up to date, or hands back, compared with a whole read made at that moment."""
    seen = [0]
    real = edits.brought_up

    def check(model, conn, pages=False):
        out = real(model, conn, pages)
        _same(out, Model(conn))
        seen[0] += 1
        return out

    monkeypatch.setattr(edits, "brought_up", check)
    return seen


@pytest.mark.parametrize("draft", [
    lambda env, src: note(env, content="A made-up note with a #T000012 line.\n- Follow up with @Mike"),
    lambda env, src: CaptureDraft(content="Drawings late.", task=INSTALLATION, types={"update"}),
    lambda env, src: CaptureDraft(content="Order the seals.", task=INSTALLATION, types={"new_task"}, new_task=NewTaskFields(title="Order seals")),
    lambda env, src: note(env, files=email_rows(email(attach=True))),
    lambda env, src: note(env, task=None, files=email_rows(email(attach=True))),
    lambda env, src: note(env, content="The datasheet.", files=[FileRow("Seal datasheet.txt", str(src), "Seal datasheet", save_a_copy=True, extract=True)]),
])
def test_every_model_a_save_shares_is_a_whole_read(root, checked, tmp_path, draft):
    conn, folder, fs = root
    src = tmp_path / "Seal datasheet.txt"
    src.write_text("Made-up seal datasheet: face width 12 mm.\n", encoding="utf-8")
    result = save_capture(conn, folder, fs, SETTINGS, draft(root, src), AT)
    assert result.model is not None
    _same(result.model, Model(conn))


def test_every_model_a_filing_shares_is_a_whole_read(root, checked):
    conn, folder, fs = root
    unfiled = save_capture(conn, folder, fs, SETTINGS, note(root, task=None, files=email_rows(email(attach=True))), AT).capture_id
    before = checked[0]
    out = edits.file_capture(conn, folder, fs, unfiled, INSTALLATION, AT, Model(conn))
    assert checked[0] - before == 2
    _same(out.model, Model(conn))


# ================= what's written is the same =================
def _reading_its_own(monkeypatch) -> None:
    """Each step reads docs.db itself, as before release 5.303."""
    monkeypatch.setattr(edits, "still", lambda conn, mark: False)
    monkeypatch.setattr(edits, "brought_up", lambda model, conn, pages=False: Model(conn))
    monkeypatch.setattr(edits, "model_now", lambda conn, model: Model(conn))
    monkeypatch.setattr(waits, "_may_end", lambda conn, ids: True)


def _digest(env) -> tuple[dict[str, str], dict[str, list]]:
    conn, folder, _ = env
    files = {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(folder.rglob("*")) if p.is_file() and not p.name.startswith("docs.db") and "Logs" not in p.parts}
    tables = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        try:
            tables[t] = [tuple(r) for r in conn.execute(f'SELECT rowid, * FROM "{t}" ORDER BY rowid')]  # noqa: S608 - DocRepo's own table names
        except Exception:  # noqa: BLE001 - a table without a rowid
            tables[t] = sorted(tuple(r) for r in conn.execute(f'SELECT * FROM "{t}"'))  # noqa: S608
    return files, tables


def _run(env, src: Path) -> list[str]:
    conn, folder, fs = env
    said = []
    for draft in (note(env, content="A made-up note on the pump seal."),
                  CaptureDraft(content="Vendor drawings came in late.", task=INSTALLATION, types={"update"}),
                  CaptureDraft(content="Order the seals.", task=INSTALLATION, types={"new_task"}, new_task=NewTaskFields(title="Order the made-up seals")),
                  note(env, files=email_rows(email("Made-up delivery 1", attach=True))),
                  note(env, content="The datasheet.", files=[FileRow("Seal datasheet.txt", str(src), "Seal datasheet", save_a_copy=True, extract=True)])):
        said.append(save_capture(conn, folder, fs, SETTINGS, draft, AT).message)
    unfiled = save_capture(conn, folder, fs, SETTINGS, note(env, task=None, files=email_rows(email("Made-up delivery 2", attach=True))), AT)
    said.append(unfiled.message)
    said.append(edits.file_capture(conn, folder, fs, unfiled.capture_id, RIGGING, AT, Model(conn)).message)
    said.append(add_quick_task(conn, folder, fs, SETTINGS, "Call the made-up vendor about seals by Fri", AT).message)
    return said


def test_what_a_save_writes_is_the_same_as_when_each_step_reads_its_own(tmp_path, monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return AT

    monkeypatch.setattr(save, "datetime", Fixed)  # a document's checked time
    real_info = save.file_info
    from dataclasses import replace

    monkeypatch.setattr(save, "file_info", lambda path: replace(real_info(path), modified="2026-10-08 09:30:00"))  # a new file's time
    src = tmp_path / "Seal datasheet.txt"
    src.write_text("Made-up seal datasheet: face width 12 mm.\n", encoding="utf-8")
    new = make_root(tmp_path / "new")
    old = make_root(tmp_path / "old")
    try:
        said_new = _run(new, src)
        with monkeypatch.context() as m:
            _reading_its_own(m)
            said_old = _run(old, src)
        assert said_new == said_old
        files_new, tables_new = _digest(new)
        files_old, tables_old = _digest(old)
        assert files_new == files_old
        assert tables_new.keys() == tables_old.keys()
        for t in tables_new:
            assert tables_new[t] == tables_old[t], t
    finally:
        new[0].close()
        old[0].close()
