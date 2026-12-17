"""A conversation as a tree (release 5.277, the design workspace's ``docs/mods/file-navigation-plan.md``, release C,
decisions 1329 to 1331): each email's parent by the four rules and their order, gaps from the index and their times,
forks, branches and their lanes, levels and joins, whose turn it is, the order, the words, and
``conversations.level_times``. Every email, name and address here is made up, and no test needs Qt."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from docrepo import conversations, email_threads as et
from docrepo.email_conversations import Conversation, Email

TODAY = date(2026, 10, 8)
G1 = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
G2 = bytes.fromhex("11111111222222223333333344444444")
START = datetime(2026, 10, 1, 9, 0)
ME = et.Owner("Me Example", frozenset({"me example", "me"}), frozenset({"me@example.com"}))


def level(at: datetime, start: datetime = START, code: int = 0, n: int = 0) -> str:
    """A response level sent at ``at``, as hex: its time since the header's, from bit 18 up (code 0) or 23 up (code 1)."""
    ticks = int((at.astimezone() - start.astimezone()) / timedelta(microseconds=1)) * 10  # on the clock, across a change of hour
    bits = (ticks >> (23 if code else 18)) & 0x7FFFFFFF
    return ((code << 31 | bits).to_bytes(4, "big") + bytes([n])).hex().upper()


def head(guid: bytes = G1, start: datetime = START) -> str:
    return conversations.new_index(start, guid)


def mail(n: int, sender: str, at: datetime, index: str = "", mid: str = "", irt: str = "", refs: str = "",
         subject: str = "Seal flush plan review") -> Email:
    return Email(f"C{n:06d}", 0, ["T000001"], subject, sender, f"{at:%Y-%m-%d %H:%M}", f"{at:%Y-%m-%d %H:%M}:00",
                 key=conversations.key(index) if index else "", message_id=mid or f"<m{n}@example.com>", in_reply_to=irt, refs=refs,
                 index=index)


def thread(*emails: Email, owner: et.Owner | None = ME, to: dict[str, str] | None = None) -> et.Thread:
    ordered = sorted(emails, key=lambda e: e.at)
    return et.build(Conversation("X", ordered), owner, (lambda e: (to or {}).get(e.capture, "")) if to is not None else None)


def parent_of(t: et.Thread, e: Email) -> Email | None:
    node = t.nodes[next(i for i, n in enumerate(t.nodes) if n.email is e)]
    while node.parent is not None:
        node = t.nodes[node.parent]
        if node.email is not None:
            return node.email
    return None


def rule_of(t: et.Thread, e: Email) -> int:
    return next(n.rule for n in t.nodes if n.email is e)


# ---- conversations.level_times ----
def test_level_times_reads_the_header_and_each_level():
    index = head() + level(datetime(2026, 10, 1, 15, 20)) + level(datetime(2026, 12, 25, 10, 0), code=1)
    times = [t.astimezone().replace(tzinfo=None) for t in conversations.level_times(index)]
    assert len(times) == 3 and all(t.tzinfo is None for t in times)
    assert abs(times[0] - START) < timedelta(milliseconds=10)
    assert abs(times[1] - datetime(2026, 10, 1, 15, 20)) < timedelta(seconds=1)  # code 0: 26 ms steps
    assert abs(times[2] - datetime(2026, 12, 25, 10, 0)) < timedelta(seconds=1)  # code 1: 0.8 s steps
    assert all(t.tzinfo is timezone.utc for t in conversations.level_times(index))
    assert conversations.level_times("") == [] and conversations.level_times("02" + "00" * 21) == []


# ---- each email's parent (1329) ----
def test_the_parent_by_the_index_is_the_deepest_prefix():
    a = mail(1, "Dana Ortiz", START, head())
    b = mail(2, "Lee Chen", datetime(2026, 10, 1, 12, 0), a.index + level(datetime(2026, 10, 1, 12, 0)))
    c = mail(3, "Sam Patel", datetime(2026, 10, 1, 13, 0), b.index + level(datetime(2026, 10, 1, 13, 0)), irt=a.message_id)
    t = thread(a, b, c)
    assert parent_of(t, b) is a and parent_of(t, c) is b  # the index first, though its In-Reply-To names the first
    assert (rule_of(t, a), rule_of(t, b), rule_of(t, c)) == (4, 1, 1)


