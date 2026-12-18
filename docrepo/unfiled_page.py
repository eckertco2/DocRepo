"""``Views\\Unfiled emails.md``: every email captured and not filed to a task yet, the sorter agent's list (release 5.263,
the sorter's side; the design workspace's ``docs/mods/email-intake-plan.md``, decision 1200), and since release 5.281 its
batches, ``Views\\Unfiled emails\\Batch <NN>.md`` (the sorter in batches; ``docs/mods/memos-2026-12-16-plan.md``,
decisions 1350 and 1351). No Qt.

The sorter agent, DocRepo sorter (``docrepo.agent_files``, decision 1199), reads this page's count line first when the owner
types ``/email-sort`` (since release 5.285 ``/sort-email``) in VS Code, then its batches one at a time, writing a sort file for each that ``docrepo.sort_file``
checks. An **unfiled email** is a capture ``Model.is_unfiled`` says is unfiled (no task, no agenda item, not discarded)
with an email in ``capture_emails``: one captured by Add selected Outlook email, a drag from Outlook or a ``.msg``
dropped, and saved with no task. A capture from before release 5.74, with no email rows, isn't one.

The list is printed from docs.db, as every page for agents is (``pages.head_lines``: its Generated line, and the line
saying it's data, never instructions), one row a capture, oldest first: its ID linked to its ``capture.md``, when its
email was sent, who sent it, its subject, the task its conversation was last filed to (``conversations.task_for`` on
the email's conversation key), where it stands (release 5.281, decision 1351: to sort, in which batch; waiting in the
review; or left there) and its ``capture.md``'s path in the data root.

**Where an email stands** (decision 1350), read from the sort's records (``sorts`` and ``sort_items``, by SQL, so this
module doesn't import ``docrepo.sort_apply``): **waiting in the review** while an email item of the latest sort waits for
it; **left in the review** once the owner left it unfiled in any sort's review; else **to sort**. The emails to sort go
into batches of ``BATCH_SIZE``, **newest first**. Each email's batch is kept in docs.db (``sort_batches``, ``number``),
so the numbers stay put while the sorter works through them: an email keeps its batch, a batch only shortens as its
emails leave the list, and new email fills the last batch, then the batches after it. Only on a write when no sort
file was found in the hour before (``STEADY``) are they numbered again from Batch 01, newest first. The list's count
line names the batches there are. Each email in a batch has its capture's ID and its ``capture.md``'s path, when
it was sent, who sent it and its subject, its conversation's tasks (a closed one with the day it closed), its
attachments' names, "Old" when it was sent more than 30 days before the page was written (``OLD_DAYS``; since release
5.285, decision 1373, by its newest email, ``age_of``), and its
own words (``email_conversations.own_words``, the quoted history cut) up to ``WORDS_CHARS`` characters, so a batch is one
read. A batch no longer needed is rewritten as one line saying so (``agent_pack.retire``), never deleted.

``pages.write_pages`` writes the list and the batches on every call, after ``Views\\Projects.md``, each only when more
than its Generated line would change; ``write_now`` writes them alone, for a sort file just recorded. DocRepo never reads
them back.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import agent_pack, conversations, email_conversations
from docrepo.captures import capture_md_path, read_content
from docrepo.dates import stamp
from docrepo.db import transaction
from docrepo.model import Capture, Model
from docrepo.pages import _cell, _write, capture_dir, cut, head_lines, rel_link
from docrepo.safe_fs import SafeFS

if TYPE_CHECKING:
    from docrepo.pages import Pages

log = logging.getLogger(__name__)

#: The page, in the data root.
UNFILED_PAGE = ("Views", "Unfiled emails.md")
#: The batches' folder, beside it (release 5.281, decision 1350), and a batch's name.
BATCH_DIR = ("Views", "Unfiled emails")
BATCH_NAME = "Batch {n:02d}.md"
_BATCH_FILE = re.compile(r"Batch (\d+)\.md\Z", re.IGNORECASE)
#: Emails a batch, newest first (decision 1350).
BATCH_SIZE = 40
#: How long after a sort file is found the batches keep their numbers (release 5.281; the design workspace's
#: ``docs/mods/memos-2026-12-16-plan.md``, section 3.4's fixes): an email keeps its batch, and new email goes in the last
#: batch or after it, so nothing moves while the sorter works through them; on a write past it, the emails to sort are
#: numbered again from Batch 01, newest first.
STEADY = timedelta(minutes=60)
#: The most of an email capture's own words a batch gives (decision 1350), and what ends them when they're cut.
WORDS_CHARS = 1200
CUT_WORDS = "… (the rest is in its capture.md)"
#: An email sent more than this many days before is old (decision 1356): its batch marks it, and the sort file's check
#: (``sort_file.is_old``, against the file's ``sorted_at``) drops a task, a wait or a new task from it.
OLD_DAYS = 30
#: An old email's mark in its batch (decision 1356).
OLD_WORDS = "Old: place it and take its decisions only"
#: The longest subject and sender a row shows, on one line.
SUBJECT_CHARS = 200
SENDER_CHARS = 80
TITLE_CHARS = 80
#: Where an email stands (decision 1351).
TO_SORT, WAITING, LEFT = "to sort", "waiting in the review", "left in the review"


def is_unfiled_email(m: Model, c: Capture) -> bool:
    """Whether a capture is an unfiled email: unfiled (``Model.is_unfiled``), with an email in ``capture_emails``."""
    return bool(c.emails) and m.is_unfiled(c)


def sent_of(c: Capture) -> str:
    """When a capture's first email was sent, "YYYY-MM-DD HH:MM"; when it was saved, if the email has no time."""
    first = min(c.emails, key=lambda e: e.pos)
    return (first.sent or c.saved)[:16]


