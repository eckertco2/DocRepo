"""Copilot CLI found, its command line and its start (release 5.250, the agent window plan's decisions 1115, 1117 and
1120). Only the stand-in, ``tests/fake_copilot.py``, is ever started; the real program never is."""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest
from copilot_standin import standin

from docrepo import copilot_cli
from docrepo.copilot_cli import resolve as real_resolve  # conftest makes copilot_cli.resolve find nothing


# ---- finding it ----
def test_the_setting_names_the_program(tmp_path):
    program = tmp_path / "copilot.exe"
    program.write_bytes(b"")
    found = real_resolve(SimpleNamespace(copilot_cli=f'"{program}"'))
    assert found == copilot_cli.Found(str(program), "exe", "Settings")


def test_a_setting_that_isnt_a_program_or_isnt_there_finds_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    script = tmp_path / "copilot.ps1"
    script.write_text("", encoding="utf-8")
    assert real_resolve(SimpleNamespace(copilot_cli=str(script))) is None
    assert real_resolve(SimpleNamespace(copilot_cli=str(tmp_path / "missing.exe"))) is None
    assert real_resolve(SimpleNamespace(copilot_cli="copilot.exe")) is None  # a full path only


@pytest.mark.skipif(os.name != "nt", reason="PATHEXT is Windows'")
def test_on_path_an_npm_cmd_is_found_before_its_shell_script(tmp_path, monkeypatch):
    for name in ("copilot", "copilot.ps1", "copilot.cmd"):  # as an npm install makes them
        (tmp_path / name).write_text("", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path))
    found = real_resolve(SimpleNamespace(copilot_cli=None))
    assert found is not None and found.kind == "cmd" and found.source == "PATH"
    assert found.path.lower().endswith("copilot.cmd")


@pytest.mark.skipif(os.name != "nt", reason="PATHEXT is Windows'")
def test_on_path_an_exe_is_found_and_settings_may_be_none(tmp_path, monkeypatch):
    (tmp_path / "copilot.exe").write_bytes(b"")
    monkeypatch.setenv("PATH", str(tmp_path))
    found = real_resolve(None)
    assert found is not None and found.kind == "exe" and found.command() == [found.path]


def test_neither_a_setting_nor_path_finds_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert real_resolve(SimpleNamespace(copilot_cli="")) is None
    assert real_resolve(SimpleNamespace()) is None


def test_the_tests_never_find_the_real_program():
    assert copilot_cli.resolve(SimpleNamespace(copilot_cli=None)) is None


# ---- the command line ----
@pytest.mark.parametrize("bad", ["a b", "-x", "a;b", "..\\x", "", "a&b", "a|b", "a\n", "x/y", "%PATH%", "é"])
def test_an_agent_id_is_checked(bad):
    with pytest.raises(copilot_cli.NotAnAgentId):
        copilot_cli.check_agent_id(bad)


@pytest.mark.parametrize("good", ["meeting-normalize", "Consultant_2", "a.b", "org--reviewer", "x"])
def test_good_agent_ids_pass_unchanged(good):
    assert copilot_cli.check_agent_id(good) == good


def test_acp_args_are_fixed_words_and_a_checked_id():
    assert copilot_cli.acp_args() == ["--acp", "--stdio"]
    assert copilot_cli.acp_args("meeting-normalize") == ["--acp", "--stdio", "--agent", "meeting-normalize"]
    with pytest.raises(copilot_cli.NotAnAgentId):
        copilot_cli.acp_args("--allow-all-tools")
    for args in (copilot_cli.acp_args(), copilot_cli.acp_args("x"), copilot_cli.fallback_try_args()):
        assert copilot_cli.check_args(args) == args


def test_no_limit_and_no_allowance_is_ever_passed():
    """Decision 1117: none of the CLI's limiting options, and none of its blanket allowances."""
    words = set(copilot_cli.FIXED_WORDS)
    for option in ("--available-tools", "--excluded-tools", "--deny-tool", "--deny-url", "--allow-all-tools", "--allow-all",
                   "--yolo", "--allow-tool"):
        assert option not in words
        with pytest.raises(ValueError):
            copilot_cli.check_args(["--acp", "--stdio", option])


def test_a_prompt_never_reaches_the_command_line():
    with pytest.raises(ValueError):
        copilot_cli.check_args(["-p", "What's due on P-204A?"])
    with pytest.raises(ValueError):
        copilot_cli.start(standin(), ["--acp", "--stdio", "Summarise the rigging plan"], None)
    assert copilot_cli.fallback_try_args() == ["-p", "Reply with the single word: ready", "-s", "--output-format", "json"]


# ---- starting and ending ----
def test_version_reads_the_number(tmp_path):
    assert copilot_cli.version(standin()) == "0.0.1"


def test_version_of_a_program_that_fails_is_none(tmp_path):
    assert copilot_cli.version(copilot_cli.Found(str(tmp_path / "missing.exe"), "exe")) is None


def test_start_gives_binary_pipes_and_end_ends_it(tmp_path):
    process = copilot_cli.start(standin("--fake-stderr=3"), copilot_cli.acp_args(), tmp_path)
    process.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1}}\n')
    process.stdin.flush()
    line = process.stdout.readline()
    assert line.startswith(b"{") and b'"protocolVersion": 1' in line
    assert process.end() == 0  # its standard input closed: it ends by itself
    assert process.poll() == 0 and process.stderr_count == 3
    assert process.stderr_tail() == ["stand-in note 1", "stand-in note 2", "stand-in note 3"]
    assert process.stderr_tail(1) == ["stand-in note 3"] and process.stderr_tail(0) == []


def test_end_kills_one_that_doesnt_end_by_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(copilot_cli, "END_WAIT", 0.5)
    process = copilot_cli.start(standin(), copilot_cli.acp_args(), tmp_path)
    process.close_stdin = lambda: None  # as if its standard input could not be closed
    assert process.end() not in (None, 0)
    assert process.poll() is not None


def test_only_fifty_error_lines_are_kept(tmp_path):
    process = copilot_cli.start(standin("--fake-stderr=70"), ["--version"], tmp_path)
    assert process.end() == 0
    assert process.stderr_count == 70 and len(process.stderr_tail()) == 50
    assert process.stderr_tail()[0] == "stand-in note 21"


def test_an_agent_the_stand_in_doesnt_know_ends_it_at_once(tmp_path):
    process = copilot_cli.start(standin(), copilot_cli.acp_args("docrepo-no-such-agent"), tmp_path)
    assert process.wait(30) == 1
    process.end()
    assert process.stderr_tail() == ["No agent named docrepo-no-such-agent was found."]


def test_the_stand_in_is_this_repos_python():
    assert standin().command()[:2] == [sys.executable, "-I"]