def test_in_reply_to_then_references_then_none():
    a = mail(1, "Dana Ortiz", START, mid="<a@example.com>")
    b = mail(2, "Lee Chen", datetime(2026, 10, 1, 12, 0), mid="<b@example.com>")
    c = mail(3, "Sam Patel", datetime(2026, 10, 1, 13, 0), irt="<a@example.com>", refs="<b@example.com>")
    d = mail(4, "Tom Becker", datetime(2026, 10, 1, 14, 0), irt="<gone@example.com>", refs="<a@example.com> <b@example.com> <gone2@example.com>")
    e = mail(5, "Priya", datetime(2026, 10, 1, 15, 0), head(G2, datetime(2026, 10, 1, 15, 0)), irt="<b@example.com>")  # a new key
    t = thread(a, b, c, d, e)
    assert parent_of(t, c) is a and rule_of(t, c) == 2  # In-Reply-To before References
    assert parent_of(t, d) is b and rule_of(t, d) == 3  # the last one held that References names
    assert parent_of(t, e) is b and rule_of(t, e) == 2  # a changed subject's new key, joined by In-Reply-To
    assert parent_of(t, a) is None and rule_of(t, a) == 4
    assert not any(n.kind == et.GAP for n in t.nodes)  # rules 2 to 4 give no gaps


def test_a_loop_of_broken_headers_is_cut():
    a = mail(1, "Dana Ortiz", START, mid="<a@example.com>", irt="<b@example.com>")
    b = mail(2, "Lee Chen", datetime(2026, 10, 1, 12, 0), mid="<b@example.com>", irt="<a@example.com>")
    t = thread(a, b)
    assert len(t.lines) == 2 and sum(1 for n in t.nodes if n.parent is None) == 1


def test_an_email_that_only_leads_into_a_loop_keeps_its_parent():
    c = mail(1, "Sam Patel", START, mid="<c@example.com>", irt="<a@example.com>")
    a = mail(2, "Dana Ortiz", datetime(2026, 10, 1, 10, 0), mid="<a@example.com>", irt="<b@example.com>")
    b = mail(3, "Lee Chen", datetime(2026, 10, 1, 11, 0), mid="<b@example.com>", irt="<a@example.com>")
    t = thread(c, a, b)
    assert parent_of(t, c) is a  # the loop is a's and b's: c, which answers a, isn't cut from it
    assert sum(1 for n in t.nodes if n.parent is None) == 1


# ---- gaps (1330) ----
def test_gaps_count_the_levels_between_and_say_their_times():
    a = mail(1, "Tom Becker", START, head())
    missing = [level(datetime(2026, 10, 1, 15, 20)), level(datetime(2026, 10, 2, 9, 0))]
    b = mail(2, "Tom Becker", datetime(2026, 10, 9, 8, 0), a.index + "".join(missing) + level(datetime(2026, 10, 9, 8, 0)))
    t = thread(a, b)
    assert [x.kind for x in t.lines] == ["email", "gap", "email"]
    gap = t.lines[1]
    assert gap.count == 2 and len(gap.times) == 2
    assert et.gap_words(gap, datetime(2026, 10, 1, 9, 0), TODAY) == "2 emails not here, about Thu 1 Oct to Fri 2 Oct"
    one = mail(2, "Tom Becker", datetime(2026, 10, 9, 8, 0), a.index + missing[0] + level(datetime(2026, 10, 9, 8, 0)))
    t1 = thread(a, one)
    assert t1.lines[1].count == 1
    assert et.gap_words(t1.lines[1], datetime(2026, 10, 1, 9, 0), TODAY) == "1 email not here, about 15:20"
    assert et.gap_words(t1.lines[1], datetime(2026, 9, 30, 9, 0), TODAY) == "1 email not here, about Thu 1 Oct 15:20"
    assert t1.answered_by(1) is one and t1.parent_email(2) == (None, t1.nodes[t1.lines[1].node])
    assert et.gap_said(t1, 1, TODAY) == ("DocRepo doesn't hold this email. Tom Becker's of Fri 9 Oct answers it: Find in Outlook "
                                         "opens that one, and Outlook shows its conversation with this one in it.")
    assert et.answers_words(t1, 2, ME, TODAY) == "Answers an email DocRepo doesn't hold, about Thu 1 Oct 15:20"


