"""A made-up default Inbox for the Inbox try-out's tests (release 5.207, the knowledge base's decision 79). Classic
Outlook isn't on this computer. Each email fails the test if anything is asked of it but its kind, its conversation
index, when it was received and its place (EntryID, and its folder's StoreID): never its subject, sender, recipients or
body, as the owner's limit of 2026-12-02 says."""
from __future__ import annotations

from datetime import datetime

from docrepo import outlook

#: What an Inbox email may be asked for: its kind, and ``outlook.INBOX_FIELDS`` (StoreID through its Parent).
ALLOWED = {"Class", "ConversationIndex", "ReceivedTime", "EntryID", "Parent"}


class InboxFolderParent:
    """The email's folder, as its Parent: only the store's ID is read."""

    StoreID = "STORE1"  # noqa: N815 - Outlook's name


class InboxMail:
    """An email in the Inbox. ``refuse`` names fields Outlook's guard refuses (raising ``error``)."""

    def __init__(self, received: datetime, index: str = "", entry: str = "", kind: int = outlook.OL_MAIL,
                 refuse: frozenset[str] = frozenset(), error: Exception | None = None) -> None:
        object.__setattr__(self, "_values", {"Class": kind, "ConversationIndex": index, "ReceivedTime": received, "EntryID": entry,
                                             "Parent": InboxFolderParent()})
        object.__setattr__(self, "_refuse", refuse)
        object.__setattr__(self, "_error", error or RuntimeError("refused"))
        object.__setattr__(self, "asked", [])

    def __getattr__(self, name: str):
        if name.startswith("_") or name == "asked":
            raise AttributeError(name)
        if name not in ALLOWED:
            raise AssertionError(f"the Inbox try-out asked an Inbox email for {name}")
        self.asked.append(name)
        if name in self._refuse:
            raise self._error
        return self._values[name]


class InboxItems:
    """The Inbox's Items: sorted by the time received, newest first, then walked with GetFirst and GetNext."""

    def __init__(self, mails: list[InboxMail]) -> None:
        self.mails, self.sorted, self.at = list(mails), None, 0
        self.Count = len(mails)  # noqa: N815 - Outlook's name

    def Sort(self, key: str, descending: bool) -> None:  # noqa: N802
        assert (key, descending) == ("[ReceivedTime]", True)
        self.sorted = sorted(self.mails, key=lambda m: m._values["ReceivedTime"], reverse=True)

    def _next(self):
        assert self.sorted is not None, "walked before it was sorted"
        if self.at >= len(self.sorted):
            return None
        self.at += 1
        return self.sorted[self.at - 1]

    def GetFirst(self):  # noqa: N802
        self.at = 0
        return self._next()

    def GetNext(self):  # noqa: N802
        return self._next()


class InboxFolder:
    def __init__(self, mails: list[InboxMail]) -> None:
        self.Items = InboxItems(mails)  # noqa: N815 - Outlook's name; the same collection each time, as one read keeps it


class InboxSession:
    def __init__(self, folder: InboxFolder) -> None:
        self.folder, self.asked = folder, []

    def GetDefaultFolder(self, number: int):  # noqa: N802
        self.asked.append(number)
        assert number == outlook.OL_FOLDER_INBOX, "only the default Inbox is read"
        return self.folder


class InboxApp:
    def __init__(self, mails: list[InboxMail]) -> None:
        self.Session = InboxSession(InboxFolder(mails))  # noqa: N815
