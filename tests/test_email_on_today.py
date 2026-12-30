"""Release 5.334, with no Qt: which dropped emails open Log progress (the design workspace's
``docs/mods/log-progress-outlook-plan.md``, decision 1637: the class and the two signs of a draft), whose they are (1639),
and what Enter keeps (1638 and 1639): the email once, a T-mail that has its copy, and a reply ending the wait. Made-up emails."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from docrepo import conversations, detail, email_drop, msg, progress, recent_captures, sent_watch, waits
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.save import CaptureDraft, EmailItem, email_rows, save_capture
from msg_builder import FakeEmail, FakeRecipient, build

NOW = datetime(2026, 10, 8, 14, 10)  # a Thursday
RIGGING, SEALS, MIKE, ME = "T000012", "T000008", "P004", "P001"
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
SENT = msg.FLAG_FROM_ME | 0x01  # read, from me, and not unsent
SETTINGS = Settings(me=ME)


def _index(tail: str = "") -> bytes:
    return bytes.fromhex(conversations.new_index(NOW, GUID) + tail)


def sent_email(**change) -> EmailItem:
    given = {"subject": "Crane quote", "to": "Mike Ortiz", "flags": SENT, "message_class": "IPM.Note", "message_id": "<c1@example.com>",
             "conversation_index": _index(), "recipients": [FakeRecipient("Mike Ortiz", 1, "mike.ortiz@example.com")]}
    return msg.read(build(FakeEmail(**{**given, **change})))


# ---- which emails (decision 1637) ----
@pytest.mark.parametrize(("change", "draft"), [
    ({}, False),
    ({"flags": 0x01}, False),  # one received
    ({"flags": msg.FLAG_UNSENT | msg.FLAG_FROM_ME, "submitted": False}, True),  # the two signs agree
    ({"flags": msg.FLAG_UNSENT}, True),  # a time sent, but the flag says unsent: a draft
    ({"flags": 0, "submitted": False}, True),  # no unsent flag, but no time either: a draft
    ({"flags": 0, "submitted": False, "delivered": datetime(2026, 10, 7, 9, 16, tzinfo=timezone.utc)}, False),  # received, with no time sent
    ({"flags": None}, None),  # nothing to say it was sent
    ({"flags": None, "submitted": False}, True),
])
def test_the_signs_of_a_draft(change, draft):
    email = sent_email(**change)
    assert email.draft is draft and email_drop.logs(email) is (draft is False)


@pytest.mark.parametrize(("kind", "logs"), [
    ("IPM.Note", True), ("ipm.note", True), ("IPM.Note.SMIME.MultipartSigned", True), ("IPM.Notebook", False), (None, False),
    ("IPM.Schedule.Meeting.Request", False), ("IPM.Schedule.Meeting.Resp.Pos", False), ("IPM.Schedule.Meeting.Canceled", False),
    ("IPM.Appointment", False), ("REPORT.IPM.Note.NDR", False)])
def test_only_an_emails_class_opens_log_progress(kind, logs):
    assert email_drop.logs(sent_email(message_class=kind)) is logs


def test_one_read_field_by_field_isnt_known_to_be_sent():
    assert not email_drop.logs(EmailItem("Crane quote", "Mike Ortiz", "2026-10-08 08:40", "Me", ""))


def test_whose_it_is(sample_root):
    m = Model(sample_root[0])
    me = m.person_name(ME)
    assert email_drop.owners(m, ME, sent_email())
    assert email_drop.owners(m, ME, sent_email(flags=0x01, sender=me))  # sent to oneself: the Inbox's copy has no flag
    assert not email_drop.owners(m, ME, sent_email(flags=0x01)) and not email_drop.owners(m, None, sent_email(flags=0x01, sender=me))


# ---- what Enter keeps (decisions 1638 and 1639) ----
def log_it(sample_root, email: EmailItem, own: bool = True, task: str = RIGGING, on=(MIKE,), at: datetime = NOW, follow_up=date(2026, 10, 13), **more):
    conn, root, fs = sample_root
    return progress.log_progress(conn, root, fs, SETTINGS, task_id=task, line="Asked Mike for the crane quote", on=list(on), at=at,
                                 follow_up=follow_up if on else None, attached=email, dropped=True, own=own, **more)


def holding(m: Model, task: str) -> list[str]:
    return [c.id for c in m.captures.values() if task in m.capture_tasks(c) and any(e.subject == "Crane quote" for e in c.emails)]


def test_the_owners_email_is_kept_once_as_a_t_mail_with_its_copy(sample_root):
    conn = sample_root[0]
    done = log_it(sample_root, sent_email())
    m = Model(conn)
    t = next(x for x in m.t_mails if x.id == done.t_mail)
    assert (t.kind, t.task, t.capture) == (progress.KIND, RIGGING, done.capture) and not done.already
    assert holding(m, RIGGING) == [done.capture] and m.captures[done.capture].has("update")
    assert waits.current(m, RIGGING).t_mail == t.id
    assert t not in sent_watch.waiting(m, NOW, sent_watch.drafts(conn))  # its copy is here: none is looked for
    assert detail.brought(m, done.capture)[1].count("Crane quote") == 1 and "sent by DocRepo" not in detail.brought(m, done.capture)[1]
    assert recent_captures.kind_of(m.captures[done.capture], recent_captures.sent_copies(m)) == "email"


def test_any_reply_in_its_conversation_ends_the_wait(sample_root):
    conn, root, fs = sample_root
    log_it(sample_root, sent_email())
    reply = sent_email(subject="RE: Crane quote", sender="Lee Example", flags=0x01, message_id="<c2@example.com>", conversation_index=_index("8000000001"),
                       sent=datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc))
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=RIGGING, types={"note"}, files=email_rows(reply)), datetime(2026, 10, 9, 9, 0))
    m = Model(conn)
    assert waits.current(m, RIGGING) is None and m.task(RIGGING).reminder is None


def test_one_received_is_kept_with_no_t_mail_and_no_wait(sample_root):
    conn = sample_root[0]
    before = len(Model(conn).t_mails)
    done = log_it(sample_root, sent_email(flags=0x01), own=False, on=())
    m = Model(conn)
    assert done.t_mail is None and done.wait is None and len(m.t_mails) == before and holding(m, RIGGING) == [done.capture]


def test_on_the_task_already_only_the_line_is_kept(sample_root):
    conn, root, fs = sample_root
    first = save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=RIGGING, types={"note"}, files=email_rows(sent_email())), NOW).capture_id
    done = log_it(sample_root, sent_email())
    m = Model(conn)
    assert done.already and holding(m, RIGGING) == [first] and m.task(RIGGING).current_status == "Asked Mike for the crane quote"
    t = next(x for x in m.t_mails if x.id == done.t_mail)
    assert t.capture == first and waits.current(m, RIGGING).t_mail == t.id
    again = log_it(sample_root, sent_email())  # dropped a second time: still one email, one T-mail
    m = Model(conn)
    assert again.already and again.t_mail == done.t_mail and holding(m, RIGGING) == [first]


def test_captured_on_another_task_or_unfiled_its_kept_here_too(sample_root):
    conn, root, fs = sample_root
    for task in (SEALS, None):
        save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=task, types={"note"}, files=email_rows(sent_email())), NOW)
    done = log_it(sample_root, sent_email())
    m = Model(conn)
    assert not done.already and holding(m, RIGGING) == [done.capture] and len(holding(m, SEALS)) == 1


def test_a_t_mail_still_waiting_for_this_email_has_its_copy_now(sample_root):
    conn = sample_root[0]
    first = conversations.record_t_mail(conn, RIGGING, "new", "2026-10-08 09:00:00", _index().hex())
    sent_watch.keep_draft(conn, first, "D1", "S1", "Crane quote")
    done = log_it(sample_root, sent_email())
    m = Model(conn)
    t = next(x for x in m.t_mails if x.id == first)
    assert done.t_mail == first and (t.kind, t.capture) == (progress.KIND, done.capture) and first not in sent_watch.drafts(conn)
    assert not sent_watch.still_waiting(conn, first)  # so the sweep saves no second copy


def test_a_second_try_keeps_the_email_once(sample_root, monkeypatch):
    conn = sample_root[0]
    real = waits.start
    monkeypatch.setattr(waits, "start", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("busy")))
    with pytest.raises(progress.NotAllKept) as e:
        log_it(sample_root, sent_email())
    assert not [t for t in Model(conn).t_mails if t.kind == progress.KIND]
    monkeypatch.setattr(waits, "start", real)
    done = log_it(sample_root, sent_email(), kept=e.value.capture)
    m = Model(conn)
    assert not done.already and holding(m, RIGGING) == [e.value.capture] and next(t for t in m.t_mails if t.id == done.t_mail).capture == e.value.capture


def test_following_up_on_the_same_day_keeps_the_reminder(sample_root):
    """The owner's second email in the conversation ends the first wait as it's kept; the new wait's reminder, on the very
    same day, stays, and the status log says the first ended once."""
    conn = sample_root[0]
    first = log_it(sample_root, sent_email())
    second = log_it(sample_root, sent_email(message_id="<c3@example.com>", conversation_index=_index("8000000002"),
                                            sent=datetime(2026, 10, 8, 14, 0, tzinfo=timezone.utc)))
    m = Model(conn)
    w = waits.current(m, RIGGING)
    assert w.id == second.wait != first.wait and w.follow_up == "2026-10-13" == m.task(RIGGING).reminder == second.reminder
    ended = conn.execute("SELECT count(*) FROM status_log WHERE task = ? AND field = ? AND to_value IS NULL", (RIGGING, waits.FIELD)).fetchone()[0]
    assert ended == 1


def test_an_attached_email_is_as_it_was(sample_root):
    """Attach the selected email (decision 759) isn't a drop: kept each time, with no T-mail."""
    conn, root, fs = sample_root
    for _ in range(2):
        done = progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="A line", on=[], at=NOW, follow_up=None, attached=sent_email())
        assert done.t_mail is None and not done.already
    assert len(holding(Model(conn), RIGGING)) == 2


