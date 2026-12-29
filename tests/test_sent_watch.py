"""T-mails captured when they're sent (the knowledge base's stage K8, release C, as release 5.123; KB decisions 42 to 45),
with a fake Outlook whose Sent Items gains emails; and, since release 5.141, a new T-mail Outlook wouldn't let DocRepo tag,
known by its draft (the design workspace's docs/mods/email-progress-plan.md, decision 582). Every email and ID here is
made up."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from docrepo import ask_update, capacity, conversations, db, detail, diagnose, msg, progress, reply_watch, sent_watch, waits
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.outlook import DraftState, OutlookError, SendSeen, SentCopy
from docrepo.sample import load_sample
from msg_builder import FakeEmail, build

AT = datetime(2026, 10, 8, 9, 0)
SETTINGS = Settings(me="P001")
RIGGING, REACTOR = "T000012", "T000001"
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
OTHER = bytes.fromhex("11111111222222223333333344444444")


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


class FakeOutlook:
    """The parts of ``docrepo.outlook`` the watcher uses. ``sent`` is Sent Items, newest last; ``copied`` the emails it
    was asked to open."""

    def __init__(self) -> None:
        self.open = True
        self.sent: list[tuple[SentCopy, str]] = []  # (the copy, its subject)
        self.copied: list[str] = []
        self.handler = None
        self.send_handler = None
        self.drafts: dict[str, DraftState] = {}  # a new T-mail's draft, by its EntryID (release 5.141)
        self.looked: list[str] = []  # the drafts looked at
        self.still_drafts: set[str] = set()  # EntryIDs still in the Drafts folder (release 5.325)
        self.drafts_refuse = False
        self.no_send_event = False
        self.marked = 0
        self.mark_problems: list[str] = []  # what mark_filed says it couldn't do (release 5.237)
        self.fail_copy = ""  # copy_sent raises OutlookError with these words (release 5.237)
        self.fail_sweep = False
        self.problems: list[str] = []

    def outlook_window_open(self) -> bool:
        return self.open

    def connect(self):
        return SimpleNamespace(name="Outlook"), "GetActiveObject"

    def watch_sent(self, app, on_sent):
        self.handler = on_sent
        return object()

    def watch_send(self, app, on_send):
        if self.no_send_event:
            raise OSError("no events")
        self.send_handler = on_send
        return object()

    def draft_state(self, app, entry_id, store_id):
        self.looked.append(entry_id)
        return self.drafts.get(entry_id, DraftState(True))

    def in_drafts(self, app, entry_id, store_id):
        if self.drafts_refuse:
            raise OSError("RPC server unavailable")
        return entry_id in self.still_drafts

    def sent_items(self, app):
        return "Sent Items"

    def sent_since(self, folder, since, limit):
        if self.fail_sweep:
            raise OSError("RPC server unavailable")
        return [c for c, _ in reversed(self.sent)][:limit]

    def copy_path(self, fs, root):
        return None

    def copy_sent(self, app, copy, scratch):
        if self.fail_copy:
            raise OutlookError(self.fail_copy)
        self.copied.append(copy.entry_id)
        subject = next(s for c, s in self.sent if c.entry_id == copy.entry_id)
        e = msg.read(build(FakeEmail(subject=subject, conversation_index=bytes.fromhex(copy.index), message_id=f"<{copy.entry_id}@example.com>",
                                     sent=AT.astimezone())))
        e.entry_id, e.store_id = copy.entry_id, copy.store_id
        return e

    def mark_filed(self, filed, model, colour):
        if self.mark_problems:
            return 0, list(self.mark_problems)
        self.marked += len(filed)
        return len(filed), []

    def record_problem(self, step, error):
        self.problems.append(step)
        return f"{type(error).__name__}"

    # what the owner does in Outlook
    def send(self, idx: str, subject: str, entry: str, sent: datetime = AT) -> SentCopy:
        copy = SentCopy(idx, entry, "S1", subject, sent)
        self.sent.append((copy, subject))
        if self.handler is not None:
            self.handler(copy)
        return copy


def watcher(env, out: FakeOutlook, now: datetime = AT, told: list | None = None, settings: Settings = SETTINGS, late: list | None = None):
    conn, root, fs = env
    clock = {"now": now}
    told = told if told is not None else []
    w = sent_watch.Watcher(conn, root, fs, settings, lambda: clock["now"], told.append, lambda work: work(), out=out,
                           told_late=(lambda title, words: late.append((title, words))) if late is not None else None)
    return w, clock, told


def open_t_mail(env, task: str = RIGGING, idx: str | None = None, opened: datetime = AT, kind: str = "new") -> int:
    conn = env[0]
    t = conversations.record_t_mail(conn, task, kind, opened.strftime("%Y-%m-%d %H:%M:%S"), idx or index())
    assert t is not None
    return t


def test_a_sent_t_mail_becomes_one_capture_on_its_task(env):
    conn = env[0]
    out = FakeOutlook()
    tid = open_t_mail(env)
    w, _, told = watcher(env, out)
    assert w.ensure() and w.watching()
    out.send(index(), "Seal delivery", "E1")
    assert len(told) == 1 and told[0].task == RIGGING
    m = Model(conn)
    c = m.captures[told[0].capture]
    assert RIGGING in m.capture_tasks(c) and c.emails and c.emails[0].subject == "Seal delivery"
    assert next(t for t in m.t_mails if t.id == tid).capture == c.id
    assert "Seal delivery" in sent_watch.notice(m, told[0]) and c.id in sent_watch.notice(m, told[0])
    # the sweep, and the event again, see it once more: still one capture
    w.sweep()
    out.handler(out.sent[0][0])
    assert len(told) == 1 and out.copied == ["E1"]
    assert sent_watch.waiting(Model(conn), AT) == []


def test_an_email_that_matches_nothing_is_never_opened(env):
    out = FakeOutlook()
    open_t_mail(env)
    w, _, told = watcher(env, out)
    w.ensure()
    out.send(index(OTHER), "Another conversation", "E2")
    out.send(index(replies=1), "A reply in the same conversation", "E3")  # same key, longer index: not the T-mail itself
    assert told == [] and out.copied == []


def test_a_reply_t_mail_is_matched_by_its_whole_index(env):
    out = FakeOutlook()
    open_t_mail(env, REACTOR, index(OTHER, 2), kind="reply")
    w, _, told = watcher(env, out)
    w.ensure()
    out.send(index(OTHER, 1), "Earlier email", "E4")
    out.send(index(OTHER, 2), "RE: Pump trial", "E5")
    assert [t.task for t in told] == [REACTOR] and out.copied == ["E5"]


def test_the_sweep_finds_a_t_mail_sent_while_docrepo_wasnt_watching(env):
    out = FakeOutlook()
    open_t_mail(env)
    out.send(index(), "Sent while DocRepo was closed", "E6")  # no watch yet: nothing hears it
    w, _, told = watcher(env, out)
    w.tick()  # start-up: joins Outlook and sweeps
    assert len(told) == 1 and w.last_found == 1 and w.last_sweep == AT


def test_outlook_is_left_alone_when_no_t_mail_waits_or_it_is_closed(env):
    out = FakeOutlook()
    w, _, _ = watcher(env, out)
    w.tick()
    assert not w.watching() and out.handler is None
    open_t_mail(env)
    out.open = False
    w.tick()
    assert not w.watching()  # Outlook's window is closed: never started by DocRepo
    out.open = True
    w.tick()
    assert w.watching()


def test_a_t_mail_is_waited_for_14_days(env):
    out = FakeOutlook()
    open_t_mail(env, opened=AT - timedelta(days=15))
    w, _, told = watcher(env, out)
    assert sent_watch.waiting(Model(env[0]), AT) == []
    out.send(index(), "Too late", "E7")
    w.tick()
    assert told == [] and not w.watching()
    open_t_mail(env, idx=index(OTHER), opened=AT - timedelta(days=13))
    assert len(sent_watch.waiting(Model(env[0]), AT)) == 1


def test_a_sweep_that_fails_drops_the_watch_and_joins_again_later(env):
    out = FakeOutlook()
    open_t_mail(env)
    w, clock, told = watcher(env, out)
    w.ensure()
    out.fail_sweep = True
    clock["now"] = AT + timedelta(minutes=6)
    w.tick()
    assert not w.watching() and out.problems
    out.fail_sweep = False
    out.sent.append((SentCopy(index(), "E8", "S1"), "Sent while Outlook restarted"))
    clock["now"] = AT + timedelta(minutes=7)
    w.tick()
    assert w.watching() and len(told) == 1


def test_the_sweep_runs_every_5_minutes_while_a_t_mail_waits(env):
    out = FakeOutlook()
    open_t_mail(env)
    w, clock, _ = watcher(env, out)
    w.tick()
    first = w.last_sweep
    clock["now"] = AT + timedelta(minutes=3)
    w.tick()
    assert w.last_sweep == first
    clock["now"] = AT + timedelta(minutes=5)
    w.tick()
    assert w.last_sweep == AT + timedelta(minutes=5)


def test_mark_filed_emails_marks_the_sent_copy(env):
    out = FakeOutlook()
    open_t_mail(env)
    w, _, told = watcher(env, out, settings=Settings(me="P001", outlook_categories=True))
    w.ensure()
    out.send(index(), "Seal delivery", "E9")
    assert len(told) == 1 and out.marked == 1


def test_a_discarded_task_has_no_waiting_t_mail(env):
    conn = env[0]
    open_t_mail(env)
    with db.transaction(conn):
        conn.execute("UPDATE tasks SET discarded = ? WHERE id = ?", (AT.strftime("%Y-%m-%d %H:%M:%S"), RIGGING))
    assert sent_watch.waiting(Model(conn), AT) == []


# ---- outlook.py's side, with fake COM objects ----
class _Item:
    Class = 43

    def __init__(self, idx: str, entry: str, sent: datetime) -> None:
        self.ConversationIndex, self.EntryID, self.SentOn = idx, entry, sent
        self.Parent = SimpleNamespace(StoreID="S1")

    @property
    def Body(self):  # noqa: N802 - Outlook's name
        raise AssertionError("the sweep must not read an email's body")


class _Items:
    def __init__(self, items: list[_Item]) -> None:
        self.items, self.at = items, 0
        self.sorted = None

    def Sort(self, field, descending):  # noqa: N802
        self.sorted = (field, descending)
        self.items.sort(key=lambda i: i.SentOn, reverse=descending)

    def GetFirst(self):  # noqa: N802
        self.at = 0
        return self.GetNext()

    def GetNext(self):  # noqa: N802
        if self.at >= len(self.items):
            return None
        self.at += 1
        return self.items[self.at - 1]


def test_sent_since_reads_only_the_index_and_place_of_recent_emails():
    from docrepo import outlook

    items = _Items([_Item(index(), "E1", AT + timedelta(minutes=2)), _Item(index(OTHER), "E2", AT - timedelta(days=2)),
                    _Item(index(replies=1), "E3", AT + timedelta(minutes=1))])
    found = outlook.sent_since(SimpleNamespace(Items=items), AT, 400)
    assert items.sorted == ("[SentOn]", True)
    assert [c.entry_id for c in found] == ["E1", "E3"] and (found[0].index, found[0].entry_id, found[0].store_id) == (index(), "E1", "S1")  # E2 is older: the walk stops
    assert len(outlook.sent_since(SimpleNamespace(Items=_Items([_Item(index(), f"E{n}", AT) for n in range(9)])), AT, 4)) == 4


def test_the_event_handler_only_hands_on_the_index_and_place():
    from docrepo import outlook

    heard: list = []
    handler = type("H", (outlook._SentHandler,), {"on_sent": staticmethod(heard.append)})()
    handler.OnItemAdd(_Item(index(), "E1", AT))
    handler.OnItemAdd(SimpleNamespace(Class=26))  # a meeting request: not an email
    assert [(c.index, c.entry_id, c.store_id) for c in heard] == [(index(), "E1", "S1")]


def test_the_report_lists_the_waiting_t_mails_and_the_watch(env, data_root):
    out = FakeOutlook()
    open_t_mail(env, opened=AT - timedelta(hours=3))
    w, _, _ = watcher(env, out)
    lines = w.report()
    assert lines[0].startswith("T-mail 1 (new, on T000012), opened 3 hours ago") and "Watching Sent Items: no" in lines[1]
    assert index()[:8] not in "\n".join(lines)  # the index's layout, never its value
    text = diagnose.build_report(data_root, AT, [], check_outlook=lambda: ([], ""), drops=[], t_mails=lines)
    assert "## T-mails waiting to be sent" in text and "Last sweep: none yet" in text
    assert "Not available from the command line (the running app watches)." in diagnose.build_report(data_root, AT, None, check_outlook=lambda: ([], ""))


def test_a_tick_with_nothing_waiting_builds_no_model(env, monkeypatch):
    """The app ticks every minute: with no T-mail waiting it reads t_mails alone, so it builds no model (and asks Outlook
    nothing). A T-mail opened 15 days ago, or one captured already, isn't waiting."""
    out = FakeOutlook()
    w, clock, _told = watcher(env, out)
    loads: list[int] = []
    init = Model.__init__
    monkeypatch.setattr(Model, "__init__", lambda self, conn: (loads.append(1), init(self, conn))[1])
    w.tick()
    open_t_mail(env, opened=AT - timedelta(days=15))
    w.tick()
    assert loads == [] and out.handler is None
    open_t_mail(env)
    w.tick()
    assert loads and out.handler is not None


