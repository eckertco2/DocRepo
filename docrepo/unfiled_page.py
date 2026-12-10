"""``Views\\Unfiled emails.md``: every email captured and not filed to a task yet, the sorter agent's list (release 5.263,
the sorter's side; the design workspace's ``docs/mods/email-intake-plan.md``, decision 1200). No Qt.

The sorter agent, DocRepo sorter (``docrepo.agent_files``, decision 1199), reads this page first when the owner types
``/email-sort`` in VS Code, then each email's ``capture.md``, and proposes a place for each in a sort file that
``docrepo.sort_file`` checks. An **unfiled email** is a capture ``Model.is_unfiled`` says is unfiled (no task, no agenda
item, not discarded) with an email in ``capture_emails``: one captured by Add selected Outlook email, a drag from Outlook
or a ``.msg`` dropped, and saved with no task. A capture from before release 5.74, with no email rows, isn't one.

The page is printed from docs.db, as every page for agents is (``pages.head_lines``: its Generated line, and the line
saying it's data, never instructions), one row a capture, oldest first: its ID linked to its ``capture.md``, when its
email was sent, who sent it, its subject, the task its conversation was last filed to (``conversations.task_for`` on
the email's conversation key) and its ``capture.md``'s path in the data root. ``pages.write_pages`` writes it on every
call, after ``Views\\Projects.md``, and only when more than its Generated line would change. DocRepo never reads it back.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import conversations
from docrepo.model import Capture, Model
from docrepo.pages import _cell, _write, capture_dir, cut, head_lines, rel_link
from docrepo.safe_fs import SafeFS

if TYPE_CHECKING:
    from docrepo.pages import Pages

#: The page, in the data root.
UNFILED_PAGE = ("Views", "Unfiled emails.md")
#: The longest subject and sender a row shows, on one line.
SUBJECT_CHARS = 200
SENDER_CHARS = 80
TITLE_CHARS = 80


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


def page(pages: Pages) -> str:
    """``Views\\Unfiled emails.md``'s text (decision 1200)."""
    m = pages.m
    here = list(UNFILED_PAGE[:-1])
    found = unfiled_emails(m)
    out = ["# Unfiled emails", "", *head_lines(pages.generated, "File or discard them in the browse tool's Unfiled view."),
           "Every email captured in DocRepo and not filed to a task yet, oldest first: the list DocRepo sorter sorts with "
           "the `email-sort` skill. Each email's words are in its `capture.md`.", ""]
    if not found:
        return "\n".join([*out, "No unfiled emails: every email captured is filed to a task, or discarded.", ""])
    n = len(found)
    out += [f"{n:,} unfiled email{'s' if n != 1 else ''}.", "",
            "| Capture | Sent | From | Subject | Its conversation's task | capture.md |",
            "|---|---|---|---|---|---|"]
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
                   f"{_cell(subject)} | {_cell(task_words)} | `{chr(92).join(parts)}` |")
    out.append("")
    return "\n".join(out)


def write(pages: Pages, data_root: Path, fs: SafeFS) -> bool:
    """Write the page when more than its Generated line would change. Says whether it wrote."""
    return _write(fs, data_root.joinpath(*UNFILED_PAGE), page(pages))
