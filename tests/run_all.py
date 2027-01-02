"""Every test, in parts, several at a time: the one way to run a full round (release 5.326, decisions 1604 to 1609).

From the folder to test, a worktree or the main checkout, with the main checkout's Python:

    python tests/run_all.py                 the fast tests and the Qt tests
    python tests/run_all.py --scale         and then the timing budgets, alone on the computer
    python tests/run_all.py --only fast     one of them (fast or gui)
    python tests/run_all.py --again         even when this exact code has passed already

- **Parts:** the test files are shared out by how long each took last time, the longest parts first, as many at once as the
  free memory allows, up to twelve. No test is left out: a part that crashes, hangs or leaves no results fails the round.
- **One at a time:** a second round on this computer waits for the first, whichever worktree or session it's from.
- **Never twice on the same code:** a pass is kept with a digest of every file the tests can see, and Python's and the
  packages' versions. The same code asked for again within a day is answered from it; any change means a full round.

Only the standard library. It writes in the computer's temporary folder only, never in the repo.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import subprocess  # noqa: S404 - the test runner starts pytest and git, each from a fixed list
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET  # noqa: S405 - pytest's own results, written a moment before
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
#: Shared by every worktree: the lock, the times, the passes and each round's logs. Its name is from before release 5.346, as
#: a worktree not renamed yet must wait for the same lock.
HOME = Path(tempfile.gettempdir()) / "docrepo-tests"
#: Files no test reads, so a change to one (the counts written up after a pass) isn't a change of what was tested.
#: ``tests/test_run_all.py`` fails if a test names one.
UNREAD = {"PROGRESS.md", "SPEC.md", "GLOSSARY.md", "DEMO.md", "ruff.toml", ".gitignore"}
MOST = 12  # processes at once
PART_SECONDS = 90  # how long a part should take, by last time's times
NEW_FILE_SECONDS = 20.0  # a test file with no time yet
PART_LIMIT = 30 * 60  # a part still going after this has hung
PASS_GOOD_FOR = 24 * 3600
DAY = 24 * 3600


@dataclass
class Part:
    """Some test files, run in one process."""

    suite: str  # "fast", "gui" or "scale"
    files: list[str]
    seconds: float = 0.0


@dataclass
class Result:
    part: Part
    ok: bool
    seconds: float
    counts: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    why: str = ""
    log: Path | None = None
    times: dict[str, float] = field(default_factory=dict)


# ---- what to run ----
def test_files(repo: Path) -> dict[str, list[str]]:
    """Every test file but the scale run's, as "fast" or "gui", told apart as ``conftest.py`` does."""
    from conftest import is_gui_module

    out: dict[str, list[str]] = {"fast": [], "gui": []}
    for path in sorted((repo / "tests").rglob("test_*.py")):
        if path.name != "test_scale.py":
            out["gui" if is_gui_module(path) else "fast"].append(path.relative_to(repo).as_posix())
    return out


def share_out(suite: str, files: list[str], times: dict[str, float]) -> list[Part]:
    """The files in parts of about ``PART_SECONDS`` each: the longest file first, each into the lightest part."""
    if not files:
        return []
    cost = {f: max(times.get(f, NEW_FILE_SECONDS), 0.1) for f in files}
    parts = [Part(suite, []) for _ in range(min(len(files), max(1, math.ceil(sum(cost.values()) / PART_SECONDS))))]
    for f in sorted(files, key=lambda f: (-cost[f], f)):
        lightest = min(parts, key=lambda p: p.seconds)
        lightest.files.append(f)
        lightest.seconds += cost[f]
    for p in parts:
        p.files.sort()
    return parts


# ---- how many at once ----
def free_gb() -> float:
    """The computer's free memory, from Windows."""
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
            "total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "free_extended")]

    status = Status()
    status.length = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.free / 2**30


def at_once(free: float, cpus: int) -> int:
    """How many parts at once: 0.6 GB each, leaving 4 GB and four processors for the rest of the computer."""
    return max(1, min(MOST, cpus - 4, int((free - 4) / 0.6)))


