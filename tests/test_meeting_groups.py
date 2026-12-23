"""The meeting workspace's rules (release 5.314, the design workspace's ``docs/mods/meeting-workspace-build-plan.md``,
decisions 1510 to 1520): what's kept, blocks and what they show, every move and its Undo, Suggest groups on the mock's own
follow-ups, parents to make, and what's handed to Settle. Made-up people and words only."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest

from docrepo import db, meeting_file, meeting_groups, meeting_pack, tasks
from docrepo.config import Settings
from docrepo.meeting_file import TOP, Choice, Merge
from docrepo.meeting_groups import NEW, OUT, Groups, GroupError
from docrepo.meeting_record import PROPOSALS_FORMAT, Context, ProposalsReport, check_proposals
from docrepo.model import Model
from docrepo.people import add_person
from docrepo.sample import load_sample
from docrepo.save import CaptureDraft, save_capture
from docrepo.turns import Turn

AT = datetime(2026, 12, 23, 9, 0)
SETTINGS = Settings(me="P001")
#: The mock's follow-ups: words, owner, parent (P the pump, V the valve), in the notes, due, background.
MOCK = [("Pull the work order history for P-204A", "Tom", "P", True, "2026-12-24", "The seal was last changed in the spring [T001]."),
        ("Ask the vendor about the elastomer grade in the seal", "Omar", "P", False, None, ""),
        ("Find out why the seal flush line was partly blocked", "Priya", "P", False, None, ""),
        ("Check stores for a V-110 packing set", "Lena", "V", True, "2026-12-23", ""),
        ("Replace the V-110 packing at the next outage", None, "V", True, "2027-01-28", ""),
        ("Replace the torn strainer basket gasket", None, "P", True, None, ""),
        ("Work out the pipe's rating at the new temperature and share it", "Priya", "P", False, None, ""),
        ("Ask Mike what he knows about the pipe's rating", "Me", "P", False, None, ""),
        ("Tighten the loose coupling guard", None, "P", False, None, ""),
        ("Find out how old the V-110 gland backing is", "Tom", "V", False, None, ""),
        ("Send Omar the spring seal change's kit number", "Tom", "P", False, None, ""),
        ("Write up the meeting's actions", "Me", "P", False, None, "")]


class Env:
    """A sample root with the mock's people, its two parent tasks and a meeting, and the mock's proposals checked."""

    def __init__(self, conn, root, fs) -> None:
        self.conn = conn
        load_sample(conn)
        self.people = {"Me": "P001"} | {n: add_person(conn, f"{n} Example") for n in ("Tom", "Omar", "Priya", "Lena")}
        self.parents = {k: tasks.create_task(conn, SETTINGS, title=t, at=AT, created_by="Test")
                        for k, t in (("P", "Cooling water pump P-204A"), ("V", "Valve V-110"))}
        self.meeting = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Notes", meeting=True, meeting_name="Debrief"), AT).meeting
        items: list[dict[str, Any]] = [
            {"kind": "follow-up", "id": f"A{i}", "text": w, "source": "both" if n else "transcript only", "cites": ["T001", "N"] if n else ["T001"],
             "owner": self.people.get(o) if o else None, "due": d, "explicit": "stated", "notes_backed": n, "task": self.parents[p],
             "background": b} for i, (w, o, p, n, d, b) in enumerate(MOCK, start=1)]
        items += [{"kind": "decision", "id": "D1", "text": "Replaced at the next outage", "source": "both", "cites": ["N"], "label": "agreed"},
                  {"kind": "question", "id": "Q1", "text": "Is the date firm?", "source": "both", "cites": ["N"], "person": "Someone Else"}]
        self.text = json.dumps({"format": PROPOSALS_FORMAT, "meeting": self.meeting, "items": items})
        self.report: ProposalsReport = check_proposals(self.text, Context(self.meeting, numbered=[Turn("T001", "Tom", None, "Yes.", 1)],
                                                                          people=self.model().people, open_tasks=set(self.model().tasks)))
        assert self.report.problems == []

    def model(self) -> Model:
        return Model(self.conn)

    def groups(self, every: bool = True) -> Groups:
        g = Groups(meeting_groups.load(self.conn, "d", self.report, meeting_pack.BOTH), self.report, self.model(), self.meeting)
        if every:
            for x in g.follow_ups:
                g.approve(x, True)
        return g


@pytest.fixture
def e(data_root, fs):
    conn = db.connect(fs, data_root)
    yield Env(conn, data_root, fs)
    conn.close()


def rows(g: Groups) -> list[list[str]]:
    return [b.rows for b in g.ws.blocks]


# ---- approving ----
def test_the_start_and_the_counts(e):
    g = e.groups(every=False)
    assert g.ready() == ["A1", "A4", "A5", "A6"] and g.approved("D1") and not g.approved("Q1")
    assert g.counts_words() == "4 approved, 8 left out. Also approved: 1 of 2 from this meeting"
    assert g.make_words() == "Make 4 tasks"
    with pytest.raises(GroupError, match="Pick who the question is for"):
        g.approve("Q1", True)
    g.choice("Q1").person = e.people["Lena"]
    g.approve("Q1", True)
    assert g.approved("Q1")
    for x in g.follow_ups:
        g.approve(x, False)
    assert g.make_words() == "File 2 approved items, no tasks"
    for x in ("D1", "Q1"):
        g.approve(x, False)
    assert g.make_words() == "Finish with nothing made"


def test_a_follow_up_left_out_leaves_its_block_and_undo_doesnt_put_it_back(e):
    g = e.groups()
    g.move(["A1", "A2"], NEW)
    g.move(["A2"], OUT)
    g.move(["A2"], "B1")
    g.approve("A2", False)
    assert rows(g) == [["A1"]] and "A2" in g.left_out()
    g.undo()
    assert rows(g) == [["A1"]]
    g.approve("A1", False)
    assert rows(g) == []  # a block that loses its last follow-up goes


def test_an_added_follow_up_is_approved_and_can_go_in_a_block(e):
    g = e.groups()
    x = g.add("  Order spare   seals ")
    assert (x, g.words(x), g.approved(x), g.order()[-1]) == ("O1", "Order spare seals", True, "O1")
    assert g.move(["O1", "A1"], NEW).rows == ["O1", "A1"] and g.add("Another") == "O2"
    with pytest.raises(GroupError):
        g.add("  ")
    h = g.hand()
    assert h.merges[0].rows == ["O1", "A1"] and h.merges[0].before["O1"].text == "Order spare seals" and h.choices["A1"].accepted


# ---- what a block shows ----
def test_a_block_unedited_shows_what_its_follow_ups_give(e):
    g = e.groups()
    b = g.move(["A5", "A4"], NEW)
    v = g.view(b)
    assert (v.name, v.owner, v.due, v.under, v.clash) == (
        "Replace the V-110 packing at the next outage", e.people["Lena"], "2026-12-23", e.parents["V"], ())
    assert v.notes == ("- Replace the V-110 packing at the next outage (T001 Notes)\n"
                       "- Check stores for a V-110 packing set (T001 Notes)")
    assert (b.name, b.owner, b.due, b.under, b.notes) == (None,) * 5
    assert g.notes_of(["A1"]) == ("- Pull the work order history for P-204A\n"
                                  "  - The seal was last changed in the spring. (T001 Notes)")


def test_two_owners_are_said_and_the_firsts_stands_until_one_is_picked(e):
    g = e.groups()
    b = g.move(["A1", "A3", "A6"], NEW)
    v = g.view(b)
    assert v.owner == e.people["Tom"] and v.clash == (e.people["Tom"], e.people["Priya"])
    assert g.clash_words(v) == "Tom's and Priya's: pick who has it"
    assert g.edit(b.id, "owner", e.people["Tom"])  # the one shown, picked: that settles it
    assert g.view(g.block(b.id)).clash == () and g.clash_words(g.view(g.block(b.id))) == ""
    assert g.hand().merges[0].choice.owner == e.people["Tom"]


def test_the_notes_follow_the_follow_ups_until_theyre_edited_then_keep_every_one_added(e):
    g = e.groups()
    b = g.move(["A2"], NEW)
    g.move(["A3"], b.id)
    assert g.view(g.block(b.id)).notes.count("\n- ") == 1
    assert g.hand().merges[0].choice.notes is None  # Settle writes Why and the checklist
    g.edit(b.id, "notes", "My own words\n")
    g.move(["A6"], b.id)
    assert g.view(g.block(b.id)).notes == "My own words\n- Replace the torn strainer basket gasket (T001 Notes)"
    g.move(["A3"], OUT)
    assert g.view(g.block(b.id)).notes.startswith("My own words") and g.hand().merges[0].choice.notes.startswith("My own words")
    g.edit(b.id, "notes", "  ")  # emptied: filled from its follow-ups again
    assert g.block(b.id).notes is None and g.view(g.block(b.id)).notes.startswith("- Ask the vendor")


def test_an_edit_that_changes_nothing_isnt_one(e):
    g = e.groups()
    b = g.move(["A1"], NEW)
    kept = len(g.history)
    assert not g.edit(b.id, "name", "Pull the work order  history for P-204A") and not g.edit(b.id, "due", "2026-12-24")
    assert len(g.history) == kept and g.block(b.id).name is None
    assert g.edit(b.id, "due", "") and g.view(g.block(b.id)).due == ""
    g.edit(b.id, "due", "soon")
    assert g.blank_due() == ["1"]


# ---- moves ----
def test_every_move_and_its_undo(e):
    g = e.groups()
    seen = [rows(g)]

    def did(want: list[list[str]]) -> None:
        assert rows(g) == want
        seen.append(want)

    g.move(["A1", "A2"], NEW)
    did([["A1", "A2"]])
    g.move(["A3"], NEW)
    did([["A1", "A2"], ["A3"]])
    g.move(["A4", "A5"], "B2")  # several from the list onto a block
    did([["A1", "A2"], ["A3", "A4", "A5"]])
    g.move(["A2", "A5"], "B1")  # one there already, one from another block
    did([["A1", "A2", "A5"], ["A3", "A4"]])
    g.move(["A3", "A4"], "B1")  # a block that loses its last goes, and the numbers close up
    did([["A1", "A2", "A5", "A3", "A4"]])
    g.move(["A5", "A6"], NEW)  # from a block and from the list together
    did([["A1", "A2", "A3", "A4"], ["A5", "A6"]])
    g.move(["A2"], OUT)
    did([["A1", "A3", "A4"], ["A5", "A6"]])
    g.edit("B1", "name", "Renamed")
    g.ungroup()
    did([])
    assert g.undo() and rows(g) == seen[-2] and g.view(g.block("B1")).name == "Renamed"
    assert g.undo() and g.block("B1").name is None
    for want in reversed(seen[:-2]):
        assert g.undo() and rows(g) == want
    assert not g.undo()


def test_a_move_that_changes_nothing_isnt_one_and_undo_keeps_the_last_twenty(e):
    g = e.groups()
    g.move(["A1"], NEW)
    assert g.move(["A1"], "B1") is None and g.move(["A2"], OUT) is None and g.move(["D1", "X"], NEW) is None and len(g.history) == 1
    g.approve("A9", False)
    assert g.move(["A9"], NEW) is None  # left out: it has to be brought back first
    with pytest.raises(GroupError, match="isn't there any more"):
        g.move(["A2"], "B9")
    for _ in range(15):
        g.move(["A2"], NEW)
        g.move(["A2"], OUT)
    assert len(g.history) == meeting_groups.UNDO_MOVES == 20
    while g.undo():
        pass
    assert rows(g) == [["A1"]]


def test_the_numbers_close_up_after_a_block_goes_and_ids_arent_used_again(e):
    g = e.groups()
    first, second, third = (g.move([x], NEW) for x in ("A1", "A2", "A3"))
    assert [g.number(b) for b in g.ws.blocks] == [1, 2, 3]
    g.move(["A1"], OUT)
    assert [(g.number(b), b.id) for b in g.ws.blocks] == [(1, second.id), (2, third.id)]
    assert g.move(["A1"], NEW).id not in (first.id, second.id, third.id)


# ---- Suggest groups ----
def test_suggest_groups_on_the_mocks_follow_ups(e):
    """Same parent and same owner; one with no owner joins the first such group with its parent; none of one."""
    g = e.groups()
    assert g.suggest() == 4
    assert rows(g) == [["A1", "A11", "A6", "A9"],  # Tom's on the pump, with those no one owns
                       ["A3", "A7"],  # Priya's
                       ["A4", "A5"],  # Lena's on the valve, with the one no one owns
                       ["A8", "A12"]]  # the owner's own
    assert all(b.suggested for b in g.ws.blocks) and g.loose() == ["A2", "A10"]
    assert all(g.view(b).clash == () for b in g.ws.blocks)
    g.move(["A11"], OUT)
    assert not g.ws.blocks[0].suggested and g.ws.blocks[1].suggested  # touched, so not only suggested any more
    g.undo()
    g.undo()
    assert rows(g) == []


def test_suggest_groups_takes_only_what_isnt_in_a_block_and_joins_the_ownerless(e):
    g = e.groups(every=False)
    for x in g.follow_ups:
        g.approve(x, x in ("A5", "A6", "A9", "A10"))
    g.move(["A10"], NEW)
    assert g.suggest() == 1 and rows(g) == [["A10"], ["A6", "A9"]]  # A5 alone on the valve with no owner
    assert g.suggest() == 0 and len(g.history) == 2


# ---- parents to make ----
def test_a_chain_of_parents_and_one_shared_by_two_blocks(e):
    g = e.groups()
    a, b = g.move(["A4"], NEW), g.move(["A5"], NEW)
    assert g.put_under(a.id, ["Outage work", "January outage"], e.parents["V"])  # lowest first
    under = g.view(g.block(a.id)).under
    assert g.path(under) == [("Valve V-110", False), ("January outage", True), ("Outage work", True)]
    assert [p.name for p in g.offered_parents(b.id)] == ["January outage", "Outage work"] and g.offered_parents(a.id) == []
    g.put_under(b.id, [], under)
    assert g.view(g.block(b.id)).under == under and g.make_words() == "Make 12 tasks and 2 parents"
    # the same chain opened and changed in the other block: the parent both have is the same one
    assert not g.put_under(b.id, ["Outage work", "January outage"], e.parents["V"])
    g.put_under(b.id, ["Packing", "Outage work", "January outage"], e.parents["V"])
    assert len(g.used()) == 3 and g.view(g.block(a.id)).under == under and g.chain(g.view(g.block(b.id)).under)[1] == under
    # and one no block uses any more isn't made, but Undo brings it back
    g.put_under(b.id, [], e.parents["V"])
    g.put_under(a.id, [], TOP)
    assert g.used() == [] and g.view(g.block(a.id)).under == TOP and g.path(TOP) == [] and g.make_words() == "Make 12 tasks"
    g.undo()
    assert [p.name for p in g.used()] == ["January outage", "Outage work"]


def test_a_loop_and_a_task_not_open_are_refused_as_theyre_picked(e):
    g = e.groups()
    a, b = g.move(["A4"], NEW), g.move(["A5"], NEW)
    g.put_under(a.id, ["Low", "High"], TOP)
    low, high = g.chain(g.view(g.block(a.id)).under)
    was, moves = meeting_groups.dumps(g.ws), len(g.history)
    with pytest.raises(GroupError, match="under itself"):
        g.put_under(a.id, ["High"], low)  # High is above Low
    assert meeting_groups.dumps(g.ws) == was and len(g.history) == moves
    e.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-12-23' WHERE id = ?", (e.parents["V"],))
    g.use(e.model())
    with pytest.raises(GroupError, match="isn't open"):
        g.put_under(b.id, [], e.parents["V"])
    with pytest.raises(GroupError, match="needs a name"):
        g.put_under(b.id, ["  "], TOP)
    assert g.under("A5") == g.home  # its proposal's task closed since: the meeting's home, as Settle files it
    g.put_under(b.id, [], high)
    assert g.path(g.view(g.block(b.id)).under) == [("High", True)]


# ---- what's kept ----
def test_a_workspace_comes_back_as_it_was_kept(e):
    g = e.groups()
    g.add("Order seals")
    b = g.move(["A1", "O1"], NEW)
    for name, value in (("name", "Seals"), ("owner", ""), ("due", "2026-12-30"), ("notes", "Mine")):
        g.edit(b.id, name, value)
    g.put_under(b.id, ["Outage"], TOP)
    g.choice("A2").text = "Reworded"
    meeting_groups.save_workspace(e.conn, "d", g.ws)
    back = e.groups(every=False)
    assert back.ws == g.ws and back.words("A2") == "Reworded" and back.history == []
    # another file's digest starts afresh
    assert meeting_groups.load(e.conn, "other", e.report, meeting_pack.BOTH).blocks == []


@pytest.mark.parametrize("raw", ["not json", "[]", '{"format": "docrepo-meeting-workspace-9"}', "[" * 100_000], ids=["not json", "a list", "another format", "too deep"])
def test_a_kept_workspace_that_cant_be_read_starts_afresh(e, raw):
    db.set_state(e.conn, meeting_file.WORKSPACE_KEY + "d", raw)
    assert e.groups(every=False).ready() == ["A1", "A4", "A5", "A6"]


def test_parts_of_the_wrong_shape_are_left_out(e):
    data = {"format": meeting_groups.FORMAT, "choices": [{"id": "A2", "accepted": True}, 7], "added": [{"id": "A9"}, {"id": "O1", "text": "Mine"}],
            "blocks": [{"id": "B1", "rows": ["A2", "A99", "A3"]}, {"id": "B2", "rows": ["A2"]}, {"id": "zz", "rows": ["A4"]},
                       {"id": "B4", "rows": []}, {"id": "B5", "rows": ["A4"], "name": 7, "under": "N7"}], "parents": [{"id": "N1"}, 3]}
    db.set_state(e.conn, meeting_file.WORKSPACE_KEY + "d", json.dumps(data))
    g = e.groups(every=False)
    assert rows(g) == [["A2"], ["A4"]] and g.ws.parents == []  # not offered, left out, in a block already
    assert g.block("B5").name is None and g.view(g.block("B5")).under == e.parents["V"] and g.approved("O1")


def test_what_the_settle_window_kept_is_read_once_into_blocks(e):
    """Merges and added follow-ups kept before release 5.314; a choice of None reads as the row's start."""
    choices = {"A1": Choice("A1", None), "A2": Choice("A2", True, owner=e.people["Tom"]), "A4": Choice("A4", False, "Done already")}
    meeting_file.save_choices(e.conn, "d", choices)
    meeting_file.save_added(e.conn, "d", [Choice("O1", None, text="Order seals")])
    meeting_file.save_merges(e.conn, "d", [
        Merge("M1", ["A3", "A5"], {"A3": Choice("A3", None, due="2026-12-29")}, Choice("M1", True, text="Both", task="", background="Because.")),
        Merge("M2", ["A6", "A7"], {}, Choice("M2", False, "No"))])
    g = e.groups(every=False)
    assert g.ready() == ["A1", "A2", "A3", "A5", "O1"] and g.choice("A4").reason == ""
    [b] = g.ws.blocks
    v = g.view(b)
    assert (b.rows, v.name, v.due, v.under) == (["A3", "A5"], "Both", "2026-12-29", e.parents["P"])
    assert g.hand().merges[0].choice.background == "Because."
    meeting_groups.save_workspace(e.conn, "d", g.ws)
    meeting_file.save_merges(e.conn, "d", [])
    assert rows(e.groups(every=False)) == [["A3", "A5"]]  # the workspace's own from now on


