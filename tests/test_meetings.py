"""Release 5.127, today's meetings from the Outlook calendar (the cold-eyes plan's decisions 488 to 495), without Qt: a subject's
key, the links (schema 26), the suggestion, the day as Today shows it, the read every 5 minutes, and the read itself with a
fake Outlook: in the plan's order, only decision 488's fields, a private one's subject never read, and Outlook never started.
Since release 5.272, the week a meeting's name is picked from: its read, its rows by day, the row chosen, the narrowing, and what
a pick names and brings.
Every subject, place and name here is made up."""
from __future__ import annotations

import sqlite3
import zipfile
from datetime import date, datetime, timedelta

import pytest

from docrepo import db, meetings, outlook, tasks
from docrepo.config import Settings
from docrepo.meetings import FREE, TENTATIVE, Appointment, TodayCalendar
from docrepo.model import Model
from docrepo.safe_fs import SafeFS
from docrepo.sample import load_sample
from tests.test_migrations import ROOTS

#: The real read, kept before the tests' own stand-in (conftest's ``no_outlook_calendar``) replaces it.
REAL_READ = outlook.todays_appointments
NOW = datetime(2026, 10, 8, 10, 40)
BUSINESS, TOM = "T000010", "P003"


def at(h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, 8, h, m)


APPTS = [
    Appointment("Contractors on site", datetime(2026, 10, 8), datetime(2026, 10, 9), all_day=True, busy=FREE),
    Appointment("Morning safety huddle", at(7, 30), at(7, 45), "Control room", recurring=True),
    Appointment("Pump trial check-in", at(8, 30), at(9), "Teams"),
    Appointment("Updated: Rigging plan review", at(10, 30), at(11), "Teams"),
    Appointment("Business team meeting", at(11), at(12), "Conf room B", recurring=True),
    Appointment("Lunch", at(12), at(13), busy=FREE),
    Appointment("Tom / Me: weekly 1:1", at(13, 30), at(14), "Tom's office", recurring=True),
    Appointment("", at(15), at(15, 30), private=True),
    Appointment("Vendor call: seal supplier", at(16), at(16, 30), "Teams", busy=TENTATIVE),
]


@pytest.fixture
def conn(sample_conn):
    return sample_conn


# ---- the subject's key (decision 491) ----
@pytest.mark.parametrize("subject, key", [
    ("Business team meeting", "business team meeting"),
    ("RE: Updated: Business  Team Meeting ", "business team meeting"),
    ("FW: fwd: re:Pump trial", "pump trial"),
    ("[EXTERNAL] Accepted: Vendor call", "vendor call"),
    ("Canceled: Tentative: Lunch & learn", "lunch & learn"),
    ("Tom / Me: weekly 1:1", "tom / me: weekly 1:1"),  # a colon later on is the subject's own
    ("RE:", ""),
    ("", ""),
])
def test_a_subjects_key_sets_aside_case_and_the_prefixes(subject, key):
    assert meetings.subject_key(subject) == key


# ---- links (schema 26) ----
def test_a_link_is_kept_by_its_key_and_replaced_by_another(conn):
    link = meetings.set_link(conn, "RE: Business team meeting", BUSINESS, NOW)
    assert (link.key, link.subject, link.task, link.person) == ("business team meeting", "RE: Business team meeting", BUSINESS, None)
    meetings.set_link(conn, "business TEAM meeting", TOM, NOW)  # the same key: the link moves to Tom
    found = meetings.links(conn)
    assert list(found) == ["business team meeting"] and found["business team meeting"].person == TOM
    assert found["business team meeting"].task is None and found["business team meeting"].target == TOM


def test_a_link_needs_a_key_and_a_target_that_is_there(conn):
    with pytest.raises(meetings.LinkError, match="no subject"):
        meetings.set_link(conn, "RE:", BUSINESS, NOW)
    with pytest.raises(meetings.LinkError, match="no task T999999"):
        meetings.set_link(conn, "Weekly", "T999999", NOW)
    with pytest.raises(meetings.LinkError, match="no person P999"):
        meetings.set_link(conn, "Weekly", "P999", NOW)
    with pytest.raises(sqlite3.IntegrityError):  # a task or a person, never both and never neither
        conn.execute("INSERT INTO meeting_links (key, subject, task, person, linked) VALUES ('x', 'x', ?, ?, '2026-10-08')", (BUSINESS, TOM))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO meeting_links (key, subject, task, person, linked) VALUES ('x', 'x', NULL, NULL, '2026-10-08')")
    assert meetings.links(conn) == {}


def test_remove_and_put_back(conn):
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    old = meetings.remove_link(conn, "business team meeting")
    assert old is not None and old.task == BUSINESS and meetings.links(conn) == {}
    assert meetings.remove_link(conn, "business team meeting") is None
    meetings.put_back(conn, old, old.key)  # Undo of the Remove
    assert meetings.links(conn)["business team meeting"] == old
    meetings.put_back(conn, None, old.key)  # Undo of the first link: none
    assert meetings.links(conn) == {}


