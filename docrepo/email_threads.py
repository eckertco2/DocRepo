"""A conversation as a tree (release 5.277, the design workspace's ``docs/mods/file-navigation-plan.md``, release C,
decisions 1329 to 1331): which email answers which, the emails DocRepo doesn't hold, where it forks, its branches, the
rows the work window's Emails page draws, and whose turn it is.

**Each email's parent** (1329) is found by the first of four rules that finds one:

1. *By the index:* among the conversation's emails whose conversation index is a proper prefix of this one's
   (``conversations.within``), the one with the most levels.
2. *By In-Reply-To:* the email whose Message-ID it names.
3. *By References:* the last email DocRepo holds that it names.
4. *None:* the email is a root.

**Gaps** (1330) come from the index alone: an email k + d levels deep whose parent by rule 1 has k levels answers d - 1
emails DocRepo doesn't hold, and a root by rule 4 with k levels has k above it, the conversation's first among them. Two
emails whose indexes share a missing level share that gap. A gap's time is its level's (``conversations.level_times``),
said as "about". Rules 2 to 4 give none.

**Forks and branches.** An email with two answers or more (a gap counting as one) is a fork, and each of its answers starts
a **branch**, named after its first email's sender ("Lee's"), in time order. A conversation that never forks is one plain
list. The rows go depth first, answers in time order; a reply keeps its parent's level unless its parent forks, when each
answer steps one level in (Venolia's narrow tree), so a chain of replies stays on one level. Each branch takes the next of
four lanes (colours), none before the first fork.

**Your turn** (1331): a branch that ends with an email isn't the owner's, which names the owner in its To line (by their
People record's name, another name of theirs or their address), or whose To line DocRepo didn't keep. With no owner named
in Settings, it's never anyone's turn.

Nothing here touches Qt or Outlook, so it's tested in the fast run.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from email.utils import parseaddr

from docrepo import conversations
from docrepo.conversations import message_ids
from docrepo.dates import long_date, to_date
from docrepo.email_conversations import Conversation, Email
from docrepo.model import Model

EMAIL, GAP = "email", "gap"
#: How many branch colours there are (``tokens.branch_colour``): a fifth branch takes the first's again.
LANES = 4
#: The order menu's picks (1331), kept in app state for every work window.
ORDERS = {"turn": "Your turn first", "newest": "Newest first"}


# ---- the owner ----
def split_address(who: str) -> tuple[str, str]:
    """A sender's or a To name's name and address: "Dana Ortiz <dana@example.com>" is ("Dana Ortiz", "dana@example.com"),
    "Dana Ortiz" is ("Dana Ortiz", "") and "dana@example.com" is ("", "dana@example.com")."""
    text = (who or "").strip()
    name, address = parseaddr(text)
    if "@" not in address:
        return text.strip('"').strip(), ""
    if not name and "<" in text:
        name = text.split("<", 1)[0].strip().strip('"')
    return name.strip(), address.strip()


def name_of(who: str) -> str:
    """A sender's name, else their address: what a row and a branch say."""
    name, address = split_address(who)
    return name or address


def first_name(name: str) -> str:
    """A name's first name: "Dana" of "Dana Ortiz" and of "Ortiz, Dana", as directories write it; an address whole."""
    if not name or "@" in name:
        return name
    if "," in name:
        after = name.split(",", 1)[1].strip()
        if after:
            return after.split()[0]
    return name.split()[0]


@dataclass(frozen=True)
class Owner:
    """The owner as their emails name them (1331): their People record's name, its other names, and its address, each
    lowercased."""

    name: str
    names: frozenset[str]
    addresses: frozenset[str]

    @classmethod
    def of(cls, model: Model, person_id: str | None) -> Owner | None:
        """The owner Settings names, from People; None when Settings names nobody, or someone People doesn't have."""
        p = model.people.get(person_id) if person_id else None
        if p is None:
            return None
        names = {n.strip().lower() for n in [p.name, *(p.aliases or [])] if n and n.strip()}
        addresses = {p.email.strip().lower()} if p.email and p.email.strip() else set()
        return cls(p.name, frozenset(names), frozenset(addresses))

    def is_me(self, who: str) -> bool:
        """Whether a sender or a name in a To line is the owner."""
        name, address = split_address(who)
        return bool(name and name.lower() in self.names or address and address.lower() in self.addresses)

    def named_in(self, to: str) -> bool:
        """Whether an email's To line (names split at ";", as Outlook writes it) names the owner."""
        return any(self.is_me(part) for part in (to or "").split(";") if part.strip())


