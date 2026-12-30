"""The capture window's side of drafts (release 5.77, round 7's item 94, decisions 333 to 338): what goes into a
draft's folder and back out of it, and the footer's Drafts list. ``docrepo.drafts`` keeps the folders.

A draft holds the whole form, as the Capture wheel's draft set aside did (release 5.41, which this replaces), and its
files: an email as its .msg file, with the description and Keep of each of its parts; a file a program handed over as
its bytes; a pasted picture as its PNG; a path or a link as text. Since release 5.255 a picture in the text is kept as
its PNG too, and the text's line names it, so it comes back where it was; a file dropped on the text keeps its line's key. Each row keeps the owner's answer when Save asked about
a file DocRepo holds already (release 5.206, decision 916): brought back, it's only that question's default, as Save asks again.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import asdict
from datetime import date
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QStyle, QToolButton, QVBoxLayout, QWidget

from docrepo import drafts, markup, msg
from docrepo.duplicates import ANSWERS
from docrepo.layer0 import LinkRules, Part
from docrepo.save import Attachment, EmailItem, FileRow, email_rows
from docrepo.tasks import KeyDateRow
from docrepo.ui import capture_waiting
from docrepo.ui.icons import icon
from docrepo.ui.widgets import Chip

if TYPE_CHECKING:
    from docrepo.ui.capture_window import CaptureWindow

log = logging.getLogger(__name__)

#: The form's fields, by kind, beyond what ``CaptureWindow._draft_data`` keeps (release 5.41's draft set aside).
TEXTS = ("n_deadline_desc", "u_deadline_desc", "n_lead_hours", "n_asg_hours", "u_lead_hours", "u_asg_hours", "n_duration", "u_duration",
         "update_line")
UNITS = ("n_lead_row", "n_asg_row", "u_lead_row", "u_asg_row")
PLAIN = ("summary",)
DATES = ("n_due", "n_deadline", "n_reminder", "n_repeat", "n_start", "u_due", "u_deadline", "u_start", "u_reminder", "u_repeat")
CHIPS = ("n_labels", "n_leads", "n_assignees", "u_leads", "u_assignees", "agenda")
TICKS = ("n_urgent", "n_meeting", "n_plant", "u_urgent", "u_meeting", "u_plant", "n_inherit", "same_all", "n_calendar", "u_calendar")
COMBOS = ("n_state", "n_recurrence", "u_state", "u_recurrence")
#: The Update fields, by the change each makes (``CaptureWindow.update_changes``' keys): a draft puts back only those that
#: differed from the item's when it was kept, so one opened later doesn't put the others' old values back (release 5.337:
#: every home's fields are filled now, not only an update's).
UPDATE_KEYS = {"u_deadline_desc": ("deadline_desc",), "u_lead_hours": ("lead_hours", "lead_per_day", "lead_per_week"),
               "u_lead_row": ("lead_hours", "lead_per_day", "lead_per_week"),
               "u_asg_hours": ("assignee_hours", "assignee_per_day", "assignee_per_week"),
               "u_asg_row": ("assignee_hours", "assignee_per_day", "assignee_per_week"), "u_duration": ("duration",), "u_due": ("due",),
               "u_deadline": ("deadline",), "u_start": ("start",), "u_reminder": ("reminder",), "u_repeat": ("repeat_until",),
               "u_leads": ("leads",), "u_assignees": ("assignees",), "u_urgent": ("urgent",), "u_meeting": ("meeting",),
               "u_plant": ("plant_event",), "u_calendar": ("calendar_days",), "u_state": ("state",), "u_recurrence": ("recurrence",)}
#: The email's fields a draft keeps beside its .msg file, for an email that had none to keep.
EMAIL_FIELDS = ("subject", "sender", "sent", "to", "body", "html", "entry_id", "store_id")
#: Outlook's identifiers (stage K8, release 5.101), kept too, so a reopened draft's conversation fills its task picker again.
ID_FIELDS = ("conversation_index", "conversation_id", "conversation_topic", "conversation_tracking", "message_id", "in_reply_to", "refs")


def holds_draft(c: CaptureWindow) -> bool:
    """Whether the window holds something worth keeping: words, a title, files, meeting notes or Make it a task; since
    release 5.268 a chain with an item to make, or words typed in the item box (decision 1305); since release 5.337 an
    update on its item, and a summary pasted. An item picked and nothing else isn't (decision 333)."""
    return bool(c.content.value()[0].strip() or c.title.text().strip() or c.files or c.meeting_on or c.from_capture
                or c.tabs.transcript.toPlainText().strip() or c.task_box.makes or c.task_box.words()
                or c.update_row.words() or "update" in c.types or c._notes_used())


