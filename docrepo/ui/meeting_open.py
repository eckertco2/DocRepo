"""A drafted email opened in Outlook (release 5.315; the design workspace's ``docs/mods/meeting-workspace-build-plan.md``,
decision 1531): the one path, for the meeting workspace's cards and the email window (``ui/meeting_email.py``), moved from that
window as it was.

- ``filled`` fills Outlook's new email with the draft (decision 1500): People's addresses, the subject, the words with their
  formatting, and the files the owner ticked.
- ``summary`` opens the meeting's summary, and keeps it as a T-mail on the meeting and in ``Imports`` (JE6).
- ``request`` opens an email written from a task: kept as a T-mail of kind ``new`` on the task, known by its draft when
  Outlook won't take its index, and in ``Imports``; what it gives back is what Log progress opens on (RQ5, RQ6).

Each is reached only from the owner's own click, on a draft that was read and checked again just before (the caller's).
**Nothing here sends anything**: the owner does, in Outlook, or by Enter in Log progress as ``request_pass.may_send`` allows.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import conversations, mail_words, outlook, sent_watch
from docrepo import meeting_email as me
from docrepo import request_pass as rp
from docrepo.model import Model
from docrepo.ui import clip, t_mails

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: Said when an email's formatting didn't go in, and when none of its words did (decision 1500).
PLAIN_WORDS = "The formatting didn't go in, so its words are plain text there."
PASTE_WORDS = "Outlook didn't take the words, so they're on the clipboard: paste them above your signature."


@dataclass
class OpenedEmail:
    """An email opened: what to say about it, whether any of that is trouble, and what Log progress opens on (a task's email
    only; None when Outlook gave nothing back to log)."""

    lines: list[str] = field(default_factory=list)
    trouble: bool = False
    request: rp.LogRequest | None = None

    @property
    def words(self) -> str:
        return " ".join(self.lines)


def filled(browse: BrowseWindow, email: me.Email, w: me.Written, to: list[str], cc: list[str], what: str,
           attach: list[Path] | tuple[Path, ...] = ()) -> tuple[outlook.AskOpened, list[str]]:
    """The draft filled into Outlook's new email (``outlook.ask_t_mail``), its words with their formatting when they have
    any (decision 1500), and what's to say about them: nothing when they went in as they're drafted. Words Outlook won't
    take go on the clipboard, formatted and plain. Raises ``OutlookError`` as ``ask_t_mail`` does."""
    ctx = browse.ctx
    formatted = me.is_formatted(email, w)
    plain = mail_words.plain(w.words) if formatted else w.words
    html = mail_words.outlook_html(w.words) if formatted else ""
    asked = outlook.ask_t_mail(ctx.now(), to, w.subject.strip(), plain, what=what, cc=cc, attach=attach, html=html,
                               page=outlook.words_page(ctx.fs, ctx.data_root))
    if not asked.words:
        clip.put(mail_words.clip(w.words) if formatted else mail_words.clip_plain(plain), plain)
        return asked, [PASTE_WORDS]
    return asked, [PLAIN_WORDS] if formatted and not asked.formatted else []


def _addresses(m: Model, ids: Sequence[str]) -> list[str]:
    return [m.people[x].email.strip() for x in ids if x in m.people and (m.people[x].email or "").strip()]


def _said(out: OpenedEmail, m: Model, w: me.Written, to: list[str], cc: list[str], asked: outlook.AskOpened, words: list[str],
          problems: list[str]) -> None:
    """What didn't go in: people with no address, To or Cc Outlook didn't take, the words, and what couldn't be kept."""
    missing = [m.person_name(x) for x in (*w.to, *w.cc) if x in m.people and not (m.people[x].email or "").strip()]
    if missing:
        out.lines.append(f"{me.listed(missing)} {'has' if len(missing) == 1 else 'have'} no email address in People, "
                         "so add them in Outlook.")
    for had, took, name in ((to, asked.to_filled, "To"), (cc, asked.cc_filled, "Cc")):
        if had and not took:
            out.lines.append(f"Outlook didn't take {name}, so fill it in there.")
            out.trouble = True
    out.lines += [*words, *problems]
    out.trouble = out.trouble or bool(missing or words or problems)


def summary(browse: BrowseWindow, meeting: str, po: me.PackOut, index: int, w: me.Written) -> OpenedEmail:
    """The meeting's summary email (JE6), as edited: a new email in Outlook, kept as a T-mail on the meeting and in
    ``Imports``. Raises ``OutlookError`` with nothing opened."""
    assert po.report is not None
    ctx, m, email = browse.ctx, browse.model(), po.report.emails[index]
    to, cc = _addresses(m, w.to), _addresses(m, w.cc)
    asked, words = filled(browse, email, w, to, cc, me.WHAT)
    said: list[tuple[str, bool]] = []
    t_mails._kept(browse, lambda text, error: said.append((text, error)), meeting, "new", asked.opened)
    problems: list[str] = []
    me.kept_opened(browse.conn, ctx.data_root, ctx.fs, meeting, po.ask.digest if po.ask is not None else po.report.asked, po.digest,
                   index, email.kind, me.written_of(email), w, ctx.now(), problems)
    out = OpenedEmail([text for text, _ in said], any(error for _, error in said))
    _said(out, m, w, to, cc, asked, words, problems)
    return out


