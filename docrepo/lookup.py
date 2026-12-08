"""What the glossary lookup lists, besides one glossary's rows (release 5.239, the design workspace's
``docs/mods/group-b-2026-12-03-plan.md``, asks 7 and 9 of the owner's memo of 2026-12-03, decisions 1052 to 1060).

- **People** (decision 1052) are searched beside the glossaries, as one list: the active people, the owner included, each
  found when every word typed starts a word of their name, an alias, their role, their group, their email's name part
  (split at ``.``, ``_`` and ``-``) or their whole email, case and accents aside (``glossaries.fold``). They're ranked on
  the glossary rows' scale of 0 to 3: 0 a name or alias that's what was typed, 1 one that starts with it, 2 every word
  starting a word of the name or an alias, 3 the rest (a word found only in the role, the group or the email). Within a
  rank, people come before glossary rows, A to Z by name. ``@`` first keeps to people.
- **Glossaries searched only when named** (decisions 1056 to 1058): ``Settings.glossary_named_only`` lists the glossaries
  the lookup leaves out of what's typed over everything. Each is searched when it's picked from the empty box's list, or
  when its name and a colon come first ("Plant tags: P-204"), which searches that glossary alone, searched by default or
  not. A glossary imported with more than ``BIG`` rows starts only when named.

Nothing here touches Qt or writes: ``ui/glossary_lookup.py`` draws what ``find`` lists, and ``ui/lists/glossaries.py`` sets
the list of glossaries only when named.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from docrepo import glossaries
from docrepo.glossaries import LOOKUP_SHOWN, NAME_MAX, FoundIn, Glossary, fold, words_of

if TYPE_CHECKING:
    from docrepo.model import Person

#: Decision 1057: a glossary imported with more rows than this starts only when named, so typing over everything stays
#: within its 50 ms a key (about 1.2 to 1.8 µs a row, so roughly 30,000 rows searched at once).
BIG = 5_000
#: What splits an email's name part into words (decision 1052): "tom.becker" is "tom" and "becker".
_EMAIL_SPLIT = re.compile(r"[._-]+")
#: What splits a word of a name into the parts it's also found by: "o'brien" by "brien" too, "smith," by "smith".
_WORD_SPLIT = re.compile(r"[\W_]+")
#: A name in "Name <email>" holding any of these is quoted (decision 1054), as an email's To box reads it.
_SPECIALS = set(',;"<>@()[]:\\')


@dataclass(frozen=True)
class PersonWords:
    """A person ready to match: their folded name and aliases, their words, and the words of their role, group and email."""

    person: Person
    names: tuple[str, ...]            # the name, then each alias, folded
    name_parts: frozenset[str]        # the words of those
    other_parts: frozenset[str]       # the words of role and group, the email's name part split at . _ -, and the whole email
    sort: str                         # the folded name, for A to Z


@dataclass(frozen=True)
class PersonFound:
    """A person the lookup lists, with their rank (decision 1052)."""

    person: Person
    rank: int


@dataclass(frozen=True)
class Listing:
    """What the lookup lists for what's typed (decisions 1052 and 1058)."""

    rows: list[PersonFound | FoundIn]  # in the list's order, at most the limit
    people: int = 0                    # people matching, in all
    total: int = 0                     # glossary rows matching, in all
    named: Glossary | None = None      # the glossary named first (decision 1058), searched alone
    people_only: bool = False          # "@" first
    searched: tuple[Glossary, ...] = ()  # the glossaries searched
    unnamed: str = ""                  # a word and a colon first that named no glossary


def _words(text: str | None) -> set[str]:
    """The folded words of ``text``, each also split at what isn't a letter or a digit."""
    out: set[str] = set()
    for w in fold(text or "").split():
        out.add(w)
        out.update(x for x in _WORD_SPLIT.split(w) if x)
    return out