def test_a_discarded_tasks_link_isnt_live(conn):
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    conn.execute("UPDATE tasks SET discarded = '2026-10-08 09:00' WHERE id = ?", (BUSINESS,))
    m = Model(conn)
    assert meetings.live_target(m, meetings.links(conn)["business team meeting"]) is None


# ---- the suggestion (decision 491) ----
def test_the_suggestion_is_the_meeting_task_with_the_subjects_words(conn):
    m = Model(conn)
    assert meetings.suggest(m, "Business team meeting") == BUSINESS
    assert meetings.suggest(m, "RE: Weekly Business Team Meeting (Ops)") == BUSINESS  # every word of its title is there
    assert meetings.suggest(m, "Business team") is None  # its title's "meeting" isn't
    assert meetings.suggest(m, "Rigging plan") is None  # a task, but not a meeting
    assert meetings.suggest(m, "") is None


def test_an_occurrence_is_never_suggested_and_a_tie_isnt_guessed(conn):
    settings = Settings(me="P001")
    occurrence = tasks.create_task(conn, settings, title="Business team meeting 8 Oct", at=NOW, created_by="test", parents=[BUSINESS],
                                   state="In progress", meeting=True, start="2026-10-08")
    m = Model(conn)
    assert meetings.occurrence(m, m.task(occurrence)) and occurrence not in [t.id for t in meetings.meeting_tasks(m)]
    assert meetings.suggest(m, "Business team meeting 8 Oct") == BUSINESS
    one_off = tasks.create_task(conn, settings, title="Business team meeting", at=NOW, created_by="test", meeting=True)
    m = Model(conn)
    assert meetings.suggest(m, "Business team meeting", recurring=True) == BUSINESS  # the regular one for a recurring appointment
    assert meetings.suggest(m, "Business team meeting", recurring=False) == one_off  # the one-off for a single one
    tasks.create_task(conn, settings, title="Meeting business team", at=NOW, created_by="test", meeting=True)
    assert meetings.suggest(Model(conn), "Business team meeting", recurring=False) is None  # two one-offs with its words


# ---- the day as Today shows it (decisions 489 and 490) ----
def test_the_day_all_day_earlier_now_next_and_later(conn):
    meetings.set_link(conn, "Tom / Me: weekly 1:1", TOM, NOW)
    m = Model(conn)
    day = meetings.day_view(APPTS, m, meetings.links(conn), NOW)
    assert [a.subject for a in day.all_day] == ["Contractors on site"] and meetings.all_day_line(day) == "All day: Contractors on site"
    assert [x.appointment.subject for x in day.earlier] == ["Morning safety huddle", "Pump trial check-in"]
    assert [(x.appointment.title, x.when) for x in day.rest] == [
        ("Updated: Rigging plan review", "now"), ("Business team meeting", "next"), ("Lunch", "later"),
        ("Tom / Me: weekly 1:1", "later"), ("Private appointment", "later"), ("Vendor call: seal supplier", "later")]
    business = day.rest[1]
    assert business.minutes == 20 and meetings.mark_text(business) == "in 20 min" and meetings.mark_text(day.rest[0]) == "now"
    assert business.suggestion == BUSINESS and not business.linked
    assert meetings.context_words(m, business) == "Conf room B · Link to its meeting task?"
    tom = day.rest[3]
    assert tom.target == TOM and tom.agenda == 1 and meetings.context_words(m, tom) == "Tom's office · 1 on Tom Becker's agenda"
    private = day.rest[4]
    assert private.appointment.key == "" and meetings.context_words(m, private) == "" and not private.suggestion
    assert day.lead is day.rest[0] and day.count == 8  # under way, so it's the side panel's line


def test_a_free_one_is_never_the_next_and_a_linked_one_counts_its_agenda(conn):
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    m = Model(conn)
    noon = datetime(2026, 10, 8, 11, 30)
    day = meetings.day_view(APPTS, m, meetings.links(conn), noon)
    assert [(x.appointment.title, x.when) for x in day.rest[:3]] == [("Business team meeting", "now"), ("Lunch", "later"),
                                                                     ("Tom / Me: weekly 1:1", "next")]
    business = day.rest[0]
    assert business.target == BUSINESS and business.agenda == 4 and meetings.context_words(m, business) == "Conf room B · 4 on its agenda"
    assert meetings.mark_text(day.rest[1]) == ""  # Free: grey, and no mark
    assert day.rest[2].minutes == 120 and meetings.until_text(120) == "in 2 h" and meetings.until_text(125) == "in 2 h 5 min"
    late = meetings.day_view(APPTS, m, {}, datetime(2026, 10, 8, 17))
    assert late.rest == () and late.lead is None and len(late.earlier) == 8


