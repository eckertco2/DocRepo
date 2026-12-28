"""The people on captured emails, suggested for the people list (release 5.320, the design workspace's
``docs/mods/email-people-plan.md``, decisions 1571 to 1580). Every name and address here is made up."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import email_people as ep, msg, people
from docrepo.captures import capture_folder
from docrepo.model import Model
from msg_builder import FakeEmail, FakeRecipient, build
from unfiled_emails import capture

AT = datetime(2026, 12, 28, 9, 0)
SENT = datetime(2026, 12, 21, 9, 30)


def mail(sender="Lena Fischer", smtp="lena.fischer@example.com", to=(), mid=None, sent=SENT, **kw):
    """A made-up email with addresses: ``to`` is (name, address) pairs, an address of None for one of Exchange's own."""
    rows = [FakeRecipient(name=n, smtp=a, address=None if a else "/o=ExampleOrg/cn=someone", addrtype=None if a else "EX") for n, a in to]
    return msg.read(build(FakeEmail(subject="Seal delivery", sender=sender, sender_smtp=smtp, sent=sent.astimezone(), message_id=mid,
                                    recipients=rows, **kw)))


@pytest.fixture
def world(sample_root):
    conn, root, _ = sample_root
    while ep.read_some(conn, root):  # the sample's own emails, if it has any, out of the way
        pass
    conn.execute("DELETE FROM email_people")
    return sample_root


def found(world) -> dict[str, ep.Suggestion]:
    conn, root, _ = world
    while ep.read_some(conn, root):
        pass
    return {s.name: s for s in ep.suggestions(conn, Model(conn))}


def person(conn, name: str):
    return next(p for p in Model(conn).people.values() if p.name == name)


def test_the_sender_and_everyone_written_to_are_suggested_most_emails_first(world):
    capture(world, mail(to=[("Omar Haddad", "Omar.Haddad@Example.com"), ("Haddad, Nadia", "nadia@example.com")]))
    capture(world, mail(sent=SENT.replace(day=22)))
    conn, *_ = world
    s = found(world)
    assert list(s) == ["Lena Fischer", "Nadia Haddad", "Omar Haddad"]
    assert (s["Lena Fischer"].emails, s["Lena Fischer"].last, s["Lena Fischer"].address) == (2, "2026-12-22", "lena.fischer@example.com")
    assert s["Omar Haddad"].address == "omar.haddad@example.com" and s["Omar Haddad"].kind == ep.NEW
    assert ep.unread(conn) == 0
    assert "Lena Fischer" not in {p.name for p in Model(conn).people.values()}  # nobody is added by reading


def test_an_email_captured_twice_counts_once_and_a_discarded_capture_not_at_all(world):
    first = capture(world, mail(mid="<a@example.com>"))
    capture(world, mail(mid="<a@example.com>", sent=SENT.replace(day=22)))
    assert found(world)["Lena Fischer"].emails == 1
    conn, *_ = world
    conn.execute("UPDATE captures SET discarded = '2026-12-28 09:00:00'")
    assert first and not found(world)


def test_people_on_the_list_are_left_out_by_address_or_by_name(world):
    conn, *_ = world
    people.add_person(conn, "Helena Fischer", email="Lena.Fischer@example.com")  # another name, the same address
    people.add_person(conn, "Nadia Haddad", aliases=["Naz"], email="nadia.h@example.com")
    pid = people.add_person(conn, "Gone Person", email=None)
    people.update_person(conn, pid, status="retired")
    capture(world, mail(to=[("Haddad, Nadia", "nadia@example.com"), ("naz", None), ("Gone Person", "gone@example.com")]))
    assert not found(world)


def test_someone_here_with_no_address_is_offered_one(world):
    conn, *_ = world
    pid = people.add_person(conn, "Lena Fischer")
    capture(world, mail(sender="Fischer, Lena"))
    s = found(world)["Lena Fischer"]
    assert (s.person, s.kind, s.words()) == (pid, ep.ADDRESS, "Fills in their address")
    out = ep.add(conn, [s], AT)
    assert (out.people, out.addresses, out.words()) == (0, 1, "1 email address filled in.")
    assert person(conn, "Lena Fischer").email == "lena.fischer@example.com" and not found(world)


