"""The email intake (release 5.265, release B of the design workspace's ``docs/mods/email-intake-plan.md``, decisions 1189 to
1198 and 1227 to 1230, with the builder's calls from 1231), on a made-up mailbox (``tests/intake_fakes.py``): classic
Outlook isn't on this computer. Every name, subject and address is made up."""
from __future__ import annotations

import sqlite3
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from docrepo import conversations, db, intake, outlook, sent_watch, views
from docrepo.captures import read_content
from docrepo.config import Settings
from docrepo.detail import Pages
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample
from intake_fakes import FolderItem, MailApp, MailFolder, com_error
from msg_builder import FakeEmail, FakeRecipient, build

NOW = datetime(2026, 12, 10, 12, 0)
ROOTS = Path(__file__).parent / "fixtures" / "roots"
#: A conversation's index: its header (the time, then the GUID), then a reply's 5 bytes.
GUID = "5A" * 16
INDEX = "01" + "0D" * 5 + GUID
REPLY = INDEX + "00" * 5
OTHER = "01" + "0D" * 5 + "7B" * 16
OLD = (NOW - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")  # a T-mail opened long ago: its conversation filed, nothing waiting


def msg(n: int, index: str = "", in_reply_to: str | None = None, subject: str = "") -> bytes:
    """A made-up email's .msg, its Message-ID ``<n@example.com>``."""
    return build(FakeEmail(subject=subject or f"Crane booking {n}", sender="Ann Example", sender_smtp="ann@example.com",
                           recipients=[FakeRecipient()], message_id=f"<{n}@example.com>", in_reply_to=in_reply_to,
                           conversation_index=bytes.fromhex(index) if index else None))


def email(n: int, hours: float, index: str = "", time_field: str = "ReceivedTime", **kw) -> FolderItem:
    data = kw.pop("data", None)
    return FolderItem(NOW - timedelta(hours=hours), time_field, entry=f"E{n}", index=index,
                      data=data if data is not None else msg(n, index, kw.pop("in_reply_to", None)), **kw)


class Clock:
    """A monotonic clock the tests move: each copy takes ``per_copy`` seconds."""

    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env(data_root: Path, fs: SafeFS, monkeypatch):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    monkeypatch.setattr(outlook, "restrict_stamp", lambda when: when.strftime("%Y-%m-%d %H:%M"))
    marked: list = []
    monkeypatch.setattr(outlook, "mark_filed", lambda filed, model, colour="None": (marked.append(list(filed)), (len(filed), []))[1])
    yield conn, data_root, fs, marked
    conn.close()


def make(env, monkeypatch, app: MailApp, clock: Clock | None = None, per_copy: float = 0.0, **settings) -> intake.Intake:
    conn, root, fs, _ = env
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (app, "fake"))
    clock = clock or Clock()
    if per_copy:
        real = outlook.save_whole

        def slow(app_, item, scratch, steps=None):
            clock.t += per_copy
            return real(app_, item, scratch, steps)

        monkeypatch.setattr(outlook, "save_whole", slow)
    s = Settings(me="P001", email_intake=True, **settings)
    it = intake.Intake(conn, root, fs, s, lambda: NOW, lambda: Model(conn), clock=clock)
    it.mark_due(NOW)
    return it


def run(it: intake.Intake, budget: int = 100_000, most: int = 50) -> int:
    """Slices until nothing is due."""
    made = 0
    for _ in range(most):
        if not it.due:
            break
        made += it.slice(budget)
    assert not it.due
    return made


def mailbox(*inbox: FolderItem, sent=(), others=()) -> MailApp:
    return MailApp(MailFolder("Inbox", list(inbox)), MailFolder("Sent Items", list(sent), time_field="SentOn"), *others)


