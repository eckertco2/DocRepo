"""Release 5.139, Log progress and waits (the design workspace's docs/mods/email-progress-plan.md, decisions 580 to 598),
without Qt: what Enter keeps, the wait's words, what ends it, the follow-up as the task's Reminder, Ask for an update's
wait, Waiting on others, schema 26 and the Execution wheel's NE. Every name, address and email here is made up."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from docrepo import ask_update, capacity, conversations, db, edits, lists, msg, progress, tasks, waits, wheels_config
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, SaveError, email_rows, save_capture
from msg_builder import FakeEmail, build

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 8, 9, 0)  # a Thursday
TODAY = AT.date()
RIGGING, INSTALLATION = "T000012", "T000008"
ME, PRIYA, MIKE = "P001", "P002", "P004"
GUID = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")


@pytest.fixture
def env(data_root, fs):
    c = db.connect(fs, data_root)
    load_sample(c)
    capacity.rebuild_all(c, TODAY, SETTINGS)
    yield c, data_root, fs
    c.close()


def logged(env, line: str = "Asked Mike for the crane vendor's quote", on=(MIKE,), choice: str = "3d", at: datetime = AT,
           email: progress.Email | None = None, task: str = RIGGING) -> progress.Logged:
    conn, root, fs = env
    day = progress.follow_up_day(choice, at.date(), range(5))
    return progress.log_progress(conn, root, fs, SETTINGS, task_id=task, line=line, on=list(on), follow_up=day, at=at, email=email, choice=choice)


def reply(env, sender: str = "Mike Ortiz <mike.ortiz@example.com>", index: bytes | None = None, at: datetime = AT + timedelta(days=1),
          task: str = RIGGING) -> str:
    """An email captured on the task, as a drag would save it."""
    conn, root, fs = env
    e = msg.read(build(FakeEmail(subject="RE: Crane quote", sender=sender, conversation_index=index, message_id=f"<{at:%H%M%S}@example.com>",
                                 sent=at.replace(tzinfo=timezone.utc))))
    return save_capture(conn, root, fs, SETTINGS, CaptureDraft(task=task, types={"note"}, files=email_rows(e)), at).capture_id or ""


def set_reminder(env, day: str | None, task: str = RIGGING) -> None:
    tasks.update_task(env[0], SETTINGS, task, at=AT - timedelta(days=1), via="test", reminder=day)


# ================= what Enter keeps (decisions 586 to 591) =================
def test_a_line_with_nobody_waited_on_is_only_logged(env):
    conn = env[0]
    done = logged(env, line="Called the crane vendor", on=())
    m = Model(conn)
    t = m.task(RIGGING)
    assert t.current_status == "Called the crane vendor" and done.wait is None and done.follow_up is None
    assert waits.current(m, RIGGING) is None and t.reminder is None
    c = m.captures[done.capture]
    assert c.types == ["update"] and c.task == RIGGING


def test_a_wait_starts_with_its_follow_up_as_the_reminder(env):
    conn = env[0]
    done = logged(env)
    m = Model(conn)
    w = waits.current(m, RIGGING)
    assert w is not None and w.on == (MIKE,) and w.line == "Asked Mike for the crane vendor's quote" and w.capture == done.capture
    assert w.follow_up == "2026-10-13" and m.task(RIGGING).reminder == "2026-10-13"  # 3 workdays after Thursday: Tuesday
    assert waits.words(m, w, TODAY) == "waiting on Mike since today · follow up Tue"
    assert waits.row_text(m, RIGGING, TODAY + timedelta(days=1)) == "waiting on Mike · Thu"
    assert waits.tip(m, w, TODAY) == ("Waiting on Mike Ortiz since Thu 8 Oct: Asked Mike for the crane vendor's quote. Follow up Tue 13 Oct.")
    assert any(e.field == waits.FIELD and e.to_value == "Mike Ortiz" for e in m.status if e.task == RIGGING)


def test_a_not_started_task_goes_in_progress(env):
    conn = env[0]
    tid = tasks.create_task(conn, SETTINGS, title="Order the spare seal", at=AT, created_by="test", state="Not started")
    done = logged(env, task=tid, on=())
    assert done.state == "In progress" and Model(conn).task(tid).state == "In progress"


def test_nothing_is_kept_without_a_line_or_on_a_closed_task(env):
    conn = env[0]
    with pytest.raises(SaveError):
        logged(env, line="  ")
    tasks.update_task(conn, SETTINGS, INSTALLATION, at=AT, via="test", state="Closed")
    with pytest.raises(SaveError, match="closed"):
        logged(env, task=INSTALLATION)
    assert Model(conn).waits == []


def test_the_email_is_kept_as_a_progress_t_mail(env):
    conn = env[0]
    index = conversations.new_index(AT, GUID)
    done = logged(env, email=progress.Email("Crane quote", index, "D1", "S1"))
    t = next(x for x in Model(conn).t_mails if x.id == done.t_mail)
    assert (t.kind, t.task, t.conversation) == ("progress", RIGGING, GUID.hex().upper())
    assert waits.current(Model(conn), RIGGING).t_mail == done.t_mail


def test_the_follow_up_choice_is_remembered(env):
    conn = env[0]
    assert progress.last_follow_up(conn) == "3d"
    logged(env, choice="1w")
    assert progress.last_follow_up(conn) == "1w"
    assert progress.follow_up_day("1d", date(2026, 10, 9), range(5)) == date(2026, 10, 12)  # Friday's tomorrow is Monday
    assert progress.follow_up_day("2w", TODAY, range(5)) == date(2026, 10, 22)
    assert progress.follow_up_day("none", TODAY, range(5)) is None


# ================= the reminder (decision 588) =================
def test_an_earlier_reminder_stays_and_the_follow_up_takes_its_place_after(env):
    conn, root, fs = env
    set_reminder(env, "2026-10-09")
    logged(env)  # follow-up Tue 13
    assert Model(conn).task(RIGGING).reminder == "2026-10-09"
    edits.reminders_to_today(conn, root, fs, SETTINGS, datetime(2026, 10, 9, 8, 0))
    assert Model(conn).task(RIGGING).reminder == "2026-10-13"


def test_a_later_reminder_comes_back_after_the_follow_up(env):
    conn, root, fs = env
    set_reminder(env, "2026-10-20")
    logged(env)
    m = Model(conn)
    assert m.task(RIGGING).reminder == "2026-10-13" and waits.current(m, RIGGING).reminder_before == "2026-10-20"
    edits.reminders_to_today(conn, root, fs, SETTINGS, datetime(2026, 10, 13, 8, 0))
    m = Model(conn)
    assert m.task(RIGGING).reminder == "2026-10-20"
    w = waits.current(m, RIGGING)
    assert w.late(date(2026, 10, 13)) and waits.words(m, w, date(2026, 10, 13)) == "no reply from Mike since Thu"


# ================= what ends a wait (decision 581) =================
def test_an_email_from_the_person_waited_on_ends_it_and_its_reminder(env):
    conn = env[0]
    set_reminder(env, "2026-10-20")
    logged(env)
    reply(env)
    m = Model(conn)
    assert waits.current(m, RIGGING) is None and m.waits[-1].ended_by == "reply"
    assert m.task(RIGGING).reminder == "2026-10-20"  # the task's own comes back


def test_an_email_from_someone_else_doesnt(env):
    conn = env[0]
    logged(env)
    reply(env, sender="Ann Example <ann@example.com>")
    assert waits.current(Model(conn), RIGGING) is not None


def test_a_reply_in_its_conversation_ends_it_but_its_own_sent_copy_doesnt(env):
    conn = env[0]
    index = conversations.new_index(AT, GUID)
    logged(env, email=progress.Email("Crane quote", index))
    reply(env, sender="Owner Example <owner@example.com>", index=bytes.fromhex(index))  # the sent copy: the same whole index
    assert waits.current(Model(conn), RIGGING) is not None
    reply(env, sender="Dana Example <dana@example.com>", index=bytes.fromhex(index) + bytes([0x80, 0, 0, 0, 1]))  # Dana answers for Mike
    m = Model(conn)
    assert waits.current(m, RIGGING) is None and m.task(RIGGING).reminder is None


def test_got_it_ends_it_and_takes_its_reminder(env):
    conn = env[0]
    logged(env)
    assert progress.got_it(conn, SETTINGS, RIGGING, AT + timedelta(hours=2))
    m = Model(conn)
    assert waits.current(m, RIGGING) is None and m.waits[-1].ended_by == "got it" and m.task(RIGGING).reminder is None
    assert not progress.got_it(conn, SETTINGS, RIGGING, AT + timedelta(hours=3))


def test_a_newer_log_progress_starts_the_next_wait(env):
    conn = env[0]
    logged(env)
    logged(env, line="Followed up with Mike and Priya", on=(MIKE, PRIYA), choice="1w", at=AT + timedelta(days=5))
    m = Model(conn)
    first, second = m.waits
    assert first.ended_by == "logged again" and waits.current(m, RIGGING) == second
    assert waits.who(m, second) == "Mike and Priya" and m.task(RIGGING).reminder == second.follow_up


def test_closing_the_task_ends_it(env):
    conn = env[0]
    logged(env)
    tasks.update_task(conn, SETTINGS, RIGGING, at=AT, via="test", state="Closed")
    assert waits.current(Model(conn), RIGGING) is None


def test_more_people_read_short():
    m = SimpleModel({"P1": "Dana Ortiz", "P2": "Mike Ortiz", "P3": "Priya Shah"})
    w = waits.Wait(1, "T1", "2026-10-08 09:00:00", "", ("P1", "P2", "P3"), None, None, None, None, None, None)
    assert waits.who(m, w) == "Dana and 2 more" and waits.who(m, w, full=True) == "Dana Ortiz, Mike Ortiz and Priya Shah"
    assert waits.day_words("2026-09-30 09:00:00", TODAY) == "30 Sep"


class SimpleModel:
    def __init__(self, names: dict[str, str]) -> None:
        self.names = names

    def person_name(self, p: str) -> str:
        return self.names[p]


# ================= where it shows =================
def test_waiting_on_others_lists_a_waiting_task_by_its_follow_up(env):
    conn = env[0]
    tid = tasks.create_task(conn, SETTINGS, title="Seal drawings", at=AT, created_by="test", state="In progress", leads=[ME])
    waiting = next(x for x in lists.LISTS if x.id == "waiting")
    assert tid not in [t.id for t in lists.list_tasks(Model(conn), waiting, TODAY, ME)]
    logged(env, task=tid, choice="1d")
    found = [t.id for t in lists.list_tasks(Model(conn), waiting, TODAY, ME)]
    assert found[0] == tid  # the soonest follow-up first


def test_ask_for_an_update_starts_a_wait_on_the_people_asked(env):
    conn = env[0]
    t_mail = conversations.record_t_mail(conn, RIGGING, ask_update.KIND, "2026-10-08 09:00:00", "", untagged=True)
    assert ask_update.start_wait(conn, SETTINGS, RIGGING, t_mail, AT) is not None
    m = Model(conn)
    w = waits.current(m, RIGGING)
    assert w.on == (MIKE,) and w.line == "Asked Mike for an update" and w.t_mail == t_mail and w.follow_up == "2026-10-13"
    assert m.task(RIGGING).reminder == "2026-10-13"


def test_people_and_task_from_the_email(env):
    conn = env[0]
    m = Model(conn)
    assert progress.people_in(m, "Mike Ortiz <mike.ortiz@example.com>; Owner Example", ME) == [MIKE]
    assert progress.people_in(m, "Someone Else <someone@example.com>", ME) == []
    index = conversations.new_index(AT, GUID)
    logged(env, email=progress.Email("Crane quote", index))
    answer = progress.Email("RE: Crane quote", index + "8000000001")
    assert progress.task_for(Model(conn), answer) == (RIGGING, "from conversation")
    assert progress.task_for(Model(conn), progress.Email("Unrelated", "")) == (None, "")


# ================= schema 26, and the wheel =================
def test_t_mails_take_progress_and_waits_end_only_three_ways(env):
    conn = env[0]
    conn.execute("INSERT INTO t_mails (task, kind, opened) VALUES (?, 'progress', '2026-11-11 09:00:00')", (RIGGING,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO waits (task, since, ended, ended_by) VALUES (?, '2026-11-11', '2026-11-12', 'forgot')", (RIGGING,))
    assert db.SCHEMA_VERSION >= 26


#: The default file as releases 5.139 to 5.251 wrote it, Log progress last on the Execution wheel: a constant of its own since
#: release 5.252 added SW and NW after it (the group C plan's decision 1153), and moved current.open's suggestion off NW.
#: Release 5.264 (the email intake's decision 1222) adds Review the sort on SE after A meeting invite.
TEXT_5_252 = (wheels_config.DEFAULT_TEXT
              .replace(wheels_config._INVITE_LINE + ",\n" + wheels_config._SORT_SLOT.replace("{nl}", "\n") + "\n      }",
                       wheels_config._INVITE_LINE + "\n      }")
              .replace(wheels_config._SET_COMMENT, wheels_config._OLD_SET_COMMENT))
TEXT_5_139 = (TEXT_5_252
              .replace(wheels_config._MAIL_INVITE_END.replace("{nl}", "\n"), wheels_config._OLD_EXECUTION_END.replace("{nl}", "\n"))
              .replace(wheels_config._CURRENT_COMMENT, wheels_config._OLD_CURRENT_COMMENT))


def test_the_execution_wheel_gets_log_progress_once():
    assert "mail.new" not in TEXT_5_139 and TEXT_5_139.count(wheels_config._NE_SLOTS) == 1
    old = TEXT_5_139.replace(wheels_config._NE_SLOTS, wheels_config._OLD_W_SLOT)
    assert old != TEXT_5_139 and "progress.log" not in old
    assert wheels_config.progress_slot(old) == TEXT_5_139
    assert wheels_config.progress_slot(TEXT_5_139) == TEXT_5_139
    assert wheels_config.progress_slot(wheels_config.DEFAULT_TEXT) == wheels_config.DEFAULT_TEXT
    changed = old.replace('"label": "Find files"', '"label": "Files"')  # a wheel the owner changed stays theirs
    assert wheels_config.progress_slot(changed) == changed
    # Then release 5.252's upgrade and 5.264's, chained after it, bring it to today's default.
    assert wheels_config.sort_slot(wheels_config.mail_invite_slots(wheels_config.progress_slot(old))) == wheels_config.DEFAULT_TEXT


# ================= outlook.py's side, with fake COM objects (decisions 584 and 590) =================
class _Draft:
    Class, Sent = 43, False

    def __init__(self, subject: str = "Crane quote", entry: str = "") -> None:
        self.Subject, self.EntryID, self.ConversationIndex = subject, entry, ""
        self.Parent = SimpleNamespaceLike(StoreID="S1")
        self.events: list[str] = []
        self.inspector = SimpleNamespaceLike(Activate=lambda: self.events.append("activate"))

    def Save(self):  # noqa: N802 - Outlook's name
        self.events.append("save")
        self.EntryID = "D1"

    def Send(self):  # noqa: N802
        self.events.append("send")

    @property
    def GetInspector(self):  # noqa: N802
        return self.inspector

    @property
    def Body(self):  # noqa: N802
        raise AssertionError("Log progress must not read an email's body")


class SimpleNamespaceLike:
    def __init__(self, **kw) -> None:
        self.__dict__.update(kw)


def _outlook_with(monkeypatch, window_class: int, current=None, inline=None):
    from docrepo import outlook

    explorer = SimpleNamespaceLike(ActiveInlineResponse=inline, Activate=lambda: None)
    window = SimpleNamespaceLike(Class=window_class, CurrentItem=current)
    app = SimpleNamespaceLike(ActiveWindow=lambda: window, ActiveExplorer=lambda: explorer, ActiveInspector=lambda: window)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    monkeypatch.setattr(outlook, "connect", lambda: (app, "GetActiveObject"))
    return outlook


def test_the_draft_in_its_own_window_is_saved_for_its_place_and_read_without_its_body(monkeypatch):
    d = _Draft()
    outlook = _outlook_with(monkeypatch, 35, current=d)
    found = outlook.front_draft(None)
    assert found is not None and not found.inline and (found.subject, found.entry_id, found.store_id) == ("Crane quote", "D1", "S1")
    assert d.events == ["save"]


def test_an_inline_reply_is_found_in_the_main_window(monkeypatch):
    d = _Draft("RE: Crane quote", entry="D2")
    outlook = _outlook_with(monkeypatch, 34, inline=d)
    found = outlook.front_draft(None)
    assert found is not None and found.inline and found.entry_id == "D2" and d.events == []


def test_no_email_being_written_is_none(monkeypatch):
    outlook = _outlook_with(monkeypatch, 34, inline=None)
    assert outlook.front_draft(None) is None
    sent = _Draft()
    sent.Sent = True
    outlook = _outlook_with(monkeypatch, 35, current=sent)
    assert outlook.front_draft(None) is None


class _Recording(_Draft):
    """A draft that records each of its fields set once it's been found (release 5.164)."""

    def __setattr__(self, name: str, value) -> None:
        if self.__dict__.get("found"):
            self.__dict__.setdefault("fields_set", []).append(name)
        super().__setattr__(name, value)