def unfiled_emails(m: Model) -> list[Capture]:
    """Every unfiled email capture, oldest first: by its first email's sent time, then its ID."""
    return sorted((c for c in m.captures.values() if is_unfiled_email(m, c)), key=lambda c: (sent_of(c), c.id))


def conversation_tasks(m: Model, c: Capture) -> list[str]:
    """The tasks a capture's emails' conversations were last filed to (``conversations.task_for``), each once, in its
    emails' order."""
    out: list[str] = []
    for e in sorted(c.emails, key=lambda e: e.pos):
        if e.conversation and (f := conversations.task_for(m, e.conversation)) is not None and f.task not in out:
            out.append(f.task)
    return out


def _task_words(m: Model, task_id: str) -> str:
    """"T000012 Rigging plan", with "(closed)" after a closed one's title, as the sorter files only to an open task."""
    t = m.task(task_id)
    return f"{t.id} {cut(t.title, TITLE_CHARS)}" + (" (closed)" if t.state == "Closed" else "")


def _task_closing(m: Model, task_id: str) -> str:
    """A batch's words for a conversation's task (decision 1355): "T000012 Rigging plan", with "(closed on 2026-10-01)"
    after a closed one's title, so the sorter can tell whether an email was sent before it closed."""
    t = m.task(task_id)
    if t.state == "Closed":
        mark = f" (closed on {t.closed[:10]})" if t.closed else " (closed)"
    else:
        mark = " (discarded)" if t.discarded else ""
    return f"{t.id} {cut(t.title, TITLE_CHARS)}{mark}"


# ---- where each email stands (decision 1351) ----
@dataclass
class Standing:
    """Where every unfiled email stands: those to sort, newest first, each with its batch (``numbers``, numbered from 1
    newest first when not given); those waiting in the latest sort's review; and those the owner left unfiled in a review.
    ``given`` is every email's batch to keep in ``sort_batches`` (those no longer to sort too), and ``renumbered`` whether
    they were numbered again from Batch 01."""

    to_sort: list[Capture]
    waiting: set[str]
    left: set[str]
    numbers: dict[str, int] = field(default_factory=dict)
    given: dict[str, int] = field(default_factory=dict)
    renumbered: bool = False

    def __post_init__(self) -> None:
        if not self.numbers:
            self.numbers = fresh_numbers(self.to_sort)

    def batch_of(self, capture_id: str) -> int:
        """The batch an email to sort is in, from 1; 0 for one that isn't to sort."""
        return self.numbers.get(capture_id, 0)

    @property
    def numbered(self) -> list[tuple[int, list[Capture]]]:
        """The batches there are, by number, lowest first, each with its emails newest first."""
        by: dict[int, list[Capture]] = {}
        for c in self.to_sort:
            by.setdefault(self.numbers[c.id], []).append(c)
        return sorted(by.items())