# ---- the form ----
def update_changed(c: CaptureWindow, was: Any = None) -> list[str]:
    """What of the home's differs in the window, by ``update_changes``' keys, with "ref:<name>" for each reference field and
    "key_dates"; empty but for a home that's there. ``was``: the item as the window filled its fields from it, when that isn't
    how it is now."""
    if not c._home_there():
        return []
    changes = c.update_changes(was or c.ctx.model().tasks.get(c.task))
    out = {k for k in changes if k not in ("references", "current_status")} | {f"ref:{n}" for n in changes.get("references", {})}
    if capture_waiting.is_waiting(c.u_state):
        out.add("state")
    if c.update_key_dates() is not None:
        out.add("key_dates")
    return sorted(out)


def form_of(c: CaptureWindow) -> dict[str, Any]:
    return {
        "changed": update_changed(c),
        "picked": c.item_bubble.store.order,
        "texts": {n: getattr(c, n).text() for n in TEXTS},
        "units": {n: getattr(c, n).unit_name() for n in UNITS},
        "plain": {n: getattr(c, n).toPlainText() for n in PLAIN},
        "dates": {n: getattr(c, n).value() for n in DATES},
        "chips": {n: [[x.value, x.label, x.new] for x in getattr(c, n).chips()] for n in CHIPS},
        "ticks": {n: getattr(c, n).isChecked() for n in TICKS},
        "combos": {n: getattr(c, n).currentText() for n in COMBOS},
        "refs": {"n": {k: b.text() for k, b in c.n_refs.items()}, "u": {k: b.text() for k, b in c.u_refs.items()}},
        "keydates": {"n": [asdict(r) for r in c.n_keydates.rows()], "u": [asdict(r) for r in c.u_keydates.rows()]},
    }


def refill_update(c: CaptureWindow, was: Any) -> None:
    """The Update fields filled again from the home, changed elsewhere since they were filled from ``was``: a field the owner
    changed here keeps the owner's value, and every other one is the item's as it is now (release 5.337, decision 1673)."""
    changed = update_changed(c, was)
    form = form_of(c)
    mine = {n for n, keys in UPDATE_KEYS.items() if any(k in changed for k in keys)}
    waiting, typed = list(c.u_waiting.people), c.u_waiting.box.text()
    ours = [getattr(c, n) for n in mine]
    touched = {key for key, w in c.__dict__.get("_fields", {}).items() if key in c.touched and any(w is x for x in ours)}
    c.prefill()
    if not changed:
        return
    was_setting, c._setting = c._setting, True
    _put_back(c, {k: {n: x for n, x in form[k].items() if n in mine} for k in ("texts", "units", "dates", "chips", "ticks", "combos")})
    for name, box in c.u_refs.items():
        if f"ref:{name}" in changed:
            box.setText(form["refs"]["u"].get(name, ""))
    if "key_dates" in changed:
        c.u_keydates.set_rows([KeyDateRow(**r) for r in form["keydates"]["u"]])
    if capture_waiting.is_waiting(c.u_state):
        c.u_waiting.people = waiting
        c.u_waiting.render()
        c.u_waiting.box.setText(typed)
    c.touched |= touched
    c._setting = was_setting


def _put_back(c: CaptureWindow, form: dict[str, Any]) -> None:
    """The form's texts, units, dates, people and labels, ticks and lists, as ``form_of`` has them."""
    for n, v in form.get("texts", {}).items():
        getattr(c, n).setText(str(v or ""))
    for n, v in form.get("units", {}).items():
        getattr(c, n).set_unit_name(v if v in ("all", "day", "week") else "day" if v else "all")  # a draft set aside before h a week said True or False
    for n, v in form.get("dates", {}).items():
        getattr(c, n).set_value(v)
    for n, v in form.get("chips", {}).items():
        getattr(c, n).set_chips([Chip(str(x[0]), str(x[1]), bool(x[2])) for x in v])
    for n, v in form.get("ticks", {}).items():
        getattr(c, n).setChecked(bool(v))
    for n, v in form.get("combos", {}).items():
        box = getattr(c, n)
        box.setCurrentIndex(max(0, box.findText(str(v))))


