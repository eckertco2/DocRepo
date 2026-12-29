"""Reading emails from Outlook, with fake COM objects: classic Outlook isn't on this computer, so the real thing is
tested by hand on the corporate computer (mods log round 1, M0004)."""
from __future__ import annotations

from datetime import datetime

import pytest
import pywintypes

from docrepo import layer0, outlook

ABORTED = -2147467260  # 0x80004004, as Outlook's security guard refuses


def com_error(code: int = ABORTED, text: str = "Operation aborted", inner: str | None = None) -> pywintypes.com_error:
    excepinfo = (0, "Microsoft Outlook", inner, None, 0, code) if inner else None
    return pywintypes.com_error(code, text, excepinfo, None)


class Refuses:
    """A property Outlook won't give out."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __get__(self, obj, owner=None):
        raise self.error


class FakeAttachment:
    def __init__(self, name: str, kind: int = outlook.OL_BY_VALUE, size: int = 40_000, cid: str = "", hidden: bool = False) -> None:
        self.FileName, self.Type, self.Size = name, kind, size
        self.cid, self.hidden = cid, hidden
        self.PropertyAccessor = self

    def GetProperty(self, name):  # noqa: N802 - Outlook's name
        if name == outlook.PR_ATTACHMENT_HIDDEN:
            return self.hidden
        if name == outlook.PR_ATTACH_CONTENT_ID and self.cid:
            return self.cid
        raise com_error(-2147221233, "The property doesn't exist")  # MAPI_E_NOT_FOUND, as for an ordinary attachment


class FakeAttachments:
    def __init__(self, *items: FakeAttachment) -> None:
        self.items = items
        self.Count = len(items)

    def Item(self, n: int) -> FakeAttachment:  # noqa: N802
        return self.items[n - 1]


class FakeMail:
    Class = outlook.OL_MAIL
    Subject = "Revised guard delivery"
    SenderName = "Calder Supply"
    To = "Me"
    SentOn = datetime(2026, 10, 8, 9, 30)
    Body = "The guards ship Friday.\r\nRegards"
    HTMLBody = ('<p>The guards ship Friday. <a href="https://example.sharepoint.com/sites/Line1/Shared%20Documents/Guard%20spec.pdf">Spec</a>'
                ' <a href="mailto:sales@example.com">Sales</a></p><img src="cid:image001.png@01DC0001"><img src="cid:image002.png@01DC0001">')
    # An attachment, two pictures the body shows (Outlook hides those), a hidden one it doesn't, and an attached email.
    Attachments = FakeAttachments(FakeAttachment("Guard drawing.pdf"), FakeAttachment("image001.png", size=52_000, cid="image001.png@01DC0001", hidden=True),
                                  FakeAttachment("image002.png", size=3_000, cid="<image002.png@01DC0001>", hidden=True),
                                  FakeAttachment("old.png", hidden=True), FakeAttachment("Re: guards", kind=5))

    def SaveAs(self, path, kind):  # noqa: N802
        raise AssertionError("not called while reading")


class GuardedMail(FakeMail):
    """The security guard refuses the sender, recipients and body."""

    SenderName = Refuses(com_error())
    To = Refuses(com_error())
    Body = Refuses(com_error())
    HTMLBody = Refuses(com_error())


class FakeSelection:
    def __init__(self, *items) -> None:
        self.items = items
        self.Count = len(items)

    def Item(self, n: int):  # noqa: N802
        return self.items[n - 1]


class FakeOutlook:
    def __init__(self, *items, explorer: bool = True) -> None:
        self.selection = FakeSelection(*items)
        self.explorer = explorer
        self.Version = "16.0.17928.20000"

    def ActiveExplorer(self):  # noqa: N802
        return self if self.explorer else None

    @property
    def Selection(self):  # noqa: N802
        return self.selection


@pytest.fixture(autouse=True)
def no_problems():
    outlook.PROBLEMS.clear()
    yield
    outlook.PROBLEMS.clear()


def test_describe_gives_the_code_in_words_and_no_addresses():
    text = outlook.describe(com_error(inner="Access to mike@example.com was refused."))
    assert text == ("com_error: 0x80004004 (operation aborted (often Outlook's security guard refusing access)); "
                    "Outlook says: Access to <email address> was refused.")
    assert outlook.describe(ValueError("bad value")) == "ValueError: bad value"


def test_an_email_is_read_field_by_field():
    email = outlook.email_from_item(FakeMail())
    assert (email.subject, email.sender, email.sent, email.to, email.body) == (
        "Revised guard delivery", "Calder Supply", "2026-10-08 09:30", "Me", "The guards ship Friday.\nRegards")
    # Every attached file comes with what email layer 0 needs; an attached email (an embedded item) is left out.
    assert [(a.name, a.size, a.content_id, a.hidden) for a in email.attachments] == [
        ("Guard drawing.pdf", 40_000, "", False), ("image001.png", 52_000, "image001.png@01DC0001", True),
        ("image002.png", 3_000, "<image002.png@01DC0001>", True), ("old.png", 40_000, "", True)]
    assert email.refused == () and 'href="mailto:' in email.html
    found = layer0.find(email)
    assert [(p.kind, p.name, p.keep) for p in found.parts] == [
        ("attachment", "Guard drawing.pdf", True), ("link", "Guard spec.pdf", True), ("picture", "image001.png", True), ("picture", "image002.png", False)]
    assert (found.addresses, found.hidden) == (1, 1)


def test_fields_outlook_refuses_are_left_out_not_the_whole_email():
    email = outlook.email_from_item(GuardedMail())
    assert email.subject == "Revised guard delivery" and email.sender == email.to == email.body == email.html == ""
    assert email.refused == ("Body", "HTMLBody", "SenderName", "To")
    assert [p.step for p in outlook.PROBLEMS] == ["reading the email's Body", "reading the email's HTMLBody", "reading the email's SenderName",
                                                  "reading the email's To"]
    assert "0x80004004" in outlook.PROBLEMS[0].detail
    note = outlook.refused_note([email])
    assert note.startswith("Outlook didn't let DocRepo read the email's text, sender and recipients, so they are left out; the rest is kept.")
    assert "choose Allow" in note and "Ctrl+A, then Ctrl+C" in note  # the way round it today (mods log round 3, M0063)


def test_selected_emails(monkeypatch):
    monkeypatch.setattr(outlook, "connect", lambda: (FakeOutlook(FakeMail()), "GetActiveObject"))
    assert [e.subject for e in outlook.selected_emails()] == ["Revised guard delivery"]


@pytest.mark.parametrize("app, message", [
    (FakeOutlook(), "No email is selected in Outlook."),
    (FakeOutlook(type("Meeting", (), {"Class": 53})()), "The selected item in Outlook isn't an email."),
    (FakeOutlook(FakeMail(), explorer=False), "Outlook's main window isn't open. Open it, select the email, and try again."),
])
def test_selected_emails_says_what_is_wrong(monkeypatch, app, message):
    monkeypatch.setattr(outlook, "connect", lambda: (app, "GetActiveObject"))
    with pytest.raises(outlook.OutlookError, match="^" + message.replace(".", r"\.") + "$"):
        outlook.selected_emails()


def test_a_selection_outlook_refuses_is_an_outlook_error_with_its_code(monkeypatch):
    class Busy(FakeOutlook):
        Selection = Refuses(com_error(-2147418111, "Call was rejected by callee."))  # 0x80010001

    monkeypatch.setattr(outlook, "connect", lambda: (Busy(), "GetActiveObject"))
    with pytest.raises(outlook.OutlookError) as e:
        outlook.selected_emails()
    assert e.value.step == "reading Outlook's selection" and "0x80010001 (call rejected by Outlook" in str(e.value)


def test_connect_joins_outlook_when_getactiveobject_fails(monkeypatch):
    import win32com.client

    joined = FakeOutlook()
    monkeypatch.setattr(win32com.client, "GetActiveObject", lambda name: (_ for _ in ()).throw(com_error(-2147221021, "Operation unavailable")))
    monkeypatch.setattr(win32com.client, "Dispatch", lambda name: joined)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    assert outlook.connect() == (joined, "Dispatch")
    assert outlook.PROBLEMS[-1].step == "finding Outlook (GetActiveObject)" and "0x800401E3" in outlook.PROBLEMS[-1].detail


def test_connect_never_starts_outlook(monkeypatch):
    import win32com.client

    monkeypatch.setattr(win32com.client, "GetActiveObject", lambda name: (_ for _ in ()).throw(com_error(-2147221021, "Operation unavailable")))
    monkeypatch.setattr(win32com.client, "Dispatch", lambda name: pytest.fail("Dispatch would start Outlook"))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    with pytest.raises(outlook.OutlookError, match="Outlook isn't open"):
        outlook.connect()


# ---- the Inbox's conversation indexes (release 5.207, KB decision 79) ----
INDEX = "01D9A1B2C3D4" + "0F1E2D3C4B5A69788796A5B4C3D2E1F0"


def test_inbox_since_reads_only_the_index_the_time_and_the_place_newest_first():
    from inbox_fakes import InboxFolder, InboxMail

    mails = [InboxMail(datetime(2026, 12, 1, 9, 0), INDEX, "E1"), InboxMail(datetime(2026, 12, 2, 8, 0), INDEX + "8000000001", "E2"),
             InboxMail(datetime(2026, 12, 1, 12, 0), kind=26),  # a meeting request: skipped, nothing more read of it
             InboxMail(datetime(2026, 11, 20, 9, 0), "", "E0")]
    found = outlook.inbox_since(InboxFolder(mails), datetime(2026, 11, 30), 500)
    assert [(f.entry_id, f.received) for f in found] == [("E2", datetime(2026, 12, 2, 8, 0)), ("E1", datetime(2026, 12, 1, 9, 0))]
    assert found[1].index == INDEX and found[0].store_id == "STORE1"
    assert mails[2].asked == ["Class"] and mails[3].asked == ["Class", "ReceivedTime"]  # it stops at the first older one
    assert set(mails[0].asked) == {"Class", "ReceivedTime", "ConversationIndex", "EntryID", "Parent"}


def test_inbox_since_stops_at_its_limit_and_keeps_each_fields_first_refusal():
    from inbox_fakes import InboxFolder, InboxMail

    mails = [InboxMail(datetime(2026, 12, 1, h, 0), INDEX, f"E{h}", refuse=frozenset({"ConversationIndex"}), error=com_error())
             for h in range(8, 14)]
    refused: dict[str, str] = {}
    found = outlook.inbox_since(InboxFolder(mails), None, 3, refused)
    assert [f.entry_id for f in found] == ["E13", "E12", "E11"] and all(f.index == "" for f in found)
    assert list(refused) == ["ConversationIndex"] and "0x80004004" in refused["ConversationIndex"]
    assert [p.step for p in outlook.PROBLEMS] == ["reading an Inbox email's ConversationIndex"]  # once, not each time
    assert mails[0].asked == []  # never looked at


# ---- release 5.237 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decision 1047) ----
class _Reply:
    """A reply in the reading pane: Save and Display work; it has its place."""

    Class, Subject, EntryID = 43, "RE: Crane quote", "D1"  # noqa: N815

    def __init__(self) -> None:
        from types import SimpleNamespace

        self.Parent = SimpleNamespace(StoreID="S1")  # noqa: N815
        self.events: list[str] = []

    def Save(self):  # noqa: N802 - Outlook's name
        self.events.append("save")

    def Display(self):  # noqa: N802
        self.events.append("display")


class _SessionRefused:
    """Outlook whose reading pane lets the reply go, but whose Session raises a COM error."""

    class _Explorer:
        ActiveInlineResponse = None  # noqa: N815

    def ActiveExplorer(self):  # noqa: N802
        return self._Explorer()

    def ActiveInspector(self):  # noqa: N802
        return None

    @property
    def Session(self):  # noqa: N802
        raise com_error(-2147417848, "The object invoked has disconnected from its clients.")


def _front(item) -> outlook.FrontDraft:
    return outlook.FrontDraft(item, True, item.Subject, "", "D1", "S1", None)


def test_send_draft_turns_a_com_error_reading_the_session_into_outlook_error(monkeypatch):
    """Popping a reply out read ``app.Session`` outside its ``try``: a COM error there got past Log progress's
    ``except OutlookError``, and the draft was neither sent nor brought back."""
    reply = _Reply()
    monkeypatch.setattr(outlook, "connect", lambda: (_SessionRefused(), "GetActiveObject"))
    with pytest.raises(outlook.OutlookError):
        outlook.send_draft(_front(reply), wait=lambda s: None)
    assert reply.events == ["save", "display"]  # never sent


def test_send_draft_turns_any_failure_joining_outlook_into_outlook_error(monkeypatch):
    def broken():
        raise com_error(-2147023174, "The RPC server is unavailable.")

    monkeypatch.setattr(outlook, "connect", broken)
    before = len(outlook.PROBLEMS)
    with pytest.raises(outlook.OutlookError, match="couldn't reach Outlook"):
        outlook.send_draft(_front(_Reply()), wait=lambda s: None)
    assert len(outlook.PROBLEMS) > before  # kept for the troubleshooting report

    def odd(draft, wait, say):
        raise AttributeError("Outlook.Application.ActiveExplorer")

    monkeypatch.setattr(outlook, "pop_out", odd)
    with pytest.raises(outlook.OutlookError, match="didn't pop the reply out"):
        outlook.send_draft(_front(_Reply()), wait=lambda s: None)


# ---- release 5.262 (the design workspace's docs/mods/email-intake-plan.md, release A): a mailbox's folders ----
def _mailbox():
    from intake_fakes import MailApp, MailFolder

    vendors = MailFolder("Vendors")
    inbox = MailFolder("Inbox", subfolders=[vendors])
    alpha = MailFolder("Alpha")
    app = MailApp(inbox, MailFolder("Sent Items", time_field="SentOn"), MailFolder("Projects", subfolders=[alpha]))
    return app, inbox, vendors, alpha


def test_the_mailbox_is_the_inboxs_parent():
    app, inbox, _vendors, _alpha = _mailbox()
    assert outlook.mailbox_root(app) is app.root is inbox.Parent


@pytest.mark.parametrize("path, which", [
    (r"Inbox\Vendors", "vendors"), ("Projects/Alpha", "alpha"), (r"Projects\Alpha", "alpha"),  # either separator
    (r"inbox\VENDORS", "vendors"), ("projects/alpha", "alpha"),  # any case
    ("\\Projects\\Alpha\\", "alpha"), (" Projects / Alpha ", "alpha"),  # separators at the ends, spaces round a name
    ("Inbox", "inbox"),
])
def test_folder_at_finds_a_folder_by_its_path(path, which):
    app, inbox, vendors, alpha = _mailbox()
    assert outlook.folder_at(app, path) is {"inbox": inbox, "vendors": vendors, "alpha": alpha}[which]


@pytest.mark.parametrize("path", [r"Inbox\Suppliers", r"Archive\Vendors", r"Projects\Alpha\Old", "", "\\ / \\"])
def test_folder_at_gives_none_for_a_name_not_there(path):
    app, *_ = _mailbox()
    assert outlook.folder_at(app, path) is None


def test_items_since_reads_only_its_five_fields_newest_first():
    from collections import Counter

    from intake_fakes import FolderItem, MailFolder

    mails = [FolderItem(datetime(2026, 12, 1, 9, 0), entry="E1", index=INDEX), FolderItem(datetime(2026, 12, 2, 8, 0), entry="E2"),
             FolderItem(datetime(2026, 12, 1, 12, 0), kind=53),  # a meeting request: counted by its class, nothing more read
             FolderItem(datetime(2026, 11, 20, 9, 0), entry="E0")]
    other: Counter = Counter()
    found = outlook.items_since(MailFolder("Inbox", mails), "ReceivedTime", datetime(2026, 11, 30), 500, other=other)
    assert [(f.entry_id, f.when) for f in found] == [("E2", datetime(2026, 12, 2, 8, 0)), ("E1", datetime(2026, 12, 1, 9, 0))]
    assert found[1].index == INDEX and found[0].index == "" and found[0].store_id == "STORE1"
    assert found[0].item is mails[1]  # the item itself, for Outlook to copy whole
    assert other == Counter({53: 1})
    assert set(mails[0].asked) == {"Class", "ReceivedTime", "ConversationIndex", "EntryID", "Parent"}
    assert mails[2].asked == ["Class", "ReceivedTime"]
    assert mails[3].asked == ["Class", "ReceivedTime"]  # older than since: the walk ends there


def test_items_since_sorts_sent_items_by_the_time_sent_and_stops_at_its_limit():
    from intake_fakes import FolderItem, MailFolder

    mails = [FolderItem(datetime(2026, 12, 1, h, 0), "SentOn", entry=f"E{h}") for h in range(8, 14)]
    found = outlook.items_since(MailFolder("Sent Items", mails, time_field="SentOn"), "SentOn", None, 3)
    assert [f.entry_id for f in found] == ["E13", "E12", "E11"]
    assert mails[0].asked == []  # never looked at
    assert set(mails[5].asked) == {"Class", "SentOn", "ConversationIndex", "EntryID", "Parent"}


def test_items_since_counts_items_not_email_toward_its_limit_and_takes_only_its_two_times():
    from collections import Counter

    from intake_fakes import FolderItem, MailFolder

    mails = [FolderItem(datetime(2026, 12, 1, h, 0), kind=46 if h % 2 else outlook.OL_MAIL, entry=f"E{h}") for h in range(8, 14)]
    other: Counter = Counter()
    found = outlook.items_since(MailFolder("Inbox", mails), "ReceivedTime", None, 4, other=other)
    assert [f.entry_id for f in found] == ["E12", "E10"] and other == Counter({46: 2})
    with pytest.raises(ValueError, match="ReceivedTime or SentOn"):
        outlook.items_since(MailFolder("Inbox", mails), "Subject", None, 4)


def test_save_whole_names_the_step_a_refusal_came_at_and_closes_without_saving(tmp_path):
    from intake_fakes import FolderItem, MailApp, MailFolder, com_error

    app = MailApp(MailFolder("Inbox"), MailFolder("Sent Items", time_field="SentOn"))
    steps: list[str] = []
    refused = FolderItem(datetime(2026, 12, 1, 9, 0), entry="E1", refuse_copy=com_error())
    with pytest.raises(pywintypes.com_error):
        outlook.save_whole(app, refused, tmp_path / "outlook-email.msg", steps)
    assert steps == ["making a new email", "attaching the email to it"] and app.drafts[0].closed == [outlook.OL_DISCARD]
    steps.clear()
    outlook.save_whole(app, FolderItem(datetime(2026, 12, 1, 9, 0), data=b"made-up .msg"), tmp_path / "outlook-email.msg", steps)
    assert steps == list(outlook.COPY_STEPS) and (tmp_path / "outlook-email.msg").read_bytes() == b"made-up .msg"
    assert app.drafts[1].closed == [outlook.OL_DISCARD]


# ---- release 5.325 (decision 1593): whether a draft whose send was heard is still in Drafts ----
def test_in_drafts_reads_only_entry_ids_in_the_drafts_folder():
    """Never fetched by its place, which could open it in the Outbox and stop its send (decision 751)."""
    from types import SimpleNamespace

    class Items(list):
        def Sort(self, field, descending):  # noqa: N802 - Outlook's names
            assert (field, descending) == ("[LastModificationTime]", True)

        def GetFirst(self):  # noqa: N802
            self.at = 0
            return self[0] if self else None

        def GetNext(self):  # noqa: N802
            self.at += 1
            return self[self.at] if self.at < len(self) else None

    class Draft:
        def __init__(self, entry):
            self.EntryID, self.Parent = entry, SimpleNamespace(StoreID="S1")  # noqa: N815

        def __getattr__(self, name):
            raise AssertionError(f"read {name}")

    def folder(*entries):
        return lambda n: SimpleNamespace(Items=Items(Draft(e) for e in entries)) if n == 16 else None

    def store(store_id):
        if store_id != "S2":
            raise com_error()
        return SimpleNamespace(GetDefaultFolder=folder("D7"))

    app = SimpleNamespace(Session=SimpleNamespace(GetStoreFromID=store, GetDefaultFolder=folder("D1", "D2")))
    assert outlook.in_drafts(app, "D2", "S1") and not outlook.in_drafts(app, "D3", "S1")
    assert outlook.in_drafts(app, "D7", "S2") and not outlook.in_drafts(app, "D1", "S2")  # another mailbox's own Drafts
