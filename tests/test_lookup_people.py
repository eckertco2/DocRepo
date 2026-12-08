"""People in the glossary lookup, and glossaries searched only when named (release 5.239, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decisions 1052 to 1060), without Qt: who's found and how they're ranked, people and
glossary rows as one list, "@", a glossary left out until it's named, naming one first, the title, what the copy keys copy,
the reads, and the setting. Over the sample's people (Priya Shah, Tom Becker, Mike Ortiz, Tyler Nguyen, Todd, the owner;
Rob Lee retired) and three made-up glossaries: P-204A, V-110 and Line 2 are nobody's plant."""
from __future__ import annotations

import json
import logging
from datetime import datetime

from docrepo import glossaries, lookup, people
from docrepo.config import Settings
from docrepo.glossaries import FoundIn, Glossary
from docrepo.lookup import Listing, PersonFound
from docrepo.model import Model, Person

AT = datetime(2026, 12, 7, 9, 0)
COLUMNS = ("Line", "Tag No.", "Description", "Service")
ROWS = [
    ["Line 2", "P-204A", "Reactor feed pump A", "Feed"],
    ["Line 2", "P-204B", "Reactor feed pump B", "Feed"],
    ["Line 1", "V-110", "Knock-out drum", ""],
    ["Line 1", "E-301", "Overhead condenser for P-204A's loop", "Cooling"],
    ["Line 3", "XP-2040", "Pump skid", "Drain"],
    ["Line 1", "TK-12", "Café water tank", "Utilités"],
]
INSTRUMENTS = (("Tag", "Instrument", "Area", "Range"), [
    ["FT-101", "Flow transmitter on P-204A discharge", "Line 2", "0-50 m3/h"],
    ["PT-204", "Pressure transmitter", "Line 2", "0-16 bar"],
    ["LT-110", "Level transmitter on V-110", "Line 1", "0-100 %"],
    ["PG-12", "Pressure gauge on the skid", "Line 3", "0-25 bar"],
])
ACRONYMS = (("Term", "Meaning"), [
    ["HAZOP", "Hazard and operability study"],
    ["FT", "Flow transmitter, such as FT-101"],
    ["NPSH", "Net positive suction head of a pump"],
])


def made(conn, rows=ROWS, columns=COLUMNS, tag: int | None = 1, name: str = "Equipment") -> Glossary:
    gid = glossaries.create(conn, name, columns, tag, rows, f"{name}.csv", AT)
    g = glossaries.get(conn, gid)
    assert g is not None
    return g


def three(conn, acronyms=ACRONYMS[1]) -> tuple[Glossary, Glossary, Glossary]:
    """Acronyms (no tag column), the equipment list (tags in its second column) and an instrument list (tags in its first)."""
    a = made(conn, rows=acronyms, columns=ACRONYMS[0], tag=None, name="Acronyms")
    e = made(conn)
    i = made(conn, rows=INSTRUMENTS[1], columns=INSTRUMENTS[0], tag=0, name="Instruments")
    return a, e, i


def listed(conn) -> list[Glossary]:
    return glossaries.by_recent(glossaries.all_glossaries(conn), [])


def index(conn) -> list[lookup.PersonWords]:
    return lookup.people_index(Model(conn).active_people())


def found(conn, typed: str) -> list[tuple[str, int]]:
    """The people ``typed`` finds, as (name, rank)."""
    out, n = lookup.people_found(index(conn), glossaries.words_of(typed))
    assert n == len(out)
    return [(x.person.name, x.rank) for x in out]


def person(pid: str, name: str, email: str | None = None, role: str | None = None, group: str | None = None) -> Person:
    return Person(pid, name, 40, "active", None, email=email, role=role, group=group)


def kinds(listing: Listing, gs: list[Glossary]) -> list[str]:
    """Each row listed: a person's name, or a glossary row as "<glossary>: <tag>"."""
    by_id = {g.id: g for g in gs}
    return [x.person.name if isinstance(x, PersonFound) else f"{by_id[x.glossary].name}: {glossaries.tag_of(by_id[x.glossary], x.cells)}"
            for x in listing.rows]