def restore_form(c: CaptureWindow, form: dict[str, Any], updating: bool = False) -> None:
    """The form back. The Update fields come back only where they differed from the item's; ``updating``: a draft from
    before release 5.337, which didn't say, was an update, so all of them do."""
    changed = form.get("changed")

    def mine(name: str) -> bool:
        keys = UPDATE_KEYS.get(name)
        return keys is None or (updating if changed is None else any(k in changed for k in keys))

    form = {k: {n: x for n, x in v.items() if mine(n)} if k in ("texts", "units", "dates", "chips", "ticks", "combos") else v
            for k, v in form.items()}
    _put_back(c, form)
    for n, v in form.get("plain", {}).items():
        if n in PLAIN:
            getattr(c, n).setPlainText(str(v or ""))
    if c.summary.toPlainText().strip():
        c.summary_field.show()  # hidden, it isn't saved (release 5.337)
    was = " ".join(str(form.get("plain", {}).get("u_status") or "").split())  # Latest update's box, before release 5.337
    if was and updating and was != " ".join(c._own_status().split()):
        c.update_line.setText(was)  # words of the owner's: the update line's now (decision 1689)
    refs = form.get("refs", {})
    for boxes, values in ((c.n_refs, refs.get("n", {})), (c.u_refs, refs.get("u", {}))):
        for k, b in boxes.items():
            if boxes is c.n_refs or (updating if changed is None else f"ref:{k}" in changed):
                b.setText(str(values.get(k, "")))
    c.item_bubble.store.order = [[str(x) for x in p] for p in form.get("picked", []) if isinstance(p, list)]
    keydates = form.get("keydates", {})
    c.n_keydates.set_rows([KeyDateRow(**r) for r in keydates.get("n", [])])
    if updating if changed is None else "key_dates" in changed:
        c.u_keydates.set_rows([KeyDateRow(**r) for r in keydates.get("u", [])])