def test_a_root_with_levels_has_the_first_emails_above_it():
    b = mail(2, "Tom Becker", datetime(2026, 10, 9, 8, 0), head() + level(datetime(2026, 10, 1, 15, 20)) + level(datetime(2026, 10, 9, 8, 0)))
    t = thread(b)
    assert [(x.kind, x.count) for x in t.lines] == [("gap", 2), ("email", 0)]
    assert et.gap_words(t.lines[0], None, TODAY) == "2 emails not here, about Thu 1 Oct, 09:00 to 15:20"


def test_two_answers_to_an_email_not_held_share_its_gap_which_forks():
    a = mail(1, "Dana Ortiz", START, head())
    x = level(datetime(2026, 10, 1, 10, 0))
    b = mail(2, "Lee Chen", datetime(2026, 10, 1, 12, 0), a.index + x + level(datetime(2026, 10, 1, 12, 0)))
    c = mail(3, "Sam Patel", datetime(2026, 10, 1, 13, 0), a.index + x + level(datetime(2026, 10, 1, 13, 0), n=1))
    t = thread(a, b, c)
    assert [(x.kind, x.level, x.lane) for x in t.lines] == [("email", 0, -1), ("gap", 0, -1), ("email", 1, 0), ("email", 1, 1)]
    assert t.lines[1].count == 1 and t.forks


# ---- forks, branches, levels and lanes (1329) ----
def seal() -> tuple[Email, ...]:
    """The mock's thread: you and Lee Chen each answer Dana; Sam answers you, Dana answers Lee, then Dana's rev B."""
    a = mail(1, "Dana Ortiz <dana@example.com>", START, head())
    you = mail(2, "Me Example", datetime(2026, 10, 1, 11, 40), a.index + level(datetime(2026, 10, 1, 11, 40)))
    lee = mail(3, "Lee Chen", datetime(2026, 10, 1, 12, 20), a.index + level(datetime(2026, 10, 1, 12, 20), n=1))
    sam = mail(4, "Sam Patel", datetime(2026, 10, 2, 7, 50), you.index + level(datetime(2026, 10, 2, 7, 50)))
    dana = mail(5, "Dana Ortiz", datetime(2026, 10, 2, 8, 30), lee.index + level(datetime(2026, 10, 2, 8, 30)), mid="<sf5@example.com>")
    rev_b = mail(6, "Dana Ortiz", datetime(2026, 10, 5, 16, 20), head(G2, datetime(2026, 10, 5, 16, 20)), irt="<sf5@example.com>",
                 subject="Seal flush plan rev B")
    return a, you, lee, sam, dana, rev_b


def test_a_fork_steps_its_answers_in_each_its_own_branch_and_lane():
    a, you, lee, sam, dana, rev_b = seal()
    t = thread(a, you, lee, sam, dana, rev_b)
    assert [x.email for x in t.lines] == [a, you, sam, lee, dana, rev_b]  # depth first, answers in time order
    assert [x.level for x in t.lines] == [0, 1, 1, 1, 1, 1]  # in a step only at the fork
    assert [x.lane for x in t.lines] == [-1, 0, 0, 1, 1, 1]
    assert [(x.joins_up, x.joins_down) for x in t.lines] == [(False, True), (False, True), (True, False), (False, True), (True, True),
                                                            (True, False)]
    assert [b.name for b in t.leaves()] == ["Me Example", "Lee Chen"] and t.forks
    assert [et.branch_words(b, ME) for b in t.leaves()] == ["your", "Lee's"]
    assert et.answers_words(t, 5, ME, TODAY) == "Answers Dana Ortiz, Fri 2 Oct 08:30, on Lee's branch · subject now “Seal flush plan rev B”"
    assert et.answers_words(t, 2, ME, TODAY) == "Answers you, Thu 1 Oct 11:40, on your branch"
    assert et.answers_words(t, 0, ME, TODAY) == ""