# ---- the tree ----
@dataclass
class Node:
    """One email of the conversation, or a gap: emails DocRepo doesn't hold (``count`` of them, ``times`` theirs, oldest
    first, in UTC). ``rule`` says how its parent was found (1 to 4; 0 for a gap)."""

    kind: str
    email: Email | None = None
    parent: int | None = None
    answers: list[int] = field(default_factory=list)
    rule: int = 0
    count: int = 0
    times: list[datetime] = field(default_factory=list)
    branch: int = -1
    line: int = -1

    @property
    def at(self) -> datetime:
        """When it was sent, on this computer's clock, for the order: a gap's first email's, as its index says."""
        if self.email is not None:
            return _when(self.email.at)
        return self.times[0].astimezone().replace(tzinfo=None) if self.times else datetime.min


@dataclass
class Branch:
    """A stretch of the tree on one level: a fork's answer and the chain after it, up to the next fork or the end, or the
    trunk before the first fork (``lane`` -1). ``name`` is its first email's sender; ``leaf`` says it ends with no answer."""

    first: int
    lane: int
    name: str = ""
    nodes: list[int] = field(default_factory=list)
    leaf: bool = False
    turn: bool = False
    #: Its newest email's node, -1 when it holds none.
    newest: int = -1

    @property
    def forked(self) -> bool:
        return self.lane >= 0


@dataclass
class Line:
    """One row of the tree (1329): an email or a gap, at its ``level`` (20 px each), in its branch's ``lane`` (-1 for
    none), with its line joining the row above in its chain (``joins_up``) and going on below (``joins_down``)."""

    node: int
    kind: str
    email: Email | None
    level: int
    lane: int
    branch: int
    joins_up: bool
    joins_down: bool
    count: int = 0
    times: tuple[datetime, ...] = ()

    @property
    def choosable(self) -> bool:
        """Up and Down stop on an email, never a gap (1330)."""
        return self.kind == EMAIL


@dataclass
class Thread:
    """A conversation as a tree: its nodes, its branches and its rows."""

    conversation: Conversation
    nodes: list[Node]
    branches: list[Branch]
    lines: list[Line]

    @property
    def forks(self) -> bool:
        return any(b.forked for b in self.branches)

    @property
    def turn(self) -> bool:
        return any(b.turn for b in self.branches)

    def leaves(self) -> list[Branch]:
        """The branches it reads as: those that end, in the rows' order."""
        return [b for b in self.branches if b.leaf]

    def turns(self) -> list[Branch]:
        return [b for b in self.branches if b.turn]

    def first_line(self) -> int:
        """The row chosen when it's opened (1328): the newest email of a branch where it's the owner's turn, else its
        newest email."""
        lines = [self.nodes[b.newest].line for b in self.turns() if b.newest >= 0]
        lines = lines or [i for i, x in enumerate(self.lines) if x.kind == EMAIL]
        if not lines:
            return -1
        return max(lines, key=lambda i: (self.nodes[self.lines[i].node].at, i))

    def line_of(self, email: Email) -> int:
        """The row of one of its emails (by its capture and position), -1 when it isn't one."""
        return next((i for i, x in enumerate(self.lines) if x.email is not None and x.email.ref == email.ref), -1)

    def parent_email(self, line: int) -> tuple[Email | None, Node | None]:
        """What a row's email answers: (the email, None), or (None, the gap) when it answers emails DocRepo doesn't hold,
        or (None, None) for a root."""
        node = self.nodes[self.lines[line].node]
        if node.parent is None:
            return None, None
        p = self.nodes[node.parent]
        return (p.email, None) if p.kind == EMAIL else (None, p)

    def answered_by(self, line: int) -> Email | None:
        """The email a gap's row leads to: its first answer DocRepo holds (Find in Outlook opens it, 1330)."""
        node = self.nodes[self.lines[line].node]
        seen = 0
        while node.kind == GAP and node.answers and seen < len(self.nodes):
            node = self.nodes[sorted(node.answers, key=lambda i: self._order(i))[0]]
            seen += 1
        return node.email if node.kind == EMAIL else None

    def _order(self, i: int) -> tuple:
        n = self.nodes[i]
        e = n.email
        return (n.at, e.saved if e else "", e.capture if e else "", e.pos if e else -1, i)


def _when(at: str) -> datetime:
    """A stored time ("YYYY-MM-DD HH:MM", with seconds or without a time), for the order."""
    try:
        return datetime.fromisoformat((at or "").strip()).replace(tzinfo=None)
    except ValueError:
        return datetime.min