def people_index(people: Iterable[Person]) -> list[PersonWords]:
    """The active people, ready to match: built once each time the lookup opens, not on each key."""
    out: list[PersonWords] = []
    for p in people:
        if p.status != "active":
            continue
        names = tuple(n for n in (fold(x) for x in (p.name, *p.aliases)) if n)
        name_parts: set[str] = set()
        for n in names:
            name_parts |= _words(n)
        other = _words(p.role) | _words(p.group)
        email = fold(p.email or "")
        if email:
            other.add(email)
            other.update(x for x in _EMAIL_SPLIT.split(email.split("@", 1)[0]) if x)
        out.append(PersonWords(p, names, frozenset(name_parts), frozenset(other), fold(p.name)))
    return out


def _starts(parts: Iterable[str], word: str) -> bool:
    return any(x.startswith(word) for x in parts)


def _rank(pw: PersonWords, words: Sequence[str], whole: str) -> int | None:
    """A person's rank for ``words`` (decision 1052), or None when some word starts none of their words."""
    if whole in pw.names:
        return 0
    if any(n.startswith(whole) for n in pw.names):
        return 1
    if all(_starts(pw.name_parts, w) for w in words):
        return 2
    if all(_starts(pw.name_parts, w) or _starts(pw.other_parts, w) for w in words):
        return 3
    return None


def people_found(index: Sequence[PersonWords], words: Sequence[str], limit: int = LOOKUP_SHOWN) -> tuple[list[PersonFound], int]:
    """The people every word (folded, as ``glossaries.words_of`` gives them) finds, ranked, then A to Z, at most ``limit``;
    and how many in all. No words: everyone, A to Z, at rank 2 (for "@" alone)."""
    if not words:
        found = [(2, pw.sort, pw.person) for pw in index]
    else:
        whole = " ".join(words)
        found = [(r, pw.sort, pw.person) for pw in index if (r := _rank(pw, words, whole)) is not None]
    found.sort(key=lambda x: (x[0], x[1]))
    return [PersonFound(p, r) for r, _s, p in found[:limit]], len(found)


def by_default(glossary_id: int, named_only: Collection[str]) -> bool:
    """Whether a glossary is searched by default (decision 1056): it isn't on the list of those only when named."""
    return str(glossary_id) not in named_only


def searched_by_default(listed: Sequence[Glossary], named_only: Collection[str]) -> list[Glossary]:
    return [g for g in listed if by_default(g.id, named_only)]


def not_searched(listed: Sequence[Glossary], named_only: Collection[str]) -> list[Glossary]:
    """The glossaries searched only when named, in the list's order: the hint line names them when nothing's found."""
    return [g for g in listed if not by_default(g.id, named_only)]


def starts_named_only(rows: int) -> bool:
    """Decision 1057: a glossary imported with more than ``BIG`` rows starts only when named."""
    return rows > BIG


def named_first(typed: str, listed: Sequence[Glossary]) -> tuple[Glossary | None, str, str]:
    """A glossary's name and a colon first (decision 1058): (the glossary, the words after the colon, ""). The text before
    the first colon, within 80 characters and holding no "@", names a glossary when it's its whole name, else, with at
    least 3 characters, the start of its name, else the start of a word of its name; at each step the first in the lookup's
    list wins. Naming none: (None, the whole text, the words before the colon when they're 3 characters or more, else "")."""
    at = typed.find(":")
    if at < 0:
        return None, typed, ""
    head = typed[:at]
    key = fold(head)
    if not key or len(head) > NAME_MAX or "@" in head:
        return None, typed, ""
    names = [(g, fold(g.name)) for g in listed]
    tests = [lambda n: n == key]
    if len(key) >= 3:
        tests += [lambda n: n.startswith(key), lambda n: any(w.startswith(key) for w in n.split())]
    for test in tests:
        g = next((g for g, n in names if test(n)), None)
        if g is not None:
            return g, typed[at + 1:].strip(), ""
    return None, typed, " ".join(head.split()) if len(key) >= 3 else ""


def merged(people: Sequence[PersonFound], rows: Sequence[FoundIn], limit: int = LOOKUP_SHOWN) -> list[PersonFound | FoundIn]:
    """People and glossary rows as one list (decision 1052): the lower rank first, people before rows within a rank, each
    kind otherwise in its own order; at most ``limit``."""
    keyed = [((p.rank, 0, n), p) for n, p in enumerate(people)] + [((r.rank, 1, n), r) for n, r in enumerate(rows)]
    keyed.sort(key=lambda x: x[0])
    return [x for _k, x in keyed[:limit]]


