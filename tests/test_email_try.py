"""Release 5.310, ``python -m docrepo email-try`` (the design workspace's ``docs/mods/meeting-workspace-build-plan.md``,
decision 1497), for the corporate computer only: here Outlook, its emails and Word are fakes, and nothing is opened. Two
new emails with no To, the same made-up words put in through HTMLBody and through Word's InsertFile, both left open; what
the report says when each way works, fails or loses the signature; B's HTML file written once, in DocRepo's own folder; and
never a word of the signature, an address or a path in the report or the log."""
from __future__ import annotations

import logging
import re
from html import unescape
from types import SimpleNamespace

import pytest

from docrepo import cli, config, email_try, outlook
from docrepo.safe_fs import SafeFS

#: A made-up signature, as Outlook writes it below an empty line.
SIGNATURE = "<p class=MsoNormal>Sample Person</p><p class=MsoNormal>Rotating equipment, extension 5555</p>"
SIGNED = f'<html><body><div class="WordSection1"><p class=MsoNormal>&nbsp;</p>{SIGNATURE}</div></body></html>'
PRIVATE = ("Sample Person", "Rotating equipment", "5555")


def text_of(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", re.sub(r"</(p|li|ul|ol)>|<ul>", "\r", html)))


class Range:
    def __init__(self, item) -> None:
        self.item = item

    def InsertFile(self, path) -> None:  # noqa: N802 - Word's name
        self.item.calls.append(("InsertFile", path))
        if self.item.word_fails:
            raise RuntimeError(f"This is not a valid file name. ({path})")
        page = open(path, encoding="utf-8").read()  # noqa: SIM115 - a fake
        self.item.html = outlook.html_first(self.item.html, page.split("<body>")[1].split("</body>")[0])


class Item:
    def __init__(self, world) -> None:
        self.world, self.calls, self.html, self.word_fails = world, [], "", world.word_fails
        self.BodyFormat = 2

    def __setattr__(self, name, value) -> None:
        if name in ("To", "CC", "BCC"):
            raise AssertionError("an address was written")
        super().__setattr__(name, value)

    def Display(self) -> None:  # noqa: N802
        if self.world.display_fails:
            raise RuntimeError("no window")
        self.html = self.world.signed

    def Close(self, how) -> None:  # noqa: N802
        self.calls.append(("Close", how))

    @property
    def HTMLBody(self) -> str:  # noqa: N802
        return self.html

    @HTMLBody.setter
    def HTMLBody(self, value) -> None:  # noqa: N802
        if self.world.html_fails:
            raise RuntimeError("Outlook wouldn't take it from sample.person@example.com")
        self.html = value if not self.world.loses else outlook.html_first("<body></body>", email_try.WORDS)

    @property
    def Body(self) -> str:  # noqa: N802
        if self.world.unread:
            raise RuntimeError("no")
        return text_of(self.html).replace("\r", "\r\n")

    @property
    def GetInspector(self):  # noqa: N802
        if self.world.unread:
            return SimpleNamespace(WordEditor=SimpleNamespace(Range=lambda a, b: Range(self)))
        return SimpleNamespace(WordEditor=SimpleNamespace(Range=lambda a, b: Range(self), Content=SimpleNamespace(Text=text_of(self.html))))


@pytest.fixture
def world(monkeypatch, tmp_path):
    out = SimpleNamespace(items=[], signed=SIGNED, word_fails=False, html_fails=False, display_fails=False, loses=False, unread=False)

    def create(kind):
        assert kind == outlook.OL_MAIL_ITEM
        out.items.append(Item(out))
        return out.items[-1]

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (SimpleNamespace(CreateItem=create, Version="16.0.0.1"), "GetActiveObject"))
    out.fs = SafeFS([config.app_dir()])
    return out


def halves(text: str) -> tuple[str, str]:
    a, b = text.split("\n## B. ")
    return a, b


def test_both_ways_put_the_words_above_the_signature_and_leave_the_emails_open(world, caplog):
    caplog.set_level(logging.INFO)
    ticks = iter([0.0, 0.25, 1.0, 1.5])
    text = email_try.run(world.fs, clock=lambda: next(ticks))
    a, b = halves(text)
    assert [i.Subject for i in world.items] == ["DocRepo try-out: A", "DocRepo try-out: B"]
    assert "- Outlook 16.0.0.1, found (GetActiveObject); nothing is sent or saved" in a
    assert "- Worked, in 250 ms" in a and "- Worked, in 500 ms" in b
    for half in (a, b):
        assert "- The words: there" in half and "- Your signature: still there, below the words" in half
        assert "- The email's format: HTML" in half
    for item in world.items:  # just inside the body, before the signature, and left open, never saved or sent
        assert item.html.startswith('<html><body><div class="WordSection1">' + email_try.WORDS)
        assert not any(c[0] == "Close" for c in item.calls)
    for word in PRIVATE:
        assert word not in text and word not in caplog.text


