"""Release 5.224, ``python -m docrepo calendar-try`` (the design workspace's calendar agendas plan, decisions 979 and 1000),
without Qt: the range's filter across a month's end; ``read_range`` against a made-up calendar whose Restrict honours its
dates, as Outlook's does (recurrences and private ones counted, a private one's subject never read, the limit); the try's
report, counts and times only, with no made-up subject or place in it and nothing written to Outlook; the warm reads
against decision 1000; the command with no Outlook; and the week's read a meeting's name is picked from (release 5.272).
Every subject and place here is made up."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pytest

from docrepo import cli, outlook
from docrepo.outlook import TriedRead

#: The week's real read (release 5.272), kept before the tests' own stand-in (conftest's ``no_outlook_calendar``) replaces it.
REAL_WEEK = outlook.upcoming_appointments
REAL_DAY = outlook.day_appointments

START = date(2026, 11, 25)  # a Wednesday: its 14 days run into December, to Tuesday 8 December
STAMP = "%Y-%m-%d %H:%M"
SUBJECTS = ("Morning safety huddle", "Spring outage review", "Contractors on site", "Dentist", "Vendor call")
PLACES = ("Control room", "Conf room B", "Clinic", "Room 2")


class Item:
    """An appointment as Outlook gives one: each field read is logged, a field in ``refuse`` raises, and nothing may be
    written to it."""

    def __init__(self, log: list[str], **fields) -> None:
        object.__setattr__(self, "_log", log)
        object.__setattr__(self, "_fields", fields)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        self._log.append(name)
        if name in self._fields.get("refuse", ()):
            raise RuntimeError("refused")
        return self._fields.get(name)

    def __setattr__(self, name, value):
        raise AssertionError(f"wrote {name} to an appointment")


class Found:
    def __init__(self, found: list[Item]) -> None:
        self._found, self._n = found, 0

    def GetFirst(self):  # noqa: N802 - Outlook's name
        self._n = 0
        return self._found[0] if self._found else None

    def GetNext(self):  # noqa: N802
        self._n += 1
        return self._found[self._n] if self._n < len(self._found) else None


class Calendar:
    """A made-up Outlook with a default calendar whose Restrict gives what its filter's two dates take in, as Outlook's
    does, recurrences already expanded (each occurrence an item). It keeps each Restrict's filter and what was set on
    Items; ``fail_at`` makes that Restrict (counted from 1) fail once as a busy Outlook does."""

    def __init__(self, items: list[Item], fail_at: int = 0) -> None:
        self.items, self.restricts, self.sets, self.fail_at = items, [], [], fail_at
        cal = self

        class FakeItems:
            def Sort(self, key):  # noqa: N802
                assert key == "[Start]"

            def __setattr__(self, name, value):
                cal.sets.append((name, value))

            def Restrict(self, text):  # noqa: N802
                cal.restricts.append(text)
                if len(cal.restricts) == cal.fail_at:
                    raise OSError(-2147418111, "Call was rejected by callee.")
                before, after = (datetime.strptime(s, STAMP) for s in re.fullmatch(r"\[Start\] < '(.+)' AND \[End\] > '(.+)'", text).groups())
                return Found([i for i in cal.items if i._fields["Start"] < before and i._fields["End"] > after])

        class Folder:
            @property
            def Items(self):  # noqa: N802
                return FakeItems()

        class Session:
            def GetDefaultFolder(self, n):  # noqa: N802
                assert n == outlook.OL_FOLDER_CALENDAR
                return Folder()

        self.Session = Session()


def appt(log: list[str], subject: str, start: datetime, end: datetime, **more) -> Item:
    fields = {"Subject": subject, "Start": start, "End": end, "Location": "Room 2", "AllDayEvent": False, "BusyStatus": 2,
              "MeetingStatus": 0, "Sensitivity": 0, "IsRecurring": False}
    return Item(log, **{**fields, **more})


def on(day: date, h: int, m: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m)


@pytest.fixture
def plain_stamps(monkeypatch):
    """Restrict's dates as the made-up calendar reads them back (Windows' own format is test_meetings')."""
    monkeypatch.setattr(outlook, "restrict_stamp", lambda when: when.strftime(STAMP))