# ---- the same code ----
def fingerprint(repo: Path) -> str:
    """A digest of what a round tests: each file git sees here, committed or not, but ``UNREAD``'s, with its line endings
    set aside, and Python's and every package's version."""
    from importlib import metadata

    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S603, S607 - fixed words
                            cwd=repo, capture_output=True, check=True).stdout.decode("utf-8")
    digest = hashlib.sha256(sys.version.encode())
    for line in sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions()):
        digest.update(line.encode() + b"\n")
    for name in sorted(set(listed.split("\0")) - UNREAD - {""}):
        path = repo / name
        if path.is_file():
            data = path.read_bytes()
            data = data if b"\0" in data else data.replace(b"\r\n", b"\n")
            digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    new = path.with_suffix(".new")
    new.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    new.replace(path)


def passed_before(home: Path, code: str, suite: str, now: float) -> dict | None:
    """The kept pass of this exact code, when there's one from the last day."""
    kept = read_json(home / "passes.json").get(f"{code}:{suite}")
    return kept if isinstance(kept, dict) and 0 <= now - kept.get("at", 0) < PASS_GOOD_FOR else None


def keep_pass(home: Path, code: str, suite: str, counts: str, now: float) -> None:
    kept = {k: v for k, v in read_json(home / "passes.json").items() if now - v.get("at", 0) < PASS_GOOD_FOR}
    write_json(home / "passes.json", kept | {f"{code}:{suite}": {"at": now, "counts": counts}})


# ---- one round at a time ----
@contextmanager
def only_round(home: Path, say=print, every: float = 5.0) -> Iterator[None]:
    """Hold the computer's one test lock, waiting for whoever has it. Windows lets it go if this process dies."""
    import msvcrt

    home.mkdir(parents=True, exist_ok=True)
    told = False
    with open(home / "lock", "a+b") as f:
        while True:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if not told:
                    say(f"Waiting: another round is running ({read_json(home / 'holder.json').get('repo', 'elsewhere')}).", flush=True)
                    told = True
                time.sleep(every)
        try:
            write_json(home / "holder.json", {"repo": str(REPO), "process": os.getpid()})
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


# ---- a part ----
def read_results(xml: Path) -> tuple[dict[str, int], list[str], dict[str, float]]:
    """pytest's results file: the counts, the tests that failed, and each test file's seconds."""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 0}
    failed: list[str] = []
    times: dict[str, float] = {}
    for case in ET.parse(xml).getroot().iter("testcase"):  # noqa: S314 - pytest's own file
        where = re.match(r"(.*?\btest_\w+)", case.get("classname", ""))
        file = (where.group(1).replace(".", "/") + ".py") if where else ""
        times[file] = times.get(file, 0.0) + float(case.get("time", 0))
        skipped = case.find("skipped")
        if case.find("failure") is not None or case.find("error") is not None:
            counts["failed"] += 1
            failed.append(f"{file}::{case.get('name')}")
        elif skipped is not None:
            counts["xfailed" if skipped.get("type") == "pytest.xfail" else "skipped"] += 1
        else:
            counts["passed"] += 1
    return counts, failed, times


def run_part(repo: Path, part: Part, folder: Path, name: str, limit: float = PART_LIMIT) -> Result:
    """One part in a process of its own. It passed only if pytest says so and left its results."""
    xml, log = folder / f"{name}.xml", folder / f"{name}.log"
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--basetemp", str(folder / name), f"--junitxml={xml}",
               *(["-m", "scale"] if part.suite == "scale" else []), *part.files]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", QT_QPA_PLATFORM="offscreen")
    start = time.monotonic()
    why = ""
    with open(log, "wb") as out:
        try:
            code = subprocess.run(command, cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=out,  # noqa: S603 - this Python, a fixed list
                                  stderr=subprocess.STDOUT, timeout=limit, check=False).returncode
        except subprocess.TimeoutExpired:
            code, why = -1, f"stopped: still going after {limit / 60:.0f} minutes"
    took = time.monotonic() - start
    counts, failed, times = {}, [], {}
    try:
        counts, failed, times = read_results(xml)
    except (OSError, ET.ParseError):
        why = why or f"crashed: it left no results (exit code {code})"
    if code != 0 and not failed and not why:
        why = f"pytest ended with exit code {code}"
    ok = code == 0 and not failed and not why
    if ok:
        shutil.rmtree(folder / name, ignore_errors=True)
    return Result(part, ok, took, counts, failed, why, log, times)