def _levels(email: Email) -> int:
    return conversations.replies(email.index) if email.index else -1


def _prefix(index: str, levels: int) -> str:
    """An index's first ``levels`` response levels with its header, as hex: the index of the email that deep in its chain."""
    return conversations.clean_hex(index)[:(conversations.HEADER + levels * conversations.LEVEL) * 2]


def _parents(emails: list[Email]) -> list[tuple[int | None, int]]:
    """Each email's parent (an index into ``emails``) and the rule that found it (1329)."""
    by_id: dict[str, int] = {}
    for i, e in enumerate(emails):
        for mid in message_ids(e.message_id)[:1]:
            by_id.setdefault(mid, i)
    out: list[tuple[int | None, int]] = []
    for i, e in enumerate(emails):
        found: tuple[int | None, int] = (None, 4)
        if e.index and conversations.key(e.index):
            within = [j for j, o in enumerate(emails) if j != i and o.index and conversations.within(e.index, o.index)]
            if within:
                found = (max(within, key=lambda j: (_levels(emails[j]), -j)), 1)
        if found[0] is None:
            j = next((by_id[m] for m in message_ids(e.in_reply_to)[:1] if by_id.get(m, i) != i), None)
            if j is not None:
                found = (j, 2)
        if found[0] is None:
            j = next((by_id[m] for m in reversed(message_ids(e.refs)) if by_id.get(m, i) != i), None)
            if j is not None:
                found = (j, 3)
        out.append(found)
    # A loop (two emails each naming the other, which only broken headers give) is cut at an email of the loop itself:
    # one that only leads into it keeps its parent.
    for i in range(len(out)):
        seen, at = {i}, out[i][0]
        while at is not None:
            if at == i:
                out[i] = (None, 4)
                break
            if at in seen:
                break
            seen.add(at)
            at = out[at][0]
    return out


def build(cv: Conversation, owner: Owner | None = None, to_of: Callable[[Email], str] | None = None) -> Thread:
    """The tree of one conversation (1329), with whose turn it is (1331): ``to_of`` gives an email's To line as DocRepo
    kept it ("" when it wasn't kept)."""
    emails = list(cv.emails)
    nodes = [Node(EMAIL, e) for e in emails]
    found = _parents(emails)
    missing: dict[str, int] = {}  # a missing email's index (its prefix), its node

    def gap(prefix: str, times: list[datetime], levels: int, parent: int | None) -> int:
        at = missing.get(prefix)
        if at is None:
            at = missing[prefix] = len(nodes)
            when = [times[levels]] if levels < len(times) else []
            nodes.append(Node(GAP, None, parent, count=1, times=when))
        return at

    for i, (p, rule) in enumerate(found):
        e = emails[i]
        nodes[i].rule = rule
        above, start = p, None
        if rule == 1 and p is not None:
            start = _levels(emails[p]) + 1
        elif rule == 4 and _levels(e) > 0:
            start = 0
        if start is not None:
            times = conversations.level_times(e.index)
            for level in range(start, _levels(e)):
                above = gap(_prefix(e.index, level), times, level, above)
        nodes[i].parent = above
    for i, n in enumerate(nodes):
        if n.parent is not None:
            nodes[n.parent].answers.append(i)
    # A missing email with one answer, itself missing, is one gap with the count of both.
    for i, n in enumerate(nodes):
        if n.kind != GAP or n.count == 0 or n.parent is not None and nodes[n.parent].kind == GAP and len(nodes[n.parent].answers) == 1:
            continue
        while len(n.answers) == 1 and nodes[n.answers[0]].kind == GAP:
            child = nodes[n.answers[0]]
            n.count += child.count
            n.times += child.times
            n.answers = child.answers
            for a in n.answers:
                nodes[a].parent = i
            child.count, child.answers = 0, []
    thread = Thread(cv, nodes, [], [])
    _rows(thread)
    _turns(thread, owner, to_of)
    return thread