def find(conn: sqlite3.Connection, index: Sequence[PersonWords], typed: str, listed: Sequence[Glossary],
         recent: Sequence[str] = (), named_only: Collection[str] = (), limit: int = LOOKUP_SHOWN) -> Listing:
    """What the lookup lists for ``typed`` (decisions 1052 and 1058): after "@", people alone; after a glossary's name and a
    colon, that glossary's rows alone; else people and the glossaries searched by default, ranked as one. Nothing typed
    lists nothing: the window shows its list of people and glossaries then."""
    typed = typed.strip()
    if not typed:
        return Listing([])
    if typed.startswith("@"):
        people, n = people_found(index, words_of(typed[1:]), limit)
        return Listing(list(people), people=n, people_only=True)
    g, rest, unnamed = named_first(typed, listed)
    if g is not None:
        found, total = glossaries.lookup(conn, g, rest, limit)
        return Listing([FoundIn(f.pos, f.cells, g.id) for f in found], total=total, named=g, searched=(g,))
    words = words_of(typed)
    if not words:
        return Listing([])
    people, n = people_found(index, words, limit)
    searched = searched_by_default(listed, named_only)
    # Every glossary searched by default: no list of IDs, so one imported while the lookup is open is found too.
    among = None if len(searched) == len(listed) else [x.id for x in searched]
    rows, total = glossaries.lookup_all(conn, typed, recent, limit, among=among)
    return Listing(merged(people, rows, limit), people=n, total=total, searched=tuple(searched), unnamed=unnamed)


def _counted(n: int, shown: int, one: str, many: str) -> str:
    """ "1 person", "3 people", or "50 of 312 rows" when not all are listed."""
    return f"{shown} of {n:,} {many}" if n > shown else f"{n:,} {one if n == 1 else many}"


def title(listing: Listing, listed: Sequence[Glossary], named_only: Collection[str], people_in_all: int) -> str:
    """The line over the box (decision 1053): what was searched, then the counts. "People and 2 of 3 glossaries · 1 person
    · 4 rows"; "People · 6 people" after "@"; a glossary named first, its own title, as one glossary's rows have it."""
    shown_people = sum(isinstance(x, PersonFound) for x in listing.rows)
    shown_rows = len(listing.rows) - shown_people
    people = _counted(listing.people, shown_people, "person", "people")
    rows = _counted(listing.total, shown_rows, "row", "rows")
    if listing.named is not None:
        return f"{listing.named.name} · {rows}"
    if listing.people_only:
        return f"People · {people}"
    searched = searched_by_default(listed, named_only)
    if not searched:
        glossary_part = ""
    elif len(searched) < len(listed):
        glossary_part = f"{len(searched)} of {len(listed)} glossaries"
    elif len(listed) == 1:
        glossary_part = listed[0].name
    else:
        glossary_part = f"{len(listed)} glossaries"
    if people_in_all:
        scope = f"People and {glossary_part}" if glossary_part else "People"
    else:
        scope = glossary_part or "Nothing searched by default"
    counts = [x for x, n in ((people, listing.people), (rows, listing.total)) if n]
    return " · ".join([scope, *(counts or ["nothing found"])])


def person_cells(p: Person) -> tuple[str, str, str, str]:
    """A person's row (decision 1054): name, email, role and group, "" for none, each with its spacing made single."""
    return tuple(" ".join((x or "").split()) for x in (p.name, p.email, p.role, p.group))  # type: ignore[return-value]


def name_and_email(p: Person) -> str:
    """Ctrl+Shift+C (decision 1054): "Name <email>", which Outlook's To box takes; a name holding any of
    ``, ; " < > @ ( ) [ ] :`` (or a backslash) quoted, with ``"`` and ``\\`` escaped. "" for a person with no email."""
    email = (p.email or "").strip()
    if not email:
        return ""
    name = " ".join(p.name.split())
    if _SPECIALS & set(name):
        name = '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"{name} <{email}>"
