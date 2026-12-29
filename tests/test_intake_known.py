"""Only the email that has a home (release 5.331, the design workspace's ``docs/mods/email-notes-2026-12-29-plan.md``,
decisions 1624 to 1628), without Qt: with only conversations already on a task pulled, an email with a home is filed and
any other is left in Outlook, never copied, its reason kept; a conversation filed later catches up; the choice changed back
and forth loses nothing and captures nothing twice; what's waiting unfiled is left; and what's said. On the intake's
made-up mailbox (``tests/intake_fakes.py``). Every name, subject and address is made up."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from docrepo import conversations, edits, follow, intake, outlook, sent_watch
from docrepo import msg as msg_module
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.save import CaptureDraft, email_rows, save_capture
from intake_fakes import FolderItem, MailFolder, com_error
from msg_builder import FakeEmail, FakeRecipient, build
from test_intake import INDEX, NOW, OLD, OTHER, REPLY, captures_of, email, mailbox, make, msg, rows, run
from test_intake import env as env  # noqa: PLC0414 - the fixture

TASK, SECOND, CLOSED = "T000012", "T000001", "T000005"  # the sample's: two open, and the fan gearbox, closed on 16 Sep


def known(env, monkeypatch, app, **kw) -> intake.Intake:
    return make(env, monkeypatch, app, intake_pulls="known", **kw)


def reasons(conn) -> dict[str, str | None]:
    return {r["entry_id"]: r["skipped"] for r in rows(conn)}


def filed(conn, n: int) -> str | None:
    """The task the email's one capture is on, None when it's unfiled."""
    assert captures_of(conn, f"<{n}@example.com>") == 1
    c = Model(conn).captures[conn.execute("SELECT capture FROM capture_emails WHERE message_id = ?", (f"<{n}@example.com>",)).fetchone()[0]]
    return c.task or c.filed_to


def ticks(it: intake.Intake, minutes: int = 1) -> bool:
    """The app's tick that many minutes on."""
    at = it.now() + timedelta(minutes=minutes)
    it.now = lambda: at
    return it.tick()


def put_on(env, n: int, index: str, task: str, at: datetime = NOW) -> str:
    """An email captured by hand on a task."""
    conn, root, fs, _ = env
    return save_capture(conn, root, fs, Settings(me="P001"), CaptureDraft(task=task, types={"note"}, files=email_rows(msg_module.read(msg(n, index)))),
                        at).capture_id