def test_a_linked_task_named_otherwise_is_named(conn):
    meetings.set_link(conn, "Ops weekly", BUSINESS, NOW)
    m = Model(conn)
    day = meetings.day_view([Appointment("Ops weekly", at(11), at(12))], m, meetings.links(conn), NOW)
    assert meetings.context_words(m, day.rest[0]) == "Business team meeting · 4 on its agenda"


@pytest.mark.parametrize("start, end, text", [
    (at(9), at(10), "09:00–10:00"),
    (datetime(2026, 10, 7, 23), at(1), "until 01:00"),
    (at(23), datetime(2026, 10, 9, 1), "from 23:00"),
    (at(22), datetime(2026, 10, 9), "22:00–00:00"),
])
def test_a_meetings_time(start, end, text):
    assert meetings.time_text(Appointment("x", start, end), date(2026, 10, 8)) == text


def test_minutes_until_round_up():
    assert meetings.minutes_until(at(11), datetime(2026, 10, 8, 10, 40, 30)) == 20
    assert meetings.until_text(0) == "in 1 min"


# ---- read at most every 5 minutes (decision 493) ----
def test_the_calendar_is_read_when_due_and_on_f5():
    reads = []
    cal = TodayCalendar(read=lambda day: reads.append(day) or list(APPTS))
    cal.get(NOW)
    cal.get(NOW + timedelta(minutes=4))
    assert len(reads) == 1 and cal.appointments == tuple(APPTS) and cal.read_at == NOW
    cal.get(NOW + timedelta(minutes=5))
    assert len(reads) == 2
    cal.forget()  # F5
    cal.get(NOW + timedelta(minutes=6))
    assert len(reads) == 3
    cal.get(NOW + timedelta(minutes=6), force=True)
    assert len(reads) == 4


def test_a_failed_read_keeps_the_list_and_says_why_once():
    answers: list = [list(APPTS), outlook.CalendarProblem("busy", "busy", "reading", "0x8001010A"),
                     outlook.CalendarProblem("busy", "busy", "reading", "0x8001010A"), outlook.CalendarProblem("refused", "no", "reading", "x")]

    def read(day):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    cal = TodayCalendar(read=read)
    cal.get(NOW)
    cal.get(NOW + timedelta(minutes=5))
    assert cal.kind == "busy" and cal.appointments == tuple(APPTS)  # kept
    assert cal.tell() == "Today's meetings: Outlook is busy (a dialog may be open in it), so the list is the one read at 10:40."
    assert cal.quiet_line(8) == "Outlook is busy (a dialog may be open in it) now; this is the list read at 10:40."
    cal.get(NOW + timedelta(minutes=10))
    assert cal.tell() == ""  # the same problem: said once
    cal.get(NOW + timedelta(minutes=15))
    told = cal.tell()
    assert "refused to give DocRepo the calendar" in told and "Troubleshooting report" in told


def test_outlook_not_open_is_the_quiet_line_only_and_a_new_day_starts_afresh():
    def closed(day):
        raise outlook.CalendarProblem("closed", "Outlook isn't open.", "finding Outlook", "")

    cal = TodayCalendar(read=closed)
    cal.get(NOW)
    assert cal.tell() == "" and cal.quiet_line(0) == "Outlook isn't open, so there are no meetings here. They show once it's open."
    cal = TodayCalendar(read=lambda day: list(APPTS) if day == NOW.date() else [])
    cal.get(NOW)
    cal.get(datetime(2026, 10, 9, 8))
    assert cal.appointments == () and cal.quiet_line(0) == "No meetings on your calendar today."
    cal.read = lambda day: (_ for _ in ()).throw(RuntimeError("surprise"))
    cal.get(datetime(2026, 10, 9, 8, 6))
    assert cal.kind == "failed" and cal.appointments == ()


# ---- reading Outlook (decision 488), with a fake ----
class FakeItem:
    """An appointment that records each field read."""

    def __init__(self, log: list[str], **fields) -> None:
        self._log, self._fields = log, fields

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        self._log.append(name)
        if name in self._fields.get("refuse", ()):
            raise RuntimeError("refused")
        return self._fields.get(name)


class FakeItems:
    def __init__(self, calls: list, found: list) -> None:
        object.__setattr__(self, "_calls", calls)
        object.__setattr__(self, "_found", found)

    def __setattr__(self, name, value):
        self._calls.append(("set", name, value))

    def Sort(self, key):  # noqa: N802 - Outlook's name
        self._calls.append(("Sort", key))

    def Restrict(self, text):  # noqa: N802
        self._calls.append(("Restrict", text))
        return FakeFound(self._found, self._calls)


class FakeFound:
    def __init__(self, found: list, calls: list) -> None:
        self._found, self._calls, self._n = found, calls, 0

    def GetFirst(self):  # noqa: N802
        self._calls.append(("GetFirst",))
        self._n = 0
        return self._found[0] if self._found else None

    def GetNext(self):  # noqa: N802
        self._n += 1
        return self._found[self._n] if self._n < len(self._found) else None