def test_send_sets_nothing_first(monkeypatch):
    """Release 5.164, decision 750 (no deferred delivery): a local time pywin32 hands Outlook as UTC, which Outlook reads
    back as local time, held the email in the Outbox for hours. ``send_draft`` now only sends."""
    d = _Recording(entry="D1")
    outlook = _outlook_with(monkeypatch, 35, current=d)
    found = outlook.front_draft(None)
    d.found = True
    outlook.send_draft(found)
    assert d.events == ["send"] and d.__dict__.get("fields_set", []) == []
    assert "DeferredDeliveryTime" not in d.__dict__
    assert outlook.show_draft(found) and d.events[-1] == "activate"


# ---- a reply in the reading pane, popped out and sent (release 5.198, decision 878) ----
class _Explorer:
    """Outlook's main window: the reply its reading pane holds, until ``looks`` more looks once it's popped out (None:
    it never lets go)."""

    def __init__(self) -> None:
        self.inline = None
        self.looks: int | None = 0
        self.popped = False
        self.events: list[str] = []

    @property
    def ActiveInlineResponse(self):  # noqa: N802 - Outlook's name
        if self.popped and self.looks is not None:
            if self.looks <= 0:
                self.inline = None
            else:
                self.looks -= 1
        return self.inline

    def let_go(self) -> None:
        self.popped = True

    def Activate(self):  # noqa: N802
        self.events.append("activate")


