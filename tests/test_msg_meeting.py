"""Release 5.345, a meeting's .msg read without Outlook, and what Log progress makes of a meeting (the design workspace's
docs/mods/log-invite-plan.md, decisions 1766 to 1768, 1770, 1772 and 1774). Every meeting here is made up."""
from __future__ import annotations

import struct
from datetime import date, datetime, timedelta, timezone

import pytest

from docrepo import email_drop, meeting_log, msg, msg_meeting
from docrepo.meeting_log import Meeting
from meeting_msg import APPOINTMENT, OTHER_SET, ORGANIZER, REQUEST, WORDS, FakeMeeting, build_meeting, zone_of
from msg_builder import FakeEmail, build

UTC = timezone.utc
WEST, EAST = timezone(timedelta(hours=-5)), timezone(timedelta(hours=2))
WEEK = frozenset(range(5))
TODAY = date(2026, 10, 8)  # a Thursday


def read(m: FakeMeeting, zone=UTC) -> Meeting | None:
    return msg_meeting.read(build_meeting(m), zone)


# ---- which are meetings (decision 1766) ----
@pytest.mark.parametrize("kind", [REQUEST, APPOINTMENT, "IPM.Appointment.Site visit", "ipm.schedule.meeting.request"])
def test_a_request_and_an_appointment_are_read(kind):
    assert read(FakeMeeting(message_class=kind)) == Meeting(
        "Lift plan review", datetime(2026, 10, 15, 15, 0), datetime(2026, 10, 15, 16, 0), False, "Control room")


@pytest.mark.parametrize("kind", ["IPM.Schedule.Meeting.Resp.Pos", "IPM.Schedule.Meeting.Resp.Neg", "IPM.Schedule.Meeting.Resp.Tent",
                                  "IPM.Schedule.Meeting.Canceled", "IPM.Schedule.Meeting.Notification.Forward", "IPM.Note", "IPM.AppointmentX", ""])
def test_an_answer_a_cancellation_and_anything_else_isnt(kind):
    assert read(FakeMeeting(message_class=kind)) is None


def test_a_cancelled_appointment_isnt():
    assert read(FakeMeeting(message_class=APPOINTMENT, state=0x7)) is None
    assert read(FakeMeeting(message_class=APPOINTMENT, state=0x3)) is not None


def test_an_email_isnt():
    assert msg_meeting.read(build(FakeEmail(message_class="IPM.Note"))) is None


# ---- its time and place (decision 1767) ----
@pytest.mark.parametrize("order", [("start", "end", "place", "all_day", "state"), ("state", "all_day", "place", "end", "start"),
                                   ("place", "start", "state", "end", "all_day")])
@pytest.mark.parametrize("before", [0, 3])
def test_the_named_ones_are_found_whatever_ids_the_file_gives_them(order, before):
    got = read(FakeMeeting(order=order, before=before))
    assert (got.start, got.end, got.place) == (datetime(2026, 10, 15, 15, 0), datetime(2026, 10, 15, 16, 0), "Control room")


def test_the_same_numbers_in_another_set_arent_the_meetings():
    got = read(FakeMeeting(guids=[OTHER_SET]))
    assert got.subject == "Lift plan review" and got.start is None and got.place == ""


def test_the_plain_dates_stand_in():
    when = (datetime(2026, 10, 20, 8, 0, tzinfo=UTC), datetime(2026, 10, 20, 9, 0, tzinfo=UTC))
    assert read(FakeMeeting(named=False, fallback=when)).start == datetime(2026, 10, 20, 8, 0)
    assert read(FakeMeeting(fallback=when)).start == datetime(2026, 10, 15, 15, 0)  # the named one first


def test_times_are_given_local():
    assert read(FakeMeeting(), WEST).start == datetime(2026, 10, 15, 10, 0)
    assert read(FakeMeeting(), EAST).start == datetime(2026, 10, 15, 17, 0)


@pytest.mark.parametrize("made", [UTC, WEST, EAST])
@pytest.mark.parametrize("here", [UTC, WEST, EAST])
def test_an_all_day_ones_day_is_the_day_it_was_made_for(made, here):
    start = datetime(2026, 10, 15, tzinfo=made)
    got = read(FakeMeeting(all_day=True, start=start.astimezone(UTC), end=(start + timedelta(days=1)).astimezone(UTC)), here)
    assert got.all_day and got.day == date(2026, 10, 15) and got.at == "2026-10-15"


def test_with_no_time_its_subject_is_still_read():
    got = read(FakeMeeting(named=False))
    assert got == Meeting("Lift plan review", None, None, False, "Control room") and got.at == ""