def test_the_html_file_is_docrepos_own_written_once_and_never_over_another(world):
    email_try.run(world.fs)
    path = config.app_dir() / "email-try.htm"
    assert world.items[1].calls == [("InsertFile", str(path))] and path.read_text(encoding="ascii") == email_try.PAGE
    before = path.stat().st_mtime_ns
    assert email_try.html_file(world.fs) == path and path.stat().st_mtime_ns == before  # the same words: used again
    path.write_text("something else", encoding="ascii")
    assert email_try.html_file(world.fs).name == "email-try (2).htm" and path.read_text(encoding="ascii") == "something else"


@pytest.mark.parametrize(("fails", "bad", "good"), [("html_fails", 0, 1), ("word_fails", 1, 0)])
def test_a_way_that_fails_says_so_and_the_other_is_still_tried(world, fails, bad, good):
    setattr(world, fails, True)
    text = email_try.run(world.fs)
    parts = halves(text)
    assert "- Failed: RuntimeError: " in parts[bad] and "- The words: not found in the email" in parts[bad]
    assert "- Your signature: still there\n" in parts[bad]  # untouched
    assert "- Worked, in " in parts[good] and "still there, below the words" in parts[good]
    assert "@" not in text and str(config.app_dir()) not in text and "\\" not in text  # no address and no path
    assert ("<a path>" in text) == (fails == "word_fails") and ("<email address>" in text) == (fails == "html_fails")
    assert not any(c[0] == "Close" for i in world.items for c in i.calls)


def test_a_file_that_cant_be_written_is_bs_failure_alone(world, monkeypatch):
    def refused(path, data):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(world.fs, "write_copy", refused)
    a, b = halves(email_try.run(world.fs))
    assert "- Worked" in a and "- Failed: PermissionError" in b and "email-try.htm" not in b


def test_a_signature_lost_is_said_in_counts_only(world):
    world.loses = True
    a, _b = halves(email_try.run(world.fs))
    assert "- Your signature: not all there: 0 of its 2 lines" in a
    assert not any(word in a for word in PRIVATE)


def test_no_signature_and_one_that_cant_be_read(world):
    world.signed = "<html><body><p>&nbsp;</p></body></html>"
    assert "- Your signature: none was there to keep" in email_try.run(world.fs)
    world.signed, world.unread = SIGNED, True
    a, b = halves(email_try.run(world.fs))
    assert "couldn't be read, so look at it yourself" in a and "- Worked" in b


def test_an_email_outlook_wont_open_is_closed_unsaved(world):
    world.display_fails = True
    text = email_try.run(world.fs)
    assert text.count("- Not tried: Outlook didn't open the new email.") == 2
    assert [i.calls for i in world.items] == [[("Close", outlook.OL_DISCARD)]] * 2


def test_the_command_prints_the_report_and_keeps_it_in_diagnostics(world, tmp_path, capsys):
    root = tmp_path / "DocRepoData"
    assert cli.main(["--data-root", str(root), "init"]) == 0
    assert cli.main(["--data-root", str(root), "email-try"]) == 0
    out = capsys.readouterr().out
    assert "# email-try" in out and "Kept as" in out and "close each without saving" in out
    [kept] = (root / "System" / "diagnostics").glob("email-try *.md")
    assert kept.read_text(encoding="utf-8").startswith("# email-try")


def test_the_command_says_so_when_outlook_isnt_open(world, tmp_path, capsys, monkeypatch):
    def closed(quiet=False):
        raise outlook.OutlookError("Outlook isn't open. Open classic Outlook, select the email, and try again.", "finding Outlook", "x")

    monkeypatch.setattr(outlook, "connect", closed)
    root = tmp_path / "DocRepoData"
    assert cli.main(["--data-root", str(root), "init"]) == 0
    assert cli.main(["--data-root", str(root), "email-try"]) == 1
    assert "email-try: Outlook isn't open. Open classic Outlook, then run email-try again." in capsys.readouterr().err


def test_it_never_sends_or_saves():
    text = (config.Path(email_try.__file__)).read_text(encoding="utf-8")
    assert ".Send(" not in text and ".Save(" not in text and "SaveAs" not in text and "send_draft" not in text