# ---- what goes into a draft ----
def snapshot(c: CaptureWindow) -> tuple[dict[str, Any], list[tuple[str, Callable[[Any], None]]]]:
    """The window as a draft: draft.json's data, and each file to write beside it, as (its name in the folder, a function
    that writes it to a path). A file already in the folder isn't written again."""
    c._file_rows()  # the description boxes into the rows
    data = c._draft_data()
    data.update(from_capture=c.from_capture, today=c.today_on, touched=sorted(c.touched), item_ov=c.item_ov,
                agenda_ticks={str(k): v for k, v in c.agenda_ticks.items()}, agenda_from=c.agenda_from, form=form_of(c))  # 5.223
    fs = c.ctx.fs
    writes: list[tuple[str, Callable[[Any], None]]] = []
    emails: list[EmailItem] = []
    rows: list[dict[str, Any]] = []
    email_parts: dict[int, int] = {}
    for n, e in enumerate(c.files, 1):
        row = e.row
        if row.email is not None:
            i = len(emails)
            emails.append(row.email)
            rows.append({"kind": "email", "name": row.name, "email": i, "description": row.description, "src": e.src,
                         **({"link_key": row.link_key} if row.link_key else {})})
            continue
        if row.of is not None:
            i = next((k for k, x in enumerate(emails) if x is row.of), None)
            if i is None:
                continue
            j = email_parts.get(i, 0)
            email_parts[i] = j + 1
            rows.append({"kind": "part", "part_of_email": i, "n": j, "name": row.name, "keep": row.keep, "description": row.description,
                         "save_a_copy": row.save_a_copy, "extract": row.extract, "path": row.path, **_answer_of(row),
                         **({"link_key": row.link_key} if row.link_key else {})})
            continue
        record: dict[str, Any] = {"kind": "file", "name": row.name, "path": row.path, "description": row.description,
                                  "save_a_copy": row.save_a_copy, "extract": row.extract, "keep": row.keep, "section": row.section,
                                  "src": e.src, "line": e.line, "stored": None, "part": None, **_answer_of(row)}
        if row.placed:  # a file dropped on the text (release 5.255): its line's key
            record["placed"] = row.placed
        if row.link_key:  # a file the text links to (release 5.324): its links' key
            record["link_key"] = row.link_key
        if not row.found:  # a path DocRepo couldn't reach (release 5.214): it comes back as it was, not looked for again
            record["found"] = False
        part = row.part
        if part is not None and part.attachment is not None:
            a = part.attachment
            record["part"] = {"kind": part.kind, "name": part.name, "size": part.size, "pasted": part.pasted}
            if part.pasted and part.kind == "picture" and a.save is not None:
                stored = f"files/{n} {_safe(row.name)}"
                if not stored.lower().endswith(".png"):
                    stored += ".png"
                record["stored"] = stored
                writes.append((stored, a.save))  # through SafeFS.write_picture, as the capture's own save does
            elif a.data is not None:
                stored = f"files/{n} {_safe(row.name)}"
                record["stored"] = stored
                writes.append((stored, lambda target, d=a.data: fs.write_copy(target, d)))
        rows.append(record)
    data["emails"] = []
    for i, email in enumerate(emails, 1):
        record = {k: getattr(email, k) for k in (*EMAIL_FIELDS, *ID_FIELDS)}
        record["refused"] = list(email.refused)
        record["stored"] = None
        if email.msg_bytes is not None:
            record["stored"] = f"emails/{i}.msg"
            writes.append((record["stored"], lambda target, d=email.msg_bytes: fs.write_copy(target, d)))
        elif email.save_msg is not None:
            record["stored"] = f"emails/{i}.msg"
            writes.append((record["stored"], lambda target, s=email.save_msg: s(fs.checked_path(target))))
        data["emails"].append(record)
    data["files"] = rows
    # The pictures in the text (release 5.255, decision 1108): each one whose line is there, as its PNG, by its name.
    data["text_pictures"] = []
    for n, row in enumerate(c._text_rows(), 1):
        stored = f"pictures/{n} {_safe(row.name)}"
        if not stored.lower().endswith(".png"):
            stored += ".png"
        data["text_pictures"].append({"name": row.name, "stored": stored})
        writes.append((stored, row.part.attachment.save))  # through SafeFS.write_picture, as the capture's own save does
    # The transcript (release 5.170, decision 800): a file beside draft.json, not inside it, named by its text, as a file
    # already in the folder isn't written again.
    said = c.tabs.transcript.toPlainText()
    data["transcript"] = None
    if said.strip():
        stored = f"transcript-{hashlib.sha256(said.encode('utf-8')).hexdigest()[:12]}.md"
        data["transcript"] = stored
        writes.append((stored, lambda target, t=said: fs.write_text(target, t)))
    return data, writes


def restore_transcript(c: CaptureWindow, draft_id: str, data: dict[str, Any]) -> None:
    """A draft's transcript back into its tab (decision 800)."""
    stored = data.get("transcript")
    path = drafts.file_path(c.ctx.data_root, draft_id, stored) if isinstance(stored, str) and stored else None
    text = ""
    if path is not None and path.is_file():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            log.warning("draft %s: its transcript couldn't be read", draft_id)
    c.tabs.transcript.setPlainText(text)


def _safe(name: str) -> str:
    """A file's name as it can be written in a draft's folder."""
    out = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name).strip(" .")
    return out[:100] or "file"


