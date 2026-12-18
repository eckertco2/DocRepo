"""An unfiled email follows its conversation (release 5.274, release A of the design workspace's
``docs/mods/memos-2026-12-16-plan.md`` section 3, decisions 1347 to 1349), without Qt: the rule's cases (an open task; a
closed one by date, its newest email deciding and no sent time never; two tasks; a discarded task; a reply by
In-Reply-To; the email's own Message-ID; an email known by nothing); the intake's ``sure_task`` by date; ``followers``
leaving out a capture followed before; ``file_one`` and ``undo_sweep`` with a saved file moved and moved back; ``stamp``;
the capture page's words and the toast's; and schema 35 upgraded to 36. Every email, name and ID here is made up."""
from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from docrepo import captures, db, edits, follow, msg, notes_page
from docrepo.detail import Pages
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from docrepo.save import EmailItem
from msg_builder import FakeAttachment, FakeEmail, build
from unfiled_emails import G1, G2, G3, INSTALLATION, REACTOR, RIGGING, SEAL_ORDER, capture, index, make

AT = datetime(2026, 10, 8, 7, 45)
LATER = datetime(2026, 10, 8, 9, 0)
ROOTS = Path(__file__).resolve().parent / "fixtures" / "roots"
#: The spare seal order's conversation: the task (T000007) closed on 28 Sep in the sample.
G4 = "44444444555555556666666677777777"
G5 = "88888888999999990000000011111111"


def mail(subject: str, guid: str | None, mid: str, sent: datetime, replies: int = 0, in_reply_to: str | None = None,
         attachments: tuple[FakeAttachment, ...] = ()) -> EmailItem:
    """A made-up email as DocRepo reads it from its .msg."""
    return msg.read(build(FakeEmail(subject=subject, sender="Dana Example", to="Me", body="Made-up words about the work.",
                                    sent=sent.astimezone(), conversation_index=index(guid, replies) if guid else None,
                                    message_id=mid, in_reply_to=in_reply_to, attachments=list(attachments))))


def seal_order(sample_root, sent: datetime) -> tuple[str, str]:
    """An email filed on the spare seal order, then a reply in its conversation saved unfiled, sent then."""
    first = capture(sample_root, mail("Seal order", G4, "<o1@example.com>", datetime(2026, 9, 20, 9, 0)), task=SEAL_ORDER)
    later = capture(sample_root, mail("RE: Seal order", G4, "<o2@example.com>", sent, replies=1))
    return first, later


def found(conn: sqlite3.Connection) -> dict[str, follow.Follow]:
    return {f.capture: f for f in follow.followers(Model(conn), conn)}


# ---- the rule (decision 1347) ----
def test_an_unfiled_email_follows_its_conversation_onto_its_open_task(sample_root):
    conn = sample_root[0]
    made = make(sample_root)
    assert follow.followers(Model(conn), conn) == [
        follow.Follow(made.crane, RIGGING, "conversation", False, made.filed, "2026-10-07 09:30")]  # the seals and the news: nothing


@pytest.mark.parametrize("sent, follows", [(datetime(2026, 9, 27, 10, 0), True), (datetime(2026, 9, 28, 17, 30), True),
                                           (datetime(2026, 9, 29, 8, 0), False)])
def test_a_closed_task_is_followed_only_by_email_sent_on_or_before_the_day_it_closed(sample_root, sent, follows):
    conn = sample_root[0]
    first, later = seal_order(sample_root, sent)
    m = Model(conn)
    assert m.task(SEAL_ORDER).state == "Closed" and m.task(SEAL_ORDER).closed == "2026-09-28"
    got = follow.follow_task(m, m.captures[later])
    assert (got is not None) == follows
    if got is not None:
        assert (got.task, got.closed, got.via, got.how) == (SEAL_ORDER, True, first, "conversation")