# ---- who's found, and how they're ranked (decision 1052) ----
def test_a_first_name_or_an_alias_finds_the_person(sample_conn):
    assert found(sample_conn, "priya") == [("Priya Shah", 0)]
    assert found(sample_conn, "Thomas") == [("Tom Becker", 0)]
    assert found(sample_conn, "mike") == [("Mike Ortiz", 0)]
    assert found(sample_conn, "ps") == [("Priya Shah", 0)]
    assert found(sample_conn, "pri") == [("Priya Shah", 1)]
    assert found(sample_conn, "tom b") == [("Tom Becker", 1)]
    assert found(sample_conn, "becker tom") == [("Tom Becker", 2)]
    assert found(sample_conn, "shah") == [("Priya Shah", 2)]


def test_a_role_a_group_or_an_email_finds_them_last(sample_conn):
    assert found(sample_conn, "planner") == [("Tom Becker", 3)]
    assert found(sample_conn, "maintenance") == [("Mike Ortiz", 3), ("Tom Becker", 3)]  # A to Z within a rank
    assert found(sample_conn, "tyler.ng") == [("Tyler Nguyen", 3)]
    assert found(sample_conn, "tom.becker@ex") == [("Tom Becker", 3)]
    assert found(sample_conn, "nguyen") == [("Tyler Nguyen", 2)]  # the name first, though the email has it too
    assert found(sample_conn, "tom planner") == [("Tom Becker", 3)]  # every word, one in the name and one in the role
    assert found(sample_conn, "tom buyer") == []


def test_accents_and_case_aside(sample_conn):
    people.add_person(sample_conn, "José Álvarez", role="Inspector")
    assert found(sample_conn, "jose alv") == [("José Álvarez", 1)]
    assert found(sample_conn, "ÁLVAREZ") == [("José Álvarez", 2)]


def test_retired_people_are_left_out(sample_conn):
    assert found(sample_conn, "rob") == []
    m = Model(sample_conn)
    assert "Rob Lee" not in {pw.person.name for pw in lookup.people_index(m.people.values())}


def test_at_keeps_to_people(sample_conn):
    gs = list(three(sample_conn, acronyms=[*ACRONYMS[1], ["TO", "Turnover"]]))
    every = lookup.find(sample_conn, index(sample_conn), "@", listed(sample_conn))
    assert every.people_only and every.people == 6 and every.total == 0
    assert kinds(every, gs) == ["Me", "Mike Ortiz", "Priya Shah", "Todd", "Tom Becker", "Tyler Nguyen"]  # A to Z
    to = lookup.find(sample_conn, index(sample_conn), "@to", listed(sample_conn))
    assert kinds(to, gs) == ["Todd", "Tom Becker"] and to.total == 0  # no glossary row, though Acronyms has "TO"
    assert kinds(lookup.find(sample_conn, index(sample_conn), "to", listed(sample_conn)), gs)[0] == "Acronyms: TO"


def test_people_and_rows_ranked_as_one(sample_conn):
    gs = list(three(sample_conn, acronyms=[*ACRONYMS[1], ["PS", "Process safety"], ["AL", "Alarm limit"]]))
    for name in ("Alice Brown", "Alan Grey"):
        people.add_person(sample_conn, name)
    ix, gl = index(sample_conn), listed(sample_conn)
    ps = lookup.find(sample_conn, ix, "ps", gl)
    assert kinds(ps, gs)[:2] == ["Priya Shah", "Acronyms: PS"]  # both rank 0: the person first
    assert [x.rank for x in ps.rows[:2]] == [0, 0]
    assert all(isinstance(x, FoundIn) for x in lookup.find(sample_conn, ix, "p-204a", gl).rows)  # a tag finds no one
    al = lookup.find(sample_conn, ix, "al", gl)
    assert kinds(al, gs)[:3] == ["Acronyms: AL", "Alan Grey", "Alice Brown"]  # an exact tag beats a partial name
    mike = lookup.find(sample_conn, ix, "mike", gl)
    assert kinds(mike, gs) == ["Mike Ortiz"] and mike.people == 1 and mike.total == 0


