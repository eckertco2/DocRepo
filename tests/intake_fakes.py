"""A made-up default mailbox for the email intake try-out's tests (release 5.262, the design workspace's
``docs/mods/email-intake-plan.md``, release A). Classic Outlook isn't on this computer. Each item fails the test if it's
asked for anything but its kind, the time its folder is sorted by, its conversation index and its place (EntryID, and its
folder's StoreID): never its subject, sender, recipients or body. A copy (``outlook.save_whole``) is made as Outlook makes
one: the item attached to a new email that's closed without saving, that attachment saved as the item's made-up .msg.

Release 5.265 (the intake, release B) adds what its walk asks of Outlook: ``Items.Restrict`` with a filter of one time
(``[ReceivedTime] < '2026-12-10 09:15'``, the tests giving ``outlook.restrict_stamp`` ISO's form), and
``Session.GetItemFromID`` for an email it held back."""
from __future__ import annotations

import re
from datetime import datetime

import pywintypes

from docrepo import outlook

ABORTED = -2147467260  # 0x80004004, as Outlook's security guard refuses
NOT_FOUND = -2147221233  # 0x8004010F, MAPI_E_NOT_FOUND: Folders(name) with no such folder


def com_error(code: int = ABORTED, inner: int | None = None) -> pywintypes.com_error:
    excepinfo = (0, "Microsoft Outlook", "Made-up words Outlook might say about Crane booking", None, 0, inner) if inner else None
    return pywintypes.com_error(code, "Operation aborted", excepinfo, None)


class StoreParent:
    """An item's folder, as its Parent: only the store's ID is read, and the folder's path of an item found again by its
    place (release 5.331); None is a path Outlook won't give."""

    StoreID = "STORE1"  # noqa: N815 - Outlook's name

    def __init__(self, path: str | None = None) -> None:
        self.FolderPath = path  # noqa: N815


class FolderItem:
    """An item in a folder. ``data`` is the .msg its copy saves; ``refuse_copy`` is raised when it's attached for a copy."""

    def __init__(self, when: datetime, time_field: str = "ReceivedTime", entry: str = "", index: str = "",
                 kind: int = outlook.OL_MAIL, data: bytes = b"", refuse_copy: Exception | None = None) -> None:
        object.__setattr__(self, "_values", {"Class": kind, time_field: when, "ConversationIndex": index, "EntryID": entry,
                                             "Parent": StoreParent()})
        object.__setattr__(self, "_time_field", time_field)
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "refuse_copy", refuse_copy)
        object.__setattr__(self, "asked", [])

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._values:
            raise AssertionError(f"the intake try-out asked an item for {name}")
        self.asked.append(name)
        return self._values[name]


class FolderItems:
    """A folder's Items: sorted by its time, newest first, then walked with GetFirst and GetNext."""

    def __init__(self, items: list[FolderItem], time_field: str) -> None:
        self.items, self.time_field, self.sorted, self.at = list(items), time_field, None, 0
        self.Count = len(items)  # noqa: N815 - Outlook's name
        self.restricts: list[str] = []

    def Restrict(self, text: str):  # noqa: N802 - the items before one time, as the intake's walk asks (release 5.265)
        found = re.fullmatch(r"\[(\w+)\] < '(\d{4}-\d\d-\d\d \d\d:\d\d)'", text)
        assert found and found.group(1) == self.time_field, f"a filter the fake doesn't know: {text}"
        bound = datetime.fromisoformat(found.group(2))
        self.restricts.append(text)
        return FolderItems([m for m in self.items if m._values[self.time_field] < bound], self.time_field)

    def Sort(self, key: str, descending: bool) -> None:  # noqa: N802
        assert (key, descending) == (f"[{self.time_field}]", True)
        self.sorted = sorted(self.items, key=lambda m: m._values[self.time_field], reverse=True)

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