def rows(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM intake_emails ORDER BY at, rowid").fetchall()


def pulled_order(conn) -> list[str]:
    """The emails pulled, by EntryID, in the order their captures were made."""
    return [r["entry_id"] for r in conn.execute("SELECT entry_id FROM intake_emails WHERE capture IS NOT NULL ORDER BY capture")]


def captures_of(conn, message_id: str) -> int:
    return conn.execute("SELECT count(DISTINCT capture) FROM capture_emails WHERE message_id = ?", (message_id,)).fetchone()[0]


# ---- the walk (decision 1192, call 1234) ----
def test_the_newest_emails_come_first_then_the_back_log_and_new_ones_jump_the_queue(env, monkeypatch):
    conn = env[0]
    inbox = [email(1, 1), email(2, 5), email(3, 30), email(4, 24 * 20)]
    app = mailbox(*inbox)
    it = make(env, monkeypatch, app, per_copy=0.4)  # one email a slice
    assert it.slice() == 1 and it.slice() == 1
    assert pulled_order(conn) == ["E1", "E2"]
    app.Session.inbox.Items.items.append(email(9, 0.5))  # a new email arrives while the back-log is being pulled
    it.mark_due(NOW)
    run(it, budget=300)
    assert pulled_order(conn) == ["E1", "E2", "E9", "E3", "E4"]
    st = intake.load_state(conn, "Inbox")
    assert st.newest == NOW - timedelta(minutes=30) and st.fill_top is None
    assert st.oldest == NOW - timedelta(days=90)  # down to the look back: the back-log is done
    assert it.counts["pulled"] == 5


def test_a_sweep_reads_only_what_is_new(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1), email(2, 2))
    it = make(env, monkeypatch, app)
    assert run(it) == 2
    copies = len(app.drafts)
    it.mark_due(NOW)
    assert run(it) == 0 and len(app.drafts) == copies  # nothing new: nothing copied again
    app.Session.inbox.Items.items.append(email(3, 0.25))
    it.mark_due(NOW)
    assert run(it) == 1 and len(app.drafts) == copies + 1
    assert pulled_order(conn) == ["E1", "E2", "E3"]


def test_the_back_log_goes_newest_first_across_the_folders(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1), email(2, 48), sent=[email(3, 3, time_field="SentOn"), email(4, 72, time_field="SentOn")])
    it = make(env, monkeypatch, app, per_copy=0.4)
    run(it, budget=300)
    assert pulled_order(conn) == ["E1", "E3", "E2", "E4"]
    assert {r["folder"] for r in rows(conn)} == {"Inbox", "Sent Items"}


def test_a_listed_folder_is_pulled_and_a_missing_one_said(env, monkeypatch):
    conn = env[0]
    alpha = MailFolder("Alpha", [email(5, 2)])
    app = mailbox(email(1, 1), others=[MailFolder("Projects", subfolders=[alpha])])
    it = make(env, monkeypatch, app, intake_folders=["projects/alpha", "Nowhere"])
    assert run(it) == 2
    assert {r["entry_id"]: r["folder"] for r in rows(conn)} == {"E1": "Inbox", "E5": "projects\\alpha"}  # as Settings has it
    assert intake.load_state(conn, "Nowhere").error == "finding the folder: not found"
    report = "\n".join(intake.report(conn, it.settings, NOW, it))
    assert "folder 2" in report and "not found" in report
    assert "Alpha" not in report and "alpha" not in report and "Nowhere" not in report  # folders by their place, never their names


def test_raising_the_look_back_pulls_the_older_email(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1), email(2, 24 * 10))
    it = make(env, monkeypatch, app, intake_days=7)
    assert run(it) == 1 and pulled_order(conn) == ["E1"]
    it.settings.intake_days = 90
    it.mark_due(NOW)
    assert run(it) == 1 and pulled_order(conn) == ["E1", "E2"]


# ---- a slice (decision 1228) ----
def test_a_slice_starts_no_email_after_its_budget_but_finishes_the_one_it_began(env, monkeypatch):
    app = mailbox(*(email(n, n) for n in range(1, 6)))
    it = make(env, monkeypatch, app, per_copy=0.25)
    assert it.slice(300) == 2  # the first ends at 250 ms, under the budget, so a second starts and runs over
    assert it.slice(300) == 2
    it2 = make(env, monkeypatch, mailbox(*(email(n, n) for n in range(11, 14))), per_copy=0.4)
    assert it2.slice(300) == 1  # one email, finished though it ran past the budget