def test_fifty_in_all_with_both_counts(sample_conn):
    made(sample_conn, rows=[["Line 1", f"K-{n:03d}", "Spare kept by the planner", ""] for n in range(40)])  # rank 3, as the people
    ix = lookup.people_index([*Model(sample_conn).active_people(), *(person(f"X{n}", f"Dana Test{n:02d}", role="Planner") for n in range(30))])
    got = lookup.find(sample_conn, ix, "planner", listed(sample_conn))
    assert got.people == 31 and got.total == 40 and len(got.rows) == glossaries.LOOKUP_SHOWN == 50
    assert all(isinstance(x, PersonFound) for x in got.rows[:31])  # every one at rank 3: people before rows


# ---- a glossary searched only when named (decisions 1056 to 1058) ----
def test_a_glossary_only_when_named_is_left_out_of_everything(sample_conn):
    a, e, i = three(sample_conn)
    gl = listed(sample_conn)
    got = lookup.find(sample_conn, index(sample_conn), "ft-101", gl, named_only=[str(i.id)])
    assert kinds(got, [a, e, i]) == ["Acronyms: FT"] and got.searched == (a, e)
    assert lookup.not_searched(gl, [str(i.id)]) == [i] and lookup.searched_by_default(gl, [str(i.id)]) == [a, e]
    assert lookup.by_default(e.id, [str(i.id)]) and not lookup.by_default(i.id, [str(i.id)])
    every = lookup.find(sample_conn, index(sample_conn), "ft-101", gl)
    assert kinds(every, [a, e, i]) == ["Instruments: FT-101", "Acronyms: FT"]


def test_naming_a_glossary_first_searches_it_alone(sample_conn):
    a, e, i = three(sample_conn)
    p = made(sample_conn, rows=[["Line 4", "P-2041", "Plant tag pump", ""]], name="Plant tags")
    gl, ix, gs = listed(sample_conn), index(sample_conn), [a, e, i, p]
    for typed in ("instruments: ft-101", "Instr: ft-101", "INSTRUMENTS:ft-101"):
        got = lookup.find(sample_conn, ix, typed, gl)
        assert got.named == i and kinds(got, gs) == ["Instruments: FT-101"], typed
    only = lookup.find(sample_conn, ix, "instruments: ft-101", gl, named_only=[str(i.id)])
    assert only.named == i and kinds(only, gs) == ["Instruments: FT-101"]  # searched when named, though not by default
    assert lookup.named_first("ft: x", gl) == (None, "ft: x", "")  # two characters, and no glossary's whole name
    for typed in ("plant tags: p-2", "plant: p-2", "tags: p-2"):
        assert lookup.named_first(typed, gl) == (p, "p-2", ""), typed
    assert lookup.named_first("10:30", gl) == (None, "10:30", "")
    assert lookup.named_first("a@b.c: x", gl)[0] is None
    nothing = lookup.find(sample_conn, ix, "valves: p-204", gl)
    assert nothing.named is None and nothing.unnamed == "valves" and nothing.rows == []
    whole = lookup.find(sample_conn, ix, "equipment:", gl)
    assert whole.named == e and whole.total == len(ROWS) and len(whole.rows) == len(ROWS)  # its first rows, in sheet order
    assert [x.cells[1] for x in whole.rows] == [r[1] for r in ROWS]