@pytest.fixture
def made_up(plain_stamps):
    """The 14 days from START: a daily huddle on each workday (10, recurring), a one-off review whose place Outlook
    refuses, contractors on site all day for three days, a private appointment, a cancelled call, and one after the
    range. Returns the log of fields read, the private one's own log, and the calendar."""
    log: list[str] = []
    private_log: list[str] = []
    workdays = [START + timedelta(days=n) for n in range(14) if (START + timedelta(days=n)).weekday() < 5]
    items = [appt(log, "Morning safety huddle", on(d, 7, 30), on(d, 7, 45), Location="Control room", IsRecurring=True) for d in workdays]
    items += [appt(log, "Spring outage review", on(date(2026, 12, 1), 10), on(date(2026, 12, 1), 11), refuse=("Location",)),
              appt(log, "Contractors on site", datetime(2026, 11, 30), datetime(2026, 12, 3), AllDayEvent=True, BusyStatus=0),
              appt(private_log, "Dentist", on(date(2026, 12, 3), 15), on(date(2026, 12, 3), 16), Location="Clinic",
                   Sensitivity=outlook.OL_PRIVATE),
              appt(log, "Vendor call", on(date(2026, 11, 27), 9), on(date(2026, 11, 27), 10), MeetingStatus=outlook.OL_MEETING_CANCELED),
              appt(log, "Spring outage review", on(date(2026, 12, 20), 10), on(date(2026, 12, 20), 11))]
    assert len(workdays) == 10
    return log, private_log, Calendar(items)


# ---- the range's filter (decision 979) ----
def test_the_ranges_filter_runs_across_a_months_end(monkeypatch):
    monkeypatch.setattr(outlook.os, "name", "posix")  # the United States' format, as off Windows
    assert outlook.calendar_range_filter(START, 14) == "[Start] < '12/09/2026 12:00 AM' AND [End] > '11/25/2026 12:00 AM'"
    assert outlook.calendar_range_filter(date(2026, 12, 31), 3) == "[Start] < '01/03/2027 12:00 AM' AND [End] > '12/31/2026 12:00 AM'"
    assert outlook.calendar_range_filter(START, 1) == outlook.calendar_filter(START)  # a day's is a range of one


def test_on_windows_the_range_uses_windows_own_dates():
    text = outlook.calendar_range_filter(START, 14)
    assert text == f"[Start] < '{outlook.restrict_stamp(datetime(2026, 12, 9))}' AND [End] > '{outlook.restrict_stamp(datetime(2026, 11, 25))}'"


# ---- read_range (decision 979) ----
def test_the_range_is_read_in_one_restrict_counting_recurrences_and_private_ones(made_up):
    log, private_log, cal = made_up
    got, seen, refused = outlook.read_range(cal, START, 14)
    assert cal.restricts == [outlook.calendar_range_filter(START, 14)] and cal.sets == [("IncludeRecurrences", True)]
    assert seen == 14  # 10 huddles, the review, the contractors, the private one and the cancelled call; not the 20th's
    assert len(got) == 13 and sum(a.recurring for a in got) == 10 and sum(a.private for a in got) == 1
    assert refused == {"Location"}
    assert [a.title for a in got if a.all_day] == ["Contractors on site"]  # three days, kept once
    assert set(log) <= set(outlook.CALENDAR_FIELDS)  # never attendees, the organizer or the body
    assert "Subject" not in private_log and "Location" not in private_log  # a private one's subject and place aren't read
    assert [a.title for a in got if a.private] == ["Private appointment"]


