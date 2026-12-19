"""A handover folder (release 5.295, the design workspace's ``docs/mods/reports-handover-plan.md``, section 4, decisions
1447 to 1450): a task and everything under it, written out as Markdown in a folder of its own, to hand the work to
someone without DocRepo or the data root. **Handover folder…** on a task page's More and the work window's More.

**Where** (1450): ``Exports\\Handover\\<title> <YYYY-MM-DD HHMM>\\`` in the data root, `` (2)`` and on added rather than
ever writing into another.

**What's in it** (1448, amending the cold-eyes plan's 509), each page printed by the agent map's renderers (release 5.254):

- ``README.md``: ``project_page.page`` for the task, whether or not it's marked a project, headed as the handover, with
  what the folder holds and a list of its task pages;
- ``Decisions.md``: every decision on the folder's tasks (``decisions.of_tasks``), as ``decisions.markdown`` puts them;
- ``Emails.md``: each conversation with an email on them, newest first, as its tree (``email_threads.build``), each email
  its sender, day and own words (``email_conversations.email_text`` and ``own_words``), the quoted history left out;
- ``Files.md``: ``file_cards.files_page`` over the folder's tasks, each file ending with where it is: its path, its
  address, or "Saved in DocRepo";
- ``Meetings.md``: ``meeting_page.project_meetings`` over everything under the task;
- ``Tasks\\<ID> <title>.md``: each task's ``Task.md`` with its whole notes and captures, never by month.

**The folder's tasks** are the task and every task under it, the projects inside too, none discarded. A closed task is
left out unless **Include closed tasks** is ticked (509); the task itself is always in, and a meeting is in whatever its
state, as a meeting held is a record, not work left to do.

**Links only inside the folder** (1448). The renderers print links from where their pages sit in the data root, so each
page is printed there and each of its links followed from there (``_Links``): a link to a page or a copy the folder holds
points at it; one to anything else in the data root becomes its words, or goes, with its " · ", when its words only
point (a file's "card", a capture's ID); an address outside the data root (a web address, a path) becomes its words with
the address after them as code, as Task.md writes a link's address, so nothing in the folder opens anything.

**Copies only when ticked** (1449, a rule change with the owner's yes, 510): with **Include copies of saved files and
emails**, ``Files\\`` holds a copy of each file the folder's tasks have saved in the data root (``captures.file_of``, only
when it's in a task's ``Files`` folder, never a linked file's original, which Files.md lists by its path), and
``Emails\\`` each email's ``.msg`` that Emails.md shows, as its capture kept it. Each through ``SafeFS.copy_file``, which
never writes over a file; two with one name get `` (2)``.

Nothing here touches Qt, so it's tested in the fast run.
"""
from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import unquote

from docrepo import captures, decisions, email_conversations, email_threads, file_cards, meeting_page, project_page
from docrepo.model import Document, Model, Task
from docrepo.pages import DATA_WORDS, TASK_FILE, Pages, _reader, _text, page_file, reference_links_of, rel_link, task_dir
from docrepo.safe_fs import SafeFS

#: Where handover folders go in the data root (1450).
FOLDER = ("Exports", "Handover")
README, DECISIONS, EMAILS, FILES, MEETINGS = "README.md", "Decisions.md", "Emails.md", "Files.md", "Meetings.md"
TASKS, FILE_COPIES, EMAIL_COPIES = "Tasks", "Files", "Emails"
#: The menu item's words, on a task page's More and the work window's More (1447).
MENU = "Handover folder…"
#: The most of a title a folder's or a task page's name keeps, so the paths stay short.
TITLE_CUT = 60
#: The line that starts each page in place of the agent map's Generated line.
_GENERATED = "> Generated from docs.db on "
_LINK = re.compile(r"(?P<sep> · )?(?P<bang>!?)\[(?P<words>(?:\\.|[^\]\\\n])*)\]\((?P<target>[^)\s]*)\)")
#: Link words that only point somewhere: a link of these to anything not in the folder goes, with its " · ".
_POINTERS = {"card", "meeting page", "project page", "text", "note", "the newest"}
_ID = re.compile(r"^[CDT]\d{6,}$")
#: A target that isn't a path in the data root: an address with a scheme ("https:", "file:", "mailto:") or a drive.
_ADDRESS = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//|\\\\)")


