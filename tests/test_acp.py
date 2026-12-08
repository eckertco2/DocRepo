"""The Agent Client Protocol over Copilot CLI's pipes (release 5.250, the agent window plan's decision 1119): the framing
and its answers in-process over a pipe of the test's own, then whole turns against the stand-in, ``tests/fake_copilot.py``."""
from __future__ import annotations

import io
import json
import os
import threading

import pytest
from copilot_standin import standin

from docrepo import acp, copilot_cli

WAIT = 30  # seconds: generous, so a slow machine doesn't fail a test; a working one answers in well under one


# ---- in-process: a pipe the test writes the CLI's side of ----
class Pipes:
    """The CLI's side: ``say`` writes a line to the client's stdout; ``sent`` holds what the client wrote."""

    def __init__(self, code: int | None = 0) -> None:
        read_end, write_end = os.pipe()
        self.stdout = os.fdopen(read_end, "rb")
        self._feed = os.fdopen(write_end, "wb")
        self.stdin = io.BytesIO()
        self.code = code

    def wait(self, timeout: float | None = None) -> int | None:
        return self.code

    def say(self, message: object) -> None:
        self._feed.write(message if isinstance(message, bytes) else json.dumps(message).encode("utf-8") + b"\n")
        self._feed.flush()

    def hang_up(self) -> None:
        self._feed.close()

    def sent(self) -> list[dict]:
        return [json.loads(line) for line in self.stdin.getvalue().splitlines()]


class Seen:
    """The client's callbacks, kept."""

    def __init__(self) -> None:
        self.updates: list[acp.Update] = []
        self.permissions: list[acp.PermissionRequest] = []
        self.closed: list[int | None] = []
        self.closed_event = threading.Event()

    def client(self, pipes, on_permission=None) -> acp.Client:
        def permission(request):
            self.permissions.append(request)
            if on_permission:
                on_permission(request)

        def closed(code):
            self.closed.append(code)
            self.closed_event.set()

        return acp.Client(pipes, self.updates.append, permission, closed)


@pytest.fixture
def pipes():
    p = Pipes()
    yield p
    if not p._feed.closed:
        p.hang_up()


def test_a_request_is_one_json_line_with_an_id(pipes):
    client = Seen().client(pipes)
    client.request("initialize", {"protocolVersion": 1})
    raw = pipes.stdin.getvalue()
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1
    assert pipes.sent() == [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1}}]


def test_a_line_of_several_lines_of_text_stays_one_line(pipes):
    client = Seen().client(pipes)
    client.prompt("sess-1", [acp.text_block("First line\nSecond line, with ünïcode")])
    raw = pipes.stdin.getvalue()
    assert raw.count(b"\n") == 1
    assert pipes.sent()[0]["params"]["prompt"] == [{"type": "text", "text": "First line\nSecond line, with ünïcode"}]


def test_answers_are_matched_to_their_requests_by_id(pipes):
    client = Seen().client(pipes)
    first, second = client.request("a/one", {}), client.request("a/two", {})
    pipes.say({"jsonrpc": "2.0", "id": 2, "result": {"which": "two"}})
    pipes.say({"jsonrpc": "2.0", "id": 1, "result": {"which": "one"}})
    assert first.result(WAIT) == {"which": "one"} and second.result(WAIT) == {"which": "two"}


