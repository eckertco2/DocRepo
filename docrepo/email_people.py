"""The people on captured emails, suggested for the people list (release 5.320, the design workspace's
``docs/mods/email-people-plan.md``, decisions 1571 to 1580).

- **Reading** (``read_some``): each saved email's ``.msg`` once, without Outlook: its sender and its To, Cc and Bcc
  people, by name and SMTP address, into ``email_people``. An address of Exchange's own is no address. An email to more
  than ``MOST_RECIPIENTS`` people gives its sender only. An email with no copy to read gives its sender's name, as
  ``capture_emails`` has it. ``email_reads`` says which are done.
- **Suggesting** (``suggestions``): one line a person who isn't on the list, matched by address, then by name or alias;
  and one for a person on the list with no email address, seen under one.
- **Answering**: ``add``, ``same_as``, ``not_a_person`` and ``put_back``. Only these change anything: nobody is added
  without the owner (decision 1571).

Names and addresses in an email are data: cleaned, capped and shown as plain text (decision 1579).
"""
from __future__ import annotations

import logging
import re
import sqlite3
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from docrepo import msg, msg_meeting, people
from docrepo.captures import capture_folder
from docrepo.dates import long_date, stamp
from docrepo.db import transaction
from docrepo.email_threads import split_address
from docrepo.model import Model

log = logging.getLogger(__name__)

#: An email to more people than this gives its sender only (decision 1573).
MOST_RECIPIENTS = 50
#: The longest name or address kept.
MAX_TEXT = 200
#: How long one step reads for: it starts no email after it.
STEP_SECONDS = 0.3
#: What a line does when it's added.
NEW, ADDRESS = "new", "address"
#: Senders nobody writes to, by the start of their address (decision 1573).
_SYSTEM = re.compile(r"(?:.*[._+-])?(?:no[._-]?reply|do[._-]?not[._-]?reply|mailer-daemon|postmaster|bounces?)(?:[._+-].*)?@|microsoftexchange[0-9a-f]+@",
                     re.IGNORECASE)
#: What follows a comma that isn't a first name: a company's ending, a title after a name, or anything with a number in it.
_NOT_FIRST = re.compile(r"(?:inc|llc|ltd|co|corp|lp|plc|gmbh|pe|p\.e|phd|ph\.d|md|jr|sr|ii|iii|iv|esq|cpa|pmp|mba)\b\.?$|.*\d", re.IGNORECASE)


# ---- names and addresses ----
def clean(text: str) -> str:
    """A name or an address from an email: no control or invisible characters, runs of spaces as one, no quotes around it,
    and no longer than ``MAX_TEXT``."""
    seen = "".join(" " if c.isspace() else c for c in text or "" if c.isspace() or not unicodedata.category(c).startswith("C"))
    return " ".join(seen.split()).strip("'\"").strip()[:MAX_TEXT].strip()


def clean_name(name: str) -> str:
    """A name, cleaned, with no angle brackets: nothing Qt could take for markup, wherever it's shown (decision 1579)."""
    return clean(re.sub(r"[<>]", " ", name or ""))


def written(name: str) -> str:
    """A name as a person writes it: "Ortiz, Dana" is "Dana Ortiz"; a company's ("Crane, Inc.") stays (decision 1578)."""
    parts = [x.strip() for x in name.split(",")]
    if len(parts) == 2 and all(parts) and not _NOT_FIRST.match(parts[1]):
        return f"{parts[1]} {parts[0]}"
    return name


@lru_cache(maxsize=20_000)  # the same few thousand names, on every email
def name_key(name: str) -> str:
    """A name for matching: as written, with case, spaces and commas aside."""
    return "".join(written(name).replace(",", " ").split()).casefold()


@lru_cache(maxsize=20_000)
def is_system(address: str) -> bool:
    """Whether an address is one nobody writes to: a no-reply, a mail server's own."""
    return _SYSTEM.match(address) is not None


def _name_from(address: str) -> str:
    """A name for an address seen with none: "dana.ortiz@…" is "Dana Ortiz", else the address itself."""
    local = address.split("@", 1)[0]
    parts = re.split(r"[._]", local)
    if len(parts) in (2, 3) and all(re.fullmatch(r"[^\W\d_]+", x) for x in parts):
        return " ".join(x.capitalize() for x in parts)
    return address


def _who(name: str, address: str) -> tuple[str, str]:
    """Someone's name and address as kept: an address given as the name is the address, a formula is no name."""
    name, address = clean(name), clean(address).lower()
    inner, inside = split_address(name)
    if inside:
        name, address = inner, address or clean(inside).lower()
    name = clean_name(name)
    if not people.is_email(address) or re.search(r"[<>]", address):
        address = ""
    if name.startswith(("=", "+", "@")) or written(name).startswith(("=", "+")) or "@" in name:
        name = ""
    return name, address