# ---- the day it comes back, when the dropped email ends the wait ----
def his_reply(**change) -> EmailItem:
    return sent_email(**{"subject": "RE: Crane quote", "sender": "Mike Ortiz", "flags": 0x01, "message_id": "<r1@example.com>",
                         "conversation_index": _index("8000000001"), "sent": datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc), **change})


@pytest.mark.parametrize("day", [13, 14])
@pytest.mark.parametrize("dropped", [True, False], ids=["dropped", "attached"])
def test_back_on_today_is_kept_when_the_reply_ends_the_wait(sample_root, day, dropped):
    """Waiting on Mike, follow-up 13 Oct; his answer is logged with nobody waited on and Back on Today on a day, the
    follow-up's own among them: the wait's end clears its reminder, and the day picked is put back (item 759 too)."""
    conn, root, fs = sample_root
    log_it(sample_root, sent_email())
    progress.log_progress(conn, root, fs, SETTINGS, task_id=RIGGING, line="Mike answered", on=[], follow_up=None, back=date(2026, 10, day),
                          at=datetime(2026, 10, 9, 9, 0), attached=his_reply(), dropped=dropped, state=progress.IN_PROGRESS)
    m = Model(conn)
    assert waits.current(m, RIGGING) is None and m.task(RIGGING).reminder == f"2026-10-{day}"


