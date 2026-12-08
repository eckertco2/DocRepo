"""Copilot CLI, the one program DocRepo starts besides File Explorer and the documents ``opener.py`` opens (release 5.250,
release A of the agent window; the design workspace's ``docs/mods/agent-window-plan.md``, decisions 1115, 1117, 1120 and
1137). No Qt.

This is the only module allowed to start it (``tests/test_hard_rules.py``'s ``ALLOWED``). The program is GitHub Copilot
CLI, the owner's own install: the one Settings names (``copilot_cli``, from release B of the agent window), or ``copilot``
found on PATH, which finds ``copilot.exe`` or the ``copilot.cmd`` an npm install makes. It's started with
``subprocess.Popen``, its arguments a list, never a shell, and with no console window. Its arguments are fixed words, and
an agent's id only once ``check_agent_id`` has passed it (``start`` refuses anything else): the owner's words, the context
and anything captured never go on its command line, only through its standard input (``acp.py``), so a ``.cmd`` file's
command line holds nothing but fixed words.

DocRepo passes none of the CLI's limiting options and none of its blanket allowances (decision 1117): what the agent may
do is the company's settings and the owner's answers. Its environment is inherited as it is: DocRepo reads, passes and
keeps no token, and the CLI's sign-in is its own. Its error output is kept in memory, its last 50 lines, for the agent
window's Details; DocRepo's log keeps the process id, the number of arguments, counts and the exit code only.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

log = logging.getLogger(__name__)

#: The program's name on PATH.
PROGRAM = "copilot"
#: An agent's id, as ``--agent`` takes it: a letter or digit, then letters, digits, dots, underscores and hyphens (a
#: prefixed id's ``--`` included). Nothing a shell or ``cmd.exe`` reads as more than a word.
AGENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
#: The kinds of file DocRepo starts, by their extension: a program, or a batch file (as npm makes).
KINDS = {".exe": "exe", ".cmd": "cmd", ".bat": "cmd"}
#: How long the CLI has to end by itself once its standard input is closed, and again after it's told to end.
END_WAIT = 3.0
#: How long ``copilot --version`` has.
VERSION_WAIT = 10.0
#: How many of the CLI's error lines are kept, in memory only.
STDERR_LINES = 50
#: No console window for the CLI (Windows only; 0 elsewhere, where there's no such flag).
CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: The fixed made-up prompt of ``agent-try``'s fallback step, the one prompt ever put on the command line (decision 1121,
#: step 8): DocRepo's own words, never the owner's.
TRY_PROMPT = "Reply with the single word: ready"
#: Every word DocRepo may put on the CLI's command line, besides an agent's checked id after ``--agent``.
FIXED_WORDS = frozenset({"--acp", "--stdio", "--agent", "--version", "-p", TRY_PROMPT, "-s", "--output-format", "json"})


class NotAnAgentId(ValueError):
    """An agent's id that isn't one ``AGENT_ID`` allows."""


@dataclass(frozen=True)
class Found:
    """The CLI found: its full path, ``kind`` "exe" or "cmd", and where it was found ("Settings" or "PATH")."""

    path: str
    kind: str
    source: str = "PATH"

    def command(self) -> list[str]:
        """What starts it, before its arguments: the program itself."""
        return [self.path]


def kind_of(path: str | Path) -> str | None:
    """"exe" or "cmd" for a file DocRepo can start, by its extension; None for anything else."""
    return KINDS.get(Path(path).suffix.lower())


def resolve(settings: Any = None) -> Found | None:
    """The CLI to start: the path Settings names (``copilot_cli``, a full path; release B adds its row), else ``copilot``
    on PATH. None when the setting names no file DocRepo can start, or nothing is found."""
    setting = str(getattr(settings, "copilot_cli", None) or "").strip().strip('"').strip()
    if setting:
        path = Path(setting)
        kind = kind_of(path)
        return Found(str(path), kind, "Settings") if kind and path.is_absolute() and path.is_file() else None
    found = shutil.which(PROGRAM)
    kind = kind_of(found) if found else None
    return Found(found, kind) if found and kind else None


def check_agent_id(text: str) -> str:
    """An agent's id, unchanged, when ``AGENT_ID`` allows it; raises ``NotAnAgentId`` on anything else."""
    if not isinstance(text, str) or AGENT_ID.fullmatch(text) is None:
        raise NotAnAgentId(f"{text!r} isn't an agent's id: a letter or digit, then letters, digits, '.', '_' and '-'")
    return text


def acp_args(agent: str | None = None) -> list[str]:
    """The arguments for ACP over standard input and output (decision 1119), with ``--agent`` and its checked id when the
    chat has an agent."""
    return ["--acp", "--stdio", *(["--agent", check_agent_id(agent)] if agent else [])]


def fallback_try_args() -> list[str]:
    """``agent-try``'s fallback step (decision 1121, step 8): programmatic mode with its fixed made-up prompt."""
    return ["-p", TRY_PROMPT, "-s", "--output-format", "json"]


