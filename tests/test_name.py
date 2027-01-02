"""The app is Libra (release 5.346, decisions 1755 to 1766): its old name is nowhere in the package, the tests or the files
beside them, but for the strings below, each for its reason. ``CHANGELOG.md`` and ``PROGRESS.md`` are history, left as they
were written, and so are the data roots of older releases in ``tests/fixtures/roots``."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OLD = re.compile("doc" + "repo", re.I)

#: Files about the old name, whole, and why.
ABOUT_IT = {
    "libra/formats.py": "holds the old name, so what was stored under it can be read",
    "tests/test_formats.py": "reads what was stored under the old name",
    "tests/test_name.py": "this list",
}
#: The strings that keep it: the file, the string, how often, and why.
KEPT = (
    ("libra/quick.py", 'CREATOR = "DocRepo"', 1, "stored in docs.db: the creator Quick tasks is known by"),
    ("libra/db.py", "created_by = 'DocRepo'", 2, "stored in docs.db: the same creator, in the upgrades to schemas 30 and 32"),
    ("libra/sent_watch.py", 'BY_APP = "docrepo"', 1, "stored in docs.db: how a draft Log progress sent is marked"),
    ("libra/ui/app_icon.py", "that DocRepo had since release 5.57", 1, "about the past"),
    ("tests/run_all.py", '/ "docrepo-tests"', 1, "the lock shared with worktrees that aren't renamed yet"),
)
TEXT = {".py", ".md", ".json", ".jsonc", ".ini", ".toml", ".txt", ".svg", ".css", ".html", ".csv", ".vtt", ".xml", ".eml"}


def files() -> list[Path]:
    """The package's and the tests' text files, and the repo's own that say what the app is."""
    found = [p for top in ("libra", "tests", ".github") for p in sorted((REPO / top).rglob("*"))
             if p.suffix in TEXT and p.is_file() and not {"__pycache__", "roots"} & set(p.relative_to(REPO).parts)]
    return [*found, *(REPO / name for name in ("README.md", "CLAUDE.md", "pytest.ini", "requirements.txt"))]


def test_the_old_name_is_only_where_its_kept():
    found = []
    for path in files():
        at = path.relative_to(REPO).as_posix()
        if at in ABOUT_IT:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for where, kept, times, _why in KEPT:
            if at == where:
                assert text.count(kept) == times, f"{at} no longer has {kept!r} {times} times: bring KEPT up to date"
                text = text.replace(kept, "")
        found += [f"{at}:{text[:m.start()].count(chr(10)) + 1}" for m in OLD.finditer(text)]
        if OLD.search(at):
            found.append(at)
    assert found == [], "The app's old name: say Libra, or add the string to KEPT with its reason"


def test_every_kept_string_is_in_a_file_thats_read():
    here = {p.relative_to(REPO).as_posix() for p in files()}
    assert {where for where, *_ in KEPT} | set(ABOUT_IT) <= here