# ---- a new T-mail known by its draft (release 5.141, decision 582) ----
NEW = index(OTHER)  # the index Outlook gives the new T-mail when it's sent: a new conversation, no replies


def open_untagged(env, entry: str = "D1", task: str = RIGGING, opened: datetime = AT) -> int:
    """A New T-mail as the corporate computer makes it: Outlook gave it no index and refused DocRepo's, so it's kept with
    no conversation and its draft's place."""
    conn = env[0]
    t = conversations.record_t_mail(conn, task, "new", opened.strftime("%Y-%m-%d %H:%M:%S"), "", untagged=True)
    assert t is not None
    sent_watch.keep_draft(conn, t, entry, "S1")
    return t


def test_a_new_t_mail_is_known_by_its_send_and_captured(env):
    conn = env[0]
    out = FakeOutlook()
    tid = open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    w, clock, told = watcher(env, out)
    assert w.ensure() and out.send_handler is not None
    assert [t.id for t in w.waits()] == [tid]
    out.send_handler(SendSeen("D1", "Seal drawings for the trial pump", ""))  # the owner changed the subject, then pressed Send
    d = sent_watch.drafts(conn)[tid]
    assert (d.subject, d.how) == ("Seal drawings for the trial pump", "send") and d.gone
    # A minute later (the owner's delay rule) Outlook files it, with the index it gave it when sending.
    out.drafts.pop("D1")
    out.send(index(OTHER, replies=1), "RE: Seal drawings for the trial pump", "E8", AT + timedelta(minutes=1))  # a reply: not it
    out.send(NEW, "Seal drawings for the trial pump", "E9", AT + timedelta(minutes=1))
    assert len(told) == 1 and told[0].task == RIGGING and out.copied == ["E9"]
    t = next(x for x in Model(conn).t_mails if x.id == tid)
    assert t.capture == told[0].capture and t.conversation == conversations.key(NEW)
    assert sent_watch.drafts(conn) == {}
    # Its replies now find the task, as any T-mail's do.
    answer = msg.read(build(FakeEmail(subject="RE: Seal drawings", conversation_index=bytes.fromhex(index(OTHER, replies=1)),
                                      message_id="<r1@example.com>", sent=AT.astimezone())))
    assert conversations.pick_emails(Model(conn), [answer]).task == RIGGING


def test_without_the_send_event_the_draft_leaving_drafts_is_enough(env):
    conn = env[0]
    out = FakeOutlook()
    out.no_send_event = True
    tid = open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    w, clock, told = watcher(env, out)
    assert w.ensure() and w.send_watch is None and "watching Outlook's sends for T-mails (ItemSend)" in out.problems
    assert sent_watch.drafts(conn)[tid].subject == "Seal drawings" and not sent_watch.drafts(conn)[tid].gone
    out.drafts.pop("D1")  # sent while DocRepo looked away
    out.handler = None  # and Sent Items' event missed too
    out.send(NEW, "Seal drawings", "E9", AT + timedelta(minutes=2))
    clock["now"] = AT + timedelta(minutes=1)
    w.tick()  # the draft is gone
    assert sent_watch.drafts(conn)[tid].how == "draft" and told == []
    clock["now"] = AT + timedelta(minutes=6)
    w.tick()  # the sweep
    assert len(told) == 1 and told[0].task == RIGGING
    assert w.report()[0] == "No T-mail is waiting to be sent."