def test_onto_a_closed_task_the_newest_email_decides_and_no_sent_time_never_follows(sample_root):
    conn, root, fs = sample_root
    first = capture(sample_root, mail("Seal order", G4, "<o1@example.com>", datetime(2026, 9, 20, 9, 0)), task=SEAL_ORDER)
    both = capture(sample_root, mail("RE: Seal order", G4, "<o2@example.com>", datetime(2026, 9, 27, 10, 0), replies=1),
                   mail("RE: Seal order", G4, "<o3@example.com>", datetime(2026, 9, 30, 8, 0), replies=2))
    m = Model(conn)
    assert follow.follow_task(m, m.captures[both]) is None  # the newest was sent after the task closed
    one = capture(sample_root, mail("RE: Seal order", G4, "<o4@example.com>", datetime(2026, 9, 26, 10, 0), replies=1))
    assert follow.follow_task(Model(conn), Model(conn).captures[one]) is not None
    conn.execute("UPDATE capture_emails SET sent = '' WHERE capture = ?", (one,))
    assert follow.follow_task(Model(conn), Model(conn).captures[one]) is None  # no sent time: never onto a closed task
    made = make(sample_root)
    conn.execute("UPDATE capture_emails SET sent = '' WHERE capture = ?", (made.crane,))
    m = Model(conn)
    assert follow.follow_task(m, m.captures[made.crane]).task == RIGGING  # onto an open task it follows all the same
    assert first not in found(conn)  # filed, so not on the list at all


def test_newest_sent_is_the_newest_emails_time_and_none_when_any_has_none(sample_root):
    """Release 5.285 (decision 1373): ``newest_sent``, which the sort's check judges a closed task by too."""
    conn = sample_root[0]
    both = capture(sample_root, mail("RE: Seal order", G4, "<n1@example.com>", datetime(2026, 9, 30, 8, 0), replies=2),
                   mail("RE: Seal order", G4, "<n2@example.com>", datetime(2026, 9, 27, 10, 0), replies=1))
    m = Model(conn)
    assert follow.newest_sent(m.captures[both]) == "2026-09-30 08:00"  # the newest, whatever its place in the capture
    assert follow.newest_sent(None) == ""
    conn.execute("UPDATE capture_emails SET sent = '' WHERE capture = ? AND pos = 1", (both,))
    assert follow.newest_sent(Model(conn).captures[both]) == ""  # one with no sent time: none


def test_a_conversation_on_two_tasks_or_a_discarded_one_isnt_followed(sample_root):
    conn = sample_root[0]
    made = make(sample_root)
    capture(sample_root, mail("RE: Crane booking", G1, "<c9@example.com>", datetime(2026, 10, 6, 8, 0), replies=1), task=REACTOR)
    assert made.crane not in found(conn)  # its conversation is on the rigging plan and the reactor project
    capture(sample_root, mail("Gearbox oil", G5, "<g1@example.com>", datetime(2026, 10, 1, 8, 0)), task=INSTALLATION)
    later = capture(sample_root, mail("RE: Gearbox oil", G5, "<g2@example.com>", datetime(2026, 10, 2, 8, 0), replies=1))
    assert found(conn)[later].task == INSTALLATION
    conn.execute("UPDATE tasks SET discarded = '2026-10-03 09:00:00' WHERE id = ?", (INSTALLATION,))
    assert later not in found(conn)


def test_a_reply_follows_the_email_it_answers_and_an_email_its_own_capture(sample_root):
    conn = sample_root[0]
    made = make(sample_root)
    answer = capture(sample_root, mail("Sling ratings", None, "<r1@example.com>", datetime(2026, 10, 7, 12, 0), in_reply_to="<c1@example.com>"))
    again = capture(sample_root, mail("Crane booking", G1, "<c1@example.com>", datetime(2026, 10, 5, 8, 0)))  # the filed email, saved again
    got = found(conn)
    assert (got[answer].task, got[answer].how, got[answer].via) == (RIGGING, "reply", made.filed)
    assert (got[again].task, got[again].how, got[again].via) == (RIGGING, "message", made.filed)


def test_every_email_of_a_capture_must_be_known_on_the_one_task(sample_root):
    conn = sample_root[0]
    make(sample_root)
    mixed = capture(sample_root, mail("RE: Crane booking", G1, "<c5@example.com>", datetime(2026, 10, 7, 15, 0), replies=1),
                    mail("Canteen menu", G3, "<n5@example.com>", datetime(2026, 10, 7, 16, 0)))
    assert mixed not in found(conn)  # the menu is known by nothing, so the capture stays where it is


def test_the_intake_files_onto_a_closed_task_by_the_email_s_own_sent_time(sample_root):
    conn = sample_root[0]
    seal_order(sample_root, datetime(2026, 9, 29, 8, 0))
    m = Model(conn)
    hexed = index(G4, 2).hex().upper()

    def pulled(sent: str) -> EmailItem:
        return EmailItem("RE: Seal order", "Dana Example", sent, "Me", "", conversation_index=hexed, message_id="<o7@example.com>")

    assert follow.sure_task(m, pulled("2026-09-28 18:00")) == SEAL_ORDER
    assert follow.sure_task(m, pulled("2026-09-29 07:00")) is None
    assert follow.sure_task(m, pulled("")) is None
    from docrepo import intake

    assert intake.sure_task(m, pulled("2026-09-25 07:00")) == SEAL_ORDER  # the intake's own name for the rule


