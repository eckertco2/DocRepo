"""The usage tracker's counts (release 5.322, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions
1586 to 1589), with no Qt: nothing but the fixed names reaches the file, whatever is fed in; a press counts each thing once,
with how it was reached; daily totals appended, kept when a write fails, and joined; and what reads them back."""
from __future__ import annotations

import ast
import csv
import logging
import re
from datetime import date
from pathlib import Path

import pytest

from docrepo import hotkey, usage, usage_count, usage_names, views
from docrepo.cli import main
from docrepo.config import Settings
from docrepo.usage_names import CLASSES, FEATURES, HOWS, OTHER, WINDOWS

DAY = date(2026, 12, 28)
SOURCE = Path(__file__).resolve().parent.parent / "docrepo"
#: What must never be in the file: words as an owner writes them, a path, an address, a tag, and CSV of their own.
CONTENT = ["Rigging plan for P-204A", "Call Dana about the V-110 inspection", "C:\\Work\\Quotes\\pump, final.xlsx", "dana@example.com",
           "https://intranet.example/sites/line2?item=7", "Morning meeting", "\\\\server\\share\\drawings", "2026-12-28,browse,=cmd(),key,1,0",
           "line one\nline two", "T000123", "#Reactor > Rigging", "Ctrl+Alt+Q", "é ü 漢字", " ", "browse,task.edit"]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def counter(clock, monkeypatch):
    c = usage_count.Counter(lambda: DAY, clock, lambda: "browse")
    monkeypatch.setattr(usage_count, "active", c)
    return c


def lines(root: Path) -> list[dict[str, str]]:
    with (root / usage_count.FILE).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# ---- 1587: never content ----
def test_no_content_reaches_the_file_by_any_way_in(counter, clock, data_root, fs):
    """Every function the rest of DocRepo calls, fed the owner's words in every place: the file has only the lists' names."""
    for words in CONTENT:
        usage_count.begin(words, words)
        usage_count.step(words)
        for feed in (usage_count.step, usage_count.view, usage_count.link, usage_count.file_act, usage_count.wheel, usage_count.wheel_picked,
                     usage_count.hotkey):
            feed(words)
            usage_count.begin("click", words)
        for group in ("Summary", "Go to", "Copy prompt", "Task", "", words):
            usage_count.palette(group, words)
        for how in HOWS:
            usage_count.begin(how, "browse")
            for found in (usage_names.menu_feature("browse", words, words), usage_names.menu_feature("summary", "Copy", words),
                          usage_names.menu_feature(words, "State", words), usage_names.button_feature("browse", words),
                          usage_names.key_feature("browse", words), usage_names.key_feature(words, words), usage_names.link_feature(words)):
                if found is not None:
                    usage_count.step(found)
        counter.in_front(words, 90)
        counter.counts[(DAY.isoformat(), words, words, words)] = 3  # as if one had got past the first check
        clock.now += 60
        usage_count.step(words)
    usage_count.begin("click")
    assert counter.flush(fs, data_root)
    text = (data_root / usage_count.FILE).read_text(encoding="utf-8")
    names = "|".join(map(re.escape, [*FEATURES, *WINDOWS, *HOWS]))
    for line in text.splitlines()[1:]:
        assert re.fullmatch(rf"2026-12-28,({names}),({names})?,({names})?,\d+,\d+\.\d\d", line), line
    for row in lines(data_root):
        assert row["window"] in WINDOWS and (not row["feature"] or row["feature"] in FEATURES and row["how"] in HOWS)
    for words in CONTENT:
        if words.strip():
            assert words not in text
    shown = usage.features_markdown(usage.used(data_root, DAY))
    assert not any(words in shown for words in CONTENT if words.strip())


def test_words_typed_into_the_file_are_not_shown(data_root):
    """A line changed by hand, or a later release's name, reads as "other"; one that isn't a row is passed over."""
    path = data_root / usage_count.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(usage_count.HEADER + "2026-12-28,browse,Rigging plan,key,2,0.00\nRigging plan\n2026-12-28,browse,task.edit,key,nan,0\n"
                    "2026-12-28,Dana,,,0,4.00\n2026-12-28,browse,,,0,nan\n", encoding="utf-8")
    u = usage.used(data_root, DAY)
    assert u.features == [(OTHER, [2, 2, 2])] and u.windows == [(OTHER, [4.0, 4.0, 4.0])]
    assert "Rigging" not in usage.features_markdown(u) and "Dana" not in usage.features_markdown(u)
    assert u.unread == 3 and "3 lines of the file couldn't be read" in usage.features_markdown(u)