class FakeApp:
    def __init__(self, found: list) -> None:
        self.calls: list = []
        app = self

        class Folder:
            @property
            def Items(self):  # noqa: N802
                app.calls.append(("Items",))
                return FakeItems(app.calls, found)

        class Session:
            def GetDefaultFolder(self, n):  # noqa: N802
                app.calls.append(("GetDefaultFolder", n))
                return Folder()

        self.Session = Session()


def item(log, subject, start, end, **more):
    fields = {"Subject": subject, "Start": start, "End": end, "Location": "Room 2", "AllDayEvent": False, "BusyStatus": 2,
              "MeetingStatus": 0, "Sensitivity": 0, "IsRecurring": False}
    return FakeItem(log, **{**fields, **more})


def test_the_read_is_in_the_plans_order_and_reads_only_decision_488s_fields():
    log: list[str] = []
    found = [item(log, "Morning safety huddle", at(7, 30), at(7, 45)),
             item(log, "Cancelled review", at(9), at(10), MeetingStatus=outlook.OL_MEETING_RECEIVED_AND_CANCELED),
             item(log, "Doctor", at(11), at(12), Sensitivity=outlook.OL_PRIVATE, Location="Clinic"),
             item(log, "Yesterday's", datetime(2026, 10, 7, 9), datetime(2026, 10, 7, 10)),  # Restrict misread: dropped
             item(log, "Lunch", at(12), at(13), BusyStatus=FREE, Location=None),
             item(log, "Spring outage", datetime(2026, 10, 8), datetime(2026, 10, 9), AllDayEvent=True, refuse=("Location",))]
    app = FakeApp(found)
    got, seen, refused = outlook.read_calendar(app, date(2026, 10, 8))
    assert [c[0] for c in app.calls[:6]] == ["GetDefaultFolder", "Items", "Sort", "set", "Restrict", "GetFirst"]
    assert app.calls[0] == ("GetDefaultFolder", outlook.OL_FOLDER_CALENDAR) and app.calls[2] == ("Sort", "[Start]")
    assert app.calls[3] == ("set", "IncludeRecurrences", True)
    assert app.calls[4] == ("Restrict", outlook.calendar_filter(date(2026, 10, 8)))
    assert set(log) <= set(outlook.CALENDAR_FIELDS)  # never attendees, the organizer or the body
    assert seen == 6 and refused == {"Location"}
    assert [(a.title, a.location, a.private, a.free, a.all_day) for a in got] == [
        ("Morning safety huddle", "Room 2", False, False, False), ("Private appointment", "", True, False, False),
        ("Lunch", "", False, True, False), ("Spring outage", "", False, False, True)]
    assert log.count("Subject") == 3  # the huddle, lunch and the outage: never the private one's, the cancelled one's or yesterday's
    private_log: list[str] = []
    outlook.appointment_of(item(private_log, "Doctor", at(11), at(12), Sensitivity=outlook.OL_CONFIDENTIAL, Location="Clinic"),
                           date(2026, 10, 8), set())
    assert "Subject" not in private_log and "Location" not in private_log and "Sensitivity" == private_log[0]


def test_the_read_stops_at_its_limit():
    log: list[str] = []
    app = FakeApp([item(log, f"Stand-up {n}", at(9), at(10)) for n in range(5)])
    got, seen, _ = outlook.read_calendar(app, date(2026, 10, 8), limit=3)
    assert seen == 3 and len(got) == 3


def test_restricts_dates_are_windows_own_short_date_and_time(monkeypatch):
    text = outlook.restrict_stamp(datetime(2026, 11, 12, 0, 0))
    assert "2026" in text and "12" in text and ":00:00" not in text  # no seconds
    monkeypatch.setattr(outlook.os, "name", "posix")
    assert outlook.restrict_stamp(datetime(2026, 11, 12, 0, 0)) == "11/12/2026 12:00 AM"
    assert outlook.calendar_filter(date(2026, 11, 12)) == "[Start] < '11/13/2026 12:00 AM' AND [End] > '11/12/2026 12:00 AM'"


def test_problems_are_sorted_by_their_codes():
    class ComError(Exception):
        pass

    assert outlook.problem_kind(ComError(-2147418111, "Call was rejected by callee.", None, None)) == "busy"  # 0x80010001
    assert outlook.problem_kind(ComError(-2147352567, "Exception occurred.", (0, "Outlook", "x", None, 0, -2147467260), None)) == "refused"
    assert outlook.problem_kind(ComError(-2147467259, "Unspecified error", None, None)) == "failed"