@dataclass
class Made:
    """What ``made`` made: the folder, the tasks it holds, whether copies were asked for, and how many files it copied."""

    folder: Path
    tasks: list[str] = field(default_factory=list)
    files: int = 0
    emails: int = 0
    copies: bool = False


def safe_name(title: str, most: int = TITLE_CUT) -> str:
    """A title as a file's or folder's name: what Windows can't have in a name made a hyphen (``pages.page_file``), cut at
    ``most`` characters, no dot or space at its end."""
    name = page_file(" ".join(title.split()))[:-3]
    return name[:most].rstrip(". ") or "Task"


def folder_for(data_root: Path, title: str, at: datetime) -> Path:
    """The new folder's path (1450): ``Exports\\Handover\\<title> <YYYY-MM-DD HHMM>``, then `` (2)`` and on while one with
    that name is there."""
    base = data_root.joinpath(*FOLDER)
    name = f"{safe_name(title)} {at:%Y-%m-%d %H%M}"
    folder, n = base / name, 2
    while folder.exists():
        folder, n = base / f"{name} ({n})", n + 1
    return folder


def task_ids(model: Model, task_id: str, closed: bool = False) -> list[str]:
    """The folder's tasks: the task, then every task under it in the tree's order, none discarded; a closed one only with
    ``closed``, a meeting whatever its state."""
    out = [task_id]
    for x in model.descendants_of(task_id):
        t = model.tasks.get(x)
        if t is None or t.discarded or x in out:
            continue
        if t.state == "Closed" and not closed and not t.meeting:
            continue
        out.append(x)
    return out


def task_file(t: Task) -> str:
    """A task page's name in the folder: "T000012 Rigging plan.md"."""
    return f"{t.id} {safe_name(t.title)}.md"


# ---- the links ----
class _Links:
    """Points a page's links at what the folder holds (1448). ``tasks`` maps each task in the folder to its page's name;
    ``copies`` each saved file copied, by its path parts in the data root, to its copy's name."""

    def __init__(self, root: str, tasks: dict[str, str], copies: dict[tuple[str, ...], str]) -> None:
        self.root = root
        self.tasks = tasks
        self.copies = copies

    def inside(self, parts: list[str]) -> list[str] | None:
        """The path in the folder of what a link in the data root names, as parts; None when the folder doesn't hold it."""
        if len(parts) == 3 and parts[0] == "Tasks":
            x, name = parts[1], parts[2]
            if x not in self.tasks:
                return None
            if name == project_page.PROJECT_FILE and x == self.root:
                return [README]
            if name in (TASK_FILE, meeting_page.MEETING_FILE, project_page.PROJECT_FILE):
                return [TASKS, self.tasks[x]]
            if name == file_cards.PROJECT_FILES:
                return [FILES]
            if name == meeting_page.PROJECT_MEETINGS:
                return [MEETINGS]
            return None
        copy = self.copies.get(tuple(parts))
        return [FILE_COPIES, copy] if copy else None

    def rewrite(self, text: str, here: list[str], at: list[str]) -> str:
        """``text``, a page printed from ``here`` in the data root, with its links pointed from ``at`` in the folder."""
        def one(m: re.Match[str]) -> str:
            sep, bang, words, target = m.group("sep") or "", m.group("bang"), m.group("words"), m.group("target")
            path, _, _fragment = target.partition("#")
            if _ADDRESS.match(target):
                shown = _address(target)
                return f"{sep}{words} (`{shown}`)" if shown and shown != _plain(words) else f"{sep}{words}"
            parts = _resolve(here, path)
            found = self.inside(parts) if parts is not None else None
            if found is not None:  # a file's name as its words is its name in the folder: Project.md is README.md
                named = found[-1][:-3] if found[0] == TASKS else found[-1]
                words = _text(named) if parts and _plain(words) == parts[-1] else words
                return f"{sep}{bang}[{words}]({rel_link(at, found)})"
            plain = _plain(words)
            if sep and (plain.lower() in _POINTERS or _ID.match(plain)):
                return ""
            return f"{sep}{words}"

        return _LINK.sub(one, text)