def test_a_name_with_no_address_joins_the_one_address_seen_under_it(world):
    capture(world, mail(to=[("Omar Haddad", "omar@example.com"), ("Nadia Haddad", None)]))
    capture(world, mail(to=[("Haddad, Omar", None)], sent=SENT.replace(day=22)))
    s = found(world)
    assert (s["Omar Haddad"].address, s["Omar Haddad"].emails) == ("omar@example.com", 2)
    assert (s["Nadia Haddad"].address, s["Nadia Haddad"].key) == ("", "name:nadiahaddad")
    assert s["Nadia Haddad"].words() == "New person, no address seen"


def test_two_addresses_under_one_name_stay_two_lines_and_add_makes_one_person(world):
    conn, *_ = world
    capture(world, mail(to=[("Lena Fischer", "lena@home.example.com")]))
    found(world)
    two = ep.suggestions(conn, Model(conn))
    assert [s.name for s in two] == ["Lena Fischer"] * 2
    out = ep.add(conn, two, AT)
    assert out.people == 1 and out.skipped == ["Lena Fischer"] and "Left out: Lena Fischer" in out.words()
    assert sum(p.name == "Lena Fischer" for p in Model(conn).people.values()) == 1


def test_the_owner_and_senders_nobody_writes_to_are_left_out(world):
    capture(world, mail(sender="Site Owner", smtp="owner@example.com", flags=0x20,
                        to=[("Lena Fischer", "lena.fischer@example.com")]))
    for i, a in enumerate(("noreply@example.com", "no-reply+7@example.com", "Do_Not_Reply@example.com", "postmaster@example.com",
                           "alerts-noreply@example.com", "mailer-daemon@example.com"), 1):
        capture(world, mail(sender=f"System {i}", smtp=a, to=[("Site Owner", "owner@example.com")], sent=SENT.replace(day=i)))
    assert list(found(world)) == ["Lena Fischer"]
    assert not ep.is_system("norah.reply@example.com") and not ep.is_system("bouncer@example.com")


def test_an_email_to_a_crowd_gives_its_sender_only(world):
    crowd = [(f"Person {i}", f"p{i}@example.com") for i in range(ep.MOST_RECIPIENTS + 1)]
    capture(world, mail(to=crowd))
    assert list(found(world)) == ["Lena Fischer"]


def test_an_email_with_no_copy_to_read_gives_its_sender_s_name(world):
    conn, root, _ = world
    cid = capture(world, mail(to=[("Omar Haddad", "omar@example.com")]))
    row = conn.execute("SELECT c.saved, e.file FROM capture_emails e JOIN captures c ON c.id = e.capture WHERE c.id = ?", (cid,)).fetchone()
    (capture_folder(root, cid, row["saved"]) / row["file"]).write_bytes(b"not an email")
    s = found(world)
    assert list(s) == ["Lena Fischer"] and s["Lena Fischer"].address == ""
    assert conn.execute("SELECT how FROM email_reads WHERE capture = ?", (cid,)).fetchone()[0] == "sender"


def test_the_reading_stops_at_its_time_and_goes_on_where_it_was(world):
    conn, root, _ = world
    for day in (21, 22, 23):
        capture(world, mail(sent=SENT.replace(day=day)))
    ticks = iter(range(100))
    assert ep.read_some(conn, root, 1, clock=lambda: next(ticks)) == 1
    assert ep.unread(conn) == 2
    assert ep.read_some(conn, root, 60) == 2 and ep.read_some(conn, root) == 0


def test_reading_leaves_the_emails_and_the_model_s_carry_alone(world):
    """The reading writes no table a Model carries, so the next Model isn't read whole."""
    conn, root, _ = world
    capture(world, mail())
    before = conn.execute("SELECT max(seq) FROM temp.model_changes").fetchone()[0]
    assert ep.read_some(conn, root) == 1
    assert conn.execute("SELECT max(seq) FROM temp.model_changes").fetchone()[0] == before


@pytest.mark.parametrize("name, address, kept", [
    ("'dana@example.com'", "", ("", "dana@example.com")),
    ("Dana Ortiz <dana@example.com>", "", ("Dana Ortiz", "dana@example.com")),
    ("  Dana\t \u202eOrtiz\x07 ", "DANA@example.com ", ("Dana Ortiz", "dana@example.com")),
    ("=HYPERLINK(1)", "dana@example.com", ("", "dana@example.com")),
    ("Dana Ortiz", "/o=ExampleOrg/cn=dana", ("Dana Ortiz", "")),
])
def test_names_and_addresses_are_cleaned(name, address, kept):
    assert ep._who(name, address) == kept


