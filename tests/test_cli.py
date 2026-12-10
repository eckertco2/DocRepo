"""The command line."""
from __future__ import annotations

import re

import pytest
from conftest import example_block, table_lines, vector_lines

from docrepo import config
from docrepo.cli import main


def test_init_then_where(tmp_path, capsys):
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    assert (root / "Config" / "settings.json").exists()
    assert (root / "System" / "logs" / "docrepo.log").exists()
    assert main(["--data-root", str(root), "where"]) == 0
    out = capsys.readouterr().out
    assert str(root) in out and "Status: ready" in out


def test_set_data_root_is_remembered(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "CODE_DIR", tmp_path / "code")
    root = tmp_path / "DocRepoData"
    assert main(["set-data-root", str(root)]) == 0
    assert config.read_location() == root
    assert main(["init"]) == 0
    assert (root / "Tasks").is_dir()


def test_set_data_root_refuses_onedrive(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "CODE_DIR", tmp_path / "code")
    monkeypatch.setenv("OneDrive", str(tmp_path / "OneDrive"))
    assert main(["set-data-root", str(tmp_path / "OneDrive" / "Data")]) == 1
    assert "OneDrive" in capsys.readouterr().err
    assert config.read_location() is None


def test_set_data_root_refuses_the_code_folder(capsys):
    assert main(["set-data-root", str(config.CODE_DIR / "data")]) == 1
    assert "code folder" in capsys.readouterr().err


def test_commands_explain_a_missing_data_root(capsys):
    assert main(["init"]) == 1
    assert "set-data-root" in capsys.readouterr().err


def test_init_creates_the_database(tmp_path):
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    assert (root / "System" / "docs.db").exists()


def test_load_sample_then_rebuild_and_report(tmp_path, capsys):
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    assert main(["--data-root", str(root), "load-sample"]) == 0
    contents = (root / "Contents.md").read_text(encoding="utf-8")
    assert "Stock headings: Background, Path forward, Decisions and Open questions." in contents  # release 5.169
    assert contents == example_block("Contents.md")  # the mockup's examples.md has the line too since release 5.167
    assert (root / "Tasks" / "T000010" / "Task.md").read_text(encoding="utf-8") == example_block("Tasks/T000010/Task.md")
    assert (root / "Captures" / "2026" / "10" / "C000024" / "capture.md").exists()
    assert (root / "Documents" / "D000002" / "extracted.txt").exists()
    assert config.Settings.load(root).me == "P001"
    capsys.readouterr()
    assert main(["--data-root", str(root), "rebuild", "--as-of", "2026-10-08 09:00"]) == 0
    assert "wrote 0 changed pages" in capsys.readouterr().out
    assert main(["--data-root", str(root), "report", "--as-of", "2026-10-08", "--week", "2026-10-21"]) == 0
    out = capsys.readouterr().out
    assert table_lines(out) == vector_lines("Capacity: scheduled hours per person and week", "Paths")
    log_text = (root / "System" / "logs" / "docrepo.log").read_text(encoding="utf-8")
    assert "load-sample" in log_text and "Reactor" not in log_text  # IDs and counts only, no content


def test_load_sample_refuses_a_data_root_with_data(tmp_path, capsys):
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    assert main(["--data-root", str(root), "load-sample"]) == 0
    assert main(["--data-root", str(root), "load-sample"]) == 1
    assert "already holds data" in capsys.readouterr().err


def test_commands_need_init_first(tmp_path, capsys):
    assert main(["--data-root", str(tmp_path / "Nothing"), "report"]) == 1
    assert "Run: python -m docrepo init" in capsys.readouterr().err
    assert not (tmp_path / "Nothing").exists()


def test_try_write_allows_inside_and_refuses_outside(tmp_path):
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    assert main(["--data-root", str(root), "try-write", str(root / "test.txt")]) == 0
    assert main(["--data-root", str(root), "try-write", str(tmp_path / "outside.txt")]) == 1
    assert not (tmp_path / "outside.txt").exists()
    log_text = (root / "System" / "logs" / "docrepo.log").read_text(encoding="utf-8")
    assert "Write refused" in log_text


# ---- release 5.262 (the design workspace's docs/mods/email-intake-plan.md, release A, decisions 1189 to 1193):
# ---- email-intake --try, on a made-up mailbox (tests/intake_fakes.py); classic Outlook isn't on this computer
SUBJECTS = ("Crane booking for the north bay", "Seal flush quote", "Rigging plan, revision C")
SENDERS = ("Ann Example", "Priya Example", "Dana Example")
ADDRESSES = ("ann@example.com", "priya@example.com", "sam@example.com")
FOLDER_NAMES = ("Alpha", "Missing", "projects")
LABELS = ("Inbox", "Sent Items", "folder 1", "folder 2")