# ---- reading ----
@dataclass(frozen=True)
class _Waiting:
    """A captured email whose people aren't read yet."""

    capture: str
    pos: int
    file: str | None
    sender: str
    saved: str


_UNREAD = ("FROM capture_emails e JOIN captures c ON c.id = e.capture "
           "WHERE NOT EXISTS (SELECT 1 FROM email_reads r WHERE r.capture = e.capture AND r.pos = e.pos)")


def unread(conn: sqlite3.Connection) -> int:
    """How many captured emails are still to be read."""
    return int(conn.execute(f"SELECT count(*) {_UNREAD}").fetchone()[0])  # noqa: S608 - DocRepo's own SQL


def _people_of(w: _Waiting, data_root: Path) -> tuple[str, list[tuple[str, str, str]]]:
    """How an email was read (``read``, or ``sender`` when only its sender's name is known), and who's on it: (kind, name,
    address). A file that's there and can't be opened just now raises its ``OSError``, for another try."""
    fallback = ("sender", [("from", *_who(w.sender, ""))])
    if not w.file:
        return fallback
    try:
        data = (capture_folder(data_root, w.capture, w.saved) / w.file).read_bytes()
        if msg_meeting.holds_meeting(data):  # nobody is read from a meeting, its sender neither (release 5.345)
            return "read", []
        email = msg.read(data)
    except OSError as e:
        if not isinstance(e, FileNotFoundError):
            raise
        return fallback
    except Exception as e:  # noqa: BLE001 - one email that can't be read never keeps the others from being read
        log.info("people on emails: %s's email %d couldn't be read (%s)", w.capture, w.pos, type(e).__name__)
        return fallback
    # "me": the owner sent it, by its own flag, so its sender is never suggested (decision 1573).
    # An address by another route may be of the person it was sent on behalf of, under the sender's name.
    own = email.sender_kind == "smtp" and email.sender_route in ("sender smtp", "sender address")
    found = [("me" if email.from_me else "from", *_who(email.sender or w.sender, email.sender_address if own else ""))]
    if len(email.recipients) <= MOST_RECIPIENTS:
        found += [(r.kind or "to", *_who(r.name, r.address if r.address_kind == "smtp" else "")) for r in email.recipients]
    return "read", found


def read_some(conn: sqlite3.Connection, data_root: Path, seconds: float = STEP_SECONDS,
              clock: Callable[[], float] = time.monotonic, skip: set[tuple[str, int]] | None = None) -> int:
    """Read the people on the next emails, newest first, for about ``seconds``, and keep them in one transaction. Returns
    how many emails it got through: 0 when none is left. One whose file can't be opened just now (locked by a backup, say)
    goes into ``skip``, still unread, and is passed over while it's there."""
    skip = set() if skip is None else skip
    rows = conn.execute(f"SELECT e.capture, e.pos, e.file, e.sender, c.saved {_UNREAD} "  # noqa: S608 - DocRepo's own SQL
                        "ORDER BY e.capture DESC, e.pos LIMIT ?", (200 + len(skip),)).fetchall()
    until = clock() + seconds
    done: list[tuple[_Waiting, str, list[tuple[str, str, str]]]] = []
    passed = 0
    for r in rows:
        if (r["capture"], r["pos"]) in skip:
            continue
        w = _Waiting(r["capture"], r["pos"], r["file"], r["sender"] or "", r["saved"])
        try:
            done.append((w, *_people_of(w, data_root)))
        except OSError as e:
            log.info("people on emails: %s's email %d couldn't be opened (%s)", w.capture, w.pos, type(e).__name__)
            skip.add((w.capture, w.pos))
            passed += 1
        if clock() >= until:
            break
    if done:
        with transaction(conn):
            for w, how, found in done:
                conn.execute("INSERT INTO email_reads (capture, pos, how) VALUES (?, ?, ?)", (w.capture, w.pos, how))
                conn.executemany("INSERT INTO email_people (capture, pos, n, kind, name, address) VALUES (?, ?, ?, ?, ?, ?)",
                                 [(w.capture, w.pos, n, kind, name, address) for n, (kind, name, address) in enumerate(found) if name or address])
    return len(done) + passed


# ---- suggesting ----
@dataclass
class Suggestion:
    """Someone on the owner's emails who could go on the people list. ``key`` is what an answer is kept by: the address, or
    "name:" and the name's key. ``person`` is someone on the list, for a line that only gives them an address."""

    key: str
    name: str
    address: str = ""
    emails: int = 0
    last: str = ""
    person: str | None = None
    names: tuple[str, ...] = ()

    @property
    def kind(self) -> str:
        return ADDRESS if self.person else NEW

    def words(self) -> str:
        """What adding it does."""
        if self.person:
            return "Fills in their address"
        return "New person" if self.address else "New person, no address seen"