def test_reading_never_starts_outlook(monkeypatch):
    client = pytest.importorskip("win32com.client")
    started = []
    monkeypatch.setattr(client, "GetActiveObject", lambda name: (_ for _ in ()).throw(OSError(-2147221021, "Operation unavailable")))
    monkeypatch.setattr(client, "Dispatch", lambda name: started.append(name))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    before = list(outlook.PROBLEMS)
    with pytest.raises(outlook.CalendarProblem) as caught:
        REAL_READ(date(2026, 10, 8))
    assert caught.value.kind == "closed" and started == [] and list(outlook.PROBLEMS) == before  # not kept as a problem
    assert outlook.CALENDAR_READS[-1].problem == "closed"


def test_a_running_outlook_is_read_and_a_busy_one_is_kept_once(monkeypatch):
    client = pytest.importorskip("win32com.client")
    log: list[str] = []
    app = FakeApp([item(log, "Business team meeting", at(11), at(12))])
    monkeypatch.setattr(client, "GetActiveObject", lambda name: app)
    found = REAL_READ(date(2026, 10, 8))
    assert [a.subject for a in found] == ["Business team meeting"]
    read = outlook.CALENDAR_READS[-1]
    assert (read.items, read.kept, read.problem) == (1, 1, "") and read.filter == outlook.calendar_filter(date(2026, 10, 8))

    class Busy:
        @property
        def Session(self):  # noqa: N802
            raise OSError(-2147418111, "Call was rejected by callee.")

    monkeypatch.setattr(client, "GetActiveObject", lambda name: Busy())
    outlook.PROBLEMS.clear()
    for _ in range(2):
        with pytest.raises(outlook.CalendarProblem) as caught:
            REAL_READ(date(2026, 10, 8))
        assert caught.value.kind == "busy"
    assert len(outlook.PROBLEMS) == 1 and "today's calendar" in outlook.PROBLEMS[0].step  # kept once


