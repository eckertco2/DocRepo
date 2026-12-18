"""The hard rules on files and programs (release 5.87, the review of 2026-11-06, F7): every write, copy, move, new folder
and delete goes through ``safe_fs.py``, and only ``opener.py`` starts another program, with one exception since release 5.250:
``copilot_cli.py`` starts Copilot CLI (the agent window plan's decisions 1115 and 1137). The scan reads each module's syntax
tree, as ``test_no_network.py`` does for networking modules, so the rule holds by test and not by inspection."""
from __future__ import annotations

import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "docrepo"

#: The modules that may write or launch on their own, and why.
ALLOWED = {
    "safe_fs.py": "the guarded writes themselves",
    "log_setup.py": "the log handler writes its own file, at a path from checked_path",
    "backup.py": "SQLite's backup API writes into the backup folder, at a path from checked_path",
    "opener.py": "Windows' open and File Explorer, for the allow-list only",
    "copilot_cli.py": "Copilot CLI only, its command and fixed words as a list, no shell (decision 1115)",
}
#: What the scan's failure says.
RULE = "write through SafeFS, and start programs only in opener.py and copilot_cli.py"
#: Modules any use of which is a write or a launch.
BANNED_MODULES = ("shutil", "subprocess")
#: Functions of ``os`` that write, delete or launch.
BANNED_OS = ("remove", "unlink", "rmdir", "removedirs", "rename", "renames", "replace", "makedirs", "mkdir", "system",
             "startfile", "popen", "spawnl", "spawnv", "execv", "execl", "truncate", "link", "symlink")
#: Methods of ``Path`` that write whatever their arguments (SafeFS has none of these names).
PATH_ALWAYS = ("touch", "mkdir", "unlink", "rmdir", "write_bytes", "symlink_to", "hardlink_to")
#: Methods of ``Path`` whose name SafeFS or ``str`` shares, told apart by how many arguments they take: Path's
#: ``write_text(data)``, ``rename(target)`` and ``replace(target)`` take one; SafeFS's ``write_text(path, text)`` and
#: ``replace(src, dst)`` take two, ``str.replace`` two or three, and ``date.replace(day=1)`` none.
PATH_ONE_ARG = ("write_text", "rename", "replace")
#: An ``open`` mode that writes: Python's mode letters only, with one that writes.
WRITE_MODE = re.compile(r"[rwxabt+]{1,3}")


def _is_write_mode(node: ast.AST | None) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, str) and WRITE_MODE.fullmatch(node.value) is not None
            and bool(set("wax+") & set(node.value)))


def _mode_of(call: ast.Call, position: int) -> ast.AST | None:
    """The mode argument of an ``open`` call: positional at ``position``, or ``mode=``."""
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == "mode"), None)


def banned_uses(source: str) -> list[str]:
    """The writes and launches that ``source`` makes, each as ``line: what``."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            found += [f"{line}: import {a.name}" for a in node.names if a.name.split(".")[0] in BANNED_MODULES]
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in BANNED_MODULES:
                found.append(f"{line}: from {node.module} import")
            elif node.module == "os":
                found += [f"{line}: from os import {a.name}" for a in node.names if a.name in BANNED_OS]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in BANNED_MODULES:
                found.append(f"{line}: {node.value.id}.{node.attr}")
            elif node.value.id == "os" and node.attr in BANNED_OS:
                found.append(f"{line}: os.{node.attr}")
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id == "open" and _is_write_mode(_mode_of(node, 1)):
            found.append(f"{line}: open(..., write mode)")
        elif isinstance(f, ast.Attribute):
            if f.attr == "open" and _is_write_mode(_mode_of(node, 0)):
                found.append(f"{line}: .open(write mode)")
            elif f.attr in PATH_ALWAYS:
                found.append(f"{line}: .{f.attr}()")
            elif (f.attr in PATH_ONE_ARG and len(node.args) == 1 and not node.keywords
                  and not (isinstance(f.value, ast.Name) and f.value.id == "dataclasses")):  # dataclasses.replace(obj) copies
                found.append(f"{line}: .{f.attr}(one argument)")
            elif f.attr == "write_text" and len(node.args) == 1:  # Path.write_text(data, encoding=...)
                found.append(f"{line}: .write_text(one argument)")
    return found


def test_only_the_allowed_modules_write_or_launch():
    files = sorted(PACKAGE.rglob("*.py"))
    assert files, "found no source files to scan"
    problems = {}
    for f in files:
        rel = f.relative_to(PACKAGE).as_posix()
        if rel in ALLOWED:
            continue
        uses = banned_uses(f.read_text(encoding="utf-8"))
        if uses:
            problems[rel] = uses
    assert problems == {}, RULE


def test_the_allowed_modules_are_there():
    """An allowed module that's gone or renamed would leave its entry checking nothing."""
    assert all((PACKAGE / name).exists() for name in ALLOWED)


def test_the_scan_catches_writes_and_launches():
    sample = (
        "import shutil\n"
        "import subprocess as sp\n"
        "from os import remove\n"
        "import os\n"
        "from pathlib import Path\n"
        "shutil.copy('a', 'b')\n"
        "os.startfile('a.pdf')\n"
        "(starter or os.startfile)('a.pdf')\n"
        "os.makedirs('x')\n"
        "open('a.txt', 'w')\n"
        "open('a.txt', mode='ab')\n"
        "Path('a').open('w')\n"
        "Path('a').write_text('words', encoding='utf-8')\n"
        "Path('a').write_bytes(b'x')\n"
        "Path('a').mkdir(parents=True)\n"
        "Path('a').touch()\n"
        "Path('a').unlink()\n"
        "Path('a').rename('b')\n"
        "Path('a').replace(Path('b'))\n"
    )
    found = banned_uses(sample)
    for what in ("import shutil", "import subprocess", "from os import remove", "shutil.copy", "os.startfile", "os.makedirs",
                 "open(..., write mode)", ".open(write mode)", ".write_text(one argument)", ".write_bytes()", ".mkdir()",
                 ".touch()", ".unlink()", ".rename(one argument)", ".replace(one argument)"):
        assert any(f.endswith(what) for f in found), what
    assert sum(f.endswith("os.startfile") for f in found) == 2  # called, or only named