def _msg(subject: str, sender: str, smtp: str, attach: bool = False) -> bytes:
    from msg_builder import FakeAttachment, FakeEmail, FakeRecipient, build

    return build(FakeEmail(subject=subject, sender=sender, sender_smtp=smtp, recipients=[FakeRecipient()],
                           attachments=[FakeAttachment("Lift plan.pdf", b"%PDF-1.4 made up")] if attach else []))


def _mailbox():
    """An Inbox of three emails and a meeting request, one email Outlook won't copy; Sent Items with one; and
    Projects\\Alpha with one whose copy isn't a .msg at all."""
    from datetime import datetime, timedelta

    from intake_fakes import FolderItem, MailApp, MailFolder, com_error

    now = datetime.now()
    inbox = MailFolder("Inbox", [
        FolderItem(now - timedelta(hours=1), entry="E1", data=_msg(SUBJECTS[0], SENDERS[0], ADDRESSES[0], attach=True)),
        FolderItem(now - timedelta(hours=2), kind=53),
        FolderItem(now - timedelta(hours=3), entry="E3", refuse_copy=com_error(-2147352567, inner=-2147467260)),
        FolderItem(now - timedelta(days=2, hours=1), entry="E4", data=_msg(SUBJECTS[1], SENDERS[1], ADDRESSES[1]))])
    sent = MailFolder("Sent Items", [FolderItem(now - timedelta(hours=5), "SentOn", entry="S1",
                                                data=_msg(SUBJECTS[2], SENDERS[2], ADDRESSES[2]))], time_field="SentOn")
    alpha = MailFolder("Alpha", [FolderItem(now - timedelta(days=1), entry="A1", data=b"not a .msg at all")])
    return MailApp(inbox, sent, MailFolder("Projects", subfolders=[alpha]))


def _rows(text: str) -> dict[str, list[str]]:
    """The first table's rows, by folder label."""
    out: dict[str, list[str]] = {}
    for line in text.split("## Times and sizes")[0].splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if line.startswith("| ") and cells[0] in LABELS:
            out[cells[0]] = cells[1:]
    return out


def _files(root):
    """The data root's files, but docs.db's own (it's read through a read-only connection)."""
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not p.name.startswith("docs.db")}


def test_email_intake_try_reports_numbers_and_labels_only(tmp_path, monkeypatch, capsys):
    import sqlite3

    from docrepo import outlook

    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    assert main(["--data-root", str(root), "load-sample"]) == 0
    captures = sqlite3.connect(root / "System" / "docs.db").execute("SELECT COUNT(*) FROM captures").fetchone()[0]
    before = _files(root)
    app = _mailbox()
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (app, "GetActiveObject"))
    capsys.readouterr()
    assert main(["--data-root", str(root), "email-intake", "--try", "--folder", "projects/alpha", "--folder", "Inbox\\Missing"]) == 0
    out, err = capsys.readouterr()
    [kept] = sorted((root / "System" / "diagnostics").glob("email-intake-try *.md"))
    text = kept.read_text(encoding="utf-8")
    assert "# email-intake --try" in out and text.strip() in out and "Kept as" in out
    # Each folder by its label: found or not, items read, emails, not email, the oldest's days, copied and refused.
    rows = _rows(text)
    assert rows["Inbox"] == ["yes", "4", "4", "3", "1", "2.0", "2", "1"]
    assert rows["Sent Items"] == ["yes", "1", "1", "1", "0", "0.2", "1", "0"]
    assert rows["folder 1"] == ["yes", "1", "1", "1", "0", "1.0", "0", "1"]
    assert rows["folder 2"][0] == "no"
    assert "| Inbox | attaching the email to it | 0x80020009 (Outlook raised an error), inner 0x80004004 (operation aborted" in text
    assert "| folder 1 | reading the .msg back | MsgError: It isn't an Outlook .msg file. | 1 |" in text
    assert "- Inbox: meeting request (class 53): 1" in text
    # The copies' times and sizes, each a number.
    times = [line for line in text.splitlines() if line.startswith(("| Inbox |", "| Sent Items |", "| folder 1 |")) and "KB" not in line]
    assert any(re.fullmatch(r"\| Inbox \| \d+ \| \d+ \| \d+ \| \d+ \| \d+ \| [\d.,]+ \| [\d.,]+ \|", line) for line in times)
    # One save timed, unfiled and on the busiest task, leaving nothing in the data root.
    assert re.search(r"- The email: the newest that copied from Inbox; its \.msg [\d.,]+ KB, 1 attachment \(its text isn't read", text)
    assert re.search(r"- Unfiled, as the intake would save one no open task's conversation holds: \d+ ms", text)
    assert re.search(r"- On the task with the most captures \([\d,]+\), as one filed by its conversation would be: \d+ ms", text)
    assert sqlite3.connect(root / "System" / "docs.db").execute("SELECT COUNT(*) FROM captures").fetchone()[0] == captures
    assert _files(root) - before == {"System/outlook-email.msg", kept.relative_to(root).as_posix()}
    # Nothing of an email, nor a folder's name, nor Outlook's own words, in what's printed, kept or logged.
    log_text = (root / "System" / "logs" / "docrepo.log").read_text(encoding="utf-8")
    for said in (out + err, text, log_text):
        for word in (*SUBJECTS, *SENDERS, *ADDRESSES, *FOLDER_NAMES, "Outlook might say", "Lift plan"):
            assert word not in said, word
    assert "email-intake --try: 4 folders, 3 found, 6 items read, 5 emails, 3 copied, 2 refused" in log_text
    # Outlook: every copy's new email closed without saving, and nothing else asked of it.
    assert len(app.drafts) == 5 and all(d.closed == [outlook.OL_DISCARD] for d in app.drafts)


