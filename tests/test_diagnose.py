"""The troubleshooting report (mods log round 1): it tells what failed without carrying captured content."""
from __future__ import annotations

import os
import sys
from datetime import datetime

import pytest

from docrepo import diagnose, outlook
from docrepo.cli import main
from docrepo.diagnose import DragNote, Step
from docrepo.log_setup import setup_logging

NOW = datetime(2026, 10, 19, 15, 40)


@pytest.fixture(autouse=True)
def fresh():
    outlook.PROBLEMS.clear()
    diagnose.UNCAUGHT.clear()
    yield
    outlook.PROBLEMS.clear()
    diagnose.UNCAUGHT.clear()


def fake_check():
    return [Step("Find Outlook (GetActiveObject)", True, "ok"),
            Step("Read the email's Body", False, "com_error: 0x80004004 (operation aborted)")], "16.0.1"


def test_the_report_names_steps_drags_and_problems(data_root):
    outlook.PROBLEMS.append(outlook.Problem("2026-10-19 15:30:00", "reading the email's To", "com_error: 0x80004004"))
    drags = [DragNote("2026-10-19 15:31:00", "drop", ('application/x-qt-windows-mime;value="RenPrivateMessages"', "text/plain"), 0, 0, "outlook")]
    text = diagnose.build_report(data_root, NOW, drags, check_outlook=fake_check)
    assert text.startswith("# DocRepo troubleshooting report\n\nMade 2026-10-19 15:40.")
    assert "| Find Outlook (GetActiveObject) | ok: ok |" in text
    assert "| Read the email's Body | FAILED: com_error: 0x80004004 (operation aborted) |" in text
    assert "| 2026-10-19 15:31:00 | drop | outlook | 0 (0) | RenPrivateMessages (Windows), text/plain |" in text
    assert "- 2026-10-19 15:30:00 · reading the email's To: com_error: 0x80004004" in text


def test_the_report_says_when_there_were_no_drags(data_root):
    assert "None yet since DocRepo started." in diagnose.build_report(data_root, NOW, [], check_outlook=fake_check)
    assert "Not available from the command line." in diagnose.build_report(data_root, NOW, None, check_outlook=fake_check)


def test_the_report_carries_log_warnings_but_not_paths_or_addresses(data_root, fs):
    import logging

    setup_logging(fs, data_root)
    logging.getLogger("docrepo.test").info("an everyday line")
    logging.getLogger("docrepo.test").warning("couldn't copy %s for tom@example.com", data_root / "Tasks" / "T000001" / "a.txt")
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("docrepo.test").exception("save failed")
    for h in logging.getLogger().handlers:
        h.flush()
    text = diagnose.build_report(data_root, datetime.now(), [], check_outlook=fake_check)
    assert "an everyday line" not in text
    assert "couldn't copy <data root>" in text and "<email address>" in text and "example.com" not in text
    assert "ERROR" in text and "ValueError: boom" in text
    assert str(data_root) not in text and os.path.expanduser("~") not in text


def test_the_report_has_the_last_log_progress_attempts(data_root, monkeypatch):
    """Release 5.325 (decision 1593): codes and times; from the command line, that they're the running app's."""
    monkeypatch.setattr(diagnose, "PROGRESS_TRIES", type(diagnose.PROGRESS_TRIES)(maxlen=10))
    text = diagnose.build_report(data_root, NOW, [], check_outlook=fake_check)
    assert "## Log progress: the last attempts" in text and "None since DocRepo started" in text
    tried = diagnose.note_progress("own window", "DocRepo's", "read")
    diagnose.note_enter(tried, "logged and sent")
    text = diagnose.build_report(data_root, NOW, [], check_outlook=fake_check)
    assert "| own window | DocRepo's | read | " in text and "logged and sent |" in text


def test_scrub_shortens_servers_and_the_users_folder():
    home = os.path.expanduser("~")
    text = diagnose.scrub(f"{home}\\Documents\\a.txt and \\\\fileserver01\\projects\\b.pdf", None)
    assert text == "%USERPROFILE%\\Documents\\a.txt and \\\\<server>\\<share>\\b.pdf"


def test_save_report_never_overwrites(data_root, fs):
    first = diagnose.save_report(fs, data_root, "one", NOW)
    second = diagnose.save_report(fs, data_root, "two", NOW)
    assert (first.name, second.name) == ("troubleshooting 2026-10-19 1540.md", "troubleshooting 2026-10-19 1540 (2).md")
    assert first.read_text(encoding="utf-8") == "one" and first.parent == data_root / "System" / "diagnostics"


def test_uncaught_errors_are_logged_kept_and_told_once(monkeypatch):
    told = []
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # put back after the test
    diagnose.install_excepthook(lambda title, text: told.append(title))
    for _ in range(2):
        try:
            raise TypeError("nope")
        except TypeError:
            sys.excepthook(*sys.exc_info())
    assert len(diagnose.UNCAUGHT) == 2 and diagnose.UNCAUGHT[0][1].startswith("TypeError in test_diagnose.py, line")
    assert told == ["DocRepo hit a problem"]