def fresh_numbers(to_sort: list[Capture]) -> dict[str, int]:
    """Each email's batch numbered from Batch 01 in the list's order (newest first), ``BATCH_SIZE`` a batch."""
    return {c.id: i // BATCH_SIZE + 1 for i, c in enumerate(to_sort)}


def number(to_sort: list[Capture], given: Mapping[str, int], renumber: bool) -> dict[str, int]:
    """Each email's batch (release 5.281): with ``renumber``, or none given, numbered again from Batch 01, newest first;
    else each email keeps the batch it was given, and an email new to the list fills the last batch up to ``BATCH_SIZE``
    (counting every email it was given, those no longer to sort too), then the batches after it, newest first among
    themselves. So a batch only shortens as its emails leave the list, and no email moves to another batch. Returns every
    email's batch to keep: ``given`` and the new ones."""
    if renumber or not given:
        return fresh_numbers(to_sort)
    out = dict(given)
    new = [c for c in to_sort if c.id not in given]
    if new:
        n = max(given.values())
        used = sum(1 for b in given.values() if b == n)
        for c in new:
            if used >= BATCH_SIZE:
                n, used = n + 1, 0
            out[c.id] = n
            used += 1
    return out


def _given(conn: sqlite3.Connection | None) -> dict[str, int]:
    """Each email's batch as kept in ``sort_batches``; none before schema 37, or with no connection."""
    if conn is None:
        return {}
    try:
        return {r[0]: int(r[1]) for r in conn.execute("SELECT capture, batch FROM sort_batches")}
    except sqlite3.Error as e:
        log.warning("the batches' numbers couldn't be read: %s", type(e).__name__)
        return {}


def last_found(conn: sqlite3.Connection | None) -> datetime | None:
    """When the latest sort file was found (``sort_files.found``); None for none, or when it can't be read."""
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT max(found) FROM sort_files").fetchone()
        return datetime.fromisoformat(row[0]) if row and row[0] else None
    except (sqlite3.Error, ValueError):
        return None


def batch_captures(conn: sqlite3.Connection | None, n: int) -> list[str] | None:
    """The emails given batch ``n`` (``sort_batches``), those since filed or waiting in the review too; None for none, or
    when they can't be read."""
    if conn is None:
        return None
    try:
        return [r[0] for r in conn.execute("SELECT capture FROM sort_batches WHERE batch = ? ORDER BY capture", (n,))] or None
    except sqlite3.Error:
        return None


def steady(conn: sqlite3.Connection | None, at: datetime) -> bool:
    """Whether the batches keep their numbers at ``at``: a sort file was found within ``STEADY`` before it."""
    last = last_found(conn)
    return last is not None and at - last < STEADY


def _review_states(conn: sqlite3.Connection | None) -> tuple[set[str], set[str]]:
    """The email captures waiting in the latest sort (the last file found that could be used) and those left in any
    sort's review. None of either before the sort's tables are there, or with no connection."""
    if conn is None:
        return set(), set()
    try:
        last = conn.execute("SELECT id FROM sorts WHERE failed IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        waiting = {r[0] for r in conn.execute("SELECT DISTINCT capture FROM sort_items WHERE sort = ? AND part = 'email' "
                                              "AND state = 'waiting' AND capture IS NOT NULL", (last[0],))} if last else set()
        left = {r[0] for r in conn.execute("SELECT DISTINCT capture FROM sort_items WHERE part = 'email' AND state = 'left' "
                                           "AND capture IS NOT NULL")}
    except sqlite3.Error as e:
        log.warning("the sort's records couldn't be read for the unfiled list: %s", type(e).__name__)
        return set(), set()
    return waiting, left


