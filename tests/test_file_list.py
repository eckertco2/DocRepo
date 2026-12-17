"""The work window's Files, At hand and a file's card, without Qt (release 5.275, the design workspace's
``docs/mods/file-navigation-plan.md``, release B, decisions 1318 to 1321, 1323, 1325 and 1326). Over the workspace's
made-up work (``workspace_example``) with files recorded on it: a saved tie-in list and an older one kept by Replace it, a
link to its newest revision on a team site, a linked pump curve, an email's attachment, a folder, a Teams channel, a
reference field's link and the link in Crane for the fan lift's notes. Every name and address here is made up."""
from __future__ import annotations

import pytest

from docrepo import captures, file_list, pins
from docrepo import workspace as ws
from docrepo.detail import Pages
from docrepo.model import Model
from files_example import REFS, Files, doc, make_files, note
from workspace_example import AT

TODAY = AT.date()  # Thursday 12 Nov 2026


@pytest.fixture
def env(sample_root) -> tuple:
    conn, root, fs = sample_root
    return conn, make_files(conn, root, fs)


def pages(conn) -> Pages:
    return Pages(Model(conn), TODAY, lambda _cid: "", "P001", conn, reference_links=REFS)


def rows(conn, f: Files, picked: str | None = None, uses: dict[str, str] | None = None) -> list[file_list.FileRow]:
    return file_list.rows(pages(conn), picked or f.work.crane, False, uses)


def names(rs) -> list[str]:
    return [r.name for r in rs]


# ---- each file once, links among the files (decisions 1318 and 1323) ----
def test_each_file_is_listed_once(env):
    conn, f = env
    rs = rows(conn, f)
    keys = [r.key for r in rs] + [o.key for r in rs for o in r.older]
    assert len(keys) == len(set(keys))
    assert sorted(names(rs)) == sorted(["Tie-in list rev C.xlsx", "Pump curve rev B.pdf", "Weld map.xlsx", "Drawings", "Piping channel",
                                        "Work order WO-12", "Crane vendor's booking page"])
    # a document on two tasks is one row: the task picked's
    c = note(conn, f.work.rig, "2026-10-06 09:00:00")
    captures.link_document(conn, c, f.pump, save_a_copy=False, extract=False)
    again = rows(conn, f)
    assert [r.task for r in again if r.document == f.pump] == [f.work.crane]


def test_a_link_to_a_file_is_under_its_type_with_a_ring(env):
    conn, f = env
    by = {r.name: r for r in rows(conn, f)}
    rev_c = by["Tie-in list rev C.xlsx"]
    assert (rev_c.kind, rev_c.type, rev_c.chip, rev_c.ring) == ("Link", "sheet", "Excel", True)
    assert file_list.type_words(rev_c) == file_list.RING_TIP
    # every other link is the Links kind: a channel, a folder, a reference field's link, a link typed in notes
    for name, kind in (("Piping channel", "Link"), ("Drawings", "Folder"), ("Work order WO-12", "Reference"),
                       ("Crane vendor's booking page", "Text link")):
        assert (by[name].kind, by[name].chip, by[name].ring) == (kind, "Links", False), name
    assert by["Piping channel"].type == "teams" and by["Work order WO-12"].href.startswith("openurl:")
    assert by["Drawings"].href == f"opendoc:{f.drawings}" and by["Drawings"].show == f"show:doc:{f.drawings}"
    assert by["Pump curve rev B.pdf"].href == f"show:doc:{f.pump}" and by["Pump curve rev B.pdf"].chip == "PDF"
    assert by["Weld map.xlsx"].kind == "Email attachment" and by["Weld map.xlsx"].arrow == "↳"
    assert by["Drawings"].arrow == "↑" and by["Pump curve rev B.pdf"].arrow == ""


def test_visio_and_text_are_told_by_their_extension():
    assert file_list.chip_of("Saved file", "drawing", "Flow sheet.vsdx") == "Visio"
    assert file_list.chip_of("Saved file", "drawing", "Tie-in T-14.dwg") == "Drawings"
    assert file_list.chip_of("Linked file", "doc", "Readme.txt") == "Text"
    assert file_list.chip_of("Linked file", "doc", "Scope.docx") == "Word"
    assert file_list.chip_of("Link", "pdf", "Pump curve.pdf", ring=True) == "PDF"
    assert file_list.chip_of("Link", "onenote", "Notebook") == "Links"