# ---- and back out ----
def restore_files(c: CaptureWindow, draft_id: str, data: dict[str, Any]) -> list[str]:
    """Each of a draft's files, back in the window. Returns the names of those that couldn't come back."""
    root = c.ctx.data_root
    lost: list[str] = []
    emails: dict[int, EmailItem] = {}
    for i, record in enumerate(data.get("emails") or []):
        email = None
        stored = record.get("stored")
        raw = drafts.file_bytes(root, draft_id, stored) if stored else None
        if raw is not None:
            try:
                email = msg.read(raw)
            except msg.MsgError:
                email = None
        if email is None:  # its .msg can't be read without Outlook, or there was none to keep: as its fields said
            email = EmailItem(**{k: str(record.get(k) or "") for k in ("subject", "sender", "sent", "to", "body")}, html=str(record.get("html") or ""),
                              refused=tuple(record.get("refused") or ()), msg_bytes=raw)
            if stored and raw is None:
                lost.append(f"{email.subject or 'an email'}'s .msg file")
        email.entry_id = str(record.get("entry_id") or "")
        email.store_id = str(record.get("store_id") or "")
        for k in ID_FIELDS:  # what the .msg didn't give, as the draft kept it
            kept = record.get(k)
            if kept is not None and not getattr(email, k):
                setattr(email, k, bool(kept) if k == "conversation_tracking" else str(kept))
        emails[i] = email
    parts = [r for r in data.get("files") or [] if isinstance(r, dict) and r.get("kind") == "part"]
    for record in data.get("files") or []:
        if not isinstance(record, dict):
            continue
        kind = record.get("kind")
        if kind == "part":
            continue  # with its email
        if kind == "email":
            email = emails.get(int(record.get("email") or 0))
            if email is None:
                continue
            # Settings' link lists sort its links as they are now (release 5.146, decision 640): a link put on Never keep since
            # the draft was kept doesn't come back.
            rows = email_rows(email, LinkRules.of(c.ctx.settings))
            rows[0].description, rows[0].link_key = str(record.get("description") or ""), _key(record)
            mine = [p for p in parts if p.get("part_of_email") == record.get("email")]
            for j, row in enumerate(rows[1:]):
                # A link by its address (kept since release 5.146), else by its name, else by its place: the email read again
                # from its .msg gives the same parts.
                p = (next((x for x in mine if row.path and x.get("path") == row.path), None)
                     or next((x for x in mine if x.get("name") == row.name and not (row.path and x.get("path"))), None)
                     or next((x for x in mine if int(x.get("n") or 0) == j and not x.get("path")), None))
                if p is not None:
                    mine.remove(p)
                    row.keep, row.description = bool(p.get("keep")), str(p.get("description") or "")
                    row.save_a_copy, row.extract, row.link_key = bool(p.get("save_a_copy")), bool(p.get("extract")), _key(p)
                    _answer_back(row, p)
            for row in rows:
                c._add_file(row, str(record.get("src") or "outlook") if row.email else "email", focus=False)
                _fill(c, row)
            continue
        part = None
        p = record.get("part")
        if isinstance(p, dict):
            stored = record.get("stored")
            raw = drafts.file_bytes(root, draft_id, stored) if stored else None
            if raw is None:
                lost.append(str(record.get("name") or "a file"))
                continue
            if p.get("pasted"):
                fs = c.ctx.fs
                a = Attachment(str(p.get("name") or record.get("name")), save=lambda target, d=raw, fs=fs: fs.write_picture(target, d), size=len(raw))
            else:
                a = Attachment(str(p.get("name") or record.get("name")), size=len(raw), data=raw)
            part = Part(str(p.get("kind") or "attachment"), str(p.get("name") or record.get("name")), attachment=a, size=len(raw), pasted=bool(p.get("pasted")))
        row = FileRow(str(record.get("name") or ""), record.get("path"), description=str(record.get("description") or ""),
                      save_a_copy=bool(record.get("save_a_copy")), extract=bool(record.get("extract")), part=part,
                      keep=bool(record.get("keep", True)), section=record.get("section"), found=record.get("found") is not False,
                      placed=str(record.get("placed") or ""), link_key=_key(record))
        _answer_back(row, record)
        c._add_file(row, str(record.get("src") or "dropped"), line=record.get("line"), focus=False)
        _fill(c, row)
    c._show_layer0()  # each email's line, once its parts' rows are back (release 5.146)
    return lost


def restore_pictures(c: CaptureWindow, draft_id: str, data: dict[str, Any]) -> list[str]:
    """A draft's pictures in the text (release 5.255) back in the window, before its words, which draw them where they
    were. Returns the names of those that couldn't come back."""
    found: dict[str, bytes] = {}
    lost: list[str] = []
    for record in data.get("text_pictures") or []:
        if not isinstance(record, dict) or not record.get("name"):
            continue
        stored = record.get("stored")
        raw = drafts.file_bytes(c.ctx.data_root, draft_id, stored) if isinstance(stored, str) and stored else None
        if raw is None:
            lost.append(str(record["name"]))
        else:
            found[str(record["name"])] = raw
    return lost + c._put_pictures(found)


