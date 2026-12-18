"""``python -m docrepo agent-try`` (release 5.250, the agent window plan's decisions 1121 and 1122), against the stand-in
Copilot CLI, ``tests/fake_copilot.py``: every step's lines, and no reply's text, path or name in them. Since release 5.288
(MW4, one VS Code window for every agent; the design workspace's ``docs/mods/one-window-plan.md``, decision 1406) it
starts the CLI at the data root, where every agent is, writing the data root's agent files first."""
from __future__ import annotations

import os
from datetime import datetime

import pytest
from copilot_standin import use_standin

from docrepo import agent_files, agent_pack, agent_try, cli, copilot_cli
from docrepo.config import Settings
from docrepo.safe_fs import SafeFS

NOW = datetime(2026, 12, 8, 9, 30)


@pytest.fixture
def tried(data_root, monkeypatch):
    """Run agent-try on a made-up data root with the stand-in behaving as asked; the report's lines."""

    def run(*behaviour, step_seconds=agent_try.STEP_SECONDS):
        use_standin(monkeypatch, *behaviour)
        return agent_try.run(Settings(), data_root, SafeFS([data_root]), NOW, step_seconds=step_seconds)

    return run


def section(lines, n):
    """One step's lines, its heading to the next."""
    start = next(i for i, line in enumerate(lines) if line.startswith(f"## {n}."))
    end = next((i for i, line in enumerate(lines) if i > start and line.startswith("## ")), len(lines))
    return lines[start:end]


def has(lines, n, start):
    return any(line.startswith(start) for line in section(lines, n))


def test_every_step_against_the_stand_in(tried, data_root):
    lines = tried()
    assert lines[0] == "# agent-try" and lines[2].startswith("- DocRepo ") and "2026-12-08 09:30" in lines[2]
    assert any(line.startswith("- The data root's agent files: ") and "written" in line for line in lines)
    assert (data_root / ".github" / "agents" / "meeting-normalize.agent.md").is_file()  # the data root's (release 5.288)
    assert not agent_pack.root_of(data_root).exists()  # nothing written in the agent's folder
    assert section(lines, 1)[2:4] == ["- Found: a .exe, from PATH", "- Version: 0.0.1"]
    two = section(lines, 2)
    assert two[2].startswith("- Answered in ") and two[2].endswith(" ms: protocol version 1")
    assert two[3:8] == ["- The agent: fake-copilot 0.0.1", "- loadSession: yes",
                        "- promptCapabilities: audio no, embeddedContext yes, image yes", "- sessionCapabilities: list, resume",
                        "- authMethods: 0"]
    three = section(lines, 3)
    assert three[2].startswith("- Made in ") and three[3:6] == [
        "- Modes: agent, plan", "- Config options: yes", "- Its answer's keys: configOptions, modes, sessionId"]
    four = section(lines, 4)
    assert four[2].startswith("- The first words after ") and four[3].startswith("- The end after ")
    assert four[4:7] == ["- stopReason: end_turn",
                         "- Updates: a_kind_from_the_future 1, agent_message_chunk 3, agent_thought_chunk 1, "
                         "available_commands_update 1, plan 1, tool_call 1, tool_call_update 1",
                         '- The reply was "ready": yes']
    assert section(lines, 5)[2:8] == [
        "- Asked: yes, 1 time", '- Request 1\'s options: allow_once "Allow once", allow_always "Always allow", reject_once "Reject"',
        "- Request 1's answer: reject_once", section(lines, 5)[5], "- stopReason: end_turn",
        "- The try file (try\\docrepo-try.txt in the data root) afterwards: not there"]
    assert section(lines, 5)[5].startswith("- The end after ")
    assert section(lines, 6)[2:4] == ["- --agent meeting-normalize: initialised and made a session; modes agent, plan",
                                      "- --agent docrepo-no-such-agent: failed: Copilot CLI ended (exit code 1), before answering"]
    seven = section(lines, 7)
    assert seven[2] == "- Offered: loadSession yes, sessionCapabilities.resume yes"
    assert seven[3].startswith("- session/resume: worked in ") and seven[3].endswith("; 0 updates before its answer (none)")
    assert seven[4].startswith("- session/load: worked in ") and seven[4].endswith(
        "; 2 updates replayed (agent_message_chunk 1, user_message_chunk 1)")
    eight = section(lines, 8)
    assert eight[2].startswith("- Exit code 0 after ") and eight[3:5] == [
        "- JSON lines' types: assistant.message 1, assistant.message_delta 2, result 1, session.start 1",
        "- Lines that aren't JSON: 0"]
    nine = section(lines, 9)
    assert nine[2:12] == ["- step 2: 0 lines", "- step 3: 0 lines", "- step 4: 0 lines", "- step 5: 0 lines",
                          "- step 6, meeting-normalize: 0 lines", "- step 6, docrepo-no-such-agent: 1 line",
                          "- step 7, resume: 0 lines", "- step 7, load: 0 lines", "- step 8: 0 lines",
                          "- ACP lines that weren't JSON, every step: 0"]