def test_outlook_check_on_the_command_line(tmp_path, capsys, monkeypatch):
    root = tmp_path / "Data"
    assert main(["--data-root", str(root), "init"]) == 0
    monkeypatch.setattr(diagnose, "outlook_check", fake_check)
    assert main(["--data-root", str(root), "troubleshoot"]) == 0
    out = capsys.readouterr().out
    assert "## Outlook check" in out and "Saved as System\\diagnostics\\troubleshooting " in out
    assert len(list((root / "System" / "diagnostics").glob("troubleshooting *.md"))) == 1


def test_the_real_check_runs_without_outlook():
    """On this computer there's no classic Outlook: the check says so, step by step, and never starts it."""
    steps, version = diagnose.outlook_check()
    assert steps[0].name == "Load pywin32" and steps[0].ok
    if not outlook.outlook_window_open():
        assert version == "" and not any(s.name == "Join Outlook (Dispatch)" for s in steps)


def test_the_report_says_what_antivirus_windows_sees(data_root, monkeypatch):
    """Mods log round 3 (M0063): Outlook's default guard asks, or refuses, when Windows Security Center reports no
    antivirus that's on and up to date, so the report says what it reports (made-up products here)."""
    assert diagnose.antivirus_text("Example AV", 0x61100) == "Example AV: on, up to date"
    assert diagnose.antivirus_text("Example AV", 0x60110) == "Example AV: off, out of date"
    monkeypatch.setattr(diagnose, "antivirus_status", lambda: ["Example AV: on, out of date"])
    text = diagnose.build_report(data_root, NOW, [], check_outlook=fake_check)
    assert "Antivirus, as Windows Security Center reports it" in text and "- Example AV: on, out of date" in text
    monkeypatch.setattr(diagnose, "antivirus_status", lambda: [])
    assert "- None reported, or Security Center couldn't be read." in diagnose.build_report(data_root, NOW, [], check_outlook=fake_check)


# ---- the corporate try-outs (release 5.207, the knowledge base's decisions 79 and 80) ----
GUID_HEX = "0F1E2D3C4B5A69788796A5B4C3D2E1F0"
INDEX = "01D9A1B2C3D4" + GUID_HEX
OTHER = "01D9A1B2C3D4" + "11111111222222223333333344444444"


def refusal():
    import pywintypes

    return pywintypes.com_error(-2147467260, "Operation aborted", None, None)


class Selected:
    """The email selected in Outlook: its index and place, and a Reply all."""

    def __init__(self, index: str = INDEX + "8000000001", entry: str = "E2", reply=None) -> None:
        self.ConversationIndex, self.EntryID = index, entry  # noqa: N815 - Outlook's names
        self.reply = reply

    def ReplyAll(self):  # noqa: N802
        return self.reply


def test_the_inbox_steps_count_and_time_and_never_read_more():
    from inbox_fakes import InboxApp, InboxMail

    mails = [InboxMail(datetime(2026, 12, 1, 9, 0), INDEX, "E1"), InboxMail(datetime(2026, 12, 2, 8, 0), INDEX + "8000000001", "E2"),
             InboxMail(datetime(2026, 12, 1, 7, 0), OTHER, "E3"), InboxMail(datetime(2026, 12, 1, 6, 0), kind=46)]
    app = InboxApp(mails)
    steps = diagnose.inbox_steps(app, Selected())
    lines = {s.name: s for s in steps}
    assert app.Session.asked == [outlook.OL_FOLDER_INBOX]  # the default Inbox, and no other folder
    assert lines["The Inbox's item count"].result == "4"
    read = lines["Read the newest 500 emails' conversation index, time received and place"]
    assert read.ok and read.result.startswith("3 emails in ")
    assert "3 gave the conversation index, 3 gave the time received, 3 gave the EntryID, 3 gave the store's ID" in read.result
    mine = lines["The selected email's conversation in the Inbox"]
    assert mine.ok and mine.result == f"key {GUID_HEX[:8]}…; 2 of the 3 share it; the selected email itself among them: yes"
    assert GUID_HEX not in " ".join(s.line() for s in steps)


def test_the_inbox_steps_keep_each_refusal_as_a_step_and_a_code():
    from inbox_fakes import InboxApp, InboxMail

    mails = [InboxMail(datetime(2026, 12, 1, h, 0), INDEX, f"E{h}", refuse=frozenset({"ReceivedTime"}), error=refusal()) for h in (8, 9)]
    steps = diagnose.inbox_steps(InboxApp(mails), None)
    refused = [s for s in steps if s.name == "Outlook refused an Inbox email's ReceivedTime"]
    assert len(refused) == 1 and not refused[0].ok and "0x80004004" in refused[0].result
    assert "0 gave the time received" in steps[2].result and not steps[2].ok
    assert not any("selected" in s.name for s in steps)  # nothing selected: no comparison

    class NoInbox:
        class Session:  # noqa: N801
            @staticmethod
            def GetDefaultFolder(number):  # noqa: N802
                raise refusal()

    assert [(s.name, s.ok) for s in diagnose.inbox_steps(NoInbox(), None)] == [("Find the default Inbox (GetDefaultFolder)", False)]


