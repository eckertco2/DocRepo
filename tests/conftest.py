"""Shared test fixtures. Every test runs away from the real %LOCALAPPDATA%, data root and OneDrive.

``tests/fixtures`` holds the browse tool mockup's ``examples.md`` and ``test-vectors.md``:
the expected results for the made-up sample data in ``docrepo/sample``.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from docrepo import db
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TESTS = Path(__file__).resolve().parent
#: Each run's temporary folders go in a folder of its own here (release 5.88), so two runs at once don't clear each other's.
TEMP_ROOT = TESTS.parent / ".pytest_tmp"
#: The imports that mark a test module as one that uses Qt.
GUI_IMPORTS = ("docrepo.ui", "PySide6")


def is_gui_module(path: Path) -> bool:
    """True when a test module uses Qt: it imports docrepo.ui or PySide6 (anywhere in it, read from its syntax tree, so
    a sample in a string doesn't count), or sets QT_QPA_PLATFORM."""
    import ast

    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
    except (OSError, SyntaxError):
        return False
    if "QT_QPA_PLATFORM" in text:
        return True
    for node in ast.walk(tree):
        names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names] if isinstance(node, ast.ImportFrom)
                 else [])
        if any(n == g or n.startswith(g + ".") for n in names for g in GUI_IMPORTS):
            return True
    return False


def _without_gui(config: pytest.Config) -> bool:
    """True when the run asks for no Qt tests (``-m "not gui"``), so their modules needn't even be imported."""
    return " ".join((config.option.markexpr or "").split()) == "not gui"


def pytest_configure(config: pytest.Config) -> None:
    """A temporary folder per run, ``.pytest_tmp\\run-<process id>``, unless ``--basetemp`` names one. Runs' folders
    older than a day are cleared, as pytest's own numbered folders are."""
    if config.option.basetemp:
        return
    import os
    import shutil
    import time

    TEMP_ROOT.mkdir(exist_ok=True)
    for old in TEMP_ROOT.glob("run-*"):
        try:
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    config.option.basetemp = str(TEMP_ROOT / f"run-{os.getpid()}")


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """With ``-m "not gui"``, a module that uses Qt isn't collected, so Qt is never imported and the run is quick."""
    if collection_path.suffix == ".py" and collection_path.name.startswith("test_") and _without_gui(config):
        return True if is_gui_module(collection_path) else None
    return None


def asks_for_scale(markexpr: str, args: list[str]) -> bool:
    """True when a run asks for the scale tests (release 5.126, decision 471): its ``-m`` names ``scale``, or it names
    ``test_scale.py``. They take minutes, so the default and the fast runs leave them out."""
    return bool(re.search(r"\bscale\b", markexpr or "")) or any("test_scale" in str(a) for a in args)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark each test in a module that uses Qt as ``gui``, and leave out the ``scale`` tests unless the run asks for them."""
    seen: dict[Path, bool] = {}
    for item in items:
        path = Path(str(item.fspath))
        if path not in seen:
            seen[path] = is_gui_module(path)
        if seen[path]:
            item.add_marker(pytest.mark.gui)
    if not asks_for_scale(config.option.markexpr, config.args):
        dropped = [item for item in items if item.get_closest_marker("scale")]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = [item for item in items if not item.get_closest_marker("scale")]


def example_block(name: str) -> str:
    """One file's text from examples.md, such as "Tasks/T000008/Task.md", as DocRepo writes it (ending in a newline)."""
    text = (FIXTURES / "examples.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(name)}\n\n[^\n]*\n\n```\w+\n(.*?)\n```", text, re.S | re.M)
    assert m, f"no example called {name}"
    return m.group(1) + "\n"


def vector_lines(first_heading: str, end_heading: str) -> list[str]:
    """The headings, table rows and bullet lines of test-vectors.md from one heading up to another."""
    text = (FIXTURES / "test-vectors.md").read_text(encoding="utf-8")
    part = text[text.index(f"## {first_heading}"):text.index(f"## {end_heading}")]
    return table_lines(part)


def table_lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith(("|", "- ", "## "))]