def check_args(args: Sequence[str]) -> list[str]:
    """The arguments as a list, when each is one of ``FIXED_WORDS`` or an agent's checked id after ``--agent``; raises
    ValueError on anything else, so nothing but fixed words ever reaches the command line."""
    words = list(args)
    for i, word in enumerate(words):
        if i > 0 and words[i - 1] == "--agent":
            check_agent_id(word)
        elif word not in FIXED_WORDS:
            raise ValueError("Copilot CLI's command line takes DocRepo's fixed words only")
    return words


class Process:
    """A started CLI: its pipes (binary; ``acp.py`` decodes UTF-8), and its error output's last lines, kept by a thread
    of its own in memory only."""

    def __init__(self, popen: subprocess.Popen[bytes]) -> None:
        self._popen = popen
        self._tail: deque[str] = deque(maxlen=STDERR_LINES)
        self._stderr_lines = 0
        self._stderr_thread = threading.Thread(target=self._keep_stderr, name="copilot-stderr", daemon=True)
        self._stderr_thread.start()

    @property
    def stdin(self) -> IO[bytes]:
        assert self._popen.stdin is not None
        return self._popen.stdin

    @property
    def stdout(self) -> IO[bytes]:
        assert self._popen.stdout is not None
        return self._popen.stdout

    @property
    def pid(self) -> int:
        return self._popen.pid

    @property
    def returncode(self) -> int | None:
        return self._popen.returncode

    def poll(self) -> int | None:
        """The exit code once it has ended, else None."""
        return self._popen.poll()

    def wait(self, timeout: float | None = None) -> int | None:
        """Wait for it to end, ``timeout`` seconds at most: its exit code, or None while it runs."""
        try:
            return self._popen.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    def _keep_stderr(self) -> None:
        stream = self._popen.stderr
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, b""):
                self._stderr_lines += 1
                self._tail.append(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
        except (OSError, ValueError):
            pass  # the pipe closed under us as the process ended: nothing more to keep
        finally:
            try:
                stream.close()
            except OSError:
                pass  # closed already

    @property
    def stderr_count(self) -> int:
        """How many lines it has written to its error output so far."""
        return self._stderr_lines

    def stderr_tail(self, n: int = STDERR_LINES) -> list[str]:
        """Its error output's last ``n`` lines (50 at most are kept), for the window's Details. Never logged."""
        lines = list(self._tail)
        return lines[-n:] if n > 0 else []

    def close_stdin(self) -> None:
        """Close its standard input: an ACP agent ends when it's closed, and ``-p`` reads nothing from it."""
        try:
            self.stdin.close()
        except (OSError, ValueError):
            pass  # closed already, or the process has gone

    def end(self) -> int | None:
        """End it (decision 1120): its standard input closed, then told to end, then killed, ``END_WAIT`` seconds apart.
        Returns its exit code (None only if even the kill didn't end it in time). Its output pipes are closed by their
        readers when they reach their end, never here, where a reader may still be waiting on one."""
        if self.poll() is None:
            self.close_stdin()
            if self.wait(END_WAIT) is None:
                self._popen.terminate()
                if self.wait(END_WAIT) is None:
                    self._popen.kill()
                    self.wait(END_WAIT)
        self.close_stdin()
        self._stderr_thread.join(END_WAIT)
        log.info("copilot cli: pid %d ended, exit code %s, %d error lines", self.pid, self.returncode, self._stderr_lines)
        return self.returncode


def start(found: Found, args: Sequence[str], cwd: str | Path | None) -> Process:
    """Start the CLI in ``cwd`` with these arguments (``check_args``: fixed words and a checked agent id only), its three
    pipes binary, no console window and no shell. Raises OSError when Windows can't start it."""
    words = check_args(args)
    popen = subprocess.Popen(  # noqa: S603 - Copilot CLI only (decision 1115): its path and DocRepo's fixed words as a list, no shell
        [*found.command(), *words], cwd=None if cwd is None else str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    log.info("copilot cli: started a .%s with %d arguments, pid %d", found.kind, len(words), popen.pid)
    return Process(popen)


#: A version number in ``--version``'s answer.
VERSION = re.compile(r"\d+\.\d+(?:\.\d+)*(?:[-+][0-9A-Za-z.]+)?")


def version(found: Found) -> str | None:
    """``copilot --version``'s version number, within ``VERSION_WAIT`` seconds; None when it couldn't be started, didn't
    answer in time, failed, or gave no version number."""
    try:
        done = subprocess.run(  # noqa: S603 - Copilot CLI only (decision 1115): its path and --version as a list, no shell
            [*found.command(), *check_args(["--version"])], stdin=subprocess.DEVNULL, capture_output=True,
            timeout=VERSION_WAIT, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        log.info("copilot cli: --version failed (%s)", type(e).__name__)
        return None
    if done.returncode != 0:
        log.info("copilot cli: --version ended with exit code %d", done.returncode)
        return None
    m = VERSION.search(done.stdout.decode("utf-8", errors="replace"))
    return m.group(0) if m else None