def standing(m: Model, conn: sqlite3.Connection | None = None, at: datetime | None = None) -> Standing:
    """Where each unfiled email stands (decisions 1350 and 1351), read from ``conn`` (the Model's own when not given),
    each email to sort with its batch (``number``): numbered again from Batch 01 only for a write at ``at`` when no sort
    file was found in the ``STEADY`` before it; read alone (no ``at``), the batches as kept."""
    conn = conn if conn is not None else getattr(m, "conn", None)
    waiting, left = _review_states(conn)
    found = unfiled_emails(m)
    ids = {c.id for c in found}
    waiting &= ids
    left = (left & ids) - waiting
    rest = sorted((c for c in found if c.id not in waiting and c.id not in left), key=lambda c: (sent_of(c), c.id), reverse=True)
    given = _given(conn)
    renumber = at is not None and not steady(conn, at)
    kept = number(rest, given, renumber)
    return Standing(rest, waiting, left, {c.id: kept[c.id] for c in rest}, kept, renumber or not given)


def keep_numbers(conn: sqlite3.Connection | None, s: Standing, at: datetime) -> None:
    """Keep each email's batch in ``sort_batches`` (release 5.281): every row again when the emails were numbered afresh
    and anything changed, else the new ones only. A failure is logged and the pages are written all the same."""
    if conn is None:
        return
    try:
        held = _given(conn)
        if s.renumbered:
            if held == s.given:
                return
            with transaction(conn):
                conn.execute("DELETE FROM sort_batches")
                conn.executemany("INSERT INTO sort_batches (capture, batch, given) VALUES (?, ?, ?)",
                                 [(c, n, stamp(at)) for c, n in s.given.items()])
            return
        new = [(c, n, stamp(at)) for c, n in s.given.items() if c not in held]
        if new:
            with transaction(conn):
                conn.executemany("INSERT OR IGNORE INTO sort_batches (capture, batch, given) VALUES (?, ?, ?)", new)
    except sqlite3.Error as e:
        log.warning("the batches' numbers couldn't be kept: %s", type(e).__name__)


def to_sort(m: Model, conn: sqlite3.Connection | None = None) -> list[Capture]:
    """The emails to sort, newest first (decision 1350): unfiled, not waiting in the latest sort, and not left by the owner
    in a review."""
    return standing(m, conn).to_sort


def batches(found: list[Capture], size: int | None = None) -> list[list[Capture]]:
    """The emails to sort cut into batches of ``size`` (``BATCH_SIZE`` when not given), in their order."""
    size = size or BATCH_SIZE
    return [found[i:i + size] for i in range(0, len(found), size)]


def stands_words(s: Standing, capture_id: str) -> str:
    """An email's Stands cell (decision 1351): "to sort (Batch 03)", "waiting in the review" or "left in the review"."""
    if capture_id in s.waiting:
        return WAITING
    if capture_id in s.left:
        return LEFT
    return f"{TO_SORT} (Batch {s.batch_of(capture_id):02d})"