def test_a_slice_waits_for_the_owner(env, monkeypatch):
    app = mailbox(email(1, 1))
    it = make(env, monkeypatch, app)
    assert it.when_idle(3.0) == 0 and it.due and not app.drafts  # typed or clicked 3 seconds ago: nothing
    assert it.when_idle(intake.IDLE_SECONDS) == 1


# ---- what's skipped (decision 1193) ----
def test_what_isnt_an_email_was_pulled_or_captured_or_is_too_old_is_skipped(env, monkeypatch, data_root, fs):
    conn = env[0]
    from docrepo import msg as msg_module
    from docrepo.save import CaptureDraft, email_rows, save_capture

    by_hand = msg_module.read(msg(2))  # captured by hand before the intake was turned on
    save_capture(conn, data_root, fs, Settings(me="P001"), CaptureDraft(types={"note"}, files=email_rows(by_hand)), NOW)
    meeting = FolderItem(NOW - timedelta(hours=3), kind=53)
    old = email(4, 24 * 100)
    app = mailbox(email(1, 1), email(2, 2), meeting, old)
    it = make(env, monkeypatch, app)
    assert run(it) == 1
    assert [r["entry_id"] for r in rows(conn)] == ["E1"]  # skipped ones are counted, not kept
    assert captures_of(conn, "<2@example.com>") == 1
    assert it.counts["not an email"] == 1 and it.counts["captured already"] == 1
    assert "EntryID" not in meeting.asked and "EntryID" not in old.asked  # neither went further than its kind and time
    copies = len(app.drafts)
    it.last_sweep = None
    intake.save_state(conn, intake.FolderState("Inbox"))  # read from the top again: the record stops a second pull
    it.mark_due(NOW)
    run(it)
    assert len(app.drafts) == copies + 1 and captures_of(conn, "<1@example.com>") == 1  # only the captured one copied again


def test_a_discarded_capture_of_the_email_counts_too(env, monkeypatch, data_root, fs):
    conn = env[0]
    from docrepo import edits
    from docrepo import msg as msg_module
    from docrepo.save import CaptureDraft, email_rows, save_capture

    r = save_capture(conn, data_root, fs, Settings(me="P001"), CaptureDraft(types={"note"}, files=email_rows(msg_module.read(msg(1)))), NOW)
    edits.discard_capture(conn, data_root, fs, r.capture_id, "Not work", NOW)
    it = make(env, monkeypatch, mailbox(email(1, 1)))
    assert run(it) == 0 and it.counts["captured already"] == 1


def test_a_refused_copy_is_skipped_and_its_reason_kept(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1), email(2, 2, refuse_copy=com_error()), email(3, 3, data=b"not a .msg at all"))
    it = make(env, monkeypatch, app)
    assert run(it) == 1
    got = {r["entry_id"]: (r["capture"], r["skipped"]) for r in rows(conn)}
    assert got["E2"][0] is None and got["E2"][1].startswith("refused: 0x80004004")
    assert got["E3"] == (None, intake.NOT_READ)
    assert got["E1"][0] is not None
    assert "reading an email's copy: MsgError" in db.get_state(conn, intake.PROBLEM_KEY)  # the last of the two


# ---- what's sure (decision 1195, call 1232) ----
def test_a_conversation_on_one_open_task_is_filed_there_and_marked(env, monkeypatch):
    conn, *_, marked = env
    conversations.record_t_mail(conn, "T000012", "new", OLD, INDEX)
    it = make(env, monkeypatch, mailbox(email(1, 1, REPLY), email(2, 2, OTHER)), outlook_categories=True)
    assert run(it) == 2
    got = {r["entry_id"]: r for r in rows(conn)}
    m = Model(conn)
    assert got["E1"]["filed"] == "T000012" and m.captures[got["E1"]["capture"]].task == "T000012"
    assert got["E2"]["filed"] is None and m.is_unfiled(m.captures[got["E2"]["capture"]])
    assert [[(e.message_id, task) for e, task in batch] for batch in marked] == [[("<1@example.com>", "T000012")]]
    assert it.counts["filed by its conversation"] == 1