def test_the_range_stops_at_its_limit(made_up):
    _log, _private, cal = made_up
    got, seen, _ = outlook.read_range(cal, START, 14, limit=4)
    assert seen == 4 and len(got) == 4
    assert outlook.CALENDAR_RANGE_LIMIT == 2000 and outlook.CALENDAR_LIMIT == 300  # a day's read keeps its own


def test_a_days_read_is_the_range_of_one_and_unchanged(made_up):
    _log, _private, cal = made_up
    got, seen, _ = outlook.read_calendar(cal, date(2026, 12, 1))
    assert cal.restricts == [outlook.calendar_filter(date(2026, 12, 1))]
    assert seen == 3 and sorted(a.title for a in got) == ["Contractors on site", "Morning safety huddle", "Spring outage review"]


# ---- the try's report (decision 979) ----
def rows(text: str) -> dict[tuple[str, str], list[str]]:
    out = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if line.startswith("| ") and cells[1] in ("first", "second"):
            out[(cells[0], cells[1])] = cells[2:]
    return out


def test_the_report_counts_each_way_twice_and_names_no_subject_or_place(made_up, monkeypatch):
    log, private_log, cal = made_up
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "GetActiveObject"))
    text = "\n".join(outlook.try_calendar(14, START))
    for word in (*SUBJECTS, *PLACES, "huddle", "outage", "Private appointment"):
        assert word.casefold() not in text.casefold(), word
    assert len(cal.restricts) == 2 * 14 + 2  # each day twice, then the range twice
    assert cal.restricts[-1] == cal.restricts[-2] == outlook.calendar_range_filter(START, 14)
    assert cal.restricts[:14] == [outlook.calendar_filter(START + timedelta(days=n)) for n in range(14)]
    assert set(cal.sets) == {("IncludeRecurrences", True)}  # nothing else set, nothing written to an appointment
    assert set(log) <= set(outlook.CALENDAR_FIELDS) and "Subject" not in private_log
    found = rows(text)
    # Day by day the contractors' three days are three items, kept on each; the range gives them once.
    assert found[("Day by day", "first")][:5] == found[("Day by day", "second")][:5] == ["16", "15", "10", "1", "Location"]
    assert found[("The whole range", "first")][:5] == found[("The whole range", "second")][:5] == ["14", "13", "10", "1", "Location"]
    assert all(cells[5].isdigit() and cells[6].isdigit() for cells in found.values())
    assert "- 14 days, Wed 2026-11-25 to Tue 2026-12-08" in text and "Outlook found (GetActiveObject)" in text
    assert "## Against decision 1000" in text and "failed" not in text


def test_a_read_that_fails_is_said_and_the_rest_still_measured(made_up, monkeypatch):
    _log, _private, cal = made_up
    cal.fail_at = 3  # the first day-by-day read's third day: Outlook busy
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "Dispatch"))
    text = "\n".join(outlook.try_calendar(14, START))
    assert re.search(r"- Day by day, first read: failed after \d+ ms: busy: OSError: 0x80010001", text)
    found = rows(text)
    assert found[("Day by day", "second")][:2] == ["16", "15"] and found[("The whole range", "second")][:2] == ["14", "13"]


def test_the_limit_is_marked(made_up, monkeypatch):
    _log, _private, cal = made_up
    monkeypatch.setattr(outlook, "CALENDAR_RANGE_LIMIT", 5)
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "GetActiveObject"))
    found = rows("\n".join(outlook.try_calendar(14, START)))
    assert found[("The whole range", "first")][0] == "5 (the limit)" and found[("Day by day", "first")][0] == "16"


def test_outlook_not_running_is_closed_and_pywin32_missing_is_said(monkeypatch):
    def closed(quiet=False):
        raise outlook.OutlookError("Outlook isn't open. Open classic Outlook, select the email, and try again.", "finding Outlook", "x")

    monkeypatch.setattr(outlook, "connect", closed)
    with pytest.raises(outlook.CalendarProblem) as caught:
        outlook.try_calendar(14, START)
    assert caught.value.kind == "closed" and "select the email" not in str(caught.value)

    def no_pywin32(quiet=False):
        raise outlook.OutlookError("pywin32 isn't installed, so DocRepo can't talk to Outlook.", "loading pywin32", "ImportError")

    monkeypatch.setattr(outlook, "connect", no_pywin32)
    with pytest.raises(outlook.CalendarProblem) as caught:
        outlook.try_calendar(14, START)
    assert caught.value.kind == "failed" and "pywin32" in str(caught.value)