def test_a_name_as_a_person_writes_it():
    assert ep.written("Ortiz, Dana A.") == "Dana A. Ortiz"
    assert ep.written("Crane Hire, Inc.") == "Crane Hire, Inc." and ep.written("Lopez, Coby") == "Coby Lopez"
    assert ep.written("Ortiz, Dana, Jr.") == "Ortiz, Dana, Jr."
    assert ep._name_from("dana.ortiz@example.com") == "Dana Ortiz" and ep._name_from("dortiz7@example.com") == "dortiz7@example.com"
    assert len(ep.clean("x" * 500)) == ep.MAX_TEXT


def test_add_uses_the_corrected_name_and_never_suggests_it_again(world):
    conn, *_ = world
    capture(world, mail(sender="L Fischer (Contractor)"))
    s = found(world)["L Fischer (Contractor)"]
    s.name = "Lena Fischer"
    assert ep.add(conn, [s], AT).words() == "1 person added."
    p = person(conn, "Lena Fischer")
    assert p.email == "lena.fischer@example.com" and p.added_note.startswith("Added on Mon 28 Dec from your emails")
    assert not found(world)


def test_a_name_that_makes_no_person_adds_nobody(world):
    conn, *_ = world
    capture(world, mail(to=[("Omar Haddad", "omar@example.com")]))
    a, b = found(world).values()
    b.name = " "
    before = len(Model(conn).people)
    with pytest.raises(people.PeopleError):
        ep.add(conn, [a, b], AT)
    assert len(Model(conn).people) == before


def test_same_as_gives_the_alias_and_the_address(world):
    conn, *_ = world
    pid = people.add_person(conn, "Lena Fischer-Braun", aliases=["LFB"])
    other = people.add_person(conn, "Omar Haddad", email="omar@example.com")
    capture(world, mail(sender="Fischer, Lena", to=[("O. Haddad", "omar@home.example.com")]))
    s = found(world)
    ep.same_as(conn, [s["Lena Fischer"]], pid, AT)
    ep.same_as(conn, [s["O. Haddad"]], other, AT)
    m = Model(conn)
    assert list(m.people[pid].aliases) == ["LFB", "Lena Fischer"] and m.people[pid].email == "lena.fischer@example.com"
    assert list(m.people[other].aliases) == ["O. Haddad"] and m.people[other].email == "omar@example.com"  # their own address stays
    assert not found(world)


def test_same_as_never_takes_a_name_someone_else_has_nor_one_made_from_the_address(world):
    conn, *_ = world
    people.add_person(conn, "Lena Fischer", email="other.lena@example.com")
    pid = people.add_person(conn, "Petra Vogel")
    made = ep.Suggestion("lena.fischer@example.com", "Lena Fischer", "lena.fischer@example.com", names=("Lena Fischer",))
    ep.same_as(conn, [made, ep.Suggestion("petra.vogel2@example.com", "Petra Vogel2", "petra.vogel2@example.com")], pid, AT)
    assert not Model(conn).people[pid].aliases


def test_not_a_person_stays_out_until_put_back(world):
    conn, *_ = world
    capture(world, mail(sender="Shift Leads", smtp="shift.leads@example.com"))
    s = found(world)["Shift Leads"]
    ep.not_a_person(conn, [s], AT)
    capture(world, mail(sender="Shift Leads", smtp="shift.leads@example.com", sent=SENT.replace(day=23)))
    assert not found(world)
    assert [(x.name, x.emails, x.address) for x in ep.left_out(conn)] == [("Shift Leads", 2, "shift.leads@example.com")]
    ep.put_back(conn, [s.key])
    assert list(found(world)) == ["Shift Leads"] and not ep.left_out(conn)


