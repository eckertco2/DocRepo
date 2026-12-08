"""The Agent Client Protocol, spoken with Copilot CLI over its pipes (release 5.250, release A of the agent window; the
design workspace's ``docs/mods/agent-window-plan.md``, decisions 1117 and 1119). No Qt.

ACP's messages are JSON-RPC 2.0, one object a line, in UTF-8, over the CLI's standard input and output (``copilot --acp
--stdio``, started by ``copilot_cli``). DocRepo is the client: it sends ``initialize``, ``session/new``, ``session/load``,
``session/resume`` and ``session/prompt`` as requests with ids, and ``session/cancel`` as a notification. The CLI streams a
turn's reply as ``session/update`` notifications (the text in chunks, its thinking, each tool call and its status, a
plan), and asks DocRepo before a tool call that needs the owner's yes (``session/request_permission``), a request of its
own that DocRepo answers with one of the options it offers, or as cancelled.

DocRepo's ``initialize`` offers no file or terminal capabilities, so the CLI reads, writes and runs commands with its own
tools under its own permissions (decision 1117); a request for one of them is answered "Method not found". A reader
thread reads the CLI's output; every callback (``on_update``, ``on_permission``, ``on_closed``) is called on it, so a
window hands them on to its own thread. Writes go through a lock, one JSON object and ``\\n`` each. A line that isn't
JSON is counted and skipped, never shown. What the CLI says is data: DocRepo shows it and keeps it as text, and never
acts on it as instructions.
"""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Protocol

log = logging.getLogger(__name__)

#: The protocol version DocRepo speaks.
PROTOCOL_VERSION = 1
#: How long ``initialize`` has (decision 1119), and each of the session calls.
INITIALIZE_WAIT = 60.0
SESSION_WAIT = 60.0
#: JSON-RPC's code for a method DocRepo doesn't offer.
METHOD_NOT_FOUND = -32601
#: The code DocRepo gives a request the CLI never answered because it ended first.
CLOSED = -32099
#: How long the reader waits for the exit code once the CLI's output has ended.
EXIT_WAIT = 5.0


class Pipes(Protocol):
    """What the client needs of a started CLI (``copilot_cli.Process``)."""

    @property
    def stdin(self) -> IO[bytes]: ...

    @property
    def stdout(self) -> IO[bytes]: ...

    def wait(self, timeout: float | None = None) -> int | None: ...


class AcpError(Exception):
    """A JSON-RPC error the CLI answered with, or ``CLOSED`` when it ended before answering."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"{message} ({code})")
        self.code = code
        self.message = message
        self.data = data


# ---- typed updates (the kinds the agent window draws, decision 1125; the rest are ``Other``) ----
@dataclass(frozen=True)
class MessageChunk:
    """A piece of the agent's reply (``agent_message_chunk``): its text, "" for a block that isn't text."""

    session: str
    text: str
    kind: str = "agent_message_chunk"


@dataclass(frozen=True)
class ThoughtChunk:
    """A piece of the agent's thinking (``agent_thought_chunk``). The window says "Thinking…" and shows none of it."""

    session: str
    text: str
    kind: str = "agent_thought_chunk"


@dataclass(frozen=True)
class ToolCall:
    """A tool call (``tool_call``), or a change to one (``tool_call_update``, its fields None where unchanged): its id,
    title as the CLI gives it, kind (read, edit, execute…), status (pending, in_progress, completed, failed), the paths it
    names, its raw input and its content blocks."""

    session: str
    id: str
    title: str | None
    tool_kind: str | None
    status: str | None
    locations: tuple[str, ...]
    raw_input: Any
    content: tuple[Any, ...]
    kind: str = "tool_call"


@dataclass(frozen=True)
class PlanEntry:
    content: str
    priority: str
    status: str


@dataclass(frozen=True)
class Plan:
    """The agent's plan (``plan``), its entries whole each time."""

    session: str
    entries: tuple[PlanEntry, ...]
    kind: str = "plan"


@dataclass(frozen=True)
class Other:
    """Any other update (``usage_update``, ``available_commands_update``, ``current_mode_update``, ``user_message_chunk``
    and kinds ACP adds later), passed through as it came."""

    session: str
    kind: str
    raw: dict[str, Any]


Update = MessageChunk | ThoughtChunk | ToolCall | Plan | Other