def test_the_report_holds_no_reply_path_or_name(tried, data_root):
    text = "\n".join(tried("--fake-stderr=2"))
    for word in ("Ready.", "ready.", "answered", "Looking", "Read README.md", "sess-1", "No agent named", "stand-in note",
                 str(data_root), str(data_root.parent), ":\\", "README", "Create docrepo-try"):
        assert word not in text, word
    for var in ("USERNAME", "COMPUTERNAME"):
        value = os.environ.get(var, "")
        if len(value) >= 3:
            assert value.lower() not in text.lower(), var
    assert "- step 2: 2 lines" in text  # counts only


def test_the_cli_starts_at_the_data_root_where_the_agents_are(tried, data_root, monkeypatch):
    """Release 5.288 (decision 1406): every start's folder, the session's too, is the data root, where the meeting agents
    and the reader and sorter are; the agent's folder isn't made."""
    starts, sessions = [], []
    start, new_session = copilot_cli.start, agent_try.acp.Client.new_session

    def spy_start(found, args, cwd):
        starts.append(cwd)
        return start(found, args, cwd)

    def spy_session(self, cwd, *args, **kwargs):
        sessions.append(cwd)
        return new_session(self, cwd, *args, **kwargs)

    monkeypatch.setattr(copilot_cli, "start", spy_start)
    monkeypatch.setattr(agent_try.acp.Client, "new_session", spy_session)
    tried()
    assert starts and all(cwd == data_root for cwd in starts)
    assert sessions and all(cwd == data_root for cwd in sessions)
    for name in agent_files.templates():
        assert (data_root / name).is_file(), name
    assert not agent_pack.root_of(data_root).exists()


def test_the_agents_folders_old_files_are_retired_first(tried, data_root):
    folder = agent_pack.root_of(data_root)
    fs = SafeFS([data_root])
    for name in agent_pack.OLD_FILES:
        fs.write_text(folder / name, "old\n")
    tried()
    assert all(agent_pack.is_retired(folder / name) for name in agent_pack.OLD_FILES)


def test_no_reject_offered_is_answered_by_cancelling(tried):
    five = section(tried("--fake-no-reject"), 5)
    assert "- Request 1's answer: cancelled, as no reject_once was offered" in five
    assert "- stopReason: cancelled" in five


def test_a_write_without_asking_is_said_and_the_file_stays(tried, data_root):
    five = section(tried("--fake-writes"), 5)
    assert "- Asked: no" in five
    assert any(line.startswith("- The try file afterwards: there. Copilot wrote it without asking") for line in five)
    path = data_root / "try" / "docrepo-try.txt"  # where the CLI starts: the data root since release 5.288
    assert path.read_text(encoding="utf-8") == "test"  # DocRepo deletes nothing
    again = section(tried("--fake-writes"), 5)
    assert any(line.startswith("- The try file afterwards: there, as it was before this run") for line in again)


def test_no_answer_to_initialize_skips_steps_3_to_7(tried):
    lines = tried("--fake-silent", step_seconds=1)
    assert "- Failed: no answer within 1 s" in section(lines, 2)
    assert "- Not run: step 2 couldn't initialise" in lines
    assert not any(line.startswith(("## 4.", "## 5.", "## 7.")) for line in lines)
    assert has(lines, 8, "- Exit code 0 after ") and has(lines, 9, "- step 2: 0 lines")