def test_an_email_docrepo_knows_nothing_of_is_saved_without_building_the_model(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, "T000012", "new", OLD, INDEX)
    it = make(env, monkeypatch, mailbox(email(1, 1, OTHER), email(2, 2, in_reply_to="<99@example.com>"), email(3, 3, REPLY)))
    built: list[int] = []
    it.model = lambda: (built.append(1), Model(conn))[1]
    assert run(it) == 3
    assert len(built) == 1  # only for the reply in a known conversation
    assert not intake.might_be_filed(conn, outlook_email(OTHER))
    assert intake.might_be_filed(conn, outlook_email(REPLY))


def outlook_email(index: str, **kw):
    from docrepo.save import EmailItem

    return EmailItem("Crane", "Ann Example", "2026-12-10 09:00", "Me", "", conversation_index=index, **kw)


def test_no_category_without_its_setting(env, monkeypatch):
    conn, *_, marked = env
    conversations.record_t_mail(conn, "T000012", "new", OLD, INDEX)
    assert run(make(env, monkeypatch, mailbox(email(1, 1, REPLY)))) == 1
    assert marked == []


@pytest.mark.parametrize("second", ["T000001", "T000005", None])
def test_two_tasks_or_a_closed_or_discarded_one_leave_it_unfiled(env, monkeypatch, second):
    conn = env[0]
    if second == "T000005":  # on a closed task alone
        conversations.record_t_mail(conn, "T000005", "new", OLD, INDEX)
    elif second:  # on two open tasks
        conversations.record_t_mail(conn, "T000012", "new", OLD, INDEX)
        conversations.record_t_mail(conn, second, "new", OLD, INDEX)
    else:  # on an open task, and later on one since discarded
        conversations.record_t_mail(conn, "T000012", "new", OLD, INDEX)
        conversations.record_t_mail(conn, "T000001", "new", OLD, INDEX)
        conn.execute("UPDATE tasks SET discarded = ? WHERE id = 'T000001'", (OLD,))
    assert run(make(env, monkeypatch, mailbox(email(1, 1, REPLY)))) == 1
    assert rows(conn)[0]["filed"] is None


def test_a_closed_task_takes_an_email_sent_on_or_before_the_day_it_closed(env, monkeypatch):
    """Release 5.274 (decision 1347): the intake files onto a closed task by date, the email's own sent time deciding. The
    fan gearbox (T000005) closed on 16 Sep."""
    conn = env[0]
    conversations.record_t_mail(conn, "T000005", "new", OLD, INDEX)

    def dated(n: int, sent: datetime) -> FolderItem:
        data = build(FakeEmail(subject=f"Gearbox {n}", sender="Ann Example", sender_smtp="ann@example.com", recipients=[FakeRecipient()],
                               message_id=f"<{n}@example.com>", conversation_index=bytes.fromhex(REPLY), sent=sent.astimezone()))
        return email(n, n, REPLY, data=data)

    assert run(make(env, monkeypatch, mailbox(dated(1, datetime(2026, 9, 16, 15, 0)), dated(2, datetime(2026, 9, 17, 8, 0))))) == 2
    assert {r["entry_id"]: r["filed"] for r in rows(conn)} == {"E1": "T000005", "E2": None}
    assert Model(conn).task("T000005").state == "Closed"  # filing leaves it closed


