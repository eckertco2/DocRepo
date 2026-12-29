"""The test runner (release 5.326, ``tests/run_all.py``): that no test is left out, a part that crashes fails the round, and a
kept pass is used only for the very same code. The rounds here are of small made-up test files in a folder of their own."""
from __future__ import annotations

import subprocess  # noqa: S404 - git, on a made-up folder
import threading
import time
from pathlib import Path

import pytest
import run_all

REPO = Path(__file__).resolve().parent.parent
GOOD = "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A made-up git folder with two passing test files."""
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_one.py").write_text(GOOD, encoding="utf-8")
    (root / "tests" / "test_two.py").write_text(GOOD, encoding="utf-8")
    (root / "PROGRESS.md").write_text("Nothing yet.\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)  # noqa: S607 - fixed words
    return root


def go(repo: Path, home: Path, **more) -> tuple[bool, str]:
    said: list[str] = []
    ok = run_all.run_round(repo, ["fast"], home, say=lambda text="", flush=False: said.append(text), **more)
    return ok, "\n".join(said)


# ---- nothing left out ----
def test_every_test_file_is_in_exactly_one_part():
    found = run_all.test_files(REPO)
    parts = [f for suite, files in found.items() for p in run_all.share_out(suite, files, {files[0]: 400.0}) for f in p.files]
    there = [p.relative_to(REPO).as_posix() for p in (REPO / "tests").rglob("test_*.py") if p.name != "test_scale.py"]
    assert sorted(parts) == sorted(there) and len(there) > 300


def test_the_longest_files_are_spread_out():
    parts = run_all.share_out("fast", ["a", "b", "c", "d"], {"a": 100.0, "b": 100.0, "c": 5.0, "d": 5.0})
    assert len(parts) == 3 and not any({"a", "b"} <= set(p.files) for p in parts)


def test_how_many_at_once_follows_the_free_memory():
    assert [run_all.at_once(free, 16) for free in (30, 7.1, 4.7, 1)] == [12, 5, 1, 1] and run_all.at_once(30, 8) == 4


# ---- what fails a round ----
def test_a_round_passes_and_isnt_run_again_on_the_same_code(repo, tmp_path):
    home = tmp_path / "home"
    ok, said = go(repo, home)
    assert ok and "fast: passed (4 passed)" in said
    ok, said = go(repo, home)
    assert ok and "this exact code passed" in said and "parts" not in said
    (repo / "PROGRESS.md").write_text("4 passed.\n", encoding="utf-8")  # no test reads it
    assert "this exact code passed" in go(repo, home)[1]
    assert "fast: passed (4 passed)" in go(repo, home, again=True)[1]
    (repo / "tests" / "test_two.py").write_text(GOOD + "\n\ndef test_c():\n    assert 1 == 2\n", encoding="utf-8")
    ok, said = go(repo, home)
    assert not ok and "tests/test_two.py::test_c" in said and "fast: FAILED (4 passed, 1 failed)" in said
    assert not go(repo, home)[0]  # a failure is never kept as a pass


@pytest.mark.parametrize("last", ["import os\n    os.abort()", "import os\n    os._exit(0)"])
def test_a_part_that_dies_fails_the_round(repo, tmp_path, last):
    """A crash, and a process that ends quietly with 0 before pytest is done."""
    (repo / "tests" / "test_dies.py").write_text(f"def test_dies():\n    {last}\n", encoding="utf-8")
    ok, said = go(repo, tmp_path / "home")
    assert not ok and "it left no results" in said and "tests/test_dies.py" in said


def test_a_part_that_hangs_is_stopped_and_fails(repo, tmp_path):
    (repo / "tests" / "test_hangs.py").write_text("import time\n\n\ndef test_hangs():\n    time.sleep(60)\n", encoding="utf-8")
    r = run_all.run_part(repo, run_all.Part("fast", ["tests/test_hangs.py"]), tmp_path, "one", limit=4)
    assert not r.ok and r.why.startswith("stopped")


def test_a_file_that_cant_be_read_fails(repo, tmp_path):
    (repo / "tests" / "test_two.py").write_text("import no_such_module\n", encoding="utf-8")
    assert not go(repo, tmp_path / "home")[0]


def test_code_changed_during_the_round_isnt_a_pass(repo, tmp_path):
    (repo / "tests" / "test_two.py").write_text(
        "from pathlib import Path\n\n\ndef test_a():\n    Path('tests/new.py').write_text('x = 1\\n')\n", encoding="utf-8")
    ok, said = go(repo, tmp_path / "home")
    assert not ok and "changed while the tests ran" in said
    assert not run_all.read_json(tmp_path / "home" / "passes.json")


# ---- the same code ----
def test_the_digest_follows_what_the_tests_can_see(repo):
    was = run_all.fingerprint(repo)
    one = repo / "tests" / "test_one.py"
    one.write_bytes(one.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # another checkout's line endings
    assert run_all.fingerprint(repo) == was
    (repo / "notes.txt").write_text("new, not committed\n", encoding="utf-8")
    assert run_all.fingerprint(repo) != was
    (repo / "notes.txt").unlink()
    one.rename(repo / "tests" / "test_uno.py")
    assert run_all.fingerprint(repo) != was


def test_a_pass_lasts_a_day_and_is_the_suites_own(tmp_path):
    run_all.keep_pass(tmp_path, "abc", "fast", "4 passed", 1000.0)
    assert run_all.passed_before(tmp_path, "abc", "fast", 1000.0 + 3600)["counts"] == "4 passed"
    assert run_all.passed_before(tmp_path, "abc", "gui", 1000.0 + 3600) is None
    assert run_all.passed_before(tmp_path, "abd", "fast", 1000.0 + 3600) is None
    assert run_all.passed_before(tmp_path, "abc", "fast", 1000.0 + run_all.PASS_GOOD_FOR) is None


def test_no_test_reads_a_file_the_digest_leaves_out():
    for path in (REPO / "tests").rglob("*.py"):
        if path.name in ("run_all.py", "test_run_all.py"):
            continue
        text = path.read_text(encoding="utf-8")
        named = [n for n in run_all.UNREAD if f'"{n}"' in text or f"'{n}'" in text]
        assert not named, f"{path.name} names {named}: take it out of run_all.UNREAD"


# ---- one round at a time ----
def test_a_second_round_waits_for_the_first(tmp_path):
    said, order = [], []

    def second() -> None:
        with run_all.only_round(tmp_path, say=lambda text, flush=False: said.append(text), every=0.05):
            order.append("second")

    with run_all.only_round(tmp_path):
        t = threading.Thread(target=second)
        t.start()
        time.sleep(0.5)
        order.append("first")
    t.join(10)
    assert order == ["first", "second"] and said and said[0].startswith("Waiting: another round is running")