class _Inspector:
    def __init__(self, item) -> None:
        self.CurrentItem = item  # noqa: N815
        self.events: list[str] = []

    def Activate(self):  # noqa: N802
        self.events.append("activate")


class _Inline(_Draft):
    """A reply in the reading pane: Outlook refuses its Send while the reading pane holds it, as Microsoft documents;
    Display pops it out into an Inspector of its own."""

    def __init__(self, explorer: _Explorer, app, subject: str = "RE: Crane quote", entry: str = "D2", refuse_send: bool = False) -> None:
        super().__init__(subject, entry)
        self.explorer, self.app, self.refuse_send = explorer, app, refuse_send
        explorer.inline = self

    def Save(self):  # noqa: N802 - a reply Outlook has saved before keeps its EntryID
        self.events.append("save")
        self.EntryID = self.EntryID or "D1"

    def Display(self):  # noqa: N802
        self.events.append("display")
        self.app.inspectors.append(_Inspector(self))
        self.explorer.let_go()

    def Send(self):  # noqa: N802
        if self.explorer.inline is self:
            raise RuntimeError("The Send method can't be used on an inline response")
        if self.refuse_send:
            raise RuntimeError("operation aborted")
        self.events.append("send")


class _App:
    """Outlook with a reading pane, its Inspectors and its Session."""

    def __init__(self) -> None:
        self.explorer = _Explorer()
        self.inspectors: list[_Inspector] = []
        self.looked: list[tuple] = []
        self.kept = None
        self.Session = SimpleNamespaceLike(GetItemFromID=self._find)  # noqa: N815

    def _find(self, *ids):
        self.looked.append(ids)
        if self.kept is None:
            raise RuntimeError("not found")
        return self.kept

    def ActiveWindow(self):  # noqa: N802
        return SimpleNamespaceLike(Class=34)

    def ActiveExplorer(self):  # noqa: N802
        return self.explorer

    def ActiveInspector(self):  # noqa: N802
        return self.inspectors[-1] if self.inspectors else None