def test_an_index_outlook_gives_the_draft_makes_it_an_ordinary_t_mail(env):
    conn = env[0]
    out = FakeOutlook()
    tid = open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Seal drawings", NEW)
    w, _, told = watcher(env, out)
    w.ensure()
    assert sent_watch.drafts(conn) == {} and next(x for x in Model(conn).t_mails if x.id == tid).conversation_index == NEW
    out.send(NEW, "Seal drawings", "E9")
    assert len(told) == 1


def test_two_sent_emails_with_its_subject_are_left_alone(env):
    out = FakeOutlook()
    tid = open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Weekly numbers")
    w, clock, told = watcher(env, out)
    w.ensure()
    out.send_handler(SendSeen("D1", "Weekly numbers", ""))
    out.drafts.pop("D1")
    out.handler = None  # both filed while DocRepo wasn't listening; the sweep finds two
    out.send(NEW, "Weekly numbers", "E9", AT + timedelta(minutes=1))
    out.send(index(GUID), "Weekly numbers", "E10", AT + timedelta(minutes=2))
    w.sweep()
    assert told == [] and w.unsure == [tid] and out.copied == []
    assert "two sent emails would do" in w.report()[0]


def test_two_new_t_mails_claiming_one_email_are_both_left_alone(env):
    out = FakeOutlook()
    one, two = open_untagged(env, "D1"), open_untagged(env, "D2", task=REACTOR)
    w, _, told = watcher(env, out)
    w.ensure()  # neither draft is found: both gone, with no subject kept
    assert all(d.gone for d in sent_watch.drafts(env[0]).values())
    for t_mail in (one, two):
        sent_watch._save(env[0], t_mail, sent_watch.Draft("D", "S1", "Agenda", AT.strftime("%Y-%m-%d %H:%M:%S"), "draft"))
    out.send(NEW, "Agenda", "E9", AT + timedelta(minutes=1))
    assert told == [] and sorted(w.unsure) == [one, two]


def test_an_email_sent_long_after_isnt_taken_for_it(env):
    out = FakeOutlook()
    open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    w, _, told = watcher(env, out)
    w.ensure()
    out.send_handler(SendSeen("D1", "Seal drawings", ""))
    out.send(NEW, "Seal drawings", "E9", AT + timedelta(hours=2))
    out.send(index(GUID), "Seal drawings", "E10", AT - timedelta(minutes=20))  # sent before the send was seen: not it either
    assert told == []


def test_a_draft_no_longer_waiting_is_forgotten(env):
    conn = env[0]
    out = FakeOutlook()
    open_untagged(env, opened=AT - timedelta(days=15))
    w, _, _ = watcher(env, out)
    assert w.waits() == []
    w.watch_drafts()
    assert sent_watch.drafts(conn) == {}


def test_the_report_says_how_a_new_t_mail_will_be_known(env):
    out = FakeOutlook()
    open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    w, _, _ = watcher(env, out)
    w.ensure()
    lines = w.report()
    assert lines[0].endswith("known by its draft, still in Drafts") and "Seal drawings" not in "\n".join(lines)
    assert "Watching Outlook's sends, for a new T-mail known by its draft: yes" in lines


def test_draft_state_reads_only_the_subject_and_index():
    from docrepo import outlook

    class Draft:
        Class, Subject, ConversationIndex, Sent, Submitted = 43, "Seal drawings", "", False, False

        @property
        def Body(self):  # noqa: N802 - Outlook's name
            raise AssertionError("the draft watch must not read an email's body")

    class Session:
        def __init__(self, item):
            self.item = item

        def GetItemFromID(self, entry, store=None):  # noqa: N802
            if self.item is None:
                raise outlook_error(0x80020009, 0x8004010F)
            if self.item == "busy":
                raise outlook_error(0x8001010A, 0)
            return self.item

    def outlook_error(code, inner):
        e = Exception(code, "Exception occurred.", (0, "Outlook", "The message you specified cannot be found.", None, 0, inner), None)
        return e

    assert outlook.draft_state(SimpleNamespace(Session=Session(Draft())), "D1", "S1") == DraftState(False, "Seal drawings", "")
    sent = Draft()
    sent.Submitted = True
    assert outlook.draft_state(SimpleNamespace(Session=Session(sent)), "D1", "S1").gone
    assert outlook.draft_state(SimpleNamespace(Session=Session(None)), "D1", "S1") == DraftState(True)
    with pytest.raises(Exception):  # noqa: B017 - Outlook busy is raised, so the draft isn't taken for gone
        outlook.draft_state(SimpleNamespace(Session=Session("busy")), "D1", "S1")


def test_the_send_handler_hands_on_the_entry_subject_and_index_and_never_cancels():
    from docrepo import outlook

    heard: list = []
    handler = type("H", (outlook._SendHandler,), {"on_send": staticmethod(heard.append)})()
    item = _Item("", "D1", AT)
    item.Subject = "Seal drawings"
    assert handler.OnItemSend(item, False) is None  # nothing returned: Cancel is left as it was
    handler.OnItemSend(SimpleNamespace(Class=26), False)  # a meeting request: not an email
    assert heard == [SendSeen("D1", "Seal drawings", "")]


def test_a_new_t_mail_known_by_its_draft_counts_for_the_ticks_quick_look(env):
    """The minute's tick reads t_mails alone first (5.123's fix): an untagged T-mail counts only while its draft is kept."""
    conn = env[0]
    t = conversations.record_t_mail(conn, RIGGING, "new", AT.strftime("%Y-%m-%d %H:%M:%S"), "", untagged=True)
    assert not sent_watch.any_waiting(conn, AT)
    sent_watch.keep_draft(conn, t, "D1", "S1")
    assert sent_watch.any_waiting(conn, AT) and not sent_watch.any_waiting(conn, AT + timedelta(days=15))
    out = FakeOutlook()
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    w, _, _ = watcher(env, out)
    w.tick()
    assert out.handler is not None and out.send_handler is not None and out.looked == ["D1"]


# ---- a draft DocRepo sent itself (release 5.164, decision 751) ----
def test_a_draft_docrepo_sent_is_never_looked_at_again_and_its_copy_is_still_found(env):
    """Log progress sent the draft: DocRepo lets go of it. Its draft isn't fetched again (Classic Outlook stops sending an
    Outbox item something has opened), and its sent copy is still known by its subject and the time it was sent."""
    conn = env[0]
    out = FakeOutlook()
    tid = open_untagged(env)
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    sent_watch.sent_by_docrepo(conn, tid, "Seal drawings", AT)
    d = sent_watch.drafts(conn)[tid]
    assert (d.gone, d.how, d.subject) == ("2026-10-08 09:00:00", sent_watch.BY_DOCREPO, "Seal drawings")
    w, clock, told = watcher(env, out)
    assert w.ensure()
    for minutes in (1, 2, 3):
        clock["now"] = AT + timedelta(minutes=minutes)
        w.tick()
    assert out.looked == []  # never fetched by its place
    out.send_handler(SendSeen("D1", "Seal drawings", ""))  # Outlook's own send event names it, and nothing is read
    assert out.looked == []
    # The owner's rule holds it in the Outbox for a few minutes; then Outlook files it.
    out.send(NEW, "Seal drawings", "E9", AT + timedelta(minutes=4))
    assert len(told) == 1 and told[0].task == RIGGING and out.copied == ["E9"] and sent_watch.drafts(conn) == {}


def test_a_draft_docrepo_couldnt_send_is_watched_again(env):
    """When Outlook refuses the send, the owner sends it by hand: its draft is kept as before, and watched."""
    conn = env[0]
    tid = open_untagged(env)
    sent_watch.sent_by_docrepo(conn, tid, "Seal drawings", AT)
    sent_watch.not_sent(conn, tid)
    d = sent_watch.drafts(conn)[tid]
    assert (d.entry_id, d.gone, d.how) == ("D1", "", "")
    out = FakeOutlook()
    out.drafts["D1"] = DraftState(False, "Seal drawings")
    w, _, _ = watcher(env, out)
    w.ensure()
    assert out.looked == ["D1"]