def test_a_reply_finds_its_task_by_the_email_it_answers(env, monkeypatch, data_root, fs):
    conn = env[0]
    from docrepo import msg as msg_module
    from docrepo.save import CaptureDraft, email_rows, save_capture

    first = msg_module.read(msg(7, OTHER))
    save_capture(conn, data_root, fs, Settings(me="P001"), CaptureDraft(task="T000012", types={"note"}, files=email_rows(first)), NOW)
    item = FolderItem(NOW - timedelta(hours=1), entry="E8", data=build(FakeEmail(
        subject="Re: crane", sender="Priya Example", sender_smtp="priya@example.com", recipients=[FakeRecipient()],
        message_id="<8@example.com>", in_reply_to="<7@example.com>", conversation_index=bytes.fromhex("01" + "0E" * 5 + "3C" * 16))))
    assert run(make(env, monkeypatch, mailbox(item))) == 1
    assert rows(conn)[0]["filed"] == "T000012"


# ---- a crash (section 6's order) ----
def test_a_crash_between_the_save_and_the_row_leaves_one_capture(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1))
    real = intake._record

    def crash(*args, **kw):
        if kw.get("capture"):
            raise KeyboardInterrupt  # DocRepo stopped just after the save
        return real(*args, **kw)

    monkeypatch.setattr(intake, "_record", crash)
    with pytest.raises(KeyboardInterrupt):
        make(env, monkeypatch, app).slice(10_000)
    assert captures_of(conn, "<1@example.com>") == 1 and rows(conn) == []
    monkeypatch.setattr(intake, "_record", real)
    it = make(env, monkeypatch, app)  # the next start
    assert run(it) == 0 and it.counts["captured already"] == 1
    assert captures_of(conn, "<1@example.com>") == 1


def test_a_save_that_fails_waits_for_the_next_sweep_then_is_skipped(env, monkeypatch):
    conn = env[0]
    from docrepo import save

    def refuse(*args, **kw):
        raise save.SaveError("capture.md couldn't be written", "content")

    monkeypatch.setattr(intake, "save_capture", refuse)
    it = make(env, monkeypatch, mailbox(email(1, 1), email(2, 2)))
    for _ in range(intake.SAVE_TRIES - 1):
        assert it.slice(10_000) == 0 and not it.due  # stopped, the email tried again at the next sweep
        assert rows(conn) == []
        it.mark_due(NOW)
    it.slice(10_000)
    assert [(r["entry_id"], r["skipped"]) for r in rows(conn)][:1] == [("E1", intake.NOT_SAVED)]
    assert "saving an email as a capture: SaveError" in db.get_state(conn, intake.PROBLEM_KEY)