def _key(record: dict[str, Any]) -> str:
    """The key the text's links to a file name it by (release 5.324), as the draft kept it; "" for anything else."""
    key = record.get("link_key")
    return key if isinstance(key, str) and markup.is_file(markup.held_link(key)) else ""


def _answer_of(row: FileRow) -> dict[str, Any]:
    """A row's answer about a file DocRepo holds already (release 5.206), as a draft keeps it."""
    return {"answer": row.answer, "match": row.match} if row.answer else {}


def _answer_back(row: FileRow, record: dict[str, Any]) -> None:
    """A row's answer, back from its draft: only the default of the question Save asks again (the review of 2026-11-30,
    ruling 3). One DocRepo doesn't know is left out."""
    answer, match = record.get("answer"), record.get("match")
    if answer in ANSWERS and isinstance(match, str) and match:
        row.answer, row.match = answer, match


def _fill(c: CaptureWindow, row: FileRow) -> None:
    """A row's description and choices, back in its widgets."""
    entry = next((e for e in c.files if e.row is row), None)
    if entry is None:
        return
    if entry.desc is not None:
        entry.desc.setText(row.description)
    if entry.email_desc is not None:
        entry.email_desc.setText(row.description)
    if entry.switch is not None:  # Saved or linked, as it was (release 5.145, decision 630)
        entry.switch.set_saved(row.save_a_copy)
    if entry.extract is not None:
        entry.extract.setChecked(row.extract)


# ---- the footer's list ----
#: The room kept between the list and its button, and its screen's edges.
LIST_GAP = 4