def _rows(t: Thread) -> None:
    """The rows, depth first with answers in time order; levels step in only at a fork, and each fork's answer starts a
    branch on the next lane (1329)."""
    nodes = t.nodes
    live = [i for i, n in enumerate(nodes) if n.kind == EMAIL or n.count]
    roots = sorted((i for i in live if nodes[i].parent is None), key=t._order)
    lanes = [0]

    def branch(first: int, lane: int) -> int:
        t.branches.append(Branch(first, lane))
        return len(t.branches) - 1

    stack = [(r, 0, branch(r, -1)) for r in reversed(roots)]
    while stack:
        i, level, b = stack.pop()
        n = nodes[i]
        n.branch = b
        t.branches[b].nodes.append(i)
        n.line = len(t.lines)
        parent = nodes[n.parent] if n.parent is not None else None
        t.lines.append(Line(i, n.kind, n.email, level, t.branches[b].lane, b,
                            joins_up=parent is not None and len(parent.answers) == 1, joins_down=bool(n.answers),
                            count=n.count, times=tuple(n.times)))
        kids = sorted(n.answers, key=t._order)
        if len(kids) == 1:
            stack.append((kids[0], level, b))
        elif kids:
            made = []
            for k in kids:
                made.append((k, level + 1, branch(k, lanes[0] % LANES)))
                lanes[0] += 1
            stack.extend(reversed(made))
        else:
            t.branches[b].leaf = True
    for br in t.branches:
        first = next((nodes[i].email for i in _chain(t, br.first) if nodes[i].email is not None), None)
        br.name = name_of(first.sender) if first is not None else ""
        held = [i for i in br.nodes if nodes[i].email is not None]
        br.newest = max(held, key=lambda i: (nodes[i].at, nodes[i].line)) if held else -1


def _chain(t: Thread, start: int) -> Iterable[int]:
    """A node and the ones after it on its level, up to a fork."""
    i: int | None = start
    seen = 0
    while i is not None and seen <= len(t.nodes):
        yield i
        seen += 1
        answers = t.nodes[i].answers
        i = answers[0] if len(answers) == 1 else None


def _turns(t: Thread, owner: Owner | None, to_of: Callable[[Email], str] | None) -> None:
    """Whose turn (1331): a branch that ends with an email that isn't the owner's and names them in its To line, or whose
    To line wasn't kept. An email whose sender wasn't kept (captured before release 5.74 and never filled in, decision 463)
    may be the owner's own, so it's nobody's turn."""
    if owner is None:
        return
    for b in t.branches:
        if not b.leaf or b.newest < 0:
            continue
        newest = t.nodes[b.newest].email
        if not newest.sender or owner.is_me(newest.sender):
            continue
        to = to_of(newest) if to_of is not None else ""
        b.turn = not to or owner.named_in(to)


# ---- in words ----
def branch_words(b: Branch, owner: Owner | None) -> str:
    """A branch's name (1329): "Lee's", or "your" for one the owner started."""
    if owner is not None and b.name and owner.is_me(b.name):
        return "your"
    first = first_name(b.name)
    return f"{first}'s" if first else "an unknown sender's"


def people_words(cv: Conversation, owner: Owner | None, most: int = 3) -> str:
    """Who has written in a conversation (1328): one person by their name, several by their first names, the owner as
    "you", ``most`` of them and then how many more; one more is named ("Dana, you, Lee and Sam"), being no longer."""
    names: list[str] = []
    for e in cv.emails:
        if not e.sender:
            continue
        if owner is not None and owner.is_me(e.sender):
            names.append("you")
        else:
            names.append(name_of(e.sender))
    names = list(dict.fromkeys(names))
    if not names:
        return "an unknown sender"
    if len(names) == 1:
        return "You" if names[0] == "you" else names[0]
    short = list(dict.fromkeys(n if n == "you" else first_name(n) for n in names))
    if len(short) > most + 1:
        return ", ".join(short[:most]) + f" and {len(short) - most} more"
    return short[0] if len(short) == 1 else ", ".join(short[:-1]) + " and " + short[-1]


def file_count(model: Model, cv: Conversation) -> int:
    """Its files (1328): the attachments and links its captures kept, each once."""
    seen: set[str] = set()
    for capture in dict.fromkeys(e.capture for e in cv.emails):
        c = model.captures.get(capture)
        if c is not None:
            seen.update(d for d in c.document_ids if d in model.documents)
    return len(seen)


def facts(t: Thread, owner: Owner | None, files: int) -> str:
    """A conversation's second line (1328): "Dana, you, Lee · 6 emails · 2 files · 2 branches · your turn on Lee's"."""
    n = len(t.conversation.emails)
    bits = [people_words(t.conversation, owner), f"{n} email{'s' if n != 1 else ''}"]
    if files:
        bits.append(f"{files} file{'s' if files != 1 else ''}")
    if t.forks:
        bits.append(f"{len(t.leaves())} branches")
    turns = t.turns()
    if turns:
        named = [b for b in turns if b.forked]
        if named:
            words = list(dict.fromkeys("your branch" if w == "your" else w for w in (branch_words(b, owner) for b in named)))
            bits.append("your turn on " + (words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]))
        else:
            bits.append("your turn")
    return " · ".join(bits)