# ---- versions folded (decision 1321) ----
def test_versions_fold_under_the_newest_across_saved_linked_and_link_rows(env):
    conn, f = env
    rs = rows(conn, f)
    head = next(r for r in rs if r.name.startswith("Tie-in list"))
    assert head.name == "Tie-in list rev C.xlsx" and head.ring  # the link to the newest, over the held ones
    assert [(o.name, o.kind) for o in head.older] == [("Tie-in list rev B.xlsx", "Saved file"), ("Tie-in list rev A.xlsx", "Old version")]
    assert head.older[0].key == f"copy:{f.rev_b}" and head.older[1].href == f"show:copy:{f.rev_a}"
    assert file_list.find(rs, f"copy:{f.rev_a}").name == "Tie-in list rev A.xlsx"


def test_an_old_version_folds_under_its_file(env):
    conn, f = env
    conn.execute("DELETE FROM capture_documents WHERE document = ?", (f.rev_c,))
    conn.commit()
    head = next(r for r in rows(conn, f) if r.name.startswith("Tie-in list"))
    assert (head.name, head.kind, [o.kind for o in head.older]) == ("Tie-in list rev B.xlsx", "Saved file", ["Old version"])
    assert head.day == "2026-10-01"


def test_the_later_mark_wins_on_the_same_day():
    rank = file_list._mark_rank
    assert rank("Line list rev B.xlsx") > rank("Line list rev A.xlsx") > rank("Line list.xlsx")
    assert rank("Line list rev 0.xlsx") > rank("Line list rev C.xlsx")  # issued numbers after the lettered revisions
    assert rank("Line list v2.xlsx") > rank("Line list v1.xlsx") and rank("Line list final.xlsx") > rank("Line list v9.xlsx")


# ---- groups, pins and sorts (decisions 1319 and 1320) ----
def test_grouped_by_type_in_the_chips_order_with_counts(env):
    conn, f = env
    rs = rows(conn, f)
    groups = file_list.grouped(rs)
    assert [(g.name, len(g.rows)) for g in groups] == [("Excel", 2), ("PDF", 1), ("Links", 4)]
    assert file_list.kinds(rs) == [("Excel", 2), ("PDF", 1), ("Links", 4)]
    assert names(groups[0].rows) == ["Tie-in list rev C.xlsx", "Weld map.xlsx"]  # newest first
    assert [g.name for g in file_list.grouped(rs, kind="Links")] == ["Links"]


def test_pinned_come_first_in_their_order_and_not_again(env):
    conn, f = env
    pins.set_pinned(conn, f.work.crane, f.pump, True)
    pins.set_pinned(conn, f.work.crane, f.rev_c, True)
    groups = file_list.grouped(rows(conn, f))
    assert (groups[0].name, names(groups[0].rows)) == ("Pinned", ["Pump curve rev B.pdf", "Tie-in list rev C.xlsx"])
    assert [g.name for g in groups[1:]] == ["Excel", "Links"]  # PDF's one file is pinned
    assert "Tie-in list rev C.xlsx" not in names(groups[1].rows)
    for group in ("subtask", "month", "none"):
        assert file_list.grouped(rows(conn, f), group)[0].name == "Pinned"
    assert [g.name for g in file_list.grouped(rows(conn, f), "none")] == ["Pinned", "Not pinned"]


def test_each_sort_with_the_never_opened_last(env):
    conn, f = env
    uses = {f.pump: "2026-11-12 08:00:00", f.weld: "2026-11-11 16:00:00"}
    rs = rows(conn, f, uses=uses)
    assert [g.name for g in file_list.grouped(rs, "none")] == ["All files"]
    every = file_list.grouped(rs, "none", "opened")[0].rows
    assert names(every)[:2] == ["Pump curve rev B.pdf", "Weld map.xlsx"]
    assert names(every)[2] == "Tie-in list rev C.xlsx"  # then the never opened, newest added first
    by_name = file_list.grouped(rs, "none", "name")[0].rows
    assert names(by_name) == sorted(names(by_name), key=str.casefold)
    newest = file_list.grouped(rs, "none", "newest")[0].rows
    assert [r.added for r in newest] == sorted((r.added for r in newest), reverse=True)
    assert file_list.opened_words(uses[f.pump], TODAY) == "today" and file_list.opened_words(uses[f.weld], TODAY) == "yesterday"
    assert file_list.opened_words("2026-10-03 09:00:00", TODAY) == "3 Oct" and file_list.opened_words("", TODAY) == ""


def test_the_filter_reads_names_descriptions_tasks_and_addresses(env):
    conn, f = env
    rs = rows(conn, f)

    def found(q: str) -> list[str]:
        return [r.name for g in file_list.grouped(rs, query=q) for r in g.rows]

    assert found("weld") == ["Weld map.xlsx"]
    assert found("rig east") == ["Weld map.xlsx"]  # the task it's on
    assert found("contractor marks") == ["Tie-in list rev C.xlsx"]  # the description
    assert found("wo.example") == ["Work order WO-12"]  # a link's address
    assert found("rev a.xlsx") == ["Tie-in list rev C.xlsx"]  # a folded version's name finds its row
    assert found("zebra") == []