def _plain(words: str) -> str:
    """Link words without their escapes."""
    return re.sub(r"\\(.)", r"\1", words)


def _resolve(here: list[str], path: str) -> list[str] | None:
    """A relative link's target as path parts from the data root; None when it leads out of it."""
    if not path:
        return None
    joined = posixpath.normpath(posixpath.join("/".join(here) or ".", unquote(path)))
    parts = [p for p in joined.split("/") if p and p != "."]
    return None if not parts or parts[0] == ".." else parts


def _address(target: str) -> str:
    """An address as a page shows it in code: a ``file:`` address as its Windows path, any other as it is, its backticks
    left out."""
    if target.lower().startswith("file:"):
        rest = unquote(target[5:])
        if rest.startswith("///"):
            rest = rest[3:]
        elif rest.startswith("//"):
            rest = "\\\\" + rest[2:]
        target = rest.replace("/", "\\")
    return target.replace("`", "")


def made_line(at: datetime) -> str:
    """The line under each page's title, in place of the agent map's Generated line."""
    return (f"> Made by DocRepo on {at:%Y-%m-%d %H:%M} for a handover: a copy of what DocRepo held then. It isn't kept up "
            "to date, and its links reach only this folder.")


def _head(text: str, at: datetime) -> str:
    """A page with the agent map's Generated line made the handover's."""
    return "\n".join(made_line(at) if x.startswith(_GENERATED) else x for x in text.split("\n"))


def _top(title: str, what: str, at: datetime) -> list[str]:
    return [f"# {title}: {what}", "", made_line(at), "", DATA_WORDS, ""]


# ---- the pages ----
def _copies_words(made: Made) -> str:
    """The README's sentence on copies: none asked for, how many were made, or none there were to make."""
    if not made.copies:
        return "It holds no copies of files or emails: Files.md says where each file is."
    held = [f"{x:,} {kind}{'s' if x != 1 else ''} in {where}"
            for x, kind, where in ((made.files, "saved file", FILE_COPIES), (made.emails, "email", EMAIL_COPIES)) if x]
    if not held:
        return "Copies were asked for, but nothing on these tasks is saved in DocRepo: Files.md says where each file is."
    return f"It holds copies of {' and '.join(held)}."


def _readme(pages: Pages, t: Task, links: _Links, ids: list[str], closed: bool, made: Made, at: datetime) -> str:
    """README.md: the task's project page, headed as the handover, with what the folder holds (the copies as ``made``
    counted them) and its task pages."""
    m = pages.m
    text = project_page.page(pages, t, keep=set(ids))
    lines = links.rewrite(_head(text, at), task_dir(t.id), []).split("\n")
    lines[0] = f"# {t.title}: handover"
    n = len(ids)
    held = [f"[Decisions]({DECISIONS})", f"[Emails]({EMAILS})", f"[Files]({FILES})", f"[Meetings]({MEETINGS})",
            f"and a page for each task in {TASKS}, listed at the end"]
    about = [f"This folder holds {t.title}'s work: {n:,} task{'s' if n != 1 else ''}, "
             + ("closed ones included" if closed else "closed ones left out") + ". "
             + "Its pages: " + ", ".join(held[:-1]) + " " + held[-1] + ". "
             + _copies_words(made), ""]
    at_data = next((i for i, x in enumerate(lines) if x == DATA_WORDS), 0)
    lines[at_data + 2:at_data + 2] = about
    lines += ["## Task pages", ""]
    depth = {t.id: 0}
    for x in ids[1:]:
        above = [p for p in m.parents_of(x) if p in depth]
        depth[x] = depth[above[0]] + 1 if above else 1
    for x in ids:
        task = m.task(x)
        lines.append(f"{'  ' * depth[x]}- [{_text(task.title)}]({rel_link([], [TASKS, links.tasks[x]])}) · {task.state}")
    return "\n".join([*lines, ""])