def test_an_error_answer_is_an_acp_error(pipes):
    client = Seen().client(pipes)
    future = client.request("session/new", {})
    pipes.say({"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "Authentication required"}})
    with pytest.raises(acp.AcpError) as e:
        future.result(WAIT)
    assert e.value.code == -32000 and e.value.message == "Authentication required"


def test_initialize_offers_no_files_and_no_terminal_and_reads_the_answer(pipes):
    client = Seen().client(pipes)
    pipes.say({"jsonrpc": "2.0", "id": 1, "result": {
        "protocolVersion": 1, "agentInfo": {"name": "stand-in", "version": "9.9"},
        "agentCapabilities": {"loadSession": True, "sessionCapabilities": {"resume": {}}}, "authMethods": [{"id": "x"}]}})
    init = client.initialize("5.250", timeout=WAIT)
    [sent] = pipes.sent()
    assert sent["params"] == {"protocolVersion": 1,
                              "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                              "clientInfo": {"name": "docrepo", "title": "DocRepo", "version": "5.250"}}
    assert (init.protocol_version, init.agent_name, init.agent_version, len(init.auth_methods)) == (1, "stand-in", "9.9", 1)
    assert init.capabilities["loadSession"] is True


def test_initialize_has_a_time_limit(pipes):
    client = Seen().client(pipes)
    with pytest.raises(TimeoutError):
        client.initialize("5.250", timeout=0.2)


def test_new_session_sends_no_mcp_servers_and_additional_folders_only_when_given(tmp_path):
    assert acp.Client._session_params(tmp_path) == {"cwd": str(tmp_path), "mcpServers": []}
    assert acp.Client._session_params(tmp_path, [tmp_path / "context"]) == {
        "cwd": str(tmp_path), "mcpServers": [], "additionalDirectories": [str(tmp_path / "context")]}


def test_a_line_that_isnt_json_is_counted_and_skipped(pipes):
    seen = Seen()
    client = seen.client(pipes)
    future = client.request("x", {})
    pipes.say(b"Welcome to the stand-in!\n")
    pipes.say(b"[1, 2]\n")
    pipes.say(b"\n")
    pipes.say({"jsonrpc": "2.0", "id": 1, "result": "fine"})
    assert future.result(WAIT) == "fine"
    assert client.bad_lines == 2 and seen.updates == []


def test_the_clis_own_request_for_a_file_is_refused_as_not_offered(pipes):
    client = Seen().client(pipes)
    pipes.say({"jsonrpc": "2.0", "id": "fs-9", "method": "fs/read_text_file", "params": {"path": "notes.txt"}})
    pipes.say({"jsonrpc": "2.0", "id": "term-1", "method": "terminal/create", "params": {"command": "dir"}})
    done = client.request("x", {})
    pipes.say({"jsonrpc": "2.0", "id": 1, "result": None})
    done.result(WAIT)
    answers = [m for m in pipes.sent() if "error" in m]
    assert [(m["id"], m["error"]["code"]) for m in answers] == [("fs-9", -32601), ("term-1", -32601)]


def test_updates_are_typed_and_an_unknown_kind_passes_through(pipes):
    seen = Seen()
    client = seen.client(pipes)
    for update in ({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Re"}},
                   {"sessionUpdate": "agent_message_chunk", "content": {"type": "image", "data": "AAAA"}},
                   {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "hmm"}},
                   {"sessionUpdate": "tool_call", "toolCallId": "c1", "title": "Run git status", "kind": "execute",
                    "status": "pending", "locations": [{"path": "README.md", "line": 3}, {"line": 4}], "rawInput": {"command": "git status"}},
                   {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "completed"},
                   {"sessionUpdate": "plan", "entries": [{"content": "Read", "priority": "high", "status": "pending"}, "junk"]},
                   {"sessionUpdate": "usage_update", "used": 10},
                   {"sessionUpdate": "something_new", "x": 1}):
        pipes.say({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": update}})
    pipes.say({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {"no": "kind"}}})
    pipes.say({"jsonrpc": "2.0", "method": "something/else", "params": {}})
    pipes.hang_up()
    assert seen.closed_event.wait(WAIT) and client.bad_lines == 0  # the reader reads every line before the end
    u = seen.updates
    assert [x.kind for x in u] == ["agent_message_chunk", "agent_message_chunk", "agent_thought_chunk", "tool_call",
                                   "tool_call_update", "plan", "usage_update", "something_new"]
    assert u[0] == acp.MessageChunk("s1", "Re") and u[1].text == "" and u[2] == acp.ThoughtChunk("s1", "hmm")
    call = u[3]
    assert isinstance(call, acp.ToolCall) and (call.id, call.title, call.tool_kind, call.status) == ("c1", "Run git status", "execute", "pending")
    assert call.locations == ("README.md",) and call.raw_input == {"command": "git status"}
    assert isinstance(u[4], acp.ToolCall) and u[4].status == "completed" and u[4].title is None
    assert u[5] == acp.Plan("s1", (acp.PlanEntry("Read", "high", "pending"),))
    assert isinstance(u[7], acp.Other) and u[7].raw == {"sessionUpdate": "something_new", "x": 1}


def test_a_failing_callback_doesnt_stop_the_reader(pipes):
    def boom(update):
        raise RuntimeError("drawing failed")

    client = acp.Client(pipes, boom)
    pipes.say({"jsonrpc": "2.0", "method": "session/update",
               "params": {"sessionId": "s", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "x"}}}})
    future = client.request("x", {})
    pipes.say({"jsonrpc": "2.0", "id": 1, "result": 7})
    assert future.result(WAIT) == 7


def test_a_permission_is_answered_once_with_the_option_or_as_cancelled(pipes):
    seen = Seen()
    client = seen.client(pipes)
    options = [{"optionId": "a1", "name": "Allow once", "kind": "allow_once"}, {"optionId": "r1", "name": "Reject", "kind": "reject_once"}]
    for rid in (5, "p-6"):
        pipes.say({"jsonrpc": "2.0", "id": rid, "method": "session/request_permission",
                   "params": {"sessionId": "s1", "toolCall": {"toolCallId": "c1", "title": "Edit notes.md"}, "options": options}})
    done = client.request("x", {})
    pipes.say({"jsonrpc": "2.0", "id": 1, "result": None})
    done.result(WAIT)  # the reader reads in order, so both requests have come by now
    first, second = seen.permissions
    assert first.options == (acp.PermissionOption("a1", "Allow once", "allow_once"), acp.PermissionOption("r1", "Reject", "reject_once"))
    assert first.tool_call.title == "Edit notes.md" and client.open_permissions("s1") == [5, "p-6"]
    assert client.answer_permission(5, "r1") is True and client.answer_permission(5, "a1") is False
    assert client.answer_permission("p-6", None) is True and client.open_permissions() == []
    answers = [m for m in pipes.sent() if "result" in m]
    assert answers == [{"jsonrpc": "2.0", "id": 5, "result": {"outcome": {"outcome": "selected", "optionId": "r1"}}},
                       {"jsonrpc": "2.0", "id": "p-6", "result": {"outcome": {"outcome": "cancelled"}}}]


def test_the_pipes_end_calls_on_closed_and_fails_whats_waiting():
    pipes = Pipes(code=3)
    seen = Seen()
    client = seen.client(pipes)
    waiting = client.prompt("s1", [acp.text_block("Hello")])
    pipes.hang_up()
    assert seen.closed_event.wait(WAIT)
    assert seen.closed == [3] and client.closed and client.exit_code == 3
    with pytest.raises(acp.AcpError) as e:
        waiting.result(WAIT)
    assert e.value.code == acp.CLOSED and "exit code 3" in e.value.message
    later = client.request("x", {})
    with pytest.raises(acp.AcpError):
        later.result(WAIT)


# ---- against the stand-in ----
@pytest.fixture
def started(tmp_path):
    """Start the stand-in with some behaviour; every client made is closed after the test."""
    made: list[tuple[acp.Client, Seen]] = []

    def start(*behaviour, agent=None, on_permission=None):
        process = copilot_cli.start(standin(*behaviour), copilot_cli.acp_args(agent), tmp_path)
        seen = Seen()
        client = seen.client(process, on_permission)
        made.append((client, seen))
        return client, seen

    yield start
    for client, _seen in made:
        client.close()


def session_of(client, folder):
    client.initialize("5.250", timeout=WAIT)
    return client.new_session(folder, timeout=WAIT)


def test_a_whole_turn_with_the_stand_in(started, tmp_path):
    client, seen = started()
    init = client.initialize("5.250", timeout=WAIT)
    assert init.agent_name == "fake-copilot" and init.capabilities["loadSession"] is True and init.auth_methods == ()
    session = client.new_session(tmp_path, timeout=WAIT)
    assert session.id == "sess-1" and session.modes == ("agent", "plan") and session.config_options
    assert client.prompt(session.id, [acp.text_block("Reply with the single word: ready")]).result(WAIT) == "end_turn"
    kinds = [u.kind for u in seen.updates]
    assert kinds == ["available_commands_update", "a_kind_from_the_future", "agent_thought_chunk", "plan", "tool_call",
                     "tool_call_update", "agent_message_chunk", "agent_message_chunk", "agent_message_chunk"]
    assert "".join(u.text for u in seen.updates if isinstance(u, acp.MessageChunk)) == "Ready."
    call = seen.updates[4]
    assert isinstance(call, acp.ToolCall) and call.title == "Read README.md" and call.status == "pending"
    assert seen.updates[5].status == "completed" and len(seen.updates[3].entries) == 2


def test_a_permission_reaches_the_stand_in(started, tmp_path):
    def reject(request):
        client.answer_permission(request.id, next(o.id for o in request.options if o.kind == "reject_once"))

    client, seen = started(on_permission=reject)
    session = session_of(client, tmp_path)
    stop = client.prompt(session.id, [acp.text_block("Create a file named docrepo-try.txt in the folder try, containing the word test.")])
    assert stop.result(WAIT) == "end_turn"
    [request] = seen.permissions
    assert [o.kind for o in request.options] == ["allow_once", "allow_always", "reject_once"]
    assert [o.name for o in request.options] == ["Allow once", "Always allow", "Reject"]
    assert request.tool_call.title == "Create docrepo-try.txt" and request.tool_call.raw_input["path"] == "try/docrepo-try.txt"
    assert [u.text for u in seen.updates if isinstance(u, acp.MessageChunk)] == ["answered reject-once"]
    assert not (tmp_path / "try" / "docrepo-try.txt").exists()


def test_an_allowed_write_is_the_stand_ins_own(started, tmp_path):
    def allow(request):
        client.answer_permission(request.id, "allow-once")

    client, seen = started(on_permission=allow)
    session = session_of(client, tmp_path)
    stop = client.prompt(session.id, [acp.text_block("Create a file named docrepo-try.txt in the folder try, containing the word test.")])
    assert stop.result(WAIT) == "end_turn" and (tmp_path / "try" / "docrepo-try.txt").exists()


def test_cancel_ends_a_turn_with_cancelled(started, tmp_path):
    client, seen = started("--fake-hang")
    session = session_of(client, tmp_path)
    stop = client.prompt(session.id, [acp.text_block("Think about the rigging plan")])
    with pytest.raises(TimeoutError):
        stop.result(0.5)
    client.cancel(session.id)
    assert stop.result(WAIT) == "cancelled"


def test_cancel_answers_an_open_permission_as_cancelled_first(started, tmp_path):
    client, seen = started()
    session = session_of(client, tmp_path)
    stop = client.prompt(session.id, [acp.text_block("Create a file named docrepo-try.txt in the folder try, containing the word test.")])
    for _ in range(200):
        if client.open_permissions():
            break
        threading.Event().wait(0.05)
    assert client.open_permissions(session.id) == ["perm-1"]
    client.cancel(session.id)
    assert stop.result(WAIT) == "cancelled" and client.open_permissions() == []
    assert client.answer_permission("perm-1", "allow-once") is False  # answered already


def test_a_crash_mid_turn_calls_on_closed_with_its_exit_code(started, tmp_path):
    client, seen = started("--fake-crash")
    session = session_of(client, tmp_path)
    stop = client.prompt(session.id, [acp.text_block("Hello")])
    with pytest.raises(acp.AcpError) as e:
        stop.result(WAIT)
    assert e.value.code == acp.CLOSED
    assert seen.closed_event.wait(WAIT) and seen.closed == [1]
    assert [u.text for u in seen.updates if isinstance(u, acp.MessageChunk)] == ["Re"]  # what came is kept


def test_a_bad_line_from_the_cli_is_skipped(started, tmp_path):
    client, _seen = started("--fake-bad-line")
    session_of(client, tmp_path)
    assert client.bad_lines == 1


def test_the_stand_ins_request_for_a_file_gets_method_not_found(started, tmp_path):
    client, seen = started()
    session = session_of(client, tmp_path)
    assert client.prompt(session.id, [acp.text_block("Ask for a file")]).result(WAIT) == "end_turn"
    assert [u.text for u in seen.updates if isinstance(u, acp.MessageChunk)] == ["error -32601"]


def test_load_replays_and_resume_doesnt(started, tmp_path):
    client, seen = started()
    client.initialize("5.250", timeout=WAIT)
    assert client.resume_session("sess-1", tmp_path, timeout=WAIT) == {}
    assert seen.updates == []
    assert client.load_session("sess-1", tmp_path, timeout=WAIT) == {}
    assert [u.kind for u in seen.updates] == ["user_message_chunk", "agent_message_chunk"]


def test_not_signed_in_shows_as_an_auth_method_and_a_refused_session(started, tmp_path):
    client, _seen = started("--fake-auth")
    assert len(client.initialize("5.250", timeout=WAIT).auth_methods) == 1
    with pytest.raises(acp.AcpError) as e:
        client.new_session(tmp_path, timeout=WAIT)
    assert e.value.code == -32000


def test_close_cancels_open_permissions_and_ends_the_cli(started, tmp_path):
    client, seen = started()
    session = session_of(client, tmp_path)
    client.prompt(session.id, [acp.text_block("Create a file named docrepo-try.txt in the folder try, containing the word test.")])
    for _ in range(200):
        if client.open_permissions():
            break
        threading.Event().wait(0.05)
    client.close()
    assert client.open_permissions() == [] and seen.closed_event.wait(WAIT) and seen.closed == [0]


def test_an_unknown_agent_ends_before_initialize_answers(started, tmp_path):
    client, seen = started(agent="docrepo-no-such-agent")
    with pytest.raises(acp.AcpError) as e:
        client.initialize("5.250", timeout=WAIT)
    assert e.value.code == acp.CLOSED and seen.closed_event.wait(WAIT) and seen.closed == [1]