def test_marking_a_t_mail_with_no_draft_kept_does_nothing(env):
    conn = env[0]
    t = open_t_mail(env)
    sent_watch.sent_by_docrepo(conn, t, "RE: Crane quote", AT)
    sent_watch.not_sent(conn, t)
    assert sent_watch.drafts(conn) == {}


def test_the_report_says_docrepo_sent_it(env):
    conn = env[0]
    tid = open_untagged(env)
    sent_watch.sent_by_docrepo(conn, tid, "Seal drawings", AT)
    w, _, _ = watcher(env, FakeOutlook())
    assert w.report()[0].endswith("no index yet, sent by Log progress at 09:00")  # since release 5.237 (decision 1045)


# ---- Log progress's sent email, captured and categorised (release 5.237, decisions 1042 to 1047) ----
SUBJECT = "RE: Seal delivery"


def varied(idx: str) -> str:
    """The same email's index with another last response level: what Outlook may send a reply with, read from its draft
    while it was being written."""
    return idx[:-2] + "EE"


def logged(env, email: progress.Email, task: str = RIGGING) -> int:
    """Log progress kept a line with an email, as its Enter does."""
    conn, root, fs = env
    done = progress.log_progress(conn, root, fs, SETTINGS, task_id=task, line="Replied about the seal delivery", on=[], follow_up=None,
                                 at=AT, email=email, state=progress.IN_PROGRESS)
    assert done.t_mail is not None
    return done.t_mail


def sent_reply(env, idx: str | None = None, entry: str = "D1") -> int:
    """A reply Log progress sent: its index read from the draft (one reply deep), its draft kept and marked as sent by
    DocRepo at AT."""
    tid = logged(env, progress.Email(SUBJECT, idx if idx is not None else index(replies=1), entry, "S1" if entry else ""))
    sent_watch.sent_by_docrepo(env[0], tid, SUBJECT, AT)
    return tid


def t_mail(conn, tid: int):
    return next(t for t in Model(conn).t_mails if t.id == tid)


def test_log_progress_keeps_every_drafts_place_and_subject(env):
    """Decision 1042: a reply with its index, and one whose save to Drafts failed (no place), are kept by their draft too."""
    conn = env[0]
    reply = logged(env, progress.Email(SUBJECT, index(replies=1), "D1", "S1"))
    assert sent_watch.drafts(conn)[reply] == sent_watch.Draft("D1", "S1", SUBJECT)
    unsaved = logged(env, progress.Email("Seal drawings", "", "", ""))
    assert sent_watch.drafts(conn)[unsaved] == sent_watch.Draft("", "", "Seal drawings")
    assert sent_watch.any_waiting(conn, AT) and {t.id for t in sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn))} >= {reply, unsaved}
    new = logged(env, progress.Email("Crane quote", "", "D3", "S1"))
    out = FakeOutlook()
    out.drafts.update({"D1": DraftState(False, SUBJECT), "D3": DraftState(False, "Crane quote")})
    w, _, _ = watcher(env, out)
    w.ensure()
    # Only the new email's draft is looked at: the reply is known by its index, and the draft with no place can't be found.
    assert out.looked == ["D3"] and sent_watch.drafts(conn)[new].gone == ""
    progress.sending(conn, progress.Logged(RIGGING, "", reply, None, "In progress", None, None), SUBJECT, AT)
    progress.sending(conn, progress.Logged(RIGGING, "", unsaved, None, "In progress", None, None), "Seal drawings", AT)
    assert [sent_watch.drafts(conn)[x].how for x in (reply, unsaved)] == [sent_watch.BY_DOCREPO] * 2  # every one marked


def test_match_drafts_takes_a_docrepo_sent_t_mail_with_a_key(env):
    """Decision 1044: in its conversation at any depth, with its subject, sent from 5 minutes before DocRepo's send to 30
    minutes after; nothing else; two make it unsure."""
    conn = env[0]
    tid = sent_reply(env)
    waits, kept = sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn)), sent_watch.drafts(conn)
    one = AT + timedelta(minutes=1)

    def copy(idx: str, entry: str = "E1", subject: str = SUBJECT, sent: datetime = one) -> SentCopy:
        return SentCopy(idx, entry, "S1", subject, sent)

    for idx in (varied(index(replies=1)), index(replies=2)):
        pairs, unsure = sent_watch.match_drafts(waits, kept, [copy(idx)])
        assert [(t.id, c.index) for t, c in pairs] == [(tid, idx)] and unsure == []
    for other in (copy(index(OTHER, 1)), copy(varied(index(replies=1)), subject="RE: Seal drawings"),
                  copy(varied(index(replies=1)), sent=AT + timedelta(minutes=40)), copy(varied(index(replies=1)), sent=AT - timedelta(minutes=6))):
        assert sent_watch.match_drafts(waits, kept, [other]) == ([], [])
    pairs, unsure = sent_watch.match_drafts(waits, kept, [copy(varied(index(replies=1))), copy(index(replies=2), "E2")])
    assert pairs == [] and unsure == [tid]


def test_a_docrepo_sent_t_mail_with_no_conversation_takes_a_reply_too(env):
    conn = env[0]
    tid = sent_reply(env, idx="")
    waits, kept = sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn)), sent_watch.drafts(conn)
    found = SentCopy(index(OTHER, 1), "E1", "S1", SUBJECT, AT + timedelta(minutes=2))
    assert sent_watch.match_drafts(waits, kept, [found]) == ([(t_mail(conn, tid), found)], [])


def test_match_drafts_still_takes_only_new_conversations_for_new_t_mails(env):
    """5.141's drafts (seen by the send, not sent by DocRepo) keep their rule: a new conversation's copy only, and never
    a T-mail with a conversation."""
    conn = env[0]
    tid = open_untagged(env)
    sent_watch._save(conn, tid, sent_watch.Draft("D1", "S1", "Seal drawings", AT.strftime("%Y-%m-%d %H:%M:%S"), "send"))
    waits, kept = sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn)), sent_watch.drafts(conn)
    reply = SentCopy(index(OTHER, 1), "E1", "S1", "Seal drawings", AT + timedelta(minutes=1))
    new = SentCopy(NEW, "E2", "S1", "Seal drawings", AT + timedelta(minutes=1))
    assert sent_watch.match_drafts(waits, kept, [reply]) == ([], [])
    assert sent_watch.match_drafts(waits, kept, [reply, new]) == ([(t_mail(conn, tid), new)], [])
    keyed = open_t_mail(env, idx=index(GUID, 1))
    sent_watch._save(conn, keyed, sent_watch.Draft("D2", "S1", "RE: Crane", AT.strftime("%Y-%m-%d %H:%M:%S"), "send"))
    crane = SentCopy(varied(index(GUID, 1)), "E3", "S1", "RE: Crane", AT + timedelta(minutes=1))
    waits, kept = sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn)), sent_watch.drafts(conn)
    assert sent_watch.match_drafts(waits, kept, [crane]) == ([], [])


def test_learn_index_in_the_same_conversation(env):
    conn = env[0]
    first = index(replies=1)
    tid = open_t_mail(env, idx=first)
    assert not conversations.learn_index(conn, tid, varied(first))  # 5.141's: it has a conversation already
    assert not conversations.learn_index(conn, tid, index(OTHER, 1), same_conversation=True)  # another conversation: never
    assert not conversations.learn_index(conn, tid, first, same_conversation=True)  # the same index: nothing changes
    assert t_mail(conn, tid).conversation_index == first
    assert conversations.learn_index(conn, tid, varied(first), same_conversation=True)
    t = t_mail(conn, tid)
    assert t.conversation_index == varied(first) and t.conversation == conversations.key(first)
    untagged = conversations.record_t_mail(conn, RIGGING, "new", AT.strftime("%Y-%m-%d %H:%M:%S"), "", untagged=True)
    assert conversations.learn_index(conn, untagged, NEW, same_conversation=True)  # none yet: learned, as 5.141's is
    assert not conversations.learn_index(conn, untagged, "", same_conversation=True)


def test_listen_joins_outlook_and_reads_nothing(env):
    """Decision 1043: Log progress listens just before it sends, whether or not a T-mail waits: both events, no draft
    read and no sweep."""
    out = FakeOutlook()
    w, _, _ = watcher(env, out)
    assert w.waits() == []
    assert w.listen() and w.watching() and out.handler is not None and out.send_handler is not None
    assert w.last_sweep is None and out.looked == [] and out.copied == []
    closed = FakeOutlook()
    closed.open = False
    w2, _, _ = watcher(env, closed)
    assert not w2.listen() and closed.handler is None  # Outlook's window closed: never started by DocRepo