def _inline_outlook(monkeypatch, **kw):
    from docrepo import outlook

    app = _App()
    reply = _Inline(app.explorer, app, **kw)
    app.kept = reply  # Outlook's GetItemFromID gives the same email back
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    monkeypatch.setattr(outlook, "connect", lambda: (app, "GetActiveObject"))
    return outlook, app, reply


def test_a_reply_in_the_reading_pane_is_popped_out_found_again_and_sent(monkeypatch):
    outlook, app, reply = _inline_outlook(monkeypatch)
    app.explorer.looks = 3  # the reading pane lets go after three looks
    found = outlook.front_draft(None)
    assert found is not None and found.inline
    waited: list[float] = []
    outlook.send_draft(found, wait=waited.append)
    assert reply.events == ["save", "display", "send"]  # saved, so the fresh copy has its words; popped out; sent
    assert waited == [outlook.POP_OUT_STEP] * 3 and app.looked == [("D2", "S1")]
    assert found.popped_out and found.window is app.inspectors[-1]


def test_without_its_place_the_new_windows_email_is_sent(monkeypatch):
    outlook, app, reply = _inline_outlook(monkeypatch)
    app.kept = None  # GetItemFromID fails
    found = outlook.front_draft(None)
    outlook.send_draft(found, wait=lambda s: None)
    assert reply.events[-1] == "send" and app.looked == [("D2", "S1")]