# ---- what's pulled (decision 1625) ----
def test_an_email_with_a_home_is_filed_and_the_rest_are_never_copied(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    unfiled = len(Model(conn).unfiled_captures())
    app = mailbox(email(1, 1, REPLY), email(2, 2, OTHER), email(3, 3))
    it = known(env, monkeypatch, app)
    assert run(it) == 1 and len(app.drafts) == 1
    assert filed(conn, 1) == TASK
    left = [r for r in rows(conn) if r["entry_id"] != "E1"]
    assert [(r["entry_id"], r["skipped"], r["capture"], r["conversation"], r["received"]) for r in left] == [
        ("E2", "not known", None, conversations.key(OTHER), "2026-12-10 10:00:00"), ("E3", "not known", None, "", "2026-12-10 09:00:00")]
    assert len(Model(conn).unfiled_captures()) == unfiled  # nothing new waits
    assert intake.load_state(conn, "Inbox").oldest == NOW - timedelta(days=90)  # walked past them all the same
    it.mark_due(NOW)
    assert run(it) == 0 and len(app.drafts) == 1  # and not looked at twice


def test_nothing_is_read_from_docs_db_s_model_for_an_unknown_conversation(env, monkeypatch):
    it = known(env, monkeypatch, mailbox(email(1, 1, OTHER), email(2, 2)))
    it.model = lambda: pytest.fail("the model was built")
    assert run(it) == 0


@pytest.mark.parametrize("second, words", [(SECOND, "on more than one task"), (None, "its task closed before it came")])
def test_two_tasks_or_one_closed_before_leave_it_and_say_which(env, monkeypatch, second, words):
    conn = env[0]
    if second:
        conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    conversations.record_t_mail(conn, second or CLOSED, "new", OLD, INDEX)
    app = mailbox(email(1, 1, REPLY))
    assert run(known(env, monkeypatch, app)) == 0
    assert reasons(conn) == {"E1": words} and app.drafts == []


def test_a_closed_task_takes_an_email_received_by_the_day_it_closed(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, CLOSED, "new", OLD, INDEX)
    at = datetime(2026, 9, 16, 15, 0)
    data = build(FakeEmail(subject="Gearbox", sender="Ann Example", sender_smtp="ann@example.com", recipients=[FakeRecipient()],
                           message_id="<1@example.com>", conversation_index=bytes.fromhex(REPLY), sent=at.astimezone()))
    assert run(known(env, monkeypatch, mailbox(FolderItem(at, entry="E1", index=REPLY, data=data)))) == 1
    assert filed(conn, 1) == CLOSED


def test_an_email_of_a_discarded_task_s_conversation_is_not_known(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    conn.execute("UPDATE tasks SET discarded = ? WHERE id = ?", (OLD, TASK))
    assert run(known(env, monkeypatch, mailbox(email(1, 1, REPLY)))) == 0 and reasons(conn) == {"E1": "not known"}


def test_a_crash_between_the_save_and_the_row_leaves_one_capture(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    app, real = mailbox(email(1, 1, REPLY), email(2, 2, OTHER)), intake._record

    def crash(*args, **kw):
        if kw.get("capture"):
            raise KeyboardInterrupt
        return real(*args, **kw)

    monkeypatch.setattr(intake, "_record", crash)
    with pytest.raises(KeyboardInterrupt):
        known(env, monkeypatch, app).slice(10_000)
    monkeypatch.setattr(intake, "_record", real)
    it = known(env, monkeypatch, app)
    assert run(it) == 0 and filed(conn, 1) == TASK and reasons(conn) == {"E2": "not known"}


# ---- the watches first ----
def test_a_held_email_is_still_left_to_its_watch(env, monkeypatch, data_root, fs):
    conn = env[0]
    t_id = conversations.record_t_mail(conn, TASK, "reply", (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"), REPLY)
    sent = email(1, 1, REPLY, time_field="SentOn")
    it = known(env, monkeypatch, mailbox(sent=[sent]))
    assert run(it) == 0 and reasons(conn) == {"E1": intake.HELD}
    t = next(x for x in Model(conn).t_mails if x.id == t_id)
    sent_watch.save_sent(conn, data_root, fs, Settings(me="P001"), t, msg_module.read(sent.data), NOW)
    it.mark_due(NOW)
    assert run(it) == 0 and reasons(conn) == {"E1": intake.CAPTURED} and filed(conn, 1) == TASK


def test_a_held_email_nothing_waits_for_goes_by_the_choice(env, monkeypatch):
    conn = env[0]
    t_id = conversations.record_t_mail(conn, TASK, "reply", (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"), REPLY)
    app = mailbox(sent=[email(1, 1, REPLY, time_field="SentOn")])
    it = known(env, monkeypatch, app)
    run(it)
    conn.execute("DELETE FROM t_mails WHERE id = ?", (t_id,))
    it.mark_due(NOW)
    assert run(it) == 0 and reasons(conn) == {"E1": "not known"} and app.drafts == []


def test_an_email_left_that_a_watch_waits_for_since_is_held(env, monkeypatch):
    conn = env[0]
    it = known(env, monkeypatch, mailbox(sent=[email(1, 1, REPLY, time_field="SentOn")]))
    run(it)
    conversations.record_t_mail(conn, TASK, "reply", (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"), REPLY)
    assert ticks(it) and run(it) == 0 and reasons(conn) == {"E1": intake.HELD}


# ---- catching up (decision 1626) ----
def test_a_conversation_filed_later_is_pulled_at_the_next_minute(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1, REPLY), email(2, 2, OTHER), email(3, 30, REPLY + "11" * 5))
    it = known(env, monkeypatch, app)
    assert run(it) == 0
    assert not ticks(it)  # nothing filed: nothing due before the next sweep
    put_on(env, 9, INDEX, TASK)
    assert ticks(it) and run(it) == 2
    assert filed(conn, 1) == filed(conn, 3) == TASK and app.Session.found == ["E1", "E3"]  # newest first, by their place
    assert reasons(conn) == {"E1": None, "E2": "not known", "E3": None}
    assert ticks(it) and run(it) == 0  # its own filings changed the measure: looked at once more
    assert not ticks(it) and it.counts["caught up"] == 2


def test_nothing_is_looked_at_while_the_filings_are_the_same(env, monkeypatch):
    it = known(env, monkeypatch, mailbox(email(1, 1, REPLY)))
    run(it)
    monkeypatch.setattr(it, "_look", lambda *a: pytest.fail("looked at with nothing changed"))
    assert not ticks(it)
    assert ticks(it, 15) and run(it) == 0  # nor at the next sweep


def test_catching_up_keeps_to_the_slices(env, monkeypatch):
    from test_intake import Clock

    clock = Clock()
    app = mailbox(*(email(n, n, INDEX + f"{n:02X}" * 5) for n in range(1, 4)))
    it = known(env, monkeypatch, app, clock=clock, per_copy=0.4)
    assert run(it) == 0
    put_on(env, 9, INDEX, TASK)
    ticks(it)
    assert it.when_idle(3.0) == 0 and app.drafts == []
    assert [it.slice(300) for _ in range(3)] == [1, 1, 1]  # an email a slice


def test_a_conversation_whose_task_is_undone_before_its_turn_is_left(env, monkeypatch):
    conn, root, fs, _ = env
    app = mailbox(email(1, 1, REPLY), email(2, 2, REPLY + "11" * 5))
    it = known(env, monkeypatch, app, per_copy=0.4)
    run(it)
    c = put_on(env, 9, INDEX, TASK)
    ticks(it)
    assert it.slice(300) == 1 and it.queue  # the second waits its turn
    for capture in (c, conn.execute("SELECT capture FROM intake_emails WHERE entry_id = 'E1'").fetchone()[0]):
        edits.discard_capture(conn, root, fs, capture, "Not work", NOW)
    assert run(it, 300) == 0 and reasons(conn)["E2"] == "not known"


def test_the_reason_follows_the_filings(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    conversations.record_t_mail(conn, SECOND, "new", OLD, INDEX)
    it = known(env, monkeypatch, mailbox(email(1, 1, REPLY)))
    run(it)
    assert reasons(conn) == {"E1": "on more than one task"}
    conn.execute("DELETE FROM t_mails")
    assert ticks(it) and run(it) == 0 and reasons(conn) == {"E1": "not known"}


def test_a_filing_made_while_docrepo_was_closed_is_caught_at_its_next_start(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1, REPLY))
    run(known(env, monkeypatch, app))
    put_on(env, 9, INDEX, TASK)
    assert run(known(env, monkeypatch, app)) == 1 and filed(conn, 1) == TASK


def test_one_gone_or_moved_is_marked_and_not_tried_again(env, monkeypatch):
    conn = env[0]
    aside = MailFolder("Private")
    app = mailbox(email(1, 1, REPLY), email(2, 2, REPLY + "11" * 5), email(3, 3, REPLY + "22" * 5), others=[aside])
    it = known(env, monkeypatch, app)
    run(it)
    items = app.Session.inbox.Items.items
    aside.Items.items.append(items.pop(1))  # moved to a folder DocRepo doesn't read, its place kept
    items.pop(0)  # deleted
    put_on(env, 9, INDEX, TASK)
    assert ticks(it) and run(it) == 1
    assert reasons(conn) == {"E1": intake.GONE, "E2": intake.GONE, "E3": None} and len(app.drafts) == 1
    put_on(env, 10, INDEX, TASK, NOW + timedelta(minutes=5))
    looked = len(app.Session.found)
    assert ticks(it) and run(it) == 0 and len(app.Session.found) == looked


def test_one_outlook_refuses_waits_for_the_next_sweep_and_isnt_tried_for_ever(env, monkeypatch):
    conn = env[0]
    app = mailbox(email(1, 1, REPLY), email(2, 2, REPLY + "11" * 5))
    it = known(env, monkeypatch, app)
    run(it)
    put_on(env, 9, INDEX, TASK)
    real = outlook.item_at
    tried: list[str] = []

    def refuse(a, entry, store):
        tried.append(entry)
        if entry == "E1":
            raise com_error()
        return real(a, entry, store)

    monkeypatch.setattr(outlook, "item_at", refuse)
    assert ticks(it) and run(it) == 0
    assert not ticks(it) and tried == ["E1"]  # not each minute
    for _ in range(3):
        ticks(it, 15)
        run(it)
    assert tried == ["E1", "E1", "E1", "E2"]
    assert reasons(conn)["E1"].startswith("refused: 0x80004004") and filed(conn, 2) == TASK


def test_only_within_the_look_back_and_the_folders_listed(env, monkeypatch):
    conn = env[0]
    alpha = MailFolder("Alpha", [email(5, 2, REPLY)])
    app = mailbox(email(1, 24 * 10, REPLY + "11" * 5), others=[alpha])
    it = known(env, monkeypatch, app, intake_folders=["Alpha"])
    run(it)
    it.settings.intake_folders, it.settings.intake_days = [], 7
    put_on(env, 9, INDEX, TASK)
    it.mark_due(NOW)
    assert run(it) == 0 and app.Session.found == []
    it.settings.intake_days = 90  # raised again: looked at again, with nothing new filed
    it.mark_due(NOW)
    assert run(it) == 1 and filed(conn, 1) == TASK
    it.settings.intake_folders = ["alpha"]
    it.mark_due(NOW)
    assert run(it) == 1 and filed(conn, 5) == TASK


OUT = -2147221227  # 0x80040115, MAPI_E_NETWORK_ERROR: Outlook has lost its server


def test_outlook_being_down_counts_against_no_email(env, monkeypatch):
    conn = env[0]
    it = known(env, monkeypatch, mailbox(email(1, 1, REPLY), email(2, 2, REPLY + "11" * 5)))
    run(it)
    put_on(env, 9, INDEX, TASK)

    def down(*a, **k):
        raise com_error(OUT)

    with monkeypatch.context() as m:
        m.setattr(outlook, "item_at", down)
        m.setattr(outlook, "items_before", down)
        for n in range(6):
            ticks(it, 15 if n else 1)
            run(it)
    assert reasons(conn) == {"E1": "not known", "E2": "not known"} and it.failures["E1"] == 1  # the one it met it with
    ticks(it, 15)
    assert run(it) == 2 and filed(conn, 1) == filed(conn, 2) == TASK


def test_one_email_s_own_fault_never_holds_up_the_others(env, monkeypatch):
    conn = env[0]
    it = known(env, monkeypatch, mailbox(email(1, 1, REPLY), email(2, 2, REPLY + "11" * 5), email(3, 24 * 20, OTHER)), intake_days=7)
    run(it)
    put_on(env, 9, INDEX, TASK)
    it.settings.intake_days = 90
    real = it._pull

    def bad(app, folder, fe, *a):
        if fe.entry_id == "E1":
            raise KeyError("a fault nobody expected")
        return real(app, folder, fe, *a)

    monkeypatch.setattr(it, "_pull", bad)
    ticks(it, 15)
    assert run(it) == 1 and reasons(conn) == {"E1": "not known", "E2": None, "E3": "not known"}  # the back-log too
    assert it.failures["E1"] == 1
    ticks(it, 15)
    run(it)
    ticks(it, 15)
    run(it)
    assert reasons(conn)["E1"] == intake.NOT_SAVED and it.queue == []


@pytest.mark.parametrize("pulls", ["every", "known"])
def test_a_folder_renamed_takes_its_emails_along(env, monkeypatch, pulls):
    conn = env[0]
    vendors = MailFolder("Vendors", [email(5, 2, REPLY), email(6, 3, OTHER)])
    it = known(env, monkeypatch, mailbox(others=[vendors]), intake_folders=["Vendors"])
    run(it)
    vendors.Name, it.settings.intake_folders, it.settings.intake_pulls = "Suppliers", ["Suppliers"], pulls
    put_on(env, 9, INDEX, TASK)
    it.mark_due(NOW)
    assert run(it) == (2 if pulls == "every" else 1) and filed(conn, 5) == TASK
    assert {r["folder"] for r in rows(conn)} == {"Suppliers"}
    assert reasons(conn)["E6"] == (None if pulls == "every" else "not known")


def test_one_gone_is_pulled_once_its_new_folder_is_listed(env, monkeypatch):
    conn = env[0]
    moved = email(5, 2, REPLY)
    vendors = MailFolder("Vendors")
    app = mailbox(moved, others=[vendors])
    it = known(env, monkeypatch, app)
    run(it)
    app.Session.inbox.Items.items.remove(moved)
    vendors.Items.items.append(moved)
    put_on(env, 9, INDEX, TASK)
    ticks(it)
    assert run(it) == 0 and reasons(conn) == {"E5": intake.GONE}
    it.settings.intake_folders = ["Vendors"]
    it.mark_due(NOW)
    assert run(it) == 1 and filed(conn, 5) == TASK


def test_a_conversation_s_home_is_worked_out_once_a_day_of_it(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    conversations.record_t_mail(conn, SECOND, "new", OLD, INDEX)
    it = known(env, monkeypatch, mailbox(*(email(n, n, REPLY) for n in range(1, 9)), email(9, 30, REPLY)))
    run(it)
    asked, real = [], follow.home
    monkeypatch.setattr(follow, "home", lambda m, e: asked.append(e.sent) or real(m, e))
    it._look()
    assert len(asked) == 2 and it.queue == []


# ---- the choice changed (decisions 1624, 1626 and 1627) ----
def test_back_and_forth_loses_nothing_and_captures_nothing_twice(env, monkeypatch):
    conn = env[0]
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    app = mailbox(email(1, 1, REPLY), email(2, 2, OTHER), email(3, 3), email(4, 40, OTHER + "11" * 5))
    it = make(env, monkeypatch, app, per_copy=0.4)
    assert it.slice(300) == 1 and it.slice(300) == 1  # every email: E1 filed, E2 unfiled, then the choice changes midway
    it.settings.intake_pulls = "known"
    it.mark_due(NOW)
    assert run(it, 300) == 0 and filed(conn, 2) is None  # what waits is left as it is
    assert reasons(conn) == {"E1": None, "E2": None, "E3": "not known", "E4": "not known"}
    it.settings.intake_pulls = "every"
    it.mark_due(NOW)
    assert it.slice(300) == 1  # E3, then back again with E4 still to go
    it.settings.intake_pulls = "known"
    it.mark_due(NOW)
    assert run(it, 300) == 0 and it.queue == [] and reasons(conn)["E4"] == "not known"
    it.settings.intake_pulls = "every"
    it.mark_due(NOW)
    assert run(it, 300) == 1
    assert [filed(conn, n) for n in (1, 2, 3, 4)] == [TASK, None, None, None]
    it.mark_due(NOW)
    assert run(it) == 0 and len(app.drafts) == 4


def test_one_captured_by_hand_meanwhile_isnt_captured_again(env, monkeypatch):
    conn = env[0]
    it = known(env, monkeypatch, mailbox(email(1, 1, REPLY)))
    run(it)
    put_on(env, 1, REPLY, TASK)
    assert ticks(it) and run(it) == 0 and filed(conn, 1) == TASK and reasons(conn) == {"E1": intake.CAPTURED}


def test_an_email_waiting_unfiled_still_follows_its_conversation(env, monkeypatch):
    conn = env[0]
    run(make(env, monkeypatch, mailbox(email(1, 1, REPLY))))  # pulled, every email, unfiled
    assert filed(conn, 1) is None
    put_on(env, 9, INDEX, TASK)
    assert run(known(env, monkeypatch, mailbox(email(1, 1, REPLY)))) == 0
    assert [f.task for f in follow.followers(Model(conn), conn)] == [TASK]


# ---- what's said (decision 1628) ----
def test_the_line_the_list_and_the_report(env, monkeypatch):
    conn, root, fs, _ = env
    s = Settings(me="P001", email_intake=True, intake_pulls="known")
    assert str(intake.by_itself_words(conn, s, NOW)) == (
        "Filed by themselves: 0 today, 0 in the last 7 days. Left in Outlook: none. Last looked: not yet.")
    run(make(env, monkeypatch, mailbox(email(7, 2, OTHER))))  # waits unfiled, then a sweep files it
    put_on(env, 8, OTHER, SECOND)
    (f,) = follow.followers(Model(conn), conn)
    follow.file_one(conn, root, fs, f, NOW - timedelta(days=6))
    conversations.record_t_mail(conn, TASK, "new", OLD, INDEX)
    third = "01" + "0D" * 5 + "9C" * 16
    conversations.record_t_mail(conn, TASK, "new", OLD, third)
    conversations.record_t_mail(conn, SECOND, "new", OLD, third)
    it = known(env, monkeypatch, mailbox(email(1, 0.5, REPLY), email(2, 0.25), email(3, 0.2, third)))
    run(it)
    words = intake.by_itself_words(conn, it.settings, NOW)
    assert str(words) == ("Filed by themselves: 1 today, 2 in the last 7 days. Left in Outlook: 1, as its conversation isn't on a task, "
                          "and 1 on more than one task. Last looked: 12:00.") and words.count == "2 in the last 7 days"
    assert "Left" not in str(intake.by_itself_words(conn, s.__class__(me="P001", email_intake=True), NOW))
    got = follow.by_itself(conn, intake.by_itself_since(NOW))
    assert [(x.task, x.sweep is not None) for x in got] == [(TASK, False), (SECOND, True)]
    assert follow.count_by_itself(conn, "2026-12-10", intake.by_itself_since(NOW + timedelta(days=1))) == (1, 1)  # a week and a day on
    report = intake.report(conn, it.settings, NOW, it)
    assert report[0].startswith("The switch: on, only conversations already on a task; look back 90 days")
    assert "Left in Outlook, by their conversation: 1 not known; 1 on more than one task; 0 its task closed before it came" in report
    assert "Filed by themselves, still there: 1 today, 2 in the last 7 days; last looked: 2026-12-10 12:00" in report
    assert not any("Crane" in x or "example.com" in x for x in report)
    follow.undo_sweep(conn, root, fs, got[1].sweep, NOW, got[1].capture)
    assert [x.capture for x in follow.by_itself(conn, intake.by_itself_since(NOW))] == [got[0].capture]


def test_undo_of_one_leaves_the_rest_of_its_sweep(env, monkeypatch):
    conn, root, fs, _ = env
    run(make(env, monkeypatch, mailbox(email(1, 2, OTHER), email(2, 3, OTHER + "11" * 5))))
    put_on(env, 8, OTHER, TASK)
    found = follow.followers(Model(conn), conn)
    for f in found:
        follow.file_one(conn, root, fs, f, NOW)
    first, second = follow.by_itself(conn, "2026-12-01")
    assert "Undid 1" in follow.undo_sweep(conn, root, fs, first.sweep, NOW, first.capture).message
    assert [x.capture for x in follow.by_itself(conn, "2026-12-01")] == [second.capture]


def test_last_looked_is_a_sweep_that_read_every_folder(env, monkeypatch):
    conn = env[0]
    it = known(env, monkeypatch, mailbox(email(1, 1)), intake_folders=["Nowhere"])
    run(it)

    def said() -> str:
        return str(intake.by_itself_words(conn, it.settings, it.now())).partition("Last looked: ")[2]

    assert said() == "not yet, as 1 folder couldn't be read."
    it.settings.intake_folders = []
    it.mark_due(NOW)
    run(it)
    assert said() == "12:00."
    put_on(env, 9, INDEX, TASK)
    assert ticks(it, 5) and run(it) == 0 and said() == "12:00."  # catching up between sweeps reads no folder
    ticks(it, 10)
    run(it)
    assert said() == "12:15."


def test_what_s_left_counts_only_what_could_still_be_pulled(env, monkeypatch):
    conn = env[0]
    it = known(env, monkeypatch, mailbox(email(1, 24 * 10), others=[MailFolder("Vendors", [email(5, 2, OTHER)])]), intake_folders=["Vendors"])
    run(it)
    assert intake.left_words(conn, it.settings, NOW).startswith("Left in Outlook: 2,")
    it.settings.intake_folders = []
    assert intake.left_words(conn, it.settings, NOW).startswith("Left in Outlook: 1,")
    it.settings.intake_days = 7
    assert intake.left_words(conn, it.settings, NOW) == "Left in Outlook: none."
    assert "Left in Outlook, by their conversation: 0 not known; 0 on more than one task; 0 its task closed before it came" in intake.report(
        conn, it.settings, NOW)


# ---- the setting (decision 1624) ----
def test_every_email_until_it_is_picked(data_root, fs):
    file = data_root / "Config" / "settings.json"
    s = Settings(email_intake=True)
    assert s.intake_pulls == "every"
    s.save(fs, data_root)
    assert "intake_pulls" not in json.loads(file.read_text(encoding="utf-8"))
    s.intake_pulls = "known"
    s.save(fs, data_root)
    assert Settings.load(data_root).intake_pulls == "known"
    file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "intake_pulls": "some"}), encoding="utf-8")
    assert Settings.load(data_root).intake_pulls == "every"
