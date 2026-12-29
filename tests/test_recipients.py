"""Release 5.325, who an email goes to as Log progress shows it (``docrepo.recipients``, decisions 1591 and 1592): every name,
an address in place of a missing one and beside two alike, what couldn't be read always said, and what counts as changed.
Made-up people only."""
from __future__ import annotations

import types

from docrepo import recipients
from docrepo.save import Recipient


def copy(*rows: tuple[str, str, str], unread: int = 0, to: str = ""):
    return types.SimpleNamespace(recipients=[Recipient(n, k, a, "smtp") for n, k, a in rows], recipients_unread=unread, to=to)


TOM, PRIYA = ("Tom Becker", "to", "tom@example.com"), ("Priya Shah", "cc", "priya@example.com")


def test_every_name_under_its_own_head():
    many = [(f"Person {n}", "to", f"p{n}@example.com") for n in range(40)]
    held = recipients.of(copy(*many, PRIYA, ("Mike Ortiz", "bcc", "mike@example.com")))
    [(to, names), cc, bcc] = recipients.lines(held)
    assert to == "To" and names == [f"Person {n}" for n in range(40)]
    assert cc == ("Cc", ["Priya Shah"]) and bcc == ("Bcc", ["Mike Ortiz"]) and recipients.unread_words(held) == ""


def test_an_address_stands_in_for_a_missing_name_and_tells_two_alike_apart():
    held = recipients.of(copy(("", "to", "tom@example.com"), ("Alex Kim", "to", "alex@example.com"), ("Alex Kim", "cc", "alex.kim@example.org"),
                              ("ceo@example.com", "to", "other@example.net"), ("mike@example.com", "to", "mike@example.com")))
    assert recipients.lines(held) == [("To", ["tom@example.com", "Alex Kim <alex@example.com>", "ceo@example.com <other@example.net>",
                                              "mike@example.com"]), ("Cc", ["Alex Kim <alex.kim@example.org>"])]


def test_a_changed_address_under_the_same_name_shows():
    before, now = recipients.of(copy(TOM)), recipients.of(copy(("Tom Becker", "to", "tom@example.net")))
    assert not now.same(before) and recipients.lines(now) == [("To", ["Tom Becker"])]
    assert recipients.lines(now, before) == [("To", ["Tom Becker <tom@example.net>"])]


def test_an_unknown_kind_is_shown_and_not_taken_for_to():
    held = recipients.of(copy(("Tom Becker", "", "tom@example.com")))
    assert recipients.lines(held) == [("To", ["nobody"]), ("Also", ["Tom Becker"])] and held.whole


def test_a_name_cant_hide_another_with_line_breaks_or_marks():
    held = recipients.of(copy(("Tom\r\nBecker\u202e\u200b", "to", "tom@example.com")))
    assert recipients.lines(held) == [("To", ["Tom Becker"])]


def test_what_couldnt_be_read_is_never_hidden():
    assert recipients.of(None) == recipients.UNREAD and not recipients.UNREAD.whole and not recipients.UNREAD.nobody
    part = recipients.of(copy(TOM, unread=2))
    assert not part.whole and "2 more DocRepo couldn't read" in recipients.unread_words(part)
    blank = recipients.of(copy(TOM, ("", "to", "")))  # a row with neither a name nor an address
    assert not blank.whole and blank.unread == 1
    table = recipients.of(copy(to="Tom Becker"))  # no rows, beside a To line with words
    assert not table.read and not table.nobody and "Tom Becker" in recipients.unread_words(table)
    nobody = recipients.of(copy())
    assert nobody.nobody and nobody.whole


def test_same_goes_by_kind_and_address_not_order_or_case():
    held = recipients.of(copy(TOM, PRIYA))
    assert held.same(recipients.of(copy(PRIYA, ("Becker, Tom", "to", "TOM@example.com"))))
    for other in (copy(TOM), copy(TOM, ("Priya Shah", "bcc", "priya@example.com")), copy(TOM, PRIYA, TOM), copy(TOM, PRIYA, unread=1),
                  copy(TOM, ("Priya Shah", "cc", "")), None):
        assert not held.same(recipients.of(other))


def test_what_changed_and_how_many_for_a_long_list():
    before = recipients.of(copy(TOM, PRIYA))
    now = recipients.of(copy(("Tom Becker", "to", "tom@example.net"), PRIYA, ("Mike Ortiz", "bcc", "mike@example.com")))
    assert recipients.changes(before, now) == "added To Tom Becker <tom@example.net>; Bcc Mike Ortiz. Taken off To Tom Becker <tom@example.com>"
    assert recipients.changes(before, before) == "" and recipients.changes(None, now) == ""
    assert recipients.changes(recipients.UNREAD, now) == "" and recipients.changes(before, recipients.UNREAD) == ""
    assert recipients.counts(now) == "To 1, Cc 1, Bcc 1"


def test_a_row_with_no_address_says_so_and_isnt_known():
    group = recipients.of(copy(TOM, ("Site leads", "to", "")))
    assert recipients.lines(group) == [("To", ["Tom Becker", "Site leads (no address)"])]
    assert group.whole and not group.known and recipients.not_known(group) == recipients.NO_ADDRESS
    assert recipients.of(copy(TOM)).known and recipients.not_known(recipients.UNREAD) == recipients.NOT_READ


def test_one_of_two_alike_with_no_address_added_or_taken_off_shows():
    alex = ("Alex Kim", "to", "")
    one, two = recipients.of(copy(TOM, alex)), recipients.of(copy(TOM, alex, alex))
    assert not one.same(two)
    assert recipients.changes(one, two) == "added To Alex Kim (no address)"
    assert recipients.changes(two, one) == "taken off To Alex Kim (no address)"
    assert not one.same(recipients.of(copy(TOM, ("Someone", "to", "alex kim"))))  # an address that reads as the name isn't the name


def test_addresses_compare_in_lower_case_only():
    """``casefold`` takes "ß" and "ss" for the same: two people's addresses."""
    was, now = recipients.of(copy(("Jo", "to", "stra\u00dfe@example.com"))), recipients.of(copy(("Jo", "to", "strasse@example.com")))
    assert not was.same(now) and recipients.lines(now, was) == [("To", ["Jo <strasse@example.com>"])]
    assert recipients.of(copy(("Jo", "to", "JO@example.com"))).same(recipients.of(copy(("Jo", "to", "jo@example.com"))))


def test_names_are_joined_with_semicolons():
    assert recipients.joined(["Becker, Tom", "Shah, Priya"]) == "Becker, Tom; Shah, Priya"