def test_a_reply_that_never_pops_out_isnt_sent_and_comes_back(monkeypatch):
    outlook, app, reply = _inline_outlook(monkeypatch)
    app.explorer.looks = None
    found = outlook.front_draft(None)
    waited: list[float] = []
    with pytest.raises(outlook.OutlookError, match="in time"):
        outlook.send_draft(found, wait=waited.append)
    assert "send" not in reply.events and len(waited) == round(outlook.POP_OUT_SECONDS / outlook.POP_OUT_STEP)
    assert outlook.show_draft(found) and app.inspectors[-1].events == ["activate"]  # its own window, for the owner's Send


def test_a_refused_fresh_send_comes_back_in_its_new_window(monkeypatch):
    outlook, app, reply = _inline_outlook(monkeypatch, refuse_send=True)
    found = outlook.front_draft(None)
    with pytest.raises(outlook.OutlookError, match="didn't send it"):
        outlook.send_draft(found, wait=lambda s: None)
    assert outlook.show_draft(found) and app.inspectors[-1].events == ["activate"] and app.explorer.events == []


# ---- the item about to be sent, read once more (release 5.325, decision 1592, after a separate review) ----
def _to(*names: str):
    from docrepo.save import EmailItem, Recipient

    email = EmailItem(subject="RE: Crane quote", sender="", sent="", to="; ".join(names), body="")
    email.recipients = [Recipient(n, "to", f"{n.lower()}@example.com", "smtp") for n in names]
    email.recipients_unread = 0
    return email