class Folders:
    """A folder's subfolders: by number from 1, or by name as Outlook's Folders(name) finds one (exactly, here, so a name
    in another case is found only by looking at each)."""

    def __init__(self, folders: list[MailFolder]) -> None:
        self.folders = folders
        self.Count = len(folders)  # noqa: N815

    def Item(self, key):  # noqa: N802
        if isinstance(key, int):
            return self.folders[key - 1]
        for f in self.folders:
            if f.Name == key:
                return f
        raise com_error(NOT_FOUND)


class MailFolder:
    def __init__(self, name: str, items: list[FolderItem] = (), subfolders: list[MailFolder] = (),
                 time_field: str = "ReceivedTime") -> None:
        self.Name = name  # noqa: N815
        self.Items = FolderItems(list(items), time_field)  # noqa: N815 - the same collection each time, as one read keeps it
        self.Folders = Folders(list(subfolders))  # noqa: N815
        self.Parent = None  # noqa: N815
        for sub in subfolders:
            sub.Parent = sub.Parent or self

    @property
    def FolderPath(self) -> str:  # noqa: N802
        return f"{self.Parent.FolderPath if self.Parent else chr(92)}{chr(92)}{self.Name}"


class CopyDraft:
    """The new email a copy attaches the item to: never saved, sent or shown, only closed without saving."""

    def __init__(self, app: MailApp) -> None:
        object.__setattr__(self, "app", app)
        object.__setattr__(self, "item", None)
        object.__setattr__(self, "closed", [])

    @property
    def Attachments(self):  # noqa: N802
        return self

    def Add(self, item, kind):  # noqa: N802
        assert kind == outlook.OL_EMBEDDED_ITEM
        if item.refuse_copy is not None:
            raise item.refuse_copy
        object.__setattr__(self, "item", item)
        return self

    def SaveAsFile(self, path):  # noqa: N802 - what Outlook does: the attached item as a .msg
        open(path, "wb").write(self.item.data)

    def Close(self, how):  # noqa: N802
        assert how == outlook.OL_DISCARD, "a copy's new email is closed without saving"
        self.closed.append(how)

    def __getattr__(self, name: str):
        raise AssertionError(f"the intake try-out asked the copy's new email for {name}")


class MailSession:
    def __init__(self, inbox: MailFolder, sent: MailFolder) -> None:
        self.inbox, self.sent = inbox, sent
        self.root: MailFolder | None = None
        self.found: list[str] = []

    def GetItemFromID(self, entry: str, store: str = ""):  # noqa: N802 - an item found again by its place (release 5.265)
        def walk(folder: MailFolder):
            for item in folder.Items.items:
                if item._values.get("EntryID") == entry:
                    item._values["Parent"] = StoreParent(folder.FolderPath)
                    yield item
            for sub in folder.Folders.folders:
                yield from walk(sub)

        assert self.root is not None
        self.found.append(entry)
        for item in walk(self.root):
            assert store in ("", StoreParent.StoreID)
            return item
        raise com_error(NOT_FOUND)

    def GetDefaultFolder(self, number: int):  # noqa: N802
        if number == outlook.OL_FOLDER_INBOX:
            return self.inbox
        assert number == outlook.OL_FOLDER_SENT_MAIL, "only the Inbox and Sent Items are default folders it reads"
        return self.sent


class MailApp:
    """The running Outlook: its session's default mailbox, and the new emails its copies made."""

    def __init__(self, inbox: MailFolder, sent: MailFolder, *others: MailFolder) -> None:
        self.root = MailFolder("Mailbox - Dana Example", subfolders=[inbox, sent, *others])
        self.Session = MailSession(inbox, sent)  # noqa: N815
        self.Session.root = self.root
        self.drafts: list[CopyDraft] = []

    def CreateItem(self, kind):  # noqa: N802
        assert kind == outlook.OL_MAIL_ITEM
        self.drafts.append(CopyDraft(self))
        return self.drafts[-1]
