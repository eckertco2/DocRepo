"""Replies categorised as they arrive (release 5.251, the design workspace's docs/mods/group-c-2026-12-03-plan.md,
decisions 1139 to 1145), with a made-up Outlook whose default Inbox gains emails: which conversations and emails are
marked, and with which task's name; what the Inbox handler reads; the look back; when the watch joins and lets go; a
category already there; the default Inbox and no other folder; and the report's Replies line. Every email, subject and
ID here is made up."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from docrepo import capacity, conversations, db, msg, outlook, reply_watch
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.outlook import InboxEmail
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, email_rows, save_capture
from inbox_fakes import ALLOWED, InboxApp, InboxMail
from msg_builder import FakeEmail, build

AT = datetime(2026, 10, 8, 9, 0)
SETTINGS = Settings(me="P001")
RIGGING, REACTOR, INSTALLATION = "T000012", "T000001", "T000008"
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
OTHER = bytes.fromhex("11111111222222223333333344444444")
SUBJECT = "RE: Crane quote for the Rigging plan"  # never asked for, so never in a report


def index(guid: bytes = GUID, replies: int = 0) -> str:
    raw = b"\x01" + bytes.fromhex("D9A1B2C3D4") + guid + b"".join(bytes([0x80, 0, 0, 0, n]) for n in range(1, replies + 1))
    return raw.hex().upper()


@pytest.fixture
def env(data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, AT.date(), SETTINGS)
    yield conn, data_root, fs
    conn.close()


def logged(env, task: str = RIGGING, idx: str | None = None, opened: datetime = AT, kind: str = "progress") -> int:
    """A T-mail as Log progress keeps it (kind ``progress``), with its conversation."""
    t = conversations.record_t_mail(env[0], task, kind, opened.strftime("%Y-%m-%d %H:%M:%S"), idx or index())
    assert t is not None
    return t


class FakeOutlook:
    """The parts of ``docrepo.outlook`` the watch uses. ``inbox_mails`` is the default Inbox, as InboxEmail; ``marked`` the
    (EntryID, task) pairs ``mark_filed`` was given."""

    def __init__(self) -> None:
        self.open = True
        self.handler = None
        self.watches = 0
        self.closed = 0
        self.inbox_mails: list[InboxEmail] = []
        self.looked: list[tuple[datetime | None, int]] = []
        self.marked: list[tuple[str, str]] = []
        self.troubles: list[str] = []
        self.fail_watch = False
        self.fail_mark = False
        self.problems: list[str] = []
        self.colours: list[str] = []

    def outlook_window_open(self) -> bool:
        return self.open

    def connect(self):
        return SimpleNamespace(name="Outlook"), "GetActiveObject"

    def watch_inbox(self, app, on_new):
        if self.fail_watch:
            raise OSError("RPC server unavailable 0x800706BA")
        self.handler = on_new
        self.watches += 1
        fake = self

        class Watch:
            def close(self) -> None:  # its events stop
                fake.closed += 1
                fake.handler = None

        return Watch()

    def inbox(self, app):
        return "Inbox"

    def inbox_since(self, folder, since, limit):
        self.looked.append((since, limit))
        found = sorted((e for e in self.inbox_mails if since is None or e.received is None or e.received >= since),
                       key=lambda e: e.received or datetime.min, reverse=True)
        return found[:limit]

    def mark_filed(self, filed, model, colour):
        if self.fail_mark:
            raise OSError("The operation failed. 0x80004005")
        self.colours.append(colour)
        self.marked += [(e.entry_id, task) for e, task in filed]
        assert all(e.subject == "" and e.body == "" for e, _ in filed)  # the watch knows no subject or words
        return len(filed), list(self.troubles)

    def record_problem(self, step, error):
        self.problems.append(step)
        return f"{type(error).__name__}: {error}"

    # what arrives in Outlook
    def arrive(self, idx: str, entry: str, received: datetime) -> InboxEmail:
        email = InboxEmail(idx, received, entry, "STORE1")
        self.inbox_mails.append(email)
        if self.handler is not None:
            self.handler(email)
        return email


def watch(env, out: FakeOutlook, now: datetime = AT + timedelta(hours=1), settings: Settings | None = None):
    conn = env[0]
    clock = {"now": now}
    w = reply_watch.ReplyWatch(conn, settings or Settings(me="P001"), lambda: clock["now"], lambda: Model(conn),
                               lambda work: work(), out=out)
    return w, clock


# ---- which emails, and which task's name (decision 1140) ----
def test_a_reply_in_a_log_progress_conversation_gets_its_tasks_name(env):
    out = FakeOutlook()
    logged(env)
    w, _ = watch(env, out)
    assert w.ensure() and w.watching()
    out.arrive(index(replies=1), "R1", AT + timedelta(minutes=40))
    assert out.marked == [("R1", RIGGING)]
    assert out.colours == ["Teal"]  # Settings' category colour, as a filed email's
    assert db.get_state(env[0], reply_watch.MARKED_KEY) == "2026-10-08 10:00:00"


def test_another_conversation_an_earlier_email_and_a_closed_or_discarded_task_are_left_alone(env):
    conn = env[0]
    out = FakeOutlook()
    logged(env)
    logged(env, REACTOR, index(OTHER))
    w, _ = watch(env, out)
    w.ensure()
    out.arrive(index(bytes(16), 1), "X1", AT + timedelta(minutes=5))  # a conversation no T-mail was sent on
    out.arrive(index(), "X2", AT - timedelta(hours=2))  # the email the owner answered, before the send
    out.arrive(index(), "X3", None)  # Outlook didn't say when: left alone
    assert out.marked == []
    conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-08 09:30:00' WHERE id = ?", (RIGGING,))
    conn.execute("UPDATE tasks SET discarded = '2026-10-08 09:30:00' WHERE id = ?", (REACTOR,))
    conn.commit()
    out.arrive(index(replies=1), "X4", AT + timedelta(minutes=30))
    out.arrive(index(OTHER, 1), "X5", AT + timedelta(minutes=30))
    assert out.marked == []
    conn.execute("UPDATE tasks SET state = 'In progress', closed = NULL WHERE id = ?", (RIGGING,))
    conn.commit()
    out.arrive(index(replies=2), "X6", AT + timedelta(minutes=50))
    assert out.marked == [("X6", RIGGING)]


def test_only_log_progress_conversations_count(env):
    out = FakeOutlook()
    logged(env, kind="new")  # a New T-mail's conversation: not one Log progress sent on
    w, _ = watch(env, out)
    assert not w.ensure() and w.state() == f"no ({reply_watch.NO_CONVERSATION})"
    assert reply_watch.conversations_on(env[0]) == {}


def test_a_conversation_filed_to_another_task_marks_the_next_reply_with_the_new_name(env):
    conn, root, fs = env
    out = FakeOutlook()
    logged(env)
    w, _ = watch(env, out)
    w.ensure()
    out.arrive(index(replies=1), "R1", AT + timedelta(minutes=20))
    # the owner files the conversation's next email on Installation, an hour on
    e = msg.read(build(FakeEmail(subject="RE: Crane quote", conversation_index=bytes.fromhex(index(replies=2)),
                                 message_id="<r2@example.com>", sent=(AT + timedelta(hours=1)).astimezone())))
    saved = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="", task=INSTALLATION, files=email_rows(e)[:1]),
                         AT + timedelta(hours=1))
    assert saved.capture_id
    out.arrive(index(replies=3), "R3", AT + timedelta(hours=2))
    assert out.marked == [("R1", RIGGING), ("R3", INSTALLATION)]


def test_the_first_send_of_a_conversation_is_its_start(env):
    logged(env, opened=AT)
    logged(env, opened=AT + timedelta(days=1))  # Log progress again on the same conversation
    assert reply_watch.conversations_on(env[0]) == {conversations.key(index()): "2026-10-08 09:00:00"}


# ---- the Inbox handler (decision 1141) ----
def test_the_inbox_handler_reads_only_the_kind_the_index_the_time_and_the_place_and_never_raises():
    heard: list[InboxEmail] = []
    handler = type("H", (outlook._InboxHandler,), {"on_new": staticmethod(heard.append)})()
    mail = InboxMail(AT, index(replies=1), "R1")
    handler.OnItemAdd(mail)
    assert heard == [InboxEmail(index(replies=1), AT, "R1", "STORE1")]
    assert set(mail.asked) <= ALLOWED and set(mail.asked) == {"Class", "ConversationIndex", "ReceivedTime", "EntryID", "Parent"}
    meeting = InboxMail(AT, kind=53)  # a meeting request: skipped, nothing more read
    handler.OnItemAdd(meeting)
    assert meeting.asked == ["Class"] and len(heard) == 1
    refused = InboxMail(AT, index(), "R2", refuse=frozenset({"ConversationIndex"}))
    handler.OnItemAdd(refused)  # a refused field is left empty, the email still handed on
    assert heard[-1] == InboxEmail("", AT, "R2", "STORE1")

    def broken(email):
        raise RuntimeError("the app went away")

    loud = type("L", (outlook._InboxHandler,), {"on_new": staticmethod(broken)})()
    loud.OnItemAdd(InboxMail(AT, index(), "R3"))  # never raises into Outlook
    assert outlook.PROBLEMS[-1].step == "reading an email that arrived in the Inbox"


def test_watch_inbox_listens_to_the_default_inboxs_items(monkeypatch):
    import win32com.client

    seen = {}

    def with_events(disp, handler):
        seen["disp"], seen["handler"] = disp, handler
        return "the watch"

    monkeypatch.setattr(win32com.client, "WithEvents", with_events)
    app = InboxApp([])
    heard: list = []
    assert outlook.watch_inbox(app, heard.append) == "the watch"
    assert app.Session.asked == [outlook.OL_FOLDER_INBOX] and seen["disp"] is app.Session.folder.Items
    assert issubclass(seen["handler"], outlook._InboxHandler)
    seen["handler"]().OnItemAdd(InboxMail(AT, index(), "R1"))
    assert [e.entry_id for e in heard] == ["R1"]


# ---- the look back (decision 1142) ----
def test_joining_looks_back_seven_days_at_most_then_from_the_last_look(env):
    conn = env[0]
    out = FakeOutlook()
    logged(env, opened=AT - timedelta(days=10))
    out.inbox_mails = [InboxEmail(index(replies=1), AT - timedelta(days=8), "OLD", "STORE1"),
                       InboxEmail(index(replies=2), AT - timedelta(days=2), "WHILE_CLOSED", "STORE1")]
    w, clock = watch(env, out, now=AT)
    assert w.ensure()
    assert out.looked == [(AT - timedelta(days=7), reply_watch.BACK_LIMIT)] and reply_watch.BACK_LIMIT == 500
    assert out.marked == [("WHILE_CLOSED", RIGGING)]  # the week-old one is left: older than 7 days
    assert db.get_state(conn, reply_watch.LAST_KEY) == "2026-10-08 09:00:00"
    # DocRepo quits, a reply comes, and DocRepo starts again three hours on: the look back starts at the last look
    w.stop("DocRepo quit")
    out.arrive(index(replies=3), "AFTER", AT + timedelta(hours=1))
    w2, _ = watch(env, out, now=AT + timedelta(hours=3))
    out.looked = []
    w2.ensure()
    assert out.looked == [(AT, 500)]
    assert out.marked == [("WHILE_CLOSED", RIGGING), ("AFTER", RIGGING)]


def test_every_15_minutes_it_looks_over_the_last_hour_or_back_to_the_last_look(env):
    out = FakeOutlook()
    logged(env)
    w, clock = watch(env, out)
    w.tick()  # joins, and looks back
    start = clock["now"]
    out.looked = []
    clock["now"] = start + timedelta(minutes=10)
    w.tick()
    assert out.looked == []
    clock["now"] = start + timedelta(minutes=15)
    w.tick()
    assert out.looked == [(clock["now"] - timedelta(hours=1), 500)]
    out.looked = []
    clock["now"] += timedelta(hours=3)  # the computer slept: back to the last look
    w.tick()
    assert out.looked == [(start + timedelta(minutes=15), 500)]


def test_many_emails_at_once_without_an_event_are_found_by_the_recheck(env):
    out = FakeOutlook()
    logged(env)
    w, clock = watch(env, out)
    w.tick()
    for n in range(3):  # Outlook's ItemAdd doesn't fire for a batch
        out.inbox_mails.append(InboxEmail(index(replies=n + 1), clock["now"] + timedelta(minutes=n + 1), f"B{n}", "STORE1"))
    clock["now"] += timedelta(minutes=15)
    w.tick()
    assert sorted(out.marked) == [("B0", RIGGING), ("B1", RIGGING), ("B2", RIGGING)]
    clock["now"] += timedelta(minutes=15)
    w.tick()  # seen again: not asked of Outlook again this run
    assert len(out.marked) == 3


# ---- when it joins, and lets go (decisions 1141 and 1143) ----
def test_nothing_joins_with_the_switch_off_outlook_closed_or_no_conversation(env):
    out = FakeOutlook()
    w, _ = watch(env, out)
    w.tick()
    assert not w.watching() and out.watches == 0 and w.state() == f"no ({reply_watch.NO_CONVERSATION})"
    logged(env)
    out.open = False
    w.tick()
    assert not w.watching() and out.watches == 0 and w.state() == f"no ({reply_watch.CLOSED})"  # never starts Outlook
    off = Settings(me="P001", reply_category=False)
    out.open = True
    w2, _ = watch(env, out, settings=off)
    w2.tick()
    assert not w2.watching() and out.watches == 0 and w2.state() == f"no ({reply_watch.OFF})"
    w.tick()
    assert w.watching() and out.watches == 1


def test_turning_the_switch_off_lets_the_inbox_go_and_outlook_closing_too(env):
    out = FakeOutlook()
    logged(env)
    settings = Settings(me="P001")
    w, _ = watch(env, out, settings=settings)
    w.tick()
    assert w.watching()
    settings.reply_category = False
    w.tick()
    assert not w.watching() and out.closed == 1
    out.arrive(index(replies=1), "R1", AT + timedelta(minutes=30))  # the old handler's email isn't looked at
    assert out.marked == []
    settings.reply_category = True
    w.tick()
    assert w.watching() and out.watches == 2
    out.open = False
    w.tick()
    assert not w.watching() and w.state() == f"no ({reply_watch.CLOSED})"


def test_a_failure_joining_drops_the_watch_and_the_next_tick_tries_again(env):
    out = FakeOutlook()
    logged(env)
    out.fail_watch = True
    w, _ = watch(env, out)
    w.tick()
    assert not w.watching() and w.state() == f"no ({reply_watch.REFUSED})"
    assert out.problems == ["watching the Inbox for replies (ItemAdd)"]
    assert db.get_state(env[0], reply_watch.PROBLEM_KEY) == "2026-10-08 10:00 · watching the Inbox: 0x800706BA"
    out.fail_watch = False
    w.tick()
    assert w.watching()


def test_a_reply_that_wont_mark_is_kept_as_a_phrase_and_a_code_and_tried_again(env):
    out = FakeOutlook()
    logged(env)
    w, clock = watch(env, out)
    w.ensure()
    out.fail_mark = True
    out.arrive(index(replies=1), "R1", AT + timedelta(minutes=30))
    assert out.marked == [] and db.get_state(env[0], reply_watch.PROBLEM_KEY) == "2026-10-08 10:00 · marking a reply: 0x80004005"
    out.fail_mark = False
    clock["now"] += timedelta(minutes=15)
    w.tick()  # the recheck finds it again
    assert out.marked == [("R1", RIGGING)]


# ---- mark_filed, for real: a category already there (decision 1141) ----
class _Item:
    def __init__(self, categories: str) -> None:
        self.Categories = categories  # noqa: N815 - Outlook's name
        self.saves = 0

    def Save(self) -> None:  # noqa: N802
        self.saves += 1


def test_an_email_already_carrying_the_category_isnt_saved_again(env, monkeypatch):
    conn = env[0]
    item = _Item("")
    categories = SimpleNamespace(Count=0, Item=lambda n: None, Add=lambda name, colour: None)
    session = SimpleNamespace(GetItemFromID=lambda entry, store=None: item, Categories=categories)
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (SimpleNamespace(Session=session), "GetActiveObject"))
    monkeypatch.setattr(outlook, "list_separator", lambda: ",")
    monkeypatch.setattr(outlook, "listed", lambda session, name, colour: "")
    logged(env)
    w, clock = watch(env, FakeOutlook())
    w.out = SimpleNamespace(**{name: getattr(w.out, name) for name in ("outlook_window_open", "connect", "watch_inbox", "inbox",
                                                                         "inbox_since", "record_problem")},
                            mark_filed=outlook.mark_filed)
    w.ensure()
    email = InboxEmail(index(replies=1), AT + timedelta(minutes=30), "R1", "STORE1")
    w.look([email])
    assert item.Categories == "Rigging plan" and item.saves == 1
    w.done.clear()  # as after a restart
    w.look([email])
    assert item.Categories == "Rigging plan" and item.saves == 1  # there already: not saved again
    assert Model(conn).tasks[RIGGING].title == "Rigging plan"


# ---- the default Inbox and no other folder (decision 1141) ----
def test_nothing_is_read_from_any_folder_but_the_default_inbox(env):
    out = FakeOutlook()
    logged(env)
    mails = [InboxMail(AT + timedelta(minutes=30), index(replies=1), "R1"), InboxMail(AT - timedelta(days=1), index(OTHER), "O1")]
    app = InboxApp(mails)
    out.connect = lambda: (app, "GetActiveObject")
    out.inbox = outlook.inbox
    out.inbox_since = outlook.inbox_since
    w, _ = watch(env, out)
    assert w.ensure()
    assert app.Session.asked == [outlook.OL_FOLDER_INBOX]  # the fake session fails on any other folder number
    assert all(set(m.asked) <= ALLOWED for m in mails)
    assert out.marked == [("R1", RIGGING)]


# ---- the report (decision 1145) ----
def test_the_replies_line_says_the_switch_the_watch_the_count_and_the_last_mark_and_never_a_subject(env):
    conn = env[0]
    out = FakeOutlook()
    logged(env)
    logged(env, REACTOR, index(OTHER))
    conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-08 09:30:00' WHERE id = ?", (REACTOR,))
    conn.commit()
    out.troubles = ["The category Rigging plan wasn't added to Outlook's list of categories (com_error: 0x80070005 (access denied))."]
    w, _ = watch(env, out)
    w.ensure()
    out.arrive(index(replies=1), "R1", AT + timedelta(minutes=30))
    [line] = w.report()
    assert line.startswith("Replies: the switch on; watching the Inbox: yes; 1 conversation Log progress sent on, on an open task (of 2)")
    assert "last reply marked 2026-10-08 10:00" in line and "last look 2026-10-08 10:00" in line
    assert line.endswith("last problem: 2026-10-08 10:00 · marking a reply: 0x80070005")
    assert "Rigging" not in line and SUBJECT not in line and "Crane" not in line
    [cli] = reply_watch.report(conn, Settings(me="P001", reply_category=False), None)
    assert cli.startswith("Replies: the switch off; watching the Inbox: not known from the command line (the running app watches)")


def test_the_replies_line_with_nothing_yet(env):
    [line] = reply_watch.report(env[0], SETTINGS, "not yet")
    assert line == ("Replies: the switch on; watching the Inbox: not yet; 0 conversations Log progress sent on, on an open task "
                    "(of 0); last look none yet; last reply marked none yet; last problem: none")