# ---- the watches first (decision 1230, call 1231) ----
def test_an_email_a_t_mail_waits_for_is_left_to_the_watch(env, monkeypatch, data_root, fs):
    conn = env[0]
    opened = (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    t_id = conversations.record_t_mail(conn, "T000012", "reply", opened, REPLY)
    sent = email(1, 1, REPLY, time_field="SentOn")
    earlier = email(2, 5, REPLY, time_field="SentOn")  # sent before the T-mail was opened: not its copy
    inbox_reply = email(3, 0.5, REPLY + "11" * 5)  # in the Inbox: the watch never reads it
    app = mailbox(inbox_reply, sent=[sent, earlier])
    it = make(env, monkeypatch, app)
    assert run(it) == 2
    got = {r["entry_id"]: (r["capture"], r["skipped"]) for r in rows(conn)}
    assert got["E1"] == (None, intake.HELD) and got["E2"][0] and got["E3"][0]
    # The watch saves its copy, as it does now.
    t = next(x for x in Model(conn).t_mails if x.id == t_id)
    from docrepo import msg as msg_module

    copy = msg_module.read(sent.data)
    assert sent_watch.save_sent(conn, data_root, fs, Settings(me="P001"), t, copy, NOW) is not None
    it.mark_due(NOW)
    assert run(it) == 0
    assert app.Session.found == ["E1"]  # found again by its place
    assert {r["entry_id"]: r["skipped"] for r in rows(conn)}["E1"] == intake.CAPTURED
    assert captures_of(conn, "<1@example.com>") == 1


def test_a_held_email_is_pulled_once_nothing_waits(env, monkeypatch):
    conn = env[0]
    opened = (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    t_id = conversations.record_t_mail(conn, "T000012", "reply", opened, REPLY)
    app = mailbox(sent=[email(1, 1, REPLY, time_field="SentOn")])
    it = make(env, monkeypatch, app)
    assert run(it) == 0
    conn.execute("UPDATE t_mails SET opened = ? WHERE id = ?", (OLD, t_id))  # 14 days on, no longer waited for
    it.mark_due(NOW)
    assert run(it) == 1
    assert rows(conn)[0]["filed"] == "T000012"  # its conversation is on the task


def test_a_held_email_gone_from_outlook_is_kept_as_gone(env, monkeypatch):
    conn = env[0]
    opened = (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    t_id = conversations.record_t_mail(conn, "T000012", "reply", opened, REPLY)
    app = mailbox(sent=[email(1, 1, REPLY, time_field="SentOn")])
    it = make(env, monkeypatch, app)
    run(it)
    app.Session.sent.Items.items.clear()  # deleted in Outlook
    conn.execute("UPDATE t_mails SET opened = ? WHERE id = ?", (OLD, t_id))
    it.mark_due(NOW)
    assert run(it) == 0 and rows(conn)[0]["skipped"] == intake.GONE


def test_a_new_t_mail_known_by_its_draft_holds_what_was_sent_lately(env, monkeypatch):
    conn = env[0]
    opened = (NOW - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    t_id = conversations.record_t_mail(conn, "T000012", "new", opened, "", untagged=True)
    sent_watch.keep_draft(conn, t_id, "D1", "STORE1", "Crane booking")
    h = intake.holds(conn, NOW)
    assert h.holds("", NOW - timedelta(minutes=10), NOW)  # still a draft: only what was sent lately could be its copy
    assert not h.holds("", NOW - timedelta(hours=2), NOW)
    assert not h.holds("", NOW - timedelta(hours=4), NOW)


# ---- off, and Outlook closed (decisions 1189 and 1192) ----
def test_off_or_outlook_closed_does_nothing_and_never_starts_outlook(env, monkeypatch):
    conn, root, fs, _ = env

    def never(quiet=False):
        raise AssertionError("Outlook was asked for")

    monkeypatch.setattr(outlook, "connect", never)
    off = intake.Intake(conn, root, fs, Settings(me="P001"), lambda: NOW, lambda: Model(conn))
    assert off.tick() is False and off.slice() == 0 and off.when_idle(60) == 0
    on = intake.Intake(conn, root, fs, Settings(me="P001", email_intake=True), lambda: NOW, lambda: Model(conn))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    assert on.tick() is False and on.slice() == 0
    on.due = True
    assert on.slice() == 0 and not on.due
    assert rows(conn) == [] and conn.execute("SELECT count(*) FROM intake_folders").fetchone()[0] == 0


def test_the_sweep_marks_the_folders_due_every_15_minutes(env, monkeypatch):
    conn, root, fs, _ = env
    clock = [NOW]
    it = intake.Intake(conn, root, fs, Settings(me="P001", email_intake=True), lambda: clock[0], lambda: Model(conn))
    assert it.tick() is True
    it.due = False
    clock[0] = NOW + timedelta(minutes=14)
    assert it.tick() is False
    clock[0] = NOW + timedelta(minutes=15)
    assert it.tick() is True


# ---- what's said (decisions 1197 and 1198) ----
def test_settings_line_report_unfiled_view_and_capture_page(env, monkeypatch, data_root):
    conn = env[0]
    conversations.record_t_mail(conn, "T000012", "new", OLD, INDEX)
    it = make(env, monkeypatch, mailbox(email(1, 1, REPLY), email(2, 2), email(3, 3, refuse_copy=com_error())))
    run(it)
    line = intake.status(conn, it.settings, NOW)
    assert line.startswith("Today: 2 pulled, 1 filed by their conversation. Waiting unfiled: 1. Looking back: done")
    assert "Last problem: 2026-12-10 12:00 · copying an email: 0x80004004" in line
    assert intake.status(conn, Settings(), NOW).startswith("Off.")
    report = intake.report(conn, it.settings, NOW, it)
    assert any(x.startswith("In the record: 2 pulled, 1 of them filed by their conversation; 0 held") and "1 refused" in x for x in report)
    assert any(x.startswith("Since DocRepo started: ") for x in report)
    assert not any("Crane" in x or "example.com" in x for x in report)
    got = {r["entry_id"]: r["capture"] for r in rows(conn)}
    m = Model(conn)
    unfiled = {r.id: r.intake for r in views.unfiled_rows(m, NOW.date())}
    assert unfiled[got["E2"]] is True and not any(v for k, v in unfiled.items() if k != got["E2"])
    page = Pages(m, NOW.date(), lambda cid: read_content(data_root, m.captures[cid]) or "")
    filed = page.capture_page(got["E1"], "")
    assert "From email intake" in filed and "By its conversation, as it was pulled" in filed and "Inbox" in filed
    assert "By its conversation" not in page.capture_page(got["E2"], "") and "From email intake" in page.capture_page(got["E2"], "")


# ---- settings (decision 1197) ----
def test_the_settings_are_kept_only_once_changed_and_checked_when_read(data_root, fs):
    import json

    s = Settings()
    assert (s.email_intake, s.intake_folders, s.intake_days) == (False, [], 90)
    s.save(fs, data_root)
    data = json.loads((data_root / "Config" / "settings.json").read_text(encoding="utf-8"))
    assert not {"email_intake", "intake_folders", "intake_days"} & set(data)
    s.email_intake, s.intake_folders, s.intake_days = True, ["Inbox\\Vendors"], 7
    s.save(fs, data_root)
    assert (Settings.load(data_root).email_intake, Settings.load(data_root).intake_folders, Settings.load(data_root).intake_days) == (
        True, ["Inbox\\Vendors"], 7)
    data = json.loads((data_root / "Config" / "settings.json").read_text(encoding="utf-8"))
    data.update(intake_folders=[" projects / Alpha ", "PROJECTS\\alpha", ""], intake_days=0, email_intake="yes")
    (data_root / "Config" / "settings.json").write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(data_root)
    assert (loaded.email_intake, loaded.intake_folders, loaded.intake_days) == (False, ["projects\\Alpha"], 90)


def test_folders_of_leaves_out_the_two_it_always_reads(data_root):
    s = Settings(intake_folders=["inbox", "Sent Items", "Inbox/Vendors"])
    assert [(f.path, f.label) for f in intake.folders_of(s)] == [("Inbox", "Inbox"), ("Sent Items", "Sent Items"),
                                                                 ("Inbox\\Vendors", "folder 3")]


# ---- schema 34 (decision 1196) ----
def test_schema_33_comes_up_to_34_with_the_intakes_record(tmp_path):
    root = tmp_path / "DocRepoData-v33"
    with zipfile.ZipFile(ROOTS / "v33.zip") as z:
        z.extractall(root)
    conn = db.connect(SafeFS([root]), root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION  # 34, 35 since release 5.270, 36 since release 5.274
        assert [r[1] for r in conn.execute("PRAGMA table_info(intake_emails)")] == [
            "entry_id", "store_id", "folder", "received", "conversation", "capture", "filed", "skipped", "at"]
        assert [r[1] for r in conn.execute("PRAGMA table_info(intake_folders)")] == [
            "path", "newest", "oldest", "fill_top", "fill_at", "error", "error_at"]
        assert conn.execute("SELECT count(*) FROM intake_emails").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM captures").fetchone()[0] == 24  # the data kept
        conn.execute("INSERT INTO intake_folders (path) VALUES ('Inbox\\Vendors')")
        with pytest.raises(sqlite3.IntegrityError):  # a folder's path in any case is the same folder
            conn.execute("INSERT INTO intake_folders (path) VALUES ('inbox\\vendors')")
    finally:
        conn.close()
