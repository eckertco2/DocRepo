"""``load-demo`` and the made-up sets it loads (release 5.317, the design workspace's docs/mods/demo-sandbox-plan.md). Every
folder in ``docrepo/sample/demo`` is tested, so a new set needs no new test; what a set says about itself is read from it.

Each set is loaded once for the module, through the command, on a Wednesday."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from docrepo import (check, conversations, db, meeting_clean, meeting_prepare, meeting_record, meeting_steps, sample_demo, search,
                     tagged)
from docrepo.cli import main
from docrepo.config import SETTINGS_FILE, Settings, make_safe_fs, save_location
from docrepo.model import Model
from docrepo.sample import SampleError

SETS = sample_demo.set_names()
AS_OF = datetime(2027, 2, 10, 9, 0)  # a Wednesday
WHEN = f"{AS_OF:%Y-%m-%d %H:%M}"


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@dataclass
class Root:
    """A loaded set's data root, open."""

    demo: sample_demo.DemoSet
    path: Path
    conn: sqlite3.Connection
    settings: Settings
    model: Model


@pytest.fixture(scope="module", params=SETS)
def loaded(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory):
    folder = tmp_path_factory.mktemp("demo")
    root = folder / "root"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LOCALAPPDATA", str(folder / "localappdata"))
        for name in ("DOCREPO_DATA_ROOT", "OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
            mp.delenv(name, raising=False)
        code = main(["--data-root", str(root), "load-demo", "--set", request.param, "--as-of", WHEN, "--copilot-folder", str(folder / "copilot")])
    assert code == 0
    assert not (folder / "copilot").exists()
    settings = Settings.load(root)
    conn = db.connect(make_safe_fs(root, settings), root)
    yield Root(sample_demo.read_set(request.param), root, conn, settings, Model(conn))
    conn.close()


@pytest.fixture
def live(loaded: Root, tmp_path: Path):
    """The loaded root copied, so a test may change it, with Copilot's folder the live meeting's answers."""
    root = tmp_path / "live"
    loaded.conn.commit()
    shutil.copytree(loaded.path, root)
    meeting = next(m for m in loaded.demo.meetings() if not m.get("process"))
    settings = replace(Settings.load(root), copilot_folder=str(loaded.demo.answers(meeting)))
    conn = db.connect(make_safe_fs(root, settings), root)
    yield meeting, Root(loaded.demo, root, conn, settings, Model(conn))
    conn.close()


def _id_of(r: Root, key: str) -> str:
    title = next(t["title"] for t in r.demo.data["tasks"] if t["key"] == key)
    return next(t.id for t in r.model.tasks.values() if t.title == title)


# ---- the load ----
def test_the_load_leaves_nothing_for_check_to_find(loaded: Root) -> None:
    result = check.run_check(loaded.conn, loaded.path, AS_OF)
    assert result.database == "ok"
    assert {k: [f.what for f in v] for k, v in result.sections.items() if v} == {}
    assert {t["title"] for t in loaded.demo.data["tasks"]} <= {t.title for t in loaded.model.tasks.values()}
    assert len(loaded.model.people) == len(loaded.demo.data["people"])


def test_saved_files_are_in_files_and_linked_ones_are_where_they_ship(loaded: Root) -> None:
    named = {Path(f["file"]).name: (f, e["task"]) for e in loaded.demo.events for f in e.get("files", [])}
    assert {f["how"] for f, _ in named.values()} == {"save", "link"}
    docs = {d.name: d for d in loaded.model.documents.values()}
    for name, (f, task) in named.items():
        original = loaded.demo.folder / "files" / f["file"]
        copies = [c for c in loaded.model.copies if c.name.endswith(name)]
        if f["how"] == "save":
            assert [c.task for c in copies] == [_id_of(loaded, task)]
            kept = list((loaded.path / "Tasks" / copies[0].task / "Files").rglob(copies[0].name))
            assert [p.read_bytes() for p in kept] == [original.read_bytes()]
        else:
            assert not copies
            assert Path(docs[name].original) == original and original.exists()


def test_the_command_says_what_to_do_next(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "new"
    assert main(["--data-root", str(root), "load-demo", "--as-of", WHEN]) == 0
    said = capsys.readouterr().out
    demo = sample_demo.read_set("plant")
    live = next(m for m in demo.meetings() if not m.get("process"))
    assert "Problem" not in said
    for words in (str(root), str(demo.downloads), str(demo.answers(live)), live["id"], f'-m docrepo --data-root "{root}" browse'):
        assert words in said
    assert Settings.load(root).copilot_folder is None


def test_it_says_when_copilots_folder_has_the_live_meetings_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    live = next(m for m in sample_demo.read_set("plant").meetings() if not m.get("process"))
    copilot = tmp_path / "copilot"
    copilot.mkdir()
    (copilot / f"{live['id']}-record.md").write_text("another meeting's", encoding="utf-8")
    assert main(["--data-root", str(tmp_path / "new"), "load-demo", "--as-of", WHEN, "--copilot-folder", str(copilot)]) == 0
    assert f"Careful: Copilot's folder already has files for {live['id']}" in capsys.readouterr().out
    assert _files(copilot) == {f"{live['id']}-record.md": b"another meeting's"}


# ---- where it won't ----
def test_it_needs_a_data_root_on_the_command_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    recorded, env = tmp_path / "recorded", tmp_path / "env"
    for root in (recorded, env):
        assert main(["--data-root", str(root), "init"]) == 0
    save_location(recorded)
    before = _files(recorded), _files(env)
    assert main(["load-demo"]) == 1
    monkeypatch.setenv("DOCREPO_DATA_ROOT", str(env))
    assert main(["load-demo"]) == 1
    assert "--data-root" in capsys.readouterr().err
    monkeypatch.delenv("DOCREPO_DATA_ROOT")
    assert main(["--data-root", str(recorded), "load-demo"]) == 1  # the recorded one, even named and empty
    assert "your own data root" in capsys.readouterr().err
    assert (_files(recorded), _files(env)) == before


def test_it_fills_only_an_empty_data_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "used"
    assert main(["--data-root", str(root), "init"]) == 0
    assert main(["--data-root", str(root), "load-sample"]) == 0
    before = _files(root)
    assert main(["--data-root", str(root), "load-demo"]) == 1
    assert "already holds data" in capsys.readouterr().err
    assert _files(root) == before
    other = tmp_path / "other"
    other.mkdir()
    (other / "mine.txt").write_text("mine", encoding="utf-8")
    assert main(["--data-root", str(other), "load-demo"]) == 1
    assert _files(other) == {"mine.txt": b"mine"}


def test_a_set_that_isnt_there(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--data-root", str(tmp_path / "x"), "load-demo", "--set", "nope"]) == 1
    assert "nope" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()


# ---- the dates ----
def _workday(day: str | None) -> bool:
    return day is None or date.fromisoformat(day[:10]).weekday() < 5


@pytest.mark.parametrize("name", SETS)
@pytest.mark.parametrize("when", [datetime(2027, 3, 13, 11, 0), datetime(2027, 5, 31, 15, 0)], ids=["a Saturday", "a Monday, the month's last day"])
def test_the_dates_keep_their_distance_from_the_day(name: str, when: datetime, tmp_path: Path) -> None:
    demo = sample_demo.read_set(name)
    settings = Settings()
    sample_demo.quiet_settings(settings, demo)
    fs = make_safe_fs(tmp_path, settings)
    conn = db.connect(fs, tmp_path)
    try:
        made = sample_demo.load(conn, tmp_path, fs, settings, demo, when)
        m, days = Model(conn), sample_demo.Days(when.date())
        assert made.problems == []
        for t in demo.data["tasks"]:
            if isinstance(t.get("due"), int):
                assert m.tasks[made.tasks[t["key"]]].due == days.day(t["due"]).isoformat(), t["key"]
                assert abs((days.day(t["due"]) - when.date()).days - t["due"]) <= 2
        assert [t.id for t in m.tasks.values() if not (_workday(t.due) and _workday(t.start) and _workday(t.closed))] == []
        assert [c.id for c in m.captures.values() if not _workday(c.saved) or c.saved[:10] > f"{when:%Y-%m-%d}"] == []
        saved = [c.saved for c in m.captures.values()]
        assert saved == sorted(saved)
    finally:
        conn.close()


def test_days() -> None:
    days = sample_demo.Days(date(2027, 2, 10))  # a Wednesday
    assert [days.day(n) for n in (-4, -3, 0, 3, 4, 5)] == [
        date(2027, 2, 5), date(2027, 2, 5), date(2027, 2, 10), date(2027, 2, 15), date(2027, 2, 15), date(2027, 2, 15)]
    assert days.iso("month-end") == "2027-02-26"
    assert sample_demo.Days(date(2027, 2, 27)).iso("month-end") == "2027-03-31"
    assert days.text("by {+2}, not {-3}") == "by Friday 12 February, not Friday 5 February"


# ---- what's in it ----
def test_one_tag_finds_a_note_an_email_a_file_and_a_link(loaded: Root) -> None:
    if loaded.demo.folder.name != "plant":
        pytest.skip("the plant's own tag")
    found = search.search(loaded.conn, loaded.model, "E-214", AS_OF.date())
    captures = [loaded.model.captures[r.id] for r in found if r.kind == "capture"]
    assert any(c.emails for c in captures) and any(not c.emails for c in captures)
    docs = {loaded.model.documents[r.id].name: r for r in found if r.kind == "doc" and r.id in loaded.model.documents}
    assert any(n.endswith(".docx") for n in docs)
    assert any((loaded.model.documents[r.id].original or "").startswith("https://") for r in found if r.id in loaded.model.documents)
    texts = [search.extracted_text(loaded.path, d.id) for d in loaded.model.documents.values() if d.name.endswith((".txt", ".docx"))]
    assert any("E-214" in t for t in texts)


def test_the_conversations_are_whole(loaded: Root) -> None:
    emails = [e["email"] for e in loaded.demo.events if e.get("email")]
    kept = [x for c in loaded.model.captures.values() for x in c.emails]
    assert len(kept) == len(emails)
    guids = set()
    for x in kept:
        assert conversations.well_formed(x.conversation_index)
        times = conversations.level_times(x.conversation_index)
        assert abs((times[-1] - datetime.fromisoformat(x.sent).astimezone()).total_seconds()) < 60
        guids.add(x.conversation)
    assert len(guids) == len({x["thread"] for x in emails})


def test_a_meeting_has_the_id_its_answers_are_named_with(loaded: Root) -> None:
    meetings = loaded.demo.meetings()
    assert {bool(m.get("process")) for m in meetings} == {True, False}
    for m in meetings:
        assert loaded.model.tasks[m["id"]].title.endswith(m["name"])
        names = sorted(p.name for p in loaded.demo.answers(m).iterdir())
        assert names == [f"{m['id']}-{x}" for x in ("normalize.json", "proposals.json", "record.md")]


def test_the_processed_meeting_was_settled(loaded: Root) -> None:
    m = loaded.model
    meeting = next(x for x in loaded.demo.meetings() if x.get("process"))
    record = next(d for d in m.documents.values() if d.name.endswith("record.md"))
    assert any(record.id in c.document_ids for c in m.captures.values() if c.task == meeting["id"]) or any(
        c.document == record.id and c.task == meeting["id"] for c in m.copies)
    made = [c.created_task for c in m.captures.values() if c.task == meeting["id"] and c.created_task]
    how = loaded.demo.settle(meeting)
    assert len(made) == len(how["merges"]) + sum(1 for x in how["choices"].values() if "key" in x)
    for t in made:
        page = (loaded.path / "Tasks" / t / "Task.md").read_text(encoding="utf-8")
        assert "From the meeting" in page and "Said in:" in page
    waiting = [r[0] for r in loaded.conn.execute("SELECT task FROM waits WHERE ended IS NULL")]
    assert len([t for t in waiting if t in made]) == 1


def test_the_live_meeting_goes_through_on_its_answers(live) -> None:
    meeting, r = live
    at, mid, fs = AS_OF + timedelta(minutes=30), meeting["id"], make_safe_fs(r.path, r.settings)
    before = set(r.model.tasks)
    meeting_prepare.prepare(r.path, r.settings, fs, mid, when=at)
    run = meeting_steps.read_run(r.conn, r.path, r.settings, r.model, mid)
    assert (run.report.problems, run.report.warnings) == ([], [])
    picks = meeting_clean.starting(run.report)
    assert len(picks.speakers) == len({x.label for x in run.report.normalize.speakers})
    sample_demo.confirm_as_proposed(r.conn, r.path, fs, r.settings, mid, at)
    text = meeting_record.read_record(r.settings.copilot_folder, mid)
    report = meeting_record.check_record(text, meeting_record.context(r.conn, r.path, r.settings, mid))
    assert (report.problems, report.warnings) == ([], [])
    assert meeting_record.keep(r.conn, r.path, fs, r.settings, mid, text, report, at).problems == []
    found = meeting_steps.read_proposals(r.conn, r.path, r.settings, Model(r.conn), mid)
    assert (found.report.problems, found.report.warnings) == ([], [])
    ids = {t["key"]: _id_of(r, t["key"]) for t in r.demo.data["tasks"]}
    how = r.demo.settle(meeting)
    made, problems = sample_demo.settle(r.conn, r.path, fs, r.settings, mid, how, ids, sample_demo.Days(at.date()), at)
    assert problems == []
    m = Model(r.conn)
    assert set(made.values()) == set(m.tasks) - before
    for x in how["merges"]:
        assert m.tasks[made[x["key"]]].title == x["text"]
    parents = {x["key"]: x["task"] for x in [*how["merges"], *how["choices"].values()] if "key" in x}
    assert {k: m.parents_of(t) for k, t in made.items()} == {k: [ids[p]] for k, p in parents.items()}


# ---- the set itself ----
def test_the_settings_keep_outlook_out(loaded: Root) -> None:
    s = loaded.settings
    assert loaded.model.people[s.me].name == "Me"
    assert {name: getattr(s, name) for name in sample_demo.OUTLOOK_SWITCHES} == dict.fromkeys(sample_demo.OUTLOOK_SWITCHES, False)
    labels = {x.label for x in tagged.read_labels(loaded.conn)}
    assert {t["label"] for t in loaded.demo.data["tags"]} <= labels
    suggested = [r[0] for r in loaded.conn.execute("SELECT label FROM tagged_labels WHERE status = 'suggested'")]
    assert suggested == []  # nothing on the tag list the set didn't put there


@pytest.mark.parametrize("name", SETS)
def test_only_made_up_addresses(name: str) -> None:
    folder = sample_demo.SETS_DIR / name
    texts = {}
    for p in folder.rglob("*"):
        if p.suffix in (".docx", ".xlsx"):
            with zipfile.ZipFile(p) as z:
                # The files' own parts that hold words; the schemas' addresses are in every Office file.
                texts[p.name] = " ".join("".join(ET.fromstring(z.read(n)).itertext()) for n in z.namelist()  # noqa: S314 - our own files
                                         if n.endswith(("document.xml", "sharedStrings.xml")) or "/sheet" in n and n.endswith(".xml"))
        elif p.is_file():
            texts[p.name] = p.read_text(encoding="utf-8")
    for where, text in texts.items():
        for host in re.findall(r"[\w.+-]+@([\w.-]+\w)|https?://([\w.-]+)", text):
            assert "".join(host).split(".")[-2:] == ["example", "com"], (where, host)


@pytest.mark.parametrize("name", SETS)
def test_the_office_files_name_nobody(name: str) -> None:
    office = [p for p in (sample_demo.SETS_DIR / name).rglob("*") if p.suffix in (".docx", ".xlsx")]
    assert office
    for p in office:
        with zipfile.ZipFile(p) as z:
            core = {e.tag.rpartition("}")[2]: e.text for e in ET.fromstring(z.read("docProps/core.xml"))}  # noqa: S314 - our own files
            app = {e.tag.rpartition("}")[2]: e.text for e in ET.fromstring(z.read("docProps/app.xml"))}  # noqa: S314 - our own files
            assert not [n for n in z.namelist() if "comments" in n or "custom.xml" in n], p.name
        assert (core["creator"], core["lastModifiedBy"]) == ("DocRepo sample", "DocRepo sample"), p.name
        assert not [k for k in ("title", "subject", "keywords", "description", "category") if core.get(k)], p.name
        assert not app.get("Company") and not app.get("Manager"), p.name


def test_the_module_holds_none_of_the_story_and_no_qt() -> None:
    source = Path(sample_demo.__file__).read_text(encoding="utf-8")
    assert "PySide6" not in source and "docrepo.ui" not in source
    for name in SETS:
        demo = sample_demo.read_set(name)
        for word in [p["name"] for p in demo.data["people"] if p["name"] != "Me"] + [t["title"] for t in demo.data["tasks"]]:
            assert word not in source


def test_a_wrong_meeting_id_is_said(tmp_path: Path) -> None:
    demo = sample_demo.read_set("plant")
    text = json.dumps(demo.events).replace('"T000101"', '"T000005"')
    demo.events = json.loads(text)
    settings = Settings()
    sample_demo.quiet_settings(settings, demo)
    fs = make_safe_fs(tmp_path, settings)
    conn = db.connect(fs, tmp_path)
    try:
        with pytest.raises(SampleError, match="not T000005"):
            sample_demo.load(conn, tmp_path, fs, settings, demo, AS_OF)
    finally:
        conn.close()
    assert not (tmp_path / SETTINGS_FILE).exists()