def _holding(monkeypatch, outlook, held: dict):
    """What each of Outlook's objects holds, by the object: its people, or None when it can't be read."""
    monkeypatch.setattr(outlook, "read_draft", lambda item, scratch: held.get(id(item)))


def _shown(outlook, found, *names: str):
    from docrepo import recipients

    found.shown = recipients.of(_to(*names)) if names else recipients.UNREAD
    return found


def test_a_popped_out_reply_fetched_as_another_object_with_other_people_isnt_sent(monkeypatch):
    """``GetItemFromID`` gave the stored draft, with someone the owner had taken off since: it went to them."""
    outlook, app, reply = _inline_outlook(monkeypatch)
    found = _shown(outlook, outlook.front_draft(None), "Mike")
    stored = _Draft("RE: Crane quote", "D2")
    app.kept = stored
    held = {id(reply): _to("Mike"), id(stored): _to("Mike", "Tom")}
    _holding(monkeypatch, outlook, held)
    with pytest.raises(outlook.NotChecked, match="wasn't what the window showed"):
        outlook.send_draft(found, wait=lambda s: None)
    assert "send" not in stored.events and "send" not in reply.events
    assert outlook.show_draft(found) and app.inspectors[-1].events == ["activate"]
    held[id(stored)] = None  # and one that can't be read any more, when it could be
    with pytest.raises(outlook.NotChecked, match="couldn't read who it goes to"):
        outlook.send_draft(found, wait=lambda s: None)
    held[id(stored)] = _to("Mike")
    outlook.send_draft(found, wait=lambda s: None)
    assert stored.events[-1] == "send" and "send" not in reply.events