# ---- the warm reads against decision 1000 ----
@pytest.mark.parametrize("by_day, whole, said", [
    (1210, 640, ["640 ms, under 1 s", "the whole range in one Restrict, 640 ms (day by day, 1210 ms)", "thread: no"]),
    (900, 1500, ["1500 ms, over 1 s", "day by day, 900 ms (the whole range in one Restrict, 1500 ms)", "thread: no"]),
    (400, 120, ["120 ms, under 1 s", "the whole range in one Restrict, 120 ms", "thread: yes"]),
])
def test_the_warm_reads_against_decision_1000(by_day, whole, said):
    text = "\n".join(outlook.against_1000(14, TriedRead(ms=by_day), TriedRead(ms=whole)))
    assert "The 14 days in one Restrict, warm" in text
    for words in said:
        assert words in text


def test_a_failed_way_isnt_measured_against_decision_1000():
    text = "\n".join(outlook.against_1000(7, TriedRead(ms=250), TriedRead(ms=90, problem="busy: x")))
    assert "The 7 days in one Restrict, warm: not measured" in text and "The faster way warm: day by day, 250 ms" in text
    assert "thread: yes" in text
    both = outlook.against_1000(7, TriedRead(problem="busy"), TriedRead(problem="busy"))
    assert both[-1] == "- The faster way warm: not measured, as both failed"


# ---- the command ----
@pytest.fixture
def root(tmp_path):
    root = tmp_path / "DocRepoData"
    assert cli.main(["--data-root", str(root), "init"]) == 0
    return root


def kept(root):
    return sorted((root / "System" / "diagnostics").glob("calendar-try *.md"))


def test_the_command_prints_and_keeps_the_report(root, made_up, monkeypatch, capsys):
    _log, _private, cal = made_up
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "GetActiveObject"))
    assert cli.main(["--data-root", str(root), "calendar-try", "--days", "7"]) == 0
    out = capsys.readouterr().out
    assert "# calendar-try" in out and "The 7 days in one Restrict, warm" in out and "Kept as" in out
    assert len(cal.restricts) == 2 * 7 + 2
    [report] = kept(root)
    text = report.read_text(encoding="utf-8")
    assert "| Day by day | first |" in text and not any(s in text for s in SUBJECTS + PLACES)


def test_the_command_without_outlook_says_so_and_ends(root, monkeypatch, capsys):
    def closed(quiet=False):
        raise outlook.OutlookError("Outlook isn't open.", "finding Outlook", "not running in the tests")

    monkeypatch.setattr(outlook, "connect", closed)
    assert cli.main(["--data-root", str(root), "calendar-try"]) == 1
    err = capsys.readouterr().err
    assert "calendar-try: Outlook isn't open. Open classic Outlook, then run calendar-try again." in err
    assert kept(root) == []


def test_the_command_never_starts_outlook(root, monkeypatch, capsys):
    client = pytest.importorskip("win32com.client")
    started = []
    monkeypatch.setattr(client, "GetActiveObject", lambda name: (_ for _ in ()).throw(OSError(-2147221021, "Operation unavailable")))
    monkeypatch.setattr(client, "Dispatch", lambda name: started.append(name))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    assert cli.main(["--data-root", str(root), "calendar-try"]) == 1
    assert started == [] and "Outlook isn't open" in capsys.readouterr().err and kept(root) == []


@pytest.mark.parametrize("days", ["0", "61", "two"])
def test_the_days_are_one_to_sixty(days, capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["calendar-try", "--days", days])
    assert caught.value.code == 2 and "1 to 60" in capsys.readouterr().err