def _decisions_page(pages: Pages, t: Task, ids: list[str], at: datetime) -> str:
    """Decisions.md: every decision on the folder's tasks, newest first, as the register's Copy puts them."""
    found = decisions.of_tasks(pages.m, ids, pages.content_of)
    out = _top(t.title, "decisions", at)
    if not found:
        return "\n".join([*out, "_No decisions yet._", ""])
    n = len(found)
    out += [f"{n:,} decision{'s' if n != 1 else ''} on the work, newest first.", ""]
    return "\n".join(out) + "\n" + decisions.markdown(decisions.rows(pages.m, found, pages.today))


@dataclass
class _Mail:
    """Each email Emails.md shows, and its copy's name in Emails\\ when it was copied."""

    shown: list[email_conversations.Email] = field(default_factory=list)
    copies: dict[str, str] = field(default_factory=dict)


def _emails_page(pages: Pages, t: Task, ids: list[str], links: _Links, me: str | None, mail: _Mail, at: datetime) -> str:
    """Emails.md: each conversation with an email on the folder's tasks, newest first, as its tree."""
    m = pages.m
    found = email_conversations.for_tasks(m, ids)
    out = _top(t.title, "emails", at)
    if not found:
        return "\n".join([*out, "_No emails yet._", ""])
    n = len(found)
    out += [f"{n:,} conversation{'s' if n != 1 else ''}, newest first. Each email is its sender, when it was sent and its own "
            "words, the history it quotes left out; one answering another is under it.", ""]
    owner = email_threads.Owner.of(m, me)
    content = pages.content_of or (lambda _x: None)

    def to_of(e: email_conversations.Email) -> str:
        return email_conversations.email_text(m, e, content(e.capture)).to

    for cv in found:
        thread = email_threads.build(cv, owner, to_of)
        out += [f"## {cv.subject}", ""]
        bits = [email_threads.facts(thread, owner, 0)]
        on = email_conversations.task_in(cv, ids)
        if on is not None and on in links.tasks:
            bits.append(f"on [{_text(m.task(on).title)}]({rel_link([], [TASKS, links.tasks[on]])})")
        out += [" · ".join(bits), ""]
        for x in thread.lines:
            pad = "  " * x.level
            if x.email is None:
                out.append(f"{pad}- _{email_threads.gap_words(x, None, pages.today)}_")
                continue
            e = x.email
            mail.shown.append(e)
            who = email_threads.name_of(e.sender) or "An unknown sender"
            head = f"{pad}- **{_text(who)}**, {e.at}"
            copy = mail.copies.get(e.ref)
            if copy:
                head += f" · [{_text(copy)}]({rel_link([], [EMAIL_COPIES, copy])})"
            out.append(head)
            words = email_conversations.own_words(email_conversations.email_text(m, e, content(e.capture)).words)[0]
            for w in (words.split("\n") if words else ["_Its words weren't kept._"]):
                out.append(f"{pad}  > {w}".rstrip())
        out.append("")
    return "\n".join(out)


def _place(copied: set[str]) -> Callable[[Document, str], str]:
    """Where a file is, as Files.md ends its line (1448): its path or address as code, or "Saved in DocRepo"."""
    def place(d: Document, kind: str) -> str:
        if kind == "Saved file":
            return "Saved in DocRepo" + (", a copy in Files" if d.id in copied else "")
        if kind == "Old version":
            return "An old version, saved in DocRepo"
        if kind == "Email attachment":
            return "Saved in DocRepo with its email"
        return f"`{(d.original or '').replace('`', '')}`" if d.original else "Saved in DocRepo"
    return place


# ---- copies (1449) ----
def _copy_files(m: Model, data_root: Path, fs: SafeFS, folder: Path, docs: Iterable[Document]) -> tuple[dict[tuple[str, ...], str], set[str]]:
    """Copy each file the folder's tasks have saved in the data root into ``Files\\``: only one in a task's ``Files``
    folder, never a linked file's original. Returns each copy's name by its path parts, and the documents copied."""
    copies: dict[tuple[str, ...], str] = {}
    copied: set[str] = set()
    taken: list[str] = []
    tasks_dir = data_root / "Tasks"
    for d in docs:
        path = captures.file_of(data_root, m, d.id)
        if path is None:
            continue
        try:
            rel = Path(path).relative_to(tasks_dir).parts
        except ValueError:  # outside the data root's Tasks: a linked file's original, or an attachment
            continue
        if len(rel) != 3 or rel[1] != "Files" or not Path(path).is_file():
            continue
        key = ("Tasks", rel[0], "Files", rel[2])
        if key in copies:
            copied.add(d.id)
            continue
        name = captures.free_name(rel[2], taken)
        fs.copy_file(path, folder / FILE_COPIES / name)
        taken.append(name)
        copies[key] = name
        copied.add(d.id)
    return copies, copied