def test_the_send_heard_gives_a_docrepo_sent_reply_the_index_outlook_sends_it_with(env):
    """Decision 1043: at Log progress's send, the T-mail takes the index Outlook gives the email, in its own conversation,
    and the copy is then matched by its whole index."""
    conn = env[0]
    out = FakeOutlook()
    tid = sent_reply(env)
    w, _, told = watcher(env, out)
    assert w.listen()
    final = varied(index(replies=1))
    out.send_handler(SendSeen("D1", SUBJECT, index(OTHER, 1)))  # another conversation's index: never taken
    assert t_mail(conn, tid).conversation_index == index(replies=1)
    out.send_handler(SendSeen("D1", SUBJECT, final))
    assert t_mail(conn, tid).conversation_index == final and out.looked == []
    assert sent_watch.drafts(conn)[tid].how == sent_watch.BY_DOCREPO  # kept, with DocRepo's send time, until it's captured
    out.send(final, SUBJECT, "E1", AT + timedelta(minutes=1))
    assert len(told) == 1 and told[0].task == RIGGING and out.copied == ["E1"]
    assert sent_watch.drafts(conn) == {} and t_mail(conn, tid).capture == told[0].capture


def test_the_sweep_captures_a_reply_whose_copy_has_another_last_level(env):
    """The owner's report: a reply sent by Log progress, its send not heard, its copy's index not the one read from the
    draft. The sweep finds it by its conversation, subject and time, and its T-mail takes the copy's index."""
    conn = env[0]
    out = FakeOutlook()
    tid = sent_reply(env)
    final = varied(index(replies=1))
    out.send(final, SUBJECT, "E1", AT + timedelta(minutes=2))  # nothing was listening
    w, clock, told = watcher(env, out)
    clock["now"] = AT + timedelta(minutes=3)
    w.tick()  # joins Outlook and sweeps
    assert len(told) == 1 and told[0].task == RIGGING and out.copied == ["E1"]
    assert t_mail(conn, tid).conversation_index == final and sent_watch.drafts(conn) == {}


def test_a_copy_that_matches_nothing_brings_the_sweep_while_a_docrepo_sent_draft_waits(env):
    out = FakeOutlook()
    sent_reply(env)
    w, _, told = watcher(env, out)
    w.ensure()
    out.send(index(replies=2), SUBJECT, "E1", AT + timedelta(minutes=1))  # a reply deeper than the one kept
    assert len(told) == 1 and out.copied == ["E1"]


def test_the_notice_30_minutes_on_is_told_once(env):
    """Decision 1045: not before 30 minutes; once; with where to look."""
    out = FakeOutlook()
    tid = sent_reply(env)
    late: list[tuple[str, str]] = []
    w, clock, told = watcher(env, out, late=late)
    clock["now"] = AT + timedelta(minutes=29)
    w.tick()
    assert late == []
    clock["now"] = AT + timedelta(minutes=30)
    w.tick()
    assert late == [(sent_watch.LATE_TITLE, "“RE: Seal delivery” was sent 30 minutes ago, and DocRepo hasn't found its copy in Sent Items, "
                     "so it isn't on Rigging plan yet. It keeps looking for 14 days. Settings → Troubleshooting report says why.")]
    assert tid in sent_watch.told_when(env[0])
    clock["now"] = AT + timedelta(minutes=31)
    w.tick()
    assert len(late) == 1 and told == []
    sent_watch.drop_draft(env[0], tid)
    assert sent_watch.told_when(env[0]) == {}  # dropped with its draft


def test_no_notice_once_its_captured(env):
    out = FakeOutlook()
    sent_reply(env)
    late: list = []
    w, clock, told = watcher(env, out, late=late)
    w.ensure()
    out.send(index(replies=1), SUBJECT, "E1", AT + timedelta(minutes=2))
    clock["now"] = AT + timedelta(minutes=45)
    w.tick()
    assert len(told) == 1 and late == []


def test_the_notice_says_two_emails_could_be_it(env):
    out = FakeOutlook()
    sent_reply(env)
    late: list = []
    w, clock, told = watcher(env, out, late=late)
    w.ensure()
    out.handler = None  # both filed unheard
    out.send(varied(index(replies=1)), SUBJECT, "E1", AT + timedelta(minutes=1))
    out.send(index(replies=2), SUBJECT, "E2", AT + timedelta(minutes=2))
    clock["now"] = AT + timedelta(minutes=30)
    w.tick()  # the sweep, then the notice
    assert told == [] and late[0][1].endswith("Two sent emails could be it, so DocRepo left both alone.")
    assert "two sent emails would do" in w.report()[0]


def test_the_notice_says_its_copy_couldnt_be_saved(env):
    out = FakeOutlook()
    tid = sent_reply(env)
    out.fail_copy = "Outlook didn't give DocRepo the sent T-mail (com_error: 0x80004004 (Operation aborted))."
    late: list = []
    w, clock, told = watcher(env, out, late=late)
    w.ensure()
    out.send(index(replies=1), SUBJECT, "E1", AT + timedelta(minutes=1))
    assert told == [] and sent_watch.problems(env[0])[tid] == out.fail_copy
    clock["now"] = AT + timedelta(minutes=30)
    w.tick()
    assert late[0][1].endswith("Its copy was found but couldn't be saved: Outlook didn't give DocRepo the sent T-mail "
                               "(com_error: 0x80004004 (Operation aborted)).")
    line = w.report()[0]
    assert line.startswith(f"T-mail {tid} (progress, on {RIGGING}), opened 0 hours ago, its index MS-OXOMSG's layout, 27 bytes: the header and 1 reply")
    assert "sent by Log progress at 09:00" in line and "couldn't be saved: Outlook didn't give DocRepo" in line
    assert SUBJECT not in "\n".join(w.report()) and index(replies=1)[:8] not in line  # never a subject or an index's value
    out.fail_copy = ""
    w.sweep()  # found the next time: captured, and the problem forgotten
    assert len(told) == 1 and sent_watch.problems(env[0]) == {}


def test_log_progress_marks_its_sent_copy_by_its_own_switch(env):
    """Decision 1046: with "Mark filed emails in Outlook" off, a Log progress T-mail's copy is marked (its switch is on by
    default); a New T-mail's isn't; with both off, neither."""
    out = FakeOutlook()
    sent_reply(env)
    open_t_mail(env, REACTOR, index(OTHER))
    w, _, told = watcher(env, out)
    assert not SETTINGS.outlook_categories and SETTINGS.progress_category
    w.ensure()
    out.send(index(replies=1), SUBJECT, "E1", AT + timedelta(minutes=1))
    assert out.marked == 1
    out.send(index(OTHER), "Pump trial numbers", "E2", AT + timedelta(minutes=1))
    assert len(told) == 2 and out.marked == 1 and all(not c.category_problem for c in told)


def test_with_both_switches_off_nothing_is_marked(env):
    out = FakeOutlook()
    sent_reply(env)
    w, _, told = watcher(env, out, settings=Settings(me="P001", progress_category=False))
    w.ensure()
    out.send(index(replies=1), SUBJECT, "E1", AT + timedelta(minutes=1))
    assert len(told) == 1 and out.marked == 0


def test_a_category_not_set_is_said_and_kept_for_the_report(env):
    out = FakeOutlook()
    tid = sent_reply(env)
    out.mark_problems = ["An email wasn't marked in Outlook (com_error: 0x80004004 (Operation aborted))."]
    w, _, told = watcher(env, out)
    w.ensure()
    out.send(index(replies=1), SUBJECT, "E1", AT + timedelta(minutes=1))
    assert told[0].category_problem == out.mark_problems[0]
    words = sent_watch.notice(Model(env[0]), told[0])
    assert words.endswith("Its category wasn't set: an email wasn't marked in Outlook (com_error: 0x80004004 (Operation aborted)).")
    lines = w.report()
    assert lines[0] == "No T-mail is waiting to be sent."
    assert lines[1] == f"T-mail {tid} (progress, on {RIGGING}), opened 0 hours ago, captured as {told[0].capture}; {sent_watch.CATEGORY_NOT_SET}"