# ---- the week's read, for a meeting's name (release 5.272, the design workspace's meeting-pick plan, decisions 1336 and 1340) ----
def test_the_weeks_read_is_seven_days_in_one_restrict_with_only_the_nine_fields(made_up, monkeypatch):
    log, private_log, cal = made_up
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "GetActiveObject"))
    outlook.PROBLEMS.clear()
    found = REAL_WEEK(START)  # Wednesday 25 November to Tuesday 1 December
    assert cal.restricts == [outlook.calendar_range_filter(START, 7)] and set(cal.sets) == {("IncludeRecurrences", True)}
    assert set(log) <= set(outlook.CALENDAR_FIELDS) and "Subject" not in private_log  # never attendees, organizer or body
    # The huddle on the week's five workdays, the contractors once (30 November to 3 December), the review on 1 December; the
    # cancelled vendor call left out, the dentist (3 December) and the later review outside the week.
    assert sorted((a.subject, a.start.date()) for a in found) == sorted(
        [("Morning safety huddle", d) for d in (date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30),
                                                date(2026, 12, 1))]
        + [("Contractors on site", date(2026, 11, 30)), ("Spring outage review", date(2026, 12, 1))])
    read = outlook.CALENDAR_READS[-1]
    assert (read.filter, read.items, read.kept, read.problem) == (outlook.calendar_range_filter(START, 7), 8, 7, "refused Location")
    assert [p.step for p in outlook.PROBLEMS] == ["reading the week's calendar"]  # the refused field, kept once


def test_the_weeks_read_never_starts_outlook_and_a_busy_one_says_so(made_up, monkeypatch):
    _log, _private, cal = made_up

    def closed(quiet=False):
        assert quiet  # never starting one
        raise outlook.OutlookError("Outlook isn't open.", "finding Outlook", "not running")

    monkeypatch.setattr(outlook, "connect", closed)
    before = list(outlook.PROBLEMS)
    with pytest.raises(outlook.CalendarProblem) as caught:
        REAL_WEEK(START)
    assert caught.value.kind == "closed" and list(outlook.PROBLEMS) == before and outlook.CALENDAR_READS[-1].problem == "closed"
    cal.fail_at = 1
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "GetActiveObject"))
    with pytest.raises(outlook.CalendarProblem) as caught:
        REAL_WEEK(START)
    assert caught.value.kind == "busy" and outlook.CALENDAR_READS[-1].problem == "busy"
    assert outlook.CALENDAR_READS[-1].filter == outlook.calendar_range_filter(START, 7)


# ---- one other day's read (release 5.328, decision 1614) ----
def test_another_days_read_is_that_day_alone_with_only_the_nine_fields(made_up, monkeypatch):
    log, private_log, cal = made_up
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (cal, "GetActiveObject"))
    day = date(2026, 12, 1)
    found = REAL_DAY(day)
    assert cal.restricts == [outlook.calendar_range_filter(day, 1)] and set(cal.sets) == {("IncludeRecurrences", True)}
    assert set(log) <= set(outlook.CALENDAR_FIELDS) and "Subject" not in private_log
    assert {a.subject for a in found} == {"Morning safety huddle", "Contractors on site", "Spring outage review"}
    read = outlook.CALENDAR_READS[-1]
    assert read.filter == outlook.calendar_range_filter(day, 1) and read.kept == 3  # timed in the troubleshooting report


def test_another_days_read_never_starts_outlook(monkeypatch):
    def closed(quiet=False):
        assert quiet  # never starting one
        raise outlook.OutlookError("Outlook isn't open.", "finding Outlook", "not running")

    monkeypatch.setattr(outlook, "connect", closed)
    with pytest.raises(outlook.CalendarProblem) as caught:
        REAL_DAY(date(2026, 12, 1))
    assert caught.value.kind == "closed"