def test_a_draft_in_its_own_window_is_read_again_straight_before_its_send(monkeypatch):
    d = _Draft(entry="D1")
    outlook = _outlook_with(monkeypatch, 35, current=d)
    found = _shown(outlook, outlook.front_draft(None), "Mike")
    _holding(monkeypatch, outlook, {id(d): _to("Mike", "Tom")})
    with pytest.raises(outlook.NotChecked):
        outlook.send_draft(found)
    assert "send" not in d.events
    _shown(outlook, found)  # the owner was told it couldn't be read: names that can be now haven't been seen
    with pytest.raises(outlook.NotChecked):
        outlook.send_draft(found)
    _holding(monkeypatch, outlook, {})
    outlook.send_draft(found)  # still can't be: as the window said
    assert d.events[-1] == "send"


def test_a_reply_that_wont_save_isnt_popped_out_or_sent(monkeypatch):
    """The older stored draft went, with people the owner had taken off."""
    outlook, app, reply = _inline_outlook(monkeypatch)
    found = outlook.front_draft(None)

    def refuse():
        raise RuntimeError("the disk is full")

    reply.Save = refuse
    with pytest.raises(outlook.OutlookError, match="couldn't save the reply first") as e:
        outlook.send_draft(found, wait=lambda s: None)
    assert e.value.step == "saving the reply" and "send" not in reply.events and "display" not in reply.events
    assert outlook.show_draft(found) and app.explorer.events == ["activate"]  # still in the reading pane: brought forward there


def test_one_outlook_wont_show_stays_in_the_reading_pane_and_the_main_window_comes_back(monkeypatch):
    outlook, app, reply = _inline_outlook(monkeypatch)

    def refuse():
        raise RuntimeError("no window")

    reply.Display = refuse
    found = outlook.front_draft(None)
    with pytest.raises(outlook.OutlookError, match="pop the reply out"):
        outlook.send_draft(found, wait=lambda s: None)
    assert not found.popped_out and "send" not in reply.events
    assert outlook.show_draft(found) and app.explorer.events == ["activate"]