def test_the_notices_words_for_an_email_sent_hours_ago(env):
    conn = env[0]
    tid = sent_reply(env)
    d, t = sent_watch.drafts(conn)[tid], t_mail(conn, tid)
    words = sent_watch.late_notice(Model(conn), t, d, AT + timedelta(hours=3))
    assert words.startswith("“RE: Seal delivery” was sent 3 hours ago")


# ---- one email, one T-mail (release 5.296, the design workspace's docs/mods/meeting-emails-plan.md, RQ7) ----
OPENED = AT - timedelta(minutes=10)  # the owner writes the email for a while, then logs it
#: Each way DocRepo opens an email for the owner to send: New T-mail, Reply all and Ask for an update, with the index
#: Outlook let DocRepo give it, or kept by its draft where Outlook's guard refused it (release 5.141).
WAYS = ("new", "new by its draft", "reply", "ask", "ask by its draft")
SUBJECTS = {"new": "Crane quote", "reply": "RE: Seal delivery", "ask": "Rigging plan: where does it stand?"}
TO_MIKE = "Mike Ortiz <mike.ortiz@example.com>"


def opened_by_docrepo(env, way: str) -> tuple[int, progress.Email, str]:
    """A T-mail as ``ui.t_mails`` keeps it (``_kept`` for New T-mail and Reply all, ``ask_for_update`` for Ask for an
    update, its wait too), and its draft as Log progress's hotkey then reads it (``ui.log_progress.email_of``): its
    subject, the index Outlook holds for it, and its place. Returns the T-mail, the draft, and the index its sent copy
    has: its own, or the new conversation's Outlook gives it when it's sent."""
    conn = env[0]
    kind, by_draft = way.split()[0], way.endswith("by its draft")
    idx = "" if by_draft else index(replies=1) if kind == "reply" else index()
    stamp = OPENED.strftime("%Y-%m-%d %H:%M:%S")
    if kind == "ask":
        tid = conversations.record_t_mail(conn, RIGGING, ask_update.KIND, stamp, idx, untagged=True)
        assert ask_update.start_wait(conn, SETTINGS, RIGGING, tid, OPENED) is not None  # waiting on Mike (decision 593)
    elif kind == "reply":
        tid = conversations.record_t_mail(conn, RIGGING, "reply", stamp, idx, next(iter(Model(conn).captures)), 0)
    else:
        tid = conversations.record_t_mail(conn, RIGGING, "new", stamp, idx, untagged=by_draft)
    assert tid is not None
    if by_draft:
        sent_watch.keep_draft(conn, tid, "D1", "S1")
    return tid, progress.Email(SUBJECTS[kind], idx, "D1", "S1", to=TO_MIKE), idx or NEW


def log_on(env, email: progress.Email, task: str = RIGGING, **more) -> progress.Logged:
    """Log progress's Enter on the draft in front, from the hotkey: a line, In progress."""
    conn, root, fs = env
    return progress.log_progress(conn, root, fs, SETTINGS, task_id=task, line="Sent Mike the crane quote", on=[], follow_up=None, at=AT,
                                 email=email, state=progress.IN_PROGRESS, **more)


def new_rows(conn, before: set[int]) -> list:
    return [t for t in Model(conn).t_mails if t.id not in before]


@pytest.mark.parametrize("way", WAYS)
def test_a_t_mail_sent_with_log_progress_is_captured_once_by_the_sweep(env, way):
    """RQ7: DocRepo opened the email, the owner logged it with Log progress, which sent it, and one sweep finds its copy
    in Sent Items. One T-mail, of kind ``progress``, and one capture of the email; its category set (release 5.237), its
    replies watched for (5.251), and the History's mark beside the update (5.203). Before 5.296 Log progress kept a
    second T-mail for the same draft, so the sweep captured a tagged email twice, and left one kept by its draft
    waiting."""
    conn = env[0]
    before = {t.id for t in Model(conn).t_mails}
    tid, email, sent_index = opened_by_docrepo(env, way)
    done = log_on(env, email)
    progress.sending(conn, done, email.subject, AT)  # Enter sends it (decision 590 A), its draft marked first (751)
    out = FakeOutlook()
    out.sent.append((SentCopy(sent_index, "E9", "S1", email.subject, AT + timedelta(minutes=1)), email.subject))
    w, _, told = watcher(env, out, now=AT + timedelta(minutes=2))
    w.ensure()  # joins Outlook and sweeps (decision 43)
    w.sweep()
    assert out.copied == ["E9"] and len(told) == 1 and told[0].task == RIGGING
    assert [(t.id, t.kind, t.capture) for t in new_rows(conn, before)] == [(tid, "progress", told[0].capture)] and done.t_mail == tid
    assert out.marked == 1 and conversations.key(sent_index) in reply_watch.conversations_on(conn)
    m = Model(conn)
    assert [t.id for t in detail.progress_mails(m, m.captures[done.capture])] == [tid]
    assert sent_watch.waiting(m, AT + timedelta(minutes=2), sent_watch.drafts(conn)) == []


@pytest.mark.parametrize("way", WAYS)
def test_a_t_mail_sent_with_log_progress_is_captured_once_as_the_app_hears_it(env, way):
    """RQ7, as the app runs it: the T-mail watched from when it was opened, its draft looked at; Log progress listening
    first (release 5.237), then sending; Outlook's send and Sent Items' copy heard; the ticks after, a sweep among them.
    Before 5.296 a tagged email was captured twice, and one kept by its draft never: both T-mails claimed its copy, so
    the sweep left it alone."""
    conn = env[0]
    before = {t.id for t in Model(conn).t_mails}
    tid, email, sent_index = opened_by_docrepo(env, way)
    out = FakeOutlook()
    out.drafts["D1"] = DraftState(False, email.subject, email.index)
    w, clock, told = watcher(env, out, now=OPENED)
    assert w.ensure()  # opened: watched at once (``t_mail_opened``)
    clock["now"] = AT
    done = log_on(env, email)
    assert w.listen()  # listening first, so its own send is heard (decision 1043)
    progress.sending(conn, done, email.subject, AT)
    out.send_handler(SendSeen("D1", email.subject, email.index))  # Outlook's ItemSend, as it sends the draft
    out.drafts.pop("D1")
    out.send(sent_index, email.subject, "E9", AT + timedelta(minutes=1))  # filed in Sent Items: ItemAdd
    for minutes in (2, 7, 13):
        clock["now"] = AT + timedelta(minutes=minutes)
        w.tick()
    assert out.copied == ["E9"] and len(told) == 1 and w.unsure == []
    assert [(t.id, t.kind, t.capture) for t in new_rows(conn, before)] == [(tid, "progress", told[0].capture)]


@pytest.mark.parametrize("way", WAYS)
def test_log_progress_on_another_task_moves_the_t_mail_there(env, way):
    """RQ7, the review's first fault: logged on another task than the one DocRepo opened the email from, the T-mail that
    is this draft (its whole index, or its kept draft) moves to the task picked, as kind ``progress``, and its copy is
    captured once, there: the owner's choice of task wins. Before, a second T-mail was kept on the task picked, so a
    tagged email was captured twice and one known by its draft never (two claims). An ask's wait stays on the first
    task, open, naming the T-mail still."""
    conn = env[0]
    before = {t.id for t in Model(conn).t_mails}
    tid, email, sent_index = opened_by_docrepo(env, way)
    done = log_on(env, email, REACTOR)
    assert done.t_mail == tid and (t_mail(conn, tid).kind, t_mail(conn, tid).task) == ("progress", REACTOR)
    progress.sending(conn, done, email.subject, AT)
    out = FakeOutlook()
    out.sent.append((SentCopy(sent_index, "E9", "S1", email.subject, AT + timedelta(minutes=1)), email.subject))
    w, _, told = watcher(env, out, now=AT + timedelta(minutes=2))
    w.ensure()
    w.sweep()
    assert out.copied == ["E9"] and [x.task for x in told] == [REACTOR]
    assert [(t.id, t.task, t.capture) for t in new_rows(conn, before)] == [(tid, REACTOR, told[0].capture)]
    asked = waits.current(Model(conn), RIGGING)
    assert (asked is not None and asked.t_mail == tid) == way.startswith("ask")