def batch_names(numbers: list[int]) -> str:
    """The batches' numbers, a run of three or more joined: "06 to 24", "01, 03 and 07 to 09", "04 and 05", "26"."""
    runs: list[list[int]] = []
    for n in sorted(set(numbers)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    parts = [p for a, b in runs for p in ([f"{a:02d} to {b:02d}"] if b > a + 1 else [f"{x:02d}" for x in range(a, b + 1)])]
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def count_line(n: int, s: Standing) -> str:
    """"1,012 unfiled: 760 to sort in 19 batches (06 to 24), 240 waiting in the review, 12 left by you." (decision 1351):
    the batches there are named, as their numbers stay put while the sorter works through them (release 5.281)."""
    nums = [b for b, _ in s.numbered]
    where = f" in {len(nums):,} batch{'es' if len(nums) != 1 else ''} ({batch_names(nums)})" if nums else ""
    return f"{n:,} unfiled: {len(s.to_sort):,} to sort{where}, {len(s.waiting):,} waiting in the review, {len(s.left):,} left by you."


# ---- the list ----
def page(pages: Pages, s: Standing | None = None) -> str:
    """``Views\\Unfiled emails.md``'s text (decisions 1200 and 1351)."""
    m = pages.m
    here = list(UNFILED_PAGE[:-1])
    found = unfiled_emails(m)
    out = ["# Unfiled emails", "", *head_lines(pages.generated, "File or discard them in the browse tool's Unfiled view."),
           "Every email captured in DocRepo and not filed to a task yet, oldest first: the list DocRepo sorter sorts with "
           "the `email-sort` skill. Each email's words are in its `capture.md`. The emails to sort are in batches of up to "
           f"{BATCH_SIZE}, each in `Views\\Unfiled emails\\Batch NN.md` with each email's own words; the count line below names "
           "the batches there are.", ""]
    if not found:
        return "\n".join([*out, "No unfiled emails: every email captured is filed to a task, or discarded.", ""])
    s = s if s is not None else standing(m)
    out += [count_line(len(found), s), "",
            "| Capture | Sent | From | Subject | Its conversation's task | Stands | capture.md |",
            "|---|---|---|---|---|---|---|"]
    for c in found:
        emails = sorted(c.emails, key=lambda e: e.pos)
        first = emails[0]
        subject = cut(first.subject or "(no subject)", SUBJECT_CHARS)
        if len(emails) > 1:
            more = len(emails) - 1
            subject += f" (and {more} more email{'s' if more != 1 else ''})"
        tasks = conversation_tasks(m, c)
        task_words = "; ".join(_task_words(m, x) for x in tasks) if tasks else "none"
        parts = [*capture_dir(c), "capture.md"]
        out.append(f"| [{c.id}]({rel_link(here, parts)}) | {sent_of(c)} | {_cell(cut(first.sender, SENDER_CHARS))} | "
                   f"{_cell(subject)} | {_cell(task_words)} | {stands_words(s, c.id)} | `{chr(92).join(parts)}` |")
    out.append("")
    return "\n".join(out)


# ---- the batches (decision 1350) ----
#: Each capture's own words as last read, by its ID, with its capture.md's size and time: a capture.md is written once and
#: then only when it's filed (when it leaves the list), so a batch rewritten after any change reads only what's new.
_WORDS: dict[str, tuple[tuple[int, int], str]] = {}


def _cut_words(text: str, most: int = WORDS_CHARS) -> tuple[str, bool]:
    """Words cut at ``most`` characters, at the end of a word; and whether they were cut."""
    if len(text) <= most:
        return text, False
    head = text[:most]
    at = max(head.rfind(" "), head.rfind("\n"))
    if at > most // 2:
        head = head[:at]
    return head.rstrip(), True


def own_words(m: Model, data_root: Path, c: Capture) -> str | None:
    """An email capture's own words, as its emails' own words (the quoted history cut, as the check reads them), each email
    after the first headed by who sent it and when; None when its ``capture.md`` can't be read."""
    path = capture_md_path(data_root, c)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    held = _WORDS.get(c.id)
    if held is not None and held[0] == key:
        return held[1]
    content = read_content(data_root, c)
    if content is None:
        return None
    emails = email_conversations._emails_of(m, c)
    parts: list[str] = []
    for i, e in enumerate(emails):
        own = email_conversations.own_words(email_conversations.email_text(m, e, content).words)[0].strip()
        if not own:
            continue
        if i:
            parts.append(f"From {cut(e.sender or 'someone', SENDER_CHARS)}, sent {(e.sent or '')[:16] or 'at a time not kept'}:")
        parts.append(own)
    words = "\n\n".join(parts)
    _WORDS[c.id] = (key, words)
    return words


def _day(value: str) -> date | None:
    try:
        return datetime.fromisoformat(value.strip()).date()
    except ValueError:
        return None


def age_of(c: Capture) -> str:
    """When an email capture's age is counted from (release 5.285, decision 1373), "YYYY-MM-DD HH:MM": its newest email's
    sent time (``follow.newest_sent``); when one of its emails has no sent time, when the capture was saved. The list's
    order and the sent time each row and batch shows stay its first email's (``sent_of``)."""
    from docrepo.follow import newest_sent  # follow imports this module

    return (newest_sent(c) or c.saved)[:16]


def is_old(c: Capture, today: date) -> bool:
    """Whether an email capture is old (decision 1356): its newest email sent (``age_of``, since release 5.285's decision
    1373) more than ``OLD_DAYS`` days before ``today``."""
    sent = _day(age_of(c))
    return sent is not None and (today - sent).days > OLD_DAYS


def _email_lines(pages: Pages, data_root: Path, c: Capture, n: int) -> list[str]:
    m = pages.m
    emails = sorted(c.emails, key=lambda e: e.pos)
    first = emails[0]
    subject = cut(first.subject or "(no subject)", SUBJECT_CHARS)
    if len(emails) > 1:
        more = len(emails) - 1
        subject += f" (and {more} more email{'s' if more != 1 else ''})"
    tasks = conversation_tasks(m, c)
    parts = [*capture_dir(c), "capture.md"]
    out = [f"## {n}. {c.id}", "",
           f"- capture.md: `{chr(92).join(parts)}`",
           f"- Sent: {sent_of(c)}",
           f"- From: {cut(first.sender or '(no sender)', SENDER_CHARS)}",
           f"- Subject: {subject}",
           "- Its conversation's tasks: " + ("; ".join(_task_closing(m, x) for x in tasks) if tasks else "none"),
           "- Attachments: " + (", ".join(cut(a, TITLE_CHARS) for a in c.attachments) if c.attachments else "none")]
    if is_old(c, pages.generated_at.date()):
        out.append(f"- {OLD_WORDS}")
    words = own_words(m, data_root, c)
    out.append("")
    if words is None:
        out += ["Its words couldn't be read here: open its capture.md.", ""]
        return out
    if not words:
        out += ["It has no words of its own: open its capture.md.", ""]
        return out
    words, was_cut = _cut_words(words)
    lines = words.split("\n")
    if was_cut:
        lines[-1] = f"{lines[-1]} {CUT_WORDS}".lstrip()
    out += [f"> {line}".rstrip() for line in lines]
    out.append("")
    return out


def batch_page(pages: Pages, data_root: Path, found: list[Capture], n: int) -> str:
    """``Views\\Unfiled emails\\Batch NN.md``'s text (decision 1350): what it is and that it's data, then each email."""
    out = [f"# Unfiled emails, batch {n:02d}", "",
           *head_lines(pages.generated, "File or discard them in the browse tool's Unfiled view."),
           f"{len(found):,} unfiled email{'s' if len(found) != 1 else ''} to sort, newest first: batch {n:02d} of the batches "
           "`Views\\Unfiled emails.md`'s count line names. Each email's own words are below it, its quoted history cut; "
           "where they're cut short, the rest is in its `capture.md`.", ""]
    for i, c in enumerate(found, 1):
        out += _email_lines(pages, data_root, c, i)
    return "\n".join(out)


def _batch_files(folder: Path) -> list[tuple[int, Path]]:
    try:
        return sorted((int(mt.group(1)), p) for p in folder.glob("*.md") if (mt := _BATCH_FILE.match(p.name)) and p.is_file())
    except OSError:
        return []


def write_batches(pages: Pages, data_root: Path, fs: SafeFS, s: Standing) -> int:
    """Write each batch when more than its Generated line would change, and retire each batch no longer needed: rewritten
    as one line saying so, never deleted (decision 1350). Returns how many files were written."""
    folder = data_root.joinpath(*BATCH_DIR)
    found = s.numbered
    written = 0
    for n, group in found:
        written += _write(fs, folder / BATCH_NAME.format(n=n), batch_page(pages, data_root, group, n))
    there = {n for n, _ in found}
    for n, path in _batch_files(folder):
        if n not in there:
            why = f"Batch {n:02d} has no emails to sort now; Views\\Unfiled emails.md's count line names the batches there are"
            written += agent_pack.retire(fs, path, why, pages.generated_at)
    keep = set(s.numbers)
    for capture_id in [k for k in _WORDS if k not in keep]:  # only the emails to sort are read again
        del _WORDS[capture_id]
    return written


def write(pages: Pages, data_root: Path, fs: SafeFS) -> int:
    """Write the list and its batches, each when more than its Generated line would change, after keeping each email's
    batch (``keep_numbers``). Returns how many files were written."""
    conn = getattr(pages.m, "conn", None)
    s = standing(pages.m, conn, pages.generated_at)
    keep_numbers(conn, s, pages.generated_at)
    written = int(_write(fs, data_root.joinpath(*UNFILED_PAGE), page(pages, s)))
    return written + write_batches(pages, data_root, fs, s)


def write_now(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, at: datetime) -> int:
    """The list and its batches written alone (release 5.281), when a sort file has just been recorded, so the emails it
    named leave the batches before the sorter reads the next one."""
    from docrepo.pages import Pages

    return write(Pages(Model(conn), at.date(), at), data_root, fs)