# ---- the sweep's steps and its Undo (decisions 1348 and 1349) ----
def test_file_one_files_it_with_its_row_and_undo_sweep_moves_its_file_back(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    lift = capture(sample_root, mail("RE: Crane booking", G1, "<c3@example.com>", datetime(2026, 10, 7, 11, 0), replies=2,
                                     attachments=(FakeAttachment("Lift plan.pdf", b"%PDF-1.4 a made-up lift plan"),)))
    m = Model(conn)
    held = captures.file_of(root, m, next(d.document for d in m.captures[lift].documents if d.save_a_copy))
    assert held is not None and held.exists()
    sweep = follow.followers(m, conn)
    assert [f.capture for f in sweep] == [made.crane, lift]
    for f in sweep:
        follow.file_one(conn, root, fs, f, AT)
    rows = conn.execute("SELECT * FROM follows ORDER BY capture").fetchall()
    assert [(r["capture"], r["task"], r["via"], r["how"], r["closed"], r["at"], r["undone"]) for r in rows] == [
        (made.crane, RIGGING, made.filed, "conversation", 0, "2026-10-08 07:45:00", None),
        (lift, RIGGING, made.filed, "conversation", 0, "2026-10-08 07:45:00", None)]
    moved = json.loads(next(r["moved"] for r in rows if r["capture"] == lift))
    target = root / moved[0][0]
    assert target.exists() and not held.exists() and root / moved[0][1] == held
    m = Model(conn)
    assert m.captures[lift].filed_to == RIGGING and f"capture:{lift}" in notes_page.get(conn, RIGGING)
    assert follow.followers(m, conn) == []
    with pytest.raises(edits.EditError):
        follow.file_one(conn, root, fs, sweep[0], LATER)  # followed before

    out = follow.undo_sweep(conn, root, fs, "2026-10-08 07:45:00", LATER)
    assert out.message == "Undid 2: they are in the Unfiled view again, and won't follow their conversations again."
    assert held.exists() and not target.exists()
    m = Model(conn)
    assert m.is_unfiled(m.captures[lift]) and m.is_unfiled(m.captures[made.crane])
    assert [r[0] for r in conn.execute("SELECT undone FROM follows")] == ["2026-10-08 09:00:00"] * 2
    assert follow.followers(m, conn) == []  # an email undone isn't followed again
    assert follow.undo_sweep(conn, root, fs, "2026-10-08 07:45:00", LATER).message == "Nothing was undone."


def test_undo_leaves_one_filed_elsewhere_since(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    [f] = follow.followers(Model(conn), conn)
    follow.file_one(conn, root, fs, f, AT)
    conn.execute("UPDATE captures SET filed_to = ? WHERE id = ?", (REACTOR, made.crane))  # moved by hand since
    out = follow.undo_sweep(conn, root, fs, "2026-10-08 07:45:00", LATER)
    assert out.message == "Nothing was undone. 1 couldn't be undone: it was changed since, or a file is open."
    assert conn.execute("SELECT undone FROM follows").fetchone()[0] is None


def test_file_one_refuses_a_task_discarded_or_closed_too_early_meanwhile(sample_root):
    conn, root, fs = sample_root
    make(sample_root)
    [f] = follow.followers(Model(conn), conn)
    conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-06' WHERE id = ?", (RIGGING,))
    with pytest.raises(edits.EditError):
        follow.file_one(conn, root, fs, f, AT)  # closed the day before the email was sent
    conn.execute("UPDATE tasks SET closed = '2026-10-07' WHERE id = ?", (RIGGING,))
    follow.file_one(conn, root, fs, f, AT)  # closed the day it was sent: it follows, and it's marked closed
    assert conn.execute("SELECT closed FROM follows").fetchone()[0] == 1
    assert Model(conn).task(RIGGING).state == "Closed"  # filing leaves it closed


def test_file_one_refuses_one_filed_meanwhile_and_records_one_whose_page_failed(sample_root, monkeypatch):
    conn, root, fs = sample_root
    made = make(sample_root)
    [f] = follow.followers(Model(conn), conn)
    edits.file_capture(conn, root, fs, made.crane, RIGGING, AT)  # filed by hand meanwhile
    with pytest.raises(edits.EditError):
        follow.file_one(conn, root, fs, f, AT)
    assert conn.execute("SELECT count(*) FROM follows").fetchone()[0] == 0  # a hand filing gets no row, so no Undo
    later = capture(sample_root, mail("RE: Crane booking", G1, "<c6@example.com>", datetime(2026, 10, 7, 14, 0), replies=3))
    [g] = follow.followers(Model(conn), conn)
    from docrepo import sort_apply

    real = sort_apply.file_with_moves

    def fails_after(conn, data_root, fs, capture_id, task_id, at, model=None):
        real(conn, data_root, fs, capture_id, task_id, at, model)
        raise OSError("a page couldn't be written")

    monkeypatch.setattr(sort_apply, "file_with_moves", fails_after)
    with pytest.raises(OSError):
        follow.file_one(conn, root, fs, g, AT)
    assert [tuple(r) for r in conn.execute("SELECT capture, task, moved FROM follows")] == [(later, RIGGING, None)]  # its Undo finds it


def test_the_stamp_moves_with_a_filing_a_closing_and_a_t_mail(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    first = follow.stamp(conn)
    assert follow.stamp(conn) == first  # nothing changed
    edits.file_capture(conn, root, fs, made.seals, REACTOR, AT)
    second = follow.stamp(conn)
    assert second != first
    conn.execute("UPDATE tasks SET state = 'In progress', closed = NULL WHERE id = ?", (SEAL_ORDER,))  # reopened
    third = follow.stamp(conn)
    assert third != second
    from docrepo import conversations

    conversations.record_t_mail(conn, INSTALLATION, "new", "2026-10-08 08:00:00", index(G2).hex())
    assert follow.stamp(conn) != third


# ---- the words (decision 1349) ----
def test_the_toast_s_words():
    assert follow.toast_words(12, 3) == "12 emails followed their conversations onto their tasks, 3 of them closed."
    assert follow.toast_words(1, 0) == "1 email followed its conversation onto its task."
    assert follow.toast_words(1, 1) == "1 email followed its conversation onto its task, a closed one."
    assert follow.toast_words(1_200, 0) == "1,200 emails followed their conversations onto their tasks."


def test_the_capture_page_says_it_was_filed_by_its_conversation(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    first, later = seal_order(sample_root, datetime(2026, 9, 27, 10, 0))
    for f in follow.followers(Model(conn), conn):
        follow.file_one(conn, root, fs, f, AT)
    m = Model(conn)
    page = Pages(m, AT.date(), lambda cid: "", conn=conn)
    crane = page.capture_page(made.crane, "")
    assert f"By its conversation, with <a href=\"capture:{made.filed}\"" in crane and "onto a closed task" not in crane
    seal = page.capture_page(later, "")
    assert f"capture:{first}" in seal and seal.count(", onto a closed task") == 1
    assert "By its conversation" not in page.capture_page(made.filed, "")  # filed by hand
    follow.undo_sweep(conn, root, fs, "2026-10-08 07:45:00", LATER)
    edits.file_capture(conn, root, fs, made.crane, RIGGING, LATER)  # filed again by hand, after the Undo
    m = Model(conn)
    assert "By its conversation" not in Pages(m, AT.date(), lambda cid: "", conn=conn).capture_page(made.crane, "")


def test_the_emails_to_mark_in_outlook(sample_root):
    conn = sample_root[0]
    made = make(sample_root)
    m = Model(conn)
    [f] = follow.followers(m, conn)
    [(email, task)] = follow.emails_to_mark(conn, m, [f])
    assert (email.subject, email.entry_id, task) == ("RE: Crane booking", "", RIGGING)
    assert made.crane == f.capture


# ---- schema 36 (decision 1349) ----
def test_schema_35_comes_up_to_36_with_follows(tmp_path):
    root = tmp_path / "DocRepoData-v35"
    with zipfile.ZipFile(ROOTS / "v35.zip") as z:
        z.extractall(root)
    conn = db.connect(SafeFS([root]), root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION  # 37 since release 5.281
        assert [r[1] for r in conn.execute("PRAGMA table_info(follows)")] == [
            "capture", "task", "via", "how", "closed", "moved", "at", "undone"]
        assert conn.execute("SELECT count(*) FROM follows").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM captures").fetchone()[0] == 24  # the data kept
        assert "follows_capture" in {r[1] for r in conn.execute("PRAGMA index_list(follows)")}
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO follows (capture, task, how, at) VALUES ('C000001', 'T000001', 'guess', '2026-10-08 07:45:00')")
    finally:
        conn.close()