@dataclass
class _Seen:
    """Everything seen under one key."""

    names: dict[str, int] = field(default_factory=dict)
    emails: set[str] = field(default_factory=set)
    last: str = ""

    def take(self, other: _Seen) -> None:
        for name, n in other.names.items():
            self.names[name] = self.names.get(name, 0) + n
        self.emails |= other.emails
        self.last = max(self.last, other.last)


def _gather(conn: sqlite3.Connection) -> dict[str, _Seen]:
    """Everyone on the live captures' emails, by address, or by name for those seen under no address. A name with no address
    joins the one address seen under that name (decision 1574). The owner, as the sender of an email of theirs, is left out
    under every address seen with that name."""
    seen: dict[str, _Seen] = {}
    by_name: dict[str, set[str]] = {}
    mine: set[str] = set()
    my_names: set[str] = set()
    # One email captured twice is one, by its Message-ID.
    emails = {(r[0], r[1]): (r[2] or f"{r[0]}/{r[1]}", (r[3] or r[4])[:10]) for r in conn.execute(
        "SELECT e.capture, e.pos, e.message_id, e.sent, c.saved FROM capture_emails e JOIN captures c ON c.id = e.capture WHERE c.discarded IS NULL")}
    rows = conn.execute("SELECT capture, pos, kind, name, address FROM email_people")
    rows.row_factory = None  # plain tuples: there may be a hundred thousand
    for capture, pos, kind, name, address in rows:
        email = emails.get((capture, pos))
        nk = name_key(name) if name else ""
        key = address or (f"name:{nk}" if nk else "")
        if email is None or not key or (address and is_system(address)):
            continue
        s = seen.get(key)
        if s is None:
            s = seen[key] = _Seen()
        if kind == "me":
            mine.add(key)
            my_names.add(nk)
        if name:
            s.names[name] = s.names.get(name, 0) + 1
        s.emails.add(email[0])
        if email[1] > s.last:
            s.last = email[1]
        if address and nk:
            by_name.setdefault(nk, set()).add(address)
    for nk, addresses in by_name.items():
        alone = seen.get(f"name:{nk}")
        if alone is not None and len(addresses) == 1:
            seen[next(iter(addresses))].take(seen.pop(f"name:{nk}"))
    my_names.discard("")
    return {k: s for k, s in seen.items() if k not in mine and not any(name_key(n) in my_names for n in s.names)}


def suggestions(conn: sqlite3.Connection, model: Model, me: str | None = None) -> list[Suggestion]:
    """The people to suggest, the most emails first (decisions 1573 to 1576): nobody already on the list, by address or by
    name, nobody answered, and never ``me``, the owner's own person."""
    addresses = {p.email.strip().lower() for p in model.people.values() if p.email}
    named: dict[str, set[str]] = {}
    for p in model.people.values():
        for n in (p.name, *p.aliases):
            named.setdefault(name_key(n), set()).add(p.id)
    answered: dict[str, str | None] = {}
    for r in conn.execute("SELECT key, person FROM email_people_answers"):
        answered[r["key"]] = r["person"]
        if r["person"] and r["key"].startswith("name:"):  # a name answered as someone is theirs, as an alias is
            named.setdefault(r["key"][5:], set()).add(r["person"])
    out: list[Suggestion] = []
    for key, s in _gather(conn).items():
        address = "" if key.startswith("name:") else key
        if key in answered or address in addresses:
            continue
        names = tuple(n for n, _ in sorted(s.names.items(), key=lambda x: (-x[1], x[0])))
        if names and answered.get(f"name:{name_key(names[0])}", "") is None:
            continue  # answered Not a person when only its name was known, or under another address
        here = {pid for n in names for pid in named.get(name_key(n), ()) if pid in model.people}
        base = Suggestion(key, written(names[0]) if names else _name_from(address), address, len(s.emails), s.last, names=names)
        if here:
            person = model.people[next(iter(here))]
            if len(here) > 1 or person.id == me or person.email or not address or person.status != "active":
                continue  # on the list, with an address or none to give
            base.person, base.name = person.id, person.name
        out.append(base)
    return sorted(out, key=lambda x: (-x.emails, x.name.casefold(), x.key))