def test_no_subject_and_no_place():
    got = read(FakeMeeting(subject="", place=None))
    assert (got.subject, got.place) == ("", "")


# ---- bad files (decision 1767) ----
def test_a_cut_file_is_none_never_an_error():
    data = build_meeting(FakeMeeting())
    for size in (0, 8, 100, 512, 600, 1024, len(data) // 2, len(data) - 512, len(data) - 1):
        got = msg_meeting.read(data[:size], UTC)
        assert got is None or isinstance(got, Meeting)
    assert msg_meeting.read(b"not a msg at all") is None


def test_a_chain_that_goes_round_ends():
    """Every sector's next made itself: a stream that never ends in the file's table."""
    data = bytearray(build_meeting(FakeMeeting()))
    fat = struct.unpack_from("<I", data, 76)[0]
    at = 512 * (fat + 1)
    for n in range(128):
        if struct.unpack_from("<I", data, at + 4 * n)[0] < 0xFFFFFFFA:
            struct.pack_into("<I", data, at + 4 * n, n)
    got = msg_meeting.read(bytes(data), UTC)
    assert got is None or isinstance(got, Meeting)


def test_words_too_long_for_a_meeting_are_left(monkeypatch):
    monkeypatch.setattr(msg_meeting, "MOST_WORDS", 60)
    got = read(FakeMeeting(message_class=APPOINTMENT, subject="x" * 200))
    assert got.subject == "" and got.place == "Control room"


def test_it_never_reads_its_people_or_its_words(monkeypatch):
    opened: list[str] = []
    real = msg_meeting._bounded
    monkeypatch.setattr(msg_meeting, "_bounded", lambda storage, name, most: opened.append(name) or real(storage, name, most))
    monkeypatch.setattr(msg, "_props", lambda *_a: pytest.fail("every property read"))
    read(FakeMeeting())
    tags = {name[12:16] for name in opened if name.startswith("__substg1.0_") and name not in (msg_meeting.GUIDS, msg_meeting.NAMES)}
    assert tags == {"001A", "0037", "8002"}  # its class, its subject and its place


FAR = timezone(timedelta(hours=13))  # over 12 hours from the west: its nearest midnight there is a day off


@pytest.mark.parametrize("rules", [[(2, -720, 0, -60)], [(0, 300, 0, -60), (2, -720, 0, -60)]], ids=["one rule", "the one in use"])
def test_an_all_day_one_made_far_away_is_read_by_its_own_time_zone(rules):
    start = datetime(2026, 10, 15, tzinfo=FAR).astimezone(UTC)
    fake = FakeMeeting(all_day=True, start=start, end=start + timedelta(days=1))
    assert read(fake, WEST).day != date(2026, 10, 15)  # with no zone in the file
    fake.zone = zone_of(*rules)
    assert read(fake, WEST).at == "2026-10-15"


@pytest.mark.parametrize("raw", [b"\x02", zone_of(), zone_of((2, -720, 0, -60))[:-40], b"\xff" * 80, zone_of((2, 0, 0, 0))])
def test_a_zone_that_cant_be_read_leaves_the_nearest_midnight(raw):
    assert read(FakeMeeting(all_day=True, start=datetime(2026, 10, 15, 5, tzinfo=UTC), zone=raw), WEST).at == "2026-10-15"


@pytest.mark.parametrize("kind", [REQUEST, APPOINTMENT, "IPM.Schedule.Meeting.Canceled", "IPM.Schedule.Meeting.Resp.Pos"])
def test_a_meeting_is_known_by_its_class_alone(monkeypatch, kind):
    data = build_meeting(FakeMeeting(message_class=kind))
    opened: list[str] = []
    real = msg_meeting._bounded
    monkeypatch.setattr(msg_meeting, "_bounded", lambda storage, name, most: opened.append(name) or real(storage, name, most))
    assert msg_meeting.holds_meeting(data) and {n[12:16] for n in opened} == {"001A"}
    assert not msg_meeting.holds_meeting(build(FakeEmail())) and not msg_meeting.holds_meeting(b"not a msg")


def test_what_the_update_keeps_has_no_one_and_no_conversation():
    data = build_meeting(FakeMeeting())
    kept = msg_meeting.as_kept(msg_meeting.read(data, UTC), data)
    assert (kept.subject, kept.msg_bytes) == ("Lift plan review", data)
    row = msg_meeting.file_row(msg_meeting.read(data, UTC), data)
    assert (row.name, row.description, row.email) == ("Lift plan review.msg", "Meeting, 2026-10-15 15:00 to 16:00 · Control room", None)
    assert row.part.attachment.data == data
    assert len(msg_meeting.file_row(Meeting("Lift " * 90), data).name) <= 84 and msg_meeting.file_row(Meeting("..."), data).name == "Meeting.msg"
    assert not (kept.sender or kept.to or kept.recipients or kept.conversation_index or kept.message_id)
    assert ORGANIZER not in kept.text() and WORDS not in kept.text()
    assert not email_drop.logs(kept)


# ---- a meeting, and its days ----
def meeting(day: date = date(2026, 10, 15), **more) -> Meeting:
    start = datetime(day.year, day.month, day.day, 10, 0)
    return Meeting("Lift plan review", start, start + timedelta(hours=1), **more)


def test_the_line_it_opens_on():
    assert meeting().line(TODAY) == "Meeting: Lift plan review, Thu 15 Oct 10:00"
    assert Meeting("", datetime(2026, 10, 15, 10)).line(TODAY) == "Meeting, Thu 15 Oct 10:00"
    assert Meeting("Lift plan review").line(TODAY) == "Meeting: Lift plan review"
    assert meeting(all_day=True).line(TODAY) == "Meeting: Lift plan review, Thu 15 Oct"


def test_its_time_in_words():
    assert meeting().when(TODAY) == "Thu 15 Oct 10:00 to 11:00"
    assert meeting(all_day=True).when(TODAY) == "Thu 15 Oct, all day"
    assert Meeting("x").when(TODAY) == ""


def test_the_choices_each_with_its_date():
    assert [(c.key, c.label) for c in meeting_log.choices(meeting(date(2026, 10, 23)), TODAY, WEEK)] == [
        ("day", "On the day, Fri 23 Oct"), ("1", "T-1, Thu 22 Oct"), ("2", "T-2, Wed 21 Oct"), ("3", "T-3, Tue 20 Oct"), ("7", "T-7, Fri 16 Oct")]


def test_a_monday_meetings_weekend_days_are_the_friday_before_once():
    assert [(c.key, c.day.isoformat()) for c in meeting_log.choices(meeting(date(2026, 10, 19)), TODAY, WEEK)] == [
        ("day", "2026-10-19"), ("1", "2026-10-16"), ("7", "2026-10-12")]


def test_the_meetings_own_day_never_moves():
    sunday = date(2026, 10, 18)
    assert meeting_log.choices(meeting(sunday), TODAY, WEEK)[0].day == sunday


def test_a_day_off_of_the_settings_moves_a_t_day_too():
    no_tuesdays = frozenset({0, 2, 3, 4})
    got = {c.key: c.day for c in meeting_log.choices(meeting(date(2026, 10, 22)), TODAY, no_tuesdays)}
    assert got["2"] == date(2026, 10, 19)  # T-2 is Tuesday 20 Oct, so the Monday before
    assert "3" not in got  # the same Monday


def test_past_and_today_arent_offered():
    assert [c.key for c in meeting_log.choices(meeting(date(2026, 10, 9)), TODAY, WEEK)] == ["day"]  # T-1 is today
    assert [c.key for c in meeting_log.choices(meeting(date(2026, 10, 13)), TODAY, WEEK)] == ["day", "1", "2"]  # T-3 Sat is Fri 9
    assert meeting_log.choices(meeting(TODAY), TODAY, WEEK) == []
    assert meeting_log.choices(Meeting("x"), TODAY, WEEK) == []


def test_other_reads_a_whole_number():
    assert [meeting_log.read_days(t) for t in ("1", " 14 ", "T-5", "365")] == [1, 14, 5, 365]
    assert [meeting_log.read_days(t) for t in ("", "0", "366", "2.5", "-3", "Fri", "²", "0009")] == [None] * 8


def test_when_an_item_can_wait_on_it():
    m = meeting(TODAY)  # 10:00 to 11:00
    assert m.can_wait(datetime(2026, 10, 8, 10, 30)) and not m.can_wait(datetime(2026, 10, 8, 11, 0))
    assert not Meeting("x").can_wait(datetime(2026, 10, 8, 9, 0))
    whole = Meeting("x", datetime(2026, 10, 8), None, True)
    assert whole.can_wait(datetime(2026, 10, 8, 23, 0)) and not whole.can_wait(datetime(2026, 10, 9, 0, 0))
    overnight = Meeting("x", datetime(2026, 10, 7, 22, 0), datetime(2026, 10, 8, 12, 0))
    assert not overnight.can_wait(datetime(2026, 10, 8, 9, 0)) and not overnight.is_over(datetime(2026, 10, 8, 9, 0))