# ---- the upgrade (schema 26) ----
def test_the_version_25_root_comes_up_with_no_links_and_its_t_mails_kept(tmp_path):
    root = tmp_path / "DocRepoData-v25"
    with zipfile.ZipFile(ROOTS / "v25.zip") as z:
        z.extractall(root)
    conn = db.connect(SafeFS([root]), root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION >= 26
        assert conn.execute("SELECT count(*) FROM meeting_links").fetchone()[0] == 0
        assert [r[0] for r in conn.execute("SELECT kind FROM t_mails ORDER BY id")] == ["new", "ask"]
        meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
        assert list(meetings.links(conn)) == ["business team meeting"]
    finally:
        conn.close()


def test_the_sample_loads_with_the_link_table_empty():
    conn = db.connect_memory()
    load_sample(conn)
    assert meetings.links(conn) == {}


# ---- a meeting's name by its day (release 5.216, decisions 935 to 937) ----
def test_a_meetings_name_by_its_day_and_without_it():
    assert meetings.name_with_day(date(2026, 12, 1), "Weekly sync") == "2026-12-01 Weekly sync"
    assert meetings.name_with_day(datetime(2026, 12, 1, 9, 30), " Weekly sync ") == "2026-12-01 Weekly sync"  # the day alone
    for title in ("2026-12-01 Weekly sync", "Weekly sync 1 Dec"):  # release 5.216's form, and release 5.8's
        assert meetings.name_without_day(title, "2026-12-01") == "Weekly sync"
        assert meetings.name_without_day(title, date(2026, 12, 1)) == "Weekly sync"
    assert meetings.name_without_day("2026-11-24 Weekly sync", "2026-12-01") == "2026-11-24 Weekly sync"  # another day's: whole
    assert meetings.name_without_day("Weekly sync 24 Nov", "2026-12-01") == "Weekly sync 24 Nov"
    assert meetings.name_without_day("Weekly sync", "2026-12-01") == "Weekly sync"  # no day in it
    assert meetings.name_without_day("2026-12-01 Weekly sync", None) == "2026-12-01 Weekly sync"  # no day beside it
    assert meetings.name_without_day("1 Dec", "2026-12-01") == "1 Dec"  # only the day: whole


# ---- a meeting's name picked from Outlook (release 5.272, the design workspace's meeting-pick plan, decisions 1336 to 1341) ----
RIGGING = "T000012"


def on(d: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 10, d, h, m)


#: Today's (Thursday 8 October) and the week's: a training week begun on Monday, tomorrow's review and plant tour, nothing on
#: the weekend, Monday's regular meeting, Wednesday's walk-down, and next Thursday's, which is outside the 7 days.
WEEK = [*APPTS,
        Appointment("Training week", datetime(2026, 10, 5), datetime(2026, 10, 10), all_day=True),
        Appointment("Spring outage review", on(9, 9), on(9, 10), "Conf room B"),
        Appointment("Plant tour", datetime(2026, 10, 9), datetime(2026, 10, 10), all_day=True, busy=FREE),
        Appointment("Business team meeting", on(12, 11), on(12, 12), "Conf room B", recurring=True),
        Appointment("Spring outage walk-down", on(14, 14), on(14, 15)),
        Appointment("Pump trial wrap-up", on(15, 9), on(15, 10))]


def by_subject(rows, subject, day=None):
    return next(r for r in rows if r.appointment is not None and r.appointment.subject == subject and (day is None or r.day == day))


def listed(rows):
    return [r.head if r.appointment is None else (r.time, r.appointment.title, r.linked) for r in rows]


def test_the_week_is_read_when_due_and_on_f5_and_is_outlooks_seven_days(monkeypatch):
    asked = []
    monkeypatch.setattr(outlook, "upcoming_appointments", lambda start, days=7: asked.append((start, days)) or [])
    assert meetings.read_week(date(2026, 10, 8)) == [] and asked == [(date(2026, 10, 8), meetings.WEEK_DAYS)] and meetings.WEEK_DAYS == 7
    assert meetings.UpcomingCalendar().read is meetings.read_week
    reads = []
    cal = meetings.UpcomingCalendar(read=lambda day: reads.append(day) or list(WEEK))
    cal.get(NOW)
    cal.get(NOW + timedelta(minutes=4))
    assert reads == [NOW.date()] and cal.appointments == tuple(WEEK) and cal.read_at == NOW
    cal.get(NOW + timedelta(minutes=5))  # 5 minutes old
    cal.forget()  # F5
    cal.get(NOW + timedelta(minutes=6))
    cal.get(datetime(2026, 10, 9, 8))  # a new day: its own week, from it
    assert reads == [NOW.date(), NOW.date(), NOW.date(), date(2026, 10, 9)]


def test_a_failed_week_keeps_the_list_and_says_why_in_its_own_line():
    answers: list = [list(WEEK), outlook.CalendarProblem("busy", "busy", "reading", "0x8001010A")]

    def read(day):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    cal = meetings.UpcomingCalendar(read=read)
    cal.get(NOW)
    assert cal.line(len(WEEK)) == ""
    cal.get(NOW + timedelta(minutes=5))
    assert cal.kind == "busy" and cal.appointments == tuple(WEEK)  # kept
    assert cal.line(len(WEEK)) == "Outlook is busy (a dialog may be open in it) now; this is the list read at 10:40"

    def closed(day):
        raise outlook.CalendarProblem("closed", "Outlook isn't open.", "finding Outlook", "")

    cal = meetings.UpcomingCalendar(read=closed)
    cal.get(NOW)
    assert cal.line(0) == "Outlook isn't open, so there are no meetings to pick: type the name"
    cal = meetings.UpcomingCalendar(read=lambda day: [])
    cal.get(NOW)
    assert cal.line(0) == "No meetings in Outlook today or the next 6 days"


def test_the_weeks_rows_by_day(conn):
    meetings.set_link(conn, "Tom / Me: weekly 1:1", TOM, NOW)
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    m = Model(conn)
    rows = meetings.week_rows(WEEK, m, meetings.links(conn), NOW)
    assert listed(rows) == [
        "Today",
        ("All day", "Training week", ""),  # begun on Monday: listed once, today
        ("All day", "Contractors on site", ""),  # all day first
        ("07:30–07:45", "Morning safety huddle", ""),  # ended: kept, as notes are often written after
        ("08:30–09:00", "Pump trial check-in", ""),
        ("10:30–11:00", "Updated: Rigging plan review", ""),
        ("11:00–12:00", "Business team meeting", "its meeting task"),
        ("12:00–13:00", "Lunch", ""),
        ("13:30–14:00", "Tom / Me: weekly 1:1", "Tom Becker"),
        ("16:00–16:30", "Vendor call: seal supplier", ""),  # the private one left out: there's no name to give
        "Tomorrow",
        ("All day", "Plant tour", ""),
        ("09:00–10:00", "Spring outage review", ""),
        "Mon 12 Oct",  # no head for the weekend, which has none
        ("11:00–12:00", "Business team meeting", "its meeting task"),  # its words: not named again, as on Today
        "Wed 14 Oct",  # next Thursday's is outside the 7 days
        ("14:00–15:00", "Spring outage walk-down", "")]
    assert by_subject(rows, "Lunch").appointment.free and by_subject(rows, "Plant tour").appointment.free  # drawn grey
    assert all(r.day == r.appointment.start.date() or r.appointment.subject == "Training week" for r in rows if r.appointment)
    assert meetings.week_rows([], m, {}, NOW) == []


def test_the_row_chosen_when_the_list_opens(conn):
    m = Model(conn)
    rows = meetings.week_rows(WEEK, m, {}, NOW)
    title = lambda when: rows[meetings.chosen(rows, when)].appointment.title  # noqa: E731
    assert title(NOW) == "Updated: Rigging plan review"  # under way at 10:40
    assert title(at(11, 10)) == "Business team meeting"
    both = meetings.week_rows([Appointment("Outage planning day", at(8), at(17)), Appointment("Permit sign-off", at(10), at(11)),
                               Appointment("Coffee", at(10, 15), at(10, 45), busy=FREE)], m, {}, NOW)
    assert both[meetings.chosen(both, NOW)].appointment.title == "Permit sign-off"  # two under way: the latest to start, not Free
    assert title(at(12, 20)) == "Business team meeting"  # Lunch is Free: ended 20 minutes ago, nearer than 13:30's
    assert title(at(13)) == "Tom / Me: weekly 1:1"  # starts in 30 minutes, nearer than the one that ended an hour ago
    assert title(at(17)) == "Vendor call: seal supplier"  # ended 30 minutes ago; tomorrow's is 16 hours off
    assert title(datetime(2026, 10, 8, 6)) == "Morning safety huddle"  # none ended: the next to start
    all_day = [a for a in WEEK if a.all_day and a.start.date() == NOW.date()]
    only = meetings.week_rows(all_day, m, {}, NOW)
    assert meetings.chosen(only, NOW) == 1 and meetings.chosen([], NOW) == -1  # the first meeting; none


@pytest.mark.parametrize("typed, shown", [
    ("", None),  # every row
    ("tomorrow", ["Tomorrow", "Plant tour", "Spring outage review"]),
    ("fri", ["Tomorrow", "Plant tour", "Spring outage review"]),  # Friday is tomorrow
    ("mon", ["Mon 12 Oct", "Business team meeting"]),
    ("thu pump", ["Today", "Pump trial check-in"]),  # Thursday is today, the next one with it included
    ("Thurs PUMP", ["Today", "Pump trial check-in"]),
    ("outage", ["Tomorrow", "Spring outage review", "Wed 14 Oct", "Spring outage walk-down"]),
    ("wed outage", ["Wed 14 Oct", "Spring outage walk-down"]),
    ("review rigging", ["Today", "Updated: Rigging plan review"]),  # the subject's words, in any order
    ("business", ["Today", "Business team meeting", "Mon 12 Oct", "Business team meeting"]),
    ("tom", ["Today", "Tom / Me: weekly 1:1"]),  # Tom, not tomorrow
    ("mon tomorrow", ["Tomorrow", "Plant tour", "Spring outage review", "Mon 12 Oct", "Business team meeting"]),
    ("spring tour", []),
    ("sat", []),
])
def test_typing_narrows_by_words_and_day_words(conn, typed, shown):
    rows = meetings.week_rows(WEEK, Model(conn), {}, NOW)
    got = meetings.narrow(rows, typed, NOW.date())
    assert (got == rows) if shown is None else ([r.head if r.appointment is None else r.appointment.title for r in got] == shown)


def test_a_day_word():
    today = NOW.date()  # a Thursday
    assert meetings.day_word("today", today) == today and meetings.day_word("Tomorrow", today) == date(2026, 10, 9)
    assert meetings.day_word("thursday", today) == today and meetings.day_word("wed", today) == date(2026, 10, 14)
    assert meetings.day_word("su", today) is None and meetings.day_word("tom", today) is None and meetings.day_word("review", today) is None


def test_a_picks_name(conn):
    settings = Settings(me="P001")
    one_off = tasks.create_task(conn, settings, title="Pump trial kickoff", at=NOW, created_by="test", meeting=True)
    m = Model(conn)
    review, monday = by_subject(meetings.week_rows(WEEK, m, {}, NOW), "Spring outage review").appointment, WEEK[-3]
    assert meetings.pick_name(m, None, review) == "2026-10-09 Spring outage review"  # its day and its subject
    assert meetings.pick_name(m, RIGGING, review) == "2026-10-09 Spring outage review"  # a new meeting under a task: the same
    assert meetings.pick_name(m, BUSINESS, monday) == "2026-10-12 Business team meeting"  # a regular meeting's title, the day picked
    assert meetings.pick_name(m, BUSINESS, review) == "2026-10-09 Business team meeting"
    assert meetings.pick_name(m, one_off, review) == "Pump trial kickoff"  # a one-off's own


def test_what_a_pick_brings(conn):
    meetings.set_link(conn, "Business team meeting", BUSINESS, NOW)
    meetings.set_link(conn, "Pump trial check-in", RIGGING, NOW)
    meetings.set_link(conn, "Tom / Me: weekly 1:1", TOM, NOW)
    settings = Settings(me="P001")
    gone = tasks.create_task(conn, settings, title="Old vendor sync", at=NOW, created_by="test", meeting=True)
    meetings.set_link(conn, "Vendor call: seal supplier", gone, NOW)
    conn.execute("UPDATE tasks SET discarded = '2026-10-08 09:00' WHERE id = ?", (gone,))
    m = Model(conn)
    known = meetings.links(conn)
    brings = {a.subject: meetings.pick_target(m, known, a) for a in APPTS if not a.private}
    assert brings["Business team meeting"] == meetings.PickTarget(BUSINESS, None)  # a meeting task: picked, its own agenda
    assert brings["Pump trial check-in"] == meetings.PickTarget(RIGGING, RIGGING)  # an ordinary task: picked, its agenda shown
    assert brings["Tom / Me: weekly 1:1"] == meetings.PickTarget(None, TOM)  # a person: their agenda, the meeting top-level
    assert brings["Vendor call: seal supplier"] == meetings.PickTarget()  # a discarded task's link counts as none
    assert brings["Lunch"] == meetings.PickTarget()  # unlinked
    assert meetings.links(conn) == known  # nothing written


# ---- another date (release 5.328, decisions 1614 and 1615) ----
@pytest.mark.parametrize("typed, coming, nearest", [
    ("14 jan", date(2027, 1, 14), date(2027, 1, 14)),
    ("Jan 14", date(2027, 1, 14), date(2027, 1, 14)),
    ("thu 14 jan", date(2027, 1, 14), date(2027, 1, 14)),
    ("14th January, 2027", date(2027, 1, 14), date(2027, 1, 14)),
    ("2027-01-14", date(2027, 1, 14), date(2027, 1, 14)),
    ("2 oct", date(2027, 10, 2), date(2026, 10, 2)),  # past: next year's for an agenda, last week's for a name
    ("8 oct", date(2026, 10, 8), date(2026, 10, 8)),
    ("2026-10-02", None, date(2026, 10, 2)),
    ("29 feb", date(2028, 2, 29), date(2028, 2, 29)),
    ("31 feb", None, None),
    ("14", None, None), ("jan", None, None), ("14 ja", None, None), ("14 jab", None, None), ("14 jan review", None, None),
    ("mon", None, None), ("2026-13-01", None, None), ("", None, None),
])
def test_a_date_typed_whole(typed, coming, nearest):
    today = NOW.date()
    assert meetings.typed_day(typed, today) == coming
    assert meetings.typed_day(typed, today, past=True) == nearest


def test_a_picked_days_rows_are_that_days_past_ones_too(conn):
    m, day = Model(conn), date(2026, 10, 2)
    found = [Appointment("Contractors on site", datetime(2026, 9, 30), datetime(2026, 10, 3), all_day=True),
             Appointment("Crane lift debrief", datetime(2026, 10, 2, 15), datetime(2026, 10, 2, 16)),
             Appointment("Night call", datetime(2026, 10, 1, 23), datetime(2026, 10, 2, 0)),  # over by the day's midnight
             Appointment("Next day", datetime(2026, 10, 3, 9), datetime(2026, 10, 3, 10))]
    rows = meetings.week_rows(found, m, {}, NOW, 1, day)
    assert [(r.day, r.head or r.appointment.subject) for r in rows] == [(day, "Fri 2 Oct"), (day, "Contractors on site"), (day, "Crane lift debrief")]
    assert meetings.event_rows(found, m, {}, NOW, 1, day) == []  # an agenda takes nothing that's ended
    far = date(2027, 1, 14)
    event = Appointment("Seal vendor visit", datetime(2027, 1, 14, 9), datetime(2027, 1, 14, 10))
    assert [r.head for r in meetings.event_rows([event], m, {}, NOW, 1, far)] == ["Thu 14 Jan 2027", ""]


def test_the_last_few_days_picked_are_kept_and_a_failed_read_keeps_its_list(monkeypatch):
    reads: list[date] = []
    days = meetings.DayCalendars(read=lambda d: reads.append(d) or [APPTS[0]])
    assert meetings.DayCalendars().read is meetings.read_day
    monkeypatch.setattr(outlook, "day_appointments", lambda d: reads.append(d) or [])
    assert meetings.read_day(date(2027, 1, 14)) == [] and reads.pop() == date(2027, 1, 14)
    first = date(2027, 1, 1)
    for n in range(6):
        days.get(first + timedelta(days=n), NOW)
    assert len(days.kept) == meetings.DAYS_KEPT == 5 and first not in days.kept
    last = first + timedelta(days=5)
    assert days.get(last, NOW + timedelta(minutes=4)).appointments and len(reads) == 6  # kept
    days.get(first, NOW)
    assert len(reads) == 7  # let go, so read again

    def busy(d):
        raise outlook.CalendarProblem("busy", "busy", "reading", "0x8001010A")

    days.kept[last].read = busy
    days.forget()
    cal = days.get(last, NOW + timedelta(minutes=4))
    assert cal.appointments == (APPTS[0],)
    assert cal.line(1) == "Outlook is busy (a dialog may be open in it) now; this is the list read at 10:40"
    empty = meetings.DayCalendars(read=lambda d: []).get(date(2027, 1, 14), NOW)
    assert empty.line(0) == "No meetings in Outlook on Thu 14 Jan 2027"
