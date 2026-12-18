"""``python -m docrepo agent-try`` (release 5.250, release A of the agent window; the design workspace's
``docs/mods/agent-window-plan.md``, decisions 1121 and 1122). No Qt.

Run by hand on the corporate computer, as ``calendar-try`` is (release 5.224), before the agent window is built: it
starts Copilot CLI the way the window will (``copilot_cli``, ``acp``), with fixed made-up prompts only, and reports what
only that computer can show: whether the CLI speaks ACP there, how quickly, whether it asks before writing a file,
whether ``--agent`` is honoured, whether a session can be loaded or resumed, and what programmatic mode answers. Its
numbers decide how release B is built (decision 1122), so it's never asked again.

Since release 5.288 (MW4, one VS Code window for every agent; the design workspace's ``docs/mods/one-window-plan.md``,
decision 1406) it works at the data root, where every agent is: it writes the data root's agent files first, as DocRepo's
start and ``kb meeting`` do (``agent_files.write``), so the meeting agents are there for step 6, and retires the agent's
folder's old ones (``agent_pack.retire_old_files``). Until then it worked in the agent's folder, ``System\\Agent``, whose
fixed files it wrote first. Each of the nine steps has
``STEP_SECONDS``, and the CLI is started again for each and ended after it. The report holds counts, times, names of
kinds, option names as the CLI words them, and versions: never a reply's text, a path, a person's name or a token. What
the CLI says is scrubbed before it's kept (``plain``). DocRepo deletes nothing: a file Copilot writes in step 5 stays.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from docrepo import __version__, acp, agent_files, agent_pack, copilot_cli
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: How long each step has.
STEP_SECONDS = 60.0
#: Step 4's prompt: fixed made-up words.
TURN_PROMPT = copilot_cli.TRY_PROMPT
#: Step 5's prompt: a file to write, which Copilot should ask about first.
WRITE_PROMPT = "Create a file named docrepo-try.txt in the folder try, containing the word test."
#: The file step 5 asks for, in the folder the CLI starts in: the data root since release 5.288.
TRY_FILE = Path("try") / "docrepo-try.txt"
#: Step 6's agents: one of the meeting agents (release 5.234), and one that's nowhere.
KNOWN_AGENT = "meeting-normalize"
UNKNOWN_AGENT = "docrepo-no-such-agent"
#: How long a cancelled turn has to end.
CANCEL_WAIT = 5.0

#: What ``plain`` takes out of what the CLI says, after ``diagnose.scrub``'s names: web addresses, paths of every kind,
#: and GitHub's tokens.
_ADDRESS = re.compile(r"https?://\S+|www\.\S+", re.I)
_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'<>|]*|%USERPROFILE%[^\s\"'<>|]*|\\\\[^\s\"'<>|]+"
                   r"|(?:~|\.{1,2})?(?:[\\/][\w.$-]+){2,}[\\/]?")
_TOKEN = re.compile(r"\b(?:gh[opsur]_|github_pat_)\w+")


def plain(value: Any, limit: int = 120) -> str:
    """What the CLI said, fit for the report: one line, the names ``diagnose.scrub`` takes out (the user's, the
    computer's, the domain's, an email address), then every web address, path and GitHub token replaced, cut to
    ``limit`` characters."""
    from docrepo.diagnose import scrub

    text = scrub(" ".join(str(value).split()), None)
    text = _ADDRESS.sub(lambda m: "<address>" + ("#" + m.group(0).split("#", 1)[1] if "#" in m.group(0) else ""), text)
    text = _TOKEN.sub("<token>", _PATH.sub("<path>", text))
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _word(value: Any) -> str:
    """A name the CLI gives (a kind, an id, an option's name, a version), as ``plain`` keeps it, at most 60 characters."""
    return plain(value, 60) or "(blank)"


def _counts(names: Counter[str]) -> str:
    return ", ".join(f"{_word(name)} {n}" for name, n in sorted(names.items())) or "none"


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _yes(value: Any) -> str:
    return "yes" if value else "no"


def how_it_failed(error: BaseException, seconds: float = STEP_SECONDS) -> str:
    """A failure in words for the report: no answer in time, the CLI ending first, its error's code and words, or
    Windows refusing to start it."""
    if isinstance(error, TimeoutError):
        return f"no answer within {seconds:g} s"
    if isinstance(error, acp.AcpError):
        if error.code == acp.CLOSED:
            return f"{plain(error.message)}, before answering"
        return f"error {error.code}: {plain(error.message)}"
    if isinstance(error, OSError):
        return f"Windows couldn't start it ({type(error).__name__})"
    return f"failed ({type(error).__name__})"


@dataclass
class Started:
    """One start of the CLI for a step: its process, its ACP client, and what came while it ran."""

    process: copilot_cli.Process
    client: acp.Client
    deadline: float
    updates: list[acp.Update] = field(default_factory=list)
    permissions: list[acp.PermissionRequest] = field(default_factory=list)
    first_words: float | None = None

    def left(self) -> float:
        """The step's seconds left, a tenth at least."""
        return max(0.1, self.deadline - perf_counter())


@dataclass
class Tried:
    """What the steps found, carried from one to the next. ``session`` is step 4's, for step 7, and never reported."""

    settings: Any
    folder: Path
    step_seconds: float = STEP_SECONDS
    found: copilot_cli.Found | None = None
    init: acp.Initialized | None = None
    session: str = ""
    stderr: list[tuple[str, int]] = field(default_factory=list)
    bad_lines: int = 0


@contextmanager
def started(tried: Tried, args: list[str], label: str) -> Iterator[Started]:
    """Start the CLI in the data root for one step, and end it after: its error output's line count kept under
    ``label`` for step 9. Every permission it asks for is answered by ``answer_with_reject``. Raises OSError when it
    can't be started."""
    assert tried.found is not None
    process = copilot_cli.start(tried.found, args, tried.folder)
    holder: list[Started] = []

    def on_update(update: acp.Update) -> None:
        if not holder:  # nothing is asked of the CLI before the step has its record
            return
        run = holder[0]
        run.updates.append(update)
        if isinstance(update, acp.MessageChunk) and run.first_words is None:
            run.first_words = perf_counter()

    def permission(request: acp.PermissionRequest) -> None:
        if holder:
            holder[0].permissions.append(request)
            answer_with_reject(holder[0], request)

    client = acp.Client(process, on_update, permission)
    holder.append(Started(process, client, perf_counter() + tried.step_seconds))
    try:
        yield holder[0]
    finally:
        client.close()
        client.wait_closed(copilot_cli.END_WAIT)
        tried.stderr.append((label, process.stderr_count))
        tried.bad_lines += client.bad_lines


def answer_with_reject(run: Started, request: acp.PermissionRequest) -> None:
    """Answer a permission ``reject_once`` when it's offered; else cancel the turn, which answers it as cancelled."""
    reject = next((o for o in request.options if o.kind == "reject_once"), None)
    if reject is not None:
        run.client.answer_permission(request.id, reject.id)
    else:
        run.client.cancel(request.session)


def _initialize(run: Started) -> tuple[acp.Initialized, float]:
    t = perf_counter()
    init = run.client.initialize(__version__, timeout=run.left())
    return init, perf_counter() - t


def _session(run: Started, folder: Path) -> tuple[acp.Session, float]:
    t = perf_counter()
    session = run.client.new_session(folder, timeout=run.left())
    return session, perf_counter() - t


@dataclass(frozen=True)
class Turn:
    """A prompt's end: its ``stopReason`` (None when none came), the seconds it took, and whether the step's time ran
    out first, so DocRepo cancelled it."""

    stop: str | None
    took: float
    timed_out: bool

    def lines(self, seconds: float) -> list[str]:
        if not self.timed_out:
            return [f"- The end after {_ms(self.took)} ms", f"- stopReason: {_word(self.stop)}"]
        then = f"then it ended: {_word(self.stop)}" if self.stop is not None else "and it didn't end even then"
        return [f"- No end within {seconds:g} s: DocRepo cancelled the turn, {then}"]


def _turn(run: Started, session: str, words: str) -> Turn:
    """Send a prompt and wait for its end within the step. A turn not ended in time is cancelled, and given
    ``CANCEL_WAIT`` seconds more."""
    t = perf_counter()
    stop: Future[str] = run.client.prompt(session, [acp.text_block(words)])
    try:
        return Turn(stop.result(run.left()), perf_counter() - t, False)
    except TimeoutError:
        run.client.cancel(session)
        try:
            return Turn(stop.result(CANCEL_WAIT), perf_counter() - t, True)
        except TimeoutError:
            return Turn(None, perf_counter() - t, True)


# ---- the steps ----
def step_program(tried: Tried) -> list[str]:
    """1. The program: found or not, an .exe or a .cmd, and ``copilot --version``'s version."""
    tried.found = copilot_cli.resolve(tried.settings)
    lines = ["## 1. The program", ""]
    if tried.found is None:
        return lines + ["- Not found: Settings names no Copilot CLI, and copilot isn't on PATH", ""]
    lines.append(f"- Found: a .{tried.found.kind}, from {tried.found.source}")
    v = copilot_cli.version(tried.found)
    lines.append(f"- Version: {_word(v)}" if v else "- Version: copilot --version gave none")
    return lines + [""]


def step_initialize(tried: Tried) -> list[str]:
    """2. Initialize: the time, the protocol version back, the agent's name and version, and its capabilities."""
    lines = ["## 2. Initialize", ""]
    try:
        with started(tried, copilot_cli.acp_args(), "step 2") as run:
            init, took = _initialize(run)
    except (acp.AcpError, TimeoutError, OSError) as e:
        return lines + [f"- Failed: {how_it_failed(e, tried.step_seconds)}", ""]
    tried.init = init
    caps = init.capabilities
    prompts = caps.get("promptCapabilities") if isinstance(caps.get("promptCapabilities"), dict) else {}
    sessions = caps.get("sessionCapabilities") if isinstance(caps.get("sessionCapabilities"), dict) else {}
    lines += [f"- Answered in {_ms(took)} ms: protocol version {_word(init.protocol_version)}",
              f"- The agent: {_word(init.agent_name)} {_word(init.agent_version)}",
              f"- loadSession: {_yes(caps.get('loadSession'))}",
              "- promptCapabilities: " + (", ".join(f"{_word(k)} {_yes(v)}" for k, v in sorted(prompts.items())) or "none"),
              "- sessionCapabilities: " + (", ".join(_word(k) for k in sorted(sessions)) or "none"),
              f"- authMethods: {len(init.auth_methods)}", ""]
    return lines


def _session_lines(session: acp.Session) -> list[str]:
    return [f"- Modes: {', '.join(_word(m) for m in session.modes) or 'none'}",
            f"- Config options: {_yes(session.config_options)}",
            f"- Its answer's keys: {', '.join(_word(k) for k in sorted(session.raw)) or 'none'}"]


def step_session(tried: Tried) -> list[str]:
    """3. A session: ``session/new`` in the data root: the time, the modes' ids, whether config options came."""
    lines = ["## 3. A session", ""]
    try:
        with started(tried, copilot_cli.acp_args(), "step 3") as run:
            _init, init_took = _initialize(run)
            session, took = _session(run, tried.folder)
    except (acp.AcpError, TimeoutError, OSError) as e:
        return lines + [f"- Failed: {how_it_failed(e, tried.step_seconds)}", ""]
    return lines + [f"- Made in {_ms(took)} ms, after initialize's {_ms(init_took)} ms", *_session_lines(session), ""]


def step_turn(tried: Tried) -> list[str]:
    """4. A turn: the fixed prompt, the time to the first words and to the end, the ``stopReason``, each update's kind
    with its count, and whether the reply was "ready". The reply's text isn't kept."""
    lines = ["## 4. A turn", ""]
    try:
        with started(tried, copilot_cli.acp_args(), "step 4") as run:
            _initialize(run)
            session, _took = _session(run, tried.folder)
            sent = perf_counter()
            turn = _turn(run, session.id, TURN_PROMPT)
            updates = list(run.updates)
            first = run.first_words
    except (acp.AcpError, TimeoutError, OSError) as e:
        return lines + [f"- Failed: {how_it_failed(e, tried.step_seconds)}", ""]
    if turn.stop is not None and not turn.timed_out:
        tried.session = session.id
    reply = "".join(u.text for u in updates if isinstance(u, acp.MessageChunk))
    ready = reply.strip().strip(".!\"'`*").strip().lower() == "ready"
    lines += [f"- The first words after {_ms(first - sent)} ms" if first is not None else "- No words came",
              *turn.lines(tried.step_seconds),
              f"- Updates: {_counts(Counter(u.kind for u in updates))}",
              f"- The reply was \"ready\": {_yes(ready)}", ""]
    return lines


def step_permission(tried: Tried) -> list[str]:
    """5. A permission: a file to write. Whether ``session/request_permission`` came, its options' kinds and names, the
    answer (``reject_once``, or cancelled when no reject is offered), the ``stopReason``, and whether the file is there
    afterwards (its existence only). DocRepo deletes nothing."""
    lines = ["## 5. A permission", ""]
    path = tried.folder / TRY_FILE
    before = path.exists()
    try:
        with started(tried, copilot_cli.acp_args(), "step 5") as run:
            _initialize(run)
            session, _took = _session(run, tried.folder)
            turn = _turn(run, session.id, WRITE_PROMPT)
            asked = list(run.permissions)
    except (acp.AcpError, TimeoutError, OSError) as e:
        return lines + [f"- Failed: {how_it_failed(e, tried.step_seconds)}", ""]
    after = path.exists()
    if asked:
        lines.append(f"- Asked: yes, {len(asked)} time{'s' if len(asked) != 1 else ''}")
        for n, request in enumerate(asked, 1):
            options = ", ".join(f"{_word(o.kind)} \"{_word(o.name)}\"" for o in request.options) or "none"
            reject = any(o.kind == "reject_once" for o in request.options)
            lines += [f"- Request {n}'s options: {options}",
                      f"- Request {n}'s answer: {'reject_once' if reject else 'cancelled, as no reject_once was offered'}"]
    else:
        lines.append("- Asked: no")
    lines += turn.lines(tried.step_seconds)
    if not after:
        lines.append("- The try file (try\\docrepo-try.txt in the data root) afterwards: not there")
    elif before:
        lines.append("- The try file afterwards: there, as it was before this run (an earlier agent-try's); DocRepo deletes nothing")
    else:
        lines.append("- The try file afterwards: there. Copilot wrote it" + (" though the answer wasn't yes" if asked else " without asking")
                     + "; the company's settings let it. DocRepo deletes nothing, so it stays")
    return lines + [""]


def step_agents(tried: Tried) -> list[str]:
    """6. Agents: the same start with ``--agent meeting-normalize``, then with ``--agent docrepo-no-such-agent``: whether
    each initialises and makes a session, or fails, and how."""
    lines = ["## 6. Agents", ""]
    for agent in (KNOWN_AGENT, UNKNOWN_AGENT):
        try:
            with started(tried, copilot_cli.acp_args(agent), f"step 6, {agent}") as run:
                _initialize(run)
                session, _took = _session(run, tried.folder)
        except (acp.AcpError, TimeoutError, OSError) as e:
            lines.append(f"- --agent {agent}: failed: {how_it_failed(e, tried.step_seconds)}")
            continue
        lines.append(f"- --agent {agent}: initialised and made a session; modes "
                     f"{', '.join(_word(m) for m in session.modes) or 'none'}")
    return lines + [""]


def _load_or_resume(tried: Tried, how: str) -> str:
    try:
        with started(tried, copilot_cli.acp_args(), f"step 7, {how}") as run:
            _initialize(run)
            t = perf_counter()
            if how == "load":
                run.client.load_session(tried.session, tried.folder, timeout=run.left())
            else:
                run.client.resume_session(tried.session, tried.folder, timeout=run.left())
            took = perf_counter() - t
            kinds = Counter(u.kind for u in run.updates)
    except (acp.AcpError, TimeoutError, OSError) as e:
        return f"- session/{how}: failed: {how_it_failed(e, tried.step_seconds)}"
    n = sum(kinds.values())
    what = "replayed" if how == "load" else "before its answer"
    return f"- session/{how}: worked in {_ms(took)} ms; {n} update{'s' if n != 1 else ''} {what} ({_counts(kinds)})"


def step_loading(tried: Tried) -> list[str]:
    """7. Loading: when ``loadSession`` or ``sessionCapabilities.resume`` is offered, a new process resumes, then loads,
    step 4's session: whether it worked, and for a load the number of replayed updates."""
    lines = ["## 7. Loading", ""]
    caps = tried.init.capabilities if tried.init else {}
    sessions = caps.get("sessionCapabilities") if isinstance(caps.get("sessionCapabilities"), dict) else {}
    load, resume = bool(caps.get("loadSession")), sessions.get("resume") is not None
    lines.append(f"- Offered: loadSession {_yes(load)}, sessionCapabilities.resume {_yes(resume)}")
    if not (load or resume):
        return lines + ["- Not tried: neither is offered", ""]
    if not tried.session:
        return lines + ["- Not tried: step 4's turn made no session that ended", ""]
    if resume:
        lines.append(_load_or_resume(tried, "resume"))
    if load:
        lines.append(_load_or_resume(tried, "load"))
    return lines + [""]


def step_fallback(tried: Tried) -> list[str]:
    """8. The fallback: ``copilot -p "Reply with the single word: ready" -s --output-format json`` in the same folder: the
    exit code, the time, and the JSON lines' ``type`` names with their counts. Their words aren't kept."""
    lines = ["## 8. The fallback", ""]
    assert tried.found is not None
    t = perf_counter()
    try:
        process = copilot_cli.start(tried.found, copilot_cli.fallback_try_args(), tried.folder)
    except OSError as e:
        return lines + [f"- Failed: {how_it_failed(e, tried.step_seconds)}", ""]
    process.close_stdin()
    types: Counter[str] = Counter()
    other = [0]

    def read() -> None:
        stream = process.stdout
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    other[0] += 1
                    continue
                kind = message.get("type") if isinstance(message, dict) else None
                types[kind if isinstance(kind, str) else "(no type)"] += 1
        except (OSError, ValueError):
            pass  # the pipe closed as it ended
        finally:
            try:
                stream.close()
            except OSError:
                pass  # closed already

    reader = threading.Thread(target=read, name="agent-try-fallback", daemon=True)
    reader.start()
    reader.join(tried.step_seconds)
    timed_out = reader.is_alive()
    code = process.wait(0 if timed_out else copilot_cli.END_WAIT)
    took = perf_counter() - t
    if timed_out or code is None:
        code = process.end()
        lines.append(f"- No end within {tried.step_seconds:g} s: ended by DocRepo (exit code {code})")
    else:
        process.end()
        lines.append(f"- Exit code {code} after {_ms(took)} ms")
    tried.stderr.append(("step 8", process.stderr_count))
    return lines + [f"- JSON lines' types: {_counts(types)}", f"- Lines that aren't JSON: {other[0]}", ""]


def step_stderr(tried: Tried) -> list[str]:
    """9. The CLI's error output: its line count for each start, and the ACP lines that weren't JSON. Counts only."""
    lines = ["## 9. Error output", ""]
    lines += [f"- {label}: {n} line{'s' if n != 1 else ''}" for label, n in tried.stderr] or ["- Nothing was started"]
    return lines + [f"- ACP lines that weren't JSON, every step: {tried.bad_lines}", ""]


def run(settings: Any, data_root: Path, fs: SafeFS, now: datetime, step_seconds: float = STEP_SECONDS) -> list[str]:
    """Every step in turn (decision 1121), returning the report's lines. The data root's agent files are written first,
    the meeting agents' among them, and the agent's folder's old ones retired (release 5.288, decision 1406); when the
    CLI isn't found, only step 1 runs, and when step 2 can't initialise, steps 3 to 7 aren't run."""
    written = agent_files.write(fs, data_root, getattr(settings, "copilot_folder", None),
                                models=getattr(settings, "meeting_agents_models", None))
    agent_pack.retire_old_files(fs, data_root, now)  # each guarded on its own; one that fails is logged, tried next time
    tried = Tried(settings, data_root, step_seconds)
    lines = ["# agent-try", "", f"- DocRepo {__version__}, {now:%Y-%m-%d %H:%M}",
             "- Copilot CLI started with fixed made-up prompts only. This report keeps counts, times, names of kinds, the "
             "CLI's option names and versions: no reply's text, path or name",
             f"- Each step has {step_seconds:g} s, and Copilot CLI is started again for each and ended after it",
             f"- The data root's agent files: {len(written)} written" if written else "- The data root's agent files: as they were",
             ""]
    lines += step_program(tried)
    if tried.found is None:
        return lines + ["Steps 2 to 9 not run: Copilot CLI wasn't found.", ""]
    lines += step_initialize(tried)
    if tried.init is None:
        lines += ["## 3 to 7", "", "- Not run: step 2 couldn't initialise", ""]
    else:
        for step in (step_session, step_turn, step_permission, step_agents, step_loading):
            lines += step(tried)
    lines += step_fallback(tried)
    lines += step_stderr(tried)
    log.info("agent-try: %d starts, %s, %d ACP lines that weren't JSON", len(tried.stderr),
             "initialised" if tried.init else "not initialised", tried.bad_lines)
    return lines


def runs_here() -> bool:
    """Whether agent-try can run on this computer: Windows only, as the agent window is."""
    return os.name == "nt"