@dataclass(frozen=True)
class PermissionOption:
    """One answer the CLI offers: its id, its name as the CLI words it ("Allow once"), and its kind (``allow_once``,
    ``allow_always``, ``reject_once`` or ``reject_always``)."""

    id: str
    name: str
    kind: str


@dataclass(frozen=True)
class PermissionRequest:
    """The CLI asking before a tool call: the request's own id (``answer_permission`` takes it), the session, the tool
    call it's about and the options, in the CLI's order."""

    id: Any
    session: str
    tool_call: ToolCall
    options: tuple[PermissionOption, ...]


@dataclass(frozen=True)
class Initialized:
    """``initialize``'s answer: the protocol version, the agent's name and version, its capabilities and its sign-in
    methods, as they came."""

    protocol_version: Any
    agent_name: str
    agent_version: str
    capabilities: dict[str, Any]
    auth_methods: tuple[Any, ...]


@dataclass(frozen=True)
class Session:
    """``session/new``'s answer: the session's id, its modes' ids, whether config options came, and the answer whole."""

    id: str
    modes: tuple[str, ...]
    config_options: bool
    raw: dict[str, Any] = field(default_factory=dict)


def text_block(text: str) -> dict[str, str]:
    """A text content block, as a prompt is sent."""
    return {"type": "text", "text": text}


def _text_of(block: Any) -> str:
    return str(block.get("text") or "") if isinstance(block, dict) and block.get("type") == "text" else ""


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def _tool_call(session: str, u: dict[str, Any], kind: str) -> ToolCall:
    locations = tuple(str(loc.get("path")) for loc in u.get("locations") or () if isinstance(loc, dict) and loc.get("path"))
    content = tuple(u.get("content") or ()) if isinstance(u.get("content"), list) else ()
    return ToolCall(session, str(u.get("toolCallId") or ""), _str_or_none(u.get("title")), _str_or_none(u.get("kind")),
                    _str_or_none(u.get("status")), locations, u.get("rawInput"), content, kind)


def parse_update(params: Any) -> Update | None:
    """A ``session/update`` notification's params as a typed update; an unknown kind as ``Other``. None when it isn't an
    update at all (no ``update`` object, or no ``sessionUpdate`` in it)."""
    if not isinstance(params, dict) or not isinstance(params.get("update"), dict):
        return None
    session, u = str(params.get("sessionId") or ""), params["update"]
    kind = u.get("sessionUpdate")
    if not isinstance(kind, str) or not kind:
        return None
    if kind == "agent_message_chunk":
        return MessageChunk(session, _text_of(u.get("content")))
    if kind == "agent_thought_chunk":
        return ThoughtChunk(session, _text_of(u.get("content")))
    if kind in ("tool_call", "tool_call_update"):
        return _tool_call(session, u, kind)
    if kind == "plan":
        entries = tuple(PlanEntry(str(e.get("content") or ""), str(e.get("priority") or ""), str(e.get("status") or ""))
                        for e in u.get("entries") or () if isinstance(e, dict))
        return Plan(session, entries)
    return Other(session, kind, u)


def parse_permission(request_id: Any, params: Any) -> PermissionRequest:
    """A ``session/request_permission`` request as DocRepo reads it."""
    params = params if isinstance(params, dict) else {}
    call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    options = tuple(PermissionOption(str(o.get("optionId") or ""), str(o.get("name") or ""), str(o.get("kind") or ""))
                    for o in params.get("options") or () if isinstance(o, dict))
    session = str(params.get("sessionId") or "")
    return PermissionRequest(request_id, session, _tool_call(session, call, "tool_call_update"), options)


def _ignore(*_args: Any) -> None:
    return None