def _copy_emails(m: Model, data_root: Path, fs: SafeFS, folder: Path, found: Iterable[email_conversations.Conversation]) -> dict[str, str]:
    """Copy each email's ``.msg``, as its capture kept it, into ``Emails\\``, named by when it was sent and its subject.
    Returns each copy's name by the email's ``ref``."""
    out: dict[str, str] = {}
    taken: list[str] = []
    for cv in found:
        for e in cv.emails:
            c = m.captures.get(e.capture)
            if not e.file or c is None or e.ref in out:
                continue
            src = captures.capture_folder(data_root, c.id, c.saved) / e.file
            if not src.is_file():
                continue
            stamp = e.at.replace(":", "")
            name = captures.free_name(f"{stamp} {safe_name(email_conversations.clean_subject(e.subject) or 'Email')}.msg", taken)
            fs.copy_file(src, folder / EMAIL_COPIES / name)
            taken.append(name)
            out[e.ref] = name
    return out


# ---- building it ----
def build(model: Model, data_root: Path, fs: SafeFS, task_id: str, today: date, at: datetime, closed: bool = False,
          copies: bool = False, me: str | None = None) -> Path:
    """Make a task's handover folder and return its path (``made`` says what's in it)."""
    return made(model, data_root, fs, task_id, today, at, closed, copies, me).folder


def made(model: Model, data_root: Path, fs: SafeFS, task_id: str, today: date, at: datetime, closed: bool = False,
         copies: bool = False, me: str | None = None) -> Made:
    """Make a task's handover folder (1447 to 1450): the pages, and with ``copies`` the copies. ``me`` is Settings' owner,
    whose turn Emails.md names."""
    m = model
    t = m.task(task_id)
    folder = folder_for(data_root, t.title, at)
    fs.makedirs(folder)
    out = Made(folder, copies=copies)
    ids = task_ids(m, task_id, closed)
    out.tasks = ids
    names: dict[str, str] = {}
    taken: set[str] = set()
    for x in ids:
        name = captures.free_name(task_file(m.task(x)), taken)
        taken.add(name)
        names[x] = name

    pages = Pages(m, today, at, reference_links_of(data_root), _reader(m, data_root))
    pages.data_root = data_root
    files = file_cards.files_in(pages, ids)
    file_copies: dict[tuple[str, ...], str] = {}
    copied: set[str] = set()
    mail = _Mail()
    if copies:
        file_copies, copied = _copy_files(m, data_root, fs, folder, [d for d, _task in files])
        out.files = len(file_copies)
        mail.copies = _copy_emails(m, data_root, fs, folder, email_conversations.for_tasks(m, ids))
        out.emails = len(mail.copies)
    links = _Links(task_id, names, file_copies)
    here = task_dir(task_id)

    fs.write_text(folder / README, _readme(pages, t, links, ids, closed, out, at))
    fs.write_text(folder / DECISIONS, _decisions_page(pages, t, ids, at))
    fs.write_text(folder / EMAILS, _emails_page(pages, t, ids, links, me, mail, at))
    text = file_cards.files_page(pages, t, ids=ids, place=_place(copied))
    fs.write_text(folder / FILES, links.rewrite(_head(text, at), here, []))
    # Meetings.md over the whole tree, on Pages of its own: ``whole`` changes what these Pages count as its meetings.
    whole = Pages(m, today, at, pages.reference_links, pages.content_of)
    whole.data_root = data_root
    text = meeting_page.project_meetings(whole, t, whole=True)
    fs.write_text(folder / MEETINGS, links.rewrite(_head(text, at), here, []))
    for x in ids:
        text = pages.task_page(m.task(x), whole=True)
        fs.write_text(folder / TASKS / names[x], links.rewrite(_head(text, at), task_dir(x), [TASKS]))
    return out