def test_lanes_go_round_the_four_in_turn():
    a = mail(1, "Dana Ortiz", START, head())
    answers = [mail(2 + i, f"Person {i}", START + timedelta(hours=1 + i), a.index + level(START + timedelta(hours=1 + i), n=i)) for i in range(5)]
    t = thread(a, *answers)
    assert [x.lane for x in t.lines] == [-1, 0, 1, 2, 3, 0] and all(x.level == 1 for x in t.lines[1:])
    deeper = mail(9, "Lee Chen", START + timedelta(days=1), answers[0].index + level(START + timedelta(days=1)))
    deeper2 = mail(10, "Sam Patel", START + timedelta(days=2), answers[0].index + level(START + timedelta(days=2), n=1))
    t = thread(a, *answers, deeper, deeper2)
    nested = [(x.email.sender, x.level, x.lane) for x in t.lines[1:4]]
    assert nested == [("Person 0", 1, 0), ("Lee Chen", 2, 1), ("Sam Patel", 2, 2)]  # a fork in a branch steps in again


def test_a_thread_with_no_fork_is_one_plain_list():
    a = mail(1, "Dana Ortiz", START, head())
    b = mail(2, "Lee Chen", datetime(2026, 10, 1, 12, 0), a.index + level(datetime(2026, 10, 1, 12, 0)))
    c = mail(3, "Dana Ortiz", datetime(2026, 10, 1, 13, 0), b.index + level(datetime(2026, 10, 1, 13, 0)))
    t = thread(a, b, c)
    assert [(x.level, x.lane) for x in t.lines] == [(0, -1)] * 3 and not t.forks and len(t.branches) == 1
    assert [(x.joins_up, x.joins_down) for x in t.lines] == [(False, True), (True, True), (True, False)]


# ---- your turn (1331) ----
def test_your_turn_by_the_to_line_without_it_and_with_no_owner():
    a, you, lee, sam, dana, rev_b = seal()
    to = {sam.capture: "Dana Ortiz; Lee Chen", rev_b.capture: "Me Example; Lee Chen; Sam Patel"}
    t = thread(a, you, lee, sam, dana, rev_b, to=to)
    assert [b.turn for b in t.leaves()] == [False, True]  # Sam didn't write to you; Dana did, on Lee's
    assert t.turn and t.lines[t.first_line()].email is rev_b
    assert et.facts(t, ME, 2) == "Dana, you, Lee and Sam · 6 emails · 2 files · 2 branches · your turn on Lee's"
    to[rev_b.capture] = "Lee Chen; ME@example.com"  # by their address, in any case
    assert thread(a, you, lee, sam, dana, rev_b, to=to).turns()[0].name == "Lee Chen"
    to[rev_b.capture] = "Lee Chen"
    t = thread(a, you, lee, sam, dana, rev_b, to=to)
    assert not t.turn and t.lines[t.first_line()].email is rev_b  # not your turn: the newest email first
    kept_none = thread(a, you, lee, sam, dana, rev_b, to={})  # no To line kept: enough that it isn't yours
    assert [b.turn for b in kept_none.leaves()] == [True, True]
    assert not thread(a, you, lee, sam, dana, rev_b, owner=None, to={}).turn  # no owner named in Settings
    mine = mail(7, "Me Example <me@example.com>", datetime(2026, 10, 6, 9, 0), rev_b.index + level(datetime(2026, 10, 6, 9, 0), datetime(2026, 10, 5, 16, 20)))
    t = thread(a, you, lee, sam, dana, rev_b, mine, to={})
    assert [b.turn for b in t.leaves()] == [True, False]  # your own answer is the newest on Lee's


def test_an_email_whose_sender_wasnt_kept_is_nobodys_turn():
    a = mail(1, "", START)  # captured before release 5.74 and never filled in (decision 463)
    t = thread(a, to={})
    assert not t.turn and et.people_words(t.conversation, ME) == "an unknown sender"