def test_a_turn_that_doesnt_end_is_cancelled_and_said(tried):
    lines = tried("--fake-hang", step_seconds=1.5)
    assert "- No end within 1.5 s: DocRepo cancelled the turn, then it ended: cancelled" in section(lines, 4)
    assert "- No words came" in section(lines, 4)
    assert "- Not tried: step 4's turn made no session that ended" in section(lines, 7)


def test_neither_load_nor_resume_offered(tried):
    seven = section(tried("--fake-no-load"), 7)
    assert seven[2:4] == ["- Offered: loadSession no, sessionCapabilities.resume no", "- Not tried: neither is offered"]


def test_not_signed_in(tried):
    lines = tried("--fake-auth")
    assert "- authMethods: 1" in section(lines, 2)
    assert "- Failed: error -32000: Authentication required" in section(lines, 3)


def test_a_crash_mid_turn_is_a_failure_in_words(tried):
    assert "- Failed: Copilot CLI ended (exit code 1), before answering" in section(tried("--fake-crash"), 4)


def test_not_found_runs_step_one_only(data_root):
    lines = agent_try.run(Settings(), data_root, SafeFS([data_root]), NOW)
    assert section(lines, 1)[2] == "- Not found: Settings names no Copilot CLI, and copilot isn't on PATH"
    assert "Steps 2 to 9 not run: Copilot CLI wasn't found." in lines


def test_plain_takes_out_paths_addresses_tokens_and_names(monkeypatch):
    monkeypatch.setenv("USERNAME", "dana.k")
    said = ("Agent dana.k not found in C:\\Users\\dana.k\\.copilot\\agents or /home/dana/.copilot/agents, see "
            "https://example.com/help?x=1 or \\\\files01\\share\\x; token ghp_ABCdef123456; mail dana@example.com")
    text = agent_try.plain(said, 500)
    for gone in ("dana", "C:\\", "/home", "example.com", "files01", "ghp_"):
        assert gone not in text, gone
    assert "<path>" in text and "<address>" in text and "<token>" in text
    assert agent_try.plain("https://agentclientprotocol.com/protocol/session-modes#agent") == "<address>#agent"
    assert agent_try.plain("x" * 200, 10) == "x" * 9 + "…"


def test_how_it_failed_in_words():
    assert agent_try.how_it_failed(TimeoutError(), 60) == "no answer within 60 s"
    assert agent_try.how_it_failed(FileNotFoundError(2, "gone")) == "Windows couldn't start it (FileNotFoundError)"


# ---- the command ----
@pytest.fixture
def root(tmp_path):
    root = tmp_path / "DocRepoData"
    assert cli.main(["--data-root", str(root), "init"]) == 0
    return root


def kept(root):
    return sorted((root / "System" / "diagnostics").glob("agent-try *.md"))


def test_the_command_prints_and_keeps_the_report(root, monkeypatch, capsys):
    use_standin(monkeypatch)
    assert cli.main(["--data-root", str(root), "agent-try"]) == 0
    out = capsys.readouterr().out
    assert "Trying Copilot CLI with fixed made-up prompts" in out and "# agent-try" in out and "Kept as" in out
    [report] = kept(root)
    text = report.read_text(encoding="utf-8")
    assert "## 9. Error output" in text and str(root) not in text


def test_the_command_without_copilot_says_so_and_ends(root, capsys):
    assert cli.main(["--data-root", str(root), "agent-try"]) == 1
    assert "agent-try needs Windows and Copilot CLI: copilot wasn't found on PATH" in capsys.readouterr().err
    assert kept(root) == []


def test_the_command_needs_windows(root, monkeypatch, capsys):
    use_standin(monkeypatch)
    monkeypatch.setattr(agent_try, "runs_here", lambda: False)
    assert cli.main(["--data-root", str(root), "agent-try"]) == 1
    assert capsys.readouterr().err.strip() == "agent-try needs Windows and Copilot CLI."


def test_the_command_needs_the_data_root_set_up(tmp_path, monkeypatch, capsys):
    use_standin(monkeypatch)
    assert cli.main(["--data-root", str(tmp_path / "nothing"), "agent-try"]) == 1
    assert "isn't set up yet" in capsys.readouterr().err


def test_the_stand_in_is_what_starts(monkeypatch):
    """Every start in these tests is the stand-in, never the real program."""
    found = use_standin(monkeypatch)
    assert copilot_cli.resolve() is found and "fake_copilot.py" in found.command()[2]