class Range:
    def __init__(self, doc) -> None:
        self.doc = doc

    def InsertBefore(self, text):  # noqa: N802
        self.doc.text = text + self.doc.text


class Doc:
    def __init__(self) -> None:
        self.text = ""

    def Range(self, start, end):  # noqa: N802
        return Range(self)


class Reply:
    """A Reply all Outlook made: with an editor (Word), or one the guard refuses, then its HTML body."""

    def __init__(self, editor: bool = True, body: bool = True) -> None:
        self.doc, self.editor, self.body = Doc(), editor, body
        self.html, self.closed, self.shown = "<html><body><p>Signature</p></body></html>", [], False
        self.BodyFormat = 2  # noqa: N815 - olFormatHTML

    @property
    def GetInspector(self):  # noqa: N802
        if not self.editor:
            raise refusal()
        return type("Inspector", (), {"WordEditor": self.doc})()

    @property
    def HTMLBody(self):  # noqa: N802
        if not self.body:
            raise refusal()
        return self.html

    @HTMLBody.setter
    def HTMLBody(self, value):  # noqa: N802
        self.html = value

    def Display(self):  # noqa: N802
        self.shown = True

    def Send(self):  # noqa: N802
        raise AssertionError("never sent")

    def Save(self):  # noqa: N802
        raise AssertionError("never saved")

    def Close(self, how):  # noqa: N802
        self.closed.append(how)


@pytest.mark.parametrize(("editor", "body", "ok", "said"), [
    (True, True, True, "the words went in by the editor; closed without saving"),
    (False, True, True, "the words went in by the html (after: putting the words in through the editor (WordEditor): com_error: 0x80004004"),
    (False, False, False, "the words didn't go in: putting the words in through the editor (WordEditor): com_error: 0x80004004"),
])
def test_the_filled_reply_says_how_the_words_went_in_and_closes_it_unsaved(editor, body, ok, said):
    reply = Reply(editor, body)
    step = diagnose.filled_reply_step(Selected(reply=reply))
    assert step.name == diagnose.FILLED_REPLY and step.ok is ok and step.result.startswith(said)
    assert reply.closed == [outlook.OL_DISCARD] and not reply.shown
    if editor:
        assert reply.doc.text.startswith("DocRepo try-out: a reply filled with words.\r")
    if not ok:
        assert "putting the words in the body (HTMLBody)" in step.result


def test_the_filled_reply_is_one_of_the_t_mail_try_outs():
    import pywintypes  # noqa: F401 - the refusals are COM errors

    class App:
        def CreateItem(self, kind):  # noqa: N802
            raise refusal()

    steps = diagnose.t_mail_steps(App(), Selected(reply=Reply()), None)
    assert [s.name for s in steps][3] == diagnose.FILLED_REPLY and steps[3].ok


def test_outlook_check_takes_try_inbox_on_the_command_line(tmp_path, capsys, monkeypatch):
    root = tmp_path / "Data"
    assert main(["--data-root", str(root), "init"]) == 0
    asked = {}

    def check(**kwargs):
        asked.update(kwargs)
        return fake_check()

    monkeypatch.setattr(diagnose, "outlook_check", check)
    assert main(["--data-root", str(root), "outlook-check", "--try-inbox", "--try-t-mail"]) == 0
    assert asked["try_inbox"] is True and asked["try_t_mail"] is True
    assert main(["--data-root", str(root), "outlook-check"]) == 0
    assert asked["try_inbox"] is False


# ---- release 5.251 (the design workspace's docs/mods/group-c-2026-12-03-plan.md, decision 1145) ----
def test_the_report_has_the_replies_line(data_root):
    line = ("Replies: the switch on; watching the Inbox: yes; 1 conversation Log progress sent on, on an open task (of 1); "
            "last look 2026-10-19 15:30; last reply marked 2026-10-19 15:31; last problem: none")
    text = diagnose.build_report(data_root, NOW, [], check_outlook=fake_check, replies=[line])
    assert "## Replies categorised as they arrive" in text and f"- {line}" in text
    assert "## Replies categorised as they arrive\n\nReplies to an email Log progress sent" in text
    assert "Not available." in diagnose.build_report(data_root, NOW, [], check_outlook=fake_check)


def test_outlook_check_on_the_command_line_has_the_replies_line(tmp_path, capsys, monkeypatch):
    root = tmp_path / "Data"
    assert main(["--data-root", str(root), "init"]) == 0
    monkeypatch.setattr(diagnose, "outlook_check", fake_check)
    assert main(["--data-root", str(root), "outlook-check"]) == 0
    out = capsys.readouterr().out
    assert ("- Replies: the switch on; watching the Inbox: not known from the command line (the running app watches); "
            "0 conversations Log progress sent on, on an open task (of 0)") in out
