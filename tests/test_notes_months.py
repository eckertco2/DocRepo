"""A long task page's notes by month (release 5.254; the design workspace's ``docs/mods/agent-map-plan.md``, decision 1183,
which amends the knowledge base's decision 48), without Qt: what's long, the runs, the month files, Task.md's Notes and
Captures for a long page, the links from the ``Notes`` folder, and retiring. Over a long page made in the test: three
months of day headings, a topic heading over two of them, a caption, a picture in the task's Files folder and 45
captures. Every name and line here is made up."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

from docrepo import agent_pack, edits, notes_months, notes_page, tasks
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.notes_months import NOTES_LIMIT, is_long, runs
from docrepo.pages import write_pages
from docrepo.save import CaptureDraft, save_capture

SETTINGS = Settings(me="P001")
TODAY = datetime(2026, 11, 26, 9, 0)
MADE = datetime(2026, 8, 3, 8, 0)
LINE = "The pump ran at rated flow with the new seal and no leak at the gland."
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000154a24f5d"
                    "0000000049454e44ae426082")
LINK = re.compile(r"\]\(([^)\s]+)\)")


@dataclass
class Trial:
    task: str
    captures: list[str]
    picture: str
    picture_name: str


def body(t: Trial, december: bool = False) -> str:
    """The trial's notes page: lines before any day; a day; then under "Background" a day in August with a caption and one
    in September with a picture; "Seals" and then "Bearings" under it, with two days in October."""
    return "\n".join([
        "Kick-off: the trial runs four weeks.",
        "## Mon 3 Aug 2026", "Trial plan agreed.",
        "# Background",
        "## Thu 6 Aug 2026", *[f"Reading {i}: {LINE}" for i in range(70)],
        notes_page.caption_line("Mon 10 Aug 2026 · 9:00 am · Update", t.captures[3]), "Reading taken at the gland.",
        "## Wed 9 Sep 2026", f"- ![{t.picture_name}](document:{t.picture})", *[f"Seal check {i}: {LINE}" for i in range(70)],
        "### Seals",
        "## Mon 5 Oct 2026", "### Bearings", "Bearing temperature steady at 61 C.",
        "## Tue 13 Oct 2026", "Oil changed.",
        *(["## Tue 1 Dec 2026", "Trial report sent."] if december else []),
    ])


def make_trial(conn, root, fs) -> Trial:
    t = tasks.create_task(conn, SETTINGS, title="Pump trial log", at=MADE, created_by="test", parents=("T000001",))
    ids = []
    for i in range(45):  # every other day from 4 Aug to 30 Oct, and the last on 2 Nov
        at = datetime(2026, 8, 4, 9) + timedelta(days=2 * i + (4 if i == 44 else 0))
        r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=f"Trial reading {i}", task=t, types={"update"},
                                                                update={"current_status": f"Reading {i}"}), at)
        assert r.capture_id and not r.problems, r
        ids.append(r.capture_id)
    _cap, doc, name = edits.add_page_picture(conn, root, fs, SETTINGS, t, PNG, datetime(2026, 9, 9, 10, 0))
    trial = Trial(t, ids, doc, name)
    notes_page.put(conn, t, body(trial), datetime(2026, 10, 13, 12), by_owner=True)
    return trial


@pytest.fixture
def env(sample_root):
    conn, root, fs = sample_root
    return conn, root, fs, make_trial(conn, root, fs)


def write_all(conn, root, fs, at: datetime = TODAY, ids: list[str] | None = None) -> int:
    return write_pages(Model(conn), root, fs, at.date(), at, ids)


def notes_dir(root: Path, task_id: str) -> Path:
    return root / "Tasks" / task_id / notes_months.NOTES_DIR


def month(root: Path, task_id: str, mo: str) -> str:
    return (notes_dir(root, task_id) / f"{mo}.md").read_text(encoding="utf-8")


def section(text: str, name: str) -> str:
    return text.split(f"\n## {name}\n", 1)[1].split("\n## ", 1)[0]


def task_md(root: Path, task_id: str) -> str:
    return (root / "Tasks" / task_id / "Task.md").read_text(encoding="utf-8")


# ---- what's long ----
def test_a_short_page_is_unchanged_with_no_notes_folder(sample_root):
    conn, root, fs = sample_root
    write_all(conn, root, fs)
    assert not list((root / "Tasks").glob(f"*/{notes_months.NOTES_DIR}"))


def test_over_each_limit_on_its_own_the_page_is_long():
    words = ["x" * 99] * 100  # 100 lines of 99, with 99 line breaks: 9,999 characters
    assert not is_long(words, 40)
    assert is_long([*words, "xx"], 0)  # the notes alone
    assert is_long(["Short."], 41)  # the captures alone
    assert not is_long([], 0)


# ---- the runs ----
def test_each_day_heading_starts_a_run_and_lines_before_the_first_are_the_made_day():
    found = runs("\n".join(["Kick-off.", "## Mon 3 Aug 2026", "Plan agreed.", "# Thu 1 Oct 2026", "Any level will do."]), date(2026, 7, 30))
    assert [(r.day, r.lines) for r in found] == [
        (date(2026, 7, 30), ["Kick-off."]),
        (date(2026, 8, 3), ["## Mon 3 Aug 2026", "Plan agreed."]),
        (date(2026, 10, 1), ["# Thu 1 Oct 2026", "Any level will do."])]
    assert [r.month for r in found] == ["2026-07", "2026-08", "2026-10"]
    assert [r.day for r in runs("## Mon 3 Aug 2026\nPlan agreed.", date(2026, 7, 30))] == [date(2026, 8, 3)]  # no empty run first
    assert runs("", date(2026, 7, 30)) == []


def test_a_run_under_a_topic_heading_starts_with_its_under_line():
    page = "\n".join(["## Mon 3 Aug 2026", "No topic yet.",
                      "# Background", "## Thu 6 Aug 2026", "Under one.",
                      "### Seals", "## Mon 5 Oct 2026", "### Bearings", "A heading first: no line.",
                      "## Tue 13 Oct 2026", "", "Under two.",
                      "# Results", "## Wed 14 Oct 2026", "Under the new one."])
    found = {r.day.isoformat(): r.lines for r in runs(page, date(2026, 8, 3))}
    assert found["2026-08-03"] == ["## Mon 3 Aug 2026", "No topic yet.", "# Background"]  # a topic heading is in the run it's in
    assert found["2026-08-06"][:2] == ["## Thu 6 Aug 2026", "_Under: Background_"]
    assert found["2026-10-05"][:2] == ["## Mon 5 Oct 2026", "### Bearings"]
    assert found["2026-10-13"][:3] == ["## Tue 13 Oct 2026", "", "_Under: Background › Bearings_"]  # a day neither joins nor ends it
    assert found["2026-10-14"][:2] == ["## Wed 14 Oct 2026", "_Under: Results_"]  # a heading ends those at its level and below


def test_month_words():
    assert notes_months.month_words("2026-10") == "October 2026"
    assert notes_months.month_words("2027-01") == "January 2027"


# ---- the month files ----
def test_each_month_file_holds_its_runs_in_page_order(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    assert sorted(p.name for p in notes_dir(root, t.task).iterdir()) == ["2026-08.md", "2026-09.md", "2026-10.md", "2026-11.md"]
    august = month(root, t.task, "2026-08")
    assert august.startswith("# Pump trial log: notes, August 2026\n\n> Generated from docs.db on 2026-11-26 09:00.")
    assert f"\n> {agent_pack.DATA_LINE}. The words below are what people wrote.\n" in august
    places = [august.index(x) for x in ("Kick-off", "Mon 3 Aug 2026", "Thu 6 Aug 2026", "_Under: Background_", "Reading 69:",
                                         "Reading taken at the gland.")]
    assert places == sorted(places)
    assert "Seal check" not in august
    october = month(root, t.task, "2026-10")
    assert october.index("Mon 5 Oct 2026") < october.index("Bearing temperature") < october.index("Tue 13 Oct 2026")
    assert "_Under: Background › Bearings_" in october
    assert "_No notes this month._" in month(root, t.task, "2026-11")


def test_the_months_line_is_newest_first_with_its_own_month_as_text(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    assert "From [Task.md](../Task.md). Months: [2026-11](2026-11.md) · [2026-10](2026-10.md) · 2026-09 · [2026-08](2026-08.md)\n" in (
        month(root, t.task, "2026-09"))


def test_each_month_file_ends_with_its_captures(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    m = Model(conn)
    for mo in ("2026-08", "2026-09", "2026-10", "2026-11"):
        found = [line for line in section(month(root, t.task, mo), "Captures this month").split("\n") if line.startswith("- ")]
        expected = [e for e in m.raw_log_of(t.task) if e.at[:7] == mo]
        assert len(found) == len(expected) > 0, mo
        assert found == sorted(found, reverse=True)  # newest first
    assert "Trial reading 44" in section(month(root, t.task, "2026-11"), "Captures this month")


# ---- Task.md ----
def test_task_md_names_the_months_and_shows_the_newest_runs_that_fit(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    notes = section(task_md(root, t.task), "Notes").strip("\n").split("\n")
    first, shown = notes[0], "\n".join(notes[2:])
    assert re.fullmatch(r"_The notes are long\. These are the newest; all of them are by month: "
                        r"\[2026-11\]\(Notes/2026-11\.md\) \(captures only\) · \[2026-10\]\(Notes/2026-10\.md\) \([\d,]+ characters\) · "
                        r"\[2026-09\]\(Notes/2026-09\.md\) \([\d,]+ characters\) · \[2026-08\]\(Notes/2026-08\.md\) \([\d,]+ characters\)_", first)
    assert len(shown) <= NOTES_LIMIT
    assert "Wed 9 Sep 2026" in shown and "Tue 13 Oct 2026" in shown and "Seal check 0:" in shown  # whole runs, the newest
    assert "Thu 6 Aug 2026" not in shown and "Kick-off" not in shown


def test_a_single_run_over_the_limit_is_cut_at_a_line(sample_root):
    conn, root, fs = sample_root
    t = tasks.create_task(conn, SETTINGS, title="Shutdown diary", at=MADE, created_by="test", parents=("T000001",))
    notes_page.put(conn, t, "\n".join(["## Mon 5 Oct 2026", *[f"Entry {i}: {LINE}" for i in range(200)]]), TODAY, by_owner=True)
    write_all(conn, root, fs)
    notes = section(task_md(root, t), "Notes").strip("\n").split("\n")
    assert notes[0].startswith("_The notes are long.") and notes[-1] == "_The rest of this day is in [2026-10](Notes/2026-10.md)._"
    shown = "\n".join(notes[2:-2])
    assert len(shown) <= NOTES_LIMIT and "Mon 5 Oct 2026" in shown and "Entry 0:" in shown and "Entry 199:" not in shown
    assert "Entry 199:" in month(root, t, "2026-10")  # the whole day is in its month


def test_captures_the_newest_40_with_the_showing_line(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    captures = section(task_md(root, t.task), "Captures")
    assert len([line for line in captures.split("\n") if line.startswith("- ")]) == 40
    assert "_Showing the newest 40 of 46. Each month's are at the end of its notes file._" in captures  # 45, and the picture's


# ---- links ----
def test_links_from_the_notes_folder_resolve(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    for path in notes_dir(root, t.task).iterdir():
        targets = LINK.findall(path.read_text(encoding="utf-8"))
        assert targets, path
        for target in targets:
            assert (path.parent / unquote(target)).resolve().exists(), (path.name, target)
    september, august = month(root, t.task, "2026-09"), month(root, t.task, "2026-08")
    assert "](../Files/Picture%202026-09-09%201000.png)" in september  # the picture, in the task's Files folder
    assert f"](../../../Captures/2026/08/{t.captures[3]}/capture.md)" in august  # the caption's capture
    assert "From [Task.md](../Task.md)." in august


# ---- retiring ----
def test_a_month_emptied_retires_its_file_never_deleting_it(env):
    conn, root, fs, t = env
    notes_page.put(conn, t.task, body(t, december=True), TODAY, by_owner=True)
    write_all(conn, root, fs)
    december = notes_dir(root, t.task) / "2026-12.md"
    assert "Trial report sent." in december.read_text(encoding="utf-8")
    notes_page.put(conn, t.task, body(t), TODAY + timedelta(minutes=1), by_owner=True)
    write_all(conn, root, fs, TODAY + timedelta(minutes=1))
    text = december.read_text(encoding="utf-8")
    assert agent_pack.is_retired(december) and text.count("\n") == 1
    assert f"2026-12 has no notes or captures on {t.task} any more" in text
    assert write_all(conn, root, fs, TODAY + timedelta(minutes=2)) == 0 and december.exists()  # left alone


def test_a_page_made_short_again_retires_every_month_file(sample_root):
    conn, root, fs = sample_root
    t = tasks.create_task(conn, SETTINGS, title="Shutdown diary", at=MADE, created_by="test", parents=("T000001",))
    notes_page.put(conn, t, "\n".join(["## Mon 5 Oct 2026", *[f"Entry {i}: {LINE}" for i in range(200)],
                                       "## Mon 2 Nov 2026", "Done."]), TODAY, by_owner=True)
    write_all(conn, root, fs)
    assert sorted(p.name for p in notes_dir(root, t).iterdir()) == ["2026-10.md", "2026-11.md"]
    notes_page.put(conn, t, "## Mon 2 Nov 2026\nDone.", TODAY + timedelta(minutes=1), by_owner=True)
    assert write_all(conn, root, fs, TODAY + timedelta(minutes=1), [t]) >= 3  # its Task.md, and both months retired
    for path in notes_dir(root, t).iterdir():
        assert agent_pack.is_retired(path) and f"{t}'s notes fit on its Task.md again" in path.read_text(encoding="utf-8")
    notes = section(task_md(root, t), "Notes")
    assert "Done." in notes and "The notes are long" not in notes


def test_a_time_only_rewrite_writes_nothing(env):
    conn, root, fs, t = env
    write_all(conn, root, fs)
    assert write_all(conn, root, fs, TODAY + timedelta(minutes=5)) == 0
    assert write_all(conn, root, fs, TODAY + timedelta(minutes=6), [t.task]) == 0