@pytest.mark.parametrize("on", [(MIKE,), ()], ids=["waiting", "nobody"])
def test_the_day_is_kept_on_a_second_try_too(sample_root, monkeypatch, on):
    conn, root, fs = sample_root
    log_it(sample_root, sent_email())
    given = {"task_id": RIGGING, "line": "Mike answered", "on": list(on), "follow_up": None, "back": date(2026, 10, 13),
             "at": datetime(2026, 10, 9, 9, 0), "attached": his_reply(), "dropped": True,
             "state": progress.WAITING if on else progress.IN_PROGRESS}

    def busy(*args, **kw):
        raise RuntimeError("busy")

    with monkeypatch.context() as patched:
        patched.setattr(waits, "start", busy)
        patched.setattr(progress.current, "stored", busy)
        with pytest.raises(progress.NotAllKept) as e:
            progress.log_progress(conn, root, fs, SETTINGS, **given)
    assert Model(conn).task(RIGGING).reminder is None  # the reply, kept, ended the wait; the rest was rolled back
    progress.log_progress(conn, root, fs, SETTINGS, kept=e.value.capture, **given)
    m = Model(conn)
    assert m.task(RIGGING).reminder == "2026-10-13"
    assert (waits.current(m, RIGGING).follow_up if on else None) == ("2026-10-13" if on else None)