def test_the_hotkey_finds_the_task_of_the_t_mail_that_is_this_draft(env):
    """The review's first fault, the hotkey's end (``ui.log_progress.open_for``, its Qt test in test_log_progress_ui.py):
    a draft whose conversation names no task takes the task of the waiting T-mail that is this draft, by its whole index
    or its kept draft, before the current task; another draft, or the same EntryID in another store, finds none."""
    conn = env[0]
    tid, email, _ = opened_by_docrepo(env, "new by its draft")
    m = Model(conn)
    assert progress.task_for(m, email) == (None, "")
    found = progress.draft_t_mail(conn, m, email, AT)
    assert found is not None and (found.id, found.task) == (tid, RIGGING)
    for entry, store in (("D8", "S1"), ("D1", "S2")):
        assert progress.draft_t_mail(conn, m, progress.Email("Crane quote", "", entry, store), AT) is None
    tagged, by_index, _ = opened_by_docrepo(env, "reply")
    found = progress.draft_t_mail(conn, Model(conn), progress.Email(by_index.subject, by_index.index), AT)
    assert found is not None and found.id == tagged


def test_log_progress_on_another_task_takes_no_t_mail_that_isnt_this_draft(env):
    """Nothing looser than the two tests: another task's T-mail in the same conversation, or with another draft (another
    EntryID, or the same in another store), isn't taken; the email logged gets a T-mail of its own on the task picked."""
    conn = env[0]
    tagged, _, _ = opened_by_docrepo(env, "new")
    done = log_on(env, progress.Email("RE: Crane quote", index(replies=1), "D7", "S1"), REACTOR)
    assert done.t_mail not in (None, tagged) and (t_mail(conn, tagged).kind, t_mail(conn, tagged).task) == ("new", RIGGING)
    drafted, _, _ = opened_by_docrepo(env, "ask by its draft")
    for entry, store in (("D8", "S1"), ("D1", "S2")):
        done = log_on(env, progress.Email("Rigging plan: where does it stand?", "", entry, store), REACTOR)
        assert done.t_mail != drafted and (t_mail(conn, drafted).kind, t_mail(conn, drafted).task) == ("ask", RIGGING)


def test_only_a_t_mail_still_waiting_for_its_copy_is_taken_over(env):
    """One opened more than 14 days ago is no longer looked for, nor one already captured: Log progress keeps its own."""
    conn = env[0]
    old = conversations.record_t_mail(conn, RIGGING, "new", (AT - timedelta(days=15)).strftime("%Y-%m-%d %H:%M:%S"), index())
    done = log_on(env, progress.Email("Crane quote", index(), "D1", "S1"))
    assert done.t_mail != old and t_mail(conn, old).kind == "new"
    captured = conversations.record_t_mail(conn, RIGGING, "new", OPENED.strftime("%Y-%m-%d %H:%M:%S"), index(OTHER))
    conn.execute("UPDATE t_mails SET capture = ? WHERE id = ?", (next(iter(Model(conn).captures)), captured))
    conn.commit()
    done = log_on(env, progress.Email("Pump trial numbers", index(OTHER), "D2", "S1"))
    assert done.t_mail != captured and t_mail(conn, captured).kind == "new"


def test_the_t_mail_given_is_taken_over_only_when_it_may_be_this_draft(env):
    """``t_mail`` names the T-mail a window opened the email as (RQ6's, later). The review's third fault: it was taken
    whatever the draft said. Now only when it is this draft, or the draft's index is of its conversation, or it has
    neither an index nor a kept draft; else the usual match, and failing that a T-mail of the email's own. On its own
    task only."""
    conn = env[0]
    tid, _, _ = opened_by_docrepo(env, "new")
    done = log_on(env, progress.Email("Crane quote", index(OTHER), "D7", "S1"), t_mail=tid)  # another conversation
    assert done.t_mail not in (None, tid) and t_mail(conn, tid).kind == "new"
    done = log_on(env, progress.Email("RE: Crane quote", index(replies=1), "D7", "S2"), t_mail=tid)  # its conversation
    assert done.t_mail == tid and t_mail(conn, tid).kind == "progress"
    bare = conversations.record_t_mail(conn, RIGGING, "new", OPENED.strftime("%Y-%m-%d %H:%M:%S"), "", untagged=True)
    assert bare is not None  # neither an index nor a kept draft: the watch doesn't look for it yet
    done = log_on(env, progress.Email("Pump trial numbers", "", "D9", "S1"), t_mail=bare)
    assert done.t_mail == bare and sent_watch.drafts(conn)[bare].entry_id == "D9"
    other, _, _ = opened_by_docrepo(env, "new by its draft")
    done = log_on(env, progress.Email("Pump trial numbers", "", "D8", "S1"), t_mail=other)  # another draft
    assert done.t_mail not in (None, other) and t_mail(conn, other).kind == "new"
    done = log_on(env, progress.Email("Crane quote", "", "D1", "S1"), REACTOR, t_mail=other)  # this draft, another task
    assert done.t_mail == other and t_mail(conn, other).task == REACTOR


def test_a_failure_finding_the_t_mail_keeps_nothing_but_the_update(env, monkeypatch):
    """The review's second fault: the lookup ran after the Update was kept but outside the all-or-nothing block, so a
    busy database there said nothing was kept while the Update was, and the next Enter kept a second. Now it's inside:
    ``NotAllKept`` names the Update, no T-mail changes, and the next Enter, given it, keeps no second Update."""
    conn = env[0]
    tid, email, _ = opened_by_docrepo(env, "new by its draft")
    before, rows = updates_on(conn, RIGGING), {t.id for t in Model(conn).t_mails}
    monkeypatch.setattr(progress, "t_mail_for", busy)
    with pytest.raises(progress.NotAllKept) as e:
        log_on(env, email)
    assert str(e.value) == "The update was kept. The email wasn't kept with it: press Enter to try again."
    assert updates_on(conn, RIGGING) == before + 1 and t_mail(conn, tid).kind == "new" and new_rows(conn, rows) == []
    monkeypatch.undo()
    done = log_on(env, email, kept=e.value.capture)
    assert done.capture == e.value.capture and updates_on(conn, RIGGING) == before + 1 and done.t_mail == tid


def test_a_failure_after_the_takeover_leaves_the_t_mail_as_it_was(env, monkeypatch):
    """Taken over and moved inside the transaction, so a failure after it (here, keeping its draft) rolls it back: the
    T-mail's kind, time, task and index as they were, its draft and its ask's wait too."""
    conn = env[0]
    tid, email, _ = opened_by_docrepo(env, "ask by its draft")
    was, drafts_were = t_mail(conn, tid), sent_watch.drafts(conn)
    monkeypatch.setattr(sent_watch, "keep_draft", busy)
    with pytest.raises(progress.NotAllKept):
        log_on(env, email, REACTOR)
    assert t_mail(conn, tid) == was and sent_watch.drafts(conn) == drafts_were
    asked = waits.current(Model(conn), RIGGING)
    assert asked is not None and asked.t_mail == tid


def updates_on(conn, task: str) -> int:
    return sum(1 for c in Model(conn).captures.values() if c.task == task and "update" in c.types)


def busy(*args, **kwargs):
    raise sqlite3.OperationalError("database is locked")


def test_log_progress_twice_on_one_draft_keeps_one_t_mail(env):
    """Logged, sent by the owner later rather than by DocRepo (Settings' Log progress sends off), then logged again on
    the same draft: still one T-mail, with its draft."""
    conn = env[0]
    before = {t.id for t in Model(conn).t_mails}
    email = progress.Email("Crane quote", "", "D1", "S1", to=TO_MIKE)
    first = log_on(env, email)
    again = log_on(env, email)
    assert first.t_mail == again.t_mail and len(new_rows(conn, before)) == 1
    assert sent_watch.drafts(conn)[first.t_mail] == sent_watch.Draft("D1", "S1", "Crane quote")


# ---- why a sent email missed its category (release 5.325, decision 1593) ----
def test_a_progress_reports_t_mail_is_taken_over_and_marked(env):
    """Log progress left a report's T-mail beside its own: the sent copy went to the report's, which has no category."""
    conn = env[0]
    before = {t.id for t in Model(conn).t_mails}
    tid = conversations.record_t_mail(conn, RIGGING, "report", "2026-10-08 08:50:00", index())
    done_id = logged(env, progress.Email(SUBJECT, index(), "D1", "S1"))
    assert done_id == tid and [(t.id, t.kind) for t in new_rows(conn, before)] == [(tid, "progress")]
    sent_watch.sent_by_docrepo(conn, tid, SUBJECT, AT)
    out = FakeOutlook()
    w, _, told = watcher(env, out)
    w.ensure()
    out.send(index(), SUBJECT, "E1", AT + timedelta(minutes=1))
    assert len(told) == 1 and out.marked == 1