# ---- handed to Settle ----
def test_a_block_of_one_is_its_rows_edits_and_two_or_more_a_merge(e):
    g = e.groups()
    g.approve("A12", False)
    one, two = g.move(["A1"], NEW), g.move(["A2", "A3"], NEW)
    g.edit(one.id, "name", "Renamed")
    g.put_under(two.id, ["Outage"], TOP)
    h = g.hand()
    a1 = h.choices["A1"]
    assert (a1.text, a1.owner, a1.due, a1.task, a1.notes) == ("Renamed", e.people["Tom"], "2026-12-24", e.parents["P"], None)
    [m] = h.merges
    assert (m.id, m.rows, m.choice.task, m.choice.owner) == ("M2", ["A2", "A3"], h.parents[0].id, e.people["Omar"])
    assert h.choices["A4"].changes() == {} and h.choices["A12"].accepted is False
    assert all(c.accepted in (True, False) and c.reason == "" for c in h.choices.values())
    assert g.choice("A1").text is None  # handing over changes nothing kept


def test_what_the_blocks_show_is_what_settle_makes(e, data_root, fs):
    g = e.groups()
    g.suggest()
    a = g.ws.blocks[0]
    g.edit(a.id, "name", "Pump follow-ups")
    g.put_under(a.id, ["January outage"], e.parents["P"])
    meeting_groups.save_workspace(e.conn, meeting_file.digest(e.text), g.ws)
    views = [g.view(b) for b in g.ws.blocks]
    want = {(v.name, v.owner, v.due) for v in views} | {(g.words(x), g.owner(x), g.due(x)) for x in g.loose()}
    h = g.hand()
    out = meeting_file.settle(e.conn, data_root, fs, SETTINGS, e.meeting, e.report, e.text, h.choices, AT, h.merges, added=h.added, parents=h.parents)
    m = e.model()
    made = [m.tasks[t] for t, _ in out.undo.follow_ups]
    assert {(t.title, (t.assignees or [""])[0], t.due or "") for t in made} == want and len(made) == g.tasks()
    meeting_file.undo_settle(e.conn, data_root, fs, SETTINGS, out.undo, AT)
    back = Groups(meeting_groups.load(e.conn, meeting_file.digest(e.text), e.report, meeting_pack.BOTH), e.report, e.model(), e.meeting)
    assert back.ws == g.ws  # the blocks as they were