def run_parts(repo: Path, parts: list[Part], folder: Path, workers: int, say=print) -> list[Result]:
    """The parts, the longest first, ``workers`` at once; a new one waits while memory is short and others are going."""
    going, lock = [0], threading.Lock()

    def one(i: int, part: Part) -> Result:
        while True:
            with lock:
                if going[0] == 0 or free_gb() >= 2.5:
                    going[0] += 1
                    break
            time.sleep(2)
        try:
            return run_part(repo, part, folder, f"{part.suite}{i:02}")
        finally:
            with lock:
                going[0] -= 1

    results: list[Result] = []
    start = time.monotonic()
    with ThreadPoolExecutor(workers) as pool:
        jobs = [pool.submit(one, i, p) for i, p in enumerate(sorted(parts, key=lambda p: -p.seconds))]
        for job in as_completed(jobs):
            r = job.result()
            results.append(r)
            say(f"[{time.monotonic() - start:4.0f} s] {len(results):2}/{len(parts)} {r.part.suite:5} {r.seconds:4.0f} s  "
                f"{words(r.counts) or 'no results'}{'' if r.ok else '  FAILED'}", flush=True)
    return results


# ---- the round ----
def words(counts: dict[str, int]) -> str:
    return ", ".join(f"{n} {what}" for what, n in counts.items() if n)


def total(results: list[Result]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in results:
        for what, n in r.counts.items():
            out[what] = out.get(what, 0) + n
    return out


def clear_old(home: Path) -> None:
    for old in home.glob("round-*"):
        try:
            if time.time() - old.stat().st_mtime > DAY:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


def run_round(repo: Path, suites: list[str], home: Path, again: bool = False, say=print) -> bool:
    """Run what's asked and hasn't passed on this code already; True when everything has."""
    with only_round(home, say):
        code, start = fingerprint(repo), time.monotonic()
        todo = []
        for suite in suites:
            kept = None if again else passed_before(home, code, suite, time.time())
            if kept:
                say(f"{suite}: this exact code passed at {time.strftime('%H:%M', time.localtime(kept['at']))} ({kept['counts']}); "
                    "not run again (--again runs it).", flush=True)
            else:
                todo.append(suite)
        if not todo:
            return True
        clear_old(home)
        folder = Path(tempfile.mkdtemp(prefix="round-", dir=home))
        times = read_json(home / "times.json")
        found = test_files(repo)
        parts = [p for suite in todo if suite != "scale" for p in share_out(suite, found[suite], times)]
        workers = at_once(free_gb(), os.cpu_count() or 4)
        results: list[Result] = []
        if parts:
            say(f"{sum(len(p.files) for p in parts)} test files in {len(parts)} parts, {workers} at once. Logs: {folder}", flush=True)
            results = run_parts(repo, parts, folder, workers, say)
            for r in results:
                times.update({f: round(s, 1) for f, s in r.times.items() if f})
            write_json(home / "times.json", times)
        if "scale" in todo:
            say("The timing budgets, alone.", flush=True)
            results.append(run_part(repo, Part("scale", ["tests/test_scale.py"]), folder, "scale"))
        same = fingerprint(repo) == code
        say("")
        for suite in todo:
            mine = [r for r in results if r.part.suite == suite]
            good = bool(mine) and all(r.ok for r in mine)
            say(f"{suite}: {'passed' if good else 'FAILED'} ({words(total(mine))})")
            if good and same:
                keep_pass(home, code, suite, words(total(mine)), time.time())
        for r in results:
            if not r.ok:
                say(f"\nFAILED part: {r.why or f'{len(r.failed)} tests'}; its log: {r.log}\n  its files: {' '.join(r.part.files)}")
                for name in r.failed:
                    say(f"  {name}")
        if not same:
            say("\nThe code changed while the tests ran, so this round proves nothing about what's here now: run it again.")
        say(f"\n{(time.monotonic() - start) / 60:.1f} minutes.", flush=True)
        return same and all(r.ok for r in results)


def main(argv: list[str] | None = None) -> int:
    ask = argparse.ArgumentParser(description="Every test, in parts, several at a time.")
    ask.add_argument("--only", choices=("fast", "gui", "scale"), help="one of them alone")
    ask.add_argument("--scale", action="store_true", help="the timing budgets too, after the rest")
    ask.add_argument("--again", action="store_true", help="run even when this exact code has passed already")
    a = ask.parse_args(argv)
    suites = [a.only] if a.only else ["fast", "gui"]
    if a.scale and "scale" not in suites:
        suites.append("scale")
    return 0 if run_round(REPO, suites, HOME, a.again) else 1


if __name__ == "__main__":
    sys.path.insert(0, str(REPO))  # conftest.py, beside this file, imports libra
    raise SystemExit(main())