def test_email_intake_try_with_no_task_times_the_unfiled_save_only(tmp_path, monkeypatch, capsys):
    from docrepo import outlook

    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (_mailbox(), "Dispatch"))
    assert main(["--data-root", str(root), "email-intake", "--try", "--count", "1"]) == 0
    out = capsys.readouterr().out
    rows = _rows(out)
    assert list(rows) == ["Inbox", "Sent Items"] and rows["Inbox"][2:4] == ["1", "1"] and rows["Inbox"][6] == "1"
    assert "- The folders: the Inbox, Sent Items\n" in out and "Outlook found (Dispatch)" in out
    assert re.search(r"- Unfiled, as the intake would save one no open task's conversation holds: \d+ ms", out)
    assert "as one filed by its conversation would be: not measured, as no task has a capture" in out


def test_email_intake_try_without_outlook_says_so_and_ends(tmp_path, monkeypatch, capsys):
    from docrepo import outlook

    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0

    def closed(quiet=False):
        raise outlook.OutlookError("Outlook isn't open.", "finding Outlook", "not running in the tests")

    monkeypatch.setattr(outlook, "connect", closed)
    assert main(["--data-root", str(root), "email-intake", "--try"]) == 1
    err = capsys.readouterr().err
    assert "email-intake --try: Outlook isn't open. Open classic Outlook, then run email-intake --try again." in err
    assert not (root / "System" / "diagnostics").exists() or not list((root / "System" / "diagnostics").glob("email-intake-try *"))
    assert not (root / "System" / "outlook-email.msg").exists()


def test_email_intake_try_never_starts_outlook(tmp_path, monkeypatch, capsys):
    from docrepo import outlook

    client = pytest.importorskip("win32com.client")
    root = tmp_path / "DocRepoData"
    assert main(["--data-root", str(root), "init"]) == 0
    started = []
    monkeypatch.setattr(client, "GetActiveObject", lambda name: (_ for _ in ()).throw(OSError(-2147221021, "Operation unavailable")))
    monkeypatch.setattr(client, "Dispatch", lambda name: started.append(name))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    assert main(["--data-root", str(root), "email-intake", "--try"]) == 1
    assert started == [] and "Outlook isn't open" in capsys.readouterr().err


@pytest.mark.parametrize("argv, said", [
    (["email-intake", "--try", "--count", "0"], "1 to 100"), (["email-intake", "--try", "--count", "101"], "1 to 100"),
    (["email-intake", "--try", "--count", "two"], "1 to 100"), (["email-intake"], "--try"),
])
def test_email_intake_takes_try_and_a_count_of_one_to_a_hundred(argv, said, capsys):
    with pytest.raises(SystemExit) as caught:
        main(argv)
    assert caught.value.code == 2 and said in capsys.readouterr().err


def test_a_refusal_is_its_code_never_outlooks_words():
    from intake_fakes import com_error

    from docrepo import intake_try, msg

    said = intake_try.code_of(com_error(-2147352567, inner=-2147467260))
    assert said == ("0x80020009 (Outlook raised an error), inner 0x80004004 (operation aborted (often Outlook's security "
                    "guard refusing access))")
    assert intake_try.code_of(com_error(-2147467260)) == "0x80004004 (operation aborted (often Outlook's security guard refusing access))"
    assert intake_try.code_of(OSError(5, "Input/output error: C:\\Users\\someone\\x.msg")) == "OSError"  # no errno taken for a code
    assert intake_try.code_of(OSError(2, "No such file: C:\\Users\\someone\\x.msg")) == "FileNotFoundError"
    assert intake_try.code_of(msg.MsgError("It isn't an Outlook .msg file.")) == "MsgError: It isn't an Outlook .msg file."
    assert intake_try.code_of(RuntimeError("Crane booking")) == "RuntimeError"