def test_an_answer_holds_when_a_later_email_gives_the_name_an_address(world):
    conn, *_ = world
    capture(world, mail(to=[("Shift Leads", None), ("L Omar (Contr)", None)]))
    s = found(world)
    ep.not_a_person(conn, [s["Shift Leads"]], AT)
    s["L Omar (Contr)"].name = "Omar Haddad"
    ep.add(conn, [s["L Omar (Contr)"]], AT)
    capture(world, mail(to=[("Shift Leads", "sl@example.com"), ("L Omar (Contr)", "omar@example.com")], sent=SENT.replace(day=22)))
    s = found(world)
    assert set(s) == {"Lena Fischer", "Omar Haddad"}
    assert (s["Omar Haddad"].kind, s["Omar Haddad"].person) == (ep.ADDRESS, person(conn, "Omar Haddad").id)
    ep.put_back(conn, [ep.left_out(conn)[0].key])
    assert "Shift Leads" in found(world)


def test_not_a_person_holds_for_the_name_alone_when_a_second_address_parts_them(world):
    conn, *_ = world
    capture(world, mail(to=[("Shift Leads", "sl@example.com")]))
    capture(world, mail(to=[("Shift Leads", None)], sent=SENT.replace(day=22)))
    ep.not_a_person(conn, [found(world)["Shift Leads"]], AT)
    capture(world, mail(to=[("Shift Leads", "sl2@example.com")], sent=SENT.replace(day=23)))
    assert "Shift Leads" not in found(world)
    assert [x.key for x in ep.left_out(conn)] == ["sl@example.com"]  # one line, not one for each name kept
    ep.put_back(conn, ["sl@example.com"])
    assert conn.execute("SELECT count(*) FROM email_people_answers").fetchone()[0] == 0


def test_the_owner_s_own_person_and_other_addresses_are_never_suggested(world):
    conn, root, _ = world
    pid = people.add_person(conn, "Site Owner")
    capture(world, mail(to=[("Site Owner", "owner@example.com")]))
    while ep.read_some(conn, root):
        pass
    assert [s.name for s in ep.suggestions(conn, Model(conn), pid)] == ["Lena Fischer"]
    capture(world, mail(sender="Owner, Sam", smtp="sam@example.com", flags=0x20, to=[("Sam Owner", "sam.owner@home.example.com")]))
    assert "Sam Owner" not in found(world)


def test_markup_in_a_name_is_taken_out(world):
    capture(world, mail(sender="Ann <img src=//host/x.png> <b>Vale</b>"))
    s = next(iter(found(world).values()))
    assert not any(c in s.name + "".join(s.names) for c in "<>")


def test_a_file_that_can_t_be_opened_just_now_is_tried_again(world, monkeypatch):
    conn, root, _ = world
    capture(world, mail())
    skip: set = set()
    with monkeypatch.context() as m:
        m.setattr("pathlib.Path.read_bytes", lambda self: (_ for _ in ()).throw(PermissionError("in use")))
        assert ep.read_some(conn, root, skip=skip) == 1 and ep.read_some(conn, root, skip=skip) == 0
    assert ep.unread(conn) == 1 and len(skip) == 1
    assert ep.read_some(conn, root) == 1 and found(world)["Lena Fischer"].address


def test_the_address_of_the_person_it_was_sent_for_isn_t_the_sender_s(monkeypatch, tmp_path):
    e = mail()
    monkeypatch.setattr(ep.msg, "read", lambda data: type(e)(**{**e.__dict__, "sender_route": "representing smtp"}))
    monkeypatch.setattr(ep, "capture_folder", lambda *a: tmp_path)
    (tmp_path / "a.msg").write_bytes(b"x")
    assert ep._people_of(ep._Waiting("C1", 0, "a.msg", "", "2026-12-21"), tmp_path)[1][0] == ("from", "Lena Fischer", "")


def test_titles_units_and_turned_formulas():
    assert ep.written("John Smith, PE") == "John Smith, PE" and ep.written("Dallas Plant, Unit 2") == "Dallas Plant, Unit 2"
    assert ep.written("Lopez, Mdina") == "Mdina Lopez"
    assert ep._who("x, =cmd|a", "x@example.com")[0] == ""


def test_an_alias_from_same_as_holds_no_comma(world):
    conn, *_ = world
    pid = people.add_person(conn, "Dana Ortiz")
    capture(world, mail(sender="Ortiz, Dana, Jr.", smtp="dana@example.com"))
    ep.same_as(conn, list(found(world).values()), pid, AT)
    assert list(Model(conn).people[pid].aliases) == ["Ortiz Dana Jr."] and not found(world)