def left_out(conn: sqlite3.Connection) -> list[Suggestion]:
    """Those answered Not a person, by name."""
    seen = _gather(conn)
    out = []
    for r in conn.execute("SELECT key, name FROM email_people_answers WHERE person IS NULL AND key = line"):
        s = seen.get(r["key"], _Seen())
        address = "" if r["key"].startswith("name:") else r["key"]
        out.append(Suggestion(r["key"], r["name"], address, len(s.emails), s.last))
    return sorted(out, key=lambda x: (x.name.casefold(), x.key))


# ---- answering ----
def _answer(conn: sqlite3.Connection, s: Suggestion, person: str | None, at: datetime) -> None:
    """Keep the answer to a line: by its key, and by its names too, so it holds when a later email gives the same name an
    address, or a second one. Not a person keeps the usual name only, as a shared mailbox may carry people's names."""
    names = s.names if person else s.names[:1]
    for key in dict.fromkeys([s.key, *(f"name:{name_key(n)}" for n in names)]):
        conn.execute("INSERT INTO email_people_answers (key, person, name, at, line) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET person = excluded.person, name = excluded.name, at = excluded.at, line = excluded.line",
                     (key, person, s.name, stamp(at), s.key))


@dataclass
class Added:
    """What Add did: how many people were added, how many got an address, and the names left out as already there."""

    people: int = 0
    addresses: int = 0
    skipped: list[str] = field(default_factory=list)

    def words(self) -> str:
        bits = [_people(self.people) + " added"] if self.people or not self.addresses else []
        if self.addresses:
            bits.append(f"{self.addresses} email address{'es' if self.addresses != 1 else ''} filled in")
        words = ", ".join(bits) + "."
        if self.skipped:
            words += f" Left out: {', '.join(self.skipped[:3])}{' and more' if len(self.skipped) > 3 else ''}, as that name is already on the list."
        return words


def _people(n: int) -> str:
    return f"{n} {'person' if n == 1 else 'people'}"


def add(conn: sqlite3.Connection, chosen: Sequence[Suggestion], at: datetime) -> Added:
    """Add each to the people list under its ``name``, or fill in the address of the person it's for, all in one transaction.
    A name someone already has is left, so two lines never make two people of one name by accident."""
    out = Added()
    note = f"Added on {long_date(at.date(), at.date())} from your emails. Hours aren't set yet."
    with transaction(conn):
        rows = conn.execute("SELECT name AS n FROM people UNION ALL SELECT alias FROM person_aliases").fetchall()
        taken = {name_key(r["n"]) for r in rows}
        for s in chosen:
            if s.person:
                if conn.execute("SELECT 1 FROM people WHERE id = ? AND coalesce(email, '') = ''", (s.person,)).fetchone():
                    people.update_person(conn, s.person, email=s.address)
                    out.addresses += 1
                else:
                    out.skipped.append(s.name)
                continue
            name = clean_name(s.name)
            if not name:
                raise people.PeopleError("A person needs a name.")
            if name_key(name) in taken:
                out.skipped.append(name)
                continue
            pid = people.add_person(conn, name, email=s.address or None, added_note=note)
            taken.add(name_key(name))
            _answer(conn, s, pid, at)  # so a name corrected here isn't suggested again as the email has it
            out.people += 1
    return out


def same_as(conn: sqlite3.Connection, chosen: Iterable[Suggestion], person: str, at: datetime) -> None:
    """Each is this person (decision 1577): the name becomes an alias unless anyone has it already, and the address theirs
    when they had none."""
    with transaction(conn):
        model = Model(conn)
        p = model.people.get(person)
        if p is None:
            raise people.PeopleError(f"There's no person {person}.")
        taken = {name_key(n) for x in model.people.values() for n in (x.name, *x.aliases)}
        aliases, address = list(p.aliases), p.email
        for s in chosen:
            # The names as the emails have them; a name made from the address isn't one. No commas: the person's Edit form
            # reads its aliases split by them.
            for n in s.names:
                if name_key(n) not in taken:
                    taken.add(name_key(n))
                    aliases.append(clean(written(n).replace(",", " ")))
            address = address or s.address
            _answer(conn, s, person, at)
        if aliases != list(p.aliases):
            people.update_person(conn, person, aliases=aliases)
        if address and not p.email:
            people.update_person(conn, person, email=address)


def not_a_person(conn: sqlite3.Connection, chosen: Iterable[Suggestion], at: datetime) -> None:
    """Each is a group, a shared mailbox or the like: not suggested again until it's put back."""
    with transaction(conn):
        for s in chosen:
            _answer(conn, s, None, at)


def put_back(conn: sqlite3.Connection, keys: Iterable[str]) -> None:
    """Suggest again what was answered Not a person."""
    with transaction(conn):
        conn.executemany("DELETE FROM email_people_answers WHERE line = ? AND person IS NULL", [(k,) for k in keys])
