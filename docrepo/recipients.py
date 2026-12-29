"""Who an email goes to, as Outlook holds it, for Log progress (release 5.325; the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1583, 1591 and 1592). No Qt, and nothing here asks Outlook: it's
read from the draft's copy (its .msg's recipient table, ``save.Recipient``).

Enter in Log progress sends the draft in front, whoever filled it in, so what the window shows is what the owner agrees
to. Hence:

- **every name is shown** (1591): To, Cc and Bcc, none cut to "and others"; an address in place of a missing name, and
  beside a name two people share, or one that's itself another address;
- **what couldn't be read is said, never left out**: a row of the table that couldn't be read, or has neither a name nor an
  address, is counted (``unread``), and a table with no rows beside a To line with words is one that wasn't read;
  A row with a name and no address (a contact group, a name Outlook hasn't matched) is shown with "(no address)", always;
- **what was shown is what's sent** (1592): ``same`` compares two readings by each one's kind and address (its name when it
  has no address), so a changed address shows even under an unchanged name, and moving someone from To to Bcc shows too, as
  does one of two people alike added or taken off. ``outlook.send_draft`` compares them once more, on the very item it's
  about to send.
"""
from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from docrepo.save import Recipient

#: Each kind's word on the window's line, in Outlook's order; "" is one Outlook gave no kind for, never taken for To.
HEADS = (("to", "To"), ("cc", "Cc"), ("bcc", "Bcc"), ("", "Also"))
#: What the window and Enter say (decision 1592).
CHANGED_WORDS = "Who it goes to has changed: check it and press Enter again."
NOBODY_WORDS = "Nobody is in To, Cc or Bcc: add someone in Outlook, then press Enter again."
UNREAD_NOW_WORDS = "DocRepo can't read who it goes to any more: check it in Outlook, then press Enter again."
READ_NOW_WORDS = "DocRepo can read who it goes to now: check it and press Enter again."
NOT_READ = "DocRepo couldn't read who it goes to"
NO_ADDRESS = "DocRepo couldn't read an address for everyone it goes to"


@dataclass(frozen=True)
class Held:
    """One reading of who an email goes to: the rows read, how many couldn't be, whether the table was read at all, and
    Outlook's own To line, shown when the table wasn't."""

    rows: tuple[Recipient, ...] = ()
    unread: int = 0
    read: bool = True
    to_line: str = ""

    @property
    def whole(self) -> bool:
        """Whether everyone it goes to is known."""
        return self.read and not self.unread

    @property
    def known(self) -> bool:
        """Whether everyone it goes to is known by an address: what an email DocRepo opened needs to be sent (1592). A name
        alone doesn't say who gets it."""
        return self.whole and all(_clean(r.address) for r in self.rows)

    @property
    def nobody(self) -> bool:
        return self.whole and not self.rows

    @property
    def blank(self) -> bool:
        """Whether nothing at all could be read: no name, no count, no To line."""
        return not self.read and not self.rows and not self.unread and not self.to_line

    def same(self, other: Held) -> bool:
        return self._key() == other._key()

    def _key(self) -> tuple:
        return self.read, self.unread, sorted(_who(r) for r in self.rows), "" if self.read else self.to_line.casefold()


#: Nothing could be read: no copy, or Outlook wouldn't make one.
UNREAD = Held(read=False)


def _clean(text: str) -> str:
    """A name or address as one line, with no control or invisible characters: a captured word can't hide another, or
    turn the line round."""
    return " ".join("".join(" " if c.isspace() else c for c in text or "" if c.isspace() or unicodedata.category(c)[0] != "C").split())


def _kind(r: Recipient) -> str:
    return r.kind if r.kind in ("to", "cc", "bcc") else ""


def _address(r: Recipient) -> str:
    """An address to compare: lower case only, as ``casefold`` makes two different ones the same ("ß" and "ss")."""
    return _clean(r.address).lower()