def test_a_reply_logged_and_sent_by_the_owner_is_found_with_another_index(env):
    """A send refused, or the switch off: the owner presses Send, and Outlook files the copy under an index the draft never
    had. Its send heard says when, so it's found by its conversation, subject and time, as one DocRepo sent is."""
    conn = env[0]
    tid = logged(env, progress.Email(SUBJECT, index(replies=1), "D1", "S1"))
    out = FakeOutlook()
    w, clock, told = watcher(env, out)
    assert w.ensure()
    out.send_handler(SendSeen("D1", SUBJECT, index(replies=1)))
    w.tick()
    assert sent_watch.drafts(conn)[tid].how == "send"
    clock["now"] = AT + timedelta(minutes=7)
    out.send(index(replies=3), SUBJECT, "E1", AT + timedelta(minutes=1))
    w.sweep()
    assert t_mail(conn, tid).capture is not None and out.marked == 1 and len(told) == 1


def test_a_send_stopped_then_made_later_is_heard_again(env):
    conn = env[0]
    tid = logged(env, progress.Email(SUBJECT, index(replies=1), "D1", "S1"))
    out = FakeOutlook()
    w, clock, _ = watcher(env, out)
    assert w.ensure()
    out.send_handler(SendSeen("D1", SUBJECT, index(replies=1)))
    w.tick()
    clock["now"] = AT + timedelta(hours=2)
    out.send_handler(SendSeen("D1", SUBJECT, index(replies=1)))
    w.tick()
    assert sent_watch.drafts(conn)[tid].gone == "2026-10-08 11:00:00"


def test_an_email_with_no_subject_is_found_by_its_index_and_never_by_being_blank(env):
    """Any blank email fitted one with no conversation. When in doubt it's left, and the late notice says so."""
    conn = env[0]
    tid = logged(env, progress.Email("", "", "D1", "S1"))
    sent_watch.sent_by_docrepo(conn, tid, "", AT)
    out, late = FakeOutlook(), []
    out.sent.append((SentCopy(index(OTHER), "E1", "S1", "", AT + timedelta(minutes=1)), ""))
    w, clock, told = watcher(env, out, now=AT + timedelta(minutes=2), late=late)
    w.ensure()
    w.sweep()
    clock["now"] = AT + timedelta(minutes=31)
    w.tick()
    assert t_mail(conn, tid).capture is None and told == [] and "(no subject)" in late[0][1]
    # its send heard with an index: known by it
    tid = logged(env, progress.Email("", "", "D2", "S1"))
    sent_watch.sent_by_docrepo(conn, tid, "", AT)
    out.send_handler(SendSeen("D2", "", NEW))
    out.send(NEW, "", "E2", AT + timedelta(minutes=1))
    assert t_mail(conn, tid).capture is not None and out.copied == ["E2"]


# ---- when in doubt, never filed on a task (release 5.325, after a separate review) ----
def test_a_send_outlook_refused_isnt_taken_for_one(env):
    """ItemSend is heard inside a Send that then fails; its work ran after the mark was cleared, so another reply with the
    same subject, sent later, was captured on the task."""
    conn = env[0]
    tid = logged(env, progress.Email(SUBJECT, index(replies=1), "D1", "S1"))
    out = FakeOutlook()
    later: list = []
    w, clock, told = watcher(env, out)
    w.schedule = later.append  # run after the event has returned, as the app does
    assert w.listen()
    sent_watch.sent_by_docrepo(conn, tid, SUBJECT, AT)
    out.send_handler(SendSeen("D1", SUBJECT, index(replies=1)))
    w.refused("D1")
    sent_watch.not_sent(conn, tid)
    for work in later:
        work()
    assert sent_watch.drafts(conn)[tid] == sent_watch.Draft("D1", "S1", SUBJECT)
    out.sent.append((SentCopy(index(replies=4), "E1", "S1", SUBJECT, AT + timedelta(minutes=6)), SUBJECT))
    clock["now"] = AT + timedelta(minutes=8)
    w.sweep()
    assert told == [] and t_mail(conn, tid).capture is None


@pytest.mark.parametrize("sender", ["DocRepo", "the owner"])
def test_a_send_heard_isnt_one_while_the_draft_is_still_in_drafts(env, sender):
    conn = env[0]
    tid = logged(env, progress.Email(SUBJECT, index(replies=1), "D1", "S1"))
    out = FakeOutlook()
    w, clock, told = watcher(env, out)
    assert w.listen()
    if sender == "DocRepo":
        sent_watch.sent_by_docrepo(conn, tid, SUBJECT, AT)
    out.send_handler(SendSeen("D1", SUBJECT, index(replies=1)))
    out.still_drafts.add("D1")  # one of Outlook's prompts stopped it
    out.sent.append((SentCopy(index(replies=4), "E1", "S1", SUBJECT, AT + timedelta(minutes=6)), SUBJECT))
    clock["now"] = AT + timedelta(minutes=8)
    w.sweep()
    assert told == [] and out.looked == []  # never fetched by its place
    out.still_drafts.clear()
    out.drafts_refuse = True  # Outlook can't say: not on a guess
    w.sweep()
    assert told == [] and w.watching()
    out.drafts_refuse = False
    w.sweep()
    assert len(told) == 1


@pytest.mark.parametrize("idx", [index(replies=1), ""])
def test_an_earlier_reply_in_the_thread_is_never_taken_for_the_one_logged(env, idx):
    conn = env[0]
    sent_reply(env, idx=idx)
    waits, kept = sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn)), sent_watch.drafts(conn)

    def at(seconds: int) -> SentCopy:
        return SentCopy(index(replies=2), "E1", "S1", SUBJECT, AT + timedelta(seconds=seconds))

    assert sent_watch.match_drafts(waits, kept, [at(-60)]) == ([], [])
    assert [c.sent for _, c in sent_watch.match_drafts(waits, kept, [at(-3)])[0]] == [AT - timedelta(seconds=3)]  # the clocks


def test_a_draft_seen_leaving_drafts_takes_no_copy_from_before_it_was_opened(env):
    conn = env[0]
    tid = open_untagged(env)
    sent_watch._save(conn, tid, sent_watch.Draft("D1", "S1", "Seal drawings", AT.strftime("%Y-%m-%d %H:%M:%S"), "draft"))
    waits, kept = sent_watch.waiting(Model(conn), AT, sent_watch.drafts(conn)), sent_watch.drafts(conn)
    opened = datetime.fromisoformat(next(t for t in waits if t.id == tid).opened)
    before = SentCopy(NEW, "E1", "S1", "Seal drawings", opened - timedelta(minutes=1))
    after = SentCopy(NEW, "E1", "S1", "Seal drawings", opened + timedelta(minutes=1))
    assert sent_watch.match_drafts(waits, kept, [before]) == ([], [])
    assert len(sent_watch.match_drafts(waits, kept, [after])[0]) == 1


def test_a_send_heard_with_an_index_waits_for_that_index_first(env):
    """Another reply in the thread, sent a minute after, was taken by its subject before the logged one was filed."""
    conn = env[0]
    tid = sent_reply(env)
    out = FakeOutlook()
    w, clock, told = watcher(env, out)
    assert w.listen()
    final = varied(index(replies=1))
    out.send_handler(SendSeen("D1", SUBJECT, final))
    clock["now"] = AT + timedelta(minutes=2)
    out.send(index(replies=2), SUBJECT, "E1", AT + timedelta(minutes=1))  # the other: heard first
    assert told == []
    out.send(final, SUBJECT, "E2", AT + timedelta(minutes=2))
    assert len(told) == 1 and out.copied == ["E2"] and t_mail(conn, tid).capture == told[0].capture


def test_after_a_few_minutes_its_subject_and_time_will_do(env):
    out = FakeOutlook()
    sent_reply(env)
    w, clock, told = watcher(env, out)
    assert w.listen()
    out.send_handler(SendSeen("D1", SUBJECT, index(replies=1)))
    out.send(index(replies=2), SUBJECT, "E1", AT + timedelta(minutes=1))
    assert told == []
    clock["now"] = AT + timedelta(minutes=6)
    w.tick()
    assert len(told) == 1 and out.copied == ["E1"]