def _minute(moment: datetime) -> datetime:
    """A time on this computer's clock, to the nearest minute (an index's times are 6.5 ms out at best)."""
    local = moment.astimezone().replace(tzinfo=None)
    return (local + timedelta(seconds=30)).replace(second=0, microsecond=0)


def when_words(at: datetime, above: datetime | None, today: date) -> str:
    """A row's time (1328): its time alone on the day of the row above it, else its day ("Thu 1 Oct")."""
    if above is not None and above.date() == at.date():
        return f"{at:%H:%M}"
    return long_date(at.date(), today)


def gap_words(line: Line, above: datetime | None, today: date) -> str:
    """A gap's row (1330): "1 email not here, about 15:20", or "2 emails not here, about Thu 1 Oct to Fri 2 Oct"."""
    n = line.count
    head = f"{n} email{'s' if n != 1 else ''} not here"
    times = [_minute(x) for x in line.times]
    if not times:
        return head
    first, last = times[0], times[-1]
    if n == 1 or len(times) == 1 or first == last:
        return f"{head}, about {first:%H:%M}" if above is not None and above.date() == first.date() else \
            f"{head}, about {long_date(first.date(), today)} {first:%H:%M}"
    if first.date() == last.date():
        day = "" if above is not None and above.date() == first.date() else f"{long_date(first.date(), today)}, "
        return f"{head}, about {day}{first:%H:%M} to {last:%H:%M}"
    return f"{head}, about {long_date(first.date(), today)} to {long_date(last.date(), today)}"


def gap_said(t: Thread, line: int, today: date) -> str:
    """What the reading pane says for a gap (1330)."""
    x = t.lines[line]
    e = t.answered_by(line)
    these, it = ("this email", "it") if x.count == 1 else (f"these {x.count} emails", "them")
    if e is None:
        return f"DocRepo doesn't hold {these}."
    who = name_of(e.sender) or "An unknown sender"
    return (f"DocRepo doesn't hold {these}. {who}'s of {long_date(to_date(e.at), today)} answers {it}: Find in Outlook opens "
            f"that one, and Outlook shows its conversation with {'this one' if x.count == 1 else 'them'} in it.")


def answers_words(t: Thread, line: int, owner: Owner | None, today: date) -> str:
    """The line over an email's words (1328): "Answers Dana Ortiz, Fri 2 Oct 08:30, on Lee's branch · subject now “Seal
    flush plan rev B”". "" for a first email whose subject is the conversation's."""
    from docrepo.email_conversations import clean_subject

    x = t.lines[line]
    e = x.email
    if e is None:
        return ""
    parent, missing = t.parent_email(line)
    bits = []
    if parent is not None:
        who = "you" if owner is not None and owner.is_me(parent.sender) else (name_of(parent.sender) or "an unknown sender")
        bits.append(f"Answers {who}, {long_date(to_date(parent.at), today)} {parent.at[11:16]}".rstrip())
    elif missing is not None:
        times = [_minute(m) for m in missing.times]
        about = f", about {long_date(times[-1].date(), today)} {times[-1]:%H:%M}" if times else ""
        bits.append(f"Answers an email DocRepo doesn't hold{about}")
    b = t.branches[x.branch] if 0 <= x.branch < len(t.branches) else None
    if b is not None and b.forked:
        where = f"on {branch_words(b, owner)} branch"
        bits[-1:] = [f"{bits[-1]}, {where}"] if bits else ["O" + where[1:]]
    before = parent.subject if parent is not None else t.conversation.subject
    if e.subject and clean_subject(e.subject) != clean_subject(before) and clean_subject(e.subject):
        bits.append(f"subject now “{clean_subject(e.subject)}”")
    return " · ".join(bits)


# ---- the order (1331) ----
def ordered(threads: list[Thread], how: str) -> list[Thread]:
    """Your turn first (the conversations where it's the owner's turn, newest first, then the rest, newest first), or
    Newest first."""
    newest = sorted(threads, key=lambda t: (_when(t.conversation.newest.at), t.conversation.newest.capture), reverse=True)
    if how != "turn":
        return newest
    return [t for t in newest if t.turn] + [t for t in newest if not t.turn]