def _who(r: Recipient) -> tuple[str, str, str]:
    """One recipient to compare: the kind and the address, or the name when there's no address."""
    return _kind(r), _address(r), "" if _address(r) else _clean(r.name).casefold()


def of(copy: Any) -> Held:
    """Who an email goes to, from its copy (``outlook.read_draft``); ``UNREAD`` with no copy."""
    if copy is None:
        return UNREAD
    found = tuple(getattr(copy, "recipients", None) or ())
    rows = tuple(r for r in found if _clean(r.name) or _clean(r.address))
    unread = int(getattr(copy, "recipients_unread", 0) or 0) + len(found) - len(rows)
    to_line = _clean(getattr(copy, "to", "") or "")
    return Held(rows, unread, bool(rows) or not (unread or to_line), to_line)


def lines(held: Held, before: Held | None = None) -> list[tuple[str, list[str]]]:
    """To, Cc and Bcc with every name read, in Outlook's order: [("To", ["Tom Becker", …]), …]. ``before`` is what was
    shown last, so a name whose address changed since shows its address."""
    known: dict[str, set[str]] = {}
    for r in (*held.rows, *(before.rows if before is not None else ())):
        known.setdefault(_clean(r.name).casefold(), set()).add(_address(r))

    def words(r: Recipient) -> str:
        name, address = _clean(r.name), _clean(r.address)
        if not name:
            return address
        if not address:
            return f"{name} (no address)"
        other = "@" in name and name.strip("'\"<> ").lower() != address.lower()  # a name that reads as an address
        return f"{name} <{address}>" if len(known[name.casefold()]) > 1 or other else name

    out = [(head, [words(r) for r in held.rows if _kind(r) == kind]) for kind, head in HEADS]
    return [(head, names or ["nobody"]) for head, names in out if names or (head == "To" and held.rows)]


def counts(held: Held) -> str:
    """How many are in each, for a list too long to see at once: "To 60, Cc 1"."""
    return ", ".join(f"{head} {n}" for kind, head in HEADS if (n := sum(_kind(r) == kind for r in held.rows)))


def joined(names: Iterable[str]) -> str:
    """Names on one line, with semicolons as Outlook has them: "Becker, Tom; Shah, Priya" can't be told apart by commas."""
    return "; ".join(names)


def changes(before: Held | None, now: Held) -> str:
    """What's different since it was shown, so a change far down a long list is seen: "added Cc Sam Lee. Taken off To Mike
    Ortiz". "" when either couldn't be read whole."""
    if before is None or not before.whole or not now.whole:
        return ""

    def words(rows: Counter, held: Held) -> list[str]:
        out = []
        for r in held.rows:
            if rows[_who(r)] > 0:  # counted, so one of two alike shows too
                rows[_who(r)] -= 1
                out.append(f"{dict(HEADS)[_kind(r)]} {lines(Held((r,)), Held((*now.rows, *before.rows)))[-1][1][0]}")
        return out

    was, are = Counter(_who(r) for r in before.rows), Counter(_who(r) for r in now.rows)
    added, gone = words(are - was, now), words(was - are, before)
    said = ". ".join(f"{word} {joined(names)}" for word, names in (("added", added), ("taken off", gone)) if names)
    return said.replace(". taken off", ". Taken off")


def unread_words(held: Held) -> str:
    """What to say of what couldn't be read; "" when everyone is known."""
    if held.whole:
        return ""
    if held.rows:
        return f"and {held.unread} more DocRepo couldn't read: check it in Outlook"
    return f"{NOT_READ}: check it in Outlook" + (f" (its To line says {held.to_line})" if held.to_line else "")


def not_known(held: Held) -> str:
    """Why an email DocRepo opened isn't sent (1592): who it goes to wasn't read, or not an address for each."""
    return NO_ADDRESS if held.whole else NOT_READ


def as_text(held: Held) -> str:
    """To as one line of names and addresses, for matching People."""
    rows: Iterable[Recipient] = (r for r in held.rows if _kind(r) == "to")
    return "; ".join(f"{r.name} <{r.address}>" for r in rows)