def test_the_title_says_what_was_searched(sample_conn):
    a, e, i = three(sample_conn)
    gl = listed(sample_conn)
    me = PersonFound(person("P9", "Dana Fox"), 0)
    row = FoundIn(0, ("x",), e.id, 1)
    some = Listing([me, *[row] * 4], people=1, total=4)
    assert lookup.title(some, gl, [], 6) == "People and 3 glossaries · 1 person · 4 rows"
    assert lookup.title(some, gl, [str(i.id)], 6) == "People and 2 of 3 glossaries · 1 person · 4 rows"
    assert lookup.title(some, [e], [], 6) == "People and Equipment · 1 person · 4 rows"
    assert lookup.title(some, gl, [str(g.id) for g in gl], 6) == "People · 1 person · 4 rows"
    assert lookup.title(some, gl, [], 0) == "3 glossaries · 1 person · 4 rows"
    assert lookup.title(Listing([row] * 50, total=312), gl, [], 6) == "People and 3 glossaries · 50 of 312 rows"
    assert lookup.title(Listing([me] * 3, people=3), gl, [], 6) == "People and 3 glossaries · 3 people"
    assert lookup.title(Listing([]), gl, [], 6) == "People and 3 glossaries · nothing found"
    assert lookup.title(lookup.find(sample_conn, index(sample_conn), "@", gl), gl, [], 6) == "People · 6 people"
    assert lookup.title(lookup.find(sample_conn, index(sample_conn), "instruments: ft-101", gl), gl, [], 6) == "Instruments · 1 row"


# ---- what the copy keys copy (decision 1054) ----
def test_name_and_email():
    assert lookup.name_and_email(person("P9", "Dana Fox", "dana.fox@example.com")) == "Dana Fox <dana.fox@example.com>"
    assert lookup.name_and_email(person("P9", "Fox, Dana", "dana.fox@example.com")) == '"Fox, Dana" <dana.fox@example.com>'
    assert lookup.name_and_email(person("P9", 'Dana "DJ" Fox', "dj@example.com")) == '"Dana \\"DJ\\" Fox" <dj@example.com>'
    assert lookup.name_and_email(person("P9", "Dana  Fox (Ops)", "df@example.com")) == '"Dana Fox (Ops)" <df@example.com>'
    assert lookup.name_and_email(person("P9", "Todd")) == ""


def test_person_cells_and_the_row(sample_conn):
    m = Model(sample_conn)
    todd = next(p for p in m.people.values() if p.name == "Todd")
    assert lookup.person_cells(todd) == ("Todd", "", "", "")
    assert glossaries.row_text(lookup.person_cells(todd)) == "Todd\t\t\t"
    tom = m.people["P003"]
    assert glossaries.row_text(lookup.person_cells(tom)) == "Tom Becker\ttom.becker@example.com\tPlanner\tMaintenance"


# ---- the reads (decisions 1056 and 1060) ----
def test_only_these_glossaries_rows_are_read(sample_conn):
    a, e, i = three(sample_conn)
    where, params = glossaries._match(["p-204a"], among=[e.id, i.id])
    plan = " ".join(r[3] for r in sample_conn.execute(f"EXPLAIN QUERY PLAN SELECT pos, folded FROM glossary_rows WHERE {where}", params))  # noqa: S608 - the test's own query
    assert "SEARCH glossary_rows" in plan and "(glossary=?)" in plan
    assert glossaries.lookup_all(sample_conn, "p-204a", among=[]) == ([], 0)
    rows, total = glossaries.lookup_all(sample_conn, "p-204a", among=[e.id])
    assert [x.cells[1] for x in rows] == ["P-204A", "E-301"] and total == 2  # FT-101's row is the instruments'
    every, _ = glossaries.lookup_all(sample_conn, "p-204a")
    assert [x.rank for x in every] == [0, 3, 3]  # the tag itself, then two rows that only mention it


def test_a_big_glossary_starts_only_when_named():
    assert lookup.BIG == 5_000
    assert not lookup.starts_named_only(5000) and lookup.starts_named_only(5001)


def test_named_only_is_written_once_set_and_a_bad_value_ignored(data_root, fs, caplog):
    st = Settings(me="P001")
    st.save(fs, data_root)
    file = data_root / "Config" / "settings.json"
    assert "glossary_named_only" not in json.loads(file.read_text(encoding="utf-8"))  # an empty list isn't written
    st.glossary_named_only = ["3"]
    st.save(fs, data_root)
    assert Settings.load(data_root).glossary_named_only == ["3"]
    saved = json.loads(file.read_text(encoding="utf-8"))
    saved["glossary_named_only"] = "3"
    file.write_text(json.dumps(saved), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert Settings.load(data_root).glossary_named_only == []
    assert "Ignoring glossary_named_only" in caplog.text