def test_month_and_subtask_groups(env):
    conn, f = env
    rs = rows(conn, f)
    months = file_list.grouped(rs, "month")
    # a reference field's link and a link typed in notes have no day they came in: last
    assert [g.name for g in months] == ["October 2026", "September 2026", "No date"]
    assert names(months[0].rows) == ["Tie-in list rev C.xlsx", "Weld map.xlsx", "Pump curve rev B.pdf"]
    subtasks = file_list.grouped(rs, "subtask")
    assert [g.name for g in subtasks] == ["Crane for the fan lift", "Rig the east cell first", "Cooling tower 2 rebuild"]
    assert ws.resource_order(Model(conn), f.work.crane)[:3] == [f.work.crane, f.work.rig, f.work.project]


# ---- At hand (decision 1325) ----
def test_at_hand_has_four_short_groups(env):
    conn, f = env
    pins.set_pinned(conn, f.work.crane, f.rev_c, True)
    extra = []
    c = note(conn, f.work.crane, "2026-10-07 09:00:00")
    for i in range(5):
        extra.append(doc(conn, c, f"Isometric 11{i}.pdf", f"\\\\fileserver\\iso\\Isometric 11{i}.pdf"))
    uses = {d: f"2026-11-0{i + 1} 09:00:00" for i, d in enumerate([*extra, f.pump])}
    uses[f.rev_c] = "2026-11-12 07:00:00"
    p = pages(conn)
    rs = file_list.rows(p, f.work.crane, False, uses)
    mails = [ws.Row("emails", f.work.crane, f"Thread {i}", "", f"{i} Nov", f"conv:{f.work.crane}/C{i}", "ft:mail", after=' <span class="rel">&nbsp;6</span>' if i == 1 else "")
             for i in range(1, 5)]
    meets = [ws.Row("meetings", f.work.crane, f"Walkdown {i}", "", f"{i} Nov", f"wsmeet:T{i}", "lk:meeting") for i in range(1, 5)]
    hand = file_list.at_hand(rs, p, f.work.crane, mails, meets)
    assert [(name, len(r)) for name, r in hand.groups] == [("Pinned", 1), ("Opened lately", 5), ("Newest emails", 3), ("Meetings", 3)]
    pinned, lately, emails, meetings = (r for _n, r in hand.groups)
    assert pinned[0].name == "Tie-in list rev C.xlsx" and pinned[0].href == f"wsfile:doc:{f.rev_c}"
    assert lately[0].name == "Pump curve rev B.pdf" and lately[0].day == "6 Nov"  # the newest use first, the pinned left out
    assert all(r.name != "Tie-in list rev C.xlsx" for r in lately)
    assert emails[0].name == "Thread 1 · 6" and emails[0].href == f"conv:{f.work.crane}/C1"
    assert meetings[2].href == "wsmeet:T3"
    assert file_list.at_hand([], p, f.work.crane, [], []).groups == []


# ---- the card (decision 1326) ----
def test_the_cards_facts(env):
    conn, f = env
    p = pages(conn)
    rs = file_list.rows(p, f.work.crane, False, {f.rev_c: "2026-11-11 15:00:00"})
    head = next(r for r in rs if r.name == "Tie-in list rev C.xlsx")
    card = file_list.card_facts(head, p)
    assert card.name == "Tie-in list rev C.xlsx" and card.description == "The tie-in list the contractor marks up each week."
    assert dict(card.lines) == {"Is": "a link to an Excel file on SharePoint", "On": "Crane for the fan lift",
                                "From": "a note, Mon 5 Oct", "Opened": "yesterday",
                                "Older": "Tie-in list rev B.xlsx, 1 Oct, held\nTie-in list rev A.xlsx, 3 Aug, held"}
    weld = file_list.card_facts(next(r for r in rs if r.name == "Weld map.xlsx"), p)
    assert dict(weld.lines)["Is"] == "an email's attachment" and dict(weld.lines)["On"] == "↳ Rig the east cell first"
    assert dict(weld.lines)["From"] == "an email from Dana Ortiz, Fri 2 Oct" and dict(weld.lines)["Opened"] == "not from DocRepo yet"
    pump = file_list.card_facts(next(r for r in rs if r.name == "Pump curve rev B.pdf"), p)
    assert dict(pump.lines)["Is"] == "a linked file, read where it is"