def request(browse: BrowseWindow, meeting: str, req: rp.Request, w: me.Written, offered: Mapping[str, rp.Offered],
            ticked: Sequence[str], line: str, state: str) -> OpenedEmail:
    """An email written from a task (RQ5, RQ6), as edited, with the files ticked attached (decision 1469). Its ``request`` is
    for ``ctx.log_request``, once whoever called this has drawn itself again; the same one is found again by Log progress…
    after an Esc there (PO3). Raises ``OutlookError`` with nothing opened."""
    ctx, conn, m = browse.ctx, browse.conn, browse.model()
    email = req.email()
    assert email is not None and req.round is not None
    paths = [Path(offered[d].path) for d in ticked if d in offered]
    to, cc = _addresses(m, w.to), _addresses(m, w.cc)
    asked, words = filled(browse, email, w, to, cc, rp.WHAT, paths)
    opened = asked.opened
    kept = conversations.record_t_mail(conn, req.task, "new", t_mails._stamp(browse), opened.index, untagged=True)
    by_draft = kept is not None and not conversations.key(opened.index) and bool(opened.entry_id)
    if by_draft:  # Outlook's guard refused the index (release 5.141): known by its draft when it's sent
        sent_watch.keep_draft(conn, kept, opened.entry_id, opened.store_id)
    if kept is not None and (by_draft or conversations.key(opened.index)):
        ctx.t_mail_opened()  # Sent Items is watched for it (release 5.123)
    problems: list[str] = []
    rp.kept_opened(conn, ctx.data_root, ctx.fs, meeting, req.task, req.round.digest, req.digest, me.written_of(email), w,
                   {"attached": list(asked.attached), "not_attached": list(asked.not_attached), "files": list(ticked), "line": line,
                    "state": state}, kept, ctx.now(), problems, opened.index, opened.entry_id, opened.store_id)
    out = OpenedEmail([f"Opened the email from {req.task} in Outlook."])
    if asked.attached:
        out.lines.append(f"{me._n(len(asked.attached), 'file')} attached.")
    if asked.not_attached:
        out.lines.append(f"Outlook didn't attach {me.listed(list(asked.not_attached))}: attach them there.")
        out.trouble = True
    _said(out, m, w, to, cc, asked, words, problems)
    named = [(m.person_name(x), (m.people[x].email or "").strip()) for x in w.to if x in m.people]
    # The email as Outlook holds it, read back for its recipients: Log progress shows them, and sends only while they're
    # exactly People's addresses for To and Cc (RQ8 (a), after a separate review of 5.300).
    copy = outlook.read_draft(asked.item, outlook.copy_path(ctx.fs, ctx.data_root)) if asked.item is not None else None
    draft = outlook.FrontDraft(asked.item, False, w.subject.strip(), opened.index, opened.entry_id, opened.store_id, copy)
    to_set, to_all = rp.addresses(m, w.to)
    cc_set, cc_all = rp.addresses(m, w.cc)
    log = rp.LogRequest(draft, req.task, line, rp.STATES.get(state, rp.STATES[rp.ASKS]), kept, list(w.to),
                        "; ".join(f"{name} <{address}>" if address else name for name, address in named), w.subject.strip(), to_set,
                        cc_set, bool(to) and asked.to_filled and (not cc or asked.cc_filled), to_all and cc_all)
    browse.last_request = log
    out.request = log if asked.item is not None else None
    return out


def changed_since(was: rp.Request, ask: me.Ask | None, now: rp.Request | None, ask_now: me.Ask | None) -> str | None:
    """Why a draft from a task can't be opened as it was read: the ask gone, asked again, or a new draft; None when it's all
    as it was (after a separate review of 5.299)."""
    if now is None or ask is None or ask_now is None or now.round is None or was.round is None or ask.settled != ask_now.settled:
        return "What you asked for is gone: the settle was undone, or the pack was made again."
    if now.round.digest != was.round.digest:
        return "You asked again since this draft was read, so it may not be what you asked for now."
    if now.digest != was.digest:
        return "meeting-email wrote the draft again since it was read."
    if now.report is None or not now.report.usable():
        return "The draft can't be used now: its task may be closed since."
    return None


def summary_changed_since(was: me.PackOut, now: me.PackOut) -> str | None:
    """The same for the meeting's summary."""
    if now.ask is None or was.ask is None:
        return "What you asked for is gone: the settle was undone, or the pack was made again."
    if now.settled != was.settled:
        return "The proposals were settled again since this draft was read."
    if now.ask.digest != was.ask.digest:
        return "You asked again since this draft was read, so it may not be what you asked for now."
    if now.digest != was.digest:
        return "meeting-email wrote the draft again since it was read."
    return None