def test_the_scan_allows_reads_and_safe_fs():
    sample = (
        "import os\n"
        "from datetime import date\n"
        "open('a.txt')\n"
        "open('a.txt', 'rb')\n"
        "open('a.txt', encoding='utf-8')\n"
        "fs.write_text(path, 'words')\n"
        "fs.replace(tmp, slot)\n"
        "fs.makedirs(folder)\n"
        "'a-b'.replace('-', ' ')\n"
        "date.today().replace(day=1)\n"
        "os.path.join('a', 'b')\n"
        "os.name\n"
        "buffer.open(mode_flag)\n"
        "panel.open('start')\n"
        "dataclasses.replace(settings)\n"
    )
    assert banned_uses(sample) == []


def test_a_shutil_copy_in_another_module_fails_the_scan():
    """The review's acceptance check: adding a copy anywhere but the allowed modules is caught."""
    source = (PACKAGE / "captures.py").read_text(encoding="utf-8")
    assert banned_uses(source) == []
    assert banned_uses(source + "\nimport shutil\nshutil.copy('a', 'b')\n")


def test_a_subprocess_in_another_module_still_fails_the_scan():
    """Release 5.250 allows ``subprocess`` in ``copilot_cli.py`` alone: anywhere else it's still caught."""
    assert "copilot_cli.py" in ALLOWED and "agent_try.py" not in ALLOWED and "acp.py" not in ALLOWED
    for name in ("acp.py", "agent_try.py", "cli.py"):
        source = (PACKAGE / name).read_text(encoding="utf-8")
        assert banned_uses(source) == [], name
        found = banned_uses(source + "\nimport subprocess\nsubprocess.Popen(['copilot', '--acp'])\n")
        assert any(f.endswith("import subprocess") for f in found) and any(f.endswith("subprocess.Popen") for f in found), name


def test_copilot_cli_starts_a_program_as_allowed_and_the_rule_names_it():
    """``copilot_cli.py`` does start a program (so its entry checks something), and the failure names both modules."""
    assert banned_uses((PACKAGE / "copilot_cli.py").read_text(encoding="utf-8"))
    assert "opener.py and copilot_cli.py" in RULE


def startfile_uses(tree: ast.AST) -> list[int]:
    """The lines where ``tree`` reaches Windows' "open" in any spelling: ``os.startfile``, ``o.startfile`` after ``import os
    as o``, ``from os import startfile`` and a bare ``startfile``, or ``getattr(os, "startfile")``."""
    found = []
    for node in ast.walk(tree):
        if ((isinstance(node, ast.Attribute) and node.attr == "startfile")
                or (isinstance(node, ast.Name) and node.id == "startfile")
                or (isinstance(node, ast.ImportFrom) and any(a.name == "startfile" for a in node.names))
                or (isinstance(node, ast.Constant) and node.value == "startfile")):
            found.append(getattr(node, "lineno", 0))
    return found


def test_startfile_is_caught_in_any_spelling_and_only_opener_uses_it():
    """Release 5.287's review: Windows' "open" is reached only in ``opener.py``, however it's written."""
    for source in ("import os\nos.startfile('a')\n", "from os import startfile\n", "from os import startfile as s\ns('a')\n",
                   "import os as o\no.startfile('a')\n", "import os\ngetattr(os, 'startfile')('a')\n",
                   "def f(startfile):\n    startfile('a')\n"):
        assert startfile_uses(ast.parse(source)), source
    assert not startfile_uses(ast.parse('"""Opens through os.startfile, in opener.py only."""\nimport os\nos.getcwd()\n'))
    users = {f.name for f in PACKAGE.rglob("*.py") if startfile_uses(ast.parse(f.read_text(encoding="utf-8")))}
    assert users == {"opener.py"}, users


def test_windows_open_is_reached_only_through_the_opens_the_rules_name():
    """The hard rules' Open bullet names each function of ``opener.py`` that hands something to Windows' "open"
    (``os.startfile``): a document on the allow-list, a checked web link, the wheels' config, and since release 5.287
    (decision 1261) Open in VS Code's workspace, DocRepo's own generated file, named only by ``agent_files.workspace_file``: the
    data root's ``DocRepo.code-workspace`` since release 5.288 (decision 1406)."""
    tree = ast.parse((PACKAGE / "opener.py").read_text(encoding="utf-8"))
    starting = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) and startfile_uses(fn)}
    assert starting == {"start", "start_link", "start_own_file", "start_workspace"}
    rules = (PACKAGE.parent / ".github" / "copilot-instructions.md").read_text(encoding="utf-8")
    for name in starting:
        assert f"`opener.{name}`" in rules, name
    assert "`DocRepo.code-workspace`" in rules and "`agent_files.workspace_file`" in rules
    workspace = next(fn for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) and fn.name == "start_workspace")
    assert "agent_files.workspace_file(data_root)" in ast.unparse(workspace)