def test_from_words(env):
    conn, f = env
    m = Model(conn)
    dropped = note(conn, f.work.crane, "2026-10-09 09:00:00", page_made=True)
    m = Model(conn)
    assert file_list.from_words(m.captures[dropped], None, False) == "a drop"
    assert file_list.from_words(None, None, True) == "saved on the task" and file_list.from_words(None, None, False) == ""


# ---- Find files' search (release 5.279, file navigation's release E, decision 1360) ----
def test_found_lists_the_hits_rows_in_their_order_each_once(env):
    conn, f = env
    rs = rows(conn, f)
    assert names(file_list.found(rs, [f.pump, f.weld], ["curve"])) == ["Pump curve rev B.pdf", "Weld map.xlsx"]
    assert names(file_list.found(rs, [f.weld, f.pump], ["map"])) == ["Weld map.xlsx", "Pump curve rev B.pdf"]
    # a version's document brings its row, once, where the first of them was found
    assert names(file_list.found(rs, [f.weld, f.rev_b_doc, f.rev_c, f.pump], [])) == ["Weld map.xlsx", "Tie-in list rev C.xlsx",
                                                                                       "Pump curve rev B.pdf"]


def test_a_version_found_opens_its_row(env):
    conn, f = env
    rs = rows(conn, f)
    head = next(r for r in rs if r.name == "Tie-in list rev C.xlsx")
    rev_a = head.older[1].document
    assert file_list.found(rs, [rev_a], ["rev", "a"]) == [head]
    assert file_list.opened_by(rs, [rev_a]) == {head.key}
    assert file_list.opened_by(rs, [f.rev_c, f.pump]) == set()  # the newest itself found: its versions stay folded


def test_rows_with_no_record_are_found_by_their_words(env):
    conn, f = env
    rs = rows(conn, f)
    recorded = {r.document for r in rs if r.document} | {o.document for r in rs for o in r.older if o.document}
    assert names(file_list.found(rs, [], ["booking"], recorded=recorded)) == ["Crane vendor's booking page"]
    assert names(file_list.found(rs, [], ["wo-12"], recorded=recorded)) == ["Work order WO-12"]
    # after the hits, below them; a row with a record isn't found by words, the search finds it
    assert names(file_list.found(rs, [f.pump], ["booking"], recorded=recorded)) == ["Pump curve rev B.pdf", "Crane vendor's booking page"]
    assert file_list.found(rs, [], ["piping"], recorded=recorded) == []
    assert names(file_list.found(rs, [], ["piping"], recorded=recorded - {f.teams})) == ["Piping channel"]
    # every word, and none left out
    assert file_list.found(rs, [], ["work", "order"], ["wo-12"], recorded=recorded) == []
    assert file_list.found(rs, [], ["booking", "zzqx"], recorded=recorded) == []
    # not by the task it's on: a word of its title would find every link on it
    assert "Crane for the fan lift" in {r.whose for r in rs}
    assert file_list.found(rs, [], ["fan", "lift"], recorded=recorded) == []


def test_the_second_tiers_finds_come_after_the_rows_with_no_record(env):
    """So a row with no record that's chosen keeps its place when the second tier's finds arrive."""
    conn, f = env
    rs = rows(conn, f)
    recorded = {r.document for r in rs if r.document}
    first = names(file_list.found(rs, [f.pump], ["booking"], recorded=recorded))
    assert first == ["Pump curve rev B.pdf", "Crane vendor's booking page"]
    both = names(file_list.found(rs, [f.pump], ["booking"], recorded=recorded, later=[f.weld, f.pump]))
    assert both == [*first, "Weld map.xlsx"]  # the pump curve, found by both, keeps its first place


def test_rows_with_no_record_are_found_with_accents_folded():
    """As ``finder.terms`` folds the words typed: "café" and "cafe" both find "Café vendor page"."""
    from docrepo import finder

    cafe = file_list.FileRow("url:https://cafe.example.com", "T1", "", "Reference", "link", "Links", "Café vendor page",
                             address="https://cafe.example.com")
    for typed in ("café", "cafe", "CAFÉ vendor"):
        words, neg = finder.terms(typed)
        assert file_list.found([cafe], [], words, neg) == [cafe], typed
    assert file_list.found([cafe], [], *finder.terms("café -vendor")) == []


def test_nothing_found(env):
    conn, f = env
    rs = rows(conn, f)
    assert file_list.found(rs, [], ["zzqx"]) == [] and file_list.found(rs, ["D999999"], ["zzqx"]) == []
    assert file_list.found([], [f.pump], ["pump"]) == []