class DraftsList(QFrame):
    """The Drafts button's list (decision 335): each draft's first words, its task, its files and when it changed. A click
    opens it; × discards it. Since release 5.333 (the design workspace's
    ``docs/mods/email-notes-2026-12-29-second-plan.md``) the rows scroll under the heading, as the list is never taller than
    the room on its screen (decision 1634), and × leaves the list open: the row goes, the list keeps its size, so the next
    row comes under the pointer, and the heading has Undo for the last one (decision 1635). It closes when none are left.

    ``read`` gives the drafts to list, when it's made and after an Undo; ``discarded`` discards one and says whether it did;
    ``undone`` brings the last one back; ``said`` is what the footer says of the last of them."""

    def __init__(self, parent: QWidget, read: Callable[[], list[drafts.Draft]], task_name: Callable[[str | None], str], today: date,
                 opened: Callable[[str], None], discarded: Callable[[str], bool], undone: Callable[[], None],
                 said: Callable[[], str]) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("draftsList")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._read, self._task_name, self._today = read, task_name, today
        self._opened, self._discarded, self._undone, self._said = opened, discarded, undone, said
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(QLabel("<b>Drafts</b>"))
        head.addStretch()
        self.note = QLabel(objectName="hint")  # beside the heading, so nothing moves when it comes and goes
        head.addWidget(self.note)
        self.undo = QPushButton("Undo", objectName="link")
        self.undo.setToolTip("Bring back the draft just discarded")
        self.undo.clicked.connect(self._undo_clicked)
        kept = self.undo.sizePolicy()
        kept.setRetainSizeWhenHidden(True)
        self.undo.setSizePolicy(kept)
        self.undo.hide()
        head.addWidget(self.undo)
        lay.addLayout(head)
        sub = QLabel("Captures closed before they were saved, kept until you save or discard them.", objectName="hint")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.scroll = QScrollArea(objectName="draftsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(self.scroll, 1)
        self.rows: list[tuple[QPushButton, QToolButton]] = []
        self.texts: list[str] = []  # what each row says, its two lines
        self.setMinimumWidth(360)
        self.fill()

    def fill(self) -> None:
        """The rows, from the drafts as they are now."""
        self.rows, self.texts = [], []
        page = QWidget(objectName="draftsPage")
        lines = QVBoxLayout(page)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(2)
        for d in self._read():
            lines.addWidget(self._row(d))
        lines.addStretch()
        self.scroll.setWidget(page)  # the one before goes with it

    def _row(self, d: drafts.Draft) -> QWidget:
        """A two-line row (the playbook's 48 px, Body over Caption): its words, then its task, files and when it changed."""
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        n = d.file_count()
        files = f"{n} file{'s' if n != 1 else ''}" if n else "no files"
        task = self._task_name(d.data.get("task")) or ("Discussion or meeting notes" if d.data.get("meeting") else "No task")
        when = d.when(self._today)
        open_ = QPushButton(objectName="subtle")
        open_.setToolTip("Open this draft")
        open_.setAccessibleName(f"Open the draft {d.words()}")
        inner = QVBoxLayout(open_)
        inner.setContentsMargins(8, 4, 8, 4)
        inner.setSpacing(0)
        lines = (d.words(), f"{task} · {files}" + (f" · changed {when}" if when else ""))
        for text, name in zip(lines, ("draftWords", "hint")):
            label = QLabel(text, objectName=name)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            inner.addWidget(label)
        # At least 48 px, as tall as its two lines: in its own style sheet, as the look's sets every button's height.
        open_.setStyleSheet(f"QPushButton {{ min-height: {max(48, inner.sizeHint().height() + 8)}px; padding: 0px; }}")
        open_.clicked.connect(lambda _=False, i=d.id: (self.close(), self._opened(i)))
        x = QToolButton()
        x.setIcon(icon("close"))
        x.setToolTip("Discard this draft")
        x.setAccessibleName(f"Discard the draft {d.words()}")
        x.clicked.connect(lambda _=False, i=d.id: self._discard(i, x))
        line.addWidget(open_, 1)
        line.addWidget(x)
        self.rows.append((open_, x))
        self.texts.append("\n".join(lines))
        return holder

    def _discard(self, draft_id: str, x: QToolButton) -> None:
        """×: the draft goes and the list stays, on the next row; when it couldn't, the row stays and the heading says so."""
        at = next((k for k, row in enumerate(self.rows) if row[1] is x), None)
        if at is None:  # a second click on a row already going
            return
        if not self._discarded(draft_id):
            self.note.setText(self._said())
            return
        self.rows.pop(at)
        self.texts.pop(at)
        if not self.rows:
            self.close()  # the footer has its Undo
            return
        holder = x.parentWidget()
        holder.hide()
        holder.deleteLater()
        self.note.setText(self._said())
        self.undo.show()
        after = self.rows[min(at, len(self.rows) - 1)][1]
        after.setFocus()
        self.scroll.ensureWidgetVisible(after, 0, 0)

    def _undo_clicked(self) -> None:
        """Undo: the last draft discarded is back in its place, the list where it was."""
        at = self.scroll.verticalScrollBar().value()
        self.undo.hide()
        self._undone()
        self.fill()
        self.note.setText(self._said())
        self.scroll.widget().adjustSize()
        self.scroll.verticalScrollBar().setValue(at)
        if self.rows:
            self.rows[0][0].setFocus()

    def undo_gone(self) -> None:
        """The footer's Undo has run out, and so has this one."""
        self.undo.hide()
        self.note.clear()

    def show_at(self, button: QWidget) -> None:
        """Above the button, as the footer is the window's last row, whole on its screen; under it when there's more room
        there (decision 1634)."""
        area = button.screen().availableGeometry()
        at = button.mapToGlobal(QPoint(0, 0))
        above = at.y() - LIST_GAP - (area.top() + LIST_GAP)
        under = area.bottom() - LIST_GAP - (at.y() + button.height() + LIST_GAP)
        page = self.scroll.widget()
        for w in (self, *self.findChildren(QWidget)):  # measured as the look draws them, before the list is shown
            w.ensurePolished()
        page.layout().invalidate()
        rows = page.layout().totalSizeHint()
        bar = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        width = max(self.minimumWidth(), rows.width() + bar + 2 * 8 + 2 * self.frameWidth())
        width = min(width, area.width() - 2 * LIST_GAP)
        self.scroll.hide()  # what's above the rows, measured without them
        self.layout().invalidate()
        rest = self.layout().totalHeightForWidth(width) + self.layout().spacing()
        self.scroll.show()
        wanted = rest + rows.height()
        go_under = wanted > above and under > above
        height = min(wanted, max(above, under))
        self.resize(width, height)
        x = max(area.left() + LIST_GAP, min(at.x(), area.right() - LIST_GAP - width))
        self.move(x, at.y() + button.height() + LIST_GAP if go_under else at.y() - height - LIST_GAP)
        self.show()
        if self.rows:
            self.rows[0][0].setFocus()
