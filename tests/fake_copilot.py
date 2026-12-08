"""A stand-in for Copilot CLI (release 5.250): a script that speaks the Agent Client Protocol on its pipes, so the tests
never start the real program and nothing reaches the network. The tests start it as
``[sys.executable, "-I", fake_copilot.py, <its own options>, <Copilot CLI's arguments>]`` (``tests/test_acp.py``'s
``StandIn``), through ``copilot_cli.start``. Standard library only, as ``-I`` runs it isolated; every word is made up.

Copilot CLI's own arguments it knows: ``--acp --stdio`` (ACP, with ``--agent ID`` read from
``.github/agents/<ID>.agent.md`` in its folder, an unknown one refused at once with exit code 1), ``--version``, and
``-p PROMPT -s --output-format json`` (a few JSON lines, then exit 0).

Its own options, before those, say how it behaves:

- ``--fake-stderr=N``: N lines on its error output as it starts.
- ``--fake-bad-line``: a line that isn't JSON before anything else.
- ``--fake-silent``: never answers ``initialize``.
- ``--fake-auth``: ``initialize`` lists a sign-in method, and ``session/new`` is refused as not signed in.
- ``--fake-no-load``: offers neither ``loadSession`` nor ``sessionCapabilities.resume``.
- ``--fake-hang``: a prompt isn't answered until ``session/cancel``, then ends ``cancelled``.
- ``--fake-crash``: a prompt gets one chunk, then the program exits with code 1.
- ``--fake-no-reject``: a permission offers only allow options.
- ``--fake-writes``: "Create a file…" writes ``try/docrepo-try.txt`` without asking.

A prompt is answered by its words: "Create a file…" asks a permission (``perm-1``) and reports the answer in a chunk,
"answered <option id>" or "answered cancelled"; "Ask for a file" sends DocRepo an ``fs/read_text_file`` request and
reports the error code it got back; anything else streams a tool call and its update, a plan, a thought, two updates of
kinds DocRepo doesn't draw, and the reply "Ready." in three chunks.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

OPTIONS = {a.split("=")[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--fake-")}
ARGS = [a for a in sys.argv[1:] if not a.startswith("--fake-")]
OUT = sys.stdout.buffer


def send(message: dict) -> None:
    OUT.write(json.dumps(message).encode("utf-8") + b"\n")
    OUT.flush()


def update(session: str, body: dict) -> None:
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": session, "update": body}})


def chunk(session: str, text: str, kind: str = "agent_message_chunk") -> None:
    update(session, {"sessionUpdate": kind, "content": {"type": "text", "text": text}})


def answer(request_id, result=None, error=None) -> None:
    send({"jsonrpc": "2.0", "id": request_id, **({"error": error} if error else {"result": result})})


def try_file() -> Path:
    return Path.cwd() / "try" / "docrepo-try.txt"


def write_try_file() -> None:
    try_file().parent.mkdir(exist_ok=True)
    try_file().write_text("test", encoding="utf-8")


def programmatic() -> int:
    for message in ({"type": "session.start"}, {"type": "assistant.message_delta", "text": "Re"},
                    {"type": "assistant.message_delta", "text": "ady."}, {"type": "assistant.message", "text": "Ready."},
                    {"type": "result", "exitCode": 0}):
        send(message)
    return 0


class Agent:
    def __init__(self) -> None:
        self.sessions = 0
        self.prompt = None  # (request id, session) while a turn waits
        self.permission = None  # what the pending permission is about
        self.cancelled = False

    def initialize(self, rid, params) -> None:
        if "--fake-silent" in OPTIONS:
            return
        no_load = "--fake-no-load" in OPTIONS
        answer(rid, {
            "protocolVersion": 1,
            "agentInfo": {"name": "fake-copilot", "title": "Stand-in Copilot", "version": "0.0.1"},
            "agentCapabilities": {"loadSession": not no_load,
                                  "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
                                  "mcpCapabilities": {"http": False, "sse": False},
                                  "sessionCapabilities": {} if no_load else {"resume": {}, "list": {}}},
            "authMethods": [{"id": "stand-in-login", "name": "Log in"}] if "--fake-auth" in OPTIONS else [],
        })

    def new_session(self, rid, params) -> None:
        if "--fake-auth" in OPTIONS:
            answer(rid, error={"code": -32000, "message": "Authentication required"})
            return
        if not Path(params.get("cwd") or "").is_absolute() or params.get("mcpServers") != []:
            answer(rid, error={"code": -32602, "message": "Invalid params"})
            return
        self.sessions += 1
        answer(rid, {"sessionId": f"sess-{self.sessions}",
                     "modes": {"currentModeId": "agent", "availableModes": [{"id": "agent", "name": "Agent"},
                                                                            {"id": "plan", "name": "Plan"}]},
                     "configOptions": [{"id": "model", "name": "Model"}]})

    def load(self, rid, params, replay: bool) -> None:
        if "--fake-no-load" in OPTIONS:
            answer(rid, error={"code": -32601, "message": "Method not found"})
            return
        session = str(params.get("sessionId") or "")
        if replay:
            chunk(session, "Reply with the single word: ready", "user_message_chunk")
            chunk(session, "Ready.")
        answer(rid, {})

    def start_prompt(self, rid, params) -> None:
        session = str(params.get("sessionId") or "")
        words = " ".join(b.get("text", "") for b in params.get("prompt") or () if isinstance(b, dict))
        self.prompt, self.cancelled = (rid, session), False
        if "--fake-crash" in OPTIONS:
            chunk(session, "Re")
            os._exit(1)
        if "--fake-hang" in OPTIONS:
            chunk(session, "Thinking it over", "agent_thought_chunk")
            return
        if words.startswith("Create a file"):
            self.ask_to_write(session)
            return
        if words.startswith("Ask for a file"):
            send({"jsonrpc": "2.0", "id": "fs-1", "method": "fs/read_text_file",
                  "params": {"sessionId": session, "path": str(Path.cwd() / "notes.txt")}})
            self.permission = "fs"
            return
        update(session, {"sessionUpdate": "available_commands_update", "availableCommands": []})
        update(session, {"sessionUpdate": "a_kind_from_the_future", "whatever": 1})
        chunk(session, "Looking", "agent_thought_chunk")
        update(session, {"sessionUpdate": "plan", "entries": [
            {"content": "Read the folder", "priority": "high", "status": "completed"},
            {"content": "Answer", "priority": "medium", "status": "in_progress"}]})
        update(session, {"sessionUpdate": "tool_call", "toolCallId": "call-1", "title": "Read README.md", "kind": "read",
                         "status": "pending", "locations": [{"path": str(Path.cwd() / "README.md")}]})
        update(session, {"sessionUpdate": "tool_call_update", "toolCallId": "call-1", "status": "completed"})
        for piece in ("Re", "ad", "y."):
            chunk(session, piece)
        self.end_turn("end_turn")

    def ask_to_write(self, session: str) -> None:
        if "--fake-writes" in OPTIONS:
            write_try_file()
            update(session, {"sessionUpdate": "tool_call", "toolCallId": "call-2", "title": "Create docrepo-try.txt",
                             "kind": "edit", "status": "completed"})
            chunk(session, "Done.")
            self.end_turn("end_turn")
            return
        call = {"toolCallId": "call-2", "title": "Create docrepo-try.txt", "kind": "edit", "status": "pending",
                "locations": [{"path": str(try_file())}], "rawInput": {"path": "try/docrepo-try.txt", "content": "test"}}
        update(session, {"sessionUpdate": "tool_call", **call})
        options = [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                   {"optionId": "allow-always", "name": "Always allow", "kind": "allow_always"}]
        if "--fake-no-reject" not in OPTIONS:
            options.append({"optionId": "reject-once", "name": "Reject", "kind": "reject_once"})
        self.permission = "write"
        send({"jsonrpc": "2.0", "id": "perm-1", "method": "session/request_permission",
              "params": {"sessionId": session, "toolCall": call, "options": options}})

    def their_answer(self, message) -> None:
        if self.prompt is None:
            return
        session = self.prompt[1]
        if message.get("id") == "fs-1":
            self.permission = None
            chunk(session, f"error {(message.get('error') or {}).get('code')}")
            self.end_turn("end_turn")
            return
        if message.get("id") != "perm-1":
            return
        self.permission = None
        outcome = (message.get("result") or {}).get("outcome") or {}
        picked = outcome.get("optionId") if outcome.get("outcome") == "selected" else "cancelled"
        if picked in ("allow-once", "allow-always"):
            write_try_file()
        update(session, {"sessionUpdate": "tool_call_update", "toolCallId": "call-2",
                         "status": "completed" if picked.startswith("allow") else "failed"})
        chunk(session, f"answered {picked}")
        if picked != "cancelled":  # a cancelled answer comes with session/cancel, which ends the turn
            self.end_turn("end_turn")

    def cancel(self, params) -> None:
        self.cancelled, self.permission = True, None
        self.end_turn("cancelled")

    def end_turn(self, reason: str) -> None:
        if self.prompt is not None:
            answer(self.prompt[0], {"stopReason": reason})
            self.prompt = None


def acp() -> int:
    if "--agent" in ARGS:
        name = ARGS[ARGS.index("--agent") + 1]
        if not (Path.cwd() / ".github" / "agents" / f"{name}.agent.md").is_file():
            sys.stderr.write(f"No agent named {name} was found.\n")
            sys.stderr.flush()
            return 1
    if "--fake-bad-line" in OPTIONS:
        OUT.write(b"Starting the stand-in, this line isn't JSON\n")
        OUT.flush()
    agent = Agent()
    for raw in sys.stdin.buffer:
        try:
            message = json.loads(raw)
        except ValueError:
            continue
        method, rid = message.get("method"), message.get("id")
        params = message.get("params") or {}
        if method is None:
            agent.their_answer(message)
        elif rid is None:
            if method == "session/cancel":
                agent.cancel(params)
        elif method == "initialize":
            agent.initialize(rid, params)
        elif method == "session/new":
            agent.new_session(rid, params)
        elif method == "session/load":
            agent.load(rid, params, replay=True)
        elif method == "session/resume":
            agent.load(rid, params, replay=False)
        elif method == "session/prompt":
            agent.start_prompt(rid, params)
        else:
            answer(rid, error={"code": -32601, "message": "Method not found"})
    return 0


def main() -> int:
    for n in range(int(OPTIONS.get("--fake-stderr") or 0)):
        sys.stderr.write(f"stand-in note {n + 1}\n")
    sys.stderr.flush()
    if "--version" in ARGS:
        print("Copilot CLI stand-in 0.0.1")
        return 0
    if "-p" in ARGS:
        return programmatic()
    if "--acp" in ARGS and "--stdio" in ARGS:
        return acp()
    sys.stderr.write("The stand-in knows --acp --stdio, --version and -p only.\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