def test_a_settles_workspace_to_look_at_is_the_one_kept_or_made_from_its_choices(e, data_root, fs):
    """``of_settled``: with the blocks kept, as they were; from a settle before release 5.314, its merges as blocks."""
    from dataclasses import replace

    g = e.groups()
    g.move(["A2", "A3"], NEW)
    g.put_under(g.ws.blocks[0].id, ["Outage"], TOP)
    meeting_groups.save_workspace(e.conn, meeting_file.digest(e.text), g.ws)
    h = g.hand()
    meeting_file.settle(e.conn, data_root, fs, SETTINGS, e.meeting, e.report, e.text, h.choices, AT, h.merges, added=h.added, parents=h.parents)
    kept = meeting_file.load_settled(e.conn, meeting_file.digest(e.text))
    assert kept is not None
    assert meeting_groups.of_settled(kept, e.report, meeting_pack.BOTH) == g.ws
    before = meeting_groups.of_settled(replace(kept, blocks="", parents=[]), e.report, meeting_pack.BOTH)
    [b] = before.blocks
    assert b.rows == ["A2", "A3"] and before.choices["A1"].accepted and before.parents == []


def test_a_settled_file_with_blocks_and_parents_is_read_for_the_summary_email(e, data_root, fs):
    """``meeting_email.settled_text`` on format 3: each task once, under its parent."""
    from docrepo import meeting_email

    g = e.groups()
    a = g.move(["A2", "A3"], NEW)
    g.edit(a.id, "name", "Seal questions")
    g.put_under(a.id, ["Outage"], TOP)
    h = g.hand()
    meeting_file.settle(e.conn, data_root, fs, SETTINGS, e.meeting, e.report, e.text, h.choices, AT, h.merges, added=h.added, parents=h.parents)
    found = meeting_email.settled_file(e.conn, data_root, e.meeting)
    assert found is not None and found[1]["format"] == meeting_file.FORMAT
    text = meeting_email.settled_text(e.model(), e.meeting, found[1])
    lines = [x for x in text.split("## Decisions")[0].splitlines() if x.startswith("- ")]
    assert len(lines) == g.tasks() and sum("Seal questions" in x for x in lines) == 1