class Client:
    """ACP over a started CLI's pipes. The callbacks are called on the reader thread: ``on_update(update)`` for each
    ``session/update``, ``on_permission(request)`` for each permission request (answered later by
    ``answer_permission``), and ``on_closed(exit_code)`` once, when the CLI's output ends."""

    def __init__(self, process: Pipes, on_update: Callable[[Update], None] | None = None,
                 on_permission: Callable[[PermissionRequest], None] | None = None,
                 on_closed: Callable[[int | None], None] | None = None) -> None:
        self._process = process
        self._on_update = on_update or _ignore
        self._on_permission = on_permission or _ignore
        self._on_closed = on_closed or _ignore
        self._write_lock = threading.Lock()
        self._state = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, Future[Any]] = {}
        self._open_permissions: dict[Any, str] = {}  # request id: session
        self._closed = threading.Event()
        self.exit_code: int | None = None
        self.bad_lines = 0
        self._reader = threading.Thread(target=self._read, name="acp-reader", daemon=True)
        self._reader.start()

    # ---- writing ----
    def _write(self, message: dict[str, Any]) -> None:
        data = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with self._write_lock:
            self._process.stdin.write(data)
            self._process.stdin.flush()

    def request(self, method: str, params: dict[str, Any]) -> Future[Any]:
        """Send a request; its answer's ``result`` comes in the future, or an ``AcpError``."""
        future: Future[Any] = Future()
        with self._state:
            if self._closed.is_set():
                future.set_exception(AcpError(CLOSED, "Copilot CLI has ended"))
                return future
            self._next_id += 1
            request_id = self._next_id
            self._pending[request_id] = future
        try:
            self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        except (OSError, ValueError):
            with self._state:
                self._pending.pop(request_id, None)
            if not future.done():
                future.set_exception(AcpError(CLOSED, "Copilot CLI has ended"))
        return future

    def notify(self, method: str, params: dict[str, Any]) -> bool:
        """Send a notification; False when the pipe has closed."""
        try:
            self._write({"jsonrpc": "2.0", "method": method, "params": params})
        except (OSError, ValueError):
            return False
        return True

    def _respond(self, request_id: Any, result: Any = None, error: dict[str, Any] | None = None) -> bool:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}
        if error is not None:
            message["error"] = error
        else:
            message["result"] = result
        try:
            self._write(message)
        except (OSError, ValueError):
            return False
        return True

    # ---- calls ----
    def initialize(self, version: str, timeout: float = INITIALIZE_WAIT) -> Initialized:
        """``initialize``: protocol version 1, no file or terminal capabilities (decision 1119), DocRepo's name and
        ``version``. Raises ``AcpError``, or TimeoutError after ``timeout`` seconds."""
        result = self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "docrepo", "title": "DocRepo", "version": version},
        }).result(timeout)
        result = result if isinstance(result, dict) else {}
        info = result.get("agentInfo") if isinstance(result.get("agentInfo"), dict) else {}
        capabilities = result.get("agentCapabilities") if isinstance(result.get("agentCapabilities"), dict) else {}
        methods = result.get("authMethods") if isinstance(result.get("authMethods"), list) else []
        return Initialized(result.get("protocolVersion"), str(info.get("name") or ""), str(info.get("version") or ""),
                           capabilities, tuple(methods))

    @staticmethod
    def _session_params(cwd: str | Path, additional: Iterable[str | Path] = ()) -> dict[str, Any]:
        params: dict[str, Any] = {"cwd": str(cwd), "mcpServers": []}
        extra = [str(p) for p in additional]
        if extra:
            params["additionalDirectories"] = extra
        return params

    def new_session(self, cwd: str | Path, additional: Iterable[str | Path] = (), timeout: float = SESSION_WAIT) -> Session:
        """``session/new`` in ``cwd`` (no MCP servers), with ``additional`` folders when the CLI offers them."""
        result = self.request("session/new", self._session_params(cwd, additional)).result(timeout)
        result = result if isinstance(result, dict) else {}
        modes = result.get("modes") if isinstance(result.get("modes"), dict) else {}
        ids = tuple(str(m.get("id")) for m in modes.get("availableModes") or () if isinstance(m, dict) and m.get("id"))
        return Session(str(result.get("sessionId") or ""), ids, bool(result.get("configOptions")), result)

    def load_session(self, session: str, cwd: str | Path, timeout: float = SESSION_WAIT) -> dict[str, Any]:
        """``session/load``: the CLI replays the session as updates, then answers."""
        result = self.request("session/load", {"sessionId": session, **self._session_params(cwd)}).result(timeout)
        return result if isinstance(result, dict) else {}

    def resume_session(self, session: str, cwd: str | Path, timeout: float = SESSION_WAIT) -> dict[str, Any]:
        """``session/resume``: the session goes on with no replay."""
        result = self.request("session/resume", {"sessionId": session, **self._session_params(cwd)}).result(timeout)
        return result if isinstance(result, dict) else {}

    def prompt(self, session: str, blocks: Sequence[dict[str, Any]]) -> Future[str]:
        """``session/prompt``: the future gives the turn's ``stopReason`` (``end_turn``, ``cancelled``, …) when it ends.
        No time limit: Stop ends it (``cancel``)."""
        stop: Future[str] = Future()

        def done(answer: Future[Any]) -> None:
            error = answer.exception()
            if error is not None:
                stop.set_exception(error)
            else:
                result = answer.result()
                stop.set_result(str(result.get("stopReason") or "") if isinstance(result, dict) else "")

        self.request("session/prompt", {"sessionId": session, "prompt": list(blocks)}).add_done_callback(done)
        return stop

    def cancel(self, session: str) -> None:
        """Stop the session's turn: every permission request still open for it answered as cancelled, as the protocol
        asks, then ``session/cancel``. The turn ends when the CLI answers its prompt with ``cancelled``."""
        for request_id in self.open_permissions(session):
            self.answer_permission(request_id, None)
        self.notify("session/cancel", {"sessionId": session})

    def open_permissions(self, session: str | None = None) -> list[Any]:
        """The permission requests not answered yet, for one session or all."""
        with self._state:
            return [rid for rid, s in self._open_permissions.items() if session is None or s == session]

    def answer_permission(self, request_id: Any, option_id: str | None) -> bool:
        """Answer a permission request with the option the owner picked, or as cancelled (None). False when it isn't
        open (answered already, or never asked)."""
        with self._state:
            if request_id not in self._open_permissions:
                return False
            del self._open_permissions[request_id]
        outcome = {"outcome": "cancelled"} if option_id is None else {"outcome": "selected", "optionId": option_id}
        return self._respond(request_id, {"outcome": outcome})

    def close(self) -> None:
        """Every open permission request answered as cancelled, then the CLI ended (``copilot_cli.Process.end``)."""
        for request_id in self.open_permissions():
            self.answer_permission(request_id, None)
        end = getattr(self._process, "end", None)
        if callable(end):
            end()

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def wait_closed(self, timeout: float | None = None) -> bool:
        """Wait for the CLI's output to end; whether it has."""
        return self._closed.wait(timeout)

    # ---- reading ----
    def _read(self) -> None:
        stream = self._process.stdout
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    self._take(line)
        except (OSError, ValueError):
            pass  # the pipe closed under us: the CLI has ended
        finally:
            try:
                stream.close()
            except OSError:
                pass  # closed already
            self._finish()

    def _finish(self) -> None:
        self.exit_code = self._process.wait(EXIT_WAIT)
        with self._state:
            self._closed.set()
            pending, self._pending = list(self._pending.values()), {}
            self._open_permissions.clear()
        for future in pending:
            if not future.done():
                future.set_exception(AcpError(CLOSED, f"Copilot CLI ended (exit code {self.exit_code})"))
        log.info("acp: the CLI's output ended, exit code %s, %d lines that weren't JSON", self.exit_code, self.bad_lines)
        self._call(self._on_closed, self.exit_code)

    def _call(self, callback: Callable[[Any], None], value: Any) -> None:
        try:
            callback(value)
        except Exception:  # noqa: BLE001 - a callback's fault mustn't stop the reader, or every later answer would be lost
            log.exception("acp: a callback failed")

    def _take(self, line: str) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            self.bad_lines += 1
            return
        if not isinstance(message, dict):
            self.bad_lines += 1
            return
        method = message.get("method")
        if isinstance(method, str):
            if "id" in message:
                self._their_request(message["id"], method, message.get("params"))
            elif method == "session/update":
                update = parse_update(message.get("params"))
                if update is not None:
                    self._call(self._on_update, update)
            return
        if "id" in message and ("result" in message or "error" in message):
            self._answer(message)
        else:
            self.bad_lines += 1

    def _answer(self, message: dict[str, Any]) -> None:
        with self._state:
            future = self._pending.pop(message.get("id"), None) if isinstance(message.get("id"), int) else None
        if future is None or future.done():
            return
        error = message.get("error")
        if error is not None:
            error = error if isinstance(error, dict) else {}
            code = error.get("code")
            code = code if isinstance(code, int) and not isinstance(code, bool) else 0
            future.set_exception(AcpError(code, str(error.get("message") or ""), error.get("data")))
        else:
            future.set_result(message.get("result"))

    def _their_request(self, request_id: Any, method: str, params: Any) -> None:
        if method == "session/request_permission":
            request = parse_permission(request_id, params)
            with self._state:
                self._open_permissions[request_id] = request.session
            self._call(self._on_permission, request)
            return
        self._respond(request_id, error={"code": METHOD_NOT_FOUND, "message": f"DocRepo doesn't offer {method}"})