def test_every_table_gives_a_listed_name():
    tables = [usage_names.HOTKEYS, usage_names.WHEEL, usage_names.PALETTE_GROUPS, usage_names.PALETTE, usage_names.EDITOR, usage_names.MENUS,
              usage_names.SUBMENUS, usage_names.BUTTONS, usage_names.LINKS, usage_names.VIEWS,
              usage_names.FILE_ACTS, *usage_names.KEYS.values()]
    assert {f for table in tables for f in table.values()} <= set(FEATURES)
    assert {kind for kind, _ in CLASSES.values()} - {""} <= set(WINDOWS) and {f for _, f in CLASSES.values()} - {""} <= set(FEATURES)
    one_window = {k.split("/")[0] for table in (usage_names.BUTTONS, usage_names.MENUS) for k in table if "/" in k}
    assert (set(usage_names.KEYS) | one_window) - {""} <= set(WINDOWS)
    assert all(re.fullmatch(r"[a-z_.]+", x) for x in (*FEATURES, *WINDOWS, *HOWS))
    assert len({*FEATURES.values()}) == len(FEATURES), "no two features read the same"


def source_words() -> tuple[set[str], str]:
    """Every fixed string in the code but the tables' own, as ``plain`` has them, and the code itself."""
    found, text = set(), ""
    for path in SOURCE.rglob("*.py"):
        if path.name == "usage_names.py":
            continue
        code = path.read_text(encoding="utf-8")
        text += code
        for node in ast.walk(ast.parse(code)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(usage_names.plain(node.value))
    return found, text


def test_the_tables_words_are_still_in_the_code():
    """A button or a menu's line renamed in the code is renamed in its table too, or it would be counted as "other"."""
    words, code = source_words()
    for table in (usage_names.PALETTE, usage_names.MENUS, usage_names.BUTTONS, usage_names.SUBMENUS):
        gone = [k for k in table if k.split("/", 1)[-1] not in words]
        assert not gone, gone
    assert not [name for name in CLASSES if not re.search(rf"^class {name}\(", code, re.M)]
    assert not [kind for kind in usage_names.LINKS if f'"{kind}"' not in code]


def test_every_step_in_the_code_is_listed():
    _, code = source_words()
    steps = set(re.findall(r'usage_count\.step\("([^"]+)"\)', code)) | {f"meeting.{c}" for c in ("screen", "group", "execute")}
    steps |= set(re.findall(r'\), "(sort\.\w+)"\)', code)) | {"sort.undo"} | MODES
    assert len(steps) > 25 and steps <= set(FEATURES)
    # and nothing but a fixed name is ever handed to it, bar the three columns, the sort's own argument and a letter's type
    assert set(re.findall(r"usage_count\.step\(([^\"][^)]*)\)", code)) == {'f"meeting.{name}"', "counts", "COUNTED_AS[mode]"}


#: What ``capture_for`` counts, by the letter's mode (``browse_window.COUNTED_AS``).
MODES = {"capture.note", "capture.new_task", "capture.update", "agenda.add", "capture.meeting"}


def test_every_feature_can_be_counted():
    """One nothing can count would be shown as never used for ever: each is in a table, or counted by name where it succeeds."""
    _, code = source_words()
    reached = {f for table in (usage_names.HOTKEYS, usage_names.WHEEL, usage_names.PALETTE_GROUPS, usage_names.PALETTE, usage_names.EDITOR,
                               usage_names.MENUS, usage_names.SUBMENUS, usage_names.BUTTONS, usage_names.LINKS, usage_names.VIEWS,
                               usage_names.FILE_ACTS, *usage_names.KEYS.values()) for f in table.values()}
    reached |= {f for _, f in CLASSES.values()} | {f"meeting.{c}" for c in ("screen", "group", "execute")} | {"sort.undo"} | MODES
    reached |= set(re.findall(r'usage_count\.step\("([^"]+)"\)', code)) | set(re.findall(r'\), "(sort\.\w+)"\)', code))
    assert set(FEATURES) - reached == {OTHER}
    for f in ("report.copy", "report.email", "work.note", "file.versions", "today.add", "work.on_it", "work.now"):
        assert f'usage_count.step("{f}")' in code, f


def test_words_many_windows_use_count_only_in_their_own():
    """"Clear" unticks tasks in the task tree, "Edit" edits a mods log entry, "Copy as Markdown" is this page's own too."""
    button, menu = usage_names.button_feature, usage_names.menu_feature
    assert button("capture", "Clear") == "capture.clear" and button("browse", "Clear") != "capture.clear"
    assert button("browse", "Copy as Markdown") == "report.markdown" and button("usage", "Copy as Markdown") is None
    assert button("browse", "&Back") is None and button("workspace", "Back") is None and button("today_panel", "Back") is None
    for words in ("Edit", "Edit…", "Discard…", "Bring back", "Open", "Update", "Note", "New task", "Undo"):
        assert button("form", words) in (None, OTHER), words
    assert button("sort_review", "Undo") is None and button("workspace", "Undo") is None and button("browse", "Undo") == "tool.undo"
    assert menu("summary", "", "Pin") == "summary.save" and menu("work", "", "Pin") is None
    assert menu("browse", "Edit", "Discard…") is None and menu("browse", "", "Bring back") is None
    assert menu("capture", "", "Closed") is None  # a state picked in a form changes nothing yet
    assert menu("browse", "Add to", "Today") is None and menu("browse", "", "Today") in (None, OTHER)


def test_every_hotkey_wheel_command_and_view_is_known():
    settings = {s for s, _ in hotkey.HOTKEYS}
    assert settings == set(usage_names.HOTKEYS) | usage_names.HOTKEYS_QUIET
    assert {v.id for v in views.VIEWS} | {"search"} == set(usage_names.VIEWS)
    registry = re.findall(r'CommandSpec\("([a-z_.]+)"', (SOURCE / "ui" / "wheel_commands.py").read_text(encoding="utf-8"))
    assert set(registry) == set(usage_names.WHEEL)


# ---- 1586: what's counted ----
def test_a_press_counts_each_thing_once_and_how(counter):
    usage_count.wheel_picked("progress.log")
    counter.opened("progress.open")  # its window comes up: the same use
    usage_count.begin("key", "progress")
    usage_count.step("progress.logged")
    usage_count.step("progress.sent")
    assert counter.counts == {("2026-12-28", "wheel", "progress.open", "wheel"): 1, ("2026-12-28", "progress", "progress.logged", "key"): 1,
                              ("2026-12-28", "progress", "progress.sent", "key"): 1}


def test_something_unknown_is_other_only_when_nothing_else_is_counted(counter):
    usage_count.begin("button")
    usage_count.step(OTHER)
    usage_count.step("meeting.keep")
    usage_count.begin("menu")
    usage_count.step(OTHER)
    usage_count.begin("click")
    assert {(f, h): n for (_, _, f, h), n in counter.counts.items()} == {("meeting.keep", "button"): 1, (OTHER, "menu"): 1}


def test_a_window_brought_back_can_be_left_out(counter):
    usage_count.begin("key", "pinned")
    usage_count.skip("capture.open")  # the pinned window opened out again
    counter.opened("capture.open")
    assert not counter.counts


def test_a_window_or_view_that_comes_by_itself_is_not_counted(counter, clock):
    counter.opened("today.panel")
    usage_count.view("today")
    assert not counter.counts
    usage_count.begin("click")
    usage_count.view("today")  # drawn again
    usage_count.view("timeline")
    assert [k[2] for k in counter.counts] == ["view.timeline"]
    clock.now += usage_count.FRESH + 1
    usage_count.step("meeting.prepare")  # a step long after its press still counts, reached by nothing known
    assert ("2026-12-28", "browse", "meeting.prepare", OTHER) in counter.counts


def test_the_palettes_own_rows_and_the_owners(counter):
    for group, name in (("Task", "Edit task"), ("Summary", "Edit task"), ("View", "Timeline"), ("Capture wheel, up", "My own words"), ("", "Something new")):
        usage_count.palette(group, name)
    usage_count.begin("click")
    assert {k[2]: n for k, n in counter.counts.items()} == {"task.edit": 1, "summary.saved": 1, OTHER: 1}


# ---- 1588: daily totals, kept in memory ----
def test_nothing_is_counted_with_no_counter_running(data_root):
    assert usage_count.active is None
    usage_count.begin("key")
    usage_count.step("task.edit")
    usage_count.palette("Task", "Edit task")
    assert not (data_root / usage_count.FILE).exists()


def test_what_is_new_is_appended_and_a_day_is_the_day_it_was(counter, data_root, fs):
    days = iter((date(2026, 12, 27), DAY))
    today = [next(days)]
    counter.today = lambda: today[0]
    usage_count.begin("key")
    usage_count.step("task.edit")
    counter.in_front("browse", 90)
    today[0] = next(days)
    usage_count.begin("key")
    usage_count.step("task.edit")
    assert counter.flush(fs, data_root) and counter.flush(fs, data_root)  # nothing new the second time
    usage_count.begin("key")
    usage_count.step("task.edit")
    counter.flush(fs, data_root)
    text = (data_root / usage_count.FILE).read_text(encoding="utf-8")
    assert text == ("day,window,feature,how,count,minutes\n2026-12-27,browse,,,0,1.50\n2026-12-27,browse,task.edit,key,1,0.00\n"
                    "2026-12-28,browse,task.edit,key,1,0.00\n2026-12-28,browse,task.edit,key,1,0.00\n")
    usage_count.tidy(fs, data_root)
    assert "2026-12-28,browse,task.edit,key,1,0.00\n2026" in (data_root / usage_count.FILE).read_text(encoding="utf-8")  # not worth it yet
    for _ in range(6):
        usage_count.begin("key")
        usage_count.step("task.edit")
        counter.flush(fs, data_root)
    usage_count.tidy(fs, data_root)
    assert (data_root / usage_count.FILE).read_text(encoding="utf-8").splitlines()[1:] == [
        "2026-12-27,browse,,,0,1.50", "2026-12-27,browse,task.edit,key,1,0.00", "2026-12-28,browse,task.edit,key,8,0.00"]


def test_a_write_that_fails_is_said_once_and_kept(counter, data_root, fs, caplog):
    class Shut:
        def append_text(self, path, text):
            raise PermissionError(f"in use: {path}")

    usage_count.begin("key")
    usage_count.step("task.edit")
    with caplog.at_level(logging.WARNING):
        assert not counter.flush(Shut(), data_root) and not counter.flush(Shut(), data_root)
    assert [r.getMessage() for r in caplog.records] == ["the usage counts weren't written: PermissionError"]
    assert counter.flush(fs, data_root) and lines(data_root)[0]["count"] == "1"


def test_a_failure_while_counting_is_swallowed_and_said_once(counter, caplog):
    def broken():
        raise RuntimeError("Rigging plan")

    counter.today = broken
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            usage_count.begin("key")
            usage_count.step("task.edit")
    assert [r.getMessage() for r in caplog.records] == ["a feature wasn't counted: RuntimeError"]


def written(root: Path, text: str) -> Path:
    path = root / usage_count.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    return path


ROW = "2026-12-28,browse,task.edit,key,1,0.00\n"


def test_tidy_joins_the_lines_it_knows_and_keeps_the_others(data_root, fs):
    """A later release's name and a line that can't be read stay word for word, and don't stop the rest."""
    later, bad = "2026-12-28,browse,task.from_later,key,1,0.00\n", "28/12/26,browse,task.edit,key,1,0\n"
    path = written(data_root, usage_count.HEADER + ROW * 3 + later + bad + ROW * 2)
    usage_count.tidy(fs, data_root)
    assert path.read_text(encoding="utf-8") == usage_count.HEADER + "2026-12-28,browse,task.edit,key,5,0.00\n" + later + bad
    again = path.read_bytes()
    usage_count.tidy(fs, data_root)
    assert path.read_bytes() == again


def test_tidy_leaves_a_file_with_bytes_it_cannot_write_back(data_root, fs):
    path = written(data_root, usage_count.HEADER + ROW * 6 + "caf\udce9\n")
    before = path.read_bytes()
    usage_count.tidy(fs, data_root)
    assert path.read_bytes() == before and usage.used(data_root, DAY).unread == 1


def test_a_file_with_no_last_newline_is_added_to_on_a_new_line(counter, data_root, fs):
    path = written(data_root, usage_count.HEADER + ROW.strip())
    usage_count.begin("key")
    usage_count.step("task.edit")
    assert counter.flush(fs, data_root)
    assert path.read_text(encoding="utf-8") == usage_count.HEADER + ROW + ROW
    path.write_text("", encoding="utf-8")  # emptied by hand: its first line again
    usage_count.step("task.split")
    counter.flush(fs, data_root)
    assert path.read_text(encoding="utf-8").startswith(usage_count.HEADER)


@pytest.mark.parametrize(("typed", "day"), [
    ("2026-12-28", DAY), ("12/28/2026", DAY), ("28/12/2026", DAY), ("28.12.2026", DAY), ("28-12-2026", DAY), ("2026/12/28", DAY),
    ("5/5/2026", date(2026, 5, 5)), ("5/6/2026", None), ("12/28/26", None), ("13/13/2026", None), ("Dec 28", None), ("", None)])
def test_a_day_excel_wrote_its_own_way(typed, day, data_root):
    """Read only when it can be one day alone: 5/6 is May or June, by whose Excel saved it."""
    assert usage_count.read_day(typed) == day
    written(data_root, f"{usage_count.HEADER}{typed},browse,task.edit,key,1,0\r\n")
    found = usage_count.read(data_root)
    assert [r.day for r in found.rows] == ([day] if day else []) and found.unread == (0 if day else 1)


def test_an_append_that_got_partly_written_is_not_counted_twice(counter, data_root, fs):
    """The disk fills after the first line and half the second: only what isn't there is kept for the next try."""
    class Fills:
        def append_text(self, path, text):
            path.parent.mkdir(parents=True, exist_ok=True)
            cut = text.index("\n", len(usage_count.HEADER)) + 6
            with open(path, "a", encoding="utf-8", newline="") as f:
                f.write(text[:cut])
            raise OSError("the disk is full")

    for f in ("task.edit", "task.split"):
        usage_count.begin("key")
        usage_count.step(f)
    counter.in_front("work", 120)
    assert not counter.flush(Fills(), data_root) and counter.flush(fs, data_root)
    u = usage.used(data_root, DAY)
    assert dict(u.features) == {"task.edit": [1, 1, 1], "task.split": [1, 1, 1]} and u.windows == [("work", [2.0, 2.0, 2.0])]


# ---- 1589: read back ----
def seeded(root: Path) -> None:
    path = root / usage_count.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(usage_count.HEADER + "2026-12-28,browse,task.edit,key,2,0.00\n2026-12-10,browse,task.edit,menu,3,0.00\n"
                    "2026-10-15,wheel,progress.open,wheel,9,0.00\n2026-09-01,browse,sort.open,key,50,0.00\n2026-12-28,work,,,0,75.00\n"
                    "2026-12-28,capture,,,0,0.20\n", encoding="utf-8")


def test_the_last_7_30_and_90_days(data_root):
    seeded(data_root)
    u = usage.used(data_root, DAY)
    assert u.features == [("progress.open", [0, 0, 9]), ("task.edit", [2, 5, 5])]
    assert u.hows["task.edit"] == [("menu", 3), ("key", 2)] and u.windows[0] == ("work", [75.0, 75.0, 75.0])
    assert "sort.open" in u.never["Sort the email"] and "progress.open" not in u.never["Log progress and waits"]
    assert OTHER not in [f for missing in u.never.values() for f in missing]
    text = usage.features_markdown(u)
    assert "| Edit task | Tasks | 2 | 5 | 5 | menu 3, key 2 |" in text and "| Work window | 75 | 75 | 75 |" in text
    assert "- **Sort the email:** Review the sort" in text and "Counted since" not in text
    assert usage.minutes_words(75) == "1 h 15 min" and usage.minutes_words(0.2) == "under 1 min"


def test_the_usage_command_prints_it_with_the_wheels(tmp_path, capsys):
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    seeded(root)
    before = (root / usage_count.FILE).read_bytes()
    assert main(["--data-root", str(root), "usage", "--as-of", "2026-12-28"]) == 0
    out = capsys.readouterr().out
    assert "# What I use in DocRepo, as of 2026-12-28" in out and "| Edit task |" in out and "## The wheels' commands" in out
    assert (root / usage_count.FILE).read_bytes() == before


# ---- 1590: the switch ----
def test_the_switch_is_on_by_default_and_written_only_once_off(data_root, fs):
    path = Settings().save(fs, data_root)
    assert Settings().count_usage and "count_usage" not in path.read_text(encoding="utf-8")
    path = Settings(count_usage=False).save(fs, data_root)
    assert '"count_usage": false' in path.read_text(encoding="utf-8") and not Settings.load(data_root).count_usage