@pytest.fixture
def sample_conn() -> Iterator[sqlite3.Connection]:
    """An in-memory docs.db holding the sample data."""
    conn = db.connect_memory()
    load_sample(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    for name in ("DOCREPO_DATA_ROOT", "OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def verify_model_carry(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every Model built from a carry (release 5.302, decision 1484) also reads docs.db whole and must equal it, order
    included, so the whole suite checks the carry on every read it makes. Not in the scale run, which times the reads."""
    from docrepo.model import VERIFY_SWITCH

    if request.node.get_closest_marker("scale") is None:
        monkeypatch.setenv(VERIFY_SWITCH, "1")
    else:
        monkeypatch.delenv(VERIFY_SWITCH, raising=False)


@pytest.fixture(autouse=True)
def no_outlook_calendar(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today's meetings (release 5.127), the week's (release 5.272) and another day's (release 5.328) read as if Outlook weren't
    open, so no test asks the computer's own Outlook, and Today draws the same everywhere. ``tests/test_meetings.py`` and
    the windows' tests stand in for a calendar of their own."""
    from docrepo import outlook

    def closed(day, days=1):
        raise outlook.CalendarProblem("closed", "Outlook isn't open.", "finding Outlook", "not running in the tests")

    monkeypatch.setattr(outlook, "todays_appointments", closed)
    monkeypatch.setattr(outlook, "upcoming_appointments", closed)
    monkeypatch.setattr(outlook, "day_appointments", closed)


@pytest.fixture(autouse=True)
def no_system_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole computer's idle time (release 5.304) reads as no answer, so a test's made clock decides what's idle and the
    machine's real keyboard never does. ``tests/test_background.py`` stands in for Windows' reader."""
    from docrepo import system_idle

    monkeypatch.setattr(system_idle, "seconds", lambda: None)


@pytest.fixture(autouse=True)
def no_copilot_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Copilot CLI isn't found (release 5.250), so no test ever starts the computer's own and nothing reaches the network.
    The tests that drive one start ``tests/fake_copilot.py``, the stand-in, in its place (``tests/test_acp.py``)."""
    from docrepo import copilot_cli

    monkeypatch.setattr(copilot_cli, "resolve", lambda settings=None: None)


@pytest.fixture(autouse=True)
def off_today_answered(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Off Today's window (release 5.342) answered as it would open, so a test that takes a project off Today never waits for
    one: off Today with no Reminder and nothing else changed, as before it had a window. ``tests/test_off_today_ui.py`` stands
    in for ``run_dialog``, so it answers for itself. For every test marked ``gui``, so one that first imports Qt inside itself
    too. Any other test that comes to the window without Qt loaded yet, through a module that doesn't name it, fails there as
    it can't be imported, rather than waiting on it; the fast run still never imports Qt."""
    if request.node.get_closest_marker("gui") is None and "PySide6.QtWidgets" not in sys.modules:
        monkeypatch.setitem(sys.modules, "docrepo.ui.off_today", None)
        return
    from docrepo.ui.off_today import OffTodayDialog

    def answered(dialog) -> int:
        dialog._finish(False)
        return dialog.result()

    monkeypatch.setattr(OffTodayDialog, "exec", answered)


@pytest.fixture(autouse=True)
def close_log_file():
    """Detach DocRepo's log file after each test, so it doesn't stay open."""
    yield
    root = logging.getLogger()
    for handler in [h for h in root.handlers if h.get_name() == "docrepo-file"]:
        root.removeHandler(handler)
        handler.close()


def _windows() -> list:
    """Every window there is now; none where Qt was never imported (the fast run)."""
    if "PySide6.QtWidgets" not in sys.modules:
        return []
    from PySide6.QtWidgets import QApplication

    return QApplication.topLevelWidgets() if QApplication.instance() is not None else []


@pytest.fixture(autouse=True)
def windows_let_go():
    """After each test, the windows it opened freed (release 5.326, decision 1607). ``deleteLater`` waits for an event loop
    the tests never go back to, so every window of every test stayed until the process ended: gigabytes, and few processes
    at once. First what the windows put off (``QTimer.singleShot(0, ...)``) is run while they're still there. A window
    that was open before the test (a module's fixture's) is left alone: this fixture is set up after those."""
    before = _windows()
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    if QApplication.instance() is None:
        return
    for _ in range(3):  # one put-off call may put off another
        QApplication.processEvents()
    opened = [w for w in _windows() if w not in before and w.parent() is None]
    # A pinned window shows its capture window's own document, so it goes first: it would be left reading freed memory.
    for pins in (True, False):
        for w in opened:
            if shiboken6.isValid(w) and (type(w).__name__ == "PinWindow") is pins:
                w.deleteLater()
                if pins:
                    QCoreApplication.sendPostedEvents(w, QEvent.Type.DeferredDelete.value)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@pytest.fixture(autouse=True)
def no_keys_held():
    """After each test that used Qt, no modifier key held (release 5.236). ``QTest.keyClick`` with Shift leaves Qt's
    offscreen keyboard state saying Shift is held, and ``task_open.shift_held`` reads it, so a later file's double-click
    opened its task the other way. One bare key release, with no modifier, clears it. The fast run never imports Qt, so
    there's nothing to do there."""
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    if QApplication.instance() is None or QGuiApplication.queryKeyboardModifiers() == Qt.KeyboardModifier.NoModifier:
        return
    target = QWidget()
    QTest.keyRelease(target, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
    target.deleteLater()


@pytest.fixture(autouse=True)
def format_bar_off():
    """After each test, Show the format bar off again (release 5.282): it's one switch for every window, so a test that
    turns it on and stops partway would leave the fixed bars on for the files after it. Only where Qt's been imported."""
    yield
    bar = sys.modules.get("docrepo.ui.selection_bar")
    if bar is not None and bar.fixed_bars():
        bar.set_fixed_bars(False)


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    root = tmp_path / "DocRepoData"
    root.mkdir()
    return root


@pytest.fixture
def fs(data_root: Path) -> SafeFS:
    return SafeFS([data_root])


@pytest.fixture
def sample_root(data_root: Path, fs: SafeFS) -> Iterator[tuple[sqlite3.Connection, Path, SafeFS]]:
    """A data root holding the sample data with its files (capture.md, extracted.txt), its calendar and its search index."""
    from datetime import date

    from docrepo import capacity, prompts, search
    from docrepo.config import Settings
    from docrepo.sample import write_sample_files

    conn = db.connect(fs, data_root)
    load_sample(conn)
    write_sample_files(conn, data_root, fs)
    capacity.rebuild_all(conn, date(2026, 10, 8), Settings(me="P001"))
    prompts.write_defaults(fs, data_root)
    search.rebuild(conn, data_root)
    yield conn, data_root, fs
    conn.close()