def test_a_plain_list_is_your_turn_with_no_branch_named():
    a = mail(1, "Tyler Nguyen", START, head())
    t = thread(a, to={})
    assert et.facts(t, ME, 1) == "Tyler Nguyen · 1 email · 1 file · your turn"


# ---- the order (1331) ----
def test_your_turn_first_then_the_newest():
    old_turn = thread(mail(1, "Dana Ortiz", START, head()), to={})
    new_not = thread(mail(2, "Me Example", datetime(2026, 10, 5, 9, 0), head(G2, datetime(2026, 10, 5, 9, 0))), to={})
    newer_turn = thread(mail(3, "Lee Chen", datetime(2026, 10, 3, 9, 0)), to={})
    threads = [old_turn, new_not, newer_turn]
    assert et.ordered(threads, "turn") == [newer_turn, old_turn, new_not]
    assert et.ordered(threads, "newest") == [new_not, newer_turn, old_turn]


# ---- the words ----
@pytest.mark.parametrize(("who", "parts"), [
    ("Dana Ortiz <dana@example.com>", ("Dana Ortiz", "dana@example.com")),
    ('"Ortiz, Dana" <dana@example.com>', ("Ortiz, Dana", "dana@example.com")),
    ("Dana Ortiz", ("Dana Ortiz", "")),
    ("dana@example.com", ("", "dana@example.com")),
])
def test_split_address(who, parts):
    assert et.split_address(who) == parts


def test_the_owner_from_people_and_who_wrote():
    people = {"P001": SimpleNamespace(name="Me Example", aliases=["Mo Example"], email="me@example.com")}
    owner = et.Owner.of(SimpleNamespace(people=people), "P001")
    assert owner.is_me("Me Example") and owner.is_me("mo example") and owner.is_me("Someone <ME@example.com>")
    assert not owner.is_me("Dana Ortiz") and owner.named_in("Dana Ortiz; Me Example")
    assert et.Owner.of(SimpleNamespace(people=people), None) is None and et.Owner.of(SimpleNamespace(people=people), "P009") is None
    cv = Conversation("X", list(seal()))
    assert et.people_words(cv, ME) == "Dana, you, Lee and Sam"  # one more is named
    assert et.people_words(cv, ME, most=2) == "Dana, you and 2 more"
    assert et.people_words(Conversation("Y", list(seal()[:2])), ME) == "Dana and you"
    assert et.people_words(Conversation("Y", [replace(seal()[1])]), ME) == "You"


def test_a_name_written_last_name_first_gives_its_first_name():
    assert [et.first_name(n) for n in ("Dana Ortiz", "Ortiz, Dana", "Ortiz, Dana M.", "dana@example.com", "Ortiz,", "")] == \
        ["Dana", "Dana", "Dana", "dana@example.com", "Ortiz,", ""]
    a, you, lee, *_rest = seal()
    cv = Conversation("Y", [replace(a, sender='"Ortiz, Dana" <dana@example.com>'), you, replace(lee, sender="Chen, Lee")])
    assert et.people_words(cv, ME) == "Dana, you and Lee"
    t = thread(replace(a, sender="Ortiz, Dana"), you, replace(lee, sender="Chen, Lee"))
    assert [et.branch_words(b, ME) for b in t.leaves()] == ["your", "Lee's"]


def test_a_conversations_files_each_once():
    cv = Conversation("X", list(seal()[:3]))
    model = SimpleNamespace(captures={"C000001": SimpleNamespace(document_ids=["D1", "D2"]), "C000002": SimpleNamespace(document_ids=["D2", "D9"])},
                            documents={"D1": 1, "D2": 2})
    assert et.file_count(model, cv) == 2  # a document gone isn't counted, nor one twice


def test_a_rows_time_is_its_time_on_the_day_above():
    assert et.when_words(datetime(2026, 10, 1, 11, 40), datetime(2026, 10, 1, 9, 0), TODAY) == "11:40"
    assert et.when_words(datetime(2026, 10, 2, 8, 0), datetime(2026, 10, 1, 9, 0), TODAY) == "Fri 2 Oct"
    assert et.when_words(datetime(2026, 10, 2, 8, 0), None, TODAY) == "Fri 2 Oct"
